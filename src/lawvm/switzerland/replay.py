"""Expression-local Swiss dry-run/replay orchestration."""

from dataclasses import dataclass
from datetime import date

from lawvm.core.expression_account import LegalExpressionRef
from lawvm.switzerland.dry_run import CHDryRunResult, CHDryRunStatus, CHExpressionState, dry_run_operation
from lawvm.switzerland.effect_terminal_account import (
    CHEffectTerminalCoverage,
    CHEffectTerminalRow,
    CHEffectTerminalStatus,
    close_effect_terminal_account,
)
from lawvm.switzerland.lowering import CHLoweredExpressionOperation
from lawvm.switzerland.timeline import CHExpressionTimeline, timeline_from_dry_runs

@dataclass(frozen=True, slots=True)
class CHReplayResult:
    """Dry-run heads, receipts, and per-expression before/after records.

    ``dry_run_records`` are not a point-in-time statute and not in-force law.
    """

    expression_states: tuple[CHExpressionState, ...]
    dry_runs: tuple[CHDryRunResult, ...]
    dry_run_records: tuple[CHExpressionTimeline, ...]
    terminal_account: CHEffectTerminalCoverage
    residual_ids: tuple[str, ...] = ()

    @property
    def clean(self) -> bool:
        return self.terminal_account.complete and not self.residual_ids and all(
            result.status is CHDryRunStatus.APPLIED and result.clean_boundary for result in self.dry_runs
        )


def dry_run_admitted_operations(
    initial_states: tuple[CHExpressionState, ...],
    lowered: tuple[CHLoweredExpressionOperation, ...],
    *,
    effect_date: date,
) -> CHReplayResult:
    """Run each expression lane through the witnessed copy-on-write seam.

    A failed operation never updates the corresponding state head.  The
    terminal account closes both applied and blocked rows, including missing or
    duplicate operation associations.
    """

    state_by_expression = {state.expression.derived_id(): state for state in initial_states}
    if len(state_by_expression) != len(initial_states):
        raise ValueError("initial expression states must be unique")
    dry_runs: list[CHDryRunResult] = []
    operation_results: dict[str, list[CHDryRunResult]] = {}
    occurrence_items: dict[str, list[CHLoweredExpressionOperation]] = {}
    occurrence_by_operation: dict[str, str] = {}
    effective_date_by_operation: dict[str, date] = {}
    for item in lowered:
        state = state_by_expression.get(item.expression_id)
        if state is None:
            raise ValueError(f"ch.replay.expression_state_missing:{item.expression_id}")
        result = dry_run_operation(state, item)
        dry_runs.append(result)
        occurrence_by_operation[item.operation.op_id] = item.occurrence_id
        effective_date_by_operation[item.operation.op_id] = effect_date
        operation_results.setdefault(item.occurrence_id, []).append(result)
        occurrence_items.setdefault(item.occurrence_id, []).append(item)
        if result.status is CHDryRunStatus.APPLIED and result.after_state is not None and result.clean_boundary:
            state_by_expression[item.expression_id] = result.after_state
    rows: list[CHEffectTerminalRow] = []
    for occurrence_id in sorted(operation_results):
        results = operation_results[occurrence_id]
        items = occurrence_items[occurrence_id]
        dry_run_ids = tuple(result.dry_run_id for result in results)
        operation_id = items[0].operation.op_id if len(items) == 1 else None
        if all(result.status is CHDryRunStatus.APPLIED and result.clean_boundary for result in results):
            rows.append(CHEffectTerminalRow(occurrence_id, operation_id, CHEffectTerminalStatus.APPLIED, "all expression writes witnessed", dry_run_ids))
        else:
            residuals = tuple(residual for result in results for residual in result.residual_ids)
            status = CHEffectTerminalStatus.BLOCKED_TARGET if any(result.status is CHDryRunStatus.BLOCKED_TARGET for result in results) else CHEffectTerminalStatus.BLOCKED_PAYLOAD
            rows.append(CHEffectTerminalRow(occurrence_id, operation_id, status, ";".join(residuals) or "expression write blocked", dry_run_ids))
    expected = tuple(sorted(operation_results))
    terminal = close_effect_terminal_account(expected, tuple(rows))
    dry_run_records: list[CHExpressionTimeline] = []
    by_expression: dict[LegalExpressionRef, list[CHDryRunResult]] = {}
    expression_by_id = {state.expression.derived_id(): state.expression for state in initial_states}
    for result in dry_runs:
        expression_ref = expression_by_id.get(result.expression_id)
        if expression_ref is None:
            raise ValueError(f"ch.replay.expression_ref_missing:{result.expression_id}")
        by_expression.setdefault(expression_ref, []).append(result)
    for expression, results in sorted(by_expression.items(), key=lambda item: item[0].derived_id()):
        dry_run_records.append(
            timeline_from_dry_runs(
                expression,
                tuple(results),
                occurrence_by_operation=occurrence_by_operation,
                effective_date_by_operation=effective_date_by_operation,
            )
        )
    residuals = tuple(sorted(residual for result in dry_runs for residual in result.residual_ids))
    return CHReplayResult(tuple(sorted(state_by_expression.values(), key=lambda item: item.expression.derived_id())), tuple(dry_runs), tuple(dry_run_records), terminal, residuals)


__all__ = ["CHReplayResult", "dry_run_admitted_operations"]
