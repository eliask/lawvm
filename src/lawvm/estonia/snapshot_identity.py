"""Bounded Estonia snapshot-genesis identities and an independent checker.

The producer in this module starts at one immutable consolidated EE
manifestation.  It assigns identities only to nodes present in that observed
snapshot, records an explicit ``InitialStateEvent`` with prior history marked
unmodeled, and keeps amendment operations as source-bound observations.  It
does not claim original enactment, arbitrary continuity across snapshots,
public schema stability, or replay authority.
"""

from dataclasses import dataclass, field
from enum import StrEnum
import hashlib
from typing import ClassVar
from collections.abc import Iterable

from lawvm.core.ir import IRNode, IRStatute, LegalAddress, LegalOperation
from lawvm.core.provision_identity import (
    AddressAssignmentId,
    CreationAnchorKind,
    IdentityCrosswalk,
    IdentityCrosswalkRow,
    IdentityEquivalenceStatus,
    ProvisionEntityId,
    ProvisionIncarnationId,
)
from lawvm.estonia.rt_xml import extract_effective_date, extract_grupi_id
from lawvm.estonia.pair_planning import EEOraclePairPlan
from lawvm.substrate.canonical_json import JsonValue
from lawvm.substrate.roots import leaf_hash, seq_root, set_root
from lawvm.substrate.source import (
    Availability,
    GenesisKind,
    InitialStateEvent,
    LogicalKind,
    Locator,
    PriorHistoryStatus,
    SourceManifestation,
    SourceRecord,
)
from lawvm.substrate.source_history import (
    AvailabilityEvent,
    DesignationAction,
    ManifestationDesignationEvent,
    ManifestationObservationEvent,
    SourceAccount,
    SourceEvent,
    SourceHistoryResidual,
    SourceUnitCoordinate,
    SourceUnitRevision,
    SourceWorkBindingAssessment,
    SourceWorkBindingVerdict,
    UnitRevisionDesignationEvent,
)
from lawvm.substrate.source_use import (
    SourceUseAssessment,
    SourceUseAssessmentVerdict,
    SourceUseClosureInput,
    SourceUseDeclaration,
    SourceUseKind,
    SourceUseMultiplicityPolicy,
    SourceUseOccurrence,
    SourceUseOccurrenceStatus,
    SourceUsePlanAccount,
    check_source_use_closure,
)

class EESnapshotIdentityError(ValueError):
    """A malformed or contradictory snapshot identity account."""


class EESnapshotIdentityStatus(StrEnum):
    BOUND = "bound"
    PRESTATE_UNRESOLVED = "prestate_unresolved"


class EESourceReleaseDisposition(StrEnum):
    SERVING = "serving"
    BLOCKED = "blocked"


def _hash_bytes(value: bytes, field_name: str) -> str:
    if type(value) is not bytes or not value:
        raise EESnapshotIdentityError(f"{field_name} must be non-empty bytes")
    return "sha256:" + hashlib.sha256(value).hexdigest()


def _hash_id(value: str, field_name: str) -> str:
    if (
        type(value) is not str
        or len(value) != len("sha256:") + 64
        or not value.startswith("sha256:")
        or any(character not in "0123456789abcdef" for character in value[7:])
    ):
        raise EESnapshotIdentityError(
            f"{field_name} must be a canonical sha256 identifier"
        )
    return value


def _token(value: str, field_name: str) -> str:
    if type(value) is not str or not value or value != value.strip() or any(char.isspace() for char in value):
        raise EESnapshotIdentityError(f"{field_name} must be non-empty token text")
    return value


def _text(value: str, field_name: str) -> str:
    """Require canonical non-empty text without changing its witness value."""

    if type(value) is not str or not value or value != value.strip():
        raise EESnapshotIdentityError(f"{field_name} must be non-empty text")
    return value


def _check_ee_source_use_closure(
    *,
    source_account: SourceAccount,
    work_bindings: tuple[SourceWorkBindingAssessment, ...],
    declarations: tuple[SourceUseDeclaration, ...],
    assessments: tuple[SourceUseAssessment, ...],
    occurrences: tuple[SourceUseOccurrence, ...],
) -> tuple[SourceHistoryResidual, ...]:
    """Authority path for EE source-use: closed aggregate, not pairwise equality."""

    if not occurrences:
        plan = SourceUsePlanAccount(
            plan_id="ee_pair_source_use_v1",
            plan_root=leaf_hash("ee_source_use_plan_empty", {"account_root": source_account.account_head().source_account_root}),
            occurrence_ids=(),
            multiplicity_policy=SourceUseMultiplicityPolicy.EXACTLY_ONE_OCCURRENCE_PER_DECLARATION,
        )
    else:
        plan_id = occurrences[0].plan_id
        plan_root = occurrences[0].plan_root
        plan = SourceUsePlanAccount(
            plan_id=plan_id,
            plan_root=plan_root,
            occurrence_ids=tuple(item.occurrence_id() for item in occurrences),
            multiplicity_policy=SourceUseMultiplicityPolicy.EXACTLY_ONE_OCCURRENCE_PER_DECLARATION,
        )
    return check_source_use_closure(
        SourceUseClosureInput(
            source_account=source_account,
            work_binding_assessments=work_bindings,
            declarations=declarations,
            assessments=assessments,
            plan=plan,
            occurrences=occurrences,
        )
    )


def _refs(values: Iterable[str], field_name: str) -> tuple[str, ...]:
    raw = tuple(values)
    if not raw or any(type(value) is not str or not value or value != value.strip() for value in raw):
        raise EESnapshotIdentityError(f"{field_name} must be non-empty text")
    result = tuple(sorted(raw))
    if len(result) != len(set(result)):
        raise EESnapshotIdentityError(f"{field_name} must be unique")
    return result


def _kind(node: IRNode) -> str:
    return node.kind.value


def _node_path(path: tuple[tuple[str, str], ...]) -> LegalAddress:
    return LegalAddress(path=path)


def _iter_snapshot_nodes(
    node: IRNode,
    prefix: tuple[tuple[str, str], ...] = (),
) -> Iterable[tuple[IRNode, tuple[tuple[str, str], ...]]]:
    current = prefix
    if _kind(node) != "body":
        current = (*prefix, (_kind(node), node.label if node.label is not None else ""))
        yield node, current
    for child in node.children:
        yield from _iter_snapshot_nodes(child, current)


def _occurrence_commitment(node: IRNode) -> str:
    return leaf_hash("ee_snapshot_source_node_occurrence", node.to_jsonable_dict())


@dataclass(frozen=True, slots=True)
class EESourceNodeLocator:
    """Source-local node coordinate; publication tokens are never identity."""

    manifestation_id: str
    revision_id: str
    source_unit_id: str
    path: tuple[tuple[str, str], ...]
    node_kind: str
    occurrence_commitment: str
    publisher_token: str | None = None
    locator_id: str = field(init=False)

    replay_authorized: ClassVar[bool] = False
    authorizes_mutation: ClassVar[bool] = False

    def __post_init__(self) -> None:
        for value, name in (
            (self.manifestation_id, "manifestation_id"),
            (self.revision_id, "revision_id"),
            (self.source_unit_id, "source_unit_id"),
            (self.occurrence_commitment, "occurrence_commitment"),
        ):
            _hash_id(value, name)
        if type(self.path) is not tuple or not self.path:
            raise EESnapshotIdentityError("path must be non-empty for a snapshot node")
        for pair in self.path:
            if type(pair) is not tuple or len(pair) != 2:
                raise EESnapshotIdentityError("path must contain typed kind/label pairs")
            kind, label = pair
            if type(kind) is not str or not kind or kind != kind.strip() or any(char.isspace() for char in kind):
                raise EESnapshotIdentityError("path kinds must be non-empty token text")
            if type(label) is not str:
                raise EESnapshotIdentityError("path labels must be text")
        _token(self.node_kind, "node_kind")
        if self.node_kind != self.path[-1][0]:
            raise EESnapshotIdentityError("node_kind must match the path leaf kind")
        if self.publisher_token is not None:
            _token(self.publisher_token, "publisher_token")
        object.__setattr__(
            self,
            "locator_id",
            leaf_hash("ee_snapshot_source_node_locator", self.to_canonical_dict(False)),
        )

    def to_canonical_dict(self, include_id: bool = True) -> dict[str, JsonValue]:
        body: dict[str, JsonValue] = {
            "schema": "lawvm.ee_snapshot_source_node_locator.internal.v1",
            "manifestation_id": self.manifestation_id,
            "revision_id": self.revision_id,
            "source_unit_id": self.source_unit_id,
            "path": [[kind, label] for kind, label in self.path],
            "node_kind": self.node_kind,
            "occurrence_commitment": self.occurrence_commitment,
            # Retained as a witness only; it does not enter ProvisionEntityId.
            "publisher_token": self.publisher_token,
        }
        if include_id:
            body["locator_id"] = self.locator_id
        return body


@dataclass(frozen=True, slots=True)
class EESnapshotGenesisPresence:
    """One checked presence claim at the modeled snapshot checkpoint."""

    source_node_id: str
    initial_state_event_id: str
    work_id: str
    modeled_scope: str
    evidence_refs: tuple[str, ...]
    claim_id: str = field(init=False)

    replay_authorized: ClassVar[bool] = False
    authorizes_mutation: ClassVar[bool] = False

    def __post_init__(self) -> None:
        for value, name in (
            (self.source_node_id, "source_node_id"),
            (self.initial_state_event_id, "initial_state_event_id"),
        ):
            _hash_id(value, name)
        _token(self.work_id, "work_id")
        _token(self.modeled_scope, "modeled_scope")
        object.__setattr__(self, "evidence_refs", _refs(self.evidence_refs, "evidence_refs"))
        object.__setattr__(self, "claim_id", leaf_hash("ee_snapshot_genesis_presence", self.to_canonical_dict(False)))

    def to_canonical_dict(self, include_id: bool = True) -> dict[str, JsonValue]:
        body: dict[str, JsonValue] = {
            "schema": "lawvm.ee_snapshot_genesis_presence.internal.v1",
            "source_node_id": self.source_node_id,
            "initial_state_event_id": self.initial_state_event_id,
            "work_id": self.work_id,
            "modeled_scope": self.modeled_scope,
            "evidence_refs": list(self.evidence_refs),
        }
        if include_id:
            body["claim_id"] = self.claim_id
        return body


