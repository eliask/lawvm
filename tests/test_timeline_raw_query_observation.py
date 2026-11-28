"""Total raw evidence, not completed legal-state or source-language proof.

Pure cases isolate the finite relation. Native consumer cases use the existing
controlled source/process fixture with an actual archived base and original
Core receiving; they do not establish checked source origin.
"""

import copy
import hashlib
from dataclasses import replace

import pytest

from lawvm.core import timeline, timeline_selection as selection
from lawvm.core.branch_authority import DEFAULT_ENACTED_CONTEXT
from lawvm.core.ir import IRNode, LegalAddress, ProvisionVersion
from lawvm.core.provenance import OperationSource
from lawvm.core.semantic_types import IRNodeKind
from lawvm.core.timeline_results import (
    TimelineInfluenceQuery, TimelineInfluenceQueryType, TimelineRequiredEffectInfluenceAccount,
)
from lawvm.finland.replay_products import historical_fi_timeline_population
from lawvm.finland.statute import FiReplayRunComponent, FiReplayComponentStatus
from lawvm.substrate.canonical_json import canonical_json_bytes
from tests.test_fi_outside_ordinary_composition import _honest_ordinary_run, _permit_synthetic_parent_query_setup


def fi_timeline_raw_query_observation(replay):
    """Read the exact same-invocation Core raw-query evidence a replay owns."""
    value = replay.products.materialized_timeline_population
    if type(value) is selection.TimelineRawQueryObservation:
        return value
    if type(value) is selection.TimelineRawQueryRejection:
        return value
    return None


def _root(value: str) -> str:
    return "sha256:" + hashlib.sha256(value.encode()).hexdigest()


def _version(*, text: str | None = "value", effective: str = "2020-01-01", **kwargs) -> ProvisionVersion:
    return ProvisionVersion(effective=effective,
        content=None if text is None else IRNode(kind=IRNodeKind.SECTION, label="1", text=text), **kwargs)


def _population(*loci: tuple[ProvisionVersion, ...], mode="governing", instant="2025-01-01", **request_kwargs):
    request = selection.TimelineRawQueryRequest(
        query=TimelineInfluenceQuery(affected_work_id="work", instant=instant,
            query_type=TimelineInfluenceQueryType(mode), requested_path=None),
        territory=request_kwargs.pop("territory", None), expires_as_of=request_kwargs.pop("expires_as_of", ""),
        compiler_branch=DEFAULT_ENACTED_CONTEXT, normalization_policy_id=None, **request_kwargs,
    )
    return selection._RawQueryPopulation(
        request=request, input_root=_root("input"), output_root=_root("output"),
        serving_root=_root("serving"), metadata_root=_root("metadata"),
        loci=tuple(selection._RawQueryLocus(address=LegalAddress(path=(("section", str(index + 1)),)),
            candidates=tuple(selection._RawQueryCandidate(
                output_occurrence_id=_root(f"{index}/{coordinate}"), version=version,
                state_key=canonical_json_bytes({"content": None if version.content is None else version.content.to_jsonable_dict(),
                                                "metadata": selection._raw_candidate_metadata(version)}),
                output_role="base_structural_seed" if version.source is None else "operation_primary", enrichment_chain_root=None,
            ) for coordinate, version in enumerate(versions))) for index, versions in enumerate(loci)),
        producer_terminals=(selection.TimelineRawProducerTerminal(producer_root=_root("producer"),
            terminal_root=_root("zero terminal"), output_count=0),),
        influences=TimelineRequiredEffectInfluenceAccount(affected_work_id="work", influences=()),
        normalization_labels=(), label_norm=None, transformation_count=0,
    )


