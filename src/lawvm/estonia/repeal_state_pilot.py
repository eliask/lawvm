"""Bounded Estonia structural-repeal state and root pilot.

This module is a small, evidence-producing seam between the already typed
Estonia operation waist and the existing copy-on-write tree primitives.  It is
intentionally *not* a replacement replay kernel: it records every typed
``LegalOperation`` occurrence, consumes only the typed ``REPEAL`` member, binds
each target to the snapshot-genesis identity rows, and emits a sealed before /
after state account.  Source prose, selection-note attributes, and rendered
oracle text are never consulted here.

The pilot is bounded to one immutable snapshot.  A positive result does not
claim original enactment, cross-snapshot continuity, public identity stability,
or replay authority.  The existing Estonia replay remains the legal-state
consumer; these carriers are an independent accounting/checking surface for a
structural-repeal wave.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, field
from enum import StrEnum
from typing import ClassVar

from lawvm.core.ir import IRNode, IRStatute, LegalAddress, LegalOperation, ScopePredicate
from lawvm.core.ir_helpers import structural_subtree_hash
from lawvm.core.occupancy import (
    InvalidOccupancyTransition,
    OccupancyAction,
    OccupancyClass,
    validate_transition,
)
from lawvm.core.promotion_chain_carriers.state_snapshot import ImmutableIRStateSnapshot
from lawvm.core.provenance import MigrationEvent
from lawvm.core.semantic_types import IRNodeKind, StructuralAction
from lawvm.core.tree_ops import replace_at_address_required, resolve_address, normalized_label_key
from lawvm.estonia.snapshot_identity import (
    EESnapshotIdentityAccount,
    EESnapshotIdentityRow,
    EESnapshotOperationRow,
    EESnapshotIdentityStatus,
    EESourceReleaseDisposition,
    check_ee_snapshot_identity_account,
)
from lawvm.substrate.canonical_json import JsonValue
from lawvm.substrate.roots import leaf_hash, seq_root


EE_REPEAL_PILOT_RULE_ID = "ee.structural_repeal_state_pilot.v1"
EE_REPEAL_POLICY_ID = "ee.repeal_to_tombstone.v1"


class EERepealPilotError(ValueError):
    """A malformed bounded pilot input or sealed result."""


class EERepealResidualCode(StrEnum):
    OPERATION_ROW_MISSING = "operation_row_missing"
    OPERATION_ROW_MISMATCH = "operation_row_mismatch"
    ACTION_OUT_OF_SCOPE = "action_out_of_scope"
    TARGET_ABSENT = "target_absent"
    TARGET_AMBIGUOUS = "target_ambiguous"
    TARGET_IDENTITY_MISSING = "target_identity_missing"
    TARGET_IDENTITY_UNRESOLVED = "target_identity_unresolved"
    MIGRATION_WITNESS_UNBOUND = "migration_witness_unbound"
    OCCUPANCY_TRANSITION_BLOCKED = "occupancy_transition_blocked"
    IDENTITY_CROSSWALK_MISMATCH = "identity_crosswalk_mismatch"
    INPUT_POPULATION_INVALID = "input_population_invalid"
    STATE_ROOT_MISMATCH = "state_root_mismatch"
    OPERATION_ROOT_MISMATCH = "operation_root_mismatch"
    EXECUTION_ROOT_MISMATCH = "execution_root_mismatch"
    RECEIPT_CHAIN_MISMATCH = "receipt_chain_mismatch"
    RELEASE_ROOT_MISMATCH = "release_root_mismatch"


class EERepealDisposition(StrEnum):
    APPLIED = "applied"
    IDEMPOTENT = "idempotent"
    BLOCKED = "blocked"
    AMBIGUOUS = "ambiguous"
    UNSUPPORTED = "unsupported"


class EEPresenceWitness(StrEnum):
    ABSENT = "absent"
    SUBSTANTIVE = "substantive"
    TOMBSTONE = "tombstone"
    TRANSITION_SCAFFOLD = "transition_scaffold"
    PUBLISHER_STUB = "publisher_stub"


class EELineageStatus(StrEnum):
    ACTIVE = "active"
    TOMBSTONED = "tombstoned"
    UNRESOLVED = "unresolved"


def _token(value: str, field_name: str, *, allow_empty: bool = False) -> str:
    if type(value) is not str:
        raise EERepealPilotError(f"{field_name} must be an exact str")
    if not allow_empty and not value:
        raise EERepealPilotError(f"{field_name} must be non-empty")
    if value != value.strip():
        raise EERepealPilotError(f"{field_name} must not have surrounding whitespace")
    return value


def _hash(value: str, field_name: str) -> str:
    value = _token(value, field_name)
    if (
        len(value) != len("sha256:") + 64
        or not value.startswith("sha256:")
        or any(character not in "0123456789abcdef" for character in value[7:])
    ):
        raise EERepealPilotError(f"{field_name} must be a canonical sha256 hash")
    return value


def _address(address: LegalAddress) -> dict[str, JsonValue]:
    if type(address) is not LegalAddress:
        raise TypeError("address must be exactly LegalAddress")
    return {
        "path": [[kind, label] for kind, label in address.path],
        "special": address.special.value if address.special is not None else None,
        "ordinals": [[index, ordinal] for index, ordinal in address.ordinals],
        "root": address.root,
    }


def _scope_projection(scopes: tuple[ScopePredicate, ...]) -> list[JsonValue]:
    if type(scopes) is not tuple or any(type(item) is not ScopePredicate for item in scopes):
        raise TypeError("applicability must be a tuple of ScopePredicate values")
    return [
        {"dimension": item.dimension, "includes": sorted(item.includes)}
        for item in scopes
    ]


def _payload_root(operation: LegalOperation) -> str:
    payload: JsonValue = (
        None
        if operation.payload is None
        else _payload_projection(operation.payload, path="operation.payload")
    )
    return leaf_hash("ee_compiled_repeal_payload", payload)


def _payload_projection(value: object, *, path: str) -> JsonValue:
    """Project the typed EE payload sidecars without a raw-text reread.

    ``IRNode.to_jsonable_dict`` intentionally rejects frontend typed evidence
    such as ``EETextRewriteWitness``.  X10 still needs an attrs-complete
    operation identity, so this local projection names the small Estonia
    sidecar vocabulary explicitly and fails closed for an unregistered type.
    It is a projection-only seam; it grants no replay authority and never
    reconstructs an operation from source text.
    """

    from lawvm.estonia.ee_instruction_waist import (
        EESentenceTargetMeta,
        EEItemSelectionMeta,
        EESectionSelectionMeta,
        EESubsectionSelectionMeta,
        EESubsectionTextScopeMeta,
        EETextReplaceMode,
        EETextRewrite,
        EETextRewriteWitness,
    )

    if value is None:
        return None
    if type(value) is str:
        return value
    if type(value) is int:
        return value
    if type(value) is bool:
        return value
    if type(value) is EETextReplaceMode:
        return value.value
    if type(value) is IRNode:
        return {
            "kind": str(value.kind),
            "label": value.label,
            "text": value.text,
            "attrs": _payload_projection(value.attrs, path=f"{path}.attrs"),
            "children": [
                _payload_projection(child, path=f"{path}.children[{index}]")
                for index, child in enumerate(value.children)
            ],
        }
    if type(value) is EETextRewriteWitness:
        return {
            "schema": "lawvm.ee_text_rewrite_witness.internal.v1",
            "source_text": value.source_text,
            "rewrite": _payload_projection(value.rewrite, path=f"{path}.rewrite"),
        }
    if type(value) is EETextRewrite:
        return {
            "schema": "lawvm.ee_text_rewrite.internal.v1",
            "old_surface": value.old_surface,
            "new_surface": value.new_surface,
            "mode": _payload_projection(value.mode, path=f"{path}.mode"),
            "case_inflected": value.case_inflected,
            "scope_chapters": list(value.scope_chapters),
            "exclude_paths": [
                [[kind, label] for kind, label in tree_path]
                for tree_path in value.exclude_paths
            ],
            "generic_minister_plural": value.generic_minister_plural,
            "old_titles": list(value.old_titles),
            "source_family": value.source_family,
            "appendix_table_update": value.appendix_table_update,
            "appendix_marker": value.appendix_marker,
            "appendix_table_categories": list(value.appendix_table_categories),
        }
    if type(value) is EESentenceTargetMeta:
        return {
            "schema": "lawvm.ee_sentence_target_meta.internal.v1",
            "sentence_indexes": list(value.sentence_indexes),
            "mode": value.mode,
        }
    if type(value) is EESubsectionTextScopeMeta:
        return {
            "schema": "lawvm.ee_subsection_text_scope_meta.internal.v1",
            "intro_only": value.intro_only,
        }
    if type(value) is EESectionSelectionMeta:
        return {
            "schema": "lawvm.ee_section_selection_meta.internal.v1",
            "explicit_labels": list(value.explicit_labels),
            "plain_numeric_ranges": [list(item) for item in value.plain_numeric_ranges],
        }
    if type(value) is EESubsectionSelectionMeta:
        return {
            "schema": "lawvm.ee_subsection_selection_meta.internal.v1",
            "explicit_labels": list(value.explicit_labels),
            "plain_numeric_ranges": [list(item) for item in value.plain_numeric_ranges],
            "label_ranges": [list(item) for item in value.label_ranges],
        }
    if type(value) is EEItemSelectionMeta:
        return {
            "schema": "lawvm.ee_item_selection_meta.internal.v1",
            "explicit_labels": list(value.explicit_labels),
            "plain_numeric_ranges": [list(item) for item in value.plain_numeric_ranges],
            "label_ranges": [list(item) for item in value.label_ranges],
        }
    if isinstance(value, Mapping):
        projection: dict[str, JsonValue] = {}
        for key, inner in value.items():
            if type(key) is not str:
                raise TypeError(f"{path} has a non-string payload attribute key")
            projection[key] = _payload_projection(inner, path=f"{path}.{key}")
        return projection
    if type(value) is list:
        return [
            _payload_projection(inner, path=f"{path}[{index}]")
            for index, inner in enumerate(value)
        ]
    if type(value) is tuple:
        return [
            _payload_projection(inner, path=f"{path}[{index}]")
            for index, inner in enumerate(value)
        ]
    raise TypeError(
        f"{path} contains an unregistered typed payload value "
        f"{type(value).__module__}.{type(value).__qualname__}"
    )


def _node_witness(node: IRNode | None) -> tuple[EEPresenceWitness, OccupancyClass]:
    if node is None:
        return EEPresenceWitness.ABSENT, OccupancyClass.ABSENT
    attrs = node.attrs
    # The legal tombstone marker owns the occupancy result.  Transient and
    # publisher markers remain separate witnesses and are never silently
    # promoted to substantive legal content.
    if attrs.get("kehtetu") is True:
        return EEPresenceWitness.TOMBSTONE, OccupancyClass.TOMBSTONE
    if attrs.get("lawvm_transition_scaffold") is True:
        return EEPresenceWitness.TRANSITION_SCAFFOLD, OccupancyClass.SCAFFOLD
    if attrs.get("publisher_stub") is True:
        return EEPresenceWitness.PUBLISHER_STUB, OccupancyClass.SCAFFOLD
    return EEPresenceWitness.SUBSTANTIVE, OccupancyClass.SUBSTANTIVE


def _matching_children(node: IRNode, kind: str, label: str) -> list[IRNode]:
    normalized = normalized_label_key(label)
    return [
        child
        for child in node.children
        if child.kind.value == kind and normalized_label_key(child.label) == normalized
    ]


def _candidate_addresses(tree: IRNode, target: LegalAddress) -> tuple[LegalAddress, ...]:
    """Enumerate every exact target candidate, preserving duplicate ordinals."""

    if not target.path:
        return ()

    candidates: list[LegalAddress] = []

    def walk(
        current: IRNode,
        depth: int,
        path: tuple[tuple[str, str], ...],
        ordinals: tuple[tuple[int, int], ...],
    ) -> None:
        kind, label = target.path[depth]
        matches = _matching_children(current, kind, label)
        requested = target.ordinal_at(depth)
        if requested is not None:
            if requested > len(matches):
                return
            indexed = ((requested, matches[requested - 1]),)
        else:
            indexed = tuple((index, child) for index, child in enumerate(matches, start=1))
        for ordinal, child in indexed:
            child_path = (*path, (kind, label))
            child_ordinals = ordinals
            if requested is not None or len(matches) > 1:
                child_ordinals = (*ordinals, (depth, ordinal))
            if depth == len(target.path) - 1:
                candidates.append(
                    LegalAddress(
                        path=child_path,
                        special=target.special,
                        ordinals=child_ordinals,
                        root=target.root,
                    )
                )
            else:
                walk(child, depth + 1, child_path, child_ordinals)

    walk(tree, 0, (), ())
    return tuple(candidates)


def _subtree_addresses(node: IRNode, address: LegalAddress) -> tuple[LegalAddress, ...]:
    """Return the complete target-region footprint in document order."""

    values: list[LegalAddress] = []

    def walk(current: IRNode, prefix: LegalAddress) -> None:
        values.append(prefix)
        for child in current.children:
            if child.label is None:
                continue
            siblings = [
                sibling
                for sibling in current.children
                if sibling.kind is child.kind
                and sibling.label is not None
                and normalized_label_key(sibling.label) == normalized_label_key(child.label)
            ]
            sibling_ordinal = next(
                ordinal
                for ordinal, sibling in enumerate(siblings, start=1)
                if sibling is child
            )
            child_ordinals = prefix.ordinals
            if len(siblings) > 1:
                child_ordinals = (*child_ordinals, (len(prefix.path), sibling_ordinal))
            walk(
                child,
                LegalAddress(
                    path=(*prefix.path, (child.kind.value, child.label)),
                    ordinals=child_ordinals,
                    root=prefix.root,
                ),
            )

    walk(node, address)
    return tuple(values)


def _tombstone(node: IRNode) -> IRNode:
    """Materialize EE's addressable repeal tombstone for one target region."""

    if node.kind in {
        IRNodeKind.SECTION,
        IRNodeKind.SUBSECTION,
        IRNodeKind.ITEM,
    }:
        return IRNode(
            kind=node.kind,
            label=node.label,
            text="",
            attrs={"kehtetu": True},
            children=(),
        )
    # Container repeal preserves governed heading/topology while recursively
    # tombstoning its legal descendants.  The target subtree is the declared
    # mutation region, so no sibling can be touched by this transformation.
    return IRNode(
        kind=node.kind,
        label=node.label,
        text=node.text,
        attrs=dict(node.attrs),
        children=tuple(_tombstone(child) for child in node.children),
    )


