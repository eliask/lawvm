"""Target/scope reasoning helpers for the Finnish frontend.

These helpers interpret chapter-scoped johtolause structure against the live
replay tree. They are separate from extraction and separate from deterministic
apply, so they belong in their own module rather than inside grafter.py.
"""
import hashlib
import hmac
import json
import re
import secrets
from collections import defaultdict
from dataclasses import dataclass, field
from dataclasses import replace as dc_replace
from enum import StrEnum
from functools import lru_cache
from typing import TYPE_CHECKING
from collections.abc import Iterable, Sequence

import lxml.etree as etree

from lawvm.core.ir import IRNode, LegalAddress
from lawvm.core.ir import LegalOperation as _LegalOperation
from lawvm.core.provenance import OperationSource
from lawvm.core.semantic_types import FacetKind, IRNodeKind, StructuralAction
from lawvm.finland.body_pairing import ObservedBodyUnit, build_observed_body_inventory
from lawvm.finland.helpers import _norm_num_token, canonical_structural_label
from lawvm.finland.johto_scope_mentions import collect_johto_chapter_scope_mentions
from lawvm.finland.op_provenance import (
    OpProvenance,
    RecognizerId,
    has_recognizer,
    provenance_from_witness_and_tags,
)
from lawvm.finland.scoped_section_resolver import (
    FINLAND_EXACT_PRESTATE_TRANSPARENT_WRAPPER_KINDS,
    section_paths_for_label,
)
from lawvm.finland.ops import (
    ScopeConfidence,
    ScopeResolutionConfidence,
    ScopeResolutionSource,
    _lo_path_dict,
    _lo_with_path_update,
    lo_with_added_scope_tag,
    lo_with_scope_confidence,
    lo_scope_confidence,
    move_unit_kind_from_destination,
)

if TYPE_CHECKING:
    from lawvm.finland.johtolause.api import ClauseParseResult
    from lawvm.finland.johtolause.totality import ParseTotalityResidualRow
    from lawvm.finland.statute import ReplayState

# The plural ``joista X ja Y § ... siirretään Z lukuun`` family is owned by
# ``grammar.moves.recognize_coordinated_section_move`` and reaches this phase
# through typed move destinations. Keep only the distinct singular legacy
# construction here; there is no raw-text compatibility recognizer for the
# coordinated family.
_SINGULAR_SAME_LABEL_MOVE_CLAUSE_RE = re.compile(
    r"(\d{1,4}\s{0,8}[a-z]?)\s{0,8}§\s{0,8},?\s{0,8}joka\s{1,8}(?:samalla\s{1,8})?siirretään\s{1,8}(\d{1,4}\s{0,8}[a-z]?)\s{1,8}lukuun",
    flags=re.I,
)

# Module-scope constants for restrict_sec1_fallback_to_parent hot path
_FI_NUMBERED_ITEM_RE = re.compile(r"^\d+\)\s*", re.M)
_FI_CUT_RE = re.compile(r"\bsellais(?:ena|ina)\s+kuin\b|\bsiitä\s+on\b", re.I)
_FI_SENTENCE_BOUNDARY_RE = re.compile(r"(?<=[.!?])\s+(?=[A-ZÅÄÖ])")
_FI_SCOPE_VERB_RE = re.compile(r"\b(?:kumotaan|muutetaan|lisätään|siirretään)\b[: ]*", re.I)


# ---------------------------------------------------------------------------
# Per-label clause-pattern factory — §2.4/§2.7 cache
#
# Per-call ``re.search(rf"\b{label}\s*§", chunk, flags=re.I)`` inside
# ``_chapter_chunk_mentions_section_label`` / ``_chapter_chunk_mentions_lo``
# re-compiles the same escaped label string once per (op × scope-resolver
# predicate) evaluation.  The set of distinct section labels (digits, optional
# letter suffix) AND the small family of suffix shapes (``\s*§``,
# ``\s*§:n?\s+otsikko\b``, ``\s+moment\w*``, ``\s+kohta\b``, ...) is bounded
# and repeats heavily across many calls in one compilation, so a bounded LRU
# cache is sound.  Mirrors ``finland.constraints._label_clause_pattern`` but
# uses ``\b`` (the incumbent scope.py recognizer style) instead of
# ``(?<!\d)`` — both prefixes are equivalent for digit-only labels.
# ---------------------------------------------------------------------------


@lru_cache(maxsize=512)
def _scope_section_pattern(label_pat: str, suffix: str, flags: int) -> "re.Pattern[str]":
    r"""Compile and cache a ``\b{label_pat}{suffix}`` scope.py clause prefilter.

    ``label_pat`` is the caller-constructed escaped pattern fragment for the
    section label (``re.escape(sec_label)``, ``re.escape(target)``, or
    ``rf"{re.escape(base)}\s*{re.escape(letter_suffix)}"``).  ``suffix`` is a
    fixed alternation fragment tied to the clause shape — ``\s*§`` (plain
    section-sign membership), ``\s*§(?!\s*:n?\b)`` (whole-section carry guard),
    ``\s*§:n?\s+otsikko\b`` (heading), ``\s*§:n?\s+{subsec}\s+moment\w*``
    (subsection+moment), ``\s+moment\w*`` / ``\s+kohta\b`` (subsection/item
    without §).
    """
    return re.compile(rf"\b{label_pat}{suffix}", flags=flags)


@dataclass(frozen=True, slots=True)
class _ChapterSectionIndex:
    chapter_sections_by_part: dict[str | None, dict[str, set[str]]]
    section_chapters_by_part: dict[str | None, dict[str, set[str]]]

    def has_section_in_chapter(
        self,
        section_label: str,
        chapter_label: str,
        *,
        part_label: str | None = None,
    ) -> bool:
        section_norm = _norm_num_token(section_label)
        chapter_norm = _norm_num_token(chapter_label)
        part_norm = _norm_num_token(part_label) if part_label else None
        part_map = (
            self.chapter_sections_by_part[part_norm]
            if part_norm in self.chapter_sections_by_part
            else {}
        )
        sections = part_map[chapter_norm] if chapter_norm in part_map else set()
        return section_norm in sections

    def section_chapters(
        self,
        section_label: str,
        *,
        part_label: str | None = None,
    ) -> set[str]:
        section_norm = _norm_num_token(section_label)
        part_norm = _norm_num_token(part_label) if part_label else None
        part_map = (
            self.section_chapters_by_part[part_norm]
            if part_norm in self.section_chapters_by_part
            else {}
        )
        return set(part_map[section_norm] if section_norm in part_map else set())

    def has_section_in_different_chapter(
        self,
        section_label: str,
        chapter_label: str,
        *,
        part_label: str | None = None,
    ) -> bool:
        chapter_norm = _norm_num_token(chapter_label)
        return any(
            candidate != chapter_norm
            for candidate in self.section_chapters(section_label, part_label=part_label)
        )


@dataclass(frozen=True, slots=True)
class _BaseSectionScope:
    """One immutable section occurrence's enclosing part and chapter."""

    part: str | None
    chapter: str


@dataclass(frozen=True, slots=True)
class _BaseSectionChapterIndex:
    """Duplicate-preserving section/chapter facts for one immutable base IR."""

    chapters_by_section: dict[str, tuple[str, ...]]
    chapters_by_section_part: dict[tuple[str, str], tuple[str, ...]]
    scopes_by_section: dict[str, tuple[_BaseSectionScope | None, ...]]


_CHAPTER_SECTION_INDEX_CACHE: dict[tuple[int, int], tuple[IRNode, _ChapterSectionIndex]] = {}
_CHAPTER_SECTION_INDEX_BY_PROVISION_INDEX_CACHE: dict[int, tuple[object, _ChapterSectionIndex]] = {}
_PART_SCOPED_CHAPTERS_CACHE: dict[tuple[int, int, str | None], tuple[IRNode, list[IRNode]]] = {}
_BASE_SECTION_CHAPTER_INDEX_CACHE: dict[
    int, tuple[IRNode, _BaseSectionChapterIndex]
] = {}


def clear_scope_caches() -> None:
    """Release replay-root references held by the scope indexes.

    The indexes are an intra-replay optimization.  Their values intentionally
    retain the immutable replay root (and, for part-scoped lookup, chapter
    nodes), so a process-wide cache would keep every statute replayed by a
    long-running benchmark alive.  The public replay boundary calls this after
    each statute; keeping the lifecycle here makes the ownership explicit and
    gives direct scope callers a deterministic cleanup hook as well.
    """

    _CHAPTER_SECTION_INDEX_CACHE.clear()
    _CHAPTER_SECTION_INDEX_BY_PROVISION_INDEX_CACHE.clear()
    _PART_SCOPED_CHAPTERS_CACHE.clear()
    _BASE_SECTION_CHAPTER_INDEX_CACHE.clear()


@lru_cache(maxsize=65536)
def _chapter_section_scope_for_path(
    path: tuple[tuple[str, str], ...],
) -> tuple[str | None, str, str] | None:
    if len(path) < 2 or path[-1][0] != "section" or not path[-1][1]:
        return None
    parent_kind, parent_label = path[-2]
    if parent_kind != "chapter" or not parent_label:
        return None
    part_norm = None
    for kind, label in path[:-2]:
        if kind == "part" and label:
            part_norm = _norm_num_token(label)
    return part_norm, _norm_num_token(parent_label), _norm_num_token(path[-1][1])


def _chapter_section_index(master: "ReplayState") -> _ChapterSectionIndex:
    cache_key = (id(master.ir), getattr(master, "revision", 0))
    cached = _CHAPTER_SECTION_INDEX_CACHE.get(cache_key)
    if cached is not None and cached[0] is master.ir:
        return cached[1]

    chapter_sections_by_part: dict[str | None, dict[str, set[str]]] = defaultdict(lambda: defaultdict(set))
    section_chapters_by_part: dict[str | None, dict[str, set[str]]] = defaultdict(lambda: defaultdict(set))

    provision_index = getattr(master, "provision_index", None)
    if provision_index is not None:
        provision_index_cache_key = id(provision_index)
        cached_by_provision_index = _CHAPTER_SECTION_INDEX_BY_PROVISION_INDEX_CACHE.get(
            provision_index_cache_key
        )
        if (
            cached_by_provision_index is not None
            and cached_by_provision_index[0] is provision_index
        ):
            index = cached_by_provision_index[1]
            _CHAPTER_SECTION_INDEX_CACHE[cache_key] = (master.ir, index)
            return index
        for (_kind, _label_norm), paths in provision_index.items():
            if _kind != "section":
                continue
            for path in paths:
                scope = _chapter_section_scope_for_path(path)
                if scope is None:
                    continue
                part_norm, chapter_norm, section_norm = scope
                chapter_sections_by_part[None][chapter_norm].add(section_norm)
                section_chapters_by_part[None][section_norm].add(chapter_norm)
                if part_norm is not None:
                    chapter_sections_by_part[part_norm][chapter_norm].add(section_norm)
                    section_chapters_by_part[part_norm][section_norm].add(chapter_norm)
    else:
        def _walk(node: IRNode, current_part: str | None) -> None:
            next_part = current_part
            if node.kind is IRNodeKind.PART and node.label:
                next_part = _norm_num_token(node.label)
            if node.kind is IRNodeKind.CHAPTER and node.label:
                chapter_norm = _norm_num_token(node.label)
                for child in node.children:
                    if child.kind is IRNodeKind.SECTION and child.label:
                        section_norm = _norm_num_token(child.label)
                        chapter_sections_by_part[None][chapter_norm].add(section_norm)
                        section_chapters_by_part[None][section_norm].add(chapter_norm)
                        if next_part is not None:
                            chapter_sections_by_part[next_part][chapter_norm].add(section_norm)
                            section_chapters_by_part[next_part][section_norm].add(chapter_norm)
            for child in node.children:
                _walk(child, next_part)

        _walk(master.ir, None)
    index = _ChapterSectionIndex(
        chapter_sections_by_part={
            part: dict(chapters)
            for part, chapters in chapter_sections_by_part.items()
        },
        section_chapters_by_part={
            part: dict(sections)
            for part, sections in section_chapters_by_part.items()
        },
    )
    if len(_CHAPTER_SECTION_INDEX_CACHE) > 512:
        _CHAPTER_SECTION_INDEX_CACHE.clear()
    _CHAPTER_SECTION_INDEX_CACHE[cache_key] = (master.ir, index)
    if provision_index is not None:
        if len(_CHAPTER_SECTION_INDEX_BY_PROVISION_INDEX_CACHE) > 512:
            _CHAPTER_SECTION_INDEX_BY_PROVISION_INDEX_CACHE.clear()
        _CHAPTER_SECTION_INDEX_BY_PROVISION_INDEX_CACHE[id(provision_index)] = (
            provision_index,
            index,
        )
    return index


@lru_cache(maxsize=1024)
def _fi_statute_citation_re(parent_id: str) -> "re.Pattern[str] | None":
    """Compile (cached) a statute-citation bracketed-reference pattern for parent_id."""
    try:
        year_str, num_str = parent_id.split("/")
        num = int(num_str)
    except (ValueError, AttributeError):
        return None
    return re.compile(
        rf"\(\s*{num}\s*/\s*(?:{re.escape(year_str)}|{re.escape(year_str[-2:])})\s*\)",
        re.IGNORECASE,
    )


def fi_statute_citation_spans(text: str, parent_id: str) -> tuple[tuple[int, int], ...]:
    """Return character spans for lexical citations to ``parent_id`` in ``text``."""
    if not text or not parent_id:
        return ()
    ref_re = _fi_statute_citation_re(parent_id)
    if ref_re is None:
        return ()
    return tuple((match.start(), match.end()) for match in ref_re.finditer(text))


def duplicate_section_labels_across_chapters(master_ir: IRNode) -> set[str]:
    counts: dict[str, set[str]] = {}

    def _collect(node: IRNode) -> None:
        if node.kind == IRNodeKind.CHAPTER and node.label:
            for child in node.children:
                if child.kind == IRNodeKind.SECTION and child.label:
                    counts.setdefault(child.label, set()).add(node.label)
        for child in node.children:
            _collect(child)

    _collect(master_ir)
    return {label for label, chapters in counts.items() if len(chapters) > 1}


@lru_cache(maxsize=512)
def _same_label_move_sections_for_chapter_cached(
    johto: str,
    chapter: str,
) -> tuple[str, ...]:
    """Cache the pure same-label move extraction by its textual inputs.

    This helper is consulted once per affected operation during scope repair.
    It only returns labels derived from the owned typed chapter-scope mentions
    and the bounded singular clause recognizer; it does not retain an XML tree
    or grant replay authority.  A tuple keeps the cached value immutable.
    """
    # ``johto`` is already Zs-normalized by ``_normalize_fi_parse_text``
    # upstream, but retain the incumbent normalization for direct callers.
    cleaned = re.sub(r"\s+", " ", johto or "").lower()
    wanted_chapter = _norm_num_token(str(chapter)).removesuffix("luku")
    matches: set[str] = set()
    mentions = collect_johto_chapter_scope_mentions(johto or "")
    for moved in mentions.moved_section_destinations:
        if _norm_num_token(moved.destination_chapter_label).removesuffix("luku") == wanted_chapter:
            matches.add(_norm_num_token(moved.section_label))
    for section_label, dest_chapter in _SINGULAR_SAME_LABEL_MOVE_CLAUSE_RE.findall(cleaned):
        if _norm_num_token(dest_chapter).removesuffix("luku") != wanted_chapter:
            continue
        matches.add(_norm_num_token(section_label))
    return tuple(sorted(matches))


def _same_label_move_sections_for_chapter(johto: str, chapter: str) -> set[str]:
    """Return same-label move sections without exposing mutable cache state."""

    return set(_same_label_move_sections_for_chapter_cached(johto, chapter))


def _duplicate_section_labels(master: "ReplayState") -> set[str]:
    return master.duplicate_section_labels