@pytest.mark.parametrize(("versions", "outcome"), [
    ((), selection.RawQueryLocusOutcome.EMPTY),
    ((_version(effective="2030-01-01"),), selection.RawQueryLocusOutcome.NO_ELIGIBLE),
    ((_version(text=None),), selection.RawQueryLocusOutcome.ABSENCE),
    ((_version(),), selection.RawQueryLocusOutcome.CONTENT),
    ((_version(), _version()), selection.RawQueryLocusOutcome.EQUIVALENT),
    ((_version(), _version(text="different")), selection.RawQueryLocusOutcome.CONFLICT),
    ((_version(source=OperationSource(statute_id="a")), _version(source=OperationSource(statute_id="b"))), selection.RawQueryLocusOutcome.CONFLICT),
    ((_version(source=OperationSource(statute_id="a", raw_text="first")), _version(source=OperationSource(statute_id="a", raw_text="second"))), selection.RawQueryLocusOutcome.CONFLICT),
])
def test_complete_locus_outcomes_keep_absence_empty_multiplicity_and_full_source(versions, outcome):
    original = _population(versions)
    result = selection._propose_timeline_raw_query(original)
    assert result.loci[0].outcome is outcome
    assert result.candidate_count == len(versions)
    assert result.producer_terminals[0].output_count == 0
    assert selection._check_timeline_raw_query(original, result) == ()
    assert result.missing_complete_state_premises() == (
        "checked_base_origin", "legal_topology", "negative_occupancy", "snapshot_composition",
    )
    assert result.authorizes_mutation is result.qualifies_legal_state is False


@pytest.mark.parametrize("mode", ["governing", "in_force"])
def test_complete_temporal_and_source_local_sequence_frontier(mode):
    a, b = OperationSource(statute_id="a"), OperationSource(statute_id="b")
    original = _population((
        _version(effective="2030-01-01", enacted="2031-01-01"),
        _version(effective="2020-01-01", enacted="2026-01-01"),
        _version(source=a, operation_sequence=1),
        _version(source=a, operation_sequence=2),
        _version(source=b, operation_sequence=0),
        _version(expires="2025-01-01", variant_kind="temporary"),
    ), mode=mode)
    result = selection._propose_timeline_raw_query(original)
    decisions = result.loci[0].candidates
    assert decisions[0].exclusions == ((selection.RawQueryExclusion.FUTURE_EFFECTIVE,) if mode == "governing" else (
        selection.RawQueryExclusion.FUTURE_EFFECTIVE, selection.RawQueryExclusion.FUTURE_ENACTED))
    assert decisions[-1].exclusions == (selection.RawQueryExclusion.EXPIRED, selection.RawQueryExclusion.TEMPORARY_ENDPOINT)
    if mode == "in_force":
        assert decisions[2].frontier is selection.RawQueryFrontier.LOWER_RANK
        assert decisions[3].frontier is decisions[4].frontier is selection.RawQueryFrontier.FRONTIER
        # Even the excluded temporary candidate remains in the denominator,
        # so this complete subject honestly lies outside the first family.
        assert result.loci[0].outcome is selection.RawQueryLocusOutcome.UNSUPPORTED
        permanent = replace(original, loci=(replace(original.loci[0], candidates=original.loci[0].candidates[:-1]),))
        assert selection._propose_timeline_raw_query(permanent).loci[0].outcome is selection.RawQueryLocusOutcome.CONFLICT
    else:
        assert decisions[1].frontier is selection.RawQueryFrontier.FRONTIER
    assert selection._check_timeline_raw_query(original, result) == ()


def test_future_unsupported_and_simultaneous_exclusions_are_retained():
    original = _population((_version(), _version(effective="2030-01-01")))
    future = replace(original.loci[0].candidates[-1], enrichment_chain_root=_root("enrichment"))
    original = replace(original, loci=(replace(original.loci[0], candidates=(*original.loci[0].candidates[:-1], future)),))
    result = selection._propose_timeline_raw_query(original)
    assert result.loci[0].outcome is selection.RawQueryLocusOutcome.UNSUPPORTED
    assert result.loci[0].candidates[-1].exclusions == (selection.RawQueryExclusion.FUTURE_EFFECTIVE,)
    assert result.candidate_count == 2
    assert selection._check_timeline_raw_query(original, result) == ()


