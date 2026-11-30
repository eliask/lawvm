"""Lineage and lightweight query helpers for timeline consumers."""

from dataclasses import dataclass, replace as dc_replace
from typing import Literal, Protocol
from collections.abc import Callable, Iterable, Mapping

from lawvm.core.filter_result import RejectedItem
from lawvm.core.ir import (
    IRNode,
    LegalAddress,
    ProvisionTimeline,
    ProvisionVersion,
    version_source_grouping_key,
)
from lawvm.core.mutation_boundary import TreePath
from lawvm.core.provenance import MigrationEvent, OperationSource, migration_event_sort_key
from lawvm.core.semantic_types import FacetKind
from lawvm.core.timeline_addresses import (
    STRUCTURAL_RENUMBER_SNAPSHOT_ATTR,
    _address_prefix_matches as _default_address_prefix_matches,
    _retarget_version_content,
    legal_address_sort_key,
)
from lawvm.core.timeline_results import (
    MaterializationLineageDecision,
    MaterializationLineagePlan,
)
from lawvm.core.timeline_selection import _materialization_hash


class _SelectionResult(Protocol):
    @property
    def version(self) -> ProvisionVersion | None: ...


@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class _PrefixMigrationWave:
    events: tuple[MigrationEvent, ...]
    source_paths: frozenset[TreePath]


@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class _PrefixMigrationWavePlan:
    waves: tuple[_PrefixMigrationWave, ...]


@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class _PrefixMigrationEventSignature:
    event_id: str
    kind: Literal["renumber", "move", "split", "merge"]
    from_path: TreePath
    from_special: FacetKind | None
    from_ordinals: tuple[tuple[int, int], ...]
    from_root: str | None
    to_path: TreePath
    to_special: FacetKind | None
    to_ordinals: tuple[tuple[int, int], ...]
    to_root: str | None
    effective: str
    source_statute: str


PrefixMigrationEventSignature = _PrefixMigrationEventSignature
# Caller-owned memo of wave plans for one rekey/ledger computation.  The plan
# is a pure function of the full key (signatures, as_of_date, not_before).
PrefixMigrationWavePlanMemo = dict[
    tuple[tuple[PrefixMigrationEventSignature, ...], str, str], _PrefixMigrationWavePlan
]


def _migration_event_signature(event: MigrationEvent) -> _PrefixMigrationEventSignature:
    source_statute = event.source_statute if event.source_statute is not None else ""
    return _PrefixMigrationEventSignature(
        event_id=event.event_id,
        kind=event.kind,
        from_path=event.from_address.path,
        from_special=event.from_address.special,
        from_ordinals=event.from_address.ordinals,
        from_root=event.from_address.root,
        to_path=event.to_address.path,
        to_special=event.to_address.special,
        to_ordinals=event.to_address.ordinals,
        to_root=event.to_address.root,
        effective=event.effective,
        source_statute=source_statute,
    )


def prefix_migration_event_signatures(
    migration_events: tuple[MigrationEvent, ...],
) -> tuple[PrefixMigrationEventSignature, ...]:
    """Return stable prefix-migration cache keys for migration events."""
    return tuple(_migration_event_signature(event) for event in migration_events)


def _prefix_migration_wave_plan_from_signature(
    events_signature: tuple[PrefixMigrationEventSignature, ...],
    as_of_date: str,
    not_before: str,
) -> _PrefixMigrationWavePlan:
    waves: dict[str, list[MigrationEvent]] = {}
    for event_signature in events_signature:
        if as_of_date and event_signature.effective and event_signature.effective > as_of_date:
            continue
        if not_before and event_signature.effective and event_signature.effective < not_before:
            continue
        # One effective date is one wave. Source statute is not an order.
        waves.setdefault(event_signature.effective, []).append(
            MigrationEvent(
                event_id=event_signature.event_id,
                kind=event_signature.kind,
                from_address=LegalAddress(
                    path=event_signature.from_path,
                    special=event_signature.from_special,
                    ordinals=event_signature.from_ordinals,
                    root=event_signature.from_root,
                ),
                to_address=LegalAddress(
                    path=event_signature.to_path,
                    special=event_signature.to_special,
                    ordinals=event_signature.to_ordinals,
                    root=event_signature.to_root,
                ),
                effective=event_signature.effective,
                source_statute=event_signature.source_statute,
            )
        )

    return _PrefixMigrationWavePlan(waves=tuple(
        _PrefixMigrationWave(
            events=tuple(waves[effective]),
            source_paths=frozenset(event.from_address.path for event in waves[effective]),
        )
        for effective in sorted(waves)
    ))


def _path_may_match_any_prefix(path: TreePath, source_paths: frozenset[TreePath]) -> bool:
    return any(path[:depth] in source_paths for depth in range(1, len(path) + 1))


def _address_identity_prefix_matches(
    address: LegalAddress,
    prefix: LegalAddress,
) -> bool:
    """Match a migration prefix without discarding address identity.

    A migration in the body cannot capture an otherwise identical supplement
    address, and a migration of one duplicate-label occurrence cannot capture
    another.  An absent facet remains the structural-prefix wildcard used by
    existing descendant migrations; an explicit facet must match exactly.
    """

    if address.root != prefix.root or len(prefix.path) > len(address.path):
        return False
    if address.path[: len(prefix.path)] != prefix.path:
        return False
    if prefix.special is not None and (
        address.special != prefix.special or len(address.path) != len(prefix.path)
    ):
        return False
    return all(
        address.ordinal_at(index) == prefix.ordinal_at(index)
        for index in range(len(prefix.path))
    )


def replace_address_prefix(
    address: LegalAddress,
    from_prefix: LegalAddress,
    to_prefix: LegalAddress,
) -> LegalAddress:
    """Replace one proved address prefix while preserving suffix identity.

    Ordinal indices belong to path positions.  Destination-prefix ordinals
    replace source-prefix ordinals, while descendant ordinals are shifted by
    the path-depth delta.  Compartment roots and explicit destination facets
    are part of the migration rather than being silently inherited.
    """

    if not _address_identity_prefix_matches(address, from_prefix):
        raise ValueError("address does not match the full migration prefix")
    from_depth = len(from_prefix.path)
    to_depth = len(to_prefix.path)
    suffix_ordinals = tuple(
        (index - from_depth + to_depth, ordinal)
        for index, ordinal in address.ordinals
        if index >= from_depth
    )
    special = (
        to_prefix.special
        if from_prefix.special is not None or to_prefix.special is not None
        else address.special
    )
    return LegalAddress(
        path=to_prefix.path + address.path[from_depth:],
        special=special,
        ordinals=to_prefix.ordinals + suffix_ordinals,
        root=to_prefix.root,
    )


@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class LineageSegment:
    from_address: LegalAddress
    to_address: LegalAddress
    event: MigrationEvent | None = None
    enclosing_events: tuple[MigrationEvent, ...] = ()

    def __post_init__(self) -> None:
        if not isinstance(self.from_address, LegalAddress):
            raise ValueError("LineageSegment.from_address must be a LegalAddress")
        if not isinstance(self.to_address, LegalAddress):
            raise ValueError("LineageSegment.to_address must be a LegalAddress")
        if self.event is not None and not isinstance(self.event, MigrationEvent):
            raise ValueError("LineageSegment.event must be a MigrationEvent or None")
        if type(self.enclosing_events) is not tuple:
            raise ValueError("LineageSegment.enclosing_events must be a tuple")
        if self.enclosing_events and (
            self.event is None
            or any(
                not isinstance(enclosing, MigrationEvent)
                or enclosing.effective != self.event.effective
                or enclosing.source_statute != self.event.source_statute
                for enclosing in self.enclosing_events
            )
        ):
            raise ValueError("LineageSegment enclosing events must belong to the same source wave")

@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class _LineageOccupancyWindow:
    """One address-local interval occupied by a continuing provision."""

    address: LegalAddress
    incoming_event: MigrationEvent | None
    outgoing_event: MigrationEvent | None


@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class _MaterializedMigrationTransition:
    """Exact timeline rows proving both halves of one migration event."""

    event: MigrationEvent
    source_tombstone: ProvisionVersion
    destination_snapshot: ProvisionVersion


@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class SameWaveRenumberTransitSelection:
    """Typed selection proof for an address occupied by two same-wave lineages."""

    address: LegalAddress
    incoming_event: MigrationEvent
    outgoing_event: MigrationEvent
    incoming_snapshot: ProvisionVersion
    outgoing_tombstone: ProvisionVersion


@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class SameWaveRenumberVacatedDestinationSelection:
    """Typed proof that one same-wave renumber fills an exactly vacated slot."""

    address: LegalAddress
    incoming_event: MigrationEvent
    incoming_snapshot: ProvisionVersion
    vacating_tombstone: ProvisionVersion


EXPIRED_TEMPORARY_DESTINATION_HANDOFF_RULE_ID = (
    "core.timeline.expired_temporary_destination_handoff_v1"
)


@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class ExpiredTemporaryDestinationHandoff:
    """Exact proof that a migration destination was vacant before the event.

    The destination may still have a timeline because a temporary provision
    occupied the slot historically.  It is not a live native-lineage collision
    when every exact destination row is substantive, temporary, and expired no
    later than the migration boundary.  The source bucket remains separately
    required to contain pre-wave substantive state.
    """

    event: MigrationEvent
    destination_address: LegalAddress
    occupant_expiries: tuple[str, ...]
    rule_id: str = EXPIRED_TEMPORARY_DESTINATION_HANDOFF_RULE_ID

    def __post_init__(self) -> None:
        if self.event.kind != "renumber":
            raise ValueError(
                "expired temporary destination handoff requires a renumber event"
            )
        if self.destination_address != self.event.to_address:
            raise ValueError(
                "expired temporary destination handoff must bind the exact event destination"
            )
        if (
            not self.event.effective
            or not self.event.source_statute
            or not self.occupant_expiries
            or any(
                not expiry or expiry > self.event.effective
                for expiry in self.occupant_expiries
            )
        ):
            raise ValueError(
                "expired temporary destination handoff requires exact expired occupancy"
            )
        if self.rule_id != EXPIRED_TEMPORARY_DESTINATION_HANDOFF_RULE_ID:
            raise ValueError("unknown expired temporary destination handoff rule")


# Blocking finding code this build-time guard raises under (registered in
# ``core/observation_registry.py`` as a ``violation``/``hard_fail``). Referenced
# here at the emit site so the registry/producer-consistency guard can find a
# real producer, not just the registry declaration.
LINEAGE_CYCLE_FINDING_CODE = "LINEAGE.CYCLE"


class LineageCycleError(ValueError):
    """A migration walk can repeat under the occupancy relation.

    A later return to an address already left, and a same-time swap, are
    finite wave steps. They are not cycles. A cycle is a closed walk whose
    effective instants do not rule the repetition out: a missing date may
    coincide with any edge. Known dates are one wave each and do not follow
    one another inside that instant.
    """

    def __init__(self, cycle: tuple[LegalAddress, ...]) -> None:
        self.cycle = cycle
        self.finding_code = LINEAGE_CYCLE_FINDING_CODE
        rendered = " → ".join(str(address) for address in cycle)
        super().__init__(
            f"{LINEAGE_CYCLE_FINDING_CODE}: migration/lineage segments form a cycle "
            f"(an eId migrates into its own ancestry): {rendered}"
        )


