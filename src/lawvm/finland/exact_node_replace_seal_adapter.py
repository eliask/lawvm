"""Project FI sealed exact whole-section REPLACE facts into the core checker.

Production sealing requires ``check_exact_node_replace_transition`` acceptance
before an applied outcome is retained. This adapter owns the Finland to Core
translation and checks the outer structural frame of the selected subtree.

The closed REPLACE payload root must be the **source-owned** attrs-inclusive
compiled payload value assembled before mutation — never the produced
after-state subject root.  The checker then independently proves the after-
state subject equals that upstream payload commitment.

Acceptance never grants mutation, replay, portable permit, or serving
authority.  The core checker package must not import this module (or any
executor / tree_ops mutation path).
"""

from dataclasses import dataclass, field
from enum import Enum
from typing import ClassVar, Final

from lawvm.core.exact_node_replace_check import (
    CHECKER_ID,
    PROTOCOL_ID,
    AddressPath,
    Checked,
    ClosedReplaceOperation,
    ExactNodeReplaceCheckResult,
    ExactNodeReplaceTransition,
    ExactStateSnapshot,
    IdentityAddressEffect,
    IdentityAddressEffects,
    MutationFootprint,
    ReplaceTransitionReceipt,
    check_exact_node_replace_idempotent_no_write,
    check_exact_node_replace_transition,
)
from lawvm.core.ir import IRNode
from lawvm.core.ir_helpers import structural_subtree_hash
from lawvm.core.mutation_boundary import diff_ir_paths_identity_pruned
from lawvm.core.observed_write_audit import ObservedWriteAudit
from lawvm.core.tree_ops import resolve
from lawvm.core.write_receipt import WriteReceipt, receipt_address_string
from lawvm.finland.exact_prestate_binding import (
    FINLAND_EXACT_PRESTATE_TRANSPARENT_WRAPPER_KINDS,
    FinlandPlannedExactSectionReplaceSubject,
    FinlandSnapshotLocalCoordinateStep,
)
from lawvm.substrate.roots import leaf_hash

_OPERATION_DOMAIN: Final[str] = "lawvm.exact_node_replace_check.operation.v1"
_RECEIPT_DOMAIN: Final[str] = "lawvm.exact_node_replace_check.receipt.v1"
# Must stay byte-identical to ``fi.amendment_member_payload_value.v1`` in
# ``amendment_member_effect`` / ``amendment_member_effect_check``.
_PAYLOAD_VALUE_DOMAIN: Final[str] = "fi.amendment_member_payload_value.v1"
_PROJECTED_TRANSITION_DOMAIN: Final[str] = (
    "fi.exact_node_replace_projected_transition.v1"
)
_RECEIPT_BODY_DOMAIN: Final[str] = "fi.exact_node_replace_receipt_body.v1"
_AUDIT_BODY_DOMAIN: Final[str] = "fi.exact_node_replace_audit_body.v1"
_CHECKED_POSTCONDITION_DOMAIN: Final[str] = (
    "fi.exact_node_replace_checked_postcondition.v1"
)


class FinlandExactNodeReplacePostconditionKind(Enum):
    """Closed positive relations checked by the shared exact-node checker."""

    APPLIED = "applied"
    BENIGN_NO_WRITE = "benign_no_write"


@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class FinlandCheckedExactNodeReplacePostcondition:
    """Non-authorizing checked postcondition bound to exact supplied bodies."""

    kind: FinlandExactNodeReplacePostconditionKind
    subject_root: str
    payload_snapshot_root: str
    payload_value_root: str
    projected_transition_root: str
    receipt_body_root: str
    audit_body_root: str
    core_checker_id: str
    core_protocol_id: str
    postcondition_root: str = field(init=False)

    replay_authorized: ClassVar[bool] = False
    authorizes_mutation: ClassVar[bool] = False
    grants_execution_permit: ClassVar[bool] = False

    def __post_init__(self) -> None:
        if type(self.kind) is not FinlandExactNodeReplacePostconditionKind:
            raise TypeError("exact-node postcondition kind must be exactly typed")
        for name, value in (
            ("subject_root", self.subject_root),
            ("payload_snapshot_root", self.payload_snapshot_root),
            ("payload_value_root", self.payload_value_root),
            ("projected_transition_root", self.projected_transition_root),
            ("receipt_body_root", self.receipt_body_root),
            ("audit_body_root", self.audit_body_root),
        ):
            _as_sha256_digest(value, field_name=name)
        if self.core_checker_id != CHECKER_ID:
            raise ValueError("exact-node postcondition checker id is not canonical")
        if self.core_protocol_id != PROTOCOL_ID:
            raise ValueError("exact-node postcondition protocol id is not canonical")
        if (
            self.replay_authorized
            or self.authorizes_mutation
            or self.grants_execution_permit
        ):
            raise ValueError("exact-node postcondition must remain nonauthorizing")
        object.__setattr__(
            self,
            "postcondition_root",
            leaf_hash(
                _CHECKED_POSTCONDITION_DOMAIN,
                {
                    "kind": self.kind.value,
                    "subject_root": self.subject_root,
                    "payload_snapshot_root": self.payload_snapshot_root,
                    "payload_value_root": self.payload_value_root,
                    "projected_transition_root": self.projected_transition_root,
                    "receipt_body_root": self.receipt_body_root,
                    "audit_body_root": self.audit_body_root,
                    "core_checker_id": self.core_checker_id,
                    "core_protocol_id": self.core_protocol_id,
                },
            ),
        )


