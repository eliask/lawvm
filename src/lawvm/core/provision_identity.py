"""Intrinsic provision identity and identity-schema crosswalk carriers.

This module is the first observation-only waist of the identity/temporal
algebra.  It gives the core a place to *record and validate* intrinsic entity,
incarnation, version, and address-assignment identities without changing the
existing address-keyed replay or timeline representation.

The carriers deliberately do not infer continuity from an address, label,
text, row order, or object identity.  A frontend must provide the source-owned
discriminators and an explicit lineage basis.  Constructing or validating one
of these records never authorizes replay, materialization, publication, or a
projection write.

This is a bounded migration seam, not a second replay compiler.  It stops at
identity derivation and total crosswalk validation.  The next promotion gate
is real witnesses from at least two frontends plus an equivalence check before
any existing ``ProvisionVersion`` or stored projection key is replaced.
"""

from collections import Counter
from dataclasses import dataclass, field, replace
from enum import StrEnum
import hashlib
from typing import ClassVar

from lawvm.core.ir import LegalAddress
from lawvm.core.occupancy import OccupancyClass
from lawvm.core.provenance import MigrationEvent
from lawvm.substrate.canonical_json import JsonValue, canonical_json_bytes, nfc

_MAX_TOKEN_LENGTH = 400
_IDENTITY_SCHEMA = "lawvm.provision_identity.observation.v1"
_CROSSWALK_SCHEMA = "lawvm.identity_crosswalk.observation.v1"


class ProvisionIdentityError(ValueError):
    """Base error for an invalid intrinsic-identity observation."""


class IdentityCrosswalkError(ProvisionIdentityError):
    """Base error for an incomplete or contradictory identity crosswalk."""


class IdentityEquivalenceStatus(StrEnum):
    """Source/evidence status for one old identity during schema migration."""

    EQUIVALENT = "equivalent"
    SPLIT = "split"
    MERGED = "merged"
    NOT_EQUIVALENT = "not_equivalent"
    UNRESOLVED = "unresolved"


class IdentityComputationStatus(StrEnum):
    """Whether a selected-state subject has an intrinsic identity owner."""

    BOUND = "bound"
    IDENTITY_NOT_COMPUTED = "identity_not_computed"


class CreationAnchorKind(StrEnum):
    """What kind of source event anchors an intrinsic entity observation.

    A snapshot anchor records only the first modeled checkpoint.  It is not a
    claim that the provision was originally enacted there (or that continuity
    is known before the checkpoint).
    """

    SNAPSHOT_GENESIS = "snapshot_genesis"
    ORIGINAL_ENACTMENT = "original_enactment"


class OccupancyBindingStatus(StrEnum):
    """Independent status of the selected slot's occupancy owner."""

    BOUND = "bound"
    NOT_COMPUTED = "occupancy_not_computed"
    UNRESOLVED = "occupancy_unresolved"


class SelectionDisposition(StrEnum):
    """Selection outcome carried separately from slot occupancy."""

    SELECTED = "selected"
    NOT_COMMENCED = "not_commenced"
    EXPIRED = "expired"
    OUT_OF_SCOPE = "out_of_scope"
    SUPERSEDED = "superseded"
    UNSUPPORTED = "unsupported"
    AMBIGUOUS = "ambiguous"
    ADDRESS_UNRESOLVED = "address_unresolved"
    NOT_COMPUTED = "selection_not_computed"


def _token(value: str, field_name: str, *, allow_empty: bool = False) -> str:
    if type(value) is not str:
        raise TypeError(f"{field_name} must be an exact str")
    value = nfc(value)
    if not allow_empty and not value:
        raise ValueError(f"{field_name} must be non-empty")
    if value != value.strip():
        raise ValueError(f"{field_name} must not have surrounding whitespace")
    if len(value) > _MAX_TOKEN_LENGTH:
        raise ValueError(f"{field_name} exceeds {_MAX_TOKEN_LENGTH} characters")
    if "\x00" in value:
        raise ValueError(f"{field_name} must not contain NUL")
    return value


