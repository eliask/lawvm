"""Qualification evidence for the selected-state to CNF identity join.

The constructive CNF adapter accepts an explicit
``CNFNodeIdentityBinding`` for every node in a materialized ``IRNode`` tree.
This module records whether an existing legal-state owner can actually supply
those rows.  It is deliberately an observation-only seam: it does not derive
identity or occupancy, call replay, select a source, or parse text.

The current FI and UK products expose an immutable materialized tree, an
address-keyed timeline, and migration-event evidence, but no node-to-intrinsic
identity/occupancy binding.  A real product therefore receives a typed blocker
with the exact join contract needed to qualify it.  The explicit owner
crosswalk below is the strongest reusable contract from the existing
provision-identity, lineage, and operation crosswalk carriers; it remains
blocked unless each row itself names the node handle, intrinsic entity and
incarnation, and occupancy.  Labels, ``eId``/``id``, tree position, rendered
text, and Python object identity are explicitly forbidden as semantic identity
substitutes.
"""

from dataclasses import dataclass, field, replace
from enum import StrEnum
from typing import ClassVar, Final

from lawvm.substrate.canonical_json import JsonValue

from lawvm.core.cnf_foundation import (
    CNFProfile,
    CNFSelectedStateContext,
    CONSERVATIVE_PROFILE,
)
from lawvm.core.cnf_selected_state_adapter import (
    CNFAdapterResidualCode,
    CNFNodeIdentityBinding,
    CNFSelectedStateAdapterResult,
    CNFSelectedStateProjection,
    project_materialized_ir_to_cnf,
)
from lawvm.core.identity_ledger import IdentityLedger
from lawvm.core.ir import IRNode, ProvisionTimeline
from lawvm.core.operation_calculus import OperationIdentityCrosswalk
from lawvm.core.provision_identity import (
    AddressAssignmentId,
    IdentityCrosswalk,
    ProvisionEntityId,
    ProvisionIncarnationId,
)
from lawvm.substrate.roots import leaf_hash

CNF_SELECTED_STATE_QUALIFICATION_SCHEMA: Final[str] = "lawvm.cnf.selected_state_qualification.internal.v0"
CNF_IDENTITY_JOIN_RULE_ID: Final[str] = "cnf.selected_state.identity_owner_join.v0"
CNF_OWNER_CROSSWALK_SCHEMA: Final[str] = "lawvm.cnf.selected_state.owner_crosswalk.internal.v0"
CNF_OWNER_CROSSWALK_RULE_ID: Final[str] = "cnf.selected_state.owner_crosswalk.v0"


class CNFSelectedStateQualificationError(ValueError):
    """Malformed selected-state qualification input."""


class CNFQualificationStatus(StrEnum):
    """Whether the materialized-state identity join is complete."""

    QUALIFIED = "qualified"
    BLOCKED = "blocked"


class CNFQualificationCode(StrEnum):
    """Typed qualification blockers; none authorize replay or publication."""

    MISSING_OWNER_BINDINGS = "CNF.QUALIFICATION_MISSING_OWNER_BINDINGS"
    INCOMPLETE_OWNER_BINDINGS = "CNF.QUALIFICATION_INCOMPLETE_OWNER_BINDINGS"
    UNBOUND_LINEAGE_OWNER = "CNF.QUALIFICATION_UNBOUND_LINEAGE_OWNER"
    ADAPTER_RESIDUAL = "CNF.QUALIFICATION_ADAPTER_RESIDUAL"
    OWNER_CROSSWALK_INCOMPLETE = "CNF.QUALIFICATION_OWNER_CROSSWALK_INCOMPLETE"
    OWNER_CROSSWALK_MISMATCH = "CNF.QUALIFICATION_OWNER_CROSSWALK_MISMATCH"


_REQUIRED_JOIN_FIELDS: Final[tuple[str, ...]] = (
    "materialized_ir_node_handle (ephemeral join handle only)",
    "owner_identity.entity_id",
    "owner_identity.incarnation_id",
    "owner_occupancy",
)
_FORBIDDEN_IDENTITY_DERIVATIONS: Final[tuple[str, ...]] = (
    "IRNode.label",
    "IRNode.attrs[eId or id]",
    "tree position or traversal order",
    "rendered or source text",
    "Python object identity as a persisted key",
)


def _token(value: JsonValue, field_name: str) -> str:
    if type(value) is not str:
        raise CNFSelectedStateQualificationError(f"{field_name} must be an exact string")
    if not value or value != value.strip() or "\x00" in value:
        raise CNFSelectedStateQualificationError(f"{field_name} must be non-empty canonical text")
    return value