def attrs_inclusive_payload_value_root(payload: IRNode) -> str:
    """Attrs-inclusive IR payload commitment (FI member-effect recipe)."""

    if type(payload) is not IRNode:
        raise TypeError("payload value must be exactly IRNode")
    return leaf_hash(
        _PAYLOAD_VALUE_DOMAIN,
        {
            "attrs": "included_complete",
            "child_order": "document_order",
            "canonical_json_profile": "lawvm.canonical_json.v1",
            "tree": payload.to_jsonable_dict(),
        },
    )


def check_finland_exact_replace_structural_frame(
    *,
    before_tree: IRNode,
    after_tree: IRNode,
    subject_path: AddressPath,
    subject_coordinate: tuple[FinlandSnapshotLocalCoordinateStep, ...],
) -> None:
    """Check own ancestor fields, outer slot, and the complete complement.

    Coordinates are local traversal evidence, never identity. Descendants of
    the selected node are payload-owned; this relation establishes no legal
    topology or provision continuity. Aggregate ancestor hashes may change.
    """

    if not subject_path or len(subject_coordinate) != len(subject_path):
        raise ValueError("structural frame requires an exact selected path")
    before_parent = before_tree
    after_parent = after_tree
    for (kind, label), coordinate in zip(
        subject_path,
        subject_coordinate,
        strict=True,
    ):
        if (
            type(coordinate) is not FinlandSnapshotLocalCoordinateStep
            or coordinate.kind != kind
            or (coordinate.label.value or "") != label
        ):
            raise ValueError("structural frame coordinate does not join native path")
        if (
            before_parent.kind != after_parent.kind
            or before_parent.label != after_parent.label
            or before_parent.text != after_parent.text
            or before_parent.attrs != after_parent.attrs
        ):
            raise ValueError("structural frame changed an ancestor's own fields")
        if len(before_parent.children) != len(after_parent.children):
            raise ValueError("structural frame changed the outer child population")
        matching_slots = tuple(
            index
            for index, node in enumerate(before_parent.children)
            if node.kind.value == kind and (node.label or "") == label
        )
        if coordinate.sibling_ordinal > len(matching_slots):
            raise ValueError("structural frame coordinate selects no existing slot")
        selected_slot = matching_slots[coordinate.sibling_ordinal - 1]
        for index, (before_child, after_child) in enumerate(
            zip(before_parent.children, after_parent.children, strict=True)
        ):
            if index == selected_slot:
                if before_child.kind != after_child.kind or before_child.label != after_child.label:
                    raise ValueError("structural frame moved or relabeled the target slot")
            elif before_child.to_jsonable_dict() != after_child.to_jsonable_dict():
                raise ValueError("structural frame changed an unrelated subtree")
        before_parent = before_parent.children[selected_slot]
        after_parent = after_parent.children[selected_slot]


def _path_json(path: AddressPath) -> list[list[str]]:
    return [[kind, label] for kind, label in path]


def _require_address_path(path: object, *, field_name: str) -> AddressPath:
    if type(path) is not tuple or not path:
        raise ValueError(f"{field_name} must be a non-empty address path")
    steps: list[tuple[str, str]] = []
    for index, step in enumerate(path):
        if type(step) is not tuple or len(step) != 2:
            raise TypeError(f"{field_name}[{index}] must be an exact (kind, label) pair")
        kind_value = step[0]
        label_value = step[1]
        if type(kind_value) is not str or type(label_value) is not str:
            raise TypeError(f"{field_name}[{index}] must be an exact (kind, label) pair")
        if (
            not kind_value
            or kind_value != kind_value.strip()
            or label_value != label_value.strip()
        ):
            raise ValueError(f"{field_name}[{index}] must be canonical kind/label text")
        steps.append((kind_value, label_value))
    return tuple(steps)


