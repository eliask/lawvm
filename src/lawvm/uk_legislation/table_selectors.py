import functools
import re
from lxml import etree as ET
from dataclasses import dataclass, replace as dc_replace
from typing import Any, NamedTuple, cast
from collections.abc import Iterable

from lawvm.core.ir import IRNode, LegalAddress
from lawvm.core.semantic_types import IRNodeKind
from lawvm.core.timeline_addresses import legal_address_identity_token
from lawvm.uk_legislation.addressing import (
    _addr_container,
    _addr_leaf_kind,
    _addr_leaf_label,
    _uk_kind_value,
)
from lawvm.uk_legislation.nlp_parser import parse_fragment_substitution
from lawvm.uk_legislation.ordinals import _uk_ordinal_to_int
from lawvm.uk_legislation.provision_extractor import _source_elements_by_id
from lawvm.uk_legislation.schedule_list_selectors import _strip_schedule_entry_payload
from lawvm.uk_legislation.source_context import (
    _first_amendment_container,
    _source_ancestor_chain,
    _source_previous_table_entry_label_context,
    _source_previous_table_entry_relating_context,
    _source_text_before_extracted_child,
)
from lawvm.uk_legislation.source_fragment_context import (
    _source_local_instruction_text_for_carried_payload,
)
from lawvm.uk_legislation.source_parent_payloads import (
    source_local_instruction_is_table_context,
)
from lawvm.uk_legislation.uk_grafter import (
    _alpha_label,
    _clean_num,
    _parse_table as _parse_uk_table_payload,
)
from lawvm.uk_legislation.effects import UKSourceTableColumnRecovery
from lawvm.uk_legislation.xml_helpers import (
    _direct_structural_num,
    _RootScopedCache,
    _tag,
    _text_content,
)
from lawvm.core.regex_safety import compile_classifier_regex

UK_TABLE_ENTRY_INLINE_TEXT_RULE_ID = "uk_effect_table_entry_inline_text_insertion"
UK_TABLE_ENTRY_RELATING_TEXT_RULE_ID = "uk_effect_table_entry_relating_text_patch"
UK_TABLE_ENTRY_RELATING_COLUMN_TEXT_RULE_ID = "uk_effect_table_entry_relating_column_text_patch"
UK_TABLE_ENTRY_FOR_COLUMN_TEXT_RULE_ID = "uk_effect_table_entry_for_column_text_patch"
UK_TABLE_ENTRY_LABEL_TEXT_RULE_ID = "uk_effect_table_entry_label_text_patch"
UK_TABLE_ENTRY_LABEL_COLUMN_TEXT_RULE_ID = "uk_effect_table_entry_label_column_text_patch"
UK_TABLE_ENTRY_LABELS_COLUMN_TEXT_RULE_ID = "uk_effect_table_entry_labels_column_text_patch"
UK_TABLE_ROW_COLUMN_TEXT_RULE_ID = "uk_effect_table_row_column_text_patch"
UK_TABLE_ENTRY_DEICTIC_LABEL_COLUMN_TEXT_RULE_ID = (
    "uk_effect_table_entry_deictic_label_column_text_patch"
)
UK_TABLE_COLUMN_HEADING_TEXT_RULE_ID = "uk_effect_table_column_heading_text_patch"
UK_TABLE_COLUMN_TEXT_PATCH_RULE_ID = "uk_effect_table_column_text_patch"
UK_TABLE_COLUMN_ENTRY_TEXT_RULE_ID = "uk_effect_table_column_entry_text_patch"
UK_TABLE_COLUMN_ENTRY_OMISSION_TEXT_RULE_ID = (
    "uk_effect_table_column_entry_omission_text_patch"
)
UK_SOURCE_PREVIOUS_TABLE_COLUMN_ENTRY_OMISSION_TEXT_RULE_ID = (
    "uk_effect_source_previous_table_column_entry_omission_text_patch"
)
UK_SOURCE_PARENT_TABLE_COLUMN_ENTRY_OMISSION_TEXT_RULE_ID = (
    "uk_effect_source_parent_table_column_entry_omission_text_patch"
)
UK_SOURCE_PARENT_SINGLE_TABLE_COLUMN_ENTRY_OMISSION_TEXT_RULE_ID = (
    "uk_effect_source_parent_single_table_column_entry_omission_text_patch"
)
UK_SOURCE_PARENT_TABLE_ENTRY_RELATING_SUBSTITUTION_TEXT_RULE_ID = (
    "uk_effect_source_parent_table_entry_relating_substitution_text_patch"
)
UK_TABLE_ENTRY_TEXT_RULE_ID = "uk_effect_table_entry_text_patch"
UK_TABLE_COLUMN_INSERT_RULE_ID = "uk_effect_table_column_insert"
UK_TABLE_ENTRY_ROW_INSERT_RULE_ID = "uk_effect_table_entry_row_insert"
# Source construction witness for the historical wording
# ``The words “X” shall be added at the end of each column``.  The canonical
# action remains ``UK_TABLE_ENTRY_ROW_INSERT_RULE_ID``; this narrower rule is
# carried as evidence so a future per-cell append family cannot accidentally
# broaden this row-insertion lane.
UK_TABLE_EACH_COLUMN_FINAL_WORDS_INSERT_RULE_ID = (
    "uk_effect_table_each_column_final_words_row_insert"
)
# Source construction witness for ``in each column ... before/after the
# entry``.  The replay owner resolves one exact anchor per physical column;
# columns may be on different rows and are never forced into a shared row.
UK_TABLE_EACH_COLUMN_ENTRY_INDEPENDENT_ANCHOR_RULE_ID = (
    "uk_effect_table_each_column_entry_independent_anchor"
)
# Source construction witness for an insertion explicitly addressed to the
# first and second columns.  This is intentionally not the ``each_column``
# scope: replay must leave any later third (or subsequent) column untouched.
UK_TABLE_FIRST_SECOND_COLUMNS_INSERT_RULE_ID = (
    "uk_effect_table_first_second_columns_row_insert"
)
# Current UK XML may carry the same source-owned first/second-column row as a
# quoted ``InlineAmendment`` text node instead of an ``UnorderedList``.  This
# payload-shape rule records that source normalization; it does not broaden
# target scope or authorize replay without the parent selector and unique live
# anchors already proved by the canonical row recognizer.
UK_TABLE_SELECTED_COLUMNS_INLINE_TEXT_PAYLOAD_RULE_ID = (
    "uk_effect_table_selected_columns_inline_text_payload"
)
# Source construction witness for the coordinated UK form
# ``after the entry in the first column ... and after the entry in the second
# column ..., there shall, in each case, be inserted ...``.  The payload is one
# source-owned row, but each selected column has its own typed anchor.
UK_TABLE_DISTINCT_FIRST_SECOND_COLUMNS_INSERT_RULE_ID = (
    "uk_effect_table_distinct_first_second_columns_row_insert"
)
# Source construction witness for the older coordinated form where the entry
# payload precedes the two column clauses: ``the entry \"X\" shall be
# inserted— a in the first column ... and b in the second column ...``.  It is
# distinct from the newer ``after ... there shall, in each case, be inserted``
# production above; both remain source-owned selected-column row inserts.
UK_TABLE_COORDINATED_FIRST_SECOND_COLUMNS_DIRECT_INSERT_RULE_ID = (
    "uk_effect_table_coordinated_first_second_columns_direct_row_insert"
)
# Source-owned recovery for an enacted table instruction whose named source
# column and the source-derived live preimage column disagree.  The mapping is
# opt-in and exact; replay still mutates only the source-named destination
# column after one unique live anchor is found.
UK_TABLE_SOURCE_LIVE_COLUMN_RECOVERY_RULE_ID = (
    "uk_effect_table_source_live_column_recovery"
)
# Replay-side observation for a source-owned table-row anchor whose surface
# citation was normalized from an explicitly witnessed deictic/statutory form.
# The selector remains the authority for the row; this rule only records the
# source witness and the exact normalized preimage used by replay.
UK_TABLE_ENTRY_ROW_SOURCE_ALIAS_RULE_ID = (
    "uk_replay_table_entry_row_source_alias_resolved"
)
# Narrow source-owned alias for a singular ``regulations under section N of the
# principal Act`` row.  It is admitted only when the typed affected-title
# witness names the same table host; ordinary ``section N of the principal
# Act`` references remain unresolved without an explicit source title.
UK_TABLE_REGULATIONS_PRINCIPAL_ACT_TARGET_RULE_ID = (
    "uk_effect_table_regulations_principal_act_target_title_alias"
)
# Replay-side observation for a source-owned inline table-cell citation whose
# live preimage carries a qualified descendant citation (for example, source
# ``section 234`` versus live ``section 234(7)(b), (8) and (9);``).  The
# selector remains the authority; replay still requires one unique cell.
UK_TABLE_CELL_SOURCE_ALIAS_RULE_ID = (
    "uk_replay_table_cell_statutory_alias_preimage_resolved"
)
# Source-side witness for a narrow preimage recovery: an inline substitution
# names the exact words in a column entry but the live row's relation label is
# editorially abbreviated (or omitted).  Replay may use the exact patch text
# only when this marker is present and the candidate is unique.
UK_TABLE_RELATING_ANCHOR_PREIMAGE_RULE_ID = (
    "uk_effect_table_relating_anchor_exact_patch_preimage"
)
UK_TABLE_SOURCE_PARENT_CONTEXT_RULE_ID = (
    "uk_effect_table_source_parent_table_context_recovered"
)
# Source-context guard for carried table children.  A table marker on a broad
# enclosing Part/Body is not authority for a nearer provision whose own
# instruction is non-table text.  The guard is an observation boundary, not a
# replay fallback: callers must keep the ordinary text/structural lane when it
# fires.
UK_TABLE_SOURCE_PARENT_CONTEXT_BOUNDARY_RULE_ID = (
    "uk_effect_table_source_parent_context_bounded_at_nearest_non_table_provision"
)
# A typed affected target ending in ``Table`` is an independent table carrier
# witness.  It may authorize unique-descendant table resolution even when the
# child clause says only ``after the entry ...`` and does not repeat "table".
UK_TABLE_TYPED_TARGET_TABLE_CARRIER_RULE_ID = (
    "uk_effect_table_typed_target_table_carrier"
)
# When a typed ``s. 98 Table`` target carries a whole table-row payload, the
# child source may say only ``after the entry for ...``.  If that entry is a
# two-cell physical row it is not an entry-group heading; lowering may preserve
# the source grammar while switching replay to the unique all-cell anchor lane.
UK_TABLE_TYPED_TARGET_ENTRY_GROUP_RELATING_ROW_RULE_ID = (
    "uk_effect_table_typed_target_entry_group_relating_row"
)
# A direct, source-owned table payload is itself a carrier witness when the
# affected metadata names only the containing subsection.  It is stronger
# than a broad source-parent text scan and must keep replay on the table-row
# lane without borrowing unrelated column wording from an outer container.
UK_TABLE_DIRECT_PAYLOAD_CARRIER_RULE_ID = (
    "uk_effect_table_direct_payload_carrier"
)
_UK_SOURCE_TABLE_CONTEXT_PROVISION_BOUNDARY_TAGS = frozenset(
    {"Para", "Item", *(f"P{index}para" for index in range(1, 11))}
)
_UK_SOURCE_TABLE_CONTEXT_BROAD_CONTAINER_TAGS = frozenset(
    {"Legislation", "Body", "Pblock", "Part", "Chapter", "Schedule"}
)
# A source-owned entry-group selector may name the physical table column while
# the payload is still a whole table row.  Carrying this witness lets replay
# match the named column cell without pretending that an ordinary two-cell row
# is a one-cell group heading.  The original selector mode remains in the
# carrier for auditability; lowering records the named normalization.
UK_TABLE_ENTRY_GROUP_SOURCE_COLUMN_RULE_ID = (
    "uk_effect_table_entry_group_source_column_witness_recovered"
)
# A source-owned table anchor may spell the target statute out (``Part III of
# the Taxes Management Act 1970``) while the table payload uses the statutory
# deictic ``Part III of this Act``.  This is deliberately narrower than a
# generic title alias: the source must name the exact affected title, and the
# replay selector carries the before/after form as evidence.
UK_TABLE_ENTRY_ROW_THIS_ACT_ALIAS_RULE_ID = (
    "uk_effect_table_entry_row_target_title_this_act_alias_resolved"
)
# A narrowly owned deictic construction: an amending provision says that a
# reference to *this subsection* is to be inserted at the end of a named table
# column.  The source subsection identity and the affecting-act title are
# supplied by the typed effect/source seam; the surface phrase alone never
# authorizes replay.
UK_TABLE_DEICTIC_SUBSECTION_INSERT_RULE_ID = (
    "uk_effect_table_deictic_this_subsection_insert_lowered"
)


def bind_uk_table_source_live_column_recovery(
    selector: dict[str, Any],
    *,
    rule_id: str,
    recovery: tuple[UKSourceTableColumnRecovery, ...],
) -> dict[str, Any]:
    """Attach an explicitly admitted source/live column preimage witness.

    The helper is deliberately fail-closed.  A malformed or out-of-scope
    recovery is carried as an invalid selector marker so replay emits a
    blocking receipt instead of silently dropping the author-carried claim.
    """

    raw_columns = selector.get("column_indices")

    def source_column_index(raw: object) -> int | None:
        """Decode one source column without bool/float coercion."""

        if isinstance(raw, bool):
            return None
        if isinstance(raw, int):
            return raw
        if not isinstance(raw, str):
            return None
        text = raw.strip()
        if not text:
            return None
        try:
            return int(text)
        except ValueError:
            return None

    if isinstance(raw_columns, str):
        raw_column_items: tuple[object, ...] = tuple(
            part.strip() for part in raw_columns.split(",") if part.strip()
        )
    elif isinstance(raw_columns, (list, tuple)):
        raw_column_items = tuple(raw_columns)
    else:
        raw_column_items = ()
    parsed_columns = tuple(source_column_index(value) for value in raw_column_items)
    selected_columns = (
        tuple(value for value in parsed_columns if value is not None)
        if all(value is not None for value in parsed_columns)
        else ()
    )
    pairs = tuple((item.source_column, item.live_column) for item in recovery)
    if (
        rule_id != UK_TABLE_SOURCE_LIVE_COLUMN_RECOVERY_RULE_ID
        or str(selector.get("selector_mode") or "") != "selected_columns_entry"
        or not selected_columns
        or not pairs
        or tuple(source for source, _live in pairs) != selected_columns
        or any(source < 1 or live < 1 for source, live in pairs)
        or len({source for source, _live in pairs}) != len(pairs)
    ):
        return {
            **selector,
            "source_live_column_recovery_invalid": True,
            "source_live_column_recovery_rule_id": rule_id,
        }
    return {
        **selector,
        "source_live_column_recovery_rule_id": rule_id,
        "selected_column_live_anchor_indices": pairs,
    }


UK_TABLE_ENTRY_ROW_REPLACE_RULE_ID = "uk_effect_table_entry_row_replace"
# Source-owned structural substitution for the historical form
# ``for the entry relating to X there shall be substituted the following
# entries`` when the affecting XML carries only a direct ``Text`` payload.
# The parent names the physical table column, so replay preserves all
# non-target columns while expanding the one resolved row.
UK_TABLE_ENTRY_ROW_REPLACE_SOURCE_PARENT_RULE_ID = (
    "uk_effect_table_entry_row_replace_source_parent_following_entries"
)
UK_TABLE_ENTRY_ROW_REPLACE_DIRECT_TEXT_PAYLOAD_RULE_ID = (
    "uk_effect_table_entry_row_replace_direct_text_following_entries"
)
UK_TABLE_ENTRY_ROW_REPLACE_SOURCE_ANCHOR_STEM_RULE_ID = (
    "uk_effect_table_entry_row_replace_source_anchor_citation_stem"
)
UK_TABLE_ENTRY_ROW_REPLACE_COLUMN_PRESERVATION_RULE_ID = (
    "uk_replay_table_entry_row_replace_preserve_non_target_columns"
)
UK_TABLE_ENTRY_INSTRUCTION_REJECTED_RULE_ID = "uk_effect_table_entry_instruction_rejected"
# The source form ``in the second column ... for the entries relating to
# sections X, Y ... substitute \"Z\"`` replaces the text of several existing
# cells.  It is deliberately distinct from the structural row-replace family:
# the source carries no replacement-row payload, so replay must resolve and
# preflight each named cell before changing only its text.
UK_TABLE_CELL_WHOLE_TEXT_SENTINEL = "TABLE_CELL_WHOLE_TEXT"
UK_TABLE_ENTRY_RELATING_CELLS_TEXT_RULE_ID = (
    "uk_effect_table_entries_relating_cells_text_patch"
)
# A source clause can name several statutory references in one phrase even
# when the enacted table stores each reference as its own physical row, e.g.
# ``for the references to section 669 and 680 ... substitute ...``.  Keep this
# lane distinct from the ``entries relating to`` grammar: the source owns a
# reference group, and replay must resolve every listed cell before changing
# any of them.
UK_TABLE_REFERENCE_GROUP_CELLS_TEXT_RULE_ID = (
    "uk_effect_table_reference_group_cells_text_patch"
)
UK_EMBEDDED_TABLE_STRUCTURAL_SUBSTITUTION_RULE_ID = (
    "uk_effect_embedded_table_payload_structural_substitution_preserved"
)
UK_EMBEDDED_TABLE_STRUCTURAL_INSERTION_RULE_ID = (
    "uk_effect_embedded_table_payload_structural_insertion_preserved"
)
UK_SCHEDULE_TABLE_END_ROWS_RULE_ID = "uk_effect_schedule_table_end_rows_lowered"

_UK_COLUMN_TOKEN_PATTERN = (
    r"(?:(?:the\s+)?(?:first|second|third|fourth|fifth|sixth|seventh|eighth|ninth|tenth)"
    r"\s+column|column\s+\d+)"
)
_UK_QUOTED_PAYLOAD_RE = compile_classifier_regex(r"[“\"'‘].*?[”\"'’]", classifier_id="uk_legislation.table_selectors.module.337", enable_prefilter=False)
_UK_NAMED_QUOTED_PAYLOAD_PATTERN = r"[“\"'‘](?P<{name}>.*?)[”\"'’]"
_UK_THAT_ACT_SCHEDULE_COLUMN_RE = compile_classifier_regex(
    r"\bthat\s+(?:act|schedule|column)\b",
    re.I,
    classifier_id="uk_legislation.table_selectors.module.339",
    enable_prefilter=True,
)
_UK_EXPLICIT_NAMED_ACT_REFERENCE_RE = re.compile(
    r"\b(?:the\s+)?[A-Z][^;\n]{0,120}\bAct\s+\d{4}\b",
)
_UK_EXPLICIT_NAMED_SCHEDULE_REFERENCE_RE = re.compile(
    r"\bSchedule\s+[0-9A-Z]+(?:\s+to\s+"
    r"(?:(?:the\s+)?[A-Za-z][^;,\n]{0,80}?\bAct\s+\d{4}\b|"
    r"(?:FA|CTA|TMA|ICTA)\s+\d{4}\b))?",
    re.I,
)
_UK_ENTRIES_RE = compile_classifier_regex(r"\bentries\b", re.I, classifier_id="uk_legislation.table_selectors.module.352", enable_prefilter=True)
_UK_ENTRY_OR_ENTRIES_RE = compile_classifier_regex(r"\b(?:entry|entries)\b", re.I, classifier_id="uk_legislation.table_selectors.module.353", enable_prefilter=True)
_UK_TABLE_TEXT_MUTATION_VERB_RE = compile_classifier_regex(
    r"\b(?:omit|omitted|repeal|repealed|insert|substitut)\b",
    re.I,
    classifier_id="uk_legislation.table_selectors.module.354",
    enable_prefilter=True,
)
_UK_OMIT_REPEAL_VERB_RE = compile_classifier_regex(r"\b(?:omit|omitted|repeal|repealed)\b", re.I, classifier_id="uk_legislation.table_selectors.module.358", enable_prefilter=True)
_UK_OMISSION_SUFFIX_RE = compile_classifier_regex(
    r"\bshall\s+be\s+omitted\b|\bare\s+omitted\b|\bis\s+omitted\b",
    re.I,
    classifier_id="uk_legislation.table_selectors.module.359",
    enable_prefilter=True,
)
_UK_TABLE_COLUMN_REFERENCES_SUBSTITUTION_RE = re.compile(
    r"\bfor\s+(?:the\s+)?references?\s+to\s+(?P<original>.+?)\s+"
    r"substitute[ds]?\s+"
    + _UK_NAMED_QUOTED_PAYLOAD_PATTERN.format(name="replacement"),
    re.I,
)
_UK_TABLE_EACH_COLUMN_FINAL_WORDS_INSERT_RE = compile_classifier_regex(
    r"\bwords\s+[“\"'‘](?P<payload>[^”\"'’]{1,400})[”\"'’]\s+"
    r"(?:shall\s+be|is|are)\s+(?:added|inserted)\s+at\s+the\s+end\s+"
    r"of\s+each\s+column\b",
    re.I,
    classifier_id="uk_legislation.table_selectors.module.369",
    enable_prefilter=True,
)
_UK_TABLE_FIRST_SECOND_COLUMNS_INSERT_RE = re.compile(
    r"\b(?:there\s+(?:shall\s+be|is|are)\s+inserted|insert(?:ed)?)\s+"
    r"in\s+(?:the\s+)?first\s+and\s+second\s+columns?\b"
    r".{0,500}?\bafter\s+(?:the\s+)?entry\s+"
    r"(?:relating\s+to|relation\s+to|for)\s+"
    r"(?P<anchor>.{1,400}?)\s*[—–-]\s*"
    r"(?P<payload>.{1,1200})$",
    re.I,
)
_UK_TABLE_DISTINCT_FIRST_SECOND_COLUMNS_INSERT_RE = re.compile(
    r"\bafter\s+(?:the\s+)?entry\s+in\s+(?:the\s+)?first\s+column\s+"
    r"(?:relating\s+to|relation\s+to|for)\s+"
    r"(?P<first_anchor>[^.;]{1,400}?)\s+and\s+after\s+"
    r"(?:the\s+)?entry\s+in\s+(?:the\s+)?second\s+column\s+"
    r"(?:relating\s+to|relation\s+to|for)\s+"
    r"(?P<second_anchor>[^.;]{1,400}?)\s*,?\s+"
    r"there\s+(?:shall,\s+in\s+each\s+case,\s+be|shall\s+be|is|are)\s+"
    r"insert(?:ed)?\s+(?:the\s+following\s+)?entry\b"
    r"\s*[—–-]\s*(?P<payload>.{1,1200})$",
    re.I | re.S,
)
_UK_TABLE_COORDINATED_FIRST_SECOND_COLUMNS_DIRECT_INSERT_RE = re.compile(
    r"\bthe\s+entry\s+[“\"'‘](?P<payload>[^”\"'’]{1,400})[”\"'’]\s+"
    r"shall\s+be\s+inserted\s*[—–-]\s*"
    r"a\s+in\s+(?:the\s+)?first\s+column\s+after\s+"
    r"(?:the\s+)?entry\s+(?:relating\s+to|for)\s+"
    r"(?P<first_anchor>.{1,400}?)\s*,\s*and\s+b\s+in\s+"
    r"(?:the\s+)?second\s+column\s+after\s+(?:the\s+)?entry\s+"
    r"(?:relating\s+to|for)\s+(?P<second_anchor>.{1,400}?)"
    r"(?:[.;]|$)",
    re.I,
)
_UK_EXPLICIT_ENTRY_LABEL_COLUMN_CLAIM_RE = re.compile(
    rf"\bin\s+entr(?:y|ies)\s+[0-9A-Z]+(?:\s*(?:,|and)\s*[0-9A-Z]+)*,?\s+"
    rf"in\s+{_UK_COLUMN_TOKEN_PATTERN}\b",
    re.I,
)
_UK_TABLE_ROW_COLUMN_CONTEXT_RE = re.compile(
    r"\bin\s+row\s+(?P<row>\d+)\s+of\s+(?:the\s+)?table,\s+"
    r"in\s+(?:the\s+)?"
    r"(?P<column>first|second|third|fourth|fifth|sixth|seventh|eighth|ninth|tenth|\d+(?:st|nd|rd|th)?)"
    r"\s+column\b",
    re.I,
)
_UK_TABLE_CHILD_ANCHOR_INSERT_RE = compile_classifier_regex(
    r"\b(?P<direction>after|before)\s+"
    r"(?P<anchor_kind>paragraph|sub-?paragraph)\s*"
    r"\((?P<anchor>[0-9A-Za-z]+)\)\s+insert(?:\b|\s*[—-])",
    re.I,
    classifier_id="uk_legislation.table_selectors.module.419",
    enable_prefilter=True,
)
_UK_TABLE_OR_COLUMN_TOKEN_RE = compile_classifier_regex(r"\b(?:table|column|columns)\b", classifier_id="uk_legislation.table_selectors.module.436", enable_prefilter=True)
_UK_TABLE_ENTRY_TOKEN_RE = compile_classifier_regex(r"\b(?:entry|entries)\b", classifier_id="uk_legislation.table_selectors.module.437", enable_prefilter=True)
_UK_TABLE_AFTER_ENTRY_LABEL_RE = re.compile(
    r"\bafter\s+(?:that\s+)?entry\s+[0-9A-Za-z]+\b"
)
_UK_TABLE_AFTER_THAT_ENTRY_RE = compile_classifier_regex(r"\bafter\s+that\s+entry\b", classifier_id="uk_legislation.table_selectors.module.441", enable_prefilter=True)
_UK_TABLE_AFTER_RELATING_ENTRY_RE = compile_classifier_regex(
    r"\bafter\s+the\s+entry\s+in\s+the\s+table\s+relating\s+to\b",
    classifier_id="uk_legislation.table_selectors.module.442",
    enable_prefilter=True,
)
_UK_TABLE_APPROPRIATE_PLACE_RE = compile_classifier_regex(r"\bat\s+the\s+appropriate\s+place\b", classifier_id="uk_legislation.table_selectors.module.445", enable_prefilter=True)
_UK_TABLE_ENTRY_OR_COLUMN_TOKEN_RE = compile_classifier_regex(
    r"\b(?:table|column|columns|entry|entries)\b",
    classifier_id="uk_legislation.table_selectors.module.446",
    enable_prefilter=True,
)
_UK_TABLE_STRUCTURAL_SUBSTITUTION_RE = re.compile(
    r"\bfor\s+(?P<kind>paragraph|subsection)\s+\(?[0-9A-Za-z]+\)?\s+"
    r"(?:there\s+is\s+)?substitut(?:e|ed)\b"
)
# Inside a relating-cell instruction the operative preimage is the quoted
# string in the trailing ``for "PRE" substitute "POST"`` clause, NOT the first
# quoted group (which is the relating-entry label). Anchor on ``substitute`` and
# take the quoted group immediately before it as the preimage and the quoted
# group immediately after it as the replacement, so the preimage never spills
# across the entry label / column wording that precedes the operative clause.
_UK_QUOTED_PAYLOAD_BEFORE_SUBSTITUTE_RE = re.compile(
    r"\bfor\s+[“\"'‘](?P<original>(?:(?![”\"'’]).)*)[”\"'’]\s*"
    r"(?:,\s*)?substitute[ds]?\s+"
    r"[“\"'‘](?P<replacement>(?:(?![”\"'’]).)*)[”\"'’]",
    re.I,
)
_UK_RELATING_ENTRIES_COLUMN_SUBSTITUTION_RE = re.compile(
    r"\bin\s+(?:the\s+)?"
    r"(?P<column_ordinal>first|second|third|fourth|fifth|sixth|seventh|eighth|ninth|tenth)"
    r"\s+column\s+(?:of\s+(?:the\s+)?table\s*)?"
    r",?\s*for\s+the\s+entries\s+relating\s+to\s+"
    r"(?P<anchors>.{1,2400}?)\s+substitut(?:e|ed)\s*[—–-]?\s*"
    r"[“\"'‘](?P<replacement>.{1,4000}?)[”\"'’]",
    re.I,
)
_UK_RELATING_ENTRY_NUMBER_RE = re.compile(
    r"\b\d+[A-Za-z]?(?:\([^)]{1,80}\))?\b"
)

