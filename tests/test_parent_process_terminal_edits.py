"""Test-only rebuild of a parent-process outcome from the retired flat names.

Production constructors accept custody and, where the outcome allows it, one
wave record. This module is not that constructor. It exists so hostile tests
can still name one flat field and receive a fresh closed outcome.
"""

from __future__ import annotations

from lawvm.core.ir import LegalOperation
from lawvm.core.mutation_events import MutationEvent
from lawvm.core.provenance import MigrationEvent
from lawvm.core.temporal import TemporalEvent
from lawvm.core.observed_write_audit import ObservedWriteAudit
from lawvm.core.promotion_chain_carriers.state_snapshot import ImmutableIRStateSnapshot
from lawvm.core.timeline_results import (
    TimelineCheckedTransitionHistoryInputAccount,
    TimelineHistoryCompositionExpectedWave,
    TimelineHistoryCompositionWaveEvidence,
    TimelineParentCheckedProcessTerminal,
    TimelineParentCheckedWaveCustody,
    TimelineParentCompositionProcessTerminal,
    TimelineParentOrdinaryProcessTerminal,
    TimelineParentProcessEffectRails,
    TimelineParentProcessEvidenceCustody,
    TimelineParentProcessExecutionEvidence,
    TimelineParentProcessReturnCustody,
    TimelineParentProcessSharedCustody,
    TimelineParentRejectedProcessTerminal,
    TimelineParentSourceSlotIdentity,
    TimelineParentUnavailableProcessTerminal,
    TimelineParentUnresolvedProcessTerminal,
    TimelineParentZeroOutputProcessTerminal,
    is_timeline_parent_process_terminal,
)
from lawvm.core.write_receipt import WriteReceipt

_VARIANTS: dict[type[object] | str, type[TimelineParentCompositionProcessTerminal]] = {
    TimelineParentCheckedProcessTerminal: TimelineParentCheckedProcessTerminal,
    TimelineParentOrdinaryProcessTerminal: TimelineParentOrdinaryProcessTerminal,
    TimelineParentZeroOutputProcessTerminal: TimelineParentZeroOutputProcessTerminal,
    TimelineParentUnavailableProcessTerminal: TimelineParentUnavailableProcessTerminal,
    TimelineParentRejectedProcessTerminal: TimelineParentRejectedProcessTerminal,
    TimelineParentUnresolvedProcessTerminal: TimelineParentUnresolvedProcessTerminal,
    "checked": TimelineParentCheckedProcessTerminal,
    "ordinary": TimelineParentOrdinaryProcessTerminal,
    "zero_output": TimelineParentZeroOutputProcessTerminal,
    "unavailable": TimelineParentUnavailableProcessTerminal,
    "rejected": TimelineParentRejectedProcessTerminal,
    "unresolved": TimelineParentUnresolvedProcessTerminal,
}

_FLAT_FIELDS = (
    "source_work_id",
    "order_index",
    "source_formula_request_present",
    "input_state",
    "input_revision",
    "returned_state",
    "returned_revision",
    "process_evidence_present",
    "process_initial_state",
    "process_before_apply_state",
    "process_before_apply_revision",
    "process_attempted_state",
    "process_attempted_revision",
    "process_returned_state",
    "process_returned_revision",
    "expected_source_wave",
    "checked_wave_evidence",
    "operations",
    "write_receipts",
    "temporal_events",
    "migration_events",
    "rollback_present",
    "unresolved_detail",
    "attempted_write_receipts",
    "attempted_temporal_events",
    "attempted_migration_events",
    "mutation_events",
    "attempted_mutation_events",
    "write_audits",
    "attempted_write_audits",
    "execution_evidence",
    "source_compilation_history_account",
)


def _variant(
    kind: type[object] | str,
) -> type[TimelineParentCompositionProcessTerminal]:
    variant = _VARIANTS.get(kind)
    if variant is None:
        raise TypeError("parent process terminal kind is unsupported")
    return variant


