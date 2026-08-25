"""Independent checker for Finland Replace attempt / phase-local admission accounts.

Revalidates attempt terminals, admission decision fields, unchanged-state
proofs, sequential witness joins, and population roots from detached facts.
Must not import or call the attempt builders, target resolver, executor,
timeline, PIT, oracle, or serving route.  Checker ACCEPT is never admission
or portable authority.
"""


from lawvm.finland.exact_prestate_binding import (
    FinlandExactPrestateBindingTerminal,
)
from lawvm.finland.exact_prestate_binding_check import (
    check_finland_exact_prestate_binding,
)
from lawvm.finland.phase_local_admission import (
    FINLAND_REPLACE_ATTEMPT_ADMISSION_RULE_ID,
    FinlandPhaseLocalAdmissionDecision,
    FinlandReplaceAttemptAccount,
    FinlandReplaceAttemptPopulation,
    FinlandReplaceAttemptTerminal,
)
from lawvm.substrate.roots import leaf_hash

_ATTEMPT_DOMAIN = "fi.replace_attempt_account.v1"
_POPULATION_DOMAIN = "fi.replace_attempt_population.v1"
_ADMISSION_DOMAIN = "fi.replace_attempt_phase_local_admission.v1"

_NON_POSITIVE_EXACT_BINDING_TERMINALS = frozenset(
    {
        FinlandExactPrestateBindingTerminal.BINDING_NO_ELIGIBLE_CANDIDATE,
        FinlandExactPrestateBindingTerminal.BINDING_WITHHELD_AMBIGUOUS,
    }
)

def _require_hash(value: object, field_name: str) -> str:
    if type(value) is not str or not value.startswith("sha256:") or len(value) != 71:
        raise ValueError(f"{field_name} must be a sha256 digest")
    if any(char not in "0123456789abcdef" for char in value[7:]):
        raise ValueError(f"{field_name} must be a sha256 digest")
    return value


def recompute_finland_phase_local_admission_decision_root(
    decision: FinlandPhaseLocalAdmissionDecision,
) -> str:
    if type(decision) is not FinlandPhaseLocalAdmissionDecision:
        raise TypeError("decision must be exactly FinlandPhaseLocalAdmissionDecision")
    return leaf_hash(
        _ADMISSION_DOMAIN,
        {
            "admitted": decision.admitted,
            "rule_id": decision.rule_id,
            "reason_code": decision.reason_code,
            "required_proofs": list(decision.required_proofs),
            "mode": decision.mode,
        },
    )


def recompute_finland_replace_attempt_root(
    attempt: FinlandReplaceAttemptAccount,
) -> str:
    if type(attempt) is not FinlandReplaceAttemptAccount:
        raise TypeError("attempt must be exactly FinlandReplaceAttemptAccount")
    return leaf_hash(
        _ATTEMPT_DOMAIN,
        {
            "attempt_order": attempt.attempt_order,
            "label": attempt.label,
            "member_identity": attempt.member_identity,
            "member_effect_root": attempt.member_effect_root,
            "binding_root": attempt.binding.binding_root,
            "admission_decision_root": (
                None if attempt.admission is None else attempt.admission.decision_root
            ),
            "before_state_root": attempt.before_state_root,
            "after_state_root": attempt.after_state_root,
            "terminal": attempt.terminal.value,
            "detail": attempt.detail,
        },
    )


def recompute_finland_replace_attempt_population_root(
    population: FinlandReplaceAttemptPopulation,
) -> str:
    if type(population) is not FinlandReplaceAttemptPopulation:
        raise TypeError("population must be exactly FinlandReplaceAttemptPopulation")
    return leaf_hash(
        _POPULATION_DOMAIN,
        {
            "member_effect_population_root": population.member_effect_population_root,
            "affected_work_id": population.affected_work_id,
            "attempt_roots": [attempt.attempt_root for attempt in population.attempts],
            "coverage_total": population.coverage_total,
            "coverage_applied_or_no_write": population.coverage_applied_or_no_write,
            "coverage_residual": population.coverage_residual,
        },
    )


def check_finland_phase_local_admission_decision(
    decision: FinlandPhaseLocalAdmissionDecision,
) -> None:
    if type(decision) is not FinlandPhaseLocalAdmissionDecision:
        raise TypeError("decision must be exactly FinlandPhaseLocalAdmissionDecision")
    if decision.rule_id != FINLAND_REPLACE_ATTEMPT_ADMISSION_RULE_ID:
        raise ValueError("admission rule_id is not the Finland replace-attempt rule")
    if not decision.admitted and not decision.required_proofs:
        raise ValueError("rejected admission lacks required_proofs")
    if decision.admitted and decision.reason_code != "phase_local_admission_proofs_verified":
        raise ValueError("admitted decision has unexpected reason_code")
    recomputed = recompute_finland_phase_local_admission_decision_root(decision)
    if recomputed != decision.decision_root:
        raise ValueError("admission decision_root does not recompute")
    if (
        decision.authorizes_mutation
        or decision.replay_authorized
        or decision.grants_execution_permit
    ):
        raise ValueError("phase-local admission must remain nonauthorizing")


