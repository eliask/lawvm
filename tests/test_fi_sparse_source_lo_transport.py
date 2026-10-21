"""Source-owned sparse assignment to LO transport checks."""

from dataclasses import replace

import pytest

from lawvm.finland.elaborated_group import ElaboratedGroup
from lawvm.core import tree_ops
from lawvm.core.elaboration_context import TargetContext
from lawvm.core.ir import OperationOccurrenceDerivation
from lawvm.core.semantic_types import StructuralAction
from lawvm.finland.compile_group_lowering import LowerGroupRequest, lower_group
from lawvm.finland.ops import AmendmentOp
from lawvm.finland.payload_normalize import (
    SparsePayloadSlotBinding,
    SubsectionSlotAssignmentResult,
    SubsectionSlotMap,
)
from lawvm.finland.sparse_source_lo_transport import (
    SparseSourceLOTransportStatus,
    recheck_sparse_source_lo_transport,
    transport_sparse_source_lo,
)
from lawvm.finland.subsection_context_account import (
    SubsectionReplaceContextResidual,
    SubsectionReplaceContextResidualCode,
    SubsectionReplacePreparationFailure,
    SubsectionReplacePreparationFrame,
    check_subsection_replace_context_preparation,
)
from lawvm.finland.statute import ReplayState
from tests.test_fi_unassigned_sparse_emission import _witness


def _slot_binding(op: AmendmentOp) -> SparsePayloadSlotBinding:
    return SparsePayloadSlotBinding(
        op_description=op.description(),
        op_type=str(op.op_type),
        target_paragraph=1,
        target_item=None,
        target_special=None,
        payload_slot_index=1,
        payload_slot_label="1",
        binding_rule_id="test_exact_original_assignment",
        op_id=op.op_id,
        target_subsection_label="1",
    )


def _original_assignment(op: AmendmentOp, payload, base: SubsectionReplacePreparationFrame):
    subsec_map = SubsectionSlotMap()
    subsec_map.assign(op, payload)
    return SubsectionSlotAssignmentResult(
        subsec_map=subsec_map,
        sparse_slot_bindings=(_slot_binding(op),),
        used_subs=base.slot_assignment.used_subs,
        unassigned_payload_slots=base.slot_assignment.unassigned_payload_slots,
        binding_admissibility_by_op_id=((op.op_id, "single"),),
    )


def _elaborated_with_source_lo(*, foreign_equal_payload: bool = False):
    witness = _witness()
    member = witness.capture.applied_member
    account = member.subsection_replace_context_account
    assert account is not None
    base = account.preparation
    assert isinstance(base, SubsectionReplacePreparationFrame)
    source_op = member.rop.op
    source_lo = source_op.lo
    assert source_lo is not None
    assert source_lo.payload is not None
    payload = source_lo.payload
    op = replace(
        source_op,
        lo=replace(
            source_lo,
            payload=replace(payload) if foreign_equal_payload else None,
        ),
    )
    assignment = _original_assignment(op, payload, base)
    preparation = check_subsection_replace_context_preparation(
        source_body_before_expansion=base.source_body_before_expansion,
        live_section=base.live_section,
        expanded_payload=base.expanded_payload,
        slot_assignment=assignment,
        op_id=op.op_id,
        target_canonical_path=base.target_canonical_path,
        compile_tree=base.compile_tree,
        preparation_revision=base.preparation_revision,
        lookup_snapshot_rev=base.lookup_snapshot_rev,
        source_work_id=base.source_work_id,
        target_chapter=base.target_chapter,
        target_section=base.target_section,
        target_subsection=base.target_subsection,
        payload_completeness=member.rop.payload_completeness,
        process_call_token=base.process_call_token,
        captured_operation_source=source_lo.source,
    )
    assert isinstance(preparation, SubsectionReplacePreparationFrame)
    elaborated = ElaboratedGroup(
        muutos_ir=None,
        cross_ir=None,
        group_ops=(op,),
        remapped_target_norm="6",
        slot_assignment=assignment,
        source_pathologies=(),
        payload_completeness=member.rop.payload_completeness,
        subsection_replace_preparation=preparation,
    )
    return op, payload, elaborated


def _target_context(elaborated: ElaboratedGroup) -> TargetContext:
    preparation = elaborated.subsection_replace_preparation
    assert isinstance(preparation, SubsectionReplacePreparationFrame)
    return TargetContext(
        target_unit_kind="section",
        target_norm="6",
        target_chapter="17",
        node_path=(("chapter", "17"), ("section", "6")),
        parent_path=(("chapter", "17"),),
        live_node=preparation.live_section,
        parent_node=tree_ops.resolve_required(
            preparation.compile_tree, (("chapter", "17"),)
        ),
        sibling_labels=("7",),
        subsection_slots=(),
    )


