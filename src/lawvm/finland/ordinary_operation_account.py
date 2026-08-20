"""Evidence-only A6 account for the ordinary FI two-member witness.

The A5 apply seam emits two *singleton* resolver-bound subjects.  This module
closes their actual terminal/outcome/account axes as a sequential account; it
does not manufacture a core ``SubjectKind.ATOMIC_GROUP`` or infer source-group
atomicity.  Outcome rows come from the existing FI terminal mapper and actual
operation rows come from the existing independent core observation checker.

The account is a projection/evidence carrier only.  It never feeds replay,
selects a target, grants an execution permit, or treats a producer-composed
status/root as authority.  Missing or contradictory members remain typed
incomplete/rejected results instead of being omitted from the denominator.
"""

from dataclasses import dataclass, field
from enum import StrEnum
from typing import ClassVar, TypeAlias

from lawvm.substrate.canonical_json import JsonValue
from lawvm.core.promotion_chain_carriers.hashing import (
    JsonValue,
    content_address,
    is_content_hash,
)
from lawvm.core.stage_result import CoverageCertificate
from lawvm.finland.operation_account_qualification import (
    FiOperationAccountQualificationRow,
    FiOperationAccountQualificationStatus,
    qualify_fi_operation_account_occurrence,
)
from lawvm.finland.operation_outcome_qualification import (
    FiOperationOutcomeQualificationRow,
    qualify_fi_operation_outcome_occurrence,
)
from lawvm.finland.ordinary_apply_subject_crosswalk import (
    FiOrdinaryApplySubjectCrosswalk,
    FiOrdinaryApplySubjectCrosswalkRejection,
)
from lawvm.finland.ordinary_candidate_population import (
    FiOrdinaryCandidateDossier,
)
from lawvm.finland.promotion_apply_occurrence import (
    FiPromotionApplyOccurrence,
    FiPromotionApplyTerminalResidual,
)
from lawvm.substrate.canonical_json import nfc

FI_ORDINARY_OPERATION_ACCOUNT_RULE_ID = (
    "fi.ordinary_operation_account.a6_sequential_nonatomic.v1"
)
_ACCOUNT_DOMAIN = "fi_ordinary_singleton_operation_account"
_BATCH_DOMAIN = "fi_ordinary_sequential_operation_batch"
_CONTINUITY_RULE_ID = "fi.ordinary_operation_account.ordered_handoff.v1"


class FiOrdinaryOperationBatchIncompleteReason(StrEnum):
    """Typed evidence gaps which keep the sequential account open."""

    MEMBER_TERMINAL_MISSING = "member_terminal_missing"
    OUTCOME_RESIDUAL_PRESENT = "outcome_residual_present"
    OPERATION_ACCOUNT_BLOCKED = "operation_account_blocked"
    AFTER_STATE_MISSING = "after_state_missing"
    CROSSWALK_RESIDUAL_PRESENT = "crosswalk_residual_present"


class FiOrdinaryOperationBatchRejectionCode(StrEnum):
    """Contradictions which reject the supplied A6 evidence packet."""

    INPUT_SHAPE_INVALID = "input_shape_invalid"
    DOSSIER_INVALID = "dossier_invalid"
    DUPLICATE_MEMBER = "duplicate_member"
    MEMBER_BINDING_MISMATCH = "member_binding_mismatch"
    SEQUENCE_INVALID = "sequence_invalid"
    STATE_CHAIN_DISCONTINUITY = "state_chain_discontinuity"
    ACCOUNT_CAPTURE_FAILED = "account_capture_failed"


def _text(value: str, field_name: str, *, required: bool = True) -> str:
    if type(value) is not str or value != value.strip() or value != nfc(value):
        raise ValueError(f"{field_name} must be canonical NFC text")
    if required and not value:
        raise ValueError(f"{field_name} is required")
    if len(value) > 400:
        raise ValueError(f"{field_name} exceeds the diagnostic bound")
    return value


def _hash(value: str, field_name: str) -> str:
    _text(value, field_name)
    if not is_content_hash(value):
        raise ValueError(f"{field_name} must be a content hash")
    return value