def _optional_hash(value: JsonValue, field_name: str) -> str | None:
    """Validate an optional content hash carried as evidence.

    Crosswalk roots are evidence commitments, not permits.  Keeping the
    validation local avoids accepting a lookalike string and later treating it
    as a stable owner reference.
    """

    if value is None:
        return None
    if type(value) is not str or not value.startswith("sha256:") or len(value) != 71:
        raise CNFSelectedStateQualificationError(f"{field_name} must be a sha256 content hash or None")
    try:
        int(value[7:], 16)
    except ValueError as exc:
        raise CNFSelectedStateQualificationError(f"{field_name} must contain a hexadecimal digest") from exc
    return value


@dataclass(frozen=True, slots=True, match_args=False)
class CNFIdentityJoinRequirement:
    """The explicit owner-to-materialized-node join needed for CNF input.

    ``materialized_ir_node_handle`` is intentionally described as ephemeral:
    it is only the lookup handle while the owner supplies the stable fields.
    The handle, a label, or a source locator can never become the identity.
    """

    rule_id: str = CNF_IDENTITY_JOIN_RULE_ID
    binding_schema: str = "lawvm.cnf.selected_state_adapter.v0"
    required_fields: tuple[str, ...] = _REQUIRED_JOIN_FIELDS
    forbidden_derivations: tuple[str, ...] = _FORBIDDEN_IDENTITY_DERIVATIONS
    requirement_id: str = field(init=False)

    authorizes_mutation: ClassVar[bool] = False
    replay_authorized: ClassVar[bool] = False

    def __post_init__(self) -> None:
        object.__setattr__(self, "rule_id", _token(self.rule_id, "join.rule_id"))
        object.__setattr__(
            self,
            "binding_schema",
            _token(self.binding_schema, "join.binding_schema"),
        )
        required_fields = tuple(self.required_fields)
        forbidden = tuple(self.forbidden_derivations)
        if not required_fields or any(type(item) is not str or not item.strip() for item in required_fields):
            raise CNFSelectedStateQualificationError("join.required_fields must contain canonical strings")
        if not forbidden or any(type(item) is not str or not item.strip() for item in forbidden):
            raise CNFSelectedStateQualificationError("join.forbidden_derivations must contain canonical strings")
        object.__setattr__(self, "required_fields", required_fields)
        object.__setattr__(self, "forbidden_derivations", forbidden)
        object.__setattr__(
            self,
            "requirement_id",
            leaf_hash("cnf.selected_state.identity_join_requirement", self.to_canonical_dict()),
        )

    def with_fields(self, **changes: object) -> "CNFIdentityJoinRequirement":
        """Named successor: patch init fields; recomputes requirement_id."""
        allowed = {
            "rule_id",
            "binding_schema",
            "required_fields",
            "forbidden_derivations",
        }
        unknown = set(changes) - allowed
        if unknown:
            raise TypeError(
                "CNFIdentityJoinRequirement.with_fields() got unexpected field(s): "
                + ", ".join(sorted(unknown))
            )
        return replace(self, **changes)  # type: ignore[arg-type]

    def to_canonical_dict(self) -> dict[str, JsonValue]:
        return {
            "schema": CNF_SELECTED_STATE_QUALIFICATION_SCHEMA + ".join",
            "rule_id": self.rule_id,
            "binding_schema": self.binding_schema,
            "required_fields": list(self.required_fields),
            "forbidden_derivations": list(self.forbidden_derivations),
            "replay_authorized": False,
        }