def _as_sha256_digest(structural_hex: str, *, field_name: str) -> str:
    if type(structural_hex) is not str or not structural_hex:
        raise ValueError(f"{field_name} missing structural digest")
    if (
        structural_hex.startswith("sha256:")
        and len(structural_hex) == 71
        and all(character in "0123456789abcdef" for character in structural_hex[7:])
    ):
        return structural_hex
    if len(structural_hex) == 64 and all(
        character in "0123456789abcdef" for character in structural_hex
    ):
        return f"sha256:{structural_hex}"
    raise ValueError(f"{field_name} is not a structural sha256 digest")


def _require_intrinsic_identity_token(node: IRNode, *, field_name: str) -> str:
    """Require an intrinsic eId; never fall back to kind:label locator identity."""

    eid = node.attrs.get("eId")
    if type(eid) is str and eid.strip():
        return eid.strip()
    raise ValueError(
        f"{field_name}: exact REPLACE subject lacks intrinsic eId "
        "(identity not_computed; kind:label locator is not identity)"
    )


def _receipt_changed_paths(
    receipt: WriteReceipt,
    *,
    require_nonempty: bool = True,
) -> tuple[AddressPath, ...]:
    """Derive changed paths from the complete retained WriteReceipt footprint.

    Projects ``declared_footprint`` — the union of every category the receipt
    declares as touched, including consumed, renumbered, and placeholder
    paths — so no claimed mutation can hide from the detached checker behind
    a category this adapter does not read.  A landed REPLACE must claim at
    least one path; an idempotent no-write receipt honestly claims none, so
    its projection passes ``require_nonempty=False``.
    """

    paths = tuple(
        dict.fromkeys(
            _require_address_path(path, field_name="receipt.declared_footprint")
            for path in receipt.declared_footprint
        )
    )
    if require_nonempty and not paths:
        raise ValueError("WriteReceipt carries no declared-footprint paths")
    return paths


def _paths_json(paths: tuple[AddressPath, ...]) -> list[list[list[str]]]:
    return [_path_json(path) for path in paths]


def _operation_root(
    *,
    operation_id: str,
    subject_path: AddressPath,
    payload_root: str,
    replace_action_root: str,
) -> str:
    """Checker-compatible closed operation root (detached field recomputation)."""

    return leaf_hash(
        _OPERATION_DOMAIN,
        {
            "operation_id": operation_id,
            "subject_path": _path_json(subject_path),
            "payload_root": payload_root,
            "replace_action_root": replace_action_root,
        },
    )


def _receipt_root(*, operation_id: str, changed_paths: tuple[AddressPath, ...]) -> str:
    """Checker-compatible receipt root over retained WriteReceipt changed paths."""

    return leaf_hash(
        _RECEIPT_DOMAIN,
        {
            "operation_id": operation_id,
            "changed_paths": _paths_json(changed_paths),
        },
    )


def _projected_transition_root(transition: ExactNodeReplaceTransition) -> str:
    return leaf_hash(
        _PROJECTED_TRANSITION_DOMAIN,
        {
            "operation": {
                "operation_id": transition.operation.operation_id,
                "subject_path": _path_json(transition.operation.subject_path),
                "payload_root": transition.operation.payload_root,
                "replace_action_root": transition.operation.replace_action_root,
                "operation_root": transition.operation.operation_root,
            },
            "before": {
                "state_root": transition.before.state_root,
                "subject_path": _path_json(transition.before.subject_path),
                "subject_root": transition.before.subject_root,
            },
            "after": {
                "state_root": transition.after.state_root,
                "subject_path": _path_json(transition.after.subject_path),
                "subject_root": transition.after.subject_root,
            },
            "receipt": {
                "receipt_root": transition.receipt.receipt_root,
                "operation_id": transition.receipt.operation_id,
                "changed_paths": _paths_json(transition.receipt.changed_paths),
            },
            "footprint": {
                "declared_paths": _paths_json(transition.footprint.declared_paths),
                "observed_paths": _paths_json(transition.footprint.observed_paths),
                "population_complete": transition.footprint.population_complete,
            },
            "identity_effects": {
                "declared": [
                    {
                        "path": _path_json(item.path),
                        "identity_token": item.identity_token,
                    }
                    for item in transition.identity_effects.declared
                ],
                "observed": [
                    {
                        "path": _path_json(item.path),
                        "identity_token": item.identity_token,
                    }
                    for item in transition.identity_effects.observed
                ],
            },
        },
    )


