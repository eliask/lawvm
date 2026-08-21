"""Read-only CNF owner-frontier qualification.

The CNF selected-state adapter needs three independent owner joins: intrinsic
entity/incarnation identity, occupancy, and the exact selected-state/account
context.  Existing replay products expose useful *evidence* for some of those
joins (migration events, address-keyed timelines, and rendered IR), but that
evidence is not an owner binding.  This module keeps the distinction explicit
without constructing a selected-state root or granting replay authority.

The report is intentionally a preflight account.  It is useful when a product
has to explain why CNF is blocked even when an earlier dossier prerequisite
(for example a missing state root) already prevents the full projection.  No
address, label, eId/id, traversal position, or text value is ever promoted to
identity or occupancy.
"""

from dataclasses import dataclass, field, replace
from enum import StrEnum
from typing import ClassVar, Final, TypeGuard, assert_never

from lawvm.substrate.canonical_json import JsonValue

from lawvm.core.cnf_replay_dossier import CNFReplayContextEvidence
from lawvm.core.cnf_foundation import CNF_OCCUPANCY_VALUES
from lawvm.core.cnf_selected_state_qualification import (
    CNFSelectedStateOwnerEvidence,
)
from lawvm.core.ir import IRNode
from lawvm.substrate.roots import leaf_hash

CNF_REPLAY_OWNER_FRONTIER_SCHEMA: Final[str] = (
    "lawvm.cnf.replay_owner_frontier.internal.v0"
)
CNF_REPLAY_OWNER_FRONTIER_RULE_ID: Final[str] = (
    "cnf.replay.owner_frontier_join.v0"
)

_DOMAIN = "cnf.replay_owner_frontier.v0"

_EVIDENCE_ONLY: Final[tuple[str, ...]] = (
    "IdentityLedger migration events (address continuity only)",
    "ProvisionTimeline rows keyed by LegalAddress",
    "IRNode.label",
    "IRNode.attrs[eId or id]",
    "rendered/source text",
)


class CNFReplayOwnerFrontierError(ValueError):
    """Malformed owner-frontier input."""


class CNFOwnerBindingStatus(StrEnum):
    """Status of one explicit owner join, not a CNF/equivalence verdict."""

    MISSING = "missing"
    PARTIAL = "partial"
    BOUND = "bound"


class CNFReplayOwnerFrontierCode(StrEnum):
    """Closed blocker vocabulary for the owner-frontier preflight."""

    INTRINSIC_IDENTITY_OWNER_MISSING = (
        "CNF.REPLAY_INTRINSIC_IDENTITY_OWNER_MISSING"
    )
    INTRINSIC_IDENTITY_OWNER_INCOMPLETE = (
        "CNF.REPLAY_INTRINSIC_IDENTITY_OWNER_INCOMPLETE"
    )
    OCCUPANCY_OWNER_MISSING = "CNF.REPLAY_OCCUPANCY_OWNER_MISSING"
    OCCUPANCY_OWNER_INCOMPLETE = "CNF.REPLAY_OCCUPANCY_OWNER_INCOMPLETE"
    SELECTED_STATE_ROOT_OWNER_MISSING = (
        "CNF.REPLAY_SELECTED_STATE_ROOT_OWNER_MISSING"
    )
    ACCOUNT_HEAD_OWNER_MISSING = "CNF.REPLAY_ACCOUNT_HEAD_OWNER_MISSING"
    ACCOUNT_HEAD_OWNER_INCOMPLETE = "CNF.REPLAY_ACCOUNT_HEAD_OWNER_INCOMPLETE"
    EXACT_CONTEXT_OWNER_MISSING = "CNF.REPLAY_EXACT_CONTEXT_OWNER_MISSING"


def _text(value: JsonValue, field_name: str) -> str:
    if type(value) is not str or not value or value != value.strip():
        raise CNFReplayOwnerFrontierError(
            f"{field_name} must be non-empty stripped text"
        )
    return value


