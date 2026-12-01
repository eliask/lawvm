"""Pure PIT/body materialization helpers for timeline consumers."""

from collections.abc import Mapping
from contextvars import ContextVar
from dataclasses import dataclass
from types import MappingProxyType
from typing import Literal, NamedTuple, Self
from collections.abc import Callable, Sequence

from lawvm.core.duplicate_child_classification import (
    DuplicateChildClassification,
    classify_duplicate_child_family,
    collect_duplicate_child_findings,
    timeline_issue_kind_for_duplicate_classification,
)
from lawvm.core.ir import (
    IRNode,
    IRStatute,
    LegalAddress,
    LegalOperation,
    ProvisionVersion,
    build_legal_operation_without_scope_confidence,
    operation_write_origin_or_none,
    version_source_grouping_key,
)
from lawvm.core.ir_helpers import _kind_str, irnode_to_text
from lawvm.core.mutation_boundary import TreePath
from lawvm.core.node_kind_registry import spec_for
from lawvm.core.provenance import MigrationEvent
from lawvm.core.semantic_types import IRNodeKind, StructuralAction
from lawvm.core.statute_tree_paths import STATUTE_SUPPLEMENTS_ROOT_LABEL
from lawvm.core.timeline_addresses import (
    _address_prefix_matches,
    _iter_statute_nodes_with_address,
    _retarget_root_node,
    _retarget_version_content,
    _sort_label_key,
    legal_address_sort_key,
    legal_address_prefix,
    iter_flattened_addressed_descendants,
)
from lawvm.core.timeline_lineage import (
    LineageSegment,
    LineageBranchAmbiguityError,
    LineageCycleError,
    _address_identity_prefix_matches,
    lineage_segments,
    replace_address_prefix,
)
from lawvm.core.timeline_results import (
    MaterializationResult,
    TimelineAbsenceAdmissionContext,
    TimelineIssue,
    TimelineIssueKind,
    TombstoneRecord,
    timeline_version_state_root,
)
from lawvm.core.promotion_chain_carriers.execution_subject import (
    closed_legal_operation_projection,
)
from lawvm.core.timeline_occurrence import (
    TimelineSnapshotOwnership,
    selected_timeline_snapshot_ownership,
)
from lawvm.core.timeline_selection import content_is_repeal_placeholder
from lawvm.substrate.canonical_json import JsonValue

SPARSE_PRESERVED_TAIL_ATTR = "lawvm_sparse_preserved_tail"
SPARSE_PARENT_OVERLAY_POLICY = "sparse_parent_overlay_preserve_tail"

_ActivePrefixKey = tuple[str | None, TreePath]


@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class _ActiveChildOverrides:
    """Read-only lookup tables for one materialization active-map snapshot.

    ``by_parent`` preserves the existing direct-child lookup.  ``by_prefix``
    narrows transparent-carrier candidates before the original structural
    match and ambiguity checks.  ``by_path_prefix`` is the same active rows
    grouped by path only, so a root-agnostic descendant filter keeps every
    root the unindexed scan would keep.  Neither index selects a node or
    grants authority.
    """

    by_parent: Mapping[
        LegalAddress,
        Mapping[LegalAddress, IRNode | None],
    ]
    by_prefix: Mapping[
        _ActivePrefixKey,
        tuple[tuple[LegalAddress, IRNode | None], ...],
    ]
    by_path_prefix: Mapping[
        TreePath,
        tuple[tuple[LegalAddress, IRNode | None], ...],
    ]
_MATERIALIZATION_SELECTION_STATUSES = frozenset(
    {
        "selected",
        "inactive",
        "ambiguous_missing_scope",
        "ambiguous_equal_rank",
    }
)


def _child_address(
    parent: LegalAddress,
    key: tuple[str, str],
    *,
    ordinal: int | None = None,
) -> LegalAddress:
    """Extend an address without dropping its root or ancestor ordinals."""

    ordinals = parent.ordinals
    if ordinal is not None:
        ordinals = (*ordinals, (len(parent.path), ordinal))
    return LegalAddress(
        path=parent.path + (key,),
        ordinals=ordinals,
        root=parent.root,
    )


@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class MaterializationSelectionState:
    address: LegalAddress
    materialization_status: Literal[
        "selected",
        "inactive",
        "ambiguous_missing_scope",
        "ambiguous_equal_rank",
    ]
    version: ProvisionVersion | None = None

    def __post_init__(self) -> None:
        if not isinstance(self.address, LegalAddress):
            raise TypeError("MaterializationSelectionState.address must be LegalAddress")
        if self.materialization_status not in _MATERIALIZATION_SELECTION_STATUSES:
            raise ValueError(
                "MaterializationSelectionState.materialization_status is not supported"
            )
        if self.version is not None and not isinstance(self.version, ProvisionVersion):
            raise TypeError(
                "MaterializationSelectionState.version must be ProvisionVersion or None"
            )
        if self.materialization_status == "selected" and self.version is None:
            raise ValueError(
                "MaterializationSelectionState selected status requires a version"
            )
        if self.materialization_status != "selected" and self.version is not None:
            raise ValueError(
                "MaterializationSelectionState non-selected status cannot carry a version"
            )


@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class MaterializationSelectionProjection:
    """Named result of projecting selected versions onto visible addresses.

    The three values travel together across the materialization seam.  Keeping
    them in a named carrier prevents callers from accidentally swapping the
    active-version map and the ambiguity ledger.  ``active`` and
    ``active_versions`` are frozen at construction; a later enrichment pass
    must ``dict(...)``-copy before mutating.
    """

    active: Mapping[LegalAddress, IRNode | None]
    active_versions: Mapping[LegalAddress, ProvisionVersion]
    ambiguous_addresses: tuple[LegalAddress, ...]
    migration_arrivals: frozenset[LegalAddress] = frozenset()

    def __post_init__(self) -> None:
        # Named freeze owner for the two selection maps: copy then seal via
        # MappingProxyType so callers cannot alias-mutate the projection.
        object.__setattr__(self, "active", MappingProxyType(dict(self.active)))
        object.__setattr__(
            self,
            "active_versions",
            MappingProxyType(dict(self.active_versions)),
        )


def _migration_scope_contains(outer: LegalAddress, inner: LegalAddress) -> bool:
    return _address_identity_prefix_matches(inner, outer)


@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class MigrationPrewaveOccupancy:
    """Visible structural occurrences at the immediately preceding legal date."""

    enclosing_wave: tuple[MigrationEvent, ...]
    visible: Mapping[LegalAddress, IRNode] | None
    unresolved: tuple[LegalAddress, ...] = ()
    obscured_sources: frozenset[LegalAddress] = frozenset()
    unverified_base_addresses: frozenset[LegalAddress] = frozenset()

    def __post_init__(self) -> None:
        if self.visible is not None:
            object.__setattr__(self, "visible", MappingProxyType(dict(self.visible)))

    @classmethod
    def observe(
        cls, enclosing_wave: tuple[MigrationEvent, ...], cut: MaterializationResult | None,
        synthesized: set[LegalAddress],
        unverified_base_addresses: set[LegalAddress],
        *,
        earlier_events: tuple[MigrationEvent, ...],
    ) -> Self:
        if cut is None or any(issue.blocking and issue.address is None for issue in cut.issues):
            return cls(enclosing_wave=enclosing_wave, visible=None, unverified_base_addresses=frozenset(unverified_base_addresses))
        # Retain the observed source and destination subtrees. Compare slots
        # across ordinals here so that the proof can see a competing occurrence
        # of the same label. Exact identity still controls routing and vacating.
        scope_paths = {
            (address.root, address.path)
            for event in enclosing_wave for address in (event.from_address, event.to_address)
        }
        return cls(
            enclosing_wave=enclosing_wave,
            visible={
                address: node for address, node in _iter_statute_nodes_with_address(
                    cut.statute, preserve_compartment_roots=True,
                )
                if address not in synthesized
                and any((address.root, address.path[:depth]) in scope_paths for depth in range(len(address.path) + 1))
            },
            unresolved=tuple(dict.fromkeys((
                *(issue.address for issue in cut.issues if issue.blocking and issue.address is not None),
                *(endpoint for event in earlier_events for endpoint in (event.from_address, event.to_address)),
            ))),
            obscured_sources=frozenset(
                issue.address for issue in cut.issues
                if issue.kind == "selected_address_filtered_from_active_set" and issue.address is not None
            ),
        )


@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class _MigrationArrival:
    origin: LegalAddress
    destination: LegalAddress
    events: tuple[MigrationEvent, ...]

    @classmethod
    def from_route(cls, origin: LegalAddress, route: tuple[LineageSegment, ...]) -> Self:
        events: list[MigrationEvent] = []
        for segment in route:
            if segment.event is not None:
                events.append(segment.event)
                events.extend(segment.enclosing_events)
        return cls(origin=origin, destination=route[-1].to_address, events=tuple(events))


@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class _MigrationPlacement:
    arrivals: Mapping[LegalAddress, LegalAddress]
    blocked: frozenset[LegalAddress]
    uncovered_sources: frozenset[LegalAddress]
    transported_vacancies: frozenset[LegalAddress] = frozenset()
    superseded: Mapping[LegalAddress, str]

    def __post_init__(self) -> None:
        object.__setattr__(self, "arrivals", MappingProxyType(dict(self.arrivals)))
        object.__setattr__(self, "superseded", MappingProxyType(dict(self.superseded)))


def withhold_detached_migration_scopes(
    active: dict[LegalAddress, IRNode | None],
    active_versions: dict[LegalAddress, ProvisionVersion],
    events: tuple[MigrationEvent, ...],
    issues: list[TimelineIssue],
) -> tuple[LegalAddress, ...]:
    """A rekeyed map cannot witness its original enclosing-wave occupants."""
    scope_events: dict[LegalAddress, list[MigrationEvent]] = {}
    for event in events:
        for endpoint in (event.from_address, event.to_address):
            scope_events.setdefault(endpoint, []).append(event)
    if not scope_events:
        return ()
    for address in tuple(active):
        if any(_migration_scope_contains(scope, address) for scope in scope_events):
            active.pop(address, None)
            active_versions.pop(address, None)
    addresses = tuple(sorted(scope_events, key=legal_address_sort_key))
    for address in addresses:
        active[address] = None
        issues.append(TimelineIssue(
            kind="ambiguous_migration_branch",
            message=f"Cannot establish pre-move occupants of {address} from rekeyed timelines",
            address=address,
            witness_event_ids=tuple(sorted({event.event_id for event in scope_events[address]})),
        ))
    return addresses


