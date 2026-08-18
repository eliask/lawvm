"""Immutable occurrence coordinates for timeline input populations.

This owner names one input-account occurrence.  It is not operation identity,
a planner, a history head, or a mutation permit.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from enum import StrEnum
from typing import TYPE_CHECKING, TypeVar

from lawvm.contracts import WireValue

if TYPE_CHECKING:
    from lawvm.core.timeline_plan import TimelineCompilationPlan


class TimelineInputPopulationKind(StrEnum):
    """Which input-account population an occurrence belongs to."""

    OPERATION_ROW = "operation_row"
    TEMPORAL_EVENT = "temporal_event"
    MIGRATION_EVENT = "migration_event"


_T = TypeVar("_T")


def _require_account_root(value: object) -> str:
    if type(value) is not str or not value.startswith("sha256:"):
        raise TypeError("input_account_root must be an exact sha256: root")
    digest = value.removeprefix("sha256:")
    if len(digest) != 64 or any(char not in "0123456789abcdef" for char in digest):
        raise ValueError("input_account_root must be a lowercase sha256 root")
    return value


@dataclass(frozen=True, slots=True)
class TimelineInputOccurrenceRef:
    """Exact input-account occurrence: root, population kind, coordinate.

    ``occurrence_coordinate`` is an accounting index in that population.  It
    is not intrinsic legal identity.  ``replay_authorized`` is fixed false.
    """

    input_account_root: str
    population_kind: TimelineInputPopulationKind
    occurrence_coordinate: int
    replay_authorized: bool = False

    def __post_init__(self) -> None:
        _require_account_root(self.input_account_root)
        if type(self.population_kind) is not TimelineInputPopulationKind:
            raise TypeError("population_kind must be TimelineInputPopulationKind")
        if type(self.occurrence_coordinate) is not int or self.occurrence_coordinate < 0:
            raise ValueError("occurrence_coordinate must be a non-negative int")
        if type(self.replay_authorized) is not bool or self.replay_authorized:
            raise ValueError("TimelineInputOccurrenceRef.replay_authorized is fixed false")

    @property
    def authorizes_mutation(self) -> bool:
        return False

    def to_wire(self) -> dict[str, WireValue]:
        return {
            "input_account_root": self.input_account_root,
            "population_kind": self.population_kind.value,
            "occurrence_coordinate": self.occurrence_coordinate,
            "replay_authorized": False,
        }


def bind_timeline_input_occurrence(
    *,
    input_account_root: str,
    population_kind: TimelineInputPopulationKind,
    population: Sequence[_T],
    occurrence_coordinate: int,
    occurrence: _T,
) -> TimelineInputOccurrenceRef:
    """Bind one occurrence at an exact population coordinate.

    ``is`` is only a retained-object coordinate-integrity check.
    """

    if type(occurrence_coordinate) is not int or occurrence_coordinate < 0:
        raise ValueError("occurrence_coordinate must be a non-negative int")
    if occurrence_coordinate >= len(population):
        raise ValueError("occurrence_coordinate is outside the input population")
    if population[occurrence_coordinate] is not occurrence:
        raise ValueError(
            "occurrence_coordinate does not identify this input occurrence"
        )
    return TimelineInputOccurrenceRef(
        input_account_root=input_account_root,
        population_kind=population_kind,
        occurrence_coordinate=occurrence_coordinate,
    )


def assign_timeline_input_occurrence_refs(
    *,
    input_account_root: str,
    population_kind: TimelineInputPopulationKind,
    population: Sequence[_T],
    occurrences: Sequence[_T],
) -> tuple[TimelineInputOccurrenceRef, ...]:
    """Assign each occurrence the next unused exact population coordinate."""

    used: set[int] = set()
    refs: list[TimelineInputOccurrenceRef] = []
    for occurrence in occurrences:
        assigned: TimelineInputOccurrenceRef | None = None
        for coordinate, candidate in enumerate(population):
            if coordinate in used or candidate is not occurrence:
                continue
            assigned = bind_timeline_input_occurrence(
                input_account_root=input_account_root,
                population_kind=population_kind,
                population=population,
                occurrence_coordinate=coordinate,
                occurrence=occurrence,
            )
            used.add(coordinate)
            break
        if assigned is None:
            raise ValueError(
                "occurrence is not an unused exact member of the input population"
            )
        refs.append(assigned)
    return tuple(refs)


def unique_timeline_input_occurrence_ref(
    *,
    input_account_root: str,
    population_kind: TimelineInputPopulationKind,
    population: Sequence[_T],
    occurrence: _T,
) -> TimelineInputOccurrenceRef:
    """Bind an occurrence that must appear exactly once in the population."""

    matches = [
        coordinate
        for coordinate, candidate in enumerate(population)
        if candidate is occurrence
    ]
    if len(matches) != 1:
        raise ValueError(
            "occurrence is not a unique exact member of the input population"
        )
    return bind_timeline_input_occurrence(
        input_account_root=input_account_root,
        population_kind=population_kind,
        population=population,
        occurrence_coordinate=matches[0],
        occurrence=occurrence,
    )


@dataclass(frozen=True, slots=True)
class TimelineBindingSeedInput:
    """Later typed-binding / pure-seeding input over one pre-write plan.

    This carrier names the plan and occurrence populations those later
    stages must consume.  It does not bind targets, seed versions, execute
    writes, or authorize mutation.
    """

    prewrite_plan: "TimelineCompilationPlan"
    input_account_root: str
    accepted_operation_refs: tuple[TimelineInputOccurrenceRef, ...]
    withheld_operation_refs: tuple[TimelineInputOccurrenceRef, ...]
    excluded_operation_refs: tuple[TimelineInputOccurrenceRef, ...]
    executable_event_refs: tuple[TimelineInputOccurrenceRef, ...]
    excluded_event_refs: tuple[TimelineInputOccurrenceRef, ...]
    replay_authorized: bool = False

    def __post_init__(self) -> None:
        from lawvm.core.timeline_plan import TimelineCompilationPlan

        if type(self.prewrite_plan) is not TimelineCompilationPlan:
            raise TypeError("prewrite_plan must be an exact TimelineCompilationPlan")
        _require_account_root(self.input_account_root)
        if (
            self.prewrite_plan.input_account_root
            and self.prewrite_plan.input_account_root.startswith("sha256:")
            and self.prewrite_plan.input_account_root != self.input_account_root
        ):
            raise ValueError("binding-seed input must reuse the pre-write plan account root")
        for name, refs in (
            ("accepted_operation_refs", self.accepted_operation_refs),
            ("withheld_operation_refs", self.withheld_operation_refs),
            ("excluded_operation_refs", self.excluded_operation_refs),
            ("executable_event_refs", self.executable_event_refs),
            ("excluded_event_refs", self.excluded_event_refs),
        ):
            if type(refs) is not tuple or any(
                type(ref) is not TimelineInputOccurrenceRef for ref in refs
            ):
                raise TypeError(f"{name} must contain exact TimelineInputOccurrenceRef values")
            if any(ref.input_account_root != self.input_account_root for ref in refs):
                raise ValueError(f"{name} must bind this input account")
        if type(self.replay_authorized) is not bool or self.replay_authorized:
            raise ValueError("TimelineBindingSeedInput.replay_authorized is fixed false")

    @property
    def authorizes_mutation(self) -> bool:
        return False

    @property
    def binds_targets(self) -> bool:
        return False

    @property
    def seeds_versions(self) -> bool:
        return False