@dataclass(frozen=True, slots=True)
class FiOrdinaryOrderedContinuity:
    """One independently visible handoff between adjacent singleton accounts."""

    predecessor_member_id: str
    predecessor_after_state_root: str
    successor_member_id: str
    successor_before_state_root: str
    relation: str = "after_state_equals_next_before_state"
    rule_id: str = _CONTINUITY_RULE_ID
    continuity_root: str = field(init=False)

    authorizes_mutation: ClassVar[bool] = False
    replay_authorized: ClassVar[bool] = False

    def __post_init__(self) -> None:
        _text(self.predecessor_member_id, "predecessor_member_id")
        _text(self.successor_member_id, "successor_member_id")
        _hash(self.predecessor_after_state_root, "predecessor_after_state_root")
        _hash(self.successor_before_state_root, "successor_before_state_root")
        if self.relation != "after_state_equals_next_before_state":
            raise ValueError("continuity relation is not registered")
        if self.rule_id != _CONTINUITY_RULE_ID:
            raise ValueError("continuity rule id is not registered")
        object.__setattr__(self, "continuity_root", self.recompute_root())

    def recompute_root(self) -> str:
        return content_address(
            "fi_ordinary_ordered_continuity",
            {
                "schema": "lawvm.fi.ordinary_ordered_continuity.v1",
                "rule_id": self.rule_id,
                "predecessor_member_id": self.predecessor_member_id,
                "predecessor_after_state_root": self.predecessor_after_state_root,
                "successor_member_id": self.successor_member_id,
                "successor_before_state_root": self.successor_before_state_root,
                "relation": self.relation,
            },
        )

    def to_canonical_dict(self) -> dict[str, JsonValue]:
        return {
            "schema": "lawvm.fi.ordinary_ordered_continuity.v1",
            "rule_id": self.rule_id,
            "predecessor_member_id": self.predecessor_member_id,
            "predecessor_after_state_root": self.predecessor_after_state_root,
            "successor_member_id": self.successor_member_id,
            "successor_before_state_root": self.successor_before_state_root,
            "relation": self.relation,
            "continuity_root": self.continuity_root,
            "authorizes_mutation": False,
            "replay_authorized": False,
        }