def _hash(value: JsonValue, field_name: str) -> str:
    value = _text(value, field_name)
    if len(value) != 71 or not value.startswith("sha256:"):
        raise CNFReplayOwnerFrontierError(
            f"{field_name} must be a sha256 content hash"
        )
    try:
        int(value[7:], 16)
    except ValueError as exc:
        raise CNFReplayOwnerFrontierError(
            f"{field_name} must contain a hexadecimal digest"
        ) from exc
    return value


def _walk_node_ids(root: IRNode) -> tuple[set[int], int]:
    """Return ephemeral node handles and malformed-link count.

    These handles exist only to validate the owner-supplied one-to-one join;
    they are never serialized or used as legal identity.
    """

    stack = [root]
    seen: set[int] = set()
    malformed = 0
    while stack:
        node = stack.pop()
        key = id(node)
        if key in seen:
            malformed += 1
            continue
        seen.add(key)
        for child in node.children:
            if type(child) is not IRNode:
                malformed += 1
                continue
            stack.append(child)
    return seen, malformed


@dataclass(frozen=True, slots=True, match_args=False)
class CNFReplayOwnerFrontierBlocker:
    """One typed, source-preserving owner gap."""

    code: CNFReplayOwnerFrontierCode
    owner_name: str
    missing_fields: tuple[str, ...]
    evidence_refs: tuple[str, ...]
    detail: str
    blocker_id: str = field(init=False)

    authorizes_mutation: ClassVar[bool] = False
    replay_authorized: ClassVar[bool] = False

    def __post_init__(self) -> None:
        if not isinstance(self.code, CNFReplayOwnerFrontierCode):
            raise CNFReplayOwnerFrontierError("blocker.code must be registered")
        object.__setattr__(self, "owner_name", _text(self.owner_name, "blocker.owner_name"))
        fields = tuple(self.missing_fields)
        if not fields or any(type(item) is not str or not item.strip() for item in fields):
            raise CNFReplayOwnerFrontierError(
                "blocker.missing_fields must contain canonical strings"
            )
        refs = tuple(self.evidence_refs)
        if not refs or any(type(item) is not str or not item.strip() for item in refs):
            raise CNFReplayOwnerFrontierError(
                "blocker.evidence_refs must retain typed evidence"
            )
        object.__setattr__(self, "missing_fields", fields)
        object.__setattr__(self, "evidence_refs", refs)
        object.__setattr__(self, "detail", _text(self.detail, "blocker.detail"))
        object.__setattr__(
            self,
            "blocker_id",
            leaf_hash(_DOMAIN + ".blocker", self.to_canonical_dict()),
        )

    def with_fields(self, **changes: object) -> "CNFReplayOwnerFrontierBlocker":
        """Named successor: patch init fields; recomputes blocker_id."""
        allowed = {"code", "owner_name", "missing_fields", "evidence_refs", "detail"}
        unknown = set(changes) - allowed
        if unknown:
            raise TypeError(
                "CNFReplayOwnerFrontierBlocker.with_fields() got unexpected field(s): "
                + ", ".join(sorted(unknown))
            )
        return replace(self, **changes)  # type: ignore[arg-type]

    def to_canonical_dict(self) -> dict[str, JsonValue]:
        return {
            "schema": CNF_REPLAY_OWNER_FRONTIER_SCHEMA + ".blocker",
            "code": self.code.value,
            "owner_name": self.owner_name,
            "missing_fields": list(self.missing_fields),
            "evidence_refs": list(self.evidence_refs),
            "detail": self.detail,
            "authorizes_mutation": False,
            "replay_authorized": False,
        }