def _receipt_body_root(receipt: WriteReceipt) -> str:
    return leaf_hash(
        _RECEIPT_BODY_DOMAIN,
        {
            "op_id": receipt.op_id,
            "helper": receipt.helper,
            "action": receipt.action,
            "bound_target_path": (
                None
                if receipt.bound_target_path is None
                else _path_json(receipt.bound_target_path)
            ),
            "landed_primary_path": (
                None
                if receipt.landed_primary_path is None
                else _path_json(receipt.landed_primary_path)
            ),
            "created_paths": _paths_json(receipt.created_paths),
            "replaced_paths": _paths_json(receipt.replaced_paths),
            "removed_paths": _paths_json(receipt.removed_paths),
            "consumed_paths": _paths_json(receipt.consumed_paths),
            "renumbered_paths": [
                [_path_json(from_path), _path_json(to_path)]
                for from_path, to_path in receipt.renumbered_paths
            ],
            "placeholder_created_paths": _paths_json(
                receipt.placeholder_created_paths
            ),
            "placeholder_consumed_paths": _paths_json(
                receipt.placeholder_consumed_paths
            ),
            "pre_hashes": {
                key: receipt.pre_hashes[key] for key in sorted(receipt.pre_hashes)
            },
            "post_hashes": {
                key: receipt.post_hashes[key] for key in sorted(receipt.post_hashes)
            },
            "recovery_rule_ids": list(receipt.recovery_rule_ids),
            "migration_rule_ids": list(receipt.migration_rule_ids),
            "fallback_rule_ids": list(receipt.fallback_rule_ids),
            "divergence_kind": (
                None
                if receipt.divergence_kind is None
                else receipt.divergence_kind.value
            ),
            "source_anchor": (
                None
                if receipt.source_anchor is None
                else {
                    "source_artifact_id": receipt.source_anchor.source_artifact_id,
                    "byte_offset": receipt.source_anchor.byte_offset,
                    "byte_len": receipt.source_anchor.byte_len,
                    "quote_hash": receipt.source_anchor.quote_hash,
                }
            ),
        },
    )


def _audit_body_root(audit: ObservedWriteAudit) -> str:
    return leaf_hash(
        _AUDIT_BODY_DOMAIN,
        {
            "op_id": audit.op_id,
            "audit_status": audit.audit_status,
            "observed_changed_paths": _paths_json(audit.observed_changed_paths),
            "receipt_declared_paths": _paths_json(audit.receipt_declared_paths),
            "undeclared_paths": _paths_json(audit.undeclared_paths),
            "unobserved_declared_paths": _paths_json(
                audit.unobserved_declared_paths
            ),
            "matched_rule_ids": list(audit.matched_rule_ids),
        },
    )


def _checked_postcondition_from_bodies(
    *,
    kind: FinlandExactNodeReplacePostconditionKind,
    subject: FinlandPlannedExactSectionReplaceSubject,
    transition: ExactNodeReplaceTransition,
    receipt: WriteReceipt,
    audit: ObservedWriteAudit,
) -> FinlandCheckedExactNodeReplacePostcondition:
    return FinlandCheckedExactNodeReplacePostcondition(
        kind=kind,
        subject_root=subject.subject_root,
        payload_snapshot_root=subject.payload_snapshot.snapshot_root,
        payload_value_root=subject.payload_value_root,
        projected_transition_root=_projected_transition_root(transition),
        receipt_body_root=_receipt_body_root(receipt),
        audit_body_root=_audit_body_root(audit),
        core_checker_id=CHECKER_ID,
        core_protocol_id=PROTOCOL_ID,
    )


@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class ExactNodeReplaceSealRejected(Exception):
    """Non-Checked core checker result blocked an APPLIED seal (fail-closed)."""

    result: ExactNodeReplaceCheckResult

    def __str__(self) -> str:
        return self.detail_text()

    def detail_text(self) -> str:
        name = type(self.result).__name__
        detail = self.result.detail
        if type(detail) is not str or not detail:
            return f"exact_node_replace_check rejected: {name}"
        return f"exact_node_replace_check rejected: {name}: {detail}"[:400]


