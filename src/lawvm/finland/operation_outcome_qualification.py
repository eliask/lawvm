"""Evidence-only FI terminal-outcome qualification.

The FI apply owner already emits a typed terminal status for every retained
occurrence.  This adapter closes the outcome-conservation seam without
turning that status into a replay result or a core ``NoOpRecord``.  In
particular, an idempotent no-write observation is retained as FI evidence and
is only mapped to the descriptive ``declared_noop`` disposition here.

This is deliberately separate from operation-account qualification: source
identity, independently checked state, and receipt/footprint proof remain
their own blockers.  A known terminal status with a complete typed witness is
enough to close the *outcome* axis, not the operation account or replay
authority.
"""

from dataclasses import dataclass, field
from enum import StrEnum
from typing import ClassVar, Final, Literal, assert_never

from lawvm.core.semantic_types import StructuralAction
from lawvm.finland.promotion_apply_batch import FiPromotionApplyBatchClosed
from lawvm.finland.promotion_apply_occurrence import (
    FiPromotionApplyOccurrence,
    FiPromotionApplyTerminalStatus,
)
from lawvm.substrate.canonical_json import JsonValue
from lawvm.substrate.roots import leaf_hash

__all__ = [
    "FI_OPERATION_OUTCOME_QUALIFICATION_RULE_ID",
    "FI_OPERATION_OUTCOME_QUALIFICATION_SCHEMA",
    "FiOperationOutcomeDisposition",
    "FiOperationOutcomeQualificationError",
    "FiOperationOutcomeQualificationReport",
    "FiOperationOutcomeQualificationRow",
    "FiOperationOutcomeResidual",
    "FiOperationOutcomeResidualCode",
    "FiOperationOutcomeSubtype",
    "qualify_fi_operation_outcome_occurrence",
    "qualify_fi_operation_outcomes",
]

FI_OPERATION_OUTCOME_QUALIFICATION_SCHEMA: Final[str] = (
    "lawvm.finland.operation_outcome_qualification.internal.v0"
)
FI_OPERATION_OUTCOME_QUALIFICATION_RULE_ID: Final[str] = (
    "fi.operation_outcome.total_terminal_status.v1"
)
_REPORT_DOMAIN: Final[str] = "fi.operation_outcome_qualification.v0"


class FiOperationOutcomeQualificationError(ValueError):
    """Malformed outcome-qualification input or carrier."""


class FiOperationOutcomeDisposition(StrEnum):
    """Descriptive top-level disposition; none authorizes replay."""

    APPLIED = "applied"
    DECLARED_NOOP = "declared_noop"
    REJECTED = "rejected"


class FiOperationOutcomeSubtype(StrEnum):
    """Closed FI projection of the terminal outcome axis."""

    LANDED = "landed"
    DECLARED_NOOP = "declared_noop"
    FAILED_CANDIDATE_WRITE = "failed_candidate_write"
    UNCHECKABLE = "uncheckable"


class FiOperationOutcomeResidualCode(StrEnum):
    """Named gaps retained when a terminal status lacks its typed witness."""

    AFTER_STATE_MISSING = "after_state_missing"
    LANDED_WRITE_EVIDENCE_MISSING = "landed_write_evidence_missing"
    STATE_CHANGE_WITHOUT_LANDED_EVIDENCE = "state_change_without_landed_evidence"
    IDEMPOTENT_NOOP_WITNESS_MISSING = "idempotent_noop_witness_missing"
    IDEMPOTENT_NOOP_STATE_MISMATCH = "idempotent_noop_state_mismatch"
    FAILED_RECORD_MISSING = "failed_record_missing"
    EXCEPTION_WITNESS_MISSING = "exception_witness_missing"


@dataclass(frozen=True, slots=True)
class FiOperationOutcomeResidual:
    """One FI terminal witness gap; this carrier cannot authorize mutation."""

    code: FiOperationOutcomeResidualCode | str
    detail: str
    source: Literal["terminal", "failed_record", "exception"]

    authorizes_mutation: ClassVar[bool] = False
    replay_authorized: ClassVar[bool] = False

    def __post_init__(self) -> None:
        if not isinstance(self.code, (FiOperationOutcomeResidualCode, str)):
            raise TypeError("outcome residual code must be a string or closed code")
        if type(self.detail) is not str or not self.detail.strip():
            raise ValueError("outcome residual detail must be non-empty text")
        if self.source not in {"terminal", "failed_record", "exception"}:
            raise ValueError("outcome residual source is outside the closed vocabulary")

    def to_canonical_dict(self) -> dict[str, JsonValue]:
        return {
            "code": str(self.code),
            "detail": self.detail,
            "source": self.source,
            "authorizes_mutation": False,
            "replay_authorized": False,
        }