def _check_migration_arrivals(
    arrivals: Sequence[_MigrationArrival],
    occupancy: MigrationPrewaveOccupancy,
    states: Sequence[MaterializationSelectionState],
    *,
    migration_events: tuple[MigrationEvent, ...],
    as_of: str,
    query_ownership: Mapping[LegalAddress, TimelineSnapshotOwnership],
    issues: list[TimelineIssue] | None,
) -> _MigrationPlacement:
    """Bind each arrival to its pre-wave occurrence and simultaneous departure."""
    by_origin = {arrival.origin: arrival for arrival in arrivals}
    visible = occupancy.visible
    uncovered_sources: set[LegalAddress] = set()
    earlier_nodes = {
        state.address: state.version.content
        for state in states
        if state.version is not None and state.version.content is not None
    }
    carried_children: dict[LegalAddress, dict[LegalAddress, IRNode]] = {}
    possible_sources = visible if visible is not None else occupancy.unverified_base_addresses
    wave_sources = {event.from_address for event in occupancy.enclosing_wave}
    if possible_sources:
        for address in sorted(possible_sources, key=legal_address_sort_key):
            if address in earlier_nodes or not any(
                legal_address_prefix(address, depth) in wave_sources
                for depth in range(len(address.path) + 1)
            ):
                continue
            try:
                route = lineage_segments(address, migration_events, as_of_date=as_of, address_prefix_matches=_address_prefix_matches)
            except (LineageBranchAmbiguityError, LineageCycleError) as exc:
                uncovered_sources.add(address)
                if issues is not None:
                    issues.append(TimelineIssue(kind="ambiguous_migration_branch", message=str(exc), address=address))
                continue
            arrival = _MigrationArrival.from_route(address, route)
            destination = arrival.destination
            if destination == address or not any(
                event in occupancy.enclosing_wave for event in arrival.events
            ):
                continue
            by_origin[address] = arrival
            if visible is None:
                uncovered_sources.add(address)
                continue
            ancestor = address.parent()
            while ancestor is not None and ancestor not in earlier_nodes:
                ancestor = ancestor.parent()
            carrier = by_origin.get(ancestor) if ancestor is not None else None
            if (
                carrier is None or carrier.events != arrival.events
                or replace_address_prefix(address, carrier.origin, carrier.destination) != destination
            ):
                uncovered_sources.add(address)
                continue
            if carrier.origin not in carried_children:
                carried_children[carrier.origin] = dict(iter_flattened_addressed_descendants(earlier_nodes[carrier.origin], carrier.origin))
            if carried_children[carrier.origin].get(address) != visible[address]:
                uncovered_sources.add(address)
    arrivals = tuple(by_origin.values())
    guarded = {
        arrival.destination for arrival in arrivals
        if any(event in occupancy.enclosing_wave for event in arrival.events)
    }
    if not guarded:
        return _MigrationPlacement(arrivals={}, blocked=frozenset(), uncovered_sources=frozenset(uncovered_sources), superseded={})
    by_destination: dict[LegalAddress, list[_MigrationArrival]] = {}
    outgoing = {arrival.origin: arrival for arrival in arrivals if arrival.origin != arrival.destination}
    for arrival in arrivals:
        if visible is not None and arrival.origin == arrival.destination and arrival.origin not in visible:
            # A native raw timeline can be older than the complete selected
            # snapshot that removed its address. The selected forest owns it.
            continue
        by_destination.setdefault(arrival.destination, []).append(arrival)
    indexed_slots: dict[tuple[str | None, TreePath], list[LegalAddress]] = {}
    if visible is not None:
        for address in visible:
            indexed_slots.setdefault((address.root, address.path), []).append(address)
    blocked: dict[LegalAddress, str] = {}
    requires_vacating: dict[LegalAddress, _MigrationArrival] = {}
    effective = occupancy.enclosing_wave[0].effective
    newer_complete = {
        state.address: state.version.effective
        for state in states
        if state.version is not None and state.version.source is not None
        and state.version.content is not None and state.version.effective > effective
        and query_ownership.get(state.address) is TimelineSnapshotOwnership.COMPLETE_SUBTREE
        and state.address not in outgoing
    } if effective and visible is not None else {}
    superseded: dict[LegalAddress, str] = {}
    for destination in guarded:
        latest = max(event.effective for arrival in by_destination[destination] for event in arrival.events)
        owner: LegalAddress | None = destination
        while owner is not None and (owner not in newer_complete or newer_complete[owner] <= latest):
            owner = owner.parent()
        if owner in newer_complete:
            superseded[destination] = newer_complete[owner]
    guarded.difference_update(superseded)
    late_or_unresolved = tuple(
        state.address for state in states
        if state.materialization_status.startswith("ambiguous")
        or (state.version is not None and state.version.effective >= effective)
    )
    for destination in guarded:
        arrivals_here = by_destination[destination]
        if len(arrivals_here) != 1:
            blocked[destination] = "several current occupants arrive at this address"
            continue
        arrival = arrivals_here[0]
        subjects = (arrival.origin, destination)
        route_scopes = tuple(endpoint for event in arrival.events for endpoint in (event.from_address, event.to_address))
        if (
            not effective
            or visible is None
            or any(
                event.effective != effective or event.kind not in {"move", "renumber"}
                or not event.source_statute
                for event in arrival.events
            )
            or arrival.origin not in visible
            or arrival.origin in uncovered_sources
            or arrival.origin in occupancy.obscured_sources
            or arrival.origin.root != destination.root
            or destination.root not in {None, STATUTE_SUPPLEMENTS_ROOT_LABEL}
            or destination.ordinals
            or any(subject.special is not None for subject in subjects)
            or any(
                _migration_scope_contains(address, subject)
                or _migration_scope_contains(subject, address)
                for address in occupancy.unresolved
                for subject in (*subjects, *route_scopes)
            )
            or any(
                _migration_scope_contains(address, subject)
                or _migration_scope_contains(subject, address)
                for address in late_or_unresolved
                for subject in subjects
            )
        ):
            blocked[destination] = "the pre-move source or destination is unresolved"
            continue
        same_slot = indexed_slots.get((destination.root, destination.path))
        if same_slot:
            departure = outgoing.get(destination)
            if same_slot != [destination] or departure is None:
                blocked[destination] = "an independent occupant is present before the move"
                continue
            requires_vacating[destination] = departure
    # A vacating edge remains evidence only while its own destination is
    # admitted. Follow each dependent slot once, including swaps and cycles.
    depends_on: dict[LegalAddress, list[LegalAddress]] = {}
    pending = list(blocked)
    for destination, departure in requires_vacating.items():
        if departure.destination not in guarded:
            blocked[destination] = "the existing occupant has no proved departure"
            pending.append(destination)
        else:
            depends_on.setdefault(departure.destination, []).append(destination)
    for destination in guarded:
        parent = destination.parent()
        while parent is not None:
            if parent in guarded:
                depends_on.setdefault(parent, []).append(destination)
            parent = parent.parent()
    while pending:
        unavailable = pending.pop()
        dependents = depends_on.get(unavailable)
        if dependents is None:
            continue
        for dependent in dependents:
            if dependent not in blocked:
                blocked[dependent] = "the existing occupant's departure is blocked"
                pending.append(dependent)
    if issues is not None:
        for destination, reason in sorted(blocked.items(), key=lambda item: legal_address_sort_key(item[0])):
            competing = by_destination[destination]
            departure = requires_vacating.get(destination)
            witnesses = (*competing, departure) if departure is not None else competing
            events = tuple(event for arrival in witnesses for event in arrival.events)
            issues.append(TimelineIssue(
                kind="ambiguous_migration_branch",
                message=(
                    f"{LineageBranchAmbiguityError.diagnostic_id}: {destination}: {reason}; "
                    f"origins: {', '.join(str(arrival.origin) for arrival in competing)}"
                ),
                address=destination,
                witness_event_ids=tuple(sorted({event.event_id for event in events})),
                witness_source_statutes=tuple(sorted({event.source_statute for event in events if event.source_statute})),
                witness_execution_dates=tuple(sorted({event.effective for event in events if event.effective})),
            ))
    admitted = {destination: by_destination[destination][0].origin for destination in guarded - blocked.keys()}
    transported_vacancies: set[LegalAddress] = set()
    if visible is not None:
        for address in visible:
            own_arrival = by_origin.get(address)
            ancestor = address.parent()
            while ancestor is not None:
                carrier = outgoing.get(ancestor)
                if carrier is not None and admitted.get(carrier.destination) == ancestor:
                    carried = replace_address_prefix(address, ancestor, carrier.destination)
                    if carried not in admitted and (own_arrival is None or own_arrival.destination != carried):
                        transported_vacancies.add(carried)
                ancestor = ancestor.parent()
    return _MigrationPlacement(
        arrivals=admitted,
        blocked=frozenset(blocked),
        uncovered_sources=frozenset(uncovered_sources),
        transported_vacancies=frozenset(transported_vacancies),
        superseded=superseded,
    )


def is_strip_node(node: IRNode) -> bool:
    """Nodes that the replay strips during post-processing."""
    if node.kind == IRNodeKind.OMISSION:
        return True
    if node.kind == IRNodeKind.HCONTAINER and node.attrs.get("name") in ("omission", "conclusions"):
        return True
    return False


def clean_timeline_content(content: IRNode | None) -> IRNode | None:
    """Clean timeline content before materialization."""
    if content is None or not content.children:
        return content
    filtered = []
    for c in content.children:
        if is_strip_node(c):
            continue
        cleaned = clean_timeline_content(c)
        filtered.append(cleaned if cleaned is not None else c)
    if len(filtered) == len(content.children) and all(f is o for f, o in zip(filtered, content.children, strict=True)):
        return content
    return IRNode(
        kind=content.kind,
        label=content.label,
        text=content.text,
        attrs=dict(content.attrs),
        children=tuple(filtered),
    )


def normalize_base_node(node: IRNode) -> IRNode:
    """Apply text normalization and omission stripping to base content."""
    from lawvm.core.tree_ops import normalize_text

    normalized = normalize_text(node)
    if normalized.children:
        filtered = []
        for c in normalized.children:
            if is_strip_node(c):
                continue
            filtered.append(normalize_base_node(c))
        if len(filtered) != len(normalized.children):
            return IRNode(
                kind=normalized.kind,
                label=normalized.label,
                text=normalized.text,
                attrs=dict(normalized.attrs),
                children=tuple(filtered),
            )
    return normalized


def _node_has_duplicate_raw_children(node: IRNode) -> bool:
    """Return whether ``node`` has duplicate labeled direct children."""
    counts: dict[tuple[str, str], int] = {}
    for child in node.children:
        if child.label is None:
            continue
        key = (_kind_str(child.kind), child.label)
        counts[key] = (counts[key] if key in counts else 0) + 1
        if counts[key] > 1:
            return True
    return False


_SNAPSHOT_OWNERSHIP: ContextVar[Mapping[LegalAddress, TimelineSnapshotOwnership] | None] = (
    ContextVar("lawvm_timeline_snapshot_ownership", default=None)
)
_MIGRATION_ARRIVALS: ContextVar[frozenset[LegalAddress]] = ContextVar(
    "lawvm_timeline_proved_migration_arrivals", default=frozenset(),
)


def _ownership_at(address: LegalAddress) -> TimelineSnapshotOwnership:
    ownership = _SNAPSHOT_OWNERSHIP.get()
    if ownership is None:
        return TimelineSnapshotOwnership.NODE_ONLY
    fact = ownership.get(address)
    if fact is None:
        return TimelineSnapshotOwnership.NODE_ONLY
    return fact


def _address_is_complete_snapshot_owner(address: LegalAddress) -> bool:
    """Return whether the selected version at address owns its full child surface."""
    return _ownership_at(address) is TimelineSnapshotOwnership.COMPLETE_SUBTREE


def _address_preserves_unstated_tail(address: LegalAddress) -> bool:
    """Return whether the selected version at address is a sparse overlay."""
    return _ownership_at(address) is TimelineSnapshotOwnership.SPARSE_OVERLAY


def _snapshot_ownership_is_unresolved(address: LegalAddress) -> bool:
    """Return whether selected ownership at address is an unresolved collision."""
    return _ownership_at(address) is TimelineSnapshotOwnership.UNRESOLVED


def _record_unresolved_snapshot_ownership(
    address: LegalAddress,
    *,
    issue_sink: list[TimelineIssue] | None,
    emit_warnings: bool,
    record_issue: Callable[..., None],
) -> None:
    """Record one withheld address. A second path for the same address is a no-op."""

    if issue_sink is not None and any(
        issue.kind == "unresolved_snapshot_ownership" and issue.address == address
        for issue in issue_sink
    ):
        return
    record_issue(
        issue_sink,
        kind="unresolved_snapshot_ownership",
        message=(
            "materialize_body: unresolved snapshot ownership at "
            f"{address} withholds assembly; the address is not materialized "
            "as node-only or sparse-overlay"
        ),
        address=address,
        emit_warnings=emit_warnings,
    )


def _append_emitted(children: list[IRNode], node: IRNode | None) -> None:
    """Append a node that assembly emitted. ``None`` means do not emit that address."""

    if node is not None:
        children.append(node)


@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class _SparseOverlayChildSelection:
    """Classify sparse labeled children without collapsing duplicate candidates.

    ``unique`` and ``ambiguous`` are frozen at construction; a later enrichment
    pass must ``dict(...)``-copy before mutating.
    """

    unique: Mapping[tuple[str, str], IRNode]
    ambiguous: Mapping[tuple[str, str], tuple[IRNode, ...]]

    def __post_init__(self) -> None:
        # Named freeze owner for the two labeled selection maps: copy then seal
        # via MappingProxyType so callers cannot alias-mutate the selection.
        object.__setattr__(self, "unique", MappingProxyType(dict(self.unique)))
        object.__setattr__(
            self,
            "ambiguous",
            MappingProxyType(dict(self.ambiguous)),
        )


def _sparse_overlay_child_map(content: IRNode) -> _SparseOverlayChildSelection:
    candidates: dict[tuple[str, str], list[IRNode]] = {}
    for child in content.children:
        if (
            child.label is None
            or is_strip_node(child)
            or not (
                child.attrs.get("lawvm_repeal_placeholder") == "1"
                or bool(irnode_to_text(child).strip())
            )
        ):
            continue
        key = (_kind_str(child.kind), child.label)
        candidates.setdefault(key, []).append(child)

    unique: dict[tuple[str, str], IRNode] = {}
    ambiguous: dict[tuple[str, str], tuple[IRNode, ...]] = {}
    for key, children in candidates.items():
        if len(children) == 1:
            unique[key] = children[0]
        else:
            ambiguous[key] = tuple(children)
    return _SparseOverlayChildSelection(unique=unique, ambiguous=ambiguous)


@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class _SparseOverlayUnlabeledSelection:
    """Classify sparse unlabeled children without collapsing same-kind candidates.

    ``unique`` and ``ambiguous`` are frozen at construction; a later enrichment
    pass must ``dict(...)``-copy before mutating.
    """

    unique: Mapping[str, IRNode]
    ambiguous: Mapping[str, tuple[IRNode, ...]]

    def __post_init__(self) -> None:
        # Named freeze owner for the two unlabeled selection maps: copy then
        # seal via MappingProxyType so callers cannot alias-mutate the selection.
        object.__setattr__(self, "unique", MappingProxyType(dict(self.unique)))
        object.__setattr__(
            self,
            "ambiguous",
            MappingProxyType(dict(self.ambiguous)),
        )


def _sparse_overlay_unlabeled_by_kind(
    content: IRNode,
) -> _SparseOverlayUnlabeledSelection:
    candidates: dict[str, list[IRNode]] = {}
    for child in content.children:
        if child.label is not None or is_strip_node(child):
            continue
        kind = _kind_str(child.kind)
        candidates.setdefault(kind, []).append(child)

    unique: dict[str, IRNode] = {}
    ambiguous: dict[str, tuple[IRNode, ...]] = {}
    for kind, children in candidates.items():
        if len(children) == 1:
            unique[kind] = children[0]
        else:
            ambiguous[kind] = tuple(children)
    return _SparseOverlayUnlabeledSelection(unique=unique, ambiguous=ambiguous)


def _mark_sparse_preserved_tail(node: IRNode) -> IRNode:
    normalized = normalize_base_node(node)
    attrs = dict(normalized.attrs)
    attrs[SPARSE_PRESERVED_TAIL_ATTR] = "1"
    return IRNode(
        kind=normalized.kind,
        label=normalized.label,
        text=normalized.text,
        attrs=attrs,
        children=normalized.children,
    )