def project_finland_exact_node_replace_transition(
    *,
    subject: FinlandPlannedExactSectionReplaceSubject,
    operation_id: str,
    subject_path: tuple[tuple[str, str], ...],
    subject_coordinate: tuple[FinlandSnapshotLocalCoordinateStep, ...],
    payload_value_root: str,
    replace_action_root: str,
    before_state_root: str,
    after_state_root: str,
    before_tree: IRNode,
    after_tree: IRNode,
    receipt: WriteReceipt,
    audit: ObservedWriteAudit,
    population_complete: bool,
    witness_helper: str,
    require_nonempty_receipt_paths: bool = True,
) -> ExactNodeReplaceTransition:
    """Translate FI seal witnesses into a language-neutral checker subject.

    ``payload_value_root`` / ``replace_action_root`` / ``operation_id`` must be
    the upstream compiled member commitments (before mutation), not values
    reconstructed from the after-state.  ``witness_helper`` is the exact
    helper string the sealing call site passed to the witnessed primitive.
    """

    if type(subject) is not FinlandPlannedExactSectionReplaceSubject:
        raise TypeError("planned exact Replace subject must be exactly typed")
    if (
        subject.payload_snapshot.snapshot_root
        != subject.payload_snapshot.recompute_root()
    ):
        raise ValueError("planned payload snapshot root does not recompute")
    if (
        attrs_inclusive_payload_value_root(subject.payload_snapshot.to_ir_node())
        != payload_value_root
    ):
        raise ValueError("planned payload body does not join supplied payload root")
    if payload_value_root != subject.payload_value_root:
        raise ValueError("payload root does not join planned subject")
    if replace_action_root != subject.construction.replace_action_root:
        raise ValueError("Replace action does not join planned subject")
    if type(operation_id) is not str or not operation_id or operation_id != operation_id.strip():
        raise ValueError("operation_id must be non-empty canonical text")
    if type(witness_helper) is not str or not witness_helper:
        raise ValueError("witness_helper must be non-empty text")
    if type(receipt) is not WriteReceipt:
        raise TypeError("receipt must be exactly WriteReceipt")
    if type(audit) is not ObservedWriteAudit:
        raise TypeError("audit must be exactly ObservedWriteAudit")
    if type(before_tree) is not IRNode or type(after_tree) is not IRNode:
        raise TypeError("before_tree/after_tree must be exactly IRNode")
    if type(before_state_root) is not str or type(after_state_root) is not str:
        raise TypeError("before_state_root/after_state_root must be str")
    if type(population_complete) is not bool:
        raise TypeError("population_complete must be exactly bool")
    if type(require_nonempty_receipt_paths) is not bool:
        raise TypeError("require_nonempty_receipt_paths must be exactly bool")

    expected_payload_root = _as_sha256_digest(
        payload_value_root, field_name="payload_value_root"
    )
    action_root = _as_sha256_digest(
        replace_action_root, field_name="replace_action_root"
    )

    normalized_subject = _require_address_path(subject_path, field_name="subject_path")
    projected_address: list[tuple[str, str]] = []
    for step in subject_coordinate:
        if (
            type(step) is not FinlandSnapshotLocalCoordinateStep
            or step.kind in FINLAND_EXACT_PRESTATE_TRANSPARENT_WRAPPER_KINDS
        ):
            continue
        label = step.label.value
        if label is None or not label.strip():
            raise ValueError(
                "exact-node projection has an unlabeled address-bearing step"
            )
        projected_address.append((step.kind, label))
    if tuple(projected_address) != subject.target.address.path:
        raise ValueError(
            "exact-node projected canonical address does not equal declared target"
        )
    _ = check_finland_exact_replace_structural_frame(
        before_tree=before_tree,
        after_tree=after_tree,
        subject_path=normalized_subject,
        subject_coordinate=subject_coordinate,
    )

    # The detached transition must be built from the SAME witnessed primitive
    # call that produced the landed or unchanged state.  Join the actual
    # receipt/audit identity, helper, action, and target to the closed
    # operation before any detached fact is constructed — a coherent
    # reconstruction from the requested values alone would launder another
    # operation's receipt into this seal.
    if receipt.op_id != operation_id:
        raise ValueError("witnessed receipt op_id does not join the closed operation")
    if audit.op_id != operation_id:
        raise ValueError("witnessed audit op_id does not join the closed operation")
    if receipt.helper != witness_helper:
        raise ValueError("witnessed receipt helper does not join the sealing call site")
    if receipt.action != "replace":
        raise ValueError("witnessed receipt action is not a closed REPLACE")
    # The exact whole-node Replace primitive files every observed change as a
    # replaced path; any other populated category is not this operation's
    # receipt.  This also closes duplicate-category accounting: a deduplicated
    # footprint union cannot hide a category entry.
    if (
        receipt.created_paths
        or receipt.removed_paths
        or receipt.consumed_paths
        or receipt.renumbered_paths
        or receipt.placeholder_created_paths
        or receipt.placeholder_consumed_paths
    ):
        raise ValueError(
            "witnessed REPLACE receipt must file changes only as replaced paths"
        )
    if receipt.bound_target_path is None:
        raise ValueError("witnessed receipt does not bind a target path")
    bound_target = _require_address_path(
        receipt.bound_target_path, field_name="receipt.bound_target_path"
    )
    if bound_target != normalized_subject:
        raise ValueError(
            "witnessed receipt bound target does not join the closed REPLACE subject"
        )
    # The witnessed Replace primitive always emits a clean audit and never
    # names recovery/migration/fallback rules, a divergence kind, or a source
    # anchor.  This closed profile requires exactly that shape — a matching
    # receipt/audit pair carrying rule-id qualification would be another
    # primitive's receipt, and carrier agreement alone is not recomputation.
    if audit.audit_status != "clean":
        raise ValueError("witnessed audit status does not admit a positive seal")
    if tuple(audit.matched_rule_ids):
        raise ValueError("clean witnessed audit cannot carry matched rule ids")
    if receipt.named_rule_ids:
        raise ValueError("witnessed REPLACE receipt cannot carry named rule ids")
    if receipt.divergence_kind is not None:
        raise ValueError("witnessed REPLACE receipt cannot carry a divergence kind")
    if receipt.source_anchor is not None:
        raise ValueError("witnessed REPLACE receipt cannot carry a source anchor")

    before_node = resolve(before_tree, normalized_subject)
    after_node = resolve(after_tree, normalized_subject)
    if type(before_node) is not IRNode:
        raise ValueError("exact REPLACE requires the subject to exist in before-state")
    if type(after_node) is not IRNode:
        raise ValueError("exact REPLACE requires the subject to exist in after-state")

    before_subject_root = attrs_inclusive_payload_value_root(before_node)
    after_subject_root = attrs_inclusive_payload_value_root(after_node)

    # Recompute the actual structural diff from the trees themselves.  The
    # receipt/audit populations are witnessed carriers, but carrier agreement
    # alone is not truth: both must equal the recomputed before/after diff.
    actual_changed = tuple(
        dict.fromkeys(
            _require_address_path(path, field_name="recomputed_changed_paths")
            for path in diff_ir_paths_identity_pruned(before_tree, after_tree)
        )
    )
    observed_paths = tuple(
        _require_address_path(path, field_name=f"audit.observed_changed_paths[{index}]")
        for index, path in enumerate(audit.observed_changed_paths)
    )
    if frozenset(observed_paths) != frozenset(actual_changed):
        raise ValueError(
            "audit observed changed paths do not equal the recomputed tree diff"
        )
    # The witnessed primitive's landed-primary rule is exact: the first
    # observed diff path when the write changed anything, else the bound
    # target.  Prefix containment alone is not that invariant.
    expected_landed = actual_changed[0] if actual_changed else bound_target
    if receipt.landed_primary_path is None:
        raise ValueError("witnessed receipt does not carry a landed primary path")
    landed_primary = _require_address_path(
        receipt.landed_primary_path, field_name="receipt.landed_primary_path"
    )
    if landed_primary != expected_landed:
        raise ValueError(
            "witnessed receipt landed primary path does not equal the witnessed diff rule"
        )
    # Receipt pre/post hashes are computed at the write from the same trees;
    # recompute them here so a retained hash cannot describe another write.
    expected_addresses = {receipt_address_string(path) for path in actual_changed}
    if set(receipt.pre_hashes) != expected_addresses or set(receipt.post_hashes) != expected_addresses:
        raise ValueError(
            "witnessed receipt hash addresses do not equal the recomputed diff addresses"
        )
    for path in actual_changed:
        address = receipt_address_string(path)
        if receipt.pre_hashes[address] != structural_subtree_hash(resolve(before_tree, path)):
            raise ValueError(
                "witnessed receipt pre-hash does not recompute from the before-state"
            )
        if receipt.post_hashes[address] != structural_subtree_hash(resolve(after_tree, path)):
            raise ValueError(
                "witnessed receipt post-hash does not recompute from the after-state"
            )

    receipt_paths = _receipt_changed_paths(
        receipt, require_nonempty=require_nonempty_receipt_paths
    )
    receipt_declared = tuple(
        _require_address_path(path, field_name=f"audit.receipt_declared_paths[{index}]")
        for index, path in enumerate(audit.receipt_declared_paths)
    )
    if frozenset(receipt_declared) != frozenset(receipt_paths):
        raise ValueError(
            "audit receipt-declared footprint does not join the witnessed receipt"
        )
    if frozenset(receipt_paths) != frozenset(actual_changed):
        raise ValueError(
            "witnessed receipt footprint does not equal the recomputed tree diff"
        )
    declared_paths = tuple(
        dict.fromkeys((normalized_subject, *receipt_declared, *receipt_paths))
    )
    declared_identity = _require_intrinsic_identity_token(
        before_node, field_name="before.subject_identity"
    )
    observed_identity = _require_intrinsic_identity_token(
        after_node, field_name="after.subject_identity"
    )

    operation = ClosedReplaceOperation(
        operation_id=operation_id,
        subject_path=normalized_subject,
        payload_root=expected_payload_root,
        replace_action_root=action_root,
        operation_root=_operation_root(
            operation_id=operation_id,
            subject_path=normalized_subject,
            payload_root=expected_payload_root,
            replace_action_root=action_root,
        ),
    )
    return ExactNodeReplaceTransition(
        operation=operation,
        before=ExactStateSnapshot(
            state_root=before_state_root,
            subject_path=normalized_subject,
            subject_root=before_subject_root,
        ),
        after=ExactStateSnapshot(
            state_root=after_state_root,
            subject_path=normalized_subject,
            subject_root=after_subject_root,
        ),
        receipt=ReplaceTransitionReceipt(
            receipt_root=_receipt_root(
                operation_id=operation_id,
                changed_paths=receipt_paths,
            ),
            operation_id=operation_id,
            changed_paths=receipt_paths,
        ),
        footprint=MutationFootprint(
            declared_paths=declared_paths,
            observed_paths=observed_paths,
            population_complete=population_complete,
        ),
        identity_effects=IdentityAddressEffects(
            declared=(
                IdentityAddressEffect(
                    path=normalized_subject,
                    identity_token=declared_identity,
                ),
            ),
            observed=(
                IdentityAddressEffect(
                    path=normalized_subject,
                    identity_token=observed_identity,
                ),
            ),
        ),
    )