# lxml _Element objects do not support weak references; use _RootScopedCache
# so eviction is O(keys-for-this-root) via evict_source_root_caches() (§2.7).
_NORMALIZED_ELEMENT_TEXT_CACHE: _RootScopedCache = _RootScopedCache()
# ``source_table_context_boundary_detail`` is an observation-only projection
# of one immutable source root/element pair.  Keep its nested cache root-scoped
# so repeated lowering of the same carried child does not rescan all ancestors,
# while the normal source-root eviction seam still releases every lxml key.
_SOURCE_TABLE_CONTEXT_BOUNDARY_DETAIL_CACHE: _RootScopedCache = _RootScopedCache()


def evict_table_selector_caches(root: ET._Element | None) -> None:
    if root is None:
        return
    _NORMALIZED_ELEMENT_TEXT_CACHE.evict_root(root)
    _SOURCE_TABLE_CONTEXT_BOUNDARY_DETAIL_CACHE.evict_root(root)

# Site 2 module-scope patterns per §1.11.  The alternation below previously
# appeared as a single re.search call with two .*? lazy quantifiers sharing one
# alternation; on non-matching inputs the trailing $ causes catastrophic
# backtracking (6.8 ms/call × 558 inner calls = 3.80 s on ukpga/1970/9 —
# Split into two separate patterns to kill the cross-product.
# .*? bounded to {0,300}? — legal column/omit phrases are well under 300 chars.
_UK_COLUMN_OMIT_ENTRIES_RELATING_RE = re.compile(
    r"\bin\s+(?:the\s+)?"
    r"(?:(?P<column_ordinal>first|second|third|fourth|fifth|sixth|seventh|eighth|ninth|tenth)"
    r"\s+column|column\s+(?P<column_number>\d+))\b"
    r".{0,300}?\bomit\s+(?:the\s+)?entries\s+relating\s+to\s*[—–-]?\s*$",
    re.I,
)
_UK_OMIT_FROM_COLUMN_ENTRIES_RELATING_RE = re.compile(
    r"\bomit\s+from\s+(?:the\s+)?"
    r"(?:(?P<from_column_ordinal>first|second|third|fourth|fifth|sixth|seventh|eighth|ninth|tenth)"
    r"\s+column|column\s+(?P<from_column_number>\d+))\b"
    r".{0,300}?\b(?:the\s+)?entries\s+relating\s+to\s*[—–-]?\s*$",
    re.I,
)
_UK_SOURCE_PARENT_SINGLE_TABLE_COLUMN_RE = re.compile(
    r"\bin\s+(?:the\s+)?"
    r"(?:(?P<column_ordinal>first|second|third|fourth|fifth|sixth|seventh|eighth|ninth|tenth)"
    r"\s+column|column\s+(?P<column_number>\d+))\b"
    r".{0,80}?\bof\s+(?:the\s+)?table\b",
    re.I,
)
_UK_SOURCE_PARENT_TABLE_COLUMN_RE = re.compile(
    r"\b(?:in|amend)\s+(?:the\s+)?"
    r"(?:(?P<column_ordinal>first|second|third|fourth|fifth|sixth|seventh|eighth|ninth|tenth)"
    r"\s+column|column\s+(?P<column_number>\d+))\b"
    r"(?:\s+of\s+(?:the\s+)?table)?",
    re.I,
)
_UK_SOURCE_PART_TARGET_TITLE_RE = re.compile(
    r"^(?P<part>(?:the\s+)?part\s+[0-9A-Za-z]+(?:\s*\([^)]{1,40}\))?)\s+"
    r"of\s+(?:the\s+)?(?P<title>.+?)$",
    re.I,
)
_UK_SOURCE_PARENT_SINGLE_TABLE_COLUMN_ENTRY_OMISSION_RE = re.compile(
    r"\b(?:omit|repeal)\s+(?:the\s+)?entry\s+"
    r"(?:relating\s+to|for)\s+(?P<entry>.+?)\s*(?:[.;,]|$)",
    re.I,
)
_UK_SOURCE_PARENT_TABLE_ENTRY_RELATING_SUBSTITUTION_RE = re.compile(
    r"\bfor\s+(?:the\s+)?entry\s+(?:relating\s+to|for)\s+"
    r"(?P<relating>.+?)\s+substitut(?:e|ed)\s+"
    r"[“\"'‘](?P<replacement>[^”\"'’]{1,4000})[”\"'’]"
    r"\s*[.;,]?\s*$",
    re.I,
)
_UK_SOURCE_PARENT_TABLE_ENTRY_FOLLOWING_REPLACEMENT_RE = re.compile(
    r"\bfor\s+(?:the\s+)?entry\s+relating\s+to\s+"
    r"(?P<relating>.{1,260}?)\s+there\s+shall\s+be\s+"
    r"substitut(?:ed|e)\s+(?:the\s+)?following\s+entries\b",
    re.I,
)
_UK_TABLE_ENTRY_ROW_REPLACE_DIRECT_TEXT_ENTRY_RE = compile_classifier_regex(
    r"^(?:sections?|regulations?|paragraphs?|schedules?)\s+"
    r"[A-Za-z0-9][^—–-]{0,260}$",
    re.I,
    classifier_id="uk_legislation.table_selectors.module.551",
    enable_prefilter=True,
)
_SOURCE_PARENT_TABLE_COLUMN_END_INSERT_RE = re.compile(
    r"\bat\s+the\s+end\s+of\s+(?:the\s+)?"
    r"(?:(?:entries|entry)\s+in\s+(?:the\s+)?)?"
    r"(?:(?:first|second|third|fourth|fifth|sixth|seventh|eighth|ninth|tenth|\d+)"
    r"\s+column|column\s+\d+)"
    r"(?:\s+of\s+(?:(?:the|that)\s+)?table)?\b"
    r".{0,240}?\b(?:add|insert(?:ed)?)(?:\s+(?:the\s+)?following\s+entry)?\b",
    re.I,
)
_SOURCE_PARENT_TABLE_END_INSERT_RE = re.compile(
    r"\bat\s+the\s+end\s+of\s+(?:the\s+)?table\b"
    r".{0,240}?\b(?:add|insert(?:ed)?)(?:\s+(?:the\s+)?following\s+entry)?\b",
    re.I,
)
_SOURCE_PARENT_TABLE_COLUMN_INSERT_AT_END_RE = re.compile(
    r"\bin\s+(?:the\s+)?"
    r"(?:(?:first|second|third|fourth|fifth|sixth|seventh|eighth|ninth|tenth|\d+)"
    r"\s+column|column\s+\d+)"
    r"(?:\s+of\s+(?:(?:the|that)\s+)?table)?\b"
    r".{0,240}?\b(?:add|insert(?:ed)?)\s+at\s+the\s+end\b",
    re.I,
)
# A frequent historical drafting variant puts the column before the table
# carrier (``in the second column in the Table ... there shall be added at the
# end``), rather than saying ``at the end of the second column``.  Keep this
# as a separate, bounded source-language production: it is used only while
# recovering a carried BlockAmendment payload, never as a live-tree target
# predicate.
_SOURCE_PARENT_TABLE_LEADING_COLUMN_END_INSERT_RE = re.compile(
    r"\bin\s+(?:the\s+)?"
    r"(?:(?:first|second|third|fourth|fifth|sixth|seventh|eighth|ninth|tenth|\d+)\s+column)"
    r"(?:\s+(?:in|of)\s+(?:(?:the|that)\s+)?table)?\b"
    r".{0,320}?\b(?:add(?:ed)?|insert(?:ed)?)\s+at\s+the\s+end\b",
    re.I,
)
_SOURCE_PARENT_OMIT_FOLLOWING_PROVISIONS_RE = re.compile(
    r"\b(?:omit|repeal)\s+(?:the\s+)?following\s+provisions\b",
    re.I,
)


class _TableCellSourceTargetContext(NamedTuple):
    source_names_containing_target: bool
    source_parent_id: str


@dataclass(frozen=True, slots=True)
class UKSourceTableEntryFollowingReplacementContext:
    """Typed witness for a direct-text table-column row expansion.

    The source parent owns the action, affected table, relation anchor, and
    physical column.  The direct ``Text`` child owns only the replacement
    entries.  Keeping those facts together prevents the payload from being
    mistaken for a whole-table or whole-provision replacement later in the
    lowering pipeline.
    """

    source_parent_id: str
    source_parent_instruction: str
    source_parent_mode: str
    source_table_section: str
    source_anchor_text: str
    source_anchor_normalized_text: str
    column_index: int
    payload_entries: tuple[str, ...]
    payload_element_id: str
    source_payload_shape: str
    source_anchor_rule_id: str = UK_TABLE_ENTRY_ROW_REPLACE_SOURCE_ANCHOR_STEM_RULE_ID
    rule_id: str = UK_TABLE_ENTRY_ROW_REPLACE_SOURCE_PARENT_RULE_ID

    def selector_fields(self) -> dict[str, Any]:
        return {
            "source_parent_id": self.source_parent_id,
            "source_parent_instruction": self.source_parent_instruction,
            "source_parent_mode": self.source_parent_mode,
            "source_table_section": self.source_table_section,
            "source_anchor_text": self.source_anchor_text,
            "source_anchor_normalized_text": self.source_anchor_normalized_text,
            "source_anchor_rule_id": self.source_anchor_rule_id,
            "source_payload_shape": self.source_payload_shape,
            "source_payload_element_id": self.payload_element_id,
            "source_parent_rule_id": self.rule_id,
            "column_index": self.column_index,
            "payload_entries": self.payload_entries,
        }


@dataclass(frozen=True, slots=True)
class UKSourcePreviousTableColumnContext:
    column_index: int
    source_sibling_label: str
    source_sibling_id: str
    rule_id: str

    def selector_fields(self) -> dict[str, str | int]:
        return {
            "column_index": self.column_index,
            "source_context_rule_id": self.rule_id,
            "source_context": "previous_source_sibling_table_column",
            "source_sibling_label": self.source_sibling_label,
            "source_sibling_id": self.source_sibling_id,
        }


def _normalized_element_text(el: ET._Element) -> str:
    try:
        return _NORMALIZED_ELEMENT_TEXT_CACHE[el]
    except KeyError:
        # lxml's ``itertext`` yields strings for element text/tails; avoid a
        # per-fragment ``str`` generator on the large table subtrees while
        # retaining the exact single-space join/whitespace normalization.
        text = " ".join(" ".join(cast(Iterable[str], el.itertext())).split())
        _NORMALIZED_ELEMENT_TEXT_CACHE[el] = text
        return text


def _inserted_table_payload_rows(extracted_el: ET._Element | None) -> tuple[tuple[str, ...], ...]:
    """Return row/cell text from a source-carried inserted table payload."""
    if extracted_el is None:
        return ()
    rows: list[tuple[str, ...]] = []
    for row in extracted_el.iter():
        if _tag(row) != "tr":
            continue
        cells = tuple(
            text
            for text in (
                _normalized_element_text(cell)
                for cell in list(row)
                if _tag(cell) in {"td", "th"}
            )
            if text
        )
        if cells:
            rows.append(cells)
    return tuple(rows)


def _inserted_ordered_list_units(extracted_el: ET._Element | None) -> tuple[dict[str, str], ...]:
    """Return source-owned ordered-list items carried by a table-cell child insertion."""
    if extracted_el is None:
        return ()
    units: list[dict[str, str]] = []
    for ordered_list in extracted_el.iter():
        if _tag(ordered_list) != "OrderedList":
            continue
        item_index = 0
        for child in ordered_list:
            if _tag(child) != "ListItem":
                continue
            label = (child.get("NumberOverride") or "").strip().strip("()")
            if not label:
                label = _clean_num(_direct_structural_num(child))
            if not label:
                label = _clean_num(_alpha_label(item_index))
            item_index += 1
            text = _normalized_element_text(child)
            if not text:
                continue
            units.append(
                {
                    "source_list_type": str(ordered_list.get("Type") or ""),
                    "source_list_decoration": str(ordered_list.get("Decoration") or ""),
                    "label": label,
                    "text": text,
                }
            )
    return tuple(units)


def _source_parent_table_instruction_text(
    *,
    extracted_el: ET._Element | None,
    source_root: ET._Element | None,
) -> tuple[str, str]:
    """Return nearest source-local table instruction context for a carried child row.

    A carried payload must not inherit a table marker from an enclosing Part,
    Body, or other broad container when the nearest provision-level instruction
    is explicitly non-table.  Such containers often hold several sibling
    amendments (one of which may happen to mention a table); using their
    aggregate text can reroute an ordinary paragraph insertion into the table
    replay lane.  If the nearest provision-level instruction is non-table, the
    context search stops and returns no table witness.  A table instruction on
    that same provision, or on a nearer payload carrier, remains admissible.
    """
    carried_text = ""
    if extracted_el is not None:
        carried_text = " ".join(_text_content(extracted_el).split()).strip()
    for ancestor in _source_ancestor_chain(source_root, extracted_el):
        ancestor_tag = _tag(ancestor)
        instruction = " ".join(
            _source_local_instruction_text_for_carried_payload(ancestor).split()
        ).strip()
        if instruction and "table" in instruction.casefold():
            return instruction, str(ancestor.get("id") or "")
        # A child provision can own the entry/column grammar without naming
        # the carrier (the enclosing provision may say ``In the Table in
        # section 98 ...``).  Keep walking for that explicit carrier rather
        # than treating the child grammar as a broad-table witness.
        if instruction and source_local_instruction_is_table_context(
            instruction,
            carried_text,
        ):
            continue
        if instruction and ancestor_tag in _UK_SOURCE_TABLE_CONTEXT_PROVISION_BOUNDARY_TAGS:
            return "", ""
        if ancestor_tag in _UK_SOURCE_TABLE_CONTEXT_BROAD_CONTAINER_TAGS:
            return "", ""
    return "", ""


def _source_table_context_boundary_detail_uncached(
    *,
    extracted_el: ET._Element | None,
    source_root: ET._Element | None,
) -> dict[str, str] | None:
    """Compute the blocked outer table context for one source pair."""
    carried_text = ""
    if extracted_el is not None:
        carried_text = " ".join(_text_content(extracted_el).split()).strip()
    ancestors = _source_ancestor_chain(source_root, extracted_el)
    boundary_index: int | None = None
    boundary_instruction = ""
    boundary_parent_id = ""
    for index, ancestor in enumerate(ancestors):
        ancestor_tag = _tag(ancestor)
        instruction = " ".join(
            _source_local_instruction_text_for_carried_payload(ancestor).split()
        ).strip()
        if (
            instruction
            and not source_local_instruction_is_table_context(
                instruction,
                carried_text,
            )
            and ancestor_tag in _UK_SOURCE_TABLE_CONTEXT_PROVISION_BOUNDARY_TAGS
        ):
            boundary_index = index
            boundary_instruction = instruction[:400]
            boundary_parent_id = str(ancestor.get("id") or ancestor.get("eId") or "")
            break
        if ancestor_tag in _UK_SOURCE_TABLE_CONTEXT_BROAD_CONTAINER_TAGS:
            return None
    if boundary_index is None:
        return None
    for ancestor in ancestors[boundary_index + 1 :]:
        instruction = " ".join(
            _source_local_instruction_text_for_carried_payload(ancestor).split()
        ).strip()
        if not source_local_instruction_is_table_context(
            instruction,
            carried_text,
        ):
            continue
        return {
            "rule_id": UK_TABLE_SOURCE_PARENT_CONTEXT_BOUNDARY_RULE_ID,
            "boundary_parent_id": boundary_parent_id,
            "boundary_instruction": boundary_instruction,
            "outer_context_parent_id": str(
                ancestor.get("id") or ancestor.get("eId") or ""
            ),
            "outer_context_instruction": instruction[:400],
        }
    return None


def source_table_context_boundary_detail(
    *,
    extracted_el: ET._Element | None,
    source_root: ET._Element | None,
) -> dict[str, str] | None:
    """Report a blocked outer table context for an ordinary child instruction.

    This is an observation-only companion to
    :func:`_source_parent_table_instruction_text`.  It identifies the source
    shape in which a nearer provision-level instruction is non-table while a
    broad outer ancestor mentions a table.  The detail lets lowering explain
    why the table lane was deliberately not selected; it never grants replay
    authority and never changes the returned operation.
    """
    if source_root is None or extracted_el is None:
        return _source_table_context_boundary_detail_uncached(
            extracted_el=extracted_el,
            source_root=source_root,
        )
    cached_by_element = _SOURCE_TABLE_CONTEXT_BOUNDARY_DETAIL_CACHE.get(source_root)
    if cached_by_element is None:
        cached_by_element = {}
        _SOURCE_TABLE_CONTEXT_BOUNDARY_DETAIL_CACHE[source_root] = cached_by_element
    elif extracted_el in cached_by_element:
        cached = cached_by_element[extracted_el]
        return None if cached is None else dict(cached)
    result = _source_table_context_boundary_detail_uncached(
        extracted_el=extracted_el,
        source_root=source_root,
    )
    cached_by_element[extracted_el] = result
    return None if result is None else dict(result)


def _source_parent_deictic_table_witness(
    *,
    extracted_text: str | None,
    extracted_el: ET._Element | None,
    source_root: ET._Element | None,
) -> dict[str, Any] | None:
    """Choose the source-local deictic witness matching the carried reference.

    Some UK amendment XML presents a preceding ``Schedule ... to the Taxes
    Act`` row.  The generic Act witness recognizer quite correctly records that
    row as an Act-shaped witness, but a following child saying ``that Schedule``
    must be resolved against the Schedule-shaped witness for the same row.  A
    caller that picks the Act witness first therefore rejects an otherwise
    source-proven selector even though the schedule antecedent is available.

    This helper only selects between already-typed source witnesses; it never
    derives a reference from raw prose or broadens the search.  A deictic
    reference with no matching witness remains unresolved.
    """
    text = " ".join(str(extracted_text or "").split())
    act_witness = _source_parent_deictic_act_witness(
        extracted_el=extracted_el,
        source_root=source_root,
    )
    schedule_witness = _source_parent_deictic_schedule_witness(
        extracted_el=extracted_el,
        source_root=source_root,
    )
    if re.search(r"\bthat\s+schedule\b", text, flags=re.I):
        return schedule_witness
    if re.search(r"\bthat\s+act\b", text, flags=re.I):
        return act_witness
    return act_witness or schedule_witness


def _uk_table_child_structural_insert_detail(
    *,
    extracted_text: str | None,
    extracted_el: ET._Element | None,
    source_root: ET._Element | None,
) -> dict[str, Any]:
    """Extract non-executable evidence for table-cell nested child insertions."""
    child_text = " ".join((extracted_text or "").split()).strip()
    source_parent_instruction, source_parent_id = _source_parent_table_instruction_text(
        extracted_el=extracted_el,
        source_root=source_root,
    )
    combined_text = " ".join(
        part for part in (source_parent_instruction, child_text) if part
    ).strip()
    detail: dict[str, Any] = {}
    context_match = _UK_TABLE_ROW_COLUMN_CONTEXT_RE.search(combined_text)
    if context_match is not None:
        row_number = int(context_match.group("row"))
        column_token = context_match.group("column")
        column_index = _uk_ordinal_to_int(column_token)
        detail.update(
            {
                "source_table_row_number": row_number,
                "source_table_column_text": column_token,
            }
        )
        if column_index is not None:
            detail["source_table_column_index"] = column_index
    anchor_match = _UK_TABLE_CHILD_ANCHOR_INSERT_RE.search(child_text)
    if anchor_match is None:
        anchor_match = _UK_TABLE_CHILD_ANCHOR_INSERT_RE.search(combined_text)
    if anchor_match is not None:
        detail.update(
            {
                "table_child_insert_direction": anchor_match.group("direction").lower(),
                "table_child_anchor_kind": anchor_match.group("anchor_kind").replace("-", ""),
                "table_child_anchor_label": _clean_num(anchor_match.group("anchor")),
            }
        )
    inserted_units = _inserted_ordered_list_units(extracted_el)
    if inserted_units:
        detail["inserted_ordered_list_units"] = inserted_units
    if source_parent_instruction:
        detail["source_parent_instruction"] = source_parent_instruction
    if source_parent_id:
        detail["source_parent_id"] = source_parent_id
    return detail


# Fast table-carrier source predicate per §2.4: this is a fixed phrase
# recognizer, not a grammar.  Keep the regex only as a fallback for unusual
# labels whose final character makes regex ``\b`` semantics non-obvious.
@functools.lru_cache(maxsize=2048)
def _section_label_pattern(label: str) -> re.Pattern[str]:
    """Return a compiled pattern for `\\bin\\s+section\\s+{label}\\b`, case-insensitive."""
    return re.compile(rf"\bin\s+section\s+{re.escape(label)}\b", re.I)


def _is_regex_word_char(char: str) -> bool:
    return char == "_" or char.isalnum()


@functools.lru_cache(maxsize=8192)
def _cached_lower_source_text(text: str) -> str:
    return text.lower()


@functools.lru_cache(maxsize=8192)
def _source_text_names_section_label(text: str, label: str) -> bool:
    # The same source/ancestor instruction text is tested by several table
    # selector families for the same target. Cache the pure predicate, not the
    # downstream authorization decision.
    text_lower = _cached_lower_source_text(text)
    phrase = "in section"
    if phrase not in text_lower:
        return False
    label_lower = label.lower()
    if not label_lower:
        return False
    if not _is_regex_word_char(label_lower[-1]):
        return _section_label_pattern(label).search(text) is not None
    if label_lower not in text_lower:
        return False
    start = 0
    while True:
        label_start = text_lower.find(label_lower, start)
        if label_start < 0:
            return False
        if label_start > 0 and _is_regex_word_char(text_lower[label_start - 1]):
            start = label_start + 1
            continue
        label_end = label_start + len(label_lower)
        if label_end < len(text_lower) and _is_regex_word_char(text_lower[label_end]):
            start = label_start + 1
            continue
        cursor = label_start - 1
        if cursor < 0 or not text_lower[cursor].isspace():
            start = label_start + 1
            continue
        while cursor >= 0 and text_lower[cursor].isspace():
            cursor -= 1
        section_end = cursor + 1
        section_start = section_end - len("section")
        if section_start < 0 or text_lower[section_start:section_end] != "section":
            start = label_start + 1
            continue
        cursor = section_start - 1
        if cursor < 0 or not text_lower[cursor].isspace():
            start = label_start + 1
            continue
        while cursor >= 0 and text_lower[cursor].isspace():
            cursor -= 1
        in_end = cursor + 1
        in_start = in_end - len("in")
        if (
            in_start >= 0
            and text_lower[in_start:in_end] == "in"
            and (in_start == 0 or not _is_regex_word_char(text_lower[in_start - 1]))
        ):
            return True
        start = label_start + 1


def _table_cell_source_carrier_section_label(target: LegalAddress) -> str:
    if not target.path:
        return ""
    leaf_kind = _addr_leaf_kind(target)
    leaf_label = _addr_leaf_label(target)
    if leaf_kind == "subsection" and str(leaf_label or "").lower() == "table":
        for kind, label in reversed(target.path[:-1]):
            if kind == "section" and label:
                return str(label)
        return ""
    if leaf_kind == "section" and leaf_label:
        return str(leaf_label)
    return ""


def _source_names_containing_target_for_table_cell(text: str, target: LegalAddress) -> bool:
    """Return true when source text explicitly names the broad table carrier."""
    if not text:
        return False
    section_label = _table_cell_source_carrier_section_label(target)
    if not section_label:
        return False
    return _source_text_names_section_label(text, section_label)


def _source_instruction_surface(text: str) -> str:
    return _UK_QUOTED_PAYLOAD_RE.sub("", text)


_UK_SOURCE_EXPLICIT_CARRIER_SECTION_RE = compile_classifier_regex(
    r"\bin\s+(?:section|s\.|paragraph|para\.|schedule|sch\.|chapter|part|pt\.)\s+"
    r"[0-9]+[A-Z]*\b",
    re.I,
    classifier_id="uk_legislation.table_selectors.module.1045",
    enable_prefilter=True,
)


def source_names_explicit_table_carrier_provision(text: str) -> bool:
    """Return true when the source instruction names an explicit carrier provision.

    A relating-cell instruction may either anchor on the target itself
    (``In the entry for "X", in the second column, ...``) or name an explicit
    containing provision (``In section 98 ... of the Table, in the entry
    relating to ...``). When it names an explicit carrier and that carrier was
    not reduced to the affected target, lowering must not fall back to the
    target's own descendant table: the source is pointing at a different
    provision's table, so resolving the target's table would mutate the wrong
    cell. This predicate detects the explicit-carrier surface so that case can
    be blocked instead of recovered.
    """
    if not text:
        return False
    surface = _source_instruction_surface(text)
    return _UK_SOURCE_EXPLICIT_CARRIER_SECTION_RE.search(surface) is not None


def _source_names_table_column(text: str) -> bool:
    instruction_surface = _source_instruction_surface(text)
    return (
        re.search(
            r"\bin\s+(?:the\s+)?"
            r"(?:(?:first|second|third|fourth|fifth|sixth|seventh|eighth|ninth|tenth)"
            r"\s+column|column\s+\d+)\b",
            instruction_surface,
            flags=re.I,
        )
        is not None
    )


def _source_or_parent_names_containing_target_for_table_cell(
    *,
    text: str,
    target: LegalAddress,
    extracted_el: ET._Element | None,
    source_root: ET._Element | None,
) -> _TableCellSourceTargetContext:
    section_label = _table_cell_source_carrier_section_label(target)
    if not section_label:
        return _TableCellSourceTargetContext(
            source_names_containing_target=False,
            source_parent_id="",
        )
    if text and _source_text_names_section_label(text, section_label):
        return _TableCellSourceTargetContext(
            source_names_containing_target=True,
            source_parent_id="",
        )
    matched_parent_without_id = False
    for ancestor in _source_ancestor_chain(source_root, extracted_el):
        ancestor_text = _normalized_element_text(ancestor)
        if _source_text_names_section_label(ancestor_text, section_label):
            source_parent_id = str(ancestor.get("id") or "")
            if source_parent_id:
                return _TableCellSourceTargetContext(
                    source_names_containing_target=True,
                    source_parent_id=source_parent_id,
                )
            matched_parent_without_id = True
    return _TableCellSourceTargetContext(
        source_names_containing_target=matched_parent_without_id,
        source_parent_id="",
    )


def _relating_cell_for_substitute_fragment(text: str) -> dict[str, str] | None:
    """Return the clean ``for "PRE" substitute "POST"`` cell fragment.

    Relating-cell instructions read ``in the entry for "LABEL", in the Nth
    column, for "PRE" substitute "POST"``. The default greedy fragment parse
    matches from the first quote (the entry label) through the ``for "PRE"``
    quote, which is not a real cell preimage. The operative preimage is the
    quoted string in the final ``for ... substitute ...`` clause; extract it so
    the lowered text patch addresses the cell text rather than a span that
    spills across the relating preamble.
    """
    matches = list(_UK_QUOTED_PAYLOAD_BEFORE_SUBSTITUTE_RE.finditer(text))
    if not matches:
        return None
    match = matches[-1]
    original = " ".join((match.group("original") or "").split()).strip()
    replacement = (match.group("replacement") or "").strip()
    if not original:
        return None
    return {"original": original, "replacement": replacement}


def _canonical_uk_relating_entry_act(act_text: str) -> str:
    """Canonicalize the act tail shared by a listed set of table anchors.

    UK amendment prose commonly expands ``ITEPA 2003`` as ``the Income Tax
    (Earnings and Pensions) Act 2003 (c. 1)`` in the affecting Act while the
    table uses the abbreviation.  This is a source-language normalization,
    not a replay guess: the section numbers and the common act tail remain
    part of the typed selector and replay still requires a unique live row.
    """
    act = " ".join(str(act_text or "").split()).strip(" ,;.")
    act = re.sub(r"\s*\(c\.\s*\d+\)\s*$", "", act, flags=re.I).strip()
    if re.fullmatch(
        r"(?:the\s+)?Income\s+Tax\s+\(Earnings\s+and\s+Pensions\)\s+Act\s+2003",
        act,
        flags=re.I,
    ):
        return "ITEPA 2003"
    return act


