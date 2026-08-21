"""Synthetic positive/negative coverage for exact whole-node REPLACE checks."""

from dataclasses import replace

import pytest

from lawvm.core.exact_node_replace_check import (
    Checked,
    ClosedReplaceOperation,
    ExactNodeReplaceTransition,
    ExactStateSnapshot,
    IdentityAddressEffect,
    IdentityAddressEffects,
    IdentityMismatch,
    IncompletePopulation,
    InvalidInput,
    MutationFootprint,
    PayloadMismatch,
    ReceiptMismatch,
    ReplaceTransitionReceipt,
    SubjectMismatch,
    UndeclaredMutation,
    check_exact_node_replace_transition,
)
from lawvm.substrate.roots import leaf_hash

_SUBJECT = (("section", "3"),)
_SIBLING = (("section", "4"),)


def _digest(label: str) -> str:
    return leaf_hash("lawvm.exact_node_replace_check.test", label)


def _operation_root(*, operation_id: str, subject_path, payload_root: str) -> str:
    return leaf_hash(
        "lawvm.exact_node_replace_check.operation.v1",
        {
            "operation_id": operation_id,
            "subject_path": [[kind, label] for kind, label in subject_path],
            "payload_root": payload_root,
        },
    )


def _receipt_root(*, operation_id: str, changed_paths) -> str:
    return leaf_hash(
        "lawvm.exact_node_replace_check.receipt.v1",
        {
            "operation_id": operation_id,
            "changed_paths": [
                [[kind, label] for kind, label in path] for path in changed_paths
            ],
        },
    )


def _valid_transition() -> ExactNodeReplaceTransition:
    payload = _digest("payload")
    before_subject = _digest("before-subject")
    after_subject = payload
    operation_id = "op:section-3-replace"
    changed_paths = (_SUBJECT,)
    operation = ClosedReplaceOperation(
        operation_id=operation_id,
        subject_path=_SUBJECT,
        payload_root=payload,
        operation_root=_operation_root(
            operation_id=operation_id,
            subject_path=_SUBJECT,
            payload_root=payload,
        ),
    )
    return ExactNodeReplaceTransition(
        operation=operation,
        before=ExactStateSnapshot(
            state_root=_digest("before-state"),
            subject_path=_SUBJECT,
            subject_root=before_subject,
        ),
        after=ExactStateSnapshot(
            state_root=_digest("after-state"),
            subject_path=_SUBJECT,
            subject_root=after_subject,
        ),
        receipt=ReplaceTransitionReceipt(
            receipt_root=_receipt_root(
                operation_id=operation_id,
                changed_paths=changed_paths,
            ),
            operation_id=operation_id,
            changed_paths=changed_paths,
        ),
        footprint=MutationFootprint(
            declared_paths=(_SUBJECT,),
            observed_paths=(_SUBJECT,),
            population_complete=True,
        ),
        identity_effects=IdentityAddressEffects(
            declared=(
                IdentityAddressEffect(path=_SUBJECT, identity_token="id:section-3"),
            ),
            observed=(
                IdentityAddressEffect(path=_SUBJECT, identity_token="id:section-3"),
            ),
        ),
    )


def test_exact_node_replace_accepts_valid_transition() -> None:
    result = check_exact_node_replace_transition(_valid_transition())
    assert type(result) is Checked
    assert result.replay_authorized is False
    assert result.authorizes_mutation is False
    assert result.grants_execution_permit is False


def test_exact_node_replace_rejects_invalid_input_type() -> None:
    result = check_exact_node_replace_transition("not-a-transition")
    assert type(result) is InvalidInput


def test_exact_node_replace_rejects_operation_root_mismatch() -> None:
    transition = _valid_transition()
    broken = replace(
        transition,
        operation=replace(transition.operation, operation_root=_digest("forged-op-root")),
    )
    result = check_exact_node_replace_transition(broken)
    assert type(result) is InvalidInput
    assert "operation_root" in result.detail


def test_exact_node_replace_rejects_incomplete_population() -> None:
    transition = _valid_transition()
    broken = replace(
        transition,
        footprint=replace(transition.footprint, population_complete=False),
    )
    result = check_exact_node_replace_transition(broken)
    assert type(result) is IncompletePopulation


def test_exact_node_replace_rejects_subject_mismatch() -> None:
    transition = _valid_transition()
    broken = replace(
        transition,
        before=replace(transition.before, subject_path=_SIBLING),
    )
    result = check_exact_node_replace_transition(broken)
    assert type(result) is SubjectMismatch


def test_exact_node_replace_rejects_payload_mismatch() -> None:
    transition = _valid_transition()
    broken = replace(
        transition,
        after=replace(transition.after, subject_root=_digest("wrong-payload")),
    )
    result = check_exact_node_replace_transition(broken)
    assert type(result) is PayloadMismatch


def test_exact_node_replace_rejects_undeclared_mutation() -> None:
    transition = _valid_transition()
    observed = (_SUBJECT, _SIBLING)
    broken = replace(
        transition,
        footprint=replace(transition.footprint, observed_paths=observed),
        receipt=ReplaceTransitionReceipt(
            receipt_root=_receipt_root(
                operation_id=transition.operation.operation_id,
                changed_paths=observed,
            ),
            operation_id=transition.operation.operation_id,
            changed_paths=observed,
        ),
    )
    result = check_exact_node_replace_transition(broken)
    assert type(result) is UndeclaredMutation
    assert result.undeclared_paths == (_SIBLING,)


def test_exact_node_replace_rejects_receipt_mismatch() -> None:
    transition = _valid_transition()
    broken = replace(
        transition,
        receipt=ReplaceTransitionReceipt(
            receipt_root=_receipt_root(
                operation_id="op:other",
                changed_paths=transition.receipt.changed_paths,
            ),
            operation_id="op:other",
            changed_paths=transition.receipt.changed_paths,
        ),
    )
    result = check_exact_node_replace_transition(broken)
    assert type(result) is ReceiptMismatch


def test_exact_node_replace_rejects_receipt_claiming_unchanged_path() -> None:
    transition = _valid_transition()
    claimed = (_SUBJECT, _SIBLING)
    broken = replace(
        transition,
        receipt=ReplaceTransitionReceipt(
            receipt_root=_receipt_root(
                operation_id=transition.operation.operation_id,
                changed_paths=claimed,
            ),
            operation_id=transition.operation.operation_id,
            changed_paths=claimed,
        ),
    )
    result = check_exact_node_replace_transition(broken)
    assert type(result) is ReceiptMismatch
    assert "not observed" in result.detail


def test_exact_node_replace_rejects_identity_mismatch() -> None:
    transition = _valid_transition()
    broken = replace(
        transition,
        identity_effects=IdentityAddressEffects(
            declared=transition.identity_effects.declared,
            observed=(
                IdentityAddressEffect(path=_SUBJECT, identity_token="id:forged"),
            ),
        ),
    )
    result = check_exact_node_replace_transition(broken)
    assert type(result) is IdentityMismatch


def test_exact_node_replace_rejects_missing_declared_subject() -> None:
    transition = _valid_transition()
    broken = replace(
        transition,
        footprint=replace(transition.footprint, declared_paths=(_SIBLING,)),
    )
    result = check_exact_node_replace_transition(broken)
    assert type(result) is IncompletePopulation


def test_closed_replace_operation_rejects_empty_subject_path() -> None:
    with pytest.raises(ValueError, match="empty root path"):
        ClosedReplaceOperation(
            operation_id="op:x",
            subject_path=(),
            payload_root=_digest("payload"),
            operation_root=_digest("op-root"),
        )
