"""Occurrence-coordinate identity for timeline input populations."""

from __future__ import annotations

import copy
import os

import pytest

from lawvm.core.timeline_occurrence import (
    TimelineBindingSeedInput,
    TimelineInputOccurrenceRef,
    TimelineInputPopulationKind,
    assign_timeline_input_occurrence_refs,
    bind_timeline_input_occurrence,
    unique_timeline_input_occurrence_ref,
)


_ROOT_A = "sha256:" + ("ab" * 32)
_ROOT_B = "sha256:" + ("cd" * 32)


def test_equal_but_distinct_rows_keep_distinct_coordinates() -> None:
    left = {"label": "3"}
    right = {"label": "3"}
    assert left == right
    assert left is not right
    population = (left, right)
    first = bind_timeline_input_occurrence(
        input_account_root=_ROOT_A,
        population_kind=TimelineInputPopulationKind.OPERATION_ROW,
        population=population,
        occurrence_coordinate=0,
        occurrence=left,
    )
    second = bind_timeline_input_occurrence(
        input_account_root=_ROOT_A,
        population_kind=TimelineInputPopulationKind.OPERATION_ROW,
        population=population,
        occurrence_coordinate=1,
        occurrence=right,
    )
    assert first != second
    assert first.occurrence_coordinate == 0
    assert second.occurrence_coordinate == 1


def test_repeated_same_object_rows_keep_distinct_coordinates() -> None:
    row = {"label": "3"}
    population = (row, row)
    refs = assign_timeline_input_occurrence_refs(
        input_account_root=_ROOT_A,
        population_kind=TimelineInputPopulationKind.OPERATION_ROW,
        population=population,
        occurrences=population,
    )
    assert refs[0].occurrence_coordinate == 0
    assert refs[1].occurrence_coordinate == 1
    assert refs[0] != refs[1]


def test_deep_copy_is_not_the_original_occurrence() -> None:
    row = {"label": "3"}
    copied = copy.deepcopy(row)
    population = (row,)
    with pytest.raises(ValueError, match="does not identify"):
        bind_timeline_input_occurrence(
            input_account_root=_ROOT_A,
            population_kind=TimelineInputPopulationKind.OPERATION_ROW,
            population=population,
            occurrence_coordinate=0,
            occurrence=copied,
        )


def test_duplicate_events_and_wrong_root_or_coordinate_fail_loud() -> None:
    event = {"kind": "commence"}
    other = {"kind": "commence"}
    population = (event, other)
    bound = bind_timeline_input_occurrence(
        input_account_root=_ROOT_A,
        population_kind=TimelineInputPopulationKind.TEMPORAL_EVENT,
        population=population,
        occurrence_coordinate=0,
        occurrence=event,
    )
    assert bound.input_account_root == _ROOT_A
    with pytest.raises(ValueError, match="outside the input population"):
        bind_timeline_input_occurrence(
            input_account_root=_ROOT_A,
            population_kind=TimelineInputPopulationKind.TEMPORAL_EVENT,
            population=population,
            occurrence_coordinate=2,
            occurrence=event,
        )
    with pytest.raises(ValueError, match="does not identify"):
        bind_timeline_input_occurrence(
            input_account_root=_ROOT_A,
            population_kind=TimelineInputPopulationKind.TEMPORAL_EVENT,
            population=population,
            occurrence_coordinate=1,
            occurrence=event,
        )
    other_root = TimelineInputOccurrenceRef(
        input_account_root=_ROOT_B,
        population_kind=TimelineInputPopulationKind.TEMPORAL_EVENT,
        occurrence_coordinate=0,
    )
    assert bound != other_root