def test_transport_joins_original_assignment_and_rechecks_before_filling_lo():
    op, payload, elaborated = _elaborated_with_source_lo()

    result = transport_sparse_source_lo(op, elaborated)

    assert result.transport_status is SparseSourceLOTransportStatus.ACCOUNTED
    assert result.original_source_operation is op.lo
    assert result.transported_operation is not op.lo
    assert result.transported_operation is not None
    assert result.transported_operation.payload is payload
    assert recheck_sparse_source_lo_transport(result).accounted


def test_lowering_reports_unresolved_transport_with_affected_section():
    op, _payload, elaborated = _elaborated_with_source_lo()
    lo = op.lo
    assert lo is not None
    incomplete = replace(
        elaborated,
        slot_assignment=None,
        subsection_replace_preparation=None,
    )
    preparation = elaborated.subsection_replace_preparation
    assert isinstance(preparation, SubsectionReplacePreparationFrame)
    lowered = lower_group(
        LowerGroupRequest(
            target_ctx=_target_context(elaborated),
            elaborated=incomplete,
            master=ReplayState(ir=preparation.compile_tree),
        )
    )

    assert len(lowered.output) == 1
    assert lowered.output[0].op is op
    assert lowered.output[0].op.lo is not None
    assert lowered.output[0].op.lo.payload is None
    assert lowered.output[0].source_lo_transport is not None
    assert lowered.output[0].source_lo_transport.transport_status is SparseSourceLOTransportStatus.UNRESOLVED
    findings = tuple(lowered.findings())
    assert len(findings) == 1
    finding = findings[0]
    assert finding.kind == "FI_SPARSE_EMISSION_CUSTODY_UNRESOLVED"
    assert finding.blocking
    assert finding.source_statute == "2013/910"
    assert finding.detail["target_section"] == "6"
    assert finding.detail["source_snippet"] == lo.source.raw_text

    # Drive the actual lower-group finding through both strict projections.
    # This is the downstream liveness check: a pre-ROP transport failure is
    # still a section-attributed strict obligation when no LO was landed.
    from lawvm.core.compile_result import (
        StrictProfile,
        _finding_matches_section,
        compute_verdict_from_registry,
        strict_fail_reasons_from_finding_ledger,
        strict_fail_reasons_from_findings_and_verdict,
    )

    profile = StrictProfile(name="sparse-transport-test")
    computed = strict_fail_reasons_from_finding_ledger(
        profile,
        compiled_ops=(),
        canonical_ops=(),
        failures=(),
        findings=findings,
    )
    assert "FI_SPARSE_EMISSION_CUSTODY_UNRESOLVED" in computed
    assert _finding_matches_section(finding, "6", set())
    stored_verdict = compute_verdict_from_registry(profile, computed)
    stored = strict_fail_reasons_from_findings_and_verdict(
        findings,
        verdict=stored_verdict,
    )
    assert "FI_SPARSE_EMISSION_CUSTODY_UNRESOLVED" in stored


def test_transport_rejects_stable_id_without_original_assignment_occurrence():
    witness = _witness()
    member = witness.capture.applied_member
    account = member.subsection_replace_context_account
    assert account is not None
    preparation = account.preparation
    assert isinstance(preparation, SubsectionReplacePreparationFrame)
    op = member.rop.op
    lo = op.lo
    assert lo is not None
    source = lo.source
    assert source is not None
    payload = lo.payload
    assert payload is not None
    stable_only = SubsectionSlotAssignmentResult(
        subsec_map=SubsectionSlotMap(by_stable_op_id={op.op_id: payload}),
        sparse_slot_bindings=(_slot_binding(op),),
        used_subs=preparation.slot_assignment.used_subs,
        unassigned_payload_slots=preparation.slot_assignment.unassigned_payload_slots,
        binding_admissibility_by_op_id=((op.op_id, "single"),),
    )
    elaborated = ElaboratedGroup(
        muutos_ir=None,
        cross_ir=None,
        group_ops=(op,),
        remapped_target_norm="6",
        slot_assignment=stable_only,
        source_pathologies=(),
        payload_completeness=member.rop.payload_completeness,
        subsection_replace_preparation=preparation,
    )

    result = transport_sparse_source_lo(op, elaborated)

    assert result.transport_status is SparseSourceLOTransportStatus.UNRESOLVED
    assert result.reason is None
    assert tuple(residual.code for residual in result.canonical_residuals) == (
        SubsectionReplaceContextResidualCode.PREPARATION_OCCURRENCE_MISMATCH,
    )
    assert result.canonical_residuals[0].source_snippet == source.raw_text


