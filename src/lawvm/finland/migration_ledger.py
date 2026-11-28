"""Append-only ledger for address-migration events during Finland replay.

Records renumber and move operations as typed ``MigrationEvent`` instances,
enabling lineage queries and address-chain resolution after replay completes.

The ledger is a simple accumulator — it does not mutate replay state itself.
Callers (apply_typed_dispatch.py) record events at the point where relabel/move
tree surgery succeeds, and the finished ledger is surfaced through the
``CanonicalBundle.migration_events`` slot.
"""

from collections.abc import Iterable
from dataclasses import replace as dc_replace
from functools import lru_cache

from lawvm.core.ir import LegalAddress, LegalOperation
from lawvm.core.mutation_boundary import TreePath
from lawvm.core.provenance import MigrationEvent
from lawvm.core.timeline import current_address_from_migration_events
from lawvm.core.timeline_lineage import (
    PrefixMigrationEventSignature,
    PrefixMigrationWavePlanMemo,
    current_address_with_prefix_migrations_from_event_signatures as _core_prefix_migration_signatures,
)
from lawvm.core.timeline_lineage import prefix_migration_event_signatures
from lawvm.core.tree_ops import normalized_label_key
from lawvm.finland.helpers import _norm_num_token
from lawvm.finland.ops import AmendmentOp, ResolvedOp

_NUMERIC_ADDRESS_KINDS = frozenset({"part", "chapter", "section", "subsection"})
_ITEM_ADDRESS_KINDS = frozenset({"item", "paragraph", "subparagraph"})


def _normalize_migration_label(kind: str, label: str) -> str:
    if kind in _NUMERIC_ADDRESS_KINDS:
        return _norm_num_token(label)
    if kind in _ITEM_ADDRESS_KINDS:
        return normalized_label_key(label)
    return normalized_label_key(label)


@lru_cache(maxsize=65536)
def normalize_address_path(path: TreePath) -> TreePath:
    """Normalize address labels for Finland migration-wave matching.

    Numeric structural labels accept Roman/Arabic equivalence, but ``kohta``
    labels do not: Finnish item labels can be plain letters such as ``i``.
    Treating every path label as a numeric token silently retargets ``i kohta``
    to ``1 kohta``.
    """
    return tuple(
        (kind, _normalize_migration_label(kind, label))
        for kind, label in path
        if label
    )


@lru_cache(maxsize=65536)
def _normalize_address(address: LegalAddress) -> LegalAddress:
    return LegalAddress(
        path=normalize_address_path(address.path),
        special=address.special,
        ordinals=address.ordinals,
        root=address.root,
    )


@lru_cache(maxsize=1024)
def _normalized_prefix_event_signatures(
    migration_event_signatures: tuple[PrefixMigrationEventSignature, ...],
) -> tuple[PrefixMigrationEventSignature, ...]:
    return tuple(
        PrefixMigrationEventSignature(
            event_id=event_signature.event_id,
            kind=event_signature.kind,
            from_path=normalize_address_path(event_signature.from_path),
            from_special=event_signature.from_special,
            from_ordinals=event_signature.from_ordinals,
            from_root=event_signature.from_root,
            to_path=normalize_address_path(event_signature.to_path),
            to_special=event_signature.to_special,
            to_ordinals=event_signature.to_ordinals,
            to_root=event_signature.to_root,
            effective=event_signature.effective,
            source_statute=event_signature.source_statute,
        )
        for event_signature in migration_event_signatures
    )


@lru_cache(maxsize=1024)
def _prefix_source_paths_from_event_signatures(
    migration_event_signatures: tuple[PrefixMigrationEventSignature, ...],
    as_of_date: str,
    not_before: str,
) -> frozenset[TreePath]:
    return frozenset(
        normalize_address_path(event_signature.from_path)
        for event_signature in migration_event_signatures
        if event_signature.from_path
        and not (as_of_date and event_signature.effective and event_signature.effective > as_of_date)
        and not (not_before and event_signature.effective and event_signature.effective < not_before)
    )


def _address_may_match_prefix_source(
    normalized_address: LegalAddress,
    source_paths: frozenset[TreePath],
) -> bool:
    if not source_paths:
        return False
    path = normalized_address.path
    return any(path[:depth] in source_paths for depth in range(1, len(path) + 1))


def _unmigrated_normalized_address_result(
    original_address: LegalAddress,
    normalized_address: LegalAddress,
) -> LegalAddress:
    if len(normalized_address.path) == len(original_address.path):
        return normalized_address
    return original_address