def test_hash_seed_stable_and_wire_has_no_object_id() -> None:
    row = object()
    ref = bind_timeline_input_occurrence(
        input_account_root=_ROOT_A,
        population_kind=TimelineInputPopulationKind.MIGRATION_EVENT,
        population=(row,),
        occurrence_coordinate=0,
        occurrence=row,
    )
    wire = ref.to_wire()
    assert wire == {
        "input_account_root": _ROOT_A,
        "population_kind": "migration_event",
        "occurrence_coordinate": 0,
        "replay_authorized": False,
    }
    assert str(id(row)) not in str(wire)
    assert os.environ.get("PYTHONHASHSEED") is None or ref.to_wire() == wire
    assert ref.authorizes_mutation is False
    assert ref.replay_authorized is False
    with pytest.raises(ValueError, match="fixed false"):
        TimelineInputOccurrenceRef(
            input_account_root=_ROOT_A,
            population_kind=TimelineInputPopulationKind.OPERATION_ROW,
            occurrence_coordinate=0,
            replay_authorized=True,
        )


def test_binding_seed_input_does_not_bind_or_seed() -> None:
    from lawvm.core.timeline_plan import TimelineCompilationPlan

    plan = TimelineCompilationPlan(
        input_account_root=_ROOT_A,
        observation_status="complete",
        declared_population_status="complete",
        identity_capture_status="complete",
        execution_observation_status="not_observed",
        operations=(),
        events=(),
        migrations=(),
        selected_operation_order=(),
        standalone_event_ids=(),
        dependencies=(),
    )
    seed_input = TimelineBindingSeedInput(
        prewrite_plan=plan,
        input_account_root=_ROOT_A,
        accepted_operation_refs=(),
        withheld_operation_refs=(),
        excluded_operation_refs=(),
        executable_event_refs=(),
        excluded_event_refs=(),
    )
    assert seed_input.authorizes_mutation is False
    assert seed_input.binds_targets is False
    assert seed_input.seeds_versions is False
    with pytest.raises(ValueError, match="fixed false"):
        TimelineBindingSeedInput(
            prewrite_plan=plan,
            input_account_root=_ROOT_A,
            accepted_operation_refs=(),
            withheld_operation_refs=(),
            excluded_operation_refs=(),
            executable_event_refs=(),
            excluded_event_refs=(),
            replay_authorized=True,
        )


def test_unique_occurrence_lookup_rejects_repeats_and_copies() -> None:
    row = {"label": "3"}
    other = {"label": "3"}
    unique = unique_timeline_input_occurrence_ref(
        input_account_root=_ROOT_A,
        population_kind=TimelineInputPopulationKind.OPERATION_ROW,
        population=(row, other),
        occurrence=row,
    )
    assert unique.occurrence_coordinate == 0
    with pytest.raises(ValueError, match="unique exact member"):
        unique_timeline_input_occurrence_ref(
            input_account_root=_ROOT_A,
            population_kind=TimelineInputPopulationKind.OPERATION_ROW,
            population=(row, row),
            occurrence=row,
        )
    with pytest.raises(ValueError, match="unique exact member"):
        unique_timeline_input_occurrence_ref(
            input_account_root=_ROOT_A,
            population_kind=TimelineInputPopulationKind.OPERATION_ROW,
            population=(row,),
            occurrence=copy.deepcopy(row),
        )


