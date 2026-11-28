"""Pre-create amendment-body chapters before Finland replay apply.

These helpers seed chapters found in amendment body XML so later section-level
operations have a structurally valid parent. They are replay preparation, not
operation parsing.
"""

import logging
import re
from lawvm.core.regex_safety import compile_classifier_regex
from dataclasses import dataclass
from enum import StrEnum
from typing import TYPE_CHECKING, Literal

import lxml.etree as etree

from lawvm.contracts import WireValue
from lawvm.core import tree_ops as _tops
from lawvm.core.ir import IRNode
from lawvm.core.mutation_boundary import TreePath
from lawvm.core.semantic_types import IRNodeKind
from lawvm.finland.helpers import _norm_num_token, _roman_label_to_arabic
from lawvm.finland.scoped_section_resolver import (
    chapter_candidate_paths_for_write,
    find_unique_part_path_for_write,
    live_provision_paths,
)

if TYPE_CHECKING:
    from lawvm.finland.ops import ResolvedOp
    from lawvm.finland.statute import ReplayState

logger = logging.getLogger(__name__)

FI_CHAPTER_MEMBERSHIP_MIGRATION_RULE_ID = "fi.chapter_membership_migration_from_source_starts"
FI_CHAPTER_MEMBERSHIP_SKIP_RULE_ID = "fi.chapter_membership_migration_skip.v1"
ChapterMembershipScopeBasis = Literal["source_declared_label", "heading_anchor_span"]
ChapterMembershipRelation = Literal[
    "source_declared_label",
    "flat_section_membership",
    "heading_anchor_split",
    "source_transfer_clause",
]
_CHAPTER_HEADING_ANCHOR_RE = compile_classifier_regex(r"(?P<section>\d{1,4}[a-z]|\d{1,4}\s[a-z]|\d{1,4})\s{0,10}§:n\s+edelle\s+uusi\s+"
    r"(?P<chapter>\d{1,4}[a-z]|\d{1,4}\s[a-z]|\d{1,4})\s+luvun\s+otsikko", re.IGNORECASE, classifier_id="fi.amendment_chapter_precreate.chapter_heading_anchor_re")
_NEW_CHAPTER_AND_HEADING_ANCHOR_RE = compile_classifier_regex(r"uusi\s+(?P<chapter>\d{1,4}[a-z]|\d{1,4}\s[a-z]|\d{1,4})\s+luku\s+ja\s+"
    r"luvun\s+otsikko\s+"
    r"(?P<section>\d{1,4}[a-z]|\d{1,4}\s[a-z]|\d{1,4})\s{0,10}§:n\s+edelle", re.IGNORECASE, classifier_id="fi.amendment_chapter_precreate.new_chapter_and_heading_anchor_re")
_UNNUMBERED_CHAPTER_HEADING_ANCHOR_RE = compile_classifier_regex(r"(?P<section>\d{1,4}[a-z]|\d{1,4}\s[a-z]|\d{1,4})\s{0,10}§:n\s+edelle\s+uusi\s+"
    r"luvun\s+otsikko", re.IGNORECASE, classifier_id="fi.amendment_chapter_precreate.unnumbered_chapter_heading_anchor_re")
_UNNUMBERED_CHAPTER_HEADING_ANCHOR_PHRASE_RE = compile_classifier_regex(r"§:n\s+edelle\s+uusi\s+luvun\s+otsikko", re.IGNORECASE, classifier_id="fi.amendment_chapter_precreate.unnumbered_chapter_heading_anchor_phrase_re")
_ANCHOR_LIST_TOKEN_RE = compile_classifier_regex(
    r"\d{1,4}\s{0,3}[a-z](?![a-z])|\d{1,4}|,|\bja\b",
    re.IGNORECASE,
    classifier_id="finland.amendment_chapter_precreate.ANCHOR_LIST_TOKEN_RE",
    enable_prefilter=True,
)

# Supplemental chapter recovery uses this source-only candidate census.  It
# is deliberately not used to bind transfer operations; typed ResolvedOp
# carriers own that relation.
_JOHTO_CHAPTER_MENTION_RE = compile_classifier_regex(
    r"(?<![\d])(?P<chapter>\d{1,4}\s?[a-z]|\d{1,4})\s{1,8}luku",
    re.IGNORECASE,
    classifier_id="fi.amendment_chapter_precreate.johto_chapter_mention_re",
)


def _johto_chapter_labels(johto: str) -> frozenset[str]:
    """Return source-only chapter candidates for supplemental recovery."""
    return frozenset(
        _norm_num_token(match.group("chapter")).removesuffix("luku")
        for match in _JOHTO_CHAPTER_MENTION_RE.finditer(johto)
    )


@dataclass(frozen=True, slots=True)
class ChapterRef:
    """Created chapter identity with optional enclosing part scope."""

    part_label: str
    chapter_label: str


@dataclass(frozen=True, slots=True)
class ChapterMembershipMigration:
    """One source-owned move of an existing flat section into a new chapter."""

    section_label: str
    part_label: str
    chapter_label: str
    from_path: TreePath
    to_path: TreePath
    from_legal_path: TreePath
    to_legal_path: TreePath
    scope_basis: ChapterMembershipScopeBasis = "source_declared_label"
    relation: ChapterMembershipRelation = "source_declared_label"

    def as_detail(self) -> dict[str, WireValue]:
        return {
            "rule_id": FI_CHAPTER_MEMBERSHIP_MIGRATION_RULE_ID,
            "family": "ontology_normalization",
            "section_label": self.section_label,
            "part_label": self.part_label,
            "chapter_label": self.chapter_label,
            "from_path": _path_text(self.from_path),
            "to_path": _path_text(self.to_path),
            "from_legal_path": _path_text(self.from_legal_path),
            "to_legal_path": _path_text(self.to_legal_path),
            "scope_basis": self.scope_basis,
            "relation": self.relation,
        }


class ChapterMembershipSkipReason(StrEnum):
    """Why a source-declared membership candidate was not executed, or how a
    target-qualified declaration among competing declarations was bound."""

    AMBIGUOUS_CHAPTER_SCOPE = "ambiguous_chapter_scope"
    TARGET_BOUND_CHAPTER_DECLARATION = "target_bound_chapter_declaration"
    AMBIGUOUS_SOURCE_LABEL_OWNER = "ambiguous_source_label_owner"
    AMBIGUOUS_SOURCE_SECTION_PATH = "ambiguous_source_section_path"
    AMBIGUOUS_MOVE_DESTINATION = "ambiguous_move_destination"
    SPAN_DESTINATION_DIFFERS_FROM_OWNER = "span_destination_differs_from_owner"
    UNQUALIFIED_TRANSFER = "unqualified_transfer"
    MOVE_DESTINATION_NOT_BOUND = "move_destination_not_bound"
    MOVE_SOURCE_UNAVAILABLE = "move_source_unavailable"
    MOVE_DESTINATION_UNAVAILABLE = "move_destination_unavailable"
    MOVE_DESTINATION_OCCUPIED = "move_destination_occupied"


@dataclass(frozen=True, slots=True)
class ChapterMembershipResidual:
    """One retained membership candidate that the prefilter did not execute."""

    section_label: str
    part_label: str
    chapter_label: str
    reason: ChapterMembershipSkipReason
    detail: str = ""
    owning_op_ids: tuple[str, ...] = ()
    required_transfer: bool = False

    @property
    def reason_code(self) -> str:
        return self.reason.value

    def as_detail(self) -> dict[str, WireValue]:
        return {
            "rule_id": FI_CHAPTER_MEMBERSHIP_SKIP_RULE_ID,
            "family": "ontology_normalization",
            "section_label": self.section_label,
            "part_label": self.part_label,
            "chapter_label": self.chapter_label,
            "reason_code": self.reason_code,
            "detail": self.detail,
            "owning_op_ids": list(self.owning_op_ids),
            "required_transfer": self.required_transfer,
        }


@dataclass(frozen=True, slots=True)
class PrecreatedChaptersResult:
    """Result of pre-creating amendment-body chapters."""

    state: "ReplayState"
    created_refs: tuple[ChapterRef, ...]
    membership_residuals: tuple[ChapterMembershipResidual, ...] = ()


@dataclass(frozen=True, slots=True)
class PrecreateApplyChaptersRequest:
    """Inputs for pre-creating amendment body chapters before apply."""

    state: "ReplayState"
    resolved: "list[ResolvedOp]"
    amendment_id: str
    vts_ops_enrich_done: bool
    johto: str = ""
    source_chapters: tuple[SourceChapter, ...] = ()
    source_pseudo_chapters: tuple[SourcePseudoChapter, ...] = ()


@dataclass(frozen=True, slots=True)
class PrecreateApplyChaptersResult:
    """State and chapter refs produced by pre-apply chapter creation."""

    state: "ReplayState"
    real_chapter_refs: tuple[ChapterRef, ...]
    pseudo_chapter_refs: tuple[ChapterRef, ...]
    membership_migrations: tuple[ChapterMembershipMigration, ...] = ()
    membership_residuals: tuple[ChapterMembershipResidual, ...] = ()


@dataclass(frozen=True, slots=True)
class SourceChapter:
    part_label: str
    chapter_label: str
    section_labels: tuple[str, ...]
    num_text: str = ""
    heading_text: str = ""


@dataclass(frozen=True, slots=True)
class SourcePseudoChapter:
    part_label: str
    chapter_label: str
    num_text: str


def _tag(el: etree._Element) -> str:
    return el.tag.rsplit("}", 1)[-1] if isinstance(el.tag, str) else ""


def _path_text(path: TreePath) -> str:
    return "/".join(f"{kind}:{label}" for kind, label in path if label)


def _legal_path(path: TreePath) -> TreePath:
    return tuple(
        (kind, label)
        for kind, label in path
        if label and kind not in {"body", "hcontainer"}
    )


def _section_label_from_num_text(text: str) -> str:
    return _norm_num_token(text).removesuffix("§")


