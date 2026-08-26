"""Independent checker for Finland structural Replace transition outcomes.

Revalidates outcome terminals, before/after commitments, admission subject
references, receipt/audit/boundary roots, sequential witness joins, and
population roots from detached facts.  Must not import or call the transition
builder/executor, target resolver, timeline, PIT, oracle, or serving route.
Checker ACCEPT is never admission, portable authority, or history mint.
"""


from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from lawvm.finland.amendment_member_effect import FinlandAmendmentMemberEffect
    from lawvm.finland.structural_replace_transition import (
        FinlandStructuralReplaceTransitionLiveWitness,
    )

from lawvm.finland.structural_replace_transition import (
    FINLAND_STRUCTURAL_REPLACE_TRANSITION_RULE_ID,
    FinlandStructuralReplaceTransitionContext,
    FinlandStructuralReplaceTransitionOutcome,
    FinlandStructuralReplaceTransitionPopulation,
    FinlandStructuralReplaceTransitionTerminal,
)
from lawvm.finland.exact_replace_idempotence import (
    FinlandExactReplaceIdempotenceTerminal,
)
from lawvm.finland.exact_replace_idempotence_check import (
    check_finland_exact_replace_idempotence_account,
)
from lawvm.finland.exact_prestate_binding_check import (
    recompute_finland_exact_prestate_operation_identity,
    recompute_finland_exact_prestate_transaction_identity,
)
from lawvm.finland.phase_local_admission import (
    FinlandReplaceAttemptAccount,
    FinlandReplaceAttemptPopulation,
    FinlandReplaceAttemptTerminal,
)
from lawvm.finland.phase_local_admission_check import (
    check_finland_replace_attempt_account,
)
from lawvm.substrate.roots import leaf_hash

_OUTCOME_DOMAIN = "fi.structural_replace_transition_outcome.v3"
_POPULATION_DOMAIN = "fi.structural_replace_transition_population.v3"

_ATTEMPT_TERMINALS_BY_OUTCOME = {
    FinlandStructuralReplaceTransitionTerminal.APPLIED: frozenset(
        {FinlandReplaceAttemptTerminal.APPLIED_CANDIDATE_SELECTED}
    ),
    FinlandStructuralReplaceTransitionTerminal.NO_WRITE: frozenset(
        {FinlandReplaceAttemptTerminal.NO_WRITE}
    ),
    FinlandStructuralReplaceTransitionTerminal.ADMISSION_ABSENT: frozenset(
        {
            FinlandReplaceAttemptTerminal.BINDING_REJECTED,
            FinlandReplaceAttemptTerminal.ADMISSION_REJECTED,
        }
    ),
    FinlandStructuralReplaceTransitionTerminal.FAILED_BEFORE: frozenset(
        {FinlandReplaceAttemptTerminal.FAILED_BEFORE}
    ),
    FinlandStructuralReplaceTransitionTerminal.FAILED_AFTER_DURING_AUDIT: frozenset(
        {FinlandReplaceAttemptTerminal.FAILED_AFTER_DURING_AUDIT}
    ),
    FinlandStructuralReplaceTransitionTerminal.UNAVAILABLE: frozenset(
        {FinlandReplaceAttemptTerminal.UNAVAILABLE}
    ),
}


def check_finland_structural_replace_transition_step(
    *,
    context: FinlandStructuralReplaceTransitionContext,
    expected_before_state_root: str,
    expected_state_revision: int,
    outcome: FinlandStructuralReplaceTransitionOutcome,
    attempt: FinlandReplaceAttemptAccount,
) -> tuple[str, int]:
    """Check one source-order step against the trusted wave context.

    The returned pair is the only permitted next ``before`` root and
    revision.  APPLIED advances both; NO_WRITE and every residual terminal
    retain them.  This helper is shared by E2's pre-write path and the full
    detached population validator.
    """

    if type(context) is not FinlandStructuralReplaceTransitionContext:
        raise TypeError(
            "context must be exactly FinlandStructuralReplaceTransitionContext"
        )
    _require_hash(expected_before_state_root, "expected_before_state_root")
    if type(expected_state_revision) is not int or expected_state_revision < 0:
        raise TypeError("expected_state_revision must be a non-negative int")
    if outcome.before_state_root != expected_before_state_root:
        raise ValueError("transition before-state does not join trusted sequence")
    if attempt.before_state_root != expected_before_state_root:
        raise ValueError("attempt before-state does not join trusted sequence")
    if outcome.state_revision != expected_state_revision:
        raise ValueError("transition state revision does not join trusted sequence")
    if attempt.binding.state_revision != expected_state_revision:
        raise ValueError("attempt binding state revision does not join trusted sequence")
    if outcome.after_state_root != attempt.after_state_root:
        raise ValueError("transition after-state does not join attempt sequence")
    if outcome.terminal is FinlandStructuralReplaceTransitionTerminal.APPLIED:
        return outcome.after_state_root, expected_state_revision + 1
    if outcome.after_state_root != expected_before_state_root:
        raise ValueError("non-applied transition changed the trusted sequence root")
    return expected_before_state_root, expected_state_revision


