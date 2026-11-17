"""Original-bound checked raw history; no protected outer/state qualification.

The setup uses one existing controlled checked-source fixture and an archived
base. Only its separate protected-family setup guard is disabled. Actual source
processing, parent custody, compile, required query and FI consumers run.
"""

import copy
import datetime as dt
from collections.abc import Callable
from dataclasses import dataclass, replace
from pathlib import Path
from types import MappingProxyType
from typing import Literal

import pytest
from farchive import Farchive

from lawvm.core import timeline, timeline_results
from lawvm.core.ir import IRStatute, CommittedContributionWriteOrigin
from lawvm.core.timeline_occurrence import CommittedContributionVersionProducer, TimelineProducedVersionOutputRole
from lawvm.core.timeline_results import (
    MaterializationResult, TimelineParentCompositionReceivingInput,
    TimelineParentCheckedCompositionRelation, VerifiedTimelineCompilation,
)
from lawvm.core.timeline_selection import TimelineRawQueryObservation, RawQueryLocusOutcome
from lawvm.finland import replay_entrypoint
from lawvm.finland.helpers import fi_label_norm
from lawvm.finland.replay_request import ReplayXmlRequest
from lawvm.finland.source_formula_carriage import FinlandSourceFormulaOccurrenceRequest
from lawvm.finland.statute import ReplayResult, FiReplayRunComponent, FiReplayComponentStatus
from lawvm.finland.transparent_store import TransparentCorpusStore
from lawvm.substrate.canonical_json import canonical_json_bytes
from lawvm.corpus_store import statute_url
from tests.test_fi_checked_transition_history_ingress_check import (
    _FixedSourceSelectionFact, _ReplayParentSourceFormulaRoute, _MixedParentSourceArchive,
    _frozen_selection_resolution, _install_synthetic_storage_profile,
    SYNTHETIC_DEPENDENT_SOURCE_BYTES, SYNTHETIC_UNCHANGED_SOURCE_BYTES, SYNTHETIC_TRANSITION_SOURCE_BYTES,
)
from tests.test_fi_outside_ordinary_composition import _permit_synthetic_parent_query_setup


@dataclass(frozen=True)
class _Query:
    base: IRStatute
    instant: str
    territory: str | None
    query_type: Literal["governing", "in_force"]
    label_norm: Callable[[str], str] | None
    expires_as_of: str
    presentation_context_root: str | None

    def receive(self, compiled: VerifiedTimelineCompilation, original: TimelineParentCompositionReceivingInput) -> MaterializationResult:
        return timeline.materialize_verified_parent_pit_ex(
            compiled, original, self.instant, base=self.base, territory=self.territory,
            query_type=self.query_type, label_norm=self.label_norm, expires_as_of=self.expires_as_of,
            presentation_context_root=self.presentation_context_root,
        )


@dataclass(frozen=True)
class _Run:
    result: ReplayResult
    compiled: VerifiedTimelineCompilation
    original: TimelineParentCompositionReceivingInput
    query: _Query
    materialization: MaterializationResult