def _source_chapters(muutos_body: etree._Element) -> tuple[SourceChapter, ...]:
    chapters: list[SourceChapter] = []
    for ch_el in muutos_body.findall(".//{*}chapter"):
        ch_num = ch_el.find("{*}num")
        if ch_num is None or not ch_num.text:
            continue
        ch_label = _norm_num_token(ch_num.text).removesuffix("luku")
        if not ch_label:
            continue
        section_labels: list[str] = []
        for sec_el in ch_el.findall("{*}section"):
            sec_num = sec_el.find("{*}num")
            if sec_num is None or not sec_num.text:
                continue
            section_label = _section_label_from_num_text(sec_num.text)
            if section_label:
                section_labels.append(section_label)
        chapters.append(
            SourceChapter(
                part_label=_part_label_for_element(ch_el),
                chapter_label=ch_label,
                section_labels=tuple(section_labels),
                num_text=ch_num.text.strip(),
                heading_text=(
                    ch_heading.text.strip()
                    if (ch_heading := ch_el.find("{*}heading")) is not None
                    and ch_heading.text
                    else ""
                ),
            )
        )
    return tuple(chapters)


def source_chapters_from_tree(muutos_tree: etree._Element) -> tuple[SourceChapter, ...]:
    """Return typed real chapter declarations from an amendment source tree."""
    muutos_body = muutos_tree if _tag(muutos_tree) == "body" else muutos_tree.find(".//{*}body")
    if muutos_body is None:
        return ()
    return _source_chapters(muutos_body)


def source_pseudo_chapters_from_tree(muutos_tree: etree._Element) -> tuple[SourcePseudoChapter, ...]:
    """Return typed pseudo-chapter marker declarations from an amendment source tree."""
    muutos_body = muutos_tree if _tag(muutos_tree) == "body" else muutos_tree.find(".//{*}body")
    if muutos_body is None:
        return ()
    pseudo_chapters: list[SourcePseudoChapter] = []
    for ch_el in muutos_body.findall(".//{*}chapter"):
        for child in ch_el:
            if _tag(child) != "section":
                continue
            num_el = child.find("{*}num")
            if num_el is None or not num_el.text:
                continue
            raw_num = num_el.text.strip()
            if not _norm_num_token(raw_num).endswith("luku"):
                continue
            pseudo_label = _norm_num_token(raw_num).removesuffix("luku")
            if not pseudo_label:
                continue
            pseudo_chapters.append(
                SourcePseudoChapter(
                    part_label=_part_label_for_element(child),
                    chapter_label=pseudo_label,
                    num_text=raw_num,
                )
            )
    return tuple(pseudo_chapters)


def _chapter_heading_anchors(johto: str) -> dict[str, str]:
    anchors: dict[str, str] = {}
    if "luvun otsikko" not in johto or "§:n edelle" not in johto:
        return anchors
    for match in _CHAPTER_HEADING_ANCHOR_RE.finditer(johto):  # lawvm-regex: owning_parser chapter-heading anchor over the amendment's own johtolause (optional E3 johto-anchor consolidation)
        section_label = _section_label_from_num_text(match.group("section"))
        chapter_label = _norm_num_token(match.group("chapter")).removesuffix("luku")
        if section_label and chapter_label:
            anchors[chapter_label] = section_label
    for match in _NEW_CHAPTER_AND_HEADING_ANCHOR_RE.finditer(johto):  # lawvm-regex: owning_parser new-chapter+heading anchor over own johtolause (optional E3 johto-anchor consolidation)
        section_label = _section_label_from_num_text(match.group("section"))
        chapter_label = _norm_num_token(match.group("chapter")).removesuffix("luku")
        if section_label and chapter_label:
            anchors[chapter_label] = section_label
    return anchors


def _unnumbered_chapter_heading_anchor_labels(johto: str) -> frozenset[str]:
    if "luvun otsikko" not in johto or "§:n edelle" not in johto:
        return frozenset()
    labels = {
        _section_label_from_num_text(match.group("section"))
        for match in _UNNUMBERED_CHAPTER_HEADING_ANCHOR_RE.finditer(johto)  # lawvm-regex: owning_parser unnumbered chapter-heading anchor over own johtolause (optional E3 johto-anchor consolidation)
    }
    for match in _UNNUMBERED_CHAPTER_HEADING_ANCHOR_PHRASE_RE.finditer(johto):  # lawvm-regex: owning_parser unnumbered chapter-heading phrase anchor over own johtolause (optional E3 johto-anchor consolidation)
        labels.update(_chapter_heading_anchor_list_labels_before(johto[: match.start()]))
    return frozenset(label for label in labels if label)


def _chapter_heading_anchor_list_labels_before(prefix: str) -> tuple[str, ...]:
    stripped_prefix = prefix.rstrip()
    tokens = list(_ANCHOR_LIST_TOKEN_RE.finditer(stripped_prefix))  # lawvm-regex: owning_parser anchor-list tokenizer over a johtolause-derived prefix (optional E3 johto-anchor consolidation)
    if not tokens:
        return ()

    suffix_tokens: list[str] = []
    expected_end = len(stripped_prefix)
    for token in reversed(tokens):
        if stripped_prefix[token.end() : expected_end].strip():
            break
        suffix_tokens.append(token.group(0))
        expected_end = token.start()
    suffix_tokens.reverse()

    labels: list[str] = []
    expect_label = True
    saw_separator = False
    for token in suffix_tokens:
        token_norm = token.lower()
        is_separator = token_norm == "," or token_norm == "ja"
        if expect_label:
            if is_separator:
                return ()
            labels.append(_section_label_from_num_text(token))
            expect_label = False
            continue
        if not is_separator:
            return ()
        saw_separator = True
        expect_label = True
    if expect_label or not saw_separator:
        return ()
    return tuple(label for label in labels if label)


def _chapter_key(label: str) -> str:
    return _norm_num_token(label).removesuffix("luku")


def _part_key(label: str | None) -> str:
    if not label:
        return ""
    return _norm_num_token(label).removesuffix("osa").removesuffix("osasto")


def _source_chapter_label_occurrences(
    source_chapters: tuple[SourceChapter, ...],
    source_pseudo_chapters: tuple[SourcePseudoChapter, ...] = (),
) -> dict[str, int]:
    """Count every declared occurrence of each chapter label.

    A label that occurs more than once - across parts, or twice in one part,
    or as a pseudo-chapter marker - cannot be selected by an unqualified
    johtolause clause.
    """
    counts: dict[str, int] = {}
    for chapter in source_chapters:
        counts[chapter.chapter_label] = counts.get(chapter.chapter_label, 0) + 1
    for pseudo in source_pseudo_chapters:
        counts[pseudo.chapter_label] = counts.get(pseudo.chapter_label, 0) + 1
    return counts


def _source_chapter_label_parts(
    source_chapters: tuple[SourceChapter, ...],
    source_pseudo_chapters: tuple[SourcePseudoChapter, ...] = (),
) -> dict[str, tuple[str, ...]]:
    """Return every declared enclosing part for each chapter label."""
    parts: dict[str, list[str]] = {}
    for chapter in source_chapters:
        parts.setdefault(chapter.chapter_label, []).append(chapter.part_label)
    for pseudo in source_pseudo_chapters:
        parts.setdefault(pseudo.chapter_label, []).append(pseudo.part_label)
    return {label: tuple(owners) for label, owners in parts.items()}


def _target_bound_chapter_declaration(
    part_label: str,
    chapter_label: str,
    declaration_parts: dict[str, tuple[str, ...]],
) -> bool:
    """Return whether the target scope selects one source declaration.

    A single body-level declaration is the existing unscoped source relation;
    a typed part may inherit it.  Once the source has competing declarations,
    only one declaration in the typed target part binds the transfer.
    """
    owners = declaration_parts[chapter_label] if chapter_label in declaration_parts else ()
    if len(owners) == 1:
        return owners[0] == "" or owners[0] == part_label
    return bool(part_label) and owners.count(part_label) == 1


def _partition_required_real_chapters(
    required_labels: set[tuple[str, str]],
    *,
    occurrences: dict[str, int],
    declaration_parts: dict[str, tuple[str, ...]],
) -> tuple[set[tuple[str, str]], tuple[ChapterMembershipResidual, ...]]:
    """Apply the source-label occurrence census to required chapter shells.

    A required label declared more than once cannot be bound by payload order.
    Withhold the shell unless the operation target's own part uniquely selects
    one declaration; in that case bind it explicitly and retain a named
    chosen-declaration residual with the competing owners.
    """
    creatable: set[tuple[str, str]] = set()
    residuals: list[ChapterMembershipResidual] = []
    for part_label, chapter_label in sorted(required_labels):
        occurrence_count = occurrences.get(chapter_label, 0)
        if occurrence_count <= 1:
            creatable.add((part_label, chapter_label))
            continue
        if chapter_label not in declaration_parts:
            raise ValueError(
                "chapter declaration part census missing counted label "
                f"{chapter_label!r}"
            )
        owner_labels = declaration_parts[chapter_label]
        owners = ",".join(
            f"{owner_part or '-'}/{chapter_label}" for owner_part in owner_labels
        )
        if _target_bound_chapter_declaration(
            part_label,
            chapter_label,
            declaration_parts,
        ):
            creatable.add((part_label, chapter_label))
            residuals.append(
                ChapterMembershipResidual(
                    section_label="",
                    part_label=part_label,
                    chapter_label=chapter_label,
                    reason=(
                        ChapterMembershipSkipReason
                        .TARGET_BOUND_CHAPTER_DECLARATION
                    ),
                    detail=(
                        "chapter shell bound by the operation target's part "
                        f"{part_label!r}: chapter label declared "
                        f"{occurrence_count} times; competing owners={owners}"
                    ),
                )
            )
            continue
        residuals.append(
            ChapterMembershipResidual(
                section_label="",
                part_label=part_label,
                chapter_label=chapter_label,
                reason=ChapterMembershipSkipReason.AMBIGUOUS_CHAPTER_SCOPE,
                detail=(
                    "chapter shell withheld: chapter label declared "
                    f"{occurrence_count} times across source real and pseudo "
                    f"declarations; competing owners={owners}"
                ),
            )
        )
    return creatable, tuple(residuals)


