"""Observation-only execution qualification for Japan amendment families.

The parser-family matrix answers whether the canonical recognizer owned a
candidate.  This matrix answers the next, separate question: for the typed
clauses that were selected for a lower/replay attempt, which family reached a
canonical operation, which operation landed, and which clauses remain
unattempted or blocked.  It is an evidence projection, not a replay permit.

The builder consumes only typed parser/stage objects.  It never rescans source
text and it deliberately treats omitted clauses as ``not_attempted`` rather
than treating one successful witness as corpus-wide family qualification.
"""

from collections import Counter
from dataclasses import dataclass
from typing import ClassVar, Literal

from lawvm.core.stage_result import StageResult
from lawvm.japan.amendment_ast import JPAmendmentClause, JPAmendmentParse
from lawvm.japan.lowering import JPLoweredClause
from lawvm.japan.replay import JPReplayGroupResult, JPReplayResult

__all__ = [
    "JAPAN_EXECUTION_QUALIFICATION_RULE_ID",
    "JPExecutionQualificationMatrix",
    "JPExecutionQualificationRow",
    "JPExecutionQualificationStatus",
    "JPFamilyExecutionObservation",
    "build_japan_execution_qualification_matrix",
    "observe_japan_clause_execution",
]

JAPAN_EXECUTION_QUALIFICATION_RULE_ID = (
    "japan.parser.execution_qualification.v1"
)
JPExecutionQualificationStatus = Literal[
    "unobserved",
    "not_attempted",
    "qualified",
    "partial",
    "blocked",
]


@dataclass(frozen=True, slots=True)
class JPFamilyExecutionObservation:
    """Typed result for one parser-owned clause.

    ``lowering_status`` and ``replay_status`` are deliberately descriptive
    statuses.  They do not carry a portable execution capability.
    """

    clause_id: str
    family: str
    lowering_status: Literal["owned", "blocked"]
    replay_status: Literal["not_attempted", "applied", "blocked"]
    operation_id: str = ""
    migration_event_ids: tuple[str, ...] = ()
    lowering_residual_kinds: tuple[str, ...] = ()
    replay_residual_kinds: tuple[str, ...] = ()
    replay_authorized: ClassVar[bool] = False

    def __post_init__(self) -> None:
        for name in ("clause_id", "family"):
            value = getattr(self, name)
            if type(value) is not str or not value.strip():
                raise ValueError(f"{name} must be non-empty text")
        if self.lowering_status not in {"owned", "blocked"}:
            raise ValueError("lowering_status is invalid")
        if self.replay_status not in {"not_attempted", "applied", "blocked"}:
            raise ValueError("replay_status is invalid")
        if type(self.operation_id) is not str:
            raise TypeError("operation_id must be text")
        for name in (
            "migration_event_ids",
            "lowering_residual_kinds",
            "replay_residual_kinds",
        ):
            values = tuple(getattr(self, name))
            if any(type(item) is not str or not item.strip() for item in values):
                raise TypeError(f"{name} must contain non-empty text")
            object.__setattr__(self, name, values)
        if self.lowering_status == "blocked" and not self.lowering_residual_kinds:
            raise ValueError("blocked lowering requires residual kinds")
        if self.replay_status == "applied" and not self.operation_id:
            raise ValueError("applied replay requires an operation id")

    def as_dict(self) -> dict[str, object]:
        return {
            "clause_id": self.clause_id,
            "family": self.family,
            "lowering_status": self.lowering_status,
            "replay_status": self.replay_status,
            "operation_id": self.operation_id,
            "migration_event_ids": list(self.migration_event_ids),
            "lowering_residual_kinds": list(self.lowering_residual_kinds),
            "replay_residual_kinds": list(self.replay_residual_kinds),
            "replay_authorized": self.replay_authorized,
        }