def _run(monkeypatch: pytest.MonkeyPatch,
         change: Callable[[VerifiedTimelineCompilation], VerifiedTimelineCompilation] | None = None,
         *, control: Literal["single", "dependent", "benign", "zero", "mixed_insert"] = "single",
         permit_source_setup: bool = True,
         strip_materialization_issues: bool = False) -> _Run:
    archive_path = Path(__file__).resolve().parents[1] / "data" / "finlex.farchive"
    if not archive_path.exists():
        pytest.skip("archived base data/finlex.farchive missing")
    if permit_source_setup:
        _permit_synthetic_parent_query_setup(monkeypatch)
    _install_synthetic_storage_profile(monkeypatch, profile="direct")
    facts = (_FixedSourceSelectionFact(source_work_id="2099/17", effective_date="2100-01-01",
        edge_kind="test_synthetic_checked_source", selection_basis="test_controlled_checked_raw_parent", title="Controlled checked source"),)
    routes = [_ReplayParentSourceFormulaRoute(source_work_id="2099/17", request=FinlandSourceFormulaOccurrenceRequest.exact_whole_section_replace(
        affecting_work_id="2099/17", affected_work_id="2023/127", labels=("3", "4")))]
    overlay = dict(_MixedParentSourceArchive._ROUTE_SOURCE_BYTES)
    instant = "2100-01-01"
    if control in {"dependent", "benign", "mixed_insert"}:
        if control == "dependent":
            work, instant, source = "2101/17", "2102-01-01", SYNTHETIC_DEPENDENT_SOURCE_BYTES
        elif control == "benign":
            work, instant, source = "2100/18", "2101-01-01", SYNTHETIC_UNCHANGED_SOURCE_BYTES
        else:
            work, instant = "2101/19", "2102-01-01"
            source = SYNTHETIC_DEPENDENT_SOURCE_BYTES.replace(
                b"muutetaan asetuksen (127/2023) 3", "lisätään asetukseen (127/2023) uusi 7".encode()).replace(
                b'sec_3', b'sec_7').replace(b'<num>3 ', b'<num>7 ').replace(
                b"Synthetic later replacement of section 3.", b"Controlled ordinary insertion.")
        overlay[statute_url(work)] = source
        facts += (_FixedSourceSelectionFact(source_work_id=work, effective_date=instant,
            edge_kind="test_synthetic_checked_source", selection_basis="test_controlled_checked_raw_parent", title="Later controlled source"),)
        if control != "mixed_insert":
            routes.append(_ReplayParentSourceFormulaRoute(source_work_id=work, request=FinlandSourceFormulaOccurrenceRequest.exact_whole_section_replace(
                affecting_work_id=work, affected_work_id="2023/127", labels=("3",))))
    elif control == "zero":
        overlay[statute_url("2099/17")] = SYNTHETIC_TRANSITION_SOURCE_BYTES.replace(
            b"Synthetic replacement of section 3.", b"Synthetic checked storage section three.").replace(
            b"Synthetic replacement of section 4.", b"Synthetic checked storage section four.")
    monkeypatch.setattr(_MixedParentSourceArchive, "_ROUTE_SOURCE_BYTES", overlay)
    resolution = _frozen_selection_resolution(parent_id="2023/127", facts=facts, cutoff_date=dt.date.fromisoformat(instant), oracle_version_amendment_id="2026/87")
    monkeypatch.setattr(replay_entrypoint, "resolve_applicable_amendment_records", lambda *a, **k: resolution)
    captures = []
    receive = timeline.materialize_verified_parent_pit_ex

    def capture(compiled, original, instant, *, base, territory=None, query_type="governing",
                label_norm=None, expires_as_of="", presentation_context_root=None):
        query = _Query(base, instant, territory, query_type, label_norm, expires_as_of, presentation_context_root)
        candidate = compiled if change is None else change(compiled)
        result = receive(candidate, original, instant, base=base, territory=territory,
            query_type=query_type, label_norm=label_norm, expires_as_of=expires_as_of,
            presentation_context_root=presentation_context_root)
        if strip_materialization_issues:
            object.__setattr__(result, "issues", ())
        captures.append((candidate, original, query, result))
        return result

    monkeypatch.setattr(timeline, "materialize_verified_parent_pit_ex", capture)
    archive = Farchive(str(archive_path), readonly=True)
    try:
        corpus = TransparentCorpusStore(_MixedParentSourceArchive(archive), cache_only=True)
        result = replay_entrypoint.replay_xml(request=ReplayXmlRequest(
            parent_id="2023/127", mode="legal_pit", as_of=instant, corpus=corpus, quiet=True,
            build_full_products=True, _parent_source_formula_routes=tuple(routes),
        ))
    finally:
        archive.close()
    assert len(captures) == 1
    compiled, original, query, materialization = captures[0]
    return _Run(result, compiled, original, query, materialization)