def _merge_sparse_overlay_over_base(
    base_content: IRNode,
    sparse_content: IRNode,
    parent_address: LegalAddress,
    active: dict[LegalAddress, IRNode | None],
    label_norm: Callable[[str], str] | None,
    active_prefixes: set[TreePath] | None,
    issue_sink: list[TimelineIssue] | None,
    emit_warnings: bool,
    *,
    record_issue: Callable[..., None],
    active_child_overrides: _ActiveChildOverrides | None,
) -> IRNode:
    """Overlay a sparse selected parent snapshot while preserving omitted base children."""
    sparse_children = _sparse_overlay_child_map(sparse_content)
    labeled_overrides = sparse_children.unique
    for key, candidates in sorted(sparse_children.ambiguous.items()):
        witnesses = "; ".join(
            repr(irnode_to_text(candidate).strip()[:320]) for candidate in candidates
        )
        child_address = _child_address(parent_address, key)
        record_issue(
            issue_sink,
            kind="duplicate_sparse_overlay_child_ambiguous",
            message=(
                "sparse overlay duplicate child was rejected under "
                f"{parent_address}: {key[0]}:{key[1]} has {len(candidates)} "
                f"candidates; witnesses={witnesses}"
            ),
            address=child_address,
            emit_warnings=emit_warnings,
        )
        _record_duplicate_child_classifications(
            issue_sink,
            node=sparse_content,
            parent_address=parent_address,
            classification_hint="unresolved_duplicate",
            emit_warnings=emit_warnings,
            record_issue=record_issue,
        )
    unlabeled_selection = _sparse_overlay_unlabeled_by_kind(sparse_content)
    unlabeled_overrides = unlabeled_selection.unique
    for kind, candidates in sorted(unlabeled_selection.ambiguous.items()):
        witnesses = "; ".join(
            repr(irnode_to_text(candidate).strip()[:320]) for candidate in candidates
        )
        child_address = _child_address(parent_address, (kind, ""))
        record_issue(
            issue_sink,
            kind="duplicate_sparse_overlay_unlabeled_child_ambiguous",
            message=(
                "sparse overlay duplicate unlabeled child was rejected under "
                f"{parent_address}: {kind} has {len(candidates)} candidates; "
                f"witnesses={witnesses}"
            ),
            address=child_address,
            emit_warnings=emit_warnings,
        )
    active_direct_child_overrides = {
        address.path[-1]: content
        for address, content in (
            (
                active_child_overrides.by_parent[parent_address]
                if parent_address in active_child_overrides.by_parent
                else {}
            )
            if active_child_overrides is not None
            else {}
        ).items()
        if address.ordinal_at(len(parent_address.path)) is None
    }
    seen_labeled: set[tuple[str, str]] = set()
    seen_unlabeled: set[str] = set()
    children: list[IRNode] = []

    for base_child in base_content.children:
        if is_strip_node(base_child):
            continue
        if base_child.label is not None:
            key = (_kind_str(base_child.kind), base_child.label)
            override = labeled_overrides.get(key)
            if override is not None:
                seen_labeled.add(key)
                child_addr = _child_address(parent_address, key)
                _append_emitted(
                    children,
                    apply_overlays(
                        override,
                        child_addr,
                        active,
                        label_norm,
                        active_prefixes,
                        issue_sink=issue_sink,
                        emit_warnings=emit_warnings,
                        record_issue=record_issue,
                        active_child_overrides=active_child_overrides,
                    ),
                )
            else:
                seen_labeled.add(key)
                child_addr = _child_address(parent_address, key)
                if key in active_direct_child_overrides:
                    active_child = active_direct_child_overrides[key]
                    if active_child is not None:
                        assembled = apply_overlays(
                            active_child,
                            child_addr,
                            active,
                            label_norm,
                            active_prefixes,
                            issue_sink=issue_sink,
                            emit_warnings=emit_warnings,
                            record_issue=record_issue,
                            active_child_overrides=active_child_overrides,
                        )
                        # An unresolved child is not an overlay. Keep the base tail.
                        if assembled is None:
                            children.append(_mark_sparse_preserved_tail(base_child))
                        else:
                            children.append(assembled)
                else:
                    children.append(_mark_sparse_preserved_tail(base_child))
            continue

        kind = _kind_str(base_child.kind)
        override = unlabeled_overrides.get(kind)
        if override is not None:
            seen_unlabeled.add(kind)
            children.append(normalize_base_node(override))
        else:
            children.append(normalize_base_node(base_child))

    for child in sparse_content.children:
        if is_strip_node(child):
            continue
        if child.label is not None:
            key = (_kind_str(child.kind), child.label)
            if key in sparse_children.ambiguous:
                # The rejection and both source witnesses were recorded above;
                # do not let the first/last candidate acquire replay authority.
                continue
            if key in seen_labeled:
                continue
            seen_labeled.add(key)
            child_addr = _child_address(parent_address, key)
            node = apply_overlays(
                child,
                child_addr,
                active,
                label_norm,
                active_prefixes,
                issue_sink=issue_sink,
                emit_warnings=emit_warnings,
                record_issue=record_issue,
                active_child_overrides=active_child_overrides,
            )
            if node is None:
                continue
            insert_key = _sort_label_key(key[1])
            insert_idx = len(children)
            for idx, existing in enumerate(children):
                if _kind_str(existing.kind) == key[0] and existing.label is not None:
                    if _sort_label_key(existing.label) > insert_key:
                        insert_idx = idx
                        break
            children.insert(insert_idx, node)
            continue

        kind = _kind_str(child.kind)
        if kind in unlabeled_selection.ambiguous:
            # The rejection and all source witnesses were recorded above; do
            # not let the first/last candidate acquire replay authority.
            continue
        if kind not in seen_unlabeled:
            children.append(normalize_base_node(child))
            seen_unlabeled.add(kind)

    return IRNode(
        kind=sparse_content.kind,
        label=sparse_content.label,
        text=sparse_content.text,
        attrs=dict(sparse_content.attrs),
        children=tuple(children),
    )


def _content_is_whole_node_repeal_tombstone(content: IRNode) -> bool:
    """Return whether placeholder content represents a full-address tombstone."""
    if content.attrs.get("lawvm_repeal_placeholder") != "1":
        return False
    non_substantive = {IRNodeKind.NUM, IRNodeKind.HEADING}
    return all(child.kind in non_substantive for child in content.children)


def _record_duplicate_child_classifications(
    issue_sink: list[TimelineIssue] | None,
    *,
    node: IRNode,
    parent_address: LegalAddress,
    classification_hint: DuplicateChildClassification | None,
    emit_warnings: bool,
    record_issue: Callable[..., None],
) -> None:
    """Emit typed classifications for duplicate child families under ``node``."""
    for finding in collect_duplicate_child_findings(
        node,
        parent_address=parent_address,
        classification_hint=classification_hint,
    ):
        issue_kind = timeline_issue_kind_for_duplicate_classification(
            finding.classification
        )
        if _duplicate_issue_already_recorded(
            issue_sink,
            kind=issue_kind,
            address=finding.child_address(),
        ):
            continue
        record_issue(
            issue_sink,
            kind=issue_kind,
            message=(
                f"duplicate child {finding.child_kind}:{finding.child_label} "
                f"under {finding.parent_address} classified as {finding.classification}: "
                f"{finding.reason}"
            ),
            address=finding.child_address(),
            emit_warnings=emit_warnings,
        )


def _record_duplicate_child_family_classification(
    issue_sink: list[TimelineIssue] | None,
    *,
    parent_address: LegalAddress,
    children: Sequence[IRNode],
    classification_hint: DuplicateChildClassification,
    emit_warnings: bool,
    record_issue: Callable[..., None],
) -> None:
    finding = classify_duplicate_child_family(
        parent_address,
        children,
        classification_hint=classification_hint,
    )
    if finding is None:
        return
    issue_kind = timeline_issue_kind_for_duplicate_classification(
        finding.classification
    )
    if _duplicate_issue_already_recorded(
        issue_sink,
        kind=issue_kind,
        address=finding.child_address(),
    ):
        return
    record_issue(
        issue_sink,
        kind=issue_kind,
        message=(
            f"duplicate child {finding.child_kind}:{finding.child_label} "
            f"under {finding.parent_address} classified as {finding.classification}: "
            f"{finding.reason}"
        ),
        address=finding.child_address(),
        emit_warnings=emit_warnings,
    )


def _duplicate_issue_already_recorded(
    issue_sink: list[TimelineIssue] | None,
    *,
    kind: TimelineIssueKind,
    address: LegalAddress,
) -> bool:
    """Keep one continuity residual per duplicate family and rooted address."""

    if issue_sink is None:
        return False
    return any(issue.kind == kind and issue.address == address for issue in issue_sink)


def _node_has_relative_address(
    node: IRNode,
    relative_path: TreePath,
) -> bool:
    """Return whether ``node`` contains the given labeled descendant path."""
    if not relative_path:
        return True
    kind, label = relative_path[0]
    for child in node.children:
        if child.label is None:
            if _kind_str(child.kind) == kind and not label:
                if _node_has_relative_address(child, relative_path[1:]):
                    return True
                continue
            if _node_has_relative_address(child, relative_path):
                return True
            continue
        if _kind_str(child.kind) != kind or child.label != label:
            continue
        if _node_has_relative_address(child, relative_path[1:]):
            return True
    return False


def _active_for_transparent_carrier(
    carrier: IRNode,
    parent_address: LegalAddress,
    active: Mapping[LegalAddress, IRNode | None],
    *,
    active_child_overrides: _ActiveChildOverrides | None = None,
) -> dict[LegalAddress, IRNode | None]:
    """Select active descendants represented below an unlabeled carrier.

    Address traversal deliberately treats unlabeled structural nodes as
    transparent.  Materialization must therefore route an active address such
    as ``paragraph:2/subparagraph:2`` through an unlabeled list-intro
    ``subparagraph`` instead of appending a second direct child beside it.
    Ordinal-bearing addresses and multiple structural matches are left to the
    duplicate/ordinal lane: the transparent route has no authority to choose
    an occurrence.
    """

    parent_depth = len(parent_address.path)
    selected: dict[LegalAddress, IRNode | None] = {}
    indexed_candidates = (
        active_child_overrides.by_prefix.get(
            (parent_address.root, parent_address.path)
        )
        if active_child_overrides is not None
        else None
    )
    candidate_items = (
        active.items()
        if indexed_candidates is None
        else (
            (address, content)
            for address, content in indexed_candidates
            if address in active
        )
    )
    for address, content in candidate_items:
        if address.ordinals or not address.has_prefix(parent_address):
            continue
        relative_path = address.path[parent_depth:]
        if (
            relative_path
            and _relative_address_match_count(carrier, relative_path) == 1
        ):
            selected[address] = content
    return selected


def _active_path_prefixes(
    active: Mapping[LegalAddress, IRNode | None],
) -> set[TreePath]:
    """Return path prefixes for a filtered transparent-carrier active map."""

    prefixes: set[TreePath] = set()
    for address in active:
        for depth in range(1, len(address.path)):
            prefixes.add(address.path[:depth])
    return prefixes


def _relative_address_match_count(
    node: IRNode,
    relative_path: TreePath,
) -> int:
    """Count transparent-carrier matches without choosing an ambiguous one."""

    if not relative_path:
        return 1
    kind, label = relative_path[0]
    matches = 0
    for child in node.children:
        if _kind_str(child.kind) == kind and child.label == label:
            matches += _relative_address_match_count(child, relative_path[1:])
        elif child.label is None:
            matches += _relative_address_match_count(child, relative_path)
    return matches


def _ancestor_snapshot_carries_path(
    parent: LegalAddress,
    parent_depth: int,
    active: dict[LegalAddress, IRNode | None],
) -> bool:
    """Return whether a higher active ancestor snapshot already carries ``parent``.

    ``parent_depth`` is the length of ``parent.path``. An ancestor at a strictly
    shallower depth whose active content structurally contains ``parent``'s
    relative path makes synthesizing an empty container at ``parent`` both
    redundant and harmful: the empty container would override the ancestor's
    real, fuller content during overlay. Returning True suppresses synthesis so
    the ancestor's overlay materializes the full subtree.
    """
    for anc_depth in range(1, parent_depth):
        ancestor = legal_address_prefix(parent, anc_depth)
        ancestor_content = active.get(ancestor)
        if ancestor_content is None:
            continue
        if _node_has_relative_address(ancestor_content, parent.path[anc_depth:]):
            return True
    return False


class _VersionRank(NamedTuple):
    effective: str
    enacted: str
    operation_sequence: int


def _version_rank(version: ProvisionVersion) -> _VersionRank:
    """Return the ordering key used to compare selected PIT versions."""
    return _VersionRank(
        version.effective,
        version.enacted,
        version.operation_sequence,
    )


def _stale_descendant_rank_is_dominated(
    ancestor_version: ProvisionVersion,
    descendant_version: ProvisionVersion,
) -> bool:
    """Return whether the ancestor outranks the descendant on the mask clock.

    ``operation_sequence`` is source-local. It breaks an equal-date tie only
    when both versions share a non-empty ``version_source_grouping_key``.
    Equal dates across sources stay unsuppressed.
    """

    ancestor_source = version_source_grouping_key(ancestor_version)
    descendant_source = version_source_grouping_key(descendant_version)
    if ancestor_source and ancestor_source == descendant_source:
        return _version_rank(ancestor_version) > _version_rank(descendant_version)
    return (ancestor_version.effective, ancestor_version.enacted) > (
        descendant_version.effective,
        descendant_version.enacted,
    )


def _descendant_is_at_or_before_ancestor(
    ancestor: ProvisionVersion,
    descendant: ProvisionVersion,
) -> bool:
    """Compare the cutoff used by a repeal or active temporary enclosure."""
    return (descendant.effective, descendant.enacted) <= (
        ancestor.effective, ancestor.enacted,
    )


def _suppress_descendants_under_ancestor_tombstone(
    active: dict[LegalAddress, IRNode | None],
    active_versions: dict[LegalAddress, ProvisionVersion],
) -> tuple[dict[LegalAddress, IRNode | None], dict[LegalAddress, ProvisionVersion]]:
    """Drop selected descendants already owned by a selected ancestor repeal.

    A selected ancestor with ``content=None`` is a sourced tombstone.
    Descendants whose ``(effective, enacted)`` rank is at or before that
    tombstone must not rehydrate the repealed container.  A later descendant
    remains independently actionable.
    """
    filtered_active = dict(active)
    filtered_versions = dict(active_versions)
    tombstone_addresses = tuple(
        address
        for address, content in active.items()
        if content is None and address in active_versions
    )
    for address in tuple(filtered_active):
        if len(address.path) <= 1:
            continue
        descendant_version = filtered_versions.get(address)
        if descendant_version is None:
            continue
        for depth in range(len(address.path) - 1, 0, -1):
            ancestor = legal_address_prefix(address, depth)
            if ancestor not in tombstone_addresses:
                continue
            ancestor_version = filtered_versions.get(ancestor)
            if ancestor_version is None:
                continue
            if _descendant_is_at_or_before_ancestor(ancestor_version, descendant_version):
                filtered_active.pop(address, None)
                filtered_versions.pop(address, None)
                break
    return filtered_active, filtered_versions