def _content_hash(value: str, field_name: str) -> str:
    value = _token(value, field_name)
    digest = value.removeprefix("sha256:")
    if (
        not value.startswith("sha256:")
        or len(digest) != 64
        or any(character not in "0123456789abcdef" for character in digest)
    ):
        raise ValueError(f"{field_name} must be a canonical sha256 content hash")
    return value


def _identity_hash(domain: str, payload: dict[str, JsonValue]) -> str:
    """Domain-separated content hash for an observation carrier."""

    body: dict[str, JsonValue] = {
        "schema": _IDENTITY_SCHEMA,
        "domain": domain,
        "payload": payload,
    }
    digest = hashlib.sha256()
    digest.update(b"lawvm:provision_identity:\x00")
    digest.update(canonical_json_bytes(body))
    return "sha256:" + digest.hexdigest()


def _address_projection(address: LegalAddress) -> dict[str, JsonValue]:
    if type(address) is not LegalAddress:
        raise TypeError("address must be exactly LegalAddress")
    return {
        "path": [[kind, label] for kind, label in address.path],
        "special": address.special.value if address.special is not None else None,
        "ordinals": [[index, ordinal] for index, ordinal in address.ordinals],
        "root": address.root,
    }


@dataclass(frozen=True, slots=True, match_args=False)
class ProvisionEntityId:
    """Intrinsic identity of one provision concept within a legal work."""

    work_id: str
    source_manifestation_id: str
    source_unit_id: str
    creation_anchor_id: str
    creation_anchor_kind: CreationAnchorKind
    construction_family: str
    semantic_discriminator: str
    entity_id: str = field(init=False)

    schema: ClassVar[str] = _IDENTITY_SCHEMA
    replay_authorized: ClassVar[bool] = False

    def __post_init__(self) -> None:
        fields = (
            ("work_id", self.work_id),
            ("source_manifestation_id", self.source_manifestation_id),
            ("source_unit_id", self.source_unit_id),
            ("creation_anchor_id", self.creation_anchor_id),
            ("construction_family", self.construction_family),
            ("semantic_discriminator", self.semantic_discriminator),
        )
        values = {name: _token(value, name) for name, value in fields}
        object.__setattr__(self, "work_id", values["work_id"])
        object.__setattr__(self, "source_manifestation_id", values["source_manifestation_id"])
        object.__setattr__(self, "source_unit_id", values["source_unit_id"])
        object.__setattr__(self, "creation_anchor_id", values["creation_anchor_id"])
        if not isinstance(self.creation_anchor_kind, CreationAnchorKind):
            raise TypeError("creation_anchor_kind must be CreationAnchorKind")
        object.__setattr__(self, "construction_family", values["construction_family"])
        object.__setattr__(self, "semantic_discriminator", values["semantic_discriminator"])
        object.__setattr__(
            self,
            "entity_id",
            _identity_hash(
                "entity",
                {
                    "work_id": self.work_id,
                    "source_manifestation_id": self.source_manifestation_id,
                    "source_unit_id": self.source_unit_id,
                    "creation_anchor_id": self.creation_anchor_id,
                    "creation_anchor_kind": self.creation_anchor_kind.value,
                    "construction_family": self.construction_family,
                    "semantic_discriminator": self.semantic_discriminator,
                },
            ),
        )

    def with_fields(self, **changes: object) -> "ProvisionEntityId":
        """Named successor: patch init fields; recomputes entity_id."""
        allowed = {
            "work_id",
            "source_manifestation_id",
            "source_unit_id",
            "creation_anchor_id",
            "creation_anchor_kind",
            "construction_family",
            "semantic_discriminator",
        }
        unknown = set(changes) - allowed
        if unknown:
            raise TypeError(
                "ProvisionEntityId.with_fields() got unexpected field(s): "
                + ", ".join(sorted(unknown))
            )
        return replace(self, **changes)  # type: ignore[arg-type]

    def to_projection(self) -> dict[str, JsonValue]:
        return {
            "schema": self.schema,
            "entity_id": self.entity_id,
            "work_id": self.work_id,
            "source_manifestation_id": self.source_manifestation_id,
            "source_unit_id": self.source_unit_id,
            "creation_anchor_id": self.creation_anchor_id,
            "creation_anchor_kind": self.creation_anchor_kind.value,
            "construction_family": self.construction_family,
            "semantic_discriminator": self.semantic_discriminator,
        }