def test_actual_checked_parent_default_consumes_required_finish_without_permissive_predecessor(monkeypatch):
    def forbidden(*args, **kwargs):
        pytest.fail("required checked parent reached its permissive result/map predecessor")

    monkeypatch.setattr(timeline, "compile_timelines_ex", forbidden)
    monkeypatch.setattr(timeline, "materialize_compiled_pit_ex", forbidden)
    defaults = timeline._compile_timelines_ex_captured.__kwdefaults__
    assert defaults is not None
    monkeypatch.setitem(defaults, "_compile", forbidden)
    run = _run(monkeypatch)
    assert type(run.compiled) is VerifiedTimelineCompilation
    assert type(run.compiled.history_input) is TimelineParentCheckedCompositionRelation
    assert run.compiled.parent_output_binding is not None
    assert run.compiled.parent_output_binding.parent_agreement.parent_receiving_input is run.original
    assert run.compiled.timelines is run.compiled.finish_bundle.timelines
    assert len(run.compiled.execution_account.original_operations) == 0
    assert len(run.compiled.execution_account.original_temporal_events) == 0
    contributions = [row for row in run.compiled.finish_bundle.produced_version_population.rows
                     if type(row.producer) is CommittedContributionVersionProducer]
    assert len(contributions) == 2
    assert sorted(row.final_version.operation_sequence for row in contributions) == [0, 1]
    for row in contributions:
        assert row.output_role is TimelineProducedVersionOutputRole.COMMITTED_CONTRIBUTION_PRIMARY
        assert row.final_version.source is None and row.final_version.enacted == ""
        assert type(row.final_version.replay_origin) is CommittedContributionWriteOrigin
    observation = run.result.products.materialized_timeline_population
    assert type(observation) is TimelineRawQueryObservation
    assert sum(row.outcome is RawQueryLocusOutcome.UNSUPPORTED for row in observation.loci) == 2
    assert observation.qualifies_legal_state is False
    assert run.result.run_account is not None
    component = next(row for row in run.result.run_account.component_accounts if row.component is FiReplayRunComponent.PIT_INPUT)
    assert component.status is FiReplayComponentStatus.PARTIAL


def _sequence(compiled: VerifiedTimelineCompilation, value: int | float | bool, layer="both") -> VerifiedTimelineCompilation:
    old = next(row.final_version for row in compiled.finish_bundle.produced_version_population.rows
               if type(row.producer) is CommittedContributionVersionProducer)
    changed = replace(old, operation_sequence=value)
    assert timeline._provision_version_root(old) == timeline._provision_version_root(changed)
    finish = copy.copy(compiled.finish_bundle)
    if layer != "serving":
        rows = []
        for row in finish.produced_version_population.rows:
            if row.final_version is old:
                row = copy.copy(row)
                object.__setattr__(row, "final_version", changed)
                object.__setattr__(row, "version", changed)
            rows.append(row)
        population = copy.copy(finish.produced_version_population)
        object.__setattr__(population, "rows", tuple(rows))
        object.__setattr__(finish, "produced_version_population", population)
    if layer != "final":
        object.__setattr__(finish, "timelines", MappingProxyType({
            address: replace(history, versions=tuple(changed if version is old or version == old else version for version in history.versions))
            for address, history in finish.timelines.items()}))
    parent = copy.copy(compiled.parent_output_binding)
    object.__setattr__(parent, "finish_bundle", finish)
    object.__setattr__(parent, "returned_timelines", finish.timelines)
    candidate = copy.copy(compiled)
    object.__setattr__(candidate, "finish_bundle", finish)
    object.__setattr__(candidate, "parent_output_binding", parent)
    return candidate


@pytest.mark.parametrize("value", [7, False, 0.0])
@pytest.mark.parametrize("layer", ["final", "serving", "both"])
def test_actual_original_contribution_sequence_cannot_hide_under_old_roots(monkeypatch, value, layer):
    with pytest.raises(timeline.VerifiedTimelineCompilationRefusal, match="selection.original_metadata.*contribution_sequence"):
        _run(monkeypatch, lambda compiled: _sequence(compiled, value, layer))