def test_compile_timelines_keeps_distinct_occurrence_indexes_and_event_membership() -> None:
    from lawvm.core.branch_authority import DRAFT_AUTHORITY
    from lawvm.core.ir import IRNode, IRStatute, LegalAddress, LegalOperation
    from lawvm.core.provenance import OperationSource
    from lawvm.core.semantic_types import IRNodeKind, StructuralAction
    from lawvm.core.temporal import TemporalEvent, TemporalScope
    from lawvm.core.timeline import compile_timelines_ex
    import inspect
    import lawvm.core.timeline as timeline_mod

    source = inspect.getsource(timeline_mod.compile_timelines)
    assert "row_occurrence_index_by_id" not in source
    assert "executable_event_ids" not in source
    assert "id(event)" not in source
    assert "id(row)" not in source

    first_address = LegalAddress(path=(("section", "1"),))
    second_address = LegalAddress(path=(("section", "2"),))
    base = IRStatute(
        statute_id="test/t1-occurrence-compile",
        title="T1 occurrence compile",
        body=IRNode(
            kind=IRNodeKind.BODY,
            children=(
                IRNode(kind=IRNodeKind.SECTION, label="1", text="old-1"),
                IRNode(kind=IRNodeKind.SECTION, label="2", text="old-2"),
            ),
        ),
    )
    first_op = LegalOperation(
        op_id="t1-op-1",
        sequence=0,
        action=StructuralAction.REPLACE,
        target=first_address,
        payload=IRNode(kind=IRNodeKind.SECTION, label="1", text="new-1"),
        source=OperationSource(statute_id="2024/t1", effective="2024-01-01"),
        group_id="t1-group",
    )
    second_op = LegalOperation(
        op_id="t1-op-2",
        sequence=1,
        action=StructuralAction.REPLACE,
        target=second_address,
        payload=IRNode(kind=IRNodeKind.SECTION, label="2", text="new-2"),
        source=OperationSource(statute_id="2024/t1", effective="2024-01-01"),
        group_id="t1-group",
    )
    enacted_event = TemporalEvent(
        event_id="t1-event-enacted",
        kind="commence",
        scope=TemporalScope(
            target_statute=base.statute_id,
            exact_addresses=(first_address, second_address),
        ),
        effective="2024-01-01",
        group_id="t1-group",
        source=OperationSource(statute_id="2024/t1", effective="2024-01-01"),
    )
    draft_event = TemporalEvent(
        event_id="t1-event-draft",
        kind="commence",
        scope=TemporalScope(
            target_statute=base.statute_id,
            exact_addresses=(second_address,),
        ),
        effective="2024-01-01",
        source=OperationSource(
            statute_id="2024/t1-draft",
            effective="2024-01-01",
            authority_layer=DRAFT_AUTHORITY,
            branch_id="draft-t1",
        ),
    )
    result = compile_timelines_ex(
        base,
        [first_op, second_op],
        temporal_events=(enacted_event, draft_event),
        include_plan=True,
    )
    assert result.timeline_plan is not None
    operations = {item.reference.operation_id: item for item in result.timeline_plan.operations}
    assert operations["t1-op-1"].reference.occurrence_index == 0
    assert operations["t1-op-2"].reference.occurrence_index == 1
    events = {item.event_id: item for item in result.timeline_plan.events}
    assert events["t1-event-enacted"].excluded_authority_context is False
    assert events["t1-event-draft"].excluded_authority_context is True
    binding_seed_inputs: list[TimelineBindingSeedInput] = []
    compile_timelines_ex(
        base,
        [first_op, second_op],
        temporal_events=(enacted_event, draft_event),
        binding_seed_input_out=binding_seed_inputs,
    )
    assert len(binding_seed_inputs) == 1
    seed_input = binding_seed_inputs[0]
    assert seed_input.binds_targets is False
    assert seed_input.seeds_versions is False
    assert tuple(
        ref.occurrence_coordinate for ref in seed_input.accepted_operation_refs
    ) == (0, 1)
    assert seed_input.excluded_operation_refs == ()
    assert tuple(
        ref.occurrence_coordinate for ref in seed_input.executable_event_refs
    ) == (0,)
    assert tuple(
        ref.occurrence_coordinate for ref in seed_input.excluded_event_refs
    ) == (1,)
    assert tuple(
        item.occurrence_index
        for item in result.timeline_plan.selected_operation_order
    ) == tuple(
        ref.occurrence_coordinate for ref in seed_input.accepted_operation_refs
    )
    assert result.timelines[first_address].versions[-1].content is not None
    assert result.timelines[first_address].versions[-1].content.text == "new-1"
    assert result.timelines[second_address].versions[-1].content is not None
    assert result.timelines[second_address].versions[-1].content.text == "new-2"