@dataclass(frozen=True, slots=True, match_args=False)
class ProvisionIncarnationId:
    """Continuous lifecycle segment of one intrinsic provision entity."""

    entity: ProvisionEntityId
    creation_event_id: str
    lineage_basis: str
    terminal_event_id: str = ""
    incarnation_id: str = field(init=False)

    schema: ClassVar[str] = _IDENTITY_SCHEMA
    replay_authorized: ClassVar[bool] = False

    def __post_init__(self) -> None:
        if type(self.entity) is not ProvisionEntityId:
            raise TypeError("entity must be exactly ProvisionEntityId")
        creation_event_id = _token(self.creation_event_id, "creation_event_id")
        lineage_basis = _token(self.lineage_basis, "lineage_basis")
        terminal_event_id = _token(
            self.terminal_event_id,
            "terminal_event_id",
            allow_empty=True,
        )
        object.__setattr__(self, "creation_event_id", creation_event_id)
        object.__setattr__(self, "lineage_basis", lineage_basis)
        object.__setattr__(self, "terminal_event_id", terminal_event_id)
        # Closure is lifecycle state, not a new incarnation.  The terminal
        # event is therefore retained in the projection but excluded from the
        # identity digest so repeal/expiry cannot silently rekey a provision.
        object.__setattr__(
            self,
            "incarnation_id",
            _identity_hash(
                "incarnation",
                {
                    "entity_id": self.entity.entity_id,
                    "creation_event_id": self.creation_event_id,
                    "lineage_basis": self.lineage_basis,
                },
            ),
        )

    def with_fields(self, **changes: object) -> "ProvisionIncarnationId":
        """Named successor: patch init fields; recomputes incarnation_id."""
        allowed = {
            "entity",
            "creation_event_id",
            "lineage_basis",
            "terminal_event_id",
        }
        unknown = set(changes) - allowed
        if unknown:
            raise TypeError(
                "ProvisionIncarnationId.with_fields() got unexpected field(s): "
                + ", ".join(sorted(unknown))
            )
        return replace(self, **changes)  # type: ignore[arg-type]

    def to_projection(self) -> dict[str, JsonValue]:
        return {
            "schema": self.schema,
            "incarnation_id": self.incarnation_id,
            "entity_id": self.entity.entity_id,
            "creation_event_id": self.creation_event_id,
            "terminal_event_id": self.terminal_event_id,
            "lineage_basis": self.lineage_basis,
        }


@dataclass(frozen=True, slots=True, match_args=False)
class ProvisionVersionId:
    """One content/version state of an intrinsic provision incarnation."""

    incarnation: ProvisionIncarnationId
    producing_event_id: str
    effective_coordinate: str
    state_commitment: str
    branch_id: str
    authority_regime: str
    version_id: str = field(init=False)

    schema: ClassVar[str] = _IDENTITY_SCHEMA
    replay_authorized: ClassVar[bool] = False

    def __post_init__(self) -> None:
        if type(self.incarnation) is not ProvisionIncarnationId:
            raise TypeError("incarnation must be exactly ProvisionIncarnationId")
        object.__setattr__(
            self,
            "producing_event_id",
            _token(self.producing_event_id, "producing_event_id"),
        )
        object.__setattr__(
            self,
            "effective_coordinate",
            _token(self.effective_coordinate, "effective_coordinate"),
        )
        object.__setattr__(
            self,
            "state_commitment",
            _content_hash(self.state_commitment, "state_commitment"),
        )
        object.__setattr__(
            self,
            "branch_id",
            _token(self.branch_id, "branch_id"),
        )
        object.__setattr__(
            self,
            "authority_regime",
            _token(self.authority_regime, "authority_regime"),
        )
        object.__setattr__(
            self,
            "version_id",
            _identity_hash(
                "version",
                {
                    "incarnation_id": self.incarnation.incarnation_id,
                    "producing_event_id": self.producing_event_id,
                    "effective_coordinate": self.effective_coordinate,
                    "state_commitment": self.state_commitment,
                    "branch_id": self.branch_id,
                    "authority_regime": self.authority_regime,
                },
            ),
        )

    def with_fields(self, **changes: object) -> "ProvisionVersionId":
        """Named successor: patch init fields; recomputes version_id."""
        allowed = {
            "incarnation",
            "producing_event_id",
            "effective_coordinate",
            "state_commitment",
            "branch_id",
            "authority_regime",
        }
        unknown = set(changes) - allowed
        if unknown:
            raise TypeError(
                "ProvisionVersionId.with_fields() got unexpected field(s): "
                + ", ".join(sorted(unknown))
            )
        return replace(self, **changes)  # type: ignore[arg-type]

    def to_projection(self) -> dict[str, JsonValue]:
        return {
            "schema": self.schema,
            "version_id": self.version_id,
            "incarnation_id": self.incarnation.incarnation_id,
            "producing_event_id": self.producing_event_id,
            "effective_coordinate": self.effective_coordinate,
            "state_commitment": self.state_commitment,
            "branch_id": self.branch_id,
            "authority_regime": self.authority_regime,
        }


