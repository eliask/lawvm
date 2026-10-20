"""Independent relation checker for plan-bound Finland structural Replace.

The checker receives the actual checked plan, checked W2A handoff, live member
effect, immutable state bodies, and alleged computation.  It never calls the
producer binder, admission evaluator, transition builder, or executor.
"""

from dataclasses import dataclass, field
from typing import ClassVar, TypeGuard

from lawvm.core.ir import IRNode
from lawvm.core.ir_helpers import structural_subtree_hash
from lawvm.core.mutation_boundary import (
    MutationBoundaryReport,
    build_mutation_boundary_report,
)
from lawvm.core.observed_write_audit import (
    ObservedWriteAudit,
    build_observed_write_audit,
)
from lawvm.core.tree_ops import resolve
from lawvm.core.promotion_chain_carriers.state_snapshot import (
    ImmutableIRStateSnapshot,
)
from lawvm.finland.actual_enacted_fixed_date_plan import (
    PlanContradicted,
    PlanUnavailable,
    Produced,
)
from lawvm.finland.actual_enacted_fixed_date_plan_verification import (
    FinlandCheckedActualEnactedFixedDatePlan,
)
from lawvm.finland.amendment_member_effect import (
    FinlandAmendmentMemberDisposition,
    FinlandAmendmentMemberEffect,
    FinlandAmendmentMemberEffectPopulation,
)
from lawvm.finland.compiled_exact_section_replace import (
    CompiledExactSectionReplace,
)
from lawvm.finland.exact_prestate_binding import (
    FINLAND_EXACT_PRESTATE_PROFILE_ID,
    FinlandExactPrestateBindingTerminal,
    FinlandPlannedExactSectionReplaceSubject,
)
from lawvm.finland.exact_prestate_binding_check import (
    check_finland_exact_prestate_binding,
    recompute_finland_exact_prestate_operation_identity,
    recompute_finland_exact_prestate_transaction_identity,
)
from lawvm.finland.exact_node_replace_seal_adapter import (
    attrs_inclusive_payload_value_root,
)
from lawvm.finland.exact_replace_idempotence_check import (
    check_finland_exact_replace_idempotence_account,
    check_finland_exact_replace_live_witness,
)
from lawvm.finland.johtolause.source_expression_population import (
    source_expression_member_root,
)
from lawvm.finland.phase_local_admission import (
    FinlandAdmissionAttemptTerminal,
    FinlandReplaceAttemptAccount,
    FinlandReplaceAttemptPopulation,
    FinlandReplaceAttemptTerminal,
)
from lawvm.finland.phase_local_admission_check import (
    check_finland_replace_attempt_account,
)
from lawvm.finland.process_result_builder import (
    FinlandCheckedCompiledExactSectionReplace,
)
from lawvm.finland.structural_replace_transition import (
    FINLAND_STRUCTURAL_REPLACE_TRANSITION_RULE_ID,
    FinlandStructuralReplaceFailureEvidence,
    FinlandStructuralReplaceRollbackDisposition,
    FinlandStructuralReplaceTransitionComputation,
    FinlandStructuralReplaceTransitionContext,
    FinlandStructuralReplaceTransitionLiveWitness,
    FinlandStructuralReplaceTransitionOutcome,
    FinlandStructuralReplaceTransitionPopulation,
    FinlandStructuralReplaceTransitionResult,
    RequiredReplaceEffectUnresolved,
    TransitionApplied,
    TransitionBenignNoWrite,
    TransitionContradicted,
    TransitionRejected,
    TransitionUnavailable,
    TransitionWithheld,
    structural_replace_audit_root,
    structural_replace_boundary_root,
    structural_replace_receipt_root,
)
from lawvm.core.write_receipt import WriteReceipt, receipt_address_string
from lawvm.substrate.canonical_json import JsonValue
from lawvm.substrate.roots import leaf_hash

_OUTCOME_DOMAIN = "fi.structural_replace_transition_outcome.v4"
_POPULATION_DOMAIN = "fi.structural_replace_transition_population.v3"
_RESULT_DOMAIN = "fi.structural_replace_transition_result.v1"
_COMPUTATION_DOMAIN = "fi.structural_replace_transition_computation.v1"
_FAILURE_DOMAIN = "fi.structural_replace_transition_failure.v1"
_UNRESOLVED_DOMAIN = "fi.required_replace_effect_unresolved.v1"
_SUBJECT_DOMAIN = "fi.planned_exact_section_replace_subject.v1"
_AGREEMENT_DOMAIN = "fi.structural_replace_transition_check.v2"
_CHECKED_POPULATION_DOMAIN = "fi.checked_structural_replace_transition_population.v2"
_WITNESS_HELPER = "finland.structural_replace_transition.replace_at_witnessed"

_UNAVAILABLE_REASONS = frozenset(
    {
        "immediate_prestate_unavailable",
        "binding_unavailable",
        "selected_target_path_unavailable",
        "native_target_mapping_unavailable",
        "compiled_replace_body_unavailable",
        "witnessed_write_unavailable",
        "after_state_snapshot_unavailable",
    }
)
_CONTRADICTED_REASONS = frozenset(
    {
        "exact_prestate_check_contradicted",
        "binding_terminal_contradicted",
        "binding_prestate_contradicted",
        "selected_target_scope_contradicted",
        "selected_target_absent",
        "selected_target_contradicted",
        "write_evidence_contradicted",
        "write_audit_or_boundary_contradicted",
        "idempotence_account_contradicted",
        "benign_proof_rejected",
        "applied_structural_frame_contradicted",
        "applied_seal_contradicted",
    }
)


def _is_produced(
    value: Produced | PlanUnavailable | PlanContradicted,
) -> TypeGuard[Produced]:
    """Narrow only after exact Produced-species admission."""

    return type(value) is Produced


def _is_positive_transition_result(
    value: FinlandStructuralReplaceTransitionResult,
) -> TypeGuard[TransitionApplied | TransitionBenignNoWrite]:
    """Narrow only after exact positive-species admission."""

    return type(value) in {TransitionApplied, TransitionBenignNoWrite}


def _require_hash(value: object, field_name: str) -> str:
    if (
        type(value) is not str
        or len(value) != 71
        or not value.startswith("sha256:")
        or any(character not in "0123456789abcdef" for character in value[7:])
    ):
        raise ValueError(f"{field_name} must be a sha256 digest")
    return value


def _path_json(
    path: tuple[tuple[str, str], ...] | None,
) -> list[list[str]] | None:
    return None if path is None else [list(step) for step in path]


