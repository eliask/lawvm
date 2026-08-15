"""Finland-specific source-normalization kind values.

These kinds are frontend-local and should not live in the shared core enum host.
They are carried through ``SourceNormalizationFact.kind`` as string values.
"""

from __future__ import annotations

from typing import Final

UNNUMBERED_PEER_REPARENT: Final[str] = "unnumbered_peer_reparent"
BASE_TAIL_PROSE_ABSORB: Final[str] = "base_tail_prose_absorb"
BASE_EXPRESSION_PAYLOAD_POSITIONAL_LABEL_UNRESOLVED: Final[str] = (
    "base_expression_payload_positional_label_unresolved"
)
# A separately acquired expression may serialize one FI-shaped paragraph list
# as sibling subsection slots whose prose carries ``a)``/``b)`` markers.  The
# markers are source syntax, not legal addresses; the expression profile may
# parse them into typed paragraph children only after a contiguous source-order
# run proves that they are list markers.
BASE_EXPRESSION_PAYLOAD_FLAT_ITEM_MARKER: Final[str] = (
    "base_expression_payload_flat_item_marker"
)
# A separately acquired expression may keep later numbered moments nested
# inside one paragraph/subparagraph run.  This witness records the bounded
# source-shape parse; FI operation structure remains the legal hierarchy owner.
BASE_EXPRESSION_PAYLOAD_NESTED_NUMERIC_SUBSECTION_SPLIT: Final[str] = (
    "base_expression_payload_nested_numeric_subsection_split"
)
# Finlex can split one numbered formula moment across unlabelled subsection
# slots: the first slot starts with ``1.``, one or more source-language
# continuation slots carry the connective/formula tail, and the next slot
# starts with the exact successor marker.  This is a shared FI source-shape
# repair for native and paired-language bodies, never a Swedish address rule.
BASE_FORMULA_CONTINUATION_SUBSECTION_FOLD: Final[str] = (
    "base_formula_continuation_subsection_fold"
)
FORMULA_CONTINUATION_SUBSECTION_FOLD_RULE_ATTR: Final[str] = (
    "fi_formula_continuation_subsection_fold_v1"
)
EXPRESSION_PAYLOAD_NESTED_NUMERIC_SUBSECTION_SPLIT_RULE_ATTR: Final[str] = (
    "fi_expression_payload_nested_numeric_subsection_split_v1"
)
# A parser-assigned positional label remains a source-order witness in a
# separately acquired expression payload.  The marker is deliberately
# distinct from ``lawvm_source_positional_label`` so replay-history projection
# cannot admit native-FI positional guesses by accident.
EXPRESSION_PAYLOAD_SOURCE_POSITIONAL_WITNESS_ATTR: Final[str] = (
    "lawvm_expression_payload_source_positional_witness"
)
# ``fi_xml_to_ir_node`` may expose an inline numbered point as a sibling for
# native-FI normalization.  This source witness keeps the pre-normalization
# ownership visible to the paired-expression elaboration seam; it is stripped
# before legal-state publication and never serves as a legal address.
FI_EMBEDDED_PARAGRAPH_SPLIT_LABELS_ATTR: Final[str] = (
    "lawvm_fi_embedded_paragraph_split_labels"
)
BASE_DASH_BULLET_ITEM_CONTINUATION: Final[str] = "base_dash_bullet_item_continuation"
BASE_PENAL_SENTENCING_WRAPUP_FOLD: Final[str] = "base_penal_sentencing_wrapup_fold"
BASE_NUM_IN_INTRO_RECOVERED: Final[str] = "base_num_in_intro_recovered"
BASE_NUM_IN_INTRO_MISMATCH: Final[str] = "base_num_in_intro_mismatch"
BASE_DIGIT_RESET_SPLIT: Final[str] = "base_digit_reset_split"
BASE_DUPLICATE_TAIL_SPLIT: Final[str] = "base_duplicate_tail_split"
BASE_DUPLICATE_SIBLING_DROP: Final[str] = "base_duplicate_sibling_drop"
BASE_DUPLICATE_NUM_CONTENT_RECOVERED: Final[str] = "base_duplicate_num_content_recovered"
BASE_DUPLICATE_SUBNUM_CONTENT_RECOVERED: Final[str] = "base_duplicate_subnum_content_recovered"
BASE_INTRO_LIST_RESTART_SPLIT: Final[str] = "base_intro_list_restart_split"
BASE_INTRO_LIST_TAIL_MOMENT_SPLIT: Final[str] = "base_intro_list_tail_moment_split"
INTRO_LIST_TAIL_MOMENT_SPLIT_RULE_ATTR: Final[str] = (
    "fi_intro_list_tail_moment_split_v1"
)
BASE_TREATY_PROTOCOL_MOMENT_SPLIT: Final[str] = "base_treaty_protocol_moment_split"
BASE_SECTION_ITEM_SUBSECTION_FOLD: Final[str] = "base_section_item_subsection_fold"
BASE_TABLE_NOTE_SUBSECTION_FOLD: Final[str] = "base_table_note_subsection_fold"
BASE_DOTTED_PARAGRAPH_SUBSECTION_PROMOTION: Final[str] = "base_dotted_paragraph_subsection_promotion"
BASE_UNNUMBERED_SUBPARAGRAPH_MOMENT_SPLIT: Final[str] = "base_unnumbered_subparagraph_moment_split"
BASE_HEADING_BODY_SUBSECTION_SPLIT: Final[str] = "base_heading_body_subsection_split"
HEADING_BODY_SUBSECTION_SPLIT_RULE_ATTR: Final[str] = "fi_heading_body_subsection_split_v1"
BASE_TABLE_CONTINUATION_SUBSECTION_MERGE: Final[str] = "base_table_continuation_subsection_merge"
TABLE_CONTINUATION_SUBSECTION_MERGE_RULE_ATTR: Final[str] = "fi_table_continuation_subsection_merge_v1"
BASE_TABLE_CONTINUATION_HEADER_REPAIR: Final[str] = "base_table_continuation_header_repair"
TRAILING_CHAPTER_REPARENT: Final[str] = "trailing_chapter_reparent"
# A separately acquired expression may preserve a dotted numbered paragraph
# as a peer carrying its own subparagraph list.  The label is admitted only
# when the parent marker, body ordinal, and para_N source order agree.
DOTTED_NUM_IN_SUBPARAGRAPH_PEER_RULE_ATTR: Final[str] = (
    "fi_dotted_num_in_subparagraph_peer_v1"
)

