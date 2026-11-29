"""UK affecting-source context extraction and source-lane recovery helpers."""
import copy
import re
from lawvm.core.regex_safety import compile_classifier_regex
from lxml import etree as ET
from dataclasses import dataclass, field
from collections.abc import Mapping
from typing import Any, NamedTuple
from collections.abc import Callable, Sequence

from lawvm.core.diagnostic_records import diagnostic_detail
from lawvm.core.source_lane import SourceLaneAttempt, SourceLaneSelectionEvidence
from lawvm.core.target_resolution import TargetResolutionCoverage
from lawvm.core.xml_parse import parse_corpus_xml
from lawvm.roman import (
    arabic_to_roman as _shared_arabic_to_roman,
    roman_to_arabic as _shared_roman_to_arabic,
)
from lawvm.uk_legislation.effects import (
    UKEffectRecord,
    _LEG_BASE,
    get_affecting_act_enacted_xml_from_archive,
)
from lawvm.uk_legislation.provision_extractor import (
    _EXTRACTION_CONTEXT_CACHE,
    _FIRST_COMPONENT_MATCHES_CACHE,
    _FIRST_COMPONENT_NUMBER_INDEX_CACHE,
    _INSTRUCTION_TEXT_CACHE,
    _build_extraction_context,
    _get_id_sequence,
    _get_ref_sequence,
    _instruction_text_before_amendment_container,
    _match_node,
    _parse_ref,
    _sequence_tokens,
    extract_provision_element_from_bytes,
)
from lawvm.uk_legislation.retained_article_substitution import (
    RetainedArticleSubstitution,
    read_retained_article_substitution,
    retained_article_paragraph,
)
from lawvm.uk_legislation.nlp_parser import parse_fragment_substitution
from lawvm.uk_legislation.lowering_actions import (
    _is_uk_word_level_effect_type,
    _uk_effect_type_action,
)
from lawvm.uk_legislation.source_state import (
    _uk_affecting_source_recovered_target_resolution,
    uk_affecting_act_article_schedule_payload_source_extracted,
    uk_affecting_act_block_amendment_payload_descendant_ref_rejection,
    uk_affecting_act_block_amendment_target_source_selected,
    uk_affecting_act_compound_payload_only_block_amendment_selected,
    uk_affecting_act_compound_reference_split_fallback,
    uk_affecting_act_current_editorial_gap_enacted_source_selected,
    uk_affecting_act_current_embedded_table_gap_enacted_source_selected,
    uk_affecting_act_current_nonoperative_enacted_source_selected,
    uk_affecting_act_current_placement_enacted_source_selected,
    uk_affecting_act_current_shell_enacted_source_selected,
    uk_affecting_act_duplicate_structural_label_sibling_selected,
    uk_affecting_act_shared_block_amendment_payload_for_placement_selected,
    uk_affecting_act_enacted_schedule_table_row_source_extracted,
    uk_affecting_act_implicit_first_subparagraph_context_ignored,
    uk_affecting_act_missing_current_enacted_source_selected,
    uk_affecting_act_nonaddressable_schedule_part_context_ignored,
    uk_affecting_act_outdented_child_source_selected,
    uk_affecting_act_parenthesized_range_source_extracted,
    uk_affecting_act_parenthesized_source_suffix_operational_sibling_selected,
    uk_affecting_act_parenthesized_source_suffix_ambiguous_rejected,
    uk_affecting_act_parenthesized_source_suffix_selected,
    uk_affecting_act_same_level_parenthetical_source_component_selected,
    uk_affecting_act_schedule_part_standalone_split_rejection,
    uk_affecting_act_class_unmapped_rejection,
    uk_affecting_act_single_amendment_child_source_selected,
    uk_affecting_act_xml_missing_rejection,
    uk_affecting_act_xml_parse_rejection,
    uk_affecting_act_xml_too_small_rejection,
    uk_root_is_metadata_only_stub,
    uk_source_state_wire_tuple,
)
from lawvm.uk_legislation.uk_grafter import _LEG_NS, _clean_num
from lawvm.uk_legislation.xml_helpers import (
    _direct_structural_num,
    _RootScopedCache,
    _tag,
    _text_content,
    evict_xml_helper_caches,
)

_COMPOUND_REFERENCE_KEYWORD_RE = compile_classifier_regex(r"\b(?:Sch(?:edule)?|Part|Pt)\b", re.I, classifier_id="uk_legislation.source_context.compound_reference_keyword_re", enable_prefilter=True)
_COMPOUND_REFERENCE_LEADING_BODY_RE = compile_classifier_regex(
    r"\b(?:s|section|art|article|rule|reg|regulation)\.?\s*[0-9A-Za-z]+",
    re.I,
    classifier_id="uk_legislation.source_context.compound_reference_leading_body_re",
    enable_prefilter=True,
)
_SAME_SCHEDULE_COMPOUND_PARAGRAPH_RE = re.compile(
    r"^\s*(?P<schedule>.{0,120}?\bSch(?:edule)?\.?\s+\S+\s+)"
    r"(?P<first>para(?:graph)?\.?\s+.{1,120}?)"
    r"\s*(?P<second>para(?:graph)?\.?\s+.{1,120})\s*$",
    flags=re.I,
)
_PARENT_TABLE_COLUMN_OMISSION_RE = re.compile(
    r"\bomit\s+from\s+(?:the\s+)?"
    r"(?:first|second|third|fourth|fifth|sixth|seventh|eighth|ninth|tenth|\d+(?:st|nd|rd|th)?)"
    r"\s+column\s+of\s+(?:the\s+)?table\s+(?:the\s+)?entries\s+relating\s+to\b",
    re.I,
)
_SAME_LEVEL_SECTION_PARENTHESES_RE = compile_classifier_regex(
    r"^\s*(?:s|section)\.?\s*(?P<section>[0-9]+[A-Za-z]?)"
    r"\s*\(\s*(?P<first>[0-9]+[A-Za-z]?)\s*\)"
    r"\s*\(\s*(?P<second>[0-9]+[A-Za-z]?)\s*\)\s*$",
    flags=re.I,
          classifier_id="uk_legislation.source_context.same_level_section_parentheses_re",
          enable_prefilter=True,
)
_COMPACT_SAME_KIND_COMPOUND_REF_RE = re.compile(
    r"^\s*(?P<kind>s|section|art|article|rule|reg|regulation)\.?\s*"
    r"(?P<first>[0-9]+[A-Za-z]?)(?P<first_tail>(?:\s*\([^)]{1,40}\)){1,6})"
    r"\s+"
    r"(?P<second>[0-9]+[A-Za-z]?)(?P<second_tail>(?:\s*\([^)]{1,40}\)){1,6})"
    r"\s*$",
    flags=re.I,
)
_PARENTHESIZED_RANGE_SOURCE_REF_RE = compile_classifier_regex(
    r"^(?P<parent>.+?)\((?P<start>[0-9A-Za-zivxlcdm]+)\)\s*-\s*"
    r"\((?P<end>[0-9A-Za-zivxlcdm]+)\)$",
    flags=re.I,
          classifier_id="uk_legislation.source_context.parenthesized_range_source_ref_re",
          enable_prefilter=True,
)
_NON_SUBSTANTIVE_SHELL_LABEL_RE = re.compile(
    r"^[0-9A-Za-z]+(?:\([0-9A-Za-z]+\))?\s+"
)
_ASCII_LETTER_RE = compile_classifier_regex(r"[A-Za-z]", classifier_id="uk_legislation.source_context.ascii_letter_re", enable_prefilter=True)
_SHARED_BLOCK_AMENDMENT_PLACEMENT_RE = re.compile(
    r"^\s*(?:[A-Za-z]\s+)?in\s+section\s+(?P<section>[0-9A-Za-z]+)\b"
    r".{0,240}?\bafter\s+subsection\s*\((?P<anchor>[0-9A-Za-z]+)\)"
    r"\s*,?\s*as\s+subsection\s*\((?P<inserted>[0-9A-Za-z]+)\)"
    r"\s*[.;]?\s*$",
    flags=re.I,
)

@dataclass(frozen=True)
class UKAffectingSourceContext:
    xml_bytes: bytes | None
    root: ET._Element | None
    parent_map: Mapping[ET._Element, ET._Element] | None
    exact_id_map: dict[str, ET._Element]
    sequence_map: dict[tuple[str, ...], ET._Element]
    source_status: str
    source_size: int
    locator: str
    authority_layer: str
    # True when the fetched affecting XML is a PDF-only metadata stub
    # (``source_status == "available"`` by size, but ``NumberOfProvisions="0"``
    # with no ``<Body>``/``<Schedule>``): there is no affecting-source text to
    # extract, so a structural effect against it types as a PDF-only gap rather
    # than a generic missing-payload target-geometry miss.
    source_metadata_only: bool = False
    provision_extractor: Callable[..., ET._Element | None] = extract_provision_element_from_bytes
    provision_element_cache: dict[str, ET._Element | None] = field(
        default_factory=dict,
        compare=False,
        repr=False,
    )


class UKAffectingSourceContextBuild(NamedTuple):
    source_context: UKAffectingSourceContext
    parse_error: ET.ParseError | None


class UKSelectedAffectingSource(NamedTuple):
    source_context: UKAffectingSourceContext
    extracted_element: ET._Element | None
    observations: tuple[dict[str, Any], ...]


class UKSourceExtractionResult(NamedTuple):
    extracted_element: ET._Element | None
    observations: tuple[dict[str, Any], ...]


@dataclass(frozen=True, slots=True)
class UKSharedBlockAmendmentPlacement:
    """Typed source-language parse for a shared-payload placement sibling."""

    section_label: str
    anchor_subsection_label: str
    inserted_subsection_label: str


class UKSharedPayloadSelection(NamedTuple):
    payload_element: ET._Element | None
    observations: tuple[dict[str, Any], ...]


_NO_SHARED_PAYLOAD_SELECTION = UKSharedPayloadSelection(None, ())


_NO_SOURCE_EXTRACTION = UKSourceExtractionResult(extracted_element=None, observations=())


def _nest_source_lane_selection_observation(
    evidence: SourceLaneSelectionEvidence,
) -> dict[str, Any]:
    """Flatten source-lane evidence only when nesting into observation tuples."""

    return evidence.to_diagnostic_detail()


def _nest_extraction_target_resolution_diagnostic(
    *,
    rule_id: str,
    family: str,
    reason: str,
    blocking: bool,
    target_resolution: TargetResolutionCoverage,
    detail: dict[str, Any],
) -> dict[str, Any]:
    """Nest typed target-resolution coverage into an extraction diagnostic dict."""

    return diagnostic_detail(
        rule_id=rule_id,
        family=family,
        phase="extraction",
        reason=reason,
        blocking=blocking,
        detail={
            **detail,
            "target_resolution": target_resolution.to_diagnostic_detail(),
        },
    )


def _uk_source_context_single_unnumbered_schedule_target_resolution_coverage(
    *,
    affecting_provisions: str,
    normalized_affecting_provisions: str,
    requested_schedule_label: str,
    schedule_element_id: str,
    source_instruction_id: str,
    extracted_element_id: str,
    authority_layer: str,
) -> TargetResolutionCoverage:
    """Build single-unnumbered-schedule recovery coverage as typed carrier.

    Projection to diagnostic detail is the caller's job at the nest.
    """

    return _uk_affecting_source_recovered_target_resolution(
        rule_id="uk_affecting_act_single_unnumbered_schedule_context_ignored",
        reason=(
            "UK effects metadata named Schedule 1 while the affecting-source XML "
            "exposes a single unnumbered Schedule context."
        ),
        source_target=affecting_provisions,
        selected_target=normalized_affecting_provisions,
        detail={
            "requested_schedule_label": requested_schedule_label,
            "schedule_element_id": schedule_element_id,
            "source_instruction_id": source_instruction_id,
            "extracted_element_id": extracted_element_id,
            "authority_layer": authority_layer,
            "jurisdiction_status": "single_unnumbered_schedule_context_ignored",
        },
    )


def _single_unnumbered_schedule_context_ignored_observation(
    *,
    effect: UKEffectRecord,
    context: UKAffectingSourceContext,
    requested_schedule_label: str,
    normalized_ref: str,
    schedule_element_id: str,
    source_instruction_id: str,
    extracted_element_id: str,
    target_resolution: TargetResolutionCoverage,
) -> dict[str, Any]:
    return _nest_extraction_target_resolution_diagnostic(
        rule_id="uk_affecting_act_single_unnumbered_schedule_context_ignored",
        family="target_resolution_recovery",
        reason=(
            "UK effects metadata named Schedule 1, but the affecting XML exposes a "
            "single unnumbered Schedule; LawVM accepted the paragraph reference only "
            "after proving there is exactly one unnumbered first-Schedule context."
        ),
        blocking=False,
        target_resolution=target_resolution,
        detail={
            "effect_id": str(effect.effect_id or ""),
            "affecting_act_id": str(effect.affecting_act_id or ""),
            "affecting_provisions": str(effect.affecting_provisions or ""),
            "locator": context.locator,
            "authority_layer": context.authority_layer,
            "requested_schedule_label": requested_schedule_label,
            "normalized_affecting_provisions": normalized_ref,
            "schedule_element_id": schedule_element_id,
            "source_instruction_id": source_instruction_id,
            "extracted_element_id": extracted_element_id,
        },
    )


def _compound_payload_only_block_amendment_source_lane_evidence(
    *,
    effect: UKEffectRecord,
    context: UKAffectingSourceContext,
    el: ET._Element,
    payload: ET._Element,
) -> SourceLaneSelectionEvidence:
    return uk_affecting_act_compound_payload_only_block_amendment_selected(
        effect_id=str(effect.effect_id or ""),
        affecting_act_id=str(effect.affecting_act_id or ""),
        affecting_provisions=str(effect.affecting_provisions or ""),
        locator=context.locator,
        authority_layer=context.authority_layer,
        source_row_tag=_tag(el),
        source_row_id=str(el.get("id") or el.get("Id") or ""),
        source_row_label=_clean_num(_direct_structural_num(el)),
        payload_container_tag=_tag(payload),
        payload_text_preview=_source_preview(_text_content(payload)),
    )


def _single_amendment_child_source_lane_evidence(
    *,
    effect: UKEffectRecord,
    context: UKAffectingSourceContext,
    el: ET._Element,
    selected: ET._Element,
) -> SourceLaneSelectionEvidence:
    return uk_affecting_act_single_amendment_child_source_selected(
        effect_id=str(effect.effect_id or ""),
        affecting_act_id=str(effect.affecting_act_id or ""),
        affecting_provisions=str(effect.affecting_provisions or ""),
        locator=context.locator,
        authority_layer=context.authority_layer,
        source_container_id=str(el.get("id") or el.get("Id") or ""),
        selected_child_id=str(selected.get("id") or selected.get("Id") or ""),
        selected_child_label=_clean_num(_direct_structural_num(selected)),
        selected_child_text_preview=_source_preview(_text_content(selected)),
    )


def _block_amendment_target_source_lane_evidence(
    *,
    effect: UKEffectRecord,
    context: UKAffectingSourceContext,
    source_instruction_ancestor: ET._Element,
    amendment_container: ET._Element,
    payload_target: ET._Element,
    rejection: Mapping[str, Any],
) -> SourceLaneSelectionEvidence:
    source_instruction_id = str(
        source_instruction_ancestor.get("id") or source_instruction_ancestor.get("Id") or ""
    )
    return uk_affecting_act_block_amendment_target_source_selected(
        effect_id=str(effect.effect_id or ""),
        affecting_act_id=str(effect.affecting_act_id or ""),
        affected_provisions=str(effect.affected_provisions or ""),
        affecting_provisions=str(effect.affecting_provisions or ""),
        locator=context.locator,
        authority_layer=context.authority_layer,
        source_instruction_ancestor_tag=_tag(source_instruction_ancestor),
        source_instruction_ancestor_id=source_instruction_id,
        source_instruction_ancestor_label=_clean_num(
            _direct_structural_num(source_instruction_ancestor)
        ),
        source_instruction_ancestor_text_preview=_source_preview(
            _text_content(source_instruction_ancestor)
        ),
        payload_container_tag=_tag(amendment_container),
        payload_target_tag=_tag(payload_target),
        payload_target_id=str(payload_target.get("id") or payload_target.get("Id") or ""),
        payload_target_label=_clean_num(_direct_structural_num(payload_target)),
        rejected_extracted_tag=str(rejection.get("extracted_tag") or ""),
        rejected_extracted_label=str(rejection.get("extracted_label") or ""),
        rejected_extracted_text_preview=str(rejection.get("extracted_text_preview") or ""),
    )


