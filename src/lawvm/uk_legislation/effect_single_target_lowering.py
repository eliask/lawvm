"""Single-target lowering orchestration for UK effect rows."""

from lxml import etree as ET
from dataclasses import dataclass, replace
from typing import Any, Protocol
from collections.abc import Sequence

from lawvm.core.ir import LegalAddress, LegalOperation
from lawvm.core.quirks_disposition import QuirksDisposition
from lawvm.core.semantic_types import FacetKind
from lawvm.core.timeline_addresses import legal_address_identity_token, legal_address_prefix
from lawvm.uk_legislation.canonicalize import uk_is_schedule_address
from lawvm.uk_legislation.effects import UKEffectRecord
from lawvm.uk_legislation.effect_crossheading_prelude import (
    append_crossheading_group_repeal_observation,
    build_crossheading_compound_heading_op,
    build_crossheading_context,
    refine_crossheading_or_heading_facet_target,
    reject_crossheading_source_without_crossheading_target,
    reject_unsupported_crossheading_replace,
)
from lawvm.uk_legislation.effect_lowering_tail import (
    append_unlowered_overlap_substitution_rejection,
)
from lawvm.uk_legislation.effect_payload_normalization import (
    extract_uk_structural_payload_ir,
)
from lawvm.uk_legislation.effect_payload_rejections import (
    reject_missing_structural_payload,
    reject_mixed_heading_structural_insert_missing_payload,
    reject_untyped_foreign_payload_whole_provision_replace,
)
from lawvm.uk_legislation.effect_schedule_lowering import (
    lower_source_range_definition_list_end_schedule_entries,
    try_lower_direct_definition_list_end_schedule_entry,
    try_lower_schedule_list_entry_mutation,
    try_lower_schedule_table_end_rows_insert,
)
from lawvm.uk_legislation.effect_substitution_normalization import (
    UK_SUBSTITUTED_SOURCE_OWNED_INSERT_RULE_IDS,
    lower_substituted_payload_insert_normalization,
)
from lawvm.uk_legislation.effect_operation_finalization import (
    UKFinalizeTargetOperationInput,
    finalize_uk_target_operation,
)
from lawvm.uk_legislation.effect_table_lowering import (
    prepare_table_cell_text_patch_context,
    try_lower_repeal_table_effect,
    try_lower_table_column_entry_omission,
    try_lower_table_column_insert,
    try_lower_table_cell_child_list_insert,
    try_lower_table_note_after_final_paragraph_insert,
    try_lower_table_row_insert,
    try_lower_table_row_replace,
)
from lawvm.uk_legislation.effect_target_prelude import (
    append_target_shape_observations,
    refine_numbered_schedule_entry_repeal_target,
    reject_external_or_partial_whole_act_scope,
    reject_schedule_entry_missing_source,
    reject_structural_pseudo_definition_target,
    reject_unsupported_target_facet,
    resolve_effect_target_context,
)
from lawvm.uk_legislation.effect_text_fragment_lowering import lower_uk_text_fragment_rewrite
from lawvm.uk_legislation.heading_facets import (
    _CROSSHEADING_BEFORE_ANCHOR_REPLACEMENT_RULE,
    _is_heading_only_ref,
)
from lawvm.uk_legislation.lowering_records import (
    _append_uk_effect_lowering_observation,
    _append_uk_effect_lowering_rejection,
)
from lawvm.uk_legislation.nlp_parser import (
    UK_MIXED_BODY_HEADING_INSERT_SPLIT_RULE_ID,
    parse_fragment_substitution_typed,
)
from lawvm.uk_legislation.source_amendment_program_fragments import (
    _fragment_substitution_amendment_program_inserted_parent_child_insert,
    lower_amendment_program_inserted_anchor_structural_insert,
    reject_amendment_program_inserted_parent_structural_insert,
)
from lawvm.uk_legislation.source_definition_fragments import (
    UK_SOURCE_COMPLETE_SECTION_PAYLOAD_STRUCTURAL_RULE_ID,
    parse_uk_appropriate_place_definition_entry,
    lower_metadata_pseudo_definition_entry_insertions,
    lower_metadata_pseudo_definition_entry_range_insertions,
    lower_metadata_pseudo_definition_child_substitution,
    lower_source_carried_definition_child_at_end_insert,
    lower_source_carried_definition_child_text_omission,
    _looks_like_complete_section_payload,
    source_definition_entry_text_fragments,
)
from lawvm.uk_legislation.source_definition_context import (
    refine_source_definition_entry_target,
)
from lawvm.uk_legislation.source_payload_helpers import infer_source_payload_from_target
from lawvm.uk_legislation.source_structural_sibling import lower_source_structural_sibling_insert
from lawvm.uk_legislation.source_text_reclassifications import (
    reclassify_word_level_structural_child_substitution,
    reclassify_word_level_structural_subsection_omission,
)
from lawvm.uk_legislation.substitution_metadata import UKSourceLabelChangingSubstitution
from lawvm.uk_legislation.target_anchors import _fallback_target_eid
from lawvm.uk_legislation.witnesses import UKEffectWitness, UKProvisionExtractionWitness
from lawvm.uk_legislation.xml_helpers import _tag, _text_content

_MIXED_BODY_HEADING_SPLIT_RULE_ID = (
    "uk_effect_mixed_body_heading_substitution_split_text_patch"
)
_UNBOUND_FIFTH_LEVEL_PAYLOAD_REJECTED_RULE_ID = "uk_effect_unbound_fifth_level_payload_rejected"

class _SingleLoweringResult(Protocol):
    @property
    def handled(self) -> bool: ...
    @property
    def op(self) -> LegalOperation | None: ...


class _BatchLoweringResult(Protocol):
    @property
    def handled(self) -> bool: ...

    @property
    def ops(self) -> Sequence[LegalOperation]: ...


def _sole_source_amendment_payload(
    extracted_el: ET._Element | None,
) -> ET._Element | None:
    """Return one source-owned amendment payload nested in a provision.

    The source-selection waist normally exposes the provision element (for
    example ``P1``) and reserves ``payload_extracted_el`` for special shared
    placement recovery.  Table-row selectors, however, need the sole
    ``BlockAmendment``/``InlineAmendment`` child to prove payload ownership and
    recover the parent instruction.  Selecting exactly one nested amendment is
    a structural witness; zero or multiple candidates remain on the existing
    conservative residual path.
    """
    if extracted_el is None:
        return None
    candidates = tuple(
        node
        for node in extracted_el.iter()
        if node is not extracted_el and _tag(node) in {"BlockAmendment", "InlineAmendment"}
    )
    return candidates[0] if len(candidates) == 1 else None


def _append_handled_lowering_op(
    ops: list[LegalOperation],
    result: _SingleLoweringResult,
) -> bool:
    if not result.handled:
        return False
    if result.op is not None:
        ops.append(result.op)
    return True


def _extend_handled_lowering_ops(
    ops: list[LegalOperation],
    result: _BatchLoweringResult,
) -> bool:
    if not result.handled:
        return False
    ops.extend(result.ops)
    return True


