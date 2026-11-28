"""Conservative group, predecessor, and conflict accounting.

This module records ordering facts that existing typed operation owners already
carry.  It never uses ``sequence``, list position, hash order, or a legacy
``op_id`` as legal precedence.  A target-version citation remains a typed
claim until a caller supplies an exact predecessor occurrence ID; this module
does not guess that binding.

Atomic groups are accounted as coupled members, but the current core/apply
owners do not prove transactional rollback.  Therefore every group assessment
explicitly reports ``atomic_commit_proved=False``.
"""

from dataclasses import dataclass
from enum import StrEnum
from typing import ClassVar, Literal

from lawvm.core.ir import TargetVersionDependency
from lawvm.core.mutation_boundary import TreePath, paths_related, validate_tree_path
from lawvm.core.operation_account import DeclaredFootprint
from lawvm.core.operation_closure import ClosedOperation

class DependencyIssueCode(StrEnum):
    """Stable residual vocabulary for dependency/accounting failures."""

    DUPLICATE_OCCURRENCE = "duplicate_occurrence"
    PREDECESSOR_UNKNOWN = "predecessor_unknown"
    PREDECESSOR_SELF = "predecessor_self"
    PREDECESSOR_TIME_INVERSION = "predecessor_time_inversion"
    PREDECESSOR_UNRESOLVED = "predecessor_unresolved"
    DEPENDENCY_CYCLE = "dependency_cycle"
    GROUP_MEMBER_MISMATCH = "group_member_mismatch"
    GROUP_MOMENT_MISMATCH = "group_moment_mismatch"
    GROUP_ORDINAL_MISSING = "group_ordinal_missing"
    GROUP_ORDINAL_INVALID = "group_ordinal_invalid"
    CONFLICT_OVERLAP = "same_moment_conflict_overlap"
    CONFLICT_UNCHECKABLE = "same_moment_conflict_uncheckable"


class ConflictStatus(StrEnum):
    """Pairwise conservative conflict result."""

    INDEPENDENT = "independent"
    OVERLAP = "overlap"
    UNCHECKABLE = "uncheckable"
    PRECEDED = "preceded"


@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class DependencyIssue:
    """One preserved graph/group/conflict residual."""

    code: DependencyIssueCode | str
    subject: str
    detail: str
    blocking: bool = True

    replay_authorized: ClassVar[bool] = False

    def __post_init__(self) -> None:
        if not isinstance(self.code, (DependencyIssueCode, str)):
            raise TypeError("DependencyIssue.code must be string or DependencyIssueCode")
        if type(self.subject) is not str or not self.subject.strip():
            raise ValueError("DependencyIssue.subject must be non-empty text")
        if type(self.detail) is not str or not self.detail.strip():
            raise ValueError("DependencyIssue.detail must be non-empty text")
        if type(self.blocking) is not bool:
            raise TypeError("DependencyIssue.blocking must be bool")