def observe_japan_clause_execution(
    clause: JPAmendmentClause,
    lowered: StageResult[JPLoweredClause],
    replay: JPReplayResult | JPReplayGroupResult | None = None,
) -> JPFamilyExecutionObservation:
    """Turn one typed lower/replay result into an evidence observation."""

    if not isinstance(clause, JPAmendmentClause):
        raise TypeError("clause must be JPAmendmentClause")
    if not isinstance(lowered, StageResult) or not isinstance(
        lowered.value, JPLoweredClause
    ):
        raise TypeError("lowered must be StageResult[JPLoweredClause]")
    if replay is not None and not isinstance(
        replay, (JPReplayResult, JPReplayGroupResult)
    ):
        raise TypeError("replay must be JPReplayResult, JPReplayGroupResult or None")
    lowering_residuals = tuple(item.kind for item in lowered.residuals)
    operation = lowered.value.operation
    operation_group = lowered.value.operation_group
    lowering_status: Literal["owned", "blocked"] = (
        "owned"
        if (operation is not None or operation_group is not None)
        and not lowered.has_blocking_residual()
        else "blocked"
    )
    if replay is None:
        replay_status: Literal["not_attempted", "applied", "blocked"] = (
            "not_attempted"
        )
        replay_residuals: tuple[str, ...] = ()
    else:
        replay_residuals = tuple(item.kind for item in replay.residuals)
        replay_status = (
            "applied"
            if replay.applied and not replay.residuals
            else "blocked"
        )
    operation_id = (
        operation.op_id
        if operation is not None
        else operation_group.group_id
        if operation_group is not None
        else ""
    )
    return JPFamilyExecutionObservation(
        clause_id=clause.clause_id,
        family=clause.family,
        lowering_status=lowering_status,
        replay_status=replay_status,
        operation_id=operation_id,
        migration_event_ids=tuple(
            event.event_id for event in lowered.value.migration_events
        ),
        lowering_residual_kinds=lowering_residuals,
        replay_residual_kinds=replay_residuals,
    )


@dataclass(frozen=True, slots=True)
class JPExecutionQualificationRow:
    """One family row in the lower/replay execution account."""

    manifestation_id: str
    family: str
    parser_accepted_count: int
    parser_residual_count: int
    attempted_count: int
    unattempted_count: int
    lowering_owned_count: int
    replay_applied_count: int
    blocked_count: int
    migration_event_count: int
    clause_ids: tuple[str, ...]
    residual_kinds: tuple[tuple[str, int], ...]
    status: JPExecutionQualificationStatus
    replay_authorized: ClassVar[bool] = False

    def __post_init__(self) -> None:
        for name in ("manifestation_id", "family"):
            value = getattr(self, name)
            if type(value) is not str or not value.strip():
                raise ValueError(f"{name} must be non-empty text")
        numeric = (
            "parser_accepted_count",
            "parser_residual_count",
            "attempted_count",
            "unattempted_count",
            "lowering_owned_count",
            "replay_applied_count",
            "blocked_count",
            "migration_event_count",
        )
        for name in numeric:
            value = getattr(self, name)
            if type(value) is not int or value < 0:
                raise ValueError(f"{name} must be a non-negative integer")
        if self.attempted_count + self.unattempted_count != self.parser_accepted_count:
            raise ValueError("execution row does not conserve parser-owned clauses")
        if self.lowering_owned_count > self.attempted_count:
            raise ValueError("lowering_owned_count exceeds attempted_count")
        # Permissive dry-runs may land a candidate operation even while the
        # lowering stage retains a blocking temporal/source residual.  Keep
        # those two observations separate instead of laundering the residual
        # into a clean lowering claim.
        if self.replay_applied_count > self.attempted_count:
            raise ValueError("replay_applied_count exceeds attempted_count")
        object.__setattr__(self, "clause_ids", tuple(self.clause_ids))
        if len(self.clause_ids) != self.attempted_count:
            raise ValueError("clause_ids must account for attempted_count")
        if len(set(self.clause_ids)) != len(self.clause_ids):
            raise ValueError("clause_ids must be unique")
        object.__setattr__(self, "residual_kinds", tuple(self.residual_kinds))
        if any(
            type(kind) is not str
            or not kind.strip()
            or type(count) is not int
            or count < 0
            for kind, count in self.residual_kinds
        ):
            raise TypeError("residual_kinds must contain non-negative pairs")
        if self.status not in {
            "unobserved",
            "not_attempted",
            "qualified",
            "partial",
            "blocked",
        }:
            raise ValueError("status is invalid")

    def as_dict(self) -> dict[str, object]:
        return {
            "manifestation_id": self.manifestation_id,
            "family": self.family,
            "parser_accepted_count": self.parser_accepted_count,
            "parser_residual_count": self.parser_residual_count,
            "attempted_count": self.attempted_count,
            "unattempted_count": self.unattempted_count,
            "lowering_owned_count": self.lowering_owned_count,
            "replay_applied_count": self.replay_applied_count,
            "blocked_count": self.blocked_count,
            "migration_event_count": self.migration_event_count,
            "clause_ids": list(self.clause_ids),
            "residual_kinds": {kind: count for kind, count in self.residual_kinds},
            "status": self.status,
            "replay_authorized": self.replay_authorized,
        }