def _uk_statutory_citation_stem(text: str) -> str:
    """Return the source-owned statutory stem for a qualified table row.

    A source row may name ``section 234 of the principal Act`` while the live
    table carries the same statutory entry with a parenthesised qualification,
    such as ``section 234(7)(b), (8) and (9);``.  The stem is only carried as a
    typed selector witness; replay still requires one unique physical row and
    a delimiter after the number, so ``section 234A`` cannot alias ``section
    234``.
    """
    candidate = " ".join(str(text or "").split()).strip(" ,;.")
    match = re.match(
        r"^(?:the\s+)?(?P<kind>sections?|paragraphs?)\s+"
        r"(?P<label>[0-9]+[A-Za-z]*(?:\([0-9A-Za-z]+\))*)"
        r"(?=$|[\s,;:.])",
        candidate,
        flags=re.I,
    )
    if match is None:
        return ""
    kind = str(match.group("kind") or "").lower()
    singular_kind = "paragraph" if kind.startswith("paragraph") else "section"
    return f"{singular_kind} {match.group('label')}"


def _uk_regulations_citation_stem(text: str) -> str:
    """Return a source-owned stem for a qualified ``regulations under`` row.

    Older tables often print the regulatory section without the Act title,
    while an amendment instruction identifies it as ``regulations under
    section N of ...``.  The shared prefix is a typed citation identity only;
    replay still requires one unique physical row and a delimiter after the
    section label.
    """
    candidate = " ".join(str(text or "").split()).strip(" ,;.")
    match = re.match(
        r"^(?:the\s+)?regulations\s+under\s+(?P<kind>section|paragraph)\s+"
        r"(?P<label>[0-9]+[A-Za-z]*(?:\([0-9A-Za-z]+\))*)"
        r"(?=$|[\s,;:.])",
        candidate,
        flags=re.I,
    )
    if match is None:
        return ""
    return (
        "regulations under "
        f"{str(match.group('kind') or 'section').lower()} "
        f"{match.group('label')}"
    )


def _uk_schedule_citation_stem(text: str) -> str:
    """Return a source-owned stem for a qualified Schedule row.

    Historical tables often retain ``Schedule 13;`` while a later amendment
    identifies the same entry as ``Schedule 13 to the Taxes Act 1988``.  The
    Schedule label is the only shared identity admitted here; replay still
    requires one unique physical row and a delimiter after the label, so
    ``Schedule 13A`` cannot alias ``Schedule 13``.
    """
    candidate = " ".join(str(text or "").split()).strip(" ,;.")
    match = re.match(
        r"^(?:the\s+)?Schedule\s+(?P<label>[0-9]+[A-Za-z]*)"
        r"(?=$|[\s,;:.])",
        candidate,
        flags=re.I,
    )
    if match is None:
        return ""
    return f"Schedule {match.group('label')}"


def _parse_uk_relating_entry_anchor_list(anchors_text: str) -> tuple[str, ...]:
    """Parse a bounded ``sections 1, 2 and 3 of Act`` anchor list.

    The parser intentionally accepts only a shared section/paragraph-number
    list.  If the source does not expose that grammar, the caller leaves the
    instruction as a typed residual rather than splitting arbitrary prose on
    commas and risking a different legal target.
    """
    anchors = " ".join(str(anchors_text or "").split()).strip(" ,;.")
    match = re.fullmatch(
        r"(?P<kind>sections?|paragraphs?)\s+"
        r"(?P<numbers>[0-9A-Za-z(),\s&and-]{1,700}?)\s+of\s+"
        r"(?P<act>.+?)",
        anchors,
        flags=re.I,
    )
    if match is None:
        return ()
    kind = str(match.group("kind") or "section").lower()
    singular_kind = "paragraph" if kind.startswith("paragraph") else "section"
    numbers_text = str(match.group("numbers") or "")
    numbers = tuple(_UK_RELATING_ENTRY_NUMBER_RE.findall(numbers_text))
    if len(numbers) < 2:
        # This lane is specifically for a multi-entry instruction.  A
        # one-entry sentence has its own typed selector family.
        return ()
    act = _canonical_uk_relating_entry_act(str(match.group("act") or ""))
    if not act:
        return ()
    return tuple(f"{singular_kind} {number} of {act}" for number in numbers)


@dataclass(frozen=True, slots=True)
class UKTableReferenceGroup:
    """Typed source witness for a multi-reference table-cell substitution."""

    source_text: str
    anchors: tuple[str, ...]
    act: str


def _parse_uk_table_reference_group(original_text: str) -> UKTableReferenceGroup | None:
    """Parse a shared-act reference list into exact physical-cell anchors.

    The table source may say ``section 669 and 680 of the Taxes Act 1988``
    while the live table cells contain only ``section 669`` and ``section
    680``.  The shared-act list parser is deliberately reused here; if it
    cannot prove one common section/paragraph kind and one common Act, the
    caller keeps the original single-cell selector and replay will preserve a
    typed residual rather than guessing how to split prose.
    """
    source_text = " ".join(str(original_text or "").split()).strip(" ,;.")
    if not source_text:
        return None
    qualified_anchors = _parse_uk_relating_entry_anchor_list(source_text)
    if len(qualified_anchors) < 2:
        return None
    stems: list[str] = []
    acts: list[str] = []
    for qualified_anchor in qualified_anchors:
        stem = _uk_statutory_citation_stem(qualified_anchor)
        if not stem:
            return None
        act_match = re.fullmatch(
            r"(?:section|paragraph)\s+[0-9A-Za-z]+(?:\([^)]{1,80}\))*\s+of\s+(?P<act>.+)",
            qualified_anchor,
            flags=re.I,
        )
        if act_match is None:
            return None
        act = " ".join(str(act_match.group("act") or "").split()).strip(" ,;.")
        if not act:
            return None
        stems.append(stem)
        acts.append(act)
    if len(set(stem.casefold() for stem in stems)) != len(stems):
        # Duplicate source references are not a cell-group proof.  Leave the
        # instruction in the ordinary exact-preimage lane so replay can reject
        # it visibly instead of applying a duplicated replacement.
        return None
    normalized_acts = {act.casefold() for act in acts}
    if len(normalized_acts) != 1:
        return None
    return UKTableReferenceGroup(
        source_text=source_text,
        anchors=tuple(stems),
        act=acts[0],
    )


def _uk_table_entry_relating_cells_text_selector(
    *,
    target_ref: str,
    target: LegalAddress,
    extracted_text: str | None,
    source_names_containing_target: bool,
) -> dict[str, Any] | None:
    """Recognize a source-owned multi-cell column substitution.

    This is deliberately an inline *text* selector, not a row payload
    selector.  The source names the relation anchors and target column but
    does not carry replacement rows; replay must therefore resolve every row,
    verify all selected cell preimages, and replace only the target cells.
    """
    text = " ".join((extracted_text or "").split())
    match = _UK_RELATING_ENTRIES_COLUMN_SUBSTITUTION_RE.search(text)
    if match is None:
        return None
    relating_texts = _parse_uk_relating_entry_anchor_list(match.group("anchors") or "")
    column_index = _uk_ordinal_to_int(match.group("column_ordinal") or "")
    replacement = " ".join(str(match.group("replacement") or "").split()).strip()
    if len(relating_texts) < 2 or column_index is None or column_index < 1 or not replacement:
        return None
    return {
        "rule_id": UK_TABLE_ENTRY_RELATING_CELLS_TEXT_RULE_ID,
        "selector_mode": "unique_relating_cells",
        "relating_texts": relating_texts,
        # The drafting idiom says ``entries relating to`` rather than naming
        # the relation column.  Preserve that scope explicitly: replay scans
        # the named row's cells (including the target column) but never any
        # other table.
        "relation_scope": "row_any_cell",
        "column_index": column_index,
        "match_text": UK_TABLE_CELL_WHOLE_TEXT_SENTINEL,
        "replacement_text": replacement,
        "preimage_mode": "whole_cell_nonempty",
        "table_label": "",
        "original_target": legal_address_identity_token(target),
        "target_ref": target_ref,
        "source_names_containing_target": source_names_containing_target,
    }


def _uk_table_entry_inline_text_selector(
    *,
    target_ref: str,
    target: LegalAddress,
    extracted_text: str | None,
    extracted_el: ET._Element | None = None,
    source_root: ET._Element | None = None,
) -> dict[str, Any] | None:
    """Extract a deterministic base-table cell selector from inline table-entry wording."""
    text = " ".join((extracted_text or "").split())
    target_names_table = "table" in " ".join((target_ref, str(target))).lower()
    source_names_containing_target = _source_names_containing_target_for_table_cell(text, target)
    source_names_column = _source_names_table_column(text)
    if not text or (
        not target_names_table
        and "table" not in text.lower()
        and not source_names_column
    ):
        return None
    relating_cells_selector = _uk_table_entry_relating_cells_text_selector(
        target_ref=target_ref,
        target=target,
        extracted_text=text,
        source_names_containing_target=source_names_containing_target,
    )
    if relating_cells_selector is not None:
        return relating_cells_selector
    parent_relating_substitution = (
        _uk_source_parent_table_entry_relating_substitution_text_patch_claim(
            target_ref=target_ref,
            target=target,
            extracted_text=text,
            extracted_el=extracted_el,
            source_root=source_root,
            target_names_table=target_names_table,
            source_names_containing_target=source_names_containing_target,
            source_parent_id="",
        )
        if extracted_el is not None and source_root is not None
        else None
    )
    if parent_relating_substitution is not None:
        return parent_relating_substitution
    column_entry_patch = _uk_table_column_entry_text_patch_claim(
        target_ref=target_ref,
        target=target,
        extracted_text=text,
        extracted_el=extracted_el,
        source_root=source_root,
    )
    if column_entry_patch is not None:
        return {
            key: value
            for key, value in column_entry_patch.items()
            if key not in {"text_patch_original", "text_patch_replacement"}
        }
    table_entry_patch = _uk_table_entry_text_patch_claim(
        target_ref=target_ref,
        target=target,
        extracted_text=text,
    )
    if table_entry_patch is not None:
        return {
            key: value
            for key, value in table_entry_patch.items()
            if key not in {"text_patch_original", "text_patch_replacement"}
        }
    table_target_column_patch = _uk_table_target_column_text_patch_claim(
        target_ref=target_ref,
        target=target,
        extracted_text=text,
        extracted_el=extracted_el,
        source_root=source_root,
    )
    if table_target_column_patch is not None:
        return {
            key: value
            for key, value in table_target_column_patch.items()
            if key not in {"text_patch_original", "text_patch_replacement"}
        }
    fragments = parse_fragment_substitution(text)
    primary_fragment = fragments[0] if len(fragments) == 1 else None
    original_text = str(primary_fragment.get("original") or "") if primary_fragment is not None else ""
    heading_match = re.search(
        r"\bin\s+the\s+heading\s+of\s+the\s+"
        r"(?P<column>first|second|third|fourth|fifth|sixth|seventh|eighth|ninth|tenth|\d+(?:st|nd|rd|th)?)\s+"
        r"column\b",
        text,
        re.I,
    )
    if heading_match is not None and original_text:
        column_index = _uk_ordinal_to_int(heading_match.group("column"))
        if column_index is not None and column_index >= 1:
            return {
                "rule_id": UK_TABLE_COLUMN_HEADING_TEXT_RULE_ID,
                "selector_mode": "unique_column_text",
                "column_index": column_index,
                "match_text": original_text,
                "table_label": "",
                "original_target": legal_address_identity_token(target),
                "target_ref": target_ref,
            }
    row_column_match = re.search(
        r"\bin\s+row\s+(?P<row>\d+)\s+of\s+(?:the\s+)?table,\s+"
        r"in\s+(?:paragraph\s+\((?P<paragraph>[0-9A-Za-z]+)\)\s+of\s+)?"
        r"the\s+entry\s+in\s+(?:the\s+)?"
        r"(?P<column_ordinal>first|second|third|fourth|fifth|sixth|seventh|eighth|ninth|tenth)"
        r"\s+column\b",
        text,
        re.I,
    )
    if row_column_match is not None and original_text:
        try:
            row_index = int(row_column_match.group("row") or "0")
        except ValueError:
            row_index = 0
        column_index = _uk_ordinal_to_int(row_column_match.group("column_ordinal"))
        if row_index >= 1 and column_index is not None and column_index >= 1:
            return {
                "rule_id": UK_TABLE_ROW_COLUMN_TEXT_RULE_ID,
                "selector_mode": "unique_column_text",
                "column_index": column_index,
                "row_index": row_index,
                "row_index_mode": "first_column_label",
                "source_entry_paragraph_label": _clean_num(
                    row_column_match.group("paragraph") or ""
                ),
                "match_text": original_text,
                "table_label": "",
                "original_target": legal_address_identity_token(target),
                "target_ref": target_ref,
                "source_names_containing_target": source_names_containing_target,
            }
    source_table_relating_column_match = re.search(
        r"\bin\s+(?:the\s+)?"
        r"(?P<column_ordinal>first|second|third|fourth|fifth|sixth|seventh|eighth|ninth|tenth)"
        r"\s+column\s+of\s+(?:the\s+)?table"
        r"(?:\s+in\s+section\s+[0-9A-Za-z]+)?"
        r",?\s+in\s+the\s+entry\s+"
        r"(?:for|relating\s+to)\s+(?:the\s+)?(?P<relating>.*?),\s+"
        r"(?:after|for|omit|insert|[“\"'‘])\b",
        text,
        re.I,
    )
    if source_table_relating_column_match is not None:
        relating_text = " ".join(
            source_table_relating_column_match.group("relating").split()
        ).strip(" ,;.")
        column_index = _uk_ordinal_to_int(
            source_table_relating_column_match.group("column_ordinal")
        )
        if not original_text:
            quoted_match = re.search(r"[“\"'‘](?P<original>.*?)[”\"'’]", text)
            if quoted_match is not None:
                original_text = " ".join(
                    (quoted_match.group("original") or "").split()
                ).strip()
        if original_text and relating_text and column_index is not None and column_index >= 1:
            selector = {
                "rule_id": UK_TABLE_ENTRY_RELATING_COLUMN_TEXT_RULE_ID,
                "selector_mode": "unique_relating_cell",
                "relating_text": relating_text,
                "column_index": column_index,
                "table_label": "",
                "original_target": legal_address_identity_token(target),
                "target_ref": target_ref,
                "source_names_containing_target": source_names_containing_target,
            }
            cell_fragment = _relating_cell_for_substitute_fragment(text)
            if cell_fragment is not None:
                selector["match_text"] = cell_fragment["original"]
            elif original_text:
                # ``parse_fragment_substitution`` owns the typed quoted
                # preimage for the older ``for the words X ... substituted
                # the words Y`` drafting shell even when the narrower
                # relating-cell quote helper does not match its wording.
                selector["match_text"] = original_text
            if selector.get("match_text"):
                selector[
                    "source_relating_anchor_preimage_rule_id"
                ] = UK_TABLE_RELATING_ANCHOR_PREIMAGE_RULE_ID
            return selector
    relating_match = re.search(
        r"\bin\s+the\s+entry\s+relating\s+to\s+(?:the\s+)?(?P<relating>.*?)(?:,\s+for\b|,\s+after\b|,\s+omit\b|,\s+insert\b|$)",
        text,
        re.I,
    )
    if relating_match is not None and original_text:
        relating_text = " ".join(relating_match.group("relating").split()).strip(" ,;.")
        if relating_text:
            return {
                "rule_id": UK_TABLE_ENTRY_RELATING_TEXT_RULE_ID,
                "selector_mode": "unique_relating_text",
                "relating_text": relating_text,
                "match_text": original_text,
                "table_label": "",
                "original_target": legal_address_identity_token(target),
                "target_ref": target_ref,
                "source_names_containing_target": source_names_containing_target,
            }
    relating_column_match = re.search(
        r"\bin\s+the\s+entry\s+(?:for|relating\s+to)\s+(?:the\s+)?(?P<relating>.*?),\s+in\s+"
        r"(?:(?:the\s+)?(?P<column_ordinal>first|second|third|fourth|fifth|sixth|seventh|eighth|ninth|tenth)\s+column|"
        r"column\s+(?P<column_number>\d+))\b",
        text,
        re.I,
    )
    if relating_column_match is not None:
        relating_text = " ".join(relating_column_match.group("relating").split()).strip(" ,;.")
        column_token = relating_column_match.group("column_ordinal") or relating_column_match.group("column_number")
        column_index = _uk_ordinal_to_int(column_token or "")
        if relating_text and column_index is not None and column_index >= 1:
            selector = {
                "rule_id": UK_TABLE_ENTRY_RELATING_COLUMN_TEXT_RULE_ID,
                "selector_mode": "unique_relating_cell",
                "relating_text": relating_text,
                "column_index": column_index,
                "table_label": "",
                "original_target": legal_address_identity_token(target),
                "target_ref": target_ref,
                "source_names_containing_target": source_names_containing_target,
            }
            cell_fragment = _relating_cell_for_substitute_fragment(text)
            if cell_fragment is not None:
                selector["match_text"] = cell_fragment["original"]
            elif original_text:
                selector["match_text"] = original_text
            if selector.get("match_text"):
                selector[
                    "source_relating_anchor_preimage_rule_id"
                ] = UK_TABLE_RELATING_ANCHOR_PREIMAGE_RULE_ID
            return selector
    column_first_entry_for_match = re.search(
        r"\bin\s+(?:the\s+)?"
        r"(?:(?:the\s+)?(?P<column_ordinal>first|second|third|fourth|fifth|sixth|seventh|eighth|ninth|tenth)\s+column|"
        r"column\s+(?P<column_number>\d+))\s+of\s+(?:the\s+)?table\b"
        r".*?\bin\s+the\s+entry\s+for\s+(?:the\s+)?"
        r"(?P<relating>.*?)(?:,\s*)?\s+(?:after|omit|insert|for\s+[“\"'‘])\b",
        text,
        re.I,
    )
    if column_first_entry_for_match is not None:
        relating_text = " ".join(
            column_first_entry_for_match.group("relating").split()
        ).strip(" ,;.")
        column_token = (
            column_first_entry_for_match.group("column_ordinal")
            or column_first_entry_for_match.group("column_number")
        )
        column_index = _uk_ordinal_to_int(column_token or "")
        if relating_text and column_index is not None and column_index >= 1:
            return {
                "rule_id": UK_TABLE_ENTRY_FOR_COLUMN_TEXT_RULE_ID,
                "selector_mode": "unique_relating_cell",
                "relating_text": relating_text,
                "column_index": column_index,
                "table_label": "",
                "original_target": legal_address_identity_token(target),
                "target_ref": target_ref,
                "source_names_containing_target": source_names_containing_target,
            }
    entry_labels_column_match = re.search(
        r"\bin\s+entries\s+(?P<entries>[0-9A-Z]+(?:\s*(?:,|and)\s*[0-9A-Z]+)+),?\s+in\s+"
        r"(?:(?:the\s+)?(?P<column_ordinal>first|second|third|fourth|fifth|sixth|seventh|eighth|ninth|tenth)\s+column|"
        r"column\s+(?P<column_number>\d+))\b",
        text,
        re.I,
    )
    if entry_labels_column_match is not None:
        entry_labels = tuple(
            _clean_num(label)
            for label in re.split(r"\s*(?:,|and)\s*", entry_labels_column_match.group("entries"))
            if _clean_num(label)
        )
        column_token = (
            entry_labels_column_match.group("column_ordinal")
            or entry_labels_column_match.group("column_number")
        )
        column_index = _uk_ordinal_to_int(column_token or "")
        if len(entry_labels) >= 2 and column_index is not None and column_index >= 1:
            return {
                "rule_id": UK_TABLE_ENTRY_LABELS_COLUMN_TEXT_RULE_ID,
                "selector_mode": "unique_entry_cells",
                "entry_labels": entry_labels,
                "column_index": column_index,
                "table_label": "",
                "original_target": legal_address_identity_token(target),
                "target_ref": target_ref,
            }
    deictic_entry_column_match = re.search(
        r"\bin\s+that\s+entry,?\s+in\s+"
        r"(?:(?:the\s+)?(?P<column_ordinal>first|second|third|fourth|fifth|sixth|seventh|eighth|ninth|tenth)\s+column|"
        r"column\s+(?P<column_number>\d+))\b",
        text,
        re.I,
    )
    if deictic_entry_column_match is not None:
        column_token = (
            deictic_entry_column_match.group("column_ordinal")
            or deictic_entry_column_match.group("column_number")
        )
        column_index = _uk_ordinal_to_int(column_token or "")
        entry_context = _source_previous_table_entry_label_context(
            extracted_el=extracted_el,
            source_root=source_root,
            rule_id=UK_TABLE_ENTRY_DEICTIC_LABEL_COLUMN_TEXT_RULE_ID,
        )
        entry_label = _clean_num(entry_context.get("entry_label") or "")
        if entry_label and column_index is not None and column_index >= 1:
            return {
                "rule_id": UK_TABLE_ENTRY_DEICTIC_LABEL_COLUMN_TEXT_RULE_ID,
                "selector_mode": "unique_entry_cell",
                "entry_label": entry_label,
                "column_index": column_index,
                "table_label": "",
                "original_target": legal_address_identity_token(target),
                "target_ref": target_ref,
                **entry_context,
            }
    entry_column_match = re.search(
        r"\bin\s+entry\s+(?P<entry>[0-9A-Z]+),?\s+in\s+"
        r"(?:(?:the\s+)?(?P<column_ordinal>first|second|third|fourth|fifth|sixth|seventh|eighth|ninth|tenth)\s+column|"
        r"column\s+(?P<column_number>\d+))\b",
        text,
        re.I,
    )
    if entry_column_match is not None:
        entry_label = _clean_num(entry_column_match.group("entry"))
        column_token = entry_column_match.group("column_ordinal") or entry_column_match.group("column_number")
        column_index = _uk_ordinal_to_int(column_token or "")
        if entry_label and column_index is not None and column_index >= 1:
            return {
                "rule_id": UK_TABLE_ENTRY_LABEL_COLUMN_TEXT_RULE_ID,
                "selector_mode": "unique_entry_cell",
                "entry_label": entry_label,
                "column_index": column_index,
                "table_label": "",
                "original_target": legal_address_identity_token(target),
                "target_ref": target_ref,
            }
    entry_label_match = re.search(
        r"\bin\s+entry\s+(?P<entry>[0-9A-Z]+)\s+in\s+the\s+table\b",
        text,
        re.I,
    )
    if entry_label_match is not None and original_text:
        entry_label = _clean_num(entry_label_match.group("entry"))
        if entry_label:
            return {
                "rule_id": UK_TABLE_ENTRY_LABEL_TEXT_RULE_ID,
                "selector_mode": "unique_entry_text",
                "entry_label": entry_label,
                "match_text": original_text,
                "table_label": "",
                "original_target": legal_address_identity_token(target),
                "target_ref": target_ref,
            }
    match = re.search(
        r"\bin\s+the\s+(?P<column>first|second|third|fourth|fifth|sixth|seventh|eighth|ninth|tenth|\d+(?:st|nd|rd|th)?)\s+column,\s+"
        r"in\s+the\s+(?P<entry>first|second|third|fourth|fifth|sixth|seventh|eighth|ninth|tenth|\d+(?:st|nd|rd|th)?)\s+entry\s+"
        r"relating\s+to\s+(?:the\s+)?(?P<relating>.*?)(?:,\s+after\b|,\s+for\b|,\s+omit\b|,\s+insert\b|$)",
        text,
        re.I,
    )
    if match is None:
        return None
    column_index = _uk_ordinal_to_int(match.group("column"))
    entry_index = _uk_ordinal_to_int(match.group("entry"))
    relating_text = " ".join(match.group("relating").split()).strip(" ,;.")
    if column_index is None or entry_index is None or column_index < 1 or entry_index < 1 or not relating_text:
        return None
    table_match = re.search(r"\btable\s+([0-9A-Za-z]+)\b", target_ref, re.I)
    return {
        "rule_id": UK_TABLE_ENTRY_INLINE_TEXT_RULE_ID,
        "column_index": column_index,
        "entry_index": entry_index,
        "relating_text": relating_text,
        "table_label": table_match.group(1) if table_match is not None else "",
        "original_target": legal_address_identity_token(target),
        "target_ref": target_ref,
    }


def _uk_table_column_entry_text_patch_claim(
    *,
    target_ref: str,
    target: LegalAddress,
    extracted_text: str | None,
    extracted_el: ET._Element | None = None,
    source_root: ET._Element | None = None,
) -> dict[str, Any] | None:
    """Extract quoted table-column entry text patches without inventing rows."""
    text = " ".join((extracted_text or "").split())
    if not text:
        return None
    target_names_table = "table" in " ".join((target_ref, str(target))).lower()
    if not target_names_table and "table" not in text.lower():
        return None
    source_target_context = _source_or_parent_names_containing_target_for_table_cell(
        text=text,
        target=target,
        extracted_el=extracted_el,
        source_root=source_root,
    )
    source_names_containing_target = source_target_context.source_names_containing_target
    source_parent_id = source_target_context.source_parent_id
    if not target_names_table and not (
        "table" in text.lower() and source_names_containing_target
    ):
        return None
    column_match = re.search(
        r"\bin\s+(?:the\s+)?"
        r"(?:(?P<column_ordinal>first|second|third|fourth|fifth|sixth|seventh|eighth|ninth|tenth)\s+column|"
        r"column\s+(?P<column_number>\d+))\b",
        text,
        re.I,
    )
    if column_match is None:
        return None
    column_token = column_match.group("column_ordinal") or column_match.group("column_number")
    column_index = _uk_ordinal_to_int(column_token or "")
    if column_index is None or column_index < 1:
        return None
    quoted = r"[“\"'‘](?P<{name}>.*?)[”\"'’]"
    substitution_match = re.search(
        r"\bfor\s+(?:the\s+)?entry\s+"
        + quoted.format(name="original")
        + r"\s+(?:there\s+(?:is|are|shall\s+be)\s+substituted|substitute[ds]?)\s+"
        + r"(?:the\s+)?entry\s+"
        + quoted.format(name="replacement"),
        text,
        re.I,
    )
    if substitution_match is not None:
        original = " ".join(substitution_match.group("original").split()).strip()
        replacement = " ".join(substitution_match.group("replacement").split()).strip()
        if original and replacement:
            return {
                "rule_id": UK_TABLE_COLUMN_ENTRY_TEXT_RULE_ID,
                "selector_mode": "unique_column_text",
                "column_index": column_index,
                "match_text": original,
                "table_label": "",
                "original_target": legal_address_identity_token(target),
                "target_ref": target_ref,
                "source_names_containing_target": source_names_containing_target,
                "source_parent_id": source_parent_id,
                "table_column_entry_action": "replace_entry",
                "replacement_text": replacement,
                "text_patch_original": original,
                "text_patch_replacement": replacement,
            }
    return None