def _article_schedule_payload_source_lane_evidence(
    *,
    effect: UKEffectRecord,
    context: UKAffectingSourceContext,
    article_ref: str,
    article_el: ET._Element,
    schedule_el: ET._Element,
    article_text: str,
) -> SourceLaneSelectionEvidence:
    return uk_affecting_act_article_schedule_payload_source_extracted(
        effect_id=str(effect.effect_id or ""),
        affecting_act_id=str(effect.affecting_act_id or ""),
        affecting_provisions=str(effect.affecting_provisions or ""),
        locator=context.locator,
        authority_layer=context.authority_layer,
        article_ref=article_ref,
        article_element_id=str(article_el.get("id") or article_el.get("Id") or ""),
        schedule_element_id=str(schedule_el.get("id") or schedule_el.get("Id") or ""),
        article_text_preview=_source_preview(article_text),
    )


def _enacted_schedule_table_row_source_lane_evidence(
    *,
    effect: UKEffectRecord,
    context: UKAffectingSourceContext,
    target_schedule_label: str,
    match: "UKEnactedScheduleTableRowMatch",
    target_paragraph_label: str,
) -> SourceLaneSelectionEvidence:
    return uk_affecting_act_enacted_schedule_table_row_source_extracted(
        effect_id=str(effect.effect_id or ""),
        affecting_act_id=str(effect.affecting_act_id or ""),
        affected_provisions=str(effect.affected_provisions or ""),
        affecting_provisions=str(effect.affecting_provisions or ""),
        locator=context.locator,
        authority_layer=context.authority_layer,
        schedule_label=target_schedule_label,
        part_label=match.part_label,
        target_label=target_paragraph_label,
        source_row_text=_text_content(match.row),
    )


@dataclass(frozen=True, slots=True)
class UKEnactedScheduleTableRowMatch:
    row: ET._Element
    cells: tuple[ET._Element, ...]
    part_label: str
    source_label_text: str


def _first_amendment_container(el: ET._Element | None) -> ET._Element | None:
    if el is None:
        return None
    if _tag(el) in ("BlockAmendment", "InlineAmendment"):
        return el
    for child in el.iter():
        if child is not el and _tag(child) in ("BlockAmendment", "InlineAmendment"):
            return child
    return None


# ---------------------------------------------------------------------------
# §source_root_lifecycle: _RootScopedCache-backed parent-map and ancestor-chain
# caches with explicit eviction.
#
# Originally these were WeakKeyDictionary-backed, but lxml _Element objects do
# not support weak references, so plain dicts were used. They have been
# converted to _RootScopedCache so eviction of a source root is
# O(keys-for-this-root) rather than O(cache_size) (AGENTS.md §2.7 perf HIGH).
# Memory safety is maintained by explicit eviction via
# evict_source_root_caches(), which the compile loop calls at each root's
# last-occurrence point.
#
# With 229 unique affecting-act roots for ukpga/1970/9 (~6 MB raw XML), all
# roots would accumulate if not evicted.  Explicit eviction keeps at most a
# handful of live roots at any point during compilation.
#
# IMPORTANT: These caches retain source-tree elements.  The direct-parent view
# keeps its root explicitly; the parent-map and ancestor tuples can also retain
# root/descendant elements.  Explicit eviction via
# evict_source_root_caches(root) must be called at the last-occurrence point to
# release those references immediately.  Without it, GC may not reclaim the
# memory promptly.
#
# _source_parent_map_cache:
#   dict[source_root → dict[child, parent]]
#   Values contain root as a parent element (retains the tree).
#
# _source_ancestor_chain_cache:
#   dict[source_root → dict[id(el), tuple[ET._Element, ...]]]
#   Inner tuples may contain root as terminal ancestor (retains the tree).
#   id(el) inner key is safe: el is alive while source_root is alive.
# ---------------------------------------------------------------------------

_source_parent_map_cache: _RootScopedCache = _RootScopedCache()

_source_ancestor_chain_cache: _RootScopedCache = _RootScopedCache()

_unique_unnumbered_root_schedule_cache: _RootScopedCache = _RootScopedCache()
_source_parent_table_column_omission_cache: _RootScopedCache = _RootScopedCache()
_source_broad_repeal_extent_part_cache: _RootScopedCache = _RootScopedCache()


def evict_source_root_caches(root: ET._Element | None) -> None:
    """Explicitly release module-level cache entries for root.

    Call this after the last effect for a source root has been processed.
    Cache eviction is O(keys-for-this-root) via the _RootScopedCache reverse
    index (one entry per id(root) → set of cache keys); previously each call
    scanned the entire cache × .getroottree().getroot() per entry.

    Plain-dict caches (lxml _Element objects do not support weak references)
    retain source elements until explicit eviction.  Parent/ancestor caches
    and the direct-parent extraction view all keep the source tree reachable:
      - _source_parent_map_cache: values contain root as a parent element
      - _source_ancestor_chain_cache: inner tuples contain root as terminal ancestor
      - _EXTRACTION_CONTEXT_CACHE: UKExtractionContext.parent_map holds its root
      - _FIRST_COMPONENT_NUMBER_INDEX_CACHE: values contain root descendants
      - _FIRST_COMPONENT_MATCHES_CACHE: values contain root descendants
      - _INSTRUCTION_TEXT_CACHE: keys are root descendant elements
      - _unique_unnumbered_root_schedule_cache: values may be root descendants
      - source-lane predicate caches: keys are root descendant elements
      - source_fragment_context caches: keys are root descendant elements
      - table_sources caches: fee-table index, exact source-id index, rowspan
        rows, and repeal-extent table hold root
      - table_selectors caches: keys are root descendant elements
      - xml_helpers caches: keys are root descendant elements
    Explicit removal breaks these cycles immediately, making root eligible for
    reference-count GC.
    """
    if root is None:
        return
    _source_parent_map_cache.evict_root(root)
    _source_ancestor_chain_cache.evict_root(root)
    _EXTRACTION_CONTEXT_CACHE.evict_root(root)
    _FIRST_COMPONENT_NUMBER_INDEX_CACHE.evict_root(root)
    _FIRST_COMPONENT_MATCHES_CACHE.evict_root(root)
    _unique_unnumbered_root_schedule_cache.evict_root(root)
    # _INSTRUCTION_TEXT_CACHE is keyed on arbitrary descendant elements, each
    # of which pins the whole parsed tree; without this eviction it grows
    # unbounded across compiles (~5 GB over the uk test shard).
    _source_parent_table_column_omission_cache.evict_root(root)
    _source_broad_repeal_extent_part_cache.evict_root(root)
    _INSTRUCTION_TEXT_CACHE.evict_root(root)
    from lawvm.uk_legislation.source_fragment_context import (
        evict_source_fragment_context_caches,
    )
    evict_source_fragment_context_caches(root)
    # Lazy import to avoid circular dependency: table_sources → uk_grafter → ...
    # does not import source_context, so this is safe.
    from lawvm.uk_legislation.table_sources import (
        _REPEAL_EXTENT_TABLE_CACHE,
        _SOURCE_ID_ELEMENTS_CACHE,
        _UK_FEE_TARGET_REFINEMENT_CACHE,
        _UK_TABLE_ROWSPAN_ROWS_CACHE,
        _UK_FEE_TABLE_INDEX_CACHE,
    )
    _REPEAL_EXTENT_TABLE_CACHE.evict_root(root)
    _SOURCE_ID_ELEMENTS_CACHE.evict_root(root)
    _UK_FEE_TARGET_REFINEMENT_CACHE.evict_root(root)
    _UK_FEE_TABLE_INDEX_CACHE.evict_root(root)
    _UK_TABLE_ROWSPAN_ROWS_CACHE.evict_root(root)
    from lawvm.uk_legislation.table_selectors import (
        evict_table_selector_caches,
    )
    evict_table_selector_caches(root)
    evict_xml_helper_caches(root)


def clear_all_source_root_caches() -> None:
    """Clear every source-root cache at a completed task boundary.

    The compile loop uses :func:`evict_source_root_caches` as the hot-path
    operation because it can release one root without scanning unrelated
    roots.  A worker/task boundary has a stronger ownership guarantee: no
    source XML root from the completed task may remain live.  Clearing the
    same registered caches here is therefore safe and catches an exceptional
    path that did not reach its last-effect eviction.
    """
    _source_parent_map_cache.clear()
    _source_ancestor_chain_cache.clear()
    _EXTRACTION_CONTEXT_CACHE.clear()
    _FIRST_COMPONENT_NUMBER_INDEX_CACHE.clear()
    _FIRST_COMPONENT_MATCHES_CACHE.clear()
    _unique_unnumbered_root_schedule_cache.clear()
    _source_parent_table_column_omission_cache.clear()
    _source_broad_repeal_extent_part_cache.clear()
    _INSTRUCTION_TEXT_CACHE.clear()

    from lawvm.uk_legislation.source_fragment_context import (
        _SOURCE_LEAD_TEXT_CACHE,
        _SOURCE_TAIL_TEXT_CACHE,
        _SOURCE_PARENT_EACH_PROVISION_CACHE,
        _SOURCE_LOCAL_INSTRUCTION_TEXT_CACHE,
    )
    _SOURCE_LEAD_TEXT_CACHE.clear()
    _SOURCE_TAIL_TEXT_CACHE.clear()
    _SOURCE_PARENT_EACH_PROVISION_CACHE.clear()
    _SOURCE_LOCAL_INSTRUCTION_TEXT_CACHE.clear()

    from lawvm.uk_legislation.table_sources import (
        _REPEAL_EXTENT_TABLE_CACHE,
        _UK_FEE_TARGET_REFINEMENT_CACHE,
        _UK_TABLE_ROWSPAN_ROWS_CACHE,
        _UK_FEE_TABLE_INDEX_CACHE,
    )
    _REPEAL_EXTENT_TABLE_CACHE.clear()
    _UK_FEE_TARGET_REFINEMENT_CACHE.clear()
    _UK_TABLE_ROWSPAN_ROWS_CACHE.clear()
    _UK_FEE_TABLE_INDEX_CACHE.clear()

    from lawvm.uk_legislation.table_selectors import (
        _NORMALIZED_ELEMENT_TEXT_CACHE,
        _SOURCE_TABLE_CONTEXT_BOUNDARY_DETAIL_CACHE,
    )
    from lawvm.uk_legislation.xml_helpers import (
        _DIRECT_STRUCTURAL_NUM_CACHE,
        _TEXT_CONTENT_CACHE,
    )
    _NORMALIZED_ELEMENT_TEXT_CACHE.clear()
    _SOURCE_TABLE_CONTEXT_BOUNDARY_DETAIL_CACHE.clear()
    _TEXT_CONTENT_CACHE.clear()
    _DIRECT_STRUCTURAL_NUM_CACHE.clear()


def _source_parent_map(
    source_root: ET._Element,
) -> Mapping[ET._Element, ET._Element]:
    """Return a cached parent map for source XML ancestor queries."""
    cached = _source_parent_map_cache.get(source_root)
    if cached is not None:
        return cached
    # The affecting-source context builds the same direct parent relation for
    # this immutable root before extraction. Reuse that typed map instead of
    # walking every edge a second time; publish it in this cache as well so the
    # existing identity and explicit-eviction contract remains unchanged.
    extraction_context = _EXTRACTION_CONTEXT_CACHE.get(source_root)
    if extraction_context is not None:
        result = extraction_context.parent_map
        _source_parent_map_cache[source_root] = result
        return result
    result: dict[ET._Element, ET._Element] = {
        child: parent for parent in source_root.iter() for child in parent
    }
    _source_parent_map_cache[source_root] = result
    return result


def _source_ancestor_chain(
    source_root: ET._Element | None,
    el: ET._Element | None,
) -> tuple[ET._Element, ...]:
    """Return closest-first source ancestors for an extracted source element."""
    if source_root is None or el is None:
        return ()
    if el is source_root:
        return ()
    inner = _source_ancestor_chain_cache.get(source_root)
    if inner is None:
        inner = {}
        _source_ancestor_chain_cache[source_root] = inner
    el_key = id(el)
    if el_key in inner:
        return inner[el_key]
    parent_map = _source_parent_map(source_root)
    if el in parent_map:
        ancestors: list[ET._Element] = []
        parent = parent_map.get(el)
        while parent is not None:
            ancestors.append(parent)
            if parent is source_root:
                break
            parent = parent_map.get(parent)
        result = tuple(ancestors)
        inner[el_key] = result
        return result

    target_id = el.get("id")
    path: list[ET._Element] = []

    def _walk(node: ET._Element, ancestors: tuple[ET._Element, ...]) -> bool:
        if node is el or (target_id and node.get("id") == target_id):
            path.extend(reversed(ancestors))
            return True
        for child in node:
            if _walk(child, (*ancestors, node)):
                return True
        return False

    if _walk(source_root, ()):
        result = tuple(path)
        inner[el_key] = result
        return result
    inner[el_key] = ()
    return ()


def _unique_source_ancestor_chain_by_tag_text(
    source_root: ET._Element | None,
    el: ET._Element | None,
) -> tuple[ET._Element, ...]:
    """Reattach a detached extracted fragment to a unique same-text source node."""
    if source_root is None or el is None:
        return ()
    target_tag = _tag(el)
    target_text = " ".join(_text_content(el).split())
    if not target_tag or not target_text:
        return ()
    matches: list[tuple[ET._Element, ...]] = []

    def _walk(node: ET._Element, ancestors: tuple[ET._Element, ...]) -> None:
        if _tag(node) == target_tag and " ".join(_text_content(node).split()) == target_text:
            matches.append(tuple(reversed(ancestors)))
        for child in node:
            _walk(child, (*ancestors, node))

    _walk(source_root, ())
    if len(matches) != 1:
        return ()
    return matches[0]


def _source_text_before_extracted_child(
    parent: ET._Element,
    extracted_el: ET._Element | None,
) -> str:
    """Return source text in an immediate parent before the extracted child row."""
    extracted_id = extracted_el.get("id") if extracted_el is not None else None
    parts: list[str] = []
    if parent.text:
        parts.append(parent.text)
    for child in parent:
        if child is extracted_el or (extracted_id and child.get("id") == extracted_id):
            break
        parts.append(_text_content(child))
        if child.tail:
            parts.append(child.tail)
    return " ".join(" ".join(parts).split())


def _source_previous_table_entry_label_context(
    *,
    extracted_el: ET._Element | None,
    source_root: ET._Element | None,
    rule_id: str,
) -> dict[str, str]:
    """Return an explicit table entry label from a previous sibling source row."""
    ancestors = _source_ancestor_chain(source_root, extracted_el)
    if not ancestors:
        return {}
    parent = ancestors[0]
    children = list(parent)
    extracted_id = extracted_el.get("id") if extracted_el is not None else None
    extracted_index = -1
    for index, child in enumerate(children):
        if child is extracted_el or (extracted_id and child.get("id") == extracted_id):
            extracted_index = index
            break
    if extracted_index <= 0:
        return {}
    for sibling in reversed(children[:extracted_index]):
        sibling_text = " ".join(_text_content(sibling).split())
        match = re.search(r"\bin\s+entry\s+(?P<label>[0-9A-Z]+)\b", sibling_text, flags=re.I)
        if match is None:
            continue
        entry_label = _clean_num(match.group("label"))
        if not entry_label:
            continue
        return {
            "entry_label": entry_label,
            "source_context_rule_id": rule_id,
            "source_context": "previous_source_sibling_entry_label",
            "source_sibling_label": _clean_num(_direct_structural_num(sibling)),
            "source_sibling_id": str(sibling.get("id") or sibling.get("Id") or ""),
        }
    return {}