def test_transport_rejects_equal_valued_foreign_lo_payload():
    op, _payload, elaborated = _elaborated_with_source_lo(
        foreign_equal_payload=True
    )

    result = transport_sparse_source_lo(op, elaborated)

    assert result.transport_status is SparseSourceLOTransportStatus.UNRESOLVED
    assert result.reason is None
    assert tuple(residual.code for residual in result.canonical_residuals) == (
        SubsectionReplaceContextResidualCode.PREPARATION_OCCURRENCE_MISMATCH,
    )


def test_transport_retains_existing_preparation_failure_residuals():
    witness = _witness()
    member = witness.capture.applied_member
    account = member.subsection_replace_context_account
    assert account is not None
    preparation = account.preparation
    assert isinstance(preparation, SubsectionReplacePreparationFrame)
    op = member.rop.op
    lo = op.lo
    assert lo is not None
    source = lo.source
    assert source is not None
    residual = SubsectionReplaceContextResidual(
        code=SubsectionReplaceContextResidualCode.SOURCE_BODY_NOT_CONSERVED,
        message="source fixture deliberately failed before transport",
        member_ref=op.op_id,
        source_ref=source.statute_id,
        source_snippet=source.raw_text,
    )
    failure = SubsectionReplacePreparationFailure(
        op_id=op.op_id,
        source_work_id=source.statute_id,
        target_canonical_path=preparation.target_canonical_path,
        residuals=(residual,),
        preparation_revision=preparation.preparation_revision,
        compile_tree=preparation.compile_tree,
        process_call_token=preparation.process_call_token,
    )
    elaborated = ElaboratedGroup(
        muutos_ir=None,
        cross_ir=None,
        group_ops=(op,),
        remapped_target_norm="6",
        slot_assignment=None,
        source_pathologies=(),
        payload_completeness=member.rop.payload_completeness,
        subsection_replace_preparation_failure=failure,
    )

    result = transport_sparse_source_lo(op, elaborated)

    assert result.transport_status is SparseSourceLOTransportStatus.UNRESOLVED
    assert result.canonical_residuals == failure.residuals
    assert result.reason is None


def test_transport_recheck_refuses_changed_original_assignment():
    op, payload, elaborated = _elaborated_with_source_lo()
    result = transport_sparse_source_lo(op, elaborated)
    assert result.accounted
    assert result.binding is not None

    result.binding.assignment.subsec_map.assign(op, replace(payload, text="forged"))
    rechecked = recheck_sparse_source_lo_transport(result)

    assert rechecked.transport_status is SparseSourceLOTransportStatus.UNRESOLVED
    assert tuple(residual.code for residual in rechecked.canonical_residuals) == (
        SubsectionReplaceContextResidualCode.PREPARATION_OCCURRENCE_MISMATCH,
    )


def test_live_same_tree_revision_is_not_reused_as_the_retained_preparation_frame():
    op, _payload, elaborated = _elaborated_with_source_lo()
    preparation = elaborated.subsection_replace_preparation
    assert isinstance(preparation, SubsectionReplacePreparationFrame)
    current_master = ReplayState(
        ir=preparation.compile_tree,
        revision=preparation.preparation_revision + 1,
    )

    transported = transport_sparse_source_lo(
        op,
        elaborated,
        master=current_master,
    )
    assert transported.transport_status is SparseSourceLOTransportStatus.UNRESOLVED
    assert tuple(residual.code for residual in transported.canonical_residuals) == (
        SubsectionReplaceContextResidualCode.PREPARATION_FRAME_STALE,
    )

    baseline = transport_sparse_source_lo(op, elaborated)
    assert baseline.accounted
    rechecked = recheck_sparse_source_lo_transport(
        baseline,
        master=current_master,
    )
    assert rechecked.transport_status is SparseSourceLOTransportStatus.UNRESOLVED
    assert tuple(residual.code for residual in rechecked.canonical_residuals) == (
        SubsectionReplaceContextResidualCode.PREPARATION_FRAME_STALE,
    )