@dataclass(frozen=True, slots=True, match_args=False)
class CNFSelectedStateOwnerCrosswalkRow:
    """One explicit node-to-intrinsic owner crosswalk row.

    The row is the smallest useful bridge from the observation-only identity
    algebra to the selected-state adapter.  ``binding.node`` is an ephemeral
    join handle; the provision-identity and address-assignment carriers are
    the owner evidence.  No value is derived from an IR label, eId/id,
    traversal position, rendered text, or Python object identity.

    ``assignment`` and ``lineage_event_ids`` are locator/lineage evidence only.
    They do not replace the explicit binding, and an operation crosswalk is
    retained by :class:`CNFSelectedStateOwnerCrosswalk` for the same reason.
    """

    binding: CNFNodeIdentityBinding
    entity: ProvisionEntityId
    incarnation: ProvisionIncarnationId
    assignment: AddressAssignmentId | None = None
    lineage_event_ids: tuple[str, ...] = ()
    row_id: str = field(init=False)

    authorizes_mutation: ClassVar[bool] = False
    replay_authorized: ClassVar[bool] = False

    def __post_init__(self) -> None:
        if type(self.binding) is not CNFNodeIdentityBinding:
            raise CNFSelectedStateQualificationError("crosswalk row.binding must be exactly CNFNodeIdentityBinding")
        if type(self.entity) is not ProvisionEntityId:
            raise CNFSelectedStateQualificationError("crosswalk row.entity must be exactly ProvisionEntityId")
        if type(self.incarnation) is not ProvisionIncarnationId:
            raise CNFSelectedStateQualificationError("crosswalk row.incarnation must be exactly ProvisionIncarnationId")
        if self.incarnation.entity.entity_id != self.entity.entity_id:
            raise CNFSelectedStateQualificationError("crosswalk row incarnation does not belong to row entity")
        if self.binding.identity.entity_id != self.entity.entity_id:
            raise CNFSelectedStateQualificationError("crosswalk row binding entity differs from owner entity")
        if self.binding.identity.incarnation_id != self.incarnation.incarnation_id:
            raise CNFSelectedStateQualificationError("crosswalk row binding incarnation differs from owner incarnation")
        if self.assignment is not None:
            if type(self.assignment) is not AddressAssignmentId:
                raise CNFSelectedStateQualificationError("crosswalk row.assignment must be AddressAssignmentId or None")
            if self.assignment.incarnation.incarnation_id != self.incarnation.incarnation_id:
                raise CNFSelectedStateQualificationError("crosswalk row assignment does not belong to row incarnation")
        lineage_event_ids = tuple(self.lineage_event_ids)
        if any(type(value) is not str or not value or value != value.strip() for value in lineage_event_ids):
            raise CNFSelectedStateQualificationError("crosswalk row.lineage_event_ids must contain canonical strings")
        if len(set(lineage_event_ids)) != len(lineage_event_ids):
            raise CNFSelectedStateQualificationError("crosswalk row.lineage_event_ids must not repeat an event")
        object.__setattr__(self, "lineage_event_ids", lineage_event_ids)
        object.__setattr__(
            self,
            "row_id",
            leaf_hash(
                CNF_OWNER_CROSSWALK_RULE_ID + ".row",
                self.to_canonical_dict(),
            ),
        )

    def with_fields(self, **changes: object) -> "CNFSelectedStateOwnerCrosswalkRow":
        """Named successor: patch init fields; recomputes row_id."""
        allowed = {
            "binding",
            "entity",
            "incarnation",
            "assignment",
            "lineage_event_ids",
        }
        unknown = set(changes) - allowed
        if unknown:
            raise TypeError(
                "CNFSelectedStateOwnerCrosswalkRow.with_fields() got unexpected field(s): "
                + ", ".join(sorted(unknown))
            )
        return replace(self, **changes)  # type: ignore[arg-type]

    def to_canonical_dict(self) -> dict[str, JsonValue]:
        return {
            "schema": CNF_OWNER_CROSSWALK_SCHEMA + ".row",
            "identity": self.binding.identity.to_canonical_dict(),
            "occupancy": self.binding.occupancy,
            "entity_id": self.entity.entity_id,
            "incarnation_id": self.incarnation.incarnation_id,
            "assignment": (self.assignment.to_projection() if self.assignment is not None else None),
            "lineage_event_ids": list(self.lineage_event_ids),
            "replay_authorized": False,
        }