@dataclass(frozen=True, slots=True)
class EERepealResidual:
    code: EERepealResidualCode
    subject: str
    detail: str
    operation_id: str = ""

    replay_authorized: ClassVar[bool] = False
    authorizes_mutation: ClassVar[bool] = False

    def __post_init__(self) -> None:
        if type(self.code) is not EERepealResidualCode:
            raise TypeError("residual code must be EERepealResidualCode")
        _token(self.subject, "subject")
        _token(self.detail, "detail")
        _token(self.operation_id, "operation_id", allow_empty=True)

    def to_canonical_dict(self) -> dict[str, JsonValue]:
        return {
            "code": self.code.value,
            "subject": self.subject,
            "detail": self.detail,
            "operation_id": self.operation_id,
            "replay_authorized": False,
            "authorizes_mutation": False,
        }


@dataclass(frozen=True, slots=True)
class EECompiledRepealOccurrence:
    operation_id: str
    sequence: int
    source_instruction_id: str
    action: StructuralAction
    target: LegalAddress
    applicability: tuple[ScopePredicate, ...]
    effective: str
    branch_id: str
    payload_root: str
    occurrence_id: str = field(init=False)

    replay_authorized: ClassVar[bool] = False
    authorizes_mutation: ClassVar[bool] = False

    def __post_init__(self) -> None:
        _token(self.operation_id, "operation_id")
        if type(self.sequence) is not int or self.sequence < 0:
            raise EERepealPilotError("sequence must be a non-negative int")
        _token(self.source_instruction_id, "source_instruction_id")
        if type(self.action) is not StructuralAction:
            raise TypeError("action must be exactly StructuralAction")
        if type(self.target) is not LegalAddress or not self.target.path:
            raise TypeError("target must be a non-empty LegalAddress")
        object.__setattr__(self, "applicability", tuple(self.applicability))
        if any(type(item) is not ScopePredicate for item in self.applicability):
            raise TypeError("applicability must contain ScopePredicate values")
        _token(self.effective, "effective", allow_empty=True)
        _token(self.branch_id, "branch_id", allow_empty=True)
        _hash(self.payload_root, "payload_root")
        object.__setattr__(self, "occurrence_id", leaf_hash("ee_compiled_repeal_occurrence", self.to_canonical_dict(False)))

    def to_canonical_dict(self, include_id: bool = True) -> dict[str, JsonValue]:
        body: dict[str, JsonValue] = {
            "schema": "lawvm.ee_compiled_repeal_occurrence.internal.v1",
            "operation_id": self.operation_id,
            "sequence": self.sequence,
            "source_instruction_id": self.source_instruction_id,
            "action": self.action.value,
            "target": _address(self.target),
            "applicability": _scope_projection(self.applicability),
            "effective": self.effective,
            "branch_id": self.branch_id,
            "payload_root": self.payload_root,
            "replay_authorized": False,
            "authorizes_mutation": False,
        }
        if include_id:
            body["occurrence_id"] = self.occurrence_id
        return body


