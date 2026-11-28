"""Typed UK oracle/source adjudication helpers.

Architectural observations
--------------------------
- UK already has a reasonably explicit adjudication vocabulary, which is good.
- Cross-jurisdiction comparison still shows UK findings as wrapper-surface
  kinds rather than shared direct/core kinds. So the vocabulary is typed but
  not yet harmonized into the common kernel.
- This module is therefore a good staging area for normalization, but not yet
  the final shared adjudication surface.

TODO
----
- Promote reusable UK finding families into governed cross-jurisdiction/core
  finding kinds where they are not genuinely UK-specific.
- Keep compare-shape noise separated from source-pathology claims.

Actionables
-----------
- New UK adjudication work should prefer shared finding families first, then
  UK-local wrappers only when the phenomenon is truly jurisdiction-specific.
"""
import re
from collections import Counter
from enum import StrEnum
from functools import lru_cache
from typing import Any, NamedTuple
from collections.abc import Iterable

from lawvm.core.compile_records import CompileRecord, is_blocking_compile_record
from lawvm.core.regex_safety import compile_classifier_regex
from lawvm.replay_adjudication import SourceAdjudication
from lawvm.uk_legislation.effect_temporal_cessation import (
    UK_TEMPORAL_CEASES_TO_HAVE_EFFECT_REPLAY_EXCLUDED_REASON,
    temporal_ceases_to_have_effect_exclusion_rule,
)
from lawvm.uk_legislation.effects import (
    UK_SCHEDULE_WORDS_BEFORE_TABLE_SUBSTITUTION_RULE_ID,
    uk_nonstructural_replay_candidate_family_for_effect_type,
)
from lawvm.uk_legislation.source_application_formulas import (
    application_formula_source_evidence,
)

# Keep these source-owned lowering rule ids local rather than importing
# ``source_definition_fragments``: that module imports lowering-record helpers,
# whose classifier hook points back here.  The stable ids are the typed
# observation/witness values emitted by that lowering module.
_UK_SOURCE_RANGE_DEFINITION_ENTRY_LIST_END_INSERT_RULE_ID = (
    "uk_effect_source_range_definition_entry_list_end_schedule_entry_insert"
)
_UK_DIRECT_DEFINITION_ENTRY_LIST_END_INSERT_RULE_ID = (
    "uk_effect_direct_definition_entry_list_end_schedule_entry_insert"
)

# A feed reference such as ``Sch. 18 Pt. 6(3) Note 2`` names the savings note
# attached to a repeal-table group, not the parent group row that carries the
# concrete extent instruction.  Keep that distinction in the evidence plane;
# it must never turn a nearby table row into replay authority.
_UK_AFFECTING_NOTE_REFERENCE_RE = compile_classifier_regex(
    r"\bnotes?\s+[0-9A-Za-z]+\b",
    flags=re.I,
    classifier_id="uk_affecting_note_reference",
)

_UK_SOURCE_STRUCTURED_NONSTRUCTURAL_RULE_IDS: frozenset[str] = frozenset(
    {
        UK_SCHEDULE_WORDS_BEFORE_TABLE_SUBSTITUTION_RULE_ID,
        # These are typed source-owned schedule-entry lowerings.  Keeping the
        # rule ids in the classifier's allow-list makes the adjudication
        # result follow the actual lowering waist instead of leaving already
        # replayable rows in the deterministic-candidate frontier.
        _UK_SOURCE_RANGE_DEFINITION_ENTRY_LIST_END_INSERT_RULE_ID,
        _UK_DIRECT_DEFINITION_ENTRY_LIST_END_INSERT_RULE_ID,
    }
)

# Table lowerings are source- and geometry-owned: the selector identifies the
# table carrier/row/column and the lowering emits a typed operation.  A row
# remains in the manual frontier when the selector or payload is rejected; the
# classifier may only promote the exact successful observation when an op was
# actually emitted and no blocking record remains.
_UK_SOURCE_TYPED_TABLE_LOWERING_RULE_IDS: frozenset[str] = frozenset(
    {
        "uk_effect_table_entry_inline_text_insertion",
        "uk_effect_table_entry_relating_text_patch",
        "uk_effect_table_entry_relating_column_text_patch",
        "uk_effect_table_entry_for_column_text_patch",
        "uk_effect_table_entry_label_text_patch",
        "uk_effect_table_entry_label_column_text_patch",
        "uk_effect_table_entry_labels_column_text_patch",
        "uk_effect_table_entry_deictic_label_column_text_patch",
        "uk_effect_table_row_column_text_patch",
        "uk_effect_table_column_heading_text_patch",
        "uk_effect_table_column_text_patch",
        "uk_effect_table_reference_group_cells_text_patch",
        "uk_effect_table_column_entry_text_patch",
        "uk_effect_table_column_entry_omission_text_patch",
        "uk_effect_source_previous_table_column_entry_omission_text_patch",
        "uk_effect_source_parent_table_column_entry_omission_text_patch",
        "uk_effect_table_entry_text_patch",
        "uk_effect_table_column_insert",
        "uk_effect_table_entry_row_insert",
        "uk_effect_table_entry_row_replace",
        "uk_effect_embedded_table_payload_structural_substitution_preserved",
        "uk_effect_embedded_table_payload_structural_insertion_preserved",
        "uk_effect_schedule_table_end_rows_lowered",
        "uk_historical_table_chain_substitution_unique_descendant_replay",
    }
)


UK_CORE_COMPARISON_CLASSES = frozenset({"commensurable", "unapplied_oracle_expansion"})
UK_EFFECT_SOURCE_PATHOLOGY_CLASSES = frozenset(
    {
        "missing_extracted_source",
        "unhandled_instruction_text",
        "definition_article_source_without_action",
        "reference_only_source_fragment",
        "fragment_context_missing",
        "payload_fragment_without_action_formula",
        "source_carried_multi_subunit_text_rewrite_unsupported",
        "source_carried_child_tail_text_rewrite_unsupported",
        "source_carried_structured_tail_substitution_unsupported",
        "relative_other_place_occurrence_unsupported",
        "referent_qualified_text_substitution_unsupported",
        "sentence_scoped_repeated_insert_unsupported",
        "scoped_occurrence_text_patch_with_exclusions_unsupported",
        "scoped_occurrence_program_exclusion_unsupported",
        "instruction_text_reused_as_payload",
        "broad_source_reused_as_payload",
        "appropriate_place_definition_entry_insert_unsupported",
        "appropriate_place_index_entry_insert_unsupported",
        "appropriate_place_insert_unsupported",
        "repeal_schedule_table_source_unsupported",
        "application_by_reference_effect_out_of_scope",
        "as_if_application_modification_unsupported",
        "commencement_effect_out_of_scope",
        "application_modification_payload_out_of_scope",
        "broad_schedule_flat_payload_unsupported",
        "amendment_text_target_unsupported",
        "conditional_temporal_repeal_unsupported",
        "definition_child_and_tail_substitution_unsupported",
        "nested_definition_child_structural_substitution_unsupported",
        "definition_child_structural_insert_unsupported",
        "definition_anchor_tail_insert_unsupported",
        "table_entry_target_unsupported",
        "schedule_list_entry_target_unsupported",
        "structural_sibling_insert_unsupported",
        "heading_facet_target_unsupported",
        "crossheading_target_unsupported",
        "table_crossheading_target_unsupported",
        "schedule_note_target_unsupported",
        "misselected_target_context",
        "nonstructural_root_gap",
        "non_substantive_shell_payload",
        "partial_whole_act_repeal_unsupported",
        "range_to_container_target_unsupported",
        "temporary_as_if_word_omission_unsupported",
        "savings_qualified_text_omission_unsupported",
        "whole_act_word_level_text_patch_unsupported",
    }
)
UK_EFFECT_COMPARE_SHAPE_CLASSES = frozenset(
    {
        "collapsed_subtree_oracle_shape",
        "descendant_only_oracle_wrapper",
        "legacy_labeled_oracle_shape",
        "oracle_missing_live_branch",
        "range_to_container_target_absent",
        "retained_repeal_oracle_branch",
        "table_cell_text_patch_requires_table_surface",
        "text_patch_target_absent_from_enacted_source_chain",
        "text_patch_replacement_present_without_preimage",
        "text_patch_preimage_absent_from_target_surfaces",
        "territorial_extension_oracle_gap",
    }
)
UK_COMPARE_TABLE_CELL_TEXT_PATCH_RULE_IDS = frozenset(
    {
        "uk_effect_table_column_text_patch",
        "uk_effect_table_reference_group_cells_text_patch",
        "uk_effect_table_entry_deictic_label_column_text_patch",
        "uk_effect_table_entry_label_text_patch",
        "uk_effect_table_entry_label_column_text_patch",
        "uk_effect_table_entry_relating_column_text_patch",
        "uk_effect_table_entry_inline_text_insertion",
        "uk_effect_table_entry_for_column_text_patch",
        "uk_effect_table_entry_text_patch",
    }
)
UK_COMPARE_CHAINED_TEXT_REWRITE_RULE_IDS = frozenset(
    {
        "uk_effect_after_quoted_anchor_all_occurrences_insert_text_patch",
        "uk_effect_all_occurrences_substitution_text_patch",
        "uk_effect_mixed_body_heading_all_occurrences_substitution_text_patch",
        "uk_effect_respectively_all_occurrences_substitution_text_patch",
        "uk_effect_wherever_occurring_substitution_text_patch",
        "uk_effect_wherever_they_occur_substitution_text_patch",
    }
)
class UKManualFrontierStatus(StrEnum):
    """Closed disposition emitted by the manual-compile-frontier classifier.

    Produced internally by ``classify_uk_manual_compile_frontier`` /
    ``_uk_manual_frontier_classification`` from source-pathology rule ids. The
    ``.value`` tokens are the wire shape carried into the manual-frontier
    diagnostic row's ``status`` field and consumed downstream by
    ``execution_authorization.uk_execution_authorization_from_manual_frontier``
    (where the value re-enters as an open string from a persisted record, so the
    consumer keeps its catch-all). These tokens must not change.
    """

    MANUAL_COMPILE_CANDIDATE = "manual_compile_candidate"
    SOURCE_INSUFFICIENT = "source_insufficient"
    NON_TEXTUAL_OR_OUT_OF_SCOPE = "non_textual_or_out_of_scope"
    DETERMINISTIC_FRONTEND_CANDIDATE = "deterministic_frontend_candidate"
    DETERMINISTIC_FRONTEND_SUPPORTED = "deterministic_frontend_supported"
    SOURCE_OR_FEED_TARGET_CONFLICT = "source_or_feed_target_conflict"
    UNCLASSIFIED_FRONTIER = "unclassified_frontier"


class _ManualFrontierClassification(NamedTuple):
    manual_frontier_status: UKManualFrontierStatus
    rule_id: str
    reason: str


class UKReplayCompareEIDSets(NamedTuple):
    replayed: set[str]
    oracle: set[str]


class UKReplayResidualClassification(NamedTuple):
    tier: str
    kind: str


_HAS_EFFECT_FOR_PURPOSE_RE = compile_classifier_regex(
    r"\bhas\s+effect\b.{0,220}\bfor\s+the\s+purpose\s+of\b",
    classifier_id="uk_legislation.source_adjudication.has_effect_for_purpose_re",
    enable_prefilter=True
)
_NON_SUBSTANTIVE_SHELL_LABEL_RE = re.compile(
    r"^[0-9A-Za-z]+(?:\([0-9A-Za-z]+\))?\s+"
)
_ASCII_LETTER_RE = compile_classifier_regex(r"[A-Za-z]", classifier_id="uk_legislation.source_adjudication.ascii_letter_re", enable_prefilter=True)
_QUOTE_CHAR_RE = compile_classifier_regex(r"[\"“”'‘’]", classifier_id="uk_legislation.source_adjudication.quote_char_re", enable_prefilter=True)
_REFERENCE_ONLY_SOURCE_PREFIX_RE = compile_classifier_regex(
    r"^(?:section|sections|subsection|subsections|paragraph|paragraphs|"
    r"sub-?paragraph|sub-?paragraphs|schedule|part|chapter|article)\b",
    re.I,
    classifier_id="uk_legislation.source_adjudication.reference_only_source_prefix_re",
    enable_prefilter=True,
)
_WORDS_TREATED_AS_SUBSTITUTED_CONTEXT_RE = compile_classifier_regex(
    r"\bof\s+the\s+words\s+treated\s+as\s+substituted\b",
    classifier_id="uk_legislation.source_adjudication.words_treated_as_substituted_context_re",
    enable_prefilter=True
)
_SOURCE_REWRITE_ACTION_RE = compile_classifier_regex(
    r"\b(?:for|after|before|omit|insert|substitute)\b",
    classifier_id="uk_legislation.source_adjudication.source_rewrite_action_re",
    enable_prefilter=True
)
_REQUIRED_SUBPARAGRAPH_DEPTH_RE = re.compile(
    r"^(?:[0-9a-z]+\s+)?(?:in|for)\s+sub-?paragraphs?\b"
)
_REQUIRED_PARAGRAPH_DEPTH_RE = re.compile(
    r"^(?:[0-9a-z]+\s+)?(?:in|for)\s+paragraphs?\b"
)
_REQUIRED_SUBSECTION_DEPTH_RE = re.compile(
    r"^(?:[0-9a-z]+\s+)?(?:in|for)\s+subsections?\b"
)
_REQUIRED_SECTION_DEPTH_RE = re.compile(
    r"^(?:[0-9a-z]+\s+)?(?:in|for)\s+sections?\b"
)


_UK_MANUAL_FRONTIER_RANGE_SOURCE_PATHOLOGY_RESULTS: dict[str, _ManualFrontierClassification] = {
    "range_to_container_target_unsupported": _ManualFrontierClassification(
        UKManualFrontierStatus.MANUAL_COMPILE_CANDIDATE,
        "uk_manual_frontier_range_to_container_candidate",
        "The source substitutes a section range into a higher-level container; a manual or deterministic range-to-container migration claim must own the replaced range, new container, and lineage.",
    ),
}
_UK_MANUAL_FRONTIER_SOURCE_INSUFFICIENT_PATHOLOGY_RESULTS: dict[
    str, _ManualFrontierClassification
] = {
    "missing_extracted_source": _ManualFrontierClassification(
        UKManualFrontierStatus.SOURCE_INSUFFICIENT,
        "uk_manual_frontier_missing_payload_source_insufficient",
        "No extracted source witness is available; a manual claim cannot replace missing public source evidence.",
    ),
    "non_substantive_shell_payload": _ManualFrontierClassification(
        UKManualFrontierStatus.SOURCE_INSUFFICIENT,
        "uk_manual_frontier_non_substantive_payload_source_insufficient",
        "The available payload is non-substantive shell or dot-leader text and should not become legal content.",
    ),
    "misselected_target_context": _ManualFrontierClassification(
        UKManualFrontierStatus.SOURCE_INSUFFICIENT,
        "uk_manual_frontier_misselected_target_context_source_insufficient",
        "The extracted source text appears to describe a different target context from the effect-feed target; source/target reconciliation must happen before treating any preimage miss as replay evidence.",
    ),
    "definition_article_source_without_action": _ManualFrontierClassification(
        UKManualFrontierStatus.SOURCE_INSUFFICIENT,
        "uk_manual_frontier_definition_article_source_insufficient",
        "The extracted source is a definitions article for an Order/Rules instrument, but no canonical amendment or application formula owns a mutation of the affected Act; retain the row until the effect target/source relationship is reconciled.",
    ),
}
_UK_MANUAL_FRONTIER_OUT_OF_SCOPE_PATHOLOGIES = frozenset(
    {
        "application_by_reference_effect_out_of_scope",
        "application_modification_payload_out_of_scope",
        "as_if_application_modification_unsupported",
        "commencement_effect_out_of_scope",
        "conditional_temporal_repeal_unsupported",
        "temporary_as_if_word_omission_unsupported",
    }
)
_UK_MANUAL_FRONTIER_MAIN_SOURCE_PATHOLOGY_RESULTS: dict[str, _ManualFrontierClassification] = {
    "amendment_text_target_unsupported": _ManualFrontierClassification(
        UKManualFrontierStatus.MANUAL_COMPILE_CANDIDATE,
        "uk_manual_frontier_amendment_program_target_candidate",
        "The source targets text inserted by another amendment instruction; a claim or future amendment-program compiler must prove the parent instruction, created target, and mutation boundary before replay.",
    ),
    "schedule_list_entry_target_unsupported": _ManualFrontierClassification(
        UKManualFrontierStatus.MANUAL_COMPILE_CANDIDATE,
        "uk_manual_frontier_schedule_list_entry_candidate",
        "The source targets a schedule/list entry by anchor entry text; a claim or future list-entry compiler must identify the entry carrier and sibling insertion point rather than mutating collapsed schedule text.",
    ),
    "appropriate_place_definition_entry_insert_unsupported": _ManualFrontierClassification(
        UKManualFrontierStatus.MANUAL_COMPILE_CANDIDATE,
        "uk_manual_frontier_appropriate_place_definition_entry_candidate",
        "The source inserts a definition entry at an appropriate place without naming an anchor; a claim or future placement compiler must supply and validate the exact definition-entry insertion point instead of inferring it from live text.",
    ),
    "appropriate_place_index_entry_insert_unsupported": _ManualFrontierClassification(
        UKManualFrontierStatus.MANUAL_COMPILE_CANDIDATE,
        "uk_manual_frontier_appropriate_place_index_entry_candidate",
        "The source inserts an index/list entry at an appropriate place without naming an anchor; a claim or future placement compiler must supply and validate the exact list-entry insertion point instead of inferring it from live text.",
    ),
    "appropriate_place_insert_unsupported": _ManualFrontierClassification(
        UKManualFrontierStatus.MANUAL_COMPILE_CANDIDATE,
        "uk_manual_frontier_appropriate_place_candidate",
        "The source asks for appropriate-place placement; a claim or future placement compiler must identify the insertion anchor without guessing from live text.",
    ),
    "repeal_schedule_table_source_unsupported": _ManualFrontierClassification(
        UKManualFrontierStatus.MANUAL_COMPILE_CANDIDATE,
        "uk_manual_frontier_repeal_table_candidate",
        "The row appears to depend on a repeal schedule/table or grouped repeal source that may need row/column compilation.",
    ),
    "application_by_reference_effect_out_of_scope": _ManualFrontierClassification(
        UKManualFrontierStatus.NON_TEXTUAL_OR_OUT_OF_SCOPE,
        "uk_manual_frontier_application_by_reference_out_of_scope",
        "The source applies or invokes another Act's rules by reference, rather than mutating the affected statute text/tree under the current UK replay model.",
    ),
    "as_if_application_modification_unsupported": _ManualFrontierClassification(
        UKManualFrontierStatus.NON_TEXTUAL_OR_OUT_OF_SCOPE,
        "uk_manual_frontier_as_if_application_modification_out_of_scope",
        "The source is an applied/as-if modification clause rather than a direct mutation of the affected statute text/tree under the current UK replay model.",
    ),
    "temporary_as_if_word_omission_unsupported": _ManualFrontierClassification(
        UKManualFrontierStatus.NON_TEXTUAL_OR_OUT_OF_SCOPE,
        "uk_manual_frontier_as_if_application_modification_out_of_scope",
        "The source temporarily applies a provision as if words were omitted, rather than directly repealing printed text in the affected statute under the current UK replay model.",
    ),
    "commencement_effect_out_of_scope": _ManualFrontierClassification(
        UKManualFrontierStatus.NON_TEXTUAL_OR_OUT_OF_SCOPE,
        "uk_manual_frontier_commencement_effect_out_of_scope",
        "The source is a commencement/applicability instrument; it may matter to temporal selection, but it is not a direct text/tree mutation under the current UK replay model.",
    ),
    "conditional_temporal_repeal_unsupported": _ManualFrontierClassification(
        UKManualFrontierStatus.NON_TEXTUAL_OR_OUT_OF_SCOPE,
        "uk_manual_frontier_conditional_temporal_repeal_out_of_scope",
        "The source conditionally repeals material based on future commencement state; replay must not treat it as an unconditional current-text repeal without explicit temporal applicability evidence.",
    ),
    "definition_child_and_tail_substitution_unsupported": _ManualFrontierClassification(
        UKManualFrontierStatus.MANUAL_COMPILE_CANDIDATE,
        "uk_manual_frontier_definition_child_and_tail_substitution_candidate",
        "The source substitutes a definition child together with that child's trailing connective; a claim or future multi-patch compiler must own both the child text and the post-child tail boundary.",
    ),
    "nested_definition_child_structural_substitution_unsupported": _ManualFrontierClassification(
        UKManualFrontierStatus.MANUAL_COMPILE_CANDIDATE,
        "uk_manual_frontier_nested_definition_child_structural_substitution_candidate",
        "The source substitutes a structural child inside another definition child; a claim or future nested-definition compiler must prove the outer child, nested child, replacement payload shape, and tail ownership before replay.",
    ),
    "definition_child_structural_insert_unsupported": _ManualFrontierClassification(
        UKManualFrontierStatus.MANUAL_COMPILE_CANDIDATE,
        "uk_manual_frontier_definition_child_structural_insert_candidate",
        "The source inserts a child inside a definition and explicitly references the existing child-tail connective; a claim or future compiler must own the inserted child shape and connector boundary before replay.",
    ),
    "definition_anchor_tail_insert_unsupported": _ManualFrontierClassification(
        UKManualFrontierStatus.DETERMINISTIC_FRONTEND_CANDIDATE,
        "uk_manual_frontier_definition_anchor_tail_insert_candidate",
        "The source changes the terminal punctuation of a named definition and inserts following tail text after that definition; compile must split the compound instruction and prove the definition boundary plus inserted tail before replay.",
    ),
    "sentence_scoped_repeated_insert_unsupported": _ManualFrontierClassification(
        UKManualFrontierStatus.MANUAL_COMPILE_CANDIDATE,
        "uk_manual_frontier_sentence_scoped_repeated_insert_candidate",
        "The source inserts text at the end of each selected sentence; a claim or future sentence-boundary compiler must prove each insertion boundary before replay.",
    ),
    "application_modification_payload_out_of_scope": _ManualFrontierClassification(
        UKManualFrontierStatus.NON_TEXTUAL_OR_OUT_OF_SCOPE,
        "uk_manual_frontier_application_modification_payload_out_of_scope",
        "The extracted payload belongs to an application-modification formula; replay must not treat it as a direct amendment to current target text without a scoped temporal/application model.",
    ),
    "source_carried_multi_subunit_text_rewrite_unsupported": _ManualFrontierClassification(
        UKManualFrontierStatus.MANUAL_COMPILE_CANDIDATE,
        "uk_manual_frontier_source_carried_multi_subunit_text_rewrite_candidate",
        "The feed target is broader than the source-carried child targets; a claim or future compiler must split the text rewrite by the named child units and prove each child boundary rather than mutate the whole parent.",
    ),
    "source_carried_child_tail_text_rewrite_unsupported": _ManualFrontierClassification(
        UKManualFrontierStatus.MANUAL_COMPILE_CANDIDATE,
        "uk_manual_frontier_source_carried_child_tail_text_rewrite_candidate",
        "The source targets the text tail following a named child; a claim or future compiler must own a bounded child-tail selector rather than delete from the whole parent text.",
    ),
    "source_carried_structured_tail_substitution_unsupported": _ManualFrontierClassification(
        UKManualFrontierStatus.MANUAL_COMPILE_CANDIDATE,
        "uk_manual_frontier_source_carried_structured_tail_substitution_candidate",
        "The source substitutes a tail range with visibly structured child material; a claim or future compiler must preserve the carried child structure instead of flattening it into host text.",
    ),
    "relative_other_place_occurrence_unsupported": _ManualFrontierClassification(
        UKManualFrontierStatus.MANUAL_COMPILE_CANDIDATE,
        "uk_manual_frontier_relative_other_place_occurrence_candidate",
        "The source uses a relative occurrence phrase such as 'each other place'; replay needs a sibling-aware occurrence proof unless lowering has already found the preceding first-occurrence source sibling.",
    ),
    "referent_qualified_text_substitution_unsupported": _ManualFrontierClassification(
        UKManualFrontierStatus.DETERMINISTIC_FRONTEND_CANDIDATE,
        "uk_manual_frontier_referent_qualified_text_substitution_candidate",
        "The source limits substitution to quoted words only where they refer to a named actor; compile needs a referent-sensitive text predicate instead of replacing every phrase occurrence.",
    ),
    "scoped_occurrence_text_patch_with_exclusions_unsupported": _ManualFrontierClassification(
        UKManualFrontierStatus.DETERMINISTIC_FRONTEND_CANDIDATE,
        "uk_manual_frontier_scoped_occurrence_text_patch_with_exclusions_candidate",
        "The source applies a quoted text patch only to each occurrence outside named exclusions; compile needs an owned occurrence selector with exclusion proof instead of all-occurrences replay.",
    ),
    "scoped_occurrence_program_exclusion_unsupported": _ManualFrontierClassification(
        UKManualFrontierStatus.MANUAL_COMPILE_CANDIDATE,
        "uk_manual_frontier_scoped_occurrence_program_exclusion_candidate",
        "The source applies a quoted text patch except as otherwise provided by a sibling amendment program, including heading or inserted-provision scope; a claim or future compiler must split the source program and prove each non-excluded text boundary before replay.",
    ),
    "structural_sibling_insert_unsupported": _ManualFrontierClassification(
        UKManualFrontierStatus.MANUAL_COMPILE_CANDIDATE,
        "uk_manual_frontier_structural_sibling_insert_candidate",
        "The source inserts new structural siblings after a named child; a claim or future compiler must prove the exact parent, anchor sibling, inserted payload, and mutation boundary before replay.",
    ),
    "heading_facet_target_unsupported": _ManualFrontierClassification(
        UKManualFrontierStatus.MANUAL_COMPILE_CANDIDATE,
        "uk_manual_frontier_heading_facet_candidate",
        "The source targets a heading/title/sidenote facet; a manual claim or future facet compiler must target that facet without mutating the host body.",
    ),
    "crossheading_target_unsupported": _ManualFrontierClassification(
        UKManualFrontierStatus.MANUAL_COMPILE_CANDIDATE,
        "uk_manual_frontier_crossheading_candidate",
        "The source targets a cross-heading surface that needs an explicit crossheading/facet claim.",
    ),
    "table_crossheading_target_unsupported": _ManualFrontierClassification(
        UKManualFrontierStatus.MANUAL_COMPILE_CANDIDATE,
        "uk_manual_frontier_table_crossheading_candidate",
        "The source targets a table cross-heading surface; a claim or future table compiler must identify the table, heading cell/prefix, and row boundary instead of treating it as a normal paragraph heading.",
    ),
    "schedule_note_target_unsupported": _ManualFrontierClassification(
        UKManualFrontierStatus.MANUAL_COMPILE_CANDIDATE,
        "uk_manual_frontier_schedule_note_candidate",
        "The source targets a schedule note surface; a claim or future note compiler must target that note without inventing paragraph structure.",
    ),
    "whole_act_word_level_text_patch_unsupported": _ManualFrontierClassification(
        UKManualFrontierStatus.MANUAL_COMPILE_CANDIDATE,
        "uk_manual_frontier_whole_act_word_level_text_patch_candidate",
        "The source/effect row claims a non-simple word-level text rewrite across the whole Act; a claim or future compiler must own document-wide scope, exclusions, and title/short-title boundaries instead of sending it to ordinary replay.",
    ),
    "partial_whole_act_repeal_unsupported": _ManualFrontierClassification(
        UKManualFrontierStatus.MANUAL_COMPILE_CANDIDATE,
        "uk_manual_frontier_partial_whole_act_repeal_candidate",
        "The source repeals the whole Act except named provisions; a claim or future compiler must prove the exception set, target enumeration, applicability, and mutation boundary before replay can apply the broad negative scope.",
    ),
    "savings_qualified_text_omission_unsupported": _ManualFrontierClassification(
        UKManualFrontierStatus.MANUAL_COMPILE_CANDIDATE,
        "uk_manual_frontier_savings_qualified_text_omission_candidate",
        "The source omits text only subject to an exception or savings class; replay must not compile it as an unconditional text omission without an applicability-aware claim or compiler.",
    ),
}
_UK_SOURCE_CONTAINER_EID_CHILD_STARTS = {
    "part": frozenset({"chapter", "crossheading", "section"}),
    "schedule": frozenset({"crossheading", "paragraph", "part"}),
}
UK_REPLAY_BUG_ADJUDICATION_KINDS = frozenset(
    {
        "uk_replay_tree_invariant_violation",
        # These probes are not comparison noise: they report a violated
        # core conservation/boundary invariant on the produced legal state.
        # Keep them in the replay-bug ledger so a run cannot hide real
        # execution debt behind the generic ``unknown`` bucket.
        "uk_replay_timeline_invariants_observed",
        "uk_replay_mutation_boundary_per_op_violation_observed",
        # A strict dossier rejection is a publication-policy failure over
        # already-typed invariant evidence. Keep it out of the unknown bucket
        # while preserving the replay-bug severity of the blocking result.
        "uk_replay_strict_dossier_rejected",
        "uk_replay_target_not_found",
        "uk_replay_payload_mismatch",
        "uk_replay_payload_missing",
        "uk_replay_text_patch_missing_structured_payload",
        "uk_replay_unsupported_action",
        "uk_replay_cow_chain_locate_failed",
        "uk_replay_ordering_cycle_blocked",
        # A materializer supplied a structurally valid recovery allowance
        # without the same-operation replay adjudication that owns it.  The
        # seam keeps the write observable/rejectable; classify the missing
        # proof as replay debt rather than allowing it into ``unknown``.
        "uk_replay_recovery_allowance_witness_missing",
    }
)