@dataclass(frozen=True, slots=True, match_args=False)
class CNFSelectedStateOwnerCrosswalk:
    """A re-derivable, non-authorizing owner-to-node crosswalk.

    ``rows`` carry the explicit node join and intrinsic entity/incarnation
    evidence.  ``lineage_crosswalk`` and ``operation_crosswalks`` are retained
    as existing migration/effect evidence; neither can authorize a row or
    manufacture a missing binding.  In particular, an address-only migration
    event or an old operation id never becomes node identity here.
    """

    rows: tuple[CNFSelectedStateOwnerCrosswalkRow, ...]
    lineage_crosswalk: IdentityCrosswalk | None = None
    operation_crosswalks: tuple[OperationIdentityCrosswalk, ...] = ()
    rule_id: str = CNF_OWNER_CROSSWALK_RULE_ID
    crosswalk_root: str = field(init=False)

    authorizes_mutation: ClassVar[bool] = False
    replay_authorized: ClassVar[bool] = False

    def __post_init__(self) -> None:
        rows = tuple(self.rows)
        if any(type(row) is not CNFSelectedStateOwnerCrosswalkRow for row in rows):
            raise CNFSelectedStateQualificationError("crosswalk.rows must contain exact owner crosswalk rows")
        if self.lineage_crosswalk is not None and type(self.lineage_crosswalk) is not IdentityCrosswalk:
            raise CNFSelectedStateQualificationError("crosswalk.lineage_crosswalk must be IdentityCrosswalk or None")
        operation_crosswalks = tuple(self.operation_crosswalks)
        if any(type(item) is not OperationIdentityCrosswalk for item in operation_crosswalks):
            raise CNFSelectedStateQualificationError(
                "crosswalk.operation_crosswalks must contain exact OperationIdentityCrosswalk values"
            )
        if self.rule_id != CNF_OWNER_CROSSWALK_RULE_ID:
            raise CNFSelectedStateQualificationError("crosswalk.rule_id is outside this audit lane")
        object.__setattr__(self, "rows", rows)
        object.__setattr__(self, "operation_crosswalks", operation_crosswalks)
        object.__setattr__(
            self,
            "crosswalk_root",
            leaf_hash(CNF_OWNER_CROSSWALK_RULE_ID, self.to_canonical_dict()),
        )

    def with_fields(self, **changes: object) -> "CNFSelectedStateOwnerCrosswalk":
        """Named successor: patch init fields; recomputes crosswalk_root."""
        allowed = {
            "authorizes_mutation",
            "lineage_crosswalk",
            "operation_crosswalks",
            "replay_authorized",
            "rows",
            "rule_id"
        }
        unknown = set(changes) - allowed
        if unknown:
            raise TypeError(
                "CNFSelectedStateOwnerCrosswalk.with_fields() got unexpected field(s): "
                + ", ".join(sorted(unknown))
            )
        return replace(self, **changes)  # type: ignore[arg-type]

    @property
    def bindings(self) -> tuple[CNFNodeIdentityBinding, ...]:
        """Return only the explicitly supplied node bindings.

        This is a projection of the rows, never an identity derivation.  The
        adapter still validates coverage, duplicate handles, and structural
        integrity when these bindings are consumed.
        """

        return tuple(row.binding for row in self.rows)

    @property
    def lineage_event_count(self) -> int:
        return sum(len(row.lineage_event_ids) for row in self.rows)

    def to_canonical_dict(self) -> dict[str, JsonValue]:
        # Sort only for commitment determinism; row order remains the caller's
        # ephemeral join order and never participates in identity.
        rows = sorted(self.rows, key=lambda row: row.row_id)
        operations = sorted(
            self.operation_crosswalks,
            key=lambda item: (
                item.effect_id,
                item.occurrence_id or "",
                item.old_op_id,
                item.old_sequence,
            ),
        )
        return {
            "schema": CNF_OWNER_CROSSWALK_SCHEMA,
            "rule_id": self.rule_id,
            "rows": [row.to_canonical_dict() for row in rows],
            "lineage_crosswalk_root": (
                self.lineage_crosswalk.crosswalk_root if self.lineage_crosswalk is not None else None
            ),
            "operation_crosswalks": [item.to_projection() for item in operations],
            "replay_authorized": False,
        }


