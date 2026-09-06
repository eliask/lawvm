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
    FinlandAdmissionAttemptAccount,
    FinlandAdmissionAttemptTerminal,
    FinlandPhaseLocalAdmissionDecision,
    FinlandReplaceAttemptAccount,
    FinlandReplaceAttemptPopulation,
    FinlandReplaceAttemptTerminal,
)
from lawvm.finland.exact_replace_idempotence import (
    FinlandExactReplaceIdempotenceTerminal,
)
from lawvm.finland.exact_replace_idempotence_check import (
    check_finland_exact_replace_idempotence_account,
)
from lawvm.substrate.roots import leaf_hash

_ATTEMPT_DOMAIN = "fi.replace_attempt_account.v3"
_POPULATION_DOMAIN = "fi.replace_attempt_population.v3"
_ADMISSION_DOMAIN = "fi.replace_attempt_phase_local_admission.v3"
_ADMISSION_ATTEMPT_DOMAIN = "fi.replace_admission_attempt_account.v3"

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


def _check_attempt_selected_address_against_declared_target(
    attempt: FinlandReplaceAttemptAccount,
) -> None:
    """Independently join any selected row to the complete declared address."""

    binding = attempt.binding
    declared_target = tuple(attempt.subject.target.address.path)
    if binding.declared_target_path != declared_target:
        raise ValueError("attempt binding target does not join planned subject")
    selected = binding.selected_candidate
    if selected is None:
        return
    if (
        selected.resolved_path != declared_target
        or selected.declared_target_path != declared_target
    ):
        raise ValueError(
            "attempt selected canonical address does not equal declared target"
        )