@dataclass(frozen=True, slots=True, match_args=False)
class AddressAssignmentId:
    """A time-varying address assignment for one provision incarnation."""

    incarnation: ProvisionIncarnationId
    address: LegalAddress
    valid_from: str
    valid_to: str
    branch_id: str
    assignment_event_id: str
    assignment_id: str = field(init=False)

    schema: ClassVar[str] = _IDENTITY_SCHEMA
    replay_authorized: ClassVar[bool] = False

    def __post_init__(self) -> None:
        if type(self.incarnation) is not ProvisionIncarnationId:
            raise TypeError("incarnation must be exactly ProvisionIncarnationId")
        if type(self.address) is not LegalAddress:
            raise TypeError("address must be exactly LegalAddress")
        valid_from = _token(self.valid_from, "valid_from")
        valid_to = _token(self.valid_to, "valid_to", allow_empty=True)
        if valid_to and valid_to < valid_from:
            raise ValueError("valid_to must not precede valid_from")
        branch_id = _token(self.branch_id, "branch_id")
        assignment_event_id = _token(
            self.assignment_event_id,
            "assignment_event_id",
        )
        object.__setattr__(self, "valid_from", valid_from)
        object.__setattr__(self, "valid_to", valid_to)
        object.__setattr__(self, "branch_id", branch_id)
        object.__setattr__(self, "assignment_event_id", assignment_event_id)
        object.__setattr__(
            self,
            "assignment_id",
            _identity_hash(
                "address_assignment",
                {
                    "incarnation_id": self.incarnation.incarnation_id,
                    "address": _address_projection(self.address),
                    "valid_from": self.valid_from,
                    "valid_to": self.valid_to,
                    "branch_id": self.branch_id,
                    "assignment_event_id": self.assignment_event_id,
                },
            ),
        )

    def with_fields(self, **changes: object) -> "AddressAssignmentId":
        """Named successor: patch init fields; recomputes assignment_id."""
        allowed = {
            "incarnation",
            "address",
            "valid_from",
            "valid_to",
            "branch_id",
            "assignment_event_id",
        }
        unknown = set(changes) - allowed
        if unknown:
            raise TypeError(
                "AddressAssignmentId.with_fields() got unexpected field(s): "
                + ", ".join(sorted(unknown))
            )
        return replace(self, **changes)  # type: ignore[arg-type]

    def to_projection(self) -> dict[str, JsonValue]:
        return {
            "schema": self.schema,
            "assignment_id": self.assignment_id,
            "incarnation_id": self.incarnation.incarnation_id,
            "address": _address_projection(self.address),
            "valid_from": self.valid_from,
            "valid_to": self.valid_to,
            "branch_id": self.branch_id,
            "assignment_event_id": self.assignment_event_id,
        }


