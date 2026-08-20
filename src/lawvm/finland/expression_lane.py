"""Explicit paired-expression source seam for Finland replay.

The Finland replay kernel is language-neutral at the legal-state boundary.  A
source act may, however, expose more than one authentic expression.  This
module owns the one permitted cross-expression join used by the current
production lane:

* the Finnish expression supplies the johtolause and source metadata;
* the explicitly selected payload expression supplies amendment body text;
* the existing Finland compiler, target resolver, temporal code, and apply
  seam consume the resulting paired source model.

The pair is an evidence-bearing source projection, not a second replay kernel
and not an executable operation.  A missing expression is a typed failure;
there is no implicit language fallback.
"""

import copy
import hashlib
from dataclasses import dataclass
from typing import Protocol, runtime_checkable

import lxml.etree as etree

from lawvm.corpus_store import CorpusStore
from lawvm.core.expression_account import LanguageTag, LegalExpressionRef
from lawvm.core.source_witness import DigestWitness
from lawvm.core.xml_parse import parse_corpus_xml
from lawvm.contracts import WireValue
from lawvm.finland.citation_routing import (
    ExpressionCitationWitness,
    parse_source_citation_tokens,
)
from lawvm.finland.helpers import (
    _norm_num_token,
    _sv_label_postprocessor,
    canonical_structural_label,
)
from lawvm.finland.language import FinlandExpressionLanguage, finland_sid_to_work_ref
from lawvm.finland.metadata import get_johtolause_from_tree
from lawvm.finland.structural_source import normalize_finlex_part_cross_heading_text
from lawvm.finland.source_language import TargetVersionLanguage
from lawvm.finland.swedish_source_reference import parse_swedish_source_references

# The source pairing seam is Finnish-johtolause + one exact parallel Finlex
# expression.  Swedish is the currently supported production lane, but the
# carrier must not bake that language into the shared pair abstraction.
FI_JOHTO_PAYLOAD_BODY_RULE_ID = "fi.expression_lane.fi_johtolause_payload_body.v1"
# Stable identifier retained for existing FI–SV dossiers and callers.  The
# convenience constructor below continues to emit this historical rule ID.
FI_JOHTO_SV_BODY_RULE_ID = "fi.expression_lane.fi_johtolause_sv_body.v1"
FI_EXPRESSION_MISSING_PAYLOAD_SECTION_SHELL_RULE_ID = (
    "fi.expression_lane.missing_payload_section_structural_shell.v1"
)
FI_EXPRESSION_EXISTING_PAYLOAD_PART_WRAPPER_RULE_ID = (
    "fi.expression_lane.preserve_existing_payload_part_wrapper.v1"
)
FI_EXPRESSION_SUBSECTION_STRUCTURE_PROJECTION_RULE_ID = (
    "fi.expression_lane.operation_subsection_structure_payload_text.v1"
)
FI_EXPRESSION_MISSING_PAYLOAD_SUBSECTION_SHELL_RULE_ID = (
    "fi.expression_lane.missing_payload_subsection_structural_shell.v1"
)
FI_EXPRESSION_DIRECT_SECTION_CHAPTER_PROJECTION_RULE_ID = (
    "fi.expression_lane.direct_section_chapter_projection.v1"
)
FI_EXPRESSION_OPERATION_ONLY_SOURCE_GAP_RULE_ID = (
    "fi.expression_lane.operation_only_source_gap.v1"
)


@dataclass(frozen=True, slots=True)
class FinlandExpressionSourceGap:
    """Typed account for an absent payload expression with FI operations present.

    This carrier does not authorize a fallback body.  It records the exact
    source seam and lets the ordinary FI compiler retain only operations whose
    typed legal operation has no payload-bearing Swedish realization.  Payload
    operations remain blocked and individually accounted for downstream.
    """

    statute_id: str
    operation_language: FinlandExpressionLanguage
    payload_language: FinlandExpressionLanguage
    missing_language: FinlandExpressionLanguage
    operation_digest: str
    rule_id: str = FI_EXPRESSION_OPERATION_ONLY_SOURCE_GAP_RULE_ID

    def __post_init__(self) -> None:
        if type(self.statute_id) is not str or not self.statute_id.strip():
            raise ValueError("source gap statute_id must be non-empty text")
        if any(
            type(language) is not FinlandExpressionLanguage
            for language in (
                self.operation_language,
                self.payload_language,
                self.missing_language,
            )
        ):
            raise TypeError("source gap languages must be FinlandExpressionLanguage")
        if self.missing_language is not self.payload_language:
            raise ValueError(
                "operation-only source gap requires the payload expression to be "
                "the missing language"
            )
        if self.operation_language is self.payload_language:
            raise ValueError(
                "operation-only source gap requires distinct operation/payload languages"
            )
        if (
            type(self.operation_digest) is not str
            or len(self.operation_digest) != 64
            or any(character not in "0123456789abcdef" for character in self.operation_digest)
        ):
            raise ValueError("source gap operation_digest must be a lowercase SHA-256 hex digest")
        if self.rule_id != FI_EXPRESSION_OPERATION_ONLY_SOURCE_GAP_RULE_ID:
            raise ValueError("source gap rule_id is not the registered operation-only rule")

    def as_detail(self) -> dict[str, WireValue]:
        return {
            "rule_id": self.rule_id,
            "statute_id": self.statute_id,
            "operation_language": self.operation_language.value,
            "payload_language": self.payload_language.value,
            "missing_language": self.missing_language.value,
            "operation_digest": self.operation_digest,
            "disposition": "retain_payload_free_operations_only",
        }
class ExpressionLaneSourceMissing(LookupError):
    """An exact expression required by a paired source lane is absent."""

    def __init__(self, *, statute_id: str, language: FinlandExpressionLanguage) -> None:
        self.statute_id = statute_id
        self.language = language
        super().__init__(
            f"{FI_JOHTO_PAYLOAD_BODY_RULE_ID}: source expression absent for "
            f"{statute_id} ({language.value}); add the exact Finlex expression "
            "or record the lane as unavailable"
        )


class ExpressionLaneSourceMalformed(ValueError):
    """An expression exists but cannot be joined at the XML body seam."""


_STRUCTURAL_CONTAINER_MARKERS = (
    "avdelningen",
    "avdelning",
    "luku",
    "osasto",
    "osa",
    "kap",
)

# These are the typed direct children whose count describes a section's
# source-side shape.  The count is a comparison witness only: unlabeled
# ``subsection`` elements are deliberately counted, but never turned into a
# positional ``LegalAddress``.  A translated expression may legitimately
# segment prose differently; callers therefore emit this as a non-blocking
# qualification rather than using it to authorize replay.
_SECTION_STRUCTURE_UNIT_TAGS = frozenset(
    {"subsection", "paragraph", "item", "subitem", "point"}
)

# Source-shape scanner vocabulary.  These are punctuation tokens that occur in
# both Finnish and Swedish Finlex prose; they are not language-specific legal
# recognizers and never authorize an operation.  Keeping the small list here
# prevents a citation such as ``3 mom. är`` from becoming a false subsection
# boundary while leaving unknown prose conservative (it must still satisfy the
# exact FI sibling count below).
_SOURCE_NONTERMINAL_ABBREVIATIONS = frozenset(
    {"art", "bl.a", "dvs", "jfr", "kap", "m.fl", "m.m", "mom", "p", "st", "t.ex"}
)


@dataclass(frozen=True, slots=True)
class ExpressionUnitCount:
    """Count of one typed direct unit kind under a source section."""

    unit_kind: str
    count: int

    def __post_init__(self) -> None:
        if not self.unit_kind:
            raise ValueError("expression unit count requires a unit kind")
        if self.count < 0:
            raise ValueError("expression unit count cannot be negative")

    def as_detail(self) -> dict[str, WireValue]:
        return {"unit_kind": self.unit_kind, "count": self.count}


@dataclass(frozen=True, slots=True)
class ExpressionSectionStructure:
    """Source-side direct-unit shape for one canonically labelled section."""

    section_label: str
    direct_unit_counts: tuple[ExpressionUnitCount, ...]

    def __post_init__(self) -> None:
        if not self.section_label:
            raise ValueError("expression section structure requires a label")
        if type(self.direct_unit_counts) is not tuple or any(
            not isinstance(item, ExpressionUnitCount)
            for item in self.direct_unit_counts
        ):
            raise TypeError("direct_unit_counts must be a tuple of ExpressionUnitCount")

    def as_detail(self) -> dict[str, WireValue]:
        return {
            "section_label": self.section_label,
            "direct_unit_counts": [
                item.as_detail() for item in self.direct_unit_counts
            ],
        }


