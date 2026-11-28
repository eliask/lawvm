"""FI promotion dependency/group qualification evidence.

The FI promotion runner owns sequential application and occurrence-local
evidence.  This module is a read-only adapter around those typed values: it
builds the core dependency graph only from operations that can be closed at
the existing typed waist and retains a blocker row for every FI field the
occurrence owner does not carry.  In particular, a target-version claim is
never converted into an occurrence predecessor id by guessing from member or
apply order.

The carrier is deliberately not part of the execution-subject/public wire
schema and cannot authorize replay or claim transactional rollback.
"""

from dataclasses import dataclass
from enum import StrEnum
from typing import ClassVar, Literal

from lawvm.core.operation_account import DeclaredFootprint
from lawvm.core.operation_closure import (
    ClosureResidual,
    close_operation,
)
from lawvm.core.operation_dependencies import (
    AtomicGroupAssessment,
    ClosedOperationDependencyInput,
    OperationConflict,
    DependencyGraphResult,
    OperationDependencyEvidence,
    OperationOrderRecord,
)
from lawvm.core.promotion_chain_carriers.execution_subject import (
    ExecutionSubjectDescriptor,
    ExecutionSubjectMember,
    SubjectKind,
)
from lawvm.core.promotion_chain_carriers.hashing import is_content_hash
from lawvm.finland.promotion_apply_occurrence import FiPromotionApplyOccurrence
from lawvm.substrate.canonical_json import nfc

FI_PROMOTION_DEPENDENCY_RULE_ID = "fi.promotion_dependency.qualification.v1"


class FiPromotionDependencyBlockerCode(StrEnum):
    """Stable FI production qualification blocker vocabulary."""

    CLOSED_OPERATION_UNAVAILABLE = "closed_operation_unavailable"
    GROUP_ID_UNAVAILABLE = "group_id_unavailable"
    GROUP_ID_SUBJECT_MISMATCH = "group_id_subject_mismatch"
    GROUP_ID_NOT_BOUND_TO_SINGLE = "group_id_not_bound_to_single"
    GROUP_SUBJECT_DESCRIPTOR_UNAVAILABLE = "group_subject_descriptor_unavailable"
    PREDECESSOR_OCCURRENCE_ID_UNAVAILABLE = (
        "predecessor_occurrence_id_unavailable"
    )
    DEPENDENCY_GRAPH_BLOCKED = "dependency_graph_blocked"


@dataclass(frozen=True, slots=True)
class FiPromotionDependencyBlocker:
    """One retained FI dependency/group qualification gap."""

    code: FiPromotionDependencyBlockerCode
    operation_id: str
    member_ordinal: int
    detail: str
    blocking: bool = True

    replay_authorized: ClassVar[bool] = False

    def __post_init__(self) -> None:
        if type(self.code) is not FiPromotionDependencyBlockerCode:
            raise TypeError("code must be exactly FiPromotionDependencyBlockerCode")
        if type(self.operation_id) is not str or not self.operation_id.strip():
            raise ValueError("operation_id must be non-empty text")
        if type(self.member_ordinal) is not int or self.member_ordinal < 0:
            raise TypeError("member_ordinal must be a non-negative int")
        if (
            type(self.detail) is not str
            or not self.detail.strip()
            or self.detail != self.detail.strip()
            or self.detail != nfc(self.detail)
            or len(self.detail) > 400
        ):
            raise ValueError("detail must be bounded canonical NFC text")
        if type(self.blocking) is not bool:
            raise TypeError("blocking must be bool")