@dataclass(frozen=True, slots=True, match_args=False)
class IntrinsicIdentityResidual:
    """Evidence row for a migration event without a bound provision identity.

    The existing replay migration event is still retained and remains usable
    by the address resolver.  This row records the missing *intrinsic* binding
    instead of guessing one from either endpoint.  It is therefore a useful
    production census seam while the frontend crosswalk migration is pending.
    """

    event_id: str
    kind: str
    source_statute: str
    effective: str
    from_address: LegalAddress
    to_address: LegalAddress
    reason_code: ClassVar[str] = "identity.intrinsic_provision_id_unbound"
    replay_authorized: ClassVar[bool] = False
    residual_id: str = field(init=False)

    @classmethod
    def from_migration_event(cls, event: MigrationEvent) -> IntrinsicIdentityResidual:
        if type(event) is not MigrationEvent:
            raise TypeError("event must be exactly MigrationEvent")
        return cls(
            event_id=event.event_id,
            kind=event.kind,
            source_statute=event.source_statute,
            effective=event.effective,
            from_address=event.from_address,
            to_address=event.to_address,
        )

    def __post_init__(self) -> None:
        event_id = _token(self.event_id, "event_id")
        kind = _token(self.kind, "kind")
        source_statute = _token(self.source_statute, "source_statute", allow_empty=True)
        effective = _token(self.effective, "effective", allow_empty=True)
        if type(self.from_address) is not LegalAddress:
            raise TypeError("from_address must be exactly LegalAddress")
        if type(self.to_address) is not LegalAddress:
            raise TypeError("to_address must be exactly LegalAddress")
        object.__setattr__(self, "event_id", event_id)
        object.__setattr__(self, "kind", kind)
        object.__setattr__(self, "source_statute", source_statute)
        object.__setattr__(self, "effective", effective)
        object.__setattr__(
            self,
            "residual_id",
            _identity_hash(
                "intrinsic_identity_residual",
                {
                    "reason_code": self.reason_code,
                    "event_id": self.event_id,
                    "kind": self.kind,
                    "source_statute": self.source_statute,
                    "effective": self.effective,
                    "from_address": _address_projection(self.from_address),
                    "to_address": _address_projection(self.to_address),
                },
            ),
        )

    def with_fields(self, **changes: object) -> "IntrinsicIdentityResidual":
        """Named successor: patch init fields; recomputes residual_id."""
        allowed = {
            "event_id",
            "kind",
            "source_statute",
            "effective",
            "from_address",
            "to_address",
        }
        unknown = set(changes) - allowed
        if unknown:
            raise TypeError(
                "IntrinsicIdentityResidual.with_fields() got unexpected field(s): "
                + ", ".join(sorted(unknown))
            )
        return replace(self, **changes)  # type: ignore[arg-type]

    def to_projection(self) -> dict[str, JsonValue]:
        return {
            "residual_id": self.residual_id,
            "reason_code": self.reason_code,
            "event_id": self.event_id,
            "kind": self.kind,
            "source_statute": self.source_statute,
            "effective": self.effective,
            "from_address": _address_projection(self.from_address),
            "to_address": _address_projection(self.to_address),
        }