@dataclass(frozen=True, slots=True)
class EEPrestateMigrationWitness:
    """Evidence binding a bounded move/renumber event to a snapshot row.

    The X9 identity row remains anchored to snapshot genesis.  This carrier
    records a later source-side move/renumber witness without rewriting that
    genesis assignment, rekeying the incarnation, or granting replay
    authority.  An event whose destination is not the exact current
    assignment remains a typed residual in the pilot fold.
    """

    event: MigrationEvent
    entity_id: str
    incarnation_id: str
    witness_id: str = field(init=False)

    replay_authorized: ClassVar[bool] = False
    authorizes_mutation: ClassVar[bool] = False

    def __post_init__(self) -> None:
        if type(self.event) is not MigrationEvent:
            raise TypeError("event must be exactly MigrationEvent")
        if self.event.kind not in {"move", "renumber"}:
            raise EERepealPilotError(
                "bounded EE prestate migration witness accepts only move/renumber events"
            )
        if self.event.from_address == self.event.to_address:
            raise EERepealPilotError("migration witness must change the address")
        _hash(self.entity_id, "entity_id")
        _hash(self.incarnation_id, "incarnation_id")
        object.__setattr__(
            self,
            "witness_id",
            leaf_hash("ee_prestate_migration_witness", self.to_canonical_dict(False)),
        )

    def to_canonical_dict(self, include_id: bool = True) -> dict[str, JsonValue]:
        body: dict[str, JsonValue] = {
            "schema": "lawvm.ee_prestate_migration_witness.internal.v1",
            "event_id": self.event.event_id,
            "kind": self.event.kind,
            "from_address": _address(self.event.from_address),
            "to_address": _address(self.event.to_address),
            "effective": self.event.effective,
            "source_statute": self.event.source_statute,
            "entity_id": self.entity_id,
            "incarnation_id": self.incarnation_id,
            "replay_authorized": False,
            "authorizes_mutation": False,
        }
        if include_id:
            body["witness_id"] = self.witness_id
        return body


@dataclass(frozen=True, slots=True)
class EERepealTargetBinding:
    operation_id: str
    target: LegalAddress
    candidates: tuple[LegalAddress, ...]
    cardinality: int
    selected: LegalAddress | None
    entity_id: str | None
    incarnation_id: str | None
    assignment_id: str | None
    presence_witness: EEPresenceWitness
    occupancy_before: OccupancyClass
    occupancy_after: OccupancyClass
    lineage_before: EELineageStatus
    lineage_after: EELineageStatus
    disposition: EERepealDisposition
    residual_code: EERepealResidualCode | None = None
    residual_detail: str = ""
    binding_id: str = field(init=False)

    replay_authorized: ClassVar[bool] = False
    authorizes_mutation: ClassVar[bool] = False

    def __post_init__(self) -> None:
        _token(self.operation_id, "operation_id")
        if type(self.target) is not LegalAddress:
            raise TypeError("target must be exactly LegalAddress")
        object.__setattr__(self, "candidates", tuple(self.candidates))
        if any(type(item) is not LegalAddress for item in self.candidates):
            raise TypeError("candidates must contain LegalAddress values")
        if len(set(self.candidates)) != len(self.candidates):
            raise EERepealPilotError("candidate target population is not unique")
        if self.cardinality != len(self.candidates) or self.cardinality < 0:
            raise EERepealPilotError("candidate cardinality does not close over the population")
        if self.selected is not None and self.selected not in self.candidates:
            raise EERepealPilotError("selected target is outside the candidate population")
        if type(self.presence_witness) is not EEPresenceWitness:
            raise TypeError("presence_witness must be EEPresenceWitness")
        if type(self.occupancy_before) is not OccupancyClass or type(self.occupancy_after) is not OccupancyClass:
            raise TypeError("occupancy fields must be OccupancyClass")
        if type(self.lineage_before) is not EELineageStatus or type(self.lineage_after) is not EELineageStatus:
            raise TypeError("lineage fields must be EELineageStatus")
        if type(self.disposition) is not EERepealDisposition:
            raise TypeError("disposition must be EERepealDisposition")
        if self.residual_code is not None and type(self.residual_code) is not EERepealResidualCode:
            raise TypeError("residual_code must be EERepealResidualCode or None")
        _token(self.residual_detail, "residual_detail", allow_empty=True)
        for value, name in (
            (self.entity_id, "entity_id"),
            (self.incarnation_id, "incarnation_id"),
            (self.assignment_id, "assignment_id"),
        ):
            if value is not None:
                _hash(value, name)
        if self.residual_code is None and self.residual_detail:
            raise EERepealPilotError("a residual detail requires a residual code")
        if self.residual_code is not None and not self.residual_detail:
            raise EERepealPilotError("a residual code requires a residual detail")
        if self.disposition in {
            EERepealDisposition.APPLIED,
            EERepealDisposition.IDEMPOTENT,
        }:
            if self.selected is None or any(
                value is None
                for value in (self.entity_id, self.incarnation_id, self.assignment_id)
            ):
                raise EERepealPilotError(
                    "a successful target binding requires one selected target and all identity ids"
                )
            if self.residual_code is not None:
                raise EERepealPilotError("a successful target binding cannot carry a residual")
        object.__setattr__(self, "binding_id", leaf_hash("ee_repeal_target_binding", self.to_canonical_dict(False)))

    def to_canonical_dict(self, include_id: bool = True) -> dict[str, JsonValue]:
        body: dict[str, JsonValue] = {
            "schema": "lawvm.ee_repeal_target_binding.internal.v1",
            "operation_id": self.operation_id,
            "target": _address(self.target),
            "candidates": [_address(item) for item in self.candidates],
            "cardinality": self.cardinality,
            "selected": None if self.selected is None else _address(self.selected),
            "entity_id": self.entity_id,
            "incarnation_id": self.incarnation_id,
            "assignment_id": self.assignment_id,
            "presence_witness": self.presence_witness.value,
            "occupancy_before": self.occupancy_before.value,
            "occupancy_after": self.occupancy_after.value,
            "lineage_before": self.lineage_before.value,
            "lineage_after": self.lineage_after.value,
            "disposition": self.disposition.value,
            "residual_code": None if self.residual_code is None else self.residual_code.value,
            "residual_detail": self.residual_detail,
            "replay_authorized": False,
            "authorizes_mutation": False,
        }
        if include_id:
            body["binding_id"] = self.binding_id
        return body


