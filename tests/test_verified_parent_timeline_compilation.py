"""Required parent history custody at the actual FI query consumer.

Parent source/process setup is synthetic, using the archived original base.
These tests qualify raw history custody, not a checked source origin or a
completed source-to-legal-value query.
"""

import copy
from dataclasses import fields, replace
from typing import Any

import pytest

from lawvm.core import timeline
from lawvm.core.timeline_occurrence import (
    OperationVersionProducer,
    TimelineProducedVersionOutputRole,
    TimelineVersionIndexAccount,
    assemble_timeline_version_index,
)
from lawvm.core.timeline_results import (
    OrdinaryCompositionCompileInput,
    TimelineCompleteHistoryInputAccount,
    TimelineCompilationResult,
    TimelineParentCheckedCompositionRelation,
    TimelineParentOrdinaryCompositionRelation,
    TimelineRequiredEffectInfluenceAccount,
    VerifiedTimelineCompilation,
)
from tests.test_fi_outside_ordinary_composition import (
    _honest_ordinary_run,
    _permit_synthetic_parent_query_setup,
)


def _swap_same_address_execution_deltas(
    compiled: VerifiedTimelineCompilation,
) -> TimelineVersionIndexAccount:
    account = compiled.execution_account
    first, second = account.operation_executions
    assert first.write_address == second.write_address
    swapped = replace(
        account,
        operation_executions=(
            replace(first, deltas=second.deltas),
            replace(second, deltas=first.deltas),
        ),
    )
    return assemble_timeline_version_index(
        swapped,
        versions_by_address=compiled.timelines,
        enrichment_joins=compiled.finish_bundle.join_populations.enrichment_joins,
    )


