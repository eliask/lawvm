"""Immutable identity ledger over migration events (read-only lineage carrier).

Runtime replay accumulates :class:`~lawvm.core.provenance.MigrationEvent`
records in the mutable Finland :class:`~lawvm.finland.migration_ledger.MigrationLedger`.
This module owns the **frozen post-replay snapshot** used for audit, evidence
projection, and cross-frontend lineage queries without mutating replay state.
"""

from collections.abc import Iterable
from dataclasses import dataclass, field, replace
from typing import ClassVar, final

from lawvm.core.ir import LegalAddress
from lawvm.core.occupancy import OccupancyClass
from lawvm.core.provenance import MigrationEvent
from lawvm.core.provision_identity import (
    IdentityComputationStatus,
    IdentityNotComputedResidual,
    IntrinsicIdentityResidual,
    OccupancyBindingStatus,
    SelectionDisposition,
)
from lawvm.substrate.canonical_json import JsonValue
from lawvm.core.timeline import current_address_from_migration_events
from lawvm.substrate.roots import leaf_hash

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


def _text(value, field_name: str) -> str:
    if type(value) is not str or not value or value != value.strip():
        raise IdentityLedgerError(
            f"{field_name} must be non-empty canonical text"
        )
    if "\x00" in value:
        raise IdentityLedgerError(f"{field_name} must not contain NUL")
    return value


@final
@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class IdentityNotComputedReport:
    """Evidence report for one selected-state subject lacking identity.

    This report is intentionally independent of migration-event cardinality:
    an empty address-migration ledger is not an intrinsic node owner.  The
    target locator and the replay/timeline counts are evidence only.  No
    ``entity_id`` or ``incarnation_id`` is minted, and occupancy remains a
    distinct axis from the selection disposition.
    """

    owner_name: str
    subject: str
    identity_status: IdentityComputationStatus
    selection_disposition: SelectionDisposition
    occupancy_status: OccupancyBindingStatus
    residuals: tuple[IdentityNotComputedResidual, ...]
    lineage_event_count: int
    lineage_residual_count: int
    evidence_refs: tuple[str, ...]
    report_root: str = field(init=False)

    authorizes_mutation: ClassVar[bool] = False
    replay_authorized: ClassVar[bool] = False

    def __post_init__(self) -> None:
        object.__setattr__(self, "owner_name", _text(self.owner_name, "owner_name"))
        object.__setattr__(self, "subject", _text(self.subject, "subject"))
        if type(self.identity_status) is not IdentityComputationStatus:
            raise IdentityLedgerError(
                "identity_status must be exactly IdentityComputationStatus"
            )
        if self.identity_status is not IdentityComputationStatus.IDENTITY_NOT_COMPUTED:
            raise IdentityLedgerError(
                "IdentityNotComputedReport must retain identity_not_computed status"
            )
        if type(self.selection_disposition) is not SelectionDisposition:
            raise IdentityLedgerError(
                "selection_disposition must be exactly SelectionDisposition"
            )
        if type(self.occupancy_status) is not OccupancyBindingStatus:
            raise IdentityLedgerError(
                "occupancy_status must be exactly OccupancyBindingStatus"
            )
        residuals = tuple(self.residuals)
        if not residuals or any(
            type(item) is not IdentityNotComputedResidual for item in residuals
        ):
            raise IdentityLedgerError(
                "identity_not_computed report requires exact residual rows"
            )
        if len({item.residual_id for item in residuals}) != len(residuals):
            raise IdentityLedgerError(
                "identity_not_computed report must not repeat a residual row"
            )
        for item in residuals:
            if item.owner_name != self.owner_name or item.subject != self.subject:
                raise IdentityLedgerError(
                    "identity_not_computed residual is bound to a different subject"
                )
            if item.selection_disposition is not self.selection_disposition:
                raise IdentityLedgerError(
                    "selection disposition differs between report and residual"
                )
            if item.occupancy_status is not self.occupancy_status:
                raise IdentityLedgerError(
                    "occupancy status differs between report and residual"
                )
        for field_name, value in (
            ("lineage_event_count", self.lineage_event_count),
            ("lineage_residual_count", self.lineage_residual_count),
        ):
            if type(value) is not int or value < 0:
                raise IdentityLedgerError(
                    f"{field_name} must be a non-negative integer"
                )
        evidence_refs = tuple(self.evidence_refs)
        if not evidence_refs or any(
            type(value) is not str or not value or value != value.strip()
            for value in evidence_refs
        ):
            raise IdentityLedgerError(
                "identity_not_computed report requires non-empty evidence_refs"
            )
        if len(set(evidence_refs)) != len(evidence_refs):
            raise IdentityLedgerError(
                "identity_not_computed report evidence_refs must be unique"
            )
        object.__setattr__(self, "residuals", residuals)
        object.__setattr__(self, "evidence_refs", tuple(sorted(evidence_refs)))
        object.__setattr__(self, "report_root", self.recompute_root())

    def with_fields(self, **changes: object) -> "IdentityNotComputedReport":
        """Named successor: patch init fields; recomputes report_root."""
        allowed = {
            "authorizes_mutation",
            "evidence_refs",
            "identity_status",
            "lineage_event_count",
            "lineage_residual_count",
            "occupancy_status",
            "owner_name",
            "replay_authorized",
            "residuals",
            "selection_disposition",
            "subject"
        }
        unknown = set(changes) - allowed
        if unknown:
            raise TypeError(
                "IdentityNotComputedReport.with_fields() got unexpected field(s): "
                + ", ".join(sorted(unknown))
            )
        return replace(self, **changes)  # type: ignore[arg-type]

    def to_canonical_dict(self) -> dict[str, JsonValue]:
        return {
            "schema": "lawvm.identity_not_computed_report.v1",
            "owner_name": self.owner_name,
            "subject": self.subject,
            "identity_status": self.identity_status.value,
            "selection_disposition": self.selection_disposition.value,
            "occupancy_status": self.occupancy_status.value,
            "residuals": [item.to_projection() for item in self.residuals],
            "lineage_event_count": self.lineage_event_count,
            "lineage_residual_count": self.lineage_residual_count,
            "evidence_refs": list(self.evidence_refs),
            "authorizes_mutation": False,
            "replay_authorized": False,
        }

    def recompute_root(self) -> str:
        return leaf_hash("lawvm.identity_not_computed_report.v1", self.to_canonical_dict())

    @property
    def sealed(self) -> bool:
        """Whether the report commitment still matches its typed contents."""

        return self.report_root == self.recompute_root()

    def to_projection(self) -> dict[str, JsonValue]:
        return {
            **self.to_canonical_dict(),
            "report_root": self.report_root,
        }