@pytest.mark.parametrize(
    "missing_operand",
    (
        "operation",
        "original_source_operation",
        "preparation",
        "binding",
        "assigned_payload",
        "transported_operation",
    ),
)
def test_recheck_fails_closed_for_missing_accounted_operands(missing_operand):
    op, _payload, elaborated = _elaborated_with_source_lo()
    result = transport_sparse_source_lo(op, elaborated)
    assert result.transport_status is SparseSourceLOTransportStatus.ACCOUNTED

    forged = replace(result, **{missing_operand: None})
    rechecked = recheck_sparse_source_lo_transport(forged)

    assert rechecked.transport_status is SparseSourceLOTransportStatus.UNRESOLVED
    assert not rechecked.accounted
    assert rechecked.reason is not None
    assert rechecked.reason.value == "source_lo_binding_missing"


def test_recheck_preserves_existing_unresolved_residual_when_operands_are_absent():
    witness = _witness()
    member = witness.capture.applied_member
    account = member.subsection_replace_context_account
    assert account is not None
    preparation = account.preparation
    assert isinstance(preparation, SubsectionReplacePreparationFrame)
    op = member.rop.op
    lo = op.lo
    assert lo is not None
    payload = lo.payload
    assert payload is not None
    stable_only = SubsectionSlotAssignmentResult(
        subsec_map=SubsectionSlotMap(by_stable_op_id={op.op_id: payload}),
        sparse_slot_bindings=(_slot_binding(op),),
        used_subs=preparation.slot_assignment.used_subs,
        unassigned_payload_slots=preparation.slot_assignment.unassigned_payload_slots,
        binding_admissibility_by_op_id=((op.op_id, "single"),),
    )
    elaborated = ElaboratedGroup(
        muutos_ir=None,
        cross_ir=None,
        group_ops=(op,),
        remapped_target_norm="6",
        slot_assignment=stable_only,
        source_pathologies=(),
        payload_completeness=member.rop.payload_completeness,
        subsection_replace_preparation=preparation,
    )
    unresolved = transport_sparse_source_lo(op, elaborated)
    assert unresolved.transport_status is SparseSourceLOTransportStatus.UNRESOLVED
    forged = replace(unresolved, preparation=None, binding=None)

    rechecked = recheck_sparse_source_lo_transport(forged)

    assert rechecked is forged
    assert rechecked.canonical_residuals == unresolved.canonical_residuals


def test_recheck_refuses_foreign_operation_source_and_binding_accounts():
    op, _payload, elaborated = _elaborated_with_source_lo()
    result = transport_sparse_source_lo(op, elaborated)
    assert result.accounted
    assert result.binding is not None
    assert result.original_source_operation is not None

    foreign_operation = replace(op)
    foreign_source = replace(result.original_source_operation)
    other_op, _other_payload, other_elaborated = _elaborated_with_source_lo()
    other_result = transport_sparse_source_lo(other_op, other_elaborated)
    assert other_result.binding is not None

    cases = (
        replace(result, operation=foreign_operation),
        replace(result, original_source_operation=foreign_source),
        replace(result, binding=other_result.binding),
    )
    for forged in cases:
        rechecked = recheck_sparse_source_lo_transport(forged)
        assert rechecked.transport_status is SparseSourceLOTransportStatus.UNRESOLVED
        assert tuple(residual.code for residual in rechecked.canonical_residuals) == (
            SubsectionReplaceContextResidualCode.PREPARATION_OCCURRENCE_MISMATCH,
        )


def test_recheck_refuses_equal_successor_with_foreign_excluded_rider():
    op, _payload, elaborated = _elaborated_with_source_lo()
    result = transport_sparse_source_lo(op, elaborated)
    assert result.accounted
    assert result.transported_operation is not None
    assert op.lo is not None

    foreign_derivation = OperationOccurrenceDerivation(
        rule_id="test.foreign_transport_successor",
        parent_effect_id="sha256:" + ("ab" * 32),
        parent_action=StructuralAction.REPLACE,
        parent_target=op.lo.target,
    )
    forged_successor = replace(
        result.transported_operation,
        producer_occurrence_derivation=foreign_derivation,
        scope_confidence=(
            replace(op.lo.scope_confidence)
            if op.lo.scope_confidence is not None
            else None
        ),
    )
    forged = replace(result, transported_operation=forged_successor)

    rechecked = recheck_sparse_source_lo_transport(forged)

    assert rechecked.transport_status is SparseSourceLOTransportStatus.UNRESOLVED
    assert rechecked.reason is None
    assert tuple(residual.code for residual in rechecked.canonical_residuals) == (
        SubsectionReplaceContextResidualCode.PREPARATION_OCCURRENCE_MISMATCH,
    )
