"""Independent checker for Finland structural Replace transition outcomes.

Revalidates outcome terminals, before/after commitments, admission subject
references, receipt/audit/boundary roots, sequential witness joins, and
population roots from detached facts.  Must not import or call the transition
builder/executor, target resolver, timeline, PIT, oracle, or serving route.
Checker ACCEPT is never admission, portable authority, or history mint.
"""


from lawvm.finland.structural_replace_transition import (
    FINLAND_STRUCTURAL_REPLACE_TRANSITION_RULE_ID,
    FinlandStructuralReplaceTransitionOutcome,
    FinlandStructuralReplaceTransitionPopulation,
    FinlandStructuralReplaceTransitionTerminal,
)
from lawvm.substrate.roots import leaf_hash

_OUTCOME_DOMAIN = "fi.structural_replace_transition_outcome.v2"
_POPULATION_DOMAIN = "fi.structural_replace_transition_population.v2"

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


def recompute_finland_structural_replace_transition_outcome_root(
    outcome: FinlandStructuralReplaceTransitionOutcome,
) -> str:
    if type(outcome) is not FinlandStructuralReplaceTransitionOutcome:
        raise TypeError("outcome must be exactly FinlandStructuralReplaceTransitionOutcome")
    return leaf_hash(
        _OUTCOME_DOMAIN,
        {
            "attempt_order": outcome.attempt_order,
            "label": outcome.label,
            "member_identity": outcome.member_identity,
            "member_effect_root": outcome.member_effect_root,
            "attempt_root": outcome.attempt_root,
            "admission_decision_root": outcome.admission_decision_root,
            "operation_identity": outcome.operation_identity,
            "transaction_identity": outcome.transaction_identity,
            "declared_target_path": _path_json(outcome.declared_target_path),
            "resolved_target_path": _path_json(outcome.resolved_target_path),
            "before_state_root": outcome.before_state_root,
            "after_state_root": outcome.after_state_root,
            "candidate_after_state_root": outcome.candidate_after_state_root,
            "before_node_count": outcome.before_node_count,
            "after_node_count": outcome.after_node_count,
            "state_revision": outcome.state_revision,
            "receipt_root": outcome.receipt_root,
            "audit_root": outcome.audit_root,
            "audit_status": outcome.audit_status,
            "boundary_root": outcome.boundary_root,
            "unexplained_boundary_path_count": outcome.unexplained_boundary_path_count,
            "terminal": outcome.terminal.value,
            "detail": outcome.detail,
            "rule_id": FINLAND_STRUCTURAL_REPLACE_TRANSITION_RULE_ID,
        },
    )


def recompute_finland_structural_replace_transition_population_root(
    population: FinlandStructuralReplaceTransitionPopulation,
) -> str:
    if type(population) is not FinlandStructuralReplaceTransitionPopulation:
        raise TypeError(
            "population must be exactly FinlandStructuralReplaceTransitionPopulation"
        )
    return leaf_hash(
        _POPULATION_DOMAIN,
        {
            "member_effect_population_root": population.member_effect_population_root,
            "attempt_population_root": population.attempt_population_root,
            "affected_work_id": population.affected_work_id,
            "outcome_roots": [outcome.outcome_root for outcome in population.outcomes],
            "coverage_total": population.coverage_total,
            "coverage_applied_or_no_write": population.coverage_applied_or_no_write,
            "coverage_residual": population.coverage_residual,
        },
    )