@dataclass(frozen=True, slots=True)
class EESnapshotIdentityRow:
    source_locator: EESourceNodeLocator
    presence_claim: EESnapshotGenesisPresence
    entity: ProvisionEntityId
    incarnation: ProvisionIncarnationId
    assignment: AddressAssignmentId
    identity_status: EESnapshotIdentityStatus = EESnapshotIdentityStatus.BOUND

    replay_authorized: ClassVar[bool] = False
    authorizes_mutation: ClassVar[bool] = False

    def __post_init__(self) -> None:
        if type(self.source_locator) is not EESourceNodeLocator:
            raise TypeError("source_locator must be exactly EESourceNodeLocator")
        if type(self.presence_claim) is not EESnapshotGenesisPresence:
            raise TypeError("presence_claim must be exactly EESnapshotGenesisPresence")
        if type(self.entity) is not ProvisionEntityId:
            raise TypeError("entity must be exactly ProvisionEntityId")
        if type(self.incarnation) is not ProvisionIncarnationId:
            raise TypeError("incarnation must be exactly ProvisionIncarnationId")
        if type(self.assignment) is not AddressAssignmentId:
            raise TypeError("assignment must be exactly AddressAssignmentId")
        if self.entity.work_id != self.presence_claim.work_id:
            raise EESnapshotIdentityError("entity and presence claim work bindings differ")
        if self.presence_claim.source_node_id != self.source_locator.locator_id:
            raise EESnapshotIdentityError("presence claim names a different source node")
        if self.entity.source_manifestation_id != self.source_locator.manifestation_id:
            raise EESnapshotIdentityError("entity is bound to a different manifestation")
        if self.entity.source_unit_id != self.source_locator.source_unit_id:
            raise EESnapshotIdentityError("entity is bound to a different source unit")
        if self.entity.creation_anchor_id != self.presence_claim.claim_id:
            raise EESnapshotIdentityError("entity creation anchor is not the presence claim")
        if self.entity.creation_anchor_kind is not CreationAnchorKind.SNAPSHOT_GENESIS:
            raise EESnapshotIdentityError("snapshot row may not claim original enactment")
        if self.incarnation.entity != self.entity:
            raise EESnapshotIdentityError("incarnation does not close over entity")
        if self.incarnation.creation_event_id != self.presence_claim.initial_state_event_id:
            raise EESnapshotIdentityError("incarnation creation event differs from snapshot genesis")
        if self.assignment.incarnation != self.incarnation:
            raise EESnapshotIdentityError("address assignment does not close over incarnation")
        if self.assignment.address != _node_path(self.source_locator.path):
            raise EESnapshotIdentityError("address assignment differs from source node path")
        if self.assignment.assignment_event_id != self.presence_claim.initial_state_event_id:
            raise EESnapshotIdentityError("address assignment is not anchored to snapshot genesis")
        if type(self.identity_status) is not EESnapshotIdentityStatus:
            raise TypeError("identity_status must be EESnapshotIdentityStatus")

    @property
    def source_node_id(self) -> str:
        return self.source_locator.locator_id

    @property
    def entity_id(self) -> str:
        return self.entity.entity_id

    def to_canonical_dict(self) -> dict[str, JsonValue]:
        return {
            "source_locator": self.source_locator.to_canonical_dict(),
            "presence_claim": self.presence_claim.to_canonical_dict(),
            "entity": self.entity.to_projection(),
            "incarnation": self.incarnation.to_projection(),
            "assignment": self.assignment.to_projection(),
            "identity_status": self.identity_status.value,
            "replay_authorized": False,
            "authorizes_mutation": False,
        }


@dataclass(frozen=True, slots=True)
class EESourceInstructionLocator:
    manifestation_id: str
    revision_id: str
    source_instruction_id: str
    byte_span: tuple[int, int]
    quote_hash: str
    locator_id: str = field(init=False)

    replay_authorized: ClassVar[bool] = False
    authorizes_mutation: ClassVar[bool] = False

    def __post_init__(self) -> None:
        for value, name in ((self.manifestation_id, "manifestation_id"), (self.revision_id, "revision_id"), (self.quote_hash, "quote_hash")):
            _hash_id(value, name)
        _token(self.source_instruction_id, "source_instruction_id")
        if (
            type(self.byte_span) is not tuple
            or len(self.byte_span) != 2
            or any(type(value) is not int for value in self.byte_span)
            or self.byte_span[0] < 0
            or self.byte_span[1] <= self.byte_span[0]
        ):
            raise EESnapshotIdentityError("byte_span must be a positive half-open span")
        object.__setattr__(self, "locator_id", leaf_hash("ee_source_instruction_locator", self.to_canonical_dict(False)))

    def to_canonical_dict(self, include_id: bool = True) -> dict[str, JsonValue]:
        body: dict[str, JsonValue] = {
            "schema": "lawvm.ee_source_instruction_locator.internal.v1",
            "manifestation_id": self.manifestation_id,
            "revision_id": self.revision_id,
            "source_instruction_id": self.source_instruction_id,
            "byte_span": list(self.byte_span),
            "quote_hash": self.quote_hash,
        }
        if include_id:
            body["locator_id"] = self.locator_id
        return body


@dataclass(frozen=True, slots=True)
class EESnapshotInstructionFanout:
    source_instruction_id: str
    source_locator: EESourceInstructionLocator
    operation_ids: tuple[str, ...]
    fanout_rule_id: str = "ee_instruction_lowering_fanout.v1"

    replay_authorized: ClassVar[bool] = False
    authorizes_mutation: ClassVar[bool] = False

    def __post_init__(self) -> None:
        _token(self.source_instruction_id, "source_instruction_id")
        if type(self.source_locator) is not EESourceInstructionLocator:
            raise TypeError("source_locator must be exactly EESourceInstructionLocator")
        if self.source_locator.source_instruction_id != self.source_instruction_id:
            raise EESnapshotIdentityError("fanout locator has a different instruction id")
        if type(self.operation_ids) is not tuple or any(type(value) is not str for value in self.operation_ids):
            raise EESnapshotIdentityError("fanout operation ids must be typed token text")
        ids = tuple(self.operation_ids)
        if not ids or ids != tuple(sorted(set(ids))):
            raise EESnapshotIdentityError("fanout operation ids must be sorted and unique")
        for value in ids:
            _token(value, "operation_id")
        object.__setattr__(self, "operation_ids", ids)
        _token(self.fanout_rule_id, "fanout_rule_id")

    @property
    def fanout_id(self) -> str:
        return leaf_hash("ee_snapshot_instruction_fanout", self.to_canonical_dict(False))

    def to_canonical_dict(self, include_id: bool = True) -> dict[str, JsonValue]:
        body: dict[str, JsonValue] = {
            "schema": "lawvm.ee_snapshot_instruction_fanout.internal.v1",
            "source_instruction_id": self.source_instruction_id,
            "source_locator": self.source_locator.to_canonical_dict(),
            "operation_ids": list(self.operation_ids),
            "fanout_rule_id": self.fanout_rule_id,
            "replay_authorized": False,
            "authorizes_mutation": False,
        }
        if include_id:
            body["fanout_id"] = self.fanout_id
        return body


@dataclass(frozen=True, slots=True)
class EESnapshotOperationRow:
    operation_id: str
    sequence: int
    action: str
    target: LegalAddress
    source_instruction_id: str
    fanout_index: int
    identity_status: EESnapshotIdentityStatus
    entity_id: str | None = None
    incarnation_id: str | None = None
    assignment_id: str | None = None
    residual_code: str = ""
    residual_detail: str = ""

    replay_authorized: ClassVar[bool] = False
    authorizes_mutation: ClassVar[bool] = False

    def __post_init__(self) -> None:
        _token(self.operation_id, "operation_id")
        if type(self.sequence) is not int or self.sequence < 0:
            raise EESnapshotIdentityError("sequence must be non-negative")
        _token(self.action, "action")
        if type(self.target) is not LegalAddress:
            raise TypeError("target must be exactly LegalAddress")
        _token(self.source_instruction_id, "source_instruction_id")
        if type(self.fanout_index) is not int or self.fanout_index < 0:
            raise EESnapshotIdentityError("fanout_index must be non-negative")
        if type(self.identity_status) is not EESnapshotIdentityStatus:
            raise TypeError("identity_status must be EESnapshotIdentityStatus")
        ids = (self.entity_id, self.incarnation_id, self.assignment_id)
        if self.identity_status is EESnapshotIdentityStatus.BOUND:
            if any(value is None for value in ids):
                raise EESnapshotIdentityError("bound operation row requires all identity ids")
            for value, name in zip(ids, ("entity_id", "incarnation_id", "assignment_id"), strict=True):
                if value is None:
                    raise EESnapshotIdentityError(
                        "bound operation row requires all identity ids"
                    )
                _hash_id(value, name)
            if type(self.residual_code) is not str or type(self.residual_detail) is not str:
                raise EESnapshotIdentityError("bound operation row residual fields must be text")
            if self.residual_code or self.residual_detail:
                raise EESnapshotIdentityError("bound operation row cannot carry a residual")
        else:
            if any(value is not None for value in ids):
                raise EESnapshotIdentityError("unresolved operation row requires one typed residual")
            if (
                type(self.residual_code) is not str
                or type(self.residual_detail) is not str
                or not self.residual_code.strip()
                or not self.residual_detail.strip()
            ):
                raise EESnapshotIdentityError(
                    "unresolved operation row residual_code and residual_detail must be non-empty text"
                )
            _token(self.residual_code, "residual_code")
            _text(self.residual_detail, "residual_detail")

    def to_canonical_dict(self) -> dict[str, JsonValue]:
        return {
            "operation_id": self.operation_id,
            "sequence": self.sequence,
            "action": self.action,
            "target": {"path": [[kind, label] for kind, label in self.target.path], "root": self.target.root},
            "source_instruction_id": self.source_instruction_id,
            "fanout_index": self.fanout_index,
            "identity_status": self.identity_status.value,
            "entity_id": self.entity_id,
            "incarnation_id": self.incarnation_id,
            "assignment_id": self.assignment_id,
            "residual_code": self.residual_code,
            "residual_detail": self.residual_detail,
            "replay_authorized": False,
            "authorizes_mutation": False,
        }


@dataclass(frozen=True, slots=True)
class EESnapshotIdentityResidual:
    code: str
    subject: str
    detail: str

    replay_authorized: ClassVar[bool] = False
    authorizes_mutation: ClassVar[bool] = False

    def __post_init__(self) -> None:
        _token(self.code, "code")
        _text(self.subject, "subject")
        _text(self.detail, "detail")