def _source_previous_table_entry_relating_context(
    *,
    extracted_el: ET._Element | None,
    source_root: ET._Element | None,
    rule_id: str,
) -> dict[str, Any]:
    """Return a source-owned table-entry relation from a previous sibling row."""
    ancestors = _source_ancestor_chain(source_root, extracted_el)
    if not ancestors:
        return {}
    parent = ancestors[0]
    children = list(parent)
    extracted_id = extracted_el.get("id") if extracted_el is not None else None
    extracted_index = -1
    for index, child in enumerate(children):
        if child is extracted_el or (extracted_id and child.get("id") == extracted_id):
            extracted_index = index
            break
    if extracted_index <= 0:
        return {}
    for sibling in reversed(children[:extracted_index]):
        sibling_text = " ".join(_text_content(sibling).split())
        match = re.search(
            r"\bin\s+the\s+entry\s+(?:relating\s+to|for)\s+(?:the\s+)?(?P<relating>.*?)(?:,\s+(?:for|after|omit|insert|substitute)\b|$)",
            sibling_text,
            flags=re.I,
        )
        if match is None:
            continue
        relating_text = " ".join(match.group("relating").split()).strip(" ,;.")
        if not relating_text:
            continue
        row_anchor_texts: list[str] = []
        for fragment in parse_fragment_substitution(sibling_text):
            original = " ".join(str(fragment.get("original") or "").split()).strip(" ,;.")
            replacement = " ".join(str(fragment.get("replacement") or "").split()).strip(" ,;.")
            for candidate in (original, replacement):
                if candidate and candidate not in row_anchor_texts:
                    row_anchor_texts.append(candidate)
        return {
            "relating_text": relating_text,
            "row_anchor_texts": tuple(row_anchor_texts),
            "source_context_rule_id": rule_id,
            "source_context": "previous_source_sibling_entry_relating_text",
            "source_sibling_label": _clean_num(_direct_structural_num(sibling)),
            "source_sibling_id": str(sibling.get("id") or sibling.get("Id") or ""),
        }
    return {}


def _source_parent_range_label(label: str | None) -> str:
    raw = str(label or "").strip().strip("()").lower()
    if re.fullmatch(r"[a-z]", raw):
        return raw
    return _clean_num(raw)


def _source_preview(text: str, *, limit: int = 160) -> str:
    normalized = " ".join((text or "").split())
    if len(normalized) <= limit:
        return normalized
    return normalized[: limit - 3] + "..."


def _build_affecting_source_context(
    *,
    xml_bytes: bytes | None,
    locator: str,
    authority_layer: str,
    provision_extractor: Callable[..., ET._Element | None] = extract_provision_element_from_bytes,
) -> UKAffectingSourceContextBuild:
    source_status, source_size = uk_source_state_wire_tuple(xml_bytes)
    root = None
    parent_map = None
    exact_id_map: dict[str, ET._Element] = {}
    sequence_map: dict[tuple[str, ...], ET._Element] = {}
    parse_error = None
    source_metadata_only = False
    if xml_bytes and source_status == "available":
        try:
            root = parse_corpus_xml(xml_bytes)
        except ET.ParseError as exc:
            parse_error = exc
        else:
            # The size-only wire gate reports a PDF-only metadata stub as
            # "available"; inspect the ALREADY-PARSED root (no second parse) to
            # distinguish such a stub (NumberOfProvisions="0", no Body/Schedule)
            # from a real body so the missing-payload lowering gate can TYPE the
            # gap. Computed off ``root`` to preserve the single-parse-per-act
            # invariant.
            source_metadata_only = uk_root_is_metadata_only_stub(root)
            parent_map, exact_id_map, sequence_map = _build_extraction_context(root)
    return UKAffectingSourceContextBuild(
        source_context=UKAffectingSourceContext(
            xml_bytes=xml_bytes,
            root=root,
            parent_map=parent_map,
            exact_id_map=exact_id_map,
            sequence_map=sequence_map,
            source_status=source_status,
            source_size=source_size,
            locator=locator,
            authority_layer=authority_layer,
            source_metadata_only=source_metadata_only,
            provision_extractor=provision_extractor,
        ),
        parse_error=parse_error,
    )


def _append_affecting_source_context_diagnostic(
    diagnostics_out: list[dict[str, Any]] | None,
    *,
    effect: UKEffectRecord,
    source_context: UKAffectingSourceContext,
    parse_error: Exception | None,
) -> None:
    if diagnostics_out is None:
        return
    # ``effect.affecting_act_id`` raises ``UnmappedAffectingClass`` for an
    # unmapped class with no usable URI (AGENTS.md §1.10), so the guard cannot
    # touch the property directly. The unmapped case is emitted upstream by
    # ``effect_source_selection.source_context_for_effect`` (predicate check +
    # ``uk_affecting_act_class_unmapped_rejection``); this function only runs
    # for effects with a usable uri-or-class recognition, so the missing
    # guard below is for an entirely empty record.
    if not effect.affecting_uri and not effect.affecting_class:
        return
    if source_context.source_status == "absent":
        if str(effect.affecting_class or "") and not effect.affecting_class_is_recognized:
            diagnostics_out.append(
                uk_affecting_act_class_unmapped_rejection(
                    effect_id=str(effect.effect_id or ""),
                    affecting_act_id="",
                    locator=source_context.locator,
                    affecting_class=str(effect.affecting_class or ""),
                )
            )
        else:
            # ``effect.affecting_class_is_recognized`` is True here, so accessing
            # ``affecting_act_id`` cannot raise.
            diagnostics_out.append(
                uk_affecting_act_xml_missing_rejection(
                    effect_id=str(effect.effect_id or ""),
                    affecting_act_id=str(effect.affecting_act_id or ""),
                    locator=source_context.locator,
                )
            )
    elif source_context.source_status == "too_small":
        diagnostics_out.append(
            uk_affecting_act_xml_too_small_rejection(
                effect_id=str(effect.effect_id or ""),
                affecting_act_id=str(effect.affecting_act_id or ""),
                locator=source_context.locator,
                source_size=source_context.source_size,
            )
        )
    elif parse_error is not None:
        diagnostics_out.append(
            uk_affecting_act_xml_parse_rejection(
                effect_id=str(effect.effect_id or ""),
                affecting_act_id=str(effect.affecting_act_id or ""),
                locator=source_context.locator,
                exc=parse_error,
            )
        )


def _extract_from_affecting_source_context(
    context: UKAffectingSourceContext,
    provision_ref: str,
) -> ET._Element | None:
    if context.xml_bytes is None or context.root is None:
        return None
    cached = context.provision_element_cache.get(provision_ref)
    if cached is not None or provision_ref in context.provision_element_cache:
        return cached
    extracted = context.provision_extractor(
        context.xml_bytes,
        provision_ref,
        root=context.root,
        parent_map=context.parent_map,
        exact_id_map=context.exact_id_map,
        sequence_map=context.sequence_map,
    )
    context.provision_element_cache[provision_ref] = extracted
    return extracted


def _looks_like_source_effective_date_companion(text: str) -> bool:
    normalized = " ".join((text or "").split()).lower()
    return (
        "the amendments made by" in normalized
        and re.search(r"\bhave\s+effect\b|\bcome\s+into\s+force\b", normalized) is not None
    )


def _looks_like_operative_source_component(text: str) -> bool:
    return (
        re.search(
            r"\b(?:substitut\w*|insert\w*|omit\w*|repeal\w*|replac\w*|amend\w*)\b",
            " ".join((text or "").split()),
            flags=re.I,
        )
        is not None
    )


def _source_table_descendant_count(el: ET._Element | None) -> int:
    """Count source table elements under one extracted provision."""
    if el is None:
        return 0
    return sum(1 for node in el.iter() if _tag(node).lower() == "table")


def _source_local_text(
    el: ET._Element,
    *,
    structural_tags: frozenset[str],
    is_root: bool = True,
) -> str:
    """Collect local source prose without nested provision/table content."""
    parts: list[str] = []
    if el.text:
        parts.append(el.text)
    for child in el:
        tag = _tag(child)
        if not is_root and tag in structural_tags:
            if child.tail:
                parts.append(child.tail)
            continue
        if tag in structural_tags or tag.lower() in {"table", "tabular"}:
            if child.tail:
                parts.append(child.tail)
            continue
        parts.append(
            _source_local_text(
                child,
                structural_tags=structural_tags,
                is_root=False,
            )
        )
        if child.tail:
            parts.append(child.tail)
    return " ".join(" ".join(parts).split())


def _source_following_table_owner_count(el: ET._Element | None) -> int:
    """Count structural source nodes that own a following-table payload."""
    if el is None:
        return 0
    structural_tags = frozenset(
        {
            "P1",
            "P2",
            "P3",
            "P4",
            "P5",
            "P6",
            "P7",
            "P8",
            "P9",
            "P10",
            "P11",
            "P12",
            "Section",
            "Subsection",
            "Paragraph",
        }
    )
    count = 0
    for node in el.iter():
        if _tag(node) not in structural_tags:
            continue
        text = _source_local_text(node, structural_tags=structural_tags)
        if re.search(r"\bfollowing\s+table\b", text, flags=re.I) is None:
            continue
        if _source_table_descendant_count(node) > 0:
            count += 1
    return count


def _looks_like_current_embedded_table_gap(
    *,
    current_el: ET._Element | None,
    effect: UKEffectRecord,
    surface_text: str | None = None,
) -> bool:
    """Recognize a candidate current-source table payload omission.

    This is only a lane-selection prefilter.  It requires an insert/replace
    effect, operative source wording, the explicit ``following table`` phrase,
    and no table owned by the structural child carrying that phrase.  The
    enacted lane is admitted only after the caller proves that the exact
    enacted provision does contain that owned table.
    """
    if current_el is None:
        return False
    if _uk_effect_type_action(str(effect.effect_type or "")) not in {
        "insert",
        "replace",
    }:
        return False
    normalized = " ".join(
        (surface_text if surface_text is not None else _extracted_element_text(current_el)).split()
    )
    if not re.search(r"\bfollowing\s+table\b", normalized, flags=re.I):
        return False
    if _source_following_table_owner_count(current_el) > 0:
        return False
    return _looks_like_operative_source_component(normalized)


def _same_level_parenthetical_source_component(
    context: UKAffectingSourceContext,
    effect: UKEffectRecord,
    *,
    provision_ref: str,
    greedy_el: ET._Element,
) -> UKSourceExtractionResult:
    match = _SAME_LEVEL_SECTION_PARENTHESES_RE.fullmatch(provision_ref)
    if match is None or context.parent_map is None:
        return _NO_SOURCE_EXTRACTION
    section = _clean_num(match.group("section"))
    first = _clean_num(match.group("first"))
    second = _clean_num(match.group("second"))
    if not section or not first or not second or first == second:
        return _NO_SOURCE_EXTRACTION

    selected_ref = f"s. {section}({first})"
    companion_ref = f"s. {section}({second})"
    selected_el = _extract_from_affecting_source_context(context, selected_ref)
    companion_el = _extract_from_affecting_source_context(context, companion_ref)
    if selected_el is None or companion_el is None:
        return _NO_SOURCE_EXTRACTION
    if greedy_el is selected_el:
        return _NO_SOURCE_EXTRACTION
    if context.parent_map.get(selected_el) is not context.parent_map.get(companion_el):
        return _NO_SOURCE_EXTRACTION

    selected_text = _text_content(selected_el)
    companion_text = _text_content(companion_el)
    if not _looks_like_operative_source_component(selected_text):
        return _NO_SOURCE_EXTRACTION
    if not _looks_like_source_effective_date_companion(companion_text):
        return _NO_SOURCE_EXTRACTION

    observation = uk_affecting_act_same_level_parenthetical_source_component_selected(
        effect_id=str(effect.effect_id or ""),
        affecting_act_id=str(effect.affecting_act_id or ""),
        affecting_provisions=str(effect.affecting_provisions or ""),
        locator=context.locator,
        authority_layer=context.authority_layer,
        selected_ref=selected_ref,
        companion_ref=companion_ref,
        greedy_extracted_element_id=str(greedy_el.get("id") or greedy_el.get("Id") or ""),
        selected_element_id=str(selected_el.get("id") or selected_el.get("Id") or ""),
        companion_element_id=str(companion_el.get("id") or companion_el.get("Id") or ""),
        selected_text_preview=_source_preview(selected_text),
        companion_text_preview=_source_preview(companion_text),
    )
    return UKSourceExtractionResult(selected_el, (observation,))


def _compound_reference_parts(provision_ref: str) -> tuple[str, str] | None:
    compact_same_kind = _COMPACT_SAME_KIND_COMPOUND_REF_RE.fullmatch(provision_ref)
    if compact_same_kind is not None:
        kind = compact_same_kind.group("kind").lower()
        keyword = {
            "section": "s.",
            "s": "s.",
            "article": "art.",
            "art": "art.",
            "regulation": "reg.",
            "reg": "reg.",
            "rule": "rule",
        }.get(kind, kind)
        first = _clean_num(compact_same_kind.group("first"))
        second = _clean_num(compact_same_kind.group("second"))
        first_tail = "".join(compact_same_kind.group("first_tail").split())
        second_tail = "".join(compact_same_kind.group("second_tail").split())
        if first and second and first != second and first_tail and second_tail:
            return f"{keyword} {first}{first_tail}", f"{keyword} {second}{second_tail}"

    same_schedule_paragraphs = _SAME_SCHEDULE_COMPOUND_PARAGRAPH_RE.fullmatch(
        provision_ref
    )
    if same_schedule_paragraphs is not None:
        schedule = " ".join(same_schedule_paragraphs.group("schedule").split()).strip()
        first = " ".join(same_schedule_paragraphs.group("first").split()).strip()
        second = " ".join(same_schedule_paragraphs.group("second").split()).strip()
        if schedule and first and second:
            return f"{schedule} {first}", f"{schedule} {second}"

    matches = list(_COMPOUND_REFERENCE_KEYWORD_RE.finditer(provision_ref))
    if not matches:
        return None
    leading_prefix = provision_ref[: matches[0].start()]
    if _COMPOUND_REFERENCE_LEADING_BODY_RE.search(leading_prefix):
        idx = matches[0].start()
    elif len(matches) >= 2:
        idx = matches[1].start()
    else:
        return None
    first_part = provision_ref[:idx].strip()
    second_part = provision_ref[idx:].strip()
    if not first_part or not second_part:
        return None
    return first_part, second_part


def _schedule_part_standalone_split_rejection(
    *,
    context: UKAffectingSourceContext,
    effect: UKEffectRecord,
    first_part: str,
    second_part: str,
) -> dict[str, Any] | None:
    if not re.fullmatch(r"Sch(?:edule)?\.?\s+\S+", first_part.strip(), flags=re.I):
        return None
    if not re.fullmatch(r"(?:Part|Pt)\.?\s+[0-9A-Za-zIVXLCivxlc]+", second_part.strip(), flags=re.I):
        return None
    schedule_component = _extract_from_affecting_source_context(context, first_part)
    standalone_part_candidate = _extract_from_affecting_source_context(context, second_part)
    return uk_affecting_act_schedule_part_standalone_split_rejection(
        effect_id=str(effect.effect_id or ""),
        affecting_act_id=str(effect.affecting_act_id or ""),
        affecting_provisions=str(effect.affecting_provisions or ""),
        locator=context.locator,
        authority_layer=context.authority_layer,
        split_first_part=first_part,
        split_second_part=second_part,
        schedule_component_tag=_tag(schedule_component) if schedule_component is not None else "",
        schedule_component_id=str(
            schedule_component.get("id") or schedule_component.get("Id") or ""
        )
        if schedule_component is not None
        else "",
        schedule_component_label=_clean_num(_direct_structural_num(schedule_component))
        if schedule_component is not None
        else "",
        standalone_part_candidate_tag=_tag(standalone_part_candidate)
        if standalone_part_candidate is not None
        else "",
        standalone_part_candidate_id=str(
            standalone_part_candidate.get("id") or standalone_part_candidate.get("Id") or ""
        )
        if standalone_part_candidate is not None
        else "",
        standalone_part_candidate_label=_clean_num(_direct_structural_num(standalone_part_candidate))
        if standalone_part_candidate is not None
        else "",
    )


def _compound_reference_split_observation(
    *,
    context: UKAffectingSourceContext,
    effect: UKEffectRecord,
    first_part: str,
    second_part: str,
    selected_part: str,
    split_el: ET._Element,
) -> dict[str, Any]:
    return uk_affecting_act_compound_reference_split_fallback(
        effect_id=str(effect.effect_id or ""),
        affecting_act_id=str(effect.affecting_act_id or ""),
        affecting_provisions=str(effect.affecting_provisions or ""),
        locator=context.locator,
        authority_layer=context.authority_layer,
        split_first_part=first_part,
        split_second_part=second_part,
        split_selected_part=selected_part,
        extracted_element_id=str(split_el.get("id") or split_el.get("Id") or ""),
    )