def _resolved_transfer_ops(
    resolved: "tuple[ResolvedOp, ...] | list[ResolvedOp]",
) -> tuple["ResolvedOp", ...]:
    """Return section operations carrying the canonical transfer facts."""
    return tuple(
        rop
        for rop in resolved
        if rop.target_unit_kind == "section"
        and (
            (
                rop.move_clause_target_unit_kind == "chapter"
                and bool(rop.move_clause_target_chapter)
            )
            or bool(rop.body_chapter_move_from)
        )
    )


def _resolved_target_part_chapter(rop: "ResolvedOp") -> tuple[str, str]:
    address = rop.resolved_target_address
    if address is None:
        return "", ""
    labels = {kind: label for kind, label in address.path}
    return _part_key(labels.get("part")), _chapter_key(labels.get("chapter", ""))


def _resolved_transfer_source_scope(
    rop: "ResolvedOp",
) -> tuple[bool, str, str, bool]:
    """Return (part-stated, part, chapter, scope-stated) from the source target."""
    if rop.body_chapter_move_from:
        return False, "", _chapter_key(rop.body_chapter_move_from), True
    part, chapter = _resolved_target_part_chapter(rop)
    return bool(part), part, chapter, bool(part or chapter)


def _resolved_transfer_destination_candidates(
    source_chapters: tuple[SourceChapter, ...],
    source_pseudo_chapters: tuple[SourcePseudoChapter, ...],
    resolved: "tuple[ResolvedOp, ...] | list[ResolvedOp]",
) -> dict[str, set[tuple[str, str]]]:
    """Census typed move destinations without copying their source claims.

    The operation remains the authority carrier.  This index only derives the
    declaration population needed to decide whether its destination chapter is
    unique; it never reads or reparses the johtolause text.
    """
    declared_by_chapter: dict[str, set[tuple[str, str]]] = {}
    for chapter in source_chapters:
        declared_by_chapter.setdefault(chapter.chapter_label, set()).add(
            (_part_key(chapter.part_label), _chapter_key(chapter.chapter_label))
        )
    for pseudo in source_pseudo_chapters:
        declared_by_chapter.setdefault(pseudo.chapter_label, set()).add(
            (_part_key(pseudo.part_label), _chapter_key(pseudo.chapter_label))
        )

    candidates: dict[str, set[tuple[str, str]]] = {}
    for rop in _resolved_transfer_ops(resolved):
        section = _norm_num_token(rop.resolved_target_section_label or "")
        if not section:
            continue
        target_part, target_chapter = _resolved_target_part_chapter(rop)
        if rop.body_chapter_move_from:
            destination = (target_part, target_chapter)
            if destination[1]:
                candidates.setdefault(section, set()).add(destination)
            continue
        destination_chapter = _chapter_key(rop.move_clause_target_chapter or "")
        if not destination_chapter:
            continue
        destination_address = rop.resolved_destination_address
        destination_labels = (
            {kind: label for kind, label in destination_address.path}
            if destination_address is not None
            else {}
        )
        destination_part = _part_key(
            rop.move_clause_target_part or destination_labels.get("part")
        )
        if destination_part:
            destinations = {
                (destination_part, destination_chapter)
            }
        elif target_part:
            # A chapter-only move tail inherits the source part when the
            # source relation named one.  A payload declaration under an
            # unrelated first part must not choose the destination by source
            # document order.
            destinations = {(target_part, destination_chapter)}
        else:
            declared = (
                declared_by_chapter[destination_chapter]
                if destination_chapter in declared_by_chapter
                else set()
            )
            # With no source or destination part, a single source declaration
            # may establish the enclosing part.  No declaration, or more than
            # one declaration, leaves the destination unbound.
            destinations = declared
        candidates.setdefault(section, set()).update(destinations)
    return candidates


def _qualified_resolved_move_destinations(
    source_chapters: tuple[SourceChapter, ...],
    source_pseudo_chapters: tuple[SourcePseudoChapter, ...],
    resolved: "tuple[ResolvedOp, ...] | list[ResolvedOp]",
) -> dict[str, tuple[str, str]]:
    declaration_parts = _source_chapter_label_parts(
        source_chapters, source_pseudo_chapters
    )
    candidates = _resolved_transfer_destination_candidates(
        source_chapters, source_pseudo_chapters, resolved
    )
    qualified: dict[str, tuple[str, str]] = {}
    for section, destinations in candidates.items():
        if len(destinations) != 1:
            continue
        destination = next(iter(destinations))
        part_label, chapter_label = destination
        if part_label:
            if not _target_bound_chapter_declaration(
                part_label,
                chapter_label,
                declaration_parts,
            ):
                continue
        elif (
            chapter_label not in declaration_parts
            or len(declaration_parts[chapter_label]) != 1
        ):
            continue
        qualified[section] = destination
    return qualified


def _transfer_ops_for_destination(
    transfer_ops: tuple["ResolvedOp", ...],
    *,
    section_label: str,
    destination: tuple[str, str],
    qualified_destinations: dict[str, tuple[str, str]],
) -> tuple["ResolvedOp", ...]:
    if qualified_destinations.get(section_label) != destination:
        return ()
    return tuple(
        rop
        for rop in transfer_ops
        if _norm_num_token(rop.resolved_target_section_label or "") == section_label
    )


def _transfer_op_ids(ops: tuple["ResolvedOp", ...]) -> tuple[str, ...]:
    return tuple(dict.fromkeys(rop.op_id for rop in ops if rop.op_id))


def _preflight_required_transfer_residuals(
    state: "ReplayState",
    source_chapters: tuple[SourceChapter, ...],
    source_pseudo_chapters: tuple[SourcePseudoChapter, ...],
    resolved: "tuple[ResolvedOp, ...] | list[ResolvedOp]",
) -> tuple[ChapterMembershipResidual, ...]:
    """Account every typed transfer before source-population traversal.

    A transfer's required disposition is owned by its typed source and
    destination bindings, not by whether the source label happens to be live
    or whether a source XML chapter loop has anything to visit.  This
    preflight therefore establishes the required residual for an unbound
    destination, competing source scope, or unavailable source before the
    chapter-shell and flat-section passes can return early.

    Destination occupancy is intentionally left to the post-precreation
    migration pass: only that pass has the destination chapter shells in the
    same state in which it will perform the move.
    """
    transfer_ops = _resolved_transfer_ops(resolved)
    if not transfer_ops:
        return ()
    transfer_ops_by_section: dict[str, tuple[ResolvedOp, ...]] = {}
    for rop in transfer_ops:
        section_label = _norm_num_token(rop.resolved_target_section_label or "")
        if not section_label:
            continue
        transfer_ops_by_section.setdefault(section_label, ())
        transfer_ops_by_section[section_label] = (
            *transfer_ops_by_section[section_label],
            rop,
        )

    destination_candidates = _resolved_transfer_destination_candidates(
        source_chapters, source_pseudo_chapters, resolved
    )
    qualified_destinations = _qualified_resolved_move_destinations(
        source_chapters, source_pseudo_chapters, resolved
    )
    residuals: list[ChapterMembershipResidual] = []
    for section_label in sorted(transfer_ops_by_section, key=_tops.default_label_sort_key):
        section_ops = transfer_ops_by_section[section_label]
        candidates = (
            destination_candidates[section_label]
            if section_label in destination_candidates
            else set()
        )
        operation_ids = _transfer_op_ids(section_ops)
        destination = qualified_destinations.get(section_label)
        if destination is None:
            reason = (
                ChapterMembershipSkipReason.AMBIGUOUS_MOVE_DESTINATION
                if len(candidates) > 1
                else ChapterMembershipSkipReason.MOVE_DESTINATION_NOT_BOUND
            )
            candidate_detail = ",".join(
                f"{part or '-'}/{chapter}"
                for part, chapter in sorted(candidates)
            )
            residuals.append(
                ChapterMembershipResidual(
                    section_label=section_label,
                    part_label=(next(iter(candidates))[0] if len(candidates) == 1 else ""),
                    chapter_label=(next(iter(candidates))[1] if len(candidates) == 1 else ""),
                    reason=reason,
                    detail=(
                        (
                            "competing transfer destinations="
                            if len(candidates) > 1
                            else "typed transfer destination has no unique source declaration: "
                        )
                        + (candidate_detail or "-")
                    ),
                    owning_op_ids=operation_ids,
                    required_transfer=True,
                )
            )
            continue

        source_scopes = {
            _resolved_transfer_source_scope(rop)[:3]
            for rop in section_ops
            if _resolved_transfer_source_scope(rop)[3]
        }
        if len(source_scopes) > 1:
            residuals.append(
                ChapterMembershipResidual(
                    section_label=section_label,
                    part_label=destination[0],
                    chapter_label=destination[1],
                    reason=ChapterMembershipSkipReason.AMBIGUOUS_MOVE_DESTINATION,
                    detail="competing transfer operations name different source scopes",
                    owning_op_ids=operation_ids,
                    required_transfer=True,
                )
            )
            continue

        if source_scopes:
            source_part_stated, source_part, source_chapter = next(
                iter(source_scopes)
            )
            source_paths = _paths_at_source(
                state,
                section_label,
                source_part=source_part,
                source_chapter=source_chapter,
                source_part_stated=source_part_stated,
            )
            source_detail = (
                f"source="
                f"{source_part + '/' if source_part_stated else ''}"
                f"{source_chapter}/{section_label}; "
                f"candidate_paths={','.join(_path_text(path) for path in source_paths) or '-'}"
            )
        else:
            source_paths = _paths_outside_destination(
                state,
                section_label,
                dest_part=destination[0],
                dest_chapter=destination[1],
            )
            source_detail = (
                "source scope unstated; candidate paths outside destination="
                + ",".join(_path_text(path) for path in source_paths)
            )
        if len(source_paths) == 1:
            continue
        residuals.append(
            ChapterMembershipResidual(
                section_label=section_label,
                part_label=destination[0],
                chapter_label=destination[1],
                reason=ChapterMembershipSkipReason.MOVE_SOURCE_UNAVAILABLE,
                detail=source_detail,
                owning_op_ids=operation_ids,
                required_transfer=True,
            )
        )
    return tuple(residuals)