@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class OperationOrderRecord:
    """Exact occurrence node used by the conservative predecessor graph."""

    occurrence_id: str
    effective: str
    group_id: str = ""
    ordinal: int | None = None
    predecessor_ids: tuple[str, ...] = ()
    predecessor_claim: TargetVersionDependency | None = None
    footprint: DeclaredFootprint | None = None

    replay_authorized: ClassVar[bool] = False

    @classmethod
    def from_closed_operation(
        cls,
        closed: ClosedOperation,
        *,
        ordinal: int | None = None,
        predecessor_ids: tuple[str, ...] = (),
        footprint: DeclaredFootprint | None = None,
    ) -> OperationOrderRecord:
        if type(closed) is not ClosedOperation:
            raise TypeError("closed must be exactly ClosedOperation")
        source = closed.operation.source
        if source is None:
            raise ValueError("closed operation lacks source effective moment")
        return cls(
            occurrence_id=closed.occurrence_id,
            effective=source.effective,
            group_id=closed.operation.group_id or "",
            ordinal=ordinal,
            predecessor_ids=predecessor_ids,
            predecessor_claim=closed.predecessor,
            footprint=footprint,
        )

    def __post_init__(self) -> None:
        value = self.occurrence_id
        if type(value) is not str or not value.strip():
            raise ValueError("OperationOrderRecord.occurrence_id must be non-empty text")
        value = self.effective
        if type(value) is not str or not value.strip():
            raise ValueError("OperationOrderRecord.effective must be non-empty text")
        if type(self.group_id) is not str:
            raise TypeError("OperationOrderRecord.group_id must be text")
        if self.group_id and (
            self.group_id != self.group_id.strip()
            or any(character.isspace() for character in self.group_id)
        ):
            raise ValueError("OperationOrderRecord.group_id must be canonical text")
        if self.ordinal is not None and (
            type(self.ordinal) is not int or isinstance(self.ordinal, bool) or self.ordinal < 0
        ):
            raise ValueError("OperationOrderRecord.ordinal must be a non-negative int or None")
        if type(self.predecessor_ids) is not tuple or any(
            type(value) is not str or not value.strip() for value in self.predecessor_ids
        ):
            raise TypeError("OperationOrderRecord.predecessor_ids must be non-empty strings")
        if len(set(self.predecessor_ids)) != len(self.predecessor_ids):
            raise ValueError("OperationOrderRecord.predecessor_ids must be unique")
        object.__setattr__(self, "predecessor_ids", tuple(sorted(self.predecessor_ids)))
        if self.predecessor_claim is not None and type(self.predecessor_claim) is not TargetVersionDependency:
            raise TypeError(
                "OperationOrderRecord.predecessor_claim must be TargetVersionDependency or None"
            )
        if self.footprint is not None and type(self.footprint) is not DeclaredFootprint:
            raise TypeError(
                "OperationOrderRecord.footprint must be DeclaredFootprint or None"
            )


@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class ClosedOperationDependencyInput:
    """Typed input row for the dependency-accounting evidence seam.

    ``ClosedOperation`` owns the operation identity, group claim, effective
    moment, and typed predecessor claim.  Exact predecessor occurrence IDs,
    group ordinals, and footprints are supplied only when an upstream owner
    has actually resolved them; this carrier never derives those facts from a
    sequence number, list position, or rendered operation id.
    """

    closed_operation: ClosedOperation
    ordinal: int | None = None
    predecessor_ids: tuple[str, ...] = ()
    footprint: DeclaredFootprint | None = None

    replay_authorized: ClassVar[bool] = False

    def __post_init__(self) -> None:
        if type(self.closed_operation) is not ClosedOperation:
            raise TypeError(
                "ClosedOperationDependencyInput.closed_operation must be exactly "
                "ClosedOperation"
            )
        # Reuse the exact row validation owned by OperationOrderRecord.  The
        # temporary record is evidence-only and is not retained as a second
        # source of truth.
        OperationOrderRecord.from_closed_operation(
            self.closed_operation,
            ordinal=self.ordinal,
            predecessor_ids=self.predecessor_ids,
            footprint=self.footprint,
        )


DEPENDENCY_EVIDENCE_RULE_ID = "core.operation_dependencies.closed_rows.v1"


@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class AtomicGroupAssessment:
    """Membership/ordinal report for one source-coupled group."""

    group_id: str
    member_ids: tuple[str, ...]
    ordinals: tuple[int | None, ...]
    same_effective: bool
    dense_ordinals: bool
    issues: tuple[DependencyIssue, ...] = ()
    atomic_commit_proved: bool = False

    replay_authorized: ClassVar[bool] = False

    def __post_init__(self) -> None:
        if type(self.group_id) is not str or not self.group_id.strip():
            raise ValueError("AtomicGroupAssessment.group_id must be non-empty text")
        if type(self.member_ids) is not tuple or not self.member_ids:
            raise ValueError("AtomicGroupAssessment.member_ids must be non-empty tuple")
        if any(type(value) is not str or not value.strip() for value in self.member_ids):
            raise TypeError("AtomicGroupAssessment.member_ids must contain non-empty text")
        if len(set(self.member_ids)) != len(self.member_ids):
            raise ValueError("AtomicGroupAssessment.member_ids must be unique")
        if type(self.ordinals) is not tuple or len(self.ordinals) != len(self.member_ids):
            raise ValueError("AtomicGroupAssessment.ordinals must align to member_ids")
        if any(
            value is not None
            and (type(value) is not int or isinstance(value, bool) or value < 0)
            for value in self.ordinals
        ):
            raise TypeError("AtomicGroupAssessment.ordinals must be non-negative ints or None")
        if type(self.same_effective) is not bool or type(self.dense_ordinals) is not bool:
            raise TypeError("AtomicGroupAssessment boolean fields must be bool")
        if type(self.issues) is not tuple or any(
            type(value) is not DependencyIssue for value in self.issues
        ):
            raise TypeError("AtomicGroupAssessment.issues must contain DependencyIssue")
        if type(self.atomic_commit_proved) is not bool:
            raise TypeError("AtomicGroupAssessment.atomic_commit_proved must be bool")
        if self.atomic_commit_proved:
            raise ValueError(
                "current apply owners do not prove atomic commit; this carrier is conservative"
            )

    @property
    def qualified_membership(self) -> bool:
        return self.same_effective and self.dense_ordinals and not self.issues