def check_finland_exact_node_replace_checked_postcondition(
    *,
    postcondition: FinlandCheckedExactNodeReplacePostcondition,
    kind: FinlandExactNodeReplacePostconditionKind,
    subject: FinlandPlannedExactSectionReplaceSubject,
    operation_id: str,
    subject_path: tuple[tuple[str, str], ...],
    subject_coordinate: tuple[FinlandSnapshotLocalCoordinateStep, ...],
    payload_value_root: str,
    replace_action_root: str,
    before_state_root: str,
    after_state_root: str,
    before_tree: IRNode,
    after_tree: IRNode,
    receipt: WriteReceipt,
    audit: ObservedWriteAudit,
    population_complete: bool,
    witness_helper: str,
) -> FinlandCheckedExactNodeReplacePostcondition:
    """Re-derive and bind one validator result to the actual supplied bodies."""

    if type(postcondition) is not FinlandCheckedExactNodeReplacePostcondition:
        raise TypeError(
            "exact-node validator must return the checked postcondition carrier"
        )
    if type(kind) is not FinlandExactNodeReplacePostconditionKind:
        raise TypeError("exact-node postcondition kind must be exactly typed")
    transition = project_finland_exact_node_replace_transition(
        subject=subject,
        operation_id=operation_id,
        subject_path=subject_path,
        subject_coordinate=subject_coordinate,
        payload_value_root=payload_value_root,
        replace_action_root=replace_action_root,
        before_state_root=before_state_root,
        after_state_root=after_state_root,
        before_tree=before_tree,
        after_tree=after_tree,
        receipt=receipt,
        audit=audit,
        population_complete=population_complete,
        witness_helper=witness_helper,
        require_nonempty_receipt_paths=(
            kind is FinlandExactNodeReplacePostconditionKind.APPLIED
        ),
    )
    expected = _checked_postcondition_from_bodies(
        kind=kind,
        subject=subject,
        transition=transition,
        receipt=receipt,
        audit=audit,
    )
    if postcondition != expected:
        raise ValueError(
            "exact-node validator result does not bind the supplied transition bodies"
        )
    if postcondition.postcondition_root != expected.postcondition_root:
        raise ValueError("exact-node postcondition root does not recompute")
    return postcondition