def _address_projection(subject: FinlandPlannedExactSectionReplaceSubject) -> dict[str, JsonValue]:
    address = subject.target.address
    return {
        "root": address.root,
        "path": [list(step) for step in address.path],
        "ordinals": [list(pair) for pair in address.ordinals],
        "special": address.special.value if address.special is not None else None,
    }


def _plan_member_projection(
    subject: FinlandPlannedExactSectionReplaceSubject,
) -> dict[str, JsonValue]:
    member = subject.plan_member
    return {
        "member_ref": member.member_ref,
        "occurrence_id": member.occurrence_id,
        "replace_action_root": member.replace_action_root,
        "affecting_work_id": member.affecting_work_id,
        "affected_work_id": member.affected_work_id,
        "write_region": {"address": _address_projection(subject)},
        "source_member_order": member.source_member_order,
        "effective_date": member.effective_date,
    }


def _occurrence_projection(
    subject: FinlandPlannedExactSectionReplaceSubject,
) -> dict[str, JsonValue]:
    occurrence = subject.compiled_occurrence
    source = occurrence.source
    physical = source.formula_account.occurrence
    if physical is None:
        raise ValueError("planned subject lacks physical source occurrence")
    return {
        "occurrence_id": occurrence.occurrence_id,
        "source_order": source.member.source_order,
        "source_member_root": source_expression_member_root(source.member),
        "coordinate_quote_hash": source.coordinate.quote_hash,
        "formula_physical_occurrence_id": physical.physical_occurrence_id,
        "source_witness_record_leaf_hash": (
            source.formula_account.source_witness_record_leaf_hash
        ),
        "affecting_work_id": source.request.affecting_work_id,
        "affected_work_id": subject.construction.affected_work_id,
        "target": _address_projection(subject),
        "payload_value_root": subject.payload_value_root,
        "replace_action_root": subject.construction.replace_action_root,
    }


def recompute_finland_planned_exact_replace_subject_root(
    subject: FinlandPlannedExactSectionReplaceSubject,
) -> str:
    """Recompute the subject commitment without a producer helper."""

    if type(subject) is not FinlandPlannedExactSectionReplaceSubject:
        raise TypeError("subject must be exactly typed")
    return leaf_hash(
        _SUBJECT_DOMAIN,
        {
            "closed_input_root": subject.closed_input_root,
            "plan_value_root": subject.plan_value_root,
            "plan_account_root": subject.plan_account_root,
            "transition_instant": subject.transition_instant,
            "plan_member": _plan_member_projection(subject),
            "compiled_occurrence": _occurrence_projection(subject),
            "payload_snapshot_root": subject.payload_snapshot.snapshot_root,
            "payload_value_root": subject.payload_value_root,
            "profile_id": FINLAND_EXACT_PRESTATE_PROFILE_ID,
        },
    )


def recompute_finland_structural_replace_transition_outcome_root(
    outcome: FinlandStructuralReplaceTransitionOutcome,
) -> str:
    if type(outcome) is not FinlandStructuralReplaceTransitionOutcome:
        raise TypeError("outcome must be exactly typed")
    return leaf_hash(
        _OUTCOME_DOMAIN,
        {
            "attempt_order": outcome.attempt_order,
            "subject_root": outcome.subject.subject_root,
            "transition_instant": outcome.transition_instant,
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
            "exact_node_replace_postcondition_root": (
                outcome.exact_node_replace_postcondition_root
            ),
            "unexplained_boundary_path_count": (
                outcome.unexplained_boundary_path_count
            ),
            "detail": outcome.detail,
            "rule_id": FINLAND_STRUCTURAL_REPLACE_TRANSITION_RULE_ID,
        },
    )


def _recompute_unresolved_root(unresolved: RequiredReplaceEffectUnresolved) -> str:
    return leaf_hash(
        _UNRESOLVED_DOMAIN,
        {
            "subject_root": unresolved.subject_root,
            "transition_instant": unresolved.transition_instant,
            "outcome_root": unresolved.outcome_root,
            "attempt_root": unresolved.attempt_root,
            "binding_root": unresolved.binding_root,
            "reason_codes": list(unresolved.reason_codes),
            "dependency_paths": list(unresolved.dependency_paths),
            "check_root": unresolved.check_root,
        },
    )


def _recompute_failure_root(
    evidence: FinlandStructuralReplaceFailureEvidence,
) -> str:
    return leaf_hash(
        _FAILURE_DOMAIN,
        {
            "subject_root": evidence.subject.subject_root,
            "transition_instant": evidence.transition_instant,
            "failure_stage": evidence.failure_stage,
            "before_snapshot_root": (
                None
                if evidence.before_snapshot is None
                else evidence.before_snapshot.snapshot_root
            ),
            "returned_snapshot_root": (
                None
                if evidence.returned_snapshot is None
                else evidence.returned_snapshot.snapshot_root
            ),
            "candidate_snapshot_root": (
                None
                if evidence.candidate_snapshot is None
                else evidence.candidate_snapshot.snapshot_root
            ),
            "receipt_root": (
                None
                if evidence.receipt is None
                else structural_replace_receipt_root(evidence.receipt)
            ),
            "audit_root": (
                None
                if evidence.audit is None
                else structural_replace_audit_root(evidence.audit)
            ),
            "boundary_root": (
                None
                if evidence.boundary is None
                else structural_replace_boundary_root(evidence.boundary)
            ),
            "rollback_root": evidence.rollback_root,
            "rollback_disposition": evidence.rollback_disposition.value,
            "committed_receipt_count": evidence.committed_receipt_count,
            "committed_consequence_count": evidence.committed_consequence_count,
            "successor_count": evidence.successor_count,
            "detail": evidence.detail,
        },
    )


def _recompute_result_root(
    computation: FinlandStructuralReplaceTransitionComputation,
) -> str:
    result = computation.result
    return leaf_hash(
        _RESULT_DOMAIN,
        {
            "species": type(result).__name__,
            "outcome_root": result.outcome.outcome_root,
            "unresolved_root": (
                None if result.unresolved is None else result.unresolved.unresolved_root
            ),
            "reason_codes": list(result.reason_codes),
        },
    )


def _recompute_computation_root(
    computation: FinlandStructuralReplaceTransitionComputation,
) -> str:
    return leaf_hash(
        _COMPUTATION_DOMAIN,
        {
            "subject_root": computation.subject.subject_root,
            "result_root": computation.result.result_root,
            "attempt_root": computation.attempt.attempt_root,
            "before_snapshot_root": (
                None
                if computation.before_snapshot is None
                else computation.before_snapshot.snapshot_root
            ),
            "returned_snapshot_root": (
                None
                if computation.returned_snapshot is None
                else computation.returned_snapshot.snapshot_root
            ),
            "live_witness": (
                None
                if computation.live_witness is None
                else computation.live_witness.attempt_order
            ),
            "failure_evidence_root": (
                None
                if computation.failure_evidence is None
                else computation.failure_evidence.evidence_root
            ),
        },
    )