@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class OperationConflict:
    """Pairwise same-moment conflict/independence account."""

    left_occurrence_id: str
    right_occurrence_id: str
    left_effective: str
    right_effective: str
    status: ConflictStatus
    overlapping_paths: tuple[tuple[TreePath, TreePath], ...] = ()
    detail: str = ""
    precedence_witness: str = ""

    replay_authorized: ClassVar[bool] = False

    def __post_init__(self) -> None:
        value = self.left_occurrence_id
        if type(value) is not str or not value.strip():
            raise ValueError("OperationConflict.left_occurrence_id must be non-empty text")
        value = self.right_occurrence_id
        if type(value) is not str or not value.strip():
            raise ValueError("OperationConflict.right_occurrence_id must be non-empty text")
        value = self.left_effective
        if type(value) is not str or not value.strip():
            raise ValueError("OperationConflict.left_effective must be non-empty text")
        value = self.right_effective
        if type(value) is not str or not value.strip():
            raise ValueError("OperationConflict.right_effective must be non-empty text")
        if self.left_occurrence_id == self.right_occurrence_id:
            raise ValueError("OperationConflict cannot compare an occurrence with itself")
        if type(self.status) is not ConflictStatus:
            raise TypeError("OperationConflict.status must be ConflictStatus")
        if type(self.overlapping_paths) is not tuple:
            raise TypeError("OperationConflict.overlapping_paths must be tuple")
        for pair in self.overlapping_paths:
            if type(pair) is not tuple or len(pair) != 2:
                raise TypeError("OperationConflict.overlapping_paths entries must be path pairs")
            for path in pair:
                if type(path) is not tuple:
                    raise TypeError("OperationConflict.overlapping_paths must contain TreePath values")
                issues = validate_tree_path(path, field_name="OperationConflict.overlapping_paths path")
                if issues:
                    raise ValueError("; ".join(issues))
        if type(self.detail) is not str or type(self.precedence_witness) is not str:
            raise TypeError("OperationConflict detail fields must be text")

    @property
    def blocking(self) -> bool:
        return self.status in {
            ConflictStatus.OVERLAP,
            ConflictStatus.UNCHECKABLE,
        }


@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class DependencyGraphResult:
    """Total predecessor/group/conflict graph account."""

    status: Literal["proved", "blocked"]
    records: tuple[OperationOrderRecord, ...]
    edges: tuple[tuple[str, str], ...]
    topological_order: tuple[str, ...]
    groups: tuple[AtomicGroupAssessment, ...]
    conflicts: tuple[OperationConflict, ...]
    issues: tuple[DependencyIssue, ...]

    replay_authorized: ClassVar[bool] = False

    def __post_init__(self) -> None:
        if self.status not in {"proved", "blocked"}:
            raise ValueError("DependencyGraphResult.status must be proved or blocked")
        for field_name, values, item_type in (
            ("records", self.records, OperationOrderRecord),
            ("groups", self.groups, AtomicGroupAssessment),
            ("conflicts", self.conflicts, OperationConflict),
            ("issues", self.issues, DependencyIssue),
        ):
            if type(values) is not tuple or any(type(value) is not item_type for value in values):
                raise TypeError(f"DependencyGraphResult.{field_name} has invalid typed rows")
        if type(self.edges) is not tuple:
            raise TypeError("DependencyGraphResult.edges must be tuple")
        if type(self.topological_order) is not tuple or any(
            type(value) is not str for value in self.topological_order
        ):
            raise TypeError("DependencyGraphResult.topological_order must be tuple[str, ...]")
        if self.status == "proved" and self.issues:
            raise ValueError("proved dependency result cannot carry issues")

    @property
    def qualified(self) -> bool:
        return self.status == "proved"

    @property
    def atomic_commit_proved(self) -> bool:
        """Current apply/batch owners expose no transactional commit proof."""

        return False