@dataclass(frozen=True, slots=True)
class EESourceReleaseConclusion:
    disposition: EESourceReleaseDisposition
    pair_id: str
    source_account_root: str
    binding_residual_count: int
    use_residual_count: int
    identity_residual_count: int
    finding_codes: tuple[str, ...]
    rule_id: str = "ee_source_exact_pair_release.v1"

    replay_authorized: ClassVar[bool] = False
    authorizes_mutation: ClassVar[bool] = False

    def __post_init__(self) -> None:
        if type(self.disposition) is not EESourceReleaseDisposition:
            raise TypeError("disposition must be EESourceReleaseDisposition")
        _token(self.pair_id, "pair_id")
        _token(self.rule_id, "rule_id")
        _hash_id(self.source_account_root, "source_account_root")
        for value, name in ((self.binding_residual_count, "binding_residual_count"), (self.use_residual_count, "use_residual_count"), (self.identity_residual_count, "identity_residual_count")):
            if type(value) is not int or value < 0:
                raise EESnapshotIdentityError(f"{name} must be non-negative")
        object.__setattr__(self, "finding_codes", _refs(self.finding_codes, "finding_codes") if self.finding_codes else ())

    def to_canonical_dict(self) -> dict[str, JsonValue]:
        """Return every release fact committed by the bounded account root."""

        return {
            "schema": "lawvm.ee_source_release_conclusion.internal.v1",
            "disposition": self.disposition.value,
            "pair_id": self.pair_id,
            "source_account_root": self.source_account_root,
            "binding_residual_count": self.binding_residual_count,
            "use_residual_count": self.use_residual_count,
            "identity_residual_count": self.identity_residual_count,
            "finding_codes": list(self.finding_codes),
            "rule_id": self.rule_id,
            "replay_authorized": False,
            "authorizes_mutation": False,
        }


class EEIdentityReleaseDisposition(StrEnum):
    """Closed outcomes for the bounded snapshot-identity review."""

    SERVING = "serving"
    BLOCKED = "blocked"


@dataclass(frozen=True, slots=True)
class EEIdentityReleaseConclusion:
    """A reviewed, bounded identity conclusion with no execution authority.

    The conclusion commits the exact account and independently checked roots.
    It is deliberately separate from :class:`EESnapshotIdentityAccount`: the
    account remains the evidence subject, while this carrier records whether
    the independent checker found a serving bounded identity population.  The
    fixed nonclaims make snapshot genesis, public stability, and replay
    authority impossible to smuggle through a positive review result.
    """

    disposition: EEIdentityReleaseDisposition
    pair_id: str
    account_id: str
    source_account_root: str
    source_node_root: str
    operation_root: str
    crosswalk_root: str
    fanout_id: str
    residual_count: int
    unresolved_operation_count: int
    finding_codes: tuple[str, ...]
    reviewer_id: str
    protocol_id: str
    recorded_at: str
    rule_id: str = "ee_snapshot_identity_release.v1"
    prior_history_status: PriorHistoryStatus = PriorHistoryStatus.UNMODELED
    original_enactment_claim: bool = False
    cross_snapshot_continuity: bool = False
    public_identity_schema: bool = False
    legacy_fallbacks_disabled: bool = True

    replay_authorized: ClassVar[bool] = False
    authorizes_mutation: ClassVar[bool] = False

    def __post_init__(self) -> None:
        if type(self.disposition) is not EEIdentityReleaseDisposition:
            raise TypeError("disposition must be EEIdentityReleaseDisposition")
        for value, name in (
            (self.account_id, "account_id"),
            (self.source_account_root, "source_account_root"),
            (self.source_node_root, "source_node_root"),
            (self.operation_root, "operation_root"),
            (self.crosswalk_root, "crosswalk_root"),
            (self.fanout_id, "fanout_id"),
        ):
            _hash_id(value, name)
        _token(self.pair_id, "pair_id")
        _token(self.reviewer_id, "reviewer_id")
        _token(self.protocol_id, "protocol_id")
        _token(self.recorded_at, "recorded_at")
        _token(self.rule_id, "rule_id")
        if not isinstance(self.prior_history_status, PriorHistoryStatus):
            raise TypeError("prior_history_status must be PriorHistoryStatus")
        if self.prior_history_status is not PriorHistoryStatus.UNMODELED:
            raise EESnapshotIdentityError(
                "bounded snapshot identity release requires unmodeled prior history"
            )
        if type(self.residual_count) is not int or self.residual_count < 0:
            raise EESnapshotIdentityError("residual_count must be non-negative")
        if (
            type(self.unresolved_operation_count) is not int
            or self.unresolved_operation_count < 0
        ):
            raise EESnapshotIdentityError(
                "unresolved_operation_count must be non-negative"
            )
        object.__setattr__(
            self,
            "finding_codes",
            _refs(self.finding_codes, "finding_codes") if self.finding_codes else (),
        )
        if (self.disposition is EEIdentityReleaseDisposition.SERVING) != (
            self.residual_count == 0
        ):
            raise EESnapshotIdentityError(
                "identity release disposition must agree with residual_count"
            )
        def _require_fixed_bool(value: bool, name: str, expected: bool) -> None:
            if type(value) is not bool or value is not expected:
                raise EESnapshotIdentityError(
                    f"{name} must be the fixed bounded-pilot value {expected!r}"
                )

        _require_fixed_bool(self.original_enactment_claim, "original_enactment_claim", False)
        _require_fixed_bool(self.cross_snapshot_continuity, "cross_snapshot_continuity", False)
        _require_fixed_bool(self.public_identity_schema, "public_identity_schema", False)
        _require_fixed_bool(self.legacy_fallbacks_disabled, "legacy_fallbacks_disabled", True)

    @property
    def release_id(self) -> str:
        return leaf_hash(
            "ee_snapshot_identity_release",
            self.to_canonical_dict(include_id=False),
        )

    def to_canonical_dict(self, include_id: bool = True) -> dict[str, JsonValue]:
        body: dict[str, JsonValue] = {
            "schema": "lawvm.ee_snapshot_identity_release.internal.v1",
            "disposition": self.disposition.value,
            "pair_id": self.pair_id,
            "account_id": self.account_id,
            "source_account_root": self.source_account_root,
            "source_node_root": self.source_node_root,
            "operation_root": self.operation_root,
            "crosswalk_root": self.crosswalk_root,
            "fanout_id": self.fanout_id,
            "residual_count": self.residual_count,
            "unresolved_operation_count": self.unresolved_operation_count,
            "finding_codes": list(self.finding_codes),
            "reviewer_id": self.reviewer_id,
            "protocol_id": self.protocol_id,
            "recorded_at": self.recorded_at,
            "rule_id": self.rule_id,
            "prior_history_status": self.prior_history_status.value,
            "original_enactment_claim": self.original_enactment_claim,
            "cross_snapshot_continuity": self.cross_snapshot_continuity,
            "public_identity_schema": self.public_identity_schema,
            "legacy_fallbacks_disabled": self.legacy_fallbacks_disabled,
            "replay_authorized": False,
            "authorizes_mutation": False,
        }
        if include_id:
            body["release_id"] = self.release_id
        return body


@dataclass(frozen=True, slots=True)
class EESnapshotIdentityAccount:
    base_id: str
    oracle_id: str
    amendment_id: str
    work_id: str
    base_effective_date: str
    amendment_effective_date: str
    source_account: SourceAccount
    initial_state: InitialStateEvent
    base_manifestation_id: str
    amendment_manifestation_id: str
    oracle_manifestation_id: str
    source_bindings: tuple[SourceWorkBindingAssessment, ...]
    source_use_declarations: tuple[SourceUseDeclaration, ...]
    source_use_assessments: tuple[SourceUseAssessment, ...]
    source_use_occurrences: tuple[SourceUseOccurrence, ...]
    source_nodes: tuple[EESnapshotIdentityRow, ...]
    operation_rows: tuple[EESnapshotOperationRow, ...]
    instruction_fanout: EESnapshotInstructionFanout
    identity_crosswalk: IdentityCrosswalk
    source_release: EESourceReleaseConclusion

    replay_authorized: ClassVar[bool] = False
    authorizes_mutation: ClassVar[bool] = False

    def __post_init__(self) -> None:
        for value, name in ((self.base_id, "base_id"), (self.oracle_id, "oracle_id"), (self.amendment_id, "amendment_id")):
            _token(value, name)
        _token(self.work_id, "work_id")
        _token(self.base_effective_date, "base_effective_date")
        _token(self.amendment_effective_date, "amendment_effective_date")
        for value, name in (
            (self.base_manifestation_id, "base_manifestation_id"),
            (self.amendment_manifestation_id, "amendment_manifestation_id"),
            (self.oracle_manifestation_id, "oracle_manifestation_id"),
        ):
            _hash_id(value, name)
        if type(self.source_account) is not SourceAccount:
            raise TypeError("source_account must be exactly SourceAccount")
        if type(self.initial_state) is not InitialStateEvent:
            raise TypeError("initial_state must be exactly InitialStateEvent")
        if type(self.identity_crosswalk) is not IdentityCrosswalk:
            raise TypeError("identity_crosswalk must be exactly IdentityCrosswalk")
        if type(self.instruction_fanout) is not EESnapshotInstructionFanout:
            raise TypeError("instruction_fanout must be exactly EESnapshotInstructionFanout")
        if type(self.source_release) is not EESourceReleaseConclusion:
            raise TypeError("source_release must be exactly EESourceReleaseConclusion")
        if self.initial_state.work_id != self.work_id or self.initial_state.genesis_kind != GenesisKind.OBSERVED_CODIFICATION_SNAPSHOT:
            raise EESnapshotIdentityError("account initial state is not the observed snapshot genesis")
        populations = (
            (self.source_bindings, "source_bindings"),
            (self.source_use_declarations, "source_use_declarations"),
            (self.source_use_assessments, "source_use_assessments"),
            (self.source_use_occurrences, "source_use_occurrences"),
            (self.source_nodes, "source_nodes"),
            (self.operation_rows, "operation_rows"),
        )
        for population, name in populations:
            if type(population) is not tuple:
                raise TypeError(f"{name} must be an exact tuple population")
        if len(self.source_use_declarations) != len(self.source_use_assessments) or len(self.source_use_assessments) != len(self.source_use_occurrences):
            raise EESnapshotIdentityError("source-use declaration/assessment/occurrence populations must align")
        if any(type(item) is not SourceUseDeclaration for item in self.source_use_declarations):
            raise TypeError("source_use_declarations must contain exact SourceUseDeclaration values")
        if any(type(item) is not SourceUseAssessment for item in self.source_use_assessments):
            raise TypeError("source_use_assessments must contain exact SourceUseAssessment values")
        if any(type(item) is not SourceUseOccurrence for item in self.source_use_occurrences):
            raise TypeError("source_use_occurrences must contain exact SourceUseOccurrence values")
        if any(type(item) is not SourceWorkBindingAssessment for item in self.source_bindings):
            raise TypeError("source_bindings must contain exact SourceWorkBindingAssessment values")
        if any(type(row) is not EESnapshotIdentityRow for row in self.source_nodes):
            raise TypeError("source_nodes must contain exact EESnapshotIdentityRow values")
        if any(type(row) is not EESnapshotOperationRow for row in self.operation_rows):
            raise TypeError("operation_rows must contain exact EESnapshotOperationRow values")
        if len({row.source_node_id for row in self.source_nodes}) != len(self.source_nodes):
            raise EESnapshotIdentityError("source node identity population is not unique")
        if len({row.operation_id for row in self.operation_rows}) != len(self.operation_rows):
            raise EESnapshotIdentityError("operation identity population is not unique")
        if any(row.source_instruction_id != self.instruction_fanout.source_instruction_id for row in self.operation_rows):
            raise EESnapshotIdentityError("operation row is outside the declared instruction fan-out")
        if set(self.instruction_fanout.operation_ids) != {row.operation_id for row in self.operation_rows}:
            raise EESnapshotIdentityError("instruction fan-out is not total over operation rows")

    @property
    def source_node_root(self) -> str:
        return set_root(
            "ee_snapshot_source_node",
            (
                leaf_hash("ee_snapshot_source_node_row", row.to_canonical_dict())
                for row in self.source_nodes
            ),
        )

    @property
    def operation_root(self) -> str:
        return seq_root(
            "ee_snapshot_operation",
            tuple(
                leaf_hash("ee_snapshot_operation_row", row.to_canonical_dict())
                for row in sorted(self.operation_rows, key=lambda item: item.sequence)
            ),
        )

    @property
    def account_id(self) -> str:
        return leaf_hash("ee_snapshot_identity_account", self.to_canonical_dict(False))

    def to_canonical_dict(self, include_id: bool = True) -> dict[str, JsonValue]:
        body: dict[str, JsonValue] = {
            "schema": "lawvm.ee_snapshot_identity_account.internal.v1",
            "base_id": self.base_id,
            "oracle_id": self.oracle_id,
            "amendment_id": self.amendment_id,
            "work_id": self.work_id,
            "base_effective_date": self.base_effective_date,
            "amendment_effective_date": self.amendment_effective_date,
            "source_account_root": self.source_account.account_head().source_account_root,
            "initial_state": self.initial_state.to_canonical_dict(),
            "base_manifestation_id": self.base_manifestation_id,
            "amendment_manifestation_id": self.amendment_manifestation_id,
            "oracle_manifestation_id": self.oracle_manifestation_id,
            "source_node_root": self.source_node_root,
            "operation_root": self.operation_root,
            "source_bindings": [
                item.to_canonical_dict(include_id=True) for item in self.source_bindings
            ],
            "source_use_declarations": [
                item.to_canonical_dict(include_id=True)
                for item in self.source_use_declarations
            ],
            "source_use_assessments": [
                item.to_canonical_dict(include_id=True)
                for item in self.source_use_assessments
            ],
            "source_use_occurrences": [
                item.to_canonical_dict(include_id=True)
                for item in self.source_use_occurrences
            ],
            "instruction_fanout": self.instruction_fanout.to_canonical_dict(),
            "identity_crosswalk": self.identity_crosswalk.to_projection(),
            "source_release": self.source_release.to_canonical_dict(),
            "replay_authorized": False,
            "authorizes_mutation": False,
        }
        if include_id:
            body["account_id"] = self.account_id
        return body