def chapter_chunks_from_johtolause(johto: str) -> list[tuple[str, str]]:
    # johto is already Zs-normalized by _normalize_fi_parse_text upstream.
    text = re.sub(r"\s+", " ", johto or "")
    matches = list(
        re.finditer(
            # A chapter cluster is a comma/``ja``-joined list of chapter labels
            # before ``luku``/``luvun``. Each label is a number with an optional
            # spaced letter suffix (``16 a luku`` — the comitative new-chapter
            # form ``uusi 16 a luku uusine 145 a―145 f §:ineen``). Only the last
            # label carries the suffix in the observed corpus, but allowing it on
            # every list member is harmless: the token filter below re-checks
            # each token, and a digit-only list is matched byte-identically.
            r"((?:\d+(?:\s*[a-z])?\s*,\s*)*\d+(?:\s*[a-z])?(?:\s+ja\s+\d+(?:\s*[a-z])?)?)\s+lu(?:ku|vun)\b",
            text,
            flags=re.I,
        )
    )
    chunks: list[tuple[str, str]] = []
    for idx, match in enumerate(matches):
        cluster = match.group(1)
        labels = [
            # ``16 a`` → ``16a`` so the label compares equal to the eId chapter
            # token via ``_norm_num_token``; a bare ``16`` is unchanged.
            re.sub(r"\s+", "", token.strip().lower())
            for token in re.split(r"\s*,\s*|\s+ja\s+", cluster)
            if re.fullmatch(r"\d+\s*[a-z]?", token.strip(), flags=re.I)
        ]
        if not labels:
            continue
        start = match.end()
        end = matches[idx + 1].start() if idx + 1 < len(matches) else len(text)
        # A nominative "N luku" governed by a preceding "kumotaan" is a chapter
        # *repeal target* (``kumotaan ... 14 luku``). Sections repealed in the
        # same kumotaan clause (``kumotaan 3 ja 4 luku, 47 § sekä 48 §``) belong
        # to that chapter, so the chunk must still cover them. But a later scope
        # verb (``muutetaan``/``lisätään``/``siirretään``) starts an unrelated op
        # group whose sections must not be dragged into the repealed chapter —
        # e.g. ``kumotaan ... 14 luku, muutetaan ... lisätään ... uusi 176 §``,
        # where the new 176 § belongs to its own home chapter, not 14. End the
        # repealed chapter's chunk at the first such verb.
        if _chapter_match_is_repeal_target(text, match):
            verb_boundary = re.search(
                r"\b(?:muutetaan|lisätään|siirretään|korvataan)\b",
                text[start:end],
                re.I,
            )
            if verb_boundary is not None:
                end = start + verb_boundary.start()
        chunks.append((labels[-1], text[start:end]))
    return chunks


def _chapter_match_is_repeal_target(text: str, match: "re.Match[str]") -> bool:
    """Return True when a "N luku" match is a kumotaan-governed repeal target.

    The chapter is a repeal target when its surface form is the nominative
    ``N luku`` (not the genitive ``N luvun``/illative ``N lukuun`` that head a
    scope) and the nearest governing amendment verb before it is ``kumotaan``,
    with no intervening scope verb (``muutetaan``/``lisätään``/``siirretään``).
    """
    if not re.match(r"\d+(?:\s*,\s*\d+|\s+ja\s+\d+)*\s+luku\b", text[match.start():], re.I):
        return False
    prefix = text[: match.start()]
    last_verb = None
    for verb_match in re.finditer(
        r"\b(kumotaan|muutetaan|lisätään|siirretään|korvataan)\b", prefix, re.I
    ):
        last_verb = verb_match.group(1).lower()
    return last_verb == "kumotaan"


def find_body_section_chapter(
    muutos_tree: etree._Element,
    section_norm: str,
    *,
    inventory: Sequence[ObservedBodyUnit] | None = None,
) -> str | None:
    """Return the amendment-body chapter label for *section_norm*, if present."""
    observed_units = inventory if inventory is not None else build_observed_body_inventory(muutos_tree)
    for bpu in observed_units:
        if bpu.kind == "section" and _norm_num_token(bpu.label) == section_norm and bpu.chapter_label:
            return bpu.chapter_label
    return None


def _observed_units_from_source(
    *,
    muutos_tree: etree._Element | None,
    inventory: Sequence[ObservedBodyUnit] | None,
) -> Sequence[ObservedBodyUnit]:
    if inventory is not None:
        return inventory
    if muutos_tree is None:
        return ()
    return build_observed_body_inventory(muutos_tree)


def _unit_part_label(unit: ObservedBodyUnit) -> str | None:
    return _norm_num_token(unit.part_label) if unit.part_label else None


def _body_scope_section_units(
    observed_units: Sequence[ObservedBodyUnit],
    *,
    body_chapter: str,
    body_part: str | None,
) -> list[ObservedBodyUnit]:
    body_chapter_norm = _norm_num_token(body_chapter)
    body_part_norm = _norm_num_token(body_part) if body_part else None
    return [
        unit
        for unit in observed_units
        if unit.kind == "section"
        and _norm_num_token(unit.chapter_label) == body_chapter_norm
        and _unit_part_label(unit) == body_part_norm
    ]


def retarget_heading_insert_body_chapter_from_close_live_sibling(
    *,
    muutos_tree: etree._Element | None = None,
    inventory: Sequence[ObservedBodyUnit] | None = None,
    section_norm: str,
    body_chapter: str,
    master: "ReplayState",
) -> str:
    """Retarget a stale heading-only insert wrapper from a very close live sibling."""
    if not re.fullmatch(r"\d+", section_norm):
        return body_chapter

    observed_units = _observed_units_from_source(
        muutos_tree=muutos_tree,
        inventory=inventory,
    )

    # A heading-only insertion may arrive under the amendment body's wrapper
    # chapter even though the addressed section already has one unique live
    # home.  Prefer that typed live identity over the nearby-sibling heuristic
    # below: the wrapper is editorial context, while the existing section path
    # is the executable target witness.  Requiring exactly one indexed path
    # keeps duplicate labels unresolved rather than choosing by traversal order.
    live_paths = section_paths_for_label(master.provision_index, section_norm)
    if len(live_paths) == 1:
        live_chapter = next(
            (label for kind, label in live_paths[0] if kind == "chapter"),
            None,
        )
        if live_chapter:
            return live_chapter
    elif len(live_paths) > 1:
        # A duplicate live label is an ambiguity, not a reason to let nearby
        # sibling text pick one of the incarnations.  Preserve the caller's
        # current scope so the typed ambiguity/failure lane can own it.
        return body_chapter

    scoped_units = _body_scope_section_units(
        observed_units,
        body_chapter=body_chapter,
        body_part=None,
    )
    if not scoped_units:
        return body_chapter

    target_num = int(section_norm)
    for target_unit in scoped_units:
        if _norm_num_token(target_unit.label) != section_norm:
            continue

        close_live_chapters: dict[int, set[str]] = defaultdict(set)
        for sibling in scoped_units:
            sibling_label = _norm_num_token(sibling.label)
            if not re.fullmatch(r"\d+", sibling_label):
                continue
            distance = abs(int(sibling_label) - target_num)
            if distance == 0 or distance > 2:
                continue
            live_path = master.find_section_path(sibling_label, None, None)
            if live_path is None:
                continue
            live_chapter = next((label for kind, label in live_path if kind == "chapter"), None)
            if live_chapter:
                close_live_chapters[distance].add(live_chapter)
        if close_live_chapters:
            nearest_distance = min(close_live_chapters)
            nearest_live_chapters = close_live_chapters[nearest_distance]
            if len(nearest_live_chapters) == 1:
                return next(iter(nearest_live_chapters))
        return body_chapter

    return body_chapter


def retarget_duplicate_body_section_scope_from_close_live_siblings(
    *,
    muutos_tree: etree._Element | None = None,
    inventory: Sequence[ObservedBodyUnit] | None = None,
    section_norm: str,
    body_chapter: str,
    body_part: str | None,
    master: "ReplayState",
) -> tuple[str | None, str] | None:
    """Retarget stale duplicate-labelled body scope from nearby live siblings."""
    target_match = re.fullmatch(r"(\d+)[a-z]?", section_norm, re.I)
    if target_match is None:
        return None

    observed_units = _observed_units_from_source(
        muutos_tree=muutos_tree,
        inventory=inventory,
    )
    scoped_units = _body_scope_section_units(
        observed_units,
        body_chapter=body_chapter,
        body_part=body_part,
    )
    if not scoped_units:
        return None

    target_num = int(target_match.group(1))
    is_letter_suffix_section = section_norm != str(target_num)

    for target_unit in scoped_units:
        sec_label = _norm_num_token(target_unit.label)
        if sec_label != section_norm:
            continue

        # The section being retargeted already has a live home in body_chapter:
        # the body chapter is its real chapter, not a stale duplicate-label
        # scope. Amendment bodies routinely lump sections from several target
        # chapters under one <chapter> element, so a divergent sibling in the
        # same element must not pull a correctly-placed section out of its home.
        target_live_path = master.find_section_path(str(target_num), body_chapter, body_part)
        if target_live_path is not None:
            return None

        if (
            is_letter_suffix_section
            and str(target_num) not in master.duplicate_section_labels
        ):
            stem_live_path = master.find_section_path(str(target_num), None, body_part)
            if stem_live_path is not None:
                stem_live_part = next((label for kind, label in stem_live_path if kind == "part"), None)
                stem_live_chapter = next((label for kind, label in stem_live_path if kind == "chapter"), None)
                if (
                    stem_live_chapter
                    and stem_live_chapter != body_chapter
                    and stem_live_part == body_part
                ):
                    return stem_live_part, stem_live_chapter

        close_live_scopes: dict[int, set[tuple[str | None, str]]] = defaultdict(set)
        body_chapter_corroborated = False
        for sibling in scoped_units:
            sibling_label = _norm_num_token(sibling.label)
            sibling_match = re.fullmatch(r"(\d+)[a-z]?", sibling_label, re.I)
            if sibling_match is None:
                continue
            if sibling_label != sibling_match.group(1):
                continue
            distance = abs(int(sibling_match.group(1)) - target_num)
            if distance > 2:
                continue
            if distance == 0 and not is_letter_suffix_section:
                continue
            live_path = master.find_section_path(sibling_match.group(1), None, body_part)
            if live_path is None:
                continue
            live_part = next((label for kind, label in live_path if kind == "part"), None)
            live_chapter = next((label for kind, label in live_path if kind == "chapter"), None)
            if not live_chapter:
                continue
            if live_chapter == body_chapter and live_part == body_part:
                # A close numeric sibling genuinely lives in body_chapter, so the
                # body chapter is corroborated, not stale. Amendment bodies that
                # lump sections from several target chapters under one <chapter>
                # element (the section's real chapter coming from its own live
                # home, not the XML nesting) must not drag a correctly-placed
                # neighbour out of its chapter on the strength of divergent
                # siblings that happen to be edited in the same body element.
                body_chapter_corroborated = True
                continue
            close_live_scopes[distance].add((live_part, live_chapter))

        if body_chapter_corroborated:
            return None

        if close_live_scopes:
            nearest_distance = min(close_live_scopes)
            nearest_live_scopes = close_live_scopes[nearest_distance]
            if len(nearest_live_scopes) == 1:
                return next(iter(nearest_live_scopes))
        return None

    return None


def body_has_pseudo_chapter_marker(
    muutos_tree: etree._Element,
    chapter_label: str,
    *,
    inventory: Sequence[ObservedBodyUnit] | None = None,
) -> bool:
    """Return True if the amendment body contains a pseudo-chapter marker."""
    observed_units = inventory if inventory is not None else build_observed_body_inventory(muutos_tree)
    for bpu in observed_units:
        if bpu.kind == "chapter" and bpu.label == chapter_label and bpu.source_tag == "section":
            return True
    return False


def body_has_real_chapter_container(
    muutos_tree: etree._Element,
    chapter_label: str,
    *,
    inventory: Sequence[ObservedBodyUnit] | None = None,
) -> bool:
    """Return True when the amendment body contains a real <chapter> container."""
    observed_units = inventory if inventory is not None else build_observed_body_inventory(muutos_tree)
    for bpu in observed_units:
        if bpu.kind == "chapter" and bpu.label == chapter_label and bpu.source_tag == "chapter":
            return True
    return False


def _iter_part_scoped_chapters(
    master: "ReplayState",
    *,
    part_label: str | None = None,
) -> list[IRNode]:
    wanted_part = _norm_num_token(part_label) if part_label else None
    cache_key = (id(master.ir), getattr(master, "revision", 0), wanted_part)
    cached = _PART_SCOPED_CHAPTERS_CACHE.get(cache_key)
    if cached is not None and cached[0] is master.ir:
        return cached[1]

    chapters: list[IRNode] = []

    def _walk(node: IRNode, current_part: str | None) -> None:
        next_part = current_part
        if node.kind is IRNodeKind.PART and node.label:
            next_part = _norm_num_token(node.label)
        if node.kind is IRNodeKind.CHAPTER and node.label:
            if wanted_part is None or next_part == wanted_part:
                chapters.append(node)
        for child in node.children:
            _walk(child, next_part)

    _walk(master.ir, None)
    if len(_PART_SCOPED_CHAPTERS_CACHE) > 1024:
        _PART_SCOPED_CHAPTERS_CACHE.clear()
    _PART_SCOPED_CHAPTERS_CACHE[cache_key] = (master.ir, chapters)
    return chapters


def _master_has_section_in_chapter(
    master: "ReplayState",
    section_label: str,
    chapter_label: str,
    *,
    part_label: str | None = None,
    chapter_section_index: _ChapterSectionIndex | None = None,
) -> bool:
    if chapter_section_index is None:
        chapter_section_index = _chapter_section_index(master)
    return chapter_section_index.has_section_in_chapter(
        section_label,
        chapter_label,
        part_label=part_label,
    )


def _master_has_section_in_stated_part_different_chapter(
    master: "ReplayState",
    section_label: str,
    chapter_label: str,
    *,
    part_label: str | None = None,
    chapter_section_index: _ChapterSectionIndex | None = None,
) -> bool:
    """Return True if the section exists in master within the stated part scope but NOT in the stated chapter.

    This is used to detect "johtolause carry-forward" artifacts where the PEG parser
    assigns a section to a chapter because it follows a chapter heading in the
    johtolause, but the section actually lives in a different chapter of the same
    part.  Unlike _master_has_section_in_chapter, this does NOT require the section
    to be in the stated chapter — it requires the section to be in a DIFFERENT
    chapter but within the same part scope.

    Returns False if the section does not exist in master at all within the stated
    part scope (e.g., the section has been moved to a completely different part),
    which is the signal that the explicit_chunk scope might be a legitimate
    stale-but-needed scope for the retarget mechanism.
    """
    if chapter_section_index is None:
        chapter_section_index = _chapter_section_index(master)
    return chapter_section_index.has_section_in_different_chapter(
        section_label,
        chapter_label,
        part_label=part_label,
    )


def _unique_section_chapter(
    master: "ReplayState",
    section_label: str,
    *,
    part_label: str | None = None,
    chapter_section_index: _ChapterSectionIndex | None = None,
) -> str | None:
    if chapter_section_index is None:
        chapter_section_index = _chapter_section_index(master)
    chapters = chapter_section_index.section_chapters(
        section_label,
        part_label=part_label,
    )
    if len(chapters) != 1:
        return None
    return next(iter(chapters))


def infer_letter_suffix_section_chapter_from_stem_host(
    master: "ReplayState",
    section_label: str,
    *,
    part_label: str | None = None,
    chapter_section_index: _ChapterSectionIndex | None = None,
) -> str | None:
    """Infer chapter scope for §Nα when only the bare stem §N still lives."""
    section_norm = _norm_num_token(section_label)
    if chapter_section_index is not None:
        if chapter_section_index.section_chapters(section_norm, part_label=part_label):
            return None
    else:
        if master.find_section_path(section_norm, None, part_label) is not None:
            return None
    stem_match = re.fullmatch(r"(\d+)([a-z])", section_norm, flags=re.I)
    if stem_match is None:
        return None
    stem = stem_match.group(1)
    stem_chapter = _unique_section_chapter(
        master,
        stem,
        part_label=part_label,
        chapter_section_index=chapter_section_index,
    )
    if stem_chapter is None:
        return None
    if not _master_has_section_in_chapter(
        master,
        stem,
        stem_chapter,
        part_label=part_label,
        chapter_section_index=chapter_section_index,
    ):
        return None
    return stem_chapter


