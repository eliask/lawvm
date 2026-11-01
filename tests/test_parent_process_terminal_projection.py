"""Parent-process terminals project custody. They do not store a second copy."""

from dataclasses import fields

import pytest

from lawvm.core.ir import IRNode
from lawvm.core.promotion_chain_carriers.state_snapshot import ImmutableIRStateSnapshot
from lawvm.core.semantic_types import IRNodeKind
from lawvm.core.timeline_results import (
    TimelineParentCheckedProcessTerminal,
    TimelineParentOrdinaryProcessTerminal,
    TimelineParentProcessEffectRails,
    TimelineParentProcessReturnCustody,
    TimelineParentProcessSharedCustody,
    TimelineParentRejectedProcessTerminal,
    TimelineParentSourceSlotIdentity,
    TimelineParentUnavailableProcessTerminal,
    TimelineParentUnresolvedProcessTerminal,
    TimelineParentZeroOutputProcessTerminal,
)

_FLAT_NAMES = (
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
    "execution_evidence",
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
    "source_compilation_history_account",
)

_TERMINALS = (
    TimelineParentCheckedProcessTerminal,
    TimelineParentOrdinaryProcessTerminal,
    TimelineParentZeroOutputProcessTerminal,
    TimelineParentUnavailableProcessTerminal,
    TimelineParentRejectedProcessTerminal,
    TimelineParentUnresolvedProcessTerminal,
)


def _snapshot(text: str) -> ImmutableIRStateSnapshot:
    return ImmutableIRStateSnapshot(
        exclusively_owned_root=IRNode(kind=IRNodeKind.BODY, text=text),
    )


def _custody(
    *,
    source_work_id: str,
    snapshot: ImmutableIRStateSnapshot,
    returned: bool,
) -> TimelineParentProcessSharedCustody:
    return TimelineParentProcessSharedCustody(
        identity=TimelineParentSourceSlotIdentity(
            source_work_id=source_work_id,
            order_index=2,
            source_formula_request_present=True,
        ),
        input_state=snapshot,
        input_revision=4,
        returned=(
            None
            if not returned
            else TimelineParentProcessReturnCustody(state=snapshot, revision=5)
        ),
        process_evidence=None,
        rails=TimelineParentProcessEffectRails(rollback_present=False),
    )


def test_parent_process_terminals_store_only_custody_and_wave() -> None:
    for terminal_type in _TERMINALS:
        assert tuple(field.name for field in fields(terminal_type)) == ("custody", "wave")
        assert set(_FLAT_NAMES).isdisjoint(terminal_type.__slots__)


def test_flat_names_read_custody_and_equality_ignores_any_mirror() -> None:
    snapshot = _snapshot("owned")
    custody = _custody(source_work_id="source-a", snapshot=snapshot, returned=True)
    same_custody = _custody(source_work_id="source-a", snapshot=snapshot, returned=True)
    other_custody = _custody(source_work_id="source-b", snapshot=snapshot, returned=True)
    absent_return = _custody(source_work_id="source-a", snapshot=snapshot, returned=False)

    first = TimelineParentOrdinaryProcessTerminal(custody=custody)
    second = TimelineParentOrdinaryProcessTerminal(custody=same_custody)
    renamed = TimelineParentOrdinaryProcessTerminal(custody=other_custody)
    without_return = TimelineParentOrdinaryProcessTerminal(custody=absent_return)

    assert first.source_work_id == "source-a"
    assert first.order_index == 2
    assert first.source_formula_request_present is True
    assert first.input_state is snapshot
    assert first.input_revision == 4
    assert first.returned_state is snapshot
    assert first.returned_revision == 5
    assert first.process_evidence_present is False
    assert first.process_initial_state is None
    assert first.execution_evidence is None
    assert first.expected_source_wave is None
    assert first.checked_wave_evidence is None
    assert first.operations == ()
    assert first.rollback_present is False
    assert first.source_compilation_history_account is None
    assert without_return.returned_state is None
    assert without_return.returned_revision is None

    assert first == second
    assert hash(first) == hash(second)
    assert first != renamed
    assert first != without_return
    with pytest.raises(AttributeError):
        object.__setattr__(first, "source_work_id", "source-b")
    assert first == second
    assert first.source_work_id == "source-a"