@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class OperationDependencyEvidence:
    """Production evidence over exact closed-operation dependency rows.

    This is a qualification/accounting carrier only.  It retains the typed
    closed rows alongside the derived graph so a consumer can audit which
    operation owner supplied each predecessor/group/conflict fact.  It has no
    replay or authority surface, and the current apply owners cannot establish
    an atomic commit proof.
    """

    inputs: tuple[ClosedOperationDependencyInput, ...]
    records: tuple[OperationOrderRecord, ...]
    graph: DependencyGraphResult
    rule_id: str = DEPENDENCY_EVIDENCE_RULE_ID

    replay_authorized: ClassVar[bool] = False
    authorizes_mutation: ClassVar[bool] = False

    @classmethod
    def from_closed_operations(
        cls,
        inputs: tuple[ClosedOperationDependencyInput, ...],
    ) -> OperationDependencyEvidence:
        if type(inputs) is not tuple or not inputs:
            raise ValueError(
                "inputs must be a non-empty exact tuple of "
                "ClosedOperationDependencyInput"
            )
        if any(type(item) is not ClosedOperationDependencyInput for item in inputs):
            raise TypeError(
                "inputs must contain ClosedOperationDependencyInput values"
            )
        input_records = tuple(
            OperationOrderRecord.from_closed_operation(
                item.closed_operation,
                ordinal=item.ordinal,
                predecessor_ids=item.predecessor_ids,
                footprint=item.footprint,
            )
            for item in inputs
        )
        records = tuple(sorted(input_records, key=lambda record: record.occurrence_id))
        return cls(
            inputs=inputs,
            records=records,
            graph=build_dependency_graph(input_records),
        )

    def __post_init__(self) -> None:
        if type(self.inputs) is not tuple or not self.inputs:
            raise ValueError(
                "inputs must be a non-empty exact tuple of "
                "ClosedOperationDependencyInput"
            )
        if any(type(item) is not ClosedOperationDependencyInput for item in self.inputs):
            raise TypeError(
                "inputs must contain ClosedOperationDependencyInput values"
            )
        if type(self.records) is not tuple or not self.records:
            raise ValueError("records must be a non-empty exact tuple")
        if any(type(record) is not OperationOrderRecord for record in self.records):
            raise TypeError("records must contain OperationOrderRecord values")
        if type(self.graph) is not DependencyGraphResult:
            raise TypeError("graph must be exactly DependencyGraphResult")
        expected_records = tuple(
            OperationOrderRecord.from_closed_operation(
                item.closed_operation,
                ordinal=item.ordinal,
                predecessor_ids=item.predecessor_ids,
                footprint=item.footprint,
            )
            for item in self.inputs
        )
        canonical_records = tuple(
            sorted(expected_records, key=lambda record: record.occurrence_id)
        )
        if self.records != canonical_records:
            raise ValueError(
                "records do not exactly reproduce the closed-operation inputs"
            )
        if self.graph.records != canonical_records:
            raise ValueError("graph records do not exactly reproduce the evidence records")
        if self.rule_id != DEPENDENCY_EVIDENCE_RULE_ID:
            raise ValueError("dependency evidence rule id is not caller-selectable")
        if self.graph.atomic_commit_proved:
            raise ValueError("dependency evidence cannot claim atomic commit")

    @property
    def status(self) -> Literal["proved", "blocked"]:
        return self.graph.status

    @property
    def qualified(self) -> bool:
        return self.graph.qualified

    @property
    def atomic_commit_proved(self) -> bool:
        """The current apply/batch owners expose sequential evidence only."""

        return False