@dataclass(frozen=True, slots=True)
class ExpressionSectionStructureDivergence:
    """Bounded witness for one paired-expression section-shape disagreement."""

    section_label: str
    operation_structure: ExpressionSectionStructure
    payload_structure: ExpressionSectionStructure

    def __post_init__(self) -> None:
        if not self.section_label:
            raise ValueError("structure divergence requires a section label")
        if self.operation_structure.section_label != self.section_label:
            raise ValueError("operation structure label does not bind divergence")
        if self.payload_structure.section_label != self.section_label:
            raise ValueError("payload structure label does not bind divergence")

    def as_detail(self) -> dict[str, WireValue]:
        return {
            "section_label": self.section_label,
            "operation_structure": self.operation_structure.as_detail(),
            "payload_structure": self.payload_structure.as_detail(),
        }


@dataclass(frozen=True, slots=True)
class ExpressionDirectSectionProjection:
    """Witness for moving one exact payload section run into an FI chapter.

    The section labels are bound by the operation expression and each
    cross-heading is bound to the next typed section boundary in that same
    operation chapter.  Payload eIds are retained only as a source witness;
    they need not use the Finnish eId spelling.  This is intentionally a
    source-shape carrier, not an address or replay authorization.
    """

    chapter_label: str
    section_labels: tuple[str, ...]
    cross_heading_eids: tuple[str, ...]

    def __post_init__(self) -> None:
        if not self.chapter_label:
            raise ValueError("direct section projection requires a chapter")
        if not self.section_labels:
            raise ValueError("direct section projection requires sections")

    def as_detail(self) -> dict[str, WireValue]:
        return {
            "chapter_label": self.chapter_label,
            "section_labels": list(self.section_labels),
            "cross_heading_eids": list(self.cross_heading_eids),
            "rule_id": FI_EXPRESSION_DIRECT_SECTION_CHAPTER_PROJECTION_RULE_ID,
        }


@dataclass(frozen=True, slots=True)
class ExpressionStructureProjection:
    """Witnessed FI-container projection over one paired payload body.

    The operation expression owns structural containment (parts and chapters);
    the selected payload expression owns the body text.  This carrier records
    the bounded source-shape projection performed at that seam.  It is an
    evidence record, not a ``LegalAddress`` or replay permit.
    """

    moved_chapter_labels: tuple[str, ...] = ()
    operation_part_labels: tuple[str, ...] = ()
    preserved_payload_part_labels: tuple[str, ...] = ()
    ambiguous_chapter_labels: tuple[str, ...] = ()
    missing_payload_section_shell_labels: tuple[str, ...] = ()
    subsection_structure_projection_labels: tuple[str, ...] = ()
    missing_payload_subsection_shell_labels: tuple[str, ...] = ()
    missing_payload_subsection_shell_eids: tuple[str, ...] = ()
    direct_section_projections: tuple[ExpressionDirectSectionProjection, ...] = ()

    def as_detail(self) -> dict[str, WireValue]:
        return {
            "rule_id": "fi.expression_lane.operation_structure_payload_text.v1",
            "operation_part_labels": list(self.operation_part_labels),
            "moved_chapter_labels": list(self.moved_chapter_labels),
            "preserved_payload_part_labels": list(
                self.preserved_payload_part_labels
            ),
            "preserved_payload_part_rule_id": (
                FI_EXPRESSION_EXISTING_PAYLOAD_PART_WRAPPER_RULE_ID
                if self.preserved_payload_part_labels
                else ""
            ),
            "ambiguous_chapter_labels": list(self.ambiguous_chapter_labels),
            "missing_payload_section_shell_labels": list(
                self.missing_payload_section_shell_labels
            ),
            "missing_payload_section_shell_rule_id": (
                FI_EXPRESSION_MISSING_PAYLOAD_SECTION_SHELL_RULE_ID
                if self.missing_payload_section_shell_labels
                else ""
            ),
            "subsection_structure_projection_labels": list(
                self.subsection_structure_projection_labels
            ),
            "subsection_structure_projection_rule_id": (
                FI_EXPRESSION_SUBSECTION_STRUCTURE_PROJECTION_RULE_ID
                if self.subsection_structure_projection_labels
                else ""
            ),
            "missing_payload_subsection_shell_labels": list(
                self.missing_payload_subsection_shell_labels
            ),
            "missing_payload_subsection_shell_eids": list(
                self.missing_payload_subsection_shell_eids
            ),
            "missing_payload_subsection_shell_rule_id": (
                FI_EXPRESSION_MISSING_PAYLOAD_SUBSECTION_SHELL_RULE_ID
                if self.missing_payload_subsection_shell_eids
                else ""
            ),
            "direct_section_projections": [
                projection.as_detail()
                for projection in self.direct_section_projections
            ],
            "projection_status": (
                "qualified"
                if (
                    self.ambiguous_chapter_labels
                    or self.missing_payload_section_shell_labels
                    or self.subsection_structure_projection_labels
                    or self.missing_payload_subsection_shell_eids
                )
                else "proved"
            ),
        }


def _section_label(element: etree._Element) -> str:
    """Return a canonical section label or ``""`` for an unowned marker."""

    num = _first_child(element, "num")
    raw = (
        ""
        if num is None
        else " ".join("".join(str(fragment) for fragment in num.itertext()).split())
    )
    if not raw:
        return ""
    label = canonical_structural_label("section", _norm_num_token(raw))
    # A few historical AKN artifacts encode a chapter/part marker in a
    # ``section`` element.  They are source syntax, not section identity.
    lowered = label.lower()
    if any(
        lowered.startswith(marker) or lowered.endswith(marker)
        for marker in _STRUCTURAL_CONTAINER_MARKERS
    ):
        return ""
    return label


def _section_labels(root: etree._Element) -> tuple[str, ...]:
    """Return source section labels from one expression body.

    This is a source-coverage witness only.  It does not authorize replay and
    deliberately ignores sections without a typed ``<num>`` label rather than
    guessing from an eId or rendered text.
    """

    labels: list[str] = []
    for element in root.iter():
        if _local_name(element) != "section":
            continue
        label = _section_label(element)
        if label and label not in labels:
            labels.append(label)
    return tuple(labels)


def _section_structures(root: etree._Element) -> tuple[ExpressionSectionStructure, ...]:
    """Collect direct source-unit shape without inventing descendant labels."""

    structures: list[ExpressionSectionStructure] = []
    for element in root.iter():
        if _local_name(element) != "section":
            continue
        label = _section_label(element)
        if not label:
            continue
        counts: dict[str, int] = {}
        for child in element:
            kind = _local_name(child)
            if kind in _SECTION_STRUCTURE_UNIT_TAGS:
                counts[kind] = counts.get(kind, 0) + 1
        structures.append(
            ExpressionSectionStructure(
                section_label=label,
                direct_unit_counts=tuple(
                    ExpressionUnitCount(unit_kind=kind, count=count)
                    for kind, count in sorted(counts.items())
                ),
            )
        )
    return tuple(structures)


def _expression_section_coverage(
    operation_tree: etree._Element,
    payload_tree: etree._Element,
) -> tuple[tuple[str, ...], tuple[str, ...], tuple[str, ...]]:
    """Compare typed section-label coverage across paired source bodies."""

    operation_labels = _section_labels(operation_tree)
    payload_labels = _section_labels(payload_tree)
    missing = tuple(label for label in operation_labels if label not in payload_labels)
    return operation_labels, payload_labels, missing


