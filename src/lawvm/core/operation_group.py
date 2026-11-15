"""Auditable all-or-none application of an explicitly ordered op group.

``LegalOperation`` remains the canonical semantic operation.  This module adds
the smallest core seam needed when one source clause owns several operations:
an explicit member order is admitted, each member is applied through the
existing universal :func:`lawvm.core.apply_seam.apply_op` kernel on a private
copy-on-write fold, and only the final state is returned.  A failed member
returns the original state and retains receipts for applied, rolled-back, and
not-attempted members.

The carrier is evidence-only.  It does not turn ``group_id`` into precedence,
does not infer order from list position or ``LegalOperation.sequence``, and does
not provide a portable replay permit.  A group is admitted only when every
member has the same explicit group id, source statute, effective moment, and a
dense zero-based ordinal supplied by the owning frontend.
"""

from dataclasses import dataclass
from enum import StrEnum
from typing import ClassVar, Generic, TypeVar

from lawvm.core.apply_seam import (
    AppliedOp,
    ApplyProfile,
    ApplySeamRecoveryContractViolation,
    ApplySeamRecoveryRaised,
    apply_op,
)
from lawvm.core.ir import LegalOperation
from lawvm.core.operation_calculus import StateHeadCache

State = TypeVar("State")

CORE_OPERATION_GROUP_ADMISSION_RULE_ID = "core.operation_group.admission.v1"
CORE_OPERATION_GROUP_ATOMICITY_RULE_ID = "core.operation_group.atomicity.v1"


class OperationGroupIssueCode(StrEnum):
    """Stable, non-authorizing group admission/application residual codes."""

    EMPTY = "empty_group"
    OP_ID_MISSING = "member_op_id_missing"
    DUPLICATE_MEMBER = "duplicate_member"
    GROUP_ID_MISMATCH = "member_group_id_mismatch"
    SOURCE_MISSING = "member_source_missing"
    EFFECTIVE_MISSING = "member_effective_missing"
    EFFECTIVE_MISMATCH = "member_effective_mismatch"
    SOURCE_STATUTE_MISMATCH = "member_source_statute_mismatch"
    ORDINAL_MISSING = "member_ordinal_missing"
    ORDINAL_INVALID = "member_ordinal_invalid"
    MEMBER_NOT_LANDED = "member_not_landed"
    MEMBER_EXCEPTION = "member_apply_exception"


class OperationGroupStatus(StrEnum):
    """Terminal status of one group application attempt."""

    ADMISSION_REJECTED = "admission_rejected"
    ROLLED_BACK = "rolled_back"
    COMMITTED = "committed"


class OperationGroupMemberStatus(StrEnum):
    """Conserved disposition for every group member."""

    ADMISSION_REJECTED = "admission_rejected"
    NOT_ATTEMPTED = "not_attempted"
    APPLIED = "applied"
    ROLLED_BACK = "rolled_back"
    REJECTED = "rejected"
    EXCEPTION = "exception"


@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class OperationGroupMember:
    """One candidate operation plus its source-proven group ordinal."""

    operation: LegalOperation
    ordinal: int | None

    replay_authorized: ClassVar[bool] = False

    def __post_init__(self) -> None:
        if type(self.operation) is not LegalOperation:
            raise TypeError("OperationGroupMember.operation must be LegalOperation")
        if self.ordinal is not None and (
            type(self.ordinal) is not int
            or isinstance(self.ordinal, bool)
            or self.ordinal < 0
        ):
            raise TypeError(
                "OperationGroupMember.ordinal must be a non-negative int or None"
            )


@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class OperationGroup:
    """Candidate group whose admission is checked before any member is applied.

    Duplicate member identities and missing ordinals are intentionally retained
    as constructible candidate evidence so :func:`admit_operation_group` can
    return a conserved, typed rejection instead of dropping the source clause.
    """

    group_id: str
    members: tuple[OperationGroupMember, ...] = ()

    replay_authorized: ClassVar[bool] = False

    def __post_init__(self) -> None:
        if type(self.group_id) is not str or not self.group_id.strip():
            raise ValueError("OperationGroup.group_id must be non-empty text")
        if self.group_id != self.group_id.strip() or any(
            character.isspace() for character in self.group_id
        ):
            raise ValueError("OperationGroup.group_id must be canonical text")
        if type(self.members) is not tuple:
            raise TypeError("OperationGroup.members must be an exact tuple")
        if any(type(member) is not OperationGroupMember for member in self.members):
            raise TypeError("OperationGroup.members must contain OperationGroupMember")