UK_REPLAY_SOURCE_SHAPE_ADJUDICATION_KINDS = frozenset(
    {
        "uk_replay_absent_sibling_range_gap",
        "uk_replay_absent_child_repeal_target_gap",
        "uk_replay_broad_schedule_part_table_shape_gap",
        "uk_replay_broad_schedule_table_shape_gap",
        "uk_replay_annex_schedule_reference_gap",
        "uk_replay_definition_child_shape_gap",
        "uk_replay_definition_child_structural_sibling_anchor_gap",
        "uk_replay_definition_child_structural_sibling_conflict_gap",
        "uk_replay_definition_child_structural_sibling_parent_gap",
        "uk_replay_definition_child_structural_substitution_parent_gap",
        "uk_replay_definition_child_structural_substitution_target_gap",
        "uk_replay_definition_child_tail_flat_child_boundary_unavailable_anchor_unique",
        "uk_replay_definition_anchor_lexical_variant_recovered",
        "uk_replay_definition_entry_shape_gap",
        "uk_replay_direct_section_paragraph_carrier_gap",
        "uk_replay_text_patch_preimage_chain_blocked",
        "uk_replay_empty_descendant_shape_gap",
        "uk_replay_empty_schedule_shape_gap",
        "uk_replay_existing_target_conflict_gap",
        "uk_replay_existing_target_gap",
        "uk_replay_heading_facet_target_gap",
        "uk_replay_malformed_target_gap",
        "uk_replay_malformed_target_address",
        "uk_replay_malformed_target_granularity_collapse_gap",
        "uk_replay_malformed_target_note_or_crossheading_gap",
        "uk_replay_malformed_target_placeholder_label_gap",
        "uk_replay_malformed_target_schedule_root_label_gap",
        "uk_replay_malformed_target_sectionlike_label_gap",
        "uk_replay_missing_source_target_gap",
        "uk_replay_missing_parent_grandparent_present_gap",
        "uk_replay_missing_parent_shape_gap",
        "uk_replay_missing_root_parent_shape_gap",
        "uk_replay_missing_schedule_branch_gap",
        "uk_replay_missing_schedule_range_gap",
        "uk_replay_missing_sectionlike_range_gap",
        "uk_replay_part_order_shape_gap",
        "uk_replay_chapter_order_shape_gap",
        "uk_replay_crossheading_and_structural_repeal_unresolved",
        "uk_replay_crossheading_structural_anchor_mismatch",
        "uk_replay_crossheading_structural_anchor_unresolved",
        "uk_replay_crossheading_structural_identity_gap",
        "uk_replay_crossheading_structural_insert_conflict",
        "uk_replay_crossheading_structural_insert_failed",
        "uk_replay_crossheading_structural_source_target_mismatch",
        "uk_replay_crossheading_structural_target_shape_gap",
        "uk_replay_nested_renumber_split_preimage_gap",
        "uk_replay_nested_renumber_split_shape_gap",
        "uk_replay_renumber_root_mismatch",
        "uk_replay_insertion_anchor_root_mismatch",
        "uk_replay_crossheading_target_gap",
        "uk_replay_paragraph_order_shape_gap",
        "uk_replay_subparagraph_order_shape_gap",
        "uk_replay_item_order_shape_gap",
        "uk_replay_section_order_shape_gap",
        "uk_replay_payload_shape_gap",
        "uk_replay_repeated_form_label_payload_shape_gap",
        "uk_replay_repealed_target_gap",
        "uk_replay_replace_payload_target_leaf_mismatch_gap",
        "uk_replay_schedule_entry_repeal_granularity_blocked",
        "uk_replay_schedule_list_entry_replace_unresolved",
        "uk_replay_schedule_list_entry_repeal_unresolved",
        "uk_replay_schedule_paragraph_carrier_gap",
        "uk_replay_schedule_list_entry_anchor_unresolved",
        "uk_replay_schedule_p1group_wrapper_carrier_gap",
        "uk_replay_target_ambiguous_recursive_descent",
        "uk_replay_target_ambiguous_direct_sibling",
        "uk_replay_schedule_container_text_target_gap",
        "uk_replay_schedule_partition_target_gap",
        "uk_replay_schedule_partition_part_target_gap",
        "uk_replay_schedule_unlabeled_paragraph_target_gap",
        "uk_replay_subsection_descendant_target_collapse_gap",
        "uk_replay_table_shape_gap",
        "uk_replay_table_column_insert_unresolved",
        "uk_replay_table_cell_child_list_insert_unresolved",
        "uk_replay_table_entry_row_insert_unresolved",
        "uk_replay_table_entry_row_replace_unresolved",
        "uk_replay_table_entry_inline_text_insertion_unresolved",
        "uk_replay_table_entry_inline_text_preimage_gap",
        "uk_replay_table_note_parent_gap",
        "uk_replay_table_note_table_not_unique",
        "uk_replay_table_note_table_not_final",
        "uk_replay_table_note_insert_failed",
        "uk_replay_schedule_list_entry_table_rows_insert_unresolved",
        "uk_replay_schedule_table_end_rows_insert_unresolved",
        "uk_replay_text_target_empty_surface_gap",
        "uk_replay_text_match_citation_tail_surface_gap",
        "uk_replay_text_match_normalized_preimage_present_gap",
        "uk_replay_text_match_non_substantive_selector_gap",
        "uk_replay_text_match_multi_fragment_selector_gap",
        "uk_replay_text_match_synthetic_selector_gap",
        "uk_replay_text_patch_preimage_drift_multi_prior_same_target",
        "uk_replay_same_source_text_patch_overlap_blocked",
        "uk_replay_untyped_whole_container_structural_blocked",
        "uk_replay_historical_table_chain_substitution_unresolved",
        "uk_replay_malformed_provenance_selector",
        "uk_replay_malformed_fragment_substitution_provenance",
        "uk_replay_malformed_rewrite_witness_provenance",
        "uk_replay_malformed_statute_metadata",
        "uk_replay_malformed_table_geometry",
        "uk_effect_malformed_table_geometry",
    }
)

UK_REPLAY_TEXT_SURFACE_ADJUDICATION_KINDS = frozenset(
    {
        "uk_replay_heading_text_preimage_gap",
        "uk_replay_text_insert_anchor_preimage_gap",
        "uk_replay_text_match_already_rewritten",
        "uk_replay_text_match_article_phrase_surface_gap",
        "uk_replay_text_match_citation_connector_surface_gap",
        "uk_replay_text_match_missing",
        "uk_replay_text_monetary_amount_preimage_gap",
        "uk_replay_text_parenthetical_omission_preimage_gap",
        "uk_replay_text_patch_preimage_drift",
        "uk_replay_whole_act_text_patch_preimage_gap",
    }
)

UK_REPLAY_NONBLOCKING_OBSERVATION_KINDS = frozenset(
    {
        # Probe observations that account for coverage/shape but do not, by
        # themselves, prove that replay chose the wrong legal state.
        "uk_replay_commencement_effect_totality_observed",
        "uk_replay_timeline_normative_table_geometry_observed",
        "flattened_sublist_family_warning",
        "text_duplication_warning",
        "uk_replay_after_definition_child_flat_ordinal_insert_applied",
        "uk_replay_after_definition_child_structured_insert_applied",
        "uk_replay_after_definition_text_insert_applied",
        "uk_replay_after_anchor_before_final_word_text_rewrite_applied",
        "uk_replay_after_anchor_to_end_text_rewrite_applied",
        "uk_replay_after_words_in_brackets_text_rewrite_applied",
        "uk_replay_amendment_program_inserted_parent_child_insert_applied",
        "uk_replay_at_end_step_text_rewrite_applied",
        "uk_replay_at_end_words_in_parentheses_text_rewrite_applied",
        "uk_replay_before_step_text_rewrite_applied",
        "uk_replay_connector_preceding_child_list_entry_insert_resolved",
        "uk_replay_contextual_word_anchor_kind_normalized",
        "uk_replay_contextual_word_text_rewrite_applied",
        "uk_replay_amendment_insert_tail_text_rewrite_applied",
        "uk_replay_before_definition_text_rewrite_applied",
        "uk_replay_in_definition_before_anchor_text_rewrite_applied",
        "uk_replay_definition_anchor_conjoined_term_normalized",
        "uk_replay_definition_anchor_parenthetical_translation_normalized",
        "uk_replay_definition_anchor_qualifier_phrase_normalized",
        "uk_replay_definition_entry_already_absent_observed",
        "uk_replay_definition_entry_article_normalized",
        # A typed definition-entry selector may be replayed against its
        # explicit source-marked parent when the enacted IR carries the entry
        # as flat text.  This is witnessed target-resolution recovery, not an
        # unresolved/unknown adjudication; the selector still proves its
        # unique text preimage at the replay waist.
        "uk_replay_definition_entry_flat_target_recovered",
        "uk_replay_appropriate_place_definition_entry_insert_resolved",
        "uk_replay_crossheading_structural_insert_already_materialized",
        "uk_replay_crossheading_structural_insert_resolved",
        "uk_replay_crossheading_structural_wrapper_parent_recovered",
        "uk_replay_crossheading_structural_heading_sibling_recovered",
        # Source-parent flattening is an explicitly witnessed, bounded
        # recovery that proceeds after rebuilding the missing carrier; it is
        # an observation, not an unresolved source-shape gap.
        "uk_replay_source_parent_flattened_child_range_recovered",
        "uk_replay_nested_renumber_split_applied",
        "uk_replay_table_entry_relating_cells_text_patch_resolved",
        "uk_replay_guard_liveness_executed",
        "uk_replay_strict_dossier_accepted",
        "uk_replay_target_placement_lineage_gap",
        "uk_replay_physical_snapshot_path_bound",
        "uk_replay_target_physical_path_bound",
        "uk_replay_timeline_same_effect_snapshot_composed",
        "uk_replay_timeline_cross_source_text_patch_snapshot_composed",
        "uk_replay_timeline_parent_snapshot_leaf_bound",
        "uk_replay_timeline_schedule_root_label_alias",
        "uk_replay_table_cell_statutory_alias_preimage_resolved",
        "uk_replay_table_relating_anchor_exact_patch_preimage_resolved",
        "uk_replay_table_entry_row_source_alias_resolved",
        "uk_replay_table_source_live_column_recovery",
        "uk_effect_table_entry_row_target_title_this_act_alias_resolved",
        "uk_replay_table_entry_row_anchor_prefix_exact_resolved",
        "uk_replay_table_entry_group_source_column_resolved",
        "uk_replay_historical_table_chain_substitution_applied",
        "uk_replay_temporal_extent_totality_observed",
        "uk_replay_definition_child_flat_ordinal_text_rewrite_applied",
        "uk_replay_definition_child_final_connector_rewrite_applied",
        "uk_replay_definition_child_preceding_connector_rewrite_applied",
        "uk_replay_definition_child_structured_text_rewrite_applied",
        "uk_replay_definition_child_structural_sibling_already_materialized",
        "uk_replay_definition_child_structural_sibling_insert_applied",
        "uk_replay_definition_child_structural_substitution_applied",
        "uk_replay_definition_child_tail_after_anchor_to_end_text_rewrite_applied",
        "uk_replay_definition_child_structured_post_child_tail_rewrite_applied",
        "uk_replay_definition_entry_orphan_separator_normalized",
        "uk_replay_definition_entry_qualifier_phrase_normalized",
        "uk_replay_definition_entry_text_rewrite_applied",
        "uk_replay_definition_predicate_shall_construed_normalized",
        "uk_replay_direct_section_paragraph_child_text_recovered",
        "uk_replay_empty_descendant_parent_text_recovered",
        "uk_replay_existing_target_already_materialized",
        "uk_replay_after_ordinal_paragraph_insert_applied",
        "uk_replay_ordinal_paragraph_range_text_rewrite_applied",
        "uk_replay_in_definition_child_flat_ordinal_text_rewrite_applied",
        "uk_replay_in_definition_child_structured_text_rewrite_applied",
        "uk_replay_in_definition_after_anchor_text_rewrite_applied",
        "uk_replay_in_definition_anchor_text_rewrite_applied",
        "uk_replay_in_definition_after_each_text_rewrite_applied",
        "uk_replay_in_definition_at_end_text_rewrite_applied",
        "uk_replay_in_definition_final_punctuation_text_rewrite_applied",
        "uk_replay_in_definition_quoted_word_delete_applied",
        "uk_replay_in_definition_range_text_rewrite_applied",
        "uk_replay_in_definition_range_to_end_text_rewrite_applied",
        "uk_replay_implicit_first_subparagraph_parent_text_recovered",
        "uk_replay_ordinal_paragraph_text_rewrite_applied",
        "uk_replay_schedule_entry_child_paragraph_omission_applied",
        "uk_replay_ordinal_sentence_beginning_text_rewrite_applied",
        "uk_replay_ordinal_sentence_text_rewrite_applied",
        "uk_replay_schedule_list_entry_alphabetical_position_resolved",
        "uk_replay_schedule_list_entry_anchor_article_normalized",
        "uk_replay_schedule_list_entry_anchor_ordinal_resolved",
        "uk_replay_schedule_list_entry_anchor_parenthetical_paragraph_normalized",
        "uk_replay_schedule_list_entry_anchor_prefix_normalized",
        "uk_replay_schedule_list_entry_offence_definition_anchor_resolved",
        "uk_replay_schedule_list_entry_beginning_position_resolved",
        "uk_replay_schedule_list_entry_table_anchor_citation_short_title_normalized",
        "uk_replay_schedule_list_entry_end_position_resolved",
        "uk_replay_schedule_list_entry_group_anchor_resolved",
        "uk_replay_schedule_list_entry_nested_anchor_resolved",
        "uk_replay_schedule_list_entry_repeal_numbered_anchor_normalized",
        "uk_replay_schedule_list_entry_repeal_parenthetical_paragraph_normalized",
        "uk_replay_schedule_list_entry_replace_resolved",
        "uk_replay_schedule_list_entry_repeal_resolved",
        "uk_replay_repeal_target_already_absent_observed",
        "uk_replay_schedule_list_entry_table_rows_insert_resolved",
        "uk_replay_schedule_table_end_rows_insert_resolved",
        "uk_replay_schedule_item_target_from_parent_substitution_resolved",
        "uk_replay_schedule_p1group_paragraph_wrapper_resolved",
        "uk_replay_schedule_partition_transparent_paragraph_resolved",
        "uk_replay_schedule_partition_transparent_schedule_entry_resolved",
        "uk_replay_target_resolved_by_recursive_descent",
        "uk_replay_replace_materialized_as_insert_for_missing_leaf",
        "uk_replay_descendant_renumber_provision",
        "uk_effect_word_substitution_escalated_to_structural_replace",
        "uk_replay_source_anchored_order_observed",
        "uk_replay_sort_order_observation",
        "uk_replay_source_carried_table_entry_paragraph_substitution_resolved",
        "uk_effect_source_parent_each_provision_substitution_text_patch",
        "uk_replay_table_entry_multi_cell_text_patch_resolved",
        "uk_replay_table_cell_child_list_insert_resolved",
        "uk_replay_table_note_already_materialized",
        "uk_replay_table_note_after_final_paragraph_insert_resolved",
        "uk_replay_source_label_changing_substitution_resolved",
        "uk_replay_source_carried_after_child_text_rewrite_applied",
        "uk_replay_source_carried_before_child_text_rewrite_applied",
        "uk_replay_source_carried_labeled_child_text_substitution_recovered",
        "uk_replay_source_carried_child_list_tail_text_rewrite_applied",
        "uk_replay_source_carried_child_tail_text_rewrite_applied",
        "uk_replay_source_carried_multi_child_text_rewrite_applied",
        "uk_replay_source_carried_structured_tail_substitution_recovered",
        "uk_replay_same_source_text_patch_overlap_disjoint",
        "uk_replay_crossheading_and_structural_repeal_resolved",
        "uk_replay_schedule_root_stamped",
        "uk_replay_top_level_schedule_insert_recovered",
        "uk_replay_body_root_fallback_insert_resolved",
        "uk_effect_table_column_insert",
        "uk_effect_table_entry_row_insert",
        "uk_effect_table_entry_row_replace",
        "uk_replay_text_match_replacement_normalized_present",
        "uk_replay_text_fragment_substitution_fallback_applied",
        "uk_replay_fragment_substitution_child_range_deleted",
        "uk_replay_text_match_punctuation_space_normalized",
        "uk_replay_text_match_quote_shape_normalized",
        "uk_replay_text_match_whitespace_elision_normalized",
        "uk_replay_text_match_rotated_trailing_comma_omission",
        "uk_replay_text_match_word_punctuation_elided",
        "uk_replay_numeric_list_trailing_comma_anchor_normalized",
        "uk_replay_text_range_anchor_word_boundary_normalized",
        "uk_replay_unique_fee_sum_text_rewrite_applied",
        "uk_replay_unique_literal_text_rewrite_applied",
        "uk_replay_alternate_unique_literal_text_rewrite_applied",
        "uk_replay_heading_respectively_all_occurrences_absent_observed",
        "uk_replay_labeled_child_end_range_applied",
        "uk_replay_node_local_range_text_rewrite_applied",
        "uk_replay_node_local_range_to_end_text_rewrite_applied",
        "uk_replay_words_in_brackets_text_rewrite_applied",
        "uk_replay_each_other_place_after_anchor_insert_applied",
        "uk_replay_each_other_place_substitution_applied",
        "uk_replay_whole_act_text_patch_applied",
        "uk_replay_subtree_range_text_rewrite_flattened",
        "uk_replay_subtree_range_to_end_text_rewrite_flattened",
        "uk_replay_children_range_replaced_with_text_applied",
        "uk_replay_proviso_child_structured_text_rewrite_applied",
        "uk_effect_fee_target_refinement_failed",
        "uk_effect_payload_label_realigned_to_target_leaf",
        "uk_effect_payload_kind_realigned_to_target_leaf",
        "uk_effect_after_anchor_insert_promoted",
        "uk_effect_block_substitution_tail_promoted_to_insert_after",
    }
)

UK_REPLAY_BUG_PROOF_KIND_BY_ADJUDICATION_KIND = {
    "uk_replay_tree_invariant_violation": "uk_replay_tree_invariant_violation",
    "uk_replay_target_not_found": "uk_replay_target_not_found",
    "uk_replay_payload_mismatch": "uk_replay_payload_mismatch",
    "uk_replay_payload_missing": "uk_replay_payload_missing",
    "uk_replay_unsupported_action": "uk_replay_unsupported_action",
}

UK_REPLAY_BUG_PROOF_KIND_PRIORITY = (
    "uk_replay_tree_invariant_violation",
    "uk_replay_target_not_found",
    "uk_replay_payload_mismatch",
    "uk_replay_payload_missing",
    "uk_replay_unsupported_action",
)

_UK_REPLAY_SOURCE_SHAPE_RESIDUAL_KIND_PRIORITY: tuple[tuple[str, str], ...] = (
    (
        "uk_replay_renumber_root_mismatch",
        "uk_renumber_root_mismatch",
    ),
    (
        "uk_replay_insertion_anchor_root_mismatch",
        "uk_insertion_anchor_root_mismatch",
    ),
    ("uk_replay_absent_sibling_range_gap", "uk_absent_sibling_range_gap"),
    ("uk_replay_absent_child_repeal_target_gap", "uk_absent_child_repeal_target_gap"),
    ("uk_replay_empty_descendant_shape_gap", "uk_empty_descendant_shape_gap"),
    ("uk_replay_annex_schedule_reference_gap", "uk_annex_schedule_reference_gap"),
    ("uk_replay_existing_target_conflict_gap", "uk_existing_target_conflict_gap"),
    ("uk_replay_existing_target_gap", "uk_existing_target_gap"),
    ("uk_replay_heading_facet_target_gap", "uk_heading_facet_target_gap"),
    ("uk_replay_missing_source_target_gap", "uk_missing_source_target_gap"),
    (
        "uk_replay_missing_parent_grandparent_present_gap",
        "uk_missing_parent_grandparent_present_gap",
    ),
    ("uk_replay_missing_root_parent_shape_gap", "uk_missing_root_parent_shape_gap"),
    ("uk_replay_missing_parent_shape_gap", "uk_missing_parent_shape_gap"),
    ("uk_replay_missing_schedule_branch_gap", "uk_missing_schedule_branch_gap"),
    ("uk_replay_missing_schedule_range_gap", "uk_missing_schedule_range_gap"),
    ("uk_replay_missing_sectionlike_range_gap", "uk_missing_sectionlike_range_gap"),
    ("uk_replay_part_order_shape_gap", "uk_part_order_shape_gap"),
    ("uk_replay_chapter_order_shape_gap", "uk_chapter_order_shape_gap"),
    ("uk_replay_crossheading_target_gap", "uk_crossheading_target_gap"),
    (
        "uk_replay_crossheading_structural_anchor_mismatch",
        "uk_crossheading_structural_anchor_mismatch",
    ),
    (
        "uk_replay_crossheading_structural_anchor_unresolved",
        "uk_crossheading_structural_anchor_unresolved",
    ),
    (
        "uk_replay_crossheading_structural_identity_gap",
        "uk_crossheading_structural_identity_gap",
    ),
    (
        "uk_replay_crossheading_structural_insert_conflict",
        "uk_crossheading_structural_insert_conflict",
    ),
    (
        "uk_replay_crossheading_structural_insert_failed",
        "uk_crossheading_structural_insert_failed",
    ),
    (
        "uk_replay_crossheading_structural_source_target_mismatch",
        "uk_crossheading_structural_source_target_mismatch",
    ),
    (
        "uk_replay_crossheading_structural_target_shape_gap",
        "uk_crossheading_structural_target_shape_gap",
    ),
    (
        "uk_replay_nested_renumber_split_preimage_gap",
        "uk_nested_renumber_split_preimage_gap",
    ),
    (
        "uk_replay_nested_renumber_split_shape_gap",
        "uk_nested_renumber_split_shape_gap",
    ),
    (
        "uk_replay_broad_schedule_part_table_shape_gap",
        "uk_broad_schedule_part_table_shape_gap",
    ),
    ("uk_replay_broad_schedule_table_shape_gap", "uk_broad_schedule_table_shape_gap"),
    ("uk_replay_definition_entry_shape_gap", "uk_definition_entry_shape_gap"),
    ("uk_replay_definition_child_shape_gap", "uk_definition_child_shape_gap"),
    (
        "uk_replay_definition_child_structural_sibling_parent_gap",
        "uk_definition_child_structural_sibling_parent_gap",
    ),
    (
        "uk_replay_definition_child_structural_sibling_anchor_gap",
        "uk_definition_child_structural_sibling_anchor_gap",
    ),
    (
        "uk_replay_definition_child_structural_sibling_conflict_gap",
        "uk_definition_child_structural_sibling_conflict_gap",
    ),
    (
        "uk_replay_definition_child_structural_substitution_parent_gap",
        "uk_definition_child_structural_substitution_parent_gap",
    ),
    (
        "uk_replay_definition_child_structural_substitution_target_gap",
        "uk_definition_child_structural_substitution_target_gap",
    ),
    (
        "uk_replay_definition_child_tail_flat_child_boundary_unavailable_anchor_unique",
        "uk_definition_child_tail_boundary_unavailable_anchor_unique",
    ),
    (
        "uk_replay_direct_section_paragraph_carrier_gap",
        "uk_direct_section_paragraph_carrier_gap",
    ),
    ("uk_replay_paragraph_order_shape_gap", "uk_paragraph_order_shape_gap"),
    ("uk_replay_subparagraph_order_shape_gap", "uk_subparagraph_order_shape_gap"),
    ("uk_replay_item_order_shape_gap", "uk_item_order_shape_gap"),
    ("uk_replay_section_order_shape_gap", "uk_section_order_shape_gap"),
    (
        "uk_replay_schedule_partition_part_target_gap",
        "uk_schedule_partition_part_target_gap",
    ),
    ("uk_replay_schedule_partition_target_gap", "uk_schedule_partition_target_gap"),
    (
        "uk_replay_schedule_p1group_wrapper_carrier_gap",
        "uk_schedule_p1group_wrapper_carrier_gap",
    ),
    ("uk_replay_schedule_paragraph_carrier_gap", "uk_schedule_paragraph_carrier_gap"),
    (
        "uk_replay_schedule_entry_repeal_granularity_blocked",
        "uk_schedule_entry_repeal_granularity_blocked",
    ),
    (
        "uk_replay_schedule_list_entry_repeal_unresolved",
        "uk_schedule_list_entry_repeal_unresolved",
    ),
    (
        "uk_replay_schedule_list_entry_anchor_unresolved",
        "uk_schedule_list_entry_anchor_unresolved",
    ),
    (
        "uk_replay_schedule_container_text_target_gap",
        "uk_schedule_container_text_target_gap",
    ),
    (
        "uk_replay_schedule_unlabeled_paragraph_target_gap",
        "uk_schedule_unlabeled_paragraph_target_gap",
    ),
    (
        "uk_replay_subsection_descendant_target_collapse_gap",
        "uk_subsection_descendant_target_collapse_gap",
    ),
    (
        "uk_replay_repeated_form_label_payload_shape_gap",
        "uk_repeated_form_label_payload_shape_gap",
    ),
    ("uk_replay_payload_shape_gap", "uk_payload_shape_gap"),
    (
        "uk_replay_malformed_target_placeholder_label_gap",
        "uk_malformed_target_placeholder_label_gap",
    ),
    (
        "uk_replay_malformed_target_note_or_crossheading_gap",
        "uk_malformed_target_note_or_crossheading_gap",
    ),
    (
        "uk_replay_malformed_target_sectionlike_label_gap",
        "uk_malformed_target_sectionlike_label_gap",
    ),
    (
        "uk_replay_malformed_target_schedule_root_label_gap",
        "uk_malformed_target_schedule_root_label_gap",
    ),
    (
        "uk_replay_malformed_target_granularity_collapse_gap",
        "uk_malformed_target_granularity_collapse_gap",
    ),
    (
        "uk_replay_malformed_target_address",
        "uk_malformed_target_address",
    ),
    ("uk_replay_malformed_target_gap", "uk_malformed_target_gap"),
    (
        "uk_replay_malformed_provenance_selector",
        "uk_malformed_provenance_selector",
    ),
    (
        "uk_replay_malformed_fragment_substitution_provenance",
        "uk_malformed_fragment_substitution_provenance",
    ),
    (
        "uk_replay_malformed_rewrite_witness_provenance",
        "uk_malformed_rewrite_witness_provenance",
    ),
    (
        "uk_replay_malformed_statute_metadata",
        "uk_malformed_statute_metadata",
    ),
    (
        "uk_replay_replace_payload_target_leaf_mismatch_gap",
        "uk_replace_payload_target_leaf_mismatch_gap",
    ),
    ("uk_replay_table_shape_gap", "uk_table_shape_gap"),
    (
        "uk_replay_table_cell_child_list_insert_unresolved",
        "uk_table_cell_child_list_insert_unresolved",
    ),
    ("uk_replay_text_target_empty_surface_gap", "uk_text_target_empty_surface_gap"),
    (
        "uk_replay_text_match_citation_tail_surface_gap",
        "uk_text_match_citation_tail_surface_gap",
    ),
    (
        "uk_replay_text_match_normalized_preimage_present_gap",
        "uk_text_match_normalized_preimage_present_gap",
    ),
    (
        "uk_replay_text_match_non_substantive_selector_gap",
        "uk_text_match_non_substantive_selector_gap",
    ),
    (
        "uk_replay_text_match_multi_fragment_selector_gap",
        "uk_text_match_multi_fragment_selector_gap",
    ),
    (
        "uk_replay_text_match_synthetic_selector_gap",
        "uk_text_match_synthetic_selector_gap",
    ),
    (
        "uk_replay_text_patch_preimage_drift_multi_prior_same_target",
        "uk_text_patch_preimage_drift_multi_prior_same_target",
    ),
    (
        "uk_replay_text_patch_preimage_chain_blocked",
        "uk_text_patch_preimage_chain_gap",
    ),
    ("uk_replay_repealed_target_gap", "uk_repealed_target_gap"),
)

