"""Bounded production-path operation-family qualification matrix.

This is an evidence owner for the CO6/CO7 migration boundary, not another
replay dispatcher.  It consumes the apply-owned
``OperationObservationCapture`` rows and records, without dropping any row,
which action families currently qualify and which remain typed blockers.

The matrix is intentionally useful while the FI promotion batch's existing
group/occurrence finalizer remains the owner of its own batch contract.  It
does not infer precedence, prove atomic commit, or turn a qualified row into
mutation authority.
"""

from dataclasses import dataclass
from enum import StrEnum
from typing import ClassVar, Literal

from lawvm.core.operation_account_checker import (
    OperationAccountCheckCode,
    OperationAccountCheckStatus,
)
from lawvm.core.operation_observation import (
    OPERATION_OBSERVATION_CAPTURE_RULE_ID,
    ObservationCaptureSource,
    OperationObservationCapture,
)
from lawvm.core.semantic_types import StructuralAction

__all__ = [
    "OPERATION_FAMILY_MATRIX_RULE_ID",
    "OperationFamilyMatrixMismatch",
    "OperationFamilyQualificationMatrix",
    "OperationFamilyQualificationRow",
    "OperationFamilyQualificationStatus",
    "build_operation_family_qualification_matrix",
]

OPERATION_FAMILY_MATRIX_RULE_ID = (
    "core.operation_family_matrix.production_path.v1"
)


class OperationFamilyQualificationStatus(StrEnum):
    """Disposition of one apply-owned family observation row."""

    QUALIFIED = "qualified"
    BLOCKED = "blocked"


@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class OperationFamilyQualificationRow:
    """One operation row retained in the bounded qualification matrix."""

    operation_id: str
    action: StructuralAction
    status: OperationFamilyQualificationStatus
    checker_status: OperationAccountCheckStatus
    residual_codes: tuple[OperationAccountCheckCode, ...]
    capture_rule_id: str = OPERATION_OBSERVATION_CAPTURE_RULE_ID
    source: ObservationCaptureSource = ObservationCaptureSource.APPLY_TREE_DIFF

    replay_authorized: ClassVar[bool] = False

    def __post_init__(self) -> None:
        if type(self.operation_id) is not str or not self.operation_id.strip():
            raise ValueError("operation_id must be non-empty text")
        if type(self.action) is not StructuralAction:
            raise TypeError("action must be StructuralAction")
        if type(self.status) is not OperationFamilyQualificationStatus:
            raise TypeError("status must be OperationFamilyQualificationStatus")
        if type(self.checker_status) is not OperationAccountCheckStatus:
            raise TypeError("checker_status must be OperationAccountCheckStatus")
        if type(self.residual_codes) is not tuple or any(
            type(code) is not OperationAccountCheckCode
            for code in self.residual_codes
        ):
            raise TypeError("residual_codes must contain closed checker codes")
        if self.capture_rule_id != OPERATION_OBSERVATION_CAPTURE_RULE_ID:
            raise ValueError("row capture rule is not the apply-owned observation rule")
        if type(self.source) is not ObservationCaptureSource:
            raise TypeError("source must be ObservationCaptureSource")
        expected_status = (
            OperationFamilyQualificationStatus.QUALIFIED
            if self.checker_status is OperationAccountCheckStatus.VERIFIED
            else OperationFamilyQualificationStatus.BLOCKED
        )
        if self.status is not expected_status:
            raise ValueError("row status must agree with the independent checker status")


@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class OperationFamilyMatrixMismatch:
    """Typed matrix residual; no action-family row is silently reclassified."""

    operation_id: str
    action: StructuralAction | None
    code: Literal[
        "missing_required_family",
        "unexpected_family_status",
        "unclassified_family",
    ]
    detail: str

    replay_authorized: ClassVar[bool] = False

    def __post_init__(self) -> None:
        if type(self.operation_id) is not str or not self.operation_id.strip():
            raise ValueError("operation_id must be non-empty text")
        if self.action is not None and type(self.action) is not StructuralAction:
            raise TypeError("action must be StructuralAction or None")
        if self.code not in {
            "missing_required_family",
            "unexpected_family_status",
            "unclassified_family",
        }:
            raise ValueError("matrix mismatch code is outside the closed vocabulary")
        if type(self.detail) is not str or not self.detail.strip():
            raise ValueError("detail must be non-empty text")