def _source_objects(
    *,
    artifact_id: str,
    source_bytes: bytes,
    work_id: str,
    role: str,
    observed_at: str,
) -> tuple[SourceRecord, SourceManifestation]:
    record = SourceRecord(
        jurisdiction="ee",
        keeper="riigi_teataja",
        logical_kind=LogicalKind.ACT_XML,
        logical_key=artifact_id,
        work_id_hint=work_id,
    )
    manifestation = SourceManifestation(
        source_record_id=record.source_record_id(),
        raw_witness_hash=_hash_bytes(source_bytes, "source_bytes"),
        media_type="application/xml",
        fetched_at=observed_at,
        locator=Locator("farchive", f"ee/{artifact_id}.xml", len(source_bytes)),
        availability=Availability.AVAILABLE_IN_EXTERNAL_ARCHIVE,
        keeper_version_hints=None,
    )
    return record, manifestation


def _revision(
    coordinate: SourceUnitCoordinate,
    manifestation: SourceManifestation,
    *,
    text: str,
    structure: JsonValue,
    metadata: JsonValue,
    anchor: str,
    profile: str,
    evidence: tuple[str, ...],
) -> SourceUnitRevision:
    return SourceUnitRevision(
        coordinate_id=coordinate.coordinate_id(),
        manifestation_id=manifestation.manifestation_id(),
        extraction_profile_id=profile,
        semantic_text_hash=leaf_hash("ee_snapshot_semantic_text", {"text": text}),
        structure_root=leaf_hash("ee_snapshot_structure", structure),
        semantic_metadata_root=leaf_hash("ee_snapshot_metadata", metadata),
        source_anchor_hash=anchor,
        extraction_basis="deterministic_ee_ir_snapshot",
        source_evidence_refs=evidence,
    )


def _events(
    records: tuple[SourceRecord, ...],
    manifestations: tuple[SourceManifestation, ...],
    coordinates: tuple[SourceUnitCoordinate, ...],
    revisions: tuple[SourceUnitRevision, ...],
    evidence: tuple[str, ...],
) -> tuple[SourceEvent, ...]:
    events: list[SourceEvent] = []
    seq = 1
    for record, manifestation in sorted(zip(records, manifestations, strict=True), key=lambda pair: pair[1].manifestation_id()):
        refs = tuple(sorted((*evidence, f"manifestation:{manifestation.manifestation_id()}")))
        events.extend(
            (
                ManifestationObservationEvent(
                    account_seq=seq,
                    source_record_id=record.source_record_id(),
                    manifestation_id=manifestation.manifestation_id(),
                    source_evidence_refs=refs,
                ),
                ManifestationDesignationEvent(
                    account_seq=seq + 1,
                    recorded_at="ee_source_account_builder",
                    authority_id="ee_source_account_builder",
                    source_record_id=record.source_record_id(),
                    action=DesignationAction.DESIGNATE,
                    manifestation_id=manifestation.manifestation_id(),
                    source_evidence_refs=refs,
                ),
                AvailabilityEvent(
                    account_seq=seq + 2,
                    recorded_at="ee_source_account_builder",
                    observer_id="ee_source_account_builder",
                    manifestation_id=manifestation.manifestation_id(),
                    availability=Availability.AVAILABLE_IN_EXTERNAL_ARCHIVE,
                    source_evidence_refs=refs,
                ),
            )
        )
        seq += 3
    revision_map = {item.coordinate_id: item for item in revisions}
    for coordinate in sorted(coordinates, key=lambda item: item.coordinate_id()):
        revision = revision_map[coordinate.coordinate_id()]
        refs = tuple(sorted((*evidence, f"revision:{revision.revision_id()}")))
        events.append(
            UnitRevisionDesignationEvent(
                account_seq=seq,
                recorded_at="ee_source_account_builder",
                authority_id="ee_source_account_builder",
                coordinate_id=coordinate.coordinate_id(),
                action=DesignationAction.DESIGNATE,
                revision_id=revision.revision_id(),
                source_evidence_refs=refs,
            )
        )
        seq += 1
    return tuple(events)


def _source_use_records(
    *,
    account: SourceAccount,
    work_binding: dict[str, SourceWorkBindingAssessment],
    uses: tuple[tuple[str, SourceUnitCoordinate, SourceUnitRevision, SourceManifestation, SourceUseKind, str, str], ...],
    policy_id: str,
    protocol_id: str,
    observed_at: str,
) -> tuple[tuple[SourceUseDeclaration, ...], tuple[SourceUseAssessment, ...], tuple[SourceUseOccurrence, ...]]:
    head = account.account_head()
    declarations: list[SourceUseDeclaration] = []
    assessments: list[SourceUseAssessment] = []
    for subject_id, coordinate, revision, manifestation, use_kind, state_root, proposition in uses:
        binding = work_binding[revision.revision_id()]
        declaration = SourceUseDeclaration(
            coordinate_id=coordinate.coordinate_id(),
            revision_id=revision.revision_id(),
            manifestation_id=manifestation.manifestation_id(),
            work_binding_assessment_id=binding.assessment_id(),
            use_kind=use_kind,
            subject_id=subject_id,
            state_root=state_root,
            proposition=proposition,
            source_account_head=head.source_ledger_head,
            source_account_root=head.source_account_root,
            policy_id=policy_id,
            protocol_id=protocol_id,
            declared_by="ee_source_account_builder",
            declared_at=observed_at,
            source_evidence_refs=(f"source_revision:{revision.revision_id()}", subject_id),
        )
        assessment = SourceUseAssessment(
            declaration_id=declaration.declaration_id(),
            coordinate_id=declaration.coordinate_id,
            revision_id=declaration.revision_id,
            manifestation_id=declaration.manifestation_id,
            work_binding_assessment_id=declaration.work_binding_assessment_id,
            use_kind=declaration.use_kind,
            subject_id=declaration.subject_id,
            state_root=declaration.state_root,
            proposition=declaration.proposition,
            source_account_head=head.source_ledger_head,
            source_account_root=head.source_account_root,
            policy_id=policy_id,
            protocol_id=protocol_id,
            verdict=SourceUseAssessmentVerdict.FIT,
            assessed_by="ee_source_account_builder",
            assessed_at=observed_at,
            source_evidence_refs=declaration.source_evidence_refs,
        )
        declarations.append(declaration)
        assessments.append(assessment)
    plan_root = leaf_hash("ee_source_use_plan", {"subjects": [item[0] for item in uses], "account_root": head.source_account_root})
    occurrences = tuple(
        SourceUseOccurrence(
            plan_id="ee_pair_source_use_v1",
            plan_root=plan_root,
            declaration_id=declaration.declaration_id(),
            assessment_id=assessment.assessment_id(),
            coordinate_id=declaration.coordinate_id,
            revision_id=declaration.revision_id,
            manifestation_id=declaration.manifestation_id,
            work_binding_assessment_id=declaration.work_binding_assessment_id,
            use_kind=declaration.use_kind,
            subject_id=declaration.subject_id,
            state_root=declaration.state_root,
            proposition=declaration.proposition,
            source_account_head=head.source_ledger_head,
            source_account_root=head.source_account_root,
            policy_id=declaration.policy_id,
            protocol_id=declaration.protocol_id,
            status=SourceUseOccurrenceStatus.SELECTED,
            decided_by="ee_source_account_builder",
            decided_at=observed_at,
            source_evidence_refs=declaration.source_evidence_refs,
        )
        for declaration, assessment in zip(declarations, assessments, strict=True)
    )
    return tuple(declarations), tuple(assessments), occurrences