@dataclass(frozen=True, slots=True, match_args=False)
class CNFReplayOwnerFrontier:
    """Qualification report for identity/occupancy/context owner joins."""

    owner_name: str
    materialized_node_count: int
    supplied_binding_count: int
    identity_status: CNFOwnerBindingStatus
    occupancy_status: CNFOwnerBindingStatus
    selected_state_root: str | None
    account_head_status: CNFOwnerBindingStatus
    missing_context_fields: tuple[str, ...]
    lineage_event_count: int
    intrinsic_identity_residual_count: int
    timeline_row_count: int
    evidence_only: tuple[str, ...]
    blockers: tuple[CNFReplayOwnerFrontierBlocker, ...]
    rule_id: str = CNF_REPLAY_OWNER_FRONTIER_RULE_ID
    report_root: str = field(init=False)

    authorizes_mutation: ClassVar[bool] = False
    replay_authorized: ClassVar[bool] = False
    grants_execution_permit: ClassVar[bool] = False

    def __post_init__(self) -> None:
        object.__setattr__(self, "owner_name", _text(self.owner_name, "report.owner_name"))
        value = self.materialized_node_count
        if type(value) is not int or value < 0:
            raise CNFReplayOwnerFrontierError(
                "report.materialized_node_count must be a non-negative integer"
            )
        value = self.supplied_binding_count
        if type(value) is not int or value < 0:
            raise CNFReplayOwnerFrontierError(
                "report.supplied_binding_count must be a non-negative integer"
            )
        value = self.lineage_event_count
        if type(value) is not int or value < 0:
            raise CNFReplayOwnerFrontierError(
                "report.lineage_event_count must be a non-negative integer"
            )
        value = self.intrinsic_identity_residual_count
        if type(value) is not int or value < 0:
            raise CNFReplayOwnerFrontierError(
                "report.intrinsic_identity_residual_count must be a non-negative integer"
            )
        value = self.timeline_row_count
        if type(value) is not int or value < 0:
            raise CNFReplayOwnerFrontierError(
                "report.timeline_row_count must be a non-negative integer"
            )
        if not isinstance(self.identity_status, CNFOwnerBindingStatus):
            raise CNFReplayOwnerFrontierError(
                "report.identity_status must be CNFOwnerBindingStatus"
            )
        if not isinstance(self.occupancy_status, CNFOwnerBindingStatus):
            raise CNFReplayOwnerFrontierError(
                "report.occupancy_status must be CNFOwnerBindingStatus"
            )
        if not isinstance(self.account_head_status, CNFOwnerBindingStatus):
            raise CNFReplayOwnerFrontierError(
                "report.account_head_status must be CNFOwnerBindingStatus"
            )
        selected_state_root = self.selected_state_root
        if selected_state_root is not None:
            selected_state_root = _hash(
                selected_state_root,
                "report.selected_state_root",
            )
        missing_context = tuple(self.missing_context_fields)
        if any(type(item) is not str or not item.strip() for item in missing_context):
            raise CNFReplayOwnerFrontierError(
                "report.missing_context_fields must contain canonical strings"
            )
        evidence_only = tuple(self.evidence_only)
        if evidence_only != _EVIDENCE_ONLY:
            raise CNFReplayOwnerFrontierError(
                "report.evidence_only must retain the registered evidence-only distinctions"
            )
        blockers = tuple(self.blockers)
        if any(type(item) is not CNFReplayOwnerFrontierBlocker for item in blockers):
            raise CNFReplayOwnerFrontierError("report.blockers must be typed")
        object.__setattr__(self, "missing_context_fields", missing_context)
        object.__setattr__(self, "selected_state_root", selected_state_root)
        object.__setattr__(self, "evidence_only", evidence_only)
        object.__setattr__(self, "blockers", blockers)
        if self.rule_id != CNF_REPLAY_OWNER_FRONTIER_RULE_ID:
            raise CNFReplayOwnerFrontierError("report.rule_id is outside this audit lane")
        object.__setattr__(self, "report_root", leaf_hash(_DOMAIN + ".report", self._body()))

    def with_fields(self, **changes: object) -> "CNFReplayOwnerFrontier":
        """Named successor: patch init fields; recomputes report_root."""
        allowed = {
            "account_head_status",
            "authorizes_mutation",
            "blockers",
            "evidence_only",
            "grants_execution_permit",
            "identity_status",
            "intrinsic_identity_residual_count",
            "lineage_event_count",
            "materialized_node_count",
            "missing_context_fields",
            "occupancy_status",
            "owner_name",
            "replay_authorized",
            "rule_id",
            "selected_state_root",
            "supplied_binding_count",
            "timeline_row_count"
        }
        unknown = set(changes) - allowed
        if unknown:
            raise TypeError(
                "CNFReplayOwnerFrontier.with_fields() got unexpected field(s): "
                + ", ".join(sorted(unknown))
            )
        return replace(self, **changes)  # type: ignore[arg-type]

    @property
    def owner_join_complete(self) -> bool:
        """Whether all required owner fields are explicit and complete."""

        return not self.blockers

    @property
    def selected_state_root_present(self) -> bool:
        """Whether the exact owner-supplied selected-state commitment is bound."""

        return self.selected_state_root is not None

    @property
    def qualified(self) -> bool:
        """Always false: this report is not a CNF projection or permit."""

        return False

    def _body(self) -> dict[str, JsonValue]:
        return {
            "schema": CNF_REPLAY_OWNER_FRONTIER_SCHEMA,
            "rule_id": self.rule_id,
            "owner_name": self.owner_name,
            "materialized_node_count": self.materialized_node_count,
            "supplied_binding_count": self.supplied_binding_count,
            "identity_status": self.identity_status.value,
            "occupancy_status": self.occupancy_status.value,
            "selected_state_root": self.selected_state_root,
            "selected_state_root_present": self.selected_state_root_present,
            "account_head_status": self.account_head_status.value,
            "missing_context_fields": list(self.missing_context_fields),
            "lineage_event_count": self.lineage_event_count,
            "intrinsic_identity_residual_count": self.intrinsic_identity_residual_count,
            "timeline_row_count": self.timeline_row_count,
            "evidence_only": list(self.evidence_only),
            "blockers": [item.blocker_id for item in self.blockers],
            "authorizes_mutation": False,
            "replay_authorized": False,
            "grants_execution_permit": False,
        }

    def to_canonical_dict(self) -> dict[str, JsonValue]:
        return {**self._body(), "report_root": self.report_root}