def _hash(value: str, field_name: str) -> str:
    if type(value) is not str or len(value) != 71 or not value.startswith("sha256:"):
        raise FiOperationOutcomeQualificationError(
            f"{field_name} must be a canonical sha256 content hash"
        )
    if any(character not in "0123456789abcdef" for character in value[7:]):
        raise FiOperationOutcomeQualificationError(
            f"{field_name} must contain a lowercase hexadecimal digest"
        )
    return value


def _text(value: str, field_name: str) -> str:
    if type(value) is not str or not value or value != value.strip():
        raise FiOperationOutcomeQualificationError(
            f"{field_name} must be non-empty stripped text"
        )
    return value


@dataclass(frozen=True, slots=True)
class FiOperationOutcomeQualificationRow:
    """One total, occurrence-bound FI outcome row."""

    member_ordinal: int
    apply_sequence_ordinal: int
    subject_leaf_hash: str
    operation_id: str
    action: StructuralAction
    terminal_status: FiPromotionApplyTerminalStatus
    disposition: FiOperationOutcomeDisposition
    subtype: FiOperationOutcomeSubtype
    before_state_root: str
    after_state_root: str | None
    residuals: tuple[FiOperationOutcomeResidual, ...] = ()
    failed_record_count: int = 0
    exception_phase: str | None = None
    exception_type: str = ""
    exception_diagnostic: str = ""
    # These flags are deliberately evidence fields, not permits.  A row
    # cannot claim a successful terminal outcome merely by choosing a
    # disposition/subtype; the production mapper sets the matching flag only
    # after checking the occurrence-local typed witness.
    landed_witness_present: bool = False
    noop_witness_present: bool = False
    failed_witness_present: bool = False
    exception_witness_present: bool = False

    authorizes_mutation: ClassVar[bool] = False
    replay_authorized: ClassVar[bool] = False

    def __post_init__(self) -> None:
        if type(self.member_ordinal) is not int or self.member_ordinal < 0:
            raise FiOperationOutcomeQualificationError(
                "row.member_ordinal must be a non-negative integer"
            )
        if (
            type(self.apply_sequence_ordinal) is not int
            or self.apply_sequence_ordinal < 0
        ):
            raise FiOperationOutcomeQualificationError(
                "row.apply_sequence_ordinal must be a non-negative integer"
            )
        _hash(self.subject_leaf_hash, "row.subject_leaf_hash")
        _text(self.operation_id, "row.operation_id")
        if type(self.action) is not StructuralAction:
            raise FiOperationOutcomeQualificationError("row.action must be StructuralAction")
        if type(self.terminal_status) is not FiPromotionApplyTerminalStatus:
            raise FiOperationOutcomeQualificationError(
                "row.terminal_status must be FiPromotionApplyTerminalStatus"
            )
        if type(self.disposition) is not FiOperationOutcomeDisposition:
            raise FiOperationOutcomeQualificationError("row.disposition is not registered")
        if type(self.subtype) is not FiOperationOutcomeSubtype:
            raise FiOperationOutcomeQualificationError("row.subtype is not registered")
        _hash(self.before_state_root, "row.before_state_root")
        if self.after_state_root is not None:
            _hash(self.after_state_root, "row.after_state_root")
        if type(self.residuals) is not tuple or any(
            type(value) is not FiOperationOutcomeResidual for value in self.residuals
        ):
            raise FiOperationOutcomeQualificationError("row.residuals must be typed")
        if type(self.failed_record_count) is not int or self.failed_record_count < 0:
            raise FiOperationOutcomeQualificationError(
                "row.failed_record_count must be a non-negative integer"
            )
        if self.exception_phase is not None:
            _text(self.exception_phase, "row.exception_phase")
        for field_name, value in (
            ("exception_type", self.exception_type),
            ("exception_diagnostic", self.exception_diagnostic),
        ):
            if type(value) is not str or len(value) > 400:
                raise FiOperationOutcomeQualificationError(
                    f"row.{field_name} must be bounded text"
                )
        for field_name, value in (
            ("landed_witness_present", self.landed_witness_present),
            ("noop_witness_present", self.noop_witness_present),
            ("failed_witness_present", self.failed_witness_present),
            ("exception_witness_present", self.exception_witness_present),
        ):
            if type(value) is not bool:
                raise FiOperationOutcomeQualificationError(
                    f"row.{field_name} must be bool"
                )
        if self.terminal_status is FiPromotionApplyTerminalStatus.APPLIED:
            if self.disposition is FiOperationOutcomeDisposition.APPLIED:
                if (
                    self.subtype is not FiOperationOutcomeSubtype.LANDED
                    or self.after_state_root is None
                    or not self.landed_witness_present
                    or self.residuals
                ):
                    raise FiOperationOutcomeQualificationError(
                        "APPLIED terminal requires a landed subtype, after-state, "
                        "landed witness, and no residuals"
                    )
            elif self.disposition is FiOperationOutcomeDisposition.REJECTED:
                if (
                    self.subtype is not FiOperationOutcomeSubtype.UNCHECKABLE
                    or not self.residuals
                    or self.landed_witness_present
                ):
                    raise FiOperationOutcomeQualificationError(
                        "rejected APPLIED terminal requires an uncheckable "
                        "residual and no landed witness"
                    )
            else:
                raise FiOperationOutcomeQualificationError(
                    "APPLIED terminal cannot be declared_noop"
                )
        elif self.terminal_status is FiPromotionApplyTerminalStatus.NO_APPLY_PASS:
            if self.disposition is FiOperationOutcomeDisposition.DECLARED_NOOP:
                if (
                    self.subtype is not FiOperationOutcomeSubtype.DECLARED_NOOP
                    or self.before_state_root != self.after_state_root
                    or not self.noop_witness_present
                    or self.residuals
                ):
                    raise FiOperationOutcomeQualificationError(
                        "declared-noop terminal requires an unchanged state, "
                        "noop witness, and no residuals"
                    )
            elif self.disposition is FiOperationOutcomeDisposition.REJECTED:
                if (
                    self.subtype is not FiOperationOutcomeSubtype.UNCHECKABLE
                    or not self.residuals
                    or self.noop_witness_present
                ):
                    raise FiOperationOutcomeQualificationError(
                        "rejected NO_APPLY_PASS requires an uncheckable residual "
                        "and no noop witness"
                    )
            else:
                raise FiOperationOutcomeQualificationError(
                    "NO_APPLY_PASS cannot be applied"
                )
        elif self.terminal_status is FiPromotionApplyTerminalStatus.APPLY_FAILED:
            if self.disposition is not FiOperationOutcomeDisposition.REJECTED:
                raise FiOperationOutcomeQualificationError(
                    "APPLY_FAILED terminal must be rejected"
                )
            if self.failed_record_count > 0:
                if (
                    self.subtype is not FiOperationOutcomeSubtype.FAILED_CANDIDATE_WRITE
                    or not self.failed_witness_present
                ):
                    raise FiOperationOutcomeQualificationError(
                        "APPLY_FAILED with records requires its failed subtype "
                        "and witness"
                    )
            elif (
                self.subtype is not FiOperationOutcomeSubtype.UNCHECKABLE
                or not self.residuals
                or self.failed_witness_present
            ):
                raise FiOperationOutcomeQualificationError(
                    "APPLY_FAILED without records requires an uncheckable residual"
                )
        elif self.terminal_status is FiPromotionApplyTerminalStatus.APPLY_EXCEPTION:
            if (
                self.disposition is not FiOperationOutcomeDisposition.REJECTED
                or self.subtype is not FiOperationOutcomeSubtype.UNCHECKABLE
            ):
                raise FiOperationOutcomeQualificationError(
                    "APPLY_EXCEPTION must be an uncheckable rejection"
                )
            if self.exception_witness_present:
                if (
                    self.exception_phase is None
                    or not self.exception_type
                    or not self.exception_diagnostic
                    or self.residuals
                ):
                    raise FiOperationOutcomeQualificationError(
                        "APPLY_EXCEPTION witness requires phase/type/diagnostic "
                        "and no residuals"
                    )
            elif not self.residuals:
                raise FiOperationOutcomeQualificationError(
                    "APPLY_EXCEPTION without witness requires a residual"
                )
        else:
            raise FiOperationOutcomeQualificationError(
                "terminal status is outside the closed FI outcome matrix"
            )

    def to_canonical_dict(self) -> dict[str, JsonValue]:
        return {
            "schema": FI_OPERATION_OUTCOME_QUALIFICATION_SCHEMA + ".row",
            "member_ordinal": self.member_ordinal,
            "apply_sequence_ordinal": self.apply_sequence_ordinal,
            "subject_leaf_hash": self.subject_leaf_hash,
            "operation_id": self.operation_id,
            "action": self.action.value,
            "terminal_status": self.terminal_status.value,
            "disposition": self.disposition.value,
            "subtype": self.subtype.value,
            "before_state_root": self.before_state_root,
            "after_state_root": self.after_state_root,
            "residuals": [value.to_canonical_dict() for value in self.residuals],
            "failed_record_count": self.failed_record_count,
            "exception_phase": self.exception_phase,
            "exception_type": self.exception_type,
            "exception_diagnostic": self.exception_diagnostic,
            "landed_witness_present": self.landed_witness_present,
            "noop_witness_present": self.noop_witness_present,
            "failed_witness_present": self.failed_witness_present,
            "exception_witness_present": self.exception_witness_present,
            "authorizes_mutation": False,
            "replay_authorized": False,
        }