def _letter_suffix_insert_live_stem_wrapper(
    master: "ReplayState",
    section_label: str,
    *,
    part_label: str | None = None,
) -> tuple[bool, bool] | None:
    """Locate the live stem of a letter-suffix section and report its wrapper.

    Returns ``(stem_unchaptered, stem_unparted)`` when the stem exists live, or
    ``None`` when it cannot be located. The op may carry a stale part wrapper
    that the stem does not actually live under, so the stem is looked up first
    with the op's part and then unparted — a stem found only at body level is
    both unchaptered and unparted, and the suffix insert's stale part wrapper
    must be dropped along with the chapter.
    """
    section_norm = _norm_num_token(section_label)
    stem_match = re.fullmatch(r"(\d+)([a-z])", section_norm, flags=re.I)
    if stem_match is None:
        return None
    find_section_path = getattr(master, "find_section_path", None)
    if not callable(find_section_path):
        return None
    live_path = None
    if part_label is not None:
        live_path = find_section_path(stem_match.group(1), None, part_label)
    if live_path is None:
        live_path = find_section_path(stem_match.group(1), None, None)
    if live_path is None:
        return None
    stem_unchaptered = not any(kind == "chapter" for kind, _label in live_path)
    stem_unparted = not any(kind == "part" for kind, _label in live_path)
    return stem_unchaptered, stem_unparted


def _source_body_places_letter_suffix_with_unchaptered_stem_wrapper(
    source_model: object | None,
    *,
    section_label: str,
    chapter_label: str,
    part_label: str | None,
) -> bool:
    if source_model is None:
        return False
    section_norm = _norm_num_token(section_label)
    match = re.fullmatch(r"(?P<stem>\d+)[a-z]", section_norm, flags=re.I)
    if match is None:
        return False
    body_section_scope = getattr(source_model, "body_section_scope", None)
    if not callable(body_section_scope):
        return False
    section_scope = body_section_scope(section_norm)
    stem_scope = body_section_scope(match.group("stem"))
    if section_scope is None or stem_scope is None:
        return False
    _section_part, section_chapter = section_scope
    _stem_part, stem_chapter = stem_scope
    chapter_norm = _norm_num_token(chapter_label)
    return (
        section_chapter is not None
        and _norm_num_token(section_chapter) == chapter_norm
        and stem_chapter is not None
        and _norm_num_token(stem_chapter) == chapter_norm
    )


def _unique_base_section_chapter(
    master: "ReplayState",
    section_label: str,
    *,
    part_label: str | None = None,
    chapter_section_index: _ChapterSectionIndex | None = None,
) -> str | None:
    norm = _norm_num_token(section_label)
    match = re.fullmatch(r"(\d+)([a-z])", norm, flags=re.I)
    if match is None:
        return None
    base_norm = match.group(1)
    if chapter_section_index is None:
        chapter_section_index = _chapter_section_index(master)
    chapters = chapter_section_index.section_chapters(
        base_norm,
        part_label=part_label,
    )
    if len(chapters) != 1:
        return None
    return next(iter(chapters))


def _build_base_section_chapter_index(base_ir: IRNode) -> _BaseSectionChapterIndex:
    """Build the exact duplicate-preserving base section/chapter lookup."""

    chapters_by_section: dict[str, list[str]] = defaultdict(list)
    chapters_by_section_part: dict[tuple[str, str], list[str]] = defaultdict(list)
    scopes_by_section: dict[str, list[_BaseSectionScope | None]] = defaultdict(list)

    def walk(
        node: IRNode,
        current_part: str | None,
        current_chapter: str | None,
    ) -> None:
        next_part = current_part
        next_chapter = current_chapter
        if node.kind is IRNodeKind.PART:
            next_part = _norm_num_token(node.label or "") or None
        elif node.kind is IRNodeKind.CHAPTER:
            next_chapter = _norm_num_token(node.label or "") or None
        elif node.kind is IRNodeKind.SECTION and node.label:
            section_norm = _norm_num_token(node.label)
            if section_norm:
                # An unchaptered occurrence also prevents a unique full scope.
                scopes_by_section[section_norm].append(
                    None if next_chapter is None else _BaseSectionScope(part=next_part, chapter=next_chapter)
                )
                if next_chapter is not None:
                    chapters_by_section[section_norm].append(next_chapter)
                    if next_part is not None:
                        chapters_by_section_part[(section_norm, next_part)].append(next_chapter)
        for child in node.children:
            walk(child, next_part, next_chapter)

    walk(base_ir, None, None)
    return _BaseSectionChapterIndex(
        chapters_by_section={
            key: tuple(values) for key, values in chapters_by_section.items()
        },
        chapters_by_section_part={
            key: tuple(values)
            for key, values in chapters_by_section_part.items()
        },
        scopes_by_section={
            key: tuple(values) for key, values in scopes_by_section.items()
        },
    )


def _base_section_chapter_index(base_ir: IRNode) -> _BaseSectionChapterIndex:
    """Return a bounded, base-identity-bound section/chapter index."""

    cache_key = id(base_ir)
    cached = _BASE_SECTION_CHAPTER_INDEX_CACHE.get(cache_key)
    if cached is not None and cached[0] is base_ir:
        return cached[1]
    index = _build_base_section_chapter_index(base_ir)
    if len(_BASE_SECTION_CHAPTER_INDEX_CACHE) >= 64:
        _BASE_SECTION_CHAPTER_INDEX_CACHE.clear()
    _BASE_SECTION_CHAPTER_INDEX_CACHE[cache_key] = (base_ir, index)
    return index


def _section_chapter_candidates_in_base_ir(
    base_ir: IRNode,
    section_label: str,
    *,
    part_label: str | None = None,
) -> tuple[str, ...]:
    """Collect original chapters for one section label from immutable FI IR."""

    wanted_section = _norm_num_token(section_label)
    wanted_part = _norm_num_token(part_label) if part_label else None
    index = _base_section_chapter_index(base_ir)
    if wanted_part is None:
        return (index.chapters_by_section[wanted_section] if wanted_section in index.chapters_by_section else ())
    return (index.chapters_by_section_part[(wanted_section, wanted_part)] if (wanted_section, wanted_part) in index.chapters_by_section_part else ())


def _unique_base_section_scope(
    base_ir: IRNode,
    section_label: str,
) -> _BaseSectionScope | None:
    """Return one complete immutable section scope, or withhold it."""

    wanted_section = _norm_num_token(section_label)
    scopes_by_section = _base_section_chapter_index(base_ir).scopes_by_section
    scopes = scopes_by_section[wanted_section] if wanted_section in scopes_by_section else ()
    return scopes[0] if len(scopes) == 1 else None


def checked_whole_section_replace_address(
    bare_address: LegalAddress,
    base_ir: IRNode | None,
) -> LegalAddress | None:
    """Carry the exact immutable-base scope into the closed checked Replace region.

    A chapter-bearing base claim needs one occurrence across the base,
    including root sections, and an exact path in the body compartment.
    A Part is address-bearing: admit only a bare section selector with an
    exact Part/chapter/section walk, retaining all three steps.
    The checked prestate binder owns the separate live occupancy proof.
    """

    if base_ir is None:
        return bare_address
    label = bare_address.path[-1][1]
    if not _section_chapter_candidates_in_base_ir(base_ir, label):
        return bare_address
    scope = _unique_base_section_scope(base_ir, label)
    if scope is None or base_ir.kind is not IRNodeKind.BODY:
        return None

    def visible_children(node: IRNode) -> Iterable[IRNode]:
        for child in node.children:
            if child.kind.value in FINLAND_EXACT_PRESTATE_TRANSPARENT_WRAPPER_KINDS:
                yield from visible_children(child)
            else:
                yield child

    steps = (("chapter", scope.chapter), ("section", label))
    if scope.part is not None:
        if bare_address.path != (("section", label),):
            return None
        steps = (("part", scope.part), *steps)
    node = base_ir
    for kind, expected_label in steps:
        matches = tuple(
            child for child in visible_children(node)
            if child.kind.value == kind and child.label == expected_label
        )
        if len(matches) != 1:
            return None
        (node,) = matches
    return dc_replace(bare_address, path=steps)


def checked_base_live_part_section_address(
    master: "ReplayState", base_ir: IRNode, target: LegalAddress,
) -> LegalAddress | None:
    """Prove the Part-bearing address of a bare whole-section Replace."""
    if (
        len(target.path) != 1 or target.path[0][0] != "section"
        or target.root is not None or target.special is not None or target.ordinals
    ):
        return None
    scoped = checked_whole_section_replace_address(target, base_ir)
    if scoped is None or len(scoped.path) != 3:
        return None
    paths = section_paths_for_label(master.provision_index, target.path[0][1])
    if len(paths) != 1:
        return None
    (native_path,) = paths
    if tuple(
        step for step in native_path if step[0] not in FINLAND_EXACT_PRESTATE_TRANSPARENT_WRAPPER_KINDS
    ) != scoped.path:
        return None
    node = master.resolve(native_path)
    if node is None or node.attrs.get("lawvm_repeal_placeholder") == "1":
        return None
    return scoped


def _unique_substantive_section_chapter(
    master: "ReplayState",
    section_label: str,
    *,
    part_label: str | None = None,
) -> str | None:
    """Return the unique live chapter carrying a non-placeholder section.

    A same-label live set can contain an editorial repeal tombstone and one
    substantive rebirth.  The placeholder bit is a typed apply-state fact, so
    using it here is a target-resolution proof rather than a text or traversal
    heuristic.  If two substantive occurrences remain, the result is
    deliberately unresolved.
    """

    wanted = _norm_num_token(section_label)
    chapters: set[str] = set()
    for chapter in _iter_part_scoped_chapters(master, part_label=part_label):
        chapter_label = _norm_num_token(chapter.label or "")
        if not chapter_label:
            continue
        for child in chapter.children:
            if (
                child.kind is IRNodeKind.SECTION
                and _norm_num_token(child.label or "") == wanted
                and child.attrs.get("lawvm_repeal_placeholder") != "1"
            ):
                chapters.add(chapter_label)
                break
    if len(chapters) != 1:
        return None
    return next(iter(chapters))


def _ir_child_matches_target_segment(node: IRNode, kind: str, label: str) -> bool:
    """Match one typed descendant address segment against an IR node.

    Finnish XML uses ``paragraph`` nodes for numbered ``kohta`` items.  The
    replay address deliberately exposes the legal level as ``item``; this
    adapter is therefore a structural representation mapping, not a textual
    or Swedish lookup.  The mapping stays local to the FI structural resolver
    and does not alter the canonical address carried by the operation.
    """

    expected_kinds: frozenset[IRNodeKind]
    if kind == "subsection":
        expected_kinds = frozenset({IRNodeKind.SUBSECTION})
    elif kind == "item":
        expected_kinds = frozenset({IRNodeKind.PARAGRAPH, IRNodeKind.ITEM})
    elif kind == "subitem":
        expected_kinds = frozenset({IRNodeKind.SUBPARAGRAPH, IRNodeKind.ITEM})
    elif kind == "paragraph":
        expected_kinds = frozenset({IRNodeKind.PARAGRAPH})
    else:
        return False
    return (
        node.kind in expected_kinds
        and node.label is not None
        and _norm_num_token(node.label) == _norm_num_token(label)
    )


def _descendant_path_count(
    node: IRNode,
    relative_path: tuple[tuple[str, str], ...],
) -> int:
    """Count physical descendant occurrences proved by typed IR children.

    Number/heading/content wrappers are transparent for this proof, but a
    different structural level is never skipped.  The count is over child
    positions, not object identity or normalized paths: a shared IR object
    appearing twice is two occurrences, and two matching terminals nested
    under one section are ambiguous.  Callers can therefore require exactly
    one occurrence before selecting a mutable part/chapter.
    """

    if not relative_path:
        return 1

    kind, label = relative_path[0]
    count = 0
    for child in node.children:
        if _ir_child_matches_target_segment(child, kind, label):
            count += _descendant_path_count(child, relative_path[1:])
            continue
        if child.kind in {
            IRNodeKind.NUM,
            IRNodeKind.HEADING,
            IRNodeKind.INTRO,
            IRNodeKind.CONTENT,
            IRNodeKind.BLOCK,
            IRNodeKind.HCONTAINER,
        }:
            count += _descendant_path_count(child, relative_path)
    return count


def _unique_live_chapter_for_base_descendant(
    master: "ReplayState",
    section_label: str,
    relative_path: tuple[tuple[str, str], ...],
    *,
    base_chapter: str,
    part_label: str | None = None,
) -> str | None:
    """Return a chapter only when one live section exposes the typed target.

    A unique base section identifies the historical provision, but it does not
    by itself authorize choosing one of several mutable same-label rebirths.
    The live descendant is a second proof: exactly one live occurrence must
    expose the requested subsection/item path, and that occurrence must remain
    in the base-proven chapter.  Any other cardinality is unresolved.
    """

    wanted_section = _norm_num_token(section_label)
    wanted_chapter = _norm_num_token(base_chapter)
    wanted_part = _norm_num_token(part_label) if part_label else None

    # Use the index when each chapter -> section path denotes one physical
    # occurrence. A repeated raw path would resolve to the first occurrence
    # each time, so enumerate its chapter children instead.
    paths = tuple(
        path
        for path in section_paths_for_label(
            master.provision_index,
            wanted_section,
            target_part=wanted_part,
        )
        if len(path) >= 2 and path[-2][0] == "chapter"
    )
    candidates: Iterable[tuple[str, IRNode | None]]
    if paths and (len(paths) == 1 or len(paths) == len(set(paths))):
        candidates = ((path[-2][1], master.resolve(path)) for path in paths)
    else:
        candidates = (
            (chapter.label or "", section)
            for chapter in _iter_part_scoped_chapters(master, part_label=wanted_part)
            for section in chapter.children
            if section.kind is IRNodeKind.SECTION
            and _norm_num_token(section.label or "") == wanted_section
        )

    matched_chapter: str | None = None
    for chapter_label, section in candidates:
        if section is None or section.kind is not IRNodeKind.SECTION:
            return None
        count = _descendant_path_count(section, relative_path)
        if count == 0:
            continue
        if count > 1 or matched_chapter is not None:
            return None
        matched_chapter = _norm_num_token(chapter_label)
    if matched_chapter != wanted_chapter:
        return None
    return matched_chapter


def _unique_base_live_descendant_scope(
    master: "ReplayState",
    base_ir: IRNode,
    section_label: str,
    relative_path: tuple[tuple[str, str], ...],
) -> _BaseSectionScope | None:
    """Join one immutable section scope to one complete live occurrence.

    The unfiltered live proof runs before the exact base-part proof.  This is
    intentional: a duplicate same-label descendant in another live part is an
    ambiguity even when the base part itself remains unique.  The returned
    scope is the existing immutable-base binding; it is not derived from the
    mutable tree and is consumed by the caller's existing typed address
    update.
    """

    base_scope = _unique_base_section_scope(base_ir, section_label)
    if base_scope is None or base_scope.part is None:
        return None
    if not relative_path:
        # A new descendant supplies no live path to distinguish homonyms.
        # Count every section occurrence, including an unchaptered one.
        paths = section_paths_for_label(master.provision_index, section_label)
        if len(paths) != 1:
            return None
        expected = (base_scope.part, base_scope.chapter, _norm_num_token(section_label))
        return base_scope if _chapter_section_scope_for_path(paths[0]) == expected else None
    global_live_chapter = _unique_live_chapter_for_base_descendant(
        master,
        section_label,
        relative_path,
        base_chapter=base_scope.chapter,
    )
    exact_live_chapter = _unique_live_chapter_for_base_descendant(
        master,
        section_label,
        relative_path,
        base_chapter=base_scope.chapter,
        part_label=base_scope.part,
    )
    if (
        global_live_chapter != base_scope.chapter
        or exact_live_chapter != base_scope.chapter
    ):
        return None
    return base_scope


BASE_UNIQUE_DESCENDANT_SCOPE_TAG = "chapter_scope_from_base_unique_descendant"