def recompute_finland_structural_replace_transition_population_root(
    population: FinlandStructuralReplaceTransitionPopulation,
) -> str:
    if type(population) is not FinlandStructuralReplaceTransitionPopulation:
        raise TypeError("population must be exactly typed")
    return leaf_hash(
        _POPULATION_DOMAIN,
        {
            "member_effect_population_root": population.member_effect_population_root,
            "attempt_population_root": population.attempt_population_root,
            "affected_work_id": population.affected_work_id,
            "computation_roots": [
                computation.computation_root
                for computation in population.computations
            ],
            "coverage_total": population.coverage_total,
            "coverage_applied_or_no_write": population.coverage_applied_or_no_write,
            "coverage_residual": population.coverage_residual,
        },
    )


@dataclass(frozen=True, slots=True)
class FinlandStructuralReplaceTransitionAgreement:
    """Non-authorizing agreement for one exact supplied computation."""

    computation_root: str
    subject_root: str
    member_effect_root: str
    plan_value_root: str
    plan_account_root: str
    checked_handoff_account_root: str
    exact_node_replace_postcondition_root: str | None
    check_root: str = field(init=False)

    authorizes_mutation: ClassVar[bool] = False
    replay_authorized: ClassVar[bool] = False
    grants_execution_permit: ClassVar[bool] = False

    def __post_init__(self) -> None:
        for name, value in (
            ("computation_root", self.computation_root),
            ("subject_root", self.subject_root),
            ("member_effect_root", self.member_effect_root),
            ("plan_value_root", self.plan_value_root),
            ("plan_account_root", self.plan_account_root),
            ("checked_handoff_account_root", self.checked_handoff_account_root),
        ):
            _require_hash(value, name)
        if self.exact_node_replace_postcondition_root is not None:
            _require_hash(
                self.exact_node_replace_postcondition_root,
                "exact_node_replace_postcondition_root",
            )
        object.__setattr__(
            self,
            "check_root",
            leaf_hash(
                _AGREEMENT_DOMAIN,
                {
                    "disposition": "agreement",
                    "computation_root": self.computation_root,
                    "subject_root": self.subject_root,
                    "member_effect_root": self.member_effect_root,
                    "plan_value_root": self.plan_value_root,
                    "plan_account_root": self.plan_account_root,
                    "checked_handoff_account_root": (
                        self.checked_handoff_account_root
                    ),
                    "exact_node_replace_postcondition_root": (
                        self.exact_node_replace_postcondition_root
                    ),
                },
            ),
        )


@dataclass(frozen=True, slots=True)
class FinlandStructuralReplaceTransitionDisagreement:
    """Typed independent-check refusal for one alleged computation."""

    code: str
    path: str
    detail: str
    check_root: str = field(init=False)

    authorizes_mutation: ClassVar[bool] = False
    replay_authorized: ClassVar[bool] = False
    grants_execution_permit: ClassVar[bool] = False

    def __post_init__(self) -> None:
        for name, value in (
            ("code", self.code),
            ("path", self.path),
            ("detail", self.detail),
        ):
            if type(value) is not str or not value.strip():
                raise TypeError(f"{name} must be non-empty text")
        object.__setattr__(
            self,
            "check_root",
            leaf_hash(
                _AGREEMENT_DOMAIN,
                {
                    "disposition": "disagreement",
                    "code": self.code,
                    "path": self.path,
                    "detail": self.detail[:400],
                },
            ),
        )


FinlandStructuralReplaceTransitionCheckResult = (
    FinlandStructuralReplaceTransitionAgreement
    | FinlandStructuralReplaceTransitionDisagreement
)


@dataclass(frozen=True, slots=True)
class FinlandCheckedStructuralReplaceTransitionPopulation:
    """Complete checked computation population for the local consumer."""

    population: FinlandStructuralReplaceTransitionPopulation
    agreements: tuple[FinlandStructuralReplaceTransitionAgreement, ...]
    checked_root: str = field(init=False)

    authorizes_mutation: ClassVar[bool] = False
    replay_authorized: ClassVar[bool] = False
    grants_execution_permit: ClassVar[bool] = False

    def __post_init__(self) -> None:
        if type(self.population) is not FinlandStructuralReplaceTransitionPopulation:
            raise TypeError("checked population body must be exactly typed")
        if type(self.agreements) is not tuple or any(
            type(item) is not FinlandStructuralReplaceTransitionAgreement
            for item in self.agreements
        ):
            raise TypeError("checked population agreements must be exactly typed")
        expected_roots = tuple(
            computation.computation_root
            for computation in self.population.computations
        )
        if tuple(item.computation_root for item in self.agreements) != expected_roots:
            raise ValueError("checked agreements do not cover computations in order")
        object.__setattr__(
            self,
            "checked_root",
            leaf_hash(
                _CHECKED_POPULATION_DOMAIN,
                {
                    "population_root": self.population.population_root,
                    "agreement_roots": [
                        item.check_root for item in self.agreements
                    ],
                },
            ),
        )


