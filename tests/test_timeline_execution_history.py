"""Flat history custody through the maintained FI query.

Source/process setup is synthetic and uses an archived base. These are history
and binding witnesses, not native checked-origin or completed-value positives.
"""

import copy
import subprocess
import sys
from dataclasses import dataclass, fields, replace
from types import MappingProxyType
from typing import Any

import pytest

from lawvm.core import timeline
from lawvm.core.ir import IRStatute, LegalAddress, ProvisionTimeline, ProvisionWriteOrigin
from lawvm.core.ir_helpers import irnode_to_text
from lawvm.core.timeline_occurrence import (
    OperationVersionProducer,
    TimelinePrestatePrefix,
    TimelineVersionExecutionDisposition,
)
from lawvm.core.timeline_results import (
    TimelineCompilationResult,
    TimelineParentCompilerInputRelation,
    VerifiedTimelineCompilation,
)
from tests.test_fi_outside_ordinary_composition import _honest_ordinary_run, _permit_synthetic_parent_query_setup


@pytest.mark.parametrize("first", ["timeline_occurrence", "timeline_results"])
def test_execution_owners_import_in_both_orders(first: str) -> None:
    other = "timeline_results" if first == "timeline_occurrence" else "timeline_occurrence"
    completed = subprocess.run(
        [
            sys.executable,
            "-c",
            f"import lawvm.core.{first}; import lawvm.core.{other}; import lawvm.core.timeline",
        ],
        capture_output=True,
        text=True,
        check=False,
    )
    assert completed.returncode == 0, completed.stderr


def _prestate_versions(prestate: Any) -> tuple[Any, ...]:
    if type(prestate) is TimelinePrestatePrefix:
        return tuple(prestate.history.versions[: prestate.version_count])
    return tuple(prestate.versions)


def _replace_history(compiled: VerifiedTimelineCompilation, **changes: Any) -> VerifiedTimelineCompilation:
    candidate = copy.copy(compiled)
    object.__setattr__(candidate, "execution_account", replace(compiled.execution_account, **changes))
    return candidate