@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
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

    @property
    def event_count(self) -> int:
        """Named population size; prefer this over protocol ``len(self)``."""
        return len(self.events)

    def has_events(self) -> bool:
        """Return whether the ledger contains any migration events."""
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

    def identity_not_computed_residual(
        self,
        *,
        owner_name: str,
        subject: str,
        target_locator: LegalAddress | None,
        selection_disposition: SelectionDisposition,
        occupancy_status: OccupancyBindingStatus,
        occupancy: OccupancyClass | None = None,
        evidence_refs: tuple[str, ...],
        detail: str = (
            "the selected-state owner supplied no source/lineage event that binds "
            "an intrinsic provision entity and incarnation"
        ),
    ) -> IdentityNotComputedResidual:
        """Record one explicit identity gap without deriving a fallback ID.

        This helper consumes caller-owned subject and state evidence only.  It
        never treats a migration event, address, label, text, hash, ordinal,
        or runtime object handle as an intrinsic identity.
        """

        return IdentityNotComputedResidual(
            owner_name=owner_name,
            subject=subject,
            target_locator=target_locator,
            selection_disposition=selection_disposition,
            occupancy_status=occupancy_status,
            occupancy=occupancy,
            evidence_refs=evidence_refs,
            detail=detail,
        )

    def identity_not_computed_report(
        self,
        *,
        owner_name: str,
        subject: str,
        target_locator: LegalAddress | None,
        selection_disposition: SelectionDisposition,
        occupancy_status: OccupancyBindingStatus,
        occupancy: OccupancyClass | None = None,
        evidence_refs: tuple[str, ...],
        detail: str = (
            "the selected-state owner supplied no source/lineage event that binds "
            "an intrinsic provision entity and incarnation"
        ),
    ) -> IdentityNotComputedReport:
        """Build a sealed report for one unowned selected-state subject.

        The report retains migration/timeline denominator facts supplied by
        this ledger, while keeping occupancy and selection disposition as
        separate, independently typed fields.
        """

        residual = self.identity_not_computed_residual(
            owner_name=owner_name,
            subject=subject,
            target_locator=target_locator,
            selection_disposition=selection_disposition,
            occupancy_status=occupancy_status,
            occupancy=occupancy,
            evidence_refs=evidence_refs,
            detail=detail,
        )
        return IdentityNotComputedReport(
            owner_name=owner_name,
            subject=subject,
            identity_status=IdentityComputationStatus.IDENTITY_NOT_COMPUTED,
            selection_disposition=selection_disposition,
            occupancy_status=occupancy_status,
            residuals=(residual,),
            lineage_event_count=len(self.events),
            lineage_residual_count=len(self.intrinsic_identity_residuals),
            evidence_refs=evidence_refs,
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
    "IdentityNotComputedReport",
]