def _source_child_has_parent_table_column_omission(
    context: UKAffectingSourceContext,
    el: ET._Element,
) -> bool:
    cached = _source_parent_table_column_omission_cache.get(el)
    if cached is not None:
        return cached
    for ancestor in _source_ancestor_chain(context.root, el)[:3]:
        text = " ".join(_text_content(ancestor).split())
        if _PARENT_TABLE_COLUMN_OMISSION_RE.search(text):
            _source_parent_table_column_omission_cache[el] = True
            return True
    _source_parent_table_column_omission_cache[el] = False
    return False


def _source_is_broad_repeal_extent_part(el: ET._Element) -> bool:
    cached = _source_broad_repeal_extent_part_cache.get(el)
    if cached is not None:
        return cached
    if _tag(el) not in {"Part", "Schedule"}:
        _source_broad_repeal_extent_part_cache[el] = False
        return False
    text = " ".join(_text_content(el).split()).lower()
    result = "extent of repeal" in text[:500] or "repeals and revocations" in text[:500]
    _source_broad_repeal_extent_part_cache[el] = result
    return result


def _compound_first_instruction_overrides_broad_repeal_part(
    context: UKAffectingSourceContext,
    *,
    first_el: ET._Element | None,
    second_el: ET._Element | None,
) -> bool:
    if first_el is None or second_el is None:
        return False
    return (
        _source_child_has_parent_table_column_omission(context, first_el)
        and _source_is_broad_repeal_extent_part(second_el)
    )


def _extract_compound_reference_component(
    context: UKAffectingSourceContext,
    component_ref: str,
) -> ET._Element | None:
    component_el = _extract_from_affecting_source_context(context, component_ref)
    if component_el is not None:
        return _source_range_child_with_context(context, component_el)
    normalized = _schedule_part_context_normalized_ref(component_ref)
    if normalized is None:
        return None
    requested_part_label, normalized_ref = normalized
    normalized_el = _extract_from_affecting_source_context(context, normalized_ref)
    if normalized_el is None or not _has_matching_part_ancestor(
        context,
        normalized_el,
        requested_part_label,
    ):
        return None
    return _source_range_child_with_context(context, normalized_el)


def _extract_source_ref_with_schedule_part_context(
    context: UKAffectingSourceContext,
    provision_ref: str,
) -> ET._Element | None:
    el = _extract_from_affecting_source_context(context, provision_ref)
    if el is not None:
        return el
    normalized = _schedule_part_context_normalized_ref(provision_ref)
    if normalized is None:
        return None
    requested_part_label, normalized_ref = normalized
    normalized_el = _extract_from_affecting_source_context(context, normalized_ref)
    if normalized_el is None or not _has_matching_part_ancestor(
        context,
        normalized_el,
        requested_part_label,
    ):
        return None
    return normalized_el


def _parenthesized_source_suffix_recovery(
    context: UKAffectingSourceContext,
    effect: UKEffectRecord,
    provision_ref: str,
) -> UKSourceExtractionResult:
    """Select a unique structural suffix from a flattened source citation.

    Effects feeds occasionally concatenate sibling source branches into one
    parenthesized path (``para. 11(1)(2)(a)``).  The recovery is deliberately
    sequence-map-only: it considers suffixes of the typed parsed labels,
    chooses the unique longest structural match, and otherwise returns the
    unresolved result.  It never searches by prose or broadens to a parent.
    """
    if context.root is None or "(" not in provision_ref:
        return _NO_SOURCE_EXTRACTION
    # Compound citations carry a second typed container (usually a broad
    # repeal/extent part).  Treating every untyped suffix as a child of the
    # first schedule creates false ties such as ``Sch. 3 para. 3(4) Sch. 27
    # Pt. 3(2)``.  Let the dedicated compound splitter establish the candidate
    # set and retain its explicit split receipt instead.
    if _compound_reference_parts(provision_ref) is not None:
        return _NO_SOURCE_EXTRACTION
    path = _parse_ref(provision_ref)
    first_untyped = next(
        (index for index, (kind, _label) in enumerate(path) if kind is None),
        None,
    )
    if first_untyped is None or first_untyped < 2:
        return _NO_SOURCE_EXTRACTION
    if path[0][0] != "schedule" or path[1][0] != "paragraph":
        return _NO_SOURCE_EXTRACTION
    base_path = path[:first_untyped]
    labels = tuple(
        str(label)
        for kind, label in path[first_untyped:]
        if kind is None and str(label or "")
    )
    if len(labels) < 2:
        return _NO_SOURCE_EXTRACTION

    candidates: list[tuple[int, int, int, ET._Element]] = []
    for start in range(len(labels)):
        for end in range(start + 1, len(labels) + 1):
            candidate_path = (
                *base_path,
                *((None, label) for label in labels[start:end]),
            )
            sequence = _get_ref_sequence(candidate_path)
            candidate = context.sequence_map.get(sequence)
            if candidate is None or not (candidate.get("id") or candidate.get("Id")):
                continue
            if _tag(candidate) in {"BlockAmendment", "InlineAmendment"}:
                continue
            candidates.append((end - start, start, end, candidate))
    if not candidates:
        return _NO_SOURCE_EXTRACTION
    longest = max(length for length, _start, _end, _candidate in candidates)
    longest_candidates = [
        (start, end, candidate)
        for length, start, end, candidate in candidates
        if length == longest
    ]
    if len({id(candidate) for _start, _end, candidate in longest_candidates}) != 1:
        # A narrow, source-owned exception to the ordinary ambiguity rule.  A
        # few archived UK instruments preserve an omitted branch as a dot-only
        # P3 while the feed flattens it together with the operative sibling
        # (for example Sch. 2 para. 13(1)(a)(2)(d)).  The canonical fragment
        # parser must prove that exactly one candidate belongs to the effect's
        # action family; every other candidate must be a typed non-substantive
        # shell.  Otherwise the tie remains unresolved below.
        effect_action = _uk_effect_type_action(str(effect.effect_type or ""))
        operational: list[tuple[int, int, ET._Element]] = []
        non_substantive: list[ET._Element] = []
        for start, end, candidate in longest_candidates:
            candidate_text = _text_content(candidate)
            candidate_num = _direct_structural_num(candidate)
            candidate_shell_text = " ".join(candidate_text.split()).strip()
            if candidate_num:
                # ``_text_content`` carries both ``Pnumber`` and the leading
                # number in ``Text`` for these XML shells (``d d . . .``).
                # Remove the structural label occurrences before applying the
                # existing dot-leader classifier; never classify arbitrary
                # prose by punctuation alone.
                prefix = f"{candidate_num} "
                while candidate_shell_text.lower().startswith(prefix.lower()):
                    candidate_shell_text = candidate_shell_text[len(prefix) :].lstrip()
            if _looks_like_non_substantive_shell_text(candidate_shell_text):
                non_substantive.append(candidate)
                continue
            fragments = parse_fragment_substitution(candidate_text)
            normalized_text = " ".join(candidate_text.split()).lower()
            action_matches = (
                effect_action == "insert" and "insert" in normalized_text
            ) or (
                effect_action == "replace"
                and any(
                    marker in normalized_text
                    for marker in ("substitut", "replac", "omit", "repeal")
                )
            ) or (
                effect_action == "repeal"
                and any(
                    marker in normalized_text
                    for marker in ("repeal", "omit", "delete", "ceas")
                )
            )
            if fragments and action_matches:
                operational.append((start, end, candidate))
        if (
            effect_action
            and len(operational) == 1
            and len(non_substantive) == len(longest_candidates) - 1
        ):
            selected_start, selected_end, selected = operational[0]
            base_text = provision_ref.split("(", 1)[0].strip()
            normalized_ref = (
                f"{base_text}"
                f"{''.join(f'({label})' for label in labels[selected_start:selected_end])}"
            )
            observation = (
                uk_affecting_act_parenthesized_source_suffix_operational_sibling_selected(
                    effect_id=str(effect.effect_id or ""),
                    affecting_act_id=str(effect.affecting_act_id or ""),
                    affecting_provisions=str(effect.affecting_provisions or ""),
                    locator=context.locator,
                    authority_layer=context.authority_layer,
                    normalized_affecting_provisions=normalized_ref,
                    extracted_element_id=str(
                        selected.get("id") or selected.get("Id") or ""
                    ),
                    extracted_element_tag=_tag(selected),
                    candidate_element_ids=[
                        str(candidate.get("id") or candidate.get("Id") or "")
                        for _start, _end, candidate in longest_candidates
                    ],
                    non_substantive_candidate_ids=[
                        str(candidate.get("id") or candidate.get("Id") or "")
                        for candidate in non_substantive
                    ],
                    effect_action=effect_action,
                )
            )
            return UKSourceExtractionResult(selected, (observation,))
    candidate_ids = [
        str(candidate.get("id") or candidate.get("Id") or "")
        for _start, _end, candidate in longest_candidates
    ]
    if len({id(candidate) for _start, _end, candidate in longest_candidates}) != 1:
        observation = uk_affecting_act_parenthesized_source_suffix_ambiguous_rejected(
            effect_id=str(effect.effect_id or ""),
            affecting_act_id=str(effect.affecting_act_id or ""),
            affecting_provisions=str(effect.affecting_provisions or ""),
            locator=context.locator,
            authority_layer=context.authority_layer,
            candidate_element_ids=candidate_ids,
            candidate_length=longest,
        )
        return UKSourceExtractionResult(None, (observation,))
    selected_start, selected_end, selected = longest_candidates[0]
    base_text = provision_ref.split("(", 1)[0].strip()
    normalized_ref = f"{base_text}{''.join(f'({label})' for label in labels[selected_start:selected_end])}"
    dropped_prefix = "".join(f"({label})" for label in labels[:selected_start])
    dropped_suffix = "".join(f"({label})" for label in labels[selected_end:])
    observation = uk_affecting_act_parenthesized_source_suffix_selected(
        effect_id=str(effect.effect_id or ""),
        affecting_act_id=str(effect.affecting_act_id or ""),
        affecting_provisions=str(effect.affecting_provisions or ""),
        locator=context.locator,
        authority_layer=context.authority_layer,
        normalized_affecting_provisions=normalized_ref,
        extracted_element_id=str(selected.get("id") or selected.get("Id") or ""),
        extracted_element_tag=_tag(selected),
        dropped_parenthesized_prefix=dropped_prefix,
        dropped_parenthesized_suffix=dropped_suffix,
    )
    return UKSourceExtractionResult(selected, (observation,))


def _duplicate_structural_label_sibling_recovery(
    context: UKAffectingSourceContext,
    effect: UKEffectRecord,
    provision_ref: str,
) -> UKSourceExtractionResult:
    """Recover a cited sibling when official XML repeats one visible label.

    This is intentionally source-lane-only.  The resolver starts from the
    exact parsed parent path, considers only its direct structural children,
    and admits a unique candidate whose first-level amendment payload labels
    cover the typed affected-target suffix.  The ordinary lowering parser still
    owns the resulting legal operation.
    """
    if context.root is None or context.parent_map is None:
        return _NO_SOURCE_EXTRACTION
    path = _parse_ref(provision_ref)
    if len(path) < 3 or path[-1][0] is not None:
        return _NO_SOURCE_EXTRACTION
    requested_label = _clean_num(str(path[-1][1] or ""))
    if not requested_label:
        return _NO_SOURCE_EXTRACTION
    parent_sequence = _get_ref_sequence(path[:-1])
    parent = context.sequence_map.get(parent_sequence)
    if parent is None:
        return _NO_SOURCE_EXTRACTION
    structural_children = tuple(
        child
        for child in _direct_structural_children(parent)
        if str(child.get("id") or child.get("Id") or "")
    )
    candidate_children = tuple(
        child
        for child in structural_children
        if _clean_num(_direct_structural_num(child)).lower() == requested_label.lower()
    )
    if len(candidate_children) < 2:
        # Some official XML snapshots duplicate one visible child label while
        # the effects feed calls the later branch by its intended label (for
        # example two ``a`` nodes cited as ``(a)`` and ``(b)``).  Keep the
        # candidate set exact: recover only when there is one repeated-label
        # group under this parent and no candidate bears the requested label.
        by_label: dict[str, list[ET._Element]] = {}
        for child in structural_children:
            child_label = _clean_num(_direct_structural_num(child)).lower()
            if child_label:
                by_label.setdefault(child_label, []).append(child)
        duplicate_groups = [
            tuple(group)
            for label, group in by_label.items()
            if len(group) >= 2 and label != requested_label.lower()
        ]
        if len(duplicate_groups) == 1:
            candidate_children = duplicate_groups[0]
    candidate_ids = [
        str(child.get("id") or child.get("Id") or "") for child in candidate_children
    ]
    if len(candidate_children) < 2 or len(set(candidate_ids)) != len(candidate_ids):
        return _NO_SOURCE_EXTRACTION

    from lawvm.uk_legislation.target_parser import _parse_affected_target

    target = _parse_affected_target(str(effect.affected_provisions or ""))
    target_suffix_labels = [
        _clean_num(str(label or ""))
        for _kind, label in target.path[1:]
        if _clean_num(str(label or ""))
    ]
    if not target_suffix_labels:
        return _NO_SOURCE_EXTRACTION
    effect_action = _uk_effect_type_action(str(effect.effect_type or ""))
    if not effect_action:
        return _NO_SOURCE_EXTRACTION

    operational: list[tuple[ET._Element, list[str]]] = []
    for candidate in candidate_children:
        containers = tuple(
            descendant
            for descendant in candidate.iter()
            if _tag(descendant) in {"BlockAmendment", "InlineAmendment"}
        )
        if len(containers) != 1:
            continue
        payload_labels = [
            _clean_num(_direct_structural_num(payload))
            for payload in _direct_structural_children(containers[0])
            if _clean_num(_direct_structural_num(payload))
        ]
        if sorted(payload_labels) != sorted(target_suffix_labels):
            continue
        normalized_text = " ".join(_text_content(candidate).split()).lower()
        # These markers are only candidate prefilters.  Structural payload
        # geometry above is the typed witness, and the lowering parser remains
        # the authority for the emitted operation.
        action_marker = {
            "insert": "insert" in normalized_text,
            "replace": any(
                marker in normalized_text
                for marker in ("substitut", "replac", "omit", "repeal")
            ),
            "repeal": any(
                marker in normalized_text
                for marker in ("repeal", "omit", "delete", "ceas")
            ),
        }.get(effect_action, False)
        if action_marker:
            operational.append((candidate, payload_labels))
    if len(operational) != 1:
        return _NO_SOURCE_EXTRACTION

    selected, payload_labels = operational[0]
    selected_id = str(selected.get("id") or selected.get("Id") or "")
    parent_id = str(parent.get("id") or parent.get("Id") or "")
    observation = uk_affecting_act_duplicate_structural_label_sibling_selected(
        effect_id=str(effect.effect_id or ""),
        affecting_act_id=str(effect.affecting_act_id or ""),
        affected_provisions=str(effect.affected_provisions or ""),
        affecting_provisions=provision_ref,
        locator=context.locator,
        authority_layer=context.authority_layer,
        parent_element_id=parent_id,
        requested_label=requested_label,
        candidate_element_ids=candidate_ids,
        selected_element_id=selected_id,
        selected_element_tag=_tag(selected),
        payload_labels=payload_labels,
        target_suffix_labels=target_suffix_labels,
        effect_action=effect_action,
    )
    return UKSourceExtractionResult(selected, (observation,))


def _source_range_child_with_context(
    context: UKAffectingSourceContext,
    el: ET._Element,
) -> ET._Element:
    if _tag(el) not in {"BlockAmendment", "InlineAmendment"} or context.parent_map is None:
        return el
    parent = context.parent_map.get(el)
    while parent is not None:
        if _tag(parent) in {"P1", "P2", "P3", "P4", "P5", "P6", "Section", "Subsection", "Paragraph"}:
            return parent
        parent = context.parent_map.get(parent)
    return el


