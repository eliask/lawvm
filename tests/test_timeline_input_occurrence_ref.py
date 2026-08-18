"""Occurrence-coordinate identity for timeline input populations."""

from __future__ import annotations

import copy
import os

import pytest

from lawvm.core.timeline_occurrence import (
    TimelineInputOccurrenceRef,
    TimelineInputPopulationKind,
    assign_timeline_input_occurrence_refs,
    bind_timeline_input_occurrence,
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