def _binding_status(
    owner: CNFSelectedStateOwnerEvidence,
    *,
    node_ids: set[int],
    malformed_links: int,
) -> CNFOwnerBindingStatus:
    bindings = owner.identity_bindings
    if not bindings:
        return CNFOwnerBindingStatus.MISSING
    binding_ids = [id(binding.node) for binding in bindings]
    identity_keys = [binding.identity.key for binding in bindings]
    complete = bool(node_ids) and not malformed_links and len(bindings) == len(node_ids)
    complete = complete and len(set(binding_ids)) == len(binding_ids)
    complete = complete and set(binding_ids) == node_ids
    complete = complete and len(set(identity_keys)) == len(identity_keys)
    return CNFOwnerBindingStatus.BOUND if complete else CNFOwnerBindingStatus.PARTIAL


def _is_typed_occupancy(value: JsonValue) -> TypeGuard[str]:
    """Return whether an owner value belongs to the closed CNF vocabulary.

    ``CNFNodeIdentityBinding`` enforces this at its construction boundary, but
    the owner-frontier seam may inspect a binding restored by an external
    deserializer.  Keep that second boundary total: an invalid or unhashable
    value is an occupancy blocker, never an exception or an identity fallback.
    """

    return type(value) is str and value in CNF_OCCUPANCY_VALUES