def _compound_payload_only_amendment_container(
    context: UKAffectingSourceContext,
    effect: UKEffectRecord,
    el: ET._Element,
) -> UKSourceExtractionResult:
    """Select a nested amendment payload when the source row is only a carrier label."""
    if _tag(el) not in {"P1", "P2", "P3", "P4", "P5", "P6", "Paragraph"}:
        return UKSourceExtractionResult(el, ())
    amendment_containers: list[ET._Element] = []
    outside_text: list[str] = []

    def _walk(node: ET._Element, *, inside_amendment: bool) -> None:
        tag = _tag(node)
        next_inside_amendment = inside_amendment or tag in {"BlockAmendment", "InlineAmendment"}
        if tag in {"BlockAmendment", "InlineAmendment"}:
            amendment_containers.append(node)
        if not next_inside_amendment and tag not in {"Pnumber", "Number"} and node.text:
            outside_text.append(node.text)
        for child in node:
            _walk(child, inside_amendment=next_inside_amendment)
            if not next_inside_amendment and child.tail:
                outside_text.append(child.tail)

    _walk(el, inside_amendment=False)
    if len(amendment_containers) != 1:
        return UKSourceExtractionResult(el, ())
    if re.search(r"[0-9A-Za-z]", " ".join(outside_text)):
        return UKSourceExtractionResult(el, ())
    payload = amendment_containers[0]
    evidence = _compound_payload_only_block_amendment_source_lane_evidence(
        effect=effect,
        context=context,
        el=el,
        payload=payload,
    )
    return UKSourceExtractionResult(
        payload,
        (_nest_source_lane_selection_observation(evidence),),
    )


def _has_amendment_payload_descendant(el: ET._Element) -> bool:
    return any(
        child is not el and _tag(child) in {"BlockAmendment", "InlineAmendment"}
        for child in el.iter()
    )


def _direct_structural_children(el: ET._Element) -> tuple[ET._Element, ...]:
    child_tags = {"P1", "P2", "P3", "P4", "P5", "P6", "Paragraph"}
    return tuple(
        descendant
        for descendant in el
        if _tag(descendant) in child_tags
    ) + tuple(
        grandchild
        for child in el
        for grandchild in child
        if _tag(grandchild) in child_tags
    )


def _single_amendment_child_source(
    context: UKAffectingSourceContext,
    effect: UKEffectRecord,
    el: ET._Element | None,
) -> UKSourceExtractionResult:
    if el is None or _tag(el) not in {"P1", "P2", "P3", "P4", "P5", "P6", "Paragraph"}:
        return UKSourceExtractionResult(el, ())
    candidates = tuple(
        child
        for child in _direct_structural_children(el)
        if _has_amendment_payload_descendant(child)
    )
    if len(candidates) != 1:
        return UKSourceExtractionResult(el, ())
    selected = candidates[0]
    evidence = _single_amendment_child_source_lane_evidence(
        effect=effect,
        context=context,
        el=el,
        selected=selected,
    )
    return UKSourceExtractionResult(
        selected,
        (_nest_source_lane_selection_observation(evidence),),
    )


def parse_uk_shared_block_amendment_placement(
    text: str,
) -> UKSharedBlockAmendmentPlacement | None:
    """Parse one explicit ``in section … as subsection …`` placement clause.

    This parser owns only the source-language placement witness.  It does not
    decide a replay action or an insertion position; callers must still bind
    the parsed section/subsection to the typed effect target and prove the
    unique sibling payload geometry.
    """
    normalized = " ".join((text or "").split()).strip()
    if not normalized:
        return None
    match = _SHARED_BLOCK_AMENDMENT_PLACEMENT_RE.fullmatch(normalized)
    if match is None:
        return None
    section_label = _clean_num(match.group("section"))
    anchor_label = _clean_num(match.group("anchor"))
    inserted_label = _clean_num(match.group("inserted"))
    if not section_label or not anchor_label or not inserted_label:
        return None
    return UKSharedBlockAmendmentPlacement(
        section_label=section_label,
        anchor_subsection_label=anchor_label,
        inserted_subsection_label=inserted_label,
    )


def shared_block_amendment_payload_for_placement(
    context: UKAffectingSourceContext,
    effect: UKEffectRecord,
    extracted_el: ET._Element | None,
) -> UKSharedPayloadSelection:
    """Select a sole sibling payload for an explicit placement instruction.

    Some UK instruments put the inserted provision under one numbered source
    paragraph and put its destinations under sibling paragraphs.  The effects
    feed cites the destination paragraph, so ordinary extraction returns an
    instruction as if it were payload.  This recovery is accepted only for a
    typed placement parse, an exact affected section/subsection match, one
    preceding same-container sibling with exactly one ``BlockAmendment`` and
    one blank-labelled structural child, and no competing amendment sibling.
    """
    if (
        extracted_el is None
        or context.parent_map is None
        or _tag(extracted_el) not in {"P3", "P4"}
        or _uk_effect_type_action(str(effect.effect_type or "")) != "insert"
    ):
        return _NO_SHARED_PAYLOAD_SELECTION
    placement = parse_uk_shared_block_amendment_placement(_text_content(extracted_el))
    if placement is None:
        return _NO_SHARED_PAYLOAD_SELECTION

    from lawvm.uk_legislation.target_parser import _parse_affected_target

    target = _parse_affected_target(str(effect.affected_provisions or ""))
    if len(target.path) != 2:
        return _NO_SHARED_PAYLOAD_SELECTION
    (target_kind, target_section), (leaf_kind, target_leaf) = target.path
    if (
        target_kind != "section"
        or _clean_num(str(target_section)) != placement.section_label
        or leaf_kind != "subsection"
        or _clean_num(str(target_leaf)) != placement.inserted_subsection_label
    ):
        return _NO_SHARED_PAYLOAD_SELECTION

    # The extraction context deliberately maps each node to its immediate XML
    # parent.  In the published XML a cited placement P3 is commonly wrapped
    # by P3para/P2para before reaching its structural P2 sibling.  Climb only
    # through those non-structural carriers; never search the whole source
    # tree or treat a parent-level text match as a payload claim.
    selected_parent = context.parent_map.get(extracted_el)
    structural_parent_tags = {
        "P1",
        "P2",
        "P3",
        "P4",
        "P5",
        "P6",
        "Section",
        "Subsection",
        "Paragraph",
    }
    while (
        selected_parent is not None
        and _tag(selected_parent) not in structural_parent_tags
    ):
        selected_parent = context.parent_map.get(selected_parent)
    if selected_parent is None or _tag(selected_parent) not in {"P2", "Subsection"}:
        return _NO_SHARED_PAYLOAD_SELECTION
    containing_parent = context.parent_map.get(selected_parent)
    if containing_parent is None:
        return _NO_SHARED_PAYLOAD_SELECTION
    structural_siblings = tuple(
        child
        for child in containing_parent
        if _tag(child) in {"P1", "P2", "P3", "P4", "P5", "P6", "Paragraph", "Subsection"}
    )
    try:
        selected_index = structural_siblings.index(selected_parent)
    except ValueError:
        return _NO_SHARED_PAYLOAD_SELECTION

    amendment_sibling_ids: list[str] = []
    amendment_sibling_count = 0
    payload_candidates: list[tuple[ET._Element, ET._Element, ET._Element]] = []
    for sibling_index, sibling in enumerate(structural_siblings):
        if sibling_index >= selected_index:
            continue
        amendment_containers = tuple(
            node
            for node in sibling.iter()
            if _tag(node) in {"BlockAmendment", "InlineAmendment"}
        )
        if not amendment_containers:
            continue
        amendment_sibling_count += 1
        sibling_id = str(sibling.get("id") or sibling.get("Id") or "")
        if sibling_id:
            amendment_sibling_ids.append(sibling_id)
        if len(amendment_containers) != 1:
            continue
        amendment_container = amendment_containers[0]
        payload_children = tuple(
            child
            for child in amendment_container
            if _tag(child)
            in {"P1", "P2", "P3", "P4", "P5", "P6", "Section", "Subsection", "Paragraph"}
        )
        if len(payload_children) != 1:
            continue
        payload_child = payload_children[0]
        if _clean_num(_direct_structural_num(payload_child)):
            continue
        lead_in = " ".join(_instruction_text_before_amendment_container(sibling).split())
        if not re.search(r"\bfollowing\s+subsection\b", lead_in, flags=re.I):
            continue
        payload_candidates.append((sibling, amendment_container, payload_child))

    if amendment_sibling_count != 1 or len(payload_candidates) != 1:
        return _NO_SHARED_PAYLOAD_SELECTION
    payload_source, amendment_container, payload_child = payload_candidates[0]
    payload_source_id = str(payload_source.get("id") or payload_source.get("Id") or "")
    placement_instruction_id = str(extracted_el.get("id") or extracted_el.get("Id") or "")
    amendment_container_id = str(
        amendment_container.get("id") or amendment_container.get("Id") or ""
    )
    if not payload_source_id or not placement_instruction_id:
        return _NO_SHARED_PAYLOAD_SELECTION

    # The source payload is intentionally blank-labelled: the following
    # placement sibling supplies the inserted subsection label.  Return a
    # detached witness clone with that typed label filled in; the parsed source
    # tree remains immutable, and the ordinary payload normalizer can now
    # consume the exact structural node without falling back to instruction
    # prose.
    payload_element = copy.deepcopy(payload_child)
    payload_number = next(
        (
            child
            for child in payload_element
            if _tag(child) in {"Pnumber", "Number"}
        ),
        None,
    )
    if payload_number is None:
        return _NO_SHARED_PAYLOAD_SELECTION
    payload_number.text = placement.inserted_subsection_label

    observation = uk_affecting_act_shared_block_amendment_payload_for_placement_selected(
        effect_id=str(effect.effect_id or ""),
        affecting_act_id=str(effect.affecting_act_id or ""),
        affected_provisions=str(effect.affected_provisions or ""),
        affecting_provisions=str(effect.affecting_provisions or ""),
        locator=context.locator,
        authority_layer=context.authority_layer,
        placement_instruction_id=placement_instruction_id,
        placement_instruction_tag=_tag(extracted_el),
        placement_instruction_text_preview=_source_preview(_text_content(extracted_el)),
        payload_source_id=payload_source_id,
        payload_source_tag=_tag(payload_source),
        payload_container_tag=_tag(amendment_container),
        payload_container_id=amendment_container_id,
        candidate_source_ids=amendment_sibling_ids,
        target_section_label=placement.section_label,
        target_anchor_subsection_label=placement.anchor_subsection_label,
        target_inserted_subsection_label=placement.inserted_subsection_label,
    )
    return UKSharedPayloadSelection(payload_element, (observation,))


def _payload_source_instruction_ancestor(
    context: UKAffectingSourceContext,
    el: ET._Element,
) -> ET._Element | None:
    if context.parent_map is None:
        return None
    passed_amendment_payload = False
    parent = context.parent_map.get(el)
    source_instruction_tags = {
        "P1",
        "P2",
        "P3",
        "P4",
        "P5",
        "P6",
        "Paragraph",
        "Section",
        "Subsection",
        "Article",
        "Rule",
        "Regulation",
        "Schedule",
        "Part",
    }
    while parent is not None:
        parent_tag = _tag(parent)
        if parent_tag in {"BlockAmendment", "InlineAmendment"}:
            passed_amendment_payload = True
        elif passed_amendment_payload and parent_tag in source_instruction_tags:
            return parent
        parent = context.parent_map.get(parent)
    return None


def _block_amendment_payload_descendant_source_rejection(
    context: UKAffectingSourceContext,
    effect: UKEffectRecord,
    el: ET._Element | None,
) -> dict[str, Any] | None:
    if el is None or context.parent_map is None:
        return None
    if _tag(el) in {"BlockAmendment", "InlineAmendment"}:
        return None
    if el.get("id") or el.get("Id"):
        return None

    amendment_container_tag = ""
    parent = context.parent_map.get(el)
    while parent is not None:
        parent_tag = _tag(parent)
        if parent_tag in {"BlockAmendment", "InlineAmendment"}:
            amendment_container_tag = parent_tag
            break
        parent = context.parent_map.get(parent)
    if not amendment_container_tag:
        return None

    source_instruction_ancestor = _payload_source_instruction_ancestor(context, el)
    return uk_affecting_act_block_amendment_payload_descendant_ref_rejection(
        effect_id=str(effect.effect_id or ""),
        affecting_act_id=str(effect.affecting_act_id or ""),
        affecting_provisions=str(effect.affecting_provisions or ""),
        locator=context.locator,
        authority_layer=context.authority_layer,
        extracted_tag=_tag(el),
        extracted_label=_clean_num(_direct_structural_num(el)),
        extracted_text_preview=_source_preview(_text_content(el)),
        amendment_container_tag=amendment_container_tag,
        source_instruction_ancestor_tag=_tag(source_instruction_ancestor)
        if source_instruction_ancestor is not None
        else "",
        source_instruction_ancestor_id=str(
            source_instruction_ancestor.get("id") or source_instruction_ancestor.get("Id") or ""
        )
        if source_instruction_ancestor is not None
        else "",
        source_instruction_ancestor_label=_clean_num(_direct_structural_num(source_instruction_ancestor))
        if source_instruction_ancestor is not None
        else "",
        source_instruction_ancestor_text_preview=_source_preview(_text_content(source_instruction_ancestor))
        if source_instruction_ancestor is not None
        else "",
    )


_SOURCE_PAYLOAD_TARGET_KIND_BY_TAG = {
    "Section": "section",
    "P1": "section",
    "Article": "section",
    "Rule": "section",
    "Regulation": "section",
    "Subsection": "subsection",
    "P2": "subsection",
    "Paragraph": "paragraph",
    "P3": "paragraph",
    "Subparagraph": "subparagraph",
    "P4": "subparagraph",
    "Item": "item",
    "P5": "item",
    "P6": "subitem",
}


def _affected_target_root_witness(effect: UKEffectRecord) -> tuple[str, str] | None:
    """Return the typed top-level affected target step for source matching.

    ``target_parser`` imports heading helpers that in turn import this module,
    so the import is deliberately local. This helper only validates a source
    witness; it does not authorize a replay operation.
    """
    from lawvm.uk_legislation.target_parser import _parse_affected_target

    target = _parse_affected_target(str(effect.affected_provisions or ""))
    if not target.path:
        return None
    kind, label = target.path[0]
    normalized_label = _clean_num(str(label or ""))
    if not kind or not normalized_label:
        return None
    return str(kind), normalized_label


def _block_amendment_target_source_recovery(
    context: UKAffectingSourceContext,
    effect: UKEffectRecord,
    el: ET._Element | None,
    rejection: dict[str, Any] | None,
) -> UKSourceExtractionResult | None:
    """Recover one exact source instruction from an anonymous payload hit.

    The recovery is intentionally narrow: the rejected element must have one
    source-instruction ancestor, that ancestor must contain one amendment
    container, and exactly one first-level structural payload target must match
    the affected target's top-level typed kind and label. No text predicate or
    broad ancestor fallback may admit the source.
    """
    if rejection is None or el is None:
        return None
    source_instruction_ancestor = _payload_source_instruction_ancestor(context, el)
    if source_instruction_ancestor is None:
        return None
    amendment_container = _first_amendment_container(source_instruction_ancestor)
    if amendment_container is None:
        return None
    target_witness = _affected_target_root_witness(effect)
    if target_witness is None:
        return None
    target_kind, target_label = target_witness

    payload_candidates: list[ET._Element] = []
    seen_ids: set[int] = set()
    for candidate in _direct_structural_children(amendment_container):
        candidate_identity = id(candidate)
        if candidate_identity in seen_ids:
            continue
        seen_ids.add(candidate_identity)
        candidate_kind = _SOURCE_PAYLOAD_TARGET_KIND_BY_TAG.get(_tag(candidate))
        candidate_label = _clean_num(_direct_structural_num(candidate))
        if candidate_kind == target_kind and candidate_label == target_label:
            payload_candidates.append(candidate)
    if len(payload_candidates) != 1:
        return None

    payload_target = payload_candidates[0]
    source_instruction_id = str(
        source_instruction_ancestor.get("id") or source_instruction_ancestor.get("Id") or ""
    )
    if not source_instruction_id:
        return None
    evidence = _block_amendment_target_source_lane_evidence(
        effect=effect,
        context=context,
        source_instruction_ancestor=source_instruction_ancestor,
        amendment_container=amendment_container,
        payload_target=payload_target,
        rejection=rejection,
    )
    return UKSourceExtractionResult(
        source_instruction_ancestor,
        (_nest_source_lane_selection_observation(evidence),),
    )


