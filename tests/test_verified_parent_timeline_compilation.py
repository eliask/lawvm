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
    assert [item.version.effective for item in compiled.version_index.operation_items] == ["2024-01-01", "2027-01-01"]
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
            empty = copy.copy(compiled.version_index)
            object.__setattr__(empty, "operation_items", ())
            object.__setattr__(empty, "event_items", ())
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
                        coordinate = row.producer.input_occurrence_ref.occurrence_coordinate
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
        match="influence differs|conserve|index dropped|own producer's primary value|typed produced output|original_metadata|original_origin",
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
    real_materializer = timeline.materialize_pit_ex
    observed: list[int] = []

    def unchecked_query(compiled: VerifiedTimelineCompilation, original: Any, as_of: str, **kwargs: Any) -> Any:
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
            version_index_account=compiled.version_index,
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
    """Disabling original execution admission exposes the swapped derived index."""
    _permit_synthetic_parent_query_setup(monkeypatch)
    real_query = timeline.materialize_verified_parent_pit_ex
    real_materializer = timeline.materialize_pit_ex
    observed: list[list[str]] = []

    def materializer(*args: Any, **kwargs: Any) -> Any:
        index = kwargs["version_index_account"]
        observed.append([item.version.effective for item in index.operation_items])
        return real_materializer(*args, **kwargs)

    def query(compiled: VerifiedTimelineCompilation, *args: Any, **kwargs: Any) -> Any:
        candidate = copy.copy(compiled)
        object.__setattr__(
            candidate, "execution_account", _swap_same_address_execution_deltas(compiled).execution_account
        )
        return real_query(candidate, *args, **kwargs)

    monkeypatch.setattr(timeline, "_require_original_timeline_execution", lambda *args, **kwargs: None)
    monkeypatch.setattr(timeline, "materialize_pit_ex", materializer)
    monkeypatch.setattr(timeline, "materialize_verified_parent_pit_ex", query)
    _honest_ordinary_run(monkeypatch, mode="legal_pit")
    assert observed == [["2027-01-01", "2024-01-01"]]


def test_required_parent_entry_and_receiver_are_explicitly_ordinary_only(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _permit_synthetic_parent_query_setup(monkeypatch)
    real_query = timeline.materialize_verified_parent_pit_ex
    real_compile = timeline.compile_verified_parent_timelines
    observed: list[bool] = []

    def query(compiled: VerifiedTimelineCompilation, original: Any, as_of: str, **kwargs: Any) -> Any:
        # A nominal checked species is refused before interpreting its fields.
        checked = object.__new__(TimelineParentCheckedCompositionRelation)
        with pytest.raises(TypeError, match="requires admitted ordinary parent history"):
            real_compile(
                kwargs["base"],
                [],
                parent_receiving_input=original,
                history_input=checked,  # type: ignore[arg-type]
            )
        candidate = copy.copy(compiled)
        object.__setattr__(candidate, "history_input", checked)
        with pytest.raises(timeline.VerifiedTimelineCompilationRefusal, match="requires ordinary parent history"):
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
    compatibility_result = timeline.materialize_compiled_pit_ex(legacy, as_of, **query_kwargs)
    assert actual_results == [compatibility_result]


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

    class HostileComplete(TimelineCompleteHistoryInputAccount):
        @property
        def legacy_input_account(self) -> Any:
            raise SystemExit("unadmitted complete account delegated a read")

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
