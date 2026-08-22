"""Immutable occurrence coordinates and the binding-work consumer over them.

``TimelineInputOccurrenceRef`` names one input-account occurrence.
``TimelineBindingSeedInput`` names the pre-write plan and occurrence
populations the binding-work consumer must read.  The work-account
consumer names every occurrence's binding work from that seed.
``bind_timeline_binding_work_account`` binds those named source targets
to already-owned timeline keys.  ``seed_timeline_target_binding_account``
seeds the current ProvisionVersion at each accepted bound address.
``execute_timeline_bound_version_seed`` constructs write-family
ProvisionVersion deltas from a seeded bound item, planned row, and
typed operation.  ``assemble_timeline_version_index`` indexes those
already-executed bound versions against the completed address map
and names each indexed version's snapshot ownership.  Authorizing
mutation remains forbidden.
"""

from collections import Counter
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, replace as dc_replace
from enum import StrEnum
from types import MappingProxyType
from typing import TYPE_CHECKING, TypeVar, Any

if TYPE_CHECKING:
    from lawvm.core.timeline_results import TimelineCompleteHistoryInputAccount

from lawvm.substrate.canonical_json import JsonValue, semantic_hash
from lawvm.contracts import WireValue
from lawvm.core.branch_authority import branch_context_from_source
from lawvm.core.ir import (
    IRNode,
    IRStatute,
    LegalAddress,
    LegalOperation,
    ProvisionTimeline,
    ProvisionVersion,
    ProvisionWriteOrigin,
    ScopePredicate,
)
from lawvm.core.ir_helpers import irnode_content_hash, kind_str
from lawvm.core.semantic_types import IRNodeKind, StructuralAction, is_text_patch_replace
from lawvm.core.statute_tree_paths import STATUTE_SUPPLEMENTS_ROOT_LABEL
from lawvm.core.temporal import TemporalEvent
from lawvm.core.timeline_selection import content_is_repeal_placeholder

from lawvm.core.timeline_addresses import _retarget_root_node, legal_address_identity_token
from lawvm.core.timeline_plan import (
    TimelineCompilationPlan,
    TimelinePlanEvent,
    TimelinePlanOperation,
    TimelinePlanOperationIdentity,
)

class TimelineInputPopulationKind(StrEnum):
    """Which input-account population an occurrence belongs to."""

    OPERATION_ROW = "operation_row"
    TEMPORAL_EVENT = "temporal_event"
    MIGRATION_EVENT = "migration_event"


class TimelineHistoryOriginKind(StrEnum):
    """Closed discriminator over every population the common version-index
    owner may receive (Packet A V2 `A-10`, `A-24`; `A-34` scope items 2, 5).

    This is a distinct symbol from :class:`TimelineInputPopulationKind`
    (`Q-1`/`A-2`): reusing that closed three-member executable-population
    enum for a non-executing population would make committed contributions
    look executable. Every member below is a population-level tag the
    complete index owner assigns at construction from already-known
    accounting context (which population a row came from) -- never a
    heuristic inferred after the fact from an immutable
    :class:`~lawvm.core.ir.ProvisionVersion`'s content, and never stored on
    that carrier itself (its shape and wire stay byte-identical; `Q-5`).
    Packet B never constructs a ``MIGRATION_PRODUCED`` or
    ``COMMITTED_CONTRIBUTION`` receipt; both populations are declared here
    and enforced empty by construction (`A-34` scope 8).
    """

    BASE_VERSION = "base_version"
    EXECUTED_OPERATION = "executed_operation"
    TEMPORAL_EVENT = "temporal_event"
    MIGRATION_PRODUCED = "migration_produced"
    COMMITTED_CONTRIBUTION = "committed_contribution"


_T = TypeVar("_T")


def _require_account_root(value: JsonValue) -> str:
    if type(value) is not str or not value.startswith("sha256:"):
        raise TypeError("input_account_root must be an exact sha256: root")
    digest = value.removeprefix("sha256:")
    if len(digest) != 64 or any(char not in "0123456789abcdef" for char in digest):
        raise ValueError("input_account_root must be a lowercase sha256 root")
    return value


@dataclass(frozen=True, slots=True, match_args=False)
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
    (occurrence_coordinate,) = matches
    return bind_timeline_input_occurrence(
        input_account_root=input_account_root,
        population_kind=population_kind,
        population=population,
        occurrence_coordinate=occurrence_coordinate,
        occurrence=occurrence,
    )


@dataclass(frozen=True, slots=True, match_args=False)
class TimelineBindingSeedInput:
    """Input to the typed binding-work consumer over one pre-write plan.

    This carrier names the plan and occurrence populations the consumer must
    read.  It does not bind targets, seed versions, execute writes, or
    authorize mutation.
    """

    prewrite_plan: TimelineCompilationPlan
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


@dataclass(frozen=True, slots=True, match_args=False)
class TimelineBindingWorkItem:
    """One named binding obligation.  It does not bind a live target.

    ``matched_plan_event`` (`A-34` `B10-1`) commits, at binding time, the
    exact :class:`~lawvm.core.timeline_plan.TimelinePlanEvent` this
    temporal-event occurrence joined against -- before any later
    reconstruction of the surrounding execution/seed/binding accounts could
    substitute a different plan. It is the frozen witness the finalizer
    joins a freshly re-read plan event against, so a plan swapped in after
    binding (same coordinate, altered ``selected``/``standalone``/
    ``excluded_authority_context``/``authority_context`` facts) cannot seal
    a receipt by drifting only the plan while leaving this witness behind.
    """

    occurrence_ref: TimelineInputOccurrenceRef
    disposition: TimelineBindingWorkDisposition
    named_source_target: LegalAddress | None = None
    matched_plan_event: "TimelinePlanEvent | None" = None
    replay_authorized: bool = False

    def __post_init__(self) -> None:
        if type(self.occurrence_ref) is not TimelineInputOccurrenceRef:
            raise TypeError("occurrence_ref must be an exact TimelineInputOccurrenceRef")
        if type(self.disposition) is not TimelineBindingWorkDisposition:
            raise TypeError("disposition must be TimelineBindingWorkDisposition")
        if self.named_source_target is not None and type(self.named_source_target) is not LegalAddress:
            raise TypeError("named_source_target must be LegalAddress or None")
        if (
            self.matched_plan_event is not None
            and type(self.matched_plan_event) is not TimelinePlanEvent
        ):
            raise TypeError("matched_plan_event must be TimelinePlanEvent or None")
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
        if (
            self.matched_plan_event is not None
            and self.occurrence_ref.population_kind is not TimelineInputPopulationKind.TEMPORAL_EVENT
        ):
            raise ValueError("only event binding work may carry a matched plan event (B10-1)")
        if (
            self.matched_plan_event is not None
            and self.matched_plan_event.occurrence_coordinate
            != self.occurrence_ref.occurrence_coordinate
        ):
            raise ValueError(
                "matched plan event must share this occurrence's coordinate (B10-1)"
            )
        if (
            self.occurrence_ref.population_kind is TimelineInputPopulationKind.TEMPORAL_EVENT
            and self.disposition is TimelineBindingWorkDisposition.REQUIRES_BINDING
            and self.matched_plan_event is None
        ):
            # `REQUIRES_BINDING` is reachable only when the plan is
            # available (an unavailable plan produces PLAN_UNAVAILABLE
            # instead, per ``_event_item``), so this disposition alone
            # unambiguously requires the witness. ``EXCLUDED`` is reachable
            # from *either* an available plan's own exclusion *or* an
            # unavailable plan (`_event_item`'s ``excluded`` branch covers
            # both), so it cannot carry the same unconditional requirement
            # at this type-local boundary without misclassifying the
            # unavailable-plan case; the join at `_plan_event_by_coordinate`
            # independently guards the available-plan path per occurrence.
            raise ValueError(
                "available-plan event binding work must carry its matched "
                "plan event (B10-1)"
            )

    @property
    def authorizes_mutation(self) -> bool:
        return False

    @property
    def binds_targets(self) -> bool:
        return False

    @property
    def seeds_versions(self) -> bool:
        return False