def _expression_structure_coverage(
    operation_tree: etree._Element,
    payload_tree: etree._Element,
) -> tuple[ExpressionSectionStructureDivergence, ...]:
    """Compare direct section shape while keeping unlabeled units source-only."""

    operation_structures = _section_structures(operation_tree)
    payload_structures = _section_structures(payload_tree)
    operation_by_label: dict[str, ExpressionSectionStructure] = {}
    payload_by_label: dict[str, ExpressionSectionStructure] = {}
    operation_duplicates: set[str] = set()
    payload_duplicates: set[str] = set()
    for structure in operation_structures:
        if structure.section_label not in operation_by_label:
            operation_by_label[structure.section_label] = structure
        else:
            # Duplicate source labels are already a separate source pathology;
            # do not merge siblings into one semantic shape witness here.
            operation_duplicates.add(structure.section_label)
    for structure in payload_structures:
        if structure.section_label not in payload_by_label:
            payload_by_label[structure.section_label] = structure
        else:
            payload_duplicates.add(structure.section_label)
    return tuple(
        ExpressionSectionStructureDivergence(
            section_label=structure.section_label,
            operation_structure=structure,
            payload_structure=payload_by_label[structure.section_label],
        )
        for structure in operation_structures
        if operation_by_label.get(structure.section_label) is structure
        and structure.section_label not in operation_duplicates
        and structure.section_label not in payload_duplicates
        and (
            payload_by_label.get(structure.section_label) is None
            or payload_by_label[structure.section_label].direct_unit_counts
            != structure.direct_unit_counts
        )
        and structure.section_label in payload_by_label
    )


def _source_sentence_segments(text: str) -> tuple[str, ...]:
    """Split one plain payload paragraph at bounded sentence boundaries.

    This is a source-shape projection helper, not a legal-language recognizer:
    it never selects an operation or target.  The caller admits the result only
    when the FI operation tree supplies the exact number of structural siblings
    and every payload unit is a single plain prose carrier.  Keeping the scan
    linear and punctuation-bounded also avoids turning a translated body into a
    hot-path regex classifier.
    """

    normalized = " ".join(text.split())
    if not normalized:
        return ()
    segments: list[str] = []
    start = 0
    for index, char in enumerate(normalized):
        if char not in ".!?":
            continue
        next_index = index + 1
        if next_index < len(normalized) and not normalized[next_index].isspace():
            continue
        lookahead = next_index
        while lookahead < len(normalized) and normalized[lookahead].isspace():
            lookahead += 1
        if char == ".":
            token_start = index - 1
            while token_start >= 0 and (
                normalized[token_start].isalnum()
                or normalized[token_start] in ".-"
            ):
                token_start -= 1
            token = normalized[token_start + 1 : index].lower()
            if token in _SOURCE_NONTERMINAL_ABBREVIATIONS:
                continue
            # A full stop followed by lower-case continuation is normally an
            # abbreviation/citation in these source exports.  Do not split it
            # unless the FI source supplied a stronger structural witness; the
            # exact sibling-count admission below will reject uncertain runs.
            if lookahead < len(normalized) and normalized[lookahead].islower():
                continue
        segment = normalized[start:next_index].strip()
        if segment:
            segments.append(segment)
        start = next_index
        while start < len(normalized) and normalized[start].isspace():
            start += 1
    tail = normalized[start:].strip()
    if tail:
        segments.append(tail)
    return tuple(segments)


def _plain_subsection_payload_text(
    subsection: etree._Element,
) -> tuple[etree._Element, str] | None:
    """Return the one plain content paragraph owned by a payload subsection."""

    direct_content = tuple(
        child
        for child in subsection
        if _local_name(child) in {"content", "intro"}
    )
    if len(direct_content) != 1:
        return None
    carrier = direct_content[0]
    if any(
        _local_name(child)
        in {"subsection", "paragraph", "item", "subitem", "point"}
        for child in carrier.iter()
    ):
        return None
    paragraphs = tuple(
        child for child in carrier.iter() if _local_name(child) == "p"
    )
    if len(paragraphs) > 1:
        return None
    text = " ".join(
        "".join(str(fragment) for fragment in carrier.itertext()).split()
    )
    if not text:
        return None
    return (paragraphs[0] if paragraphs else carrier, text)


def _payload_subsection_with_operation_identity(
    payload_subsection: etree._Element,
    operation_subsection: etree._Element,
    text: str,
) -> etree._Element:
    """Copy payload prose while carrying only FI structural identity."""

    projected = copy.deepcopy(payload_subsection)
    operation_eid = operation_subsection.get("eId")
    if operation_eid:
        projected.set("eId", operation_eid)

    operation_num = next(
        (
            child
            for child in operation_subsection
            if _local_name(child) == "num"
        ),
        None,
    )
    payload_num = next(
        (child for child in projected if _local_name(child) == "num"),
        None,
    )
    if operation_num is not None:
        replacement_num = copy.deepcopy(operation_num)
        if payload_num is None:
            projected.insert(0, replacement_num)
        else:
            index = list(projected).index(payload_num)
            projected.remove(payload_num)
            projected.insert(index, replacement_num)
    elif payload_num is not None:
        projected.remove(payload_num)

    payload_text = _plain_subsection_payload_text(projected)
    if payload_text is None:
        return projected
    carrier, _old_text = payload_text
    for child in list(carrier):
        carrier.remove(child)
    carrier.text = text
    return projected


def _unique_subsection_segment_partition(
    operation_segment_counts: tuple[int, ...],
    payload_segment_counts: tuple[int, ...],
) -> tuple[tuple[int, int], ...] | None:
    """Return the one contiguous FI→payload segment partition, if unique.

    The paired-expression seam may publish fewer Swedish subsection nodes than
    the Finnish operation expression while retaining the same sentence
    carriers (for example, one Swedish subsection can contain the prose of two
    consecutive FI subsections).  Counts are a structural witness only: this
    helper never interprets the prose or selects a legal target.  A partition
    is admitted only when all source sentence segments are accounted for and
    exactly one contiguous grouping exists; ambiguity remains on the ordinary
    source-divergence path.
    """

    if not operation_segment_counts or not payload_segment_counts:
        return None
    if any(count <= 0 for count in operation_segment_counts + payload_segment_counts):
        return None
    if len(operation_segment_counts) <= len(payload_segment_counts):
        return None
    if sum(operation_segment_counts) != sum(payload_segment_counts):
        return None

    # Counts are strictly positive, so each target sum has at most one
    # contiguous endpoint.  A linear walk is therefore both the uniqueness
    # proof and the bounded implementation; no backtracking over prose is
    # needed.
    groups: list[tuple[int, int]] = []
    operation_start = 0
    for payload_count in payload_segment_counts:
        running = 0
        operation_end = operation_start
        while operation_end < len(operation_segment_counts) and running < payload_count:
            running += operation_segment_counts[operation_end]
            operation_end += 1
        if running != payload_count:
            return None
        groups.append((operation_start, operation_end))
        operation_start = operation_end
    if operation_start != len(operation_segment_counts):
        return None
    return tuple(groups)


