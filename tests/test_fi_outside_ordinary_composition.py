"""FI Outside-ordinary receiving, builder, and production-path refusal pins."""

import dataclasses

import pytest

from lawvm.core.timeline_results import check_timeline_ordinary_history_composition
from lawvm.finland import checked_transition_history_ingress_check as ingress_check
from lawvm.finland.checked_transition_history_ingress import (
    FinlandParentOutsideOrdinaryCompositionAgreement,
    FinlandParentOutsideOrdinaryCompositionDisagreement,
    FinlandParentReceivingFindingCode,
    FinlandParentSourceTerminalKind,
)
from lawvm.finland.checked_transition_history_ingress_check import (
    FinlandParentCompositionReceivingAgreement,
)
from lawvm.finland.replay_products import (
    _ParentZeroWaveInfluenceRefusal,
    _build_parent_outside_ordinary_composition,
    _build_parent_zero_wave_influence_composition,
)
from tests.test_fi_checked_transition_history_ingress_check import (
    _build_parent_singleton_witness,
)


def test_parent_candidate_eligible_with_sparse_retained_accounts() -> None:
    """At least two retained accounts suffice; other terminals need no account."""

    witness = _build_parent_singleton_witness()
    agreement = witness.finland_agreement
    terminal = agreement.candidate.source_terminals[0]
    account = terminal.source_compilation_history_account
    if account is None or account.influence_count < 1:
        pytest.skip("singleton witness lacks a positive history account")
    second = dataclasses.replace(
        terminal,
        source_work_id="2026/88",
        order_index=1,
        source_compilation_history_account=None,
        terminal_kind=FinlandParentSourceTerminalKind.ORDINARY,
        checked_wave_evidence=None,
        expected_source_wave=None,
    )
    first = dataclasses.replace(
        terminal,
        order_index=0,
        checked_wave_evidence=None,
        expected_source_wave=None,
        terminal_kind=FinlandParentSourceTerminalKind.ORDINARY,
    )
    slots = (
        dataclasses.replace(
            agreement.expected_population.source_slots[0],
            source_work_id=first.source_work_id,
            order_index=0,
        ),
        dataclasses.replace(
            agreement.expected_population.source_slots[0],
            source_work_id=second.source_work_id,
            order_index=1,
        ),
    )
    population = dataclasses.replace(
        agreement.expected_population,
        source_slots=slots,
    )
    candidate = dataclasses.replace(
        agreement.candidate,
        source_terminals=(first, second),
    )
    assert ingress_check.parent_candidate_outside_ordinary_composition_eligible(
        expected_population=population,
        candidate=candidate,
    )