class UndatedLineageBoundaryError(ValueError):
    """A lineage query cannot clip an address segment at an undated event."""

    diagnostic_id = "LINEAGE.UNDATED_SEGMENT_BOUNDARY"


class NonMonotoneLineageChainError(ValueError):
    """A resolved lineage chain moves backwards in effective time."""

    diagnostic_id = "LINEAGE.NON_MONOTONE_EFFECTIVE_CHAIN"


class LineageBranchAmbiguityError(ValueError):
    """One exact lineage address has multiple active successor addresses."""

    diagnostic_id = "LINEAGE.BRANCH_AMBIGUITY"


@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class LineageAcyclicityResult:
    """Typed verdict for the lineage/migration DAG acyclicity audit (LS-11)."""

    acyclic: bool
    cycle: tuple[LegalAddress, ...] = ()

    def __post_init__(self) -> None:
        if not isinstance(self.acyclic, bool):
            raise ValueError("LineageAcyclicityResult.acyclic must be a bool")
        if self.acyclic and self.cycle:
            raise ValueError(
                "LineageAcyclicityResult marked acyclic but carries a cycle witness"
            )
        if not self.acyclic and not self.cycle:
            raise ValueError(
                "LineageAcyclicityResult marked cyclic but carries no cycle witness"
            )


def _migration_time_can_follow(preceding: str, following: str) -> bool:
    """Return whether one migration edge may follow another in time.

    A missing effective date is an unknown instant and may coincide with any
    edge, so it can still close a cycle. Two known instants compose only when
    the following edge is later. The same known instant is one occupancy wave:
    a shift or swap does not continue inside that wave, and a later return
    does not make the earlier edge available again.
    """

    if not preceding or not following:
        return True
    return following > preceding


def check_lineage_acyclic(
    migration_events: tuple[MigrationEvent, ...],
) -> LineageAcyclicityResult:
    """Return a typed acyclicity verdict over time-respecting migration edges.

    A cycle is a closed walk that can be repeated: each edge leaves the
    address the previous edge entered, and its effective instant does not
    rule that step out. A later return is not a cycle. A known same-time
    edge does not follow another edge at that instant. Self-edges are
    identity no-ops and are not edges. The witness is deterministic.
    """

    indexed = tuple(
        event
        for event in migration_events
        if event.from_address != event.to_address
    )
    if not indexed:
        return LineageAcyclicityResult(acyclic=True)

    by_source: dict[LegalAddress, list[int]] = {}
    for index, event in enumerate(indexed):
        by_source.setdefault(event.from_address, []).append(index)

    # Deterministic follow order: effective, from, to, source statute, event id.
    follow_order = sorted(
        range(len(indexed)),
        key=lambda index: (
            indexed[index].effective,
            str(indexed[index].from_address),
            str(indexed[index].to_address),
            indexed[index].source_statute,
            indexed[index].event_id,
        ),
    )
    follow_rank = {index: position for position, index in enumerate(follow_order)}

    follow: list[tuple[int, ...]] = []
    for index, event in enumerate(indexed):
        # ``by_source`` indexes only addresses some event leaves; an address
        # no event leaves has no successor.
        if event.to_address not in by_source:
            follow.append(())
            continue
        candidates = [
            succ
            for succ in by_source[event.to_address]
            if succ != index
            and _migration_time_can_follow(event.effective, indexed[succ].effective)
        ]
        candidates.sort(key=follow_rank.__getitem__)
        follow.append(tuple(candidates))

    white, grey, black = 0, 1, 2
    colour = [white] * len(indexed)
    for root in follow_order:
        if colour[root] != white:
            continue
        stack: list[tuple[int, int]] = [(root, 0)]
        path: list[int] = [root]
        colour[root] = grey
        while stack:
            node, index = stack[-1]
            successors = follow[node]
            if index < len(successors):
                stack[-1] = (node, index + 1)
                succ = successors[index]
                if colour[succ] == grey:
                    start = path.index(succ)
                    cycle_events = tuple(indexed[item] for item in path[start:])
                    addresses = [cycle_events[0].from_address]
                    for cycle_event in cycle_events:
                        addresses.append(cycle_event.to_address)
                    return LineageAcyclicityResult(
                        acyclic=False,
                        cycle=tuple(addresses),
                    )
                if colour[succ] == white:
                    colour[succ] = grey
                    path.append(succ)
                    stack.append((succ, 0))
                continue
            colour[node] = black
            stack.pop()
            if path and path[-1] == node:
                path.pop()

    return LineageAcyclicityResult(acyclic=True)


def assert_acyclic(
    migration_events: tuple[MigrationEvent, ...],
) -> None:
    """Fail loud (LINEAGE.CYCLE) if the migration/lineage segments are cyclic.

    Build-time guard for LS-11. A cyclic migration ledger implies
    non-terminating materialization / repeated-PIT hash drift, so a cycle is a
    blocking contract break rather than a recoverable residual.
    """
    result = check_lineage_acyclic(migration_events)
    if not result.acyclic:
        raise LineageCycleError(result.cycle)


@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class ScopeMigrationClassification:
    active_scope_changing: bool
    noncolliding: bool
    destination_occupancy_collision: bool

    def __post_init__(self) -> None:
        _validate_bool_field("ScopeMigrationClassification", "active_scope_changing", self.active_scope_changing)
        _validate_bool_field("ScopeMigrationClassification", "noncolliding", self.noncolliding)
        _validate_bool_field(
            "ScopeMigrationClassification",
            "destination_occupancy_collision",
            self.destination_occupancy_collision,
        )


@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class MaterializationLineageBridgeClassification:
    """Typed bridge-family classification for PIT lineage planning."""

    native_rebirth_after_renumber: bool = False
    leaf_stable_scope_renumber: bool = False
    active_scope_changing: bool = False
    noncolliding_scope_migrations: bool = False
    destination_occupancy_collision: bool = False

    def __post_init__(self) -> None:
        _validate_bool_field(
            "MaterializationLineageBridgeClassification",
            "native_rebirth_after_renumber",
            self.native_rebirth_after_renumber,
        )
        _validate_bool_field(
            "MaterializationLineageBridgeClassification",
            "leaf_stable_scope_renumber",
            self.leaf_stable_scope_renumber,
        )
        _validate_bool_field(
            "MaterializationLineageBridgeClassification",
            "active_scope_changing",
            self.active_scope_changing,
        )
        _validate_bool_field(
            "MaterializationLineageBridgeClassification",
            "noncolliding_scope_migrations",
            self.noncolliding_scope_migrations,
        )
        _validate_bool_field(
            "MaterializationLineageBridgeClassification",
            "destination_occupancy_collision",
            self.destination_occupancy_collision,
        )


@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class TimelineSplitBucket:
    """Version bucket after splitting a timeline at a native-renumber boundary."""

    address: LegalAddress
    versions: tuple[ProvisionVersion, ...]
    force_native: bool
    native_boundary: str = ""

    def __post_init__(self) -> None:
        if not isinstance(self.address, LegalAddress):
            raise TypeError(
                "TimelineSplitBucket.address must be a LegalAddress, got "
                f"{type(self.address).__name__}"
            )
        versions = tuple(self.versions)
        for index, version in enumerate(versions):
            if not isinstance(version, ProvisionVersion):
                raise TypeError(
                    "TimelineSplitBucket.versions["
                    f"{index}] must be ProvisionVersion, got {type(version).__name__}"
                )
        object.__setattr__(self, "versions", versions)


@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class RekeyTimelineEntry:
    """One timeline bucket projected to its migrated PIT address."""

    is_native_lineage: bool
    source_address: LegalAddress
    migrated_address: LegalAddress
    timeline: ProvisionTimeline


@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class MigrationBoundary:
    """A migration event paired with the effective date proven by a timeline."""

    event: MigrationEvent
    effective: str


def _validate_bool_field(carrier_name: str, field_name: str, value: bool) -> None:
    if not isinstance(value, bool):
        raise ValueError(f"{carrier_name}.{field_name} must be a bool")


_RetargetVersionContentFn = Callable[[ProvisionVersion, LegalAddress], ProvisionVersion]


@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class MergeBucketCleanupDrop:
    """One merged version removed only under a named equivalence rule.

    Object identity is the correspondence. Content-hash equality is not a
    provision identity and does not satisfy ``equivalence_rule_id``.
    """

    version: ProvisionVersion
    equivalent_to: ProvisionVersion
    equivalence_rule_id: str
    reason: str

    def __post_init__(self) -> None:
        if type(self.version) is not ProvisionVersion:
            raise TypeError("MergeBucketCleanupDrop.version must be ProvisionVersion")
        if type(self.equivalent_to) is not ProvisionVersion:
            raise TypeError(
                "MergeBucketCleanupDrop.equivalent_to must be ProvisionVersion"
            )
        if self.version is self.equivalent_to:
            raise ValueError(
                "MergeBucketCleanupDrop.equivalent_to must be a different kept version"
            )
        if type(self.equivalence_rule_id) is not str or not self.equivalence_rule_id.strip():
            raise ValueError(
                "MergeBucketCleanupDrop.equivalence_rule_id must name an equivalence rule"
            )
        if type(self.reason) is not str or not self.reason.strip():
            raise ValueError("MergeBucketCleanupDrop.reason must be non-empty")


@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class MergeBucketCleanupAccount:
    """Explicit kept/dropped account for one merged migration bucket.

    Every input version must be listed as kept or dropped. A drop that omits
    the equivalence witness is not representable: the rule id is mandatory.
    """

    kept: tuple[ProvisionVersion, ...]
    dropped: tuple[MergeBucketCleanupDrop, ...] = ()

    def __post_init__(self) -> None:
        kept = tuple(self.kept)
        dropped = tuple(self.dropped)
        for index, version in enumerate(kept):
            if type(version) is not ProvisionVersion:
                raise TypeError(
                    "MergeBucketCleanupAccount.kept"
                    f"[{index}] must be ProvisionVersion"
                )
        for index, drop in enumerate(dropped):
            if type(drop) is not MergeBucketCleanupDrop:
                raise TypeError(
                    "MergeBucketCleanupAccount.dropped"
                    f"[{index}] must be MergeBucketCleanupDrop"
                )
        object.__setattr__(self, "kept", kept)
        object.__setattr__(self, "dropped", dropped)


class MergeBucketCleanupAccountError(ValueError):
    """A cleanup account cites a version the merged bucket does not contain."""

    diagnostic_id = "LINEAGE.MERGE_BUCKET_CLEANUP_ACCOUNT"


