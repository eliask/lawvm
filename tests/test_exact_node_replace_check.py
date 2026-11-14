"""Exact whole-node REPLACE transition checks: Packet 1 coverage + Packet 2 adversarial suite.

Packet 1: synthetic positive/negative coverage for each reject class.
Packet 2: seeded defect mutants and clause-liveness so every checker reject
detail remains reachable (guard-liveness / mutation-testing style).
"""

import ast
import inspect
from dataclasses import replace
from pathlib import Path
from typing import TypeAlias, cast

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
    check_exact_node_replace_idempotent_no_write,
    check_exact_node_replace_transition,
)
from lawvm.core.exact_node_replace_check.check import (
    ExactNodeReplaceCheckResult,
    _OPERATION_DOMAIN,
    _RECEIPT_DOMAIN,
    _recompute_operation_root,
    _recompute_receipt_root,
)
from lawvm.substrate.roots import leaf_hash

_SUBJECT = (("section", "3"),)
_SIBLING = (("section", "4"),)
_CHILD = (("section", "3"), ("item", "1"))
_OTHER_CHILD = (("section", "3"), ("item", "2"))


def _digest(label: str) -> str:
    return leaf_hash("lawvm.exact_node_replace_check.test", label)


def _operation_root(*, operation_id: str, subject_path, payload_root: str, replace_action_root: str) -> str:
    return leaf_hash(
        "lawvm.exact_node_replace_check.operation.v1",
        {
            "operation_id": operation_id,
            "subject_path": [[kind, label] for kind, label in subject_path],
            "payload_root": payload_root,
            "replace_action_root": replace_action_root,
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
    action = _digest("replace-action")
    operation = ClosedReplaceOperation(
        operation_id=operation_id,
        subject_path=_SUBJECT,
        payload_root=payload,
        replace_action_root=action,
        operation_root=_operation_root(
            operation_id=operation_id,
            subject_path=_SUBJECT,
            payload_root=payload,
            replace_action_root=action,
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
        identity_effects=IdentityAddressEffects(declared=(), observed=()),
    )


def _valid_no_write_transition() -> ExactNodeReplaceTransition:
    """An idempotent no-write claim: prestate subject already equals payload."""

    payload = _digest("payload")
    operation_id = "op:section-3-idempotent-replace"
    action = _digest("replace-action")
    state_root = _digest("unchanged-state")
    operation = ClosedReplaceOperation(
        operation_id=operation_id,
        subject_path=_SUBJECT,
        payload_root=payload,
        replace_action_root=action,
        operation_root=_operation_root(
            operation_id=operation_id,
            subject_path=_SUBJECT,
            payload_root=payload,
            replace_action_root=action,
        ),
    )
    return ExactNodeReplaceTransition(
        operation=operation,
        before=ExactStateSnapshot(
            state_root=state_root,
            subject_path=_SUBJECT,
            subject_root=payload,
        ),
        after=ExactStateSnapshot(
            state_root=state_root,
            subject_path=_SUBJECT,
            subject_root=payload,
        ),
        receipt=ReplaceTransitionReceipt(
            receipt_root=_receipt_root(operation_id=operation_id, changed_paths=()),
            operation_id=operation_id,
            changed_paths=(),
        ),
        footprint=MutationFootprint(
            declared_paths=(_SUBJECT,),
            observed_paths=(),
            population_complete=True,
        ),
        identity_effects=IdentityAddressEffects(declared=(), observed=()),
    )


def test_exact_node_replace_accepts_valid_transition() -> None:
    result = check_exact_node_replace_transition(_valid_transition())
    assert type(result) is Checked
    assert "provision identity not computed" in result.detail
    assert result.replay_authorized is False
    assert result.authorizes_mutation is False
    assert result.grants_execution_permit is False


def test_idempotent_no_write_accepts_valid_claim() -> None:
    result = check_exact_node_replace_idempotent_no_write(_valid_no_write_transition())
    assert type(result) is Checked
    assert "idempotent no-write" in result.detail
    assert "provision identity not computed" in result.detail
    assert result.replay_authorized is False
    assert result.authorizes_mutation is False
    assert result.grants_execution_permit is False


def test_idempotent_no_write_rejects_changed_state_root() -> None:
    transition = _valid_no_write_transition()
    broken = replace(
        transition,
        after=replace(transition.after, state_root=_digest("moved-state")),
    )
    result = check_exact_node_replace_idempotent_no_write(broken)
    assert type(result) is SubjectMismatch
    assert "changed state root" in result.detail


def test_idempotent_no_write_rejects_changed_subject_root() -> None:
    transition = _valid_no_write_transition()
    broken = replace(
        transition,
        after=replace(transition.after, subject_root=_digest("moved-subject")),
    )
    result = check_exact_node_replace_idempotent_no_write(broken)
    assert type(result) is SubjectMismatch
    assert "changed subject root" in result.detail


def test_idempotent_no_write_rejects_payload_not_already_present() -> None:
    """The load-bearing clause: unchanged roots alone never prove idempotence.

    The witnessed primitive claims a no-op, but the requested payload differs
    from what the state already contains — the no-write claim must fail.
    """

    transition = _valid_no_write_transition()
    other_payload = _digest("different-requested-payload")
    operation = ClosedReplaceOperation(
        operation_id=transition.operation.operation_id,
        subject_path=transition.operation.subject_path,
        payload_root=other_payload,
        replace_action_root=transition.operation.replace_action_root,
        operation_root=_operation_root(
            operation_id=transition.operation.operation_id,
            subject_path=transition.operation.subject_path,
            payload_root=other_payload,
            replace_action_root=transition.operation.replace_action_root,
        ),
    )
    result = check_exact_node_replace_idempotent_no_write(
        replace(transition, operation=operation)
    )
    assert type(result) is PayloadMismatch
    assert "does not prove idempotence" in result.detail


def test_idempotent_no_write_rejects_observed_changed_paths() -> None:
    transition = _valid_no_write_transition()
    broken = replace(
        transition,
        footprint=MutationFootprint(
            declared_paths=(_SUBJECT,),
            observed_paths=(_SUBJECT,),
            population_complete=True,
        ),
    )
    result = check_exact_node_replace_idempotent_no_write(broken)
    assert type(result) is UndeclaredMutation
    assert "observed changed paths" in result.detail


def test_idempotent_no_write_rejects_receipt_claiming_changed_paths() -> None:
    transition = _valid_no_write_transition()
    broken = replace(
        transition,
        receipt=ReplaceTransitionReceipt(
            receipt_root=_receipt_root(
                operation_id=transition.operation.operation_id,
                changed_paths=(_SUBJECT,),
            ),
            operation_id=transition.operation.operation_id,
            changed_paths=(_SUBJECT,),
        ),
    )
    result = check_exact_node_replace_idempotent_no_write(broken)
    assert type(result) is ReceiptMismatch
    assert "cannot claim changed paths" in result.detail


def test_exact_node_replace_rejects_invalid_input_type() -> None:
    result = check_exact_node_replace_transition(
        cast(ExactNodeReplaceTransition, "not-a-transition")
    )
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


def _with_surface_tokens(
    transition: ExactNodeReplaceTransition,
    *,
    declared: str | None,
    observed: str | None,
) -> ExactNodeReplaceTransition:
    def effects(token: str | None) -> tuple[IdentityAddressEffect, ...]:
        if token is None:
            return ()
        return (IdentityAddressEffect(path=_SUBJECT, identity_token=token),)

    return replace(
        transition,
        identity_effects=IdentityAddressEffects(
            declared=effects(declared),
            observed=effects(observed),
        ),
    )


def test_equal_identity_tokens_are_not_checked() -> None:
    """A surface token is not computed provision identity, equal or not."""

    transition = _valid_transition()
    absent = check_exact_node_replace_transition(transition)
    reused = check_exact_node_replace_transition(
        _with_surface_tokens(transition, declared="eid-reused", observed="eid-reused")
    )
    changed = check_exact_node_replace_transition(
        _with_surface_tokens(transition, declared="eid-before", observed="eid-after")
    )
    assert type(absent) is Checked
    assert "provision identity not computed" in absent.detail
    assert type(reused) is InvalidInput
    assert type(changed) is InvalidInput
    assert type(reused) is not Checked
    assert type(reused) is not IdentityMismatch
    assert reused == changed
    assert "not computed" in reused.detail


def test_surface_token_does_not_weaken_payload_or_footprint() -> None:
    transition = _valid_transition()
    payload_broken = _with_surface_tokens(
        replace(
            transition,
            after=replace(transition.after, subject_root=_digest("wrong-payload")),
        ),
        declared="eid-reused",
        observed="eid-reused",
    )
    assert type(check_exact_node_replace_transition(payload_broken)) is PayloadMismatch
    footprint_broken = _with_surface_tokens(
        replace(
            transition,
            footprint=replace(
                transition.footprint,
                observed_paths=(_SUBJECT, _SIBLING),
            ),
        ),
        declared="eid-reused",
        observed="eid-reused",
    )
    footprint = check_exact_node_replace_transition(footprint_broken)
    assert type(footprint) is UndeclaredMutation
    assert footprint.undeclared_paths == (_SIBLING,)


def test_no_write_equal_identity_tokens_are_not_checked() -> None:
    transition = _valid_no_write_transition()
    result = check_exact_node_replace_idempotent_no_write(
        _with_surface_tokens(transition, declared="eid-reused", observed="eid-reused")
    )
    assert type(result) is InvalidInput
    assert type(result) is not Checked
    assert "not computed" in result.detail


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
            replace_action_root=_digest("action"),
            operation_root=_digest("op-root"),
        )


_RejectType: TypeAlias = type[
    InvalidInput
    | SubjectMismatch
    | PayloadMismatch
    | UndeclaredMutation
    | ReceiptMismatch
    | IdentityMismatch
    | IncompletePopulation
]


def _assert_rejected(
    transition: ExactNodeReplaceTransition,
    expected: _RejectType,
) -> ExactNodeReplaceCheckResult:
    result = check_exact_node_replace_transition(transition)
    assert type(result) is expected
    assert type(result) is not Checked
    assert result.replay_authorized is False
    assert result.authorizes_mutation is False
    assert result.grants_execution_permit is False
    return result


# ---------------------------------------------------------------------------
# Pro Packet 2 named defect seeds
# ---------------------------------------------------------------------------


def test_adversarial_alter_payload_but_retain_old_operation_root() -> None:
    """Mutate payload identity while retaining the stale operation_root stamp."""

    transition = _valid_transition()
    altered_payload = _digest("altered-payload")
    broken = replace(
        transition,
        operation=replace(transition.operation, payload_root=altered_payload),
        after=replace(transition.after, subject_root=altered_payload),
    )
    result = _assert_rejected(broken, InvalidInput)
    assert "operation_root" in result.detail


def test_adversarial_mutate_a_sibling() -> None:
    """Observed footprint records a sibling path outside the declared subject."""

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
    result = _assert_rejected(broken, UndeclaredMutation)
    assert isinstance(result, UndeclaredMutation)
    assert result.undeclared_paths == (_SIBLING,)


def test_adversarial_omit_one_changed_path() -> None:
    """Receipt drops one independently observed changed path."""

    transition = _valid_transition()
    observed = (_SUBJECT, _CHILD)
    declared = (_SUBJECT,)
    broken = replace(
        transition,
        footprint=MutationFootprint(
            declared_paths=declared,
            observed_paths=observed,
            population_complete=True,
        ),
        receipt=ReplaceTransitionReceipt(
            receipt_root=_receipt_root(
                operation_id=transition.operation.operation_id,
                changed_paths=(_SUBJECT,),
            ),
            operation_id=transition.operation.operation_id,
            changed_paths=(_SUBJECT,),
        ),
    )
    result = _assert_rejected(broken, ReceiptMismatch)
    assert "omits" in result.detail


def test_adversarial_add_an_invented_receipt_path() -> None:
    """Receipt invents a changed path that observation never recorded."""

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
    result = _assert_rejected(broken, ReceiptMismatch)
    assert "not observed" in result.detail


def test_adversarial_reuse_receipt_for_another_operation() -> None:
    """Attach a foreign operation's receipt (reused root + op-id) to this subject."""

    transition = _valid_transition()
    foreign_id = "op:foreign-reuse"
    foreign_paths = (_SIBLING,)
    broken = replace(
        transition,
        receipt=ReplaceTransitionReceipt(
            receipt_root=_receipt_root(
                operation_id=foreign_id,
                changed_paths=foreign_paths,
            ),
            operation_id=foreign_id,
            changed_paths=foreign_paths,
        ),
    )
    result = _assert_rejected(broken, ReceiptMismatch)
    assert "operation_id" in result.detail


def test_adversarial_duplicate_attempted_member_rejected_at_carrier() -> None:
    """Duplicate population members fail closed before the checker runs."""

    transition = _valid_transition()
    with pytest.raises(ValueError, match="duplicates"):
        MutationFootprint(
            declared_paths=(_SUBJECT, _SUBJECT),
            observed_paths=transition.footprint.observed_paths,
            population_complete=True,
        )
    with pytest.raises(ValueError, match="duplicates"):
        ReplaceTransitionReceipt(
            receipt_root=_digest("unused"),
            operation_id=transition.operation.operation_id,
            changed_paths=(_SUBJECT, _SUBJECT),
        )
    with pytest.raises(ValueError, match="unique"):
        IdentityAddressEffects(
            declared=(
                IdentityAddressEffect(path=_SUBJECT, identity_token="id:section-3"),
                IdentityAddressEffect(path=_SUBJECT, identity_token="id:section-3"),
            ),
            observed=transition.identity_effects.observed,
        )


def test_adversarial_alter_an_identity_assignment() -> None:
    """A changed surface token is the same non-match as a reused token."""

    transition = _valid_transition()
    reused = _with_surface_tokens(
        transition, declared="id:section-3", observed="id:section-3"
    )
    changed = _with_surface_tokens(
        transition, declared="id:section-3", observed="id:forged-assignment"
    )
    reused_result = _assert_rejected(reused, InvalidInput)
    changed_result = _assert_rejected(changed, InvalidInput)
    assert reused_result == changed_result
    assert "not computed" in reused_result.detail


def test_adversarial_change_the_before_state_subject() -> None:
    """Before-state snapshot is retargeted onto a different subject path."""

    transition = _valid_transition()
    broken = replace(
        transition,
        before=replace(transition.before, subject_path=_SIBLING),
    )
    result = _assert_rejected(broken, SubjectMismatch)
    assert "before snapshot subject_path" in result.detail


def test_adversarial_swap_policy_profile_binding_roots() -> None:
    """Swap the two domain-bound commitment roots (operation ↔ receipt).

    This checker has no separate policy/profile carriers; the load-bearing
    binding roots are ``operation_root`` and ``receipt_root``.  Swapping them
    is the Packet-2 analogue of swapping policy/profile roots.
    """

    transition = _valid_transition()
    broken = replace(
        transition,
        operation=replace(
            transition.operation,
            operation_root=transition.receipt.receipt_root,
        ),
        receipt=replace(
            transition.receipt,
            receipt_root=transition.operation.operation_root,
        ),
    )
    result = _assert_rejected(broken, InvalidInput)
    assert "operation_root" in result.detail or "receipt_root" in result.detail
    assert _recompute_operation_root(transition) != broken.operation.operation_root
    assert _recompute_receipt_root(transition) != broken.receipt.receipt_root


def test_adversarial_swap_hash_domain_tags_for_binding_roots() -> None:
    """Recompute each root under the other domain tag — domains must not commute."""

    transition = _valid_transition()
    operation = transition.operation
    receipt = transition.receipt
    forged_operation_root = leaf_hash(
        _RECEIPT_DOMAIN,
        {
            "operation_id": operation.operation_id,
            "subject_path": [[kind, label] for kind, label in operation.subject_path],
            "payload_root": operation.payload_root,
        },
    )
    forged_receipt_root = leaf_hash(
        _OPERATION_DOMAIN,
        {
            "operation_id": receipt.operation_id,
            "changed_paths": [
                [[kind, label] for kind, label in path]
                for path in receipt.changed_paths
            ],
        },
    )
    assert forged_operation_root != operation.operation_root
    assert forged_receipt_root != receipt.receipt_root
    broken_op = replace(
        transition,
        operation=replace(operation, operation_root=forged_operation_root),
    )
    broken_receipt = replace(
        transition,
        receipt=replace(receipt, receipt_root=forged_receipt_root),
    )
    _assert_rejected(broken_op, InvalidInput)
    _assert_rejected(broken_receipt, InvalidInput)


# ---------------------------------------------------------------------------
# Guard-liveness: every checker reject clause must be reachable
# ---------------------------------------------------------------------------


def test_clause_liveness_invalid_input_wrong_type() -> None:
    result = check_exact_node_replace_transition(
        cast(ExactNodeReplaceTransition, "not-a-transition")
    )
    assert type(result) is InvalidInput


def test_clause_liveness_receipt_root_mismatch() -> None:
    transition = _valid_transition()
    broken = replace(
        transition,
        receipt=replace(transition.receipt, receipt_root=_digest("forged-receipt-root")),
    )
    result = _assert_rejected(broken, InvalidInput)
    assert "receipt_root" in result.detail


def test_clause_liveness_incomplete_population_flag() -> None:
    transition = _valid_transition()
    broken = replace(
        transition,
        footprint=replace(transition.footprint, population_complete=False),
    )
    _assert_rejected(broken, IncompletePopulation)


def test_clause_liveness_empty_declared_paths() -> None:
    transition = _valid_transition()
    broken = replace(
        transition,
        footprint=replace(transition.footprint, declared_paths=()),
    )
    result = _assert_rejected(broken, IncompletePopulation)
    assert "empty" in result.detail


def test_clause_liveness_empty_observed_paths() -> None:
    transition = _valid_transition()
    broken = replace(
        transition,
        footprint=replace(transition.footprint, observed_paths=()),
    )
    result = _assert_rejected(broken, IncompletePopulation)
    assert "observed footprint population is empty" in result.detail


def test_clause_liveness_declared_omits_subject() -> None:
    transition = _valid_transition()
    broken = replace(
        transition,
        footprint=replace(transition.footprint, declared_paths=(_SIBLING,)),
    )
    result = _assert_rejected(broken, IncompletePopulation)
    assert "omits the closed REPLACE subject path" in result.detail


def test_clause_liveness_after_subject_path_mismatch() -> None:
    transition = _valid_transition()
    broken = replace(
        transition,
        after=replace(transition.after, subject_path=_SIBLING),
    )
    result = _assert_rejected(broken, SubjectMismatch)
    assert "after snapshot subject_path" in result.detail


def test_clause_liveness_before_subject_absent() -> None:
    transition = _valid_transition()
    broken = replace(
        transition,
        before=replace(transition.before, subject_root=None),
    )
    result = _assert_rejected(broken, SubjectMismatch)
    assert "exist in before-state" in result.detail


def test_clause_liveness_unchanged_state_root() -> None:
    transition = _valid_transition()
    same_state = transition.before.state_root
    broken = replace(
        transition,
        after=replace(transition.after, state_root=same_state),
    )
    result = _assert_rejected(broken, SubjectMismatch)
    assert "unchanged state root" in result.detail


def test_clause_liveness_unchanged_subject_root() -> None:
    transition = _valid_transition()
    broken = replace(
        transition,
        after=replace(
            transition.after,
            subject_root=transition.before.subject_root,
        ),
        operation=replace(
            transition.operation,
            payload_root=transition.before.subject_root or _digest("x"),
            operation_root=_operation_root(
                operation_id=transition.operation.operation_id,
                subject_path=transition.operation.subject_path,
                payload_root=transition.before.subject_root or _digest("x"),
                replace_action_root=transition.operation.replace_action_root,
            ),
        ),
    )
    result = _assert_rejected(broken, SubjectMismatch)
    assert "unchanged subject root" in result.detail


def test_clause_liveness_after_subject_absent() -> None:
    transition = _valid_transition()
    broken = replace(
        transition,
        after=replace(transition.after, subject_root=None),
    )
    result = _assert_rejected(broken, PayloadMismatch)
    assert "absent after REPLACE" in result.detail


def test_clause_liveness_payload_root_mismatch() -> None:
    transition = _valid_transition()
    broken = replace(
        transition,
        after=replace(transition.after, subject_root=_digest("wrong-after-payload")),
    )
    result = _assert_rejected(broken, PayloadMismatch)
    assert "payload root" in result.detail


def test_clause_liveness_positive_control_still_accepts() -> None:
    result = check_exact_node_replace_transition(_valid_transition())
    assert type(result) is Checked


def _reject_detail_literals_from_check_module() -> frozenset[str]:
    """Collect string literals used in ``return Reject(...)`` detail= kwargs."""

    source = Path(inspect.getsourcefile(check_exact_node_replace_transition) or "").read_text(
        encoding="utf-8"
    )
    module = ast.parse(source)
    details: set[str] = set()
    for node in ast.walk(module):
        if not isinstance(node, ast.Return) or not isinstance(node.value, ast.Call):
            continue
        for keyword in node.value.keywords:
            if keyword.arg == "detail" and isinstance(keyword.value, ast.Constant):
                if isinstance(keyword.value.value, str):
                    details.add(keyword.value.value)
    return frozenset(details)


def test_every_checker_reject_detail_literal_is_live() -> None:
    """Mutation-testing liveness: each reject detail string must fire once.

    Drives a fixed mutant catalogue through the production checker and asserts
    the set of observed ``detail`` strings covers every ``detail=`` literal in
    ``check_exact_node_replace_transition``.
    """

    transition = _valid_transition()
    mutants: list[object] = [
        "not-a-transition",
        replace(
            transition,
            operation=replace(transition.operation, operation_root=_digest("forged-op")),
        ),
        replace(
            transition,
            receipt=replace(transition.receipt, receipt_root=_digest("forged-receipt")),
        ),
        replace(
            transition,
            footprint=replace(transition.footprint, population_complete=False),
        ),
        replace(
            transition,
            footprint=replace(transition.footprint, declared_paths=()),
        ),
        replace(
            transition,
            footprint=replace(transition.footprint, observed_paths=()),
        ),
        replace(
            transition,
            footprint=replace(transition.footprint, declared_paths=(_SIBLING,)),
        ),
        replace(
            transition,
            before=replace(transition.before, subject_path=_SIBLING),
        ),
        replace(
            transition,
            after=replace(transition.after, subject_path=_SIBLING),
        ),
        replace(
            transition,
            before=replace(transition.before, subject_root=None),
        ),
        replace(
            transition,
            after=replace(transition.after, state_root=transition.before.state_root),
        ),
        replace(
            transition,
            after=replace(
                transition.after,
                subject_root=transition.before.subject_root,
            ),
            operation=replace(
                transition.operation,
                payload_root=transition.before.subject_root or _digest("x"),
                operation_root=_operation_root(
                    operation_id=transition.operation.operation_id,
                    subject_path=transition.operation.subject_path,
                    payload_root=transition.before.subject_root or _digest("x"),
                    replace_action_root=transition.operation.replace_action_root,
                ),
            ),
        ),
        replace(
            transition,
            after=replace(transition.after, subject_root=None),
        ),
        replace(
            transition,
            after=replace(transition.after, subject_root=_digest("wrong-payload")),
        ),
        replace(
            transition,
            footprint=replace(
                transition.footprint,
                observed_paths=(_SUBJECT, _SIBLING),
            ),
            receipt=ReplaceTransitionReceipt(
                receipt_root=_receipt_root(
                    operation_id=transition.operation.operation_id,
                    changed_paths=(_SUBJECT, _SIBLING),
                ),
                operation_id=transition.operation.operation_id,
                changed_paths=(_SUBJECT, _SIBLING),
            ),
        ),
        replace(
            transition,
            receipt=ReplaceTransitionReceipt(
                receipt_root=_receipt_root(
                    operation_id="op:other",
                    changed_paths=transition.receipt.changed_paths,
                ),
                operation_id="op:other",
                changed_paths=transition.receipt.changed_paths,
            ),
        ),
        replace(
            transition,
            footprint=MutationFootprint(
                declared_paths=(_SUBJECT,),
                observed_paths=(_SUBJECT, _CHILD),
                population_complete=True,
            ),
            receipt=ReplaceTransitionReceipt(
                receipt_root=_receipt_root(
                    operation_id=transition.operation.operation_id,
                    changed_paths=(_SUBJECT,),
                ),
                operation_id=transition.operation.operation_id,
                changed_paths=(_SUBJECT,),
            ),
        ),
        replace(
            transition,
            receipt=ReplaceTransitionReceipt(
                receipt_root=_receipt_root(
                    operation_id=transition.operation.operation_id,
                    changed_paths=(_SUBJECT, _OTHER_CHILD),
                ),
                operation_id=transition.operation.operation_id,
                changed_paths=(_SUBJECT, _OTHER_CHILD),
            ),
        ),
        replace(
            transition,
            identity_effects=IdentityAddressEffects(
                declared=transition.identity_effects.declared,
                observed=(
                    IdentityAddressEffect(path=_SUBJECT, identity_token="id:mutated"),
                ),
            ),
        ),
    ]

    observed_details: set[str] = set()
    for mutant in mutants:
        result = check_exact_node_replace_transition(
            cast(ExactNodeReplaceTransition, mutant)
        )
        assert type(result) is not Checked
        detail = getattr(result, "detail", None)
        assert isinstance(detail, str) and detail
        observed_details.add(detail)

    no_write = _valid_no_write_transition()
    other_payload = _digest("mutant-different-payload")
    no_write_mutants: list[object] = [
        replace(
            no_write,
            after=replace(no_write.after, state_root=_digest("mutant-moved-state")),
        ),
        replace(
            no_write,
            after=replace(no_write.after, subject_root=_digest("mutant-moved-subject")),
        ),
        replace(
            no_write,
            operation=ClosedReplaceOperation(
                operation_id=no_write.operation.operation_id,
                subject_path=no_write.operation.subject_path,
                payload_root=other_payload,
                replace_action_root=no_write.operation.replace_action_root,
                operation_root=_operation_root(
                    operation_id=no_write.operation.operation_id,
                    subject_path=no_write.operation.subject_path,
                    payload_root=other_payload,
                    replace_action_root=no_write.operation.replace_action_root,
                ),
            ),
        ),
        replace(
            no_write,
            footprint=MutationFootprint(
                declared_paths=(_SUBJECT,),
                observed_paths=(_SUBJECT,),
                population_complete=True,
            ),
        ),
        replace(
            no_write,
            receipt=ReplaceTransitionReceipt(
                receipt_root=_receipt_root(
                    operation_id=no_write.operation.operation_id,
                    changed_paths=(_SUBJECT,),
                ),
                operation_id=no_write.operation.operation_id,
                changed_paths=(_SUBJECT,),
            ),
        ),
    ]
    for mutant in no_write_mutants:
        result = check_exact_node_replace_idempotent_no_write(
            cast(ExactNodeReplaceTransition, mutant)
        )
        assert type(result) is not Checked
        detail = getattr(result, "detail", None)
        assert isinstance(detail, str) and detail
        observed_details.add(detail)

    # The accepted detail literals are live through the accept paths.
    accepted = check_exact_node_replace_transition(transition)
    assert type(accepted) is Checked
    observed_details.add(accepted.detail)
    accepted_no_write = check_exact_node_replace_idempotent_no_write(no_write)
    assert type(accepted_no_write) is Checked
    observed_details.add(accepted_no_write.detail)

    required = _reject_detail_literals_from_check_module()
    assert required, "check.py must expose reject detail literals"
    missing = required - observed_details
    assert not missing, f"dead reject clauses (no mutant fired): {sorted(missing)}"


def test_adversarial_carriers_remain_non_authorizing() -> None:
    """Seeded mutants must never flip ClassVar authority bits on results."""

    transition = _valid_transition()
    broken = replace(
        transition,
        operation=ClosedReplaceOperation(
            operation_id=transition.operation.operation_id,
            subject_path=transition.operation.subject_path,
            payload_root=_digest("mutated-payload"),
            replace_action_root=transition.operation.replace_action_root,
            operation_root=transition.operation.operation_root,
        ),
    )
    snapshot = ExactStateSnapshot(
        state_root=transition.before.state_root,
        subject_path=transition.before.subject_path,
        subject_root=transition.before.subject_root,
    )
    assert broken.operation.replay_authorized is False
    assert broken.operation.authorizes_mutation is False
    assert broken.operation.grants_execution_permit is False
    assert snapshot.replay_authorized is False
    result = check_exact_node_replace_transition(broken)
    assert type(result) is InvalidInput
    assert result.replay_authorized is False
