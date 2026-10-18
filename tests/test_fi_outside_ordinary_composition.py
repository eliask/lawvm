"""FI Outside-ordinary receiving, builder, and production-path refusal pins."""

import dataclasses
import datetime as dt
from typing import NamedTuple

import pytest

from lawvm.core.timeline_results import (
    TimelineCheckedTransitionHistoryInputAccount,
    check_timeline_ordinary_history_composition,
)
from lawvm.finland import checked_transition_history_ingress_check as ingress_check
from lawvm.finland.checked_transition_history_ingress import (
    FinlandParentCompositionReceivingCandidate,
    FinlandParentOutsideOrdinaryCompositionAgreement,
    FinlandParentOutsideOrdinaryCompositionDisagreement,
    FinlandParentReceivingFindingCode,
    FinlandParentSourcePopulation,
    FinlandParentSourceProcessTerminal,
    FinlandParentSourceTerminalKind,
)
from lawvm.finland.process_result_builder import FinlandProcessPhaseResult
from lawvm.finland.replay_products import (
    _ParentZeroWaveInfluenceRefusal,
    _build_parent_outside_ordinary_composition,
    _build_parent_zero_wave_influence_composition,
)
from tests.test_fi_checked_transition_history_ingress_check import (
    _FixedSourceSelectionFact,
    _ParentReceivingPositiveWitness,
    _composition_matrix_retained_influence_account,
    _frozen_selection_resolution,
    _install_synthetic_storage_profile,
    _run_parent_receiving_replay,
)


class _SyntheticOutsideOrdinaryWitness(NamedTuple):
    witness: _ParentReceivingPositiveWitness
    agreement: object


def _retained_influence_account(
    *,
    parent_id: str,
    source_work_id: str,
) -> TimelineCheckedTransitionHistoryInputAccount:
    return _composition_matrix_retained_influence_account(
        affected_work_id=parent_id,
        affecting_work_id=source_work_id,
    )


def _with_source_compilation_history_account(
    terminal: FinlandParentSourceProcessTerminal,
    account: TimelineCheckedTransitionHistoryInputAccount,
) -> FinlandParentSourceProcessTerminal:
    original = terminal.original_process_result
    if original is None:
        raise ValueError("synthetic Outside-ordinary terminal lacks original process body")
    refreshed = FinlandProcessPhaseResult(
        output=original.output,
        findings=original.finding_ledger,
        temporal_events=original.temporal_events,
        migration_events=original.migration_events,
        source_effects=original.source_effects,
        effect_relations=original.effect_relations,
        effect_lifecycle_events=original.effect_lifecycle_events,
        expected_source_waves=original.expected_source_waves,
        checked_transition_history_evidence=original.checked_transition_history_evidence,
        composition_process_evidence=original.composition_process_evidence,
        source_formula_construction_accounts=original.source_formula_construction_accounts,
        parser_operation_partition_results=original.parser_operation_partition_results,
        parent_source_slots=original.parent_source_slots,
        source_compilation_history_accounts=(account,),
    )
    return dataclasses.replace(
        terminal,
        source_compilation_history_account=account,
        original_process_result=refreshed,
    )


def _build_synthetic_outside_ordinary_witness() -> _SyntheticOutsideOrdinaryWitness:
    """Three-source synthetic parent replay with two Outside ordinary emitters."""

    replay_monkeypatch = pytest.MonkeyPatch()
    facts = (
        _FixedSourceSelectionFact(
            source_work_id="2098/125",
            effective_date="2024-01-01",
            edge_kind="test_synthetic_parent_source",
            selection_basis="test_outside_ordinary_synthetic_three_source",
            title="Synthetic Outside prefix",
        ),
        _FixedSourceSelectionFact(
            source_work_id="2098/126",
            effective_date="2027-01-01",
            edge_kind="test_synthetic_parent_source",
            selection_basis="test_outside_ordinary_synthetic_three_source",
            title="Synthetic Outside bridge",
        ),
        _FixedSourceSelectionFact(
            source_work_id="2100/19",
            effective_date="2101-01-01",
            edge_kind="test_synthetic_parent_source",
            selection_basis="test_outside_ordinary_synthetic_three_source",
            title="Synthetic empty-forward companion",
        ),
    )
    resolution = _frozen_selection_resolution(
        parent_id="2023/127",
        facts=facts,
        cutoff_date=dt.date(2102, 1, 1),
        oracle_version_amendment_id="2098/126",
    )
    try:
        _install_synthetic_storage_profile(
            replay_monkeypatch,
            profile="chapter",
            ordinary_chapter_bridge=True,
        )
        witness = _run_parent_receiving_replay(
            monkeypatcher=replay_monkeypatch,
            resolution=resolution,
            source_formula_routes=(),
            synthetic_archive=True,
            selection_basis="test_outside_ordinary_synthetic_three_source",
            expect_core_refusal=False,
        )
    finally:
        replay_monkeypatch.undo()
    if type(witness) is not _ParentReceivingPositiveWitness:
        raise AssertionError("synthetic Outside-ordinary witness did not reach Core agreement")
    return _SyntheticOutsideOrdinaryWitness(
        witness=witness,
        agreement=witness.finland_agreement,
    )