def _paths_overlap(
    left: DeclaredFootprint,
    right: DeclaredFootprint,
) -> tuple[tuple[TreePath, TreePath], ...]:
    pairs: list[tuple[TreePath, TreePath]] = []
    for left_path in left.all_paths:
        for right_path in right.all_paths:
            # The empty root prefix is a whole-state declaration and therefore
            # overlaps every concrete region. ``paths_related`` intentionally
            # treats an empty path as non-symbolic in ordinary tree relations;
            # the account must preserve this conservative whole-state meaning.
            if not left_path or not right_path or paths_related(left_path, right_path):
                pairs.append((left_path, right_path))
    return tuple(pairs)


def assess_operation_conflict(
    left: OperationOrderRecord,
    right: OperationOrderRecord,
) -> OperationConflict:
    """Assess whether two operations can be reordered without a precedence proof."""

    if type(left) is not OperationOrderRecord or type(right) is not OperationOrderRecord:
        raise TypeError("left and right must be OperationOrderRecord")
    if left.occurrence_id == right.occurrence_id:
        raise ValueError("cannot assess a conflict against the same occurrence")
    if left.effective != right.effective:
        return OperationConflict(
            left_occurrence_id=left.occurrence_id,
            right_occurrence_id=right.occurrence_id,
            left_effective=left.effective,
            right_effective=right.effective,
            status=ConflictStatus.PRECEDED,
            detail="different effective moments provide temporal ordering",
            precedence_witness="effective_moment",
        )
    if left.footprint is None or right.footprint is None:
        return OperationConflict(
            left_occurrence_id=left.occurrence_id,
            right_occurrence_id=right.occurrence_id,
            left_effective=left.effective,
            right_effective=right.effective,
            status=ConflictStatus.UNCHECKABLE,
            detail="same-moment independence requires complete typed footprints",
        )
    overlap = _paths_overlap(left.footprint, right.footprint)
    if overlap:
        return OperationConflict(
            left_occurrence_id=left.occurrence_id,
            right_occurrence_id=right.occurrence_id,
            left_effective=left.effective,
            right_effective=right.effective,
            status=ConflictStatus.OVERLAP,
            overlapping_paths=overlap,
            detail="same-moment declared footprints overlap without precedence",
        )
    return OperationConflict(
        left_occurrence_id=left.occurrence_id,
        right_occurrence_id=right.occurrence_id,
        left_effective=left.effective,
        right_effective=right.effective,
        status=ConflictStatus.INDEPENDENT,
        detail="complete declared footprints are disjoint",
    )


def _reachability(edges: set[tuple[str, str]], source: str, target: str) -> bool:
    if source == target:
        return True
    pending = [source]
    visited: set[str] = set()
    while pending:
        current = pending.pop()
        if current in visited:
            continue
        visited.add(current)
        for origin, destination in edges:
            if origin != current:
                continue
            if destination == target:
                return True
            pending.append(destination)
    return False