@dataclass(frozen=True, slots=True, match_args=False)
class IdentityNotComputedResidual:
    """A selected-state subject with no owned entity/incarnation binding.

    This residual is intentionally usable when a replay has no migration
    events.  Address migration rows are useful lineage evidence, but their
    absence does not prove that a materialized node has intrinsic identity.
    ``target_locator`` is an evidence locator only; it is never included in
    an entity, incarnation, version, or assignment identity.  Occupancy and
    selection disposition are independent axes: a producer may eventually
    supply one without silently supplying the other.
    """

    owner_name: str
    subject: str
    target_locator: LegalAddress | None
    selection_disposition: SelectionDisposition
    occupancy_status: OccupancyBindingStatus
    occupancy: OccupancyClass | None = None
    evidence_refs: tuple[str, ...] = ()
    detail: str = (
        "the selected-state owner supplied no source/lineage event that binds "
        "an intrinsic provision entity and incarnation"
    )
    reason_code: ClassVar[str] = "identity_not_computed"
    identity_status: ClassVar[IdentityComputationStatus] = (
        IdentityComputationStatus.IDENTITY_NOT_COMPUTED
    )
    replay_authorized: ClassVar[bool] = False
    residual_id: str = field(init=False)

    def __post_init__(self) -> None:
        owner_name = _token(self.owner_name, "owner_name")
        subject = _token(self.subject, "subject")
        if self.target_locator is not None and type(self.target_locator) is not LegalAddress:
            raise TypeError("target_locator must be exactly LegalAddress or None")
        if type(self.selection_disposition) is not SelectionDisposition:
            raise TypeError(
                "selection_disposition must be exactly SelectionDisposition"
            )
        if type(self.occupancy_status) is not OccupancyBindingStatus:
            raise TypeError(
                "occupancy_status must be exactly OccupancyBindingStatus"
            )
        occupancy = self.occupancy
        if occupancy is not None and type(occupancy) is not OccupancyClass:
            raise TypeError("occupancy must be exactly OccupancyClass or None")
        if self.occupancy_status is OccupancyBindingStatus.BOUND and occupancy is None:
            raise ValueError(
                "a bound occupancy status requires an owner-supplied occupancy"
            )
        if self.occupancy_status is not OccupancyBindingStatus.BOUND and occupancy is not None:
            raise ValueError(
                "an uncomputed or unresolved occupancy status cannot carry occupancy"
            )
        evidence_refs = tuple(self.evidence_refs)
        if not evidence_refs or any(
            type(value) is not str or not value or value != value.strip()
            for value in evidence_refs
        ):
            raise ValueError(
                "identity_not_computed residual requires non-empty evidence_refs"
            )
        if len(set(evidence_refs)) != len(evidence_refs):
            raise ValueError("identity_not_computed residual evidence_refs must be unique")
        detail = _token(self.detail, "detail")
        object.__setattr__(self, "owner_name", owner_name)
        object.__setattr__(self, "subject", subject)
        object.__setattr__(self, "evidence_refs", tuple(sorted(evidence_refs)))
        object.__setattr__(self, "detail", detail)
        object.__setattr__(
            self,
            "residual_id",
            _identity_hash(
                "identity_not_computed",
                {
                    "reason_code": self.reason_code,
                    "owner_name": self.owner_name,
                    "subject": self.subject,
                    "target_locator": (
                        _address_projection(self.target_locator)
                        if self.target_locator is not None
                        else None
                    ),
                    "identity_status": self.identity_status.value,
                    "selection_disposition": self.selection_disposition.value,
                    "occupancy_status": self.occupancy_status.value,
                    "occupancy": (
                        self.occupancy.value if self.occupancy is not None else None
                    ),
                    "evidence_refs": list(self.evidence_refs),
                    "detail": self.detail,
                },
            ),
        )

    def with_fields(self, **changes: object) -> "IdentityNotComputedResidual":
        """Named successor: patch init fields; recomputes residual_id."""
        allowed = {
            "owner_name",
            "subject",
            "target_locator",
            "selection_disposition",
            "occupancy_status",
            "occupancy",
            "evidence_refs",
            "detail",
        }
        unknown = set(changes) - allowed
        if unknown:
            raise TypeError(
                "IdentityNotComputedResidual.with_fields() got unexpected field(s): "
                + ", ".join(sorted(unknown))
            )
        return replace(self, **changes)  # type: ignore[arg-type]

    def to_projection(self) -> dict[str, JsonValue]:
        """Return an evidence projection with no synthetic identity key."""

        return {
            "schema": _IDENTITY_SCHEMA + ".identity_not_computed",
            "reason_code": self.reason_code,
            "residual_id": self.residual_id,
            "owner_name": self.owner_name,
            "subject": self.subject,
            "target_locator": (
                _address_projection(self.target_locator)
                if self.target_locator is not None
                else None
            ),
            "identity_status": self.identity_status.value,
            "selection_disposition": self.selection_disposition.value,
            "occupancy_status": self.occupancy_status.value,
            "occupancy": self.occupancy.value if self.occupancy is not None else None,
            "evidence_refs": list(self.evidence_refs),
            "detail": self.detail,
            "replay_authorized": False,
        }