@dataclass(frozen=True, slots=True)
class FiOperationOutcomeQualificationReport:
    """Total outcome-axis report over one closed FI apply batch."""

    execution_subject_root: str
    rows: tuple[FiOperationOutcomeQualificationRow, ...]
    rule_id: str = FI_OPERATION_OUTCOME_QUALIFICATION_RULE_ID
    report_root: str = field(init=False)
    # Only the production adapter supplies this exact closed-batch owner.  A
    # report constructed directly remains useful as evidence but cannot claim
    # that its rows were qualified from a live FI batch.
    _production_batch: FiPromotionApplyBatchClosed | None = field(
        default=None,
        repr=False,
        compare=False,
    )

    authorizes_mutation: ClassVar[bool] = False
    replay_authorized: ClassVar[bool] = False
    grants_execution_permit: ClassVar[bool] = False

    def __post_init__(self) -> None:
        _hash(self.execution_subject_root, "report.execution_subject_root")
        if type(self.rows) is not tuple or any(
            type(row) is not FiOperationOutcomeQualificationRow for row in self.rows
        ):
            raise FiOperationOutcomeQualificationError("report.rows must be typed")
        if not self.rows:
            raise FiOperationOutcomeQualificationError(
                "report.rows must retain the closed batch population"
            )
        if self.rule_id != FI_OPERATION_OUTCOME_QUALIFICATION_RULE_ID:
            raise FiOperationOutcomeQualificationError("report.rule_id is not registered")
        ordinals = tuple(row.member_ordinal for row in self.rows)
        if len(set(ordinals)) != len(ordinals):
            raise FiOperationOutcomeQualificationError(
                "report.rows must retain one row per member ordinal"
            )
        if self._production_batch is not None:
            _validate_batch(self._production_batch)
            if self._production_batch.execution_subject_root != self.execution_subject_root:
                raise FiOperationOutcomeQualificationError(
                    "report production batch has a different execution subject"
                )
            expected_rows = tuple(
                _row(occurrence)
                for occurrence in self._production_batch.ordered_occurrences
            )
            if self.rows != expected_rows:
                raise FiOperationOutcomeQualificationError(
                    "report rows do not reproduce the bound FI batch outcomes"
                )
        object.__setattr__(self, "report_root", self.recompute_report_root())

    @property
    def qualified(self) -> bool:
        return self._production_batch is not None and not any(
            row.residuals for row in self.rows
        )

    @property
    def production_batch_bound(self) -> bool:
        """Whether this report was built from the exact FI batch owner."""

        return self._production_batch is not None

    @property
    def status(self) -> Literal["qualified", "blocked"]:
        return "qualified" if self.qualified else "blocked"

    def _body(self) -> dict[str, JsonValue]:
        return {
            "schema": FI_OPERATION_OUTCOME_QUALIFICATION_SCHEMA,
            "execution_subject_root": self.execution_subject_root,
            "rows": [row.to_canonical_dict() for row in self.rows],
            "rule_id": self.rule_id,
            "production_batch_bound": self.production_batch_bound,
            "authorizes_mutation": False,
            "replay_authorized": False,
            "grants_execution_permit": False,
        }

    def to_canonical_dict(self) -> dict[str, JsonValue]:
        return {**self._body(), "report_root": self.report_root}

    def recompute_report_root(self) -> str:
        """Rebuild the evidence root from the retained outcome rows."""

        return leaf_hash(_REPORT_DOMAIN, self._body())


