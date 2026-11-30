"""Estonia (Riigi Teataja) frontend for LawVM.

Three entry points:

  parse_ee_statute(xml_bytes, statute_id) -> IRStatute
      Parse a tyviseadus (base act) XML document into the canonical IRStatute
      with a properly typed IRNode body tree.

  parse_ee_amendment_ops(xml_bytes, source_id) -> List[LegalOperation]
      Parse a muutmisseadus (amendment act) XML document, extracting each
      numbered amendment operation and mapping it to a LegalOperation with
      a LegalAddress target.

  apply_ee_ops(statute, ops) -> IRStatute
      Apply a list of LegalOperations to an IRStatute, producing an updated
      IRStatute. Used for ops-first replay; compare against ingest_consolidated()
      result via verify_consistency() to find legal divergences.

Both parse functions emit target types (IRNode, LegalAddress, LegalOperation)
directly — no intermediate jurisdiction-specific types.

XML schemas:
  tyviseadus_1_10.02.2010   — base acts
  muutmisseadus_1_10.02.2010 — amendment acts

Data source:
  https://www.riigiteataja.ee/akt/<id>.xml
  (No auth; Cloudflare present — use a realistic User-Agent)

See also: docs/estonia-pilot.md for full recon.
"""

# Diagnostic/migration apply lane: materializes for corpus work but does not
# make a reliance-grade legal-state mutation claim while phase-local admission
# remains in observe mode.
from lawvm.core.regex_safety import compile_classifier_regex
EE_APPLY_RELIANCE_NONCLAIM = "ee_apply.apply.nonclaim.not_reliance_grade_legal_state_mutation.v1"


import html as _html
import re
from collections import Counter
from dataclasses import dataclass, replace
from datetime import date
from functools import lru_cache
from itertools import groupby, pairwise
from types import MappingProxyType
from typing import TYPE_CHECKING, Any, ClassVar, Literal, cast
from collections.abc import Callable, Iterator, Mapping, Sequence
import xml.etree.ElementTree as ET
from lxml import etree

if TYPE_CHECKING:
    XmlElement = ET.Element[str]
else:
    XmlElement = ET.Element

from lawvm.core.ir import (
    TextPatchKindEnum,
    StructuralAction,
    IRNode,
    IRStatute,
    LegalAddress,
    LegalOperation,
    OperationOccurrenceDerivation,
    OperationSource,
    TargetVersionDependency,
    TextPatchSpec,
    TextSelector,
)
from lawvm.core.diagnostic_records import diagnostic_detail, QuirksDisposition
from lawvm.core.filter_result import (
    FilterConservationReport,
    FilterResult,
    RejectedItem,
    assert_filter_conservation_report_matches_result,
    assert_filter_result_conservation,
)
from lawvm.core.mutation_boundary import TreePath
from lawvm.core.mutation_events import DeclaredMutationAllowance
from lawvm.core.semantic_types import (
    IRNodeKind,
    is_text_patch_replace,
    legacy_text_action_value,
    structural_action_from_str,
)
from lawvm.core.statute_facets import is_statute_title_address, replace_statute_title
from lawvm.core.totalization import (
    FailureClass,
    NoopIdempotent,
    Reject,
)
from lawvm.estonia.totalization_table import EE_TOTALIZATION_TABLE
from lawvm.estonia.label_algebra import EE_LABEL_ALGEBRA, ee_label_sort_key
from lawvm.replay_adjudication import CompileAdjudication
from lawvm.core import tree_ops
from lawvm.core.apply_seam import (
    AppliedOp,
    ApplyProfile,
    MaterializeResult,
    OpAcceptance,
    apply_op,
    default_phase_local_admission,
)
from lawvm.core.execution_authorization import AssessmentVerdict, ExecutionAuthorization
from lawvm.core.occupancy import OccupancyClass
from lawvm.core.phase_result import Finding
from lawvm.core.write_receipt import WriteReceipt
from lawvm.estonia.ee_write_receipts import emit_ee_op_receipt
from lawvm.estonia.act_identity_registry import lookup_ee_act_identity
from lawvm.core.op_ordering import order_ops
from lawvm.core.operation_calculus import project_operation_identity
from lawvm.estonia.ordering import ee_ordering_profile
from lawvm.estonia.peg import (
    _EE_DASH_CLASS,
    _EE_SUPERSCRIPT_DIGIT_TRANSLATION,
    _expand_ee_numeric_list,
    _instruction_preamble,
    _normalize_num,
    _attribute_generic_structural_ops,
    _ee_exception_gate_residual,
    _ee_instruction_surface,
    _ee_mask_quoted_spans,
    _ee_parse_residual_op,
    _ee_wording_anchor_residual,
    _extract_clause_local_effective_date,
    _extract_multiple_explicit_targets,
    _normalize_ee_parse_text,
    _parse_complete_ee_label_list,
    extract_ee_ops,
    mint_ee_source_anchors,
    parse_html_op_items,
    reset_ee_raw_source_context,
    set_ee_raw_source_context,
)
from lawvm.estonia.ee_instruction_waist import make_text_rewrite_witness
from lawvm.estonia.ee_instruction_waist import read_item_selection_meta
from lawvm.estonia.ee_instruction_waist import read_payload_rewrite_meta
from lawvm.estonia.ee_instruction_waist import to_ee_parsed_instructions
from lawvm.estonia.exact_replace import (
    EEExactSectionBinding,
    elaborate_ee_exact_section_replace,
)
from lawvm.estonia.target_resolution import (
    _ee_published_regulation_day,
    _has_unclosed_payload_quote_after_formula,
    _is_printed_journal_citation,
    collect_embedded_target_sections as _tr_collect_embedded_target_sections,
    direct_target_clause_matches_registry as _tr_direct_target_clause_matches_registry,
    ee_check_published_regulation_chapeau,
    ee_complete_genitive_regulation_citation,
    ee_html_work_fragments,
    ee_published_single_work_title,
    ee_single_work_fragment,
    ee_source_work_names_target,
    extract_intro_statute_fragment as _tr_extract_intro_statute_fragment,
    filter_direct_target_clause_op_texts as _tr_filter_direct_target_clause_op_texts,
    is_omnibus_amendment as _tr_is_omnibus_amendment,
    _is_out_of_body_appendix_or_note_clause as _tr_is_out_of_body_appendix_or_note_clause,
    is_specific_direct_target_fragment as _tr_is_specific_direct_target_fragment,
    old_format_collect_all_ops as _tr_old_format_collect_all_ops,
    old_format_collect_nested_direct_target_ops as _tr_old_format_collect_nested_direct_target_ops,
    old_format_section_matches_target as _tr_old_format_section_matches_target,
    old_format_split_sections as _tr_old_format_split_sections,
    old_format_has_section_ref as _tr_old_format_has_section_ref,
    old_format_lower_op_texts as _tr_old_format_lower_op_texts,
    old_format_section_from_header_text as _tr_old_format_section_from_header_text,
    old_format_section_from_ops as _tr_old_format_section_from_ops,
    new_format_collect_all_ops as _tr_new_format_collect_all_ops,
    new_format_collect_op_texts as _tr_new_format_collect_op_texts,
    numeric_measure_markers_compatible as _tr_numeric_measure_markers_compatible,
    new_format_lower_op_texts as _tr_new_format_lower_op_texts,
    prepare_new_format_gate_flags as _tr_prepare_new_format_gate_flags,
    paragrahv_to_act_id as _tr_paragrahv_to_act_id,
    prepare_new_format_paragraph_context as _tr_prepare_new_format_paragraph_context,
    looks_like_self_referential_amendment_act_para as _tr_looks_like_self_referential_amendment_act_para,
    matches_target_statute_header as _tr_matches_target_statute_header,
    parse_constitutional_review_ops as _tr_parse_constitutional_review_ops,
    parse_preambul_single_target_ops as _tr_parse_preambul_single_target_ops,
    para_contains_direct_target_clause as _tr_para_contains_direct_target_clause,
    should_admit_new_format_paragraph as _tr_should_admit_new_format_paragraph,
    split_plaintext_numbered_op_texts as _tr_split_plaintext_numbered_op_texts,
    split_old_format_wrapper_blocks as _tr_split_old_format_wrapper_blocks,
    strict_title_match_para as _tr_strict_title_match_para,
    title_matches_para as _tr_title_matches_para,
)
from lawvm.estonia.rt_xml import normalize_aktviide
from lawvm.estonia.text_morphology import (
    _EE_ARUANDED_ARUANNE_FORMS_RULE,
    _ee_normalize_text_replace_surface,
    _ee_phrase_forms,
    _ee_text_replace_variants,
    case_preserved_replacement as _tm_case_preserved_replacement,
    insert_sentence_after as _tm_insert_sentence_after,
    insert_sentence_before as _tm_insert_sentence_before,
    replace_first_sentence as _tm_replace_first_sentence,
    replace_case_preserving as _tm_replace_case_preserving,
    replace_sentence as _tm_replace_sentence,
    replace_sentence_span as _tm_replace_sentence_span,
    sentence_index_from_notes as _tm_sentence_index_from_notes,
    sentence_indexes_from_notes as _tm_sentence_indexes_from_notes,
    surface_pattern as _tm_surface_pattern,
    split_ee_sentences as _tm_split_ee_sentences,
    wrap_word_boundaries as _tm_wrap_word_boundaries,
)

# Parse lane (XML / IR document -> IRStatute) lives in grafter_parse; re-imported
# here verbatim so the public `from lawvm.estonia.grafter import X` surface is
# unchanged after the packaging split.
from lawvm.estonia.grafter_parse import (  # noqa: F401
    published_regulation_item_parent,
    NS_BASE,
    _EE_DROP_LOIKE_TEKST_PLACEHOLDER_RULE,
    _EE_DROP_ORPHAN_APPENDIX_MARKER_RULE,
    _EE_DROP_REPEALED_RANGE_RESIDUE_RULE,
    _EE_HEADING_ORDINAL_RE,
    _EE_HTML_PARAGRAPH_NUMBERED_ITEMS_RULE,
    _EE_HTML_TABLE_NUMBERED_ITEMS_RULE,
    _EE_HTML_TABLE_TEXT_RULE,
    _EE_INLINE_ITEM_PARENTHESES_MARKER_GUARD_RULE,
    _EE_ITEM_LABEL_RE,
    _EE_ITEM_START_PATTERN,
    _EE_RT_INLINE_CHANGE_NOTE_RE,
    _EE_SECTION_LEVEL_INTRO_TO_FIRST_SUBSECTION_RULE,
    _EE_SECTION_LEVEL_REAVAHETUS_ITEMS_TO_FIRST_SUBSECTION_RULE,
    _EE_SINGLETON_EMPTY_SECTION_LABEL_RULE,
    _EE_SPACED_SUPERSCRIPT_SUBSECTION_MARKER_RULE,
    _EE_UNLABELED_LOIGE_CONTINUATION_RULE,
    _INLINE_TAGS,
    _RANGE_LABEL_RE,
    _appendix_html_payload_text,
    _attach_unlabeled_loige_continuation,
    _build_phantom_set,
    _canonicalize_singleton_empty_section_label,
    _collect_text,
    _detect_ns,
    _element_has_kehtetu_marker,
    _element_text_with_bold_section_boundaries,
    _expand_range_sections,
    _extract_appendix_marker,
    _extract_heading_ordinal_label,
    _extract_html_table_item_children,
    _extract_numbered_html_paragraph_item_children,
    _extract_numbered_html_table_row_items,
    _extract_reavahetus_intro_text,
    _extract_reavahetus_items,
    _extract_superscript_label,
    _find,
    _html_fragment_plain_text,
    _html_to_plain_text,
    _is_repealed_range_residue_text,
    _leading_appendix_marker,
    _loige_has_explicit_label,
    _looks_like_reavahetus_item_tail,
    _normalize_ee_statute_surface_text,
    _ns,
    _paragrahv_to_act_id,
    _parse_chapter,
    _parse_division,
    _parse_inline_item_children,
    _parse_inline_subsection_payload_nodes,
    _parse_item,
    _parse_section,
    _parse_subsection,
    _parse_subsection_item_payload,
    _parse_subsection_nodes,
    _section_html_table_text,
    _section_level_sisutekst_text,
    _sisuTekst_text,
    _sisuTekst_text_with_appendix_markers,
    _strip_rt_editorial_parentheticals,
    _strip_rt_inline_change_note,
    _subsection_uses_appendix_html,
    _tavatekst_text,
    _text,
    _title_text,
    _try_parse_int,
    parse_ee_statute,
)

_EE_REPEATED_SECTION_HEADING_BODY_RULE = "ee_repeated_section_heading_body_split"
_EE_CROSS_ACT_TRANSITIONAL_SECTION_REPEAL_RULE = "ee_cross_act_transitional_section_repeal"
_EE_CROSS_ACT_TRANSITIONAL_REPEAL_UNLOWERED_RULE = "ee_cross_act_transitional_repeal_unlowered"

# ---------------------------------------------------------------------------
# Context-inheritance helpers for amendment item loops
# ---------------------------------------------------------------------------


def _to_structural_action(action: str | StructuralAction) -> StructuralAction:
    """Map action to StructuralAction, preserving text-level variants.

    Fail-loud: an action string naming no ``StructuralAction`` member raises
    ``ValueError`` rather than silently collapsing to ``META``. Delegates to the
    shared jurisdiction-neutral codec.
    """
    return structural_action_from_str(action, on_unknown="raise")




def _rewrite_item_terminal(text: str, terminal: str) -> str:
    """Rewrite a terminal ';' or '.' on an item text when list shape changes."""
    stripped = (text or "").rstrip()
    if not stripped:
        return text
    if re.search(r"\b(?:ja|või)$", stripped):
        return stripped
    if stripped.endswith((".", ";")):
        return stripped[:-1] + terminal
    if stripped.endswith(":"):
        return stripped
    return stripped + terminal


def _item_terminal_for_position(children: list[IRNode], item_index: int) -> str:
    """Return the RT-style terminal for a nonempty item at ``item_index``."""
    later_items = [child for child in children[item_index + 1 :] if child.kind == IRNodeKind.ITEM]
    if not later_items:
        return "."
    if any(bool((child.text or "").strip()) for child in later_items):
        return ";"
    # RT tends to finalize the last surviving live item when only a short
    # repeal-tail of empty placeholder items remains, but preserves the
    # semicolon for longer editorial placeholder runs.
    return ";" if len(later_items) > 2 else "."


def _normalize_item_list_terminals(children: list[IRNode]) -> list[IRNode]:
    """Normalize item terminals against the structural tail of the item list."""
    if not any(child.kind == IRNodeKind.ITEM for child in children):
        return children

    normalized: list[IRNode] = []
    for idx, child in enumerate(children):
        if child.kind != IRNodeKind.ITEM or not child.text:
            normalized.append(child)
            continue
        terminal = _item_terminal_for_position(children, idx)
        new_text = _rewrite_item_terminal(child.text, terminal)
        if new_text == child.text:
            normalized.append(child)
            continue
        normalized.append(
            IRNode(
                kind=child.kind,
                label=child.label,
                text=new_text,
                attrs=dict(child.attrs),
                children=tuple(child.children),
            )
        )
    return normalized


def _node_has_html_table_items(node: IRNode) -> bool:
    """True when a node's item children originate from RT HTML table rows."""
    cleanup_rules = node.attrs.get("source_cleanup_rules")
    if isinstance(cleanup_rules, tuple) and _EE_HTML_TABLE_NUMBERED_ITEMS_RULE in cleanup_rules:
        return True
    return any(
        child.kind == IRNodeKind.ITEM
        and child.attrs.get("source_cleanup_rule") == _EE_HTML_TABLE_NUMBERED_ITEMS_RULE
        for child in node.children
    )


# #186 §4.2 item 4 / §7 delta #4: EE's concrete label algebra (superscript
# ``§10¹`` / lettered ``14a`` stem-family calculus) as a first-class, neutral
# ``core.label_algebra.LabelAlgebra`` seam object. LOAD-BEARING: the grafter's
# sibling-ORDERING sites — every ``tree_ops.insert_sorted`` positioning and the
# sibling-merge sorts below — now dispatch their ``label -> key`` through
# ``ee_label_sort_key`` (the algebra's ``order`` operation, §2.1 O2 "the
# insertion POSITION comes from the label algebra's ordering"), so the algebra
# is the single source of truth for EE insert ordering rather than a parallel
# mirror. Byte-identical: ``ee_label_sort_key`` is BUILT from
# ``default_label_sort_key`` and the conformance test (``tests/test_label_algebra.py``)
# pins the equality.
#
# STILL DIRECT (further follow-ups, orthogonal to fresh-label admissibility /
# ordering the algebra expresses): the old-format duplicate-division-suffix
# REPAIR ``_ee_relabel_duplicate_division_suffix_before_insert`` (base-cleanup
# recovery), and the ``_predecessor_rank`` parent-PATH resolution heuristic
# (which ranks predecessors to pick an insert's parent chapter/division, a
# different algorithm from the algebra's ``successor_set`` fresh-label mint).
EE_LABEL_ALGEBRA_DECLARED = EE_LABEL_ALGEBRA


def _is_inserted_numbered_label(label: str | None) -> bool:
    """Return whether an EE numeric label is an inserted/superscript label."""
    return bool(label and "_" in label)


def _text_merge_signature(op: LegalOperation) -> tuple[object | None, object | None, int]:
    """Return the text-level part of the Estonia merge key.

    Typed ``text_patch`` is authoritative.
    """
    text_patch = op.text_patch
    if text_patch is None:
        return (None, None, 0)
    return (
        text_patch.selector.match_text,
        text_patch.replacement,
        text_patch.selector.occurrence,
    )


def _typed_text_replace_patch(old_text: str, new_text: str) -> TextPatchSpec:
    """Build a typed text-patch for a simple literal text replacement."""
    return TextPatchSpec(
        kind=TextPatchKindEnum.REPLACE,
        selector=TextSelector(match_text=old_text),
        replacement=new_text,
    )


def _replace_first_sentence(text: str, replacement: str) -> str:
    """Compatibility wrapper; migrated to ``lawvm.estonia.text_morphology``."""
    return _tm_replace_first_sentence(text, replacement)


def _split_ee_sentences(text: str) -> list[str]:
    """Compatibility wrapper; migrated to ``lawvm.estonia.text_morphology``."""
    return _tm_split_ee_sentences(text)


def _replace_sentence(text: str, replacement: str, sentence_index: int) -> str:
    """Compatibility wrapper; migrated to ``lawvm.estonia.text_morphology``."""
    return _tm_replace_sentence(text, replacement, sentence_index)


def _replace_sentence_span(text: str, replacement: str, sentence_indexes: list[int]) -> str:
    """Compatibility wrapper; migrated to ``lawvm.estonia.text_morphology``."""
    return _tm_replace_sentence_span(text, replacement, sentence_indexes)


def _sentence_indexes_from_notes(note_text: str) -> list[int]:
    """Compatibility wrapper; migrated to ``lawvm.estonia.text_morphology``."""
    return _tm_sentence_indexes_from_notes(note_text)


def _sentence_index_from_notes(note_text: str) -> int | None:
    """Compatibility wrapper; migrated to ``lawvm.estonia.text_morphology``."""
    return _tm_sentence_index_from_notes(note_text)


def _insert_sentence_after(text: str, inserted: str, sentence_index: int) -> str:
    """Compatibility wrapper; migrated to ``lawvm.estonia.text_morphology``."""
    return _tm_insert_sentence_after(text, inserted, sentence_index)


def _insert_sentence_before(text: str, inserted: str, sentence_index: int) -> str:
    """Compatibility wrapper; migrated to ``lawvm.estonia.text_morphology``."""
    return _tm_insert_sentence_before(text, inserted, sentence_index)


def _append_sentence_part(text: str, inserted: str) -> str:
    """Append a source-owned sentence part before terminal punctuation."""
    base = text.strip()
    tail = inserted.strip()
    if not base or not tail:
        return text
    preserve_semicolon = base.endswith(";")
    if tail.startswith(",") and base.endswith(".;"):
        appended = f"{base[:-2]}{tail}"
    elif base.endswith((".", ";")):
        appended = f"{base[:-1]}{tail}"
    else:
        appended = f"{base}{tail}"
    if preserve_semicolon and appended.endswith("."):
        return f"{appended[:-1]};"
    return appended


_EE_APPENDIX_TABLE_CATEGORY_ORDER = [
    "A",
    "B",
    "BE",
    "C",
    "CE",
    "D",
    "DE",
    "R",
    "T",
    "A1",
    "B1",
    "C1",
    "C1E",
    "D1",
    "D1E",
]


def _replace_appendix_table_rows(text: str, row_labels: list[str], replacement: str) -> str:
    """Replace a contiguous run of appendix table rows in linearized text."""
    if not text or not row_labels or not replacement:
        return text

    start_label = row_labels[0]
    start_match = re.search(r"(?<!\S)" + re.escape(start_label) + r"\s", text)
    if start_match is None:
        return text

    next_label = None
    if row_labels[-1] in _EE_APPENDIX_TABLE_CATEGORY_ORDER:
        idx = _EE_APPENDIX_TABLE_CATEGORY_ORDER.index(row_labels[-1])
        for candidate in _EE_APPENDIX_TABLE_CATEGORY_ORDER[idx + 1 :]:
            if candidate not in row_labels:
                next_label = candidate
                break

    end_pos = len(text)
    if next_label is not None:
        end_match = re.search(r"(?<!\S)" + re.escape(next_label) + r"\s", text[start_match.end() :])
        if end_match is not None:
            end_pos = start_match.end() + end_match.start()

    new_text = (
        text[: start_match.start()].rstrip() + " " + replacement.strip() + " " + text[end_pos:].lstrip()
    ).strip()
    return re.sub(r"\s+", " ", new_text)




def _has_section_ref(text: str) -> bool:
    """True if the instruction preamble already contains an explicit structural reference."""
    return _tr_old_format_has_section_ref(text)


def _section_from_ops(ops: list[LegalOperation]) -> str | None:
    """Return the section label from the first op that has one, else None."""
    return _tr_old_format_section_from_ops(ops)


def _section_from_header_text(header_text: str) -> str | None:
    """Extract an initial target section label from an old-format section header."""
    return _tr_old_format_section_from_header_text(header_text)


def _first_tavatekst_text(para: XmlElement, ns_str: str) -> str:
    """Return the first tavatekst block from a paragrahv, normalized to plain text."""
    for st in para.iter(_ns(ns_str, "sisuTekst")):
        for t in st.findall(_ns(ns_str, "tavatekst")):
            txt = " ".join(str(_t) for _t in t.itertext()).replace("\xa0", " ")
            txt = re.sub(r"\s+", " ", txt).strip()
            if txt:
                return txt
    return ""


def _extract_intro_statute_fragment(text: str) -> str:
    """Compatibility wrapper; migrated to ``lawvm.estonia.target_resolution``."""
    return _tr_extract_intro_statute_fragment(text)


def _is_specific_direct_target_fragment(fragment: str) -> bool:
    """Compatibility wrapper; migrated to ``lawvm.estonia.target_resolution``."""
    return _tr_is_specific_direct_target_fragment(fragment)


def _direct_target_clause_matches_registry(
    *,
    fragment: str,
    target_title: str,
) -> bool:
    """Compatibility wrapper; migrated to ``lawvm.estonia.target_resolution``."""
    return _tr_direct_target_clause_matches_registry(fragment=fragment, target_title=target_title)


# ---------------------------------------------------------------------------
# XML namespace helpers
# ---------------------------------------------------------------------------

NS_AMEND = "muutmisseadus_1_10.02.2010"










# ---------------------------------------------------------------------------
# Base act parser (tyviseadus)
# ---------------------------------------------------------------------------


























# ---------------------------------------------------------------------------
# Module-scope static regex constants (§1.11)
# ---------------------------------------------------------------------------


# Matches quoted titles delimited by „/"/" in Estonian legal text.
_EE_QUOTED_TITLE_RE = compile_classifier_regex(
    r'[„“"]([^„“”"]+)[“”"]',
    classifier_id="estonia.grafter.EE_QUOTED_TITLE_RE",
    enable_prefilter=False,
)

# Matches an Estonian alphabet word token (used for typo candidate scan).
_EE_ALPHA_WORD_RE = compile_classifier_regex(
    r"[A-Za-zÄÖÕÜäöõüŠŽšž-]+",
    classifier_id="estonia.grafter.EE_ALPHA_WORD_RE",
    enable_prefilter=True,
)

# Used in _extract_generic_ministry_organization_exceptions.
_EE_MINISTRY_WORD_REPLACE_EXCEPTION_RE = re.compile(
    r"\bvälja\s+arvatud\s+(?P<excluded>.+?),\s*loetakse\b"
    r"(?:(?!\bvälja\s+arvatud\b).)*?"
    r"\bsõna\s+[„“”\"'](?P<old>[^„“”\"']+)[„“”\"']\s+asendatuks\b",
    re.IGNORECASE | re.DOTALL,
)

# Used in _extract_targeted_generic_ministry_exclusion_paths.
_EE_MINISTRY_SECTION_REF_RE = re.compile(
    r"(?P<title>[A-Za-zÀ-ž0-9 .–-]+?)\s+§(?:-s|-des)?\s*"
    r"(?P<section>\d[\d\s¹²³⁴⁵⁶⁷⁸⁹⁰]*)"
    r"(?:\s+(?:lõikes?|lõigetes)\s+(?P<subsections>.+?))?"
    r"(?=(?:\s*,\s*[A-Za-zÀ-ž0-9 .–-]+\s+§|\s+ja\s+\d{4}[.]|\s+ja\s+[A-Za-zÀ-ž0-9 .–-]+\s+§|$))",
    re.IGNORECASE,
)




























































# ---------------------------------------------------------------------------
# Amendment act parser (muutmisseadus)
# ---------------------------------------------------------------------------




_EE_SOURCE_LOCAL_PAYLOAD_AUTHORS_RENAME_TARGET_RULE = (
    "ee_source_local_global_text_replace_payload_authors_rename_target_surface_skipped"
)


def _node_flat_surface(node: IRNode) -> str:
    """Flatten an IR payload node's own + descendant text into one search surface."""
    parts = [node.text or ""]
    parts.extend(_node_flat_surface(child) for child in node.children)
    return " ".join(part for part in parts if part)


def _payload_authors_rename_target_surface(
    text: str | None,
    *,
    old: str,
    new: str,
    case_inflected: bool,
) -> bool:
    """Return True when a structural payload already authors the rename's *new* surface.

    A same-act statute-wide lexical rename (``asendatakse sõna X sõnaga Y``)
    operates on the standing text of the target statute. When the same act *also*
    fully rewrites a provision (``§ N ... sõnastatakse``) or inserts a new one,
    the rewrite payload is the drafters' final, hand-authored wording. If that
    payload already spells out the rename's replacement surface (``new``) as a
    standalone token — independently of any ``old`` occurrence it may also carry —
    the drafters deliberately chose both surfaces (e.g. assigning supervision to
    *Ravimiamet* in one subsection and keeping *Terviseamet* in the next). The
    statute-wide rename must not be composed into such a payload, or it would
    collapse a distinction the source draws on purpose.

    Conversely, payloads that reproduce only the *old* terminology (a reference
    written in pre-rename wording, e.g. ``ühenduse tollimaksuvabastuse süsteem``)
    do not author the new surface here, so composition still applies to them.
    """
    if not text or not old or not new:
        return False
    variants = _ee_text_replace_variants(old, new, case_inflected=case_inflected)
    new_forms = sorted(
        {new_form for _old_form, new_form in variants if new_form},
        key=len,
        reverse=True,
    )
    if not new_forms:
        return False
    # Quoted legal titles (e.g. a cited regulation name) are not body wording the
    # rename edits — and the composition pass already protects them — so a new
    # surface that appears only inside a quoted title does not count as the
    # drafters authoring the replacement.
    masked = _EE_QUOTED_TITLE_RE.sub("\x00", text)
    # Mask every old-surface occurrence so an ``old`` form that merely *contains*
    # a ``new`` substring (e.g. ``alamvesikond`` containing ``vesikond``) is not
    # mistaken for the drafters authoring the new surface.
    old_forms = sorted(
        {old_form for old_form, _new_form in variants if old_form} | {old},
        key=len,
        reverse=True,
    )
    for old_form in old_forms:
        masked = re.sub(re.escape(old_form), "\x00", masked, flags=re.IGNORECASE)
    for new_form in new_forms:
        if re.search(
            r"(?<![0-9A-Za-zÕÄÖÜŠŽõäöüšž])" + re.escape(new_form) + r"(?![0-9A-Za-zÕÄÖÜŠŽõäöüšž])",
            masked,
            re.IGNORECASE,
        ):
            return True
    return False


_EE_PUBLISHED_REGULATION_ITEM_RULE = "ee_published_regulation_item"
_EE_CITATION_PUNCTUATION = str.maketrans({'„': '"', '“': '"', '”': '"', '‒': '-', '–': '-'})


def _ee_regulation_citation_text(text: str) -> str:
    return " ".join(text.translate(_EE_CITATION_PUNCTUATION).casefold().split())


def _ee_regulation_item_payload(quoted: str, label: str) -> str:
    quoted = quoted.strip().removesuffix(".")
    if not quoted.startswith(("„", "“")) or not quoted.endswith("”"):
        return ""
    depth = 0
    for i, char in enumerate(quoted):
        if char in "„“":
            depth += 1
        elif char == "”":
            depth -= 1
            if depth == 0 and i != len(quoted) - 1:
                return ""
    body_label, separator, text = quoted[1:-1].partition(")")
    return text.strip() if depth == 0 and separator and body_label == label else ""


def _ee_regulation_numbered_clauses(root: XmlElement, citations: set[str], expected: str) -> set[str]:
    """Bind relative operands to one named introduction and its direct numbered clauses."""
    wrapper_title = root.findtext("{*}aktinimi/{*}nimi/{*}pealkiri", "")
    if _ee_regulation_citation_text(wrapper_title) != expected.replace(" määrust nr ", " määruse nr ", 1) + " muutmine":
        return set()
    texts = root.findall("{*}sisu/{*}sisuTekst/{*}tavatekst")
    if len(texts) != 1:
        return set()
    groups = [texts[0].text or ""]
    for child in texts[0]:
        tag = child.tag.rsplit("}", 1)[-1]
        if tag == "b" and (child.text or "").strip() == f"{len(groups)})" and len(child) == 0:
            groups.append("")
        elif tag != "reavahetus" or (child.text or "").strip() or len(child):
            return set()
        groups[-1] += " " + (child.tail or "")
    intro = _ee_regulation_citation_text(groups[0])
    if not any(intro == citation + " muudetakse järgmiselt:" for citation in citations):
        return set()
    clauses = [" ".join(group.split()) for group in groups[1:]]
    return set(clauses) if len(set(clauses)) == len(clauses) else set()


def _bind_published_regulation_items(
    ops: list[LegalOperation], root: XmlElement, statute: IRStatute,
) -> list[LegalOperation]:
    """Bind a complete work-level item instruction to the originally printed item list."""
    parent = published_regulation_item_parent(statute.body)
    if parent is None or not parent.label or not statute.body.children[0].label:
        return ops
    citation = str(parent.attrs["ee_work_item_citation"])
    expected = _ee_regulation_citation_text(citation)
    published = str(parent.attrs.get("ee_work_item_publication", ""))
    complete_citations = {expected, _ee_regulation_citation_text(f"{citation} {published}")}
    numbered_clauses = _ee_regulation_numbered_clauses(root, complete_citations, expected)
    path = (("section", statute.body.children[0].label), ("subsection", parent.label))
    result: list[LegalOperation] = []
    for op in ops:
        additions: list[LegalOperation] = []
        if op.witness_rule_id == "ee_target_section_missing" and op.payload is not None and op.source is not None:
            # payload.text retains the full original clause. raw_text is a display excerpt.
            clause = op.payload.text.strip()
            subject, verb, operand = clause.partition(" täiendatakse punktiga ")
            labels: tuple[str, ...] = ()
            payload: IRNode | None = None
            if verb and (
                _ee_regulation_citation_text(subject) in complete_citations
                or (clause in numbered_clauses and subject.casefold() == "määrust")
            ):
                label, marker, quoted = operand.partition(" järgmises sõnastuses:")
                if label.isascii() and label.isdecimal() and marker:
                    text = _ee_regulation_item_payload(quoted, label)
                    if text:
                        labels = (label,)
                        payload = IRNode(kind=IRNodeKind.CONTENT, text=text)
            elif clause in numbered_clauses and clause.startswith("määruse punktid "):
                targets, marker, end = clause[len("määruse punktid "):].partition(" tunnistatakse kehtetuks")
                if marker and end in ("", ".", ";"):
                    parsed = _parse_complete_ee_label_list(targets)
                    if parsed and len(set(parsed)) == len(parsed):
                        labels = tuple(parsed)
            for label in labels:
                target = LegalAddress(path=(*path, ("item", label)))
                action = StructuralAction.INSERT if payload is not None else StructuralAction.REPEAL
                additions.append(replace(
                    op, op_id=f"{op.op_id}-item-{label}", action=action, target=target, payload=payload,
                    raw_text=clause, source=replace(op.source, raw_text=clause, source_anchor=None),
                    witness_rule_id=_EE_PUBLISHED_REGULATION_ITEM_RULE,
                    provenance_tags=(*op.provenance_tags, citation, _EE_PUBLISHED_REGULATION_ITEM_RULE),
                ))
        result.extend(additions or [op])
    if len(result) != len(ops):
        return [replace(op, sequence=i) for i, op in enumerate(result, 1)]
    return result


def parse_ee_amendment_ops(
    xml_bytes: bytes,
    source_id: str = "",
    target_title: str = "",
    ref_effective: str = "",
    has_earlier_same_act_slice: bool = False,
    adjudications_out: list[CompileAdjudication] | None = None,
    *,
    target_statute: IRStatute | None = None,
    target_source_xml: bytes | None = None,
    read_prior_publication: Callable[[str], bytes | None] | None = None,
) -> list[LegalOperation]:
    """Parse an amendment XML document → List[LegalOperation].

    Handles two schemas:
    - muutmisseadus_1_10.02.2010: post-~2009 format, one paragrahv per target act.
    - tyviseadus_1_10.02.2010 with CDATA HTML body: pre-2009 format, multiple
      acts amended in one document, each as ``§ N. [Act name] (RT ref)`` section.

    source_id:    Amending statute's canonical ID, e.g. "ee/261378".
    target_title: Optional title of the target (base) statute for old-format
                  disambiguation, e.g. "Kohtute seadus".  Without this, old-
                  format acts will produce ops for ALL base acts mentioned.
    target_source_xml: The selected target's publisher XML. A chapeau that
                       requires an exact printed regulation citation checks it
                       against this source before lowering the body.
    read_prior_publication: Source-owner lookup of independently archived original acts.
    """
    root = ET.fromstring(xml_bytes)

    # Detect schema from root namespace
    root_ns = ""
    if "}" in root.tag:
        root_ns = root.tag.split("}")[0].lstrip("{")
    elif root.get("xmlns"):
        root_ns = root.get("xmlns", "")
    else:
        # Check xmlns attribute in raw XML
        import re as _re

        m = _re.search(rb'xmlns\s*=\s*["\']([^"\']+)["\']', xml_bytes[:500])
        if m:
            root_ns = m.group(1).decode("utf-8", errors="replace")

    if not source_id:
        # Try root namespace first, then both base schemas
        for ns in (root_ns, NS_BASE, NS_AMEND):
            if not ns:
                continue
            gid = root.find(f".//{_ns(ns, 'globaalID')}")
            if gid is not None and gid.text:
                source_id = f"ee/{gid.text.strip()}"
                break
        if not source_id:
            source_id = "ee/unknown"

    chapeau = ee_check_published_regulation_chapeau(
        root, root_ns, target_title, target_source_xml, ref_effective=ref_effective,
    )
    target_title = chapeau.target_title
    if chapeau.refusal:
        return [_ee_parse_residual_op(
            chapeau.refusal, OperationSource(statute_id=source_id, raw_text=chapeau.refusal), 1,
            rule_id=_EE_UNPARSED_OPERATION_CLAUSE_RULE,
            parser_action=chapeau.refusal_action, unconsumed=chapeau.refusal,
        )]

    # Publish the raw amendment artifact so the final anchor pass
    # (estonia/peg.py::mint_ee_source_anchors, applied to the assembled op
    # stream below) can mint a TRUE byte-span SourceAnchor for every op whose
    # recorded clause text survives text-flattening as a verbatim, unique byte
    # run of these bytes . The token is reset in the finally below so
    # the context never leaks across amendments or to other frontends. Setting
    # it here also preserves the requested work when the lowerer reads a
    # nested instruction that names its own work.
    _raw_source_token = set_ee_raw_source_context(source_id, xml_bytes, target_title=target_title)
    try:
        if chapeau.wording_clauses:
            ops, _ = _tr_new_format_lower_op_texts(
                op_texts=chapeau.wording_clauses,
                source=OperationSource(statute_id=source_id, title=target_title, effective=chapeau.effective),
                target_title=target_title,
                base_act_name=target_title,
                amendment_section_label=chapeau.section_label,
                seq_start=1,
                extract_ops=extract_ee_ops,
                has_section_ref=_has_section_ref,
                section_from_ops=_section_from_ops,
                normalize_act_id=_paragrahv_to_act_id,
                adjudications_out=adjudications_out,
            )
        else:
            commencement = _extract_old_format_commencement_effects(root, fallback_effective=ref_effective)
            ops = _parse_ee_amendment_ops_body(
                xml_bytes=xml_bytes,
                root=root,
                root_ns=root_ns,
                source_id=source_id,
                target_title=target_title,
                target_source_xml=target_source_xml,
                read_prior_publication=read_prior_publication,
                ref_effective=ref_effective,
                has_earlier_same_act_slice=has_earlier_same_act_slice,
                adjudications_out=adjudications_out,
                commencement=commencement,
            )
            if commencement.inline or commencement.unresolved:
                ops = _apply_old_format_commencement_effects(
                    commencement, ops, fallback_effective=ref_effective, source_id=source_id,
                )
        # Final uniform byte-span anchor pass over the WHOLE op stream (every
        # mint path), while the raw artifact is still published in context.
        # Final additive family attribution is the typed witness consumed by
        # exact payload elaboration.  It never changes action, target, payload,
        # order, or replay semantics; parser-specific witness ids remain owned
        # and untouched by the back-fill.
        if target_statute is not None and target_statute.title == target_title:
            ops = _bind_published_regulation_items(ops, root, target_statute)
        return mint_ee_source_anchors(_attribute_generic_structural_ops(ops))
    finally:
        reset_ee_raw_source_context(_raw_source_token)


def _parse_ee_amendment_ops_body(
    *,
    xml_bytes: bytes,
    root: XmlElement,
    root_ns: str,
    source_id: str,
    target_title: str,
    target_source_xml: bytes | None,
    read_prior_publication: Callable[[str], bytes | None] | None,
    ref_effective: str,
    has_earlier_same_act_slice: bool,
    adjudications_out: list[CompileAdjudication] | None,
    commencement: _EEOldFormatCommencement,
) -> list[LegalOperation]:
    """Body of :func:`parse_ee_amendment_ops` (raw-source context already set)."""
    constitutional_review_ops = _parse_constitutional_review_ops(
        root,
        source_id=source_id,
        target_title=target_title,
        adjudications_out=adjudications_out,
    )
    if constitutional_review_ops is not None:
        return constitutional_review_ops
    generic_minister_ops = _parse_generic_minister_rename_ops(
        xml_bytes,
        source_id=source_id,
        target_title=target_title,
    )
    generic_ministry_ops = _parse_generic_ministry_reorganization_ops(
        xml_bytes,
        source_id=source_id,
        target_title=target_title,
    )
    cross_act_transitional_ops, cross_act_unlowered_repeals = _parse_cross_act_transitional_section_repeals(
        root,
        source_id=source_id,
        target_title=target_title,
        target_source_xml=target_source_xml,
        read_prior_publication=read_prior_publication,
    )

    def _op_merge_key(op: LegalOperation) -> tuple[object, ...]:
        payload_text = op.payload.text if op.payload is not None else None

        def _freeze(value: object) -> object:
            if isinstance(value, list):
                return tuple(_freeze(item) for item in value)
            if isinstance(value, tuple):
                return tuple(_freeze(item) for item in value)
            if isinstance(value, dict):
                return tuple(sorted((str(k), _freeze(v)) for k, v in value.items()))
            return value

        payload_attrs = (
            tuple(sorted((str(k), _freeze(v)) for k, v in op.payload.attrs.items())) if op.payload is not None else ()
        )
        return (
            op.action,
            op.target.path,
            (op.target.path,),
            op.anchor.path if op.anchor is not None else None,
            op.destination.path if op.destination is not None else None,
            payload_text,
            payload_attrs,
            *_text_merge_signature(op),
        )

    def _augment_global_text_replace_exclusions(ops: list[LegalOperation]) -> None:
        def _normalize_paths(raw_paths: object) -> tuple[tuple[tuple[str, str], ...], ...]:
            if not isinstance(raw_paths, (list, tuple)):
                return ()
            normalized: list[tuple[tuple[str, str], ...]] = []
            for raw_path in raw_paths:
                if not isinstance(raw_path, (list, tuple)):
                    continue
                path_parts: list[tuple[str, str]] = []
                for part in raw_path:
                    if not isinstance(part, (list, tuple)) or len(part) != 2:
                        continue
                    kind, label = part
                    path_parts.append((str(kind), str(label)))
                path = tuple(path_parts)
                if path:
                    normalized.append(path)
            return tuple(normalized)

        def _action_name(op: LegalOperation) -> str:
            return legacy_text_action_value(op)

        global_text_ops = [
            op
            for op in ops
            if _action_name(op) == "text_replace"
            and not op.target.path
            and op.payload is not None
            and read_payload_rewrite_meta(op.payload).rewrite is not None
        ]
        if not global_text_ops:
            return
        for global_op in global_text_ops:
            payload = global_op.payload
            if payload is None:
                continue
            if payload.attrs.get("exclude_heading_paths"):
                continue
            payload_meta = read_payload_rewrite_meta(payload)
            rewrite = payload_meta.rewrite
            if rewrite is None:
                continue
            old_text = rewrite.old_surface.strip()
            if not old_text:
                continue
            old_text_norm = old_text.casefold()
            selector_excluded_paths = list(
                _normalize_paths(payload.attrs.get("selector_composition_exclude_paths"))
            )
            seen_paths = set(rewrite.exclude_paths) | set(selector_excluded_paths)
            inferred_exclusions: list[tuple[LegalOperation, tuple[tuple[str, str], ...], str]] = []
            for op in ops:
                if op is global_op or _action_name(op) != "text_replace" or not op.target.path or op.payload is None:
                    continue
                other_meta = read_payload_rewrite_meta(op.payload)
                other_rewrite = other_meta.rewrite
                other_old_text = other_rewrite.old_surface.strip() if other_rewrite is not None else ""
                if not other_old_text or len(other_old_text) <= len(old_text):
                    continue
                if old_text_norm not in other_old_text.casefold():
                    continue
                path = tuple((str(kind), str(label)) for kind, label in op.target.path)
                if path and path not in seen_paths:
                    selector_excluded_paths.append(path)
                    seen_paths.add(path)
                    inferred_exclusions.append((op, path, other_old_text))
            if selector_excluded_paths:
                canonical_excluded_paths = tuple(
                    dict.fromkeys(
                        (
                            *rewrite.exclude_paths,
                            *selector_excluded_paths,
                        )
                    )
                )
                updated_op = replace(
                    global_op,
                    payload=replace(
                        payload,
                        attrs={
                            **payload.attrs,
                            "exclude_paths": canonical_excluded_paths,
                            "selector_composition_exclude_paths": tuple(selector_excluded_paths),
                        },
                    ),
                )
                for idx, op in enumerate(ops):
                    if op is global_op:
                        ops[idx] = updated_op
                        break
            if inferred_exclusions and adjudications_out is not None:
                rule_id = "ee_source_local_global_text_replace_selector_exclusion_inferred"
                for local_op, path, local_old_text in inferred_exclusions:
                    adjudications_out.append(
                        CompileAdjudication(
                            kind=rule_id,
                            message=(
                                "Estonia parser inferred a source-local selector exclusion for a "
                                "statute-wide text replacement."
                            ),
                            source_statute=global_op.source.statute_id if global_op.source else source_id,
                            op_id=global_op.op_id,
                            blocking=True,
                            phase="payload_normalization",
                            detail=diagnostic_detail(
                                rule_id=rule_id,
                                phase="payload_normalization",
                                family="target_resolution_recovery",
                                blocking=True,
                                reason="target_specific_selector_contains_global_old_text",
                                global_op_id=global_op.op_id,
                                target_specific_op_id=local_op.op_id,
                                excluded_target=str(local_op.target),
                                excluded_target_path=path,
                                global_old_text=old_text,
                                global_new_text=rewrite.new_surface,
                                target_specific_old_text=local_old_text,
                            ),
                        )
                    )

    def _compose_global_text_replaces_into_later_payloads(ops: list[LegalOperation]) -> list[LegalOperation]:
        """Apply same-source statute-wide lexical replacements to later payload text.

        Estonian amendments can first say that a word is replaced throughout the
        regulation and later replace a provision with payload text copied from
        the pre-composition wording. The later operation's target matching must
        still use the old live text, but replacement/insert payload text should
        materialize under the earlier statute-wide lexical instruction.
        """

        def _action_name(op: LegalOperation) -> str:
            return legacy_text_action_value(op)

        def _quote_contains_rewrite_surface(text: str, *, old: str, case_inflected: bool) -> bool:
            return any(
                old_variant.casefold() in text.casefold()
                for old_variant, _new_variant in _ee_text_replace_variants(
                    old,
                    old,
                    case_inflected=case_inflected,
                )
                if old_variant
            )

        def _looks_like_legal_title_quote(text: str, start: int, end: int, quoted: str) -> bool:
            first_alpha = next((char for char in quoted.strip() if char.isalpha()), "")
            if not first_alpha or first_alpha != first_alpha.upper():
                return False
            prefix = text[max(0, start - 140):start]
            suffix = text[end:min(len(text), end + 60)]
            return bool(
                re.search(r'\b(?:seaduse|seadustiku|määruse|otsuse|direktiivi)\b', prefix, re.IGNORECASE)
                and re.search(r'^\s*(?:§|RT\b|\(|,)', suffix, re.IGNORECASE)
            )

        def _rewrite_text_preserving_quoted_titles(
            text: str,
            *,
            old: str,
            new: str,
            case_inflected: bool,
        ) -> tuple[str, bool]:
            if not text:
                return text, False
            pieces: list[str] = []
            protected = False
            cursor = 0
            quote_pattern = _EE_QUOTED_TITLE_RE
            for match in quote_pattern.finditer(text):
                quoted = match.group(1)
                quote_is_protected = (
                    _quote_contains_rewrite_surface(quoted, old=old, case_inflected=case_inflected)
                    and _looks_like_legal_title_quote(text, match.start(), match.end(), quoted)
                )
                if not quote_is_protected:
                    continue
                before = text[cursor:match.start()]
                rewritten_before = _ee_apply_text_replace_value(
                    before,
                    old,
                    new,
                    case_inflected=case_inflected,
                )
                pieces.append(rewritten_before or "")
                pieces.append(match.group(0))
                cursor = match.end()
                protected = True
            if cursor == 0:
                rewritten = _ee_apply_text_replace_value(
                    text,
                    old,
                    new,
                    case_inflected=case_inflected,
                )
                return rewritten or "", False
            tail = text[cursor:]
            rewritten_tail = _ee_apply_text_replace_value(
                tail,
                old,
                new,
                case_inflected=case_inflected,
            )
            pieces.append(rewritten_tail or "")
            return "".join(pieces), protected

        def _rewrite_node(node: IRNode, *, old: str, new: str, case_inflected: bool) -> tuple[IRNode, bool]:
            new_text, protected_quote = _rewrite_text_preserving_quoted_titles(
                node.text,
                old=old,
                new=new,
                case_inflected=case_inflected,
            )
            child_results = tuple(
                _rewrite_node(child, old=old, new=new, case_inflected=case_inflected)
                for child in node.children
            )
            new_children = tuple(child for child, _protected in child_results)
            protected_child = any(protected for _child, protected in child_results)
            if new_text == node.text and new_children == node.children:
                return node, protected_quote or protected_child
            return (
                replace(
                    node,
                    text=new_text,
                    children=new_children,
                ),
                protected_quote or protected_child,
            )

        def _rewrite_surface(
            text: str,
            *,
            old: str,
            new: str,
            case_inflected: bool,
        ) -> str:
            updated = _ee_apply_text_replace_value(
                text,
                old,
                new,
                case_inflected=case_inflected,
            )
            return updated or ""

        active_rewrites: list[
            tuple[str, str, bool, tuple[tuple[tuple[str, str], ...], ...]]
        ] = []
        composed: list[LegalOperation] = []
        for op in ops:
            action = _action_name(op)
            payload = op.payload
            updated_op = op
            protected_quote = False
            target_path = tuple((str(kind), str(label)) for kind, label in op.target.path)
            selector_composition_skipped = False
            if payload is not None and action == "text_replace":
                payload_meta = read_payload_rewrite_meta(payload)
                rewrite = payload_meta.rewrite
                if rewrite is not None:
                    old_surface = rewrite.old_surface
                    new_surface = rewrite.new_surface
                    for old, new, case_inflected, exclude_paths in active_rewrites:
                        if target_path and target_path in exclude_paths:
                            selector_composition_skipped = True
                        else:
                            old_surface = _rewrite_surface(
                                old_surface,
                                old=old,
                                new=new,
                                case_inflected=case_inflected,
                            )
                        new_surface = _rewrite_surface(
                            new_surface,
                            old=old,
                            new=new,
                            case_inflected=case_inflected,
                        )
                    if (
                        old_surface != rewrite.old_surface
                        or new_surface != rewrite.new_surface
                        or selector_composition_skipped
                    ):
                        updated_payload = replace(
                            payload,
                            text=new_surface,
                            attrs={
                                **payload.attrs,
                                "old_text": old_surface,
                                "source_old_text": payload.attrs.get("source_old_text") or rewrite.old_surface,
                                "source_new_text": payload.attrs.get("source_new_text") or rewrite.new_surface,
                            },
                        )
                        # Fail-loud (AGENTS §1.10): if the composed
                        # old_surface collapsed to empty (an upstream
                        # rewrite-spec carried an empty old_surface but
                        # non-empty new_surface), emitting a typed
                        # ``TextSelector`` would raise ``ValueError:
                        # match_text must be non-empty`` and bury the
                        # triage detail in an exception. Emit a typed
                        # non-blocking adjudication with the source
                        # snippet so the gap is visible on the bench /
                        # residual inventory; skip the text_patch
                        # emission so the rest of the op proceeds with
                        # the payload rewrite intact.
                        if not old_surface:
                            _emit_compose_global_text_replace_empty_old_surface_adjudication(
                                adjudications_out,
                                op=op,
                                rewrite_old_surface=rewrite.old_surface,
                                new_surface=new_surface,
                            )
                            updated_op = replace(
                                op,
                                payload=updated_payload,
                                provenance_tags=(
                                    *op.provenance_tags,
                                    _EE_COMPOSE_GLOBAL_TEXT_REPLACE_EMPTY_OLD_SURFACE_RULE,
                                ),
                            )
                        else:
                            updated_op = replace(
                                op,
                                payload=updated_payload,
                                text_patch=_typed_text_replace_patch(old_surface, new_surface),
                                provenance_tags=(
                                    *op.provenance_tags,
                                    *(
                                        ("ee_source_local_global_text_replace_selector_composition",)
                                        if old_surface != rewrite.old_surface or new_surface != rewrite.new_surface
                                        else ()
                                    ),
                                    *(
                                        ("ee_source_local_global_text_replace_selector_composition_skipped_for_excluded_target",)
                                        if selector_composition_skipped
                                        else ()
                                    ),
                                ),
                            )
                        payload = updated_payload
            if payload is not None and action in {"replace", "insert"}:
                updated_payload = payload
                authored_rename_target = False
                payload_surface = _node_flat_surface(payload) if active_rewrites else ""
                for old, new, case_inflected, _exclude_paths in active_rewrites:
                    if _payload_authors_rename_target_surface(
                        payload_surface,
                        old=old,
                        new=new,
                        case_inflected=case_inflected,
                    ):
                        # The same act hand-authored this provision with the
                        # rename's replacement surface already in place; the
                        # statute-wide rename does not re-edit it.
                        authored_rename_target = True
                        continue
                    updated_payload, rewrite_protected_quote = _rewrite_node(
                        updated_payload,
                        old=old,
                        new=new,
                        case_inflected=case_inflected,
                    )
                    protected_quote = protected_quote or rewrite_protected_quote
                if updated_payload is not payload or protected_quote or authored_rename_target:
                    updated_op = replace(
                        op,
                        payload=updated_payload,
                        provenance_tags=(
                            *op.provenance_tags,
                            *(
                                ("ee_source_local_global_text_replace_payload_composition",)
                                if updated_payload is not payload
                                else ()
                            ),
                            *(
                                ("ee_source_local_payload_composition_quoted_title_skipped",)
                                if protected_quote
                                else ()
                            ),
                            *(
                                (_EE_SOURCE_LOCAL_PAYLOAD_AUTHORS_RENAME_TARGET_RULE,)
                                if authored_rename_target
                                else ()
                            ),
                        ),
                    )
            composed.append(updated_op)
            if action != "text_replace" or op.target.path or payload is None:
                continue
            if not payload.attrs.get("all_occurrences"):
                continue
            if payload.attrs.get("compose_future_payloads") is False:
                continue
            rewrite = read_payload_rewrite_meta(payload).rewrite
            if rewrite is None or not rewrite.old_surface:
                continue
            active_rewrites.append(
                (
                    rewrite.old_surface,
                    rewrite.new_surface,
                    rewrite.case_inflected,
                    tuple(
                        tuple((str(kind), str(label)) for kind, label in raw_path)
                        for raw_path in (
                            *rewrite.exclude_paths,
                            *payload.attrs.get("selector_composition_exclude_paths", ()),
                        )
                        if isinstance(raw_path, (list, tuple))
                    ),
                )
            )
        return composed

    def _merge_frontloaded_ops(
        leading_ops: list[LegalOperation],
        parsed_ops: list[LegalOperation],
    ) -> list[LegalOperation]:
        combined: list[LegalOperation] = []
        seen: set[tuple[object, ...]] = set()
        for op in [*leading_ops, *parsed_ops]:
            key = _op_merge_key(op)
            if key in seen:
                continue
            seen.add(key)
            combined.append(op)
        return [replace(op, sequence=seq) for seq, op in enumerate(combined, start=1)]

    def _substantive_op_count(ops: list[LegalOperation]) -> int:
        return sum(1 for op in ops if op.action is not StructuralAction.META)

    def _mark_no_target_out_of_body_ops(ops: list[LegalOperation]) -> list[LegalOperation]:
        updated: list[LegalOperation] = []
        for op in ops:
            if op.target.path:
                updated.append(op)
                continue
            no_target_text = ""
            for tag in op.provenance_tags:
                if tag.startswith("no_target: "):
                    no_target_text = tag.removeprefix("no_target: ")
                    break
            if (
                no_target_text
                and not _tr_is_out_of_body_appendix_or_note_clause(no_target_text)
                and op.source is not None
                and op.source.raw_text
            ):
                no_target_text = op.source.raw_text
            if not no_target_text or not _tr_is_out_of_body_appendix_or_note_clause(no_target_text):
                updated.append(op)
                continue
            payload_source_family = (
                op.payload.attrs.get("source_family")
                if op.action is StructuralAction.META and op.payload is not None
                else None
            )
            if (
                op.action is StructuralAction.META
                and op.payload is not None
                and payload_source_family != _EE_UNPARSED_OPERATION_CLAUSE_RULE
            ):
                updated.append(op)
                continue
            updated.append(
                replace(
                    op,
                    action=StructuralAction.META,
                    payload=IRNode(
                        kind=IRNodeKind.CONTENT,
                        text=no_target_text,
                        attrs={"source_family": _EE_OUT_OF_BODY_APPENDIX_OR_NOTE_RULE},
                    ),
                    provenance_tags=(*op.provenance_tags, _EE_OUT_OF_BODY_APPENDIX_OR_NOTE_RULE),
                    witness_rule_id=_EE_OUT_OF_BODY_APPENDIX_OR_NOTE_RULE,
                )
            )
        return updated

    def _prefer_old_format_html_parser(
        preambul_ops: list[LegalOperation],
        old_format_ops: list[LegalOperation],
    ) -> list[LegalOperation]:
        """Prefer source-section old-format lowering over header-prefixed preambul recovery."""
        rule_id = "ee_old_format_html_section_preferred_over_preambul_plain_body"
        numbered_item_rule_id = "ee_old_format_numbered_items_preferred_over_preambul_recovery"
        rich_payload_rule_id = "ee_old_format_html_section_richer_payload_preferred"
        target_filtered_plaintext_rule_id = "ee_plaintext_old_format_target_section_filter"
        if any(
            target_filtered_plaintext_rule_id in op.provenance_tags
            for op in old_format_ops
            if op.action is not StructuralAction.META
        ):
            return old_format_ops
        old_has_numbered_item_witness = any(
            any(tag.startswith("old_format_amendment_item:") for tag in op.provenance_tags)
            for op in old_format_ops
            if op.action is not StructuralAction.META
        )
        preambul_targets_more_duplicate_body_slots = len({
            (op.action, op.target.path)
            for op in preambul_ops
            if op.action is not StructuralAction.META and op.target.path
        }) < sum(1 for op in preambul_ops if op.action is not StructuralAction.META and op.target.path)
        if old_has_numbered_item_witness and preambul_targets_more_duplicate_body_slots:
            preferred_rule_id = (
                numbered_item_rule_id
                if _substantive_op_count(old_format_ops) == 1
                else rule_id
            )
            return [
                replace(
                    op,
                    provenance_tags=(*op.provenance_tags, preferred_rule_id),
                    witness_rule_id=op.witness_rule_id or preferred_rule_id,
                )
                for op in old_format_ops
            ]
        if _substantive_op_count(old_format_ops) < _substantive_op_count(preambul_ops):
            return preambul_ops
        if _substantive_op_count(old_format_ops) == _substantive_op_count(preambul_ops):
            preambul_uses_premarker_title_recovery = any(
                "ee_payload_after_marker_ignores_premarker_title_quote" in op.provenance_tags
                for op in preambul_ops
                if op.action is not StructuralAction.META
            )
            if old_has_numbered_item_witness and preambul_uses_premarker_title_recovery:
                old_shape = [(op.action, op.target.path) for op in old_format_ops]
                preambul_shape = [(op.action, op.target.path) for op in preambul_ops]
                if old_shape != preambul_shape:
                    return [
                        replace(
                            op,
                            provenance_tags=(*op.provenance_tags, numbered_item_rule_id),
                            witness_rule_id=op.witness_rule_id or numbered_item_rule_id,
                        )
                        for op in old_format_ops
                    ]
            preambul_meta_count = sum(1 for op in preambul_ops if op.action is StructuralAction.META)
            old_meta_count = sum(1 for op in old_format_ops if op.action is StructuralAction.META)
            if old_meta_count < preambul_meta_count:
                preferred_rule_id = (
                    numbered_item_rule_id
                    if old_has_numbered_item_witness and _substantive_op_count(old_format_ops) == 1
                    else rule_id
                )
                return [
                    replace(
                        op,
                        provenance_tags=(*op.provenance_tags, preferred_rule_id),
                        witness_rule_id=op.witness_rule_id or preferred_rule_id,
                    )
                    for op in old_format_ops
                ]
            preambul_shape = [(op.action, op.target.path) for op in preambul_ops]
            old_shape = [(op.action, op.target.path) for op in old_format_ops]
            if old_has_numbered_item_witness and old_shape != preambul_shape:
                return [
                    replace(
                        op,
                        provenance_tags=(*op.provenance_tags, numbered_item_rule_id),
                        witness_rule_id=op.witness_rule_id or numbered_item_rule_id,
                    )
                    for op in old_format_ops
                ]
            preambul_payload_len = sum(
                len(op.payload.text) for op in preambul_ops if op.payload is not None
            )
            old_payload_len = sum(
                len(op.payload.text) for op in old_format_ops if op.payload is not None
            )
            if preambul_shape != old_shape or old_payload_len <= preambul_payload_len:
                return preambul_ops
            return [
                replace(
                    op,
                    provenance_tags=(*op.provenance_tags, rich_payload_rule_id),
                    witness_rule_id=op.witness_rule_id or rich_payload_rule_id,
                )
                for op in old_format_ops
            ]
        return [
            replace(
                op,
                provenance_tags=(*op.provenance_tags, rule_id),
                witness_rule_id=op.witness_rule_id or rule_id,
            )
            for op in old_format_ops
        ]

    # Detect format by content: muutmisseadus uses paragrahv-per-target-act,
    # everything else (old tyviseadus, muutmismaarus, maarus) uses flat HTMLKonteiner
    # NOTE: deep search via .iter() — chapter-nested paragrahvs (sisu>peatykk>paragrahv)
    # were missed by the original shallow sisu-direct-children check.
    has_paragrahv = any(
        (el.tag.split("}")[-1] if "}" in el.tag else el.tag) == "paragrahv"
        for sisu in root.iter()
        if (sisu.tag.split("}")[-1] if "}" in sisu.tag else sisu.tag) == "sisu"
        for el in sisu.iter()
    )

    if has_paragrahv:
        parsed_ops = _parse_muutmisseadus_ops(
            root,
            source_id,
            root_ns,
            target_title=target_title,
            adjudications_out=adjudications_out,
        )
    else:
        old_format_ops = _parse_old_format_amendment_ops(
            root,
            source_id,
            target_title,
            ref_effective=ref_effective,
            has_earlier_same_act_slice=has_earlier_same_act_slice,
            adjudications_out=adjudications_out,
            commencement=commencement,
        )
        preambul_ops = _parse_preambul_single_target_ops(
            root,
            source_id,
            root_ns,
            target_title,
            adjudications_out=adjudications_out,
        )
        parsed_ops = (
            _prefer_old_format_html_parser(preambul_ops, old_format_ops)
            if preambul_ops and old_format_ops
            else preambul_ops or old_format_ops
        )
    if has_paragrahv and target_title:
        plain_paragraph_ops = _parse_muutmisseadus_plain_paragraph_item_ops(
            root,
            source_id,
            root_ns,
            target_title=target_title,
        )
        if (
            plain_paragraph_ops
            and any(op.action is not StructuralAction.META for op in plain_paragraph_ops)
            and _substantive_op_count(plain_paragraph_ops) > _substantive_op_count(parsed_ops)
        ):
            parsed_ops = plain_paragraph_ops
    if has_paragrahv and target_title and (
        not parsed_ops or all(op.action is StructuralAction.META for op in parsed_ops)
    ):
        parenthesized_target_ops = _parse_parenthesized_target_html_block_ops(
            root,
            source_id,
            target_title,
        )
        if parenthesized_target_ops and any(op.action is not StructuralAction.META for op in parenthesized_target_ops):
            parsed_ops = parenthesized_target_ops
    if not has_paragrahv and target_title and (
        not parsed_ops or all(op.action is StructuralAction.META for op in parsed_ops)
    ):
        plain_paragraph_ops = _parse_flat_html_plain_paragraph_item_ops(
            root,
            source_id,
            target_title=target_title,
        )
        if plain_paragraph_ops and any(op.action is not StructuralAction.META for op in plain_paragraph_ops):
            parsed_ops = plain_paragraph_ops
    if not parsed_ops and has_paragrahv and target_title:
        html_blocks: list[str] = []
        for el in root.iter():
            tag = el.tag.split("}")[-1] if "}" in el.tag else el.tag
            if tag == "HTMLKonteiner" and el.text:
                html_blocks.append(el.text)
        if html_blocks:
            parsed_ops, _ = _tr_old_format_collect_nested_direct_target_ops(
                full_html="\n".join(html_blocks),
                source_id=source_id,
                target_title=target_title,
                seq_start=1,
                adjudications_out=adjudications_out,
            )
    target_section_labels = _extract_old_format_target_section_labels(root, target_title)
    has_old_format_provenance = any(
        any(tag.startswith("old_format_amendment_section:") for tag in op.provenance_tags)
        for op in parsed_ops
    )
    if (
        has_old_format_provenance
        and has_earlier_same_act_slice
        and not commencement.unresolved
        and not _old_format_target_has_ref_owned_slice(
            target_section_labels=target_section_labels,
            item_effects=commencement.items,
            section_effects=commencement.sections,
            ref_effective=ref_effective,
        )
    ):
        _record_old_format_ref_slice_filtered_ops(
            parsed_ops,
            adjudications_out=adjudications_out,
            target_section_labels=target_section_labels,
            ref_effective=ref_effective,
        )
        parsed_ops = []
    parsed_ops = _apply_old_format_commencement_effects(
        commencement,
        parsed_ops,
        target_section_labels=target_section_labels,
        fallback_effective=ref_effective,
    )
    if has_old_format_provenance:
        parsed_ops = _apply_new_format_default_slice_effects(
            root,
            parsed_ops,
            fallback_effective=ref_effective,
        )
    parsed_ops = _mark_no_target_out_of_body_ops(parsed_ops)
    _augment_global_text_replace_exclusions(parsed_ops)
    parsed_ops = _compose_global_text_replaces_into_later_payloads(parsed_ops)
    if cross_act_transitional_ops:
        parsed_ops = _merge_frontloaded_ops(parsed_ops, cross_act_transitional_ops)
    leading_ops = [*generic_minister_ops, *generic_ministry_ops]
    if leading_ops:
        final_ops = _merge_frontloaded_ops(leading_ops, parsed_ops)
    else:
        final_ops = parsed_ops
    final_ops = _record_unlowered_cross_act_transitional_repeals(
        adjudications_out,
        cross_act_unlowered_repeals,
        final_ops=final_ops,
        source_id=source_id,
        target_title=target_title,
    )
    _emit_unrecognized_source_shape_if_zero_ops(
        adjudications_out,
        parsed_ops=final_ops,
        xml_bytes=xml_bytes,
        root=root,
        source_id=source_id,
    )
    return final_ops


def _space_flexible_literal(text: str) -> str:
    return r"\s+".join(re.escape(part) for part in re.split(r"\s+", text.strip()) if part)


@lru_cache(maxsize=512)
def _ee_cross_act_repeal_re(target_title: str) -> "re.Pattern[str] | None":
    title_pattern = _space_flexible_literal(target_title)
    if not title_pattern:
        return None
    return re.compile(
        r"(?<!\w)" + title_pattern
        + r"(?P<title_tail>[”\"']?\s+)(?P<instruction>§\s*[" + _EE_DASH_CLASS + r"]d\s+"
        + r"(?P<labels>.{1,1600}?)\s+(?P<verb>tunnistatakse\s+kehtetuks)\b)",
        re.IGNORECASE,
    )


_EE_CROSS_ACT_REPEAL_GROUP_SEPARATOR_RE = compile_classifier_regex(
    r"\s{0,3},\s{0,3}(?=§)|\s{1,3}(?:ja|ning)\s{1,3}(?=§)",
    re.IGNORECASE,
    classifier_id="estonia.grafter.cross_act_repeal.group_separator",
    enable_prefilter=False,
)
_EE_CROSS_ACT_REPEAL_SUBSECTION_MARKER_RE = compile_classifier_regex(
    r" l[oõ]iked? ",
    re.IGNORECASE,
    classifier_id="estonia.grafter.cross_act_repeal.subsection_marker",
    enable_prefilter=False,
)
_EE_CROSS_ACT_REPEAL_CHILD_MARKER_RE = compile_classifier_regex(
    r"\bl[oõ]i(?:ge|ked|ke|kes|kest|gete)\b|\bpunkt(?:i|id|e)?\b",
    re.IGNORECASE,
    classifier_id="estonia.grafter.cross_act_repeal.child_marker",
    enable_prefilter=False,
)
# The citation must occupy the complete text before the quoted title.
# Additional words can qualify the date or applicability of the repeal.



def _ee_has_complete_repeal_citation(prefix: str, after_title: str) -> bool:
    """Bind the supplied title to the entire citation before a repeal list."""
    if not prefix:
        return not after_title.strip()
    opening = prefix[-1]
    if opening not in ('„', '"') or after_title.strip() != {'„': '”', '"': '"'}[opening]:
        return False
    citation = prefix[:-1]
    # lawvm-regex: owning_parser — consume the regulation citation ending at the opening title quote.
    return not citation or ee_complete_genitive_regulation_citation(citation)


def _ee_cross_act_repeal_targets(text: str) -> tuple[LegalAddress, ...]:
    """Read the complete section/subsection list, or leave the targets unknown."""
    groups = _EE_CROSS_ACT_REPEAL_GROUP_SEPARATOR_RE.split(_normalize_ee_parse_text(text))
    sections = _parse_complete_ee_label_list(groups[0])
    if not sections:
        return ()
    targets = [LegalAddress(path=(("section", label),)) for label in sections]
    for group in groups[1:]:
        if group.lower().startswith("§–d "):
            labels = _parse_complete_ee_label_list(group[4:])
            if not labels:
                return ()
            targets.extend(LegalAddress(path=(("section", label),)) for label in labels)
            continue
        # lawvm-regex: owning_parser — separates the section citation from its subsection list.
        marker = _EE_CROSS_ACT_REPEAL_SUBSECTION_MARKER_RE.search(group)
        if marker is None:
            return ()
        sections = _parse_complete_ee_label_list(group[1:marker.start()].strip())
        labels = _parse_complete_ee_label_list(group[marker.end():])
        if not sections or len(sections) != 1 or not labels:
            return ()
        targets.extend(
            LegalAddress(path=(("section", sections[0]), ("subsection", label))) for label in labels
        )
    return tuple(dict.fromkeys(targets))


@dataclass(frozen=True)
class _EECrossActTransitionalRepealClause:
    """One source paragraph and the instruction an alternate lowerer may have read."""

    witness: str
    instruction: str
    reason: str
    amendment_section: str = ""
    targets: tuple[LegalAddress, ...] = ()
    flattened_instruction: str = ""
    quote_context: str = ""


def _ee_cross_act_repeal_paragraphs(
    node: XmlElement, amendment_section: str = "",
) -> Iterator[tuple[str, str]]:
    """Yield individual XML body paragraphs with their enclosing amendment section."""
    tag = node.tag.rsplit("}", 1)[-1]
    if tag == "paragrahv":
        amendment_section = next(
            (str(child.text or "").strip() for child in node if child.tag.rsplit("}", 1)[-1] == "paragrahvNr"),
            "",
        )
    if tag == "tavatekst":
        yield " ".join(" ".join(node.itertext()).split()), amendment_section
        return
    for child in node:
        yield from _ee_cross_act_repeal_paragraphs(child, amendment_section)


def _ee_statute_children(node: XmlElement | None, local_name: str) -> tuple[XmlElement, ...]:
    if node is None:
        return ()
    return tuple(child for child in node if child.tag.rsplit("}", 1)[-1] == local_name)


def _ee_statute_child(node: XmlElement | None, local_name: str) -> XmlElement | None:
    children = _ee_statute_children(node, local_name)
    if len(children) != 1 or children[0].tag != _ns(NS_BASE, local_name):
        return None
    return children[0]


def _ee_statute_text(node: XmlElement | None, local_name: str) -> str:
    child = _ee_statute_child(node, local_name)
    return " ".join((child.text or "").split()) if child is not None and not len(child) else ""


def _ee_statute_title(root: XmlElement) -> str:
    names = _ee_statute_child(root, "aktinimi")
    return _ee_statute_text(_ee_statute_child(names, "nimi"), "pealkiri")


def _ee_statute_record_date(record: XmlElement | None, field: str) -> date | None:
    if record is None or _ee_statute_child(record, field) is None:
        return None
    return _ee_published_regulation_day(record, _ns(NS_BASE, field))


def _ee_publication_aktviide(publication: XmlElement | None) -> str:
    reference = _ee_statute_text(publication, "aktViide")
    ident = normalize_aktviide(reference)
    if ident.isascii() and ident.isdecimal() and reference in {
        ident, f"https://www.riigiteataja.ee/akt/{ident}", f"http://www.riigiteataja.ee/akt/{ident}",
    }:
        return ident
    return ""


_EE_PRINTED_STATUTE_IMPRINT_FIELDS = ("RTosa", "RTaasta", "RTnr", "RTartikkel")


@dataclass(frozen=True, slots=True)
class _EEStatuteImprint:
    journal: str
    year: str
    issue: str
    article: str

    @classmethod
    def read(cls, locator: str, journal: str = "") -> "_EEStatuteImprint | None":
        lead, comma, tail = locator.partition(", ")
        issue, second_comma, article = tail.partition(", ")
        full_journal, space, year = lead.rpartition(" ")
        if not space:
            full_journal, year = journal, lead
        if not (comma and second_comma and full_journal and year and issue and article):
            return None
        return cls(full_journal, year, issue, article)

    def fields(self) -> tuple[tuple[str, str], ...]:
        return tuple(zip(
            _EE_PRINTED_STATUTE_IMPRINT_FIELDS, (self.journal, self.year, self.issue, self.article), strict=True,
        ))


def _ee_statute_publication_claims(
    publication: XmlElement, imprint: _EEStatuteImprint,
) -> bool:
    """Keep a malformed claimant when none of its printed fields excludes the cited edition."""
    for name, expected in imprint.fields():
        fields = _ee_statute_children(publication, name)
        if fields and not any(
            expected in {(field.text or "").strip(), " ".join("".join(field.itertext()).split())}
            for field in fields
        ):
            return False
    return True


def _ee_prior_amendment_scope(
    root: XmlElement, raw: bytes, ident: str, target_title: str, original_locator: str,
) -> bool:
    """Check a prior published omnibus chapeau against its own authored work section."""
    body = _ee_statute_child(root, "sisu")
    content = _ee_statute_child(_ee_statute_child(body, "sisuTekst"), "HTMLKonteiner")
    if content is None or len(content) or not content.text:
        return False
    document = etree.HTML(content.text)
    html_body = document.find("body") if document is not None else None
    if html_body is None:
        return False
    prefix_text: list[str] = []
    sections: list[str] = []
    for paragraph in html_body:
        if paragraph.tag == "p" and len(paragraph) == 1 and not (paragraph.text or "").strip():
            marker = paragraph[0]
            label, dot, title = " ".join((marker.text or "").split()).partition(". ")
            number = label.removeprefix("§ ")
            side = " ".join((marker.tail or "").split())
            citation, suffix, ending = side.removeprefix("(").partition(")")
            if (
                ee_source_work_names_target(
                    title.replace("- ja ", " ja "), target_title.replace("- ja ", " ja "),
                )
                and marker.tag == "b" and not marker.attrib and not len(marker)
                and label.startswith("§ ") and number.isascii() and number.isdecimal() and dot
                and side.startswith("(") and suffix and ending == " tehakse järgmised muudatused:"
                and _is_printed_journal_citation(citation)
                and citation.partition("; ")[0] == original_locator
                and not _has_unclosed_payload_quote_after_formula(" ".join(prefix_text))
            ):
                sections.append(number)
        prefix_text.append(" ".join("".join(str(part) for part in paragraph.itertext()).split()))
    if len(sections) != 1:
        return False
    return any(
        op.action is not StructuralAction.META
        and _old_format_provenance_value(op, "old_format_amendment_section:") == sections[0]
        for op in parse_ee_amendment_ops(raw, f"ee/{ident}", target_title=target_title)
    )


def _ee_statute_publication_history_matches(
    raw: bytes | None, target_title: str, citation: str, source_enacted: date | None,
    read_prior_publication: Callable[[str], bytes | None] | None,
) -> bool:
    """Bind the cited edition and prior amendments to independently archived originals."""
    if raw is None or source_enacted is None or read_prior_publication is None or not _is_printed_journal_citation(citation):
        return False
    try:
        root = ET.fromstring(raw)
    except ET.ParseError:
        return False
    meta = _ee_statute_child(root, "metaandmed")
    if (
        root.tag != _ns(NS_BASE, "oigusakt")
        or _ee_statute_title(root).casefold() != target_title.casefold()
        or _ee_statute_text(meta, "dokumentLiik") != "seadus"
    ):
        return False
    original_locator, *later_locators = citation.split("; ")
    original = _EEStatuteImprint.read(original_locator)
    if original is None:
        return False
    original_record = _ee_statute_child(meta, "vastuvoetud")
    later_records = _ee_statute_children(root, "muutmismarge")

    def independently_published(record: XmlElement | None, imprint: _EEStatuteImprint, *, origin: bool) -> bool:
        publication = _ee_statute_child(record, "avaldamismarge")
        if any(_ee_statute_text(publication, field) != value for field, value in imprint.fields()):
            return False
        ident = _ee_publication_aktviide(publication)
        adoption = _ee_statute_record_date(record, "aktikuupaev")
        effective = _ee_statute_record_date(record, "joustumine")
        if not ident or adoption is None or effective is None or not adoption <= effective < source_enacted:
            return False
        original_bytes = read_prior_publication(ident)
        if not original_bytes:
            return False
        try:
            published = ET.fromstring(original_bytes)
        except ET.ParseError:
            return False
        published_meta = _ee_statute_child(published, "metaandmed")
        printed = _ee_statute_child(published_meta, "avaldamismarge")
        day = _ee_statute_record_date(printed, "avaldamineKuupaev")
        if (
            published.tag != _ns(NS_BASE, "oigusakt")
            or _ee_statute_text(published_meta, "globaalID") != ident
            or _ee_publication_aktviide(printed) != ident
            or _ee_statute_text(published_meta, "dokumentLiik") != "seadus"
            or _ee_statute_text(published_meta, "tekstiliik") not in {"algtekst", "algtekst-terviktekst"}
            or _ee_statute_record_date(_ee_statute_child(published_meta, "vastuvoetud"), "aktikuupaev") != adoption
            or day is None or str(day.year) != imprint.year or not adoption <= day <= effective
            or (
                _ee_statute_children(printed, "RTaasta")
                and _ee_statute_text(printed, "RTaasta") != imprint.year
            )
            or any(_ee_statute_text(printed, field) != value for field, value in imprint.fields() if field != "RTaasta")
        ):
            return False
        if origin:
            return _ee_statute_title(published).casefold() == target_title.casefold()
        return _ee_prior_amendment_scope(published, original_bytes, ident, target_title, original_locator)

    origin_id = _ee_publication_aktviide(_ee_statute_child(original_record, "avaldamismarge"))
    if not independently_published(original_record, original, origin=True):
        return False
    for locator in later_locators:
        imprint = _EEStatuteImprint.read(locator, original.journal)
        if imprint is None:
            return False
        claimants = [
            note for note in later_records
            if any(
                _ee_statute_publication_claims(publication, imprint)
                for publication in _ee_statute_children(note, "avaldamismarge")
            )
        ]
        if len(claimants) != 1 or claimants[0].tag != _ns(NS_BASE, "muutmismarge"):
            return False
        record = claimants[0]
        identifier = _ee_publication_aktviide(_ee_statute_child(record, "avaldamismarge"))
        if not identifier or identifier == origin_id or any(
            normalize_aktviide(reference.text or "") == identifier
            for note in later_records if note is not record
            for publication in _ee_statute_children(note, "avaldamismarge")
            for reference in _ee_statute_children(publication, "aktViide")
        ):
            return False
        if not independently_published(record, imprint, origin=False):
            return False
    return True


def _ee_statutory_dated_repeal_witness(paragraph: XmlElement) -> tuple[str, bool]:
    """Keep a publisher's superscript distinct from unmarked adjacent decimal tokens."""
    to_superscript = str.maketrans({
        digit: chr(point) for point, digit in _EE_SUPERSCRIPT_DIGIT_TRANSLATION.items()
    })
    parts = [paragraph.text or ""]
    for child in paragraph:
        digits = child.text or ""
        if (
            child.tag != _ns(NS_BASE, "sup") or len(child) or not digits.isascii()
            or not digits.isdecimal() or not parts[-1][-1:].isdecimal()
        ):
            return " ".join(" ".join(paragraph.itertext()).split()), False
        parts.extend((digits.translate(to_superscript), child.tail or ""))
    return " ".join("".join(parts).split()), True


def _ee_statutory_repeal_parser_operand(operand: str) -> str | None:
    """Project a marked suffix into the existing list extractor's digit syntax."""
    parts = []
    marked = False
    for index, char in enumerate(operand):
        digit = _EE_SUPERSCRIPT_DIGIT_TRANSLATION.get(ord(char))
        if digit is None:
            if marked and char.isdecimal():
                return None
            parts.append(char)
        else:
            if not marked:
                if index == 0 or not operand[index - 1].isdecimal():
                    return None
                parts.append(" ")
            parts.append(digit)
        marked = digit is not None
    return "".join(parts)


def _ee_statutory_disjoint_commencement(clause: str, repeal_section: str) -> bool:
    prefix = "käesoleva seaduse § "
    text = clause.casefold()
    if not text.startswith(prefix) or not text.endswith("."):
        return False
    label, _, rest = text[len(prefix):-1].partition(" ")
    if not label.isascii() or not label.isdecimal() or int(label) == int(repeal_section):
        return False
    if rest.startswith(("lõige ", "lõiget ")):
        _, _, remainder = rest.partition(" ")
        subsection, _, rest = remainder.partition(" ")
        if not subsection.isascii() or not subsection.isdecimal():
            return False
    if rest.startswith("jõustub "):
        term = rest.removeprefix("jõustub ")
        return term == "kümnendal päeval pärast riigi teatajas avaldamist" or bool(
            _exact_old_format_commencement_date(term)
        )
    condition, end, trailer = rest.removeprefix("kohaldatakse üksnes ").partition(" nõusolekul")
    return rest.startswith("kohaldatakse üksnes ") and bool(end) and not trailer and condition.isalpha()


def _ee_plain_statutory_signature(html: str) -> bool:
    document = etree.HTML(html)
    body = document.find("body") if document is not None else None
    if body is None or len(body) != 1 or body[0].tag != "table" or body[0].get("summary") != "allkiri":
        return False
    if [node.tag for node in body.iterdescendants()] != ["table", "tbody", "tr", "td", "td", "b"]:
        return False
    signature = next(body.iter("b"))
    if any((node.text or "").strip() for node in body.iter() if node is not signature):
        return False
    if any((node.tail or "").strip() for node in body.iter()):
        return False
    office = "Riigikogu esimees "
    wording = " ".join((signature.text or "").split())
    names = wording.removeprefix(office).split()
    return wording.startswith(office) and 2 <= len(names) <= 4 and all(
        name[0].isupper() and name.replace("-", "").isalpha() for name in names
    )


def _ee_staged_statutory_repeals(
    root: XmlElement,
    source: OperationSource,
    target_source_xml: bytes | None,
    read_prior_publication: Callable[[str], bytes | None] | None,
) -> tuple[list[LegalOperation], list[_EECrossActTransitionalRepealClause]]:
    """Read an independently cited provision repeal before the same act's termination."""
    prefix = f"{{{NS_BASE}}}"
    title = " ".join(source.title.casefold().split())
    if root.tag != f"{prefix}oigusakt" or not title.endswith("seadus"):
        return [], []
    genitive_title = title + "e"
    body = _ee_statute_child(root, "sisu")
    source_metadata = _ee_statute_child(root, "metaandmed")
    if body is None or _ee_statute_text(source_metadata, "dokumentLiik") != "seadus":
        return [], []
    source_enacted = _ee_statute_record_date(_ee_statute_child(source_metadata, "vastuvoetud"), "aktikuupaev")
    sections = (
        (section, chapter)
        for chapter in body.findall(f"{prefix}peatykk")
        for section in chapter.findall(f"{prefix}paragrahv")
    )
    ops: list[LegalOperation] = []
    unlowered: list[_EECrossActTransitionalRepealClause] = []
    observed: list[_EECrossActTransitionalRepealClause] = []

    def no_outer_prose(node: XmlElement) -> bool:
        return not (node.text or "").strip() and not any((child.tail or "").strip() for child in node)

    def closed_children(node: XmlElement, *local_names: str) -> bool:
        return no_outer_prose(node) and [child.tag for child in node] == [f"{prefix}{name}" for name in local_names]

    def printed_number_agrees(node: XmlElement, number_element: str, display: str) -> bool:
        number = node.find(f"{prefix}{number_element}")
        printed = node.find(f"{prefix}kuvatavNr")
        return (
            number is not None and printed is not None and not len(number) and not len(printed)
            and number.text is not None and number.text.isascii() and number.text.isdecimal()
            and printed.text == display.format(number.text)
        )

    def numbered_paragraphs(
        section: XmlElement, *labels: str, allow_signature: bool = False,
    ) -> tuple[XmlElement, ...]:
        if not closed_children(section, "paragrahvNr", "kuvatavNr", "paragrahvPealkiri", *("loige" for _ in labels)):
            return ()
        result = []
        for row, label in zip(section[3:], labels, strict=True):
            if allow_signature and closed_children(row, "loigeNr", "kuvatavNr", "sisuTekst", "sisuTekst"):
                signature = row[3]
                if (
                    not closed_children(signature, "HTMLKonteiner") or len(signature[0])
                    or not _ee_plain_statutory_signature(signature[0].text or "")
                ):
                    return ()
            elif not closed_children(row, "loigeNr", "kuvatavNr", "sisuTekst"):
                return ()
            if row[0].text != label or not printed_number_agrees(row, "loigeNr", "({})") or not closed_children(row[2], "tavatekst"):
                return ()
            result.append(row[2][0])
        return tuple(result)

    def final_commencement(section: XmlElement, chapter: XmlElement, section_label: str) -> str:
        # The final commencement section can amend the local dates. Read all
        # of its physical clauses and recognize only complete disjoint scopes.
        if chapter is not body[-1] or len(chapter) < 5 or chapter[-2] is not section:
            return ""
        final = chapter[-1]
        if (
            _ee_statute_text(final, "paragrahvPealkiri") != "Seaduse jõustumine"
            or not printed_number_agrees(final, "paragrahvNr", "§ {}.")
            or _ee_statute_text(final, "paragrahvNr") != str(int(section_label) + 1)
        ):
            return ""
        for other_chapter in body:
            for sibling in other_chapter.findall(f"{prefix}paragrahv"):
                if sibling is final:
                    continue
                heading = _ee_statute_text(sibling, "paragrahvPealkiri")
                if heading == "Seaduse jõustumine":
                    return ""
                if heading == "Seaduse rakendamine":
                    for text, _label in _ee_cross_act_repeal_paragraphs(sibling):
                        scoped = text.casefold().removeprefix("käesoleva seaduse ")
                        if any(
                            target.path[:1] == (("section", section_label),)
                            for target in _extract_multiple_explicit_targets(scoped)
                        ):
                            return ""
        rows = numbered_paragraphs(final, *(str(i) for i in range(1, len(final) - 2)), allow_signature=True)
        if not rows or any(len(row) for row in rows):
            return ""
        ordinary = " ".join((rows[0].text or "").split()).casefold()
        prefix_text = "käesolev seadus jõustub "
        if not ordinary.startswith(prefix_text) or not ordinary.endswith("."):
            return ""
        effective = _exact_old_format_commencement_date(ordinary[len(prefix_text):-1])
        for paragraph in rows[1:]:
            if not _ee_statutory_disjoint_commencement(" ".join((paragraph.text or "").split()), section_label):
                return ""
        return effective

    for section, chapter in sections:
        section_heading = section.find(f"{prefix}paragrahvPealkiri")
        if section_heading is None or section_heading.text != "Seaduse kehtetuks tunnistamine":
            continue
        subsections = section.findall(f"{prefix}loige")
        paragraphs = [
            row.findall(f"{prefix}sisuTekst/{prefix}tavatekst")
            for row in subsections
        ]
        if len(paragraphs) != 2 or any(len(rows) != 1 for rows in paragraphs):
            continue
        first, last = (rows[0] for rows in paragraphs)
        witness, valid_markers = _ee_statutory_dated_repeal_witness(first)
        whole = " ".join((last.text or "").split())
        citation, separator, directive = witness.partition(" §")
        work, opening, printed_journal = citation.partition(" (")
        if not separator or work.casefold() != genitive_title or " alates " not in directive:
            continue
        operand = "§" + directive
        if not _normalize_ee_parse_text(operand).startswith("§–d "):
            continue
        members, repeal, _ = operand.partition(" tunnistatakse kehtetuks ")
        if not repeal:
            continue
        journal = printed_journal[:-1] if opening and printed_journal.endswith(")") else ""
        # The grammar's normalized space-plus-digit form can represent a
        # superscript reconstructed by older extractors. Here the marks are
        # physically available, so bare adjacent numbers remain ambiguous.
        member_tokens = _normalize_ee_parse_text(members).split()
        unmarked_suffix = any(left[-1].isdigit() and right[0].isdecimal() for left, right in pairwise(member_tokens))
        parser_operand = _ee_statutory_repeal_parser_operand(operand)
        section_label = section.findtext(f"{prefix}paragrahvNr", "")
        clause = _EECrossActTransitionalRepealClause(
            witness=witness, instruction=operand, reason="statutory_repeal_publication_unproved",
            amendment_section=section_label,
        )
        observed.append(clause)
        chapter_heading = chapter.find(f"{prefix}peatykkPealkiri")
        if (
            chapter_heading is None or chapter_heading.text != "RAKENDUSSÄTTED"
            or len(chapter_heading) or len(section_heading)
            or _ee_statute_text(source_metadata, "globaalID") != source.statute_id.removeprefix("ee/")
            or not closed_children(root, "metaandmed", "aktinimi", "sisu")
            or not closed_children(body, *("peatykk" for _ in body))
            or not closed_children(
                chapter, "peatykkNr", "kuvatavNr", "peatykkPealkiri",
                *("paragrahv" for _ in chapter.findall(f"{prefix}paragrahv")),
            )
            or not printed_number_agrees(chapter, "peatykkNr", "{}. peatükk")
            or not printed_number_agrees(section, "paragrahvNr", "§ {}.")
            or not numbered_paragraphs(section, "1", "2")
            or len(last) or not valid_markers or unmarked_suffix or parser_operand is None
            or len(_normalize_ee_parse_text(operand)) != len(operand)
        ):
            unlowered.append(replace(clause, reason="statutory_repeal_source_frame_unproved"))
            continue
        ordinary = final_commencement(section, chapter, section_label)
        published_ordinary = _ee_statute_record_date(
            _ee_statute_child(source_metadata, "kehtivus"), "kehtivuseAlgus",
        )
        if (
            not ordinary or source_enacted is None or ordinary < source_enacted.isoformat()
            or published_ordinary is None or ordinary != published_ordinary.isoformat()
        ):
            unlowered.append(replace(clause, reason="statutory_repeal_temporal_frame_unread"))
            continue
        whole_prefix = f"{title} tunnistatakse kehtetuks "
        normalized_whole = whole.casefold().rstrip(".")
        whole_date = _extract_clause_local_effective_date(
            normalized_whole.removeprefix(whole_prefix), whole=True,
        ) if normalized_whole.startswith(whole_prefix) else ""
        candidates = extract_ee_ops(parser_operand, source, seq_start=len(ops) + 1)
        if not whole_date or not candidates or any(
            op.action is not StructuralAction.REPEAL or op.target.leaf_kind() != "section"
            or op.target.depth() != 1 or op.source is None
            or not ordinary <= op.source.effective < whole_date
            for op in candidates
        ):
            unlowered.append(replace(clause, reason="statutory_repeal_temporal_frame_unread"))
            continue
        if not _ee_statute_publication_history_matches(
            target_source_xml, source.title, journal, source_enacted, read_prior_publication,
        ):
            unlowered.append(clause)
            continue
        ops.extend(
            replace(
                op,
                source=replace(op.source or source, raw_text=witness),
                raw_text=witness,
                witness_rule_id=_EE_CROSS_ACT_TRANSITIONAL_SECTION_REPEAL_RULE,
            )
            for op in candidates
        )
        unlowered.append(_EECrossActTransitionalRepealClause(
            witness=whole, instruction=whole, reason="whole_act_repeal_requires_statute_lifecycle",
            amendment_section=section_label,
        ))
    if len(observed) > 1:
        unlowered.extend(
            replace(clause, reason="statutory_repeal_source_frame_ambiguous") for clause in observed
        )
        return [], unlowered
    return ops, unlowered


def _parse_cross_act_transitional_section_repeals(
    root: XmlElement,
    *,
    source_id: str,
    target_title: str,
    target_source_xml: bytes | None = None,
    read_prior_publication: Callable[[str], bytes | None] | None = None,
) -> tuple[list[LegalOperation], tuple[_EECrossActTransitionalRepealClause, ...]]:
    """Read complete act-named repeal instructions within individual paragraphs."""
    pattern = _ee_cross_act_repeal_re(target_title)
    if pattern is None:
        return [], ()
    source = OperationSource(statute_id=source_id, title=target_title)
    ops, unlowered = _ee_staged_statutory_repeals(root, source, target_source_xml, read_prior_publication)
    for amendment_section, paragraphs in groupby(_ee_cross_act_repeal_paragraphs(root), key=lambda row: row[1]):
        witnesses = [text for text, _section in paragraphs]
        if not any(pattern.search(text) for text in witnesses):
            continue
        # Quotes may span sibling paragraphs. Their scope suppresses an
        # operation, but the act citation and repeal verb must be in one
        # paragraph and its own wording supplies any exceptions.
        source_context = "\n".join(witnesses)
        masked = _ee_mask_quoted_spans(source_context)
        offset = 0
        unmatched_open_quote = False
        for witness in witnesses:
            start = offset
            paragraph = masked[start:start + len(witness)]
            surface = _ee_instruction_surface(paragraph)
            offset += len(witness) + 1
            for match in pattern.finditer(witness):
                labels_surface = match["labels"]
                reason = ""
                targets: tuple[LegalAddress, ...] = ()
                prefix = surface[:match.start("instruction")]
                if (
                    unmatched_open_quote
                    or not surface[match.start("verb"):match.end("verb")].strip()
                    or any(quote in prefix for quote in '„“”"«»')
                ):
                    reason = "quoted_or_payload_repeal"
                elif _ee_exception_gate_residual(surface, source, 1, "repeal") is not None:
                    reason = (
                        "exception_in_provision_list"
                        if _ee_exception_gate_residual(labels_surface, source, 1, "repeal") is not None
                        else "exception_in_governing_clause"
                    )
                elif not _ee_has_complete_repeal_citation(witness[:match.start()], match["title_tail"]):
                    reason = "repeal_clause_prefix_unreadable"
                elif witness[match.end():].strip(" .;"):
                    reason = "repeal_clause_tail_unreadable"
                else:
                    targets = _ee_cross_act_repeal_targets(labels_surface)
                    if not targets:
                        reason = (
                            "subsection_or_item_scoped_repeal"
                            if _EE_CROSS_ACT_REPEAL_CHILD_MARKER_RE.search(labels_surface)
                            else "section_list_unreadable"
                        )
                    elif any(len(target.path) > 1 for target in targets):
                        reason = "subsection_or_item_scoped_repeal"
                if reason:
                    unlowered.append(_EECrossActTransitionalRepealClause(
                        witness=witness,
                        instruction=match["instruction"],
                        reason=reason,
                        amendment_section=amendment_section,
                        targets=targets,
                        flattened_instruction=source_context[start + match.start("instruction"):],
                        quote_context=source_context if reason == "quoted_or_payload_repeal" else "",
                    ))
                    continue
                for target in targets:
                    seq = len(ops) + 1
                    ops.append(
                        LegalOperation(
                            op_id=f"ee-cross-act-transitional-section-repeal-{seq}-{source_id}",
                            sequence=seq,
                            action=StructuralAction.REPEAL,
                            target=target,
                            source=replace(source, raw_text=witness),
                            provenance_tags=(
                                _EE_CROSS_ACT_TRANSITIONAL_SECTION_REPEAL_RULE,
                                f"target_title: {target_title}",
                            ),
                            witness_rule_id=_EE_CROSS_ACT_TRANSITIONAL_SECTION_REPEAL_RULE,
                        )
                    )
            unmatched_open_quote |= any(quote in paragraph for quote in '„“"«')
    return ops, tuple(unlowered)


def _record_unlowered_cross_act_transitional_repeals(
    adjudications_out: list[CompileAdjudication] | None,
    clauses: tuple[_EECrossActTransitionalRepealClause, ...],
    *,
    final_ops: list[LegalOperation],
    source_id: str,
    target_title: str,
) -> list[LegalOperation]:
    """Conserve complete outcomes for repeal clauses also seen by other lowerers."""
    if not clauses:
        return final_ops

    def normalized(text: str) -> str:
        return " ".join(_normalize_ee_parse_text(text).split()).casefold().rstrip(' .;,”»"')

    by_surface: dict[str, list[int]] = {}
    for index, op in enumerate(final_ops):
        if op.action is StructuralAction.REPEAL and op.witness_rule_id != _EE_CROSS_ACT_TRANSITIONAL_SECTION_REPEAL_RULE:
            by_surface.setdefault(normalized(op.raw_text or (op.source.raw_text if op.source else "")), []).append(index)
    source_occurrences = Counter((clause.amendment_section, normalized(clause.instruction)) for clause in clauses)
    rejected: set[int] = set()
    for clause in clauses:
        whole = normalized(clause.witness)
        instruction = normalized(clause.instruction)
        body = normalized(clause.witness[clause.witness.index(clause.instruction):])
        matching: set[int] = set()
        owned_targets: set[LegalAddress] = set()
        for key in {whole, instruction, body}:
            for index in by_surface.get(key, ()):
                op_section = _old_format_provenance_value(final_ops[index], "old_format_amendment_section:")
                if op_section and clause.amendment_section and op_section != clause.amendment_section:
                    continue
                matching.add(index)
                if key == whole or (op_section and op_section == clause.amendment_section):
                    owned_targets.add(final_ops[index].target)
        # The old amendment-section path can flatten later sibling text into
        # the candidate. It identifies an operation to withhold, never one
        # that proves the complete targets of the source paragraph.
        flattened = normalized(clause.flattened_instruction)
        if flattened and flattened != body and clause.amendment_section:
            matching.update(
                index for index in by_surface.get(flattened, ())
                if _old_format_provenance_value(final_ops[index], "old_format_amendment_section:")
                == clause.amendment_section
            )
        if (
            clause.targets
            and source_occurrences[(clause.amendment_section, instruction)] == 1
            and owned_targets == set(clause.targets)
            and all(final_ops[index].target in owned_targets for index in matching)
        ):
            continue
        rejected.update(matching)
        if adjudications_out is None:
            continue
        adjudications_out.append(
            CompileAdjudication(
                kind=_EE_CROSS_ACT_TRANSITIONAL_REPEAL_UNLOWERED_RULE,
                message=(
                    "The complete scope of this transitional repeal was not established, "
                    "so its repeal operations were withheld."
                ),
                source_statute=source_id,
                blocking=False,
                phase="parse",
                detail=diagnostic_detail(
                    rule_id=_EE_CROSS_ACT_TRANSITIONAL_REPEAL_UNLOWERED_RULE,
                    phase="parse",
                    family="cross_act_transitional_repeal",
                    blocking=False,
                    strict_disposition="block",
                    quirks_disposition=QuirksDisposition.RECORD,
                    reason="repeal_target_population_unproved" if clause.targets and matching else clause.reason,
                    target_title=target_title,
                    clause_snippet=clause.witness[:400],
                    clause_text=clause.witness,
                    quote_context=clause.quote_context,
                    withheld_op_ids=[final_ops[index].op_id for index in sorted(matching)],
                ),
            )
        )
    return [op for index, op in enumerate(final_ops) if index not in rejected]


def _parse_constitutional_review_ops(
    root: XmlElement,
    *,
    source_id: str,
    target_title: str,
    adjudications_out: list[CompileAdjudication] | None = None,
) -> list[LegalOperation] | None:
    """Handle Riigikohus constitutional-review judgments that invalidate provisions."""
    return _tr_parse_constitutional_review_ops(
        root,
        source_id=source_id,
        target_title=target_title,
        lookup_act_identity=lookup_ee_act_identity,
        adjudications_out=adjudications_out,
    )


def _parse_preambul_single_target_ops(
    root: XmlElement,
    source_id: str,
    ns_str: str,
    target_title: str,
    adjudications_out: list[CompileAdjudication] | None = None,
) -> list[LegalOperation]:
    """Handle single-target amendment acts expressed as preambul + one content block."""
    def _parse_synthetic_preambul_target(
        synthetic_root: XmlElement,
        synthetic_source_id: str,
        synthetic_ns_str: str,
        synthetic_target_title: str,
    ) -> list[LegalOperation]:
        default_ops = _parse_muutmisseadus_ops(
            synthetic_root,
            synthetic_source_id,
            synthetic_ns_str,
            synthetic_target_title,
            adjudications_out=adjudications_out,
        )
        plain_item_ops = _parse_muutmisseadus_plain_paragraph_item_ops(
            synthetic_root,
            synthetic_source_id,
            synthetic_ns_str,
            synthetic_target_title,
        )
        if len(plain_item_ops) > len(default_ops):
            return plain_item_ops
        return default_ops

    ops = _tr_parse_preambul_single_target_ops(
        root,
        source_id,
        ns_str,
        target_title,
        lookup_act_identity=lookup_ee_act_identity,
        tavatekst_text=lambda element, _ns_str: _element_text_with_bold_section_boundaries(element),
        parse_muutmisseadus_ops=_parse_synthetic_preambul_target,
        adjudications_out=adjudications_out,
    )
    normalized_ops: list[LegalOperation] = []
    for op in ops:
        source_text = op.provenance_tags[0] if op.provenance_tags else ""
        if source_text and _tr_is_out_of_body_appendix_or_note_clause(source_text):
            clause_text = re.split(
                r"\s+§\s*\d[\d\s_]*\.(?:\s|\x01)+",
                source_text,
                maxsplit=1,
                flags=re.IGNORECASE,
            )[0].strip()
            normalized_ops.append(
                LegalOperation(
                    op_id=f"ee-out-of-body-appendix-or-note-{op.sequence}-{source_id}",
                    sequence=op.sequence,
                    action=StructuralAction.META,
                    target=LegalAddress(path=()),
                    payload=IRNode(
                        kind=IRNodeKind.CONTENT,
                        text=clause_text,
                        attrs={"source_family": _EE_OUT_OF_BODY_APPENDIX_OR_NOTE_RULE},
                    ),
                    source=op.source,
                    provenance_tags=(
                        *op.provenance_tags,
                        _EE_OUT_OF_BODY_APPENDIX_OR_NOTE_RULE,
                    ),
                    witness_rule_id=_EE_OUT_OF_BODY_APPENDIX_OR_NOTE_RULE,
                )
            )
            continue
        if re.match(r"^määruse\s+preambul\s+sõnastatakse\b", source_text, re.IGNORECASE):
            normalized_ops.append(
                LegalOperation(
                    op_id=f"ee-preamble-clause-non-body-{op.sequence}-{source_id}",
                    sequence=op.sequence,
                    action=StructuralAction.META,
                    target=LegalAddress(path=()),
                    payload=IRNode(
                        kind=IRNodeKind.CONTENT,
                        text=source_text,
                        attrs={"source_family": _EE_PREAMBLE_CLAUSE_NON_BODY_RULE},
                    ),
                    source=op.source,
                    provenance_tags=(
                        *op.provenance_tags,
                        _EE_PREAMBLE_CLAUSE_NON_BODY_RULE,
                    ),
                    witness_rule_id=_EE_PREAMBLE_CLAUSE_NON_BODY_RULE,
                )
            )
            continue
        normalized_ops.append(op)
    return normalized_ops


def _parse_parenthesized_target_html_block_ops(
    root: XmlElement,
    source_id: str,
    target_title: str,
) -> list[LegalOperation]:
    """Recover flat HTML blocks whose top-level ``(N)`` slices target different acts."""
    if not target_title:
        return []

    def _plain_html(html: str) -> str:
        text = re.sub(r"<[^>]+>", " ", html)
        text = _html.unescape(text).replace("\xa0", " ")
        return re.sub(r"\s+", " ", text).strip()

    def _paragraphs(html: str) -> list[str]:
        return re.findall(r"<p\b[^>]*>.*?</p>", html, flags=re.IGNORECASE | re.DOTALL)

    def _split_top_blocks(html: str) -> list[list[str]]:
        blocks: list[list[str]] = []
        current: list[str] = []
        saw_top = False
        for para in _paragraphs(html):
            plain = _plain_html(para)
            if re.match(r"^\(\d+\)\s+", plain):
                if current:
                    blocks.append(current)
                current = [para]
                saw_top = True
                continue
            if current:
                current.append(para)
        if current:
            blocks.append(current)
        return blocks if saw_top else []

    def _is_target_block(first_para: str) -> bool:
        plain = _plain_html(first_para)
        header = re.sub(r"^\(\d+\)\s*", "", plain).strip()
        if not re.search(r"[„\"“][^„”“\"]+[”“\"]", header):
            return False
        if not re.search(
            r"\b(?:tehakse\s+järgmised\s+muudatused|muudetakse\s+järgmiselt)\b",
            header,
            re.IGNORECASE,
        ):
            return False
        return _title_matches_para(target_title, header) or _tr_old_format_section_matches_target(
            target_title,
            header,
        )

    def _out_of_body_clause(op_text: str) -> bool:
        return _tr_is_out_of_body_appendix_or_note_clause(op_text)

    ops: list[LegalOperation] = []
    global_seq = 1
    for el in root.iter():
        tag = el.tag.split("}")[-1] if "}" in el.tag else el.tag
        if tag != "HTMLKonteiner" or not el.text:
            continue
        for block in _split_top_blocks(el.text):
            if not block or not _is_target_block(block[0]):
                continue
            block_html = "\n".join(block)
            item_texts = parse_html_op_items(block_html)
            body_item_texts: list[str] = []
            meta_ops: list[LegalOperation] = []
            for item_text in item_texts:
                if re.match(r"^\(\d+\)\s+", item_text):
                    continue
                if _out_of_body_clause(item_text):
                    meta_ops.append(
                        LegalOperation(
                            op_id=f"ee-out-of-body-appendix-or-note-{global_seq}-{source_id}",
                            sequence=global_seq,
                            action=StructuralAction.META,
                            target=LegalAddress(path=()),
                            payload=IRNode(
                                kind=IRNodeKind.CONTENT,
                                text=item_text,
                                attrs={"source_family": _EE_OUT_OF_BODY_APPENDIX_OR_NOTE_RULE},
                            ),
                            source=OperationSource(
                                statute_id=source_id,
                                title=target_title,
                                raw_text=item_text[:200],
                            ),
                            provenance_tags=(
                                item_text[:200],
                                _EE_OUT_OF_BODY_APPENDIX_OR_NOTE_RULE,
                            ),
                            witness_rule_id=_EE_OUT_OF_BODY_APPENDIX_OR_NOTE_RULE,
                        )
                    )
                    global_seq += 1
                    continue
                body_item_texts.append(item_text)
            if not body_item_texts and not meta_ops:
                continue
            source = OperationSource(
                statute_id=source_id,
                title=target_title,
                raw_text=_plain_html(block[0])[:200],
            )
            lowered, global_seq, _last_section = _tr_old_format_lower_op_texts(
                body_item_texts,
                source,
                seq_start=global_seq,
                base_act_name=target_title,
            )
            tagged = [
                replace(
                    op,
                    provenance_tags=(
                        *op.provenance_tags,
                        _EE_PARENTHESIZED_TARGET_HTML_BLOCK_RULE,
                    ),
                    witness_rule_id=op.witness_rule_id or _EE_PARENTHESIZED_TARGET_HTML_BLOCK_RULE,
                )
                for op in lowered
            ]
            ops.extend([*tagged, *meta_ops])
    return ops


# Generic ministerial/ministry substitution acts mint global text_replace ops
# directly from a named amending mechanism (§107³ ministerial-title harmonisation
# and §105¹⁹/ministry-reorganisation name substitution).  They are real,
# specifically-owned families — give them stable witness ids so they are not
# ledger blind-spots.  ADDITIVE METADATA ONLY: assigned where the op otherwise
# carried no witness_rule_id; nothing else about the op changes.
_EE_GENERIC_MINISTER_TITLE_SUBSTITUTION_RULE = "ee_generic_minister_title_substitution"
_EE_GENERIC_MINISTRY_REORGANIZATION_RULE = "ee_generic_ministry_reorganization"

_GENERIC_MINISTER_TITLES: tuple[str, ...] = (
    "haridus- ja teadusminister",
    "justiitsminister",
    "kaitseminister",
    "keskkonnaminister",
    "kultuuriminister",
    "majandus- ja kommunikatsiooniminister",
    "põllumajandusminister",
    "rahandusminister",
    "regionaalminister",
    "siseminister",
    "sotsiaalminister",
    "välisminister",
)

_GENERIC_MINISTRY_RENAMES: tuple[tuple[str, str], ...] = (
    ("Keskkonnaministeerium", "Kliimaministeerium"),
    ("Justiitsministeerium", "Justiits- ja Digiministeerium"),
    ("Põllumajandusministeerium", "Maaeluministeerium"),
    ("Maaeluministeerium", "Regionaal- ja Põllumajandusministeerium"),
)


def _parse_generic_minister_rename_ops(
    xml_bytes: bytes,
    *,
    source_id: str,
    target_title: str,
) -> list[LegalOperation]:
    """Materialize the 2014 all-laws minister-title substitution as global ops."""
    if not target_title:
        return []
    xml_text = xml_bytes.decode("utf-8", errors="ignore")
    xml_lower = xml_text.lower()
    if "ministrite ametinimetuste asendamine" not in xml_lower:
        return []
    if "valdkonna eest vastutav minister" not in xml_lower:
        return []

    source = OperationSource(
        statute_id=source_id,
        title="ministrite ametinimetuste asendamine",
        raw_text="ministrite ametinimetuste asendamine",
    )
    ops: list[LegalOperation] = []
    plural_payload = IRNode(
        kind=IRNodeKind.CONTENT,
        text="valdkondade eest vastutavad ministrid",
        attrs={
            "generic_minister_plural": True,
            "old_titles": list(_GENERIC_MINISTER_TITLES),
            "persistent_postpass": True,
        },
    )
    ops.append(
        LegalOperation(
            op_id=f"ee-generic-minister-rename-plural-{source_id}-{len(ops)}",
            sequence=1,
            action=_to_structural_action("text_replace"),
            target=LegalAddress(path=()),
            payload=plural_payload,
            text_patch=_typed_text_replace_patch(
                "valdkonna eest vastutav minister",
                "valdkondade eest vastutavad ministrid",
            ),
            source=source,
            provenance_tags=("§ 107^3 ministrite ametinimetuste asendamine", "plural list collapse"),
            witness_rule_id=_EE_GENERIC_MINISTER_TITLE_SUBSTITUTION_RULE,
        )
    )
    for seq, old_title in enumerate(_GENERIC_MINISTER_TITLES, start=2):
        payload = IRNode(
            kind=IRNodeKind.CONTENT,
            text="valdkonna eest vastutav minister",
            attrs={
                "old_text": old_title,
                "case_inflected": True,
                "persistent_postpass": True,
            },
        )
        ops.append(
            LegalOperation(
                op_id=f"ee-generic-minister-rename-{seq}-{source_id}",
                sequence=seq,
                action=_to_structural_action("text_replace"),
                target=LegalAddress(path=()),
                payload=payload,
                text_patch=_typed_text_replace_patch(old_title, "valdkonna eest vastutav minister"),
                source=source,
                provenance_tags=("§ 107^3 ministrite ametinimetuste asendamine",),
                witness_rule_id=_EE_GENERIC_MINISTER_TITLE_SUBSTITUTION_RULE,
            )
        )
    return ops


def _parse_generic_ministry_reorganization_ops(
    xml_bytes: bytes,
    *,
    source_id: str,
    target_title: str,
) -> list[LegalOperation]:
    """Materialize generic ministry reorganization acts as global text-replace ops."""
    if not target_title:
        return []
    xml_text = xml_bytes.decode("utf-8", errors="ignore")
    xml_lower = xml_text.lower()
    has_generic_reorg_heading = "ministeeriumide ja nende valitsemisalade ümberkorraldamine" in xml_lower
    has_reorg_clause = "korraldatakse ümber" in xml_lower
    has_future_law_substitution = (
        "kehtivates ja tulevikus jõustuvates õigusaktides loetakse sõna" in xml_lower
        and "asendatuks sõnadega" in xml_lower
    )
    has_name_substitution_clause = (
        "nime asendamine" in xml_lower
        and "kehtivates seadustes loetakse sõna" in xml_lower
        and ("asendatuks sõnaga" in xml_lower or "asendatuks sõnadega" in xml_lower)
    )
    if not (
        has_generic_reorg_heading or (has_reorg_clause and has_future_law_substitution) or has_name_substitution_clause
    ):
        return []

    generic_exclusions_by_old_title = _extract_generic_ministry_exclusions_by_old_title(
        xml_text,
        target_title=target_title,
    )
    source = OperationSource(
        statute_id=source_id,
        title="ministeeriumide ja nende valitsemisalade ümberkorraldamine",
        raw_text="ministeeriumide ja nende valitsemisalade ümberkorraldamine",
    )
    ops: list[LegalOperation] = []
    for seq, (old_title, new_title) in enumerate(_GENERIC_MINISTRY_RENAMES, start=1):
        if old_title.lower() not in xml_lower or new_title.lower() not in xml_lower:
            continue
        payload = IRNode(
            kind=IRNodeKind.CONTENT,
            text=new_title,
            attrs={
                "old_text": old_title,
                "case_inflected": True,
                "source_family": "generic_ministry_reorganization",
            },
        )
        excluded_paths = generic_exclusions_by_old_title.get(old_title, ())
        if excluded_paths:
            payload = replace(
                payload,
                attrs={
                    **payload.attrs,
                    "exclude_paths": excluded_paths,
                    "exclusion_rule": "ee_generic_ministry_reorganization_explicit_exceptions",
                },
            )
        ops.append(
            LegalOperation(
                op_id=f"ee-generic-ministry-reorg-{seq}-{source_id}",
                sequence=seq,
                action=_to_structural_action("text_replace"),
                target=LegalAddress(path=()),
                payload=payload,
                text_patch=_typed_text_replace_patch(old_title, new_title),
                source=source,
                    provenance_tags=("§ 105^19 ministeeriumide ümberkorraldamine",),
                witness_rule_id=_EE_GENERIC_MINISTRY_REORGANIZATION_RULE,
            )
        )
    return ops


def _extract_generic_ministry_exclusions_by_old_title(
    xml_text: str,
    *,
    target_title: str,
) -> dict[str, tuple[tuple[tuple[str, str], ...], ...]]:
    """Extract target-statute exceptions from generic ministry reorganization clauses."""
    visible_text = re.sub(r"<\s*sup\s*>(.*?)<\s*/\s*sup\s*>", r" \1", xml_text, flags=re.IGNORECASE | re.DOTALL)
    visible_text = re.sub(r"<[^>]+>", " ", visible_text)
    visible_text = _html.unescape(visible_text)
    visible_text = re.sub(r"\s+", " ", visible_text)
    by_old_title: dict[str, list[tuple[tuple[str, str], ...]]] = {}
    for match in _EE_MINISTRY_WORD_REPLACE_EXCEPTION_RE.finditer(visible_text):
        old_title = match.group("old").strip()
        paths = _extract_targeted_generic_ministry_exclusion_paths(
            match.group("excluded"),
            target_title=target_title,
        )
        if not paths:
            continue
        bucket = by_old_title.setdefault(old_title, [])
        for path in paths:
            if path not in bucket:
                bucket.append(path)
    return {old: tuple(paths) for old, paths in by_old_title.items()}


def _extract_targeted_generic_ministry_exclusion_paths(
    excluded_clause: str,
    *,
    target_title: str,
) -> tuple[tuple[tuple[str, str], ...], ...]:
    """Return only exception paths that name the target statute."""
    if not target_title:
        return ()
    paths: list[tuple[tuple[str, str], ...]] = []
    for match in _EE_MINISTRY_SECTION_REF_RE.finditer(excluded_clause):
        title_fragment = match.group("title").strip(" ,;")
        if not _title_matches_para(target_title, title_fragment):
            continue
        section_label = _normalize_num(match.group("section"))
        subsection_text = (match.group("subsections") or "").strip(" ,;")
        if subsection_text:
            for subsection_label in _expand_ee_numeric_list(subsection_text):
                paths.append((("section", section_label), ("subsection", subsection_label)))
        else:
            paths.append((("section", section_label),))
    deduped: list[tuple[tuple[str, str], ...]] = []
    for path in paths:
        if path not in deduped:
            deduped.append(path)
    return tuple(deduped)


def _title_matches_para(target_title: str, para_title: str) -> bool:
    """Return True if para_title refers to the same statute as target_title.

    Handles genitive inflection: "Kohtute seaduse muutmine" → "Kohtute seadus".
    """
    return _tr_title_matches_para(target_title, para_title)


def _strict_title_match_para(target: str, para: str) -> bool:
    """Strict title match for wrapper headers that must name the same statute."""
    return _tr_strict_title_match_para(target, para)


def _looks_like_self_referential_amendment_act_para(
    target_title: str,
    para_title: str,
    first_tava: str,
) -> bool:
    """Return True when a para title only contains the target as part of a longer act title."""
    return _tr_looks_like_self_referential_amendment_act_para(
        target_title,
        para_title,
        first_tava,
        lookup_act_identity=lookup_ee_act_identity,
    )


def _matches_target_statute_header(target_title: str, para_title: str) -> bool:
    """Match statute-targeting paragraph headers without overfitting to nominative form."""
    return _tr_matches_target_statute_header(target_title, para_title)


def _para_contains_direct_target_clause(
    para: XmlElement,
    ns_str: str,
    target_title: str,
) -> bool:
    """Detect direct target-statute clauses embedded inside a non-target paragraph."""
    return _tr_para_contains_direct_target_clause(
        para,
        ns_str,
        target_title,
        lookup_act_identity=lookup_ee_act_identity,
        title_matcher=_title_matches_para,
    )


def _is_omnibus_amendment(root: XmlElement, ns_str: str, target_title: str) -> bool:
    """Return True if this amendment act contains paragrahvs targeting DIFFERENT statutes.

    An omnibus act has paragrahvs like "Kohtute seaduse muutmine", "Notariaadiseaduse
    muutmine" etc. — each one amending a different statute. We need to filter to only
    the paragrahv(s) that match target_title.
    """
    return _tr_is_omnibus_amendment(
        root,
        ns_str,
        target_title,
        lookup_act_identity=lookup_ee_act_identity,
        strict_title_matcher=_strict_title_match_para,
    )


def _parse_muutmisseadus_ops(
    root: XmlElement,
    source_id: str,
    ns_str: str = "",
    target_title: str = "",
    adjudications_out: list[CompileAdjudication] | None = None,
) -> list[LegalOperation]:
    """Parse muutmisseadus/muutmismaarus schema amendment XML.

    When target_title is provided and this is an omnibus act (amending multiple
    statutes), only paragrahvs targeting the given statute are parsed.
    """
    ns_str = ns_str or NS_AMEND
    all_ops, _ = _tr_new_format_collect_all_ops(
        root=root,
        ns_str=ns_str,
        source_id=source_id,
        target_title=target_title,
        seq_start=1,
        prepare_new_format_gate_flags=_tr_prepare_new_format_gate_flags,
        prepare_new_format_paragraph_context=_tr_prepare_new_format_paragraph_context,
        should_admit_new_format_paragraph=_tr_should_admit_new_format_paragraph,
        new_format_collect_op_texts=_tr_new_format_collect_op_texts,
        filter_direct_target_clause_op_texts=_tr_filter_direct_target_clause_op_texts,
        new_format_lower_op_texts=_tr_new_format_lower_op_texts,
        first_tavatekst_text=_first_tavatekst_text,
        text_finder=_text,
        find_child=_find,
        is_omnibus_amendment=_is_omnibus_amendment,
        para_contains_direct_target_clause=_para_contains_direct_target_clause,
        collect_embedded_target_sections=_tr_collect_embedded_target_sections,
        normalize_act_id=_paragrahv_to_act_id,
        title_matcher=_title_matches_para,
        lookup_act_identity=lookup_ee_act_identity,
        extract_ops=extract_ee_ops,
        has_section_ref=_has_section_ref,
        section_from_ops=_section_from_ops,
        adjudications_out=adjudications_out,
    )
    return all_ops


def _parse_muutmisseadus_plain_paragraph_item_ops(
    root: XmlElement, source_id: str, ns_str: str = "", target_title: str = ""
) -> list[LegalOperation]:
    """Recover explicit new-format HTML amendment items written as plain <p>N)</p> paragraphs."""
    ns_str = ns_str or NS_AMEND

    def _collect_op_texts_with_plain_items(
        *,
        para: XmlElement,
        ns_str: str,
        embedded_target_sections: Sequence[str],
    ) -> list[str]:
        return _tr_new_format_collect_op_texts(
            para=para,
            ns_str=ns_str,
            embedded_target_sections=embedded_target_sections,
            allow_plain_paragraph_items=True,
        )

    all_ops, _ = _tr_new_format_collect_all_ops(
        root=root,
        ns_str=ns_str,
        source_id=source_id,
        target_title=target_title,
        seq_start=1,
        prepare_new_format_gate_flags=_tr_prepare_new_format_gate_flags,
        prepare_new_format_paragraph_context=_tr_prepare_new_format_paragraph_context,
        should_admit_new_format_paragraph=_tr_should_admit_new_format_paragraph,
        new_format_collect_op_texts=_collect_op_texts_with_plain_items,
        filter_direct_target_clause_op_texts=_tr_filter_direct_target_clause_op_texts,
        new_format_lower_op_texts=_tr_new_format_lower_op_texts,
        first_tavatekst_text=_first_tavatekst_text,
        text_finder=_text,
        find_child=_find,
        is_omnibus_amendment=_is_omnibus_amendment,
        para_contains_direct_target_clause=_para_contains_direct_target_clause,
        collect_embedded_target_sections=_tr_collect_embedded_target_sections,
        normalize_act_id=_paragrahv_to_act_id,
        title_matcher=_title_matches_para,
        lookup_act_identity=lookup_ee_act_identity,
        extract_ops=extract_ee_ops,
        has_section_ref=_has_section_ref,
        section_from_ops=_section_from_ops,
    )
    return [
        replace(
            op,
            provenance_tags=(
                *op.provenance_tags,
                "ee_plain_paragraph_html_items_extracted",
            ),
        )
        for op in all_ops
    ]


def _parse_flat_html_plain_paragraph_item_ops(
    root: XmlElement, source_id: str, target_title: str = ""
) -> list[LegalOperation]:
    """Recover direct single-target amendment HTML written as plain <p>N)</p> items."""
    if not target_title:
        return []
    html_blocks: list[str] = []
    for el in root.iter():
        tag = el.tag.split("}")[-1] if "}" in el.tag else el.tag
        if tag == "HTMLKonteiner" and el.text:
            html_blocks.append(el.text)
    if not html_blocks:
        return []
    full_html = "\n".join(html_blocks)
    first_para_match = re.match(r"\s*<p\b[^>]*>(.*?)</p>", full_html, flags=re.DOTALL | re.IGNORECASE)
    if first_para_match is None:
        return []
    first_para_text = re.sub(r"<[^>]+>", " ", first_para_match.group(1))
    first_para_text = _html.unescape(re.sub(r"\s+", " ", first_para_text)).strip()
    source_work = ee_single_work_fragment(first_para_text)
    if not all(ee_source_work_names_target(fragment, target_title)
               for fragment in (source_work, *ee_html_work_fragments(full_html))):
        return []

    if sum(bool(section.strip()) for section in _tr_old_format_split_sections(full_html)) != 1:
        return []

    op_texts = parse_html_op_items(full_html, allow_plain_paragraph_items=True)
    if len(op_texts) < 2:
        direct_text = _html.unescape(re.sub(r"<[^>]+>", " ", full_html))
        direct_text = direct_text.replace("\xa0", " ")
        direct_text = re.sub(r"\s+", " ", direct_text).strip()
        if not direct_text:
            return []
        source = OperationSource(
            statute_id=source_id,
            title=source_work,
            raw_text=direct_text[:200],
        )
        direct_ops = extract_ee_ops(direct_text, source, seq_start=1)
        rule_id = "ee_direct_html_single_instruction_body"
        return [
            replace(
                op,
                provenance_tags=(
                    *op.provenance_tags,
                    rule_id,
                ),
                witness_rule_id=op.witness_rule_id or rule_id,
            )
            for op in direct_ops
            if op.action is not StructuralAction.META
        ]
    source = OperationSource(statute_id=source_id, title=source_work)
    ops, _global_seq, _last_section = _tr_old_format_lower_op_texts(
        op_texts,
        source,
        seq_start=1,
        base_act_name=target_title,
    )
    return [
        replace(
            op,
            provenance_tags=(
                *op.provenance_tags,
                "ee_plain_paragraph_html_items_extracted",
            ),
        )
        for op in ops
    ]


def _parse_old_format_direct_title_unnumbered_text_replace_ops(
    root: XmlElement,
    source_id: str,
    target_title: str,
) -> list[LegalOperation]:
    """Extract one-paragraph old-format text rewrites under an exact target header."""
    if not target_title:
        return []
    html_blocks: list[str] = []
    for el in root.iter():
        tag = el.tag.split("}")[-1] if "}" in el.tag else el.tag
        if tag == "HTMLKonteiner" and el.text:
            html_blocks.append(el.text)
    if not html_blocks:
        return []

    full_html = "\n".join(html_blocks)
    paragraphs = re.findall(r"<p\b[^>]*>(.*?)</p>", full_html, flags=re.IGNORECASE | re.DOTALL)
    rule_id = "ee_old_format_direct_title_unnumbered_text_replace"
    case_inflected_rule_id = "ee_old_format_direct_title_case_inflected_text_replace"

    def _direct_title_rewrite_op(body_text: str) -> LegalOperation | None:
        match = re.search(
            r"\basendatakse\s+"
            r"(?:läbivalt\s+)?(?:sõna|sõnad|tekstiosa)\s+"
            r"[„\"“]([^„”“\"]+)[”\"“]\s+"
            r"(?:sõnaga|sõnadega|tekstiosaga)\s+"
            r"[„\"“]([^„”“\"]+)[”\"“]"
            r"(?P<tail>[^.]*?)(?:\.|$)",
            body_text,
            re.IGNORECASE,
        )
        if match is None:
            return None
        old_text = match.group(1).strip()
        new_text = match.group(2).strip()
        if not old_text or not new_text:
            return None
        case_inflected = bool(re.search(r"\bvastavas\s+käändes\b", match.group("tail"), re.IGNORECASE))
        payload_attrs: dict[str, object] = {
            "old_text": old_text,
            "all_occurrences": True,
            "source_family": case_inflected_rule_id if case_inflected else rule_id,
            "rewrite_witness": make_text_rewrite_witness(
                body_text,
                old_surface=old_text,
                new_surface=new_text,
                case_inflected=case_inflected,
                source_family=case_inflected_rule_id if case_inflected else rule_id,
            ),
        }
        if case_inflected:
            payload_attrs["case_inflected"] = True
        return LegalOperation(
            op_id=f"ee-old-format-direct-title-text-replace-{source_id}-{len(body_text)}",
            sequence=1,
            action=StructuralAction.TEXT_PATCH,
            target=LegalAddress(path=()),
            payload=IRNode(kind=IRNodeKind.CONTENT, text=new_text, attrs=payload_attrs),
            source=OperationSource(statute_id=source_id, title=target_title, raw_text=body_text[:200]),
            provenance_tags=(
                body_text[:200],
                case_inflected_rule_id if case_inflected else rule_id,
            ),
            text_patch=_typed_text_replace_patch(old_text, new_text),
            witness_rule_id=case_inflected_rule_id if case_inflected else rule_id,
        )

    for idx, paragraph_html in enumerate(paragraphs[:-1]):
        header_text = _html.unescape(re.sub(r"<[^>]+>", " ", paragraph_html))
        header_text = header_text.replace("\xa0", " ")
        header_text = re.sub(r"\s+", " ", header_text).strip()
        if not re.search(r"§\s*\d+", header_text):
            continue
        if not _tr_old_format_section_matches_target(target_title, header_text):
            continue

        body_html = paragraphs[idx + 1]
        body_text = _html.unescape(re.sub(r"<[^>]+>", " ", body_html))
        body_text = body_text.replace("\xa0", " ")
        body_text = re.sub(r"\s+", " ", body_text).strip()
        if not re.search(r"\basendatakse\b", body_text, re.IGNORECASE):
            continue
        if not (
            target_title.lower() in body_text.lower()
            or _title_matches_para(target_title, body_text)
        ):
            continue

        source = OperationSource(statute_id=source_id, title=target_title, raw_text=body_text[:200])
        scope_residual = _ee_wording_anchor_residual(body_text, source, 1) or _ee_exception_gate_residual(
            body_text, source, 1, "text_replace",
        )
        if scope_residual is not None:
            return [
                replace(
                    scope_residual,
                    provenance_tags=(
                        *scope_residual.provenance_tags,
                        f"old_format_target_header:{header_text[:160]}",
                    ),
                )
            ]
        direct_rewrite_op = _direct_title_rewrite_op(body_text)
        if direct_rewrite_op is not None:
            return [
                replace(
                    direct_rewrite_op,
                    provenance_tags=(
                        *direct_rewrite_op.provenance_tags,
                        rule_id,
                        f"old_format_target_header:{header_text[:160]}",
                    ),
                )
            ]

        ops = extract_ee_ops(body_text, source, seq_start=1)
        text_replace_ops = [
            op
            for op in ops
            if is_text_patch_replace(op) and op.payload is not None and op.text_patch is not None
        ]
        if not text_replace_ops:
            continue
        return [
            replace(
                op,
                provenance_tags=(
                    *op.provenance_tags,
                    rule_id,
                    f"old_format_target_header:{header_text[:160]}",
                ),
                witness_rule_id=rule_id,
            )
            for op in text_replace_ops
        ]
    return []


def _parse_old_format_amendment_ops(
    root: XmlElement,
    source_id: str,
    target_title: str = "",
    ref_effective: str = "",
    has_earlier_same_act_slice: bool = False,
    adjudications_out: list[CompileAdjudication] | None = None,
    *,
    commencement: _EEOldFormatCommencement,
) -> list[LegalOperation]:
    """Parse tyviseadus-schema amendment acts (pre-~2009 format).

    These acts amend multiple statutes in a single document. The CDATA HTML
    body has the structure::

        § 1. Eesti Panga seaduses (RT I 1993, 28, 498; ...) tehakse muudatused:
        1) paragrahvi 7 täiendatakse ...

        § 2. Riigikontrolli seaduses (RT I 2002, 21, 117) tehakse ...

        § 3. Kohtute seaduses (RT I 2002, 64, 390) tehakse järgmised muudatused:
        1) paragrahvi 27 lõiget 5 täiendatakse ...

    If target_title is provided, only the section matching that act is parsed.
    Otherwise, all sections are parsed (base_act set from section header).
    """
    target_section_labels = _extract_old_format_target_section_labels(root, target_title)

    def _parse_plaintext_old_format_sections() -> list[LegalOperation]:
        local_ns = _detect_ns(root)
        plain_blocks: list[str] = []
        for el in root.iter():
            tag = el.tag.split("}")[-1] if "}" in el.tag else el.tag
            if tag == "preambul":
                plain = _element_text_with_bold_section_boundaries(el)
                if plain:
                    plain_blocks.append(plain)
        if plain_blocks and not any("§ 1." in plain and "muutmine" in plain.lower() for plain in plain_blocks):
            plain_blocks = []
        raw_sections: list[str] = []
        if not plain_blocks:
            for para in root.iter():
                tag = para.tag.split("}")[-1] if "}" in para.tag else para.tag
                if tag != "paragrahv":
                    continue
                nr = ""
                title = ""
                content_parts: list[str] = []
                for child in para:
                    child_tag = child.tag.split("}")[-1] if "}" in child.tag else child.tag
                    if child_tag == "paragrahvNr":
                        nr = "".join(str(text) for text in child.itertext()).strip()
                    elif child_tag == "paragrahvPealkiri":
                        title = "".join(str(text) for text in child.itertext()).strip()
                    elif child_tag == "sisuTekst":
                        txt = _sisuTekst_text(child, "")
                        if txt:
                            content_parts.append(txt)
                if not nr or not title or not content_parts:
                    continue
                raw_sections.append(f"§ {nr}. {title} {' '.join(content_parts)}".strip())
        if not plain_blocks and not raw_sections:
            for el in root.iter():
                tag = el.tag.split("}")[-1] if "}" in el.tag else el.tag
                if tag != "tavatekst":
                    continue
                plain = _element_text_with_bold_section_boundaries(el)
                if "§ 1." in plain and "muutmine" in plain.lower():
                    plain_blocks.append(plain)
        if plain_blocks and not raw_sections:
            full_plain = "\n".join(plain_blocks)
            raw_sections = [
                section.strip()
                for section in re.split(r"(?=§\s*\d+\.\s+)", full_plain)
                if section.strip()
            ]
            if target_title:
                matching_sections: list[str] = []
                for section in raw_sections:
                    header_match = re.match(
                        r"^(§\s*\d+\.\s*[^§]+?(?:muutmine|täiendamine|kehtetuks tunnistamine))(?:\s|\x01)+",
                        section,
                        re.IGNORECASE | re.DOTALL,
                    )
                    if header_match is None:
                        continue
                    header_text = re.sub(r"\s+", " ", header_match.group(1).replace("\x01", " ")).strip()
                    if _tr_old_format_section_matches_target(target_title, header_text):
                        matching_sections.append(section)
                if matching_sections:
                    raw_sections = matching_sections
                    plain_blocks = []
        has_direct_html_container = any(
            (el.tag.split("}")[-1] if "}" in el.tag else el.tag) == "HTMLKonteiner"
            for el in root.iter()
        )
        if not plain_blocks and not raw_sections and target_title and not has_direct_html_container:
            act_title = ""
            aktinimi = root.find(_ns(local_ns, "aktinimi"))
            if aktinimi is not None:
                nimi = aktinimi.find(_ns(local_ns, "nimi"))
                if nimi is not None:
                    pealkiri = nimi.find(_ns(local_ns, "pealkiri"))
                    act_title = _text(pealkiri)
            if act_title and (
                _title_matches_para(target_title, act_title)
                or _tr_old_format_section_matches_target(target_title, act_title)
            ):
                direct_texts: list[str] = []
                sisu = root.find(_ns(local_ns, "sisu"))
                direct_children = list(sisu) if sisu is not None else []
                for child in direct_children:
                    child_tag = child.tag.split("}")[-1] if "}" in child.tag else child.tag
                    if child_tag != "sisuTekst":
                        continue
                    for text_el in child.iter():
                        text_tag = text_el.tag.split("}")[-1] if "}" in text_el.tag else text_el.tag
                        if text_tag == "tavatekst":
                            plain = _element_text_with_bold_section_boundaries(text_el)
                        elif text_tag == "HTMLKonteiner" and text_el.text:
                            plain = _html.unescape(re.sub(r"<[^>]+>", " ", text_el.text))
                            plain = plain.replace("\xa0", " ")
                            plain = re.sub(r"\s+", " ", plain).strip()
                        else:
                            continue
                        if plain:
                            direct_texts.append(plain)
                direct_text = " ".join(direct_texts).strip()
                if direct_text and (
                    _tr_is_out_of_body_appendix_or_note_clause(direct_text)
                    or
                    any(
                        kw in direct_text.lower()
                        for kw in (
                            "paragrahvi",
                            "paragrahvist",
                            "lõiget",
                            "lõikest",
                            "lõikes",
                            "muudetakse",
                            "täiendatakse",
                            "tunnistatakse",
                            "asendatakse",
                            "jäetakse välja",
                            "lisatakse",
                        )
                    )
                    or re.search(r"§\s*\d", direct_text)
                ):
                    source = OperationSource(
                        statute_id=source_id,
                        title=target_title,
                        raw_text=direct_text,
                    )
                    clause_texts = _tr_split_plaintext_numbered_op_texts(direct_text)
                    if clause_texts:
                        clause_ops, _seq, _last_section = _tr_old_format_lower_op_texts(
                            clause_texts,
                            source,
                            seq_start=1,
                            base_act_name=_tr_paragrahv_to_act_id(act_title),
                            initial_last_section=_old_format_plain_intro_target_section(direct_text),
                            adjudications_out=adjudications_out,
                        )
                        return [
                            replace(
                                op,
                                provenance_tags=(
                                    *op.provenance_tags,
                                    _EE_PLAINTEXT_NUMBERED_CLAUSE_SPLIT_RULE,
                                ),
                                witness_rule_id=op.witness_rule_id or _EE_PLAINTEXT_NUMBERED_CLAUSE_SPLIT_RULE,
                            )
                            for op in clause_ops
                        ]
                    direct_instruction = direct_text
                    if target_title.lower() in direct_text.lower():
                        first_structural_target = re.search(r"§\s*\d", direct_text)
                        if first_structural_target is not None:
                            direct_instruction = direct_text[first_structural_target.start():].strip()
                    ops = extract_ee_ops(direct_instruction, source, seq_start=1)
                    return [
                        replace(
                            op,
                            provenance_tags=(
                                *op.provenance_tags,
                                "ee_unstructured_single_clause_amendment_body",
                                f"base_act: {_tr_paragrahv_to_act_id(act_title)}",
                            ),
                        )
                        for op in ops
                    ]
        if not plain_blocks and not raw_sections:
            return []

        if plain_blocks and not raw_sections:
            full_plain = "\n".join(plain_blocks)
            raw_sections = [
                section.strip()
                for section in re.split(r"(?=§\s*\d+\.\s+)", full_plain)
                if section.strip()
            ]
        all_ops: list[LegalOperation] = []
        seq = 1

        for section in raw_sections:
            header_match = re.match(
                r"^(§\s*\d+\.\s*[^§]+?(?:muutmine|täiendamine|kehtetuks tunnistamine))(?:\s|\x01)+(.*)$",
                section,
                re.IGNORECASE | re.DOTALL,
            )
            if header_match is None:
                continue
            header_text = re.sub(r"\s+", " ", header_match.group(1).replace("\x01", " ")).strip()
            content_text = re.sub(r"\s+", " ", header_match.group(2)).strip()
            if target_title and not _tr_old_format_section_matches_target(target_title, header_text):
                continue
            if not content_text:
                continue
            source = OperationSource(statute_id=source_id, title=target_title or "")
            clause_texts = _tr_split_plaintext_numbered_op_texts(content_text)
            if clause_texts:
                section_ops, _next_seq, _last_section = _tr_old_format_lower_op_texts(
                    clause_texts,
                    source,
                    seq_start=seq,
                    base_act_name=_tr_paragrahv_to_act_id(header_text),
                    initial_last_section=_old_format_plain_intro_target_section(content_text),
                    adjudications_out=adjudications_out,
                )
            else:
                section_ops = extract_ee_ops(content_text, source, seq_start=seq)
            all_ops.extend(
                replace(
                    op,
                    provenance_tags=(
                        *op.provenance_tags,
                        *((_EE_PLAINTEXT_NUMBERED_CLAUSE_SPLIT_RULE,) if clause_texts else ()),
                        "ee_plaintext_old_format_target_section_filter",
                    ),
                    witness_rule_id=op.witness_rule_id or "ee_plaintext_old_format_target_section_filter",
                )
                for op in section_ops
            )
            seq += len(section_ops)
        if not all_ops and target_title:
            act_title = ""
            aktinimi = root.find(_ns(local_ns, "aktinimi"))
            if aktinimi is not None:
                nimi = aktinimi.find(_ns(local_ns, "nimi"))
                if nimi is not None:
                    pealkiri = nimi.find(_ns(local_ns, "pealkiri"))
                    act_title = _text(pealkiri)
            if act_title and (
                _title_matches_para(target_title, act_title)
                or _tr_old_format_section_matches_target(target_title, act_title)
            ):
                direct_texts: list[str] = []
                sisu = root.find(_ns(local_ns, "sisu"))
                direct_children = list(sisu) if sisu is not None else []
                for child in direct_children:
                    child_tag = child.tag.split("}")[-1] if "}" in child.tag else child.tag
                    if child_tag != "sisuTekst":
                        continue
                    for text_el in child.iter():
                        text_tag = text_el.tag.split("}")[-1] if "}" in text_el.tag else text_el.tag
                        if text_tag != "tavatekst":
                            continue
                        plain = _element_text_with_bold_section_boundaries(text_el)
                        if plain:
                            direct_texts.append(plain)
                direct_text = " ".join(direct_texts).strip()
                if direct_text:
                    direct_body_text = direct_text
                    section_boundaries = list(re.finditer(r"(?:^|\s)§\s*\d+\.\x01", direct_body_text))
                    if len(section_boundaries) > 1:
                        direct_body_text = direct_body_text[: section_boundaries[1].start()].strip()
                    direct_instruction = direct_body_text
                    if target_title.lower() in direct_body_text.lower():
                        first_structural_target = re.search(r"§\s*\d", direct_body_text)
                        if first_structural_target is not None:
                            direct_instruction = direct_body_text[first_structural_target.start():].strip()
                    source = OperationSource(
                        statute_id=source_id,
                        title=target_title,
                        raw_text=direct_text,
                    )
                    clause_texts = _tr_split_plaintext_numbered_op_texts(direct_body_text)
                    if clause_texts:
                        clause_ops, _seq, _last_section = _tr_old_format_lower_op_texts(
                            clause_texts,
                            source,
                            seq_start=1,
                            base_act_name=_tr_paragrahv_to_act_id(act_title),
                            initial_last_section=_old_format_plain_intro_target_section(direct_body_text),
                            adjudications_out=adjudications_out,
                        )
                        all_ops = [
                            replace(
                                op,
                                provenance_tags=(
                                    *op.provenance_tags,
                                    _EE_PLAINTEXT_NUMBERED_CLAUSE_SPLIT_RULE,
                                ),
                                witness_rule_id=op.witness_rule_id or _EE_PLAINTEXT_NUMBERED_CLAUSE_SPLIT_RULE,
                            )
                            for op in clause_ops
                        ]
                    else:
                        all_ops = [
                            replace(
                                op,
                                provenance_tags=(
                                    *op.provenance_tags,
                                    "ee_unstructured_single_clause_amendment_body",
                                    f"base_act: {_tr_paragrahv_to_act_id(act_title)}",
                                ),
                            )
                            for op in extract_ee_ops(direct_instruction, source, seq_start=seq)
                        ]
        if has_earlier_same_act_slice and not commencement.unresolved and not _old_format_target_has_ref_owned_slice(
            target_section_labels=target_section_labels,
            item_effects=commencement.items,
            section_effects=commencement.sections,
            ref_effective=ref_effective,
        ):
            _record_old_format_ref_slice_filtered_ops(
                all_ops,
                adjudications_out=adjudications_out,
                target_section_labels=target_section_labels,
                ref_effective=ref_effective,
            )
            return []
        return _apply_old_format_commencement_effects(
            commencement,
            all_ops,
            target_section_labels=target_section_labels,
            fallback_effective=ref_effective,
        )

    def _parse_paragraph_scoped_old_format_html_sections() -> list[LegalOperation]:
        if not target_title:
            return []

        def _candidate_title_from_para(para: XmlElement) -> tuple[str, str, str]:
            para_nr = ""
            para_title = ""
            first_tava = ""
            for child in para:
                child_tag = child.tag.split("}")[-1] if "}" in child.tag else child.tag
                if child_tag == "paragrahvNr":
                    para_nr = "".join(str(text) for text in child.itertext()).strip()
                elif child_tag == "paragrahvPealkiri":
                    para_title = "".join(str(text) for text in child.itertext()).strip()
                elif child_tag in {"loige", "sisuTekst"} and not first_tava:
                    for sub in child.iter():
                        sub_tag = sub.tag.split("}")[-1] if "}" in sub.tag else sub.tag
                        if sub_tag != "tavatekst":
                            continue
                        first_tava = " ".join(str(text) for text in sub.itertext()).replace("\xa0", " ")
                        first_tava = re.sub(r"\s+", " ", first_tava).strip()
                        if first_tava:
                            break
            candidate_title = para_title
            if not candidate_title and first_tava:
                candidate_title = first_tava.split("tehakse järgmised muudatused", 1)[0].strip(" :")
            return para_nr, candidate_title, first_tava

        def _normalize_candidate(title: str) -> str:
            normalized = re.sub(r"\s+muutmine\s*$", "", title.strip(), flags=re.IGNORECASE)
            return _tr_paragrahv_to_act_id(normalized)

        normalized_target = _normalize_candidate(target_title)
        all_ops: list[LegalOperation] = []
        global_seq = 1

        for para in root.iter():
            tag = para.tag.split("}")[-1] if "}" in para.tag else para.tag
            if tag != "paragrahv":
                continue
            para_nr, candidate_title, _first_tava = _candidate_title_from_para(para)
            if not candidate_title:
                continue
            if not _tr_numeric_measure_markers_compatible(target_title, candidate_title):
                continue
            if not (
                _normalize_candidate(candidate_title) == normalized_target
                or _tr_old_format_section_matches_target(target_title, candidate_title)
            ):
                continue

            html_parts: list[str] = []
            for child in para.iter():
                child_tag = child.tag.split("}")[-1] if "}" in child.tag else child.tag
                if child_tag == "HTMLKonteiner" and child.text:
                    html_parts.append(child.text)
            if not html_parts:
                continue

            para_ops = _tr_old_format_collect_all_ops(
                full_html="\n".join(html_parts),
                source_id=source_id,
                target_title=target_title,
                enclosing_work_heading=candidate_title,
                lookup_act_identity=lookup_ee_act_identity,
                split_wrapper_blocks=_tr_split_old_format_wrapper_blocks,
                adjudications_out=adjudications_out,
            )
            if not para_ops:
                continue

            amendment_section_label = _normalize_num(para_nr) if para_nr else ""
            base_act_name = _normalize_candidate(candidate_title)
            tagged_ops: list[LegalOperation] = []
            for op in para_ops:
                tags = list(op.provenance_tags)
                if amendment_section_label:
                    tags.append(f"old_format_amendment_section:{amendment_section_label}")
                if base_act_name:
                    tags.append(f"base_act: {base_act_name}")
                tagged_ops.append(
                    replace(
                        op,
                        sequence=global_seq,
                        provenance_tags=tuple(tags),
                    )
                )
                global_seq += 1
            all_ops.extend(tagged_ops)

        if not all_ops:
            return []
        if has_earlier_same_act_slice and not commencement.unresolved and not _old_format_target_has_ref_owned_slice(
            target_section_labels=target_section_labels,
            item_effects=commencement.items,
            section_effects=commencement.sections,
            ref_effective=ref_effective,
        ):
            _record_old_format_ref_slice_filtered_ops(
                all_ops,
                adjudications_out=adjudications_out,
                target_section_labels=target_section_labels,
                ref_effective=ref_effective,
            )
            return []
        return _apply_old_format_commencement_effects(
            commencement,
            all_ops,
            target_section_labels=target_section_labels,
            fallback_effective=ref_effective,
        )

    # Extract all CDATA / HTMLKonteiner blocks. Some RT old-format sources put
    # the target section wrapper in a preceding tavatekst sibling and the actual
    # numbered amendment items in the following HTMLKonteiner.
    html_blocks: list[str] = []
    pending_intro_html = ""
    for el in root.iter():
        tag = el.tag.split("}")[-1] if "}" in el.tag else el.tag
        if tag == "tavatekst":
            intro_text = _element_text_with_bold_section_boundaries(el)
            if (
                target_title
                and intro_text
                and _title_matches_para(target_title, intro_text)
                and re.search(r"(?:§(?:-s|-st)?|paragrahvi(?:s|st)?)\s*\d", intro_text)
            ):
                pending_intro_html = f"<p>{_html.escape(intro_text)}</p>"
            continue
        if tag == "HTMLKonteiner" and el.text:
            html = el.text
            if pending_intro_html:
                html = f"{pending_intro_html}\n{html}"
                pending_intro_html = ""
            html_blocks.append(html)

    paragraph_scoped_ops = _parse_paragraph_scoped_old_format_html_sections()
    if paragraph_scoped_ops:
        return paragraph_scoped_ops

    direct_title_unnumbered_ops = _parse_old_format_direct_title_unnumbered_text_replace_ops(
        root,
        source_id,
        target_title,
    )
    if direct_title_unnumbered_ops:
        return direct_title_unnumbered_ops

    if not html_blocks:
        return _parse_plaintext_old_format_sections()

    full_html = "\n".join(html_blocks)
    ops = _tr_old_format_collect_all_ops(
        full_html=full_html,
        source_id=source_id,
        target_title=target_title,
        enclosing_work_heading=ee_published_single_work_title(root, _detect_ns(root)),
        lookup_act_identity=lookup_ee_act_identity,
        split_wrapper_blocks=_tr_split_old_format_wrapper_blocks,
        adjudications_out=adjudications_out,
    )
    if not ops:
        plaintext_ops = _parse_plaintext_old_format_sections()
        if plaintext_ops:
            return plaintext_ops
    if has_earlier_same_act_slice and not commencement.unresolved and not _old_format_target_has_ref_owned_slice(
        target_section_labels=target_section_labels,
        item_effects=commencement.items,
        section_effects=commencement.sections,
        ref_effective=ref_effective,
    ):
        _record_old_format_ref_slice_filtered_ops(
            ops,
            adjudications_out=adjudications_out,
            target_section_labels=target_section_labels,
            ref_effective=ref_effective,
        )
        return []
    return _apply_old_format_commencement_effects(
        commencement,
        ops,
        target_section_labels=target_section_labels,
        fallback_effective=ref_effective,
    )


def _old_format_provenance_value(op: LegalOperation, prefix: str) -> str:
    """Return the first tagged old-format provenance value with the given prefix."""
    for tag in op.provenance_tags:
        if tag.startswith(prefix):
            return tag.removeprefix(prefix)
    return ""


_EE_REF_SLICE_OP_FILTER_RULE = "ee_ref_slice_operation_filtered"


def _record_old_format_ref_slice_filtered_ops(
    ops: Sequence[LegalOperation],
    *,
    adjudications_out: list[CompileAdjudication] | None,
    target_section_labels: tuple[str, ...],
    ref_effective: str,
) -> None:
    """Record old-format parse-slice drops before preserving accepted empty ops."""
    if adjudications_out is None:
        return
    for op in ops:
        op_effective = op.source.effective if op.source is not None else ""
        adjudications_out.append(
            CompileAdjudication(
                kind=_EE_REF_SLICE_OP_FILTER_RULE,
                message=(
                    "Filtered an Estonia old-format operation at parse time because "
                    "the requested amendment reference slice does not own the target."
                ),
                source_statute=op.source.statute_id if op.source is not None else "",
                op_id=op.op_id,
                blocking=True,
                phase="parse",
                detail=diagnostic_detail(
                    rule_id=_EE_REF_SLICE_OP_FILTER_RULE,
                    phase="parse",
                    family="temporal_recovery",
                    blocking=True,
                    reason="old_format_ref_slice_target_not_owned",
                    ref_effective=ref_effective,
                    op_effective=op_effective,
                    target=str(op.target),
                    action=legacy_text_action_value(op),
                    target_section_labels=target_section_labels,
                ),
            )
        )


def _op_instruction_note_text(op: LegalOperation) -> str:
    """Return only the operative preamble text from provenance tags.

    Many Estonia ops store the full clause, including quoted replacement payload,
    in their first provenance tag. Sentence-note recovery must not read timing or
    placement cues like ``teises lauses`` out of that payload.
    """
    if not op.provenance_tags:
        return ""
    first_tag = op.provenance_tags[0]
    return _instruction_preamble(first_tag).lower()


def _op_sentence_indexes(payload: IRNode, note_text: str) -> list[int]:
    """Resolve sentence targets, preferring explicit note coverage when broader."""
    from lawvm.estonia.ee_instruction_waist import read_sentence_target_meta

    if payload.attrs.get("suppress_sentence_target_meta"):
        return []
    sentence_meta = read_sentence_target_meta(payload)
    if sentence_meta is not None:
        return list(sentence_meta.sentence_indexes)
    return _sentence_indexes_from_notes(note_text)


def _parse_commencement_item_labels(raw: str) -> tuple[str, ...]:
    """Expand old-format commencement item references like ``3 ja 6`` or ``9-12``."""
    if not raw:
        return ()
    cleaned = (
        raw.replace("−", "-")
        .replace("–", "-")
        .replace("—", "-")
        .replace(" ja ", ",")
        .replace(" ning ", ",")
    )
    labels: list[str] = []
    for chunk in cleaned.split(","):
        part = chunk.strip()
        if not part:
            continue
        if "§" in part:
            continue
        part = re.sub(r"[.;:]+$", "", part).strip()
        if not part:
            continue
        range_match = re.fullmatch(
            r"(\d[\d\s¹²³⁴⁵⁶⁷⁸⁹⁰]*)\s*-\s*(\d[\d\s¹²³⁴⁵⁶⁷⁸⁹⁰]*)",
            part,
        )
        if range_match:
            start_label = _normalize_num(range_match.group(1))
            end_label = _normalize_num(range_match.group(2))
            if not re.fullmatch(r"\d+", start_label) or not re.fullmatch(r"\d+", end_label):
                continue
            start = int(start_label)
            end = int(end_label)
            if start <= end:
                labels.extend(str(value) for value in range(start, end + 1))
                continue
        labels.append(_normalize_num(part))
    return tuple(dict.fromkeys(labels))


def _parse_commencement_section_labels(raw: str) -> tuple[str, ...]:
    """Expand old-format commencement section references like ``1 ja 2`` or ``9-12``."""
    if not raw:
        return ()
    cleaned = re.sub(r"\b(?:ja|ning)\s*$", "", raw.strip(), flags=re.IGNORECASE)
    cleaned = re.sub(r"[.;:]+$", "", cleaned).strip()
    return _parse_commencement_item_labels(cleaned)


def _iter_commencement_section_label_groups(sentence: str) -> tuple[str, ...]:
    """Return section labels from each ``§``/``§-d`` group in a commencement sentence."""
    labels: list[str] = []
    for match in re.finditer(
        r"§(?:-d)?\s+(.+?)(?=(?:\s*(?:,|\bja\b|\bning\b)?\s*§(?:-d)?\s+"
        r"|\s+jõustu(?:b|vad)\b|$))",
        sentence,
        re.IGNORECASE | re.DOTALL,
    ):
        for section_label in _parse_commencement_section_labels(match.group(1)):
            labels.append(section_label)
    return tuple(dict.fromkeys(labels))


def _old_format_commencement_date(text: str) -> str:
    """Extract ``YYYY-MM-DD`` from a sentence like ``jõustub 2019. aasta 1. jaanuaril``."""
    commencement_match = re.search(r"\b(?:jõustu(?:b|vad)|rakendatakse)\b", text, re.IGNORECASE)
    if commencement_match is not None:
        text = text[commencement_match.start():]
    month_prefixes = (
        ("jaanuar", "01"),
        ("veebruar", "02"),
        ("märts", "03"),
        ("aprill", "04"),
        ("mai", "05"),
        ("juuni", "06"),
        ("juuli", "07"),
        ("august", "08"),
        ("septembr", "09"),
        ("oktoobr", "10"),
        ("novembr", "11"),
        ("detsembr", "12"),
    )
    match = re.search(
        r"(\d{4})\.\s*aasta\s+(\d{1,2})\.\s*([A-Za-zÕÄÖÜŠŽõäöüšž]+)",
        text,
        re.IGNORECASE,
    )
    if match:
        year = match.group(1)
        day = int(match.group(2))
        month_token = match.group(3).lower()
        for prefix, month in month_prefixes:
            if month_token.startswith(prefix):
                return f"{year}-{month}-{day:02d}"
        return ""
    match = re.search(
        r"(\d{1,2})\.\s*([A-Za-zÕÄÖÜŠŽõäöüšž]+)\s+(\d{4})\.\s*a",
        text,
        re.IGNORECASE,
    )
    if not match:
        return ""
    day = int(match.group(1))
    month_token = match.group(2).lower()
    year = match.group(3)
    for prefix, month in month_prefixes:
        if month_token.startswith(prefix):
            return f"{year}-{month}-{day:02d}"
    return ""


def _strip_ee_quoted_payload_spans(text: str) -> str:
    """Remove quoted payload spans before scanning a clause for operative timing."""
    stripped = text
    for pattern in (
        r"\u201e.*?(?:\u201d|\")",
        r"\u02ee.*?\u02ee",
        r"\u00ab.*?\u00bb",
        r"\".*?\"",
    ):
        stripped = re.sub(pattern, " ", stripped, flags=re.DOTALL)
    return re.sub(r"\s+", " ", stripped).strip()


def _old_format_html_commencement_blocks(text: str) -> tuple[str, ...]:
    """Return flat-HTML section blocks that are themselves commencement provisions."""
    blocks = re.split(
        r"(?=\s*§\s+\d[\d\s¹²³⁴⁵⁶⁷⁸⁹⁰]*\.\s+)",
        text,
    )
    selected: list[str] = []
    for block in blocks:
        candidate = block.strip()
        if not candidate:
            continue
        lower = candidate.lower()
        if "jõustu" not in lower:
            continue
        if re.search(
            r"^\s*§\s+\d[\d\s¹²³⁴⁵⁶⁷⁸⁹⁰]*\.\s+(?:seaduse|määruse)\s+jõustumine\b",
            candidate,
            re.IGNORECASE,
        ):
            selected.append(candidate)
            continue
        if re.search(
            r"^\s*(?:Käesolev\s+(?:seadus|määrus)|Määrus)\s+jõustub\b",
            candidate,
            re.IGNORECASE,
        ):
            selected.append(candidate)
    return tuple(selected)


_EE_COMMENCEMENT_MONTH = (
    r"(?:jaanuaril|veebruaril|märtsil|aprillil|mail|juunil|juulil|augustil|"
    r"septembril|oktoobril|novembril|detsembril)"
)
_EE_COMMENCEMENT_DATE_SURFACE = (
    rf"(?:\d{{4}}\. aasta \d{{1,2}}\. {_EE_COMMENCEMENT_MONTH}"
    rf"|\d{{1,2}}\. {_EE_COMMENCEMENT_MONTH} \d{{4}}\. a(?:astal)?)"
)
_EE_INLINE_COMMENCEMENT_EXCEPTION_START_RE = compile_classifier_regex(
    r"\b(?:Käesolev (?:seadus|määrus)|Määrus) jõustub (?P<ordinary>[^,;]{1,100}),? välja arvatud\b",
    re.IGNORECASE,
    classifier_id="estonia.grafter.inline_commencement_exception_start",
    enable_prefilter=False,
)
_EE_ACT_COMMENCEMENT_CUE_RE = compile_classifier_regex(
    r"(?:\bKäesolev (?:seadus|määrus)|"
    r"(?:\A|[.!?] )(?:\([0-9]{1,3}+\) )?[„«\"]?Määrus) jõustub\b",
    re.IGNORECASE,
    classifier_id="estonia.grafter.act_commencement_cue",
    enable_prefilter=False,
)
_EE_COMMENCEMENT_ENABLING_EXCEPTION_RE = compile_classifier_regex(
    r"\bvolitusnormid, mis jõustuvad käesoleva paragrahvi lõikes [0-9]{1,3} sätestatud ajal\b",
    re.IGNORECASE,
    classifier_id="estonia.grafter.commencement_enabling_exception",
    enable_prefilter=False,
)
_EE_COMMENCEMENT_EXACT_DATE_RE = compile_classifier_regex(
    _EE_COMMENCEMENT_DATE_SURFACE,
    re.IGNORECASE,
    classifier_id="estonia.grafter.inline_commencement_exact_date",
    enable_prefilter=False,
)
_EE_INLINE_COMMENCEMENT_LEADING_RE = compile_classifier_regex(
    r"\([0-9]{1,3}\)",
    re.IGNORECASE,
    classifier_id="estonia.grafter.inline_commencement_leading",
    enable_prefilter=False,
)
_EE_INLINE_COMMENCEMENT_CLOSING_RE = compile_classifier_regex(
    r"jõustu(?:b|vad) "
    r"(?P<exception>"
    + _EE_COMMENCEMENT_DATE_SURFACE
    + r")\.",
    re.IGNORECASE,
    classifier_id="estonia.grafter.inline_commencement_exception",
    enable_prefilter=False,
)
_EE_INLINE_COMMENCEMENT_UNRESOLVED_RULE = "ee_old_format_commencement_group_unresolved"


@dataclass(frozen=True)
class _EEOldFormatCommencement:
    items: Mapping[tuple[str, str], str]
    sections: Mapping[str, str]
    ordinary: str
    unresolved: str = ""
    inline: str = ""


def _exact_old_format_commencement_date(surface: str) -> str:
    if _EE_COMMENCEMENT_EXACT_DATE_RE.fullmatch(surface) is None:
        return ""
    effective = _old_format_commencement_date(surface)
    if not effective:
        return ""
    try:
        return date.fromisoformat(effective).isoformat()
    except ValueError:
        return ""


def _extract_old_format_commencement_effects(
    root: XmlElement,
    *,
    fallback_effective: str = "",
) -> _EEOldFormatCommencement:
    """Read commencement clauses that assign dates to amendment-act sections/items."""
    item_effects: dict[tuple[str, str], str] = {}
    section_effects: dict[str, str] = {}
    whole_act_effective = ""
    unqualified_clause = ""
    inline_clause = ""

    def _plain_html_text(raw_html: str) -> str:
        text = _html.unescape(raw_html).replace("\xa0", " ")
        text = re.sub(r"<[^>]+>", " ", text)
        return re.sub(r"\s+", " ", text).strip()

    def _structured_commencement_sources(para: XmlElement) -> list[str]:
        """Read commencement exceptions in publisher blocks and explicit continuations."""
        blocks = [para.text or ""]
        for element in para:
            role = element.tag.rsplit("}", 1)[-1]
            if role == "loige":
                blocks.append(element.text or "")
                for child in element:
                    if child.tag.rsplit("}", 1)[-1] not in {"loigeNr", "kuvatavNr", "muutmismarge"}:
                        blocks.append(" ".join(child.itertext()))
                    blocks.append(child.tail or "")
            elif role not in {"paragrahvNr", "kuvatavNr", "paragrahvPealkiri", "muutmismarge"}:
                blocks.append(" ".join(element.itertext()))
            blocks.append(element.tail or "")
        selected: list[str] = []
        previous = ""
        for raw_block in blocks:
            block = _plain_html_text(raw_block)
            if not block:
                continue
            # An unfinished prose block, or an explicit continuation, may
            # straddle markup. A completed clause cannot acquire an exception
            # from independent prose, editorial metadata or a later annex.
            folded = block.casefold().lstrip(",; ")
            if previous and (
                not previous.endswith((".", "!", "?"))
                or folded.startswith("välja arvatud")
            ):
                if _EE_ACT_COMMENCEMENT_CUE_RE.search(previous):
                    combined = f"{previous} {block}"
                    if "välja arvatud" in combined.casefold():
                        selected.append(combined)
                        previous = block
                        continue
            for projection in (block, _strip_ee_quoted_payload_spans(block)):
                cue = _EE_ACT_COMMENCEMENT_CUE_RE.search(projection)
                if cue is not None and "välja arvatud" in projection[cue.end():].casefold():
                    selected.append(block)
                    break
            previous = block
        return selected

    def _record_inline_commencement_group(sentence: str) -> str:
        nonlocal inline_clause
        if inline := _EE_INLINE_COMMENCEMENT_EXCEPTION_START_RE.search(sentence):
            # The data beyond the group's date is part of the authored
            # restriction. A compound or conditional tail cannot use the
            # older first-date projection.
            subject, marker, tail = sentence[inline.end():].casefold().strip().partition(", mis ")
            parsed = _EE_INLINE_COMMENCEMENT_CLOSING_RE.fullmatch(tail) if marker else None
            subject_kind, _, members = subject.partition(" ")
            prefix = sentence[:inline.start()].strip()
            if (
                parsed is not None and subject_kind in {"§", "§-d"} and len(members) <= 80
                and (not prefix or _EE_INLINE_COMMENCEMENT_LEADING_RE.fullmatch(prefix))
            ):
                ordinary = _exact_old_format_commencement_date(inline["ordinary"].strip())
                effective = _exact_old_format_commencement_date(parsed["exception"])
                section_source, item_marker, item_source = members.partition(" punkt")
                sections = _parse_complete_ee_label_list(section_source)
                items = (
                    _parse_complete_ee_label_list(item_source.removeprefix("id").strip())
                    if item_marker and item_source.startswith((" ", "id ")) else None
                )
                if ordinary and effective and sections and len(sections) == 1 and items:
                    item_effects.update({(sections[0], item): effective for item in items})
                    inline_clause = sentence
                    return ordinary
        return ""

    def _record_commencement_clause(sentence: str, whole_act_effective: str = "") -> str:
        sentence_lower = sentence.lower()
        if (
            not re.search(r"\bjõustu(?:b|vad)\b", sentence_lower)
            and "rakendatakse" not in sentence_lower
            and "üldises korras" not in sentence_lower
        ):
            return whole_act_effective
        effective = _old_format_commencement_date(sentence)
        if (
            effective
            and re.search(
                r"\b(?:Käesolev\s+(?:seadus|määrus)|Määrus)\s+jõustub\b",
                sentence,
                re.IGNORECASE,
            )
            and "§" not in sentence
        ):
            whole_act_effective = effective
        if not effective and "üldises korras" in sentence.lower():
            effective = whole_act_effective
        if not effective:
            effective = fallback_effective
        if not effective:
            return whole_act_effective
        item_spans: list[tuple[int, int]] = []
        for match in re.finditer(
            r"§\s*(\d[\d\s¹²³⁴⁵⁶⁷⁸⁹⁰]*)\s+"
            r"punkt(?:id|i|e)?\s+(.+?)"
            r"(?=(?:\s+(?:ning|ja)\s+§|\s*,\s*§|\s+jõustu(?:b|vad)\b|$))",
            sentence,
            re.IGNORECASE | re.DOTALL,
        ):
            section_label = _normalize_num(match.group(1))
            item_labels = _parse_commencement_item_labels(match.group(2))
            for item_label in item_labels:
                item_effects[(section_label, item_label)] = effective
            item_spans.append(match.span())
        section_sentence = sentence
        for start, end in reversed(item_spans):
            section_sentence = section_sentence[:start] + section_sentence[end:]
        section_labels = _iter_commencement_section_label_groups(section_sentence)
        for section_label in section_labels:
            section_effects[section_label] = effective
        return whole_act_effective

    def _whole_act_effective_from_clauses(clauses: list[str]) -> str:
        for sentence in clauses:
            explicit_date = _old_format_commencement_date(sentence)
            if (
                explicit_date
                and re.search(
                    r"\b(?:Käesolev\s+(?:seadus|määrus)|Määrus)\s+jõustub\b",
                    sentence,
                    re.IGNORECASE,
                )
                and "§" not in sentence
            ):
                return explicit_date
        return ""

    published_groups: list[str] = []
    legacy_groups: list[str] = []
    direct_sections = {
        para
        for body in root if body.tag.rsplit("}", 1)[-1] == "sisu"
        for para in body if para.tag.rsplit("}", 1)[-1] == "paragrahv"
    }
    inline_source = ""
    structured_sources: list[str] = []
    for para in root.iter():
        if para.tag.rsplit("}", 1)[-1] != "paragrahv":
            continue
        headings = [node for node in para if node.tag.rsplit("}", 1)[-1] == "paragrahvPealkiri"]
        if not headings:
            continue
        title = "".join(headings[0].itertext()).lower()
        if not any(stem in title for stem in ("jõustum", "rakendamine", "rakendussätt")):
            continue
        body = [para.text or ""]
        content: list[XmlElement] = []
        numbering: dict[str, str] = {}
        for child in para:
            name = child.tag.rsplit("}", 1)[-1]
            if name in {"paragrahvNr", "kuvatavNr"} and name not in numbering and not len(child):
                numbering[name] = (child.text or "").strip()
            elif name != "paragrahvPealkiri":
                body.extend(child.itertext())
                content.append(child)
            body.append(child.tail or "")
        published_groups.append(_plain_html_text(" ".join(body)))
        structured_sources.extend(_structured_commencement_sources(para))
        # The closed grant is witnessed in ordinary prose directly inside a
        # published commencement section. A wrapped or quoted subtree does
        # not establish the same source role by having identical text.
        if (
            para in direct_sections
            and len(headings) == 1 and not len(headings[0])
            and title.strip() in {"jõustumine", "seaduse jõustumine", "määruse jõustumine"}
            and (label := numbering.get("paragrahvNr", "")).isdigit()
            and numbering.get("kuvatavNr", f"§ {label}.") == f"§ {label}."
            and len(content) == 1
        ):
            wrapper = content[0]
            if wrapper.tag.rsplit("}", 1)[-1] == "sisuTekst" and len(wrapper) == 1:
                line = wrapper[0]
                if (
                    line.tag.rsplit("}", 1)[-1] == "tavatekst" and not len(line)
                    and re.sub(r"\s+", " ", line.text or "").strip() == published_groups[-1]
                ):
                    inline_source = published_groups[-1]
        legacy_groups.append(_strip_ee_quoted_payload_spans(_plain_html_text(" ".join(
            para.itertext()
        ))))

    structured = bool(legacy_groups)
    if not structured:
        html_texts: list[str] = []
        for el in root.iter():
            if el.tag.rsplit("}", 1)[-1] != "HTMLKonteiner" or not el.text:
                continue
            plain = _plain_html_text(el.text)
            if "jõustu" not in plain.lower():
                continue
            html_texts.extend(_old_format_html_commencement_blocks(_strip_ee_quoted_payload_spans(plain)))
            published_groups.extend(_old_format_html_commencement_blocks(plain))
        if html_texts:
            legacy_groups.append(" ".join(html_texts))

    enabling_exception = False
    if not structured:
        for group in (*published_groups, *legacy_groups):
            cue = _EE_ACT_COMMENCEMENT_CUE_RE.search(group)
            if cue is not None:
                exceptions = group[cue.end():].casefold().split("välja arvatud")[1:]
                enabling_exception |= any(_EE_COMMENCEMENT_ENABLING_EXCEPTION_RE.search(tail) for tail in exceptions)
    if structured_sources or enabling_exception:
        # Only the entire authored group can bind the exception. The legacy
        # projection detects candidates but may have deleted scope or conditions.
        if structured_sources and len(published_groups) == 1 and inline_source:
            whole_act_effective = _record_inline_commencement_group(inline_source)
        if not whole_act_effective:
            unqualified_clause = " ".join(structured_sources or published_groups or legacy_groups)
    else:
        for group in legacy_groups:
            clauses = re.findall(
                r"((?:\(\d+\)\s*)?"
                r"(?:Käesolev\s+(?:seadus|määrus)|Käesoleva\s+(?:seaduse|määruse)|Määruse|Määrus)\b.+?"
                r"(?:jõustu(?:b|vad)|rakendatakse)\b.+?)"
                r"(?=(?:\s+(?:\(\d+\)\s*)?"
                r"(?:Käesolev\s+(?:seadus|määrus)|Käesoleva\s+(?:seaduse|määruse)|Määruse|Määrus)\b|$))",
                group,
                re.IGNORECASE | re.DOTALL,
            )
            whole_act_effective = _whole_act_effective_from_clauses([clause.strip() for clause in clauses])
            for sentence in clauses:
                whole_act_effective = _record_commencement_clause(sentence.strip(), whole_act_effective)

    return _EEOldFormatCommencement(
        MappingProxyType(item_effects), MappingProxyType(section_effects),
        whole_act_effective, unqualified_clause, inline_clause,
    )


def _old_format_target_has_ref_owned_slice(
    *,
    target_section_labels: tuple[str, ...],
    item_effects: Mapping[tuple[str, str], str],
    section_effects: Mapping[str, str],
    ref_effective: str,
) -> bool:
    """Return whether the current ref slice owns any delayed content for the target."""
    if not ref_effective or not target_section_labels:
        return True
    act_has_slice = any(effective == ref_effective for effective in section_effects.values()) or any(
        effective == ref_effective for effective in item_effects.values()
    )
    if not act_has_slice:
        return True
    target_has_slice = any(
        section_effects.get(section_label) == ref_effective
        for section_label in target_section_labels
    ) or any(
        section_label in target_section_labels and effective == ref_effective
        for (section_label, _item_label), effective in item_effects.items()
    )
    return target_has_slice


def _extract_old_format_target_section_labels(
    root: XmlElement,
    target_title: str,
) -> tuple[str, ...]:
    """Find old-format amendment-act paragraph numbers targeting ``target_title``."""
    if not target_title:
        return ()
    def _normalize_title(title: str) -> str:
        normalized = re.sub(r"\s+muutmine\s*$", "", title.strip(), flags=re.IGNORECASE)
        return _paragrahv_to_act_id(normalized)

    normalized_target = _normalize_title(target_title)
    labels: list[str] = []
    for para in root.iter():
        tag = para.tag.split("}")[-1] if "}" in para.tag else para.tag
        if tag != "paragrahv":
            continue
        para_nr = ""
        para_title = ""
        para_text = ""
        for child in para:
            child_tag = child.tag.split("}")[-1] if "}" in child.tag else child.tag
            if child_tag == "paragrahvNr":
                para_nr = "".join(str(text) for text in child.itertext()).strip()
            elif child_tag == "paragrahvPealkiri":
                para_title = "".join(str(text) for text in child.itertext()).strip()
            elif child_tag in {"loige", "sisuTekst"} and not para_text:
                para_text = " ".join(str(text) for text in child.itertext())
                para_text = para_text.replace("\xa0", " ")
                para_text = re.sub(r"\s+", " ", para_text).strip()
        candidate_title = para_title
        if not candidate_title and para_text:
            intro = para_text.split("tehakse järgmised muudatused", 1)[0].strip(" :")
            candidate_title = intro
        if para_nr and candidate_title and (
            _normalize_title(candidate_title) == normalized_target
            or _tr_old_format_section_matches_target(target_title, candidate_title)
        ):
            labels.append(_normalize_num(para_nr))
    return tuple(dict.fromkeys(labels))


def _old_format_plain_intro_target_section(text: str) -> str | None:
    """Extract carried target section from flat old-format intro prose."""
    if not text:
        return None
    normalized = re.sub(r"\s+", " ", text.replace("\xa0", " ")).strip()
    first_clause = re.search(
        r"(?:^|\s)\d[\d\s¹²³⁴⁵⁶⁷⁸⁹⁰]*\)\s+"
        r"(?=(?:lõige|lõiked|lõiget|lõike|paragrahvi|paragrahv|§|punkt)\b)",
        normalized,
        re.IGNORECASE,
    )
    intro = normalized[: first_clause.start()] if first_clause is not None else normalized
    matches = list(
        re.finditer(
            r"(?:§(?:-s|-st|-le|-ga|-des|-dega)?|paragrahvi(?:s|st)?|paragrahv)\s*"
            r"(\d[\d\s¹²³⁴⁵⁶⁷⁸⁹⁰]*)",
            intro,
            re.IGNORECASE,
        )
    )
    if not matches:
        return None
    return _normalize_num(matches[-1].group(1))


_EE_OLD_FORMAT_COMMENCEMENT_ITEM_EFFECTIVE_RULE = "ee_old_format_commencement_item_effective"
_EE_OLD_FORMAT_COMMENCEMENT_SECTION_EFFECTIVE_RULE = "ee_old_format_commencement_section_effective"
_EE_OLD_FORMAT_COMMENCEMENT_WHOLE_ACT_DEFAULT_RULE = "ee_old_format_commencement_whole_act_default"


def _apply_old_format_commencement_effects(
    commencement: _EEOldFormatCommencement,
    ops: list[LegalOperation],
    *,
    target_section_labels: tuple[str, ...] = (),
    fallback_effective: str = "",
    source_id: str = "",
) -> list[LegalOperation]:
    """Stamp old-format item-local commencement dates onto tagged operations."""
    # Inline exceptions govern the completed stream, including frontloaded
    # and specialised source readers. Do not resolve one parser branch alone.
    if (commencement.inline or commencement.unresolved) and not source_id:
        return ops
    item_effects = commencement.items
    section_effects = commencement.sections
    whole_act_effective = commencement.ordinary
    if not (item_effects or section_effects or whole_act_effective or commencement.unresolved):
        return ops

    updated_ops: list[LegalOperation] = []
    exceptional_item_sections = {section for section, _item in item_effects}
    for op in ops:
        if op.action is StructuralAction.META:
            updated_ops.append(op)
            continue
        source = op.source
        if not (commencement.inline or commencement.unresolved) and (source is None or source.effective):
            updated_ops.append(op)
            continue
        amendment_section = _old_format_provenance_value(op, "old_format_amendment_section:")
        amendment_item = _old_format_provenance_value(op, "old_format_amendment_item:")
        unresolved = commencement.unresolved
        if not amendment_section and not commencement.inline and len(target_section_labels) == 1:
            amendment_section = target_section_labels[0]
        effective = ""
        rule_id = ""
        if (amendment_section, amendment_item) in item_effects:
            effective = item_effects[(amendment_section, amendment_item)]
            rule_id = _EE_OLD_FORMAT_COMMENCEMENT_ITEM_EFFECTIVE_RULE
        elif amendment_section in section_effects:
            effective = section_effects[amendment_section]
            rule_id = _EE_OLD_FORMAT_COMMENCEMENT_SECTION_EFFECTIVE_RULE
        if (
            not effective
            and fallback_effective
            and whole_act_effective == fallback_effective
            and amendment_section
        ):
            effective = whole_act_effective
            rule_id = _EE_OLD_FORMAT_COMMENCEMENT_WHOLE_ACT_DEFAULT_RULE
        if commencement.inline:
            if not amendment_section or (amendment_section in exceptional_item_sections and not amendment_item):
                unresolved = commencement.inline
            if not effective:
                effective = whole_act_effective
                rule_id = _EE_OLD_FORMAT_COMMENCEMENT_WHOLE_ACT_DEFAULT_RULE
            if source is None or (source.effective and source.effective != effective):
                unresolved = commencement.inline
        if unresolved:
            residual = _ee_parse_residual_op(
                unresolved, source or OperationSource(statute_id=source_id), op.sequence,
                rule_id=_EE_INLINE_COMMENCEMENT_UNRESOLVED_RULE, parser_action="commencement",
                unconsumed=unresolved,
            )
            updated_ops.append(replace(
                residual,
                raw_text=unresolved[:400],
                provenance_tags=(*op.provenance_tags, *residual.provenance_tags),
            ))
            continue
        if not effective or source is None or source.effective:
            updated_ops.append(op)
            continue
        tags = op.provenance_tags if rule_id in op.provenance_tags else (*op.provenance_tags, rule_id)
        updated_ops.append(
            replace(
                op,
                source=replace(source, effective=effective),
                provenance_tags=tags,
            )
        )
    return updated_ops


def _extract_new_format_default_slice_ownership(
    root: XmlElement,
) -> tuple[str, set[tuple[str, str]], set[str]]:
    """Read new-format whole-act default commencement plus general-order exceptions."""
    whole_act_effective = ""
    general_order_items: set[tuple[str, str]] = set()
    general_order_sections: set[str] = set()
    for para in root.iter():
        tag = para.tag.split("}")[-1] if "}" in para.tag else para.tag
        if tag != "paragrahv":
            continue
        title = ""
        for child in para:
            child_tag = child.tag.split("}")[-1] if "}" in child.tag else child.tag
            if child_tag == "paragrahvPealkiri":
                title = "".join(str(text) for text in child.itertext()).strip()
                break
        para_text = " ".join(text.strip() for text in para.itertext() if text and text.strip())
        para_text = _html.unescape(para_text).replace("\xa0", " ")
        para_text = re.sub(r"<[^>]+>", " ", para_text)
        para_text = re.sub(r"\s+", " ", para_text).strip()
        para_text = _strip_ee_quoted_payload_spans(para_text)
        if "jõustum" not in title.lower() and "jõustu" not in para_text.lower():
            continue
        clauses = re.findall(
            r"((?:Käesolev seadus|Käesoleva seaduse)\b.+?jõustu(?:b|vad)\b.+?)"
            r"(?=(?:\s+(?:Käesolev seadus|Käesoleva seaduse)\b|$))",
            para_text,
            re.IGNORECASE | re.DOTALL,
        )
        for sentence in clauses:
            sentence = sentence.strip()
            if "jõustu" not in sentence.lower():
                continue
            explicit_date = _old_format_commencement_date(sentence)
            if (
                explicit_date
                and re.search(r"\bKäesolev seadus jõustub\b", sentence, re.IGNORECASE)
                and "§" not in sentence
            ):
                whole_act_effective = explicit_date
            if "üldises korras" not in sentence.lower():
                continue
            item_spans: list[tuple[int, int]] = []
            for match in re.finditer(
                r"§\s*(\d[\d\s¹²³⁴⁵⁶⁷⁸⁹⁰]*)\s+"
                r"punkt(?:id|i)?\s+(.+?)"
                r"(?=(?:\s+(?:ning|ja)\s+§|\s*,\s*§|\s+jõustu(?:b|vad)\b|$))",
                sentence,
                re.IGNORECASE | re.DOTALL,
            ):
                section_label = _normalize_num(match.group(1))
                item_labels = _parse_commencement_item_labels(match.group(2))
                for item_label in item_labels:
                    general_order_items.add((section_label, item_label))
                item_spans.append(match.span())
            section_sentence = sentence
            for start, end in reversed(item_spans):
                section_sentence = section_sentence[:start] + section_sentence[end:]
            for section_label in _iter_commencement_section_label_groups(section_sentence):
                general_order_sections.add(section_label)
    return whole_act_effective, general_order_items, general_order_sections


def _apply_new_format_default_slice_effects(
    root: XmlElement,
    ops: list[LegalOperation],
    *,
    fallback_effective: str = "",
) -> list[LegalOperation]:
    """Assign new-format later-slice default ownership without mis-tagging general-order exceptions."""
    if not fallback_effective:
        return ops
    whole_act_effective, general_order_items, general_order_sections = (
        _extract_new_format_default_slice_ownership(root)
    )
    if not whole_act_effective and not general_order_items and not general_order_sections:
        return ops

    def _stamp_empty_ops(effective: str) -> list[LegalOperation]:
        if not effective:
            return ops
        updated_ops: list[LegalOperation] = []
        for op in ops:
            source = op.source
            if source is None or source.effective:
                updated_ops.append(op)
                continue
            updated_ops.append(replace(op, source=replace(source, effective=effective)))
        return updated_ops

    target_sections = {
        _old_format_provenance_value(op, "old_format_amendment_section:")
        for op in ops
        if _old_format_provenance_value(op, "old_format_amendment_section:")
    }
    has_same_section_general_order = bool(
        {section_label for section_label, _item_label in general_order_items}.intersection(target_sections)
        or general_order_sections.intersection(target_sections)
    )
    if not has_same_section_general_order:
        return _stamp_empty_ops(whole_act_effective)

    updated_ops: list[LegalOperation] = []
    current_is_whole_act_default = whole_act_effective == fallback_effective
    for op in ops:
        source = op.source
        if source is None:
            updated_ops.append(op)
            continue
        has_old_format_provenance = bool(
            _old_format_provenance_value(op, "old_format_amendment_section:")
        )
        amendment_section = _old_format_provenance_value(op, "old_format_amendment_section:")
        amendment_item = _old_format_provenance_value(op, "old_format_amendment_item:")
        explicit_general_order = (
            (amendment_section, amendment_item) in general_order_items
            or amendment_section in general_order_sections
        )
        if explicit_general_order:
            if current_is_whole_act_default:
                if has_old_format_provenance:
                    updated_ops.append(op)
                    continue
                if source.effective == fallback_effective:
                    updated_ops.append(replace(op, source=replace(source, effective="")))
                    continue
            elif not source.effective:
                updated_ops.append(replace(op, source=replace(source, effective=fallback_effective)))
                continue
        else:
            if current_is_whole_act_default:
                if not source.effective:
                    updated_ops.append(replace(op, source=replace(source, effective=fallback_effective)))
                    continue
            elif not source.effective and whole_act_effective:
                updated_ops.append(replace(op, source=replace(source, effective=whole_act_effective)))
                continue
        updated_ops.append(op)
    return updated_ops


# ---------------------------------------------------------------------------
# IRNode apply helpers (Estonia-specific; pure functional via tree_ops)
# ---------------------------------------------------------------------------


def _parse_section_blocks(content: str) -> list[IRNode]:
    """Parse section blocks from content into a list of section IRNodes.

    Helper shared by _parse_chapter_payload for both chapter-level and
    division-level section parsing.
    """
    # Split on real section starts like "§ 52 1 . Title" or "§ 3. (1) ...".
    # Do not split on in-text citations such as "raamatupidamise seaduse § 13 2.
    # lõikest", where the lowercase continuation is citation prose, not a new
    # section heading/body.
    sect_blocks = re.split(
        r"(?=§\s*\d[\d\s]*\.\s*(?:[A-ZÕÄÖÜ0-9„«(]))",
        content,
    )
    section_nodes: list[IRNode] = []
    for block in sect_blocks:
        block = block.strip()
        if not block or not block.startswith("§"):
            continue
        # Extract section number: "§ 11 1 ." → "11_1"
        m_num = re.match(
            r"§\s*(\d[\d\s]*)\.\s*(?=[A-ZÕÄÖÜ0-9„«(])",
            block,
        )
        if not m_num:
            continue
        sec_label = _normalize_num(m_num.group(1).strip())
        parsed_sec = _parse_section_payload(block, kind=IRNodeKind.SECTION)
        text = parsed_sec.text
        children = parsed_sec.children
        if not children:
            split_title, split_body = _section_payload_title_body_parts(block)
            if split_title and split_body:
                text = split_title
                children = (
                    IRNode(
                        kind=IRNodeKind.SUBSECTION,
                        label="1",
                        text=_strip_rt_editorial_parentheticals(split_body),
                        attrs={
                            "source_cleanup_rules": (_EE_REPEATED_SECTION_HEADING_BODY_RULE,),
                            "section_level_heading_text": split_title,
                        },
                    ),
                )
        section_nodes.append(
            IRNode(
                kind=IRNodeKind.SECTION,
                label=sec_label,
                text=text,
                children=children,
            )
        )
    return section_nodes


def _section_payload_title_body_parts(block: str) -> tuple[str, str]:
    """Split a section payload with no subsection markers into title/body parts."""
    stripped = block.strip().replace("\x01", " ")
    match = re.match(
        r"^§\s*\d[\d\s_]*[.]\s*(?P<rest>.+)$",
        stripped,
        re.DOTALL,
    )
    if match is None:
        return "", stripped
    rest = re.sub(r"\s+", " ", match.group("rest")).strip()
    if not rest:
        return "", ""
    words = rest.split()
    if len(words) < 4:
        return "", rest
    max_title_words = min(8, len(words) // 2)
    for count in range(1, max_title_words + 1):
        title = " ".join(words[:count])
        body_prefix = " ".join(words[count: count + count])
        if body_prefix == title:
            return title, " ".join(words[count:])
    return "", rest


def _parse_chapter_payload(content: str, chapter_label: str) -> IRNode:
    """Parse a whole-chapter insert payload into a structured chapter IRNode.

    Input is the quoted content from "seadust täiendatakse N. peatükiga järgmises
    sõnastuses: „N. peatükk Title [N. jagu DivTitle] § N1. Sect1Title\x01 (1) ..."

    Handles two structures:
    1. Flat: chapter → sections directly
    2. With divisions: chapter → division → sections

    Produces:
        chapter(label=chapter_label, text=chapter_title,
            children=[section(...), ...])       # flat
        OR
        chapter(label=chapter_label, text=chapter_title,
            children=[division(label="1", children=[section, ...]), ...])
    """
    # Extract chapter title: text between "peatükk" and the first "§" or "N. jagu"
    m_ch = re.match(
        r"^\s*\d[\d\s_]*[.]\s*peatükk\s+(.*?)(?=§\s*\d|\d[\d\s]*[.]\s*jagu\b|$)",
        content,
        re.DOTALL,
    )
    ch_title = m_ch.group(1).strip() if m_ch else ""

    # Check for divisions: "N. jagu DivTitle" before sections
    # Pattern: "\d+. jagu" marks a division start
    div_pattern = r"(?=\b\d+[.]\s*jagu\b)"
    if re.search(div_pattern, content):
        # Split on division boundaries
        div_blocks = re.split(div_pattern, content)
        children: list[IRNode] = []
        for dblock in div_blocks:
            dblock = dblock.strip()
            m_div = re.match(r"^(\d+)[.]\s*jagu\s+(.*?)(?=§\s*\d|$)", dblock, re.DOTALL)
            if not m_div:
                continue
            div_label = m_div.group(1).strip()
            div_text_and_sects = dblock[m_div.start() :]
            # Extract division title (text before first §)
            m_div_title = re.match(r"^\d+[.]\s*jagu\s+(.*?)(?=§\s*\d)", div_text_and_sects, re.DOTALL)
            div_title = m_div_title.group(1).strip() if m_div_title else ""
            # Parse sections within this division
            sects = _parse_section_blocks(dblock)
            children.append(
                IRNode(
                    kind=IRNodeKind.DIVISION,
                    label=div_label,
                    text=div_title,
                    children=tuple(sects),
                )
            )
        return IRNode(kind=IRNodeKind.CHAPTER, label=chapter_label, text=ch_title, children=tuple(children))

    # No divisions — flat chapter with sections directly.
    section_nodes = _parse_section_blocks(content)
    return IRNode(kind=IRNodeKind.CHAPTER, label=chapter_label, text=ch_title, children=tuple(section_nodes))


def _parse_division_payload(content: str, division_label: str) -> IRNode:
    """Parse a whole-division payload into a structured division IRNode."""
    m_div_title = re.match(
        r"^\s*\d[\d\s_]*[.]\s*jagu\s+(.*?)(?=§\s*\d|$)",
        content,
        re.DOTALL,
    )
    div_title = m_div_title.group(1).strip() if m_div_title else ""
    return IRNode(
        kind=IRNodeKind.DIVISION,
        label=division_label,
        text=div_title,
        children=tuple(_parse_section_blocks(content)),
    )




def _parse_section_payload(text: str, kind: IRNodeKind = IRNodeKind.SECTION) -> IRNode:
    """Parse flat payload text into a structured section IRNode.

    Amendment replace payloads come as a single string like:
        "§ 5. Title text (1) First subsection. (2) Second subsection."

    The oracle has structured IRNodes:
        section(text="Title text", children=[sub(1,"First..."), sub(2,"Second...")])

    This function:
        1. Strips the leading "§ N." marker (redundant with label)
        2. Splits at subsection markers "(N)" to extract title + body
        3. Returns a structured IRNode matching the oracle format

    If no subsection markers found, returns the full text as section.text
    with no children (same as before for heading-only replacements).
    """
    # Strip leading section-number markers from whole-section payloads.
    stripped = re.sub(r"^(?:§\s*)?\d[\d\s_]*(?:\.\s*|\s+)", "", text.strip(), count=1)

    # Split at subsection markers: (N) at start of subsection
    # Pattern: split on "(N)" where N is 1+ digits, possibly with superscript
    subsection_marker = r"\(\s*\d{1,3}(?:[\s_]\d{1,3})?\s*\)\s*"
    parts = re.split(rf"(?={subsection_marker})", stripped)

    title_part = parts[0].strip() if parts else stripped.strip()
    subsection_parts = parts[1:] if len(parts) > 1 else []

    if not subsection_parts:
        # No explicit (N) subsection markers found.
        # Check for \x01 boundary marker inserted by parse_html_op_items:
        # "<b>§ N. Title</b><p>Body</p>" → "§ N. Title\x01 Body" after
        # HTML-stripping with bold boundary preservation.  Split at \x01
        # to produce title="Title" + subsection:1="Body".
        if "\x01" in title_part:
            title_raw, body_raw = title_part.split("\x01", 1)
            title_raw = _strip_rt_editorial_parentheticals(title_raw.strip())
            body_raw = _strip_rt_editorial_parentheticals(body_raw.strip())
            if body_raw:
                # Split item markers "1) ... 2) ..." into item children, same
                # as the (N) subsection path below.
                # Guard: only treat as item list if first item has label "1"
                # (prevents false splits on "60–61)" citation suffixes).
                intro_x, item_children_x = _parse_inline_item_children(body_raw)
                sub1 = IRNode(kind=IRNodeKind.SUBSECTION, label="1", text=intro_x, children=tuple(item_children_x))
                return IRNode(kind=kind, label="", text=title_raw, children=(sub1,))
            return IRNode(kind=kind, label="", text=title_raw, children=())
        # No boundary marker — return as flat text (heading-only replacement).
        return IRNode(
            kind=kind,
            label="",
            text=_strip_rt_editorial_parentheticals(title_part),
            children=(),
        )

    # Strip \x01 from the title part (bold-boundary sentinel may be there
    # when the text has "§ N. Title\x01 (1) Body..." form).
    title_part = _strip_rt_editorial_parentheticals(title_part.replace("\x01", "").strip())

    # Build children from subsection parts
    children: list[IRNode] = []
    for sp in subsection_parts:
        m = re.match(r"\(\s*(\d{1,3}(?:[\s_]\d{1,3})?)\s*\)\s*(.*)", sp, re.DOTALL)
        if m:
            sub_label = re.sub(r"\s+", "_", m.group(1).strip())
            attrs = (
                {"source_cleanup_rule": _EE_SPACED_SUPERSCRIPT_SUBSECTION_MARKER_RULE}
                if "_" in sub_label and re.match(r"\(\s*\d{1,3}[\s_]\d{1,3}\s+\)", sp.strip())
                else {}
            )
            sub_text = _strip_rt_editorial_parentheticals(m.group(2).strip())
            # Split item markers "1) ... 2) ... N) ..." into item children.
            # Estonian list items use pattern: "N) text" where N is an integer,
            # or "N N ) text" where the superscript gives a compound label like 4_1.
            intro_text, item_children = _parse_inline_item_children(sub_text)
            if item_children:
                children.append(
                    IRNode(
                        kind=IRNodeKind.SUBSECTION,
                        label=sub_label,
                        text=intro_text,
                        attrs=attrs,
                        children=tuple(item_children),
                    )
                )
            else:
                children.append(IRNode(kind=IRNodeKind.SUBSECTION, label=sub_label, text=sub_text, attrs=attrs))

    return IRNode(kind=kind, label="", text=title_part, children=tuple(children))


def _replace_text_in_subtree(
    node: IRNode,
    old: str,
    new: str,
    *,
    case_inflected: bool = False,
) -> tuple[IRNode, bool]:
    """Replace textual occurrences throughout a subtree."""
    if node.text is not None:
        replaced = (
            _ee_apply_text_replace_value(
                node.text,
                old,
                new,
                case_inflected=case_inflected,
                capitalize_sentence_start=node.kind != IRNodeKind.ITEM,
            )
            or ""
        )
        text_changed = replaced != node.text
    else:
        replaced = node.text or ""
        text_changed = False

    new_children: list[IRNode] = []
    changed = False
    for child in node.children:
        new_child, child_changed = _replace_text_in_subtree(
            child,
            old,
            new,
            case_inflected=case_inflected,
        )
        new_children.append(new_child)
        changed = changed or child_changed

    if text_changed or changed:
        return (
            IRNode(
                kind=node.kind,
                label=node.label,
                text=replaced,
                attrs=dict(node.attrs),
                children=tuple(new_children),
            ),
            True,
        )
    return node, False


def _replace_text_in_subtree_with_spec(
    node: IRNode,
    spec: EETextRewriteSpec,
    *,
    case_inflected: bool | None = None,
    capitalize_sentence_start: bool | None = None,
    single_occurrence: bool = False,
) -> tuple[IRNode, bool]:
    """Replace text in a subtree using a typed rewrite spec."""
    actual_case_inflected = spec.case_inflected if case_inflected is None else case_inflected
    actual_capitalize_sentence_start = (
        node.kind != IRNodeKind.ITEM if capitalize_sentence_start is None else capitalize_sentence_start
    )

    replaced = node.text
    if node.text is not None:
        replaced = _ee_apply_text_replace_spec(
            node.text,
            spec,
            case_inflected=actual_case_inflected,
            capitalize_sentence_start=actual_capitalize_sentence_start,
            single_occurrence=single_occurrence,
        )
        if replaced is None:
            replaced = node.text
    text_changed = replaced != node.text

    new_children: list[IRNode] = []
    changed = False
    for child in node.children:
        new_child, child_changed = _replace_text_in_subtree_with_spec(
            child,
            spec,
            case_inflected=actual_case_inflected,
            capitalize_sentence_start=capitalize_sentence_start,
            single_occurrence=single_occurrence,
        )
        new_children.append(new_child)
        changed = changed or child_changed

    if text_changed or changed:
        return (
            IRNode(
                kind=node.kind,
                label=node.label,
                text=replaced,
                attrs=dict(node.attrs),
                children=tuple(new_children),
            ),
            True,
        )
    return node, False


def _ee_text_replace_match_spans(text: str | None, spec: EETextRewriteSpec) -> tuple[tuple[int, int], ...]:
    """Return unique live-text spans matching a rewrite's source surface."""
    if not text or not spec.old_text:
        return ()
    spans: list[tuple[int, int]] = []
    variants = _ee_text_replace_variants(
        spec.old_text,
        spec.new_text,
        case_inflected=spec.case_inflected,
    )
    for old_variant, _new_variant in variants:
        for match in _ee_text_replace_regex(old_variant, case_inflected=spec.case_inflected).finditer(text):
            span = match.span()
            if span not in spans:
                spans.append(span)
    return tuple(sorted(spans))


def _ee_text_replace_regex_flags(old: str, *, case_inflected: bool) -> int:
    """Return regex flags for source-owned text rewrites.

    Non-inflected uppercase source surfaces are case-significant: a source
    instruction quoting ``Eesvoolu`` must not also rewrite lowercase
    ``eesvoolu`` in the same target. Lowercase source surfaces still match a
    sentence-initial capitalized occurrence, with capitalization handled by the
    replacement routine.
    """
    if case_inflected:
        return re.IGNORECASE
    if any(char.isupper() for char in old):
        return 0
    return re.IGNORECASE


def _ee_repeated_single_occurrence_rewrite_match_count(node: IRNode, spec: EETextRewriteSpec) -> int:
    """Count matches where a single-occurrence insert rewrite would need source disambiguation."""
    if spec.all_occurrences or spec.mode not in {"insert_after", "insert_before"}:
        return 0
    count = len(_ee_text_replace_match_spans(node.text, spec))
    for child in node.children:
        count += _ee_repeated_single_occurrence_rewrite_match_count(child, spec)
    return count


_EE_SOURCE_TYPO_TEXT_REPLACE_RULE = "ee_source_typo_text_replace_near_match"
_EE_SOURCE_CASE_ONLY_TEXT_REPLACE_RULE = "ee_source_case_only_text_replace"
_EE_SOURCE_CASE_SUFFIX_TEXT_REPLACE_RULE = "ee_source_case_suffix_text_replace"
_EE_MIXED_DELETE_REPLACE_SAME_TARGET_RULE = "ee_mixed_delete_and_replace_same_target"
_EE_MIXED_REPLACE_INSERT_AFTER_SAME_TARGET_RULE = "ee_mixed_replace_and_insert_after_same_target"
_EE_MIXED_SENTENCE_REPLACE_INSERT_SAME_TARGET_RULE = "ee_mixed_sentence_replace_and_insert_same_target"
_EE_REPEATED_INSERT_AFTER_SAME_TARGET_RULE = "ee_repeated_insert_after_same_target"
_EE_SUBSECTION_TABLE_ONLY_REPLACE_RULE = "ee_subsection_table_only_replace_preserve_intro"
_EE_AMBIGUOUS_SINGLE_OCCURRENCE_TEXT_REPLACE_RULE = "ee_ambiguous_single_occurrence_text_replace"
_EE_OVERBROAD_CONTAINER_REPLACE_BLOCKED_RULE = "ee_overbroad_container_replace_blocked"
_EE_EXPLICIT_ITEM_REPLACEMENT_TERMINAL_RULE = "ee_explicit_item_replacement_terminal_preserved"
_EE_LABELLED_ITEM_REPLACEMENT_PAYLOAD_SELECTION_RULE = "ee_labelled_item_replacement_payload_selection"
_EE_PLURAL_ITEM_REPLACE_MISSING_LABEL_REPEAL_RULE = "ee_plural_item_replace_missing_label_repeal"
_EE_PLURAL_ITEM_REPLACE_RANGE_OMITS_INSERTED_LABELS_RULE = "ee_plural_item_replace_range_omits_inserted_labels"
_EE_PLURAL_SUBSECTION_REPLACE_EXTRA_PAYLOAD_LABEL_RULE = "ee_plural_subsection_replace_extra_payload_label"
_EE_INLINE_ITEM_REPLACE_SINGLETON_SUBSECTION_RULE = "ee_inline_item_replace_singleton_subsection"
_EE_SECTION_ITEM_REPLACE_UNIQUE_DESCENDANT_RULE = "ee_section_item_replace_unique_descendant_item"
_EE_TEXT_REPLACE_UNIQUE_DESCENDANT_ITEM_RULE = "ee_text_replace_unique_descendant_item_by_old_text"
_EE_TEXT_REPLACE_NUMBERED_SUBSECTION_BY_OLD_TEXT_RULE = (
    "ee_text_replace_numbered_subsection_for_item_target_by_old_text"
)
_EE_FLAT_TARGET_STORAGE_BOUNDARY_RESOLUTION_RULE = (
    "ee_flat_target_storage_boundary_resolution"
)
_EE_REPLAY_FLAT_PATH_TARGET_AMBIGUOUS_RULE = "ee_replay_flat_path_target_ambiguous"
_EE_LOCAL_KOHTKUTE_SOURCE_SURFACE_DELETE_RULE = "ee_lokaal_kohtkute_source_surface_delete_variant"
_EE_NORMITEHNILINE_MARKUS_INSERT_AFTER_RULE = "ee_normitehniline_markus_insert_after_anchor"
_EE_NORMITEHNILINE_MARKUS_OPTIONAL_EU_MARKER_RULE = "ee_normitehniline_markus_optional_eu_marker_anchor"
_EE_PLAINTEXT_NUMBERED_CLAUSE_SPLIT_RULE = "ee_plaintext_numbered_clause_split"
_EE_PREAMBLE_CLAUSE_NON_BODY_RULE = "ee_preamble_clause_non_body"
_EE_PARENTHESIZED_TARGET_HTML_BLOCK_RULE = "ee_parenthesized_target_html_block_sliced"
_EE_OUT_OF_BODY_APPENDIX_OR_NOTE_RULE = "ee_out_of_body_appendix_or_note_clause"
_EE_UNPARSED_OPERATION_CLAUSE_RULE = "ee_unparsed_operation_clause"
_EE_INSERT_AFTER_TERMINAL_PUNCTUATION_RULE = "ee_insert_after_terminal_punctuation_boundary"
_EE_PARSE_AMENDMENT_UNRECOGNIZED_SOURCE_SHAPE_RULE = (
    "ee_parse_amendment_unrecognized_source_shape"
)
_EE_COMPOSE_GLOBAL_TEXT_REPLACE_EMPTY_OLD_SURFACE_RULE = (
    "ee_compose_global_text_replace_empty_old_surface"
)


def _emit_compose_global_text_replace_empty_old_surface_adjudication(
    adjudications_out: list[CompileAdjudication] | None,
    *,
    op: LegalOperation,
    rewrite_old_surface: str,
    new_surface: str,
) -> None:
    """Fail-loud (AGENTS §1.10): the composite-selector normalization in
    ``_compose_global_text_replaces_into_later_payloads`` collapsed an op's
    ``rewrite.old_surface`` to an empty string. Emitting an empty
    ``TextSelector.match_text`` would raise an opaque ``ValueError`` in
    ``TextSelector.__post_init__`` and bury the triage detail; instead,
    emit a typed non-blocking adjudication with the source op_id + the
    original old_surface + the composed new_surface so the gap is
    diagnosable on the bench / residual inventory surface. Skip the
    composite ``text_patch`` emission (the rest of the op's payload
    rewrite is preserved intact).
    """
    if adjudications_out is None:
        return
    adjudications_out.append(
        CompileAdjudication(
            kind=_EE_COMPOSE_GLOBAL_TEXT_REPLACE_EMPTY_OLD_SURFACE_RULE,
            message=(
                "EE composer: rewrite.old_surface collapsed to empty during "
                "composite selector normalization; text_patch skipped to avoid "
                "TextSelector(match_text='') ValueError."
            ),
            source_statute=op.source.statute_id if op.source else "",
            op_id=op.op_id,
            blocking=False,
            phase="parse",
            detail=diagnostic_detail(
                rule_id=_EE_COMPOSE_GLOBAL_TEXT_REPLACE_EMPTY_OLD_SURFACE_RULE,
                phase="parse",
                family="source_pathology",
                blocking=False,
                strict_disposition="record",
                quirks_disposition=QuirksDisposition.RECORD,
                reason="composite_selector_normalization_collapsed_old_surface_to_empty",
                op_id=op.op_id,
                original_old_surface=rewrite_old_surface[:400],
                composed_new_surface=new_surface[:400],
            ),
        )
    )


def _emit_unrecognized_source_shape_if_zero_ops(
    adjudications_out: list[CompileAdjudication] | None,
    *,
    parsed_ops: list[LegalOperation],
    xml_bytes: bytes,
    root: Any,
    source_id: str,
) -> None:
    """Lawvm-failloud (AGENTS §1.8 / §1.10): emit a typed adjudication when
    ``parse_ee_amendment_ops`` produces zero ops despite the source XML
    carrying non-empty ``<sisu>`` operative content.

    A silent drop returning ``[]`` would otherwise hide an unrecognized
    amendment-act shape from every downstream bench / residual-inventory
    surface — a violation of §1.8 (``No unsupported lane disappears``:
    every filtered/rejected/skipped op MUST stay visible with a receipt).

    The adjudication carries:
    - ``source_id``: the amendment's canonical ID;
    - ``xml_head``: the first ~400 chars of the XML, so triaging the
      residual doesn't require re-fetching the source (per §1.10: a
      diagnostic about source text MUST embed the offending snippet);
    - ``shape_markers``: presence booleans for ``<paragrahv>``,
      ``<sisuTekst>``, ``<lisa>``, ``<veaparandus>`` elements, so the
      residual is clusterable by raw-XML shape without re-parsing.

    Strict disposition: ``record`` — the parser cannot lower the shape
    but does NOT block the replay (over-retention is the safe wrong per
    AGENTS §0). The residual is purely informational: it surfaces the gap
    so the unsupported shape and its source remain visible.
    """
    if adjudications_out is None:
        return
    if parsed_ops:
        return
    # Suppression: if another parse-phase adjudication already explained
    # why this amendment produced 0 ops (e.g. ``ee_ref_slice_operation_filtered``
    # when the ref-slice filter dropped the op at parse time, or
    # ``ee_parse_constitutional_review_rejected`` when an upstream clause
    # rejected the source shape), the silent-drop smell of §1.8 is already
    # closed by that receipt — do not emit a competing generic one. The
    # receipt here fires ONLY when the parser returned [] silently, with no
    # other parse-phase explanation for this source.
    if any(
        adj.phase == "parse"
        and adj.source_statute == source_id
        and adj.kind != _EE_PARSE_AMENDMENT_UNRECOGNIZED_SOURCE_SHAPE_RULE
        for adj in adjudications_out
    ):
        return
    # Resolve the XML namespace once. The empty-overlay case (redaction
    # marker XML that has no <sisu>) must not fire this receipt.
    ns = ""
    if "}" in root.tag:
        ns = root.tag.split("}")[0].lstrip("{")
    elif root.get("xmlns"):
        ns = root.get("xmlns", "")
    if not ns:
        return  # Cannot probe reliably without a namespace.
    sisu = root.find(f".//{_ns(ns, 'sisu')}")
    if sisu is None:
        return
    # Operative content footprint: any child element OR any non-whitespace
    # direct text. An empty placeholder wrapper doesn't qualify.
    has_element = len(list(sisu)) > 0
    has_text = bool((sisu.text or "").strip()) or any(
        bool((child.tail or "").strip()) for child in sisu
    )
    if not (has_element or has_text):
        return

    has_paragrahv = root.find(f".//{_ns(ns, 'paragrahv')}") is not None
    has_sisu_tekst = root.find(f".//{_ns(ns, 'sisuTekst')}") is not None
    has_lisa = root.find(f".//{_ns(ns, 'lisa')}") is not None
    has_veaparandus = root.find(f".//{_ns(ns, 'veaparandus')}") is not None

    xml_head = xml_bytes[:400].decode("utf-8", errors="replace")

    adjudications_out.append(
        CompileAdjudication(
            kind=_EE_PARSE_AMENDMENT_UNRECOGNIZED_SOURCE_SHAPE_RULE,
            message=(
                "Estonia parser produced zero LegalOperation for an amendment "
                "act with non-empty <sisu> content — unrecognized source shape. "
                "The amendment is preserved without lowering; emit a typed "
                "residual for future family promotion review."
            ),
            source_statute=source_id,
            blocking=False,
            phase="parse",
            detail=diagnostic_detail(
                rule_id=_EE_PARSE_AMENDMENT_UNRECOGNIZED_SOURCE_SHAPE_RULE,
                phase="parse",
                family="source_pathology",
                blocking=False,
                strict_disposition="record",
                quirks_disposition=QuirksDisposition.RECORD,
                reason="unrecognized_amendment_source_shape_no_paragrahv_or_unlowered_directive",
                source_id=source_id,
                xml_head=xml_head,
                shape_markers={
                    "has_paragrahv": has_paragrahv,
                    "has_sisu_tekst": has_sisu_tekst,
                    "has_lisa": has_lisa,
                    "has_veaparandus": has_veaparandus,
                },
            ),
        )
    )


def _ee_remove_omitted_inserted_item_labels_from_replace_range(
    body: IRNode,
    parent_path: tree_ops.Path,
    payload: IRNode | None,
    op: LegalOperation,
    adjudications_out: list[CompileAdjudication] | None,
) -> IRNode:
    """Remove live inserted item labels covered by an explicit plural replacement range."""
    if payload is None:
        return body
    if payload.attrs.get("item_selection_rule") != _EE_PLURAL_ITEM_REPLACE_RANGE_OMITS_INSERTED_LABELS_RULE:
        return body
    selection_meta = read_item_selection_meta(payload)
    if (
        selection_meta is None
        or not selection_meta.explicit_labels
        or not selection_meta.plain_numeric_ranges
    ):
        return body
    parent_node = tree_ops.resolve(body, parent_path) if parent_path else None
    if parent_node is None:
        return body

    explicit_labels = set(selection_meta.explicit_labels)
    omitted_labels: list[str] = []
    for child in parent_node.children:
        if child.kind != IRNodeKind.ITEM or child.label is None:
            continue
        if child.label in explicit_labels or not _is_inserted_numbered_label(child.label):
            continue
        child_key = tree_ops.default_label_sort_key(child.label)
        for start, end in selection_meta.plain_numeric_ranges:
            if not (str(start).isdigit() and str(end).isdigit()):
                continue
            start_key = tree_ops.default_label_sort_key(str(start))
            end_key = tree_ops.default_label_sort_key(str(end))
            if start_key > end_key:
                start_key, end_key = end_key, start_key
            if start_key <= child_key <= end_key:
                omitted_labels.append(child.label)
                break
    if not omitted_labels:
        return body

    omitted_label_set = set(omitted_labels)
    new_children = [
        child
        for child in parent_node.children
        if not (
            child.kind == IRNodeKind.ITEM
            and child.label is not None
            and child.label in omitted_label_set
        )
    ]
    new_parent = IRNode(
        kind=parent_node.kind,
        label=parent_node.label,
        text=parent_node.text,
        attrs=dict(parent_node.attrs),
        children=tuple(_normalize_item_list_terminals(new_children)),
    )
    _append_ee_replay_adjudication(
        adjudications_out,
        kind=_EE_PLURAL_ITEM_REPLACE_RANGE_OMITS_INSERTED_LABELS_RULE,
        message=(
            "EE replay removed live inserted item labels omitted by an explicit "
            "plural item replacement range payload."
        ),
        op=op,
        detail={
            "target": str(op.target),
            "omitted_inserted_item_labels": ",".join(
                sorted(omitted_labels, key=lambda label: tree_ops.default_label_sort_key(label))
            ),
        },
    )
    return tree_ops.replace_at(body, parent_path, new_parent)


def _ee_levenshtein_distance_at_most_one(left: str, right: str) -> bool:
    if left == right:
        return True
    if abs(len(left) - len(right)) > 1:
        return False
    if len(left) == len(right):
        return sum(a != b for a, b in zip(left, right, strict=True)) == 1
    if len(left) > len(right):
        left, right = right, left
    mismatch_seen = False
    i = 0
    j = 0
    while i < len(left) and j < len(right):
        if left[i] == right[j]:
            i += 1
            j += 1
            continue
        if mismatch_seen:
            return False
        mismatch_seen = True
        j += 1
    return True


def _ee_typo_tolerant_text_replace(
    node: IRNode,
    spec: EETextRewriteSpec,
) -> tuple[IRNode, bool, str, str]:
    """Recover a one-character typo in source old-text only under the exact target."""
    old = _ee_normalize_text_replace_surface(spec.old_text)
    new = _ee_normalize_text_replace_surface(spec.new_text)
    if len(old) < 8 or not new:
        return node, False, "", ""
    matches: list[tuple[tuple[int, ...], str]] = []

    def _collect_phrase_candidates(current: IRNode, path: tuple[int, ...]) -> None:
        old_tokens = old.split()
        if len(old_tokens) < 2 or len(old_tokens) > 8:
            return
        text = current.text or ""
        tokens = list(re.finditer(r"\S+", text))
        for idx in range(0, len(tokens) - len(old_tokens) + 1):
            start = tokens[idx].start()
            end = tokens[idx + len(old_tokens) - 1].end()
            raw_candidate = text[start:end]
            candidate = raw_candidate.rstrip(".,;:")
            if not candidate:
                continue
            candidate_norm = _ee_normalize_text_replace_surface(candidate)
            if candidate_norm.lower() == old.lower():
                continue
            if abs(len(candidate_norm) - len(old)) > 1:
                continue
            if _ee_levenshtein_distance_at_most_one(candidate_norm.lower(), old.lower()):
                matches.append((path, candidate))

    def _collect(current: IRNode, path: tuple[int, ...] = ()) -> None:
        if old.isalpha():
            for match in _EE_ALPHA_WORD_RE.finditer(current.text or ""):
                candidate = match.group(0)
                candidate_norm = _ee_normalize_text_replace_surface(candidate)
                if candidate_norm.lower() == old.lower():
                    continue
                if abs(len(candidate_norm) - len(old)) > 1:
                    continue
                if _ee_levenshtein_distance_at_most_one(candidate_norm.lower(), old.lower()):
                    matches.append((path, candidate))
        else:
            _collect_phrase_candidates(current, path)
        for idx, child in enumerate(current.children):
            _collect(child, (*path, idx))

    _collect(node)
    unique_candidates = {candidate for _, candidate in matches}
    if len(matches) != 1 or len(unique_candidates) != 1:
        return node, False, "", ""
    target_path, actual_old = matches[0]
    replacement_text = new
    rule_id = _EE_SOURCE_TYPO_TEXT_REPLACE_RULE
    old_norm = _ee_normalize_text_replace_surface(old)
    actual_norm = _ee_normalize_text_replace_surface(actual_old)
    new_norm = _ee_normalize_text_replace_surface(new)
    if (
        old_norm.endswith("us")
        and new_norm.endswith("us")
        and actual_norm.casefold() == f"{old_norm}e".casefold()
    ):
        replacement_text = f"{new}e"
        if actual_old[:1].isupper() and replacement_text[:1].islower():
            replacement_text = replacement_text[:1].upper() + replacement_text[1:]
        rule_id = _EE_SOURCE_CASE_SUFFIX_TEXT_REPLACE_RULE

    def _replace(current: IRNode, path: tuple[int, ...] = ()) -> IRNode:
        if path == target_path:
            replaced_text = _ee_text_replace_regex_ci(actual_old).sub(replacement_text, current.text or "", count=1)
            return IRNode(
                kind=current.kind,
                label=current.label,
                text=replaced_text,
                attrs=dict(current.attrs),
                children=tuple(current.children),
            )
        children = tuple(_replace(child, (*path, idx)) for idx, child in enumerate(current.children))
        if children == current.children:
            return current
        return IRNode(
            kind=current.kind,
            label=current.label,
            text=current.text,
            attrs=dict(current.attrs),
            children=children,
        )

    return _replace(node), True, actual_old, rule_id


def _ee_case_only_tolerant_text_replace(
    node: IRNode,
    spec: EETextRewriteSpec,
) -> tuple[IRNode, bool, str]:
    """Recover a unique exact-target old-text match that differs only by case."""
    if not spec.old_text or len(spec.old_text) < 8:
        return node, False, ""
    if _ee_text_replace_match_spans(node.text, spec):
        return node, False, ""

    variants = _ee_text_replace_variants(
        spec.old_text,
        spec.new_text,
        case_inflected=spec.case_inflected,
    )
    matches: list[tuple[tuple[int, ...], str, str]] = []

    def _collect(current: IRNode, path: tuple[int, ...] = ()) -> None:
        text = current.text or ""
        for old_variant, new_variant in variants:
            for match in _ee_text_replace_regex_ci(old_variant).finditer(text):
                actual_old = match.group(0)
                if actual_old == old_variant:
                    continue
                if actual_old.casefold() == old_variant.casefold():
                    matches.append((path, actual_old, new_variant))
        for idx, child in enumerate(current.children):
            _collect(child, (*path, idx))

    _collect(node)
    if len(matches) != 1:
        return node, False, ""
    target_path, actual_old, new_variant = matches[0]

    def _replace(current: IRNode, path: tuple[int, ...] = ()) -> IRNode:
        if path == target_path:
            def _repl(match: re.Match[str]) -> str:
                return _ee_case_preserved_replacement(
                    match,
                    new_variant,
                    capitalize_sentence_start=current.kind != IRNodeKind.ITEM,
                    preserve_match_capital=_ee_should_preserve_match_capital(
                        actual_old,
                        new_variant,
                        case_inflected=spec.case_inflected,
                    ),
                )

            replaced_text, count = _ee_text_replace_regex_ci(actual_old).subn(_repl, current.text or "", count=1)
            if count != 1:
                return current
            replaced_text = re.sub(r"  +", " ", replaced_text)
            replaced_text = re.sub(r" +([.,;:!?)])", r"\1", replaced_text)
            replaced_text = re.sub(r",\s*,", ",", replaced_text)
            return IRNode(
                kind=current.kind,
                label=current.label,
                text=replaced_text.strip(),
                attrs=dict(current.attrs),
                children=tuple(current.children),
            )
        children = tuple(_replace(child, (*path, idx)) for idx, child in enumerate(current.children))
        if children == current.children:
            return current
        return IRNode(
            kind=current.kind,
            label=current.label,
            text=current.text,
            attrs=dict(current.attrs),
            children=children,
        )

    return _replace(node), True, actual_old


def _ee_payload_is_narrower_than_container_replace(target_kind: IRNodeKind, payload_text: str) -> bool:
    """Return true when a replace payload names a child container, not the target container."""
    stripped = payload_text.replace("\x01", "").strip()
    if not stripped:
        return False
    starts_chapter = re.match(r"^\d[\d\s_]*[.]\s*peatükk\b", stripped, re.IGNORECASE) is not None
    starts_division = re.match(r"^\d[\d\s_]*[.]\s*jagu\b", stripped, re.IGNORECASE) is not None
    starts_subdivision = re.match(r"^\d[\d\s_]*[.]\s*jaotis\b", stripped, re.IGNORECASE) is not None
    starts_section = stripped.startswith("§")
    if target_kind == IRNodeKind.PART:
        return starts_chapter or starts_division or starts_subdivision or starts_section
    if target_kind == IRNodeKind.CHAPTER:
        return starts_division or starts_subdivision or starts_section
    if target_kind == IRNodeKind.DIVISION:
        return starts_subdivision or starts_section
    return False


def _ee_replace_lahter_text_in_section(
    section: IRNode,
    *,
    lahter_label: str,
    replacement_text: str,
) -> tuple[IRNode, bool]:
    """Replace the body text following a ``Lahter N`` heading child."""
    heading_index: int | None = None
    for idx, child in enumerate(section.children):
        if child.text and _ee_lahter_heading_re(lahter_label).search(child.text):
            heading_index = idx
            break
    if heading_index is None:
        return section, False
    body_index = heading_index + 1
    if body_index >= len(section.children):
        return section, False
    body_child = section.children[body_index]
    if body_child.kind != IRNodeKind.SUBSECTION:
        return section, False
    normalized_replacement = _strip_rt_editorial_parentheticals(
        replacement_text.replace("\x01", "").strip()
    )
    if body_child.text == normalized_replacement:
        return section, False
    new_children = list(section.children)
    new_children[body_index] = IRNode(
        kind=body_child.kind,
        label=body_child.label,
        text=normalized_replacement,
        attrs=dict(body_child.attrs),
        children=tuple(body_child.children),
    )
    return (
        IRNode(
            kind=section.kind,
            label=section.label,
            text=section.text,
            attrs=dict(section.attrs),
            children=tuple(new_children),
        ),
        True,
    )


def _extract_subsection_text(payload_text: str, label: str) -> str:
    """Extract the text for a specific subsection from a multi-subsection payload.

    When `lõigetega N ja M` / `lõigetega N–M` generates multiple insert ops
    that all share the same full payload, this function selects just the text
    that belongs to the subsection with the given label.

    Labels like "13_1" correspond to the marker "(13 1)" in the text (the
    normalized form used by _normalize_num replaces spaces with underscores
    for superscript suffixes, e.g. "13 1" → "13_1").

    If the label is not found as a marker, falls back to stripping the leading
    "(N)" prefix (original behaviour, handles single-subsection payloads).
    """
    # Convert label back to the numeric marker form: "13_1" → "13 1", "3" → "3"
    marker_num = label.replace("_", " ")

    # Split on all subsection markers
    parts = re.split(r"(?=\(\s*\d{1,3}(?:[\s_]\d{1,3})?\s*\)\s)", payload_text.strip())

    # Find the part that starts with the marker matching our label
    for part in parts:
        m = re.match(r"\(\s*(\d{1,3}(?:\s\d{1,3})?)\s*\)\s*(.*)", part.strip(), re.DOTALL)
        if m:
            # Normalize the captured number the same way _normalize_num does
            part_num = re.sub(r"\s+", " ", m.group(1).strip())
            if part_num == marker_num:
                return m.group(2).strip()

    # ee_duplicate_inserted_subsection_payload_label:
    # Old RT amendment payload HTML can expose an inserted subsection label as
    # parenthesized base plus bare suffix ("(6) 1 Body"), bare leading text
    # ("6 1 Body"), or just superscript suffix ("1 Body") while the target path
    # already owns the structured label "6_1".
    if _is_inserted_numbered_label(label):
        label_parts = label.split("_")
        marker_pattern = r"\s+".join(re.escape(part) for part in label_parts)
        parenthesized_base_pattern = rf"\({re.escape(label_parts[0])}\)\s+{re.escape(label_parts[1])}"
        parenthesized_base_stripped = re.sub(
            rf"^{parenthesized_base_pattern}\s+",
            "",
            payload_text.strip(),
            count=1,
        )
        if parenthesized_base_stripped != payload_text.strip():
            return parenthesized_base_stripped.strip()

        # Some old RT payloads carry a mismatched parenthesized base while the
        # operative target owns the real superscript label, e.g. target
        # "lõikega 3 1" but payload "(1) 1 Body". Strip only the duplicate
        # visible suffix; preserve the target-derived identity.
        parenthesized_any_base_stripped = re.sub(
            rf"^\(\d[\d\s_]*\)\s+{re.escape(label_parts[1])}\s+",
            "",
            payload_text.strip(),
            count=1,
        )
        if parenthesized_any_base_stripped != payload_text.strip():
            return parenthesized_any_base_stripped.strip()

        full_marker_stripped = re.sub(
            rf"^{marker_pattern}\s+",
            "",
            payload_text.strip(),
            count=1,
        )
        if full_marker_stripped != payload_text.strip():
            return full_marker_stripped.strip()

        suffix_marker = re.escape(label.rsplit("_", 1)[1])
        suffix_marker_stripped = re.sub(
            rf"^{suffix_marker}\s+",
            "",
            payload_text.strip(),
            count=1,
        )
        if suffix_marker_stripped != payload_text.strip():
            return suffix_marker_stripped.strip()

    # Fallback: strip the leading "(N)" if present
    return re.sub(r"^\(\d[\d\s_]*\)\s*", "", payload_text.strip())






def _subsection_labels_implied_by_plain_range_repeal(
    parent_node: IRNode,
    note_text: str,
) -> list[str]:
    """Return existing subsection labels covered by plain numeric repeal ranges.

    Source clauses like ``lõiked 2–4 tunnistatakse kehtetuks`` are expected to
    clear intervening inserted siblings such as ``2_1`` and ``2_2`` as well.
    Parser-side expansion cannot know which superscript siblings actually exist,
    so replay resolves this against the current parent subsection list.
    """
    implied: set[str] = set()
    for match in re.finditer(r"l[oõ]iked\s+([^;,.]+)", note_text, re.IGNORECASE):
        range_text = match.group(1)
        for start_raw, end_raw in re.findall(r"(\d+)\s*[–‒-]\s*(\d+)", range_text):
            start_num = int(start_raw)
            end_num = int(end_raw)
            if end_num < start_num:
                continue
            for child in parent_node.children:
                if child.kind != IRNodeKind.SUBSECTION:
                    continue
                if child.label is None:
                    continue
                base_raw = child.label.split("_", 1)[0]
                if not base_raw.isdigit():
                    continue
                base_num = int(base_raw)
                if start_num <= base_num <= end_num:
                    implied.add(child.label)
    return sorted(implied, key=lambda label: tree_ops.default_label_sort_key(label))


def _section_labels_implied_by_plain_range_repeal(
    parent_node: IRNode,
    *,
    explicit_labels: tuple[str, ...] = (),
    plain_numeric_ranges: tuple[tuple[str, str], ...] = (),
) -> list[str]:
    """Return existing section labels covered by a plain numeric repeal range.

    Source clauses like ``§-d 1–25 tunnistatakse kehtetuks`` are expected to
    cover intervening inserted siblings such as ``§ 8^1``. Parser-side
    expansion cannot know which superscript siblings actually exist, so replay
    resolves this against the current chapter/part child list.
    """
    implied: set[str] = {label for label in explicit_labels if label}
    for start_raw, end_raw in plain_numeric_ranges:
        if not (start_raw.isdigit() and end_raw.isdigit()):
            continue
        start_num = int(start_raw)
        end_num = int(end_raw)
        if end_num < start_num:
            continue
        for child in parent_node.children:
            if child.kind != IRNodeKind.SECTION or child.label is None:
                continue
            base_raw = child.label.split("_", 1)[0]
            if not base_raw.isdigit():
                continue
            base_num = int(base_raw)
            if start_num <= base_num <= end_num:
                implied.add(child.label)
    return sorted(implied, key=lambda label: tree_ops.default_label_sort_key(label))


def _address_to_path(target: LegalAddress) -> tree_ops.Path:
    """Bind a subitem step to the nested ITEM node used by the RT materializer."""
    return tuple(
        ("item" if kind == "subitem" and index > 0 and target.path[index - 1][0] == "item" else kind, label)
        for index, (kind, label) in enumerate(target.path)
    )


EETextReplaceMode = Literal["replace", "delete", "insert_before", "insert_after", "unknown"]
_EE_REWRITE_MODE_TYPES = ("replace", "delete", "insert_before", "insert_after", "unknown")


@dataclass(frozen=True)
class EETextRewriteSpec:
    old_text: str
    new_text: str
    mode: EETextReplaceMode = "replace"
    case_inflected: bool = False
    all_occurrences: bool = False
    source_family: str = ""


def _ee_text_replace_mode(value: object) -> EETextReplaceMode:
    if value not in _EE_REWRITE_MODE_TYPES:
        return "unknown"
    return cast(EETextReplaceMode, value)


def _ee_read_text_replace_spec(payload: IRNode | None) -> EETextRewriteSpec | None:
    if payload is None:
        return None
    payload_meta = read_payload_rewrite_meta(payload)
    rewrite = payload_meta.rewrite
    if rewrite is None:
        return None
    return EETextRewriteSpec(
        old_text=rewrite.old_surface.replace("\x01", ""),
        new_text=str(payload.text or "").replace("\x01", ""),
        mode=_ee_text_replace_mode(rewrite.mode.value),
        case_inflected=rewrite.case_inflected,
        all_occurrences=bool(payload.attrs.get("all_occurrences")),
        source_family=str(payload.attrs.get("source_family") or ""),
    )


def _ee_quote_contains_rewrite_surface(text: str, *, old: str, new: str, case_inflected: bool) -> bool:
    return any(
        old_variant.casefold() in text.casefold()
        for old_variant, _new_variant in _ee_text_replace_variants(
            old,
            new,
            case_inflected=case_inflected,
        )
        if old_variant
    )


def _ee_looks_like_legal_title_quote(text: str, start: int, end: int, quoted: str) -> bool:
    first_alpha = next((char for char in quoted.strip() if char.isalpha()), "")
    if not first_alpha or first_alpha != first_alpha.upper():
        return False
    prefix = text[max(0, start - 140):start]
    suffix = text[end:min(len(text), end + 60)]
    return bool(
        re.search(r"\b(?:seaduse|seadustiku|määruse|otsuse|direktiivi)\b", prefix, re.IGNORECASE)
        and re.search(r"^\s*(?:§|RT\b|\(|,|\bkohaselt\b)", suffix, re.IGNORECASE)
    )


def _ee_apply_text_replace_value_preserving_quoted_legal_titles(
    text: str | None,
    old: str,
    new: str,
    *,
    mode: str = "replace",
    case_inflected: bool,
    all_occurrences: bool = False,
    capitalize_sentence_start: bool = True,
    single_occurrence: bool = False,
    preserve_following_comma_list: bool = True,
) -> tuple[str | None, bool]:
    """Apply a lexical rewrite while keeping quoted titles of other acts stable."""
    if not text:
        return text, False
    pieces: list[str] = []
    protected = False
    cursor = 0
    quote_pattern = _EE_QUOTED_TITLE_RE
    for match in quote_pattern.finditer(text):
        quoted = match.group(1)
        quoted_end = match.end()
        while quoted_end < len(text) and text[quoted_end].isspace():
            quoted_end += 1
        quote_is_protected = (
            _ee_quote_contains_rewrite_surface(quoted, old=old, new=new, case_inflected=case_inflected)
            and _ee_looks_like_legal_title_quote(text, match.start(), quoted_end, quoted)
        )
        if not quote_is_protected:
            continue
        before = text[cursor:match.start()]
        pieces.append(
            _ee_apply_text_replace_value(
                before,
                old,
                new,
                mode=mode,
                case_inflected=case_inflected,
                all_occurrences=all_occurrences,
                capitalize_sentence_start=capitalize_sentence_start,
                single_occurrence=single_occurrence,
                preserve_following_comma_list=preserve_following_comma_list,
            )
            or ""
        )
        pieces.append(match.group(0))
        pieces.append(text[match.end():quoted_end])
        cursor = quoted_end
        protected = True
    if not protected:
        return (
            _ee_apply_text_replace_value(
                text,
                old,
                new,
                mode=mode,
                case_inflected=case_inflected,
                all_occurrences=all_occurrences,
                capitalize_sentence_start=capitalize_sentence_start,
                single_occurrence=single_occurrence,
                preserve_following_comma_list=preserve_following_comma_list,
            ),
            False,
        )
    pieces.append(
        _ee_apply_text_replace_value(
            text[cursor:],
            old,
            new,
            mode=mode,
            case_inflected=case_inflected,
            all_occurrences=all_occurrences,
            capitalize_sentence_start=capitalize_sentence_start,
            single_occurrence=single_occurrence,
            preserve_following_comma_list=preserve_following_comma_list,
        )
        or ""
    )
    return "".join(pieces), True


def _ee_apply_heading_agreement_projection(text: str | None, spec: EETextRewriteSpec) -> str | None:
    """Apply source-family-owned heading grammar projections after lexical rewrite."""
    if text is None or spec.source_family != _EE_ARUANDED_ARUANNE_FORMS_RULE:
        return text

    def _replace(match: re.Match[str]) -> str:
        aruanne = match.group(1)
        pronoun = match.group(2)
        if aruanne.isupper() and pronoun.isupper():
            return f"{aruanne} JA SELLE"
        if aruanne[0].isupper():
            return f"{aruanne} ja selle"
        return f"{aruanne} ja selle"

    return re.sub(
        r"\b(ARUANNE|Aruanne|aruanne),\s+(NENDE|Nende|nende)\b",
        _replace,
        text,
    )


def _ee_apply_normitehniline_optional_eu_marker_anchor(
    text: str | None,
    *,
    old_text: str,
    new_text: str,
    replace_kwargs: dict[str, object],
) -> str | None:
    """Apply normitehniline-note insertion when source adds an EU marker absent from base."""
    if text is None or not old_text.startswith("(EL) ") or not new_text.startswith(old_text):
        return text
    alternate_old = old_text.removeprefix("(EL) ")
    alternate_new = f"{alternate_old}{new_text[len(old_text):]}"
    return _ee_apply_text_replace_value(
        text,
        alternate_old,
        alternate_new,
        mode=cast(str, replace_kwargs["mode"]),
        case_inflected=cast(bool, replace_kwargs["case_inflected"]),
        all_occurrences=cast(bool, replace_kwargs["all_occurrences"]),
        capitalize_sentence_start=cast(bool, replace_kwargs["capitalize_sentence_start"]),
        single_occurrence=cast(bool, replace_kwargs["single_occurrence"]),
        preserve_following_comma_list=cast(bool, replace_kwargs["preserve_following_comma_list"]),
    )


def _ee_apply_text_replace_spec(
    text: str | None,
    spec: EETextRewriteSpec | None,
    *,
    case_inflected: bool | None = None,
    capitalize_sentence_start: bool = True,
    single_occurrence: bool = False,
) -> str | None:
    """Apply a typed rewrite spec to text using existing replacement engine."""
    if spec is None:
        return text
    old_text = spec.old_text.replace("\x01", "")
    if not old_text:
        return text
    new_text = spec.new_text.replace("\x01", "")
    inflected = bool(spec.case_inflected if case_inflected is None else case_inflected)
    mode = spec.mode
    if mode == "delete":
        new_text = ""
    elif mode == "insert_before":
        old_norm = _ee_normalize_text_replace_surface(old_text)
        new_norm = _ee_normalize_text_replace_surface(new_text)
        if old_norm and old_norm not in new_norm:
            before_sep = " "
            if new_text.endswith(" ") or re.match(r"^[\s,.;:!?)\-–‒]", old_text):
                before_sep = ""
            new_text = f"{new_text}{before_sep}{old_text}"
    elif mode == "insert_after":
        old_norm = _ee_normalize_text_replace_surface(old_text)
        new_norm = _ee_normalize_text_replace_surface(new_text)
        if old_norm and old_norm not in new_norm:
            after_sep = " "
            if not new_text or re.match(r"^[\s,.;:!?)\-–‒]", new_text):
                after_sep = ""
            new_text = f"{old_text}{after_sep}{new_text}"

    replace_kwargs: dict[str, object] = {
        "mode": mode,
        "case_inflected": inflected,
        "all_occurrences": spec.all_occurrences,
        "capitalize_sentence_start": capitalize_sentence_start,
        "single_occurrence": single_occurrence,
        "preserve_following_comma_list": spec.source_family
        not in {
            _EE_MIXED_REPLACE_INSERT_AFTER_SAME_TARGET_RULE,
            _EE_REPEATED_INSERT_AFTER_SAME_TARGET_RULE,
        },
    }
    if spec.source_family == _EE_ARUANDED_ARUANNE_FORMS_RULE:
        replaced, _protected_quote = _ee_apply_text_replace_value_preserving_quoted_legal_titles(
            text,
            old_text,
            new_text,
            **replace_kwargs,
        )
    else:
        replaced = _ee_apply_text_replace_value(
            text,
            old_text,
            new_text,
            **replace_kwargs,
        )
    if (
        replaced == text
        and spec.source_family == _EE_NORMITEHNILINE_MARKUS_INSERT_AFTER_RULE
    ):
        replaced = _ee_apply_normitehniline_optional_eu_marker_anchor(
            text,
            old_text=old_text,
            new_text=new_text,
            replace_kwargs=replace_kwargs,
        )
    if (
        replaced is not None
        and mode == "delete"
        and spec.source_family == _EE_MIXED_DELETE_REPLACE_SAME_TARGET_RULE
    ):
        replaced = _ee_cleanup_orphan_delete_conjunction(replaced)
    if (
        replaced is not None
        and mode == "delete"
        and spec.source_family == "ee_fraktsioneeritud_source_typo_delete_variant"
    ):
        replaced = re.sub(
            r"(?<![A-Za-zÄÖÕÜäöõüŠŽšž-])"
            r"[Ff]raktsioneeeritud\s+(?=killustik)",
            "",
            replaced,
        )
        replaced = re.sub(
            r"(^|[.!?]\s)(killustik)",
            lambda match: f"{match.group(1)}Killustik",
            replaced,
        )
    if (
        replaced is not None
        and mode == "delete"
        and spec.source_family == _EE_LOCAL_KOHTKUTE_SOURCE_SURFACE_DELETE_RULE
    ):
        old_variant = (
            "enne 2010. aasta 1. jaanuari. Elamu või selle osa soojusvarustuse liigina "
            "peab ehitisregistrisse olema märgitud lokaal-või kohtküte ja energiaallikaliigina tahkekütus"
        )
        replaced = _ee_text_replace_regex_ci(old_variant).sub("", replaced, count=0 if spec.all_occurrences else 1)
        replaced = re.sub(r"\s+([.,;:])", r"\1", replaced)
    if (
        replaced is not None
        and spec.source_family == _EE_INSERT_AFTER_TERMINAL_PUNCTUATION_RULE
        and mode == "insert_after"
    ):
        replaced = re.sub(r";\.(?=\s|$)", ";", replaced)
    return replaced


def _ee_cleanup_orphan_delete_conjunction(text: str) -> str:
    """Clean punctuation left by a source-owned deletion from a coordinated list."""
    cleaned = re.sub(r"\s+(?:ja|ning)\s*([,;:])", r"\1", text)
    cleaned = re.sub(r",\s*,", ",", cleaned)
    cleaned = re.sub(r"\s+([,;:])", r"\1", cleaned)
    cleaned = re.sub(r"([,;:])(?=\S)", r"\1 ", cleaned)
    return re.sub(r"\s+", " ", cleaned).strip()


def _ee_path_is_excluded(
    current_path: TreePath,
    excluded_paths: Any,
) -> bool:
    """Return True when the current structural path falls under an excluded path."""
    if not isinstance(excluded_paths, (list, tuple, set)):
        return False
    for raw_path in excluded_paths:
        if not isinstance(raw_path, (list, tuple)):
            continue
        ex_path = tuple(
            (str(kind), str(label)) for kind, label in raw_path if isinstance(kind, str) and label is not None
        )
        if ex_path and len(current_path) >= len(ex_path) and current_path[-len(ex_path) :] == ex_path:
            return True
    return False


def _ee_heading_text_is_excluded(
    current_path: TreePath,
    excluded_heading_paths: Any,
    node: IRNode,
) -> bool:
    """Return True when only this section heading is excluded from a rewrite."""
    return node.kind == IRNodeKind.SECTION and _ee_path_is_excluded(current_path, excluded_heading_paths)


def _ee_global_text_replace(
    body: IRNode,
    old: str,
    new: str,
    *,
    excluded_paths: object = None,
) -> IRNode:
    """Replace `old` with `new` in every text node of the body tree.

    Used for statute-wide text replacements like
    "seaduse kogu tekstis asendatakse sõna X sõnaga Y".

    Pure functional — returns a new tree. Preserves object identity for
    unchanged subtrees so `new_body is not body` works for change detection.

    Sections marked attrs['kehtetu']=True (already repealed in the base) are
    skipped for title replacement: RT tervikteksts preserve the original title
    of a repealed section without applying subsequent global renames to it.
    """

    def _walk(node: IRNode, current_path: TreePath = ()) -> IRNode:
        node_path = current_path
        if node.label is not None:
            node_path = current_path + ((str(node.kind), node.label),)
        if _ee_path_is_excluded(node_path, excluded_paths):
            return node
        # Already-repealed sections: skip replacing their title (node.text).
        # RT tervikteksts preserve the original title of repealed sections
        # without applying subsequent statute-wide renames.
        skip_title = node.kind == IRNodeKind.SECTION and bool(node.attrs.get("kehtetu"))
        if node.text and not skip_title:
            replaced = node.text.replace(old, new)
            if replaced != node.text:
                # Replacing with empty string (or shorter text) can leave
                # double spaces ("on  haiguse"), a space before punctuation
                # ("arv ."), or consecutive commas ("andmeid,, koos").
                replaced = re.sub(r"  +", " ", replaced)
                replaced = re.sub(r" +([.,;:!?)])", r"\1", replaced)
                replaced = re.sub(r",\s*,", ",", replaced)
                new_text: str | None = replaced.strip()
            else:
                new_text = node.text
        else:
            new_text = node.text
        new_children = [_walk(c, node_path) for c in node.children]
        text_changed = new_text != node.text
        children_changed = any(nc is not oc for nc, oc in zip(new_children, node.children, strict=True))
        if not text_changed and not children_changed:
            return node  # no change — preserve identity for change detection
        return IRNode(
            kind=node.kind,
            label=node.label,
            text=new_text,
            attrs=dict(node.attrs),
            children=tuple(new_children),
        )

    return _walk(body)


def _ee_global_text_replace_with_spec(
    body: IRNode,
    spec: EETextRewriteSpec,
    *,
    excluded_paths: object = None,
) -> IRNode:
    """Apply a typed statute-wide text rewrite while preserving global skips."""

    def _walk(node: IRNode, current_path: TreePath = ()) -> IRNode:
        node_path = current_path
        if node.label is not None:
            node_path = current_path + ((str(node.kind), node.label),)
        if _ee_path_is_excluded(node_path, excluded_paths):
            return node
        skip_title = node.kind == IRNodeKind.SECTION and bool(node.attrs.get("kehtetu"))
        if node.text and not skip_title:
            new_text = _ee_apply_text_replace_spec(
                node.text,
                spec,
                case_inflected=spec.case_inflected,
                capitalize_sentence_start=node.kind != IRNodeKind.ITEM,
            )
            if new_text is None:
                new_text = node.text
        else:
            new_text = node.text
        new_children = [_walk(child, node_path) for child in node.children]
        text_changed = new_text != node.text
        children_changed = any(nc is not oc for nc, oc in zip(new_children, node.children, strict=True))
        if not text_changed and not children_changed:
            return node
        return IRNode(
            kind=node.kind,
            label=node.label,
            text=new_text,
            attrs=dict(node.attrs),
            children=tuple(new_children),
        )

    return _walk(body)


def _ee_global_generic_minister_plural_replace(
    body: IRNode,
    *,
    singular_text: str,
    plural_text: str,
    old_titles: list[str] | tuple[str, ...],
    excluded_paths: object = None,
) -> IRNode:
    """Collapse coordinated minister-title lists to the generic plural form."""
    singular_pattern = _ee_wrap_word_boundaries(
        _ee_surface_pattern(singular_text),
        singular_text,
    )
    repeated_pattern = re.compile(
        rf"{singular_pattern}(?:\s*,\s*{singular_pattern})+\s*(?:ja|ning)\s*{singular_pattern}"
        rf"|{singular_pattern}(?:\s*,\s*{singular_pattern})+"
        rf"|{singular_pattern}\s+(?:ja|ning|või)\s+{singular_pattern}",
        re.IGNORECASE,
    )
    title_stems = sorted(
        {title[: -len("minister")].rstrip() for title in old_titles if title.endswith("minister")},
        key=len,
        reverse=True,
    )
    shared_head_pattern = None
    if title_stems:
        stem_pattern = "|".join(_ee_surface_pattern(stem) for stem in title_stems)
        shared_head_pattern = re.compile(
            rf"(?<![A-Za-zÄÖÕÜäöõüŠŽšž-])(?:{stem_pattern})\s*-\s*(?:ja|või)\s*{singular_pattern}",
            re.IGNORECASE,
        )
    singular_forms = _ee_phrase_forms(singular_text) or {}
    singular_nom = singular_forms.get("sg_nom") or singular_text
    singular_gen = singular_forms.get("sg_gen") or singular_text
    redundant_tail_pattern = re.compile(
        rf"({re.escape(plural_text)})\s*,\s*"
        rf"(?:{_ee_surface_pattern(singular_nom)}|{_ee_surface_pattern(singular_gen)})\s+"
        rf"(ja|ning|või)\s+",
        re.IGNORECASE,
    )

    def _replace(text: str) -> str:
        updated = repeated_pattern.sub(
            lambda match: _ee_case_preserved_replacement(match, plural_text),
            text,
        )
        if shared_head_pattern is not None:
            updated = shared_head_pattern.sub(
                lambda match: _ee_case_preserved_replacement(match, plural_text),
                updated,
            )
        updated = re.sub(
            rf",\s+({re.escape(plural_text)})(?=[.!?;])",
            r" ja \1",
            updated,
        )
        updated = redundant_tail_pattern.sub(r"\1 \2 ", updated)
        return updated

    def _walk(node: IRNode, current_path: TreePath = ()) -> IRNode:
        node_path = current_path
        if node.label is not None:
            node_path = current_path + ((str(node.kind), node.label),)
        if _ee_path_is_excluded(node_path, excluded_paths):
            return node
        skip_title = node.kind == IRNodeKind.SECTION and bool(node.attrs.get("kehtetu"))
        if node.text and not skip_title:
            new_text = _replace(node.text)
        else:
            new_text = node.text
        new_children = [_walk(c, node_path) for c in node.children]
        text_changed = new_text != node.text
        children_changed = any(nc is not oc for nc, oc in zip(new_children, node.children, strict=True))
        if not text_changed and not children_changed:
            return node
        return IRNode(
            kind=node.kind,
            label=node.label,
            text=new_text,
            attrs=dict(node.attrs),
            children=tuple(new_children),
        )

    return _walk(body)


def _ee_insert_matches_existing_node(target_node: IRNode, new_node: IRNode) -> bool:
    """Return True when an insert payload is already fully present at the target slot."""
    if target_node.kind != new_node.kind or target_node.label != new_node.label:
        return False
    if _ee_normalize_text_replace_surface(target_node.text) != _ee_normalize_text_replace_surface(new_node.text):
        return False
    if not new_node.children:
        return True
    for child in new_node.children:
        if child not in target_node.children:
            return False
    return True


def _ee_surface_pattern(text: str) -> str:
    """Compatibility wrapper; migrated to ``lawvm.estonia.text_morphology``."""
    return _tm_surface_pattern(text)


def _ee_wrap_word_boundaries(pattern: str, text: str) -> str:
    """Compatibility wrapper; migrated to ``lawvm.estonia.text_morphology``."""
    return _tm_wrap_word_boundaries(pattern, text)


@lru_cache(maxsize=8192)
def _ee_text_replace_regex(old_variant: str, *, case_inflected: bool) -> re.Pattern[str]:
    """Compile stable rewrite selectors once per variant/flag pair."""
    return re.compile(
        _ee_wrap_word_boundaries(_ee_surface_pattern(old_variant), old_variant),
        _ee_text_replace_regex_flags(old_variant, case_inflected=case_inflected),
    )


@lru_cache(maxsize=8192)
def _ee_text_replace_regex_ci(old_variant: str) -> re.Pattern[str]:
    """Compile (cached) a word-boundary-wrapped surface pattern, always IGNORECASE."""
    return re.compile(
        _ee_wrap_word_boundaries(_ee_surface_pattern(old_variant), old_variant),
        re.IGNORECASE,
    )


@lru_cache(maxsize=4096)
def _ee_surface_pattern_compiled_ci(surface: str) -> re.Pattern[str]:
    """Compile (cached) a bare surface pattern without word-boundary wrapping, IGNORECASE."""
    return re.compile(_ee_surface_pattern(surface), re.IGNORECASE)


@lru_cache(maxsize=512)
def _ee_lahter_heading_re(lahter_label: str) -> re.Pattern[str]:
    """Compile (cached) a Lahter-N heading matcher for the given label."""
    return re.compile(rf"^\s*Lahter\s+{re.escape(lahter_label)}\b", re.IGNORECASE)


@lru_cache(maxsize=512)
def _ee_inline_item_label_re(item_label: str) -> re.Pattern[str]:
    """Compile (cached) an inline item replacement pattern for the given label."""
    pat = re.escape(item_label).replace("_", r"\s*")
    return re.compile(
        rf"(?P<prefix>(?:^|\s){pat}\)\s*)(?P<body>.*?)(?=(?:\s+\d[\d\s_]*\)\s)|$)",
        re.DOTALL,
    )


def _ee_replace_case_preserving(
    text: str,
    old: str,
    new: str,
    *,
    capitalize_sentence_start: bool = True,
    preserve_match_capital: bool = False,
) -> str:
    """Compatibility wrapper; migrated to ``lawvm.estonia.text_morphology``."""
    return _tm_replace_case_preserving(
        text,
        old,
        new,
        capitalize_sentence_start=capitalize_sentence_start,
        preserve_match_capital=preserve_match_capital,
    )


def _ee_case_preserved_replacement(
    match: re.Match[str],
    new: str,
    *,
    capitalize_sentence_start: bool = True,
    preserve_match_capital: bool = False,
    preserve_match_upper: bool = True,
) -> str:
    """Compatibility wrapper; migrated to ``lawvm.estonia.text_morphology``."""
    if not preserve_match_upper and match.group(0).isupper() and new:
        return new
    replacement = _tm_case_preserved_replacement(
        match,
        new,
        capitalize_sentence_start=capitalize_sentence_start,
        preserve_match_capital=preserve_match_capital,
    )
    matched = match.group(0)
    if (
        replacement
        and match.start() > 0
        and matched
        and matched[0] in ",;:"
        and not match.string[match.start() - 1].isspace()
        and replacement[0].isalnum()
    ):
        return f" {replacement.lstrip()}"
    return replacement


def _ee_replace_ambiguous_genitive_phrase(text: str, old: str, new: str) -> str:
    """Handle bounded sg_nom/sg_gen ambiguity before narrow modifier contexts."""
    pattern = _ee_text_replace_regex_ci(old)

    genitive_prefix_cues = {
        "iga",
        "kelle",
        "mille",
        "oma",
        "selle",
        "teise",
        "tema",
        "uue",
        "ühe",
        "uhe",
        "üks",
        "uks",
        "ühe",
        "üks",
    }
    nonfinite_suffixes = ("takse", "dakse")
    likely_verb_words = {
        "ei",
        "oli",
        "olnud",
        "on",
        "otsustab",
        "saab",
        "soovib",
        "teeb",
        "võib",
    }

    def _preceding_word(prefix_text: str) -> str:
        match = re.search(r"([A-Za-zÄÖÕÜäöõüŠŽšž-]+)\s*$", prefix_text)
        if match is None:
            return ""
        return match.group(1).lower()

    def _next_word_and_prefix(suffix_text: str) -> tuple[str, str]:
        words = _next_words(suffix_text)
        if not words:
            return "", ""
        if words[0] in {"või", "ja", "ning"} and len(words) >= 2:
            return words[0], words[1]
        return "", words[0]

    def _next_words(suffix_text: str) -> tuple[str, ...]:
        return tuple(
            match.group(1).lower()
            for match in re.finditer(r"([A-Za-zÄÖÕÜäöõüŠŽšž-]+)", suffix_text)
        )

    def _looks_like_finite_verb(word: str) -> bool:
        if not word:
            return False
        if word in likely_verb_words:
            return True
        if word.endswith(nonfinite_suffixes):
            return False
        if word.endswith("vad"):
            return True
        if word.endswith("b"):
            return True
        return False

    def _looks_like_noun_head(word: str) -> bool:
        """Best-effort plain-noun-head detector for the genitive-modifier rule.

        A ``vastavas käändes`` rename whose new surface's sg_gen splits from
        sg_nom (e.g. ``bürooassistent`` / ``bürooassistendi``) must take the
        genitive when it directly modifies a following noun head. Earlier
        cues in ``_genitive_context`` already cover participle / adjective
        heads (-v, -se, -tud, -dud) and explicit genitive prefix cues; this
        detector covers the plain noun-head case (``bürooassistent eriala``
        -> ``bürooassistendi eriala``). It is deliberately conservative: it
        accepts a word as a noun head only if it carries no verbal or
        participle suffix, is not a known verb, and is not itself a
        genitive-form noun (``-se`` ending), since a genitive-headed next
        word signals a genitive-chain / apposition construction where the
        matched surface stays nominative (the V2-subject case). This keeps
        the V2-subject and copula-predicate cases handled above from being
        re-admitted here.
        """
        if not word or len(word) < 3:
            return False
        if word in likely_verb_words:
            return False
        if word.endswith(nonfinite_suffixes):
            return False
        if word.endswith(("vad", "b", "ma", "da")):
            return False
        if word.endswith(("nud", "tud", "dud", "vat", "mata", "vaks", "mast", "maks")):
            return False
        if word.endswith("v"):
            return False
        # Genitive-form head (``-se``): signals a genitive chain (the matched
        # word is the subject/apposition, not a modifier of this head).
        # Witness: ``Põllumajandus-ja Toiduamet asendustäitmise ja sunniraha
        # seaduses sätestatud korras`` keeps nominative before ``asendustäitmise``.
        if word.endswith("se"):
            return False
        # Compound-head cue: the suffix begins with a hyphen (e.g.
        # ``Transpordiamet-Transpordiamet või selle struktuuriüksus``), so the
        # ``_next_words`` regex captures a leading-hyphen token. A hyphen-
        # joined compound signals that the matched surface is one half of an
        # institution-name compound, not a modifier of the next word — the
        # first half stays in its native surface (nominative).  Witness:
        # ``117122025002`` §2 over ``112022019010`` (Väikelaeva ... reg)
        # defines ``Transpordiamet`` as ``Transpordiamet või selle
        # struktuuriüksus``; pre-carve-out the rule produced
        # ``Transpordiameti-Transpordiamet``.
        if word.startswith("-"):
            return False
        return True

    def _has_active_finite_verb_since_sentence_start(prefix_text: str) -> bool:
        clause = re.split(r"[.!?;:]", prefix_text)[-1]
        return any(_looks_like_finite_verb(word) for word in _next_words(clause))

    def _genitive_context(prefix_text: str, suffix_text: str) -> bool:
        joiner, next_word = _next_word_and_prefix(suffix_text)
        if next_word in {"poolt", "taotlusel"}:
            return True
        if suffix_text.lstrip().startswith((",", ")", ".", "!", "?", ";", ":")):
            return False
        # Dash-separated compound: the matched surface is followed by an en/em
        # dash or ASCII hyphen (``X – Y`` / ``X—Y`` / ``X-Y``). Whether spaced
        # or unspaced, the dash signals a coordinate compound or institution-
        # name overlap (``Transpordiamet – Transpordiamet või selle
        # struktuuriüksus`` after a same-target rename like `` Veeteede Amet /
        # Maanteeamet -> Transpordiamet ``), not a modifier slot, so the
        # matched surface stays nominative. Witness: ``117122025002`` §2
        # over ``112022019010`` (Väikelaeva ... reg), item:19.
        stripped_suffix = suffix_text.lstrip()
        if stripped_suffix[:1] in {"-", "–", "—"}:
            return False

        preceding_word = _preceding_word(prefix_text)
        next_words = _next_words(suffix_text)
        semantic_next_words = next_words[1:] if joiner and next_words else next_words
        if not next_word:
            return False
        if next_word in {"ise", "kohustatud", "nimetatakse", "päeva", "tööpäeva"}:
            return False
        if next_word.endswith(nonfinite_suffixes):
            return False
        if next_word == "kava":
            return False
        if re.match(
            r"\s*käesoleva\s+(?:seaduse|paragrahvi)\s+(?:§|l[oõ]i[kg])",
            suffix_text,
            re.IGNORECASE,
        ):
            return False
        if preceding_word == "on":
            return False
        if preceding_word == "arvates":
            return False
        if _looks_like_finite_verb(preceding_word):
            return False
        if (
            not joiner
            and re.match(r"[A-Za-zÄÖÕÜäöõüŠŽšž-]*(?:v|va|vas|vast|vate|vaks|vasse|tud|dud)$", next_word)
        ):
            return True
        if preceding_word.endswith(nonfinite_suffixes):
            return False
        if joiner and not (
            len(semantic_next_words) >= 2
            and re.fullmatch(r"[A-Za-zÄÖÕÜäöõüŠŽšž-]+se", semantic_next_words[0])
            and semantic_next_words[1] not in {"ja", "ning", "või"}
            and not _looks_like_finite_verb(semantic_next_words[1])
        ):
            return False
        if _looks_like_finite_verb(next_word):
            return False
        if not prefix_text.strip() and len(next_words) == 1:
            return True
        if (
            len(semantic_next_words) >= 2
            and re.fullmatch(r"[A-Za-zÄÖÕÜäöõüŠŽšž-]+se", semantic_next_words[0])
            and semantic_next_words[1] not in {"ja", "ning", "või"}
            and not _looks_like_finite_verb(semantic_next_words[1])
        ):
            return True
        stripped_prefix = prefix_text.rstrip()
        if joiner == "ja" and stripped_prefix.endswith((",", ";", ":")):
            return False
        if (
            stripped_prefix.endswith(",")
            and next_word == "käskkirjaga"
            and _has_active_finite_verb_since_sentence_start(prefix_text)
        ):
            return False
        if stripped_prefix.endswith((",", ";", ":")):
            return True
        if preceding_word in genitive_prefix_cues:
            return True
        if joiner and preceding_word in genitive_prefix_cues:
            return True
        # Noun-modifier position: ``vastavas käändes`` rename whose new sg_gen
        # splits from sg_nom (e.g. ``bürooassistent`` / ``bürooassistendi``)
        # directly modifying a following plain noun head. Estonian defaults to
        # genitive case for a noun modifier before another noun. The cues above
        # already cover participle / adjective heads and explicit genitive
        # prefixes, and the finite-verb-predicate / copula cases returned False
        # earlier, so what reaches here is a modifier slot. The conservative
        # nominative default under-detected this family because the canonical
        # corpus witness (``bürootöö``) collapses sg_nom onto sg_gen, hiding the
        # gap until a rename to a noun with a distinct genitive exposed it.
        # Family: ``ee_case_inflected_vastavas_käändes``; witness: ``120092023001``
        # §1 over ``130042020016`` (Sekretäri- ja kontoritöö erialade riiklik
        #ppekava), where the source-backed rename ``bürootöö -> bürooassistent
        # vastavas käändes`` requires ``bürooassistendi`` before every noun head.
        if _looks_like_noun_head(next_word):
            return True
        return False

    def _repl(match: re.Match[str]) -> str:
        prefix_text = text[:match.start()]
        suffix_text = text[match.end():]
        if not _genitive_context(prefix_text, suffix_text):
            return match.group(0)
        matched = match.group(0)
        if matched and matched[0].isupper() and new:
            return new[0].upper() + new[1:]
        return new

    return pattern.sub(_repl, text)


def _ee_replace_ambiguous_partitive_object(text: str, genitive: str, partitive: str) -> str:
    """Handle bounded object-position fixes when old sg_gen and sg_part coincide."""
    if not genitive or not partitive or genitive == partitive:
        return text
    pattern = _ee_text_replace_regex_ci(genitive)

    def _repl(match: re.Match[str]) -> str:
        prefix_text = text[:match.start()]
        clause_prefix = re.split(r"[.!?;:]", prefix_text)[-1]
        if not (
            re.search(r"\bteavitab\s*$", clause_prefix, re.IGNORECASE)
            or re.search(r"\bteavitada\s*$", clause_prefix, re.IGNORECASE)
            or re.search(r"\bteavitama\s*$", clause_prefix, re.IGNORECASE)
            or re.search(r"\bhoiule\b", clause_prefix, re.IGNORECASE)
        ):
            return match.group(0)
        noun = match.group(0)
        replacement = partitive
        if noun and noun[0].isupper() and replacement:
            replacement = replacement[0].upper() + replacement[1:]
        return replacement

    return pattern.sub(_repl, text)


def _ee_is_coordination_expansion_of_old(old: str, new: str) -> bool:
    """Return True when ``new`` starts by reusing ``old`` as a coordination head."""
    if not old or not new:
        return False
    return re.match(
        _ee_wrap_word_boundaries(_ee_surface_pattern(old), old) + r"\s+(?:või|ja|ning)\b",
        new,
        re.IGNORECASE,
    ) is not None


def _ee_should_preserve_match_capital(old: str, new: str, *, case_inflected: bool) -> bool:
    """Return True when case-aware rewrites should mirror a capitalized match surface."""
    if not case_inflected:
        return False
    new_norm = _ee_normalize_text_replace_surface(new)
    old_norm = _ee_normalize_text_replace_surface(old)
    if old_norm in {"VTS operaator", "VTS vanemoperaator"}:
        return False
    if new_norm[:1].isupper():
        return True
    if re.fullmatch(r"[A-ZÄÖÕÜŠŽ][A-Za-zÄÖÕÜäöõüŠŽšž-]+", old_norm) and re.search(
        r"(?:amet|inspektsioon|keskus|koda|komisjon|ministeerium|teenistus)$",
        old_norm,
        re.IGNORECASE,
    ):
        return False
    old_norm_unquoted = old_norm.strip('"„“”«»')
    if old_norm_unquoted == "Riiklik pensionikindlustuse register" and new_norm == "sotsiaalkaitse infosüsteem":
        return False
    return True


def _ee_match_inside_existing_replacement(
    text: str,
    *,
    match_start: int,
    match_end: int,
    replacement: str,
) -> bool:
    """Return True when the matched span already sits inside an existing replacement."""
    replacement_norm = _ee_normalize_text_replace_surface(replacement)
    if not replacement_norm:
        return False
    candidate = text[match_start:match_end]
    if candidate.lower() == replacement_norm.lower() and candidate != replacement_norm:
        return False
    surfaces = tuple(dict.fromkeys((replacement, replacement_norm)))
    for surface in surfaces:
        if not surface:
            continue
        for found in _ee_surface_pattern_compiled_ci(surface).finditer(text):
            if found.start() <= match_start and match_end <= found.end():
                return True
    return False


def _ee_trim_overlapping_replacement_tail(
    replacement: str,
    following_text: str,
) -> str:
    """Trim a replacement tail already present immediately after the match."""
    if not replacement or not following_text:
        return replacement
    max_overlap = min(len(replacement), len(following_text))
    for overlap in range(max_overlap, 0, -1):
        if replacement[-overlap:].lower() == following_text[:overlap].lower():
            return replacement[:-overlap]
    return replacement


def _ee_insert_after_comma_list_replacement(
    match: re.Match[str],
    replacement: str,
    following_text: str,
) -> str:
    """Keep comma-list punctuation when inserting a new item after a matched word."""
    if not following_text.startswith(","):
        return replacement
    matched = match.group(0)
    if not matched or not replacement.startswith(matched):
        return replacement
    tail = replacement[len(matched):]
    if not tail.startswith(" ") or tail.startswith(" ,"):
        return replacement
    if tail.lstrip().startswith((",", ";", "ja ", "ning ", "või ")):
        return replacement
    return f"{matched},{tail}"


def _ee_preserve_subsection_table_intro(target_text: str, replacement_text: str) -> str:
    """Prepend the live subsection intro when the source targets only its table."""
    table_marker = "Teenuse nimetus Kood Hind eurodes"
    if not target_text or not replacement_text:
        return replacement_text
    if not replacement_text.lstrip().startswith(table_marker):
        return replacement_text
    marker_index = target_text.find(table_marker)
    if marker_index <= 0:
        return replacement_text
    intro = re.sub(r"\s+", " ", target_text[:marker_index]).strip()
    if not intro or replacement_text.startswith(intro):
        return replacement_text
    return f"{intro} {replacement_text}"


def _ee_apply_text_replace_value(
    text: str | None,
    old: str,
    new: str,
    *,
    mode: str = "replace",
    case_inflected: bool,
    all_occurrences: bool = False,
    capitalize_sentence_start: bool = True,
    single_occurrence: bool = False,
    preserve_following_comma_list: bool = True,
) -> str | None:
    """Apply one EE text replacement to a string value."""
    if text is None or not old:
        return text
    replaced = text
    insert_after_style = mode == "insert_after"
    preserve_match_capital = _ee_should_preserve_match_capital(
        old,
        new,
        case_inflected=case_inflected,
    )
    preserve_match_upper = not (
        case_inflected and old == "KÜSK" and new == "Riigi Tugiteenuste Keskus"
    )
    if case_inflected:
        old_forms = _ee_phrase_forms(old)
        new_forms = _ee_phrase_forms(new)
        if (
            not insert_after_style
            and old_forms is not None
            and new_forms is not None
            and old_forms.get("sg_nom")
            and old_forms.get("sg_nom") == old_forms.get("sg_gen")
            and new_forms.get("sg_nom")
            and new_forms.get("sg_gen")
            and new_forms.get("sg_nom") != new_forms.get("sg_gen")
            and not _ee_is_coordination_expansion_of_old(
                old_forms["sg_nom"],
                new_forms["sg_nom"],
            )
            and not (old == "veekogu" and new == "meri")
        ):
            replaced = _ee_replace_ambiguous_genitive_phrase(
                replaced,
                old_forms["sg_nom"],
                new_forms["sg_gen"],
            )
        if (
            old_forms is not None
            and new_forms is not None
            and old_forms.get("sg_gen")
            and old_forms.get("sg_part")
            and old_forms["sg_gen"] == old_forms["sg_part"]
            and new_forms.get("sg_gen")
            and new_forms.get("sg_part")
            and new_forms["sg_gen"] != new_forms["sg_part"]
        ):
            if old == "karusloom" and new == "tšintšilja":
                def _karusloom_water_access_repl(match: re.Match[str]) -> str:
                    matched = match.group(0)
                    return "Tšintšiljal" if matched and matched[0].isupper() else "tšintšiljal"

                replaced = re.sub(
                    r"(?<![A-Za-zÄÖÕÜäöõüŠŽšž-])karusloomale"
                    r"(?=\s+peab\s+olema\s+tagatud\b)",
                    _karusloom_water_access_repl,
                    replaced,
                    flags=re.IGNORECASE,
                )

                def _karusloom_partitive_repl(match: re.Match[str]) -> str:
                    matched = match.group(0)
                    return "Tšintšiljat" if matched and matched[0].isupper() else "tšintšiljat"

                replaced = re.sub(
                    r"(?<![A-Za-zÄÖÕÜäöõüŠŽšž-])karuslooma"
                    r"(?=\s+(?:peab|ei\s+tohi|peetakse|harjutatakse)\b)",
                    _karusloom_partitive_repl,
                    replaced,
                    flags=re.IGNORECASE,
                )
    variants = _ee_text_replace_variants(
        old,
        new,
        case_inflected=case_inflected,
    )
    if insert_after_style:
        working = replaced
        placeholders: dict[str, str] = {}
        replaced_once = False
        for idx, (old_variant, new_variant) in enumerate(variants):
            pattern = _ee_text_replace_regex(old_variant, case_inflected=case_inflected)
            if all_occurrences:
                def _repl(
                    match: re.Match[str],
                    *,
                    idx: int = idx,
                    old_variant: str = old_variant,
                    new_variant: str = new_variant,
                ) -> str:
                    token = f"\x00ee-after-{idx}-{len(placeholders)}\x00"
                    normalized_new_variant = _ee_normalize_text_replace_surface(new_variant)
                    normalized_old_variant = _ee_normalize_text_replace_surface(old_variant)
                    replacement = (
                        match.group(0) + normalized_new_variant[len(normalized_old_variant):]
                        if normalized_new_variant.lower().startswith(normalized_old_variant.lower())
                        else _ee_case_preserved_replacement(
                            match,
                            normalized_new_variant,
                            capitalize_sentence_start=capitalize_sentence_start,
                            preserve_match_capital=preserve_match_capital,
                            preserve_match_upper=preserve_match_upper,
                        )
                    )
                    replacement = _ee_trim_overlapping_replacement_tail(
                        replacement,
                        match.string[match.end():],
                    )
                    if preserve_following_comma_list:
                        replacement = _ee_insert_after_comma_list_replacement(
                            match,
                            replacement,
                            match.string[match.end():],
                        )
                    placeholders[token] = replacement if replacement else match.group(0)
                    return token

                working, count = pattern.subn(_repl, working)
                replaced_once = replaced_once or count > 0
                continue
            match = pattern.search(working)
            if match is None:
                continue
            normalized_new_variant = _ee_normalize_text_replace_surface(new_variant)
            normalized_old_variant = _ee_normalize_text_replace_surface(old_variant)
            replacement = (
                match.group(0) + normalized_new_variant[len(normalized_old_variant):]
                if normalized_new_variant.lower().startswith(normalized_old_variant.lower())
                else _ee_case_preserved_replacement(
                    match,
                    normalized_new_variant,
                    capitalize_sentence_start=capitalize_sentence_start,
                    preserve_match_capital=preserve_match_capital,
                    preserve_match_upper=preserve_match_upper,
                )
            )
            replacement = _ee_trim_overlapping_replacement_tail(
                replacement,
                working[match.end():],
            )
            if preserve_following_comma_list:
                replacement = _ee_insert_after_comma_list_replacement(
                    match,
                    replacement,
                    working[match.end():],
                )
            if not replacement:
                replacement = match.group(0)
            working = working[:match.start()] + replacement + working[match.end():]
            replaced_once = True
            break
        for token, value in placeholders.items():
            working = working.replace(token, value)
        if replaced_once:
            replaced = working
    else:
        placeholders: dict[str, str] = {}
        working = replaced
        for idx, (old_variant, new_variant) in enumerate(variants):
            pattern = _ee_text_replace_regex(old_variant, case_inflected=case_inflected)

            if single_occurrence:
                selected_match: re.Match[str] | None = None
                for match in pattern.finditer(working):
                    if mode == "replace" and _ee_match_inside_existing_replacement(
                        working,
                        match_start=match.start(),
                        match_end=match.end(),
                        replacement=new_variant,
                    ):
                        continue
                    selected_match = match
                    break
                if selected_match is None:
                    continue
                replacement = _ee_case_preserved_replacement(
                    selected_match,
                    new_variant,
                    capitalize_sentence_start=capitalize_sentence_start,
                    preserve_match_capital=preserve_match_capital,
                    preserve_match_upper=preserve_match_upper,
                )
                if mode == "replace" and new_variant.lower().startswith(old_variant.lower()):
                    replacement = _ee_trim_overlapping_replacement_tail(
                        replacement,
                        working[selected_match.end():],
                    )
                working = (
                    working[:selected_match.start()]
                    + replacement
                    + working[selected_match.end():]
                )
                break

            def _repl(
                match: re.Match[str],
                *,
                idx: int = idx,
                old_variant: str = old_variant,
                new_variant: str = new_variant,
                working_text: str = working,
            ) -> str:
                if mode == "replace" and _ee_match_inside_existing_replacement(
                    working_text,
                    match_start=match.start(),
                    match_end=match.end(),
                    replacement=new_variant,
                ):
                    return match.group(0)
                if (
                    new_variant == ""
                    and old.lower().startswith("eeltaotlus")
                    and re.search(r"\bvõi$", old_variant.strip(), re.IGNORECASE)
                    and working_text[:match.start()].rstrip().endswith(",")
                ):
                    return match.group(0)
                token = f"\x00ee-repl-{idx}-{len(placeholders)}\x00"
                replacement = _ee_case_preserved_replacement(
                    match,
                    new_variant,
                    capitalize_sentence_start=capitalize_sentence_start,
                    preserve_match_capital=preserve_match_capital,
                    preserve_match_upper=preserve_match_upper,
                )
                if (
                    mode == "replace"
                    and new_variant.lower().startswith(old_variant.lower())
                ):
                    replacement = _ee_trim_overlapping_replacement_tail(
                        replacement,
                        working_text[match.end():],
                    )
                placeholders[token] = replacement
                return token

            working = pattern.sub(_repl, working)
        for token, value in placeholders.items():
            working = working.replace(token, value)
        replaced = working
    # Agreement postpasses refine a matched selector.  Running them after a
    # no-op would let replacement-like live text be mutated by an absent source
    # surface, which is target hijacking at string granularity.
    selector_rewrite_changed = replaced != text
    if case_inflected and selector_rewrite_changed:
        old_forms = _ee_phrase_forms(old)
        new_forms = _ee_phrase_forms(new)
        if (
            new_forms is not None
            and new_forms.get("sg_nom")
            and new_forms.get("sg_gen")
            and new_forms["sg_nom"] != new_forms["sg_gen"]
            and new_forms["sg_nom"] not in {"laevaliiklusjuht", "vanemlaevaliiklusjuht"}
            and not (old == "KÜSK" and new == "Riigi Tugiteenuste Keskus")
        ):
            replaced = _ee_replace_ambiguous_genitive_phrase(
                replaced,
                new_forms["sg_nom"],
                new_forms["sg_gen"],
            )
        if (
            old_forms is not None
            and new_forms is not None
            and old_forms.get("sg_gen")
            and old_forms.get("sg_part")
            and old_forms["sg_gen"] == old_forms["sg_part"]
            and new_forms.get("sg_gen")
            and new_forms.get("sg_part")
            and new_forms["sg_gen"] != new_forms["sg_part"]
        ):
            replaced = _ee_replace_ambiguous_partitive_object(
                replaced,
                new_forms["sg_gen"],
                new_forms["sg_part"],
            )
        if old == "KÜSK" and new == "Riigi Tugiteenuste Keskus":
            replaced = _ee_replace_ambiguous_partitive_object(
                replaced,
                "Riigi Tugiteenuste Keskuse",
                "Riigi Tugiteenuste Keskust",
            )
    if new == "" and text and text[:1].isupper() and replaced:
        replaced = re.sub(
            r"^(\s*)([a-zäöõüšž])",
            lambda m: m.group(1) + m.group(2).upper(),
            replaced,
            count=1,
        )
        replaced = re.sub(
            r"([A-Za-zÄÖÕÜäöõüŠŽšž][.!?]\s+)([a-zäöõüšž])",
            lambda m: m.group(1) + m.group(2).upper(),
            replaced,
        )
    if new == "" and old.lstrip().startswith(","):
        replaced = re.sub(
            r"\b([A-Za-zÄÖÕÜäöõüŠŽšž-]+)\s+\1\b",
            r"\1",
            replaced,
        )
    if new == "":
        replaced = re.sub(r"^\s*,\s*", "", replaced)
        replaced = re.sub(r"\b(Kui)\s*,\s+", r"\1 ", replaced)
        if old.lower().startswith("eeltaotlus"):
            replaced = re.sub(r",\s+(?=või\b)", " ", replaced, flags=re.IGNORECASE)
        if text and text[:1].isupper() and replaced:
            replaced = re.sub(
                r"^(\s*)([a-zäöõüšž])",
                lambda m: m.group(1) + m.group(2).upper(),
                replaced,
                count=1,
            )
    if replaced != text:
        replaced = re.sub(r"  +", " ", replaced)
        replaced = re.sub(r" +([.,;:!?)])", r"\1", replaced)
        replaced = re.sub(r"\.\.(?=\s|$)", ".", replaced)
        replaced = re.sub(r",\s*,", ",", replaced)
        return replaced.strip()
    return text


def _ee_chapter_in_scope(chapter_label: str | None, scope_chapters: object) -> bool:
    """Return True when a current chapter label falls inside a scoped rewrite."""
    if chapter_label is None:
        return False
    if not isinstance(scope_chapters, (list, tuple, set)):
        return False
    return chapter_label in {str(label) for label in scope_chapters}


def _shift_numbered_subsections(parent: IRNode, from_label: str) -> IRNode:
    """Shift numeric subsection labels upward starting from ``from_label``."""
    start = _try_parse_int(from_label)
    if start is None:
        return parent

    new_children: list[IRNode] = []
    changed = False
    for child in parent.children:
        if child.kind != IRNodeKind.SUBSECTION:
            new_children.append(child)
            continue
        child_num = _try_parse_int(child.label) if child.label is not None else None
        if child_num is not None and child_num >= start:
            changed = True
            new_children.append(
                IRNode(
                    kind=child.kind,
                    label=str(child_num + 1),
                    text=child.text,
                    attrs=dict(child.attrs),
                    children=tuple(child.children),
                )
            )
        else:
            new_children.append(child)
    if not changed:
        return parent
    return IRNode(
        kind=parent.kind,
        label=parent.label,
        text=parent.text,
        attrs=dict(parent.attrs),
        children=tuple(new_children),
    )


def _adjust_insert_subsection_label_for_repealed_ranges(parent: IRNode, label: str) -> str:
    """Shift insert labels down after collapsed repealed subsection ranges."""
    if not re.fullmatch(r"\d+", label):
        return label
    target_num = int(label)
    if target_num is None:
        return label

    existing_labels = {child.label for child in parent.children if child.kind == IRNodeKind.SUBSECTION}
    if label in existing_labels:
        return label

    hidden_count = 0
    for child in parent.children:
        if child.kind != IRNodeKind.SUBSECTION:
            continue
        if child.label is None or not re.fullmatch(r"\d+", child.label):
            continue
        child_num = int(child.label)
        if child_num >= target_num:
            continue
        match = re.fullmatch(r"–\((\d+)\)", (child.text or "").strip())
        if not match:
            continue
        range_end = int(match.group(1))
        if range_end < child_num:
            continue
        hidden_count += range_end - child_num

    adjusted_num = target_num - hidden_count
    adjusted = str(adjusted_num)
    if adjusted_num > 0 and adjusted not in existing_labels:
        return adjusted
    return label


def _ee_resolve_ordered_heading_path(
    body: IRNode,
    ordered_path: tree_ops.Path,
) -> tuple[tree_ops.Path | None, str]:
    """Resolve a heading address in path order without taking the first match.

    Status is ``ok``, ``missing``, ``ambiguous``, or ``invalid``. An empty
    kind or label is ``invalid`` and does not call ``tree_ops.find``.
    """
    if not ordered_path:
        return None, "invalid"
    cursor = body
    full_path: tree_ops.Path = ()
    for kind, label in ordered_path:
        if not kind or not label:
            return None, "invalid"
        try:
            inner = tree_ops.find_unique(cursor, kind, label)
        except tree_ops.AmbiguousLookupError:
            return None, "ambiguous"
        if inner is None:
            return None, "missing"
        node = tree_ops.resolve(cursor, inner)
        if node is None:
            return None, "missing"
        full_path = full_path + inner
        cursor = node
    return full_path, "ok"


def _ee_resolve_full_path(
    body: IRNode,
    path: tree_ops.Path,
    *,
    ambiguous_out: list[tree_ops.AmbiguousLookupError] | None = None,
) -> tree_ops.Path | None:
    """Resolve a (possibly flat) op path to a full path in the body tree.

    Estonian PEG ops emit flat paths like [('section', '29')] even when the
    statute has chapters (sections nested under chapters).  tree_ops.resolve()
    does strict prefix matching and fails for these flat paths.

    Strategy:
      1. Try exact resolve (works when path is already fully qualified).
      2. If that fails and the path has >= 1 element, use tree_ops.find_unique()
         on the leaf (kind, label) to discover the full path, then append any
         tail elements below the leaf (subsection, item, …). Several matches
         are an AmbiguousLookupError: this returns None and, when
         ``ambiguous_out`` is set, records the exception instead of keeping
         the first hit.

    Returns the resolved full path, or None if the node cannot be found or
    the flat-path fallback is ambiguous.
    """
    if tree_ops.resolve(body, path) is not None:
        return path  # exact match

    if not path:
        return None

    nested_ambiguous: list[tree_ops.AmbiguousLookupError] = []
    if len(path) > 1:
        parent_full = _ee_resolve_full_path(
            body,
            path[:-1],
            ambiguous_out=nested_ambiguous,
        )
        if parent_full is not None:
            candidate = parent_full + (path[-1],)
            if tree_ops.resolve(body, candidate) is not None:
                return candidate
            leaf_kind, leaf_label = path[-1]
            parent_node = tree_ops.resolve(body, parent_full)
            # EE jaotis (subdivision) is an addressing-transparent wrapper: a
            # section addressed as chapter/division/section may physically sit
            # inside a subdivision under that division. Descend through any
            # subdivision children of the resolved parent so the op binds to the
            # existing section instead of inserting a duplicate beside it.
            if parent_node is not None:
                for child in parent_node.children:
                    if child.kind != IRNodeKind.SUBDIVISION:
                        continue
                    sub_path = parent_full + (("subdivision", child.label or ""), path[-1])
                    if tree_ops.resolve(body, sub_path) is not None:
                        return sub_path
            if (
                leaf_kind == "item"
                and parent_node is not None
                and parent_node.kind == IRNodeKind.SECTION
                and len(parent_node.children) == 1
                and parent_node.children[0].kind == IRNodeKind.SUBSECTION
            ):
                subsection = parent_node.children[0]
                subsection_candidate = parent_full + (("subsection", subsection.label or ""), path[-1])
                if tree_ops.resolve(body, subsection_candidate) is not None:
                    return subsection_candidate
            return None

    # Locate a unique deep match, then resolve the rest relative to it.
    # Several matches are not a license to keep the first DFS hit.
    saw_ambiguous: list[tree_ops.AmbiguousLookupError] = []
    for split in range(1, len(path) + 1):
        prefix = path[:split]
        leaf_kind, leaf_label = prefix[-1]
        # Build scope from the part of the path we already know (before split)
        scope_kind = prefix[-2][0] if split > 1 else None
        scope_label = prefix[-2][1] if split > 1 else None
        if not leaf_kind or not leaf_label:
            # ``tree_ops.find`` raises ValueError on an empty kind or label.
            # An empty step is an invalid target, not a first-match lookup.
            continue
        else:
            try:
                found_path = tree_ops.find_unique(
                    body,
                    leaf_kind,
                    leaf_label,
                    scope_kind=scope_kind,
                    scope_label=scope_label,
                )
            except tree_ops.AmbiguousLookupError as exc:
                saw_ambiguous.append(exc)
                continue
        if found_path is not None:
            # Append any remaining tail elements
            tail = path[split:]
            candidate = found_path + tail
            if tree_ops.resolve(body, candidate) is not None:
                return candidate
            if tail and tail[0][0] == "item" and split == len(path) - 1:
                found_node = tree_ops.resolve(body, found_path)
                if (
                    found_node is not None
                    and found_node.kind == IRNodeKind.SECTION
                    and len(found_node.children) == 1
                    and found_node.children[0].kind == IRNodeKind.SUBSECTION
                ):
                    subsection = found_node.children[0]
                    subsection_candidate = found_path + (("subsection", subsection.label or ""),) + tail
                    if tree_ops.resolve(body, subsection_candidate) is not None:
                        return subsection_candidate
            # tail not resolvable yet — keep trying with longer prefix
            if not tail:
                return found_path

    if ambiguous_out is not None:
        ambiguous_out.extend(nested_ambiguous)
        ambiguous_out.extend(saw_ambiguous)
    return None


def _ee_resolve_inline_item_singleton_subsection_path(
    body: IRNode,
    path: tree_ops.Path,
) -> tree_ops.Path | None:
    """Resolve ``section/item`` targets represented inline in a singleton subsection."""
    if len(path) != 2 or path[0][0] != "section" or path[1][0] != "item":
        return None
    section_path = _ee_resolve_full_path(body, (path[0],))
    if section_path is None:
        return None
    section = tree_ops.resolve(body, section_path)
    if section is None or section.kind != IRNodeKind.SECTION or len(section.children) != 1:
        return None
    subsection = section.children[0]
    if subsection.kind != IRNodeKind.SUBSECTION or subsection.children:
        return None
    item_label = re.escape(path[1][1])
    if not re.search(rf"(?:^|\s){item_label}\)\s+", subsection.text or ""):
        return None
    return section_path + (("subsection", subsection.label or ""), path[1])


def _ee_resolve_unique_descendant_item_by_old_text(
    body: IRNode,
    path: tree_ops.Path,
    rewrite_spec: EETextRewriteSpec,
) -> tree_ops.Path | None:
    """Resolve ``section/item`` text rewrites to a unique descendant item witness."""
    if (
        len(path) != 2
        or path[0][0] != "section"
        or path[1][0] != "item"
        or not rewrite_spec.old_text
    ):
        return None
    section_path = _ee_resolve_full_path(body, (path[0],))
    if section_path is None:
        return None
    section = tree_ops.resolve(body, section_path)
    if section is None or section.kind != IRNodeKind.SECTION:
        return None
    target_label = path[1][1]
    matches: list[tree_ops.Path] = []

    def _walk(node: IRNode, node_path: tree_ops.Path) -> None:
        if node.kind == IRNodeKind.ITEM and node.label == target_label:
            replacement = _ee_apply_text_replace_spec(
                node.text or "",
                rewrite_spec,
                case_inflected=rewrite_spec.case_inflected,
            )
            if replacement is not None and replacement != (node.text or ""):
                matches.append(node_path)
        for child in node.children:
            if child.label is None:
                continue
            _walk(child, node_path + ((str(child.kind), child.label),))

    _walk(section, section_path)
    if len(matches) != 1:
        return None
    return matches[0]


def _ee_resolve_numbered_subsection_for_item_target_by_old_text(
    body: IRNode,
    path: tree_ops.Path,
    rewrite_spec: EETextRewriteSpec,
) -> tree_ops.Path | None:
    """Resolve ``section/item`` text rewrites to a same-number subsection witness."""
    if (
        len(path) != 2
        or path[0][0] != "section"
        or path[1][0] != "item"
        or not rewrite_spec.old_text
    ):
        return None
    section_path = _ee_resolve_full_path(body, (path[0],))
    if section_path is None:
        return None
    section = tree_ops.resolve(body, section_path)
    if section is None or section.kind != IRNodeKind.SECTION:
        return None
    target_label = path[1][1]
    matches: list[tree_ops.Path] = []
    for child in section.children:
        if child.kind != IRNodeKind.SUBSECTION or child.label is None or child.label != target_label:
            continue
        replacement = _ee_apply_text_replace_spec(
            child.text or "",
            rewrite_spec,
            case_inflected=rewrite_spec.case_inflected,
        )
        if replacement is not None and replacement != (child.text or ""):
            matches.append(section_path + (("subsection", child.label),))
    if len(matches) != 1:
        return None
    return matches[0]


def _ee_replace_inline_item_in_singleton_subsection(
    body: IRNode,
    path: tree_ops.Path,
    payload: IRNode,
    op: LegalOperation,
    adjudications_out: list[CompileAdjudication] | None,
    declared_recovery_paths_out: list[tree_ops.Path] | None = None,
    declared_recovery_allowances_out: list[DeclaredMutationAllowance] | None = None,
) -> IRNode:
    """Apply an explicit item replacement to an inline item list under subsection 1."""
    recovered_path = _ee_resolve_inline_item_singleton_subsection_path(body, path)
    if recovered_path is None:
        return body
    subsection_path = recovered_path[:-1]
    subsection = tree_ops.resolve(body, subsection_path)
    if subsection is None or subsection.kind != IRNodeKind.SUBSECTION:
        return body
    item_label = path[-1][1]
    item_label_pattern = re.escape(item_label).replace("_", r"\s*")
    raw_text = payload.text.replace("\x01", "")
    raw_text = re.sub(rf"^\s*{item_label_pattern}\s*\)\s*", "", raw_text).strip()
    if not raw_text:
        return body
    replacement = f"{item_label.replace('_', ' ')}) {raw_text}"
    current_text = subsection.text or ""

    def _repl(match: re.Match[str]) -> str:
        leading = " " if match.group("prefix").startswith(" ") else ""
        return leading + replacement

    new_text, count = _ee_inline_item_label_re(item_label).subn(_repl, current_text, count=1)
    if count != 1 or new_text == current_text:
        return body
    _append_ee_replay_adjudication(
        adjudications_out,
        kind=_EE_INLINE_ITEM_REPLACE_SINGLETON_SUBSECTION_RULE,
        message=(
            "EE replay applied an explicit section/item replacement to an inline item "
            "inside the section's only subsection."
        ),
        op=op,
        detail={
            "source_target": str(op.target),
            "recovered_target": "/".join(f"{kind}:{label}" for kind, label in recovered_path),
        },
    )
    updated_subsection = IRNode(
        kind=subsection.kind,
        label=subsection.label,
        text=new_text,
        attrs={
            **dict(subsection.attrs),
            "source_family": _EE_INLINE_ITEM_REPLACE_SINGLETON_SUBSECTION_RULE,
        },
        children=tuple(subsection.children),
    )
    if declared_recovery_paths_out is not None:
        declared_recovery_paths_out.append(tuple(subsection_path))
    if declared_recovery_allowances_out is not None:
        declared_recovery_allowances_out.append(
            DeclaredMutationAllowance(
                kind="recovery_path",
                paths=(tuple(subsection_path),),
                rule_id=_EE_INLINE_ITEM_REPLACE_SINGLETON_SUBSECTION_RULE,
            )
        )
    return tree_ops.replace_at(body, subsection_path, updated_subsection)


def _ee_resolve_section_item_unique_descendant_path(
    body: IRNode,
    path: tree_ops.Path,
) -> tree_ops.Path | None:
    """Resolve ``section/item`` targets to a unique descendant item in that section."""
    if len(path) != 2 or path[0][0] != "section" or path[1][0] != "item":
        return None
    section_path = _ee_resolve_full_path(body, (path[0],))
    if section_path is None:
        return None
    section = tree_ops.resolve(body, section_path)
    if section is None or section.kind != IRNodeKind.SECTION:
        return None
    item_label = path[1][1]
    matches: list[tree_ops.Path] = []

    def _walk(node: IRNode, current_path: tree_ops.Path) -> None:
        for child in node.children:
            child_path = current_path + ((str(child.kind), child.label or ""),)
            if child.kind == IRNodeKind.ITEM and child.label == item_label:
                matches.append(child_path)
            _walk(child, child_path)

    _walk(section, section_path)
    if len(matches) != 1:
        return None
    return matches[0]


def _ee_normalize_heading_text(text: str) -> str:
    return re.sub(r"\s+", " ", text).strip().casefold()


def _ee_resolve_full_path_by_heading(
    body: IRNode,
    path: tree_ops.Path,
    *,
    heading: str,
) -> tree_ops.Path | None:
    """Resolve duplicate-labeled containers by exact heading/title witness."""
    if not path or not heading:
        return None
    target_kind, target_label = path[-1]
    wanted_heading = _ee_normalize_heading_text(heading)

    def _walk(node: IRNode, prefix: tree_ops.Path) -> tree_ops.Path | None:
        for child in node.children:
            if child.label is None:
                child_path = prefix
            else:
                child_path = prefix + ((str(child.kind), child.label),)
            if (
                str(child.kind) == target_kind
                and child.label == target_label
                and _ee_normalize_heading_text(child.text) == wanted_heading
            ):
                tail = path[1:] if len(path) > 1 and path[0] == (target_kind, target_label) else ()
                candidate = child_path + tail
                if tree_ops.resolve(body, candidate) is not None:
                    return candidate
            found = _walk(child, child_path)
            if found is not None:
                return found
        return None

    return _walk(body, ())


def _ee_remove_full_path_by_heading(
    body: IRNode,
    path: tree_ops.Path,
    *,
    heading: str,
) -> tuple[IRNode | None, IRNode | None]:
    """Remove and return a duplicate-labeled node using exact heading evidence."""
    if not path or not heading:
        return None, None
    target_kind, target_label = path[-1]
    wanted_heading = _ee_normalize_heading_text(heading)

    def _walk(node: IRNode) -> tuple[IRNode | None, IRNode]:
        new_children: list[IRNode] = []
        removed: IRNode | None = None
        for child in node.children:
            if (
                removed is None
                and str(child.kind) == target_kind
                and child.label == target_label
                and _ee_normalize_heading_text(child.text) == wanted_heading
            ):
                removed = child
                continue
            if removed is None:
                child_removed, updated_child = _walk(child)
                if child_removed is not None:
                    removed = child_removed
                    new_children.append(updated_child)
                    continue
            new_children.append(child)
        if removed is None:
            return None, node
        return removed, IRNode(
            kind=node.kind,
            label=node.label,
            text=node.text,
            attrs=dict(node.attrs),
            children=tuple(new_children),
        )

    return _walk(body)


def _ee_iter_section_parent_candidates(
    node: IRNode,
    prefix: tree_ops.Path | None = None,
) -> list[tuple[str, tree_ops.Path]]:
    """Collect every labeled section with the full path to its parent container."""
    if prefix is None:
        prefix = ()

    candidates: list[tuple[str, tree_ops.Path]] = []
    for child in node.children:
        child_path = prefix
        if child.label is not None:
            child_path = prefix + ((str(child.kind), child.label),)
        if child.kind == IRNodeKind.SECTION and child.label:
            candidates.append((child.label, prefix))
        candidates.extend(_ee_iter_section_parent_candidates(child, child_path))
    return candidates


def _ee_resolve_parent_path(body: IRNode, path: tree_ops.Path) -> tree_ops.Path | None:
    """Resolve the parent path for an insert op.

    For a flat path like [('section', '29')] the parent is [] (body root),
    which is valid for insert only if sections appear directly under body.
    For chapter-nested statutes, we need to find which chapter would contain
    the sibling section nearest to the target label.

    Returns the full parent path, or None if unresolvable.
    """
    parent_path = path[:-1]
    if not parent_path:
        has_direct_sections = any(c.kind == IRNodeKind.SECTION for c in body.children)

        insert_kind, insert_label = path[-1]
        if insert_kind == "section":
            # Mixed statutes can have both direct body sections and later nested
            # part/chapter/division section families. Resolve against the
            # nearest existing section family before defaulting to body root.
            insert_match = re.match(r"(\d+)", insert_label)
            insert_base = int(insert_match.group(1)) if insert_match else 0
            insert_suffix_str = insert_label.split("_", 1)[1] if "_" in insert_label else ""
            insert_suffix_int = int(insert_suffix_str) if insert_suffix_str.isdigit() else -1

            def _predecessor_rank(sec_label: str) -> int:
                """Rank same-base predecessor sections for superscript inserts."""
                sec_match = re.match(r"(\d+)", sec_label)
                sec_base = int(sec_match.group(1)) if sec_match else -1
                if sec_base != insert_base or insert_suffix_int < 0:
                    return -1
                sec_suffix_str = sec_label.split("_", 1)[1] if "_" in sec_label else ""
                sec_suffix_int = int(sec_suffix_str) if sec_suffix_str.isdigit() else 0
                if sec_suffix_int < insert_suffix_int:
                    return sec_suffix_int
                return -1

            candidates = _ee_iter_section_parent_candidates(body)

            same_base_predecessors: list[tuple[int, tree_ops.Path]] = []
            best_path: tree_ops.Path | None = None
            best_dist = float("inf")
            best_predecessor_rank = -2

            for sec_label, candidate_parent_path in candidates:
                pred_rank = _predecessor_rank(sec_label)
                if pred_rank >= 0:
                    same_base_predecessors.append((pred_rank, candidate_parent_path))

                sec_match = re.match(r"(\d+)", sec_label)
                sec_base = int(sec_match.group(1)) if sec_match else 0
                dist = abs(sec_base - insert_base)
                if dist < best_dist or (dist == best_dist and pred_rank > best_predecessor_rank):
                    best_dist = dist
                    best_predecessor_rank = pred_rank
                    best_path = candidate_parent_path

            if same_base_predecessors:
                same_base_predecessors.sort(key=lambda item: item[0], reverse=True)
                return same_base_predecessors[0][1]
            if best_path is not None:
                return best_path
            if has_direct_sections:
                return ()
            return best_path
        if has_direct_sections:
            return ()
        return ()

    # Non-empty parent path — try full resolution
    full = _ee_resolve_full_path(body, parent_path)
    if full is not None and path and path[-1][0] == "section":
        insert_label = path[-1][1]
        insert_match = re.match(r"(\d+)", insert_label)
        insert_base = int(insert_match.group(1)) if insert_match else 0
        insert_suffix_str = insert_label.split("_", 1)[1] if "_" in insert_label else ""
        insert_suffix_int = int(insert_suffix_str) if insert_suffix_str.isdigit() else -1

        if insert_suffix_int >= 0:
            parent_kinds = {kind for kind, _label in parent_path}
            explicit_structural_parent = bool(
                full and len(parent_path) > 1 and parent_kinds.intersection({"division", "subdivision", "part"})
            )

            def _is_split_continuation_of_explicit(
                explicit_parent: tree_ops.Path,
                candidate_parent: tree_ops.Path,
            ) -> bool:
                if len(explicit_parent) != 1 or len(candidate_parent) != 1:
                    return False
                explicit_kind, explicit_label = explicit_parent[0]
                candidate_kind, candidate_label = candidate_parent[0]
                if explicit_kind != "chapter" or candidate_kind != "chapter":
                    return False
                return candidate_label.startswith(f"{explicit_label}_")

            def _predecessor_rank(sec_label: str) -> int:
                sec_match = re.match(r"(\d+)", sec_label)
                sec_base = int(sec_match.group(1)) if sec_match else -1
                if sec_base != insert_base:
                    return -1
                sec_suffix_str = sec_label.split("_", 1)[1] if "_" in sec_label else ""
                sec_suffix_int = int(sec_suffix_str) if sec_suffix_str.isdigit() else 0
                if sec_suffix_int < insert_suffix_int:
                    return sec_suffix_int
                return -1

            explicit_best = -1
            global_best_rank = -1
            global_best_path: tree_ops.Path | None = None
            for sec_label, candidate_parent_path in _ee_iter_section_parent_candidates(body):
                pred_rank = _predecessor_rank(sec_label)
                if pred_rank < 0:
                    continue
                candidate_parent = list(candidate_parent_path)
                if candidate_parent == list(full):
                    explicit_best = max(explicit_best, pred_rank)
                if pred_rank > global_best_rank:
                    global_best_rank = pred_rank
                    global_best_path = candidate_parent_path

            if (
                not explicit_structural_parent
                and global_best_path is not None
                and global_best_rank > explicit_best
                and (
                    list(full) != list(parent_path)
                    or _is_split_continuation_of_explicit(full, global_best_path)
                )
            ):
                return global_best_path

    if full is not None and path and path[-1][0] == "item":
        parent_node = tree_ops.resolve(body, full)
        if (
            parent_node is not None
            and parent_node.kind == IRNodeKind.SECTION
            and len(parent_node.children) == 1
            and parent_node.children[0].kind == IRNodeKind.SUBSECTION
        ):
            subsection = parent_node.children[0]
            if any(child.kind == IRNodeKind.ITEM for child in subsection.children):
                return full + (("subsection", subsection.label or ""),)
    return full


def _ee_replace_payload_changes_target_key(op: LegalOperation) -> bool:
    """True when a REPLACE payload's leaf key differs from the target's leaf key.

    EE-local replica of ``core.mutation_boundary._replace_payload_changes_target_key``
    (a private core helper; replicated here rather than imported across the
    frontend/core boundary). When True, the REPLACE reshapes the PARENT child-list
    (the new leaf key replaces the old key as a child), so the legitimate declared
    boundary is the parent — matching core's own selection in
    ``operation_storage_boundary_prefixes``.
    """
    if op.payload is None or not op.target.path:
        return False
    target_kind, target_label = op.target.path[-1]
    payload_kind = op.payload.kind
    payload_kind_str = payload_kind.value if hasattr(payload_kind, "value") else str(payload_kind)
    payload_key = (payload_kind_str, op.payload.label or "")
    return payload_key != (str(target_kind), str(target_label))


def _ee_resolved_boundary_prefixes(
    before_body: IRNode, op: LegalOperation
) -> tuple[tree_ops.Path, ...]:
    """Resolve an op's DECLARED mutation boundary to its full chapter-nested form.

    EE's PEG emits FLAT op targets (e.g. ``section:3/subsection:1``) even when the
    statute physically nests its sections under chapters
    (``chapter:1/section:3/subsection:1``) — see :func:`_ee_resolve_full_path`.
    The core boundary audit (``operation_storage_boundary_prefixes``) derives the
    op's declared region from the FLAT op target, so a perfectly in-target write
    that lands at the chapter-nested address reads as an out-of-boundary escape:
    the flat ``(section:3, subsection:1)`` prefix does NOT cover the actual changed
    path ``(chapter:1, section:3, subsection:1)`` (the leading ``chapter`` step is
    not in the declared prefix). This is a too-narrow boundary DECLARATION, not a
    bad write — the write is exactly where the op targets.

    This helper resolves the op's declared region(s) to their concrete full paths
    in ``before_body`` and returns them as authorized boundary-extension prefixes
    (threaded as validator-checked
    :attr:`MaterializeResult.declared_recovery_allowances`). The resolution mirrors
    the action-shape logic of ``core.mutation_boundary.operation_storage_boundary_prefixes``:

    * TEXT_REPLACE / REPLACE-in-place: the resolved full TARGET path (a section /
      subsection / item node) — its descendants are covered by the prefix relation.
    * INSERT / REPEAL: the resolved full PARENT path (the child-list whose shape
      the structural edit changes).
    * RENUMBER: the resolved full PARENT of both the source target and the
      destination.

    Pure + byte-identity-safe: it only resolves (read-only) against ``before_body``
    and returns prefixes for the DECLARATION; it never mutates the tree or changes
    any write. A target that already resolves flat (top-level sections) yields the
    flat path unchanged (a no-op extension that the audit already covers).
    Unresolvable targets contribute nothing (the existing escape/skip accounting
    is unchanged — we never widen a boundary for a write that did not land where
    the op points).
    """
    action = legacy_text_action_value(op)
    target_path = _address_to_path(op.target)
    prefixes: list[tree_ops.Path] = []

    def _add(path: tree_ops.Path | None) -> None:
        if path:
            prefixes.append(tuple(path))

    if action == "text_replace":
        _add(_ee_resolve_full_path(before_body, target_path))
    elif action == "replace":
        # A REPLACE whose payload changes the target's leaf key changes the PARENT
        # child-list shape, so the diff surfaces at the parent — core's
        # ``operation_storage_boundary_prefixes`` declares the PARENT for exactly
        # that case, the resolved TARGET otherwise. Mirror that selection so we
        # resolve the SAME boundary level core declared (never wider): a
        # key-preserving REPLACE declares only the resolved full target (sibling
        # writes still escape, as they must); a key-changing REPLACE declares the
        # resolved parent (the child-list it legitimately reshapes).
        if _ee_replace_payload_changes_target_key(op):
            _add(_ee_resolve_parent_path(before_body, target_path))
        else:
            _add(_ee_resolve_full_path(before_body, target_path))
    elif action == "insert":
        _add(_ee_resolve_parent_path(before_body, target_path))
    elif action == "repeal":
        # A REPEAL changes the parent child-list (the node is removed / tombstoned);
        # resolve both the parent (child-list shape) and the full target (the
        # tombstone node EE leaves in place still lives at the nested address).
        _add(_ee_resolve_parent_path(before_body, target_path))
        _add(_ee_resolve_full_path(before_body, target_path))
    elif action == "renumber":
        _add(_ee_resolve_parent_path(before_body, target_path))
        if op.destination is not None:
            dest_path = _address_to_path(op.destination)
            _add(_ee_resolve_parent_path(before_body, dest_path))
            _add(_ee_resolve_full_path(before_body, dest_path))
    else:
        _add(_ee_resolve_full_path(before_body, target_path))

    # Dedupe while preserving order; drop any prefix that equals the flat declared
    # form (it adds nothing) is unnecessary — the audit dedupes prefixes itself.
    seen: set[tree_ops.Path] = set()
    out: list[tree_ops.Path] = []
    for p in prefixes:
        if p not in seen:
            seen.add(p)
            out.append(p)
    return tuple(out)


def _ee_apply_op(
    body: IRNode,
    op: LegalOperation,
    adjudications_out: list[CompileAdjudication] | None = None,
    declared_recovery_paths_out: list[tree_ops.Path] | None = None,
    declared_recovery_allowances_out: list[DeclaredMutationAllowance] | None = None,
) -> IRNode:
    """Apply one LegalOperation to the body IRNode, returning an updated tree.

    Pure functional — returns a new body; the input is not mutated.
    Handles: replace, repeal, insert, text_replace at section/subsection/item level,
    plus chapter heading rename. Unresolvable or unsupported ops return body unchanged.

    Path resolution: Estonian PEG ops emit flat paths (e.g. section:29) even
    when the statute has chapters.  _ee_resolve_full_path() uses
    tree_ops.find_unique() to locate one node at any depth. Several matches
    refuse the op instead of keeping the first hit.

    ``declared_recovery_paths_out``: when a recovery lane INTENTIONALLY retargets
    the write to a deeper/different tree path than the op's nominal target (e.g.
    a section-level ``item`` text_replace resolved to the unique descendant
    ``subsection/item``), the recovered full path is appended here so the §2.9
    per-op mutation-boundary probe can declare it as an authorized
    ``declared_recovery`` boundary extension. This records the SPECIFIC authorized
    recovery target — it is not a blanket widening. ``None`` (the default) is a
    no-op so production callers that do not run the probe pay nothing.
    """

    def _note_recovery_path(
        recovered: tree_ops.Path | None, rule_id: str
    ) -> None:
        """Surface an intentional recovery retarget to the per-op boundary probe."""
        if declared_recovery_paths_out is not None and recovered:
            declared_recovery_paths_out.append(tuple(recovered))
        if declared_recovery_allowances_out is not None and recovered:
            declared_recovery_allowances_out.append(
                DeclaredMutationAllowance(
                    kind="recovery_path",
                    paths=(tuple(recovered),),
                    rule_id=rule_id,
                )
            )
    path = _address_to_path(op.target)
    action = legacy_text_action_value(op)
    payload = op.payload
    special = op.target.special.value if hasattr(op.target.special, "value") else op.target.special
    path_dict = dict(op.target.path)

    def _replace_children_at(parent_path: tree_ops.Path, children: tuple[IRNode, ...]) -> IRNode:
        parent = tree_ops.resolve(body, parent_path) if parent_path else body
        if parent is None:
            return body
        rebuilt = IRNode(
            kind=parent.kind,
            label=parent.label,
            text=parent.text,
            attrs=dict(parent.attrs),
            children=children,
        )
        if not parent_path:
            return rebuilt
        return tree_ops.replace_at(body, parent_path, rebuilt)

    def _repeal_flat_part_span(full_path: tree_ops.Path, target_node: IRNode) -> IRNode:
        """Own repeal of a flat part marker plus its following section run."""
        if target_node.children:
            return body
        parent_path = tuple(full_path[:-1])
        parent = tree_ops.resolve(body, parent_path) if parent_path else body
        if parent is None:
            return body
        new_children: list[IRNode] = []
        in_repealed_span = False
        removed_sections: list[str] = []
        matched = False
        for child in parent.children:
            if (
                not matched
                and child.kind == target_node.kind
                and child.label == target_node.label
            ):
                matched = True
                in_repealed_span = True
                new_children.append(child)
                continue
            if in_repealed_span:
                if child.kind == IRNodeKind.SECTION:
                    if child.label:
                        removed_sections.append(child.label)
                    continue
                if child.kind == IRNodeKind.PART:
                    in_repealed_span = False
            new_children.append(child)
        if not removed_sections:
            return body
        _append_ee_replay_adjudication(
            adjudications_out,
            kind="ee_flat_part_repeal_span",
            message="Flat part repeal removed following section run until the next part marker.",
            op=op,
            detail={
                "part": target_node.label or "",
                "removed_sections": ",".join(removed_sections),
            },
        )
        return _replace_children_at(parent_path, tuple(new_children))

    # ── Global text_replace: empty path → apply to ALL text nodes ──────────
    if not path and action == "text_replace" and payload is not None:
        parsed_instructions = to_ee_parsed_instructions(
            [op],
            source_rule="estonia/grafter:_ee_apply_op",
        )
        parsed_instruction = parsed_instructions[0] if parsed_instructions else None
        parsed_rewrite = None
        if parsed_instruction is not None:
            parsed_rewrite = (
                parsed_instruction.rewrite_witness.rewrite
                if parsed_instruction.rewrite_witness is not None
                else parsed_instruction.rewrite
            )
        if parsed_rewrite is not None and parsed_rewrite.generic_minister_plural:
            excluded_paths = parsed_rewrite.exclude_paths or None
            return _ee_global_generic_minister_plural_replace(
                body,
                singular_text="valdkonna eest vastutav minister",
                plural_text=(
                    parsed_instruction.payload_text
                    if parsed_instruction is not None and parsed_instruction.payload_text is not None
                    else payload.text or ""
                ).replace("\x01", ""),
                old_titles=parsed_rewrite.old_titles,
                excluded_paths=excluded_paths,
            )
        if parsed_rewrite is None:
            return body
        rewrite_spec = EETextRewriteSpec(
            old_text=parsed_rewrite.old_surface,
            new_text=parsed_rewrite.new_surface,
            mode=parsed_rewrite.mode.value,
            case_inflected=parsed_rewrite.case_inflected,
            all_occurrences=bool(payload.attrs.get("all_occurrences")) if payload is not None else False,
            source_family=str(payload.attrs.get("source_family") or "") if payload is not None else "",
        )
        old = rewrite_spec.old_text
        if old:
            scope_chapters = parsed_rewrite.scope_chapters or None
            excluded_paths = parsed_rewrite.exclude_paths or None
            excluded_heading_paths = payload.attrs.get("exclude_heading_paths") if payload is not None else None
            if rewrite_spec.case_inflected:
                active_rewrite_spec = rewrite_spec

                def _walk_case_inflected(
                    node: IRNode,
                    current_chapter: str | None = None,
                    current_path: TreePath = (),
                ) -> IRNode:
                    chapter_label = current_chapter
                    if node.kind == IRNodeKind.CHAPTER:
                        chapter_label = node.label
                    node_path = current_path
                    if node.label is not None:
                        node_path = current_path + ((str(node.kind), node.label),)
                    if _ee_path_is_excluded(node_path, excluded_paths):
                        return node
                    skip_title = (
                        node.kind == IRNodeKind.SECTION
                        and (
                            bool(node.attrs.get("kehtetu"))
                            or _ee_heading_text_is_excluded(node_path, excluded_heading_paths, node)
                        )
                    )
                    in_scope = scope_chapters is None or _ee_chapter_in_scope(chapter_label, scope_chapters)
                    if node.text and not skip_title and in_scope:
                        new_text = _ee_apply_text_replace_spec(
                            node.text,
                            active_rewrite_spec,
                            capitalize_sentence_start=node.kind != IRNodeKind.ITEM,
                        )
                        if node.kind in {IRNodeKind.CHAPTER, IRNodeKind.DIVISION, IRNodeKind.SECTION}:
                            new_text = _ee_apply_heading_agreement_projection(new_text, active_rewrite_spec)
                    else:
                        new_text = node.text
                    new_children = [_walk_case_inflected(c, chapter_label, node_path) for c in node.children]
                    text_changed = new_text != node.text
                    children_changed = any(nc is not oc for nc, oc in zip(new_children, node.children, strict=True))
                    if not text_changed and not children_changed:
                        return node
                    return IRNode(
                        kind=node.kind,
                        label=node.label,
                        text=new_text or "",
                        attrs=dict(node.attrs),
                        children=tuple(new_children),
                    )

                return _walk_case_inflected(body)
            if rewrite_spec.source_family == _EE_NORMITEHNILINE_MARKUS_INSERT_AFTER_RULE:

                def _walk_normitehniline(
                    node: IRNode,
                    current_path: TreePath = (),
                ) -> IRNode:
                    node_path = current_path
                    if node.label is not None:
                        node_path = current_path + ((str(node.kind), node.label),)
                    if _ee_path_is_excluded(node_path, excluded_paths):
                        return node
                    if node.text:
                        new_text = _ee_apply_text_replace_spec(
                            node.text,
                            rewrite_spec,
                            capitalize_sentence_start=node.kind != IRNodeKind.ITEM,
                        )
                    else:
                        new_text = node.text
                    new_children = [_walk_normitehniline(c, node_path) for c in node.children]
                    text_changed = new_text != node.text
                    children_changed = any(nc is not oc for nc, oc in zip(new_children, node.children, strict=True))
                    if not text_changed and not children_changed:
                        return node
                    return IRNode(
                        kind=node.kind,
                        label=node.label,
                        text=new_text or "",
                        attrs=dict(node.attrs),
                        children=tuple(new_children),
                    )

                return _walk_normitehniline(body)
            if scope_chapters is not None or excluded_paths is not None:

                def _walk_scoped(
                    node: IRNode,
                    current_chapter: str | None = None,
                    current_path: TreePath = (),
                ) -> IRNode:
                    chapter_label = current_chapter
                    if node.kind == IRNodeKind.CHAPTER:
                        chapter_label = node.label
                    node_path = current_path
                    if node.label is not None:
                        node_path = current_path + ((str(node.kind), node.label),)
                    skip_title = (
                        node.kind == IRNodeKind.SECTION
                        and (
                            bool(node.attrs.get("kehtetu"))
                            or _ee_heading_text_is_excluded(node_path, excluded_heading_paths, node)
                        )
                    )
                    in_scope = _ee_chapter_in_scope(chapter_label, scope_chapters)
                    if scope_chapters is None:
                        in_scope = True
                    if _ee_path_is_excluded(node_path, excluded_paths):
                        return node
                    if node.text and not skip_title and in_scope:
                        replaced = _ee_apply_text_replace_spec(
                            node.text,
                            rewrite_spec,
                            capitalize_sentence_start=node.kind != IRNodeKind.ITEM,
                        )
                        if replaced is None:
                            replaced = node.text
                        if replaced != node.text:
                            replaced = re.sub(r"  +", " ", replaced)
                            replaced = re.sub(r" +([.,;:!?)])", r"\1", replaced)
                            replaced = re.sub(r",\s*,", ",", replaced)
                            new_text: str | None = replaced.strip()
                        else:
                            new_text = node.text
                    else:
                        new_text = node.text
                    new_children = [_walk_scoped(c, chapter_label, node_path) for c in node.children]
                    text_changed = new_text != node.text
                    children_changed = any(nc is not oc for nc, oc in zip(new_children, node.children, strict=True))
                    if not text_changed and not children_changed:
                        return node
                    return IRNode(
                        kind=node.kind,
                        label=node.label,
                        text=new_text or "",
                        attrs=dict(node.attrs),
                        children=tuple(new_children),
                    )

                return _walk_scoped(body)
            return _ee_global_text_replace_with_spec(
                body,
                rewrite_spec,
                excluded_paths=excluded_paths,
            )
        return body

    if not path and not special:
        return body  # statute-level or unresolved target — skip

    if action == "renumber":
        if not path or op.destination is None or not op.destination.path:
            return body
        old_heading = ""
        new_heading = ""
        allow_occupied_destination = False
        if op.payload is not None:
            old_heading = str(op.payload.attrs.get("old_heading", ""))
            new_heading = str(op.payload.attrs.get("new_heading", ""))
            allow_occupied_destination = bool(op.payload.attrs.get("allow_occupied_destination"))
        heading_source_node: IRNode | None = None
        heading_without_source: IRNode | None = None
        if old_heading:
            heading_source_node, heading_without_source = _ee_remove_full_path_by_heading(
                body,
                path,
                heading=old_heading,
            )
        full_path = _ee_resolve_full_path_by_heading(body, path, heading=old_heading) or _ee_resolve_full_path(body, path)
        if full_path is None and heading_source_node is None:
            return body
        source_node = heading_source_node or tree_ops.resolve(body, full_path or ())
        if source_node is None:
            return body

        dest_path = _address_to_path(op.destination)
        dest_full = _ee_resolve_full_path(body, dest_path)
        dest_parent = dest_full[:-1] if dest_full is not None else _ee_resolve_parent_path(body, dest_path)
        if dest_full is None and dest_parent is None:
            return body

        moved_node = IRNode(
            kind=source_node.kind,
            label=dest_path[-1][1],
            text=new_heading or source_node.text,
            attrs=dict(source_node.attrs),
            children=tuple(source_node.children),
        )
        without_source = heading_without_source or tree_ops.remove_at(body, full_path or ())
        if allow_occupied_destination and dest_full is not None:
            return tree_ops.insert_sorted(
                without_source,
                dest_parent or [],
                moved_node,
                sort_key_fn=ee_label_sort_key,
            )
        if dest_full is not None:
            return tree_ops.replace_at(without_source, dest_full, moved_node)
        return tree_ops.insert_sorted(
            without_source,
            dest_parent or [],
            moved_node,
            sort_key_fn=ee_label_sort_key,
        )

    # ── Heading rename (chapter or section) ─────────────────────────────────
    if special == "heading" and payload is not None:
        rewrite_spec = None
        if action == "text_replace":
            parsed_instructions = to_ee_parsed_instructions(
                [op],
                source_rule="estonia/grafter:_ee_apply_op",
            )
            parsed_instruction = parsed_instructions[0] if parsed_instructions else None
            parsed_rewrite = None
            if parsed_instruction is not None:
                parsed_rewrite = (
                    parsed_instruction.rewrite_witness.rewrite
                    if parsed_instruction.rewrite_witness is not None
                    else parsed_instruction.rewrite
                )
            if parsed_rewrite is not None:
                rewrite_spec = EETextRewriteSpec(
                    old_text=parsed_rewrite.old_surface,
                    new_text=parsed_rewrite.new_surface,
                    mode=parsed_rewrite.mode.value,
                    case_inflected=parsed_rewrite.case_inflected,
                )
        leaf_kind = path[-1][0] if path else ""
        if "chapter" in path_dict and "division" in path_dict and leaf_kind == "division":
            target_path: list[tuple[str, str]] = []
            if "part" in path_dict:
                target_path.append(("part", path_dict["part"]))
            target_path.append(("chapter", path_dict["chapter"]))
            target_path.append(("division", path_dict["division"]))
            div_path = _ee_resolve_full_path(body, tuple(target_path))
            if div_path is None:
                return body
            div_node = tree_ops.resolve(body, div_path)
            if div_node is None:
                return body
            if action == "text_replace":
                if rewrite_spec is None or not rewrite_spec.old_text:
                    return body
                new_title = _ee_apply_text_replace_spec(
                    div_node.text,
                    rewrite_spec,
                )
                if new_title is None:
                    new_title = div_node.text
            else:
                new_title = payload.text.replace("\x01", "").strip()
                new_title = re.sub(r"^\d[\d\s_]*[.]\s*jagu\s*", "", new_title).strip()
            new_div = IRNode(
                kind=div_node.kind,
                label=div_node.label,
                text=new_title,
                attrs=dict(div_node.attrs),
                children=tuple(div_node.children),
            )
            return tree_ops.replace_at(body, list(div_path), new_div)
        elif "chapter" in path_dict and leaf_kind == "chapter":
            target_path: list[tuple[str, str]] = []
            if "part" in path_dict:
                target_path.append(("part", path_dict["part"]))
            target_path.append(("chapter", path_dict["chapter"]))
            ch_path = _ee_resolve_full_path(body, tuple(target_path))
            if ch_path is None:
                return body
            ch_node = tree_ops.resolve(body, ch_path)
            if ch_node is None:
                return body
            if action == "text_replace":
                if rewrite_spec is None or not rewrite_spec.old_text:
                    return body
                new_title = _ee_apply_text_replace_spec(
                    ch_node.text,
                    rewrite_spec,
                )
                if new_title is None:
                    new_title = ch_node.text
            else:
                # Strip \x01 sentinel and leading "N. peatükk " prefix.
                # The oracle stores only peatykkPealkiri text (without the chapter
                # number); amendment payloads often include it as context.
                new_title = payload.text.replace("\x01", "").strip()
                new_title = re.sub(
                    r"^.*?\b\d[\d\s_]*[.]\s*peatükk\s*",
                    "",
                    new_title,
                    count=1,
                ).strip()
            new_ch = IRNode(
                kind=ch_node.kind,
                label=ch_node.label,
                text=new_title,
                attrs=dict(ch_node.attrs),
                children=tuple(ch_node.children),
            )
            return tree_ops.replace_at(body, list(ch_path), new_ch)
        elif any(kind == "section" for kind, _label in path):
            # Keep path order. A chapter prefix scopes the section; several
            # matches under that prefix are not permission to rename the earliest.
            sec_path, heading_resolution = _ee_resolve_ordered_heading_path(body, path)
            if heading_resolution == "ambiguous":
                _append_ee_replay_adjudication(
                    adjudications_out,
                    kind=_EE_REPLAY_FLAT_PATH_TARGET_AMBIGUOUS_RULE,
                    message=(
                        "EE replay refused a heading target: the section label is not "
                        "unique under the stated path, so the first match was not renamed."
                    ),
                    op=op,
                    detail={"action": action, "target": str(op.target)},
                )
                return body
            if heading_resolution == "invalid":
                _append_ee_replay_adjudication(
                    adjudications_out,
                    kind="ee_replay_target_not_found",
                    message="EE replay skipped heading operation: target kind or label is empty.",
                    op=op,
                    detail={"action": action, "target": str(op.target)},
                )
                return body
            if sec_path is None:
                return body
            sec_node = tree_ops.resolve(body, sec_path)
            if sec_node is None:
                return body
            if action == "text_replace":
                if rewrite_spec is None or not rewrite_spec.old_text:
                    return body
                new_title = _ee_apply_text_replace_spec(
                    sec_node.text,
                    rewrite_spec,
                )
                if new_title is None:
                    new_title = sec_node.text
            else:
                # Strip § N. prefix and \x01 sentinel from payload text
                new_title = re.sub(r"^§\s*\d[\d\s_]*\.\s*", "", payload.text.strip())
                new_title = new_title.replace("\x01", "").strip()
            new_sec = IRNode(
                kind=sec_node.kind,
                label=sec_node.label,
                text=new_title,
                attrs=dict(sec_node.attrs),
                children=tuple(sec_node.children),
            )
            return tree_ops.replace_at(body, sec_path, new_sec)
        else:
            _append_ee_replay_adjudication(
                adjudications_out,
                kind="ee_replay_unsupported_heading_target",
                message="EE replay skipped heading operation: target path has neither chapter nor section.",
                op=op,
                detail={"path": repr(path_dict)},
            )

    # ── Section-level and below — path must be non-empty ─────────────────────
    if not path:
        return body

    if action == "repeal":
        full_path = _ee_resolve_full_path(body, path)
        if full_path is not None:
            target_node = tree_ops.resolve(body, full_path)
            def _repealed_container_stub(node: IRNode) -> IRNode:
                stub_children: list[IRNode] = []
                for descendant in node.children:
                    if descendant.kind == IRNodeKind.SECTION:
                        stub_children.append(
                            IRNode(
                                kind=IRNodeKind.SECTION,
                                label=descendant.label,
                                text=descendant.text,
                                attrs={**dict(descendant.attrs), "kehtetu": True},
                                children=(),
                            )
                        )
                    elif descendant.kind in (
                        IRNodeKind.PART,
                        IRNodeKind.CHAPTER,
                        IRNodeKind.DIVISION,
                        IRNodeKind.SUBDIVISION,
                    ):
                        stub_children.append(_repealed_container_stub(descendant))
                return IRNode(
                    kind=node.kind,
                    label=node.label,
                    text=node.text,
                    attrs=dict(node.attrs),
                    children=tuple(stub_children),
                )

            if target_node is not None and target_node.kind == IRNodeKind.PART and not target_node.children:
                return _repeal_flat_part_span(tuple(full_path), target_node)
            if target_node is not None and target_node.kind == IRNodeKind.PART:
                return tree_ops.replace_at(body, full_path, _repealed_container_stub(target_node))
            if target_node is not None and target_node.kind == IRNodeKind.CHAPTER:
                # Chapter-level repeal: "N. peatükk tunnistatakse kehtetuks".
                # RT keeps chapter/division boundary headings as presentation
                # stubs.  Provision bodies under the repealed chapter become
                # empty kehtetu stubs, but container hierarchy remains visible
                # for tree-structured publication diffs.
                new_children = []
                for child in target_node.children:
                    if child.kind == IRNodeKind.SECTION:
                        new_children.append(
                            IRNode(
                                kind=IRNodeKind.SECTION,
                                label=child.label,
                                text=child.text,
                                attrs={**dict(child.attrs), "kehtetu": True},
                                children=(),
                            )
                        )
                    elif child.kind in (IRNodeKind.DIVISION, IRNodeKind.PART):
                        new_children.append(_repealed_container_stub(child))
                new_chapter = IRNode(
                    kind=IRNodeKind.CHAPTER,
                    label=target_node.label,
                    text=target_node.text,
                    attrs=dict(target_node.attrs),
                    children=tuple(new_children),
                )
                return tree_ops.replace_at(body, full_path, new_chapter)
            if target_node is not None and target_node.kind == IRNodeKind.SUBDIVISION:
                # Subdivision-level repeal: stub each child section, preserving
                # the subdivision heading surface (mirrors the division case).
                sections = [child for child in target_node.children if child.kind == IRNodeKind.SECTION]
                if not sections:
                    return body
                return tree_ops.replace_at(body, full_path, _repealed_container_stub(target_node))
            if target_node is not None and target_node.kind == IRNodeKind.DIVISION:
                # Division-level repeal: RT keeps the division heading and
                # preserves each child section as a bare kehtetu stub with its
                # title surface intact, but without subsection content.  Sections
                # may sit directly under the division or under subdivisions.
                sections = [child for child in target_node.children if child.kind == IRNodeKind.SECTION]
                subdivisions = [child for child in target_node.children if child.kind == IRNodeKind.SUBDIVISION]
                if not sections and not subdivisions:
                    return body
                new_children = [
                    IRNode(
                        kind=IRNodeKind.SECTION,
                        label=section.label,
                        text=section.text,
                        attrs={**dict(section.attrs), "kehtetu": True},
                        children=(),
                    )
                    if section.kind == IRNodeKind.SECTION
                    else _repealed_container_stub(section)
                    for section in target_node.children
                ]
                new_division = IRNode(
                    kind=IRNodeKind.DIVISION,
                    label=target_node.label,
                    text=target_node.text,
                    attrs=dict(target_node.attrs),
                    children=tuple(new_children),
                )
                return tree_ops.replace_at(body, full_path, new_division)
            if target_node is not None and target_node.kind == IRNodeKind.SECTION:
                parent_path = full_path[:-1]
                parent_node = tree_ops.resolve(body, parent_path) if parent_path else None
                if parent_node is not None:
                    from lawvm.estonia.ee_instruction_waist import read_op_section_selection_meta

                    selection_meta = read_op_section_selection_meta(op)
                    if (
                        selection_meta is not None
                        and selection_meta.plain_numeric_ranges
                    ):
                        implied_labels = _section_labels_implied_by_plain_range_repeal(
                            parent_node,
                            explicit_labels=selection_meta.explicit_labels,
                            plain_numeric_ranges=selection_meta.plain_numeric_ranges,
                        )
                        if len(implied_labels) > 1 and target_node.label in implied_labels:
                            new_children: list[IRNode] = []
                            for child in parent_node.children:
                                if child.kind == IRNodeKind.SECTION and child.label in implied_labels:
                                    new_children.append(
                                        IRNode(
                                            kind=IRNodeKind.SECTION,
                                            label=child.label,
                                            text="",
                                            attrs={"kehtetu": True},
                                            children=(),
                                        )
                                    )
                                else:
                                    new_children.append(child)
                            new_parent = IRNode(
                                kind=parent_node.kind,
                                label=parent_node.label,
                                text=parent_node.text,
                                attrs=dict(parent_node.attrs),
                                children=tuple(new_children),
                            )
                            return tree_ops.replace_at(body, parent_path, new_parent)
                if (
                    target_node.label is not None
                    and "_" in target_node.label
                    and parent_node is not None
                    and any(
                        sibling.kind == IRNodeKind.SECTION
                        and sibling.label == target_node.label.split("_", 1)[0]
                        and bool(sibling.attrs.get("kehtetu"))
                        for sibling in parent_node.children
                    )
                ):
                    return tree_ops.remove_at(body, full_path)
                # Estonian replay keeps repealed sections as empty-body stubs.
                # Title-surface differences on kehtetu stubs are handled in
                # EE comparison normalization, not replay semantics.
                placeholder = IRNode(
                    kind=IRNodeKind.SECTION,
                    label=target_node.label,
                    text="",
                    attrs={"kehtetu": True},
                    children=(),
                )
                return tree_ops.replace_at(body, full_path, placeholder)
            if target_node is not None and target_node.kind == IRNodeKind.SUBSECTION:
                # Estonian oracle also keeps repealed subsections as empty loige elements
                # (loigeNr preserved, sisuTekst absent).  Match that structure.
                parent_path = full_path[:-1]
                parent_node = tree_ops.resolve(body, parent_path) if parent_path else None
                if parent_node is not None:
                    from lawvm.estonia.ee_instruction_waist import read_op_subsection_selection_meta

                    selection_meta = read_op_subsection_selection_meta(op)
                    if selection_meta is not None and selection_meta.explicit_labels:
                        implied_labels_set: set[str] = {
                            label
                            for label in selection_meta.explicit_labels
                            if label
                        }
                        live_subsection_labels = [
                            child.label
                            for child in parent_node.children
                            if child.kind == IRNodeKind.SUBSECTION and child.label is not None
                        ]
                        for start, end in selection_meta.label_ranges:
                            if start not in live_subsection_labels or end not in live_subsection_labels:
                                continue
                            start_key = tree_ops.default_label_sort_key(start)
                            end_key = tree_ops.default_label_sort_key(end)
                            if start_key > end_key:
                                start_key, end_key = end_key, start_key
                            for label in live_subsection_labels:
                                label_key = tree_ops.default_label_sort_key(label)
                                if start_key <= label_key <= end_key:
                                    implied_labels_set.add(label)
                        for start, end in selection_meta.plain_numeric_ranges:
                            if not (str(start).isdigit() and str(end).isdigit()):
                                continue
                            start_key = tree_ops.default_label_sort_key(str(start))
                            end_key = tree_ops.default_label_sort_key(str(end))
                            if start_key > end_key:
                                start_key, end_key = end_key, start_key
                            for label in live_subsection_labels:
                                if label in implied_labels_set:
                                    continue
                                label_key = tree_ops.default_label_sort_key(label)
                                if start_key <= label_key <= end_key:
                                    implied_labels_set.add(label)
                        implied_labels = sorted(implied_labels_set, key=tree_ops.default_label_sort_key)
                    else:
                        implied_labels = []
                    if len(implied_labels) > 1 and target_node.label in implied_labels:
                        new_children: list[IRNode] = []
                        for child in parent_node.children:
                            if child.kind == IRNodeKind.SUBSECTION and child.label in implied_labels:
                                new_children.append(
                                    IRNode(
                                        kind=IRNodeKind.SUBSECTION,
                                        label=child.label,
                                        text="",
                                        attrs=dict(child.attrs),
                                        children=(),
                                    )
                                )
                            else:
                                new_children.append(child)
                        new_parent = IRNode(
                            kind=parent_node.kind,
                            label=parent_node.label,
                            text=parent_node.text,
                            attrs=dict(parent_node.attrs),
                            children=tuple(new_children),
                        )
                        return tree_ops.replace_at(body, parent_path, new_parent)
                placeholder = IRNode(
                    kind=IRNodeKind.SUBSECTION,
                    label=target_node.label,
                    text="",
                    children=(),
                )
                return tree_ops.replace_at(body, full_path, placeholder)
            if target_node is not None and target_node.kind == IRNodeKind.ITEM:
                parent_path = full_path[:-1]
                parent_node = tree_ops.resolve(body, parent_path) if parent_path else None
                if parent_node is not None:
                    remove_item_entirely = (
                        op.witness_rule_id == _EE_PLURAL_ITEM_REPLACE_MISSING_LABEL_REPEAL_RULE
                    )
                    target_index = next(
                        (
                            idx
                            for idx, child in enumerate(parent_node.children)
                            if child.kind == IRNodeKind.ITEM and child.label == target_node.label
                        ),
                        None,
                    )
                    if target_index is not None:
                        original_nonempty_indexes = [
                            idx
                            for idx, child in enumerate(parent_node.children)
                            if child.kind == IRNodeKind.ITEM and bool((child.text or "").strip())
                        ]
                        original_last_nonempty_index = (
                            original_nonempty_indexes[-1] if original_nonempty_indexes else None
                        )
                        had_trailing_empty_placeholders = original_last_nonempty_index is not None and any(
                            child.kind == IRNodeKind.ITEM and not bool((child.text or "").strip())
                            for child in parent_node.children[original_last_nonempty_index + 1 :]
                        )
                        new_children: list[IRNode] = []
                        for idx, child in enumerate(parent_node.children):
                            if idx == target_index:
                                if remove_item_entirely:
                                    continue
                                new_children.append(
                                    IRNode(
                                        kind=IRNodeKind.ITEM,
                                        label=child.label,
                                        text="",
                                        attrs=dict(child.attrs),
                                        children=(),
                                    )
                                )
                                continue
                            new_children.append(child)
                        new_parent = IRNode(
                            kind=parent_node.kind,
                            label=parent_node.label,
                            text=(
                                (parent_node.text or "").rstrip()[:-1] + "."
                                if (
                                    parent_node.kind == IRNodeKind.SUBSECTION
                                    and isinstance(parent_node.text, str)
                                    and parent_node.text.rstrip().endswith(":")
                                    and not any(
                                        child.kind == IRNodeKind.ITEM and bool((child.text or "").strip())
                                        for child in new_children
                                    )
                                )
                                else parent_node.text
                            ),
                            attrs=dict(parent_node.attrs),
                            children=tuple(
                                new_children
                                if (
                                    not remove_item_entirely
                                    and (
                                        _is_inserted_numbered_label(target_node.label)
                                        or (
                                            had_trailing_empty_placeholders
                                            and original_last_nonempty_index is not None
                                            and target_index < original_last_nonempty_index
                                        )
                                    )
                                )
                                else _normalize_item_list_terminals(new_children)
                            ),
                        )
                        return tree_ops.replace_at(body, parent_path, new_parent)
            # Items, subitems, etc.: remove entirely
            return tree_ops.remove_at(body, full_path)

    elif action == "replace":
        if payload is not None:
            full_path = _ee_resolve_full_path(body, path)
            if (
                full_path is None
                and path
                and path[-1][0] == "subsection"
                and payload.attrs.get("source_family")
                == _EE_PLURAL_SUBSECTION_REPLACE_EXTRA_PAYLOAD_LABEL_RULE
            ):
                parent_path = _ee_resolve_parent_path(body, path)
                if parent_path is not None:
                    raw_text = payload.text.replace("\x01", "")
                    raw_text = re.sub(r"^\(\d[\d\s_]*\)\s*", "", raw_text)
                    raw_text = _strip_rt_editorial_parentheticals(raw_text)
                    raw_text, item_children = _parse_subsection_item_payload(raw_text)
                    new_node = IRNode(
                        kind=IRNodeKind.SUBSECTION,
                        label=path[-1][1],
                        text=raw_text,
                        attrs=dict(payload.attrs),
                        children=tuple(item_children),
                    )
                    _append_ee_replay_adjudication(
                        adjudications_out,
                        kind=_EE_PLURAL_SUBSECTION_REPLACE_EXTRA_PAYLOAD_LABEL_RULE,
                        message=(
                            "EE replay inserted an extra labelled subsection carried by "
                            "a plural subsection replacement payload."
                        ),
                        op=op,
                        detail={
                            "target": str(op.target),
                            "source_family": _EE_PLURAL_SUBSECTION_REPLACE_EXTRA_PAYLOAD_LABEL_RULE,
                        },
                    )
                    return tree_ops.insert_sorted(
                        body,
                        parent_path,
                        new_node,
                        sort_key_fn=ee_label_sort_key,
                    )
            if full_path is None and path and path[-1][0] == "item":
                recovered_body = _ee_replace_inline_item_in_singleton_subsection(
                    body,
                    path,
                    payload,
                    op,
                    adjudications_out,
                    declared_recovery_paths_out=declared_recovery_paths_out,
                    declared_recovery_allowances_out=(
                        declared_recovery_allowances_out
                    ),
                )
                if recovered_body is not body:
                    return recovered_body
                recovered_path = _ee_resolve_section_item_unique_descendant_path(body, path)
                if recovered_path is not None:
                    full_path = recovered_path
                    _note_recovery_path(
                        recovered_path,
                        _EE_SECTION_ITEM_REPLACE_UNIQUE_DESCENDANT_RULE,
                    )
                    _append_ee_replay_adjudication(
                        adjudications_out,
                        kind=_EE_SECTION_ITEM_REPLACE_UNIQUE_DESCENDANT_RULE,
                        message=(
                            "EE replay resolved an explicit section/item replacement "
                            "to the unique descendant item with that label inside the section."
                        ),
                        op=op,
                        detail={
                            "source_target": str(op.target),
                            "recovered_target": "/".join(f"{kind}:{label}" for kind, label in recovered_path),
                        },
                    )
            if full_path is not None:
                target_node = tree_ops.resolve(body, full_path)
                if target_node is None:
                    # Duplicate container label (e.g. two 'division 6' blocks) causes
                    # resolve to fail even though find() returned a path.  Skip op.
                    return body
                if _ee_payload_is_narrower_than_container_replace(target_node.kind, payload.text):
                    _append_ee_replay_adjudication(
                        adjudications_out,
                        kind=_EE_OVERBROAD_CONTAINER_REPLACE_BLOCKED_RULE,
                        message=(
                            "EE replay blocked over-broad container replacement "
                            "whose payload names a narrower legal unit."
                        ),
                        op=op,
                        detail={
                            "target_kind": str(target_node.kind),
                            "target": str(op.target),
                            "payload_preview": payload.text.replace("\x01", "")[:160],
                        },
                    )
                    return body
                if target_node.kind == IRNodeKind.SECTION:
                    # Bounded X11 family: an explicit source-owned whole-section
                    # payload is elaborated once at the frontend waist and then
                    # consumed as a typed SECTION node.  All non-matching shapes
                    # deliberately fall through to the incumbent Estonia
                    # section/sparse lanes; the exact helper emits a blocking
                    # residual for its caller but never widens this branch.
                    exact_section_result = elaborate_ee_exact_section_replace(
                        op,
                        EEExactSectionBinding(
                            operation_target=op.target,
                            resolved_path=full_path,
                            target_node=target_node,
                        ),
                        parse_section_payload=_parse_section_payload,
                    )
                    exact_section_candidate = exact_section_result.value
                    if exact_section_candidate is not None:
                        return tree_ops.replace_at(
                            body,
                            full_path,
                            exact_section_candidate.payload,
                        )
                    lahter_label = str(payload.attrs.get("ee_replace_lahter_text") or "").strip()
                    if lahter_label:
                        new_section, changed = _ee_replace_lahter_text_in_section(
                            target_node,
                            lahter_label=lahter_label,
                            replacement_text=payload.text,
                        )
                        if not changed:
                            return body
                        return tree_ops.replace_at(body, full_path, new_section)
                    payload_meta = read_payload_rewrite_meta(payload)
                    if (
                        payload_meta.rewrite is not None
                        and payload_meta.rewrite.appendix_table_update
                        and payload_meta.rewrite_witness is None
                    ):
                        return body
                    typed_appendix_inputs_present = payload_meta.rewrite_witness is not None
                    if typed_appendix_inputs_present:
                        parsed_instructions = to_ee_parsed_instructions(
                            [op],
                            source_rule="estonia/grafter:_ee_apply_op",
                        )
                        parsed_instruction = parsed_instructions[0] if parsed_instructions else None
                        parsed_appendix = None
                        if parsed_instruction is not None:
                            parsed_appendix = (
                                parsed_instruction.rewrite_witness.rewrite
                                if parsed_instruction.rewrite_witness is not None
                                else parsed_instruction.rewrite
                            )
                        appendix_rewrite = (
                            parsed_appendix
                            if parsed_appendix is not None and parsed_appendix.appendix_table_update
                            else None
                        )
                        if appendix_rewrite is not None:
                            marker = appendix_rewrite.appendix_marker.strip()
                            row_labels = list(appendix_rewrite.appendix_table_categories)
                            replacement_text = appendix_rewrite.new_surface.replace("\x01", "")
                        elif payload_meta.rewrite is not None and payload_meta.rewrite.appendix_table_update:
                            marker = payload_meta.rewrite.appendix_marker.strip()
                            row_labels = list(payload_meta.rewrite.appendix_table_categories)
                            replacement_text = payload_meta.rewrite.new_surface.replace("\x01", "")
                        else:
                            marker = ""
                            row_labels = []
                            replacement_text = ""
                        if marker and row_labels:
                            children = list(target_node.children)
                            for idx, child in enumerate(children[:-1]):
                                if (
                                    child.kind == IRNodeKind.SUBSECTION
                                    and (child.text or "").strip() == marker
                                    and children[idx + 1].kind == IRNodeKind.SUBSECTION
                                ):
                                    body_child = children[idx + 1]
                                    replaced = _replace_appendix_table_rows(
                                        body_child.text,
                                        row_labels,
                                        replacement_text,
                                    )
                                    if replaced == body_child.text:
                                        return body
                                    children[idx + 1] = IRNode(
                                        kind=body_child.kind,
                                        label=body_child.label,
                                        text=replaced,
                                        attrs=dict(body_child.attrs),
                                        children=tuple(body_child.children),
                                    )
                                    new_sec = IRNode(
                                        kind=target_node.kind,
                                        label=target_node.label,
                                        text=target_node.text,
                                        attrs=dict(target_node.attrs),
                                        children=tuple(children),
                                    )
                                    return tree_ops.replace_at(body, full_path, new_sec)
                    elif payload_meta.rewrite is not None and payload_meta.rewrite.appendix_table_update:
                        return body
                if target_node.kind == IRNodeKind.CHAPTER:
                    new_node = _parse_chapter_payload(payload.text, target_node.label or "")
                    return tree_ops.replace_at(body, full_path, new_node)
                if target_node.kind == IRNodeKind.DIVISION:
                    new_node = _parse_division_payload(payload.text, target_node.label or "")
                    return tree_ops.replace_at(body, full_path, new_node)
                # For section-level replacements, parse the payload into
                # structured title + subsections to match oracle format.
                sibling_subsection_nodes: list[IRNode] = []
                if target_node.kind == IRNodeKind.SECTION:
                    note_text = _op_instruction_note_text(op)
                    from lawvm.estonia.ee_instruction_waist import (
                        read_sentence_target_meta,
                        read_subsection_text_scope_meta,
                    )

                    sentence_meta = read_sentence_target_meta(payload)
                    subsection_text_scope_meta = read_subsection_text_scope_meta(payload)
                    sentence_indexes = (
                        list(sentence_meta.sentence_indexes)
                        if sentence_meta is not None and sentence_meta.sentence_indexes
                        else _sentence_indexes_from_notes(note_text)
                    )
                    sentence_index = sentence_indexes[0] if sentence_indexes else None
                    if subsection_text_scope_meta is not None and subsection_text_scope_meta.intro_only:
                        replacement_text = _strip_rt_editorial_parentheticals(payload.text.replace("\x01", ""))
                        replacement_text = re.sub(r"^\(\d[\d\s_]*\)\s*", "", replacement_text).strip()
                        first_subsection = next(
                            (
                                child
                                for child in target_node.children
                                if child.kind == IRNodeKind.SUBSECTION and child.text
                            ),
                            None,
                        )
                        if first_subsection is not None:
                            new_children = [
                                IRNode(
                                    kind=child.kind,
                                    label=child.label,
                                    text=replacement_text,
                                    attrs=dict(child.attrs),
                                    children=tuple(child.children),
                                )
                                if child is first_subsection
                                else child
                                for child in target_node.children
                            ]
                            new_section = IRNode(
                                kind=target_node.kind,
                                label=target_node.label,
                                text=target_node.text,
                                attrs=dict(target_node.attrs),
                                children=tuple(new_children),
                            )
                            return tree_ops.replace_at(body, full_path, new_section)
                    if sentence_index is not None:
                        target_subsection = next(
                            (
                                child
                                for child in target_node.children
                                if child.kind == IRNodeKind.SUBSECTION and child.label == "1" and child.text
                            ),
                            None,
                        )
                        replacement_text = _strip_rt_editorial_parentheticals(payload.text.replace("\x01", ""))
                        if target_subsection is not None:
                            updated_text = _replace_sentence(
                                target_subsection.text,
                                replacement_text,
                                sentence_index,
                            )
                            new_children = [
                                IRNode(
                                    kind=child.kind,
                                    label=child.label,
                                    text=updated_text,
                                    attrs=dict(child.attrs),
                                    children=tuple(child.children),
                                )
                                if child.kind == IRNodeKind.SUBSECTION and child.label == target_subsection.label
                                else child
                                for child in target_node.children
                            ]
                            new_section = IRNode(
                                kind=target_node.kind,
                                label=target_node.label,
                                text=target_node.text,
                                attrs=dict(target_node.attrs),
                                children=tuple(new_children),
                            )
                            return tree_ops.replace_at(body, full_path, new_section)
                        if target_node.text:
                            new_section = IRNode(
                                kind=target_node.kind,
                                label=target_node.label,
                                text=_replace_sentence(target_node.text, replacement_text, sentence_index),
                                attrs=dict(target_node.attrs),
                                children=tuple(target_node.children),
                            )
                            return tree_ops.replace_at(body, full_path, new_section)
                    parsed = _parse_section_payload(payload.text, kind=IRNodeKind.SECTION)
                    # When the parsed payload has no title (starts with (1)
                    # directly), preserve the existing section's heading.
                    title = parsed.text if parsed.text else target_node.text
                    children = parsed.children
                    # Special case: payload has no § prefix and no (N) markers,
                    # producing a flat text node with no children.  If the
                    # parsed text is sentence-like (longer than a typical heading),
                    # treat it as the new subsection:1 body and preserve the
                    # existing section title.  This handles the Estonian pattern
                    # "paragrahvi N muudetakse ning sõnastatakse järgmiselt: „Body.""
                    # where the title was not included in the amendment payload.
                    if (
                        not parsed.children
                        and parsed.text
                        and not payload.text.lstrip().startswith("§")
                        and not re.match(r"^\(\d", payload.text.lstrip())
                        and "\x01" not in payload.text
                        and (
                            len(parsed.text) > 40
                            or re.search(r'\btekst\s+sõnastatakse\b', note_text, re.IGNORECASE)
                        )
                    ):
                        # Payload looks like body text, not a title.
                        # Wrap as subsection:1 and preserve existing title.
                        intro_text, item_children = _parse_subsection_item_payload(parsed.text)
                        title = target_node.text
                        children = [
                            IRNode(
                                kind=IRNodeKind.SUBSECTION,
                                label="1",
                                text=intro_text,
                                children=tuple(item_children),
                            )
                        ]
                    new_node = IRNode(
                        kind=target_node.kind,
                        label=target_node.label,
                        text=title,
                        children=tuple(children),
                    )
                else:
                    # For subsection/item-level replacements, the raw payload
                    # text often starts with "(N) " (the subsection number
                    # copied from the amendment text), e.g. "(1) Käesolev...".
                    # The oracle stores only the body text without that prefix.
                    # Strip it so the stored text matches the oracle.
                    # Also strip \x01 bold-boundary sentinel from heading-only
                    # bold blocks that leaked through parse_html_op_items.
                    raw_text = payload.text.replace("\x01", "")
                    inline_subsection_item_children: list[IRNode] = []
                    selected_item_payload_by_label = False
                    if (
                        target_node.kind == IRNodeKind.SUBSECTION
                        and bool(payload.attrs.get("ee_replace_subsection_intro_only"))
                    ):
                        raw_text = re.sub(r"^\(\d[\d\s_]*\)\s*", "", raw_text)
                        raw_text = _strip_rt_editorial_parentheticals(raw_text)
                        new_node = IRNode(
                            kind=target_node.kind,
                            label=target_node.label,
                            text=raw_text,
                            attrs=dict(target_node.attrs),
                            children=tuple(target_node.children),
                        )
                        return tree_ops.replace_at(body, full_path, new_node)
                    if target_node.kind == IRNodeKind.ITEM:
                        ignored_item_marker_rules: list[str] = []
                        _item_intro, item_payload_children = _parse_inline_item_children(
                            raw_text,
                            require_first_label_one=False,
                            ignored_marker_rules_out=ignored_item_marker_rules,
                        )
                        for ignored_item_marker_rule in sorted(set(ignored_item_marker_rules)):
                            _append_ee_replay_adjudication(
                                adjudications_out,
                                kind=ignored_item_marker_rule,
                                message=(
                                    "EE replay ignored an apparent item marker inside an open "
                                    "parenthetical while selecting labelled item payload."
                                ),
                                op=op,
                                detail={"source_target": str(op.target)},
                            )
                        matched_payload_item = next(
                            (
                                item_child
                                for item_child in item_payload_children
                                if item_child.kind == IRNodeKind.ITEM
                                and item_child.label == target_node.label
                            ),
                            None,
                        )
                        if matched_payload_item is not None and len(item_payload_children) > 1:
                            raw_text = matched_payload_item.text or ""
                            selected_item_payload_by_label = True
                            _append_ee_replay_adjudication(
                                adjudications_out,
                                kind=_EE_LABELLED_ITEM_REPLACEMENT_PAYLOAD_SELECTION_RULE,
                                message=(
                                    "EE replay selected the matching labelled item from a "
                                    "multi-item replacement payload."
                                ),
                                op=op,
                                detail={
                                    "source_target": str(op.target),
                                    "selected_item_label": target_node.label or "",
                                    "payload_item_labels": ",".join(
                                        child.label or "" for child in item_payload_children
                                    ),
                                },
                            )
                    # Combined "pealkiri ja lõige N muudetakse" — payload starts
                    # with "§ N. NewTitle (N) Body".  The op targets a subsection
                    # but the payload also contains a new section heading.
                    # Promote to a section-level replace: update the title
                    # and all subsections that appear in the payload.
                    explicit_item_terminal_from_payload = (
                        target_node.kind == IRNodeKind.ITEM
                        and raw_text.rstrip().endswith((".", ";"))
                    )
                    explicit_item_period_from_payload = (
                        target_node.kind == IRNodeKind.ITEM
                        and raw_text.rstrip().endswith(".")
                    )
                    if raw_text.lstrip().startswith("§") and target_node.kind == IRNodeKind.SUBSECTION:
                        parsed_sec = _parse_section_payload(raw_text, kind=IRNodeKind.SECTION)
                        # Locate the parent section in the tree
                        sec_path = full_path[:-1]  # drop the subsection step
                        if sec_path:
                            sec_node = tree_ops.resolve(body, sec_path)
                            if sec_node is not None and sec_node.kind == IRNodeKind.SECTION:
                                # Preserve existing subsections not covered by the
                                # payload (only those explicitly replaced are updated).
                                updated_labels = {c.label for c in parsed_sec.children}
                                kept_children = [c for c in sec_node.children if c.label not in updated_labels]
                                # Merge: payload children first (they carry new text),
                                # then kept originals — then re-sort by label numerically.
                                merged = list(parsed_sec.children) + kept_children

                                def _sort_key(c: IRNode) -> tuple[int, str]:
                                    lbl = c.label or ""
                                    m = re.match(r"(\d+)", lbl)
                                    return (int(m.group(1)) if m else 0, lbl)

                                merged.sort(key=_sort_key)
                                # Use the new title from the payload when present.
                                # Previously we required the new title to start with
                                # the same words as the old (extension guard), but that
                                # incorrectly blocked genuine renames like
                                # "Ametkondlikust välislepingust teatamine" →
                                # "Ametkondliku välislepingu registreerimine".
                                # Cross-statute contamination is already prevented by
                                # _title_matches_para filtering in parse_ee_amendment_ops.
                                new_title = parsed_sec.text if parsed_sec.text else sec_node.text
                                new_sec = IRNode(
                                    kind=sec_node.kind,
                                    label=sec_node.label,
                                    text=new_title,
                                    attrs=dict(sec_node.attrs),
                                    children=tuple(merged),
                                )
                                return tree_ops.replace_at(body, sec_path, new_sec)
                        # Fallback: just extract the target subsection's body text
                        tgt_label = target_node.label
                        matched = next(
                            (c for c in parsed_sec.children if c.label == tgt_label),
                            None,
                        )
                        raw_text = (
                            matched.text
                            if matched is not None
                            else re.sub(
                                r"^\(\d[\d\s_]*\)\s*", "", re.sub(r"^§\s*\d+\.[^§]*?(?=\()", "", raw_text).strip()
                            )
                        )
                    else:
                        if target_node.kind == IRNodeKind.SUBSECTION:
                            inline_subsections = _parse_inline_subsection_payload_nodes(raw_text)
                            if inline_subsections:
                                matched_subsection = next(
                                    (node for node in inline_subsections if node.label == target_node.label),
                                    None,
                                )
                                if matched_subsection is not None:
                                    raw_text = matched_subsection.text or ""
                                    inline_subsection_item_children = list(matched_subsection.children)
                                    sibling_subsection_nodes = [
                                        node for node in inline_subsections if node.label != target_node.label
                                    ]
                                else:
                                    raw_text = _extract_subsection_text(raw_text, target_node.label or "")
                            else:
                                raw_text = _extract_subsection_text(raw_text, target_node.label or "")
                            # When payload contains multiple subsection markers
                            # "(1) ... (2) ... (3) ..." (e.g. from "lõiked 1–3
                            # muudetakse"), use _extract_subsection_text to select
                            # only the text for this subsection label.
                        else:
                            # Strip subsection prefix "(N) "
                            raw_text = re.sub(r"^\(\d[\d\s_]*\)\s*", "", raw_text)
                        if target_node.kind == IRNodeKind.ITEM:
                            # Item payloads often include "N) " or "N N ) " prefix
                            # (regular items: "1) tekst"; superscript items: "4 1 ) tekst").
                            # Strip it: the label already encodes N.
                            raw_text = re.sub(r"^\d[\d\s]*\)\s*", "", raw_text)
                    raw_text = _strip_rt_editorial_parentheticals(raw_text)
                    note_text = _op_instruction_note_text(op)
                    from lawvm.estonia.ee_instruction_waist import read_sentence_target_meta

                    sentence_meta = read_sentence_target_meta(payload)
                    sentence_indexes = (
                        list(sentence_meta.sentence_indexes)
                        if sentence_meta is not None and sentence_meta.sentence_indexes
                        else _sentence_indexes_from_notes(note_text)
                    )
                    sentence_index = sentence_indexes[0] if sentence_indexes else None
                    # "sissejuhatav lauseosa muudetakse" — payload replaces only
                    # the introductory sentence of a subsection; items are
                    # unchanged.  Detect: target is a subsection with children
                    # and the payload text contains no item markers ("N) ").
                    # In that case preserve the original children.
                    parsed_item_children: list[IRNode] = []
                    if target_node.kind == IRNodeKind.SUBSECTION:
                        if inline_subsection_item_children:
                            parsed_item_children = inline_subsection_item_children
                        else:
                            raw_text, parsed_item_children = _parse_subsection_item_payload(raw_text)
                    if parsed_item_children:
                        preserved_children = parsed_item_children
                    elif (
                        target_node.kind == IRNodeKind.SUBSECTION
                        and target_node.children
                        and not re.search(r"\b\d+\)\s", raw_text)
                        and (raw_text.rstrip().endswith(":") or sentence_index is not None)
                    ):
                        preserved_children = list(target_node.children)
                    else:
                        preserved_children = []
                    if target_node.kind in (IRNodeKind.SUBSECTION, IRNodeKind.ITEM) and target_node.text:
                        if sentence_indexes and not raw_text:
                            updated_text = target_node.text
                            for idx in sorted(sentence_indexes, reverse=True):
                                updated_text = _replace_sentence(updated_text, "", idx)
                            raw_text = updated_text
                        elif sentence_index is not None and target_node.kind in (IRNodeKind.SUBSECTION, IRNodeKind.ITEM):
                            if (
                                payload.attrs.get("source_family")
                                == _EE_MIXED_SENTENCE_REPLACE_INSERT_SAME_TARGET_RULE
                                and raw_text
                                and not raw_text.rstrip().endswith((".", ";", ":", "!", "?"))
                            ):
                                raw_text = f"{raw_text.rstrip()}."
                            if len(sentence_indexes) > 1:
                                raw_text = _replace_sentence_span(target_node.text, raw_text, sentence_indexes)
                            else:
                                raw_text = _replace_sentence(target_node.text, raw_text, sentence_index)
                        elif (
                            target_node.kind == IRNodeKind.SUBSECTION
                            and payload.attrs.get("source_family") == _EE_SUBSECTION_TABLE_ONLY_REPLACE_RULE
                        ):
                            preserved_raw_text = _ee_preserve_subsection_table_intro(target_node.text, raw_text)
                            if preserved_raw_text != raw_text:
                                _append_ee_replay_adjudication(
                                    adjudications_out,
                                    kind=_EE_SUBSECTION_TABLE_ONLY_REPLACE_RULE,
                                    message=(
                                        "EE replay preserved existing subsection intro because the "
                                        "source targets only the subsection table."
                                    ),
                                    op=op,
                                    detail={
                                        "target": str(op.target),
                                        "intro_preview": target_node.text[:120],
                                    },
                                )
                                raw_text = preserved_raw_text
                    elif target_node.kind == IRNodeKind.SECTION and sentence_indexes and not raw_text:
                        subsection_one = next(
                            (
                                child
                                for child in target_node.children
                                if child.kind == IRNodeKind.SUBSECTION and child.label == "1" and child.text
                            ),
                            None,
                        )
                        if subsection_one is not None:
                            updated_sub_text = subsection_one.text
                            for idx in sorted(sentence_indexes, reverse=True):
                                updated_sub_text = _replace_sentence(updated_sub_text, "", idx)
                            updated_children = tuple(
                                IRNode(
                                    kind=child.kind,
                                    label=child.label,
                                    text=updated_sub_text,
                                    attrs=dict(child.attrs),
                                    children=tuple(child.children),
                                )
                                if child.kind == IRNodeKind.SUBSECTION and child.label == "1"
                                else child
                                for child in target_node.children
                            )
                            new_target = IRNode(
                                kind=target_node.kind,
                                label=target_node.label,
                                text=target_node.text,
                                attrs=dict(target_node.attrs),
                                children=updated_children,
                            )
                            return tree_ops.replace_at(body, full_path, new_target)
                    new_node = IRNode(
                        kind=target_node.kind,
                        label=target_node.label,
                        text=raw_text,
                        attrs=(
                            {
                                **dict(target_node.attrs),
                                "source_family": (
                                    _EE_LABELLED_ITEM_REPLACEMENT_PAYLOAD_SELECTION_RULE
                                    if selected_item_payload_by_label
                                    else _EE_EXPLICIT_ITEM_REPLACEMENT_TERMINAL_RULE
                                ),
                            }
                            if explicit_item_terminal_from_payload or selected_item_payload_by_label
                            else dict(target_node.attrs)
                        ),
                        children=tuple(preserved_children),
                    )
                    if target_node.kind == IRNodeKind.ITEM and not explicit_item_period_from_payload:
                        parent_path = full_path[:-1]
                        parent_node = tree_ops.resolve(body, parent_path) if parent_path else None
                        if parent_node is not None:
                            target_index = next(
                                idx
                                for idx, child in enumerate(parent_node.children)
                                if child.kind == IRNodeKind.ITEM and child.label == target_node.label
                            )
                            terminal = _item_terminal_for_position(list(parent_node.children), target_index)
                            new_node = IRNode(
                                kind=new_node.kind,
                                label=new_node.label,
                                text=_rewrite_item_terminal(new_node.text, terminal),
                                attrs=dict(new_node.attrs),
                                children=tuple(new_node.children),
                            )
                updated_body = tree_ops.replace_at(body, full_path, new_node)
                if target_node.kind == IRNodeKind.SUBSECTION and sibling_subsection_nodes:
                    parent_path = full_path[:-1]
                    for sibling in sibling_subsection_nodes:
                        sibling_path = parent_path + ((str(sibling.kind), sibling.label or ""),)
                        sibling_full_path = _ee_resolve_full_path(updated_body, sibling_path)
                        if sibling_full_path is not None:
                            updated_body = tree_ops.replace_at(updated_body, sibling_full_path, sibling)
                        else:
                            updated_body = tree_ops.insert_sorted(
                                updated_body,
                                parent_path,
                                sibling,
                                sort_key_fn=ee_label_sort_key,
                            )
                if target_node.kind == IRNodeKind.ITEM:
                    updated_body = _ee_remove_omitted_inserted_item_labels_from_replace_range(
                        updated_body,
                        full_path[:-1],
                        payload,
                        op,
                        adjudications_out,
                    )
                return updated_body

    elif action == "insert":
        if payload is not None:
            kind, label = path[-1]
            # ``tree_ops.Path`` carries string address components. Keep this
            # dispatch value as a string; a typing cast cannot turn it into an
            # enum at runtime and would hide a representation-boundary bug.
            # For whole-chapter inserts, parse the full chapter content into a
            # chapter IRNode with structured section children.
            if kind == "part":
                # "seadust täiendatakse III 1. osaga järgmises sõnastuses: „III 1. osa Title § N ..."
                # The oracle stores parts as childless title markers at body level, with their
                # sections also at body level (not nested inside the part). The peg emits
                # separate section-insert ops for each § in the part payload.
                # Here we insert just the title-only part node.
                part_title = payload.text.strip()
                new_node = IRNode(kind=IRNodeKind.PART, label=label, text=part_title)
                parent_path = _ee_resolve_parent_path(body, path)
                if parent_path is not None:
                    return tree_ops.insert_sorted(
                        body,
                        parent_path,
                        new_node,
                        sort_key_fn=ee_label_sort_key,
                    )
                return body
            elif kind == "chapter":
                new_node = _parse_chapter_payload(payload.text, label)
                insert_after_section = str(payload.attrs.get("insert_after_section", "")).strip()
                if insert_after_section:
                    anchor_full_path = _ee_resolve_full_path(body, (("section", insert_after_section),))
                    if anchor_full_path is not None and len(anchor_full_path) >= 2:
                        source_parent_path = anchor_full_path[:-1]
                        source_parent = tree_ops.resolve(body, source_parent_path)
                        if source_parent is not None and source_parent.kind in (
                            IRNodeKind.CHAPTER,
                            IRNodeKind.PART,
                            IRNodeKind.DIVISION,
                            IRNodeKind.BODY,
                        ):
                            retained_children: list[IRNode] = []
                            moved_children: list[IRNode] = []
                            after_anchor = False
                            for child in source_parent.children:
                                if after_anchor and child.kind == IRNodeKind.SECTION:
                                    moved_children.append(child)
                                    continue
                                retained_children.append(child)
                                if child.kind == IRNodeKind.SECTION and child.label == insert_after_section:
                                    after_anchor = True
                            if moved_children:
                                updated_parent = replace(
                                    source_parent,
                                    children=tuple(retained_children),
                                )
                                body = tree_ops.replace_at(body, source_parent_path, updated_parent)
                                new_node = replace(
                                    new_node,
                                    children=tuple((*new_node.children, *moved_children)),
                                    attrs={
                                        **dict(new_node.attrs),
                                        "migration_rule": "ee_chapter_heading_insert_after_section",
                                        "moved_after_section": insert_after_section,
                                    },
                                )
                parent_path = _ee_resolve_parent_path(body, path)
                if parent_path is not None:
                    return tree_ops.insert_sorted(
                        body,
                        parent_path,
                        new_node,
                        sort_key_fn=ee_label_sort_key,
                    )
                return body
            # For whole-division inserts (e.g. "3. peatükki täiendatakse 2. jaoga"),
            # parse the quoted content into a division IRNode with section children
            # and insert it into the parent chapter.
            elif kind == "division":
                # Parse section blocks from the division content
                sects = _parse_section_blocks(payload.text)
                # Extract division title: text of "N. jagu Title" before first §
                m_div_title = re.search(r"\b\d[\d\s]*[.]\s*jagu\s+(.*?)(?=§\s*\d|$)", payload.text, re.DOTALL)
                div_title = m_div_title.group(1).strip() if m_div_title else ""
                new_node = IRNode(kind=IRNodeKind.DIVISION, label=label, text=div_title, children=tuple(sects))
                parent_path = _ee_resolve_parent_path(body, path)
                if parent_path is not None:
                    parent_node = tree_ops.resolve(body, parent_path)
                    # "seaduse N. peatüki tekst loetakse 1. jaoks ..." reclassifies
                    # the chapter's existing flat sections under division 1 and sets
                    # the new division heading. Treat division 1 insert as that wrap.
                    if label == "1":
                        if (
                            parent_node is not None
                            and all(ch.kind == IRNodeKind.SECTION for ch in parent_node.children)
                            and parent_node.children
                        ):
                            div1 = IRNode(
                                kind=IRNodeKind.DIVISION,
                                label="1",
                                text=div_title,
                                children=tuple(parent_node.children),
                            )
                            new_parent = IRNode(
                                kind=parent_node.kind,
                                label=parent_node.label,
                                text=parent_node.text,
                                attrs=dict(parent_node.attrs),
                                children=(div1,),
                            )
                            return tree_ops.replace_at(body, parent_path, new_parent)
                    # If inserting division N>1 into a chapter whose children
                    # are all flat sections (no existing divisions), wrap those
                    # flat sections into division:1 first.  This handles the
                    # pattern where an amendment adds "2. jagu" and the oracle
                    # implicitly reorganizes the existing sections into "1. jagu".
                    int_label = _try_parse_int(label)
                    if int_label is not None and int_label > 1:
                        if (
                            parent_node is not None
                            and all(ch.kind == IRNodeKind.SECTION for ch in parent_node.children)
                            and parent_node.children
                        ):
                            div1 = IRNode(
                                kind=IRNodeKind.DIVISION,
                                label="1",
                                text="",
                                children=tuple(parent_node.children),
                            )
                            new_parent = IRNode(
                                kind=parent_node.kind,
                                label=parent_node.label,
                                text=parent_node.text,
                                attrs=dict(parent_node.attrs),
                                children=(div1,),
                            )
                            body = tree_ops.replace_at(body, parent_path, new_parent)
                        else:
                            body = _ee_relabel_duplicate_division_suffix_before_insert(
                                body,
                                parent_path,
                                insert_label=label,
                                op=op,
                                adjudications_out=adjudications_out,
                            )
                    return tree_ops.insert_sorted(
                        body,
                        parent_path,
                        new_node,
                        sort_key_fn=ee_label_sort_key,
                    )
                return body
            # For section-level inserts, parse payload into structured form.
            # When multiple sections share the same payload (e.g., §-dega 15 3 –15 5
            # all get the full "§ 15 3 . ... § 15 4 . ... § 15 5 . ..." blob),
            # extract only the block for *this* section label.
            elif kind == "section":
                full_path = _ee_resolve_full_path(body, path)
                target_node = tree_ops.resolve(body, full_path) if full_path is not None else None
                note_text = _op_instruction_note_text(op)
                sentence_indexes = _op_sentence_indexes(payload, note_text)
                if full_path is not None and target_node is not None and sentence_indexes:
                    from lawvm.estonia.ee_instruction_waist import read_sentence_target_meta

                    sentence_meta = read_sentence_target_meta(payload)
                    sentence_mode = sentence_meta.mode if sentence_meta is not None else ""
                    inserted_text = _strip_rt_editorial_parentheticals(payload.text.replace("\x01", ""))
                    target_subsection = next(
                        (
                            child
                            for child in target_node.children
                            if child.kind == IRNodeKind.SUBSECTION and child.label == "1" and child.text
                        ),
                        None,
                    )
                    if target_subsection is not None and inserted_text:
                        updated_text = target_subsection.text
                        for sentence_index in sentence_indexes:
                            if (
                                sentence_mode == "insert_after"
                                or (
                                    not sentence_mode
                                    and re.search(r"\bpärast\b.*\blausega\b", note_text)
                                )
                            ):
                                updated_text = _insert_sentence_after(
                                    updated_text,
                                    inserted_text,
                                    sentence_index,
                                )
                            else:
                                updated_text = _insert_sentence_before(
                                    updated_text,
                                    inserted_text,
                                    sentence_index,
                                )
                        new_children = [
                            IRNode(
                                kind=child.kind,
                                label=child.label,
                                text=updated_text,
                                attrs=dict(child.attrs),
                                children=tuple(child.children),
                            )
                            if child.kind == IRNodeKind.SUBSECTION and child.label == target_subsection.label
                            else child
                            for child in target_node.children
                        ]
                        new_section = IRNode(
                            kind=target_node.kind,
                            label=target_node.label,
                            text=target_node.text,
                            attrs=dict(target_node.attrs),
                            children=tuple(new_children),
                        )
                        return tree_ops.replace_at(body, full_path, new_section)
                    if target_node.text and inserted_text:
                        updated_text = target_node.text
                        for sentence_index in sentence_indexes:
                            if (
                                sentence_mode == "insert_after"
                                or (
                                    not sentence_mode
                                    and re.search(r"\bpärast\b.*\blausega\b", note_text)
                                )
                            ):
                                updated_text = _insert_sentence_after(
                                    updated_text,
                                    inserted_text,
                                    sentence_index,
                                )
                            else:
                                updated_text = _insert_sentence_before(
                                    updated_text,
                                    inserted_text,
                                    sentence_index,
                                )
                        new_section = IRNode(
                            kind=target_node.kind,
                            label=target_node.label,
                            text=updated_text,
                            attrs=dict(target_node.attrs),
                            children=tuple(target_node.children),
                        )
                        return tree_ops.replace_at(body, full_path, new_section)
                if re.search(r"§\s*\d[\d\s]*[.\x01]", payload.text):
                    # Multi-section payload: split by § boundaries and find our label
                    all_sects = _parse_section_blocks(payload.text)
                    matched_sect = next((s for s in all_sects if s.label == label), None)
                    if matched_sect is not None:
                        parsed_text = matched_sect.text
                        parsed_children = matched_sect.children
                    else:
                        # Fallback to full payload parse (single-section case)
                        parsed = _parse_section_payload(payload.text, kind=IRNodeKind.SECTION)
                        parsed_text = parsed.text
                        parsed_children = parsed.children
                else:
                    parsed = _parse_section_payload(payload.text, kind=IRNodeKind.SECTION)
                    parsed_text = parsed.text
                    parsed_children = parsed.children
                new_node = IRNode(kind=IRNodeKind.SECTION, label=label, text=parsed_text, children=tuple(parsed_children))
                if target_node is not None and _ee_insert_matches_existing_node(target_node, new_node):
                    return body
            else:
                # Strip (N) prefix and \x01 sentinel from non-section inserts.
                # When the payload contains multiple subsection markers "(N)"
                # (e.g. lõigetega N ja M gives both ops the same full payload),
                # extract only the text belonging to *this* subsection label.
                raw_ins = payload.text.replace("\x01", "")
                if kind == "subsection":
                    parent_path = _ee_resolve_parent_path(body, path)
                    parent_node = tree_ops.resolve(body, parent_path) if parent_path is not None else None
                    insert_label = (
                        _adjust_insert_subsection_label_for_repealed_ranges(parent_node, label)
                        if parent_node is not None
                        else label
                    )
                    raw_ins = _extract_subsection_text(raw_ins, label)
                    raw_ins = _strip_rt_editorial_parentheticals(raw_ins)
                    intro_text_ins, item_children_ins = _parse_subsection_item_payload(
                        raw_ins,
                        require_first_label_one=False,
                    )
                    new_node = IRNode(
                        kind=IRNodeKind.SUBSECTION,
                        label=insert_label,
                        text=intro_text_ins,
                        children=tuple(item_children_ins),
                    )
                else:
                    raw_ins = re.sub(r"^\(\d[\d\s_]*\)\s*", "", raw_ins)
                    if kind == "item":
                        # Strip item-label prefix "N) " or "N N ) " (superscript items)
                        raw_ins = re.sub(r"^\d[\d\s]*\)\s*", "", raw_ins)
                    raw_ins = _strip_rt_editorial_parentheticals(raw_ins)
                    new_node = IRNode(
                        kind=IRNodeKind.ITEM,
                        label=label,
                        text=raw_ins,
                        attrs=dict(payload.attrs),
                    )
                from lawvm.estonia.ee_instruction_waist import read_sentence_target_meta

                leading_punct_sentence_meta = read_sentence_target_meta(payload)
                if (
                    raw_ins
                    and re.match(r"^[,;:.)]", raw_ins)
                    and not (
                        leading_punct_sentence_meta is not None
                        and leading_punct_sentence_meta.mode == "append_sentence_part"
                    )
                ):
                    full_path = _ee_resolve_full_path(body, path)
                    target_node = tree_ops.resolve(body, full_path) if full_path is not None else None
                    if full_path is not None and target_node is not None:
                        if raw_ins.strip() and raw_ins.strip() in (target_node.text or ""):
                            return body
                        base_text = target_node.text.rstrip()
                        if base_text.endswith("."):
                            base_text = base_text[:-1].rstrip()
                            appended = f"{base_text}{raw_ins}."
                        else:
                            appended = f"{base_text}{raw_ins}"
                        new_target = IRNode(
                            kind=target_node.kind,
                            label=target_node.label,
                            text=appended,
                            attrs=dict(target_node.attrs),
                            children=tuple(target_node.children),
                        )
                        return tree_ops.replace_at(body, full_path, new_target)
                if kind == "item":
                    full_path = _ee_resolve_full_path(body, path)
                    target_node = tree_ops.resolve(body, full_path) if full_path is not None else None
                    if full_path is not None and target_node is not None and raw_ins:
                        if _ee_insert_matches_existing_node(target_node, new_node):
                            return body
                        sentence_meta = read_sentence_target_meta(payload)
                        base_text = (target_node.text or "").rstrip()
                        if base_text:
                            if sentence_meta is not None and sentence_meta.mode == "prepend_item":
                                prepended = f"{raw_ins.strip()} {base_text.lstrip()}".strip()
                                new_target = IRNode(
                                    kind=target_node.kind,
                                    label=target_node.label,
                                    text=prepended,
                                    attrs=dict(target_node.attrs),
                                    children=tuple(target_node.children),
                                )
                                return tree_ops.replace_at(body, full_path, new_target)
                            if sentence_meta is not None and sentence_meta.mode == "append_sentence_part":
                                appended = _append_sentence_part(base_text, raw_ins)
                                new_target = IRNode(
                                    kind=target_node.kind,
                                    label=target_node.label,
                                    text=appended,
                                    attrs=dict(target_node.attrs),
                                    children=tuple(target_node.children),
                                )
                                return tree_ops.replace_at(body, full_path, new_target)
                            terminal = ";"
                            if base_text.endswith(";"):
                                base_text = base_text[:-1].rstrip()
                                if base_text and not base_text.endswith("."):
                                    base_text = f"{base_text}."
                            else:
                                if not base_text.endswith("."):
                                    terminal = ""
                                else:
                                    terminal = "."
                            appended = f"{base_text} {raw_ins.lstrip()}".strip()
                            if terminal == ";" and appended.endswith("."):
                                appended = appended[:-1] + ";"
                            elif terminal == ";" and not appended.endswith(";"):
                                appended = appended + ";"
                            new_target = IRNode(
                                kind=target_node.kind,
                                label=target_node.label,
                                text=appended,
                                attrs=dict(target_node.attrs),
                                children=tuple(target_node.children),
                            )
                            return tree_ops.replace_at(body, full_path, new_target)
                if kind == "subsection":
                    full_path = _ee_resolve_full_path(body, path)
                    target_node = tree_ops.resolve(body, full_path) if full_path is not None else None
                    if full_path is not None and target_node is not None and raw_ins:
                        if _ee_insert_matches_existing_node(target_node, new_node):
                            return body
                        note_text = _op_instruction_note_text(op)
                        sentence_meta = read_sentence_target_meta(payload)
                        sentence_index = (
                            sentence_meta.sentence_indexes[0]
                            if sentence_meta is not None and sentence_meta.sentence_indexes
                            else _sentence_index_from_notes(note_text)
                        )
                        sentence_mode = sentence_meta.mode if sentence_meta is not None else ""
                        if sentence_mode == "append_sentence_part" and target_node.text:
                            inserted_text = _strip_rt_editorial_parentheticals(raw_ins)
                            updated_text = _append_sentence_part(target_node.text, inserted_text)
                            new_target = IRNode(
                                kind=target_node.kind,
                                label=target_node.label,
                                text=updated_text,
                                attrs=dict(target_node.attrs),
                                children=tuple(target_node.children),
                            )
                            return tree_ops.replace_at(body, full_path, new_target)
                        if (
                            sentence_index is not None
                            and (
                                sentence_mode == "insert_before"
                                or (
                                    not sentence_mode
                                    and "loetakse teiseks lauseks" in note_text
                                    and "esimese lausega" in note_text
                                )
                            )
                            and target_node.text
                        ):
                            inserted_text = _strip_rt_editorial_parentheticals(raw_ins)
                            updated_text = _insert_sentence_before(
                                target_node.text,
                                inserted_text,
                                sentence_index,
                            )
                            new_target = IRNode(
                                kind=target_node.kind,
                                label=target_node.label,
                                text=updated_text,
                                attrs=dict(target_node.attrs),
                                children=tuple(target_node.children),
                            )
                            return tree_ops.replace_at(body, full_path, new_target)
                        if (
                            sentence_index is not None
                            and (
                                sentence_mode == "insert_after"
                                or (
                                    not sentence_mode
                                    and re.search(r"\bpärast\b.*\blausega\b", note_text)
                                )
                            )
                            and target_node.text
                        ):
                            inserted_text = _strip_rt_editorial_parentheticals(raw_ins)
                            updated_text = _insert_sentence_after(
                                target_node.text,
                                inserted_text,
                                sentence_index,
                            )
                            new_target = IRNode(
                                kind=target_node.kind,
                                label=target_node.label,
                                text=updated_text,
                                attrs=dict(target_node.attrs),
                                children=tuple(target_node.children),
                            )
                            return tree_ops.replace_at(body, full_path, new_target)
                        parent_path = _ee_resolve_parent_path(body, path)
                        parent_node = tree_ops.resolve(body, parent_path) if parent_path is not None else None
                        target_num = _try_parse_int(label)
                        has_later_numeric_subsections = bool(
                            parent_node is not None
                            and any(
                                child.kind == IRNodeKind.SUBSECTION
                                and child.label != label
                                and (child_num := _try_parse_int(child.label or "")) is not None
                                and target_num is not None
                                and child_num >= target_num
                                for child in parent_node.children
                            )
                        )
                        if (
                            target_num is not None
                            and parent_path is not None
                            and parent_node is not None
                            and has_later_numeric_subsections
                            and (target_node.text or "").strip().startswith("Lisa ")
                        ):
                            shifted_parent = _shift_numbered_subsections(parent_node, label)
                            body = tree_ops.replace_at(body, parent_path, shifted_parent)
                            return tree_ops.insert_sorted(
                                body, parent_path, new_node, sort_key_fn=ee_label_sort_key
                            )
                        if new_node.children:
                            merged_children = list(target_node.children)
                            for child in new_node.children:
                                if not any(
                                    existing.kind == child.kind and existing.label == child.label
                                    for existing in merged_children
                                ):
                                    merged_children.append(child)
                            merged_children.sort(
                                key=lambda child: (
                                    ee_label_sort_key(child.label),
                                    child.kind,
                                )
                            )
                            if not _node_has_html_table_items(target_node):
                                merged_children = _normalize_item_list_terminals(merged_children)
                            updated_text = target_node.text
                            if new_node.text:
                                updated_text = (
                                    f"{target_node.text.rstrip()} {new_node.text.lstrip()}".strip()
                                    if target_node.text
                                    else new_node.text.strip()
                                )
                            new_target = IRNode(
                                kind=target_node.kind,
                                label=target_node.label,
                                text=updated_text,
                                attrs=dict(target_node.attrs),
                                children=tuple(merged_children),
                            )
                            return tree_ops.replace_at(body, full_path, new_target)
                        if target_node.text:
                            appended = f"{target_node.text.rstrip()} {raw_ins.lstrip()}".strip()
                        else:
                            appended = raw_ins.strip()
                        new_target = IRNode(
                            kind=target_node.kind,
                            label=target_node.label,
                            text=appended,
                            attrs=dict(target_node.attrs),
                            children=tuple(target_node.children) or tuple(new_node.children),
                        )
                        return tree_ops.replace_at(body, full_path, new_target)
            parent_path = _ee_resolve_parent_path(body, path)
            if parent_path is not None:
                if kind == "item":
                    parent_node = tree_ops.resolve(body, parent_path)
                    if parent_node is not None:
                        parent_uses_html_table_items = _node_has_html_table_items(parent_node)
                        if parent_uses_html_table_items:
                            new_node = IRNode(
                                kind=new_node.kind,
                                label=new_node.label,
                                text=new_node.text,
                                attrs={
                                    **dict(new_node.attrs),
                                    "source_cleanup_rule": _EE_HTML_TABLE_NUMBERED_ITEMS_RULE,
                                },
                                children=tuple(new_node.children),
                            )
                        existing_items = [child for child in parent_node.children if child.kind == IRNodeKind.ITEM]
                        if existing_items:
                            ordered = sorted(
                                existing_items + [new_node],
                                key=lambda child: ee_label_sort_key(child.label),
                            )
                            insert_idx = next(
                                (
                                    idx
                                    for idx, child in enumerate(ordered)
                                if child.kind == IRNodeKind.ITEM
                                    and child.label == new_node.label
                                    and child.text == new_node.text
                                ),
                                None,
                            )
                            if (
                                insert_idx is not None
                                and not parent_uses_html_table_items
                                and new_node.attrs.get("source_family") != _EE_EXPLICIT_ITEM_REPLACEMENT_TERMINAL_RULE
                            ):
                                terminal = _item_terminal_for_position(ordered, insert_idx)
                                new_text = _rewrite_item_terminal(new_node.text, terminal)
                                if new_text != new_node.text:
                                    new_node = IRNode(
                                        kind=new_node.kind,
                                        label=new_node.label,
                                        text=new_text,
                                        attrs={
                                            **dict(new_node.attrs),
                                            "source_family": "ee_insert_item_terminal_normalized_by_position",
                                        },
                                        children=tuple(new_node.children),
                                    )
                updated_body = tree_ops.insert_sorted(
                    body,
                    parent_path,
                    new_node,
                    sort_key_fn=ee_label_sort_key,
                )
                if kind == "item":
                    updated_parent = tree_ops.resolve(updated_body, parent_path)
                    if updated_parent is not None and not _node_has_html_table_items(updated_parent):
                        normalized_children = _normalize_item_list_terminals(list(updated_parent.children))
                        if tuple(normalized_children) != tuple(updated_parent.children):
                            updated_parent_node = IRNode(
                                kind=updated_parent.kind,
                                label=updated_parent.label,
                                text=updated_parent.text,
                                attrs=dict(updated_parent.attrs),
                                children=tuple(normalized_children),
                            )
                            updated_body = tree_ops.replace_at(updated_body, parent_path, updated_parent_node)
                return updated_body

    elif action == "text_replace":
        full_path = _ee_resolve_full_path(body, path)
        rewrite_spec: EETextRewriteSpec | None = None
        if payload is not None:
            rewrite_spec = _ee_read_text_replace_spec(payload)
            if rewrite_spec is None:
                payload_meta = read_payload_rewrite_meta(payload)
                rewrite = payload_meta.rewrite
                old = rewrite.old_surface.replace("\x01", "") if rewrite is not None else ""
                if not old:
                    return body
                rewrite_spec = EETextRewriteSpec(
                    old_text=old,
                    new_text=payload.text.replace("\x01", ""),
                    case_inflected=bool(rewrite.case_inflected) if rewrite is not None else False,
                )
            recovered_full_path = None
            recovered_rule_id = ""
            if full_path is None:
                recovered_full_path = _ee_resolve_unique_descendant_item_by_old_text(
                    body,
                    path,
                    rewrite_spec,
                )
                if recovered_full_path is not None:
                    recovered_rule_id = _EE_TEXT_REPLACE_UNIQUE_DESCENDANT_ITEM_RULE
                    _append_ee_replay_adjudication(
                        adjudications_out,
                        kind=_EE_TEXT_REPLACE_UNIQUE_DESCENDANT_ITEM_RULE,
                        message=(
                            "EE replay resolved a section-level item text replacement "
                            "to the unique descendant item containing the source text."
                        ),
                        op=op,
                        detail={
                            "target": str(op.target),
                            "resolved_path": "/".join(f"{kind}:{label}" for kind, label in recovered_full_path),
                            "source_old_text": rewrite_spec.old_text,
                        },
                    )
                if recovered_full_path is None:
                    recovered_full_path = _ee_resolve_numbered_subsection_for_item_target_by_old_text(
                        body,
                        path,
                        rewrite_spec,
                    )
                    if recovered_full_path is not None:
                        recovered_rule_id = (
                            _EE_TEXT_REPLACE_NUMBERED_SUBSECTION_BY_OLD_TEXT_RULE
                        )
                        _append_ee_replay_adjudication(
                            adjudications_out,
                            kind=_EE_TEXT_REPLACE_NUMBERED_SUBSECTION_BY_OLD_TEXT_RULE,
                            message=(
                                "EE replay resolved a section-level item text replacement "
                                "to the same-number subsection containing the source text."
                            ),
                            op=op,
                            detail={
                                "target": str(op.target),
                                "resolved_path": "/".join(f"{kind}:{label}" for kind, label in recovered_full_path),
                                "source_old_text": rewrite_spec.old_text,
                            },
                        )
                full_path = recovered_full_path
                _note_recovery_path(recovered_full_path, recovered_rule_id)
        if full_path is not None:
            node = tree_ops.resolve(body, full_path)
            if node is not None and payload is not None:
                if rewrite_spec is None:
                    return body
                if rewrite_spec.old_text:
                    note_text = _op_instruction_note_text(op)
                    from lawvm.estonia.ee_instruction_waist import (
                        read_sentence_target_meta,
                        read_subsection_text_scope_meta,
                    )

                    sentence_meta = read_sentence_target_meta(payload)
                    subsection_text_scope_meta = read_subsection_text_scope_meta(payload)
                    sentence_indexes = _op_sentence_indexes(payload, note_text)
                    sentence_index = sentence_indexes[0] if sentence_indexes else None
                    if (
                        node.kind == IRNodeKind.SUBSECTION
                        and subsection_text_scope_meta is not None
                        and subsection_text_scope_meta.intro_only
                        and node.text
                    ):
                        replaced_intro = _ee_apply_text_replace_spec(
                            node.text,
                            rewrite_spec,
                            case_inflected=rewrite_spec.case_inflected,
                            capitalize_sentence_start=True,
                        )
                        if replaced_intro is not None and replaced_intro != node.text:
                            replaced_node = IRNode(
                                kind=node.kind,
                                label=node.label,
                                text=replaced_intro,
                                attrs=dict(node.attrs),
                                children=tuple(node.children),
                            )
                            return tree_ops.replace_at(body, full_path, replaced_node)
                    if (
                        node.kind == IRNodeKind.SECTION
                        and subsection_text_scope_meta is not None
                        and subsection_text_scope_meta.intro_only
                    ):
                        replaced_children: list[IRNode] = []
                        changed_intro = False
                        for child in node.children:
                            if not changed_intro and child.kind == IRNodeKind.SUBSECTION and child.text:
                                replaced_intro = _ee_apply_text_replace_spec(
                                    child.text,
                                    rewrite_spec,
                                    case_inflected=rewrite_spec.case_inflected,
                                    capitalize_sentence_start=True,
                                )
                                if replaced_intro is not None and replaced_intro != child.text:
                                    replaced_children.append(
                                        IRNode(
                                            kind=child.kind,
                                            label=child.label,
                                            text=replaced_intro,
                                            attrs=dict(child.attrs),
                                            children=tuple(child.children),
                                        )
                                    )
                                    changed_intro = True
                                    continue
                            replaced_children.append(child)
                        if changed_intro:
                            replaced_node = IRNode(
                                kind=node.kind,
                                label=node.label,
                                text=node.text,
                                attrs=dict(node.attrs),
                                children=tuple(replaced_children),
                            )
                            return tree_ops.replace_at(body, full_path, replaced_node)
                    if (
                        sentence_indexes
                        and node.kind in {IRNodeKind.SUBSECTION, IRNodeKind.ITEM}
                        and node.text
                    ):
                        parsed_instructions = to_ee_parsed_instructions(
                            [op],
                            source_rule="estonia/grafter:_ee_apply_op",
                        )
                        parsed_instruction = parsed_instructions[0] if parsed_instructions else None
                        parsed_rewrite = None
                        if parsed_instruction is not None:
                            parsed_rewrite = (
                                parsed_instruction.rewrite_witness.rewrite
                                if parsed_instruction.rewrite_witness is not None
                                else parsed_instruction.rewrite
                            )
                        sentence_rewrite_spec = rewrite_spec
                        if parsed_rewrite is not None:
                            sentence_rewrite_spec = EETextRewriteSpec(
                                old_text=parsed_rewrite.old_surface,
                                new_text=parsed_rewrite.new_surface,
                                mode=parsed_rewrite.mode.value,
                                case_inflected=parsed_rewrite.case_inflected,
                            )
                        sentences = _split_ee_sentences(node.text)
                        sentence_changed = False
                        for sentence_index in sentence_indexes:
                            if sentence_index == 1_000_000 and sentences:
                                sentence_index = len(sentences) - 1
                            if sentence_index >= len(sentences):
                                continue
                            replaced_sentence = _ee_apply_text_replace_spec(
                                sentences[sentence_index],
                                sentence_rewrite_spec,
                                case_inflected=sentence_rewrite_spec.case_inflected,
                            )
                            if replaced_sentence != sentences[sentence_index]:
                                sentences[sentence_index] = replaced_sentence or sentences[sentence_index]
                                sentence_changed = True
                        if sentence_changed:
                            replaced_node = IRNode(
                                kind=node.kind,
                                label=node.label,
                                text=" ".join(sentences).strip(),
                                attrs=dict(node.attrs),
                                children=tuple(node.children),
                            )
                            return tree_ops.replace_at(body, full_path, replaced_node)
                        return body
                    repeated_match_count = _ee_repeated_single_occurrence_rewrite_match_count(node, rewrite_spec)
                    if repeated_match_count > 1:
                        _append_ee_replay_adjudication(
                            adjudications_out,
                            kind=_EE_AMBIGUOUS_SINGLE_OCCURRENCE_TEXT_REPLACE_RULE,
                            message=(
                                "EE replay blocked a single-occurrence text insertion because "
                                "the source surface matched the exact target more than once."
                            ),
                            op=op,
                            detail={
                                "target": str(op.target),
                                "mode": rewrite_spec.mode,
                                "source_old_text": rewrite_spec.old_text,
                                "replacement": rewrite_spec.new_text,
                                "match_count": str(repeated_match_count),
                            },
                        )
                        return body
                    replaced_node, changed = _replace_text_in_subtree_with_spec(
                        node,
                        rewrite_spec,
                        case_inflected=rewrite_spec.case_inflected,
                        capitalize_sentence_start=node.kind != IRNodeKind.ITEM,
                        single_occurrence=(
                            rewrite_spec.mode == "replace"
                            and not rewrite_spec.all_occurrences
                            and node.kind == IRNodeKind.ITEM
                        ),
                    )
                    if changed:
                        return tree_ops.replace_at(body, full_path, replaced_node)
                    case_node, case_changed, case_actual_old = _ee_case_only_tolerant_text_replace(
                        node,
                        rewrite_spec,
                    )
                    if case_changed:
                        _append_ee_replay_adjudication(
                            adjudications_out,
                            kind=_EE_SOURCE_CASE_ONLY_TEXT_REPLACE_RULE,
                            message=(
                                "EE replay applied an exact-target case-only source-surface "
                                "recovery for a text replacement."
                            ),
                            op=op,
                            detail={
                                "target": str(op.target),
                                "source_old_text": rewrite_spec.old_text,
                                "matched_live_text": case_actual_old,
                                "replacement": rewrite_spec.new_text,
                            },
                        )
                        return tree_ops.replace_at(body, full_path, case_node)
                    typo_node, typo_changed, actual_old, recovery_rule_id = _ee_typo_tolerant_text_replace(
                        node,
                        rewrite_spec,
                    )
                    if typo_changed:
                        _append_ee_replay_adjudication(
                            adjudications_out,
                            kind=recovery_rule_id,
                            message=(
                                "EE replay applied an exact-target source-surface recovery "
                                "for a text replacement."
                            ),
                            op=op,
                            detail={
                                "target": str(op.target),
                                "source_old_text": rewrite_spec.old_text,
                                "matched_live_text": actual_old,
                                "replacement": rewrite_spec.new_text,
                            },
                        )
                        return tree_ops.replace_at(body, full_path, typo_node)
                    return body
                else:
                    return body

    elif action not in ("repeal", "replace", "insert", "renumber", "text_replace"):
        # Every action type must be explicitly handled.  A new action added to
        # the IR without a handler here would silently produce wrong law.
        raise ValueError(
            f"_ee_apply_op: unhandled action {action!r} on op {op.op_id}. "
            "Add an explicit handler or a skip+warn clause."
        )

    return body


def _ee_mutation_boundary_probe_enabled() -> bool:
    """Default-off env gate for the EE per-op mutation-boundary probe (D1).

    Thin lazy indirection over
    ``estonia.per_op_audit_probe.mutation_boundary_probe_enabled`` so the apply
    fold reads the gate as one fact without a top-level import; default-off
    keeps production replay byte-identical with the probe disabled.
    """
    from lawvm.estonia.per_op_audit_probe import mutation_boundary_probe_enabled

    return mutation_boundary_probe_enabled()


def _ee_probe_op_mutation_boundary(
    *,
    before: IRNode,
    after: IRNode,
    op: LegalOperation,
    op_id: str,
    adjudications_out: list[CompileAdjudication] | None,
    source_statute: str,
    declared_recovery_prefixes: Sequence[tree_ops.Path] = (),
) -> None:
    """Project the core per-op mutation-boundary audit (D1) into the EE sink.

    Observation-only: delegates verify+emit to the core-owned
    ``audit_op_mutation_boundary`` (reused verbatim) via the EE probe module,
    which appends a non-blocking ``CompileAdjudication`` on an out-of-boundary
    escape. Never mutates the body or blocks the op.

    ``declared_recovery_prefixes`` carries the concrete recovery-retargeted full
    paths surfaced by ``_ee_apply_op``; they extend the op's declared mutation
    boundary so a write the recovery lane intentionally landed at a deeper node
    reads as authorized (within-boundary) rather than an unexplained escape.
    """
    from lawvm.estonia.per_op_audit_probe import probe_ee_op_mutation_boundary

    probe_ee_op_mutation_boundary(
        before=before,
        after=after,
        op=op,
        op_id=op_id,
        adjudications_out=adjudications_out,
        source_statute=source_statute,
        declared_recovery_prefixes=tuple(declared_recovery_prefixes),
    )


def _append_ee_replay_adjudication(
    adjudications_out: list[CompileAdjudication] | None,
    *,
    kind: str,
    message: str,
    op: LegalOperation,
    detail: dict[str, Any] | None = None,
) -> None:
    """Append an Estonia replay adjudication when sink list is available."""
    if adjudications_out is None:
        return
    raw_detail = dict(detail or {})
    if kind == "ee_replay_unsupported_action":
        normalized_detail = diagnostic_detail(
            rule_id=kind,
            phase="replay",
            family="unsupported_or_unresolved_action",
            blocking=True,
            detail=raw_detail,
        )
    else:
        normalized_detail = raw_detail
        normalized_detail.setdefault("rule_id", kind)
        normalized_detail.setdefault("phase", "replay")
    adjudications_out.append(
        CompileAdjudication(
            kind=kind,
            message=message,
            source_statute=op.source.statute_id if op.source else "",
            op_id=op.op_id,
            blocking=True,
            phase=str(normalized_detail.get("phase") or "replay"),
            detail=normalized_detail,
        )
    )


def _ee_relabel_duplicate_division_suffix_before_insert(
    body: IRNode,
    parent_path: tree_ops.Path,
    *,
    insert_label: str,
    op: LegalOperation,
    adjudications_out: list[CompileAdjudication] | None,
) -> IRNode:
    """Repair an old-format duplicate jagu run before a high-numbered insert.

    Some RT old-format bases carry duplicate division labels, then a later source
    inserts a high division number and the consolidated text presents the
    intervening duplicate/run as a monotone sequence. This recovery is only
    accepted when the live topology proves a unique suffix shift.
    """
    insert_int = _try_parse_int(insert_label)
    if insert_int is None or insert_int <= 1:
        return body
    parent_node = tree_ops.resolve(body, parent_path)
    if parent_node is None or parent_node.kind != IRNodeKind.CHAPTER:
        return body
    if not parent_node.children or any(child.kind != IRNodeKind.DIVISION for child in parent_node.children):
        return body
    labels = [_try_parse_int(child.label or "") for child in parent_node.children]
    if any(label is None for label in labels):
        return body
    int_labels = [label for label in labels if label is not None]
    duplicate_indexes = [
        idx
        for idx in range(1, len(int_labels))
        if int_labels[idx] <= int_labels[idx - 1]
    ]
    if len(duplicate_indexes) != 1:
        return body
    suffix_start = duplicate_indexes[0]
    suffix_old = int_labels[suffix_start:]
    expected_old = list(range(suffix_old[0], suffix_old[0] + len(suffix_old)))
    if suffix_old != expected_old:
        return body
    new_start = int_labels[suffix_start - 1] + 1
    suffix_new = list(range(new_start, new_start + len(suffix_old)))
    if suffix_new[-1] != insert_int - 1:
        return body
    prefix_labels = set(int_labels[:suffix_start])
    if prefix_labels.intersection(suffix_new):
        return body

    relabeled_children: list[IRNode] = []
    for idx, child in enumerate(parent_node.children):
        if idx < suffix_start:
            relabeled_children.append(child)
            continue
        new_label = str(suffix_new[idx - suffix_start])
        relabeled_children.append(
            IRNode(
                kind=child.kind,
                label=new_label,
                text=child.text,
                attrs=dict(child.attrs),
                children=tuple(child.children),
            )
        )
    new_parent = IRNode(
        kind=parent_node.kind,
        label=parent_node.label,
        text=parent_node.text,
        attrs=dict(parent_node.attrs),
        children=tuple(relabeled_children),
    )
    _append_ee_replay_adjudication(
        adjudications_out,
        kind="ee_implicit_division_sequence_relabel_after_high_jagu_insert",
        message="EE replay relabeled a duplicate division suffix before applying a source-backed high-numbered division insert.",
        op=op,
        detail={
            "parent": "/".join(f"{kind}:{label}" for kind, label in parent_path),
            "insert_division": insert_label,
            "old_labels": ",".join(str(label) for label in int_labels),
            "new_labels": ",".join(
                str(label)
                for label in (
                    *int_labels[:suffix_start],
                    *suffix_new,
                )
            ),
        },
    )
    return tree_ops.replace_at(body, parent_path, new_parent)


def _ee_section_snapshot_path(full_path: tree_ops.Path) -> tree_ops.Path | None:
    """Return the section-level prefix of a fully-resolved op path.

    Given a full path like [('chapter','4'), ('section','29'), ('subsection','1')),
    returns [('chapter','4'), ('section','29')] — the finest structural unit that
    compile_timelines can use as an addressable snapshot.

    Preference order (most preferred first): section > division > chapter > part.
    Only fall back to chapter/part when no section exists in the path.
    Returns None if path is empty.
    """
    if not full_path:
        return None
    # First pass: look for 'section' (finest preferred unit)
    for i, (kind, _label) in enumerate(full_path):
        if kind == "section":
            return full_path[: i + 1]
    # Second pass: fall back to division/chapter/part
    for i, (kind, _label) in enumerate(full_path):
        if kind in ("division", "chapter", "part"):
            return full_path[: i + 1]
    # Fallback: subsection-only or item-only path with no structural ancestor
    return full_path


EE_TIMELINE_SNAPSHOT_COALESCENCE_RULE_ID = (
    "ee.timeline_snapshot.intrinsic_fact_coalescence.v1"
)
EE_TIMELINE_SNAPSHOT_COALESCENCE_FINDING_KIND = (
    "TIME.EE_SNAPSHOT_INTRINSIC_FACT_COALESCED"
)


@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class EETimelineSnapshotEmission:
    """One exact operation emitted by EE's post-apply snapshot channel."""

    operation: LegalOperation

    def __post_init__(self) -> None:
        if type(self.operation) is not LegalOperation:
            raise TypeError(
                "EETimelineSnapshotEmission.operation must be exactly "
                "LegalOperation"
            )


@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class EETimelineSnapshotFact:
    """Intrinsic snapshot occurrence facts, excluding compatibility evidence.

    This is the EE surface's typed view of the canonical operation-identity
    owner's result. ``op_id``, ``sequence``, and unanchored source prose are
    deliberately absent: the complete emission remains in the coalescence
    account, but those compatibility/evidence fields cannot distinguish one
    legal-state snapshot occurrence.
    """

    identity_schema: str
    effect_id: str
    occurrence_id: str | None
    source_unit_id: str
    source_artifact_id: str
    source_span: tuple[int, int] | None
    source_quote_hash: str
    effective: str
    atomic_group_id: str
    predecessor: TargetVersionDependency | None
    derivation: OperationOccurrenceDerivation | None
    residual_codes: tuple[str, ...]

    replay_authorized: ClassVar[bool] = False

    def __post_init__(self) -> None:
        for field_name, value in (
            ("identity_schema", self.identity_schema),
            ("effect_id", self.effect_id),
            ("source_unit_id", self.source_unit_id),
            ("source_artifact_id", self.source_artifact_id),
            ("source_quote_hash", self.source_quote_hash),
            ("effective", self.effective),
            ("atomic_group_id", self.atomic_group_id),
        ):
            if type(value) is not str:
                raise TypeError(
                    f"EETimelineSnapshotFact.{field_name} must be exactly str"
                )
        if self.effect_id and re.fullmatch(
            r"sha256:[0-9a-f]{64}", self.effect_id
        ) is None:
            raise ValueError(
                "EETimelineSnapshotFact.effect_id must be empty or a sha256 id"
            )
        if self.occurrence_id is not None and (
            type(self.occurrence_id) is not str
            or re.fullmatch(r"sha256:[0-9a-f]{64}", self.occurrence_id) is None
        ):
            raise TypeError(
                "EETimelineSnapshotFact.occurrence_id must be a sha256 id or None"
            )
        if self.source_span is not None and (
            type(self.source_span) is not tuple
            or len(self.source_span) != 2
            or any(type(bound) is not int for bound in self.source_span)
            or self.source_span[0] < 0
            or self.source_span[1] <= self.source_span[0]
        ):
            raise TypeError(
                "EETimelineSnapshotFact.source_span must be an exact non-empty "
                "half-open tuple or None"
            )
        if self.predecessor is not None and type(
            self.predecessor
        ) is not TargetVersionDependency:
            raise TypeError(
                "EETimelineSnapshotFact.predecessor must be exactly "
                "TargetVersionDependency or None"
            )
        if self.derivation is not None and type(
            self.derivation
        ) is not OperationOccurrenceDerivation:
            raise TypeError(
                "EETimelineSnapshotFact.derivation must be exactly "
                "OperationOccurrenceDerivation or None"
            )
        if type(self.residual_codes) is not tuple or any(
            type(code) is not str or not code for code in self.residual_codes
        ):
            raise TypeError(
                "EETimelineSnapshotFact.residual_codes must contain exact "
                "non-empty strings"
            )


@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class EETimelineSnapshotCoalescenceAccount:
    """Conserved account for repeated intrinsic snapshot facts."""

    fact: EETimelineSnapshotFact
    retained_emission: EETimelineSnapshotEmission
    coalesced_emissions: tuple[EETimelineSnapshotEmission, ...]

    rule_id: ClassVar[str] = EE_TIMELINE_SNAPSHOT_COALESCENCE_RULE_ID
    rule_family: ClassVar[str] = "ontology_normalization"
    reason_code: ClassVar[str] = "identical_intrinsic_timeline_snapshot_fact"
    strict_mode_disposition: ClassVar[str] = (
        "accepted_exact_equivalence_with_complete_account"
    )
    replay_authorized: ClassVar[bool] = False

    def __post_init__(self) -> None:
        if type(self.fact) is not EETimelineSnapshotFact:
            raise TypeError(
                "EETimelineSnapshotCoalescenceAccount.fact must be exactly "
                "EETimelineSnapshotFact"
            )
        if not self.fact.effect_id:
            raise ValueError(
                "snapshot coalescence requires a resolved intrinsic effect id"
            )
        if type(self.retained_emission) is not EETimelineSnapshotEmission:
            raise TypeError(
                "EETimelineSnapshotCoalescenceAccount.retained_emission must "
                "be exactly EETimelineSnapshotEmission"
            )
        if (
            type(self.coalesced_emissions) is not tuple
            or not self.coalesced_emissions
            or any(
                type(emission) is not EETimelineSnapshotEmission
                for emission in self.coalesced_emissions
            )
        ):
            raise TypeError(
                "EETimelineSnapshotCoalescenceAccount.coalesced_emissions "
                "must contain at least one exact emission"
            )
        if any(
            _ee_timeline_snapshot_fact(emission) != self.fact
            for emission in (
                self.retained_emission,
                *self.coalesced_emissions,
            )
        ):
            raise ValueError(
                "snapshot coalescence account emissions must carry one exact "
                "intrinsic fact"
            )


@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class _EETimelineSnapshotGroup:
    fact: EETimelineSnapshotFact
    members: tuple[EETimelineSnapshotEmission, ...]
    coalescible: bool


@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class EETimelineSnapshotCoalescenceResult:
    """Retained timeline inputs plus every conserved duplicate emission."""

    input_emissions: tuple[EETimelineSnapshotEmission, ...]
    operations: tuple[LegalOperation, ...]
    accounts: tuple[EETimelineSnapshotCoalescenceAccount, ...]

    def __post_init__(self) -> None:
        if (
            type(self.input_emissions) is not tuple
            or any(
                type(emission) is not EETimelineSnapshotEmission
                for emission in self.input_emissions
            )
            or type(self.operations) is not tuple
            or any(type(operation) is not LegalOperation for operation in self.operations)
            or type(self.accounts) is not tuple
            or any(
                type(account) is not EETimelineSnapshotCoalescenceAccount
                for account in self.accounts
            )
        ):
            raise TypeError(
                "EETimelineSnapshotCoalescenceResult requires exact typed "
                "tuple populations"
            )
        input_operations = tuple(
            emission.operation for emission in self.input_emissions
        )
        coalesced_operations = tuple(
            emission.operation
            for account in self.accounts
            for emission in account.coalesced_emissions
        )
        if sorted(map(id, input_operations)) != sorted(
            map(id, (*self.operations, *coalesced_operations))
        ):
            raise ValueError(
                "EETimelineSnapshotCoalescenceResult did not conserve the "
                "exact input population"
            )
        if any(
            sum(
                operation is account.retained_emission.operation
                for operation in self.operations
            )
            != 1
            for account in self.accounts
        ):
            raise ValueError(
                "EETimelineSnapshotCoalescenceResult did not retain each "
                "accounted intrinsic fact exactly once"
            )

    @property
    def retained_count(self) -> int:
        return len(self.operations)

    @property
    def coalesced_count(self) -> int:
        return sum(
            len(account.coalesced_emissions) for account in self.accounts
        )

    @property
    def input_count(self) -> int:
        return len(self.input_emissions)


def _ee_timeline_snapshot_fact(
    emission: EETimelineSnapshotEmission,
) -> EETimelineSnapshotFact:
    if type(emission) is not EETimelineSnapshotEmission:
        raise TypeError(
            "snapshot fact projection requires exactly "
            "EETimelineSnapshotEmission"
        )
    operation = emission.operation
    identity = project_operation_identity(operation)
    source = operation.source
    source_anchor = source.source_anchor if source is not None else None
    return EETimelineSnapshotFact(
        identity_schema=identity.schema,
        effect_id=identity.effect_id,
        occurrence_id=identity.occurrence_id,
        source_unit_id=source.statute_id if source is not None else "",
        source_artifact_id=(
            source_anchor.source_artifact_id
            if source_anchor is not None
            else ""
        ),
        source_span=(
            (
                source_anchor.byte_offset,
                source_anchor.byte_offset + source_anchor.byte_len,
            )
            if source_anchor is not None
            else None
        ),
        source_quote_hash=(
            source_anchor.quote_hash if source_anchor is not None else ""
        ),
        effective=source.effective if source is not None else "",
        atomic_group_id=operation.group_id or "",
        predecessor=operation.target_version_dependency,
        derivation=operation.producer_occurrence_derivation,
        residual_codes=tuple(
            sorted(str(residual.code) for residual in identity.residuals)
        ),
    )


def coalesce_ee_timeline_snapshot_emissions(
    emissions: Sequence[EETimelineSnapshotEmission],
) -> EETimelineSnapshotCoalescenceResult:
    """Coalesce only exact intrinsic facts from the EE snapshot channel.

    The canonical operation-identity projector owns effect semantics. An
    unresolved effect is retained unchanged, as is every non-repeated fact.
    Complete operations, including compatibility ids and source prose, remain
    owned by the returned account whenever one fact repeats.
    """

    input_emissions = tuple(emissions)
    groups: list[_EETimelineSnapshotGroup] = []
    for emission in input_emissions:
        if type(emission) is not EETimelineSnapshotEmission:
            raise TypeError(
                "EE snapshot coalescence requires exact emission carriers"
            )
        fact = _ee_timeline_snapshot_fact(emission)
        coalescible = bool(fact.effect_id)
        matching_index = next(
            (
                index
                for index, group in enumerate(groups)
                if coalescible
                and group.coalescible
                and group.fact == fact
            ),
            None,
        )
        if matching_index is None:
            groups.append(
                _EETimelineSnapshotGroup(
                    fact=fact,
                    members=(emission,),
                    coalescible=coalescible,
                )
            )
            continue
        matching = groups[matching_index]
        groups[matching_index] = _EETimelineSnapshotGroup(
            fact=matching.fact,
            members=(*matching.members, emission),
            coalescible=True,
        )

    operations: list[LegalOperation] = []
    accounts: list[EETimelineSnapshotCoalescenceAccount] = []
    for group in groups:
        representative, *coalesced = group.members
        operations.append(representative.operation)
        if not coalesced:
            continue
        accounts.append(
            EETimelineSnapshotCoalescenceAccount(
                fact=group.fact,
                retained_emission=representative,
                coalesced_emissions=tuple(coalesced),
            )
        )
    return EETimelineSnapshotCoalescenceResult(
        input_emissions=input_emissions,
        operations=tuple(operations),
        accounts=tuple(accounts),
    )


def _ee_snapshot_address_finding_projection(
    address: LegalAddress,
) -> dict[str, object]:
    return {
        "path": [[kind, label] for kind, label in address.path],
        "special": address.special.value if address.special is not None else None,
        "ordinals": [[index, ordinal] for index, ordinal in address.ordinals],
        "root": address.root,
    }


def _ee_snapshot_emission_finding_projection(
    emission: EETimelineSnapshotEmission,
    *,
    disposition: Literal["retained", "coalesced"],
) -> dict[str, object]:
    operation = emission.operation
    source = operation.source
    return {
        "disposition": disposition,
        "compatibility_op_id": operation.op_id,
        "compatibility_sequence": operation.sequence,
        "action": operation.action.value,
        "target": _ee_snapshot_address_finding_projection(operation.target),
        "source_statute": source.statute_id if source is not None else "",
        "source_anchor": (
            source.source_anchor.as_jsonable()
            if source is not None and source.source_anchor is not None
            else None
        ),
        "source_text": source.raw_text[:400] if source is not None else "",
    }


def ee_timeline_snapshot_coalescence_findings(
    accounts: Sequence[EETimelineSnapshotCoalescenceAccount],
) -> tuple[Finding, ...]:
    """Project every snapshot coalescence account into a registered finding."""

    findings: list[Finding] = []
    for account in accounts:
        if type(account) is not EETimelineSnapshotCoalescenceAccount:
            raise TypeError(
                "snapshot coalescence findings require exact account carriers"
            )
        fact = account.fact
        findings.append(
            Finding(
                kind=EE_TIMELINE_SNAPSHOT_COALESCENCE_FINDING_KIND,
                role="observation",
                stage="temporal_postprocessing",
                detail={
                    "message": (
                        "Multiple EE post-apply snapshot emissions carried "
                        "one intrinsic timeline fact; one compatibility row "
                        "was retained and every repeated emission is conserved "
                        "in the typed account."
                    ),
                    "rule_id": account.rule_id,
                    "rule_family": account.rule_family,
                    "reason_code": account.reason_code,
                    "strict_mode_disposition": (
                        account.strict_mode_disposition
                    ),
                    "input_snapshot_count": (
                        1 + len(account.coalesced_emissions)
                    ),
                    "retained_snapshot_count": 1,
                    "coalesced_snapshot_count": len(
                        account.coalesced_emissions
                    ),
                    "effect_id": fact.effect_id,
                    "occurrence_id": fact.occurrence_id,
                    "source_unit_id": fact.source_unit_id,
                    "source_artifact_id": fact.source_artifact_id,
                    "source_span": fact.source_span,
                    "source_quote_hash": fact.source_quote_hash,
                    "effective": fact.effective,
                    "atomic_group_id": fact.atomic_group_id,
                    "residual_codes": fact.residual_codes,
                    "emissions": [
                        _ee_snapshot_emission_finding_projection(
                            account.retained_emission,
                            disposition="retained",
                        ),
                        *(
                            _ee_snapshot_emission_finding_projection(
                                emission,
                                disposition="coalesced",
                            )
                            for emission in account.coalesced_emissions
                        ),
                    ],
                },
                source_statute=fact.source_unit_id,
                blocking=False,
            )
        )
    return tuple(findings)


def _ee_text_replace_run_sort_key(op: LegalOperation) -> tuple[int, int, int, int]:
    """Sort same-source text_replace runs: longer old_text first, then by scope.

    Primary key: longer old_text (more specific) runs first.  This ensures
    that a section-scoped op targeting "rahvatervisele või -ohutusele" (28
    chars) preempts a global op targeting "rahvatervis" (11 chars) that would
    partially consume the longer match target.

    Secondary key: scope_rank — within the same length tier, global ops (0)
    run before section-scoped ops (1).  This keeps global chain ops in the
    right relative order (A→B global before B→C global) when both have the
    same old_text length.

    Tertiary key: explicit target-law replacements before synthetic generic
    ministry-reorganization replacements for the same old_text.  This prevents
    an inferred generic all-laws rename from consuming text before a source
    paragraph for the target statute can apply its own scoped exception.

    Final key: original sequence number as tiebreaker.
    """
    old_text = ""
    generic_ministry_rank = 0
    if op.payload is not None:
        payload_meta = read_payload_rewrite_meta(op.payload)
        old_text = payload_meta.rewrite.old_surface if payload_meta.rewrite is not None else ""
        if op.payload.attrs.get("source_family") == "generic_ministry_reorganization":
            generic_ministry_rank = 1
    scope_rank = 0 if not op.target.path else 1  # global=0, scoped=1
    return (-len(old_text), scope_rank, generic_ministry_rank, op.sequence)


def _ee_section_occupancy(
    op: LegalOperation, before_state: object, _after_state: object
) -> OccupancyClass | None:
    """Resolve the before-occupancy of the whole SECTION slot an EE op targets (LS-03).

    The EE instantiation of the universal apply-seam ``occupancy_resolver`` hook
    (``core/apply_seam``). It models whole-SECTION occupancy only — mirroring FI's
    reference ``finland/apply_policy._section_occupancy`` (which gates only
    ``target_unit_kind == "section"`` ops with no paragraph/item) so the kernel and
    the two frontends share one (action, from)->to semantics:

    * The op must mutate a whole section slot: the address leaf is a ``section``,
      the path carries no deeper tail, and an INSERT is not a typed sentence-level
      insertion anchored within the live section. A non-section, descendant, or
      sentence-targeted op carries no whole-slot occupancy meaning → ``None``.
    * The section slot's occupancy is read from ``before_state`` (the pre-op body)
      via EE's own ``_ee_resolve_full_path`` (which finds chapter-nested sections):
      an unresolvable slot is ``ABSENT``; a section stub carrying EE's repeal
      tombstone marker (``attrs["kehtetu"]`` truthy — EE's analogue of FI's
      ``lawvm_repeal_placeholder``) is ``TOMBSTONE``; any other live section is
      ``SUBSTANTIVE``.

    Returning ``None`` for everything but a whole-section op keeps the gate scoped
    to the slot semantics the occupancy table actually models. The seam then runs
    the SAME core ``validate_transition`` and routes any invalid (action,
    from-occupancy) transition to the non-blocking observe lane (or, once EE's
    bench is proven occupancy-clean, blocks it).
    """
    if not isinstance(before_state, IRNode):
        return None
    target = op.target
    if target.leaf_kind() != "section":
        # Not a whole-section target (a subsection/item op, a statute-title op, or
        # a non-addressed op): no whole-slot occupancy meaning. FI skips these too.
        return None
    # A path whose leaf is a section but which also carries a descendant facet is
    # not a whole-section slot op; guard defensively (EE section addresses are a
    # single ``section`` leaf, optionally chapter/division-qualified).
    if any(kind in ("subsection", "item") for kind, _label in target.path):
        return None
    if op.action is StructuralAction.INSERT and op.payload is not None:
        from lawvm.estonia.ee_instruction_waist import read_sentence_target_meta

        # EE lowers an insertion relative to a sentence inside a section as a
        # structural INSERT whose section address names the anchor host. That is
        # not an insertion into the already-occupied section slot; the typed
        # sentence target owns its granularity, so whole-slot occupancy abstains.
        if read_sentence_target_meta(op.payload) is not None:
            return None
    nominal_path = _address_to_path(target)
    resolved = _ee_resolve_full_path(before_state, nominal_path)
    if resolved is None:
        return OccupancyClass.ABSENT
    node = tree_ops.resolve(before_state, resolved)
    if node is None:
        return OccupancyClass.ABSENT
    if node.attrs.get("kehtetu"):
        return OccupancyClass.TOMBSTONE
    return OccupancyClass.SUBSTANTIVE


# ── EV-05 execution-authorization: EE assessment minting + resolver ───────────
#
# The amending act for an EE state-mutating op — the act whose johtolause
# directed the change (``op.source.statute_id``) — together with the drafting
# rule that recognized it (``op.witness_rule_id`` / the scope_confidence rung)
# is the *assessment footing*, not a portable mutation permit. EE already
# carries this on every op it lowered from a real amendment source.
# ``_mint_ee_execution_authorization`` projects that known footing into a typed
# :class:`ExecutionAuthorization` *assessment* (verdict SATISFIED); the EE
# resolver (:func:`_ee_execution_authorization`) prefers an assessment already
# minted onto the op's carrier and otherwise mints one HERE from the op's
# source identity, so EE need not re-stamp every upstream op-construction site
# (byte-identity-safe). An op with NO amending-act identity (``op.source`` is
# ``None`` / blank ``statute_id``) has UNKNOWN footing — no assessment is
# fabricated, so the EV-05 observe gate fires honestly on it. Phase-local
# admission in the apply seam remains a separate step; assessment SATISFIED is
# never itself replay authority.


#: The EE execution-authorization rule family stamped into a minted assessment's
#: ``authorization_rule_id``. The actual rule_id appends the amending act id, so
#: the assessment points at the concrete amending act (``ee_amending_act:<statute>``).
_EE_EXECUTION_AUTHORIZATION_RULE = "ee_amending_act_authorizes_apply"


def _mint_ee_execution_authorization(
    op: LegalOperation,
) -> ExecutionAuthorization | None:
    """Mint a typed ``ExecutionAuthorization`` assessment from amending-act identity.

    When the op carries a real ``op.source.statute_id`` (the amending act id),
    mint an assessment with verdict ``SATISFIED`` whose ``authorization_rule_id``
    names the concrete act (``ee_amending_act:<statute_id>``) and whose ``detail``
    records the witness rule + scope-confidence rung (read-as-witness only —
    §2.10). When the op carries no amending-act identity (no ``source`` / blank
    ``statute_id``), return ``None`` and never fabricate an assessment, so the
    EV-05 gate honestly witnesses that op as unassessed.

    This assessment is a non-granting prerequisite only. Phase-local admission
    still owns mutation; ``AssessmentVerdict.SATISFIED`` is not
    ``replay_authorized`` and does not set a permission boolean.
    """
    source = op.source
    statute_id = (source.statute_id if source is not None else "") or ""
    if not statute_id:
        return None
    rung = ""
    for tag in op.provenance_tags:
        if isinstance(tag, str) and tag.startswith("scope_confidence:"):
            rung = tag.split(":", 1)[1]
            break
    return ExecutionAuthorization(
        assessment_verdict=AssessmentVerdict.SATISFIED,
        authorization_status="assessment_satisfied",
        authorization_rule_id=f"ee_amending_act:{statute_id}",
        owner_phase="apply",
        strict_disposition="record",
        quirks_disposition=QuirksDisposition.RECORD,
        safe_default="execute_only_after_amending_act_identity_is_known",
        required_proofs=(),
        forbidden_shortcuts=(
            "treat_op_existence_as_replay_authority_without_amending_act",
        ),
        detail={
            "rule_family": _EE_EXECUTION_AUTHORIZATION_RULE,
            "amending_act": statute_id,
            "witness_rule_id": op.witness_rule_id or "",
            "scope_confidence_rung": rung,
            "owner": "estonia/grafter:_mint_ee_execution_authorization",
        },
    )


def _ee_execution_authorization(
    op: LegalOperation,
) -> ExecutionAuthorization | None:
    """EE ``authorization_resolver``: read a minted proof, else mint from source.

    Prefers an ``ExecutionAuthorization`` already minted onto the op's
    ``execution_authorization`` carrier (the generic
    ``core/apply_seam.read_op_execution_authorization`` path); if the op carries
    none, mints one from its amending-act identity via
    :func:`_mint_ee_execution_authorization`. Returns ``None`` only when the op's
    authority is genuinely unknown (no amending act) — the honest EV-05 residue.
    """
    if op.execution_authorization is not None:
        return op.execution_authorization
    return _mint_ee_execution_authorization(op)


# ── AM-01 provenance-acceptance: EE Parsed-vs-Recovered verdict ───────────────
#
# EE marks a RECOVERED (recognizer/fallback-guessed) op by stamping a
# ``scope_confidence:<rung>`` tag into ``op.provenance_tags`` whose rung is an
# inferred/fallback ladder value (AGENTS.md §2.2). A grammar-recognized
# (``Parsed``) op carries an explicit rung or no scope_confidence tag at all. The
# FI reference (``finland/op_provenance.admits``) admits only ``Parsed`` under
# strict; a ``Recovered`` op is refused. EE mirrors that here WITHOUT importing
# ``finland/``: it computes the core-neutral ``OpAcceptance`` verdict the seam
# records.

#: Scope-confidence rungs that mark a RECOVERED (guessed/inferred) op — the
#: AGENTS.md §2.2 inferred/fallback ladder values. A Parsed op carries an
#: explicit rung (``explicit_source`` / ``explicit_source_with_context``) or no
#: scope_confidence tag at all.
_EE_RECOVERED_SCOPE_CONFIDENCE_RUNGS: frozenset[str] = frozenset(
    {
        "inferred_from_group",
        "inferred_from_payload",
        "inferred_from_live_unique",
        "inferred_singleton_path",
        "fallback",
    }
)


def _ee_op_provenance_acceptance(op: LegalOperation) -> OpAcceptance | None:
    """EE ``provenance_resolver``: the core-neutral AM-01 acceptance verdict.

    Reads EE's OWN derivation signal — the ``scope_confidence:<rung>`` tag in
    ``op.provenance_tags`` — to classify the op as ``Parsed`` (admitted) or
    ``Recovered`` (refused under strict), mirroring the FI reference
    (``admits``/``mode_for``: STRICT admits only ``Parsed``) without importing
    ``finland/``. A recovered op (an inferred/fallback rung) yields a
    NOT-admitted verdict under EE's ``strict`` acceptance mode → the AM-01 observe
    gate witnesses it. A parsed op (explicit rung / no scope_confidence tag)
    yields an admitted verdict → silent. The seam merely records this decision;
    EE does not block on it (observe-first — the AM-01 block promotion is a future
    measure-then-flip step).
    """
    rung = ""
    for tag in op.provenance_tags:
        if isinstance(tag, str) and tag.startswith("scope_confidence:"):
            rung = tag.split(":", 1)[1]
            break
    recovered = rung in _EE_RECOVERED_SCOPE_CONFIDENCE_RUNGS
    if recovered:
        return OpAcceptance(
            admitted=False,
            acceptance_mode="strict",
            provenance_kind="recovered",
            detail={
                "scope_confidence_rung": rung,
                "witness_rule_id": op.witness_rule_id or "",
                "owner": "estonia/grafter:_ee_op_provenance_acceptance",
            },
        )
    return OpAcceptance(
        admitted=True,
        acceptance_mode="strict",
        provenance_kind="parsed",
        detail={
            "scope_confidence_rung": rung,
            "owner": "estonia/grafter:_ee_op_provenance_acceptance",
        },
    )


def apply_ee_ops(
    statute: IRStatute,
    ops: list[LegalOperation],
    blame_map: dict[str, LegalOperation] | None = None,
    lo_ops_out: list[LegalOperation] | None = None,
    adjudications_out: list[CompileAdjudication] | None = None,
    seam_observations_out: list[Finding] | None = None,
    write_receipts_out: list[WriteReceipt] | None = None,
) -> IRStatute:
    """Apply LegalOperations to an Estonian IRStatute, returning an updated copy.

    Ops are applied in sequence order (ascending sequence number). Operations
    with unresolvable targets or unknown actions are silently skipped.

    This implements the ops-first replay path for Estonia. Compare the result
    against `ingest_consolidated()` output via `verify_consistency()` to find
    legal divergences (which are binding legal findings, unlike Finnish editorial
    conventions).

    Args:
        statute:     Base tyviseadus parsed by parse_ee_statute().
        ops:         Amendment operations from parse_ee_amendment_ops() for one
                     or more amendment acts, in chronological order.
        blame_map:   Optional dict filled with {addr_key -> last LegalOperation}.
        lo_ops_out:  Optional list; if provided, a LegalOperation snapshot is
                     appended for each successfully applied op.  The snapshot
                     captures the section-level node *after* the op is applied,
                     so compile_timelines() can build a dated version history.
                     Entry format mirrors the Finnish grafter: action=_to_structural_action("replace")
                     (or "repeal" for repeal tombstones), target=section-level
                     address, payload=section IRNode (None for tombstones),
                     source copied from op.source (carries effective/enacted).

    Returns:
        New IRStatute with all ops applied. Original is not modified.
    """
    # §1.7 same-moment cross-act conflict pre-pass (AGENTS.md §1.7), now routed
    # through the unified ordering kernel (Wave 0,
    # ``notes/CORE_PIPELINE_UNIFICATION_DESIGN.md`` §3.2 / §4).
    #
    # ``order_ops`` composes the temporal + same-moment + sequence algebra and
    # returns the ordered ops plus the same-moment cross-act conflict findings.
    # For EE's profile (sequence-identity temporal key, the EE-specific
    # ``ee_same_moment_payloads_incompatible`` predicate, no precedence claims,
    # no lex-posterior, hooks unset) the same-moment step DELEGATES verbatim to
    # ``detect_cross_act_same_moment_conflicts`` with exactly the arguments the
    # old direct call used, and the kernel's stable sort by (sequence, sequence)
    # is input order for EE's production ops (stamped with a monotonically
    # ascending global sequence upstream in ``estonia/replay.py``). So the
    # detector sees the same op order and the emitted findings are byte-identical
    # to the pre-cutover direct path — proven by the parallel-run equality gate
    # in ``tests/test_ee_order_ops_parallel_run.py``.
    #
    # Non-ambiguous cases remain byte-identical. EE has no validated precedence
    # registry yet, so every detected conflict is blocking and every participant
    # is withheld with a per-op conserved rejection receipt.
    #
    # NOTE: the EE-specific longest-old-text-first text_replace run sort
    # (``_ee_text_replace_run_sort_key``, applied below to same-source
    # TEXT_REPLACE runs) is a genuine EE drafting rule, NOT the same-moment
    # cross-act rule the kernel subsumes; it stays an EE frontend step.
    ordered = order_ops(ops, ee_ordering_profile())
    if adjudications_out is not None:
        adjudications_out.extend(ordered.findings)

    # The shared IR is frozen; replay can use the baseline body directly and
    # let tree_ops return new nodes for each change.
    replayed = statute
    body = statute.body
    # Set only when a statute-title no-op left this input object in place.
    # Other unchanged actions still take the terminal copy below.
    title_noop_preserved_input = False
    # ``order_ops`` already returns the ops in ascending-sequence order (its
    # stable sort secondary is ``op.sequence``); the explicit re-sort is kept as
    # the byte-stable, idempotent contract the EE text_replace run-grouping below
    # depends on (and so this line stays a no-op even if the kernel's temporal
    # key gains structure in a later wave).
    sorted_ops = sorted(ordered.ops, key=lambda o: o.sequence)
    reordered_ops: list[LegalOperation] = []
    idx = 0
    while idx < len(sorted_ops):
        op = sorted_ops[idx]
        action = legacy_text_action_value(op)
        source_id = op.source.statute_id if op.source is not None else ""
        if action == "text_replace":
            run_end = idx + 1
            while (
                run_end < len(sorted_ops)
                and legacy_text_action_value(sorted_ops[run_end]) == "text_replace"
                and (getattr(sorted_ops[run_end].source, "statute_id", "") == source_id)
            ):
                run_end += 1
            reordered_ops.extend(sorted(sorted_ops[idx:run_end], key=_ee_text_replace_run_sort_key))
            idx = run_end
            continue
        reordered_ops.append(op)
        idx += 1
    persistent_postpass_ops = [
        op
        for op in reordered_ops
        if legacy_text_action_value(op) == "text_replace"
        and op.payload is not None
        and read_payload_rewrite_meta(op.payload).persistent_postpass
    ]
    if persistent_postpass_ops:
        reordered_ops.extend(persistent_postpass_ops)

    # ── EE materializer (Wave 3, design §3.1/§3.5). ──────────────────────────
    # The per-op tree dispatch — EE's ``_ee_apply_op`` CoW (section / subsection
    # / item REPLACE / REPEAL / INSERT / RENUMBER / TEXT_REPLACE plus the
    # recovery transforms) IS the EE :class:`Materializer`. It is a thin closure
    # over the verbatim ``_ee_apply_op`` call: no semantic rewrite, the body
    # mutation is the same CoW the prior inline fold ran. The per-op
    # ``declared_recovery_paths`` carrier (populated by ``_ee_apply_op`` when a
    # recovery lane intentionally retargets the write) is surfaced on the
    # :class:`MaterializeResult` so the EE-owned per-op boundary probe (kept in
    # the fold, see below) can declare it as an authorized boundary extension.
    #
    # EE-SPECIFIC vs SEAM-OWNED. The post-dispatch per-op accounting
    # (``target_resolved`` → ``ee_replay_target_not_found``; the ``ee_replay_noop``
    # finding; ``blame_map``; the ``lo_ops_out`` section-version snapshot channel)
    # reads ``pre_op_body`` / ``changed`` / ``op`` and stays in the fold (it is the
    # EE side-channel logic, not the universal apply step) — keeping its output,
    # and ``lo_ops_out`` in particular, byte-identical. The seam owns the
    # ``applied`` derivation (``new_body is not body`` — EE's body-identity signal,
    # like NO), the (here-disabled) receipt/coverage outputs, and the boundary
    # gate (``off``; EE keeps its own probe so it stays the single producer of
    # ``ee_replay_mutation_boundary_per_op_violation_observed``).
    def _ee_materialize_one(
        before_body: IRNode, op: LegalOperation
    ) -> MaterializeResult[IRNode]:
        # When the per-op mutation-boundary probe is ON, collect the concrete
        # full paths of any recovery lane that INTENTIONALLY retargets the write
        # to a deeper/different node than the op's nominal target. These are
        # declared to the probe (read in the fold below) as authorized
        # ``declared_recovery`` boundary extensions. The carrier stays ``None``
        # (no allocation, no behaviour change) when the probe is off, preserving
        # byte-identical production replay.
        # The intentional-retarget recovery paths AND the chapter-nesting
        # boundary declaration (below) both feed the SAME
        # ``declared_recovery_prefixes`` carrier, read by the always-on seam
        # observer for EVERY landed write — so collect the retarget paths
        # UNCONDITIONALLY (previously gated on the probe, which left the seam
        # observer reading an under-declared boundary when the probe was off).
        # The list is cheap; ``_ee_apply_op`` only appends on an actual retarget.
        declared_recovery_paths: list[tree_ops.Path] = []
        declared_recovery_allowances: list[DeclaredMutationAllowance] = []
        new_body = _ee_apply_op(
            before_body,
            op,
            adjudications_out=adjudications_out,
            declared_recovery_paths_out=declared_recovery_paths,
            declared_recovery_allowances_out=declared_recovery_allowances,
        )
        # ── LS-01 chapter-nesting boundary declaration (#108-EE). ────────────
        # EE's PEG emits FLAT op targets (``section:3``) while the body nests
        # sections under chapters (``chapter:1/section:3``), so the core boundary
        # audit — which derives the declared region from the flat op target —
        # reads a perfectly in-target write at the chapter-nested address as an
        # out-of-boundary escape. Resolve the op's declared region to its concrete
        # full chapter-nested path(s) in ``before_body`` and declare them as
        # authorized boundary-extension prefixes. This corrects the boundary
        # DECLARATION (too-narrow → resolved), NOT the write: it is read-only over
        # ``before_body`` and threads onto the SAME ``declared_recovery_prefixes``
        # carrier the seam observer / in-fold probe already read. Byte-identity
        # holds: only the declared boundary changes, never the materialized body.
        resolved_prefixes = _ee_resolved_boundary_prefixes(before_body, op)
        seen_prefix: set[tree_ops.Path] = set(declared_recovery_paths)
        for prefix in resolved_prefixes:
            if prefix not in seen_prefix:
                seen_prefix.add(prefix)
                declared_recovery_paths.append(prefix)
            allowance = DeclaredMutationAllowance(
                kind="recovery_path",
                paths=(tuple(prefix),),
                rule_id=_EE_FLAT_TARGET_STORAGE_BOUNDARY_RESOLUTION_RULE,
            )
            if allowance not in declared_recovery_allowances:
                declared_recovery_allowances.append(allowance)
        return MaterializeResult(
            new_state=new_body,
            declared_recovery_allowances=tuple(declared_recovery_allowances),
        )

    _EE_APPLY_RECOVERY_ALLOWANCE_RULES = frozenset(
        {
            _EE_FLAT_TARGET_STORAGE_BOUNDARY_RESOLUTION_RULE,
            _EE_INLINE_ITEM_REPLACE_SINGLETON_SUBSECTION_RULE,
            _EE_SECTION_ITEM_REPLACE_UNIQUE_DESCENDANT_RULE,
            _EE_TEXT_REPLACE_UNIQUE_DESCENDANT_ITEM_RULE,
            _EE_TEXT_REPLACE_NUMBERED_SUBSECTION_BY_OLD_TEXT_RULE,
        }
    )

    def _ee_recovery_allowance_validator(
        op: LegalOperation,
        allowance: DeclaredMutationAllowance,
        before_state: IRNode,
        candidate_state: IRNode,
    ) -> bool:
        """Validate one EE boundary extension against the exact candidate."""
        if (
            type(before_state) is not IRNode
            or type(candidate_state) is not IRNode
            or allowance.kind != "recovery_path"
            or len(allowance.paths) != 1
            or allowance.rule_id not in _EE_APPLY_RECOVERY_ALLOWANCE_RULES
        ):
            return False
        path = allowance.paths[0]
        if allowance.rule_id == _EE_FLAT_TARGET_STORAGE_BOUNDARY_RESOLUTION_RULE:
            return path in _ee_resolved_boundary_prefixes(before_state, op)
        if allowance.rule_id == _EE_INLINE_ITEM_REPLACE_SINGLETON_SUBSECTION_RULE:
            recovered = _ee_resolve_inline_item_singleton_subsection_path(
                before_state, _address_to_path(op.target)
            )
            return recovered is not None and path == recovered[:-1]
        if allowance.rule_id == _EE_SECTION_ITEM_REPLACE_UNIQUE_DESCENDANT_RULE:
            return path == _ee_resolve_section_item_unique_descendant_path(
                before_state, _address_to_path(op.target)
            )
        target_path = _address_to_path(op.target)
        if legacy_text_action_value(op) != "text_replace" or op.payload is None:
            return False
        rewrite_spec = _ee_read_text_replace_spec(op.payload)
        if rewrite_spec is None:
            rewrite = read_payload_rewrite_meta(op.payload).rewrite
            old_text = (
                rewrite.old_surface.replace("\x01", "")
                if rewrite is not None
                else ""
            )
            if not old_text:
                return False
            rewrite_spec = EETextRewriteSpec(
                old_text=old_text,
                new_text=op.payload.text.replace("\x01", ""),
                case_inflected=(
                    rewrite.case_inflected if rewrite is not None else False
                ),
            )
        expected_path = (
            _ee_resolve_unique_descendant_item_by_old_text(
                before_state,
                target_path,
                rewrite_spec,
            )
            if allowance.rule_id == _EE_TEXT_REPLACE_UNIQUE_DESCENDANT_ITEM_RULE
            else _ee_resolve_numbered_subsection_for_item_target_by_old_text(
                before_state,
                target_path,
                rewrite_spec,
            )
        )
        return bool(
            expected_path is not None
            and path == expected_path
            and tree_ops.resolve(candidate_state, path) is not None
        )

    # ── EE apply profile (Wave 3, design §3.1). ──────────────────────────────
    # ``boundary_mode="block"`` (LS-01, #108-EE): EE's per-op mutation-boundary
    # gate is the SECOND ENFORCING apply-seam gate (after LS-03 occupancy). It was
    # promoted from OBSERVE only AFTER closing the real corpus boundary escapes:
    # replaying EE's 30-statute replayable-corpus sample in observe mode surfaced
    # 51 (and 474 at 120-scale) ``APPLY.MUTATION_BOUNDARY_FINDING_AT_OP`` escapes —
    # ALL of them the chapter-nesting DECLARATION artifact (a flat op target
    # ``section:3`` whose write legitimately landed at the chapter-nested
    # ``chapter:1/section:3`` read as out-of-boundary because the declared region
    # came from the flat target). ``_ee_resolved_boundary_prefixes`` (threaded as
    # validator-checked paired recovery allowances) corrects the DECLARATION
    # to the resolved full chapter-nested path WITHOUT changing any write, driving
    # the escape count to ZERO over the 30/120/300-statute samples (seam observer
    # and the env-gated in-fold probe agree EXACTLY: 0 each — no drift). With zero
    # corpus escapes, block mode emits the strict
    # ``APPLY.MUTATION_BOUNDARY_VIOLATION_AT_OP`` on NO corpus op → byte-identical
    # production output — yet any FUTURE op that genuinely writes outside its
    # (chapter-resolved) declared region now fails loud on EE's production
    # ``findings``. See ``tests/test_ee_boundary_enforcement.py`` +
    # ``notes/EE_BOUNDARY_ESCAPE_LEDGER.md``.
    #
    # EE also retains its own env-gated in-fold probe
    # (``LAWVM_EE_MUTATION_BOUNDARY_PER_OP``) as the
    # ``ee_replay_mutation_boundary_per_op_violation_observed`` adjudication
    # producer; it reads the SAME validator-admitted recovery prefixes so it stays in
    # lock-step with the seam gate. ``emit_receipts``/``emit_coverage`` are False:
    # EE's bare ``apply_ee_ops`` result (the materialized ``IRStatute`` + the
    # ``lo_ops_out`` snapshot channel) stays byte-identical (no new artifacts);
    # the additive receipt lane is the opt-in ``write_receipts_out`` emitter (#107).
    # ── EE occupancy resolver + LS-03 BLOCK mode (B-enforcement increment 4). ─
    # EE is the FIRST non-FI frontend to wire a REAL occupancy resolver onto the
    # universal seam: ``_ee_section_occupancy`` reads the whole-section slot's
    # before-occupancy (ABSENT / TOMBSTONE / SUBSTANTIVE, from EE's ``kehtetu``
    # tombstone marker) so the seam runs the core ``validate_transition`` over
    # every prospective whole-section-slot write. Typed sentence insertions whose
    # section address is only an anchor host are deliberately out of this model.
    #
    # ``occupancy_mode="block"``: this is the FIRST ENFORCING seam gate. It was
    # promoted from OBSERVE only AFTER measuring EE's replayable corpus with the
    # resolver in observe mode and finding ZERO would-reject transitions (119/120
    # statutes, 942 ops, 0 ``APPLY.OCCUPANCY_TRANSITION_OBSERVED`` — EE's corpus is
    # occupancy-clean for whole-section ops; see
    # ``tests/test_ee_occupancy_enforcement.py`` + ``notes/B_ENFORCEMENT_STATUS.md``).
    # Because the corpus has no invalid transition, block mode emits the strict
    # ``APPLY.OCCUPANCY_TRANSITION_BLOCKED`` violation on NO corpus op → byte-
    # identical to the pre-resolver EE output — yet any FUTURE op that violates the
    # occupancy table now fails loud in EE's production ``findings``.
    # ── EE EV-05 authorization resolver + AM-01 provenance resolver (this task).
    # ``authorization_resolver`` mints/reads a real ``ExecutionAuthorization``
    # proof from each op's amending-act identity (``_ee_execution_authorization``)
    # so the EV-05 observe gate goes QUIET for every op whose authorizing act is
    # known and fires only on the genuinely unauthorized residue (the firewall
    # hole drops from ~100% to the real unauthorized fraction). ``provenance_
    # resolver`` hands the seam EE's core-neutral Parsed-vs-Recovered acceptance
    # verdict (``_ee_op_provenance_acceptance``) so the AM-01 gate measures EE's
    # Recovered-vs-Parsed op population. BOTH are OBSERVE-only: their witnesses
    # route to ``AppliedOp.observations`` (never production ``findings``), so EE's
    # materialized statute + partition stay byte-identical. EE is NOT flipped to
    # block on either gate — that is a future measure-then-promote step.
    ee_apply_profile: ApplyProfile[IRNode] = ApplyProfile(
        jurisdiction="ee",
        materializer=_ee_materialize_one,
        boundary_mode="block",
        emit_receipts=False,
        emit_coverage=False,
        receipt_helper_prefix="apply_ee_ops",
        occupancy_resolver=_ee_section_occupancy,
        occupancy_mode="block",
        authorization_resolver=_ee_execution_authorization,
        provenance_resolver=_ee_op_provenance_acceptance,
        phase_local_admission_validator=default_phase_local_admission,
        phase_local_admission_mode="observe",
        recovery_allowance_validator=_ee_recovery_allowance_validator,
    )

    for op in reordered_ops:
        action = legacy_text_action_value(op)
        if op.witness_rule_id == _EE_PUBLISHED_REGULATION_ITEM_RULE:
            parent = published_regulation_item_parent(body)
            item_label = op.target.path[-1][1] if op.target.path and op.target.path[-1][0] == "item" else ""
            if (
                not item_label or parent is None or parent.attrs["ee_work_item_citation"] not in op.provenance_tags
                or (op.action is StructuralAction.INSERT) == any(item.label == item_label for item in parent.children)
                or op.target.path[:-1] != (("section", body.children[0].label), ("subsection", parent.label))
            ):
                _append_ee_replay_adjudication(
                    adjudications_out, kind="ee_replay_target_not_found",
                    message="The originally cited regulation no longer has this unnumbered list of items.",
                    op=op, detail={"action": action, "target": str(op.target), "source_family": _EE_PUBLISHED_REGULATION_ITEM_RULE},
                )
                continue
        unparsed_without_address = (
            action != "meta" and not op.target.path and op.target.special is None
            and op.witness_rule_id == _EE_UNPARSED_OPERATION_CLAUSE_RULE
        )
        if action == "meta" or unparsed_without_address:
            detail: dict[str, str] = {"action": action, "target": str(op.target)}
            if op.payload is not None and op.payload.attrs:
                source_family = op.payload.attrs.get("source_family")
                if source_family:
                    detail["source_family"] = str(source_family)
                parser_action = op.payload.attrs.get("parser_action")
                if parser_action:
                    detail["parser_action"] = str(parser_action)
            if unparsed_without_address:
                # Legacy lowerers retain the proposed verb even when they
                # could not identify a target. The verb is diagnostic only.
                detail["source_family"] = _EE_UNPARSED_OPERATION_CLAUSE_RULE
                detail.setdefault("parser_action", action)
                clause = op.raw_text or (op.source.raw_text if op.source else None)
                if not clause and op.payload is not None:
                    clause = op.payload.text
                if clause:
                    detail["snippet"] = clause[:400]
            if detail.get("source_family") == _EE_UNPARSED_OPERATION_CLAUSE_RULE:
                # θ: (META, unparsed_operation) — table-sourced Reject (§2.3).
                disposition = EE_TOTALIZATION_TABLE.lookup(
                    StructuralAction.META, FailureClass.UNPARSED_OPERATION
                )
                assert isinstance(disposition, Reject)
                _append_ee_replay_adjudication(
                    adjudications_out,
                    kind=disposition.code,
                    message="EE replay preserved an unparsed source operation without mutating the body.",
                    op=op,
                    detail=detail,
                )
                continue
            # θ: (META, meta_non_body) — table-sourced Reject (§2.3).
            disposition = EE_TOTALIZATION_TABLE.lookup(
                StructuralAction.META, FailureClass.META_NON_BODY
            )
            assert isinstance(disposition, Reject)
            _append_ee_replay_adjudication(
                adjudications_out,
                kind=disposition.code,
                message="EE replay preserved a non-body meta operation without mutating the body.",
                op=op,
                detail=detail,
            )
            continue
        if is_statute_title_address(op.target):
            if action != "replace" or op.payload is None:
                # θ: (META, statute_title_unsupported) — the statute-title op is
                # not a title REPLACE / carries no payload; table-sourced Reject.
                disposition = EE_TOTALIZATION_TABLE.lookup(
                    StructuralAction.META, FailureClass.STATUTE_TITLE_UNSUPPORTED
                )
                assert isinstance(disposition, Reject)
                _append_ee_replay_adjudication(
                    adjudications_out,
                    kind=disposition.code,
                    message="EE replay skipped unsupported statute title operation.",
                    op=op,
                    detail={"action": action, "target": str(op.target)},
                )
                continue
            old_title = replayed.title
            new_title = op.payload.text.replace("\x01", "").strip()
            if not new_title or new_title == old_title:
                # θ: (REPLACE, statute_title_unchanged) — empty or identical
                # title text. Decide before replacement: leave the statute
                # object in place and do not write heading blame.
                disposition = EE_TOTALIZATION_TABLE.lookup(
                    StructuralAction.REPLACE, FailureClass.STATUTE_TITLE_UNCHANGED
                )
                assert isinstance(disposition, NoopIdempotent)
                _append_ee_replay_adjudication(
                    adjudications_out,
                    kind=disposition.code,
                    message="EE replay emitted no-op for statute title replacement.",
                    op=op,
                    detail={"action": action, "target": str(op.target)},
                )
                title_noop_preserved_input = replayed is statute and body is statute.body
                continue
            title_noop_preserved_input = False
            replayed = replace_statute_title(replayed, new_title)
            if blame_map is not None:
                blame_map["/heading"] = op
            continue
        if action not in ("replace", "repeal", "insert", "renumber", "text_replace"):
            # θ: (META, unsupported_action) — the op's action is outside EE's
            # routable action set; table-sourced Reject (§2.3).
            disposition = EE_TOTALIZATION_TABLE.lookup(
                StructuralAction.META, FailureClass.UNSUPPORTED_ACTION
            )
            assert isinstance(disposition, Reject)
            _append_ee_replay_adjudication(
                adjudications_out,
                kind=disposition.code,
                message="EE replay skipped unsupported action.",
                op=op,
                detail={"action": action, "target": str(op.target)},
            )
            continue

        pre_op_body = body
        # ── Seam call (design §3.1): apply this body op through the unified
        # per-op kernel. The EE materializer carries the ``_ee_apply_op`` CoW
        # dispatch (and surfaces the recovery-retarget prefixes); the seam owns
        # the ``applied`` derivation (``new_state is not base_state`` — EE's
        # body-identity ``changed`` signal) and the (here-disabled)
        # receipt/coverage outputs. The boundary gate is ``off`` here: EE keeps
        # its own per-op probe below so it stays the single producer of the
        # projected mutation-boundary observation (byte-identical env-ON output).
        applied_result: AppliedOp[IRNode] = apply_op(
            body,
            op,
            provenance=op.source,
            profile=ee_apply_profile,
            source_statute=op.source.statute_id if op.source is not None else "",
        )
        new_body = applied_result.new_state
        # ── I1-strong conservation: derive the applied signal from the CONTENT
        # footprint, not object identity (#185). ───────────────────────────────
        # The canonical seam already computed the identity-pruned content
        # footprint and retained the materializer's claim separately. Reuse its
        # landed verdict; re-diffing here would duplicate the invariant proof and
        # add another O(tree) walk per operation.
        changed = applied_result.applied
        body = new_body

        # ── B-enforcement increment 4 (LS-03): drain the seam's OBSERVE lane. ──
        # The universal apply seam now runs EE's REAL ``_ee_section_occupancy``
        # resolver and routes any invalid (action, from-occupancy) transition to
        # ``AppliedOp.observations`` (NEVER to ``findings`` while ``boundary_mode=
        # "off"`` — production output stays byte-identical). When the caller asks
        # for the observations (``seam_observations_out`` provided — the corpus
        # occupancy-cleanliness MEASUREMENT and the block-promotion decision read
        # it), they are appended here verbatim. Default ``None`` is a pure no-op:
        # production replay never allocates or reads the lane, so byte-identity is
        # unconditional.
        if seam_observations_out is not None and applied_result.observations:
            seam_observations_out.extend(applied_result.observations)

        # ── LS-01 BLOCK-mode violation surfacing (#108-EE). ──────────────────
        # With ``boundary_mode="block"`` the seam routes a genuine out-of-boundary
        # write to the strict ``APPLY.MUTATION_BOUNDARY_VIOLATION_AT_OP`` on
        # ``AppliedOp.findings`` (NOT ``observations``). EE's bare apply lane has
        # no production ``findings`` channel, so surface any seam findings as a
        # blocking EE adjudication rather than silently dropping them (the
        # never-silently-dropped contract). On the proven-clean corpus this loop
        # NEVER fires (0 corpus violations), so production output stays
        # byte-identical; a FUTURE genuinely-escaping op fails loud here. The
        # occupancy block gate's strict ``APPLY.OCCUPANCY_TRANSITION_BLOCKED``
        # findings (LS-03, inc 4) surface through the same drain.
        if applied_result.findings and adjudications_out is not None:
            for finding in applied_result.findings:
                f_kind = getattr(finding, "kind", "")
                f_detail = getattr(finding, "detail", None) or {}
                _append_ee_replay_adjudication(
                    adjudications_out,
                    kind="ee_replay_apply_seam_block_violation",
                    message=(
                        "EE apply-seam BLOCK gate emitted a strict violation: "
                        f"{f_kind}."
                    ),
                    op=op,
                    detail={
                        "action": action,
                        "target": str(op.target),
                        "finding_kind": str(f_kind),
                        "finding_detail": {
                            str(k): str(v) for k, v in dict(f_detail).items()
                        },
                    },
                )

        # ── XP-06 per-op WriteReceipt emission (§2.3 receipt contract). ───────
        # EE was the only frontend with ZERO ``WriteReceipt`` construction sites
        # (cross-jurisdiction parity audit). Close the carrier gap with an EE-owned
        # emitter (``estonia/ee_write_receipts.emit_ee_op_receipt``) mirroring UK's
        # ``uk_write_receipts.emit_uk_op_receipt``. Emit exactly one receipt for
        # every landed EE write (``changed`` is the seam's body-identity signal),
        # synthesizing the §2.3 fields from the per-op before/after diff
        # (``pre_op_body`` → ``new_body`` bracket exactly one applied op).
        #
        # Additive + byte-stable: the receipt is produced ONLY when the caller
        # opts in via ``write_receipts_out`` (default ``None`` is a pure no-op —
        # no snapshot diff is taken, production replay output is byte-identical).
        # An op that landed no change (``changed`` False) emits no receipt — the
        # ``ee_replay_noop`` adjudication carries that witness, mirroring the
        # sibling emitters' empty-diff skip.
        if write_receipts_out is not None and changed:
            receipt = emit_ee_op_receipt(pre_op_body, new_body, op)
            if receipt is not None:
                write_receipts_out.append(receipt)

        # §2.9 guard-liveness: EE is the first non-UK/non-FI consumer of the
        # core per-op mutation-boundary audit (LS-01 / D1). Default-OFF
        # observation-only probe — runs only on a landed write (``changed``) and
        # only when ``LAWVM_EE_MUTATION_BOUNDARY_PER_OP=1``; projects any
        # out-of-boundary changed path into the EE adjudication sink without
        # mutating the body or blocking the op. With the flag unset the call is
        # skipped entirely so production replay stays byte-identical. The
        # recovery-retarget prefixes the materializer surfaced are threaded here
        # (the seam carries them on ``AppliedOp.declared_recovery_prefixes``).
        if changed and _ee_mutation_boundary_probe_enabled():
            _ee_probe_op_mutation_boundary(
                before=pre_op_body,
                after=new_body,
                op=op,
                op_id=op.op_id,
                adjudications_out=adjudications_out,
                source_statute=op.source.statute_id if op.source is not None else "",
                declared_recovery_prefixes=applied_result.declared_recovery_prefixes,
            )

        if (
            not changed
            and adjudications_out is not None
            and any(
                adjudication.op_id == op.op_id
                and adjudication.kind
                in {
                    _EE_REPLAY_FLAT_PATH_TARGET_AMBIGUOUS_RULE,
                    "ee_replay_target_not_found",
                }
                for adjudication in adjudications_out
            )
        ):
            continue

        target_resolved: bool = True
        flat_path_ambiguity: list[tree_ops.AmbiguousLookupError] = []
        if op.target.path:
            target_path = _address_to_path(op.target)
            if action == "insert":
                target_resolved = _ee_resolve_parent_path(pre_op_body, target_path) is not None
            elif action == "renumber":
                destination_path = _address_to_path(op.destination) if op.destination is not None else ()
                destination_resolved = False
                if destination_path:
                    destination_resolved = (
                        _ee_resolve_full_path(
                            pre_op_body,
                            destination_path,
                            ambiguous_out=flat_path_ambiguity,
                        )
                        is not None
                        or _ee_resolve_parent_path(pre_op_body, destination_path) is not None
                    )
                target_resolved = (
                    _ee_resolve_full_path(
                        pre_op_body,
                        target_path,
                        ambiguous_out=flat_path_ambiguity,
                    )
                    is not None
                    and destination_resolved
                )
            else:
                target_resolved = (
                    _ee_resolve_full_path(
                        pre_op_body,
                        target_path,
                        ambiguous_out=flat_path_ambiguity,
                    )
                    is not None
                    or (
                        action == "replace"
                        and _ee_resolve_inline_item_singleton_subsection_path(pre_op_body, target_path)
                        is not None
                    )
                    or (
                        action == "text_replace"
                        and adjudications_out is not None
                        and any(
                            adjudication.op_id == op.op_id
                            and adjudication.kind == _EE_TEXT_REPLACE_UNIQUE_DESCENDANT_ITEM_RULE
                            for adjudication in adjudications_out
                        )
                    )
                    or (
                        action == "text_replace"
                        and adjudications_out is not None
                        and any(
                            adjudication.op_id == op.op_id
                            and adjudication.kind == _EE_TEXT_REPLACE_NUMBERED_SUBSECTION_BY_OLD_TEXT_RULE
                            for adjudication in adjudications_out
                        )
                    )
                    or (
                        action == "replace"
                        and adjudications_out is not None
                        and any(
                            adjudication.op_id == op.op_id
                            and adjudication.kind == _EE_SECTION_ITEM_REPLACE_UNIQUE_DESCENDANT_RULE
                            for adjudication in adjudications_out
                        )
                    )
                )
        if flat_path_ambiguity and not target_resolved:
            _append_ee_replay_adjudication(
                adjudications_out,
                kind=_EE_REPLAY_FLAT_PATH_TARGET_AMBIGUOUS_RULE,
                message=(
                    "EE replay refused a flat-path target: multiple nodes share "
                    "the addressed kind and label, so the first match was not applied."
                ),
                op=op,
                detail={
                    "action": action,
                    "target": str(op.target),
                    "ambiguity_count": len(flat_path_ambiguity),
                    "match_witnesses": [str(exc)[:400] for exc in flat_path_ambiguity],
                },
            )
            continue
        if not target_resolved:
            # θ: (·, target_absent) — the op's target address does not resolve.
            # EE's code is uniform across the resolving actions, so the canonical
            # REPLACE cell is the source of the code (mirrors SE's routing);
            # table-sourced Reject (§2.3).
            disposition = EE_TOTALIZATION_TABLE.lookup(
                StructuralAction.REPLACE, FailureClass.TARGET_ABSENT
            )
            assert isinstance(disposition, Reject)
            _append_ee_replay_adjudication(
                adjudications_out,
                kind=disposition.code,
                message="EE replay skipped operation: target not found.",
                op=op,
                detail={"action": action, "target": str(op.target)},
            )
            continue

        if not changed:
            # θ: (·, content_identical) — the op resolved and applied but landed
            # no content write (the #185 I1-strong conservation cell). EE's no-op
            # code is uniform across the resolving actions, so the canonical
            # REPLACE cell is the source of the code; NoopIdempotent (§2.3).
            disposition = EE_TOTALIZATION_TABLE.lookup(
                StructuralAction.REPLACE, FailureClass.CONTENT_IDENTICAL
            )
            assert isinstance(disposition, NoopIdempotent)
            _append_ee_replay_adjudication(
                adjudications_out,
                kind=disposition.code,
                message="EE replay emitted no-op for operation.",
                op=op,
                detail={"action": action, "target": str(op.target)},
            )

        blame_path = op.target.path
        if action == "renumber" and op.destination is not None and op.destination.path:
            blame_path = op.destination.path
        if blame_map is not None and blame_path:
            addr_key = "/".join(f"{k}:{v}" for k, v in blame_path)
            blame_map[addr_key] = op

        if lo_ops_out is not None and changed:
            # Determine the full path to the affected node in the updated body.
            # For repeal, the node is gone — use a deep find on the pre-op path
            # elements to locate the section-level ancestor that still exists.
            # For others, find the leaf in the updated body.
            op_target_path = list(op.target.path)
            if action == "repeal":
                # Node removed — find section-level ancestor that still exists.
                # Walk up the op path to find the nearest surviving ancestor.
                full_ancestor: tree_ops.Path | None = None
                for depth in range(len(op_target_path), 0, -1):
                    ancestor_path = _ee_resolve_full_path(body, tuple(op_target_path[:depth]))
                    if ancestor_path is not None:
                        full_ancestor = ancestor_path
                        break
                if full_ancestor is not None:
                    snap_path = _ee_section_snapshot_path(full_ancestor)
                    if snap_path is not None:
                        snap_node = tree_ops.resolve(body, list(snap_path))
                        if snap_node is not None:
                            lo_ops_out.append(
                                LegalOperation(
                                    op_id=f"ee_snap_{op.sequence}",
                                    sequence=op.sequence,
                                    action=_to_structural_action("replace"),
                                    target=LegalAddress(path=tuple(snap_path)),
                                    payload=snap_node,
                                    source=op.source,
                                )
                            )
                        else:
                            # Entire section repealed — tombstone
                            lo_ops_out.append(
                                LegalOperation(
                                    op_id=f"ee_snap_{op.sequence}",
                                    sequence=op.sequence,
                                    action=_to_structural_action("repeal"),
                                    target=LegalAddress(path=tuple(snap_path)),
                                    payload=None,
                                    source=op.source,
                                )
                            )
            else:
                # For replace/insert/text_replace: find the leaf in the
                # updated body, then truncate to section level.
                if not op_target_path:
                    # Global text_replace (empty path) — snapshot only sections
                    # that actually changed. Walk pre- and post-op body in
                    # parallel, emitting snapshots for sections whose identity
                    # differs (i.e., the text_replace actually hit them).
                    def _find_sections(node, path=()):
                        results = []
                        for ch in node.children:
                            ch_path = path + (
                                (ch.kind.value, ch.label or ""),
                            )
                            if ch.kind == IRNodeKind.SECTION:
                                results.append((ch_path, ch))
                            elif ch.kind in (IRNodeKind.CHAPTER, IRNodeKind.PART, IRNodeKind.DIVISION):
                                results.extend(_find_sections(ch, ch_path))
                        return results

                    pre_secs = {p: n for p, n in _find_sections(pre_op_body)}
                    for sec_path_tuple, sec_node in _find_sections(body):
                        pre_node = pre_secs.get(sec_path_tuple)
                        if pre_node is None or pre_node is not sec_node:
                            lo_ops_out.append(
                                LegalOperation(
                                    op_id=f"ee_snap_{op.sequence}_{sec_node.label}_{len(lo_ops_out)}",
                                    sequence=op.sequence,
                                    action=_to_structural_action("replace"),
                                    target=LegalAddress(path=tuple(sec_path_tuple)),
                                    payload=sec_node,
                                    source=op.source,
                                )
                            )
                    continue  # skip the leaf-based path below
                if op.action == "renumber" and op.destination is not None and op.destination.path:
                    op_target_path = list(op.destination.path)
                if (
                    action == "replace"
                    and adjudications_out is not None
                    and any(
                        adjudication.op_id == op.op_id
                        and adjudication.kind == _EE_SECTION_ITEM_REPLACE_UNIQUE_DESCENDANT_RULE
                        for adjudication in adjudications_out
                    )
                ):
                    recovered_snapshot_path = _ee_resolve_section_item_unique_descendant_path(body, tuple(op.target.path))
                    if recovered_snapshot_path is not None:
                        op_target_path = list(recovered_snapshot_path)
                leaf_kind, leaf_label = op_target_path[-1]
                full_path = tree_ops.find(body, leaf_kind, leaf_label)
                if full_path is not None:
                    snap_path = _ee_section_snapshot_path(full_path)
                    if snap_path is not None:
                        snap_node = tree_ops.resolve(body, list(snap_path))
                        if snap_node is not None:
                            lo_ops_out.append(
                                LegalOperation(
                                    op_id=f"ee_snap_{op.sequence}",
                                    sequence=op.sequence,
                                    action=_to_structural_action("replace"),
                                    target=LegalAddress(path=tuple(snap_path)),
                                    payload=snap_node,
                                    source=op.source,
                                )
                            )

    if title_noop_preserved_input and replayed is statute and body is statute.body:
        return statute
    return IRStatute(
        statute_id=replayed.statute_id,
        title=replayed.title,
        body=body,
        supplements=list(replayed.supplements),
        metadata=dict(replayed.metadata),
    )


# ---------------------------------------------------------------------------
# Typed apply-result carrier (AGENTS.md §1.8 — replay conservation contract).
#
# The classic ``apply_ee_ops`` returns only the mutated :class:`IRStatute` and
# shuttles skipped-op evidence through an ``adjudications_out`` out-parameter.
# The AGENTS.md §1.8 contract requires the apply path to return accepted AND
# rejected carriers (``FilterResult`` shape) so a downstream consumer cannot
# silently lose track of filtered ops. ``apply_ee_ops_conserved`` is the typed
# wrapper that mirrors ``apply_ee_ops``'s behaviour and surfaces both lanes
# via the contract-shape FilterResult[LegalOperation]. Production routing to
# the conserved wrapper is a separate per-frontend decision (AGENTS.md §1.8);
# this wrapper is added WITHOUT touching callers.
# ---------------------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class EEApplyResult:
    """Typed apply-result conservation carrier (AGENTS.md §1.8).

    Mirrors the FilterResult contract shape: every op in the input set is
    either in ``applied_ops`` (its binding landed in the output statute) or
    surfaces as a :class:`RejectedItem[LegalOperation]` witness in
    ``skipped_items`` with a ``reason`` / ``reason_code`` and ``blocking``
    disposition. The mutation footprint (the IRStatute returned by
    :func:`apply_ee_ops`) is the ``statute`` field.

    The ``filter_result`` field is the canonical ``FilterResult`` projection
    of the same accepted/rejected partition, so callers that already consume
    the shared core type can reuse it without unpacking ``applied_ops`` /
    ``skipped_items`` separately. Cross-act findings (e.g. the §1.7 same-moment
    finding emitted by
    :func:`lawvm.core.cross_act_same_moment.detect_cross_act_same_moment_conflicts`
    with ``finder_kind_prefix="ee"``) carry an empty ``op_id`` so they DO NOT
    mark any op as rejected — those ops WERE applied (in sequence order); the
    finding is a cross-cutting evidence row, not a per-op skip.

    Recovery-rule adjudications (e.g. ``ee_text_replace_unique_descendant_*`` /
    ``ee_section_item_replace_unique_descendant_item`` /
    ``ee_repeated_section_heading_body_split``) are emitted by the bare variant
    when an op is APPLIED via a named recovery transformation, NOT when it is
    skipped. They are therefore intentionally NOT in
    :data:`_EE_SKIP_ADJUDICATION_KINDS`; only the genuine per-op skip kinds
    (``ee_replay_*_skipped`` / ``ee_replay_*_unsupported_*`` /
    ``ee_replay_target_not_found`` / ``ee_replay_noop`` /
    ``ee_replay_statute_title_noop`` /
    ``ee_replay_unsupported_statute_title_action``) mark an op as rejected.
    """

    statute: IRStatute
    filter_result: "FilterResult[LegalOperation]"
    conservation_report: "FilterConservationReport"

    def __post_init__(self) -> None:
        assert_filter_conservation_report_matches_result(
            self.filter_result, self.conservation_report
        )

    @property
    def applied_ops(self) -> tuple["LegalOperation", ...]:
        return self.filter_result.accepted_items

    @property
    def skipped_items(self) -> tuple["RejectedItem[LegalOperation]", ...]:
        return self.filter_result.rejected_items


# Per-op skip adjudication kinds emitted by :func:`apply_ee_ops`. Each is
# emitted ONLY at a per-op skip path that emits an adjudication and then
# ``continue``s (the op is NOT applied, or its apply produced no body change).
# Recovery-rule adjudications (``ee_text_replace_unique_descendant_*`` /
# ``ee_section_item_replace_unique_descendant_item`` /
# ``ee_repeated_section_heading_body_split``) are emitted when an op WAS
# applied (with a named recovery transformation); they are intentionally
# excluded from this set. Cross-act findings (e.g.
# :data:`EE_SAME_MOMENT_AMBIGUITY_RULE_ID`) carry an empty ``op_id`` and thus
# cannot be in this set; they surface as evidence without partition impact.
_EE_SKIP_ADJUDICATION_KINDS = frozenset(
    {
        "ee_replay_unparsed_operation_skipped",
        "ee_replay_meta_non_body_skipped",
        "ee_replay_unsupported_statute_title_action",
        "ee_replay_statute_title_noop",
        "ee_replay_unsupported_action",
        "ee_replay_target_not_found",
        "ee_replay_flat_path_target_ambiguous",
        "ee_replay_noop",
        "ee_replay_apply_seam_block_violation",
        "ee_same_moment_cross_act_incompatible_payload_withheld",
    }
)


def apply_ee_ops_conserved(
    statute: IRStatute,
    ops: list[LegalOperation] | tuple["LegalOperation", ...],
    *,
    blame_map: dict[str, LegalOperation] | None = None,
    lo_ops_out: list[LegalOperation] | None = None,
    adjudications_out: list[CompileAdjudication] | None = None,
    seam_observations_out: list[Finding] | None = None,
    write_receipts_out: list[WriteReceipt] | None = None,
) -> EEApplyResult:
    """Apply an Estonia op set with a typed conservation receipt (§1.8).

    Mirrors :func:`apply_ee_ops` exactly (same replay semantics, same
    ``blame_map`` / ``lo_ops_out`` / ``adjudications_out`` side channels — when
    the caller passes them, both the conserved typed result AND the existing
    descriptive adjudications are populated, including the §1.7 same-moment
    cross-act finding emitted by the pre-pass wired into :func:`apply_ee_ops`).
    Returns a :class:`EEApplyResult` whose ``filter_result`` partitions every
    input op into accepted (its replay applied) or rejected (its replay
    skipped, with a witness adjudication carrying the reason). The contract
    is monotone: every input op ends up either accepted or rejected, never
    silently dropped.

    The partition keys on ``op_id`` (the EE bare variant emits one
    ``CompileAdjudication`` per skipped op carrying that op's ``op_id``). An
    op is rejected iff its ``op_id`` appears in a per-op SKIP adjudication
    (``_EE_SKIP_ADJUDICATION_KINDS``). Cross-act findings (empty ``op_id``)
    and recovery-rule adjudications (``ee_text_replace_unique_descendant_*`` /
    ``ee_section_item_replace_unique_descendant_item`` /
    ``ee_repeated_section_heading_body_split``) do NOT mark an op as rejected —
    they record cross-cutting evidence or transformations that WERE applied.
    Empty or duplicate ``op_id`` values would mis-partition and are rejected
    with a ``ValueError`` rather than silently dropping or mis-bucketing an op.
    """
    ops_list = list(ops)
    # Conservation requires a robust op IDENTITY for the accepted/rejected
    # partition. The op_id string is NOT a safe identity key: it defaults to
    # "" (a SKIPPED op with an empty op_id would be filtered out of the
    # skipped set and silently land in the accepted lane — a §1.8
    # "never silently dropped" violation) and it is not guaranteed unique
    # (a duplicate/shared op_id mis-partitions both ops). Fail loud on either
    # degenerate case so the op_id-keyed partition below is provably bijective.
    op_ids = [op.op_id for op in ops_list]
    if any(not op_id for op_id in op_ids):
        empty_positions = [i for i, op_id in enumerate(op_ids) if not op_id]
        raise ValueError(
            "apply_ee_ops_conserved requires every op to carry a non-empty op_id "
            "(the conservation partition keys on op_id and an empty op_id would be "
            f"silently dropped from the skipped lane). Empty op_id at positions {empty_positions}."
        )
    if len(set(op_ids)) != len(op_ids):
        counts = Counter(op_ids)
        duplicates = sorted(op_id for op_id, n in counts.items() if n > 1)
        raise ValueError(
            "apply_ee_ops_conserved requires op_ids to be unique (the conservation "
            "partition keys on op_id and duplicate op_ids would mis-partition). "
            f"Duplicate op_ids: {duplicates}."
        )
    # Trust the bare-apply contract: ``apply_ee_ops`` appends each per-op
    # adjudication to ``adjudications_out`` in place via
    # :func:`_append_ee_replay_adjudication` (``.append`` on the passed list
    # — never a re-bind). Routing the caller's list directly through bare
    # apply means a mid-apply raise (e.g. the §1.10 fail-loud path under
    # ``strict_action_family=True`` for NO/EU-style future EE strict modes,
    # or any other bare-apply exception) preserves the recovery adjudication
    # witnesses emitted BEFORE the raise on the caller's accumulator — the
    # caller can then diagnose via the partial adjudications (AGENTS.md §1.0
    # evidence is not silently destroyed). When the caller did not pass an
    # ``adjudications_out``, use a throwaway local buffer so bare-apply's
    # mutations stay scoped and the partition below still has a source to
    # read from.
    adjudications: list[CompileAdjudication] = (
        adjudications_out if adjudications_out is not None else []
    )
    applied_statute = apply_ee_ops(
        statute,
        ops_list,
        blame_map=blame_map,
        lo_ops_out=lo_ops_out,
        adjudications_out=adjudications,
        seam_observations_out=seam_observations_out,
        write_receipts_out=write_receipts_out,
    )
    # Partition: an op is REJECTED iff its op_id appears on a per-op SKIP
    # adjudication. Cross-act findings (empty op_id) and recovery-rule
    # adjudications (e_repeated_section_heading_body_split /
    # ee_text_replace_unique_descendant_* etc.) record transformations or
    # cross-act evidence, NOT skips; they must NOT mark their op as rejected.
    # See ``_EE_SKIP_ADJUDICATION_KINDS`` above.
    skipped_op_ids = {
        a.op_id
        for a in adjudications
        if a.op_id and a.kind in _EE_SKIP_ADJUDICATION_KINDS
    }
    accepted: list[LegalOperation] = []
    rejected: list[RejectedItem[LegalOperation]] = []
    for op in ops_list:
        if op.op_id in skipped_op_ids:
            matching = [a for a in adjudications if a.op_id == op.op_id and a.kind in _EE_SKIP_ADJUDICATION_KINDS]
            reason = matching[0].message if matching else "EE replay op skipped without a typed reason."
            reason_code = matching[0].kind if matching else "ee_replay_skipped_unspecified"
            rejected.append(
                RejectedItem(
                    item=op,
                    reason=reason,
                    reason_code=reason_code,
                    # Historical EE skip adjudications default to blocking=True
                    # on their broad carrier even though the conserved API has
                    # always classified them as ordinary recorded skips. Preserve
                    # that contract; only the enforcing apply-seam rejection is a
                    # genuinely blocking FilterResult item. Same-moment
                    # withholding is likewise an enforcing admission rejection.
                    blocking=(
                        reason_code
                        in {
                            "ee_replay_apply_seam_block_violation",
                            "ee_same_moment_cross_act_incompatible_payload_withheld",
                        }
                    ),
                )
            )
        else:
            accepted.append(op)
    # Propagation: bare apply already mutated ``adjudications_out`` in place
    # (the caller's list when one was provided) — no local-copy / clear /
    # extend round-trip needed. The previous local-copy-then-extend pattern
    # silently dropped bare-apply's partial adjudication witness when bare
    # apply raised mid-fold (the §1.0 evidence-loss failure); routing the
    # caller's list directly closes that hole.
    filter_result = FilterResult(
        accepted_items=tuple(accepted),
        rejected_items=tuple(rejected),
    )
    return EEApplyResult(
        statute=applied_statute,
        filter_result=filter_result,
        conservation_report=assert_filter_result_conservation(ops_list, filter_result),
    )