def test_fi_raw_parent_query_works_without_legacy_result_or_map_consumer(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _permit_synthetic_parent_query_setup(monkeypatch)

    def forbidden(*args: object, **kwargs: object) -> None:
        pytest.fail("raw parent history reached its retired legacy result/map route")

    defaults = timeline._compile_timelines_ex_captured.__kwdefaults__
    assert defaults is not None
    monkeypatch.setitem(defaults, "_result_type", forbidden)
    monkeypatch.setattr(timeline, "materialize_compiled_pit_ex", forbidden)
    monkeypatch.setattr(
        "lawvm.finland.replay_products._strip_expression_projection_from_timelines",
        forbidden,
    )
    observed: list[VerifiedTimelineCompilation] = []
    real_query = timeline.materialize_verified_parent_pit_ex

    def query(compiled: VerifiedTimelineCompilation, *args: Any, **kwargs: Any) -> Any:
        observed.append(compiled)
        return real_query(compiled, *args, **kwargs)

    monkeypatch.setattr(timeline, "materialize_verified_parent_pit_ex", query)
    run, _kwargs, _args, original = _honest_ordinary_run(monkeypatch, mode="legal_pit")
    assert len(observed) == 1
    compiled = observed[0]
    assert type(compiled) is VerifiedTimelineCompilation
    assert compiled is run.compilation_results[0]
    assert compiled.parent_output_binding is not None
    assert compiled.parent_output_binding.parent_agreement.parent_receiving_input is original
    assert compiled.parent_output_binding.returned_timelines is compiled.timelines
    assert [row.deltas[0].version.effective for row in compiled.execution_account.operation_executions] == ["2024-01-01", "2027-01-01"]
    assert compiled.required_effect_influence_account.influence_count >= 2
    assert compiled.absence_admission_context.input_account is compiled.input_account
    assert any(
        issue.kind == "required_effect_influence_active" for issue in run.replay_result.products.materialization_issues
    )


@pytest.mark.parametrize(
    "attack",
    (
        "empty_influence",
        "empty_index",
        "skipped_execution_index",
        "swapped_same_address_index",
        "swapped_index_and_unbound_primary_rows",
    ),
)
def test_fi_raw_parent_query_refuses_substituted_owned_fact(
    monkeypatch: pytest.MonkeyPatch,
    attack: str,
) -> None:
    _permit_synthetic_parent_query_setup(monkeypatch)
    real_query = timeline.materialize_verified_parent_pit_ex
    reached: list[str] = []

    def query(compiled: VerifiedTimelineCompilation, *args: Any, **kwargs: Any) -> Any:
        reached.append(attack)
        candidate = copy.copy(compiled)
        if attack == "empty_influence":
            object.__setattr__(
                candidate,
                "required_effect_influence_account",
                TimelineRequiredEffectInfluenceAccount(
                    affected_work_id=compiled.input_account.base_statute_id,
                    influences=(),
                ),
            )
        elif attack == "empty_index":
            empty_history = copy.copy(compiled.execution_account)
            object.__setattr__(empty_history, "operation_executions", ())
            object.__setattr__(empty_history, "event_executions", ())
            object.__setattr__(candidate, "execution_account", empty_history)
        elif attack in {"swapped_same_address_index", "swapped_index_and_unbound_primary_rows"}:
            swapped_index = _swap_same_address_execution_deltas(compiled)
            object.__setattr__(candidate, "execution_account", swapped_index.execution_account)
            if attack == "swapped_index_and_unbound_primary_rows":
                by_coordinate = {
                    item.execution.occurrence_ref.occurrence_coordinate: item.execution.deltas[0].version
                    for item in swapped_index.operation_items
                }
                rows = []
                for row in compiled.finish_bundle.produced_version_population.rows:
                    if (
                        type(row.producer) is OperationVersionProducer
                        and row.output_role is TimelineProducedVersionOutputRole.OPERATION_PRIMARY
                    ):
                        row = copy.copy(row)
                        producer = row.producer
                        assert type(producer) is OperationVersionProducer
                        coordinate = producer.input_occurrence_ref.occurrence_coordinate
                        object.__setattr__(row, "initial_version", by_coordinate[coordinate])
                    rows.append(row)
                population = copy.copy(compiled.finish_bundle.produced_version_population)
                object.__setattr__(population, "rows", tuple(rows))
                finish = copy.copy(compiled.finish_bundle)
                object.__setattr__(finish, "produced_version_population", population)
                object.__setattr__(candidate, "finish_bundle", finish)
                parent = copy.copy(compiled.parent_output_binding)
                assert parent is not None
                object.__setattr__(parent, "finish_bundle", finish)
                object.__setattr__(candidate, "parent_output_binding", parent)
        else:
            skipped = copy.copy(compiled.execution_account)
            object.__setattr__(skipped, "operation_executions", ())
            object.__setattr__(candidate, "execution_account", skipped)
        return real_query(candidate, *args, **kwargs)

    monkeypatch.setattr(timeline, "materialize_verified_parent_pit_ex", query)
    with pytest.raises(
        ValueError,
        match="influence differs|conserve|index dropped|own producer's primary value|typed produced output|original_metadata|original_origin|recorded content digest",
    ):
        _honest_ordinary_run(monkeypatch, mode="legal_pit")
    assert reached == [attack]


def test_fi_raw_parent_query_refuses_coherent_same_shaped_foreign_invocation(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _permit_synthetic_parent_query_setup(monkeypatch)
    real_query = timeline.materialize_verified_parent_pit_ex
    reached: list[bool] = []

    def query(compiled: VerifiedTimelineCompilation, original: Any, as_of: str, **kwargs: Any) -> Any:
        mode = compiled.history_input
        assert type(mode) is OrdinaryCompositionCompileInput
        foreign_original = replace(original)
        foreign_composition = replace(mode.relation.composition, parent_receiving_input=foreign_original)
        foreign_mode = OrdinaryCompositionCompileInput(
            relation=TimelineParentOrdinaryCompositionRelation(
                composition=foreign_composition,
                expected_population=foreign_composition.expected_population,
            ),
            original_custody=timeline.timeline_ordinary_history_original_custody_from_receiving(foreign_original),
        )
        prepared = original.prepared_input_relation
        assert prepared is not None
        foreign = timeline.compile_verified_parent_timelines(
            kwargs["base"],
            prepared.prepared_operations,
            parent_receiving_input=foreign_original,
            history_input=foreign_mode,
            base_date=prepared.base_date,
            base_enacted_date=prepared.base_enacted_date,
            label_norm=kwargs["label_norm"],
            label_normalization_policy_id=prepared.label_normalization_policy_id,
            temporal_events=prepared.prepared_temporal_events,
            migration_events=prepared.prepared_migrations,
            authority_context=prepared.authority_context,
            authorizations=prepared.authorizations,
        )
        assert foreign.frozen_output_product.root_inventory == compiled.frozen_output_product.root_inventory
        reached.append(True)
        return real_query(foreign, original, as_of, **kwargs)

    monkeypatch.setattr(timeline, "materialize_verified_parent_pit_ex", query)
    with pytest.raises(timeline.VerifiedTimelineCompilationRefusal, match="separately retained invocation"):
        _honest_ordinary_run(monkeypatch, mode="legal_pit")
    assert reached == [True]


def test_fi_raw_parent_receiver_guard_is_live(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Removing the receiver check lets the seeded empty influence reach PIT."""
    _permit_synthetic_parent_query_setup(monkeypatch)
    real_materializer = timeline._materialize_pit_ex_captured
    observed: list[int] = []

    def unchecked_query(compiled: VerifiedTimelineCompilation, original: Any, as_of: str, **kwargs: Any) -> Any:
        # Internal observation context is not an argument of the historical
        # compatibility materializer whose receiving guard is disabled here.
        kwargs.pop("presentation_context_root", None)
        empty = TimelineRequiredEffectInfluenceAccount(
            affected_work_id=compiled.input_account.base_statute_id,
            influences=(),
        )
        observed.append(empty.influence_count)
        return real_materializer(
            dict(compiled.timelines),
            as_of,
            **kwargs,
            admission_context=compiled.absence_admission_context,
            version_deltas=tuple(
                delta
                for row in (*compiled.execution_account.operation_executions, *compiled.execution_account.event_executions)
                for delta in row.deltas
            ),
            required_effect_influence_account=empty,
        )

    monkeypatch.setattr(timeline, "materialize_verified_parent_pit_ex", unchecked_query)
    run, _kwargs, _args, _original = _honest_ordinary_run(monkeypatch, mode="legal_pit")
    assert observed == [0]
    assert run.replay_result.products.materialization_stage is not None
    assert not any(
        issue.kind == "required_effect_influence_active" for issue in run.replay_result.products.materialization_issues
    )


def test_fi_raw_parent_primary_output_join_is_live(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Disabling original execution admission exposes the swapped returned versions."""
    _permit_synthetic_parent_query_setup(monkeypatch)
    real_query = timeline.materialize_verified_parent_pit_ex
    real_materializer = timeline._materialize_pit_ex_captured
    observed: list[list[str]] = []

    def materializer(*args: Any, **kwargs: Any) -> Any:
        observed.append([delta.version.effective for delta in kwargs["version_deltas"]])
        return real_materializer(*args, **kwargs)

    def query(compiled: VerifiedTimelineCompilation, *args: Any, **kwargs: Any) -> Any:
        candidate = copy.copy(compiled)
        object.__setattr__(
            candidate, "execution_account", _swap_same_address_execution_deltas(compiled).execution_account
        )
        return real_query(candidate, *args, **kwargs)

    monkeypatch.setattr(timeline, "_require_original_timeline_execution", lambda *args, **kwargs: None)
    monkeypatch.setattr(timeline, "_materialize_pit_ex_captured", materializer)
    monkeypatch.setattr(timeline, "materialize_verified_parent_pit_ex", query)
    _honest_ordinary_run(monkeypatch, mode="legal_pit")
    assert observed == [["2027-01-01", "2024-01-01"]]


def test_required_parent_entry_and_receiver_refuse_malformed_checked_history(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _permit_synthetic_parent_query_setup(monkeypatch)
    real_query = timeline.materialize_verified_parent_pit_ex
    real_compile = timeline.compile_verified_parent_timelines
    observed: list[bool] = []

    def query(compiled: VerifiedTimelineCompilation, original: Any, as_of: str, **kwargs: Any) -> Any:
        # Checked parent is an admitted arm now, but a bare nominal shell is
        # still a typed shape refusal, never an ordinary-history fallback.
        checked = object.__new__(TimelineParentCheckedCompositionRelation)
        with pytest.raises(TypeError, match="checked parent history has missing composition fields"):
            real_compile(
                kwargs["base"],
                [],
                parent_receiving_input=original,
                history_input=checked,  # type: ignore[arg-type]
            )
        candidate = copy.copy(compiled)
        object.__setattr__(candidate, "history_input", checked)
        with pytest.raises(TypeError, match="checked parent history has missing composition fields"):
            real_query(candidate, original, as_of, **kwargs)
        observed.append(True)
        return real_query(compiled, original, as_of, **kwargs)

    monkeypatch.setattr(timeline, "materialize_verified_parent_pit_ex", query)
    _honest_ordinary_run(monkeypatch, mode="legal_pit")
    assert observed == [True]


def test_adjusted_legacy_parent_keeps_its_compatibility_mapping(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _permit_synthetic_parent_query_setup(monkeypatch)
    run, _kwargs, _args, _original = _honest_ordinary_run(monkeypatch)
    compiled = run.compilation_results[0]
    assert type(compiled) is TimelineCompilationResult
    binding = compiled.parent_composition_output_binding_agreement
    assert binding is not None
    assert type(binding.returned_timelines) is dict
    assert dict(binding.returned_timelines) == dict(compiled.timelines)


def test_required_parent_uses_admitted_writer_with_captured_adapter_unavailable(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _permit_synthetic_parent_query_setup(monkeypatch)
    defaults = timeline._compile_timelines_ex_captured.__kwdefaults__
    assert defaults is not None

    def forbidden(*args: Any, **kwargs: Any) -> Any:
        raise RuntimeError("captured compatibility adapter unavailable")

    monkeypatch.setitem(defaults, "_compile", forbidden)
    real_writer = timeline._write_admitted_timelines
    observed: list[OrdinaryCompositionCompileInput] = []

    def writer(**kwargs: Any) -> Any:
        mode = kwargs["history_input"]
        assert type(mode) is OrdinaryCompositionCompileInput
        assert kwargs["rebuilt_complete_history_input_account"] is kwargs["complete_history_input_account"]
        assert kwargs["complete_history_input_account"].legacy_input_account is kwargs["input_account"]
        observed.append(mode)
        return real_writer(**kwargs)

    monkeypatch.setattr(timeline, "_write_admitted_timelines", writer)
    run, _kwargs, args, original = _honest_ordinary_run(monkeypatch, mode="legal_pit")
    assert len(observed) == 1
    assert observed[0].relation.composition.parent_receiving_input is original
    assert run.replay_result.products.materialization_stage is not None
    assert run.compilation_results[0].required_effect_influence_account is not None
    assert run.compilation_results[0].required_effect_influence_account.influence_count == 2
    # The poison is the actual captured dispatch and remains live for legacy
    # entries; patching only the global adapter name would not establish this.
    with pytest.raises(RuntimeError, match="captured compatibility adapter unavailable"):
        timeline.compile_timelines_ex(args[0], [])


@pytest.mark.parametrize("tied", (False, True))
def test_required_parent_matches_compatibility_frozen_history_and_query(
    monkeypatch: pytest.MonkeyPatch, tied: bool
) -> None:
    from tests import test_fi_checked_transition_history_ingress_check as fixtures

    _permit_synthetic_parent_query_setup(monkeypatch)
    if tied:
        monkeypatch.setattr(
            fixtures,
            "SYNTHETIC_PARENT_CHAPTER_BRIDGE_SOURCE_BYTES",
            fixtures.SYNTHETIC_PARENT_CHAPTER_BRIDGE_SOURCE_BYTES.replace(b"tammikuuta 2027", b"tammikuuta 2024"),
        )
    real_query = timeline.materialize_verified_parent_pit_ex
    queries: list[tuple[str, dict[str, Any]]] = []
    actual_results: list[Any] = []

    def query(compiled: VerifiedTimelineCompilation, original: Any, as_of: str, **kwargs: Any) -> Any:
        result = real_query(compiled, original, as_of, **kwargs)
        queries.append((as_of, kwargs))
        actual_results.append(result)
        return result

    monkeypatch.setattr(timeline, "materialize_verified_parent_pit_ex", query)
    run, kwargs, args, _original = _honest_ordinary_run(monkeypatch, mode="legal_pit")
    modern = run.compilation_results[0]
    legacy = timeline.compile_timelines_ex(*args, **kwargs)
    assert type(modern) is VerifiedTimelineCompilation
    assert type(legacy) is TimelineCompilationResult
    # These products contain all three complete canonical preimages and their
    # inventories, not merely matching selected roots or final text.
    assert modern.frozen_output_product == legacy.frozen_output_product
    assert modern.timelines == legacy.timelines
    assert modern.issues == legacy.issues
    assert modern.complete_history_input_account == legacy.complete_history_input_account
    assert modern.required_effect_influence_account == legacy.required_effect_influence_account
    assert legacy.version_index_account is not None
    assert modern.execution_account == legacy.version_index_account.execution_account
    assert len(modern.execution_account.event_executions) > 0
    assert all(not row.deltas for row in modern.execution_account.event_executions)
    assert [row.deltas[0].version.effective for row in modern.execution_account.operation_executions] == (
        ["2024-01-01", "2024-01-01"] if tied else ["2024-01-01", "2027-01-01"]
    )
    assert len(queries) == 1
    as_of, query_kwargs = queries[0]
    query_kwargs = {key: value for key, value in query_kwargs.items() if key != "presentation_context_root"}
    compatibility_result = timeline.materialize_compiled_pit_ex(legacy, as_of, **query_kwargs)
    assert actual_results[0].raw_query_observation is not None
    assert replace(actual_results[0], raw_query_observation=None) == compatibility_result


@pytest.mark.parametrize("attack", ("omit", "duplicate"))
def test_required_parent_rejects_changed_original_denominator_before_writer(
    monkeypatch: pytest.MonkeyPatch, attack: str
) -> None:
    _permit_synthetic_parent_query_setup(monkeypatch)
    real_compile = timeline.compile_verified_parent_timelines
    writer_reached: list[bool] = []

    def compile_changed(base: Any, operations: Any, **kwargs: Any) -> Any:
        changed = operations[:-1] if attack == "omit" else (*operations, operations[0])
        return real_compile(base, changed, **kwargs)

    def forbidden_writer(**kwargs: Any) -> Any:
        writer_reached.append(True)
        pytest.fail("changed original denominator reached the writer")

    monkeypatch.setattr(timeline, "compile_verified_parent_timelines", compile_changed)
    monkeypatch.setattr(timeline, "_write_admitted_timelines", forbidden_writer)
    with pytest.raises(timeline.TimelineCheckedHistoryCompositionRefusal):
        _honest_ordinary_run(monkeypatch, mode="legal_pit")
    assert writer_reached == []


def test_required_result_projects_exact_execution_owned_complete_input(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _permit_synthetic_parent_query_setup(monkeypatch)
    real_writer = timeline._write_admitted_timelines
    actual_complete: list[TimelineCompleteHistoryInputAccount] = []

    def writer(**kwargs: Any) -> Any:
        returned = real_writer(**kwargs)
        complete = kwargs["rebuilt_complete_history_input_account"]
        assert returned.execution_account.complete_history_input_account is complete
        actual_complete.append(complete)
        return returned

    monkeypatch.setattr(timeline, "_write_admitted_timelines", writer)
    run, _kwargs, _args, _original = _honest_ordinary_run(monkeypatch, mode="legal_pit")
    compiled = run.compilation_results[0]
    assert len(actual_complete) == 1
    assert compiled.complete_history_input_account is actual_complete[0]
    assert compiled.input_account is actual_complete[0].legacy_input_account
    assert {"input_account", "complete_history_input_account"}.isdisjoint(
        field.name for field in fields(compiled)
    )
    assert type(compiled) is VerifiedTimelineCompilation
    assert "input_account" not in {field.name for field in fields(compiled.execution_account)}
    for removed in ("input_account", "complete_history_input_account"):
        with pytest.raises(TypeError, match=removed):
            replace(compiled, **{removed: getattr(compiled, removed)})


@pytest.mark.parametrize("attack", ("ordered_events", "contribution_policy", "contribution_population", "legacy_input"))
def test_actual_fi_receiver_rebuilds_execution_owned_complete_original(
    monkeypatch: pytest.MonkeyPatch, attack: str
) -> None:
    _permit_synthetic_parent_query_setup(monkeypatch)
    real_query = timeline.materialize_verified_parent_pit_ex
    reached: list[str] = []

    def query(compiled: VerifiedTimelineCompilation, *args: Any, **kwargs: Any) -> Any:
        reached.append(attack)
        original_complete = compiled.complete_history_input_account
        if attack == "ordered_events":
            foreign = replace(original_complete, ordered_temporal_event_root="sha256:" + "9" * 64)
        elif attack in {"contribution_policy", "contribution_population"}:
            foreign = TimelineCompleteHistoryInputAccount.from_legacy_with_checked_contribution_population(
                compiled.input_account,
                ordered_temporal_event_root=original_complete.ordered_temporal_event_root,
                contribution_occurrence_roots=("sha256:" + "8" * 64,) if attack == "contribution_population" else (),
            )
        else:
            foreign = replace(
                original_complete,
                legacy_input_account=replace(compiled.input_account, base_date="2000-01-01"),
            )
        changed = copy.copy(compiled)
        execution = copy.copy(compiled.execution_account)
        object.__setattr__(execution, "complete_history_input_account", foreign)
        object.__setattr__(changed, "execution_account", execution)
        return real_query(changed, *args, **kwargs)

    monkeypatch.setattr(timeline, "materialize_verified_parent_pit_ex", query)
    with pytest.raises(ValueError, match="complete history differs|plan names another original input"):
        _honest_ordinary_run(monkeypatch, mode="legal_pit")
    assert reached == [attack]


@pytest.mark.parametrize("attack", ("wrong_complete_type", "complete_subclass", "wrong_legacy_type"))
def test_actual_fi_receiver_checks_complete_graph_before_delegation(
    monkeypatch: pytest.MonkeyPatch, attack: str
) -> None:
    _permit_synthetic_parent_query_setup(monkeypatch)
    real_query = timeline.materialize_verified_parent_pit_ex
    reached: list[str] = []

    def _hostile_legacy_input_account(self: object) -> Any:
        raise SystemExit("unadmitted complete account delegated a read")

    def _hostile_complete_bases() -> tuple[type, ...]:
        # Deliberate hostile subclass of the final account: the receiver must
        # refuse it by exact species. Built through a helper so the static
        # finality rule (aimed at accidental subclassing) does not hide the
        # probe; the subclass itself is real at runtime.
        return (TimelineCompleteHistoryInputAccount,)

    # The hostile probe needs a real subclass instance that the receiver must
    # still refuse by exact species.
    HostileComplete = type(
        "HostileComplete",
        _hostile_complete_bases(),
        {"legacy_input_account": property(_hostile_legacy_input_account)},
    )

    def query(compiled: VerifiedTimelineCompilation, *args: Any, **kwargs: Any) -> Any:
        reached.append(attack)
        if attack == "wrong_complete_type":
            foreign = object()
        elif attack == "complete_subclass":
            foreign = object.__new__(HostileComplete)
        else:
            foreign = copy.copy(compiled.complete_history_input_account)
            object.__setattr__(foreign, "legacy_input_account", object())
        candidate = copy.copy(compiled)
        execution = copy.copy(compiled.execution_account)
        object.__setattr__(execution, "complete_history_input_account", foreign)
        object.__setattr__(candidate, "execution_account", execution)
        return real_query(candidate, *args, **kwargs)

    monkeypatch.setattr(timeline, "materialize_verified_parent_pit_ex", query)
    with pytest.raises(TypeError, match="execution history requires"):
        _honest_ordinary_run(monkeypatch, mode="legal_pit")
    assert reached == [attack]


def test_actual_complete_original_rebuild_is_live_at_fi_query(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _permit_synthetic_parent_query_setup(monkeypatch)
    real_query = timeline.materialize_verified_parent_pit_ex
    real_builder = timeline._timeline_complete_history_input_account_from_legacy
    foreign_accounts: list[TimelineCompleteHistoryInputAccount] = []
    accepted: list[bool] = []

    def query(compiled: VerifiedTimelineCompilation, *args: Any, **kwargs: Any) -> Any:
        foreign = replace(compiled.complete_history_input_account, ordered_temporal_event_root="sha256:" + "9" * 64)
        candidate = copy.copy(compiled)
        execution = copy.copy(compiled.execution_account)
        object.__setattr__(execution, "complete_history_input_account", foreign)
        object.__setattr__(candidate, "execution_account", execution)
        # Establish the actual receiver's independent-original rejection first.
        with pytest.raises(ValueError, match="complete history differs"):
            real_query(candidate, *args, **kwargs)
        foreign_accounts.append(foreign)
        # Replacing only the receiver's expected-original derivation with the
        # candidate value exposes this same substitution at the actual query.
        with pytest.MonkeyPatch.context() as disabled:
            disabled.setattr(timeline, "_timeline_complete_history_input_account_from_legacy", lambda *a, **k: foreign)
            result = real_query(candidate, *args, **kwargs)
            accepted.append(True)
        assert timeline._timeline_complete_history_input_account_from_legacy is real_builder
        return result

    monkeypatch.setattr(timeline, "materialize_verified_parent_pit_ex", query)
    run, _kwargs, _args, _original = _honest_ordinary_run(monkeypatch, mode="legal_pit")
    assert len(foreign_accounts) == 1 and accepted == [True]
    assert run.replay_result.products.materialization_stage is not None


def test_actual_fi_snapshot_consumer_uses_all_existing_deltas_without_indexes(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    import lawvm.core.timeline_occurrence as occurrence

    _permit_synthetic_parent_query_setup(monkeypatch)

    def forbidden(*args: Any, **kwargs: Any) -> Any:
        pytest.fail("direct returned-version facts reached an index predecessor")

    for name in ("TimelineServingVersionIndex", "TimelineServingVersionIndexItem", "assemble_timeline_serving_version_index"):
        assert not hasattr(occurrence, name)
        monkeypatch.setattr(occurrence, name, forbidden, raising=False)
    monkeypatch.setattr(timeline, "assemble_timeline_version_index", forbidden)
    monkeypatch.setattr(occurrence, "assemble_timeline_version_index", forbidden)
    real_query = timeline.materialize_verified_parent_pit_ex
    real_pit = timeline._materialize_pit_ex_captured
    real_snapshot = timeline.selected_timeline_snapshot_ownership
    expected: list[Any] = []
    observed: list[tuple[str, tuple[str, ...]]] = []

    def materializer(timelines: Any, as_of: str, **kwargs: Any) -> Any:
        deltas = kwargs["version_deltas"]
        assert kwargs.get("version_index_account") is None
        assert type(deltas) is tuple and len(deltas) == len(expected)
        assert all(actual is original for actual, original in zip(deltas, expected, strict=True))
        observed.append((as_of, tuple(delta.version.effective for delta in deltas)))
        return real_pit(timelines, as_of, **kwargs)

    def snapshot(active: Any, **kwargs: Any) -> Any:
        def fallback(version: Any) -> Any:
            if any(version == delta.version for delta in expected):
                pytest.fail("actual landed-version fact reached selected-copy fallback")
            return occurrence.classify_timeline_snapshot_ownership(version)

        return real_snapshot(active, **kwargs, _classify_snapshot=fallback)

    def query(compiled: VerifiedTimelineCompilation, *args: Any, **kwargs: Any) -> Any:
        assert not hasattr(compiled, "version_index")
        assert "_version_index" not in {field.name for field in fields(compiled)}
        expected.extend(
            delta
            for row in (*compiled.execution_account.operation_executions, *compiled.execution_account.event_executions)
            for delta in row.deltas
        )
        assert len(compiled.execution_account.operation_executions) == 2
        assert len(compiled.execution_account.event_executions) == 2
        assert len(expected) == 2
        original, as_of = args
        # Reuse still enters the full original receiver. The earlier query must
        # receive the future/nonwinning delta too, not only its temporal winner.
        earlier = real_query(compiled, original, "2025-01-01", **kwargs)
        assert earlier.statute is not None
        return real_query(compiled, original, as_of, **kwargs)

    monkeypatch.setattr(timeline, "selected_timeline_snapshot_ownership", snapshot)
    monkeypatch.setattr(timeline, "_materialize_pit_ex_captured", materializer)
    monkeypatch.setattr(timeline, "materialize_verified_parent_pit_ex", query)
    run, _kwargs, _args, _original = _honest_ordinary_run(monkeypatch, mode="legal_pit")
    assert observed == [
        ("2025-01-01", ("2024-01-01", "2027-01-01")),
        ("2102-01-01", ("2024-01-01", "2027-01-01")),
    ]
    assert run.compilation_results[0].required_effect_influence_account is not None
    assert run.compilation_results[0].required_effect_influence_account.influence_count == 2
    assert run.replay_result.products.materialization_stage is not None


@pytest.mark.parametrize("field_name", ("address", "version"))
def test_actual_fi_execution_checks_landed_delta_graph_before_original_join(
    monkeypatch: pytest.MonkeyPatch, field_name: str
) -> None:
    _permit_synthetic_parent_query_setup(monkeypatch)
    real_query = timeline.materialize_verified_parent_pit_ex
    reached: list[str] = []

    class HostileValue:
        @property
        def source(self) -> Any:
            raise SystemExit("unadmitted landed delta delegated source")

        def __eq__(self, other: Any) -> bool:
            raise SystemExit("unadmitted landed delta delegated equality")

    def query(compiled: VerifiedTimelineCompilation, *args: Any, **kwargs: Any) -> Any:
        reached.append(field_name)
        first = compiled.execution_account.operation_executions[0]
        delta = copy.copy(first.deltas[0])
        object.__setattr__(delta, field_name, HostileValue())
        changed_row = copy.copy(first)
        object.__setattr__(changed_row, "deltas", (delta,))
        history = copy.copy(compiled.execution_account)
        object.__setattr__(history, "operation_executions", (changed_row, *history.operation_executions[1:]))
        candidate = copy.copy(compiled)
        object.__setattr__(candidate, "execution_account", history)
        return real_query(candidate, *args, **kwargs)

    monkeypatch.setattr(timeline, "materialize_verified_parent_pit_ex", query)
    with pytest.raises(TypeError, match="execution deltas require exact address/version"):
        _honest_ordinary_run(monkeypatch, mode="legal_pit")
    assert reached == [field_name]


def _replace_recorded_digest(
    compiled: VerifiedTimelineCompilation,
    digest: Any,
    *,
    delta: bool = True,
    primary: bool = False,
    final_map: bool = False,
) -> VerifiedTimelineCompilation:
    from types import MappingProxyType

    first = compiled.execution_account.operation_executions[0]
    candidate = copy.copy(compiled)
    if delta:
        changed_row = copy.copy(first)
        changed_delta = replace(first.deltas[0], version=replace(first.deltas[0].version, content_hash=digest))
        object.__setattr__(changed_row, "deltas", (changed_delta,))
        history = copy.copy(compiled.execution_account)
        object.__setattr__(history, "operation_executions", (changed_row, *history.operation_executions[1:]))
        object.__setattr__(candidate, "execution_account", history)
    if primary or final_map:
        rows = []
        final_version = None
        for produced in compiled.finish_bundle.produced_version_population.rows:
            if (
                type(produced.producer) is OperationVersionProducer
                and produced.output_role is TimelineProducedVersionOutputRole.OPERATION_PRIMARY
                and produced.producer.input_occurrence_ref == first.occurrence_ref
            ):
                final_version = produced.final_version
                produced = copy.copy(produced)
                if primary:
                    object.__setattr__(produced, "initial_version", replace(produced.initial_version, content_hash=digest))
                if final_map:
                    replacement = replace(produced.final_version, content_hash=digest)
                    object.__setattr__(produced, "final_version", replacement)
                    object.__setattr__(produced, "version", replacement)
            rows.append(produced)
        assert final_version is not None
        population = copy.copy(compiled.finish_bundle.produced_version_population)
        object.__setattr__(population, "rows", tuple(rows))
        finish = copy.copy(compiled.finish_bundle)
        object.__setattr__(finish, "produced_version_population", population)
        if final_map:
            timelines = MappingProxyType({
                address: replace(timeline_value, versions=tuple(
                    replace(version, content_hash=digest) if version == final_version else version
                    for version in timeline_value.versions
                ))
                for address, timeline_value in finish.timelines.items()
            })
            object.__setattr__(finish, "timelines", timelines)
        object.__setattr__(candidate, "finish_bundle", finish)
        parent = copy.copy(compiled.parent_output_binding)
        assert parent is not None
        object.__setattr__(parent, "finish_bundle", finish)
        object.__setattr__(parent, "returned_timelines", finish.timelines)
        object.__setattr__(candidate, "parent_output_binding", parent)
    return candidate


def _tie_original_parent_dates(monkeypatch: pytest.MonkeyPatch) -> None:
    from tests import test_fi_checked_transition_history_ingress_check as fixtures

    monkeypatch.setattr(
        fixtures,
        "SYNTHETIC_PARENT_CHAPTER_BRIDGE_SOURCE_BYTES",
        fixtures.SYNTHETIC_PARENT_CHAPTER_BRIDGE_SOURCE_BYTES.replace(b"tammikuuta 2027", b"tammikuuta 2024"),
    )


@pytest.mark.parametrize("attack", (
    "delta_blank", "delta_alias", "delta_hostile", "primary_blank", "primary_hostile",
    "primary_map_blank", "primary_map_hostile", "map_blank", "map_hostile",
))
def test_actual_fi_recorded_digest_binds_exact_primitive_and_canonical_meaning(
    monkeypatch: pytest.MonkeyPatch, attack: str
) -> None:
    _permit_synthetic_parent_query_setup(monkeypatch)
    _tie_original_parent_dates(monkeypatch)
    real_query = timeline.materialize_verified_parent_pit_ex
    reached: list[str] = []

    class HostileDigest:
        def __hash__(self) -> int:
            raise SystemExit("unadmitted digest reached snapshot hashing")

        def __eq__(self, other: Any) -> bool:
            raise SystemExit("unadmitted digest reached snapshot equality")

    def query(compiled: VerifiedTimelineCompilation, *args: Any, **kwargs: Any) -> Any:
        reached.append(attack)
        digest = HostileDigest() if attack.endswith("hostile") else "unrecorded-alias" if attack == "delta_alias" else ""
        candidate = _replace_recorded_digest(
            compiled, digest,
            delta=not attack.startswith("map_"),
            primary=attack.startswith("primary_"),
            final_map=attack.startswith("map_") or attack.startswith("primary_map_"),
        )
        assert candidate.frozen_output_product is compiled.frozen_output_product
        # Historical intrinsic-root equality is still not a raw-cache proof.
        # Do not compare/hash the hostile object in test setup.
        if not attack.endswith("hostile"):
            original = compiled.execution_account.operation_executions[0].deltas[0].version
            changed = candidate.execution_account.operation_executions[0].deltas[0].version
            assert timeline._provision_version_root(original) == timeline._provision_version_root(changed)
        return real_query(candidate, *args, **kwargs)

    monkeypatch.setattr(timeline, "materialize_verified_parent_pit_ex", query)
    with pytest.raises((ValueError, TypeError), match="recorded content digest|recorded digest string"):
        _honest_ordinary_run(monkeypatch, mode="legal_pit")
    assert reached == [attack]


@pytest.mark.parametrize("coherent_primary", (False, True))
def test_recorded_digest_receiving_checks_are_live_at_actual_fi_snapshot_consumer(
    monkeypatch: pytest.MonkeyPatch, coherent_primary: bool
) -> None:
    import lawvm.core.timeline_occurrence as occurrence

    _permit_synthetic_parent_query_setup(monkeypatch)
    _tie_original_parent_dates(monkeypatch)
    real_query = timeline.materialize_verified_parent_pit_ex
    real_snapshot = timeline.selected_timeline_snapshot_ownership
    originals: list[Any] = []
    classifier_calls: list[str] = []
    retained_ownership: list[Any] = []

    def snapshot(active: Any, **kwargs: Any) -> Any:
        def fallback(version: Any) -> Any:
            classifier_calls.append(version.content_hash)
            return occurrence.classify_timeline_snapshot_ownership(version)

        result = real_snapshot(active, **kwargs, _classify_snapshot=fallback)
        for address, provision_timeline in (kwargs.get("timelines") or {}).items():
            if any(
                version == originals[0]
                for version in provision_timeline.versions
            ):
                retained_ownership.append(result[address])
        return result

    def query(compiled: VerifiedTimelineCompilation, *args: Any, **kwargs: Any) -> Any:
        originals.append(compiled.execution_account.operation_executions[0].deltas[0].version)
        candidate = _replace_recorded_digest(compiled, "", primary=coherent_primary)
        with pytest.raises(ValueError, match="recorded content digest"):
            real_query(candidate, *args, **kwargs)
        with pytest.MonkeyPatch.context() as disabled:
            if coherent_primary:
                # Disable the captured lossless initial-value projection check,
                # not merely its global name. Delta/primary cache agreement
                # alone then accepts the same false retained key relation.
                projector = occurrence._timeline_produced_output_primitive
                defaults = projector.__defaults__
                assert defaults is not None and occurrence._require_recorded_content_digest in defaults
                disabled.setattr(projector, "__defaults__", tuple(
                    (lambda version: None)
                    if value is occurrence._require_recorded_content_digest else value
                    for value in defaults
                ))
            else:
                # All other original/output relations are genuine in this seed.
                disabled.setattr(timeline, "_require_original_timeline_execution", lambda *a, **k: None)
            return real_query(candidate, *args, **kwargs)

    monkeypatch.setattr(timeline, "selected_timeline_snapshot_ownership", snapshot)
    monkeypatch.setattr(timeline, "materialize_verified_parent_pit_ex", query)
    run, _kwargs, _args, _original = _honest_ordinary_run(monkeypatch, mode="legal_pit")
    assert len(originals) == 1
    # The ownership classifier remains live for versions without a retained
    # fact, but the forged-digest candidate's content now keys to its retained
    # delta fact, so the original itself is selected from that fact.
    assert classifier_calls
    assert originals[0].content_hash not in classifier_calls
    assert retained_ownership == [
        occurrence.classify_timeline_snapshot_ownership(originals[0])
    ]
    assert run.replay_result.products.materialization_stage is not None


def _replace_final_selection_metadata(
    compiled: VerifiedTimelineCompilation,
    *,
    field: str,
    layer: str,
    base: bool = False,
    replacement_source: timeline.OperationSource | None = None,
) -> VerifiedTimelineCompilation:
    """Keep original/landed metadata and historical roots while changing copies."""
    from types import MappingProxyType

    first = compiled.execution_account.operation_executions[0]
    rows = []
    old = None
    changed = None
    for row in compiled.finish_bundle.produced_version_population.rows:
        producer = row.producer
        target = (
            type(producer) is timeline.BaseVersionProducer
            if base
            else type(producer) is OperationVersionProducer
            and row.output_role is TimelineProducedVersionOutputRole.OPERATION_PRIMARY
            and producer.input_occurrence_ref == first.occurrence_ref
        )
        if target and old is None:
            old = row.final_version
            if field == "sequence":
                changed = replace(old, operation_sequence=9999)
            elif field == "boolean_sequence":
                changed = replace(old, operation_sequence=True)
            else:
                assert old.source is not None
                if field == "count_bool":
                    source = replace(old.source, expected_apply_count=True)
                elif field == "count_float":
                    source = replace(old.source, expected_apply_count=1.0)
                elif field == "equal_source":
                    assert replacement_source is not None
                    assert replacement_source is not old.source
                    source = replacement_source
                else:
                    source = replace(old.source, **{field: "foreign final metadata"})
                changed = replace(old, source=source)
            if layer != "serving":
                row = copy.copy(row)
                object.__setattr__(row, "final_version", changed)
                object.__setattr__(row, "version", changed)
        rows.append(row)
    assert old is not None and changed is not None
    assert timeline._provision_version_root(old) == timeline._provision_version_root(changed)
    finish = copy.copy(compiled.finish_bundle)
    if layer != "serving":
        population = copy.copy(finish.produced_version_population)
        object.__setattr__(population, "rows", tuple(rows))
        object.__setattr__(finish, "produced_version_population", population)
    if layer != "final":
        object.__setattr__(finish, "timelines", MappingProxyType({
            address: replace(value, versions=tuple(
                changed if version is old or version == old else version
                for version in value.versions
            ))
            for address, value in finish.timelines.items()
        }))
    candidate = copy.copy(compiled)
    object.__setattr__(candidate, "finish_bundle", finish)
    parent = copy.copy(compiled.parent_output_binding)
    assert parent is not None
    object.__setattr__(parent, "finish_bundle", finish)
    object.__setattr__(parent, "returned_timelines", finish.timelines)
    object.__setattr__(candidate, "parent_output_binding", parent)
    assert candidate.frozen_output_product is compiled.frozen_output_product
    assert candidate.execution_account is compiled.execution_account
    return candidate


@pytest.mark.parametrize("field", ("sequence", "boolean_sequence", "title", "raw_text", "count_bool", "count_float"))
@pytest.mark.parametrize("layer", ("final", "serving", "both"))
def test_actual_parent_query_binds_final_and_serving_metadata_to_originals(
    monkeypatch: pytest.MonkeyPatch, field: str, layer: str,
) -> None:
    _permit_synthetic_parent_query_setup(monkeypatch)
    _tie_original_parent_dates(monkeypatch)
    real_query = timeline.materialize_verified_parent_pit_ex
    reached = []

    def query(compiled: VerifiedTimelineCompilation, *args: Any, **kwargs: Any) -> Any:
        honest = real_query(compiled, *args, **kwargs)
        assert honest.certificate is not None
        reached.append(field)
        candidate = _replace_final_selection_metadata(compiled, field=field, layer=layer)
        return real_query(candidate, *args, **kwargs)

    monkeypatch.setattr(timeline, "materialize_verified_parent_pit_ex", query)
    error = timeline.TimelineIdentityProjectionError if field == "count_float" else timeline.VerifiedTimelineCompilationRefusal
    with pytest.raises(error, match="selection.original_metadata|expected_apply_count"):
        _honest_ordinary_run(monkeypatch, mode="legal_pit")
    assert reached == [field]


def test_actual_parent_query_binds_base_serving_sequence(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _permit_synthetic_parent_query_setup(monkeypatch)
    _tie_original_parent_dates(monkeypatch)
    real_query = timeline.materialize_verified_parent_pit_ex

    def query(compiled: VerifiedTimelineCompilation, *args: Any, **kwargs: Any) -> Any:
        candidate = _replace_final_selection_metadata(compiled, field="sequence", layer="both", base=True)
        return real_query(candidate, *args, **kwargs)

    monkeypatch.setattr(timeline, "materialize_verified_parent_pit_ex", query)
    with pytest.raises(timeline.VerifiedTimelineCompilationRefusal, match="selection.original_metadata"):
        _honest_ordinary_run(monkeypatch, mode="legal_pit")


def test_final_metadata_guard_is_live_at_returned_fi_conflict_evidence(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from tests import test_fi_checked_transition_history_ingress_check as fixtures

    _permit_synthetic_parent_query_setup(monkeypatch)
    monkeypatch.setattr(
        fixtures, "SYNTHETIC_PARENT_CHAPTER_BRIDGE_SOURCE_BYTES",
        fixtures.SYNTHETIC_PARENT_CHAPTER_BRIDGE_SOURCE_BYTES
        .replace(b"tammikuuta 2027", b"tammikuuta 2024")
        .replace(b"2026-12-01", b"2023-12-01"),
    )
    real_query = timeline.materialize_verified_parent_pit_ex
    honest_issues = []

    def query(compiled: VerifiedTimelineCompilation, *args: Any, **kwargs: Any) -> Any:
        honest = real_query(compiled, *args, **kwargs)
        honest_issues.extend(issue for issue in honest.issues if "selection_conflict" in issue.kind)
        candidate = _replace_final_selection_metadata(compiled, field="sequence", layer="both")
        with pytest.raises(timeline.VerifiedTimelineCompilationRefusal, match="selection.original_metadata"):
            real_query(candidate, *args, **kwargs)
        with pytest.MonkeyPatch.context() as disabled:
            disabled.setattr(timeline, "_check_original_timeline_final_metadata", lambda *a, **k: ())
            return real_query(candidate, *args, **kwargs)

    monkeypatch.setattr(timeline, "materialize_verified_parent_pit_ex", query)
    run, _kwargs, _args, _original = _honest_ordinary_run(monkeypatch, mode="legal_pit")
    assert len(honest_issues) == 1 and "(1,)" in honest_issues[0].message
    actual = [issue for issue in run.replay_result.products.materialization_issues if "selection_conflict" in issue.kind]
    assert len(actual) == 1 and "(1, 9999)" in actual[0].message


def test_final_metadata_accepts_equal_source_from_independent_parse() -> None:
    """Source equality does not substitute another invocation's custody."""
    with pytest.MonkeyPatch.context() as first:
        _permit_synthetic_parent_query_setup(first)
        _tie_original_parent_dates(first)
        baseline, _kwargs, _args, original = _honest_ordinary_run(first, mode="legal_pit")
        assert original.prepared_input_relation is not None
        parsed_source = original.prepared_input_relation.prepared_operations[0].source
        assert parsed_source is not None

    observed = []
    real_query = timeline.materialize_verified_parent_pit_ex
    with pytest.MonkeyPatch.context() as second:
        _permit_synthetic_parent_query_setup(second)
        _tie_original_parent_dates(second)

        def query(compiled: VerifiedTimelineCompilation, *args: Any, **kwargs: Any) -> Any:
            candidate = _replace_final_selection_metadata(
                compiled, field="equal_source", layer="both", replacement_source=parsed_source,
            )
            result = real_query(candidate, *args, **kwargs)
            observed.append(result)
            return result

        second.setattr(timeline, "materialize_verified_parent_pit_ex", query)
        run, _kwargs, _args, _original = _honest_ordinary_run(second, mode="legal_pit")
    assert len(observed) == 1
    assert run.replay_result.products.materialized_state.ir == baseline.replay_result.products.materialized_state.ir
    assert run.replay_result.products.materialization_issues == baseline.replay_result.products.materialization_issues


@pytest.mark.parametrize("field, species", (("count_bool", bool), ("count_float", float)))
def test_final_source_species_guard_is_live_at_actual_fi_materializer(
    monkeypatch: pytest.MonkeyPatch, field: str, species: type,
) -> None:
    _permit_synthetic_parent_query_setup(monkeypatch)
    _tie_original_parent_dates(monkeypatch)
    real_query = timeline.materialize_verified_parent_pit_ex
    real_materializer = timeline._materialize_pit_ex_captured
    observed = []
    source_work = []
    real_population = timeline._original_timeline_raw_query_population
    original_populations = []

    def retain_population(*args: Any, **kwargs: Any) -> Any:
        value = real_population(*args, **kwargs)
        original_populations.append(value)
        return value

    monkeypatch.setattr(timeline, "_original_timeline_raw_query_population", retain_population)

    def materializer(timelines: Any, *args: Any, **kwargs: Any) -> Any:
        observed.append([
            type(version.source.expected_apply_count)
            for value in timelines.values()
            for version in value.versions
            if version.source is not None and version.source.statute_id == source_work[0]
        ])
        return real_materializer(timelines, *args, **kwargs)

    def query(compiled: VerifiedTimelineCompilation, *args: Any, **kwargs: Any) -> Any:
        source = compiled.execution_account.operation_executions[0].deltas[0].version.source
        assert source is not None and type(source.expected_apply_count) is int
        source_work.append(source.statute_id)
        real_query(compiled, *args, **kwargs)
        candidate = _replace_final_selection_metadata(compiled, field=field, layer="both")
        error = timeline.TimelineIdentityProjectionError if field == "count_float" else timeline.VerifiedTimelineCompilationRefusal
        with pytest.raises(error, match="selection.original_metadata|expected_apply_count"):
            real_query(candidate, *args, **kwargs)
        assert observed == [[int]]
        with pytest.MonkeyPatch.context() as disabled:
            disabled.setattr(timeline, "_check_original_timeline_final_metadata", lambda *a, **k: ())
            if field == "count_float":
                # The new raw observation independently needs canonical full
                # metadata bytes, whose scalar codec cannot encode a float.
                # Disabling only the ancestor still stops at that later cut.
                with pytest.raises(timeline.TimelineIdentityProjectionError, match="expected_apply_count"):
                    real_query(candidate, *args, **kwargs)
                # Also disable that observation's original operand capture to
                # expose the incumbent materializer under this deliberate
                # guard-disabled control. No positive observation is claimed.
                disabled.setattr(timeline, "_original_timeline_raw_query_population", lambda *a, **k: original_populations[0])
            return real_query(candidate, *args, **kwargs)

    monkeypatch.setattr(timeline, "_materialize_pit_ex_captured", materializer)
    monkeypatch.setattr(timeline, "materialize_verified_parent_pit_ex", query)
    run, _kwargs, _args, _original = _honest_ordinary_run(monkeypatch, mode="legal_pit")
    assert observed == [[int], [species]]
    assert run.replay_result.products.materialization_stage is not None