def _uk_table_column_entry_omission_text_patch_claim(
    *,
    target_ref: str,
    target: LegalAddress,
    extracted_text: str | None,
    extracted_el: ET._Element | None = None,
    source_root: ET._Element | None = None,
) -> dict[str, Any] | None:
    """Extract direct single-cell table-entry omissions without deleting rows."""
    text = " ".join((extracted_text or "").split())
    if not text:
        return None
    text_lower = text.casefold()
    target_names_table = "table" in " ".join((target_ref, str(target))).casefold()
    # The source/ancestor carrier resolver is expensive because it walks the
    # immutable source parent chain and normalizes each candidate's text.  Its
    # result can only authorize this family when the target itself names a
    # table, or when the child/source text names one (the final admission gate
    # below requires exactly that second condition).  Preserve the incumbent
    # false result for the proven-negative shape before touching source state;
    # this is a routing prefilter, not semantic authority (§1.11).
    if not target_names_table and "table" not in text_lower:
        return None
    source_target_context = _source_or_parent_names_containing_target_for_table_cell(
        text=text,
        target=target,
        extracted_el=extracted_el,
        source_root=source_root,
    )
    source_names_containing_target = source_target_context.source_names_containing_target
    source_parent_id = source_target_context.source_parent_id
    if not target_names_table and not ("table" in text_lower and source_names_containing_target):
        return None
    column = (
        r"(?:(?P<column_ordinal>first|second|third|fourth|fifth|sixth|seventh|eighth|ninth|tenth)"
        r"\s+column|column\s+(?P<column_number>\d+))"
    )
    entry = r"(?:entry\s+(?:relating\s+to|for)\s+(?P<entry>.*?))"
    patterns = (
        r"\bin\s+(?:the\s+)?" + column + r"(?:\s+of\s+(?:the\s+)?table)?\b"
        # Do not treat a comma inside a parenthesized section list as the end
        # of the relating entry (e.g. ``566(1), (2) or (2A)``).  A source
        # clause terminator is a full stop/semicolon or the end of the row;
        # later punctuation is retained in the typed full-cell preimage.
        r".*?\b(?:omit|repeal)\s+(?:the\s+)?" + entry + r"\s*(?:[.;]|$)",
        r"\bin\s+(?:the\s+)?" + column + r"(?:\s+of\s+(?:the\s+)?table)?\b"
        r".*?\b(?:the\s+)?" + entry + r"\s+(?:is|shall\s+be)\s+(?:omitted|repealed)\b",
    )
    match: re.Match[str] | None = None
    for pattern in patterns:
        match = re.search(pattern, text, flags=re.I)
        if match is not None:
            break
    if match is None:
        source_previous_column_claim = (
            _uk_source_previous_table_column_entry_omission_text_patch_claim(
                target_ref=target_ref,
                target=target,
                extracted_text=text,
                extracted_el=extracted_el,
                source_root=source_root,
                target_names_table=target_names_table,
                source_names_containing_target=source_names_containing_target,
                source_parent_id=source_parent_id,
            )
        )
        if source_previous_column_claim is not None:
            return source_previous_column_claim
        source_single_parent_claim = (
            _uk_source_parent_single_table_column_entry_omission_text_patch_claim(
                target_ref=target_ref,
                target=target,
                extracted_text=text,
                extracted_el=extracted_el,
                source_root=source_root,
                target_names_table=target_names_table,
                source_names_containing_target=source_names_containing_target,
                source_parent_id=source_parent_id,
            )
        )
        if source_single_parent_claim is not None:
            return source_single_parent_claim
        source_parent_claim = _uk_source_parent_table_column_entry_omission_text_patch_claim(
            target_ref=target_ref,
            target=target,
            extracted_text=text,
            extracted_el=extracted_el,
            source_root=source_root,
            target_names_table=target_names_table,
            source_names_containing_target=source_names_containing_target,
            source_parent_id=source_parent_id,
        )
        if source_parent_claim is not None:
            return source_parent_claim
        return _uk_source_parent_table_column_entry_omitted_child_fragment_claim(
            target_ref=target_ref,
            target=target,
            extracted_text=text,
            extracted_el=extracted_el,
            source_root=source_root,
            target_names_table=target_names_table,
            source_names_containing_target=source_names_containing_target,
            source_parent_id=source_parent_id,
        )
    # ``that Act`` is safe only when the source-local deictic resolver found a
    # named preceding Act.  The old unconditional rejection made the typed
    # witness emitted by the parent-scoped lanes unusable for the direct
    # single-entry form; the no-witness case must remain a residual.
    deictic_witness = _source_parent_deictic_table_witness(
        extracted_text=text,
        extracted_el=extracted_el,
        source_root=source_root,
    )
    if (
        _UK_THAT_ACT_SCHEDULE_COLUMN_RE.search(text)
        and deictic_witness is None
    ):
        return None
    if _UK_ENTRIES_RE.search(text):
        return None
    if not _UK_OMIT_REPEAL_VERB_RE.search(text):
        return None
    column_token = match.group("column_ordinal") or match.group("column_number")
    column_index = _uk_ordinal_to_int(column_token or "")
    entry_text = re.sub(
        r",?\s+and\s*$",
        "",
        " ".join((match.group("entry") or "").split()).strip(" ,;."),
        flags=re.I,
    ).strip(" ,;.")
    if column_index is None or column_index < 1 or not entry_text:
        return None
    if _UK_THAT_ACT_SCHEDULE_COLUMN_RE.search(entry_text):
        antecedent = str(
            (deictic_witness or {}).get("source_deictic_antecedent_text") or ""
        )
        # Resolve only the two Act forms witnessed by this source family.  The
        # result is still a full-cell selector and replay must find exactly one
        # live preimage; this normalization does not invent a row.
        if re.search(r"\bTaxes\s+Act\s+1988\b", antecedent, flags=re.I):
            entry_text = re.sub(
                r"\bthat\s+Act\b", "the Taxes Act 1988", entry_text, flags=re.I
            )
        elif re.search(
            r"\bIncome\s+and\s+Corporation\s+Taxes\s+Act\s+1988\b",
            antecedent,
            flags=re.I,
        ):
            entry_text = re.sub(r"\bthat\s+Act\b", "ICTA", entry_text, flags=re.I)
        else:
            return None
        entry_text = " ".join(entry_text.split()).strip(" ,;.")
        if not entry_text or _UK_THAT_ACT_SCHEDULE_COLUMN_RE.search(entry_text):
            return None
    return {
        "rule_id": UK_TABLE_COLUMN_ENTRY_OMISSION_TEXT_RULE_ID,
        "selector_mode": "unique_column_text",
        "column_index": column_index,
        "match_text": entry_text,
        "match_scope": "full_cell",
        "table_label": "",
        "original_target": legal_address_identity_token(target),
        "target_ref": target_ref,
        "source_names_containing_target": source_names_containing_target,
        "source_parent_id": source_parent_id,
        "table_column_entry_action": "delete_entry_text",
        "text_patch_original": entry_text,
        "text_patch_replacement": "",
        **(deictic_witness or {}),
    }


def _uk_source_previous_table_column_entry_omission_text_patch_claim(
    *,
    target_ref: str,
    target: LegalAddress,
    extracted_text: str,
    extracted_el: ET._Element | None,
    source_root: ET._Element | None,
    target_names_table: bool,
    source_names_containing_target: bool,
    source_parent_id: str,
) -> dict[str, Any] | None:
    """Resolve `in that column` from a previous sibling table instruction."""
    if extracted_el is None or not target_names_table:
        return None
    match = re.search(
        r"\bin\s+that\s+column,\s*(?:the\s+)?entry\s+"
        r"(?:relating\s+to|for)\s+(?P<entry>.+?)\s+"
        r"(?:shall\s+be|is|are)\s+(?:omitted|repealed)\b",
        extracted_text,
        flags=re.I,
    )
    if match is None:
        return None
    entry_text = " ".join((match.group("entry") or "").split()).strip(" ,;.")
    if (
        not entry_text
        or _UK_THAT_ACT_SCHEDULE_COLUMN_RE.search(entry_text)
    ):
        return None
    column_context = _source_previous_table_column_context(
        extracted_el=extracted_el,
        source_root=source_root,
        rule_id=UK_SOURCE_PREVIOUS_TABLE_COLUMN_ENTRY_OMISSION_TEXT_RULE_ID,
    )
    if column_context is None:
        return None
    return {
        "rule_id": UK_SOURCE_PREVIOUS_TABLE_COLUMN_ENTRY_OMISSION_TEXT_RULE_ID,
        "selector_mode": "unique_column_text",
        "column_index": column_context.column_index,
        "match_text": entry_text,
        "match_scope": "full_cell",
        "table_label": "",
        "original_target": legal_address_identity_token(target),
        "target_ref": target_ref,
        "source_names_containing_target": source_names_containing_target,
        "source_parent_id": source_parent_id,
        "table_column_entry_action": "delete_entry_text",
        "text_patch_original": entry_text,
        "text_patch_replacement": "",
        **column_context.selector_fields(),
    }


def _source_previous_table_column_context(
    *,
    extracted_el: ET._Element | None,
    source_root: ET._Element | None,
    rule_id: str,
) -> UKSourcePreviousTableColumnContext | None:
    """Return an explicit table column from a previous sibling source row."""
    ancestors = _source_ancestor_chain(source_root, extracted_el)
    if extracted_el is None or not ancestors:
        return None
    parent = ancestors[0]
    children = list(parent)
    extracted_id = extracted_el.get("id") or extracted_el.get("Id")
    extracted_index = -1
    for index, child in enumerate(children):
        if child is extracted_el or (extracted_id and child.get("id") == extracted_id):
            extracted_index = index
            break
    if extracted_index <= 0:
        return None
    for sibling in reversed(children[:extracted_index]):
        sibling_text = " ".join(_text_content(sibling).split())
        match = re.search(
            r"\bin\s+(?:the\s+)?"
            r"(?:(?P<column_ordinal>first|second|third|fourth|fifth|sixth|seventh|eighth|ninth|tenth)"
            r"\s+column|column\s+(?P<column_number>\d+))\b",
            sibling_text,
            flags=re.I,
        )
        if match is None:
            continue
        column_token = match.group("column_ordinal") or match.group("column_number")
        column_index = _uk_ordinal_to_int(column_token or "")
        if column_index is None or column_index < 1:
            continue
        return UKSourcePreviousTableColumnContext(
            column_index=column_index,
            source_sibling_label=_clean_num(_direct_structural_num(sibling)),
            source_sibling_id=str(sibling.get("id") or sibling.get("Id") or ""),
            rule_id=rule_id,
        )
    return None


def _uk_source_parent_single_table_column_entry_omission_text_patch_claim(
    *,
    target_ref: str,
    target: LegalAddress,
    extracted_text: str,
    extracted_el: ET._Element | None,
    source_root: ET._Element | None,
    target_names_table: bool,
    source_names_containing_target: bool,
    source_parent_id: str,
) -> dict[str, Any] | None:
    """Extract a singular child omission governed by a parent column clause.

    A common XML shape carries the table carrier and column only on a parent
    row (``in the first column of the Table—``), while each child row says
    simply ``omit the entry relating to X``.  The child text is the complete
    source action; the parent contributes only the explicit column scope.  We
    therefore admit this lane only when both pieces are present in the same
    source ancestor chain and retain the parent as a witness.
    """
    if extracted_el is None:
        return None
    deictic_witness = _source_parent_deictic_table_witness(
        extracted_text=extracted_text,
        extracted_el=extracted_el,
        source_root=source_root,
    )
    if (
        _UK_THAT_ACT_SCHEDULE_COLUMN_RE.search(extracted_text)
        and deictic_witness is None
    ):
        return None
    child_text = _strip_source_row_leading_label(extracted_text, extracted_el).strip()
    match = _UK_SOURCE_PARENT_SINGLE_TABLE_COLUMN_ENTRY_OMISSION_RE.search(child_text)
    if match is None:
        return None
    entry_text = " ".join((match.group("entry") or "").split()).strip(" ,;.")
    if (
        not entry_text
        or (
            _UK_THAT_ACT_SCHEDULE_COLUMN_RE.search(entry_text)
            and deictic_witness is None
        )
    ):
        return None
    for ancestor in _source_ancestor_chain(source_root, extracted_el):
        lead_text = _source_local_instruction_text_for_carried_payload(ancestor)
        lead_text = " ".join(str(lead_text or "").split()).strip()
        if not lead_text or "table" not in lead_text.lower():
            continue
        parent_names_target = _source_names_containing_target_for_table_cell(
            _normalized_element_text(ancestor),
            target,
        )
        if not target_names_table and not parent_names_target:
            continue
        column_match = _UK_SOURCE_PARENT_SINGLE_TABLE_COLUMN_RE.search(lead_text)
        if column_match is None:
            continue
        column_token = (
            column_match.group("column_ordinal")
            or column_match.group("column_number")
        )
        column_index = _uk_ordinal_to_int(column_token or "")
        if column_index is None or column_index < 1:
            continue
        resolved_parent_id = str(
            ancestor.get("id") or ancestor.get("eId") or source_parent_id
        )
        return {
            "rule_id": UK_SOURCE_PARENT_SINGLE_TABLE_COLUMN_ENTRY_OMISSION_TEXT_RULE_ID,
            "selector_mode": "unique_column_text",
            "column_index": column_index,
            "match_text": entry_text,
            "match_scope": "full_cell",
            "table_label": "",
            "original_target": legal_address_identity_token(target),
            "target_ref": target_ref,
            "source_names_containing_target": source_names_containing_target
            or parent_names_target,
            "source_parent_id": resolved_parent_id,
            "source_parent_instruction": lead_text,
            "source_parent_mode": "single_entry_relating_to",
            "table_column_entry_action": "delete_entry_text",
            "text_patch_original": entry_text,
            "text_patch_replacement": "",
            **(deictic_witness or {}),
        }
    return None


def _uk_source_parent_table_entry_relating_substitution_text_patch_claim(
    *,
    target_ref: str,
    target: LegalAddress,
    extracted_text: str,
    extracted_el: ET._Element | None,
    source_root: ET._Element | None,
    target_names_table: bool,
    source_names_containing_target: bool,
    source_parent_id: str,
) -> dict[str, Any] | None:
    """Extract a child substitution owned by a source parent column clause.

    The UK XML for a table amendment often stores ``In the first column—`` on
    a parent ``P2para`` and the executable child only says ``for the entry
    relating to X substitute “Y”``.  The parent is admitted only with a
    separate ancestor witness naming the affected section's Table; the child
    supplies the row relation and replacement.  Replay receives a typed
    whole-cell preimage marker so it cannot turn the child fragment into a
    broad host-text replacement.
    """
    if extracted_el is None or source_root is None:
        return None
    child_text = _strip_source_row_leading_label(extracted_text, extracted_el).strip()
    match = _UK_SOURCE_PARENT_TABLE_ENTRY_RELATING_SUBSTITUTION_RE.search(child_text)
    if match is None:
        return None
    source_relating_text = " ".join(str(match.group("relating") or "").split()).strip(
        " ,;."
    )
    replacement = " ".join(str(match.group("replacement") or "").split()).strip()
    if not source_relating_text or not replacement:
        return None

    deictic_witness = _source_parent_deictic_table_witness(
        extracted_text=extracted_text,
        extracted_el=extracted_el,
        source_root=source_root,
    )
    if (
        _UK_THAT_ACT_SCHEDULE_COLUMN_RE.search(source_relating_text)
        and deictic_witness is None
    ):
        return None

    # Keep the source spelling as evidence, but normalize only named UK Act
    # aliases that the live table conventionally abbreviates.  A deictic
    # ``that Act`` is normalized only when the source-local preceding sibling
    # names the corresponding Act; otherwise this lane remains blocked.
    relating_text = source_relating_text
    relating_text = re.sub(
        r"\bthe\s+Income\s+and\s+Corporation\s+Taxes\s+Act\s+1988\b",
        "ICTA",
        relating_text,
        flags=re.I,
    )
    relating_text = re.sub(
        r"\bthe\s+Finance\s+Act\s+1989\b",
        "FA 1989",
        relating_text,
        flags=re.I,
    )
    if re.search(r"\bthat\s+Act\b", relating_text, flags=re.I):
        antecedent = str((deictic_witness or {}).get("source_deictic_antecedent_text") or "")
        if re.search(
            r"\bIncome\s+and\s+Corporation\s+Taxes\s+Act\s+1988\b",
            antecedent,
            flags=re.I,
        ):
            relating_text = re.sub(r"\bthat\s+Act\b", "ICTA", relating_text, flags=re.I)
        else:
            return None
    relating_text = " ".join(relating_text.split()).strip(" ,;.")
    if not relating_text:
        return None

    ancestors = _source_ancestor_chain(source_root, extracted_el)
    table_witness: tuple[ET._Element, str] | None = None
    table_witness_with_id: tuple[ET._Element, str] | None = None
    for ancestor in ancestors:
        ancestor_text = _normalized_element_text(ancestor)
        if (
            "table" in ancestor_text.lower()
            and _source_names_containing_target_for_table_cell(ancestor_text, target)
        ):
            if table_witness is None:
                table_witness = (ancestor, ancestor_text)
            if ancestor.get("id") or ancestor.get("eId"):
                table_witness_with_id = (ancestor, ancestor_text)
                break
    if table_witness_with_id is not None:
        table_witness = table_witness_with_id
    if table_witness is not None and not (
        table_witness[0].get("id") or table_witness[0].get("eId")
    ) and (source_root.get("id") or source_root.get("eId")):
        source_root_text = _normalized_element_text(source_root)
        if (
            "table" in source_root_text.lower()
            and _source_names_containing_target_for_table_cell(source_root_text, target)
        ):
            table_witness = (source_root, source_root_text)
    if table_witness is None:
        source_root_text = _normalized_element_text(source_root)
        if (
            "table" in source_root_text.lower()
            and _source_names_containing_target_for_table_cell(source_root_text, target)
        ):
            table_witness = (source_root, source_root_text)
    if table_witness is None or not (target_names_table or source_names_containing_target):
        return None

    for ancestor in ancestors:
        parent_instruction = _source_local_instruction_text_for_carried_payload(ancestor)
        parent_instruction = " ".join(str(parent_instruction or "").split()).strip()
        if not parent_instruction:
            continue
        column_match = _UK_SOURCE_PARENT_TABLE_COLUMN_RE.search(parent_instruction)
        if column_match is None:
            continue
        column_token = (
            column_match.group("column_ordinal")
            or column_match.group("column_number")
        )
        column_index = _uk_ordinal_to_int(column_token or "")
        if column_index is None or column_index < 1:
            continue
        witness_ancestor, witness_text = table_witness
        resolved_parent_id = str(
            ancestor.get("id")
            or ancestor.get("eId")
            or source_parent_id
        )
        return {
            "rule_id": UK_SOURCE_PARENT_TABLE_ENTRY_RELATING_SUBSTITUTION_TEXT_RULE_ID,
            "selector_mode": "unique_relating_cell",
            "column_index": column_index,
            "relating_text": relating_text,
            "source_relating_text": source_relating_text,
            "match_text": UK_TABLE_CELL_WHOLE_TEXT_SENTINEL,
            "match_scope": "full_cell",
            "preimage_mode": "whole_cell_nonempty",
            "replacement_text": replacement,
            "table_label": "",
            "original_target": legal_address_identity_token(target),
            "target_ref": target_ref,
            "source_names_containing_target": source_names_containing_target,
            "source_parent_id": resolved_parent_id,
            "source_parent_instruction": parent_instruction,
            "source_parent_mode": "single_entry_relating_to",
            "source_table_witness_id": str(
                witness_ancestor.get("id") or witness_ancestor.get("eId") or ""
            ),
            "source_table_witness_text": witness_text[:500],
            "table_column_entry_action": "replace_entry",
            "text_patch_original": UK_TABLE_CELL_WHOLE_TEXT_SENTINEL,
            "text_patch_replacement": replacement,
            **(deictic_witness or {}),
        }
    return None


def _uk_source_parent_table_column_entry_omission_text_patch_claim(
    *,
    target_ref: str,
    target: LegalAddress,
    extracted_text: str,
    extracted_el: ET._Element | None,
    source_root: ET._Element | None,
    target_names_table: bool,
    source_names_containing_target: bool,
    source_parent_id: str,
) -> dict[str, Any] | None:
    """Extract one child row from a parent `omit the entries relating to-` group."""
    deictic_witness = _source_parent_deictic_table_witness(
        extracted_text=extracted_text,
        extracted_el=extracted_el,
        source_root=source_root,
    )
    if extracted_el is None or (
        _UK_THAT_ACT_SCHEDULE_COLUMN_RE.search(extracted_text)
        and deictic_witness is None
    ):
        return None
    entry_text = _strip_source_row_leading_label(extracted_text, extracted_el).strip(" ,;.")
    if (
        not entry_text
        or _UK_TABLE_TEXT_MUTATION_VERB_RE.search(entry_text)
        or (
            _UK_THAT_ACT_SCHEDULE_COLUMN_RE.search(entry_text)
            and deictic_witness is None
        )
    ):
        return None
    for ancestor in _source_ancestor_chain(source_root, extracted_el):
        lead_text = " ".join(
            (
                _source_local_instruction_text_for_carried_payload(ancestor)
                or _source_text_before_extracted_child(ancestor, extracted_el)
            ).split()
        ).strip()
        if not lead_text:
            continue
        parent_names_target = _source_names_containing_target_for_table_cell(
            _normalized_element_text(ancestor),
            target,
        )
        if not target_names_table and not parent_names_target:
            continue
        # Substring fast-guard: "entries relating to" is required by both
        # alternatives.  Eliminates the regex walk for the vast majority of
        # lead_text inputs.  .lower() computed once here (conservative — the
        # substring is load-bearing in the pattern semantic).
        if "entries relating to" not in lead_text.lower():
            continue
        # Two separate patterns to kill the alternation cross-product that
        # produced 6.8 ms/call backtracking on non-matching inputs
        # (ukpga/1970/9).  Try the "in column … omit entries" form first,
        # then the "omit from column … entries" form.
        match = _UK_COLUMN_OMIT_ENTRIES_RELATING_RE.search(lead_text)
        if match is None:
            match = _UK_OMIT_FROM_COLUMN_ENTRIES_RELATING_RE.search(lead_text)
        if match is None:
            continue
        gd = match.groupdict()
        column_token = (
            gd.get("column_ordinal")
            or gd.get("column_number")
            or gd.get("from_column_ordinal")
            or gd.get("from_column_number")
        )
        column_index = _uk_ordinal_to_int(column_token or "")
        if column_index is None or column_index < 1:
            continue
        resolved_parent_id = str(ancestor.get("id") or ancestor.get("eId") or source_parent_id)
        return {
            "rule_id": UK_SOURCE_PARENT_TABLE_COLUMN_ENTRY_OMISSION_TEXT_RULE_ID,
            "selector_mode": "unique_column_text",
            "column_index": column_index,
            "match_text": entry_text,
            "match_scope": "full_cell",
            "table_label": "",
            "original_target": legal_address_identity_token(target),
            "target_ref": target_ref,
            "source_names_containing_target": source_names_containing_target or parent_names_target,
            "source_parent_id": resolved_parent_id,
            "source_parent_instruction": lead_text,
            "source_parent_mode": "grouped_entries_relating_to",
            "table_column_entry_action": "delete_entry_text",
            "text_patch_original": entry_text,
            "text_patch_replacement": "",
            **(deictic_witness or {}),
        }
    return None


def _uk_source_parent_table_column_entry_omitted_child_fragment_claim(
    *,
    target_ref: str,
    target: LegalAddress,
    extracted_text: str,
    extracted_el: ET._Element | None,
    source_root: ET._Element | None,
    target_names_table: bool,
    source_names_containing_target: bool,
    source_parent_id: str,
) -> dict[str, Any] | None:
    """Extract child fragments governed by a parent `shall be omitted` sentence."""
    deictic_witness = _source_parent_deictic_table_witness(
        extracted_text=extracted_text,
        extracted_el=extracted_el,
        source_root=source_root,
    )
    if deictic_witness is None:
        deictic_witness = _source_parent_deictic_schedule_witness(
            extracted_el=extracted_el,
            source_root=source_root,
        )
    if extracted_el is None or (
        _UK_THAT_ACT_SCHEDULE_COLUMN_RE.search(extracted_text)
        and deictic_witness is None
    ):
        return None
    child_text = _strip_source_row_leading_label(extracted_text, extracted_el).strip(" ,;.")
    if (
        not child_text
        or _UK_TABLE_TEXT_MUTATION_VERB_RE.search(child_text)
        or (
            _UK_THAT_ACT_SCHEDULE_COLUMN_RE.search(child_text)
            and deictic_witness is None
        )
    ):
        return None
    column = (
        r"(?:(?P<column_ordinal>first|second|third|fourth|fifth|sixth|seventh|eighth|ninth|tenth)"
        r"\s+column|column\s+(?P<column_number>\d+))"
    )
    match = re.search(
        r"\bin\s+(?:the\s+)?"
        + column
        + r"(?:\s+of\s+(?:the\s+)?table)?\b,\s*(?:the\s+)?entry\s+"
        r"(?:relating\s+to|for)\s+(?P<entry>.+)$",
        child_text,
        flags=re.I,
    )
    if match is None:
        return None
    column_token = match.group("column_ordinal") or match.group("column_number")
    column_index = _uk_ordinal_to_int(column_token or "")
    entry_text = re.sub(
        r",?\s+and\s*$",
        "",
        " ".join((match.group("entry") or "").split()).strip(" ,;."),
        flags=re.I,
    ).strip(" ,;.")
    if (
        column_index is None
        or column_index < 1
        or not entry_text
        or (
            _UK_THAT_ACT_SCHEDULE_COLUMN_RE.search(entry_text)
            and deictic_witness is None
        )
    ):
        return None
    if re.search(r"\bthat\s+Schedule\b", entry_text, flags=re.I):
        # ``that Schedule`` is admitted only with a preceding, source-local
        # Schedule witness.  Keep the original surface in the carried source
        # text, but normalize the typed preimage to the witnessed reference so
        # replay can resolve the exact historical cell without re-reading raw
        # prose later in the pipeline.
        if (
            deictic_witness is None
            or str(deictic_witness.get("source_deictic_antecedent_kind") or "")
            != "schedule"
        ):
            return None
        reference = str(
            deictic_witness.get("source_deictic_reference") or ""
        ).strip()
        if not reference:
            return None
        entry_text = re.sub(
            r"\bthat\s+Schedule\b",
            reference,
            entry_text,
            flags=re.I,
        )
        entry_text = " ".join(entry_text.split()).strip(" ,;.")
        if not entry_text or re.search(r"\bthat\s+Schedule\b", entry_text, flags=re.I):
            return None
    ancestors = _source_ancestor_chain(source_root, extracted_el)
    omission_parent: tuple[ET._Element, str] | None = None
    if target_names_table or source_names_containing_target:
        for ancestor in ancestors:
            instruction = _source_local_instruction_text_for_carried_payload(ancestor)
            if not instruction:
                instruction = _source_text_before_extracted_child(ancestor, extracted_el)
            instruction = " ".join(str(instruction or "").split()).strip()
            if _SOURCE_PARENT_OMIT_FOLLOWING_PROVISIONS_RE.search(instruction):
                omission_parent = (ancestor, instruction)
                break
    for ancestor in ancestors:
        parent_text = _normalized_element_text(ancestor)
        parent_names_target = _source_names_containing_target_for_table_cell(parent_text, target)
        if not target_names_table and not parent_names_target:
            continue
        child_index = parent_text.find(child_text)
        if child_index < 0:
            continue
        suffix = parent_text[child_index : child_index + 1000]
        suffix_proves_omission = _UK_OMISSION_SUFFIX_RE.search(suffix) is not None
        if not suffix_proves_omission and omission_parent is None:
            continue
        claim_parent, claim_instruction = (
            omission_parent if omission_parent is not None else (ancestor, parent_text[:500])
        )
        resolved_parent_id = str(
            claim_parent.get("id") or claim_parent.get("eId") or source_parent_id
        )
        return {
            "rule_id": UK_SOURCE_PARENT_TABLE_COLUMN_ENTRY_OMISSION_TEXT_RULE_ID,
            "selector_mode": "unique_column_text",
            "column_index": column_index,
            "match_text": entry_text,
            "match_scope": "full_cell",
            "table_label": "",
            "original_target": legal_address_identity_token(target),
            "target_ref": target_ref,
            "source_names_containing_target": source_names_containing_target or parent_names_target,
            "source_parent_id": resolved_parent_id,
            "source_parent_instruction": claim_instruction[:500],
            "source_parent_mode": (
                "omitted_following_provisions"
                if omission_parent is not None and not suffix_proves_omission
                else "omitted_child_fragment"
            ),
            "table_column_entry_action": "delete_entry_text",
                "text_patch_original": entry_text,
                "text_patch_replacement": "",
                **(deictic_witness or {}),
            }
    return None


def _strip_source_row_leading_label(text: str, extracted_el: ET._Element) -> str:
    label = ""
    for child in extracted_el:
        if _tag(child) == "Pnumber":
            label = " ".join(_text_content(child).split()).strip()
            break
    stripped = " ".join(text.split()).strip()
    if label:
        while stripped.lower().startswith(label.lower()):
            remainder = stripped[len(label) :]
            if remainder and not remainder[0].isspace():
                break
            next_stripped = remainder.strip()
            if next_stripped == stripped:
                break
            stripped = next_stripped
        if stripped:
            return stripped
    return re.sub(r"^\s*(?:[a-z]|[ivxlcdm]+|\d+)\s+", "", stripped, count=1, flags=re.I)