@dataclass(frozen=True, slots=True)
class FiPromotionDependencyEvidence:
    """Non-authorizing FI dependency/group/conflict qualification account."""

    execution_subject_root: str
    closed_inputs: tuple[ClosedOperationDependencyInput, ...]
    records: tuple[OperationOrderRecord, ...]
    graph: DependencyGraphResult | None
    blockers: tuple[FiPromotionDependencyBlocker, ...] = ()
    rule_id: str = FI_PROMOTION_DEPENDENCY_RULE_ID

    replay_authorized: ClassVar[bool] = False
    authorizes_mutation: ClassVar[bool] = False
    atomic_commit_proved: ClassVar[bool] = False

    def __post_init__(self) -> None:
        if type(self.execution_subject_root) is not str or not is_content_hash(
            self.execution_subject_root
        ):
            raise ValueError("execution_subject_root must be a content hash")
        if type(self.closed_inputs) is not tuple or any(
            type(item) is not ClosedOperationDependencyInput
            for item in self.closed_inputs
        ):
            raise TypeError(
                "closed_inputs must contain ClosedOperationDependencyInput values"
            )
        if type(self.records) is not tuple or any(
            type(item) is not OperationOrderRecord for item in self.records
        ):
            raise TypeError("records must contain OperationOrderRecord values")
        if self.graph is not None and type(self.graph) is not DependencyGraphResult:
            raise TypeError("graph must be DependencyGraphResult or None")
        if type(self.blockers) is not tuple or any(
            type(item) is not FiPromotionDependencyBlocker
            for item in self.blockers
        ):
            raise TypeError(
                "blockers must contain FiPromotionDependencyBlocker values"
            )
        if self.rule_id != FI_PROMOTION_DEPENDENCY_RULE_ID:
            raise ValueError("dependency evidence rule id is not caller-selectable")
        expected_records = tuple(
            OperationOrderRecord.from_closed_operation(
                item.closed_operation,
                ordinal=item.ordinal,
                predecessor_ids=item.predecessor_ids,
                footprint=item.footprint,
            )
            for item in self.closed_inputs
        )
        canonical_records = tuple(
            sorted(expected_records, key=lambda record: record.occurrence_id)
        )
        if self.records != canonical_records:
            raise ValueError("records do not reproduce the retained closed-operation inputs")
        if self.graph is None:
            if self.records:
                raise ValueError("a graph is required when closed-operation rows exist")
        elif self.graph.records != tuple(
            sorted(self.records, key=lambda record: record.occurrence_id)
        ):
            raise ValueError("graph records do not reproduce the retained operation rows")
        if any(
            issue.code == "dependency_cycle"
            for issue in (self.graph.issues if self.graph is not None else ())
        ) and not any(
            blocker.code is FiPromotionDependencyBlockerCode.DEPENDENCY_GRAPH_BLOCKED
            for blocker in self.blockers
        ):
            raise ValueError("dependency graph cycle must remain visible in the FI blocker matrix")

    @property
    def status(self) -> Literal["qualified", "blocked"]:
        return (
            "qualified"
            if self.graph is not None and self.graph.qualified() and not self.blockers
            else "blocked"
        )

    @property
    def qualified(self) -> bool:
        return self.status == "qualified"

    @property
    def predecessor_edges(self) -> tuple[tuple[str, str], ...]:
        return () if self.graph is None else self.graph.edges

    @property
    def group_rows(self) -> tuple[AtomicGroupAssessment, ...]:
        """Exact core group rows, or an empty tuple when no row was closable."""

        return () if self.graph is None else self.graph.groups

    @property
    def conflict_rows(self) -> tuple[OperationConflict, ...]:
        """Exact core conflict rows, or an empty tuple when no row was closable."""

        return () if self.graph is None else self.graph.conflicts


def _blocker_from_closure_residual(
    occurrence: FiPromotionApplyOccurrence,
    residuals: tuple[ClosureResidual, ...],
) -> FiPromotionDependencyBlocker:
    detail = "; ".join(
        f"{residual.field}: {residual.detail}" for residual in residuals
    )
    return FiPromotionDependencyBlocker(
        code=FiPromotionDependencyBlockerCode.CLOSED_OPERATION_UNAVAILABLE,
        operation_id=occurrence.operation_frame.legal_operation.op_id,
        member_ordinal=occurrence.member_ordinal,
        detail=detail[:400],
    )


