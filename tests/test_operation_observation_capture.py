"""Guard-liveness and tamper tests for the CO7 production observation owner."""

from __future__ import annotations

from dataclasses import replace
from typing import Any, cast

import pytest

from lawvm.core import tree_ops
from lawvm.core.apply_seam import (
    IR_STATUTE_PATH_METRIC,
    ApplyFailure,
    ApplyProfile,
    MaterializeResult,
    apply_op,
)
from lawvm.core.ir import IRNode, IRStatute, LegalAddress, LegalOperation, OperationSource
from lawvm.core.mutation_boundary import diff_ir_paths_identity_pruned
from lawvm.core.operation_calculus import (
    NoOpRecord,
    OperationOutcomeSubtype,
)
from lawvm.core.operation_account_checker import (
    OperationAccountCheckCode,
    OperationObservationCheckInput,
    check_operation_observations,
)
from lawvm.core.operation_account_checker import (
    ObservationPathFrame,
    ObservationPathFrameKind,
    OperationAccountCheckStatus,
)
from lawvm.core.operation_observation import (
    OperationObservationCapture,
    RECEIPT_PARENT_CHILD_LIST_RULE_ID,
    ReceiptObservationRule,
    ReceiptObservationBinding,
    capture_operation_observation,
)
from lawvm.core.state_head import StateHeadCache
from lawvm.core.provenance import compute_source_anchor
from lawvm.core.semantic_types import FacetKind, IRNodeKind, StructuralAction


def test_observation_carriers_are_keyword_only_and_non_positional() -> None:
    """Observation waists must not regain tuple-like constructor semantics."""

    for carrier in (ReceiptObservationBinding, OperationObservationCapture):
        assert "__dict__" not in carrier.__slots__
        assert not hasattr(carrier, "__match_args__")
        with pytest.raises(TypeError, match="positional argument"):
            cast(Any, carrier)("positional")


def _operation(
    action: StructuralAction = StructuralAction.REPLACE,
    *,
    label: str = "1",
    op_id: str = "capture-op",
    text: str = "new",
) -> LegalOperation:
    clause = f"{action.value} section {label}"
    raw = clause.encode("utf-8")
    anchor = compute_source_anchor(
        source_artifact_id="capture-fixture.xml",
        raw_bytes=raw,
        clause_text=clause,
    )
    assert anchor is not None
    return LegalOperation(
        op_id=op_id,
        sequence=1,
        action=action,
        target=LegalAddress(path=(("section", label),)),
        payload=(
            None
            if action is StructuralAction.REPEAL
            else IRNode(kind=IRNodeKind.SECTION, label=label, text=text)
        ),
        source=OperationSource(
            statute_id="capture/fixture",
            effective="2026-01-01",
            raw_text=clause,
            source_anchor=anchor,
        ),
    )


def _before() -> IRNode:
    return IRNode(
        kind=IRNodeKind.BODY,
        children=(IRNode(kind=IRNodeKind.SECTION, label="1", text="old"),),
    )


def _statute_before() -> IRStatute:
    return IRStatute(
        statute_id="capture/ir-statute",
        title="Capture Act",
        body=IRNode(
            kind=IRNodeKind.BODY,
            children=(IRNode(kind=IRNodeKind.SECTION, label="1", text="body"),),
        ),
        supplements=(
            IRNode(
                kind=IRNodeKind.SCHEDULE,
                label="1",
                children=(
                    IRNode(kind=IRNodeKind.SECTION, label="1", text="old"),
                ),
            ),
        ),
    )


def _materialize(before: IRNode, operation: LegalOperation) -> MaterializeResult[IRNode]:
    if operation.action is StructuralAction.INSERT:
        assert operation.payload is not None
        return MaterializeResult(
            new_state=replace(before, children=(*before.children, operation.payload)),
        )
    path = tree_ops.find(before, "section", operation.target.leaf_label() or "")
    if path is None:
        return MaterializeResult(new_state=before, applied=False)
    if operation.action is StructuralAction.REPEAL:
        label = operation.target.leaf_label() or ""
        return MaterializeResult(
            new_state=replace(
                before,
                children=tuple(
                    child for child in before.children if (child.label or "") != label
                ),
            ),
        )
    assert operation.payload is not None
    return MaterializeResult(new_state=tree_ops.replace_at(before, path, operation.payload))


def _profile(materializer=_materialize) -> ApplyProfile[IRNode]:
    return ApplyProfile(
        jurisdiction="capture-fixture",
        materializer=materializer,
        boundary_mode="off",
        emit_receipts=True,
    )


def test_real_apply_seam_captures_replace_and_checker_qualifies() -> None:
    operation = _operation()
    applied = apply_op(_before(), operation, provenance=None, profile=_profile())

    capture = applied.operation_observation
    assert capture is not None
    assert capture.source.value == "apply_seam_tree_diff"
    assert capture.qualified
    assert capture.check.expected_account_root is not None
    assert capture.receipt_binding.rule is None
    assert capture.receipt_binding.producer_paths == capture.receipt_binding.effective_paths