@dataclass(frozen=True, slots=True)
class EELegalStateValue:
    """Deep-owned IR state plus attrs-complete and attrs-blind commitments."""

    statute_id: str
    title: str
    snapshot: ImmutableIRStateSnapshot
    state_root: str = field(init=False)
    structural_root: str = field(init=False)

    replay_authorized: ClassVar[bool] = False
    authorizes_mutation: ClassVar[bool] = False

    def __post_init__(self) -> None:
        _token(self.statute_id, "statute_id")
        _token(self.title, "title", allow_empty=True)
        if type(self.snapshot) is not ImmutableIRStateSnapshot:
            raise TypeError("snapshot must be exactly ImmutableIRStateSnapshot")
        body = self.snapshot.to_ir_node()
        object.__setattr__(
            self,
            "state_root",
            leaf_hash(
                "ee_legal_state_value",
                {
                    "statute_id": self.statute_id,
                    "title": self.title,
                    "snapshot_root": self.snapshot.snapshot_root,
                    "body": self.snapshot.canonical_projection(),
                },
            ),
        )
        object.__setattr__(
            self,
            "structural_root",
            leaf_hash(
                "ee_legal_state_structure",
                {
                    "statute_id": self.statute_id,
                    "structural_subtree_hash": structural_subtree_hash(body),
                },
            ),
        )

    @classmethod
    def from_statute(cls, statute: IRStatute) -> "EELegalStateValue":
        if type(statute) is not IRStatute:
            raise TypeError("statute must be exactly IRStatute")
        return cls(
            statute_id=statute.statute_id,
            title=statute.title,
            snapshot=ImmutableIRStateSnapshot(exclusively_owned_root=statute.body),
        )

    @classmethod
    def from_body(cls, prior: "EELegalStateValue", body: IRNode) -> "EELegalStateValue":
        if type(prior) is not EELegalStateValue or type(body) is not IRNode:
            raise TypeError("prior and body must be exact typed values")
        return cls(
            statute_id=prior.statute_id,
            title=prior.title,
            snapshot=ImmutableIRStateSnapshot(exclusively_owned_root=body),
        )

    @property
    def body(self) -> IRNode:
        return self.snapshot.to_ir_node()

    def to_canonical_dict(self) -> dict[str, JsonValue]:
        return {
            "schema": "lawvm.ee_legal_state_value.internal.v1",
            "statute_id": self.statute_id,
            "title": self.title,
            "snapshot_root": self.snapshot.snapshot_root,
            "node_count": self.snapshot.node_count,
            "state_root": self.state_root,
            "structural_root": self.structural_root,
            "replay_authorized": False,
            "authorizes_mutation": False,
        }


@dataclass(frozen=True, slots=True)
class EERepealReceipt:
    operation_id: str
    attempt_id: str
    before_state_root: str
    after_state_root: str
    before_target_root: str
    after_target_root: str
    mutation_paths: tuple[LegalAddress, ...]
    disposition: EERepealDisposition
    receipt_id: str = field(init=False)

    replay_authorized: ClassVar[bool] = False
    authorizes_mutation: ClassVar[bool] = False

    def __post_init__(self) -> None:
        _token(self.operation_id, "operation_id")
        _hash(self.attempt_id, "attempt_id")
        for value, name in (
            (self.before_state_root, "before_state_root"),
            (self.after_state_root, "after_state_root"),
            (self.before_target_root, "before_target_root"),
            (self.after_target_root, "after_target_root"),
        ):
            _hash(value, name)
        object.__setattr__(self, "mutation_paths", tuple(self.mutation_paths))
        if any(type(item) is not LegalAddress for item in self.mutation_paths):
            raise TypeError("mutation_paths must contain LegalAddress values")
        if len(set(self.mutation_paths)) != len(self.mutation_paths):
            raise EERepealPilotError("mutation footprint contains duplicate addresses")
        if type(self.disposition) is not EERepealDisposition:
            raise TypeError("disposition must be EERepealDisposition")
        if self.disposition is EERepealDisposition.APPLIED and not self.mutation_paths:
            raise EERepealPilotError("an applied repeal receipt requires a non-empty mutation footprint")
        if self.disposition is not EERepealDisposition.APPLIED and self.mutation_paths:
            raise EERepealPilotError("blocked/idempotent/unsupported repeal receipts cannot claim writes")
        object.__setattr__(self, "receipt_id", leaf_hash("ee_repeal_receipt", self.to_canonical_dict(False)))

    def to_canonical_dict(self, include_id: bool = True) -> dict[str, JsonValue]:
        body: dict[str, JsonValue] = {
            "schema": "lawvm.ee_repeal_receipt.internal.v1",
            "operation_id": self.operation_id,
            "attempt_id": self.attempt_id,
            "before_state_root": self.before_state_root,
            "after_state_root": self.after_state_root,
            "before_target_root": self.before_target_root,
            "after_target_root": self.after_target_root,
            "mutation_paths": [_address(item) for item in self.mutation_paths],
            "disposition": self.disposition.value,
            "replay_authorized": False,
            "authorizes_mutation": False,
        }
        if include_id:
            body["receipt_id"] = self.receipt_id
        return body


@dataclass(frozen=True, slots=True)
class EERepealStatePilot:
    statute_id: str
    before: EELegalStateValue
    after: EELegalStateValue
    occurrences: tuple[EECompiledRepealOccurrence, ...]
    bindings: tuple[EERepealTargetBinding, ...]
    receipts: tuple[EERepealReceipt, ...]
    residuals: tuple[EERepealResidual, ...]
    source_evidence_root: str
    crosswalk_root: str
    fanout_id: str
    migration_witnesses: tuple[EEPrestateMigrationWitness, ...] = ()
    operation_root: str = field(init=False)
    execution_subject_root: str = field(init=False)
    pilot_root: str = field(init=False)

    replay_authorized: ClassVar[bool] = False
    authorizes_mutation: ClassVar[bool] = False

    def __post_init__(self) -> None:
        _token(self.statute_id, "statute_id")
        if type(self.before) is not EELegalStateValue or type(self.after) is not EELegalStateValue:
            raise TypeError("before and after must be EELegalStateValue")
        object.__setattr__(self, "occurrences", tuple(self.occurrences))
        object.__setattr__(self, "bindings", tuple(self.bindings))
        object.__setattr__(self, "receipts", tuple(self.receipts))
        object.__setattr__(self, "residuals", tuple(self.residuals))
        object.__setattr__(self, "migration_witnesses", tuple(self.migration_witnesses))
        if any(type(item) is not EECompiledRepealOccurrence for item in self.occurrences):
            raise TypeError("occurrences must contain EECompiledRepealOccurrence values")
        if any(type(item) is not EERepealTargetBinding for item in self.bindings):
            raise TypeError("bindings must contain EERepealTargetBinding values")
        if any(type(item) is not EERepealReceipt for item in self.receipts):
            raise TypeError("receipts must contain EERepealReceipt values")
        if any(type(item) is not EERepealResidual for item in self.residuals):
            raise TypeError("residuals must contain EERepealResidual values")
        if any(type(item) is not EEPrestateMigrationWitness for item in self.migration_witnesses):
            raise TypeError("migration_witnesses must contain EEPrestateMigrationWitness values")
        witness_ids = tuple(item.witness_id for item in self.migration_witnesses)
        if len(set(witness_ids)) != len(witness_ids):
            raise EERepealPilotError("migration witness population is not unique")
        if len(self.occurrences) != len(self.bindings) or len(self.bindings) != len(self.receipts):
            raise EERepealPilotError("operation, binding, and receipt populations must align")
        operation_ids = tuple(item.operation_id for item in self.occurrences)
        if len(set(operation_ids)) != len(operation_ids):
            raise EERepealPilotError("pilot operation occurrence ids are not unique")
        if tuple(item.operation_id for item in self.bindings) != operation_ids:
            raise EERepealPilotError("pilot bindings are not aligned with operation occurrences")
        if tuple(item.operation_id for item in self.receipts) != operation_ids:
            raise EERepealPilotError("pilot receipts are not aligned with operation occurrences")
        _hash(self.source_evidence_root, "source_evidence_root")
        _hash(self.crosswalk_root, "crosswalk_root")
        _hash(self.fanout_id, "fanout_id")
        operation_root = seq_root("ee_compiled_repeal_operation", tuple(item.occurrence_id for item in self.occurrences))
        execution_leaves = tuple(
            leaf_hash(
                "ee_execution_subject_member",
                {
                    "occurrence_id": occurrence.occurrence_id,
                    "binding_id": binding.binding_id,
                    "receipt_id": receipt.receipt_id,
                    "before_state_root": receipt.before_state_root,
                    "after_state_root": receipt.after_state_root,
                    "target": _address(binding.target),
                    "selector_cardinality": binding.cardinality,
                    "policy_id": EE_REPEAL_POLICY_ID,
                    "source_instruction_id": occurrence.source_instruction_id,
                    "wave_id": self.fanout_id,
                    "payload_root": occurrence.payload_root,
                    "attempt_id": receipt.attempt_id,
                },
            )
            for occurrence, binding, receipt in zip(self.occurrences, self.bindings, self.receipts, strict=True)
        )
        execution_root = seq_root("ee_execution_subject", execution_leaves)
        object.__setattr__(self, "operation_root", operation_root)
        object.__setattr__(self, "execution_subject_root", execution_root)
        object.__setattr__(
            self,
            "pilot_root",
            leaf_hash(
                "ee_repeal_state_pilot",
                {
                    "statute_id": self.statute_id,
                    "operation_root": operation_root,
                    "execution_subject_root": execution_root,
                    "source_evidence_root": self.source_evidence_root,
                    "crosswalk_root": self.crosswalk_root,
                    "fanout_id": self.fanout_id,
                    "migration_witnesses": [
                        item.to_canonical_dict() for item in self.migration_witnesses
                    ],
                    "before_legal_state_root": self.before.state_root,
                    "after_legal_state_root": self.after.state_root,
                    "residuals": [item.to_canonical_dict() for item in self.residuals],
                },
            ),
        )

    def to_canonical_dict(self) -> dict[str, JsonValue]:
        return {
            "schema": "lawvm.ee_repeal_state_pilot.internal.v1",
            "statute_id": self.statute_id,
            "before": self.before.to_canonical_dict(),
            "after": self.after.to_canonical_dict(),
            "occurrences": [item.to_canonical_dict() for item in self.occurrences],
            "bindings": [item.to_canonical_dict() for item in self.bindings],
            "receipts": [item.to_canonical_dict() for item in self.receipts],
            "residuals": [item.to_canonical_dict() for item in self.residuals],
            "source_evidence_root": self.source_evidence_root,
            "crosswalk_root": self.crosswalk_root,
            "fanout_id": self.fanout_id,
            "migration_witnesses": [
                item.to_canonical_dict() for item in self.migration_witnesses
            ],
            "operation_root": self.operation_root,
            "execution_subject_root": self.execution_subject_root,
            "pilot_root": self.pilot_root,
            "replay_authorized": False,
            "authorizes_mutation": False,
        }


