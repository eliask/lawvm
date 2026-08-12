"""Bounded FI actual-operation account qualification.

The FI promotion apply owner already retains an exact operation frame, immutable
before/after IR snapshots, and a landed receipt/audit pair for an applied
occurrence.  This adapter feeds only those typed primitive observations to the
core independent checker.  It is an evidence report, not a second apply
kernel, identity repair, rollback owner, or execution permit.

Rows whose terminal envelope does not provide a landed before/after pair and a
receipt remain rows in the report with a typed blocker.  In particular, the
adapter does not turn FI's idempotent no-write proposition into a core
``NoOpRecord`` or turn a finding/failure string into an operation residual.
Those conversions need their own named owner and remain outside this bounded
qualification lane.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import StrEnum
from typing import ClassVar, Final, Literal

from lawvm.core.operation_account_checker import (
    OperationAccountCheckCode,
    OperationAccountCheckStatus,
)
from lawvm.core.operation_calculus import OperationOutcomeSubtype
from lawvm.core.operation_observation import (
    OperationObservationCapture,
    capture_operation_observation,
)
from lawvm.core.semantic_types import IRNodeKind, StructuralAction
from lawvm.core.tree_ops import resolve
from lawvm.finland.promotion_apply_batch import FiPromotionApplyBatchClosed
from lawvm.finland.promotion_apply_occurrence import (
    FiPromotionApplyOccurrence,
    FiPromotionApplyTerminalStatus,
)
from lawvm.finland.operation_outcome_qualification import (
    FiOperationOutcomeQualificationReport,
    FiOperationOutcomeQualificationRow,
    qualify_fi_operation_outcomes,
)
from lawvm.substrate.canonical_json import JsonValue
from lawvm.substrate.roots import leaf_hash

__all__ = [
    "FI_OPERATION_ACCOUNT_QUALIFICATION_RULE_ID",
    "FI_OPERATION_ACCOUNT_QUALIFICATION_SCHEMA",
    "FI_OPERATION_ACCOUNT_OBSERVATION_FRAME_RULE_ID",
    "FiOperationAccountBlockerCode",
    "FiOperationAccountQualificationError",
    "FiOperationAccountQualificationReport",
    "FiOperationAccountQualificationRow",
    "FiOperationAccountQualificationStatus",
    "qualify_fi_operation_account_occurrence",
    "qualify_fi_operation_accounts",
]


FI_OPERATION_ACCOUNT_QUALIFICATION_SCHEMA: Final[str] = (
    "lawvm.finland.operation_account_qualification.internal.v0"
)
FI_OPERATION_ACCOUNT_QUALIFICATION_RULE_ID: Final[str] = (
    "fi.operation_account.actual_observation_checker.v1"
)
FI_OPERATION_ACCOUNT_OBSERVATION_FRAME_RULE_ID: Final[str] = (
    "fi.operation_account.observation_frame.single_hcontainer.v1"
)
_REPORT_DOMAIN: Final[str] = "fi.operation_account_qualification.v0"


class FiOperationAccountQualificationError(ValueError):
    """Malformed FI actual-operation qualification input."""


class FiOperationAccountQualificationStatus(StrEnum):
    QUALIFIED = "qualified"
    BLOCKED = "blocked"


class FiOperationAccountBlockerCode(StrEnum):
    """Blockers owned by this adapter, not guesses about legal semantics."""

    AFTER_STATE_MISSING = "FI.ACTUAL_AFTER_STATE_MISSING"
    LANDED_WRITE_EVIDENCE_MISSING = "FI.LANDED_WRITE_EVIDENCE_MISSING"
    NON_LANDED_OUTCOME_OWNER_MISSING = "FI.NON_LANDED_OUTCOME_OWNER_MISSING"
    NON_LANDED_OUTCOME_REPORT_BLOCKED = "FI.NON_LANDED_OUTCOME_REPORT_BLOCKED"
    NON_LANDED_ACCOUNT_FACTS_OWNER_MISSING = (
        "FI.NON_LANDED_ACCOUNT_FACTS_OWNER_MISSING"
    )
    CHECKER_RESIDUAL = "FI.INDEPENDENT_CHECKER_RESIDUAL"


def _text(value: object, field_name: str) -> str:
    if type(value) is not str or not value or value != value.strip():
        raise FiOperationAccountQualificationError(
            f"{field_name} must be non-empty stripped text"
        )
    return value


def _hash(value: object, field_name: str) -> str:
    value = _text(value, field_name)
    if len(value) != 71 or not value.startswith("sha256:"):
        raise FiOperationAccountQualificationError(
            f"{field_name} must be a sha256 content hash"
        )
    try:
        int(value[7:], 16)
    except ValueError as error:
        raise FiOperationAccountQualificationError(
            f"{field_name} must contain a hexadecimal digest"
        ) from error
    return value


@dataclass(frozen=True, slots=True)
class FiOperationAccountQualificationRow:
    """One retained FI occurrence and the checker result for its facts."""

    member_ordinal: int
    operation_id: str
    action: StructuralAction
    terminal_status: FiPromotionApplyTerminalStatus
    status: FiOperationAccountQualificationStatus
    checker_status: OperationAccountCheckStatus
    residual_codes: tuple[OperationAccountCheckCode, ...] = ()
    blocker_codes: tuple[FiOperationAccountBlockerCode, ...] = ()
    before_state_root: str = ""
    after_state_root: str = ""
    observed_path_count: int = 0
    receipt_op_id: str = ""
    observation_frame_rule_id: str = ""

    authorizes_mutation: ClassVar[bool] = False
    replay_authorized: ClassVar[bool] = False

    def __post_init__(self) -> None:
        if type(self.member_ordinal) is not int or self.member_ordinal < 0:
            raise FiOperationAccountQualificationError(
                "row.member_ordinal must be a non-negative integer"
            )
        _text(self.operation_id, "row.operation_id")
        if type(self.action) is not StructuralAction:
            raise FiOperationAccountQualificationError("row.action must be StructuralAction")
        if type(self.terminal_status) is not FiPromotionApplyTerminalStatus:
            raise FiOperationAccountQualificationError(
                "row.terminal_status must be FiPromotionApplyTerminalStatus"
            )
        if type(self.status) is not FiOperationAccountQualificationStatus:
            raise FiOperationAccountQualificationError(
                "row.status must be FiOperationAccountQualificationStatus"
            )
        if type(self.checker_status) is not OperationAccountCheckStatus:
            raise FiOperationAccountQualificationError(
                "row.checker_status must be OperationAccountCheckStatus"
            )
        if type(self.residual_codes) is not tuple or any(
            type(code) is not OperationAccountCheckCode for code in self.residual_codes
        ):
            raise FiOperationAccountQualificationError(
                "row.residual_codes must contain checker codes"
            )
        if type(self.blocker_codes) is not tuple or any(
            type(code) is not FiOperationAccountBlockerCode
            for code in self.blocker_codes
        ):
            raise FiOperationAccountQualificationError(
                "row.blocker_codes must contain FI blocker codes"
            )
        expected_status = (
            FiOperationAccountQualificationStatus.QUALIFIED
            if self.checker_status is OperationAccountCheckStatus.VERIFIED
            else FiOperationAccountQualificationStatus.BLOCKED
        )
        if self.status is not expected_status:
            raise FiOperationAccountQualificationError(
                "row.status must agree with checker_status"
            )
        if type(self.observed_path_count) is not int or self.observed_path_count < 0:
            raise FiOperationAccountQualificationError(
                "row.observed_path_count must be a non-negative integer"
            )
        for field_name, value in (
            ("before_state_root", self.before_state_root),
            ("after_state_root", self.after_state_root),
        ):
            if value:
                _hash(value, f"row.{field_name}")
        if self.receipt_op_id:
            _text(self.receipt_op_id, "row.receipt_op_id")
        if self.observation_frame_rule_id and (
            self.observation_frame_rule_id
            != FI_OPERATION_ACCOUNT_OBSERVATION_FRAME_RULE_ID
        ):
            raise FiOperationAccountQualificationError(
                "row.observation_frame_rule_id is not registered"
            )
        if self.checker_status is OperationAccountCheckStatus.VERIFIED:
            if self.blocker_codes or self.residual_codes:
                raise FiOperationAccountQualificationError(
                    "verified row cannot carry blockers or checker residuals"
                )
            if not self.before_state_root or not self.after_state_root:
                raise FiOperationAccountQualificationError(
                    "verified row must retain both actual state roots"
                )
            if not self.receipt_op_id and self.terminal_status is FiPromotionApplyTerminalStatus.APPLIED:
                raise FiOperationAccountQualificationError(
                    "verified applied row must retain its receipt id"
                )
        elif not self.blocker_codes and not self.residual_codes:
            raise FiOperationAccountQualificationError(
                "blocked row must retain a typed blocker or checker residual"
            )

    def to_canonical_dict(self) -> dict[str, JsonValue]:
        return {
            "schema": FI_OPERATION_ACCOUNT_QUALIFICATION_SCHEMA + ".row",
            "member_ordinal": self.member_ordinal,
            "operation_id": self.operation_id,
            "action": self.action.value,
            "terminal_status": self.terminal_status.value,
            "status": self.status.value,
            "checker_status": self.checker_status.value,
            "residual_codes": [code.value for code in self.residual_codes],
            "blocker_codes": [code.value for code in self.blocker_codes],
            "before_state_root": self.before_state_root,
            "after_state_root": self.after_state_root,
            "observed_path_count": self.observed_path_count,
            "receipt_op_id": self.receipt_op_id,
            "observation_frame_rule_id": self.observation_frame_rule_id,
            "authorizes_mutation": False,
            "replay_authorized": False,
        }


@dataclass(frozen=True, slots=True)
class FiOperationAccountQualificationReport:
    """Total read-only report over one closed FI apply batch."""

    execution_subject_root: str
    rows: tuple[FiOperationAccountQualificationRow, ...]
    rule_id: str = FI_OPERATION_ACCOUNT_QUALIFICATION_RULE_ID
    _outcome_report: FiOperationOutcomeQualificationReport | None = field(
        default=None,
        repr=False,
        compare=False,
    )
    outcome_report_root: str | None = field(init=False)
    outcome_report_status: Literal["qualified", "blocked"] | None = field(
        init=False
    )
    report_root: str = field(init=False)

    authorizes_mutation: ClassVar[bool] = False
    replay_authorized: ClassVar[bool] = False
    grants_execution_permit: ClassVar[bool] = False

    def __post_init__(self) -> None:
        _hash(self.execution_subject_root, "report.execution_subject_root")
        if type(self.rows) is not tuple or any(
            type(row) is not FiOperationAccountQualificationRow for row in self.rows
        ):
            raise FiOperationAccountQualificationError(
                "report.rows must contain typed qualification rows"
            )
        if not self.rows:
            raise FiOperationAccountQualificationError(
                "report.rows must retain the closed batch population"
            )
        if self.rule_id != FI_OPERATION_ACCOUNT_QUALIFICATION_RULE_ID:
            raise FiOperationAccountQualificationError("report.rule_id is not registered")
        member_ordinals = tuple(row.member_ordinal for row in self.rows)
        if len(set(member_ordinals)) != len(member_ordinals):
            raise FiOperationAccountQualificationError(
                "report.rows must retain one row per member ordinal"
            )
        outcome_report = self._outcome_report
        if outcome_report is not None:
            if type(outcome_report) is not FiOperationOutcomeQualificationReport:
                raise FiOperationAccountQualificationError(
                    "report._outcome_report must be exactly FiOperationOutcomeQualificationReport"
                )
            if not outcome_report.production_batch_bound:
                raise FiOperationAccountQualificationError(
                    "report._outcome_report must be bound to a production FI batch"
                )
            if outcome_report.recompute_report_root() != outcome_report.report_root:
                raise FiOperationAccountQualificationError(
                    "report._outcome_report root does not match its retained rows"
                )
            if outcome_report.execution_subject_root != self.execution_subject_root:
                raise FiOperationAccountQualificationError(
                    "report._outcome_report has a different execution subject"
                )
            if len(self.rows) != len(outcome_report.rows) or any(
                account_row.member_ordinal != outcome_row.member_ordinal
                or account_row.operation_id != outcome_row.operation_id
                or account_row.action is not outcome_row.action
                or account_row.terminal_status is not outcome_row.terminal_status
                or account_row.before_state_root != outcome_row.before_state_root
                or (
                    account_row.after_state_root
                    or None
                ) != outcome_row.after_state_root
                for account_row, outcome_row in zip(
                    self.rows, outcome_report.rows, strict=True
                )
            ):
                raise FiOperationAccountQualificationError(
                    "report._outcome_report rows do not bind to the account rows"
                )
            object.__setattr__(self, "outcome_report_root", outcome_report.report_root)
            object.__setattr__(self, "outcome_report_status", outcome_report.status)
        else:
            object.__setattr__(self, "outcome_report_root", None)
            object.__setattr__(self, "outcome_report_status", None)
        object.__setattr__(self, "report_root", leaf_hash(_REPORT_DOMAIN, self._body()))

    @property
    def status(self) -> FiOperationAccountQualificationStatus:
        return (
            FiOperationAccountQualificationStatus.QUALIFIED
            if all(row.status is FiOperationAccountQualificationStatus.QUALIFIED for row in self.rows)
            else FiOperationAccountQualificationStatus.BLOCKED
        )

    @property
    def qualified(self) -> bool:
        return self.status is FiOperationAccountQualificationStatus.QUALIFIED

    @property
    def outcome_report_bound(self) -> bool:
        """Whether terminal outcomes are crosswalked to the FI outcome owner."""

        return self._outcome_report is not None

    @property
    def outcome_report(self) -> FiOperationOutcomeQualificationReport | None:
        """Return the retained outcome evidence, never an execution permit."""

        return self._outcome_report

    def _body(self) -> dict[str, JsonValue]:
        return {
            "schema": FI_OPERATION_ACCOUNT_QUALIFICATION_SCHEMA,
            "execution_subject_root": self.execution_subject_root,
            "rows": [row.to_canonical_dict() for row in self.rows],
            "rule_id": self.rule_id,
            "outcome_report_bound": self.outcome_report_bound,
            "outcome_report_root": self.outcome_report_root,
            "outcome_report_status": self.outcome_report_status,
            "authorizes_mutation": False,
            "replay_authorized": False,
            "grants_execution_permit": False,
        }

    def to_canonical_dict(self) -> dict[str, JsonValue]:
        return {**self._body(), "report_root": self.report_root}


def _blocked_row(
    occurrence: FiPromotionApplyOccurrence,
    *,
    blocker: FiOperationAccountBlockerCode,
) -> FiOperationAccountQualificationRow:
    operation = occurrence.operation_frame.legal_operation
    return FiOperationAccountQualificationRow(
        member_ordinal=occurrence.member_ordinal,
        operation_id=operation.op_id,
        action=operation.action,
        terminal_status=occurrence.terminal_status,
        status=FiOperationAccountQualificationStatus.BLOCKED,
        checker_status=OperationAccountCheckStatus.UNCHECKABLE,
        blocker_codes=(blocker,),
        before_state_root=occurrence.before_state.snapshot_root,
        after_state_root=(
            occurrence.after_state.snapshot_root
            if occurrence.after_state is not None
            else ""
        ),
    )


def _qualify_occurrence(
    occurrence: FiPromotionApplyOccurrence,
    *,
    outcome_row: FiOperationOutcomeQualificationRow | None,
) -> FiOperationAccountQualificationRow:
    operation = occurrence.operation_frame.legal_operation
    if occurrence.after_state is None:
        return _blocked_row(
            occurrence,
            blocker=FiOperationAccountBlockerCode.AFTER_STATE_MISSING,
        )
    evidence = occurrence.landed_write_evidence
    if occurrence.terminal_status is not FiPromotionApplyTerminalStatus.APPLIED:
        if outcome_row is None:
            blocker = FiOperationAccountBlockerCode.NON_LANDED_OUTCOME_OWNER_MISSING
        elif outcome_row.residuals:
            blocker = FiOperationAccountBlockerCode.NON_LANDED_OUTCOME_REPORT_BLOCKED
        else:
            blocker = FiOperationAccountBlockerCode.NON_LANDED_ACCOUNT_FACTS_OWNER_MISSING
        return _blocked_row(
            occurrence,
            blocker=blocker,
        )
    if evidence is None:
        return _blocked_row(
            occurrence,
            blocker=FiOperationAccountBlockerCode.LANDED_WRITE_EVIDENCE_MISSING,
        )
    before_node = occurrence.before_state.to_ir_node()
    after_node = occurrence.after_state.to_ir_node()
    observation_frame_rule_id = ""
    # The FI apply snapshot is a body-local IRNode with one typed
    # target-resolving statutory hcontainer (supplement wrappers may coexist).
    # The receipt/LegalAddress waist is hcontainer-relative for this exact
    # shape.  Strip that one typed wrapper for the independent observation
    # only; never mutate or re-root retained snapshots or the legal operation.
    if before_node.kind is IRNodeKind.BODY and after_node.kind is IRNodeKind.BODY:
        target_path = occurrence.operation_frame.legal_operation.target.path
        before_candidates = tuple(
            child
            for child in before_node.children
            if child.kind is IRNodeKind.HCONTAINER
            and resolve(child, target_path) is not None
        )
        after_candidates = tuple(
            child
            for child in after_node.children
            if child.kind is IRNodeKind.HCONTAINER
            and resolve(child, target_path) is not None
        )
        if len(before_candidates) == 1 and len(after_candidates) == 1:
            before_node = before_candidates[0]
            after_node = after_candidates[0]
            observation_frame_rule_id = FI_OPERATION_ACCOUNT_OBSERVATION_FRAME_RULE_ID
    capture: OperationObservationCapture = capture_operation_observation(
        operation,
        before_node,
        after_node,
        receipt=evidence.receipt,
        outcome_subtype=OperationOutcomeSubtype.LANDED,
    )
    checker = capture.check
    return FiOperationAccountQualificationRow(
        member_ordinal=occurrence.member_ordinal,
        operation_id=operation.op_id,
        action=operation.action,
        terminal_status=occurrence.terminal_status,
        status=(
            FiOperationAccountQualificationStatus.QUALIFIED
            if checker.status is OperationAccountCheckStatus.VERIFIED
            else FiOperationAccountQualificationStatus.BLOCKED
        ),
        checker_status=checker.status,
        residual_codes=tuple(residual.code for residual in checker.residuals),
        blocker_codes=(
            ()
            if checker.status is OperationAccountCheckStatus.VERIFIED
            else (FiOperationAccountBlockerCode.CHECKER_RESIDUAL,)
        ),
        before_state_root=occurrence.before_state.snapshot_root,
        after_state_root=occurrence.after_state.snapshot_root,
        observed_path_count=len(capture.snapshot.observed_paths),
        receipt_op_id=evidence.receipt.op_id,
        observation_frame_rule_id=observation_frame_rule_id,
    )


def qualify_fi_operation_account_occurrence(
    occurrence: FiPromotionApplyOccurrence,
    *,
    outcome_row: FiOperationOutcomeQualificationRow | None = None,
) -> FiOperationAccountQualificationRow:
    """Run the existing independent checker for one FI occurrence.

    This is a phase-local adapter for sequential singleton accounting.  It
    delegates to the same implementation as the closed-batch report and does
    not accept a producer-composed account root or a caller-selected status.
    """

    if type(occurrence) is not FiPromotionApplyOccurrence:
        raise TypeError("occurrence must be exactly FiPromotionApplyOccurrence")
    return _qualify_occurrence(occurrence, outcome_row=outcome_row)


def qualify_fi_operation_accounts(
    batch: FiPromotionApplyBatchClosed,
    *,
    outcome_report: FiOperationOutcomeQualificationReport | None = None,
) -> FiOperationAccountQualificationReport:
    """Check actual FI operation rows without consuming producer accounts."""

    if type(batch) is not FiPromotionApplyBatchClosed:
        raise TypeError("batch must be exactly FiPromotionApplyBatchClosed")
    if outcome_report is not None and type(
        outcome_report
    ) is not FiOperationOutcomeQualificationReport:
        raise TypeError(
            "outcome_report must be exactly FiOperationOutcomeQualificationReport"
        )
    expected_outcome_report = qualify_fi_operation_outcomes(batch)
    if outcome_report is None:
        outcome_report = expected_outcome_report
    elif outcome_report.report_root != expected_outcome_report.report_root:
        raise FiOperationAccountQualificationError(
            "outcome_report does not reproduce the exact FI batch outcomes"
        )
    rows = tuple(
        _qualify_occurrence(
            occurrence,
            outcome_row=(
                outcome_report.rows[index]
                if outcome_report is not None and index < len(outcome_report.rows)
                else None
            ),
        )
        for index, occurrence in enumerate(batch.ordered_occurrences)
    )
    return FiOperationAccountQualificationReport(
        execution_subject_root=batch.execution_subject_root,
        rows=rows,
        _outcome_report=outcome_report,
    )