def _project_payload_subsection_boundaries(
    operation_tree: etree._Element,
    payload_tree: etree._Element,
) -> tuple[etree._Element, tuple[str, ...], tuple[str, ...], tuple[str, ...]]:
    """Project FI-owned subsection runs onto a sentence-shaped payload.

    The admission is deliberately narrow: one uniquely matched section, more
    FI direct subsections than payload subsections, and either (a) exactly one
    plain payload subsection with an exact sentence-count match or (b) a
    payload eId prefix of the FI eId run, allowing only numberless structural
    shells for the missing FI tail.  If any part is absent the payload is
    returned unchanged and the caller records the ordinary source divergence
    instead of guessing a boundary.
    """

    operation_sections: dict[str, list[etree._Element]] = {}
    payload_sections: dict[str, list[etree._Element]] = {}
    for root, target in (
        (operation_tree, operation_sections),
        (payload_tree, payload_sections),
    ):
        for element in root.iter():
            if _local_name(element) != "section":
                continue
            label = _section_label(element)
            if label:
                target.setdefault(label, []).append(element)

    projected = copy.deepcopy(payload_tree)
    projected_sections = {
        label: tuple(
            element
            for element in projected.iter()
            if _local_name(element) == "section"
            and _section_label(element) == label
        )
        for label in payload_sections
    }
    projected_labels: list[str] = []
    missing_shell_labels: list[str] = []
    missing_shell_eids: list[str] = []
    for label, operation_matches in operation_sections.items():
        payload_matches = (payload_sections[label] if label in payload_sections else [])
        if len(operation_matches) != 1 or len(payload_matches) != 1:
            continue
        operation_section = operation_matches[0]
        payload_section = (projected_sections[label] if label in projected_sections else ())
        if len(payload_section) != 1:
            continue
        payload_section = payload_section[0]
        operation_subsections = tuple(
            child for child in operation_section if _local_name(child) == "subsection"
        )
        payload_subsections = tuple(
            child for child in payload_section if _local_name(child) == "subsection"
        )
        if len(operation_subsections) <= len(payload_subsections):
            continue

        # First try the stronger, general form of the source-shape proof.  A
        # translated source can merge a contiguous FI subsection run while
        # preserving its sentence carriers.  Align only a unique partition of
        # those carriers; otherwise retain the conservative shell/divergence
        # behaviour below.  The FI source supplies the structural identities,
        # while every emitted text fragment remains Swedish payload text.
        operation_texts = tuple(
            _plain_subsection_payload_text(subsection)
            for subsection in operation_subsections
        )
        payload_texts = tuple(
            _plain_subsection_payload_text(subsection)
            for subsection in payload_subsections
        )
        if all(item is not None for item in operation_texts) and all(
            item is not None for item in payload_texts
        ):
            operation_segments = tuple(
                _source_sentence_segments(item[1])
                for item in operation_texts
                if item is not None
            )
            payload_segments = tuple(
                _source_sentence_segments(item[1])
                for item in payload_texts
                if item is not None
            )
            operation_segment_counts = tuple(len(item) for item in operation_segments)
            payload_segment_counts = tuple(len(item) for item in payload_segments)
            partition = _unique_subsection_segment_partition(
                operation_segment_counts,
                payload_segment_counts,
            )
            operation_eids = tuple(
                subsection.get("eId", "") for subsection in operation_subsections
            )
            payload_eids = tuple(
                subsection.get("eId", "") for subsection in payload_subsections
            )
            eids_are_witnessed = (
                (not any(operation_eids) and not any(payload_eids))
                or (
                    all(operation_eids)
                    and len(set(operation_eids)) == len(operation_eids)
                    and all(payload_eids)
                    and len(set(payload_eids)) == len(payload_eids)
                    and payload_eids == operation_eids[: len(payload_eids)]
                )
            )
            if partition is not None and eids_are_witnessed:
                projected_subsections: list[etree._Element] = []
                for payload_index, (operation_start, operation_end) in enumerate(
                    partition
                ):
                    payload_subsection = payload_subsections[payload_index]
                    segments = payload_segments[payload_index]
                    cursor = 0
                    for operation_index in range(operation_start, operation_end):
                        count = operation_segment_counts[operation_index]
                        projected_subsections.append(
                            _payload_subsection_with_operation_identity(
                                payload_subsection,
                                operation_subsections[operation_index],
                                " ".join(segments[cursor : cursor + count]),
                            )
                        )
                        cursor += count
                if len(projected_subsections) == len(operation_subsections):
                    payload_ids = {id(child) for child in payload_subsections}
                    children: list[etree._Element] = []
                    inserted = False
                    for child in list(payload_section):
                        if id(child) in payload_ids:
                            if not inserted:
                                children.extend(projected_subsections)
                                inserted = True
                            continue
                        children.append(child)
                    if inserted:
                        payload_section[:] = children
                        projected_labels.append(label)
                        continue

        if len(payload_subsections) == 1:
            payload_text = _plain_subsection_payload_text(payload_subsections[0])
            if payload_text is not None:
                segments = _source_sentence_segments(payload_text[1])
                if len(segments) == len(operation_subsections):
                    replacement_by_identity = {
                        id(payload_subsections[0]): tuple(
                            _payload_subsection_with_operation_identity(
                                payload_subsections[0], operation_subsection, segment
                            )
                            for operation_subsection, segment in zip(
                                operation_subsections, segments, strict=True
                            )
                        )
                    }
                    children: list[etree._Element] = []
                    inserted = False
                    for child in list(payload_section):
                        if child is payload_subsections[0]:
                            children.extend(replacement_by_identity[id(child)])
                            inserted = True
                        else:
                            children.append(child)
                    if inserted:
                        payload_section[:] = children
                        projected_labels.append(label)
                        continue

        operation_eids = tuple(
            subsection.get("eId", "") for subsection in operation_subsections
        )
        payload_eids = tuple(
            subsection.get("eId", "") for subsection in payload_subsections
        )
        if (
            not all(operation_eids)
            or len(set(operation_eids)) != len(operation_eids)
            or not all(payload_eids)
            or payload_eids != operation_eids[: len(payload_eids)]
        ):
            continue
        missing_subsections = operation_subsections[len(payload_subsections) :]
        namespace = etree.QName(payload_section).namespace
        subsection_tag = (
            f"{{{namespace}}}subsection" if namespace else "subsection"
        )
        section_shell_eids: list[str] = []
        for operation_subsection in missing_subsections:
            operation_eid = operation_subsection.get("eId", "")
            if not operation_eid:
                continue
            shell = etree.Element(subsection_tag)
            shell.set("eId", operation_eid)
            operation_num = next(
                (
                    child
                    for child in operation_subsection
                    if _local_name(child) == "num"
                ),
                None,
            )
            if operation_num is not None:
                shell.append(copy.deepcopy(operation_num))
            payload_section.append(shell)
            section_shell_eids.append(operation_eid)
        if section_shell_eids:
            missing_shell_labels.append(label)
            missing_shell_eids.extend(section_shell_eids)
    return (
        projected,
        tuple(projected_labels),
        tuple(missing_shell_labels),
        tuple(missing_shell_eids),
    )


def _expression_pair_coverage_from_bytes(
    operation_bytes: bytes,
    payload_bytes: bytes,
    *,
    payload_language: FinlandExpressionLanguage | None = None,
) -> tuple[
    tuple[tuple[str, ...], tuple[str, ...], tuple[str, ...], tuple[str, ...]],
    tuple[ExpressionSectionStructureDivergence, ...],
]:
    """Parse a paired source exactly once for both coverage witnesses."""

    try:
        operation_tree = _parse_expression_tree(operation_bytes, role="operation")
        payload_tree = _parse_expression_tree(payload_bytes, role="payload")
    except ExpressionLaneSourceMalformed:
        return ((), (), (), ()), ()
    scoped_labels: tuple[str, ...] = ()
    if payload_language is FinlandExpressionLanguage.SV:
        payload_johto = get_johtolause_from_tree(payload_tree).strip()
        parsed = parse_swedish_source_references(payload_johto)
        excluded: list[str] = []
        for reference in parsed.references:
            scope = reference.language_scope
            if scope is None or scope.language is TargetVersionLanguage.SWEDISH:
                continue
            section = next(
                (label for kind, label in reference.address.path if kind == "section"),
                None,
            )
            if section is not None and section not in excluded:
                excluded.append(section)
        scoped_labels = tuple(excluded)
    operation_labels, payload_labels, missing = _expression_section_coverage(
        operation_tree, payload_tree
    )
    return (
        (
            operation_labels,
            payload_labels,
            tuple(label for label in missing if label not in scoped_labels),
            scoped_labels,
        ),
        _expression_structure_coverage(operation_tree, payload_tree),
    )


@runtime_checkable
class FinlandExpressionSourceReader(Protocol):
    """The expression-aware source surface required by this lane."""

    def read_source_expression(self, ref: LegalExpressionRef) -> bytes | None: ...


def require_expression_source_reader(
    store: FinlandExpressionSourceReader | CorpusStore,
) -> FinlandExpressionSourceReader:
    """Admit a typed corpus/expression store or fail with its concrete type.

    ``CorpusStore`` is retained in the input union because the replay entrypoint
    owns the generic corpus waist while this helper performs the narrower
    expression-capability admission.  The runtime protocol check remains the
    authority: a generic corpus store without ``read_source_expression`` is
    rejected rather than being treated as an expression reader.
    """

    if not isinstance(store, FinlandExpressionSourceReader):
        raise TypeError(
            "FI expression lane requires a store implementing "
            "read_source_expression(LegalExpressionRef); "
            f"got {type(store).__name__}"
        )
    return store


def _digest(data: bytes) -> DigestWitness:
    return DigestWitness(
        digest_algorithm="sha256",
        digest=hashlib.sha256(data).hexdigest(),
    )