def base_live_descendant_scope_steps(
    master: "ReplayState",
    base_ir: IRNode,
    target: LegalAddress,
) -> tuple[tuple[str, str], ...] | None:
    """Prove the scope to insert before an original body section step."""
    # This label-based proof has no compartment or ordinal resolver. A facet
    # belongs to the original address and does not select an enclosing scope.
    if target.root is not None or target.ordinals:
        return None
    path = target.path
    part = path[0][1] if path and path[0][0] == "part" else None
    section_index = 1 if part is not None else 0
    if len(path) <= section_index + 1 or path[section_index][0] != "section":
        return None
    section = path[section_index][1]
    relative_path = path[section_index + 1 :]

    if part is None:
        scope = _unique_base_section_scope(base_ir, section)
        if scope is None:
            return None
        if scope.part is not None:
            proven = _unique_base_live_descendant_scope(master, base_ir, section, relative_path)
            if proven is None or proven.part is None:
                return None
            return (("part", proven.part), ("chapter", proven.chapter))
        chapter = scope.chapter
    else:
        chapters = _section_chapter_candidates_in_base_ir(base_ir, section, part_label=part)
        if len(chapters) != 1:
            return None
        (chapter,) = chapters
    if _unique_live_chapter_for_base_descendant(
        master, section, relative_path, base_chapter=chapter, part_label=part,
    ) is None:
        return None
    if part is None:
        # A chapter label can be reused in a part. The globally unique match
        # must also occupy the original chapter-only address.
        if not any(
            len(path) >= 2
            and path[-2][0] == "chapter"
            and _norm_num_token(path[-2][1]) == chapter
            and not any(kind == "part" for kind, _label in path[:-2])
            and (node := master.resolve(path)) is not None
            and _descendant_path_count(node, relative_path) == 1
            for path in section_paths_for_label(master.provision_index, section)
        ):
            return None
    return (("chapter", chapter),)


# Dash-like separators seen in comitative ranges: hyphen-minus, en/em dash,
# figure/horizontal bar (U+2013…U+2015), the finnish typographic minus.
_COMITATIVE_RANGE_DASH = r"[-‐-―−]"
# Fixed shapes. The section base is a captured digit run, not a fresh pattern
# per label. ``_chapter_chunk_mentions_section_label`` still routes its
# label-specific clauses through ``_scope_section_pattern``.
_LETTERED_RANGE_FULL_RE = re.compile(
    rf"\b(\d+)\s*([a-z])\s*{_COMITATIVE_RANGE_DASH}\s*(\d+)\s*([a-z])(?=[^§]{{0,8}}§)",
    re.I,
)
_LETTERED_RANGE_SHORT_RE = re.compile(
    rf"\b(\d+)\s*([a-z])\s*{_COMITATIVE_RANGE_DASH}\s*([a-z])(?=[^§]{{0,8}}§)",
    re.I,
)


def _lettered_range_covers(chunk: str, base: str, suffix: str) -> bool:
    r"""True when *chunk* declares a same-base letter range covering ``base+suffix``.

    Recognises the comitative new-section range ``145 a―145 f §:ineen`` (and the
    abbreviated ``145 a―f`` form), which introduces every lettered section from
    the start letter to the end letter inclusive while writing only the two
    endpoints. A section-sign must terminate the range within a short window so a
    bare numeric range (``145–147 §``) is not misread as a letter span.

    ``base``/``suffix`` come from ``_norm_num_token`` (lowercase, single letter),
    so a byte-level letter comparison is sound for the a…z suffixes in the corpus.
    """
    if not suffix or len(suffix) != 1 or not suffix.isalpha():
        return False
    # Full form ``145 a―145 f`` and abbreviated ``145 a―f``; the range must be
    # closed by a section sign (optionally the ``§:ineen`` comitative tail)
    # within a small gap so ranges of unrelated tokens are not swept in.
    for match in _LETTERED_RANGE_FULL_RE.finditer(chunk):
        if match.group(1) != base or match.group(3) != base:
            continue
        start_letter = match.group(2).lower()
        end_letter = match.group(4).lower()
        lo_letter, hi_letter = sorted((start_letter, end_letter))
        if lo_letter <= suffix <= hi_letter:
            return True
    for match in _LETTERED_RANGE_SHORT_RE.finditer(chunk):
        if match.group(1) != base:
            continue
        start_letter = match.group(2).lower()
        end_letter = match.group(3).lower()
        lo_letter, hi_letter = sorted((start_letter, end_letter))
        if lo_letter <= suffix <= hi_letter:
            return True
    return False


def _chapter_chunk_mentions_section_label(chunk: str, section_label: str) -> bool:
    norm = _norm_num_token(section_label)
    m = re.fullmatch(r"(\d+)([a-z]?)", norm, flags=re.I)
    if not m:
        return _scope_section_pattern(
            re.escape(section_label), r"\s*§", re.I
        ).search(chunk) is not None

    base, suffix = m.groups()

    def _genitive_reference_is_whole_section(match: re.Match[str]) -> bool:
        tail = chunk[match.end() : match.end() + 40]
        return not re.match(
            r"\s+\d+(?:\s+ja\s+\d+)?\s+(?:moment\w*|kohta\b)",
            tail,
            flags=re.I,
        )

    # Whole-section carry-forward must not latch onto subsection-qualified
    # mentions like ``1 §:n 4 momentti`` when choosing the governing chapter
    # chunk for a later plain ``1 §`` op.
    direct_label_pat = (
        rf"{re.escape(base)}\s*{re.escape(suffix)}"
        if suffix
        else re.escape(base)
    )
    if _scope_section_pattern(direct_label_pat, r"\s*§(?!\s*:n?\b)", re.I).search(chunk):
        return True
    if suffix:
        genitive_label = rf"{re.escape(base)}\s*{re.escape(suffix)}"
    else:
        genitive_label = re.escape(base)
    genitive_re = _scope_section_pattern(genitive_label, r"\s*§:n?\b", re.I)
    for match in genitive_re.finditer(chunk):
        if _genitive_reference_is_whole_section(match):
            return True

    if suffix:
        # Handles chains like "5 a ja 8-10 §" where only the terminal label
        # carries the section sign.
        if _scope_section_pattern(
            rf"{re.escape(base)}\s*{re.escape(suffix)}",
            r"\b(?=[^§]{0,40}§)",
            re.I,
        ).search(chunk):
            return True
        # Comitative lettered range: ``145 a―145 f §:ineen`` (also ``145 a―f``)
        # covers the whole letter span 145a..145f, of which only the endpoints
        # are written. A middle label like 145d must still match. Match a same-
        # base letter range terminated by a section sign within a short window,
        # and accept when the target's suffix falls inside the (inclusive) span.
        if _lettered_range_covers(chunk, base, suffix):
            return True
        return False

    wanted = int(base)
    for a, b, c in re.findall(r"(\d+)\s*[–-]\s*(\d+)(?:\s+ja\s+(\d+))?\s*§", chunk, flags=re.I):
        lo_, hi = sorted((int(a), int(b)))
        if lo_ <= wanted <= hi:
            return True
        if c and wanted == int(c):
            return True
    for a, b in re.findall(r"(\d+)\s+ja\s+(\d+)\s*§", chunk, flags=re.I):
        if wanted in {int(a), int(b)}:
            return True
    return False


def _chapter_chunk_mentions_lo(chunk: str, lo: _LegalOperation) -> bool:
    # This hot predicate needs only four path labels.  Preserve the incumbent
    # dictionary projection's last-value behavior for malformed duplicate kinds
    # while avoiding a temporary mapping on every chapter-chunk probe.
    sec_label = ""
    subsec: str | None = None
    item: str | None = None
    for kind, label in lo.target.path:
        if kind == "section":
            sec_label = label
        elif kind == "subsection":
            subsec = label
        elif kind == "item":
            item = label
    sec = re.escape(sec_label)
    special = lo.target.special

    def _moment_in_chunk(target: int) -> bool:
        if _scope_section_pattern(str(target), r"\s+moment\w*", re.I).search(chunk):
            return True
        for a, b in re.findall(r"(\d+)\s*[–-]\s*(\d+)\s+moment\w*", chunk, flags=re.I):
            lo_, hi = sorted((int(a), int(b)))
            if lo_ <= target <= hi:
                return True
        for a, b, c in re.findall(r"(\d+)\s*[–-]\s*(\d+)(?:\s+ja\s+(\d+))?\s+moment\w*", chunk, flags=re.I):
            lo_, hi = sorted((int(a), int(b)))
            if lo_ <= target <= hi:
                return True
            if c and target == int(c):
                return True
        for a, b in re.findall(r"(\d+)\s+ja\s+(\d+)\s+moment\w*", chunk, flags=re.I):
            if target in {int(a), int(b)}:
                return True
        return False

    def _item_in_chunk(target: str) -> bool:
        if _scope_section_pattern(re.escape(target), r"\s+kohta\b", re.I).search(chunk):
            return True
        if target.isdigit():
            wanted = int(target)
            for a, b, c in re.findall(r"(\d+)\s*[–-]\s*(\d+)(?:\s+ja\s+(\d+))?\s+kohta", chunk, flags=re.I):
                lo_, hi = sorted((int(a), int(b)))
                if lo_ <= wanted <= hi:
                    return True
                if c and wanted == int(c):
                    return True
            for a, b in re.findall(r"(\d+)\s+ja\s+(\d+)\s+kohta", chunk, flags=re.I):
                if wanted in {int(a), int(b)}:
                    return True
        return False

    if special == "heading":
        return _scope_section_pattern(sec, r"\s*§:n?\s+otsikko\b", re.I).search(chunk) is not None
    if special == "intro":
        if subsec is not None:
            return _scope_section_pattern(
                sec, rf"\s*§:n?\s+{subsec}\s+moment\w*\s+johdantokappale\b", re.I
            ).search(chunk) is not None
        return _scope_section_pattern(sec, r"\s*§:n?\s+johdantokappale\b", re.I).search(chunk) is not None
    if subsec is not None and item is not None:
        if _item_in_chunk(str(item)) and _scope_section_pattern(sec, r"\s*§", re.I).search(chunk):
            return True
        if not _scope_section_pattern(
            sec, rf"\s*§:n?\s+{subsec}\s+moment\w*", re.I
        ).search(chunk):
            return False
        return _item_in_chunk(str(item))
    if subsec is not None:
        if _scope_section_pattern(sec, r"\s*§", re.I).search(chunk) and _moment_in_chunk(int(subsec)):
            return True
        return _scope_section_pattern(
            sec, rf"\s*§:n?\s+{subsec}(?:\s+ja\s+\d+)?\s+moment", re.I
        ).search(chunk) is not None
    return _chapter_chunk_mentions_section_label(chunk, sec_label)


# --- shared source-plane descendant-scope recognizer (scope.py owner) ---------
#
# The "a parsed amendment formula names scope BELOW a section" predicate is owned
# here, next to the chapter-chunk scope grammar above (``_section_in_chunk`` /
# ``_genitive_reference_is_whole_section`` / ``_moment_in_chunk`` /
# ``_item_in_chunk``). Apply (``apply_runtime_support._section_source_names_descendant_scope``)
# and the merge subsection-shell guard (``merge._source_targets_plain_subsection``)
# previously each owned their own inline ``raw_text`` regex of this same grammar
# (an AMENDMENT-SOURCE → legal-state reach-back per AGENTS.md §1.12). They now call
# the single owner below; scope.py is the canonical parser for this construction
# family, so the regexes live here behind ``owning_parser`` waivers and the callers
# pass the already-typed source text as a plain ``text`` argument.
# Subsection/moment target templates: the target label is escaped and
# interpolated per call (mirrors the original merge guard exactly).
_SUBSECTION_MOMENT_INTRO_TPL = r"\b{target}\s+momentin\s+johdanto\w*"
_SUBSECTION_PLAIN_MOMENT_TPL = r"\b{target}\s+momentti\b"


_SOURCE_DESCENDANT_SCOPE_PARSE_AUTH_KEY = secrets.token_bytes(32)


def _source_descendant_scope_parse_auth_tag(
    *,
    source_text_hash: str,
    authority_blocked: bool,
    matched: frozenset[LegalAddress],
    whole_section: frozenset[LegalAddress],
    unresolved: frozenset[LegalAddress],
    facet_subsumed: frozenset[LegalAddress],
) -> bytes:
    def address_key(address: LegalAddress) -> tuple[str, str]:
        return (address.root or "", repr((address.path, address.ordinals, address.special)))

    body = repr(
        (
            source_text_hash,
            authority_blocked,
            tuple(sorted(matched, key=address_key)),
            tuple(sorted(whole_section, key=address_key)),
            tuple(sorted(unresolved, key=address_key)),
            tuple(sorted(facet_subsumed, key=address_key)),
        )
    ).encode("utf-8")
    return hmac.digest(_SOURCE_DESCENDANT_SCOPE_PARSE_AUTH_KEY, body, "sha256")


@dataclass(frozen=True, slots=True)
class SourceDescendantScopeParse:
    """Exact-source scope projection produced by the canonical johto parser."""

    source_text_hash: str
    authority_blocked: bool
    matched: frozenset[LegalAddress]
    whole_section: frozenset[LegalAddress]
    unresolved: frozenset[LegalAddress]
    facet_subsumed: frozenset[LegalAddress]
    _parser_auth_tag: bytes = field(repr=False, compare=False)

    def __post_init__(self) -> None:
        if (
            type(self.source_text_hash) is not str
            or not self.source_text_hash.startswith("sha256:")
            or len(self.source_text_hash) != len("sha256:") + 64
        ):
            raise ValueError("source descendant-scope parse needs an exact source hash")
        if type(self.authority_blocked) is not bool:
            raise TypeError("source descendant-scope authority_blocked must be bool")
        for field_name, addresses in (
            ("matched", self.matched),
            ("whole_section", self.whole_section),
            ("unresolved", self.unresolved),
            ("facet_subsumed", self.facet_subsumed),
        ):
            if type(addresses) is not frozenset or any(
                type(address) is not LegalAddress
                for address in addresses
            ):
                raise TypeError(
                    f"source descendant-scope {field_name} must be a frozenset of LegalAddress"
                )
        if not self.facet_subsumed <= self.whole_section:
            raise ValueError(
                "source descendant-scope subsumed facets must be whole-section targets"
            )
        if self.facet_subsumed & (self.matched | self.unresolved):
            raise ValueError(
                "source descendant-scope subsumed facets must be disjoint from matched and unresolved targets"
            )
        if (
            (self.matched & self.whole_section)
            or (self.matched & self.unresolved)
            or (self.whole_section & self.unresolved)
        ):
            raise ValueError("source descendant-scope target partitions must be disjoint")
        expected_tag = _source_descendant_scope_parse_auth_tag(
            source_text_hash=self.source_text_hash,
            authority_blocked=self.authority_blocked,
            matched=self.matched,
            whole_section=self.whole_section,
            unresolved=self.unresolved,
            facet_subsumed=self.facet_subsumed,
        )
        if (
            type(self._parser_auth_tag) is not bytes
            or not hmac.compare_digest(self._parser_auth_tag, expected_tag)
        ):
            raise ValueError(
                "source descendant-scope parse must be minted by the canonical projector"
            )


def _source_descendant_scope_parse(
    *,
    source_text_hash: str,
    authority_blocked: bool,
    matched: frozenset[LegalAddress],
    whole_section: frozenset[LegalAddress],
    unresolved: frozenset[LegalAddress],
    facet_subsumed: frozenset[LegalAddress],
) -> SourceDescendantScopeParse:
    return SourceDescendantScopeParse(
        source_text_hash=source_text_hash,
        authority_blocked=authority_blocked,
        matched=matched,
        whole_section=whole_section,
        unresolved=unresolved,
        facet_subsumed=facet_subsumed,
        _parser_auth_tag=_source_descendant_scope_parse_auth_tag(
            source_text_hash=source_text_hash,
            authority_blocked=authority_blocked,
            matched=matched,
            whole_section=whole_section,
            unresolved=unresolved,
            facet_subsumed=facet_subsumed,
        ),
    )


def normalize_section_host_address(
    address: LegalAddress | None,
) -> LegalAddress | None:
    """Return the exact normalized replay host through its section step."""

    if (
        type(address) is not LegalAddress
        or not _legal_address_identity_is_well_formed(address)
    ):
        return None
    host_path: list[tuple[str, str]] = []
    for index, (kind, label) in enumerate(address.path):
        if type(kind) is not str or type(label) is not str or not kind:
            return None
        if kind == "hcontainer":
            host_path.append((kind, label))
            continue
        if kind not in {"part", "chapter", "section"}:
            break
        normalized = (
            canonical_structural_label(kind, label)
            if kind in {"part", "chapter"}
            else _norm_num_token(label)
        )
        host_path.append((kind, normalized))
        if kind == "section":
            return LegalAddress(
                path=tuple(host_path),
                ordinals=tuple(
                    (ordinal_index, ordinal)
                    for ordinal_index, ordinal in address.ordinals
                    if ordinal_index <= index
                ),
                root=address.root,
            )
    return None