@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class OperationGroupIssue:
    """One preserved admission or application residual."""

    code: OperationGroupIssueCode | str
    member_ids: tuple[str, ...]
    detail: str
    blocking: bool = True

    replay_authorized: ClassVar[bool] = False

    def __post_init__(self) -> None:
        if not isinstance(self.code, (OperationGroupIssueCode, str)):
            raise TypeError("OperationGroupIssue.code must be a string code")
        object.__setattr__(self, "member_ids", tuple(self.member_ids))
        if any(type(value) is not str for value in self.member_ids):
            raise TypeError("OperationGroupIssue.member_ids must contain strings")
        if type(self.detail) is not str or not self.detail.strip():
            raise ValueError("OperationGroupIssue.detail must be non-empty text")
        if type(self.blocking) is not bool:
            raise TypeError("OperationGroupIssue.blocking must be bool")


@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class OperationGroupAdmission:
    """Result of exact group membership/order/source validation."""

    group_id: str
    member_ids: tuple[str, ...]
    ordinals: tuple[int | None, ...]
    source_statute_id: str
    effective: str
    accepted: bool
    issues: tuple[OperationGroupIssue, ...] = ()
    rule_id: str = CORE_OPERATION_GROUP_ADMISSION_RULE_ID

    replay_authorized: ClassVar[bool] = False

    def __post_init__(self) -> None:
        value = self.group_id
        if type(value) is not str:
            raise TypeError("OperationGroupAdmission.group_id must be text")
        value = self.source_statute_id
        if type(value) is not str:
            raise TypeError("OperationGroupAdmission.source_statute_id must be text")
        value = self.effective
        if type(value) is not str:
            raise TypeError("OperationGroupAdmission.effective must be text")
        value = self.rule_id
        if type(value) is not str:
            raise TypeError("OperationGroupAdmission.rule_id must be text")
        if not self.group_id.strip() or not self.rule_id.strip():
            raise ValueError("OperationGroupAdmission requires group_id and rule_id")
        object.__setattr__(self, "member_ids", tuple(self.member_ids))
        object.__setattr__(self, "ordinals", tuple(self.ordinals))
        object.__setattr__(self, "issues", tuple(self.issues))
        if len(self.member_ids) != len(self.ordinals):
            raise ValueError("OperationGroupAdmission member ids/ordinals must align")
        if any(type(value) is not str for value in self.member_ids):
            raise TypeError("OperationGroupAdmission.member_ids must contain strings")
        if any(type(value) is not OperationGroupIssue for value in self.issues):
            raise TypeError("OperationGroupAdmission.issues must contain issues")
        if type(self.accepted) is not bool:
            raise TypeError("OperationGroupAdmission.accepted must be bool")
        if self.accepted and self.issues:
            raise ValueError("an accepted operation group cannot carry issues")


@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class OperationGroupMemberReceipt(Generic[State]):
    """Total disposition row for one member, including private-fold evidence."""

    operation_id: str
    ordinal: int | None
    status: OperationGroupMemberStatus
    result: AppliedOp[State] | None = None
    error_code: str = ""
    detail: str = ""

    replay_authorized: ClassVar[bool] = False

    def __post_init__(self) -> None:
        if type(self.operation_id) is not str:
            raise TypeError("OperationGroupMemberReceipt.operation_id must be text")
        if type(self.status) is not OperationGroupMemberStatus:
            raise TypeError(
                "OperationGroupMemberReceipt.status must be OperationGroupMemberStatus"
            )
        if self.result is not None and type(self.result) is not AppliedOp:
            raise TypeError(
                "OperationGroupMemberReceipt.result must be AppliedOp or None"
            )
        if type(self.error_code) is not str or type(self.detail) is not str:
            raise TypeError("OperationGroupMemberReceipt error fields must be text")
        if self.status in {
            OperationGroupMemberStatus.NOT_ATTEMPTED,
            OperationGroupMemberStatus.ADMISSION_REJECTED,
            OperationGroupMemberStatus.EXCEPTION,
        } and self.result is not None:
            raise ValueError(
                "unattempted/admission/exception member receipts cannot carry AppliedOp"
            )
        if self.status in {
            OperationGroupMemberStatus.APPLIED,
            OperationGroupMemberStatus.ROLLED_BACK,
            OperationGroupMemberStatus.REJECTED,
        } and self.result is None:
            raise ValueError("attempted member receipts require an AppliedOp result")