def _suppress_stale_descendant_overlays(
    active: dict[LegalAddress, IRNode | None],
    active_versions: dict[LegalAddress, ProvisionVersion],
) -> tuple[dict[LegalAddress, IRNode | None], dict[LegalAddress, ProvisionVersion]]:
    """Drop older descendant overlays already carried by a complete parent snapshot."""
    filtered_active = dict(active)
    filtered_versions = dict(active_versions)
    for address in sorted(
        active,
        key=lambda candidate: (-len(candidate.path), legal_address_sort_key(candidate)),
    ):
        content = filtered_active.get(address)
        if content is None:
            continue
        descendant_version = filtered_versions.get(address)
        if descendant_version is None:
            continue
        for depth in range(len(address.path) - 1, 0, -1):
            ancestor = legal_address_prefix(address, depth)
            ancestor_content = filtered_active.get(ancestor)
            if ancestor_content is None:
                continue
            ancestor_version = filtered_versions.get(ancestor)
            if ancestor_version is None:
                continue
            if not _address_is_complete_snapshot_owner(ancestor):
                continue
            if not _stale_descendant_rank_is_dominated(ancestor_version, descendant_version):
                continue
            if not _node_has_relative_address(ancestor_content, address.path[depth:]):
                continue
            filtered_active.pop(address, None)
            filtered_versions.pop(address, None)
            break
    return filtered_active, filtered_versions


def _base_child_matches_active_descendant(
    child: IRNode,
    child_path: TreePath,
    active: dict[LegalAddress, IRNode | None],
    active_prefixes: set[TreePath] | None,
) -> bool:
    """Return whether active descendant overlays structurally belong under ``child``."""
    candidate_paths: set[TreePath] = set()
    if active_prefixes is not None:
        candidate_paths.update(active_prefixes)
    candidate_paths.update(addr.path for addr in active)
    prefix_len = len(child_path)
    for candidate in candidate_paths:
        if len(candidate) <= prefix_len:
            continue
        if candidate[:prefix_len] != child_path:
            continue
        if _node_has_relative_address(child, candidate[prefix_len:]):
            return True
    return False


def _filtered_active_for_base_child(
    child: IRNode,
    child_path: TreePath,
    active: Mapping[LegalAddress, IRNode | None],
    *,
    child_address: LegalAddress | None = None,
    active_child_overrides: _ActiveChildOverrides | None = None,
) -> tuple[dict[LegalAddress, IRNode | None], set[TreePath]]:
    """Return active entries whose descendant paths structurally belong under ``child``.

    ``by_path_prefix`` narrows candidates. Membership still requires the
    address to be in ``active``, a strict path extension, the optional
    ``child_address`` prefix, and a structural hit. Content is taken from
    ``active``, not from the index.
    """
    filtered_active: dict[LegalAddress, IRNode | None] = {}
    filtered_prefixes: set[TreePath] = set()
    prefix_len = len(child_path)
    if active_child_overrides is not None and prefix_len > 0:
        by_path_prefix = active_child_overrides.by_path_prefix
        # The prefix index holds only paths with at least one active
        # descendant; an absent path has no candidate.
        candidates = (
            (address, active[address])
            for address, _indexed_content in (
                by_path_prefix[child_path] if child_path in by_path_prefix else ()
            )
            if address in active and len(address.path) > prefix_len
        )
    else:
        candidates = (
            (address, content)
            for address, content in active.items()
            if len(address.path) > prefix_len
        )
    for address, content in candidates:
        if child_address is not None and not address.has_prefix(child_address):
            continue
        if address.path[:prefix_len] != child_path:
            continue
        if not _node_has_relative_address(child, address.path[prefix_len:]):
            continue
        filtered_active[address] = content
        for depth in range(1, len(address.path)):
            filtered_prefixes.add(address.path[:depth])
    return filtered_active, filtered_prefixes


def _active_address_prefixes(
    active: Mapping[LegalAddress, IRNode | None],
) -> set[LegalAddress]:
    """Index every identity-preserving active address prefix once per materialization."""
    prefixes: set[LegalAddress] = set()
    for address in active:
        for depth in range(1, len(address.path) + 1):
            prefixes.add(legal_address_prefix(address, depth))
    return prefixes


def _active_ordinal_path_prefixes(
    active: Mapping[LegalAddress, IRNode | None],
) -> set[tuple[str | None, TreePath]]:
    """Index path prefixes that belong to an ordinal-bearing active address."""
    prefixes: set[tuple[str | None, TreePath]] = set()
    for address in active:
        if not address.ordinals:
            continue
        for depth in range(1, len(address.path) + 1):
            prefixes.add((address.root, address.path[:depth]))
    return prefixes


def _build_active_child_overrides(
    active: Mapping[LegalAddress, IRNode | None],
) -> _ActiveChildOverrides:
    by_parent: dict[
        LegalAddress,
        dict[LegalAddress, IRNode | None],
    ] = {}
    by_prefix: dict[
        _ActivePrefixKey,
        list[tuple[LegalAddress, IRNode | None]],
    ] = {}
    by_path_prefix: dict[
        TreePath,
        list[tuple[LegalAddress, IRNode | None]],
    ] = {}
    for address, content in active.items():
        parent = address.parent()
        if parent is None:
            if len(address.path) != 1:
                continue
            parent = LegalAddress(path=(), root=address.root)
        by_parent.setdefault(parent, {})[address] = content
        for depth in range(len(address.path) + 1):
            prefix_path = address.path[:depth]
            prefix_key = (address.root, prefix_path)
            by_prefix.setdefault(prefix_key, []).append((address, content))
            if depth > 0:
                by_path_prefix.setdefault(prefix_path, []).append((address, content))
    return _ActiveChildOverrides(
        by_parent=by_parent,
        by_prefix={key: tuple(items) for key, items in by_prefix.items()},
        by_path_prefix={key: tuple(items) for key, items in by_path_prefix.items()},
    )


def apply_overlays(
    content: IRNode,
    parent_address: LegalAddress,
    active: dict[LegalAddress, IRNode | None],
    label_norm: Callable[[str], str] | None = None,
    active_prefixes: set[TreePath] | None = None,
    issue_sink: list[TimelineIssue] | None = None,
    emit_warnings: bool = True,
    *,
    record_issue: Callable[..., None],
    active_child_overrides: _ActiveChildOverrides | None = None,
) -> IRNode | None:
    """Apply child-level active version overrides to content (overlay semantics).

    ``None`` means this address is withheld and must not be appended.
    """
    parent_len = len(parent_address.path)
    if _snapshot_ownership_is_unresolved(parent_address):
        _record_unresolved_snapshot_ownership(
            parent_address,
            issue_sink=issue_sink,
            emit_warnings=emit_warnings,
            record_issue=record_issue,
        )
        return None
    if _content_is_whole_node_repeal_tombstone(content):
        # A repeal placeholder is an explicit tombstone for this address.  Older
        # descendant timelines may still be active independently, but they must
        # not be rehydrated under the repealed parent during PIT projection.
        return content

    if active_child_overrides is None:
        direct_child_items = tuple(
            (addr, child_content)
            for addr, child_content in active.items()
            if len(addr.path) == parent_len + 1 and addr.parent() == parent_address
        )
    else:
        # The index only narrows. A filtered recursive overlay may pass the
        # parent index with a smaller ``active`` map; content and membership
        # still come from that map, so a wider index cannot select a version.
        indexed_direct = (
            active_child_overrides.by_parent[parent_address]
            if parent_address in active_child_overrides.by_parent
            else {}
        )
        direct_child_items = tuple(
            (addr, active[addr]) for addr in indexed_direct if addr in active
        )
    child_overrides = {
        addr.path[-1]: child_content
        for addr, child_content in direct_child_items
        if addr.ordinal_at(parent_len) is None
    }
    ordinal_child_overrides = {
        addr: child_content
        for addr, child_content in direct_child_items
        if addr.ordinal_at(parent_len) is not None
    }

    # ``None`` means the caller built no prefix index, not that no descendant
    # is active. A built index omits depth 0, so an empty parent path is not
    # a miss either. Return unchanged only for a real prefix-set miss.
    if (
        not child_overrides
        and not ordinal_child_overrides
        and active_prefixes is not None
        and bool(parent_address.path)
        and parent_address.path not in active_prefixes
    ):
        return content

    new_children: list[IRNode] = []
    seen_overrides: set[tuple[str, str]] = set()
    duplicate_replaced_keys: set[tuple[str, str]] = set()
    dup_norm_keys: set[tuple[str, str]] = set()
    duplicate_raw_counts: dict[tuple[str, str], int] = {}
    child_occurrences: dict[tuple[str, str], int] = {}
    matched_ordinal_overrides: set[LegalAddress] = set()
    for child in content.children:
        if child.label is None:
            continue
        raw_key = (_kind_str(child.kind), child.label)
        duplicate_raw_counts[raw_key] = (
            duplicate_raw_counts[raw_key] if raw_key in duplicate_raw_counts else 0
        ) + 1
    if label_norm:
        norm_count: dict[tuple[str, str], int] = {}
        for child in content.children:
            if child.label is None:
                continue
            k = (_kind_str(child.kind), label_norm(child.label))
            norm_count[k] = (norm_count[k] if k in norm_count else 0) + 1
        dup_norm_keys = {k for k, cnt in norm_count.items() if cnt > 1}

    for child in content.children:
        if child.label is None:
            unlabeled_key = (_kind_str(child.kind), "")
            unlabeled_addr = _child_address(parent_address, unlabeled_key)
            if unlabeled_key in child_overrides:
                seen_overrides.add(unlabeled_key)
                override = child_overrides[unlabeled_key]
                if override is not None:
                    _append_emitted(
                        new_children,
                        apply_overlays(
                            override,
                            unlabeled_addr,
                            active,
                            label_norm,
                            active_prefixes,
                            issue_sink=issue_sink,
                            emit_warnings=emit_warnings,
                            record_issue=record_issue,
                            active_child_overrides=active_child_overrides,
                        ),
                    )
            elif (
                active_prefixes is not None
                and unlabeled_addr.path in active_prefixes
            ):
                _append_emitted(
                    new_children,
                    apply_overlays(
                        normalize_base_node(child),
                        unlabeled_addr,
                        active,
                        label_norm,
                        active_prefixes,
                        issue_sink=issue_sink,
                        emit_warnings=emit_warnings,
                        record_issue=record_issue,
                        active_child_overrides=active_child_overrides,
                    ),
                )
            else:
                transparent_active = _active_for_transparent_carrier(
                    child,
                    parent_address,
                    active,
                    active_child_overrides=active_child_overrides,
                )
                if transparent_active:
                    transparent_prefixes = _active_path_prefixes(transparent_active)
                    transparent_overrides = _build_active_child_overrides(
                        transparent_active
                    )
                    routed_children = overlay_on_container(
                        child.children,
                        transparent_active,
                        set(),
                        parent_address.path,
                        active_prefixes=transparent_prefixes,
                        label_norm=label_norm,
                        issue_sink=issue_sink,
                        emit_warnings=emit_warnings,
                        record_issue=record_issue,
                        active_child_overrides=transparent_overrides,
                        parent_address=parent_address,
                    )
                    new_children.append(
                        IRNode(
                            kind=child.kind,
                            label=child.label,
                            text=child.text,
                            attrs=dict(child.attrs),
                            children=routed_children,
                        )
                    )
                    for address in transparent_active:
                        if len(address.path) == parent_len + 1:
                            seen_overrides.add(address.path[-1])
                else:
                    new_children.append(child)
            continue
        norm_label = (
            label_norm(child.label)
            if (label_norm and (_kind_str(child.kind), label_norm(child.label)) not in dup_norm_keys)
            else child.label
        )
        key = (_kind_str(child.kind), norm_label)
        exact_key = (_kind_str(child.kind), child.label)
        child_occurrences[exact_key] = (
            child_occurrences[exact_key] if exact_key in child_occurrences else 0
        ) + 1
        child_addr = _child_address(parent_address, key)
        raw_addr = _child_address(parent_address, exact_key)
        if key not in child_overrides and exact_key in child_overrides and exact_key[1] != key[1]:
            key = exact_key
            child_addr = _child_address(parent_address, key)

        ordinal_override_address: LegalAddress | None = None
        ordinal_override: IRNode | None = None
        occurrence = child_occurrences[exact_key]
        for ordinal_key in (key, exact_key):
            candidate = _child_address(
                parent_address,
                ordinal_key,
                ordinal=occurrence,
            )
            if candidate in ordinal_child_overrides:
                ordinal_override_address = candidate
                ordinal_override = ordinal_child_overrides[candidate]
                break
        if ordinal_override_address is not None:
            matched_ordinal_overrides.add(ordinal_override_address)
            if ordinal_override is not None:
                _append_emitted(
                    new_children,
                    apply_overlays(
                        ordinal_override,
                        ordinal_override_address,
                        active,
                        label_norm,
                        active_prefixes,
                        issue_sink=issue_sink,
                        emit_warnings=emit_warnings,
                        record_issue=record_issue,
                        active_child_overrides=active_child_overrides,
                    ),
                )
            continue

        if (duplicate_raw_counts.get(exact_key) or 0) > 1 and (key in child_overrides or exact_key in child_overrides):
            override_key = key if key in child_overrides else exact_key
            override = child_overrides[override_key]
            if override is not None and _address_is_complete_snapshot_owner(
                _child_address(parent_address, override_key)
            ):
                seen_overrides.add(key)
                seen_overrides.add(exact_key)
                if override_key in duplicate_replaced_keys:
                    continue
                duplicate_replaced_keys.add(override_key)
                record_issue(
                    issue_sink,
                    kind="duplicate_selected_child_replaced_by_exact_child_overlay",
                    message=(
                        "apply_overlays: replaced duplicate selected children "
                        f"at {child_addr} with a complete direct child overlay"
                    ),
                    address=child_addr,
                    emit_warnings=emit_warnings,
                )
                _append_emitted(
                    new_children,
                    apply_overlays(
                        override,
                        child_addr,
                        active,
                        label_norm,
                        active_prefixes,
                        issue_sink=issue_sink,
                        emit_warnings=emit_warnings,
                        record_issue=record_issue,
                        active_child_overrides=active_child_overrides,
                    ),
                )
                continue
            seen_overrides.add(key)
            seen_overrides.add(exact_key)
            record_issue(
                issue_sink,
                kind="duplicate_selected_address_descendant_overlay",
                message=(
                    "apply_overlays: preserved duplicate-labeled selected content "
                    f"at {raw_addr} and ignored ambiguous direct child override"
                ),
                address=raw_addr,
                emit_warnings=emit_warnings,
            )
            _record_duplicate_child_classifications(
                issue_sink,
                node=content,
                parent_address=parent_address,
                classification_hint="unresolved_duplicate",
                emit_warnings=emit_warnings,
                record_issue=record_issue,
            )
            normalized = normalize_base_node(child)
            child_active, child_active_prefixes = _filtered_active_for_base_child(
                normalized,
                raw_addr.path,
                active,
                active_child_overrides=active_child_overrides,
            )
            if child_active:
                _append_emitted(
                    new_children,
                    apply_overlays(
                        normalized,
                        raw_addr,
                        child_active,
                        label_norm,
                        child_active_prefixes,
                        issue_sink=issue_sink,
                        emit_warnings=emit_warnings,
                        record_issue=record_issue,
                        active_child_overrides=active_child_overrides,
                    ),
                )
            else:
                new_children.append(normalized)
            continue

        if key in child_overrides:
            seen_overrides.add(key)
            override = child_overrides[key]
            if override is not None:
                _append_emitted(
                    new_children,
                    apply_overlays(
                        override,
                        child_addr,
                        active,
                        label_norm,
                        active_prefixes,
                        issue_sink=issue_sink,
                        emit_warnings=emit_warnings,
                        record_issue=record_issue,
                        active_child_overrides=active_child_overrides,
                    ),
                )
        elif active_prefixes is not None and child_addr.path in active_prefixes:
            normalized = normalize_base_node(child)
            _append_emitted(
                new_children,
                apply_overlays(
                    normalized,
                    child_addr,
                    active,
                    label_norm,
                    active_prefixes,
                    issue_sink=issue_sink,
                    emit_warnings=emit_warnings,
                    record_issue=record_issue,
                    active_child_overrides=active_child_overrides,
                ),
            )
        else:
            new_children.append(child)

    for key, override in child_overrides.items():
        if key not in seen_overrides and override is not None and key in dup_norm_keys:
            record_issue(
                issue_sink,
                kind="duplicate_normalized_sibling_override",
                message=(
                    f"_apply_overlays: override {key!r} could not be matched to any "
                    f"sibling under {parent_address} (normalized-duplicate siblings "
                    f"exist, exact-label fallback did not match)"
                ),
                address=parent_address,
                emit_warnings=emit_warnings,
            )
    def _closed_complete_at(address: LegalAddress) -> bool:
        return address not in _MIGRATION_ARRIVALS.get() and (
            _address_is_complete_snapshot_owner(address)
            or _address_is_complete_snapshot_owner(parent_address)
        )

    def _refuse_unproved_anchor(address: LegalAddress) -> None:
        record_issue(
            issue_sink,
            kind="missing_replace_target",
            message=(
                "apply_overlays: refused to install "
                f"{address} without an independently proved relative anchor"
            ),
            address=address,
            emit_warnings=emit_warnings,
        )

    for key, override in child_overrides.items():
        if key not in seen_overrides and override is not None and key not in dup_norm_keys:
            child_addr = _child_address(parent_address, key)
            if _snapshot_ownership_is_unresolved(child_addr):
                _record_unresolved_snapshot_ownership(
                    child_addr,
                    issue_sink=issue_sink,
                    emit_warnings=emit_warnings,
                    record_issue=record_issue,
                )
                continue
            if _closed_complete_at(child_addr):
                _refuse_unproved_anchor(child_addr)
                continue
            node = apply_overlays(
                override,
                child_addr,
                active,
                label_norm,
                active_prefixes,
                issue_sink=issue_sink,
                emit_warnings=emit_warnings,
                record_issue=record_issue,
                active_child_overrides=active_child_overrides,
            )
            if node is None:
                continue
            insert_key = _sort_label_key(key[1])
            insert_idx = len(new_children)
            for idx, existing in enumerate(new_children):
                if _kind_str(existing.kind) == key[0] and existing.label is not None:
                    if _sort_label_key(existing.label) > insert_key:
                        insert_idx = idx
                        break
            new_children.insert(insert_idx, node)

    for address, override in sorted(
        ordinal_child_overrides.items(),
        key=lambda item: (_sort_label_key(item[0].path[-1][1]), legal_address_sort_key(item[0])),
    ):
        if address in matched_ordinal_overrides or override is None:
            continue
        if _snapshot_ownership_is_unresolved(address):
            _record_unresolved_snapshot_ownership(
                address,
                issue_sink=issue_sink,
                emit_warnings=emit_warnings,
                record_issue=record_issue,
            )
            continue
        kind_name, label = address.path[-1]
        ordinal = address.ordinal_at(parent_len)
        existing_count = 0
        for child in content.children:
            if (
                child.label is not None
                and _kind_str(child.kind) == kind_name
                and child.label == label
            ):
                existing_count += 1
        next_omitted_sibling = (
            ordinal == existing_count + 1 and not _closed_complete_at(address)
        )
        if not next_omitted_sibling:
            _refuse_unproved_anchor(address)
            continue
        node = apply_overlays(
            override,
            address,
            active,
            label_norm,
            active_prefixes,
            issue_sink=issue_sink,
            emit_warnings=emit_warnings,
            record_issue=record_issue,
            active_child_overrides=active_child_overrides,
        )
        if node is None:
            continue
        insert_key = _sort_label_key(address.path[-1][1])
        insert_idx = len(new_children)
        for idx, existing in enumerate(new_children):
            if _kind_str(existing.kind) == address.path[-1][0] and existing.label is not None:
                if _sort_label_key(existing.label) > insert_key:
                    insert_idx = idx
                    break
        new_children.insert(insert_idx, node)

    if len(new_children) == len(content.children) and all(
        new is old for new, old in zip(new_children, content.children, strict=True)
    ):
        return content
    return IRNode(
        kind=content.kind,
        label=content.label,
        text=content.text,
        attrs=dict(content.attrs),
        children=tuple(new_children),
    )