def _section_host_grammar_key(
    address: LegalAddress,
) -> LegalAddress | None:
    """Project one known publisher wrapper only for source-grammar comparison.

    The authenticated carrier retains the exact replay host. This lossy key is
    local to matching parser-emitted part/chapter/section coordinates.
    """

    binding = normalize_section_host_address(address)
    if binding is None:
        return None
    path = binding.path
    wrapper_offset = 0
    if path and path[0] == ("hcontainer", ""):
        path = path[1:]
        wrapper_offset = 1
    if (
        not path
        or any(kind == "hcontainer" for kind, _label in path)
        or binding.root is not None
        or any(index >= wrapper_offset for index, _ordinal in binding.ordinals)
    ):
        return None
    return LegalAddress(path=path)


def _grammar_key_contains_source_host(
    target_key: LegalAddress,
    source_host: LegalAddress,
) -> bool:
    """Whether one source-named host is the suffix of the resolved replay host.

    The canonical parser emits only the levels the operative formula names. The
    resolved host may carry an independently proved part/chapter prefix (for
    example a unique immutable-base descendant). Binding the source-named
    suffix keeps the cue tied to that host without pretending the source named
    the inferred prefix; a conflicting source-named prefix does not match.
    """

    if (
        source_host.special is not None
        or source_host.root is not None
        or source_host.ordinals
        or not source_host.path
        or len(source_host.path) > len(target_key.path)
    ):
        return False
    return target_key.path[-len(source_host.path) :] == source_host.path


def _legal_address_identity_is_well_formed(
    address: LegalAddress | None,
) -> bool:
    if type(address) is not LegalAddress:
        return False
    if address.root is not None and not address.root:
        return False
    if any(
        type(kind) is not str
        or type(label) is not str
        or not kind
        for kind, label in address.path
    ):
        return False
    return not any(
        type(index) is not int
        or type(ordinal) is not int
        or index < 0
        or index >= len(address.path)
        or ordinal < 1
        for index, ordinal in address.ordinals
    )


def _project_source_descendant_scope_targets(
    parse_result: "ClauseParseResult",
    *,
    source_text: str,
    full_totality_residuals: tuple["ParseTotalityResidualRow", ...],
) -> SourceDescendantScopeParse:
    """Project target granularity from an exact canonical parser result."""

    from lawvm.core.clause_ast import clause_ast_to_legal_ops

    matched: set[LegalAddress] = set()
    whole_section: set[LegalAddress] = set()
    unresolved: set[LegalAddress] = set()
    facet_hosts: dict[LegalAddress, set[FacetKind]] = {}
    authority_blocked = bool(
        parse_result.used_legacy_fallback
        or parse_result.is_failed
        or parse_result.residuals
        or parse_result.lowering_diagnostics
        or full_totality_residuals
    )
    for op in clause_ast_to_legal_ops(parse_result.clause_ast):
        host_address = normalize_section_host_address(op.target)
        if host_address is None:
            continue
        section_index = next(
            (
                index
                for index, (kind, _label) in enumerate(op.target.path)
                if kind == "section"
            ),
            -1,
        )
        if section_index >= 0 and section_index < len(op.target.path) - 1:
            matched.add(host_address)
        elif op.target.special is not None:
            if op.target.path == host_address.path:
                facet_hosts.setdefault(host_address, set()).add(
                    op.target.special
                )
            else:
                # A facet on a deeper unit is not the host section's own facet.
                unresolved.add(host_address)
        else:
            whole_section.add(host_address)
    facet_subsumed: set[LegalAddress] = set()
    for host_address, facets in facet_hosts.items():
        if (
            host_address in whole_section
            and host_address not in matched
            and facets == {FacetKind.HEADING}
        ):
            facet_subsumed.add(host_address)
        else:
            unresolved.add(host_address)
    ambiguous_hosts = (
        (matched & whole_section)
        | (matched & unresolved)
        | (whole_section & unresolved)
    )
    if ambiguous_hosts:
        matched.difference_update(ambiguous_hosts)
        whole_section.difference_update(ambiguous_hosts)
        unresolved.update(ambiguous_hosts)
    return _source_descendant_scope_parse(
        source_text_hash=_source_descendant_scope_text_hash(source_text),
        authority_blocked=authority_blocked,
        matched=frozenset(matched),
        whole_section=frozenset(whole_section),
        unresolved=frozenset(unresolved),
        facet_subsumed=frozenset(facet_subsumed),
    )


def source_descendant_scope_parse_from_result(
    parse_result: "ClauseParseResult",
    *,
    source_text: str,
) -> SourceDescendantScopeParse:
    """Bind one canonical parse to the exact source and full totality check."""

    from lawvm.finland.johtolause.api import ClauseParseResult
    from lawvm.finland.johtolause.totality import (
        PARSE_TOTALITY_FULL,
        evaluate_parse_totality,
    )

    if type(parse_result) is not ClauseParseResult:
        raise TypeError("source descendant-scope projection requires ClauseParseResult")
    if parse_result.clause_ast.source_text != source_text:
        raise ValueError(
            "FI_SOURCE_DESCENDANT_SCOPE_PARSE_SOURCE_MISMATCH: canonical parse "
            "does not bind the supplied operative formula"
        )
    full_totality = evaluate_parse_totality(
        source_text,
        PARSE_TOTALITY_FULL,
        parsed_ops=parse_result.parsed_ops,
    )
    return _project_source_descendant_scope_targets(
        parse_result,
        source_text=source_text,
        full_totality_residuals=tuple(full_totality.residuals),
    )


@lru_cache(maxsize=8192)
def _parse_source_descendant_scope_targets(
    text: str,
) -> SourceDescendantScopeParse:
    """Parse a source not already owned by an upstream canonical result."""

    from lawvm.finland.johtolause.api import parse_clause
    from lawvm.finland.johtolause.totality import PARSE_TOTALITY_FULL

    parse_result = parse_clause(text, totality_policy=PARSE_TOTALITY_FULL)
    return _project_source_descendant_scope_targets(
        parse_result,
        source_text=text,
        full_totality_residuals=tuple(parse_result.parse_totality_residuals),
    )


class _SourceDescendantScopeMintToken:
    """Unexported constructor capability held only by the canonical parser."""


_SOURCE_DESCENDANT_SCOPE_MINT_TOKEN = _SourceDescendantScopeMintToken()
_SOURCE_DESCENDANT_SCOPE_AUTH_KEY = secrets.token_bytes(32)


class SourceDescendantScopeResult:
    """Typed outcome of the source descendant-scope predicate.

    The disposition is grammar-owned. ``source_statute`` and
    ``source_text_hash`` bind that conclusion to the exact OperationSource the
    lowering factory parsed; replay may compare those evidence identities but
    may not re-derive scope semantics from ``raw_text``.
    """

    __slots__ = (
        "_cue_text",
        "_disposition",
        "_parser_auth_tag",
        "_source_statute",
        "_source_text_hash",
        "_target_address",
    )
    _cue_text: str | None
    _disposition: SourceDescendantScopeDisposition
    _parser_auth_tag: bytes
    _source_statute: str
    _source_text_hash: str
    _target_address: LegalAddress

    def __new__(
        cls,
        *,
        disposition: SourceDescendantScopeDisposition,
        target_address: LegalAddress,
        source_statute: str,
        source_text_hash: str,
        cue_text: str | None = None,
        _mint_token: _SourceDescendantScopeMintToken | None = None,
    ) -> SourceDescendantScopeResult:
        if cls is not SourceDescendantScopeResult:
            raise TypeError("SourceDescendantScopeResult subclasses cannot be minted")
        if _mint_token is not _SOURCE_DESCENDANT_SCOPE_MINT_TOKEN:
            raise TypeError(
                "SourceDescendantScopeResult is minted only by the canonical parser"
            )
        self = super().__new__(cls)
        object.__setattr__(self, "_disposition", disposition)
        object.__setattr__(self, "_target_address", target_address)
        object.__setattr__(self, "_source_statute", source_statute)
        object.__setattr__(self, "_source_text_hash", source_text_hash)
        object.__setattr__(self, "_cue_text", cue_text)
        object.__setattr__(
            self,
            "_parser_auth_tag",
            _source_descendant_scope_auth_tag(
                disposition=disposition,
                target_address=target_address,
                source_statute=source_statute,
                source_text_hash=source_text_hash,
                cue_text=cue_text,
            ),
        )
        if not source_descendant_scope_result_is_well_formed(self):
            raise ValueError("malformed SourceDescendantScopeResult")
        return self

    def __setattr__(self, name: str, value: object) -> None:
        raise AttributeError(f"{type(self).__name__} is immutable")

    def __eq__(self, other: object) -> bool:
        if type(other) is not SourceDescendantScopeResult:
            return NotImplemented
        return (
            self._disposition is other._disposition
            and self._target_address == other._target_address
            and self._source_statute == other._source_statute
            and self._source_text_hash == other._source_text_hash
            and self._cue_text == other._cue_text
            and self._parser_auth_tag == other._parser_auth_tag
        )

    def __hash__(self) -> int:
        return hash(
            (
                self._disposition,
                self._target_address,
                self._source_statute,
                self._source_text_hash,
                self._cue_text,
                self._parser_auth_tag,
            )
        )

    @property
    def disposition(self) -> SourceDescendantScopeDisposition:
        return self._disposition

    @property
    def section_label(self) -> str:
        return dict(self.target_address.path).get("section", "")

    @property
    def target_address(self) -> LegalAddress:
        return self._target_address

    @property
    def source_statute(self) -> str:
        return self._source_statute

    @property
    def source_text_hash(self) -> str:
        return self._source_text_hash

    @property
    def cue_text(self) -> str | None:
        return self._cue_text

    @property
    def matched(self) -> bool:
        return self.disposition is SourceDescendantScopeDisposition.MATCHED

    @property
    def unparsed_cue(self) -> str | None:
        if self.disposition is SourceDescendantScopeDisposition.UNRESOLVED_CUE:
            return self.cue_text
        return None


class SourceDescendantScopeDisposition(StrEnum):
    """Closed outcomes of the FI descendant-scope construction parser."""

    MATCHED = "matched"
    CLEAN_NEGATIVE = "clean_negative"
    UNRESOLVED_CUE = "unresolved_cue"
    SOURCE_UNAVAILABLE = "source_unavailable"
    NOT_APPLICABLE = "not_applicable"


def _source_descendant_scope_text_hash(text: str) -> str:
    """Content identity used only to bind a parsed fact to its source witness."""

    return "sha256:" + hashlib.sha256(text.encode("utf-8")).hexdigest()


def _source_descendant_scope_auth_tag(
    *,
    disposition: SourceDescendantScopeDisposition,
    target_address: LegalAddress,
    source_statute: str,
    source_text_hash: str,
    cue_text: str | None,
) -> bytes:
    """Authenticate the in-memory parser result body; the tag is never emitted."""

    body = json.dumps(
        [
            disposition.value,
            {
                "root": target_address.root,
                "path": target_address.path,
                "ordinals": target_address.ordinals,
                "special": (
                    target_address.special.value
                    if target_address.special is not None
                    else None
                ),
            },
            source_statute,
            source_text_hash,
            cue_text,
        ],
        ensure_ascii=False,
        separators=(",", ":"),
    ).encode("utf-8")
    return hmac.digest(_SOURCE_DESCENDANT_SCOPE_AUTH_KEY, body, "sha256")


def source_descendant_scope_result_is_well_formed(
    result: SourceDescendantScopeResult,
) -> bool:
    """Validate the closed disposition without consulting source prose."""

    if type(result.disposition) is not SourceDescendantScopeDisposition:
        return False
    if not _legal_address_identity_is_well_formed(result.target_address):
        return False
    if result.disposition is SourceDescendantScopeDisposition.NOT_APPLICABLE:
        if result.target_address.leaf_kind() == "section":
            return False
    elif normalize_section_host_address(result.target_address) != result.target_address:
        return False
    if type(result.source_statute) is not str:
        return False
    if (
        type(result.source_text_hash) is not str
        or not result.source_text_hash.startswith("sha256:")
        or len(result.source_text_hash) != len("sha256:") + 64
    ):
        return False
    if result.disposition is SourceDescendantScopeDisposition.UNRESOLVED_CUE:
        cue_well_formed = type(result.cue_text) is str and bool(result.cue_text)
    else:
        cue_well_formed = result.cue_text is None
    if not cue_well_formed or type(result._parser_auth_tag) is not bytes:
        return False
    expected_tag = _source_descendant_scope_auth_tag(
        disposition=result.disposition,
        target_address=result.target_address,
        source_statute=result.source_statute,
        source_text_hash=result.source_text_hash,
        cue_text=result.cue_text,
    )
    return hmac.compare_digest(result._parser_auth_tag, expected_tag)


def _source_descendant_scope_result(
    *,
    disposition: SourceDescendantScopeDisposition,
    target_address: LegalAddress,
    source_statute: str,
    source_text_hash: str,
    cue_text: str | None = None,
) -> SourceDescendantScopeResult:
    """Mint one parser-authenticated result; no other construction site owns it."""

    return SourceDescendantScopeResult(
        disposition=disposition,
        target_address=target_address,
        source_statute=source_statute,
        source_text_hash=source_text_hash,
        cue_text=cue_text,
        _mint_token=_SOURCE_DESCENDANT_SCOPE_MINT_TOKEN,
    )


def source_names_descendant_scope_below_section(
    source: OperationSource | None,
    target_address: LegalAddress,
    *,
    parsed_scope: SourceDescendantScopeParse | None = None,
) -> SourceDescendantScopeResult:
    """Whether source names scope below the exact section-host address.

    Reproduces the ``N §:n ... moment/kohta/alakohta`` descendant-scope grammar.
    Returns a typed result so callers can witness the unparsed-cue residual
    instead of conflating it with a clean negative.
    """
    target_binding = normalize_section_host_address(target_address)
    if target_binding is None:
        raise ValueError(
            "descendant-scope target must carry a typed section-host address"
        )
    source_statute = source.statute_id if source is not None else ""
    text = source.raw_text if source is not None else ""
    text_hash = _source_descendant_scope_text_hash(text)
    if not text.strip():
        return _source_descendant_scope_result(
            disposition=SourceDescendantScopeDisposition.SOURCE_UNAVAILABLE,
            target_address=target_binding,
            source_statute=source_statute,
            source_text_hash=text_hash,
        )
    target = _section_host_grammar_key(target_binding)
    if target is None:
        return _source_descendant_scope_result(
            disposition=SourceDescendantScopeDisposition.UNRESOLVED_CUE,
            target_address=target_binding,
            source_statute=source_statute,
            source_text_hash=text_hash,
            cue_text=text,
        )
    if parsed_scope is not None and type(parsed_scope) is not SourceDescendantScopeParse:
        raise TypeError("parsed_scope must be exactly SourceDescendantScopeParse")
    parsed = (
        parsed_scope
        if (
            parsed_scope is not None
            and parsed_scope.source_text_hash == text_hash
        )
        else _parse_source_descendant_scope_targets(text)
    )
    if parsed.authority_blocked:
        return _source_descendant_scope_result(
            disposition=SourceDescendantScopeDisposition.UNRESOLVED_CUE,
            target_address=target_binding,
            source_statute=source_statute,
            source_text_hash=text_hash,
            cue_text=text,
        )
    if any(
        _grammar_key_contains_source_host(target, source_host)
        for source_host in parsed.matched
    ):
        return _source_descendant_scope_result(
            disposition=SourceDescendantScopeDisposition.MATCHED,
            target_address=target_binding,
            source_statute=source_statute,
            source_text_hash=text_hash,
        )
    if any(
        _grammar_key_contains_source_host(target, source_host)
        for source_host in parsed.unresolved
    ):
        return _source_descendant_scope_result(
            disposition=SourceDescendantScopeDisposition.UNRESOLVED_CUE,
            target_address=target_binding,
            source_statute=source_statute,
            source_text_hash=text_hash,
            cue_text=text,
        )
    # A whole-section target parsed by the same grammar is proof of a clean
    # negative even when a sibling target in the clause is descendant-scoped.
    if any(
        _grammar_key_contains_source_host(target, source_host)
        for source_host in parsed.whole_section
    ):
        return _source_descendant_scope_result(
            disposition=SourceDescendantScopeDisposition.CLEAN_NEGATIVE,
            target_address=target_binding,
            source_statute=source_statute,
            source_text_hash=text_hash,
        )
    # The lowering op names this target, but the canonical source parser did not
    # account for it. Preserve that disagreement instead of manufacturing a
    # clean negative from absence.
    return _source_descendant_scope_result(
        disposition=SourceDescendantScopeDisposition.UNRESOLVED_CUE,
        target_address=target_binding,
        source_statute=source_statute,
        source_text_hash=text_hash,
        cue_text=text,
    )