_MergeBucketCleanupFn = Callable[[list[ProvisionVersion]], MergeBucketCleanupAccount]
MERGE_BUCKET_CLEANUP_UNACCOUNTED_REASON_CODE = (
    "migration_rekey_cleanup_unaccounted_version"
)
MERGE_BUCKET_CLEANUP_DANGLING_REASON_CODE = (
    "migration_rekey_cleanup_dangling_equivalence"
)
MERGE_BUCKET_CLEANUP_CONTRADICTORY_REASON_CODE = (
    "migration_rekey_cleanup_contradictory_account"
)


_ApplicabilityIdentity = tuple[tuple[str, tuple[str, ...]], ...]
_OperationOriginIdentity = tuple[
    str,
    str,
    str,
    LegalAddress,
    LegalAddress,
    LegalAddress | None,
    str,
]
_OtherOriginIdentity = tuple[str, str]
_ReplayOriginIdentity = _OperationOriginIdentity | _OtherOriginIdentity
_ProvisionVersionMergeIdentity = tuple[
    str,
    str,
    str,
    str,
    str,
    str,
    str,
    int,
    str,
    _ApplicabilityIdentity,
    _ReplayOriginIdentity | None,
    OperationSource | None,
]


def _applicability_identity(
    version: ProvisionVersion,
) -> _ApplicabilityIdentity:
    """Stable applicability identity. Predicate order is not legal rank."""

    return tuple(
        sorted(
            (predicate.dimension, tuple(sorted(predicate.includes)))
            for predicate in version.applicability
        )
    )


def _replay_origin_identity(
    version: ProvisionVersion,
) -> _ReplayOriginIdentity | None:
    """Identity of the version's write origin, or none when it has none."""

    from lawvm.core.ir import CommittedContributionWriteOrigin, ProvisionWriteOrigin

    origin = version.replay_origin
    if origin is None:
        return None
    if type(origin) is ProvisionWriteOrigin:
        action = origin.action.value
        if type(action) is not str:
            action = str(action)
        return (
            "operation",
            origin.op_id,
            action,
            origin.original_target,
            origin.landed_target,
            origin.declared_destination,
            origin.resolved_effective,
        )
    if type(origin) is CommittedContributionWriteOrigin:
        return ("contribution", origin.origin_root)
    return ("unproved", type(origin).__name__)


def _provision_version_merge_identity(
    version: ProvisionVersion,
) -> _ProvisionVersionMergeIdentity:
    """Identity of one bucket row for duplicate suppression.

    Dates, source-work identity, and the flattened content hash are not
    enough. The content component is the same structural materialization
    projection selection uses (node JSON plus snapshot ownership), so equal
    flattened text with different child structure stays distinct. The source
    component is the full ``OperationSource`` candidate-state equality
    compares, including ``corrected_by``. Territory and any other
    applicability predicate, operation sequence, write origin, snapshot
    ownership, and temporary or permanent status stay distinct until those
    facts match too. Distinct source revisions stay distinct until the
    caller records an explicit merge-bucket equivalence rule.
    """

    return (
        version.effective,
        version.enacted,
        version.expires,
        version_source_grouping_key(version),
        version.content_hash,
        _materialization_hash(version),
        version.variant_kind,
        version.operation_sequence,
        version.snapshot_ownership,
        _applicability_identity(version),
        _replay_origin_identity(version),
        version.source,
    )


def _migration_effective_from_timeline(
    event: MigrationEvent,
    timeline: ProvisionTimeline,
) -> str:
    """Return the migration boundary date witnessed by the affected timeline."""
    if event.effective:
        return event.effective
    if not event.source_statute:
        return ""
    candidates = [
        version.effective
        for version in timeline.versions
        if version.effective
        and version.source is not None
        and version.source.statute_id == event.source_statute
    ]
    return min(candidates, default="")


def has_native_rebirth_after_renumber(
    timelines: Mapping[LegalAddress, ProvisionTimeline] | None,
    migration_events: tuple[MigrationEvent, ...],
    *,
    address_prefix_matches: Callable[[LegalAddress, LegalAddress], bool],
) -> bool:
    """Return whether a renumber leaves a new native same-label lineage behind."""
    if not timelines or not migration_events:
        return False

    for address, timeline in timelines.items():
        matching_renumbers = (
            MigrationBoundary(event=event, effective=effective)
            for event in migration_events
            if event.kind == "renumber"
            and address_prefix_matches(address, event.from_address)
            and _address_identity_prefix_matches(address, event.from_address)
            and (effective := _migration_effective_from_timeline(event, timeline))
        )
        event_boundary = min(
            matching_renumbers,
            key=lambda boundary: (boundary.effective, migration_event_sort_key(boundary.event)),
            default=None,
        )
        if event_boundary is None:
            continue
        has_before = any(version.effective < event_boundary.effective for version in timeline.versions)
        has_after = any(
            version.effective >= event_boundary.effective
            and version.content is not None
            for version in timeline.versions
        )
        if has_before and has_after:
            return True
    return False


def classify_materialization_lineage_bridge(
    timelines: Mapping[LegalAddress, ProvisionTimeline] | None,
    migration_events: tuple[MigrationEvent, ...],
    *,
    as_of_date: str = "",
    address_prefix_matches: Callable[[LegalAddress, LegalAddress], bool],
) -> MaterializationLineageBridgeClassification:
    """Classify the current lineage/materialization bridge families.

    Core owns the family predicates that feed PIT lineage planning. Frontends
    may still keep local rekey shims temporarily, but the branch taxonomy
    itself should not stay frontend-specific.
    """
    scope_migration_classification = classify_scope_migrations(
        timelines,
        migration_events,
        as_of_date=as_of_date,
        address_prefix_matches=address_prefix_matches,
    )
    return MaterializationLineageBridgeClassification(
        native_rebirth_after_renumber=has_native_rebirth_after_renumber(
            timelines,
            migration_events,
            address_prefix_matches=address_prefix_matches,
        ),
        leaf_stable_scope_renumber=has_only_leaf_stable_scope_renumbers(
            timelines,
            migration_events,
            address_prefix_matches=address_prefix_matches,
        ),
        active_scope_changing=scope_migration_classification.active_scope_changing,
        noncolliding_scope_migrations=scope_migration_classification.noncolliding,
        destination_occupancy_collision=scope_migration_classification.destination_occupancy_collision,
    )


def has_only_leaf_stable_scope_renumbers(
    timelines: Mapping[LegalAddress, ProvisionTimeline] | None,
    migration_events: tuple[MigrationEvent, ...],
    *,
    address_prefix_matches: Callable[[LegalAddress, LegalAddress], bool],
) -> bool:
    """Return whether scope-depth changes are pure ancestor-prefix renumbers.

    This is the family where:
    - every scope-changing event is a ``renumber``;
    - affected descendants keep the same leaf identity after migration.
    """
    if not timelines or not migration_events:
        return False

    relevant_addresses: list[LegalAddress] = []
    for address in timelines:
        if any(
            len(event.from_address.path) != len(event.to_address.path)
            and address_prefix_matches(address, event.from_address)
            and _address_identity_prefix_matches(address, event.from_address)
            for event in migration_events
        ):
            relevant_addresses.append(address)
    if not relevant_addresses:
        return False

    for event in migration_events:
        if len(event.from_address.path) == len(event.to_address.path):
            continue
        if event.kind != "renumber":
            return False

    for address in relevant_addresses:
        migrated_address = current_address_from_migration_events(
            address,
            migration_events,
            as_of_date="9999-12-31",
            address_prefix_matches=address_prefix_matches,
        )
        if not address.path or not migrated_address.path:
            return False
        if address.path[-1] != migrated_address.path[-1]:
            return False
    return True


def interacting_migration_events(
    events: tuple[MigrationEvent, ...], *, as_of: str = ""
) -> tuple[MigrationEvent, ...]:
    """Find waves with independently addressed enclosing and specific moves."""
    active = tuple(
        event for event in events
        if event.from_address != event.to_address
        and (not as_of or not event.effective or event.effective <= as_of)
    )
    endpoints: dict[tuple[str, LegalAddress], set[int]] = {}
    for index, event in enumerate(active):
        for address in (event.from_address, event.to_address):
            endpoints.setdefault((event.effective, address), set()).add(index)
    related: set[int] = set()
    for (effective, address), members in endpoints.items():
        ancestor = address.parent()
        while ancestor is not None:
            parents = endpoints.get((effective, ancestor))
            if parents and (parents != members or len(parents) > 1):
                related.update(parents | members)
            ancestor = ancestor.parent()
    # Exact arrivals and departures join the enclosing component at their
    # shared slot. Their origins may be visible only in the immutable base.
    pending = list(related)
    while pending:
        event = active[pending.pop()]
        for address in (event.from_address, event.to_address):
            for member in endpoints.pop((event.effective, address), ()):
                if member not in related:
                    related.add(member)
                    pending.append(member)
    return tuple(event for index, event in enumerate(active) if index in related)


def choose_materialization_lineage_decision(
    *,
    raw_timelines: dict[LegalAddress, ProvisionTimeline],
    rekeyed_timelines: dict[LegalAddress, ProvisionTimeline],
    migration_events: tuple[MigrationEvent, ...],
    native_rebirth_after_renumber: bool = False,
    leaf_stable_scope_renumber: bool = False,
    noncolliding_scope_migrations: bool = False,
    destination_occupancy_collision: bool = False,
    scope_changing_migration_fallback: bool = False,
    default_reason: str = "default_migration_projection",
    native_rebirth_reason: str = "native_rebirth_after_renumber",
    leaf_stable_reason: str = "leaf_stable_scope_renumber",
    destination_occupancy_reason: str = "destination_occupancy_collision",
    scope_changing_fallback_reason: str = "scope_changing_migration_fallback",
) -> MaterializationLineageDecision:
    """Choose PIT lineage decision from already-classified branch families.

    Shared core owns the mapping from branch family to:
    - timeline source (`raw` vs `rekeyed`)
    - execution plan (`MaterializationLineagePlan`)
    - typed reason string

    Callers may still own the predicate classification itself.
    """
    if interacting_migration_events(migration_events):
        # Moving the rows first loses the pre-wave source and destination
        # occupancy needed by the dated materializer.
        return MaterializationLineageDecision(
            timelines=raw_timelines,
            timeline_source="raw",
            lineage_plan=MaterializationLineagePlan(
                mode="raw_with_migrations", migration_events=migration_events,
            ),
            reason=destination_occupancy_reason,
        )
    if native_rebirth_after_renumber:
        return MaterializationLineageDecision(
            timelines=rekeyed_timelines,
            timeline_source="rekeyed",
            lineage_plan=MaterializationLineagePlan(
                mode="rekeyed_only",
                # Rekeying already projected these addresses, so the plan mode
                # forbids applying the events a second time. Retain the typed
                # events as selection evidence for same-wave transit occupancy.
                migration_events=migration_events,
            ),
            reason=native_rebirth_reason,
        )
    if leaf_stable_scope_renumber:
        return MaterializationLineageDecision(
            timelines=rekeyed_timelines,
            timeline_source="rekeyed",
            lineage_plan=MaterializationLineagePlan(
                mode="rekeyed_with_migrations",
                migration_events=migration_events,
            ),
            reason=leaf_stable_reason,
        )
    if noncolliding_scope_migrations:
        return MaterializationLineageDecision(
            timelines=rekeyed_timelines,
            timeline_source="rekeyed",
            lineage_plan=MaterializationLineagePlan(
                mode="rekeyed_with_migrations",
                migration_events=migration_events,
            ),
            reason=default_reason,
        )
    if destination_occupancy_collision:
        return MaterializationLineageDecision(
            timelines=raw_timelines,
            timeline_source="raw",
            lineage_plan=MaterializationLineagePlan(
                mode="raw_with_migrations",
                migration_events=migration_events,
            ),
            reason=destination_occupancy_reason,
        )
    if scope_changing_migration_fallback:
        return MaterializationLineageDecision(
            timelines=raw_timelines,
            timeline_source="raw",
            lineage_plan=MaterializationLineagePlan(
                mode="raw_with_migrations",
                migration_events=migration_events,
            ),
            reason=scope_changing_fallback_reason,
        )
    return MaterializationLineageDecision(
        timelines=rekeyed_timelines,
        timeline_source="rekeyed",
        lineage_plan=MaterializationLineagePlan(
            mode="rekeyed_with_migrations",
            migration_events=migration_events,
        ),
        reason=default_reason,
    )