@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class OperationGroupResult(Generic[State]):
    """All-or-none group result with complete member accounting."""

    group_id: str
    status: OperationGroupStatus
    before: State
    after: State
    admission: OperationGroupAdmission
    members: tuple[OperationGroupMemberReceipt[State], ...]
    issues: tuple[OperationGroupIssue, ...] = ()
    atomic_commit_proved: bool = False
    atomicity_rule_id: str = CORE_OPERATION_GROUP_ATOMICITY_RULE_ID

    replay_authorized: ClassVar[bool] = False

    def __post_init__(self) -> None:
        if type(self.status) is not OperationGroupStatus:
            raise TypeError("OperationGroupResult.status must be OperationGroupStatus")
        if type(self.admission) is not OperationGroupAdmission:
            raise TypeError("OperationGroupResult.admission must be OperationGroupAdmission")
        object.__setattr__(self, "members", tuple(self.members))
        object.__setattr__(self, "issues", tuple(self.issues))
        if any(type(item) is not OperationGroupMemberReceipt for item in self.members):
            raise TypeError("OperationGroupResult.members must contain member receipts")
        if any(type(item) is not OperationGroupIssue for item in self.issues):
            raise TypeError("OperationGroupResult.issues must contain group issues")
        if type(self.atomic_commit_proved) is not bool:
            raise TypeError("OperationGroupResult.atomic_commit_proved must be bool")
        if type(self.atomicity_rule_id) is not str or not self.atomicity_rule_id.strip():
            raise ValueError("OperationGroupResult.atomicity_rule_id must be non-empty")
        if self.status is OperationGroupStatus.ROLLED_BACK and self.after is not self.before:
            raise ValueError(
                "a rolled-back operation group must return the exact pre-group state"
            )

    @property
    def committed(self) -> bool:
        """Whether every admitted member landed and the final state was returned."""

        return self.status is OperationGroupStatus.COMMITTED