def _group_assessments(
    records: tuple[OperationOrderRecord, ...],
) -> tuple[AtomicGroupAssessment, ...]:
    grouped: dict[str, list[OperationOrderRecord]] = {}
    for record in records:
        if record.group_id:
            grouped.setdefault(record.group_id, []).append(record)
    assessments: list[AtomicGroupAssessment] = []
    for group_id in sorted(grouped):
        source_members = tuple(grouped[group_id])
        # A duplicate intrinsic occurrence is already retained as a graph
        # issue by ``build_dependency_graph``.  Do not let the malformed input
        # escape conservation by constructing an invalid group row whose
        # member_ids repeat (the carrier correctly rejects duplicate member
        # identities).  Keep one deterministic representative for the
        # diagnostic group projection, mark membership unqualified, and retain
        # every original row in ``DependencyGraphResult.records``.
        unique_members: dict[str, OperationOrderRecord] = {}
        duplicate_ids: set[str] = set()
        for member in source_members:
            if member.occurrence_id in unique_members:
                duplicate_ids.add(member.occurrence_id)
            else:
                unique_members[member.occurrence_id] = member
        if duplicate_ids:
            members = tuple(
                sorted(
                    unique_members.values(),
                    key=lambda member: (
                        member.ordinal
                        if member.ordinal is not None
                        else -1,
                        member.occurrence_id,
                    ),
                )
            )
        elif all(member.ordinal is not None for member in source_members):
            members = tuple(
                sorted(
                    source_members,
                    key=lambda member: (
                        member.ordinal
                        if member.ordinal is not None
                        else -1,
                        member.occurrence_id,
                    ),
                )
            )
        else:
            members = tuple(
                sorted(source_members, key=lambda member: member.occurrence_id)
            )
        same_effective = len({member.effective for member in members}) == 1
        ordinals = tuple(member.ordinal for member in members)
        dense = (
            not duplicate_ids
            and all(ordinal is not None for ordinal in ordinals)
            and tuple(sorted(ordinal for ordinal in ordinals if ordinal is not None))
            == tuple(range(len(members)))
        )
        issues: list[DependencyIssue] = []
        if duplicate_ids:
            issues.append(
                DependencyIssue(
                    code=DependencyIssueCode.GROUP_MEMBER_MISMATCH,
                    subject=group_id,
                    detail=(
                        "atomic-group membership contains duplicate intrinsic "
                        "occurrence identities; membership remains unqualified"
                    ),
                )
            )
        if not same_effective:
            issues.append(
                DependencyIssue(
                    code=DependencyIssueCode.GROUP_MOMENT_MISMATCH,
                    subject=group_id,
                    detail="all atomic-group members must share one effective moment",
                )
            )
        if not dense:
            code = (
                DependencyIssueCode.GROUP_ORDINAL_MISSING
                if any(ordinal is None for ordinal in ordinals)
                else DependencyIssueCode.GROUP_ORDINAL_INVALID
            )
            issues.append(
                DependencyIssue(
                    code=code,
                    subject=group_id,
                    detail="atomic-group members require a dense explicit ordinal range",
                )
            )
        assessments.append(
            AtomicGroupAssessment(
                group_id=group_id,
                member_ids=tuple(member.occurrence_id for member in members),
                ordinals=ordinals,
                same_effective=same_effective,
                dense_ordinals=dense,
                issues=tuple(issues),
            )
        )
    return tuple(assessments)