def classify_scope_migrations(
    timelines: Mapping[LegalAddress, ProvisionTimeline] | None,
    migration_events: tuple[MigrationEvent, ...],
    *,
    as_of_date: str = "",
    address_prefix_matches: Callable[[LegalAddress, LegalAddress], bool],
) -> ScopeMigrationClassification:
    """Classify active scope-changing migration families for PIT planning."""
    if not timelines or not migration_events:
        return ScopeMigrationClassification(
            active_scope_changing=False,
            noncolliding=False,
            destination_occupancy_collision=False,
        )

    active_scope_events = tuple(
        event
        for event in migration_events
        if len(event.from_address.path) != len(event.to_address.path)
        and (not as_of_date or not event.effective or event.effective <= as_of_date)
    )
    if not active_scope_events:
        return ScopeMigrationClassification(
            active_scope_changing=False,
            noncolliding=False,
            destination_occupancy_collision=False,
        )

    relevant_addresses = {
        address
        for address in timelines
        if any(
            address_prefix_matches(address, event.from_address)
            and _address_identity_prefix_matches(address, event.from_address)
            for event in active_scope_events
        )
    }
    if not relevant_addresses:
        return ScopeMigrationClassification(
            active_scope_changing=False,
            noncolliding=False,
            destination_occupancy_collision=False,
        )

    allowed_kinds = all(event.kind in {"renumber", "move"} for event in active_scope_events)
    relevant_set = set(relevant_addresses)
    seen_migrated_addresses: set[LegalAddress] = set()
    noncolliding = allowed_kinds
    destination_occupancy_collision = False

    def _destination_is_owned_by_same_wave(
        destination: LegalAddress,
        event: MigrationEvent,
    ) -> bool:
        """Return whether the event owns a destination with no prior occupant."""

        if not event.source_statute or not event.effective:
            return False
        destination_timeline = timelines.get(destination)
        if destination_timeline is None:
            return False
        same_wave_owner = any(
            version.source is not None
            and version.source.statute_id == event.source_statute
            and version.effective == event.effective
            for version in destination_timeline.versions
        )
        occupied_before_effective = any(
            version.content is not None
            and version.effective < event.effective
            for version in destination_timeline.versions
        )
        return same_wave_owner and not occupied_before_effective

    for address in sorted(relevant_addresses, key=legal_address_sort_key):
        migrated_address = current_address_from_migration_events(
            address,
            migration_events,
            as_of_date=as_of_date,
            address_prefix_matches=address_prefix_matches,
        )
        if migrated_address == address:
            noncolliding = False
        if migrated_address in seen_migrated_addresses:
            noncolliding = False
        matching_events = tuple(
            event
            for event in active_scope_events
            if address_prefix_matches(address, event.from_address)
            and _address_identity_prefix_matches(address, event.from_address)
            and current_address_from_migration_events(
                address,
                (event,),
                as_of_date=as_of_date,
                address_prefix_matches=address_prefix_matches,
            )
            == migrated_address
        )
        same_wave_destination_authority = any(
            _destination_is_owned_by_same_wave(migrated_address, event)
            for event in matching_events
        )
        if (
            migrated_address in timelines
            and migrated_address not in relevant_set
            and not same_wave_destination_authority
        ):
            destination_occupancy_collision = True
            noncolliding = False
        seen_migrated_addresses.add(migrated_address)

    return ScopeMigrationClassification(
        active_scope_changing=True,
        noncolliding=noncolliding,
        destination_occupancy_collision=destination_occupancy_collision,
    )


def current_address_from_migration_events(
    original_address: LegalAddress,
    migration_events: tuple[MigrationEvent, ...],
    *,
    as_of_date: str = "",
    address_prefix_matches: Callable[[LegalAddress, LegalAddress], bool],
) -> LegalAddress:
    """Return the address occupied after the same wave relation as lineage.

    Each effective date is one wave matched against the address held before
    that wave. A same-date chain is not a sequence: ``A → B`` and ``B → C``
    on one date leave the original occupant at ``B``. No event field states
    an order inside that date, so the walk does not pick ``C``. A later
    return and a same-date swap stay on that relation instead of raising a
    cycle from an all-time visited set.
    """

    return lineage_address_chain(
        original_address,
        migration_events,
        as_of_date=as_of_date,
        address_prefix_matches=address_prefix_matches,
    )[-1]


def current_address_with_prefix_migrations_from_events(
    original_address: LegalAddress,
    migration_events: tuple[MigrationEvent, ...],
    *,
    as_of_date: str = "",
    not_before: str = "",
    normalize_address_fn: Callable[[LegalAddress], LegalAddress] | None = None,
) -> LegalAddress:
    """Follow renumber/move links across any matching address prefix.

    Same-wave migration clauses are interpreted against the wave's pre-act
    reference frame, then applied in specificity order. Frontends may supply
    an address normalizer when migration matching needs jurisdiction-local
    label normalization, but the wave/prefix execution semantics are shared.

    ``not_before`` is a lower-bound effective date for the address's own
    content lineage. Renumber/move waves with ``effective < not_before``
    happened before this content existed, so they relabeled a *prior* occupant
    of the slot and must not be followed. This prevents a section born into a
    label that was earlier vacated by a renumber (slot reuse / chapter rebirth)
    from inheriting the prior occupant's stale renumber chain. Same-wave
    follows (``effective == not_before``) remain in scope.
    """
    return current_address_with_prefix_migrations_from_event_signatures(
        original_address,
        prefix_migration_event_signatures(migration_events),
        as_of_date=as_of_date,
        not_before=not_before,
        normalize_address_fn=normalize_address_fn,
    )


def current_address_with_prefix_migrations_from_event_signatures(
    original_address: LegalAddress,
    migration_event_signatures: tuple[PrefixMigrationEventSignature, ...],
    *,
    as_of_date: str = "",
    not_before: str = "",
    normalize_address_fn: Callable[[LegalAddress], LegalAddress] | None = None,
    wave_plans: PrefixMigrationWavePlanMemo | None = None,
) -> LegalAddress:
    """Follow prefix migrations using precomputed event signatures.

    ``wave_plans`` is an optional memo owned by one rekey pass; without it the
    plan is built fresh. The Finnish migration ledger passes none and
    recomputes per distinct address query (measured negligible).
    """
    current = normalize_address_fn(original_address) if normalize_address_fn else original_address
    plan_key = (migration_event_signatures, as_of_date, not_before)
    wave_plan = wave_plans.get(plan_key) if wave_plans is not None else None
    if wave_plan is None:
        wave_plan = _prefix_migration_wave_plan_from_signature(*plan_key)
        if wave_plans is not None:
            wave_plans[plan_key] = wave_plan

    for wave in wave_plan.waves:
        if normalize_address_fn is None and not _path_may_match_any_prefix(current.path, wave.source_paths):
            continue
        events = wave.events if normalize_address_fn is None else tuple(
            MigrationEvent(
                event_id=event.event_id,
                kind=event.kind,
                from_address=normalize_address_fn(event.from_address),
                to_address=normalize_address_fn(event.to_address),
                effective=event.effective,
                source_statute=event.source_statute,
                witness=event.witness,
            )
            for event in wave.events
        )
        successor = _same_wave_successor(current, events, address_prefix_matches=_default_address_prefix_matches)
        if successor is not None:
            current = successor.to_address
    return current


def _materialized_migration_transition_at_exact_addresses(
    timelines: Mapping[LegalAddress, ProvisionTimeline],
    event: MigrationEvent,
) -> _MaterializedMigrationTransition | None:
    """Return exact timeline rows when they already represent this migration.

    A core structural RENUMBER can emit both halves of its transition: a
    same-source tombstone at the exact old address and a typed structural
    snapshot at the exact new address. In that case the migration event remains
    lineage evidence, but projecting the old address bucket again would
    retroactively move pre-effective history into an occupied destination.
    """

    if event.kind != "renumber" or not event.effective or not event.source_statute:
        return None
    source_timeline = timelines.get(event.from_address)
    destination_timeline = timelines.get(event.to_address)
    if source_timeline is None or destination_timeline is None:
        return None

    source_rows = tuple(
        version
        for version in source_timeline.versions
        if version.effective == event.effective
        and version.content is None
        and version.source is not None
        and version.source.statute_id == event.source_statute
    )
    if len(source_rows) != 1:
        return None
    destination_rows = tuple(
        version
        for version in destination_timeline.versions
        if version.effective == event.effective
        and isinstance(version.content, IRNode)
        and version.content.attrs.get(STRUCTURAL_RENUMBER_SNAPSHOT_ATTR) == "1"
        and version.source is not None
        and version.source.statute_id == event.source_statute
    )
    if len(destination_rows) != 1:
        return None
    source_row = source_rows[0]
    destination_row = destination_rows[0]
    if (
        source_row.operation_sequence != destination_row.operation_sequence
        or source_row.enacted != destination_row.enacted
    ):
        return None
    return _MaterializedMigrationTransition(
        event=event,
        source_tombstone=source_row,
        destination_snapshot=destination_row,
    )


def _migration_transition_is_materialized_at_exact_addresses(
    timelines: Mapping[LegalAddress, ProvisionTimeline],
    event: MigrationEvent,
) -> bool:
    """Return whether exact timeline rows already represent this migration."""

    return (
        _materialized_migration_transition_at_exact_addresses(timelines, event)
        is not None
    )