def _check_subject_against_upstream(
    *,
    subject: FinlandPlannedExactSectionReplaceSubject,
    member: FinlandAmendmentMemberEffect,
    checked_plan: FinlandCheckedActualEnactedFixedDatePlan,
    checked_handoff: FinlandCheckedCompiledExactSectionReplace,
) -> None:
    if subject.subject_root != recompute_finland_planned_exact_replace_subject_root(
        subject
    ):
        raise ValueError("subject root does not recompute")
    product = checked_plan.product
    if type(product) is not Produced:
        raise ValueError("checked plan is not Produced")
    matching_plan = tuple(
        planned
        for planned in product.plan.members
        if planned.occurrence_id == subject.plan_member.occurrence_id
        and planned.replace_action_root == subject.plan_member.replace_action_root
    )
    if matching_plan != (subject.plan_member,):
        raise ValueError("subject plan member does not join exact checked plan")
    matching_compiled = tuple(
        terminal.occurrence
        for terminal in checked_handoff.account.member_terminals
        if type(terminal) is CompiledExactSectionReplace
        and terminal.occurrence.occurrence_id == subject.plan_member.occurrence_id
        and terminal.occurrence.construction.replace_action_root
        == subject.plan_member.replace_action_root
    )
    if matching_compiled != (subject.compiled_occurrence,):
        raise ValueError("subject occurrence does not join exact checked handoff")
    if subject.closed_input_root != checked_plan.closed_input.closed_input_root:
        raise ValueError("subject closed-input root does not join checked plan")
    if subject.plan_value_root != product.plan.plan_value_root:
        raise ValueError("subject plan value root does not join checked plan")
    if subject.plan_account_root != product.account.account_root:
        raise ValueError("subject plan account root does not join checked plan")
    if subject.transition_instant != subject.plan_member.effective_date:
        raise ValueError("subject instant does not join checked plan member")
    if len(product.plan.waves) != 1:
        raise ValueError("subject checked plan does not have one exact wave")
    wave = product.plan.waves[0]
    if wave.member_refs != tuple(item.member_ref for item in product.plan.members):
        raise ValueError("subject checked wave does not preserve plan order")
    if wave.effective_dates != (subject.transition_instant,):
        raise ValueError("subject instant does not join checked wave")
    if (
        checked_plan.closed_input.law_wide_effective_date
        != subject.transition_instant
    ):
        raise ValueError("subject instant does not join closed law-wide date")
    if (
        attrs_inclusive_payload_value_root(subject.payload_snapshot.to_ir_node())
        != subject.payload_value_root
    ):
        raise ValueError("subject payload snapshot does not join compiled payload")
    if member.member_reference != subject.compiled_occurrence.source.member:
        raise ValueError("live member does not join subject source occurrence")
    if member.disposition is not FinlandAmendmentMemberDisposition.ACCEPTED:
        raise ValueError("live member is not an accepted checked effect")
    if member.replace_action_root != subject.construction.replace_action_root:
        raise ValueError("live member action does not join subject construction")
    if member.payload_value_root != subject.payload_value_root:
        raise ValueError("live member payload does not join subject construction")


def check_finland_structural_replace_transition_outcome(
    outcome: FinlandStructuralReplaceTransitionOutcome,
) -> None:
    """Check detached outcome integrity; this is not completion checking."""

    if type(outcome) is not FinlandStructuralReplaceTransitionOutcome:
        raise TypeError("outcome must be exactly typed")
    for name, value in (
        ("subject_root", outcome.subject.subject_root),
        ("member_identity", outcome.member_identity),
        ("member_effect_root", outcome.member_effect_root),
        ("attempt_root", outcome.attempt_root),
        ("operation_identity", outcome.operation_identity),
        ("transaction_identity", outcome.transaction_identity),
        ("before_state_root", outcome.before_state_root),
        ("after_state_root", outcome.after_state_root),
    ):
        _require_hash(value, name)
    if outcome.idempotence_account is not None:
        _ = check_finland_exact_replace_idempotence_account(
            outcome.idempotence_account,
            subject=outcome.subject,
        )
    if outcome.outcome_root != recompute_finland_structural_replace_transition_outcome_root(
        outcome
    ):
        raise ValueError("outcome root does not recompute")


def _check_selected_candidate_declared_target_relation(
    *,
    outcome: FinlandStructuralReplaceTransitionOutcome,
    attempt: FinlandReplaceAttemptAccount,
) -> None:
    """Independently bind selected, outcome, binding, and subject addresses."""

    declared_target = tuple(attempt.subject.target.address.path)
    if (
        outcome.subject != attempt.subject
        or outcome.declared_target_path != declared_target
        or attempt.binding.declared_target_path != declared_target
    ):
        raise ValueError("transition declared target does not join planned subject")
    selected = attempt.binding.selected_candidate
    if selected is None:
        if outcome.resolved_target_path is not None:
            raise ValueError("unselected transition carries a resolved target")
        return
    if (
        selected.declared_target_path != declared_target
        or selected.resolved_path != declared_target
        or outcome.resolved_target_path != declared_target
    ):
        raise ValueError(
            "selected candidate canonical address does not equal declared target"
        )


def check_finland_structural_replace_outcome_against_attempt(
    *,
    member: FinlandAmendmentMemberEffect,
    outcome: FinlandStructuralReplaceTransitionOutcome,
    attempt: FinlandReplaceAttemptAccount,
    affected_work_id: str,
    live_witness: FinlandStructuralReplaceTransitionLiveWitness | None = None,
) -> None:
    """Join the detached attempt and outcome without deriving an outer result."""

    _ = check_finland_structural_replace_transition_outcome(outcome)
    _check_selected_candidate_declared_target_relation(
        outcome=outcome,
        attempt=attempt,
    )
    _ = check_finland_replace_attempt_account(attempt)
    if attempt.subject != outcome.subject:
        raise ValueError("attempt subject does not join outcome")
    if attempt.attempt_order != outcome.attempt_order:
        raise ValueError("attempt order does not join outcome")
    if attempt.attempt_root != outcome.attempt_root:
        raise ValueError("attempt root does not join outcome")
    if attempt.label != member.label or outcome.label != member.label:
        raise ValueError("attempt/outcome label does not join live member")
    if attempt.member_identity != member.member_identity:
        raise ValueError("attempt identity does not join live member")
    if outcome.member_identity != member.member_identity:
        raise ValueError("outcome identity does not join live member")
    if attempt.member_effect_root != member.effect_root:
        raise ValueError("attempt effect does not join live member")
    if outcome.member_effect_root != member.effect_root:
        raise ValueError("outcome effect does not join live member")
    if attempt.binding.affected_work_id != affected_work_id:
        raise ValueError("attempt affected work does not join population")
    if outcome.operation_identity != attempt.binding.operation_identity:
        raise ValueError("outcome operation does not join binding")
    if outcome.transaction_identity != attempt.binding.transaction_identity:
        raise ValueError("outcome transaction does not join binding")
    if outcome.before_state_root != attempt.before_state_root:
        raise ValueError("outcome prestate does not join attempt")
    if outcome.after_state_root != attempt.after_state_root:
        raise ValueError("outcome poststate does not join attempt")
    if outcome.candidate_after_state_root != attempt.candidate_after_state_root:
        raise ValueError("outcome failed candidate does not join attempt")
    if outcome.idempotence_account != attempt.idempotence_account:
        raise ValueError("outcome idempotence account does not join attempt")
    if outcome.admission_decision_root != attempt.admission_decision_root:
        raise ValueError("outcome admission does not join attempt")
    if live_witness is not None and live_witness.attempt != attempt:
        raise ValueError("live witness does not join attempt")