def test_sequential_apply_reuses_exact_immutable_state_head() -> None:
    cache = StateHeadCache()
    first = apply_op(
        _before(),
        _operation(op_id="capture-cache-first"),
        provenance=None,
        profile=_profile(),
        state_head_cache=cache,
    )
    assert first.new_state is not None
    second = apply_op(
        first.new_state,
        _operation(op_id="capture-cache-second", text="latest"),
        provenance=None,
        profile=_profile(),
        state_head_cache=cache,
    )
    assert second.operation_observation is not None
    assert first.operation_observation is not None
    assert (
        first.operation_observation.snapshot.after_state_head
        == second.operation_observation.snapshot.before_state_head
    )
    assert len(cache._entries) <= 2


def test_real_apply_ir_statute_capture_qualifies_rooted_compartment() -> None:
    operation = replace(
        _operation(op_id="capture-ir-statute"),
        target=LegalAddress(
            path=(("schedule", "1"), ("section", "1")),
            root="supplements",
        ),
        payload=IRNode(kind=IRNodeKind.SECTION, label="1", text="amended"),
    )
    before = _statute_before()

    def _materialize(
        state: IRStatute, _operation_value: LegalOperation
    ) -> MaterializeResult[IRStatute]:
        schedule = state.supplements[0]
        amended = replace(schedule.children[0], text="amended")
        return MaterializeResult(
            new_state=replace(
                state,
                supplements=(replace(schedule, children=(amended,)),),
            )
        )

    applied = apply_op(
        before,
        operation,
        provenance=None,
        profile=ApplyProfile(
            jurisdiction="capture-fixture",
            materializer=_materialize,
            region_metric=IR_STATUTE_PATH_METRIC,
            boundary_mode="off",
            emit_receipts=True,
        ),
        source_statute=before.statute_id,
    )
    capture = applied.operation_observation
    assert capture is not None
    assert capture.qualified
    assert capture.snapshot.path_frame.kind is ObservationPathFrameKind.IR_STATUTE_ROOTED
    assert capture.snapshot.observed_paths == (
        (("lawvm_root", "supplements"), ("schedule", "1"), ("section", "1")),
    )
    tampered = replace(
        capture.snapshot,
        path_frame=ObservationPathFrame.ir_statute_rooted("body"),
    )
    tampered_check = check_operation_observations(
        OperationObservationCheckInput(operation=operation, observation=tampered)
    )
    assert any(
        residual.code is OperationAccountCheckCode.OBSERVATION_PATH_FRAME_MISMATCH
        for residual in tampered_check.residuals
    )


def test_real_apply_seam_owns_insert_parent_child_list_granularity_rule() -> None:
    operation = _operation(
        StructuralAction.INSERT,
        label="2",
        op_id="capture-insert",
        text="inserted",
    )
    applied = apply_op(_before(), operation, provenance=None, profile=_profile())

    capture = applied.operation_observation
    assert capture is not None
    assert capture.qualified
    assert capture.receipt_binding.rule is ReceiptObservationRule.PARENT_CHILD_LIST
    assert capture.receipt_binding.rule_id == RECEIPT_PARENT_CHILD_LIST_RULE_ID
    assert capture.receipt_binding.producer_paths == ((("section", "2"),),)
    assert capture.receipt_binding.effective_paths == ((),)
    assert capture.snapshot.receipt_paths == capture.receipt_binding.effective_paths
    # The producer receipt is retained unchanged; the owner carries a separate
    # observation-side relation instead of teaching the checker to forgive it.
    assert applied.write_receipt is not None
    assert applied.write_receipt.declared_footprint == capture.receipt_binding.producer_paths


def test_real_apply_seam_keeps_concrete_facet_outside_checker_profile() -> None:
    """A host-node diff cannot independently prove an exact facet mutation."""

    before = IRNode(
        kind=IRNodeKind.BODY,
        children=(
            IRNode(
                kind=IRNodeKind.SECTION,
                label="1",
                children=(
                    IRNode(kind=IRNodeKind.HEADING, text="old heading"),
                    IRNode(kind=IRNodeKind.CONTENT, text="body"),
                ),
            ),
        ),
    )
    operation = replace(
        _operation(op_id="capture-facet-replace"),
        target=LegalAddress(
            path=(("section", "1"),),
            special=FacetKind.HEADING,
        ),
        payload=IRNode(kind=IRNodeKind.HEADING, text="new heading"),
    )

    def _facet_materialize(
        state: IRNode, _operation: LegalOperation
    ) -> MaterializeResult[IRNode]:
        section = state.children[0]
        heading = section.children[0]
        updated_section = replace(
            section,
            children=(replace(heading, text="new heading"), section.children[1]),
        )
        return MaterializeResult(
            new_state=replace(state, children=(updated_section,)),
        )

    applied = apply_op(
        before,
        operation,
        provenance=None,
        profile=_profile(_facet_materialize),
    )

    capture = applied.operation_observation
    assert capture is not None
    assert applied.applied is True
    assert not capture.qualified
    assert capture.check.status is OperationAccountCheckStatus.UNSUPPORTED
    assert any(
        residual.code is OperationAccountCheckCode.TARGET_FACET_UNSUPPORTED
        for residual in capture.check.residuals
    )


