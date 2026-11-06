"""FI Outside-ordinary receiving, builder, and production-path refusal pins."""

import copy
import dataclasses
import datetime as dt
import inspect
import json
from typing import Any, Literal, NamedTuple

import pytest
from farchive import Farchive

from lawvm.corpus_store import resolve_farchive_path
from lawvm.core import timeline as timeline_module
from lawvm.core.ir import LegalOperation
from lawvm.core.timeline import (
    TimelineCheckedHistoryCompositionRefusal,
)
from lawvm.core.timeline_occurrence import (
    TIMELINE_OUTPUT_ACCOUNT_ORDINARY_HISTORY_COMPOSITION_ROOT_PROFILE,
    TIMELINE_OUTPUT_ACCOUNT_ZERO_WAVE_INFLUENCE_COMPOSITION_ROOT_PROFILE,
)
from lawvm.core.timeline_output_verification import (
    TimelineOrdinaryHistoryOutputBindingAgreement,
    TimelineOrdinaryHistoryOutputBindingDisagreement,
    bind_ordinary_history_composition_to_frozen_output,
    verify_timeline_frozen_output,
)
from lawvm.core.timeline_results import (
    TimelineCompilationResult,
    TimelineParentCompositionReceivingInput,
    TimelineRequiredEffectInfluenceAccount,
    TimelineParentCompositionRefusalCode,
    timeline_ordinary_history_original_custody_from_receiving,
    TimelineParentCompilerInputRelation,
    TimelineCheckedTransitionHistoryInputAccount,
    TimelineOutputVerificationAgreement,
    TimelineParentCompositionOutputBindingAgreement,
    OrdinaryCompositionCompileInput,
    VerifiedTimelineCompilation,
)
from lawvm.substrate.canonical_json import canonical_json_bytes
from lawvm.finland import checked_transition_history_ingress_check as ingress_check
from lawvm.finland.helpers import fi_label_norm
from lawvm.finland.ops import ScopeConfidence as FiScopeConfidence
from lawvm.finland.checked_transition_history_ingress_check import (
    FinlandParentCompositionReceivingAgreement,
    FinlandParentOutsideOrdinaryCompositionCheckResult,
)
from lawvm.finland import process_pipeline as process_pipeline_module
from lawvm.finland import replay_entrypoint as replay_entrypoint_module
from lawvm.finland.checked_transition_history_ingress import (
    FinlandParentCompositionReceivingCandidate,
    FinlandParentOutsideCompositionAgreement,
    FinlandParentOutsideCompositionDisagreement,
    FinlandParentOutsideOrdinaryCompositionAgreement,
    FinlandParentOutsideOrdinaryCompositionDisagreement,
    FinlandParentReceivingFindingCode,
    FinlandParentSourcePopulation,
    FinlandParentSourceProcessTerminal,
    FinlandParentSourceTerminalKind,
)
from lawvm.finland.parser_operation_partition_check import ParserOperationOutsideFamilyAgreement
from lawvm.finland.process_result_builder import FinlandProcessPhaseResult, ProcessResultBuilder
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
    agreement: FinlandParentCompositionReceivingAgreement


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


def _two_source_outside_ordinary_population(
    fixture: _SyntheticOutsideOrdinaryWitness,
) -> tuple[FinlandParentSourcePopulation, FinlandParentCompositionReceivingCandidate]:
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
    return (
        dataclasses.replace(population, source_slots=slots),
        dataclasses.replace(candidate, source_terminals=terminals),
    )


def test_exchanged_retained_accounts_refuse_all_outside_blank_bypass() -> None:
    """Exchanged positive accounts must not clear custody through the all-Outside arm."""

    fixture = _build_synthetic_outside_ordinary_witness()
    population, candidate = _two_source_outside_ordinary_population(fixture)
    left, right = candidate.source_terminals
    left_account = left.source_compilation_history_account
    right_account = right.source_compilation_history_account
    assert left_account is not None and right_account is not None
    exchanged = (
        _with_source_compilation_history_account(left, right_account),
        _with_source_compilation_history_account(right, left_account),
    )
    exchanged_candidate = dataclasses.replace(
        candidate,
        source_terminals=exchanged,
    )
    assert ingress_check._positive_retained_parent_history_account_count(
        expected_population=population,
        candidate=exchanged_candidate,
    ) == 0
    assert ingress_check._retained_positive_parent_history_account_count(
        expected_population=population,
        candidate=exchanged_candidate,
    ) == 2
    assert not ingress_check.parent_candidate_complete_nonempty_all_outside(
        expected_population=population,
        candidate=exchanged_candidate,
    )
    outside_result = ingress_check.check_finland_parent_outside_composition_receiving(
        expected_population=population,
        candidate=exchanged_candidate,
        prepared_input_relation=fixture.agreement.prepared_input_relation,
    )
    assert type(outside_result) is FinlandParentOutsideCompositionDisagreement
    assert any(
        finding.code is FinlandParentReceivingFindingCode.COMPOSITION_UNREPRESENTABLE
        for finding in outside_result.findings
    )
    assert any(
        finding.code is FinlandParentReceivingFindingCode.SOURCE_PROCESS_JOIN
        for finding in outside_result.findings
    )