def _mixed_outside_ordinary_candidate(
    fixture: _SyntheticOutsideOrdinaryWitness,
    *,
    account_work_ids: frozenset[str],
    ordinary_work_ids: frozenset[str] | None = None,
) -> tuple[FinlandParentSourcePopulation, FinlandParentCompositionReceivingCandidate]:
    """Retain the three-source population so the arm is not all-Outside."""

    agreement = fixture.agreement
    parent_id = agreement.expected_population.parent_id
    population = agreement.expected_population
    ordinary_ids = ordinary_work_ids or frozenset({"2098/125", "2098/126"})
    terminals: list[FinlandParentSourceProcessTerminal] = []
    for slot, terminal in zip(
        population.source_slots,
        agreement.candidate.source_terminals,
        strict=True,
    ):
        if terminal.source_work_id in ordinary_ids:
            terminal = dataclasses.replace(
                terminal,
                terminal_kind=FinlandParentSourceTerminalKind.ORDINARY,
                checked_wave_evidence=None,
                expected_source_wave=None,
            )
        if terminal.source_work_id in account_work_ids:
            account = _retained_influence_account(
                parent_id=parent_id,
                source_work_id=slot.source_work_id,
            )
            terminal = _with_source_compilation_history_account(terminal, account)
        terminals.append(terminal)
    candidate = dataclasses.replace(
        agreement.candidate,
        source_terminals=tuple(terminals),
    )
    return population, candidate


def test_parent_candidate_eligible_with_sparse_retained_accounts() -> None:
    """At least two retained accounts suffice; other terminals need no account."""

    fixture = _build_synthetic_outside_ordinary_witness()
    population, candidate = _mixed_outside_ordinary_candidate(
        fixture,
        account_work_ids=frozenset({"2098/125", "2098/126"}),
    )
    assert ingress_check.parent_candidate_outside_ordinary_composition_eligible(
        expected_population=population,
        candidate=candidate,
    )


def test_outside_ordinary_receiving_refuses_second_influence_only_unresolved() -> None:
    """At most one proved influence-only UNRESOLVED source is admitted."""

    fixture = _build_synthetic_outside_ordinary_witness()
    agreement = fixture.agreement
    parent_id = agreement.expected_population.parent_id
    template = next(
        terminal
        for terminal in agreement.candidate.source_terminals
        if terminal.source_work_id == "2100/19"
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
    terminals: list[FinlandParentSourceProcessTerminal] = []
    for slot in slots:
        account = _retained_influence_account(
            parent_id=parent_id,
            source_work_id=slot.source_work_id,
        )
        terminal = dataclasses.replace(
            template,
            source_work_id=slot.source_work_id,
            order_index=slot.order_index,
            terminal_kind=FinlandParentSourceTerminalKind.UNRESOLVED,
            checked_wave_evidence=None,
            expected_source_wave=None,
            process_evidence=None,
            operations=(),
            mutation_events=(),
            write_audits=(),
            write_receipts=(),
            temporal_events=(),
            migration_events=(),
        )
        terminal = _with_source_compilation_history_account(terminal, account)
        terminals.append(terminal)
    candidate = dataclasses.replace(
        agreement.candidate,
        source_terminals=tuple(terminals),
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

    fixture = _build_synthetic_outside_ordinary_witness()
    population, candidate = _mixed_outside_ordinary_candidate(
        fixture,
        account_work_ids=frozenset({"2098/125", "2098/126"}),
    )
    receiving = ingress_check.check_finland_parent_outside_ordinary_composition_receiving(
        expected_population=population,
        candidate=candidate,
        prepared_input_relation=fixture.agreement.prepared_input_relation,
    )
    assert type(receiving) is FinlandParentOutsideOrdinaryCompositionAgreement
    projection = ingress_check.adapt_finland_parent_receiving_to_core_input(receiving)
    parent_input = projection.receiving_input
    relation = fixture.agreement.prepared_input_relation
    assert relation is not None
    call = fixture.witness.core_receiver_originals[0]
    slot_indexes = {
        slot.source_work_id: slot.order_index for slot in population.source_slots
    }
    with pytest.raises(_ParentZeroWaveInfluenceRefusal) as refused:
        _build_parent_zero_wave_influence_composition(
            parent_input=parent_input,
            base=fixture.witness.actual_base,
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
    from lawvm.core.timeline_results import TimelineOrdinaryHistoryCompositionAgreement

    fixture = _build_synthetic_outside_ordinary_witness()
    population, candidate = _mixed_outside_ordinary_candidate(
        fixture,
        account_work_ids=frozenset({"2098/125", "2098/126"}),
    )
    receiving = ingress_check.check_finland_parent_outside_ordinary_composition_receiving(
        expected_population=population,
        candidate=candidate,
        prepared_input_relation=fixture.agreement.prepared_input_relation,
    )
    assert type(receiving) is FinlandParentOutsideOrdinaryCompositionAgreement
    projection = ingress_check.adapt_finland_parent_receiving_to_core_input(receiving)
    parent_input = projection.receiving_input
    relation = fixture.agreement.prepared_input_relation
    assert relation is not None
    call = fixture.witness.core_receiver_originals[0]
    first_work_id = population.source_slots[0].source_work_id
    operations = call.actual_operations or ()
    assert operations, "synthetic witness must retain compiler operations"
    op = operations[0]
    assert op.source is not None
    operations = (
        dataclasses.replace(
            op,
            source=dataclasses.replace(op.source, statute_id=first_work_id),
        ),
    )
    composition, expected = _build_parent_outside_ordinary_composition(
        parent_input=parent_input,
        base=fixture.witness.actual_base,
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
    assert type(checker) is TimelineOrdinaryHistoryCompositionAgreement
    assert checker.retained_account_count == 3
    assert len(expected.selected_source_work_ids) == 3