def _live_section_paths(
    state: "ReplayState",
    section_label: str,
) -> tuple[TreePath, ...]:
    key = ("section", _tops.normalized_label_key(section_label))
    paths = live_provision_paths(state.provision_index, key)
    return tuple(tuple(path) for path in paths)


def _path_part_chapter(path: TreePath) -> tuple[str, str]:
    labels = {kind: label for kind, label in path if label}
    return _part_key(labels.get("part")), _chapter_key(labels.get("chapter", ""))


def _paths_at_source(
    state: "ReplayState",
    section_label: str,
    *,
    source_part: str,
    source_chapter: str,
    source_part_stated: bool,
) -> tuple[TreePath, ...]:
    """Return every live occurrence at the named source scope."""
    source_chapter_key = _chapter_key(source_chapter)
    source_part_key = _part_key(source_part)
    return tuple(
        path
        for path in _live_section_paths(state, section_label)
        if (not source_chapter_key or _path_part_chapter(path)[1] == source_chapter_key)
        and (
            not source_part_stated
            or _path_part_chapter(path)[0] == source_part_key
        )
    )


def _paths_outside_destination(
    state: "ReplayState",
    section_label: str,
    *,
    dest_part: str,
    dest_chapter: str,
) -> tuple[TreePath, ...]:
    """Return all occupants outside the exact destination scope."""
    destination_part = _part_key(dest_part)
    destination_chapter = _chapter_key(dest_chapter)
    paths: list[TreePath] = []
    for path in _live_section_paths(state, section_label):
        part, chapter = _path_part_chapter(path)
        if part == destination_part and chapter == destination_chapter:
            continue
        paths.append(path)
    return tuple(paths)


def _part_label_for_element(el: etree._Element) -> str:
    parent = el.getparent() if hasattr(el, "getparent") else None
    while parent is not None:
        if _tag(parent) == "part":
            part_num = parent.find("{*}num")
            if part_num is not None and part_num.text:
                raw = _norm_num_token(part_num.text.strip())
                raw = raw.removesuffix("osasto").removesuffix("osa")
                arabic = _roman_label_to_arabic(raw)
                return str(arabic) if arabic is not None else raw
        parent = parent.getparent() if hasattr(parent, "getparent") else None
    return ""


def _globally_unique_chapter_path(
    state: "ReplayState",
    chapter_label: str,
) -> tuple[tuple[str, str], ...] | None:
    """Return a path only when exactly one chapter carries this label tree-wide.

    Callers use this census to recognize an existing chapter outside an
    explicit scope.  It is never itself an explicit-scope match: the caller
    must preserve that scope or emit its existing withholding/residual.
    """
    matches = _tops.find_all(
        state.ir, "chapter", chapter_label, label_index=state.provision_index
    )
    if len(matches) == 1:
        return tuple(matches[0])
    return None


def _find_scoped_chapter_path(
    state: "ReplayState",
    chapter_label: str,
    part_label: str,
    *,
    bound_part_path: TreePath | None = None,
) -> tuple[tuple[str, str], ...] | None:
    """Find a chapter without widening an explicit part scope.

    An explicit part is a legal-address binding.  A tree-wide chapter match
    cannot satisfy that binding, even when the label happens to be unique.
    An unscoped source declaration is usable only when its chapter label is
    globally unique; duplicate labels remain unresolved instead of selecting
    the first tree occurrence.
    """
    matches = _chapter_paths_in_part(
        state,
        chapter_label,
        part_label,
        bound_part_path=bound_part_path,
    )
    return tuple(matches[0]) if len(matches) == 1 else None


def _chapter_paths_in_part(
    state: "ReplayState",
    chapter_label: str,
    part_label: str,
    *,
    bound_part_path: TreePath | None = None,
) -> tuple[tuple[tuple[str, str], ...], ...]:
    """Return all normalized chapter paths in one explicit part scope."""
    candidates = chapter_candidate_paths_for_write(
        state.ir,
        chapter_label,
        target_part=part_label or None,
        provision_index=state.provision_index,
    )
    if bound_part_path is not None:
        return tuple(
            chapter_path
            for chapter_path in candidates
            if len(chapter_path) > len(bound_part_path)
            and chapter_path[: len(bound_part_path)] == bound_part_path
        )
    return candidates


def _part_path_for_section(path: TreePath) -> TreePath:
    """Return the physical part walk already admitted by a source section."""
    for index, (kind, _label) in enumerate(path):
        if kind == "part":
            return tuple(path[: index + 1])
    return ()


def _transfer_is_source_relative(ops: tuple["ResolvedOp", ...]) -> bool:
    """Whether every transfer owner carries a chapter-only move destination."""
    if not ops:
        return False
    for rop in ops:
        if rop.move_clause_target_unit_kind != "chapter":
            return False
        move_destination = rop.op.lo.move_destination if rop.op.lo is not None else None
        if rop.move_clause_target_part or (
            move_destination is not None
            and any(kind == "part" for kind, _label in move_destination.path)
        ):
            return False
    return True


def _bound_write_walk(tree: IRNode, path: TreePath) -> tuple[int, ...] | None:
    """Bind one complete physical occurrence for a structural write."""
    try:
        return _tops._bind_walk(tree, _tops._as_path(path), refuse_duplicates=True)
    except _tops.AmbiguousLookupError:
        return None


def _source_relative_destination_walk(
    tree: IRNode,
    source_walk: tuple[int, ...],
    destination_chapter: str,
) -> tuple[int, ...] | None:
    """Bind a chapter below the physical part that owns the source section."""
    bound_source_path = _tops._path_at_walk(tree, source_walk)
    part_index = next(
        (index for index, (kind, _label) in enumerate(bound_source_path) if kind == "part"),
        None,
    )
    if part_index is None:
        return None
    part_walk = source_walk[: part_index + 1]
    part_node = _tops._node_at(tree, part_walk)
    candidates = tuple(_tops.find_all(part_node, "chapter", destination_chapter))
    exact = tuple(
        path
        for path in candidates
        if next(
            (label for kind, label in reversed(path) if kind == "chapter"),
            None,
        )
        == destination_chapter
    )
    if len(exact) == 1:
        relative_path = exact[0]
    elif len(exact) > 1 or len(candidates) != 1:
        return None
    else:
        relative_path = candidates[0]
    relative_walk = _bound_write_walk(part_node, relative_path)
    if relative_walk is None:
        return None
    return part_walk + relative_walk


def _move_bound_section(
    tree: IRNode,
    source_walk: tuple[int, ...],
    destination_walk: tuple[int, ...],
    moving_node: IRNode,
) -> IRNode:
    """Move a section between already-bound physical chapter walks."""
    moved, _destination_after_walk = _tops._move_content_at_bound_walks(
        tree,
        source_walk,
        destination_walk,
        moving_node,
        sort_key_fn=_tops.default_label_sort_key,
    )
    return moved


def _globally_unique_chapter_conflicts_with_part(
    state: "ReplayState",
    chapter_label: str,
    part_label: str,
) -> bool:
    """Report a unique same-label chapter outside an explicit source part.

    This is an absence guard, not a recovery lookup.  Without a typed
    source-bound relocation witness, a unique chapter in another part cannot
    satisfy the explicit part; callers preserve the missing exact binding.
    """
    if not part_label:
        return False
    existing = _globally_unique_chapter_path(state, chapter_label)
    if existing is None:
        return False
    part_path = find_unique_part_path_for_write(
        state.ir,
        part_label,
        provision_index=state.provision_index,
    )
    return part_path is None or not (
        len(existing) > len(part_path) and existing[: len(part_path)] == part_path
    )


def state_has_scoped_chapter(
    state: "ReplayState",
    part_label: str,
    chapter_label: str,
) -> bool:
    return _find_scoped_chapter_path(state, chapter_label, part_label) is not None