@dataclass(frozen=True, slots=True)
class FiOrdinarySingletonOperationAccount:
    """One checked actual-operation account bound to an A5 crosswalk."""

    dossier_id: str
    outer_population_root: str
    member_id: str
    source_group_order: int
    operation_id: str
    apply_sequence_ordinal: int
    crosswalk: FiOrdinaryApplySubjectCrosswalk
    occurrence: FiPromotionApplyOccurrence
    outcome_row: FiOperationOutcomeQualificationRow
    operation_account_row: FiOperationAccountQualificationRow
    account_root: str = field(init=False)

    authorizes_mutation: ClassVar[bool] = False
    replay_authorized: ClassVar[bool] = False
    grants_execution_permit: ClassVar[bool] = False

    def __post_init__(self) -> None:
        _text(self.dossier_id, "dossier_id")
        _hash(self.outer_population_root, "outer_population_root")
        _text(self.member_id, "member_id")
        if type(self.source_group_order) is not int or self.source_group_order < 0:
            raise TypeError("source_group_order must be a non-negative int")
        _text(self.operation_id, "operation_id")
        if type(self.apply_sequence_ordinal) is not int or self.apply_sequence_ordinal < 0:
            raise TypeError("apply_sequence_ordinal must be a non-negative int")
        exact_types = (
            (self.crosswalk, FiOrdinaryApplySubjectCrosswalk, "crosswalk"),
            (self.occurrence, FiPromotionApplyOccurrence, "occurrence"),
            (self.outcome_row, FiOperationOutcomeQualificationRow, "outcome_row"),
            (
                self.operation_account_row,
                FiOperationAccountQualificationRow,
                "operation_account_row",
            ),
        )
        for value, expected, field_name in exact_types:
            if type(value) is not expected:
                raise TypeError(f"{field_name} must be exactly {expected.__name__}")
        if self.crosswalk.dossier.dossier_id != self.dossier_id:
            raise ValueError("crosswalk dossier differs from account dossier")
        if self.crosswalk.dossier.outer_population_root != self.outer_population_root:
            raise ValueError("crosswalk outer population differs from account")
        if self.crosswalk.ordinary_member.member_id != self.member_id:
            raise ValueError("crosswalk member differs from account member")
        if self.crosswalk.resolved_op.op_id != self.operation_id:
            raise ValueError("crosswalk operation differs from account operation")
        if self.occurrence.ordinary_subject_crosswalk != self.crosswalk:
            raise ValueError("occurrence does not retain the exact A5 crosswalk")
        if self.occurrence.resolved_op.op_id != self.operation_id:
            raise ValueError("occurrence operation differs from account operation")
        if self.occurrence.apply_sequence_ordinal != self.apply_sequence_ordinal:
            raise ValueError("occurrence sequence differs from account sequence")
        if self.outcome_row.subject_leaf_hash != self.occurrence.subject_leaf_hash:
            raise ValueError("outcome row subject differs from occurrence")
        if self.outcome_row.action is not self.occurrence.operation_frame.legal_operation.action:
            raise ValueError("outcome row action differs from occurrence")
        if self.outcome_row.terminal_status is not self.occurrence.terminal_status:
            raise ValueError("outcome row terminal differs from occurrence")
        if self.outcome_row.operation_id != self.operation_id:
            raise ValueError("outcome row operation differs from account operation")
        if self.outcome_row.apply_sequence_ordinal != self.apply_sequence_ordinal:
            raise ValueError("outcome row sequence differs from account sequence")
        if self.operation_account_row.operation_id != self.operation_id:
            raise ValueError("operation account row differs from account operation")
        if self.operation_account_row.action is not self.occurrence.operation_frame.legal_operation.action:
            raise ValueError("operation account row action differs from occurrence")
        if self.operation_account_row.terminal_status is not self.occurrence.terminal_status:
            raise ValueError("operation account row terminal differs from occurrence")
        if self.operation_account_row.member_ordinal != self.occurrence.member_ordinal:
            raise ValueError("operation account row member differs from occurrence")
        if self.operation_account_row.before_state_root != self.occurrence.before_state.snapshot_root:
            raise ValueError("operation account row before-state differs from occurrence")
        expected_after = (
            self.occurrence.after_state.snapshot_root
            if self.occurrence.after_state is not None
            else ""
        )
        if self.operation_account_row.after_state_root != expected_after:
            raise ValueError("operation account row after-state differs from occurrence")
        object.__setattr__(self, "account_root", self.recompute_root())

    @property
    def qualified(self) -> bool:
        return (
            not self.outcome_row.residuals
            and self.operation_account_row.status
            is FiOperationAccountQualificationStatus.QUALIFIED
        )

    def recompute_root(self) -> str:
        return content_address(_ACCOUNT_DOMAIN, self._identity_body())

    def _identity_body(self) -> dict[str, JsonValue]:
        return {
            "schema": "lawvm.fi.ordinary_singleton_operation_account.v1",
            "rule_id": FI_ORDINARY_OPERATION_ACCOUNT_RULE_ID,
            "authority_plane": "evidence",
            "authorizes_mutation": False,
            "dossier_id": self.dossier_id,
            "outer_population_root": self.outer_population_root,
            "member_id": self.member_id,
            "source_group_order": self.source_group_order,
            "operation_id": self.operation_id,
            "apply_sequence_ordinal": self.apply_sequence_ordinal,
            "crosswalk_root": self.crosswalk.crosswalk_root,
            "outcome_row": self.outcome_row.to_canonical_dict(),
            "operation_account_row": self.operation_account_row.to_canonical_dict(),
            "before_state_root": self.occurrence.before_state.snapshot_root,
            "after_state_root": (
                self.occurrence.after_state.snapshot_root
                if self.occurrence.after_state is not None
                else None
            ),
            "qualified": self.qualified,
        }

    def to_canonical_dict(self) -> dict[str, JsonValue]:
        return {**self._identity_body(), "account_root": self.account_root}