def prove_exact_expired_temporary_destination_handoff(
    timelines: Mapping[LegalAddress, ProvisionTimeline],
    event: MigrationEvent,
    *,
    as_of_date: str,
) -> ExpiredTemporaryDestinationHandoff | None:
    """Prove an exact renumber may consume a historically temporary slot.

    This is deliberately stricter than asking whether selection happens to
    return no active version.  Every exact destination row must itself prove
    the same structural fact: substantive temporary occupancy, born before the
    renumber, with an exclusive expiry at or before the renumber boundary.
    Mixed permanent history, tombstones, same-wave writes, missing dates, and
    future events all remain ordinary destination collisions.
    """

    if (
        event.kind != "renumber"
        or event.from_address == event.to_address
        or not event.effective
        or not event.source_statute
        or (as_of_date and event.effective > as_of_date)
    ):
        return None
    source_timeline = timelines.get(event.from_address)
    destination_timeline = timelines.get(event.to_address)
    if source_timeline is None or destination_timeline is None:
        return None
    if not any(
        version.content is not None
        and version.effective < event.effective
        for version in source_timeline.versions
    ):
        return None
    destination_versions = tuple(destination_timeline.versions)
    if not destination_versions or any(
        version.content is None
        or version.variant_kind != "temporary"
        or not version.expires
        or version.expires > event.effective
        or version.effective >= event.effective
        for version in destination_versions
    ):
        return None
    return ExpiredTemporaryDestinationHandoff(
        event=event,
        destination_address=event.to_address,
        occupant_expiries=tuple(
            version.expires
            for version in destination_versions
        ),
    )


def same_wave_renumber_transit_selections(
    timelines: Mapping[LegalAddress, ProvisionTimeline],
    migration_events: tuple[MigrationEvent, ...],
    *,
    as_of_date: str,
) -> dict[LegalAddress, SameWaveRenumberTransitSelection]:
    """Prove incoming occupancy at exact same-wave renumber transit addresses.

    In a pre-act-frame chain ``A -> X`` and ``X -> B``, the tombstone at ``X``
    closes the provision that occupied ``X`` before the wave. It must not erase
    the distinct provision that arrives from ``A`` during that wave. The rule is
    deliberately exact: both events must be unique for the same source/date,
    both snapshot/tombstone pairs must already be materialized at their exact
    addresses, and the transit timeline may contain no additional row from that
    source/date. Any extra or ambiguous row leaves ordinary selection untouched.
    """

    active_events = tuple(
        event
        for event in migration_events
        if (
            event.kind == "renumber"
            and event.from_address != event.to_address
            and event.source_statute
            and event.effective
            and event.effective <= as_of_date
        )
    )
    if len(active_events) < 2:
        return {}

    materialized_transitions: list[_MaterializedMigrationTransition] = []
    for event in active_events:
        transition = _materialized_migration_transition_at_exact_addresses(
            timelines,
            event,
        )
        if transition is not None:
            materialized_transitions.append(transition)
    transitions = tuple(materialized_transitions)
    if len(transitions) < 2:
        return {}

    incoming_by_key: dict[
        tuple[LegalAddress, str, str],
        list[_MaterializedMigrationTransition],
    ] = {}
    outgoing_by_key: dict[
        tuple[LegalAddress, str, str],
        list[_MaterializedMigrationTransition],
    ] = {}
    for transition in transitions:
        event = transition.event
        incoming_by_key.setdefault(
            (event.to_address, event.source_statute, event.effective),
            [],
        ).append(transition)
        outgoing_by_key.setdefault(
            (event.from_address, event.source_statute, event.effective),
            [],
        ).append(transition)

    candidates_by_address: dict[
        LegalAddress,
        list[SameWaveRenumberTransitSelection],
    ] = {}
    shared_keys = sorted(
        incoming_by_key.keys() & outgoing_by_key.keys(),
        key=lambda key: (key[0].path, key[0].ordinals, key[1], key[2]),
    )
    for key in shared_keys:
        incoming_candidates = incoming_by_key[key]
        outgoing_candidates = outgoing_by_key[key]
        if len(incoming_candidates) != 1 or len(outgoing_candidates) != 1:
            continue
        (incoming,) = incoming_candidates
        (outgoing,) = outgoing_candidates
        if incoming.event.event_id == outgoing.event.event_id:
            continue
        address, source_statute, effective = key
        timeline = timelines.get(address)
        if timeline is None:
            continue
        same_effective_rows = tuple(
            version
            for version in timeline.versions
            if version.effective == effective
        )
        if len(same_effective_rows) != 2:
            continue
        if (
            all(
                version is not incoming.destination_snapshot
                for version in same_effective_rows
            )
            or all(
                version is not outgoing.source_tombstone
                for version in same_effective_rows
            )
            or incoming.destination_snapshot.enacted
            != outgoing.source_tombstone.enacted
        ):
            continue
        candidates_by_address.setdefault(address, []).append(
            SameWaveRenumberTransitSelection(
                address=address,
                incoming_event=incoming.event,
                outgoing_event=outgoing.event,
                incoming_snapshot=incoming.destination_snapshot,
                outgoing_tombstone=outgoing.source_tombstone,
            )
        )
    return {
        address: only_selection
        for address, selections in candidates_by_address.items()
        if len(selections) == 1
        for only_selection in selections
    }


def same_wave_renumber_vacated_destination_selections(
    timelines: Mapping[LegalAddress, ProvisionTimeline],
    migration_events: tuple[MigrationEvent, ...],
    *,
    as_of_date: str,
) -> dict[LegalAddress, SameWaveRenumberVacatedDestinationSelection]:
    """Prove an incoming renumber fills a slot vacated by its operation group.

    The proof is deliberately representation-local and exact.  The migration
    event must already have materialized both its source tombstone and its
    destination snapshot.  At the exact destination/effective date there must
    be only that snapshot and one tombstone, and both destination rows must
    agree on source, enactment, and source-local operation sequence.  This
    authorizes the incoming snapshot over the vacancy marker without treating
    list order or a frontend-local witness payload as precedence authority.
    """

    candidates_by_address: dict[
        LegalAddress,
        list[SameWaveRenumberVacatedDestinationSelection],
    ] = {}
    for event in migration_events:
        if (
            event.kind != "renumber"
            or event.from_address == event.to_address
            or not event.source_statute
            or not event.effective
            or event.effective > as_of_date
        ):
            continue
        transition = _materialized_migration_transition_at_exact_addresses(
            timelines,
            event,
        )
        if transition is None:
            continue
        address = event.to_address
        timeline = timelines.get(address)
        if timeline is None:
            continue
        same_effective_rows = tuple(
            version
            for version in timeline.versions
            if version.effective == event.effective
        )
        if len(same_effective_rows) != 2 or all(
            version is not transition.destination_snapshot
            for version in same_effective_rows
        ):
            continue
        vacating_rows = tuple(
            version
            for version in same_effective_rows
            if version is not transition.destination_snapshot
        )
        if len(vacating_rows) != 1:
            continue
        vacating_tombstone = vacating_rows[0]
        snapshot = transition.destination_snapshot
        if (
            vacating_tombstone.content is not None
            or vacating_tombstone.source is None
            or vacating_tombstone.source.statute_id != event.source_statute
            or vacating_tombstone.enacted != snapshot.enacted
            or vacating_tombstone.operation_sequence != snapshot.operation_sequence
        ):
            continue
        candidates_by_address.setdefault(address, []).append(
            SameWaveRenumberVacatedDestinationSelection(
                address=address,
                incoming_event=event,
                incoming_snapshot=snapshot,
                vacating_tombstone=vacating_tombstone,
            )
        )
    return {
        address: only_selection
        for address, selections in candidates_by_address.items()
        if len(selections) == 1
        for only_selection in selections
    }


@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class MigrationRekeySkip:
    """One timeline or version omitted from a migrated timeline map."""

    source_address: LegalAddress
    migrated_address: LegalAddress
    timeline: ProvisionTimeline
    version: ProvisionVersion | None = None

    def __post_init__(self) -> None:
        if type(self.source_address) is not LegalAddress:
            raise TypeError("MigrationRekeySkip.source_address must be LegalAddress")
        if type(self.migrated_address) is not LegalAddress:
            raise TypeError("MigrationRekeySkip.migrated_address must be LegalAddress")
        if type(self.timeline) is not ProvisionTimeline:
            raise TypeError("MigrationRekeySkip.timeline must be ProvisionTimeline")
        if self.version is not None and type(self.version) is not ProvisionVersion:
            raise TypeError("MigrationRekeySkip.version must be ProvisionVersion or None")


class RekeyedTimelines(dict[LegalAddress, ProvisionTimeline]):
    """Accepted migrated map plus the rejected lane for omitted inputs.

    Item equality and ``.get`` stay on the accepted map. ``rejected_items`` is
    the receipt that must exist before a timeline or version stays out of it.
    """

    def __init__(
        self,
        timelines: Mapping[LegalAddress, ProvisionTimeline]
        | Iterable[tuple[LegalAddress, ProvisionTimeline]] = (),
        rejected_items: tuple[RejectedItem[MigrationRekeySkip], ...] = (),
    ) -> None:
        super().__init__(timelines)
        if type(rejected_items) is not tuple or any(
            type(item) is not RejectedItem or type(item.item) is not MigrationRekeySkip
            for item in rejected_items
        ):
            raise TypeError(
                "RekeyedTimelines.rejected_items must be a tuple of "
                "RejectedItem[MigrationRekeySkip]"
            )
        self.rejected_items = rejected_items


def _apply_merge_bucket_cleanup_account(
    versions: list[ProvisionVersion],
    account: MergeBucketCleanupAccount,
    *,
    rejected: list[RejectedItem[MigrationRekeySkip]],
    source_address: LegalAddress,
    migrated_address: LegalAddress,
    timeline: ProvisionTimeline,
) -> list[ProvisionVersion]:
    """Apply a cleanup account without a silent shrink.

    A version omitted from both kept and dropped stays in the bucket and is
    rejected. A drop is removed only when its equivalence witness names a
    kept version. Content hash is not consulted.
    """

    if type(account) is not MergeBucketCleanupAccount:
        raise TypeError(
            "merge_bucket_cleanup_fn must return MergeBucketCleanupAccount, "
            f"got {type(account).__name__}"
        )
    input_ids = {id(version) for version in versions}
    for version in account.kept:
        if id(version) not in input_ids:
            raise MergeBucketCleanupAccountError(
                f"{MergeBucketCleanupAccountError.diagnostic_id}: cleanup kept "
                "a version that is not in the merged bucket"
            )
    for drop in account.dropped:
        if id(drop.version) not in input_ids or id(drop.equivalent_to) not in input_ids:
            raise MergeBucketCleanupAccountError(
                f"{MergeBucketCleanupAccountError.diagnostic_id}: cleanup drop "
                "cites a version that is not in the merged bucket"
            )
    kept_ids = {id(version) for version in account.kept}
    drops_by_id: dict[int, MergeBucketCleanupDrop] = {}
    for drop in account.dropped:
        version_id = id(drop.version)
        if version_id in drops_by_id:
            raise MergeBucketCleanupAccountError(
                f"{MergeBucketCleanupAccountError.diagnostic_id}: cleanup drops "
                "the same version twice"
            )
        drops_by_id[version_id] = drop

    def _reject(version: ProvisionVersion, *, reason_code: str, reason: str) -> None:
        rejected.append(
            RejectedItem(
                item=MigrationRekeySkip(
                    source_address=source_address,
                    migrated_address=migrated_address,
                    timeline=timeline,
                    version=version,
                ),
                reason=reason,
                reason_code=reason_code,
            )
        )

    reconciled: list[ProvisionVersion] = []
    for version in versions:
        version_id = id(version)
        drop = drops_by_id.get(version_id)
        in_kept = version_id in kept_ids
        if drop is not None and in_kept:
            _reject(
                version,
                reason_code=MERGE_BUCKET_CLEANUP_CONTRADICTORY_REASON_CODE,
                reason=(
                    "merge bucket cleanup listed a version as both kept and dropped"
                ),
            )
            reconciled.append(version)
            continue
        if drop is not None:
            if id(drop.equivalent_to) not in kept_ids:
                _reject(
                    version,
                    reason_code=MERGE_BUCKET_CLEANUP_DANGLING_REASON_CODE,
                    reason=(
                        "merge bucket cleanup dropped a version without a kept "
                        "equivalence witness"
                    ),
                )
                reconciled.append(version)
                continue
            _reject(
                version,
                reason_code=drop.equivalence_rule_id,
                reason=drop.reason,
            )
            continue
        if in_kept:
            reconciled.append(version)
            continue
        _reject(
            version,
            reason_code=MERGE_BUCKET_CLEANUP_UNACCOUNTED_REASON_CODE,
            reason=(
                "merge bucket cleanup omitted a version without an equivalence witness"
            ),
        )
        reconciled.append(version)
    return reconciled