def precreate_apply_chapters(
    request: PrecreateApplyChaptersRequest,
) -> PrecreateApplyChaptersResult:
    """Pre-create real and pseudo chapters needed by section-level apply ops."""
    transfer_residuals = _preflight_required_transfer_residuals(
        request.state,
        request.source_chapters,
        request.source_pseudo_chapters,
        request.resolved,
    )
    if request.vts_ops_enrich_done:
        return PrecreateApplyChaptersResult(
            state=request.state,
            real_chapter_refs=(),
            pseudo_chapter_refs=(),
            membership_migrations=(),
            membership_residuals=transfer_residuals,
        )
    source_chapters = request.source_chapters
    source_pseudo_chapters = request.source_pseudo_chapters
    if not source_chapters and not source_pseudo_chapters:
        return PrecreateApplyChaptersResult(
            state=request.state,
            real_chapter_refs=(),
            pseudo_chapter_refs=(),
            membership_migrations=(),
            membership_residuals=transfer_residuals,
        )

    chapterization_labels = _chapterization_required_labels(
        request.state,
        source_chapters,
        source_pseudo_chapters,
        request.johto,
    )
    move_destinations = _qualified_resolved_move_destinations(
        source_chapters,
        source_pseudo_chapters,
        request.resolved,
    )
    blocked_transfer_sections = {
        residual.section_label
        for residual in transfer_residuals
        if residual.required_transfer and residual.section_label
    }
    blocked_transfer_op_ids = {
        op_id
        for residual in transfer_residuals
        if residual.required_transfer
        for op_id in residual.owning_op_ids
    }
    required_real_chapters = {
        (
            _norm_num_token(rop.resolved_target_scope_part_label or "")
            if rop.resolved_target_scope_part_label
            else "",
            rop.resolved_target_chapter_label,
        )
        for rop in request.resolved
        if rop.target_unit_kind == "section"
        and rop.resolved_target_chapter_label
        and not (
            _norm_num_token(rop.resolved_target_section_label or "")
            in blocked_transfer_sections
            and (not rop.op_id or rop.op_id in blocked_transfer_op_ids)
        )
        and not state_has_scoped_chapter(
            request.state,
            (
                _norm_num_token(rop.resolved_target_scope_part_label or "")
                if rop.resolved_target_scope_part_label
                else ""
            ),
            rop.resolved_target_chapter_label,
        )
    }
    required_real_chapters.update(
        destination
        for section_label, destination in move_destinations.items()
        if section_label not in blocked_transfer_sections
        if not state_has_scoped_chapter(request.state, *destination)
    )
    required_real_chapters.update(chapterization_labels)
    source_chapter_label_occurrences = _source_chapter_label_occurrences(
        source_chapters, source_pseudo_chapters
    )
    source_chapter_declaration_parts = _source_chapter_label_parts(
        source_chapters, source_pseudo_chapters
    )
    target_bound_destination_refs = frozenset(
        destination
        for destination in move_destinations.values()
        if _target_bound_chapter_declaration(
            destination[0],
            destination[1],
            source_chapter_declaration_parts,
        )
    )
    (
        required_real_chapters,
        chapter_scope_residuals,
    ) = _partition_required_real_chapters(
        required_real_chapters,
        occurrences=source_chapter_label_occurrences,
        declaration_parts=source_chapter_declaration_parts,
    )
    real_chapters = _pre_create_source_chapters(
        request.state,
        request.amendment_id,
        source_chapters,
        required_labels=required_real_chapters,
        typed_destination_refs=frozenset(
            destination
            for destination in move_destinations.values()
            if destination[0]
        ),
    )
    pseudo_chapters = _pre_create_source_pseudo_marker_chapters(
        real_chapters.state,
        request.amendment_id,
        source_pseudo_chapters,
        label_occurrences=source_chapter_label_occurrences,
        typed_destination_refs=frozenset(
            destination
            for destination in move_destinations.values()
            if destination[0]
        ),
        target_bound_refs=target_bound_destination_refs,
    )
    (
        migrated_state,
        membership_migrations,
        membership_residuals,
    ) = _migrate_flat_sections_into_source_chapters(
        pseudo_chapters.state,
        source_chapters,
        source_pseudo_chapters,
        request.johto,
        created_refs=real_chapters.created_refs,
        resolved=request.resolved,
        preflight_transfer_residuals=transfer_residuals,
    )
    return PrecreateApplyChaptersResult(
        state=migrated_state,
        real_chapter_refs=real_chapters.created_refs,
        pseudo_chapter_refs=pseudo_chapters.created_refs,
        membership_migrations=membership_migrations,
        membership_residuals=(
            *chapter_scope_residuals,
            *pseudo_chapters.membership_residuals,
            *membership_residuals,
        ),
    )


def _chapterization_required_labels(
    state: "ReplayState",
    source_chapters: tuple[SourceChapter, ...],
    source_pseudo_chapters: tuple[SourcePseudoChapter, ...],
    johto: str,
) -> set[tuple[str, str]]:
    anchors = _chapter_heading_anchors(johto)
    unnumbered_anchor_labels = _unnumbered_chapter_heading_anchor_labels(johto)
    if not anchors and not unnumbered_anchor_labels:
        return set()
    occurrences = _source_chapter_label_occurrences(
        source_chapters, source_pseudo_chapters
    )
    required: set[tuple[str, str]] = set()
    for chapter in source_chapters:
        if occurrences.get(chapter.chapter_label, 0) > 1:
            continue
        source_start_label = chapter.section_labels[0] if chapter.section_labels else ""
        if (
            chapter.chapter_label not in anchors
            and source_start_label not in unnumbered_anchor_labels
        ):
            continue
        if state_has_scoped_chapter(state, chapter.part_label, chapter.chapter_label):
            continue
        required.add((chapter.part_label, chapter.chapter_label))
    return required


def _chapter_start_labels(
    *,
    source_chapters: tuple[SourceChapter, ...],
    source_pseudo_chapters: tuple[SourcePseudoChapter, ...],
    johto: str,
    created_refs: tuple[ChapterRef, ...],
    resolved: "tuple[ResolvedOp, ...] | list[ResolvedOp]" = (),
) -> tuple[tuple[str, str, str], ...]:
    created = {(ref.part_label, ref.chapter_label) for ref in created_refs}
    anchors = _chapter_heading_anchors(johto)
    unnumbered_anchor_labels = _unnumbered_chapter_heading_anchor_labels(johto)
    move_destinations = _qualified_resolved_move_destinations(
        source_chapters, source_pseudo_chapters, resolved
    )
    declaration_parts = _source_chapter_label_parts(
        source_chapters, source_pseudo_chapters
    )
    occurrences = _source_chapter_label_occurrences(
        source_chapters, source_pseudo_chapters
    )
    move_destination_refs = set(move_destinations.values())
    target_bound_refs = {
        destination
        for destination in move_destination_refs
        if _target_bound_chapter_declaration(
            destination[0], destination[1], declaration_parts
        )
    }
    if not created and not move_destination_refs:
        return ()
    starts: list[tuple[str, str, str]] = []
    for chapter in source_chapters:
        chapter_ref = (chapter.part_label, chapter.chapter_label)
        if not chapter.part_label:
            inherited_refs = {
                ref
                for ref in move_destination_refs
                if ref[1] == chapter.chapter_label and ref[0]
            }
            if len(inherited_refs) == 1:
                chapter_ref = next(iter(inherited_refs))
        if (
            occurrences.get(chapter.chapter_label, 0) > 1
            and chapter_ref not in target_bound_refs
        ):
            continue
        explicit_existing_move = (
            chapter_ref in move_destination_refs and chapter_ref not in created
        )
        if chapter_ref not in created and not explicit_existing_move:
            continue
        start_label = anchors.get(chapter.chapter_label)
        if (
            start_label is None
            and chapter.section_labels
            and chapter.section_labels[0] in unnumbered_anchor_labels
        ):
            start_label = chapter.section_labels[0]
        if start_label is None and chapter.section_labels:
            start_label = chapter.section_labels[0]
        if start_label:
            starts.append((chapter_ref[0], chapter_ref[1], start_label))
    return tuple(starts)


def _chapter_for_section_label(
    section_label: str,
    starts: tuple[tuple[str, str, str], ...],
) -> tuple[str, str] | None:
    section_key = _tops.default_label_sort_key(section_label)
    sorted_starts = sorted(starts, key=lambda item: _tops.default_label_sort_key(item[2]))
    selected: tuple[str, str] | None = None
    for part_label, chapter_label, start_label in sorted_starts:
        if _tops.default_label_sort_key(start_label) <= section_key:
            selected = (part_label, chapter_label)
        else:
            break
    return selected


def _find_direct_flat_section_path(
    tree: IRNode,
    section_label: str,
) -> TreePath | None:
    parent_path = _tops.find_provisions_parent(tree) or ()
    parent = _tops.resolve(tree, parent_path) if parent_path else tree
    if parent is None:
        return None
    for child in parent.children:
        if child.kind is not IRNodeKind.SECTION or not child.label:
            continue
        if _norm_num_token(child.label) == section_label:
            return tuple(parent_path) + (("section", child.label),)
    return None


def _find_unique_section_path_outside_chapter(
    state: "ReplayState",
    section_label: str,
    *,
    destination_chapter: str,
    destination_part: str,
) -> TreePath | None:
    matches = [
        tuple(path)
        for path in (state.provision_index[("section", _tops.normalized_label_key(section_label))] if ("section", _tops.normalized_label_key(section_label)) in state.provision_index else [])
    ]
    filtered: list[TreePath] = []
    for path in matches:
        labels = {kind: label for kind, label in path if label}
        if labels.get("chapter") == destination_chapter and labels.get("part", "") == destination_part:
            continue
        filtered.append(path)
    if len(filtered) == 1:
        return filtered[0]
    return None


def _first_section_label(node: IRNode) -> str:
    for child in node.children:
        if child.kind is IRNodeKind.SECTION and child.label:
            return _norm_num_token(child.label)
    return ""


def _existing_chapter_start_labels(tree: IRNode) -> tuple[str, ...]:
    starts: list[str] = []

    def walk(node: IRNode) -> None:
        if node.kind is IRNodeKind.CHAPTER:
            first = _first_section_label(node)
            if first:
                starts.append(first)
        for child in node.children:
            walk(child)

    walk(tree)
    return tuple(starts)


def _existing_chapter_start_successors(tree: IRNode) -> dict[str, str]:
    successors: dict[str, str] = {}
    ambiguous_starts: set[str] = set()

    def walk(node: IRNode) -> None:
        if node.kind is IRNodeKind.CHAPTER:
            section_labels = [
                _norm_num_token(child.label)
                for child in node.children
                if child.kind is IRNodeKind.SECTION and child.label
            ]
            if len(section_labels) >= 2:
                first, second = section_labels[0], section_labels[1]
                if first in successors and successors[first] != second:
                    ambiguous_starts.add(first)
                else:
                    successors[first] = second
        for child in node.children:
            walk(child)

    walk(tree)
    for label in ambiguous_starts:
        successors.pop(label, None)
    return successors


def _next_start_after(
    start_label: str,
    starts: tuple[tuple[str, str, str], ...],
    existing_chapter_starts: tuple[str, ...],
    existing_chapter_start_successors: dict[str, str],
) -> str:
    start_key = _tops.default_label_sort_key(start_label)
    candidates = [
        label
        for _part_label, _chapter_label, label in starts
        if _tops.default_label_sort_key(label) > start_key
    ]
    successor = existing_chapter_start_successors.get(start_label)
    if successor and _tops.default_label_sort_key(successor) > start_key:
        candidates.append(successor)
    candidates.extend(
        label
        for label in existing_chapter_starts
        if _tops.default_label_sort_key(label) > start_key
    )
    if not candidates:
        return ""
    return min(candidates, key=_tops.default_label_sort_key)