def source_descendant_scope_not_applicable(
    source: OperationSource | None,
    target_address: LegalAddress,
) -> SourceDescendantScopeResult:
    """Mint the closed non-section outcome bound to the exact target identity."""

    if (
        not _legal_address_identity_is_well_formed(target_address)
        or target_address.leaf_kind() == "section"
    ):
        raise ValueError(
            "not-applicable descendant scope requires a non-section LegalAddress"
        )
    source_statute = source.statute_id if source is not None else ""
    text = source.raw_text if source is not None else ""
    return _source_descendant_scope_result(
        disposition=SourceDescendantScopeDisposition.NOT_APPLICABLE,
        target_address=target_address,
        source_statute=source_statute,
        source_text_hash=_source_descendant_scope_text_hash(text),
    )


def source_targets_plain_subsection_moment(text: str, target_paragraph: int) -> bool:
    """Whether the source formula targets the plain ``N momentti`` subsection.

    The moment-INTRO (``N momentin johdanto``) is an explicit negative: targeting
    the intro is not targeting the plain subsection. Reproduces the merge
    subsection-shell guard predicate.
    """
    normalized = " ".join(text.casefold().split())
    if not normalized:
        return False
    target = re.escape(str(target_paragraph))
    # lawvm-regex: owning_parser scope.py owns the subsection/moment scope grammar
    if re.search(_SUBSECTION_MOMENT_INTRO_TPL.format(target=target), normalized):
        return False
    # lawvm-regex: owning_parser scope.py owns the subsection/moment scope grammar
    return re.search(_SUBSECTION_PLAIN_MOMENT_TPL.format(target=target), normalized) is not None


@lru_cache(maxsize=512)
def _johtolause_explicitly_binds_chapter_section(
    johto: str,
    chapter: str,
    section: str,
) -> bool:
    """Return a pure prefilter result for one source/query triple.

    Scope recovery asks the same normalized clause and labels repeatedly while
    elaborating one amendment group.  This bounded cache avoids rebuilding the
    same parametrized regexes and rescanning the same text.  The result remains
    a prefilter only; typed scope carriers and replay validation own the legal
    decision.
    """
    def _chapter_pat(label: str) -> str:
        norm = _norm_num_token(str(label))
        m = re.fullmatch(r"(\d+)([a-z])?", norm, flags=re.I)
        if not m:
            return re.escape(str(label))
        num, suffix = m.groups()
        return rf"{re.escape(num)}\s*{re.escape(suffix)}" if suffix else re.escape(num)

    def _section_pat(label: str) -> str:
        norm = _norm_num_token(str(label))
        m = re.fullmatch(r"(\d+)([a-z])?", norm, flags=re.I)
        if not m:
            return re.escape(str(label))
        num, suffix = m.groups()
        if suffix:
            return rf"{re.escape(num)}\s*{re.escape(suffix)}"
        return rf"{re.escape(num)}(?!\s*[a-z])"

    def _section_list_pat(label: str) -> str:
        norm = _norm_num_token(str(label))
        m = re.fullmatch(r"(\d+)([a-z])?", norm, flags=re.I)
        if not m:
            return re.escape(str(label))
        num, suffix = m.groups()
        return rf"{re.escape(num)}\s*{re.escape(suffix)}" if suffix else re.escape(num)

    # johto is already Zs-normalized by _normalize_fi_parse_text upstream.
    text = re.sub(r"\s+", " ", johto or "")
    chapter_pat = _chapter_pat(str(chapter))
    section_pat = _section_pat(str(section))
    section_list_pat = _section_list_pat(str(section))
    if (
        re.search(
            # Negative lookahead: "X luvun otsikko" means only the chapter heading
            # belongs to chapter X -- the sections listed after "otsikko" are not
            # chapter-scoped by this phrase.
            rf"\b{chapter_pat}\s+luvun\s+(?!otsikko\b)[^§]{{0,120}}\b{section_pat}\b[^§]{{0,40}}§",
            text,
            flags=re.I,
        ) is not None
        or re.search(
            rf"\b{chapter_pat}\s+lukuun\b.{{0,220}}\b{section_pat}\b.{{0,80}}§",
            text,
            flags=re.I,
        ) is not None
    ):
        return True

    # Section may be implicitly covered by an en-dash range (e.g. "8 lukuun uusi 31–33 §"
    # covers §32 even though "32" does not appear literally in the text).
    sec_norm = _norm_num_token(str(section))
    sec_m = re.fullmatch(r"(\d+)([a-z])?", sec_norm, flags=re.I)
    if sec_m and not sec_m.group(2):  # plain integer section only — letter-suffix not a range endpoint
        sec_int = int(sec_m.group(1))
        for chp_m in re.finditer(
            rf"\b{chapter_pat}\s+lukuun\b",
            text,
            flags=re.I,
        ):
            window = text[chp_m.end() : chp_m.end() + 300]
            for rng_m in re.finditer(r"\b(\d+)\s*[–\-]\s*(\d+)\b", window):
                lo_val, hi_val = int(rng_m.group(1)), int(rng_m.group(2))
                if lo_val < sec_int < hi_val:  # strictly interior (endpoints already matched above)
                    # Confirm a § follows the range within reasonable distance
                    after = window[rng_m.end() : rng_m.end() + 80]
                    if re.search(r"§", after):
                        return True

    lower_text = text.lower()
    chapter_tail = f"{_norm_num_token(str(chapter)).removesuffix('luku')} lukuun".lower()
    chapter_idx = lower_text.find(chapter_tail)
    if chapter_idx < 0:
        return False

    move_window = lower_text[max(0, chapter_idx - 80) : chapter_idx]
    if "siirret" not in move_window:
        return False

    prefix = text[max(0, chapter_idx - 200) : chapter_idx]
    if "§" not in prefix:
        return False

    norm_section = _norm_num_token(str(section))
    listed_sections = {
        _norm_num_token(match.group(0))
        for match in re.finditer(r"\d+\s*[a-z]?", prefix, flags=re.I)
    }
    if norm_section not in listed_sections:
        return False

    return re.search(
        rf"\b{section_list_pat}\b(?:\s+ja\s+\d+[a-z]?)?\s*§|\b{section_list_pat}\b(?=[^§]{{0,32}}§)",
        prefix,
        flags=re.I,
    ) is not None


def _johtolause_explicitly_mentions_chaptered_section_target(
    johto: str,
    chapter: str,
    section: str,
) -> bool:
    def _chapter_pat(label: str) -> str:
        norm = _norm_num_token(str(label))
        m = re.fullmatch(r"(\d+)([a-z])?", norm, flags=re.I)
        if not m:
            return re.escape(str(label))
        num, suffix = m.groups()
        return rf"{re.escape(num)}\s*{re.escape(suffix)}" if suffix else re.escape(num)

    def _section_pat(label: str) -> str:
        norm = _norm_num_token(str(label))
        m = re.fullmatch(r"(\d+)([a-z])?", norm, flags=re.I)
        if not m:
            return re.escape(str(label))
        num, suffix = m.groups()
        if suffix:
            return rf"{re.escape(num)}\s*{re.escape(suffix)}"
        return rf"{re.escape(num)}(?!\s*[a-z])"

    text = re.sub(r"\s+", " ", johto or "")
    chapter_pat = _chapter_pat(chapter)
    section_pat = _section_pat(section)
    return re.search(
        rf"\b{chapter_pat}\s+luvu?[n]?\s+{section_pat}\s*§",
        text,
        flags=re.I,
    ) is not None


def strip_unjustified_chapter_scope_from_unique_sections(
    los: list[_LegalOperation],
    johto: str,
    master: "ReplayState",
    source_model: object | None = None,
) -> list[_LegalOperation]:
    explicit_scope_notes = {
        "renumber_clause",
        "renumber_backref_clause",
    }

    def _master_has_any_chapters() -> bool:
        stack = [master.ir]
        while stack:
            node = stack.pop()
            if node.kind == IRNodeKind.CHAPTER and node.label:
                return True
            stack.extend(reversed(node.children))
        return False

    chapter_heading_anchors: set[str] = set()
    for lo in los:
        section_seen = False
        chapter_label: str | None = None
        for kind, label in lo.target.path:
            if kind == "section":
                section_seen = True
            elif kind == "chapter":
                chapter_label = label
        if chapter_label and not section_seen:
            chapter_heading_anchors.add(_norm_num_token(str(chapter_label)))

    master_has_any_chapters = _master_has_any_chapters()
    duplicate_labels = _duplicate_section_labels(master)
    result = []
    for lo in los:
        section: str | None = None
        chapter: str | None = None
        part: str | None = None
        subsection: str | None = None
        item: str | None = None
        paragraph: str | None = None
        for kind, label in lo.target.path:
            if kind == "section":
                section = label
            elif kind == "chapter":
                chapter = label
            elif kind == "part":
                part = label
            elif kind == "subsection":
                subsection = label
            elif kind == "item":
                item = label
            elif kind == "paragraph":
                paragraph = label
        scope_tags = lo.provenance_tags
        scope_confidence = lo.scope_confidence
        special = lo.target.special
        facet = special.value if special is not None else None
        if not master_has_any_chapters:
            if not section or not chapter:
                result.append(lo)
                continue
            has_descendant_target = bool(
                subsection
                or item
                or paragraph
                or facet in {"intro", "heading"}
            )
            if (
                not has_descendant_target
                or explicit_scope_notes.intersection(scope_tags)
                or move_unit_kind_from_destination(lo.move_destination) in {"chapter", "part"}
                or _johtolause_explicitly_binds_chapter_section(johto, str(chapter), str(section))
                or _johtolause_explicitly_mentions_chaptered_section_target(johto, str(chapter), str(section))
            ):
                result.append(lo)
                continue
            section_norm = _norm_num_token(str(section))
            live_path = master.find_section_path(section_norm, None, str(part) if part else None)
            live_chapter = (
                next((label for kind, label in live_path if kind == "chapter"), None)
                if live_path is not None
                else None
            )
            if live_path is None or live_chapter is not None or section_norm in duplicate_labels:
                result.append(lo)
                continue
            lo_new = _lo_with_path_update(lo, chapter=None)
            result.append(lo_with_added_scope_tag(lo_new, "chapter_scope_stripped_flat_unique_descendant"))
            continue
        if not section or not chapter:
            result.append(lo)
            continue
        if (
            (
                "chapter_scope_from_explicit_chunk" in scope_tags
                or (
                    isinstance(scope_confidence, ScopeConfidence)
                    and scope_confidence.source is ScopeResolutionSource.EXPLICIT_CHUNK
                )
            )
            and lo.action is not StructuralAction.INSERT
            and not subsection
            and not item
            and not paragraph
            and facet not in {"intro", "heading"}
            # Preserve explicit_chunk scope UNLESS the section exists in master
            # within the same part scope but in a DIFFERENT chapter — which is the
            # signature of a johtolause carry-forward artifact (PEG grouping pulled
            # the section into a preceding chapter heading's chunk even though the
            # section lives elsewhere in the same part).
            # Do NOT strip when the section is absent from the stated part entirely
            # (e.g., it has moved to a different part); the retarget mechanism in
            # _compile_group relies on the explicit_chunk source flag to find the
            # section's new live path.
            and not _master_has_section_in_stated_part_different_chapter(
                master,
                str(section),
                str(chapter),
                part_label=str(part) if part else None,
            )
        ):
            result.append(lo)
            continue
        if explicit_scope_notes.intersection(scope_tags):
            result.append(lo)
            continue
        # PRIMARY: grammar-authoritative move carrier. The coordinated same-label
        # family has no raw-text fallback at this phase.
        if move_unit_kind_from_destination(lo.move_destination) in {"chapter", "part"}:
            result.append(lo)
            continue
        section_norm = _norm_num_token(str(section))
        if chapter and section_norm in _same_label_move_sections_for_chapter(johto, str(chapter)):
            result.append(lo)
            continue
        # For subsection-level INSERT ops (path includes 'subsection', 'item', or
        # 'paragraph'), the chapter comes from johtolause carry-forward, not from the
        # section being new there.  The section must already exist somewhere in the
        # master.  If it exists uniquely in a *different* chapter, strip the scope
        # before the johtolause-binding check, which is too broad for comma-separated
        # lists (it matches "1 lukuun...§N" even when §N is a subsection target in a
        # different chapter).
        if lo.action is StructuralAction.INSERT and (
            subsection
            or item
            or paragraph
            or facet in {"intro", "heading"}
        ):
            if _johtolause_explicitly_mentions_chaptered_section_target(
                johto,
                str(chapter),
                str(section),
            ):
                result.append(lo)
                continue
            exact_chapter = _unique_section_chapter(
                master,
                str(section),
                part_label=str(part) if part else None,
            )
            if exact_chapter is not None and _norm_num_token(str(chapter)) != exact_chapter:
                lo_new = _lo_with_path_update(lo, chapter=None)
                strip_tag = (
                    "chapter_scope_stripped_section_facet_insert"
                    if facet in {"intro", "heading"}
                    else "chapter_scope_stripped_subsection_insert"
                )
                result.append(lo_with_added_scope_tag(lo_new, strip_tag))
                continue
        if _johtolause_explicitly_binds_chapter_section(johto, str(chapter), str(section)):
            result.append(lo)
            continue
        if lo.action is StructuralAction.INSERT:
            live_stem_wrapper = _letter_suffix_insert_live_stem_wrapper(
                master,
                str(section),
                part_label=str(part) if part else None,
            )
            if (
                not (
                    subsection
                    or item
                    or paragraph
                    or facet in {"intro", "heading"}
                )
                and live_stem_wrapper is not None
                and live_stem_wrapper[0]
                and not _johtolause_explicitly_mentions_chaptered_section_target(
                    johto,
                    str(chapter),
                    str(section),
                )
                and _source_body_places_letter_suffix_with_unchaptered_stem_wrapper(
                    source_model,
                    section_label=str(section),
                    chapter_label=str(chapter),
                    part_label=str(part) if part else None,
                )
            ):
                # Drop the stale chapter wrapper, and the stale part wrapper too
                # when the live stem itself sits at body level (unparted) — the
                # suffix must follow its stem's placement.
                stem_unparted = live_stem_wrapper[1]
                lo_new = (
                    _lo_with_path_update(lo, chapter=None, part=None)
                    if stem_unparted
                    else _lo_with_path_update(lo, chapter=None)
                )
                result.append(lo_with_added_scope_tag(lo_new, "chapter_scope_stripped_stale_stem_body_wrapper"))
                continue
            # If the section doesn't yet exist in the op's stated chapter, this
            # INSERT is genuinely creating a new section there. A section that
            # happens to live in a *different* chapter (e.g. a VÄLIAIKAINEN
            # amendment that placed §4a in ch:15 while the current amendment
            # inserts §4a into ch:3) is not a reason to strip chapter scope.
            if not _master_has_section_in_chapter(
                master,
                str(section),
                str(chapter),
                part_label=str(part) if part else None,
            ):
                result.append(lo)
                continue
            exact_chapter = _unique_section_chapter(
                master,
                str(section),
                part_label=str(part) if part else None,
            )
            if exact_chapter is not None and _norm_num_token(str(chapter)) != exact_chapter:
                lo_new = _lo_with_path_update(lo, chapter=None)
                result.append(lo_with_added_scope_tag(lo_new, "chapter_scope_stripped_unique_section"))
                continue
            base_chapter = _unique_base_section_chapter(
                master,
                str(section),
                part_label=str(part) if part else None,
            )
            if base_chapter is not None and _norm_num_token(str(chapter)) != base_chapter:
                lo_new = _lo_with_path_update(lo, chapter=None)
                result.append(lo_with_added_scope_tag(lo_new, "chapter_scope_stripped_unique_section"))
                continue
        if _master_has_section_in_chapter(
            master,
            str(section),
            str(chapter),
            part_label=str(part) if part else None,
        ):
            result.append(lo)
            continue
        if _norm_num_token(str(chapter)) not in chapter_heading_anchors:
            result.append(lo)
            continue
        if section_norm in duplicate_labels:
            if lo.action is StructuralAction.INSERT:
                result.append(lo)
                continue
            lo_new = _lo_with_path_update(lo, chapter=None)
            result.append(
                lo_with_added_scope_tag(
                    lo_new,
                    "chapter_scope_stripped_duplicate_label_outside_stated_chapter",
                )
            )
            continue
        lo_new = _lo_with_path_update(lo, chapter=None)
        result.append(lo_with_added_scope_tag(lo_new, "chapter_scope_stripped_unique_section"))
    return result