def test_original_contribution_guard_is_live_at_actual_materializer(monkeypatch):
    seen = []
    materialize = timeline._materialize_pit_ex_captured

    def consumer(timelines, *args, **kwargs):
        seen.extend(version.operation_sequence for history in timelines.values() for version in history.versions
                    if type(version.replay_origin) is CommittedContributionWriteOrigin)
        return materialize(timelines, *args, **kwargs)

    monkeypatch.setattr(timeline, "_materialize_pit_ex_captured", consumer)
    with monkeypatch.context() as enabled:
        with pytest.raises(timeline.VerifiedTimelineCompilationRefusal, match="contribution_sequence"):
            _run(enabled, lambda compiled: _sequence(compiled, 7))
    assert seen == []
    with monkeypatch.context() as disabled:
        disabled.setattr(timeline, "_check_original_timeline_final_metadata", lambda *a, **k: ())
        run = _run(disabled, lambda compiled: _sequence(compiled, 7))
    assert 7 in seen
    assert type(run.result.products.materialized_timeline_population) is TimelineRawQueryObservation
    assert run.result.products.materialized_timeline_population.qualifies_legal_state is False


def test_public_checked_projection_still_recomputes_its_owning_checker(monkeypatch):
    run = _run(monkeypatch)
    assert type(run.compiled.history_input) is TimelineParentCheckedCompositionRelation
    composition = run.compiled.history_input.composition
    expected = run.compiled.history_input.expected_population
    good = timeline_results.timeline_checked_history_composition_output_projection(composition, expected_population=expected)
    assert good["composition_root"] == composition.composition_root

    def forbidden(*args, **kwargs):
        raise RuntimeError("fresh standalone composition check")

    monkeypatch.setattr(timeline_results, "check_timeline_checked_history_composition", forbidden)
    with pytest.raises(RuntimeError, match="fresh standalone composition check"):
        timeline_results.timeline_checked_history_composition_output_projection(composition, expected_population=expected)


@pytest.mark.parametrize("instant", ["2099-12-31", "2100-01-01", "2100-01-02"])
def test_checked_finish_preserves_legacy_before_on_after_materialization(monkeypatch, instant):
    run = _run(monkeypatch)
    context = replace(run.query, instant=instant, presentation_context_root=None)
    current = context.receive(run.compiled, run.original)
    assert type(run.compiled.history_input) is TimelineParentCheckedCompositionRelation
    history = run.compiled.history_input
    prepared = run.original.prepared_input_relation
    assert prepared is not None
    legacy = timeline.compile_timelines_ex(run.query.base, [],
        parent_composition_receiving_input=run.original, checked_history_composition=history.composition,
        checked_history_composition_expected_population=history.expected_population,
        temporal_events=prepared.prepared_temporal_events, base_enacted_date=prepared.base_enacted_date,
        label_norm=fi_label_norm)
    assert legacy.frozen_output_product == run.compiled.frozen_output_product
    baseline = timeline.materialize_compiled_pit_ex(legacy, instant, base=run.query.base, label_norm=fi_label_norm)
    assert current.statute == baseline.statute
    assert canonical_json_bytes(current.account.to_jsonable_dict()) == canonical_json_bytes(baseline.account.to_jsonable_dict())
    assert current.to_wire_artifact() == baseline.to_wire_artifact()