@dataclass(frozen=True, slots=True, match_args=False)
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
    plan_events_by_coordinate = {
        event.occurrence_coordinate: event for event in seed_input.prewrite_plan.events
    }
    if len(plan_events_by_coordinate) != len(seed_input.prewrite_plan.events):
        raise ValueError("pre-write plan has duplicate event occurrence coordinates")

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
        # `A-34` `B10-1`: TimelinePlanEvent now carries its own occurrence
        # coordinate (B9-1), so event work is joined to the exact plan row
        # at that coordinate -- mirroring _operation_item -- instead of
        # trusting the seed partition alone with no plan cross-check.
        if not plan_available:
            return TimelineBindingWorkItem(
                occurrence_ref=ref,
                disposition=(
                    TimelineBindingWorkDisposition.EXCLUDED
                    if excluded
                    else TimelineBindingWorkDisposition.PLAN_UNAVAILABLE
                ),
            )
        matched = plan_events_by_coordinate.get(ref.occurrence_coordinate)
        if matched is None:
            raise ValueError(
                "pre-write plan is missing this event occurrence (B10-1)"
            )
        if matched.excluded_authority_context != excluded:
            raise ValueError(
                "pre-write plan event disposition does not match the seed "
                "partition (B10-1)"
            )
        return TimelineBindingWorkItem(
            occurrence_ref=ref,
            disposition=(
                TimelineBindingWorkDisposition.EXCLUDED if excluded else TimelineBindingWorkDisposition.REQUIRES_BINDING
            ),
            matched_plan_event=matched,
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
        seed_event_coordinates = {
            ref.occurrence_coordinate
            for ref in (seed_input.executable_event_refs + seed_input.excluded_event_refs)
        }
        if seed_event_coordinates != set(plan_events_by_coordinate):
            # `A-34` `B10-1`: an equal *count* on both sides let a
            # same-size but disjoint coordinate set through (seed events at
            # {5,6,7} against a plan declaring {0,1,2}); every seed event
            # occurrence coordinate must exactly match the plan's declared
            # event coordinate set, not merely its size.
            raise ValueError(
                "binding work must conserve the exact pre-write plan event "
                "occurrence-coordinate set (B10-1)"
            )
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


class TimelineTargetBindingMethod(StrEnum):
    """How a named source target met one owned timeline key."""

    EXACT = "exact"
    NORMALIZED = "normalized"
    ROOT_COMPATIBLE = "root_compatible"
    SCHEDULE_ROOT_ALIAS = "schedule_root_alias"
    NONE = "none"


class TimelineTargetBindingDisposition(StrEnum):
    """Live-binding outcome for one work item."""

    BOUND = "bound"
    UNBOUND = "unbound"
    WITHHELD = "withheld"
    EXCLUDED = "excluded"
    PLAN_UNAVAILABLE = "plan_unavailable"
    NOT_REQUIRED = "not_required"


@dataclass(frozen=True, slots=True, match_args=False)
class TimelineNamedTargetBinding:
    """One named source target bound to an owned timeline key, or unbound.

    This looks up already-owned timeline keys.  It does not search a live
    tree, seed versions, or authorize mutation.
    """

    named_source_target: LegalAddress
    bound_target: LegalAddress | None
    method: TimelineTargetBindingMethod
    replay_authorized: bool = False

    def __post_init__(self) -> None:
        if type(self.named_source_target) is not LegalAddress:
            raise TypeError("named_source_target must be LegalAddress")
        if self.bound_target is not None and type(self.bound_target) is not LegalAddress:
            raise TypeError("bound_target must be LegalAddress or None")
        if type(self.method) is not TimelineTargetBindingMethod:
            raise TypeError("method must be TimelineTargetBindingMethod")
        if type(self.replay_authorized) is not bool or self.replay_authorized:
            raise ValueError("TimelineNamedTargetBinding.replay_authorized is fixed false")
        if self.method is TimelineTargetBindingMethod.NONE:
            if self.bound_target is not None:
                raise ValueError("unbound named target cannot carry a bound key")
            return
        if self.bound_target is None:
            raise ValueError("bound named target must carry the owned key")
        if (
            self.method is TimelineTargetBindingMethod.EXACT
            and self.bound_target != self.named_source_target
        ):
            raise ValueError("exact binding must reuse the named source target")

    @property
    def binds_targets(self) -> bool:
        return self.method is not TimelineTargetBindingMethod.NONE

    @property
    def authorizes_mutation(self) -> bool:
        return False

    @property
    def seeds_versions(self) -> bool:
        return False


@dataclass(frozen=True, slots=True, match_args=False)
class TimelineWorkTargetBinding:
    """Live-binding outcome conserved from one work item."""

    work_item: TimelineBindingWorkItem
    disposition: TimelineTargetBindingDisposition
    named_binding: TimelineNamedTargetBinding | None = None
    replay_authorized: bool = False

    def __post_init__(self) -> None:
        if type(self.work_item) is not TimelineBindingWorkItem:
            raise TypeError("work_item must be an exact TimelineBindingWorkItem")
        if type(self.disposition) is not TimelineTargetBindingDisposition:
            raise TypeError("disposition must be TimelineTargetBindingDisposition")
        if self.named_binding is not None and type(self.named_binding) is not TimelineNamedTargetBinding:
            raise TypeError("named_binding must be TimelineNamedTargetBinding or None")
        if type(self.replay_authorized) is not bool or self.replay_authorized:
            raise ValueError("TimelineWorkTargetBinding.replay_authorized is fixed false")
        if self.disposition is TimelineTargetBindingDisposition.BOUND:
            if self.named_binding is None or not self.named_binding.binds_targets:
                raise ValueError("bound work must carry a live named-target binding")
        elif self.disposition is TimelineTargetBindingDisposition.UNBOUND:
            if self.named_binding is None or self.named_binding.binds_targets:
                raise ValueError("unbound work must carry a failed named-target lookup")
        elif self.named_binding is not None:
            raise ValueError("non-live work cannot carry a named-target binding")

    @property
    def authorizes_mutation(self) -> bool:
        return False

    @property
    def binds_targets(self) -> bool:
        return self.disposition is TimelineTargetBindingDisposition.BOUND

    @property
    def seeds_versions(self) -> bool:
        return False


@dataclass(frozen=True, slots=True, match_args=False)
class TimelineTargetBindingAccount:
    """Live consumer of ``TimelineBindingWorkAccount``.

    Binds each named source target to an owned timeline key.  It does not
    seed versions or authorize mutation.
    """

    work_account: TimelineBindingWorkAccount
    input_account_root: str
    operation_bindings: tuple[TimelineWorkTargetBinding, ...]
    event_bindings: tuple[TimelineWorkTargetBinding, ...]
    replay_authorized: bool = False

    def __post_init__(self) -> None:
        if type(self.work_account) is not TimelineBindingWorkAccount:
            raise TypeError("work_account must be an exact TimelineBindingWorkAccount")
        _require_account_root(self.input_account_root)
        if self.input_account_root != self.work_account.input_account_root:
            raise ValueError("target-binding account must reuse the work-account root")
        if type(self.operation_bindings) is not tuple or any(
            type(item) is not TimelineWorkTargetBinding for item in self.operation_bindings
        ):
            raise TypeError("operation_bindings must contain exact TimelineWorkTargetBinding values")
        if type(self.event_bindings) is not tuple or any(
            type(item) is not TimelineWorkTargetBinding for item in self.event_bindings
        ):
            raise TypeError("event_bindings must contain exact TimelineWorkTargetBinding values")
        if tuple(item.work_item for item in self.operation_bindings) != self.work_account.operation_items:
            raise ValueError("operation bindings must conserve work items in work order")
        if tuple(item.work_item for item in self.event_bindings) != self.work_account.event_items:
            raise ValueError("event bindings must conserve work items in work order")
        if type(self.replay_authorized) is not bool or self.replay_authorized:
            raise ValueError("TimelineTargetBindingAccount.replay_authorized is fixed false")

    @property
    def authorizes_mutation(self) -> bool:
        return False

    @property
    def binds_targets(self) -> bool:
        return True

    @property
    def seeds_versions(self) -> bool:
        return False


def bind_timeline_named_source_target(
    named_source_target: LegalAddress,
    *,
    owned_addresses: Mapping[LegalAddress, Any],
    normalize: Callable[[LegalAddress], LegalAddress] | None = None,
    schedule_root_alias: LegalAddress | None = None,
) -> TimelineNamedTargetBinding:
    """Bind one named source target to an owned timeline key."""

    if type(named_source_target) is not LegalAddress:
        raise TypeError("named_source_target must be LegalAddress")
    if named_source_target in owned_addresses:
        return TimelineNamedTargetBinding(
            named_source_target=named_source_target,
            bound_target=named_source_target,
            method=TimelineTargetBindingMethod.EXACT,
        )
    normalized = normalize(named_source_target) if normalize is not None else named_source_target
    if type(normalized) is not LegalAddress:
        raise TypeError("normalize must return LegalAddress")
    if normalized != named_source_target and normalized in owned_addresses:
        return TimelineNamedTargetBinding(
            named_source_target=named_source_target,
            bound_target=normalized,
            method=TimelineTargetBindingMethod.NORMALIZED,
        )
    if (
        normalized.root == STATUTE_SUPPLEMENTS_ROOT_LABEL
        and normalized.special is None
        and normalized.path
        and normalized.path[0][0].casefold() == "schedule"
    ):
        normalized_address: LegalAddress = normalized
        legacy_target = dc_replace(normalized_address, root=None)
        if legacy_target in owned_addresses:
            return TimelineNamedTargetBinding(
                named_source_target=named_source_target,
                bound_target=legacy_target,
                method=TimelineTargetBindingMethod.ROOT_COMPATIBLE,
            )
    if schedule_root_alias is not None:
        if type(schedule_root_alias) is not LegalAddress:
            raise TypeError("schedule_root_alias must be LegalAddress or None")
        if schedule_root_alias in owned_addresses:
            return TimelineNamedTargetBinding(
                named_source_target=named_source_target,
                bound_target=schedule_root_alias,
                method=TimelineTargetBindingMethod.SCHEDULE_ROOT_ALIAS,
            )
    return TimelineNamedTargetBinding(
        named_source_target=named_source_target,
        bound_target=None,
        method=TimelineTargetBindingMethod.NONE,
    )


def bind_timeline_binding_work_account(
    work_account: TimelineBindingWorkAccount,
    *,
    owned_addresses: Mapping[LegalAddress, Any],
    normalize: Callable[[LegalAddress], LegalAddress] | None = None,
    schedule_root_alias_for: Callable[[LegalAddress], LegalAddress | None] | None = None,
) -> TimelineTargetBindingAccount:
    """Bind every work item against the current owned timeline keys."""

    if type(work_account) is not TimelineBindingWorkAccount:
        raise TypeError("work_account must be an exact TimelineBindingWorkAccount")

    def _live_bind(item: TimelineBindingWorkItem) -> TimelineWorkTargetBinding:
        named = item.named_source_target
        if named is None:
            raise ValueError("live binding requires a named source target")
        alias = schedule_root_alias_for(named) if schedule_root_alias_for is not None else None
        named_binding = bind_timeline_named_source_target(
            named,
            owned_addresses=owned_addresses,
            normalize=normalize,
            schedule_root_alias=alias,
        )
        return TimelineWorkTargetBinding(
            work_item=item,
            disposition=(
                TimelineTargetBindingDisposition.BOUND
                if named_binding.binds_targets
                else TimelineTargetBindingDisposition.UNBOUND
            ),
            named_binding=named_binding,
        )

    def _operation_binding(item: TimelineBindingWorkItem) -> TimelineWorkTargetBinding:
        if item.disposition is TimelineBindingWorkDisposition.REQUIRES_BINDING:
            return _live_bind(item)
        disposition = {
            TimelineBindingWorkDisposition.WITHHELD: TimelineTargetBindingDisposition.WITHHELD,
            TimelineBindingWorkDisposition.EXCLUDED: TimelineTargetBindingDisposition.EXCLUDED,
            TimelineBindingWorkDisposition.PLAN_UNAVAILABLE: (
                TimelineTargetBindingDisposition.PLAN_UNAVAILABLE
            ),
        }[item.disposition]
        return TimelineWorkTargetBinding(work_item=item, disposition=disposition)

    def _event_binding(item: TimelineBindingWorkItem) -> TimelineWorkTargetBinding:
        if item.disposition is TimelineBindingWorkDisposition.EXCLUDED:
            return TimelineWorkTargetBinding(
                work_item=item,
                disposition=TimelineTargetBindingDisposition.EXCLUDED,
            )
        return TimelineWorkTargetBinding(
            work_item=item,
            disposition=TimelineTargetBindingDisposition.NOT_REQUIRED,
        )

    return TimelineTargetBindingAccount(
        work_account=work_account,
        input_account_root=work_account.input_account_root,
        operation_bindings=tuple(
            _operation_binding(item) for item in work_account.operation_items
        ),
        event_bindings=tuple(_event_binding(item) for item in work_account.event_items),
    )


class TimelineVersionSeedDisposition(StrEnum):
    """Whether one bound item seeded a ProvisionVersion."""

    SEEDED = "seeded"
    SKIPPED_UNBOUND = "skipped_unbound"
    SKIPPED_WITHHELD = "skipped_withheld"
    SKIPPED_EXCLUDED = "skipped_excluded"
    SKIPPED_UNAVAILABLE = "skipped_unavailable"
    NOT_REQUIRED = "not_required"


_SEED_DISPOSITION_BY_BINDING = {
    TimelineTargetBindingDisposition.UNBOUND: TimelineVersionSeedDisposition.SKIPPED_UNBOUND,
    TimelineTargetBindingDisposition.WITHHELD: TimelineVersionSeedDisposition.SKIPPED_WITHHELD,
    TimelineTargetBindingDisposition.EXCLUDED: TimelineVersionSeedDisposition.SKIPPED_EXCLUDED,
    TimelineTargetBindingDisposition.PLAN_UNAVAILABLE: (
        TimelineVersionSeedDisposition.SKIPPED_UNAVAILABLE
    ),
    TimelineTargetBindingDisposition.NOT_REQUIRED: TimelineVersionSeedDisposition.NOT_REQUIRED,
}


@dataclass(frozen=True, slots=True, match_args=False)
class TimelineBoundVersionSeed:
    """One bound item's pre-write ProvisionVersion seed."""

    binding: TimelineWorkTargetBinding
    disposition: TimelineVersionSeedDisposition
    address: LegalAddress | None = None
    version: ProvisionVersion | None = None
    replay_authorized: bool = False

    def __post_init__(self) -> None:
        if type(self.binding) is not TimelineWorkTargetBinding:
            raise TypeError("binding must be an exact TimelineWorkTargetBinding")
        if type(self.disposition) is not TimelineVersionSeedDisposition:
            raise TypeError("disposition must be TimelineVersionSeedDisposition")
        if self.address is not None and type(self.address) is not LegalAddress:
            raise TypeError("address must be LegalAddress or None")
        if self.version is not None and type(self.version) is not ProvisionVersion:
            raise TypeError("version must be ProvisionVersion or None")
        if type(self.replay_authorized) is not bool or self.replay_authorized:
            raise ValueError("TimelineBoundVersionSeed.replay_authorized is fixed false")
        if self.disposition is TimelineVersionSeedDisposition.SEEDED:
            if self.address is None or self.version is None:
                raise ValueError("seeded bound item must carry an address and ProvisionVersion")
            named_binding = self.binding.named_binding
            if named_binding is None or named_binding.bound_target != self.address:
                raise ValueError("seeded address must reuse the bound target")
        elif self.address is not None or self.version is not None:
            raise ValueError("non-seeded item cannot carry a version assignment")

    @property
    def authorizes_mutation(self) -> bool:
        return False

    @property
    def binds_targets(self) -> bool:
        return False

    @property
    def seeds_versions(self) -> bool:
        return self.disposition is TimelineVersionSeedDisposition.SEEDED


@dataclass(frozen=True, slots=True, match_args=False)
class TimelineBoundVersionSeedAccount:
    """Pure seeder over ``TimelineTargetBindingAccount``.

    Accepted bound items seed the current ProvisionVersion at the bound
    address.  The account does not authorize mutation.
    """

    binding_account: TimelineTargetBindingAccount
    input_account_root: str
    operation_seeds: tuple[TimelineBoundVersionSeed, ...]
    event_seeds: tuple[TimelineBoundVersionSeed, ...]
    replay_authorized: bool = False

    def __post_init__(self) -> None:
        if type(self.binding_account) is not TimelineTargetBindingAccount:
            raise TypeError("binding_account must be an exact TimelineTargetBindingAccount")
        _require_account_root(self.input_account_root)
        if self.input_account_root != self.binding_account.input_account_root:
            raise ValueError("version-seed account must reuse the binding-account root")
        if type(self.operation_seeds) is not tuple or any(
            type(item) is not TimelineBoundVersionSeed for item in self.operation_seeds
        ):
            raise TypeError("operation_seeds must contain exact TimelineBoundVersionSeed values")
        if type(self.event_seeds) is not tuple or any(
            type(item) is not TimelineBoundVersionSeed for item in self.event_seeds
        ):
            raise TypeError("event_seeds must contain exact TimelineBoundVersionSeed values")
        if tuple(item.binding for item in self.operation_seeds) != self.binding_account.operation_bindings:
            raise ValueError("operation seeds must conserve binding items in binding order")
        if tuple(item.binding for item in self.event_seeds) != self.binding_account.event_bindings:
            raise ValueError("event seeds must conserve binding items in binding order")
        if type(self.replay_authorized) is not bool or self.replay_authorized:
            raise ValueError("TimelineBoundVersionSeedAccount.replay_authorized is fixed false")

    @property
    def authorizes_mutation(self) -> bool:
        return False

    @property
    def binds_targets(self) -> bool:
        return False

    @property
    def seeds_versions(self) -> bool:
        return True


def _timeline_versions_at(
    versions_by_address: Mapping[LegalAddress, Any],
    address: LegalAddress,
) -> tuple[ProvisionVersion, ...]:
    if address not in versions_by_address:
        raise ValueError("bound target has no seeded timeline")
    value = versions_by_address[address]
    if type(value) is ProvisionTimeline:
        versions = tuple(value.versions)
    elif type(value) is tuple:
        versions = tuple(item for item in value if type(item) is ProvisionVersion)
        if len(versions) != len(value):
            raise TypeError("versions_by_address tuples must contain ProvisionVersion values")
    else:
        raise TypeError("versions_by_address must map to ProvisionTimeline or ProvisionVersion tuples")
    if not versions:
        raise ValueError("bound target timeline has no ProvisionVersion")
    return versions


def seed_timeline_target_binding_account(
    binding_account: TimelineTargetBindingAccount,
    *,
    versions_by_address: Mapping[LegalAddress, Any],
) -> TimelineBoundVersionSeedAccount:
    """Seed the current ProvisionVersion at each accepted bound address."""

    if type(binding_account) is not TimelineTargetBindingAccount:
        raise TypeError("binding_account must be an exact TimelineTargetBindingAccount")

    def _operation_seed(binding: TimelineWorkTargetBinding) -> TimelineBoundVersionSeed:
        if binding.disposition is TimelineTargetBindingDisposition.BOUND:
            named_binding = binding.named_binding
            if named_binding is None or named_binding.bound_target is None:
                raise ValueError("bound item must carry a bound target")
            versions = _timeline_versions_at(
                versions_by_address,
                named_binding.bound_target,
            )
            return TimelineBoundVersionSeed(
                binding=binding,
                disposition=TimelineVersionSeedDisposition.SEEDED,
                address=named_binding.bound_target,
                version=versions[-1],
            )
        return TimelineBoundVersionSeed(
            binding=binding,
            disposition=_SEED_DISPOSITION_BY_BINDING[binding.disposition],
        )

    def _event_seed(binding: TimelineWorkTargetBinding) -> TimelineBoundVersionSeed:
        return TimelineBoundVersionSeed(
            binding=binding,
            disposition=_SEED_DISPOSITION_BY_BINDING[binding.disposition],
        )

    return TimelineBoundVersionSeedAccount(
        binding_account=binding_account,
        input_account_root=binding_account.input_account_root,
        operation_seeds=tuple(
            _operation_seed(binding) for binding in binding_account.operation_bindings
        ),
        event_seeds=tuple(_event_seed(binding) for binding in binding_account.event_bindings),
    )


_DETACHED_HORIZON_REPEAL_TAG = "lawvm:materialize_as_absent_under_detached_horizon"
_DETACHED_HORIZON_REPEAL_ATTR = "lawvm_materialize_as_absent_under_detached_horizon"
_VERSION_EXECUTION_ISSUE_KINDS = frozenset(
    {
        "unsupported_text_action",
        "missing_insert_payload",
        "missing_replace_payload",
    }
)


class TimelineVersionExecutionDisposition(StrEnum):
    """Whether one seeded bound item produced a write-family version delta."""

    EXECUTED = "executed"
    SKIPPED_UNBOUND = "skipped_unbound"
    SKIPPED_WITHHELD = "skipped_withheld"
    SKIPPED_EXCLUDED = "skipped_excluded"
    SKIPPED_UNAVAILABLE = "skipped_unavailable"
    SKIPPED_NOT_REQUIRED = "skipped_not_required"
    SKIPPED_RENUMBER_FAMILY = "skipped_renumber_family"
    SKIPPED_PREWRITE = "skipped_prewrite"
    FAILED_MISSING_PAYLOAD = "failed_missing_payload"
    FAILED_UNSUPPORTED_ACTION = "failed_unsupported_action"


_SKIP_DISPOSITION_BY_SEED = {
    TimelineVersionSeedDisposition.SKIPPED_UNBOUND: (
        TimelineVersionExecutionDisposition.SKIPPED_UNBOUND
    ),
    TimelineVersionSeedDisposition.SKIPPED_WITHHELD: (
        TimelineVersionExecutionDisposition.SKIPPED_WITHHELD
    ),
    TimelineVersionSeedDisposition.SKIPPED_EXCLUDED: (
        TimelineVersionExecutionDisposition.SKIPPED_EXCLUDED
    ),
    TimelineVersionSeedDisposition.SKIPPED_UNAVAILABLE: (
        TimelineVersionExecutionDisposition.SKIPPED_UNAVAILABLE
    ),
    TimelineVersionSeedDisposition.NOT_REQUIRED: (
        TimelineVersionExecutionDisposition.SKIPPED_NOT_REQUIRED
    ),
}


class TimelineVersionDescendantPolicy(StrEnum):
    """How compile may index payload descendants after applying a delta."""

    ALL = "all"
    REQUESTED = "requested"
    NONE = "none"


@dataclass(frozen=True, slots=True, match_args=False)
class TimelineVersionDelta:
    """One proposed ProvisionVersion at an exact bound address.

    This is a version-construction result.  It does not mutate timelines
    or authorize mutation.
    """

    address: LegalAddress
    version: ProvisionVersion
    replay_authorized: bool = False

    def __post_init__(self) -> None:
        if type(self.address) is not LegalAddress:
            raise TypeError("address must be LegalAddress")
        if type(self.version) is not ProvisionVersion:
            raise TypeError("version must be ProvisionVersion")
        if type(self.replay_authorized) is not bool or self.replay_authorized:
            raise ValueError("TimelineVersionDelta.replay_authorized is fixed false")

    @property
    def authorizes_mutation(self) -> bool:
        return False


@dataclass(frozen=True, slots=True, match_args=False)
class TimelineVersionExecutionIssue:
    """Write-family construction residual.  Not a mutation authority."""

    kind: str
    message: str
    address: LegalAddress | None = None
    source_statute: str = ""
    replay_authorized: bool = False

    def __post_init__(self) -> None:
        if type(self.kind) is not str or self.kind not in _VERSION_EXECUTION_ISSUE_KINDS:
            raise ValueError("kind must be a write-family version-execution issue")
        if type(self.message) is not str or not self.message.strip():
            raise ValueError("message must be a non-empty string")
        if self.address is not None and type(self.address) is not LegalAddress:
            raise TypeError("address must be LegalAddress or None")
        if type(self.source_statute) is not str:
            raise TypeError("source_statute must be a string")
        if type(self.replay_authorized) is not bool or self.replay_authorized:
            raise ValueError(
                "TimelineVersionExecutionIssue.replay_authorized is fixed false"
            )

    @property
    def authorizes_mutation(self) -> bool:
        return False


@dataclass(frozen=True, slots=True, match_args=False)
class TimelineVersionExecution:
    """One seeded item's write-family version-construction outcome."""

    seed: TimelineBoundVersionSeed
    disposition: TimelineVersionExecutionDisposition
    write_address: LegalAddress | None = None
    deltas: tuple[TimelineVersionDelta, ...] = ()
    descendant_policy: TimelineVersionDescendantPolicy = (
        TimelineVersionDescendantPolicy.NONE
    )
    issues: tuple[TimelineVersionExecutionIssue, ...] = ()
    replay_authorized: bool = False

    def __post_init__(self) -> None:
        if type(self.seed) is not TimelineBoundVersionSeed:
            raise TypeError("seed must be an exact TimelineBoundVersionSeed")
        if type(self.disposition) is not TimelineVersionExecutionDisposition:
            raise TypeError("disposition must be TimelineVersionExecutionDisposition")
        if self.write_address is not None and type(self.write_address) is not LegalAddress:
            raise TypeError("write_address must be LegalAddress or None")
        if type(self.deltas) is not tuple or any(
            type(item) is not TimelineVersionDelta for item in self.deltas
        ):
            raise TypeError("deltas must contain exact TimelineVersionDelta values")
        if type(self.descendant_policy) is not TimelineVersionDescendantPolicy:
            raise TypeError("descendant_policy must be TimelineVersionDescendantPolicy")
        if type(self.issues) is not tuple or any(
            type(item) is not TimelineVersionExecutionIssue for item in self.issues
        ):
            raise TypeError("issues must contain exact TimelineVersionExecutionIssue values")
        if type(self.replay_authorized) is not bool or self.replay_authorized:
            raise ValueError("TimelineVersionExecution.replay_authorized is fixed false")
        if self.disposition is TimelineVersionExecutionDisposition.EXECUTED:
            if self.write_address is None:
                raise ValueError("executed item must name the write address")
            if len(self.deltas) != 1:
                raise ValueError("executed item must carry exactly one version delta")
            if self.deltas[0].address != self.write_address:
                raise ValueError("executed delta must land at the write address")
            if self.issues:
                raise ValueError("executed item cannot carry construction issues")
            if (
                self.seed.disposition is TimelineVersionSeedDisposition.SEEDED
                and self.seed.address != self.write_address
            ):
                raise ValueError("seeded bound address must be the write address")
        else:
            if self.deltas:
                raise ValueError("non-executed item cannot carry a version delta")
            if self.descendant_policy is not TimelineVersionDescendantPolicy.NONE:
                raise ValueError("non-executed item cannot request descendant indexing")
            if self.disposition in {
                TimelineVersionExecutionDisposition.FAILED_MISSING_PAYLOAD,
                TimelineVersionExecutionDisposition.FAILED_UNSUPPORTED_ACTION,
            }:
                if not self.issues:
                    raise ValueError("failed item must carry a construction issue")
            elif self.issues:
                raise ValueError("skipped item cannot carry a construction issue")

    @property
    def authorizes_mutation(self) -> bool:
        return False

    @property
    def binds_targets(self) -> bool:
        return False

    @property
    def seeds_versions(self) -> bool:
        return False

    @property
    def executes_versions(self) -> bool:
        return self.disposition is TimelineVersionExecutionDisposition.EXECUTED


@dataclass(frozen=True, slots=True, match_args=False)
class TimelineVersionExecutionAccount:
    """Write-family version executor over ``TimelineBoundVersionSeedAccount``.

    Accepted seeded items may produce ProvisionVersion deltas.  The
    account does not authorize mutation, bind targets, or seed versions.
    """

    seed_account: TimelineBoundVersionSeedAccount
    input_account_root: str
    operation_executions: tuple[TimelineVersionExecution, ...]
    event_executions: tuple[TimelineVersionExecution, ...]
    replay_authorized: bool = False

    def __post_init__(self) -> None:
        if type(self.seed_account) is not TimelineBoundVersionSeedAccount:
            raise TypeError("seed_account must be an exact TimelineBoundVersionSeedAccount")
        _require_account_root(self.input_account_root)
        if self.input_account_root != self.seed_account.input_account_root:
            raise ValueError("version-execution account must reuse the seed-account root")
        if type(self.operation_executions) is not tuple or any(
            type(item) is not TimelineVersionExecution for item in self.operation_executions
        ):
            raise TypeError(
                "operation_executions must contain exact TimelineVersionExecution values"
            )
        if type(self.event_executions) is not tuple or any(
            type(item) is not TimelineVersionExecution for item in self.event_executions
        ):
            raise TypeError(
                "event_executions must contain exact TimelineVersionExecution values"
            )
        if tuple(item.seed for item in self.operation_executions) != self.seed_account.operation_seeds:
            raise ValueError("operation executions must conserve seed items in seed order")
        if tuple(item.seed for item in self.event_executions) != self.seed_account.event_seeds:
            raise ValueError("event executions must conserve seed items in seed order")
        if type(self.replay_authorized) is not bool or self.replay_authorized:
            raise ValueError(
                "TimelineVersionExecutionAccount.replay_authorized is fixed false"
            )

    @property
    def authorizes_mutation(self) -> bool:
        return False

    @property
    def binds_targets(self) -> bool:
        return False

    @property
    def seeds_versions(self) -> bool:
        return False

    @property
    def executes_versions(self) -> bool:
        return True


def skip_timeline_bound_version_execution(
    seed: TimelineBoundVersionSeed,
    *,
    disposition: TimelineVersionExecutionDisposition,
    write_address: LegalAddress | None = None,
) -> TimelineVersionExecution:
    """Record that a seeded item did not produce a write-family delta."""

    if type(seed) is not TimelineBoundVersionSeed:
        raise TypeError("seed must be an exact TimelineBoundVersionSeed")
    if type(disposition) is not TimelineVersionExecutionDisposition:
        raise TypeError("disposition must be TimelineVersionExecutionDisposition")
    if disposition is TimelineVersionExecutionDisposition.EXECUTED:
        raise ValueError("skip cannot use the executed disposition")
    if disposition in {
        TimelineVersionExecutionDisposition.FAILED_MISSING_PAYLOAD,
        TimelineVersionExecutionDisposition.FAILED_UNSUPPORTED_ACTION,
    }:
        raise ValueError("skip cannot use a failed construction disposition")
    return TimelineVersionExecution(
        seed=seed,
        disposition=disposition,
        write_address=write_address,
    )


def execute_timeline_bound_version_seed(
    seed: TimelineBoundVersionSeed,
    operation: LegalOperation,
    *,
    write_address: LegalAddress,
    effective: str,
    enacted: str,
    temporal_expires: str,
    temporal_applicability: Sequence[ScopePredicate],
    operation_applicability: Sequence[ScopePredicate],
    replay_origin: ProvisionWriteOrigin | None,
    inherited_expires: str = "",
) -> TimelineVersionExecution:
    """Construct one write-family ProvisionVersion delta without mutating state.

    The executor does not plan, bind aliases, interpret source text, or
    authorize mutation.  RENUMBER stays skipped so compile can keep that
    family on its existing write path.
    """

    if type(seed) is not TimelineBoundVersionSeed:
        raise TypeError("seed must be an exact TimelineBoundVersionSeed")
    if type(operation) is not LegalOperation:
        raise TypeError("operation must be an exact LegalOperation")
    if type(write_address) is not LegalAddress:
        raise TypeError("write_address must be LegalAddress")
    if type(effective) is not str:
        raise TypeError("effective must be a string")
    if type(enacted) is not str:
        raise TypeError("enacted must be a string")
    if type(temporal_expires) is not str:
        raise TypeError("temporal_expires must be a string")
    if type(inherited_expires) is not str:
        raise TypeError("inherited_expires must be a string")
    if replay_origin is not None and type(replay_origin) is not ProvisionWriteOrigin:
        raise TypeError("replay_origin must be ProvisionWriteOrigin or None")
    if (
        seed.disposition is TimelineVersionSeedDisposition.SEEDED
        and seed.address != write_address
    ):
        raise ValueError("seeded bound address must be the write address")
    if operation.action is StructuralAction.RENUMBER:
        return skip_timeline_bound_version_execution(
            seed,
            disposition=TimelineVersionExecutionDisposition.SKIPPED_RENUMBER_FAMILY,
            write_address=write_address,
        )

    source_statute = operation.source.statute_id if operation.source else "?"
    if operation.action in (
        StructuralAction.REPLACE,
        StructuralAction.INSERT,
        StructuralAction.HEADING_REPLACE,
    ):
        content = operation.payload
    elif is_text_patch_replace(operation):
        content = operation.payload
    elif operation.action is StructuralAction.REPEAL:
        if _DETACHED_HORIZON_REPEAL_TAG in operation.provenance_tags:
            kind, label = write_address.path[-1] if write_address.path else ("section", "")
            content = IRNode(
                kind=IRNodeKind(kind),
                label=label or None,
                attrs={
                    "lawvm_repeal_placeholder": "1",
                    _DETACHED_HORIZON_REPEAL_ATTR: "1",
                },
            )
        else:
            content = None
    else:
        return TimelineVersionExecution(
            seed=seed,
            disposition=TimelineVersionExecutionDisposition.FAILED_UNSUPPORTED_ACTION,
            write_address=write_address,
            issues=(
                TimelineVersionExecutionIssue(
                    kind="unsupported_text_action",
                    message=(
                        "compile_timelines: rejecting text-level op from "
                        f"{source_statute} — action {operation.action!r} is not "
                        "executable in the node timeline lane"
                    ),
                    address=write_address,
                    source_statute=source_statute,
                ),
            ),
        )

    if operation.action is StructuralAction.INSERT and content is None:
        return TimelineVersionExecution(
            seed=seed,
            disposition=TimelineVersionExecutionDisposition.FAILED_MISSING_PAYLOAD,
            write_address=write_address,
            issues=(
                TimelineVersionExecutionIssue(
                    kind="missing_insert_payload",
                    message=(
                        f"compile_timelines: skipping op from {source_statute} — "
                        f"insert payload is missing for target {write_address}"
                    ),
                    address=write_address,
                    source_statute=source_statute,
                ),
            ),
        )
    if (
        (
            operation.action in (StructuralAction.REPLACE, StructuralAction.HEADING_REPLACE)
            or is_text_patch_replace(operation)
        )
        and content is None
    ):
        return TimelineVersionExecution(
            seed=seed,
            disposition=TimelineVersionExecutionDisposition.FAILED_MISSING_PAYLOAD,
            write_address=write_address,
            issues=(
                TimelineVersionExecutionIssue(
                    kind="missing_replace_payload",
                    message=(
                        f"compile_timelines: skipping op from {source_statute} — "
                        f"replace payload is missing for target {write_address}"
                    ),
                    address=write_address,
                    source_statute=source_statute,
                ),
            ),
        )

    expires = temporal_expires
    if operation.action is StructuralAction.REPEAL:
        expires = ""
    repeal_placeholder = content_is_repeal_placeholder(content)
    if (
        not expires
        and (
            operation.action in (StructuralAction.REPLACE, StructuralAction.INSERT)
            or is_text_patch_replace(operation)
        )
        and not repeal_placeholder
    ):
        expires = inherited_expires
    variant_kind = "temporary" if expires else "permanent"
    applicability = (
        tuple(temporal_applicability)
        if temporal_applicability
        else tuple(operation_applicability)
    )
    version = ProvisionVersion(
        effective=effective,
        enacted=enacted,
        expires=expires,
        variant_kind=variant_kind,
        content=content,
        source=operation.source,
        operation_sequence=operation.sequence,
        applicability=list(applicability),
        content_hash=irnode_content_hash(content),
        replay_origin=replay_origin,
        snapshot_ownership=name_timeline_snapshot_ownership(
            content=content,
            named_ownership=operation.snapshot_ownership,
        ).value,
    )
    if operation.action is StructuralAction.REPLACE:
        descendant_policy = TimelineVersionDescendantPolicy.ALL
    elif operation.action is StructuralAction.INSERT:
        descendant_policy = TimelineVersionDescendantPolicy.REQUESTED
    else:
        descendant_policy = TimelineVersionDescendantPolicy.NONE
    return TimelineVersionExecution(
        seed=seed,
        disposition=TimelineVersionExecutionDisposition.EXECUTED,
        write_address=write_address,
        deltas=(TimelineVersionDelta(address=write_address, version=version),),
        descendant_policy=descendant_policy,
    )


def assemble_timeline_version_execution_account(
    seed_account: TimelineBoundVersionSeedAccount,
    *,
    operation_executions: Sequence[TimelineVersionExecution] = (),
) -> TimelineVersionExecutionAccount:
    """Conserve every seed item, filling unexecuted rows with typed skips."""

    if type(seed_account) is not TimelineBoundVersionSeedAccount:
        raise TypeError("seed_account must be an exact TimelineBoundVersionSeedAccount")
    by_coordinate: dict[int, TimelineVersionExecution] = {}
    for execution in operation_executions:
        if type(execution) is not TimelineVersionExecution:
            raise TypeError("operation_executions must contain exact TimelineVersionExecution values")
        coordinate = execution.seed.binding.work_item.occurrence_ref.occurrence_coordinate
        if coordinate in by_coordinate:
            raise ValueError("duplicate version execution for one seed coordinate")
        by_coordinate[coordinate] = execution

    def _skip_for(seed: TimelineBoundVersionSeed) -> TimelineVersionExecution:
        if seed.disposition is TimelineVersionSeedDisposition.SEEDED:
            disposition = TimelineVersionExecutionDisposition.SKIPPED_PREWRITE
        else:
            disposition = _SKIP_DISPOSITION_BY_SEED[seed.disposition]
        return skip_timeline_bound_version_execution(seed, disposition=disposition)

    assembled_operations: list[TimelineVersionExecution] = []
    for seed in seed_account.operation_seeds:
        coordinate = seed.binding.work_item.occurrence_ref.occurrence_coordinate
        execution = by_coordinate.pop(coordinate, None)
        if execution is None:
            assembled_operations.append(_skip_for(seed))
            continue
        if execution.seed is not seed:
            raise ValueError("version execution must reuse the exact seed item")
        assembled_operations.append(execution)
    if by_coordinate:
        raise ValueError("version execution does not belong to this seed account")
    return TimelineVersionExecutionAccount(
        seed_account=seed_account,
        input_account_root=seed_account.input_account_root,
        operation_executions=tuple(assembled_operations),
        event_executions=tuple(
            _skip_for(seed) for seed in seed_account.event_seeds
        ),
    )


class TimelineSnapshotOwnership(StrEnum):
    """How one indexed version owns its descendant surface."""

    COMPLETE_SUBTREE = "complete_subtree"
    SPARSE_OVERLAY = "sparse_overlay"
    NODE_ONLY = "node_only"
    TOMBSTONE = "tombstone"
    UNRESOLVED = "unresolved"


def name_timeline_snapshot_ownership(
    *,
    content: IRNode | None,
    completeness_kind: str = "",
    tail_policy: str = "",
    named_ownership: str = "unresolved",
) -> TimelineSnapshotOwnership:
    """Name snapshot ownership from typed completeness, never from attrs."""

    if content is None or (
        type(content) is IRNode and content_is_repeal_placeholder(content)
    ):
        return TimelineSnapshotOwnership.TOMBSTONE
    if named_ownership in {
        TimelineSnapshotOwnership.COMPLETE_SUBTREE,
        TimelineSnapshotOwnership.SPARSE_OVERLAY,
        TimelineSnapshotOwnership.NODE_ONLY,
        TimelineSnapshotOwnership.TOMBSTONE,
    }:
        return TimelineSnapshotOwnership(named_ownership)
    if (
        completeness_kind == "complete"
        and tail_policy == "replace_if_target_scope_requires"
    ):
        return TimelineSnapshotOwnership.COMPLETE_SUBTREE
    if completeness_kind.startswith("sparse"):
        return TimelineSnapshotOwnership.SPARSE_OVERLAY
    return TimelineSnapshotOwnership.NODE_ONLY


def classify_timeline_snapshot_ownership(
    version: ProvisionVersion,
) -> TimelineSnapshotOwnership:
    """Name snapshot ownership from the version's typed field."""

    if type(version) is not ProvisionVersion:
        raise TypeError("version must be an exact ProvisionVersion")
    return name_timeline_snapshot_ownership(
        content=version.content,
        named_ownership=version.snapshot_ownership,
    )


class TimelineVersionIndexDisposition(StrEnum):
    """Whether one executed bound item was indexed at its landed address."""

    INDEXED = "indexed"
    SKIPPED_UNBOUND = "skipped_unbound"
    SKIPPED_WITHHELD = "skipped_withheld"
    SKIPPED_EXCLUDED = "skipped_excluded"
    SKIPPED_UNAVAILABLE = "skipped_unavailable"
    SKIPPED_NOT_REQUIRED = "skipped_not_required"
    SKIPPED_RENUMBER_FAMILY = "skipped_renumber_family"
    SKIPPED_PREWRITE = "skipped_prewrite"
    SKIPPED_FAILED = "skipped_failed"


_INDEX_DISPOSITION_BY_EXECUTION = {
    TimelineVersionExecutionDisposition.SKIPPED_UNBOUND: (
        TimelineVersionIndexDisposition.SKIPPED_UNBOUND
    ),
    TimelineVersionExecutionDisposition.SKIPPED_WITHHELD: (
        TimelineVersionIndexDisposition.SKIPPED_WITHHELD
    ),
    TimelineVersionExecutionDisposition.SKIPPED_EXCLUDED: (
        TimelineVersionIndexDisposition.SKIPPED_EXCLUDED
    ),
    TimelineVersionExecutionDisposition.SKIPPED_UNAVAILABLE: (
        TimelineVersionIndexDisposition.SKIPPED_UNAVAILABLE
    ),
    TimelineVersionExecutionDisposition.SKIPPED_NOT_REQUIRED: (
        TimelineVersionIndexDisposition.SKIPPED_NOT_REQUIRED
    ),
    TimelineVersionExecutionDisposition.SKIPPED_RENUMBER_FAMILY: (
        TimelineVersionIndexDisposition.SKIPPED_RENUMBER_FAMILY
    ),
    TimelineVersionExecutionDisposition.SKIPPED_PREWRITE: (
        TimelineVersionIndexDisposition.SKIPPED_PREWRITE
    ),
    TimelineVersionExecutionDisposition.FAILED_MISSING_PAYLOAD: (
        TimelineVersionIndexDisposition.SKIPPED_FAILED
    ),
    TimelineVersionExecutionDisposition.FAILED_UNSUPPORTED_ACTION: (
        TimelineVersionIndexDisposition.SKIPPED_FAILED
    ),
}


@dataclass(frozen=True, slots=True, match_args=False)
class TimelineVersionIndexItem:
    """One executed item's landed ProvisionVersion at an owned address."""

    execution: TimelineVersionExecution
    disposition: TimelineVersionIndexDisposition
    address: LegalAddress | None = None
    version: ProvisionVersion | None = None
    snapshot_ownership: TimelineSnapshotOwnership | None = None
    replay_authorized: bool = False

    def __post_init__(self) -> None:
        if type(self.execution) is not TimelineVersionExecution:
            raise TypeError("execution must be an exact TimelineVersionExecution")
        if type(self.disposition) is not TimelineVersionIndexDisposition:
            raise TypeError("disposition must be TimelineVersionIndexDisposition")
        if self.address is not None and type(self.address) is not LegalAddress:
            raise TypeError("address must be LegalAddress or None")
        if self.version is not None and type(self.version) is not ProvisionVersion:
            raise TypeError("version must be ProvisionVersion or None")
        if (
            self.snapshot_ownership is not None
            and type(self.snapshot_ownership) is not TimelineSnapshotOwnership
        ):
            raise TypeError("snapshot_ownership must be TimelineSnapshotOwnership or None")
        if type(self.replay_authorized) is not bool or self.replay_authorized:
            raise ValueError("TimelineVersionIndexItem.replay_authorized is fixed false")
        if self.disposition is TimelineVersionIndexDisposition.INDEXED:
            if self.address is None or self.version is None:
                raise ValueError("indexed item must carry an address and ProvisionVersion")
            if self.snapshot_ownership is None:
                raise ValueError("indexed item must name snapshot ownership")
            if self.snapshot_ownership is TimelineSnapshotOwnership.UNRESOLVED:
                raise ValueError("indexed item cannot leave snapshot ownership unresolved")
            if self.execution.disposition is not TimelineVersionExecutionDisposition.EXECUTED:
                raise ValueError("indexed item must reuse an executed version")
            if self.execution.write_address != self.address:
                raise ValueError("indexed address must reuse the executed write address")
            if self.execution.deltas[0].version is not self.version:
                raise ValueError("indexed version must reuse the executed delta")
        elif (
            self.address is not None
            or self.version is not None
            or self.snapshot_ownership is not None
        ):
            raise ValueError("non-indexed item cannot carry a version assignment")

    @property
    def authorizes_mutation(self) -> bool:
        return False

    @property
    def binds_targets(self) -> bool:
        return False

    @property
    def seeds_versions(self) -> bool:
        return False

    @property
    def executes_versions(self) -> bool:
        return False

    @property
    def indexes_versions(self) -> bool:
        return self.disposition is TimelineVersionIndexDisposition.INDEXED


@dataclass(frozen=True, slots=True, match_args=False)
class TimelineVersionIndexAccount:
    """Typed index of already-executed bound versions.

    EXECUTED items cite the landed ProvisionVersion at the write address.
    The account does not execute, seed, bind, or authorize mutation.
    """

    execution_account: TimelineVersionExecutionAccount
    input_account_root: str
    operation_items: tuple[TimelineVersionIndexItem, ...]
    event_items: tuple[TimelineVersionIndexItem, ...]
    replay_authorized: bool = False

    def __post_init__(self) -> None:
        if type(self.execution_account) is not TimelineVersionExecutionAccount:
            raise TypeError("execution_account must be an exact TimelineVersionExecutionAccount")
        _require_account_root(self.input_account_root)
        if self.input_account_root != self.execution_account.input_account_root:
            raise ValueError("version-index account must reuse the execution-account root")
        if type(self.operation_items) is not tuple or any(
            type(item) is not TimelineVersionIndexItem for item in self.operation_items
        ):
            raise TypeError("operation_items must contain exact TimelineVersionIndexItem values")
        if type(self.event_items) is not tuple or any(
            type(item) is not TimelineVersionIndexItem for item in self.event_items
        ):
            raise TypeError("event_items must contain exact TimelineVersionIndexItem values")
        if tuple(item.execution for item in self.operation_items) != self.execution_account.operation_executions:
            raise ValueError("operation index items must conserve executions in execution order")
        if tuple(item.execution for item in self.event_items) != self.execution_account.event_executions:
            raise ValueError("event index items must conserve executions in execution order")
        if type(self.replay_authorized) is not bool or self.replay_authorized:
            raise ValueError("TimelineVersionIndexAccount.replay_authorized is fixed false")

    @property
    def authorizes_mutation(self) -> bool:
        return False

    @property
    def binds_targets(self) -> bool:
        return False

    @property
    def seeds_versions(self) -> bool:
        return False

    @property
    def executes_versions(self) -> bool:
        return False

    @property
    def indexes_versions(self) -> bool:
        return True

    @property
    def names_snapshot_ownership(self) -> bool:
        return True


def assemble_timeline_version_index(
    execution_account: TimelineVersionExecutionAccount,
    *,
    versions_by_address: Mapping[LegalAddress, Any],
) -> TimelineVersionIndexAccount:
    """Index each executed bound version against the completed address map."""

    if type(execution_account) is not TimelineVersionExecutionAccount:
        raise TypeError("execution_account must be an exact TimelineVersionExecutionAccount")

    def _index_item(execution: TimelineVersionExecution) -> TimelineVersionIndexItem:
        if execution.disposition is TimelineVersionExecutionDisposition.EXECUTED:
            write_address = execution.write_address
            if write_address is None:
                raise ValueError("executed item must name the write address")
            landed = execution.deltas[0].version
            versions = _timeline_versions_at(versions_by_address, write_address)
            # Standalone expire/suspend may cap the landed object via replace.
            if not any(
                version is landed
                or (
                    version.effective == landed.effective
                    and version.enacted == landed.enacted
                    and version.operation_sequence == landed.operation_sequence
                    and version.content_hash == landed.content_hash
                )
                for version in versions
            ):
                raise ValueError("executed version is not present at the write address")
            return TimelineVersionIndexItem(
                execution=execution,
                disposition=TimelineVersionIndexDisposition.INDEXED,
                address=write_address,
                version=landed,
                snapshot_ownership=classify_timeline_snapshot_ownership(landed),
            )
        return TimelineVersionIndexItem(
            execution=execution,
            disposition=_INDEX_DISPOSITION_BY_EXECUTION[execution.disposition],
        )

    return TimelineVersionIndexAccount(
        execution_account=execution_account,
        input_account_root=execution_account.input_account_root,
        operation_items=tuple(
            _index_item(execution) for execution in execution_account.operation_executions
        ),
        event_items=tuple(
            _index_item(execution) for execution in execution_account.event_executions
        ),
    )


TIMELINE_COMPLETE_VERSION_INDEX_SCHEMA = (
    "timeline.complete_version_index_account.internal.v1"
)
# V4 bumps V3 by committing the total producer-identity join (status /
# residuals / occurrence_id) instead of an optional occurrence_id alone
# (`B5-2`/`B4-4`). Internal-only and unpersisted: no public consumer and no
# durable schema freeze, so no crosswalk is required.
_TIMELINE_HISTORY_OCCURRENCE_ROOT_SCHEMA = (
    "timeline.history_occurrence.candidate.internal.v4"
)
_TIMELINE_HISTORY_OCCURRENCE_ROOT_SCHEMA_PREVIOUS = (
    "timeline.history_occurrence.candidate.internal.v3"
)
_TIMELINE_HISTORY_OCCURRENCE_ROOT_NO_CONSUMER_NO_PERSISTENCE = True
_PRODUCER_IDENTITY_PLAN_UNAVAILABLE_RESIDUAL = (
    "TIMELINE_HISTORY_PRODUCER_IDENTITY_PLAN_UNAVAILABLE"
)
_PRODUCER_IDENTITY_JOIN_MISSING_RESIDUAL = (
    "TIMELINE_HISTORY_PRODUCER_IDENTITY_JOIN_MISSING"
)


@dataclass(frozen=True, slots=True, match_args=False)
class TimelineHistoryOccurrenceReceipt:
    """One terminal receipt for one candidate occurrence in the complete index.

    `A-11` requires exactly one terminal receipt per candidate occurrence,
    including base seeds, duplicate occurrences, and non-indexed
    candidates. ``sequence`` is the occurrence's position within its own
    declared population order; `A-17` fixes that this is source-local
    accounting evidence, never a legal precedence relation.  Internal only:
    no public schema id and no public ``to_wire()`` projection (`B2-1`) --
    ``_canonical_body`` exists solely so the complete index root can commit
    this receipt's fields; it is not an artifact.
    """

    population_kind: TimelineHistoryOriginKind
    disposition: TimelineVersionIndexDisposition
    sequence: int
    occurrence_root: str

    def __post_init__(self) -> None:
        if type(self.population_kind) is not TimelineHistoryOriginKind:
            raise TypeError(
                "TimelineHistoryOccurrenceReceipt.population_kind must be "
                "TimelineHistoryOriginKind"
            )
        if type(self.disposition) is not TimelineVersionIndexDisposition:
            raise TypeError(
                "TimelineHistoryOccurrenceReceipt.disposition must be "
                "TimelineVersionIndexDisposition"
            )
        if type(self.sequence) is not int or self.sequence < 0:
            raise ValueError(
                "TimelineHistoryOccurrenceReceipt.sequence must be a "
                "non-negative int"
            )
        _require_account_root(self.occurrence_root)

    def _canonical_body(self) -> dict[str, WireValue]:
        return {
            "population_kind": self.population_kind.value,
            "disposition": self.disposition.value,
            "sequence": self.sequence,
            "occurrence_root": self.occurrence_root,
        }


@dataclass(frozen=True, slots=True, match_args=False)
class TimelineHistoryCandidateOccurrence:
    """Typed A-20 candidate-occurrence identity projection (`B5-2`/`B4-4`).

    Available for indexed, skipped, withheld, excluded, unavailable, and
    failed rows. Commits the currently owned A-20 facts plus complete
    replay/origin identity and the producer's total typed identity join.
    Deliberately excludes terminal disposition, operation sequence, receipt
    sequence, and list order from identity; disposition remains accounting
    evidence on the receipt only (`A-17`, `B2-5`, `B4-4`).
    """

    population_kind: TimelineHistoryOriginKind
    subject: JsonValue | None
    source_instrument_id: str | None
    source_anchor: JsonValue | None
    effective: str | None
    enacted: str | None
    expires: str | None
    variant_kind: str | None
    applicability: tuple[tuple[str, tuple[str, ...]], ...]
    content_hash: str | None
    snapshot_ownership: str | None
    replay_origin_op_id: str | None
    replay_origin_action: str | None
    replay_origin_original_target: JsonValue | None
    replay_origin_landed_target: JsonValue | None
    replay_origin_declared_destination: JsonValue | None
    replay_origin_resolved_effective: str | None
    producer_identity: TimelinePlanOperationIdentity | None = None
    event_id: str | None = None
    event_kind: str | None = None

    def __post_init__(self) -> None:
        if type(self.population_kind) is not TimelineHistoryOriginKind:
            raise TypeError(
                "TimelineHistoryCandidateOccurrence.population_kind must be "
                "TimelineHistoryOriginKind"
            )
        if type(self.applicability) is not tuple:
            raise TypeError(
                "TimelineHistoryCandidateOccurrence.applicability must be a tuple"
            )
        if self.producer_identity is not None and type(
            self.producer_identity
        ) is not TimelinePlanOperationIdentity:
            raise TypeError(
                "TimelineHistoryCandidateOccurrence.producer_identity must be "
                "TimelinePlanOperationIdentity or None"
            )
        if (
            self.population_kind is TimelineHistoryOriginKind.EXECUTED_OPERATION
            and self.producer_identity is None
        ):
            raise ValueError(
                "operation candidate occurrences require a total producer "
                "identity join (B5-2)"
            )

    @property
    def producer_occurrence_id(self) -> str | None:
        """Convenience view of the joined producer occurrence_id, if any."""

        if self.producer_identity is None:
            return None
        return self.producer_identity.occurrence_id

    def occurrence_root(self) -> str:
        """Domain-separated occurrence identity root (`A-20`, `B5-2`)."""

        return semantic_hash(
            {
                "schema": _TIMELINE_HISTORY_OCCURRENCE_ROOT_SCHEMA,
                "population_kind": self.population_kind.value,
                "subject": self.subject,
                "source_instrument_id": self.source_instrument_id,
                "source_anchor": self.source_anchor,
                "effective": self.effective,
                "enacted": self.enacted,
                "expires": self.expires,
                "variant_kind": self.variant_kind,
                "applicability": list(self.applicability),
                "content_hash": self.content_hash,
                "snapshot_ownership": self.snapshot_ownership,
                "producer_identity": (
                    None
                    if self.producer_identity is None
                    else self.producer_identity.to_wire()
                ),
                "replay_origin": {
                    "op_id": self.replay_origin_op_id,
                    "action": self.replay_origin_action,
                    "original_target": self.replay_origin_original_target,
                    "landed_target": self.replay_origin_landed_target,
                    "declared_destination": (
                        self.replay_origin_declared_destination
                    ),
                    "resolved_effective": self.replay_origin_resolved_effective,
                },
                "event_id": self.event_id,
                "event_kind": self.event_kind,
            }
        )


def _address_structural_identity(
    address: LegalAddress | None,
) -> JsonValue | None:
    """Lossless structural address projection retaining ordinals (`B4-4`).

    ``LegalAddress.__str__`` omits sparse ordinals; candidate identity must
    retain every identity-bearing axis including ordinals and compartment root.
    """

    if address is None:
        return None
    return {
        "path": [[kind_str(kind), label] for kind, label in address.path],
        "special": address.special.value if address.special is not None else None,
        "ordinals": [list(pair) for pair in address.ordinals],
        "root": address.root,
        "identity_token": legal_address_identity_token(address),
    }


def _applicability_projection(
    predicates: Sequence[ScopePredicate] | Sequence[Any],
) -> tuple[tuple[str, tuple[str, ...]], ...]:
    rows: list[tuple[str, tuple[str, ...]]] = []
    for predicate in predicates:
        dimension = getattr(predicate, "dimension", None)
        includes = getattr(predicate, "includes", ())
        if type(dimension) is not str:
            continue
        rows.append((dimension, tuple(sorted(includes))))
    return tuple(rows)


def _replay_origin_projection(
    replay_origin: ProvisionWriteOrigin | None,
) -> tuple[
    str | None,
    str | None,
    JsonValue | None,
    JsonValue | None,
    JsonValue | None,
    str | None,
]:
    if replay_origin is None:
        return (None, None, None, None, None, None)
    return (
        replay_origin.op_id,
        replay_origin.action.value,
        _address_structural_identity(replay_origin.original_target),
        _address_structural_identity(replay_origin.landed_target),
        _address_structural_identity(replay_origin.declared_destination),
        replay_origin.resolved_effective or None,
    )


def join_timeline_history_producer_identity(
    *,
    occurrence_coordinate: int,
    plan: TimelineCompilationPlan,
    plan_operations: Mapping[int, TimelinePlanOperation],
) -> TimelinePlanOperationIdentity:
    """Total producer-identity join for one operation coordinate (`B5-2`).

    Never silently omits identity via nullable ``.get(...)->None``. When the
    plan row is present, return its owned identity (including status and
    residuals even when ``occurrence_id`` is absent). When the plan observer
    is unavailable and the coordinate is missing, emit a committed typed
    residual rather than dropping the axis.
    """

    if type(occurrence_coordinate) is not int or occurrence_coordinate < 0:
        raise ValueError(
            "occurrence_coordinate must be a non-negative int for producer "
            "identity join"
        )
    if type(plan) is not TimelineCompilationPlan:
        raise TypeError(
            "join_timeline_history_producer_identity requires an exact "
            "TimelineCompilationPlan"
        )
    plan_operation = plan_operations.get(occurrence_coordinate)
    if plan_operation is not None:
        return plan_operation.reference.identity
    if plan.observation_status == "unavailable":
        return TimelinePlanOperationIdentity(
            identity_status="unavailable",
            residual_codes=(_PRODUCER_IDENTITY_PLAN_UNAVAILABLE_RESIDUAL,),
        )
    return TimelinePlanOperationIdentity(
        identity_status="unavailable",
        residual_codes=(_PRODUCER_IDENTITY_JOIN_MISSING_RESIDUAL,),
    )


def project_timeline_history_candidate_occurrence(
    item: "TimelineVersionIndexItem",
    *,
    population_kind: TimelineHistoryOriginKind,
    plan_operation: TimelinePlanOperation | None = None,
    plan_event: TimelinePlanEvent | None = None,
    producer_identity: TimelinePlanOperationIdentity | None = None,
) -> TimelineHistoryCandidateOccurrence:
    """Project typed A-20 candidate identity for one index item (`B5-2`).

    Indexed rows prefer the landed :class:`ProvisionVersion` facts and the
    complete :class:`ProvisionWriteOrigin`. Non-indexed rows (skipped /
    withheld / excluded / unavailable / failed) remain identifiable from the
    binding work item and the matching plan operation/event facts so distinct
    source instruments or subjects never collapse onto one occurrence root.
    Terminal disposition stays on the receipt, not the candidate identity.
    Operation populations require a total producer-identity join.
    """

    version = item.version
    work_item = item.execution.seed.binding.work_item
    if population_kind is TimelineHistoryOriginKind.EXECUTED_OPERATION:
        if producer_identity is not None:
            joined_identity = producer_identity
        elif plan_operation is not None:
            joined_identity = plan_operation.reference.identity
        else:
            joined_identity = TimelinePlanOperationIdentity(
                identity_status="unavailable",
                residual_codes=(_PRODUCER_IDENTITY_JOIN_MISSING_RESIDUAL,),
            )
    else:
        joined_identity = producer_identity
    if version is not None:
        source = version.source
        (
            origin_op_id,
            origin_action,
            origin_original,
            origin_landed,
            origin_destination,
            origin_effective,
        ) = _replay_origin_projection(version.replay_origin)
        return TimelineHistoryCandidateOccurrence(
            population_kind=population_kind,
            subject=_address_structural_identity(item.address),
            source_instrument_id=(
                source.statute_id if source is not None else None
            ),
            source_anchor=(
                source.source_anchor.as_jsonable()
                if source is not None and source.source_anchor is not None
                else None
            ),
            effective=version.effective,
            enacted=version.enacted,
            expires=version.expires or None,
            variant_kind=version.variant_kind,
            applicability=_applicability_projection(version.applicability),
            content_hash=version.content_hash,
            snapshot_ownership=version.snapshot_ownership or None,
            replay_origin_op_id=origin_op_id,
            replay_origin_action=origin_action,
            replay_origin_original_target=origin_original,
            replay_origin_landed_target=origin_landed,
            replay_origin_declared_destination=origin_destination,
            replay_origin_resolved_effective=origin_effective,
            producer_identity=joined_identity,
            event_id=plan_event.event_id if plan_event is not None else None,
            event_kind=plan_event.kind if plan_event is not None else None,
        )

    subject = _address_structural_identity(work_item.named_source_target)
    if subject is None and plan_operation is not None:
        subject = _address_structural_identity(plan_operation.reference.target)
    if plan_operation is not None:
        return TimelineHistoryCandidateOccurrence(
            population_kind=population_kind,
            subject=subject,
            source_instrument_id=plan_operation.reference.source_statute or None,
            source_anchor=None,
            effective=plan_operation.effective or None,
            enacted=None,
            expires=None,
            variant_kind=None,
            applicability=tuple(
                (predicate.dimension, predicate.includes)
                for predicate in plan_operation.applicability
            ),
            content_hash=None,
            snapshot_ownership=None,
            replay_origin_op_id=plan_operation.reference.operation_id,
            replay_origin_action=plan_operation.action,
            replay_origin_original_target=_address_structural_identity(
                plan_operation.reference.target
            ),
            replay_origin_landed_target=subject,
            replay_origin_declared_destination=None,
            replay_origin_resolved_effective=plan_operation.effective or None,
            producer_identity=joined_identity,
            event_id=None,
            event_kind=None,
        )
    if plan_event is not None:
        return TimelineHistoryCandidateOccurrence(
            population_kind=population_kind,
            subject=subject,
            source_instrument_id=plan_event.source_statute or None,
            source_anchor=None,
            effective=plan_event.effective or None,
            enacted=None,
            expires=plan_event.expires or None,
            variant_kind=None,
            applicability=(),
            content_hash=None,
            snapshot_ownership=None,
            replay_origin_op_id=None,
            replay_origin_action=None,
            replay_origin_original_target=None,
            replay_origin_landed_target=None,
            replay_origin_declared_destination=None,
            replay_origin_resolved_effective=None,
            producer_identity=None,
            event_id=plan_event.event_id,
            event_kind=plan_event.kind,
        )
    return TimelineHistoryCandidateOccurrence(
        population_kind=population_kind,
        subject=subject,
        source_instrument_id=None,
        source_anchor=None,
        effective=None,
        enacted=None,
        expires=None,
        variant_kind=None,
        applicability=(),
        content_hash=None,
        snapshot_ownership=None,
        replay_origin_op_id=None,
        replay_origin_action=None,
        replay_origin_original_target=None,
        replay_origin_landed_target=None,
        replay_origin_declared_destination=None,
        replay_origin_resolved_effective=None,
        producer_identity=joined_identity,
    )


@dataclass(frozen=True, slots=True, match_args=False)
class TimelineCompleteVersionIndexAccount:
    """Canonical complete version-index account (Packet A V2 `A-10`, `A-11`).

    Retains the exact legacy :class:`TimelineVersionIndexAccount` as a named
    compatibility projection and commits base/operation/event receipts under
    one complete index root bound to the exact complete-history-input root
    (`B3-2`/`PB-3`). Packet B migration-produced and committed-contribution
    populations stay empty by construction. Internal only: no public schema
    id, no ``to_wire()``, and no permission/capability surface (`B2-1`,
    `B2-6`, `B3-3`).
    """

    legacy_index_account: TimelineVersionIndexAccount
    complete_history_input_root: str
    finalized_map_root: str
    base_receipts: tuple[TimelineHistoryOccurrenceReceipt, ...] = ()
    operation_receipts: tuple[TimelineHistoryOccurrenceReceipt, ...] = ()
    event_receipts: tuple[TimelineHistoryOccurrenceReceipt, ...] = ()
    migration_receipts: tuple[TimelineHistoryOccurrenceReceipt, ...] = ()
    contribution_receipts: tuple[TimelineHistoryOccurrenceReceipt, ...] = ()
    schema: str = TIMELINE_COMPLETE_VERSION_INDEX_SCHEMA

    def __post_init__(self) -> None:
        if self.schema != TIMELINE_COMPLETE_VERSION_INDEX_SCHEMA:
            raise ValueError(
                "TimelineCompleteVersionIndexAccount.schema is not supported"
            )
        if type(self.legacy_index_account) is not TimelineVersionIndexAccount:
            raise TypeError(
                "TimelineCompleteVersionIndexAccount.legacy_index_account must "
                "be an exact TimelineVersionIndexAccount"
            )
        _require_account_root(self.complete_history_input_root)
        _require_account_root(self.finalized_map_root)
        for name, receipts, kind in (
            ("base_receipts", self.base_receipts, TimelineHistoryOriginKind.BASE_VERSION),
            (
                "operation_receipts",
                self.operation_receipts,
                TimelineHistoryOriginKind.EXECUTED_OPERATION,
            ),
            (
                "event_receipts",
                self.event_receipts,
                TimelineHistoryOriginKind.TEMPORAL_EVENT,
            ),
            (
                "migration_receipts",
                self.migration_receipts,
                TimelineHistoryOriginKind.MIGRATION_PRODUCED,
            ),
            (
                "contribution_receipts",
                self.contribution_receipts,
                TimelineHistoryOriginKind.COMMITTED_CONTRIBUTION,
            ),
        ):
            if type(receipts) is not tuple or any(
                type(item) is not TimelineHistoryOccurrenceReceipt for item in receipts
            ):
                raise TypeError(
                    f"TimelineCompleteVersionIndexAccount.{name} must contain "
                    "exact TimelineHistoryOccurrenceReceipt values"
                )
            if any(item.population_kind is not kind for item in receipts):
                raise ValueError(
                    f"TimelineCompleteVersionIndexAccount.{name} must carry "
                    f"only {kind.value} receipts"
                )
            if tuple(item.sequence for item in receipts) != tuple(
                range(len(receipts))
            ):
                raise ValueError(
                    f"TimelineCompleteVersionIndexAccount.{name} must number "
                    "receipts by declared population order (A-17)"
                )
        if len(self.operation_receipts) != len(self.legacy_index_account.operation_items):
            raise ValueError(
                "operation_receipts must conserve the legacy operation_items "
                "population 1:1"
            )
        if len(self.event_receipts) != len(self.legacy_index_account.event_items):
            raise ValueError(
                "event_receipts must conserve the legacy event_items "
                "population 1:1"
            )
        if self.migration_receipts:
            raise ValueError(
                "TimelineCompleteVersionIndexAccount.migration_receipts is "
                "declared but proved empty in Packet B; no migration-produced "
                "version population exists at this compile stage today"
            )
        if self.contribution_receipts:
            raise ValueError(
                "TimelineCompleteVersionIndexAccount.contribution_receipts is "
                "declared but must be empty in Packet B (A-34 scope 8)"
            )

    @property
    def complete_index_root(self) -> str:
        """Canonical complete index root over every population (`A-11`, `A-15`).

        Binds the exact complete-history-input root (`B3-2`), not the legacy
        input-account root. Domain-separated from both legacy roots. Also
        binds ``finalized_map_root`` (`B8-2`) so a map carrying an
        unreceipted extra address/version cannot retain a prior complete
        index root even before ``TimelineVersionIndexFinalization``'s
        reverse-coverage check runs.
        """

        return semantic_hash(
            {
                "schema": self.schema,
                "complete_history_input_root": self.complete_history_input_root,
                "legacy_input_account_root": self.legacy_index_account.input_account_root,
                "finalized_map_root": self.finalized_map_root,
                "base_receipts": [r._canonical_body() for r in self.base_receipts],
                "operation_receipts": [
                    r._canonical_body() for r in self.operation_receipts
                ],
                "event_receipts": [r._canonical_body() for r in self.event_receipts],
                "migration_receipts": [
                    r._canonical_body() for r in self.migration_receipts
                ],
                "contribution_receipts": [
                    r._canonical_body() for r in self.contribution_receipts
                ],
            }
        )


@dataclass(frozen=True, slots=True, match_args=False)
class TimelineHistoryBaseOccurrencePopulation:
    """Typed base-seed occurrence population joining complete+execution (`B6-1`)."""

    occurrence_roots: tuple[str, ...]
    row_count: int
    population_root: str
    complete_history_input_root: str
    input_account_root: str

    def __post_init__(self) -> None:
        if type(self.occurrence_roots) is not tuple:
            raise TypeError(
                "TimelineHistoryBaseOccurrencePopulation.occurrence_roots "
                "must be a tuple"
            )
        for occurrence_root in self.occurrence_roots:
            _require_account_root(occurrence_root)
        if type(self.row_count) is not int or self.row_count < 0:
            raise ValueError(
                "TimelineHistoryBaseOccurrencePopulation.row_count must be a "
                "non-negative int"
            )
        if self.row_count != len(self.occurrence_roots):
            raise ValueError(
                "TimelineHistoryBaseOccurrencePopulation.row_count must equal "
                "len(occurrence_roots)"
            )
        _require_account_root(self.population_root)
        _require_account_root(self.complete_history_input_root)
        _require_account_root(self.input_account_root)
        expected_population_root = semantic_hash(
            {
                "schema": "lawvm.timeline_history_base_occurrence_population.v1",
                "occurrence_roots": list(self.occurrence_roots),
                "complete_history_input_root": self.complete_history_input_root,
                "input_account_root": self.input_account_root,
            }
        )
        if self.population_root != expected_population_root:
            raise ValueError(
                "TimelineHistoryBaseOccurrencePopulation.population_root does "
                "not join its rows and account roots (B6-1)"
            )

    @classmethod
    def build(
        cls,
        *,
        occurrence_roots: tuple[str, ...],
        complete_history_input_root: str,
        input_account_root: str,
    ) -> "TimelineHistoryBaseOccurrencePopulation":
        population_root = semantic_hash(
            {
                "schema": "lawvm.timeline_history_base_occurrence_population.v1",
                "occurrence_roots": list(occurrence_roots),
                "complete_history_input_root": complete_history_input_root,
                "input_account_root": input_account_root,
            }
        )
        return cls(
            occurrence_roots=occurrence_roots,
            row_count=len(occurrence_roots),
            population_root=population_root,
            complete_history_input_root=complete_history_input_root,
            input_account_root=input_account_root,
        )


def _temporal_event_root_from_ordered_events(
    events: tuple[TemporalEvent, ...],
) -> str:
    """Recompute the legacy, order-independent input-account temporal-event
    root from the exact event tuple (byte-stable compatibility projection).

    Uses the same sorted-row projection and population-root owner as
    ``_build_timeline_compilation_input_account``
    (``_timeline_input_rows_root``) so it stays byte-identical to
    ``TimelineCompilationInputAccount.temporal_event_root`` for any tuple
    carrying the same rows, regardless of order. This root is deliberately
    NOT order-sensitive -- Sol AMEND
    ``sol_adjudication_2026-08-22_fi_bplus_packet_b_v7.md`` found that a
    same-count *reordering* of two distinct events retains this root
    unchanged, so it cannot alone detect a reordered-event forge. The
    order-sensitive join is :func:`_ordered_temporal_event_root_from_tuple`
    (`B8-1`).
    """

    from lawvm.core.timeline import (
        _timeline_input_rows_root,
        _timeline_input_temporal_event_projection,
    )

    temporal_rows: list[JsonValue] = []
    for event in events:
        try:
            temporal_rows.append(_timeline_input_temporal_event_projection(event))
        except (TypeError, ValueError):
            if type(event) is TemporalEvent:
                temporal_rows.append(
                    {
                        "event_id": event.event_id,
                        "kind": event.kind,
                        "effective": event.effective,
                        "projection_status": "unavailable",
                    }
                )
            else:
                raise
    return _timeline_input_rows_root(
        "lawvm.timeline_input.temporal_events.v1", temporal_rows
    )


def _ordered_temporal_event_root_from_tuple(
    events: tuple[TemporalEvent, ...],
) -> str:
    """Recompute the domain-separated, order-sensitive event population root
    (`B8-1`) from the exact tuple this population carries.

    Delegates to the one owner of this root
    (``TimelineCompleteHistoryInputAccount``'s
    ``_ordered_temporal_event_population_root``) so the population and the
    complete-history-input account can never diverge on how the root is
    computed.
    """

    from lawvm.core.timeline_results import _ordered_temporal_event_population_root

    return _ordered_temporal_event_population_root(events)


@dataclass(frozen=True, slots=True, match_args=False)
class TimelineHistoryEventOccurrencePopulation:
    """Typed temporal-event population joining complete+execution (`B7-1`, `B8-1`).

    ``population_root`` is the domain-separated, order-sensitive root over
    the exact canonical event tuple (`B8-1`): callers cannot supply a
    foreign same-count substitution, and cannot supply a same-set
    *reordering*, while retaining a prior account root.
    ``legacy_population_root`` is retained solely as the byte-stable,
    order-independent compatibility projection joined against
    ``TimelineCompilationInputAccount.temporal_event_root`` (`B7-1`).
    """

    events: tuple[TemporalEvent, ...]
    row_count: int
    population_root: str
    legacy_population_root: str
    complete_history_input_root: str
    input_account_root: str

    def __post_init__(self) -> None:
        if type(self.events) is not tuple or any(
            type(event) is not TemporalEvent for event in self.events
        ):
            raise TypeError(
                "TimelineHistoryEventOccurrencePopulation.events must be a "
                "tuple of TemporalEvent"
            )
        if type(self.row_count) is not int or self.row_count < 0:
            raise ValueError(
                "TimelineHistoryEventOccurrencePopulation.row_count must be a "
                "non-negative int"
            )
        if self.row_count != len(self.events):
            raise ValueError(
                "TimelineHistoryEventOccurrencePopulation.row_count must equal "
                "len(events)"
            )
        _require_account_root(self.population_root)
        _require_account_root(self.legacy_population_root)
        _require_account_root(self.complete_history_input_root)
        _require_account_root(self.input_account_root)
        expected_population_root = _ordered_temporal_event_root_from_tuple(
            self.events
        )
        if self.population_root != expected_population_root:
            raise ValueError(
                "TimelineHistoryEventOccurrencePopulation.population_root does "
                "not join its exact ordered event tuple (B8-1)"
            )
        expected_legacy_root = _temporal_event_root_from_ordered_events(self.events)
        if self.legacy_population_root != expected_legacy_root:
            raise ValueError(
                "TimelineHistoryEventOccurrencePopulation.legacy_population_root "
                "does not join its exact event tuple's byte-stable "
                "compatibility projection (B7-1)"
            )

    @classmethod
    def build(
        cls,
        *,
        events: tuple[TemporalEvent, ...],
        complete_history_input_root: str,
        input_account_root: str,
    ) -> "TimelineHistoryEventOccurrencePopulation":
        return cls(
            events=events,
            row_count=len(events),
            population_root=_ordered_temporal_event_root_from_tuple(events),
            legacy_population_root=_temporal_event_root_from_ordered_events(events),
            complete_history_input_root=complete_history_input_root,
            input_account_root=input_account_root,
        )


@dataclass(frozen=True, slots=True, match_args=False)
class TimelineHistoryEmptyDeclaredPopulation:
    """Packet B proved-empty migration/contribution population (`B5-1`).

    Finalization consumes this typed empty population rather than a raw
    receipt tuple or a defaulted empty argument.
    """

    kind: TimelineHistoryOriginKind

    def __post_init__(self) -> None:
        if self.kind not in {
            TimelineHistoryOriginKind.MIGRATION_PRODUCED,
            TimelineHistoryOriginKind.COMMITTED_CONTRIBUTION,
        }:
            raise ValueError(
                "TimelineHistoryEmptyDeclaredPopulation.kind must be "
                "migration_produced or committed_contribution"
            )


def _expected_base_seed_versions(
    timelines: Mapping[LegalAddress, ProvisionTimeline],
) -> tuple[tuple[LegalAddress, ProvisionVersion], ...]:
    """Select the one base-seed version per address from finalized timelines.

    Statute-title facet addresses are excluded; they are not part of the
    Packet B base-seed occurrence population. Shared by
    :func:`_expected_base_occurrence_roots_from_timelines` (`B7-1`) and the
    reverse finalized-map coverage check (`B8-2`) so both use one owner for
    "which version is the base seed at this address".
    """

    pairs: list[tuple[LegalAddress, ProvisionVersion]] = []
    for address, timeline in timelines.items():
        if type(address) is not LegalAddress:
            raise TypeError("timeline map keys must be LegalAddress")
        if type(timeline) is not ProvisionTimeline:
            raise TypeError("timeline map values must be ProvisionTimeline")
        if address.special is not None:
            continue
        for version in timeline.versions:
            if version.operation_sequence == 0 and version.replay_origin is None:
                pairs.append((address, version))
                break
    return tuple(pairs)


def _expected_base_occurrence_roots_from_timelines(
    timelines: Mapping[LegalAddress, ProvisionTimeline],
) -> tuple[str, ...]:
    """Rebuild base-seed occurrence roots from finalized timeline base versions."""

    from lawvm.core.promotion_chain_carriers.execution_subject import (
        closed_address_projection,
    )

    return tuple(
        semantic_hash(
            {
                "address": closed_address_projection(address),
                "content_root": version.content_hash,
            }
        )
        for address, version in _expected_base_seed_versions(timelines)
    )


_FINALIZED_MAP_ROOT_SCHEMA = "lawvm.timeline.finalized_map.v2"


def _full_provision_version_projection(version: ProvisionVersion) -> JsonValue:
    """Full canonical ``ProvisionVersion`` projection for map commitment (`B9-2`).

    Sol AMEND (``sol_adjudication_2026-08-22_fi_bplus_packet_b_v8.md``)
    found ``_finalized_map_root`` and the forward per-item join committed
    only address/effective/enacted/operation_sequence/content_hash,
    omitting expiry, variant_kind, applicability, source, snapshot
    ownership, and replay origin -- so any of those fields could be
    silently altered without moving the finalized-map or complete-index
    root. This is the one canonical full projection both the map-commitment
    root (:func:`_finalized_map_root`) and the forward per-item join
    (:class:`TimelineVersionIndexFinalization`) now share, so they cannot
    drift apart into two different notions of "the same version". Reuses
    the same ``_replay_origin_projection``/``_applicability_projection``
    helpers the A-20 candidate-occurrence root already commits (`B5-2`).

    Fresh Sol AMEND (`A-34` `B10-2`,
    ``sol_adjudication_2026-08-22_fi_bplus_packet_b_v9.md``) found two
    further holes in this same projection: (1) it committed the
    caller-carried ``version.content_hash`` verbatim, and
    ``ProvisionVersion.__post_init__`` never proves that field matches
    ``version.content`` -- so a version with altered content and a
    retained stale hash left this root, and therefore
    ``_finalized_map_root``, unchanged. The hash committed here is now
    *recomputed* from ``version.content`` (:func:`irnode_content_hash`),
    never trusted from the carrier field, so altering content alone always
    moves this projection regardless of what hash the version happens to
    carry. (2) it committed only ``source.statute_id``, leaving every other
    ``OperationSource`` field (authority layer, branch/scenario id, raw
    text, source anchor, expiry chain, ...) free to change without moving
    the root. It now reuses timeline.py's one canonical full source
    projection (:func:`~lawvm.core.timeline._timeline_input_source_projection`,
    the same shape the base input account commits) instead of a
    single-field summary.
    """

    if type(version) is not ProvisionVersion:
        raise TypeError("version must be an exact ProvisionVersion")
    from lawvm.core.timeline import _timeline_input_source_projection

    source = version.source
    (
        origin_op_id,
        origin_action,
        origin_original,
        origin_landed,
        origin_destination,
        origin_effective,
    ) = _replay_origin_projection(version.replay_origin)
    return {
        "effective": version.effective,
        "enacted": version.enacted,
        "expires": version.expires,
        "variant_kind": version.variant_kind,
        "operation_sequence": version.operation_sequence,
        "applicability": list(_applicability_projection(version.applicability)),
        "content_hash": irnode_content_hash(version.content),
        "source": (
            _timeline_input_source_projection(source) if source is not None else None
        ),
        "snapshot_ownership": version.snapshot_ownership or None,
        "replay_origin": {
            "op_id": origin_op_id,
            "action": origin_action,
            "original_target": origin_original,
            "landed_target": origin_landed,
            "declared_destination": origin_destination,
            "resolved_effective": origin_effective,
        },
    }


def _indexed_version_joins_timeline_versions(
    indexed_version: ProvisionVersion,
    timeline_versions: Sequence[ProvisionVersion],
) -> bool:
    """Whether an indexed execution delta joins a finalized timeline version (`B7-1`).

    Indexed items must keep the exact execution delta object
    (``TimelineVersionIndexItem`` invariant).  Post-execution temporal
    enrichment may update expiry or variant fields on the map-resident copy
    while preserving the same write identity
    (effective/enacted/operation_sequence/content_hash).
    """

    if indexed_version in timeline_versions:
        return True
    expected_projection = _full_provision_version_projection(indexed_version)
    if any(
        _full_provision_version_projection(version) == expected_projection
        for version in timeline_versions
    ):
        return True
  # `B7-1`: post-execution temporal enrichment may update only ``expires`` /
  # ``variant_kind`` on the map-resident copy. Every other committed field
  # (including full ``OperationSource`` projection and content hash derived
  # from ``content``, not the caller-carried hash field) must still match --
  # a write-identity-only fallback would let altered ``source`` pass (`B10-2`).
    return any(
        _provision_version_projection_except_enrichment(version)
        == _provision_version_projection_except_enrichment(indexed_version)
        for version in timeline_versions
    )


def _provision_version_projection_except_enrichment(
    version: ProvisionVersion,
) -> JsonValue:
    """Full projection minus post-execution enrichment fields (`B7-1`)."""

    projection = _full_provision_version_projection(version)
    if not isinstance(projection, dict):
        raise TypeError("provision version projection must be a dict")
    return {key: value for key, value in projection.items() if key not in {
        "expires",
        "variant_kind",
    }}


def _finalized_map_root(
    timelines: Mapping[LegalAddress, ProvisionTimeline],
) -> str:
    """Canonical root over every (address, version) pair in the finalized map.

    `B8-2`/`B9-2`: this commits the exact finalized population the complete
    index account joins, independent of dict iteration order (addresses are
    unique map keys; there is no caller-tuple-order semantics to protect
    here, unlike the ordered temporal-event root -- rows are sorted by hash
    for deterministic canonicalization, matching the established
    ``_timeline_input_rows_root``/``_absence_operation_population_root``
    convention). Each row carries the full canonical version projection
    (`B9-2`), not a four-field subset, so altering any owned
    ``ProvisionVersion`` field moves this root.
    """

    from lawvm.core.promotion_chain_carriers.execution_subject import (
        closed_address_projection,
    )

    rows: list[JsonValue] = []
    for address, timeline in timelines.items():
        if type(address) is not LegalAddress:
            raise TypeError("timeline map keys must be LegalAddress")
        if type(timeline) is not ProvisionTimeline:
            raise TypeError("timeline map values must be ProvisionTimeline")
        for version in timeline.versions:
            rows.append(
                {
                    "address": closed_address_projection(address),
                    **_full_provision_version_projection(version),
                }
            )
    return semantic_hash(
        {
            "schema": _FINALIZED_MAP_ROOT_SCHEMA,
            "rows": sorted(rows, key=semantic_hash),
        }
    )


def _legitimate_renumber_write_op_ids(
    operation_items: tuple[TimelineVersionIndexItem, ...],
    plan_operations: Mapping[int, TimelinePlanOperation],
) -> frozenset[str]:
    """Op ids of RENUMBER operations actually accepted in this finalization.

    `B9-2`: RENUMBER writes are constructed directly against ``timelines``
    by the compile fold (vacating the source and writing the migrated
    destination), bypassing the operation-item indexed lane entirely --
    its own item carries no address/version
    (``TimelineVersionExecutionDisposition.SKIPPED_RENUMBER_FAMILY``), so
    these writes cannot be owned by the primary base/operation/event
    receipt multiset. This is the typed, coordinate-cross-referenced
    substitute for a bare "``replay_origin.op_id`` is truthy" bypass: an
    op_id only counts as legitimate if it names a RENUMBER operation this
    exact finalization's own plan and execution actually accepted and
    attempted at a real occurrence coordinate.
    """

    op_ids: set[str] = set()
    for item in operation_items:
        if (
            item.disposition
            is not TimelineVersionIndexDisposition.SKIPPED_RENUMBER_FAMILY
        ):
            continue
        coordinate = (
            item.execution.seed.binding.work_item.occurrence_ref.occurrence_coordinate
        )
        plan_operation = plan_operations.get(coordinate)
        if (
            plan_operation is None
            or plan_operation.action != StructuralAction.RENUMBER.value
        ):
            continue
        op_ids.add(plan_operation.reference.operation_id)
    return frozenset(op_ids)


def _require_finalized_map_reverse_coverage(
    timelines: Mapping[LegalAddress, ProvisionTimeline],
    *,
    operation_items: tuple[TimelineVersionIndexItem, ...],
    event_items: tuple[TimelineVersionIndexItem, ...],
    plan_operations: Mapping[int, TimelinePlanOperation],
) -> None:
    """Reject a finalized-map address/version owned by no receipt (`B8-2`/`B9-2`).

    Every (address, version) pair actually present in ``timelines`` must be
    owned by exactly one of: a base-seed version, an INDEXED operation
    item, an INDEXED event item (each counted with multiplicity -- a
    duplicated identical occurrence consumes a second receipt unit that
    does not exist, and is rejected, `B9-2`), a sealed RENUMBER-family
    primary write whose ``replay_origin`` names a legitimate accepted
    RENUMBER occurrence and whose landed target is this exact address, an
    unsealed descendant write of any of the above primaries (any write
    with ``TimelineVersionDescendantPolicy.ALL``/``REQUESTED`` -- REPLACE
    included, not only RENUMBER -- seeds child rows directly via
    ``_seed_payload_descendants`` outside the operation/event-item indexed
    lane), or a sealed content-derived copy of a receipted primary (a
    RENUMBER source resolved through ``_active_target_binding_from_ancestor``
    narrows the nearest active ancestor's own version to the exact
    descendant sub-node, or a typed exact-descendant relabel projects a
    primary's content onto a sibling address via ``_retarget_root_node`` --
    both preserve every other field including the sealed ``replay_origin``
    unchanged from the primary's write; accepted only when the origin names
    a real receipted primary and the content is provably derived from that
    primary's own receipted content by the matching typed transform, never
    merely a copied origin on arbitrary content). Migration/contribution
    populations are proved empty in Packet B, so they never own anything
    here. This is the reverse
    direction of the existing per-item "indexed item names an
    address/version present in the map" check: it closes the pure-extra-map
    forge, where every required indexed entry is correct but the map also
    carries an unreceipted address/version no population produced and no
    write provenance names.
    """

    def _origin_bound_receipt_key(
        address: LegalAddress, version: ProvisionVersion
    ) -> tuple[object, ...]:
        # `timeline_snapshot_ownership_key` is content-only (address,
        # effective, enacted, sequence, content hash) by public contract, so
        # two distinct legitimate writes that land byte-identical content at
        # the same address and moment -- for example a directly-indexed
        # exact-descendant primary and a separately-derived ancestor
        # snapshot of the same underlying text -- collapse onto one key and
        # would let either greedily consume the other's single receipt unit
        # depending on iteration order.  Extend the key with the origin's
        # own identity, local to this reconciliation ledger, so each
        # provenance line always matches its own receipt.
        base_key = timeline_snapshot_ownership_key(address, version)
        origin = version.replay_origin
        if origin is None:
            return (*base_key, None)
        return (
            *base_key,
            origin.op_id,
            origin.action,
            origin.original_target,
            origin.landed_target,
            origin.declared_destination,
            origin.resolved_effective,
        )

    receipted: Counter[tuple[object, ...]] = Counter()
    for address, version in _expected_base_seed_versions(timelines):
        receipted[_origin_bound_receipt_key(address, version)] += 1
    # Every op_id that legitimately wrote a primary (non-descendant) row in
    # this exact finalization, and the addresses it wrote there. A
    # descendant write's own ``replay_origin`` is retargeted to its own
    # address (`_retarget_for_compilation`), so it can only be corroborated
    # by tracing its op_id back to one of these proven primary addresses
    # and checking a strict ``has_prefix`` relationship (`B9-2`).
    primary_write_addresses_by_op_id: dict[str, set[LegalAddress]] = {}
    for items in (operation_items, event_items):
        for item in items:
            if (
                item.disposition is TimelineVersionIndexDisposition.INDEXED
                and item.address is not None
                and item.version is not None
            ):
                receipted[
                    _origin_bound_receipt_key(item.address, item.version)
                ] += 1
                origin = item.version.replay_origin
                if origin is not None and origin.op_id:
                    primary_write_addresses_by_op_id.setdefault(
                        origin.op_id, set()
                    ).add(item.address)

    legitimate_renumber_op_ids = _legitimate_renumber_write_op_ids(
        operation_items, plan_operations
    )
    # `A-34` `B10-2`: a legitimate RENUMBER vacate/landed write at one
    # address can legitimately recur across distinct temporal versions in
    # the same timeline (for example a vacated source address carrying a
    # pre-effective-date version and a later absence version, both sealed
    # under the same op_id) -- multiplicity by *address* alone is not the
    # forge signature. Sol AMEND
    # (``sol_adjudication_2026-08-22_fi_bplus_packet_b_v9.md``) found the
    # prior predicate stateless: it re-derived "legitimate" from op_id/
    # action/address alone on every call, so a second, byte-identical
    # duplicate of one exact sealed primary version was accepted twice
    # with no receipt-multiplicity check at all (unlike the ``receipted``
    # ``Counter`` every other lane consumes from). The key is therefore the
    # full distinguishing version identity, not merely its address: two
    # genuinely distinct time-slices of one legitimate renumber write both
    # get their own consumption slot, while an exact duplicate of one
    # already-consumed slice falls through to the unresolved/rejected lane.
    _consumed_renumber_primaries: set[
        tuple[str, LegalAddress, str, str, str, int, str]
    ] = set()

    def _is_sealed_renumber_primary(
        address: LegalAddress, version: ProvisionVersion
    ) -> bool:
        # RENUMBER's source-vacate and destination-landed writes bypass the
        # operation-item indexed lane entirely
        # (``TimelineVersionExecutionDisposition.SKIPPED_RENUMBER_FAMILY``),
        # so they are never covered by the ``primary_write_addresses_by_op_id``
        # population built from indexed items above; this is their one
        # legitimate route to primary status.
        origin = version.replay_origin
        if origin is None or origin._seal is None:
            return False
        if origin.op_id not in legitimate_renumber_op_ids:
            return False
        if origin.action is not StructuralAction.RENUMBER:
            return False
        if address != origin.landed_target:
            return False
        consumption_key = (
            origin.op_id,
            address,
            version.effective,
            version.enacted,
            version.expires,
            version.operation_sequence,
            irnode_content_hash(version.content) if version.content is not None else "",
        )
        if consumption_key in _consumed_renumber_primaries:
            return False
        _consumed_renumber_primaries.add(consumption_key)
        primary_write_addresses_by_op_id.setdefault(origin.op_id, set()).add(address)
        return True

    def _node_at_descendant_address(
        primary_content: IRNode, primary: LegalAddress, address: LegalAddress
    ) -> IRNode | None:
        """Resolve ``address``'s exact node under ``primary_content`` or fail closed.

        `A-34` `B10-2`: a naive ``(kind, label)`` child walk cannot resolve
        this correctly on its own. Two independent shapes must both be
        respected: (1) transparent (unlabelled, for example anonymous UK
        ``p1group``) carrier nodes are skipped by ``LegalAddress.path`` but
        are real tree depth; (2) a duplicate-labeled sibling family (the
        same ``(kind, label)`` pair appearing more than once under one
        parent, disambiguated only by ``LegalAddress.ordinals``) is a
        genuine, typed-and-tested carrier shape
        (``tests/test_timeline_duplicate_payload_ordinals.py``), not a
        forge. Rather than re-deriving this traversal a second time and
        risking silent divergence from the producer, this calls the one
        canonical resolver (:func:`~lawvm.core.timeline.flattened_payload_descendants`)
        ``_seed_payload_descendants`` itself uses to land these exact rows.
        """

        from lawvm.core.timeline import flattened_payload_descendants

        for candidate_address, candidate_node in flattened_payload_descendants(
            primary_content, primary
        ):
            if candidate_address == address:
                return candidate_node
        return None

    def _is_unsealed_descendant_of_a_receipted_primary(
        address: LegalAddress, version: ProvisionVersion
    ) -> bool:
        # `A-34` `B10-2`: descendant writes are never sealed
        # (`ProvisionWriteOrigin._retarget_for_compilation` always drops the
        # seal), so op_id + prefix alone is not a compile-owned signature --
        # Sol AMEND (``sol_adjudication_2026-08-22_fi_bplus_packet_b_v9.md``)
        # demonstrated that a hand-fabricated unsealed origin naming a real
        # accepted op_id and a descendant address was accepted with
        # arbitrary content, source, effective date, and operation
        # sequence, none of which were ever checked. ``_seed_payload_descendants``
        # (the one compile-owned writer of this lane) always copies
        # effective/enacted/expires/variant_kind/source/applicability
        # verbatim from its receipted primary and derives content as an
        # exact sub-node of the primary's own payload at this address's
        # relative path -- so a genuine descendant's every field, not only
        # its op_id and address prefix, is provably a function of one
        # specific receipted primary version. Accept only when such a
        # primary version actually exists and every copied field and the
        # content hash match it exactly.
        origin = version.replay_origin
        if origin is None or origin._seal is not None:
            return False
        if not origin.op_id or address != origin.landed_target:
            return False
        primaries = primary_write_addresses_by_op_id.get(origin.op_id, ())
        for primary in primaries:
            if address == primary or not address.has_prefix(primary):
                continue
            primary_timeline = timelines.get(primary)
            if primary_timeline is None:
                continue
            relative_path = address.path[len(primary.path) :]
            if not relative_path:
                continue
            candidates = [
                candidate
                for candidate in primary_timeline.versions
                if candidate.operation_sequence == version.operation_sequence
                and candidate.effective == version.effective
                and candidate.enacted == version.enacted
                and candidate.expires == version.expires
                and candidate.variant_kind == version.variant_kind
                and candidate.source == version.source
                and candidate.applicability == version.applicability
                and candidate.content is not None
            ]
            if len(candidates) != 1:
                continue
            primary_content = candidates[0].content
            if primary_content is None:
                continue
            node = _node_at_descendant_address(primary_content, primary, address)
            if node is None:
                continue
            # Recompute from the version's actual carried content, never its
            # caller-supplied ``content_hash`` field: a forger could set
            # that field to the real sub-node hash while storing different
            # content under it (`B10-2`).
            if irnode_content_hash(version.content) == irnode_content_hash(node):
                return True
        return False

    def _is_content_derived_from_a_receipted_primary(
        address: LegalAddress, version: ProvisionVersion
    ) -> bool:
        # Two compile-owned mechanisms copy a receipted primary's own
        # ``ProvisionVersion`` onto a different address, preserving every
        # other field -- including the sealed ``replay_origin`` -- from the
        # primary's write: (1) ``_active_target_binding_from_ancestor``
        # resolves an absent RENUMBER source for a not-yet-independently-
        # indexed INSERT descendant by narrowing the nearest active
        # ancestor's content to the exact descendant sub-node; (2) a typed
        # exact-descendant relabel projects a primary's content onto a
        # sibling address via ``_retarget_root_node``, the same relabeling
        # core applies for a genuine RENUMBER destination.  Both are the one
        # legitimate case where a sealed origin's ``landed_target`` names a
        # *different* address than the one this version is stored under.
        # Accept either only after proving the content is genuinely derived
        # from the primary's own receipted content by the matching typed
        # transform; otherwise a forged origin copied onto arbitrary content
        # at any related address would sail through unexamined (`B9-2`).
        origin = version.replay_origin
        if origin is None or origin._seal is None or not origin.op_id:
            return False
        primary = origin.landed_target
        if primary == address:
            return False
        primaries = primary_write_addresses_by_op_id.get(origin.op_id, ())
        if primary not in primaries:
            return False
        primary_timeline = timelines.get(primary)
        if primary_timeline is None:
            return False
        candidates = [
            candidate
            for candidate in primary_timeline.versions
            if candidate.replay_origin == origin
            and candidate.operation_sequence == version.operation_sequence
            and candidate.content is not None
        ]
        if len(candidates) != 1:
            return False
        primary_content = candidates[0].content
        if primary_content is None:
            return False
        # `A-34` `B10-2`: recomputed from ``version.content`` itself, never
        # the caller-supplied ``content_hash`` field -- a forger could set
        # that field to the genuine derived hash while storing different
        # content underneath it.
        actual_content_hash = irnode_content_hash(version.content)
        if address.has_prefix(primary):
            if address == primary:
                return False
            node = _node_at_descendant_address(primary_content, primary, address)
            return node is not None and irnode_content_hash(node) == actual_content_hash
        if len(address.path) != len(primary.path) or address.path[:-1] != primary.path[:-1]:
            return False
        retargeted = _retarget_root_node(primary_content, address)
        return irnode_content_hash(retargeted) == actual_content_hash

    unresolved: list[tuple[LegalAddress, ProvisionVersion]] = []
    for address, timeline in timelines.items():
        # Statute-title facet addresses are excluded from the Packet B
        # base-seed occurrence population by the same declared exclusion
        # `_expected_base_seed_versions` applies (`B7-1`); they are a known,
        # out-of-scope population here too, not an unreceipted forge.
        if address.special is not None:
            continue
        for version in timeline.versions:
            key = _origin_bound_receipt_key(address, version)
            if receipted[key] > 0:
                receipted[key] -= 1
                continue
            if _is_sealed_renumber_primary(address, version):
                continue
            unresolved.append((address, version))
    for address, version in unresolved:
        if _is_unsealed_descendant_of_a_receipted_primary(address, version):
            continue
        if _is_content_derived_from_a_receipted_primary(address, version):
            continue
        raise ValueError(
            "TimelineVersionIndexFinalization timelines map contains "
            "an address/version not owned by any base, operation, "
            "event, migration, or contribution receipt (B8-2)"
        )


@dataclass(frozen=True, slots=True, match_args=False)
class TimelineVersionIndexFinalization:
    """One finalization owner for the map, receipts, and both projections.

    Packet B A-34 AMEND V7 (`B7-1`): a single owner receives the finalized
    timeline map, the exact typed complete-history-input account, typed
    base/operation/event populations, and explicit empty migration /
    contribution populations, then emits the map plus all receipts and
    both the legacy index projection and the canonical complete account.
    Callers must return this map — they may not retain a pre-existing map
    beside a partial finalization. Map, population, and account joins are
    frozen and validated at construction against both operation and event
    index items.
    """

    timelines: Mapping[LegalAddress, ProvisionTimeline]
    legacy_index_account: TimelineVersionIndexAccount
    complete_index_account: TimelineCompleteVersionIndexAccount

    def __post_init__(self) -> None:
        if type(self.legacy_index_account) is not TimelineVersionIndexAccount:
            raise TypeError(
                "TimelineVersionIndexFinalization.legacy_index_account must be "
                "an exact TimelineVersionIndexAccount"
            )
        if type(self.complete_index_account) is not TimelineCompleteVersionIndexAccount:
            raise TypeError(
                "TimelineVersionIndexFinalization.complete_index_account must "
                "be an exact TimelineCompleteVersionIndexAccount"
            )
        if (
            self.complete_index_account.legacy_index_account
            is not self.legacy_index_account
        ):
            raise ValueError(
                "TimelineVersionIndexFinalization must join the complete index "
                "to the exact legacy index account"
            )
        if not isinstance(self.timelines, MappingProxyType):
            frozen = MappingProxyType(dict(self.timelines))
            object.__setattr__(self, "timelines", frozen)
        for address, timeline in self.timelines.items():
            if type(address) is not LegalAddress:
                raise TypeError(
                    "TimelineVersionIndexFinalization.timelines keys must be "
                    "LegalAddress"
                )
            if type(timeline) is not ProvisionTimeline:
                raise TypeError(
                    "TimelineVersionIndexFinalization.timelines values must be "
                    "ProvisionTimeline"
                )
        if len(self.complete_index_account.operation_receipts) != len(
            self.legacy_index_account.operation_items
        ):
            raise ValueError(
                "TimelineVersionIndexFinalization operation receipts must join "
                "legacy operation_items 1:1"
            )
        if len(self.complete_index_account.event_receipts) != len(
            self.legacy_index_account.event_items
        ):
            raise ValueError(
                "TimelineVersionIndexFinalization event receipts must join "
                "legacy event_items 1:1"
            )
        for population_name, items in (
            ("operation", self.legacy_index_account.operation_items),
            ("event", self.legacy_index_account.event_items),
        ):
            for item in items:
                if item.disposition is not TimelineVersionIndexDisposition.INDEXED:
                    continue
                if item.address is None or item.version is None:
                    raise ValueError(
                        f"indexed {population_name} items must name address "
                        "and version"
                    )
                timeline = self.timelines.get(item.address)
                if timeline is None:
                    raise ValueError(
                        "TimelineVersionIndexFinalization timelines map is "
                        f"missing an indexed {population_name} address (B7-1)"
                    )
                # `B9-2`: full canonical projection, not a four-field subset
                # -- an omitted field (expiry, variant_kind, applicability,
                # source, snapshot ownership, replay origin) must move this
                # join exactly like the finalized-map root it shares the
                # projection with.
                if not _indexed_version_joins_timeline_versions(
                    item.version,
                    timeline.versions,
                ):
                    raise ValueError(
                        "TimelineVersionIndexFinalization timelines map does "
                        f"not join an indexed {population_name} version (B7-1)"
                    )
        # `B8-2`: the checks above are one-way (every indexed item names an
        # address/version present in the map). Close the reverse direction --
        # every address/version actually present in the map must be owned by
        # a receipt -- and join the canonical finalized-map root into the
        # complete account so a caller cannot retain a prior complete_index
        # root while substituting a map carrying an unreceipted extra entry.
        expected_finalized_map_root = _finalized_map_root(self.timelines)
        if self.complete_index_account.finalized_map_root != expected_finalized_map_root:
            raise ValueError(
                "TimelineVersionIndexFinalization complete_index_account."
                "finalized_map_root does not join the exact finalized "
                "timelines map (B8-2)"
            )
        prewrite_plan = (
            self.legacy_index_account.execution_account.seed_account.binding_account
            .work_account.seed_input.prewrite_plan
        )
        plan_operations = {
            operation.reference.occurrence_index: operation
            for operation in prewrite_plan.operations
        }
        _require_finalized_map_reverse_coverage(
            self.timelines,
            operation_items=self.legacy_index_account.operation_items,
            event_items=self.legacy_index_account.event_items,
            plan_operations=plan_operations,
        )


def _plan_event_by_coordinate(
    plan: TimelineCompilationPlan,
    *,
    occurrence_coordinate: int,
    event_population: TimelineHistoryEventOccurrencePopulation,
    work_item: TimelineBindingWorkItem,
) -> TimelinePlanEvent | None:
    """Join a plan event row to its exact canonical event coordinate (`B9-1`).

    Sol AMEND (``sol_adjudication_2026-08-22_fi_bplus_packet_b_v8.md``) found
    that the prior ``event_id``-only lookup let a plan row's ``kind``,
    ``effective``, and ``source_statute`` drift from the canonical event at
    its coordinate while keeping the same id, and finalization accepted it
    silently. Selection is now by ``occurrence_coordinate`` — the exact
    input-account coordinate this row and ``event_population.events`` both
    share — and the found row's full canonical projection is validated
    against ``event_population.events[occurrence_coordinate]`` before it may
    contribute to a receipt or root.

    Fresh Sol AMEND (`A-34` `B10-1`,
    ``sol_adjudication_2026-08-22_fi_bplus_packet_b_v9.md``) found two
    further holes: (1) a *complete* plan may still fail to carry the
    requested coordinate (e.g. its sole row claims coordinate 99 while
    execution requests 0); the prior code returned ``None`` for that plan
    row and let receipt construction admit it silently. A ``None`` row is
    now rejected outright whenever the plan claims to be observed. (2) the
    per-field comparison above never touched ``selected``, ``standalone``,
    ``excluded_authority_context``, or ``authority_context`` — so those
    plan-status facts could drift freely after binding. ``work_item``
    (`A-34` `B10-1`) carries ``matched_plan_event``, the exact plan row this
    occurrence joined against at binding time, before any later
    reconstruction of the execution/seed/binding chain could substitute a
    different plan; comparing the freshly re-read row against that frozen
    witness closes every field, not only the six checked directly below.
    ``authority_context`` is additionally cross-checked against the
    canonical event's own source, independent of either plan reading.
    """

    if (
        occurrence_coordinate < 0
        or occurrence_coordinate >= event_population.row_count
    ):
        raise ValueError(
            "finalize_timeline_version_index event occurrence_coordinate is "
            "outside the typed event population (B6-1)"
        )
    if type(work_item) is not TimelineBindingWorkItem:
        raise TypeError(
            "finalize_timeline_version_index requires an exact "
            "TimelineBindingWorkItem for its plan-event join"
        )
    event = event_population.events[occurrence_coordinate]
    matches = tuple(
        plan_event
        for plan_event in plan.events
        if plan_event.occurrence_coordinate == occurrence_coordinate
    )
    if not matches:
        if plan.observation_status != "unavailable":
            raise ValueError(
                "finalize_timeline_version_index plan does not carry the "
                "requested event occurrence coordinate though its "
                "observation is available -- a complete/degraded plan may "
                "not silently omit a coordinate execution requires (B10-1)"
            )
        return None
    if len(matches) > 1:
        raise ValueError(
            "finalize_timeline_version_index plan carries duplicate event "
            "occurrence coordinates (B9-1)"
        )
    (plan_event,) = matches
    expected_source_statute = (
        event.source.statute_id if event.source is not None else ""
    )
    expected_binding_mode = (
        event.binding_mode.value if event.binding_mode is not None else ""
    )
    expected_authority_context = branch_context_from_source(event.source)
    if (
        plan_event.event_id != event.event_id
        or plan_event.kind != event.kind
        or plan_event.effective != event.effective
        or plan_event.expires != event.expires
        or plan_event.source_statute != expected_source_statute
        or plan_event.binding_mode != expected_binding_mode
        or plan_event.authority_context != expected_authority_context
    ):
        raise ValueError(
            "finalize_timeline_version_index plan event does not join the "
            "exact canonical event at its occurrence coordinate (B9-1)"
        )
    if work_item.matched_plan_event is None:
        raise ValueError(
            "finalize_timeline_version_index plan claims an event "
            "occurrence that carried no matched plan event at binding "
            "time (B10-1)"
        )
    if plan_event != work_item.matched_plan_event:
        raise ValueError(
            "finalize_timeline_version_index plan event does not join the "
            "exact plan-status facts (selected/standalone/"
            "excluded_authority_context/authority_context) committed at "
            "binding time (B10-1)"
        )
    return plan_event


def finalize_timeline_version_index(
    *,
    timelines: Mapping[LegalAddress, ProvisionTimeline],
    execution_account: TimelineVersionExecutionAccount,
    complete_history_input_account: TimelineCompleteHistoryInputAccount,
    base_population: TimelineHistoryBaseOccurrencePopulation,
    event_population: TimelineHistoryEventOccurrencePopulation,
    migration_population: TimelineHistoryEmptyDeclaredPopulation,
    contribution_population: TimelineHistoryEmptyDeclaredPopulation,
    base: IRStatute | None = None,
    label_norm: Callable[[str], str] | None = None,
) -> TimelineVersionIndexFinalization:
    """Finalize the timeline map with legacy and complete index owners (`B6-1`).

    Consumes required typed populations and the exact typed
    complete-history-input account. Joins populations against the complete
    input and execution accounts and rejects mismatched maps, populations,
    and indexes. There is no ``occurrence_account_root`` fallback and no
    raw-root trust path.
    """

    from lawvm.core.timeline_results import TimelineCompleteHistoryInputAccount

    if type(execution_account) is not TimelineVersionExecutionAccount:
        raise TypeError(
            "finalize_timeline_version_index requires an exact "
            "TimelineVersionExecutionAccount"
        )
    if type(timelines) is not dict and not isinstance(timelines, Mapping):
        raise TypeError(
            "finalize_timeline_version_index requires a timeline map"
        )
    if type(complete_history_input_account) is not TimelineCompleteHistoryInputAccount:
        raise TypeError(
            "finalize_timeline_version_index requires an exact "
            "TimelineCompleteHistoryInputAccount"
        )
    if type(base_population) is not TimelineHistoryBaseOccurrencePopulation:
        raise TypeError(
            "finalize_timeline_version_index requires an exact "
            "TimelineHistoryBaseOccurrencePopulation"
        )
    if type(event_population) is not TimelineHistoryEventOccurrencePopulation:
        raise TypeError(
            "finalize_timeline_version_index requires an exact "
            "TimelineHistoryEventOccurrencePopulation"
        )
    if type(migration_population) is not TimelineHistoryEmptyDeclaredPopulation:
        raise TypeError(
            "finalize_timeline_version_index requires an exact typed "
            "migration_population"
        )
    if type(contribution_population) is not TimelineHistoryEmptyDeclaredPopulation:
        raise TypeError(
            "finalize_timeline_version_index requires an exact typed "
            "contribution_population"
        )
    if migration_population.kind is not TimelineHistoryOriginKind.MIGRATION_PRODUCED:
        raise ValueError(
            "finalize_timeline_version_index migration_population must declare "
            "migration_produced"
        )
    if (
        contribution_population.kind
        is not TimelineHistoryOriginKind.COMMITTED_CONTRIBUTION
    ):
        raise ValueError(
            "finalize_timeline_version_index contribution_population must "
            "declare committed_contribution"
        )
    legacy_input_account = complete_history_input_account.legacy_input_account
    legacy_input_root = legacy_input_account.account_root
    if legacy_input_root != execution_account.input_account_root:
        raise ValueError(
            "complete-history-input account legacy root does not join "
            "execution_account.input_account_root (B6-1)"
        )
    # Reflect the given account's own claimed ordered root back into this
    # rebuild: this check's job is to prove complete_history_input_account
    # is a legitimate contribution-policy/count derivative of
    # legacy_input_account alone (`B6-1`); whether its
    # ordered_temporal_event_root truthfully joins the actual event
    # population is a separate, dedicated check below (`B8-1`) against
    # event_population, not this self-referential rebuild.
    expected_complete = TimelineCompleteHistoryInputAccount.from_legacy(
        legacy_input_account,
        ordered_temporal_event_root=complete_history_input_account.ordered_temporal_event_root,
    )
    if (
        complete_history_input_account.account_root
        != expected_complete.account_root
    ):
        raise ValueError(
            "complete-history-input account root does not match its typed "
            "legacy join (B6-1)"
        )
    complete_history_input_root = complete_history_input_account.account_root
    if (
        base_population.complete_history_input_root != complete_history_input_root
        or base_population.input_account_root != legacy_input_root
    ):
        raise ValueError(
            "base population does not join complete-history-input and "
            "execution accounts (B6-1)"
        )
    if base is not None:
        from lawvm.core.timeline import (
            _joined_base_occurrence_roots_from_base_timelines,
        )

        expected_base_roots = _joined_base_occurrence_roots_from_base_timelines(
            base,
            timelines,
            label_norm=label_norm,
        )
    else:
        expected_base_roots = _expected_base_occurrence_roots_from_timelines(
            timelines
        )
    if base_population.occurrence_roots != expected_base_roots:
        raise ValueError(
            "base population occurrence roots do not join the timeline map "
            "base-seed versions in exact order (B7-1)"
        )
    if base_population.row_count != len(expected_base_roots):
        raise ValueError(
            "base population row_count does not join the timeline map "
            "base-seed population (B7-1)"
        )
    if (
        event_population.complete_history_input_root != complete_history_input_root
        or event_population.input_account_root != legacy_input_root
    ):
        raise ValueError(
            "event population does not join complete-history-input and "
            "execution accounts (B7-1)"
        )
    if event_population.row_count != legacy_input_account.temporal_event_count:
        raise ValueError(
            "event population row_count does not join complete-history-input "
            "temporal_event_count (B7-1)"
        )
    recomputed_ordered_event_root = _ordered_temporal_event_root_from_tuple(
        event_population.events
    )
    if (
        event_population.population_root != recomputed_ordered_event_root
        or recomputed_ordered_event_root
        != complete_history_input_account.ordered_temporal_event_root
    ):
        raise ValueError(
            "event population root does not join the exact ordered event "
            "tuple and complete-history-input ordered_temporal_event_root "
            "(B8-1)"
        )
    recomputed_legacy_event_root = _temporal_event_root_from_ordered_events(
        event_population.events
    )
    if (
        event_population.legacy_population_root != recomputed_legacy_event_root
        or recomputed_legacy_event_root != legacy_input_account.temporal_event_root
    ):
        raise ValueError(
            "event population legacy root does not join the exact event "
            "tuple's byte-stable compatibility projection and "
            "complete-history-input temporal_event_root (B7-1)"
        )
    if event_population.row_count != len(execution_account.event_executions):
        raise ValueError(
            "event population row_count does not join execution event "
            "population (B6-1)"
        )
    legacy_index_account = assemble_timeline_version_index(
        execution_account,
        versions_by_address=timelines,
    )
    seed_input = execution_account.seed_account.binding_account.work_account.seed_input
    plan = seed_input.prewrite_plan
    plan_operations = {
        operation.reference.occurrence_index: operation
        for operation in plan.operations
    }
    if len(plan_operations) != len(plan.operations):
        raise ValueError("pre-write plan has duplicate operation occurrence indexes")

    base_receipts = tuple(
        TimelineHistoryOccurrenceReceipt(
            population_kind=TimelineHistoryOriginKind.BASE_VERSION,
            disposition=TimelineVersionIndexDisposition.INDEXED,
            sequence=sequence,
            occurrence_root=occurrence_root,
        )
        for sequence, occurrence_root in enumerate(base_population.occurrence_roots)
    )
    operation_receipts = tuple(
        TimelineHistoryOccurrenceReceipt(
            population_kind=TimelineHistoryOriginKind.EXECUTED_OPERATION,
            disposition=item.disposition,
            sequence=sequence,
            occurrence_root=project_timeline_history_candidate_occurrence(
                item,
                population_kind=TimelineHistoryOriginKind.EXECUTED_OPERATION,
                plan_operation=plan_operations.get(
                    item.execution.seed.binding.work_item.occurrence_ref.occurrence_coordinate
                ),
                producer_identity=join_timeline_history_producer_identity(
                    occurrence_coordinate=(
                        item.execution.seed.binding.work_item.occurrence_ref.occurrence_coordinate
                    ),
                    plan=plan,
                    plan_operations=plan_operations,
                ),
            ).occurrence_root(),
        )
        for sequence, item in enumerate(legacy_index_account.operation_items)
    )
    event_receipts = tuple(
        TimelineHistoryOccurrenceReceipt(
            population_kind=TimelineHistoryOriginKind.TEMPORAL_EVENT,
            disposition=item.disposition,
            sequence=sequence,
            occurrence_root=project_timeline_history_candidate_occurrence(
                item,
                population_kind=TimelineHistoryOriginKind.TEMPORAL_EVENT,
                plan_event=_plan_event_by_coordinate(
                    plan,
                    occurrence_coordinate=(
                        item.execution.seed.binding.work_item.occurrence_ref.occurrence_coordinate
                    ),
                    event_population=event_population,
                    work_item=item.execution.seed.binding.work_item,
                ),
            ).occurrence_root(),
        )
        for sequence, item in enumerate(legacy_index_account.event_items)
    )
    complete_index_account = TimelineCompleteVersionIndexAccount(
        legacy_index_account=legacy_index_account,
        complete_history_input_root=complete_history_input_root,
        finalized_map_root=_finalized_map_root(timelines),
        base_receipts=base_receipts,
        operation_receipts=operation_receipts,
        event_receipts=event_receipts,
        migration_receipts=(),
        contribution_receipts=(),
    )
    return TimelineVersionIndexFinalization(
        timelines=timelines,
        legacy_index_account=legacy_index_account,
        complete_index_account=complete_index_account,
    )



def timeline_snapshot_ownership_key(
    address: LegalAddress,
    version: ProvisionVersion,
) -> tuple[str | int, ...]:
    """Stable selected-version key for snapshot-ownership lookup."""

    if type(address) is not LegalAddress:
        raise TypeError("address must be an exact LegalAddress")
    if type(version) is not ProvisionVersion:
        raise TypeError("version must be an exact ProvisionVersion")
    return (
        str(address),
        version.effective,
        version.enacted,
        version.operation_sequence,
        version.content_hash,
    )


def selected_timeline_snapshot_ownership(
    active_versions: Mapping[LegalAddress, ProvisionVersion],
    *,
    version_index_account: TimelineVersionIndexAccount | None = None,
    timelines: Mapping[LegalAddress, ProvisionTimeline] | None = None,
    explicit: Mapping[LegalAddress, TimelineSnapshotOwnership] | None = None,
) -> dict[LegalAddress, TimelineSnapshotOwnership]:
    """Resolve selected-address ownership from the index, then remaining versions.

    Explicit address facts win.  Indexed facts win over on-the-spot
    classification.  Materialization consumes this map; it does not reread
    ``lawvm_*`` attrs.
    """

    facts: dict[tuple[str | int, ...], TimelineSnapshotOwnership] = {}
    if version_index_account is not None:
        if type(version_index_account) is not TimelineVersionIndexAccount:
            raise TypeError(
                "version_index_account must be an exact TimelineVersionIndexAccount"
            )
        for item in (
            *version_index_account.operation_items,
            *version_index_account.event_items,
        ):
            if (
                item.disposition is TimelineVersionIndexDisposition.INDEXED
                and item.address is not None
                and item.version is not None
                and item.snapshot_ownership is not None
            ):
                facts[timeline_snapshot_ownership_key(item.address, item.version)] = (
                    item.snapshot_ownership
                )
    if timelines is not None:
        for address, timeline in timelines.items():
            if type(timeline) is not ProvisionTimeline:
                raise TypeError("timelines must contain exact ProvisionTimeline values")
            for version in timeline.versions:
                key = timeline_snapshot_ownership_key(address, version)
                if key not in facts:
                    facts[key] = classify_timeline_snapshot_ownership(version)
    selected: dict[LegalAddress, TimelineSnapshotOwnership] = {}
    if explicit is not None:
        for address, ownership in explicit.items():
            if type(address) is not LegalAddress:
                raise TypeError("explicit ownership keys must be LegalAddress")
            if type(ownership) is not TimelineSnapshotOwnership:
                raise TypeError("explicit ownership values must be TimelineSnapshotOwnership")
            selected[address] = ownership
    for address, version in active_versions.items():
        if address in selected:
            continue
        key = timeline_snapshot_ownership_key(address, version)
        selected[address] = facts.get(key, classify_timeline_snapshot_ownership(version))
    return selected