def overlay_on_container(
    base_children: Sequence[IRNode],
    active: dict[LegalAddress, IRNode | None],
    top_keys: set[LegalAddress],
    parent_path: TreePath,
    active_prefixes: set[TreePath] | None = None,
    seen_keys: set[LegalAddress] | None = None,
    label_norm: Callable[[str], str] | None = None,
    issue_sink: list[TimelineIssue] | None = None,
    emit_warnings: bool = True,
    *,
    record_issue: Callable[..., None],
    active_child_overrides: _ActiveChildOverrides | None = None,
    parent_address: LegalAddress | None = None,
    active_address_prefixes: set[LegalAddress] | None = None,
    active_ordinal_path_prefixes: set[tuple[str | None, TreePath]] | None = None,
) -> tuple[IRNode, ...]:
    """Walk base container children, replacing labeled nodes with timeline versions."""
    if parent_address is None:
        parent_address = LegalAddress(path=parent_path)
    elif parent_address.path != parent_path:
        raise ValueError(
            "overlay_on_container parent_address path must equal parent_path: "
            f"{parent_address.path!r} != {parent_path!r}"
        )
    if active_address_prefixes is None:
        active_address_prefixes = _active_address_prefixes(active)
    if active_ordinal_path_prefixes is None:
        active_ordinal_path_prefixes = _active_ordinal_path_prefixes(active)
    seen: set[LegalAddress] = seen_keys if seen_keys is not None else set()
    children: list[IRNode] = []
    duplicate_raw_counts: dict[tuple[str, str], int] = {}
    child_occurrences: dict[tuple[str, str], int] = {}
    for child in base_children:
        if child.label is None:
            continue
        raw_key = (_kind_str(child.kind), child.label)
        duplicate_raw_counts[raw_key] = (
            duplicate_raw_counts[raw_key] if raw_key in duplicate_raw_counts else 0
        ) + 1

    direct_duplicate_classifications_emitted: set[tuple[str, str]] = set()
    for c in base_children:
        if is_strip_node(c):
            continue

        if c.label is not None:
            norm_label = label_norm(c.label) if label_norm else c.label
            key = (_kind_str(c.kind), norm_label)
            raw_key = (_kind_str(c.kind), c.label)
            child_occurrences[raw_key] = (
                child_occurrences[raw_key] if raw_key in child_occurrences else 0
            ) + 1
            occurrence = child_occurrences[raw_key]
            addr = _child_address(parent_address, key)
            ordinal_addr = _child_address(parent_address, key, ordinal=occurrence)
            raw_ordinal_addr = _child_address(parent_address, raw_key, ordinal=occurrence)
            exact_ordinal_addr: LegalAddress | None = None
            for candidate in (ordinal_addr, raw_ordinal_addr):
                if candidate in active_address_prefixes:
                    exact_ordinal_addr = candidate
                    break
            if exact_ordinal_addr is not None:
                # An ordinal-bearing timeline entry is the typed carrier for
                # this duplicate occurrence.  It must not bypass the family
                # classification merely because the occurrence can be routed
                # precisely: preserving both same-label siblings remains a
                # materialization decision that strict consumers must see.
                # The non-ordinal preservation branch below uses the same
                # classification; keep one emission per direct family.
                if (
                    (duplicate_raw_counts.get(raw_key) or 0) > 1
                    and raw_key not in direct_duplicate_classifications_emitted
                ):
                    direct_duplicate_classifications_emitted.add(raw_key)
                    _record_duplicate_child_family_classification(
                        issue_sink,
                        parent_address=parent_address,
                        children=tuple(
                            child
                            for child in base_children
                            if child.label is not None
                            and (_kind_str(child.kind), child.label) == raw_key
                        ),
                        classification_hint="carried_tail_or_preserved_live_content",
                        emit_warnings=emit_warnings,
                        record_issue=record_issue,
                    )
                seen.add(exact_ordinal_addr)
                if exact_ordinal_addr in active:
                    content = active[exact_ordinal_addr]
                    if content is None:
                        continue
                    if _snapshot_ownership_is_unresolved(exact_ordinal_addr):
                        _record_unresolved_snapshot_ownership(
                            exact_ordinal_addr,
                            issue_sink=issue_sink,
                            emit_warnings=emit_warnings,
                            record_issue=record_issue,
                        )
                        continue
                    if _address_preserves_unstated_tail(exact_ordinal_addr):
                        children.append(
                            _merge_sparse_overlay_over_base(
                                normalize_base_node(c),
                                content,
                                exact_ordinal_addr,
                                active,
                                label_norm,
                                active_prefixes,
                                issue_sink,
                                emit_warnings,
                                record_issue=record_issue,
                                active_child_overrides=active_child_overrides,
                            )
                        )
                    else:
                        _append_emitted(
                            children,
                            apply_overlays(
                                content,
                                exact_ordinal_addr,
                                active,
                                label_norm,
                                active_prefixes,
                                issue_sink=issue_sink,
                                emit_warnings=emit_warnings,
                                record_issue=record_issue,
                                active_child_overrides=active_child_overrides,
                            ),
                        )
                    continue
                normalized = normalize_base_node(c)
                child_active, child_active_prefixes = _filtered_active_for_base_child(
                    normalized,
                    exact_ordinal_addr.path,
                    active,
                    child_address=exact_ordinal_addr,
                    active_child_overrides=active_child_overrides,
                )
                children.append(
                    IRNode(
                        kind=normalized.kind,
                        label=normalized.label,
                        text=normalized.text,
                        attrs=dict(normalized.attrs),
                        children=overlay_on_container(
                            normalized.children,
                            child_active,
                            top_keys,
                            exact_ordinal_addr.path,
                            active_prefixes=child_active_prefixes,
                            seen_keys=seen,
                            label_norm=label_norm,
                            issue_sink=issue_sink,
                            emit_warnings=emit_warnings,
                            record_issue=record_issue,
                            active_child_overrides=active_child_overrides,
                            parent_address=exact_ordinal_addr,
                            active_address_prefixes=active_address_prefixes,
                            active_ordinal_path_prefixes=active_ordinal_path_prefixes,
                        ),
                    )
                )
                continue
            raw_addr = _child_address(parent_address, raw_key)
            preserve_base_structure = False
            if (duplicate_raw_counts.get(raw_key) or 0) > 1:
                preserve_base_structure = True
            elif raw_addr in active and _node_has_duplicate_raw_children(c):
                preserve_base_structure = True
            if preserve_base_structure:
                seen.add(raw_addr)
                if (duplicate_raw_counts.get(raw_key) or 0) > 1 and raw_key not in direct_duplicate_classifications_emitted:
                    direct_duplicate_classifications_emitted.add(raw_key)
                    _record_duplicate_child_family_classification(
                        issue_sink,
                        parent_address=parent_address,
                        children=tuple(
                            child
                            for child in base_children
                            if child.label is not None and (_kind_str(child.kind), child.label) == raw_key
                        ),
                        classification_hint="carried_tail_or_preserved_live_content",
                        emit_warnings=emit_warnings,
                        record_issue=record_issue,
                    )
                if raw_addr in active and active.get(raw_addr) is not None:
                    record_issue(
                        issue_sink,
                        kind="duplicate_base_address_descendant_overlay",
                        message=(
                            "overlay_on_container: preserved duplicate-labeled base content "
                            f"at {raw_addr} and applied overlays against base structure"
                        ),
                        address=raw_addr,
                        emit_warnings=emit_warnings,
                    )
                _record_duplicate_child_classifications(
                    issue_sink,
                    node=c,
                    parent_address=raw_addr,
                    classification_hint="carried_tail_or_preserved_live_content",
                    emit_warnings=emit_warnings,
                    record_issue=record_issue,
                )
                normalized = normalize_base_node(c)
                # A unique container may carry an ordinal descendant below it;
                # keep that descendant in the filtered lane so the recursive
                # overlay can reach the selected duplicate.  Suppress the
                # filter only when this very base child is itself a duplicate
                # ordinal root, where applying one descendant map to every
                # same-label occurrence would leak identity across siblings.
                if (
                    (duplicate_raw_counts.get(raw_key) or 0) > 1
                    and (parent_address.root, raw_addr.path)
                    in active_ordinal_path_prefixes
                ):
                    child_active, child_active_prefixes = {}, set()
                else:
                    child_active, child_active_prefixes = _filtered_active_for_base_child(
                        normalized,
                        raw_addr.path,
                        active,
                        active_child_overrides=active_child_overrides,
                    )
                children.append(
                    IRNode(
                        kind=normalized.kind,
                        label=normalized.label,
                        text=normalized.text,
                        attrs=dict(normalized.attrs),
                        children=overlay_on_container(
                            normalized.children,
                            child_active,
                            top_keys,
                            raw_addr.path,
                            active_prefixes=child_active_prefixes,
                            seen_keys=seen,
                            label_norm=label_norm,
                            issue_sink=issue_sink,
                            emit_warnings=emit_warnings,
                            record_issue=record_issue,
                            active_child_overrides=active_child_overrides,
                            parent_address=raw_addr,
                            active_address_prefixes=active_address_prefixes,
                            active_ordinal_path_prefixes=active_ordinal_path_prefixes,
                        ),
                    )
                )
                continue
            seen.add(addr)
            if addr in active:
                content = active[addr]
                if content is None:
                    continue
                if _snapshot_ownership_is_unresolved(addr):
                    _record_unresolved_snapshot_ownership(
                        addr,
                        issue_sink=issue_sink,
                        emit_warnings=emit_warnings,
                        record_issue=record_issue,
                    )
                    continue
                if _address_preserves_unstated_tail(addr):
                    children.append(
                        _merge_sparse_overlay_over_base(
                            normalize_base_node(c),
                            content,
                            addr,
                            active,
                            label_norm,
                            active_prefixes,
                            issue_sink,
                            emit_warnings,
                            record_issue=record_issue,
                            active_child_overrides=active_child_overrides,
                        )
                    )
                    continue
                _append_emitted(
                    children,
                    apply_overlays(
                        content,
                        addr,
                        active,
                        label_norm,
                        active_prefixes,
                        issue_sink=issue_sink,
                        emit_warnings=emit_warnings,
                        record_issue=record_issue,
                        active_child_overrides=active_child_overrides,
                    ),
                )
            elif active_prefixes is not None and addr.path in active_prefixes:
                normalized = normalize_base_node(c)
                overlaid_children = overlay_on_container(
                    normalized.children,
                    active,
                    top_keys,
                    addr.path,
                    active_prefixes=active_prefixes,
                    label_norm=label_norm,
                    issue_sink=issue_sink,
                    emit_warnings=emit_warnings,
                    record_issue=record_issue,
                    active_child_overrides=active_child_overrides,
                    parent_address=addr,
                    active_address_prefixes=active_address_prefixes,
                    active_ordinal_path_prefixes=active_ordinal_path_prefixes,
                )
                if len(overlaid_children) == len(normalized.children) and all(
                    new is old
                    for new, old in zip(overlaid_children, normalized.children, strict=True)
                ):
                    children.append(normalized)
                else:
                    children.append(
                        IRNode(
                            kind=normalized.kind,
                            label=normalized.label,
                            text=normalized.text,
                            attrs=dict(normalized.attrs),
                            children=overlaid_children,
                        )
                    )
            else:
                children.append(normalize_base_node(c))
        elif c.label is None and c.kind != IRNodeKind.HCONTAINER and c.children:
            transparent_active = _active_for_transparent_carrier(
                c,
                parent_address,
                active,
                active_child_overrides=active_child_overrides,
            )
            if transparent_active:
                inner = overlay_on_container(
                    c.children,
                    transparent_active,
                    top_keys,
                    parent_path,
                    active_prefixes=_active_path_prefixes(transparent_active),
                    seen_keys=seen,
                    label_norm=label_norm,
                    issue_sink=issue_sink,
                    emit_warnings=emit_warnings,
                    record_issue=record_issue,
                    active_child_overrides=_build_active_child_overrides(
                        transparent_active
                    ),
                    parent_address=parent_address,
                    active_address_prefixes=active_address_prefixes,
                    active_ordinal_path_prefixes=active_ordinal_path_prefixes,
                )
                children.append(
                    IRNode(
                        kind=c.kind,
                        label=c.label,
                        text=c.text,
                        attrs=dict(c.attrs),
                        children=inner,
                    )
                )
            else:
                children.append(normalize_base_node(c))
        elif c.kind == IRNodeKind.HCONTAINER and c.children:
            has_labeled = any(gc.label is not None for gc in c.children)
            if has_labeled:
                inner = overlay_on_container(
                    c.children,
                    active,
                    top_keys,
                    parent_path,
                    active_prefixes=active_prefixes,
                    seen_keys=seen,
                    label_norm=label_norm,
                    issue_sink=issue_sink,
                    emit_warnings=emit_warnings,
                    record_issue=record_issue,
                    active_child_overrides=active_child_overrides,
                    parent_address=parent_address,
                    active_address_prefixes=active_address_prefixes,
                    active_ordinal_path_prefixes=active_ordinal_path_prefixes,
                )
                children.extend(inner)
            else:
                children.append(normalize_base_node(c))
        else:
            children.append(normalize_base_node(c))

    if active_child_overrides is None:
        direct_child_items = [
            (addr.path[-1], addr)
            for addr in active
            if len(addr.path) == len(parent_path) + 1 and addr.parent() == parent_address
        ]
    else:
        direct_child_items = [
            (addr.path[-1], addr)
            for addr in (
                active_child_overrides.by_parent[parent_address]
                if parent_address in active_child_overrides.by_parent
                else {}
            )
        ]
    for _key, addr in sorted(
        direct_child_items,
        key=lambda item: (_sort_label_key(item[0][1]), legal_address_sort_key(item[1])),
    ):
        if addr in seen:
            continue
        content = active.get(addr)
        if content is None:
            continue
        seen.add(addr)
        if _snapshot_ownership_is_unresolved(addr):
            _record_unresolved_snapshot_ownership(
                addr,
                issue_sink=issue_sink,
                emit_warnings=emit_warnings,
                record_issue=record_issue,
            )
            continue
        node = apply_overlays(
            content,
            addr,
            active,
            label_norm,
            active_prefixes=active_prefixes,
            issue_sink=issue_sink,
            emit_warnings=emit_warnings,
            record_issue=record_issue,
            active_child_overrides=active_child_overrides,
        )
        if node is None:
            continue
        insert_key = _sort_label_key(addr.path[-1][1])
        insert_idx = len(children)
        for idx, existing in enumerate(children):
            if existing.kind == addr.path[-1][0] and existing.label is not None:
                if _sort_label_key(existing.label) > insert_key:
                    insert_idx = idx
                    break
        children.insert(insert_idx, node)

    return tuple(children)


