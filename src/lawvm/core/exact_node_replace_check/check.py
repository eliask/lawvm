"""Deterministic exact whole-node REPLACE transition checker.

Verifies the closed relation among a REPLACE operation, exact before/after
snapshots, receipt, and footprint without executing mutation or consulting
a producer. A surface identity token is not provision identity: equal,
changed, or reused tokens are not a match.
"""

from typing import TypeAlias

from lawvm.core.exact_node_replace_check.carriers import (
    AddressPath,
    Checked,
    ExactNodeReplaceTransition,
    IdentityAddressEffects,
    IdentityMismatch,
    IncompletePopulation,
    InvalidInput,
    PayloadMismatch,
    ReceiptMismatch,
    SubjectMismatch,
    UndeclaredMutation,
)
from lawvm.substrate.canonical_json import JsonValue
from lawvm.substrate.roots import leaf_hash

ExactNodeReplaceCheckResult: TypeAlias = (
    Checked
    | InvalidInput
    | SubjectMismatch
    | PayloadMismatch
    | UndeclaredMutation
    | ReceiptMismatch
    | IdentityMismatch
    | IncompletePopulation
)

_OPERATION_DOMAIN = "lawvm.exact_node_replace_check.operation.v1"
_RECEIPT_DOMAIN = "lawvm.exact_node_replace_check.receipt.v1"


def _path_json(path: AddressPath) -> list[list[str]]:
    return [[kind, label] for kind, label in path]


def _paths_json(paths: tuple[AddressPath, ...]) -> list[JsonValue]:
    return [_path_json(path) for path in paths]


def _path_covered(path: AddressPath, allowed: tuple[AddressPath, ...]) -> bool:
    for prefix in allowed:
        if len(path) >= len(prefix) and path[: len(prefix)] == prefix:
            return True
    return False


def _recompute_operation_root(transition: ExactNodeReplaceTransition) -> str:
    operation = transition.operation
    return leaf_hash(
        _OPERATION_DOMAIN,
        {
            "operation_id": operation.operation_id,
            "subject_path": _path_json(operation.subject_path),
            "payload_root": operation.payload_root,
            "replace_action_root": operation.replace_action_root,
        },
    )


def _recompute_receipt_root(transition: ExactNodeReplaceTransition) -> str:
    receipt = transition.receipt
    return leaf_hash(
        _RECEIPT_DOMAIN,
        {
            "operation_id": receipt.operation_id,
            "changed_paths": _paths_json(receipt.changed_paths),
        },
    )


def _surface_identity_token_result(
    identity_effects: IdentityAddressEffects,
) -> InvalidInput | None:
    """Refuse a surface token. Do not treat token equality as continuity.

    Same address, label, text, or eId is not provision identity. An empty
    effect population leaves identity uncomputed and does not decide the
    subject, payload, or footprint relation.
    """

    if identity_effects.declared or identity_effects.observed:
        return InvalidInput(
            detail="surface identity token is not computed provision identity"
        )
    return None