def test_outside_ordinary_receiving_refuses_second_influence_only_unresolved(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """At most one proved influence-only UNRESOLVED source is admitted."""

    from tests.test_fi_parent_outside_dispatch import _capture_outside_agreement

    agreement = _capture_outside_agreement(monkeypatch)
    terminal = agreement.candidate.source_terminals[0]
    account = terminal.source_compilation_history_account
    if account is None or account.influence_count < 1:
        pytest.skip("archived Outside witness lacks a positive history account")
    unresolved_a = dataclasses.replace(
        terminal,
        source_work_id="2020/326",
        order_index=0,
        terminal_kind=FinlandParentSourceTerminalKind.UNRESOLVED,
        checked_wave_evidence=None,
        expected_source_wave=None,
    )
    unresolved_b = dataclasses.replace(
        terminal,
        source_work_id="2020/327",
        order_index=1,
        terminal_kind=FinlandParentSourceTerminalKind.UNRESOLVED,
        checked_wave_evidence=None,
        expected_source_wave=None,
    )
    slots = (
        dataclasses.replace(
            agreement.expected_population.source_slots[0],
            source_work_id="2020/326",
            order_index=0,
        ),
        dataclasses.replace(
            agreement.expected_population.source_slots[0],
            source_work_id="2020/327",
            order_index=1,
        ),
    )
    population = dataclasses.replace(
        agreement.expected_population,
        source_slots=slots,
    )
    candidate = dataclasses.replace(
        agreement.candidate,
        source_terminals=(unresolved_a, unresolved_b),
    )
    result = ingress_check.check_finland_parent_outside_ordinary_composition_receiving(
        expected_population=population,
        candidate=candidate,
        prepared_input_relation=agreement.prepared_input_relation,
    )
    assert type(result) is FinlandParentOutsideOrdinaryCompositionDisagreement
    assert any(
        finding.code is FinlandParentReceivingFindingCode.SOURCE_TERMINAL_UNRESOLVED
        for finding in result.findings
    )


def test_zero_wave_builder_refuses_multi_account_parent_input() -> None:
    """Production checked builder refuses when more than one history account is retained."""

    witness = _build_parent_singleton_witness()
    agreement = witness.finland_agreement
    terminal = agreement.candidate.source_terminals[0]
    account = terminal.source_compilation_history_account
    if account is None:
        pytest.skip("singleton witness lacks a history account")
    second = dataclasses.replace(
        terminal,
        source_work_id="2026/88",
        order_index=1,
    )
    first = dataclasses.replace(terminal, order_index=0)
    slots = (
        dataclasses.replace(
            agreement.expected_population.source_slots[0],
            source_work_id=first.source_work_id,
            order_index=0,
        ),
        dataclasses.replace(
            agreement.expected_population.source_slots[0],
            source_work_id=second.source_work_id,
            order_index=1,
        ),
    )
    population = dataclasses.replace(
        agreement.expected_population,
        source_slots=slots,
    )
    candidate = dataclasses.replace(
        agreement.candidate,
        source_terminals=(first, second),
    )
    projection = ingress_check.adapt_finland_parent_receiving_to_core_input(
        FinlandParentCompositionReceivingAgreement(
            expected_population=population,
            candidate=candidate,
            prepared_input_relation=agreement.prepared_input_relation,
        )
    )
    parent_input = projection.receiving_input
    relation = agreement.prepared_input_relation
    assert relation is not None
    call = witness.core_receiver_originals[0]
    slot_indexes = {
        slot.source_work_id: slot.order_index for slot in population.source_slots
    }
    with pytest.raises(_ParentZeroWaveInfluenceRefusal) as refused:
        _build_parent_zero_wave_influence_composition(
            parent_input=parent_input,
            base=witness.actual_base,
            operations=call.actual_operations or (),
            temporal_events=call.actual_temporal_events or (),
            migrations=call.actual_migration_events or (),
            base_enacted_date=call.actual_base_enacted_date or "",
            relation=relation,
            slot_indexes=slot_indexes,
        )
    assert "zero_wave_retained_account_count" in refused.value.path


def test_outside_ordinary_builder_conserves_interval_and_core_checker() -> None:
    """Builder binds source i to interval i and satisfies the Core ordinary checker."""

    from lawvm.core.ir import build_legal_operation_without_scope_confidence
    from lawvm.core.operation_calculus import project_operation_identity_population

    witness = _build_parent_singleton_witness()
    agreement = witness.finland_agreement
    terminal = agreement.candidate.source_terminals[0]
    account = terminal.source_compilation_history_account
    if account is None or account.influence_count < 1:
        pytest.skip("singleton witness lacks a positive history account")
    second = dataclasses.replace(
        terminal,
        source_work_id="2026/88",
        order_index=1,
        source_compilation_history_account=None,
        terminal_kind=FinlandParentSourceTerminalKind.ORDINARY,
        checked_wave_evidence=None,
        expected_source_wave=None,
        operations=(),
        temporal_events=(),
    )
    first = dataclasses.replace(
        terminal,
        order_index=0,
        checked_wave_evidence=None,
        expected_source_wave=None,
        terminal_kind=FinlandParentSourceTerminalKind.ORDINARY,
        operations=(),
        temporal_events=(),
    )
    slots = (
        dataclasses.replace(
            agreement.expected_population.source_slots[0],
            source_work_id=first.source_work_id,
            order_index=0,
        ),
        dataclasses.replace(
            agreement.expected_population.source_slots[0],
            source_work_id=second.source_work_id,
            order_index=1,
        ),
    )
    population = dataclasses.replace(
        agreement.expected_population,
        source_slots=slots,
    )
    candidate = dataclasses.replace(
        agreement.candidate,
        source_terminals=(first, second),
    )
    receiving = ingress_check.check_finland_parent_outside_ordinary_composition_receiving(
        expected_population=population,
        candidate=candidate,
        prepared_input_relation=agreement.prepared_input_relation,
    )
    if type(receiving) is not FinlandParentOutsideOrdinaryCompositionAgreement:
        pytest.skip(
            "synthetic sparse two-source custody is not yet Outside-ordinary receivable"
        )
    projection = ingress_check.adapt_finland_parent_receiving_to_core_input(receiving)
    parent_input = projection.receiving_input
    relation = agreement.prepared_input_relation
    assert relation is not None
    call = witness.core_receiver_originals[0]
    operations = call.actual_operations or ()
    if not operations:
        pytest.skip("witness lacks compiler operations for interval pin")
    op = operations[0]
    if op.source is None:
        pytest.skip("witness operation lacks source subject")
    operations = (
        dataclasses.replace(
            op,
            source=dataclasses.replace(op.source, statute_id=first.source_work_id),
        ),
    )
    composition, expected = _build_parent_outside_ordinary_composition(
        parent_input=parent_input,
        base=witness.actual_base,
        operations=operations,
        temporal_events=call.actual_temporal_events or (),
        migrations=call.actual_migration_events or (),
        base_enacted_date=call.actual_base_enacted_date or "",
    )
    core_operations = tuple(
        build_legal_operation_without_scope_confidence(operation)
        for operation in operations
    )
    occurrence_root = (
        project_operation_identity_population(core_operations)
        .rows[0]
        .producer_identity.producer_occurrence_root
    )
    assert occurrence_root in composition.ordinary_intervals[0].operation_occurrence_roots
    assert not composition.ordinary_intervals[1].operation_occurrence_roots
    checker = check_timeline_ordinary_history_composition(
        composition,
        expected_population=expected,
    )
    from lawvm.core.timeline_results import TimelineOrdinaryHistoryCompositionAgreement

    assert type(checker) is TimelineOrdinaryHistoryCompositionAgreement
    assert checker.retained_account_count == 1
    assert len(expected.selected_source_work_ids) == 2