@pytest.mark.parametrize("attack", ["locus", "candidate", "duplicate", "nonwinner", "exclusion", "outcome", "producer", "subject", "root"])
def test_independent_checker_refuses_coherently_resealed_false_decisions(attack):
    original = _population((_version(), _version(effective="2022-01-01")), ())
    good = selection._propose_timeline_raw_query(original)
    locus = good.loci[0]
    if attack == "locus":
        bad = replace(good, loci=good.loci[:-1])
    elif attack == "candidate":
        bad = replace(good, loci=(replace(locus, candidates=locus.candidates[1:]), good.loci[1]))
    elif attack == "duplicate":
        bad = replace(good, loci=(replace(locus, candidates=(locus.candidates[0],) * 2), good.loci[1]))
    elif attack == "nonwinner":
        bad = replace(good, loci=(replace(locus, candidates=(replace(locus.candidates[0], frontier=selection.RawQueryFrontier.FRONTIER), locus.candidates[1])), good.loci[1]))
    elif attack == "exclusion":
        bad = replace(good, loci=(replace(locus, candidates=(replace(locus.candidates[0], exclusions=(selection.RawQueryExclusion.EXPIRED,)), locus.candidates[1])), good.loci[1]))
    elif attack == "outcome":
        bad = replace(good, loci=(replace(locus, outcome=selection.RawQueryLocusOutcome.ABSENCE), good.loci[1]))
    elif attack == "producer":
        bad = replace(good, producer_terminals=())
    elif attack == "subject":
        bad = replace(good, metadata_root=_root("foreign metadata"))
    else:
        bad = copy.copy(good)
        object.__setattr__(bad, "observation_root", _root("foreign root"))
    assert selection._check_timeline_raw_query(original, bad)


def test_checker_does_not_call_generator_selector_materializer_executor_or_ir_hash(monkeypatch):
    original = _population((_version(), _version(effective="2022-01-01")))
    result = selection._propose_timeline_raw_query(original)

    def forbidden(*args, **kwargs):
        pytest.fail("independent raw checker reached a disputed producer/executor/hash")

    for name in ("_propose_timeline_raw_query", "_latest_candidates", "_raw_temporal_exclusions", "_raw_frontier_outcome",
                 "_eligible_prevalidated", "_selection_conflicts", "irnode_content_hash", "select_active_version_ex"):
        monkeypatch.setattr(selection, name, forbidden)
    monkeypatch.setattr(timeline, "materialize_pit_ex", forbidden)
    monkeypatch.setattr(timeline, "_materialize_pit_ex_captured", forbidden)
    assert selection._check_timeline_raw_query(original, result) == ()


@pytest.mark.parametrize("dimension", ["territory", "horizon", "branch", "path", "transformations", "original_normalization"])
def test_original_query_family_is_not_inferred_from_final_normalized_map(dimension):
    original = _population((_version(),))
    if dimension == "territory":
        original = replace(original, request=replace(original.request, territory="north"))
    elif dimension == "horizon":
        original = replace(original, request=replace(original.request, expires_as_of="2026-01-01"))
    elif dimension == "branch":
        original = replace(original, request=replace(original.request, compiler_branch=replace(DEFAULT_ENACTED_CONTEXT, branch_id="other")))
    elif dimension == "path":
        original = replace(original, request=replace(original.request, query=replace(original.request.query, requested_path=(("section", "1"),))))
    elif dimension == "transformations":
        original = replace(original, transformation_count=1)
    else:
        # Final locus is already normalized to "1" and strip("1")=="1".
        # The original " 1 " nevertheless makes this family unsupported.
        original = replace(original, normalization_labels=(" 1 ",), label_norm=str.strip)
    good = selection._propose_timeline_raw_query(original)
    assert good.unsupported_reasons
    assert good.loci[0].outcome is selection.RawQueryLocusOutcome.UNSUPPORTED
    assert selection._check_timeline_raw_query(original, good) == ()
    bad = replace(good, unsupported_reasons=(), loci=(replace(good.loci[0], outcome=selection.RawQueryLocusOutcome.CONTENT),))
    assert "unsupported_subject" in selection._check_timeline_raw_query(original, bad)


