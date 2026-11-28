"""UK source-table elaboration helpers."""
import functools
import re
from lxml import etree as ET
from dataclasses import dataclass, replace as dc_replace
from typing import Any, NamedTuple
from collections.abc import Sequence

from lawvm.core.ir import LegalAddress
from lawvm.core.mutation_boundary import TreePath
from lawvm.core.quirks_disposition import QuirksDisposition
from lawvm.core.regex_safety import compile_classifier_regex
from lawvm.core.semantic_types import FacetKind
from lawvm.core.timeline_addresses import legal_address_identity_token
from lawvm.uk_legislation.canonicalize import UK_SUPPLEMENTS_ROOT
from lawvm.uk_legislation.affecting_act_commencement import _normalize_schedule_part_label
from lawvm.uk_legislation.affecting_class import (
    _UK_AFFECTING_URI_SLUG_RE,
    UnmappedAffectingClass,
    affecting_class_slug,
    is_affecting_class_recognized,
)
from lawvm.uk_legislation.effects import UKEffectRecord
from lawvm.uk_legislation.lowering_records import (
    _append_uk_effect_lowering_observation,
    _append_uk_effect_lowering_rejection,
)
from lawvm.uk_legislation.ordinals import _uk_ordinal_to_int
from lawvm.uk_legislation import provision_extractor as _provision_extractor
from lawvm.uk_legislation.uk_grafter import _clean_num
from lawvm.uk_legislation.xml_helpers import _RootScopedCache, _tag, _text_content

# Keep the historical table_sources names as compatibility aliases while the
# duplicate-preserving index is built alongside the extraction context.
_SOURCE_ID_ELEMENTS_CACHE = _provision_extractor._SOURCE_ID_ELEMENTS_CACHE
_source_elements_by_id = _provision_extractor._source_elements_by_id

_UK_REPEAL_TABLE_QUOTED_WORDS_TEXT_REPEAL_RULE_ID = (
    "uk_effect_repeal_table_quoted_words_text_repeal"
)
_UK_FLAT_REPEAL_SCHEDULE_QUOTED_WORDS_TEXT_REPEAL_RULE_ID = (
    "uk_effect_flat_repeal_schedule_quoted_words_text_repeal"
)
_UK_FLAT_REPEAL_SCHEDULE_STRUCTURAL_REPEAL_RULE_ID = (
    "uk_effect_flat_repeal_schedule_structural_repeal"
)
_UK_REPEAL_TABLE_SENTENCE_TEXT_REPEAL_RULE_ID = (
    "uk_effect_repeal_table_sentence_text_repeal"
)
_UK_REPEAL_TABLE_DEFINITION_ENTRY_TEXT_REPEAL_RULE_ID = (
    "uk_effect_repeal_table_definition_entry_text_repeal"
)
_UK_REPEAL_TABLE_DEFINITION_CHILD_TEXT_REPEAL_RULE_ID = (
    "uk_effect_repeal_table_definition_child_text_repeal"
)
_UK_REPEAL_TABLE_SOURCE_GROUP_SCOPED_RULE_ID = (
    "uk_effect_repeal_table_source_group_scoped"
)
_UK_REPEAL_TABLE_COMMENT_ROW_DISAMBIGUATED_RULE_ID = (
    "uk_effect_repeal_table_comment_row_disambiguated"
)
_UK_REPEAL_TABLE_SOURCE_ANCESTOR_TARGET_RULE_ID = (
    "uk_effect_repeal_table_source_ancestor_target_recovered"
)
_UK_REPEAL_TABLE_MULTI_QUOTED_WORDS_RULE_ID = (
    "uk_effect_repeal_table_multiple_quoted_words_selector"
)
_UK_QUOTED_TEXT_RE = compile_classifier_regex(r"[“\"'‘].*?[”\"'’]", classifier_id="uk_legislation.table_sources.uk_quoted_text_re", enable_prefilter=False)
_UK_SHORT_TITLE_YEAR_RE = compile_classifier_regex(r"\b(?:1[6-9]|20)\d{2}\b", classifier_id="uk_legislation.table_sources.uk_short_title_year_re", enable_prefilter=False)
_UK_FLAT_REPEAL_SCHEDULE_CITATION_RE = re.compile(
    r"\b(?:1[6-9]|20)\d{2}\s*\(\s*(?:c\.?|asp|s\.?\s*i\.?|si|uksi)\s*[^)]*\)",
    flags=re.I,
)
_UK_REPEAL_TABLE_SECTION_DASH_RE = re.compile(
    r"^(?P<context>In\s+section\s+[0-9A-Za-z]+)\s*(?:--|[-\u2013\u2014])\s*(?P<body>.+)$",
    flags=re.I,
)
_UK_REPEAL_TABLE_SECTION_CONTEXT_RE = re.compile(
    r"^(?P<context>In\s+section\s+[0-9A-Za-z]+)\s*,\s*(?P<body>.+)$",
    flags=re.I,
)
_UK_REPEAL_TABLE_EXTENT_SPLIT_RE = re.compile(
    r"(?<=\.)\s+(?=(?:In\s+)?(?:part|parts|chapter|chapters|section|sections|schedule|paragraph)\b)",
    flags=re.I,
)
_UK_REPEAL_TABLE_QUOTED_CLAUSE_RE = compile_classifier_regex(r'(?:["“][^"”]*["”]|‘[^’]*’)', classifier_id="uk_legislation.table_sources.uk_repeal_table_quoted_clause_re", enable_prefilter=True)
_UK_TABLE_TARGET_CONTEXT_PAREN_RE = compile_classifier_regex(
    r"\((?=[^)]*\s)[^)]*\b(?:act|article|effect|instrument|order|regulations?|section|virtue)\b[^)]*\)",
    flags=re.I,
          classifier_id="uk_legislation.table_sources.uk_table_target_context_paren_re",
          enable_prefilter=False,
)
_UK_TABLE_TARGET_REFERENCE_TAIL_RE = re.compile(
    r"\bthe\s+references?\s+to\s+.+$",
    flags=re.I,
)
_UK_REPEAL_TABLE_TEXT_REWRITE_TERM_RE = compile_classifier_regex(
    r"\b(?:word|words|definition|entry|entries)\b",
    classifier_id="uk_legislation.table_sources.uk_repeal_table_text_rewrite_term_re",
    enable_prefilter=True
)
_UK_WORD_OR_WORDS_RE = compile_classifier_regex(r"\b(?:word|words)\b", re.I, classifier_id="uk_legislation.table_sources.uk_word_or_words_re", enable_prefilter=True)
_UK_REPEAL_TABLE_DEFINITION_ENTRY_TERM_RE = compile_classifier_regex(
    r"\b(?:definition|entry|entries)\b",
    flags=re.I,
          classifier_id="uk_legislation.table_sources.uk_repeal_table_definition_entry_term_re",
          enable_prefilter=True,
)
_UK_THAT_ACT_SCHEDULE_COLUMN_RE = compile_classifier_regex(
    r"\bthat\s+(?:act|schedule|column)\b",
    re.I,
    classifier_id="uk_legislation.table_sources.uk_that_act_schedule_column_re",
    enable_prefilter=True,
)
_UK_ENTRIES_RE = compile_classifier_regex(r"\bentries\b", re.I, classifier_id="uk_legislation.table_sources.uk_entries_re", enable_prefilter=True)
_UK_ENTRY_FOR_OR_RELATING_TO_RE = compile_classifier_regex(
    r"\bentry\s+(?:for|relating\s+to)\b",
    re.I,
    classifier_id="uk_legislation.table_sources.uk_entry_for_or_relating_to_re",
    enable_prefilter=False,
)
_UK_SOURCE_ENTRY_PROVISION_REF_RE = re.compile(
    r"\bSch(?:edule)?\.?\s*(?P<schedule>[0-9A-Za-z]+)\s+"
    r"(?:para(?:graph)?\.?)\s*(?P<paragraph>[0-9A-Za-z]+)"
    r"(?P<labels>(?:\s*\(\s*[0-9A-Za-z]+\s*\)){1,3})",
    re.I,
)
_UK_SOURCE_COLUMN_PROVISION_REF_RE = re.compile(
    r"\bSch(?:edule)?\.?\s*(?P<schedule>[0-9A-Za-z]+)\s+"
    r"(?:para(?:graph)?\.?)\s*(?P<paragraph>[0-9A-Za-z]+)"
    r"(?P<labels>(?:\s*\(\s*[0-9A-Za-z]+\s*\)){0,3})",
    re.I,
)
_UK_SOURCE_ENTRY_COLUMN_RE = re.compile(
    r"\b(?:the\s+)?(?P<ordinal>first|second|third|fourth|fifth|sixth|"
    r"seventh|eighth|ninth|tenth)\s+column\b",
    re.I,
)
_UK_SOURCE_ENTRY_ACTION_RE = compile_classifier_regex(
    r"\b(?:omit|omits|omitted|repeal|repeals|repealed|delete|deletes|"
    r"deleted|remove|removes|removed)\b",
    re.I,
    classifier_id="uk_legislation.table_sources.uk_source_entry_action_re",
    enable_prefilter=True,
)
_UK_REPEAL_TABLE_SOURCE_GROUP_REF_RE = compile_classifier_regex(
    r"\bSch(?:edule)?s?\.?\s*(?P<schedule>\d+[A-Za-z]*)\s+"
    r"(?:Pt|Part)\.?\s*(?P<part>[IVXLCDM]+|\d+[A-Za-z]*)\s*"
    r"\(\s*(?P<group>\d+[A-Za-z]*)\s*\)",
    flags=re.I,
    classifier_id="uk_repeal_table_source_group_reference",
)
_UK_REPEAL_TABLE_GROUP_LABEL_RE = compile_classifier_regex(
    r"^\s*\(\s*(?P<label>\d+[A-Za-z]*)\s*\)",
    re.I,
    classifier_id="uk_legislation.table_sources.uk_repeal_table_group_label_re",
    enable_prefilter=True,
)
_UK_PARAGRAPH_SCOPE_RE = compile_classifier_regex(
    r"\b(?:paragraphs?|paras?\.?|sub-?paragraphs?|subsections?)\b",
    re.I,
    classifier_id="uk_legislation.table_sources.uk_paragraph_scope_re",
    enable_prefilter=True,
)
_UK_CONTAINER_BOUNDARY_RE = compile_classifier_regex(
    r"\b(?:section|sections|s|schedule|schedules|sch|part|pt|chapter|ch)\.?\s+(?:\d+|[a-zA-Z]\b)",
    flags=re.I,
    classifier_id="uk_container_boundary",
)
_UK_CONTAINER_CONNECTOR_BOUNDARY_RE = compile_classifier_regex(
    r"(?:\b(?:to|and)|[,;])\s+\d+[a-z]?\b",
    flags=re.I,
    classifier_id="uk_container_connector_boundary",
)
_UK_CONTAINER_DESCENDANT_MARKER_RE = compile_classifier_regex(
    r"(?:\(\s*\d+[a-z]?\s*\)|\b(?:subsection|paragraph|sub-?paragraph|subparagraph)\b)",
    flags=re.I,
    classifier_id="uk_container_descendant_marker",
)
_UK_QUOTED_TEXT_STRIP_RE = compile_classifier_regex(r"[“\"'‘].*?[”\"'’]", classifier_id="uk_legislation.table_sources.uk_quoted_text_strip_re", enable_prefilter=False)
_UK_REPEAL_TABLE_STRUCTURAL_TERM_RE = compile_classifier_regex(
    r"\b(?:part|parts|chapter|chapters|section|sections|schedule|schedules|paragraph|paragraphs|"
    r"subsection|subsections|sub-?paragraph|sub-?paragraphs)\b",
    classifier_id="uk_legislation.table_sources.uk_repeal_table_structural_term_re",
    enable_prefilter=True
)
_UK_SCHEDULE_NESTED_PARAGRAPH_RANGE_RE = re.compile(
    r"\bparagraphs?\s+"
    r"(?P<parent>\d+[a-z]?)\s*\(\s*(?P<start>[0-9a-z]+)\s*\)"
    r"\s*(?:to|-|–|—)\s*"
    r"(?:(?P<end_parent>\d+[a-z]?)\s*)?"
    r"\(\s*(?P<end>[0-9a-z]+)\s*\)",
    flags=re.I,
)
_UK_SCHEDULE_WORD_RE = compile_classifier_regex(r"\b(?:schedule|schedules|sch|schs)\b\.?", classifier_id="uk_legislation.table_sources.uk_schedule_word_re", enable_prefilter=True)
_UK_SCHEDULE_SEGMENT_BOUNDARY_RE = compile_classifier_regex(
    r"\b(?:part|pt|section|sections|s|paragraph|paragraphs|para|paras)\b\.?|;",
    classifier_id="uk_legislation.table_sources.uk_schedule_segment_boundary_re",
    enable_prefilter=True
)
_UK_SECTION_LABEL_CLEAN_RE = compile_classifier_regex(r"[^0-9a-z]", classifier_id="uk_legislation.table_sources.uk_section_label_clean_re", enable_prefilter=False)
_UK_SECTION_SIMPLE_RANGE_RE = compile_classifier_regex(
    r"\bsections?\s+(?P<start>\d+[a-z]?)\s*(?:to|-|–|—)\s*(?P<end>\d+[a-z]?)\b",
    flags=re.I,
          classifier_id="uk_legislation.table_sources.uk_section_simple_range_re",
          enable_prefilter=True,
)
_UK_SECTION_SIMPLE_LABEL_RE = compile_classifier_regex(r"(?P<num>\d+)(?P<suffix>[a-z]?)", classifier_id="uk_legislation.table_sources.uk_section_simple_label_re", enable_prefilter=True)
_UK_DIGITS_RE = compile_classifier_regex(r"\d+", classifier_id="uk_legislation.table_sources.uk_digits_re", enable_prefilter=False)
_UK_SECTION_SIMPLE_LIST_RE = re.compile(
    r"\bsections?\s+(?P<body>[0-9,\sand]+)(?:\.|;|$)",
    flags=re.I,
)
_UK_SHORT_ASP_CITATION_RE = compile_classifier_regex(r"\basp\s*\d+\b", classifier_id="uk_legislation.table_sources.uk_short_asp_citation_re", enable_prefilter=True)
_UK_SHORT_UKPGA_CITATION_RE = compile_classifier_regex(r"\bc\.?\s*\d+\b", classifier_id="uk_legislation.table_sources.uk_short_ukpga_citation_re", enable_prefilter=True)
_UK_SHORT_UKSI_CITATION_RE = compile_classifier_regex(
    r"\b(?:s\.?\s*i\.?|si|uksi)\s*\d{4}\s*/\s*\d+\b",
    classifier_id="uk_legislation.table_sources.uk_short_uksi_citation_re",
    enable_prefilter=True
)
_UK_RELATIVE_AFFECTED_URI_SLUG_RE = compile_classifier_regex(
    r"(?:^|/)id/([a-z]{1,16})/(\d{1,9})/(\d{1,9})(?:/|$)",
    flags=re.I,
          classifier_id="uk_legislation.table_sources.uk_relative_affected_uri_slug_re",
          enable_prefilter=True,
)
_UK_SECTIONS_WORD_RE = compile_classifier_regex(r"\bsections\b", classifier_id="uk_legislation.table_sources.uk_sections_word_re", enable_prefilter=True)
_UK_REPEAL_TABLE_COLUMN_ENTRY_TEXT_REPEAL_RULE_ID = (
    "uk_effect_repeal_table_column_entry_text_repeal"
)
_UK_REPEAL_TABLE_COLUMN_WORDS_TEXT_REPEAL_RULE_ID = (
    "uk_effect_repeal_table_column_words_text_repeal"
)
_UK_REPEAL_TABLE_GROUPED_COLUMN_ENTRY_TEXT_REPEAL_RULE_ID = (
    "uk_effect_repeal_table_grouped_column_entry_text_repeal"
)
_UK_REPEAL_TABLE_SOURCE_ENTRY_TEXT_REPEAL_RULE_ID = (
    "uk_effect_repeal_table_source_entry_text_repeal"
)
_UK_REPEAL_TABLE_SOURCE_ENTRY_INSTRUCTION_RULE_ID = (
    "uk_effect_repeal_table_source_entry_instruction"
)
_UK_REPEAL_TABLE_REFERENCE_TEXT_REPEAL_RULE_ID = (
    "uk_effect_repeal_table_reference_text_repeal"
)
_UK_REPEAL_TABLE_STRUCTURAL_REPEAL_RULE_ID = "uk_effect_repeal_table_structural_repeal"
_UK_REPEAL_TABLE_PARENT_CHILD_TEXT_REPEAL_SPLIT_RULE_ID = (
    "uk_effect_repeal_table_parent_child_text_repeal_split"
)
_UK_DEFINITION_SELECTOR_SEPARATOR = "\x1f"
_UK_SCHEDULE_TERMINOLOGY_TABLE_WORD_SUBSTITUTION_RULE_ID = (
    "uk_effect_schedule_terminology_table_word_substitution"
)
_UK_SCHEDULE_TERMINOLOGY_DEFINITION_TARGET_REFINED_RULE_ID = (
    "uk_effect_schedule_terminology_definition_entry_target_refined"
)
# Routed through the sound required-literal prefilter: this is `.search`ed over
# repeal-table clause text that usually contains no "definition of"/"entry for"
# phrase, so the prefilter short-circuits those misses. Sound (no false negatives),
# so .search() results are unchanged.
_UK_REPEAL_TABLE_DEFINITION_OR_ENTRY_CLAUSE_RE = compile_classifier_regex(
    r"\b(?:definition\s+of|definitions\s+of|entry\s+for|entries\s+for)\b",
    flags=re.I,
    classifier_id="uk_repeal_table_definition_or_entry_clause",
)

# One source-language recognizer for the family of repeal-table column-entry
# enumerations.  The same scanner handles both ``entries relating to — A, B``
# and repeated ``the entry relating to A, the entry relating to B`` forms;
# callers decide whether the source owns the whole list or one addressed item.
_UK_TABLE_COLUMN_PHRASE_RE = compile_classifier_regex(
    r"\b(?P<column>first|second|third|fourth|fifth|sixth|seventh|eighth|"
    r"ninth|tenth|\d+(?:st|nd|rd|th)?)\s+column\b",
    flags=re.I,
    classifier_id="uk_repeal_table_column_entry_group",
)
_UK_TABLE_COLUMN_WORDS_PHRASE_RE = compile_classifier_regex(
    r"\b(?:(?P<ordinal>first|second|third|fourth|fifth|sixth|seventh|eighth|"
    r"ninth|tenth)\s+column|column\s+(?P<number>\d+))\b",
    flags=re.I,
    classifier_id="uk_repeal_table_column_quoted_words",
)
_UK_TABLE_ENTRY_ANCHOR_RE = compile_classifier_regex(
    r"\b(?P<plural>entries|entry)\s+(?:for|relating\s+to)\b",
    flags=re.I,
    classifier_id="uk_repeal_table_entry_anchor",
)
_UK_TABLE_ENTRY_BODY_START_RE = compile_classifier_regex(
    r"\b(?:section|sections|s|paragraph|paragraphs|para|paras|"
    r"regulations?|regulation|schedule|schedules|part|parts|chapter|chapters)\b",
    flags=re.I,
    classifier_id="uk_repeal_table_entry_body_start",
)
_UK_TABLE_ENTRY_BODY_BOUNDARY_RE = re.compile(
    r"(?:[,;]\s*(?:and\s+)?|\band\s+)"
    r"(?=(?:section|sections|paragraph|paragraphs|para|paras|"
    r"regulations?|schedule|schedules|part|parts|chapter|chapters)\b)",
    flags=re.I,
)
_UK_TABLE_ENTRY_TRAILING_CONNECTOR_RE = re.compile(
    r"\s*,?\s*(?:and|or)\s*$",
    flags=re.I,
)
_UK_TABLE_ENTRY_REPEATED_ANCHOR_TAIL_RE = re.compile(
    r"\s*,?\s*(?:(?:and|or)\s+the|and|or|the)\s*$",
    flags=re.I,
)


@functools.lru_cache(maxsize=4096)
def _uk_section_word_label_re(label: str) -> re.Pattern[str]:
    return compile_classifier_regex(
        rf"\bsection\s+{re.escape(label)}\b",
        flags=re.I,
        classifier_id="uk_legislation.table_sources.uk_section_word_label_re",
        enable_prefilter=False,
    )


@functools.lru_cache(maxsize=4096)
def _uk_section_or_s_label_re(label: str) -> re.Pattern[str]:
    return compile_classifier_regex(
        rf"\b(?:section|s)\.?\s*{re.escape(label)}\b",
        flags=re.I,
        classifier_id="uk_legislation.table_sources.uk_section_or_s_label_re",
        enable_prefilter=False,
    )


@functools.lru_cache(maxsize=4096)
def _uk_short_asp_citation_number_re(number: str) -> re.Pattern[str]:
    return compile_classifier_regex(rf"\basp\s*{re.escape(number)}\b", classifier_id="uk_legislation.table_sources.uk_short_asp_citation_number_re", enable_prefilter=False)


@functools.lru_cache(maxsize=4096)
def _uk_short_ukpga_citation_number_re(number: str) -> re.Pattern[str]:
    return compile_classifier_regex(rf"\bc\.?\s*{re.escape(number)}\b", classifier_id="uk_legislation.table_sources.uk_short_ukpga_citation_number_re", enable_prefilter=False)


@functools.lru_cache(maxsize=4096)
def _uk_short_uksi_citation_number_re(year: str, number: str) -> re.Pattern[str]:
    return compile_classifier_regex(
        rf"\b(?:s\.?\s*i\.?|si|uksi)\s*{re.escape(year)}\s*/\s*{re.escape(number)}\b",
        classifier_id="uk_legislation.table_sources.uk_short_uksi_citation_number_re",
        enable_prefilter=False
    )


@functools.lru_cache(maxsize=4096)
def _uk_short_generic_citation_re(slug: str, number: str) -> re.Pattern[str]:
    return compile_classifier_regex(rf"\b{re.escape(slug)}\s*{re.escape(number)}\b", classifier_id="uk_legislation.table_sources.uk_short_generic_citation_re", enable_prefilter=False)


@functools.lru_cache(maxsize=4096)
def _uk_short_generic_citation_any_number_re(slug: str) -> re.Pattern[str]:
    return compile_classifier_regex(rf"\b{re.escape(slug)}\s*\d+\b", classifier_id="uk_legislation.table_sources.uk_short_generic_citation_any_number_re", enable_prefilter=False)


@functools.lru_cache(maxsize=4096)
def _uk_schedule_label_re(schedule_label: str) -> re.Pattern[str]:
    return compile_classifier_regex(rf"\b{re.escape(schedule_label)}\b", classifier_id="uk_legislation.table_sources.uk_schedule_label_re", enable_prefilter=False)


_UK_ORDINAL_SUFFIX_RE = re.compile(r"\b(?P<ordinal>[a-z]+(?:-[a-z]+)?)\s+$")
# Fixed token scan. Nested repeats make ``compile_classifier_regex`` reject
# the historical pattern; the match text stays, compiled once.
_UK_CARRIED_PARAGRAPH_DESCENDANT_TOKEN_RE = re.compile(
    r"(?P<bare>\b[0-9]+[a-z]?\b)(?P<bare_parens>(?:\s*\(\s*[0-9a-zivxlcdm]+\s*\))*)"
    r"|(?P<paren_only>(?:\(\s*[0-9a-zivxlcdm]+\s*\))+)",
    flags=re.I,
)


@functools.lru_cache(maxsize=4096)
def _compile_explicit_section_descendant_ref(section_pat: str) -> re.Pattern[str]:
    """Cache the explicit ``section(descendant)`` scan per escaped section.

    ``[^)]*`` stays unbounded. Bounding it would drop a longer parenthetical,
    and the nested repeat is the reason this is not a classifier regex.
    """

    return re.compile(rf"\b{section_pat}\s*((?:\([^)]*\)\s*)+)", re.I)


def _uk_quoted_capture(name: str) -> str:
    return (
        rf"(?:[\u201c\"](?P<{name}_double>.*?)[\u201d\"]|"
        rf"[\u2018'](?P<{name}_single>.*?)[\u2019'])"
    )


def _uk_first_quote_group(match: re.Match[str], *names: str) -> str:
    for name in names:
        value = match.group(name)
        if value is not None:
            return " ".join(value.split()).strip()
    return ""


_UK_FLAT_REPEAL_SCHEDULE_QUOTED_WORDS_CLAUSE_RE = re.compile(
    r"\bIn\s+[^.;]{0,320}?\b(?:the\s+)?words?\s+"
    r"(?:from\s+)?"
    + _uk_quoted_capture("quoted")
    + r"[^.;]{0,180}(?:[.;]|$)",
    flags=re.I,
)
_UK_FLAT_REPEAL_SCHEDULE_STRUCTURAL_CLAUSE_RE = re.compile(
    r"\b(?:In\s+)?(?:part|parts|chapter|chapters|section|sections|schedule|schedules|"
    r"paragraph|paragraphs|subsection|subsections|sub-?paragraph|sub-?paragraphs)"
    r"\b[^.;]{0,260}(?:[.;]|$)",
    flags=re.I,
)


@dataclass(frozen=True)
class _UKTableDrivenWordSubstitution:
    recognized: bool
    original: str | None = None
    replacement: str | None = None
    reason_code: str = ""
    match_count: int = 0
    table_index: int = -1
    row_text: str = ""
    rule_id: str = "uk_effect_corresponding_table_entry_word_substitution"
    target: LegalAddress | None = None


@dataclass(frozen=True)
class UKTableWordSubstitutionLowering:
    recognized: bool
    skip_effect: bool
    curr_action: str | None
    content_ir: dict[str, Any] | None
    fragment_subs: list[dict[str, str]] | None
    op_text_match: str | None
    op_text_replacement: str | None
    target: LegalAddress | None = None