def build_ee_snapshot_identity_account(
    *,
    pair_plan: EEOraclePairPlan,
    base_xml: bytes,
    oracle_xml: bytes,
    amendment_xml: bytes,
    base_statute: IRStatute,
    compiled_ops: tuple[LegalOperation, ...],
    observed_at: str = "2026-08-16T00:00:00Z",
) -> EESnapshotIdentityAccount:
    """Build one bounded snapshot-genesis identity account from an exact pair."""

    if type(pair_plan) is not EEOraclePairPlan:
        raise TypeError("pair_plan must be exactly EEOraclePairPlan")
    if not pair_plan.grupi_id or not pair_plan.oracle_id or pair_plan.oracle_grupi_id != pair_plan.grupi_id:
        raise EESnapshotIdentityError("base/oracle pair lacks one exact checked RT group binding")
    if len(pair_plan.amendments_to_apply) != 1:
        raise EESnapshotIdentityError("snapshot identity producer requires exactly one selected amendment")
    selected_amendment = pair_plan.amendments_to_apply[0]
    amendment_id = selected_amendment.aktViide
    if pair_plan.oracle_id == pair_plan.base_id or not base_xml or not oracle_xml or not amendment_xml:
        raise EESnapshotIdentityError("snapshot identity producer requires non-empty base/oracle/amendment bytes")
    if extract_grupi_id(base_xml) != pair_plan.grupi_id or extract_grupi_id(oracle_xml) != pair_plan.grupi_id:
        raise EESnapshotIdentityError("source bytes do not close over the checked RT group")
    base_effective = extract_effective_date(base_xml)
    amendment_effective = selected_amendment.joustumine
    if not base_effective or amendment_effective != pair_plan.as_of:
        raise EESnapshotIdentityError("selected amendment effective date does not close over pair plan")
    if base_statute.statute_id != f"ee/{pair_plan.base_id}":
        raise EESnapshotIdentityError("base IR statute id does not close over pair plan")
    operations = tuple(sorted(compiled_ops, key=lambda item: (item.sequence, item.op_id)))
    if not operations or any(type(item) is not LegalOperation for item in operations):
        raise EESnapshotIdentityError("compiled operation population is empty or untyped")
    work_id = f"ee:rt-group:{pair_plan.grupi_id}"
    base_record, base_manifestation = _source_objects(artifact_id=pair_plan.base_id, source_bytes=base_xml, work_id=work_id, role="consolidated_snapshot", observed_at=observed_at)
    amendment_record, amendment_manifestation = _source_objects(artifact_id=amendment_id, source_bytes=amendment_xml, work_id=work_id, role="amendment_instruction", observed_at=observed_at)
    oracle_record, oracle_manifestation = _source_objects(artifact_id=pair_plan.oracle_id, source_bytes=oracle_xml, work_id=work_id, role="comparison_snapshot", observed_at=observed_at)
    base_root = leaf_hash("ee_snapshot_base_tree", base_statute.to_jsonable_dict())
    amendment_root = _hash_bytes(amendment_xml, "amendment_xml")
    oracle_root = _hash_bytes(oracle_xml, "oracle_xml")
    checkpoint_specs = (
        ("base", base_record, base_manifestation, base_statute, base_root, "ee_snapshot_base_checkpoint"),
        ("amendment", amendment_record, amendment_manifestation, None, amendment_root, "ee_amendment_instruction"),
        ("oracle", oracle_record, oracle_manifestation, None, oracle_root, "ee_oracle_comparison_checkpoint"),
    )
    coordinates: list[SourceUnitCoordinate] = []
    revisions: list[SourceUnitRevision] = []
    special: dict[str, tuple[SourceUnitCoordinate, SourceUnitRevision, SourceManifestation]] = {}
    for label, record, manifestation, statute, root, role in checkpoint_specs:
        coordinate = SourceUnitCoordinate(
            source_record_id=record.source_record_id(),
            work_id=work_id,
            unit_kind=role,
            unit_key=record.logical_key,
            source_role=role,
            topology_path=(role,),
            source_anchor_hash=root,
        )
        revision = _revision(
            coordinate,
            manifestation,
            text=(statute.title if statute is not None else record.logical_key),
            structure=(statute.to_jsonable_dict() if statute is not None else {"artifact": record.logical_key, "root": root}),
            metadata={"role": role},
            anchor=root,
            profile="ee_snapshot_checkpoint_v1",
            evidence=(f"artifact:{record.logical_key}",),
        )
        coordinates.append(coordinate)
        revisions.append(revision)
        special[label] = (coordinate, revision, manifestation)
    node_specs: list[tuple[IRNode, tuple[tuple[str, str], ...], SourceUnitCoordinate, SourceUnitRevision, EESourceNodeLocator]] = []
    seen_paths: set[tuple[tuple[str, str], ...]] = set()
    for node, path in _iter_snapshot_nodes(base_statute.body):
        if path in seen_paths:
            raise EESnapshotIdentityError(f"duplicate source node path in snapshot: {path!r}")
        seen_paths.add(path)
        commitment = _occurrence_commitment(node)
        coordinate = SourceUnitCoordinate(
            source_record_id=base_record.source_record_id(),
            work_id=work_id,
            unit_kind=_kind(node),
            unit_key=f"{_kind(node)}:{path[-1][1]}",
            source_role="consolidated_snapshot_node",
            topology_path=tuple(f"{kind}:{label}" for kind, label in path),
            source_anchor_hash=commitment,
        )
        revision = _revision(
            coordinate,
            base_manifestation,
            text=node.text,
            structure=node.to_jsonable_dict(),
            metadata={"node_kind": _kind(node)},
            anchor=commitment,
            profile="ee_snapshot_node_v1",
            evidence=(f"artifact:{pair_plan.base_id}", f"path:{str(path)}"),
        )
        locator = EESourceNodeLocator(
            manifestation_id=base_manifestation.manifestation_id(),
            revision_id=revision.revision_id(),
            source_unit_id=coordinate.coordinate_id(),
            path=path,
            node_kind=_kind(node),
            occurrence_commitment=commitment,
            publisher_token=None,
        )
        coordinates.append(coordinate)
        revisions.append(revision)
        node_specs.append((node, path, coordinate, revision, locator))
    records = (base_record, amendment_record, oracle_record)
    manifestations = (base_manifestation, amendment_manifestation, oracle_manifestation)
    evidence = (f"pair:{pair_plan.base_id}->{pair_plan.oracle_id}", f"group:{pair_plan.grupi_id}")
    account = SourceAccount(
        records=records,
        manifestations=manifestations,
        coordinates=tuple(coordinates),
        revisions=tuple(revisions),
        events=_events(records, manifestations, tuple(coordinates), tuple(revisions), evidence),
    )
    account_residuals = account.validate()
    if account_residuals:
        raise EESnapshotIdentityError("source account construction failed: " + "; ".join(item.detail for item in account_residuals[:3]))
    head = account.account_head()
    binding_assessments = tuple(
        SourceWorkBindingAssessment(
            revision_id=revision.revision_id(),
            candidate_work_id=work_id,
            proposition="exact_pair_group_binding",
            source_account_head=head.source_ledger_head,
            source_account_root=head.source_account_root,
            policy_id="ee_pair_exact_group_v1",
            protocol_id="ee_source_account_v1",
            verdict=SourceWorkBindingVerdict.BOUND,
            recorded_at=observed_at,
            source_evidence_refs=tuple(sorted((*evidence, f"revision:{revision.revision_id()}"))),
        )
        for _, revision, _ in (special["base"], special["amendment"], special["oracle"])
    )
    binding_map = {assessment.revision_id: assessment for assessment in binding_assessments}
    base_coordinate, base_revision, _ = special["base"]
    amendment_coordinate, amendment_revision, _ = special["amendment"]
    oracle_coordinate, oracle_revision, _ = special["oracle"]
    uses = (
        (f"ee:base:{pair_plan.base_id}", base_coordinate, base_revision, base_manifestation, SourceUseKind.LEGAL_STATE_INPUT, base_root, "selected_consolidated_snapshot"),
        (f"ee:amendment:{amendment_id}", amendment_coordinate, amendment_revision, amendment_manifestation, SourceUseKind.LEGAL_STATE_INPUT, amendment_root, "selected_amendment_instruction"),
        (f"ee:oracle:{pair_plan.oracle_id}", oracle_coordinate, oracle_revision, oracle_manifestation, SourceUseKind.COMPARISON_DISPLAY, oracle_root, "comparison_oracle_only"),
    )
    declarations, assessments, occurrences = _source_use_records(account=account, work_binding=binding_map, uses=uses, policy_id="ee_pair_exact_group_v1", protocol_id="ee_source_use_v1", observed_at=observed_at)
    initial_state = InitialStateEvent(
        work_id=work_id,
        genesis_kind=GenesisKind.OBSERVED_CODIFICATION_SNAPSHOT,
        effective_date=base_effective,
        prior_history_status=PriorHistoryStatus.UNMODELED,
        source_refs=(base_manifestation.manifestation_id(),),
        creation_event_id=base_manifestation.manifestation_id(),
    )
    identity_rows: list[EESnapshotIdentityRow] = []
    for _, path, coordinate, revision, locator in node_specs:
        presence = EESnapshotGenesisPresence(
            source_node_id=locator.locator_id,
            initial_state_event_id=initial_state.initial_state_event_id(),
            work_id=work_id,
            modeled_scope="base_snapshot_nodes_only",
            evidence_refs=(f"artifact:{pair_plan.base_id}", f"path:{str(path)}"),
        )
        entity = ProvisionEntityId(
            work_id=work_id,
            source_manifestation_id=base_manifestation.manifestation_id(),
            source_unit_id=coordinate.coordinate_id(),
            creation_anchor_id=presence.claim_id,
            creation_anchor_kind=CreationAnchorKind.SNAPSHOT_GENESIS,
            construction_family="ee_snapshot_node_v1",
            semantic_discriminator=locator.occurrence_commitment,
        )
        incarnation = ProvisionIncarnationId(entity=entity, creation_event_id=initial_state.initial_state_event_id(), lineage_basis="snapshot_genesis_prior_history_unmodeled")
        assignment = AddressAssignmentId(incarnation=incarnation, address=_node_path(path), valid_from=base_effective, valid_to="", branch_id="actual", assignment_event_id=initial_state.initial_state_event_id())
        identity_rows.append(EESnapshotIdentityRow(locator, presence, entity, incarnation, assignment))
    identity_rows_tuple = tuple(sorted(identity_rows, key=lambda row: row.source_node_id))
    crosswalk = IdentityCrosswalk(
        old_schema="ee_snapshot_source_node_locator_v1",
        new_schema="lawvm_provision_identity_observation_v1",
        old_population_ids=tuple(row.source_node_id for row in identity_rows_tuple),
        new_population_ids=tuple(row.entity_id for row in identity_rows_tuple),
        rows=tuple(
            IdentityCrosswalkRow(
                old_id=row.source_node_id,
                new_ids=(row.entity_id,),
                equivalence_status=IdentityEquivalenceStatus.EQUIVALENT,
                proof_ids=(row.presence_claim.claim_id,),
                # This bounded population has no publication/projection
                # identity.  The address assignment is legal-state evidence
                # carried by ``EESnapshotIdentityRow``; it must not be
                # mislabeled as a projection identifier.
                affected_projection_ids=(),
            )
            for row in identity_rows_tuple
        ),
    )
    node_by_path = {_node_path(row.source_locator.path): row for row in identity_rows_tuple}
    instruction_id = leaf_hash("ee_source_instruction", {"manifestation_id": amendment_manifestation.manifestation_id(), "revision_id": amendment_revision.revision_id()})
    instruction_locator = EESourceInstructionLocator(amendment_manifestation.manifestation_id(), amendment_revision.revision_id(), instruction_id, (0, len(amendment_xml)), _hash_bytes(amendment_xml, "amendment_xml"))
    operation_rows: list[EESnapshotOperationRow] = []
    for index, operation in enumerate(operations):
        bound = node_by_path.get(operation.target)
        if bound is None:
            operation_rows.append(EESnapshotOperationRow(operation.op_id, operation.sequence, operation.action.value, operation.target, instruction_id, index, EESnapshotIdentityStatus.PRESTATE_UNRESOLVED, residual_code="ee_snapshot_target_not_present", residual_detail="operation target is not occupied in the immutable snapshot genesis; no identity fallback was attempted"))
        else:
            operation_rows.append(EESnapshotOperationRow(operation.op_id, operation.sequence, operation.action.value, operation.target, instruction_id, index, EESnapshotIdentityStatus.BOUND, entity_id=bound.entity_id, incarnation_id=bound.incarnation.incarnation_id, assignment_id=bound.assignment.assignment_id))
    operation_rows_tuple = tuple(operation_rows)
    fanout = EESnapshotInstructionFanout(
        instruction_id,
        instruction_locator,
        tuple(sorted(row.operation_id for row in operation_rows_tuple)),
    )
    closure_residuals = _check_ee_source_use_closure(
        source_account=account,
        work_bindings=binding_assessments,
        declarations=declarations,
        assessments=assessments,
        occurrences=occurrences,
    )
    binding_residuals = tuple(
        residual
        for residual in closure_residuals
        if residual.code.value.startswith("source_work_binding_")
    )
    use_residuals = tuple(
        residual
        for residual in closure_residuals
        if not residual.code.value.startswith("source_work_binding_")
    )
    release = EESourceReleaseConclusion(EESourceReleaseDisposition.SERVING if not binding_residuals and not use_residuals else EESourceReleaseDisposition.BLOCKED, f"ee_pair:{pair_plan.base_id}:{pair_plan.oracle_id}", head.source_account_root, len(binding_residuals), len(use_residuals), sum(row.identity_status is EESnapshotIdentityStatus.PRESTATE_UNRESOLVED for row in operation_rows_tuple), tuple(sorted({item.code.value for item in (*binding_residuals, *use_residuals)})))
    return EESnapshotIdentityAccount(pair_plan.base_id, pair_plan.oracle_id, amendment_id, work_id, base_effective, amendment_effective, account, initial_state, base_manifestation.manifestation_id(), amendment_manifestation.manifestation_id(), oracle_manifestation.manifestation_id(), binding_assessments, declarations, assessments, occurrences, identity_rows_tuple, operation_rows_tuple, fanout, crosswalk, release)


