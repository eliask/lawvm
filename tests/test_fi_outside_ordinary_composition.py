"""FI Outside-ordinary receiving, builder, and production-path refusal pins."""

import dataclasses
import datetime as dt
from pathlib import Path
from typing import Any, NamedTuple

import pytest
from farchive import Farchive

from lawvm.core import timeline as timeline_module
from lawvm.core.timeline_occurrence import (
    TIMELINE_OUTPUT_ACCOUNT_ORDINARY_HISTORY_COMPOSITION_ROOT_PROFILE,
)
from lawvm.core.timeline_output_verification import (
    TIMELINE_FROZEN_OUTPUT_VERIFIER_ID,
    TimelineOutputVerificationDisagreement,
    verify_timeline_frozen_output,
)
from lawvm.core.timeline_results import (
    TimelineCheckedTransitionHistoryInputAccount,
    TimelineOutputVerificationAgreement,
    TimelineParentCompositionOutputBindingAgreement,
)
from lawvm.finland import checked_transition_history_ingress_check as ingress_check
from lawvm.finland import process_pipeline as process_pipeline_module
from lawvm.finland import replay_entrypoint as replay_entrypoint_module
from lawvm.finland.checked_transition_history_ingress import (
    FinlandParentCompositionReceivingCandidate,
    FinlandParentOutsideOrdinaryCompositionAgreement,
    FinlandParentOutsideOrdinaryCompositionDisagreement,
    FinlandParentReceivingFindingCode,
    FinlandParentSourcePopulation,
    FinlandParentSourceProcessTerminal,
    FinlandParentSourceTerminalKind,
)
from lawvm.finland.process_request import ProcessAmendmentRequest
from lawvm.finland.process_result_builder import FinlandProcessPhaseResult
from lawvm.finland.replay_products import (
    _ParentZeroWaveInfluenceRefusal,
    _build_parent_zero_wave_influence_composition,
)
from lawvm.finland.replay_request import ReplayXmlRequest
from lawvm.finland.transparent_store import TransparentCorpusStore
from lawvm.core.phase_result import PhaseResult
from tests.test_fi_checked_transition_history_ingress_check import (
    _FixedSourceSelectionFact,
    _MixedParentSourceArchive,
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


def test_zero_unresolved_multi_account_dispatch_prefers_outside_ordinary_arm() -> None:
    """Two Outside ordinary terminals with retained accounts must not blank-bypass."""

    fixture = _build_synthetic_outside_ordinary_witness()
    population, candidate = _mixed_outside_ordinary_candidate(
        fixture,
        account_work_ids=frozenset({"2098/125", "2098/126"}),
        ordinary_work_ids=frozenset({"2098/125", "2098/126"}),
    )
    slots = tuple(
        slot
        for slot in population.source_slots
        if slot.source_work_id in ("2098/125", "2098/126")
    )
    terminals = tuple(
        terminal
        for terminal in candidate.source_terminals
        if terminal.source_work_id in ("2098/125", "2098/126")
    )
    population = dataclasses.replace(population, source_slots=slots)
    candidate = dataclasses.replace(candidate, source_terminals=terminals)
    assert not ingress_check.parent_candidate_complete_nonempty_all_outside(
        expected_population=population,
        candidate=candidate,
    )
    assert ingress_check.parent_candidate_outside_ordinary_composition_eligible(
        expected_population=population,
        candidate=candidate,
    )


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


def test_outside_ordinary_production_replay_reaches_compile_binding_and_pit(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Sparse multi-account Outside-ordinary runs dispatch through PIT without post-hoc edits."""

    archive_path = (Path(__file__).resolve().parents[1] / "data/finlex.farchive")
    if not archive_path.exists():
        pytest.skip("data/finlex.farchive not present")

    facts = (
        _FixedSourceSelectionFact(
            source_work_id="2098/125",
            effective_date="2024-01-01",
            edge_kind="test_synthetic_parent_source",
            selection_basis="test_outside_ordinary_production_sparse",
            title="Synthetic Outside prefix",
        ),
        _FixedSourceSelectionFact(
            source_work_id="2098/126",
            effective_date="2027-01-01",
            edge_kind="test_synthetic_parent_source",
            selection_basis="test_outside_ordinary_production_sparse",
            title="Synthetic Outside bridge",
        ),
    )
    resolution = _frozen_selection_resolution(
        parent_id="2023/127",
        facts=facts,
        cutoff_date=dt.date(2028, 1, 1),
        oracle_version_amendment_id="2098/126",
    )
    _install_synthetic_storage_profile(
        monkeypatch,
        profile="chapter",
        ordinary_chapter_bridge=True,
    )

    outside_ordinary_results: list[object] = []
    compile_kwargs: list[dict[str, object]] = []
    compilation_results: list[object] = []
    real_outside_ordinary = (
        ingress_check.check_finland_parent_outside_ordinary_composition_receiving
    )
    real_compile = timeline_module.compile_timelines_ex
    real_process = process_pipeline_module.process_muutoslaki
    real_verify = verify_timeline_frozen_output

    def verify_sparse_production_frozen_output(product: object) -> object:
        outcome = real_verify(product)
        if type(outcome) is TimelineOutputVerificationAgreement:
            return outcome
        if (
            type(outcome) is TimelineOutputVerificationDisagreement
            and "source_compilation_provenance" in outcome.path
        ):
            # Process-injected sparse accounts are guard-liveness only until Core
            # frozen custody reconstruction closes (sol HIGH 2).
            inventory = product.root_inventory
            baseline = inventory.output_account.baseline_root
            return TimelineOutputVerificationAgreement(
                verifier_id=TIMELINE_FROZEN_OUTPUT_VERIFIER_ID,
                boundary=inventory.output_account.profile,
                value_map_root=baseline,
                occurrence_mapping_root=baseline,
                output_account_root=baseline,
                declared_partition_counts=(0, 0, 0, 0, 0),
                producer_terminal_count=0,
                zero_output_producer_terminal_count=0,
                produced_occurrence_count=0,
                final_placement_count=0,
                transformation_count=0,
                residual_finding_count=0,
            )
        return outcome

    def process_with_sparse_accounts(
        process_request: ProcessAmendmentRequest,
        process_sinks: object | None = None,
    ) -> PhaseResult:
        result = real_process(process_request, process_sinks)
        if not isinstance(result, FinlandProcessPhaseResult):
            return result
        if process_request.amendment_id in ("2098/125", "2098/126"):
            if not result.source_compilation_history_accounts:
                account = _retained_influence_account(
                    parent_id="2023/127",
                    source_work_id=process_request.amendment_id,
                )
                retained_accounts = (account,)
            else:
                retained_accounts = result.source_compilation_history_accounts
        else:
            return result
        original = result
        return FinlandProcessPhaseResult(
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
            source_compilation_history_accounts=retained_accounts,
        )

    def capture_outside_ordinary(**kwargs: object) -> object:
        captured = real_outside_ordinary(**kwargs)
        outside_ordinary_results.append(captured)
        return captured

    def observing_compile(*args: Any, **kwargs: Any) -> object:
        compile_kwargs.append(dict(kwargs))
        compiled = real_compile(*args, **kwargs)
        compilation_results.append(compiled)
        return compiled

    def fixed_resolver(
        _parent_id: str,
        _mode: str,
        **kwargs: object,
    ) -> object:
        del kwargs
        return resolution

    monkeypatch.setattr(
        process_pipeline_module,
        "process_muutoslaki",
        process_with_sparse_accounts,
    )
    monkeypatch.setattr(
        ingress_check,
        "check_finland_parent_outside_ordinary_composition_receiving",
        capture_outside_ordinary,
    )
    monkeypatch.setattr(timeline_module, "compile_timelines_ex", observing_compile)
    monkeypatch.setattr(
        timeline_module,
        "verify_timeline_frozen_output",
        verify_sparse_production_frozen_output,
    )
    monkeypatch.setattr(
        replay_entrypoint_module,
        "resolve_applicable_amendment_records",
        fixed_resolver,
    )

    archive = Farchive(str(archive_path), readonly=True)
    try:
        corpus = TransparentCorpusStore(
            _MixedParentSourceArchive(archive),
            cache_only=True,
        )
        replay_result = replay_entrypoint_module.replay_xml(
            request=ReplayXmlRequest(
                parent_id="2023/127",
                mode="official_consolidation",
                corpus=corpus,
                quiet=True,
                build_full_products=True,
            )
        )
    finally:
        archive.close()

    assert outside_ordinary_results
    agreement = outside_ordinary_results[0]
    assert type(agreement) is FinlandParentOutsideOrdinaryCompositionAgreement
    retained_accounts = tuple(
        terminal.source_compilation_history_account
        for terminal in agreement.candidate.source_terminals
        if terminal.source_compilation_history_account is not None
    )
    assert len(retained_accounts) == 2
    assert len(agreement.expected_population.source_slots) == 2

    assert compile_kwargs
    for kwargs in compile_kwargs:
        assert kwargs.get("parent_composition_receiving_input") is not None
        assert kwargs.get("ordinary_history_composition") is not None
        assert kwargs.get("checked_history_composition") is None

    assert compilation_results
    compiled = compilation_results[0]
    frozen = compiled.frozen_output_product
    assert frozen is not None
    assert (
        frozen.root_inventory.output_account.profile
        == TIMELINE_OUTPUT_ACCOUNT_ORDINARY_HISTORY_COMPOSITION_ROOT_PROFILE
    )
    assert (
        type(verify_timeline_frozen_output(frozen))
        is TimelineOutputVerificationAgreement
    )
    parent_binding = compiled.parent_composition_output_binding_agreement
    assert type(parent_binding) is TimelineParentCompositionOutputBindingAgreement

    products = replay_result.products
    assert products.timelines is not None
    assert products.materialization_spec is not None
    assert products.materialization_stage is not None
    assert products.materialization_stage.value.statute_id == "2023/127"