def _residual(
    code: FiOperationOutcomeResidualCode,
    detail: str,
    source: Literal["terminal", "failed_record", "exception"],
) -> FiOperationOutcomeResidual:
    return FiOperationOutcomeResidual(code=code, detail=detail, source=source)


def _validate_batch(batch: FiPromotionApplyBatchClosed) -> None:
    """Validate the exact production owner before deriving any report rows."""

    if type(batch) is not FiPromotionApplyBatchClosed:
        raise TypeError("batch must be exactly FiPromotionApplyBatchClosed")
    if type(batch.ordered_occurrences) is not tuple or any(
        type(occurrence) is not FiPromotionApplyOccurrence
        for occurrence in batch.ordered_occurrences
    ):
        raise FiOperationOutcomeQualificationError(
            "closed batch must retain an exact tuple of FI occurrence carriers"
        )
    sequence_ordinals = tuple(
        occurrence.apply_sequence_ordinal
        for occurrence in batch.ordered_occurrences
    )
    if sequence_ordinals != tuple(range(len(sequence_ordinals))):
        raise FiOperationOutcomeQualificationError(
            "closed batch occurrence sequence must be contiguous and ordered"
        )
    if any(
        occurrence.execution_subject_root != batch.execution_subject_root
        for occurrence in batch.ordered_occurrences
    ):
        raise FiOperationOutcomeQualificationError(
            "closed batch occurrence is bound to a different execution subject"
        )