def admit_operation_group(group: OperationGroup) -> OperationGroupAdmission:
    """Admit only an explicitly ordered, same-source, same-moment group."""

    if type(group) is not OperationGroup:
        raise TypeError("group must be exactly OperationGroup")

    members = group.members
    member_ids = tuple(
        member.operation.op_id if type(member.operation.op_id) is str else ""
        for member in members
    )
    ordinals = tuple(member.ordinal for member in members)
    issues: list[OperationGroupIssue] = []

    if not members:
        issues.append(
            OperationGroupIssue(
                code=OperationGroupIssueCode.EMPTY,
                member_ids=(),
                detail="an atomic operation group must contain at least one member",
            )
        )

    nonempty_ids = tuple(value for value in member_ids if value.strip())
    if len(nonempty_ids) != len(member_ids):
        issues.append(
            OperationGroupIssue(
                code=OperationGroupIssueCode.OP_ID_MISSING,
                member_ids=member_ids,
                detail="every group member requires an intrinsic non-empty op_id",
            )
        )
    duplicates = tuple(
        sorted({value for value in nonempty_ids if nonempty_ids.count(value) > 1})
    )
    if duplicates:
        issues.append(
            OperationGroupIssue(
                code=OperationGroupIssueCode.DUPLICATE_MEMBER,
                member_ids=duplicates,
                detail="group membership repeats an intrinsic operation identity",
            )
        )

    for member_index, member in enumerate(members):
        operation = member.operation
        member_id = member_ids[member_index]
        if operation.group_id != group.group_id:
            issues.append(
                OperationGroupIssue(
                    code=OperationGroupIssueCode.GROUP_ID_MISMATCH,
                    member_ids=(member_id,),
                    detail=(
                        "operation group_id does not equal the candidate group's "
                        "explicit group_id"
                    ),
                )
            )
        if member.ordinal is None:
            issues.append(
                OperationGroupIssue(
                    code=OperationGroupIssueCode.ORDINAL_MISSING,
                    member_ids=(member_id,),
                    detail="group order must be supplied by an explicit ordinal",
                )
            )

    present_ordinals = tuple(
        value for value in ordinals if value is not None
    )
    if len(present_ordinals) == len(ordinals) and tuple(sorted(present_ordinals)) != tuple(
        range(len(members))
    ):
        issues.append(
            OperationGroupIssue(
                code=OperationGroupIssueCode.ORDINAL_INVALID,
                member_ids=member_ids,
                detail="group ordinals must form a dense zero-based range",
            )
        )

    sources = tuple(member.operation.source for member in members)
    if any(source is None for source in sources):
        missing_ids = tuple(
            member_ids[index]
            for index, member in enumerate(members)
            if member.operation.source is None
        )
        issues.append(
            OperationGroupIssue(
                code=OperationGroupIssueCode.SOURCE_MISSING,
                member_ids=missing_ids,
                detail="every atomic group member requires an OperationSource",
            )
        )

    present_sources = tuple(source for source in sources if source is not None)
    effective_values = tuple(source.effective for source in present_sources)
    statute_values = tuple(source.statute_id for source in present_sources)
    effective = effective_values[0] if effective_values else ""
    source_statute_id = statute_values[0] if statute_values else ""
    if any(not value.strip() for value in effective_values):
        issues.append(
            OperationGroupIssue(
                code=OperationGroupIssueCode.EFFECTIVE_MISSING,
                member_ids=member_ids,
                detail="atomic group members require one non-empty source effective moment",
            )
        )
    if len(set(effective_values)) > 1:
        issues.append(
            OperationGroupIssue(
                code=OperationGroupIssueCode.EFFECTIVE_MISMATCH,
                member_ids=member_ids,
                detail="atomic group members must share one source effective moment",
            )
        )
    if len(set(statute_values)) > 1:
        issues.append(
            OperationGroupIssue(
                code=OperationGroupIssueCode.SOURCE_STATUTE_MISMATCH,
                member_ids=member_ids,
                detail="atomic group members must share one source statute",
            )
        )

    return OperationGroupAdmission(
        group_id=group.group_id,
        member_ids=member_ids,
        ordinals=ordinals,
        source_statute_id=source_statute_id,
        effective=effective,
        accepted=not issues,
        issues=tuple(issues),
    )