@dataclass(frozen=True)
class _UKTableDrivenFeeSubstitutionMatch:
    table_index: int
    original: str
    replacement: str
    row_text: str


@dataclass(frozen=True)
class _UKTableDrivenCorrespondingEntryMatch:
    table_index: int
    original: str
    row_text: str


@dataclass(frozen=True)
class _UKRepealTableQuotedWordsTextRepeal:
    recognized: bool
    original: str | None = None
    additional_originals: tuple[str, ...] = ()
    rule_id: str = _UK_REPEAL_TABLE_QUOTED_WORDS_TEXT_REPEAL_RULE_ID
    reason_code: str = ""
    match_count: int = 0
    table_index: int = -1
    row_text: str = ""
    enactment_cell: str = ""
    extent_cell: str = ""
    enactment_match_basis: str = ""
    occurrence: int = 0
    end_occurrence: int = 0
    table_cell_selector: dict[str, Any] | None = None
    source_group_scope: _UKRepealTableSourceGroupScope | None = None
    source_comment_witness: _UKRepealTableCommentRowDisambiguation | None = None
    source_target_recovery: _UKRepealTableSourceTargetRecovery | None = None
    replay_target: LegalAddress | None = None


@dataclass(frozen=True)
class _UKRepealTableQuotedWordsMatch:
    table_index: int
    original: str
    additional_originals: tuple[str, ...]
    occurrence: int
    end_occurrence: int
    rule_id: str
    row_text: str
    enactment_cell: str
    extent_cell: str
    enactment_match_basis: str
    table_cell_selector: dict[str, Any] | None = None
    source_group_scope: _UKRepealTableSourceGroupScope | None = None
    source_comment_witness: _UKRepealTableCommentRowDisambiguation | None = None
    source_target_recovery: _UKRepealTableSourceTargetRecovery | None = None
    replay_target: LegalAddress | None = None


@dataclass(frozen=True, slots=True)
class _UKRepealTableSourceEntryInstruction:
    """One exact source instruction that owns a table-entry omission.

    The repeal-table row is only a corroborating preimage surface.  The
    affecting Act's addressed source node owns the action, entry text, and
    column; a broad schedule note or a row that merely happens to mention a
    table cannot enter this carrier.
    """

    rule_id: str
    source_element_id: str
    source_instruction_text: str
    source_parent_text: str
    source_ancestor_text: str
    column_index: int
    column_ordinal: str
    entry_text: str

    def as_detail(self) -> dict[str, Any]:
        return {
            "source_entry_instruction_rule_id": self.rule_id,
            "source_entry_instruction_element_id": self.source_element_id,
            "source_entry_instruction_text": self.source_instruction_text,
            "source_entry_instruction_parent_text": self.source_parent_text,
            "source_entry_instruction_ancestor_text": self.source_ancestor_text,
            "source_entry_instruction_column_index": self.column_index,
            "source_entry_instruction_column_ordinal": self.column_ordinal,
            "source_entry_instruction_entry_text": self.entry_text,
        }


@dataclass(frozen=True, slots=True)
class _UKRepealTableSourceListEntryInstruction:
    """One addressed child of a source-owned ``omit the entries ...`` list.

    Unlike a repeal-schedule row, this construction names the target table and
    the entry relation in the affecting Act itself.  The child text owns the
    exact entry preimage; replay must still prove one live table cell before
    deleting it.
    """

    rule_id: str
    source_element_id: str
    source_instruction_text: str
    source_parent_text: str
    source_ancestor_text: str
    entry_text: str
    target_section: str

    def as_detail(self) -> dict[str, Any]:
        return {
            "source_entry_instruction_rule_id": self.rule_id,
            "source_entry_instruction_element_id": self.source_element_id,
            "source_entry_instruction_text": self.source_instruction_text,
            "source_entry_instruction_parent_text": self.source_parent_text,
            "source_entry_instruction_ancestor_text": self.source_ancestor_text,
            "source_entry_instruction_entry_text": self.entry_text,
            "source_entry_instruction_target_section": self.target_section,
            "source_entry_instruction_mode": "parent_omit_entries_relating_to",
        }


@dataclass(frozen=True, slots=True)
class _UKRepealTableSourceGroupScope:
    """Source-owned scope used to disambiguate repeated repeal-table rows.

    The effect feed's affecting-provision reference identifies the schedule,
    part, and numbered table group.  This carrier records that exact source
    boundary; it is admitted only when it selects one XML table.  It never
    infers a table from live text or from the order of sibling tables.
    """

    rule_id: str
    schedule_ref: str
    part_ref: str
    group_ref: str
    source_schedule_id: str
    source_part_id: str
    scoped_table_count: int

    def as_detail(self) -> dict[str, Any]:
        """Return a JSON/projection detail without leaking XML objects."""
        return {
            "source_group_scope_rule_id": self.rule_id,
            "source_group_schedule_ref": self.schedule_ref,
            "source_group_part_ref": self.part_ref,
            "source_group_ref": self.group_ref,
            "source_group_schedule_id": self.source_schedule_id,
            "source_group_part_id": self.source_part_id,
            "source_group_scoped_table_count": self.scoped_table_count,
        }


@dataclass(frozen=True, slots=True)
class _UKRepealTableCommentRowDisambiguation:
    """Exact feed-comment witness used to choose one repeated source row."""

    rule_id: str
    quoted_text: str
    source_comment: str
    candidate_count: int

    def as_detail(self) -> dict[str, Any]:
        return {
            "source_comment_row_rule_id": self.rule_id,
            "source_comment_quoted_text": self.quoted_text,
            "source_comment_witness": self.source_comment,
            "source_comment_candidate_count": self.candidate_count,
        }


@dataclass(frozen=True, slots=True)
class _UKRepealTableSourceTargetRecovery:
    """Exact source-clause proof for lowering a feed descendant to its parent."""

    rule_id: str
    original_target: LegalAddress
    replay_target: LegalAddress

    def as_detail(self) -> dict[str, Any]:
        return {
            "source_target_recovery_rule_id": self.rule_id,
            "source_target_recovery_original": legal_address_identity_token(
                self.original_target
            ),
            "source_target_recovery_replay": legal_address_identity_token(
                self.replay_target
            ),
        }


@dataclass(frozen=True)
class _UKRepealTableStructuralRepeal:
    recognized: bool
    rule_id: str = _UK_REPEAL_TABLE_STRUCTURAL_REPEAL_RULE_ID
    reason_code: str = ""
    match_count: int = 0
    table_index: int = -1
    row_text: str = ""
    enactment_cell: str = ""
    extent_cell: str = ""
    enactment_match_basis: str = ""
    broad_container_target: str = ""
    broad_container_address: LegalAddress | None = None
    mixed_word_selector: str = ""


@dataclass(frozen=True)
class _UKRepealTableParentChildTextRepealSplit:
    recognized: bool
    parent_target: LegalAddress | None = None
    structural_target: LegalAddress | None = None
    text_selectors: tuple[str, ...] = ()
    reason_code: str = ""
    match_count: int = 0
    table_index: int = -1
    row_text: str = ""
    enactment_cell: str = ""
    extent_cell: str = ""
    enactment_match_basis: str = ""


@dataclass(frozen=True)
class _UKRepealTableParentChildTextRepealMatch:
    table_index: int
    row_text: str
    enactment_cell: str
    extent_cell: str
    enactment_match_basis: str
    parent_target: LegalAddress
    structural_target: LegalAddress
    text_selectors: tuple[str, ...]


@dataclass(frozen=True)
class _UKRepealTableStructuralMatch:
    table_index: int
    row_text: str
    enactment_cell: str
    extent_cell: str
    enactment_match_basis: str
    rule_id: str = _UK_REPEAL_TABLE_STRUCTURAL_REPEAL_RULE_ID
    reason_code: str = ""
    mixed_word_selector: str = ""


@dataclass(frozen=True)
class _UKRepealTableMixedStructuralWordMatch:
    table_index: int
    row_text: str
    enactment_cell: str
    extent_cell: str
    enactment_match_basis: str


@dataclass(frozen=True)
class _UKRepealTableBroadContainerMatch:
    table_index: int
    row_text: str
    enactment_cell: str
    extent_cell: str
    enactment_match_basis: str
    broad_container_target: str
    broad_container_address: LegalAddress


class _UKRepealTableColumns(NamedTuple):
    enactment_index: int
    extent_index: int


class _UKRepealExtentSourceTable(NamedTuple):
    table: ET._Element
    columns: _UKRepealTableColumns


class _UKRepealTableQuotedWordsSelector(NamedTuple):
    original: str
    occurrence: int
    end_occurrence: int


# lxml _Element objects do not support weak references; use _RootScopedCache
# so eviction is O(keys-for-this-root) via evict_source_root_caches() (§2.7).
_REPEAL_EXTENT_TABLE_CACHE: _RootScopedCache = _RootScopedCache()
_UK_TABLE_ROWSPAN_ROWS_CACHE: _RootScopedCache = _RootScopedCache()
# The source-owned table-entry recognizers resolve an exact XML ``id``/``eId``
# for many effects from the same immutable affecting-act root.  Keep the
# document-order buckets root-scoped so repeated lookups do not rescan the
# complete tree, while preserving duplicate detection (callers still require
# exactly one matching element).  Explicit eviction is part of the source-root
# lifecycle contract; see ``source_context.evict_source_root_caches``.
def _strip_outer_uk_quotes(text: str) -> str:
    stripped = " ".join(text.split()).strip()
    quote_pairs = (("\u201c", "\u201d"), ("\u2018", "\u2019"), ('"', '"'), ("'", "'"))
    for left, right in quote_pairs:
        if stripped.startswith(left) and stripped.endswith(right) and len(stripped) >= 2:
            return stripped[1:-1].strip()
    return stripped


def _uk_effect_act_slug(effect: UKEffectRecord) -> str:
    """Return the affected-act slug, or an empty value for an unresolved class.

    ``affected_class.lower()`` is not a legal document-type mapping: for
    example, ``NorthernIrelandAct`` would manufacture the invalid
    ``northernirelandact`` slug.  Prefer the authoritative affected URI, then
    use the shared class map.  The caller emits a typed source-pathology
    observation for an unmapped non-empty class; returning an empty slug here
    only withholds the generic citation prefilter and never authorizes replay.
    """
    affected_uri = str(effect.affected_uri or "")
    uri_match = _UK_AFFECTING_URI_SLUG_RE.search(affected_uri)
    if uri_match is None:
        uri_match = _UK_RELATIVE_AFFECTED_URI_SLUG_RE.search(affected_uri)
    if uri_match:
        return uri_match.group(1)
    cls = str(effect.affected_class or "").strip()
    if not cls:
        return ""
    try:
        return affecting_class_slug(
            cls,
            year=str(effect.affected_year or "") or None,
            number=str(effect.affected_number or "") or None,
        )
    except UnmappedAffectingClass:
        return ""


def _uk_unmapped_affected_class_detail(
    effect: UKEffectRecord,
) -> dict[str, str] | None:
    """Return self-evidencing detail when an affected class has no slug owner."""
    cls = str(effect.affected_class or "").strip()
    if not cls or _uk_effect_act_slug(effect) or is_affecting_class_recognized(
        cls=cls,
        uri=str(effect.affected_uri or ""),
    ):
        return None
    try:
        affecting_class_slug(
            cls,
            year=str(effect.affected_year or "") or None,
            number=str(effect.affected_number or "") or None,
        )
    except UnmappedAffectingClass as exc:
        return {
            "affected_class": exc.cls,
            "affected_year": str(exc.year or ""),
            "affected_number": str(exc.number or ""),
            "affected_uri": str(effect.affected_uri or ""),
            "hint": exc.hint,
        }
    return None


def _normalize_uk_enactment_title(text: str) -> str:
    normalized = " ".join(str(text or "").split()).strip().lower()
    if normalized.startswith("the "):
        normalized = normalized[4:]
    normalized = re.sub(
        r"\s*\((?:asp|c\.?|s\.?\s*i\.?|si|uksi)\s*[^)]*\)\s*$",
        "",
        normalized,
        flags=re.I,
    )
    return normalized.rstrip(".")


def _uk_repeal_table_enactment_match_basis(cell_text: str, effect: UKEffectRecord) -> str:
    """Conservatively match a repeal-table enactment cell to the affected Act."""
    text = " ".join(cell_text.split()).lower()
    if not text:
        return ""
    year = str(effect.affected_year or "").strip()
    number = str(effect.affected_number or "").strip()
    slug = _uk_effect_act_slug(effect)
    if not year or not number or year not in text:
        return ""
    if slug == "asp":
        if _UK_SHORT_ASP_CITATION_RE.search(text):
            return (
                "explicit_short_citation"
                if _uk_short_asp_citation_number_re(number.lower()).search(text)
                is not None
                else ""
            )
    if slug == "ukpga":
        if _UK_SHORT_UKPGA_CITATION_RE.search(text):
            return (
                "explicit_short_citation"
                if _uk_short_ukpga_citation_number_re(number.lower()).search(text)
                is not None
                else ""
            )
    if slug == "uksi":
        if _UK_SHORT_UKSI_CITATION_RE.search(text):
            return (
                "explicit_short_citation"
                if _uk_short_uksi_citation_number_re(year, number.lower()).search(text)
                is not None
                else ""
            )
    elif slug:
        if _uk_short_generic_citation_any_number_re(slug).search(text):
            return (
                "explicit_short_citation"
                if _uk_short_generic_citation_re(slug, number.lower()).search(text)
                is not None
                else ""
            )

    affected_title = _normalize_uk_enactment_title(effect.affected_title)
    cell_title = _normalize_uk_enactment_title(cell_text)
    if affected_title and cell_title == affected_title:
        return "exact_affected_title_year"
    return ""


def _uk_flat_repeal_schedule_enactment_context(
    text: str,
    *,
    clause_start: int,
    effect: UKEffectRecord,
) -> tuple[str, str]:
    """Return nearby affected-enactment context for flattened repeal schedules."""
    context = text[:clause_start]
    citation_matches = tuple(_UK_FLAT_REPEAL_SCHEDULE_CITATION_RE.finditer(context))
    current_enactment_context = (
        context[citation_matches[-1].start() :]
        if citation_matches
        else context
    )
    basis = _uk_repeal_table_enactment_match_basis(current_enactment_context, effect)
    if not basis:
        return "", ""
    return current_enactment_context, f"flat_preceding_context_{basis}"


def _uk_repeal_table_enactment_match_cell(
    row: Sequence[str],
    *,
    enactment_idx: int,
    extent_idx: int,
    effect: UKEffectRecord,
    identity_cells: Sequence[str] | None = None,
) -> tuple[str, str]:
    primary_cell = row[enactment_idx] if enactment_idx < len(row) else ""
    primary_basis = _uk_repeal_table_enactment_match_basis(primary_cell, effect)
    if primary_basis:
        return primary_cell, primary_basis
    if identity_cells is None:
        identity_cells = tuple(
            cell
            for idx, cell in enumerate(row)
            if idx != extent_idx and cell.strip()
        )
    combined_cell = " | ".join(identity_cells)
    if combined_cell == primary_cell:
        return primary_cell, ""
    combined_basis = _uk_repeal_table_enactment_match_basis(combined_cell, effect)
    if combined_basis:
        return combined_cell, f"combined_identity_cells_{combined_basis}"
    return primary_cell, ""


def _uk_repeal_table_columns(row: Sequence[str]) -> _UKRepealTableColumns | None:
    enactment_idx: int | None = None
    extent_idx: int | None = None
    for idx, cell in enumerate(row):
        text = " ".join(cell.split()).lower()
        if not text:
            continue
        if extent_idx is None and "extent of repeal" in text:
            extent_idx = idx
        if enactment_idx is None and (
            "enactment" in text
            or "provision" in text
            or "short title and chapter" in text
            or "title and chapter" in text
            or "reference" in text
            or "chapter" in text
        ):
            enactment_idx = idx
    if enactment_idx is None or extent_idx is None or enactment_idx == extent_idx:
        return None
    return _UKRepealTableColumns(enactment_idx, extent_idx)


def _uk_repeal_table_quoted_words_selector(extent_cell: str) -> _UKRepealTableQuotedWordsSelector:
    text = " ".join(extent_cell.split()).strip()
    if not text:
        return _UKRepealTableQuotedWordsSelector("", 0, 0)
    quoted = _uk_quoted_capture
    range_match = re.search(
        r"\bthe\s+words?\s+from\s+"
        + quoted("start")
        + r"(?:\s+\(\s*in\s+the\s+"
        r"(?P<start_occurrence>first|1st|second|2nd|third|3rd|fourth|4th|fifth|5th)"
        r"\s+place[^)]{0,80}\))*"
        + r"(?:,?\s+where\s+(?:they|it|the\s+words?)\s+"
        r"(?P<occurrence>firstly|first|1st|secondly|second|2nd|thirdly|third|3rd|fourthly|fourth|4th|fifthly|fifth|5th)"
        r"\s+occurs?)?"
        r",?\s+to\s+"
        r"(?:(?:the\s+)?end|"
        + quoted("end")
        + r"(?:\s+\(\s*in\s+the\s+"
        r"(?P<end_occurrence>first|1st|second|2nd|third|3rd|fourth|4th|fifth|5th)"
        r"\s+place[^)]{0,80}\))*"
        + r")",
        text,
        re.I,
    )
    if range_match is not None:
        start = _uk_first_quote_group(
            range_match,
            "start_double",
            "start_single",
        )
        end = _uk_first_quote_group(
            range_match,
            "end_double",
            "end_single",
        )
        if not start:
            return _UKRepealTableQuotedWordsSelector("", 0, 0)
        occurrence = 0
        if range_match.group("occurrence"):
            occurrence = _uk_ordinal_to_int(range_match.group("occurrence")) or 0
        if range_match.group("start_occurrence"):
            occurrence = _uk_ordinal_to_int(range_match.group("start_occurrence")) or 0
        end_occurrence = 0
        if range_match.group("end_occurrence"):
            end_occurrence = _uk_ordinal_to_int(range_match.group("end_occurrence")) or 0
        if end:
            return _UKRepealTableQuotedWordsSelector(
                f"TEXT_FROM_{start}_TO_{end}",
                occurrence,
                end_occurrence,
            )
        return _UKRepealTableQuotedWordsSelector(f"TEXT_FROM_{start}_TO_END", occurrence, 0)
    match = re.search(
        r"\bthe\s+words?\s+"
        + _uk_quoted_capture("quoted"),
        text,
        re.I,
    )
    if match is None:
        bare_matches = list(re.finditer(_uk_quoted_capture("bare"), text, re.I))
        if (
            len(bare_matches) == 1
            and re.match(r"\s*In\s+", text, flags=re.I) is not None
            and re.search(r"\b(?:insert|substitute|substituted|for)\b", text, re.I) is None
            and _UK_REPEAL_TABLE_DEFINITION_OR_ENTRY_CLAUSE_RE.search(text) is None
        ):
            return _UKRepealTableQuotedWordsSelector(
                _uk_first_quote_group(
                    bare_matches[0],
                    "bare_double",
                    "bare_single",
                ),
                0,
                0,
            )
        return _UKRepealTableQuotedWordsSelector("", 0, 0)
    occurrence = (
        -1
        if re.search(
            r"\bat\s+the\s+end\s+of\s+"
            r"(?:paragraph|sub-?paragraph|subsection|item|point)\s*\([^)]+\)",
            text,
            re.I,
        )
        else 0
    )
    return _UKRepealTableQuotedWordsSelector(
        _uk_first_quote_group(match, "quoted_double", "quoted_single"),
        occurrence,
        0,
    )


def _uk_repeal_table_multiple_quoted_words_selectors(
    extent_cell: str,
) -> tuple[str, ...]:
    """Extract two independently quoted word sets from one source clause.

    A clause such as ``the words “A;” and “B;”`` is not a range.  The older
    single-quote selector admitted only ``A`` and therefore silently under-
    replayed the source.  Keep this recognizer deliberately narrow: only two
    quoted segments joined by ``and`` (or a comma) at the end of a plural
    ``the words`` clause are admitted.  Ranges, definitions/entries, and
    trailing occurrence qualifiers remain owned by their existing selectors.
    """
    text = " ".join((extent_cell or "").split()).strip()
    if not text or re.search(r"\bthe\s+words?\b", text, flags=re.I) is None:
        return ()
    if re.search(r"\bthe\s+words?\s+from\b", text, flags=re.I) is not None:
        return ()
    if re.search(
        r"\b(?:definitions?|entries?)\b|\bthe\s+reference\s+to\b",
        text,
        flags=re.I,
    ):
        return ()
    match = re.search(
        r"\bthe\s+words?\s+"
        + _uk_quoted_capture("first")
        + r"\s*(?:,?\s+and\s+|,\s*)"
        + _uk_quoted_capture("second")
        + r"\s*\.?$",
        text,
        flags=re.I,
    )
    if match is None:
        return ()
    first = _uk_first_quote_group(match, "first_double", "first_single")
    second = _uk_first_quote_group(match, "second_double", "second_single")
    if not first or not second or first == second:
        return ()
    return (first, second)


def _uk_flat_repeal_schedule_quoted_words_text_repeal(
    *,
    effect: UKEffectRecord,
    extracted_text: str | None,
    target: LegalAddress,
) -> _UKRepealTableQuotedWordsTextRepeal:
    """Recover quoted-word repeal rows from flattened repeal-schedule text."""
    effect_type = str(effect.effect_type or "").strip().lower()
    if effect_type not in {
        "",
        "repealed in part",
        "words repealed",
        "word repealed",
        "words omitted",
        "word omitted",
    }:
        return _UKRepealTableQuotedWordsTextRepeal(recognized=False)
    text = " ".join((extracted_text or "").split()).strip()
    if not text:
        return _UKRepealTableQuotedWordsTextRepeal(recognized=False)
    matches: list[_UKRepealTableQuotedWordsMatch] = []
    for match in _UK_FLAT_REPEAL_SCHEDULE_QUOTED_WORDS_CLAUSE_RE.finditer(text):
        clause = " ".join(match.group(0).split()).strip()
        if not _uk_table_cell_mentions_target(
            clause,
            target=target,
            affected_year=str(effect.affected_year or ""),
        ):
            continue
        enactment_context, enactment_match_basis = _uk_flat_repeal_schedule_enactment_context(
            text,
            clause_start=match.start(),
            effect=effect,
        )
        if not enactment_match_basis:
            continue
        original, occurrence, end_occurrence = _uk_repeal_table_quoted_words_selector(
            clause
        )
        if not original:
            original = _uk_first_quote_group(match, "quoted_double", "quoted_single")
            occurrence = 0
            end_occurrence = 0
        if not original:
            continue
        table_cell_selector = _uk_repeal_table_column_words_text_selector(
            clause,
            original=original,
        )
        matches.append(
            _UKRepealTableQuotedWordsMatch(
                table_index=-1,
                original=original,
                additional_originals=(),
                occurrence=occurrence,
                end_occurrence=end_occurrence,
                rule_id=_UK_FLAT_REPEAL_SCHEDULE_QUOTED_WORDS_TEXT_REPEAL_RULE_ID,
                row_text=clause,
                enactment_cell=" ".join(enactment_context.split())[-240:],
                extent_cell=clause,
                enactment_match_basis=enactment_match_basis,
                table_cell_selector=table_cell_selector,
            )
        )
    if len(matches) != 1:
        return _UKRepealTableQuotedWordsTextRepeal(
            recognized=bool(matches),
            reason_code="no_unique_matching_flat_repeal_schedule_clause",
            match_count=len(matches),
        )
    flat_match = matches[0]
    return _UKRepealTableQuotedWordsTextRepeal(
        recognized=True,
        original=flat_match.original,
        additional_originals=flat_match.additional_originals,
        rule_id=flat_match.rule_id,
        match_count=1,
        table_index=flat_match.table_index,
        row_text=flat_match.row_text,
        enactment_cell=flat_match.enactment_cell,
        extent_cell=flat_match.extent_cell,
        enactment_match_basis=flat_match.enactment_match_basis,
        occurrence=flat_match.occurrence,
        end_occurrence=flat_match.end_occurrence,
        table_cell_selector=flat_match.table_cell_selector,
    )