def _expected_result_type(
    computation: FinlandStructuralReplaceTransitionComputation,
    *,
    actual_write_contradicted: bool,
) -> type:
    attempt = computation.attempt
    binding = attempt.binding
    if attempt.terminal is FinlandReplaceAttemptTerminal.APPLIED_CANDIDATE_SELECTED:
        return TransitionApplied
    if attempt.terminal is FinlandReplaceAttemptTerminal.NO_WRITE:
        return TransitionBenignNoWrite
    if attempt.terminal is FinlandReplaceAttemptTerminal.BINDING_REJECTED:
        if (
            binding.terminal
            is FinlandExactPrestateBindingTerminal.BINDING_WITHHELD_AMBIGUOUS
        ):
            return TransitionWithheld
        if (
            binding.terminal
            is FinlandExactPrestateBindingTerminal.BINDING_NO_ELIGIBLE_CANDIDATE
        ):
            return TransitionRejected
        raise ValueError("binding-rejected attempt has contradictory binding terminal")
    admission_outer = {
        FinlandReplaceAttemptTerminal.ADMISSION_REJECTED: (
            FinlandAdmissionAttemptTerminal.REJECTED,
            TransitionRejected,
        ),
        FinlandReplaceAttemptTerminal.ADMISSION_WITHHELD: (
            FinlandAdmissionAttemptTerminal.WITHHELD,
            TransitionWithheld,
        ),
        FinlandReplaceAttemptTerminal.ADMISSION_UNAVAILABLE: (
            FinlandAdmissionAttemptTerminal.UNAVAILABLE,
            TransitionUnavailable,
        ),
        FinlandReplaceAttemptTerminal.ADMISSION_CONTRADICTED: (
            FinlandAdmissionAttemptTerminal.CONTRADICTED,
            TransitionContradicted,
        ),
    }.get(attempt.terminal)
    if admission_outer is not None:
        account = attempt.admission_attempt
        expected_terminal, expected_outer = admission_outer
        if (
            account is None
            or account.terminal is not expected_terminal
        ):
            raise ValueError("non-admitted attempt does not join admission account")
        return expected_outer
    if actual_write_contradicted:
        return TransitionContradicted
    reasons = computation.result.reason_codes
    if len(reasons) != 1:
        raise ValueError("negative computation must retain one primary reason")
    reason = reasons[0]
    if reason in _UNAVAILABLE_REASONS:
        return TransitionUnavailable
    if reason in _CONTRADICTED_REASONS:
        return TransitionContradicted
    raise ValueError("negative computation reason is outside the closed relation")


def _native_path_from_checked_binding(
    computation: FinlandStructuralReplaceTransitionComputation,
) -> tuple[tuple[str, str], ...] | None:
    binding = computation.attempt.binding
    selected = binding.selected_candidate
    if selected is None or selected.resolved_path is None:
        return None
    declared_target = tuple(computation.subject.target.address.path)
    if (
        selected.resolved_path != declared_target
        or selected.declared_target_path != declared_target
        or binding.declared_target_path != declared_target
        or computation.result.outcome.declared_target_path != declared_target
        or computation.result.outcome.resolved_target_path != declared_target
    ):
        raise ValueError(
            "checked native path cannot derive from a non-declared candidate"
        )
    native: list[tuple[str, str]] = []
    for step in selected.snapshot_local_coordinate:
        label = step.label.value
        if label is None:
            label = ""
        native.append((step.kind, label))
    return tuple(native)


def _witnessed_write_structural_contradictions(
    computation: FinlandStructuralReplaceTransitionComputation,
    *,
    receipt: WriteReceipt | None,
    audit: ObservedWriteAudit | None,
    boundary: MutationBoundaryReport | None,
) -> tuple[str, ...]:
    """Reconstruct contradictions from retained receipt/audit/boundary bodies."""

    if receipt is None and audit is None and boundary is None:
        return ()
    contradictions: list[str] = []
    if receipt is None or audit is None:
        contradictions.append("actual write receipt/audit body pair")
        return tuple(contradictions)
    native_path = _native_path_from_checked_binding(computation)
    if native_path is None:
        contradictions.append("actual write without one checked native target")
        return tuple(contradictions)
    if receipt.op_id != computation.attempt.member_identity:
        contradictions.append("receipt operation identity")
    if audit.op_id != receipt.op_id:
        contradictions.append("receipt/audit operation identity")
    if receipt.helper != _WITNESS_HELPER:
        contradictions.append("receipt helper")
    if receipt.action != "replace":
        contradictions.append("receipt action")
    if receipt.bound_target_path != native_path:
        contradictions.append("receipt bound target")
    expected_landed = (
        audit.observed_changed_paths[0]
        if audit.observed_changed_paths
        else native_path
    )
    if receipt.landed_primary_path != expected_landed:
        contradictions.append("receipt landed target")
    if any(
        (
            receipt.created_paths,
            receipt.removed_paths,
            receipt.consumed_paths,
            receipt.renumbered_paths,
            receipt.placeholder_created_paths,
            receipt.placeholder_consumed_paths,
        )
    ):
        contradictions.append("receipt non-Replace footprint category")
    if receipt.replaced_paths != audit.observed_changed_paths:
        contradictions.append("receipt Replace footprint")
    if audit.receipt_declared_paths != receipt.declared_footprint:
        contradictions.append("audit declared footprint")
    if any(path[: len(native_path)] != native_path for path in audit.observed_changed_paths):
        contradictions.append("audit changed path outside bound target")
    if (
        audit.audit_status not in {"clean", "qualified"}
        or audit.undeclared_paths
        or audit.unobserved_declared_paths
        or audit.matched_rule_ids
    ):
        contradictions.append("audit status or unexplained footprint")
    if receipt.named_rule_ids or receipt.source_anchor is not None:
        contradictions.append("receipt foreign rule or source claim")
    if receipt.divergence_kind is not None:
        contradictions.append("receipt unexpected divergence classification")
    expected_hash_keys = tuple(
        sorted(receipt_address_string(path) for path in receipt.declared_footprint)
    )
    if tuple(sorted(receipt.pre_hashes)) != expected_hash_keys:
        contradictions.append("receipt pre-hash coverage")
    if tuple(sorted(receipt.post_hashes)) != expected_hash_keys:
        contradictions.append("receipt post-hash coverage")
    if boundary is not None:
        if boundary.allowed_prefixes != (native_path,):
            contradictions.append("boundary allowed target")
        if boundary.changed_paths != audit.observed_changed_paths:
            contradictions.append("boundary/audit changed paths")
        if boundary.unexplained_changed_paths:
            contradictions.append("boundary unexplained paths")
    return tuple(contradictions)