@pytest.mark.parametrize("control", ["dependent", "benign", "zero"])
def test_multiple_waves_and_zero_output_checked_terminals_keep_original_denominator(monkeypatch, control):
    run = _run(monkeypatch, control=control)
    assert type(run.compiled.history_input) is TimelineParentCheckedCompositionRelation
    composition = run.compiled.history_input.composition
    assert len(composition.waves) == (1 if control == "zero" else 2)
    counts = [(wave.account.committed_version_terminal_count, wave.account.benign_no_write_terminal_count) for wave in composition.waves]
    assert counts == {"dependent": [(2, 0), (1, 0)], "benign": [(2, 0), (0, 1)], "zero": [(0, 2)]}[control]
    if control == "dependent":
        contributions = [row for row in run.compiled.finish_bundle.produced_version_population.rows if type(row.producer) is CommittedContributionVersionProducer]
        assert len(contributions) == 3
        assert len([row for row in contributions if row.address.path == (("section", "3"),)]) == 2
    if control == "zero":
        assert not any(type(row.producer) is CommittedContributionVersionProducer for row in run.compiled.finish_bundle.produced_version_population.rows)
        assert run.compiled.complete_history_input_account.contribution_count == 0
    assert type(run.result.products.materialized_timeline_population) is TimelineRawQueryObservation


@pytest.mark.parametrize("attack", ["foreign_original", "missing_wave", "missing_slot"])
def test_required_query_refuses_original_or_complete_wave_substitution(monkeypatch, attack):
    run = _run(monkeypatch, control="dependent")
    candidate = run.compiled
    original = run.original
    if attack == "foreign_original":
        original = replace(original, pre_process_revision=original.pre_process_revision + 1)
        with pytest.raises(timeline.VerifiedTimelineCompilationRefusal, match="parent_output_binding"):
            run.query.receive(candidate, original)
    else:
        assert type(candidate.history_input) is TimelineParentCheckedCompositionRelation
        history = copy.copy(candidate.history_input)
        if attack == "missing_slot":
            object.__delattr__(history, "composition")
        else:
            composition = copy.copy(history.composition)
            object.__setattr__(composition, "waves", composition.waves[:-1])
            object.__setattr__(history, "composition", composition)
        candidate = copy.copy(candidate)
        object.__setattr__(candidate, "history_input", history)
        if attack == "missing_slot":
            with pytest.raises(TypeError, match="checked parent history has missing composition fields"):
                run.query.receive(candidate, original)
        else:
            with pytest.raises(timeline.VerifiedTimelineCompilationRefusal, match="parent_receiving|history"):
                run.query.receive(candidate, original)


def test_required_parent_construction_does_not_bypass_protected_source_assembly(monkeypatch):
    from lawvm.finland.transparent_direct_section_family_assembly import TransparentDirectSectionFamilyAssemblyRefusal

    with pytest.raises(TransparentDirectSectionFamilyAssemblyRefusal, match="route_membership_undecidable"):
        _run(monkeypatch, permit_source_setup=False)


def test_mixed_source_member_emission_stays_raw_only_and_withholds_selected_state(monkeypatch):
    run = _run(monkeypatch, control="mixed_insert")
    observation = run.result.products.materialized_timeline_population
    assert type(observation) is TimelineRawQueryObservation
    assert observation.authorizes_mutation is False
    assert observation.qualifies_legal_state is False
    assert run.result.products.selected_legal_state is None
    assert run.result.products.selected_legal_state_occupancy is None


def test_mixed_source_issue_stripping_does_not_promote_raw_observation(monkeypatch):
    run = _run(
        monkeypatch,
        control="mixed_insert",
        strip_materialization_issues=True,
    )
    observation = run.result.products.materialized_timeline_population
    assert type(observation) is TimelineRawQueryObservation
    assert observation.qualifies_legal_state is False
    assert run.result.products.selected_legal_state is None
    assert run.result.products.selected_legal_state_occupancy is None


