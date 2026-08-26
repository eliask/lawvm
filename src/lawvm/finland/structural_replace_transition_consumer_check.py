"""Independent checker for Finland sealed-transition source-order consumer.

Revalidates consumer bindings, covered target paths, before/after fold
commitments, and account roots from detached facts.  Must not import or call
the transition builder/executor, target resolver, timeline, PIT, oracle, or a
``ResolvedOp`` codec as semantic authority.  Checker ACCEPT is never admission,
portable authority, history mint, or permission to delete ``ResolvedOp``.
"""


from lawvm.finland.structural_replace_transition import (
    FinlandStructuralReplaceTransitionContext,
    FinlandStructuralReplaceTransitionTerminal,
)
from lawvm.finland.structural_replace_transition_consumer import (
    FINLAND_STRUCTURAL_REPLACE_CONSUMER_RULE_ID,
    FinlandStructuralReplaceConsumerAccount,
    FinlandStructuralReplaceConsumerBinding,
)
from lawvm.substrate.roots import leaf_hash

_BINDING_DOMAIN = "fi.structural_replace_transition_consumer_binding.v1"
_ACCOUNT_DOMAIN = "fi.structural_replace_transition_consumer_account.v1"

_FOLDABLE_TERMINALS = frozenset(
    {
        FinlandStructuralReplaceTransitionTerminal.APPLIED,
        FinlandStructuralReplaceTransitionTerminal.NO_WRITE,
    }
)

def _require_hash(value: object, field_name: str) -> str:
    if type(value) is not str or not value.startswith("sha256:") or len(value) != 71:
        raise ValueError(f"{field_name} must be a sha256 digest")
    if any(char not in "0123456789abcdef" for char in value[7:]):
        raise ValueError(f"{field_name} must be a sha256 digest")
    return value


def _path_json(path: tuple[tuple[str, str], ...] | None) -> list[list[str]] | None:
    if path is None:
        return None
    return [list(step) for step in path]


def recompute_finland_structural_replace_consumer_binding_root(
    binding: FinlandStructuralReplaceConsumerBinding,
) -> str:
    if type(binding) is not FinlandStructuralReplaceConsumerBinding:
        raise TypeError("binding must be exactly FinlandStructuralReplaceConsumerBinding")
    return leaf_hash(
        _BINDING_DOMAIN,
        {
            "attempt_order": binding.attempt_order,
            "label": binding.label,
            "outcome_root": binding.outcome_root,
            "member_identity": binding.member_identity,
            "member_effect_root": binding.member_effect_root,
            "attempt_root": binding.attempt_root,
            "admission_decision_root": binding.admission_decision_root,
            "operation_identity": binding.operation_identity,
            "transaction_identity": binding.transaction_identity,
            "declared_target_path": _path_json(binding.declared_target_path),
            "resolved_target_path": _path_json(binding.resolved_target_path),
            "before_state_root": binding.before_state_root,
            "after_state_root": binding.after_state_root,
            "terminal": binding.terminal.value,
            "receipt_root": binding.receipt_root,
            "audit_root": binding.audit_root,
            "boundary_root": binding.boundary_root,
            "rule_id": FINLAND_STRUCTURAL_REPLACE_CONSUMER_RULE_ID,
        },
    )


def recompute_finland_structural_replace_consumer_account_root(
    account: FinlandStructuralReplaceConsumerAccount,
) -> str:
    if type(account) is not FinlandStructuralReplaceConsumerAccount:
        raise TypeError("account must be exactly FinlandStructuralReplaceConsumerAccount")
    return leaf_hash(
        _ACCOUNT_DOMAIN,
        {
            "transition_population_root": account.transition_population_root,
            "member_effect_population_root": account.member_effect_population_root,
            "attempt_population_root": account.attempt_population_root,
            "affected_work_id": account.affected_work_id,
            "binding_roots": [binding.binding_root for binding in account.bindings],
            "expected_before_state_root": account.expected_before_state_root,
            "transition_context_before_state_root": (
                account.transition_context_before_state_root
            ),
            "transition_context_initial_state_revision": (
                account.transition_context_initial_state_revision
            ),
            "folded_after_state_root": account.folded_after_state_root,
            "folded_after_node_count": account.folded_after_node_count,
            "covered_target_paths": [
                _path_json(path) for path in account.covered_target_paths
            ],
            "coverage_total": account.coverage_total,
            "coverage_folded": account.coverage_folded,
            "coverage_residual": account.coverage_residual,
            "rule_id": FINLAND_STRUCTURAL_REPLACE_CONSUMER_RULE_ID,
        },
    )