def migration_lower_bound_for_op(op: AmendmentOp | ResolvedOp) -> str:
    """Lower-bound enactment date for following prefix migrations of *op*'s address.

    Returns the op source's *enacted* date, used as ``not_before`` so the
    address does not inherit renumber/move waves that predate its content
    lineage (slot reuse / container rebirth). The anchor is the enactment date,
    not the effective/commencement date: a section's content lineage begins when
    it is enacted, and any renumber/move enacted-or-later applies to it even if
    the section's own commencement is delayed. Anchoring on the (possibly later)
    commencement date would wrongly drop relabels that land between enactment and
    a delayed commencement — e.g. a section enacted 2018, recodified 2019, that
    only commences 2020 must still follow the 2019 relabel. Falls back to the
    source effective date, then the raw legal-op source. Empty string disables
    the bound (legacy behaviour) when no date is recoverable.
    """
    if isinstance(op, ResolvedOp):
        resolved_source = op.resolved_op_source
        if resolved_source is None:
            return ""
        enacted = resolved_source.enacted or ""
        if enacted:
            return enacted
        effective = resolved_source.effective or ""
        if effective:
            return effective
        return ""

    if type(op) is not AmendmentOp:
        raise TypeError(
            "migration_lower_bound_for_op requires AmendmentOp or ResolvedOp"
        )
    op_lo: LegalOperation | None = op.lo
    if op_lo is None or op_lo.source is None:
        return ""
    lo_source = op_lo.source
    enacted = lo_source.enacted or ""
    if enacted:
        return enacted
    return lo_source.effective or ""


def current_address_with_prefix_migrations_from_events(
    original_address: LegalAddress,
    migration_events: tuple[MigrationEvent, ...],
    as_of_date: str = "",
    not_before: str = "",
) -> LegalAddress:
    """Finland wrapper over the shared prefix/wave migration resolver.

    When a migration applies, the resolved (normalized) address is returned.
    When none applies the original address is preserved, except for a pure
    label canonicalization (Roman/Arabic equivalence) that leaves the path
    shape unchanged: a provision already sitting at its current address —
    including one born directly into a recodified container labelled with a
    Roman numeral — must key onto the same canonical address as a provision
    that migrates there, otherwise the two lineages split across a Roman/Arabic
    label mismatch (``part:I`` vs ``part:1``) and the destination occupant is
    duplicated instead of merged. Path-reshaping normalizations (e.g. dropping
    an empty ``hcontainer`` wrapper) are not applied to an unmigrated address.
    """
    return current_address_with_prefix_migrations_from_event_signatures(
        original_address,
        prefix_migration_event_signatures(migration_events),
        as_of_date=as_of_date,
        not_before=not_before,
    )


def current_address_with_prefix_migrations_from_event_signatures(
    original_address: LegalAddress,
    migration_event_signatures: tuple[PrefixMigrationEventSignature, ...],
    as_of_date: str = "",
    not_before: str = "",
    wave_plans: PrefixMigrationWavePlanMemo | None = None,
) -> LegalAddress:
    """Finland wrapper over precomputed shared prefix migration signatures."""
    normalized_original = _normalize_address(original_address)
    normalized_event_signatures = _normalized_prefix_event_signatures(
        migration_event_signatures
    )
    source_paths = _prefix_source_paths_from_event_signatures(
        normalized_event_signatures,
        as_of_date,
        not_before,
    )
    if not _address_may_match_prefix_source(normalized_original, source_paths):
        return _unmigrated_normalized_address_result(original_address, normalized_original)
    migrated = _core_prefix_migration_signatures(
        normalized_original,
        normalized_event_signatures,
        as_of_date=as_of_date,
        not_before=not_before,
        wave_plans=wave_plans,
    )
    if migrated == normalized_original:
        return _unmigrated_normalized_address_result(original_address, normalized_original)
    return migrated


