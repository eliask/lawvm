"""Immutable identity ledger over migration events (read-only lineage carrier).

Runtime replay accumulates :class:`~lawvm.core.provenance.MigrationEvent`
records in the mutable Finland :class:`~lawvm.finland.migration_ledger.MigrationLedger`.
This module owns the **frozen post-replay snapshot** used for audit, evidence
projection, and cross-frontend lineage queries without mutating replay state.
"""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass

from lawvm.core.ir import LegalAddress
from lawvm.core.provenance import MigrationEvent
from lawvm.core.provision_identity import IntrinsicIdentityResidual
from lawvm.core.timeline import current_address_from_migration_events


class IdentityLedgerError(ValueError):
    """Base error for an invalid frozen migration-identity snapshot."""


class DuplicateMigrationEventIdentityError(IdentityLedgerError):
    """Two migration records claim one event identity.

    The ledger keeps every source event visible; it never de-duplicates a
    repeated ``event_id`` by address/text equality or input order.  Callers
    must repair the producer's identity discriminator or retain an explicit
    unresolved finding before a snapshot can be used for lineage queries.
    """

    event_id: str
    first_event: MigrationEvent
    duplicate_event: MigrationEvent

    def __init__(
        self,
        event_id: str,
        first_event: MigrationEvent,
        duplicate_event: MigrationEvent,
    ) -> None:
        if not event_id:
            raise ValueError("event_id must be non-empty")
        if type(first_event) is not MigrationEvent or type(duplicate_event) is not MigrationEvent:
            raise TypeError("duplicate migration identity errors require MigrationEvent values")
        self.event_id = event_id
        self.first_event = first_event
        self.duplicate_event = duplicate_event
        super().__init__(
            "duplicate migration event identity requires an explicit occurrence "
            f"crosswalk: {event_id}"
        )


@dataclass(frozen=True, slots=True)
class IdentityLedger:
    """Read-only lineage ledger: a frozen tuple of migration events."""

    events: tuple[MigrationEvent, ...] = ()

    def __post_init__(self) -> None:
        frozen_events = tuple(self.events)
        seen: dict[str, MigrationEvent] = {}
        for index, event in enumerate(frozen_events):
            if type(event) is not MigrationEvent:
                raise TypeError(
                    "IdentityLedger.events must contain exact MigrationEvent values; "
                    f"index {index} has {type(event).__name__}"
                )
            prior = seen.get(event.event_id)
            if prior is not None:
                raise DuplicateMigrationEventIdentityError(
                    event.event_id,
                    prior,
                    event,
                )
            seen[event.event_id] = event
        object.__setattr__(self, "events", frozen_events)

    @classmethod
    def from_events(cls, events: Iterable[MigrationEvent]) -> IdentityLedger:
        return cls(events=tuple(events))

    def __len__(self) -> int:
        return len(self.events)

    def __bool__(self) -> bool:
        return bool(self.events)

    def query_lineage(self, address: LegalAddress) -> tuple[MigrationEvent, ...]:
        """Return events where *address* appears as source or destination."""
        return tuple(
            event
            for event in self.events
            if event.from_address == address or event.to_address == address
        )

    def current_address(
        self,
        original_address: LegalAddress,
        as_of_date: str = "",
    ) -> LegalAddress:
        """Follow renumber/move links forward from *original_address*."""
        return current_address_from_migration_events(
            original_address,
            self.events,
            as_of_date=as_of_date,
        )

    @property
    def intrinsic_identity_residuals(self) -> tuple[IntrinsicIdentityResidual, ...]:
        """Expose the missing intrinsic binding without guessing one.

        The replay migration event remains the source of address continuity.
        This separate evidence lane makes the identity migration denominator
        inspectable and is deliberately never consulted by address resolution.
        """

        return tuple(
            IntrinsicIdentityResidual.from_migration_event(event)
            for event in self.events
        )


__all__ = [
    "DuplicateMigrationEventIdentityError",
    "IdentityLedger",
    "IdentityLedgerError",
]