_UK_REPLAY_SOURCE_SHAPE_RESIDUAL_DEFAULT_KIND = "uk_empty_schedule_shape_gap"
_UK_REPLAY_SOURCE_SHAPE_RESIDUAL_DEFAULT_ADJUDICATION_KINDS = frozenset(
    {
        "uk_replay_crossheading_and_structural_repeal_unresolved",
        "uk_replay_definition_anchor_lexical_variant_recovered",
        "uk_replay_empty_schedule_shape_gap",
        "uk_replay_same_source_text_patch_overlap_blocked",
        "uk_replay_schedule_list_entry_replace_unresolved",
        "uk_replay_schedule_list_entry_table_rows_insert_unresolved",
        "uk_replay_schedule_table_end_rows_insert_unresolved",
        "uk_replay_table_column_insert_unresolved",
        "uk_replay_table_entry_inline_text_insertion_unresolved",
        "uk_replay_table_entry_inline_text_preimage_gap",
        "uk_replay_table_note_parent_gap",
        "uk_replay_table_note_table_not_unique",
        "uk_replay_table_note_table_not_final",
        "uk_replay_table_note_insert_failed",
        "uk_replay_table_entry_row_insert_unresolved",
        "uk_replay_table_entry_row_replace_unresolved",
        "uk_replay_target_ambiguous_recursive_descent",
        "uk_replay_target_ambiguous_direct_sibling",
        "uk_replay_untyped_whole_container_structural_blocked",
        "uk_replay_historical_table_chain_substitution_unresolved",
        "uk_replay_malformed_table_geometry",
        "uk_effect_malformed_table_geometry",
    }
)

_UK_REPLAY_TEXT_SURFACE_RESIDUAL_KIND_PRIORITY: tuple[tuple[str, str], ...] = (
    (
        "uk_replay_text_match_already_rewritten",
        "uk_text_match_already_rewritten",
    ),
    (
        "uk_replay_text_patch_preimage_drift",
        "uk_text_patch_preimage_drift",
    ),
    (
        "uk_replay_heading_text_preimage_gap",
        "uk_heading_text_preimage_gap",
    ),
    (
        "uk_replay_text_insert_anchor_preimage_gap",
        "uk_text_insert_anchor_preimage_gap",
    ),
    (
        "uk_replay_text_monetary_amount_preimage_gap",
        "uk_text_monetary_amount_preimage_gap",
    ),
    (
        "uk_replay_text_parenthetical_omission_preimage_gap",
        "uk_text_parenthetical_omission_preimage_gap",
    ),
    (
        "uk_replay_whole_act_text_patch_preimage_gap",
        "uk_whole_act_text_patch_preimage_gap",
    ),
    (
        "uk_replay_text_match_citation_connector_surface_gap",
        "uk_text_match_citation_connector_surface_gap",
    ),
    (
        "uk_replay_text_match_article_phrase_surface_gap",
        "uk_text_match_article_phrase_surface_gap",
    ),
    (
        "uk_replay_text_match_missing",
        "uk_text_match_missing",
    ),
)


def classify_uk_replay_adjudication_bucket(kind: str) -> str:
    """Classify an emitted UK replay adjudication into an evidence bucket."""
    normalized = str(kind or "").strip()
    if normalized in UK_REPLAY_BUG_ADJUDICATION_KINDS:
        return "replay_bug"
    if normalized in UK_REPLAY_SOURCE_SHAPE_ADJUDICATION_KINDS:
        return "source_shape"
    if normalized in UK_REPLAY_TEXT_SURFACE_ADJUDICATION_KINDS:
        return "text_surface"
    if normalized in UK_REPLAY_NONBLOCKING_OBSERVATION_KINDS:
        return "nonblocking_observation"
    return "unknown"


def classify_uk_bench_comparison(
    *,
    n_enacted_eids: int,
    n_oracle_eids: int,
    n_effects: int,
    raw_score: float,
    effect_source_pathology_counts: dict[str, int] | None = None,
) -> str:
    """Classify whether a UK bench row is commensurable for replay work.

    This deliberately operates on post-parse facts rather than raw XML folklore.
    It is not a replay diagnosis; it is a benchmark-triage classification.
    """
    if n_oracle_eids <= 0:
        return "no_oracle_eids"
    if n_enacted_eids <= 0:
        return "no_enacted_eids"
    if raw_score >= 1.0:
        return "commensurable"
    if (
        n_effects > 0
        and effect_source_pathology_counts
        and sum(effect_source_pathology_counts.values()) >= n_effects
        and set(effect_source_pathology_counts) <= {"nonstructural_root_gap"}
    ):
        return "nonstructural_current_projection"
    if n_enacted_eids >= max(3 * n_oracle_eids, 30) and raw_score < 0.5:
        return "oracle_collapsed_structure"
    if n_oracle_eids >= max(2 * n_enacted_eids, 30):
        if n_effects > 0:
            return "unapplied_oracle_expansion"
        return "oracle_expansion_without_effects"
    return "commensurable"


def normalize_uk_replay_compare_eids(
    replayed_eids: Iterable[str],
    oracle_eids: Iterable[str],
    oracle_physical_eid_aliases: dict[str, str] | None = None,
    oracle_visible_number_eid_aliases: dict[str, str] | None = None,
    oracle_retained_repeal_eids: Iterable[str] | None = None,
    presence_ambiguous_eids: Iterable[str] | None = None,
    oracle_suspect_eids: Iterable[str] | None = None,
) -> UKReplayCompareEIDSets:
    """Normalize UK replay-vs-oracle EID sets for known compare-shape noise.

    This is intentionally narrow and only applies to replay comparison, not
    mutation semantics. It currently handles:

    - official oracle EID parent-path drift where XML physical ancestry proves
      a different intermediate parent while preserving the same root and leaf
    - official oracle schedule EID display-number drift where the XML `Pnumber`
      visibly names a leaf label hidden by an `n` placeholder in the EID
    - non-legal UK text-fragment IDs such as `p00090`
    - case-only EID drift (`2a` vs `2A`)
    - source URI ordinal drift for generic UK containers (`part-n2` vs
      `part-2`, `schedule-paragraph-1` vs `schedule-1-paragraph-1`)
    - replay-only descendant nodes under a `section` / `article` / `schedule`
      root when oracle exposes only the collapsed root text and no child EIDs
    - replay-only wrapper paragraph nodes under `part` / `crossheading` parents
      where oracle collapses the paragraph into the parent node
    - replay-only wrapper nodes whose descendants exist in oracle but the
      wrapper itself does not (`paragraph 2A` vs oracle-only `2A-1..4`)
    - replay-only table fallback nodes when the oracle EID surface has no table
      EIDs; table wording remains compared through ancestor text, but row/cell
      fallback identity is not yet a common benchmark surface
    """
    proper_prefix_cache: dict[str, tuple[str, ...]] = {}

    def _proper_prefixes(eid: str) -> tuple[str, ...]:
        cached = proper_prefix_cache.get(eid)
        if cached is not None:
            return cached
        parts = [part for part in str(eid or "").split("-") if part]
        prefixes = tuple("-".join(parts[:idx]) for idx in range(1, len(parts)))
        proper_prefix_cache[eid] = prefixes
        return prefixes

    alias_norm: dict[str, str] = {}
    for aliases in (oracle_physical_eid_aliases or {}, oracle_visible_number_eid_aliases or {}):
        for original, replacement in aliases.items():
            normalized_original = _normalize_uk_source_container_eid(original)
            normalized_replacement = _normalize_uk_source_container_eid(replacement)
            if (
                normalized_original
                and normalized_replacement
                and normalized_original != normalized_replacement
            ):
                alias_norm[normalized_original] = normalized_replacement

    replay_norm = {
        alias_norm.get(normalized, normalized)
        for eid in replayed_eids
        if (normalized := _normalize_uk_source_container_eid(eid))
        and not _is_uk_nonlegal_text_fragment_eid(normalized)
    }
    oracle_norm = {
        alias_norm.get(normalized, normalized)
        for eid in oracle_eids
        if (normalized := _normalize_uk_source_container_eid(eid))
        and not _is_uk_nonlegal_text_fragment_eid(normalized)
    }
    def _norm_side_set(eids: Iterable[str] | None) -> set[str]:
        return {
            alias_norm.get(normalized, normalized)
            for eid in (eids or ())
            if (normalized := _normalize_uk_source_container_eid(eid))
            and not _is_uk_nonlegal_text_fragment_eid(normalized)
        }

    # Whole-provision <Repeal RetainText="true"> presence reconciliation
    # (presentation_cleanup, presence dimension — the presence analogue of
    # ``retain_text_elided_text_map``): the oracle testifies these eIds are
    # REPEALED with the wording editorially retained on the page, so a replay
    # that applied the repeal (eId absent) matches the oracle exactly as a
    # replay that kept the provision does. Accept EITHER form: drop such an
    # oracle eId only when replay does not carry it (a replay that kept it
    # still scores as an ordinary match). Comparison-only; monotone (it can
    # only remove penalized keys, never manufacture a divergence).
    retained_norm = _norm_side_set(oracle_retained_repeal_eids)
    if retained_norm:
        oracle_norm -= (retained_norm & oracle_norm) - replay_norm

    # Author-asserted oracle_suspect presence reconciliation (D3, #211/#219 —
    # oracle-defect lane; mirrors the EE / NO ``oracle_suspect`` discipline).
    # An AUTHORED claim testifies that the oracle publisher SELF-CONTRADICTS on
    # these eIds: the official effects feed marks the provision repealed +
    # Applied="true" with a real commenced date, yet the same publisher's
    # consolidation retains it live with NO repeal annotation. Replay correctly
    # applied the feed-authorised repeal (eId absent), so the oracle-only
    # residual is an oracle defect, not a replay bug. Drop such an oracle eId
    # ONLY when replay does not carry it (feed-repealed ⇒ replay dropped it):
    # this NEVER forces replay to re-add the provision, and NEVER excuses a
    # replay-only eId. Comparison-only; monotone (removes penalized oracle keys
    # only, never manufactures a divergence). Absent a claim the set is empty
    # and this is a no-op.
    oracle_suspect_norm = _norm_side_set(oracle_suspect_eids)
    if oracle_suspect_norm:
        oracle_norm -= (oracle_suspect_norm & oracle_norm) - replay_norm

    # Prospective-effect presence ambiguity (temporal_applicability): whether
    # the current consolidation reflects a structural effect whose only feed
    # in-force dates are PROSPECTIVE is point-in-time and editorial dependent
    # (see ``prospective_effect_warrant``, verified mixed-sign) — the compiled
    # ``uk_prospective_effect_applied_to_current`` observation records each
    # application. On the presence surface both forms are consistent with the
    # source, so eIds under a prospective-only op's target are excused on
    # WHICHEVER side they are one-sided: an oracle-only eId (replay applied an
    # uncommenced repeal the editors did not) and a replay-only eId (replay
    # applied an uncommenced insert) are both ambiguity, not conviction.
    ambiguous_norm = _norm_side_set(presence_ambiguous_eids)
    if ambiguous_norm:
        oracle_norm -= (ambiguous_norm & oracle_norm) - replay_norm
        replay_norm -= (ambiguous_norm & replay_norm) - oracle_norm

    dropped_prefixes: set[str] = set()
    dropped_prefix_descendants: set[str] = set()
    kept: set[str] = set()
    collapsed_roots: set[str] = set()
    oracle_has_table_eids = any(_uk_compare_eid_has_table_segment(eid) for eid in oracle_norm)
    oracle_proper_prefixes: set[str] = set()
    replay_proper_prefix_counts: Counter[str] = Counter()
    replay_proper_prefixes_by_eid: dict[str, tuple[str, ...]] = {}
    for eid in oracle_norm:
        oracle_proper_prefixes.update(_proper_prefixes(eid))
    for eid in replay_norm:
        prefixes = _proper_prefixes(eid)
        replay_proper_prefixes_by_eid[eid] = prefixes
        replay_proper_prefix_counts.update(prefixes)

    for root in oracle_norm:
        if not root.startswith(("section-", "article-", "schedule-", "crossheading-")):
            continue
        if root in oracle_proper_prefixes:
            continue
        if replay_proper_prefix_counts.get(root, 0) >= 2:
            collapsed_roots.add(root)

    for eid in sorted(replay_norm, key=lambda s: len(s)):
        if eid in dropped_prefixes or eid in dropped_prefix_descendants:
            continue
        if collapsed_roots and any(
            prefix in collapsed_roots for prefix in replay_proper_prefixes_by_eid.get(eid, ())
        ):
            continue
        if not oracle_has_table_eids and _uk_compare_eid_has_table_segment(eid):
            continue
        if eid in oracle_norm:
            kept.add(eid)
            continue
        if eid in oracle_proper_prefixes:
            continue
        match = re.match(r"(.+?)(?:_|-)paragraph-[0-9a-z]+$", eid)
        if match:
            parent = match.group(1)
            if parent in oracle_norm and ("-part-" in parent or "-crossheading-" in parent):
                dropped_prefixes.add(eid)
                dropped_prefix_descendants.update(
                    candidate
                    for candidate in replay_norm
                    if candidate.startswith(eid + "-")
                )
                continue
        kept.add(eid)

    return UKReplayCompareEIDSets(replayed=kept, oracle=oracle_norm)


def _ir_kind_name(kind: Any) -> str:
    """Normalize an IRNodeKind / string kind to its bare lowercase name."""
    value = getattr(kind, "value", kind)
    return str(value or "").split(".")[-1].strip().lower()


def _ir_label_canon(label: Any) -> str:
    return str(label or "").strip().strip(".").lower()


def _ir_label_candidates(label: Any, want_kind: str) -> set[str]:
    """Canonical comparison forms of an IR node label for target matching.

    Container labels carry drift the address label does not: a leading kind
    word (``Part IX``, ``SCHEDULE 6``) and Roman numbering on old Acts
    (``Part IX`` vs address label ``9``). Yields the lowered label, the
    kind-word-stripped token, and — for an UPPERCASE Roman token only (the
    ``canonicalize_compare_eid`` discipline, so paragraph ``(iv)`` labels are
    never touched) — its Arabic form.
    """
    raw = str(label or "").strip().strip(".")
    out = {raw.lower()}
    token = raw
    if raw.lower().startswith(want_kind + " "):
        token = raw[len(want_kind) + 1 :].strip().strip(".")
        out.add(token.lower())
    if token and token.isupper():
        from lawvm.roman import roman_to_arabic

        value = roman_to_arabic(token)
        if value:
            out.add(str(value))
    return out


def _ir_subtree_eids(node: Any, out: set[str]) -> None:
    attrs = getattr(node, "attrs", None) or {}
    eid = attrs.get("eId") or attrs.get("id")
    if eid:
        out.add(str(eid))
    for child in getattr(node, "children", ()) or ():
        _ir_subtree_eids(child, out)


def _ir_resolve_target_nodes(roots: list[Any], path: Iterable[Any]) -> list[Any]:
    """Resolve a ``LegalAddress.path`` against IR roots by (kind, label) search.

    Each step matches DESCENDANT nodes of the previous step's matches (not only
    direct children), so intermediate wrappers (crossheadings, Pblocks) are
    transparent — a diagnostic-grade resolver for the comparison layer, NOT the
    replay mutation resolver.
    """
    def _node_matches(node: Any, want_kind: str, want_label: str) -> bool:
        if _ir_kind_name(getattr(node, "kind", "")) != want_kind:
            return False
        # IR container labels may carry the kind word ("SCHEDULE 6",
        # "Part IX") and Roman numbering — match on canonical forms.
        return want_label in _ir_label_candidates(
            getattr(node, "label", ""), want_kind
        )

    current = list(roots)
    for step in path:
        kind, label = step[0], step[1]
        want_kind = _ir_kind_name(kind)
        want_label = _ir_label_canon(label)
        if not want_kind or not want_label:
            return []
        matches: list[Any] = []
        for root in current:
            # Descendant search stopping at a matching node (a match's own
            # subtree is the resolved unit, never re-matched within).
            stack = list(getattr(root, "children", ()) or ())
            while stack:
                node = stack.pop()
                if _node_matches(node, want_kind, want_label):
                    matches.append(node)
                    continue
                stack.extend(getattr(node, "children", ()) or ())
            # A supplements root may itself BE the addressed schedule node.
            if _node_matches(root, want_kind, want_label):
                matches.append(root)
        if not matches:
            return []
        current = matches
    return current


def _ir_statute_roots(statute: Any) -> list[Any]:
    roots: list[Any] = []
    body = getattr(statute, "body", None)
    if body is not None:
        roots.append(body)
    roots.extend(getattr(statute, "supplements", ()) or ())
    return roots


def uk_prospective_only_presence_ambiguous_eids(
    effects: Iterable[Any],
    ops: Iterable[Any],
    *,
    enacted_statute: Any = None,
    replayed_statute: Any = None,
) -> set[str]:
    """eIds whose presence is ambiguous because a PROSPECTIVE-ONLY effect owns them.

    A structural effect whose only feed in-force dates are prospective has not
    been commenced per the feed's own testimony; whether the current
    consolidation reflects it anyway is point-in-time and editorial dependent
    (``prospective_effect_warrant`` — an empirical blanket do-not-apply gate is
    verified mixed-sign). The presence comparison therefore cannot bill either
    form. This helper projects the recorded
    ``uk_prospective_effect_applied_to_current`` population onto the compare-eId
    surface: for every compiled op owned by a prospective-only structural
    effect, the op target's subtree eIds — resolved against the ENACTED IR (what
    a repeal/replace removes) and the REPLAYED IR (what an insert/replace adds)
    — are returned for ``normalize_uk_replay_compare_eids``'s
    ``presence_ambiguous_eids`` dual-form acceptance. Comparison-only; compiled
    ops and materialized text are untouched.
    """
    prospective_ids = {
        str(effect_id)
        for e in effects
        if (effect_id := getattr(e, "effect_id", ""))
        and getattr(e, "is_prospective_only", False)
        and e.is_structural_for_replay()
    }
    if not prospective_ids:
        return set()
    ambiguous: set[str] = set()
    enacted_roots = _ir_statute_roots(enacted_statute) if enacted_statute is not None else []
    replayed_roots = _ir_statute_roots(replayed_statute) if replayed_statute is not None else []
    for op in ops:
        op_id = str(getattr(op, "op_id", "") or "")
        if op_id not in prospective_ids:
            base, sep, suffix = op_id.rpartition("_")
            if not (sep and suffix.isdigit() and base in prospective_ids):
                continue
        target = getattr(op, "target", None)
        path = tuple(getattr(target, "path", ()) or ())
        if not path:
            # A whole-Act prospective op would excuse the entire comparison;
            # never widen the ambiguity to the whole statute.
            continue
        for roots in (enacted_roots, replayed_roots):
            if not roots:
                continue
            for node in _ir_resolve_target_nodes(roots, path):
                _ir_subtree_eids(node, ambiguous)
    return ambiguous


def classify_uk_current_projection_eid_shape(
    *,
    enacted_eids: Iterable[str],
    oracle_eids: Iterable[str],
) -> str:
    """Classify current-oracle projections that are not replay-frontier claims."""
    enacted_norm = {_normalize_uk_source_container_eid(eid) for eid in enacted_eids if eid}
    oracle_norm = {_normalize_uk_source_container_eid(eid) for eid in oracle_eids if eid}
    if not enacted_norm or not oracle_norm:
        return ""
    if not oracle_norm < enacted_norm:
        return ""
    if len(oracle_norm) > 5:
        return ""
    if len(enacted_norm) < 3 * len(oracle_norm):
        return ""
    roots: set[str] = set()
    for eid in oracle_norm:
        match = re.match(r"^(section|article|rule|regulation)-([^-]+)", eid)
        if match is None:
            return ""
        roots.add(f"{match.group(1)}-{match.group(2)}")
    if len(roots) != 1:
        return ""
    return "spent_amending_act_current_projection"