def check_finland_structural_replace_consumer_binding(
    binding: FinlandStructuralReplaceConsumerBinding,
) -> None:
    """Revalidate one consumer binding from detached fields."""

    if type(binding) is not FinlandStructuralReplaceConsumerBinding:
        raise TypeError("binding must be exactly FinlandStructuralReplaceConsumerBinding")
    if type(binding.terminal) is not FinlandStructuralReplaceTransitionTerminal:
        raise TypeError("binding terminal must be exactly typed")
    _require_hash(binding.outcome_root, "outcome_root")
    _require_hash(binding.member_identity, "member_identity")
    _require_hash(binding.member_effect_root, "member_effect_root")
    _require_hash(binding.attempt_root, "attempt_root")
    _require_hash(binding.operation_identity, "operation_identity")
    _require_hash(binding.transaction_identity, "transaction_identity")
    _require_hash(binding.before_state_root, "before_state_root")
    _require_hash(binding.after_state_root, "after_state_root")
    if binding.admission_decision_root is not None:
        _require_hash(binding.admission_decision_root, "admission_decision_root")
    if binding.receipt_root is not None:
        _require_hash(binding.receipt_root, "receipt_root")
    if binding.audit_root is not None:
        _require_hash(binding.audit_root, "audit_root")
    if binding.boundary_root is not None:
        _require_hash(binding.boundary_root, "boundary_root")

    if binding.terminal is FinlandStructuralReplaceTransitionTerminal.APPLIED:
        if binding.before_state_root == binding.after_state_root:
            raise ValueError("applied binding cannot claim unchanged state")
        if binding.admission_decision_root is None:
            raise ValueError("applied binding missing admission decision root")
        if binding.receipt_root is None or binding.audit_root is None:
            raise ValueError("applied binding missing receipt/audit roots")
    elif binding.terminal is FinlandStructuralReplaceTransitionTerminal.NO_WRITE:
        if binding.before_state_root != binding.after_state_root:
            raise ValueError("no_write binding must prove unchanged state")
        if binding.receipt_root is None or binding.audit_root is None:
            raise ValueError("no_write binding missing receipt/audit roots")

    if binding.authorizes_mutation or binding.replay_authorized:
        raise ValueError("binding carriers must remain nonauthorizing")
    if binding.grants_execution_permit:
        raise ValueError("binding carriers must not grant execution permits")

    recomputed = recompute_finland_structural_replace_consumer_binding_root(binding)
    if recomputed != binding.binding_root:
        raise ValueError("binding_root does not recompute from detached fields")