def _close_reconstructed_body(source: IRNode, children: Sequence[IRNode]) -> IRNode:
    """Admit the BODY fields the legal profile owns, or reject at closure.

    A child list that does not change returns the source node, so a no-op
    reconstruction keeps those fields. An attribute outside the profile is
    not copied and is not dropped: closure rejects it.
    """
    if type(source) is not IRNode or source.kind is not IRNodeKind.BODY:
        raise ValueError("BODY reconstruction closure rejected an unsupported field: kind")
    profile = spec_for(IRNodeKind.BODY)
    if profile is None:
        raise ValueError("BODY reconstruction closure rejected an unsupported field: kind")
    if source.text and not profile.text_allowed:
        raise ValueError("BODY reconstruction closure rejected an unsupported field: text")
    unknown = tuple(
        sorted(str(key) for key in source.attrs if str(key) not in profile.known_attrs())
    )
    if unknown:
        raise ValueError(
            "BODY reconstruction closure rejected an unsupported field: " + ", ".join(unknown)
        )
    child_tuple = tuple(children)
    if child_tuple == source.children:
        return source
    return IRNode(
        kind=source.kind,
        label=source.label,
        text=source.text,
        attrs={key: source.attrs[key] for key in source.attrs},
        children=child_tuple,
    )


def materialize_body(
    active: dict[LegalAddress, IRNode | None],
    active_versions: dict[LegalAddress, ProvisionVersion],
    base: IRStatute | None,
    *,
    label_norm: Callable[[str], str] | None = None,
    issue_sink: list[TimelineIssue] | None = None,
    emit_warnings: bool = True,
    record_issue: Callable[..., None],
    snapshot_ownership: Mapping[LegalAddress, TimelineSnapshotOwnership] | None = None,
    migration_arrivals: frozenset[LegalAddress] = frozenset(),
    synthesized_addresses: set[LegalAddress] | None = None,
) -> IRNode:
    """Build body from timeline entries, preserving unlabeled base content."""
    if snapshot_ownership is None:
        snapshot_ownership = selected_timeline_snapshot_ownership(active_versions)
    ownership_token = _SNAPSHOT_OWNERSHIP.set(snapshot_ownership)
    arrival_token = _MIGRATION_ARRIVALS.set(migration_arrivals)
    try:
        return _materialize_body_with_ownership(
            active,
            active_versions,
            base,
            label_norm=label_norm,
            issue_sink=issue_sink,
            emit_warnings=emit_warnings,
            record_issue=record_issue,
            synthesized_addresses=synthesized_addresses,
        )
    finally:
        _MIGRATION_ARRIVALS.reset(arrival_token)
        _SNAPSHOT_OWNERSHIP.reset(ownership_token)


def _materialize_body_with_ownership(
    active: dict[LegalAddress, IRNode | None],
    active_versions: dict[LegalAddress, ProvisionVersion],
    base: IRStatute | None,
    *,
    label_norm: Callable[[str], str] | None = None,
    issue_sink: list[TimelineIssue] | None = None,
    emit_warnings: bool = True,
    record_issue: Callable[..., None],
    synthesized_addresses: set[LegalAddress] | None,
) -> IRNode:
    active, active_versions = _suppress_descendants_under_ancestor_tombstone(
        active,
        active_versions,
    )
    top_keys: set[LegalAddress] = {addr for addr in active if len(addr.path) == 1}
    for addr in list(active):
        if active.get(addr) is None:
            continue
        for depth in range(1, len(addr.path)):
            parent = legal_address_prefix(addr, depth)
            if parent in active and active[parent] is not None:
                continue
            kind, label = addr.path[depth - 1]
            if kind in {"section", "subsection", "paragraph", "item"}:
                continue
            parent_version = active_versions.get(parent)
            descendant_version = active_versions.get(addr)
            if (
                parent in active
                and active[parent] is None
                and parent_version is not None
                and descendant_version is not None
                and (descendant_version.effective, descendant_version.enacted)
                <= (parent_version.effective, parent_version.enacted)
            ):
                continue
            # Skip synthesis when a higher active ancestor snapshot already
            # carries this container's full content. A part-level snapshot
            # produced by a structural transform (e.g. a chapter-restructure
            # amendment that re-emits the whole part) holds the intermediate
            # chapter and all its sections; the chapter timeline entry is then
            # superseded as redundant. Synthesizing an EMPTY chapter container
            # here would shadow that snapshot's content and drop every section
            # that lacks its own surviving section-level override. Let the
            # ancestor's overlay materialize the full container instead.
            if _ancestor_snapshot_carries_path(parent, depth, active):
                continue
            active[parent] = IRNode(
                kind=IRNodeKind(kind),
                label=label,
                attrs={"lawvm_synthesized_container": "active_descendant"},
                children=(IRNode(kind=IRNodeKind.NUM, text=label),),
            )
            if synthesized_addresses is not None:
                synthesized_addresses.add(parent)
            if depth == 1:
                top_keys.add(parent)

    active, active_versions = _suppress_stale_descendant_overlays(active, active_versions)
    active_child_overrides = _build_active_child_overrides(active)

    if base is None:
        top_level = sorted(
            top_keys,
            key=lambda a: (_sort_label_key(a.path[0][1]), legal_address_sort_key(a)),
        )
        children: list[IRNode] = []
        for addr in top_level:
            content = active[addr]
            if content is None:
                continue
            if _snapshot_ownership_is_unresolved(addr):
                _record_unresolved_snapshot_ownership(
                    addr,
                    issue_sink=issue_sink,
                    emit_warnings=emit_warnings,
                    record_issue=record_issue,
                )
                continue
            _append_emitted(
                children,
                apply_overlays(
                    content,
                    addr,
                    active,
                    label_norm,
                    active_prefixes=None,
                    issue_sink=issue_sink,
                    emit_warnings=emit_warnings,
                    record_issue=record_issue,
                    active_child_overrides=active_child_overrides,
                )
            )
        return IRNode(kind=IRNodeKind.BODY, label=None, text="", children=tuple(children))

    active_prefixes: set[TreePath] = set()
    active_address_prefixes = _active_address_prefixes(active)
    active_ordinal_path_prefixes = _active_ordinal_path_prefixes(active)
    for addr in active:
        for depth in range(1, len(addr.path)):
            active_prefixes.add(addr.path[:depth])

    children = overlay_on_container(
        base.body.children,
        active,
        top_keys,
        (),
        active_prefixes=active_prefixes,
        label_norm=label_norm,
        issue_sink=issue_sink,
        emit_warnings=emit_warnings,
        record_issue=record_issue,
        active_child_overrides=active_child_overrides,
        parent_address=LegalAddress(path=()),
        active_address_prefixes=active_address_prefixes,
        active_ordinal_path_prefixes=active_ordinal_path_prefixes,
    )
    return _close_reconstructed_body(base.body, children)