@pytest.mark.parametrize("dimension", ["role", "enrichment", "scope", "branch", "negative", "snapshot"])
def test_independent_checker_reconstructs_unsupported_candidate_from_actual_operands(dimension):
    original = _population((_version(effective="2030-01-01"),))
    row = original.loci[0].candidates[0]
    if dimension == "role":
        row = replace(row, output_role="temporal_event_output")
    elif dimension == "enrichment":
        row = replace(row, enrichment_chain_root=_root("enrichment"))
    elif dimension == "scope":
        from lawvm.core.ir import ScopePredicate
        row = replace(row, version=replace(row.version, applicability=(ScopePredicate(dimension="territory", includes=frozenset({"north"})),)))
    elif dimension == "branch":
        row = replace(row, version=replace(row.version, source=OperationSource(statute_id="a", branch_id="foreign")))
    elif dimension == "negative":
        row = replace(row, version=replace(row.version, content=IRNode(kind=IRNodeKind.SECTION, label="1", attrs={
            "lawvm_materialize_as_absent_under_detached_horizon": True})))
    else:
        row = replace(row, version=replace(row.version, snapshot_ownership="node_only"))
    original = replace(original, loci=(replace(original.loci[0], candidates=(row,)),))
    result = selection._propose_timeline_raw_query(original)
    assert result.candidate_count == 1 and result.loci[0].outcome is selection.RawQueryLocusOutcome.UNSUPPORTED
    assert selection._check_timeline_raw_query(original, result) == ()
    bad = replace(result, loci=(replace(result.loci[0], outcome=selection.RawQueryLocusOutcome.NO_ELIGIBLE,
        candidates=(replace(result.loci[0].candidates[0], unsupported_reasons=()),)),))
    assert "unsupported_candidate" in selection._check_timeline_raw_query(original, bad)


@pytest.mark.parametrize("attack", ["enum", "missing_root", "count_bool"])
def test_transported_observation_graph_has_closed_species(attack):
    original = _population((_version(effective="2030-01-01"),))
    result = selection._propose_timeline_raw_query(original)
    bad = copy.copy(result)
    if attack == "enum":
        fake = str.__new__(selection.RawQueryExclusion, "future_effective")
        object.__setattr__(fake, "_value_", "foreign")
        row = copy.copy(result.loci[0].candidates[0])
        object.__setattr__(row, "exclusions", (fake,))
        locus = copy.copy(result.loci[0])
        object.__setattr__(locus, "candidates", (row,))
        object.__setattr__(bad, "loci", (locus,))
    elif attack == "missing_root":
        object.__delattr__(bad, "observation_root")
    else:
        terminal = copy.copy(result.producer_terminals[0])
        object.__setattr__(terminal, "output_count", False)
        object.__setattr__(bad, "producer_terminals", (terminal,))
    assert selection._check_timeline_raw_query(original, bad) == ("candidate_shape",)


def _pit_component(replay):
    assert replay.run_account is not None
    return next(row for row in replay.run_account.component_accounts if row.component is FiReplayRunComponent.PIT_INPUT)


def test_actual_modern_fi_consumer_uses_same_total_observation_without_old_population(monkeypatch):
    from lawvm.finland import replay_products
    from lawvm.substrate import timeline_selection_account

    _permit_synthetic_parent_query_setup(monkeypatch)

    def forbidden(*args, **kwargs):
        pytest.fail("default modern consumer reached the old population/selection predecessor")

    monkeypatch.setattr(replay_products, "_build_fi_materialized_timeline_population_projection", forbidden)
    monkeypatch.setattr(timeline_selection_account, "build_timeline_selection_account", forbidden)
    monkeypatch.setattr(timeline, "materialize_pit_ex", forbidden)
    run, *_ = _honest_ordinary_run(monkeypatch, mode="legal_pit")
    replay = run.replay_result
    result = fi_timeline_raw_query_observation(replay)
    assert type(result) is selection.TimelineRawQueryObservation
    assert result is replay.products.materialized_timeline_population
    assert result.locus_count() == 7 and result.candidate_count == 9
    assert len(result.producer_terminals) == 11
    assert sum(row.output_count == 0 for row in result.producer_terminals) == 2
    assert len(result.effects) == 2 and all(row.active for row in result.effects)
    assert _pit_component(replay).coverage.total == 7
    assert _pit_component(replay).status is FiReplayComponentStatus.AVAILABLE
    assert any(str(issue.kind) == "required_effect_influence_active" for issue in replay.products.materialization_issues)