def assign_chapter_scope_from_johtolause(
    los: list[_LegalOperation],
    johto: str,
    master: "ReplayState",
    *,
    base_ir: IRNode | None = None,
    offer_checked_part_section_scope: bool = False,
) -> list[_LegalOperation]:
    duplicate_labels = _duplicate_section_labels(master)
    chapter_section_index = _chapter_section_index(master)
    chunks = chapter_chunks_from_johtolause(johto)

    result = list(los)
    cursor = 0
    last_section_norm: str | None = None
    last_section_chapter: str | None = None
    for i, lo in enumerate(los):
        section_seen = False
        section_label: str | None = None
        chapter_label: str | None = None
        part_value: str | None = None
        subsection_value: str | None = None
        item_value: str | None = None
        paragraph_value: str | None = None
        for kind, label in lo.target.path:
            if kind == "section":
                section_seen = True
                section_label = label
            elif kind == "chapter":
                chapter_label = label
            elif kind == "part":
                part_value = label
            elif kind == "subsection":
                subsection_value = label
            elif kind == "item":
                item_value = label
            elif kind == "paragraph":
                paragraph_value = label
        if not section_seen or chapter_label:
            continue

        if section_label is None:
            raise AssertionError("invariant violated: section_label is not None")
        section_label = str(section_label)
        section_norm = _norm_num_token(section_label)
        part_label = str(part_value) if part_value else None
        section_index = next(
            (
                index
                for index, (kind, _label) in enumerate(lo.target.path)
                if kind == "section"
            ),
            -1,
        )
        relative_target_path = (
            tuple(lo.target.path[section_index + 1 :])
            if section_index >= 0
            else ()
        )
        special = lo.target.special
        facet = special.value if special is not None else None
        if (
            last_section_norm == section_norm
            and last_section_chapter
            and _master_has_section_in_chapter(
                master,
                section_label,
                last_section_chapter,
                part_label=part_label,
                chapter_section_index=chapter_section_index,
            )
        ):
            if base_ir is not None and lo.action is StructuralAction.INSERT and part_label is None:
                # A later insertion may be a new child of the already named
                # section.  Re-prove the existing host's complete
                # source/base/live scope before carrying the part; the new
                # child's absent live occurrence cannot prove it itself.
                full_base_scope = _unique_base_live_descendant_scope(
                    master,
                    base_ir,
                    section_label,
                    (),
                )
                if (
                    full_base_scope is not None
                    and full_base_scope.chapter == last_section_chapter
                ):
                    lo_new = _lo_with_path_update(
                        lo,
                        part=full_base_scope.part,
                        chapter=full_base_scope.chapter,
                    )
                    result[i] = lo_with_scope_confidence(
                        lo_with_added_scope_tag(
                            lo_new,
                            "chapter_scope_from_base_unique_section",
                        ),
                        ScopeConfidence(
                            tag="chapter_scope_from_base_unique_section",
                            source=ScopeResolutionSource.IMMUTABLE_BASE_IDENTITY,
                            confidence=ScopeResolutionConfidence.INFERRED,
                            resolved_chapter=full_base_scope.chapter,
                        ),
                    )
                    continue
            base_descendant_chapter = None
            if base_ir is not None and relative_target_path:
                if part_label is None:
                    full_base_scope = _unique_base_live_descendant_scope(
                        master,
                        base_ir,
                        section_label,
                        relative_target_path,
                    )
                    if (
                        full_base_scope is not None
                        and full_base_scope.chapter == last_section_chapter
                    ):
                        lo_new = _lo_with_path_update(
                            lo,
                            part=full_base_scope.part,
                            chapter=full_base_scope.chapter,
                        )
                        result[i] = lo_with_scope_confidence(
                            lo_with_added_scope_tag(
                                lo_new,
                                BASE_UNIQUE_DESCENDANT_SCOPE_TAG,
                            ),
                            ScopeConfidence(
                                tag=BASE_UNIQUE_DESCENDANT_SCOPE_TAG,
                                source=ScopeResolutionSource.IMMUTABLE_BASE_IDENTITY,
                                confidence=ScopeResolutionConfidence.INFERRED,
                                resolved_chapter=full_base_scope.chapter,
                            ),
                        )
                        continue
                    base_chapters = _section_chapter_candidates_in_base_ir(
                        base_ir,
                        section_label,
                    )
                    base_scope = _unique_base_section_scope(base_ir, section_label)
                    if (
                        len(base_chapters) == 1
                        and base_scope is not None
                        and base_scope.part is None
                    ):
                        base_chapter = base_chapters[0]
                        base_descendant_chapter = (
                            _unique_live_chapter_for_base_descendant(
                                master,
                                section_label,
                                relative_target_path,
                                base_chapter=base_chapter,
                            )
                        )
                    # Once the immutable base names a section, an unscoped
                    # descendant cannot fall back to the prior operation's
                    # chapter.  A moved, missing, duplicate, or conflicting
                    # live occurrence remains unresolved.
                    if (
                        base_descendant_chapter is None
                        and _section_chapter_candidates_in_base_ir(
                            base_ir,
                            section_label,
                        )
                    ):
                        continue
                else:
                    base_chapters = _section_chapter_candidates_in_base_ir(
                        base_ir,
                        section_label,
                        part_label=part_label,
                    )
                    base_chapter = (
                        next(iter(base_chapters)) if len(base_chapters) == 1 else None
                    )
                    if base_chapter is not None:
                        base_descendant_chapter = (
                            _unique_live_chapter_for_base_descendant(
                                master,
                                section_label,
                                relative_target_path,
                                base_chapter=base_chapter,
                                part_label=part_label,
                            )
                        )
            if (
                base_descendant_chapter is not None
                and base_descendant_chapter == last_section_chapter
            ):
                lo_new = _lo_with_path_update(lo, chapter=base_descendant_chapter)
                result[i] = lo_with_scope_confidence(
                    lo_with_added_scope_tag(
                        lo_new,
                        BASE_UNIQUE_DESCENDANT_SCOPE_TAG,
                    ),
                    ScopeConfidence(
                        tag=BASE_UNIQUE_DESCENDANT_SCOPE_TAG,
                        source=ScopeResolutionSource.IMMUTABLE_BASE_IDENTITY,
                        confidence=ScopeResolutionConfidence.INFERRED,
                        resolved_chapter=base_descendant_chapter,
                    ),
                )
                continue
            lo_new = _lo_with_path_update(lo, chapter=last_section_chapter)
            result[i] = lo_with_added_scope_tag(lo_new, "chapter_scope_carry_forward")
            continue

        if lo.action is StructuralAction.INSERT:
            if base_ir is not None and part_label is None:
                # An inserted descendant is not present in the live tree yet,
                # so its leaf path cannot establish the enclosing part.  The
                # existing section occurrence is the independently checked
                # source/base/live identity witness: require one unique base
                # section with a part and one matching live section across the
                # complete population before carrying that full scope to the
                # new child.  This deliberately withholds moved, duplicate,
                # or wrong-part hosts instead of copying a prior operation's
                # context.
                full_base_scope = _unique_base_live_descendant_scope(
                    master,
                    base_ir,
                    section_label,
                    (),
                )
                if full_base_scope is not None:
                    lo_new = _lo_with_path_update(
                        lo,
                        part=full_base_scope.part,
                        chapter=full_base_scope.chapter,
                    )
                    result[i] = lo_with_scope_confidence(
                        lo_with_added_scope_tag(
                            lo_new,
                            "chapter_scope_from_base_unique_section",
                        ),
                        ScopeConfidence(
                            tag="chapter_scope_from_base_unique_section",
                            source=ScopeResolutionSource.IMMUTABLE_BASE_IDENTITY,
                            confidence=ScopeResolutionConfidence.INFERRED,
                            resolved_chapter=full_base_scope.chapter,
                        ),
                    )
                    last_section_norm = section_norm
                    last_section_chapter = full_base_scope.chapter
                    continue
            stem_host_chapter = infer_letter_suffix_section_chapter_from_stem_host(
                master,
                section_label,
                part_label=part_label,
                chapter_section_index=chapter_section_index,
            )
            if stem_host_chapter is not None:
                lo_new = _lo_with_path_update(lo, chapter=stem_host_chapter)
                result[i] = lo_with_scope_confidence(
                    lo_with_added_scope_tag(
                        lo_new,
                        "chapter_scope_from_letter_suffix_stem_host",
                    ),
                    ScopeConfidence(
                        tag="chapter_scope_from_letter_suffix_stem_host",
                        source=ScopeResolutionSource.LIVE_STEM_HOST,
                        confidence=ScopeResolutionConfidence.INFERRED,
                        resolved_chapter=stem_host_chapter,
                    ),
                )
                last_section_norm = section_norm
                last_section_chapter = stem_host_chapter
                continue

        if chunks:
            matched_chunk = False
            for idx in range(cursor, len(chunks)):
                chapter_label, chunk = chunks[idx]
                if _chapter_chunk_mentions_lo(chunk, lo):
                    if lo.action is StructuralAction.INSERT and (
                        subsection_value
                        or item_value
                        or paragraph_value
                        or facet in {"intro", "heading"}
                    ):
                        live_path = master.find_section_path(
                            section_norm, None, part_label
                        )
                        live_chapter = (
                            next((label for kind, label in live_path if kind == "chapter"), None)
                            if live_path is not None
                            else None
                        )
                        if (
                            live_path is not None
                            and live_chapter is None
                            and section_norm not in duplicate_labels
                            and not _johtolause_explicitly_mentions_chaptered_section_target(
                                johto,
                                chapter_label,
                                section_label,
                            )
                        ):
                            continue
                    insert_live_stem_wrapper = _letter_suffix_insert_live_stem_wrapper(
                        master,
                        section_label,
                        part_label=part_label,
                    )
                    if (
                        lo.action is StructuralAction.INSERT
                        and not (
                            subsection_value
                            or item_value
                            or paragraph_value
                            or facet in {"intro", "heading"}
                        )
                        and insert_live_stem_wrapper is not None
                        and insert_live_stem_wrapper[0]
                        and not _johtolause_explicitly_mentions_chaptered_section_target(
                            johto,
                            chapter_label,
                            section_label,
                        )
                    ):
                        continue
                    if (
                        lo.action is not StructuralAction.INSERT
                        and not _master_has_section_in_chapter(
                            master,
                            section_label,
                            chapter_label,
                            part_label=part_label,
                            chapter_section_index=chapter_section_index,
                        )
                    ):
                        continue
                    lo_new = _lo_with_path_update(lo, chapter=chapter_label)
                    note = (
                        "chapter_scope_from_preamble"
                        if section_norm in duplicate_labels
                        else "chapter_scope_from_explicit_chunk"
                    )
                    result[i] = lo_with_scope_confidence(
                        lo_with_added_scope_tag(lo_new, note),
                        ScopeConfidence(
                            tag=note,
                            source=(
                                ScopeResolutionSource.PREAMBLE
                                if note == "chapter_scope_from_preamble"
                                else ScopeResolutionSource.EXPLICIT_CHUNK
                            ),
                            confidence=(
                                ScopeResolutionConfidence.INFERRED
                                if note == "chapter_scope_from_preamble"
                                else ScopeResolutionConfidence.EXPLICIT
                            ),
                            resolved_chapter=chapter_label,
                        ),
                    )
                    last_section_norm = section_norm
                    last_section_chapter = chapter_label
                    cursor = idx
                    matched_chunk = True
                    break
            if matched_chunk:
                continue

        if lo.action is StructuralAction.INSERT:
            if base_ir is not None:
                # The immutable base is the identity witness for an unscoped
                # section even when the mutable tree currently contains a
                # different live-unique rebirth.  Do not let that rebirth win
                # merely because it is easier to find by traversal.
                base_chapters = _section_chapter_candidates_in_base_ir(
                    base_ir,
                    section_label,
                    part_label=part_label,
                )
                base_chapter = (
                    next(iter(base_chapters)) if len(base_chapters) == 1 else None
                )
                if base_chapter is not None and _master_has_section_in_chapter(
                    master,
                    section_label,
                    base_chapter,
                    part_label=part_label,
                    chapter_section_index=chapter_section_index,
                ):
                    lo_new = _lo_with_path_update(lo, chapter=base_chapter)
                    result[i] = lo_with_added_scope_tag(
                        lo_new,
                        "chapter_scope_from_base_unique_section",
                    )
                    last_section_norm = section_norm
                    last_section_chapter = base_chapter
                if base_chapters:
                    # A proven-but-gone or ambiguous base occurrence remains
                    # unresolved.  Never fall through to a mutable live
                    # fallback.  When the base has no occurrence at all this
                    # is a genuinely new section, so the existing typed live
                    # collision/source-body rules may still resolve it.
                    continue
            exact_chapter = _unique_section_chapter(
                master,
                section_label,
                part_label=part_label,
                chapter_section_index=chapter_section_index,
            )
            if exact_chapter is not None:
                lo_new = _lo_with_path_update(lo, chapter=exact_chapter)
                result[i] = lo_with_added_scope_tag(lo_new, "chapter_scope_carry_forward")
                last_section_norm = section_norm
                last_section_chapter = exact_chapter
                continue
            base_chapter = _unique_base_section_chapter(
                master,
                section_label,
                part_label=part_label,
                chapter_section_index=chapter_section_index,
            )
            if base_chapter is not None:
                lo_new = _lo_with_path_update(lo, chapter=base_chapter)
                result[i] = lo_with_added_scope_tag(
                    lo_new,
                    "chapter_scope_from_base_unique_section"
                    if base_ir is not None
                    else "chapter_scope_carry_forward",
                )
                last_section_norm = section_norm
                last_section_chapter = base_chapter
                continue

        if lo.action is not StructuralAction.INSERT:
            if base_ir is not None:
                full_base_scope = (
                    _unique_base_section_scope(base_ir, section_label)
                    if part_label is None
                    else None
                )
                if (
                    full_base_scope is not None
                    and full_base_scope.part is not None
                    and relative_target_path
                ):
                    # The shared proof establishes uniqueness over every
                    # live part before the exact immutable part is checked.
                    # A chapter-only result is not safe when the same
                    # section/descendant also exists in another part.
                    proven_scope = _unique_base_live_descendant_scope(
                        master,
                        base_ir,
                        section_label,
                        relative_target_path,
                    )
                    if proven_scope is not None:
                        lo_new = _lo_with_path_update(
                            lo,
                            part=proven_scope.part,
                            chapter=proven_scope.chapter,
                        )
                        result[i] = lo_with_scope_confidence(
                            lo_with_added_scope_tag(
                                lo_new,
                                BASE_UNIQUE_DESCENDANT_SCOPE_TAG,
                            ),
                            ScopeConfidence(
                                tag=BASE_UNIQUE_DESCENDANT_SCOPE_TAG,
                                source=ScopeResolutionSource.IMMUTABLE_BASE_IDENTITY,
                                confidence=ScopeResolutionConfidence.INFERRED,
                                resolved_chapter=proven_scope.chapter,
                            ),
                        )
                        last_section_norm = section_norm
                        last_section_chapter = proven_scope.chapter
                    # A unique immutable part is a binding obligation for this
                    # descendant route.  If the current lineage moved,
                    # disappeared, or became ambiguous, do not fall back to a
                    # chapter-only live search.
                    continue
                base_chapters = _section_chapter_candidates_in_base_ir(
                    base_ir,
                    section_label,
                    part_label=part_label,
                )
                base_chapter = (
                    next(iter(base_chapters)) if len(base_chapters) == 1 else None
                )
                if base_chapter is not None and relative_target_path:
                    descendant_chapter = _unique_live_chapter_for_base_descendant(
                        master,
                        section_label,
                        relative_target_path,
                        base_chapter=base_chapter,
                        part_label=part_label,
                    )
                    if descendant_chapter is not None:
                        lo_new = _lo_with_path_update(lo, chapter=descendant_chapter)
                        result[i] = lo_with_scope_confidence(
                            lo_with_added_scope_tag(
                                lo_new,
                                BASE_UNIQUE_DESCENDANT_SCOPE_TAG,
                            ),
                            ScopeConfidence(
                                tag=BASE_UNIQUE_DESCENDANT_SCOPE_TAG,
                                source=ScopeResolutionSource.IMMUTABLE_BASE_IDENTITY,
                                confidence=ScopeResolutionConfidence.INFERRED,
                                resolved_chapter=descendant_chapter,
                            ),
                        )
                        last_section_norm = section_norm
                        last_section_chapter = descendant_chapter
                        continue
                # An immutable base identity is authoritative only when its
                # unique chapter still carries the named live section.  A
                # proven base chapter that disappeared/reborn, or an
                # ambiguous base, is a blocking scope frontier: do not fall
                # through to a live-unique traversal choice.  Live-unique
                # recovery is reserved for genuinely new sections absent from
                # the immutable base (the INSERT collision exception above).
                if (
                    not relative_target_path
                    and base_chapter is not None
                    and _master_has_section_in_chapter(
                        master,
                        section_label,
                        base_chapter,
                        part_label=part_label,
                        chapter_section_index=chapter_section_index,
                    )
                ):
                    full_target = (
                        checked_base_live_part_section_address(master, base_ir, lo.target)
                        if offer_checked_part_section_scope and lo.action is StructuralAction.REPLACE
                        else None
                    )
                    lo_new = (
                        dc_replace(lo, target=full_target) if full_target is not None
                        else _lo_with_path_update(lo, chapter=base_chapter)
                    )
                    result[i] = lo_with_added_scope_tag(
                        lo_new,
                        "chapter_scope_from_base_unique_section",
                    )
                    last_section_norm = section_norm
                    last_section_chapter = base_chapter
                # ``base_chapters`` is intentionally inspected even when no
                # candidate survives: zero means a genuinely new section,
                # while two or more means an ambiguous historical identity.
                # Only the former may use the ordinary live resolver.
                if base_chapters:
                    continue
                substantive_chapter = _unique_substantive_section_chapter(
                    master,
                    section_label,
                    part_label=part_label,
                )
                if substantive_chapter is not None:
                    lo_new = _lo_with_path_update(lo, chapter=substantive_chapter)
                    result[i] = lo_with_added_scope_tag(
                        lo_new,
                        "chapter_scope_from_live_unique_substantive_section",
                    )
                    last_section_norm = section_norm
                    last_section_chapter = substantive_chapter
                continue
            exact_chapter = _unique_section_chapter(
                master,
                section_label,
                part_label=part_label,
                chapter_section_index=chapter_section_index,
            )
            if (
                exact_chapter is not None
                and _master_has_section_in_chapter(
                    master,
                    section_label,
                    exact_chapter,
                    part_label=part_label,
                    chapter_section_index=chapter_section_index,
                )
            ):
                lo_new = _lo_with_path_update(lo, chapter=exact_chapter)
                result[i] = lo_with_added_scope_tag(
                    lo_new,
                    "chapter_scope_from_unique_live_section",
                )
                last_section_norm = section_norm
                last_section_chapter = exact_chapter
                continue
            stem_host_chapter = infer_letter_suffix_section_chapter_from_stem_host(
                master,
                section_label,
                part_label=part_label,
                chapter_section_index=chapter_section_index,
            )
            if stem_host_chapter is not None:
                lo_new = _lo_with_path_update(lo, chapter=stem_host_chapter)
                result[i] = lo_with_added_scope_tag(
                    lo_new,
                    "chapter_scope_from_letter_suffix_stem_host",
                )
                last_section_norm = section_norm
                last_section_chapter = stem_host_chapter
                continue

        last_section_norm = None
        last_section_chapter = None
    return result


