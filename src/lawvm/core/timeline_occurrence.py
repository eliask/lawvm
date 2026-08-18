"""Immutable occurrence coordinates and the binding-work consumer over them.

``TimelineInputOccurrenceRef`` names one input-account occurrence.
``TimelineBindingSeedInput`` names the pre-write plan and occurrence
populations the binding-work consumer must read.  The consumer names every
occurrence's binding work from that seed.  None of these resolve live
targets, seed versions, or authorize mutation.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from enum import StrEnum
from typing import TYPE_CHECKING, TypeVar

from lawvm.contracts import WireValue
from lawvm.core.ir import LegalAddress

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
        raise ValueError("occurrence_coordinate does not identify this input occurrence")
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
            raise ValueError("occurrence is not an unused exact member of the input population")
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

    matches = [coordinate for coordinate, candidate in enumerate(population) if candidate is occurrence]
    if len(matches) != 1:
        raise ValueError("occurrence is not a unique exact member of the input population")
    return bind_timeline_input_occurrence(
        input_account_root=input_account_root,
        population_kind=population_kind,
        population=population,
        occurrence_coordinate=matches[0],
        occurrence=occurrence,
    )


@dataclass(frozen=True, slots=True)
class TimelineBindingSeedInput:
    """Input to the typed binding-work consumer over one pre-write plan.

    This carrier names the plan and occurrence populations the consumer must
    read.  It does not bind targets, seed versions, execute writes, or
    authorize mutation.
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
        operation_partitions = (
            (
                "accepted_operation_refs",
                self.accepted_operation_refs,
                TimelineInputPopulationKind.OPERATION_ROW,
            ),
            (
                "withheld_operation_refs",
                self.withheld_operation_refs,
                TimelineInputPopulationKind.OPERATION_ROW,
            ),
            (
                "excluded_operation_refs",
                self.excluded_operation_refs,
                TimelineInputPopulationKind.OPERATION_ROW,
            ),
        )
        event_partitions = (
            (
                "executable_event_refs",
                self.executable_event_refs,
                TimelineInputPopulationKind.TEMPORAL_EVENT,
            ),
            (
                "excluded_event_refs",
                self.excluded_event_refs,
                TimelineInputPopulationKind.TEMPORAL_EVENT,
            ),
        )
        seen_operation_coordinates: set[int] = set()
        seen_event_coordinates: set[int] = set()
        for name, refs, expected_kind in (*operation_partitions, *event_partitions):
            if type(refs) is not tuple or any(type(ref) is not TimelineInputOccurrenceRef for ref in refs):
                raise TypeError(f"{name} must contain exact TimelineInputOccurrenceRef values")
            if any(ref.input_account_root != self.input_account_root for ref in refs):
                raise ValueError(f"{name} must bind this input account")
            if any(ref.population_kind is not expected_kind for ref in refs):
                raise ValueError(f"{name} must use {expected_kind.value} occurrence refs")
            coordinates = tuple(ref.occurrence_coordinate for ref in refs)
            if len(coordinates) != len(set(coordinates)):
                raise ValueError(f"{name} must not repeat an occurrence coordinate")
            seen = (
                seen_operation_coordinates
                if expected_kind is TimelineInputPopulationKind.OPERATION_ROW
                else seen_event_coordinates
            )
            overlap = seen.intersection(coordinates)
            if overlap:
                raise ValueError("binding-seed partitions must be disjoint")
            seen.update(coordinates)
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


class TimelineBindingWorkDisposition(StrEnum):
    """Named binding work for one seed occurrence.  Not a live binding."""

    REQUIRES_BINDING = "requires_binding"
    WITHHELD = "withheld"
    EXCLUDED = "excluded"
    PLAN_UNAVAILABLE = "plan_unavailable"


_PLAN_OPERATION_DISPOSITION_BY_SEED_LANE = {
    "accepted": "planned",
    "withheld": "withheld",
    "excluded": "excluded_authority_context",
}