def check_ee_snapshot_identity_account(account: EESnapshotIdentityAccount, base_statute: IRStatute, compiled_ops: tuple[LegalOperation, ...]) -> tuple[EESnapshotIdentityResidual, ...]:
    """Independently reconstruct the snapshot population and operation accounting."""

    if type(account) is not EESnapshotIdentityAccount or type(base_statute) is not IRStatute:
        raise TypeError("account and base_statute must be exact typed carriers")
    if type(compiled_ops) is not tuple or any(type(item) is not LegalOperation for item in compiled_ops):
        raise TypeError("compiled_ops must be an exact tuple of LegalOperation values")
    residuals: list[EESnapshotIdentityResidual] = []
    for item in account.source_account.validate():
        residuals.append(EESnapshotIdentityResidual("source_account_invalid", item.subject, item.detail))
    if account.identity_crosswalk.crosswalk_root != account.identity_crosswalk.recompute_root():
        residuals.append(EESnapshotIdentityResidual("crosswalk_root_mismatch", "identity_crosswalk", "stored crosswalk root is not reproducible"))
    base_manifestation = account.source_account.manifestation_map().get(account.base_manifestation_id)
    base_record = (
        account.source_account.record_map().get(base_manifestation.source_record_id)
        if base_manifestation is not None
        else None
    )
    if base_manifestation is None or base_record is None:
        residuals.append(EESnapshotIdentityResidual("base_manifestation_missing", account.base_manifestation_id, "base manifestation is not retained in the source account"))
        return tuple(residuals)
    if base_statute.statute_id != f"ee/{account.base_id}":
        residuals.append(EESnapshotIdentityResidual("base_statute_mismatch", account.base_id, "base IR statute is not the account's exact source work"))
    if base_record.logical_key != account.base_id:
        residuals.append(EESnapshotIdentityResidual("base_record_mismatch", account.base_id, "base manifestation is attached to a different source record"))
    for manifestation_id, expected_key, subject in (
        (account.amendment_manifestation_id, account.amendment_id, "amendment"),
        (account.oracle_manifestation_id, account.oracle_id, "oracle"),
    ):
        manifestation = account.source_account.manifestation_map().get(manifestation_id)
        record = (
            account.source_account.record_map().get(manifestation.source_record_id)
            if manifestation is not None
            else None
        )
        if manifestation is None or record is None:
            residuals.append(
                EESnapshotIdentityResidual(
                    f"{subject}_manifestation_missing",
                    manifestation_id,
                    f"{subject} manifestation is not retained in the source account",
                )
            )
        elif record.logical_key != expected_key:
            residuals.append(
                EESnapshotIdentityResidual(
                    f"{subject}_record_mismatch",
                    expected_key,
                    f"{subject} manifestation is attached to a different source record",
                )
            )
    if (
        account.initial_state.work_id != account.work_id
        or account.initial_state.genesis_kind is not GenesisKind.OBSERVED_CODIFICATION_SNAPSHOT
        or account.initial_state.prior_history_status is not PriorHistoryStatus.UNMODELED
        or account.initial_state.effective_date != account.base_effective_date
        or account.initial_state.source_refs != (account.base_manifestation_id,)
        or account.initial_state.creation_event_id != account.base_manifestation_id
    ):
        residuals.append(EESnapshotIdentityResidual("snapshot_genesis_mismatch", account.work_id, "initial state does not close over the immutable base manifestation and bounded date"))
    node_rows = {row.source_locator.path: row for row in account.source_nodes}
    if len(node_rows) != len(account.source_nodes):
        residuals.append(EESnapshotIdentityResidual("snapshot_path_collision", "source_nodes", "identity account contains duplicate source paths"))
    expected_paths: set[tuple[tuple[str, str], ...]] = set()
    expected_source_ids: set[str] = set()
    expected_entity_ids: set[str] = set()
    expected_crosswalk_rows: list[IdentityCrosswalkRow] = []
    expected_node_by_path: dict[LegalAddress, EESnapshotIdentityRow] = {}
    for node, path in _iter_snapshot_nodes(base_statute.body):
        expected_paths.add(path)
        row = node_rows.get(path)
        if row is None:
            residuals.append(EESnapshotIdentityResidual("snapshot_node_missing", str(path), "source snapshot node has no identity row"))
            continue
        coordinate = account.source_account.coordinate_map().get(row.source_locator.source_unit_id)
        revision = account.source_account.revision_map().get(row.source_locator.revision_id)
        commitment = _occurrence_commitment(node)
        if coordinate is None or revision is None:
            residuals.append(EESnapshotIdentityResidual("snapshot_source_unit_missing", str(path), "source coordinate/revision is not retained"))
            continue
        expected_coordinate = SourceUnitCoordinate(
            source_record_id=base_record.source_record_id(),
            work_id=account.work_id,
            unit_kind=_kind(node),
            unit_key=f"{_kind(node)}:{path[-1][1]}",
            source_role="consolidated_snapshot_node",
            topology_path=tuple(f"{kind}:{label}" for kind, label in path),
            source_anchor_hash=commitment,
        )
        expected_revision = _revision(
            expected_coordinate,
            base_manifestation,
            text=node.text,
            structure=node.to_jsonable_dict(),
            metadata={"node_kind": _kind(node)},
            anchor=commitment,
            profile="ee_snapshot_node_v1",
            evidence=(f"artifact:{account.base_id}", f"path:{str(path)}"),
        )
        expected_locator = EESourceNodeLocator(
            manifestation_id=base_manifestation.manifestation_id(),
            revision_id=expected_revision.revision_id(),
            source_unit_id=expected_coordinate.coordinate_id(),
            path=path,
            node_kind=_kind(node),
            occurrence_commitment=commitment,
            publisher_token=None,
        )
        if (
            coordinate != expected_coordinate
            or revision != expected_revision
            or row.source_locator != expected_locator
            or coordinate.source_record_id != base_record.source_record_id()
            or revision.coordinate_id != coordinate.coordinate_id()
            or revision.manifestation_id != base_manifestation.manifestation_id()
            or coordinate.topology_path != tuple(f"{kind}:{label}" for kind, label in path)
            or row.source_locator.node_kind != _kind(node)
            or row.source_locator.occurrence_commitment != commitment
        ):
            residuals.append(EESnapshotIdentityResidual("snapshot_locator_mismatch", str(path), "node locator does not close over independently reconstructed source evidence"))
        if row.identity_status is not EESnapshotIdentityStatus.BOUND:
            residuals.append(
                EESnapshotIdentityResidual(
                    "snapshot_identity_status_mismatch",
                    str(path),
                    "snapshot-genesis nodes must be explicitly identity-bound; unresolved status belongs on operation targets",
                )
            )
        presence = EESnapshotGenesisPresence(
            expected_locator.locator_id,
            account.initial_state.initial_state_event_id(),
            account.work_id,
            "base_snapshot_nodes_only",
            (f"artifact:{account.base_id}", f"path:{str(path)}"),
        )
        expected_entity = ProvisionEntityId(work_id=account.work_id, source_manifestation_id=base_manifestation.manifestation_id(), source_unit_id=expected_coordinate.coordinate_id(), creation_anchor_id=presence.claim_id, creation_anchor_kind=CreationAnchorKind.SNAPSHOT_GENESIS, construction_family="ee_snapshot_node_v1", semantic_discriminator=commitment)
        expected_incarnation = ProvisionIncarnationId(entity=expected_entity, creation_event_id=account.initial_state.initial_state_event_id(), lineage_basis="snapshot_genesis_prior_history_unmodeled")
        expected_assignment = AddressAssignmentId(incarnation=expected_incarnation, address=_node_path(path), valid_from=account.initial_state.effective_date, valid_to="", branch_id="actual", assignment_event_id=account.initial_state.initial_state_event_id())
        expected_source_ids.add(expected_locator.locator_id)
        expected_entity_ids.add(expected_entity.entity_id)
        expected_node_by_path[_node_path(path)] = EESnapshotIdentityRow(
            expected_locator,
            presence,
            expected_entity,
            expected_incarnation,
            expected_assignment,
        )
        if row.presence_claim != presence or row.entity != expected_entity or row.incarnation != expected_incarnation or row.assignment != expected_assignment:
            residuals.append(EESnapshotIdentityResidual("snapshot_identity_mismatch", str(path), "entity or presence claim differs from source-derived expectation"))
        expected_crosswalk_rows.append(
            IdentityCrosswalkRow(
                old_id=expected_locator.locator_id,
                new_ids=(expected_entity.entity_id,),
                equivalence_status=IdentityEquivalenceStatus.EQUIVALENT,
                proof_ids=(presence.claim_id,),
                affected_projection_ids=(),
            )
        )
    extra = set(node_rows) - expected_paths
    for path in sorted(extra):
        residuals.append(EESnapshotIdentityResidual("snapshot_node_surplus", str(path), "identity account contains a node outside the reconstructed snapshot population"))
    if set(account.identity_crosswalk.old_population_ids) != expected_source_ids or set(account.identity_crosswalk.new_population_ids) != expected_entity_ids:
        residuals.append(EESnapshotIdentityResidual("crosswalk_population_mismatch", "identity_crosswalk", "crosswalk populations differ from independently reconstructed snapshot identities"))
    expected_crosswalk = IdentityCrosswalk(
        old_schema="ee_snapshot_source_node_locator_v1",
        new_schema="lawvm_provision_identity_observation_v1",
        old_population_ids=tuple(expected_source_ids),
        new_population_ids=tuple(expected_entity_ids),
        rows=tuple(expected_crosswalk_rows),
    )
    if account.identity_crosswalk != expected_crosswalk:
        residuals.append(EESnapshotIdentityResidual("crosswalk_rows_mismatch", "identity_crosswalk", "crosswalk rows do not close over independently reconstructed snapshot identities"))
    expected_operations = tuple(sorted(compiled_ops, key=lambda item: (item.sequence, item.op_id)))
    actual_operations = tuple(sorted(account.operation_rows, key=lambda item: (item.sequence, item.operation_id)))
    if len(expected_operations) != len(actual_operations):
        residuals.append(EESnapshotIdentityResidual("operation_population_mismatch", "operations", "operation accounting is not total"))
    coordinate_map = account.source_account.coordinate_map()
    amendment_revisions = tuple(
        revision
        for revision in account.source_account.revisions
        if revision.manifestation_id == account.amendment_manifestation_id
        and (coordinate := coordinate_map.get(revision.coordinate_id)) is not None
        and coordinate.unit_kind == "ee_amendment_instruction"
    )
    if len(amendment_revisions) != 1:
        residuals.append(EESnapshotIdentityResidual("amendment_revision_mismatch", account.amendment_manifestation_id, "source account does not retain exactly one amendment instruction revision"))
        expected_instruction_id = "ee:instruction:unresolved"
    else:
        expected_instruction_id = leaf_hash(
            "ee_source_instruction",
            {
                "manifestation_id": account.amendment_manifestation_id,
                "revision_id": amendment_revisions[0].revision_id(),
            },
        )
    amendment_manifestation = account.source_account.manifestation_map().get(
        account.amendment_manifestation_id
    )
    if len(amendment_revisions) == 1 and amendment_manifestation is not None:
        byte_count = amendment_manifestation.locator.byte_count
        if type(byte_count) is not int or byte_count <= 0:
            residuals.append(
                EESnapshotIdentityResidual(
                    "instruction_locator_length_unavailable",
                    account.amendment_manifestation_id,
                    "amendment manifestation does not retain a positive observed byte count",
                )
            )
        else:
            expected_instruction_locator = EESourceInstructionLocator(
                manifestation_id=amendment_manifestation.manifestation_id(),
                revision_id=amendment_revisions[0].revision_id(),
                source_instruction_id=expected_instruction_id,
                byte_span=(0, byte_count),
                quote_hash=amendment_manifestation.raw_witness_hash,
            )
            if account.instruction_fanout.source_locator != expected_instruction_locator:
                residuals.append(
                    EESnapshotIdentityResidual(
                        "instruction_locator_mismatch",
                        account.instruction_fanout.source_instruction_id,
                        "instruction locator does not close over the exact amendment manifestation and revision",
                    )
                )
    expected_operation_rows: list[EESnapshotOperationRow] = []
    for index, expected in enumerate(expected_operations):
        bound = expected_node_by_path.get(expected.target)
        if bound is None:
            expected_operation_rows.append(EESnapshotOperationRow(expected.op_id, expected.sequence, expected.action.value, expected.target, expected_instruction_id, index, EESnapshotIdentityStatus.PRESTATE_UNRESOLVED, residual_code="ee_snapshot_target_not_present", residual_detail="operation target is not occupied in the immutable snapshot genesis; no identity fallback was attempted"))
        else:
            expected_operation_rows.append(EESnapshotOperationRow(expected.op_id, expected.sequence, expected.action.value, expected.target, expected_instruction_id, index, EESnapshotIdentityStatus.BOUND, entity_id=bound.entity_id, incarnation_id=bound.incarnation.incarnation_id, assignment_id=bound.assignment.assignment_id))
    if tuple(expected_operation_rows) != actual_operations:
        residuals.append(EESnapshotIdentityResidual("operation_row_mismatch", "operations", "operation rows differ from independently reconstructed target bindings"))
    if set(account.instruction_fanout.operation_ids) != {item.operation_id for item in actual_operations} or account.instruction_fanout.source_instruction_id != expected_instruction_id:
        residuals.append(EESnapshotIdentityResidual("instruction_fanout_incomplete", account.instruction_fanout.source_instruction_id, "source instruction fan-out does not account for every operation"))
    expected_binding_revision_ids = {
        revision.revision_id()
        for revision in account.source_account.revisions
        if (coordinate := coordinate_map.get(revision.coordinate_id)) is not None
        and coordinate.unit_kind
        in {
            "ee_snapshot_base_checkpoint",
            "ee_amendment_instruction",
            "ee_oracle_comparison_checkpoint",
        }
    }
    actual_binding_revision_ids = tuple(
        assessment.revision_id for assessment in account.source_bindings
    )
    binding_residuals: list[EESnapshotIdentityResidual] = []
    if (
        len(actual_binding_revision_ids) != len(set(actual_binding_revision_ids))
        or set(actual_binding_revision_ids) != expected_binding_revision_ids
    ):
        binding_residuals.append(
            EESnapshotIdentityResidual(
                "source_binding_population_mismatch",
                account.work_id,
                "source-work binding assessments are not total over the three exact pair checkpoints",
            )
        )
    for assessment in account.source_bindings:
        if assessment.candidate_work_id != account.work_id:
            binding_residuals.append(
                EESnapshotIdentityResidual(
                    "source_binding_work_mismatch",
                    assessment.assessment_id(),
                    "source-work binding assessment names a work other than the checked pair group",
                )
            )
        if assessment.verdict is not SourceWorkBindingVerdict.BOUND:
            binding_residuals.append(
                EESnapshotIdentityResidual(
                    "source_binding_verdict_mismatch",
                    assessment.assessment_id(),
                    "the serving pair requires a bound verdict for every checkpoint",
                )
            )
    closure_residuals = _check_ee_source_use_closure(
        source_account=account.source_account,
        work_bindings=account.source_bindings,
        declarations=account.source_use_declarations,
        assessments=account.source_use_assessments,
        occurrences=account.source_use_occurrences,
    )
    binding_residuals.extend(
        EESnapshotIdentityResidual(item.code.value, item.subject, item.detail)
        for item in closure_residuals
        if item.code.value.startswith("source_work_binding_")
    )
    residuals.extend(binding_residuals)
    use_residuals: list[EESnapshotIdentityResidual] = []
    checkpoint_revisions: dict[str, tuple[SourceUnitRevision, ...]] = {
        role: tuple(
            revision
            for revision in account.source_account.revisions
            if (coordinate := coordinate_map.get(revision.coordinate_id)) is not None
            and coordinate.unit_kind == role
        )
        for role in (
            "ee_snapshot_base_checkpoint",
            "ee_amendment_instruction",
            "ee_oracle_comparison_checkpoint",
        )
    }
    expected_use_specs = (
        (
            "ee_snapshot_base_checkpoint",
            account.base_manifestation_id,
            SourceUseKind.LEGAL_STATE_INPUT,
            f"ee:base:{account.base_id}",
        ),
        (
            "ee_amendment_instruction",
            account.amendment_manifestation_id,
            SourceUseKind.LEGAL_STATE_INPUT,
            f"ee:amendment:{account.amendment_id}",
        ),
        (
            "ee_oracle_comparison_checkpoint",
            account.oracle_manifestation_id,
            SourceUseKind.COMPARISON_DISPLAY,
            f"ee:oracle:{account.oracle_id}",
        ),
    )
    expected_use_keys: set[tuple[str, str, SourceUseKind, str]] = set()
    for role, manifestation_id, use_kind, subject_id in expected_use_specs:
        revisions = checkpoint_revisions[role]
        manifestation = account.source_account.manifestation_map().get(manifestation_id)
        if len(revisions) != 1 or manifestation is None:
            use_residuals.append(
                EESnapshotIdentityResidual(
                    "source_use_population_mismatch",
                    subject_id,
                    "exact pair source use lacks one uniquely retained checkpoint revision and manifestation",
                )
            )
            continue
        expected_use_keys.add(
            (revisions[0].revision_id(), manifestation.manifestation_id(), use_kind, subject_id)
        )
    actual_use_keys = {
        (
            declaration.revision_id,
            declaration.manifestation_id,
            declaration.use_kind,
            declaration.subject_id,
        )
        for declaration in account.source_use_declarations
    }
    if (
        len(actual_use_keys) != len(account.source_use_declarations)
        or actual_use_keys != expected_use_keys
        or len(account.source_use_assessments) != len(expected_use_keys)
        or len(account.source_use_occurrences) != len(expected_use_keys)
    ):
        use_residuals.append(
            EESnapshotIdentityResidual(
                "source_use_population_mismatch",
                account.work_id,
                "source-use declarations, assessments, and occurrences are not total over the exact pair plan",
            )
        )
    for occurrence in account.source_use_occurrences:
        if occurrence.status is not SourceUseOccurrenceStatus.SELECTED:
            use_residuals.append(
                EESnapshotIdentityResidual(
                    "source_use_occurrence_not_selected",
                    occurrence.occurrence_id(),
                    "the serving exact pair plan requires every declared source use to be selected or explicitly re-planned",
                )
            )
    use_residuals.extend(
        EESnapshotIdentityResidual(item.code.value, item.subject, item.detail)
        for item in closure_residuals
        if not item.code.value.startswith("source_work_binding_")
    )
    residuals.extend(use_residuals)
    if account.source_release.source_account_root != account.source_account.account_head().source_account_root:
        residuals.append(EESnapshotIdentityResidual("source_release_root_mismatch", account.source_release.pair_id, "source release does not close over the retained source account root"))
    if account.source_release.pair_id != f"ee_pair:{account.base_id}:{account.oracle_id}" or account.source_release.rule_id != "ee_source_exact_pair_release.v1":
        residuals.append(EESnapshotIdentityResidual("source_release_rule_mismatch", account.source_release.pair_id, "source release uses an unexpected exact-pair rule"))
    expected_identity_residual_count = sum(row.identity_status is EESnapshotIdentityStatus.PRESTATE_UNRESOLVED for row in expected_operation_rows)
    expected_finding_codes = tuple(sorted({item.code for item in (*binding_residuals, *use_residuals)}))
    expected_release_disposition = EESourceReleaseDisposition.SERVING if not binding_residuals and not use_residuals else EESourceReleaseDisposition.BLOCKED
    if (
        account.source_release.binding_residual_count != len(binding_residuals)
        or account.source_release.use_residual_count != len(use_residuals)
        or account.source_release.identity_residual_count != expected_identity_residual_count
        or account.source_release.finding_codes != expected_finding_codes
        or account.source_release.disposition is not expected_release_disposition
    ):
        residuals.append(EESnapshotIdentityResidual("source_release_mismatch", account.source_release.pair_id, "source release counts or disposition differ from independently reconstructed residuals"))
    return tuple(sorted(residuals, key=lambda item: (item.code, item.subject, item.detail)))