def _schedule_part_context_normalized_ref(provision_ref: str) -> tuple[str, str] | None:
    match = re.search(
        r"\b(Sch(?:edule)?\.?\s+\S+)\s+Pt\.?\s+([0-9A-Za-zIVXLCivxlc]+)\s+(.+)",
        provision_ref,
        flags=re.I,
    )
    if match is None:
        return None
    suffix = match.group(3).strip()
    if not re.search(r"\bpara(?:graph)?\.?\b", suffix, flags=re.I):
        return None
    return match.group(2), f"{match.group(1)} {suffix}"


def _implicit_first_subparagraph_context_normalized_ref(provision_ref: str) -> str | None:
    normalized = " ".join((provision_ref or "").split()).strip()
    if not re.search(r"\bSch(?:edule)?\.?\b", normalized, flags=re.I):
        return None
    match = re.match(
        r"^(?P<prefix>.+?\bpara(?:graph)?\.?\s+[0-9A-Za-z]+)\s*"
        r"\(\s*1\s*\)\s*\(\s*(?P<label>[A-Za-z])\s*\)$",
        normalized,
        flags=re.I,
    )
    if match is None:
        return None
    return f"{match.group('prefix').strip()}({match.group('label').strip()})"


def _single_unnumbered_schedule_context_normalized_ref(
    provision_ref: str,
) -> tuple[str, str] | None:
    normalized = " ".join((provision_ref or "").split()).strip()
    parts = normalized.split(maxsplit=2)
    if len(parts) != 3:
        return None
    schedule_token, schedule_label, suffix = parts
    if schedule_token.lower().rstrip(".") not in {"sch", "schedule"}:
        return None
    suffix_head = suffix.lower().split(maxsplit=1)[0].rstrip(".")
    if suffix_head not in {"para", "paragraph"}:
        return None
    requested_schedule_label = _clean_num(schedule_label)
    if requested_schedule_label != "1":
        return None
    return requested_schedule_label, f"Sch. {suffix.strip()}"


def _unique_unnumbered_root_schedule(context: UKAffectingSourceContext) -> ET._Element | None:
    if context.root is None:
        return None
    cached = _unique_unnumbered_root_schedule_cache.get(context.root)
    if cached is not None or context.root in _unique_unnumbered_root_schedule_cache:
        return cached
    unnumbered_schedules: list[ET._Element] = []
    for schedule in context.root.iter():
        if _tag(schedule) != "Schedule":
            continue
        schedule_id = str(schedule.get("id") or schedule.get("Id") or "")
        direct_label = _clean_num(_direct_structural_num(schedule))
        if _get_id_sequence(schedule_id) in {(), ("schedule",)} and direct_label in {
            "",
            "schedule",
        }:
            unnumbered_schedules.append(schedule)
    if len(unnumbered_schedules) != 1:
        _unique_unnumbered_root_schedule_cache[context.root] = None
        return None
    result = unnumbered_schedules[0]
    _unique_unnumbered_root_schedule_cache[context.root] = result
    return result


def _source_instruction_id_for_extracted(
    context: UKAffectingSourceContext,
    el: ET._Element,
) -> str:
    if context.parent_map is None:
        return ""
    source_instruction_tags = {"P1", "P2", "P3", "P4", "P5", "P6", "Paragraph"}
    parent = el
    while parent is not None:
        if _tag(parent) in source_instruction_tags:
            return str(parent.get("id") or parent.get("Id") or "")
        parent = context.parent_map.get(parent)
    return ""


def _extract_single_unnumbered_schedule_context_source(
    context: UKAffectingSourceContext,
    effect: UKEffectRecord,
) -> UKSourceExtractionResult:
    normalized = _single_unnumbered_schedule_context_normalized_ref(
        str(effect.affecting_provisions or "")
    )
    if normalized is None:
        return _NO_SOURCE_EXTRACTION
    requested_schedule_label, normalized_ref = normalized
    schedule_el = _unique_unnumbered_root_schedule(context)
    if schedule_el is None:
        return _NO_SOURCE_EXTRACTION
    normalized_el = _extract_from_affecting_source_context(context, normalized_ref)
    if normalized_el is None:
        return _NO_SOURCE_EXTRACTION
    schedule_element_id = str(schedule_el.get("id") or schedule_el.get("Id") or "")
    source_instruction_id = _source_instruction_id_for_extracted(context, normalized_el)
    extracted_element_id = str(normalized_el.get("id") or normalized_el.get("Id") or "")
    target_resolution = _uk_source_context_single_unnumbered_schedule_target_resolution_coverage(
        affecting_provisions=str(effect.affecting_provisions or ""),
        normalized_affecting_provisions=normalized_ref,
        requested_schedule_label=requested_schedule_label,
        schedule_element_id=schedule_element_id,
        source_instruction_id=source_instruction_id,
        extracted_element_id=extracted_element_id,
        authority_layer=context.authority_layer,
    )
    observation = _single_unnumbered_schedule_context_ignored_observation(
        effect=effect,
        context=context,
        requested_schedule_label=requested_schedule_label,
        normalized_ref=normalized_ref,
        schedule_element_id=schedule_element_id,
        source_instruction_id=source_instruction_id,
        extracted_element_id=extracted_element_id,
        target_resolution=target_resolution,
    )
    return UKSourceExtractionResult(normalized_el, (observation,))


def _article_schedule_payload_ref(provision_ref: str) -> str | None:
    normalized = " ".join((provision_ref or "").split()).strip()
    match = re.fullmatch(
        r"(?P<kind>art(?:icle)?|reg(?:ulation)?|rule)\.?\s+"
        r"(?P<label>[0-9A-Za-z]+)\s+Sch(?:edule)?\.?",
        normalized,
        flags=re.I,
    )
    if match is None:
        return None
    kind = match.group("kind").lower()
    label = match.group("label")
    if kind.startswith("art"):
        return f"art. {label}"
    if kind.startswith("reg"):
        return f"reg. {label}"
    return f"rule {label}"


def _unique_root_schedule_payload(context: UKAffectingSourceContext) -> ET._Element | None:
    if context.root is None:
        return None
    schedules = [el for el in context.root.iter() if _tag(el) == "Schedule"]
    if len(schedules) != 1:
        return None
    return schedules[0]


def _extract_article_schedule_payload_source(
    context: UKAffectingSourceContext,
    effect: UKEffectRecord,
) -> UKSourceExtractionResult:
    article_ref = _article_schedule_payload_ref(str(effect.affecting_provisions or ""))
    if article_ref is None:
        return _NO_SOURCE_EXTRACTION

    article_el = _extract_from_affecting_source_context(context, article_ref)
    if article_el is None:
        return _NO_SOURCE_EXTRACTION

    article_text = _text_content(article_el)
    affecting_prov = str(effect.affecting_provisions or "")
    has_explicit_sch = re.search(r"\bSch(?:edule)?\b", affecting_prov, flags=re.I) is not None
    if not has_explicit_sch and not re.search(r"\bset\s+out\s+in\s+the\s+Schedule\b", article_text, flags=re.I):
        return _NO_SOURCE_EXTRACTION

    schedule_el = _unique_root_schedule_payload(context)
    if schedule_el is None:
        return _NO_SOURCE_EXTRACTION

    evidence = _article_schedule_payload_source_lane_evidence(
        effect=effect,
        context=context,
        article_ref=article_ref,
        article_el=article_el,
        schedule_el=schedule_el,
        article_text=article_text,
    )
    return UKSourceExtractionResult(
        schedule_el,
        (_nest_source_lane_selection_observation(evidence),),
    )


def _has_matching_part_ancestor(
    context: UKAffectingSourceContext,
    el: ET._Element,
    requested_part_label: str,
) -> bool:
    if context.parent_map is None:
        return False
    parent = context.parent_map.get(el)
    while parent is not None:
        tag = _tag(parent).lower()
        if tag == "schedule":
            return False
        if tag == "part":
            part_id = str(parent.get("id") or parent.get("Id") or "")
            if part_id:
                part_tokens = _get_id_sequence(part_id)
                requested_tokens = _sequence_tokens((requested_part_label,))
                for idx, token in enumerate(part_tokens[:-1]):
                    if token == "part" and part_tokens[idx + 1 : idx + 2] == requested_tokens:
                        return True
            return _match_node(parent, "part", requested_part_label)
        parent = context.parent_map.get(parent)
    return False


def _parenthesized_range_source_ref(provision_ref: str) -> tuple[str, str, str] | None:
    match = _PARENTHESIZED_RANGE_SOURCE_REF_RE.match(
        " ".join((provision_ref or "").split()).strip()
    )
    if match is None:
        return None
    parent_ref = match.group("parent").strip()
    start = match.group("start").strip()
    end = match.group("end").strip()
    if not parent_ref or not start or not end:
        return None
    return parent_ref, start, end


def _expand_source_child_label_range(start: str, end: str) -> tuple[str, ...]:
    start_clean = _source_parent_range_label(start)
    end_clean = _source_parent_range_label(end)
    if not start_clean or not end_clean:
        return ()
    if len(start_clean) == 1 and len(end_clean) == 1 and start_clean.isalpha() and end_clean.isalpha():
        if ord(end_clean) < ord(start_clean) or ord(end_clean) - ord(start_clean) > 100:
            return ()
        return tuple(chr(code) for code in range(ord(start_clean), ord(end_clean) + 1))
    if start_clean.isdigit() and end_clean.isdigit():
        start_int = int(start_clean)
        end_int = int(end_clean)
        if end_int < start_int or end_int - start_int > 100:
            return ()
        return tuple(str(value) for value in range(start_int, end_int + 1))
    start_roman = _shared_roman_to_arabic(start_clean)
    end_roman = _shared_roman_to_arabic(end_clean)
    if start_roman is not None and end_roman is not None and end_roman >= start_roman and end_roman - start_roman <= 100:
        return tuple(_shared_arabic_to_roman(value).lower() for value in range(start_roman, end_roman + 1))
    return ()


def _extract_parenthesized_range_source(
    context: UKAffectingSourceContext,
    effect: UKEffectRecord,
) -> UKSourceExtractionResult:
    return _extract_parenthesized_range_source_ref(
        context,
        effect,
        str(effect.affecting_provisions or ""),
    )


def _outdented_child_source_ref(
    context: UKAffectingSourceContext,
    effect: UKEffectRecord,
    provision_ref: str,
) -> UKSourceExtractionResult:
    if context.parent_map is None:
        return _NO_SOURCE_EXTRACTION
    match = re.fullmatch(
        r"\s*s(?:ection)?\.?\s*(?P<section>[0-9]+[A-Za-z]?)"
        r"\s*\(\s*(?P<parent>[0-9]+[A-Za-z]?)\s*\)"
        r"\s*\(\s*(?P<child>[A-Za-z]+)\s*\)\s*",
        provision_ref,
        flags=re.I,
    )
    if match is None:
        return _NO_SOURCE_EXTRACTION
    section_label = match.group("section")
    parent_label = match.group("parent")
    child_label = match.group("child")
    requested_parent_id = f"section-{section_label}-{parent_label}"
    selected_child_id = f"section-{section_label}-{child_label.lower()}"
    requested_parent = context.sequence_map.get(_get_id_sequence(requested_parent_id))
    selected_child = context.sequence_map.get(_get_id_sequence(selected_child_id))
    if requested_parent is None or selected_child is None:
        return _NO_SOURCE_EXTRACTION
    if context.parent_map.get(requested_parent) is not context.parent_map.get(selected_child):
        return _NO_SOURCE_EXTRACTION
    if _clean_num(_direct_structural_num(selected_child)).lower() != child_label.lower():
        return _NO_SOURCE_EXTRACTION
    selected_text = _text_content(selected_child)
    parent_pattern = re.compile(
        rf"\bsubsection\s*\(?\s*{re.escape(parent_label)}\s*\)?",
        flags=re.I,
    )
    if parent_pattern.search(selected_text) is None:
        return _NO_SOURCE_EXTRACTION
    observation = uk_affecting_act_outdented_child_source_selected(
        effect_id=str(effect.effect_id or ""),
        affecting_act_id=str(effect.affecting_act_id or ""),
        affecting_provisions=str(effect.affecting_provisions or ""),
        locator=context.locator,
        authority_layer=context.authority_layer,
        requested_parent_id=requested_parent_id,
        selected_child_id=selected_child_id,
        selected_child_label=_clean_num(_direct_structural_num(selected_child)),
        selected_child_text_preview=_source_preview(selected_text),
        carried_parent_label=parent_label,
    )
    return UKSourceExtractionResult(selected_child, (observation,))


def _extract_parenthesized_range_source_ref(
    context: UKAffectingSourceContext,
    effect: UKEffectRecord,
    provision_ref: str,
) -> UKSourceExtractionResult:
    parsed = _parenthesized_range_source_ref(provision_ref)
    if parsed is None:
        return _NO_SOURCE_EXTRACTION
    parent_ref, start_label, end_label = parsed
    wanted_labels = _expand_source_child_label_range(start_label, end_label)
    if not wanted_labels:
        return _NO_SOURCE_EXTRACTION
    selected: list[ET._Element] = []
    for label in wanted_labels:
        child = _extract_source_ref_with_schedule_part_context(
            context,
            f"{parent_ref}({label})",
        )
        if child is None:
            break
        selected.append(_source_range_child_with_context(context, child))
    if len(selected) != len(wanted_labels):
        parent_el = _extract_source_ref_with_schedule_part_context(context, parent_ref)
        if parent_el is None:
            return _NO_SOURCE_EXTRACTION
        by_label: dict[str, ET._Element] = {}
        for child in parent_el.iter():
            if child is parent_el:
                continue
            if _tag(child) not in {"P1", "P2", "P3", "P4", "P5", "P6", "Section", "Subsection", "Paragraph"}:
                continue
            label = _source_parent_range_label(_direct_structural_num(child))
            if label and label not in by_label:
                by_label[label] = child
        selected = []
        for label in wanted_labels:
            child = by_label.get(label)
            if child is None:
                return _NO_SOURCE_EXTRACTION
            selected.append(child)
    wrapper = ET.Element("SourceRange")
    wrapper.set("rule_id", "uk_affecting_act_parenthesized_range_source_extracted")
    wrapper.set("source_ref", str(effect.affecting_provisions or ""))
    wrapper.set("parent_ref", parent_ref)
    wrapper.set("start_label", wanted_labels[0])
    wrapper.set("end_label", wanted_labels[-1])
    for child in selected:
        wrapper.append(copy.deepcopy(child))
    observation = uk_affecting_act_parenthesized_range_source_extracted(
        effect_id=str(effect.effect_id or ""),
        affecting_act_id=str(effect.affecting_act_id or ""),
        affecting_provisions=str(effect.affecting_provisions or ""),
        locator=context.locator,
        authority_layer=context.authority_layer,
        normalized_parent_ref=parent_ref,
        requested_start_label=wanted_labels[0],
        requested_end_label=wanted_labels[-1],
        extracted_element_ids=[str(child.get("id") or child.get("Id") or "") for child in selected],
    )
    return UKSourceExtractionResult(wrapper, (observation,))


def _schedule_paragraph_ref_parts(ref: str) -> tuple[str, str] | None:
    match = re.match(
        r"^\s*sch(?:edule)?\.?\s+(?P<schedule>[0-9A-Za-z]+)\s+"
        r"para(?:graph)?\.?\s+(?P<paragraph>[0-9A-Za-z]+)\s*$",
        " ".join((ref or "").split()),
        flags=re.I,
    )
    if match is None:
        return None
    schedule = _clean_num(match.group("schedule"))
    paragraph = _clean_num(match.group("paragraph"))
    if not schedule or not paragraph:
        return None
    return schedule, paragraph


def _schedule_ref_label(ref: str) -> str:
    match = re.match(
        r"^\s*sch(?:edule)?\.?\s+(?P<schedule>[0-9A-Za-z]+)\s*$",
        " ".join((ref or "").split()),
        flags=re.I,
    )
    if match is None:
        return ""
    return _clean_num(match.group("schedule"))