@dataclass(frozen=True, slots=True)
class FinlandExpressionSourcePair:
    """The two witnessed source artifacts used for one amendment step."""

    statute_id: str
    operation_language: FinlandExpressionLanguage
    payload_language: FinlandExpressionLanguage
    operation_bytes: bytes
    payload_bytes: bytes
    operation_digest: DigestWitness
    payload_digest: DigestWitness
    rule_id: str = FI_JOHTO_PAYLOAD_BODY_RULE_ID
    operation_section_labels: tuple[str, ...] = ()
    payload_section_labels: tuple[str, ...] = ()
    missing_payload_section_labels: tuple[str, ...] = ()
    payload_language_scoped_section_labels: tuple[str, ...] = ()
    structure_divergences: tuple[ExpressionSectionStructureDivergence, ...] = ()

    @property
    def divergent_structure_section_labels(self) -> tuple[str, ...]:
        return tuple(item.section_label for item in self.structure_divergences)

    def __post_init__(self) -> None:
        if not self.statute_id:
            raise ValueError("expression source pair requires a statute id")
        if self.operation_language is not FinlandExpressionLanguage.FI:
            raise ValueError("FI johtolause lane requires Finnish operations")
        if type(self.payload_language) is not FinlandExpressionLanguage:
            raise ValueError("FI johtolause lane requires a known Finlex payload language")
        if self.rule_id not in {
            FI_JOHTO_PAYLOAD_BODY_RULE_ID,
            FI_JOHTO_SV_BODY_RULE_ID,
        }:
            raise ValueError("unregistered expression lane rule")
        if (
            self.rule_id == FI_JOHTO_SV_BODY_RULE_ID
            and self.payload_language is not FinlandExpressionLanguage.SV
        ):
            raise ValueError("the historical FI-SV rule requires Swedish payloads")
        if self.operation_digest != _digest(self.operation_bytes):
            raise ValueError("operation source digest does not bind operation bytes")
        if self.payload_digest != _digest(self.payload_bytes):
            raise ValueError("payload source digest does not bind payload bytes")
        for field_name in (
            "operation_section_labels",
            "payload_section_labels",
            "missing_payload_section_labels",
            "payload_language_scoped_section_labels",
        ):
            value = getattr(self, field_name)
            if type(value) is not tuple or any(type(item) is not str for item in value):
                raise TypeError(f"{field_name} must be a tuple of strings")
        if type(self.structure_divergences) is not tuple or any(
            not isinstance(item, ExpressionSectionStructureDivergence)
            for item in self.structure_divergences
        ):
            raise TypeError(
                "structure_divergences must be a tuple of "
                "ExpressionSectionStructureDivergence"
            )

    def as_detail(self) -> dict[str, WireValue]:
        """Stable evidence projection for findings and bench dossiers."""

        return {
            "rule_id": self.rule_id,
            "statute_id": self.statute_id,
            "operation_language": self.operation_language.value,
            "payload_language": self.payload_language.value,
            "operation_digest": self.operation_digest.to_dict(),
            "payload_digest": self.payload_digest.to_dict(),
            "operation_section_labels": list(self.operation_section_labels),
            "payload_section_labels": list(self.payload_section_labels),
            "missing_payload_section_labels": list(self.missing_payload_section_labels),
            "payload_language_scoped_section_labels": list(
                self.payload_language_scoped_section_labels
            ),
            "structure_divergences": [
                item.as_detail() for item in self.structure_divergences
            ],
            "divergent_structure_section_labels": list(
                self.divergent_structure_section_labels
            ),
            "pair_status": (
                "SOURCE_EXPRESSION_CONTRADICTION"
                if self.missing_payload_section_labels
                else "BOUND_WITH_LANGUAGE_SCOPED_EXCLUSIONS"
                if self.payload_language_scoped_section_labels
                else "BOUND"
            ),
        }

    def citation_witness(
        self,
        *,
        operation_bytes: bytes | None = None,
        payload_bytes: bytes | None = None,
    ) -> ExpressionCitationWitness:
        """Parse paired johtolause citations as source evidence.

        The optional byte arguments let acquisition bind the witness after a
        named source-correction patch while retaining the original pair
        digests.  This method emits no operation and grants no routing
        authority; the citation router performs the exact-parent proof.
        """

        operation_tree = _parse_expression_tree(
            operation_bytes if operation_bytes is not None else self.operation_bytes,
            role="operation",
        )
        payload_tree = _parse_expression_tree(
            payload_bytes if payload_bytes is not None else self.payload_bytes,
            role="payload",
        )
        operation_johto = get_johtolause_from_tree(operation_tree)
        payload_johto = get_johtolause_from_tree(payload_tree)
        return ExpressionCitationWitness(
            operation_citations=parse_source_citation_tokens(operation_johto),
            payload_citations=parse_source_citation_tokens(payload_johto),
        )