def test_actual_fi_history_has_no_predecessor_accounts_and_owns_immediate_prestate(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _permit_synthetic_parent_query_setup(monkeypatch)

    def forbidden(*args: Any, **kwargs: Any) -> None:
        pytest.fail("flat execution reached a superseded procedural account")

    for name in (
        "TimelineBindingSeedInput",
        "consume_timeline_binding_seed_input",
        "bind_timeline_binding_work_account",
        "seed_timeline_target_binding_account",
        "assemble_timeline_version_execution_account",
    ):
        assert not hasattr(timeline, name)
        monkeypatch.setattr(timeline, name, forbidden, raising=False)
    monkeypatch.setattr(timeline, "assemble_timeline_version_index", forbidden)
    run, _kwargs, _args, original = _honest_ordinary_run(monkeypatch, mode="legal_pit")
    compiled = run.compilation_results[0]
    assert type(compiled) is VerifiedTimelineCompilation
    history = compiled.execution_account
    assert original.prepared_input_relation is not None
    assert history.original_operations == original.prepared_input_relation.prepared_operations
    assert history.original_temporal_events == original.prepared_input_relation.prepared_temporal_events
    first, second = history.operation_executions
    assert [version.effective for version in _prestate_versions(first.prestate)] == ["0000-00-00"]
    assert [version.effective for version in _prestate_versions(second.prestate)] == ["0000-00-00", "2024-01-01"]
    assert _prestate_versions(second.prestate)[-1] is first.deltas[0].version
    assert not hasattr(history, "seed_account") and not hasattr(first, "seed")
    assert "_version_index" not in {field.name for field in fields(compiled)}
    assert not hasattr(compiled, "version_index")
    with pytest.raises(AttributeError):
        object.__setattr__(compiled, "version_index", None)
    assert compiled.required_effect_influence_account.influence_count == 2
    assert all(
        row.plan_occurrence
        is next(
            event
            for event in history.prewrite_plan.events
            if event.occurrence_coordinate == row.occurrence_ref.occurrence_coordinate
        )
        for row in history.event_executions
    )


@pytest.mark.parametrize(
    "attack",
    (
        "genesis",
        "later",
        "empty",
        "prestate_seal",
        "prestate_source_title",
        "prestate_sequence",
        "prestate_op_id",
        "prestate_root",
        "prestate_ordinal",
        "plan_effective",
        "coherent_order",
        "coherent_event_flag",
        "coherent_event_context",
    ),
)
def test_actual_fi_query_rejects_substituted_prestate_or_consumed_plan(
    monkeypatch: pytest.MonkeyPatch, attack: str
) -> None:
    _permit_synthetic_parent_query_setup(monkeypatch)
    real_query = timeline.materialize_verified_parent_pit_ex
    reached = []

    def query(compiled: VerifiedTimelineCompilation, *args: Any, **kwargs: Any) -> Any:
        reached.append(attack)
        history = compiled.execution_account
        first, second = history.operation_executions
        assert type(second.prestate) is TimelinePrestatePrefix
        if attack == "genesis":
            candidate = _replace_history(
                compiled, operation_executions=(first, replace(second, prestate=first.prestate))
            )
        elif attack == "later":
            write_address = second.write_address
            assert write_address is not None
            candidate = _replace_history(
                compiled,
                operation_executions=(first, replace(second, prestate=compiled.timelines[write_address])),
            )
        elif attack == "empty":
            empty_prestate = first.prestate
            assert empty_prestate is not None
            candidate = _replace_history(
                compiled,
                operation_executions=(
                    replace(first, prestate=ProvisionTimeline(address=empty_prestate.address)),
                    second,
                ),
            )
        elif attack in {"prestate_seal", "prestate_source_title", "prestate_sequence", "prestate_op_id"}:
            previous = _prestate_versions(second.prestate)[-1]
            if attack == "prestate_seal":
                changed = replace(previous, replay_origin=replace(previous.replay_origin, _seal=None))
            elif attack == "prestate_source_title":
                changed = replace(previous, source=replace(previous.source, title="foreign previous title"))
            elif attack == "prestate_sequence":
                changed = replace(previous, operation_sequence=previous.operation_sequence + 7)
            else:
                changed = replace(
                    previous, replay_origin=replace(previous.replay_origin, op_id="foreign-previous", _seal=None)
                )
            prestate = replace(
                second.prestate,
                history=replace(
                    second.prestate.history,
                    versions=(
                        *_prestate_versions(second.prestate)[:-1],
                        changed,
                        *second.prestate.history.versions[second.prestate.version_count :],
                    ),
                ),
            )
            candidate = _replace_history(compiled, operation_executions=(first, replace(second, prestate=prestate)))
        elif attack in {"prestate_root", "prestate_ordinal"}:
            address = (
                replace(second.prestate.address, root="statute_supplements")
                if attack == "prestate_root"
                else replace(second.prestate.address, ordinals=((1, 2),))
            )
            candidate = _replace_history(
                compiled,
                operation_executions=(
                    first,
                    replace(
                        second,
                        prestate=replace(second.prestate, history=replace(second.prestate.history, address=address)),
                    ),
                ),
            )
        elif attack == "plan_effective":
            plan_row = first.plan_occurrence
            assert plan_row is not None
            changed_row = replace(plan_row, effective="2025-01-01")

            def with_changed_effective(member):
                selection_row = member.selection_row
                assert selection_row is not None
                return replace(member, info=changed_row,
                    selection_row=replace(selection_row,
                        resolution=replace(selection_row.resolution, effective="2025-01-01")))

            members = tuple(
                with_changed_effective(member) if member.info is plan_row else member
                for member in history.prewrite_plan.operation_members
            )
            changed_plan = replace(history.prewrite_plan, operation_members=members)
            candidate = _replace_history(
                compiled,
                prewrite_plan=changed_plan,
                operation_executions=(replace(first, plan_occurrence=changed_row), second),
            )
        elif attack == "coherent_order":
            changed_plan = replace(
                history.prewrite_plan,
                selected_operation_order=tuple(reversed(history.prewrite_plan.selected_operation_order)),
            )
            changed_first = replace(second, prestate=first.prestate)
            coherent_prestate = first.prestate
            assert coherent_prestate is not None
            changed_second = replace(
                first,
                prestate=ProvisionTimeline(
                    address=coherent_prestate.address,
                    versions=tuple(_prestate_versions(first.prestate)) + (second.deltas[0].version,),
                ),
            )
            candidate = _replace_history(
                compiled, prewrite_plan=changed_plan, operation_executions=(changed_first, changed_second)
            )
        else:
            event = history.prewrite_plan.events[0]
            if attack == "coherent_event_context":
                from lawvm.core.branch_authority import BranchContext

                changed_event = replace(
                    event,
                    authority_context=BranchContext(
                        authority_layer="draft", legal_status="commenced", branch_id="foreign"
                    ),
                )
            else:
                changed_event = replace(event, selected=False, standalone=True)
            plan = replace(history.prewrite_plan, events=(changed_event, *history.prewrite_plan.events[1:]))
            event_outcomes = tuple(
                replace(row, plan_occurrence=changed_event)
                if row.occurrence_ref.occurrence_coordinate == event.occurrence_coordinate
                else row
                for row in history.event_executions
            )
            candidate = _replace_history(compiled, prewrite_plan=plan, event_executions=event_outcomes)
        return real_query(candidate, *args, **kwargs)

    monkeypatch.setattr(timeline, "materialize_verified_parent_pit_ex", query)
    with pytest.raises(
        timeline.VerifiedTimelineCompilationRefusal,
        match="original_consumed_order"
        if attack == "coherent_order"
        else "event_original"
        if attack == "coherent_event_context"
        else "original_plan_event_witness|event_application"
        if attack == "coherent_event_flag"
        else "original_plan_operation_witness"
        if attack == "plan_effective"
        else "immediate_prestate",
    ):
        _honest_ordinary_run(monkeypatch, mode="legal_pit")
    assert reached == [attack]


def _coherent_metadata_substitution(compiled: VerifiedTimelineCompilation, attack: str) -> VerifiedTimelineCompilation:
    first = compiled.execution_account.operation_executions[0]
    old = first.deltas[0].version

    def changed(version: Any) -> Any:
        if attack == "source_title":
            return replace(version, source=replace(version.source, title="foreign retained title"))
        if attack == "sequence":
            return replace(version, operation_sequence=version.operation_sequence + 9)
        origin = version.replay_origin
        assert type(origin) is ProvisionWriteOrigin
        return replace(
            version,
            replay_origin=replace(origin, op_id="foreign-op" if attack == "op_id" else origin.op_id, _seal=None),
        )

    mutated = changed(old)
    assert timeline._provision_version_root(mutated) == timeline._provision_version_root(old)
    root = timeline._provision_version_root(old)
    timelines = MappingProxyType(
        {
            address: replace(
                value,
                versions=tuple(
                    changed(version) if timeline._provision_version_root(version) == root else version
                    for version in value.versions
                ),
            )
            for address, value in compiled.timelines.items()
        }
    )
    rows = tuple(
        replace(row, initial_version=changed(row.initial_version), final_version=changed(row.final_version))
        if type(row.producer) is OperationVersionProducer and row.producer.input_occurrence_ref == first.occurrence_ref
        else row
        for row in compiled.finish_bundle.produced_version_population.rows
    )
    finish = replace(
        compiled.finish_bundle,
        timelines=timelines,
        produced_version_population=replace(compiled.finish_bundle.produced_version_population, rows=rows),
    )
    # Reseal all candidate-carried pointers coherently. The independently held
    # original and existing frozen roots remain unchanged.
    assert compiled.parent_output_binding is not None
    parent = replace(compiled.parent_output_binding, finish_bundle=finish, returned_timelines=timelines)
    history = replace(
        compiled.execution_account,
        operation_executions=(
            replace(first, deltas=(replace(first.deltas[0], version=mutated),)),
            *compiled.execution_account.operation_executions[1:],
        ),
    )
    candidate = copy.copy(compiled)
    object.__setattr__(candidate, "finish_bundle", finish)
    object.__setattr__(candidate, "parent_output_binding", parent)
    object.__setattr__(candidate, "execution_account", history)
    return candidate


@pytest.mark.parametrize("attack", ("source_title", "sequence", "op_id", "seal"))
def test_actual_fi_query_rejects_full_metadata_substitution_despite_same_old_roots(
    monkeypatch: pytest.MonkeyPatch, attack: str
) -> None:
    _permit_synthetic_parent_query_setup(monkeypatch)
    real_query = timeline.materialize_verified_parent_pit_ex
    reached = []

    def query(compiled: VerifiedTimelineCompilation, *args: Any, **kwargs: Any) -> Any:
        reached.append(attack)
        candidate = _coherent_metadata_substitution(compiled, attack)
        assert candidate.frozen_output_product.root_inventory == compiled.frozen_output_product.root_inventory
        return real_query(candidate, *args, **kwargs)

    monkeypatch.setattr(timeline, "materialize_verified_parent_pit_ex", query)
    with pytest.raises(timeline.VerifiedTimelineCompilationRefusal, match="original_metadata|original_origin"):
        _honest_ordinary_run(monkeypatch, mode="legal_pit")
    assert reached == [attack]


def test_prestate_guard_is_live_at_actual_materialization_consumer(monkeypatch: pytest.MonkeyPatch) -> None:
    _permit_synthetic_parent_query_setup(monkeypatch)
    real_query = timeline.materialize_verified_parent_pit_ex
    real_materializer = timeline._materialize_pit_ex_captured
    observed = []

    def query(compiled: VerifiedTimelineCompilation, *args: Any, **kwargs: Any) -> Any:
        first, second = compiled.execution_account.operation_executions
        return real_query(
            _replace_history(compiled, operation_executions=(first, replace(second, prestate=first.prestate))),
            *args,
            **kwargs,
        )

    def materializer(*args: Any, **kwargs: Any) -> Any:
        deltas = kwargs["version_deltas"]
        assert type(deltas) is tuple
        assert all(not hasattr(row, "execution") for row in deltas)
        observed.append(True)
        return real_materializer(*args, **kwargs)

    monkeypatch.setattr(
        "lawvm.core.timeline_occurrence.check_original_append_only_timeline_prestates", lambda *args, **kwargs: ()
    )
    monkeypatch.setattr(timeline, "materialize_verified_parent_pit_ex", query)
    monkeypatch.setattr(timeline, "_materialize_pit_ex_captured", materializer)
    _honest_ordinary_run(monkeypatch, mode="legal_pit")
    assert observed == [True]


def test_failed_outcome_cannot_disappear_from_flat_history() -> None:
    from tests.test_timeline_input_occurrence_ref import _flat_execution_history

    history = _flat_execution_history(missing_payload=True)
    # The closed original population remains the denominator even when a
    # construction returns no version. A missing terminal is not an empty op.
    with pytest.raises(ValueError, match="conserve"):
        replace(history, operation_executions=())
    assert history.operation_executions[0].disposition is TimelineVersionExecutionDisposition.FAILED_MISSING_PAYLOAD
    assert history.operation_executions[0].issues[0].kind == "missing_replace_payload"
    assert history.operation_executions[0].deltas == ()


@dataclass(frozen=True)
class _CorePrefixWitness:
    """Unit scope: exact Core invocation, not parent/source qualification."""

    base: IRStatute
    compiled: TimelineCompilationResult
    original: TimelineParentCompilerInputRelation


def _core_prefix_witness(
    *,
    dates: tuple[str, ...] = ("2024-01-01", "2027-01-01"),
    reverse_events: bool = False,
    missing_second_payload: bool = False,
    insert: bool = False,
    extra_event: bool = False,
    target: LegalAddress | None = None,
    base_date: str = "2000-01-01",
    base_enacted_date: str = "2000-01-01",
    label_norm: Any = None,
    standalone_event: bool = False,
    base_kind: str = "section",
    first_repeals: bool = False,
) -> _CorePrefixWitness:
    from lawvm.core.branch_authority import DEFAULT_ENACTED_CONTEXT
    from lawvm.core.ir import IRNode, LegalAddress, LegalOperation
    from lawvm.core.provenance import OperationSource
    from lawvm.core.promotion_chain_carriers.state_snapshot import ImmutableIRStateSnapshot
    from lawvm.core.semantic_types import IRNodeKind, StructuralAction
    from lawvm.core.temporal import (
        FIXED_DATE_KIND,
        ActivationRule,
        TemporalEvent,
        TemporalEventBindingMode,
        TemporalScope,
    )
    from lawvm.core.timeline_results import (
        TimelineParentInputOccurrenceDisposition,
        TimelineParentOperationInputOccurrence,
        TimelineParentTemporalEventInputOccurrence,
    )

    address = target or LegalAddress(path=((base_kind, "1"),))
    base = IRStatute(
        statute_id="test/prefix",
        title="Prefix",
        body=IRNode(
            kind=IRNodeKind.BODY,
            children=() if insert else (IRNode(kind=IRNodeKind(base_kind), label="1", text="base"),),
        ),
    )
    operations = []
    events = []
    for coordinate, date in enumerate(dates):
        source = OperationSource(
            statute_id=f"test/source-{coordinate}",
            title=f"Source {coordinate}",
            raw_text="original source witness",
            effective=date,
        )
        group = f"prefix-{coordinate}"
        repeal = first_repeals and coordinate == 0
        operations.append(
            LegalOperation(
                op_id=f"prefix-op-{coordinate}",
                sequence=coordinate + 1,
                action=(
                    StructuralAction.REPEAL if repeal
                    else StructuralAction.INSERT if insert
                    else StructuralAction.REPLACE
                ),
                target=address,
                payload=None
                if repeal or (missing_second_payload and coordinate == 1)
                else IRNode(
                    kind=IRNodeKind(base_kind),
                    label="1",
                    attrs={"rich": "kept"},
                    children=(IRNode(kind=IRNodeKind.CONTENT, text=f"value-{coordinate}"),),
                ),
                source=source,
                group_id=group,
                snapshot_ownership="complete_subtree" if coordinate == 0 else "sparse_overlay",
            )
        )
        events.append(
            TemporalEvent(
                event_id=f"prefix-date-{coordinate}",
                kind="commence",
                effective=date,
                activation_rule=ActivationRule(kind=FIXED_DATE_KIND, effective_date=date),
                scope=TemporalScope(target_statute=base.statute_id),
                group_id=group,
                source=source,
                binding_mode=TemporalEventBindingMode.OPERATION_GROUP,
            )
        )
    if extra_event:
        events.append(replace(events[0], event_id="extra-original-event", group_id="unmatched-original-group"))
    if standalone_event:
        events.append(
            replace(
                events[0],
                event_id="standalone-expiry",
                kind="expire",
                effective="",
                expires="2030-01-01",
                activation_rule=None,
                binding_mode=TemporalEventBindingMode.SCOPE_STANDALONE,
            )
        )
    if reverse_events:
        events.reverse()
    original_operations, original_events = tuple(operations), tuple(events)
    original = TimelineParentCompilerInputRelation(
        source_operations=original_operations,
        operations_before_preparation=original_operations,
        prepared_operations=original_operations,
        operation_occurrences=tuple(
            TimelineParentOperationInputOccurrence(
                source_terminal_index=coordinate,
                source_occurrence_index=0,
                prepared_occurrence_index=coordinate,
                source_operation=operation,
                prepared_operation=operation,
                disposition=TimelineParentInputOccurrenceDisposition.FORWARDED_UNCHANGED,
                rule_id="",
            )
            for coordinate, operation in enumerate(original_operations)
        ),
        temporal_events_before_preparation=original_events,
        prepared_temporal_events=original_events,
        temporal_event_occurrences=tuple(
            TimelineParentTemporalEventInputOccurrence(
                source_terminal_index=coordinate,
                source_occurrence_index=0,
                prepared_occurrence_index=coordinate,
                source_event=event,
                prepared_event=event,
                disposition=TimelineParentInputOccurrenceDisposition.FORWARDED_UNCHANGED,
            )
            for coordinate, event in enumerate(original_events)
        ),
        migrations_before_preparation=(),
        prepared_migrations=(),
        migration_occurrences=(),
        base_state=ImmutableIRStateSnapshot(exclusively_owned_root=copy.deepcopy(base.body)),
        base_date=base_date,
        base_enacted_date=base_enacted_date,
        authority_context=DEFAULT_ENACTED_CONTEXT,
        authorizations=(),
        label_normalization_policy_id=None,
    )
    compiled = timeline.compile_timelines_ex(
        base,
        list(original_operations),
        temporal_events=original_events,
        base_date=base_date,
        base_enacted_date=base_enacted_date,
        include_plan=True,
        label_norm=label_norm,
    )
    return _CorePrefixWitness(base=base, compiled=compiled, original=original)


def _check_core_prefix(witness: _CorePrefixWitness, history: Any = None) -> tuple[str, ...] | None:
    from lawvm.core.timeline_occurrence import check_original_append_only_timeline_prestates

    assert witness.compiled.finish_bundle is not None
    assert witness.compiled.version_index_account is not None
    return check_original_append_only_timeline_prestates(
        history or witness.compiled.version_index_account.execution_account,
        witness.compiled.finish_bundle,
        witness.original,
        base=witness.base,
        label_norm=None,
    )


@pytest.mark.parametrize(
    "dates,reverse_events",
    [(("2024-01-01", "2027-01-01"), False), (("2024-01-01", "2027-01-01"), True), (("2027-01-01", "2024-01-01"), True)],
)
def test_original_dates_and_event_coordinates_admit_valid_varied_order(
    dates: tuple[str, ...], reverse_events: bool
) -> None:
    witness = _core_prefix_witness(dates=dates, reverse_events=reverse_events)
    assert _check_core_prefix(witness) == ()
    assert witness.compiled.version_index_account is not None
    history = witness.compiled.version_index_account.execution_account
    assert [row.occurrence_ref.occurrence_coordinate for row in history.operation_executions] == sorted(
        range(2), key=lambda coordinate: dates[coordinate]
    )
    version_counts = []
    for row in history.operation_executions:
        assert type(row.prestate) is TimelinePrestatePrefix
        version_counts.append(row.prestate.version_count)
    assert version_counts == [1, 2]


def test_actual_failed_zero_output_is_distinct_from_a_coherently_substituted_skip() -> None:
    witness = _core_prefix_witness(missing_second_payload=True)
    assert _check_core_prefix(witness) == ()
    assert witness.compiled.version_index_account is not None
    history = witness.compiled.version_index_account.execution_account
    first, failed = history.operation_executions
    assert failed.disposition is TimelineVersionExecutionDisposition.FAILED_MISSING_PAYLOAD
    assert failed.deltas == () and failed.issues[0].kind == "missing_replace_payload"
    candidate = replace(
        history,
        operation_executions=(
            first,
            replace(
                failed, disposition=TimelineVersionExecutionDisposition.SKIPPED_PREWRITE, issues=(), fold_issues=()
            ),
        ),
    )
    result = _check_core_prefix(witness, candidate)
    assert result is not None
    assert "actual_failed_outcome" in result
    with pytest.raises(ValueError, match="conserve"):
        replace(history, operation_executions=(first,))


def test_absent_insert_prestate_does_not_mean_an_empty_existing_locus() -> None:
    witness = _core_prefix_witness(insert=True)
    assert _check_core_prefix(witness) == ()
    assert witness.compiled.version_index_account is not None
    history = witness.compiled.version_index_account.execution_account
    first, second = history.operation_executions
    assert first.prestate is None
    assert len(_prestate_versions(second.prestate)) == 1
    assert first.write_address is not None
    candidate = replace(
        history, operation_executions=(replace(first, prestate=ProvisionTimeline(address=first.write_address)), second)
    )
    result = _check_core_prefix(witness, candidate)
    assert result is not None
    assert "immediate_prestate" in result


@pytest.mark.parametrize("extra_event,tied", [(True, False), (False, True)])
def test_whole_original_population_can_make_prefix_proof_nonqualified(extra_event: bool, tied: bool) -> None:
    witness = _core_prefix_witness(
        extra_event=extra_event, dates=("2024-01-01", "2024-01-01") if tied else ("2024-01-01", "2027-01-01")
    )
    assert _check_core_prefix(witness) is None
    assert witness.compiled.version_index_account is not None
    history = witness.compiled.version_index_account.execution_account
    assert len(history.original_temporal_events) == len(history.event_executions) == (3 if extra_event else 2)
    assert len(history.original_operations) == len(history.operation_executions) == 2


def test_prefix_checker_does_not_call_order_binding_execution_or_query_producers(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    witness = _core_prefix_witness()

    def forbidden(*args: Any, **kwargs: Any) -> Any:
        pytest.fail("independent original-prefix checker called a disputed producer")

    monkeypatch.setattr(timeline, "_write_admitted_timelines", forbidden)
    monkeypatch.setattr(timeline, "execute_timeline_version", forbidden)
    monkeypatch.setattr(timeline, "materialize_pit_ex", forbidden)
    monkeypatch.setattr("lawvm.core.timeline_temporal_events.build_temporal_event_selection_account", forbidden)
    monkeypatch.setattr("lawvm.core.timeline_occurrence.bind_timeline_named_source_target", forbidden)
    assert _check_core_prefix(witness) == ()


@pytest.mark.parametrize(
    "variant",
    ("missing_target_and_payload", "facet", "normalized_target", "root_alias", "tied_base_late_enactment"),
)
def test_honest_unsupported_original_family_keeps_its_actual_serving_outcome(variant: str) -> None:
    from lawvm.core.semantic_types import FacetKind
    from lawvm.core.statute_tree_paths import STATUTE_SUPPLEMENTS_ROOT_LABEL

    options: dict[str, Any] = {}
    expected_issue = None
    if variant == "missing_target_and_payload":
        options.update(target=LegalAddress(path=(("section", "2"),)), missing_second_payload=True)
        expected_issue = "missing_replace_target"
    elif variant == "facet":
        options["target"] = LegalAddress(path=(("section", "1"),), special=FacetKind.FOOTNOTE)
        expected_issue = "unsupported_facet_target"
    elif variant == "root_alias":
        options.update(
            base_kind="schedule", target=LegalAddress(path=(("schedule", "1"),), root=STATUTE_SUPPLEMENTS_ROOT_LABEL)
        )
    elif variant == "normalized_target":
        options.update(
            target=LegalAddress(path=(("section", "01"),)), label_norm=lambda label: label.lstrip("0") or "0"
        )
    else:
        options["base_date"] = "2024-01-01"
        options["base_enacted_date"] = "2030-01-01"
    witness = _core_prefix_witness(**options)
    assert _check_core_prefix(witness) is None
    assert witness.compiled.version_index_account is not None
    history = witness.compiled.version_index_account.execution_account
    assert len(history.operation_executions) == len(history.original_operations) == 2
    if expected_issue:
        assert all(
            row.disposition is TimelineVersionExecutionDisposition.SKIPPED_PREWRITE
            for row in history.operation_executions
        )
        assert all(
            any(issue.kind == expected_issue for issue in row.fold_issues) for row in history.operation_executions
        )
    else:
        assert all(
            row.disposition is TimelineVersionExecutionDisposition.EXECUTED for row in history.operation_executions
        )
        assert all(type(row.prestate) is ProvisionTimeline for row in history.operation_executions)


def test_original_prefix_remains_checkable_after_an_exact_slot_is_repealed() -> None:
    witness = _core_prefix_witness(first_repeals=True, reverse_events=True)
    assert _check_core_prefix(witness) == ()
    assert witness.compiled.version_index_account is not None
    history = witness.compiled.version_index_account.execution_account
    first, second = history.operation_executions
    assert first.disposition is TimelineVersionExecutionDisposition.EXECUTED
    assert second.disposition is TimelineVersionExecutionDisposition.SKIPPED_PREWRITE
    assert type(second.prestate) is TimelinePrestatePrefix
    assert second.prestate.version_count == 2
    assert [issue.rule_id for issue in second.fold_issues] == ["timeline.missing_replace_target"]
    wrong_prefix = replace(second.prestate, version_count=1)
    assert _check_core_prefix(witness, replace(
        history, operation_executions=(first, replace(second, prestate=wrong_prefix)),
    )) == ("immediate_prestate",)


def test_replace_before_actual_base_commencement_has_no_eligible_input() -> None:
    witness = _core_prefix_witness(base_date="2025-01-01", base_enacted_date="2030-01-01")
    assert _check_core_prefix(witness) is None
    assert witness.compiled.version_index_account is not None
    first, second = witness.compiled.version_index_account.execution_account.operation_executions
    assert first.disposition is TimelineVersionExecutionDisposition.SKIPPED_PREWRITE
    assert [issue.rule_id for issue in first.fold_issues] == ["timeline.missing_replace_target"]
    assert second.disposition is TimelineVersionExecutionDisposition.EXECUTED
    address = LegalAddress(path=(("section", "1"),))
    assert timeline.select_active_version_ex(
        witness.compiled.timelines[address], "2024-01-01",
    ).selection_status == "absent"
    for day, expected in (
        ("2024-01-01", ("base",)), ("2025-01-01", ("base",)), ("2027-01-01", ("value-1",)),
    ):
        selected = timeline.materialize_compiled_pit_ex(witness.compiled, day, base=witness.base)
        assert tuple(irnode_to_text(node) for node in selected.statute.body.children) == expected


@pytest.mark.parametrize("size", (8, 16, 32, 64))
def test_shared_prefix_retention_and_receiver_visits_grow_linearly(monkeypatch: pytest.MonkeyPatch, size: int) -> None:
    import datetime
    from lawvm.core.ir import ProvisionVersion

    dates = tuple((datetime.date(2024, 1, 1) + datetime.timedelta(days=n)).isoformat() for n in range(size))
    witness = _core_prefix_witness(dates=dates)
    assert witness.compiled.version_index_account is not None
    history = witness.compiled.version_index_account.execution_account
    assert all(type(row.prestate) is TimelinePrestatePrefix for row in history.operation_executions)
    shared = {}
    for row in history.operation_executions:
        assert type(row.prestate) is TimelinePrestatePrefix
        shared[id(row.prestate.history)] = row.prestate.history
    assert len(shared) == 1
    assert sum(len(value.versions) for value in shared.values()) == size + 1
    version_counts = []
    for row in history.operation_executions:
        assert type(row.prestate) is TimelinePrestatePrefix
        version_counts.append(row.prestate.version_count)
    assert version_counts == list(range(1, size + 1))
    visits = 0
    original = ProvisionVersion.__eq__

    def measured(left: Any, right: Any) -> bool:
        nonlocal visits
        visits += 1
        return original(left, right)

    monkeypatch.setattr(ProvisionVersion, "__eq__", measured)
    assert _check_core_prefix(witness) == ()
    assert visits <= 5 * size + 10


@pytest.mark.parametrize(
    "attack",
    (
        "selected_event_excluded",
        "foreign_standalone_application",
        "missing_standalone_application",
        "coherent_exclusion",
    ),
)
def test_actual_fi_receiver_rejects_contradictory_event_outcome_on_nonqualified_trace(
    monkeypatch: pytest.MonkeyPatch, attack: str
) -> None:
    from tests import test_fi_checked_transition_history_ingress_check as fixtures

    _permit_synthetic_parent_query_setup(monkeypatch)
    monkeypatch.setattr(
        fixtures,
        "SYNTHETIC_PARENT_CHAPTER_BRIDGE_SOURCE_BYTES",
        fixtures.SYNTHETIC_PARENT_CHAPTER_BRIDGE_SOURCE_BYTES.replace(b"tammikuuta 2027", b"tammikuuta 2024"),
    )
    witness = _core_prefix_witness(standalone_event=True)
    assert witness.compiled.finish_bundle is not None
    foreign = (
        witness.compiled.finish_bundle.standalone_event_applications[0]
        if attack == "foreign_standalone_application"
        else None
    )
    real_query = timeline.materialize_verified_parent_pit_ex
    reached = []

    def query(compiled: VerifiedTimelineCompilation, *args: Any, **kwargs: Any) -> Any:
        reached.append(True)
        history = compiled.execution_account
        event_index = 0
        row = copy.copy(history.event_executions[event_index])
        if attack in {"selected_event_excluded", "coherent_exclusion"}:
            object.__setattr__(row, "disposition", TimelineVersionExecutionDisposition.SKIPPED_EXCLUDED)
        elif attack == "foreign_standalone_application":
            object.__setattr__(row, "event_application", foreign)
        else:
            object.__setattr__(row, "event_application", None)
        forged = copy.copy(history)
        if attack == "missing_standalone_application":
            assert row.plan_occurrence is not None
            changed_event = replace(row.plan_occurrence, standalone=True)
            object.__setattr__(row, "plan_occurrence", changed_event)
            object.__setattr__(
                forged,
                "prewrite_plan",
                replace(history.prewrite_plan, events=(changed_event, *history.prewrite_plan.events[1:])),
            )
        if attack == "coherent_exclusion":
            assert row.plan_occurrence is not None
            changed_event = replace(row.plan_occurrence, excluded_authority_context=True)
            object.__setattr__(row, "plan_occurrence", changed_event)
            object.__setattr__(
                forged,
                "prewrite_plan",
                replace(history.prewrite_plan, events=(changed_event, *history.prewrite_plan.events[1:])),
            )
        event_executions = tuple(
            row if index == event_index else candidate
            for index, candidate in enumerate(history.event_executions)
        )
        object.__setattr__(forged, "event_executions", event_executions)
        candidate = copy.copy(compiled)
        object.__setattr__(candidate, "execution_account", forged)
        return real_query(candidate, *args, **kwargs)

    monkeypatch.setattr(timeline, "materialize_verified_parent_pit_ex", query)
    with pytest.raises(ValueError, match="event .*contradicts|event_original|event_application"):
        _honest_ordinary_run(monkeypatch, mode="legal_pit")
    assert reached == [True]


@pytest.mark.parametrize("coherent_population", (False, True))
@pytest.mark.parametrize("tied", (False, True))
def test_uncommitted_diagnostics_cannot_enter_modern_serving_view(
    monkeypatch: pytest.MonkeyPatch, coherent_population: bool, tied: bool
) -> None:
    from lawvm.core.timeline_results import TimelineIssue
    from tests import test_fi_checked_transition_history_ingress_check as fixtures

    _permit_synthetic_parent_query_setup(monkeypatch)
    if tied:
        monkeypatch.setattr(
            fixtures,
            "SYNTHETIC_PARENT_CHAPTER_BRIDGE_SOURCE_BYTES",
            fixtures.SYNTHETIC_PARENT_CHAPTER_BRIDGE_SOURCE_BYTES.replace(b"tammikuuta 2027", b"tammikuuta 2024"),
        )
    real_query, real_pit = timeline.materialize_verified_parent_pit_ex, timeline._materialize_pit_ex_captured
    observed = []

    def query(compiled: VerifiedTimelineCompilation, *args: Any, **kwargs: Any) -> Any:
        row = compiled.execution_account.operation_executions[0]
        fake = TimelineIssue(
            kind="empty_same_day_interval" if coherent_population else "missing_replace_target",
            message="uncommitted substituted diagnostic",
            address=row.write_address,
            source_statute="foreign/work",
        )
        candidate = _replace_history(
            compiled,
            operation_executions=(
                replace(row, fold_issues=(fake,)),
                *compiled.execution_account.operation_executions[1:],
            ),
        )
        if coherent_population:
            object.__setattr__(candidate, "issues", (*compiled.issues, fake))
        return real_query(candidate, *args, **kwargs)

    def materializer(*args: Any, **kwargs: Any) -> Any:
        deltas = kwargs["version_deltas"]
        assert type(deltas) is tuple
        assert all(
            not hasattr(delta, "execution") and not hasattr(delta, "issues") and not hasattr(delta, "fold_issues")
            for delta in deltas
        )
        observed.append(tuple(delta.version.effective for delta in deltas))
        return real_pit(*args, **kwargs)

    monkeypatch.setattr(timeline, "materialize_verified_parent_pit_ex", query)
    monkeypatch.setattr(timeline, "_materialize_pit_ex_captured", materializer)
    run, *_ = _honest_ordinary_run(monkeypatch, mode="legal_pit")
    assert observed == [("2024-01-01", "2024-01-01" if tied else "2027-01-01")]
    assert run.replay_result.products.materialization_stage is not None


def test_failure_reason_cannot_be_changed_to_another_action_or_source() -> None:
    witness = _core_prefix_witness(missing_second_payload=True)
    assert witness.compiled.version_index_account is not None
    history = witness.compiled.version_index_account.execution_account
    first, failed = history.operation_executions
    forged = copy.copy(failed)
    object.__setattr__(
        forged,
        "issues",
        (
            replace(
                failed.issues[0], kind="missing_insert_payload", source_statute="foreign/work", message="foreign reason"
            ),
        ),
    )
    candidate = copy.copy(history)
    object.__setattr__(candidate, "operation_executions", (first, forged))
    with pytest.raises(ValueError, match="construction failure differs"):
        type(history).__post_init__(candidate)
    result = _check_core_prefix(witness, candidate)
    assert result is not None
    assert "actual_failed_outcome" in result


def test_original_event_exclusion_check_is_live_at_actual_fi_consumer(monkeypatch: pytest.MonkeyPatch) -> None:
    from tests import test_fi_checked_transition_history_ingress_check as fixtures

    _permit_synthetic_parent_query_setup(monkeypatch)
    monkeypatch.setattr(
        fixtures,
        "SYNTHETIC_PARENT_CHAPTER_BRIDGE_SOURCE_BYTES",
        fixtures.SYNTHETIC_PARENT_CHAPTER_BRIDGE_SOURCE_BYTES.replace(b"tammikuuta 2027", b"tammikuuta 2024"),
    )
    real_query, real_pit = timeline.materialize_verified_parent_pit_ex, timeline._materialize_pit_ex_captured
    observed = []

    def query(compiled: VerifiedTimelineCompilation, *args: Any, **kwargs: Any) -> Any:
        history = compiled.execution_account
        event = history.event_executions[0]
        assert event.plan_occurrence is not None
        changed = replace(event.plan_occurrence, excluded_authority_context=True)
        candidate = _replace_history(
            compiled,
            prewrite_plan=replace(history.prewrite_plan, events=(changed, *history.prewrite_plan.events[1:])),
            event_executions=(
                replace(
                    event, plan_occurrence=changed, disposition=TimelineVersionExecutionDisposition.SKIPPED_EXCLUDED
                ),
                *history.event_executions[1:],
            ),
        )
        return real_query(candidate, *args, **kwargs)

    def materializer(*args: Any, **kwargs: Any) -> Any:
        observed.append(True)
        return real_pit(*args, **kwargs)

    monkeypatch.setattr(timeline, "_require_original_timeline_execution", lambda *args, **kwargs: None)
    monkeypatch.setattr(timeline, "materialize_verified_parent_pit_ex", query)
    monkeypatch.setattr(timeline, "_materialize_pit_ex_captured", materializer)
    _honest_ordinary_run(monkeypatch, mode="legal_pit")
    assert observed == [True]


def test_explicit_legacy_view_retains_raw_failure_diagnostics() -> None:
    witness = _core_prefix_witness(missing_second_payload=True)
    legacy = witness.compiled.version_index_account
    assert legacy is not None
    failed = legacy.operation_items[1].execution
    assert legacy.execution_account.operation_executions[1] is failed
    assert failed.disposition is TimelineVersionExecutionDisposition.FAILED_MISSING_PAYLOAD
    assert failed.fold_issues[0].kind == "missing_replace_payload"
    assert failed.issues[0].kind == "missing_replace_payload"


@pytest.mark.parametrize("mutation,disable_shape", [
    ("honest", False),
    ("operation_coordinate", False), ("operation_coordinate", True),
    ("event_coordinate", False), ("event_coordinate", True),
    ("foreign_id_subclass", False), ("foreign_id_subclass", True),
    ("operation_sequence", False), ("event_selected", False),
    ("selected_reference", False), ("cited_reference", False),
    ("missing_members", False), ("missing_reference_id", False),
    ("identity_schema", False), ("effective_subclass", False),
    ("branch_subclass", False), ("missing_event_id", False),
])
def test_imported_query_receives_incumbent_atoms_before_equality_or_indexing(
    monkeypatch: pytest.MonkeyPatch, mutation: str, disable_shape: bool,
) -> None:
    """Transport bypasses constructors; only the deciding shape guard is disabled."""
    from lawvm.core.timeline_plan import IncumbentPrewritePlan

    equality_calls: list[str] = []

    class ForeignText(str):
        def __eq__(self, other: object) -> bool:
            equality_calls.append(str(self))
            return True

        __hash__ = str.__hash__

    _permit_synthetic_parent_query_setup(monkeypatch)
    real_query = timeline.materialize_verified_parent_pit_ex
    received: list[str] = []

    def query(compiled: VerifiedTimelineCompilation, *args: Any, **kwargs: Any) -> Any:
        history = copy.copy(compiled.execution_account)
        plan = copy.copy(history.prewrite_plan)
        old_member = plan.operation_members[0]
        info = copy.copy(old_member.info)
        reference = copy.copy(info.reference)
        if mutation in {"operation_coordinate", "operation_sequence", "foreign_id_subclass", "missing_reference_id"}:
            if mutation == "operation_coordinate":
                object.__setattr__(reference, "occurrence_index", False)
            elif mutation == "operation_sequence":
                object.__setattr__(reference, "sequence", False)
            elif mutation == "foreign_id_subclass":
                object.__setattr__(reference, "operation_id", ForeignText("foreign-operation"))
            else:
                object.__delattr__(reference, "operation_id")
            object.__setattr__(info, "reference", reference)
        elif mutation == "identity_schema":
            identity = copy.copy(reference.identity)
            object.__setattr__(identity, "identity_schema", ForeignText("foreign-schema"))
            object.__setattr__(reference, "identity", identity)
            object.__setattr__(info, "reference", reference)
        elif mutation == "effective_subclass":
            object.__setattr__(info, "effective", ForeignText("foreign-effective"))
        elif mutation == "branch_subclass":
            context = copy.copy(info.authority_context)
            object.__setattr__(context, "authority_layer", ForeignText("foreign-authority"))
            object.__setattr__(info, "authority_context", context)
        dependency = copy.copy(old_member.dependency)
        object.__setattr__(dependency, "dependent", info.reference)
        if mutation == "cited_reference":
            cited = copy.copy(reference)
            object.__setattr__(cited, "occurrence_index", False)
            object.__setattr__(dependency, "cited", (cited,))
        member = copy.copy(old_member)
        object.__setattr__(member, "info", info)
        object.__setattr__(member, "dependency", dependency)
        object.__setattr__(plan, "operation_members", (member, *plan.operation_members[1:]))
        order = tuple(info.reference if row is old_member.info.reference else row for row in plan.selected_operation_order)
        if mutation == "selected_reference":
            selected = copy.copy(order[0])
            object.__setattr__(selected, "occurrence_index", False)
            order = (selected, *order[1:])
        object.__setattr__(plan, "selected_operation_order", order)
        operations = []
        for outcome in history.operation_executions:
            changed = copy.copy(outcome)
            if outcome.plan_occurrence is old_member.info:
                object.__setattr__(changed, "plan_occurrence", info)
            operations.append(changed)
        object.__setattr__(history, "operation_executions", tuple(operations))
        if mutation in {"event_coordinate", "event_selected", "missing_event_id"}:
            old_event = plan.events[0]
            event = copy.copy(old_event)
            if mutation == "event_coordinate":
                object.__setattr__(event, "occurrence_coordinate", False)
            elif mutation == "event_selected":
                object.__setattr__(event, "selected", int(event.selected))
            else:
                object.__delattr__(event, "event_id")
            object.__setattr__(plan, "events", (event, *plan.events[1:]))
            event_outcomes = []
            for outcome in history.event_executions:
                changed = copy.copy(outcome)
                if outcome.plan_occurrence is old_event:
                    object.__setattr__(changed, "plan_occurrence", event)
                event_outcomes.append(changed)
            object.__setattr__(history, "event_executions", tuple(event_outcomes))
        if mutation == "missing_members":
            object.__delattr__(plan, "operation_members")
        object.__setattr__(history, "prewrite_plan", plan)
        candidate = copy.copy(compiled)
        object.__setattr__(candidate, "execution_account", history)
        if disable_shape:
            monkeypatch.setattr(IncumbentPrewritePlan, "_require_atomic_shape", lambda self: None)
        value = real_query(candidate, *args, **kwargs)
        received.append(value.materialization_status)
        return value

    monkeypatch.setattr(timeline, "materialize_verified_parent_pit_ex", query)
    if mutation == "honest" or disable_shape:
        _honest_ordinary_run(monkeypatch, mode="legal_pit")
        assert received == ["degraded_timeline_issues"]
        if mutation == "foreign_id_subclass":
            assert equality_calls  # The disabled guard exposes the original receiving failure.
    else:
        with pytest.raises((TypeError, ValueError, AttributeError)) as caught:
            _honest_ordinary_run(monkeypatch, mode="legal_pit")
        expected = {
            "operation_coordinate": "occurrence_index must be a non-negative int",
            "event_coordinate": "occurrence_coordinate must be a non-negative int",
            "foreign_id_subclass": "operation_id must be a string",
            "operation_sequence": "sequence must be a non-negative int",
            "event_selected": "selected must be bool",
            "selected_reference": "occurrence_index must be a non-negative int",
            "cited_reference": "occurrence_index must be a non-negative int",
            "missing_members": "operation_members",
            "missing_reference_id": "operation_id",
            "identity_schema": "identity_schema must be a string",
            "effective_subclass": "effective must be a string",
            "branch_subclass": "incumbent branch field must be a string",
            "missing_event_id": "event_id",
        }[mutation]
        assert expected in str(caught.value)
        assert received == []
    if not disable_shape:
        assert equality_calls == []