def require_checked_exact_node_replace_for_applied_seal(
    *,
    subject: FinlandPlannedExactSectionReplaceSubject,
    operation_id: str,
    subject_path: tuple[tuple[str, str], ...],
    subject_coordinate: tuple[FinlandSnapshotLocalCoordinateStep, ...],
    payload_value_root: str,
    replace_action_root: str,
    before_state_root: str,
    after_state_root: str,
    before_tree: IRNode,
    after_tree: IRNode,
    receipt: WriteReceipt,
    audit: ObservedWriteAudit,
    population_complete: bool,
    witness_helper: str,
) -> FinlandCheckedExactNodeReplacePostcondition:
    """Fail closed unless the core checker accepts the projected transition.

    Returns ``Checked`` as evidence only — never admission or mutation authority.
    Projection ``TypeError``/``ValueError`` propagate as implementation defects
    and are not converted into ``ExactNodeReplaceSealRejected``.
    """

    transition = project_finland_exact_node_replace_transition(
        subject=subject,
        operation_id=operation_id,
        subject_path=subject_path,
        subject_coordinate=subject_coordinate,
        payload_value_root=payload_value_root,
        replace_action_root=replace_action_root,
        before_state_root=before_state_root,
        after_state_root=after_state_root,
        before_tree=before_tree,
        after_tree=after_tree,
        receipt=receipt,
        audit=audit,
        population_complete=population_complete,
        witness_helper=witness_helper,
    )
    result = check_exact_node_replace_transition(transition)
    if type(result) is not Checked:
        raise ExactNodeReplaceSealRejected(result=result)
    if result.replay_authorized or result.authorizes_mutation or result.grants_execution_permit:
        raise RuntimeError("exact_node_replace Checked must remain nonauthorizing")
    return _checked_postcondition_from_bodies(
        kind=FinlandExactNodeReplacePostconditionKind.APPLIED,
        subject=subject,
        transition=transition,
        receipt=receipt,
        audit=audit,
    )