def check_finland_structural_replace_transition_outcome(
    outcome: FinlandStructuralReplaceTransitionOutcome,
) -> None:
    """Revalidate one sealed outcome from detached fields (no builder import)."""

    if type(outcome) is not FinlandStructuralReplaceTransitionOutcome:
        raise TypeError("outcome must be exactly FinlandStructuralReplaceTransitionOutcome")
    if type(outcome.terminal) is not FinlandStructuralReplaceTransitionTerminal:
        raise TypeError("outcome terminal must be exactly typed")
    _require_hash(outcome.member_identity, "member_identity")
    _require_hash(outcome.member_effect_root, "member_effect_root")
    _require_hash(outcome.attempt_root, "attempt_root")
    _require_hash(outcome.operation_identity, "operation_identity")
    _require_hash(outcome.transaction_identity, "transaction_identity")
    _require_hash(outcome.before_state_root, "before_state_root")
    _require_hash(outcome.after_state_root, "after_state_root")
    if outcome.candidate_after_state_root is not None:
        _require_hash(outcome.candidate_after_state_root, "candidate_after_state_root")
    if outcome.admission_decision_root is not None:
        _require_hash(outcome.admission_decision_root, "admission_decision_root")
    if outcome.receipt_root is not None:
        _require_hash(outcome.receipt_root, "receipt_root")
    if outcome.audit_root is not None:
        _require_hash(outcome.audit_root, "audit_root")
    if outcome.boundary_root is not None:
        _require_hash(outcome.boundary_root, "boundary_root")

    if outcome.terminal is FinlandStructuralReplaceTransitionTerminal.APPLIED:
        if outcome.before_state_root == outcome.after_state_root:
            raise ValueError("applied outcome cannot claim unchanged state")
        if outcome.receipt_root is None or outcome.audit_root is None:
            raise ValueError("applied outcome missing receipt/audit roots")
        if outcome.unexplained_boundary_path_count != 0:
            raise ValueError("applied outcome retains unexplained boundary paths")
        if outcome.admission_decision_root is None:
            raise ValueError("applied outcome missing admission decision root")
        if outcome.candidate_after_state_root is not None:
            raise ValueError("applied outcome carries candidate after evidence")
    elif outcome.terminal is FinlandStructuralReplaceTransitionTerminal.NO_WRITE:
        if outcome.before_state_root != outcome.after_state_root:
            raise ValueError("no_write outcome must prove unchanged state")
        if outcome.receipt_root is None or outcome.audit_root is None:
            raise ValueError("no_write outcome missing receipt/audit roots")
        if outcome.candidate_after_state_root is not None:
            raise ValueError("no_write outcome carries candidate after evidence")
    elif outcome.terminal is FinlandStructuralReplaceTransitionTerminal.ADMISSION_ABSENT:
        if outcome.before_state_root != outcome.after_state_root:
            raise ValueError("admission_absent must prove unchanged state")
        if outcome.receipt_root is not None or outcome.audit_root is not None:
            raise ValueError("admission_absent cannot carry landed receipt/audit")
        if outcome.candidate_after_state_root is not None:
            raise ValueError("admission_absent carries candidate after evidence")
    elif outcome.terminal is FinlandStructuralReplaceTransitionTerminal.FAILED_BEFORE:
        if outcome.before_state_root != outcome.after_state_root:
            raise ValueError("failed_before must prove unchanged state")
        if outcome.receipt_root is not None or outcome.audit_root is not None:
            raise ValueError("failed_before cannot carry landed receipt/audit")
        if outcome.candidate_after_state_root is not None:
            raise ValueError("failed_before carries candidate after evidence")
    elif outcome.terminal is FinlandStructuralReplaceTransitionTerminal.FAILED_AFTER_DURING_AUDIT:
        if outcome.before_state_root != outcome.after_state_root:
            raise ValueError("failed_after_during_audit must retain committed prestate")
        if outcome.admission_decision_root is None:
            raise ValueError("failed_after_during_audit missing admission evidence")
    elif outcome.terminal is FinlandStructuralReplaceTransitionTerminal.UNAVAILABLE:
        if outcome.before_state_root != outcome.after_state_root:
            raise ValueError("unavailable must prove unchanged state")
        if outcome.receipt_root is not None or outcome.audit_root is not None:
            raise ValueError("unavailable cannot carry landed receipt/audit")
    else:
        raise ValueError(f"unknown transition terminal {outcome.terminal!r}")

    if outcome.authorizes_mutation or outcome.replay_authorized:
        raise ValueError("outcome carriers must remain nonauthorizing")
    if outcome.grants_execution_permit:
        raise ValueError("outcome carriers must not grant execution permits")

    recomputed = recompute_finland_structural_replace_transition_outcome_root(outcome)
    if recomputed != outcome.outcome_root:
        raise ValueError("outcome_root does not recompute from detached fields")


def check_finland_structural_replace_transition_population(
    population: FinlandStructuralReplaceTransitionPopulation,
) -> None:
    """Revalidate one transition population from detached fields."""

    if type(population) is not FinlandStructuralReplaceTransitionPopulation:
        raise TypeError(
            "population must be exactly FinlandStructuralReplaceTransitionPopulation"
        )
    _require_hash(
        population.member_effect_population_root,
        "member_effect_population_root",
    )
    _require_hash(population.attempt_population_root, "attempt_population_root")
    if not population.outcomes:
        raise ValueError("transition population requires at least one outcome")
    for outcome in population.outcomes:
        check_finland_structural_replace_transition_outcome(outcome)

    orders = tuple(outcome.attempt_order for outcome in population.outcomes)
    if orders != tuple(range(len(population.outcomes))):
        raise ValueError("outcomes must be contiguous source order starting at 0")
    labels = [outcome.label for outcome in population.outcomes]
    if len(set(labels)) != len(labels):
        raise ValueError("outcome labels must remain distinct")
    if population.coverage_total != len(population.outcomes):
        raise ValueError("coverage_total must equal outcome count")
    applied = sum(
        1
        for outcome in population.outcomes
        if outcome.terminal
        in {
            FinlandStructuralReplaceTransitionTerminal.APPLIED,
            FinlandStructuralReplaceTransitionTerminal.NO_WRITE,
        }
    )
    if applied != population.coverage_applied_or_no_write:
        raise ValueError("coverage_applied_or_no_write mismatch")
    if (
        population.coverage_applied_or_no_write + population.coverage_residual
        != population.coverage_total
    ):
        raise ValueError("coverage partition broken")

    for index in range(1, len(population.outcomes)):
        prior = population.outcomes[index - 1]
        current = population.outcomes[index]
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
        else:
            if current.before_state_root != prior.before_state_root:
                raise ValueError(
                    "sequential witness broken: failed transaction must leave "
                    "later before-state on the same commitment"
                )

    if population.authorizes_mutation or population.replay_authorized:
        raise ValueError("population carriers must remain nonauthorizing")
    if population.grants_execution_permit:
        raise ValueError("population carriers must not grant execution permits")

    recomputed = recompute_finland_structural_replace_transition_population_root(
        population
    )
    if recomputed != population.population_root:
        raise ValueError("population_root does not recompute from detached fields")