class EERepealPilotReleaseDisposition(StrEnum):
    SERVING = "serving"
    BLOCKED = "blocked"


@dataclass(frozen=True, slots=True)
class EERepealPilotRelease:
    disposition: EERepealPilotReleaseDisposition
    pilot_root: str
    operation_root: str
    execution_subject_root: str
    source_evidence_root: str
    before_legal_state_root: str
    after_legal_state_root: str
    residual_count: int
    operation_count: int
    checker_id: str = "lawvm.ee_repeal_state_pilot_checker"
    rule_id: str = EE_REPEAL_PILOT_RULE_ID
    original_enactment_claim: bool = False
    cross_snapshot_continuity: bool = False
    public_identity_schema: bool = False
    replay_authorized: ClassVar[bool] = False
    authorizes_mutation: ClassVar[bool] = False

    @property
    def state_release_id(self) -> str:
        return leaf_hash(
            "ee_repeal_state_release",
            {
                "pilot_root": self.pilot_root,
                "before_legal_state_root": self.before_legal_state_root,
                "after_legal_state_root": self.after_legal_state_root,
                "source_evidence_root": self.source_evidence_root,
            },
        )

    @property
    def operation_release_id(self) -> str:
        return leaf_hash(
            "ee_repeal_operation_release",
            {
                "pilot_root": self.pilot_root,
                "operation_root": self.operation_root,
                "execution_subject_root": self.execution_subject_root,
                "operation_count": self.operation_count,
            },
        )

    def __post_init__(self) -> None:
        if type(self.disposition) is not EERepealPilotReleaseDisposition:
            raise TypeError("disposition must be EERepealPilotReleaseDisposition")
        for value, name in (
            (self.pilot_root, "pilot_root"),
            (self.operation_root, "operation_root"),
            (self.execution_subject_root, "execution_subject_root"),
            (self.source_evidence_root, "source_evidence_root"),
            (self.before_legal_state_root, "before_legal_state_root"),
            (self.after_legal_state_root, "after_legal_state_root"),
        ):
            _hash(value, name)
        _token(self.checker_id, "checker_id")
        _token(self.rule_id, "rule_id")
        if type(self.residual_count) is not int or self.residual_count < 0:
            raise EERepealPilotError("residual_count must be non-negative")
        if type(self.operation_count) is not int or self.operation_count < 0:
            raise EERepealPilotError("operation_count must be non-negative")
        if (self.disposition is EERepealPilotReleaseDisposition.SERVING) != (
            self.residual_count == 0
        ):
            raise EERepealPilotError(
                "release disposition must agree with independent checker residual count"
            )
        for value, name, expected in (
            (self.original_enactment_claim, "original_enactment_claim", False),
            (self.cross_snapshot_continuity, "cross_snapshot_continuity", False),
            (self.public_identity_schema, "public_identity_schema", False),
        ):
            if type(value) is not bool or value is not expected:
                raise EERepealPilotError(f"{name} must be fixed bounded-pilot value {expected!r}")

    def to_canonical_dict(self) -> dict[str, JsonValue]:
        return {
            "schema": "lawvm.ee_repeal_state_release.internal.v1",
            "disposition": self.disposition.value,
            "pilot_root": self.pilot_root,
            "operation_root": self.operation_root,
            "execution_subject_root": self.execution_subject_root,
            "source_evidence_root": self.source_evidence_root,
            "before_legal_state_root": self.before_legal_state_root,
            "after_legal_state_root": self.after_legal_state_root,
            "residual_count": self.residual_count,
            "operation_count": self.operation_count,
            "checker_id": self.checker_id,
            "rule_id": self.rule_id,
            "state_release_id": self.state_release_id,
            "operation_release_id": self.operation_release_id,
            "original_enactment_claim": self.original_enactment_claim,
            "cross_snapshot_continuity": self.cross_snapshot_continuity,
            "public_identity_schema": self.public_identity_schema,
            "replay_authorized": False,
            "authorizes_mutation": False,
        }


def _source_binding_root(
    source_nodes: tuple[EESnapshotIdentityRow, ...],
    operation_rows: tuple[EESnapshotOperationRow, ...],
    source_evidence_root: str,
    crosswalk_root: str,
    fanout_id: str,
) -> str:
    return leaf_hash(
        "ee_repeal_source_evidence",
        {
            "source_evidence_root": source_evidence_root,
            "crosswalk_root": crosswalk_root,
            "fanout_id": fanout_id,
            "source_node_ids": sorted(row.source_node_id for row in source_nodes),
            "operation_rows": [row.to_canonical_dict() for row in operation_rows],
        },
    )


def _attempt_id(operation: LegalOperation, before: EELegalStateValue) -> str:
    return leaf_hash(
        "ee_repeal_attempt",
        {
            "operation_id": operation.op_id,
            "sequence": operation.sequence,
            "target": _address(operation.target),
            "before_state_root": before.state_root,
        },
    )


def _target_root(node: IRNode | None, address: LegalAddress) -> str:
    return leaf_hash(
        "ee_repeal_target_state",
        {
            "target": _address(address),
            "node": None if node is None else node.to_jsonable_dict(),
        },
    )


def _make_occurrence(
    operation: LegalOperation,
    row: EESnapshotOperationRow | None,
) -> EECompiledRepealOccurrence:
    source_instruction_id = row.source_instruction_id if row is not None else f"missing:{operation.op_id}"
    source = operation.source
    return EECompiledRepealOccurrence(
        operation_id=operation.op_id,
        sequence=operation.sequence,
        source_instruction_id=source_instruction_id,
        action=operation.action,
        target=operation.target,
        applicability=operation.applicability,
        effective="" if source is None else source.effective,
        branch_id="" if source is None else source.branch_id,
        payload_root=_payload_root(operation),
    )


def _binding(
    operation: LegalOperation,
    row: EESnapshotOperationRow | None,
    candidates: tuple[LegalAddress, ...],
    node: IRNode | None,
    identity_by_address: dict[LegalAddress, EESnapshotIdentityRow],
    disposition: EERepealDisposition,
    residual_code: EERepealResidualCode | None,
    residual_detail: str,
) -> EERepealTargetBinding:
    witness, occupancy = _node_witness(node)
    selected = candidates[0] if len(candidates) == 1 else None
    identity = identity_by_address.get(selected) if selected is not None else None
    if identity is None:
        entity_id = incarnation_id = assignment_id = None
    else:
        entity_id = identity.entity_id
        incarnation_id = identity.incarnation.incarnation_id
        assignment_id = identity.assignment.assignment_id
    after_occupancy = OccupancyClass.TOMBSTONE if disposition in {
        EERepealDisposition.APPLIED,
        EERepealDisposition.IDEMPOTENT,
    } else occupancy
    before_lineage = (
        EELineageStatus.ACTIVE
        if occupancy is OccupancyClass.SUBSTANTIVE
        else EELineageStatus.TOMBSTONED
        if occupancy is OccupancyClass.TOMBSTONE
        else EELineageStatus.UNRESOLVED
    )
    after_lineage = (
        EELineageStatus.TOMBSTONED
        if after_occupancy is OccupancyClass.TOMBSTONE
        else EELineageStatus.UNRESOLVED
    )
    return EERepealTargetBinding(
        operation_id=operation.op_id,
        target=operation.target,
        candidates=candidates,
        cardinality=len(candidates),
        selected=selected,
        entity_id=entity_id,
        incarnation_id=incarnation_id,
        assignment_id=assignment_id,
        presence_witness=witness,
        occupancy_before=occupancy,
        occupancy_after=after_occupancy,
        lineage_before=before_lineage,
        lineage_after=after_lineage,
        disposition=disposition,
        residual_code=residual_code,
        residual_detail=residual_detail,
    )