def _schedule_table_row_label_key(label: str) -> str:
    return re.sub(r"\s+", "", _clean_num(label))


def _source_part_label_from_element(part_el: ET._Element) -> str:
    number_el = part_el.find(f"./{{{_LEG_NS}}}Number")
    number_text = _text_content(number_el) if number_el is not None else ""
    match = re.search(r"\bpart\s+(?P<label>[0-9A-Za-zIVXLC]+)\b", number_text, flags=re.I)
    if match is not None:
        return _clean_num(match.group("label"))
    part_id = str(part_el.get("id") or part_el.get("Id") or "")
    tokens = _get_id_sequence(part_id)
    for index, token in enumerate(tokens[:-1]):
        if token == "part":
            return _clean_num(tokens[index + 1])
    return ""


def _direct_table_row_cells(row: ET._Element) -> tuple[ET._Element, ...]:
    return tuple(
        child
        for child in list(row)
        if _tag(child).lower() in {"td", "entry", "cell"}
    )


def _synthetic_schedule_table_row_paragraph_source(
    *,
    schedule_label: str,
    part_label: str,
    target_label: str,
    row: ET._Element,
    cells: Sequence[ET._Element],
) -> ET._Element | None:
    if len(cells) < 2:
        return None
    payload_text = " ".join(_text_content(cell) for cell in cells[1:]).strip()
    if not payload_text:
        return None
    p1 = ET.Element(f"{{{_LEG_NS}}}P1")
    p1.set("id", f"schedule-{schedule_label}-paragraph-{target_label}")
    p1.set("source_rule_id", "uk_affecting_act_enacted_schedule_table_row_source_extracted")
    p1.set("source_part_label", part_label)
    p1.set("source_row_text", _text_content(row))
    pnumber = ET.SubElement(p1, f"{{{_LEG_NS}}}Pnumber")
    pnumber.text = target_label
    text = ET.SubElement(p1, f"{{{_LEG_NS}}}Text")
    text.text = payload_text
    return p1


def _extract_enacted_schedule_table_row_source(
    context: UKAffectingSourceContext,
    effect: UKEffectRecord,
) -> UKSourceExtractionResult:
    effect_type = (effect.effect_type or "").strip().lower()
    if effect_type not in {"added", "inserted"}:
        return _NO_SOURCE_EXTRACTION
    target_parts = _schedule_paragraph_ref_parts(str(effect.affected_provisions or ""))
    if target_parts is None:
        return _NO_SOURCE_EXTRACTION
    target_schedule_label, target_paragraph_label = target_parts
    source_schedule_label = _schedule_ref_label(str(effect.affecting_provisions or ""))
    if source_schedule_label != target_schedule_label:
        return _NO_SOURCE_EXTRACTION
    schedule_el = _extract_from_affecting_source_context(context, effect.affecting_provisions)
    if schedule_el is None or _tag(schedule_el) != "Schedule":
        return _NO_SOURCE_EXTRACTION

    matches: list[UKEnactedScheduleTableRowMatch] = []
    for part in schedule_el.iter():
        if _tag(part) != "Part":
            continue
        part_label = _source_part_label_from_element(part)
        if not part_label:
            continue
        for row in part.iter():
            if _tag(row).lower() != "tr":
                continue
            cells = _direct_table_row_cells(row)
            if len(cells) < 2:
                continue
            row_label_text = _text_content(cells[0]).strip().rstrip(".")
            row_label = _schedule_table_row_label_key(row_label_text)
            if row_label == target_paragraph_label:
                matches.append(
                    UKEnactedScheduleTableRowMatch(
                        row=row,
                        cells=cells,
                        part_label=part_label,
                        source_label_text=target_paragraph_label.upper(),
                    )
                )
    if len(matches) != 1:
        return _NO_SOURCE_EXTRACTION

    match = matches[0]
    synthetic = _synthetic_schedule_table_row_paragraph_source(
        schedule_label=target_schedule_label,
        part_label=match.part_label,
        target_label=match.source_label_text,
        row=match.row,
        cells=match.cells,
    )
    if synthetic is None:
        return _NO_SOURCE_EXTRACTION
    evidence = _enacted_schedule_table_row_source_lane_evidence(
        effect=effect,
        context=context,
        target_schedule_label=target_schedule_label,
        match=match,
        target_paragraph_label=target_paragraph_label,
    )
    return UKSourceExtractionResult(
        synthetic,
        (_nest_source_lane_selection_observation(evidence),),
    )


def _extract_from_affecting_source_context_with_observations(
    context: UKAffectingSourceContext,
    effect: UKEffectRecord,
) -> UKSourceExtractionResult:
    # Historical source-chain claims can carry a typed source instruction and
    # a separately cited complete payload (for example s.57 → Sch.6).  Once
    # that carrier exists, extraction follows the declared payload reference;
    # it never re-derives payload ownership from the instruction's surface or
    # from the current consolidation.  Diagnostics still retain the original
    # affecting_provisions witness through the effect object.
    provision_ref = str(
        effect.source_payload_provision or effect.affecting_provisions or ""
    )
    # This citation shape is a deliberate source-language construction, not a
    # generic parenthetical-suffix recovery.  Prefer its typed normalized
    # schedule reference before the broader suffix recognizer so the evidence
    # ledger records the precise ``(1)``-omission rule that supplied the source
    # witness.
    implicit_first_ref = _implicit_first_subparagraph_context_normalized_ref(provision_ref)
    if implicit_first_ref is not None:
        implicit_first_el = _extract_from_affecting_source_context(
            context,
            implicit_first_ref,
        )
        if implicit_first_el is not None:
            observation = uk_affecting_act_implicit_first_subparagraph_context_ignored(
                effect_id=str(effect.effect_id or ""),
                affecting_act_id=str(effect.affecting_act_id or ""),
                affecting_provisions=provision_ref,
                locator=context.locator,
                authority_layer=context.authority_layer,
                normalized_affecting_provisions=implicit_first_ref,
                extracted_element_id=str(
                    implicit_first_el.get("id") or implicit_first_el.get("Id") or ""
                ),
            )
            return UKSourceExtractionResult(implicit_first_el, (observation,))
    suffix_recovery = _parenthesized_source_suffix_recovery(
        context,
        effect,
        provision_ref,
    )
    if suffix_recovery.extracted_element is not None or suffix_recovery.observations:
        return suffix_recovery
    el = _extract_from_affecting_source_context(context, provision_ref)
    if el is not None:
        same_level_component = _same_level_parenthetical_source_component(
            context,
            effect,
            provision_ref=provision_ref,
            greedy_el=el,
        )
        if same_level_component.extracted_element is not None:
            return same_level_component
        compound_parts = _compound_reference_parts(provision_ref)
        if compound_parts is not None:
            first_part, second_part = compound_parts
            unsafe_schedule_part_split = _schedule_part_standalone_split_rejection(
                context=context,
                effect=effect,
                first_part=first_part,
                second_part=second_part,
            )
            if unsafe_schedule_part_split is None:
                first_el = _extract_compound_reference_component(context, first_part)
                second_el = _extract_compound_reference_component(context, second_part)
                second_observations: tuple[dict[str, Any], ...] = ()
                if second_el is None:
                    second_el, second_observations = _extract_parenthesized_range_source_ref(
                        context,
                        effect,
                        second_part,
                    )
                if first_el is not None and _compound_first_instruction_overrides_broad_repeal_part(
                    context,
                    first_el=first_el,
                    second_el=second_el,
                ):
                    return UKSourceExtractionResult(
                        first_el,
                        (
                            _compound_reference_split_observation(
                                context=context,
                                effect=effect,
                                first_part=first_part,
                                second_part=second_part,
                                selected_part="first",
                                split_el=first_el,
                            ),
                        ),
                    )
                if first_el is not None and second_el is None and first_el is not el:
                    # The greedy full citation can land inside a payload while
                    # the second typed component is a broad part/table witness
                    # that has no addressable node.  The exact first component
                    # remains the only source instruction candidate; preserve
                    # the existing compound receipt rather than returning the
                    # anonymous payload descendant.
                    return UKSourceExtractionResult(
                        first_el,
                        (
                            _compound_reference_split_observation(
                                context=context,
                                effect=effect,
                                first_part=first_part,
                                second_part=second_part,
                                selected_part="first",
                                split_el=first_el,
                            ),
                            *second_observations,
                        ),
                    )
                if second_el is not None and second_el is not el:
                    second_el, payload_only_observations = _compound_payload_only_amendment_container(
                        context,
                        effect,
                        second_el,
                    )
                    if second_el is None:
                        return _NO_SOURCE_EXTRACTION
                    payload_descendant_rejection = _block_amendment_payload_descendant_source_rejection(
                        context,
                        effect,
                        second_el,
                    )
                    if payload_descendant_rejection is not None:
                        recovered = _block_amendment_target_source_recovery(
                            context,
                            effect,
                            second_el,
                            payload_descendant_rejection,
                        )
                        if recovered is not None:
                            return recovered
                        return UKSourceExtractionResult(None, (payload_descendant_rejection,))
                    return UKSourceExtractionResult(
                        second_el,
                        (
                            _compound_reference_split_observation(
                                context=context,
                                effect=effect,
                                first_part=first_part,
                                second_part=second_part,
                                selected_part="second",
                                split_el=second_el,
                            ),
                            *second_observations,
                            *payload_only_observations,
                        ),
                    )
        payload_descendant_rejection = _block_amendment_payload_descendant_source_rejection(
            context,
            effect,
            el,
        )
        if payload_descendant_rejection is not None:
            outdented_el, outdented_observations = _outdented_child_source_ref(
                context,
                effect,
                provision_ref,
            )
            if outdented_el is not None:
                return UKSourceExtractionResult(outdented_el, outdented_observations)
            recovered = _block_amendment_target_source_recovery(
                context,
                effect,
                el,
                payload_descendant_rejection,
            )
            if recovered is not None:
                return recovered
            return UKSourceExtractionResult(None, (payload_descendant_rejection,))
        return UKSourceExtractionResult(el, ())

    duplicate_label_recovery = _duplicate_structural_label_sibling_recovery(
        context,
        effect,
        provision_ref,
    )
    if duplicate_label_recovery.extracted_element is not None:
        return duplicate_label_recovery

    range_el, range_observations = _extract_parenthesized_range_source(context, effect)
    if range_el is not None:
        return UKSourceExtractionResult(range_el, range_observations)

    single_schedule_el, single_schedule_observations = (
        _extract_single_unnumbered_schedule_context_source(context, effect)
    )
    if single_schedule_el is not None:
        return UKSourceExtractionResult(single_schedule_el, single_schedule_observations)

    article_schedule_el, article_schedule_observations = _extract_article_schedule_payload_source(context, effect)
    if article_schedule_el is not None:
        return UKSourceExtractionResult(article_schedule_el, article_schedule_observations)

    normalized = _schedule_part_context_normalized_ref(provision_ref)
    if normalized is not None:
        requested_part_label, normalized_ref = normalized
        normalized_el = _extract_from_affecting_source_context(context, normalized_ref)
        if normalized_el is None or not _has_matching_part_ancestor(
            context,
            normalized_el,
            requested_part_label,
        ):
            return UKSourceExtractionResult(None, ())

        observation = uk_affecting_act_nonaddressable_schedule_part_context_ignored(
            effect_id=str(effect.effect_id or ""),
            affecting_act_id=str(effect.affecting_act_id or ""),
            affecting_provisions=provision_ref,
            locator=context.locator,
            authority_layer=context.authority_layer,
            requested_part_label=requested_part_label,
            normalized_affecting_provisions=normalized_ref,
            extracted_element_id=str(normalized_el.get("id") or normalized_el.get("Id") or ""),
        )
        return UKSourceExtractionResult(normalized_el, (observation,))

    compound_parts = _compound_reference_parts(provision_ref)
    if compound_parts is not None:
        first_part, second_part = compound_parts
        schedule_part_rejection = _schedule_part_standalone_split_rejection(
            context=context,
            effect=effect,
            first_part=first_part,
            second_part=second_part,
        )
        if schedule_part_rejection is not None:
            return UKSourceExtractionResult(None, (schedule_part_rejection,))
        split_el = None
        split_selected_part = ""
        split_observations: tuple[dict[str, Any], ...] = ()
        first_el = _extract_compound_reference_component(context, first_part) if first_part else None
        if second_part:
            split_el = _extract_compound_reference_component(context, second_part)
            if split_el is not None:
                split_selected_part = "second"
            else:
                split_el, split_observations = _extract_parenthesized_range_source_ref(
                    context,
                    effect,
                    second_part,
                )
                if split_el is not None:
                    split_selected_part = "second"

        if _compound_first_instruction_overrides_broad_repeal_part(
            context,
            first_el=first_el,
            second_el=split_el,
        ):
            split_el = first_el
            split_selected_part = "first"
            split_observations = ()

        if split_el is None and first_el is not None:
            split_el = first_el
            if split_el is not None:
                split_selected_part = "first"

        if split_el is not None:
            split_el, payload_only_observations = _compound_payload_only_amendment_container(
                context,
                effect,
                split_el,
            )
            if split_el is None:
                return _NO_SOURCE_EXTRACTION
            payload_descendant_rejection = _block_amendment_payload_descendant_source_rejection(
                context,
                effect,
                split_el,
            )
            if payload_descendant_rejection is not None:
                recovered = _block_amendment_target_source_recovery(
                    context,
                    effect,
                    split_el,
                    payload_descendant_rejection,
                )
                if recovered is not None:
                    return recovered
                return UKSourceExtractionResult(None, (payload_descendant_rejection,))
            observation = _compound_reference_split_observation(
                context=context,
                effect=effect,
                first_part=first_part,
                second_part=second_part,
                selected_part=split_selected_part,
                split_el=split_el,
            )
            return UKSourceExtractionResult(
                split_el,
                (observation, *split_observations, *payload_only_observations),
            )

    implicit_first_ref = _implicit_first_subparagraph_context_normalized_ref(provision_ref)
    if implicit_first_ref is not None:
        implicit_first_el = _extract_from_affecting_source_context(context, implicit_first_ref)
        if implicit_first_el is not None:
            observation = uk_affecting_act_implicit_first_subparagraph_context_ignored(
                effect_id=str(effect.effect_id or ""),
                affecting_act_id=str(effect.affecting_act_id or ""),
                affecting_provisions=provision_ref,
                locator=context.locator,
                authority_layer=context.authority_layer,
                normalized_affecting_provisions=implicit_first_ref,
                extracted_element_id=str(
                    implicit_first_el.get("id") or implicit_first_el.get("Id") or ""
                ),
            )
            return UKSourceExtractionResult(implicit_first_el, (observation,))

    return UKSourceExtractionResult(None, ())


def _extracted_element_text(el: ET._Element | None) -> str:
    return _text_content(el) if el is not None else ""


def _preview_source_text(text: str, *, limit: int = 160) -> str:
    return _source_preview(text, limit=limit)


def _looks_like_non_substantive_shell_text(text: str) -> bool:
    normalized = " ".join((text or "").split()).strip()
    if not normalized:
        return False
    normalized = _NON_SUBSTANTIVE_SHELL_LABEL_RE.sub("", normalized)
    if _ASCII_LETTER_RE.search(normalized):
        return False
    return normalized.count(".") >= 4


def _looks_like_non_substantive_shell_element(
    el: ET._Element | None,
    *,
    surface_text: str | None = None,
) -> bool:
    if el is None:
        return False
    if _tag(el) == "SourceRange":
        children = list(el)
        return bool(children) and all(
            _looks_like_non_substantive_shell_text(_text_content(child))
            for child in children
        )
    # Current UK XML occasionally carries a provision shell whose only
    # surviving text is its structural label (for example ``181``).  The
    # dotted TOC-shell detector above deliberately does not classify a bare
    # label, but treating that label as operative source would make the
    # source-first lane compile a payload-free fragment while the enacted XML
    # still contains the actual amendatory instruction.  Keep this recovery
    # narrow: only a numbered structural element whose complete surface is
    # exactly its own structural number is eligible for the enacted-source
    # lane; a heading/body containing any additional text remains untouched.
    if _tag(el) in {
        "P1",
        "P2",
        "P3",
        "P4",
        "P5",
        "P6",
        "P7",
        "P8",
        "P9",
        "P10",
        "P11",
        "P12",
    }:
        normalized = " ".join(
            (surface_text if surface_text is not None else _extracted_element_text(el)).split()
        ).strip()
        structural_num = " ".join(_direct_structural_num(el).split()).strip()
        if normalized and structural_num and normalized == structural_num:
            return True
    return _looks_like_non_substantive_shell_text(
        surface_text if surface_text is not None else _extracted_element_text(el)
    )