@dataclass(frozen=True, slots=True, match_args=False)
class IdentityCrosswalkRow:
    """One total old-identity row; ``new_ids`` supports split and merge."""

    old_id: str
    new_ids: tuple[str, ...]
    equivalence_status: IdentityEquivalenceStatus
    proof_ids: tuple[str, ...] = ()
    affected_projection_ids: tuple[str, ...] = ()

    def __post_init__(self) -> None:
        old_id = _content_hash(self.old_id, "old_id")
        if type(self.equivalence_status) is not IdentityEquivalenceStatus:
            raise TypeError("equivalence_status must be exact IdentityEquivalenceStatus")
        new_ids = tuple(_content_hash(value, "new_id") for value in self.new_ids)
        if len(set(new_ids)) != len(new_ids):
            raise ValueError("new_ids must not contain duplicates")
        proof_ids = tuple(_token(value, "proof_id") for value in self.proof_ids)
        projection_ids = tuple(
            _token(value, "affected_projection_id")
            for value in self.affected_projection_ids
        )
        if len(set(proof_ids)) != len(proof_ids):
            raise ValueError("proof_ids must not contain duplicates")
        if len(set(projection_ids)) != len(projection_ids):
            raise ValueError("affected_projection_ids must not contain duplicates")
        if self.equivalence_status is IdentityEquivalenceStatus.EQUIVALENT and len(new_ids) != 1:
            raise ValueError("equivalent row must name exactly one new identity")
        if self.equivalence_status is IdentityEquivalenceStatus.SPLIT and len(new_ids) < 2:
            raise ValueError("split row must name at least two new identities")
        if self.equivalence_status in {
            IdentityEquivalenceStatus.NOT_EQUIVALENT,
            IdentityEquivalenceStatus.UNRESOLVED,
        } and new_ids:
            raise ValueError(
                f"{self.equivalence_status.value} row cannot claim a new identity"
            )
        object.__setattr__(self, "old_id", old_id)
        object.__setattr__(self, "new_ids", tuple(sorted(new_ids)))
        object.__setattr__(self, "proof_ids", tuple(sorted(proof_ids)))
        object.__setattr__(self, "affected_projection_ids", tuple(sorted(projection_ids)))

    def to_projection(self) -> dict[str, JsonValue]:
        return {
            "old_id": self.old_id,
            "new_ids": list(self.new_ids),
            "equivalence_status": self.equivalence_status.value,
            "proof_ids": list(self.proof_ids),
            "affected_projection_ids": list(self.affected_projection_ids),
        }