def assign_scope_from_renumber_destinations(
    los: list[_LegalOperation],
) -> list[_LegalOperation]:
    """Carry section scope from immediately preceding renumber destinations.

    This handles clauses that first rename a section and then target the new
    label without restating its enclosing chapter/part, e.g. ``5 §:n numero
    159:ksi ... sekä lisätään 159 §:ään uusi 4 momentti``.
    """

    result = list(los)
    _assign_explicit_jolloin_target_scope(result)
    _assign_jolloin_renumber_scope_from_companion_targets(result)
    pending_section_destination: tuple[str, str | None, str | None] | None = None

    for i, lo in enumerate(los):
        section: str | None = None
        chapter: str | None = None
        part: str | None = None
        for kind, label in lo.target.path:
            if kind == "section":
                section = label
            elif kind == "chapter":
                chapter = label
            elif kind == "part":
                part = label

        if section and lo.action is not StructuralAction.RENUMBER and pending_section_destination is not None:
            pending_section, carried_chapter, carried_part = pending_section_destination
            if _norm_num_token(section) != pending_section:
                pending_section_destination = None
            else:
                updates: dict[str, str] = {}
                scope_tags = list(lo.provenance_tags)

                if chapter is None and carried_chapter:
                    updates["chapter"] = carried_chapter
                    if "chapter_scope_carry_forward" not in scope_tags:
                        scope_tags.append("chapter_scope_carry_forward")
                if part is None and carried_part:
                    updates["part"] = carried_part
                    if "grouped_part_scope" not in scope_tags:
                        scope_tags.append("grouped_part_scope")
                if updates:
                    lo_new = lo
                    if "chapter" in updates:
                        lo_new = _lo_with_path_update(lo_new, chapter=updates["chapter"])
                    if "part" in updates:
                        lo_new = _lo_with_path_update(lo_new, part=updates["part"])
                    lo_new = dc_replace(lo_new, provenance_tags=tuple(scope_tags))
                    witness = ScopeConfidence(
                        tag=(
                            "grouped_part_scope"
                            if "part" in updates
                            else "chapter_scope_carry_forward"
                        ),
                        source=(
                            ScopeResolutionSource.GROUPED_PART
                            if "part" in updates
                            else ScopeResolutionSource.CARRY_FORWARD
                        ),
                        confidence=ScopeResolutionConfidence.INFERRED,
                        resolved_chapter=updates.get("chapter", chapter),
                    )
                    result[i] = lo_with_scope_confidence(
                        lo_with_added_scope_tag(lo_new, scope_tags[-1]),
                        witness,
                    )
                pending_section_destination = None

        destination = lo.destination
        if section and destination is not None:
            dest_pd = {k: v for k, v in destination.path}
            dest_section = dest_pd.get("section")
            if dest_section:
                pending_section_destination = (
                    _norm_num_token(dest_section),
                    chapter,
                    part,
                )

    return result


def _assign_explicit_jolloin_target_scope(
    los: list[_LegalOperation],
) -> None:
    """Bind exact target scope proved by a typed ``jolloin`` renumber pair.

    The canonical grammar already owns both endpoints.  A witness is attached
    only when the endpoints share the same complete parent path and differ at
    exactly the final provision label; malformed or cross-parent pairs remain
    unproved.  No raw-text reach-back or live-state uniqueness is involved.
    """

    for index, lo in enumerate(tuple(los)):
        if lo.action is not StructuralAction.RENUMBER:
            continue
        provenance = provenance_from_witness_and_tags(
            lo.witness_rule_id,
            lo.provenance_tags,
        )
        if not _is_jolloin_renumber_operation(lo, provenance):
            continue
        if lo_scope_confidence(lo) is not None:
            continue
        destination = lo.destination
        if destination is None:
            continue
        target_path = lo.target.path
        destination_path = destination.path
        target_parent = target_path[:-1]
        destination_parent = destination_path[:-1]
        if (
            len(target_path) < 2
            or len(destination_path) < 2
            or len(destination_path) > len(target_path)
            or len(destination_parent) > len(target_parent)
            or target_parent[-len(destination_parent) :] != destination_parent
            or target_path[-1][0] != destination_path[-1][0]
            or target_path[-1][1] == destination_path[-1][1]
        ):
            continue
        chapter = dict(target_path).get("chapter")
        los[index] = lo_with_scope_confidence(
            lo,
            ScopeConfidence(
                tag="target_scope_from_jolloin_renumber_pair",
                source=ScopeResolutionSource.EXPLICIT_CHUNK,
                confidence=ScopeResolutionConfidence.EXPLICIT,
                resolved_chapter=chapter,
            ),
        )


def _assign_jolloin_renumber_scope_from_companion_targets(
    los: list[_LegalOperation],
) -> None:
    """Repair ``jolloin`` companion renumber scope from its resolved insert.

    A clause such as ``2 lukuun uusi 7 a ja 9 a § ja 47 §:ään uusi 1 momentti,
    jolloin nykyinen 1 momentti siirtyy 2 momentiksi`` can leave the synthetic
    ``fi.jolloin_renumber`` companion with the chapter of the previous list
    while later scope/payload elaboration resolves the actual insert to the
    correct live section.  Use that same-batch exact leaf witness for the
    companion; do not consult raw prose or global live uniqueness here.
    """

    source_counts: dict[tuple[object | None, str | None], int] = {}
    for lo in los:
        lo_prov = provenance_from_witness_and_tags(lo.witness_rule_id, lo.provenance_tags)
        if lo.action is StructuralAction.RENUMBER and _is_jolloin_renumber_operation(
            lo, lo_prov
        ):
            key = (lo.source, lo.group_id)
            source_counts[key] = source_counts.get(key, 0) + 1

    for i, lo in enumerate(tuple(los)):
        if lo.action is not StructuralAction.RENUMBER:
            continue
        lo_prov = provenance_from_witness_and_tags(lo.witness_rule_id, lo.provenance_tags)
        if not _is_jolloin_renumber_operation(lo, lo_prov):
            continue
        existing_scope = lo_scope_confidence(lo)
        if (
            existing_scope is not None
            and existing_scope.source is ScopeResolutionSource.IMMUTABLE_BASE_IDENTITY
        ):
            # The immutable base/descendant proof is the identity waist.  A
            # companion insert with no source or group identity is only a
            # lower-confidence carry-forward candidate; it must not overwrite
            # the proved historical chapter merely because another synthetic
            # same-label insert happens to occur later in the operation list.
            continue
        if source_counts.get((lo.source, lo.group_id), 0) != 1:
            continue
        if has_recognizer(lo_prov, RecognizerId.CHAPTER_SCOPE_FROM_UNIQUE_LIVE_SECTION):
            continue
        target_pd = _lo_path_dict(lo)
        section = target_pd.get("section")
        subsection = target_pd.get("subsection")
        if not section or not subsection:
            continue
        current_chapter = target_pd.get("chapter")
        current_part = target_pd.get("part")

        companion_scope = _jolloin_companion_scope(
            los[i + 1 :],
            section=section,
            subsection=subsection,
            current_chapter=current_chapter,
            current_part=current_part,
            source=lo.source,
            group_id=lo.group_id,
        )
        if companion_scope is None:
            continue
        chapter, part = companion_scope
        scoped = _lo_with_path_update(lo, chapter=chapter, part=part)
        los[i] = lo_with_added_scope_tag(
            lo_with_scope_confidence(
                scoped,
                ScopeConfidence(
                    tag="jolloin_renumber_scope_from_companion_target",
                    source=ScopeResolutionSource.CARRY_FORWARD,
                    confidence=ScopeResolutionConfidence.INFERRED,
                    resolved_chapter=chapter,
                ),
            ),
            "jolloin_renumber_scope_from_companion_target",
        )


def _is_jolloin_renumber_operation(
    lo: _LegalOperation,
    provenance: OpProvenance | None,
) -> bool:
    """Recognize the typed ``jolloin`` renumber owner at the scope seam.

    The grammar lowers the source-tail witness into ``ParseWitness`` while the
    legacy operation field remains ``renumber_clause``. Both are typed
    carriers; requiring either the durable recognizer stamp or the parse-witness
    rule keeps this resolver independent of raw prose and avoids treating the
    generic legacy field as legal authority.
    """

    if has_recognizer(provenance, RecognizerId.JOLLOIN_RENUMBER):
        return True
    parse_witness = lo.parse_witness
    return (
        parse_witness is not None
        and parse_witness.rule_id == RecognizerId.JOLLOIN_RENUMBER.value
    )


def _jolloin_companion_scope(
    later_ops: Sequence[_LegalOperation],
    *,
    section: str,
    subsection: str,
    current_chapter: str | None,
    current_part: str | None,
    source: object | None,
    group_id: str | None,
) -> tuple[str | None, str | None] | None:
    """Return the same-source same-leaf insert container scope for a jolloin pair."""

    matches: list[tuple[str | None, str | None]] = []
    for candidate in later_ops:
        if source is not None and candidate.source is not None and candidate.source != source:
            break
        if group_id and candidate.group_id and candidate.group_id != group_id:
            continue
        pd = _lo_path_dict(candidate)
        if pd.get("section") != section or pd.get("subsection") != subsection:
            continue
        if candidate.action is not StructuralAction.INSERT:
            return None
        candidate_chapter = pd.get("chapter")
        candidate_part = pd.get("part")
        if candidate_chapter == current_chapter and candidate_part == current_part:
            return None
        if candidate_chapter is None and candidate_part is None:
            continue
        scope = (candidate_chapter, candidate_part)
        if scope not in matches:
            matches.append(scope)
    if len(matches) != 1:
        return None
    return matches[0]


def restrict_sec1_fallback_to_parent(sec1_text: str, parent_id: str) -> str:
    if not sec1_text or not parent_id:
        return sec1_text
    ref_re = _fi_statute_citation_re(parent_id)
    if ref_re is None:
        return sec1_text

    parts = [
        p.strip()
        for p in re.split(r"(?m)(?=^\s*\d+\)\s*)", sec1_text)
        if p.strip()
    ]
    if len(parts) <= 1:
        generic_refs = re.findall(r"\(\s*\d+\s*/\s*\d{2,4}\s*\)", sec1_text)
        sentence_parts = [p.strip() for p in _FI_SENTENCE_BOUNDARY_RE.split(sec1_text) if p.strip()]
        if len(sentence_parts) > 1:
            parts = sentence_parts
        elif len(generic_refs) > 1 and re.search(r"\bsekä\b", sec1_text, re.I):
            parts = [p.strip() for p in re.split(r"\bsekä\b", sec1_text) if p.strip()]
        else:
            parts = [p.strip() for p in re.split(r"(?<=;)", sec1_text) if p.strip()]

    matched = [part for part in parts if ref_re.search(part)]
    if not matched:
        return sec1_text

    # When a matched intro part ends with ":" it introduces a numbered list
    # (e.g. "kumotaan ... (912/1992): 1) ... 2) ...").  The numbered list
    # items won't themselves carry the statute reference but still belong to
    # the same kumotaan clause.  Collect all following numbered list items
    # (those matching "^\d+\)\s*") that follow a ":" intro.
    expanded: list[str] = list(matched)
    for i, part in enumerate(parts):
        if part not in expanded:
            continue
        if not part.rstrip().endswith(":"):
            continue
        # This is an intro ending in ":": pull in all immediately following
        # numbered-list items that are not already in expanded.
        for following in parts[i + 1:]:
            if following in expanded:
                break
            if not _FI_NUMBERED_ITEM_RE.match(following):
                break
            expanded.append(following)
    matched = expanded

    trimmed: list[str] = []
    for part in matched:
        cut = _FI_CUT_RE.search(part)
        piece = part[:cut.start()].strip() if cut else part.strip()
        trimmed.append(piece)

    lead_in_source = " ".join(trimmed) if any(_FI_SCOPE_VERB_RE.search(part) for part in trimmed) else sec1_text
    lead_in_match = re.match(r"(?is)^(.*?\b(?:kumotaan|muutetaan|lisätään|siirretään)\b[: ]*)", lead_in_source)
    lead_in = lead_in_match.group(1).strip() if lead_in_match else ""
    if lead_in:
        leadless = [
            re.sub(
                r"(?is)^.*?\b(?:kumotaan|muutetaan|lisätään|siirretään)\b[: ]*",
                "",
                part,
            ).strip()
            for part in trimmed
        ]
        body = " sekä ".join(part for part in leadless if part)
    else:
        body = " sekä ".join(part for part in trimmed if part)
    return f"{lead_in} {body}".strip() if lead_in else body


__all__ = [
    "duplicate_section_labels_across_chapters",
    "chapter_chunks_from_johtolause",
    "strip_unjustified_chapter_scope_from_unique_sections",
    "assign_chapter_scope_from_johtolause",
    "assign_scope_from_renumber_destinations",
    "fi_statute_citation_spans",
    "restrict_sec1_fallback_to_parent",
    "SourceDescendantScopeDisposition",
    "SourceDescendantScopeParse",
    "SourceDescendantScopeResult",
    "source_descendant_scope_parse_from_result",
    "source_descendant_scope_result_is_well_formed",
    "source_names_descendant_scope_below_section",
    "source_targets_plain_subsection_moment",
]