def _actual_write_contradictions(
    computation: FinlandStructuralReplaceTransitionComputation,
) -> tuple[str, ...]:
    """Reconstruct contradictions from negative-path failure evidence."""

    evidence = computation.failure_evidence
    if type(evidence) is not FinlandStructuralReplaceFailureEvidence:
        raise ValueError("negative computation lacks failure evidence")
    return _witnessed_write_structural_contradictions(
        computation,
        receipt=evidence.receipt,
        audit=evidence.audit,
        boundary=evidence.boundary,
    )


def _check_applied_write_evidence(
    computation: FinlandStructuralReplaceTransitionComputation,
) -> None:
    """Re-derive applied write evidence from retained before/after snapshots."""

    if type(computation.result) is not TransitionApplied:
        raise ValueError("applied write evidence check requires TransitionApplied")
    witness = computation.live_witness
    if witness is None:
        raise ValueError("applied computation lacks live witness")
    if computation.before_snapshot is None or computation.returned_snapshot is None:
        raise ValueError("applied computation lacks retained state snapshots")
    if witness.before_snapshot.snapshot_root != computation.before_snapshot.snapshot_root:
        raise ValueError("live witness prestate does not join computation snapshot")
    if witness.after_snapshot.snapshot_root != computation.returned_snapshot.snapshot_root:
        raise ValueError("live witness poststate does not join computation snapshot")
    outcome = computation.result.outcome
    receipt = witness.receipt
    audit = witness.audit
    boundary = witness.boundary
    if structural_replace_receipt_root(receipt) != outcome.receipt_root:
        raise ValueError("applied receipt body does not join outcome")
    if structural_replace_audit_root(audit) != outcome.audit_root:
        raise ValueError("applied audit body does not join outcome")
    if structural_replace_boundary_root(boundary) != outcome.boundary_root:
        raise ValueError("applied boundary body does not join outcome")
    if (
        computation.before_snapshot.snapshot_root != outcome.before_state_root
        or computation.returned_snapshot.snapshot_root != outcome.after_state_root
    ):
        raise ValueError("applied snapshots do not join outcome state roots")
    contradictions = list(
        _witnessed_write_structural_contradictions(
            computation,
            receipt=receipt,
            audit=audit,
            boundary=boundary,
        )
    )
    before = computation.before_snapshot.to_ir_node()
    after = computation.returned_snapshot.to_ir_node()
    expected_audit = build_observed_write_audit(before, after, receipt)
    if expected_audit != audit:
        contradictions.append("applied write audit")
    native_path = receipt.bound_target_path
    if native_path is None:
        contradictions.append("applied write receipt bound target")
    else:
        expected_boundary = build_mutation_boundary_report(
            before,
            after,
            (native_path,),
        )
        if expected_boundary != boundary:
            contradictions.append("applied tree boundary")
    contradictions.extend(
        _candidate_receipt_hash_value_contradictions(
            before=before,
            candidate=after,
            receipt=receipt,
        )
    )
    if contradictions:
        detail = ", ".join(dict.fromkeys(contradictions))
        raise ValueError(
            f"applied write evidence contradicts retained snapshots: {detail}"
        )


def _candidate_receipt_hash_value_contradictions(
    *,
    before: IRNode,
    candidate: IRNode,
    receipt: WriteReceipt,
) -> tuple[str, ...]:
    """Re-derive retained receipt hash values from the candidate write trees."""

    if type(receipt) is not WriteReceipt:
        raise TypeError("receipt must be exactly WriteReceipt")
    contradictions: list[str] = []
    for path in receipt.declared_footprint:
        address = receipt_address_string(path)
        before_node = resolve(before, path)
        after_node = resolve(candidate, path)
        if before_node is None or after_node is None:
            continue
        if (
            address in receipt.pre_hashes
            and receipt.pre_hashes[address] != structural_subtree_hash(before_node)
        ):
            contradictions.append("candidate receipt pre-hash")
        if (
            address in receipt.post_hashes
            and receipt.post_hashes[address] != structural_subtree_hash(after_node)
        ):
            contradictions.append("candidate receipt post-hash")
    return tuple(dict.fromkeys(contradictions))


def _check_failure_evidence(
    computation: FinlandStructuralReplaceTransitionComputation,
) -> bool:
    evidence = computation.failure_evidence
    if type(evidence) is not FinlandStructuralReplaceFailureEvidence:
        raise ValueError("negative computation lacks failure evidence")
    if (
        evidence.subject != computation.subject
        or evidence.transition_instant != computation.subject.transition_instant
    ):
        raise ValueError("failure evidence does not join planned subject")
    if evidence.evidence_root != _recompute_failure_root(evidence):
        raise ValueError("failure evidence root does not recompute")
    if (
        evidence.committed_receipt_count,
        evidence.committed_consequence_count,
        evidence.successor_count,
    ) != (0, 0, 0):
        raise ValueError("failure evidence does not prove zero committed outputs")
    if (
        evidence.rollback_disposition
        is not FinlandStructuralReplaceRollbackDisposition.ROLLED_BACK_NO_COMMITTED_OUTPUTS
    ):
        raise ValueError("failure evidence does not carry the closed rollback disposition")
    outcome = computation.result.outcome
    if evidence.before_snapshot is None:
        if outcome.before_state_root != "sha256:" + ("00" * 32):
            raise ValueError("missing prestate snapshot carries a fabricated root")
    else:
        if evidence.before_snapshot.snapshot_root != outcome.before_state_root:
            raise ValueError("failure prestate snapshot does not join outcome")
        if (
            evidence.returned_snapshot is None
            or evidence.returned_snapshot.snapshot_root
            != evidence.before_snapshot.snapshot_root
            or evidence.rollback_root != evidence.before_snapshot.snapshot_root
        ):
            raise ValueError("failure does not return the exact immutable prestate")
    if evidence.candidate_snapshot is None:
        if outcome.candidate_after_state_root is not None:
            raise ValueError("outcome claims an unretained failed candidate")
    elif evidence.candidate_snapshot.snapshot_root != outcome.candidate_after_state_root:
        raise ValueError("failed candidate snapshot does not join outcome")
    if evidence.receipt is not None:
        if structural_replace_receipt_root(evidence.receipt) != outcome.receipt_root:
            raise ValueError("failed receipt body does not join outcome")
    if evidence.audit is not None:
        if structural_replace_audit_root(evidence.audit) != outcome.audit_root:
            raise ValueError("failed audit body does not join outcome")
    if evidence.boundary is not None:
        if structural_replace_boundary_root(evidence.boundary) != outcome.boundary_root:
            raise ValueError("failed boundary body does not join outcome")
    contradictions = list(_actual_write_contradictions(computation))
    if (
        evidence.before_snapshot is not None
        and evidence.candidate_snapshot is not None
        and evidence.receipt is not None
        and evidence.audit is not None
    ):
        before = evidence.before_snapshot.to_ir_node()
        candidate = evidence.candidate_snapshot.to_ir_node()
        expected_audit = build_observed_write_audit(
            before,
            candidate,
            evidence.receipt,
        )
        if expected_audit != evidence.audit:
            contradictions.append("candidate write audit")
        if evidence.boundary is not None:
            native_path = evidence.receipt.bound_target_path
            if native_path is None:
                contradictions.append("candidate write receipt bound target")
            else:
                expected_boundary = build_mutation_boundary_report(
                    before,
                    candidate,
                    (native_path,),
                )
                if expected_boundary != evidence.boundary:
                    contradictions.append("candidate tree boundary")
        contradictions.extend(
            _candidate_receipt_hash_value_contradictions(
                before=before,
                candidate=candidate,
                receipt=evidence.receipt,
            )
        )
    return bool(contradictions)