@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class OperationFamilyQualificationMatrix:
    """Total family disposition over a supplied production observation set."""

    rows: tuple[OperationFamilyQualificationRow, ...]
    required_qualified_actions: tuple[StructuralAction, ...]
    required_blocked_actions: tuple[StructuralAction, ...]
    mismatches: tuple[OperationFamilyMatrixMismatch, ...] = ()
    rule_id: str = OPERATION_FAMILY_MATRIX_RULE_ID

    replay_authorized: ClassVar[bool] = False
    authorizes_mutation: ClassVar[bool] = False

    def __post_init__(self) -> None:
        if type(self.rows) is not tuple or any(
            type(row) is not OperationFamilyQualificationRow for row in self.rows
        ):
            raise TypeError("rows must contain OperationFamilyQualificationRow")
        _required_actions(
            self.required_qualified_actions,
            field_name="required_qualified_actions",
        )
        _required_actions(
            self.required_blocked_actions,
            field_name="required_blocked_actions",
        )
        if set(self.required_qualified_actions) & set(self.required_blocked_actions):
            raise ValueError("an action family cannot be required qualified and blocked")
        if type(self.mismatches) is not tuple or any(
            type(item) is not OperationFamilyMatrixMismatch
            for item in self.mismatches
        ):
            raise TypeError("mismatches must contain OperationFamilyMatrixMismatch")
        if self.rule_id != OPERATION_FAMILY_MATRIX_RULE_ID:
            raise ValueError("matrix rule id is not caller-selectable")
        operation_ids = tuple(row.operation_id for row in self.rows)
        if len(set(operation_ids)) != len(operation_ids):
            raise ValueError("matrix rows must contain one operation id each")

    @property
    def status(self) -> Literal["qualified", "blocked"]:
        return "qualified" if not self.mismatches else "blocked"

    @property
    def qualified(self) -> bool:
        return self.status == "qualified"

    @property
    def blocked_actions(self) -> tuple[StructuralAction, ...]:
        return tuple(
            row.action
            for row in self.rows
            if row.status is OperationFamilyQualificationStatus.BLOCKED
        )


def _required_actions(
    values: tuple[StructuralAction, ...],
    *,
    field_name: str,
) -> tuple[StructuralAction, ...]:
    if type(values) is not tuple or any(type(value) is not StructuralAction for value in values):
        raise TypeError(f"{field_name} must be an exact tuple of StructuralAction")
    if len(set(values)) != len(values):
        raise ValueError(f"{field_name} must not repeat an action family")
    return values


def build_operation_family_qualification_matrix(
    captures: tuple[OperationObservationCapture, ...],
    *,
    required_qualified_actions: tuple[StructuralAction, ...] = (
        StructuralAction.REPLACE,
        StructuralAction.INSERT,
        StructuralAction.REPEAL,
    ),
    required_blocked_actions: tuple[StructuralAction, ...] = (
        StructuralAction.RENUMBER,
        StructuralAction.MOVE,
        StructuralAction.HEADING_REPLACE,
        StructuralAction.TEXT_PATCH,
        StructuralAction.META,
    ),
) -> OperationFamilyQualificationMatrix:
    """Build a total matrix from real apply-owned capture rows.

    Required families must be represented by a capture.  A family observed with
    the opposite disposition emits an explicit mismatch, as does an observed
    family outside both required sets.  The function never turns an unsupported
    row into a qualified row and never discards an extra capture.
    """

    if type(captures) is not tuple or any(
        type(capture) is not OperationObservationCapture for capture in captures
    ):
        raise TypeError("captures must contain OperationObservationCapture values")
    qualified = _required_actions(
        required_qualified_actions,
        field_name="required_qualified_actions",
    )
    blocked = _required_actions(
        required_blocked_actions,
        field_name="required_blocked_actions",
    )
    if set(qualified) & set(blocked):
        raise ValueError("required action families must be disjoint")

    ordered_captures = tuple(
        sorted(captures, key=lambda capture: capture.operation.op_id)
    )
    rows = tuple(
        OperationFamilyQualificationRow(
            operation_id=capture.operation.op_id,
            action=capture.operation.action,
            status=(
                OperationFamilyQualificationStatus.QUALIFIED
                if capture.qualified
                else OperationFamilyQualificationStatus.BLOCKED
            ),
            checker_status=capture.check.status,
            residual_codes=tuple(
                residual.code for residual in capture.check.residuals
            ),
        )
        for capture in ordered_captures
    )
    seen_actions = {row.action for row in rows}
    mismatches: list[OperationFamilyMatrixMismatch] = []
    for action in (*qualified, *blocked):
        if action not in seen_actions:
            expected = (
                "qualified"
                if action in qualified
                else "blocked"
            )
            mismatches.append(
                OperationFamilyMatrixMismatch(
                    operation_id=f"family:{action.value}",
                    action=action,
                    code="missing_required_family",
                    detail=f"required {expected} family has no production capture row",
                )
            )
    for row in rows:
        expected_status = (
            OperationFamilyQualificationStatus.QUALIFIED
            if row.action in qualified
            else OperationFamilyQualificationStatus.BLOCKED
            if row.action in blocked
            else None
        )
        if expected_status is None:
            mismatches.append(
                OperationFamilyMatrixMismatch(
                    operation_id=row.operation_id,
                    action=row.action,
                    code="unclassified_family",
                    detail="production capture action is outside the declared matrix",
                )
            )
        elif row.status is not expected_status:
            mismatches.append(
                OperationFamilyMatrixMismatch(
                    operation_id=row.operation_id,
                    action=row.action,
                    code="unexpected_family_status",
                    detail=(
                        f"expected {expected_status.value} but observed "
                        f"{row.status.value}"
                    ),
                )
            )
    return OperationFamilyQualificationMatrix(
        rows=rows,
        required_qualified_actions=qualified,
        required_blocked_actions=blocked,
        mismatches=tuple(mismatches),
    )