def test_zero_unresolved_multi_account_dispatch_prefers_outside_ordinary_arm() -> None:
    """Two Outside ordinary terminals with retained accounts must not blank-bypass."""

    fixture = _build_synthetic_outside_ordinary_witness()
    population, candidate = _two_source_outside_ordinary_population(fixture)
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


class _ProductionRun(NamedTuple):
    replay_result: Any
    outside_ordinary_results: list[FinlandParentOutsideOrdinaryCompositionCheckResult]
    outside_results: list[object]
    compile_kwargs: list[dict[str, object]]
    compile_args: list[tuple[Any, ...]]
    compilation_results: list[TimelineCompilationResult | VerifiedTimelineCompilation]


def _production_facts(
    source_work_ids: tuple[str, ...],
    *,
    selection_basis: str,
) -> tuple[_FixedSourceSelectionFact, ...]:
    catalogue = {
        "2098/124": ("2024-01-01", "Synthetic no-output source"),
        "2098/125": ("2024-01-01", "Synthetic Outside prefix"),
        "2098/126": ("2027-01-01", "Synthetic Outside bridge"),
        "2100/19": ("2101-01-01", "Synthetic empty-forward companion"),
    }
    return tuple(
        _FixedSourceSelectionFact(
            source_work_id=work_id,
            effective_date=catalogue[work_id][0],
            edge_kind="test_synthetic_parent_source",
            selection_basis=selection_basis,
            title=catalogue[work_id][1],
        )
        for work_id in source_work_ids
    )


def _run_production_with_retained_accounts(
    monkeypatch: pytest.MonkeyPatch,
    *,
    selected_work_ids: tuple[str, ...],
    account_work_ids: frozenset[str],
    selection_basis: str,
    mode: Literal["official_consolidation", "legal_pit"] = "official_consolidation",
) -> _ProductionRun:
    """Drive real replay; accounts are retained inside the real process builder."""

    archive_path = resolve_farchive_path("finlex.farchive")[0]
    if not archive_path.exists():
        pytest.skip("data/finlex.farchive not present")

    resolution = _frozen_selection_resolution(
        parent_id="2023/127",
        facts=_production_facts(selected_work_ids, selection_basis=selection_basis),
        cutoff_date=dt.date(2102, 1, 1),
        oracle_version_amendment_id="2098/126",
    )
    _install_synthetic_storage_profile(
        monkeypatch,
        profile="chapter",
        ordinary_chapter_bridge=True,
    )

    outside_ordinary_results: list[FinlandParentOutsideOrdinaryCompositionCheckResult] = []
    outside_results: list[object] = []
    compile_kwargs: list[dict[str, object]] = []
    compile_args: list[tuple[Any, ...]] = []
    compilation_results: list[TimelineCompilationResult | VerifiedTimelineCompilation] = []
    real_outside_ordinary = (
        ingress_check.check_finland_parent_outside_ordinary_composition_receiving
    )
    real_outside = ingress_check.check_finland_parent_outside_composition_receiving
    real_compile = timeline_module.compile_timelines_ex
    real_verified_compile = timeline_module.compile_verified_parent_timelines
    real_build = ProcessResultBuilder.build

    def retaining_process_result_build(
        self: ProcessResultBuilder,
        output_state: object,
    ) -> PhaseResult:
        if (
            self.amendment_id in account_work_ids
            and not self.source_compilation_history_accounts
            and len(self.parser_operation_partition_results) == 1
            and type(self.parser_operation_partition_results[0])
            is ParserOperationOutsideFamilyAgreement
        ):
            account = _retained_influence_account(
                parent_id="2023/127",
                source_work_id=self.amendment_id,
            )
            process_pipeline_module._retain_source_compilation_history_account(
                result_builder=self,
                expected_account=account,
                proposed_account=account,
            )
        return real_build(self, output_state)

    def capture_outside_ordinary(
        *,
        expected_population: FinlandParentSourcePopulation,
        candidate: FinlandParentCompositionReceivingCandidate,
        prepared_input_relation: TimelineParentCompilerInputRelation | None = None,
    ) -> FinlandParentOutsideOrdinaryCompositionCheckResult:
        captured = real_outside_ordinary(
            expected_population=expected_population,
            candidate=candidate,
            prepared_input_relation=prepared_input_relation,
        )
        outside_ordinary_results.append(captured)
        return captured

    def capture_outside(**kwargs: Any) -> object:
        captured = real_outside(**kwargs)
        outside_results.append(captured)
        return captured

    def observing_compile(*args: Any, **kwargs: Any) -> TimelineCompilationResult:
        compile_kwargs.append(dict(kwargs))
        compile_args.append(args)
        compiled = real_compile(*args, **kwargs)
        compilation_results.append(compiled)
        return compiled

    def observing_verified_compile(*args: Any, **kwargs: Any) -> VerifiedTimelineCompilation:
        # Retain the legacy keyword projection for compatibility-entry attacks.
        # The returned value remains the actual required production result.
        mode = kwargs["history_input"]
        assert type(mode) is OrdinaryCompositionCompileInput
        compatibility_kwargs = {
            key: value for key, value in kwargs.items()
            if key not in {"history_input", "parent_receiving_input"}
        }
        compatibility_kwargs.update(
            parent_composition_receiving_input=kwargs["parent_receiving_input"],
            ordinary_history_composition=mode.relation.composition,
            ordinary_history_composition_expected_population=mode.relation.expected_population,
            ordinary_history_original_custody=mode.original_custody,
        )
        compile_kwargs.append(compatibility_kwargs)
        compile_args.append(args)
        compiled = real_verified_compile(*args, **kwargs)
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
        ingress_check,
        "check_finland_parent_outside_ordinary_composition_receiving",
        capture_outside_ordinary,
    )
    monkeypatch.setattr(
        ingress_check,
        "check_finland_parent_outside_composition_receiving",
        capture_outside,
    )
    monkeypatch.setattr(timeline_module, "compile_timelines_ex", observing_compile)
    monkeypatch.setattr(timeline_module, "compile_verified_parent_timelines", observing_verified_compile)
    monkeypatch.setattr(ProcessResultBuilder, "build", retaining_process_result_build)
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
                mode=mode,
                as_of="2102-01-01" if mode == "legal_pit" else "",
                corpus=corpus,
                quiet=True,
                build_full_products=True,
            )
        )
    finally:
        archive.close()
    return _ProductionRun(
        replay_result=replay_result,
        outside_ordinary_results=outside_ordinary_results,
        outside_results=outside_results,
        compile_kwargs=compile_kwargs,
        compile_args=compile_args,
        compilation_results=compilation_results,
    )