def _row(occurrence: FiPromotionApplyOccurrence) -> FiOperationOutcomeQualificationRow:
    operation = occurrence.operation_frame.legal_operation
    terminal = occurrence.terminal_status
    before_root = occurrence.before_state.snapshot_root
    after = occurrence.after_state
    after_root = after.snapshot_root if after is not None else None
    residuals: list[FiOperationOutcomeResidual] = []
    disposition = FiOperationOutcomeDisposition.REJECTED
    subtype = FiOperationOutcomeSubtype.UNCHECKABLE
    landed_witness_present = False
    noop_witness_present = False
    failed_witness_present = False
    exception_witness_present = False

    if terminal is FiPromotionApplyTerminalStatus.APPLIED:
        if after is None:
            residuals.append(
                _residual(
                    FiOperationOutcomeResidualCode.AFTER_STATE_MISSING,
                    "APPLIED terminal has no typed after-state snapshot",
                    "terminal",
                )
            )
        elif not occurrence.state_identity_changed:
            residuals.append(
                _residual(
                    FiOperationOutcomeResidualCode.STATE_CHANGE_WITHOUT_LANDED_EVIDENCE,
                    "APPLIED terminal did not report a state change or an explicit no-op witness",
                    "terminal",
                )
            )
        elif occurrence.landed_write_evidence is None:
            residuals.append(
                _residual(
                    FiOperationOutcomeResidualCode.LANDED_WRITE_EVIDENCE_MISSING,
                    "APPLIED terminal lacks its typed receipt/audit landed pair",
                    "terminal",
                )
            )
        else:
            disposition = FiOperationOutcomeDisposition.APPLIED
            subtype = FiOperationOutcomeSubtype.LANDED
            landed_witness_present = True
    elif terminal is FiPromotionApplyTerminalStatus.NO_APPLY_PASS:
        observation = occurrence.idempotent_no_write_observation
        if observation is None:
            residuals.append(
                _residual(
                    FiOperationOutcomeResidualCode.IDEMPOTENT_NOOP_WITNESS_MISSING,
                    "NO_APPLY_PASS lacks the exact FI idempotent no-write observation",
                    "terminal",
                )
            )
        elif after is None or before_root != after_root:
            residuals.append(
                _residual(
                    FiOperationOutcomeResidualCode.IDEMPOTENT_NOOP_STATE_MISMATCH,
                    "idempotent no-write observation does not retain an unchanged after-state",
                    "terminal",
                )
            )
        else:
            disposition = FiOperationOutcomeDisposition.DECLARED_NOOP
            subtype = FiOperationOutcomeSubtype.DECLARED_NOOP
            noop_witness_present = True
    elif terminal is FiPromotionApplyTerminalStatus.APPLY_FAILED:
        if not occurrence.failed_records:
            residuals.append(
                _residual(
                    FiOperationOutcomeResidualCode.FAILED_RECORD_MISSING,
                    "APPLY_FAILED terminal has no typed failed-apply record",
                    "terminal",
                )
            )
        else:
            disposition = FiOperationOutcomeDisposition.REJECTED
            subtype = FiOperationOutcomeSubtype.FAILED_CANDIDATE_WRITE
            failed_witness_present = True
            for record in occurrence.failed_records:
                if not record.reason_code.strip():
                    residuals.append(
                        _residual(
                            FiOperationOutcomeResidualCode.FAILED_RECORD_MISSING,
                            "failed-apply record has an empty reason code",
                            "failed_record",
                        )
                    )
    elif terminal is FiPromotionApplyTerminalStatus.APPLY_EXCEPTION:
        if (
            occurrence.exception_phase is None
            or not occurrence.exception_type
            or not occurrence.exception_diagnostic
        ):
            residuals.append(
                _residual(
                    FiOperationOutcomeResidualCode.EXCEPTION_WITNESS_MISSING,
                    "APPLY_EXCEPTION terminal lacks its typed phase/type/diagnostic witness",
                    "exception",
                )
            )
        else:
            disposition = FiOperationOutcomeDisposition.REJECTED
            subtype = FiOperationOutcomeSubtype.UNCHECKABLE
            exception_witness_present = True
    else:
        assert_never(terminal)

    return FiOperationOutcomeQualificationRow(
        member_ordinal=occurrence.member_ordinal,
        apply_sequence_ordinal=occurrence.apply_sequence_ordinal,
        subject_leaf_hash=occurrence.subject_leaf_hash,
        operation_id=operation.op_id,
        action=operation.action,
        terminal_status=terminal,
        disposition=disposition,
        subtype=subtype,
        before_state_root=before_root,
        after_state_root=after_root,
        residuals=tuple(residuals),
        failed_record_count=len(occurrence.failed_records),
        exception_phase=(
            occurrence.exception_phase.value
            if occurrence.exception_phase is not None
            else None
        ),
        exception_type=occurrence.exception_type,
        exception_diagnostic=occurrence.exception_diagnostic,
        landed_witness_present=landed_witness_present,
        noop_witness_present=noop_witness_present,
        failed_witness_present=failed_witness_present,
        exception_witness_present=exception_witness_present,
    )