def _check_computation_or_raise(
    *,
    computation: FinlandStructuralReplaceTransitionComputation,
    member: FinlandAmendmentMemberEffect,
    checked_plan: FinlandCheckedActualEnactedFixedDatePlan,
    checked_handoff: FinlandCheckedCompiledExactSectionReplace,
) -> None:
    if type(computation) is not FinlandStructuralReplaceTransitionComputation:
        raise TypeError("computation must be exactly typed")
    if type(member) is not FinlandAmendmentMemberEffect:
        raise TypeError("member must be exactly typed")
    if type(checked_plan) is not FinlandCheckedActualEnactedFixedDatePlan:
        raise TypeError("checked_plan must be exactly typed")
    if type(checked_handoff) is not FinlandCheckedCompiledExactSectionReplace:
        raise TypeError("checked_handoff must be exactly typed")
    _check_subject_against_upstream(
        subject=computation.subject,
        member=member,
        checked_plan=checked_plan,
        checked_handoff=checked_handoff,
    )
    outcome = computation.result.outcome
    attempt = computation.attempt
    _ = check_finland_structural_replace_outcome_against_attempt(
        member=member,
        outcome=outcome,
        attempt=attempt,
        affected_work_id=computation.subject.plan_member.affected_work_id,
        live_witness=computation.live_witness,
    )
    if (
        attempt.admission_attempt is not None
        and attempt.admission_attempt.terminal
        is not FinlandAdmissionAttemptTerminal.ADMITTED
    ):
        raise ValueError(
            "non-admitted account contradicts the independently checked "
            "subject, member, and exact binding"
        )
    if attempt.binding.attempt_order != outcome.attempt_order:
        raise ValueError("binding order does not join computation")
    expected_operation = recompute_finland_exact_prestate_operation_identity(
        computation.subject
    )
    if outcome.operation_identity != expected_operation:
        raise ValueError("operation identity does not join planned subject")
    expected_transaction = recompute_finland_exact_prestate_transaction_identity(
        subject=computation.subject,
        state_revision=outcome.state_revision,
        prestate_snapshot_root=outcome.before_state_root,
        attempt_order=outcome.attempt_order,
    )
    if outcome.transaction_identity != expected_transaction:
        raise ValueError("transaction identity does not join planned prestate")
    _ = check_finland_exact_prestate_binding(
        attempt.binding,
        prestate_snapshot=computation.before_snapshot,
        planning_envelope=attempt.binding.planning_envelope,
    )
    actual_write_contradicted = False
    if not _is_positive_transition_result(computation.result):
        actual_write_contradicted = _check_failure_evidence(computation)
    expected_type = _expected_result_type(
        computation,
        actual_write_contradicted=actual_write_contradicted,
    )
    if type(computation.result) is not expected_type:
        raise ValueError("outer result violates transition precedence")
    if computation.result.result_root != _recompute_result_root(computation):
        raise ValueError("transition result root does not recompute")
    if computation.result.unresolved is not None:
        unresolved = computation.result.unresolved
        if unresolved.unresolved_root != _recompute_unresolved_root(unresolved):
            raise ValueError("required-effect unresolved root does not recompute")
        if unresolved.subject_root != computation.subject.subject_root:
            raise ValueError("required-effect residual does not join subject")
        if unresolved.subject != computation.subject:
            raise ValueError("required-effect residual subject body does not join computation")
        if unresolved.attempt_root != attempt.attempt_root:
            raise ValueError("required-effect residual does not join attempt")
        if unresolved.binding_root != attempt.binding.binding_root:
            raise ValueError("required-effect residual does not join binding")
    if _is_positive_transition_result(computation.result):
        positive_result = computation.result
        witness = computation.live_witness
        if witness is None or computation.before_snapshot is None:
            raise ValueError("positive computation lacks live bodies")
        if computation.returned_snapshot is None:
            raise ValueError("positive computation lacks returned snapshot")
        _ = check_finland_exact_replace_live_witness(
            subject=computation.subject,
            member=member,
            result=positive_result,
            before_tree=computation.before_snapshot.to_ir_node(),
            after_tree=computation.returned_snapshot.to_ir_node(),
            live_witness=witness,
        )
        if type(computation.result) is TransitionApplied:
            _check_applied_write_evidence(computation)
        if type(computation.result) is TransitionBenignNoWrite:
            account = outcome.idempotence_account
            if account is None:
                raise ValueError("benign result lacks idempotence account")
            _ = check_finland_exact_replace_idempotence_account(
                account,
                subject=computation.subject,
            )
    if computation.computation_root != _recompute_computation_root(computation):
        raise ValueError("computation root does not recompute")


def check_finland_structural_replace_transition_computation(
    *,
    computation: FinlandStructuralReplaceTransitionComputation,
    member: FinlandAmendmentMemberEffect,
    checked_plan: FinlandCheckedActualEnactedFixedDatePlan,
    checked_handoff: FinlandCheckedCompiledExactSectionReplace,
) -> FinlandStructuralReplaceTransitionCheckResult:
    """Return typed agreement/disagreement for the exact supplied relation."""

    try:
        _check_computation_or_raise(
            computation=computation,
            member=member,
            checked_plan=checked_plan,
            checked_handoff=checked_handoff,
        )
    except (TypeError, ValueError) as error:
        return FinlandStructuralReplaceTransitionDisagreement(
            code="transition_relation_disagreement",
            path="computation",
            detail=str(error)[:400] or type(error).__name__,
        )
    product = checked_plan.product
    if not _is_produced(product):
        raise TypeError("checked plan changed species during transition check")
    return FinlandStructuralReplaceTransitionAgreement(
        computation_root=computation.computation_root,
        subject_root=computation.subject.subject_root,
        member_effect_root=member.effect_root,
        plan_value_root=product.plan.plan_value_root,
        plan_account_root=product.account.account_root,
        checked_handoff_account_root=checked_handoff.account.account_root,
        exact_node_replace_postcondition_root=(
            computation.result.outcome.exact_node_replace_postcondition_root
        ),
    )