def _uk_table_entry_text_patch_claim(
    *,
    target_ref: str,
    target: LegalAddress,
    extracted_text: str | None,
) -> dict[str, Any] | None:
    """Extract a quoted table-entry replacement without assuming a column."""
    text = " ".join((extracted_text or "").split())
    if not text:
        return None
    target_names_table = "table" in " ".join((target_ref, str(target))).lower()
    if not target_names_table:
        return None
    if re.search(r"\bcolumn\b", text, re.I) is not None:
        return None
    quoted = r"[“\"'‘](?P<{name}>.*?)[”\"'’]"
    substitution_match = re.search(
        r"\bfor\s+(?:the\s+)?entry\s+"
        + quoted.format(name="original")
        + r"\s+(?:there\s+(?:is|are|shall\s+be)\s+substituted|substitute[ds]?)\s+"
        + quoted.format(name="replacement"),
        text,
        re.I,
    )
    if substitution_match is None:
        return None
    original = " ".join(substitution_match.group("original").split()).strip()
    replacement = " ".join(substitution_match.group("replacement").split()).strip()
    if not original or not replacement:
        return None
    return {
        "rule_id": UK_TABLE_ENTRY_TEXT_RULE_ID,
        "selector_mode": "unique_table_text",
        "match_text": original,
        "replacement_text": replacement,
        "table_entry_action": "replace_entry_text",
        "original_target": legal_address_identity_token(target),
        "target_ref": target_ref,
        "text_patch_original": original,
        "text_patch_replacement": replacement,
    }


def _uk_table_target_column_text_patch_claim(
    *,
    target_ref: str,
    target: LegalAddress,
    extracted_text: str | None,
    extracted_el: ET._Element | None = None,
    source_root: ET._Element | None = None,
) -> dict[str, Any] | None:
    """Extract quoted text patches scoped only to one named table column."""
    text = " ".join((extracted_text or "").split())
    if not text:
        return None
    instruction_surface = _source_instruction_surface(text)
    target_names_table = "table" in " ".join((target_ref, str(target))).lower()
    source_names_column = _source_names_table_column(text)
    column_only_metadata_target = (
        source_names_column
        and _addr_leaf_kind(target) in {"section", "subsection", "paragraph", "schedule", "part"}
    )
    if (
        not target_names_table
        and "table" not in instruction_surface.lower()
        and not column_only_metadata_target
    ):
        return None
    source_target_context = _source_or_parent_names_containing_target_for_table_cell(
        text=text,
        target=target,
        extracted_el=extracted_el,
        source_root=source_root,
    )
    source_names_containing_target = source_target_context.source_names_containing_target
    source_parent_id = source_target_context.source_parent_id
    if not target_names_table and not (
        ("table" in instruction_surface.lower() and source_names_containing_target)
        or column_only_metadata_target
    ):
        return None
    if _UK_ENTRY_OR_ENTRIES_RE.search(text):
        return None
    column_match = re.search(
        r"\bin\s+(?:the\s+)?"
        r"(?:(?P<column_ordinal>first|second|third|fourth|fifth|sixth|seventh|eighth|ninth|tenth)\s+column|"
        r"column\s+(?P<column_number>\d+))\b",
        text,
        re.I,
    )
    if column_match is None:
        return None
    column_token = column_match.group("column_ordinal") or column_match.group("column_number")
    column_index = _uk_ordinal_to_int(column_token or "")
    if column_index is None or column_index < 1:
        return None
    references_match = _UK_TABLE_COLUMN_REFERENCES_SUBSTITUTION_RE.search(text)
    if references_match is not None:
        original = " ".join(references_match.group("original").split()).strip(" ,;.")
        replacement = " ".join(references_match.group("replacement").split()).strip()
    else:
        fragments = parse_fragment_substitution(text)
        original = str(fragments[0].get("original") or "").strip() if len(fragments) == 1 else ""
        replacement = str(fragments[0].get("replacement") or "").strip() if len(fragments) == 1 else ""
    table_column_text_action = (
        "delete_text"
        if original
        and replacement == ""
        and re.search(r"\b(?:omit|omitted|delete|deleted)\b", text, re.I)
        else "replace_text"
    )
    if not original:
        quoted = _UK_NAMED_QUOTED_PAYLOAD_PATTERN
        words_before_column_match = re.search(
            r"\bfor\s+(?:the\s+)?words?\s+"
            + quoted.format(name="original")
            + r"\s+in\s+(?:the\s+)?(?:(?:first|second|third|fourth|fifth|sixth|seventh|eighth|ninth|tenth)\s+column|column\s+\d+)\s+of\s+(?:the\s+)?Table\s+"
            + r"(?:there\s+(?:is|are|shall\s+be)\s+substituted|substitute[ds]?)\s+"
            + quoted.format(name="replacement"),
            text,
            re.I,
        )
        if words_before_column_match is not None:
            original = " ".join(words_before_column_match.group("original").split()).strip()
            replacement = " ".join(words_before_column_match.group("replacement").split()).strip()
    if not original:
        quoted_omission_match = re.search(
            r"\b(?:omit|delete)\s+[“\"'‘](?P<original>.*?)[”\"'’]",
            text,
            re.I,
        )
        passive_omission_match = re.search(
            r"[“\"'‘](?P<original>.*?)[”\"'’]\s+"
            r"(?:is|are|shall\s+be)\s+(?:omitted|deleted)",
            text,
            re.I,
        )
        omit_match = quoted_omission_match or passive_omission_match
        if omit_match is not None:
            original = " ".join(
                (omit_match.group("original") or "").split()
            ).strip()
            replacement = ""
            table_column_text_action = "delete_text"
    if not original or (not replacement and table_column_text_action != "delete_text"):
        return None
    reference_group = (
        _parse_uk_table_reference_group(original)
        if references_match is not None
        else None
    )
    if reference_group is not None and replacement:
        # The source parser has proved a shared-act reference list.  Preserve
        # the original wording as evidence, but carry only the typed citation
        # stems to replay: the enacted table commonly stores each reference in
        # a separate cell without the Act tail.  Replay resolves every named
        # row and performs an all-or-nothing whole-cell preimage check.
        return {
            "rule_id": UK_TABLE_REFERENCE_GROUP_CELLS_TEXT_RULE_ID,
            "selector_mode": "unique_relating_cells",
            "relating_texts": reference_group.anchors,
            # ``references to`` names the cells in the stated column.  Search
            # that exact physical column rather than letting a citation in a
            # sibling consequence cell authorize the row.
            "relation_scope": "column",
            "relation_column_index": column_index,
            "column_index": column_index,
            "match_text": UK_TABLE_CELL_WHOLE_TEXT_SENTINEL,
            "preimage_mode": "whole_cell_nonempty",
            "replacement_text": replacement,
            "source_reference_group": True,
            "source_reference_group_text": reference_group.source_text,
            "source_reference_group_act": reference_group.act,
            "table_label": "",
            "original_target": legal_address_identity_token(target),
            "target_ref": target_ref,
            "source_names_containing_target": source_names_containing_target,
            "source_parent_id": source_parent_id,
            "table_column_text_action": "replace_reference_group",
            "text_patch_original": original,
            "text_patch_replacement": replacement,
        }
    return {
        "rule_id": UK_TABLE_COLUMN_TEXT_PATCH_RULE_ID,
        "selector_mode": "unique_column_text",
        "column_index": column_index,
        "match_text": original,
        "table_label": "",
        "original_target": legal_address_identity_token(target),
        "target_ref": target_ref,
        "source_names_containing_target": source_names_containing_target,
        "source_parent_id": source_parent_id,
        **(
            {
                "source_context": "metadata_target_column_only",
            }
            if column_only_metadata_target and "table" not in text.lower()
            else {}
        ),
        "table_column_text_action": table_column_text_action,
        "replacement_text": replacement,
        "text_patch_original": original,
        "text_patch_replacement": replacement,
    }


def _source_parent_table_end_insert_context(
    *,
    extracted_el: ET._Element,
    source_root: ET._Element,
    extracted_text: str,
) -> tuple[str, str, str] | None:
    """Recover a table-column end-insert instruction owning a payload list.

    UK source XML commonly puts the operative sentence on a parent ``P1para``
    and leaves a ``BlockAmendment`` with only the inserted ``P2para`` rows.
    The ordinary payload-only path intentionally refuses to infer a table
    placement from that fragment.  This helper admits only the narrow,
    source-owned ``at the end of <column> of the table add/insert`` shape, so
    the existing row-list selector can consume the parent instruction and
    still validate the payload shape.
    """
    if not extracted_text or _tag(extracted_el) not in {"BlockAmendment", "InlineAmendment"}:
        return None
    ancestors = _source_ancestor_chain(source_root, extracted_el)
    if not ancestors:
        return None
    for ancestor_index, ancestor in enumerate(ancestors):
        instruction = _source_local_instruction_text_for_carried_payload(ancestor)
        if not instruction:
            instruction = _source_text_before_extracted_child(ancestor, extracted_el)
        instruction = " ".join(str(instruction or "").split()).strip()
        if not instruction:
            continue
        # The nearest non-empty source instruction owns the carried payload.
        # Do not search a broad Part/Body ancestor after a nearer provision-level
        # instruction failed the exact table-column shape: an enclosing Act can
        # contain unrelated table amendments, and admitting one here would
        # silently reroute a normal structural insert into the table lane.
        if "table" not in instruction.lower():
            return None
        match = _SOURCE_PARENT_TABLE_COLUMN_END_INSERT_RE.search(instruction)
        source_parent_mode = "table_column_end_insert"
        if match is None:
            match = _SOURCE_PARENT_TABLE_COLUMN_INSERT_AT_END_RE.search(instruction)
        if match is None:
            match = _SOURCE_PARENT_TABLE_LEADING_COLUMN_END_INSERT_RE.search(instruction)
            source_parent_mode = "table_leading_column_end_insert"
        if match is None:
            match = _SOURCE_PARENT_TABLE_END_INSERT_RE.search(instruction)
            source_parent_mode = "table_end_insert"
        if match is None:
            return None
        # The parent helper may return the whole ``P1para`` text, including
        # the payload children.  Keep only the operative lead before joining
        # it to the extracted payload so the selector cannot duplicate rows.
        instruction_surface = instruction
        instruction = instruction_surface[: match.end()].strip()
        trailing = (
            instruction_surface[match.end() :].lstrip()
            if match.end() < len(instruction_surface)
            else ""
        )
        if trailing.startswith(("—", "–", "-")):
            instruction = f"{instruction}{trailing[0]}"
        parent_id = str(ancestor.get("id") or ancestor.get("eId") or "")
        if not parent_id:
            parent_id = next(
                (
                    str(candidate.get("id") or candidate.get("eId"))
                    for candidate in ancestors[ancestor_index + 1 :]
                    if candidate.get("id") or candidate.get("eId")
                ),
                "",
            )
        return instruction, parent_id, source_parent_mode
    return None


def _source_parent_deictic_act_witness(
    *,
    extracted_el: ET._Element | None,
    source_root: ET._Element | None,
) -> dict[str, str] | None:
    """Return a direct preceding sibling that resolves ``that Act``.

    A deictic table row is admissible only when the same source container has
    already named the Act in an immediately preceding row.  This keeps the
    recovery source-local: an unrelated outer paragraph or a bare synthetic
    ``that Act`` fragment cannot authorize a cell mutation.
    """
    if extracted_el is None or source_root is None:
        return None
    for ancestor in _source_ancestor_chain(source_root, extracted_el):
        children = list(ancestor)
        if extracted_el not in children:
            continue
        # ``that Act`` is resolved against the nearest preceding named Act in
        # the same source container.  Walking from the beginning lets an
        # earlier carrier such as ``Taxes Management Act 1970`` hijack a later
        # clause whose immediately preceding sibling names ``Taxes Act 1988``;
        # that turns a valid deictic table entry into a false residual.
        for sibling in reversed(children[: children.index(extracted_el)]):
            if _tag(sibling) not in {"P1", "P2", "P3", "P4", "Para", "Item"}:
                continue
            sibling_text = _normalized_element_text(sibling)
            match = _UK_EXPLICIT_NAMED_ACT_REFERENCE_RE.search(sibling_text)
            if match is None:
                continue
            return {
                "source_deictic_antecedent_id": str(
                    sibling.get("id") or sibling.get("eId") or ""
                ),
                "source_deictic_antecedent_text": sibling_text[:400],
                "source_deictic_antecedent_kind": "act",
                "source_deictic_context": "preceding_source_sibling_named_act",
                "source_deictic_reference": match.group(0),
            }
        # Do not use an outer ancestor's aggregate text as a witness when the
        # extracted row is not its direct child.
    return None


def _source_parent_deictic_schedule_witness(
    *,
    extracted_el: ET._Element | None,
    source_root: ET._Element | None,
) -> dict[str, str] | None:
    """Return a preceding sibling that resolves ``that Schedule``.

    UK amendment XML frequently splits a table omission into sibling rows:
    one row names ``Schedule N to ...`` and the next says ``that Schedule``.
    The witness is deliberately source-local and nearest-first, mirroring the
    Act resolver above.  It is evidence for normalization only; replay still
    requires the normalized full-cell preimage to be present and unique.
    """
    if extracted_el is None or source_root is None:
        return None
    for ancestor in _source_ancestor_chain(source_root, extracted_el):
        children = list(ancestor)
        if extracted_el not in children:
            continue
        for sibling in reversed(children[: children.index(extracted_el)]):
            if _tag(sibling) not in {"P1", "P2", "P3", "P4", "Para", "Item"}:
                continue
            sibling_text = _normalized_element_text(sibling)
            match = _UK_EXPLICIT_NAMED_SCHEDULE_REFERENCE_RE.search(sibling_text)
            if match is None:
                continue
            return {
                "source_deictic_antecedent_id": str(
                    sibling.get("id") or sibling.get("eId") or ""
                ),
                "source_deictic_antecedent_text": sibling_text[:400],
                "source_deictic_antecedent_kind": "schedule",
                "source_deictic_context": "preceding_source_sibling_named_schedule",
                "source_deictic_reference": " ".join(match.group(0).split()).strip(" ,;."),
            }
        # Do not use an outer ancestor's aggregate text as a witness when the
        # extracted row is not its direct child.
    return None


def bind_uk_table_row_selector_source_witness(
    selector: dict[str, Any],
    *,
    effect_target_title: str = "",
    extracted_el: ET._Element | None = None,
    source_root: ET._Element | None = None,
) -> dict[str, Any]:
    """Bind source-local citation witnesses onto a typed row selector.

    UK table amendments often split an executable anchor across two source
    clauses: a preceding sibling names an Act/Schedule and the operative row
    says ``that Act``/``that Schedule``; distributed list clauses may also leave
    a syntactic trailing ``, and`` on the first row anchor.  The parser already
    owns these witnesses.  This helper only carries a deterministic normalized
    anchor forward; replay still requires one exact live row and records the
    normalization as an observation.

    ``principal Act`` is admitted only when the same source-parent instruction
    explicitly names the affected statute title.  This prevents a generic
    drafting phrase from being rebound to an unrelated act merely because a
    target title is available in metadata.
    """
    if not selector:
        return selector
    bound = dict(selector)
    relating = " ".join(str(selector.get("relating_text") or "").split()).strip()
    if not relating:
        return selector
    original_relating = relating
    alias_kinds: list[str] = []
    source_parent_instruction = " ".join(
        str(selector.get("source_parent_instruction") or "").split()
    ).strip()

    # The source-parent witness is already typed by extraction; carry the
    # target title only when that exact title is present in the source formula.
    target_title = " ".join(str(effect_target_title or "").split()).strip(" ,;.")
    source_target_title_witness = ""
    if target_title and source_parent_instruction:
        parent_folded = source_parent_instruction.casefold()
        title_folded = target_title.casefold()
        if title_folded in parent_folded:
            source_target_title_witness = "source_parent_instruction_explicit_target_title"
            bound["source_target_title"] = target_title
            bound["source_target_title_witness"] = source_target_title_witness

    # A distributed paragraph may put the table carrier on an enclosing
    # instruction (for example, ``In the Table in section 98 ...``) while the
    # extracted child says only ``after the entry in the first column ...``.
    # Carry that source-local context forward only when it names the same
    # target section; this is evidence for choosing a unique descendant table,
    # never a live-tree search fallback.
    if (
        not bool(bound.get("source_names_table"))
        and extracted_el is not None
        and source_root is not None
    ):
        source_table_context, source_table_context_parent_id = (
            _source_parent_table_instruction_text(
                extracted_el=extracted_el,
                source_root=source_root,
            )
        )
        # The row selector's target is carried as ``original_target``; the
        # enclosing ``target`` is intentionally not serialized into the
        # selector.  Recover only the section label explicitly present in the
        # original typed target string (``section:98`` or ``s. 98 Table``).
        original_target = " ".join(
            str(bound.get("original_target") or bound.get("target_ref") or "").split()
        )
        target_section_match = re.search(
            r"(?:section\s*[:.]?\s*|\bs\.\s*)(?P<section>[0-9]+[A-Za-z]*)\b",
            original_target,
            flags=re.I,
        )
        source_section_label = (
            target_section_match.group("section")
            if target_section_match is not None
            else ""
        )
        if (
            source_table_context
            and source_section_label
            and _source_text_names_section_label(
                source_table_context,
                source_section_label,
            )
        ):
            bound.update(
                {
                    "source_names_table": True,
                    "source_table_context_rule_id": UK_TABLE_SOURCE_PARENT_CONTEXT_RULE_ID,
                    "source_table_context_instruction": source_table_context,
                    "source_table_context_parent_id": source_table_context_parent_id,
                    "source_table_context_section": source_section_label,
                }
            )

    # A source-parent table witness can be attached after the child selector
    # was recognized (for example ``Before the entry for ...`` nested under
    # ``Amend the first column of the Table in section 98``).  The typed
    # witness names the carrier but does not by itself pick among descendants:
    # permit the unique-descendant-table seam and let replay reject zero or
    # multiple carriers.
    if (
        bool(bound.get("source_names_table"))
        and str(bound.get("source_table_context_rule_id") or "")
        == UK_TABLE_SOURCE_PARENT_CONTEXT_RULE_ID
        and str(bound.get("source_table_context_section") or "").strip()
    ):
        bound["allow_unique_descendant_table"] = True

    # Some source forms are lowered initially as ``entry_group_heading``
    # because the payload is a table-row sequence, even though the enclosing
    # instruction explicitly says ``in the first/second column``.  That phrase
    # is a typed source witness for a physical column anchor, not permission to
    # scan all row cells.  Promote only this source-owned table-row lane to the
    # ordinary column-entry geometry; retain the original mode and instruction
    # so the conversion is visible and strict-mode-auditable.
    source_column_instruction = " ".join(
        part
        for part in (
            source_parent_instruction,
            str(bound.get("source_table_context_instruction") or "").strip(),
        )
        if part
    ).strip()
    if (
        str(bound.get("selector_mode") or "") == "entry_group_heading"
        and str(bound.get("source_payload_mode") or "") == "table_rows"
        and bool(bound.get("source_names_table"))
        and source_column_instruction
    ):
        source_column_match = _UK_SOURCE_PARENT_TABLE_COLUMN_RE.search(
            source_column_instruction
        )
        if source_column_match is not None:
            source_column_token = (
                source_column_match.group("column_ordinal")
                or source_column_match.group("column_number")
            )
            source_column_index = _uk_ordinal_to_int(source_column_token or "")
            if source_column_index is not None and source_column_index >= 1:
                bound.update(
                    {
                        "source_selector_mode": "entry_group_heading",
                        "selector_mode": "column_entry",
                        "column_index": source_column_index,
                        "source_table_entry_group_column_rule_id": (
                            UK_TABLE_ENTRY_GROUP_SOURCE_COLUMN_RULE_ID
                        ),
                        "source_table_entry_group_column_index": source_column_index,
                        "source_table_entry_group_column_instruction": (
                            source_column_instruction
                        ),
                    }
                )

    # Resolve `that Act`/`that Schedule` only from the existing source-local
    # sibling witness.  No live text or oracle projection participates here.
    deictic_witness: dict[str, str] | None = None
    if re.search(r"\bthat\s+Act\b", relating, flags=re.I):
        deictic_witness = _source_parent_deictic_act_witness(
            extracted_el=extracted_el,
            source_root=source_root,
        )
    elif re.search(r"\bthat\s+Schedule\b", relating, flags=re.I):
        deictic_witness = _source_parent_deictic_schedule_witness(
            extracted_el=extracted_el,
            source_root=source_root,
        )
    if deictic_witness is not None:
        reference = " ".join(
            str(deictic_witness.get("source_deictic_reference") or "").split()
        ).strip(" ,;.")
        if reference:
            if re.search(r"\bthat\s+Act\b", relating, flags=re.I):
                relating = re.sub(r"\bthat\s+Act\b", reference, relating, flags=re.I)
                alias_kinds.append("source_deictic_act_reference")
            elif re.search(r"\bthat\s+Schedule\b", relating, flags=re.I):
                relating = re.sub(
                    r"\bthat\s+Schedule\b", reference, relating, flags=re.I
                )
                alias_kinds.append("source_deictic_schedule_reference")
            bound.update(deictic_witness)

    # `principal Act` is source-owned only when the target statute title is
    # explicitly named by the same parent instruction before the citation.
    if re.search(r"\bprincipal\s+Act\b", relating, flags=re.I):
        title = str(bound.get("source_target_title") or "").strip()
        title_pos = source_parent_instruction.casefold().find(title.casefold()) if title else -1
        principal_pos = source_parent_instruction.casefold().find("principal act")
        if title and title_pos >= 0 and principal_pos > title_pos:
            relating = re.sub(
                r"\b(?:the\s+)?principal\s+Act\b",
                f"the {title}",
                relating,
                flags=re.I,
            )
            alias_kinds.append("source_parent_principal_act_target_title")
            bound["source_principal_act_witness"] = source_target_title_witness

    # A compact amendment clause can carry a singular regulatory citation but
    # no repeated Act title: ``after the entry relating to regulations under
    # section 431E ... of the principal Act``.  The target feed's typed
    # affected-title field is an exact identity witness for the named table
    # host here; it is not a live-text or oracle fallback.  Keep this lane
    # narrower than the general principal-Act rule so ordinary section
    # references still require an explicit source-parent title.
    if (
        re.search(r"\bprincipal\s+Act\b", relating, flags=re.I)
        and _uk_regulations_citation_stem(relating)
        and str(bound.get("selector_mode") or "") == "column_entry"
        and str(bound.get("source_payload_mode") or "") == "column_entry_text"
        and bool(bound.get("source_names_table"))
        and target_title
        and re.search(r"\b(?:s\.|section\s*:)\s*[0-9]+[A-Za-z]*\b", str(bound.get("target_ref") or ""), re.I)
    ):
        relating = re.sub(
            r"\b(?:the\s+)?principal\s+Act\b",
            f"the {target_title}",
            relating,
            flags=re.I,
        )
        alias_kinds.append("source_effect_target_title_principal_act")
        bound["source_target_title"] = target_title
        bound["source_target_title_witness"] = (
            "effect_target_title_exact_table_target"
        )
        bound["source_principal_act_rule_id"] = (
            UK_TABLE_REGULATIONS_PRINCIPAL_ACT_TARGET_RULE_ID
        )

    # A distributed list's trailing conjunction belongs to the source grammar,
    # not to the table cell text.  Admit this only with the explicit source
    # parent and its coordinated following child (the `and b` shape).
    has_coordinated_following_source_sibling = False
    if extracted_el is not None and source_root is not None:
        for ancestor in _source_ancestor_chain(source_root, extracted_el):
            children = list(ancestor)
            if extracted_el not in children:
                continue
            extracted_index = children.index(extracted_el)
            has_coordinated_following_source_sibling = any(
                _tag(sibling) in {"P1", "P2", "P3", "P4", "Para", "Item"}
                and bool(_direct_structural_num(sibling))
                for sibling in children[extracted_index + 1 :]
            )
            if has_coordinated_following_source_sibling:
                break
    if (
        re.search(r",\s*and\s*$", relating, flags=re.I)
        and str(selector.get("source_parent_id") or "").strip()
        and (
            re.search(r"\band\s+[a-z]\b", source_parent_instruction, flags=re.I)
            or has_coordinated_following_source_sibling
        )
    ):
        relating = re.sub(r",\s*and\s*$", "", relating, flags=re.I).strip()
        alias_kinds.append("source_distributed_clause_conjunction")

    relating = " ".join(relating.split()).strip(" ,;.")
    source_alias_rule_id = UK_TABLE_ENTRY_ROW_SOURCE_ALIAS_RULE_ID
    source_alias_match_mode = ""
    source_alias_match_stem = ""
    # Some UK tables carry a deictic row heading (``Part III of this Act``),
    # while a later source instruction identifies the same heading by spelling
    # out the affected Act.  Admit that correspondence only when the source
    # phrase's title is an exact match for the typed affected-title witness.
    # This keeps the conversion source-owned and prevents a bare ``Part III``
    # surface predicate from authorizing a row mutation.
    part_title_match = _UK_SOURCE_PART_TARGET_TITLE_RE.fullmatch(relating)
    target_title_without_article = re.sub(
        r"^the\s+", "", target_title, flags=re.I
    ).strip()
    if (
        part_title_match is not None
        and bool(bound.get("source_names_table"))
        and target_title_without_article
        and re.sub(
            r"^the\s+", "", " ".join(
                str(part_title_match.group("title") or "").split()
            ).strip(" ,;."),
            flags=re.I,
        ).casefold()
        == target_title_without_article.casefold()
    ):
        part_label = " ".join(
            str(part_title_match.group("part") or "").split()
        ).strip()
        if part_label:
            relating = f"{part_label} of this Act"
            alias_kinds.append("source_target_title_to_this_act")
            source_alias_rule_id = UK_TABLE_ENTRY_ROW_THIS_ACT_ALIAS_RULE_ID
            source_alias_match_mode = "source_target_title_to_this_act"
            source_alias_match_stem = relating
    # A syntactically singular citation is not by itself a source witness when
    # its referent is still deictic.  In particular, ``section 234 of the
    # principal Act`` (without an explicit source-parent title) must not become
    # a live-row prefix merely because the surface starts with ``section 234``.
    # Valid principal/deictic references have already been rewritten above,
    # so a surviving marker is an unresolved source residual.
    unresolved_deictic_reference = bool(
        re.search(r"\b(?:principal|that)\s+(?:Act|Schedule)\b", relating, flags=re.I)
    )
    citation_stem = (
        ""
        if unresolved_deictic_reference
        else _uk_statutory_citation_stem(relating)
        or _uk_regulations_citation_stem(relating)
        or _uk_schedule_citation_stem(relating)
    )
    if relating == original_relating and not alias_kinds and not citation_stem:
        return bound
    bound["relating_text"] = relating
    bound["source_relating_text"] = original_relating
    bound["source_table_alias_rule_id"] = source_alias_rule_id
    bound["source_table_alias_kinds"] = tuple(alias_kinds)
    bound["source_table_alias_normalized_text"] = relating
    if citation_stem:
        bound["source_table_alias_match_mode"] = "statutory_citation_prefix"
        bound["source_table_alias_match_stem"] = citation_stem
        schedule_match = re.search(
            r"\bSchedule\s+(?P<label>[0-9A-Za-z]+)\b",
            relating,
            flags=re.I,
        )
        if schedule_match is not None:
            bound["source_table_alias_match_context"] = (
                f"Schedule {schedule_match.group('label')}"
            )
    elif source_alias_match_mode:
        bound["source_table_alias_match_mode"] = source_alias_match_mode
        bound["source_table_alias_match_stem"] = source_alias_match_stem
    return bound