def recompute_finland_phase_local_admission_decision_root(
    decision: FinlandPhaseLocalAdmissionDecision,
) -> str:
    if type(decision) is not FinlandPhaseLocalAdmissionDecision:
        raise TypeError("decision must be exactly FinlandPhaseLocalAdmissionDecision")
    return leaf_hash(
        _ADMISSION_DOMAIN,
        {
            "subject_root": decision.subject.subject_root,
            "transition_instant": decision.subject.transition_instant,
            "terminal": decision.terminal.value,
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
            "subject_root": attempt.subject.subject_root,
            "transition_instant": attempt.subject.transition_instant,
            "attempt_order": attempt.attempt_order,
            "label": attempt.label,
            "member_identity": attempt.member_identity,
            "member_effect_root": attempt.member_effect_root,
            "binding_root": attempt.binding.binding_root,
            "admission_attempt_root": (
                None
                if attempt.admission_attempt is None
                else attempt.admission_attempt.evidence_root
            ),
            "before_state_root": attempt.before_state_root,
            "after_state_root": attempt.after_state_root,
            "candidate_after_state_root": attempt.candidate_after_state_root,
            "idempotence_account_root": (
                None
                if attempt.idempotence_account is None
                else attempt.idempotence_account.account_root
            ),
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
    if (
        not decision.admitted
        and decision.reason_code
        != f"phase_local_admission_{decision.terminal.value}"
    ):
        raise ValueError("non-admitted decision has unexpected reason_code")
    recomputed = recompute_finland_phase_local_admission_decision_root(decision)
    if recomputed != decision.decision_root:
        raise ValueError("admission decision_root does not recompute")
    if (
        decision.authorizes_mutation
        or decision.replay_authorized
        or decision.grants_execution_permit
    ):
        raise ValueError("phase-local admission must remain nonauthorizing")


def check_finland_admission_attempt_account(
    account: FinlandAdmissionAttemptAccount,
    *,
    owning_attempt: FinlandReplaceAttemptAccount,
) -> None:
    """Recompute admission evidence and join it to its checked attempt."""

    if type(account) is not FinlandAdmissionAttemptAccount:
        raise TypeError("account must be exactly FinlandAdmissionAttemptAccount")
    if type(owning_attempt) is not FinlandReplaceAttemptAccount:
        raise TypeError("owning_attempt must be exactly FinlandReplaceAttemptAccount")
    admission_joins = (
        ("subject", account.subject, owning_attempt.subject),
        ("member_identity", account.member_identity, owning_attempt.member_identity),
        ("member_effect_root", account.member_effect_root, owning_attempt.member_effect_root),
        ("binding_root", account.binding_root, owning_attempt.binding.binding_root),
        ("operation_identity", account.operation_identity, owning_attempt.binding.operation_identity),
        (
            "transaction_identity",
            account.transaction_identity,
            owning_attempt.binding.transaction_identity,
        ),
    )
    for field_name, actual, expected in admission_joins:
        if actual != expected:
            raise ValueError(f"admission attempt {field_name} does not join owning attempt")
    if account.rule_id != FINLAND_REPLACE_ATTEMPT_ADMISSION_RULE_ID:
        raise ValueError("admission attempt rule_id is not the Finland rule")
    expected_reason = (
        "phase_local_admission_proofs_verified"
        if account.terminal is FinlandAdmissionAttemptTerminal.ADMITTED
        else f"phase_local_admission_{account.terminal.value}"
    )
    if account.reason_code != expected_reason:
        raise ValueError("admission attempt terminal has an unexpected reason")
    decision = FinlandPhaseLocalAdmissionDecision(
        subject=account.subject,
        terminal=account.terminal,
        rule_id=account.rule_id,
        reason_code=account.reason_code,
        required_proofs=account.required_proofs,
        mode=account.mode,
    )
    if decision.decision_root != account.decision_root:
        raise ValueError("admission attempt decision root does not recompute")
    expected_evidence = leaf_hash(
        _ADMISSION_ATTEMPT_DOMAIN,
        {
            "subject_root": account.subject.subject_root,
            "transition_instant": account.subject.transition_instant,
            "terminal": account.terminal.value,
            "rule_id": account.rule_id,
            "mode": account.mode,
            "reason_code": account.reason_code,
            "required_proofs": list(account.required_proofs),
            "member_identity": account.member_identity,
            "member_effect_root": account.member_effect_root,
            "binding_root": account.binding_root,
            "prestate_snapshot_root": account.prestate_snapshot_root,
            "operation_identity": account.operation_identity,
            "transaction_identity": account.transaction_identity,
            "decision_root": account.decision_root,
        },
    )
    if expected_evidence != account.evidence_root:
        raise ValueError("admission attempt evidence_root does not recompute")
    if account.authorizes_mutation or account.replay_authorized:
        raise ValueError("admission attempt must remain nonauthorizing")
    if account.grants_execution_permit:
        raise ValueError("admission attempt must not grant execution permits")


def check_finland_replace_attempt_account(
    attempt: FinlandReplaceAttemptAccount,
) -> None:
    if type(attempt) is not FinlandReplaceAttemptAccount:
        raise TypeError("attempt must be exactly FinlandReplaceAttemptAccount")
    _ = check_finland_exact_prestate_binding(attempt.binding)
    _check_attempt_selected_address_against_declared_target(attempt)
    if attempt.admission_attempt is not None:
        _ = check_finland_admission_attempt_account(
            attempt.admission_attempt,
            owning_attempt=attempt,
        )
    _require_hash(attempt.before_state_root, "before_state_root")
    _require_hash(attempt.after_state_root, "after_state_root")
    if attempt.candidate_after_state_root is not None:
        _require_hash(attempt.candidate_after_state_root, "candidate_after_state_root")
    if attempt.idempotence_account is not None:
        _ = check_finland_exact_replace_idempotence_account(
            attempt.idempotence_account,
            subject=attempt.subject,
        )
        if attempt.idempotence_account.member_identity != attempt.member_identity:
            raise ValueError("idempotence account does not join attempt member")
        if attempt.idempotence_account.member_effect_root != attempt.member_effect_root:
            raise ValueError("idempotence account does not join attempt effect")
        if attempt.idempotence_account.operation_identity != attempt.binding.operation_identity:
            raise ValueError("idempotence account does not join attempt operation")
        if attempt.idempotence_account.admission_decision_root != attempt.admission_decision_root:
            raise ValueError("idempotence account does not join attempt admission decision")
        if attempt.idempotence_account.committed_prestate_root != attempt.before_state_root:
            raise ValueError("idempotence account does not join attempt prestate")
        if attempt.idempotence_account.observed_after_state_root != attempt.after_state_root:
            if attempt.candidate_after_state_root != attempt.idempotence_account.observed_after_state_root:
                raise ValueError("idempotence account does not join attempt after-state")
        selected = attempt.binding.selected_candidate
        if selected is None:
            raise ValueError("idempotence account requires a selected candidate")
        if attempt.idempotence_account.selected_candidate_root != selected.candidate_root:
            raise ValueError("idempotence account does not join selected candidate")
        if attempt.idempotence_account.selected_target_path != selected.resolved_path:
            raise ValueError("idempotence account does not join selected target path")

    unchanged = attempt.before_state_root == attempt.after_state_root
    if attempt.admission_attempt is not None and (
        attempt.admission_attempt.prestate_snapshot_root
        != attempt.before_state_root
    ):
        raise ValueError("admission attempt does not join attempt before-state")
    if attempt.terminal is FinlandReplaceAttemptTerminal.APPLIED_CANDIDATE_SELECTED:
        if attempt.idempotence_account is not None:
            raise ValueError("applied terminal carries idempotence evidence")
        if attempt.admission_decision_root is None:
            raise ValueError("applied terminal lacks admission evidence")
        if attempt.admission_reason_code != "phase_local_admission_proofs_verified":
            raise ValueError("applied terminal has unexpected admission reason")
        if not attempt.admission_required_proofs:
            raise ValueError("applied terminal lacks admission required proofs")
        if (
            attempt.binding.terminal
            is not FinlandExactPrestateBindingTerminal.BINDING_EXACTLY_ONE
        ):
            raise ValueError("applied terminal requires selected binding")
        if unchanged:
            raise ValueError("applied terminal cannot claim unchanged state")
        if attempt.candidate_after_state_root is not None:
            raise ValueError("applied terminal carries candidate after evidence")
    elif attempt.terminal is FinlandReplaceAttemptTerminal.NO_WRITE:
        if attempt.admission_decision_root is None:
            raise ValueError("no_write lacks admission evidence")
        if attempt.admission_reason_code != "phase_local_admission_proofs_verified":
            raise ValueError("no_write has unexpected admission reason")
        if not attempt.admission_required_proofs:
            raise ValueError("no_write lacks admission required proofs")
        if not unchanged:
            raise ValueError("no_write requires unchanged state commitment")
        if attempt.candidate_after_state_root is not None:
            raise ValueError("no_write carries candidate after evidence")
        if (
            attempt.idempotence_account is None
            or attempt.idempotence_account.terminal
            is not FinlandExactReplaceIdempotenceTerminal.PROVED
        ):
            raise ValueError("no_write lacks a proved exact Replace idempotence account")
    elif attempt.terminal is FinlandReplaceAttemptTerminal.BINDING_REJECTED:
        if attempt.admission_decision_root is not None:
            raise ValueError("binding_rejected must not carry admission")
        if not unchanged:
            raise ValueError("binding_rejected must prove unchanged state")
        if attempt.candidate_after_state_root is not None:
            raise ValueError("binding_rejected carries candidate after evidence")
        if (
            attempt.binding.terminal not in _NON_POSITIVE_EXACT_BINDING_TERMINALS
        ):
            raise ValueError("binding_rejected terminal/binding mismatch")
    elif attempt.terminal in {
        FinlandReplaceAttemptTerminal.ADMISSION_REJECTED,
        FinlandReplaceAttemptTerminal.ADMISSION_WITHHELD,
        FinlandReplaceAttemptTerminal.ADMISSION_UNAVAILABLE,
        FinlandReplaceAttemptTerminal.ADMISSION_CONTRADICTED,
    }:
        if attempt.admission_decision_root is None:
            raise ValueError("non-admitted attempt requires admission evidence")
        expected_reason = {
            FinlandReplaceAttemptTerminal.ADMISSION_REJECTED: (
                "phase_local_admission_rejected"
            ),
            FinlandReplaceAttemptTerminal.ADMISSION_WITHHELD: (
                "phase_local_admission_withheld"
            ),
            FinlandReplaceAttemptTerminal.ADMISSION_UNAVAILABLE: (
                "phase_local_admission_unavailable"
            ),
            FinlandReplaceAttemptTerminal.ADMISSION_CONTRADICTED: (
                "phase_local_admission_contradicted"
            ),
        }[attempt.terminal]
        if attempt.admission_reason_code != expected_reason:
            raise ValueError("non-admitted attempt has unexpected admission reason")
        if not attempt.admission_required_proofs:
            raise ValueError("non-admitted attempt lacks required proofs")
        if not unchanged:
            raise ValueError("non-admitted attempt must prove unchanged state")
        if attempt.candidate_after_state_root is not None:
            raise ValueError("non-admitted attempt carries candidate after evidence")
    elif attempt.terminal is FinlandReplaceAttemptTerminal.FAILED_BEFORE:
        if not unchanged:
            raise ValueError("failed_before must prove unchanged state")
        if attempt.admission_decision_root is not None:
            raise ValueError("failed_before cannot carry admission evidence")
        if attempt.candidate_after_state_root is not None:
            raise ValueError("failed_before carries candidate after evidence")
    elif attempt.terminal is FinlandReplaceAttemptTerminal.FAILED_AFTER_DURING_AUDIT:
        if not unchanged:
            raise ValueError("failed_after must retain committed prestate")
        if attempt.admission_decision_root is None:
            raise ValueError("failed_after lacks admission evidence")
        if (
            attempt.idempotence_account is not None
            and attempt.idempotence_account.terminal
            is not FinlandExactReplaceIdempotenceTerminal.REJECTED
        ):
            raise ValueError("failed_after idempotence evidence must be rejected")
    elif attempt.terminal is FinlandReplaceAttemptTerminal.UNAVAILABLE:
        if attempt.admission_decision_root is not None:
            raise ValueError("unavailable cannot carry admission evidence")
        if not unchanged:
            raise ValueError("unavailable must prove unchanged state")
        if attempt.candidate_after_state_root is not None:
            raise ValueError("unavailable carries candidate after evidence")
    else:
        raise ValueError(f"unknown attempt terminal {attempt.terminal!r}")
    if (
        attempt.idempotence_account is not None
        and attempt.terminal
        not in {
            FinlandReplaceAttemptTerminal.NO_WRITE,
            FinlandReplaceAttemptTerminal.FAILED_AFTER_DURING_AUDIT,
        }
    ):
        raise ValueError("only no_write or failed_after may carry idempotence evidence")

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
        _ = check_finland_replace_attempt_account(attempt)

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