@dataclass(frozen=True, slots=True)
class TimelineBindingWorkItem:
    """One named binding obligation.  It does not bind a live target."""

    occurrence_ref: TimelineInputOccurrenceRef
    disposition: TimelineBindingWorkDisposition
    named_source_target: LegalAddress | None = None
    replay_authorized: bool = False

    def __post_init__(self) -> None:
        if type(self.occurrence_ref) is not TimelineInputOccurrenceRef:
            raise TypeError("occurrence_ref must be an exact TimelineInputOccurrenceRef")
        if type(self.disposition) is not TimelineBindingWorkDisposition:
            raise TypeError("disposition must be TimelineBindingWorkDisposition")
        if self.named_source_target is not None and type(self.named_source_target) is not LegalAddress:
            raise TypeError("named_source_target must be LegalAddress or None")
        if type(self.replay_authorized) is not bool or self.replay_authorized:
            raise ValueError("TimelineBindingWorkItem.replay_authorized is fixed false")
        if self.disposition is TimelineBindingWorkDisposition.PLAN_UNAVAILABLE and self.named_source_target is not None:
            raise ValueError("unavailable plan cannot name a source target")
        if (
            self.occurrence_ref.population_kind is TimelineInputPopulationKind.TEMPORAL_EVENT
            and self.named_source_target is not None
        ):
            raise ValueError("event binding work cannot name a source target")
        if (
            self.disposition is TimelineBindingWorkDisposition.REQUIRES_BINDING
            and self.occurrence_ref.population_kind is TimelineInputPopulationKind.OPERATION_ROW
            and self.named_source_target is None
        ):
            raise ValueError("accepted operation binding work must name the planned source target")

    @property
    def authorizes_mutation(self) -> bool:
        return False

    @property
    def binds_targets(self) -> bool:
        return False

    @property
    def seeds_versions(self) -> bool:
        return False


@dataclass(frozen=True, slots=True)
class TimelineBindingWorkAccount:
    """Typed consumer of ``TimelineBindingSeedInput``.

    Names every occurrence's binding work from the pre-write plan.  It does
    not resolve live targets, seed versions, or authorize mutation.
    """

    seed_input: TimelineBindingSeedInput
    input_account_root: str
    operation_items: tuple[TimelineBindingWorkItem, ...]
    event_items: tuple[TimelineBindingWorkItem, ...]
    replay_authorized: bool = False

    def __post_init__(self) -> None:
        if type(self.seed_input) is not TimelineBindingSeedInput:
            raise TypeError("seed_input must be an exact TimelineBindingSeedInput")
        _require_account_root(self.input_account_root)
        if self.input_account_root != self.seed_input.input_account_root:
            raise ValueError("work account must reuse the seed input account root")
        if type(self.operation_items) is not tuple or any(
            type(item) is not TimelineBindingWorkItem for item in self.operation_items
        ):
            raise TypeError("operation_items must contain exact TimelineBindingWorkItem values")
        if type(self.event_items) is not tuple or any(
            type(item) is not TimelineBindingWorkItem for item in self.event_items
        ):
            raise TypeError("event_items must contain exact TimelineBindingWorkItem values")
        expected_operation_refs = (
            self.seed_input.accepted_operation_refs
            + self.seed_input.withheld_operation_refs
            + self.seed_input.excluded_operation_refs
        )
        if tuple(item.occurrence_ref for item in self.operation_items) != expected_operation_refs:
            raise ValueError("operation items must conserve the seed operation refs in seed order")
        expected_event_refs = self.seed_input.executable_event_refs + self.seed_input.excluded_event_refs
        if tuple(item.occurrence_ref for item in self.event_items) != expected_event_refs:
            raise ValueError("event items must conserve the seed event refs in seed order")
        accepted_count = len(self.seed_input.accepted_operation_refs)
        withheld_count = len(self.seed_input.withheld_operation_refs)
        accepted_dispositions = {
            TimelineBindingWorkDisposition.REQUIRES_BINDING,
            TimelineBindingWorkDisposition.PLAN_UNAVAILABLE,
        }
        for item in self.operation_items[:accepted_count]:
            if item.disposition not in accepted_dispositions:
                raise ValueError("accepted operation work must require binding or record plan unavailability")
        for item in self.operation_items[accepted_count : accepted_count + withheld_count]:
            if item.disposition is not TimelineBindingWorkDisposition.WITHHELD:
                raise ValueError("withheld operation work must stay withheld")
        for item in self.operation_items[accepted_count + withheld_count :]:
            if item.disposition is not TimelineBindingWorkDisposition.EXCLUDED:
                raise ValueError("excluded operation work must stay excluded")
        executable_count = len(self.seed_input.executable_event_refs)
        for item in self.event_items[:executable_count]:
            if item.disposition not in accepted_dispositions:
                raise ValueError("executable event work must require binding or record plan unavailability")
        for item in self.event_items[executable_count:]:
            if item.disposition is not TimelineBindingWorkDisposition.EXCLUDED:
                raise ValueError("excluded event work must stay excluded")
        if type(self.replay_authorized) is not bool or self.replay_authorized:
            raise ValueError("TimelineBindingWorkAccount.replay_authorized is fixed false")

    @property
    def authorizes_mutation(self) -> bool:
        return False

    @property
    def binds_targets(self) -> bool:
        return False

    @property
    def seeds_versions(self) -> bool:
        return False