@dataclass(frozen=True, slots=True)
class FinlandExpressionLane:
    """Policy for one explicit pair of authentic Finland expressions."""

    operation_language: FinlandExpressionLanguage
    payload_language: FinlandExpressionLanguage
    rule_id: str = FI_JOHTO_PAYLOAD_BODY_RULE_ID
    # A missing payload expression normally blocks the paired replay: using
    # another language would be an invisible semantic fallback.  The viewer
    # corpus exporter may opt into a conservative gap mode where that one
    # amendment is recorded as a source residual and later available
    # amendments continue to replay.  The base statute remains strict.
    allow_missing_payload_source: bool = False

    def __post_init__(self) -> None:
        if type(self.allow_missing_payload_source) is not bool:
            raise TypeError("allow_missing_payload_source must be bool")

    @classmethod
    def fi_johtolause_sv_body(cls) -> "FinlandExpressionLane":
        return cls(
            operation_language=FinlandExpressionLanguage.FI,
            payload_language=FinlandExpressionLanguage.SV,
            rule_id=FI_JOHTO_SV_BODY_RULE_ID,
        )

    @classmethod
    def fi_johtolause_payload_body(
        cls,
        *,
        payload_language: FinlandExpressionLanguage,
        allow_missing_payload_source: bool = False,
    ) -> "FinlandExpressionLane":
        """Pair FI operations with one exact Finlex payload expression.

        The language is explicit because the source/evidence seam is shared
        across Finland expression lanes.  The archive currently exposes FI
        and SV; callers must choose one rather than silently falling back to
        another expression.  ``fi_johtolause_sv_body`` remains the named
        compatibility constructor for callers that intentionally select the
        historical FI–SV policy identifier.
        """

        if type(payload_language) is not FinlandExpressionLanguage:
            raise TypeError(
                "payload_language must be FinlandExpressionLanguage; "
                f"got {type(payload_language).__name__}"
            )
        return cls(
            operation_language=FinlandExpressionLanguage.FI,
            payload_language=payload_language,
            rule_id=FI_JOHTO_PAYLOAD_BODY_RULE_ID,
            allow_missing_payload_source=allow_missing_payload_source,
        )

    def expression_ref(
        self, statute_id: str, language: FinlandExpressionLanguage
    ) -> LegalExpressionRef:
        return LegalExpressionRef(
            work=finland_sid_to_work_ref(statute_id),
            language=LanguageTag(value=language.value),
        )

    def require_source_availability(
        self,
        store: FinlandExpressionSourceReader,
        statute_id: str,
    ) -> None:
        """Fail at the source seam when either expression is absent.

        Replay may otherwise discover an absent amendment expression only when
        the amendment loop reaches it, after applying all earlier amendments.
        That is both needlessly expensive and a poor source-pathology boundary:
        source availability is knowable before any amendment is executed. This
        method performs only the typed presence check; it does not parse or
        join the expressions and therefore grants no replay authority.
        """

        for language in (self.operation_language, self.payload_language):
            if store.read_source_expression(
                self.expression_ref(statute_id, language)
            ) is None:
                raise ExpressionLaneSourceMissing(
                    statute_id=statute_id,
                    language=language,
                )

    def source_pair(
        self,
        store: FinlandExpressionSourceReader,
        statute_id: str,
        *,
        operation_bytes: bytes | None = None,
    ) -> FinlandExpressionSourcePair:
        """Read exactly the requested operation and payload expressions."""

        fi_bytes = operation_bytes
        if fi_bytes is None:
            fi_bytes = store.read_source_expression(
                self.expression_ref(statute_id, self.operation_language)
            )
        if fi_bytes is None:
            raise ExpressionLaneSourceMissing(
                statute_id=statute_id, language=self.operation_language
            )
        payload_bytes = store.read_source_expression(
            self.expression_ref(statute_id, self.payload_language)
        )
        if payload_bytes is None:
            raise ExpressionLaneSourceMissing(
                statute_id=statute_id, language=self.payload_language
            )
        (
            operation_section_labels,
            payload_section_labels,
            missing,
            language_scoped,
        ), structure_divergences = _expression_pair_coverage_from_bytes(
            fi_bytes,
            payload_bytes,
            payload_language=self.payload_language,
        )
        return FinlandExpressionSourcePair(
            statute_id=statute_id,
            operation_language=self.operation_language,
            payload_language=self.payload_language,
            operation_bytes=fi_bytes,
            payload_bytes=payload_bytes,
            operation_digest=_digest(fi_bytes),
            payload_digest=_digest(payload_bytes),
            rule_id=self.rule_id,
            operation_section_labels=operation_section_labels,
            payload_section_labels=payload_section_labels,
            missing_payload_section_labels=missing,
            payload_language_scoped_section_labels=language_scoped,
            structure_divergences=structure_divergences,
        )

    def source_pair_from_bytes(
        self,
        statute_id: str,
        *,
        operation_bytes: bytes,
        payload_bytes: bytes,
    ) -> FinlandExpressionSourcePair:
        """Bind already-acquired expression bytes without another source read."""

        (
            operation_section_labels,
            payload_section_labels,
            missing,
            language_scoped,
        ), structure_divergences = _expression_pair_coverage_from_bytes(
            operation_bytes,
            payload_bytes,
            payload_language=self.payload_language,
        )
        return FinlandExpressionSourcePair(
            statute_id=statute_id,
            operation_language=self.operation_language,
            payload_language=self.payload_language,
            operation_bytes=operation_bytes,
            payload_bytes=payload_bytes,
            operation_digest=_digest(operation_bytes),
            payload_digest=_digest(payload_bytes),
            rule_id=self.rule_id,
            operation_section_labels=operation_section_labels,
            payload_section_labels=payload_section_labels,
            missing_payload_section_labels=missing,
            payload_language_scoped_section_labels=language_scoped,
            structure_divergences=structure_divergences,
        )

    def compose_document_bytes(self, pair: FinlandExpressionSourcePair) -> bytes:
        """Build the read-only compiler projection from a witnessed pair."""

        operation_tree = _parse_expression_tree(
            pair.operation_bytes, role="operation"
        )
        payload_tree = self.normalized_payload_tree(pair.payload_bytes)
        operation_body = self._single_body(operation_tree, role="operation")
        payload_body = self._single_body(payload_tree, role="payload")
        merged = copy.deepcopy(operation_tree)
        merged_body = self._single_body(merged, role="operation projection")
        # Keep the Finnish document/preamble/metadata and replace only the body
        # children.  The original parsed trees remain untouched.
        merged_body.text = payload_body.text
        for child in list(merged_body):
            merged_body.remove(child)
        for child in payload_body:
            merged_body.append(copy.deepcopy(child))
        merged_body.tail = operation_body.tail
        return etree.tostring(merged, encoding="utf-8")

    def project_operation_structure_onto_payload(
        self,
        *,
        operation_bytes: bytes,
        payload_tree: etree._Element,
    ) -> tuple[etree._Element, ExpressionStructureProjection]:
        """Project FI part/chapter containment onto a payload body.

        A paired expression deliberately has two owners: Finnish source owns
        the johtolause and structural operation model, while the selected
        payload expression owns the prose.  Replacing the complete FI body
        with the payload body loses FI part containment when the parallel
        expression omits part wrappers (the 1993/1501 SV base is the canonical
        witness).  This source-boundary projection moves only uniquely-bound
        payload ``chapter`` elements into operation-declared ``part`` shells;
        it never copies Finnish prose or invents a target.

        Ambiguous chapter labels remain at their payload location and are
        reported in the typed projection rather than guessed into a part.
        """

        if self.payload_language is FinlandExpressionLanguage.FI:
            return payload_tree, ExpressionStructureProjection()

        operation_tree = _parse_expression_tree(operation_bytes, role="operation")
        operation_body = self._single_body(operation_tree, role="operation structure")
        self._single_body(payload_tree, role="payload structure")
        (
            payload_tree,
            subsection_structure_projection_labels,
            missing_payload_subsection_shell_labels,
            missing_payload_subsection_shell_eids,
        ) = (
            _project_payload_subsection_boundaries(operation_tree, payload_tree)
        )

        part_specs: list[tuple[str, etree._Element, tuple[str, ...]]] = []
        chapter_to_parts: dict[str, list[str]] = {}
        for part in operation_body.iter():
            if _local_name(part) != "part":
                continue
            part_num = _first_child(part, "num")
            if part_num is None or not (part_num.text or "").strip():
                continue
            raw_part = _norm_num_token(part_num.text or "")
            raw_part = raw_part.removesuffix("osasto").removesuffix("osa")
            part_label = canonical_structural_label("part", raw_part)
            if not part_label:
                continue
            chapter_labels: list[str] = []
            for chapter in part:
                if _local_name(chapter) != "chapter":
                    continue
                chapter_num = _first_child(chapter, "num")
                if chapter_num is None or not (chapter_num.text or "").strip():
                    continue
                chapter_label = canonical_structural_label(
                    "chapter", _norm_num_token(chapter_num.text or "").removesuffix("luku")
                )
                if not chapter_label:
                    continue
                chapter_labels.append(chapter_label)
                chapter_to_parts.setdefault(chapter_label, []).append(part_label)
            part_specs.append((part_label, part, tuple(chapter_labels)))

        # Bind operation-source section labels to their exact FI part/chapter
        # wrapper.  This is a structural witness only: the section prose is
        # never copied from FI into the selected payload language.  When the
        # Swedish source genuinely omits a section that FI carries, retain a
        # number-only shell under the same chapter so later amendment replay
        # can resolve the FI-owned address without inventing Swedish text.
        operation_section_scopes: dict[str, set[tuple[str, str]]] = {}
        operation_section_chapters: dict[str, set[str]] = {}
        operation_chapter_sections: dict[str, set[str]] = {}
        operation_chapter_parts: dict[str, set[str]] = {}
        operation_chapter_cross_heading_next_sections: dict[str, tuple[str, ...]] = {}

        def collect_section_scopes(
            node: etree._Element,
            *,
            part_label: str | None = None,
            chapter_label: str | None = None,
        ) -> None:
            next_part = part_label
            next_chapter = chapter_label
            local = _local_name(node)
            if local == "part":
                num = _first_child(node, "num")
                if num is not None and (num.text or "").strip():
                    raw = _norm_num_token(num.text or "")
                    raw = raw.removesuffix("osasto").removesuffix("osa")
                    next_part = canonical_structural_label("part", raw) or None
            elif local == "chapter":
                num = _first_child(node, "num")
                if num is not None and (num.text or "").strip():
                    raw = _norm_num_token(num.text or "").removesuffix("luku")
                    next_chapter = canonical_structural_label("chapter", raw) or None
                    if next_chapter:
                        operation_chapter_sections.setdefault(next_chapter, set())
                        operation_chapter_parts.setdefault(next_chapter, set()).add(
                            next_part or ""
                        )
            elif local == "section" and next_chapter:
                num = _first_child(node, "num")
                if num is not None and (num.text or "").strip():
                    label = _section_label(node)
                    if label:
                        operation_section_chapters.setdefault(label, set()).add(
                            next_chapter
                        )
                        operation_chapter_sections.setdefault(next_chapter, set()).add(
                            label
                        )
                        if next_part:
                            operation_section_scopes.setdefault(label, set()).add(
                                (next_part, next_chapter)
                            )
            for child in node:
                collect_section_scopes(
                    child,
                    part_label=next_part,
                    chapter_label=next_chapter,
                )

        collect_section_scopes(operation_body)

        # A translated expression may not preserve cross-heading eIds (the
        # Swedish source uses ``crossHeading`` rather than the FI
        # ``chp_N__crossHeading`` form).  Bind each heading to the next typed
        # section label in the operation chapter so a payload heading can be
        # admitted by source structure rather than by translated prose.
        for chapter in operation_body.iter():
            if _local_name(chapter) != "chapter":
                continue
            num = _first_child(chapter, "num")
            if num is None or not (num.text or "").strip():
                continue
            raw = _norm_num_token(num.text or "").removesuffix("luku")
            chapter_label = canonical_structural_label("chapter", raw)
            heading_next_sections: list[str] = []
            for index, child in enumerate(chapter):
                if _local_name(child) != "crossHeading":
                    continue
                next_section = next(
                    (
                        _section_label(candidate)
                        for candidate in tuple(chapter)[index + 1 :]
                        if _local_name(candidate) == "section" and _section_label(candidate)
                    ),
                    "",
                )
                if next_section:
                    heading_next_sections.append(next_section)
            if heading_next_sections:
                operation_chapter_cross_heading_next_sections[chapter_label] = tuple(
                    heading_next_sections
                )

        ambiguous = tuple(
            sorted(
                (
                    label
                    for label, parts in chapter_to_parts.items()
                    if len(set(parts)) > 1
                ),
                key=_norm_num_token,
            )
        )
        moved: list[str] = []
        preserved_parts: list[str] = []
        missing_shells: list[str] = []
        projected = copy.deepcopy(payload_tree)
        projected_body = self._single_body(projected, role="payload structure copy")

        # A payload chapter is eligible only when it is a direct child of the
        # provisions wrapper/body. Nested chapters in a payload chapter's
        # pseudo-marker section are not structural siblings and must not be
        # hoisted by this projection.
        for parent in tuple(projected_body.iter()):
            # A translated expression may already carry the same structural
            # part wrapper as the FI operation expression.  Its chapters are
            # already in the correct containment; wrapping them again would
            # create an illegal ``part:X/part:X/chapter:Y`` path and duplicate
            # the legal container.  Preserve the existing payload wrapper as
            # a witnessed source-shape fact and leave its children untouched.
            if _local_name(parent) == "part":
                parent_num = _first_child(parent, "num")
                if parent_num is not None and (parent_num.text or "").strip():
                    raw_parent_part = _norm_num_token(parent_num.text or "")
                    raw_parent_part = raw_parent_part.removesuffix("osasto").removesuffix(
                        "osa"
                    )
                    parent_part_label = canonical_structural_label(
                        "part", raw_parent_part
                    )
                    if parent_part_label in {
                        spec[0] for spec in part_specs
                    }:
                        preserved_parts.append(parent_part_label)
                        continue
            direct_chapters = [
                child
                for child in parent
                if _local_name(child) == "chapter"
            ]
            if not direct_chapters:
                continue
            eligible: dict[str, list[etree._Element]] = {}
            for chapter in direct_chapters:
                chapter_num = _first_child(chapter, "num")
                if chapter_num is None or not (chapter_num.text or "").strip():
                    continue
                chapter_label = canonical_structural_label(
                    "chapter", _norm_num_token(chapter_num.text or "").removesuffix("kap").removesuffix("luku")
                )
                parts = chapter_to_parts.get(chapter_label)
                if parts is None or len(set(parts)) != 1:
                    continue
                eligible.setdefault(parts[0], []).append(chapter)
            if not eligible:
                continue

            replacement: list[etree._Element] = []
            emitted_parts: set[str] = set()
            for child in list(parent):
                if _local_name(child) != "chapter":
                    replacement.append(child)
                    continue
                chapter_num = _first_child(child, "num")
                chapter_label = (
                    canonical_structural_label(
                        "chapter", _norm_num_token(chapter_num.text or "").removesuffix("kap").removesuffix("luku")
                    )
                    if chapter_num is not None and (chapter_num.text or "").strip()
                    else ""
                )
                parts = chapter_to_parts.get(chapter_label)
                if parts is None or len(set(parts)) != 1 or parts[0] not in eligible:
                    replacement.append(child)
                    continue
                part_label = parts[0]
                if part_label in emitted_parts:
                    continue
                emitted_parts.add(part_label)
                part_spec = next(spec for spec in part_specs if spec[0] == part_label)
                part_copy = etree.Element(
                    part_spec[1].tag,
                    nsmap={
                        key: value
                        for key, value in part_spec[1].nsmap.items()
                        if key is not None
                    },
                )
                part_num = _first_child(part_spec[1], "num")
                if part_num is not None:
                    part_copy.append(copy.deepcopy(part_num))
                for moved_chapter in eligible[part_label]:
                    part_copy.append(moved_chapter)
                    moved_num = _first_child(moved_chapter, "num")
                    if moved_num is not None:
                        moved.append(
                            canonical_structural_label(
                                "chapter",
                                _norm_num_token(moved_num.text or "")
                                .removesuffix("kap")
                                .removesuffix("luku"),
                            )
                        )
                replacement.append(part_copy)
            parent[:] = replacement

        payload_section_labels = set(_section_labels(projected))
        direct_section_projections: list[ExpressionDirectSectionProjection] = []

        def chapter_label_for(element: etree._Element) -> str:
            num = _first_child(element, "num")
            if num is None or not (num.text or "").strip():
                return ""
            raw = _norm_num_token(num.text or "").removesuffix("kap").removesuffix(
                "luku"
            )
            return canonical_structural_label("chapter", raw)

        def payload_chapter_matches(
            chapter_label: str,
            *,
            part_label: str | None,
        ) -> list[etree._Element]:
            matches: list[etree._Element] = []
            for chapter in projected_body.iter():
                if _local_name(chapter) != "chapter" or chapter_label_for(chapter) != chapter_label:
                    continue
                if part_label is None:
                    matches.append(chapter)
                    continue
                parent_part = next(
                    (
                        ancestor
                        for ancestor in chapter.iterancestors()
                        if _local_name(ancestor) == "part"
                    ),
                    None,
                )
                if parent_part is None:
                    continue
                part_num = _first_child(parent_part, "num")
                if part_num is None or not (part_num.text or "").strip():
                    continue
                raw_part = _norm_num_token(part_num.text or "")
                raw_part = raw_part.removesuffix("osasto").removesuffix("osa")
                if canonical_structural_label("part", raw_part) == part_label:
                    matches.append(chapter)
            return matches

        # A translated source can flatten a chapter's tail into the body
        # wrapper while retaining the same typed section sequence.  Move only
        # a direct run whose section labels are owned by one FI chapter and
        # whose cross-headings have the same typed next-section boundaries.
        # This keeps the projection at the paired-source seam; replay never
        # rescans Swedish prose to infer containment.
        for chapter_label, operation_sections in sorted(
            operation_chapter_sections.items(), key=lambda item: _norm_num_token(item[0])
        ):
            parts = (operation_chapter_parts[chapter_label] if chapter_label in operation_chapter_parts else set())
            if len(parts) != 1:
                continue
            part_label = next(iter(parts)) or None
            chapters = payload_chapter_matches(chapter_label, part_label=part_label)
            if len(chapters) != 1:
                continue
            target_chapter = chapters[0]
            target_section_labels = {
                label
                for element in target_chapter.iter()
                if _local_name(element) == "section"
                for label in (_section_label(element),)
                if label
            }
            missing_sections = operation_sections - target_section_labels
            if not missing_sections:
                continue
            operation_heading_next_sections = (
                operation_chapter_cross_heading_next_sections[chapter_label] if chapter_label in operation_chapter_cross_heading_next_sections else ()
            )
            for parent in tuple(projected_body.iter()):
                if parent is target_chapter or _local_name(parent) not in {
                    "body",
                    "hcontainer",
                    "part",
                }:
                    continue
                children = list(parent)
                candidate_indices = [
                    index
                    for index, child in enumerate(children)
                    if _local_name(child) == "section"
                    and _section_label(child) in missing_sections
                    and (operation_section_chapters[_section_label(child)] if _section_label(child) in operation_section_chapters else set())
                    == {chapter_label}
                ]
                if not candidate_indices:
                    continue
                first_index, last_index = min(candidate_indices), max(candidate_indices)
                # Finlex headings introduce the following section run.  Include
                # only immediately preceding headings with a stable payload
                # eId; an unbound heading is a hard stop.
                while first_index > 0:
                    preceding = children[first_index - 1]
                    if (
                        _local_name(preceding) != "crossHeading"
                        or not preceding.get("eId")
                    ):
                        break
                    first_index -= 1
                span = children[first_index : last_index + 1]
                span_sections: list[str] = []
                span_heading_eids: list[str] = []
                span_heading_next_sections: list[str] = []
                valid_span = True
                for child_index, child in enumerate(span):
                    local = _local_name(child)
                    if local == "section":
                        label = _section_label(child)
                        if (
                            not label
                            or label not in missing_sections
                            or (operation_section_chapters[label] if label in operation_section_chapters else set())
                            != {chapter_label}
                        ):
                            valid_span = False
                            break
                        span_sections.append(label)
                    elif local == "crossHeading":
                        cross_heading_eid = child.get("eId")
                        if not cross_heading_eid:
                            valid_span = False
                            break
                        span_heading_eids.append(cross_heading_eid)
                        next_section = next(
                            (
                                _section_label(candidate)
                                for candidate in span[child_index + 1 :]
                                if _local_name(candidate) == "section"
                                and _section_label(candidate)
                            ),
                            "",
                        )
                        if not next_section:
                            valid_span = False
                            break
                        span_heading_next_sections.append(next_section)
                    else:
                        valid_span = False
                        break
                candidate_section_labels = {
                    _section_label(children[index]) for index in candidate_indices
                }
                if not valid_span or set(span_sections) != candidate_section_labels:
                    continue
                expected_heading_next_sections = tuple(
                    label
                    for label in operation_heading_next_sections
                    if label in candidate_section_labels
                )
                if tuple(span_heading_next_sections) != expected_heading_next_sections:
                    continue
                target_index = next(
                    (
                        index
                        for index, child in enumerate(children)
                        if child is target_chapter
                    ),
                    None,
                )
                if target_index is not None and target_index >= first_index:
                    continue
                for child in span:
                    parent.remove(child)
                for child in span:
                    target_chapter.append(child)
                direct_section_projections.append(
                    ExpressionDirectSectionProjection(
                        chapter_label=chapter_label,
                        section_labels=tuple(span_sections),
                        cross_heading_eids=tuple(span_heading_eids),
                    )
                )
                break

        def find_payload_chapter(part_label: str, chapter_label: str) -> etree._Element | None:
            matches: list[etree._Element] = []
            for part in projected_body.iter():
                if _local_name(part) != "part":
                    continue
                part_num = _first_child(part, "num")
                if part_num is None or not (part_num.text or "").strip():
                    continue
                raw_part = _norm_num_token(part_num.text or "")
                raw_part = raw_part.removesuffix("osasto").removesuffix("osa")
                if canonical_structural_label("part", raw_part) != part_label:
                    continue
                for chapter in part:
                    if _local_name(chapter) != "chapter":
                        continue
                    chapter_num = _first_child(chapter, "num")
                    if chapter_num is None or not (chapter_num.text or "").strip():
                        continue
                    raw_chapter = _norm_num_token(chapter_num.text or "").removesuffix(
                        "kap"
                    ).removesuffix("luku")
                    if canonical_structural_label("chapter", raw_chapter) == chapter_label:
                        matches.append(chapter)
            return matches[0] if len(matches) == 1 else None

        for section_label, scopes in sorted(operation_section_scopes.items()):
            if section_label in payload_section_labels or len(scopes) != 1:
                continue
            part_label, chapter_label = next(iter(scopes))
            chapter = find_payload_chapter(part_label, chapter_label)
            if chapter is None:
                continue
            operation_section = next(
                (
                    element
                    for element in operation_body.iter()
                    if _local_name(element) == "section"
                    and _section_label(element) == section_label
                ),
                None,
            )
            if operation_section is None:
                continue
            operation_num = _first_child(operation_section, "num")
            if operation_num is None:
                continue
            namespace = etree.QName(chapter).namespace
            section_tag = f"{{{namespace}}}section" if namespace else "section"
            num_tag = f"{{{namespace}}}num" if namespace else "num"
            shell = etree.Element(section_tag)
            shell_num = etree.SubElement(shell, num_tag)
            shell_num.text = operation_num.text
            chapter.append(shell)
            missing_shells.append(section_label)

        projection = ExpressionStructureProjection(
            moved_chapter_labels=tuple(dict.fromkeys(moved)),
            operation_part_labels=tuple(spec[0] for spec in part_specs),
            preserved_payload_part_labels=tuple(dict.fromkeys(preserved_parts)),
            ambiguous_chapter_labels=ambiguous,
            missing_payload_section_shell_labels=tuple(dict.fromkeys(missing_shells)),
            subsection_structure_projection_labels=(
                subsection_structure_projection_labels
            ),
            missing_payload_subsection_shell_labels=(
                missing_payload_subsection_shell_labels
            ),
            missing_payload_subsection_shell_eids=missing_payload_subsection_shell_eids,
            direct_section_projections=tuple(direct_section_projections),
        )
        return projected, projection

    def normalized_payload_tree(self, payload_bytes: bytes) -> etree._Element:
        """Parse the payload XML and normalize language-local structure.

        For Swedish this changes only structural ``num``/cross-heading syntax
        (``Kap.`` / ``avdelning`` → the canonical Finnish structural
        spelling).  Operative payload prose is preserved byte-for-byte.  The
        Finnish payload lane is already in the canonical structural spelling
        and is therefore parsed without Swedish marker rewriting.
        """

        root = _parse_expression_tree(payload_bytes, role="payload")
        if self.payload_language is not FinlandExpressionLanguage.SV:
            return root
        for element in root.iter():
            local = _local_name(element)
            if local in {"chapter", "part"}:
                num = _first_child(element, "num")
                if num is not None and num.text:
                    normalized = _sv_label_postprocessor(
                        local, _norm_num_token(num.text)
                    )
                    num.text = (
                        f"{normalized} luku"
                        if local == "chapter"
                        else f"{normalized} osa"
                    )
            elif local == "section":
                num = _first_child(element, "num")
                if num is not None and num.text:
                    raw_norm = _norm_num_token(num.text)
                    if raw_norm.endswith("kap"):
                        normalized = _sv_label_postprocessor("chapter", raw_norm)
                        num.text = f"{normalized} luku"
            elif local == "crossHeading":
                # Cross-heading *markers* are shared Finlex structural source
                # syntax. Only a marker-only heading is canonicalized; a title
                # containing ``avdelning`` remains untouched body text.
                text = "".join(
                    fragment if isinstance(fragment, str) else ""
                    for fragment in element.itertext()
                )
                normalized_marker = normalize_finlex_part_cross_heading_text(text)
                if normalized_marker is not None:
                    element.text = normalized_marker
                    for child in list(element):
                        element.remove(child)
        return root

    @staticmethod
    def _single_body(root: etree._Element, *, role: str) -> etree._Element:
        if _local_name(root) == "body":
            return root
        bodies = tuple(root.findall(".//{*}body"))
        if len(bodies) != 1:
            raise ExpressionLaneSourceMalformed(
                f"{FI_JOHTO_PAYLOAD_BODY_RULE_ID}: {role} expression has "
                f"{len(bodies)} body elements; expected exactly one"
            )
        return bodies[0]