def make_parent_process_terminal(
    *,
    source_work_id: str,
    order_index: int,
    terminal_kind: type[object] | str,
    source_formula_request_present: bool,
    input_state: ImmutableIRStateSnapshot,
    input_revision: int,
    returned_state: ImmutableIRStateSnapshot | None,
    returned_revision: int | None,
    process_evidence_present: bool,
    process_initial_state: ImmutableIRStateSnapshot | None,
    process_before_apply_state: ImmutableIRStateSnapshot | None,
    process_before_apply_revision: int | None,
    process_attempted_state: ImmutableIRStateSnapshot | None,
    process_attempted_revision: int | None,
    process_returned_state: ImmutableIRStateSnapshot | None,
    process_returned_revision: int | None,
    expected_source_wave: TimelineHistoryCompositionExpectedWave | None,
    checked_wave_evidence: TimelineHistoryCompositionWaveEvidence | None,
    operations: tuple[LegalOperation, ...],
    write_receipts: tuple[WriteReceipt, ...],
    temporal_events: tuple[TemporalEvent, ...],
    migration_events: tuple[MigrationEvent, ...],
    rollback_present: bool,
    unresolved_detail: str = "",
    attempted_write_receipts: tuple[WriteReceipt, ...] = (),
    attempted_temporal_events: tuple[TemporalEvent, ...] = (),
    attempted_migration_events: tuple[MigrationEvent, ...] = (),
    mutation_events: tuple[MutationEvent, ...] = (),
    attempted_mutation_events: tuple[MutationEvent, ...] = (),
    write_audits: tuple[ObservedWriteAudit, ...] = (),
    attempted_write_audits: tuple[ObservedWriteAudit, ...] = (),
    execution_evidence: TimelineParentProcessExecutionEvidence | None = None,
    source_compilation_history_account: (
        TimelineCheckedTransitionHistoryInputAccount | None
    ) = None,
) -> TimelineParentCompositionProcessTerminal:
    """Build one closed outcome. Inconsistent flat joins still fail closed."""

    if (returned_state is None) != (returned_revision is None):
        raise ValueError("parent process return body and revision must join")
    if type(process_evidence_present) is not bool:
        raise TypeError("parent process evidence marker must be exact bool")
    process_snapshots = (
        process_initial_state,
        process_before_apply_state,
        process_attempted_state,
        process_returned_state,
    )
    if process_evidence_present != all(
        type(snapshot) is ImmutableIRStateSnapshot for snapshot in process_snapshots
    ):
        raise ValueError("parent process full evidence snapshots are incomplete")
    process_revisions = (
        process_before_apply_revision,
        process_attempted_revision,
        process_returned_revision,
    )
    if process_evidence_present != all(
        type(revision) is int and revision >= 0 for revision in process_revisions
    ):
        raise ValueError("parent process full evidence revisions are incomplete")
    if expected_source_wave is not None and type(
        expected_source_wave
    ) is not TimelineHistoryCompositionExpectedWave:
        raise TypeError("parent expected source wave must be exact Core evidence")
    if checked_wave_evidence is not None and type(
        checked_wave_evidence
    ) is not TimelineHistoryCompositionWaveEvidence:
        raise TypeError("parent checked wave must be exact Core evidence")
    if (expected_source_wave is None) != (checked_wave_evidence is None):
        raise ValueError("parent expected and checked source wave evidence must join")
    if process_evidence_present != (execution_evidence is not None):
        raise ValueError("parent process evidence marker and member custody must join")
    if execution_evidence is not None and type(
        execution_evidence
    ) is not TimelineParentProcessExecutionEvidence:
        raise TypeError("parent process execution projection must be exact")
    variant = _variant(terminal_kind)
    returned = (
        None
        if returned_state is None or returned_revision is None
        else TimelineParentProcessReturnCustody(
            state=returned_state,
            revision=returned_revision,
        )
    )
    process = None
    if process_evidence_present:
        assert type(process_initial_state) is ImmutableIRStateSnapshot
        assert type(process_before_apply_state) is ImmutableIRStateSnapshot
        assert type(process_attempted_state) is ImmutableIRStateSnapshot
        assert type(process_returned_state) is ImmutableIRStateSnapshot
        assert type(process_before_apply_revision) is int
        assert type(process_attempted_revision) is int
        assert type(process_returned_revision) is int
        assert type(execution_evidence) is TimelineParentProcessExecutionEvidence
        process = TimelineParentProcessEvidenceCustody(
            initial_state=process_initial_state,
            before_apply_state=process_before_apply_state,
            before_apply_revision=process_before_apply_revision,
            attempted_state=process_attempted_state,
            attempted_revision=process_attempted_revision,
            returned_state=process_returned_state,
            returned_revision=process_returned_revision,
            execution=execution_evidence,
        )
    wave = (
        None
        if expected_source_wave is None or checked_wave_evidence is None
        else TimelineParentCheckedWaveCustody(
            expected_source_wave=expected_source_wave,
            checked_wave_evidence=checked_wave_evidence,
        )
    )
    custody = TimelineParentProcessSharedCustody(
        identity=TimelineParentSourceSlotIdentity(
            source_work_id=source_work_id,
            order_index=order_index,
            source_formula_request_present=source_formula_request_present,
        ),
        input_state=input_state,
        input_revision=input_revision,
        returned=returned,
        process_evidence=process,
        rails=TimelineParentProcessEffectRails(
            rollback_present=rollback_present,
            operations=operations,
            write_receipts=write_receipts,
            temporal_events=temporal_events,
            migration_events=migration_events,
            unresolved_detail=unresolved_detail,
            attempted_write_receipts=attempted_write_receipts,
            attempted_temporal_events=attempted_temporal_events,
            attempted_migration_events=attempted_migration_events,
            mutation_events=mutation_events,
            attempted_mutation_events=attempted_mutation_events,
            write_audits=write_audits,
            attempted_write_audits=attempted_write_audits,
        ),
        source_compilation_history_account=source_compilation_history_account,
    )
    if variant is TimelineParentCheckedProcessTerminal:
        if wave is None:
            raise TypeError("checked parent process terminal requires its wave custody")
        return variant(custody=custody, wave=wave)
    return variant(custody=custody, wave=wave)


def replace_parent_process_terminal(
    terminal: TimelineParentCompositionProcessTerminal,
    **changes: object,
) -> TimelineParentCompositionProcessTerminal:
    """Rebuild one outcome after a flat-field edit. Custody stays one record."""

    if not is_timeline_parent_process_terminal(terminal):
        raise TypeError("parent process terminal edit requires one closed outcome")
    current: dict[str, object] = {
        name: getattr(terminal, name) for name in _FLAT_FIELDS
    }
    current["terminal_kind"] = type(terminal)
    current.update(changes)
    return make_parent_process_terminal(**current)  # type: ignore[arg-type]