class MigrationLedger:
    """Accumulates MigrationEvent objects during replay.

    Thread-safety: not thread-safe.  Designed for single-threaded replay where
    one amendment-at-a-time application is the norm.
    """

    __slots__ = (
        "_events",
        "_failed_attempt_events",
        "_prefix_cache",
        "_prefix_signature_cache",
        "_prefix_source_paths_cache",
    )

    def __init__(self, events: Iterable[MigrationEvent] = ()) -> None:
        self._events: list[MigrationEvent] = list(events)
        self._failed_attempt_events: list[MigrationEvent] = []
        self._prefix_cache: dict[tuple[LegalAddress, str, str], LegalAddress] = {}
        self._prefix_signature_cache: tuple[PrefixMigrationEventSignature, ...] | None = None
        self._prefix_source_paths_cache: frozenset[TreePath] | None = None

    # ------------------------------------------------------------------
    # Recording
    # ------------------------------------------------------------------

    @staticmethod
    def _make_event_id(
        source_statute: str,
        from_address: LegalAddress,
        to_address: LegalAddress,
        identity_discriminator: str = "",
    ) -> str:
        """Deterministic event ID with an optional intrinsic occurrence key."""
        base = f"mig:{source_statute}:{from_address}\u2192{to_address}"
        return (
            f"{base}:owner:{identity_discriminator}"
            if identity_discriminator
            else base
        )

    def record_renumber(
        self,
        from_addr: LegalAddress,
        to_addr: LegalAddress,
        effective: str = "",
        source_statute: str = "",
        *,
        witness: object | None = None,
        identity_discriminator: str = "",
    ) -> MigrationEvent:
        """Record a renumber (relabel-in-place) migration event."""
        normalized_from = _normalize_address(from_addr)
        normalized_to = _normalize_address(to_addr)
        event = MigrationEvent(
            event_id=self._make_event_id(
                source_statute,
                normalized_from,
                normalized_to,
                identity_discriminator,
            ),
            kind="renumber",
            from_address=normalized_from,
            to_address=normalized_to,
            effective=effective,
            source_statute=source_statute,
            witness=witness,
        )
        self._events.append(event)
        self._prefix_cache.clear()
        self._prefix_signature_cache = None
        self._prefix_source_paths_cache = None
        return event

    def record_move(
        self,
        from_addr: LegalAddress,
        to_addr: LegalAddress,
        effective: str = "",
        source_statute: str = "",
        *,
        witness: object | None = None,
        identity_discriminator: str = "",
    ) -> MigrationEvent:
        """Record a move (cross-parent transfer) migration event.

        ``identity_discriminator`` is an explicit occurrence/owner key for
        repeated same-source/same-destination moves.  Leaving it empty
        preserves the historical id format; when the producer has a source
        witness that distinguishes two otherwise equal moves it must pass that
        discriminator rather than relying on append order.
        """
        normalized_from = _normalize_address(from_addr)
        normalized_to = _normalize_address(to_addr)
        event = MigrationEvent(
            event_id=self._make_event_id(
                source_statute,
                normalized_from,
                normalized_to,
                identity_discriminator,
            ),
            kind="move",
            from_address=normalized_from,
            to_address=normalized_to,
            effective=effective,
            source_statute=source_statute,
            witness=witness,
        )
        self._events.append(event)
        self._prefix_cache.clear()
        self._prefix_signature_cache = None
        self._prefix_source_paths_cache = None
        return event

    def bind_timeline_operation_sequence(
        self,
        event_id: str,
        operation_sequence: int,
    ) -> MigrationEvent:
        """Bind an emitted timeline sequence to one already-recorded event.

        FI's recovery recognizer has a local source-operation sequence, while
        the timeline exporter assigns the canonical emitted operation sequence
        from the landed apply evidence.  They are different identity axes and
        must not be compared as if they were interchangeable.  The apply seam
        calls this method once the landed evidence has assigned its sequence;
        the resulting witness is then consumed by PIT suffix-wave projection.

        This is evidence/lineage bookkeeping only.  It never changes the
        migration endpoints or grants replay authority.
        """
        if type(operation_sequence) is not int or operation_sequence <= 0:
            raise ValueError(
                "FI_MIGRATION_TIMELINE_SEQUENCE_INVALID: operation_sequence "
                "must be a positive integer"
            )
        matches = tuple(
            index
            for index, event in enumerate(self._events)
            if event.event_id == event_id
        )
        if len(matches) != 1:
            raise ValueError(
                "FI_MIGRATION_TIMELINE_SEQUENCE_EVENT_UNRESOLVED: expected "
                f"exactly one event for {event_id!r}, found {len(matches)}"
            )
        index = matches[0]
        event = self._events[index]
        witness = event.witness
        from lawvm.core.compile_result import SourcePathology

        if not isinstance(witness, SourcePathology):
            raise TypeError(
                "FI_MIGRATION_TIMELINE_SEQUENCE_WITNESS_INVALID: event witness "
                f"for {event_id!r} is not SourcePathology"
            )
        existing = witness.detail.get("timeline_operation_sequence")
        if existing is not None and existing != operation_sequence:
            raise ValueError(
                "FI_MIGRATION_TIMELINE_SEQUENCE_CONFLICT: event already binds "
                f"timeline sequence {existing!r}, cannot replace it with "
                f"{operation_sequence!r}"
            )
        bound_witness = dc_replace(
            witness,
            detail={
                **dict(witness.detail),
                "timeline_operation_sequence": operation_sequence,
                "timeline_sequence_rule_id": (
                    "fi.timeline.suffix_wave_operation_sequence_binding.v1"
                ),
            },
        )
        bound_event = dc_replace(event, witness=bound_witness)
        self._events[index] = bound_event
        self._prefix_cache.clear()
        self._prefix_signature_cache = None
        self._prefix_source_paths_cache = None
        return bound_event

    def rollback_since(self, event_count: int) -> tuple[MigrationEvent, ...]:
        """Remove and return events from a failed amendment transaction.

        The returned typed events remain available to the caller's rollback
        finding and on ``failed_attempt_events``. Only their legal-state and
        lineage authority is withdrawn: ``events`` and address resolution do
        not see them.
        """

        if event_count < 0 or event_count > len(self._events):
            raise ValueError("migration rollback event_count is out of bounds")
        rolled_back = tuple(self._events[event_count:])
        del self._events[event_count:]
        if rolled_back:
            self._failed_attempt_events.extend(rolled_back)
        self._prefix_cache.clear()
        self._prefix_signature_cache = None
        self._prefix_source_paths_cache = None
        return rolled_back

    # ------------------------------------------------------------------
    # Queries
    # ------------------------------------------------------------------

    def query_lineage(self, address: LegalAddress) -> list[MigrationEvent]:
        """Return all events where *address* appears as source or destination."""
        normalized_address = _normalize_address(address)
        return [
            e for e in self._events
            if e.from_address == normalized_address or e.to_address == normalized_address
        ]

    def current_address(
        self,
        original_address: LegalAddress,
        as_of_date: str = "",
    ) -> LegalAddress:
        """Follow the renumber/move chain forward from *original_address*.

        If *as_of_date* is non-empty, only events with ``effective <= as_of_date``
        are considered.  Returns the final address in the chain, or
        *original_address* unchanged if no migrations match.
        """
        return current_address_from_migration_events(original_address, tuple(self._events), as_of_date=as_of_date)

    def _prefix_migration_can_match(self, normalized_address: LegalAddress) -> bool:
        if self._prefix_source_paths_cache is None:
            self._prefix_source_paths_cache = frozenset(
                _normalize_address(event.from_address).path
                for event in self._events
                if event.from_address.path
            )
        return _address_may_match_prefix_source(
            normalized_address,
            self._prefix_source_paths_cache,
        )

    def current_address_with_prefix_migrations(
        self,
        original_address: LegalAddress,
        as_of_date: str = "",
        not_before: str = "",
    ) -> LegalAddress:
        """Follow renumber/move links across any matching address prefix.

        This is stronger than ``current_address()``: it rewrites descendant
        addresses when one of their ancestor prefixes has been renumbered or
        moved. Example: ``part:III/chapter:2/section:159`` can migrate through
        ``part:III -> part:IV`` and ``part:IV/chapter:2 -> part:IV/chapter:18``
        even if there is no explicit section-level migration event for the full
        descendant path.

        ``not_before`` excludes renumber/move waves that predate this address's
        own content lineage, so a section born into a renumber-vacated slot does
        not inherit the prior occupant's stale renumber chain.
        """
        key = (original_address, as_of_date, not_before)
        cached = self._prefix_cache.get(key)
        if cached is not None:
            return cached
        normalized_original = _normalize_address(original_address)
        if not self._prefix_migration_can_match(normalized_original):
            resolved = _unmigrated_normalized_address_result(original_address, normalized_original)
            self._prefix_cache[key] = resolved
            return resolved
        if self._prefix_signature_cache is None:
            self._prefix_signature_cache = prefix_migration_event_signatures(
                tuple(self._events)
            )
        resolved = current_address_with_prefix_migrations_from_event_signatures(
            original_address,
            self._prefix_signature_cache,
            as_of_date,
            not_before=not_before,
        )
        self._prefix_cache[key] = resolved
        return resolved

    # ------------------------------------------------------------------
    # Accessors
    # ------------------------------------------------------------------

    @property
    def failed_attempt_events(self) -> tuple[MigrationEvent, ...]:
        """Events withdrawn from live lineage and kept as failed attempts."""

        return tuple(self._failed_attempt_events)

    @property
    def events(self) -> tuple[MigrationEvent, ...]:
        """Snapshot of accumulated live events as an immutable tuple."""
        return tuple(self._events)

    def __len__(self) -> int:
        return len(self._events)

    def __bool__(self) -> bool:
        return bool(self._events)