def check_finland_structural_replace_transition_step(
    *,
    context: FinlandStructuralReplaceTransitionContext,
    expected_before_state_root: str,
    expected_state_revision: int,
    computation: FinlandStructuralReplaceTransitionComputation,
) -> tuple[str, int]:
    """Check one plan-order step and return its only permitted successor."""

    outcome = computation.result.outcome
    if outcome.before_state_root != expected_before_state_root:
        raise ValueError("transition prestate does not join checked sequence")
    if outcome.state_revision != expected_state_revision:
        raise ValueError("transition revision does not join checked sequence")
    if type(computation.result) is TransitionApplied:
        return outcome.after_state_root, expected_state_revision + 1
    if outcome.after_state_root != expected_before_state_root:
        raise ValueError("non-applied transition changed the checked fold")
    return expected_before_state_root, expected_state_revision


def check_finland_structural_replace_transition_sequence(
    *,
    population: FinlandStructuralReplaceTransitionPopulation,
    agreements: tuple[FinlandStructuralReplaceTransitionAgreement, ...],
    attempt_population: FinlandReplaceAttemptPopulation,
    context: FinlandStructuralReplaceTransitionContext,
    checked_handoff: FinlandCheckedCompiledExactSectionReplace,
    member_effect_population: FinlandAmendmentMemberEffectPopulation,
    initial_snapshot: ImmutableIRStateSnapshot | None,
) -> FinlandCheckedStructuralReplaceTransitionPopulation:
    """Check plan/computation bijection, complete relations, and fold sequence."""

    if population.attempt_population_root != attempt_population.population_root:
        raise ValueError("attempt population does not join transition population")
    if context.before_state_root != (
        initial_snapshot.snapshot_root
        if initial_snapshot is not None
        else context.before_state_root
    ):
        raise ValueError("initial immutable snapshot does not join context")
    product = context.checked_plan.product
    if type(product) is not Produced:
        raise ValueError("sequence requires a Produced checked plan")
    if len(population.computations) != len(product.plan.members):
        raise ValueError("computation count does not equal checked plan count")
    if len(attempt_population.attempts) != len(population.computations):
        raise ValueError("attempt count does not equal computation count")
    if len(agreements) != len(population.computations):
        raise ValueError("agreement count does not equal computation count")
    expected_root = context.before_state_root
    expected_revision = context.initial_state_revision
    checked_agreements: list[FinlandStructuralReplaceTransitionAgreement] = []
    for order, (planned, computation, attempt, agreement) in enumerate(
        zip(
            product.plan.members,
            population.computations,
            attempt_population.attempts,
            agreements,
            strict=True,
        )
    ):
        if computation.subject.plan_member != planned:
            raise ValueError("computation subject order differs from checked plan")
        if computation.attempt != attempt or attempt.attempt_order != order:
            raise ValueError("computation/attempt order is not exact")
        matching_members = tuple(
            member
            for member in member_effect_population.members
            if member.member_reference
            == computation.subject.compiled_occurrence.source.member
            and member.replace_action_root
            == computation.subject.construction.replace_action_root
        )
        if len(matching_members) != 1:
            raise ValueError("sequence live-member join is not unique")
        if (
            type(agreement) is not FinlandStructuralReplaceTransitionAgreement
            or agreement.computation_root != computation.computation_root
            or agreement.subject_root != computation.subject.subject_root
            or agreement.member_effect_root != matching_members[0].effect_root
            or agreement.plan_value_root != product.plan.plan_value_root
            or agreement.plan_account_root != product.account.account_root
            or agreement.checked_handoff_account_root
            != checked_handoff.account.account_root
            or agreement.exact_node_replace_postcondition_root
            != computation.result.outcome.exact_node_replace_postcondition_root
        ):
            raise ValueError("prior computation agreement does not join sequence")
        checked_agreements.append(agreement)
        expected_root, expected_revision = check_finland_structural_replace_transition_step(
            context=context,
            expected_before_state_root=expected_root,
            expected_state_revision=expected_revision,
            computation=computation,
        )
    _ = check_finland_structural_replace_transition_population(population)
    return FinlandCheckedStructuralReplaceTransitionPopulation(
        population=population,
        agreements=tuple(checked_agreements),
    )


def check_finland_structural_replace_transition_population(
    population: FinlandStructuralReplaceTransitionPopulation,
) -> None:
    """Check detached population/root integrity as subordinate evidence."""

    if type(population) is not FinlandStructuralReplaceTransitionPopulation:
        raise TypeError("population must be exactly typed")
    if not population.computations:
        raise ValueError("transition population is empty")
    for computation in population.computations:
        _ = check_finland_structural_replace_transition_outcome(
            computation.result.outcome
        )
        if computation.result.result_root != _recompute_result_root(computation):
            raise ValueError("transition result root does not recompute")
        if computation.computation_root != _recompute_computation_root(computation):
            raise ValueError("transition computation root does not recompute")
    positive = sum(
        1
        for computation in population.computations
        if type(computation.result) in {TransitionApplied, TransitionBenignNoWrite}
    )
    if positive != population.coverage_applied_or_no_write:
        raise ValueError("positive coverage does not match result species")
    if (
        population.coverage_applied_or_no_write + population.coverage_residual
        != population.coverage_total
        or population.coverage_total != len(population.computations)
    ):
        raise ValueError("transition coverage is not a complete partition")
    if population.population_root != recompute_finland_structural_replace_transition_population_root(
        population
    ):
        raise ValueError("transition population root does not recompute")


__all__ = [
    "FinlandCheckedStructuralReplaceTransitionPopulation",
    "FinlandStructuralReplaceTransitionAgreement",
    "FinlandStructuralReplaceTransitionCheckResult",
    "FinlandStructuralReplaceTransitionDisagreement",
    "check_finland_structural_replace_outcome_against_attempt",
    "check_finland_structural_replace_transition_computation",
    "check_finland_structural_replace_transition_outcome",
    "check_finland_structural_replace_transition_population",
    "check_finland_structural_replace_transition_sequence",
    "check_finland_structural_replace_transition_step",
    "recompute_finland_planned_exact_replace_subject_root",
    "recompute_finland_structural_replace_transition_outcome_root",
    "recompute_finland_structural_replace_transition_population_root",
]
