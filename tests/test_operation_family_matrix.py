"""Production-apply family matrix for the bounded CO6/CO7 tranche."""

from __future__ import annotations

from dataclasses import replace

from lawvm.core.apply_seam import ApplyFailure, ApplyProfile, MaterializeResult, apply_op
from lawvm.core.ir import (
    IRNode,
    LegalAddress,
    LegalOperation,
    TextPatchSpec,
    TextSelector,
)
from lawvm.core.operation_family_matrix import (
    OperationFamilyQualificationStatus,
    build_operation_family_qualification_matrix,
)
from lawvm.core.operation_account_checker import OperationAccountCheckStatus
from lawvm.core.operation_observation import OperationObservationCapture
from lawvm.core.semantic_types import StructuralAction, TextPatchKindEnum

from tests.test_operation_observation_capture import (
    _before,
    _materialize,
    _operation,
)


def _reject(
    before: IRNode, operation: LegalOperation
) -> MaterializeResult[IRNode]:
    return MaterializeResult(
        new_state=before,
        applied=False,
        failure=ApplyFailure(
            op=operation,
            reason_code="MATRIX.UNSUPPORTED_FAMILY",
            message="bounded family matrix keeps this action as a typed blocker",
            state=before,
        ),
    )


def _apply_capture(
    operation: LegalOperation,
    *,
    materializer=_materialize,
) -> OperationObservationCapture:
    applied = apply_op(
        _before(),
        operation,
        provenance=None,
        profile=ApplyProfile(
            jurisdiction="operation-family-matrix",
            materializer=materializer,
            boundary_mode="off",
            emit_receipts=True,
        ),
    )
    capture = applied.operation_observation
    assert capture is not None
    return capture


def _blocked_operation(
    action: StructuralAction, *, op_id: str
) -> LegalOperation:
    if action in {StructuralAction.RENUMBER, StructuralAction.MOVE}:
        # Construct from a valid replace carrier, then replace all fields at
        # once; LegalOperation validates MOVE before a later dataclass
        # replacement could supply its required destination.
        return replace(
            _operation(op_id=op_id),
            action=action,
            destination=LegalAddress(path=(("section", "2"),)),
        )
    return _operation(action, op_id=op_id)


def test_real_apply_path_matrix_qualifies_nodes_and_blocks_other_families() -> None:
    captures = (
        _apply_capture(_operation(op_id="matrix-replace")),
        _apply_capture(
            _operation(
                StructuralAction.INSERT,
                label="2",
                op_id="matrix-insert",
                text="inserted",
            )
        ),
        _apply_capture(
            _operation(StructuralAction.REPEAL, op_id="matrix-repeal")
        ),
        *tuple(
            _apply_capture(
                _blocked_operation(
                    action, op_id=f"matrix-blocked-{action.value}"
                ),
                materializer=_reject,
            )
            for action in (
                StructuralAction.RENUMBER,
                StructuralAction.MOVE,
                StructuralAction.HEADING_REPLACE,
                StructuralAction.TEXT_PATCH,
                StructuralAction.META,
            )
        ),
    )

    matrix = build_operation_family_qualification_matrix(captures)

    assert matrix.qualified
    assert matrix.mismatches == ()
    assert {
        row.action
        for row in matrix.rows
        if row.status is OperationFamilyQualificationStatus.BLOCKED
    } == {
        StructuralAction.RENUMBER,
        StructuralAction.MOVE,
        StructuralAction.HEADING_REPLACE,
        StructuralAction.TEXT_PATCH,
        StructuralAction.META,
    }
    assert matrix.replay_authorized is False
    assert matrix.authorizes_mutation is False


def test_family_matrix_keeps_missing_and_wrong_status_typed() -> None:
    replace_capture = _apply_capture(_operation(op_id="matrix-only-replace"))
    matrix = build_operation_family_qualification_matrix(
        (replace_capture,),
        required_qualified_actions=(StructuralAction.REPLACE,),
        required_blocked_actions=(StructuralAction.TEXT_PATCH,),
    )

    assert not matrix.qualified
    assert {item.code for item in matrix.mismatches} == {
        "missing_required_family",
    }
    assert any(
        item.action is StructuralAction.TEXT_PATCH for item in matrix.mismatches
    )


def test_family_matrix_rejects_opposite_and_unclassified_production_rows() -> None:
    applied_replace = _apply_capture(_operation(op_id="matrix-rejected-replace"))
    # Deliberately tamper only the checker disposition after the real apply
    # capture.  The matrix must retain the row and expose the contradiction;
    # it must not silently accept a producer-side status mutation.
    rejected_replace = replace(
        applied_replace,
        check=replace(
            applied_replace.check,
            status=OperationAccountCheckStatus.REJECTED,
        ),
    )
    unclassified_insert = _apply_capture(
        _operation(
            StructuralAction.INSERT,
            label="2",
            op_id="matrix-unclassified-insert",
            text="inserted",
        )
    )

    matrix = build_operation_family_qualification_matrix(
        (rejected_replace, unclassified_insert),
        required_qualified_actions=(StructuralAction.REPLACE,),
        required_blocked_actions=(),
    )

    assert not matrix.qualified
    assert {
        item.code for item in matrix.mismatches
    } == {"unexpected_family_status", "unclassified_family"}


def test_family_matrix_does_not_accept_replace_shaped_text_patch() -> None:
    """A patch carrier cannot borrow the qualified whole-node replace row."""

    patch_operation = replace(
        _operation(op_id="matrix-replace-text-patch"),
        text_patch=TextPatchSpec(
            kind=TextPatchKindEnum.REPLACE,
            selector=TextSelector(match_text="old one"),
            replacement="new one",
        ),
    )
    captures = (
        _apply_capture(_operation(op_id="matrix-replace")),
        _apply_capture(
            _operation(
                StructuralAction.INSERT,
                label="2",
                op_id="matrix-insert",
                text="inserted",
            )
        ),
        _apply_capture(
            _operation(StructuralAction.REPEAL, op_id="matrix-repeal")
        ),
        *tuple(
            _apply_capture(
                _blocked_operation(
                    action, op_id=f"matrix-blocked-{action.value}"
                ),
                materializer=_reject,
            )
            for action in (
                StructuralAction.RENUMBER,
                StructuralAction.MOVE,
                StructuralAction.HEADING_REPLACE,
                StructuralAction.TEXT_PATCH,
                StructuralAction.META,
            )
        ),
        _apply_capture(patch_operation),
    )

    matrix = build_operation_family_qualification_matrix(captures)

    assert not matrix.qualified
    assert any(
        mismatch.code == "unexpected_family_status"
        and mismatch.operation_id == patch_operation.op_id
        for mismatch in matrix.mismatches
    )