def _occupancy_status(
    owner: CNFSelectedStateOwnerEvidence,
    *,
    node_ids: set[int],
    malformed_links: int,
) -> CNFOwnerBindingStatus:
    """Qualify occupancy independently from intrinsic identity.

    The two joins share a runtime-node coverage check, but an identity owner
    cannot stand in for an occupancy/tombstone owner.  Invalid vocabulary is
    therefore a partial occupancy join even when every intrinsic identity is
    present and unique.
    """

    bindings = owner.identity_bindings
    if not bindings:
        return CNFOwnerBindingStatus.MISSING
    binding_ids = [id(binding.node) for binding in bindings]
    complete = bool(node_ids) and not malformed_links and len(bindings) == len(node_ids)
    complete = complete and len(set(binding_ids)) == len(binding_ids)
    complete = complete and set(binding_ids) == node_ids
    complete = complete and all(
        _is_typed_occupancy(binding.occupancy) for binding in bindings
    )
    return CNFOwnerBindingStatus.BOUND if complete else CNFOwnerBindingStatus.PARTIAL


def _blocker(
    code: CNFReplayOwnerFrontierCode,
    owner: CNFSelectedStateOwnerEvidence,
    missing_fields: tuple[str, ...],
    detail: str,
) -> CNFReplayOwnerFrontierBlocker:
    return CNFReplayOwnerFrontierBlocker(
        code=code,
        owner_name=owner.owner_name,
        missing_fields=missing_fields,
        evidence_refs=_EVIDENCE_ONLY[:2],
        detail=detail,
    )