def review_ee_snapshot_identity_account(
    account: EESnapshotIdentityAccount,
    base_statute: IRStatute,
    compiled_ops: tuple[LegalOperation, ...],
    *,
    reviewer_id: str = "lawvm.ee_snapshot_identity_checker",
    protocol_id: str = "ee_snapshot_identity_adversarial_review.v1",
    recorded_at: str = "2026-08-16T00:00:00Z",
) -> EEIdentityReleaseConclusion:
    """Emit the bounded identity release only after independent checking.

    This is a review/evidence step, not a promotion step.  A blocked result is
    still useful because it preserves the exact residual population and roots;
    neither disposition can authorize replay, publication, or cross-snapshot
    continuity.
    """

    residuals = check_ee_snapshot_identity_account(account, base_statute, compiled_ops)
    return EEIdentityReleaseConclusion(
        disposition=(
            EEIdentityReleaseDisposition.SERVING
            if not residuals
            else EEIdentityReleaseDisposition.BLOCKED
        ),
        pair_id=f"ee_pair:{account.base_id}:{account.oracle_id}",
        account_id=account.account_id,
        source_account_root=account.source_account.account_head().source_account_root,
        source_node_root=account.source_node_root,
        operation_root=account.operation_root,
        crosswalk_root=account.identity_crosswalk.crosswalk_root,
        fanout_id=account.instruction_fanout.fanout_id,
        residual_count=len(residuals),
        unresolved_operation_count=sum(
            row.identity_status is EESnapshotIdentityStatus.PRESTATE_UNRESOLVED
            for row in account.operation_rows
        ),
        finding_codes=tuple(sorted({item.code for item in residuals})),
        reviewer_id=reviewer_id,
        protocol_id=protocol_id,
        recorded_at=recorded_at,
    )