@dataclass(frozen=True, slots=True)
class FiOrdinaryOperationBatchClosed:
    """Closed sequential account over the exact ordinary member population."""

    dossier_id: str
    outer_population_root: str
    accounts: tuple[FiOrdinarySingletonOperationAccount, ...]
    continuity: tuple[FiOrdinaryOrderedContinuity, ...]
    batch_before_state_root: str
    batch_after_state_root: str
    execution_mode: str = "sequential_nonatomic"
    atomicity_status: str = "source_group_atomicity_unproved"
    coverage: CoverageCertificate = field(init=False)
    batch_root: str = field(init=False)

    disposition: ClassVar[str] = "closed"
    authorizes_mutation: ClassVar[bool] = False
    replay_authorized: ClassVar[bool] = False
    proves_atomic_commit: ClassVar[bool] = False

    def __post_init__(self) -> None:
        _text(self.dossier_id, "dossier_id")
        _hash(self.outer_population_root, "outer_population_root")
        _hash(self.batch_before_state_root, "batch_before_state_root")
        _hash(self.batch_after_state_root, "batch_after_state_root")
        if type(self.accounts) is not tuple or not self.accounts:
            raise TypeError("accounts must be a non-empty tuple")
        if any(type(account) is not FiOrdinarySingletonOperationAccount for account in self.accounts):
            raise TypeError("accounts must contain exact singleton account carriers")
        if type(self.continuity) is not tuple or any(
            type(row) is not FiOrdinaryOrderedContinuity for row in self.continuity
        ):
            raise TypeError("continuity must contain exact continuity carriers")
        if self.execution_mode != "sequential_nonatomic":
            raise ValueError("execution_mode must remain sequential_nonatomic")
        if self.atomicity_status != "source_group_atomicity_unproved":
            raise ValueError("atomicity_status must retain the explicit nonclaim")
        if len(self.continuity) != max(0, len(self.accounts) - 1):
            raise ValueError("continuity must cover every adjacent account pair")
        if any(
            account.dossier_id != self.dossier_id
            or account.outer_population_root != self.outer_population_root
            for account in self.accounts
        ):
            raise ValueError("account does not bind to the closed batch dossier")
        source_orders = tuple(account.source_group_order for account in self.accounts)
        if source_orders != tuple(range(len(self.accounts))):
            raise ValueError("closed accounts must retain contiguous source order")
        if any(
            account.account_root != account.recompute_root()
            for account in self.accounts
        ):
            raise ValueError("closed account root is stale")
        account_after_roots: list[str] = []
        for account in self.accounts:
            after_state = account.occurrence.after_state
            if after_state is None:
                raise ValueError("closed account is missing its after-state")
            account_after_roots.append(after_state.snapshot_root)
        for index, continuity in enumerate(self.continuity):
            predecessor = self.accounts[index]
            successor = self.accounts[index + 1]
            if (
                continuity.predecessor_member_id != predecessor.member_id
                or continuity.predecessor_after_state_root
                != account_after_roots[index]
                or continuity.successor_member_id != successor.member_id
                or continuity.successor_before_state_root
                != successor.occurrence.before_state.snapshot_root
                or continuity.continuity_root != continuity.recompute_root()
            ):
                raise ValueError("continuity row does not bind adjacent accounts")
        if self.batch_before_state_root != self.accounts[0].occurrence.before_state.snapshot_root:
            raise ValueError("batch before-state does not bind first account")
        if self.batch_after_state_root != account_after_roots[-1]:
            raise ValueError("batch after-state does not bind last account")
        if any(not account.qualified for account in self.accounts):
            raise ValueError("closed batch cannot contain an unqualified account")
        object.__setattr__(
            self,
            "coverage",
            CoverageCertificate(
                unit="fi_ordinary_operation_batch_members",
                total=len(self.accounts),
                owned=len(self.accounts),
                totality_claimed=True,
            ),
        )
        object.__setattr__(self, "batch_root", self.recompute_root())

    def _identity_body(self) -> dict[str, JsonValue]:
        return {
            "schema": "lawvm.fi.ordinary_operation_batch_closed.v1",
            "rule_id": FI_ORDINARY_OPERATION_ACCOUNT_RULE_ID,
            "authority_plane": "evidence",
            "authorizes_mutation": False,
            "dossier_id": self.dossier_id,
            "outer_population_root": self.outer_population_root,
            "accounts": [account.account_root for account in self.accounts],
            "continuity": [row.continuity_root for row in self.continuity],
            "batch_before_state_root": self.batch_before_state_root,
            "batch_after_state_root": self.batch_after_state_root,
            "execution_mode": self.execution_mode,
            "atomicity_status": self.atomicity_status,
            "coverage": {
                "unit": self.coverage.unit,
                "total": self.coverage.total,
                "owned": self.coverage.owned,
                "benign": self.coverage.benign,
                "residual": self.coverage.residual,
                "violation": self.coverage.violation,
                "totality_claimed": self.coverage.totality_claimed,
            },
            "proves_atomic_commit": False,
        }

    def recompute_root(self) -> str:
        return content_address(_BATCH_DOMAIN, self._identity_body())

    def to_canonical_dict(self) -> dict[str, JsonValue]:
        return {
            **self._identity_body(),
            "accounts_detail": [account.to_canonical_dict() for account in self.accounts],
            "continuity_detail": [row.to_canonical_dict() for row in self.continuity],
            "batch_root": self.batch_root,
            "disposition": self.disposition,
            "replay_authorized": False,
        }