FINLAND_SOURCE_NORMALIZATION_KINDS: Final[tuple[str, ...]] = (
    UNNUMBERED_PEER_REPARENT,
    BASE_TAIL_PROSE_ABSORB,
    BASE_EXPRESSION_PAYLOAD_POSITIONAL_LABEL_UNRESOLVED,
    BASE_EXPRESSION_PAYLOAD_FLAT_ITEM_MARKER,
    BASE_EXPRESSION_PAYLOAD_NESTED_NUMERIC_SUBSECTION_SPLIT,
    BASE_FORMULA_CONTINUATION_SUBSECTION_FOLD,
    BASE_DASH_BULLET_ITEM_CONTINUATION,
    BASE_NUM_IN_INTRO_RECOVERED,
    BASE_NUM_IN_INTRO_MISMATCH,
    BASE_DIGIT_RESET_SPLIT,
    BASE_DUPLICATE_TAIL_SPLIT,
    BASE_DUPLICATE_SIBLING_DROP,
    BASE_DUPLICATE_NUM_CONTENT_RECOVERED,
    BASE_DUPLICATE_SUBNUM_CONTENT_RECOVERED,
    BASE_INTRO_LIST_RESTART_SPLIT,
    BASE_INTRO_LIST_TAIL_MOMENT_SPLIT,
    BASE_TREATY_PROTOCOL_MOMENT_SPLIT,
    BASE_SECTION_ITEM_SUBSECTION_FOLD,
    BASE_TABLE_NOTE_SUBSECTION_FOLD,
    BASE_DOTTED_PARAGRAPH_SUBSECTION_PROMOTION,
    BASE_UNNUMBERED_SUBPARAGRAPH_MOMENT_SPLIT,
    BASE_HEADING_BODY_SUBSECTION_SPLIT,
    BASE_TABLE_CONTINUATION_SUBSECTION_MERGE,
    BASE_TABLE_CONTINUATION_HEADER_REPAIR,
    TRAILING_CHAPTER_REPARENT,
)