def _uk_flat_repeal_schedule_structural_repeal(
    *,
    effect: UKEffectRecord,
    extracted_text: str | None,
    target: LegalAddress,
) -> _UKRepealTableStructuralRepeal:
    """Recover whole-provision repeal rows from flattened repeal-schedule text."""
    effect_type = str(effect.effect_type or "").strip().lower()
    source_supplies_repeal_action = (
        not effect_type and _uk_repeal_schedule_source_text(extracted_text)
    )
    if effect_type not in {"repealed", "omitted", "revoked"} and not source_supplies_repeal_action:
        return _UKRepealTableStructuralRepeal(recognized=False)
    if str(target.special or "") == "whole_act":
        return _UKRepealTableStructuralRepeal(recognized=False)
    text = " ".join((extracted_text or "").split()).strip()
    if not text:
        return _UKRepealTableStructuralRepeal(recognized=False)

    matches: list[_UKRepealTableStructuralMatch] = []
    for match in _UK_FLAT_REPEAL_SCHEDULE_STRUCTURAL_CLAUSE_RE.finditer(text):
        clause = " ".join(match.group(0).split()).strip()
        if _uk_table_cell_explicitly_excepts_target(
            clause,
            target=target,
            affected_year=str(effect.affected_year or ""),
        ):
            continue
        reason_code = "unique_flat_repeal_schedule_structural_repeal"
        if not _uk_repeal_table_clause_is_structural_repeal(clause):
            mixed_definition_target = (
                _uk_repeal_table_mixed_clause_carries_schedule_descendant_before_definition(
                    clause,
                    target=target,
                )
            )
            if not mixed_definition_target and not (
                _uk_repeal_table_mixed_clause_explicitly_names_target_with_parent(
                    clause,
                    target=target,
                    affected_year=str(effect.affected_year or ""),
                )
            ):
                continue
            if mixed_definition_target:
                reason_code = (
                    "flat_mixed_structural_and_definition_repeal_split_structural_target"
                )
            else:
                reason_code = "flat_mixed_structural_and_word_repeal_split_structural_target"
        if _UK_REPEAL_TABLE_DEFINITION_ENTRY_TERM_RE.search(clause) and (
            reason_code != "flat_mixed_structural_and_definition_repeal_split_structural_target"
        ):
            continue
        if not _uk_table_cell_mentions_target(
            clause,
            target=target,
            affected_year=str(effect.affected_year or ""),
        ):
            continue
        enactment_context, enactment_match_basis = _uk_flat_repeal_schedule_enactment_context(
            text,
            clause_start=match.start(),
            effect=effect,
        )
        if not enactment_match_basis:
            continue
        matches.append(
            _UKRepealTableStructuralMatch(
                table_index=-1,
                row_text=clause,
                enactment_cell=" ".join(enactment_context.split())[-240:],
                extent_cell=clause,
                enactment_match_basis=enactment_match_basis,
                rule_id=_UK_FLAT_REPEAL_SCHEDULE_STRUCTURAL_REPEAL_RULE_ID,
                reason_code=reason_code,
            )
        )

    if len(matches) != 1:
        if not matches:
            return _UKRepealTableStructuralRepeal(recognized=False)
        return _UKRepealTableStructuralRepeal(
            recognized=True,
            rule_id=_UK_FLAT_REPEAL_SCHEDULE_STRUCTURAL_REPEAL_RULE_ID,
            reason_code="no_unique_matching_flat_repeal_schedule_structural_clause",
            match_count=len(matches),
        )
    flat_match = matches[0]
    return _UKRepealTableStructuralRepeal(
        recognized=True,
        rule_id=flat_match.rule_id,
        reason_code=flat_match.reason_code,
        match_count=1,
        table_index=flat_match.table_index,
        row_text=flat_match.row_text,
        enactment_cell=flat_match.enactment_cell,
        extent_cell=flat_match.extent_cell,
        enactment_match_basis=flat_match.enactment_match_basis,
    )


def _uk_repeal_table_column_entry_text_selector(extent_cell: str) -> dict[str, Any] | None:
    """Extract a singular repeal-table table-column entry without deleting its row."""
    text = " ".join((extent_cell or "").split()).strip()
    if not text or _UK_THAT_ACT_SCHEDULE_COLUMN_RE.search(text):
        return None
    if _UK_ENTRIES_RE.search(text):
        return None
    if len(_UK_ENTRY_FOR_OR_RELATING_TO_RE.findall(text)) != 1:
        return None
    # A common older drafting form names the containing table first and then
    # gives the column directly (``in the Table in section 98, in the second
    # column the entry relating to ...``).  Keep this branch closed over the
    # named section/table so it cannot authorize an arbitrary column-cell
    # deletion.
    named_table_match = re.search(
        r"\bin\s+the\s+table\s+in\s+section\s+[0-9A-Za-z]+\s*,\s*"
        r"in\s+(?:the\s+)?(?P<column_ordinal>first|second|third|fourth|fifth|sixth|seventh|"
        r"eighth|ninth|tenth)\s+column\s+"
        r"(?:the\s+)?entry\s+(?:for|relating\s+to)\s+(?P<entry>.+?)\s*\.?$",
        text,
        flags=re.I,
    )
    if named_table_match is not None:
        column_index = _uk_ordinal_to_int(named_table_match.group("column_ordinal"))
        entry_text = " ".join(named_table_match.group("entry").split()).strip(" ,;.")
        if (
            column_index is None
            or column_index < 1
            or not entry_text
            or _UK_THAT_ACT_SCHEDULE_COLUMN_RE.search(entry_text)
        ):
            return None
        return {
            "rule_id": _UK_REPEAL_TABLE_COLUMN_ENTRY_TEXT_REPEAL_RULE_ID,
            "selector_mode": "unique_column_text",
            "column_index": column_index,
            "match_text": entry_text,
            "match_scope": "full_cell",
            "source_table_mode": "repeal_table_extent_row",
            "table_column_entry_action": "delete_entry_text",
            "text_patch_original": entry_text,
            "text_patch_replacement": "",
        }
    column_in_named_table_match = re.search(
        r"\bin\s*(?:the\s+)?"
        r"(?P<column_ordinal>first|second|third|fourth|fifth|sixth|seventh|"
        r"eighth|ninth|tenth)\s+column\s+of\s+(?:the\s+)?table\s+"
        r"in\s+section\s+[0-9A-Za-z]+\s*,?\s*"
        r"(?:the\s+)?entry\s+(?:for|relating\s+to)\s+(?P<entry>.+?)\s*\.?$",
        text,
        flags=re.I,
    )
    if column_in_named_table_match is not None:
        column_index = _uk_ordinal_to_int(
            column_in_named_table_match.group("column_ordinal")
        )
        entry_text = " ".join(column_in_named_table_match.group("entry").split()).strip(
            " ,;."
        )
        if (
            column_index is None
            or column_index < 1
            or not entry_text
            or _UK_THAT_ACT_SCHEDULE_COLUMN_RE.search(entry_text)
        ):
            return None
        return {
            "rule_id": _UK_REPEAL_TABLE_COLUMN_ENTRY_TEXT_REPEAL_RULE_ID,
            "selector_mode": "unique_column_text",
            "column_index": column_index,
            "match_text": entry_text,
            "match_scope": "full_cell",
            "source_table_mode": "repeal_table_extent_row",
            "table_column_entry_action": "delete_entry_text",
            "text_patch_original": entry_text,
            "text_patch_replacement": "",
        }
    match = re.search(
        r"\bin\s+(?:the\s+)?"
        r"(?:(?P<column_ordinal>first|second|third|fourth|fifth|sixth|seventh|eighth|ninth|tenth)"
        r"\s+column|column\s+(?P<column_number>\d+))\s+"
        r"of\s+(?:the\s+)?table\b.*?"
        r"\b(?:the\s+)?entry\s+(?:for|relating\s+to)\s+(?P<entry>.+?)\s*\.?$",
        text,
        flags=re.I,
    )
    if match is None:
        return None
    column_token = match.group("column_ordinal") or match.group("column_number")
    column_index = _uk_ordinal_to_int(column_token or "")
    entry_text = " ".join(match.group("entry").split()).strip(" ,;.")
    if (
        column_index is None
        or column_index < 1
        or not entry_text
        or _UK_THAT_ACT_SCHEDULE_COLUMN_RE.search(entry_text)
    ):
        return None
    return {
        "rule_id": _UK_REPEAL_TABLE_COLUMN_ENTRY_TEXT_REPEAL_RULE_ID,
        "selector_mode": "unique_column_text",
        "column_index": column_index,
        "match_text": entry_text,
        "match_scope": "full_cell",
        "source_table_mode": "repeal_table_extent_row",
        "table_column_entry_action": "delete_entry_text",
        "text_patch_original": entry_text,
        "text_patch_replacement": "",
    }


def _uk_repeal_table_column_words_text_selector(
    extent_cell: str,
    *,
    original: str,
) -> dict[str, Any] | None:
    """Select one explicitly column-scoped quoted word deletion.

    Repeal-table rows sometimes say ``the words “X”`` rather than ``the
    entry relating to X``.  The quoted-word parser owns the text, while this
    helper adds the independently stated physical column.  It is deliberately
    closed over one table phrase, one column phrase, and one source spelling;
    a row with multiple columns or a range remains on the ordinary text lane
    instead of receiving an inferred cell boundary.
    """
    text = " ".join((extent_cell or "").split()).strip()
    match_text = " ".join((original or "").split()).strip()
    if (
        not text
        or not match_text
        or match_text.startswith("TEXT_")
        or "table" not in text.casefold()
        or re.search(r"\bthe\s+words?\b", text, flags=re.I) is None
    ):
        return None
    column_matches = tuple(_UK_TABLE_COLUMN_WORDS_PHRASE_RE.finditer(text))
    if len(column_matches) != 1:
        return None
    column_match = column_matches[0]
    column_index = _uk_ordinal_to_int(
        column_match.group("ordinal") or column_match.group("number") or ""
    )
    if column_index is None or column_index < 1:
        return None
    # The quoted-word parser is the authority for the spelling.  Require one
    # occurrence in this same source clause so a repeated phrase cannot select
    # an arbitrary cell or silently broaden the patch.
    if text.casefold().count(match_text.casefold()) != 1:
        return None
    return {
        "rule_id": _UK_REPEAL_TABLE_COLUMN_WORDS_TEXT_REPEAL_RULE_ID,
        "selector_mode": "unique_column_text",
        "column_index": column_index,
        "match_text": match_text,
        "match_scope": "contains",
        "source_table_mode": "repeal_table_extent_row_quoted_words_column",
        "table_column_entry_action": "delete_entry_text",
        "text_patch_original": match_text,
        "text_patch_replacement": "",
    }


@dataclass(frozen=True, slots=True)
class _UKRepealTableColumnEntryGroup:
    """One source-proved column and its enumerated entry texts."""

    column_index: int
    entries: tuple[str, ...]
    grammar: str


def _uk_repeal_table_entry_body_parts(body: str) -> tuple[str, ...]:
    """Split one entries-relating-to body at legal-reference boundaries.

    This is deliberately not a comma splitter. A reference such as
    section 234(7)(b), (8) and (9) remains one entry because the comma is
    followed by a parenthesis, while ..., section 250(6) starts a new
    entry at the next typed reference keyword. The result is source text,
    not replay authority; the caller still proves the affected table and
    column before emitting a patch.
    """
    normalized = " ".join(str(body or "").split()).strip(" .;,")
    if not normalized:
        return ()
    parts = _UK_TABLE_ENTRY_BODY_BOUNDARY_RE.split(normalized)
    cleaned: list[str] = []
    for part in parts:
        candidate = " ".join(part.split()).strip(" .;,")
        candidate = _UK_TABLE_ENTRY_TRAILING_CONNECTOR_RE.sub("", candidate)
        candidate = candidate.strip(" .;,")
        if not candidate or _UK_TABLE_ENTRY_BODY_START_RE.search(candidate) is None:
            continue
        cleaned.append(candidate)
    return tuple(cleaned)


def _uk_repeal_table_column_entry_groups(
    extent_cell: str,
) -> tuple[_UKRepealTableColumnEntryGroup, ...]:
    """Parse the canonical repeal-table column-entry enumeration family.

    Accepted source productions are intentionally small:

    * ... the entries relating to— A, B, and C;
    * ... the entry relating to A, the entry relating to B.

    A column phrase is the boundary between productions, so a row containing
    both first- and second-column instructions produces two typed groups. No
    group is emitted when the source is deictic (that column/that Act), when
    an entry body contains another entry anchor, or when a body cannot be
    partitioned into explicit legal-reference starts.
    """
    text = " ".join((extent_cell or "").split()).strip()
    if not text or _UK_THAT_ACT_SCHEDULE_COLUMN_RE.search(text):
        return ()
    column_matches = tuple(_UK_TABLE_COLUMN_PHRASE_RE.finditer(text))
    if not column_matches:
        return ()
    groups: list[_UKRepealTableColumnEntryGroup] = []
    for index, column_match in enumerate(column_matches):
        segment_end = (
            column_matches[index + 1].start()
            if index + 1 < len(column_matches)
            else len(text)
        )
        segment = text[column_match.start() : segment_end].strip(" ;,")
        column_token = str(column_match.group("column") or "")
        column_index = _uk_ordinal_to_int(column_token)
        if column_index is None or column_index < 1:
            continue
        anchor_matches = tuple(_UK_TABLE_ENTRY_ANCHOR_RE.finditer(segment))
        if not anchor_matches:
            continue
        first_anchor = anchor_matches[0]
        is_plural = str(first_anchor.group("plural") or "").lower() == "entries"
        entries: list[str] = []
        grammar = ""
        if is_plural:
            body = segment[first_anchor.end() :]
            if body.startswith(("—", "–", "-")):
                body = body[1:]
            if _UK_TABLE_ENTRY_ANCHOR_RE.search(body) is not None:
                continue
            entries.extend(_uk_repeal_table_entry_body_parts(body))
            grammar = "entries_relating_to"
        else:
            grammar = "repeated_entry_relating_to"
            for anchor_index, anchor in enumerate(anchor_matches):
                body_end = (
                    anchor_matches[anchor_index + 1].start()
                    if anchor_index + 1 < len(anchor_matches)
                    else len(segment)
                )
                body = segment[anchor.end() : body_end]
                # In `the entry relating to A, the entry relating to B`,
                # the next anchor's leading `the` belongs to that anchor,
                # not to A.  Strip it only in this repeated-anchor grammar.
                body = _UK_TABLE_ENTRY_REPEATED_ANCHOR_TAIL_RE.sub("", body)
                candidate = " ".join(body.split()).strip(" .;,")
                if not candidate or _UK_TABLE_ENTRY_BODY_START_RE.search(candidate) is None:
                    continue
                entries.append(candidate)
        if len(entries) < 2 or len(set(entries)) != len(entries):
            continue
        groups.append(
            _UKRepealTableColumnEntryGroup(
                column_index=column_index,
                entries=tuple(entries),
                grammar=grammar,
            )
        )
    return tuple(groups)


def _uk_repeal_table_source_column_hint(
    *,
    effect: UKEffectRecord,
    source_root: ET._Element | None,
) -> int | None:
    """Read one explicit source-column witness from the addressed amendment.

    The repeal-table row may enumerate both columns, while a feed effect
    points at one parent amendment (for example 157(2)(a)). Resolve the
    exact source paragraph id and inspect only that node's nearest structural
    context. A non-unique or absent column remains unresolved; no column is
    inferred from table order or from the feed's child label alone.
    """
    if source_root is None:
        return None
    provision_text = " ".join(str(effect.affecting_provisions or "").split())
    ref_matches = tuple(_UK_SOURCE_COLUMN_PROVISION_REF_RE.finditer(provision_text))
    if len(ref_matches) != 1:
        return None
    ref_match = ref_matches[0]
    labels = tuple(
        str(label).strip().lower()
        for label in re.findall(r"\(\s*([0-9A-Za-z]+)\s*\)", ref_match.group("labels"))
    )
    source_stem = "schedule-{}-paragraph-{}".format(
        _clean_num(ref_match.group("schedule")),
        _clean_num(ref_match.group("paragraph")),
    )
    source_id = source_stem + ("-" + "-".join(labels) if labels else "")
    source_elements = _source_elements_by_id(source_root).get(source_id, ())
    if len(source_elements) != 1:
        return None
    source_element = source_elements[0]
    contexts: list[str] = []
    current: ET._Element | None = source_element
    for _ in range(3):
        if current is None:
            break
        contexts.append(" ".join(_text_content(current).split()))
        current = current.getparent()
    for context in contexts:
        matches = tuple(_UK_SOURCE_ENTRY_COLUMN_RE.finditer(context))
        values = tuple(
            value
            for value in (_uk_ordinal_to_int(match.group("ordinal")) for match in matches)
            if value is not None and value >= 1
        )
        if values and len(set(values)) == 1:
            return values[0]
        if values:
            return None
    return None


def _uk_effect_source_child_label(effect: UKEffectRecord) -> str:
    labels = re.findall(r"\(([A-Za-z])\)", str(effect.affecting_provisions or ""))
    return labels[-1].lower() if labels else ""


def _uk_repeal_table_grouped_column_entry_text_selector(
    extent_cell: str,
    *,
    effect: UKEffectRecord,
) -> dict[str, Any] | None:
    """Extract one effect-split list item from grouped table-column entry repeals."""
    text = " ".join((extent_cell or "").split()).strip()
    if not text:
        return None
    match = re.search(
        r"\bin\s+section\s+\d+\s*,\s+"
        r"(?:the\s+)?entries\s+in\s+(?:the\s+)?"
        r"(?P<column>first|second|third|fourth|fifth|sixth|seventh|eighth|ninth|tenth|\d+(?:st|nd|rd|th)?)"
        r"\s+column\s+of\s+(?:the\s+)?table\s+relating\s+to\s*[—-]\s*"
        r"(?P<body>.+?)\.?$",
        text,
        flags=re.I,
    )
    if match is None:
        return None
    column_index = _uk_ordinal_to_int(match.group("column"))
    source_label = _uk_effect_source_child_label(effect)
    if column_index is None or column_index < 1 or not source_label:
        return None
    source_index = ord(source_label) - ord("a")
    if source_index < 0:
        return None
    entries = [
        " ".join(part.split()).strip(" ,;.")
        for part in re.split(r";\s*", match.group("body"))
    ]
    entries = [entry for entry in entries if entry]
    if source_index >= len(entries):
        return None
    entry_text = entries[source_index]
    if _UK_THAT_ACT_SCHEDULE_COLUMN_RE.search(entry_text):
        return None
    return {
        "rule_id": _UK_REPEAL_TABLE_COLUMN_ENTRY_TEXT_REPEAL_RULE_ID,
        "selector_mode": "unique_column_text",
        "column_index": column_index,
        "match_text": entry_text,
        "match_scope": "full_cell",
        "source_table_mode": "grouped_repeal_table_extent_row",
        "source_group_label": source_label,
        "table_column_entry_action": "delete_entry_text",
        "text_patch_original": entry_text,
        "text_patch_replacement": "",
    }


def _uk_repeal_table_grouped_column_entry_clause_matches_label(
    extent_cell: str,
    *,
    effect: UKEffectRecord,
    target: LegalAddress,
) -> bool:
    text = " ".join((extent_cell or "").split()).strip()
    if not text:
        return False
    if not _uk_repeal_table_column_entry_clause_mentions_target(text, target=target):
        return False
    match = re.search(
        r"\bin\s+section\s+\d+\s*,\s+"
        r"(?:the\s+)?entries\s+in\s+(?:the\s+)?"
        r"(?:first|second|third|fourth|fifth|sixth|seventh|eighth|ninth|tenth|\d+(?:st|nd|rd|th)?)"
        r"\s+column\s+of\s+(?:the\s+)?table\s+relating\s+to\s*[—-]\s*"
        r"(?P<body>.+?)\.?$",
        text,
        flags=re.I,
    )
    if match is None:
        return False
    source_label = _uk_effect_source_child_label(effect)
    if not source_label:
        return False
    source_index = ord(source_label) - ord("a")
    if source_index < 0:
        return False
    entries = [
        " ".join(part.split()).strip(" ,;.")
        for part in re.split(r";\s*", match.group("body"))
    ]
    entries = [entry for entry in entries if entry]
    return source_index < len(entries)


def _uk_source_entry_instruction(
    *,
    effect: UKEffectRecord,
    source_root: ET._Element | None,
    target: LegalAddress,
) -> _UKRepealTableSourceEntryInstruction | None:
    """Read one exact addressed ``omit the entry relating to ...`` source node.

    Effect extraction can deliberately select a broad repeal schedule when a
    compound source reference also names that schedule.  This helper therefore
    resolves the *first* schedule/paragraph component by its stable XML id and
    uses the addressed child as the authority for the entry text and column.
    A savings note (which has no paragraph-child entry instruction) produces no
    claim and remains on the conservative repeal-table path.
    """
    if source_root is None:
        return None
    target_section = next(
        (label for kind, label in target.path if kind.lower() == "section"),
        "",
    )
    target_section = _clean_num(target_section)
    if not target_section:
        return None
    provision_text = " ".join(str(effect.affecting_provisions or "").split())
    ref_matches = tuple(_UK_SOURCE_ENTRY_PROVISION_REF_RE.finditer(provision_text))
    if len(ref_matches) != 1:
        return None
    ref_match = ref_matches[0]
    # XML ``id`` components preserve roman/alphabetic child labels (``i`` is
    # not the number ``1`` here).  Numeric container labels may still be
    # normalized by the source-id stem, but a child label must remain its
    # lexical discriminator so ``(i)`` resolves ``...-i`` rather than
    # silently hijacking ``...-1``.
    labels = tuple(
        str(label).strip().lower()
        for label in re.findall(r"\(\s*([0-9A-Za-z]+)\s*\)", ref_match.group("labels"))
    )
    if not labels:
        return None
    source_id = "schedule-{}-paragraph-{}-{}".format(
        _clean_num(ref_match.group("schedule")),
        _clean_num(ref_match.group("paragraph")),
        "-".join(labels),
    )
    source_elements = _source_elements_by_id(source_root).get(source_id, ())
    if len(source_elements) != 1:
        return None
    source_element = source_elements[0]
    source_text = " ".join(_text_content(source_element).split())
    entry_matches = tuple(_UK_ENTRY_FOR_OR_RELATING_TO_RE.finditer(source_text))
    if len(entry_matches) != 1:
        return None
    entry_match = entry_matches[0]
    if _UK_SOURCE_ENTRY_ACTION_RE.search(source_text[: entry_match.start()]) is None:
        return None
    entry_text = " ".join(source_text[entry_match.end() :].split()).strip(" ,;.")
    entry_text = re.sub(r"\s*,?\s*(?:and|or)\s*$", "", entry_text, flags=re.I)
    entry_text = entry_text.strip(" ,;.")
    if not entry_text or _UK_ENTRY_FOR_OR_RELATING_TO_RE.search(entry_text):
        return None

    parent = source_element.getparent()
    parent_text = " ".join(_text_content(parent).split()) if parent is not None else ""
    column_match = _UK_SOURCE_ENTRY_COLUMN_RE.search(parent_text)
    if column_match is None:
        column_match = _UK_SOURCE_ENTRY_COLUMN_RE.search(source_text)
    if column_match is None:
        return None
    column_ordinal = str(column_match.group("ordinal") or "").lower()
    column_index = _uk_ordinal_to_int(column_ordinal)
    if column_index is None or column_index < 1:
        return None
    if "table" not in parent_text.lower() and "table" not in source_text.lower():
        return None

    ancestor = source_element
    ancestor_parts: list[str] = []
    while ancestor is not None:
        if _tag(ancestor) in {"P1", "P2", "P3", "P4", "P5"}:
            ancestor_parts.append(" ".join(_text_content(ancestor).split()))
        ancestor = ancestor.getparent()
    ancestor_text_full = " ".join(ancestor_parts)
    if not _uk_section_word_label_re(target_section).search(ancestor_text_full):
        # Some Income Tax Act schedules state only ``the Table`` in the
        # addressed P2/P3 instruction; the section number is carried by the
        # typed effect target and is independently corroborated by the repeal
        # table cell below.  Admit that shape only when the effect target is
        # itself an explicit section/Table reference.  A bare or non-table
        # target must remain on the conservative unresolved path.
        affected_text = " ".join(str(effect.affected_provisions or "").split())
        if (
            _uk_section_or_s_label_re(target_section).search(affected_text) is None
            or re.search(r"\btable\b", affected_text, flags=re.I) is None
        ):
            return None
    source_element_id = str(source_element.get("id") or source_element.get("eId") or "")
    return _UKRepealTableSourceEntryInstruction(
        rule_id=_UK_REPEAL_TABLE_SOURCE_ENTRY_INSTRUCTION_RULE_ID,
        source_element_id=source_element_id,
        source_instruction_text=source_text,
        source_parent_text=parent_text,
        source_ancestor_text=ancestor_text_full[:400],
        column_index=column_index,
        column_ordinal=column_ordinal,
        entry_text=entry_text,
    )


def _uk_repeal_table_extent_column_index(extent_clause: str) -> int | None:
    """Return an explicitly named repeal-table column, if the row has one."""
    match = _UK_SOURCE_ENTRY_COLUMN_RE.search(" ".join((extent_clause or "").split()))
    if match is None:
        return None
    ordinal = str(match.group("ordinal") or "")
    value = _uk_ordinal_to_int(ordinal)
    return value if value is not None and value >= 1 else None