@dataclass(frozen=True, slots=True)
class FiOrdinaryOperationBatchIncomplete:
    """Retained account rows with one or more unresolved typed gaps."""

    dossier_id: str
    outer_population_root: str
    accounts: tuple[FiOrdinarySingletonOperationAccount, ...]
    reasons: tuple[FiOrdinaryOperationBatchIncompleteReason, ...]
    detail: str
    batch_root: str = field(init=False)

    disposition: ClassVar[str] = "incomplete"
    authorizes_mutation: ClassVar[bool] = False
    replay_authorized: ClassVar[bool] = False

    def __post_init__(self) -> None:
        _text(self.dossier_id, "dossier_id")
        _hash(self.outer_population_root, "outer_population_root")
        _text(self.detail, "detail")
        if type(self.accounts) is not tuple or any(
            type(account) is not FiOrdinarySingletonOperationAccount for account in self.accounts
        ):
            raise TypeError("accounts must contain exact singleton account carriers")
        if type(self.reasons) is not tuple or not self.reasons or any(
            type(reason) is not FiOrdinaryOperationBatchIncompleteReason
            for reason in self.reasons
        ):
            raise TypeError("incomplete reasons must be a non-empty typed tuple")
        object.__setattr__(self, "batch_root", self.recompute_root())

    def recompute_root(self) -> str:
        return content_address(
            _BATCH_DOMAIN,
            {
                "schema": "lawvm.fi.ordinary_operation_batch_incomplete.v1",
                "rule_id": FI_ORDINARY_OPERATION_ACCOUNT_RULE_ID,
                "dossier_id": self.dossier_id,
                "outer_population_root": self.outer_population_root,
                "accounts": [account.account_root for account in self.accounts],
                "reasons": [reason.value for reason in self.reasons],
                "detail": self.detail,
            },
        )

    def to_canonical_dict(self) -> dict[str, JsonValue]:
        return {
            "schema": "lawvm.fi.ordinary_operation_batch_incomplete.v1",
            "rule_id": FI_ORDINARY_OPERATION_ACCOUNT_RULE_ID,
            "dossier_id": self.dossier_id,
            "outer_population_root": self.outer_population_root,
            "accounts": [account.to_canonical_dict() for account in self.accounts],
            "reasons": [reason.value for reason in self.reasons],
            "detail": self.detail,
            "batch_root": self.batch_root,
            "disposition": self.disposition,
            "authorizes_mutation": False,
            "replay_authorized": False,
        }


@dataclass(frozen=True, slots=True)
class FiOrdinaryOperationBatchRejected:
    """Typed terminal for malformed or contradictory A6 inputs."""

    dossier_id: str
    code: FiOrdinaryOperationBatchRejectionCode
    detail: str
    member_ids: tuple[str, ...] = ()
    batch_root: str = field(init=False)

    disposition: ClassVar[str] = "rejected"
    authorizes_mutation: ClassVar[bool] = False
    replay_authorized: ClassVar[bool] = False

    def __post_init__(self) -> None:
        _text(self.dossier_id, "dossier_id", required=False)
        _text(self.detail, "detail")
        if type(self.code) is not FiOrdinaryOperationBatchRejectionCode:
            raise TypeError("code must be FiOrdinaryOperationBatchRejectionCode")
        if type(self.member_ids) is not tuple or any(
            type(member_id) is not str or not member_id.strip() for member_id in self.member_ids
        ):
            raise TypeError("member_ids must be a tuple of member ids")
        object.__setattr__(self, "batch_root", self.recompute_root())

    def recompute_root(self) -> str:
        return content_address(
            _BATCH_DOMAIN,
            {
                "schema": "lawvm.fi.ordinary_operation_batch_rejected.v1",
                "rule_id": FI_ORDINARY_OPERATION_ACCOUNT_RULE_ID,
                "dossier_id": self.dossier_id,
                "code": self.code.value,
                "detail": self.detail,
                "member_ids": list(self.member_ids),
            },
        )

    def to_canonical_dict(self) -> dict[str, JsonValue]:
        return {
            "schema": "lawvm.fi.ordinary_operation_batch_rejected.v1",
            "rule_id": FI_ORDINARY_OPERATION_ACCOUNT_RULE_ID,
            "dossier_id": self.dossier_id,
            "code": self.code.value,
            "detail": self.detail,
            "member_ids": list(self.member_ids),
            "batch_root": self.batch_root,
            "disposition": self.disposition,
            "authorizes_mutation": False,
            "replay_authorized": False,
        }


FiOrdinaryOperationBatchResult: TypeAlias = (
    FiOrdinaryOperationBatchClosed
    | FiOrdinaryOperationBatchIncomplete
    | FiOrdinaryOperationBatchRejected
)