def materialize_root_nodes(
    base_nodes: Sequence[IRNode],
    active: dict[LegalAddress, IRNode | None],
    *,
    root: str | None = None,
    label_norm: Callable[[str], str] | None = None,
    issue_sink: list[TimelineIssue] | None = None,
    emit_warnings: bool = True,
    record_issue: Callable[..., None],
    snapshot_ownership: Mapping[LegalAddress, TimelineSnapshotOwnership] | None = None,
    migration_arrivals: frozenset[LegalAddress] = frozenset(),
) -> tuple[IRNode, ...]:
    """Materialize one rooted top-level IRNode list with timeline overlays applied."""
    if snapshot_ownership is not None:
        ownership_token = _SNAPSHOT_OWNERSHIP.set(snapshot_ownership)
        arrival_token = _MIGRATION_ARRIVALS.set(migration_arrivals)
        try:
            return _materialize_root_nodes_with_ownership(
                base_nodes,
                active,
                root=root,
                label_norm=label_norm,
                issue_sink=issue_sink,
                emit_warnings=emit_warnings,
                record_issue=record_issue,
            )
        finally:
            _MIGRATION_ARRIVALS.reset(arrival_token)
            _SNAPSHOT_OWNERSHIP.reset(ownership_token)
    return _materialize_root_nodes_with_ownership(
        base_nodes,
        active,
        root=root,
        label_norm=label_norm,
        issue_sink=issue_sink,
        emit_warnings=emit_warnings,
        record_issue=record_issue,
    )


def _materialize_root_nodes_with_ownership(
    base_nodes: Sequence[IRNode],
    active: dict[LegalAddress, IRNode | None],
    *,
    root: str | None = None,
    label_norm: Callable[[str], str] | None = None,
    issue_sink: list[TimelineIssue] | None = None,
    emit_warnings: bool = True,
    record_issue: Callable[..., None],
) -> tuple[IRNode, ...]:
    if root is not None and base_nodes:
        # Legacy timeline seeds predate explicit compartment roots and therefore
        # carry schedule/appendix addresses with ``root=None``.  This helper is
        # called only after the caller has selected the supplement lane from
        # the base roots, so promote those legacy keys into that proven lane
        # before the overlay walk.  Explicitly rooted keys win a duplicate
        # legacy spelling; both spellings name the same selected supplement.
        supplement_kinds = {str(node.kind) for node in base_nodes}
        rooted_active: dict[LegalAddress, IRNode | None] = {
            address: content
            for address, content in active.items()
            if not (
                address.root is None
                and address.path
                and address.path[0][0] in supplement_kinds
            )
        }
        for address, content in active.items():
            if (
                address.root is not None
                or not address.path
                or address.path[0][0] not in supplement_kinds
            ):
                continue
            rooted_address = LegalAddress(
                path=address.path,
                special=address.special,
                ordinals=address.ordinals,
                root=root,
            )
            rooted_active.setdefault(rooted_address, content)
        active = rooted_active
    top_keys: set[LegalAddress] = {addr for addr in active if len(addr.path) == 1}
    active_child_overrides = _build_active_child_overrides(active)
    if not base_nodes:
        materialized: list[IRNode] = []
        for addr in sorted(
            top_keys,
            key=lambda a: (_sort_label_key(a.path[0][1]), legal_address_sort_key(a)),
        ):
            content = active.get(addr)
            if content is None:
                continue
            _append_emitted(
                materialized,
                apply_overlays(
                    content,
                    addr,
                    active,
                    label_norm,
                    active_prefixes=None,
                    issue_sink=issue_sink,
                    emit_warnings=emit_warnings,
                    record_issue=record_issue,
                    active_child_overrides=active_child_overrides,
                )
            )
        return tuple(materialized)

    active_prefixes: set[TreePath] = set()
    active_address_prefixes = _active_address_prefixes(active)
    active_ordinal_path_prefixes = _active_ordinal_path_prefixes(active)
    for addr in active:
        for depth in range(1, len(addr.path)):
            active_prefixes.add(addr.path[:depth])

    return overlay_on_container(
        base_nodes,
        active,
        top_keys,
        (),
        active_prefixes=active_prefixes,
        label_norm=label_norm,
        issue_sink=issue_sink,
        emit_warnings=emit_warnings,
        record_issue=record_issue,
        active_child_overrides=active_child_overrides,
        parent_address=LegalAddress(path=(), root=root),
        active_address_prefixes=active_address_prefixes,
        active_ordinal_path_prefixes=active_ordinal_path_prefixes,
    )


def top_level_supplement_active(
    active: dict[LegalAddress, IRNode | None],
    *,
    base: IRStatute | None,
    body_top_level_kinds: frozenset[str],
) -> dict[LegalAddress, IRNode | None]:
    """Return the active top-level roots that belong in statute supplements.

    Kinds already present on ``base.supplements`` are admitted. They are not a
    whitelist: an explicit non-body supplement kind stays when the base carries
    a different kind.
    """
    supplement_root_kinds = {str(node.kind) for node in (base.supplements if base else ())}
    for addr in active:
        if not addr.path:
            continue
        kind = addr.path[0][0]
        if kind not in body_top_level_kinds:
            supplement_root_kinds.add(kind)
    return {
        addr: content
        for addr, content in active.items()
        if addr.path and addr.path[0][0] in supplement_root_kinds
    }


def project_materialization_selection_states(
    selection_states: Sequence[MaterializationSelectionState],
    migration_events: tuple[MigrationEvent, ...],
    *,
    as_of: str,
    source_suppression_events: tuple[MigrationEvent, ...] = (),
    timeline_issue_sink: list[TimelineIssue] | None = None,
    prewaves: Sequence[MigrationPrewaveOccupancy] = (),
    query_ownership: Mapping[LegalAddress, TimelineSnapshotOwnership] | None = None,
) -> MaterializationSelectionProjection:
    """Project materialization selections onto the address visible at ``as_of``."""
    if not migration_events:
        active: dict[LegalAddress, IRNode | None] = {}
        active_versions: dict[LegalAddress, ProvisionVersion] = {}
        ambiguous_addresses: list[LegalAddress] = []
        for state in selection_states:
            if state.materialization_status in {
                "ambiguous_missing_scope",
                "ambiguous_equal_rank",
            }:
                active[state.address] = None
                ambiguous_addresses.append(state.address)
                continue
            if state.materialization_status == "inactive":
                active[state.address] = None
                continue
            if state.version is None:
                continue
            active[state.address] = clean_timeline_content(state.version.content)
            active_versions[state.address] = state.version
        for event in source_suppression_events:
            if (
                event.from_address != event.to_address
                and (not event.effective or event.effective <= as_of)
                and event.from_address not in active_versions
            ):
                active[event.from_address] = None
        return MaterializationSelectionProjection(
            active=active,
            active_versions=active_versions,
            ambiguous_addresses=tuple(
                sorted(ambiguous_addresses, key=legal_address_sort_key)
            ),
        )

    @dataclass(match_args=False)
    class _ProjectedBucket:
        ambiguous: bool = False
        inactive: bool = False
        selected_version: ProvisionVersion | None = None
        selected_is_native: bool = False

    projected: dict[LegalAddress, _ProjectedBucket] = {}
    ambiguous_lineage_addresses: set[LegalAddress] = set()
    suppressed_source_addresses: set[LegalAddress] = set()
    arrivals: list[_MigrationArrival] = []
    for state in sorted(
        selection_states,
        key=lambda item: legal_address_sort_key(item.address),
    ):
        try:
            segments = lineage_segments(
                state.address,
                migration_events,
                as_of_date=as_of,
                address_prefix_matches=_address_prefix_matches,
            )
        except (LineageBranchAmbiguityError, LineageCycleError) as exc:
            # The strict lineage query must continue to reject a branch, but
            # PIT materialization has a typed ambiguity waist: withholding the
            # source address is safer than aborting the whole statute or letting
            # Python's event order select one successor.  Keep the diagnostic
            # attached to the materialization issue sink when one is supplied.
            if state.address not in ambiguous_lineage_addresses:
                ambiguous_lineage_addresses.add(state.address)
                if timeline_issue_sink is not None:
                    timeline_issue_sink.append(
                        TimelineIssue(
                            kind="ambiguous_migration_branch",
                            message=str(exc),
                            address=state.address,
                        )
                    )
            continue
        migrated_address = segments[-1].to_address
        if migrated_address != state.address:
            suppressed_source_addresses.add(state.address)
        bucket = projected.setdefault(migrated_address, _ProjectedBucket())
        if state.materialization_status in {
            "ambiguous_missing_scope",
            "ambiguous_equal_rank",
        }:
            bucket.ambiguous = True
            bucket.inactive = False
            bucket.selected_version = None
            bucket.selected_is_native = False
            continue
        if state.materialization_status == "inactive":
            if not bucket.ambiguous and bucket.selected_version is None:
                bucket.inactive = True
            continue
        if state.version is None:
            continue
        version = state.version
        if prewaves and version.content is not None:
            arrivals.append(_MigrationArrival.from_route(state.address, segments))
        is_native = migrated_address == state.address
        if not is_native:
            version = _retarget_version_content(version, migrated_address)
        if bucket.ambiguous:
            continue
        current_version = bucket.selected_version
        if current_version is None:
            bucket.selected_version = version
            bucket.selected_is_native = is_native
            bucket.inactive = False
            continue
        current_rank = (
            current_version.effective,
            current_version.enacted,
            1 if bucket.selected_is_native else 0,
        )
        incoming_rank = (
            version.effective,
            version.enacted,
            1 if is_native else 0,
        )
        current_source_statute = version_source_grouping_key(current_version)
        incoming_source_statute = version_source_grouping_key(version)
        source_leaf_changed = (
            bool(state.address.path)
            and bool(migrated_address.path)
            and state.address.path[-1] != migrated_address.path[-1]
        )
        if (
            bucket.selected_is_native
            and not is_native
            and incoming_rank > current_rank
            and current_version.content is not None
            and version.content is not None
            and source_leaf_changed
            and current_source_statute
            and incoming_source_statute
            and current_source_statute != incoming_source_statute
        ):
            bucket.ambiguous = True
            bucket.inactive = False
            bucket.selected_version = None
            bucket.selected_is_native = False
            continue
        if incoming_rank > current_rank:
            bucket.selected_version = version
            bucket.selected_is_native = is_native
            bucket.inactive = False
            continue
        if (
            incoming_rank == current_rank
            and current_version != version
            and current_source_statute != incoming_source_statute
        ):
            bucket.ambiguous = True
            bucket.inactive = False
            bucket.selected_version = None
            bucket.selected_is_native = False

    active = {}
    active_versions = {}
    ambiguous_addresses: list[LegalAddress] = []
    admitted: dict[LegalAddress, LegalAddress] = {}
    admitted_content: dict[LegalAddress, IRNode] = {}
    blocked: set[LegalAddress] = set()
    uncovered_sources: set[LegalAddress] = set()
    superseded: dict[LegalAddress, str] = {}
    transported_vacancies: set[LegalAddress] = set()
    placement_issues: list[TimelineIssue] = []
    for cut in prewaves:
        placement = _check_migration_arrivals(
            arrivals, cut, selection_states, migration_events=migration_events,
            as_of=as_of, query_ownership=query_ownership or {},
            issues=placement_issues if timeline_issue_sink is not None else None,
        )
        admitted.update(placement.arrivals)
        if cut.visible is not None:
            admitted_content.update({dest: cut.visible[origin] for dest, origin in placement.arrivals.items()})
        blocked.update(placement.blocked)
        uncovered_sources.update(placement.uncovered_sources)
        superseded.update(placement.superseded)
        transported_vacancies.update(placement.transported_vacancies)
    # A single-dated admission cannot supply a continuation through a later
    # overlapping move. Retain the affected branch's refusal alongside the
    # independently witnessed arrivals.
    for address in blocked:
        admitted.pop(address, None)
        superseded.pop(address, None)
    if timeline_issue_sink is not None:
        timeline_issue_sink.extend(dict.fromkeys(placement_issues))
    selected = (
        {state.address: state.version for state in selection_states if state.version is not None}
        if admitted or superseded else {}
    )
    for address, bucket in sorted(
        projected.items(),
        key=lambda item: legal_address_sort_key(item[0]),
    ):
        if address in superseded:
            native = selected.get(address)
            if native is not None and native.effective >= superseded[address]:
                active[address] = clean_timeline_content(native.content)
                active_versions[address] = native
            continue
        if address in blocked:
            bucket.ambiguous = True
        proved = selected.get(admitted.get(address, address)) if address in admitted else None
        if proved is not None:
            # The proved arrival can coexist with a raw, stale destination
            # row already hidden by a complete pre-wave snapshot.
            bucket.selected_version = _retarget_version_content(proved, address)
            bucket.ambiguous = False
        if bucket.ambiguous:
            active[address] = None
            ambiguous_addresses.append(address)
            continue
        if bucket.selected_version is not None:
            visible_origin = admitted_content.get(address)
            content = bucket.selected_version.content
            if visible_origin is not None and proved is not None and visible_origin != proved.content:
                # The selected root is a carrier. Earlier descendant
                # overrides are part of its visible pre-wave payload.
                content = _retarget_root_node(visible_origin, address)
            active[address] = clean_timeline_content(content)
            active_versions[address] = bucket.selected_version
            continue
        if bucket.inactive:
            active[address] = None
    for address in sorted(
        ambiguous_lineage_addresses | blocked | uncovered_sources,
        key=legal_address_sort_key,
    ):
        active[address] = None
        active_versions.pop(address, None)
        if address not in ambiguous_addresses:
            ambiguous_addresses.append(address)
    for address in sorted(transported_vacancies - admitted.keys(), key=legal_address_sort_key):
        active[address] = None
        active_versions.pop(address, None)
    # ``rekeyed_only`` lineage plans have already projected the selected
    # timeline rows onto their destination addresses, so they deliberately do
    # not pass their events as ``migration_events`` (which would re-key the
    # rows a second time).  The source address can nevertheless still be
    # present in the immutable base tree when the rekeyed timeline has no
    # source-side tombstone.  Carry those events on a separate, evidence-only
    # axis so the base source node is explicitly suppressed without redoing
    # address projection.
    for event in (*migration_events, *source_suppression_events):
        if as_of and event.effective and event.effective > as_of:
            continue
        if event.from_address != event.to_address and event.from_address not in active_versions:
            suppressed_source_addresses.add(event.from_address)
    for address in sorted(suppressed_source_addresses, key=legal_address_sort_key):
        if address not in active_versions:
            active[address] = None
    return MaterializationSelectionProjection(
        active=active,
        active_versions=active_versions,
        ambiguous_addresses=tuple(ambiguous_addresses),
        migration_arrivals=frozenset(admitted),
    )