def _section_label_is_in_chapter_span(
    section_label: str,
    *,
    start_label: str,
    next_start_label: str,
) -> bool:
    section_key = _tops.default_label_sort_key(section_label)
    if section_key < _tops.default_label_sort_key(start_label):
        return False
    if next_start_label and section_key >= _tops.default_label_sort_key(next_start_label):
        return False
    return True


def _chapter_has_section(
    tree: IRNode,
    chapter_path: TreePath,
    section_label: str,
) -> bool:
    chapter = _tops.resolve(tree, chapter_path)
    if chapter is None:
        return False
    return any(
        child.kind is IRNodeKind.SECTION
        and child.label
        and _norm_num_token(child.label) == section_label
        for child in chapter.children
    )


def _flat_section_labels(tree: IRNode) -> tuple[str, ...]:
    parent_path = _tops.find_provisions_parent(tree) or ()
    parent = _tops.resolve(tree, parent_path) if parent_path else tree
    if parent is None:
        return ()
    labels = [
        _norm_num_token(child.label)
        for child in parent.children
        if child.kind is IRNodeKind.SECTION and child.label
    ]
    return tuple(label for label in labels if label)


def _has_live_section(state: "ReplayState", section_label: str) -> bool:
    key = ("section", _tops.normalized_label_key(section_label))
    return bool(state.provision_index.get(key))


def withheld_ops_for_unresolved_transfers(
    resolved: "tuple[ResolvedOp, ...] | list[ResolvedOp]",
    residuals: tuple[ChapterMembershipResidual, ...],
) -> tuple["ResolvedOp", ...]:
    """Return owning operations for required transfer residuals.

    Operation ids are the primary custody binding.  The target projection is
    only a typed fallback for legacy resolved rows that have no operation id;
    it is still constrained to the residual's exact part/chapter/section.
    """
    required = tuple(residual for residual in residuals if residual.required_transfer)
    if not required:
        return ()
    withheld: list[ResolvedOp] = []
    for rop in resolved:
        op_id = rop.op_id or ""
        if op_id:
            if any(op_id in residual.owning_op_ids for residual in required):
                withheld.append(rop)
            # A bound operation id is authoritative for custody.  Do not use
            # a coincident target projection to withhold a different operation
            # sharing the same destination.
            continue
        section = _norm_num_token(rop.resolved_target_section_label or "")
        if rop.body_chapter_move_from:
            chapter = _chapter_key(rop.resolved_target_chapter_label or "")
            part = _part_key(rop.resolved_target_part_label)
        else:
            chapter = _chapter_key(rop.move_clause_target_chapter or "")
            part = _part_key(
                rop.move_clause_target_part or rop.resolved_target_part_label
            )
        for residual in required:
            if rop.target_unit_kind != "section" or not section or not chapter:
                continue
            if section != residual.section_label:
                continue
            if chapter != _chapter_key(residual.chapter_label):
                continue
            if residual.part_label and part != _part_key(residual.part_label):
                continue
            withheld.append(rop)
            break
    return tuple(withheld)