@dataclass(frozen=True, slots=True, match_args=False)
class CNFSelectedStateOwnerEvidence:
    """Typed evidence exposed by a materialized-state owner.

    ``identity_bindings`` is the only positive identity input.  The optional
    owner crosswalk is an explicit, re-derivable source for those same
    bindings, backed by the observation-only provision-identity carriers.  It
    does not derive a binding from an address or operation id.  The identity
    ledger and timeline rows remain evidence about currently exposed owners;
    neither is treated as a substitute for the bindings.  In particular, an
    address-keyed timeline and a migration ledger do not prove intrinsic node
    identity or occupancy.
    """

    owner_name: str
    materialized_root: IRNode
    identity_bindings: tuple[CNFNodeIdentityBinding, ...] = ()
    lineage_ledger: IdentityLedger | None = None
    timeline_rows: tuple[ProvisionTimeline, ...] = ()
    owner_crosswalk: CNFSelectedStateOwnerCrosswalk | None = None

    authorizes_mutation: ClassVar[bool] = False
    replay_authorized: ClassVar[bool] = False

    def __post_init__(self) -> None:
        object.__setattr__(self, "owner_name", _token(self.owner_name, "owner_name"))
        if type(self.materialized_root) is not IRNode:
            raise CNFSelectedStateQualificationError("owner.materialized_root must be exactly IRNode")
        bindings = tuple(self.identity_bindings)
        if any(type(item) is not CNFNodeIdentityBinding for item in bindings):
            raise CNFSelectedStateQualificationError(
                "owner.identity_bindings must contain CNFNodeIdentityBinding values"
            )
        if self.lineage_ledger is not None and type(self.lineage_ledger) is not IdentityLedger:
            raise CNFSelectedStateQualificationError("owner.lineage_ledger must be exactly IdentityLedger or None")
        timeline_rows = tuple(self.timeline_rows)
        if any(type(item) is not ProvisionTimeline for item in timeline_rows):
            raise CNFSelectedStateQualificationError("owner.timeline_rows must contain ProvisionTimeline values")
        if self.owner_crosswalk is not None and type(self.owner_crosswalk) is not CNFSelectedStateOwnerCrosswalk:
            raise CNFSelectedStateQualificationError(
                "owner.owner_crosswalk must be CNFSelectedStateOwnerCrosswalk or None"
            )
        if not bindings and self.owner_crosswalk is not None:
            # The crosswalk rows are explicit owner bindings, not a fallback
            # synthesized from labels/eIds/position/text.  Expose them on the
            # established field so existing frontier checks inspect exactly
            # the same rows as selected-state qualification.
            bindings = self.owner_crosswalk.bindings
        object.__setattr__(self, "identity_bindings", bindings)
        object.__setattr__(self, "timeline_rows", timeline_rows)

    @property
    def lineage_event_count(self) -> int:
        return len(self.lineage_ledger.events) if self.lineage_ledger is not None else 0

    @property
    def intrinsic_identity_residual_count(self) -> int:
        if self.lineage_ledger is None:
            return 0
        return len(self.lineage_ledger.intrinsic_identity_residuals)

    def to_canonical_dict(self) -> dict[str, JsonValue]:
        return {
            "schema": CNF_SELECTED_STATE_QUALIFICATION_SCHEMA + ".owner_evidence",
            "owner_name": self.owner_name,
            "identity_binding_count": len(self.identity_bindings),
            "owner_crosswalk_root": (self.owner_crosswalk.crosswalk_root if self.owner_crosswalk is not None else None),
            "owner_crosswalk_lineage_event_count": (
                self.owner_crosswalk.lineage_event_count if self.owner_crosswalk is not None else 0
            ),
            "owner_crosswalk_operation_count": (
                len(self.owner_crosswalk.operation_crosswalks) if self.owner_crosswalk is not None else 0
            ),
            "lineage_event_count": self.lineage_event_count,
            "intrinsic_identity_residual_count": self.intrinsic_identity_residual_count,
            "timeline_row_count": len(self.timeline_rows),
            "replay_authorized": False,
        }