def bind_uk_table_cell_selector_source_witness(
    selector: dict[str, Any],
) -> dict[str, Any]:
    """Carry a source-owned citation stem onto an inline cell selector.

    Historical tables commonly retain a qualified descendant citation after a
    later amendment.  A source instruction can therefore name the original
    entry as ``section 234`` while the replay state contains
    ``section 234(7)(b), (8) and (9);``.  This helper records only the typed
    citation stem; replay must still prove a unique full-cell preimage and a
    legal delimiter.  Plural/list citations are deliberately excluded because
    their first label is not a sufficient identity for the whole cell.
    """
    if not selector:
        return selector
    if str(selector.get("selector_mode") or "") not in {
        "unique_column_text",
        "unique_table_text",
    }:
        return selector
    if str(selector.get("match_scope") or "") != "full_cell":
        return selector
    if str(selector.get("table_column_entry_action") or "") not in {
        "delete_entry_text",
        "replace_entry",
        "replace_entry_text",
        "substitute_entry_text",
    }:
        return selector
    if not (
        bool(selector.get("source_names_containing_target"))
        or str(selector.get("source_parent_id") or "").strip()
        or str(selector.get("source_parent_mode") or "").strip()
        or str(selector.get("source_table_witness_id") or "").strip()
        or str(selector.get("source_table_mode") or "").strip()
        or str(selector.get("source_entry_instruction_rule_id") or "").strip()
    ):
        return selector
    source_text = " ".join(str(selector.get("match_text") or "").split()).strip()
    if not source_text:
        return selector
    # Only singular citations are safe as a prefix identity.  In particular,
    # ``sections 76ZE(5), 246H ...`` needs a list parser and must remain an
    # exact/full-cell preimage until that parser exists.  The regulations form
    # is equally bounded: it carries one singular section/paragraph citation,
    # while the table may omit the qualifying Act title (``... ICTA``).
    citation_stem = ""
    if re.match(r"^(?:the\s+)?(?:section|paragraph)\b", source_text, re.I):
        citation_stem = _uk_statutory_citation_stem(source_text)
    elif re.match(
        r"^(?:the\s+)?regulations\s+under\s+(?:section|paragraph)\b",
        source_text,
        re.I,
    ):
        citation_stem = _uk_regulations_citation_stem(source_text)
    elif re.match(r"^(?:the\s+)?Schedule\b", source_text, re.I):
        citation_stem = _uk_schedule_citation_stem(source_text)
    if not citation_stem:
        return selector
    if not citation_stem:
        return selector
    bound = {
        **selector,
        "source_table_alias_rule_id": UK_TABLE_CELL_SOURCE_ALIAS_RULE_ID,
        "source_table_alias_match_mode": "statutory_citation_prefix",
        "source_table_alias_match_stem": citation_stem,
        "source_table_alias_source_text": source_text,
    }
    schedule_match = re.search(
        r"\bSchedule\s+(?P<label>[0-9A-Za-z]+)\b", source_text, flags=re.I
    )
    if schedule_match is not None:
        bound["source_table_alias_match_context"] = (
            f"Schedule {schedule_match.group('label')}"
        )
    return bound


def _uk_table_entry_row_insert_selector(
    *,
    target_ref: str,
    target: LegalAddress,
    extracted_text: str | None,
    extracted_el: ET._Element | None = None,
    source_root: ET._Element | None = None,
    source_reference: str = "",
    source_title: str = "",
    _allow_source_parent_table_context: bool = True,
) -> dict[str, Any] | None:
    """Extract an explicit table-row insertion selector from ordinal entry wording."""
    text = " ".join((extracted_text or "").split())
    if _allow_source_parent_table_context and extracted_el is not None and source_root is not None:
        source_parent_context = _source_parent_table_end_insert_context(
            extracted_el=extracted_el,
            source_root=source_root,
            extracted_text=text,
        )
        if source_parent_context is not None:
            parent_instruction, parent_id, source_parent_mode = source_parent_context
            selector = _uk_table_entry_row_insert_selector(
                target_ref=target_ref,
                target=target,
                extracted_text=f"{parent_instruction} {text}".strip(),
                extracted_el=extracted_el,
                source_root=source_root,
                source_reference=source_reference,
                source_title=source_title,
                _allow_source_parent_table_context=False,
            )
            if selector is not None:
                return {
                    **selector,
                    "source_parent_id": parent_id,
                    "source_parent_instruction": parent_instruction,
                    "source_parent_mode": source_parent_mode,
                }
    source_names_table = "table" in text.lower()
    implicit_subsection_entry_group = re.search(
        r"\bafter\s+(?:the\s+)?entry\s+"
        r"(?:relating\s+to|for)\s+(?:the\s+)?(?P<relating>.+?)\s+"
        r"(?:there\s+shall\s+be\s+)?insert(?:ed)?\s*[—–-]?\s*(?P<payload>.*)$",
        text,
        re.I,
    )
    if not text or (
        "table" not in " ".join((target_ref, str(target), text)).lower()
        and not (_addr_leaf_kind(target) == "subsection" and implicit_subsection_entry_group is not None)
    ):
        return None
    target_names_table = "table" in f"{target_ref} {target}".lower()
    table_match = re.search(r"\btable\s+([0-9A-Za-z]+)\b", target_ref, re.I)
    table_end_insert_match = re.search(
        r"\bat\s+the\s+end\s+of\s+(?:the\s+)?table\b"
        r".*?(?:add(?:ed)?|insert(?:ed)?)\s*[—–-]?\s*(?P<payload>.*)$",
        text,
        re.I,
    )
    if target_names_table and table_end_insert_match is not None:
        # A whole-table end insertion is deterministic only when the source
        # carries an owned table payload.  Do not turn a flat fragment into a
        # guessed row; the existing source-pathology rejection remains the
        # conservative outcome for that shape.
        source_table_payload = _uk_schedule_list_entry_table_payload(extracted_el)
        if source_table_payload is not None and source_table_payload.children:
            return {
                "rule_id": UK_TABLE_ENTRY_ROW_INSERT_RULE_ID,
                "selector_mode": "table_final_entry",
                "direction": "after",
                "column_index": 1,
                "entry_index": 1,
                "relating_text": "final entry",
                "source_payload_mode": "table_rows",
                "source_payload_shape": "direct_table_end_row",
                "table_label": table_match.group(1) if table_match is not None else "",
                "source_names_table": source_names_table,
                "original_target": legal_address_identity_token(target),
                "target_ref": target_ref,
            }
    deictic_subsection_end_match = re.search(
        r"\breference\s+to\s+this\s+subsection\s+inserted\s+at\s+the\s+end\s+"
        r"of\s+(?:the\s+)?"
        r"(?P<column_ordinal>first|second|third|fourth|fifth|sixth|seventh|eighth|ninth|tenth)\s+column"
        r"(?:\s+of\s+(?:the\s+)?table)?\b",
        text,
        re.I,
    )
    if target_names_table and deictic_subsection_end_match is not None:
        column_index = _uk_ordinal_to_int(
            deictic_subsection_end_match.group("column_ordinal") or ""
        )
        source_ref = " ".join(str(source_reference or "").split()).strip(" ,;.")
        source_act_title = " ".join(str(source_title or "").split()).strip(" ,;.")
        source_ref_match = re.fullmatch(
            r"(?:s(?:ection)?\.?\s*)?"
            r"(?P<section>[0-9]+[A-Za-z]*)\s*\(\s*(?P<subsection>[0-9A-Za-z]+)\s*\)",
            source_ref,
            re.I,
        )
        source_id_matches = []
        if extracted_el is not None:
            source_id_matches = [
                str(extracted_el.get(attr) or "")
                for attr in ("id", "eId", "Id")
                if str(extracted_el.get(attr) or "")
            ]
        expected_source_id = ""
        if source_ref_match is not None:
            expected_source_id = (
                f"section-{source_ref_match.group('section')}-"
                f"{source_ref_match.group('subsection')}"
            )
        source_id_matches_normalized = {
            re.sub(r"[^a-z0-9]+", "-", value.lower()).strip("-")
            for value in source_id_matches
        }
        source_id_witness_matches = bool(
            expected_source_id
            and source_id_matches_normalized
            and re.sub(r"[^a-z0-9]+", "-", expected_source_id.lower()).strip("-")
            in source_id_matches_normalized
        )
        if (
            column_index is not None
            and column_index >= 1
            and source_ref_match is not None
            and source_act_title
            and source_id_witness_matches
        ):
            rendered_reference = (
                f"section {source_ref_match.group('section')}"
                f"({source_ref_match.group('subsection')}) of the {source_act_title}"
            )
            return {
                "rule_id": UK_TABLE_DEICTIC_SUBSECTION_INSERT_RULE_ID,
                "selector_mode": "column_final_entry",
                "direction": "after",
                "column_index": column_index,
                "entry_index": 1,
                "relating_text": "final entry",
                "inserted_text": rendered_reference,
                "source_payload_mode": "column_entry_text",
                "source_payload_shape": "deictic_affecting_subsection_reference",
                "source_deictic_reference": "this subsection",
                "source_deictic_resolution": "affecting_subsection_reference",
                "source_deictic_source_ref": source_ref,
                "source_deictic_source_id": expected_source_id,
                "source_deictic_source_title": source_act_title,
                "source_deictic_source_id_witness": tuple(source_id_matches),
                "table_label": table_match.group(1) if table_match is not None else "",
                "source_names_table": source_names_table,
                "original_target": legal_address_identity_token(target),
                "target_ref": target_ref,
            }
    deictic_previous_entry_insert = re.search(
        r"\bafter\s+that\s+entry\s+insert(?:ed)?\s*[—–-]?",
        text,
        re.I,
    )
    if target_names_table and deictic_previous_entry_insert is not None:
        entry_context = _source_previous_table_entry_relating_context(
            extracted_el=extracted_el,
            source_root=source_root,
            rule_id=UK_TABLE_ENTRY_ROW_INSERT_RULE_ID,
        )
        relating_text = " ".join(str(entry_context.get("relating_text") or "").split()).strip(" ,;.")
        if relating_text:
            group_payload = _uk_single_logical_table_entry_group_payload(extracted_el)
            return {
                "rule_id": UK_TABLE_ENTRY_ROW_INSERT_RULE_ID,
                "selector_mode": "relating_entry",
                "direction": "after",
                "column_index": 1,
                "entry_index": 1,
                "relating_text": relating_text,
                "source_payload_mode": "logical_table_entry_group"
                if group_payload is not None
                else "single_table_row",
                **(
                    {"logical_payload_row_count": len(group_payload.children)}
                    if group_payload is not None
                    else {}
                ),
                "source_names_table": source_names_table,
                "original_target": legal_address_identity_token(target),
                "target_ref": target_ref,
                **entry_context,
            }
    entry_label_match = re.search(
        r"\b(?P<direction>after|before)\s+entry\s+(?P<anchor>[0-9A-Z]+)\s+in\s+the\s+table\s+"
        r"insert(?:ed)?\s*[—–-]?",
        text,
        re.I,
    )
    if entry_label_match is not None:
        anchor_entry_label = _clean_num(entry_label_match.group("anchor"))
        if anchor_entry_label:
            return {
                "rule_id": UK_TABLE_ENTRY_ROW_INSERT_RULE_ID,
                "selector_mode": "entry_label",
                "direction": entry_label_match.group("direction").lower(),
                "anchor_entry_label": anchor_entry_label,
                "table_label": table_match.group(1) if table_match is not None else "",
                "source_names_table": source_names_table,
                "original_target": legal_address_identity_token(target),
                "target_ref": target_ref,
            }
    row_number_insert_match = re.search(
        r"\b(?P<direction>after|before)\s+row\s+(?P<row>\d+)"
        r"(?:\s*\([^)]*\))?\s+insert(?:ed)?\s*[—–-]?",
        text,
        re.I,
    )
    if target_names_table and row_number_insert_match is not None:
        try:
            row_number = int(row_number_insert_match.group("row"))
        except ValueError:
            row_number = 0
        if row_number >= 1:
            return {
                "rule_id": UK_TABLE_ENTRY_ROW_INSERT_RULE_ID,
                "selector_mode": "row_number",
                "direction": row_number_insert_match.group("direction").lower(),
                "row_number": row_number,
                "source_payload_mode": "table_rows",
                "source_names_table": source_names_table,
                "original_target": legal_address_identity_token(target),
                "target_ref": target_ref,
            }
    entry_for_insert_match = re.search(
        r"\b(?P<direction>after|before)\s+(?:the\s+)?entry\s+"
        r"(?:for|relating\s+to)\s+(?:the\s+)?(?P<anchor>.+?)\s+"
        r"insert(?:ed)?\s*[—–-]?\s*(?P<payload>.+)$",
        text,
        re.I,
    )
    coordinated_direct_insert_match = (
        _UK_TABLE_COORDINATED_FIRST_SECOND_COLUMNS_DIRECT_INSERT_RE.search(text)
    )
    if target_names_table and coordinated_direct_insert_match is not None:
        first_anchor = " ".join(
            coordinated_direct_insert_match.group("first_anchor").split()
        ).strip(" ,;.“”\"'‘’")
        second_anchor = " ".join(
            coordinated_direct_insert_match.group("second_anchor").split()
        ).strip(" ,;.“”\"'‘’")
        inserted_text = " ".join(
            coordinated_direct_insert_match.group("payload").split()
        ).strip(" ,;.“”\"'‘’")
        first_anchor_match = (
            _uk_statutory_citation_stem(first_anchor)
            or _uk_regulations_citation_stem(first_anchor)
        )
        second_anchor_match = (
            _uk_statutory_citation_stem(second_anchor)
            or _uk_regulations_citation_stem(second_anchor)
        )
        if (
            first_anchor
            and second_anchor
            and first_anchor_match
            and second_anchor_match
            and inserted_text
        ):
            return {
                "rule_id": UK_TABLE_ENTRY_ROW_INSERT_RULE_ID,
                "selector_mode": "selected_columns_entry",
                "direction": "after",
                "column_index": 1,
                "column_indices": (1, 2),
                "entry_index": 1,
                "relating_text": first_anchor,
                "selected_column_anchor_texts": (
                    (1, first_anchor),
                    (2, second_anchor),
                ),
                "selected_column_anchor_match_texts": (
                    (1, first_anchor_match),
                    (2, second_anchor_match),
                ),
                "inserted_text": inserted_text,
                "source_payload_mode": "selected_columns_entry_list_rows",
                "source_payload_shape": (
                    "coordinated_first_second_columns_direct_text"
                ),
                "source_construct_rule_id": (
                    UK_TABLE_COORDINATED_FIRST_SECOND_COLUMNS_DIRECT_INSERT_RULE_ID
                ),
                "table_label": table_match.group(1) if table_match is not None else "",
                "source_names_table": source_names_table,
                "original_target": legal_address_identity_token(target),
                "target_ref": target_ref,
            }
    entry_for_source_names_column = re.search(
        r"\b(?:(?:first|second|third|fourth|fifth|sixth|seventh|eighth|ninth|tenth)\s+column|column\s+\d+)\b",
        text,
        re.I,
    )
    entry_for_source_names_each_column = re.search(
        r"\beach\s+(?:of\s+the\s+)?columns?\b",
        text,
        re.I,
    )
    if (
        implicit_subsection_entry_group is not None
        and not source_names_table
        and _addr_leaf_kind(target) == "subsection"
        and _uk_schedule_list_entry_table_payload(extracted_el) is not None
    ):
        relating_text = " ".join(
            implicit_subsection_entry_group.group("relating").split()
        ).strip(" ,;.")
        inserted_text = _strip_schedule_entry_payload(
            implicit_subsection_entry_group.group("payload")
        )
        if relating_text:
            return {
                "rule_id": UK_TABLE_ENTRY_ROW_INSERT_RULE_ID,
                "selector_mode": "entry_group_heading",
                "direction": "after",
                "relating_text": relating_text,
                "inserted_text": inserted_text,
                "source_payload_mode": "table_rows",
                "source_names_table": False,
                "original_target": legal_address_identity_token(target),
                "target_ref": target_ref,
            }
    if (
        entry_for_insert_match is not None
        and entry_for_source_names_column is None
        and entry_for_source_names_each_column is None
    ):
        relating_text = " ".join(entry_for_insert_match.group("anchor").split()).strip(
            " ,;.“”\"'‘’"
        )
        inserted_text = _strip_schedule_entry_payload(
            entry_for_insert_match.group("payload")
        )
        if relating_text and inserted_text:
            return {
                "rule_id": UK_TABLE_ENTRY_ROW_INSERT_RULE_ID,
                "selector_mode": "relating_entry",
                "direction": entry_for_insert_match.group("direction").lower(),
                "column_index": 1,
                "entry_index": 1,
                "relating_text": relating_text,
                "inserted_text": inserted_text,
                "table_label": table_match.group(1) if table_match is not None else "",
                "source_names_table": source_names_table,
                "original_target": legal_address_identity_token(target),
                "target_ref": target_ref,
            }
    first_second_columns_insert_match = _UK_TABLE_FIRST_SECOND_COLUMNS_INSERT_RE.search(
        text
    )
    if target_names_table and first_second_columns_insert_match is not None:
        relating_text = " ".join(
            first_second_columns_insert_match.group("anchor").split()
        ).strip(" ,;.“”\"'‘’")
        inserted_text = _strip_schedule_entry_payload(
            first_second_columns_insert_match.group("payload")
        )
        if relating_text and inserted_text:
            return {
                "rule_id": UK_TABLE_ENTRY_ROW_INSERT_RULE_ID,
                "selector_mode": "selected_columns_entry",
                "direction": "after",
                "column_index": 1,
                "column_indices": (1, 2),
                "entry_index": 1,
                "relating_text": relating_text,
                "inserted_text": inserted_text,
                "source_payload_mode": "selected_columns_entry_list_rows",
                "source_payload_shape": "first_second_columns_direct_list_entry",
                "source_construct_rule_id": UK_TABLE_FIRST_SECOND_COLUMNS_INSERT_RULE_ID,
                "table_label": table_match.group(1) if table_match is not None else "",
                "source_names_table": source_names_table,
                "original_target": legal_address_identity_token(target),
                "target_ref": target_ref,
            }
    distinct_first_second_columns_insert_match = (
        _UK_TABLE_DISTINCT_FIRST_SECOND_COLUMNS_INSERT_RE.search(text)
    )
    if target_names_table and distinct_first_second_columns_insert_match is not None:
        first_anchor = " ".join(
            distinct_first_second_columns_insert_match.group("first_anchor").split()
        ).strip(" ,;.“”\"'‘’")
        second_anchor = " ".join(
            distinct_first_second_columns_insert_match.group("second_anchor").split()
        ).strip(" ,;.“”\"'‘’")
        inserted_text = _strip_schedule_entry_payload(
            distinct_first_second_columns_insert_match.group("payload")
        )
        first_anchor_match = _uk_statutory_citation_stem(first_anchor)
        second_anchor_match = _uk_statutory_citation_stem(second_anchor)
        if (
            first_anchor
            and second_anchor
            and first_anchor_match
            and second_anchor_match
            and inserted_text
        ):
            return {
                "rule_id": UK_TABLE_ENTRY_ROW_INSERT_RULE_ID,
                "selector_mode": "selected_columns_entry",
                "direction": "after",
                "column_index": 1,
                "column_indices": (1, 2),
                "entry_index": 1,
                # Keep the first source anchor in the legacy field for
                # projections that expect one relating_text; the explicit
                # column→anchor carrier below owns both physical anchors.
                "relating_text": first_anchor,
                "selected_column_anchor_texts": (
                    (1, first_anchor),
                    (2, second_anchor),
                ),
                "selected_column_anchor_match_texts": (
                    (1, first_anchor_match),
                    (2, second_anchor_match),
                ),
                "inserted_text": inserted_text,
                "source_payload_mode": "selected_columns_entry_list_rows",
                "source_payload_shape": "distinct_first_second_columns_direct_list_entry",
                "source_construct_rule_id": (
                    UK_TABLE_DISTINCT_FIRST_SECOND_COLUMNS_INSERT_RULE_ID
                ),
                "table_label": table_match.group(1) if table_match is not None else "",
                "source_names_table": source_names_table,
                "original_target": legal_address_identity_token(target),
                "target_ref": target_ref,
            }
    prior_inserted_words_match = re.search(
        r"\bwords\s+[“\"'‘](?P<payload>.*?)[”\"'’]\s+"
        r"(?:shall\s+be|is|are)\s+inserted\s+in\s+(?:the\s+)?"
        r"(?:(?P<column_ordinal>first|second|third|fourth|fifth|sixth|seventh|eighth|ninth|tenth)\s+column|"
        r"column\s+(?P<column_number>\d+))"
        r"(?:\s+of\s+(?:the\s+)?table)?\s+"
        r"after\s+the\s+words\s+inserted\s+by\s+sub-?paragraph\s+"
        r"\((?P<source_parent_label>[^)]*)\)\((?P<source_label>[A-Za-z]+)\)\s+above\b",
        text,
        re.I,
    )
    if target_names_table and prior_inserted_words_match is not None:
        column_token = (
            prior_inserted_words_match.group("column_ordinal")
            or prior_inserted_words_match.group("column_number")
        )
        column_index = _uk_ordinal_to_int(column_token or "")
        inserted_text = _strip_schedule_entry_payload(
            prior_inserted_words_match.group("payload")
        )
        source_context = _source_prior_inserted_words_anchor_context(
            extracted_el=extracted_el,
            source_root=source_root,
            source_parent_label=prior_inserted_words_match.group("source_parent_label"),
            source_label=prior_inserted_words_match.group("source_label"),
            rule_id=UK_TABLE_ENTRY_ROW_INSERT_RULE_ID,
        )
        relating_text = " ".join(str(source_context.get("relating_text") or "").split()).strip(" ,;.")
        if column_index is not None and column_index >= 1 and inserted_text and relating_text:
            return {
                "rule_id": UK_TABLE_ENTRY_ROW_INSERT_RULE_ID,
                "selector_mode": "column_entry",
                "direction": "after",
                "column_index": column_index,
                "entry_index": 1,
                "relating_text": relating_text,
                "inserted_text": inserted_text,
                "source_payload_mode": "column_entry_text",
                "table_label": table_match.group(1) if table_match is not None else "",
                "source_names_table": source_names_table,
                "original_target": legal_address_identity_token(target),
                "target_ref": target_ref,
                **source_context,
            }
    each_column_entry_for_insert_match = re.search(
        r"\beach\s+(?:of\s+the\s+)?columns?\b.*?"
        r"\b(?P<direction>after|before)\s+(?:the\s+)?entry\s+"
        r"(?:for|relating\s+to|relation\s+to)\s+(?:the\s+)?(?P<anchor>.+?)\s+"
        r"(?:there\s+(?:shall\s+be|is|are)\s+inserted|insert(?:ed)?)\s*"
        r"(?:the\s+following\s+entry)?\s*[—–-]?\s*(?P<payload>.+)$",
        text,
        re.I,
    )
    if each_column_entry_for_insert_match is not None:
        relating_text = " ".join(
            each_column_entry_for_insert_match.group("anchor").split()
        ).strip(" ,;.“”\"'‘’")
        inserted_text = _strip_schedule_entry_payload(
            each_column_entry_for_insert_match.group("payload")
        )
        if relating_text and inserted_text:
            return {
                "rule_id": UK_TABLE_ENTRY_ROW_INSERT_RULE_ID,
                "selector_mode": "each_column_entry",
                "direction": each_column_entry_for_insert_match.group("direction").lower(),
                "column_index": 1,
                "entry_index": 1,
                "relating_text": relating_text,
                "inserted_text": inserted_text,
                "source_payload_mode": "each_column_entry_text",
                "source_construct_rule_id": UK_TABLE_EACH_COLUMN_ENTRY_INDEPENDENT_ANCHOR_RULE_ID,
                "table_label": table_match.group(1) if table_match is not None else "",
                "source_names_table": source_names_table,
                "original_target": legal_address_identity_token(target),
                "target_ref": target_ref,
            }
    each_column_anchor_insert_match = re.search(
        r"\bin\s+each\s+column\b.{0,320}?\b"
        r"(?P<direction>before|after)\s+[“\"'‘](?P<anchor>[^”\"'’]{1,400})[”\"'’]"
        r".{0,120}?\b(?:there\s+(?:is|are|shall\s+be)\s+)?insert(?:ed)?\b"
        r"\s*[—–-]?\s*(?P<payload>.+)$",
        text,
        re.I,
    )
    if each_column_anchor_insert_match is not None:
        relating_text = " ".join(
            each_column_anchor_insert_match.group("anchor").split()
        ).strip(" ,;.")
        inserted_text = _strip_schedule_entry_payload(
            each_column_anchor_insert_match.group("payload")
        )
        if relating_text and inserted_text:
            return {
                "rule_id": UK_TABLE_ENTRY_ROW_INSERT_RULE_ID,
                "selector_mode": "each_column_entry",
                "direction": each_column_anchor_insert_match.group("direction").lower(),
                "column_index": 1,
                "entry_index": 1,
                "relating_text": relating_text,
                "inserted_text": inserted_text,
                "source_payload_mode": "each_column_entry_text",
                "source_payload_shape": "each_column_quoted_anchor_direct_text",
                "source_construct_rule_id": UK_TABLE_EACH_COLUMN_ENTRY_INDEPENDENT_ANCHOR_RULE_ID,
                "table_label": table_match.group(1) if table_match is not None else "",
                "source_names_table": source_names_table,
                "original_target": legal_address_identity_token(target),
                "target_ref": target_ref,
            }
    entry_in_column_relating_insert_match = re.search(
        r"\b(?P<direction>after|before)\s+(?:the\s+)?entry\s+in\s+(?:the\s+)?"
        r"(?:(?P<column_ordinal>first|second|third|fourth|fifth|sixth|seventh|eighth|ninth|tenth)\s+column|"
        r"column\s+(?P<column_number>\d+))\s+"
        r"(?:for|relating\s+to|relation\s+to)\s+(?:the\s+)?(?P<anchor>.+?)\s+"
        r"(?:there\s+(?:shall\s+be|is|are)\s+inserted|insert(?:ed)?)\s*[—–-]?\s*"
        r"(?P<payload>.+)$",
        text,
        re.I,
    )
    if entry_in_column_relating_insert_match is not None:
        column_token = (
            entry_in_column_relating_insert_match.group("column_ordinal")
            or entry_in_column_relating_insert_match.group("column_number")
        )
        column_index = _uk_ordinal_to_int(column_token or "")
        relating_text = " ".join(
            entry_in_column_relating_insert_match.group("anchor").split()
        ).strip(" ,;.“”\"'‘’")
        inserted_text = _strip_schedule_entry_payload(
            entry_in_column_relating_insert_match.group("payload")
        )
        if column_index is not None and column_index >= 1 and relating_text and inserted_text:
            return {
                "rule_id": UK_TABLE_ENTRY_ROW_INSERT_RULE_ID,
                "selector_mode": "column_entry",
                "direction": entry_in_column_relating_insert_match.group("direction").lower(),
                "column_index": column_index,
                "entry_index": 1,
                "relating_text": relating_text,
                "inserted_text": inserted_text,
                "source_payload_mode": "column_entry_text",
                "table_label": table_match.group(1) if table_match is not None else "",
                "source_names_table": source_names_table,
                "original_target": legal_address_identity_token(target),
                "target_ref": target_ref,
                **(
                    {
                        "source_payload_shape": "direct_text_following_entry"
                    }
                    if (
                        "following entry" in text.lower()
                        and extracted_el is not None
                        and _tag(extracted_el) == "BlockAmendment"
                        and {_tag(child) for child in list(extracted_el)} == {"Text"}
                    )
                    else {}
                ),
            }
    numbered_target_table_match = re.search(
        r"\b(?P<direction>after|before)\s+entry\s+(?P<anchor>[0-9A-Z]+)\s+"
        r"insert(?:ed)?\s*[—–-]?",
        text,
        re.I,
    )
    if target_names_table and numbered_target_table_match is not None:
        anchor_entry_label = _clean_num(numbered_target_table_match.group("anchor"))
        if anchor_entry_label:
            return {
                "rule_id": UK_TABLE_ENTRY_ROW_INSERT_RULE_ID,
                "selector_mode": "entry_label",
                "direction": numbered_target_table_match.group("direction").lower(),
                "anchor_entry_label": anchor_entry_label,
                "table_label": table_match.group(1) if table_match is not None else "",
                "source_payload_mode": "table_rows",
                "source_names_table": source_names_table,
                "original_target": legal_address_identity_token(target),
                "target_ref": target_ref,
            }
    column_entry_insert_match = re.search(
        r"\bin\s+(?:the\s+)?"
        r"(?:(?P<column_ordinal>first|second|third|fourth|fifth|sixth|seventh|eighth|ninth|tenth)\s+column|"
        r"column\s+(?P<column_number>\d+))\s+of\s+(?:the\s+)?table\b"
        r".*?\b(?P<direction>after|before)\s+(?:the\s+)?entry\s+[“\"'‘](?P<anchor>.*?)[”\"'’]\s+"
        r"(?:there\s+(?:shall\s+be|is|are)\s+inserted\s+|insert(?:ed)?\s+)"
        r"(?:the\s+)?entry\s+[“\"'‘](?P<payload>.*?)[”\"'’]",
        text,
        re.I,
    )
    if column_entry_insert_match is not None:
        column_token = (
            column_entry_insert_match.group("column_ordinal")
            or column_entry_insert_match.group("column_number")
        )
        column_index = _uk_ordinal_to_int(column_token or "")
        relating_text = " ".join(column_entry_insert_match.group("anchor").split()).strip(" ,;.")
        inserted_text = " ".join(column_entry_insert_match.group("payload").split()).strip(" ,")
        if column_index is not None and column_index >= 1 and relating_text and inserted_text:
            return {
                "rule_id": UK_TABLE_ENTRY_ROW_INSERT_RULE_ID,
                "selector_mode": "column_entry",
                "direction": column_entry_insert_match.group("direction").lower(),
                "column_index": column_index,
                "entry_index": 1,
                "relating_text": relating_text,
                "inserted_text": inserted_text,
                "source_payload_mode": "column_entry_text",
                "table_label": table_match.group(1) if table_match is not None else "",
                "source_names_table": source_names_table,
                "original_target": legal_address_identity_token(target),
                "target_ref": target_ref,
            }
    column_relating_entry_insert_match = re.search(
        r"\bin\s+(?:the\s+)?"
        r"(?:(?P<column_ordinal>first|second|third|fourth|fifth|sixth|seventh|eighth|ninth|tenth)\s+column|"
        r"column\s+(?P<column_number>\d+))"
        r"(?:\s+of\s+(?:(?:the|that)\s+)?table)?\b"
        r".*?\b(?P<direction>after|before)\s+(?:the\s+)?entry\s+"
        r"(?:for|relating\s+to)\s+(?:the\s+)?(?P<anchor>.+?)\s+"
        r"(?:insert(?:ed)?|there\s+(?:shall\s+be|is|are)\s+inserted)\s*[—–-]?\s*"
        r"(?P<payload>.+)$",
        text,
        re.I,
    )
    if column_relating_entry_insert_match is not None:
        column_token = (
            column_relating_entry_insert_match.group("column_ordinal")
            or column_relating_entry_insert_match.group("column_number")
        )
        column_index = _uk_ordinal_to_int(column_token or "")
        relating_text = " ".join(column_relating_entry_insert_match.group("anchor").split()).strip(
            " ,;.“”\"'‘’"
        )
        inserted_text = _strip_schedule_entry_payload(
            column_relating_entry_insert_match.group("payload")
        )
        if column_index is not None and column_index >= 1 and relating_text and inserted_text:
            return {
                "rule_id": UK_TABLE_ENTRY_ROW_INSERT_RULE_ID,
                "selector_mode": "column_entry",
                "direction": column_relating_entry_insert_match.group("direction").lower(),
                "column_index": column_index,
                "entry_index": 1,
                "relating_text": relating_text,
                "inserted_text": inserted_text,
                "source_payload_mode": "column_entry_text",
                "table_label": table_match.group(1) if table_match is not None else "",
                "source_names_table": source_names_table,
                "original_target": legal_address_identity_token(target),
                "target_ref": target_ref,
            }
    column_passive_entry_insert_match = re.search(
        r"\bin\s+(?:the\s+)?"
        r"(?:(?P<column_ordinal>first|second|third|fourth|fifth|sixth|seventh|eighth|ninth|tenth)\s+column|"
        r"column\s+(?P<column_number>\d+))"
        r"(?:\s+of\s+(?:(?:the|that)\s+)?table)?\b"
        r".*?(?:following\s+)?entry\s+(?:shall\s+be|is|are)\s+inserted\s+"
        r"(?P<direction>after|before)\s+(?:the\s+)?entry\s+"
        r"(?:for|relating\s+to)\s+(?:the\s+)?(?P<anchor>.+?)\s*[—–-]\s*"
        r"(?P<payload>.+)$",
        text,
        re.I,
    )
    if column_passive_entry_insert_match is not None:
        column_token = (
            column_passive_entry_insert_match.group("column_ordinal")
            or column_passive_entry_insert_match.group("column_number")
        )
        column_index = _uk_ordinal_to_int(column_token or "")
        relating_text = " ".join(column_passive_entry_insert_match.group("anchor").split()).strip(
            " ,;.“”\"'‘’"
        )
        inserted_text = _strip_schedule_entry_payload(
            column_passive_entry_insert_match.group("payload")
        )
        if column_index is not None and column_index >= 1 and relating_text and inserted_text:
            return {
                "rule_id": UK_TABLE_ENTRY_ROW_INSERT_RULE_ID,
                "selector_mode": "column_entry",
                "direction": column_passive_entry_insert_match.group("direction").lower(),
                "column_index": column_index,
                "entry_index": 1,
                "relating_text": relating_text,
                "inserted_text": inserted_text,
                "source_payload_mode": "column_entry_text",
                "table_label": table_match.group(1) if table_match is not None else "",
                "source_names_table": source_names_table,
                "original_target": legal_address_identity_token(target),
                "target_ref": target_ref,
            }
    distributed_column_entry_insert_match = re.search(
        r"\bentry\s+[“\"'‘](?P<payload>.*?)[”\"'’]\s+"
        r"(?:shall\s+be|is|are)\s+inserted\s*[—–-]?\s*"
        r".*?\bin\s+(?:the\s+)?"
        r"(?:(?P<column_ordinal>first|second|third|fourth|fifth|sixth|seventh|eighth|ninth|tenth)\s+column|"
        r"column\s+(?P<column_number>\d+))"
        r"(?:\s+of\s+(?:(?:the|that)\s+)?table)?\b"
        r"\s+(?P<direction>after|before)\s+(?:the\s+)?entry\s+"
        r"(?:for|relating\s+to)\s+(?:the\s+)?(?P<anchor>.+?)\s*[,.;]?\s*$",
        text,
        re.I,
    )
    if distributed_column_entry_insert_match is not None:
        column_token = (
            distributed_column_entry_insert_match.group("column_ordinal")
            or distributed_column_entry_insert_match.group("column_number")
        )
        column_index = _uk_ordinal_to_int(column_token or "")
        relating_text = " ".join(
            distributed_column_entry_insert_match.group("anchor").split()
        ).strip(" ,;.“”\"'‘’")
        inserted_text = _strip_schedule_entry_payload(
            distributed_column_entry_insert_match.group("payload")
        )
        if column_index is not None and column_index >= 1 and relating_text and inserted_text:
            return {
                "rule_id": UK_TABLE_ENTRY_ROW_INSERT_RULE_ID,
                "selector_mode": "column_entry",
                "direction": distributed_column_entry_insert_match.group("direction").lower(),
                "column_index": column_index,
                "entry_index": 1,
                "relating_text": relating_text,
                "inserted_text": inserted_text,
                "source_payload_mode": "column_entry_text",
                "table_label": table_match.group(1) if table_match is not None else "",
                "source_names_table": source_names_table,
                "original_target": legal_address_identity_token(target),
                "target_ref": target_ref,
            }
    distributed_column_words_insert_match = re.search(
        r"\bwords\s+[“\"'‘](?P<payload>.*?)[”\"'’]\s+"
        r"(?:shall\s+be|is|are)\s+inserted\s*[—–-]?\s*"
        r".*\bin\s+(?:the\s+)?"
        r"(?:(?P<column_ordinal>first|second|third|fourth|fifth|sixth|seventh|eighth|ninth|tenth)\s+column|"
        r"column\s+(?P<column_number>\d+))"
        r"(?:\s+of\s+(?:(?:the|that)\s+)?table)?\b"
        r",?\s+(?P<direction>after|before)\s+[“\"'‘](?P<anchor>.*?)[”\"'’]"
        r"\s*[,.;]?\s*(?:and|or)?\s*$",
        text,
        re.I,
    )
    if distributed_column_words_insert_match is not None:
        column_token = (
            distributed_column_words_insert_match.group("column_ordinal")
            or distributed_column_words_insert_match.group("column_number")
        )
        column_index = _uk_ordinal_to_int(column_token or "")
        relating_text = " ".join(distributed_column_words_insert_match.group("anchor").split()).strip(
            " ,;.“”\"'‘’"
        )
        inserted_text = _strip_schedule_entry_payload(
            distributed_column_words_insert_match.group("payload")
        )
        if column_index is not None and column_index >= 1 and relating_text and inserted_text:
            return {
                "rule_id": UK_TABLE_ENTRY_ROW_INSERT_RULE_ID,
                "selector_mode": "column_entry",
                "direction": distributed_column_words_insert_match.group("direction").lower(),
                "column_index": column_index,
                "entry_index": 1,
                "relating_text": relating_text,
                "inserted_text": inserted_text,
                "source_payload_mode": "column_entry_text",
                "table_label": table_match.group(1) if table_match is not None else "",
                "source_names_table": source_names_table,
                "original_target": legal_address_identity_token(target),
                "target_ref": target_ref,
            }
    leading_column_end_entry_insert_match = re.search(
        r"\bin\s+(?:the\s+)?"
        r"(?:(?P<column_ordinal>first|second|third|fourth|fifth|sixth|seventh|eighth|ninth|tenth)\s+column|"
        r"column\s+(?P<column_number>\d+))"
        r"(?:\s+(?:in|of)\s+(?:(?:the|that)\s+)?table)?\b"
        r".{0,320}?\b(?:add(?:ed)?|insert(?:ed)?)\s+at\s+the\s+end\b"
        r"\s*[—–-]?\s*(?P<payload>.+)$",
        text,
        re.I,
    )
    if leading_column_end_entry_insert_match is not None:
        column_token = (
            leading_column_end_entry_insert_match.group("column_ordinal")
            or leading_column_end_entry_insert_match.group("column_number")
        )
        column_index = _uk_ordinal_to_int(column_token or "")
        inserted_text = _strip_schedule_entry_payload(
            leading_column_end_entry_insert_match.group("payload")
        )
        if column_index is not None and column_index >= 1 and inserted_text:
            return {
                "rule_id": UK_TABLE_ENTRY_ROW_INSERT_RULE_ID,
                "selector_mode": "column_final_entry",
                "direction": "after",
                "column_index": column_index,
                "entry_index": 1,
                "relating_text": "final entry",
                "inserted_text": inserted_text,
                "source_payload_mode": "column_entry_text",
                "source_payload_shape": "leading_column_end_direct_text",
                "table_label": table_match.group(1) if table_match is not None else "",
                "source_names_table": source_names_table,
                "original_target": legal_address_identity_token(target),
                "target_ref": target_ref,
            }
    column_end_entry_insert_match = re.search(
        r"\bat\s+the\s+end\s+of\s+(?:the\s+)?"
        r"(?:(?P<column_ordinal>first|second|third|fourth|fifth|sixth|seventh|eighth|ninth|tenth)\s+column|"
        r"column\s+(?P<column_number>\d+))"
        r"(?:\s+of\s+(?:(?:the|that)\s+)?table)?\b"
        r".*?(?:insert(?:ed)?|add(?:ed)?|there\s+(?:shall\s+be|is|are)\s+inserted)\s*[—–-]?\s*"
        r"(?P<payload>.+)$",
        text,
        re.I,
    )
    if column_end_entry_insert_match is None:
        column_end_entry_insert_match = re.search(
            r"\bat\s+the\s+end\s+of\s+(?:the\s+)?(?:entries|entry)\s+in\s+(?:the\s+)?"
            r"(?:(?P<column_ordinal>first|second|third|fourth|fifth|sixth|seventh|eighth|ninth|tenth)\s+column|"
            r"column\s+(?P<column_number>\d+))\b"
            r".*?(?:insert(?:ed)?|add(?:ed)?|there\s+(?:shall\s+be|is|are)\s+inserted)\s*[—–-]?\s*"
            r"(?P<payload>.+)$",
            text,
            re.I,
        )
    if column_end_entry_insert_match is None:
        column_end_entry_insert_match = re.search(
            r"\bin\s+(?:the\s+)?"
            r"(?:(?:entries|entry)\s+in\s+(?:the\s+)?)?"
            r"(?:(?P<column_ordinal>first|second|third|fourth|fifth|sixth|seventh|eighth|ninth|tenth)\s+column|"
            r"column\s+(?P<column_number>\d+))"
            r"(?:\s+of\s+(?:(?:the|that)\s+)?table)?\b"
            r".*?\bat\s+the\s+end\b"
            r".*?(?:insert(?:ed)?|add(?:ed)?|there\s+(?:shall\s+be|is|are)\s+inserted)\s*[—–-]?\s*"
            r"(?P<payload>.+)$",
            text,
            re.I,
        )
    if column_end_entry_insert_match is None:
        column_end_entry_insert_match = re.search(
            r"\bin\s+(?:the\s+)?"
            r"(?:(?:entries|entry)\s+in\s+(?:the\s+)?)?"
            r"(?:(?P<column_ordinal>first|second|third|fourth|fifth|sixth|seventh|eighth|ninth|tenth)\s+column|"
            r"column\s+(?P<column_number>\d+))"
            r"(?:\s+of\s+(?:(?:the|that)\s+)?table)?\b"
            r".*?\b(?:insert(?:ed)?|add(?:ed)?)\s+at\s+the\s+end\s*[—–-]?\s*"
            r"(?P<payload>.+)$",
            text,
            re.I,
        )
    if column_end_entry_insert_match is not None:
        column_token = (
            column_end_entry_insert_match.group("column_ordinal")
            or column_end_entry_insert_match.group("column_number")
        )
        column_index = _uk_ordinal_to_int(column_token or "")
        inserted_text = _strip_schedule_entry_payload(
            column_end_entry_insert_match.group("payload")
        )
        if column_index is not None and column_index >= 1 and inserted_text:
            if _UK_EXPLICIT_ENTRY_LABEL_COLUMN_CLAIM_RE.search(text) is not None:
                return None
            source_list_payload = _uk_column_entry_list_row_payload(
                extracted_el,
                source_root=source_root,
                column_index=column_index,
            )
            if (
                source_list_payload is None
                and _column_end_payload_needs_owned_list(inserted_text)
            ):
                return None
            source_payload_mode = (
                "column_entry_list_rows"
                if source_list_payload is not None
                else "column_entry_text"
            )
            source_payload_shape = (
                str(source_list_payload.attrs.get("source_payload_shape") or "")
                if source_list_payload is not None
                else ""
            )
            return {
                "rule_id": UK_TABLE_ENTRY_ROW_INSERT_RULE_ID,
                "selector_mode": "column_final_entry",
                "direction": "after",
                "column_index": column_index,
                "entry_index": 1,
                "relating_text": "final entry",
                "inserted_text": inserted_text,
                "source_payload_mode": source_payload_mode,
                **(
                    {"source_payload_shape": source_payload_shape}
                    if source_payload_shape
                    else {}
                ),
                "table_label": table_match.group(1) if table_match is not None else "",
                "source_names_table": source_names_table,
                "original_target": legal_address_identity_token(target),
                "target_ref": target_ref,
                **(
                    {
                        "source_payload_shape": "direct_text_following_entry"
                    }
                    if (
                        "following entry" in text.lower()
                        and extracted_el is not None
                        and _tag(extracted_el) == "BlockAmendment"
                        and {_tag(child) for child in list(extracted_el)} == {"Text"}
                    )
                    else {}
                ),
            }
    column_final_entry_insert_match = re.search(
        r"\bin\s+(?:the\s+)?"
        r"(?:(?P<column_ordinal>first|second|third|fourth|fifth|sixth|seventh|eighth|ninth|tenth)\s+column|"
        r"column\s+(?P<column_number>\d+))"
        r"(?:\s+of\s+(?:(?:the|that)\s+)?table)?\b"
        r".*?\bafter\s+(?:the\s+)?final\s+entry\s+"
        r"(?:insert(?:ed)?|there\s+(?:shall\s+be|is|are)\s+inserted)\s*[—–-]?\s*"
        r"(?P<payload>.+)$",
        text,
        re.I,
    )
    if column_final_entry_insert_match is not None:
        column_token = (
            column_final_entry_insert_match.group("column_ordinal")
            or column_final_entry_insert_match.group("column_number")
        )
        column_index = _uk_ordinal_to_int(column_token or "")
        inserted_text = _strip_schedule_entry_payload(
            column_final_entry_insert_match.group("payload")
        )
        if column_index is not None and column_index >= 1 and inserted_text:
            return {
                "rule_id": UK_TABLE_ENTRY_ROW_INSERT_RULE_ID,
                "selector_mode": "column_final_entry",
                "direction": "after",
                "column_index": column_index,
                "entry_index": 1,
                "relating_text": "final entry",
                "inserted_text": inserted_text,
                "source_payload_mode": "column_entry_text",
                "table_label": table_match.group(1) if table_match is not None else "",
                "source_names_table": source_names_table,
                "original_target": legal_address_identity_token(target),
                "target_ref": target_ref,
            }
    each_column_final_entry_insert_match = re.search(
        r"\bin\s+each\s+column\s+of\s+(?:the\s+)?table\b"
        r".*?\bafter\s+(?:the\s+)?final\s+entry\s+"
        r"(?:insert(?:ed)?|there\s+(?:shall\s+be|is|are)\s+inserted)\s*[—–-]?\s*"
        r"(?P<payload>.+)$",
        text,
        re.I,
    )
    if each_column_final_entry_insert_match is not None:
        inserted_text = _strip_schedule_entry_payload(
            each_column_final_entry_insert_match.group("payload")
        )
        if inserted_text:
            return {
                "rule_id": UK_TABLE_ENTRY_ROW_INSERT_RULE_ID,
                "selector_mode": "each_column_final_entry",
                "direction": "after",
                "column_index": 1,
                "entry_index": 1,
                "relating_text": "final entry",
                "inserted_text": inserted_text,
                "source_payload_mode": "each_column_entry_text",
                "table_label": table_match.group(1) if table_match is not None else "",
                "source_names_table": source_names_table,
                "original_target": legal_address_identity_token(target),
                "target_ref": target_ref,
            }
    each_column_final_words_insert_match = _UK_TABLE_EACH_COLUMN_FINAL_WORDS_INSERT_RE.search(
        text
    )
    if target_names_table and each_column_final_words_insert_match is not None:
        inserted_text = _strip_schedule_entry_payload(
            each_column_final_words_insert_match.group("payload")
        )
        if inserted_text:
            return {
                "rule_id": UK_TABLE_ENTRY_ROW_INSERT_RULE_ID,
                "selector_mode": "each_column_final_entry",
                "direction": "after",
                "column_index": 1,
                "entry_index": 1,
                "relating_text": "final entry",
                "inserted_text": inserted_text,
                "source_payload_mode": "each_column_entry_text",
                "source_payload_shape": "each_column_final_words_direct_text",
                "source_construct_rule_id": UK_TABLE_EACH_COLUMN_FINAL_WORDS_INSERT_RULE_ID,
                "table_label": table_match.group(1) if table_match is not None else "",
                "source_names_table": source_names_table,
                "original_target": legal_address_identity_token(target),
                "target_ref": target_ref,
            }
    if implicit_subsection_entry_group is not None and not source_names_table:
        relating_text = " ".join(implicit_subsection_entry_group.group("relating").split()).strip(" ,;.")
        inserted_text = _strip_schedule_entry_payload(implicit_subsection_entry_group.group("payload"))
        if relating_text:
            return {
                "rule_id": UK_TABLE_ENTRY_ROW_INSERT_RULE_ID,
                "selector_mode": "entry_group_heading",
                "direction": "after",
                "relating_text": relating_text,
                "inserted_text": inserted_text,
                "source_payload_mode": "table_rows",
                "source_names_table": False,
                "original_target": legal_address_identity_token(target),
                "target_ref": target_ref,
            }
    match = re.search(
        r"\bafter\s+the\s+"
        r"(?P<entry>first|second|third|fourth|fifth|sixth|seventh|eighth|ninth|tenth|\d+(?:st|nd|rd|th)?)\s+"
        r"entry\s+in\s+the\s+"
        r"(?P<column>first|second|third|fourth|fifth|sixth|seventh|eighth|ninth|tenth|\d+(?:st|nd|rd|th)?)\s+"
        r"column\s+relating\s+to\s+(?:the\s+)?(?P<relating>.+?)\s+"
        r"insert(?:ed)?\s*[—–-]?\s*(?P<payload>.+)$",
        text,
        re.I,
    )
    if match is not None:
        entry_index = _uk_ordinal_to_int(match.group("entry"))
        column_index = _uk_ordinal_to_int(match.group("column"))
        relating_text = " ".join(match.group("relating").split()).strip(" ,;.")
        inserted_text = _strip_schedule_entry_payload(match.group("payload"))
        if (
            entry_index is None
            or column_index is None
            or entry_index < 1
            or column_index < 2
            or not relating_text
            or not inserted_text
        ):
            return None
        return {
            "rule_id": UK_TABLE_ENTRY_ROW_INSERT_RULE_ID,
            "selector_mode": "ordinal_column",
            "direction": "after",
            "column_index": column_index,
            "entry_index": entry_index,
            "relating_text": relating_text,
            "inserted_text": inserted_text,
            "table_label": table_match.group(1) if table_match is not None else "",
            "source_names_table": source_names_table,
            "original_target": legal_address_identity_token(target),
            "target_ref": target_ref,
        }
    relating_match = re.search(
        r"\bafter\s+(?:the\s+)?entry\s+in\s+the\s+table\s+"
        r"relating\s+to\s+(?:the\s+)?(?P<relating>.+?)\s+"
        r"insert(?:ed)?\s*[—–-]?\s*(?P<payload>.+)$",
        text,
        re.I,
    )
    if relating_match is None:
        return None
    relating_text = " ".join(relating_match.group("relating").split()).strip(" ,;.")
    inserted_text = _strip_schedule_entry_payload(relating_match.group("payload"))
    if not relating_text or not inserted_text:
        return None
    return {
        "rule_id": UK_TABLE_ENTRY_ROW_INSERT_RULE_ID,
        "selector_mode": "relating_entry",
        "direction": "after",
        "column_index": 1,
        "entry_index": 1,
        "relating_text": relating_text,
        "inserted_text": inserted_text,
        "table_label": table_match.group(1) if table_match is not None else "",
        "source_names_table": source_names_table,
        "original_target": legal_address_identity_token(target),
        "target_ref": target_ref,
    }