def _migrate_flat_sections_into_source_chapters(
    state: "ReplayState",
    source_chapters: tuple[SourceChapter, ...],
    source_pseudo_chapters: tuple[SourcePseudoChapter, ...],
    johto: str,
    *,
    created_refs: tuple[ChapterRef, ...],
    resolved: "tuple[ResolvedOp, ...] | list[ResolvedOp]" = (),
    preflight_transfer_residuals: tuple[ChapterMembershipResidual, ...] = (),
) -> "tuple[ReplayState, tuple[ChapterMembershipMigration, ...], tuple[ChapterMembershipResidual, ...]]":
    starts = _chapter_start_labels(
        source_chapters=source_chapters,
        source_pseudo_chapters=source_pseudo_chapters,
        johto=johto,
        created_refs=created_refs,
        resolved=resolved,
    )
    migrations: list[ChapterMembershipMigration] = []
    residuals: list[ChapterMembershipResidual] = list(preflight_transfer_residuals)
    existing_chapter_starts = _existing_chapter_start_labels(state.ir)
    existing_chapter_start_successors = _existing_chapter_start_successors(state.ir)
    # Section labels repeat across chapters in Finnish statutes (for example
    # 1994/16's ``1 a §`` exists both in chapter 6 and in chapter 11).  Keep
    # every explicit label bound to the source chapter that declares it; a
    # pooled label set would let a span lookup reparent an unrelated live
    # section into a different chapter.
    source_label_owners: dict[str, set[tuple[str, str]]] = {}
    for chapter in source_chapters:
        for raw_label in chapter.section_labels:
            label = _norm_num_token(raw_label)
            if label:
                source_label_owners.setdefault(label, set()).add(
                    (chapter.part_label, chapter.chapter_label)
                )
    explicit_source_labels = set(source_label_owners)
    created = {(ref.part_label, ref.chapter_label) for ref in created_refs}
    occurrences = _source_chapter_label_occurrences(
        source_chapters, source_pseudo_chapters
    )
    move_destinations = _qualified_resolved_move_destinations(
        source_chapters, source_pseudo_chapters, resolved
    )
    chapter_anchors = _chapter_heading_anchors(johto)
    unnumbered_anchor_labels = _unnumbered_chapter_heading_anchor_labels(johto)
    transfer_ops = _resolved_transfer_ops(resolved)
    transfer_destinations_by_section = _resolved_transfer_destination_candidates(
        source_chapters, source_pseudo_chapters, resolved
    )
    ambiguous_scope_labels = {
        label
        for label, count in occurrences.items()
        if count > 1
        and label in chapter_anchors
    }
    for chapter in source_chapters:
        if chapter.chapter_label not in ambiguous_scope_labels:
            continue
        live_labels = tuple(
            label for label in chapter.section_labels if _has_live_section(state, label)
        )
        if not live_labels:
            continue
        residuals.append(
            ChapterMembershipResidual(
                section_label=live_labels[0],
                part_label=chapter.part_label,
                chapter_label=chapter.chapter_label,
                reason=ChapterMembershipSkipReason.AMBIGUOUS_CHAPTER_SCOPE,
                detail=(
                    f"chapter label declared {occurrences[chapter.chapter_label]} "
                    f"times; live labels={','.join(live_labels)}"
                ),
            )
        )
    # A typed transfer is a separate candidate relation from the chapter-span
    # census above.  If its destination declaration is not unique, retain the
    # owning operation as a required residual and block generic chapterization
    # for that section.
    competing_transfer_sections = {
        section
        for section, destinations in transfer_destinations_by_section.items()
        if len(destinations) != 1
    }
    withheld_transfer_sections: set[str] = set()
    preflight_transfer_sections = {
        residual.section_label
        for residual in preflight_transfer_residuals
        if residual.required_transfer and residual.section_label
    }
    withheld_transfer_sections.update(preflight_transfer_sections)
    for section_label, candidate_refs in transfer_destinations_by_section.items():
        if section_label in preflight_transfer_sections:
            continue
        if section_label in competing_transfer_sections or section_label not in move_destinations:
            competing_labels = candidate_refs
            residuals.append(
                ChapterMembershipResidual(
                    section_label=section_label,
                    part_label="",
                    chapter_label=sorted(competing_labels)[0][1] if competing_labels else "",
                    reason=(
                        ChapterMembershipSkipReason.AMBIGUOUS_MOVE_DESTINATION
                        if len(competing_labels) > 1
                        else ChapterMembershipSkipReason.MOVE_DESTINATION_NOT_BOUND
                    ),
                    detail=(
                        (
                            "competing transfer destinations="
                            if len(competing_labels) > 1
                            else "typed transfer destination has no unique source declaration: "
                        )
                        + ",".join(
                            f"{part or '-'}/{chapter}"
                            for part, chapter in sorted(competing_labels)
                        )
                    ),
                    owning_op_ids=_transfer_op_ids(
                        tuple(
                            rop
                            for rop in transfer_ops
                            if _norm_num_token(rop.resolved_target_section_label or "")
                            == section_label
                        )
                    ),
                    required_transfer=True,
                )
            )
            withheld_transfer_sections.add(section_label)
    if not starts:
        return state, (), tuple(residuals)

    # A chapter payload is not, by itself, a numeric range witness.  The one
    # source-language construction that does establish a range is an explicit
    # heading insertion (``uusi N luvun otsikko ... §:n edelle``): the heading
    # is anchored at a legal section boundary and applies to the live wrapper
    # units up to the next witnessed chapter boundary.  Keep complete chapter
    # payloads (e.g. 2003/1301's 149a--149e and 208a) exact-label-only so an
    # unrelated live section such as 163 cannot be silently reparented.
    heading_anchor_span = bool(
        _chapter_heading_anchors(johto)
        or _unnumbered_chapter_heading_anchor_labels(johto)
    )
    candidate_labels = set(explicit_source_labels)
    if heading_anchor_span:
        candidate_labels.update(_flat_section_labels(state.ir))
    for section_label in sorted(candidate_labels, key=_tops.default_label_sort_key):
        if section_label in withheld_transfer_sections:
            continue
        move_destination = move_destinations.get(section_label)
        owners = source_label_owners.get(section_label)
        matching_transfer_ops: tuple["ResolvedOp", ...] = ()
        if move_destination is not None:
            destination = move_destination
            matching_transfer_ops = _transfer_ops_for_destination(
                transfer_ops,
                section_label=section_label,
                destination=destination,
                qualified_destinations=move_destinations,
            )
        else:
            if owners is not None and len(owners) != 1:
                # The source declares this label under several chapters.  The
                # global label cannot choose one without a typed scope.
                if _has_live_section(state, section_label):
                    residuals.append(
                        ChapterMembershipResidual(
                            section_label=section_label,
                            part_label=next(iter(owners))[0],
                            chapter_label=next(iter(owners))[1],
                            reason=ChapterMembershipSkipReason.AMBIGUOUS_SOURCE_LABEL_OWNER,
                            detail="owners="
                            + ",".join(
                                f"{part}/{chapter}"
                                for part, chapter in sorted(owners)
                            ),
                        )
                    )
                continue
            destination = _chapter_for_section_label(section_label, starts)
            if destination is None:
                continue
            if owners is not None and destination not in owners:
                # A span assignment may not override the source declaration.
                if _has_live_section(state, section_label):
                    residuals.append(
                        ChapterMembershipResidual(
                            section_label=section_label,
                            part_label=destination[0],
                            chapter_label=destination[1],
                            reason=(
                                ChapterMembershipSkipReason
                                .SPAN_DESTINATION_DIFFERS_FROM_OWNER
                            ),
                            detail="owners="
                            + ",".join(
                                f"{part}/{chapter}"
                                for part, chapter in sorted(owners)
                            ),
                        )
                    )
                continue
        part_label, chapter_label = destination
        start_label = next(
            (
                start
                for start_part, start_chapter, start in starts
                if (start_part, start_chapter) == destination
            ),
            "",
        )
        if move_destination is None:
            if not start_label:
                continue
            if not _section_label_is_in_chapter_span(
                section_label,
                start_label=start_label,
                next_start_label=_next_start_after(
                    start_label,
                    starts,
                    existing_chapter_starts,
                    existing_chapter_start_successors,
                ),
            ):
                continue
        migration_relation: ChapterMembershipRelation = "source_declared_label"
        if matching_transfer_ops:
            source_scopes = {
                _resolved_transfer_source_scope(rop)[:3]
                for rop in matching_transfer_ops
                if _resolved_transfer_source_scope(rop)[3]
            }
            if len(source_scopes) > 1:
                residuals.append(
                    ChapterMembershipResidual(
                        section_label=section_label,
                        part_label=part_label,
                        chapter_label=chapter_label,
                        reason=ChapterMembershipSkipReason.AMBIGUOUS_MOVE_DESTINATION,
                        detail="competing transfer operations name different source scopes",
                        owning_op_ids=_transfer_op_ids(matching_transfer_ops),
                        required_transfer=True,
                    )
                )
                continue
            if source_scopes:
                source_part_stated, source_part, source_chapter = next(iter(source_scopes))
                source_paths = _paths_at_source(
                    state,
                    section_label,
                    source_part=source_part,
                    source_chapter=source_chapter,
                    source_part_stated=source_part_stated,
                )
                source_detail = (
                    f"source="
                    f"{source_part + '/' if source_part_stated else ''}"
                    f"{source_chapter}/{section_label}; "
                    f"candidate_paths={','.join(_path_text(path) for path in source_paths) or '-'}"
                )
            else:
                source_paths = _paths_outside_destination(
                    state,
                    section_label,
                    dest_part=part_label,
                    dest_chapter=chapter_label,
                    # An unstated source part is unresolved across the whole
                    # tree.  A destination part does not silently narrow the
                    # occupant census; a homonym in another part is still a
                    # competing source and must withhold the transfer.
                )
                source_detail = (
                    "source scope unstated; candidate paths outside destination="
                    + ",".join(_path_text(path) for path in source_paths)
                )
            if len(source_paths) != 1:
                residuals.append(
                    ChapterMembershipResidual(
                        section_label=section_label,
                        part_label=part_label,
                        chapter_label=chapter_label,
                        reason=ChapterMembershipSkipReason.MOVE_SOURCE_UNAVAILABLE,
                        detail=source_detail,
                        owning_op_ids=_transfer_op_ids(matching_transfer_ops),
                        required_transfer=True,
                    )
                )
                continue
            from_path = source_paths[0]
            from_flat_wrapper = False
            migration_relation = "source_transfer_clause"
        else:
            from_path = _find_direct_flat_section_path(state.ir, section_label)
            from_flat_wrapper = from_path is not None
            if from_path is None:
                from_path = _find_unique_section_path_outside_chapter(
                    state,
                    section_label,
                    destination_chapter=chapter_label,
                    destination_part=part_label,
                )
            if from_flat_wrapper:
                migration_relation = (
                    "flat_section_membership"
                    if section_label in explicit_source_labels
                    else "heading_anchor_split"
                )
        if from_path is None:
            if _has_live_section(state, section_label):
                if move_destination is not None or matching_transfer_ops:
                    reason = ChapterMembershipSkipReason.MOVE_SOURCE_UNAVAILABLE
                    detail = (
                        "live section has no unique source path outside destination"
                    )
                else:
                    reason = (
                        ChapterMembershipSkipReason.AMBIGUOUS_SOURCE_SECTION_PATH
                    )
                    detail = (
                        "live section has no unique source path outside the "
                        "destination chapterization"
                    )
                residuals.append(
                    ChapterMembershipResidual(
                        section_label=section_label,
                        part_label=part_label,
                        chapter_label=chapter_label,
                        reason=reason,
                        detail=detail,
                        owning_op_ids=_transfer_op_ids(matching_transfer_ops),
                        required_transfer=bool(matching_transfer_ops),
                    )
                )
            continue
        if not from_flat_wrapper and move_destination is None and not matching_transfer_ops:
            # Moving a section out of an existing chapter is a transfer, not
            # chapterization.  Require an explicit source relation: either the
            # johtolause's same-label move clause, or a new chapter whose
            # heading anchor starts this span.
            transfer_qualified = (
                heading_anchor_span
                and destination in created
                and (
                    chapter_anchors.get(chapter_label) == start_label
                    or start_label in unnumbered_anchor_labels
                )
            )
            if not transfer_qualified:
                residuals.append(
                    ChapterMembershipResidual(
                        section_label=section_label,
                        part_label=part_label,
                        chapter_label=chapter_label,
                        reason=ChapterMembershipSkipReason.UNQUALIFIED_TRANSFER,
                        detail=f"from={_path_text(tuple(from_path))}",
                    )
                )
                continue
            migration_relation = "heading_anchor_split"
        source_walk = _bound_write_walk(state.ir, from_path)
        if source_walk is None:
            if move_destination is not None or matching_transfer_ops:
                residuals.append(
                    ChapterMembershipResidual(
                        section_label=section_label,
                        part_label=part_label,
                        chapter_label=chapter_label,
                        reason=ChapterMembershipSkipReason.MOVE_SOURCE_UNAVAILABLE,
                        detail=f"from={_path_text(tuple(from_path))}",
                        owning_op_ids=_transfer_op_ids(matching_transfer_ops),
                        required_transfer=bool(matching_transfer_ops),
                    )
                )
            continue
        source_relative = _transfer_is_source_relative(matching_transfer_ops)
        source_part_path = _part_path_for_section(from_path)
        if source_relative and source_part_path:
            destination_walk = _source_relative_destination_walk(
                state.ir,
                source_walk,
                chapter_label,
            )
        else:
            chapter_path = _find_scoped_chapter_path(
                state,
                chapter_label,
                part_label,
            )
            destination_walk = (
                _bound_write_walk(state.ir, chapter_path)
                if chapter_path is not None
                else None
            )
        if destination_walk is None:
            if move_destination is not None or matching_transfer_ops:
                residuals.append(
                    ChapterMembershipResidual(
                        section_label=section_label,
                        part_label=part_label,
                        chapter_label=chapter_label,
                        reason=ChapterMembershipSkipReason.MOVE_DESTINATION_UNAVAILABLE,
                        detail="destination chapter is neither live nor pre-created",
                        owning_op_ids=_transfer_op_ids(matching_transfer_ops),
                        required_transfer=bool(matching_transfer_ops),
                    )
                )
            continue
        destination_node = _tops._node_at(state.ir, destination_walk)
        destination_occupied = any(
            child.kind is IRNodeKind.SECTION
            and child.label
            and _norm_num_token(child.label) == section_label
            for child in destination_node.children
        )
        if destination_occupied:
            if matching_transfer_ops:
                residuals.append(
                    ChapterMembershipResidual(
                        section_label=section_label,
                        part_label=part_label,
                        chapter_label=chapter_label,
                        reason=ChapterMembershipSkipReason.MOVE_DESTINATION_OCCUPIED,
                        detail=(
                            "required transfer destination already contains the "
                            "named section; move and replacement are withheld"
                        ),
                        owning_op_ids=_transfer_op_ids(matching_transfer_ops),
                        required_transfer=True,
                    )
                )
            continue
        if destination_walk[: len(source_walk)] == source_walk:
            if move_destination is not None or matching_transfer_ops:
                residuals.append(
                    ChapterMembershipResidual(
                        section_label=section_label,
                        part_label=part_label,
                        chapter_label=chapter_label,
                        reason=ChapterMembershipSkipReason.MOVE_DESTINATION_UNAVAILABLE,
                        detail="destination chapter is inside the source section",
                        owning_op_ids=_transfer_op_ids(matching_transfer_ops),
                        required_transfer=bool(matching_transfer_ops),
                    )
                )
            continue
        moving_node = _tops._node_at(state.ir, source_walk)
        destination_path = _tops._path_at_walk(state.ir, destination_walk)
        to_path = tuple(destination_path) + (("section", moving_node.label or ""),)
        inserted = _move_bound_section(
            state.ir,
            source_walk,
            destination_walk,
            moving_node,
        )
        state = state.with_ir(inserted)
        migrations.append(
            ChapterMembershipMigration(
                section_label=section_label,
                part_label=part_label,
                chapter_label=chapter_label,
                from_path=tuple(from_path),
                to_path=to_path,
                from_legal_path=_legal_path(tuple(from_path)),
                to_legal_path=_legal_path(to_path),
                scope_basis=(
                    "source_declared_label"
                    if section_label in explicit_source_labels
                    else "heading_anchor_span"
                ),
                relation=migration_relation,
            )
        )
    return state, tuple(migrations), tuple(residuals)