def _uk_source_list_entry_instruction(
    *,
    effect: UKEffectRecord,
    source_root: ET._Element | None,
    target: LegalAddress,
) -> _UKRepealTableSourceListEntryInstruction | None:
    """Read one child of ``omit the entries ... relating to``.

    Finance Act schedules often put the action and table/section context on a
    P2 parent, then expose each affected entry as a bare P3 child (for example
    ``a section 77I of TMA 1970``).  The feed flattens that child to an
    ``entry omitted`` row, which otherwise loses the cell boundary and falls
    through to a host-table structural repeal.  This recognizer admits only an
    exact addressed child, an exact parent action/table target, and the explicit
    section/Table effect target; it does not infer a column or a neighbouring
    row.
    """
    if source_root is None:
        return None
    labels_by_kind = {kind.lower(): label for kind, label in target.path}
    target_section = _clean_num(labels_by_kind.get("section", ""))
    if not target_section or labels_by_kind.get("subsection", "").casefold() != "table":
        return None
    affected_text = " ".join(str(effect.affected_provisions or "").split())
    if (
        _uk_section_or_s_label_re(target_section).search(affected_text) is None
        or re.search(r"\btable\b", affected_text, flags=re.I) is None
    ):
        return None
    provision_text = " ".join(str(effect.affecting_provisions or "").split())
    ref_matches = tuple(_UK_SOURCE_ENTRY_PROVISION_REF_RE.finditer(provision_text))
    if len(ref_matches) != 1:
        return None
    ref_match = ref_matches[0]
    labels = tuple(
        str(label).strip().lower()
        for label in re.findall(
            r"\(\s*([0-9A-Za-z]+)\s*\)", ref_match.group("labels")
        )
    )
    if not labels:
        return None
    source_id = "schedule-{}-paragraph-{}-{}".format(
        _clean_num(ref_match.group("schedule")),
        _clean_num(ref_match.group("paragraph")),
        "-".join(labels),
    )
    source_elements = _source_elements_by_id(source_root).get(source_id, ())
    if len(source_elements) != 1:
        return None
    source_element = source_elements[0]
    source_text = " ".join(_text_content(source_element).split())
    label_prefix = re.match(
        rf"^\s*{re.escape(labels[-1])}\s+",
        source_text,
        flags=re.I,
    )
    if label_prefix is None:
        return None
    entry_text = " ".join(source_text[label_prefix.end() :].split()).strip(" ,;.")
    entry_text = re.sub(r"\s*,?\s*(?:and|or)\s*$", "", entry_text, flags=re.I)
    entry_text = entry_text.strip(" ,;.")
    if not entry_text:
        return None
    parent = source_element.getparent()
    parent_text = " ".join(_text_content(parent).split()) if parent is not None else ""
    parent_entry_pos = re.search(r"\bentries?\b", parent_text, flags=re.I)
    if parent_entry_pos is None:
        return None
    parent_before_entries = parent_text[: parent_entry_pos.start()]
    if _UK_SOURCE_ENTRY_ACTION_RE.search(parent_before_entries) is None:
        return None
    if re.search(r"\brelating\s+to\b", parent_text[parent_entry_pos.start() :], flags=re.I) is None:
        return None
    if "table" not in parent_text.lower():
        return None
    if _uk_section_word_label_re(target_section).search(parent_text) is None:
        return None
    ancestor = source_element
    ancestor_parts: list[str] = []
    while ancestor is not None:
        if _tag(ancestor) in {"P1", "P2", "P3", "P4", "P5"}:
            ancestor_parts.append(" ".join(_text_content(ancestor).split()))
        ancestor = ancestor.getparent()
    return _UKRepealTableSourceListEntryInstruction(
        rule_id=_UK_REPEAL_TABLE_SOURCE_ENTRY_TEXT_REPEAL_RULE_ID,
        source_element_id=str(source_element.get("id") or source_element.get("eId") or ""),
        source_instruction_text=source_text,
        source_parent_text=parent_text,
        source_ancestor_text=" ".join(ancestor_parts)[:400],
        entry_text=entry_text,
        target_section=target_section,
    )


def _uk_source_owned_table_entry_repeal(
    *,
    effect: UKEffectRecord,
    source_root: ET._Element | None,
    target: LegalAddress,
    tables: Sequence[_UKRepealExtentSourceTable],
    source_group_scope: _UKRepealTableSourceGroupScope | None,
) -> _UKRepealTableQuotedWordsTextRepeal | None:
    """Corroborate one source-owned entry instruction with one table cell row."""
    instruction = _uk_source_entry_instruction(
        effect=effect,
        source_root=source_root,
        target=target,
    )
    # The direct single-entry construction needs an affecting repeal-table row
    # as its second source witness; the pre-table probe below is reserved for
    # parent-owned list children, which resolve against the live target table.
    if instruction is not None and not tables:
        instruction = None
    if instruction is None:
        list_instruction = _uk_source_list_entry_instruction(
            effect=effect,
            source_root=source_root,
            target=target,
        )
        if list_instruction is None:
            return None
        selector = {
            "rule_id": list_instruction.rule_id,
            "selector_mode": "unique_relating_text",
            "relating_text": list_instruction.entry_text,
            "match_text": list_instruction.entry_text,
            "match_scope": "contains",
            "source_table_mode": "source_owned_list_entry_instruction",
            "table_column_entry_action": "delete_entry_text",
            "allow_unique_descendant_table": True,
            "original_target": legal_address_identity_token(target),
            "target_ref": str(effect.affected_provisions or ""),
            **list_instruction.as_detail(),
        }
        return _UKRepealTableQuotedWordsTextRepeal(
            recognized=True,
            original=list_instruction.entry_text,
            rule_id=list_instruction.rule_id,
            reason_code="source_list_entry_instruction_text_patch",
            match_count=1,
            table_cell_selector=selector,
            replay_target=target,
        )
    matches: list[_UKRepealTableQuotedWordsMatch] = []
    entry_norm = " ".join(instruction.entry_text.split()).casefold()
    for table_index, (table, (enactment_idx, extent_idx)) in enumerate(tables):
        rows = _uk_table_rows_with_rowspans(table)
        last_enactment_cell = ""
        last_identity_cells: tuple[str, ...] = ()
        for row in rows[1:]:
            if len(row) >= max(enactment_idx, extent_idx) + 1:
                enactment_cell = row[enactment_idx]
                extent_cell = row[extent_idx]
                if enactment_cell:
                    last_enactment_cell = enactment_cell
                elif last_enactment_cell:
                    enactment_cell = last_enactment_cell
                identity_cells = tuple(
                    cell
                    for idx, cell in enumerate(row)
                    if idx != extent_idx and cell.strip()
                )
                if identity_cells:
                    last_identity_cells = identity_cells
                elif last_identity_cells:
                    identity_cells = last_identity_cells
            elif len(row) == 1 and last_enactment_cell:
                enactment_cell = last_enactment_cell
                extent_cell = row[0]
                identity_cells = last_identity_cells or (last_enactment_cell,)
            else:
                continue
            enactment_cell, enactment_match_basis = _uk_repeal_table_enactment_match_cell(
                row,
                enactment_idx=enactment_idx,
                extent_idx=extent_idx,
                effect=effect,
                identity_cells=identity_cells,
            )
            if not enactment_match_basis:
                continue
            for extent_clause in _uk_repeal_table_extent_clauses(extent_cell):
                if not _uk_repeal_table_column_entry_clause_mentions_target(
                    extent_clause,
                    target=target,
                ):
                    continue
                extent_column = _uk_repeal_table_extent_column_index(extent_clause)
                extent_norm = " ".join(extent_clause.split()).casefold()
                if extent_norm.count(entry_norm) != 1:
                    continue
                if _UK_ENTRY_FOR_OR_RELATING_TO_RE.search(extent_clause) is None:
                    continue
                if extent_column is not None and extent_column != instruction.column_index:
                    # A single flattened clause can contain both column
                    # instructions (the first column followed by the second
                    # without a sentence boundary). The old first-column
                    # probe was too coarse for this shape. Re-run the
                    # canonical grouped recognizer and admit the row only
                    # when the addressed source entry occurs in the exact
                    # source-named column.
                    grouped = _uk_repeal_table_column_entry_groups(extent_clause)
                    if not any(
                        group.column_index == instruction.column_index
                        and instruction.entry_text in group.entries
                        for group in grouped
                    ):
                        continue
                selector = {
                    "rule_id": _UK_REPEAL_TABLE_COLUMN_ENTRY_TEXT_REPEAL_RULE_ID,
                    "selector_mode": "unique_column_text",
                    "column_index": instruction.column_index,
                    "match_text": instruction.entry_text,
                    "match_scope": "full_cell",
                    "source_table_mode": "source_owned_entry_instruction",
                    "table_column_entry_action": "delete_entry_text",
                    "text_patch_original": instruction.entry_text,
                    "text_patch_replacement": "",
                    **instruction.as_detail(),
                }
                # A source-owned instruction may be addressed by the feed as
                # ``s. 98 Table`` even though the enacted IR carries the table
                # below a real subsection/container.  Preserve the explicit
                # table marker as a typed carrier recovery: replay may inspect
                # only the named parent and must still prove one unique
                # descendant table/cell before mutating it.  This is the same
                # source-owned boundary used by the ordinary table-column
                # lowering lane; omitting the flag here left this one family
                # as an unowned ``table_shape_gap``.
                if target.path and str(target.path[-1][1] or "").casefold() == "table":
                    parent_target = target.parent()
                    if parent_target is not None:
                        selector = {
                            **selector,
                            "allow_unique_descendant_table": True,
                            "table_marker_parent_target": legal_address_identity_token(
                                parent_target
                            ),
                            "table_carrier_recovery_rule": (
                                "uk_replay_table_carrier_anchor_filtered_descendant_table"
                            ),
                        }
                matches.append(
                    _UKRepealTableQuotedWordsMatch(
                        table_index=table_index,
                        original=instruction.entry_text,
                        additional_originals=(),
                        occurrence=0,
                        end_occurrence=0,
                        rule_id=_UK_REPEAL_TABLE_COLUMN_ENTRY_TEXT_REPEAL_RULE_ID,
                        row_text=" | ".join((enactment_cell, extent_clause)),
                        enactment_cell=enactment_cell,
                        extent_cell=extent_clause,
                        enactment_match_basis=enactment_match_basis,
                        table_cell_selector=selector,
                        source_group_scope=source_group_scope,
                        replay_target=target,
                    )
                )
    if len(matches) != 1:
        return _UKRepealTableQuotedWordsTextRepeal(
            recognized=True,
            reason_code="source_entry_instruction_no_unique_repeal_table_row",
            match_count=len(matches),
            source_group_scope=source_group_scope,
        )
    match = matches[0]
    return _UKRepealTableQuotedWordsTextRepeal(
        recognized=True,
        original=match.original,
        rule_id=match.rule_id,
        reason_code="source_entry_instruction_unique_repeal_table_row",
        match_count=1,
        table_index=match.table_index,
        row_text=match.row_text,
        enactment_cell=match.enactment_cell,
        extent_cell=match.extent_cell,
        enactment_match_basis=match.enactment_match_basis,
        table_cell_selector=match.table_cell_selector,
        source_group_scope=match.source_group_scope,
        replay_target=match.replay_target,
    )


def _uk_repeal_table_column_entry_clause_mentions_target(
    extent_cell: str,
    *,
    target: LegalAddress,
) -> bool:
    """Match table-column entry selectors without broadening quoted-word rows."""
    text = " ".join((extent_cell or "").split()).lower()
    labels = {kind: label for kind, label in target.path}
    section = labels.get("section", "").strip().lower()
    subsection = labels.get("subsection", "").strip().lower()
    if not section or subsection != "table" or "table" not in text:
        return False
    return (
        re.search(
            rf"\b(?:section|sections|s)\.?\s*{re.escape(section)}\b",
            text,
        )
        is not None
    )


def _uk_repeal_table_definition_entry_selectors(extent_cell: str) -> tuple[str, ...]:
    text = " ".join(extent_cell.split()).strip()
    if not text:
        return ()
    match = re.search(
        r"\b(?:the\s+)?(?:definition\s+of|entry\s+for)\s+"
        + _uk_quoted_capture("term"),
        text,
        re.I,
    )
    if match is not None:
        tail = text[match.end() :]
        if re.search(r"\b(?:paragraph|paragraphs|sub-?paragraph|sub-?paragraphs|head|heads)\b", tail, re.I):
            return ()
        term = _uk_first_quote_group(match, "term_double", "term_single")
        return (f"TEXT_DEFINITION_ENTRY_{term}",) if term else ()
    plural_match = re.search(
        r"\b(?:the\s+)?(?:entries\s+for|definitions\s+of)\s+(?P<body>.+?)(?:\.|$)",
        text,
        re.I,
    )
    if plural_match is None:
        return ()
    body = plural_match.group("body")
    if re.search(r"\b(?:paragraph|paragraphs|sub-?paragraph|sub-?paragraphs|head|heads)\b", body, re.I):
        return ()
    terms: list[str] = []
    for term_match in re.finditer(_uk_quoted_capture("term"), body):
        term = _uk_first_quote_group(term_match, "term_double", "term_single")
        if term:
            terms.append(f"TEXT_DEFINITION_ENTRY_{term}")
    return tuple(terms)


def _uk_repeal_table_definition_child_selectors(extent_cell: str) -> tuple[str, ...]:
    text = " ".join(extent_cell.split()).strip()
    if not text:
        return ()
    match = re.search(
        r"\bin\s+the\s+definition\s+of\s+"
        + _uk_quoted_capture("term")
        + r",?\s+(?P<kind>paragraphs?|sub-?paragraphs?)\s+(?P<labels>[^.;]+)",
        text,
        re.I,
    )
    if match is None:
        return ()
    term = _uk_first_quote_group(match, "term_double", "term_single")
    if not term:
        return ()
    labels_text = match.group("labels")
    label_matches = list(re.finditer(r"\(\s*(?P<label>[0-9A-Za-z]+)\s*\)", labels_text))
    if not label_matches:
        return ()
    label_remainder = re.sub(r"\(\s*[0-9A-Za-z]+\s*\)", "", labels_text)
    label_remainder = re.sub(r"\b(?:and|or)\b|[,()\s]", "", label_remainder, flags=re.I)
    if label_remainder:
        return ()
    # Nested labels such as `(a)(iii)` need a separate nested-child ownership rule.
    compact = re.sub(r"\s+", "", labels_text)
    if re.search(r"\([0-9A-Za-z]+\)\([0-9A-Za-z]+\)", compact):
        return ()
    kind = "SUBPARAGRAPH" if "sub" in match.group("kind").lower() else "PARAGRAPH"
    return tuple(
        f"TEXT_DEFINITION_CHILD_{kind}_{term}{_UK_DEFINITION_SELECTOR_SEPARATOR}"
        f"{label_match.group('label').strip()}"
        for label_match in label_matches
    )


def _uk_repeal_table_sentence_repeal_requires_selector(extent_cell: str) -> bool:
    text = " ".join((extent_cell or "").split()).strip()
    if not text:
        return False
    return bool(
        re.search(
            r"\b(?:the\s+)?(?:first|1st|second|2nd|third|3rd|fourth|4th|fifth|5th)\s+sentence\b",
            text,
            re.I,
        )
    )


def _uk_repeal_table_sentence_selector(extent_cell: str) -> str:
    text = " ".join((extent_cell or "").split()).strip()
    if not text:
        return ""
    match = re.search(
        r"\b(?:the\s+)?(?P<ordinal>first|1st|second|2nd|third|3rd|fourth|4th|fifth|5th)\s+sentence\b",
        text,
        re.I,
    )
    if match is None:
        return ""
    ordinal = _uk_ordinal_to_int(match.group("ordinal"))
    if ordinal is None:
        return ""
    return f"TEXT_SENTENCE_{ordinal}"


def _uk_repeal_table_reference_selector(extent_cell: str) -> str:
    """Extract singular `the reference to X` repeal-table selectors."""
    text = " ".join((extent_cell or "").split()).strip()
    if not text:
        return ""
    if len(re.findall(r"\bthe\s+reference\s+to\b", text, flags=re.I)) != 1:
        return ""
    if re.search(r"\breferences\s+to\b", text, flags=re.I):
        return ""
    match = re.search(
        r"\bthe\s+reference\s+to\s+(?P<reference>.+?)\s*\.?$",
        text,
        flags=re.I,
    )
    if match is None:
        return ""
    reference = " ".join(match.group("reference").split()).strip(" ,;.")
    if not reference:
        return ""
    if not re.search(
        r"\b(?:section|schedule|paragraph|regulations?|article|part|chapter)\b",
        reference,
        flags=re.I,
    ):
        return ""
    if re.search(r"\b(?:and|or)\b", reference, flags=re.I):
        return ""
    return reference


def _uk_repeal_table_extent_clauses(extent_cell: str) -> list[str]:
    text = " ".join(extent_cell.split()).strip()
    if not text:
        return []
    clauses = _UK_REPEAL_TABLE_EXTENT_SPLIT_RE.split(text)
    expanded: list[str] = []
    for clause in clauses:
        stripped = clause.strip()
        if not stripped:
            continue
        section_dash = _UK_REPEAL_TABLE_SECTION_DASH_RE.match(stripped)
        if section_dash is not None:
            context = section_dash.group("context")
            for part in re.split(r";\s*", section_dash.group("body")):
                part_text = part.strip(" .")
                if part_text:
                    expanded.append(f"{context}, {part_text}.")
            continue
        section_context = _UK_REPEAL_TABLE_SECTION_CONTEXT_RE.match(stripped)
        if section_context is None:
            expanded.append(stripped)
            continue
        parts = re.split(
            r";\s+and\s+(?=in\s+(?:subsection|paragraph|sub-paragraph)\b)",
            section_context.group("body"),
            flags=re.I,
        )
        if len(parts) == 1:
            expanded.append(stripped)
            continue
        context = section_context.group("context")
        for part in parts:
            part_text = part.strip()
            if part_text:
                expanded.append(f"{context}, {part_text}".rstrip(".") + ".")
    return expanded


def _uk_repeal_table_parent_child_scope_clauses(extent_clause: str) -> tuple[str, ...]:
    """Split section-dash repeal rows so child context cannot bleed across semicolons."""
    text = " ".join((extent_clause or "").split()).strip()
    if not text:
        return ()
    section_dash = _UK_REPEAL_TABLE_SECTION_DASH_RE.match(text)
    if section_dash is None:
        return (text,)
    context = section_dash.group("context")
    scoped: list[str] = []
    for part in re.split(r";\s*", section_dash.group("body")):
        part_text = part.strip(" .")
        if part_text:
            scoped.append(f"{context}, {part_text}.")
    return tuple(scoped) or (text,)


def _uk_repeal_table_gateway_text(text: str | None) -> bool:
    """Return true when prose points outward to a repeal extent table."""
    norm = " ".join((text or "").split()).lower()
    if not norm:
        return False
    if "extent specified" in norm and (
        "schedule" in norm or "column" in norm or "table" in norm
    ):
        return True
    return "enactments specified" in norm and (
        "extent" in norm or "column" in norm or "schedule" in norm
    )


def _uk_repeal_schedule_source_text(text: str | None) -> bool:
    """Return true when the extracted source itself is a repeal schedule/table."""
    norm = " ".join((text or "").split()).lower()
    if not norm:
        return False
    if not re.search(r"\brepeals?\b|\brevocations?\b", norm[:240]):
        return False
    return (
        re.search(r"\bextent\s+of\s+(?:repeal|revocation)", norm) is not None
        or re.search(r"\benactments?\b", norm[:400]) is not None
        or re.search(r"\bsection\s+\d+\b", norm[:400]) is not None
    )


def _uk_repeal_extent_search_roots(
    *,
    extracted_el: ET._Element | None,
    extracted_text: str | None,
    source_root: ET._Element | None,
) -> list[ET._Element]:
    """Select source roots that are legally relevant to repeal-table lookup."""
    search_roots: list[ET._Element] = []
    if extracted_el is not None:
        search_roots.append(extracted_el)
    if (
        source_root is not None
        and source_root is not extracted_el
        and _uk_repeal_table_gateway_text(extracted_text)
    ):
        search_roots.append(source_root)
    return search_roots


def _uk_table_is_repeal_extent_source_table(
    table: ET._Element,
    *,
    source_is_repeal_schedule: bool = False,
) -> _UKRepealTableColumns | None:
    # legislation.gov.uk current XML can serialize explanatory tfoot rows before
    # tbody, so the legal table header may not be among the first physical rows.
    for row in _uk_table_rows_with_rowspans(table)[:8]:
        columns = _uk_repeal_table_columns(row)
        if columns is not None:
            return columns
    if source_is_repeal_schedule:
        for row in _uk_table_rows_with_rowspans(table)[:8]:
            if len(row) < 2:
                continue
            extent_cell = " ".join(row[1].split()).lower()
            if re.search(
                r"\b(?:section|sections|schedule|schedules|paragraph|paragraphs|"
                r"subsection|subsections|sub-?paragraph|sub-?paragraphs|word|words)\b",
                extent_cell,
            ):
                return _UKRepealTableColumns(0, 1)
    return None


def _uk_repeal_extent_source_tables(root: ET._Element) -> tuple[_UKRepealExtentSourceTable, ...]:
    cached = _REPEAL_EXTENT_TABLE_CACHE.get(root)
    if cached is not None:
        return cached
    tables: list[_UKRepealExtentSourceTable] = []
    source_is_repeal_schedule = _uk_repeal_schedule_source_text(_text_content(root))
    for el in root.iter():
        if _tag(el).lower() != "table":
            continue
        columns = _uk_table_is_repeal_extent_source_table(
            el,
            source_is_repeal_schedule=source_is_repeal_schedule,
        )
        if columns is not None:
            tables.append(_UKRepealExtentSourceTable(el, columns))
    result = tuple(tables)
    _REPEAL_EXTENT_TABLE_CACHE[root] = result
    return result


def _uk_repeal_extent_source_tables_for_roots(
    roots: Sequence[ET._Element],
) -> tuple[_UKRepealExtentSourceTable, ...]:
    tables: list[_UKRepealExtentSourceTable] = []
    seen_table_ids: set[int] = set()
    for root in roots:
        for source_table in _uk_repeal_extent_source_tables(root):
            table_id = id(source_table.table)
            if table_id in seen_table_ids:
                continue
            seen_table_ids.add(table_id)
            tables.append(source_table)
    return tuple(tables)


def _uk_repeal_table_source_group_ref(
    effect: UKEffectRecord,
) -> tuple[str, str, str] | None:
    """Read one exact ``Sch. N Pt. M(K)`` source-group reference.

    Effects that cite several schedule provisions are deliberately left
    unscoped here.  Choosing one of several source references would be a
    semantic guess; the existing unique-row resolver remains the conservative
    fallback in that case.
    """
    matches = tuple(
        _UK_REPEAL_TABLE_SOURCE_GROUP_REF_RE.finditer(
            " ".join(str(effect.affecting_provisions or "").split())
        )
    )
    if len(matches) != 1:
        return None
    match = matches[0]
    return (
        _clean_num(match.group("schedule")),
        _normalize_schedule_part_label(match.group("part")),
        _clean_num(match.group("group")),
    )


def _uk_repeal_table_source_container_key(
    table: ET._Element,
) -> tuple[str, str, str, str]:
    """Return ``(schedule, part, schedule_id, part_id)`` for one table."""
    schedule_id = ""
    part_id = ""
    schedule_label = ""
    part_label = ""
    current: ET._Element | None = table
    while current is not None:
        tag = _tag(current).lower()
        element_id = str(current.get("id") or "")
        if tag == "part" and not part_id:
            part_id = element_id
            part_match = re.search(
                r"^schedule-(?P<schedule>[0-9A-Za-z]+)-part-(?P<part>.+)$",
                element_id,
                flags=re.I,
            )
            if part_match is not None:
                schedule_label = _clean_num(part_match.group("schedule"))
                part_label = _normalize_schedule_part_label(part_match.group("part"))
        elif tag == "schedule" and not schedule_id:
            schedule_id = element_id
            schedule_match = re.search(
                r"^schedule-(?P<schedule>[0-9A-Za-z]+)$",
                element_id,
                flags=re.I,
            )
            if schedule_match is not None and not schedule_label:
                schedule_label = _clean_num(schedule_match.group("schedule"))
        current = current.getparent()
    return schedule_label, part_label, schedule_id, part_id


def _uk_repeal_table_group_label(table: ET._Element) -> str:
    """Return a source-numbered repeal-table group label when one is explicit."""

    def leading_group_label(text: str) -> str:
        match = _UK_REPEAL_TABLE_GROUP_LABEL_RE.match(" ".join(text.split()))
        return _clean_num(match.group("label")) if match is not None else ""

    rows = _uk_table_rows_with_rowspans(table)
    if rows:
        # Numbered table groups commonly carry a one-cell heading row before
        # the legal column header.  Inspect only that first row; later rows are
        # legal payload and must not become scope authority.
        for cell in rows[0]:
            label = leading_group_label(cell)
            if label:
                return label

    # In some XML generations the heading is a sibling ``TableText`` node
    # immediately before the XHTML table rather than a table row.
    parent = table.getparent()
    if parent is not None:
        children = list(parent)
        try:
            table_index = children.index(table)
        except ValueError:
            table_index = len(children)
        for sibling in reversed(children[:table_index]):
            label = leading_group_label(_text_content(sibling))
            if label:
                return label

    # Current legislation.gov.uk XML sometimes makes the first row the legal
    # header (``Chapter | Short title``) and puts ``(K) ...`` on the nearest
    # paragraph wrapper.  Use only a nearest concrete paragraph, never a Part
    # aggregate whose text can contain several neighbouring groups.
    current = table.getparent()
    while current is not None:
        if _tag(current) in {"Chapter", "P", "P2", "P3", "P4", "P5"}:
            label = leading_group_label(_text_content(current))
            if label:
                return label
        current = current.getparent()
    return ""


def _uk_repeal_extent_source_tables_scoped_to_source_group(
    tables: tuple[_UKRepealExtentSourceTable, ...],
    *,
    effect: UKEffectRecord,
) -> tuple[tuple[_UKRepealExtentSourceTable, ...], _UKRepealTableSourceGroupScope | None]:
    """Scope repeal-table lookup to one source-named schedule table group.

    A source group is admitted only when the effect has exactly one
    ``Sch. N Pt. M(K)`` reference and exactly one discovered XML table has the
    same schedule, part, and numbered group.  Any other shape returns the
    original table set unchanged, preserving the existing unresolved/unique
    matching behavior rather than widening or inventing a target.
    """
    source_ref = _uk_repeal_table_source_group_ref(effect)
    if source_ref is None:
        return tables, None
    schedule_ref, part_ref, group_ref = source_ref
    scoped: list[_UKRepealExtentSourceTable] = []
    source_schedule_id = ""
    source_part_id = ""
    for source_table in tables:
        table_schedule, table_part, schedule_id, part_id = (
            _uk_repeal_table_source_container_key(source_table.table)
        )
        if (
            table_schedule != schedule_ref
            or table_part != part_ref
            or _uk_repeal_table_group_label(source_table.table) != group_ref
        ):
            continue
        scoped.append(source_table)
        source_schedule_id = schedule_id
        source_part_id = part_id
    if len(scoped) != 1:
        return tables, None
    return tuple(scoped), _UKRepealTableSourceGroupScope(
        rule_id=_UK_REPEAL_TABLE_SOURCE_GROUP_SCOPED_RULE_ID,
        schedule_ref=schedule_ref,
        part_ref=part_ref,
        group_ref=group_ref,
        source_schedule_id=source_schedule_id,
        source_part_id=source_part_id,
        scoped_table_count=1,
    )


