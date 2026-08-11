"""Qualification evidence for the selected-state to CNF identity join.

The constructive CNF adapter accepts an explicit
``CNFNodeIdentityBinding`` for every node in a materialized ``IRNode`` tree.
This module records whether an existing legal-state owner can actually supply
those rows.  It is deliberately an observation-only seam: it does not derive
identity or occupancy, call replay, select a source, or parse text.

The current FI and UK products expose an immutable materialized tree, an
address-keyed timeline, and migration-event evidence, but no node-to-intrinsic
identity/occupancy binding.  A real product therefore receives a typed blocker
with the exact join contract needed to qualify it.  Labels, ``eId``/``id``,
tree position, rendered text, and Python object identity are explicitly
forbidden as semantic identity substitutes.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import StrEnum
from typing import ClassVar, Final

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
from lawvm.substrate.canonical_json import JsonValue
from lawvm.substrate.roots import leaf_hash


CNF_SELECTED_STATE_QUALIFICATION_SCHEMA: Final[str] = (
    "lawvm.cnf.selected_state_qualification.internal.v0"
)
CNF_IDENTITY_JOIN_RULE_ID: Final[str] = "cnf.selected_state.identity_owner_join.v0"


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


def _token(value: object, field_name: str) -> str:
    if type(value) is not str:
        raise CNFSelectedStateQualificationError(
            f"{field_name} must be an exact string"
        )
    if not value or value != value.strip() or "\x00" in value:
        raise CNFSelectedStateQualificationError(
            f"{field_name} must be non-empty canonical text"
        )
    return value


@dataclass(frozen=True, slots=True)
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
        if not required_fields or any(
            type(item) is not str or not item.strip() for item in required_fields
        ):
            raise CNFSelectedStateQualificationError(
                "join.required_fields must contain canonical strings"
            )
        if not forbidden or any(
            type(item) is not str or not item.strip() for item in forbidden
        ):
            raise CNFSelectedStateQualificationError(
                "join.forbidden_derivations must contain canonical strings"
            )
        object.__setattr__(self, "required_fields", required_fields)
        object.__setattr__(self, "forbidden_derivations", forbidden)
        object.__setattr__(
            self,
            "requirement_id",
            leaf_hash("cnf.selected_state.identity_join_requirement", self.to_canonical_dict()),
        )

    def to_canonical_dict(self) -> dict[str, JsonValue]:
        return {
            "schema": CNF_SELECTED_STATE_QUALIFICATION_SCHEMA + ".join",
            "rule_id": self.rule_id,
            "binding_schema": self.binding_schema,
            "required_fields": list(self.required_fields),
            "forbidden_derivations": list(self.forbidden_derivations),
            "replay_authorized": False,
        }


@dataclass(frozen=True, slots=True)
class CNFSelectedStateOwnerEvidence:
    """Typed evidence exposed by a materialized-state owner.

    ``identity_bindings`` is the only positive identity input.  The optional
    identity ledger and timeline rows are evidence about currently exposed
    owners; neither is treated as a substitute for the bindings.  In
    particular, an address-keyed timeline and a migration ledger do not prove
    intrinsic node identity or occupancy.
    """

    owner_name: str
    materialized_root: IRNode
    identity_bindings: tuple[CNFNodeIdentityBinding, ...] = ()
    lineage_ledger: IdentityLedger | None = None
    timeline_rows: tuple[ProvisionTimeline, ...] = ()

    authorizes_mutation: ClassVar[bool] = False
    replay_authorized: ClassVar[bool] = False

    def __post_init__(self) -> None:
        object.__setattr__(self, "owner_name", _token(self.owner_name, "owner_name"))
        if type(self.materialized_root) is not IRNode:
            raise CNFSelectedStateQualificationError(
                "owner.materialized_root must be exactly IRNode"
            )
        bindings = tuple(self.identity_bindings)
        if any(type(item) is not CNFNodeIdentityBinding for item in bindings):
            raise CNFSelectedStateQualificationError(
                "owner.identity_bindings must contain CNFNodeIdentityBinding values"
            )
        if self.lineage_ledger is not None and type(self.lineage_ledger) is not IdentityLedger:
            raise CNFSelectedStateQualificationError(
                "owner.lineage_ledger must be exactly IdentityLedger or None"
            )
        timeline_rows = tuple(self.timeline_rows)
        if any(type(item) is not ProvisionTimeline for item in timeline_rows):
            raise CNFSelectedStateQualificationError(
                "owner.timeline_rows must contain ProvisionTimeline values"
            )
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
            "lineage_event_count": self.lineage_event_count,
            "intrinsic_identity_residual_count": self.intrinsic_identity_residual_count,
            "timeline_row_count": len(self.timeline_rows),
            "replay_authorized": False,
        }


@dataclass(frozen=True, slots=True)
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
    blocker_id: str = field(init=False)

    authorizes_mutation: ClassVar[bool] = False
    replay_authorized: ClassVar[bool] = False

    def __post_init__(self) -> None:
        if type(self.code) is not CNFQualificationCode:
            raise CNFSelectedStateQualificationError(
                "blocker.code must be exactly CNFQualificationCode"
            )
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
                raise CNFSelectedStateQualificationError(
                    f"blocker.{field_name} must be a non-negative integer"
                )
        missing_fields = tuple(self.missing_fields)
        if not missing_fields or any(
            type(item) is not str or not item.strip() for item in missing_fields
        ):
            raise CNFSelectedStateQualificationError(
                "blocker.missing_fields must contain canonical strings"
            )
        object.__setattr__(self, "missing_fields", missing_fields)
        object.__setattr__(self, "detail", _token(self.detail, "blocker.detail"))
        object.__setattr__(
            self,
            "blocker_id",
            leaf_hash("cnf.selected_state.qualification_blocker", self.to_canonical_dict()),
        )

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
            "replay_authorized": False,
        }


@dataclass(frozen=True, slots=True)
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
            raise CNFSelectedStateQualificationError(
                "qualification.status must be CNFQualificationStatus"
            )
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
            raise CNFSelectedStateQualificationError(
                "qualification.blockers must contain typed blockers"
            )
        if self.status is CNFQualificationStatus.QUALIFIED and blockers:
            raise CNFSelectedStateQualificationError(
                "qualified result cannot carry qualification blockers"
            )
        if self.status is CNFQualificationStatus.BLOCKED and not blockers:
            raise CNFSelectedStateQualificationError(
                "blocked result must carry qualification blockers"
            )
        object.__setattr__(self, "blockers", blockers)
        object.__setattr__(
            self,
            "qualification_root",
            leaf_hash("cnf.selected_state.qualification", self.to_canonical_dict()),
        )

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
        raise CNFSelectedStateQualificationError(
            "owner must be exactly CNFSelectedStateOwnerEvidence"
        )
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
    blockers: list[CNFQualificationBlocker] = []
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
                    "entity_id, incarnation_id, and occupancy"
                ),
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
                detail=(
                    "selected-state adapter emitted blocking residuals; "
                    "the owner join cannot be qualified"
                ),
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
    "CNFQualificationBlocker",
    "CNFQualificationCode",
    "CNFQualificationStatus",
    "CNFSelectedStateOwnerEvidence",
    "CNFSelectedStateQualification",
    "CNFSelectedStateQualificationError",
    "CNF_IDENTITY_JOIN_RULE_ID",
    "CNF_SELECTED_STATE_QUALIFICATION_SCHEMA",
    "qualify_materialized_ir_owner",
]