def require_checked_exact_node_replace_for_no_write_seal(
    *,
    subject: FinlandPlannedExactSectionReplaceSubject,
    operation_id: str,
    subject_path: tuple[tuple[str, str], ...],
    subject_coordinate: tuple[FinlandSnapshotLocalCoordinateStep, ...],
    payload_value_root: str,
    replace_action_root: str,
    before_state_root: str,
    after_state_root: str,
    before_tree: IRNode,
    after_tree: IRNode,
    receipt: WriteReceipt,
    audit: ObservedWriteAudit,
    population_complete: bool,
    witness_helper: str,
) -> FinlandCheckedExactNodeReplacePostcondition:
    """Fail closed unless the core checker accepts the idempotent no-write claim.

    Equal before/after roots are the unchanged-state proof, never the
    idempotence proof: acceptance additionally requires the before-state
    subject to already equal the closed REPLACE payload and the witnessed
    receipt/audit to claim no mutation.  Returns ``Checked`` as evidence only
    — never admission or mutation authority.  Projection ``TypeError``/
    ``ValueError`` propagate as implementation defects and are not converted
    into ``ExactNodeReplaceSealRejected``.
    """

    transition = project_finland_exact_node_replace_transition(
        subject=subject,
        operation_id=operation_id,
        subject_path=subject_path,
        subject_coordinate=subject_coordinate,
        payload_value_root=payload_value_root,
        replace_action_root=replace_action_root,
        before_state_root=before_state_root,
        after_state_root=after_state_root,
        before_tree=before_tree,
        after_tree=after_tree,
        receipt=receipt,
        audit=audit,
        population_complete=population_complete,
        witness_helper=witness_helper,
        require_nonempty_receipt_paths=False,
    )
    result = check_exact_node_replace_idempotent_no_write(transition)
    if type(result) is not Checked:
        raise ExactNodeReplaceSealRejected(result=result)
    if result.replay_authorized or result.authorizes_mutation or result.grants_execution_permit:
        raise RuntimeError("exact_node_replace Checked must remain nonauthorizing")
    return _checked_postcondition_from_bodies(
        kind=FinlandExactNodeReplacePostconditionKind.BENIGN_NO_WRITE,
        subject=subject,
        transition=transition,
        receipt=receipt,
        audit=audit,
    )