def _uk_repeal_table_comment_row_disambiguation(
    *,
    effect: UKEffectRecord,
    matches: Sequence[_UKRepealTableQuotedWordsMatch],
) -> tuple[_UKRepealTableQuotedWordsMatch, _UKRepealTableCommentRowDisambiguation] | None:
    """Use one exact quoted feed-comment witness to choose a repeated row."""
    if len(matches) <= 1:
        return None
    comment = " ".join(str(effect.comments or "").split()).strip()
    quoted_segments = _UK_QUOTED_TEXT_RE.findall(comment)
    if len(quoted_segments) != 1:
        return None
    quoted_text = _strip_outer_uk_quotes(quoted_segments[0])
    if not quoted_text:
        return None
    candidates = tuple(
        match
        for match in matches
        if quoted_text.casefold() in match.extent_cell.casefold()
    )
    if len(candidates) != 1:
        return None
    return candidates[0], _UKRepealTableCommentRowDisambiguation(
        rule_id=_UK_REPEAL_TABLE_COMMENT_ROW_DISAMBIGUATED_RULE_ID,
        quoted_text=quoted_text,
        source_comment=comment,
        candidate_count=len(candidates),
    )


def _uk_repeal_table_source_target_recovery(
    *,
    extent_clause: str,
    target: LegalAddress,
    affected_year: str,
    allow_foreign_year_table_reference: bool = False,
) -> _UKRepealTableSourceTargetRecovery | None:
    """Recover a parent table/provision only when the source names that parent.

    Feed extraction can expose a synthetic child (for example ``s. 98
    Table(c)``) even though the repeal-table source explicitly names only the
    containing table.  The source clause must match one immediate ancestor and
    must not narrow that ancestor to descendants; otherwise the original
    target remains unresolved.
    """
    if not target.path or target.path[-1][0] not in {"paragraph", "subparagraph"}:
        return None
    for cut in range(len(target.path) - 1, 0, -1):
        candidate = LegalAddress(
            path=target.path[:cut],
            special=target.special,
            ordinals=tuple((index, ordinal) for index, ordinal in target.ordinals if index < cut),
            root=target.root,
        )
        # This recovery is only for the source's containing provision/table.
        # A schedule descendant (or a section itself) must retain its feed
        # target: selectors such as paragraph definitions, sentence ordinals,
        # and occurrence-qualified words are expressly child-scoped.  The
        # source-group and comment witnesses above do not authorize widening
        # that selector to an ancestor.
        if candidate.path[-1][0] != "subsection":
            continue
        if any(kind == "schedule" for kind, _ in candidate.path):
            continue
        visible_clause = _UK_QUOTED_TEXT_STRIP_RE.sub(
            "",
            " ".join((extent_clause or "").split()).lower(),
        )
        if re.search(
            r"\b(?:paragraph|sub-?paragraph|sentence|definition|entry|"
            r"immediately|preceding|following|at\s+the\s+end|"
            r"first|second|third|fourth|fifth)\b",
            visible_clause,
            flags=re.I,
        ):
            continue
        candidate_section = dict(candidate.path).get("section", "")
        candidate_subsection = dict(candidate.path).get("subsection", "")
        if not candidate_section or not candidate_subsection:
            continue
        if candidate_subsection.casefold() == "table":
            # Table clauses have a dedicated source shape.  Requiring the
            # table word and the named section keeps this branch from treating
            # an arbitrary section mention as a table-cell target.
            if re.search(r"\btable\b", visible_clause, flags=re.I) is None:
                continue
            if _uk_section_word_label_re(candidate_section.lower()).search(visible_clause) is None:
                continue
        elif not _uk_cell_has_section_descendant_scope(
            visible_clause,
            section=candidate_section,
            descendant_labels=(candidate_subsection,),
        ):
            continue
        if not _uk_table_cell_mentions_target(
            extent_clause,
            target=candidate,
            affected_year=affected_year,
            allow_foreign_year_table_reference=allow_foreign_year_table_reference,
        ):
            continue
        if _uk_table_cell_extent_restricts_container_descendants(
            extent_clause,
            container=candidate,
        ):
            continue
        return _UKRepealTableSourceTargetRecovery(
            rule_id=_UK_REPEAL_TABLE_SOURCE_ANCESTOR_TARGET_RULE_ID,
            original_target=target,
            replay_target=candidate,
        )
    return None


def _uk_table_driven_repeal_table_quoted_words_text_repeal(
    *,
    effect: UKEffectRecord,
    extracted_el: ET._Element | None,
    extracted_text: str | None,
    source_root: ET._Element | None,
    target: LegalAddress,
    allow_structural_definition_entry: bool = False,
) -> _UKRepealTableQuotedWordsTextRepeal:
    """Resolve bounded repeal-schedule rows to quoted word-level text deletes."""
    effect_type = str(effect.effect_type or "").strip().lower()
    word_effect = effect_type in {
        "",
        "repealed in part",
        "words repealed",
        "word repealed",
        "words omitted",
        "word omitted",
    }
    table_entry_repeal_effect = effect_type in {
        "entry repealed",
        "entry omitted",
        "entry revoked",
    }
    structural_definition_entry_effect = allow_structural_definition_entry and effect_type in {
        "repealed",
        "omitted",
        "revoked",
    }
    if not word_effect and not structural_definition_entry_effect and not table_entry_repeal_effect:
        return _UKRepealTableQuotedWordsTextRepeal(recognized=False)
    search_roots = _uk_repeal_extent_search_roots(
        extracted_el=extracted_el,
        extracted_text=extracted_text,
        source_root=source_root,
    )
    # An affecting Act can carry the complete ``omit the entries ...`` table
    # instruction without a repeal-extent schedule of its own.  Admit that
    # source-owned list child before requiring an extent-table search root;
    # the replay selector will still prove the unique live table-cell preimage.
    source_owned_list_entry = _uk_source_owned_table_entry_repeal(
        effect=effect,
        source_root=source_root,
        target=target,
        tables=(),
        source_group_scope=None,
    )
    if source_owned_list_entry is not None:
        return source_owned_list_entry
    if not search_roots:
        return _uk_flat_repeal_schedule_quoted_words_text_repeal(
            effect=effect,
            extracted_text=extracted_text,
            target=target,
        )

    matches: list[_UKRepealTableQuotedWordsMatch] = []
    tables = _uk_repeal_extent_source_tables_for_roots(search_roots)
    if not tables:
        return _uk_flat_repeal_schedule_quoted_words_text_repeal(
            effect=effect,
            extracted_text=extracted_text,
            target=target,
        )
    tables, source_group_scope = _uk_repeal_extent_source_tables_scoped_to_source_group(
        tables,
        effect=effect,
    )
    source_owned_entry_repeal = _uk_source_owned_table_entry_repeal(
        effect=effect,
        source_root=source_root,
        target=target,
        tables=tables,
        source_group_scope=source_group_scope,
    )
    if source_owned_entry_repeal is not None:
        return source_owned_entry_repeal
    grouped_column_entry_clause_count = 0
    if table_entry_repeal_effect:
        for table, (_, extent_idx) in tables:
            for row in _uk_table_rows_with_rowspans(table)[1:]:
                if len(row) <= extent_idx:
                    continue
                for extent_clause in _uk_repeal_table_extent_clauses(row[extent_idx]):
                    if _uk_repeal_table_grouped_column_entry_clause_matches_label(
                        extent_clause,
                        effect=effect,
                        target=target,
                    ):
                        grouped_column_entry_clause_count += 1
    unsupported_sentence_repeal: _UKRepealTableQuotedWordsTextRepeal | None = None
    for table_index, (table, (enactment_idx, extent_idx)) in enumerate(tables):
        rows = _uk_table_rows_with_rowspans(table)
        last_enactment_cell = ""
        last_identity_cells: tuple[str, ...] = ()
        for row in rows[1:]:
            if len(row) >= max(enactment_idx, extent_idx) + 1:
                enactment_cell = row[enactment_idx]
                extent_cell = row[extent_idx]
                if enactment_cell:
                    last_enactment_cell = enactment_cell
                elif last_enactment_cell:
                    enactment_cell = last_enactment_cell
                identity_cells = tuple(
                    cell
                    for idx, cell in enumerate(row)
                    if idx != extent_idx and cell.strip()
                )
                if identity_cells:
                    last_identity_cells = identity_cells
                elif last_identity_cells:
                    identity_cells = last_identity_cells
            elif len(row) == 1 and last_enactment_cell:
                enactment_cell = last_enactment_cell
                extent_cell = row[0]
                identity_cells = last_identity_cells or (last_enactment_cell,)
            else:
                continue
            enactment_cell, enactment_match_basis = _uk_repeal_table_enactment_match_cell(
                row,
                enactment_idx=enactment_idx,
                extent_idx=extent_idx,
                effect=effect,
                identity_cells=identity_cells,
            )
            if not enactment_match_basis:
                continue
            for extent_clause in _uk_repeal_table_extent_clauses(extent_cell):
                source_target_recovery = _uk_repeal_table_source_target_recovery(
                    extent_clause=extent_clause,
                    target=target,
                    affected_year=str(effect.affected_year or ""),
                    allow_foreign_year_table_reference=bool(enactment_match_basis),
                )
                source_match_target = (
                    source_target_recovery.replay_target
                    if source_target_recovery is not None
                    else target
                )
                mentions_target = _uk_table_cell_mentions_target(
                    extent_clause,
                    target=source_match_target,
                    affected_year=str(effect.affected_year or ""),
                    allow_foreign_year_table_reference=bool(enactment_match_basis),
                )
                table_cell_selector = _uk_repeal_table_column_entry_text_selector(extent_clause)
                if (
                    table_cell_selector is None
                    and table_entry_repeal_effect
                    and grouped_column_entry_clause_count == 1
                ):
                    table_cell_selector = _uk_repeal_table_grouped_column_entry_text_selector(
                        extent_clause,
                        effect=effect,
                    )
                grouped_word_entry_selector: dict[str, Any] | None = None
                grouped_word_entry_originals: tuple[str, ...] = ()
                if table_cell_selector is None and word_effect:
                    grouped = _uk_repeal_table_column_entry_groups(extent_clause)
                    source_column_hint = (
                        _uk_repeal_table_source_column_hint(
                            effect=effect,
                            source_root=source_root,
                        )
                        if grouped
                        else None
                    )
                    if source_column_hint is not None:
                        grouped = tuple(
                            group
                            for group in grouped
                            if group.column_index == source_column_hint
                        )
                    else:
                        # A grouped word-list has no replay authority without
                        # an exact source-column witness from the addressed
                        # amendment node.  Even a single visible group is not
                        # enough: the feed may have selected a broad or
                        # editorially flattened source fragment.  Preserve it
                        # as a residual rather than deleting table text by
                        # inference.
                        grouped = ()
                    if len(grouped) == 1:
                        group = grouped[0]
                        grouped_word_entry_selector = {
                            "rule_id": _UK_REPEAL_TABLE_GROUPED_COLUMN_ENTRY_TEXT_REPEAL_RULE_ID,
                            "selector_mode": "unique_column_text",
                            "column_index": group.column_index,
                            "match_text": group.entries[0],
                            "match_scope": "full_cell",
                            "source_table_mode": "grouped_column_entries",
                            "source_group_grammar": group.grammar,
                            "source_group_entry_texts": group.entries,
                            "table_column_entry_action": "delete_entry_text",
                            "text_patch_original": group.entries[0],
                            "text_patch_replacement": "",
                        }
                        grouped_word_entry_originals = group.entries[1:]
                        table_cell_selector = grouped_word_entry_selector
                column_entry_mentions_target = (
                    table_cell_selector is not None
                    and _uk_repeal_table_column_entry_clause_mentions_target(
                        extent_clause,
                        target=source_match_target,
                    )
                )
                if not mentions_target and not column_entry_mentions_target:
                    continue
                additional_originals: tuple[str, ...] = ()
                rule_id = _UK_REPEAL_TABLE_QUOTED_WORDS_TEXT_REPEAL_RULE_ID
                if grouped_word_entry_selector is not None:
                    rule_id = _UK_REPEAL_TABLE_GROUPED_COLUMN_ENTRY_TEXT_REPEAL_RULE_ID
                    additional_originals = grouped_word_entry_originals
                original = ""
                occurrence = 0
                end_occurrence = 0
                if not structural_definition_entry_effect and not table_entry_repeal_effect:
                    original = _uk_repeal_table_mixed_clause_word_selector(
                        extent_clause,
                        target=source_match_target,
                    )
                    if not original:
                        multiple_originals = _uk_repeal_table_multiple_quoted_words_selectors(
                            extent_clause
                        )
                        if multiple_originals:
                            original = multiple_originals[0]
                            additional_originals = multiple_originals[1:]
                            rule_id = _UK_REPEAL_TABLE_MULTI_QUOTED_WORDS_RULE_ID
                    if not original:
                        (
                            original,
                            occurrence,
                            end_occurrence,
                        ) = _uk_repeal_table_quoted_words_selector(extent_clause)
                if not original:
                    definition_originals = _uk_repeal_table_definition_entry_selectors(extent_clause)
                    if definition_originals:
                        original = definition_originals[0]
                        additional_originals = definition_originals[1:]
                        rule_id = _UK_REPEAL_TABLE_DEFINITION_ENTRY_TEXT_REPEAL_RULE_ID
                if (
                    not original
                    and not structural_definition_entry_effect
                    and column_entry_mentions_target
                ):
                    if table_cell_selector:
                        original = str(table_cell_selector["match_text"])
                        rule_id = (
                            _UK_REPEAL_TABLE_GROUPED_COLUMN_ENTRY_TEXT_REPEAL_RULE_ID
                            if grouped_word_entry_selector is not None
                            else _UK_REPEAL_TABLE_COLUMN_ENTRY_TEXT_REPEAL_RULE_ID
                        )
                if (
                    not original
                    and not structural_definition_entry_effect
                ):
                    reference_original = _uk_repeal_table_reference_selector(extent_clause)
                    if reference_original:
                        original = reference_original
                        rule_id = _UK_REPEAL_TABLE_REFERENCE_TEXT_REPEAL_RULE_ID
                if (
                    not original
                    and not structural_definition_entry_effect
                ):
                    sentence_original = _uk_repeal_table_sentence_selector(extent_clause)
                    if sentence_original:
                        original = sentence_original
                        rule_id = _UK_REPEAL_TABLE_SENTENCE_TEXT_REPEAL_RULE_ID
                if (
                    not original
                    and not structural_definition_entry_effect
                ):
                    definition_child_originals = _uk_repeal_table_definition_child_selectors(
                        extent_clause
                    )
                    if definition_child_originals:
                        original = definition_child_originals[0]
                        additional_originals = definition_child_originals[1:]
                        rule_id = _UK_REPEAL_TABLE_DEFINITION_CHILD_TEXT_REPEAL_RULE_ID
                if (
                    table_cell_selector is None
                    and original
                    and rule_id
                    in {
                        _UK_REPEAL_TABLE_QUOTED_WORDS_TEXT_REPEAL_RULE_ID,
                        _UK_REPEAL_TABLE_MULTI_QUOTED_WORDS_RULE_ID,
                    }
                ):
                    table_cell_selector = _uk_repeal_table_column_words_text_selector(
                        extent_clause,
                        original=original,
                    )
                if not original:
                    if (
                        unsupported_sentence_repeal is None
                        and _uk_repeal_table_sentence_repeal_requires_selector(extent_clause)
                    ):
                        unsupported_sentence_repeal = _UKRepealTableQuotedWordsTextRepeal(
                            recognized=True,
                            reason_code="sentence_repeal_requires_sentence_selector",
                            match_count=1,
                            table_index=table_index,
                            row_text=" | ".join((enactment_cell, extent_clause)),
                            enactment_cell=enactment_cell,
                            extent_cell=extent_clause,
                            enactment_match_basis=enactment_match_basis,
                            source_group_scope=source_group_scope,
                        )
                    continue
                matches.append(
                    _UKRepealTableQuotedWordsMatch(
                        table_index=table_index,
                        original=original,
                        additional_originals=additional_originals,
                        occurrence=occurrence,
                        end_occurrence=end_occurrence,
                        rule_id=rule_id,
                        row_text=" | ".join((enactment_cell, extent_clause)),
                        enactment_cell=enactment_cell,
                        extent_cell=extent_clause,
                        enactment_match_basis=enactment_match_basis,
                        table_cell_selector=table_cell_selector,
                        source_group_scope=source_group_scope,
                        source_target_recovery=source_target_recovery,
                        replay_target=source_match_target,
                    )
                )

    source_comment_witness: _UKRepealTableCommentRowDisambiguation | None = None
    if len(matches) != 1:
        comment_disambiguation = _uk_repeal_table_comment_row_disambiguation(
            effect=effect,
            matches=matches,
        )
        if comment_disambiguation is not None:
            selected_match, source_comment_witness = comment_disambiguation
            matches = [selected_match]
    if len(matches) != 1:
        if unsupported_sentence_repeal is not None and not matches:
            return unsupported_sentence_repeal
        if not matches:
            flat_repeal = _uk_flat_repeal_schedule_quoted_words_text_repeal(
                effect=effect,
                extracted_text=extracted_text,
                target=target,
            )
            if flat_repeal.recognized:
                return flat_repeal
        return _UKRepealTableQuotedWordsTextRepeal(
            recognized=True,
            reason_code="no_unique_matching_repeal_table_row",
            match_count=len(matches),
            source_group_scope=source_group_scope,
        )

    match = matches[0]
    return _UKRepealTableQuotedWordsTextRepeal(
        recognized=True,
        original=match.original,
        additional_originals=match.additional_originals,
        rule_id=match.rule_id,
        reason_code="",
        match_count=1,
        table_index=match.table_index,
        row_text=match.row_text,
        enactment_cell=match.enactment_cell,
        extent_cell=match.extent_cell,
        enactment_match_basis=match.enactment_match_basis,
        occurrence=match.occurrence,
        end_occurrence=match.end_occurrence,
        table_cell_selector=match.table_cell_selector,
        source_group_scope=match.source_group_scope,
        source_comment_witness=source_comment_witness or match.source_comment_witness,
        source_target_recovery=match.source_target_recovery,
        replay_target=match.replay_target,
    )


def _uk_repeal_table_clause_is_structural_repeal(extent_clause: str) -> bool:
    """Return true for repeal-table clauses that claim whole target provisions."""
    text = " ".join((extent_clause or "").split()).strip()
    if not text:
        return False
    if _UK_REPEAL_TABLE_QUOTED_CLAUSE_RE.search(text):
        return False
    norm = text.lower()
    if _UK_REPEAL_TABLE_TEXT_REWRITE_TERM_RE.search(norm):
        return False
    return bool(_UK_REPEAL_TABLE_STRUCTURAL_TERM_RE.search(norm))


def _uk_repeal_table_mixed_clause_explicitly_names_structural_target(
    extent_clause: str,
    *,
    target: LegalAddress,
) -> bool:
    """Return true when a mixed word/structural repeal row separately names target."""
    if _uk_repeal_table_mixed_clause_names_section_subsection_paragraph_before_word_clause(
        extent_clause,
        target=target,
    ):
        return True
    if _uk_repeal_table_mixed_clause_carries_schedule_paragraph_descendant(
        extent_clause,
        target=target,
    ):
        return True
    label = target.leaf_label().strip()
    if not label:
        return False
    kind = target.leaf_kind().strip().lower()
    kind_patterns = {
        "section": r"sections?",
        "subsection": r"subsections?",
        "schedule": r"schedules?",
        "paragraph": r"paragraphs?",
        "subparagraph": r"sub-?paragraphs?",
    }
    kind_pattern = kind_patterns.get(kind)
    if kind_pattern is None:
        return False
    scope_text = " ".join((extent_clause or "").split())
    scope_text = re.sub(r"[“\"'‘].*?[”\"'’]", "", scope_text)
    if kind in {"subsection", "paragraph", "subparagraph"}:
        label_pattern = rf"\(\s*{re.escape(label)}\s*\)(?=$|[\s,.;])"
    else:
        label_pattern = rf"{re.escape(label)}\b"
    return re.search(
        rf"(?:[,;—–-]|\band\b)\s*(?:the\s+)?{kind_pattern}\s*{label_pattern}",
        scope_text,
        flags=re.I,
    ) is not None or _uk_repeal_table_mixed_clause_names_target_in_list_or_range(
        scope_text,
        kind_pattern=kind_pattern,
        label=label,
    )


def _uk_repeal_table_mixed_clause_names_section_subsection_paragraph_before_word_clause(
    extent_clause: str,
    *,
    target: LegalAddress,
) -> bool:
    """Match `subsection (1)(a), and in subsection (1)(b) the word ...`.

    UK repeal tables sometimes use `subsection (N)(x)` as shorthand for a
    paragraph-level target under a section. This matcher accepts only the
    structural child before a separate later word-deletion clause.
    """

    labels = {kind: label for kind, label in target.path}
    section = _clean_num(labels.get("section", ""))
    subsection = _clean_num(labels.get("subsection", ""))
    paragraph = _clean_num(labels.get("paragraph", ""))
    if not section or not subsection or not paragraph:
        return False
    scope_text = " ".join((extent_clause or "").split())
    scope_text = re.sub(r"[“\"'‘].*?[”\"'’]", "", scope_text)
    if re.search(rf"\bsection\s+{re.escape(section)}\b", scope_text, flags=re.I) is None:
        return False
    return (
        re.search(
            rf"\bsubsections?\s*\(\s*{re.escape(subsection)}\s*\)"
            rf"\s*\(\s*{re.escape(paragraph)}\s*\)\s*[,;]\s*"
            r"(?:and\s+)?in\s+subsection\s*\(",
            scope_text,
            flags=re.I,
        )
        is not None
    )


def _uk_repeal_table_mixed_clause_carries_schedule_paragraph_descendant(
    extent_clause: str,
    *,
    target: LegalAddress,
) -> bool:
    """Match carried schedule paragraph descendants in mixed repeal-table rows.

    This owns only source-listed targets such as
    `In Schedule 7, paragraphs ... 48(1), (2), (3) and (5)(a), (b) and (c)`;
    later `in paragraph 36, the words ...` clauses remain word-level source
    facts and do not authorize structural repeal of paragraph 36.
    """

    labels = {kind: label for kind, label in target.path}
    schedule = _clean_num(labels.get("schedule", ""))
    paragraph = _clean_num(labels.get("paragraph", ""))
    subparagraph = _clean_num(labels.get("subparagraph", ""))
    item = _clean_num(labels.get("item", ""))
    if not schedule or not paragraph or not subparagraph:
        return False

    scope_text = " ".join((extent_clause or "").split())
    scope_text = re.sub(r"[“\"'‘].*?[”\"'’]", "", scope_text)
    if not _uk_schedule_in_cell_text(scope_text.lower(), re.escape(schedule.lower())):
        return False

    for match in re.finditer(
        r"\bparagraphs?\s+(?P<body>[^.;]+)",
        scope_text,
        flags=re.I,
    ):
        if _uk_carried_paragraph_descendant_body_mentions_target(
            match.group("body"),
            paragraph=paragraph,
            subparagraph=subparagraph,
            item=item,
        ):
            return True
    return False


def _uk_repeal_table_mixed_clause_carries_schedule_descendant_before_definition(
    extent_clause: str,
    *,
    target: LegalAddress,
) -> bool:
    """Match a structural schedule descendant before a separate definition repeal.

    This is deliberately narrower than the word-level mixed-row splitter: the
    definition/entry text is a separate source fact and does not authorize a
    repeal of its containing paragraph.
    """

    scope_text = " ".join((extent_clause or "").split())
    if not re.search(r"\b(?:definition|entry|entries)\b", scope_text, flags=re.I):
        return False
    definition_start = re.search(
        r"\b(?:definition|entry|entries)\b",
        scope_text,
        flags=re.I,
    )
    if definition_start is None:
        return False
    structural_prefix = scope_text[: definition_start.start()]
    return _uk_repeal_table_mixed_clause_carries_schedule_paragraph_descendant(
        structural_prefix,
        target=target,
    )


def _uk_carried_paragraph_descendant_body_mentions_target(
    body: str,
    *,
    paragraph: str,
    subparagraph: str,
    item: str,
) -> bool:
    current_paragraph = ""
    current_subparagraph = ""
    for token_match in _UK_CARRIED_PARAGRAPH_DESCENDANT_TOKEN_RE.finditer(body or ""):
        bare = token_match.group("bare")
        parens_text = token_match.group("bare_parens") or token_match.group("paren_only") or ""
        parens = tuple(
            _clean_num(paren_match.group(1))
            for paren_match in re.finditer(r"\(\s*([0-9a-zivxlcdm]+)\s*\)", parens_text, re.I)
        )
        if bare:
            current_paragraph = _clean_num(bare)
            current_subparagraph = ""
            if not parens:
                continue
            current_subparagraph = parens[0]
            candidate_item = parens[1] if len(parens) > 1 else ""
            if (
                current_paragraph == paragraph
                and current_subparagraph == subparagraph
                and candidate_item == item
            ):
                return True
            continue
        if current_paragraph != paragraph or not parens:
            continue
        if len(parens) > 1:
            current_subparagraph = parens[0]
            candidate_item = parens[1]
        elif item and current_subparagraph == subparagraph and parens[0].isalpha():
            candidate_item = parens[0]
        else:
            current_subparagraph = parens[0]
            candidate_item = ""
        if current_subparagraph == subparagraph and candidate_item == item:
            return True
    return False