def build_dependency_graph(
    records: tuple[OperationOrderRecord, ...],
) -> DependencyGraphResult:
    """Validate exact predecessor edges and conservative same-moment conflicts."""

    if type(records) is not tuple or not records:
        raise ValueError("records must be a non-empty exact tuple")
    if any(type(record) is not OperationOrderRecord for record in records):
        raise TypeError("records must contain OperationOrderRecord values")
    # Input order is transport evidence only.  Canonicalize the graph
    # population by intrinsic occurrence identity before constructing edges or
    # returning account rows; predecessor/group ordinals remain the only legal
    # ordering facts.
    records = tuple(sorted(records, key=lambda record: record.occurrence_id))
    issues: list[DependencyIssue] = []
    by_id: dict[str, OperationOrderRecord] = {}
    for record in records:
        if record.occurrence_id in by_id:
            issues.append(
                DependencyIssue(
                    code=DependencyIssueCode.DUPLICATE_OCCURRENCE,
                    subject=record.occurrence_id,
                    detail="occurrence identity appears more than once",
                )
            )
        else:
            by_id[record.occurrence_id] = record
    edges: set[tuple[str, str]] = set()
    for record in records:
        if record.predecessor_claim is not None and not record.predecessor_ids:
            issues.append(
                DependencyIssue(
                    code=DependencyIssueCode.PREDECESSOR_UNRESOLVED,
                    subject=record.occurrence_id,
                    detail=(
                        "typed target-version dependency is not an exact occurrence "
                        "predecessor; no edge is inferred"
                    ),
                )
            )
        for predecessor_id in record.predecessor_ids:
            if predecessor_id == record.occurrence_id:
                issues.append(
                    DependencyIssue(
                        code=DependencyIssueCode.PREDECESSOR_SELF,
                        subject=record.occurrence_id,
                        detail="an occurrence cannot depend on itself",
                    )
                )
                continue
            predecessor = by_id.get(predecessor_id)
            if predecessor is None:
                issues.append(
                    DependencyIssue(
                        code=DependencyIssueCode.PREDECESSOR_UNKNOWN,
                        subject=record.occurrence_id,
                        detail=f"predecessor occurrence {predecessor_id!r} is not in the input population",
                    )
                )
                continue
            if predecessor.effective > record.effective:
                issues.append(
                    DependencyIssue(
                        code=DependencyIssueCode.PREDECESSOR_TIME_INVERSION,
                        subject=record.occurrence_id,
                        detail="predecessor effective moment is later than dependent",
                    )
                )
            edges.add((predecessor_id, record.occurrence_id))

    groups = _group_assessments(records)
    for group in groups:
        issues.extend(group.issues)
        members = [by_id[member_id] for member_id in group.member_ids]
        if group.dense_ordinals:
            ordered = sorted(members, key=lambda member: member.ordinal or 0)
            for prior, current in zip(ordered[:-1], ordered[1:], strict=True):
                edges.add((prior.occurrence_id, current.occurrence_id))

    conflicts: list[OperationConflict] = []
    for index, left in enumerate(records):
        for right in records[index + 1 :]:
            if left.effective != right.effective:
                continue
            if _reachability(edges, left.occurrence_id, right.occurrence_id) or _reachability(
                edges, right.occurrence_id, left.occurrence_id
            ):
                continue
            conflict = assess_operation_conflict(left, right)
            conflicts.append(conflict)
            if conflict.status is ConflictStatus.OVERLAP:
                issues.append(
                    DependencyIssue(
                        code=DependencyIssueCode.CONFLICT_OVERLAP,
                        subject=f"{left.occurrence_id}:{right.occurrence_id}",
                        detail=conflict.detail,
                    )
                )
            elif conflict.status is ConflictStatus.UNCHECKABLE:
                issues.append(
                    DependencyIssue(
                        code=DependencyIssueCode.CONFLICT_UNCHECKABLE,
                        subject=f"{left.occurrence_id}:{right.occurrence_id}",
                        detail=conflict.detail,
                    )
                )

    # Add the intrinsic temporal edges only after conflict checks.  They are
    # chronology, not a same-moment precedence tiebreaker.
    for left in records:
        for right in records:
            if left.occurrence_id == right.occurrence_id or left.effective >= right.effective:
                continue
            edges.add((left.occurrence_id, right.occurrence_id))

    indegree = {record.occurrence_id: 0 for record in records}
    adjacency: dict[str, set[str]] = {record.occurrence_id: set() for record in records}
    for origin, destination in edges:
        if origin not in indegree or destination not in indegree:
            continue
        if destination not in adjacency[origin]:
            adjacency[origin].add(destination)
            indegree[destination] += 1
    # Kahn worklist of zero-indegree occurrence ids.  Name is structural
    # (topological frontier), not a legal candidate/match population; sort
    # keeps the expansion deterministic without silent winner selection.
    zero_indegree = sorted(node for node, degree in indegree.items() if degree == 0)
    topological: list[str] = []
    while zero_indegree:
        current = zero_indegree.pop(0)
        topological.append(current)
        for destination in sorted(adjacency[current]):
            indegree[destination] -= 1
            if indegree[destination] == 0:
                zero_indegree.append(destination)
                zero_indegree.sort()
    # ``indegree`` is keyed by intrinsic occurrence identity.  Compare against
    # the number of unique nodes so a duplicate-identity diagnostic does not
    # masquerade as a dependency cycle in the retained graph account.
    if len(topological) != len(indegree):
        issues.append(
            DependencyIssue(
                code=DependencyIssueCode.DEPENDENCY_CYCLE,
                subject="dependency_graph",
                detail="predecessor/group dependency graph contains a cycle",
            )
        )

    graph_status: Literal["proved", "blocked"] = "blocked" if issues else "proved"
    return DependencyGraphResult(
        status=graph_status,
        records=records,
        edges=tuple(sorted(edges)),
        topological_order=tuple(topological),
        groups=groups,
        conflicts=tuple(conflicts),
        issues=tuple(issues),
    )


# Discoverable aliases; they all route to one conservative graph builder.
validate_operation_dependencies = build_dependency_graph
operation_conflict = assess_operation_conflict


__all__ = [
    "AtomicGroupAssessment",
    "ClosedOperationDependencyInput",
    "ConflictStatus",
    "DEPENDENCY_EVIDENCE_RULE_ID",
    "DependencyGraphResult",
    "DependencyIssue",
    "DependencyIssueCode",
    "OperationDependencyEvidence",
    "OperationConflict",
    "OperationOrderRecord",
    "assess_operation_conflict",
    "build_dependency_graph",
    "operation_conflict",
    "validate_operation_dependencies",
]