def admit_replay_bound_absences(
    active: dict[LegalAddress, IRNode | None],
    active_versions: dict[LegalAddress, ProvisionVersion],
    *,
    as_of: str = "",
    migration_events: Sequence[MigrationEvent] = (),
    admission_context: TimelineAbsenceAdmissionContext | None = None,
    timeline_issue_sink: list[TimelineIssue] | None = None,
    _project_operation: Callable[[LegalOperation], dict[str, JsonValue]] = (
        closed_legal_operation_projection
    ),
    _version_state_root: Callable[[ProvisionVersion], str] = (
        timeline_version_state_root
    ),
) -> None:
    """Admit only exact typed REPEAL or proved RENUMBER/move vacancies.

    ``materialize_body`` treats ``active[address] is None`` as a deletion of
    base/prior content.  That is legal authority, not a presentation choice,
    so a selected absence must carry the immutable operation-origin binding
    stamped by ``compile_timelines``.  Missing, empty, unbound, or retargeted
    origins are withheld from the active overlay and reported as blocking
    timeline issues; the prior/base node then remains visible while the
    materialization is degraded.  A RENUMBER origin may vacate its source only
    when a unique matching ``renumber`` or ``move`` migration event proves the
    endpoints, date, and source statute.
    """

    for address, version in tuple(active_versions.items()):
        if address not in active or active[address] is not None:
            continue
        # This bounded seam authorizes only the silent ``content=None`` write.
        # Non-None ``lawvm_repeal_placeholder`` nodes have parent/payload/editorial
        # ownership semantics and remain outside this admission seam.
        if version.content is not None:
            continue
        # A committed-contribution origin is a different, non-executable
        # species: it identifies a checked transition, never an accepted
        # operation occurrence, so it can never authorize an operation
        # absence.  Narrowing it away here routes it into the refusal below
        # rather than reading any operation field off it.
        origin = operation_write_origin_or_none(version.replay_origin)
        source_statute = version_source_grouping_key(version)
        issue_kind: TimelineIssueKind | None = None
        issue_message: str | None = None

        def _issue(kind: TimelineIssueKind, message: str) -> None:
            nonlocal issue_kind, issue_message
            issue_kind = kind
            issue_message = message

        if origin is None or not origin.op_id:
            _issue(
                "selected_absence_missing_replay_origin",
                "materialize_pit_ex: withheld selected absence because the version "
                f"at {address} carries no exact operation write-origin with a "
                "non-empty op_id; preserve the prior/base node and stamp the "
                "compile-timelines write binding",
            )
        elif admission_context is None:
            _issue(
                "selected_absence_operation_context_missing",
                "materialize_pit_ex: withheld selected absence because no complete "
                "accepted-operation context was supplied to check the sealed "
                f"write occurrence at {address}",
            )
        else:
            candidate_operations = tuple(
                operation
                for operation in admission_context.operations
                if (
                    operation.op_id == origin.op_id
                    and operation.action is origin.action
                    and (
                        operation.target == origin.original_target
                        or (
                            operation.range_migration is not None
                            and any(
                                step.source == origin.original_target
                                for step in operation.range_migration.steps
                            )
                        )
                    )
                    and (
                        operation.destination == origin.declared_destination
                        or (
                            operation.range_migration is not None
                            and any(
                                step.source == origin.original_target
                                and step.destination == origin.declared_destination
                                for step in operation.range_migration.steps
                            )
                        )
                    )
                )
            )
            if origin._seal is not None:
                sealed_operation = origin._seal.operation
            elif len(candidate_operations) == 1:
                (sealed_operation,) = candidate_operations
            else:
                sealed_operation = None
            if sealed_operation is None:
                _issue(
                    "selected_absence_unchecked_replay_origin",
                    "materialize_pit_ex: withheld selected absence because the "
                    f"caller-supplied write origin at {address} does not identify "
                    "exactly one accepted operation occurrence",
                )
            if origin.compile_context_root() and (
                origin.compile_context_root() != admission_context.compile_context_root
            ):
                _issue(
                    "selected_absence_compile_context_mismatch",
                    "materialize_pit_ex: withheld selected absence because its sealed "
                    f"write origin at {address} belongs to a different compile "
                    "invocation than the supplied admission context",
                )
            if origin.accepted_operation_root() and (
                origin.accepted_operation_root()
                != admission_context.accepted_operation_root
            ):
                _issue(
                    "selected_absence_compile_context_mismatch",
                    "materialize_pit_ex: withheld selected absence because its sealed "
                    f"write origin at {address} belongs to a different accepted "
                    "operation population than the supplied admission context",
                )
            matching_bindings = tuple(
                binding
                for binding in admission_context.write_bindings
                if (
                    binding.address == address
                    and binding.op_id == origin.op_id
                    and binding.action is origin.action
                    and binding.original_target == origin.original_target
                    and binding.landed_target == origin.landed_target
                    and binding.declared_destination == origin.declared_destination
                    and binding.effective == version.effective
                    and binding.operation_sequence == version.operation_sequence
                    and binding.source_statute == source_statute
                    and binding.version_state_root
                    == _version_state_root(version)
                    and (
                        not origin.compile_context_root()
                        or binding.compile_context_root == origin.compile_context_root()
                    )
                    and (
                        not origin.accepted_operation_root()
                        or binding.accepted_operation_root
                        == origin.accepted_operation_root()
                    )
                    and binding.accepted_operation_root
                    == admission_context.accepted_operation_root
                )
            )
            if issue_kind is None and len(matching_bindings) != 1:
                _issue(
                    (
                        "selected_absence_unchecked_replay_origin"
                        if origin._seal is None
                        else "selected_absence_write_binding_mismatch"
                    ),
                    "materialize_pit_ex: withheld selected absence because the exact "
                    f"compile-owned write binding at {address} matched "
                    f"{len(matching_bindings)} rows; require exactly one emitted "
                    "timeline occurrence",
                )
            core_sealed_operation = (
                None
                if sealed_operation is None
                else build_legal_operation_without_scope_confidence(sealed_operation)
            )
            matching_operations = tuple(
                operation
                for operation in admission_context.operations
                if (
                    core_sealed_operation is not None
                    and
                    _project_operation(
                        build_legal_operation_without_scope_confidence(operation)
                    )
                    == _project_operation(core_sealed_operation)
                )
            )
            if issue_kind is None and len(matching_operations) != 1:
                _issue(
                    "selected_absence_operation_occurrence_mismatch",
                    "materialize_pit_ex: withheld selected absence because the sealed "
                    f"write origin at {address} matched {len(matching_operations)} "
                    "accepted operation occurrences; require exactly one intrinsic "
                    "op_id/target/action/payload/source match",
                )
            elif issue_kind is None and (
                sealed_operation is None
                or
                version.source is None
                or not version.source.statute_id
                or sealed_operation.source is None
                or not sealed_operation.source.statute_id
                or sealed_operation.source.statute_id != version.source.statute_id
            ):
                _issue(
                    "selected_absence_missing_source_witness",
                    "materialize_pit_ex: withheld selected absence because its sealed "
                    f"write origin at {address} has no exact source-statute witness "
                    "bound to the selected version",
                )
            elif issue_kind is None and (
                sealed_operation is None
                or
                version.operation_sequence != sealed_operation.sequence
                or not origin.resolved_effective
                or version.effective != origin.resolved_effective
            ):
                _issue(
                    "selected_absence_operation_occurrence_mismatch",
                    "materialize_pit_ex: withheld selected absence because the sealed "
                    f"write occurrence at {address} disagrees with the resolved "
                    "timeline effective date or operation consistency fields",
                )

        migration_matches = tuple(
            event
            for event in migration_events
            if (
                origin is not None
                and origin.action is StructuralAction.RENUMBER
                and event.kind in {"renumber", "move"}
                and event.event_id
                and event.effective
                and event.effective == origin.resolved_effective
                and event.from_address == origin.original_target
                and origin.declared_destination is not None
                and event.to_address == origin.declared_destination
                and event.source_statute
                and event.source_statute == source_statute
                and (not as_of or event.effective <= as_of)
            )
        )
        migration_vacates_source = len(migration_matches) == 1 and (
            origin is not None
            and origin.landed_target == address
        )
        if (
            issue_kind is None
            and origin is not None
            and origin.action is StructuralAction.RENUMBER
            and migration_vacates_source
        ):
            # A typed RENUMBER write plus an exact migration event owns this
            # source vacancy.  Keep the explicit suppression overlay, but
            # remove the version from repeal-tombstone projection; RENUMBER is
            # not a repeal.  Neither an unbound vacancy nor action-only origin
            # is sufficient lineage authority.
            active_versions.pop(address, None)
            continue
        if issue_kind is None and origin is not None:
            if origin.action is StructuralAction.RENUMBER:
                issue_kind = "selected_absence_migration_evidence_missing"
                issue_message = (
                    "materialize_pit_ex: withheld selected RENUMBER absence because "
                    f"no unique exact renumber or move MigrationEvent proves the "
                    f"source vacancy at {address}; require matching endpoints, "
                    "effective date, source statute, and declared destination"
                )
            elif origin.action is not StructuralAction.REPEAL:
                issue_kind = "selected_absence_non_repeal_origin"
                issue_message = (
                    "materialize_pit_ex: withheld selected absence because its exact "
                    f"write origin action is {origin.action.value!r}, not 'repeal'; "
                    "a non-REPEAL write may not suppress prior/base legal state"
                )
            elif origin.landed_target != address:
                issue_kind = "selected_absence_replay_origin_target_mismatch"
                issue_message = (
                    "materialize_pit_ex: withheld selected absence because its exact "
                    f"REPEAL origin landed at {origin.landed_target}, not {address}; "
                    "retarget the typed origin before materialization"
                )
        if issue_kind is None:
            continue
        active.pop(address, None)
        active_versions.pop(address, None)
        if timeline_issue_sink is not None:
            timeline_issue_sink.append(
                TimelineIssue(
                    kind=issue_kind,
                    message=issue_message or "selected absence admission failed",
                    address=address,
                    source_statute=source_statute,
                )
            )


def collect_tombstones(
    active: Mapping[LegalAddress, IRNode | None],
    active_versions: Mapping[LegalAddress, ProvisionVersion],
) -> tuple[TombstoneRecord, ...]:
    """Return a typed tombstone per sourced-repeal address selected at materialization.

    A checked tombstone is an address whose selected version at PIT
    ``as_of`` carries ``content=None`` and an exact, non-empty typed REPEAL
    write origin.  The pre-materialization
    admission gate has already used that origin to authorize absence; this
    function only projects the checked disposition.
    Non-None ``lawvm_repeal_placeholder`` nodes are a separate ownership
    seam; this compatibility projection helper may still surface one when an older
    caller explicitly supplies ``active[address] is None``, but this bounded
    gate does not authorize it.
    This bounded gate only authorizes the ``content=None`` representation.
    Placeholder ownership remains a separate seam; this carrier surfaces an
    already-selected sourced absence so a projection can render it inline at
    its target position (AGENTS.md §0 — over-repeal visibility).

    Distinguished from inactive/ambiguous addresses: those have no selected
    version in ``active_versions`` and therefore no underlying repeal op to
    surface (``active[addr] is None`` because no version was selected, not
    because a repeal was selected). A tombstone always traces to a
    sourced ProvisionVersion whose ``content`` is ``None``.
    """
    tombstones: list[TombstoneRecord] = []
    for address, version in active_versions.items():
        if active.get(address) is not None:
            continue  # not a tombstone — selected version carries content
        if (
            version.content is not None
            and not content_is_repeal_placeholder(version.content)
        ):
            continue  # selected version has substantive content despite active being None
        # Only an operation origin can witness a REPEAL tombstone; a committed
        # contribution is a different species and never projects one.
        origin = operation_write_origin_or_none(version.replay_origin)
        if version.content is None and (
            origin is None
            or not origin.op_id
            or origin.action is not StructuralAction.REPEAL
            or origin.landed_target != address
        ):
            continue  # unbound/non-REPEAL absence is not a tombstone
        source = version.source
        if source is None or not source.statute_id:
            continue  # exact origin still needs a source witness for projection
        if not address.path:
            continue
        kind, label = address.path[-1]
        tombstones.append(
            TombstoneRecord(
                address=address,
                kind=kind,
                label=label,
                source_statute=source.statute_id,
                effective=source.effective or version.effective,
                enacted=source.enacted or version.enacted,
                variant_kind=version.variant_kind,
                op_id=origin.op_id if origin is not None else "",
            )
        )
    return tuple(sorted(tombstones, key=lambda tomb: legal_address_sort_key(tomb.address)))