def check_exact_node_replace_transition(
    transition: ExactNodeReplaceTransition,
) -> ExactNodeReplaceCheckResult:
    """Check one detached exact whole-node REPLACE transition.

    Returns a closed result union.  Acceptance never grants mutation authority.
    """

    if type(transition) is not ExactNodeReplaceTransition:
        return InvalidInput(detail="transition must be exactly ExactNodeReplaceTransition")

    operation = transition.operation
    before = transition.before
    after = transition.after
    receipt = transition.receipt
    footprint = transition.footprint
    identity_effects = transition.identity_effects

    expected_operation_root = _recompute_operation_root(transition)
    if operation.operation_root != expected_operation_root:
        return InvalidInput(detail="operation_root does not recompute from detached fields")

    expected_receipt_root = _recompute_receipt_root(transition)
    if receipt.receipt_root != expected_receipt_root:
        return InvalidInput(detail="receipt_root does not recompute from detached fields")

    if not footprint.population_complete:
        return IncompletePopulation(detail="changed-path population is marked incomplete")

    if not footprint.declared_paths:
        return IncompletePopulation(detail="declared footprint population is empty")

    if not footprint.observed_paths:
        return IncompletePopulation(detail="observed footprint population is empty")

    if operation.subject_path not in footprint.declared_paths:
        return IncompletePopulation(
            detail="declared footprint omits the closed REPLACE subject path"
        )

    if before.subject_path != operation.subject_path:
        return SubjectMismatch(detail="before snapshot subject_path does not match operation")
    if after.subject_path != operation.subject_path:
        return SubjectMismatch(detail="after snapshot subject_path does not match operation")
    if before.subject_root is None:
        return SubjectMismatch(detail="exact REPLACE requires the subject to exist in before-state")
    if before.state_root == after.state_root:
        return SubjectMismatch(detail="applied REPLACE cannot claim an unchanged state root")
    if before.subject_root == after.subject_root:
        return SubjectMismatch(detail="applied REPLACE cannot claim an unchanged subject root")

    if after.subject_root is None:
        return PayloadMismatch(detail="after-state subject root is absent after REPLACE")
    if after.subject_root != operation.payload_root:
        return PayloadMismatch(
            detail="after-state subject root does not equal the closed REPLACE payload root"
        )

    undeclared = tuple(
        path
        for path in footprint.observed_paths
        if not _path_covered(path, footprint.declared_paths)
    )
    if undeclared:
        return UndeclaredMutation(
            detail="observed changed paths escape the declared footprint",
            undeclared_paths=undeclared,
        )

    if receipt.operation_id != operation.operation_id:
        return ReceiptMismatch(detail="receipt operation_id is not bound to the closed operation")

    observed_set = set(footprint.observed_paths)
    receipt_set = set(receipt.changed_paths)
    missing_from_receipt = tuple(
        path for path in footprint.observed_paths if path not in receipt_set
    )
    if missing_from_receipt:
        return ReceiptMismatch(detail="receipt omits one or more observed changed paths")

    invented_or_unchanged = tuple(
        path for path in receipt.changed_paths if path not in observed_set
    )
    if invented_or_unchanged:
        return ReceiptMismatch(
            detail="receipt claims a path that was not observed as changed"
        )

    surface_token = _surface_identity_token_result(identity_effects)
    if surface_token is not None:
        return surface_token

    return Checked(
        detail=(
            "exact whole-node replace structural relation holds; "
            "provision identity not computed"
        )
    )


def check_exact_node_replace_idempotent_no_write(
    transition: ExactNodeReplaceTransition,
) -> ExactNodeReplaceCheckResult:
    """Check one detached exact whole-node REPLACE idempotent no-write claim.

    An unchanged state alone never proves a benign no-write.  The
    family-declared idempotence proposition is checked from primitives: the
    before-state subject root must equal the closed REPLACE payload root, the
    witnessed write must leave every root unchanged, and the receipt/audit
    must claim no mutation.  Acceptance never grants mutation authority.
    """

    if type(transition) is not ExactNodeReplaceTransition:
        return InvalidInput(detail="transition must be exactly ExactNodeReplaceTransition")

    operation = transition.operation
    before = transition.before
    after = transition.after
    receipt = transition.receipt
    footprint = transition.footprint
    identity_effects = transition.identity_effects

    expected_operation_root = _recompute_operation_root(transition)
    if operation.operation_root != expected_operation_root:
        return InvalidInput(detail="operation_root does not recompute from detached fields")

    expected_receipt_root = _recompute_receipt_root(transition)
    if receipt.receipt_root != expected_receipt_root:
        return InvalidInput(detail="receipt_root does not recompute from detached fields")

    if not footprint.population_complete:
        return IncompletePopulation(detail="changed-path population is marked incomplete")

    if operation.subject_path not in footprint.declared_paths:
        return IncompletePopulation(
            detail="declared footprint omits the closed REPLACE subject path"
        )

    if before.subject_path != operation.subject_path:
        return SubjectMismatch(detail="before snapshot subject_path does not match operation")
    if after.subject_path != operation.subject_path:
        return SubjectMismatch(detail="after snapshot subject_path does not match operation")
    if before.subject_root is None:
        return SubjectMismatch(detail="exact REPLACE requires the subject to exist in before-state")
    if before.state_root != after.state_root:
        return SubjectMismatch(detail="idempotent no-write cannot claim a changed state root")
    if before.subject_root != after.subject_root:
        return SubjectMismatch(detail="idempotent no-write cannot claim a changed subject root")

    if before.subject_root != operation.payload_root:
        return PayloadMismatch(
            detail=(
                "before-state subject root does not equal the closed REPLACE "
                "payload root; the unchanged state does not prove idempotence"
            )
        )

    if footprint.observed_paths:
        return UndeclaredMutation(
            detail="idempotent no-write cannot carry observed changed paths",
            undeclared_paths=footprint.observed_paths,
        )

    if receipt.operation_id != operation.operation_id:
        return ReceiptMismatch(detail="receipt operation_id is not bound to the closed operation")
    if receipt.changed_paths:
        return ReceiptMismatch(detail="idempotent no-write receipt cannot claim changed paths")

    surface_token = _surface_identity_token_result(identity_effects)
    if surface_token is not None:
        return surface_token

    return Checked(
        detail=(
            "exact whole-node replace idempotent no-write holds; "
            "provision identity not computed"
        )
    )