@pytest.mark.parametrize("attack", ["duplicate_wave", "foreign_work", "wrong_expectation"])
def test_carried_history_headers_cannot_replace_original_source_population(monkeypatch, attack):
    run = _run(monkeypatch, control="dependent")
    assert type(run.compiled.history_input) is TimelineParentCheckedCompositionRelation
    history = copy.copy(run.compiled.history_input)
    composition = copy.copy(history.composition)
    if attack == "duplicate_wave":
        object.__setattr__(composition, "waves", (composition.waves[0], composition.waves[0]))
    elif attack == "foreign_work":
        expected = copy.copy(history.expected_population)
        object.__setattr__(expected, "affected_work_id", "1990/1")
        object.__setattr__(composition, "expected_population", expected)
        object.__setattr__(history, "expected_population", expected)
    else:
        expected = copy.copy(history.expected_population)
        object.__setattr__(expected, "compiler_input_account_root", "sha256:" + "0" * 64)
        object.__setattr__(composition, "expected_population", expected)
        object.__setattr__(history, "expected_population", expected)
    object.__setattr__(history, "composition", composition)
    candidate = copy.copy(run.compiled)
    object.__setattr__(candidate, "history_input", history)
    if attack == "duplicate_wave":
        with pytest.raises(ValueError, match="duplicated history account"):
            run.query.receive(candidate, run.original)
    else:
        with pytest.raises(timeline.VerifiedTimelineCompilationRefusal, match="parent_receiving|history"):
            run.query.receive(candidate, run.original)


def test_checked_parent_rejection_has_no_permissive_fi_fallback(monkeypatch):
    from lawvm.core.timeline_results import TimelineParentCompositionDisagreement, TimelineParentCompositionRefusalCode, TimelineParentCompositionRefusalFinding

    real = timeline.check_timeline_parent_composition_receiving

    def reject(original, **kwargs):
        result = real(original, **kwargs)
        assert kwargs["actual_checked_history_composition"] is not None
        return TimelineParentCompositionDisagreement(
            code=TimelineParentCompositionRefusalCode.CHECKED_COMPOSITION, path="test.checked_original",
            detail="controlled independent original rejection", findings=(TimelineParentCompositionRefusalFinding(
                code=TimelineParentCompositionRefusalCode.CHECKED_COMPOSITION, path="test.checked_original",
                detail="controlled independent original rejection"),), parent_receiving_input=original)

    def forbidden(*args, **kwargs):
        pytest.fail("refused checked parent fell back to permissive compile/materialize")

    monkeypatch.setattr(timeline, "check_timeline_parent_composition_receiving", reject)
    monkeypatch.setattr(timeline, "compile_timelines_ex", forbidden)
    monkeypatch.setattr(timeline, "materialize_compiled_pit_ex", forbidden)
    with pytest.raises(timeline.TimelineCheckedHistoryCompositionRefusal, match="test.checked_original"):
        _run(monkeypatch)


def test_checked_original_receiving_projects_once_after_its_actual_owner(monkeypatch):
    counts = {}
    receive = timeline.materialize_verified_parent_pit_ex

    def query(*args, **kwargs):
        with monkeypatch.context() as local:
            for module, name in ((timeline, "check_timeline_parent_composition_receiving"),
                                 (timeline_results, "check_timeline_checked_history_composition"),
                                 (timeline, "_project_received_timeline_checked_history_composition"),
                                 (timeline, "derive_committed_contribution_version_producer"),
                                 (timeline, "derive_committed_contribution_candidate"),
                                 (timeline, "_materialize_pit_ex_captured")):
                real = getattr(module, name)

                def counted(*a, _real=real, _name=name, **k):
                    counts[_name] = counts.get(_name, 0) + 1
                    return _real(*a, **k)

                local.setattr(module, name, counted)
            return receive(*args, **kwargs)

    monkeypatch.setattr(timeline, "materialize_verified_parent_pit_ex", query)
    _run(monkeypatch)
    assert counts["check_timeline_parent_composition_receiving"] == 1
    assert counts["check_timeline_checked_history_composition"] == 1
    assert counts["_project_received_timeline_checked_history_composition"] == 1
    assert counts["derive_committed_contribution_version_producer"] == 2
    assert counts["derive_committed_contribution_candidate"] == 2
    assert counts["_materialize_pit_ex_captured"] == 1