def classify_uk_commencement_current_projection(
    *,
    replay_compare_eids: Iterable[str],
    oracle_compare_eids: Iterable[str],
    commenced_replay_eids: Iterable[str],
    commenced_oracle_eids: Iterable[str],
) -> str:
    """Classify current-oracle surfaces that project a commenced subset.

    This is a benchmark/adjudication classifier, not a replay normalizer. It
    applies only when the full oracle EID surface is contained in replay, while
    the independently computed commencement lens exactly agrees. In that shape
    the remaining full-score deficit is replay-extra future/uncommenced
    structure, not an unsupported mutation.
    """
    replay_norm = {_normalize_uk_source_container_eid(eid) for eid in replay_compare_eids if eid}
    oracle_norm = {_normalize_uk_source_container_eid(eid) for eid in oracle_compare_eids if eid}
    commenced_replay_norm = {
        _normalize_uk_source_container_eid(eid) for eid in commenced_replay_eids if eid
    }
    commenced_oracle_norm = {
        _normalize_uk_source_container_eid(eid) for eid in commenced_oracle_eids if eid
    }
    if not replay_norm or not oracle_norm or not commenced_oracle_norm:
        return ""
    if not oracle_norm < replay_norm:
        return ""
    if commenced_replay_norm != commenced_oracle_norm:
        return ""
    if not commenced_oracle_norm <= oracle_norm:
        return ""
    replay_extra_count = len(replay_norm - oracle_norm)
    if replay_extra_count < max(10, len(oracle_norm) // 10):
        return ""
    return "commencement_current_projection"


@lru_cache(maxsize=65536)
def _normalize_uk_source_container_eid(eid: str) -> str:
    parts: list[str] = []
    for part in str(eid or "").lower().split("-"):
        if not part:
            continue
        match = re.fullmatch(r"(chapter|part|schedule|paragraph)([0-9]+[a-z]?)", part)
        if match is not None:
            parts.extend([match.group(1), match.group(2)])
            continue
        parts.append(part)
    if not parts:
        return ""
    normalized: list[str] = []
    idx = 0
    while idx < len(parts):
        part = parts[idx]
        child_starts = _UK_SOURCE_CONTAINER_EID_CHILD_STARTS.get(part)
        if child_starts is None:
            normalized.append(part)
            idx += 1
            continue
        normalized.append(part)
        next_part = parts[idx + 1] if idx + 1 < len(parts) else ""
        if not next_part:
            # A container token with no label is not schedule/part/chapter 1.
            idx += 1
            continue
        match = re.fullmatch(r"n(?P<label>[0-9]+[a-z]?)", next_part)
        if match is not None:
            normalized.append(match.group("label"))
            idx += 2
            continue
        if re.fullmatch(r"[0-9]+[a-z]?", next_part):
            idx += 1
            continue
        if next_part in child_starts:
            normalized.append("1")
        idx += 1
    return "-".join(normalized)


def _is_uk_nonlegal_text_fragment_eid(eid: str) -> bool:
    return re.fullmatch(r"p[0-9]{4,}[a-z]?", str(eid or "").lower()) is not None


def _uk_compare_eid_has_table_segment(eid: str) -> bool:
    parts = [part for part in re.split(r"[-_]+", str(eid or "").lower()) if part]
    return any(part in {"table", "row", "cell", "header", "headercell"} for part in parts)


def is_core_uk_comparison(comparison_class: str) -> bool:
    """Return True when the UK comparison belongs in the core replay frontier."""
    return comparison_class in UK_CORE_COMPARISON_CLASSES


def _uk_replay_residual_kind_for_side(
    base_kind: str,
    *,
    replay_only: list[str],
    oracle_only: list[str],
) -> str:
    if replay_only and oracle_only:
        return f"{base_kind}_mixed_residual_eids"
    if replay_only:
        return f"{base_kind}_replay_only_residual_eids"
    if oracle_only:
        return f"{base_kind}_oracle_only_residual_eids"
    return base_kind


def classify_uk_replay_residual(
    *,
    only_in_replayed: Iterable[str] = (),
    only_in_oracle: Iterable[str] = (),
    adjudication_kinds: Iterable[str] = (),
) -> UKReplayResidualClassification:
    """Classify UK replay residuals into proved-vs-unresolved buckets.

    Residual EID mismatch alone is not sufficient to prove a replay bug.
    We only promote to PROVED_REPLAY_BUG when the replay engine emitted a
    direct replay-owned adjudication. Otherwise the residual remains
    unresolved and is partitioned by which side still carries residue.
    """
    replay_only = [str(eid or "") for eid in only_in_replayed if str(eid or "")]
    oracle_only = [str(eid or "") for eid in only_in_oracle if str(eid or "")]
    adjudications = {
        str(kind or "")
        for kind in adjudication_kinds
        if str(kind or "")
    }
    if adjudications & UK_REPLAY_BUG_ADJUDICATION_KINDS:
        for kind in UK_REPLAY_BUG_PROOF_KIND_PRIORITY:
            if kind in adjudications:
                return UKReplayResidualClassification(
                    tier="PROVED_REPLAY_BUG",
                    kind=UK_REPLAY_BUG_PROOF_KIND_BY_ADJUDICATION_KIND[kind],
                )
    if adjudications & UK_REPLAY_SOURCE_SHAPE_ADJUDICATION_KINDS:
        for adjudication_kind, residual_kind in _UK_REPLAY_SOURCE_SHAPE_RESIDUAL_KIND_PRIORITY:
            if adjudication_kind in adjudications:
                return UKReplayResidualClassification(tier="UNRESOLVED", kind=residual_kind)
        return UKReplayResidualClassification(
            tier="UNRESOLVED",
            kind=_UK_REPLAY_SOURCE_SHAPE_RESIDUAL_DEFAULT_KIND,
        )
    if adjudications & UK_REPLAY_TEXT_SURFACE_ADJUDICATION_KINDS:
        for adjudication_kind, residual_kind in _UK_REPLAY_TEXT_SURFACE_RESIDUAL_KIND_PRIORITY:
            if adjudication_kind in adjudications:
                return UKReplayResidualClassification(
                    tier="UNRESOLVED",
                    kind=_uk_replay_residual_kind_for_side(
                        residual_kind,
                        replay_only=replay_only,
                        oracle_only=oracle_only,
                    ),
                )
    if replay_only and oracle_only:
        return UKReplayResidualClassification(tier="UNRESOLVED", kind="uk_mixed_residual_eids")
    if replay_only:
        return UKReplayResidualClassification(tier="UNRESOLVED", kind="uk_replay_only_residual_eids")
    if oracle_only:
        return UKReplayResidualClassification(tier="UNRESOLVED", kind="uk_oracle_only_residual_eids")
    return UKReplayResidualClassification(tier="UNRESOLVED", kind="no_strong_claim")


def _normalize_effect_text(text: str) -> str:
    return " ".join((text or "").split()).strip().lower()


def _normalize_compare_text(text: str) -> str:
    return re.sub(r"[^a-z0-9]+", "", (text or "").lower())


def _is_synthetic_text_patch_selector(text: str) -> bool:
    return bool(re.match(r"^TEXT(?:_|$)", (text or "").strip()))


def _literal_text_patch_match_present(match: str, surfaces: Iterable[str]) -> bool:
    match_text = " ".join((match or "").split()).strip()
    if not match_text:
        return False
    pattern = re.escape(match_text).replace(r"\ ", r"\s+")
    if match_text[0].isalnum():
        pattern = r"(?<![A-Za-z0-9])" + pattern
    if match_text[-1].isalnum():
        pattern += r"(?![A-Za-z0-9])"
    if any(re.search(pattern, surface or "", re.I) for surface in surfaces):
        return True
    norm_match = _normalize_compare_text(match_text)
    if len(norm_match) <= 1:
        return False
    return any(norm_match in _normalize_compare_text(surface) for surface in surfaces)


def _looks_like_instruction_text(text: str) -> bool:
    norm = _normalize_effect_text(text)
    return bool(
        re.search(
            r"\b("
            r"insert|substitute|omit|repeal|renumber|after|before|at the end|"
            r"become|becomes|"
            r"in subsection|in paragraph|in sub-paragraph|in section|for paragraphs|for sub-paragraphs"
            r")\b",
            norm,
            re.I,
        )
    )


def _looks_like_definition_entry_payload(text: str) -> bool:
    norm = _normalize_effect_text(text)
    return bool(
        re.search(r"^[\"“][^\"”]{1,200}[\"”]\s+(?:means|includes|has\b)", norm)
        or re.search(r"^[\"“][^\"”]{1,200}[\"”]\s+means[—-]", norm)
        or (
            re.search(r"\b(?:inserted|insert)\s*[—-]?\s*[\"“]", norm)
            and re.search(
                r"[\"“][^\"”]{1,200}[\"”]\s+"
                r"(?:means|includes|has\s+the\s+(?:same\s+)?meaning\b)",
                norm,
            )
        )
    )


def _looks_like_definition_entry_substitution_payload(text: str) -> bool:
    norm = _normalize_effect_text(text)
    if not norm or not re.search(r"^[\"“][^\"”]{1,200}[\"”]", norm):
        return False
    return bool(
        _looks_like_definition_entry_payload(norm)
        or re.search(
            r"^[\"“][^\"”]{1,200}[\"”](?:s|’s|'s)?\s+"
            r"[^.;]{0,200}?"
            r"(?:is|are)\s+(?:the\s+)?(?:amount|person|body|scheme|right|duty|power|period|rate)\b",
            norm,
        )
    )


def _looks_like_labelled_purpose_payload_fragment(text: str) -> bool:
    norm = _normalize_effect_text(text)
    return bool(
        re.search(
            r"^(?:[0-9]+[A-Za-z]?|[A-Za-z])\s+"
            r"for\s+the\s+purposes?\s+of\s+this\s+"
            r"(?:paragraph|sub-?paragraph|section|subsection|schedule)\b",
            norm,
        )
    )


_DEFINITION_LIST_END_INSERT_RE = re.compile(
    r"\bat\s+the\s+end\s+insert(?:ed)?\s*[—-]?\s+"
    r"(?:definitions?\s+relating\s+to\b.{0,240}?)?"
    r"[\"“][^\"”]{1,200}[\"”]\s+"
    r"(?:means|has\s+the\s+(?:same\s+)?meaning|is\s+to\s+be\s+construed)\b",
    flags=re.I,
)
_DEFINITION_ANCHOR_TAIL_INSERT_RE = compile_classifier_regex(
    r"\bfor\s+the\s+full\s+stop\s+at\s+the\s+end\s+of\s+the\s+definition\s+of\s+"
    r"[\"“][^\"”]{1,200}[\"”]\s+"
    r"substitute\s+a\s+semicolon\s+and\s+after\s+that\s+definition\s+insert\b",
    flags=re.I,
          classifier_id="uk_legislation.source_adjudication.definition_anchor_tail_insert_re",
          enable_prefilter=True,
)
_SCHEDULE_NOTE_SOURCE_INSERT_RE = re.compile(
    r"\b(?:in\s+the\s+notes?(?:\s+to\s+schedule\s+[0-9A-Za-z]+)?\s*,?\s+)?"
    r"(?:after|before)\s+the\s+(?:(?:note|paragraph)\s+"
    r"(?:relating\s+to|on)|paragraph\s+in\s+the\s+notes?\s+headed)\b"
    r".{0,500}?\binsert\b",
    flags=re.I,
)
_SCHEDULE_NOTE_SOURCE_OMIT_RE = re.compile(
    r"\b(?:in\s+the\s+notes?(?:\s+to\s+schedule\s+[0-9A-Za-z]+)?\s*,?\s+)?"
    r"omit\s+the\s+(?:note|paragraph)\s+(?:relating\s+to|on)\b",
    flags=re.I,
)


def _looks_like_definition_list_end_insert_instruction(text: str) -> bool:
    norm = _normalize_effect_text(text)
    if "at the end" not in norm or "insert" not in norm:
        return False
    if not (
        "definitions relating" in norm
        or re.search(r"[\"“][^\"”]{1,200}[\"”]\s+means\b", norm)
    ):
        return False
    return bool(_DEFINITION_LIST_END_INSERT_RE.search(norm))


def _looks_like_definition_anchor_tail_insert_instruction(text: str) -> bool:
    norm = _normalize_effect_text(text)
    if "definition of" not in norm or "after that definition" not in norm:
        return False
    if "full stop" not in norm or "semicolon" not in norm:
        return False
    return bool(_DEFINITION_ANCHOR_TAIL_INSERT_RE.search(norm))


def _looks_like_schedule_note_source_instruction(text: str, *, target_paths: Iterable[str] = ()) -> bool:
    norm = _normalize_effect_text(text)
    targets_norm = " ".join(str(path or "").lower() for path in target_paths)
    if "note" not in norm and "note" not in targets_norm:
        return False
    if not re.search(r"\b(?:insert|omit|substitute)\b", norm):
        return False
    return bool(
        _SCHEDULE_NOTE_SOURCE_INSERT_RE.search(norm)
        or _SCHEDULE_NOTE_SOURCE_OMIT_RE.search(norm)
        or (
            re.search(r"(?:^|[:/ -])notes?\b", targets_norm) is not None
            and re.search(r"\b(?:in\s+the\s+notes?|the\s+note\s+relating\s+to|the\s+paragraph\s+(?:relating\s+to|on))\b", norm)
        )
    )


def _looks_like_schedule_list_entry_instruction(text: str) -> bool:
    norm = _normalize_effect_text(text)
    if not (
        re.search(
            r"\b(?:before|after|for)\s+(?:the\s+)?entry\s+(?:(?:relating|relation)\s+to|for)\b",
            norm,
        )
        or re.search(r"\b(?:before|after)\s+(?:the\s+)?entry\b", norm)
        or re.search(r"\bfor\s+(?:the\s+)?entry\s+(?:beginning|that\s+begins?)\b", norm)
        or re.search(r"\bfor\s+(?:the\s+)?entries?\b.{0,240}\bsubstitute\b", norm)
        or re.search(r"\bomit\s+(?:the\s+)?entry\s+for\b", norm)
        or re.search(r"\bomit\s+the\s+following\s+entries\b", norm)
        or re.search(
            r"\bschedule\s+[0-9A-Za-z]+\b.{0,160}\b"
            r"(?:insert|inserted|inserting|insertion)\s+at\s+the\s+end\b",
            norm,
        )
        or re.search(
            r"\bschedule\s+[0-9A-Za-z]+\b.{0,200}\b"
            r"at\s+the\s+end\s+of\s+the\s+list\b.{0,160}\binsert\b",
            norm,
        )
        or re.search(
            r"\bschedule\s+[0-9A-Za-z]+\b.{0,200}\b"
            r"at\s+the\s+end\s+of\s+the\s+part\b.{0,160}\binsert\b",
            norm,
        )
        or re.search(
            r"\bschedule\s+[0-9A-Za-z]+\b.{0,200}\b"
            r"at\s+the\s+end\s+(?:there\s+is\s+)?inserted\b",
            norm,
        )
    ):
        return False
    if re.search(r"\b(?:table|column|row)\b", norm):
        return False
    return bool(
        re.search(
            r"\b(?:insert|inserted|inserting|insertion|substitute|substituted|omit|repeal)\b",
            norm,
        )
    )


def _looks_like_table_entry_instruction(text: str, *, target_paths: Iterable[str] = ()) -> bool:
    norm = _normalize_effect_text(text)
    targets_norm = " ".join(str(path or "").lower() for path in target_paths)
    target_names_table = re.search(r"(?:^|[:/ -])table\b", targets_norm) is not None
    if "corresponding entry" in norm:
        return False
    has_entry_text = (
        re.search(r"\b(?:entry|entries)\b", norm) is not None
        or (target_names_table and re.search(r"\bafter\s+(?:that\s+)?entry\s+[0-9A-Za-z]+\b", norm) is not None)
        or (target_names_table and re.search(r"\bafter\s+that\s+entry\b", norm) is not None)
    )
    has_column_instruction = (
        re.search(r"\b(?:table|column|columns)\b", norm) is not None
        or target_names_table
    )
    if not has_entry_text and not has_column_instruction:
        return False
    if not re.search(
        r"\b(?:insert|inserted|substitute|substituted|omit|omitted|repeal|repealed|amend|amended|add|added)\b",
        norm,
    ):
        return False
    return bool(
        re.search(r"\b(?:table|column|columns)\b", norm)
        or (target_names_table and re.search(r"\bafter\s+(?:that\s+)?entry\b", norm))
        or (
            target_names_table
            and re.search(
                r"\b(?:after|before)\s+(?:paragraph|sub-?paragraph)\s*\([0-9A-Za-z]+\)\s+insert(?:\b|\s*[—-])",
                norm,
            )
        )
        or (target_names_table and re.search(r"\bat\s+the\s+end\s+insert(?:ed)?\b", norm))
        or (target_names_table and re.search(r"\bbetween\s+the\s+\w+\s+and\s+\w+\s+columns?\b", norm))
    )


def _looks_like_table_surface_instruction(text: str, *, target_paths: Iterable[str] = ()) -> bool:
    norm = _normalize_effect_text(text)
    targets_norm = " ".join(str(path or "").lower() for path in target_paths)
    if re.search(r"(?:^|[:/ -])table\b", targets_norm) is None:
        return False
    return bool(
        re.search(r"\bcorresponding\s+entry\b", norm)
        or re.search(r"\bomit\s+point\s+[0-9A-Za-z]+\b", norm)
        or re.search(r"\b(?:after|before)\s+(?:the\s+)?reference\s+to\b", norm)
        or re.search(r"\bomit\s+(?:the\s+)?reference\s+to\b", norm)
        or re.search(r"\bomit\s+(?:the\s+)?entries?\s+(?:for|relating\s+to)\b", norm)
        or re.search(
            r"\bomit\s+(?:the\s+)?(?:first|second|third|\d+(?:st|nd|rd|th)?)\s+"
            r"rows?\s+after\s+(?:the\s+)?heading\b",
            norm,
        )
        or re.search(
            r"\bomit\s+(?:the\s+)?heading\b.{0,240}\b(?:rows?\s+following\s+it|"
            r"(?:first|second|third|\d+(?:st|nd|rd|th)?)\s+rows?\s+following)\b",
            norm,
        )
        or re.search(
            r"\bafter\s+[“\"'‘][^\"'\u201c\u201d\u2018\u2019]{1,500}[”\"'’],?\s+insert(?:\b|\s*[—-])",
            norm,
        )
    )


def _looks_like_table_crossheading_target(text: str, *, target_paths: Iterable[str] = ()) -> bool:
    norm = _normalize_effect_text(text)
    targets_norm = " ".join(str(path or "").lower() for path in target_paths)
    if re.search(r"\btable\s+cross[- ]?heading\b", targets_norm):
        return True
    if re.search(r"(?:^|[:/ -])table\b", targets_norm) and "crossheading" in targets_norm:
        return True
    if re.search(r"(?:^|[:/ -])table\b", targets_norm) and re.search(
        r"\bcross[- ]?heading\b",
        norm,
    ):
        return True
    return bool(
        re.search(r"\btable\b", norm)
        and re.search(r"\bcross[- ]?heading\b", norm)
        and re.search(r"\b(?:entry|entries|row|column|columns)\b", norm)
    )


def _looks_like_schedule_list_entry_fragment(
    text: str,
    *,
    target_paths: Iterable[str] = (),
) -> bool:
    norm = _normalize_effect_text(text)
    if "insert" not in norm:
        return False
    targets_norm = " ".join(str(path or "").lower() for path in target_paths)
    if not re.search(r"\b(?:sch\.?|schedule)\b", targets_norm):
        return False
    return bool(
        re.search(r"\bat\s+the\s+end\b.{0,160}\binsert\b", norm)
        or re.search(r"\bafter\s+(?:that\s+)?entry\s+insert\b", norm)
    )


def _looks_like_appropriate_place_insert_instruction(text: str) -> bool:
    norm = _normalize_effect_text(text)
    return bool(
        re.search(
            r"\b(?:at|in)\s+(?:an?|the)?\s*appropriate\s+"
            r"(?:places?|alphabetical\s+position)\b",
            norm,
        )
        and re.search(r"\b(?:insert|inserted|insertion|substitute)\b", norm)
    )


def _looks_like_appropriate_place_definition_entry_insert_instruction(text: str) -> bool:
    norm = _normalize_effect_text(text)
    if not _looks_like_appropriate_place_insert_instruction(norm):
        return False
    if not re.search(r"\binsert(?:ed|ion)?\b", norm):
        return False
    return bool(
        re.search(
            r"[\"“][^\"”]{1,160}[\"”]\s*(?:,\s*[^;]{1,180})?\s+"
            r"(?:means|has\s+the\s+same\s+meaning|has\s+the\s+meaning|"
            r"is\s+to\s+be\s+construed|shall\s+be\s+construed|includes)\b",
            norm,
        )
    )


def _looks_like_appropriate_place_index_entry_insert_instruction(text: str) -> bool:
    norm = _normalize_effect_text(text)
    if not _looks_like_appropriate_place_insert_instruction(norm):
        return False
    if _looks_like_appropriate_place_definition_entry_insert_instruction(norm):
        return False
    if not re.search(r"\binsert(?:ed|ion)?\b", norm):
        return False
    if re.search(r"\b(?:means|has\s+the\s+meaning|is\s+to\s+be\s+construed)\b", norm):
        return False
    return bool(
        re.search(
            r"[\"“]?[^\"”]{1,120}[\"”]?\s+paragraph\s+[0-9A-Za-z]+(?:\([0-9A-Za-z]+\))?\b",
            norm,
        )
    )


# Compiled at module scope per §1.11.  Single greedy .+ between two anchors;
# Schedule headers can be long so bound to .{0,800}? (lazy).  Fast-guard on
# "extent" is conservative — the word is required by the terminal anchor.
_REPEAL_SCHEDULE_TABLE_SOURCE_RE = re.compile(
    r"\b(?:enactment|reference|chapter|short title|title)\b.{0,800}?"
    r"\bextent\s+of\s+repeal(?:\s+or\s+revocation)?\b"
)


def _looks_like_repeal_schedule_table_source(
    *,
    extracted_tag: str | None,
    effect_type: str,
    text: str,
) -> bool:
    tag = extracted_tag or ""
    if tag not in {"Schedule", "Part", "Table", "Tgroup", "Pblock"}:
        return False
    norm = _normalize_effect_text(text)
    # Fast-guard: "extent" is required by the pattern's terminal anchor.
    if "extent" in norm and _REPEAL_SCHEDULE_TABLE_SOURCE_RE.search(norm):
        return True
    norm_effect_type = _normalize_effect_text(effect_type)
    if not any(term in norm_effect_type for term in ("repeal", "omit")):
        return False
    return bool(re.search(r"\bthe\s+whole\s+act\s+except\b", norm))


def _looks_like_savings_note_repeal_table_frontier(
    *,
    effect_type: str,
    affecting_provisions: str,
    extracted_tag: str,
    extracted_text: str,
) -> bool:
    """Recognize a feed note reference that cannot own a nearby table row.

    This is an evidence classifier only.  It requires the blocking
    repeal-table lowering record at the call site; the note reference and the
    repeal-table source witness then refine the manual-frontier label without
    widening the source search or emitting an operation.
    """
    if extracted_tag not in {"Schedule", "Part", "Table", "Tgroup", "Pblock"}:
        return False
    if not _UK_AFFECTING_NOTE_REFERENCE_RE.search(
        " ".join(str(affecting_provisions or "").split())
    ):
        return False
    effect_type_norm = _normalize_effect_text(effect_type)
    if not any(term in effect_type_norm for term in ("repeal", "omit")):
        return False
    source_norm = _normalize_effect_text(extracted_text)
    # The report surface intentionally carries only a bounded source preview;
    # the blocking lowering rule already proves that the full source was in a
    # repeal-table lane, so do not require the literal ``table`` header to fit
    # inside that preview.
    return "repeal" in source_norm


def _looks_like_structural_sibling_insert_instruction(text: str) -> bool:
    norm = _normalize_effect_text(text)
    if re.search(
        r"\bafter\s+(?:paragraph|sub-?paragraph|subsection)\s*\([0-9A-Za-z]+\)"
        r"\s*,?\s+insert\s*[—-]\s*(?:and|or|but)\b",
        norm,
    ):
        return False
    return bool(
        re.search(
            r"\bafter\s+(?:paragraph|sub-?paragraph|subsection)\s*\([0-9A-Za-z]+\)\s+insert(?:\b|\s*[—-])",
            norm,
        )
        or re.search(
            r"\bafter\s+that\s+(?:unnumbered\s+paragraph|paragraph|sub-?paragraph|subsection)"
            r"\s*,?\s+insert(?:\b|\s*[—-])",
            norm,
        )
        or re.search(
            r"\bat\s+the\s+end\s+of\s+(?:paragraph|sub-?paragraph|subsection)\s*\([0-9A-Za-z]+\)\s*,?\s+insert\s*[—-]",
            norm,
        )
        or re.search(
            r"\bat\s+the\s+end\s+of\s+(?:paragraph|sub-?paragraph|subsection)"
            r"\s*\([0-9A-Za-z]+\)\s*,?\s+omit\s+(?:the\s+)?full[- ]stop\s+"
            r"and\s+insert\s*[—-]",
            norm,
        )
        or re.search(
            r"\bat\s+the\s+end\s+of\s+"
            r"(?:paragraph|sub-?paragraph|subsection)\s*\([0-9A-Za-z]+\)\s+"
            r"insert\s+[,;:]?\s*(?:and|or)\s+[a-z]\b",
            norm,
        )
        or re.search(
            r"\bbefore\s+(?:paragraph|sub-?paragraph|subsection)\s*\([0-9A-Za-z]+\)\s+insert(?:\b|\s*[—-])",
            norm,
        )
    )


_DEICTIC_STRUCTURAL_SIBLING_INSERT_RE = re.compile(
    r"\bafter\s+that\s+"
    r"(?:unnumbered\s+paragraph|paragraph|sub-?paragraph|subsection)"
    r"\s*,?\s+insert(?:\b|\s*[—-])"
)


def _looks_like_deictic_structural_sibling_insert_instruction(text: str) -> bool:
    norm = _normalize_effect_text(text)
    return bool(_DEICTIC_STRUCTURAL_SIBLING_INSERT_RE.search(norm))


def _looks_like_structural_child_range_substitution_instruction(text: str) -> bool:
    norm = _normalize_effect_text(text)
    return bool(
        re.search(
            r"\bfor\s+(?:paragraphs|sub-?paragraphs|subsections)\s+"
            r"\([0-9A-Za-z]+\)\s+and\s+\([0-9A-Za-z]+\)\s+"
            r"(?:there\s+(?:is|are|shall\s+be)\s+substituted|substitute)\b",
            norm,
        )
        or re.search(
            r"\bfor\s+(?:paragraphs|sub-?paragraphs|subsections)\s+"
            r"\([0-9A-Za-z]+\)\s+to\s+\([0-9A-Za-z]+\)"
            r"(?:\s+of\s+the\s+definition\s+of\s+[\"“][^\"”]+[\"”])?"
            r".*\bsubstitute\b",
            norm,
        )
    )


def _looks_like_deictic_text_substitution_instruction(text: str) -> bool:
    norm = _normalize_effect_text(text)
    return bool(
        re.search(
            r"\bfor\s+those\s+words\s+in\s+the\s+"
            r"(?:first|second|third|fourth|fifth)\s+place\s+where\s+they\s+"
            r"(?:occur|appear)\s+substitute\b",
            norm,
        )
    )


def _looks_like_savings_qualified_text_omission(text: str) -> bool:
    norm = _normalize_effect_text(text)
    if "omit" not in norm or "except" not in norm:
        return False
    if not re.search(r"\bomit(?:ted)?\b.{0,360}?\bexcept\s+in\s+the\s+case\s+of\b", norm):
        return False
    return bool(
        re.search(r"\bcommencement\s+of\s+this\s+(?:paragraph|section|subsection)\b", norm)
        or re.search(r"\bimmediately\s+before\s+commencement\b", norm)
        or re.search(r"\bpreviously\s+(?:retired|died|held)\b", norm)
    )


def _looks_like_definition_child_structural_substitution_instruction(text: str) -> bool:
    norm = _normalize_effect_text(text)
    return bool(
        re.search(r"\bin\s+the\s+definition\s+of\s+[\"“][^\"”]+[\"”]", norm)
        and re.search(
            r"\bfor\s+paragraph\s+\([0-9A-Za-z]+\).{0,120}\bsubstitute\b",
            norm,
        )
    )


def _looks_like_nested_definition_child_structural_substitution_instruction(text: str) -> bool:
    norm = _normalize_effect_text(text)
    return bool(
        re.search(r"\bin\s+paragraph\s+\([0-9A-Za-z]+\)\s+of\s+the\s+definition\s+of\s+[\"“][^\"”]+[\"”]", norm)
        and re.search(
            r"\bfor\s+sub-?paragraph\s+\([0-9ivxlcdm]+\).{0,160}\bsubstitute\b",
            norm,
        )
    )


def _looks_like_definition_child_structural_insert_instruction(text: str) -> bool:
    norm = _normalize_effect_text(text)
    return bool(
        re.search(r"\bin\s+the\s+definition\s+of\s+[\"“][^\"”]+[\"”]", norm)
        and re.search(
            r"\bafter\s+paragraph\s+\([0-9A-Za-z]+\)\s+"
            r"\(\s*but\s+before\s+the\s+[\"“]?(?:or|and)[\"”]?\s+"
            r"at\s+the\s+end\s+of\s+that\s+paragraph\s*\)\s+"
            r"insert(?:\b|\s*[—-])",
            norm,
        )
    )


_DEICTIC_DEFINITION_RANGE_TO_END_SUBSTITUTION_RE = re.compile(
    r"\bfor\s+(?:the\s+)?words?\s+from\s+[\"“][^\"”]{1,240}[\"”]\s+"
    r"to\s+the\s+end\s+of\s+the\s+definition,?\s+"
    r"substitute\s+[\"“][^\"”]{1,600}[\"”]",
    flags=re.I,
)


def _looks_like_deictic_definition_range_to_end_substitution(text: str) -> bool:
    norm = _normalize_effect_text(text)
    if "to the end of the definition" not in norm or "substitute" not in norm:
        return False
    if "in the definition of" in norm:
        return False
    return bool(_DEICTIC_DEFINITION_RANGE_TO_END_SUBSTITUTION_RE.search(norm))


def _looks_like_amendment_program_inserted_parent_instruction(text: str) -> bool:
    norm = _normalize_effect_text(text)
    return bool(
        re.search(
            r"\bin\s+the\s+inserted\s+(?:section|paragraph|sub-?paragraph|subsection)\b",
            norm,
        )
        and re.search(
            r"\b(?:after|before)\s+(?:paragraph|sub-?paragraph|subsection)\s*\([0-9A-Za-z]+\)\s+insert(?:\b|\s*[—-])",
            norm,
        )
    )


def _looks_like_amendment_program_inserted_anchor_instruction(text: str) -> bool:
    norm = _normalize_effect_text(text)
    if "as inserted" not in norm and "inserted by" not in norm:
        return False
    return bool(
        re.search(
            r"\b(?:after|before)\s+"
            r"(?:ground|paragraph|sub-?paragraph|subsection)\s+"
            r"(?:\([0-9A-Za-z]+\)|[0-9A-Za-z]+(?:\([0-9A-Za-z]+\))?)\s+"
            r"(?:as\s+inserted(?:\s+by\b[^,;—-]{0,120})?|\(\s*inserted\s+by\b[^)]{0,160}\))"
            r",?\s+"
            r"insert(?:\b|\s*[—-])",
            norm,
        )
    )


def _looks_like_amendment_program_set_out_instruction(text: str) -> bool:
    norm = _normalize_effect_text(text)
    if "as set out in paragraph" not in norm:
        return False
    if "which is to have effect" not in norm:
        return False
    return bool(
        re.search(r"\bas\s+set\s+out\s+in\s+paragraph\s+[0-9A-Za-z]+(?:\([0-9A-Za-z]+\))*", norm)
        and re.search(r"\b(?:omit|insert|substitute|replace|repeal)\b", norm)
    )


def _looks_like_non_substantive_shell(text: str) -> bool:
    norm = " ".join((text or "").split()).strip()
    if not norm:
        return False
    # UK extracted source often preserves a list label like "b" or "i" ahead
    # of dotted shell placeholders.
    norm = _NON_SUBSTANTIVE_SHELL_LABEL_RE.sub("", norm)
    if _ASCII_LETTER_RE.search(norm):
        return False
    return norm.count(".") >= 4


def _looks_like_reference_only_source(text: str) -> bool:
    norm = " ".join((text or "").split()).strip()
    if not norm:
        return False
    norm = _NON_SUBSTANTIVE_SHELL_LABEL_RE.sub("", norm)
    if _QUOTE_CHAR_RE.search(norm):
        return False
    if _looks_like_instruction_text(norm):
        return False
    if _REFERENCE_ONLY_SOURCE_PREFIX_RE.match(norm):
        return True
    if re.match(r"^[A-Z][A-Za-z'(),.& -]+ Act \d{4}[,.;]?$", norm):
        return True
    return False


def _looks_like_definition_article_source_without_action(text: str) -> bool:
    """Recognize a definitions article that carries no mutation instruction.

    Some effect-feed rows point at an Order/Rules definitions article while
    claiming an affected Act-wide target.  The source text is real, but it does
    not prove an amendment or application relation.  Classify that mismatch as
    source-insufficient evidence; this helper never authorizes replay.
    """
    norm = " ".join((text or "").split()).strip().lower()
    if not norm or "unless the contrary intention appears" not in norm:
        return False
    if not re.search(r"\bin\s+this\s+(?:order|rules?|regulations?)\b", norm):
        return False
    if not re.search(r"\bmeans\b", norm):
        return False
    return not re.search(
        r"\b(?:insert\w*|substitut\w*|replac\w*|repeal\w*|omit\w*|renumber\w*)\b",
        norm,
    )


def _looks_like_commencement_effect_source(text: str) -> bool:
    norm = " ".join((text or "").split()).strip().lower()
    if not norm:
        return False
    # Commencement instruments alter temporal applicability, not the target
    # statute text/tree, under the current UK structural replay lens.
    return bool(re.search(r"\bshall\s+come\s+into\s+force\b|\bcomes?\s+into\s+force\b", norm))


def _looks_like_application_by_reference_effect_source(text: str) -> bool:
    norm = _normalize_effect_text(text)
    if not norm:
        return False
    if application_formula_source_evidence(norm) is not None:
        return True
    if re.search(r"\b(?:insert|substitute|omit|repeal|renumber)\b", norm):
        return False
    referenced_act = r"(?:act\s+\d{4}|\d{4}\s+act)"
    if re.search(r"\bshall\b.{0,220}\bhave\s+effect\b.{0,220}\bfor\s+the\s+purpose\s+of\b", norm):
        return True
    if _HAS_EFFECT_FOR_PURPOSE_RE.search(norm):
        return True
    if re.search(rf"\b{referenced_act}\b.{{0,220}}\bshall\s+have\s+effect\b", norm):
        return True
    if re.search(
        rf"\b(?:part|sections?|section)\b.{{0,160}}\b{referenced_act}\b.{{0,220}}\bshall\s+apply\b",
        norm,
    ):
        return True
    if re.search(r"\bshall\s+apply\s+as\s+if\b", norm):
        return True
    if re.search(r"\bshall\s+apply\b.{0,220}\bas\s+if\b", norm):
        return True
    if re.search(r"\bshall\s+continue\s+to\s+apply\b", norm):
        return True
    if re.search(r"\bshall\s+apply\b.{0,260}\bas\s+it\s+applies?\b", norm):
        return True
    return bool(
        re.search(r"\bcompensation\b", norm)
        and re.search(r"\bdetermined\b", norm)
        and re.search(r"\bunder\s+(?:part|section|sections?)\b", norm)
        and re.search(rf"\b{referenced_act}\b", norm)
    )


def _looks_like_application_by_reference_deixis_source(text: str) -> bool:
    """True when *text* is an ``applied by … (as inserted)`` deixis effect (N4).

    This is the narrow N4 frontier shape: an application-by-reference effect whose
    *applying* provision is identified deictically — e.g. the effect type
    ``applied by SSI 2005/467 reg. 33(2) (as inserted)``. It is a strict subset of
    ``_looks_like_application_by_reference_effect_source``'s family: the surface
    both APPLIES the affected provision by reference AND carries an ``(as
    inserted)`` (or ``as inserted``) deixis on the applying provision. The M6
    deixis-in-application claim binds against this shape; resolving the deixis
    requires an amendment program in the third (applying) instrument.
    """
    norm = _normalize_effect_text(text)
    if not norm:
        return False
    if "as inserted" not in norm:
        return False
    # The application surface: an "applied by <instrument> <provision>" feed verb
    # phrase, or a prose "applies/shall apply ... by/under ..." application clause.
    applies = bool(
        re.match(r"^applied\s+by\b", norm)
        or re.search(r"\bappl(?:ies|y|ied)\b", norm)
    )
    if not applies:
        return False
    # The deixis must qualify a referenced provision, not merely appear loose:
    # "<unit ref> (as inserted)" or "<unit ref> as inserted".
    return bool(
        re.search(
            r"(?:reg(?:ulation)?\.?|para(?:graph)?\.?|sub-?paragraph|section|"
            r"subsection|article|rule|art\.?|s\.|ss\.)\s*"
            r"[0-9A-Za-z]+(?:\([0-9A-Za-z]+\))*\s*"
            r"(?:\(\s*as\s+inserted[^)]*\)|as\s+inserted\b)",
            norm,
        )
    )


def _looks_like_non_textual_application_modification_source(text: str) -> bool:
    """True when *text* is a non-textual application/modification overlay (M5).

    The OPC Drafting Guidance Part 6.9 family LawVM already *names* via
    ``_is_uk_non_textual_modification_effect_type`` /
    ``uk_non_textual_modification_out_of_scope``: an instrument APPLIES, MODIFIES,
    EXCLUDES, DISAPPLIES or RESTRICTS a provision for a scope/context/window
    WITHOUT editing its printed text — e.g. the effect types ``modified``,
    ``modified (temp.)``, ``excluded (temp.)``, ``restricted``, ``applied``,
    ``applied (with modifications)`` (witnesses: ``ukpga/2006/46`` s. 1297 ←
    ``uksi/2007/1093`` art. 10 ``modified``; ss. 182-186 ← ``uksi/2008/432``
    ``modified (temp.)``; s. 232 ← ``uksi/2008/432`` ``excluded (temp.)``; s. 754
    ← ``uksi/2008/346`` ``restricted``).

    This is the narrow *source-snippet* recognizer the application-overlay
    RESOLUTION claim (M5) binds against, kept consistent with that classified
    family. It accepts both the bare effect-type head (``modified (temp.)``) and a
    prose application/modification clause (``... is modified by SI ... in relation
    to ...``). It does NOT decide the scope/window the overlay reads onto — that is
    the owned claim — it only confirms the source genuinely names a non-textual
    application/modification, and it REJECTS textual-amendment verbs (insert /
    substitute / omit / repeal / renumber) so the claim can never re-skin a real
    text mutation as an overlay.
    """
    norm = _normalize_effect_text(text)
    if not norm:
        return False
    # Strip an M6 "(as inserted)" / "as inserted" deixis before the textual-
    # amendment-verb guard: that "inserted" denotes an inserted *applying*
    # provision (the N4 deixis M5 reuses M6 to resolve), NOT a textual amendment
    # of the affected text, so it must not disqualify the overlay.
    guard_norm = re.sub(r"\(\s*as\s+inserted[^)]*\)|\bas\s+inserted\b", " ", norm)
    # A textual-amendment verb anywhere disqualifies: the overlay is non-textual.
    if re.search(r"\b(?:insert|substitut|omit|repeal|renumber)\w*\b", guard_norm):
        return False
    # The bare effect-type head form: the leading verb is a recognized non-textual
    # modification verb (reuse the existing classifier so the two stay in lockstep).
    if _is_uk_non_textual_modification_effect_type(norm):
        return True
    # A prose application/modification clause: a recognized overlay verb in its
    # passive/active surface qualified by a scope/relation/window connective.
    overlay = re.search(
        r"\b(?:is|are|be|shall\s+be|to\s+be|has|have|having)\s+"
        r"(?:applied|modified|excluded|disapplied|restricted)\b",
        norm,
    ) or re.search(
        r"\b(?:applies|apply|modifies|modify|excludes|exclude|disapplies|"
        r"disapply|restricts|restrict)\b",
        norm,
    )
    if not overlay:
        return False
    return bool(
        re.search(
            r"\b(?:in\s+relation\s+to|for\s+the\s+purposes?\s+of|in\s+its\s+"
            r"application|as\s+(?:it\s+)?appl(?:y|ies)|with\s+modifications?|"
            r"by\s+(?:virtue\s+of|reason\s+of)|in\s+respect\s+of|"
            r"as\s+if|until|during|while|for\s+(?:so\s+long|the\s+period)|temp)\b",
            norm,
        )
    )


def _looks_like_conditional_temporal_repeal_source(text: str) -> bool:
    norm = " ".join((text or "").split()).strip().lower()
    if not norm:
        return False
    return bool(
        re.search(r"\b(?:is|are|be)\s+repealed\b", norm)
        and re.search(r"\b(?:at|before|after)\s+the\s+end\s+of\s+\d{4}\b", norm)
        and re.search(r"\bif\b.+\bnot\s+been\s+brought\s+into\s+force\b", norm)
    )


def _looks_like_range_to_container_source(text: str) -> bool:
    """True when *text* substitutes a RANGE of sibling units into a container.

    The range-to-container frontier shape: an amendment whose target is a range
    of sibling provisions ("sections 3 to 7", "for sections 12 to 14 substitute",
    "paragraphs (a) to (d)") whose endpoints must be resolved against a container
    whose member set is itself uncertain. This is the surface the existing
    ``source_adjudication`` classifications ``range_to_container_target_unsupported``
    / ``range_to_container_target_absent`` recognize structurally (a
    ``substituted for sections X-Y`` effect type over a part/chapter container);
    this predicate is the narrow *source-snippet* recognizer the range-to-container
    RESOLUTION claim binds against, kept consistent with that family. It does NOT
    decide which concrete members the range denotes — that is the owned claim — it
    only confirms the source genuinely names a sibling RANGE to be resolved against
    a container, rejecting single-unit and free-form surfaces.
    """
    norm = " ".join((text or "").split()).strip().lower()
    if not norm:
        return False
    # A "for <units> A to/- B" range over a recognized sibling unit kind, paired
    # with a substitution/replacement verb. The endpoints may be numeric labels
    # ("12 to 14"), bracketed labels ("(a) to (d)"), or suffixed ("3 to 7a").
    range_re = re.compile(
        r"\bfor\s+(?:sections?|subsections?|paragraphs?|sub-?paragraphs?|"
        r"articles?|regulations?|rules?|chapters?)\s+"
        r"\(?[0-9a-z]+\)?\s*(?:to|[-–—])\s*\(?[0-9a-z]+\)?\b"
    )
    if not range_re.search(norm):
        return False
    return bool(re.search(r"\bsubstitut|\breplace[ds]?\b", norm))


def _looks_like_definition_child_and_tail_substitution(text: str) -> bool:
    norm = " ".join((text or "").split()).strip().lower()
    if not norm:
        return False
    return bool(
        re.search(
            r"\bfor\s+paragraph\s+\([0-9a-z]+\)\s+of\s+the\s+definition\s+of\b",
            norm,
        )
        and re.search(r"\band\s+the\s+[“\"'‘]?(?:or|and)[”\"'’]?\s+at\s+the\s+end\s+of\s+that\s+paragraph\b", norm)
        and re.search(r"\bsubstitute\b", norm)
    )


# Compiled at module scope per §1.11.
# Site #1 (census): greedy unbounded .+ between two anchors + second pattern
# with .+ between short anchors — ReDoS shape.  Bound to .{0,400}? (lazy).
# Fast-guard: "to the end" is required by the first pattern's terminal anchor;
# the second variant requires "substitute".  _normalize_effect_text lowercases.
_CARRIED_TAIL_FROM_TO_END_RE = compile_classifier_regex(
    r"\bfor\s+the\s+words\s+from\b.{0,400}?\bto\s+the\s+end\b",
    classifier_id="uk_legislation.source_adjudication.carried_tail_from_to_end_re",
    enable_prefilter=True
)
# The second alternative (no em-dash) needs two label-like tokens at the start
# of the replacement payload.  Keep this anchored: otherwise scalar quoted text
# such as "conditions A to D are met" looks like child labels.
_CARRIED_TAIL_LABEL_LABEL_RE = re.compile(
    r"^\s*(?:[a-z]|[ivxlcdm]+)\s+\w.{0,400}?\b(?:[ivxlcdm]+)\s+\w"
)
# Top-level roman payloads such as `substitute - i ... ii ...` need a child
# carrier claim when the source names only the parent tail range.
_CARRIED_TAIL_TOP_LEVEL_ROMAN_PAYLOAD_RE = re.compile(
    r"\bsubstitute[d]?\s*(?:[“\"'‘]\s*)?(?:—|--|\s-\s)?\s*"
    r"i\s+\w.{0,400}?\bii\s+\w",
    flags=re.I | re.S,
)


def _looks_like_source_carried_structured_tail_substitution(text: str) -> bool:
    norm = _normalize_effect_text(text)
    if not norm:
        return False
    # Fast-guard: "to the end" is the literal terminal anchor.
    if "to the end" not in norm:
        return False
    if not _CARRIED_TAIL_FROM_TO_END_RE.search(norm):
        return False
    if "substitute" not in norm:
        return False
    substitute_match = re.search(r"\bsubstitute[d]?\b", norm)
    if substitute_match is None:
        return False
    replacement_tail = norm[substitute_match.end() :]
    if "—" in replacement_tail or "--" in replacement_tail or " - " in replacement_tail:
        return bool(
            re.search(
                r"(?:—|--|\s-\s)\s*(?:\(?[a-z0-9]+\)?|[ivxlcdm]+)\s+\w",
                replacement_tail,
            )
        )
    return bool(_CARRIED_TAIL_LABEL_LABEL_RE.search(replacement_tail))


def _looks_like_top_level_roman_structured_tail_substitution(text: str) -> bool:
    norm = _normalize_effect_text(text)
    if not norm:
        return False
    if "to the end" not in norm:
        return False
    if "substitute" not in norm:
        return False
    return bool(_CARRIED_TAIL_TOP_LEVEL_ROMAN_PAYLOAD_RE.search(norm))


def _looks_like_words_treated_as_substituted_context(text: str) -> bool:
    norm = _normalize_effect_text(text)
    if not norm:
        return False
    return bool(
        _WORDS_TREATED_AS_SUBSTITUTED_CONTEXT_RE.search(norm)
        and _SOURCE_REWRITE_ACTION_RE.search(norm)
    )


def _looks_like_relative_other_place_occurrence(text: str) -> bool:
    norm = _normalize_effect_text(text)
    if not norm:
        return False
    if "each other place" not in norm:
        return False
    return bool(
        re.search(
            r"\beach\s+other\s+place\b"
            r"(?:(?:where|in\s+which)\s+(?:it|they|those\s+words?)\s+)?"
            r"(?:(?:occurs?|occurring|appears?)\b)?",
            norm,
        )
    )


_SCOPED_OCCURRENCE_TEXT_PATCH_WITH_EXCLUSIONS_RE = compile_classifier_regex(
    r"\beach\s+(?:place|occurrence)\s+except\b.{0,240}"
    r"\b(?:insert|substitute|omit)\b",
    classifier_id="uk_legislation.source_adjudication.scoped_occurrence_text_patch_with_exclusions_re",
    enable_prefilter=True
)


def _looks_like_scoped_occurrence_text_patch_with_exclusions(text: str) -> bool:
    norm = _normalize_effect_text(text)
    if not norm or "except" not in norm:
        return False
    if "each place" not in norm and "each occurrence" not in norm:
        return False
    if not any(action in norm for action in ("insert", "substitute", "omit")):
        return False
    return bool(_SCOPED_OCCURRENCE_TEXT_PATCH_WITH_EXCLUSIONS_RE.search(norm))


def _looks_like_scoped_occurrence_program_exclusion(text: str) -> bool:
    norm = _normalize_effect_text(text)
    if not _looks_like_scoped_occurrence_text_patch_with_exclusions(norm):
        return False
    return (
        "except as otherwise provided by" in norm
        or "including in the heading" in norm
        or "provisions inserted by amendments made by this act" in norm
    )


# Compiled at module scope per §1.11.  Bounded quantifiers prevent
# catastrophic backtracking from the three unanchored .+ quantifiers that
# previously cost ~1.18 s/call (104.74 s total on ukpga/1970/9, 51.4 % of
# wall time — cProfile witness 2026-05-29, .tmp/uk_sensor_profile_1970_9.md).
# .{0,500} bounds the per-segment scan depth while .+ allowed O(N^3) backtracking.
# chr() calls keep ASCII double-quote, left curly quote, right curly quote explicit.
_REFERENT_QUALIFIED_SUBSTITUTION_RE = compile_classifier_regex(
    r"\bfor\b.{0,500}["
    + chr(0x22) + chr(0x201C) + chr(0x201D)
    + r"].{0,500}["
    + chr(0x22) + chr(0x201C) + chr(0x201D)
    + r"].{0,500}"
    r"\bwhere\s+(?:it|they|he|him|his|those\s+words?)\s+refers?\s+to\b",
    classifier_id="uk_legislation.source_adjudication.referent_qualified_substitution_re",
    enable_prefilter=False,
)


def _looks_like_referent_qualified_text_substitution(text: str) -> bool:
    norm = _normalize_effect_text(text)
    if not norm:
        return False
    # Fast substring guards: eliminate the regex path for the vast majority of
    # inputs that cannot match.  _normalize_effect_text already lowercases, so
    # plain-string membership tests are correct.
    if 'where' not in norm:
        return False
    if 'refer' not in norm:
        return False
    if 'substitute' not in norm:
        return False
    return bool(_REFERENT_QUALIFIED_SUBSTITUTION_RE.search(norm))


_MULTI_SUBUNIT_REFERENCE_RE = compile_classifier_regex(
    r"\b(?:subsections?|paragraphs?|sub-?paragraphs?)\b",
    classifier_id="uk_source_adjudication.multi_subunit_reference",
)
_MULTI_SUBUNIT_WHERE_RE = compile_classifier_regex(
    r"\bwhere\s+(?:it|they|those words?)\s+"
    r"(?:occurs?|appear)s?\s+in\s+"
    r"(?:subsections?|paragraphs?|sub-?paragraphs?)\b",
    classifier_id="uk_source_adjudication.multi_subunit_where_rewrite",
)
_FOR_QUOTED_TEXT_IN_RE = compile_classifier_regex(
    r"\bfor\s+[\"“][^\"”]{1,240}[\"”]\s+in\s+"
    r"(?:subsections?|paragraphs?|sub-?paragraphs?)\s+",
    classifier_id="uk_source_adjudication.for_quoted_text_in_subunit",
)
_MULTI_SUBUNIT_PAIR_RE = compile_classifier_regex(
    r"(?:subsections?|paragraphs?|sub-?paragraphs?)\s+"
    r"\([^)]{1,40}\),?\s+(?:and|or)\s+\([^)]{1,40}\)",
    classifier_id="uk_source_adjudication.multi_subunit_pair",
)
_SUBSTITUTE_QUOTED_TEXT_RE = compile_classifier_regex(
    r"\bsubstitute\s+[\"“][^\"”]{1,240}[\"”]",
    classifier_id="uk_source_adjudication.substitute_quoted_text",
)


def _looks_like_source_carried_multi_subunit_text_rewrite(text: str) -> bool:
    norm = _normalize_effect_text(text)
    if not norm:
        return False
    if "substitute" not in norm and "repeal" not in norm and "omit" not in norm:
        return False
    if not _MULTI_SUBUNIT_REFERENCE_RE.search(norm):
        return False
    if _MULTI_SUBUNIT_WHERE_RE.search(norm):
        return True
    for_match = _FOR_QUOTED_TEXT_IN_RE.search(norm)
    if not for_match:
        return False
    pair_match = _MULTI_SUBUNIT_PAIR_RE.search(norm, for_match.start())
    if not pair_match:
        return False
    substitute_match = _SUBSTITUTE_QUOTED_TEXT_RE.search(norm, pair_match.end())
    return bool(substitute_match and substitute_match.start() - pair_match.end() <= 240)


def _strip_serialized_root_prefix(target_path: str) -> str:
    """Drop a serialized ``@<root> `` compartment prefix from an address string.

    ``str(LegalAddress)`` renders a non-body compartment address as
    ``@supplements schedule:7/paragraph:36`` (§5.3 / §7 delta #6). The kind/depth
    parsers below split on ``/`` then ``:`` and would otherwise read the first
    element's kind as ``@supplements schedule``; peeling the prefix keeps the kind
    set (``schedule``) exactly as it was pre-compartment-root.
    """

    text = str(target_path or "")
    if text.startswith("@"):
        _prefix, sep, remainder = text[1:].partition(" ")
        if sep:
            return remainder
    return text


def _target_depth(target_path: str) -> int:
    text = _strip_serialized_root_prefix(target_path)
    return sum(1 for part in text.split("/") if ":" in part)


def _target_kinds(target_path: str) -> tuple[str, ...]:
    text = _strip_serialized_root_prefix(target_path)
    return tuple(part.split(":", 1)[0].lower() for part in text.split("/") if ":" in part)


def _required_instruction_depth(text: str) -> int:
    norm = _normalize_effect_text(text)
    if _REQUIRED_SUBPARAGRAPH_DEPTH_RE.match(norm):
        return 3
    if _REQUIRED_PARAGRAPH_DEPTH_RE.match(norm):
        return 3
    if _REQUIRED_SUBSECTION_DEPTH_RE.match(norm):
        return 2
    if _REQUIRED_SECTION_DEPTH_RE.match(norm):
        return 1
    return 0


def _target_satisfies_instruction_depth(target_path: str, *, required_depth: int, text: str) -> bool:
    if _target_depth(target_path) >= required_depth:
        return True
    norm = _normalize_effect_text(text)
    kinds = _target_kinds(target_path)
    if re.match(r"^(?:[0-9a-z]+\s+)?(?:in|for)\s+paragraphs?\b", norm):
        return "schedule" in kinds and "paragraph" in kinds and "section" not in kinds
    return False


def classify_uk_effect_source_pathology(
    *,
    extracted_tag: str | None,
    extracted_text: str,
    op_actions: Iterable[str] = (),
    payload_kinds: Iterable[str] = (),
    payload_texts: Iterable[str] = (),
    target_paths: Iterable[str] = (),
    lowering_rule_ids: Iterable[str] = (),
    effect_type: str = "",
    is_structural: bool = True,
) -> str:
    """Classify deterministic UK source-pathology facts for one inspected effect row."""
    norm_text = _normalize_effect_text(extracted_text)
    norm_effect_type = _normalize_effect_text(effect_type)
    actions = list(op_actions)
    kinds = [kind for kind in payload_kinds if kind]
    payload_norms: list[str] | None = None

    def _payload_norms() -> list[str]:
        nonlocal payload_norms
        if payload_norms is None:
            payload_norms = []
            for text in payload_texts:
                payload_norm = _normalize_effect_text(text)
                if payload_norm:
                    payload_norms.append(payload_norm)
        return payload_norms

    targets = [path for path in target_paths if path]
    lowering_rules = {str(rule_id or "") for rule_id in lowering_rule_ids}

    if norm_effect_type.startswith("applied by "):
        return "application_by_reference_effect_out_of_scope"

    if {
        "uk_effect_source_parent_substitution_range_payload_lowered",
        "uk_effect_source_parent_at_end_added_payload_lowered",
        "uk_effect_after_paragraph_insert_labelled_series_lowered",
        "uk_effect_after_paragraph_insert_single_label_lowered",
    } & lowering_rules:
        return ""
    if not norm_text and not actions and not is_structural:
        return "nonstructural_root_gap"
    if not norm_text and not actions:
        return "missing_extracted_source"
    if norm_text and _looks_like_non_substantive_shell(extracted_text):
        return "non_substantive_shell_payload"
    if norm_text and not actions and not is_structural:
        return "nonstructural_root_gap"
    if norm_text and not actions:
        if "uk_effect_crossheading_replace_rejected" in lowering_rules:
            if _looks_like_table_crossheading_target(norm_text, target_paths=targets):
                return "table_crossheading_target_unsupported"
            return "crossheading_target_unsupported"
        if "uk_effect_heading_only_ref_rejected" in lowering_rules:
            return "heading_facet_target_unsupported"
        if "uk_effect_table_entry_instruction_rejected" in lowering_rules:
            return "table_entry_target_unsupported"
        if "uk_effect_table_entry_row_insert" in lowering_rules:
            return "table_entry_target_unsupported"
        if "uk_effect_table_entry_row_replace" in lowering_rules:
            return "table_entry_target_unsupported"
        if "uk_effect_amendment_program_inserted_parent_structural_insert_rejected" in lowering_rules:
            return "amendment_text_target_unsupported"
        if "uk_effect_broad_schedule_flat_payload_rejected" in lowering_rules:
            return "broad_schedule_flat_payload_unsupported"
        if "uk_effect_empty_type_as_if_words_omitted_rejected" in lowering_rules:
            return "temporary_as_if_word_omission_unsupported"
        if "uk_effect_whole_act_word_level_text_patch_rejected" in lowering_rules:
            return "whole_act_word_level_text_patch_unsupported"
        if "uk_effect_commencement_source_rejected" in lowering_rules:
            return "commencement_effect_out_of_scope"
        if _looks_like_conditional_temporal_repeal_source(norm_text):
            return "conditional_temporal_repeal_unsupported"
        if _looks_like_definition_child_and_tail_substitution(norm_text):
            return "definition_child_and_tail_substitution_unsupported"
        if _looks_like_nested_definition_child_structural_substitution_instruction(norm_text):
            return "nested_definition_child_structural_substitution_unsupported"
        if "uk_effect_definition_child_structural_insert_rejected" in lowering_rules:
            return "definition_child_structural_insert_unsupported"
        if _looks_like_definition_child_structural_insert_instruction(norm_text):
            return "definition_child_structural_insert_unsupported"
        if _looks_like_definition_anchor_tail_insert_instruction(norm_text):
            return "definition_anchor_tail_insert_unsupported"
        if _looks_like_relative_other_place_occurrence(norm_text):
            return "relative_other_place_occurrence_unsupported"
        if _looks_like_referent_qualified_text_substitution(norm_text):
            return "referent_qualified_text_substitution_unsupported"
        if _looks_like_sentence_scoped_repeated_insert_instruction(norm_text):
            return "sentence_scoped_repeated_insert_unsupported"
        if _looks_like_scoped_occurrence_program_exclusion(norm_text):
            return "scoped_occurrence_program_exclusion_unsupported"
        if _looks_like_scoped_occurrence_text_patch_with_exclusions(norm_text):
            return "scoped_occurrence_text_patch_with_exclusions_unsupported"
        if _looks_like_savings_qualified_text_omission(norm_text):
            return "savings_qualified_text_omission_unsupported"
        if "uk_effect_application_modification_payload_rejected" in lowering_rules:
            return "application_modification_payload_out_of_scope"
        if "uk_effect_application_modification_table_rejected" in lowering_rules:
            return "application_modification_payload_out_of_scope"
        if "uk_effect_schedule_note_target_rejected" in lowering_rules:
            return "schedule_note_target_unsupported"
        if _looks_like_schedule_note_source_instruction(norm_text, target_paths=targets):
            return "schedule_note_target_unsupported"
        targets_norm = " ".join(targets).lower()
        if re.search(r"(?:^|[:/ -])cross[-_ ]?heading\b", targets_norm):
            if _looks_like_table_crossheading_target(norm_text, target_paths=targets):
                return "table_crossheading_target_unsupported"
            return "crossheading_target_unsupported"
        if re.search(r"(?:^|[:/ -])(?:heading|title|sidenote)\b", targets_norm):
            return "heading_facet_target_unsupported"
        if re.search(r"\bfor (?:the )?inserted text\b", norm_text):
            return "amendment_text_target_unsupported"
        if (
            "uk_effect_schedule_terminology_table_word_substitution_unresolved"
            in lowering_rules
            or "uk_effect_corresponding_table_entry_word_substitution_unresolved"
            in lowering_rules
        ):
            return "table_entry_target_unsupported"
        if _looks_like_table_surface_instruction(norm_text, target_paths=targets):
            return "table_entry_target_unsupported"
        if _looks_like_table_entry_instruction(norm_text, target_paths=targets):
            return "table_entry_target_unsupported"
        if _looks_like_schedule_list_entry_instruction(norm_text):
            return "schedule_list_entry_target_unsupported"
        if _looks_like_amendment_program_inserted_parent_instruction(
            norm_text
        ) or _looks_like_amendment_program_inserted_anchor_instruction(
            norm_text
        ) or _looks_like_amendment_program_set_out_instruction(norm_text):
            return "amendment_text_target_unsupported"
        if _looks_like_structural_sibling_insert_instruction(norm_text):
            return "structural_sibling_insert_unsupported"
        if _looks_like_appropriate_place_definition_entry_insert_instruction(norm_text):
            return "appropriate_place_definition_entry_insert_unsupported"
        if _looks_like_appropriate_place_index_entry_insert_instruction(norm_text):
            return "appropriate_place_index_entry_insert_unsupported"
        if _looks_like_appropriate_place_insert_instruction(norm_text):
            return "appropriate_place_insert_unsupported"
        if _looks_like_repeal_schedule_table_source(
            extracted_tag=extracted_tag,
            effect_type=effect_type,
            text=extracted_text,
        ):
            return "repeal_schedule_table_source_unsupported"
        if re.search(
            r"\b(?:shall\s+have\s+effect\s+(?:as\s+if|subject\s+to)|shall\s+be\s+read\s+as\s+if)\b",
            norm_text,
        ):
            return "as_if_application_modification_unsupported"
        if _looks_like_application_by_reference_effect_source(norm_text):
            return "application_by_reference_effect_out_of_scope"
        if _looks_like_commencement_effect_source(norm_text):
            return "commencement_effect_out_of_scope"
        if (
            (extracted_tag or "").lower() in {"p1", "article", "rule"}
            and _looks_like_definition_article_source_without_action(norm_text)
        ):
            return "definition_article_source_without_action"
        if (
            (extracted_tag or "") == "BlockAmendment"
            and (
                not norm_effect_type
                or norm_effect_type.startswith(("word ", "words "))
            )
            and (
                "uk_effect_lowering_no_supported_action_rejected" in lowering_rules
                or
                norm_text.startswith(";")
                or re.match(r"^(?:[a-z]+|\([a-z0-9]+\))\s+(?:or|and|in|to|then)\b", norm_text)
                or (re.search(r"[—-]", norm_text) and re.search(r"\b[a-z]\s+(?:after|with|and|or|if)\b", norm_text))
                or (
                    re.match(r"^\(?[0-9]+[a-z]?\)?\s+\w", norm_text)
                    and not re.match(
                        r"^\(?[0-9]+[a-z]?\)?\s+"
                        r"(?:in|for|after|before|at|omit|insert|substitute|repeal|renumber)\b",
                        norm_text,
                    )
                )
            )
        ):
            return "payload_fragment_without_action_formula"
        if _looks_like_source_carried_multi_subunit_text_rewrite(norm_text):
            return "source_carried_multi_subunit_text_rewrite_unsupported"
        if re.search(
            r"\b(?:word|words)\s+following\s+(?:paragraph|sub-paragraph|subsection)\s+\([^)]+\)\s+"
            r"(?:is|are)\s+(?:omitted|repealed)",
            norm_text,
        ) or re.search(
            r"\b(?:omit|repeal)\s+the\s+words\s+(?:following|after)\s+"
            r"(?:paragraph|sub-paragraph|subsection)\s+\([^)]+\)",
            norm_text,
        ) or re.search(
            r"\bfor\s+the\s+words\s+after\s+(?:paragraph|sub-paragraph|subsection)\s+\([^)]+\)\s+substitute\b",
            norm_text,
        ):
            return "source_carried_child_tail_text_rewrite_unsupported"
        if _looks_like_instruction_text(norm_text):
            return "unhandled_instruction_text"
        if _looks_like_reference_only_source(extracted_text):
            return "reference_only_source_fragment"
        if norm_effect_type.startswith("word ") or norm_effect_type.startswith("words "):
            return "fragment_context_missing"
        return ""

    if norm_text and any(payload == norm_text for payload in _payload_norms()):
        if (extracted_tag or "") in {"Schedule", "BlockAmendment"} and len(norm_text) >= 200:
            return "broad_source_reused_as_payload"
        if _looks_like_instruction_text(norm_text):
            return "instruction_text_reused_as_payload"

    if (
        norm_text
        and (extracted_tag or "") == "Schedule"
        and len(norm_text) >= 200
        and "repeal" in actions
        and "schedule" in kinds
    ):
        return "broad_source_reused_as_payload"

    if norm_text and targets:
        if _looks_like_words_treated_as_substituted_context(extracted_text):
            return "as_if_application_modification_unsupported"
        if (
            "text_replace" in actions
            and _looks_like_source_carried_structured_tail_substitution(extracted_text)
        ):
            if "uk_effect_anchor_to_end_block_substitution_text_patch" in lowering_rules:
                return ""
            return "source_carried_structured_tail_substitution_unsupported"
        if "uk_effect_source_carried_definition_child_text_omission_text_patch" in lowering_rules:
            return ""
        if (
            norm_effect_type.startswith("substituted for ")
            and "-" in norm_effect_type
            and re.search(r"\bfor sections?\b", norm_text)
            and re.search(r"\bsubstitute\b", norm_text)
            and any("part:" in path.lower() and "chapter:" in path.lower() for path in targets)
        ):
            return "range_to_container_target_unsupported"

        required_depth = _required_instruction_depth(norm_text)
        if required_depth > 0:
            if not any(
                _target_satisfies_instruction_depth(
                    path,
                    required_depth=required_depth,
                    text=norm_text,
                )
                for path in targets
            ):
                return "misselected_target_context"

    return ""


def is_core_uk_effect_source_candidate(pathology_class: str) -> bool:
    """Return True when an inspected UK effect row is not already a typed source pathology."""
    return pathology_class not in UK_EFFECT_SOURCE_PATHOLOGY_CLASSES


def _looks_like_source_carried_structured_text_patch_payload(text: str) -> bool:
    """Return True for payload-only fragments that visibly carry child structure.

    The parent source instruction may supply the quoted anchor, but the payload
    itself already proves that lowering as a flat text patch would lose
    structure.  This is only a manual-frontier classifier, not authorization to
    replay the fragment.
    """
    norm = " ".join(str(text or "").lower().split())
    if not norm or re.search(r"\bthen\b", norm):
        return False
    return bool(
        re.search(r"[—-]\s*(?:\(?[a-z0-9]+\)?|[ivxlcdm]+)\s+\w", norm)
        or re.match(r"^(?:[ivxlcdm]+|[a-z])\s+where\b", norm)
        or re.match(r"^;\s*(?:or|and)\s+(?:\(?[a-z0-9]+\)?\s+)", norm)
    )


def _looks_like_effect_metadata_carried_text_patch_fragment(
    *,
    effect_type: str,
    text: str,
) -> bool:
    """Return True when feed metadata carries action but source text is an object fragment.

    This is a frontier classifier only. It identifies rows where deterministic
    UK lowering could combine official effect metadata with a source-carried
    quoted/object fragment, without authorizing replay from the fragment alone.
    """
    norm_effect_type = _normalize_effect_text(effect_type)
    if not norm_effect_type.startswith(("word ", "words ")):
        return False
    if not re.search(
        r"\b(?:insert|insertion|omit|omitted|repeal|repealed|substitut)",
        norm_effect_type,
    ):
        return False

    norm = _normalize_effect_text(text)
    if not norm:
        return False
    if re.search(
        r"\b(?:insert|inserted|substitute|substituted|omit|omitted|repeal|repealed)\b",
        norm,
    ):
        return False
    return bool(
        re.search(r"[\"“][^\"”]{1,240}[\"”]", norm)
        or re.search(r"\bthe\s+words?\b", norm)
        or re.search(r"\bthe\s+definition\s+of\b", norm)
    )


def _looks_like_definition_target_without_inserted_payload(
    *,
    effect_type: str,
    text: str,
) -> bool:
    norm_effect_type = _normalize_effect_text(effect_type)
    if "insert" not in norm_effect_type:
        return False
    norm = _normalize_effect_text(text)
    if not re.search(r"\bthe\s+definition\s+of\s+[\"“][^\"”]{1,160}[\"”]", norm):
        return False
    if re.search(r"\b(?:means|has\s+the\s+meaning|includes)\b", norm):
        return False
    return bool(re.search(r"\bin\s+section\s*\(?[0-9A-Za-z]+", norm))


def _looks_like_sentence_scoped_repeated_insert_instruction(text: str) -> bool:
    """Return True for source rows needing sentence-boundary insertion lowering.

    This is a deterministic compiler frontier, not replay authorization. The
    source proves the affected sentence set, but UK replay does not yet have a
    typed selector for inserting before each selected sentence terminator.
    """
    norm = _normalize_effect_text(text)
    if "insert" not in norm or "sentence" not in norm:
        return False
    return bool(
        re.search(
            r"\bat\s+the\s+end\s+of\s+each\s+of\s+the\s+final\s+two\s+sentences?\s+insert\b",
            norm,
        )
    )


def _uk_manual_frontier_classification(
    table: dict[str, _ManualFrontierClassification],
    source_pathology: str,
) -> dict[str, str] | None:
    classification = table.get(source_pathology)
    if classification is None:
        return None
    return {
        "manual_frontier_status": classification.manual_frontier_status.value,
        "rule_id": classification.rule_id,
        "reason": classification.reason,
    }


def _has_repeal_table_feed_source_target_gap(
    lowering_rows: tuple[dict[str, Any], ...],
) -> bool:
    has_source_owned_structural_row = False
    has_unmatched_feed_target = False
    for row in lowering_rows:
        rule_id = str(row.get("rule_id") or "")
        if (
            rule_id == "uk_effect_repeal_table_structural_repeal"
            and not is_blocking_compile_record(CompileRecord.from_mapping(row))
            and str(row.get("extent_cell") or "").strip()
            and str(row.get("row_text") or "").strip()
            and str(row.get("target_ref") or "").strip()
        ):
            has_source_owned_structural_row = True
            continue
        if (
            rule_id
            in {
                "uk_effect_repeal_table_quoted_words_text_repeal_unresolved",
                "uk_effect_repeal_table_structural_repeal_unresolved",
            }
            and is_blocking_compile_record(CompileRecord.from_mapping(row))
            and str(row.get("reason_code") or "")
            == "no_unique_matching_repeal_table_row"
            and str(row.get("target_ref") or "").strip()
            and not str(row.get("extent_cell") or "").strip()
            and not str(row.get("row_text") or "").strip()
        ):
            has_unmatched_feed_target = True
    return has_source_owned_structural_row and has_unmatched_feed_target


def _has_deictic_amendment_program_inserted_anchor(
    lowering_rows: tuple[dict[str, Any], ...],
) -> bool:
    for row in lowering_rows:
        if (
            str(row.get("rule_id") or "")
            == "uk_effect_amendment_program_inserted_anchor_structural_insert_rejected"
            and is_blocking_compile_record(CompileRecord.from_mapping(row))
            and str(row.get("source_inserted_by") or "").strip().lower()
            == "as inserted"
        ):
            return True
    return False


def _has_effect_metadata_schedule_paragraph_range_to_part_renumber(
    lowering_rows: tuple[dict[str, Any], ...],
) -> bool:
    for row in lowering_rows:
        if (
            str(row.get("rule_id") or "")
            != "uk_effect_metadata_unsupported_renumber_rejected"
            or not is_blocking_compile_record(CompileRecord.from_mapping(row))
            or str(row.get("reason_code") or "")
            != "explicit_effect_metadata_unsupported_renumber_shape"
        ):
            continue
        source_target = str(row.get("source_target") or "").strip().lower()
        destination = str(row.get("destination") or "").strip().lower()
        source_match = re.fullmatch(
            r"schedule:(?P<schedule>[^/]+)/paragraph:[^/]+-[^/]+",
            source_target,
        )
        destination_match = re.fullmatch(
            r"schedule:(?P<schedule>[^/]+)/part:[^/]+",
            destination,
        )
        if (
            source_match is not None
            and destination_match is not None
            and source_match.group("schedule") == destination_match.group("schedule")
        ):
            return True
    return False


def _has_schedule_table_end_rows_missing_table_payload(
    lowering_rows: tuple[dict[str, Any], ...],
) -> bool:
    for row in lowering_rows:
        if (
            str(row.get("rule_id") or "") == "uk_effect_schedule_table_end_rows_lowered"
            and is_blocking_compile_record(CompileRecord.from_mapping(row))
            and str(row.get("reason_code") or "")
            == "explicit_schedule_end_insert_without_table_payload"
        ):
            return True
    return False


def _has_broad_schedule_flat_payload_rejected(
    lowering_rows: tuple[dict[str, Any], ...],
) -> bool:
    return any(
        str(row.get("rule_id") or "") == "uk_effect_broad_schedule_flat_payload_rejected"
        and is_blocking_compile_record(CompileRecord.from_mapping(row))
        and str(row.get("reason_code") or "")
        == "broad_schedule_or_part_replace_payload_undercovered"
        for row in lowering_rows
    )


def _has_effect_metadata_unsupported_renumber(
    lowering_rows: tuple[dict[str, Any], ...],
) -> bool:
    return any(
        str(row.get("rule_id") or "")
        == "uk_effect_metadata_unsupported_renumber_rejected"
        and is_blocking_compile_record(CompileRecord.from_mapping(row))
        and str(row.get("reason_code") or "")
        == "explicit_effect_metadata_unsupported_renumber_shape"
        for row in lowering_rows
    )


def _has_overlap_substitution_arity_unsupported(
    lowering_rows: tuple[dict[str, Any], ...],
) -> bool:
    for row in lowering_rows:
        if (
            str(row.get("rule_id") or "") != "uk_effect_overlap_substitution_unlowered"
            or not is_blocking_compile_record(CompileRecord.from_mapping(row))
            or str(row.get("reason_code") or "") != "overlap_substitution_arity_unsupported"
        ):
            continue
        target_count = row.get("target_candidate_count")
        if isinstance(target_count, int) and not isinstance(target_count, bool):
            if target_count > 1:
                return True
        target_candidates = row.get("unlowered_target_candidates") or row.get(
            "original_target_candidates"
        )
        if isinstance(target_candidates, (tuple, list)) and len(target_candidates) > 1:
            return True
    return False


# Compiled at module scope per §1.11.  Site #3 (census): greedy .+ between
# two anchors inside classify_uk_manual_compile_frontier — bound to .{0,600}?
# (lazy).  Fast-guard: "period specified" is a literal substring of the first
# anchor phrase; "substituted" is required by the terminal anchor.
_PERIOD_SPECIFIED_SUBSTITUTED_RE = compile_classifier_regex(
    r"\bfor the period specified in\b.{0,600}?"
    r"\bthere\s+(?:is|are|shall\s+be)\s+substituted\b",
    classifier_id="uk_legislation.source_adjudication.period_specified_substituted_re",
    enable_prefilter=True
)

# Effect-feed verbs that modify a provision's application/operation, not its text.
# Per OPC Drafting Guidance Part 6.9 a non-textual modification does not change the
# printed text of the modified enactment, so it is correctly outside textual replay
# — a distinct lane from an action verb LawVM simply does not yet support.
_UK_NON_TEXTUAL_MODIFICATION_EFFECT_VERBS = frozenset(
    {"applied", "excluded", "disapplied", "modified", "restricted"}
)


def _is_uk_non_textual_modification_effect_type(effect_type_norm: str) -> bool:
    head = effect_type_norm.split("(", 1)[0].strip()
    first = head.split(maxsplit=1)[0] if head else ""
    return first in _UK_NON_TEXTUAL_MODIFICATION_EFFECT_VERBS


def _has_source_parent_heading_substitution_context(
    lowering_rows: Iterable[dict[str, Any]],
) -> bool:
    for row in lowering_rows:
        if (
            str(row.get("rule_id") or "")
            != "uk_effect_source_payload_without_instruction_context_rejected"
        ):
            continue
        parent_preview = " ".join(
            str(row.get("source_parent_context_preview") or "").lower().split()
        )
        if "heading" not in parent_preview:
            continue
        if "for a reference to " not in parent_preview:
            continue
        if " substitute a reference to " not in parent_preview:
            continue
        return True
    return False


def _has_source_parent_grouped_repeal_context(
    lowering_rows: Iterable[dict[str, Any]],
) -> bool:
    for row in lowering_rows:
        if (
            str(row.get("rule_id") or "")
            != "uk_effect_source_payload_without_instruction_context_rejected"
        ):
            continue
        parent_preview = " ".join(
            str(row.get("source_parent_context_preview") or "").lower().split()
        )
        if "following are repealed" in parent_preview:
            return True
        if (
            "following provisions" in parent_preview
            and "are also repealed" in parent_preview
        ):
            return True
    return False


def _has_source_parent_grouped_substitution_context(
    lowering_rows: Iterable[dict[str, Any]],
) -> bool:
    for row in lowering_rows:
        if (
            str(row.get("rule_id") or "")
            != "uk_effect_source_payload_without_instruction_context_rejected"
        ):
            continue
        parent_preview = " ".join(
            str(row.get("source_parent_context_preview") or "").lower().split()
        )
        if " substitute" not in parent_preview:
            continue
        if "for " not in parent_preview:
            continue
        if (
            "definition of" not in parent_preview
            and "in subsection" not in parent_preview
        ):
            continue
        if "“" not in parent_preview and '"' not in parent_preview:
            continue
        return True
    return False


def classify_uk_manual_compile_frontier(
    *,
    effect_type: str,
    affecting_provisions: str = "",
    source_pathology: str,
    extracted_tag: str,
    extracted_text: str,
    lowering_rejections: Iterable[dict[str, Any]],
    compiled_op_count: int,
    replay_applicable: bool,
    structural_for_replay: bool,
    compare_shape: str = "",
) -> dict[str, str]:
    """Classify whether a UK blocked row belongs in deterministic or manual work.

    This is an evidence/triage surface only. It must not alter lowering,
    replay, candidate gating, or benchmark scoring.
    """
    lowering_rows = tuple(lowering_rejections)
    blocking_rules = {
        str(rejection.get("rule_id") or "")
        for rejection in lowering_rows
        if is_blocking_compile_record(CompileRecord.from_mapping(rejection))
    }
    all_rules = {str(rejection.get("rule_id") or "") for rejection in lowering_rows}
    effect_type_norm = " ".join(str(effect_type or "").lower().split())
    affecting_provisions_norm = " ".join(
        str(affecting_provisions or "").lower().split()
    )
    source_pathology_norm = str(source_pathology or "")
    compare_shape_norm = str(compare_shape or "")
    extracted_tag_norm = str(extracted_tag or "")
    extracted_text_norm = " ".join(str(extracted_text or "").lower().split())

    if (
        compiled_op_count > 0
        and replay_applicable
        and not blocking_rules
        and all_rules & _UK_SOURCE_TYPED_TABLE_LOWERING_RULE_IDS
    ):
        return {
            "manual_frontier_status": UKManualFrontierStatus.DETERMINISTIC_FRONTEND_SUPPORTED.value,
            "rule_id": "uk_manual_frontier_deterministic_supported",
            "reason": (
                "The source-owned table selector and payload lowered to a typed "
                "table operation; unresolved selector/payload cases remain "
                "blocking frontier records rather than being broadened here."
            ),
        }

    if source_pathology_norm in _UK_MANUAL_FRONTIER_OUT_OF_SCOPE_PATHOLOGIES:
        out_of_scope_result = _uk_manual_frontier_classification(
            _UK_MANUAL_FRONTIER_MAIN_SOURCE_PATHOLOGY_RESULTS,
            source_pathology_norm,
        )
        if out_of_scope_result is not None:
            return out_of_scope_result

    if source_pathology_norm == "misselected_target_context" and compare_shape_norm.startswith(
        "text_patch_"
    ):
        misselected_target_result = _uk_manual_frontier_classification(
            _UK_MANUAL_FRONTIER_SOURCE_INSUFFICIENT_PATHOLOGY_RESULTS,
            source_pathology_norm,
        )
        if misselected_target_result is not None:
            return misselected_target_result

    if compare_shape_norm == "text_patch_preimage_absent_from_target_surfaces":
        return {
            "manual_frontier_status": UKManualFrontierStatus.SOURCE_INSUFFICIENT.value,
            "rule_id": "uk_manual_frontier_text_patch_preimage_chain_gap",
            "reason": "The source instruction lowers to a text patch, but the quoted preimage is absent from available enacted/oracle target surfaces; acquire or prove the missing intermediate source chain before replaying or claiming it.",
        }

    if compare_shape_norm == "text_patch_target_absent_from_enacted_source_chain":
        return {
            "manual_frontier_status": UKManualFrontierStatus.SOURCE_INSUFFICIENT.value,
            "rule_id": "uk_manual_frontier_text_patch_target_source_chain_gap",
            "reason": "The source instruction lowers to a text patch against a target absent from the enacted source but present in the current oracle; acquire or prove the amendment-created target chain before replaying or claiming the row in isolation.",
        }

    if compare_shape_norm == "text_patch_replacement_present_without_preimage":
        return {
            "manual_frontier_status": UKManualFrontierStatus.SOURCE_INSUFFICIENT.value,
            "rule_id": "uk_manual_frontier_text_patch_postimage_chain_gap",
            "reason": "The quoted preimage is absent from available target surfaces while the replacement text is already visible; acquire or prove the intermediate amendment chain before treating the current postimage as replay evidence.",
        }

    if compare_shape_norm == "range_to_container_target_absent":
        return {
            "manual_frontier_status": UKManualFrontierStatus.MANUAL_COMPILE_CANDIDATE.value,
            "rule_id": "uk_manual_frontier_range_to_container_candidate",
            "reason": "The source substitutes a section range into a higher-level container whose feed target is absent from the available source surfaces; a manual or deterministic range-to-container migration claim must own the replaced range, new container, and lineage.",
        }

    range_source_pathology_result = _uk_manual_frontier_classification(
        _UK_MANUAL_FRONTIER_RANGE_SOURCE_PATHOLOGY_RESULTS,
        source_pathology_norm,
    )
    if range_source_pathology_result is not None:
        return range_source_pathology_result

    if (
        compiled_op_count > 0
        and not blocking_rules
        and "uk_effect_added_type_source_structuralized" in all_rules
    ):
        return {
            "manual_frontier_status": UKManualFrontierStatus.DETERMINISTIC_FRONTEND_SUPPORTED.value,
            "rule_id": "uk_manual_frontier_deterministic_supported",
            "reason": "The row already lowers to replay operations through a source-verified nonstructural replay family.",
        }

    if (
        compiled_op_count > 0
        and replay_applicable
        and not blocking_rules
        and all_rules & _UK_SOURCE_STRUCTURED_NONSTRUCTURAL_RULE_IDS
    ):
        return {
            "manual_frontier_status": UKManualFrontierStatus.DETERMINISTIC_FRONTEND_SUPPORTED.value,
            "rule_id": "uk_manual_frontier_deterministic_supported",
            "reason": "The row lowers to replay operations through a source-backed structural lowering rule that owns a nonstructural effect-feed family.",
        }

    if "uk_effect_structural_pseudo_definition_target_rejected" in blocking_rules:
        if _looks_like_definition_entry_payload(extracted_text_norm):
            return {
                "manual_frontier_status": UKManualFrontierStatus.MANUAL_COMPILE_CANDIDATE.value,
                "rule_id": "uk_manual_frontier_structural_pseudo_definition_entry_placement_candidate",
                "reason": "The effect feed encodes a definition entry as a pseudo structural path and the source carries a quoted definition-entry payload or instruction; a claim or future definition-entry compiler must prove the carrier, insertion/replacement semantics, and placement before replay.",
            }
        return {
            "manual_frontier_status": UKManualFrontierStatus.SOURCE_INSUFFICIENT.value,
            "rule_id": "uk_manual_frontier_structural_pseudo_definition_source_insufficient",
            "reason": "The effect feed encodes a definition entry as a pseudo structural path, but the extracted source is not a definition-entry payload; acquire or extract the child amendment row before a definition-entry compiler can replay it.",
        }

    if "uk_effect_source_range_definition_entry_at_end_insert_rejected" in blocking_rules:
        return {
            "manual_frontier_status": UKManualFrontierStatus.DETERMINISTIC_FRONTEND_CANDIDATE.value,
            "rule_id": "uk_manual_frontier_definition_list_end_insert_candidate",
            "reason": "The source range includes an at-end definition-entry insertion; a deterministic definition-list-end compiler must prove the list carrier and append point before replaying that row.",
        }

    temporal_cessation_exclusion_rule = temporal_ceases_to_have_effect_exclusion_rule(
        effect_type=effect_type_norm,
        source_text=extracted_text_norm,
    )
    if temporal_cessation_exclusion_rule:
        return {
            "manual_frontier_status": UKManualFrontierStatus.NON_TEXTUAL_OR_OUT_OF_SCOPE.value,
            "rule_id": temporal_cessation_exclusion_rule,
            "reason": UK_TEMPORAL_CEASES_TO_HAVE_EFFECT_REPLAY_EXCLUDED_REASON,
        }

    nonstructural_replay_family = uk_nonstructural_replay_candidate_family_for_effect_type(
        effect_type_norm
    )
    if (
        compiled_op_count > 0
        and replay_applicable
        and not blocking_rules
        and nonstructural_replay_family
    ):
        return {
            "manual_frontier_status": UKManualFrontierStatus.DETERMINISTIC_FRONTEND_SUPPORTED.value,
            "rule_id": "uk_manual_frontier_deterministic_supported",
            "reason": "The row already lowers to replay operations through a source-verified nonstructural replay family.",
        }

    if "uk_effect_devolved_whole_act_repeal_extent_limited_rejected" in blocking_rules:
        return {
            "manual_frontier_status": UKManualFrontierStatus.NON_TEXTUAL_OR_OUT_OF_SCOPE.value,
            "rule_id": "uk_manual_frontier_devolved_extent_limited_repeal_out_of_scope",
            "reason": (
                "The effect row repeals the whole Act under a devolved instrument and "
                "therefore only repeals it as it extends to that devolved territory; "
                "current UK replay does not materialize territorial-extent slices."
            ),
        }

    if not replay_applicable or not structural_for_replay:
        return {
            "manual_frontier_status": UKManualFrontierStatus.NON_TEXTUAL_OR_OUT_OF_SCOPE.value,
            "rule_id": "uk_manual_frontier_non_textual_or_out_of_scope",
            "reason": "The selected replay lens does not admit this row as a structural text/tree replay effect.",
        }

    if (
        source_pathology_norm == "fragment_context_missing"
        and effect_type_norm.startswith(("word ", "words "))
        and _has_source_parent_heading_substitution_context(lowering_rows)
    ):
        return {
            "manual_frontier_status": UKManualFrontierStatus.MANUAL_COMPILE_CANDIDATE.value,
            "rule_id": "uk_manual_frontier_heading_facet_candidate",
            "reason": (
                "The extracted child source is only a payload fragment, but the "
                "source parent supplies a complete substitution instruction for "
                "the headings referred to; a heading-facet claim or compiler must "
                "prove the exact facet carrier before replay."
            ),
        }

    if (
        source_pathology_norm
        in {"fragment_context_missing", "unhandled_instruction_text"}
        and "repeal" in effect_type_norm
        and _has_source_parent_grouped_repeal_context(lowering_rows)
    ):
        return {
            "manual_frontier_status": UKManualFrontierStatus.MANUAL_COMPILE_CANDIDATE.value,
            "rule_id": "uk_manual_frontier_parser_or_extraction_candidate",
            "reason": (
                "The extracted child source is only a grouped-repeal payload "
                "fragment, but the source parent supplies the repeal action; a "
                "claim or future parser must prove the exact child target and "
                "repeal boundary before replay."
            ),
        }

    if (
        source_pathology_norm
        in {"fragment_context_missing", "unhandled_instruction_text"}
        and "substitut" in effect_type_norm
        and _has_source_parent_grouped_substitution_context(lowering_rows)
    ):
        return {
            "manual_frontier_status": UKManualFrontierStatus.SOURCE_INSUFFICIENT.value,
            "rule_id": "uk_manual_frontier_source_payload_without_instruction_context",
            "reason": (
                "The extracted child source is only a grouped-substitution "
                "payload fragment, but the source parent supplies the target "
                "list and substitution action; replay requires the complete "
                "parent instruction and payload split before lowering."
            ),
        }

    if _has_effect_metadata_schedule_paragraph_range_to_part_renumber(lowering_rows):
        return {
            "manual_frontier_status": UKManualFrontierStatus.MANUAL_COMPILE_CANDIDATE.value,
            "rule_id": "uk_manual_frontier_effect_metadata_schedule_paragraph_range_to_part_renumber_candidate",
            "reason": (
                "The effect metadata and source witness indicate a schedule "
                "paragraph range becoming a Part of the same Schedule; replay "
                "must block until a claim or future migration compiler owns "
                "the paragraph range, destination Part, title payload, lineage, "
                "and mutation boundary."
            ),
        }

    if _has_schedule_table_end_rows_missing_table_payload(lowering_rows):
        return {
            "manual_frontier_status": UKManualFrontierStatus.SOURCE_INSUFFICIENT.value,
            "rule_id": "uk_manual_frontier_schedule_table_end_rows_payload_source_insufficient",
            "reason": (
                "The source explicitly inserts at the end of a schedule, but "
                "the extracted source is a flat text fragment rather than an "
                "owned table/list payload; acquire or prove the payload shape "
                "before replay can append schedule entries."
            ),
        }

    if _has_broad_schedule_flat_payload_rejected(lowering_rows):
        return {
            "manual_frontier_status": UKManualFrontierStatus.SOURCE_INSUFFICIENT.value,
            "rule_id": "uk_manual_frontier_source_pathology_insufficient",
            "reason": (
                "The source/lowering evidence exposes a broad schedule or Part "
                "replacement whose flat payload does not prove the complete "
                "owned schedule payload shape; replay must block until the "
                "source pathology is resolved."
            ),
        }

    if _has_effect_metadata_unsupported_renumber(lowering_rows):
        return {
            "manual_frontier_status": UKManualFrontierStatus.MANUAL_COMPILE_CANDIDATE.value,
            "rule_id": "uk_manual_frontier_effect_metadata_unsupported_renumber_candidate",
            "reason": (
                "The effect metadata explicitly describes a renumbering shape "
                "outside currently owned replay semantics; a claim or future "
                "metadata compiler must prove source identity, destination "
                "identity, lineage, and mutation boundary before replay."
            ),
        }

    insufficient_source_pathology_result = _uk_manual_frontier_classification(
        _UK_MANUAL_FRONTIER_SOURCE_INSUFFICIENT_PATHOLOGY_RESULTS,
        source_pathology_norm,
    )
    if insufficient_source_pathology_result is not None:
        return insufficient_source_pathology_result

    if "uk_effect_appropriate_place_definition_entry_insert_rejected" in blocking_rules:
        return {
            "manual_frontier_status": UKManualFrontierStatus.MANUAL_COMPILE_CANDIDATE.value,
            "rule_id": "uk_manual_frontier_appropriate_place_definition_entry_candidate",
            "reason": "The source inserts a definition entry at an appropriate place without naming an anchor; a claim or future placement compiler must supply and validate the exact definition-entry insertion point instead of inferring it from live text.",
        }

    if (
        source_pathology_norm in {"fragment_context_missing", "payload_fragment_without_action_formula"}
        and extracted_tag_norm == "BlockAmendment"
        and effect_type_norm.startswith(("word ", "words "))
        and blocking_rules
        and _looks_like_source_carried_structured_text_patch_payload(extracted_text_norm)
    ):
        return {
            "manual_frontier_status": UKManualFrontierStatus.MANUAL_COMPILE_CANDIDATE.value,
            "rule_id": "uk_manual_frontier_source_carried_structured_text_patch_candidate",
            "reason": "The extracted payload is a source-carried structured replacement/insert fragment; a future compiler or manual claim must combine the parent formula anchor with the payload structure instead of flattening it into host text.",
        }

    if (
        "uk_effect_overlap_substitution_unlowered" in blocking_rules
        and extracted_tag_norm == "BlockAmendment"
        and _has_overlap_substitution_arity_unsupported(lowering_rows)
        and _looks_like_source_carried_structured_text_patch_payload(extracted_text_norm)
    ):
        return {
            "manual_frontier_status": UKManualFrontierStatus.MANUAL_COMPILE_CANDIDATE.value,
            "rule_id": "uk_manual_frontier_source_carried_structured_text_patch_candidate",
            "reason": (
                "The effect metadata expands an overlap substitution into multiple "
                "child target candidates while the source carries a structured "
                "BlockAmendment payload; a claim or future compiler must bind the "
                "parent formula, payload children, and mutation boundary before replay."
            ),
        }

    if "uk_effect_incorporation_of_enactments_source_rejected" in all_rules:
        return {
            "manual_frontier_status": UKManualFrontierStatus.NON_TEXTUAL_OR_OUT_OF_SCOPE.value,
            "rule_id": "uk_manual_frontier_incorporation_of_enactments_out_of_scope",
            "reason": (
                "The source is an incorporation-of-enactments uptake article rather "
                "than a direct text/tree mutation of the affected statute; replay must "
                "not lower it as a structural amendment."
            ),
        }

    if "uk_effect_crossheading_insert_rejected" in blocking_rules:
        if source_pathology_norm == "table_crossheading_target_unsupported":
            return {
                "manual_frontier_status": UKManualFrontierStatus.MANUAL_COMPILE_CANDIDATE.value,
                "rule_id": "uk_manual_frontier_table_crossheading_candidate",
                "reason": "The source targets a table cross-heading surface; a claim or future table compiler must identify the table, heading cell/prefix, and row boundary instead of treating it as a normal paragraph heading.",
            }
        return {
            "manual_frontier_status": UKManualFrontierStatus.MANUAL_COMPILE_CANDIDATE.value,
            "rule_id": "uk_manual_frontier_crossheading_candidate",
            "reason": "The source targets a cross-heading surface that needs an explicit crossheading/facet claim.",
        }

    if (
        source_pathology_norm
        in {
            "broad_source_reused_as_payload",
            "fragment_context_missing",
            "instruction_text_reused_as_payload",
            "payload_fragment_without_action_formula",
            "reference_only_source_fragment",
            "broad_schedule_flat_payload_unsupported",
            "temporary_as_if_word_omission_unsupported",
        }
        and blocking_rules
    ):
        return {
            "manual_frontier_status": UKManualFrontierStatus.SOURCE_INSUFFICIENT.value,
            "rule_id": "uk_manual_frontier_source_pathology_insufficient",
            "reason": "The blocking row is dominated by source-shape pathology rather than an unambiguous manual compilation opportunity.",
        }

    if "uk_effect_crossheading_source_target_mismatch_rejected" in blocking_rules:
        return {
            "manual_frontier_status": UKManualFrontierStatus.SOURCE_OR_FEED_TARGET_CONFLICT.value,
            "rule_id": "uk_manual_frontier_crossheading_source_target_mismatch",
            "reason": "The source explicitly names a cross-heading facet but the effect-feed target does not; replay needs source-feed target reconciliation before lowering a heading or host-body text patch.",
        }

    main_source_pathology_result = _uk_manual_frontier_classification(
        _UK_MANUAL_FRONTIER_MAIN_SOURCE_PATHOLOGY_RESULTS,
        source_pathology_norm,
    )
    if _has_deictic_amendment_program_inserted_anchor(lowering_rows):
        return {
            "manual_frontier_status": UKManualFrontierStatus.MANUAL_COMPILE_CANDIDATE.value,
            "rule_id": "uk_manual_frontier_deictic_amendment_program_target_candidate",
            "reason": "The source targets text inserted by another amendment instruction but identifies the prior anchor only as 'as inserted'; a claim or future source-context compiler must prove the instruction that created the anchor before replay.",
        }
    if (
        source_pathology_norm == "structural_sibling_insert_unsupported"
        and _looks_like_deictic_structural_sibling_insert_instruction(extracted_text_norm)
    ):
        return {
            "manual_frontier_status": UKManualFrontierStatus.MANUAL_COMPILE_CANDIDATE.value,
            "rule_id": "uk_manual_frontier_deictic_structural_sibling_insert_candidate",
            "reason": "The source inserts structural siblings after a deictic anchor such as 'that paragraph'; a claim or future source-context compiler must resolve the exact parent and anchor sibling before replay.",
        }
    if (
        source_pathology_norm == "source_carried_structured_tail_substitution_unsupported"
        and _looks_like_top_level_roman_structured_tail_substitution(extracted_text)
    ):
        return {
            "manual_frontier_status": UKManualFrontierStatus.MANUAL_COMPILE_CANDIDATE.value,
            "rule_id": "uk_manual_frontier_source_carried_structured_tail_substitution_candidate",
            "reason": "The source substitutes a parent tail range with top-level roman child units but does not name the child carrier that should receive them; a claim or future live-state elaboration must own that carrier boundary before replay.",
        }
    if main_source_pathology_result is not None:
        return main_source_pathology_result

    if compiled_op_count > 0 and not blocking_rules:
        return {
            "manual_frontier_status": UKManualFrontierStatus.DETERMINISTIC_FRONTEND_SUPPORTED.value,
            "rule_id": "uk_manual_frontier_deterministic_supported",
            "reason": "The row already lowers to replay operations without blocking lowering rejections.",
        }

    if "uk_effect_table_deictic_this_subsection_insert_rejected" in blocking_rules:
        return {
            "manual_frontier_status": UKManualFrontierStatus.MANUAL_COMPILE_CANDIDATE.value,
            "rule_id": "uk_manual_frontier_table_deictic_this_subsection_insert",
            "reason": "The source inserts a deictic reference to this subsection into a table column; a claim or future table compiler must prove source-section context, rendered row text, and row/cell placement.",
        }

    if "uk_effect_amendment_table_payload_without_row_context_rejected" in blocking_rules:
        return {
            "manual_frontier_status": UKManualFrontierStatus.SOURCE_INSUFFICIENT.value,
            "rule_id": "uk_manual_frontier_amendment_table_payload_without_row_context",
            "reason": "The extracted source is an amendment table payload without the specific row for the affected target; acquisition or extraction must recover row-level context before lowering.",
        }

    if (
        source_pathology_norm == "table_entry_target_unsupported"
        or "uk_effect_table_entry_instruction_rejected" in blocking_rules
    ):
        entry_shapes = {
            str(rejection.get("entry_shape") or "")
            for rejection in lowering_rows
            if str(rejection.get("entry_shape") or "")
        }
        if "deictic_table_entry" in entry_shapes:
            return {
                "manual_frontier_status": UKManualFrontierStatus.MANUAL_COMPILE_CANDIDATE.value,
                "rule_id": "uk_manual_frontier_table_entry_deictic_candidate",
                "reason": "The source uses deictic table-entry placement such as 'after that entry'; a future compiler must prove the antecedent from source context, resolve exactly one table row, and preserve the source-owned row payload.",
            }
        if "between_columns" in entry_shapes:
            return {
                "manual_frontier_status": UKManualFrontierStatus.MANUAL_COMPILE_CANDIDATE.value,
                "rule_id": "uk_manual_frontier_table_column_insert_candidate",
                "reason": "The source inserts material between table columns; this needs a column-insertion compiler that proves the column boundary, row alignment, and rowspan handling instead of replaying a row insertion.",
            }
        if "appropriate_place_table_entry" in entry_shapes:
            return {
                "manual_frontier_status": UKManualFrontierStatus.MANUAL_COMPILE_CANDIDATE.value,
                "rule_id": "uk_manual_frontier_table_appropriate_place_candidate",
                "reason": "The source inserts table rows at an appropriate place without an explicit row anchor; a placement claim or compiler must prove the predecessor/successor or table ordering rule before replay.",
            }
        return {
            "manual_frontier_status": UKManualFrontierStatus.MANUAL_COMPILE_CANDIDATE.value,
            "rule_id": "uk_manual_frontier_table_entry_candidate",
            "reason": "The source targets a table entry/column surface; a claim or future table compiler must identify the row and cell rather than mutating host body text.",
        }

    if "uk_effect_heading_only_ref_rejected" in blocking_rules:
        return {
            "manual_frontier_status": UKManualFrontierStatus.MANUAL_COMPILE_CANDIDATE.value,
            "rule_id": "uk_manual_frontier_heading_facet_candidate",
            "reason": "The source targets a heading/title/sidenote facet; a manual claim could target an explicit facet without mutating the host body.",
        }

    if "uk_effect_body_section_replace_schedule_unmatched_rejected" in blocking_rules:
        return {
            "manual_frontier_status": UKManualFrontierStatus.MANUAL_COMPILE_CANDIDATE.value,
            "rule_id": "uk_manual_frontier_body_section_schedule_payload_candidate",
            "reason": (
                "The source names a body-section replacement but the extracted "
                "schedule payload contains no matching section-like unit; a claim or "
                "future compiler must decide how the schedule structure maps onto "
                "the body section before replay."
            ),
        }

    if "uk_effect_savings_references_qualified_repeal_blocked" in blocking_rules:
        return {
            "manual_frontier_status": UKManualFrontierStatus.MANUAL_COMPILE_CANDIDATE.value,
            "rule_id": "uk_manual_frontier_savings_references_qualified_repeal_candidate",
            "reason": (
                "The whole-target repeal is qualified by an explicit savings schedule "
                "reference in the affecting instrument; replay must not apply it as an "
                "unconditional structural repeal until a claim or future compiler "
                "owns the savings scope and affected target boundary."
            ),
        }

    if "uk_effect_crossheading_replace_rejected" in blocking_rules:
        if source_pathology_norm == "table_crossheading_target_unsupported":
            return {
                "manual_frontier_status": UKManualFrontierStatus.MANUAL_COMPILE_CANDIDATE.value,
                "rule_id": "uk_manual_frontier_table_crossheading_candidate",
                "reason": "The source targets a table cross-heading surface; a claim or future table compiler must identify the table, heading cell/prefix, and row boundary instead of treating it as a normal paragraph heading.",
            }
        return {
            "manual_frontier_status": UKManualFrontierStatus.MANUAL_COMPILE_CANDIDATE.value,
            "rule_id": "uk_manual_frontier_crossheading_candidate",
            "reason": "The source targets a cross-heading surface that needs an explicit crossheading/facet claim.",
        }

    if "uk_effect_appropriate_place_insert_rejected" in blocking_rules:
        return {
            "manual_frontier_status": UKManualFrontierStatus.MANUAL_COMPILE_CANDIDATE.value,
            "rule_id": "uk_manual_frontier_appropriate_place_candidate",
            "reason": "The source inserts material at an appropriate place without naming an anchor or ordering rule; a claim or future placement compiler must supply and validate the exact insertion point instead of inferring it from live text.",
        }

    if "uk_effect_external_act_target_rejected" in blocking_rules:
        return {
            "manual_frontier_status": UKManualFrontierStatus.NON_TEXTUAL_OR_OUT_OF_SCOPE.value,
            "rule_id": "uk_manual_frontier_external_act_target_out_of_scope",
            "reason": "The affecting source names a different Act as the mutation target; the row is not a manual compilation opportunity for the current statute.",
        }

    if _has_repeal_table_feed_source_target_gap(lowering_rows):
        return {
            "manual_frontier_status": UKManualFrontierStatus.SOURCE_INSUFFICIENT.value,
            "rule_id": "uk_manual_frontier_repeal_table_feed_source_target_gap",
            "reason": "The repeal-table source proves at least one feed-expanded target but leaves another feed-expanded target without a unique source row; replay needs an explicit source-feed target correction or missing-source witness rather than a manual lowering guess.",
        }

    if (
        "uk_effect_repeal_table_quoted_words_text_repeal_unresolved" in blocking_rules
        and _looks_like_savings_note_repeal_table_frontier(
            effect_type=effect_type_norm,
            affecting_provisions=affecting_provisions_norm,
            extracted_tag=extracted_tag_norm,
            extracted_text=extracted_text_norm,
        )
    ):
        return {
            "manual_frontier_status": UKManualFrontierStatus.MANUAL_COMPILE_CANDIDATE.value,
            "rule_id": "uk_manual_frontier_savings_references_qualified_repeal_candidate",
            "reason": (
                "The effect feed points at a savings note attached to a repeal-"
                "table group, while the extracted table instruction belongs to the "
                "parent group row. A future claim or compiler must reconcile that "
                "source/feed boundary before selecting any table entry; the nearby "
                "row is not replay authority."
            ),
        }

    if blocking_rules & {
        "uk_effect_flat_repeal_schedule_structural_repeal_unresolved",
        "uk_effect_repeal_table_quoted_words_text_repeal_unresolved",
        "uk_effect_repeal_table_structural_repeal_unresolved",
    }:
        return {
            "manual_frontier_status": UKManualFrontierStatus.MANUAL_COMPILE_CANDIDATE.value,
            "rule_id": "uk_manual_frontier_repeal_table_candidate",
            "reason": "The row depends on an unresolved repeal schedule/table source; a claim or future grouped repeal-table compiler must prove the exact extent row, target split, and target coverage before replay.",
        }

    if "uk_effect_source_payload_without_instruction_context_rejected" in blocking_rules:
        return {
            "manual_frontier_status": UKManualFrontierStatus.SOURCE_INSUFFICIENT.value,
            "rule_id": "uk_manual_frontier_source_payload_without_instruction_context",
            "reason": "The extracted source is a payload fragment without the owning operative instruction; replay requires exact source-context recovery before lowering.",
        }

    if (
        "uk_effect_overlap_substitution_unlowered" in blocking_rules
        and source_pathology_norm == "unhandled_instruction_text"
        and extracted_tag_norm == "BlockAmendment"
        and "substitut" in effect_type_norm
        and _looks_like_labelled_purpose_payload_fragment(extracted_text_norm)
    ):
        return {
            "manual_frontier_status": UKManualFrontierStatus.SOURCE_INSUFFICIENT.value,
            "rule_id": "uk_manual_frontier_source_payload_without_instruction_context",
            "reason": "The extracted BlockAmendment is a labelled provision payload while the effect row describes a word substitution; replay requires the owning parent instruction and payload split before lowering.",
        }

    if "uk_effect_child_qualified_word_omission_target_mismatch_rejected" in blocking_rules:
        return {
            "manual_frontier_status": UKManualFrontierStatus.SOURCE_OR_FEED_TARGET_CONFLICT.value,
            "rule_id": "uk_manual_frontier_child_qualified_word_omission_target_mismatch",
            "reason": "The source explicitly scopes a quoted word omission to a child provision that differs from the effect-feed target; replay needs a source-feed target adjudication before lowering.",
        }

    if "uk_effect_labeled_child_end_range_target_rejected" in blocking_rules:
        return {
            "manual_frontier_status": UKManualFrontierStatus.MANUAL_COMPILE_CANDIDATE.value,
            "rule_id": "uk_manual_frontier_labeled_child_end_range_candidate",
            "reason": "The source substitutes text from a quoted preimage to the end of a named child provision, but the effect-feed target is not the child carrier; a claim or future compiler must prove the exact child endpoint and mutation boundary before replay.",
        }

    if "uk_effect_crossheading_source_target_mismatch_rejected" in blocking_rules:
        return {
            "manual_frontier_status": UKManualFrontierStatus.SOURCE_OR_FEED_TARGET_CONFLICT.value,
            "rule_id": "uk_manual_frontier_crossheading_source_target_mismatch",
            "reason": "The source explicitly names a cross-heading facet but the effect-feed target does not; replay needs source-feed target reconciliation before lowering a heading or host-body text patch.",
        }

    if "uk_effect_amount_specified_source_target_mismatch_rejected" in blocking_rules:
        return {
            "manual_frontier_status": UKManualFrontierStatus.SOURCE_OR_FEED_TARGET_CONFLICT.value,
            "rule_id": "uk_manual_frontier_amount_specified_source_target_mismatch",
            "reason": "The source explicitly names an amount-bearing child target that differs from the effect-feed target; replay needs source-feed target reconciliation before lowering a unique amount substitution.",
        }

    if (
        "uk_effect_overlap_substitution_unlowered" in blocking_rules
        and _looks_like_savings_qualified_text_omission(extracted_text_norm)
    ):
        return {
            "manual_frontier_status": UKManualFrontierStatus.MANUAL_COMPILE_CANDIDATE.value,
            "rule_id": "uk_manual_frontier_savings_qualified_text_omission_candidate",
            "reason": "The source omits text only subject to an exception or savings class; replay must not compile it as an unconditional text omission without an applicability-aware claim or compiler.",
        }

    if "uk_effect_mixed_structural_text_rewrite_rejected" in blocking_rules:
        return {
            "manual_frontier_status": UKManualFrontierStatus.DETERMINISTIC_FRONTEND_CANDIDATE.value,
            "rule_id": "uk_manual_frontier_mixed_structural_text_rewrite_split",
            "reason": "The source combines structural and text mutations; a future compiler must split and witness each canonical operation before replay.",
        }

    if "uk_effect_mixed_structural_definition_repeal_rejected" in blocking_rules:
        return {
            "manual_frontier_status": UKManualFrontierStatus.DETERMINISTIC_FRONTEND_CANDIDATE.value,
            "rule_id": "uk_manual_frontier_mixed_structural_definition_repeal_split",
            "reason": "The source combines structural subsection repeal and definition-entry repeal; a future compiler must split and witness each canonical operation before replay.",
        }

    if "uk_effect_mixed_body_heading_text_substitution_rejected" in blocking_rules:
        return {
            "manual_frontier_status": UKManualFrontierStatus.MANUAL_COMPILE_CANDIDATE.value,
            "rule_id": "uk_manual_frontier_mixed_body_heading_text_substitution_split",
            "reason": "The source applies one quoted substitution to both body text and heading facets; a claim or future compiler must split body and heading/facet operations and prove each mutation boundary instead of applying a broad section text patch.",
        }

    if "uk_effect_table_entry_placement_insert_rejected" in blocking_rules:
        return {
            "manual_frontier_status": UKManualFrontierStatus.MANUAL_COMPILE_CANDIDATE.value,
            "rule_id": "uk_manual_frontier_table_entry_placement_insert",
            "reason": "The source inserts material into a table entry/list position; a claim or future table compiler must prove the row/cell placement and preserve unclaimed table structure.",
        }

    if (
        "uk_effect_schedule_terminology_table_word_substitution_unresolved"
        in blocking_rules
        or "uk_effect_corresponding_table_entry_word_substitution_unresolved"
        in blocking_rules
    ):
        return {
            "manual_frontier_status": UKManualFrontierStatus.MANUAL_COMPILE_CANDIDATE.value,
            "rule_id": "uk_manual_frontier_table_entry_candidate",
            "reason": "The source substitutes words by reference to a corresponding table entry; a claim or future table compiler must prove the source table row/cell correspondence before replay.",
        }

    if "uk_effect_table_entry_relating_text_patch" in blocking_rules:
        return {
            "manual_frontier_status": UKManualFrontierStatus.MANUAL_COMPILE_CANDIDATE.value,
            "rule_id": "uk_manual_frontier_table_entry_candidate",
            "reason": "The source targets a table entry by relating text, but lowering could not prove the containing table marker or cell boundary; a claim or future table compiler must identify the table carrier, row, and cell before replay.",
        }

    if "uk_effect_multi_enactment_specified_provisions_text_patch_rejected" in blocking_rules:
        return {
            "manual_frontier_status": UKManualFrontierStatus.DETERMINISTIC_FRONTEND_CANDIDATE.value,
            "rule_id": "uk_manual_frontier_multi_enactment_specified_provisions_text_patch",
            "reason": "The source applies one substitution across a list of specified provisions with alternate preimages; a future compiler must prove the affected provision is listed and choose the matching preimage.",
        }

    if "uk_effect_scoped_occurrence_substitution_with_exclusions_rejected" in blocking_rules:
        return {
            "manual_frontier_status": UKManualFrontierStatus.DETERMINISTIC_FRONTEND_CANDIDATE.value,
            "rule_id": "uk_manual_frontier_scoped_occurrence_substitution_with_exclusions",
            "reason": "The source has a negative context condition plus explicit target exclusions; a future text compiler needs an owned scoped-occurrence selector, not all-occurrences replay.",
        }

    if (
        "uk_effect_overlap_substitution_unlowered" in blocking_rules
        and any(
            "table" in str(rejection.get("original_affected_provisions") or "").lower()
            or "table" in str(rejection.get("affected_provisions") or "").lower()
            for rejection in lowering_rows
        )
        and _looks_like_table_entry_instruction(
            extracted_text_norm,
            target_paths=(
                str(rejection.get("original_affected_provisions") or rejection.get("affected_provisions") or "")
                for rejection in lowering_rows
            ),
        )
    ):
        return {
            "manual_frontier_status": UKManualFrontierStatus.MANUAL_COMPILE_CANDIDATE.value,
            "rule_id": "uk_manual_frontier_table_entry_candidate",
            "reason": "The source targets a table entry/column surface; a claim or future table compiler must identify the row and cell rather than mutating host body text.",
        }

    if (
        "uk_effect_overlap_substitution_unlowered" in blocking_rules
        and _looks_like_table_surface_instruction(
            extracted_text_norm,
            target_paths=(
                str(rejection.get("original_affected_provisions") or rejection.get("affected_provisions") or "")
                for rejection in lowering_rows
            ),
        )
    ):
        return {
            "manual_frontier_status": UKManualFrontierStatus.MANUAL_COMPILE_CANDIDATE.value,
            "rule_id": "uk_manual_frontier_table_entry_candidate",
            "reason": "The source targets a table point, entry, or row-anchor surface; a claim or future table compiler must identify the row and cell rather than treating the instruction as a generic text patch.",
        }

    if (
        "uk_effect_overlap_substitution_unlowered" in blocking_rules
        and re.search(r"\bat the appropriate place(?:s)?\b", extracted_text_norm)
        and re.search(r"\b(?:insert|substitute)\b", extracted_text_norm)
    ):
        return {
            "manual_frontier_status": UKManualFrontierStatus.MANUAL_COMPILE_CANDIDATE.value,
            "rule_id": "uk_manual_frontier_appropriate_place_candidate",
            "reason": "The source asks for appropriate-place placement; a claim or future placement compiler must identify the insertion anchor without guessing from live text.",
        }

    if (
        "uk_effect_overlap_substitution_unlowered" in blocking_rules
        and _looks_like_definition_list_end_insert_instruction(extracted_text_norm)
    ):
        return {
            "manual_frontier_status": UKManualFrontierStatus.DETERMINISTIC_FRONTEND_CANDIDATE.value,
            "rule_id": "uk_manual_frontier_definition_list_end_insert_candidate",
            "reason": "The source inserts definition entries at the end of a definition-list surface; a deterministic definition-list-end compiler must prove the list carrier, payload entries, and append point before replaying that row.",
        }

    if (
        "uk_effect_overlap_substitution_unlowered" in blocking_rules
        and _looks_like_schedule_list_entry_instruction(extracted_text_norm)
    ):
        return {
            "manual_frontier_status": UKManualFrontierStatus.MANUAL_COMPILE_CANDIDATE.value,
            "rule_id": "uk_manual_frontier_schedule_list_entry_candidate",
            "reason": "The source targets a schedule/list entry by anchor entry text; a claim or future list-entry compiler must identify the entry carrier and sibling insertion point rather than mutating collapsed schedule text.",
        }

    if (
        "uk_effect_overlap_substitution_unlowered" in blocking_rules
        and _looks_like_schedule_list_entry_fragment(
            extracted_text_norm,
            target_paths=(
                str(
                    rejection.get("original_affected_provisions")
                    or rejection.get("affected_provisions")
                    or ""
                )
                for rejection in lowering_rows
            ),
        )
    ):
        return {
            "manual_frontier_status": UKManualFrontierStatus.MANUAL_COMPILE_CANDIDATE.value,
            "rule_id": "uk_manual_frontier_schedule_list_entry_candidate",
            "reason": "The source fragment carries a schedule/list entry insertion while the effect row supplies the schedule target; a claim or future list-entry compiler must identify the entry carrier and sibling insertion point before replay.",
        }

    if "uk_effect_structural_sibling_insert_rejected" in blocking_rules or (
        "uk_effect_overlap_substitution_unlowered" in blocking_rules
        and _looks_like_structural_sibling_insert_instruction(extracted_text_norm)
    ):
        if _looks_like_deictic_structural_sibling_insert_instruction(extracted_text_norm):
            return {
                "manual_frontier_status": UKManualFrontierStatus.MANUAL_COMPILE_CANDIDATE.value,
                "rule_id": "uk_manual_frontier_deictic_structural_sibling_insert_candidate",
                "reason": "The source inserts structural siblings after a deictic anchor such as 'that paragraph'; a claim or future source-context compiler must resolve the exact parent and anchor sibling before replay.",
            }
        return {
            "manual_frontier_status": UKManualFrontierStatus.DETERMINISTIC_FRONTEND_CANDIDATE.value,
            "rule_id": "uk_manual_frontier_structural_sibling_insert_candidate",
            "reason": "The source inserts new structural siblings after a named child; a future compiler must emit sibling insert operations instead of appending payload text to the anchor child.",
        }

    if "uk_effect_structural_child_range_substitution_rejected" in blocking_rules or (
        "uk_effect_overlap_substitution_unlowered" in blocking_rules
        and _looks_like_structural_child_range_substitution_instruction(extracted_text_norm)
    ):
        return {
            "manual_frontier_status": UKManualFrontierStatus.MANUAL_COMPILE_CANDIDATE.value,
            "rule_id": "uk_manual_frontier_structural_child_range_substitution_candidate",
            "reason": "The source substitutes a structural child range such as paragraphs (a) and (b); a claim or future compiler must own the removed children, replacement payload shape, and any connector/tail semantics instead of lowering it as a word-level text patch.",
        }

    if (
        "uk_effect_overlap_substitution_unlowered" in blocking_rules
        and _looks_like_deictic_text_substitution_instruction(extracted_text_norm)
    ):
        return {
            "manual_frontier_status": UKManualFrontierStatus.SOURCE_INSUFFICIENT.value,
            "rule_id": "uk_manual_frontier_deictic_text_patch_source_insufficient",
            "reason": "The source uses a deictic preimage such as 'those words' without carrying the antecedent in the extracted row; replay requires source-local antecedent proof before a text patch can be lowered.",
        }

    if (
        "uk_effect_overlap_substitution_unlowered" in blocking_rules
        and _looks_like_definition_child_structural_substitution_instruction(extracted_text_norm)
    ):
        return {
            "manual_frontier_status": UKManualFrontierStatus.MANUAL_COMPILE_CANDIDATE.value,
            "rule_id": "uk_manual_frontier_definition_child_structural_substitution_candidate",
            "reason": "The source substitutes a paragraph inside a definition and may carry connector/tail semantics; a claim or future compiler must identify the definition child, replacement structure, and tail ownership before replay.",
        }

    if (
        "uk_effect_overlap_substitution_unlowered" in blocking_rules
        and source_pathology_norm == "unhandled_instruction_text"
        and extracted_tag_norm == "BlockAmendment"
        and "substitut" in effect_type_norm
        and _looks_like_definition_entry_substitution_payload(extracted_text_norm)
    ):
        return {
            "manual_frontier_status": UKManualFrontierStatus.MANUAL_COMPILE_CANDIDATE.value,
            "rule_id": "uk_manual_frontier_definition_entry_substitution_candidate",
            "reason": "The effect metadata and source payload indicate a whole definition-entry substitution, but lowering could not prove the definition entry target and replacement boundary; a claim or future definition compiler must own that boundary before replay.",
        }

    if (
        "uk_effect_definition_child_structural_insert_rejected" in blocking_rules
        or (
            "uk_effect_overlap_substitution_unlowered" in blocking_rules
            and _looks_like_definition_child_structural_insert_instruction(extracted_text_norm)
        )
    ):
        return {
            "manual_frontier_status": UKManualFrontierStatus.MANUAL_COMPILE_CANDIDATE.value,
            "rule_id": "uk_manual_frontier_definition_child_structural_insert_candidate",
            "reason": "The source inserts a child inside a definition while explicitly preserving or moving an existing connector/tail; a claim or future compiler must identify the definition child, inserted payload structure, and tail ownership before replay.",
        }

    if (
        "uk_effect_overlap_substitution_unlowered" in blocking_rules
        and _looks_like_deictic_definition_range_to_end_substitution(extracted_text_norm)
    ):
        return {
            "manual_frontier_status": UKManualFrontierStatus.SOURCE_INSUFFICIENT.value,
            "rule_id": "uk_manual_frontier_definition_range_to_end_source_context_insufficient",
            "reason": "The source substitutes from a quoted anchor to the end of the definition but the extracted child row does not name the definition term; replay requires parent source context or a typed definition-boundary proof before emitting a definition-scoped text patch.",
        }

    if (
        "uk_effect_overlap_substitution_unlowered" in blocking_rules
        # Fast-guard: both substrings required before running regex.
        and "period specified" in extracted_text_norm
        and "substituted" in extracted_text_norm
        and _PERIOD_SPECIFIED_SUBSTITUTED_RE.search(extracted_text_norm)
        and not re.search(r"[“\"’’]", str(extracted_text or ""))
    ):
        return {
            "manual_frontier_status": UKManualFrontierStatus.SOURCE_INSUFFICIENT.value,
            "rule_id": "uk_manual_frontier_unquoted_preimage_substitution_source_insufficient",
            "reason": "The source names the new period but does not quote or otherwise provide the old text preimage; replay requires an explicit source/preimage claim rather than parser inference from the live target.",
        }

    if (
        "uk_effect_overlap_substitution_unlowered" in blocking_rules
        and extracted_tag_norm in {"Schedule", "Part", "Table", "Tgroup", "Pblock"}
        and any(term in effect_type_norm for term in ("repeal", "omit"))
    ):
        return {
            "manual_frontier_status": UKManualFrontierStatus.MANUAL_COMPILE_CANDIDATE.value,
            "rule_id": "uk_manual_frontier_repeal_table_candidate",
            "reason": "The row appears to depend on a repeal schedule/table or grouped repeal source that may need row/column compilation.",
        }

    if (
        "uk_effect_overlap_substitution_unlowered" in blocking_rules
        and _looks_like_sentence_scoped_repeated_insert_instruction(extracted_text_norm)
    ):
        return {
            "manual_frontier_status": UKManualFrontierStatus.MANUAL_COMPILE_CANDIDATE.value,
            "rule_id": "uk_manual_frontier_sentence_scoped_repeated_insert_candidate",
            "reason": "The source inserts text at the end of each of a bounded sentence set; a claim or future sentence-boundary compiler must prove sentence segmentation and insert before the selected sentence terminators before replay.",
        }

    if (
        "uk_effect_overlap_substitution_unlowered" in blocking_rules
        and _looks_like_source_carried_multi_subunit_text_rewrite(extracted_text_norm)
    ):
        return {
            "manual_frontier_status": UKManualFrontierStatus.MANUAL_COMPILE_CANDIDATE.value,
            "rule_id": "uk_manual_frontier_source_carried_multi_subunit_text_rewrite_candidate",
            "reason": "The source carries one text rewrite across multiple named child units; a claim or future compiler must split the instruction by child unit and prove each text preimage and mutation boundary before replay.",
        }

    if (
        "uk_effect_overlap_substitution_unlowered" in blocking_rules
        and extracted_tag_norm not in {"", "BlockAmendment"}
        and re.search(
            r"\b(?:substitute|substituted|insert|inserted|omit|omitted|repeal|repealed)\b",
            extracted_text_norm,
        )
    ):
        return {
            "manual_frontier_status": UKManualFrontierStatus.MANUAL_COMPILE_CANDIDATE.value,
            "rule_id": "uk_manual_frontier_parser_or_extraction_candidate",
            "reason": "The source still contains explicit instruction text; a semantic compile claim or future parser must identify the exact preimage, payload, target scope, and mutation boundary before replay.",
        }

    if (
        "uk_effect_overlap_substitution_unlowered" in blocking_rules
        and source_pathology_norm == "unhandled_instruction_text"
        and _looks_like_definition_target_without_inserted_payload(
            effect_type=effect_type_norm,
            text=extracted_text_norm,
        )
    ):
        return {
            "manual_frontier_status": UKManualFrontierStatus.SOURCE_INSUFFICIENT.value,
            "rule_id": "uk_manual_frontier_definition_target_fragment_source_insufficient",
            "reason": "The source fragment identifies a definition target but does not carry the inserted words or a placement instruction; replay requires the missing parent instruction or payload evidence.",
        }

    if (
        "uk_effect_overlap_substitution_unlowered" in blocking_rules
        and source_pathology_norm == "unhandled_instruction_text"
        and extracted_tag_norm == "BlockAmendment"
        and "insert" in effect_type_norm
        and _looks_like_definition_entry_payload(extracted_text_norm)
    ):
        return {
            "manual_frontier_status": UKManualFrontierStatus.MANUAL_COMPILE_CANDIDATE.value,
            "rule_id": "uk_manual_frontier_appropriate_place_definition_entry_candidate",
            "reason": "The official effect feed supplies a word-level insertion action and target, while the extracted source carries a definition-entry payload without a source-owned insertion anchor; a claim or future placement compiler must supply and validate the exact definition-entry insertion point.",
        }

    if (
        "uk_effect_overlap_substitution_unlowered" in blocking_rules
        and source_pathology_norm == "unhandled_instruction_text"
        and _looks_like_effect_metadata_carried_text_patch_fragment(
            effect_type=effect_type_norm,
            text=extracted_text_norm,
        )
    ):
        return {
            "manual_frontier_status": UKManualFrontierStatus.DETERMINISTIC_FRONTEND_CANDIDATE.value,
            "rule_id": "uk_manual_frontier_effect_metadata_carried_text_patch_candidate",
            "reason": (
                "The official effect feed supplies a word-level action and target, "
                "while the extracted source carries only the quoted/object fragment; "
                "deterministic lowering must combine those source surfaces explicitly "
                "instead of treating the fragment as a standalone instruction."
            ),
        }

    if (
        "uk_effect_overlap_substitution_unlowered" in blocking_rules
        and source_pathology_norm == "unhandled_instruction_text"
        and not re.search(
            r"\b(?:substitute|substituted|insert|inserted|omit|omitted|repeal|repealed)\b",
            extracted_text_norm,
        )
    ):
        return {
            "manual_frontier_status": UKManualFrontierStatus.SOURCE_INSUFFICIENT.value,
            "rule_id": "uk_manual_frontier_instruction_header_source_insufficient",
            "reason": "The extracted source is only an amendment header or context row, not a legal payload or complete action formula; replay requires the missing child instruction/payload before a text patch can be claimed.",
        }

    if "uk_effect_missing_structural_payload_rejected" in blocking_rules:
        return {
            "manual_frontier_status": UKManualFrontierStatus.SOURCE_INSUFFICIENT.value,
            "rule_id": "uk_manual_frontier_missing_payload_source_insufficient",
            "reason": "No extracted payload is available; a closed operation cannot be claimed without better source evidence.",
        }

    if "uk_effect_non_substantive_payload_rejected" in blocking_rules:
        return {
            "manual_frontier_status": UKManualFrontierStatus.SOURCE_INSUFFICIENT.value,
            "rule_id": "uk_manual_frontier_non_substantive_payload_source_insufficient",
            "reason": "The available payload is non-substantive shell or dot-leader text and should not become legal content.",
        }

    if "uk_effect_source_action_inference_unresolved_rejected" in blocking_rules:
        return {
            "manual_frontier_status": UKManualFrontierStatus.MANUAL_COMPILE_CANDIDATE.value,
            "rule_id": "uk_manual_frontier_parser_or_extraction_candidate",
            "reason": (
                "The canonical source-action recognizer found action-like surface "
                "text but no complete amendment production. The row remains a "
                "named parser/extraction frontier; contextual mentions must not "
                "be promoted to replay action, target, or mutation authority."
            ),
        }

    if (
        "uk_effect_lowering_no_supported_action_rejected" in blocking_rules
        and not effect_type_norm
        and extracted_tag_norm == "BlockAmendment"
    ):
        return {
            "manual_frontier_status": UKManualFrontierStatus.SOURCE_INSUFFICIENT.value,
            "rule_id": "uk_manual_frontier_payload_without_action_source_insufficient",
            "reason": "The source lane exposes a naked payload fragment without a supported action verb or effect type.",
        }

    if "uk_effect_metadata_cross_container_renumber_rejected" in all_rules:
        return {
            "manual_frontier_status": UKManualFrontierStatus.MANUAL_COMPILE_CANDIDATE.value,
            "rule_id": "uk_manual_frontier_cross_container_renumber_candidate",
            "reason": "The effect metadata proves a cross-container renumber/migration; a claim or future migration compiler must own source identity, destination identity, and descendant wrapping before replay can apply it.",
        }

    if "uk_effect_empty_type_whole_act_action_rejected" in blocking_rules:
        return {
            "manual_frontier_status": UKManualFrontierStatus.NON_TEXTUAL_OR_OUT_OF_SCOPE.value,
            "rule_id": "uk_manual_frontier_empty_type_whole_act_action_out_of_scope",
            "reason": (
                "The effect row names the whole Act but has no effect type; replay "
                "must not infer a destructive whole-Act text/tree action from "
                "incidental source wording."
            ),
        }

    if "uk_effect_partial_whole_act_repeal_rejected" in blocking_rules:
        return {
            "manual_frontier_status": UKManualFrontierStatus.MANUAL_COMPILE_CANDIDATE.value,
            "rule_id": "uk_manual_frontier_partial_whole_act_repeal_candidate",
            "reason": (
                "The source repeals the whole Act except named provisions; "
                "replay cannot safely expand that broad negative scope until "
                "a claim or future compiler proves the exception set, target "
                "enumeration, applicability, and mutation boundary."
            ),
        }

    if (
        (
            "uk_effect_lowering_no_supported_action_rejected" in all_rules
            or "uk_effect_application_overlay_no_textual_action_observed" in all_rules
        )
        and _is_uk_non_textual_modification_effect_type(effect_type_norm)
    ):
        return {
            "manual_frontier_status": UKManualFrontierStatus.NON_TEXTUAL_OR_OUT_OF_SCOPE.value,
            "rule_id": "uk_non_textual_modification_out_of_scope",
            "reason": (
                "The effect type is a non-textual modification (the provision is "
                "applied, excluded, modified, disapplied or restricted for certain "
                "purposes) that does not change the printed text of the modified "
                "enactment (OPC Drafting Guidance Part 6.9). It is correctly outside "
                "textual replay, not an unsupported action waiting to be closed."
            ),
        }

    if (
        "uk_effect_lowering_no_supported_action_rejected" in all_rules
        or "uk_effect_application_overlay_no_textual_action_observed" in all_rules
    ):
        return {
            "manual_frontier_status": UKManualFrontierStatus.NON_TEXTUAL_OR_OUT_OF_SCOPE.value,
            "rule_id": "uk_manual_frontier_unsupported_effect_family",
            "reason": "The effect family is currently outside UK text/tree replay, though the diagnostic remains visible.",
        }

    return {
        "manual_frontier_status": UKManualFrontierStatus.UNCLASSIFIED_FRONTIER.value,
        "rule_id": "uk_manual_frontier_unclassified",
        "reason": "No manual-frontier rule classified this row; inspect the source and lowering evidence directly.",
    }


def classify_uk_effect_compare_shape(
    *,
    affecting_title: str = "",
    effect_type: str = "",
    op_actions: Iterable[str] = (),
    payload_texts: Iterable[str] = (),
    resolver_eids: Iterable[str] = (),
    base_target_hits: Iterable[bool] = (),
    oracle_target_hits: Iterable[bool] = (),
    base_descendant_hits: Iterable[bool] = (),
    oracle_descendant_hits: Iterable[bool] = (),
    base_parent_hits: Iterable[bool] = (),
    oracle_parent_hits: Iterable[bool] = (),
    base_target_texts: Iterable[str] = (),
    oracle_target_texts: Iterable[str] = (),
    base_parent_texts: Iterable[str] = (),
    oracle_parent_texts: Iterable[str] = (),
    text_patch_matches: Iterable[str] = (),
    text_patch_replacements: Iterable[str] = (),
    lowering_rule_ids: Iterable[str] = (),
    base_has_text: bool = False,
    base_has_children: bool = False,
    oracle_has_text: bool = False,
    oracle_has_children: bool = False,
) -> str:
    """Classify deterministic compare-shape-only lanes for one inspected effect row."""
    norm_affecting_title = _normalize_effect_text(affecting_title)
    actions = {action for action in op_actions if action}
    payload_norms = [_normalize_compare_text(text) for text in payload_texts if _normalize_compare_text(text)]
    text_patch_match_texts = [
        text
        for text in text_patch_matches
        if not _is_synthetic_text_patch_selector(text) and _normalize_compare_text(text)
    ]
    text_patch_replacement_texts = [
        text
        for text in text_patch_replacements
        if not _is_synthetic_text_patch_selector(text) and _normalize_compare_text(text)
    ]
    lowering_rules = {rule_id for rule_id in lowering_rule_ids if rule_id}
    resolved = [eid for eid in resolver_eids if eid]
    base_hits = list(base_target_hits)
    oracle_hits = list(oracle_target_hits)
    base_descendants = list(base_descendant_hits)
    oracle_descendants = list(oracle_descendant_hits)
    base_parents = list(base_parent_hits)
    oracle_parents = list(oracle_parent_hits)
    base_target_text_surfaces = tuple(base_target_texts)
    oracle_target_text_surfaces = tuple(oracle_target_texts)
    base_target_norms = [
        _normalize_compare_text(text) for text in base_target_text_surfaces if _normalize_compare_text(text)
    ]
    oracle_target_norms = [
        _normalize_compare_text(text) for text in oracle_target_text_surfaces if _normalize_compare_text(text)
    ]
    base_parent_norms = [
        _normalize_compare_text(text) for text in base_parent_texts if _normalize_compare_text(text)
    ]
    oracle_parent_norms = [
        _normalize_compare_text(text) for text in oracle_parent_texts if _normalize_compare_text(text)
    ]

    if not resolved:
        if (
            actions == {"replace"}
            and (effect_type or "").strip().lower().startswith("substituted for ")
            and "-" in (effect_type or "")
        ):
            return "range_to_container_target_absent"
        return ""
    text_patch_preimage_absent = (
        actions & {"text_replace", "text_repeal"}
        and text_patch_match_texts
        and (base_hits or oracle_hits)
        and (any(base_hits) or any(oracle_hits))
        and (base_target_norms or oracle_target_norms)
        and not any(
            _literal_text_patch_match_present(
                match,
                (*base_target_text_surfaces, *oracle_target_text_surfaces),
            )
            for match in text_patch_match_texts
        )
    )
    if (
        text_patch_preimage_absent
        and "text_replace" in actions
        and lowering_rules & UK_COMPARE_CHAINED_TEXT_REWRITE_RULE_IDS
        and base_hits
        and oracle_hits
        and not any(base_hits)
        and any(oracle_hits)
        and any(
            _literal_text_patch_match_present(replacement, oracle_target_text_surfaces)
            for replacement in text_patch_replacement_texts
        )
    ):
        return "uk_compare_text_patch_preimage_consumed_by_replay_chain"
    if text_patch_preimage_absent and base_hits and oracle_hits and not any(base_hits) and any(oracle_hits):
        return "text_patch_target_absent_from_enacted_source_chain"
    if text_patch_preimage_absent and lowering_rules & UK_COMPARE_TABLE_CELL_TEXT_PATCH_RULE_IDS:
        return "table_cell_text_patch_requires_table_surface"
    if (
        text_patch_preimage_absent
        and actions & {"text_replace", "text_repeal"}
        and (base_hits or oracle_hits)
        and any(base_hits)
        and not any(oracle_hits)
        and (base_parents or oracle_parents)
        and any(base_parents)
        and not any(oracle_parents)
    ):
        return "oracle_missing_live_branch"
    if (
        text_patch_preimage_absent
        and "text_replace" in actions
        and text_patch_replacement_texts
        and any(
            _literal_text_patch_match_present(
                replacement,
                (*base_target_text_surfaces, *oracle_target_text_surfaces),
            )
            for replacement in text_patch_replacement_texts
        )
    ):
        return "text_patch_replacement_present_without_preimage"
    if text_patch_preimage_absent:
        return "text_patch_preimage_absent_from_target_surfaces"
    if (
        "gibraltar" in norm_affecting_title
        and "insert" in actions
        and (oracle_hits or oracle_descendants)
        and not any(oracle_hits)
        and not any(oracle_descendants)
        and (
            (base_parents and any(base_parents))
            or (oracle_parents and any(oracle_parents))
            or (base_hits and any(base_hits))
        )
    ):
        return "territorial_extension_oracle_gap"
    if (
        "gibraltar" in norm_affecting_title
        and actions & {"text_replace", "text_repeal"}
        and (base_hits or oracle_hits)
        and any(base_hits)
        and any(oracle_hits)
        and base_target_norms
        and oracle_target_norms
        and any(base_text == oracle_text for base_text in base_target_norms for oracle_text in oracle_target_norms)
    ):
        return "territorial_extension_oracle_gap"
    if (
        "gibraltar" in norm_affecting_title
        and actions & {"text_replace", "text_repeal"}
        and (oracle_hits or oracle_parents)
        and not any(oracle_hits)
        and ((base_parents and any(base_parents)) or (oracle_parents and any(oracle_parents)))
    ):
        return "territorial_extension_oracle_gap"
    if (
        actions == {"repeal"}
        and (base_hits or oracle_hits)
        and any(base_hits)
        and any(oracle_hits)
        and (base_descendants or oracle_descendants)
        and any(base_descendants)
        and any(oracle_descendants)
    ):
        return "retained_repeal_oracle_branch"
    if (
        actions & {"text_replace", "text_repeal"}
        and (base_hits or oracle_hits)
        and any(base_hits)
        and not any(oracle_hits)
        and (base_parents or oracle_parents)
        and any(base_parents)
        and not any(oracle_parents)
    ):
        return "oracle_missing_live_branch"
    if base_has_children and not base_has_text and oracle_has_text and not oracle_has_children:
        return "collapsed_subtree_oracle_shape"
    if (
        actions & {"text_replace", "text_repeal"}
        and (base_hits or oracle_hits)
        and any(base_hits)
        and any(oracle_hits)
        and (base_descendants or oracle_descendants)
        and not any(base_descendants)
        and any(oracle_descendants)
        and base_has_text
        and oracle_has_text
    ):
        return "collapsed_subtree_oracle_shape"
    if (
        "insert" in actions
        and (base_hits or oracle_hits)
        and not any(base_hits)
        and not any(oracle_hits)
        and ((base_parents and any(base_parents)) or (oracle_parents and any(oracle_parents)))
        and payload_norms
        and oracle_parent_norms
    ):
        for payload in payload_norms:
            if len(payload) < 16:
                continue
            if any(payload in parent for parent in oracle_parent_norms) and not any(
                payload in parent for parent in base_parent_norms
            ):
                return "collapsed_subtree_oracle_shape"
        for eid in resolved:
            leaf = eid.rsplit("-", 1)[-1].lower()
            if len(leaf) < 2:
                continue
            if any(leaf in parent for parent in oracle_parent_norms) and not any(
                leaf in parent for parent in base_parent_norms
            ):
                return "collapsed_subtree_oracle_shape"
    if (
        "insert" in actions
        and (base_hits or oracle_hits)
        and not any(base_hits)
        and not any(oracle_hits)
        and (base_descendants or oracle_descendants)
        and not any(base_descendants)
        and any(oracle_descendants)
    ):
        return "descendant_only_oracle_wrapper"
    if not actions & {"text_replace", "text_repeal", "replace"}:
        return ""
    if (
        (effect_type or "").strip().lower().startswith("substituted for ")
        and "-" in (effect_type or "")
        and actions == {"replace"}
        and (base_hits or oracle_hits)
        and not any(base_hits)
        and not any(oracle_hits)
        and ((base_parents and any(base_parents)) or (oracle_parents and any(oracle_parents)))
    ):
        return "legacy_labeled_oracle_shape"
    return ""


def is_core_uk_effect_compare_candidate(compare_shape_class: str) -> bool:
    """Return True when an inspected UK effect row is not already compare-shape only."""
    return compare_shape_class not in UK_EFFECT_COMPARE_SHAPE_CLASSES


def build_uk_source_adjudication(
    *,
    statute_id: str,
    cutoff_date: str,
    comparison_class: str,
    lineage: Iterable[dict[str, Any]] = (),
) -> SourceAdjudication:
    """Build typed UK source adjudication from a benchmark comparison class."""
    return SourceAdjudication(
        statute_id=statute_id,
        replay_mode="uk_bench",
        cutoff_date=cutoff_date,
        oracle_version_amendment_id="current" if not cutoff_date else cutoff_date,
        oracle_suspect="" if is_core_uk_comparison(comparison_class) else comparison_class,
        lineage=tuple(lineage),
    )


__all__ = [
    "UK_CORE_COMPARISON_CLASSES",
    "UK_EFFECT_COMPARE_SHAPE_CLASSES",
    "UK_EFFECT_SOURCE_PATHOLOGY_CLASSES",
    "UKReplayCompareEIDSets",
    "UKReplayResidualClassification",
    "UK_REPLAY_BUG_ADJUDICATION_KINDS",
    "UK_REPLAY_NONBLOCKING_OBSERVATION_KINDS",
    "UK_REPLAY_SOURCE_SHAPE_ADJUDICATION_KINDS",
    "UK_REPLAY_TEXT_SURFACE_ADJUDICATION_KINDS",
    "build_uk_source_adjudication",
    "classify_uk_effect_compare_shape",
    "classify_uk_effect_source_pathology",
    "classify_uk_current_projection_eid_shape",
    "classify_uk_manual_compile_frontier",
    "classify_uk_replay_adjudication_bucket",
    "classify_uk_replay_residual",
    "classify_uk_bench_comparison",
    "is_core_uk_effect_compare_candidate",
    "is_core_uk_effect_source_candidate",
    "is_core_uk_comparison",
    "normalize_uk_replay_compare_eids",
]