def consume_timeline_binding_seed_input(
    seed_input: TimelineBindingSeedInput,
) -> TimelineBindingWorkAccount:
    """Name every seed occurrence's binding work without binding it."""

    if type(seed_input) is not TimelineBindingSeedInput:
        raise TypeError("seed_input must be an exact TimelineBindingSeedInput")
    plan_available = seed_input.prewrite_plan.observation_status != "unavailable"
    plan_operations = {
        operation.reference.occurrence_index: operation for operation in seed_input.prewrite_plan.operations
    }
    if len(plan_operations) != len(seed_input.prewrite_plan.operations):
        raise ValueError("pre-write plan has duplicate operation occurrence coordinates")

    def _operation_item(
        ref: TimelineInputOccurrenceRef,
        seed_lane: str,
    ) -> TimelineBindingWorkItem:
        if not plan_available:
            disposition = {
                "accepted": TimelineBindingWorkDisposition.PLAN_UNAVAILABLE,
                "withheld": TimelineBindingWorkDisposition.WITHHELD,
                "excluded": TimelineBindingWorkDisposition.EXCLUDED,
            }[seed_lane]
            return TimelineBindingWorkItem(
                occurrence_ref=ref,
                disposition=disposition,
            )
        operation = plan_operations.get(ref.occurrence_coordinate)
        if operation is None:
            raise ValueError("pre-write plan is missing this operation occurrence")
        expected_plan = _PLAN_OPERATION_DISPOSITION_BY_SEED_LANE[seed_lane]
        if operation.disposition != expected_plan:
            raise ValueError("pre-write plan disposition does not match the seed partition")
        disposition = {
            "accepted": TimelineBindingWorkDisposition.REQUIRES_BINDING,
            "withheld": TimelineBindingWorkDisposition.WITHHELD,
            "excluded": TimelineBindingWorkDisposition.EXCLUDED,
        }[seed_lane]
        return TimelineBindingWorkItem(
            occurrence_ref=ref,
            disposition=disposition,
            named_source_target=operation.reference.target,
        )

    def _event_item(
        ref: TimelineInputOccurrenceRef,
        *,
        excluded: bool,
    ) -> TimelineBindingWorkItem:
        # TimelinePlanEvent has no occurrence coordinate; name event work
        # from the seed partition rather than plan list position.
        if not plan_available:
            return TimelineBindingWorkItem(
                occurrence_ref=ref,
                disposition=(
                    TimelineBindingWorkDisposition.EXCLUDED
                    if excluded
                    else TimelineBindingWorkDisposition.PLAN_UNAVAILABLE
                ),
            )
        return TimelineBindingWorkItem(
            occurrence_ref=ref,
            disposition=(
                TimelineBindingWorkDisposition.EXCLUDED if excluded else TimelineBindingWorkDisposition.REQUIRES_BINDING
            ),
        )

    operation_items = (
        tuple(_operation_item(ref, "accepted") for ref in seed_input.accepted_operation_refs)
        + tuple(_operation_item(ref, "withheld") for ref in seed_input.withheld_operation_refs)
        + tuple(_operation_item(ref, "excluded") for ref in seed_input.excluded_operation_refs)
    )
    event_items = tuple(_event_item(ref, excluded=False) for ref in seed_input.executable_event_refs) + tuple(
        _event_item(ref, excluded=True) for ref in seed_input.excluded_event_refs
    )
    if plan_available:
        seed_operation_coordinates = {
            ref.occurrence_coordinate
            for ref in (
                seed_input.accepted_operation_refs
                + seed_input.withheld_operation_refs
                + seed_input.excluded_operation_refs
            )
        }
        if seed_operation_coordinates != set(plan_operations):
            raise ValueError("binding work must conserve every pre-write plan operation occurrence")
        seed_event_count = len(seed_input.executable_event_refs) + len(seed_input.excluded_event_refs)
        if seed_event_count != len(seed_input.prewrite_plan.events):
            raise ValueError("binding work must conserve the pre-write plan event population")
        selected_coordinates = tuple(
            reference.occurrence_index for reference in seed_input.prewrite_plan.selected_operation_order
        )
        accepted_coordinates = tuple(ref.occurrence_coordinate for ref in seed_input.accepted_operation_refs)
        if selected_coordinates != accepted_coordinates:
            raise ValueError("accepted operation refs must reuse the pre-write selected order")
    return TimelineBindingWorkAccount(
        seed_input=seed_input,
        input_account_root=seed_input.input_account_root,
        operation_items=operation_items,
        event_items=event_items,
    )