def rekey_timelines_with_migration_events(
    timelines: Mapping[LegalAddress, ProvisionTimeline],
    migration_events: tuple[MigrationEvent, ...],
    *,
    as_of_date: str,
    current_address_with_prefix_migrations_fn: Callable[[LegalAddress, tuple[MigrationEvent, ...], str], LegalAddress],
    current_address_with_prefix_migration_signatures_fn: Callable[
        [
            LegalAddress,
            tuple[PrefixMigrationEventSignature, ...],
            str,
            str,
            PrefixMigrationWavePlanMemo,
        ],
        LegalAddress,
    ]
    | None = None,
    address_prefix_matches: Callable[[LegalAddress, LegalAddress], bool],
    renumber_source_prefix_may_match_fn: Callable[[LegalAddress], bool] | None = None,
    retarget_version_content_fn: _RetargetVersionContentFn = _retarget_version_content,
    merge_bucket_cleanup_fn: _MergeBucketCleanupFn | None = None,
) -> RekeyedTimelines:
    """Project replay-owned timelines onto migrated addresses for PIT planning.

    Core owns the generic native-rebirth split, migration projection, and
    bucket merge semantics. Frontends may still supply jurisdiction-local
    address normalization, migrated-root formatting, or merge cleanup policy
    while the last replay-product residue is being retired.
    """
    if not migration_events:
        # A prior rekey's rejected lane is its receipt; keep it.
        prior = timelines.rejected_items if isinstance(timelines, RekeyedTimelines) else ()
        return RekeyedTimelines(timelines, prior)
    migration_event_signatures = prefix_migration_event_signatures(migration_events)
    materialized_exact_transition_signatures = frozenset(
        _migration_event_signature(event)
        for event in migration_events
        if _migration_transition_is_materialized_at_exact_addresses(
            timelines,
            event,
        )
    )
    materialized_signatures_by_source_address: dict[
        LegalAddress, frozenset[_PrefixMigrationEventSignature]
    ] = {}
    materialized_signatures_by_source_identity: dict[
        tuple[TreePath, FacetKind | None], frozenset[_PrefixMigrationEventSignature]
    ] = {}
    if materialized_exact_transition_signatures:
        by_address: dict[
            LegalAddress, set[_PrefixMigrationEventSignature]
        ] = {}
        by_identity: dict[
            tuple[TreePath, FacetKind | None],
            set[_PrefixMigrationEventSignature],
        ] = {}
        for event in migration_events:
            signature = _migration_event_signature(event)
            if signature not in materialized_exact_transition_signatures:
                continue
            by_address.setdefault(event.from_address, set()).add(signature)
            by_identity.setdefault(
                (event.from_address.path, event.from_address.special),
                set(),
            ).add(signature)
        materialized_signatures_by_source_address = {
            address: frozenset(signatures)
            for address, signatures in by_address.items()
        }
        materialized_signatures_by_source_identity = {
            identity: frozenset(signatures)
            for identity, signatures in by_identity.items()
        }
    projection_events_cache: dict[
        LegalAddress, tuple[MigrationEvent, ...]
    ] = {}
    projection_event_signatures_cache: dict[
        tuple[TreePath, FacetKind | None],
        tuple[PrefixMigrationEventSignature, ...],
    ] = {}

    def _projection_events_for(
        address: LegalAddress,
    ) -> tuple[MigrationEvent, ...]:
        cached = projection_events_cache.get(address)
        if cached is not None:
            return cached
        excluded = materialized_signatures_by_source_address.get(address)
        if not excluded:
            projection_events_cache[address] = migration_events
            return migration_events
        projected = tuple(
            event
            for event in migration_events
            if not (
                event.from_address == address
                and _migration_event_signature(event) in excluded
            )
        )
        projection_events_cache[address] = projected
        return projected

    def _projection_event_signatures_for(
        address: LegalAddress,
    ) -> tuple[PrefixMigrationEventSignature, ...]:
        identity = (address.path, address.special)
        cached = projection_event_signatures_cache.get(identity)
        if cached is not None:
            return cached
        excluded = materialized_signatures_by_source_identity.get(identity)
        if not excluded:
            projection_event_signatures_cache[identity] = migration_event_signatures
            return migration_event_signatures
        projected = tuple(
            signature
            for signature in migration_event_signatures
            if signature not in excluded
        )
        projection_event_signatures_cache[identity] = projected
        return projected
    expired_temporary_destination_handoffs = tuple(
        proof
        for event in migration_events
        if (
            proof := prove_exact_expired_temporary_destination_handoff(
                timelines,
                event,
                as_of_date=as_of_date,
            )
        )
        is not None
    )
    renumber_events = tuple(
        event for event in migration_events if event.kind == "renumber"
    )
    renumber_events_with_effective = tuple(
        event for event in renumber_events if event.effective
    )
    renumber_events_by_source_path: dict[
        tuple[str | None, TreePath], tuple[MigrationEvent, ...]
    ] = {}
    if address_prefix_matches is _default_address_prefix_matches:
        grouped_renumber_events: dict[
            tuple[str | None, TreePath], list[MigrationEvent]
        ] = {}
        for event in renumber_events:
            grouped_renumber_events.setdefault(
                (event.from_address.root, event.from_address.path),
                [],
            ).append(event)
        renumber_events_by_source_path = {
            key: tuple(events)
            for key, events in grouped_renumber_events.items()
        }

    def _renumber_candidates_for_address(
        address: LegalAddress,
    ) -> tuple[MigrationEvent, ...]:
        if not renumber_events_by_source_path:
            return renumber_events
        candidates: list[MigrationEvent] = []
        for depth in range(len(address.path) + 1):
            candidates.extend(
                renumber_events_by_source_path[
                    (address.root, address.path[:depth])
                ]
                if (address.root, address.path[:depth]) in renumber_events_by_source_path
                else ()
            )
        return tuple(candidates)

    renumber_events_by_effective: dict[str, tuple[MigrationEvent, ...]] = {}
    renumber_events_before_effective: dict[str, tuple[MigrationEvent, ...]] = {}
    wave_plan_cache: PrefixMigrationWavePlanMemo = {}
    native_boundary_signatures: dict[str, tuple[PrefixMigrationEventSignature, ...]] = {}
    native_boundary_events: dict[str, tuple[MigrationEvent, ...]] = {}

    def _signatures_after_native_boundary(
        native_boundary: str,
    ) -> tuple[PrefixMigrationEventSignature, ...]:
        cached = native_boundary_signatures.get(native_boundary)
        if cached is not None:
            return cached
        filtered = tuple(
            event_signature
            for event_signature in migration_event_signatures
            if native_boundary
            and event_signature.effective
            and event_signature.effective > native_boundary
        )
        native_boundary_signatures[native_boundary] = filtered
        return filtered

    def _events_after_native_boundary(
        native_boundary: str,
    ) -> tuple[MigrationEvent, ...]:
        cached = native_boundary_events.get(native_boundary)
        if cached is not None:
            return cached
        filtered = tuple(
            event
            for event in migration_events
            if native_boundary and event.effective and event.effective > native_boundary
        )
        native_boundary_events[native_boundary] = filtered
        return filtered

    def _renumber_events_at_effective(effective: str) -> tuple[MigrationEvent, ...]:
        cached = renumber_events_by_effective.get(effective)
        if cached is not None:
            return cached
        filtered = tuple(
            event for event in renumber_events_with_effective if event.effective == effective
        )
        renumber_events_by_effective[effective] = filtered
        return filtered

    def _renumber_events_before_effective(effective: str) -> tuple[MigrationEvent, ...]:
        cached = renumber_events_before_effective.get(effective)
        if cached is not None:
            return cached
        filtered = tuple(
            event for event in renumber_events_with_effective if event.effective < effective
        )
        renumber_events_before_effective[effective] = filtered
        return filtered

    def _current_address_after_prefix_migrations(
        address: LegalAddress,
        events: tuple[MigrationEvent, ...],
        event_signatures: tuple[PrefixMigrationEventSignature, ...],
        *,
        not_before: str = "",
    ) -> LegalAddress:
        if current_address_with_prefix_migration_signatures_fn is not None:
            return current_address_with_prefix_migration_signatures_fn(
                address,
                event_signatures,
                as_of_date,
                not_before,
                wave_plan_cache,
            )
        return current_address_with_prefix_migrations_fn(address, events, as_of_date)

    def _has_prior_incoming_migration_prefix(
        address: LegalAddress,
        *,
        before_effective: str,
    ) -> bool:
        return any(
            address_prefix_matches(address, prior_event.to_address)
            and _address_identity_prefix_matches(address, prior_event.to_address)
            for prior_event in _renumber_events_before_effective(before_effective)
        )

    def _has_same_wave_incoming_migration_prefix(
        address: LegalAddress,
        *,
        at_effective: str,
    ) -> bool:
        return any(
            address_prefix_matches(address, event.to_address)
            and _address_identity_prefix_matches(address, event.to_address)
            for event in _renumber_events_at_effective(at_effective)
        )

    def _has_same_wave_incoming_to_source_prefix(
        source_prefix: LegalAddress,
        *,
        at_effective: str,
    ) -> bool:
        return any(
            event.to_address == source_prefix
            for event in _renumber_events_at_effective(at_effective)
        )

    def _source_prefix_has_native_rebirth(
        source_address: LegalAddress,
        *,
        at_effective: str,
    ) -> bool:
        source_timeline = timelines.get(source_address)
        if source_timeline is None:
            return False
        return (
            any(version.effective < at_effective for version in source_timeline.versions)
            and any(version.effective >= at_effective for version in source_timeline.versions)
        )

    def _split_versions_at_native_renumber_boundary(
        address: LegalAddress,
        versions: list[ProvisionVersion],
        *,
        after_effective: str = "",
    ) -> list[TimelineSplitBucket]:
        if (
            renumber_source_prefix_may_match_fn is not None
            and not renumber_source_prefix_may_match_fn(address)
        ):
            return [TimelineSplitBucket(address=address, versions=tuple(versions), force_native=False)]
        timeline = ProvisionTimeline(address=address, versions=versions)
        matching_renumbers = [
            MigrationBoundary(event=event, effective=effective)
            for event in _renumber_candidates_for_address(address)
            if address_prefix_matches(address, event.from_address)
            and _address_identity_prefix_matches(address, event.from_address)
            and (effective := _migration_effective_from_timeline(event, timeline))
            and (
                not after_effective
                or effective > after_effective
            )
        ]
        if not matching_renumbers:
            return [TimelineSplitBucket(address=address, versions=tuple(versions), force_native=False)]
        # A same-label slot can be vacated and re-occupied across the statute's
        # life: an outgoing renumber frees the label, and a later wave authors a
        # brand-new container into the freed slot. Renumbers enacted before this
        # lineage's own content existed relabeled a *prior* occupant of the
        # slot, so they must not anchor this lineage's boundary (otherwise the
        # newly-born container inherits the prior occupant's forward renumber
        # chain and is relocated off its freed label). Anchor on the first
        # matching renumber at or after the lineage's birth. Birth is the
        # earliest *enacted* date, not effective: a delayed-commencement version
        # (enacted early, effective late) already existed when an intervening
        # renumber took effect and must still follow it, so anchoring on
        # effective would wrongly treat delayed sections as freshly born.
        lineage_birth = min(
            (version.enacted for version in versions if version.enacted),
            default="",
        )
        renumbers_from_birth = [
            boundary
            for boundary in matching_renumbers
            if not lineage_birth or boundary.effective >= lineage_birth
        ]
        boundary_renumbers = renumbers_from_birth or matching_renumbers
        boundary = min(
            boundary_renumbers,
            key=lambda item: (item.effective, migration_event_sort_key(item.event)),
        )
        event = boundary.event
        boundary_effective = boundary.effective
        before_versions = [version for version in versions if version.effective < boundary_effective]
        native_versions = [version for version in versions if version.effective >= boundary_effective]
        def _tail_after_boundary(
            *,
            first_force_native: bool,
        ) -> list[TimelineSplitBucket]:
            """Split later same-label rebirths without reusing this boundary."""
            tail = _split_versions_at_native_renumber_boundary(
                address,
                native_versions,
                after_effective=boundary_effective,
            )
            if not tail:
                return []
            first_bucket: TimelineSplitBucket = tail[0]
            return [
                dc_replace(
                    first_bucket,
                    force_native=first_force_native,
                    native_boundary=(
                        boundary_effective if first_force_native else ""
                    ),
                ),
                *tail[1:],
            ]
        if before_versions and not native_versions:
            return [TimelineSplitBucket(address=address, versions=tuple(versions), force_native=False)]
        if native_versions and not before_versions:
            same_wave_incoming = _has_same_wave_incoming_migration_prefix(
                address,
                at_effective=boundary_effective,
            )
            same_wave_incoming_to_source_prefix = _has_same_wave_incoming_to_source_prefix(
                event.from_address,
                at_effective=boundary_effective,
            )
            force_native = (
                _has_prior_incoming_migration_prefix(
                    address,
                    before_effective=boundary_effective,
                )
                or same_wave_incoming_to_source_prefix
                or (
                    not same_wave_incoming
                    and _source_prefix_has_native_rebirth(
                        event.from_address,
                        at_effective=boundary_effective,
                    )
                )
            )
            if force_native:
                return _tail_after_boundary(first_force_native=True)
            later = _tail_after_boundary(first_force_native=False)
            if len(later) > 1:
                return later
            return [
                TimelineSplitBucket(
                    address=address,
                    versions=tuple(versions),
                    force_native=False,
                )
            ]
        buckets: list[TimelineSplitBucket] = []
        if before_versions:
            buckets.append(TimelineSplitBucket(address=address, versions=tuple(before_versions), force_native=False))
        if native_versions:
            buckets.extend(_tail_after_boundary(first_force_native=True))
        return buckets

    entries: list[RekeyTimelineEntry] = []
    for address, timeline in timelines.items():
        split_buckets = _split_versions_at_native_renumber_boundary(address, list(timeline.versions))
        for bucket in split_buckets:
            projection_events = _projection_events_for(bucket.address)
            projection_event_signatures = _projection_event_signatures_for(bucket.address)
            migrated_address = (
                _current_address_after_prefix_migrations(
                    bucket.address,
                    (
                        ()
                        if current_address_with_prefix_migration_signatures_fn is not None
                        else _events_after_native_boundary(bucket.native_boundary)
                    ),
                    _signatures_after_native_boundary(bucket.native_boundary),
                    not_before=bucket.native_boundary,
                )
                if bucket.force_native
                else _current_address_after_prefix_migrations(
                    bucket.address,
                    projection_events,
                    projection_event_signatures,
                )
            )
            entries.append(
                RekeyTimelineEntry(
                    is_native_lineage=bucket.force_native or migrated_address == bucket.address,
                    source_address=bucket.address,
                    migrated_address=migrated_address,
                    timeline=ProvisionTimeline(address=bucket.address, versions=bucket.versions),
                )
            )
    native_addresses = {
        entry.migrated_address
        for entry in entries
        if entry.is_native_lineage
    }

    def _has_exact_expired_temporary_destination_handoff(
        entry: RekeyTimelineEntry,
    ) -> bool:
        matching_proofs = tuple(
            proof
            for proof in expired_temporary_destination_handoffs
            if (
                proof.event.from_address == entry.source_address
                and proof.destination_address == entry.migrated_address
                and all(
                    version.effective < proof.event.effective
                    for version in entry.timeline.versions
                )
            )
        )
        return len(matching_proofs) == 1

    migrated_descendant_prefix_paths = {
        entry.migrated_address.path[:prefix_len]
        for entry in entries
        for prefix_len in range(1, len(entry.migrated_address.path))
    }
    migrated_prefix_addresses = {
        outer.migrated_address
        for outer in entries
        if outer.migrated_address.path in migrated_descendant_prefix_paths
    }
    rekeyed: dict[LegalAddress, ProvisionTimeline] = {}
    rejected: list[RejectedItem[MigrationRekeySkip]] = []

    def _reject_skipped_timeline() -> None:
        rejected.append(
            RejectedItem(
                item=MigrationRekeySkip(
                    source_address=address,
                    migrated_address=migrated_address,
                    timeline=timeline,
                    version=None,
                ),
                reason=(
                    "migration rekey omitted a timeline whose migrated address "
                    "is an existing native lineage with a different leaf label"
                ),
                reason_code="migration_rekey_native_leaf_mismatch",
            )
        )

    def _reject_skipped_version(
        version: ProvisionVersion,
        *,
        reason_code: str,
        reason: str,
    ) -> None:
        rejected.append(
            RejectedItem(
                item=MigrationRekeySkip(
                    source_address=address,
                    migrated_address=migrated_address,
                    timeline=timeline,
                    version=version,
                ),
                reason=reason,
                reason_code=reason_code,
            )
        )

    for entry in sorted(
        entries,
        key=lambda item: (
            0 if not item.is_native_lineage else 1,
            legal_address_sort_key(item.migrated_address),
            legal_address_sort_key(item.source_address),
        ),
    ):
        address = entry.source_address
        migrated_address = entry.migrated_address
        timeline = entry.timeline
        source_leaf_label = address.path[-1][1] if address.path else ""
        destination_leaf_label = migrated_address.path[-1][1] if migrated_address.path else ""
        preserve_migrated_history = source_leaf_label == destination_leaf_label
        exact_expired_destination_handoff = (
            _has_exact_expired_temporary_destination_handoff(entry)
        )
        migrated_versions = list(timeline.versions)
        if migrated_address != address:
            migrated_versions = [
                retarget_version_content_fn(version, migrated_address)
                for version in timeline.versions
            ]
        bucket = rekeyed.get(migrated_address)
        if bucket is None:
            if (
                migrated_address != address
                and migrated_address in native_addresses
                and migrated_address not in migrated_prefix_addresses
                and not preserve_migrated_history
                and not exact_expired_destination_handoff
            ):
                _reject_skipped_timeline()
                continue
            rekeyed[migrated_address] = ProvisionTimeline(
                address=migrated_address,
                versions=migrated_versions,
            )
            continue
        if (
            migrated_address != address
            and migrated_address in native_addresses
            and migrated_address not in migrated_prefix_addresses
            and not preserve_migrated_history
            and not exact_expired_destination_handoff
        ):
            _reject_skipped_timeline()
            continue
        existing_version_keys = {
            _provision_version_merge_identity(version) for version in bucket.versions
        }
        merged_versions: list[ProvisionVersion] = list(bucket.versions)
        for version in migrated_versions:
            if version.content is None and any(
                existing_version.content is not None
                and existing_version.effective == version.effective
                and existing_version.enacted == version.enacted
                for existing_version in bucket.versions
            ):
                _reject_skipped_version(
                    version,
                    reason_code="migration_rekey_contentless_shadowed",
                    reason=(
                        "migration rekey omitted a content-less version shadowed "
                        "by a content version at the same effective and enacted dates"
                    ),
                )
                continue
            version_key = _provision_version_merge_identity(version)
            if version_key in existing_version_keys:
                _reject_skipped_version(
                    version,
                    reason_code="migration_rekey_duplicate_content_hash",
                    reason=(
                        "migration rekey omitted a version whose effective date, "
                        "enacted date, expiry, source provenance, content hash, "
                        "structural materialization, applicability, sequence, "
                        "origin, ownership, and temporary or permanent status "
                        "were already in the destination bucket"
                    ),
                )
                continue
            merged_versions.append(version)
            existing_version_keys.add(version_key)
        if merge_bucket_cleanup_fn is not None:
            cleanup_account = merge_bucket_cleanup_fn(list(merged_versions))
            merged_versions = _apply_merge_bucket_cleanup_account(
                merged_versions,
                cleanup_account,
                rejected=rejected,
                source_address=address,
                migrated_address=migrated_address,
                timeline=timeline,
            )
        existing_timeline: ProvisionTimeline = bucket
        rekeyed[migrated_address] = dc_replace(
            existing_timeline, versions=tuple(merged_versions)
        )
    for timeline_address, timeline in list(rekeyed.items()):
        rekeyed[timeline_address] = dc_replace(
            timeline,
            versions=tuple(sorted(timeline.versions, key=lambda v: (v.effective, v.enacted))),
        )
    return RekeyedTimelines(rekeyed, tuple(rejected))