def qualify_fi_operation_outcome_occurrence(
    occurrence: FiPromotionApplyOccurrence,
) -> FiOperationOutcomeQualificationRow:
    """Qualify one apply-owned terminal without inventing a batch owner.

    The ordinary A6 lane deliberately accounts two singleton subjects rather
    than manufacturing a core ``ATOMIC_GROUP`` descriptor.  This adapter is
    the same occurrence-to-row mapping used by
    :func:`qualify_fi_operation_outcomes`; it only exposes that mapping at the
    singleton boundary so the FI-owned sequential account can compose the
    rows without reinterpreting terminal status or source text.
    """

    if type(occurrence) is not FiPromotionApplyOccurrence:
        raise TypeError("occurrence must be exactly FiPromotionApplyOccurrence")
    return _row(occurrence)


def qualify_fi_operation_outcomes(
    batch: FiPromotionApplyBatchClosed,
    *,
    strict: bool = False,
) -> FiOperationOutcomeQualificationReport:
    """Qualify every retained FI terminal outcome from the live batch owner.

    The function consumes only typed occurrence envelopes.  It does not call
    ``apply_op``, infer a no-op from unchanged state, or turn the result into
    an execution permit.  A missing witness remains a row-level residual.
    """

    if type(strict) is not bool:
        raise TypeError("strict must be bool")
    _validate_batch(batch)
    rows = tuple(_row(occurrence) for occurrence in batch.ordered_occurrences)
    report = FiOperationOutcomeQualificationReport(
        execution_subject_root=batch.execution_subject_root,
        rows=rows,
        _production_batch=batch,
    )
    if strict and not report.qualified:
        residual_codes = tuple(
            str(residual.code)
            for row in report.rows
            for residual in row.residuals
        )
        raise FiOperationOutcomeQualificationError(
            "strict FI outcome qualification rejected incomplete terminal witness: "
            + ", ".join(residual_codes)
        )
    return report