def check_finland_replace_attempt_account(
    attempt: FinlandReplaceAttemptAccount,
) -> None:
    if type(attempt) is not FinlandReplaceAttemptAccount:
        raise TypeError("attempt must be exactly FinlandReplaceAttemptAccount")
    check_finland_exact_prestate_binding(attempt.binding)
    _require_hash(attempt.before_state_root, "before_state_root")
    _require_hash(attempt.after_state_root, "after_state_root")

    unchanged = attempt.before_state_root == attempt.after_state_root
    if attempt.terminal is FinlandReplaceAttemptTerminal.APPLIED_CANDIDATE_SELECTED:
        if attempt.admission is None or not attempt.admission.admitted:
            raise ValueError("applied terminal lacks admitted decision")
        check_finland_phase_local_admission_decision(attempt.admission)
        if (
            attempt.binding.terminal
            is not FinlandExactPrestateBindingTerminal.BINDING_EXACTLY_ONE
        ):
            raise ValueError("applied terminal requires selected binding")
        if unchanged:
            raise ValueError("applied terminal cannot claim unchanged state")
    elif attempt.terminal is FinlandReplaceAttemptTerminal.NO_WRITE:
        if attempt.admission is None or not attempt.admission.admitted:
            raise ValueError("no_write lacks admitted decision")
        check_finland_phase_local_admission_decision(attempt.admission)
        if not unchanged:
            raise ValueError("no_write requires unchanged state commitment")
    elif attempt.terminal is FinlandReplaceAttemptTerminal.BINDING_REJECTED:
        if attempt.admission is not None:
            raise ValueError("binding_rejected must not carry admission")
        if not unchanged:
            raise ValueError("binding_rejected must prove unchanged state")
        if (
            attempt.binding.terminal not in _NON_POSITIVE_EXACT_BINDING_TERMINALS
        ):
            raise ValueError("binding_rejected terminal/binding mismatch")
    elif attempt.terminal is FinlandReplaceAttemptTerminal.ADMISSION_REJECTED:
        if attempt.admission is None or attempt.admission.admitted:
            raise ValueError("admission_rejected requires a rejected decision")
        check_finland_phase_local_admission_decision(attempt.admission)
        if not unchanged:
            raise ValueError("admission_rejected must prove unchanged state")
    elif attempt.terminal is FinlandReplaceAttemptTerminal.FAILED_BEFORE:
        if not unchanged:
            raise ValueError("failed_before must prove unchanged state")
        if attempt.admission is not None and attempt.admission.admitted:
            raise ValueError("failed_before cannot be admitted")
    elif attempt.terminal is FinlandReplaceAttemptTerminal.FAILED_AFTER_DURING_AUDIT:
        if unchanged:
            raise ValueError("failed_after cannot be relabeled no-write")
    elif attempt.terminal is FinlandReplaceAttemptTerminal.UNAVAILABLE:
        if attempt.admission is not None and attempt.admission.admitted:
            raise ValueError("unavailable cannot be admitted")
    else:
        raise ValueError(f"unknown attempt terminal {attempt.terminal!r}")

    recomputed = recompute_finland_replace_attempt_root(attempt)
    if recomputed != attempt.attempt_root:
        raise ValueError("attempt_root does not recompute from detached fields")
    if (
        attempt.authorizes_mutation
        or attempt.replay_authorized
        or attempt.grants_execution_permit
    ):
        raise ValueError("replace attempt must remain nonauthorizing")


def check_finland_replace_attempt_population(
    population: FinlandReplaceAttemptPopulation,
) -> None:
    if type(population) is not FinlandReplaceAttemptPopulation:
        raise TypeError("population must be exactly FinlandReplaceAttemptPopulation")
    _require_hash(
        population.member_effect_population_root,
        "member_effect_population_root",
    )
    if not population.attempts:
        raise ValueError("population has no attempts")
    for attempt in population.attempts:
        check_finland_replace_attempt_account(attempt)

    for index in range(1, len(population.attempts)):
        prior = population.attempts[index - 1]
        current = population.attempts[index]
        if prior.terminal is FinlandReplaceAttemptTerminal.APPLIED_CANDIDATE_SELECTED:
            if current.before_state_root != prior.after_state_root:
                raise ValueError("sequential prestate does not join prior after-state")
        elif prior.terminal is FinlandReplaceAttemptTerminal.NO_WRITE:
            if current.before_state_root != prior.before_state_root:
                raise ValueError("no_write sequential prestate drifted")

    applied = sum(
        1
        for attempt in population.attempts
        if attempt.terminal
        in {
            FinlandReplaceAttemptTerminal.APPLIED_CANDIDATE_SELECTED,
            FinlandReplaceAttemptTerminal.NO_WRITE,
        }
    )
    if applied != population.coverage_applied_or_no_write:
        raise ValueError("coverage_applied_or_no_write disagrees with terminals")
    if (
        population.coverage_applied_or_no_write + population.coverage_residual
        != population.coverage_total
    ):
        raise ValueError("population coverage is not a partition")

    recomputed = recompute_finland_replace_attempt_population_root(population)
    if recomputed != population.population_root:
        raise ValueError("population_root does not recompute from detached fields")
    if (
        population.authorizes_mutation
        or population.replay_authorized
        or population.grants_execution_permit
    ):
        raise ValueError("replace-attempt population must remain nonauthorizing")