def _lineage_occurrence_waves(
    migration_events: tuple[MigrationEvent, ...],
    *,
    as_of_date: str,
) -> tuple[tuple[str, tuple[MigrationEvent, ...]], ...]:
    """Group migration events into simultaneous waves ordered by effective date.

    One effective date is one wave, including events from different sources.
    Source statute and event id do not split or order the wave.
    """

    waves: dict[str, list[MigrationEvent]] = {}
    for event in migration_events:
        if as_of_date and event.effective and event.effective > as_of_date:
            continue
        waves.setdefault(event.effective, []).append(event)
    return tuple(
        (effective, tuple(wave_events))
        for effective, wave_events in sorted(waves.items())
    )


def _same_wave_successor(
    origin: LegalAddress,
    wave: tuple[MigrationEvent, ...],
    *,
    address_prefix_matches: Callable[[LegalAddress, LegalAddress], bool],
) -> LineageSegment | None:
    """Project one occupant through simultaneously named source-frame changes."""

    def _matches(address: LegalAddress, prefix: LegalAddress) -> bool:
        return address_prefix_matches(address, prefix) and _address_identity_prefix_matches(address, prefix)

    # A same-depth sibling move cannot capture an arriving occupant. We only
    # reconsider strict ancestor frames after an explicitly addressed move.
    moving: list[tuple[MigrationEvent, LegalAddress]] = []
    for event in wave:
        if not _matches(origin, event.from_address):
            continue
        successor = replace_address_prefix(origin, event.from_address, event.to_address)
        if successor != origin:
            moving.append((event, successor))
    if not moving:
        return None
    if len(moving) == 1:
        (event, destination), = moving
        if len(wave) == 1 or len(event.from_address.path) <= 1:
            return LineageSegment(from_address=origin, to_address=destination, event=event)
    maximum_depth = max(len(event.from_address.path) for event, _ in moving)
    specific = tuple((event, address) for event, address in moving if len(event.from_address.path) == maximum_depth)
    primary, first = min(specific, key=lambda pair: migration_event_sort_key(pair[0]))
    initial_alternatives = {address for _, address in moving}
    frame_source = primary.source_statute if all(
        event.source_statute == primary.source_statute and event.kind in {"renumber", "move"}
        for event, _ in specific
    ) else ""

    def _in_source_frame(event: MigrationEvent) -> bool:
        return (
            bool(primary.effective and frame_source)
            and event.source_statute == frame_source
            and event.kind in {"renumber", "move"}
        )

    def _reject(alternatives: set[LegalAddress]) -> None:
        rendered = ", ".join(sorted(str(address) for address in alternatives))
        when = f" at {primary.effective}" if primary.effective else ""
        raise LineageBranchAmbiguityError(
            f"{LineageBranchAmbiguityError.diagnostic_id}: same-time "
            f"migration occupants of {origin} disagree{when}: {rendered}"
        )

    if len(initial_alternatives) > 1 and any(
        address != first
        and (len(event.from_address.path) >= maximum_depth or not _in_source_frame(event))
        for event, address in moving
    ):
        _reject(initial_alternatives)

    # A descendant arrival can expose another enclosing source frame at each
    # strictly shallower depth. Siblings at a depth already visited cannot
    # capture the arrival.
    ancestors: dict[int, list[MigrationEvent]] = {}
    for event in wave:
        source = event.from_address
        depth = len(source.path)
        if 0 < depth < maximum_depth:
            ancestors.setdefault(depth, []).append(event)
    current = first
    visited = [origin, first]
    enclosing_events: list[MigrationEvent] = []
    for depth in sorted(ancestors, reverse=True):
        successors: dict[LegalAddress, list[MigrationEvent]] = {}
        independent_successors: set[LegalAddress] = set()
        for event in ancestors[depth]:
            source = event.from_address
            if not _matches(current, source):
                continue
            successor = replace_address_prefix(current, source, event.to_address)
            if successor == current:
                continue
            if not _in_source_frame(event):
                if len(initial_alternatives) == 1 and _matches(origin, source):
                    # An independently witnessed route to the same destination
                    # supplies corroboration, not another edge to apply.
                    continue
                independent_successors.add(successor)
            else:
                successors.setdefault(successor, []).append(event)
        if independent_successors:
            _reject(independent_successors | successors.keys() | {current})
        if len(successors) > 1:
            _reject(set(successors))
        if successors:
            current, witnesses = next(iter(successors.items()))
            if current in visited:
                cycle_start = visited.index(current)
                raise LineageCycleError(tuple(visited[cycle_start:]) + (current,))
            visited.append(current)
            enclosing_events.append(min(witnesses, key=migration_event_sort_key))
    return LineageSegment(
        from_address=origin, to_address=current, event=primary, enclosing_events=tuple(enclosing_events),
    )