def _looks_like_specified_provisions_editorial_gap_text(text: str) -> bool:
    normalized = " ".join((text or "").split()).lower()
    return (
        "specified provisions of the following enactments" in normalized
        and "substitute" in normalized
        and ". . . ." in normalized
    )


def _looks_like_editorial_ellipsis_gap(text: str) -> bool:
    """Return true for a substantive source fragment containing dot gaps."""
    normalized = " ".join((text or "").split())
    return ". . ." in normalized or "..." in normalized


def _specified_provisions_editorial_gap_is_filled_by_enacted(
    *,
    current_el: ET._Element | None,
    enacted_el: ET._Element | None,
) -> bool:
    if current_el is None or enacted_el is None:
        return False
    if not _looks_like_specified_provisions_editorial_gap_text(
        _extracted_element_text(current_el),
    ):
        return False
    enacted_text = " ".join(_extracted_element_text(enacted_el).split())
    return bool(enacted_text) and ". . . ." not in enacted_text


def _current_placement_enacted_source_lane_evidence(
    *,
    effect: UKEffectRecord,
    act_id: str,
    current_context: UKAffectingSourceContext,
    enacted_context: UKAffectingSourceContext,
    current_el: ET._Element | None,
    enacted_text: str,
) -> SourceLaneSelectionEvidence:
    return uk_affecting_act_current_placement_enacted_source_selected(
        effect_id=str(effect.effect_id or ""),
        affecting_act_id=act_id,
        affecting_provisions=str(effect.affecting_provisions or ""),
        current_locator=current_context.locator,
        enacted_locator=enacted_context.locator,
        current_source_size=current_context.source_size,
        enacted_source_size=enacted_context.source_size,
        current_text_preview=_preview_source_text(_extracted_element_text(current_el)),
        enacted_text_preview=_preview_source_text(enacted_text),
    )


def _current_embedded_table_gap_enacted_source_lane_evidence(
    *,
    effect: UKEffectRecord,
    act_id: str,
    current_context: UKAffectingSourceContext,
    enacted_context: UKAffectingSourceContext,
    current_text: str,
    enacted_text: str,
    current_table_count: int,
    enacted_table_count: int,
) -> SourceLaneSelectionEvidence:
    return uk_affecting_act_current_embedded_table_gap_enacted_source_selected(
        effect_id=str(effect.effect_id or ""),
        affecting_act_id=act_id,
        affecting_provisions=str(effect.affecting_provisions or ""),
        current_locator=current_context.locator,
        enacted_locator=enacted_context.locator,
        current_source_size=current_context.source_size,
        enacted_source_size=enacted_context.source_size,
        current_text_preview=_preview_source_text(current_text),
        enacted_text_preview=_preview_source_text(enacted_text),
        current_table_count=current_table_count,
        enacted_table_count=enacted_table_count,
    )


def _current_nonoperative_enacted_source_lane_evidence(
    *,
    effect: UKEffectRecord,
    act_id: str,
    current_context: UKAffectingSourceContext,
    enacted_context: UKAffectingSourceContext,
    current_text: str,
    enacted_text: str,
    trigger: str,
) -> SourceLaneSelectionEvidence:
    return uk_affecting_act_current_nonoperative_enacted_source_selected(
        effect_id=str(effect.effect_id or ""),
        affecting_act_id=act_id,
        affecting_provisions=str(effect.affecting_provisions or ""),
        current_locator=current_context.locator,
        enacted_locator=enacted_context.locator,
        current_source_size=current_context.source_size,
        enacted_source_size=enacted_context.source_size,
        current_text_preview=_preview_source_text(current_text),
        enacted_text_preview=_preview_source_text(enacted_text),
        trigger=trigger,
    )


def _missing_current_enacted_source_lane_evidence(
    *,
    effect: UKEffectRecord,
    act_id: str,
    current_context: UKAffectingSourceContext,
    enacted_context: UKAffectingSourceContext,
    enacted_text: str,
) -> SourceLaneSelectionEvidence:
    return uk_affecting_act_missing_current_enacted_source_selected(
        effect_id=str(effect.effect_id or ""),
        affecting_act_id=act_id,
        affecting_provisions=str(effect.affecting_provisions or ""),
        current_locator=current_context.locator,
        enacted_locator=enacted_context.locator,
        current_source_size=current_context.source_size,
        enacted_source_size=enacted_context.source_size,
        enacted_text_preview=_preview_source_text(enacted_text),
    )


def _current_editorial_gap_enacted_source_lane_evidence(
    *,
    effect: UKEffectRecord,
    act_id: str,
    current_context: UKAffectingSourceContext,
    enacted_context: UKAffectingSourceContext,
    current_text: str,
    enacted_text: str,
) -> SourceLaneSelectionEvidence:
    return uk_affecting_act_current_editorial_gap_enacted_source_selected(
        effect_id=str(effect.effect_id or ""),
        affecting_act_id=act_id,
        affecting_provisions=str(effect.affecting_provisions or ""),
        current_locator=current_context.locator,
        enacted_locator=enacted_context.locator,
        current_source_size=current_context.source_size,
        enacted_source_size=enacted_context.source_size,
        current_text_preview=_preview_source_text(current_text),
        enacted_text_preview=_preview_source_text(enacted_text),
    )


def _current_shell_enacted_source_lane_evidence(
    *,
    effect: UKEffectRecord,
    act_id: str,
    current_context: UKAffectingSourceContext,
    enacted_context: UKAffectingSourceContext,
    current_text: str,
    enacted_text: str,
) -> SourceLaneSelectionEvidence:
    return uk_affecting_act_current_shell_enacted_source_selected(
        effect_id=str(effect.effect_id or ""),
        affecting_act_id=act_id,
        affecting_provisions=str(effect.affecting_provisions or ""),
        current_locator=current_context.locator,
        enacted_locator=enacted_context.locator,
        current_source_size=current_context.source_size,
        enacted_source_size=enacted_context.source_size,
        current_text_preview=_preview_source_text(current_text),
        enacted_text_preview=_preview_source_text(enacted_text),
    )


def _select_enacted_source_for_current_shell(
    *,
    effect: UKEffectRecord,
    archive: Any,
    current_context: UKAffectingSourceContext,
    current_el: ET._Element | None,
    enacted_context_cache: dict[str, UKAffectingSourceContext],
    enacted_xml_loader: Callable[[str, Any], bytes | None] = get_affecting_act_enacted_xml_from_archive,
) -> UKSelectedAffectingSource:
    current_missing = current_el is None
    # The selector needs the current extracted text for several independent
    # prefilters below.  Compute it once and pass the same immutable surface
    # witness to the shell detector; this removes repeated lxml ``itertext``
    # walks without changing any predicate or source-lane decision.
    current_text = _extracted_element_text(current_el)
    current_shell = _looks_like_non_substantive_shell_element(
        current_el,
        surface_text=current_text,
    )
    current_editorial_gap_candidate = _looks_like_specified_provisions_editorial_gap_text(
        current_text,
    )
    current_shared_placement_candidate = (
        current_el is not None
        and _uk_effect_type_action(str(effect.effect_type or "")) == "insert"
        and parse_uk_shared_block_amendment_placement(_text_content(current_el))
        is not None
    )
    current_embedded_table_gap_candidate = _looks_like_current_embedded_table_gap(
        current_el=current_el,
        effect=effect,
        surface_text=current_text,
    )
    normalized_effect_type = " ".join(
        str(effect.effect_type or "").strip().lower().split()
    )
    source_lane_action = _uk_effect_type_action(normalized_effect_type)
    if source_lane_action is None and "renumber" in normalized_effect_type:
        source_lane_action = "replace"
    current_nonoperative_candidate = (
        current_el is not None
        and not current_shell
        and not current_missing
        and not _is_uk_word_level_effect_type(str(effect.effect_type or ""))
        and source_lane_action in {"insert", "replace", "repeal"}
        and (
            not _looks_like_operative_source_component(current_text)
            or _looks_like_editorial_ellipsis_gap(current_text)
        )
    )
    retained_quote = retained_article_paragraph(effect, current_el) is not None
    if (
        not current_missing
        and not current_shell
        and not current_editorial_gap_candidate
        and not current_shared_placement_candidate
        and not current_embedded_table_gap_candidate
        and not current_nonoperative_candidate
        and not retained_quote
    ):
        return UKSelectedAffectingSource(current_context, current_el, ())

    act_id = str(effect.affecting_act_id or "")
    if not act_id:
        return UKSelectedAffectingSource(current_context, current_el, ())
    if act_id in enacted_context_cache:
        enacted_context = enacted_context_cache[act_id]
    else:
        enacted_locator = f"{_LEG_BASE}/{act_id}/enacted/data.xml"
        enacted_context, _parse_error = _build_affecting_source_context(
            xml_bytes=enacted_xml_loader(act_id, archive),
            locator=enacted_locator,
            authority_layer="AFFECTING_ACT_ENACTED_TEXT",
            provision_extractor=current_context.provision_extractor,
        )
        enacted_context_cache[act_id] = enacted_context

    schedule_row_el, schedule_row_observations = _extract_enacted_schedule_table_row_source(
        enacted_context,
        effect,
    )
    if schedule_row_el is not None:
        return UKSelectedAffectingSource(
            enacted_context,
            schedule_row_el,
            schedule_row_observations,
        )
    if (
        current_missing
        and _schedule_paragraph_ref_parts(str(effect.affected_provisions or "")) is not None
        and _schedule_ref_label(str(effect.affecting_provisions or ""))
    ):
        return UKSelectedAffectingSource(current_context, current_el, ())

    provision_ref = str(effect.affecting_provisions or "")
    enacted_source_observations: tuple[dict[str, Any], ...] = ()
    if (
        _compound_reference_parts(provision_ref) is not None
        or _parenthesized_range_source_ref(provision_ref) is not None
        or current_shared_placement_candidate
    ):
        enacted_el, enacted_source_observations = (
            _extract_from_affecting_source_context_with_observations(
                enacted_context,
                effect,
            )
        )
    else:
        enacted_el = _extract_from_affecting_source_context(
            enacted_context,
            effect.affecting_provisions,
        )
    enacted_payload_descendant_rejection = _block_amendment_payload_descendant_source_rejection(
        enacted_context,
        effect,
        enacted_el,
    )
    if enacted_payload_descendant_rejection is not None:
        return UKSelectedAffectingSource(
            current_context,
            current_el,
            (enacted_payload_descendant_rejection,),
        )
    narrowed_enacted = _single_amendment_child_source(enacted_context, effect, enacted_el)
    enacted_el = narrowed_enacted.extracted_element
    enacted_source_observations = (
        *enacted_source_observations,
        *narrowed_enacted.observations,
    )
    enacted_text = _extracted_element_text(enacted_el)
    if enacted_el is None or _looks_like_non_substantive_shell_element(
        enacted_el,
        surface_text=enacted_text,
    ):
        return UKSelectedAffectingSource(current_context, current_el, ())

    if retained_quote:
        bound = read_retained_article_substitution(
            effect, enacted_el, enacted_context.root, enacted_context.authority_layer,
        )
        if not isinstance(bound, RetainedArticleSubstitution):
            return UKSelectedAffectingSource(current_context, current_el, ())
        evidence = SourceLaneSelectionEvidence(
            rule_id="uk_retained_article_enacted_source_selected",
            phase="acquisition",
            reason="The archived enacted provision supplies the operative instruction and its quoted paragraph.",
            selected_lane="enacted_xml",
            selected_locator=enacted_context.locator,
            blocking=False,
            attempts=(
                SourceLaneAttempt(lane="current_xml", locator=current_context.locator, lane_attempt_status="current_manifestation"),
                SourceLaneAttempt(lane="enacted_xml", locator=enacted_context.locator, lane_attempt_status="selected"),
            ),
            detail={"effect_id": effect.effect_id, "operative_provision": bound.operative_provision},
        )
        return UKSelectedAffectingSource(
            enacted_context, enacted_el,
            (_nest_source_lane_selection_observation(evidence), *enacted_source_observations),
        )
    if current_shared_placement_candidate:
        enacted_payload_selection = shared_block_amendment_payload_for_placement(
            enacted_context,
            effect,
            enacted_el,
        )
        if enacted_payload_selection.payload_element is None:
            # The enacted lane is only a candidate until the exact payload
            # geometry is proven.  Preserve the current source rather than
            # promoting a merely similar placement instruction.
            return UKSelectedAffectingSource(current_context, current_el, ())
        evidence = _current_placement_enacted_source_lane_evidence(
            effect=effect,
            act_id=act_id,
            current_context=current_context,
            enacted_context=enacted_context,
            current_el=current_el,
            enacted_text=enacted_text,
        )
        return UKSelectedAffectingSource(
            enacted_context,
            enacted_el,
            (
                _nest_source_lane_selection_observation(evidence),
                *enacted_source_observations,
            ),
        )

    enacted_table_count = _source_following_table_owner_count(enacted_el)
    current_table_count = _source_following_table_owner_count(current_el)
    if current_embedded_table_gap_candidate and enacted_table_count > 0:
        evidence = _current_embedded_table_gap_enacted_source_lane_evidence(
            effect=effect,
            act_id=act_id,
            current_context=current_context,
            enacted_context=enacted_context,
            current_text=current_text,
            enacted_text=enacted_text,
            current_table_count=current_table_count,
            enacted_table_count=enacted_table_count,
        )
        return UKSelectedAffectingSource(
            enacted_context,
            enacted_el,
            (
                _nest_source_lane_selection_observation(evidence),
                *enacted_source_observations,
            ),
        )

    if current_nonoperative_candidate:
        enacted_has_operative_source = _looks_like_operative_source_component(enacted_text)
        enacted_has_no_ellipsis_gap = not _looks_like_editorial_ellipsis_gap(enacted_text)
        if not enacted_has_operative_source or not enacted_has_no_ellipsis_gap:
            return UKSelectedAffectingSource(current_context, current_el, ())
        trigger = (
            "current_editorial_ellipsis_gap"
            if _looks_like_editorial_ellipsis_gap(current_text)
            else "current_nonoperative_consolidated_text"
        )
        evidence = _current_nonoperative_enacted_source_lane_evidence(
            effect=effect,
            act_id=act_id,
            current_context=current_context,
            enacted_context=enacted_context,
            current_text=current_text,
            enacted_text=enacted_text,
            trigger=trigger,
        )
        return UKSelectedAffectingSource(
            enacted_context,
            enacted_el,
            (
                _nest_source_lane_selection_observation(evidence),
                *enacted_source_observations,
            ),
        )

    current_editorial_gap = _specified_provisions_editorial_gap_is_filled_by_enacted(
        current_el=current_el,
        enacted_el=enacted_el,
    )
    if (
        current_editorial_gap_candidate
        and not current_editorial_gap
        and not current_missing
        and not current_shell
    ):
        return UKSelectedAffectingSource(current_context, current_el, ())
    if current_missing:
        evidence = _missing_current_enacted_source_lane_evidence(
            effect=effect,
            act_id=act_id,
            current_context=current_context,
            enacted_context=enacted_context,
            enacted_text=enacted_text,
        )
    elif current_editorial_gap:
        current_text = _extracted_element_text(current_el)
        evidence = _current_editorial_gap_enacted_source_lane_evidence(
            effect=effect,
            act_id=act_id,
            current_context=current_context,
            enacted_context=enacted_context,
            current_text=current_text,
            enacted_text=enacted_text,
        )
    else:
        current_text = _extracted_element_text(current_el)
        evidence = _current_shell_enacted_source_lane_evidence(
            effect=effect,
            act_id=act_id,
            current_context=current_context,
            enacted_context=enacted_context,
            current_text=current_text,
            enacted_text=enacted_text,
        )
    return UKSelectedAffectingSource(
        enacted_context,
        enacted_el,
        (
            _nest_source_lane_selection_observation(evidence),
            *enacted_source_observations,
        ),
    )