def _local_name(element: etree._Element) -> str:
    tag = element.tag
    return tag.rsplit("}", 1)[-1] if isinstance(tag, str) else ""


def _parse_expression_tree(data: bytes, *, role: str) -> etree._Element:
    """Parse one paired expression and retain a bounded malformed-source witness."""

    try:
        return parse_corpus_xml(data)
    except etree.XMLSyntaxError as exc:
        snippet = data.decode("utf-8", errors="replace")[:400]
        raise ExpressionLaneSourceMalformed(
            f"{FI_JOHTO_PAYLOAD_BODY_RULE_ID}: {role} expression XML is malformed; "
            f"source_snippet={snippet!r}; parser_error={exc}"
        ) from exc


def _first_child(element: etree._Element, local_name: str) -> etree._Element | None:
    for child in element:
        if _local_name(child) == local_name:
            return child
    return None


__all__ = [
    "FI_JOHTO_PAYLOAD_BODY_RULE_ID",
    "FI_JOHTO_SV_BODY_RULE_ID",
    "FI_EXPRESSION_OPERATION_ONLY_SOURCE_GAP_RULE_ID",
    "FI_EXPRESSION_DIRECT_SECTION_CHAPTER_PROJECTION_RULE_ID",
    "ExpressionLaneSourceMalformed",
    "ExpressionLaneSourceMissing",
    "FinlandExpressionSourceGap",
    "ExpressionDirectSectionProjection",
    "ExpressionSectionStructure",
    "ExpressionSectionStructureDivergence",
    "ExpressionUnitCount",
    "FinlandExpressionLane",
    "FinlandExpressionSourcePair",
    "FinlandExpressionSourceReader",
    "require_expression_source_reader",
]