def lineage_segments(
    original_address: LegalAddress,
    migration_events: tuple[MigrationEvent, ...],
    *,
    as_of_date: str = "",
    address_prefix_matches: Callable[[LegalAddress, LegalAddress], bool],
) -> tuple[LineageSegment, ...]:
    """Return occupancy segments from ordered migration occurrences.

    A provision follows an event only after it occupies that event's source.
    An earlier move of the destination is a previous occupant and is not
    continued. Same-time edges are one wave matched against the pre-wave
    address: a shift or swap does not apply the next edge to the address
    just entered. A later return to an address already used is kept.
    A dated, single-act descendant move may compose with the act's enclosing
    source-frame changes. Competing successors are a branch residual.
    """

    segments = [LineageSegment(from_address=original_address, to_address=original_address)]
    current = original_address
    for _, wave in _lineage_occurrence_waves(
        migration_events,
        as_of_date=as_of_date,
    ):
        successor = _same_wave_successor(current, wave, address_prefix_matches=address_prefix_matches)
        if successor is None:
            continue
        segments.append(successor)
        current = successor.to_address
    return tuple(segments)


def lineage_address_chain(
    original_address: LegalAddress,
    migration_events: tuple[MigrationEvent, ...],
    *,
    as_of_date: str = "",
    address_prefix_matches: Callable[[LegalAddress, LegalAddress], bool],
) -> tuple[LegalAddress, ...]:
    """Return the address chain from the original address to the resolved one."""
    return tuple(
        segment.to_address
        for segment in lineage_segments(
            original_address,
            migration_events,
            as_of_date=as_of_date,
            address_prefix_matches=address_prefix_matches,
        )
    )


def provision_lineage(
    timelines: Mapping[LegalAddress, ProvisionTimeline],
    address: LegalAddress,
    *,
    migration_events: tuple[MigrationEvent, ...] = (),
    as_of_date: str = "",
    lineage_segments_fn: Callable[..., tuple[LineageSegment, ...]],
) -> list[ProvisionVersion]:
    """Return address-segment-clipped version history, oldest first."""

    def _through_as_of(version: ProvisionVersion) -> bool:
        return not as_of_date or version.effective <= as_of_date

    def _belongs_to_window(
        version: ProvisionVersion,
        window: _LineageOccupancyWindow,
    ) -> bool:
        if not _through_as_of(version):
            return False
        incoming = window.incoming_event
        outgoing = window.outgoing_event
        if (
            incoming is not None
            and outgoing is not None
            and incoming.effective
            and incoming.effective == outgoing.effective
        ):
            return version.effective == incoming.effective
        if (
            incoming is not None
            and incoming.effective
            and version.effective < incoming.effective
        ):
            return False
        if outgoing is None or not outgoing.effective:
            return True
        if version.effective < outgoing.effective:
            return True
        if version.effective > outgoing.effective:
            return False
        return (
            version.content is None
        )

    if migration_events:
        segments = lineage_segments_fn(
            address,
            migration_events,
            as_of_date=as_of_date,
        )
        transitions = tuple(
            segment
            for segment in segments
            if segment.event is not None
        )
        transition_events = tuple(
            segment.event
            for segment in transitions
            if segment.event is not None
        )
        if any(not event.effective for event in transition_events):
            raise UndatedLineageBoundaryError(
                f"{UndatedLineageBoundaryError.diagnostic_id}: provision lineage "
                "cannot clip an undated migration boundary"
            )
        transition_dates = tuple(event.effective for event in transition_events)
        if any(
            later < earlier
            for earlier, later in zip(
                transition_dates[:-1],
                transition_dates[1:],
                strict=True,
            )
        ):
            raise NonMonotoneLineageChainError(
                f"{NonMonotoneLineageChainError.diagnostic_id}: provision lineage "
                "migration boundaries regress in effective time"
            )
        lineage_addresses = tuple(segment.to_address for segment in segments)
        windows = tuple(
            _LineageOccupancyWindow(
                address=lineage_address,
                incoming_event=(
                    transitions[index - 1].event if index > 0 else None
                ),
                outgoing_event=(
                    transitions[index].event
                    if index < len(transitions)
                    else None
                ),
            )
            for index, lineage_address in enumerate(lineage_addresses)
        )
        versions: list[ProvisionVersion] = []
        for window in windows:
            tl = timelines.get(window.address)
            if tl is None:
                continue
            versions.extend(
                version
                for version in tl.versions
                if _belongs_to_window(version, window)
            )
        return versions
    tl = timelines.get(address)
    if tl is None:
        return []
    return [version for version in tl.versions if _through_as_of(version)]


def diff_statute(
    timelines: Mapping[LegalAddress, ProvisionTimeline],
    date1: str,
    date2: str,
    *,
    select_active_version_ex_fn: Callable[[ProvisionTimeline, str], _SelectionResult],
) -> dict[LegalAddress, tuple[ProvisionVersion | None, ProvisionVersion | None]]:
    """Find all provisions that changed between two dates."""
    changed: dict[LegalAddress, tuple[ProvisionVersion | None, ProvisionVersion | None]] = {}
    for addr, tl in timelines.items():
        v1 = select_active_version_ex_fn(tl, date1).version
        v2 = select_active_version_ex_fn(tl, date2).version
        if v1 is not v2:
            changed[addr] = (v1, v2)
    return changed


def affecting_acts(
    timelines: Mapping[LegalAddress, ProvisionTimeline],
    address: LegalAddress,
) -> list[str]:
    """Return statute_ids of all acts that affected a given provision."""
    tl = timelines.get(address)
    if tl is None:
        return []
    result = []
    for version in tl.versions:
        if version.source and version.source.statute_id:
            sid = version.source.statute_id
            if sid not in result:
                result.append(sid)
    return result


def modified_by_act(
    timelines: Mapping[LegalAddress, ProvisionTimeline],
    source_statute_id: str,
) -> list[LegalAddress]:
    """Return all addresses with at least one version sourced from source_statute_id."""
    result: list[LegalAddress] = []
    for address, tl in timelines.items():
        for version in tl.versions:
            if version.source and version.source.statute_id == source_statute_id:
                result.append(address)
                break
    return sorted(result, key=legal_address_sort_key)
