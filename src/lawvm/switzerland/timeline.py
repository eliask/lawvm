"""Swiss expression-local dry-run before/after records.

These records are evidence of one dry-run. They are not a compiled
timeline, not a point-in-time statute, and not in-force law.
"""

from dataclasses import dataclass
from datetime import date
from typing import ClassVar

from lawvm.core.expression_account import LegalExpressionRef
from lawvm.switzerland.dry_run import CHDryRunResult, CHDryRunStatus

@dataclass(frozen=True, slots=True)
class CHTimelineEvent:
    occurrence_id: str
    expression: LegalExpressionRef
    effective_date: date
    before_state_root: str
    after_state_root: str
    write_receipt_op_id: str
    migration_event_ids: tuple[str, ...] = ()


@dataclass(frozen=True, slots=True)
class CHExpressionTimeline:
    """One expression's dry-run events. Not a point-in-time statute."""

    expression: LegalExpressionRef
    events: tuple[CHTimelineEvent, ...]
    point_in_time_statute: ClassVar[bool] = False

    def __post_init__(self) -> None:
        occurrence_ids = [event.occurrence_id for event in self.events]
        if len(occurrence_ids) != len(set(occurrence_ids)):
            raise ValueError("dry-run record occurrence IDs must be unique")
        if any(event.expression != self.expression for event in self.events):
            raise ValueError("dry-run record event expression mismatch")
        if self.events != tuple(sorted(self.events, key=lambda event: (event.effective_date, event.occurrence_id))):
            raise ValueError("dry-run record events must be canonical date/order sorted")


def timeline_from_dry_runs(
    expression: LegalExpressionRef,
    dry_runs: tuple[CHDryRunResult, ...],
    *,
    occurrence_by_operation: dict[str, str],
    effective_date_by_operation: dict[str, date],
) -> CHExpressionTimeline:
    """Collect applied dry-run roots. The result is not in-force law."""

    events: list[CHTimelineEvent] = []
    for result in dry_runs:
        if result.after_state is None or result.write_outcome is None or result.status is not CHDryRunStatus.APPLIED:
            continue
        occurrence_id = occurrence_by_operation.get(result.operation_id)
        effective_date = effective_date_by_operation.get(result.operation_id)
        if occurrence_id is None or effective_date is None:
            raise ValueError("dry-run record missing typed occurrence/date binding")
        events.append(
            CHTimelineEvent(
                occurrence_id=occurrence_id,
                expression=expression,
                effective_date=effective_date,
                before_state_root=result.before_state.state_root,
                after_state_root=result.after_state.state_root,
                write_receipt_op_id=result.write_outcome.receipt.op_id,
                migration_event_ids=result.migration_event_ids,
            )
        )
    return CHExpressionTimeline(
        expression=expression,
        events=tuple(sorted(events, key=lambda event: (event.effective_date, event.occurrence_id))),
    )


__all__ = ["CHExpressionTimeline", "CHTimelineEvent", "timeline_from_dry_runs"]