@dataclass(frozen=True, slots=True, match_args=False)
class IdentityCrosswalk:
    """A total, source/evidence-bound old→new identity-schema crosswalk."""

    old_schema: str
    new_schema: str
    old_population_ids: tuple[str, ...]
    new_population_ids: tuple[str, ...]
    rows: tuple[IdentityCrosswalkRow, ...]
    crosswalk_root: str = field(init=False)

    schema: ClassVar[str] = _CROSSWALK_SCHEMA
    replay_authorized: ClassVar[bool] = False

    def __post_init__(self) -> None:
        old_schema = _token(self.old_schema, "old_schema")
        new_schema = _token(self.new_schema, "new_schema")
        if old_schema == new_schema:
            raise IdentityCrosswalkError("old_schema and new_schema must differ")
        old_population = tuple(
            _content_hash(value, "old_population_id")
            for value in self.old_population_ids
        )
        new_population = tuple(
            _content_hash(value, "new_population_id")
            for value in self.new_population_ids
        )
        if len(set(old_population)) != len(old_population):
            raise IdentityCrosswalkError("old_population_ids must be unique")
        if len(set(new_population)) != len(new_population):
            raise IdentityCrosswalkError("new_population_ids must be unique")
        rows = tuple(self.rows)
        if not all(type(row) is IdentityCrosswalkRow for row in rows):
            raise TypeError("rows must contain exact IdentityCrosswalkRow values")
        row_old_ids = tuple(row.old_id for row in rows)
        if len(set(row_old_ids)) != len(row_old_ids):
            raise IdentityCrosswalkError("each old identity must appear exactly once")
        if set(row_old_ids) != set(old_population):
            missing = sorted(set(old_population) - set(row_old_ids))
            extra = sorted(set(row_old_ids) - set(old_population))
            raise IdentityCrosswalkError(
                "crosswalk old population is not total: "
                f"missing={missing!r} extra={extra!r}"
            )
        new_set = set(new_population)
        referenced: list[str] = []
        for row in rows:
            if any(new_id not in new_set for new_id in row.new_ids):
                raise IdentityCrosswalkError(
                    f"row {row.old_id} references a new identity outside the population"
                )
            referenced.extend(row.new_ids)
        referenced_set = set(referenced)
        if referenced_set != new_set:
            raise IdentityCrosswalkError(
                "crosswalk new population is not total: "
                f"missing={sorted(new_set - referenced_set)!r} "
                f"unowned={sorted(referenced_set - new_set)!r}"
            )
        predecessor_counts = Counter(referenced)
        for row in rows:
            if any(
                predecessor_counts[new_id] > 1
                and row.equivalence_status is not IdentityEquivalenceStatus.MERGED
                for new_id in row.new_ids
            ):
                raise IdentityCrosswalkError(
                    "a new identity with multiple predecessors requires MERGED rows"
                )
        object.__setattr__(self, "old_schema", old_schema)
        object.__setattr__(self, "new_schema", new_schema)
        object.__setattr__(self, "old_population_ids", tuple(sorted(old_population)))
        object.__setattr__(self, "new_population_ids", tuple(sorted(new_population)))
        object.__setattr__(self, "rows", tuple(sorted(rows, key=lambda row: row.old_id)))
        object.__setattr__(self, "crosswalk_root", self.recompute_root())

    def with_fields(self, **changes: object) -> "IdentityCrosswalk":
        """Named successor: patch init fields; recomputes crosswalk_root."""
        allowed = {
            "old_schema",
            "new_schema",
            "old_population_ids",
            "new_population_ids",
            "rows",
        }
        unknown = set(changes) - allowed
        if unknown:
            raise TypeError(
                "IdentityCrosswalk.with_fields() got unexpected field(s): "
                + ", ".join(sorted(unknown))
            )
        return replace(self, **changes)  # type: ignore[arg-type]

    def recompute_root(self) -> str:
        payload: dict[str, JsonValue] = {
            "schema": self.schema,
            "old_schema": self.old_schema,
            "new_schema": self.new_schema,
            "old_population_ids": list(self.old_population_ids),
            "new_population_ids": list(self.new_population_ids),
            "rows": [row.to_projection() for row in self.rows],
        }
        digest = hashlib.sha256()
        digest.update(b"lawvm:identity_crosswalk:\x00")
        digest.update(canonical_json_bytes(payload))
        return "sha256:" + digest.hexdigest()

    def to_projection(self) -> dict[str, JsonValue]:
        return {
            "schema": self.schema,
            "old_schema": self.old_schema,
            "new_schema": self.new_schema,
            "old_population_ids": list(self.old_population_ids),
            "new_population_ids": list(self.new_population_ids),
            "rows": [row.to_projection() for row in self.rows],
            "crosswalk_root": self.crosswalk_root,
        }


__all__ = [
    "AddressAssignmentId",
    "IdentityCrosswalk",
    "IdentityCrosswalkError",
    "IdentityCrosswalkRow",
    "IdentityComputationStatus",
    "CreationAnchorKind",
    "IdentityEquivalenceStatus",
    "IdentityNotComputedResidual",
    "IntrinsicIdentityResidual",
    "OccupancyBindingStatus",
    "ProvisionEntityId",
    "ProvisionIdentityError",
    "ProvisionIncarnationId",
    "ProvisionVersionId",
    "SelectionDisposition",
]