def test_real_apply_seam_owns_repeal_parent_child_list_granularity_rule() -> None:
    operation = _operation(StructuralAction.REPEAL, op_id="capture-repeal")
    applied = apply_op(_before(), operation, provenance=None, profile=_profile())

    capture = applied.operation_observation
    assert capture is not None
    assert capture.qualified
    assert capture.receipt_binding.rule is ReceiptObservationRule.PARENT_CHILD_LIST
    assert capture.receipt_binding.effective_paths == ((),)


def test_real_apply_seam_captures_declared_noop_with_equal_heads() -> None:
    operation = _operation(op_id="capture-noop")

    def _noop(before: IRNode, _operation: LegalOperation) -> MaterializeResult[IRNode]:
        return MaterializeResult(
            new_state=before,
            applied=False,
            no_op=NoOpRecord(
                rule_id="capture.idempotent_replace.v1",
                reason_code="target_already_matches",
            ),
        )

    applied = apply_op(
        _before(),
        operation,
        provenance=None,
        profile=_profile(_noop),
    )

    capture = applied.operation_observation
    assert capture is not None
    assert capture.qualified
    assert capture.snapshot.no_op_record is not None
    assert applied.outcome.subtype is OperationOutcomeSubtype.DECLARED_NOOP


def test_real_apply_seam_captures_rejection_with_head_preservation() -> None:
    operation = _operation(op_id="capture-rejected")

    def _reject(before: IRNode, op: LegalOperation) -> MaterializeResult[IRNode]:
        return MaterializeResult(
            new_state=before,
            applied=False,
            failure=ApplyFailure(
                op=op,
                reason_code="CAPTURE.SYNTHETIC_REJECTED",
                message="synthetic rejection for production-path guard liveness",
                state=before,
            ),
        )

    applied = apply_op(
        _before(),
        operation,
        provenance=None,
        profile=_profile(_reject),
    )

    capture = applied.operation_observation
    assert capture is not None
    assert capture.qualified
    assert capture.snapshot.observed_paths == ()
    assert capture.snapshot.before_state_head == capture.snapshot.after_state_head
    assert capture.snapshot.outcome_residuals
    assert applied.outcome.subtype is OperationOutcomeSubtype.SKIPPED


def test_tampered_receipt_does_not_trigger_parent_child_list_adapter() -> None:
    operation = _operation(
        StructuralAction.INSERT,
        label="2",
        op_id="capture-tampered-receipt",
        text="inserted",
    )
    applied = apply_op(_before(), operation, provenance=None, profile=_profile())
    assert applied.write_receipt is not None
    assert applied.new_state is not None

    tampered = replace(
        applied.write_receipt,
        created_paths=((('section', '99'),),),
    )
    capture = capture_operation_observation(
        operation,
        _before(),
        applied.new_state,
        receipt=tampered,
        outcome_subtype=OperationOutcomeSubtype.LANDED,
    )

    assert capture.receipt_binding.rule is None
    assert capture.receipt_binding.producer_paths == ((('section', '99'),),)
    assert not capture.qualified
    assert capture.check.residuals


def test_tampered_observed_snapshot_is_rejected_by_checker() -> None:
    operation = _operation(
        StructuralAction.INSERT,
        label="2",
        op_id="capture-tampered-snapshot",
        text="inserted",
    )
    applied = apply_op(_before(), operation, provenance=None, profile=_profile())
    assert applied.operation_observation is not None
    capture = applied.operation_observation
    tampered_snapshot = replace(
        capture.snapshot,
        receipt_paths=capture.receipt_binding.producer_paths,
        audit_status="violation",
    )
    result = check_operation_observations(
        OperationObservationCheckInput(
            operation=operation,
            observation=tampered_snapshot,
        )
    )
    assert not result.verified


def test_capture_diff_is_independent_of_receipt_claim() -> None:
    operation = _operation(op_id="capture-diff-source")
    applied = apply_op(_before(), operation, provenance=None, profile=_profile())
    assert applied.new_state is not None
    assert applied.write_receipt is not None
    expected_paths = diff_ir_paths_identity_pruned(_before(), applied.new_state)
    capture = capture_operation_observation(
        operation,
        _before(),
        applied.new_state,
        receipt=applied.write_receipt,
        outcome_subtype=OperationOutcomeSubtype.LANDED,
    )
    assert capture.snapshot.observed_paths == expected_paths
    assert capture.receipt_binding.producer_paths != ()


def test_unresolved_identity_is_a_typed_capture_residual_not_a_crash() -> None:
    operation = replace(_operation(op_id="capture-unresolved"), source=None)
    applied = apply_op(_before(), operation, provenance=None, profile=_profile())

    capture = applied.operation_observation
    assert capture is not None
    assert not capture.qualified
    assert any(
        residual.code is OperationAccountCheckCode.IDENTITY_UNRESOLVED
        for residual in capture.check.residuals
    )
