"""Project FI sealed exact whole-section REPLACE facts into the core checker.

Packet 3 / REPLACE-ASSURANCE-4 production sealing requires
``check_exact_node_replace_transition`` acceptance before an APPLIED outcome
is retained.  This adapter owns the FI→language-neutral translation only.

The closed REPLACE payload root must be the **source-owned** attrs-inclusive
``member.payload_value_root`` assembled before mutation — never the produced
after-state subject root.  The checker then independently proves the after-
state subject equals that upstream payload commitment.

Acceptance never grants mutation, replay, portable permit, or serving
authority.  The core checker package must not import this module (or any
executor / tree_ops mutation path).
"""

from dataclasses import dataclass
from typing import Final

from lawvm.core.exact_node_replace_check import (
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
    check_exact_node_replace_transition,
)
from lawvm.core.ir import IRNode
from lawvm.core.observed_write_audit import ObservedWriteAudit
from lawvm.core.tree_ops import resolve
from lawvm.core.write_receipt import WriteReceipt
from lawvm.substrate.roots import leaf_hash

_OPERATION_DOMAIN: Final[str] = "lawvm.exact_node_replace_check.operation.v1"
_RECEIPT_DOMAIN: Final[str] = "lawvm.exact_node_replace_check.receipt.v1"
# Must stay byte-identical to ``fi.amendment_member_payload_value.v1`` in
# ``amendment_member_effect`` / ``amendment_member_effect_check``.
_PAYLOAD_VALUE_DOMAIN: Final[str] = "fi.amendment_member_payload_value.v1"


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


def _receipt_changed_paths(receipt: WriteReceipt) -> tuple[AddressPath, ...]:
    """Derive changed paths from the retained WriteReceipt body."""

    paths = tuple(
        dict.fromkeys(
            (
                *tuple(
                    _require_address_path(path, field_name="receipt.created_paths")
                    for path in receipt.created_paths
                ),
                *tuple(
                    _require_address_path(path, field_name="receipt.replaced_paths")
                    for path in receipt.replaced_paths
                ),
                *tuple(
                    _require_address_path(path, field_name="receipt.removed_paths")
                    for path in receipt.removed_paths
                ),
            )
        )
    )
    if not paths:
        raise ValueError("WriteReceipt carries no created/replaced/removed paths")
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


@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class ExactNodeReplaceSealRejected(Exception):
    """Non-Checked core checker result blocked an APPLIED seal (fail-closed)."""

    result: ExactNodeReplaceCheckResult

    def __str__(self) -> str:
        return self.detail_text()

    def detail_text(self) -> str:
        name = type(self.result).__name__
        detail = getattr(self.result, "detail", "")
        if type(detail) is not str or not detail:
            return f"exact_node_replace_check rejected: {name}"
        return f"exact_node_replace_check rejected: {name}: {detail}"[:400]


def project_finland_exact_node_replace_transition(
    *,
    operation_id: str,
    subject_path: tuple[tuple[str, str], ...],
    payload_value_root: str,
    replace_action_root: str,
    before_state_root: str,
    after_state_root: str,
    before_tree: IRNode,
    after_tree: IRNode,
    receipt: WriteReceipt,
    audit: ObservedWriteAudit,
    population_complete: bool,
) -> ExactNodeReplaceTransition:
    """Translate FI seal witnesses into a language-neutral checker subject.

    ``payload_value_root`` / ``replace_action_root`` / ``operation_id`` must be
    the upstream compiled member commitments (before mutation), not values
    reconstructed from the after-state.
    """

    if type(operation_id) is not str or not operation_id or operation_id != operation_id.strip():
        raise ValueError("operation_id must be non-empty canonical text")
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

    expected_payload_root = _as_sha256_digest(
        payload_value_root, field_name="payload_value_root"
    )
    action_root = _as_sha256_digest(
        replace_action_root, field_name="replace_action_root"
    )

    normalized_subject = _require_address_path(subject_path, field_name="subject_path")
    before_node = resolve(before_tree, normalized_subject)
    after_node = resolve(after_tree, normalized_subject)
    if type(before_node) is not IRNode:
        raise ValueError("exact REPLACE requires the subject to exist in before-state")
    if type(after_node) is not IRNode:
        raise ValueError("exact REPLACE requires the subject to exist in after-state")

    before_subject_root = attrs_inclusive_payload_value_root(before_node)
    after_subject_root = attrs_inclusive_payload_value_root(after_node)
    observed_paths = tuple(
        _require_address_path(path, field_name=f"audit.observed_changed_paths[{index}]")
        for index, path in enumerate(audit.observed_changed_paths)
    )
    receipt_paths = _receipt_changed_paths(receipt)
    receipt_declared = tuple(
        _require_address_path(path, field_name=f"audit.receipt_declared_paths[{index}]")
        for index, path in enumerate(audit.receipt_declared_paths)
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


def require_checked_exact_node_replace_for_applied_seal(
    *,
    operation_id: str,
    subject_path: tuple[tuple[str, str], ...],
    payload_value_root: str,
    replace_action_root: str,
    before_state_root: str,
    after_state_root: str,
    before_tree: IRNode,
    after_tree: IRNode,
    receipt: WriteReceipt,
    audit: ObservedWriteAudit,
    population_complete: bool,
) -> Checked:
    """Fail closed unless the core checker accepts the projected transition.

    Returns ``Checked`` as evidence only — never admission or mutation authority.
    Projection ``TypeError``/``ValueError`` propagate as implementation defects
    and are not converted into ``ExactNodeReplaceSealRejected``.
    """

    transition = project_finland_exact_node_replace_transition(
        operation_id=operation_id,
        subject_path=subject_path,
        payload_value_root=payload_value_root,
        replace_action_root=replace_action_root,
        before_state_root=before_state_root,
        after_state_root=after_state_root,
        before_tree=before_tree,
        after_tree=after_tree,
        receipt=receipt,
        audit=audit,
        population_complete=population_complete,
    )
    result = check_exact_node_replace_transition(transition)
    if type(result) is not Checked:
        raise ExactNodeReplaceSealRejected(result=result)
    if result.replay_authorized or result.authorizes_mutation or result.grants_execution_permit:
        raise RuntimeError("exact_node_replace Checked must remain nonauthorizing")
    return result