def _uk_repeal_table_mixed_clause_names_target_in_list_or_range(
    scope_text: str,
    *,
    kind_pattern: str,
    label: str,
) -> bool:
    """Match the structural half of mixed rows like `subsections (1) to (5)`."""
    wanted = _clean_num(label)
    if not wanted:
        return False
    for match in re.finditer(
        rf"(?:[,;—–-]|\band\b)\s*(?:\([a-z]\)\s*)?(?:the\s+)?{kind_pattern}\s+(?P<body>[^.;]+)",
        scope_text,
        flags=re.I,
    ):
        body = re.split(
            r"(?:;\s*|,\s*(?:and\s+)?|\band\s+)"
            r"(?:\([a-z]\)\s*)?in\s+(?:subsection|paragraph|sub-?paragraph)\b",
            match.group("body"),
            maxsplit=1,
            flags=re.I,
        )[0]
        if _uk_container_label_body_mentions_label(body, wanted):
            return True
        if not wanted.isdigit():
            continue
        wanted_int = int(wanted)
        for range_match in re.finditer(
            r"\(\s*(?P<start>[0-9]+|[ivxlcdm]+)\s*\)\s*"
            r"(?:to|-|–|—)\s*"
            r"\(\s*(?P<end>[0-9]+|[ivxlcdm]+)\s*\)",
            body,
            flags=re.I,
        ):
            start = _clean_num(range_match.group("start"))
            end = _clean_num(range_match.group("end"))
            if not start.isdigit() or not end.isdigit():
                continue
            low = min(int(start), int(end))
            high = max(int(start), int(end))
            if low <= wanted_int <= high:
                return True
    return False


def _uk_repeal_table_mixed_clause_explicitly_names_target_with_parent(
    extent_clause: str,
    *,
    target: LegalAddress,
    affected_year: str,
) -> bool:
    """Return true when a mixed row names the parent context plus target leaf."""
    if len(target.path) < 2:
        return False
    parent_target = dc_replace(
        target,
        path=target.path[:-1],
        special=None,
        ordinals=tuple(
            (index, ordinal)
            for index, ordinal in target.ordinals
            if index < len(target.path) - 1
        ),
    )
    return _uk_table_cell_mentions_target(
        extent_clause,
        target=parent_target,
        affected_year=affected_year,
    ) and _uk_repeal_table_mixed_clause_explicitly_names_structural_target(
        extent_clause,
        target=target,
    )


def _uk_repeal_table_mixed_clause_word_selector(
    extent_clause: str,
    *,
    target: LegalAddress,
) -> str:
    """Return a contextual selector for mixed structural + adjacent-word repeals."""
    leaf_kind = target.leaf_kind().strip().lower()
    leaf_label = target.leaf_label().strip()
    if leaf_kind not in {"paragraph", "subparagraph", "item", "point"} or not leaf_label:
        return ""
    text = " ".join((extent_clause or "").split()).strip()
    quoted = _uk_quoted_capture("word")
    preceding_target = re.search(
        r"(?:the\s+)?(?:preceding\s+word|word)\s+"
        + quoted
        + r"\s+(?:immediately\s+)?(?:before|preceding)\s+it\b",
        text,
        re.I,
    )
    preceding_bare = re.search(
        r"(?:the\s+)?preceding\s+word\s+" + quoted,
        text,
        re.I,
    )
    preceding_quoted = re.search(
        r"(?:the\s+)?" + quoted + r"\s+(?:immediately\s+)?(?:before|preceding)\s+it\b",
        text,
        re.I,
    )
    match = preceding_target or preceding_bare or preceding_quoted
    if match is None:
        following_target = re.search(
            r"(?:the\s+)?word\s+"
            + quoted
            + r"\s+(?:immediately\s+)?following\s+(?:it|that\s+"
            + re.escape(leaf_kind)
            + r")\b",
            text,
            re.I,
        )
        if following_target is None:
            return ""
        word = _uk_first_quote_group(
            following_target,
            "word_double",
            "word_single",
        )
        if not word:
            return ""
        return f"TEXT_WORD_{word}_IMMEDIATELY_FOLLOWING_{leaf_kind}_{leaf_label}"
    word = _uk_first_quote_group(match, "word_double", "word_single")
    if not word:
        return ""
    return f"TEXT_WORD_{word}_IMMEDIATELY_PRECEDING_{leaf_kind}_{leaf_label}"


def _uk_repeal_table_explicit_child_structural_targets(
    extent_clause: str,
    *,
    parent_target: LegalAddress,
) -> tuple[LegalAddress, ...]:
    """Return child targets explicitly named inside a parent-scoped mixed repeal row."""
    if not parent_target.path:
        return ()
    scope_text = " ".join((extent_clause or "").split())
    scope_text = re.sub(r"[“\"'‘].*?[”\"'’]", "", scope_text)
    child_kind_patterns = (
        ("paragraph", r"paragraphs?"),
        ("subparagraph", r"sub-?paragraphs?"),
        ("item", r"items?"),
        ("point", r"points?"),
    )
    targets: list[LegalAddress] = []
    seen: set[TreePath] = set()
    for child_kind, kind_pattern in child_kind_patterns:
        for list_match in re.finditer(
            rf"(?:[,;]|\band\b)\s*(?:the\s+)?{kind_pattern}\s+"
            r"(?P<body>(?:\(\s*[0-9a-zivxlcdm]+\s*\)(?:\s*(?:,|and)\s*)?)+)",
            scope_text,
            flags=re.I,
        ):
            for label_match in re.finditer(
                r"\(\s*(?P<label>[0-9a-zivxlcdm]+)\s*\)",
                list_match.group("body"),
                flags=re.I,
            ):
                label = _clean_num(label_match.group("label"))
                if not label:
                    continue
                target = dc_replace(
                    parent_target,
                    path=(*parent_target.path, (child_kind, label)),
                    special=None,
                )
                if target.path in seen:
                    continue
                seen.add(target.path)
                targets.append(target)
        for match in re.finditer(
            rf"(?:[,;]|\band\b)\s*(?:the\s+)?{kind_pattern}\s*\(\s*(?P<label>[0-9a-zivxlcdm]+)\s*\)",
            scope_text,
            flags=re.I,
        ):
            label = _clean_num(match.group("label"))
            if not label:
                continue
            target = dc_replace(
                parent_target,
                path=(*parent_target.path, (child_kind, label)),
                special=None,
            )
            if target.path in seen:
                continue
            if not _uk_repeal_table_mixed_clause_explicitly_names_structural_target(
                extent_clause,
                target=target,
            ):
                continue
            seen.add(target.path)
            targets.append(target)
    return tuple(targets)


def _uk_table_driven_repeal_table_parent_child_text_repeal_split(
    *,
    effect: UKEffectRecord,
    extracted_el: ET._Element | None,
    extracted_text: str | None,
    source_root: ET._Element | None,
    target: LegalAddress,
) -> _UKRepealTableParentChildTextRepealSplit:
    """Resolve parent feed targets whose repeal row names child and text deletes."""
    effect_type = str(effect.effect_type or "").strip().lower()
    source_supplies_repeal_action = (
        not effect_type and _uk_repeal_schedule_source_text(extracted_text)
    )
    if effect_type not in {"repealed", "omitted", "revoked"} and not source_supplies_repeal_action:
        return _UKRepealTableParentChildTextRepealSplit(recognized=False)
    if str(target.special or "") == "whole_act" or not target.path:
        return _UKRepealTableParentChildTextRepealSplit(recognized=False)
    search_roots = _uk_repeal_extent_search_roots(
        extracted_el=extracted_el,
        extracted_text=extracted_text,
        source_root=source_root,
    )
    if not search_roots:
        return _UKRepealTableParentChildTextRepealSplit(recognized=False)
    tables = _uk_repeal_extent_source_tables_for_roots(search_roots)
    if not tables:
        return _UKRepealTableParentChildTextRepealSplit(recognized=False)

    matches: list[_UKRepealTableParentChildTextRepealMatch] = []
    for table_index, (table, (enactment_idx, extent_idx)) in enumerate(tables):
        rows = _uk_table_rows_with_rowspans(table)
        last_enactment_cell = ""
        last_identity_cells: tuple[str, ...] = ()
        for row in rows[1:]:
            if len(row) >= max(enactment_idx, extent_idx) + 1:
                enactment_cell = row[enactment_idx]
                extent_cell = row[extent_idx]
                if enactment_cell:
                    last_enactment_cell = enactment_cell
                elif last_enactment_cell:
                    enactment_cell = last_enactment_cell
                identity_cells = tuple(
                    cell
                    for idx, cell in enumerate(row)
                    if idx != extent_idx and cell.strip()
                )
                if identity_cells:
                    last_identity_cells = identity_cells
                elif last_identity_cells:
                    identity_cells = last_identity_cells
            elif len(row) == 1 and last_enactment_cell:
                enactment_cell = last_enactment_cell
                extent_cell = row[0]
                identity_cells = last_identity_cells or (last_enactment_cell,)
            else:
                continue
            enactment_cell, enactment_match_basis = _uk_repeal_table_enactment_match_cell(
                row,
                enactment_idx=enactment_idx,
                extent_idx=extent_idx,
                effect=effect,
                identity_cells=identity_cells,
            )
            if not enactment_match_basis:
                continue
            for extent_clause in _uk_repeal_table_extent_clauses(extent_cell):
                for scope_clause in _uk_repeal_table_parent_child_scope_clauses(extent_clause):
                    parent_target = target
                    structural_target: LegalAddress | None = None
                    text_selectors: list[str] = []
                    target_self_word_selector = _uk_repeal_table_mixed_clause_word_selector(
                        scope_clause,
                        target=target,
                    )
                    if (
                        target_self_word_selector
                        and len(target.path) >= 2
                        and _uk_repeal_table_mixed_clause_explicitly_names_target_with_parent(
                            scope_clause,
                            target=target,
                            affected_year=str(effect.affected_year or ""),
                        )
                    ):
                        parent_target = dc_replace(
                            target,
                            path=target.path[:-1],
                            special=None,
                            ordinals=tuple(
                                (index, ordinal)
                                for index, ordinal in target.ordinals
                                if index < len(target.path) - 1
                            ),
                        )
                        structural_target = target
                        text_selectors.append(target_self_word_selector)
                    elif _uk_table_cell_mentions_target(
                        scope_clause,
                        target=target,
                        affected_year=str(effect.affected_year or ""),
                    ):
                        child_targets = _uk_repeal_table_explicit_child_structural_targets(
                            scope_clause,
                            parent_target=target,
                        )
                        if len(child_targets) != 1:
                            continue
                        structural_target = child_targets[0]
                    else:
                        continue

                    if structural_target is None:
                        continue
                    mixed_word_selector = _uk_repeal_table_mixed_clause_word_selector(
                        scope_clause,
                        target=structural_target,
                    )
                    if mixed_word_selector and mixed_word_selector not in text_selectors:
                        text_selectors.append(mixed_word_selector)
                    quoted_selector, _occurrence, _end_occurrence = (
                        _uk_repeal_table_quoted_words_selector(scope_clause)
                    )
                    if quoted_selector and quoted_selector.startswith("TEXT_FROM_"):
                        text_selectors.append(quoted_selector)
                    if not text_selectors:
                        continue
                    matches.append(
                        _UKRepealTableParentChildTextRepealMatch(
                            table_index=table_index,
                            row_text=" | ".join((enactment_cell, scope_clause)),
                            enactment_cell=enactment_cell,
                            extent_cell=scope_clause,
                            enactment_match_basis=enactment_match_basis,
                            parent_target=parent_target,
                            structural_target=structural_target,
                            text_selectors=tuple(text_selectors),
                        )
                    )

    if len(matches) != 1:
        if not matches:
            return _UKRepealTableParentChildTextRepealSplit(recognized=False)
        return _UKRepealTableParentChildTextRepealSplit(
            recognized=True,
            reason_code="no_unique_parent_child_text_repeal_row",
            match_count=len(matches),
        )
    match = matches[0]
    return _UKRepealTableParentChildTextRepealSplit(
        recognized=True,
        parent_target=match.parent_target,
        structural_target=match.structural_target,
        text_selectors=match.text_selectors,
        reason_code="parent_target_child_structural_and_text_repeal_split",
        match_count=1,
        table_index=match.table_index,
        row_text=match.row_text,
        enactment_cell=match.enactment_cell,
        extent_cell=match.extent_cell,
        enactment_match_basis=match.enactment_match_basis,
    )


def _uk_table_driven_repeal_table_structural_repeal(
    *,
    effect: UKEffectRecord,
    extracted_el: ET._Element | None,
    extracted_text: str | None,
    source_root: ET._Element | None,
    target: LegalAddress,
) -> _UKRepealTableStructuralRepeal:
    """Resolve repeal-schedule rows that exactly corroborate a provision repeal."""
    effect_type = str(effect.effect_type or "").strip().lower()
    source_supplies_repeal_action = (
        not effect_type and _uk_repeal_schedule_source_text(extracted_text)
    )
    if effect_type not in {"repealed", "omitted", "revoked"} and not source_supplies_repeal_action:
        return _UKRepealTableStructuralRepeal(recognized=False)
    if str(target.special or "") == "whole_act":
        return _UKRepealTableStructuralRepeal(recognized=False)
    search_roots = _uk_repeal_extent_search_roots(
        extracted_el=extracted_el,
        extracted_text=extracted_text,
        source_root=source_root,
    )
    if not search_roots:
        return _uk_flat_repeal_schedule_structural_repeal(
            effect=effect,
            extracted_text=extracted_text,
            target=target,
        )

    matches: list[_UKRepealTableStructuralMatch] = []
    mixed_structural_word_matches: list[_UKRepealTableMixedStructuralWordMatch] = []
    broad_container_matches: list[_UKRepealTableBroadContainerMatch] = []
    tables = _uk_repeal_extent_source_tables_for_roots(search_roots)
    if not tables:
        return _uk_flat_repeal_schedule_structural_repeal(
            effect=effect,
            extracted_text=extracted_text,
            target=target,
        )
    for table_index, (table, (enactment_idx, extent_idx)) in enumerate(tables):
        rows = _uk_table_rows_with_rowspans(table)
        last_enactment_cell = ""
        last_identity_cells: tuple[str, ...] = ()
        for row in rows[1:]:
            if len(row) >= max(enactment_idx, extent_idx) + 1:
                enactment_cell = row[enactment_idx]
                extent_cell = row[extent_idx]
                if enactment_cell:
                    last_enactment_cell = enactment_cell
                elif last_enactment_cell:
                    enactment_cell = last_enactment_cell
                identity_cells = tuple(
                    cell
                    for idx, cell in enumerate(row)
                    if idx != extent_idx and cell.strip()
                )
                if identity_cells:
                    last_identity_cells = identity_cells
                elif last_identity_cells:
                    identity_cells = last_identity_cells
            elif len(row) == 1 and last_enactment_cell:
                enactment_cell = last_enactment_cell
                extent_cell = row[0]
                identity_cells = last_identity_cells or (last_enactment_cell,)
            else:
                continue
            enactment_cell, enactment_match_basis = _uk_repeal_table_enactment_match_cell(
                row,
                enactment_idx=enactment_idx,
                extent_idx=extent_idx,
                effect=effect,
                identity_cells=identity_cells,
            )
            if not enactment_match_basis:
                continue
            for extent_clause in _uk_repeal_table_extent_clauses(extent_cell):
                if _uk_table_cell_explicitly_excepts_target(
                    extent_clause,
                    target=target,
                    affected_year=str(effect.affected_year or ""),
                ):
                    continue
                container_except_reason_code = ""
                source_mentions_target = _uk_table_cell_mentions_target(
                    extent_clause,
                    target=target,
                    affected_year=str(effect.affected_year or ""),
                )
                if not source_mentions_target:
                    if _uk_table_cell_mentions_target_via_container_except(
                        extent_clause,
                        target=target,
                        affected_year=str(effect.affected_year or ""),
                    ):
                        source_mentions_target = True
                        container_except_reason_code = (
                            "container_except_extent_row_feed_descendant_repeal"
                        )
                if not source_mentions_target and _UK_WORD_OR_WORDS_RE.search(
                    " ".join(extent_clause.split())
                ):
                    source_mentions_target = (
                        _uk_repeal_table_mixed_clause_explicitly_names_target_with_parent(
                            extent_clause,
                            target=target,
                            affected_year=str(effect.affected_year or ""),
                        )
                    )
                if not source_mentions_target:
                    broad_container_address = _uk_table_cell_mentions_target_ancestor_container_address(
                        extent_clause,
                        target=target,
                        affected_year=str(effect.affected_year or ""),
                    )
                    if (
                        _uk_repeal_table_clause_is_structural_repeal(extent_clause)
                        and broad_container_address is not None
                    ):
                        broad_container_matches.append(
                            _UKRepealTableBroadContainerMatch(
                                table_index=table_index,
                                row_text=" | ".join((enactment_cell, extent_clause)),
                                enactment_cell=enactment_cell,
                                extent_cell=extent_clause,
                                enactment_match_basis=enactment_match_basis,
                                broad_container_target=str(broad_container_address),
                                broad_container_address=broad_container_address,
                            )
                        )
                    continue
                if not _uk_repeal_table_clause_is_structural_repeal(extent_clause):
                    if (
                        source_supplies_repeal_action
                        and _uk_repeal_table_quoted_words_selector(extent_clause)[0]
                    ):
                        continue
                    norm_clause = " ".join(extent_clause.split()).lower()
                    if _UK_WORD_OR_WORDS_RE.search(norm_clause) and re.search(
                        r"\b(?:section|sections|schedule|schedules|paragraph|paragraphs|"
                        r"subsection|subsections|sub-?paragraph|sub-?paragraphs)\b",
                        norm_clause,
                    ):
                        mixed_word_selector = _uk_repeal_table_mixed_clause_word_selector(
                            extent_clause,
                            target=target,
                        )
                        if mixed_word_selector:
                            matches.append(
                                _UKRepealTableStructuralMatch(
                                    table_index=table_index,
                                    row_text=" | ".join((enactment_cell, extent_clause)),
                                    enactment_cell=enactment_cell,
                                    extent_cell=extent_clause,
                                    enactment_match_basis=enactment_match_basis,
                                    reason_code="mixed_structural_and_word_repeal_split",
                                    mixed_word_selector=mixed_word_selector,
                                )
                            )
                        elif _uk_repeal_table_mixed_clause_explicitly_names_structural_target(
                            extent_clause,
                            target=target,
                        ):
                            matches.append(
                                _UKRepealTableStructuralMatch(
                                    table_index=table_index,
                                    row_text=" | ".join((enactment_cell, extent_clause)),
                                    enactment_cell=enactment_cell,
                                    extent_cell=extent_clause,
                                    enactment_match_basis=enactment_match_basis,
                                    reason_code="mixed_structural_and_word_repeal_split_structural_target",
                                )
                            )
                        else:
                            mixed_structural_word_matches.append(
                                _UKRepealTableMixedStructuralWordMatch(
                                    table_index=table_index,
                                    row_text=" | ".join((enactment_cell, extent_clause)),
                                    enactment_cell=enactment_cell,
                                    extent_cell=extent_clause,
                                    enactment_match_basis=enactment_match_basis,
                                )
                            )
                    elif _uk_repeal_table_mixed_clause_carries_schedule_descendant_before_definition(
                        extent_clause,
                        target=target,
                    ):
                        matches.append(
                            _UKRepealTableStructuralMatch(
                                table_index=table_index,
                                row_text=" | ".join((enactment_cell, extent_clause)),
                                enactment_cell=enactment_cell,
                                extent_cell=extent_clause,
                                enactment_match_basis=enactment_match_basis,
                                reason_code=(
                                    "mixed_structural_and_definition_repeal_split_structural_target"
                                ),
                            )
                        )
                    continue
                nested_schedule_range_match = _uk_schedule_nested_paragraph_range_mentions_target(
                    _UK_QUOTED_TEXT_RE.sub("", " ".join(extent_clause.split()).lower()),
                    schedule=next(
                        (
                            label
                            for kind, label in target.path
                            if kind.lower() == "schedule"
                        ),
                        "",
                    ),
                    paragraph=next(
                        (
                            label
                            for kind, label in target.path
                            if kind.lower() == "paragraph"
                        ),
                        "",
                    ),
                    subparagraph=next(
                        (
                            label
                            for kind, label in target.path
                            if kind.lower() == "subparagraph"
                        ),
                        "",
                    ),
                )
                matches.append(
                    _UKRepealTableStructuralMatch(
                        table_index=table_index,
                        row_text=" | ".join((enactment_cell, extent_clause)),
                        enactment_cell=enactment_cell,
                        extent_cell=extent_clause,
                        enactment_match_basis=enactment_match_basis,
                        reason_code=container_except_reason_code
                        or (
                            "source_schedule_nested_paragraph_range"
                            if nested_schedule_range_match
                            else ""
                        )
                        or (
                            "source_repeal_schedule_structural_repeal"
                            if source_supplies_repeal_action
                            else ""
                        ),
                    )
                )

    if len(matches) != 1:
        if (
            source_supplies_repeal_action
            and not matches
            and not mixed_structural_word_matches
            and not broad_container_matches
        ):
            return _UKRepealTableStructuralRepeal(recognized=False)
        if not matches and len(mixed_structural_word_matches) == 1:
            mixed_match = mixed_structural_word_matches[0]
            return _UKRepealTableStructuralRepeal(
                recognized=True,
                reason_code="mixed_structural_and_word_repeal_requires_split",
                match_count=0,
                table_index=mixed_match.table_index,
                row_text=mixed_match.row_text,
                enactment_cell=mixed_match.enactment_cell,
                extent_cell=mixed_match.extent_cell,
                enactment_match_basis=mixed_match.enactment_match_basis,
            )
        if not matches and len(broad_container_matches) == 1:
            flat_repeal = _uk_flat_repeal_schedule_structural_repeal(
                effect=effect,
                extracted_text=extracted_text,
                target=target,
            )
            if flat_repeal.recognized:
                return flat_repeal
            broad_match = broad_container_matches[0]
            return _UKRepealTableStructuralRepeal(
                recognized=True,
                reason_code="broad_container_repeal_requires_grouped_feed_compilation",
                match_count=0,
                table_index=broad_match.table_index,
                row_text=broad_match.row_text,
                enactment_cell=broad_match.enactment_cell,
                extent_cell=broad_match.extent_cell,
                enactment_match_basis=broad_match.enactment_match_basis,
                broad_container_target=broad_match.broad_container_target,
                broad_container_address=broad_match.broad_container_address,
            )
        if not matches and not mixed_structural_word_matches and not broad_container_matches:
            flat_repeal = _uk_flat_repeal_schedule_structural_repeal(
                effect=effect,
                extracted_text=extracted_text,
                target=target,
            )
            if flat_repeal.recognized:
                return flat_repeal
        return _UKRepealTableStructuralRepeal(
            recognized=True,
            reason_code="no_unique_matching_repeal_table_structural_row",
            match_count=len(matches),
        )

    match = matches[0]
    return _UKRepealTableStructuralRepeal(
        recognized=True,
        rule_id=match.rule_id,
        reason_code=match.reason_code,
        match_count=1,
        table_index=match.table_index,
        row_text=match.row_text,
        enactment_cell=match.enactment_cell,
        extent_cell=match.extent_cell,
        enactment_match_basis=match.enactment_match_basis,
        mixed_word_selector=match.mixed_word_selector,
    )


def _uk_parenthetical_labels(text: str) -> list[str]:
    return [match.group(1).strip().lower() for match in re.finditer(r"\(\s*([^)]+?)\s*\)", text)]


def _uk_parenthetical_labels_contain_sequence(haystack: Sequence[str], needle: Sequence[str]) -> bool:
    if not needle:
        return True
    if len(needle) > len(haystack):
        return False
    for idx in range(0, len(haystack) - len(needle) + 1):
        if list(haystack[idx : idx + len(needle)]) == list(needle):
            return True
    return False


def _uk_parenthesized_label_in_simple_range(
    text: str,
    *,
    label: str,
    word_pattern: str,
) -> bool:
    wanted_label = re.sub(r"[^0-9a-z]", "", (label or "").lower())
    if not wanted_label:
        return False
    for match in re.finditer(
        rf"\b{word_pattern}\s*\(\s*(?P<start>\d+[a-z]?)\s*\)"
        rf"\s*(?:to|-|–|—)\s*\(\s*(?P<end>\d+[a-z]?)\s*\)",
        text or "",
        flags=re.I,
    ):
        start_label = match.group("start").lower()
        end_label = match.group("end").lower()
        if wanted_label in {start_label, end_label}:
            return True
        if not (wanted_label.isdigit() and start_label.isdigit() and end_label.isdigit()):
            continue
        wanted = int(wanted_label)
        start = int(start_label)
        end = int(end_label)
        if min(start, end) <= wanted <= max(start, end):
            return True
    return False


def _uk_parenthesized_label_in_bare_simple_range(text: str, *, label: str) -> bool:
    """Return true for source-owned bare ranges like `(3) to (5)`."""
    wanted_label = re.sub(r"[^0-9a-z]", "", (label or "").lower())
    if not wanted_label:
        return False
    for match in re.finditer(
        r"\(\s*(?P<start>\d+[a-z]?)\s*\)\s*(?:to|-|–|—)\s*"
        r"\(\s*(?P<end>\d+[a-z]?)\s*\)",
        text or "",
        flags=re.I,
    ):
        start_label = match.group("start").lower()
        end_label = match.group("end").lower()
        if wanted_label in {start_label, end_label}:
            return True
        if not (wanted_label.isdigit() and start_label.isdigit() and end_label.isdigit()):
            continue
        wanted = int(wanted_label)
        start = int(start_label)
        end = int(end_label)
        if min(start, end) <= wanted <= max(start, end):
            return True
    return False