def _source_prior_inserted_words_anchor_context(
    *,
    extracted_el: ET._Element | None,
    source_root: ET._Element | None,
    source_parent_label: str,
    source_label: str,
    rule_id: str,
) -> dict[str, str]:
    """Resolve "words inserted by sub-paragraph ... above" to a prior source row."""
    if source_root is None or extracted_el is None:
        return {}
    wanted_label = _clean_num(source_label)
    wanted_parent_label = _clean_num(source_parent_label)
    if not wanted_label or not wanted_parent_label:
        return {}
    extracted_id = extracted_el.get("id") or extracted_el.get("Id")
    current_ancestors = frozenset(_source_ancestor_chain(source_root, extracted_el))
    prior: list[ET._Element] = []

    def _walk(node: ET._Element) -> bool:
        if node is extracted_el or (extracted_id and node.get("id") == extracted_id):
            return True
        prior.append(node)
        for child in node:
            if _walk(child):
                return True
        return False

    if not _walk(source_root):
        return {}
    for candidate in reversed(prior):
        if _clean_num(_direct_structural_num(candidate)) != wanted_label:
            continue
        candidate_ancestors = _source_ancestor_chain(source_root, candidate)
        source_parent_index = next(
            (
                index
                for index, ancestor in enumerate(candidate_ancestors)
                if _clean_num(_direct_structural_num(ancestor)) == wanted_parent_label
            ),
            None,
        )
        if source_parent_index is None or source_parent_index + 1 >= len(candidate_ancestors):
            continue
        if candidate_ancestors[source_parent_index + 1] not in current_ancestors:
            continue
        candidate_text = " ".join(_text_content(candidate).split())
        parent_preamble = (
            _source_text_before_extracted_child(candidate_ancestors[0], candidate)
            if candidate_ancestors
            else ""
        )
        candidate_surfaces = (candidate_text, parent_preamble)
        if not any("insert" in surface.lower() for surface in candidate_surfaces):
            continue
        inserted_match = next(
            (
                match
                for surface in candidate_surfaces
                for match in (
                    re.search(
                        r"\b(?:words?|entry)\s+[“\"'‘](?P<anchor>.*?)[”\"'’]\s+"
                        r"(?:shall\s+be|is|are)\s+inserted\b",
                        surface,
                        re.I,
                    ),
                )
                if match is not None
            ),
            None,
        )
        if inserted_match is not None:
            anchor = _strip_schedule_entry_payload(inserted_match.group("anchor"))
        else:
            quoted = re.findall(r"[“\"'‘](.*?)[”\"'’]", candidate_text)
            if len(quoted) != 1:
                continue
            anchor = _strip_schedule_entry_payload(quoted[0])
        if not anchor:
            continue
        return {
            "relating_text": anchor,
            "source_context_rule_id": rule_id,
            "source_context": "prior_source_inserted_words_anchor",
            "source_anchor_label": wanted_label,
            "source_anchor_id": str(candidate.get("id") or candidate.get("Id") or ""),
        }
    return {}


def _uk_table_entry_row_replace_selector(
    *,
    target_ref: str,
    target: LegalAddress,
    extracted_text: str | None,
    extracted_el: ET._Element | None = None,
    source_root: ET._Element | None = None,
    source_context: UKSourceTableEntryFollowingReplacementContext | None = None,
) -> dict[str, Any] | None:
    """Extract a source-owned table-entry replacement selector."""
    text = " ".join((extracted_text or "").split())
    if not text:
        return None
    target_surface = f"{target_ref} {target}".lower()
    if "table" not in target_surface and "table" not in text.lower():
        return None
    # A flattened ``in the Nth column ... for the entries relating to ...
    # substitute \"X\"`` sentence is a typed multi-cell text patch.  Do not
    # route it through the structural row-replace lane, which correctly
    # requires a BlockAmendment row payload for genuine row replacement.
    if _uk_table_entry_relating_cells_text_selector(
        target_ref=target_ref,
        target=target,
        extracted_text=text,
        source_names_containing_target=False,
    ) is not None:
        return None
    source_context = source_context or (
        _uk_source_parent_table_entry_following_replacement_context(
            target_ref=target_ref,
            extracted_el=extracted_el,
            source_root=source_root,
        )
        if extracted_el is not None and source_root is not None
        else None
    )
    if source_context is not None:
        return {
            "rule_id": UK_TABLE_ENTRY_ROW_REPLACE_RULE_ID,
            "selector_mode": "relating_entry_column",
            "relating_texts": (source_context.source_anchor_normalized_text,),
            "source_payload_mode": "direct_text_following_entries",
            "source_payload_shape": source_context.source_payload_shape,
            "source_names_table": True,
            "source_parent_rule_id": source_context.rule_id,
            "source_anchor_rule_id": source_context.source_anchor_rule_id,
            "source_anchor_text": source_context.source_anchor_text,
            "source_anchor_normalized_text": source_context.source_anchor_normalized_text,
            "source_parent_id": source_context.source_parent_id,
            "source_parent_instruction": source_context.source_parent_instruction,
            "source_parent_mode": source_context.source_parent_mode,
            "source_table_section": source_context.source_table_section,
            "column_index": source_context.column_index,
            "source_column_only": True,
            "source_payload_element_id": source_context.payload_element_id,
            "source_payload_entries": source_context.payload_entries,
            "allow_unique_descendant_table": True,
            "table_carrier_source": "typed_effect_target",
            "table_carrier_rule_id": UK_TABLE_TYPED_TARGET_TABLE_CARRIER_RULE_ID,
            "source_column_preservation_rule_id": (
                UK_TABLE_ENTRY_ROW_REPLACE_COLUMN_PRESERVATION_RULE_ID
            ),
            "original_target": legal_address_identity_token(target),
            "target_ref": target_ref,
        }
    match = re.search(
        r"\bfor\s+the\s+entries\s+relating\s+to\s+(?:the\s+)?(?P<anchors>.+?)\s+"
        r"substitut(?:e|ed)\s*[—–-]?",
        text,
        re.I,
    )
    if match is None:
        return None
    anchors_text = " ".join(match.group("anchors").split()).strip(" ,;.")
    relating_texts = tuple(
        re.sub(r"^the\s+", "", part.strip(" ,;."), flags=re.I)
        for part in re.split(r"\s+and\s+|,\s*", anchors_text)
        if part.strip(" ,;.")
    )
    if len(relating_texts) < 2:
        return None
    return {
        "rule_id": UK_TABLE_ENTRY_ROW_REPLACE_RULE_ID,
        "selector_mode": "relating_entries",
        "relating_texts": relating_texts,
        "source_payload_mode": "table_rows",
        "source_names_table": "table" in text.lower(),
        "original_target": legal_address_identity_token(target),
        "target_ref": target_ref,
    }