def _rejected(
    dossier_id: str,
    code: FiOrdinaryOperationBatchRejectionCode,
    detail: str,
    *,
    member_ids: tuple[str, ...] = (),
) -> FiOrdinaryOperationBatchRejected:
    return FiOrdinaryOperationBatchRejected(
        dossier_id=dossier_id,
        code=code,
        detail=nfc(detail.strip())[:400] or code.value,
        member_ids=member_ids,
    )


def _incomplete(
    dossier_id: str,
    outer_population_root: str,
    accounts: tuple["FiOrdinarySingletonOperationAccount", ...],
    reasons: tuple[FiOrdinaryOperationBatchIncompleteReason, ...],
    detail: str,
) -> FiOrdinaryOperationBatchIncomplete:
    """Construct a bounded incomplete terminal without dropping its reason."""

    return FiOrdinaryOperationBatchIncomplete(
        dossier_id=dossier_id,
        outer_population_root=outer_population_root,
        accounts=accounts,
        reasons=reasons,
        detail=nfc(detail.strip())[:400] or "ordinary A6 account is incomplete",
    )


def build_fi_ordinary_operation_batch_account(
    *,
    dossier: FiOrdinaryCandidateDossier,
    occurrences: tuple[FiPromotionApplyOccurrence, ...],
    crosswalk_rejections: tuple[FiOrdinaryApplySubjectCrosswalkRejection, ...] = (),
    terminal_residuals: tuple[FiPromotionApplyTerminalResidual, ...] = (),
) -> FiOrdinaryOperationBatchResult:
    """Build the closed/incomplete/rejected A6 account for one A3 dossier."""

    if type(dossier) is not FiOrdinaryCandidateDossier:
        return _rejected(
            "",
            FiOrdinaryOperationBatchRejectionCode.INPUT_SHAPE_INVALID,
            "dossier must be exactly FiOrdinaryCandidateDossier",
        )
    if not dossier.valid:
        return _rejected(
            dossier.dossier_id,
            FiOrdinaryOperationBatchRejectionCode.DOSSIER_INVALID,
            "ordinary candidate dossier is not valid",
        )
    if len(dossier.members) != 2:
        return _rejected(
            dossier.dossier_id,
            FiOrdinaryOperationBatchRejectionCode.DOSSIER_INVALID,
            "A6 ordinary account is bounded to the exact two-member witness",
            member_ids=tuple(member.member_id for member in dossier.members),
        )
    if type(occurrences) is not tuple or any(
        type(occurrence) is not FiPromotionApplyOccurrence for occurrence in occurrences
    ):
        return _rejected(
            dossier.dossier_id,
            FiOrdinaryOperationBatchRejectionCode.INPUT_SHAPE_INVALID,
            "occurrences must be an exact tuple of FI apply occurrences",
        )
    if type(crosswalk_rejections) is not tuple or any(
        type(rejection) is not FiOrdinaryApplySubjectCrosswalkRejection
        for rejection in crosswalk_rejections
    ):
        return _rejected(
            dossier.dossier_id,
            FiOrdinaryOperationBatchRejectionCode.INPUT_SHAPE_INVALID,
            "crosswalk_rejections must be an exact tuple of typed A5 rejections",
        )
    if type(terminal_residuals) is not tuple or any(
        type(residual) is not FiPromotionApplyTerminalResidual
        for residual in terminal_residuals
    ):
        return _rejected(
            dossier.dossier_id,
            FiOrdinaryOperationBatchRejectionCode.INPUT_SHAPE_INVALID,
            "terminal_residuals must be an exact tuple of typed apply residuals",
        )

    expected_members = {member.member_id: member for member in dossier.members}
    relevant_rejections: list[FiOrdinaryApplySubjectCrosswalkRejection] = []
    for rejection in crosswalk_rejections:
        if rejection.dossier_id != dossier.dossier_id:
            return _rejected(
                dossier.dossier_id,
                FiOrdinaryOperationBatchRejectionCode.MEMBER_BINDING_MISMATCH,
                "A5 crosswalk rejection belongs to a different dossier",
                member_ids=(rejection.member_id,),
            )
        if rejection.member_id not in expected_members:
            return _rejected(
                dossier.dossier_id,
                FiOrdinaryOperationBatchRejectionCode.MEMBER_BINDING_MISMATCH,
                "A5 crosswalk rejection names a member outside the dossier",
                member_ids=(rejection.member_id,),
            )
        relevant_rejections.append(rejection)
    if relevant_rejections:
        rejection_members = tuple(
            sorted({rejection.member_id for rejection in relevant_rejections})
        )
        return _incomplete(
            dossier.dossier_id,
            dossier.outer_population_root,
            (),
            (
                FiOrdinaryOperationBatchIncompleteReason.CROSSWALK_RESIDUAL_PRESENT,
                FiOrdinaryOperationBatchIncompleteReason.MEMBER_TERMINAL_MISSING,
            ),
            (
                "A5 crosswalk construction retained typed residuals for member(s) "
                + ", ".join(rejection_members)
                + ": "
                + "; ".join(
                    f"{rejection.member_id}:{rejection.code.value}"
                    for rejection in relevant_rejections
                )
            ),
        )
    relevant_residuals: list[FiPromotionApplyTerminalResidual] = []
    for residual in terminal_residuals:
        crosswalk = residual.ordinary_subject_crosswalk
        if crosswalk is None or crosswalk.dossier.dossier_id != dossier.dossier_id:
            continue
        member_id = crosswalk.ordinary_member.member_id
        if member_id not in expected_members:
            return _rejected(
                dossier.dossier_id,
                FiOrdinaryOperationBatchRejectionCode.MEMBER_BINDING_MISMATCH,
                "apply terminal residual names a member outside the dossier",
                member_ids=(member_id,),
            )
        relevant_residuals.append(residual)
    if relevant_residuals:
        residual_members = tuple(
            sorted(
                {
                    residual.ordinary_subject_crosswalk.ordinary_member.member_id
                    for residual in relevant_residuals
                    if residual.ordinary_subject_crosswalk is not None
                }
            )
        )
        return _incomplete(
            dossier.dossier_id,
            dossier.outer_population_root,
            (),
            (
                FiOrdinaryOperationBatchIncompleteReason.OUTCOME_RESIDUAL_PRESENT,
                FiOrdinaryOperationBatchIncompleteReason.MEMBER_TERMINAL_MISSING,
            ),
            (
                "A5 apply terminal residuals remain for member(s) "
                + ", ".join(residual_members)
            ),
        )
    matched: dict[str, FiPromotionApplyOccurrence] = {}
    for occurrence in occurrences:
        crosswalk = occurrence.ordinary_subject_crosswalk
        if crosswalk is None or crosswalk.dossier.dossier_id != dossier.dossier_id:
            continue
        member_id = crosswalk.ordinary_member.member_id
        if member_id not in expected_members:
            return _rejected(
                dossier.dossier_id,
                FiOrdinaryOperationBatchRejectionCode.MEMBER_BINDING_MISMATCH,
                "A5 crosswalk member is outside the A3 dossier",
                member_ids=(member_id,),
            )
        if member_id in matched:
            return _rejected(
                dossier.dossier_id,
                FiOrdinaryOperationBatchRejectionCode.DUPLICATE_MEMBER,
                "more than one terminal occurrence binds one A3 member",
                member_ids=(member_id,),
            )
        matched[member_id] = occurrence

    missing = tuple(sorted(set(expected_members) - set(matched)))
    if missing:
        return _incomplete(
            dossier.dossier_id,
            dossier.outer_population_root,
            (),
            (FiOrdinaryOperationBatchIncompleteReason.MEMBER_TERMINAL_MISSING,),
            "A5 did not emit one terminal occurrence for every dossier member: "
            + ", ".join(missing),
        )

    source_order_by_member_id = {
        source_member.member_id: source_member.group_order
        for source_member in dossier.source_members
    }
    accounts: list[FiOrdinarySingletonOperationAccount] = []
    for member_id, occurrence in matched.items():
        crosswalk = occurrence.ordinary_subject_crosswalk
        if type(crosswalk) is not FiOrdinaryApplySubjectCrosswalk:
            return _rejected(
                dossier.dossier_id,
                FiOrdinaryOperationBatchRejectionCode.MEMBER_BINDING_MISMATCH,
                "matched occurrence does not retain an exact A5 crosswalk",
                member_ids=(member_id,),
            )
        try:
            outcome_row = qualify_fi_operation_outcome_occurrence(occurrence)
            account_row = qualify_fi_operation_account_occurrence(
                occurrence,
                outcome_row=outcome_row,
            )
            source_group_order = source_order_by_member_id.get(
                crosswalk.ordinary_member.canonical_member.source_member_id
            )
            if source_group_order is None:
                return _rejected(
                    dossier.dossier_id,
                    FiOrdinaryOperationBatchRejectionCode.MEMBER_BINDING_MISMATCH,
                    "A5 crosswalk source member is outside the A3 dossier",
                    member_ids=(member_id,),
                )
            accounts.append(
                FiOrdinarySingletonOperationAccount(
                    dossier_id=dossier.dossier_id,
                    outer_population_root=dossier.outer_population_root,
                    member_id=member_id,
                    source_group_order=source_group_order,
                    operation_id=occurrence.resolved_op.op_id,
                    apply_sequence_ordinal=occurrence.apply_sequence_ordinal,
                    crosswalk=crosswalk,
                    occurrence=occurrence,
                    outcome_row=outcome_row,
                    operation_account_row=account_row,
                )
            )
        except (TypeError, ValueError) as error:
            return _rejected(
                dossier.dossier_id,
                FiOrdinaryOperationBatchRejectionCode.ACCOUNT_CAPTURE_FAILED,
                str(error) or type(error).__name__,
                member_ids=(member_id,),
            )

    accounts.sort(key=lambda account: account.source_group_order)
    source_orders = tuple(
        account.source_group_order for account in accounts
    )
    if source_orders != tuple(range(len(accounts))):
        return _rejected(
            dossier.dossier_id,
            FiOrdinaryOperationBatchRejectionCode.SEQUENCE_INVALID,
            "ordinary canonical member order is not contiguous from zero",
            member_ids=tuple(account.member_id for account in accounts),
        )

    continuity: list[FiOrdinaryOrderedContinuity] = []
    reasons: set[FiOrdinaryOperationBatchIncompleteReason] = set()
    for predecessor, successor in zip(accounts[:-1], accounts[1:], strict=True):
        predecessor_after = predecessor.occurrence.after_state
        if predecessor_after is None or successor.occurrence.before_state is None:
            reasons.add(FiOrdinaryOperationBatchIncompleteReason.AFTER_STATE_MISSING)
            continue
        predecessor_after_root = predecessor_after.snapshot_root
        successor_before_root = successor.occurrence.before_state.snapshot_root
        if predecessor_after_root != successor_before_root:
            return _rejected(
                dossier.dossier_id,
                FiOrdinaryOperationBatchRejectionCode.STATE_CHAIN_DISCONTINUITY,
                "ordinary singleton accounts do not share an ordered state handoff",
                member_ids=(predecessor.member_id, successor.member_id),
            )
        continuity.append(
            FiOrdinaryOrderedContinuity(
                predecessor_member_id=predecessor.member_id,
                predecessor_after_state_root=predecessor_after_root,
                successor_member_id=successor.member_id,
                successor_before_state_root=successor_before_root,
            )
        )

    if any(account.outcome_row.residuals for account in accounts):
        reasons.add(FiOrdinaryOperationBatchIncompleteReason.OUTCOME_RESIDUAL_PRESENT)
    if any(not account.qualified for account in accounts):
        reasons.add(FiOrdinaryOperationBatchIncompleteReason.OPERATION_ACCOUNT_BLOCKED)
    if reasons:
        return _incomplete(
            dossier.dossier_id,
            dossier.outer_population_root,
            tuple(accounts),
            tuple(sorted(reasons, key=lambda reason: reason.value)),
            "ordinary A6 account retains typed member evidence but is not closed",
        )

    first_before = accounts[0].occurrence.before_state.snapshot_root
    last_after_state = accounts[-1].occurrence.after_state
    if last_after_state is None:
        return _incomplete(
            dossier.dossier_id,
            dossier.outer_population_root,
            tuple(accounts),
            (FiOrdinaryOperationBatchIncompleteReason.AFTER_STATE_MISSING,),
            "last ordinary singleton account has no after-state snapshot",
        )
    return FiOrdinaryOperationBatchClosed(
        dossier_id=dossier.dossier_id,
        outer_population_root=dossier.outer_population_root,
        accounts=tuple(accounts),
        continuity=tuple(continuity),
        batch_before_state_root=first_before,
        batch_after_state_root=last_after_state.snapshot_root,
    )


__all__ = [
    "FI_ORDINARY_OPERATION_ACCOUNT_RULE_ID",
    "FiOrdinaryOperationBatchClosed",
    "FiOrdinaryOperationBatchIncomplete",
    "FiOrdinaryOperationBatchIncompleteReason",
    "FiOrdinaryOperationBatchRejected",
    "FiOrdinaryOperationBatchRejectionCode",
    "FiOrdinaryOperationBatchResult",
    "FiOrdinaryOrderedContinuity",
    "FiOrdinarySingletonOperationAccount",
    "build_fi_ordinary_operation_batch_account",
]