def test_outside_ordinary_production_replay_reaches_compile_binding_and_pit(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Dense relation: two selected sources, both retaining accounts."""

    selected = ("2098/125", "2098/126")
    run = _run_production_with_retained_accounts(
        monkeypatch,
        selected_work_ids=selected,
        account_work_ids=frozenset(selected),
        selection_basis="test_outside_ordinary_production_dense",
    )
    _assert_outside_ordinary_production_agreement(
        run,
        selected=selected,
        retained=frozenset(selected),
        sparse=False,
    )


def test_outside_ordinary_production_sparse_selected_exceeds_retained(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Three selected sources, two retained accounts, through real replay."""

    selected = ("2098/125", "2098/126", "2100/19")
    # 2100/19 retains its influence-only account from the real process; the
    # bridge source 2098/126 is a selected Outside ordinary source that
    # retains none.
    retained = frozenset({"2098/125", "2100/19"})
    run = _run_production_with_retained_accounts(
        monkeypatch,
        selected_work_ids=selected,
        account_work_ids=frozenset({"2098/125"}),
        selection_basis="test_outside_ordinary_production_sparse",
    )
    _assert_outside_ordinary_production_agreement(
        run,
        selected=selected,
        retained=retained,
        sparse=True,
    )


def _assert_outside_ordinary_production_agreement(
    run: _ProductionRun,
    *,
    selected: tuple[str, ...],
    retained: frozenset[str],
    sparse: bool,
) -> None:
    assert run.outside_results == []
    assert run.outside_ordinary_results
    agreement = run.outside_ordinary_results[0]
    assert type(agreement) is FinlandParentOutsideOrdinaryCompositionAgreement
    population = agreement.expected_population
    assert tuple(slot.source_work_id for slot in population.source_slots) == selected
    assert tuple(
        terminal.source_work_id for terminal in agreement.candidate.source_terminals
    ) == selected
    retained_terminals = tuple(
        terminal
        for terminal in agreement.candidate.source_terminals
        if terminal.source_compilation_history_account is not None
    )
    assert len(retained_terminals) == len(retained)
    retained_ids = tuple(
        terminal.source_work_id for terminal in retained_terminals
    )
    assert set(retained_ids) == retained
    assert len(retained_ids) == len(set(retained_ids))
    assert (len(selected) > len(retained)) is sparse
    for terminal in agreement.candidate.source_terminals:
        original = terminal.original_process_result
        assert original is not None
        if terminal.source_work_id not in retained:
            assert terminal.source_compilation_history_account is None
            assert original.source_compilation_history_accounts == ()
            continue
        assert terminal.source_compilation_history_account is not None
        assert original.source_compilation_history_accounts == (
            terminal.source_compilation_history_account,
        )

    assert run.compile_kwargs
    for kwargs in run.compile_kwargs:
        assert kwargs.get("parent_composition_receiving_input") is not None
        assert kwargs.get("ordinary_history_composition") is not None
        assert kwargs.get("checked_history_composition") is None

    assert run.compilation_results
    compiled = run.compilation_results[0]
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
    assert type(compiled) is TimelineCompilationResult
    parent_binding = compiled.parent_composition_output_binding_agreement
    assert type(parent_binding) is TimelineParentCompositionOutputBindingAgreement

    products = run.replay_result.products
    assert products.timelines is not None
    assert products.materialization_spec is not None
    assert products.materialization_stage is not None
    pit = products.materialization_stage.value
    assert pit.statute_id == "2023/127"
    assert pit.body.children


def test_one_valid_retained_account_dispatch_keeps_custody_off_all_outside(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """One retained account stays on its singleton profile, never all-Outside.

    The same two selected sources with zero retained accounts are the
    account-free control (see the archived Outside dispatch pins); here one
    valid positive account joins 2098/125 inside the real process builder.
    """

    selected = ("2098/125", "2098/126")
    run = _run_production_with_retained_accounts(
        monkeypatch,
        selected_work_ids=selected,
        account_work_ids=frozenset({"2098/125"}),
        selection_basis="test_outside_one_retained_account",
    )
    # Neither Outside receiver owns a population carrying a retained account.
    assert run.outside_results == []
    assert run.outside_ordinary_results == []
    assert run.compile_kwargs
    for kwargs in run.compile_kwargs:
        assert kwargs.get("parent_composition_receiving_input") is not None
        assert kwargs.get("checked_history_composition") is not None
        assert kwargs.get("ordinary_history_composition") is None
    compiled = run.compilation_results[0]
    frozen = compiled.frozen_output_product
    assert frozen is not None
    assert (
        frozen.root_inventory.output_account.profile
        == TIMELINE_OUTPUT_ACCOUNT_ZERO_WAVE_INFLUENCE_COMPOSITION_ROOT_PROFILE
    )
    assert (
        type(verify_timeline_frozen_output(frozen))
        is TimelineOutputVerificationAgreement
    )
    assert type(compiled) is TimelineCompilationResult
    composition = compiled.checked_history_composition
    assert composition is not None
    retained = composition.retained_unresolved_influence_account
    assert retained is not None
    assert retained.affecting_work_id == "2098/125"
    assert run.replay_result.products.timelines is not None


def test_single_valid_account_is_not_all_outside_eligible() -> None:
    """Predicate pin: any retained account refuses all-Outside clearing."""

    fixture = _build_synthetic_outside_ordinary_witness()
    population, candidate = _mixed_outside_ordinary_candidate(
        fixture,
        account_work_ids=frozenset({"2098/125"}),
    )
    two_sources = (
        slot
        for slot in population.source_slots
        if slot.source_work_id in ("2098/125", "2098/126")
    )
    population = dataclasses.replace(population, source_slots=tuple(two_sources))
    candidate = dataclasses.replace(
        candidate,
        source_terminals=tuple(
            terminal
            for terminal in candidate.source_terminals
            if terminal.source_work_id in ("2098/125", "2098/126")
        ),
    )
    assert ingress_check._retained_positive_parent_history_account_count(
        expected_population=population,
        candidate=candidate,
    ) == 1
    assert not ingress_check.parent_candidate_complete_nonempty_all_outside(
        expected_population=population,
        candidate=candidate,
    )
    assert not ingress_check.parent_candidate_outside_ordinary_composition_eligible(
        expected_population=population,
        candidate=candidate,
    )
    direct = ingress_check.check_finland_parent_outside_composition_receiving(
        expected_population=population,
        candidate=candidate,
        prepared_input_relation=fixture.agreement.prepared_input_relation,
    )
    assert type(direct) is FinlandParentOutsideCompositionDisagreement
    assert any(
        finding.code is FinlandParentReceivingFindingCode.COMPOSITION_UNREPRESENTABLE
        for finding in direct.findings
    )


def test_account_free_all_outside_dispatch_control_still_clears_inputs(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Control: the same selected sources with zero retained accounts stay all-Outside."""

    run = _run_production_with_retained_accounts(
        monkeypatch,
        selected_work_ids=("2098/125", "2098/126"),
        account_work_ids=frozenset(),
        selection_basis="test_outside_account_free_control",
    )
    assert len(run.outside_results) == 1
    assert type(run.outside_results[0]) is FinlandParentOutsideCompositionAgreement
    assert run.outside_ordinary_results == []
    assert run.compile_kwargs
    for kwargs in run.compile_kwargs:
        assert kwargs.get("parent_composition_receiving_input") is None
        assert kwargs.get("checked_history_composition") is None
        assert kwargs.get("ordinary_history_composition") is None


def _honest_ordinary_run(
    monkeypatch: pytest.MonkeyPatch,
    *,
    mode: Literal["official_consolidation", "legal_pit"] = "official_consolidation",
) -> tuple[_ProductionRun, dict[str, Any], tuple[Any, ...], TimelineParentCompositionReceivingInput]:
    selected = ("2098/125", "2098/126")
    run = _run_production_with_retained_accounts(
        monkeypatch,
        selected_work_ids=selected,
        account_work_ids=frozenset(selected),
        selection_basis="test_outside_ordinary_custody_adversary",
        mode=mode,
    )
    assert run.compile_kwargs and run.compilation_results
    kwargs = dict(run.compile_kwargs[0])
    separate = kwargs["parent_composition_receiving_input"]
    assert type(separate) is TimelineParentCompositionReceivingInput
    return run, kwargs, run.compile_args[0], separate


def _permit_synthetic_parent_query_setup(monkeypatch: pytest.MonkeyPatch) -> None:
    """The synthetic setup does not qualify the separate transparent family."""
    monkeypatch.setattr(
        "lawvm.finland.replay_product_assembly.refuse_protected_transparent_family_assembly",
        lambda evaluation: None,
    )


def _replace_first(rows: tuple[Any, ...], **changes: Any) -> tuple[Any, ...]:
    return (dataclasses.replace(rows[0], **changes), *rows[1:])


def _mutated_receiving_inputs(
    honest: TimelineParentCompositionReceivingInput,
) -> dict[str, TimelineParentCompositionReceivingInput]:
    """One coherent single-component mutation of each original custody part."""

    first, second = honest.source_terminals[0], honest.source_terminals[1]

    def with_first(**changes: Any) -> TimelineParentCompositionReceivingInput:
        return dataclasses.replace(
            honest,
            source_terminals=(dataclasses.replace(first, **changes), second),
        )

    operation = first.operations[0]
    event = first.temporal_events[0]
    assert first.process_before_apply_state is not None
    relation = honest.prepared_input_relation
    assert relation is not None
    finalization = honest.finalization
    return {
        "exact_op": with_first(
            operations=_replace_first(first.operations, op_id=operation.op_id + "-x"),
        ),
        "event": with_first(
            temporal_events=_replace_first(first.temporal_events, event_id=event.event_id + "-x"),
        ),
        "process_state_body": with_first(process_before_apply_state=second.input_state),
        "write_receipt": with_first(
            write_receipts=_replace_first(
                first.write_receipts, helper=first.write_receipts[0].helper + "-x"
            ),
        ),
        "write_audit": with_first(
            write_audits=_replace_first(
                first.write_audits, op_id=first.write_audits[0].op_id + "-x"
            ),
        ),
        "prepared_occurrence": dataclasses.replace(
            honest,
            prepared_input_relation=dataclasses.replace(
                relation,
                prepared_operations=_replace_first(
                    relation.prepared_operations,
                    op_id=relation.prepared_operations[0].op_id + "-x",
                ),
            ),
        ),
        "finalization_tuple": dataclasses.replace(
            honest,
            finalization=dataclasses.replace(
                finalization,
                operations_after=_replace_first(
                    finalization.operations_after,
                    op_id=finalization.operations_after[0].op_id + "-x",
                ),
            ),
        ),
    }


def test_outside_ordinary_production_custody_derives_from_separate_parent_input(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The frozen custody is the separate subject's, and parent binding agrees."""

    run, kwargs, _args, separate = _honest_ordinary_run(monkeypatch)
    composition = kwargs["ordinary_history_composition"]
    assert composition.parent_receiving_input is separate
    compiled = run.compilation_results[0]
    assert type(compiled) is TimelineCompilationResult
    assert type(compiled.parent_composition_output_binding_agreement) is (
        TimelineParentCompositionOutputBindingAgreement
    )
    custody = timeline_ordinary_history_original_custody_from_receiving(separate)
    product = compiled.frozen_output_product
    assert product is not None
    preimage = json.loads(product.output_account.canonical_preimage)
    frozen_custody = preimage["ordinary_history_composition"]["original_custody"]
    assert frozen_custody["custody_root"] == custody.custody_root
    assert frozen_custody["receiving_input_root"] == custody.receiving_input_root


@pytest.mark.parametrize(
    "component",
    (
        "exact_op",
        "event",
        "process_state_body",
        "write_receipt",
        "write_audit",
        "prepared_occurrence",
        "finalization_tuple",
    ),
)
def test_outside_ordinary_original_mutation_disagrees_with_fixed_custody(
    monkeypatch: pytest.MonkeyPatch,
    component: str,
) -> None:
    """A coherently rebuilt mutated original never matches the honest custody."""

    run, kwargs, args, separate = _honest_ordinary_run(monkeypatch)
    honest_custody = timeline_ordinary_history_original_custody_from_receiving(separate)
    mutated = _mutated_receiving_inputs(separate)[component]
    mutated_custody = timeline_ordinary_history_original_custody_from_receiving(mutated)
    # The custody commits to the mutated component itself.
    assert mutated_custody.custody_root != honest_custody.custody_root
    assert mutated_custody.receiving_input_root != honest_custody.receiving_input_root

    # Production path: the Core receiver refuses a coherently rebuilt mutated
    # original before any product exists.
    composition = dataclasses.replace(
        kwargs["ordinary_history_composition"], parent_receiving_input=mutated
    )
    adversary_kwargs: dict[str, Any] = {
        **kwargs,
        "parent_composition_receiving_input": mutated,
        "ordinary_history_composition": composition,
    }
    with pytest.raises(TimelineCheckedHistoryCompositionRefusal):
        timeline_module.compile_timelines_ex(*args, **adversary_kwargs)

    # Binder relation: the honest verified product never binds to the root of a
    # mutated original, so a candidate whose custody followed the mutation could
    # not satisfy the fixed honest expectation either.
    product = run.compilation_results[0].frozen_output_product
    assert product is not None
    preimage = json.loads(product.output_account.canonical_preimage)
    expectation = canonical_json_bytes(preimage["ordinary_history_composition"])
    honest_composition = kwargs["ordinary_history_composition"]
    verification = verify_timeline_frozen_output(product)
    assert type(verification) is TimelineOutputVerificationAgreement
    honest_bound = bind_ordinary_history_composition_to_frozen_output(
        composition_expectation=expectation,
        expected_composition_root=honest_composition.composition_root,
        expected_original_custody_root=honest_custody.custody_root,
        product=product,
        output_verification=verification,
    )
    assert type(honest_bound) is TimelineOrdinaryHistoryOutputBindingAgreement
    mutated_bound = bind_ordinary_history_composition_to_frozen_output(
        composition_expectation=expectation,
        expected_composition_root=honest_composition.composition_root,
        expected_original_custody_root=mutated_custody.custody_root,
        product=product,
        output_verification=verification,
    )
    assert type(mutated_bound) is TimelineOrdinaryHistoryOutputBindingDisagreement


def test_outside_ordinary_omitted_separate_parent_input_refuses(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The embedded subject alone never anchors custody."""

    _run, kwargs, args, _separate = _honest_ordinary_run(monkeypatch)
    omitted = {
        key: value
        for key, value in kwargs.items()
        if key != "parent_composition_receiving_input"
    }
    with pytest.raises(TimelineCheckedHistoryCompositionRefusal) as refused:
        timeline_module.compile_timelines_ex(*args, **omitted)
    disagreement = refused.value.evidence.disagreement
    assert disagreement.code is TimelineParentCompositionRefusalCode.ORDINARY_PROOF_ABSENT
    assert disagreement.path == "parent_composition_receiving_input"


def test_outside_ordinary_mutated_embedded_subject_with_honest_separate_input_refuses(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Embedded-subject mutation with the honest separate subject is refused."""

    _run, kwargs, args, separate = _honest_ordinary_run(monkeypatch)
    first = separate.source_terminals[0]
    mutated_embedded = dataclasses.replace(
        separate,
        source_terminals=(
            dataclasses.replace(
                first,
                operations=_replace_first(
                    first.operations, op_id=first.operations[0].op_id + "-x"
                ),
            ),
            separate.source_terminals[1],
        ),
    )
    composition = dataclasses.replace(
        kwargs["ordinary_history_composition"], parent_receiving_input=mutated_embedded
    )
    with pytest.raises(ValueError, match="exact parent receiving subject"):
        timeline_module.compile_timelines_ex(
            *args, **{**kwargs, "ordinary_history_composition": composition}
        )


def _rewrite_scope_carriers(
    value: Any, mapper: Any, memo: dict[int, Any] | None = None
) -> Any:
    """Coherently rebuild every repeated operation copy under ``mapper``.

    ``memo`` preserves object sharing so one rewrite pass keeps the exact-object
    joins (for example composition-embedded parent subject identity).
    """

    memo = {} if memo is None else memo
    if id(value) in memo:
        return memo[id(value)]
    result: Any = value
    if isinstance(value, LegalOperation):
        if value.scope_confidence is not None:
            result = dataclasses.replace(
                value, scope_confidence=mapper(value.scope_confidence)
            )
    elif dataclasses.is_dataclass(value) and not isinstance(value, type):
        changes: dict[str, Any] = {}
        for item in dataclasses.fields(value):
            if not item.init:
                continue
            current = getattr(value, item.name)
            rebuilt = _rewrite_scope_carriers(current, mapper, memo)
            if rebuilt is not current:
                changes[item.name] = rebuilt
        if changes:
            result = dataclasses.replace(value, **changes)
    elif type(value) in (tuple, list):
        rebuilt_items = [_rewrite_scope_carriers(item, mapper, memo) for item in value]
        if any(new is not old for new, old in zip(rebuilt_items, value, strict=True)):
            result = type(value)(rebuilt_items)
    memo[id(value)] = result
    return result


def _count_scope_carriers(value: Any, seen: set[int] | None = None) -> int:
    seen = set() if seen is None else seen
    if isinstance(value, LegalOperation):
        return 0 if value.scope_confidence is None else 1
    if dataclasses.is_dataclass(value) and not isinstance(value, type):
        if id(value) in seen:
            return 0
        seen.add(id(value))
        return sum(
            _count_scope_carriers(getattr(value, item.name), seen)
            for item in dataclasses.fields(value)
        )
    if type(value) in (tuple, list):
        return sum(_count_scope_carriers(item, seen) for item in value)
    return 0


def _swap_scope_tag(scope: FiScopeConfidence) -> FiScopeConfidence:
    assert type(scope) is FiScopeConfidence and scope.tag
    return FiScopeConfidence(
        tag=scope.tag + "-substituted",
        source=scope.source,
        confidence=scope.confidence,
        resolved_chapter=scope.resolved_chapter,
        fallback_reason=scope.fallback_reason,
    )


def test_outside_ordinary_scope_carrier_substitution_changes_every_custody_root(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Exact operation custody: one non-null scope value replaced by another."""

    _run, _kwargs, _args, separate = _honest_ordinary_run(monkeypatch)
    assert _count_scope_carriers(separate) > 1
    honest = timeline_ordinary_history_original_custody_from_receiving(separate)
    substituted = _rewrite_scope_carriers(separate, _swap_scope_tag)
    assert type(substituted) is TimelineParentCompositionReceivingInput
    assert substituted is not separate
    changed = timeline_ordinary_history_original_custody_from_receiving(substituted)
    assert changed.custody_root != honest.custody_root
    assert changed.receiving_input_root != honest.receiving_input_root
    assert tuple(slot.terminal_root for slot in changed.source_slots) != tuple(
        slot.terminal_root for slot in honest.source_slots
    )
    assert changed.population_root == honest.population_root


def test_outside_ordinary_scope_carrier_substitution_disagrees_with_fixed_original(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Coherent candidate rebuild across all copies never matches the original."""

    run, kwargs, args, separate = _honest_ordinary_run(monkeypatch)
    honest_custody = timeline_ordinary_history_original_custody_from_receiving(separate)
    honest_composition = kwargs["ordinary_history_composition"]
    honest_product = run.compilation_results[0].frozen_output_product
    assert honest_product is not None
    honest_preimage = json.loads(honest_product.output_account.canonical_preimage)
    fixed_expectation = canonical_json_bytes(honest_preimage["ordinary_history_composition"])

    memo: dict[int, Any] = {}
    mutated_args = tuple(_rewrite_scope_carriers(arg, _swap_scope_tag, memo) for arg in args)
    mutated_kwargs = {
        key: _rewrite_scope_carriers(value, _swap_scope_tag, memo)
        for key, value in kwargs.items()
    }
    mutated_separate = mutated_kwargs["parent_composition_receiving_input"]
    assert mutated_separate is not separate
    assert mutated_kwargs["ordinary_history_composition"].parent_receiving_input is (
        mutated_separate
    )
    mutated_custody = timeline_ordinary_history_original_custody_from_receiving(
        mutated_separate
    )
    assert mutated_custody.custody_root != honest_custody.custody_root

    mutated_result = timeline_module.compile_timelines_ex(*mutated_args, **mutated_kwargs)
    mutated_product = mutated_result.frozen_output_product
    assert mutated_product is not None
    mutated_preimage = json.loads(mutated_product.output_account.canonical_preimage)
    assert (
        mutated_preimage["ordinary_history_composition"]["original_custody"]["custody_root"]
        == mutated_custody.custody_root
    )
    verification = verify_timeline_frozen_output(mutated_product)
    assert type(verification) is TimelineOutputVerificationAgreement
    disagreement = bind_ordinary_history_composition_to_frozen_output(
        composition_expectation=fixed_expectation,
        expected_composition_root=honest_composition.composition_root,
        expected_original_custody_root=honest_custody.custody_root,
        product=mutated_product,
        output_verification=verification,
    )
    assert type(disagreement) is TimelineOrdinaryHistoryOutputBindingDisagreement


def _lower_entry_kwargs(kwargs: dict[str, Any]) -> dict[str, Any]:
    names = inspect.signature(timeline_module.compile_timelines).parameters
    return {key: value for key, value in kwargs.items() if key in names}


def test_outside_ordinary_lower_entry_refuses_foreign_custody_before_any_sink(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Direct ``compile_timelines``: honest separate parent, foreign custody."""

    _run, kwargs, args, separate = _honest_ordinary_run(monkeypatch)
    foreign_parent = _mutated_receiving_inputs(separate)["exact_op"]
    foreign_custody = timeline_ordinary_history_original_custody_from_receiving(foreign_parent)
    honest_custody = timeline_ordinary_history_original_custody_from_receiving(separate)
    assert foreign_custody != honest_custody

    lower_kwargs = _lower_entry_kwargs(kwargs)
    sink: list[Any] = []
    foreign_kwargs: dict[str, Any] = {
        **lower_kwargs,
        "ordinary_history_original_custody": foreign_custody,
        "issue_sink": sink,
    }
    with pytest.raises(ValueError, match="original custody differs"):
        timeline_module.compile_timelines(*args, **foreign_kwargs)
    assert sink == []


def test_outside_ordinary_lower_entry_requires_separate_parent_for_custody(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A bare caller-supplied custody has no anchor and is refused."""

    _run, kwargs, args, separate = _honest_ordinary_run(monkeypatch)
    custody = timeline_ordinary_history_original_custody_from_receiving(separate)
    lower_kwargs = _lower_entry_kwargs(kwargs)
    composition = dataclasses.replace(
        lower_kwargs["ordinary_history_composition"], parent_receiving_input=None
    )
    bare: dict[str, Any] = {
        **{
            key: value
            for key, value in lower_kwargs.items()
            if key != "parent_composition_receiving_input"
        },
        "ordinary_history_composition": composition,
        "ordinary_history_original_custody": custody,
    }
    with pytest.raises(ValueError, match="separate exact parent receiving input"):
        timeline_module.compile_timelines(*args, **bare)


def test_outside_ordinary_production_compile_keeps_per_source_influence_and_pit(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Real replay: the compiled product keeps influence and rechecks it at PIT."""

    _permit_synthetic_parent_query_setup(monkeypatch)
    run, _kwargs, args, separate = _honest_ordinary_run(monkeypatch, mode="legal_pit")
    compiled = run.compilation_results[0]
    assert type(compiled) is VerifiedTimelineCompilation
    assert type(compiled.history_input) is OrdinaryCompositionCompileInput
    assert compiled.required_effect_influence_account is not None
    assert compiled.required_effect_influence_account.influence_count >= 2
    result = timeline_module.materialize_verified_parent_pit_ex(compiled, separate, "2102-01-01", base=args[0], label_norm=fi_label_norm)
    assert result.statute.statute_id == "2023/127"


def test_outside_ordinary_pit_refuses_truncated_influence(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _permit_synthetic_parent_query_setup(monkeypatch)
    run, _kwargs, args, separate = _honest_ordinary_run(monkeypatch, mode="legal_pit")
    compiled = run.compilation_results[0]
    assert type(compiled) is VerifiedTimelineCompilation
    account = compiled.required_effect_influence_account
    assert account is not None and len(account.influences) > 1
    truncated = copy.copy(compiled)
    object.__setattr__(
        truncated, "required_effect_influence_account", TimelineRequiredEffectInfluenceAccount(
            affected_work_id=account.affected_work_id,
            influences=account.influences[:1],
        ),
    )
    with pytest.raises(ValueError, match="influence differs from its admitted history"):
        timeline_module.materialize_verified_parent_pit_ex(truncated, separate, "2102-01-01", base=args[0], label_norm=fi_label_norm)


def test_outside_ordinary_pit_refuses_absent_influence(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _permit_synthetic_parent_query_setup(monkeypatch)
    run, _kwargs, args, separate = _honest_ordinary_run(monkeypatch, mode="legal_pit")
    compiled = run.compilation_results[0]
    assert type(compiled) is VerifiedTimelineCompilation
    absent = copy.copy(compiled)
    object.__setattr__(absent, "required_effect_influence_account", None)
    with pytest.raises(TypeError, match="explicit influence account"):
        timeline_module.materialize_verified_parent_pit_ex(absent, separate, "2102-01-01", base=args[0], label_norm=fi_label_norm)