@dataclass(frozen=True, slots=True)
class JPExecutionQualificationMatrix:
    """Conserved parser-owned lower/replay evidence for one manifestation."""

    manifestation_id: str
    rows: tuple[JPExecutionQualificationRow, ...]
    parser_scanned_candidates: int
    parser_accepted_candidates: int
    parser_residual_candidates: int
    parser_unclassified_candidates: int
    attempted_candidates: int
    unattempted_candidates: int
    lowering_owned_candidates: int
    replay_applied_candidates: int
    blocked_candidates: int
    residual_kinds: tuple[tuple[str, int], ...]
    rule_id: str = JAPAN_EXECUTION_QUALIFICATION_RULE_ID
    replay_authorized: ClassVar[bool] = False

    def __post_init__(self) -> None:
        if type(self.manifestation_id) is not str or not self.manifestation_id.strip():
            raise ValueError("manifestation_id must be non-empty text")
        object.__setattr__(self, "rows", tuple(self.rows))
        if not all(isinstance(row, JPExecutionQualificationRow) for row in self.rows):
            raise TypeError("rows must contain JPExecutionQualificationRow values")
        if len({row.family for row in self.rows}) != len(self.rows):
            raise ValueError("rows must contain one row per family")
        numeric = (
            "parser_scanned_candidates",
            "parser_accepted_candidates",
            "parser_residual_candidates",
            "parser_unclassified_candidates",
            "attempted_candidates",
            "unattempted_candidates",
            "lowering_owned_candidates",
            "replay_applied_candidates",
            "blocked_candidates",
        )
        for name in numeric:
            value = getattr(self, name)
            if type(value) is not int or value < 0:
                raise ValueError(f"{name} must be a non-negative integer")
        if self.parser_scanned_candidates != (
            self.parser_accepted_candidates
            + self.parser_residual_candidates
            + self.parser_unclassified_candidates
        ):
            raise ValueError("parser candidate account is not conserved")
        if self.attempted_candidates + self.unattempted_candidates != self.parser_accepted_candidates:
            raise ValueError("execution candidate account is not conserved")
        if self.rule_id != JAPAN_EXECUTION_QUALIFICATION_RULE_ID:
            raise ValueError("rule_id is not caller-selectable")
        object.__setattr__(self, "residual_kinds", tuple(self.residual_kinds))

    @property
    def qualified(self) -> bool:
        """Whether every parser-owned candidate replayed without blockers."""

        return (
            self.parser_unclassified_candidates == 0
            and self.parser_residual_candidates == 0
            and self.unattempted_candidates == 0
            and self.blocked_candidates == 0
            and self.replay_applied_candidates == self.parser_accepted_candidates
        )

    def as_dict(self) -> dict[str, object]:
        return {
            "schema_version": "lawvm.japan.execution_qualification.v1",
            "rule_id": self.rule_id,
            "manifestation_id": self.manifestation_id,
            "parser_scanned_candidates": self.parser_scanned_candidates,
            "parser_accepted_candidates": self.parser_accepted_candidates,
            "parser_residual_candidates": self.parser_residual_candidates,
            "parser_unclassified_candidates": self.parser_unclassified_candidates,
            "attempted_candidates": self.attempted_candidates,
            "unattempted_candidates": self.unattempted_candidates,
            "lowering_owned_candidates": self.lowering_owned_candidates,
            "replay_applied_candidates": self.replay_applied_candidates,
            "blocked_candidates": self.blocked_candidates,
            "residual_kinds": {kind: count for kind, count in self.residual_kinds},
            "qualified": self.qualified,
            "rows": [row.as_dict() for row in self.rows],
            "replay_authorized": self.replay_authorized,
        }