@dataclass(frozen=True, slots=True, match_args=False)
class CNFQualificationBlocker:
    """One self-evidencing blocker for the selected-state owner join."""

    code: CNFQualificationCode
    owner_name: str
    materialized_node_count: int
    supplied_binding_count: int
    lineage_event_count: int
    intrinsic_identity_residual_count: int
    timeline_row_count: int
    missing_fields: tuple[str, ...]
    detail: str
    crosswalk_root: str | None = None
    blocker_id: str = field(init=False)

    authorizes_mutation: ClassVar[bool] = False
    replay_authorized: ClassVar[bool] = False

    def __post_init__(self) -> None:
        if type(self.code) is not CNFQualificationCode:
            raise CNFSelectedStateQualificationError("blocker.code must be exactly CNFQualificationCode")
        object.__setattr__(self, "owner_name", _token(self.owner_name, "blocker.owner_name"))
        numeric_fields = (
            ("materialized_node_count", self.materialized_node_count),
            ("supplied_binding_count", self.supplied_binding_count),
            ("lineage_event_count", self.lineage_event_count),
            (
                "intrinsic_identity_residual_count",
                self.intrinsic_identity_residual_count,
            ),
            ("timeline_row_count", self.timeline_row_count),
        )
        for field_name, value in numeric_fields:
            if type(value) is not int or value < 0:
                raise CNFSelectedStateQualificationError(f"blocker.{field_name} must be a non-negative integer")
        missing_fields = tuple(self.missing_fields)
        if not missing_fields or any(type(item) is not str or not item.strip() for item in missing_fields):
            raise CNFSelectedStateQualificationError("blocker.missing_fields must contain canonical strings")
        object.__setattr__(self, "missing_fields", missing_fields)
        object.__setattr__(self, "detail", _token(self.detail, "blocker.detail"))
        object.__setattr__(
            self,
            "crosswalk_root",
            _optional_hash(self.crosswalk_root, "blocker.crosswalk_root"),
        )
        object.__setattr__(
            self,
            "blocker_id",
            leaf_hash("cnf.selected_state.qualification_blocker", self.to_canonical_dict()),
        )

    def with_fields(self, **changes: object) -> "CNFQualificationBlocker":
        """Named successor: patch init fields; recomputes blocker_id."""
        allowed = {
            "code",
            "owner_name",
            "materialized_node_count",
            "supplied_binding_count",
            "lineage_event_count",
            "intrinsic_identity_residual_count",
            "timeline_row_count",
            "missing_fields",
            "detail",
            "crosswalk_root",
        }
        unknown = set(changes) - allowed
        if unknown:
            raise TypeError(
                "CNFQualificationBlocker.with_fields() got unexpected field(s): "
                + ", ".join(sorted(unknown))
            )
        return replace(self, **changes)  # type: ignore[arg-type]

    def to_canonical_dict(self) -> dict[str, JsonValue]:
        return {
            "schema": CNF_SELECTED_STATE_QUALIFICATION_SCHEMA + ".blocker",
            "code": self.code.value,
            "owner_name": self.owner_name,
            "materialized_node_count": self.materialized_node_count,
            "supplied_binding_count": self.supplied_binding_count,
            "lineage_event_count": self.lineage_event_count,
            "intrinsic_identity_residual_count": self.intrinsic_identity_residual_count,
            "timeline_row_count": self.timeline_row_count,
            "missing_fields": list(self.missing_fields),
            "detail": self.detail,
            "crosswalk_root": self.crosswalk_root,
            "replay_authorized": False,
        }


@dataclass(frozen=True, slots=True, match_args=False)
class CNFSelectedStateQualification:
    """Projection plus owner-qualification evidence."""

    status: CNFQualificationStatus
    owner: CNFSelectedStateOwnerEvidence
    join_requirement: CNFIdentityJoinRequirement
    projection: CNFSelectedStateProjection
    blockers: tuple[CNFQualificationBlocker, ...] = ()
    qualification_root: str = field(init=False)

    authorizes_mutation: ClassVar[bool] = False
    replay_authorized: ClassVar[bool] = False

    def __post_init__(self) -> None:
        if not isinstance(self.status, CNFQualificationStatus):
            raise CNFSelectedStateQualificationError("qualification.status must be CNFQualificationStatus")
        if type(self.owner) is not CNFSelectedStateOwnerEvidence:
            raise CNFSelectedStateQualificationError(
                "qualification.owner must be exactly CNFSelectedStateOwnerEvidence"
            )
        if type(self.join_requirement) is not CNFIdentityJoinRequirement:
            raise CNFSelectedStateQualificationError(
                "qualification.join_requirement must be exactly CNFIdentityJoinRequirement"
            )
        if type(self.projection) is not CNFSelectedStateProjection:
            raise CNFSelectedStateQualificationError(
                "qualification.projection must be exactly CNFSelectedStateProjection"
            )
        blockers = tuple(self.blockers)
        if any(type(item) is not CNFQualificationBlocker for item in blockers):
            raise CNFSelectedStateQualificationError("qualification.blockers must contain typed blockers")
        if self.status is CNFQualificationStatus.QUALIFIED and blockers:
            raise CNFSelectedStateQualificationError("qualified result cannot carry qualification blockers")
        if self.status is CNFQualificationStatus.BLOCKED and not blockers:
            raise CNFSelectedStateQualificationError("blocked result must carry qualification blockers")
        object.__setattr__(self, "blockers", blockers)
        object.__setattr__(
            self,
            "qualification_root",
            leaf_hash("cnf.selected_state.qualification", self.to_canonical_dict()),
        )

    def with_fields(self, **changes: object) -> "CNFSelectedStateQualification":
        """Named successor: patch init fields; recomputes qualification_root."""
        allowed = {
            "authorizes_mutation",
            "blockers",
            "join_requirement",
            "owner",
            "projection",
            "replay_authorized",
            "status"
        }
        unknown = set(changes) - allowed
        if unknown:
            raise TypeError(
                "CNFSelectedStateQualification.with_fields() got unexpected field(s): "
                + ", ".join(sorted(unknown))
            )
        return replace(self, **changes)  # type: ignore[arg-type]

    @property
    def qualified(self) -> bool:
        return self.status is CNFQualificationStatus.QUALIFIED

    def to_canonical_dict(self) -> dict[str, JsonValue]:
        return {
            "schema": CNF_SELECTED_STATE_QUALIFICATION_SCHEMA + ".result",
            "status": self.status.value,
            "owner": self.owner.to_canonical_dict(),
            "join_requirement_id": self.join_requirement.requirement_id,
            "projection_status": self.projection.projection.status,
            "adapter_status": self.projection.adaptation.status.value,
            "blockers": [item.blocker_id for item in self.blockers],
            "replay_authorized": False,
        }