def check_finland_structural_replace_transition_sequence(
    *,
    population: FinlandStructuralReplaceTransitionPopulation,
    attempt_population: FinlandReplaceAttemptPopulation,
    context: FinlandStructuralReplaceTransitionContext,
) -> None:
    """Validate the complete source-order wave against its trusted context."""

    if type(population) is not FinlandStructuralReplaceTransitionPopulation:
        raise TypeError("population must be exactly FinlandStructuralReplaceTransitionPopulation")
    if type(attempt_population) is not FinlandReplaceAttemptPopulation:
        raise TypeError("attempt_population must be exactly FinlandReplaceAttemptPopulation")
    if type(context) is not FinlandStructuralReplaceTransitionContext:
        raise TypeError(
            "context must be exactly FinlandStructuralReplaceTransitionContext"
        )
    if population.attempt_population_root != attempt_population.population_root:
        raise ValueError("transition sequence attempt population does not join")
    if population.affected_work_id != attempt_population.affected_work_id:
        raise ValueError("transition sequence work id does not join")
    if len(population.outcomes) != len(attempt_population.attempts):
        raise ValueError("transition sequence cardinality does not join")
    expected_root = context.before_state_root
    expected_revision = context.initial_state_revision
    for order, (outcome, attempt) in enumerate(
        zip(population.outcomes, attempt_population.attempts, strict=True)
    ):
        if outcome.attempt_order != order or attempt.attempt_order != order:
            raise ValueError("transition sequence order is not contiguous")
        expected_root, expected_revision = check_finland_structural_replace_transition_step(
            context=context,
            expected_before_state_root=expected_root,
            expected_state_revision=expected_revision,
            outcome=outcome,
            attempt=attempt,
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
            "idempotence_account_root": (
                None
                if outcome.idempotence_account is None
                else outcome.idempotence_account.account_root
            ),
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


def check_finland_structural_replace_outcome_against_attempt(
    *,
    member: "FinlandAmendmentMemberEffect",
    outcome: FinlandStructuralReplaceTransitionOutcome,
    attempt: FinlandReplaceAttemptAccount,
    affected_work_id: str,
    live_witness: "FinlandStructuralReplaceTransitionLiveWitness | None" = None,
) -> None:
    """Join one typed attempt, source member, and sealed transition outcome.

    This is the shared nonauthorizing phase-local admission/accounting check.
    It deliberately does not inspect live trees or candidate bodies; the exact
    live-witness checker owns those facts.  Consumer and E2 both invoke this
    function before accepting or mutating their own projection buffers.
    """

    from lawvm.finland.amendment_member_effect import FinlandAmendmentMemberEffect
    from lawvm.finland.structural_replace_transition import (
        FinlandStructuralReplaceTransitionLiveWitness,
    )

    if type(member) is not FinlandAmendmentMemberEffect:
        raise TypeError("member must be exactly FinlandAmendmentMemberEffect")
    if type(outcome) is not FinlandStructuralReplaceTransitionOutcome:
        raise TypeError("outcome must be exactly FinlandStructuralReplaceTransitionOutcome")
    if type(attempt) is not FinlandReplaceAttemptAccount:
        raise TypeError("attempt must be exactly FinlandReplaceAttemptAccount")
    if type(affected_work_id) is not str or not affected_work_id:
        raise TypeError("affected_work_id must be non-empty text")
    if live_witness is not None and type(live_witness) is not FinlandStructuralReplaceTransitionLiveWitness:
        raise TypeError("live_witness must be exactly FinlandStructuralReplaceTransitionLiveWitness or None")

    check_finland_structural_replace_transition_outcome(outcome)
    check_finland_replace_attempt_account(attempt)
    if attempt.attempt_order != outcome.attempt_order:
        raise ValueError("attempt order does not join outcome")
    if attempt.attempt_root != outcome.attempt_root:
        raise ValueError("attempt root does not join outcome")
    if attempt.label != member.label or outcome.label != member.label:
        raise ValueError("attempt/outcome label does not join source member")
    if attempt.member_identity != member.member_identity:
        raise ValueError("attempt member does not join source member")
    if outcome.member_identity != member.member_identity:
        raise ValueError("outcome member does not join source member")
    if attempt.member_effect_root != member.effect_root:
        raise ValueError("attempt effect does not join source member")
    if outcome.member_effect_root != member.effect_root:
        raise ValueError("outcome effect does not join source member")
    if attempt.binding.affected_work_id != affected_work_id:
        raise ValueError("attempt work id does not join the transition population")
    if attempt.binding.operation_identity != outcome.operation_identity:
        raise ValueError("attempt operation does not join outcome")
    if attempt.binding.transaction_identity != outcome.transaction_identity:
        raise ValueError("attempt transaction does not join outcome")
    expected_operation = recompute_finland_exact_prestate_operation_identity(member)
    if attempt.binding.operation_identity != expected_operation:
        raise ValueError("attempt operation does not recompute from source member")
    expected_transaction = recompute_finland_exact_prestate_transaction_identity(
        member_effect_root=member.effect_root,
        state_revision=attempt.binding.state_revision,
        prestate_snapshot_root=attempt.binding.prestate_snapshot_root,
        attempt_order=attempt.attempt_order,
    )
    if attempt.binding.transaction_identity != expected_transaction:
        raise ValueError("attempt transaction does not recompute")
    admission_root = (
        None
        if attempt.admission_attempt is None
        else attempt.admission_attempt.decision_root
    )
    if admission_root != outcome.admission_decision_root:
        raise ValueError("attempt admission does not join outcome")
    if attempt.before_state_root != outcome.before_state_root:
        raise ValueError("attempt before-state does not join outcome")
    if attempt.after_state_root != outcome.after_state_root:
        raise ValueError("attempt after-state does not join outcome")
    if attempt.candidate_after_state_root != outcome.candidate_after_state_root:
        raise ValueError("attempt candidate after-state does not join outcome")
    if attempt.idempotence_account != outcome.idempotence_account:
        raise ValueError("attempt idempotence account does not join outcome")
    if outcome.declared_target_path != attempt.binding.declared_target_path:
        raise ValueError("outcome declared target does not join attempt")
    expected_resolved_path = (
        None
        if attempt.binding.selected_candidate is None
        else attempt.binding.selected_candidate.resolved_path
    )
    if outcome.resolved_target_path != expected_resolved_path:
        raise ValueError("outcome resolved target does not join attempt")
    if outcome.state_revision != attempt.binding.state_revision:
        raise ValueError("outcome state revision does not join attempt")
    if attempt.terminal not in _ATTEMPT_TERMINALS_BY_OUTCOME[outcome.terminal]:
        raise ValueError("attempt terminal does not join outcome")
    if live_witness is not None and live_witness.attempt != attempt:
        raise ValueError("live witness attempt does not join supplied attempt")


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
    if outcome.idempotence_account is not None:
        check_finland_exact_replace_idempotence_account(outcome.idempotence_account)
        account = outcome.idempotence_account
        if account.member_identity != outcome.member_identity:
            raise ValueError("idempotence account does not join outcome member")
        if account.member_effect_root != outcome.member_effect_root:
            raise ValueError("idempotence account does not join outcome effect")
        if account.operation_identity != outcome.operation_identity:
            raise ValueError("idempotence account does not join outcome operation")
        if account.admission_decision_root != outcome.admission_decision_root:
            raise ValueError("idempotence account does not join outcome admission")
        if account.committed_prestate_root != outcome.before_state_root:
            raise ValueError("idempotence account does not join outcome prestate")
        if account.observed_after_state_root != outcome.after_state_root:
            if outcome.candidate_after_state_root != account.observed_after_state_root:
                raise ValueError("idempotence account does not join outcome after-state")
        if outcome.resolved_target_path is None:
            raise ValueError("idempotence account requires a resolved target path")
        if account.selected_target_path != outcome.resolved_target_path:
            raise ValueError("idempotence account does not join outcome path")
        if account.receipt_root != outcome.receipt_root:
            raise ValueError("idempotence account does not join outcome receipt")
        if account.audit_root != outcome.audit_root:
            raise ValueError("idempotence account does not join outcome audit")
        if account.boundary_root != outcome.boundary_root:
            raise ValueError("idempotence account does not join outcome boundary")
        if account.audit_status != outcome.audit_status:
            raise ValueError("idempotence account does not join outcome audit status")
        if account.unexplained_boundary_path_count != outcome.unexplained_boundary_path_count:
            raise ValueError("idempotence account does not join outcome boundary count")

    if outcome.terminal is FinlandStructuralReplaceTransitionTerminal.APPLIED:
        if outcome.idempotence_account is not None:
            raise ValueError("applied outcome carries idempotence evidence")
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
        if (
            outcome.idempotence_account is None
            or outcome.idempotence_account.terminal
            is not FinlandExactReplaceIdempotenceTerminal.PROVED
        ):
            raise ValueError("no_write outcome requires a proved idempotence account")
    elif outcome.terminal is FinlandStructuralReplaceTransitionTerminal.ADMISSION_ABSENT:
        if outcome.idempotence_account is not None:
            raise ValueError("admission_absent cannot carry idempotence evidence")
        if outcome.before_state_root != outcome.after_state_root:
            raise ValueError("admission_absent must prove unchanged state")
        if outcome.receipt_root is not None or outcome.audit_root is not None:
            raise ValueError("admission_absent cannot carry landed receipt/audit")
        if outcome.candidate_after_state_root is not None:
            raise ValueError("admission_absent carries candidate after evidence")
    elif outcome.terminal is FinlandStructuralReplaceTransitionTerminal.FAILED_BEFORE:
        if outcome.idempotence_account is not None:
            raise ValueError("failed_before cannot carry idempotence evidence")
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
        if (
            outcome.idempotence_account is not None
            and outcome.idempotence_account.terminal
            is not FinlandExactReplaceIdempotenceTerminal.REJECTED
        ):
            raise ValueError("failed_after idempotence account must be rejected")
    elif outcome.terminal is FinlandStructuralReplaceTransitionTerminal.UNAVAILABLE:
        if outcome.idempotence_account is not None:
            raise ValueError("unavailable cannot carry idempotence evidence")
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