@pytest.mark.parametrize("attack", ["outcome", "candidate", "effect", "producer", "unsupported"])
def test_actual_fi_false_proposal_is_rejected_and_disabled_checker_exposes_it(monkeypatch, attack):
    _permit_synthetic_parent_query_setup(monkeypatch)
    propose = selection._propose_timeline_raw_query

    def false_proposal(original):
        result = propose(original)
        if attack == "outcome":
            return replace(result, loci=(replace(result.loci[0], outcome=selection.RawQueryLocusOutcome.ABSENCE), *result.loci[1:]))
        if attack == "candidate":
            index = next(index for index, row in enumerate(result.loci) if len(row.candidates) > 1)
            row = result.loci[index]
            return replace(result, loci=(*result.loci[:index], replace(row, candidates=row.candidates[1:]), *result.loci[index + 1:]))
        if attack == "effect":
            return replace(result, effects=result.effects[:-1])
        if attack == "producer":
            return replace(result, producer_terminals=tuple(row for row in result.producer_terminals if row.output_count))
        return replace(result, unsupported_reasons=("territory",))

    monkeypatch.setattr(selection, "_propose_timeline_raw_query", false_proposal)
    run, *_ = _honest_ordinary_run(monkeypatch, mode="legal_pit")
    rejected = fi_timeline_raw_query_observation(run.replay_result)
    assert type(rejected) is selection.TimelineRawQueryRejection
    assert {"outcome": "locus_outcome", "candidate": "candidate_population", "effect": "influence_population_activation",
            "producer": "producer_population", "unsupported": "unsupported_subject"}[attack] in rejected.disagreements
    component = _pit_component(run.replay_result)
    assert component.status is FiReplayComponentStatus.PARTIAL
    assert component.coverage.total == component.coverage.violation == 7
    with monkeypatch.context() as disabled:
        disabled.setattr(selection, "_check_timeline_raw_query", lambda *args: ())
        forged, *_ = _honest_ordinary_run(disabled, mode="legal_pit")
        result = fi_timeline_raw_query_observation(forged.replay_result)
        assert type(result) is selection.TimelineRawQueryObservation
        if attack == "outcome":
            assert result.loci[0].outcome is selection.RawQueryLocusOutcome.ABSENCE
        elif attack == "candidate":
            assert result.candidate_count == 8
        elif attack == "effect":
            assert len(result.effects) == 1
        elif attack == "producer":
            assert len(result.producer_terminals) == 9
        else:
            assert result.unsupported_reasons == ("territory",)
        assert _pit_component(forged.replay_result).status is (
            FiReplayComponentStatus.PARTIAL if attack == "unsupported" else FiReplayComponentStatus.AVAILABLE)


@pytest.mark.parametrize("attack", ["none", "map", "source", "sequence", "spec", "query"])
def test_explicit_e1_view_rebinds_actual_original_operands_and_spec(monkeypatch, attack):
    _permit_synthetic_parent_query_setup(monkeypatch)
    run, *_ = _honest_ordinary_run(monkeypatch, mode="legal_pit")
    products = copy.copy(run.replay_result.products)
    assert products.timelines is not None and products.materialization_spec is not None
    observation = products.materialized_timeline_population
    assert type(observation) is selection.TimelineRawQueryObservation
    if attack == "map":
        products.timelines = {}
    elif attack in {"source", "sequence"}:
        products.timelines = dict(products.timelines)
        address, versions = next((address, item) for address, item in products.timelines.items() if item.versions)
        value = versions.versions[0]
        changed = replace(value, source=OperationSource(statute_id="foreign")) if attack == "source" else replace(value, operation_sequence=value.operation_sequence + 1)
        products.timelines[address] = replace(versions, versions=(changed, *versions.versions[1:]))
    elif attack == "spec":
        products.materialization_spec = replace(products.materialization_spec, lineage_reason="destination_occupancy_collision")
    elif attack == "query":
        products.materialization_spec = replace(products.materialization_spec, as_of="2101-01-01")
    view = historical_fi_timeline_population(products, work_id=observation.request.query.affected_work_id)
    if attack == "none":
        assert view is not None and view.available and len(view.timelines) == 7
        assert products.materialized_timeline_population is observation
    else:
        assert view is None