def _uk_schedule_in_cell_text(text: str, schedule_pat: str) -> bool:
    is_numeric = schedule_pat.isdigit()
    wanted_num = int(schedule_pat) if is_numeric else None

    for m in _UK_SCHEDULE_WORD_RE.finditer(text):
        start_idx = m.end()
        next_boundary = len(text)
        bm = _UK_SCHEDULE_SEGMENT_BOUNDARY_RE.search(text[start_idx:])
        if bm:
            next_boundary = start_idx + bm.start()

        segment = text[start_idx:next_boundary]
        if _uk_schedule_label_re(schedule_pat).search(segment):
            return True
        before = text[max(0, m.start() - 48) : m.start()]
        ordinal_match = _UK_ORDINAL_SUFFIX_RE.search(before)
        if (
            is_numeric
            and ordinal_match is not None
            and _uk_ordinal_to_int(ordinal_match.group("ordinal")) == wanted_num
        ):
            return True

        if is_numeric and wanted_num is not None:
            for match in re.finditer(
                r"\b(?P<start>\d+)\s*(?:to|-|–|—)\s*(?P<end>\d+)\b",
                segment,
            ):
                start = int(match.group("start"))
                end = int(match.group("end"))
                low = min(start, end)
                high = max(start, end)
                if low <= wanted_num <= high:
                    return True
    return False


def _uk_cell_has_section_descendant_scope(
    text: str,
    *,
    section: str,
    descendant_labels: Sequence[str],
) -> bool:
    """Return true when descendant labels belong to the requested section."""
    scope_text = " ".join(text.split()).lower()
    scope_text = _UK_QUOTED_TEXT_STRIP_RE.sub("", scope_text)
    section_pat = re.escape(section.lower())
    wanted = [label.lower() for label in descendant_labels if label]
    if not wanted:
        return True
    if _uk_cell_has_reversed_section_descendant_scope(
        scope_text,
        section=section,
        descendant_labels=wanted,
    ):
        return True

    explicit_ref_re = _compile_explicit_section_descendant_ref(section_pat)
    for match in explicit_ref_re.finditer(scope_text):
        if _uk_parenthetical_labels_contain_sequence(
            _uk_parenthetical_labels(match.group(1)),
            wanted,
        ):
            return True

    for match in re.finditer(rf"\b{section_pat}\b", scope_text):
        start_idx = match.end()
        next_boundary = len(scope_text)
        boundary_matches = list(re.finditer(
            r"\b(?:section|sections|s|schedule|schedules|sch|schs|part|pt|chapter|ch|paragraph|paragraphs|para|paras)\.?\s+(?:\d+|[a-zA-Z]\b)",
            scope_text[start_idx:]
        ))
        for bm in boundary_matches:
            bm_text = bm.group(0)
            if any(w in bm_text for w in wanted):
                continue
            next_boundary = start_idx + bm.start()
            break

        segment = scope_text[start_idx:next_boundary]
        if len(wanted) == 1 and _uk_parenthesized_label_in_simple_range(
            segment,
            label=wanted[0],
            word_pattern=r"subsections?",
        ):
            return True
        if len(wanted) == 1 and _uk_parenthesized_label_in_bare_simple_range(
            segment,
            label=wanted[0],
        ):
            return True

        current_pos = 0
        matched_all = True
        for label in wanted:
            if label == "proviso":
                m = re.search(r"\bproviso\b", segment[current_pos:])
                if not m:
                    matched_all = False
                    break
                current_pos += m.end()
            else:
                pat = rf"(?:\(\s*{re.escape(label)}\s*\)|\b{re.escape(label)}\b)"
                m = re.search(pat, segment[current_pos:])
                if not m:
                    matched_all = False
                    break
                current_pos += m.end()
        if matched_all:
            return True

    return False


def _uk_cell_has_reversed_section_descendant_scope(
    scope_text: str,
    *,
    section: str,
    descendant_labels: Sequence[str],
) -> bool:
    """Match source-owned phrasing like `paragraph (c) of section 85B(2)`."""
    section_pat = re.escape(section.lower())
    wanted = [label.lower() for label in descendant_labels if label]
    subsection = wanted[0] if wanted else ""
    paragraph = wanted[1] if len(wanted) >= 2 else ""
    subparagraph = wanted[2] if len(wanted) >= 3 else ""
    if subsection:
        subsection_pat = re.escape(subsection)
        if paragraph:
            paragraph_pat = re.escape(paragraph)
            if re.search(
                rf"\b(?:paragraph|para)\.?\s*\(\s*{paragraph_pat}\s*\)\s+"
                rf"of\s+section\s+{section_pat}\s*\(\s*{subsection_pat}\s*\)",
                scope_text,
                flags=re.I,
            ):
                if not subparagraph:
                    return True
                subparagraph_pat = re.escape(subparagraph)
                return re.search(
                    rf"\b(?:sub-?paragraph|subpara)\.?\s*\(\s*{subparagraph_pat}\s*\)",
                    scope_text,
                    flags=re.I,
                ) is not None
            if re.search(
                rf"\b(?:paragraph|para)\.?\s*\(\s*{paragraph_pat}\s*\)\s+"
                rf"of\s+subsection\s*\(\s*{subsection_pat}\s*\)"
                rf"(?:(?!\bsection\b).){{0,120}}\bsection\s+{section_pat}\b",
                scope_text,
                flags=re.I,
            ):
                if not subparagraph:
                    return True
                subparagraph_pat = re.escape(subparagraph)
                return re.search(
                    rf"\b(?:sub-?paragraph|subpara)\.?\s*\(\s*{subparagraph_pat}\s*\)",
                    scope_text,
                    flags=re.I,
                ) is not None
        return re.search(
            rf"\bsubsection\s*\(\s*{subsection_pat}\s*\)\s+of\s+section\s+{section_pat}\b",
            scope_text,
            flags=re.I,
        ) is not None
    return False


@functools.lru_cache(maxsize=4096)
def _uk_container_label_mention_re(kind: str, label: str) -> re.Pattern[str]:
    """Return a compiled regex that matches mentions of a specific container label.

    The pattern is a bounded, label-specific detector (not a generic classifier),
    so it is compiled per label and cached.  It has no adjacent unbounded
    quantifiers and therefore no catastrophic-backtracking risk.
    """
    if kind == "section":
        prefix = r"(?:section|sections|s)\.?"
    elif kind == "schedule":
        prefix = r"(?:schedule|schedules|sch)\.?"
    else:
        return re.compile(r"(?!)", re.I)
    label_pat = re.escape(label.lower())
    return compile_classifier_regex(rf"\b{prefix}\s*{label_pat}\b", re.I, classifier_id="uk_legislation.table_sources.uk_container_label_mention_re", enable_prefilter=False)


def _uk_table_cell_extent_restricts_container_descendants(
    cell_text: str,
    container: LegalAddress,
) -> bool:
    """Return True when the extent cell narrows descendants of *container*.

    Used to reject a source-owned ancestor container when the extent clause is
    not a whole-container mention.  For example, ``Section 44(3) to (5)`` names
    section 44 but restricts its descendants, so it is not a broad whole-section
    repeal.  ``Schedule 12`` or ``Section 44`` alone are whole-container.
    """
    if not container.path:
        return False
    kind, label = container.path[-1]
    if kind not in {"section", "schedule"} or not label:
        return False
    scope_text = " ".join((cell_text or "").split()).lower()
    scope_text = _UK_QUOTED_TEXT_STRIP_RE.sub("", scope_text)
    mention_re = _uk_container_label_mention_re(kind, label)
    for m in mention_re.finditer(scope_text):
        tail = scope_text[m.end():]
        segment_end = len(tail)
        boundary = _UK_CONTAINER_BOUNDARY_RE.search(tail)
        if boundary:
            segment_end = boundary.start()
        connector_boundary = _UK_CONTAINER_CONNECTOR_BOUNDARY_RE.search(tail)
        if connector_boundary:
            segment_end = min(segment_end, connector_boundary.start())
        segment = tail[:segment_end]
        if _UK_CONTAINER_DESCENDANT_MARKER_RE.search(segment):
            return True
    return False


def _uk_table_cell_mentions_target_ancestor_container_address(
    cell_text: str,
    *,
    target: LegalAddress,
    affected_year: str,
) -> LegalAddress | None:
    """Return a typed source-owned ancestor when the feed target is a descendant.

    The returned address is an authority-bearing source witness.  Keeping it
    typed (rather than reducing it to ``str(LegalAddress)``) preserves the
    compartment root and duplicate-occurrence ordinals for the later lowering
    predicate.  The string wrapper below is retained only for diagnostics and
    legacy callers that need the display witness.
    """
    labels = {kind: label for kind, label in target.path}
    ancestor_candidates: list[LegalAddress] = []
    section = labels.get("section", "")
    subsection = labels.get("subsection", "")
    schedule = labels.get("schedule", "")
    paragraph = labels.get("paragraph", "")
    subparagraph = labels.get("subparagraph", "")
    if schedule and (paragraph or subparagraph):
        ancestor_candidates.append(
            dc_replace(
                target,
                path=(("schedule", schedule),),
                special=None,
                ordinals=tuple(
                    (index, ordinal)
                    for index, ordinal in target.ordinals
                    if index < 1
                ),
                root=target.root or UK_SUPPLEMENTS_ROOT,
            )
        )
    if section and (subsection or paragraph or subparagraph):
        ancestor_candidates.append(
            dc_replace(
                target,
                path=(("section", section),),
                special=None,
                ordinals=tuple(
                    (index, ordinal)
                    for index, ordinal in target.ordinals
                    if index < 1
                ),
            )
        )
    if section and subsection and (paragraph or subparagraph):
        ancestor_candidates.append(
            dc_replace(
                target,
                path=(("section", section), ("subsection", subsection)),
                special=None,
                ordinals=tuple(
                    (index, ordinal)
                    for index, ordinal in target.ordinals
                    if index < 2
                ),
            )
        )
    if not ancestor_candidates:
        return None

    scope_text = _UK_QUOTED_TEXT_STRIP_RE.sub(
        "",
        " ".join(cell_text.split()).lower(),
    )
    if _UK_PARAGRAPH_SCOPE_RE.search(scope_text):
        return None
    for ancestor in ancestor_candidates:
        if not _uk_table_cell_mentions_target(
            cell_text,
            target=ancestor,
            affected_year=affected_year,
        ):
            continue
        if _uk_table_cell_extent_restricts_container_descendants(
            cell_text,
            container=ancestor,
        ):
            continue
        return ancestor
    return None


def _uk_table_cell_mentions_target_ancestor_container(
    cell_text: str,
    *,
    target: LegalAddress,
    affected_year: str,
) -> str:
    """Return the display witness for a matched source-owned ancestor.

    Semantic lowering uses
    :func:`_uk_table_cell_mentions_target_ancestor_container_address`; this
    compatibility wrapper deliberately exposes only a diagnostic string.
    """
    address = _uk_table_cell_mentions_target_ancestor_container_address(
        cell_text,
        target=target,
        affected_year=affected_year,
    )
    return str(address) if address is not None else ""


def _uk_table_cell_mentions_target_via_container_except(
    cell_text: str,
    *,
    target: LegalAddress,
    affected_year: str,
) -> bool:
    """Match rows like `Schedule 12, except paragraphs 17 and 18` to child feed rows."""
    labels = {kind: label for kind, label in target.path}
    paragraph = labels.get("paragraph", "")
    body = _uk_schedule_paragraph_exception_body(
        cell_text,
        target=target,
        affected_year=affected_year,
    )
    wanted = _clean_num(paragraph)
    return bool(body and wanted) and not _uk_container_label_body_mentions_label(
        body,
        wanted,
    )


def _uk_table_cell_explicitly_excepts_target(
    cell_text: str,
    *,
    target: LegalAddress,
    affected_year: str,
) -> bool:
    labels = {kind: label for kind, label in target.path}
    paragraph = labels.get("paragraph", "")
    body = _uk_schedule_paragraph_exception_body(
        cell_text,
        target=target,
        affected_year=affected_year,
    )
    wanted = _clean_num(paragraph)
    return bool(body and wanted) and _uk_container_label_body_mentions_label(
        body,
        wanted,
    )


def _uk_schedule_paragraph_exception_body(
    cell_text: str,
    *,
    target: LegalAddress,
    affected_year: str,
) -> str:
    labels = {kind: label for kind, label in target.path}
    schedule = labels.get("schedule", "")
    paragraph = labels.get("paragraph", "")
    if not schedule or not paragraph:
        return ""
    scope_text = _UK_QUOTED_TEXT_RE.sub("", " ".join(cell_text.split()).lower())
    years = set(_UK_SHORT_TITLE_YEAR_RE.findall(scope_text))
    if years and affected_year and affected_year not in years:
        return ""
    if not _uk_schedule_in_cell_text(scope_text, re.escape(schedule.lower())):
        return ""
    exception_match = re.search(
        r"\bexcept\s+(?P<body>(?:paragraphs?|paras?\.?)\s+[^.;]+)",
        scope_text,
        flags=re.I,
    )
    return exception_match.group("body") if exception_match is not None else ""


def _uk_table_cell_mentions_target(
    cell_text: str,
    *,
    target: LegalAddress,
    affected_year: str,
    allow_foreign_year_table_reference: bool = False,
) -> bool:
    """Conservatively match an effect target against a source-table provision cell."""
    return _uk_table_cell_mentions_target_cached(
        cell_text,
        tuple(target.path),
        affected_year,
        allow_foreign_year_table_reference,
    )


def _uk_schedule_nested_paragraph_range_mentions_target(
    scope_text: str,
    *,
    schedule: str,
    paragraph: str,
    subparagraph: str,
) -> bool:
    """Match a nested schedule range such as ``paragraphs 65(4) to (8)``.

    Schedule repeal tables use ``paragraph N(x)`` to address a child of a
    schedule paragraph.  The ordinary schedule matcher deliberately requires
    the exact child label, which is correct for singular references but misses
    a source-owned nested range.  Admit only a range whose parent paragraph is
    the requested one, whose endpoint parent (when written) agrees, and whose
    child label is a numeric member of the closed range.  Alphanumeric ranges
    admit endpoints only, matching the existing section/subsection policy.

    The range is tied to the nearest preceding ``Schedule`` mention.  This
    prevents a range in a later schedule clause from satisfying a target in an
    earlier schedule when one table cell names several schedules.
    """
    wanted_schedule = _clean_num(schedule)
    wanted_parent = _clean_num(paragraph)
    wanted_child = _clean_num(subparagraph)
    if not wanted_schedule or not wanted_parent or not wanted_child:
        return False
    text = " ".join((scope_text or "").split()).lower()
    if not text:
        return False
    schedule_pat = re.escape(wanted_schedule)
    schedule_mentions = tuple(_UK_SCHEDULE_WORD_RE.finditer(text))
    if not schedule_mentions:
        return False
    for match in _UK_SCHEDULE_NESTED_PARAGRAPH_RANGE_RE.finditer(text):
        parent = _clean_num(match.group("parent"))
        end_parent = _clean_num(match.group("end_parent") or "")
        if parent != wanted_parent or (end_parent and end_parent != parent):
            continue
        preceding = tuple(
            schedule_match
            for schedule_match in schedule_mentions
            if schedule_match.start() < match.start()
        )
        if not preceding:
            continue
        nearest_schedule = preceding[-1]
        schedule_context = text[nearest_schedule.start() : match.end()]
        if not _uk_schedule_in_cell_text(schedule_context, schedule_pat):
            continue
        start = _clean_num(match.group("start"))
        end = _clean_num(match.group("end"))
        if not start or not end:
            continue
        if wanted_child in {start, end}:
            return True
        if not (wanted_child.isdigit() and start.isdigit() and end.isdigit()):
            continue
        wanted = int(wanted_child)
        if min(int(start), int(end)) <= wanted <= max(int(start), int(end)):
            return True
    return False


@functools.lru_cache(maxsize=262_144)
def _uk_table_cell_mentions_target_cached(
    cell_text: str,
    target_path: tuple[tuple[str, str], ...],
    affected_year: str,
    allow_foreign_year_table_reference: bool = False,
) -> bool:
    text = " ".join(cell_text.split()).lower()
    if not text:
        return False
    text = _uk_table_cell_target_scope_text(text)
    scope_text = _UK_QUOTED_TEXT_RE.sub("", text)
    labels = {kind: label for kind, label in target_path}
    section = labels.get("section", "")
    schedule = labels.get("schedule", "")
    paragraph = labels.get("paragraph", "")
    subsection = labels.get("subsection", "")
    subparagraph = labels.get("subparagraph", "")
    part = labels.get("part", "")
    chapter = labels.get("chapter", "")
    years = set(_UK_SHORT_TITLE_YEAR_RE.findall(scope_text))
    explicit_table_reference = (
        subsection.lower() == "table"
        and re.search(
            rf"\btable\s+in\s+section\s+{re.escape(section.lower())}\b",
            scope_text,
        )
        is not None
    )
    if (
        years
        and affected_year
        and affected_year not in years
        and not (
            explicit_table_reference
            and allow_foreign_year_table_reference
        )
    ):
        # A repeal-table extent such as ``the Table in section 98 ... Taxes
        # Act 1988`` may mention the year of the enactment whose entry is being
        # edited.  That exception is admitted only by the caller after the
        # same row's enactment cell has supplied an affecting-act witness;
        # direct callers retain the conservative foreign-year rejection.
        return False

    if part:
        return _uk_table_cell_mentions_container_label(
            scope_text,
            kind="part",
            label=part,
        )

    if chapter:
        return _uk_table_cell_mentions_container_label(
            scope_text,
            kind="chapter",
            label=chapter,
        )

    if section:
        section_pat = re.escape(section.lower())
        direct_section_match = re.search(
            rf"\b(?:section|sections|s)\.?\s*{section_pat}\b",
            scope_text,
        )
        section_range_match = _uk_section_label_in_simple_range(scope_text, section)
        section_list_match = _uk_section_label_in_simple_list(scope_text, section)
        listed_section_match = (
            _UK_SECTIONS_WORD_RE.search(scope_text) is not None
            and re.search(rf"\b{section_pat}\s*\(", scope_text) is not None
        )
        table_in_section_match = (
            subsection.lower() == "table"
            and re.search(
                rf"\btable\s+in\s+section\s+{section_pat}\b",
                scope_text,
            )
            is not None
        )
        if (
            not direct_section_match
            and not section_range_match
            and not section_list_match
            and not listed_section_match
            and not table_in_section_match
        ):
            return False
        if subsection and subsection.lower() == "table" and "table" not in text:
            return False
        descendant_labels = [
            label
            for label in (subsection, paragraph, subparagraph)
            if label and label.lower() != "table"
        ]
        if descendant_labels and not _uk_cell_has_section_descendant_scope(
            scope_text,
            section=section,
            descendant_labels=descendant_labels,
        ):
            return False
        return True

    if schedule:
        schedule_pat = re.escape(schedule.lower())
        if not _uk_schedule_in_cell_text(scope_text, schedule_pat):
            return False
        if paragraph:
            paragraph_pat = re.escape(paragraph.lower())
            if not (
                re.search(rf"\b(?:paragraph|paragraphs|para)\.?\s*{paragraph_pat}\b", text)
                or _uk_container_label_in_simple_list(
                    text,
                    label=paragraph,
                    word_pattern=r"paragraphs?|paras?\.?",
                )
            ):
                return False
        if subparagraph:
            if not (
                f"({subparagraph.lower()})" in text
                or _uk_container_label_in_simple_list(
                    text,
                    label=subparagraph,
                    word_pattern=r"sub-?paragraphs?",
                )
                or _uk_schedule_nested_paragraph_range_mentions_target(
                    scope_text,
                    schedule=schedule,
                    paragraph=paragraph,
                    subparagraph=subparagraph,
                )
            ):
                return False
        return True

    return False


def _uk_table_cell_target_scope_text(text: str) -> str:
    """Drop descriptive target qualifiers without dropping address labels.

    Repeal schedules sometimes qualify an explicit target with a parenthetical
    such as `(as it has effect by virtue of section 196 of the Finance Act
    1994)`. That qualifier is source context for the named target, not an
    alternate target and not affected-Act identity. Preserve short address
    parentheticals like `(7)(a)`. Singular reference selectors after the target
    are likewise payload/preimage text, not target scope.
    """
    text = _UK_TABLE_TARGET_CONTEXT_PAREN_RE.sub("", text)
    return _UK_TABLE_TARGET_REFERENCE_TAIL_RE.sub(
        "the reference to",
        text,
    )


def _uk_table_cell_mentions_container_label(
    text: str,
    *,
    kind: str,
    label: str,
) -> bool:
    """Match a source-owned table extent against a body container target."""

    wanted = _clean_num(label)
    if not wanted:
        return False
    if kind == "part":
        word_pattern = r"(?:parts?|pts?\.?)"
    elif kind == "chapter":
        word_pattern = r"(?:chapters?|chs?\.?)"
    else:
        return False

    for match in re.finditer(
        rf"\b{word_pattern}\s+(?P<body>[^.;]+)",
        text or "",
        flags=re.I,
    ):
        body = match.group("body")
        if _uk_container_label_body_mentions_label(body, wanted):
            return True
    return False


def _uk_container_label_body_mentions_label(body: str, wanted: str) -> bool:
    tokens = [
        _clean_num(match.group(0))
        for match in re.finditer(r"\b(?:[0-9]+[a-z]?|[ivxlcdm]+)\b", body, re.I)
    ]
    if wanted in tokens:
        return True
    if not wanted.isdigit():
        return False
    wanted_int = int(wanted)
    for match in re.finditer(
        r"\b(?P<start>[0-9]+|[ivxlcdm]+)\s*(?:to|-|–|—)\s*(?P<end>[0-9]+|[ivxlcdm]+)\b",
        body or "",
        flags=re.I,
    ):
        start = _clean_num(match.group("start"))
        end = _clean_num(match.group("end"))
        if not start.isdigit() or not end.isdigit():
            continue
        low = min(int(start), int(end))
        high = max(int(start), int(end))
        if low <= wanted_int <= high:
            return True
    return False


def _uk_section_label_in_simple_range(text: str, label: str) -> bool:
    """Return true when a section label is owned by a simple source range."""

    wanted_label = _UK_SECTION_LABEL_CLEAN_RE.sub("", (label or "").lower())
    if not wanted_label:
        return False
    for match in _UK_SECTION_SIMPLE_RANGE_RE.finditer(text or ""):
        start_label = match.group("start").lower()
        end_label = match.group("end").lower()
        if wanted_label in {start_label, end_label}:
            return True
        start_match = _UK_SECTION_SIMPLE_LABEL_RE.fullmatch(start_label)
        end_match = _UK_SECTION_SIMPLE_LABEL_RE.fullmatch(end_label)
        if wanted_label.isdigit() and start_match is not None and end_match is not None:
            wanted = int(wanted_label)
            start = int(start_match.group("num"))
            end = int(end_match.group("num"))
        elif (
            not wanted_label.isdigit()
            or not start_label.isdigit()
            or not end_label.isdigit()
        ):
            continue
        else:
            wanted = int(wanted_label)
            start = int(start_label)
            end = int(end_label)
        low = min(start, end)
        high = max(start, end)
        if low <= wanted <= high:
            return True
    return False


def _uk_section_label_in_simple_list(text: str, label: str) -> bool:
    """Return true when a numeric section label is listed in `sections 153 and 154`."""

    if not _UK_DIGITS_RE.fullmatch(label or ""):
        return False
    wanted = label.strip()
    for match in _UK_SECTION_SIMPLE_LIST_RE.finditer(text or ""):
        labels = _UK_DIGITS_RE.findall(match.group("body"))
        if wanted in labels:
            return True
    return False


def _uk_container_label_in_simple_list(
    text: str,
    *,
    label: str,
    word_pattern: str,
) -> bool:
    """Return true when a label is listed in a same-kind table extent phrase."""
    wanted = _clean_num(label)
    if not wanted:
        return False
    for match in re.finditer(
        rf"\b(?:{word_pattern})\s+(?P<body>[^.;]+)",
        text or "",
        flags=re.I,
    ):
        if _uk_container_label_body_mentions_label(match.group("body"), wanted):
            return True
    return False


def _uk_table_is_column_1_2_source_table(table: ET._Element) -> bool:
    rows = _uk_table_rows_with_rowspans(table)
    for row in rows[:3]:
        header = " ".join(row).lower()
        if "column 1" in header and "column 2" in header:
            return True
    return False


def _uk_table_rows_with_rowspans(table: ET._Element) -> list[list[str]]:
    cached = _UK_TABLE_ROWSPAN_ROWS_CACHE.get(table)
    if cached is not None:
        return [list(row) for row in cached]
    rows: list[list[str]] = []
    rowspans: dict[int, tuple[int, str]] = {}
    for row in table.iter():
        if _tag(row).lower() != "tr":
            continue
        cells: list[str] = []
        col_idx = 0
        explicit_cells = [child for child in row if _tag(child).lower() in {"td", "th", "entry"}]
        for cell in explicit_cells:
            while col_idx in rowspans:
                remaining, carried_text = rowspans[col_idx]
                cells.append(carried_text)
                if remaining <= 1:
                    del rowspans[col_idx]
                else:
                    rowspans[col_idx] = (remaining - 1, carried_text)
                col_idx += 1
            cell_text = " ".join(_text_content(cell).split())
            cells.append(cell_text)
            try:
                span = int(cell.get("rowspan") or cell.get("morerows") or "1")
            except ValueError:
                span = 1
            if _tag(cell).lower() == "entry" and cell.get("morerows"):
                span += 1
            if span > 1:
                rowspans[col_idx] = (span - 1, cell_text)
            col_idx += 1
        while col_idx in rowspans:
            remaining, carried_text = rowspans[col_idx]
            cells.append(carried_text)
            if remaining <= 1:
                del rowspans[col_idx]
            else:
                rowspans[col_idx] = (remaining - 1, carried_text)
            col_idx += 1
        if any(cells):
            rows.append(cells)
    _UK_TABLE_ROWSPAN_ROWS_CACHE[table] = tuple(tuple(row) for row in rows)
    return rows