def build_japan_execution_qualification_matrix(
    parsed: JPAmendmentParse,
    observations: tuple[JPFamilyExecutionObservation, ...] = (),
) -> JPExecutionQualificationMatrix:
    """Build a conserved execution account from typed parser and stage results."""

    if not isinstance(parsed, JPAmendmentParse):
        raise TypeError("parsed must be JPAmendmentParse")
    observations = tuple(observations)
    if not all(isinstance(item, JPFamilyExecutionObservation) for item in observations):
        raise TypeError("observations must contain JPFamilyExecutionObservation values")
    clauses = {clause.clause_id: clause for clause in parsed.clauses}
    if len(clauses) != len(parsed.clauses):
        raise ValueError("parser clauses must have unique clause IDs")
    seen: set[str] = set()
    for observation in observations:
        if observation.clause_id in seen:
            raise ValueError("execution observations must have unique clause IDs")
        seen.add(observation.clause_id)
        clause = clauses.get(observation.clause_id)
        if clause is None:
            raise ValueError("execution observation names an unknown parser clause")
        if clause.family != observation.family:
            raise ValueError("execution observation family disagrees with parser clause")

    accepted_by_family = Counter(clause.family for clause in parsed.clauses)
    parser_residual_by_family = dict(parsed.family_residual_counts)
    family_order = tuple(
        dict.fromkeys(
            (*sorted(accepted_by_family), *sorted(parser_residual_by_family))
        )
    )
    by_family: dict[str, list[JPFamilyExecutionObservation]] = {
        family: [] for family in family_order
    }
    for observation in observations:
        by_family.setdefault(observation.family, []).append(observation)

    rows: list[JPExecutionQualificationRow] = []
    all_residual_kinds: Counter[str] = Counter()
    for family in family_order:
        family_observations = by_family[family]
        accepted_count = accepted_by_family.get(family, 0)
        attempted = len(family_observations)
        unattempted = accepted_count - attempted
        lowering_owned = sum(
            item.lowering_status == "owned" for item in family_observations
        )
        replay_applied = sum(
            item.replay_status == "applied" for item in family_observations
        )
        blocked = sum(
            item.lowering_status == "blocked" or item.replay_status == "blocked"
            for item in family_observations
        )
        residuals = Counter(
            kind
            for item in family_observations
            for kind in (*item.lowering_residual_kinds, *item.replay_residual_kinds)
        )
        all_residual_kinds.update(residuals)
        if accepted_count == 0:
            qualification_status: JPExecutionQualificationStatus = "unobserved"
        elif attempted == 0:
            qualification_status = "not_attempted"
        elif blocked and replay_applied == 0:
            qualification_status = "blocked"
        elif (
            unattempted == 0
            and blocked == 0
            and replay_applied == accepted_count
        ):
            qualification_status = "qualified"
        else:
            qualification_status = "partial"
        rows.append(
            JPExecutionQualificationRow(
                manifestation_id=parsed.manifestation_id,
                family=family,
                parser_accepted_count=accepted_count,
                parser_residual_count=parser_residual_by_family.get(family, 0),
                attempted_count=attempted,
                unattempted_count=unattempted,
                lowering_owned_count=lowering_owned,
                replay_applied_count=replay_applied,
                blocked_count=blocked,
                migration_event_count=sum(
                    len(item.migration_event_ids) for item in family_observations
                ),
                clause_ids=tuple(item.clause_id for item in family_observations),
                residual_kinds=tuple(sorted(residuals.items())),
                status=qualification_status,
            )
        )

    parser_residual_count = sum(parser_residual_by_family.values())
    parser_accepted_count = len(parsed.clauses)
    parser_unclassified = (
        parsed.scanned_candidates - parser_accepted_count - parser_residual_count
    )
    if parser_unclassified < 0:
        raise ValueError("parser account exceeds scanned candidates")
    return JPExecutionQualificationMatrix(
        manifestation_id=parsed.manifestation_id,
        rows=tuple(rows),
        parser_scanned_candidates=parsed.scanned_candidates,
        parser_accepted_candidates=parser_accepted_count,
        parser_residual_candidates=parser_residual_count,
        parser_unclassified_candidates=parser_unclassified,
        attempted_candidates=len(observations),
        unattempted_candidates=parser_accepted_count - len(observations),
        lowering_owned_candidates=sum(
            item.lowering_status == "owned" for item in observations
        ),
        replay_applied_candidates=sum(
            item.replay_status == "applied" for item in observations
        ),
        blocked_candidates=sum(
            item.lowering_status == "blocked" or item.replay_status == "blocked"
            for item in observations
        ),
        residual_kinds=tuple(sorted(all_residual_kinds.items())),
    )