def test_actual_query_has_one_owner_proposal_check_and_materialization(monkeypatch):
    from inspect import signature
    from lawvm.core.timeline_results import MaterializationResult
    from lawvm.finland import replay_products

    _permit_synthetic_parent_query_setup(monkeypatch)
    assert "_raw_query_observation" not in signature(timeline.materialize_pit_ex).parameters
    query = timeline.materialize_verified_parent_pit_ex
    counts = {}
    result_scans = []

    def count_call(module, name, patch):
        real = getattr(module, name)

        def counted(*args, **kwargs):
            counts[name] = counts.get(name, 0) + 1
            return real(*args, **kwargs)

        patch.setattr(module, name, counted)

    def observed_query(*args, **kwargs):
        with monkeypatch.context() as local:
            for module, name in ((timeline, "_check_original_timeline_final_metadata"),
                                 (timeline, "_require_original_timeline_execution"),
                                 (timeline, "_materialize_pit_ex_captured"),
                                 (selection, "_propose_timeline_raw_query"),
                                 (selection, "_check_timeline_raw_query"),
                                 (replay_products, "_build_fi_materialized_timeline_population_projection")):
                count_call(module, name, local)
            post_init = MaterializationResult.__post_init__

            def capture_scans(value):
                result_scans.append({"issues": len(value.issues), "tombstones": len(value.tombstones),
                                     "ambiguous_addresses": len(value.ambiguous_addresses)})
                return post_init(value)

            local.setattr(MaterializationResult, "__post_init__", capture_scans)
            return query(*args, **kwargs)

    monkeypatch.setattr(timeline, "materialize_verified_parent_pit_ex", observed_query)
    _honest_ordinary_run(monkeypatch, mode="legal_pit")
    assert counts == {"_check_original_timeline_final_metadata": 1, "_require_original_timeline_execution": 1,
                      "_materialize_pit_ex_captured": 1, "_propose_timeline_raw_query": 1, "_check_timeline_raw_query": 1}
    # The qualified observation is data for the sole final construction.
    # No result/account replace or repeated growing-evidence scan remains.
    assert len(result_scans) == 1
    assert result_scans[0] == {"issues": 1, "tombstones": 0, "ambiguous_addresses": 0}


@pytest.mark.parametrize("attack", ["none", "instant", "work", "spec"])
def test_actual_same_subject_view_keeps_exact_query_and_context(monkeypatch, attack):
    from lawvm.finland.transition_graph_replay import fi_replay_subject_for_instant, FiRematerializationSubjectRefusal
    from lawvm.substrate.transition_graph_replay import ReplayBundle

    _permit_synthetic_parent_query_setup(monkeypatch)
    run, *_ = _honest_ordinary_run(monkeypatch, mode="legal_pit")
    replay = run.replay_result
    products = replay.products
    observation = products.materialized_timeline_population
    assert type(observation) is selection.TimelineRawQueryObservation
    instant = observation.request.query.instant
    bundle = ReplayBundle(statute_id=replay.id, engine_id=replay.id, title=replay.title,
        result=replay, lo_ops=[], timelines=products.timelines or {}, change_dates=[], commencement_date=None,
        replay_findings=[], failed_ops=[])
    if attack == "instant":
        instant = "2101-01-01"
    elif attack == "work":
        bundle = replace(bundle, engine_id="1990/1")
    elif attack == "spec":
        products.materialization_spec = replace(products.materialization_spec, lineage_reason="destination_occupancy_collision")
    if attack == "none":
        assert fi_replay_subject_for_instant(bundle, instant) is products
    else:
        with pytest.raises(FiRematerializationSubjectRefusal, match="different subject"):
            fi_replay_subject_for_instant(bundle, instant)