@dataclass(frozen=True)
class _ChainedInsertAnchorState:
    preceding_eid: str | None = None
    preceding_eid_source: str = "effect_comments_after_clause"


@dataclass(frozen=True)
class _EffectTargetLoweringInput:
    effect: UKEffectRecord
    effect_type: str
    action: str
    is_word_level: bool
    target_index: int
    target_ref: str
    targets_str: list[str]
    original_targets_str: list[str]
    label_changing_substitutions: tuple[UKSourceLabelChangingSubstitution, ...]
    replacement_leaf_override: str | None
    replacement_leaf_kind: str | None
    source_parent_substitution_range_payload: dict[str, Any] | None
    source_parent_at_end_added_payload: dict[str, Any] | None
    source_replaced_sibling_count: int | None
    mixed_heading_source_ref_by_target: dict[str, str]
    use_metadata_fallback: bool
    allow_payload_identity_synthesis: bool
    sequence: int
    existing_ops_count: int
    effect_witness: UKEffectWitness
    extraction_witness: UKProvisionExtractionWitness
    extracted_el: ET._Element | None
    payload_extracted_el: ET._Element | None
    extracted_text: str | None
    lowering_extracted_text: str | None
    source_root: ET._Element | None
    chained_insert_anchor: _ChainedInsertAnchorState
    lowering_rejections_out: list[dict[str, Any]] | None
    structured_crossheading_op_built: bool = False
    # True when the affecting Act's XML was a PDF-only metadata stub (no
    # extractable body); routes a resulting missing-payload rejection to the
    # typed PDF-only affecting-source pathology instead of the generic gate.
    source_metadata_only: bool = False


@dataclass(frozen=True)
class _EffectTargetLoweringResult:
    ops: list[LegalOperation]
    chained_insert_anchor: _ChainedInsertAnchorState
    unlowered_overlap_target: str = ""
    unlowered_overlap_reason: str = ""