def _validate_populations(
    source_nodes: tuple[EESnapshotIdentityRow, ...],
    operation_rows: tuple[EESnapshotOperationRow, ...],
    compiled_ops: tuple[LegalOperation, ...],
    migration_witnesses: tuple[EEPrestateMigrationWitness, ...],
) -> tuple[EERepealResidual, ...]:
    residuals: list[EERepealResidual] = []
    if type(source_nodes) is not tuple or any(type(row) is not EESnapshotIdentityRow for row in source_nodes):
        residuals.append(EERepealResidual(EERepealResidualCode.INPUT_POPULATION_INVALID, "source_nodes", "snapshot identity node population is not an exact tuple of EESnapshotIdentityRow values"))
    if type(operation_rows) is not tuple or any(type(row) is not EESnapshotOperationRow for row in operation_rows):
        residuals.append(EERepealResidual(EERepealResidualCode.INPUT_POPULATION_INVALID, "operation_rows", "operation identity population is not an exact tuple of EESnapshotOperationRow values"))
    if type(compiled_ops) is not tuple or any(type(op) is not LegalOperation for op in compiled_ops):
        residuals.append(EERepealResidual(EERepealResidualCode.INPUT_POPULATION_INVALID, "compiled_ops", "compiled operation population is not an exact tuple of LegalOperation values"))
    if type(migration_witnesses) is not tuple or any(
        type(witness) is not EEPrestateMigrationWitness for witness in migration_witnesses
    ):
        residuals.append(
            EERepealResidual(
                EERepealResidualCode.INPUT_POPULATION_INVALID,
                "migration_witnesses",
                "migration witness population is not an exact tuple of EEPrestateMigrationWitness values",
            )
        )
    if len({row.assignment.address for row in source_nodes}) != len(source_nodes):
        residuals.append(EERepealResidual(EERepealResidualCode.INPUT_POPULATION_INVALID, "source_nodes", "identity rows contain duplicate address assignments"))
    if len({row.operation_id for row in operation_rows}) != len(operation_rows):
        residuals.append(EERepealResidual(EERepealResidualCode.INPUT_POPULATION_INVALID, "operation_rows", "operation rows contain duplicate operation ids"))
    if len({op.op_id for op in compiled_ops}) != len(compiled_ops):
        residuals.append(EERepealResidual(EERepealResidualCode.INPUT_POPULATION_INVALID, "compiled_ops", "compiled operations contain duplicate operation ids"))
    return tuple(residuals)


def build_ee_repeal_state_pilot(
    *,
    base_statute: IRStatute,
    compiled_ops: tuple[LegalOperation, ...],
    source_nodes: tuple[EESnapshotIdentityRow, ...],
    operation_rows: tuple[EESnapshotOperationRow, ...],
    source_evidence_root: str,
    crosswalk_root: str,
    fanout_id: str,
    migration_witnesses: tuple[EEPrestateMigrationWitness, ...] = (),
) -> EERepealStatePilot:
    """Fold one typed structural-repeal population over one EE snapshot."""

    if type(base_statute) is not IRStatute:
        raise TypeError("base_statute must be exactly IRStatute")
    _hash(source_evidence_root, "source_evidence_root")
    _hash(crosswalk_root, "crosswalk_root")
    _hash(fanout_id, "fanout_id")
    population_residuals = _validate_populations(
        source_nodes, operation_rows, compiled_ops, migration_witnesses
    )
    before = EELegalStateValue.from_statute(base_statute)
    if population_residuals:
        empty_occurrences: tuple[EECompiledRepealOccurrence, ...] = ()
        empty_bindings: tuple[EERepealTargetBinding, ...] = ()
        empty_receipts: tuple[EERepealReceipt, ...] = ()
        return EERepealStatePilot(
            statute_id=base_statute.statute_id,
            before=before,
            after=before,
            occurrences=empty_occurrences,
            bindings=empty_bindings,
            receipts=empty_receipts,
            residuals=population_residuals,
            source_evidence_root=source_evidence_root,
            crosswalk_root=crosswalk_root,
            fanout_id=fanout_id,
            migration_witnesses=migration_witnesses,
        )

    operation_map = {row.operation_id: row for row in operation_rows}
    identity_by_address = {row.assignment.address: row for row in source_nodes}
    current = before
    occurrences: list[EECompiledRepealOccurrence] = []
    bindings: list[EERepealTargetBinding] = []
    receipts: list[EERepealReceipt] = []
    residuals: list[EERepealResidual] = []
    for witness in migration_witnesses:
        identity = identity_by_address.get(witness.event.to_address)
        if identity is None:
            residuals.append(
                EERepealResidual(
                    EERepealResidualCode.MIGRATION_WITNESS_UNBOUND,
                    witness.event.event_id,
                    "migration destination has no exact snapshot identity/address assignment",
                )
            )
        elif (
            identity.entity_id != witness.entity_id
            or identity.incarnation.incarnation_id != witness.incarnation_id
        ):
            residuals.append(
                EERepealResidual(
                    EERepealResidualCode.MIGRATION_WITNESS_UNBOUND,
                    witness.event.event_id,
                    "migration destination closes over a different entity or incarnation",
                )
            )
    ordered_ops = tuple(sorted(compiled_ops, key=lambda item: (item.sequence, item.op_id)))

    for operation in ordered_ops:
        operation_before = current
        row = operation_map.get(operation.op_id)
        occurrence = _make_occurrence(operation, row)
        occurrences.append(occurrence)
        candidates = _candidate_addresses(current.body, operation.target)
        selected_node = resolve_address(current.body, candidates[0]) if len(candidates) == 1 else None
        candidate_witness_node = resolve_address(current.body, candidates[0]) if candidates else None
        residual_code: EERepealResidualCode | None = None
        residual_detail = ""
        disposition = EERepealDisposition.APPLIED
        if row is None:
            disposition = EERepealDisposition.BLOCKED
            residual_code = EERepealResidualCode.OPERATION_ROW_MISSING
            residual_detail = "typed operation has no snapshot operation row; no identity fallback was attempted"
        elif row.target != operation.target or row.sequence != operation.sequence or row.action != operation.action.value:
            disposition = EERepealDisposition.BLOCKED
            residual_code = EERepealResidualCode.OPERATION_ROW_MISMATCH
            residual_detail = "snapshot operation row does not close over typed operation action, target, or sequence"
        elif operation.action is not StructuralAction.REPEAL:
            disposition = EERepealDisposition.UNSUPPORTED
            residual_code = EERepealResidualCode.ACTION_OUT_OF_SCOPE
            residual_detail = "bounded pilot consumes only typed StructuralAction.REPEAL operations"
        elif len(candidates) == 0:
            disposition = EERepealDisposition.BLOCKED
            residual_code = EERepealResidualCode.TARGET_ABSENT
            residual_detail = "exact target is absent from the immutable prestate; repeal cannot invent a node"
        elif len(candidates) != 1:
            disposition = EERepealDisposition.AMBIGUOUS
            residual_code = EERepealResidualCode.TARGET_AMBIGUOUS
            residual_detail = "exact target resolves to multiple duplicate-label candidates; an ordinal is required"
        elif row.identity_status is not EESnapshotIdentityStatus.BOUND:
            disposition = EERepealDisposition.BLOCKED
            residual_code = EERepealResidualCode.TARGET_IDENTITY_UNRESOLVED
            residual_detail = row.residual_detail
        elif candidates[0] not in identity_by_address:
            disposition = EERepealDisposition.BLOCKED
            residual_code = EERepealResidualCode.TARGET_IDENTITY_MISSING
            residual_detail = "selected target has no exact snapshot identity/address assignment"
        else:
            identity = identity_by_address[candidates[0]]
            if (
                row.entity_id != identity.entity_id
                or row.incarnation_id != identity.incarnation.incarnation_id
                or row.assignment_id != identity.assignment.assignment_id
            ):
                disposition = EERepealDisposition.BLOCKED
                residual_code = EERepealResidualCode.IDENTITY_CROSSWALK_MISMATCH
                residual_detail = "operation row identity ids do not close over the selected snapshot identity row"
            else:
                _witness, occupancy = _node_witness(selected_node)
                try:
                    result_occupancy = validate_transition(OccupancyAction.REPEAL, occupancy)
                except InvalidOccupancyTransition:
                    disposition = EERepealDisposition.BLOCKED
                    residual_code = EERepealResidualCode.OCCUPANCY_TRANSITION_BLOCKED
                    residual_detail = f"typed repeal cannot transition {occupancy.value} occupancy to a tombstone"
                else:
                    if occupancy is OccupancyClass.TOMBSTONE:
                        disposition = EERepealDisposition.IDEMPOTENT
                    elif result_occupancy is OccupancyClass.TOMBSTONE and selected_node is not None:
                        next_body = replace_at_address_required(current.body, candidates[0], _tombstone(selected_node))
                        current = EELegalStateValue.from_body(current, next_body)
                    else:
                        disposition = EERepealDisposition.BLOCKED
                        residual_code = EERepealResidualCode.OCCUPANCY_TRANSITION_BLOCKED
                        residual_detail = "typed occupancy policy did not produce the required tombstone result"

        binding = _binding(
            operation,
            row,
            candidates,
            candidate_witness_node,
            identity_by_address,
            disposition,
            residual_code,
            residual_detail,
        )
        bindings.append(binding)
        if residual_code is not None:
            residuals.append(EERepealResidual(residual_code, str(operation.target), residual_detail, operation.op_id))
        after_target_node = resolve_address(current.body, candidates[0]) if len(candidates) == 1 else None
        mutation_paths = (
            _subtree_addresses(selected_node, candidates[0])
            if disposition is EERepealDisposition.APPLIED and selected_node is not None
            else ()
        )
        receipts.append(
            EERepealReceipt(
                operation_id=operation.op_id,
                attempt_id=_attempt_id(operation, operation_before),
                before_state_root=operation_before.state_root,
                after_state_root=current.state_root,
                before_target_root=_target_root(selected_node, candidates[0] if len(candidates) == 1 else operation.target),
                after_target_root=_target_root(after_target_node, candidates[0] if len(candidates) == 1 else operation.target),
                mutation_paths=mutation_paths,
                disposition=disposition,
            )
        )

    return EERepealStatePilot(
        statute_id=base_statute.statute_id,
        before=before,
        after=current,
        occurrences=tuple(occurrences),
        bindings=tuple(bindings),
        receipts=tuple(receipts),
        residuals=tuple(residuals),
        source_evidence_root=source_evidence_root,
        crosswalk_root=crosswalk_root,
        fanout_id=fanout_id,
        migration_witnesses=migration_witnesses,
    )


