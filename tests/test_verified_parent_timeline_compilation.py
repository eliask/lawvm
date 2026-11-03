"""Required parent history custody at the actual FI query consumer.

Parent source/process setup is synthetic, using the archived original base.
These tests qualify raw history custody, not a checked source origin or a
completed source-to-legal-value query.
"""

import copy
from dataclasses import replace
from typing import Any

import pytest

from lawvm.core import timeline
from lawvm.core.timeline_occurrence import (
    OperationVersionProducer,
    TimelineProducedVersionOutputRole,
    TimelineVersionIndexAccount,
    assemble_timeline_version_execution_account,
    assemble_timeline_version_index,
)
from lawvm.core.timeline_results import (
    OrdinaryCompositionCompileInput,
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
    account = compiled.version_index.execution_account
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
    assert [
        item.execution.deltas[0].version.effective
        for item in compiled.version_index.operation_items
    ] == ["2024-01-01", "2027-01-01"]
    assert compiled.required_effect_influence_account.influence_count >= 2
    assert compiled.absence_admission_context.input_account is compiled.input_account
    assert any(
        issue.kind == "required_effect_influence_active"
        for issue in run.replay_result.products.materialization_issues
    )


@pytest.mark.parametrize("attack", ("empty_influence", "empty_index", "skipped_execution_index", "swapped_same_address_index", "swapped_index_and_unbound_primary_rows"))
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
            object.__setattr__(candidate, "version_index", empty)
        elif attack in {"swapped_same_address_index", "swapped_index_and_unbound_primary_rows"}:
            swapped_index = _swap_same_address_execution_deltas(compiled)
            object.__setattr__(candidate, "version_index", swapped_index)
            if attack == "swapped_index_and_unbound_primary_rows":
                by_coordinate = {
                    item.execution.seed.binding.work_item.occurrence_ref.occurrence_coordinate:
                    item.execution.deltas[0].version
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
            skipped = assemble_timeline_version_execution_account(
                compiled.version_index.execution_account.seed_account,
                operation_executions=(),
            )
            index = assemble_timeline_version_index(
                skipped,
                versions_by_address=compiled.timelines,
                enrichment_joins=compiled.finish_bundle.join_populations.enrichment_joins,
            )
            object.__setattr__(candidate, "version_index", index)
        return real_query(candidate, *args, **kwargs)

    monkeypatch.setattr(timeline, "materialize_verified_parent_pit_ex", query)
    with pytest.raises(ValueError, match="influence differs|index does not conserve|index dropped|own producer's primary value|typed produced output"):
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
        issue.kind == "required_effect_influence_active"
        for issue in run.replay_result.products.materialization_issues
    )


def test_fi_raw_parent_primary_output_join_is_live(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Disabling only the own-primary value check exposes the swapped index."""
    _permit_synthetic_parent_query_setup(monkeypatch)
    real_query = timeline.materialize_verified_parent_pit_ex
    real_materializer = timeline.materialize_pit_ex
    observed: list[list[str]] = []

    def materializer(*args: Any, **kwargs: Any) -> Any:
        index = kwargs["version_index_account"]
        observed.append([
            item.execution.deltas[0].version.effective
            for item in index.operation_items
        ])
        return real_materializer(*args, **kwargs)

    def query(compiled: VerifiedTimelineCompilation, *args: Any, **kwargs: Any) -> Any:
        candidate = copy.copy(compiled)
        object.__setattr__(candidate, "version_index", _swap_same_address_execution_deltas(compiled))
        return real_query(candidate, *args, **kwargs)

    monkeypatch.setattr(timeline, "_provision_version_root", lambda version: "disabled-own-primary-value-check")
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