def _chapter_insert_parent(
    state: "ReplayState",
    *,
    part_label: str,
    chapter_label: str,
) -> tuple[tuple[str, str], ...] | None:
    if part_label:
        part_path = find_unique_part_path_for_write(
            state.ir,
            part_label,
            provision_index=state.provision_index,
        )
        return tuple(part_path) if part_path is not None else None

    chapter_paths = _chapter_paths_in_part(state, chapter_label, "")
    if len(chapter_paths) > 1:
        return None
    if len(chapter_paths) == 1:
        return tuple(chapter_paths[0][:-1])

    # A source-declared chapter can be new to the live tree while its statute
    # already has part containers (the FI-SV lane exposes this for 3a/13a in
    # 1994/1486).  Reuse the existing FI structural parent resolver instead of
    # creating a second root-level chapter hierarchy beside the provisions
    # wrapper.  The import stays local because this preparation module is also
    # used by the apply runtime's support surface.
    from lawvm.finland.apply_runtime_support import _find_chapter_insert_parent_path

    return tuple(_find_chapter_insert_parent_path(state.ir, chapter_label))


def _pre_create_source_chapters(
    state: "ReplayState",
    amendment_id: str,
    source_chapters: tuple[SourceChapter, ...],
    *,
    required_labels: set[tuple[str, str]] | None = None,
    typed_destination_refs: frozenset[tuple[str, str]] = frozenset(),
) -> PrecreatedChaptersResult:
    """Pre-create real chapter nodes from typed amendment source declarations."""
    created_refs: list[ChapterRef] = []

    for source_chapter in source_chapters:
        ch_label = source_chapter.chapter_label
        if not ch_label:
            continue
        part_label = source_chapter.part_label
        if not part_label:
            inherited_parts = {
                part
                for part, label in typed_destination_refs
                if label == ch_label and part
            }
            if len(inherited_parts) == 1:
                part_label = next(iter(inherited_parts))
        chapter_ref = (part_label, ch_label)
        if required_labels is not None and chapter_ref not in required_labels:
            continue
        typed_destination = chapter_ref in typed_destination_refs
        if _chapter_paths_in_part(state, ch_label, part_label):
            continue
        if not typed_destination and _globally_unique_chapter_conflicts_with_part(
            state,
            ch_label,
            part_label,
        ):
            continue
        parent_path = _chapter_insert_parent(
            state,
            part_label=part_label,
            chapter_label=ch_label,
        )
        if parent_path is None:
            continue
        num_text = source_chapter.num_text or f"{ch_label} luku"
        ch_children: list[IRNode] = [IRNode(kind=IRNodeKind.NUM, text=num_text)]
        if source_chapter.heading_text:
            ch_children.append(IRNode(kind=IRNodeKind.HEADING, text=source_chapter.heading_text))
        new_ch = IRNode(kind=IRNodeKind.CHAPTER, label=ch_label, children=tuple(ch_children))
        state = state.with_ir(
            _tops.insert_sorted(
                state.ir,
                parent_path,
                new_ch,
            )
        )
        created_refs.append(ChapterRef(part_label=part_label, chapter_label=ch_label))
        logger.debug("  [%s] uncovered chapter CREATE %s/%s", amendment_id, part_label or "-", ch_label)
    return PrecreatedChaptersResult(state=state, created_refs=tuple(created_refs))


def _pre_create_amendment_chapters(
    state: "ReplayState",
    muutos_body: etree._Element,
    amendment_id: str,
    *,
    required_labels: set[tuple[str, str]] | None = None,
) -> PrecreatedChaptersResult:
    """Pre-create real chapter nodes from amendment body XML.

    Returns the updated state and created chapter refs. ``part_label`` is
    empty for body-level chapters.
    """
    created_refs: list[ChapterRef] = []

    for ch_el in muutos_body.findall(".//{*}chapter"):
        ch_num = ch_el.find("{*}num")
        if ch_num is None or not ch_num.text:
            continue
        ch_label = _norm_num_token(ch_num.text).removesuffix("luku")
        if not ch_label:
            continue
        part_label = _part_label_for_element(ch_el)
        chapter_ref = (part_label, ch_label)
        if required_labels is not None and chapter_ref not in required_labels:
            continue
        if _chapter_paths_in_part(state, ch_label, part_label):
            continue
        if _globally_unique_chapter_conflicts_with_part(
            state,
            ch_label,
            part_label,
        ):
            continue
        ch_heading = ch_el.find("{*}heading")
        ch_children: list[IRNode] = [IRNode(kind=IRNodeKind.NUM, text=ch_num.text.strip())]
        if ch_heading is not None and ch_heading.text:
            ch_children.append(IRNode(kind=IRNodeKind.HEADING, text=ch_heading.text.strip()))
        new_ch = IRNode(kind=IRNodeKind.CHAPTER, label=ch_label, children=tuple(ch_children))
        parent_path = _chapter_insert_parent(
            state,
            part_label=part_label,
            chapter_label=ch_label,
        )
        if parent_path is None:
            continue
        state = state.with_ir(_tops.insert_sorted(state.ir, parent_path, new_ch))
        created_refs.append(ChapterRef(part_label=part_label, chapter_label=ch_label))
        logger.debug("  [%s] uncovered chapter CREATE %s/%s", amendment_id, part_label or "-", ch_label)
    return PrecreatedChaptersResult(state=state, created_refs=tuple(created_refs))


def _pre_create_source_pseudo_marker_chapters(
    state: "ReplayState",
    amendment_id: str,
    source_pseudo_chapters: tuple[SourcePseudoChapter, ...],
    *,
    label_occurrences: dict[str, int] | None = None,
    typed_destination_refs: frozenset[tuple[str, str]] = frozenset(),
    target_bound_refs: frozenset[tuple[str, str]] = frozenset(),
) -> PrecreatedChaptersResult:
    """Pre-create pseudo-marker chapters from typed amendment source declarations."""
    created_refs: list[ChapterRef] = []
    residuals: list[ChapterMembershipResidual] = []

    for source_pseudo in source_pseudo_chapters:
        pseudo_label = source_pseudo.chapter_label
        if not pseudo_label:
            continue
        part_label = source_pseudo.part_label
        if not part_label:
            inherited_parts = {
                part
                for part, label in typed_destination_refs
                if label == pseudo_label and part
            }
            if len(inherited_parts) == 1:
                part_label = next(iter(inherited_parts))
        target_bound = (part_label, pseudo_label) in target_bound_refs
        if label_occurrences is not None:
            occurrence_count = label_occurrences.get(pseudo_label, 0)
            if occurrence_count > 1 and not target_bound:
                residuals.append(
                    ChapterMembershipResidual(
                        section_label="",
                        part_label=part_label,
                        chapter_label=pseudo_label,
                        reason=(
                            ChapterMembershipSkipReason.AMBIGUOUS_CHAPTER_SCOPE
                        ),
                        detail=(
                            "pseudo-marker shell withheld: chapter label "
                            f"declared {occurrence_count} times across source "
                            "real and pseudo declarations"
                        ),
                    )
                )
                continue
        typed_destination = (part_label, pseudo_label) in typed_destination_refs
        if _chapter_paths_in_part(state, pseudo_label, part_label):
            continue
        if not typed_destination and _globally_unique_chapter_conflicts_with_part(
            state,
            pseudo_label,
            part_label,
        ):
            continue
        raw_num = source_pseudo.num_text or f"{pseudo_label} luku"
        ch_children: list[IRNode] = [IRNode(kind=IRNodeKind.NUM, text=raw_num)]
        new_ch = IRNode(kind=IRNodeKind.CHAPTER, label=pseudo_label, children=tuple(ch_children))
        parent_path = _chapter_insert_parent(
            state,
            part_label=part_label,
            chapter_label=pseudo_label,
        )
        if parent_path is None:
            continue
        state = state.with_ir(
            _tops.insert_sorted(
                state.ir,
                parent_path,
                new_ch,
            )
        )
        created_refs.append(ChapterRef(part_label=part_label, chapter_label=pseudo_label))
        logger.debug("  [%s] pseudo-chapter CREATE %s/%s", amendment_id, part_label or "-", pseudo_label)
    return PrecreatedChaptersResult(
        state=state,
        created_refs=tuple(created_refs),
        membership_residuals=tuple(residuals),
    )


def _pre_create_pseudo_marker_chapters(
    state: "ReplayState",
    muutos_body: etree._Element,
    amendment_id: str,
) -> PrecreatedChaptersResult:
    """Pre-create letter-suffix chapters introduced via pseudo-marker sections.

    Some Finland amendment XML encodes a new sub-chapter (e.g. ``7 a luku``) as
    a ``<section><num>7 a luku</num>...</section>`` inside a regular chapter
    element rather than as a proper ``<chapter>`` element.
    """
    created_refs: list[ChapterRef] = []

    for ch_el in muutos_body.findall(".//{*}chapter"):
        for child in ch_el:
            child_tag = child.tag
            if not isinstance(child_tag, str):
                continue
            if etree.QName(child_tag).localname != "section":
                continue
            num_el = child.find("{*}num")
            if num_el is None or not num_el.text:
                continue
            raw_num = num_el.text.strip()
            if not _norm_num_token(raw_num).endswith("luku"):
                continue
            pseudo_label = _norm_num_token(raw_num).removesuffix("luku")
            if not pseudo_label:
                continue
            part_label = _part_label_for_element(child)
            if _chapter_paths_in_part(state, pseudo_label, part_label):
                continue
            if _globally_unique_chapter_conflicts_with_part(
                state,
                pseudo_label,
                part_label,
            ):
                continue
            ch_children: list[IRNode] = [IRNode(kind=IRNodeKind.NUM, text=raw_num)]
            new_ch = IRNode(kind=IRNodeKind.CHAPTER, label=pseudo_label, children=tuple(ch_children))
            parent_path = _chapter_insert_parent(
                state,
                part_label=part_label,
                chapter_label=pseudo_label,
            )
            if parent_path is None:
                continue
            state = state.with_ir(
                _tops.insert_sorted(
                    state.ir,
                    parent_path,
                    new_ch,
                )
            )
            created_refs.append(ChapterRef(part_label=part_label, chapter_label=pseudo_label))
            logger.debug("  [%s] pseudo-chapter CREATE %s/%s", amendment_id, part_label or "-", pseudo_label)
    return PrecreatedChaptersResult(state=state, created_refs=tuple(created_refs))