def _binding_pairs_match(
    left: tuple[CNFNodeIdentityBinding, ...],
    right: tuple[CNFNodeIdentityBinding, ...],
) -> bool:
    """Compare explicit crosswalk/direct bindings without structural guessing."""

    if len(left) != len(right):
        return False
    return all(
        left_item.node is right_item.node
        and left_item.identity == right_item.identity
        and left_item.occupancy == right_item.occupancy
        for left_item, right_item in zip(left, right, strict=True)
    )


def qualify_materialized_ir_owner(
    owner: CNFSelectedStateOwnerEvidence,
    *,
    legal_state_root: str,
    context: CNFSelectedStateContext,
    profile: CNFProfile = CONSERVATIVE_PROFILE,
    expected_context: CNFSelectedStateContext | None = None,
) -> CNFSelectedStateQualification:
    """Qualify one existing materialized-state owner for CNF projection.

    A positive result requires one explicit binding per materialized node and
    no unbound lineage residual.  With no such owner, the projection remains
    fully accounted but blocked; no label/eId/position/text fallback is
    attempted.
    """

    if type(owner) is not CNFSelectedStateOwnerEvidence:
        raise CNFSelectedStateQualificationError("owner must be exactly CNFSelectedStateOwnerEvidence")
    projection = project_materialized_ir_to_cnf(
        owner.materialized_root,
        legal_state_root=legal_state_root,
        context=context,
        identity_bindings=owner.identity_bindings,
        profile=profile,
        expected_context=expected_context,
        strict=True,
    )
    adaptation: CNFSelectedStateAdapterResult = projection.adaptation
    node_count = len(adaptation.selected_state.units)
    adapter_codes = {item.code for item in adaptation.residuals}
    crosswalk_root = owner.owner_crosswalk.crosswalk_root if owner.owner_crosswalk is not None else None
    blockers: list[CNFQualificationBlocker] = []
    if owner.owner_crosswalk is not None and not owner.owner_crosswalk.rows:
        blockers.append(
            CNFQualificationBlocker(
                code=CNFQualificationCode.OWNER_CROSSWALK_INCOMPLETE,
                owner_name=owner.owner_name,
                materialized_node_count=node_count,
                supplied_binding_count=len(owner.identity_bindings),
                lineage_event_count=owner.lineage_event_count,
                intrinsic_identity_residual_count=owner.intrinsic_identity_residual_count,
                timeline_row_count=len(owner.timeline_rows),
                missing_fields=(
                    "owner_crosswalk.rows",
                    "owner_identity.entity_id",
                    "owner_identity.incarnation_id",
                    "owner_occupancy",
                ),
                detail=(
                    "owner crosswalk carries no explicit node-to-entity/incarnation "
                    "rows; lineage and operation crosswalk evidence cannot fill the join"
                ),
                crosswalk_root=crosswalk_root,
            )
        )
    elif (
        owner.owner_crosswalk is not None
        and owner.identity_bindings
        and not _binding_pairs_match(
            owner.identity_bindings,
            owner.owner_crosswalk.bindings,
        )
    ):
        blockers.append(
            CNFQualificationBlocker(
                code=CNFQualificationCode.OWNER_CROSSWALK_MISMATCH,
                owner_name=owner.owner_name,
                materialized_node_count=node_count,
                supplied_binding_count=len(owner.identity_bindings),
                lineage_event_count=owner.lineage_event_count,
                intrinsic_identity_residual_count=owner.intrinsic_identity_residual_count,
                timeline_row_count=len(owner.timeline_rows),
                missing_fields=("owner_crosswalk.rows", "identity_bindings"),
                detail=(
                    "direct identity bindings and owner crosswalk rows disagree "
                    "on an explicit runtime join; neither source can silently win"
                ),
                crosswalk_root=crosswalk_root,
            )
        )
    if not owner.identity_bindings:
        blockers.append(
            CNFQualificationBlocker(
                code=CNFQualificationCode.MISSING_OWNER_BINDINGS,
                owner_name=owner.owner_name,
                materialized_node_count=node_count,
                supplied_binding_count=0,
                lineage_event_count=owner.lineage_event_count,
                intrinsic_identity_residual_count=owner.intrinsic_identity_residual_count,
                timeline_row_count=len(owner.timeline_rows),
                missing_fields=_REQUIRED_JOIN_FIELDS[1:],
                detail=(
                    "materialized-state owner exposed no CNFNodeIdentityBinding rows; "
                    "the exact owner join is one binding per IRNode carrying "
                    "entity_id, incarnation_id, and occupancy; an address/operation "
                    "crosswalk without explicit node rows is evidence only"
                ),
                crosswalk_root=crosswalk_root,
            )
        )
    elif adapter_codes.intersection(
        {
            CNFAdapterResidualCode.MISSING_BINDING,
            CNFAdapterResidualCode.PARENT_BINDING_MISSING,
            CNFAdapterResidualCode.DUPLICATE_BINDING,
            CNFAdapterResidualCode.ORPHAN_BINDING,
        }
    ):
        blockers.append(
            CNFQualificationBlocker(
                code=CNFQualificationCode.INCOMPLETE_OWNER_BINDINGS,
                owner_name=owner.owner_name,
                materialized_node_count=node_count,
                supplied_binding_count=len(owner.identity_bindings),
                lineage_event_count=owner.lineage_event_count,
                intrinsic_identity_residual_count=owner.intrinsic_identity_residual_count,
                timeline_row_count=len(owner.timeline_rows),
                missing_fields=_REQUIRED_JOIN_FIELDS[1:],
                detail=(
                    "owner bindings do not form a complete one-to-one node join; "
                    f"adapter residuals={','.join(sorted(code.value for code in adapter_codes))}"
                ),
                crosswalk_root=crosswalk_root,
            )
        )
    if owner.intrinsic_identity_residual_count:
        blockers.append(
            CNFQualificationBlocker(
                code=CNFQualificationCode.UNBOUND_LINEAGE_OWNER,
                owner_name=owner.owner_name,
                materialized_node_count=node_count,
                supplied_binding_count=len(owner.identity_bindings),
                lineage_event_count=owner.lineage_event_count,
                intrinsic_identity_residual_count=owner.intrinsic_identity_residual_count,
                timeline_row_count=len(owner.timeline_rows),
                missing_fields=("lineage-bound entity/incarnation continuity",),
                detail=(
                    "lineage owner exposes migration events but retains intrinsic "
                    "identity residuals; address continuity is not a node identity join"
                ),
                crosswalk_root=crosswalk_root,
            )
        )
    if adaptation.blocked and not blockers:
        blockers.append(
            CNFQualificationBlocker(
                code=CNFQualificationCode.ADAPTER_RESIDUAL,
                owner_name=owner.owner_name,
                materialized_node_count=node_count,
                supplied_binding_count=len(owner.identity_bindings),
                lineage_event_count=owner.lineage_event_count,
                intrinsic_identity_residual_count=owner.intrinsic_identity_residual_count,
                timeline_row_count=len(owner.timeline_rows),
                missing_fields=("adapter-owned structural input",),
                detail=("selected-state adapter emitted blocking residuals; the owner join cannot be qualified"),
                crosswalk_root=crosswalk_root,
            )
        )
    status = CNFQualificationStatus.BLOCKED if blockers else CNFQualificationStatus.QUALIFIED
    return CNFSelectedStateQualification(
        status=status,
        owner=owner,
        join_requirement=CNFIdentityJoinRequirement(),
        projection=projection,
        blockers=tuple(blockers),
    )


__all__ = [
    "CNFIdentityJoinRequirement",
    "CNFSelectedStateOwnerCrosswalk",
    "CNFSelectedStateOwnerCrosswalkRow",
    "CNFQualificationBlocker",
    "CNFQualificationCode",
    "CNFQualificationStatus",
    "CNFSelectedStateOwnerEvidence",
    "CNFSelectedStateQualification",
    "CNFSelectedStateQualificationError",
    "CNF_IDENTITY_JOIN_RULE_ID",
    "CNF_OWNER_CROSSWALK_RULE_ID",
    "CNF_OWNER_CROSSWALK_SCHEMA",
    "CNF_SELECTED_STATE_QUALIFICATION_SCHEMA",
    "qualify_materialized_ir_owner",
]