def build_fi_promotion_dependency_evidence(
    *,
    execution_subject: ExecutionSubjectDescriptor | None = None,
    execution_subject_root: str | None = None,
    occurrences: tuple[FiPromotionApplyOccurrence, ...],
) -> FiPromotionDependencyEvidence:
    """Account exact FI occurrence rows without inferring missing dependencies."""

    if execution_subject is None:
        if type(execution_subject_root) is not str or not is_content_hash(
            execution_subject_root
        ):
            raise TypeError(
                "execution_subject_root must be a content hash when the exact "
                "ExecutionSubjectDescriptor is unavailable"
            )
        subject_root = execution_subject_root
        subject_kind: SubjectKind | None = None
        subject_group = ""
        member_by_ordinal: dict[int, ExecutionSubjectMember] = {}
    else:
        if type(execution_subject) is not ExecutionSubjectDescriptor:
            raise TypeError("execution_subject must be exactly ExecutionSubjectDescriptor")
        if execution_subject_root is not None:
            raise ValueError(
                "execution_subject and execution_subject_root are mutually exclusive"
            )
        if execution_subject.recompute_root() != execution_subject.execution_subject_root:
            raise ValueError("execution subject identity is stale")
        subject_root = execution_subject.execution_subject_root
        subject_kind = execution_subject.kind
        subject_group = execution_subject.atomic_group_id or ""
        member_by_ordinal = {
            member.member_ordinal: member for member in execution_subject.members
        }
    if type(occurrences) is not tuple or any(
        type(item) is not FiPromotionApplyOccurrence for item in occurrences
    ):
        raise TypeError("occurrences must contain FiPromotionApplyOccurrence values")
    closed_inputs: list[ClosedOperationDependencyInput] = []
    blockers: list[FiPromotionDependencyBlocker] = []
    ordered_occurrences = tuple(sorted(occurrences, key=lambda item: item.member_ordinal))
    for occurrence in ordered_occurrences:
        if execution_subject is not None and occurrence.member_ordinal not in member_by_ordinal:
            # The batch owner normally rejects this before the property is
            # reachable; retaining a typed error here prevents silent row loss
            # if a caller invokes the evidence adapter directly.
            raise ValueError(
                f"occurrence member ordinal {occurrence.member_ordinal} is outside subject"
            )
        operation = occurrence.operation_frame.legal_operation
        closure = close_operation(operation)
        if closure.is_blocked():
            if closure.blocked is None:
                raise AssertionError("invariant violated: closure.blocked is not None")
            blockers.append(
                _blocker_from_closure_residual(
                    occurrence,
                    closure.blocked.residuals,
                )
            )
            continue
        if closure.closed is None:
            raise AssertionError("invariant violated: closure.closed is not None")
        closed = closure.closed
        group_id = operation.group_id or ""
        if subject_kind is None:
            blockers.append(
                FiPromotionDependencyBlocker(
                    code=FiPromotionDependencyBlockerCode.GROUP_SUBJECT_DESCRIPTOR_UNAVAILABLE,
                    operation_id=operation.op_id,
                    member_ordinal=occurrence.member_ordinal,
                    detail=(
                        "closed FI batch retains only execution_subject_root; the "
                        "subject group descriptor is not available for exact binding"
                    ),
                )
            )
        elif subject_kind is SubjectKind.ATOMIC_GROUP:
            if not group_id:
                blockers.append(
                    FiPromotionDependencyBlocker(
                        code=FiPromotionDependencyBlockerCode.GROUP_ID_UNAVAILABLE,
                        operation_id=operation.op_id,
                        member_ordinal=occurrence.member_ordinal,
                        detail=(
                            "FI occurrence carries no operation group_id for its "
                            f"atomic subject {subject_group!r}"
                        ),
                    )
                )
            elif group_id != subject_group:
                blockers.append(
                    FiPromotionDependencyBlocker(
                        code=FiPromotionDependencyBlockerCode.GROUP_ID_SUBJECT_MISMATCH,
                        operation_id=operation.op_id,
                        member_ordinal=occurrence.member_ordinal,
                        detail=(
                            f"operation group_id {group_id!r} differs from "
                            f"subject atomic_group_id {subject_group!r}"
                        ),
                    )
                )
        elif group_id:
            blockers.append(
                FiPromotionDependencyBlocker(
                    code=FiPromotionDependencyBlockerCode.GROUP_ID_NOT_BOUND_TO_SINGLE,
                    operation_id=operation.op_id,
                    member_ordinal=occurrence.member_ordinal,
                    detail=(
                        f"operation group_id {group_id!r} is not represented by a "
                        "SINGLE execution subject"
                    ),
                )
            )
        # ``FiPromotionApplyOccurrence`` has no exact predecessor-occurrence
        # field.  A target-version claim is retained by the closed operation,
        # but it is not converted to an edge; OperationDependencyEvidence will
        # emit PREDECESSOR_UNRESOLVED for the empty id lane and this blocker
        # names the FI owner gap explicitly.
        if closed.predecessor is not None:
            blockers.append(
                FiPromotionDependencyBlocker(
                    code=FiPromotionDependencyBlockerCode.PREDECESSOR_OCCURRENCE_ID_UNAVAILABLE,
                    operation_id=operation.op_id,
                    member_ordinal=occurrence.member_ordinal,
                    detail=(
                        "typed target-version dependency is present, but the FI "
                        "occurrence owner carries no exact predecessor occurrence id"
                    ),
                )
            )
        try:
            footprint = DeclaredFootprint.from_operation(operation)
        except (TypeError, ValueError) as error:
            blockers.append(
                FiPromotionDependencyBlocker(
                    code=FiPromotionDependencyBlockerCode.CLOSED_OPERATION_UNAVAILABLE,
                    operation_id=operation.op_id,
                    member_ordinal=occurrence.member_ordinal,
                    detail=nfc(str(error).strip() or type(error).__name__)[:400],
                )
            )
            continue
        closed_inputs.append(
            ClosedOperationDependencyInput(
                closed_operation=closed,
                ordinal=occurrence.member_ordinal,
                predecessor_ids=(),
                footprint=footprint,
            )
        )

    input_records = tuple(
        OperationOrderRecord.from_closed_operation(
            item.closed_operation,
            ordinal=item.ordinal,
            predecessor_ids=item.predecessor_ids,
            footprint=item.footprint,
        )
        for item in closed_inputs
    )
    records = tuple(sorted(input_records, key=lambda record: record.occurrence_id))
    graph = (
        OperationDependencyEvidence.from_closed_operations(tuple(closed_inputs)).graph
        if closed_inputs
        else None
    )
    if graph is not None and graph.issues:
        for issue in graph.issues:
            blockers.append(
                FiPromotionDependencyBlocker(
                    code=FiPromotionDependencyBlockerCode.DEPENDENCY_GRAPH_BLOCKED,
                    operation_id=issue.subject,
                    member_ordinal=0,
                    detail=f"{issue.code}: {issue.detail}"[:400],
                )
            )
    blockers.sort(key=lambda item: (item.member_ordinal, item.code.value, item.operation_id))
    return FiPromotionDependencyEvidence(
        execution_subject_root=subject_root,
        closed_inputs=tuple(closed_inputs),
        records=records,
        graph=graph,
        blockers=tuple(blockers),
    )


__all__ = [
    "FI_PROMOTION_DEPENDENCY_RULE_ID",
    "FiPromotionDependencyBlocker",
    "FiPromotionDependencyBlockerCode",
    "FiPromotionDependencyEvidence",
    "build_fi_promotion_dependency_evidence",
]