def _lower_effect_target(ctx: _EffectTargetLoweringInput) -> _EffectTargetLoweringResult:
    effect = ctx.effect
    effect_type = ctx.effect_type
    action = ctx.action
    t_str = ctx.target_ref
    extracted_el = ctx.extracted_el
    payload_extracted_el = (
        ctx.payload_extracted_el
        if ctx.payload_extracted_el is not None
        else extracted_el
    )
    extracted_text = ctx.extracted_text
    lowering_rejections_out = ctx.lowering_rejections_out
    target_ops: list[LegalOperation] = []
    unchanged = _EffectTargetLoweringResult(
        ops=target_ops,
        chained_insert_anchor=ctx.chained_insert_anchor,
    )

    if reject_unsupported_target_facet(
        effect=effect,
        action=action,
        t_str=t_str,
        target_candidate_count=len(ctx.targets_str),
        structured_crossheading_op_built=ctx.structured_crossheading_op_built,
        extracted_el=extracted_el,
        extracted_text=extracted_text,
        source_root=ctx.source_root,
        lowering_rejections_out=lowering_rejections_out,
    ):
        return unchanged
    target_context = resolve_effect_target_context(
        effect=effect,
        action=action,
        is_word_level=ctx.is_word_level,
        t_str=t_str,
        target_index=ctx.target_index,
        label_changing_substitutions=ctx.label_changing_substitutions,
        replacement_leaf_override=ctx.replacement_leaf_override,
        replacement_leaf_kind=ctx.replacement_leaf_kind,
        source_parent_substitution_range_payload=ctx.source_parent_substitution_range_payload,
        extracted_el=extracted_el,
        extracted_text=extracted_text,
        lowering_rejections_out=lowering_rejections_out,
    )
    heading_facet_target = target_context.heading_facet_target
    target = target_context.target
    payload_match_target = target_context.payload_match_target
    label_changing_substitution = target_context.label_changing_substitution
    target_replacement_leaf_override = target_context.target_replacement_leaf_override
    target_replacement_leaf_kind = target_context.target_replacement_leaf_kind
    flat_p1para_schedule_insert_lowered = False
    append_target_shape_observations(
        effect=effect,
        t_str=t_str,
        target=target,
        extracted_el=extracted_el,
        extracted_text=extracted_text,
        lowering_rejections_out=lowering_rejections_out,
    )
    target = refine_numbered_schedule_entry_repeal_target(
        effect=effect,
        action=action,
        t_str=t_str,
        target=target,
        extracted_el=extracted_el,
        extracted_text=extracted_text,
        lowering_rejections_out=lowering_rejections_out,
    )
    metadata_pseudo_definition_child = lower_metadata_pseudo_definition_child_substitution(
        effect=effect,
        action=action,
        target=target,
        target_ref=t_str,
        extracted_el=extracted_el,
        extracted_text=extracted_text,
        lowering_rejections_out=lowering_rejections_out,
    )
    if metadata_pseudo_definition_child is not None:
        target = metadata_pseudo_definition_child.target
        payload_match_target = target
    metadata_pseudo_definition_entry = lower_metadata_pseudo_definition_entry_insertions(
        effect=effect,
        action=action,
        target=target,
        target_ref=t_str,
        extracted_el=extracted_el,
        extracted_text=extracted_text,
        lowering_rejections_out=lowering_rejections_out,
    )
    if metadata_pseudo_definition_entry is not None:
        target = metadata_pseudo_definition_entry.target
        payload_match_target = target
    metadata_pseudo_definition_range = lower_metadata_pseudo_definition_entry_range_insertions(
        effect=effect,
        action=action,
        target=target,
        target_ref=t_str,
        extracted_el=extracted_el,
        extracted_text=extracted_text,
        lowering_rejections_out=lowering_rejections_out,
    )
    if metadata_pseudo_definition_range is not None:
        target = metadata_pseudo_definition_range.target
        payload_match_target = target
        source_range_definition_list_end = lower_source_range_definition_list_end_schedule_entries(
            effect=effect,
            metadata_pseudo_definition_range=metadata_pseudo_definition_range,
            sequence=ctx.sequence,
            effect_witness=ctx.effect_witness,
            extraction_witness=ctx.extraction_witness,
            original_targets_str=ctx.original_targets_str,
            t_str=t_str,
        )
        _extend_handled_lowering_ops(target_ops, source_range_definition_list_end)
    crossheading_context = build_crossheading_context(
        effect=effect,
        action=action,
        t_str=t_str,
        target=target,
        extracted_el=extracted_el,
        extracted_text=extracted_text,
        source_root=ctx.source_root,
    )
    crossheading_replacement_text = crossheading_context.replacement_text
    crossheading_replacement_rule_id = crossheading_context.replacement_rule_id
    crossheading_text_patch_fragment = crossheading_context.text_patch_fragment
    # Existing cross-heading beginning/end insertions are heading-facet text
    # patches, not schedule/list structural inserts.  Carry the typed facet
    # status into the lowerers that run before the final refinement so generic
    # entry-insertion selectors cannot claim the source payload.
    if crossheading_text_patch_fragment is not None and action == "insert":
        heading_facet_target = True
    crossheading_compound_heading_text = crossheading_context.compound_heading_text
    crossheading_group_repeal_selector = crossheading_context.group_repeal_selector
    repeal_table_effect = try_lower_repeal_table_effect(
        effect=effect,
        t_str=t_str,
        target=target,
        extracted_el=extracted_el,
        extracted_text=extracted_text,
        source_root=ctx.source_root,
        sequence=ctx.sequence,
        effect_witness=ctx.effect_witness,
        extraction_witness=ctx.extraction_witness,
        original_targets_str=ctx.original_targets_str,
        lowering_rejections_out=lowering_rejections_out,
    )
    if _extend_handled_lowering_ops(target_ops, repeal_table_effect):
        return unchanged
    if reject_unsupported_crossheading_replace(
        effect=effect,
        action=action,
        t_str=t_str,
        context=crossheading_context,
        extracted_el=extracted_el,
        extracted_text=extracted_text,
        lowering_rejections_out=lowering_rejections_out,
    ):
        return unchanged
    if reject_crossheading_source_without_crossheading_target(
        effect=effect,
        action=action,
        t_str=t_str,
        extracted_el=extracted_el,
        extracted_text=extracted_text,
        lowering_rejections_out=lowering_rejections_out,
    ):
        return unchanged
    if reject_schedule_entry_missing_source(
        effect=effect,
        effect_type=effect_type,
        action=action,
        t_str=t_str,
        target=target,
        extracted_el=extracted_el,
        extracted_text=extracted_text,
        lowering_rejections_out=lowering_rejections_out,
    ):
        return unchanged
    if (
        metadata_pseudo_definition_entry is None
        and metadata_pseudo_definition_range is None
        and reject_structural_pseudo_definition_target(
            effect=effect,
            action=action,
            t_str=t_str,
            target=target,
            extracted_el=extracted_el,
            extracted_text=extracted_text,
            lowering_rejections_out=lowering_rejections_out,
        )
    ):
        return unchanged

    # Source formulas that name a definition entry and edit quoted text inside
    # it must bypass the schedule-list structural lowerer below.  This is a
    # source-plane classification only; replay still proves the live entry and
    # preimage before mutating legal state.
    source_definition_text_fragments = source_definition_entry_text_fragments(
        effect_type=effect_type,
        extracted_text=extracted_text,
        source_root=ctx.source_root,
        extracted_el=extracted_el,
    )
    complete_section_source_text = ctx.lowering_extracted_text or extracted_text or ""
    if _looks_like_complete_section_payload(complete_section_source_text):
        _append_uk_effect_lowering_observation(
            lowering_rejections_out,
            rule_id=UK_SOURCE_COMPLETE_SECTION_PAYLOAD_STRUCTURAL_RULE_ID,
            family="source_context_elaboration",
            reason_code="complete_section_payload_kept_structural",
            reason=(
                "The extracted source child carries a complete numbered section "
                "payload; it remains owned by structural replacement even when a "
                "nearby parent definition formula could otherwise attract it into "
                "the leaf definition-entry lane."
            ),
            effect=effect,
            extracted_el=extracted_el,
            extracted_text=complete_section_source_text,
            detail={
                "target": legal_address_identity_token(target),
                "source_shape": "complete_numbered_section_payload",
                "strict_disposition": "record",
                "quirks_disposition": QuirksDisposition.RECORD,
            },
        )
    if crossheading_compound_heading_text is not None:
        target_ops.append(
            build_crossheading_compound_heading_op(
                effect=effect,
                t_str=t_str,
                target=target,
                replacement_text=crossheading_compound_heading_text,
                sequence=ctx.sequence,
                effect_witness=ctx.effect_witness,
                extraction_witness=ctx.extraction_witness,
                original_targets_str=ctx.original_targets_str,
                extracted_el=extracted_el,
                extracted_text=extracted_text,
                lowering_rejections_out=lowering_rejections_out,
            )
        )
    schedule_table_end_rows = try_lower_schedule_table_end_rows_insert(
        effect=effect,
        action=action,
        t_str=t_str,
        target=target,
        heading_facet_target=heading_facet_target,
        extracted_el=extracted_el,
        extracted_text=extracted_text,
        sequence=ctx.sequence,
        effect_witness=ctx.effect_witness,
        extraction_witness=ctx.extraction_witness,
        original_targets_str=ctx.original_targets_str,
        lowering_rejections_out=lowering_rejections_out,
    )
    if _append_handled_lowering_op(target_ops, schedule_table_end_rows):
        return unchanged
    direct_definition_list_end = try_lower_direct_definition_list_end_schedule_entry(
        effect=effect,
        action=action,
        t_str=t_str,
        target=target,
        heading_facet_target=heading_facet_target,
        extracted_el=extracted_el,
        extracted_text=extracted_text,
        sequence=ctx.sequence,
        effect_witness=ctx.effect_witness,
        extraction_witness=ctx.extraction_witness,
        original_targets_str=ctx.original_targets_str,
        lowering_rejections_out=lowering_rejections_out,
    )
    if _extend_handled_lowering_ops(target_ops, direct_definition_list_end):
        return unchanged
    if not source_definition_text_fragments:
        schedule_list_entry = try_lower_schedule_list_entry_mutation(
            effect=effect,
            action=action,
            effect_type=effect_type,
            t_str=t_str,
            target=target,
            heading_facet_target=heading_facet_target,
            extracted_el=extracted_el,
            extracted_text=extracted_text,
            source_root=ctx.source_root,
            sequence=ctx.sequence,
            effect_witness=ctx.effect_witness,
            extraction_witness=ctx.extraction_witness,
            original_targets_str=ctx.original_targets_str,
            lowering_rejections_out=lowering_rejections_out,
        )
        if _extend_handled_lowering_ops(target_ops, schedule_list_entry):
            return unchanged
    # Table selectors may need the owning source instruction when the
    # extraction waist handed us only a BlockAmendment payload fragment.  The
    # compiler's typed augmentation keeps the raw fragment in the witness;
    # this text is used only to classify a source-owned table shape.
    table_selector_text = ctx.lowering_extracted_text or extracted_text
    table_column_insert = try_lower_table_column_insert(
        effect=effect,
        action=action,
        t_str=t_str,
        target=target,
        extracted_el=extracted_el,
        extracted_text=table_selector_text,
        source_root=ctx.source_root,
        sequence=ctx.sequence,
        effect_witness=ctx.effect_witness,
        extraction_witness=ctx.extraction_witness,
        original_targets_str=ctx.original_targets_str,
        lowering_rejections_out=lowering_rejections_out,
    )
    if _append_handled_lowering_op(target_ops, table_column_insert):
        return unchanged
    table_note_after_final_paragraph = try_lower_table_note_after_final_paragraph_insert(
        effect=effect,
        action=action,
        t_str=t_str,
        target=target,
        extracted_el=extracted_el,
        extracted_text=extracted_text,
        sequence=ctx.sequence,
        effect_witness=ctx.effect_witness,
        extraction_witness=ctx.extraction_witness,
        original_targets_str=ctx.original_targets_str,
        lowering_rejections_out=lowering_rejections_out,
    )
    if _append_handled_lowering_op(target_ops, table_note_after_final_paragraph):
        return unchanged
    # Keep the row payload parser on the extracted child text.  The augmented
    # instruction context is evidence for recognition, but including it in the
    # selector's payload span would smuggle the parent legal formula into the
    # inserted cell.  The row selector itself recovers and records the owning
    # source parent from ``source_root`` when the child is a carried fragment.
    table_row_payload_el = payload_extracted_el
    if table_row_payload_el is None:
        table_row_payload_el = _sole_source_amendment_payload(extracted_el)
    if table_row_payload_el is None:
        table_row_payload_el = extracted_el
    table_row_insert = try_lower_table_row_insert(
        effect=effect,
        action=action,
        t_str=t_str,
        target=target,
        # The source-selection waist carries both the provision element and
        # the typed amendment payload.  Row selectors must see the payload
        # element so they can prove its owned shape and recover the parent
        # instruction from ``source_root``; passing only the provision here
        # makes a valid carried BlockAmendment look like an unsupported flat
        # provision and silently withholds the operation.
        extracted_el=table_row_payload_el,
        extracted_text=extracted_text,
        source_root=ctx.source_root,
        sequence=ctx.sequence,
        effect_witness=ctx.effect_witness,
        extraction_witness=ctx.extraction_witness,
        original_targets_str=ctx.original_targets_str,
        lowering_rejections_out=lowering_rejections_out,
    )
    if _append_handled_lowering_op(target_ops, table_row_insert):
        return unchanged
    table_row_replace = try_lower_table_row_replace(
        effect=effect,
        action=action,
        t_str=t_str,
        target=target,
        extracted_el=extracted_el,
        extracted_text=table_selector_text,
        source_root=ctx.source_root,
        sequence=ctx.sequence,
        effect_witness=ctx.effect_witness,
        extraction_witness=ctx.extraction_witness,
        original_targets_str=ctx.original_targets_str,
        lowering_rejections_out=lowering_rejections_out,
    )
    if _append_handled_lowering_op(target_ops, table_row_replace):
        return unchanged
    table_column_entry_omission = try_lower_table_column_entry_omission(
        effect=effect,
        t_str=t_str,
        target=target,
        extracted_el=extracted_el,
        extracted_text=table_selector_text,
        source_root=ctx.source_root,
        sequence=ctx.sequence,
        effect_witness=ctx.effect_witness,
        extraction_witness=ctx.extraction_witness,
        original_targets_str=ctx.original_targets_str,
        lowering_rejections_out=lowering_rejections_out,
    )
    if _extend_handled_lowering_ops(target_ops, table_column_entry_omission):
        return unchanged
    table_cell_child_list_insert = try_lower_table_cell_child_list_insert(
        effect=effect,
        action=action,
        t_str=t_str,
        target=target,
        extracted_el=extracted_el,
        extracted_text=table_selector_text,
        source_root=ctx.source_root,
        sequence=ctx.sequence,
        effect_witness=ctx.effect_witness,
        extraction_witness=ctx.extraction_witness,
        original_targets_str=ctx.original_targets_str,
        lowering_rejections_out=lowering_rejections_out,
    )
    if _append_handled_lowering_op(target_ops, table_cell_child_list_insert):
        return unchanged
    table_cell_context = prepare_table_cell_text_patch_context(
        effect=effect,
        t_str=t_str,
        target=target,
        extracted_el=extracted_el,
        extracted_text=table_selector_text,
        source_root=ctx.source_root,
        lowering_rejections_out=lowering_rejections_out,
    )
    table_cell_selector = table_cell_context.table_cell_selector
    selector_rule_id = table_cell_context.selector_rule_id
    source_carried_table_entry_paragraph_substitution = (
        table_cell_context.source_carried_table_entry_paragraph_substitution
    )
    target = table_cell_context.target
    if table_cell_context.handled:
        return unchanged
    target = refine_crossheading_or_heading_facet_target(
        effect=effect,
        t_str=t_str,
        target=target,
        heading_facet_target=heading_facet_target,
        crossheading_replacement_text=crossheading_replacement_text,
        crossheading_replacement_observation_rule_id=(
            crossheading_context.replacement_observation_rule_id
        ),
        crossheading_replacement_reason_code=crossheading_context.replacement_reason_code,
        crossheading_replacement_reason=crossheading_context.replacement_reason,
        crossheading_text_patch_fragment=crossheading_text_patch_fragment,
        extracted_el=extracted_el,
        source_root=ctx.source_root,
        extracted_text=extracted_text,
        lowering_rejections_out=lowering_rejections_out,
    )
    if reject_external_or_partial_whole_act_scope(
        effect=effect,
        action=action,
        effect_type=effect_type,
        t_str=t_str,
        target=target,
        extracted_el=extracted_el,
        extracted_text=extracted_text,
        lowering_rejections_out=lowering_rejections_out,
    ):
        return unchanged

    # A P4 child may repeat an ``appropriate place`` phrase while its parent
    # carries the actual amendment context.  Treating that child as an
    # independent typed insertion would bypass the anchor-claim gate.  Parse
    # only to classify the source residual; replay remains blocked until an
    # enclosing source rule supplies a validated placement claim.
    if action == "insert" and extracted_el is not None and _tag(extracted_el) == "P4":
        p4_source_text = " ".join(
            part
            for part in (
                extracted_text or "",
                _text_content(extracted_el),
            )
            if part
        )
        if parse_uk_appropriate_place_definition_entry(p4_source_text) is not None:
            append_unlowered_overlap_substitution_rejection(
                lowering_rejections_out,
                effect=effect,
                extracted_el=extracted_el,
                extracted_text=extracted_text,
                effect_type=effect_type,
                original_targets_str=ctx.original_targets_str,
                target_candidate_count=len(ctx.targets_str),
                unlowered_overlap_substitution_targets=[t_str],
                unlowered_overlap_substitution_reason=(
                    "appropriate_place_definition_entry_requires_anchor_claim"
                ),
                source_root=ctx.source_root,
            )
            return unchanged
    structural_payload = extract_uk_structural_payload_ir(
        effect=effect,
        action=action,
        target_ref=t_str,
        target=target,
        payload_match_target=payload_match_target,
        extracted_el=payload_extracted_el,
        extracted_text=extracted_text,
        fallback_target_eid=_fallback_target_eid,
        lowering_rejections_out=lowering_rejections_out,
    )
    content_ir = structural_payload.content_ir
    actual_el = structural_payload.actual_el
    flat_p1para_schedule_insert_lowered = (
        structural_payload.flat_p1para_schedule_insert_lowered
    )
    source_structural_payload_matches_target = (
        structural_payload.source_structural_payload_matches_target
    )
    # ── D1: block untyped foreign-payload whole-provision clobbers (#211/#219) ──
    # A whole-section/subsection REPLACE compiled from an untyped (Type="")
    # feed row whose action was INFERRED (not derived from the effect type)
    # and whose structural payload extraction found NO source node matching
    # the target (``content_ir is None and actual_el is None`` →
    # ``source_structural_payload_matches_target`` is necessarily False). Left
    # to run, ``infer_source_payload_from_target`` below reuses the ENTIRE
    # affecting schedule ``extracted_text`` (e.g. CRoW 2000 Sch. 9 para. 1's
    # substituted s. 28 of the Wildlife & Countryside Act 1981, ~41 kB
    # identical across NPACA 1949 ss. 16/103/106/107) as the section body,
    # deleting every real subsection eId. The source carries no payload FOR
    # this target, so replacing a live provision with the affecting schedule
    # text is definitionally a clobber. Genuine untyped substitutions
    # (s. 20(2)/(3): real P2 payload, ``source_structural_payload_matches_target``
    # True) are untouched. Mirrors Fable's empty-payload Cause-1 block, keyed
    # on the foreign-payload signal.
    # The false-positive guard: a row whose extracted source parses into
    # text-patch fragments (``after "X" there is inserted "Y"`` / ``for "X"
    # substitute "Y"`` quoted-anchor word edits) is NOT a whole-body clobber —
    # its ``action="replace"`` is a placeholder the downstream text-fragment
    # lane (``lower_uk_text_fragment_rewrite``) splits into TEXT_PATCH ops. The
    # genuine 41 kB clobber's extracted text is flat structural body prose that
    # parses into ZERO fragments (``infer_source_payload_from_target`` reuses
    # the whole body). Only whole-body-fallback rows may reach the D1 block.
    source_routes_to_text_patch = bool(
        parse_fragment_substitution_typed(" ".join((extracted_text or "").split()))
    )
    if reject_untyped_foreign_payload_whole_provision_replace(
        effect=effect,
        effect_type=effect_type,
        action=action,
        t_str=t_str,
        target=target,
        structural_extraction_found_source_node=(
            structural_payload.content_ir is not None
            or structural_payload.actual_el is not None
        ),
        source_structural_payload_matches_target=source_structural_payload_matches_target,
        source_routes_to_text_patch=source_routes_to_text_patch,
        extracted_el=extracted_el,
        extracted_text=extracted_text,
        lowering_rejections_out=lowering_rejections_out,
    ):
        return unchanged
    if (
        action == "insert"
        and content_ir is not None
        and str(content_ir.get("kind") or "").lower() in {"schedule", "irnodekind.schedule"}
        and len(target.path) > 1
        and uk_is_schedule_address(target)
    ):
        original_target = target
        # Retarget to the schedule root, preserving the ``supplements`` compartment
        # selector so the truncated address stays in the schedule lane by ``root``
        # rather than falling back to the path sniff (§5.3 / §7 delta #6).
        target = replace(
            target,
            path=target.path[:1],
            special=None,
            ordinals=tuple(
                (index, ordinal)
                for index, ordinal in target.ordinals
                if index < 1
            ),
        )
        payload_match_target = target
        _append_uk_effect_lowering_observation(
            lowering_rejections_out,
            rule_id="uk_effect_source_schedule_parent_payload_retargeted",
            family="payload_normalization",
            reason_code="inserted_schedule_parent_payload_claims_feed_descendant",
            reason=(
                "UK source payload contains an explicit Schedule wrapper while "
                "the effect-feed target points at a descendant; lowering targets "
                "the source-claimed schedule shell instead of replaying the "
                "descendant at an unsafe fallback location."
            ),
            effect=effect,
            extracted_el=extracted_el,
            extracted_text=extracted_text,
            detail={
                "target_ref": t_str,
                "original_target": legal_address_identity_token(original_target),
                "target": legal_address_identity_token(target),
            },
        )

    if reject_mixed_heading_structural_insert_missing_payload(
        effect=effect,
        t_str=t_str,
        mixed_heading_source_ref_by_target=ctx.mixed_heading_source_ref_by_target,
        content_ir=content_ir,
        extracted_el=extracted_el,
        extracted_text=extracted_text,
        lowering_rejections_out=lowering_rejections_out,
    ):
        return unchanged

    if content_ir is None and not structural_payload.unbound_p5:
        content_ir = infer_source_payload_from_target(
            target=target,
            extracted_text=extracted_text,
            effect_id=effect.effect_id,
            use_metadata_fallback=(
                ctx.use_metadata_fallback and not _is_heading_only_ref(t_str)
            ),
        )

    if reject_missing_structural_payload(
        effect=effect,
        action=action,
        t_str=t_str,
        extracted_el=extracted_el,
        extracted_text=extracted_text,
        use_metadata_fallback=ctx.use_metadata_fallback,
        source_metadata_only=ctx.source_metadata_only,
        lowering_rejections_out=lowering_rejections_out,
    ):
        return unchanged

    curr_action = action
    fragment_subs: list[dict[str, str]] | None = None
    # Text-level fields (populated for text_replace / text_repeal ops)
    op_text_match: str | None = None
    op_text_replacement: str | None = None
    op_text_occurrence: int = 0
    op_text_end_occurrence: int = 0
    source_definition_fragment_base_target: LegalAddress | None = None
    if source_definition_text_fragments:
        curr_action = "text_replace"
        content_ir = None
        fragment_subs = [dict(fragment) for fragment in source_definition_text_fragments]
        source_definition_fragment_base_target = target
        for fragment in fragment_subs:
            target = refine_source_definition_entry_target(
                effect=effect,
                target=target,
                fragment=fragment,
                target_ref=t_str,
                extracted_el=extracted_el,
                extracted_text=extracted_text,
                lowering_rejections_out=lowering_rejections_out,
            )
        op_text_match = fragment_subs[0]["original"]
        op_text_replacement = fragment_subs[0]["replacement"]
        for fragment in fragment_subs:
            _append_uk_effect_lowering_observation(
                lowering_rejections_out,
                rule_id=str(fragment.get("rule_id") or "unknown"),
                family="source_definition_entry_elaboration",
                reason_code="source_definition_entry_text_anchor_resolved",
                reason=(
                    "The affecting source explicitly names a definition entry and "
                    "its quoted text anchor. Lowering emits a bounded definition "
                    "text selector before the schedule-list structural lane; replay "
                    "must prove the unique live entry and preimage."
                ),
                effect=effect,
                extracted_el=extracted_el,
                extracted_text=extracted_text,
                detail={
                    "target_ref": t_str,
                    "target": legal_address_identity_token(target),
                    "source_definition_term": str(
                        fragment.get("source_definition_term") or ""
                    ),
                    "source_definition_anchor": str(
                        fragment.get("source_definition_anchor") or ""
                    ),
                    "text_match": str(fragment.get("original") or ""),
                    "replacement": str(fragment.get("replacement") or ""),
                },
            )
    elif crossheading_group_repeal_selector is not None:
        curr_action = "repeal"
        content_ir = None
        append_crossheading_group_repeal_observation(
            effect=effect,
            crossheading_group_repeal_selector=crossheading_group_repeal_selector,
            extracted_el=extracted_el,
            extracted_text=extracted_text,
            lowering_rejections_out=lowering_rejections_out,
        )
    elif crossheading_replacement_text is not None:
        curr_action = "text_replace"
        content_ir = None
        op_text_match = "TEXT_ALL"
        op_text_replacement = crossheading_replacement_text
        fragment_subs = [
            {
                "original": "TEXT_ALL",
                "replacement": crossheading_replacement_text,
                "rule_id": (
                    crossheading_replacement_rule_id
                    or _CROSSHEADING_BEFORE_ANCHOR_REPLACEMENT_RULE
                ),
            }
        ]
    elif crossheading_text_patch_fragment is not None:
        curr_action = "text_replace"
        content_ir = None
        fragment_subs = [crossheading_text_patch_fragment]
        op_text_match = crossheading_text_patch_fragment["original"]
        op_text_replacement = crossheading_text_patch_fragment["replacement"]
    elif metadata_pseudo_definition_child is not None:
        curr_action = "text_replace"
        content_ir = None
        fragment_subs = [metadata_pseudo_definition_child.fragment]
        op_text_match = metadata_pseudo_definition_child.op_text_match
        op_text_replacement = metadata_pseudo_definition_child.op_text_replacement
    elif metadata_pseudo_definition_entry is not None:
        curr_action = "text_replace"
        content_ir = None
        fragment_subs = list(metadata_pseudo_definition_entry.fragments)
        op_text_match = fragment_subs[0]["original"]
        op_text_replacement = fragment_subs[0]["replacement"]
    elif metadata_pseudo_definition_range is not None:
        if metadata_pseudo_definition_range.fragments:
            curr_action = "text_replace"
            content_ir = None
            fragment_subs = list(metadata_pseudo_definition_range.fragments)
            op_text_match = fragment_subs[0]["original"]
            op_text_replacement = fragment_subs[0]["replacement"]
        else:
            curr_action = ""
            content_ir = None
    substitution_insert_normalization = lower_substituted_payload_insert_normalization(
        effect=effect,
        curr_action=curr_action,
        original_target_refs=ctx.original_targets_str,
        target_index=ctx.target_index,
        target_ref=t_str,
        target=target,
        content_ir=content_ir,
        source_replaced_sibling_count=ctx.source_replaced_sibling_count,
        source_payload_actual_el=actual_el,
        extracted_el=extracted_el,
        extracted_text=extracted_text,
        lowering_rejections_out=lowering_rejections_out,
    )
    curr_action = substitution_insert_normalization.curr_action
    # When the substitution normalization promotes to an after-anchor insert it
    # also supplies a concrete anchor eId derived from the numeric-stem sibling.
    # Thread it forward so finalize_uk_target_operation uses the correct anchor.
    if substitution_insert_normalization.anchor_preceding_eid is not None:
        chained_insert_anchor_override: _ChainedInsertAnchorState | None = (
            _ChainedInsertAnchorState(
                preceding_eid=substitution_insert_normalization.anchor_preceding_eid,
                preceding_eid_source=substitution_insert_normalization.anchor_preceding_eid_source,
            )
        )
    else:
        chained_insert_anchor_override = None

    structural_sibling_insert = lower_source_structural_sibling_insert(
        effect=effect,
        effect_type=effect_type,
        curr_action=curr_action,
        target=target,
        content_ir=content_ir,
        target_ref=t_str,
        extracted_el=extracted_el,
        extracted_text=extracted_text,
        lowering_rejections_out=lowering_rejections_out,
    )
    target = structural_sibling_insert.target
    content_ir = structural_sibling_insert.content_ir
    structural_sibling_insert_detail = structural_sibling_insert.detail
    if (
        structural_sibling_insert_detail is None
        and substitution_insert_normalization.witness_rule_id
        in UK_SUBSTITUTED_SOURCE_OWNED_INSERT_RULE_IDS
    ):
        structural_sibling_insert_detail = {
            "source_rule_id": substitution_insert_normalization.witness_rule_id
        }

    amendment_program_inserted_parent_child_insert = (
        _fragment_substitution_amendment_program_inserted_parent_child_insert(
            extracted_text=extracted_text,
            target=target,
        )
    )
    amendment_program_inserted_anchor_insert_applied = False
    if amendment_program_inserted_parent_child_insert is None:
        amendment_program_inserted_anchor_insert = (
            lower_amendment_program_inserted_anchor_structural_insert(
                effect=effect,
                curr_action=curr_action,
                target=target,
                content_ir=content_ir,
                target_ref=t_str,
                extracted_el=extracted_el,
                extracted_text=extracted_text,
                lowering_rejections_out=lowering_rejections_out,
            )
        )
        target = amendment_program_inserted_anchor_insert.target
        content_ir = amendment_program_inserted_anchor_insert.content_ir
        amendment_program_inserted_anchor_insert_applied = (
            amendment_program_inserted_anchor_insert.applied
        )
    if (
        amendment_program_inserted_parent_child_insert is None
        and not amendment_program_inserted_anchor_insert_applied
        and reject_amendment_program_inserted_parent_structural_insert(
            effect=effect,
            curr_action=curr_action,
            target=target,
            target_ref=t_str,
            extracted_el=extracted_el,
            extracted_text=extracted_text,
            lowering_rejections_out=lowering_rejections_out,
        )
    ):
        return unchanged

    structural_omission_reclassification = reclassify_word_level_structural_subsection_omission(
        effect=effect,
        curr_action=curr_action,
        content_ir=content_ir,
        target=target,
        target_ref=t_str,
        extracted_el=extracted_el,
        extracted_text=extracted_text,
        lowering_rejections_out=lowering_rejections_out,
    )
    curr_action = structural_omission_reclassification.curr_action
    content_ir = structural_omission_reclassification.content_ir
    structural_child_substitution_reclassification = (
        reclassify_word_level_structural_child_substitution(
            effect=effect,
            curr_action=curr_action,
            content_ir=content_ir,
            target=target,
            target_ref=t_str,
            extracted_el=extracted_el,
            extracted_text=extracted_text,
            lowering_rejections_out=lowering_rejections_out,
        )
    )
    curr_action = structural_child_substitution_reclassification.curr_action
    content_ir = structural_child_substitution_reclassification.content_ir
    if structural_child_substitution_reclassification.target is not None:
        target = structural_child_substitution_reclassification.target

    definition_child_text_omission_lowering = lower_source_carried_definition_child_text_omission(
        effect=effect,
        curr_action=curr_action,
        content_ir=content_ir,
        fragment_subs=fragment_subs,
        op_text_match=op_text_match,
        op_text_replacement=op_text_replacement,
        target=target,
        target_ref=t_str,
        extracted_el=extracted_el,
        source_root=ctx.source_root,
        extracted_text=extracted_text,
        lowering_rejections_out=lowering_rejections_out,
    )
    target = definition_child_text_omission_lowering.target
    curr_action = definition_child_text_omission_lowering.curr_action
    content_ir = definition_child_text_omission_lowering.content_ir
    fragment_subs = definition_child_text_omission_lowering.fragment_subs
    op_text_match = definition_child_text_omission_lowering.op_text_match
    op_text_replacement = definition_child_text_omission_lowering.op_text_replacement

    definition_child_at_end_insert_lowering = lower_source_carried_definition_child_at_end_insert(
        effect=effect,
        curr_action=curr_action,
        content_ir=content_ir,
        fragment_subs=fragment_subs,
        op_text_match=op_text_match,
        op_text_replacement=op_text_replacement,
        target=target,
        target_ref=t_str,
        extracted_el=extracted_el,
        source_root=ctx.source_root,
        extracted_text=extracted_text,
        lowering_rejections_out=lowering_rejections_out,
    )
    target = definition_child_at_end_insert_lowering.target
    curr_action = definition_child_at_end_insert_lowering.curr_action
    content_ir = definition_child_at_end_insert_lowering.content_ir
    fragment_subs = definition_child_at_end_insert_lowering.fragment_subs
    op_text_match = definition_child_at_end_insert_lowering.op_text_match
    op_text_replacement = definition_child_at_end_insert_lowering.op_text_replacement

    text_fragment_lowering = lower_uk_text_fragment_rewrite(
        effect=effect,
        effect_type=effect_type,
        curr_action=curr_action,
        content_ir=content_ir,
        fragment_subs=fragment_subs,
        op_text_match=op_text_match,
        op_text_replacement=op_text_replacement,
        op_text_occurrence=op_text_occurrence,
        op_text_end_occurrence=op_text_end_occurrence,
        target=target,
        target_ref=t_str,
        targets_str=ctx.targets_str,
        is_word_level=ctx.is_word_level,
        heading_facet_target=heading_facet_target,
        source_structural_payload_matches_target=source_structural_payload_matches_target,
        source_carried_table_entry_paragraph_substitution=(
            source_carried_table_entry_paragraph_substitution
        ),
        table_cell_selector=table_cell_selector,
        selector_rule_id=selector_rule_id,
        structural_sibling_insert_detail=structural_sibling_insert_detail,
        extracted_el=extracted_el,
        source_root=ctx.source_root,
        extracted_text=extracted_text,
        lowering_extracted_text=ctx.lowering_extracted_text,
        lowering_rejections_out=lowering_rejections_out,
    )
    if text_fragment_lowering.skip_effect:
        return unchanged
    target = text_fragment_lowering.target
    curr_action = text_fragment_lowering.curr_action
    content_ir = text_fragment_lowering.content_ir
    fragment_subs = text_fragment_lowering.fragment_subs
    op_text_match = text_fragment_lowering.op_text_match
    op_text_replacement = text_fragment_lowering.op_text_replacement
    op_text_occurrence = text_fragment_lowering.op_text_occurrence
    op_text_end_occurrence = text_fragment_lowering.op_text_end_occurrence
    unlowered_overlap_reason = text_fragment_lowering.unlowered_overlap_reason

    if structural_payload.unbound_p5 and curr_action in ("insert", "replace"):
        _append_uk_effect_lowering_rejection(
            lowering_rejections_out,
            rule_id=_UNBOUND_FIFTH_LEVEL_PAYLOAD_REJECTED_RULE_ID,
            family="payload_normalization",
            reason_code="no_unique_p5_payload_at_target",
            reason="No unique quoted P5 payload binds to the affected provision. The source text cannot supply a structural fallback.",
            effect=effect,
            extracted_el=extracted_el,
            extracted_text=extracted_text,
            detail={"target_ref": t_str, "strict_disposition": "block"},
        )
        return unchanged

    if not curr_action:
        return _EffectTargetLoweringResult(
            ops=target_ops,
            chained_insert_anchor=ctx.chained_insert_anchor,
            unlowered_overlap_target=t_str if unlowered_overlap_reason else "",
            unlowered_overlap_reason=unlowered_overlap_reason,
        )
    mixed_body_heading_split_rule_id = next(
        (
            str(fragment.get("rule_id") or "")
            for fragment in fragment_subs or ()
            if str(fragment.get("rule_id") or "")
            in {
                _MIXED_BODY_HEADING_SPLIT_RULE_ID,
                UK_MIXED_BODY_HEADING_INSERT_SPLIT_RULE_ID,
            }
        ),
        "",
    )
    split_mixed_body_heading = (
        target.special is None and bool(mixed_body_heading_split_rule_id)
    )
    mixed_body_heading_insert_split = (
        mixed_body_heading_split_rule_id == UK_MIXED_BODY_HEADING_INSERT_SPLIT_RULE_ID
    )
    finalization_targets_str = (
        [*ctx.targets_str, f"{t_str} heading"]
        if split_mixed_body_heading and f"{t_str} heading" not in ctx.targets_str
        else ctx.targets_str
    )
    # A source clause may repeal several named definition entries.  Each
    # selector carries a distinct legal target; keeping all fragments under
    # the first refined target would silently route the sibling edits to the
    # first entry.  Finalize one operation per source-proved term instead.
    if (
        source_definition_text_fragments
        and len(source_definition_text_fragments) > 1
        and source_definition_fragment_base_target is not None
    ):
        multi_fragment_ops: list[LegalOperation] = []
        for fragment_index, fragment in enumerate(source_definition_text_fragments):
            fragment_target = refine_source_definition_entry_target(
                effect=effect,
                target=source_definition_fragment_base_target,
                fragment=fragment,
                target_ref=t_str,
                extracted_el=extracted_el,
                extracted_text=extracted_text,
                lowering_rejections_out=lowering_rejections_out,
            )
            fragment_finalization = finalize_uk_target_operation(
                UKFinalizeTargetOperationInput(
                    effect=effect,
                    existing_ops_count=ctx.existing_ops_count + len(target_ops) + fragment_index,
                    sequence=ctx.sequence,
                    curr_action=curr_action,
                    content_ir=content_ir,
                    target=fragment_target,
                    payload_match_target=payload_match_target,
                    target_replacement_leaf_override=target_replacement_leaf_override,
                    target_replacement_leaf_kind=target_replacement_leaf_kind,
                    actual_el=actual_el,
                    target_ref=t_str,
                    original_targets_str=ctx.original_targets_str,
                    targets_str=finalization_targets_str,
                    fragment_subs=[fragment],
                    op_text_match=str(fragment.get("original") or ""),
                    op_text_replacement=str(fragment.get("replacement") or ""),
                    op_text_occurrence=op_text_occurrence,
                    op_text_end_occurrence=op_text_end_occurrence,
                    chained_insert_preceding_eid=ctx.chained_insert_anchor.preceding_eid,
                    chained_insert_preceding_eid_source=ctx.chained_insert_anchor.preceding_eid_source,
                    effect_witness=ctx.effect_witness,
                    extraction_witness=ctx.extraction_witness,
                    table_cell_selector=table_cell_selector,
                    crossheading_group_repeal_selector=crossheading_group_repeal_selector,
                    label_changing_substitution=label_changing_substitution,
                    flat_p1para_schedule_insert_lowered=flat_p1para_schedule_insert_lowered,
                    source_parent_substitution_range_payload=ctx.source_parent_substitution_range_payload,
                    source_parent_at_end_added_payload=ctx.source_parent_at_end_added_payload,
                    substituted_payload_insert_rule_id=substitution_insert_normalization.witness_rule_id,
                    target_index=ctx.target_index,
                    extracted_el=extracted_el,
                    extracted_text=extracted_text,
                    allow_payload_identity_synthesis=ctx.allow_payload_identity_synthesis,
                    lowering_rejections_out=lowering_rejections_out,
                )
            )
            if not fragment_finalization.skip_effect:
                for fragment_op in fragment_finalization.ops:
                    # A source clause may name several definition entries.
                    # Each fragment is a distinct legal operation even though
                    # the ordinary single-fragment finalizer would otherwise
                    # reuse the enclosing effect id.
                    multi_fragment_ops.append(
                        replace(
                            fragment_op,
                            op_id=(
                                f"{effect.effect_id}_{fragment_index + 1}"
                                if len(source_definition_text_fragments) > 1
                                else fragment_op.op_id
                            ),
                        )
                    )
        return _EffectTargetLoweringResult(
            ops=multi_fragment_ops,
            chained_insert_anchor=ctx.chained_insert_anchor,
            unlowered_overlap_target=t_str if unlowered_overlap_reason else "",
            unlowered_overlap_reason=unlowered_overlap_reason,
        )

    finalization = finalize_uk_target_operation(
        UKFinalizeTargetOperationInput(
            effect=effect,
            existing_ops_count=ctx.existing_ops_count + len(target_ops),
            sequence=ctx.sequence,
            curr_action=curr_action,
            content_ir=content_ir,
            target=target,
            payload_match_target=payload_match_target,
            target_replacement_leaf_override=target_replacement_leaf_override,
            target_replacement_leaf_kind=target_replacement_leaf_kind,
            actual_el=actual_el,
            target_ref=t_str,
            original_targets_str=ctx.original_targets_str,
            targets_str=finalization_targets_str,
            fragment_subs=fragment_subs,
            op_text_match=op_text_match,
            op_text_replacement=op_text_replacement,
            op_text_occurrence=op_text_occurrence,
            op_text_end_occurrence=op_text_end_occurrence,
            chained_insert_preceding_eid=(
                chained_insert_anchor_override.preceding_eid
                if chained_insert_anchor_override is not None
                else ctx.chained_insert_anchor.preceding_eid
            ),
            chained_insert_preceding_eid_source=(
                chained_insert_anchor_override.preceding_eid_source
                if chained_insert_anchor_override is not None
                else ctx.chained_insert_anchor.preceding_eid_source
            ),
            effect_witness=ctx.effect_witness,
            extraction_witness=ctx.extraction_witness,
            table_cell_selector=table_cell_selector,
            crossheading_group_repeal_selector=crossheading_group_repeal_selector,
            label_changing_substitution=label_changing_substitution,
            flat_p1para_schedule_insert_lowered=flat_p1para_schedule_insert_lowered,
            source_parent_substitution_range_payload=ctx.source_parent_substitution_range_payload,
            source_parent_at_end_added_payload=ctx.source_parent_at_end_added_payload,
            substituted_payload_insert_rule_id=(
                substitution_insert_normalization.witness_rule_id
            ),
            target_index=ctx.target_index,
            extracted_el=extracted_el,
            extracted_text=extracted_text,
            allow_payload_identity_synthesis=ctx.allow_payload_identity_synthesis,
            lowering_rejections_out=lowering_rejections_out,
        )
    )
    if finalization.skip_effect:
        return _EffectTargetLoweringResult(
            ops=target_ops,
            chained_insert_anchor=ctx.chained_insert_anchor,
            unlowered_overlap_target=t_str if unlowered_overlap_reason else "",
            unlowered_overlap_reason=unlowered_overlap_reason,
        )
    target_ops.extend(finalization.ops)
    if split_mixed_body_heading:
        heading_target = (
            legal_address_prefix(target, len(target.path) - 1)
            if mixed_body_heading_insert_split and target.path
            else target
        )
        heading_target = replace(heading_target, special=FacetKind.HEADING)
        _append_uk_effect_lowering_observation(
            lowering_rejections_out,
            rule_id=mixed_body_heading_split_rule_id,
            family="target_facet_lowering",
            reason_code=(
                "mixed_body_heading_insert_heading_facet_split"
                if mixed_body_heading_insert_split
                else "mixed_body_heading_substitution_heading_facet_split"
            ),
            reason=(
                "UK source explicitly includes the heading in a quoted "
                + ("insertion" if mixed_body_heading_insert_split else "substitution")
                + "; lowering emits a separate heading-facet text operation "
                "instead of smuggling the heading claim into the body op."
            ),
            effect=effect,
            extracted_el=extracted_el,
            extracted_text=extracted_text,
            detail={
                "target_ref": t_str,
                "body_target": legal_address_identity_token(target),
                "heading_target": legal_address_identity_token(heading_target),
                "text_match": op_text_match or "",
                "replacement": op_text_replacement or "",
            },
        )
        heading_finalization = finalize_uk_target_operation(
            UKFinalizeTargetOperationInput(
                effect=effect,
                existing_ops_count=ctx.existing_ops_count + len(target_ops),
                sequence=ctx.sequence,
                curr_action=curr_action,
                content_ir=content_ir,
                target=heading_target,
                payload_match_target=heading_target,
                target_replacement_leaf_override=target_replacement_leaf_override,
                target_replacement_leaf_kind=target_replacement_leaf_kind,
                actual_el=actual_el,
                target_ref=f"{t_str} heading",
                original_targets_str=ctx.original_targets_str,
                targets_str=finalization_targets_str,
                fragment_subs=fragment_subs,
                op_text_match=op_text_match,
                op_text_replacement=op_text_replacement,
                op_text_occurrence=op_text_occurrence,
                op_text_end_occurrence=op_text_end_occurrence,
                chained_insert_preceding_eid=(
                    chained_insert_anchor_override.preceding_eid
                    if chained_insert_anchor_override is not None
                    else ctx.chained_insert_anchor.preceding_eid
                ),
                chained_insert_preceding_eid_source=(
                    chained_insert_anchor_override.preceding_eid_source
                    if chained_insert_anchor_override is not None
                    else ctx.chained_insert_anchor.preceding_eid_source
                ),
                effect_witness=ctx.effect_witness,
                extraction_witness=ctx.extraction_witness,
                table_cell_selector=table_cell_selector,
                crossheading_group_repeal_selector=crossheading_group_repeal_selector,
                label_changing_substitution=label_changing_substitution,
                flat_p1para_schedule_insert_lowered=flat_p1para_schedule_insert_lowered,
                source_parent_substitution_range_payload=(
                    ctx.source_parent_substitution_range_payload
                ),
                source_parent_at_end_added_payload=ctx.source_parent_at_end_added_payload,
                substituted_payload_insert_rule_id=(
                    substitution_insert_normalization.witness_rule_id
                ),
                target_index=ctx.target_index,
                extracted_el=extracted_el,
                extracted_text=extracted_text,
                allow_payload_identity_synthesis=ctx.allow_payload_identity_synthesis,
                lowering_rejections_out=lowering_rejections_out,
            )
        )
        if not heading_finalization.skip_effect:
            target_ops.extend(heading_finalization.ops)
    chained_insert_anchor = _ChainedInsertAnchorState(
        preceding_eid=finalization.chained_insert_preceding_eid,
        preceding_eid_source=finalization.chained_insert_preceding_eid_source,
    )
    return _EffectTargetLoweringResult(
        ops=target_ops,
        chained_insert_anchor=chained_insert_anchor,
        unlowered_overlap_target=t_str if unlowered_overlap_reason else "",
        unlowered_overlap_reason=unlowered_overlap_reason,
    )