def build_ee_repeal_state_pilot_from_account(
    *,
    account: EESnapshotIdentityAccount,
    base_statute: IRStatute,
    compiled_ops: tuple[LegalOperation, ...],
    account_compiled_ops: tuple[LegalOperation, ...] | None = None,
    migration_witnesses: tuple[EEPrestateMigrationWitness, ...] = (),
) -> EERepealStatePilot:
    """Production adapter from the checked X9 identity account.

    ``compiled_ops`` is the explicitly selected X10 family population.  When
    it is a strict subset of the source act's operations, callers must also
    pass the complete ``account_compiled_ops`` population so X9 remains
    independently checked and no non-selected operation is silently dropped.
    """

    if type(account) is not EESnapshotIdentityAccount:
        raise TypeError("account must be exactly EESnapshotIdentityAccount")
    source_nodes, operation_rows, source_evidence_root, crosswalk_root, fanout_id = (
        _checked_account_pilot_inputs(
            account=account,
            base_statute=base_statute,
            selected_ops=compiled_ops,
            account_compiled_ops=account_compiled_ops,
        )
    )
    return build_ee_repeal_state_pilot(
        base_statute=base_statute,
        compiled_ops=compiled_ops,
        source_nodes=source_nodes,
        operation_rows=operation_rows,
        source_evidence_root=source_evidence_root,
        crosswalk_root=crosswalk_root,
        fanout_id=fanout_id,
        migration_witnesses=migration_witnesses,
    )


def _checked_account_pilot_inputs(
    *,
    account: EESnapshotIdentityAccount,
    base_statute: IRStatute,
    selected_ops: tuple[LegalOperation, ...],
    account_compiled_ops: tuple[LegalOperation, ...] | None,
) -> tuple[tuple[EESnapshotIdentityRow, ...], tuple[EESnapshotOperationRow, ...], str, str, str]:
    if type(account) is not EESnapshotIdentityAccount:
        raise TypeError("account must be exactly EESnapshotIdentityAccount")
    if type(selected_ops) is not tuple or any(type(op) is not LegalOperation for op in selected_ops):
        raise TypeError("selected_ops must be an exact tuple of LegalOperation values")
    full_ops = selected_ops if account_compiled_ops is None else account_compiled_ops
    if type(full_ops) is not tuple or any(type(op) is not LegalOperation for op in full_ops):
        raise TypeError("account_compiled_ops must be an exact tuple of LegalOperation values")
    identity_residuals = check_ee_snapshot_identity_account(account, base_statute, full_ops)
    if identity_residuals:
        raise EERepealPilotError(
            "X9 identity account is not independently serving: "
            + "; ".join(item.code for item in identity_residuals[:3])
        )
    if account.source_release.disposition is not EESourceReleaseDisposition.SERVING:
        raise EERepealPilotError(
            "X9 source release is blocked; structural repeal state cannot proceed"
        )
    row_by_id = {row.operation_id: row for row in account.operation_rows}
    selected_ids = tuple(op.op_id for op in selected_ops)
    if len(set(selected_ids)) != len(selected_ids):
        raise EERepealPilotError("selected operation population contains duplicate operation ids")
    missing_ids = tuple(op_id for op_id in selected_ids if op_id not in row_by_id)
    if missing_ids:
        raise EERepealPilotError(
            "selected operation population is not present in the checked X9 account: "
            + ", ".join(missing_ids[:3])
        )
    operation_rows = tuple(
        sorted((row_by_id[op_id] for op_id in selected_ids), key=lambda row: (row.sequence, row.operation_id))
    )
    source_evidence_root = _source_binding_root(
        account.source_nodes,
        operation_rows,
        account.source_account.account_head.source_account_root,
        account.identity_crosswalk.crosswalk_root,
        account.instruction_fanout.fanout_id,
    )
    return (
        account.source_nodes,
        operation_rows,
        source_evidence_root,
        account.identity_crosswalk.crosswalk_root,
        account.instruction_fanout.fanout_id,
    )


def check_ee_repeal_state_pilot_from_account(
    pilot: EERepealStatePilot,
    *,
    account: EESnapshotIdentityAccount,
    base_statute: IRStatute,
    compiled_ops: tuple[LegalOperation, ...],
    account_compiled_ops: tuple[LegalOperation, ...] | None = None,
    migration_witnesses: tuple[EEPrestateMigrationWitness, ...] = (),
) -> tuple[EERepealResidual, ...]:
    source_nodes, operation_rows, source_root, crosswalk_root, fanout_id = _checked_account_pilot_inputs(
        account=account,
        base_statute=base_statute,
        selected_ops=compiled_ops,
        account_compiled_ops=account_compiled_ops,
    )
    return check_ee_repeal_state_pilot(
        pilot,
        base_statute=base_statute,
        compiled_ops=compiled_ops,
        source_nodes=source_nodes,
        operation_rows=operation_rows,
        source_evidence_root=source_root,
        crosswalk_root=crosswalk_root,
        fanout_id=fanout_id,
        migration_witnesses=migration_witnesses,
    )