def qualify_cnf_replay_owner_frontier(
    owner: CNFSelectedStateOwnerEvidence,
    *,
    context_evidence: CNFReplayContextEvidence | None = None,
    selected_state_root: str | None = None,
) -> CNFReplayOwnerFrontier:
    """Build the bounded owner join without inventing state commitments."""

    if type(owner) is not CNFSelectedStateOwnerEvidence:
        raise CNFReplayOwnerFrontierError(
            "owner must be exactly CNFSelectedStateOwnerEvidence"
        )
    if context_evidence is not None and type(context_evidence) is not CNFReplayContextEvidence:
        raise CNFReplayOwnerFrontierError(
            "context_evidence must be exactly CNFReplayContextEvidence or None"
        )
    selected_state_root_value = (
        None
        if selected_state_root is None
        else _hash(selected_state_root, "selected_state_root")
    )
    context = context_evidence or CNFReplayContextEvidence()
    node_ids, malformed_links = _walk_node_ids(owner.materialized_root)
    identity_status = _binding_status(
        owner,
        node_ids=node_ids,
        malformed_links=malformed_links,
    )
    occupancy_status = _occupancy_status(
        owner,
        node_ids=node_ids,
        malformed_links=malformed_links,
    )
    account_head_values = (
        context.history_head,
        context.source_account_head,
        context.transition_account_head,
    )
    if all(value is not None for value in account_head_values):
        account_head_status = CNFOwnerBindingStatus.BOUND
    elif any(value is not None for value in account_head_values):
        account_head_status = CNFOwnerBindingStatus.PARTIAL
    else:
        account_head_status = CNFOwnerBindingStatus.MISSING

    blockers: list[CNFReplayOwnerFrontierBlocker] = []
    if identity_status is CNFOwnerBindingStatus.MISSING:
        blockers.append(
            _blocker(
                CNFReplayOwnerFrontierCode.INTRINSIC_IDENTITY_OWNER_MISSING,
                owner,
                ("owner_identity.entity_id", "owner_identity.incarnation_id"),
                "no explicit entity/incarnation binding was supplied; migration/address evidence is not identity",
            )
        )
    elif identity_status is CNFOwnerBindingStatus.PARTIAL:
        blockers.append(
            _blocker(
                CNFReplayOwnerFrontierCode.INTRINSIC_IDENTITY_OWNER_INCOMPLETE,
                owner,
                ("owner_identity.entity_id", "owner_identity.incarnation_id"),
                "owner identity rows do not form a complete one-to-one materialized-node join",
            )
        )
    elif identity_status is CNFOwnerBindingStatus.BOUND:
        pass
    else:
        assert_never(identity_status)
    if occupancy_status is CNFOwnerBindingStatus.MISSING:
        blockers.append(
            _blocker(
                CNFReplayOwnerFrontierCode.OCCUPANCY_OWNER_MISSING,
                owner,
                ("owner_occupancy",),
                "no explicit occupancy/tombstone binding was supplied; rendered presence is not occupancy",
            )
        )
    elif occupancy_status is CNFOwnerBindingStatus.PARTIAL:
        blockers.append(
            _blocker(
                CNFReplayOwnerFrontierCode.OCCUPANCY_OWNER_INCOMPLETE,
                owner,
                ("owner_occupancy",),
                "occupancy rows do not cover the complete materialized-node join",
            )
        )
    elif occupancy_status is CNFOwnerBindingStatus.BOUND:
        pass
    else:
        assert_never(occupancy_status)
    if selected_state_root_value is None:
        blockers.append(
            _blocker(
                CNFReplayOwnerFrontierCode.SELECTED_STATE_ROOT_OWNER_MISSING,
                owner,
                ("selected_state_root",),
                "no owner-supplied selected-state commitment is available; no structural hash is promoted",
            )
        )
    if account_head_status is CNFOwnerBindingStatus.MISSING:
        blockers.append(
            _blocker(
                CNFReplayOwnerFrontierCode.ACCOUNT_HEAD_OWNER_MISSING,
                owner,
                (
                    "context.history_head",
                    "context.source_account_head",
                    "context.transition_account_head",
                ),
                "no exact history/source/transition account-head commitments were supplied",
            )
        )
    elif account_head_status is CNFOwnerBindingStatus.PARTIAL:
        blockers.append(
            _blocker(
                CNFReplayOwnerFrontierCode.ACCOUNT_HEAD_OWNER_INCOMPLETE,
                owner,
                tuple(
                    f"context.{name}"
                    for name, value in zip(
                        ("history_head", "source_account_head", "transition_account_head"),
                        account_head_values,
                        strict=True,
                    )
                    if value is None
                ),
                "account-head owner supplied only a partial exact-head binding",
            )
        )
    elif account_head_status is CNFOwnerBindingStatus.BOUND:
        pass
    else:
        assert_never(account_head_status)
    non_head_missing = tuple(
        field_name
        for field_name in context.missing_fields
        if field_name
        not in {
            "context.history_head",
            "context.source_account_head",
            "context.transition_account_head",
        }
    )
    if non_head_missing:
        blockers.append(
            _blocker(
                CNFReplayOwnerFrontierCode.EXACT_CONTEXT_OWNER_MISSING,
                owner,
                non_head_missing,
                "exact selected-state context is incomplete; no applicability, branch, language, or source default is inferred",
            )
        )
    return CNFReplayOwnerFrontier(
        owner_name=owner.owner_name,
        materialized_node_count=len(node_ids),
        supplied_binding_count=len(owner.identity_bindings),
        identity_status=identity_status,
        occupancy_status=occupancy_status,
        selected_state_root=selected_state_root_value,
        account_head_status=account_head_status,
        missing_context_fields=context.missing_fields,
        lineage_event_count=owner.lineage_event_count,
        intrinsic_identity_residual_count=owner.intrinsic_identity_residual_count,
        timeline_row_count=len(owner.timeline_rows),
        evidence_only=_EVIDENCE_ONLY,
        blockers=tuple(blockers),
    )


__all__ = [
    "CNFOwnerBindingStatus",
    "CNFReplayOwnerFrontier",
    "CNFReplayOwnerFrontierBlocker",
    "CNFReplayOwnerFrontierCode",
    "CNFReplayOwnerFrontierError",
    "CNF_REPLAY_OWNER_FRONTIER_RULE_ID",
    "CNF_REPLAY_OWNER_FRONTIER_SCHEMA",
    "qualify_cnf_replay_owner_frontier",
]