def apply_operation_group(
    base_state: State,
    group: OperationGroup,
    *,
    profile: ApplyProfile[State],
    source_statute: str = "",
) -> OperationGroupResult[State]:
    """Apply an admitted group through a private fold and commit all-or-none.

    The member tuple is never used as an ordering authority: after admission it
    is sorted by the explicit dense ordinal.  A member that does not land, or a
    known strict apply exception, rolls the private fold back to ``base_state``;
    all already-attempted writes are retained as ``rolled_back`` receipts and
    all remaining members as ``not_attempted`` receipts.
    """

    if type(group) is not OperationGroup:
        raise TypeError("group must be exactly OperationGroup")
    admission = admit_operation_group(group)
    if not admission.accepted:
        return OperationGroupResult(
            group_id=group.group_id,
            status=OperationGroupStatus.ADMISSION_REJECTED,
            before=base_state,
            after=base_state,
            admission=admission,
            members=tuple(
                OperationGroupMemberReceipt(
                    operation_id=member.operation.op_id,
                    ordinal=member.ordinal,
                    status=OperationGroupMemberStatus.ADMISSION_REJECTED,
                )
                for member in group.members
            ),
            issues=admission.issues,
            atomic_commit_proved=False,
        )

    ordered = tuple(
        sorted(
            group.members,
            key=lambda member: member.ordinal if member.ordinal is not None else -1,
        )
    )
    working_state = base_state
    # Applying a grouped source fold keeps the previous immutable state alive
    # in each typed receipt.  Reuse its canonical state head across the outcome
    # and independent observation projections, and across the next member's
    # ``before`` side; this changes no legal state or evidence content.
    state_head_cache = StateHeadCache()
    receipts: list[OperationGroupMemberReceipt[State]] = []
    issues: list[OperationGroupIssue] = []
    for index, member in enumerate(ordered):
        operation = member.operation
        try:
            result = apply_op(
                working_state,
                operation,
                provenance=operation.source,
                profile=profile,
                source_statute=source_statute,
                _state_head_cache=state_head_cache,
            )
        except ApplySeamRecoveryRaised as exc:
            failure = exc.failure
            receipts.append(
                OperationGroupMemberReceipt(
                    operation_id=operation.op_id,
                    ordinal=member.ordinal,
                    status=OperationGroupMemberStatus.EXCEPTION,
                    error_code=failure.reason_code,
                    detail=failure.message,
                )
            )
            issues.append(
                OperationGroupIssue(
                    code=OperationGroupIssueCode.MEMBER_EXCEPTION,
                    member_ids=(operation.op_id,),
                    detail=failure.message,
                )
            )
            break
        except ApplySeamRecoveryContractViolation as exc:
            receipts.append(
                OperationGroupMemberReceipt(
                    operation_id=operation.op_id,
                    ordinal=member.ordinal,
                    status=OperationGroupMemberStatus.EXCEPTION,
                    error_code=exc.failure.reason_code,
                    detail=exc.detail,
                )
            )
            issues.append(
                OperationGroupIssue(
                    code=OperationGroupIssueCode.MEMBER_EXCEPTION,
                    member_ids=(operation.op_id,),
                    detail=exc.detail,
                )
            )
            break

        if not result.applied:
            receipts.append(
                OperationGroupMemberReceipt(
                    operation_id=operation.op_id,
                    ordinal=member.ordinal,
                    status=OperationGroupMemberStatus.REJECTED,
                    result=result,
                    error_code=OperationGroupIssueCode.MEMBER_NOT_LANDED.value,
                    detail=(
                        "group member did not land; the private fold is rolled back"
                    ),
                )
            )
            issues.append(
                OperationGroupIssue(
                    code=OperationGroupIssueCode.MEMBER_NOT_LANDED,
                    member_ids=(operation.op_id,),
                    detail="group member did not land through the universal apply seam",
                )
            )
            break

        receipts.append(
            OperationGroupMemberReceipt(
                operation_id=operation.op_id,
                ordinal=member.ordinal,
                status=OperationGroupMemberStatus.APPLIED,
                result=result,
            )
        )
        working_state = result.new_state

    if issues:
        rolled_back = tuple(
            OperationGroupMemberReceipt(
                operation_id=receipt.operation_id,
                ordinal=receipt.ordinal,
                status=(
                    OperationGroupMemberStatus.ROLLED_BACK
                    if receipt.status is OperationGroupMemberStatus.APPLIED
                    else receipt.status
                ),
                result=receipt.result,
                error_code=receipt.error_code,
                detail=receipt.detail,
            )
            for receipt in receipts
        )
        attempted_ids = frozenset(receipt.operation_id for receipt in receipts)
        rolled_back += tuple(
            OperationGroupMemberReceipt(
                operation_id=member.operation.op_id,
                ordinal=member.ordinal,
                status=OperationGroupMemberStatus.NOT_ATTEMPTED,
            )
            for member in ordered
            if member.operation.op_id not in attempted_ids
        )
        return OperationGroupResult(
            group_id=group.group_id,
            status=OperationGroupStatus.ROLLED_BACK,
            before=base_state,
            after=base_state,
            admission=admission,
            members=rolled_back,
            issues=tuple(issues),
            atomic_commit_proved=True,
        )

    return OperationGroupResult(
        group_id=group.group_id,
        status=OperationGroupStatus.COMMITTED,
        before=base_state,
        after=working_state,
        admission=admission,
        members=tuple(receipts),
        issues=(),
        atomic_commit_proved=True,
    )


__all__ = [
    "CORE_OPERATION_GROUP_ADMISSION_RULE_ID",
    "CORE_OPERATION_GROUP_ATOMICITY_RULE_ID",
    "OperationGroup",
    "OperationGroupAdmission",
    "OperationGroupIssue",
    "OperationGroupIssueCode",
    "OperationGroupMember",
    "OperationGroupMemberReceipt",
    "OperationGroupMemberStatus",
    "OperationGroupResult",
    "OperationGroupStatus",
    "admit_operation_group",
    "apply_operation_group",
]