def check_ee_repeal_state_pilot(
    pilot: EERepealStatePilot,
    *,
    base_statute: IRStatute,
    compiled_ops: tuple[LegalOperation, ...],
    source_nodes: tuple[EESnapshotIdentityRow, ...],
    operation_rows: tuple[EESnapshotOperationRow, ...],
    source_evidence_root: str,
    crosswalk_root: str,
    fanout_id: str,
    migration_witnesses: tuple[EEPrestateMigrationWitness, ...] = (),
) -> tuple[EERepealResidual, ...]:
    """Recompute the bounded fold and every committed root independently."""

    if type(pilot) is not EERepealStatePilot:
        raise TypeError("pilot must be exactly EERepealStatePilot")
    expected = build_ee_repeal_state_pilot(
        base_statute=base_statute,
        compiled_ops=compiled_ops,
        source_nodes=source_nodes,
        operation_rows=operation_rows,
        source_evidence_root=source_evidence_root,
        crosswalk_root=crosswalk_root,
        fanout_id=fanout_id,
        migration_witnesses=migration_witnesses,
    )
    residuals: list[EERepealResidual] = []
    if pilot.statute_id != base_statute.statute_id:
        residuals.append(EERepealResidual(EERepealResidualCode.STATE_ROOT_MISMATCH, "statute_id", "pilot statute id differs from the checked base"))
    if pilot.before.state_root != expected.before.state_root or pilot.before.structural_root != expected.before.structural_root:
        residuals.append(EERepealResidual(EERepealResidualCode.STATE_ROOT_MISMATCH, "before", "sealed before legal-state value does not rederive from the base snapshot"))
    if pilot.after.state_root != expected.after.state_root or pilot.after.structural_root != expected.after.structural_root:
        residuals.append(EERepealResidual(EERepealResidualCode.STATE_ROOT_MISMATCH, "after", "sealed after legal-state value does not rederive from the typed fold"))
    if pilot.occurrences != expected.occurrences or pilot.operation_root != expected.operation_root:
        residuals.append(EERepealResidual(EERepealResidualCode.OPERATION_ROOT_MISMATCH, "operation_root", "compiled operation occurrences or their ordered root differ from typed inputs"))
    if pilot.bindings != expected.bindings:
        residuals.append(EERepealResidual(EERepealResidualCode.EXECUTION_ROOT_MISMATCH, "target_binding", "target candidate/cardinality/identity/occupancy account differs from typed inputs"))
    if pilot.receipts != expected.receipts:
        residuals.append(EERepealResidual(EERepealResidualCode.RECEIPT_CHAIN_MISMATCH, "receipts", "receipt attempt or before/after mutation chain differs from typed fold"))
    if pilot.residuals != expected.residuals:
        residuals.append(EERepealResidual(EERepealResidualCode.RELEASE_ROOT_MISMATCH, "residuals", "pilot residual ledger is not total over typed operation inputs"))
    if pilot.migration_witnesses != expected.migration_witnesses:
        residuals.append(EERepealResidual(EERepealResidualCode.RELEASE_ROOT_MISMATCH, "migration_witnesses", "pilot migration witness population differs from the checked typed input"))
    if pilot.execution_subject_root != expected.execution_subject_root:
        residuals.append(EERepealResidual(EERepealResidualCode.EXECUTION_ROOT_MISMATCH, "execution_subject_root", "execution-subject binding root does not rederive"))
    for field_name, actual, expected_value in (
        ("source_evidence_root", pilot.source_evidence_root, source_evidence_root),
        ("crosswalk_root", pilot.crosswalk_root, crosswalk_root),
        ("fanout_id", pilot.fanout_id, fanout_id),
    ):
        if actual != expected_value:
            residuals.append(EERepealResidual(EERepealResidualCode.RELEASE_ROOT_MISMATCH, field_name, "pilot source/crosswalk/fan-out binding differs from the checked input"))
    for index, receipt in enumerate(pilot.receipts):
        expected_before = pilot.before.state_root if index == 0 else pilot.receipts[index - 1].after_state_root
        if receipt.before_state_root != expected_before:
            residuals.append(EERepealResidual(EERepealResidualCode.RECEIPT_CHAIN_MISMATCH, receipt.operation_id, "receipt before-state root does not equal the prior state head", receipt.operation_id))
    return tuple(residuals)


def review_ee_repeal_state_pilot(
    pilot: EERepealStatePilot,
    *,
    base_statute: IRStatute,
    compiled_ops: tuple[LegalOperation, ...],
    source_nodes: tuple[EESnapshotIdentityRow, ...],
    operation_rows: tuple[EESnapshotOperationRow, ...],
    source_evidence_root: str,
    crosswalk_root: str,
    fanout_id: str,
    migration_witnesses: tuple[EEPrestateMigrationWitness, ...] = (),
) -> EERepealPilotRelease:
    checker_residuals = check_ee_repeal_state_pilot(
        pilot,
        base_statute=base_statute,
        compiled_ops=compiled_ops,
        source_nodes=source_nodes,
        operation_rows=operation_rows,
        source_evidence_root=source_evidence_root,
        crosswalk_root=crosswalk_root,
        fanout_id=fanout_id,
        migration_witnesses=migration_witnesses,
    )
    # A checker can be clean while the typed fold has honestly recorded a
    # source/target residual (for example an absent or duplicate target).  The
    # release must retain that residual population and remain blocked; no
    # positive release is inferred merely because the account is internally
    # self-consistent.
    residuals = (*checker_residuals, *pilot.residuals)
    return EERepealPilotRelease(
        disposition=(EERepealPilotReleaseDisposition.SERVING if not residuals else EERepealPilotReleaseDisposition.BLOCKED),
        pilot_root=pilot.pilot_root,
        operation_root=pilot.operation_root,
        execution_subject_root=pilot.execution_subject_root,
        source_evidence_root=pilot.source_evidence_root,
        before_legal_state_root=pilot.before.state_root,
        after_legal_state_root=pilot.after.state_root,
        residual_count=len(residuals),
        operation_count=len(pilot.occurrences),
    )


def review_ee_repeal_state_pilot_from_account(
    pilot: EERepealStatePilot,
    *,
    account: EESnapshotIdentityAccount,
    base_statute: IRStatute,
    compiled_ops: tuple[LegalOperation, ...],
    account_compiled_ops: tuple[LegalOperation, ...] | None = None,
    migration_witnesses: tuple[EEPrestateMigrationWitness, ...] = (),
) -> EERepealPilotRelease:
    source_nodes, operation_rows, source_root, crosswalk_root, fanout_id = _checked_account_pilot_inputs(
        account=account,
        base_statute=base_statute,
        selected_ops=compiled_ops,
        account_compiled_ops=account_compiled_ops,
    )
    return review_ee_repeal_state_pilot(
        pilot,
        base_statute=base_statute,
        compiled_ops=compiled_ops,
        source_nodes=source_nodes,
        operation_rows=operation_rows,
        source_evidence_root=source_root,
        crosswalk_root=crosswalk_root,
        fanout_id=fanout_id,
        migration_witnesses=migration_witnesses,
    )


def verify_ee_repeal_state_pilot(
    pilot: EERepealStatePilot,
    *,
    base_statute: IRStatute,
    compiled_ops: tuple[LegalOperation, ...],
    source_nodes: tuple[EESnapshotIdentityRow, ...],
    operation_rows: tuple[EESnapshotOperationRow, ...],
    source_evidence_root: str,
    crosswalk_root: str,
    fanout_id: str,
    migration_witnesses: tuple[EEPrestateMigrationWitness, ...] = (),
) -> None:
    residuals = check_ee_repeal_state_pilot(
        pilot,
        base_statute=base_statute,
        compiled_ops=compiled_ops,
        source_nodes=source_nodes,
        operation_rows=operation_rows,
        source_evidence_root=source_evidence_root,
        crosswalk_root=crosswalk_root,
        fanout_id=fanout_id,
        migration_witnesses=migration_witnesses,
    )
    if residuals:
        raise EERepealPilotError("EE structural-repeal pilot checker failed: " + "; ".join(item.code.value for item in residuals))


__all__ = [
    "EE_REPEAL_PILOT_RULE_ID",
    "EE_REPEAL_POLICY_ID",
    "EECompiledRepealOccurrence",
    "EELegalStateValue",
    "EELineageStatus",
    "EERepealDisposition",
    "EERepealPilotError",
    "EERepealPilotRelease",
    "EERepealPilotReleaseDisposition",
    "EERepealReceipt",
    "EERepealResidual",
    "EERepealResidualCode",
    "EERepealStatePilot",
    "EERepealTargetBinding",
    "EEPrestateMigrationWitness",
    "EEPresenceWitness",
    "build_ee_repeal_state_pilot",
    "build_ee_repeal_state_pilot_from_account",
    "check_ee_repeal_state_pilot",
    "check_ee_repeal_state_pilot_from_account",
    "review_ee_repeal_state_pilot",
    "review_ee_repeal_state_pilot_from_account",
    "verify_ee_repeal_state_pilot",
]