def _uk_table_column_text_patch_selector(
    *,
    target_ref: str,
    target: LegalAddress,
    extracted_text: str | None,
) -> dict[str, Any] | None:
    """Extract a unique-column preimage selector for broad schedule/part table text patches."""
    text = " ".join((extracted_text or "").split())
    if not text:
        return None
    if "table" in " ".join((target_ref, str(target))).lower():
        return None
    if _UK_ENTRY_OR_ENTRIES_RE.search(text):
        return None
    target_kind = target.path[-1][0] if target.path else ""
    if target_kind not in {"schedule", "part"}:
        return None
    column_match = re.search(
        r"\bin\s+column\s+(?P<column>first|second|third|fourth|fifth|sixth|seventh|eighth|ninth|tenth|\d+(?:st|nd|rd|th)?)\b",
        text,
        flags=re.I,
    )
    if column_match is None:
        return None
    column_index = _uk_ordinal_to_int(column_match.group("column"))
    if column_index is None or column_index < 1:
        return None
    fragments = parse_fragment_substitution(text)
    if not fragments:
        return None
    match_text = str(fragments[0].get("original") or "").strip()
    if not match_text:
        return None
    return {
        "rule_id": UK_TABLE_COLUMN_TEXT_PATCH_RULE_ID,
        "selector_mode": "unique_column_text",
        "column_index": column_index,
        "match_text": match_text,
        "target_ref": target_ref,
        "original_target": legal_address_identity_token(target),
    }


def _uk_broad_table_entry_instruction(
    *,
    target_ref: str,
    target: LegalAddress,
    extracted_text: str | None,
    extracted_el: ET._Element | None = None,
    source_root: ET._Element | None = None,
    effect_type: str = "",
) -> dict[str, Any] | None:
    """Detect table-entry instructions that are unsafe as broad host mutations."""
    text = " ".join((extracted_text or "").split())
    if not text:
        return None
    target_surface = f"{target_ref} {target}".lower()
    target_names_table = "table" in target_surface
    norm = _source_instruction_surface(text).lower()
    if "corresponding entry" in norm:
        return None
    if not target_names_table and not _UK_TABLE_OR_COLUMN_TOKEN_RE.search(norm):
        return None
    has_entry_text = (
        _UK_TABLE_ENTRY_TOKEN_RE.search(norm) is not None
        or (target_names_table and _UK_TABLE_AFTER_ENTRY_LABEL_RE.search(norm) is not None)
        or (target_names_table and _UK_TABLE_AFTER_THAT_ENTRY_RE.search(norm) is not None)
        or (
            target_names_table
            and _UK_TABLE_AFTER_RELATING_ENTRY_RE.search(norm) is not None
        )
        or (
            target_names_table
            and _UK_TABLE_APPROPRIATE_PLACE_RE.search(norm) is not None
        )
    )
    has_column_instruction = (
        re.search(r"\bin\s+column\s+\d+\b|\bin\s+the\s+\w+\s+column\b", norm) is not None
        or (
            target_names_table
            and re.search(
                r"\bbetween\s+the\s+\w+\s+and\s+\w+\s+columns?\b",
                norm,
            )
            is not None
        )
    )
    has_row_instruction = (
        target_names_table
        and re.search(
            r"\b(?:after|before)\s+row\s+[0-9A-Za-z]+"
            r"(?:\s+\([^)]*\))?\s+insert(?:ed)?\b",
            norm,
        )
        is not None
    )
    has_table_child_instruction = (
        target_names_table
        and re.search(
            r"\b(?:after|before)\s+(?:paragraph|sub-?paragraph)\s*"
            r"\([0-9A-Za-z]+\)\s+insert(?:\b|\s*[—-])",
            norm,
        )
        is not None
    )
    if (
        not has_entry_text
        and not has_column_instruction
        and not has_row_instruction
        and not has_table_child_instruction
    ):
        return None
    effect_type_norm = str(effect_type or "").strip().lower()
    source_supplies_action = re.search(
        r"\b(?:insert|inserted|substitute|substituted|omit|omitted|repeal|repealed|amend|amended|add|added)\b",
        norm,
    ) is not None
    effect_supplies_entry_action = effect_type_norm in {
        "entry inserted",
        "entry repealed",
        "entry omitted",
    }
    if not source_supplies_action and not effect_supplies_entry_action:
        return None
    if re.search(r"\bafter\s+that\s+entry\b", norm):
        entry_shape = "deictic_table_entry"
    elif re.search(r"\b(?:after|before)\s+entry\s+[0-9A-Za-z]+\b", norm):
        entry_shape = "numbered_entry"
    elif re.search(r"\bafter\s+the\s+entry\s+in\s+the\s+table\s+relating\s+to\b", norm):
        entry_shape = "relating_entry"
    elif target_names_table and re.search(r"\b(?:the\s+)?(?:entry|entries)\s+relating\s+to\b", norm):
        entry_shape = "relating_entry"
    elif target_names_table and re.search(r"\bat\s+the\s+appropriate\s+place\b", norm):
        entry_shape = "appropriate_place_table_entry"
    elif re.search(r"\bbetween\s+the\s+\w+\s+and\s+\w+\s+columns?\b", norm):
        entry_shape = "between_columns"
    elif re.search(r"\b(?:in|after|before)\s+(?:the\s+)?(?:first|second|third|fourth|fifth|sixth|seventh|eighth|ninth|tenth|\d+(?:st|nd|rd|th)?)\s+entry\b", norm):
        entry_shape = "ordinal_entry"
    elif re.search(r"\bentry\s+number\s+\d+\b", norm):
        entry_shape = "numbered_entry"
    elif has_row_instruction:
        entry_shape = "numbered_row"
    elif has_table_child_instruction:
        entry_shape = "table_child_structural_insert"
    elif re.search(r"\bentries?\s+specified\b", norm):
        entry_shape = "specified_entries"
    elif has_column_instruction:
        entry_shape = "column_instruction"
    else:
        return None
    inserted_table_rows: tuple[tuple[str, ...], ...] = ()
    if re.search(r"\b(?:insert|inserted|add|added)\b", norm):
        inserted_table_rows = _inserted_table_payload_rows(extracted_el)
    return {
        "target_ref": target_ref,
        "target": legal_address_identity_token(target),
        "entry_shape": entry_shape,
        "inserted_table_rows": inserted_table_rows,
        "source_action": (
            "source_text"
            if source_supplies_action
            else f"effect_type:{effect_type_norm}"
        ),
        **(
            _uk_table_child_structural_insert_detail(
                extracted_text=extracted_text,
                extracted_el=extracted_el,
                source_root=source_root,
            )
            if entry_shape == "table_child_structural_insert"
            else {}
        ),
    }


def _uk_embedded_table_payload_structural_substitution(
    *,
    target_ref: str,
    target: LegalAddress,
    extracted_text: str | None,
) -> dict[str, Any] | None:
    """Detect structural substitution sources whose payload embeds a table.

    This is not a table-entry instruction even though the flattened source text
    contains "table", "entry", and "column" words. The executable source action
    is the structural substitution before the amendment payload.
    """
    text = " ".join((extracted_text or "").split())
    if not text:
        return None
    target_surface = f"{target_ref} {target}".lower()
    if "table" in target_surface:
        return None
    target_kind = _addr_leaf_kind(target)
    if target_kind not in {"paragraph", "subsection"}:
        return None
    norm = text.lower()
    if not _UK_TABLE_ENTRY_OR_COLUMN_TOKEN_RE.search(norm):
        return None
    structural_match = _UK_TABLE_STRUCTURAL_SUBSTITUTION_RE.search(norm)
    if structural_match is None:
        return None
    if structural_match.group("kind") != target_kind:
        return None
    return {
        "target_ref": target_ref,
        "target": legal_address_identity_token(target),
        "source_action": f"{target_kind}_substitution",
    }


def _uk_embedded_table_payload_structural_insertion(
    *,
    target_ref: str,
    target: LegalAddress,
    extracted_text: str | None,
) -> dict[str, Any] | None:
    """Detect structural insertion sources whose payload embeds table vocabulary.

    Large UK inserted blocks can contain the words "table", "entry", or
    "column" inside the new provision body. That vocabulary is payload text, not
    a table-entry amendment instruction, when the source action is an explicit
    structural insertion and the affected target is one of the inserted
    provisions.
    """
    text = " ".join((extracted_text or "").split())
    if not text:
        return None
    target_surface = f"{target_ref} {target}".lower()
    if "table" in target_surface:
        return None
    target_kind = _addr_leaf_kind(target)
    target_label = _addr_leaf_label(target)
    if target_kind not in {"section", "paragraph", "article"} or not target_label:
        return None
    norm = text.lower()
    if not re.search(r"\b(?:table|column|columns|entry|entries)\b", norm):
        return None
    if not re.search(
        r"\b(?:after|before)\s+(?:section|s\.|paragraph|para\.|article|art\.)\s+"
        r"[0-9a-z().]+\s+insert(?:ed)?\b",
        norm,
    ):
        return None
    if re.search(rf"\b{re.escape(target_label.lower())}\b", norm) is None:
        return None
    return {
        "target_ref": target_ref,
        "target": legal_address_identity_token(target),
        "source_action": "structural_insertion",
        "target_kind": target_kind,
    }


def _uk_parent_target_before_table_marker(target: LegalAddress) -> LegalAddress | None:
    path: list[tuple[str, str]] = []
    for kind, label in target.path:
        kind_norm = str(kind or "").lower()
        label_norm = str(label or "").lower()
        if kind_norm in {"table", "cell", "row"} or label_norm == "table":
            break
        path.append((str(kind), str(label or "")))
    if not path or len(path) == len(target.path):
        return None
    return dc_replace(
        target,
        path=tuple(path),
        ordinals=tuple(
            (index, ordinal)
            for index, ordinal in target.ordinals
            if index < len(path)
        ),
    )


def _uk_schedule_table_end_rows_selector(
    *,
    target_ref: str,
    target: LegalAddress,
    extracted_text: str | None,
) -> dict[str, Any] | None:
    """Detect source-owned table rows inserted at the end of a schedule table."""
    if _addr_container(target) != "schedule" or _addr_leaf_kind(target) != "schedule":
        return None
    text = " ".join((extracted_text or "").split())
    if not text:
        return None
    raw_target_label = _addr_leaf_label(target)
    if not raw_target_label:
        return None
    target_label = re.escape(raw_target_label)
    if not re.search(
        rf"\bat\s+the\s+end\s+of\s+schedule\s+{target_label}\b.*\binsert\b",
        text,
        re.I,
    ):
        return None
    return {
        "rule_id": UK_SCHEDULE_TABLE_END_ROWS_RULE_ID,
        "direction": "end",
        "target": legal_address_identity_token(target),
        "target_ref": target_ref,
        "source_phrase": "at the end of schedule",
    }


def _uk_schedule_list_entry_table_payload(extracted_el: ET._Element | None) -> IRNode | None:
    amendment = _first_amendment_container(extracted_el)
    if amendment is None or _tag(amendment) != "BlockAmendment":
        return None
    tables = [
        el
        for el in amendment.iter()
        if el is not amendment and _tag(el).lower() == "table"
    ]
    if len(tables) != 1:
        return None
    table_node = _parse_uk_table_payload(tables[0], None, force_active=True)
    if table_node is None or _uk_kind_value(table_node.kind) != "table":
        return None
    row_children = [
        child
        for child in table_node.children
        if _uk_kind_value(child.kind) == "row"
    ]
    if not row_children:
        return None
    return table_node


def _source_root_element_by_id(
    source_root: ET._Element | None,
    extracted_el: ET._Element | None,
) -> ET._Element | None:
    if source_root is None or extracted_el is None:
        return extracted_el
    extracted_id = str(extracted_el.get("id") or "")
    if not extracted_id:
        return extracted_el
    # The extraction walk already builds duplicate-preserving raw ``id``/``eId``
    # buckets for this root.  Reuse that evidence index, but retain the old
    # exact-``id`` predicate: an ``eId``-only element is not a match for this
    # helper, and duplicate exact IDs still resolve in document order.  This is
    # source lookup only; target resolution and replay authorization remain in
    # the typed selector below.
    for candidate in _source_elements_by_id(source_root).get(extracted_id, ()):
        if str(candidate.get("id") or "") == extracted_id:
            return candidate
    return extracted_el


def _uk_source_parent_table_entry_following_replacement_context(
    *,
    target_ref: str,
    extracted_el: ET._Element | None,
    source_root: ET._Element | None,
) -> UKSourceTableEntryFollowingReplacementContext | None:
    """Recognize a carried direct-text ``following entries`` substitution.

    This is intentionally narrower than the ordinary row-replace parser.  It
    requires all of the following source witnesses: an explicit table target,
    a nearest source-local parent instruction naming that table and one
    physical column, the singular ``entry relating to`` grammar, and one
    ``BlockAmendment`` with exactly one direct ``Text`` child containing a
    bounded semicolon-delimited citation list.  A broad ancestor or a mixed
    payload shape is a residual, never a reason to widen this lane.
    """
    if extracted_el is None or source_root is None:
        return None
    target_surface = str(target_ref or "").lower()
    if "table" not in target_surface:
        return None
    resolved_extracted = _source_root_element_by_id(source_root, extracted_el)
    amendment = _first_amendment_container(resolved_extracted)
    if amendment is None or _tag(amendment) != "BlockAmendment":
        return None
    direct_children = tuple(amendment)
    if len(direct_children) != 1 or _tag(direct_children[0]) != "Text":
        return None
    payload_text = _normalized_element_text(direct_children[0])
    if not payload_text or not payload_text.endswith(";"):
        return None
    payload_segments = [" ".join(part.split()).strip(" ,") for part in payload_text.split(";")]
    if len(payload_segments) < 3 or payload_segments[-1] or len(payload_segments[:-1]) > 8:
        return None
    # The semicolon is part of each enacted table entry, not merely the
    # separator between flattened source fragments.  Preserve it so later
    # source-owned text patches (for example the 2001 replacement of the
    # ``section 552(1) to (4);`` entry) see their exact preimage.
    payload_entries = tuple(f"{entry};" for entry in payload_segments[:-1])
    if len(payload_entries) < 2 or any(
        _UK_TABLE_ENTRY_ROW_REPLACE_DIRECT_TEXT_ENTRY_RE.fullmatch(entry) is None
        for entry in payload_entries
    ):
        return None

    target_section_match = re.search(
        r"\b(?:section|s)\s*[:.]?\s*(?P<section>[0-9]+[A-Za-z]*)\b",
        target_ref,
        re.I,
    )
    target_section = (
        str(target_section_match.group("section") or "")
        if target_section_match is not None
        else ""
    )
    if not target_section:
        return None

    ancestors = _source_ancestor_chain(source_root, resolved_extracted)
    if not ancestors:
        return None
    for ancestor_index, ancestor in enumerate(ancestors):
        instruction = _source_local_instruction_text_for_carried_payload(ancestor)
        instruction = " ".join(str(instruction or "").split()).strip()
        if not instruction:
            continue
        # The nearest non-empty instruction owns the carried payload.  A
        # non-table provision must terminate the search before a broad Part or
        # Body can donate an unrelated table marker.
        if "table" not in instruction.casefold():
            return None
        source_match = _UK_SOURCE_PARENT_TABLE_ENTRY_FOLLOWING_REPLACEMENT_RE.search(
            instruction
        )
        if source_match is None:
            return None
        if not _source_text_names_section_label(instruction, target_section):
            return None
        column_match = _UK_SOURCE_PARENT_TABLE_COLUMN_RE.search(
            instruction[: source_match.end()]
        )
        if column_match is None:
            return None
        column_token = (
            column_match.group("column_ordinal")
            or column_match.group("column_number")
        )
        column_index = _uk_ordinal_to_int(column_token or "")
        if column_index is None or column_index < 1:
            return None
        source_anchor_text = " ".join(
            str(source_match.group("relating") or "").split()
        ).strip(" ,;.")
        if not source_anchor_text:
            return None
        source_anchor_normalized = ""
        for stem_builder in (
            _uk_statutory_citation_stem,
            _uk_regulations_citation_stem,
            _uk_schedule_citation_stem,
        ):
            source_anchor_normalized = stem_builder(source_anchor_text)
            if source_anchor_normalized:
                break
        if not source_anchor_normalized:
            return None
        instruction_lead = instruction[: source_match.end()].strip()
        trailing = instruction[source_match.end() :].lstrip()
        if trailing.startswith(("—", "–", "-")):
            instruction_lead = f"{instruction_lead}{trailing[0]}"
        source_parent_id = str(ancestor.get("id") or ancestor.get("eId") or "")
        if not source_parent_id:
            source_parent_id = next(
                (
                    str(candidate.get("id") or candidate.get("eId"))
                    for candidate in ancestors[ancestor_index + 1 :]
                    if candidate.get("id") or candidate.get("eId")
                ),
                "",
            )
        return UKSourceTableEntryFollowingReplacementContext(
            source_parent_id=source_parent_id,
            source_parent_instruction=instruction_lead,
            source_parent_mode="single_entry_following_entries",
            source_table_section=target_section,
            source_anchor_text=source_anchor_text,
            source_anchor_normalized_text=source_anchor_normalized,
            column_index=column_index,
            payload_entries=payload_entries,
            payload_element_id=str(amendment.get("id") or amendment.get("eId") or ""),
            source_payload_shape="direct_text_following_entries",
        )
    return None


def _uk_source_parent_table_entry_following_replacement_payload(
    context: UKSourceTableEntryFollowingReplacementContext,
) -> IRNode:
    """Build a column-only table payload from an admitted source context."""
    max_column_index = context.column_index
    rows = tuple(
        IRNode(
            kind=IRNodeKind.ROW,
            label=None,
            attrs={
                "source_rule_id": UK_TABLE_ENTRY_ROW_REPLACE_DIRECT_TEXT_PAYLOAD_RULE_ID,
                "source_payload_shape": context.source_payload_shape,
                "source_column_only": "true",
                "source_column_index": str(context.column_index),
            },
            children=tuple(
                IRNode(
                    kind=IRNodeKind.CELL,
                    label=None,
                    text=entry if column_index == context.column_index else "",
                    attrs={
                        "source_rule_id": UK_TABLE_ENTRY_ROW_REPLACE_DIRECT_TEXT_PAYLOAD_RULE_ID,
                        "column_index": str(column_index),
                        "source_column_only": "true",
                    },
                )
                for column_index in range(1, max_column_index + 1)
            ),
        )
        for entry in context.payload_entries
    )
    return IRNode(
        kind=IRNodeKind.TABLE,
        label=None,
        attrs={
            "source_rule_id": UK_TABLE_ENTRY_ROW_REPLACE_DIRECT_TEXT_PAYLOAD_RULE_ID,
            "source_payload_shape": context.source_payload_shape,
            "source_column_only": "true",
            "source_column_index": str(context.column_index),
            "source_payload_element_id": context.payload_element_id,
        },
        children=rows,
    )


def _uk_column_entry_list_row_payload(
    extracted_el: ET._Element | None,
    *,
    source_root: ET._Element | None = None,
    column_index: int = 0,
    column_indices: tuple[int, ...] = (),
    allow_direct_text: bool = False,
) -> IRNode | None:
    extracted_el = _source_root_element_by_id(source_root, extracted_el)
    amendment = _first_amendment_container(extracted_el)
    selected_column_set: set[int] = set()
    for index in column_indices:
        if type(index) is not int or index < 1:
            raise ValueError(
                "column_indices must contain positive typed integers after selector validation"
            )
        selected_column_set.add(index)
    selected_columns = tuple(sorted(selected_column_set))
    if not selected_columns and column_index >= 1:
        selected_columns = (column_index,)
    if (
        amendment is None
        or not selected_columns
        or (
            _tag(amendment) != "BlockAmendment"
            and not (
                allow_direct_text
                and len(selected_columns) > 1
                and _tag(amendment) == "InlineAmendment"
            )
        )
    ):
        return None
    lists = [
        el
        for el in amendment.iter()
        if el is not amendment and _tag(el) == "UnorderedList"
    ]
    payload_shape = "unordered_list"
    direct_children: tuple[ET._Element, ...] = ()
    direct_text_payloads: tuple[str, ...] = ()
    if len(lists) != 1:
        if allow_direct_text:
            # A small historical UK source lane carries one row entry as a
            # direct ``Text`` child of ``BlockAmendment`` rather than an
            # ``UnorderedList``.  Admit only that exact one-child shape when
            # the selector has already proved the distinct first/second-column
            # parent construction.  Never flatten a multi-child or mixed
            # BlockAmendment here.
            direct_children = tuple(amendment)
            if len(direct_children) == 1 and _tag(direct_children[0]) == "Text":
                if not _normalized_element_text(direct_children[0]):
                    return None
                payload_shape = "direct_text"
            elif _tag(amendment) == "InlineAmendment" and not direct_children:
                # The current publication lane sometimes stores the quoted
                # entry directly as the InlineAmendment's text (without a
                # child Text element).  Admit only this one-payload shape
                # under the already-proven selected-column selector.
                inline_text = _normalized_element_text(amendment)
                if not inline_text:
                    return None
                direct_text_payloads = (inline_text,)
                payload_shape = "inline_text"
            else:
                return None
        else:
            # Current UK XML sometimes preserves the same source list as direct
            # P2para siblings instead of an UnorderedList (the enacted lane for
            # ukpga/2005/5 uses the latter).  Admit only the exact typed sibling
            # shape: one BlockAmendment whose direct children are all P2para
            # elements, each carrying one non-empty Text payload.  Flat text,
            # mixed structural children, and nested containers remain rejected.
            direct_children = tuple(amendment)
            if not direct_children or any(_tag(child) != "P2para" for child in direct_children):
                return None
            if any(
                sum(1 for descendant in child.iter() if _tag(descendant) == "Text") != 1
                or not _normalized_element_text(child)
                for child in direct_children
            ):
                return None
            payload_shape = "direct_p2para_list"
    list_items = tuple(lists[0]) if lists else ()
    rows: list[IRNode] = []
    if list_items:
        entry_texts = tuple(
            _normalized_element_text(item)
            for item in list_items
            if _tag(item) == "ListItem"
        )
    elif direct_text_payloads:
        entry_texts = direct_text_payloads
    else:
        entry_texts = tuple(_normalized_element_text(item) for item in direct_children)
    max_column_index = max(selected_columns)
    column_scope = (
        "selected_columns" if len(selected_columns) > 1 else "column"
    )
    for raw_text in entry_texts:
        text = _strip_schedule_entry_payload(raw_text)
        if not text:
            continue
        rows.append(
            IRNode(
                kind=IRNodeKind.ROW,
                label=None,
                attrs={
                    "source_rule_id": "uk_table_column_entry_list_row",
                    "source_payload_shape": payload_shape,
                },
                children=tuple(
                    IRNode(
                        kind=IRNodeKind.CELL,
                        label=None,
                        text=text if cell_index in selected_columns else "",
                        attrs={
                            "source_rule_id": "uk_table_column_entry_list_cell",
                            "column_index": str(cell_index),
                            "column_scope": column_scope,
                        },
                    )
                    for cell_index in range(1, max_column_index + 1)
                ),
            )
        )
    if not rows:
        return None
    return IRNode(
        kind=IRNodeKind.TABLE,
        label=None,
        attrs={
            "source_rule_id": "uk_table_column_entry_list_rows_payload",
            "source_payload_shape": payload_shape,
            **(
                {
                    "source_payload_rule_id": (
                        UK_TABLE_SELECTED_COLUMNS_INLINE_TEXT_PAYLOAD_RULE_ID
                    )
                }
                if payload_shape == "inline_text"
                else {}
            ),
            "target_column_index": str(column_index) if column_index >= 1 else "",
            "target_column_scope": column_scope,
            "target_column_indices": ",".join(str(index) for index in selected_columns),
        },
        children=tuple(rows),
    )


def _column_end_payload_needs_owned_list(inserted_text: str) -> bool:
    text = " ".join(inserted_text.split()).strip()
    return bool(
        re.search(
            r";\s+(?:section|sections|regulations|paragraph|paragraphs|chapter)\b",
            text,
            re.I,
        )
        or re.search(
            r"\.\s+(?:Section|Sections|Regulations|Paragraph|Paragraphs|Chapter)\b",
            text,
            re.I,
        )
    )


def _uk_single_table_row_payload(extracted_el: ET._Element | None) -> IRNode | None:
    table_node = _uk_schedule_list_entry_table_payload(extracted_el)
    if table_node is None:
        return None
    rows = tuple(
        child
        for child in table_node.children
        if _uk_kind_value(child.kind).lower() == "row"
    )
    if len(rows) != 1:
        return None
    return rows[0]


def _uk_single_logical_table_entry_group_payload(extracted_el: ET._Element | None) -> IRNode | None:
    """Return one logical table entry encoded as multiple source rows via rowspan."""
    table_node = _uk_schedule_list_entry_table_payload(extracted_el)
    if table_node is None:
        return None
    rows = tuple(
        child for child in table_node.children if _uk_kind_value(child.kind).lower() == "row"
    )
    if len(rows) <= 1:
        return None
    first_row_cells = tuple(
        child
        for child in rows[0].children
        if _uk_kind_value(child.kind).lower() in {"cell", "header_cell"}
    )
    if len(first_row_cells) < 2:
        return None
    first_cell = first_row_cells[0]
    try:
        rowspan = int(str(first_cell.attrs.get("rowspan") or "1"))
    except ValueError:
        rowspan = 1
    try:
        morerows = int(str(first_cell.attrs.get("morerows") or "0"))
    except ValueError:
        morerows = 0
    if morerows:
        rowspan = max(rowspan, morerows + 1)
    if rowspan != len(rows):
        return None
    for row in rows[1:]:
        row_cells = tuple(
            child
            for child in row.children
            if _uk_kind_value(child.kind).lower() in {"cell", "header_cell"}
        )
        if not row_cells:
            return None
    return table_node


def _uk_single_table_column_payload(extracted_el: ET._Element | None) -> IRNode | None:
    """Return a source-owned one-column table payload, if exactly one is present."""
    table_node = _uk_schedule_list_entry_table_payload(extracted_el)
    if table_node is None:
        return None
    rows = tuple(child for child in table_node.children if _uk_kind_value(child.kind).lower() == "row")
    if not rows:
        return None
    for row in rows:
        cells = tuple(
            child
            for child in row.children
            if _uk_kind_value(child.kind).lower() in {"cell", "header_cell"}
        )
        if len(cells) != 1:
            return None
    return table_node


def _uk_table_column_insert_selector(
    *,
    target_ref: str,
    target: LegalAddress,
    extracted_text: str | None,
    extracted_el: ET._Element | None,
) -> dict[str, Any] | None:
    """Extract a source-owned ``between columns`` table-column insert selector."""
    target_surface = f"{target_ref} {target}".lower()
    if "table" not in target_surface:
        return None
    text = " ".join((extracted_text or "").split())
    if not text:
        return None
    match = re.search(
        r"\bbetween\s+the\s+"
        r"(?P<after>first|second|third|fourth|fifth|sixth|seventh|eighth|ninth|tenth|\d+(?:st|nd|rd|th)?)\s+"
        r"and\s+"
        r"(?P<before>first|second|third|fourth|fifth|sixth|seventh|eighth|ninth|tenth|\d+(?:st|nd|rd|th)?)\s+"
        r"columns?\b",
        text,
        re.I,
    )
    if match is None or re.search(r"\binsert(?:ed)?\b", text, re.I) is None:
        return None
    after_column_index = _uk_ordinal_to_int(match.group("after"))
    before_column_index = _uk_ordinal_to_int(match.group("before"))
    if (
        after_column_index is None
        or before_column_index is None
        or after_column_index < 1
        or before_column_index != after_column_index + 1
    ):
        return None
    payload = _uk_single_table_column_payload(extracted_el)
    if payload is None:
        return None
    payload_rows = tuple(child for child in payload.children if _uk_kind_value(child.kind).lower() == "row")
    return {
        "rule_id": UK_TABLE_COLUMN_INSERT_RULE_ID,
        "selector_mode": "between_columns",
        "after_column_index": after_column_index,
        "before_column_index": before_column_index,
        "source_payload_mode": "single_column_table",
        "payload_row_count": len(payload_rows),
        "target_ref": target_ref,
        "original_target": legal_address_identity_token(target),
    }