_UK_SCHEDULE_TERMINOLOGY_NOTE_RE = compile_classifier_regex(
    r"\s*\(to\s+be\s+substituted\s+in\s+the\s+appropriate\s+place\s+"
    r"in\s+the\s+schedule\)\s*$",
    flags=re.I,
    classifier_id="uk.table_sources.schedule_terminology_note",
    enable_prefilter=False,
)


@dataclass(frozen=True)
class _UKScheduleTerminologyTableMatch:
    table_index: int
    original: str
    replacement: str
    row_text: str
    reason_code: str = ""
    target: LegalAddress | None = None


def _uk_schedule_terminology_expression(
    text: str,
    *,
    replacement: bool,
) -> str:
    """Normalize one quoted expression from an owned terminology-table row.

    The Schedule 2 table carries a second layer of quotes for the Schedule 1
    alternatives.  The enacted IR preserves spaces inside those nested quotes;
    retaining that source punctuation makes the selector exact while the text
    patch matcher still allows only its existing whitespace flexibility.
    """

    normalized = " ".join((text or "").split()).strip()
    if replacement:
        normalized = _UK_SCHEDULE_TERMINOLOGY_NOTE_RE.sub("", normalized).strip()
    normalized = _strip_outer_uk_quotes(normalized)
    if "“" in normalized or "”" in normalized or "‘" in normalized or "’" in normalized:
        normalized = re.sub(r"([“‘])\s*", r"\1 ", normalized)
        normalized = re.sub(r"\s*([”’])", r" \1", normalized)
    return " ".join(normalized.split()).strip()


def _uk_schedule_terminology_definition_term(expression: str) -> str:
    """Return the first source-quoted definition term in a table expression.

    The Schedule 1 terminology row carries several alternatives inside one
    outer quote.  Its first nested quote is the stable ``definition_term``
    discriminator already carried by the schedule-entry IR.  This helper is
    intentionally limited to the source-table recognizer: it never scans live
    legal text or supplies a replay fallback when the source row is absent.
    """

    match = _UK_QUOTED_TEXT_RE.search(expression)
    if match is None:
        return ""
    return " ".join(_strip_outer_uk_quotes(match.group(0)).split()).strip()


def _uk_table_driven_schedule_terminology_word_substitution(
    *,
    effect: UKEffectRecord,
    source_root: ET._Element | None,
    target: LegalAddress,
) -> _UKTableDrivenWordSubstitution:
    """Resolve a Schedule ``Existing/Substituted expression`` table row.

    This recognizer is deliberately source-owned: the table header must name
    both expression columns and cite the affected enactment, the provision cell
    must uniquely match the typed feed target, and a heading target may only
    select the row explicitly marked ``(heading)``.  The parenthetical
    ``appropriate place`` note is never used to infer a placement; it is only
    removed from the replacement cell after the exact row is proved.
    """

    effect_type = " ".join(str(effect.effect_type or "").lower().split())
    if "substitut" not in effect_type or "word" not in effect_type:
        return _UKTableDrivenWordSubstitution(recognized=False)
    if source_root is None:
        return _UKTableDrivenWordSubstitution(recognized=False)

    affected_year = str(effect.affected_year or "").strip()
    affected_number = str(effect.affected_number or "").strip()
    target_is_heading = target.special is FacetKind.HEADING
    matches: list[_UKScheduleTerminologyTableMatch] = []
    table_index = 0
    for table in source_root.iter():
        if _tag(table).lower() != "table":
            continue
        rows = _uk_table_rows_with_rowspans(table)
        header = ""
        for row in rows[:3]:
            candidate = " ".join(row).lower()
            if "existing expression" in candidate and "substituted expression" in candidate:
                header = candidate
                break
        if not header:
            table_index += 1
            continue
        if affected_year and affected_year not in header:
            table_index += 1
            continue
        if affected_number and _uk_short_ukpga_citation_number_re(affected_number).search(header) is None:
            table_index += 1
            continue

        for row in rows:
            if len(row) < 3:
                continue
            provision_cell = row[0]
            if not _uk_table_cell_mentions_target(
                provision_cell,
                target=target,
                affected_year=affected_year,
            ):
                continue
            row_is_heading = re.search(r"\(\s*heading\s*\)", provision_cell, flags=re.I) is not None
            if row_is_heading != target_is_heading:
                continue
            original = _uk_schedule_terminology_expression(row[1], replacement=False)
            replacement = _uk_schedule_terminology_expression(row[2], replacement=True)
            refined_target: LegalAddress | None = None
            if (
                target.special is None
                and len(target.path) == 1
                and str(target.path[0][0]).lower() == "schedule"
                and re.search(r"\bdefinitions?\b", provision_cell, flags=re.I)
            ):
                definition_term = _uk_schedule_terminology_definition_term(original)
                if definition_term:
                    refined_target = dc_replace(
                        target,
                        path=target.path + (("schedule_entry", definition_term),),
                        special=None,
                    )
            matches.append(
                _UKScheduleTerminologyTableMatch(
                    table_index=table_index,
                    original=original,
                    replacement=replacement,
                    row_text=" | ".join(row[:3]),
                    reason_code=(
                        "unique_schedule_terminology_table_row_match"
                        if original and replacement
                        else "missing_expression_cell"
                    ),
                    target=refined_target,
                )
            )
        table_index += 1

    if not matches:
        return _UKTableDrivenWordSubstitution(recognized=False)
    if len(matches) != 1:
        return _UKTableDrivenWordSubstitution(
            recognized=True,
            replacement=matches[0].replacement,
            reason_code="no_unique_matching_table_row",
            match_count=len(matches),
            table_index=matches[0].table_index,
            row_text=matches[0].row_text,
            rule_id=_UK_SCHEDULE_TERMINOLOGY_TABLE_WORD_SUBSTITUTION_RULE_ID,
        )

    match = matches[0]
    return _UKTableDrivenWordSubstitution(
        recognized=True,
        original=match.original or None,
        replacement=match.replacement or None,
        reason_code=match.reason_code,
        match_count=1,
        table_index=match.table_index,
        row_text=match.row_text,
        rule_id=_UK_SCHEDULE_TERMINOLOGY_TABLE_WORD_SUBSTITUTION_RULE_ID,
        target=match.target,
    )


def _uk_table_is_fee_table(table: ET._Element) -> bool:
    rows = _uk_table_rows_with_rowspans(table)
    for row in rows[:3]:
        header = " ".join(row).lower()
        if "enactment specifying fees" in header or "fee payable" in header:
            return True
    return False


# ---------------------------------------------------------------------------
# §1.11 Hot-path: fee-table row index, built once per source_root
#
# Profiling ukpga/1970/9 identified _uk_table_driven_fee_target_
# refinements (2393 calls) and _uk_table_driven_fee_substitution (1033 calls)
# each walking source_root.iter() and calling _uk_table_rows_with_rowspans for
# every fee table, per effect row — 132,140 total invocations producing 99M+
# str.split + str.lower calls.  The same source_root is shared across all
# effects from the same affecting act (see extraction_cache in
# uk_amendment_replay.compile_ops_for_statute).
#
# Fix: build the fee-table index once per source_root, cache it with a
# WeakKeyDictionary so it is released when source_root is GC'd.  The cache is
# bounded per source_root (not process-global) and invalidated automatically.
# ---------------------------------------------------------------------------


class _UKFeeTableIndexRow(NamedTuple):
    """One row from a fee table with precomputed normalized fields."""
    cells: tuple[str, ...]
    col0: str
    col1: str
    col1_lower: str
    col2: str
    col3: str  # empty string if row has < 4 columns
    col4: str  # empty string if row has < 5 columns


@dataclass(frozen=True)
class _UKFeeTableIndexEntry:
    """Pre-built index for one fee table element."""
    table_index: int
    rows: tuple[_UKFeeTableIndexRow, ...]


@dataclass(frozen=True, slots=True)
class _UKFeeTargetRefinementKey:
    """Exact typed inputs for a root-local fee-target refinement result."""

    target: LegalAddress
    affected_year: str


# Process-level cache: source_root → list[_UKFeeTableIndexEntry]
# lxml _Element objects do not support weak references; use _RootScopedCache
# so eviction is O(keys-for-this-root) via evict_source_root_caches() (§2.7).
_UK_FEE_TABLE_INDEX_CACHE: _RootScopedCache = _RootScopedCache()
# Root-local pure-result cache for the refinement scan below.  The value is a
# detached tuple of typed addresses; the root is only the eviction key.  Do
# not move this to a process-wide string cache: the same target/year can have
# different table evidence in different source roots.
_UK_FEE_TARGET_REFINEMENT_CACHE: _RootScopedCache = _RootScopedCache()


def _uk_build_fee_table_index(
    source_root: ET._Element,
) -> tuple[_UKFeeTableIndexEntry, ...]:
    """Walk source_root once, build the fee-table row index, and cache it."""
    entries: list[_UKFeeTableIndexEntry] = []
    table_index = 0
    for el in source_root.iter():
        tag = el.tag
        # iter() yields comment/PI nodes whose tag is a callable, not a str.
        if not isinstance(tag, str):
            continue
        if tag.split("}")[-1].lower() != "table":
            continue
        raw_rows = _uk_table_rows_with_rowspans(el)
        # Check if this is a fee table (same logic as _uk_table_is_fee_table)
        is_fee = False
        for row in raw_rows[:3]:
            header = " ".join(row).lower()
            if "enactment specifying fees" in header or "fee payable" in header:
                is_fee = True
                break
        if not is_fee:
            continue
        # Build pre-normalized row records
        index_rows: list[_UKFeeTableIndexRow] = []
        for row in raw_rows:
            col0 = row[0].strip() if len(row) > 0 else ""
            col1 = row[1].strip() if len(row) > 1 else ""
            col2 = row[2].strip() if len(row) > 2 else ""
            col3 = row[3].strip() if len(row) > 3 else ""
            col4 = row[4].strip() if len(row) > 4 else ""
            index_rows.append(
                _UKFeeTableIndexRow(
                    cells=tuple(row),
                    col0=col0,
                    col1=col1,
                    col1_lower=col1.lower(),
                    col2=col2,
                    col3=col3,
                    col4=col4,
                )
            )
        entries.append(
            _UKFeeTableIndexEntry(
                table_index=table_index,
                rows=tuple(index_rows),
            )
        )
        table_index += 1
    result = tuple(entries)
    _UK_FEE_TABLE_INDEX_CACHE[source_root] = result
    return result


def _uk_get_fee_table_index(
    source_root: ET._Element,
) -> tuple[_UKFeeTableIndexEntry, ...]:
    """Return the fee-table index for source_root, building it on first call."""
    cached = _UK_FEE_TABLE_INDEX_CACHE.get(source_root)
    if cached is not None:
        return cached
    return _uk_build_fee_table_index(source_root)


# Fee-table column keyword set (used in both fee functions)
_UK_FEE_TABLE_PROVISION_KEYWORDS: tuple[str, ...] = (
    "section", "schedule", "s.", "sch.", "para"
)


def _uk_table_driven_fee_substitution(
    *,
    effect: UKEffectRecord,
    extracted_text: str | None,
    source_root: ET._Element | None,
    target: LegalAddress,
) -> _UKTableDrivenWordSubstitution:
    if source_root is None:
        affecting_title = (effect.affecting_title or "").lower()
        if "fee" in affecting_title or "fees" in affecting_title:
            return _UKTableDrivenWordSubstitution(
                recognized=True,
                reason_code="source_root_unavailable",
            )
        return _UKTableDrivenWordSubstitution(recognized=False)

    fee_tables = _uk_get_fee_table_index(source_root)
    if not fee_tables:
        return _UKTableDrivenWordSubstitution(recognized=False)

    affected_year = str(effect.affected_year or "")
    matches: list[_UKTableDrivenFeeSubstitutionMatch] = []

    for entry in fee_tables:
        current_chapter = ""
        current_act_title = ""
        current_provision = ""

        for irow in entry.rows:
            if len(irow.cells) < 3:
                continue

            col0 = irow.col0
            col1 = irow.col1
            col2 = irow.col2
            col1_lower = irow.col1_lower

            if col0:
                current_chapter = col0
                if not any(x in col1_lower for x in _UK_FEE_TABLE_PROVISION_KEYWORDS):
                    current_act_title = col1
                    current_provision = ""
                    continue

            if col1:
                if any(x in col1_lower for x in _UK_FEE_TABLE_PROVISION_KEYWORDS):
                    current_provision = col1

            if not current_provision:
                continue

            if affected_year and affected_year not in current_chapter and affected_year not in current_act_title:
                continue

            combined_cell = f"{current_provision} {col2}"
            if _uk_table_cell_mentions_target(
                combined_cell,
                target=target,
                affected_year=affected_year,
            ):
                new_fee = irow.col3
                old_fee = irow.col4
                original = f"TEXT_FEE_SUM_{old_fee}" if old_fee else "TEXT_FEE_SUM_ANY"
                if new_fee:
                    matches.append(
                        _UKTableDrivenFeeSubstitutionMatch(
                            table_index=entry.table_index,
                            original=original,
                            replacement=new_fee,
                            row_text=" | ".join(irow.cells[:4]),
                        )
                    )

    if len(matches) == 0:
        return _UKTableDrivenWordSubstitution(recognized=False)

    if len(matches) > 1:
        return _UKTableDrivenWordSubstitution(
            recognized=True,
            replacement=matches[0].replacement,
            reason_code="no_unique_matching_table_row",
            match_count=len(matches),
        )

    match = matches[0]
    return _UKTableDrivenWordSubstitution(
        recognized=True,
        original=match.original,
        replacement=match.replacement,
        reason_code="",
        match_count=1,
        table_index=match.table_index,
        row_text=match.row_text,
    )


# Compiled at module scope per \u00a71.11.  Site #6 (census): three-segment
# unbounded .*? between column 1/column 2/substitute anchors with quote-char
# alternation.  Lazy but unbounded .*? can still explode when no closing quote
# exists \u2014 bound each segment to .{0,400}? and replace inner .*? captures with
# [^\u201c\u201d"']{0,400}? (character-class terminator eliminates backtracking).
# Fast-guard: "column 1", "column 2", "substitute" must all appear in text.
_COLUMN_1_2_SUBSTITUTION_RE = compile_classifier_regex(
    r"\bprovisions?\s+listed\s+in\s+column\s+1\b.{0,400}?"
    r"\bfor\s+the\s+words\s+in\s+the\s+corresponding\s+entry\s+in\s+column\s+2\b"
    r".{0,400}?"
    r"\bsubstitute\s+"
    r"(?:\u201c(?P<curly>[^\u201d]{0,400}?)\u201d"
    r"|\"(?P<double>[^\"]{0,400}?)\""
    r"|'(?P<single>[^']{0,400}?)')",
    re.I,
    classifier_id="uk_legislation.table_sources.column_1_2_substitution_re",
    enable_prefilter=True,
)


def _uk_table_driven_corresponding_entry_word_substitution(
    *,
    effect: UKEffectRecord,
    extracted_text: str | None,
    source_root: ET._Element | None,
    target: LegalAddress,
) -> _UKTableDrivenWordSubstitution:
    """Resolve "column 1 provision / corresponding column 2 words" source tables."""
    text = " ".join((extracted_text or "").split())
    # Fast-guards before the regex (\u00a71.11) \u2014 all three keywords required.
    text_lower = text.lower()
    if "column 1" not in text_lower or "column 2" not in text_lower or "substitute" not in text_lower:
        return _UKTableDrivenWordSubstitution(recognized=False)
    replacement_match = _COLUMN_1_2_SUBSTITUTION_RE.search(text)
    if not replacement_match:
        return _UKTableDrivenWordSubstitution(recognized=False)
    if source_root is None:
        return _UKTableDrivenWordSubstitution(
            recognized=True,
            reason_code="source_root_unavailable",
        )

    replacement = next(
        group.strip()
        for group in (
            replacement_match.group("curly"),
            replacement_match.group("double"),
            replacement_match.group("single"),
        )
        if group is not None
    )
    matches: list[_UKTableDrivenCorrespondingEntryMatch] = []
    tables = [
        el
        for el in source_root.iter()
        if _tag(el).lower() == "table" and _uk_table_is_column_1_2_source_table(el)
    ]
    for table_index, table in enumerate(tables):
        for row in _uk_table_rows_with_rowspans(table):
            if len(row) < 2:
                continue
            provision_cell = row[0]
            words_cell = row[1]
            if not _uk_table_cell_mentions_target(
                provision_cell,
                target=target,
                affected_year=str(effect.affected_year or ""),
            ):
                continue
            old_words = _strip_outer_uk_quotes(words_cell)
            if not old_words:
                continue
            matches.append(
                _UKTableDrivenCorrespondingEntryMatch(
                    table_index=table_index,
                    original=old_words,
                    row_text=" | ".join(row[:2]),
                )
            )

    if len(matches) != 1:
        return _UKTableDrivenWordSubstitution(
            recognized=True,
            replacement=replacement,
            reason_code="no_unique_matching_table_row",
            match_count=len(matches),
        )

    match = matches[0]
    return _UKTableDrivenWordSubstitution(
        recognized=True,
        original=match.original,
        replacement=replacement,
        reason_code="",
        match_count=1,
        table_index=match.table_index,
        row_text=match.row_text,
    )


def lower_uk_table_driven_corresponding_entry_word_substitution(
    *,
    effect: UKEffectRecord,
    curr_action: str | None,
    content_ir: dict[str, Any] | None,
    fragment_subs: list[dict[str, str]] | None,
    op_text_match: str | None,
    op_text_replacement: str | None,
    target: LegalAddress,
    target_ref: str,
    extracted_el: ET._Element | None,
    source_root: ET._Element | None,
    extracted_text: str | None,
    lowering_rejections_out: list[dict[str, Any]] | None,
) -> UKTableWordSubstitutionLowering:
    substitution = _uk_table_driven_schedule_terminology_word_substitution(
        effect=effect,
        source_root=source_root,
        target=target,
    )
    if not substitution.recognized:
        substitution = _uk_table_driven_corresponding_entry_word_substitution(
            effect=effect,
            extracted_text=extracted_text,
            source_root=source_root,
            target=target,
        )
    if not substitution.recognized:
        substitution = _uk_table_driven_fee_substitution(
            effect=effect,
            extracted_text=extracted_text,
            source_root=source_root,
            target=target,
        )
    if not substitution.recognized:
        return UKTableWordSubstitutionLowering(
            recognized=False,
            skip_effect=False,
            curr_action=curr_action,
            content_ir=content_ir,
            fragment_subs=fragment_subs,
            op_text_match=op_text_match,
            op_text_replacement=op_text_replacement,
        )

    if substitution.original and substitution.replacement is not None:
        fragment = {
            "original": substitution.original,
            "replacement": substitution.replacement,
            "rule_id": substitution.rule_id,
        }
        _append_uk_effect_lowering_observation(
            lowering_rejections_out,
            rule_id=substitution.rule_id,
            family="source_table_elaboration",
            reason_code=(
                substitution.reason_code
                or "unique_column_1_target_column_2_words_match"
            ),
            reason=(
                "UK table-driven word substitution resolved by matching "
                "the affected provision to a unique source table row"
            ),
            effect=effect,
            extracted_el=extracted_el,
            extracted_text=extracted_text,
            detail={
                "target_ref": target_ref,
                "target": legal_address_identity_token(target),
                "target_after_refinement": (
                    legal_address_identity_token(substitution.target)
                    if substitution.target is not None
                    else legal_address_identity_token(target)
                ),
                "table_index": substitution.table_index,
                "row_text": substitution.row_text,
                "original": substitution.original,
                "replacement": substitution.replacement,
            },
        )
        if substitution.target is not None:
            definition_term = substitution.target.path[-1][1]
            _append_uk_effect_lowering_observation(
                lowering_rejections_out,
                rule_id=_UK_SCHEDULE_TERMINOLOGY_DEFINITION_TARGET_REFINED_RULE_ID,
                family="target_resolution_recovery",
                reason_code="unique_source_marked_definition_term_target",
                reason=(
                    "The source-marked Schedule 1 definitions row carries one "
                    "nested definition term, so the terminology patch is scoped "
                    "to that typed schedule_entry rather than the broad schedule."
                ),
                effect=effect,
                extracted_el=extracted_el,
                extracted_text=extracted_text,
                detail={
                    "target_ref": target_ref,
                    "source_target": legal_address_identity_token(target),
                    "refined_target": legal_address_identity_token(substitution.target),
                    "definition_term": definition_term,
                    "table_index": substitution.table_index,
                    "row_text": substitution.row_text,
                    "strict_disposition": "record",
                    "quirks_disposition": QuirksDisposition.APPLY,
                },
            )
        return UKTableWordSubstitutionLowering(
            recognized=True,
            skip_effect=False,
            curr_action="text_replace",
            content_ir=None,
            fragment_subs=[fragment],
            op_text_match=substitution.original,
            op_text_replacement=substitution.replacement,
            target=substitution.target,
        )

    _append_uk_effect_lowering_rejection(
        lowering_rejections_out,
        rule_id=f"{substitution.rule_id}_unresolved",
        family="source_table_elaboration",
        reason_code=substitution.reason_code,
        reason=(
            "UK table-driven word substitution could not be "
            "resolved to a unique source table row"
        ),
        effect=effect,
        extracted_el=extracted_el,
        extracted_text=extracted_text,
        detail={
            "target_ref": target_ref,
            "target": legal_address_identity_token(target),
            "match_count": substitution.match_count,
            "replacement": substitution.replacement or "",
        },
    )
    return UKTableWordSubstitutionLowering(
        recognized=True,
        skip_effect=True,
        curr_action=None,
        content_ir=content_ir,
        fragment_subs=fragment_subs,
        op_text_match=op_text_match,
        op_text_replacement=op_text_replacement,
    )


def _uk_table_driven_fee_target_refinements(
    *,
    effect: UKEffectRecord,
    source_root: ET._Element | None,
    target: LegalAddress,
) -> list[LegalAddress]:
    """Identify if a generic target provision matches multiple refined child targets in a fee table."""
    if source_root is None:
        return []

    # Refinement is defined only for a generic subsection (to a paragraph)
    # or a generic paragraph (to a subparagraph).  Section-level targets and
    # already-deep targets can never produce an admitted refinement, so avoid
    # touching the fee-table index for those shapes.  This is a typed-address
    # prefilter; it does not broaden or authorize any target.
    labels = {kind: lbl for kind, lbl in target.path}
    refinable_subsection = "subsection" in labels and "paragraph" not in labels
    refinable_paragraph = "paragraph" in labels and "subparagraph" not in labels
    if not (refinable_subsection or refinable_paragraph):
        return []

    fee_tables = _uk_get_fee_table_index(source_root)
    if not fee_tables:
        return []

    affected_year = str(effect.affected_year or "")
    cache: dict[
        _UKFeeTargetRefinementKey,
        tuple[LegalAddress, ...],
    ] | None = _UK_FEE_TARGET_REFINEMENT_CACHE.get(source_root)
    if cache is None:
        cache = {}
        _UK_FEE_TARGET_REFINEMENT_CACHE[source_root] = cache
    cache_key = _UKFeeTargetRefinementKey(
        target=target,
        affected_year=affected_year,
    )
    cached = cache.get(cache_key)
    if cached is not None:
        return list(cached)

    refined_targets = []

    for entry in fee_tables:
        current_chapter = ""
        current_act_title = ""
        current_provision = ""

        for irow in entry.rows:
            if len(irow.cells) < 3:
                continue

            col0 = irow.col0
            col1 = irow.col1
            col2 = irow.col2
            col1_lower = irow.col1_lower

            if col0:
                current_chapter = col0
                if not any(x in col1_lower for x in _UK_FEE_TABLE_PROVISION_KEYWORDS):
                    current_act_title = col1
                    current_provision = ""
                    continue

            if col1:
                if any(x in col1_lower for x in _UK_FEE_TABLE_PROVISION_KEYWORDS):
                    current_provision = col1

            if not current_provision:
                continue

            if affected_year and affected_year not in current_chapter and affected_year not in current_act_title:
                continue

            combined_cell = f"{current_provision} {col2}"
            if _uk_table_cell_mentions_target(
                combined_cell,
                target=target,
                affected_year=affected_year,
            ):
                if "subsection" in labels and "paragraph" not in labels:
                    match = re.match(r"^\s*(\([a-z0-9]+\)|[a-z0-9]+)\b", col2, re.I)
                    if match:
                        child_label = match.group(1).strip("()").lower()
                        if child_label in {"i", "ii", "iii", "iv", "v", "vi", "vii", "viii", "ix", "x", "a", "b", "c", "d", "e", "f", "g"}:
                            refined = dc_replace(
                                target,
                                path=target.path + (("paragraph", child_label),),
                                special=None,
                            )
                            refined_targets.append(refined)
                elif "paragraph" in labels and "subparagraph" not in labels:
                    match = re.match(r"^\s*(\([a-z0-9]+\)|[a-z0-9]+)\b", col2, re.I)
                    if match:
                        child_label = match.group(1).strip("()").lower()
                        if child_label in {"i", "ii", "iii", "iv", "v", "vi", "vii", "viii", "ix", "x", "a", "b", "c", "d", "e", "f", "g"}:
                            refined = dc_replace(
                                target,
                                path=target.path + (("subparagraph", child_label),),
                                special=None,
                            )
                            refined_targets.append(refined)

    result = tuple(refined_targets)
    cache[cache_key] = result
    return list(result)


def address_to_citation(addr: LegalAddress) -> str:
    """Format a LegalAddress back into a standard UK citation string."""
    labels = {kind: lbl for kind, lbl in addr.path}
    section = labels.get("section")
    subsection = labels.get("subsection")
    paragraph = labels.get("paragraph")
    subparagraph = labels.get("subparagraph")

    parts = []
    if section:
        parts.append(f"s. {section}")
    if subsection:
        parts.append(f"({subsection})")
    if paragraph:
        parts.append(f"({paragraph})")
    if subparagraph:
        parts.append(f"({subparagraph})")
    return "".join(parts)