def check_ee_snapshot_identity_release(
    account: EESnapshotIdentityAccount,
    base_statute: IRStatute,
    compiled_ops: tuple[LegalOperation, ...],
    release: EEIdentityReleaseConclusion,
) -> tuple[EESnapshotIdentityResidual, ...]:
    """Recompute the account and close a bounded identity release over it."""

    if type(release) is not EEIdentityReleaseConclusion:
        raise TypeError("release must be exactly EEIdentityReleaseConclusion")
    account_residuals = check_ee_snapshot_identity_account(
        account,
        base_statute,
        compiled_ops,
    )
    residuals = list(account_residuals)
    expected_finding_codes = tuple(sorted({item.code for item in account_residuals}))
    expected_disposition = (
        EEIdentityReleaseDisposition.SERVING
        if not account_residuals
        else EEIdentityReleaseDisposition.BLOCKED
    )
    def _compare_release_field(
        actual: str | int | tuple[str, ...] | EEIdentityReleaseDisposition,
        expected: str | int | tuple[str, ...] | EEIdentityReleaseDisposition,
        *,
        code: str,
        detail: str,
    ) -> None:
        if actual != expected:
            residuals.append(EESnapshotIdentityResidual(code, release.release_id, detail))

    _compare_release_field(
        release.pair_id,
        f"ee_pair:{account.base_id}:{account.oracle_id}",
        code="identity_release_pair_mismatch",
        detail="release names a different bounded pair",
    )
    _compare_release_field(
        release.account_id,
        account.account_id,
        code="identity_release_account_mismatch",
        detail="release does not close over the complete identity account",
    )
    _compare_release_field(
        release.source_account_root,
        account.source_account.account_head().source_account_root,
        code="identity_release_source_root_mismatch",
        detail="release does not close over the source account root",
    )
    _compare_release_field(
        release.source_node_root,
        account.source_node_root,
        code="identity_release_node_root_mismatch",
        detail="release does not close over the source-node root",
    )
    _compare_release_field(
        release.operation_root,
        account.operation_root,
        code="identity_release_operation_root_mismatch",
        detail="release does not close over the operation root",
    )
    _compare_release_field(
        release.crosswalk_root,
        account.identity_crosswalk.crosswalk_root,
        code="identity_release_crosswalk_root_mismatch",
        detail="release does not close over the identity crosswalk root",
    )
    _compare_release_field(
        release.fanout_id,
        account.instruction_fanout.fanout_id,
        code="identity_release_fanout_mismatch",
        detail="release does not close over the instruction fan-out",
    )
    _compare_release_field(
        release.disposition,
        expected_disposition,
        code="identity_release_disposition_mismatch",
        detail="release disposition differs from independent checker residuals",
    )
    _compare_release_field(
        release.residual_count,
        len(account_residuals),
        code="identity_release_residual_count_mismatch",
        detail="release residual count differs from independent checker residuals",
    )
    _compare_release_field(
        release.unresolved_operation_count,
        sum(
            row.identity_status is EESnapshotIdentityStatus.PRESTATE_UNRESOLVED
            for row in account.operation_rows
        ),
        code="identity_release_unresolved_operation_count_mismatch",
        detail="release does not account for typed unresolved operation targets",
    )
    _compare_release_field(
        release.finding_codes,
        expected_finding_codes,
        code="identity_release_finding_codes_mismatch",
        detail="release finding codes differ from independent checker residuals",
    )
    if release.rule_id != "ee_snapshot_identity_release.v1":
        residuals.append(
            EESnapshotIdentityResidual(
                "identity_release_rule_mismatch",
                release.release_id,
                "release uses an unexpected bounded identity review rule",
            )
        )
    if (
        release.prior_history_status is not PriorHistoryStatus.UNMODELED
        or release.original_enactment_claim
        or release.cross_snapshot_continuity
        or release.public_identity_schema
        or not release.legacy_fallbacks_disabled
        or release.replay_authorized
        or release.authorizes_mutation
    ):
        residuals.append(
            EESnapshotIdentityResidual(
                "identity_release_nonclaim_mismatch",
                release.release_id,
                "bounded identity release carries a forbidden history, continuity, public-schema, fallback, or authority claim",
            )
        )
    return tuple(sorted(residuals, key=lambda item: (item.code, item.subject, item.detail)))


def verify_ee_snapshot_identity_release(
    account: EESnapshotIdentityAccount,
    base_statute: IRStatute,
    compiled_ops: tuple[LegalOperation, ...],
    release: EEIdentityReleaseConclusion,
) -> None:
    """Require an exact serving release and an empty independent check."""

    residuals = check_ee_snapshot_identity_release(
        account,
        base_statute,
        compiled_ops,
        release,
    )
    if residuals:
        first = residuals[0]
        raise EESnapshotIdentityError(f"{first.code}: {first.subject}: {first.detail}")


def verify_ee_snapshot_identity_account(account: EESnapshotIdentityAccount, base_statute: IRStatute, compiled_ops: tuple[LegalOperation, ...]) -> None:
    residuals = check_ee_snapshot_identity_account(account, base_statute, compiled_ops)
    if residuals:
        first = residuals[0]
        raise EESnapshotIdentityError(f"{first.code}: {first.subject}: {first.detail}")


__all__ = [
    "EEIdentityReleaseConclusion",
    "EEIdentityReleaseDisposition",
    "EESnapshotGenesisPresence",
    "EESnapshotIdentityAccount",
    "EESnapshotIdentityError",
    "EESnapshotIdentityResidual",
    "EESnapshotIdentityRow",
    "EESnapshotIdentityStatus",
    "EESnapshotInstructionFanout",
    "EESnapshotOperationRow",
    "EESourceInstructionLocator",
    "EESourceNodeLocator",
    "EESourceReleaseConclusion",
    "EESourceReleaseDisposition",
    "build_ee_snapshot_identity_account",
    "check_ee_snapshot_identity_account",
    "check_ee_snapshot_identity_release",
    "review_ee_snapshot_identity_account",
    "verify_ee_snapshot_identity_account",
    "verify_ee_snapshot_identity_release",
]