def check_finland_structural_replace_consumer_account(
    account: FinlandStructuralReplaceConsumerAccount,
    *,
    transition_context: FinlandStructuralReplaceTransitionContext,
) -> None:
    """Revalidate one consumer account from detached fields."""

    if type(account) is not FinlandStructuralReplaceConsumerAccount:
        raise TypeError("account must be exactly FinlandStructuralReplaceConsumerAccount")
    if type(transition_context) is not FinlandStructuralReplaceTransitionContext:
        raise TypeError(
            "transition_context must be exactly FinlandStructuralReplaceTransitionContext"
        )
    _require_hash(account.transition_population_root, "transition_population_root")
    _require_hash(
        account.member_effect_population_root,
        "member_effect_population_root",
    )
    _require_hash(account.attempt_population_root, "attempt_population_root")
    _require_hash(account.expected_before_state_root, "expected_before_state_root")
    _require_hash(
        account.transition_context_before_state_root,
        "transition_context_before_state_root",
    )
    if (
        type(account.transition_context_initial_state_revision) is not int
        or account.transition_context_initial_state_revision < 0
    ):
        raise TypeError(
            "transition_context_initial_state_revision must be a non-negative int"
        )
    if account.expected_before_state_root != account.transition_context_before_state_root:
        raise ValueError("consumer account expected root does not join transition context")
    if (
        account.transition_context_before_state_root != transition_context.before_state_root
        or account.transition_context_initial_state_revision
        != transition_context.initial_state_revision
    ):
        raise ValueError("consumer account context does not join trusted context")
    _require_hash(account.folded_after_state_root, "folded_after_state_root")
    if not account.bindings:
        raise ValueError("consumer account requires at least one binding")
    for binding in account.bindings:
        check_finland_structural_replace_consumer_binding(binding)

    orders = tuple(binding.attempt_order for binding in account.bindings)
    if orders != tuple(range(len(account.bindings))):
        raise ValueError("bindings must be contiguous source order starting at 0")
    labels = [binding.label for binding in account.bindings]
    if len(set(labels)) != len(labels):
        raise ValueError("binding labels must remain distinct")
    if account.coverage_total != len(account.bindings):
        raise ValueError("coverage_total must equal binding count")
    folded = sum(1 for binding in account.bindings if binding.terminal in _FOLDABLE_TERMINALS)
    if folded != account.coverage_folded:
        raise ValueError("coverage_folded mismatch")
    if account.coverage_folded + account.coverage_residual != account.coverage_total:
        raise ValueError("coverage partition broken")
    if account.coverage_residual != 0:
        raise ValueError("consumer account must not carry residual terminals")

    if account.bindings[0].before_state_root != account.expected_before_state_root:
        raise ValueError("expected_before_state_root must join first binding before-state")

    expected_after = account.expected_before_state_root
    for binding in account.bindings:
        if binding.terminal is FinlandStructuralReplaceTransitionTerminal.APPLIED:
            expected_after = binding.after_state_root
        elif binding.terminal is FinlandStructuralReplaceTransitionTerminal.NO_WRITE:
            expected_after = binding.after_state_root
    if account.folded_after_state_root != expected_after:
        raise ValueError("folded_after_state_root must join sealed source-order after commitment")

    for index in range(1, len(account.bindings)):
        prior = account.bindings[index - 1]
        current = account.bindings[index]
        if prior.terminal is FinlandStructuralReplaceTransitionTerminal.APPLIED:
            if current.before_state_root != prior.after_state_root:
                raise ValueError(
                    "sequential witness broken: later before-state must equal "
                    "prior applied after-state"
                )
        elif prior.terminal is FinlandStructuralReplaceTransitionTerminal.NO_WRITE:
            if current.before_state_root != prior.before_state_root:
                raise ValueError(
                    "sequential witness broken: no_write must leave later "
                    "before-state on the same commitment"
                )

    covered = []
    for binding in account.bindings:
        if binding.terminal not in _FOLDABLE_TERMINALS:
            continue
        path = binding.resolved_target_path
        if path is None:
            raise ValueError("foldable binding requires a resolved legal target path")
        covered.append(path)
    if tuple(covered) != account.covered_target_paths:
        raise ValueError("covered_target_paths must recompute from foldable bindings")

    if account.authorizes_mutation or account.replay_authorized:
        raise ValueError("account carriers must remain nonauthorizing")
    if account.grants_execution_permit:
        raise ValueError("account carriers must not grant execution permits")

    recomputed = recompute_finland_structural_replace_consumer_account_root(account)
    if recomputed != account.account_root:
        raise ValueError("account_root does not recompute from detached fields")
