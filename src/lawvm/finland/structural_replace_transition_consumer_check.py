"""Independent checker for checked-transition disposition consumption."""

from dataclasses import dataclass, field
from typing import ClassVar

from lawvm.core.promotion_chain_carriers.state_snapshot import (
    ImmutableIRStateSnapshot,
)
from lawvm.core.tree_ops import resolve_required
from lawvm.finland.actual_enacted_fixed_date_plan import (
    FinlandActualEnactedFixedDatePlanMember,
    Produced,
)
from lawvm.finland.actual_enacted_fixed_date_plan_verification import (
    FinlandCheckedActualEnactedFixedDatePlan,
)
from lawvm.finland.amendment_member_effect import (
    FinlandAmendmentMemberEffect,
    FinlandAmendmentMemberEffectPopulation,
)
from lawvm.finland.compiled_exact_section_replace import (
    CompiledExactSectionReplace,
)
from lawvm.finland.compiled_exact_section_replace_verification import check_finland_compiled_replace_scope
from lawvm.finland.exact_prestate_binding import (
    FinlandPlannedExactSectionReplaceSubject,
)
from lawvm.finland.exact_replace_idempotence_check import (
    check_finland_exact_replace_idempotence_account,
)
from lawvm.finland.exact_node_replace_seal_adapter import (
    attrs_inclusive_payload_value_root,
)
from lawvm.finland.phase_local_admission import FinlandReplaceAttemptPopulation
from lawvm.finland.process_result_builder import (
    FinlandCheckedCompiledExactSectionReplace,
)
from lawvm.finland.structural_replace_transition import (
    FinlandStructuralReplaceTransitionComputation,
    FinlandStructuralReplaceTransitionContext,
    RequiredReplaceEffectUnresolved,
    TransitionApplied,
    TransitionBenignNoWrite,
    TransitionContradicted,
    TransitionRejected,
    TransitionUnavailable,
    TransitionWithheld,
)
from lawvm.finland.structural_replace_transition_check import (
    FinlandCheckedStructuralReplaceTransitionPopulation,
    FinlandStructuralReplaceTransitionAgreement,
    FinlandStructuralReplaceTransitionDisagreement,
)
from lawvm.finland.structural_replace_transition_consumer import (
    FINLAND_STRUCTURAL_REPLACE_CONSUMER_RULE_ID,
    FinlandStructuralReplaceConsumerAccount,
    FinlandStructuralReplaceConsumerBlocked,
    FinlandStructuralReplaceConsumerResult,
    FinlandStructuralReplaceDisposition,
    ReplaceBenignHeadPreserved,
    ReplaceContradictedAttempt,
    ReplaceRejectedAttempt,
    ReplaceSuccessorInput,
    ReplaceUnavailableAttempt,
    ReplaceWithheldAttempt,
)
from lawvm.substrate.canonical_json import JsonValue
from lawvm.substrate.roots import leaf_hash

_DISPOSITION_DOMAIN = "fi.structural_replace_history_ingress_disposition.v1"
_ACCOUNT_DOMAIN = "fi.structural_replace_transition_consumer_account.v2"
_BLOCKED_DOMAIN = "fi.structural_replace_transition_consumer_blocked.v1"
_CHECK_DOMAIN = "fi.structural_replace_transition_consumer_check.v1"
_CHECKED_POPULATION_DOMAIN = "fi.checked_structural_replace_transition_population.v2"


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


def _recompute_disposition_root(
    disposition: FinlandStructuralReplaceDisposition,
) -> str:
    allowed = (
        ReplaceSuccessorInput,
        ReplaceBenignHeadPreserved,
        ReplaceRejectedAttempt,
        ReplaceWithheldAttempt,
        ReplaceUnavailableAttempt,
        ReplaceContradictedAttempt,
    )
    if type(disposition) not in allowed:
        raise TypeError("disposition is outside the closed six-way union")
    extra: dict[str, JsonValue] = {}
    if type(disposition) is ReplaceSuccessorInput:
        extra = {
            "resolved_target_path": _path_json(disposition.resolved_target_path),
            "landed_section_root": disposition.landed_section.snapshot_root,
            "checked_postcondition_root": disposition.checked_postcondition_root,
        }
    elif type(disposition) is ReplaceBenignHeadPreserved:
        extra = {
            "idempotence_account_root": disposition.idempotence_account.account_root,
        }
    return leaf_hash(
        _DISPOSITION_DOMAIN,
        {
            "species": type(disposition).__name__,
            "subject_root": disposition.subject.subject_root,
            "transition_instant": disposition.transition_instant,
            "computation_root": disposition.computation_root,
            "transition_check_root": disposition.transition_check_root,
            "outcome_root": disposition.outcome_root,
            "attempt_root": disposition.attempt_root,
            "before_state_root": disposition.before_state_root,
            "after_state_root": disposition.after_state_root,
            "unresolved_root": (
                None
                if disposition.unresolved is None
                else disposition.unresolved.unresolved_root
            ),
            **extra,
        },
    )


def _recompute_account_root(
    account: FinlandStructuralReplaceConsumerAccount,
) -> str:
    return leaf_hash(
        _ACCOUNT_DOMAIN,
        {
            "checked_transition_root": account.checked_transition_root,
            "plan_value_root": account.plan_value_root,
            "plan_account_root": account.plan_account_root,
            "checked_handoff_account_root": account.checked_handoff_account_root,
            "affected_work_id": account.affected_work_id,
            "disposition_roots": [
                item.disposition_root for item in account.dispositions
            ],
            "expected_before_state_root": account.expected_before_state_root,
            "folded_state_root": account.folded_state.snapshot_root,
            "covered_target_paths": [
                _path_json(path) for path in account.covered_target_paths
            ],
            "rule_id": FINLAND_STRUCTURAL_REPLACE_CONSUMER_RULE_ID,
        },
    )


def _recompute_blocked_root(
    blocked: FinlandStructuralReplaceConsumerBlocked,
) -> str:
    return leaf_hash(
        _BLOCKED_DOMAIN,
        {
            "checked_transition_root": blocked.checked_transition_root,
            "plan_value_root": blocked.plan_value_root,
            "plan_account_root": blocked.plan_account_root,
            "checked_handoff_account_root": blocked.checked_handoff_account_root,
            "affected_work_id": blocked.affected_work_id,
            "disposition_roots": [
                item.disposition_root for item in blocked.dispositions
            ],
            "expected_before_state_root": blocked.expected_before_state_root,
            "unresolved_roots": [
                item.unresolved_root for item in blocked.unresolved_effects
            ],
            "rule_id": FINLAND_STRUCTURAL_REPLACE_CONSUMER_RULE_ID,
        },
    )


@dataclass(frozen=True, slots=True)
class FinlandStructuralReplaceConsumerAgreement:
    """Non-authorizing agreement bound to one exact consumer result."""

    result_root: str
    checked_transition_root: str
    check_root: str = field(init=False)

    authorizes_mutation: ClassVar[bool] = False
    replay_authorized: ClassVar[bool] = False
    grants_execution_permit: ClassVar[bool] = False

    def __post_init__(self) -> None:
        _require_hash(self.result_root, "result_root")
        _require_hash(self.checked_transition_root, "checked_transition_root")
        object.__setattr__(
            self,
            "check_root",
            leaf_hash(
                _CHECK_DOMAIN,
                {
                    "disposition": "agreement",
                    "result_root": self.result_root,
                    "checked_transition_root": self.checked_transition_root,
                },
            ),
        )


@dataclass(frozen=True, slots=True)
class FinlandStructuralReplaceConsumerDisagreement:
    """Typed refusal for a wrong disposition sequence or fold/block result."""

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
                _CHECK_DOMAIN,
                {
                    "disposition": "disagreement",
                    "code": self.code,
                    "path": self.path,
                    "detail": self.detail[:400],
                },
            ),
        )


FinlandStructuralReplaceConsumerCheckResult = (
    FinlandStructuralReplaceConsumerAgreement
    | FinlandStructuralReplaceConsumerDisagreement
)


def _expected_disposition_type(result: object) -> type:
    if type(result) is TransitionApplied:
        return ReplaceSuccessorInput
    if type(result) is TransitionBenignNoWrite:
        return ReplaceBenignHeadPreserved
    if type(result) is TransitionRejected:
        return ReplaceRejectedAttempt
    if type(result) is TransitionWithheld:
        return ReplaceWithheldAttempt
    if type(result) is TransitionUnavailable:
        return ReplaceUnavailableAttempt
    if type(result) is TransitionContradicted:
        return ReplaceContradictedAttempt
    raise TypeError("transition result is outside the six-way union")


def _check_successor_declared_target_relation(
    *,
    disposition: ReplaceSuccessorInput,
    computation: FinlandStructuralReplaceTransitionComputation,
) -> None:
    """Independently join selected and landed-content canonical addresses."""

    outcome = computation.result.outcome
    witness = computation.live_witness
    selected = computation.attempt.binding.selected_candidate
    declared_target = tuple(computation.subject.target.address.path)
    if (
        witness is None
        or selected is None
        or selected.resolved_path != declared_target
        or selected.declared_target_path != declared_target
        or computation.attempt.binding.declared_target_path != declared_target
        or outcome.declared_target_path != declared_target
        or outcome.resolved_target_path != declared_target
        or witness.canonical_legal_path != declared_target
        or disposition.resolved_target_path != declared_target
    ):
        raise ValueError(
            "successor selected canonical address does not equal declared target"
        )


def _check_disposition(
    *,
    order: int,
    disposition: FinlandStructuralReplaceDisposition,
    checked_population: FinlandCheckedStructuralReplaceTransitionPopulation,
) -> None:
    computation = checked_population.population.computations[order]
    agreement = checked_population.agreements[order]
    result = computation.result
    outcome = result.outcome
    expected_type = _expected_disposition_type(result)
    if type(disposition) is not expected_type:
        raise ValueError("disposition species does not join transition species")
    joins = (
        ("subject", disposition.subject, computation.subject),
        ("transition_instant", disposition.transition_instant, computation.subject.transition_instant),
        ("computation_root", disposition.computation_root, computation.computation_root),
        ("transition_check_root", disposition.transition_check_root, agreement.check_root),
        ("outcome_root", disposition.outcome_root, outcome.outcome_root),
        ("attempt_root", disposition.attempt_root, computation.attempt.attempt_root),
        ("before_state_root", disposition.before_state_root, outcome.before_state_root),
        ("after_state_root", disposition.after_state_root, outcome.after_state_root),
        ("unresolved", disposition.unresolved, result.unresolved),
    )
    for name, actual, expected in joins:
        if actual != expected:
            raise ValueError(f"disposition {name} does not join checked computation")
    if disposition.disposition_root != _recompute_disposition_root(disposition):
        raise ValueError("disposition root does not recompute")
    if type(disposition) is ReplaceSuccessorInput:
        witness = computation.live_witness
        if witness is None:
            raise ValueError("successor disposition lacks live witness")
        _check_successor_declared_target_relation(
            disposition=disposition,
            computation=computation,
        )
        landed = resolve_required(
            witness.after_snapshot.to_ir_node(),
            witness.native_mutation_path,
        )
        expected_landed = ImmutableIRStateSnapshot(exclusively_owned_root=landed)
        if disposition.landed_section != expected_landed:
            raise ValueError("successor detached content does not join postcondition")
        if (
            attrs_inclusive_payload_value_root(
                disposition.landed_section.to_ir_node()
            )
            != computation.subject.payload_value_root
        ):
            raise ValueError("successor detached content does not equal planned payload")
        if disposition.checked_postcondition_root != outcome.after_state_root:
            raise ValueError("successor postcondition root does not join outcome")
    elif type(disposition) is ReplaceBenignHeadPreserved:
        if disposition.idempotence_account != outcome.idempotence_account:
            raise ValueError("benign disposition proof does not join outcome")
        _ = check_finland_exact_replace_idempotence_account(
            disposition.idempotence_account,
            subject=computation.subject,
        )
    else:
        if type(disposition.unresolved) is not RequiredReplaceEffectUnresolved:
            raise ValueError("negative disposition lacks unresolved influence")


def _check_subject_against_upstream(
    *,
    subject: FinlandPlannedExactSectionReplaceSubject,
    planned: FinlandActualEnactedFixedDatePlanMember,
    checked_plan: FinlandCheckedActualEnactedFixedDatePlan,
    checked_handoff: FinlandCheckedCompiledExactSectionReplace,
) -> None:
    """Reconstruct the expected subject from the supplied upstream bodies."""

    if subject.plan_member != planned:
        raise ValueError("consumer computation order differs from checked plan")
    matching_occurrences = tuple(
        terminal.occurrence
        for terminal in checked_handoff.account.member_terminals
        if type(terminal) is CompiledExactSectionReplace
        and terminal.occurrence.occurrence_id == subject.plan_member.occurrence_id
        and terminal.occurrence.construction.replace_action_root
        == subject.plan_member.replace_action_root
    )
    if len(matching_occurrences) != 1:
        raise ValueError(
            "consumer subject occurrence/action does not join checked handoff"
        )
    expected = FinlandPlannedExactSectionReplaceSubject.from_checked_inputs(
        checked_plan=checked_plan,
        checked_handoff=checked_handoff,
        plan_member=subject.plan_member,
        compiled_occurrence=matching_occurrences[0],
    )
    if subject != expected:
        raise ValueError(
            "consumer subject does not join supplied checked plan and handoff"
        )


def _rederive_transition_agreement(
    *,
    computation: FinlandStructuralReplaceTransitionComputation,
    member: FinlandAmendmentMemberEffect,
    checked_plan: FinlandCheckedActualEnactedFixedDatePlan,
    checked_handoff: FinlandCheckedCompiledExactSectionReplace,
    carried_agreement: FinlandStructuralReplaceTransitionAgreement,
) -> FinlandStructuralReplaceTransitionAgreement:
    """Recheck one exact computation and bind it to the carried agreement."""

    from lawvm.finland import structural_replace_transition_check

    fresh_agreement = (
        structural_replace_transition_check
        .check_finland_structural_replace_transition_computation(
            computation=computation,
            member=member,
            checked_plan=checked_plan,
            checked_handoff=checked_handoff,
        )
    )
    if type(fresh_agreement) is FinlandStructuralReplaceTransitionDisagreement:
        raise ValueError(
            "consumer fresh transition check disagrees: "
            f"{fresh_agreement.path}: {fresh_agreement.detail}"
        )
    if type(fresh_agreement) is not FinlandStructuralReplaceTransitionAgreement:
        raise TypeError("consumer fresh transition check returned unknown species")
    if fresh_agreement != carried_agreement:
        raise ValueError(
            "consumer fresh transition agreement does not bind carried agreement"
        )
    if fresh_agreement.check_root != carried_agreement.check_root:
        raise ValueError(
            "consumer fresh transition check root does not bind carried agreement"
        )
    return fresh_agreement


def _check_consumer_or_raise(
    *,
    checked_population: FinlandCheckedStructuralReplaceTransitionPopulation,
    checked_plan: FinlandCheckedActualEnactedFixedDatePlan,
    checked_handoff: FinlandCheckedCompiledExactSectionReplace,
    attempt_population: FinlandReplaceAttemptPopulation,
    member_effect_population: FinlandAmendmentMemberEffectPopulation,
    transition_context: FinlandStructuralReplaceTransitionContext,
    initial_snapshot: ImmutableIRStateSnapshot | None,
    final_private_fold_snapshot: ImmutableIRStateSnapshot | None,
    result: FinlandStructuralReplaceConsumerResult,
) -> None:
    if type(checked_population) is not FinlandCheckedStructuralReplaceTransitionPopulation:
        raise TypeError("checked_population must be exactly typed")
    if type(result) not in {
        FinlandStructuralReplaceConsumerAccount,
        FinlandStructuralReplaceConsumerBlocked,
    }:
        raise TypeError("consumer result is outside the closed result union")
    if result.checked_population != checked_population:
        raise ValueError("consumer retained checked population does not join input")
    if result.attempt_population != attempt_population:
        raise ValueError("consumer retained attempt population does not join input")
    if checked_plan != transition_context.checked_plan:
        raise ValueError("consumer checked plan does not join context")
    _ = check_finland_compiled_replace_scope(checked_handoff.account, transition_context.scope_base)
    product = checked_plan.product
    if type(product) is not Produced:
        raise ValueError("consumer checker requires Produced checked plan")
    population = checked_population.population
    if population.attempt_population_root != attempt_population.population_root:
        raise ValueError("consumer attempt population does not join transition")
    if (
        population.member_effect_population_root
        != member_effect_population.population_root
    ):
        raise ValueError("consumer member population does not join transition")
    if initial_snapshot is None:
        raise ValueError("consumer checker requires the exact initial snapshot")
    if initial_snapshot.snapshot_root != transition_context.before_state_root:
        raise ValueError("consumer initial snapshot does not join context")
    if not (
        len(product.plan.members)
        == len(population.computations)
        == len(attempt_population.attempts)
        == len(checked_population.agreements)
    ):
        raise ValueError("consumer checked plan/computation population is incomplete")
    expected_private_root = transition_context.before_state_root
    expected_revision = transition_context.initial_state_revision
    fresh_agreements: list[FinlandStructuralReplaceTransitionAgreement] = []
    for order, (planned, computation, attempt, agreement) in enumerate(
        zip(
            product.plan.members,
            population.computations,
            attempt_population.attempts,
            checked_population.agreements,
            strict=True,
        )
    ):
        _check_subject_against_upstream(
            subject=computation.subject,
            planned=planned,
            checked_plan=checked_plan,
            checked_handoff=checked_handoff,
        )
        if computation.attempt != attempt or attempt.attempt_order != order:
            raise ValueError("consumer attempt order does not join computation")
        if (
            type(agreement) is not FinlandStructuralReplaceTransitionAgreement
            or agreement.computation_root != computation.computation_root
            or agreement.subject_root != computation.subject.subject_root
            or agreement.plan_value_root != product.plan.plan_value_root
            or agreement.plan_account_root != product.account.account_root
            or agreement.checked_handoff_account_root
            != checked_handoff.account.account_root
        ):
            raise ValueError("consumer transition agreement does not join computation")
        matching_effects = tuple(
            member
            for member in member_effect_population.members
            if member.member_reference
            == computation.subject.compiled_occurrence.source.member
        )
        if (
            len(matching_effects) != 1
            or agreement.member_effect_root != matching_effects[0].effect_root
        ):
            raise ValueError("consumer transition agreement does not join live effect")
        fresh_agreement = _rederive_transition_agreement(
            computation=computation,
            member=matching_effects[0],
            checked_plan=checked_plan,
            checked_handoff=checked_handoff,
            carried_agreement=agreement,
        )
        fresh_agreements.append(fresh_agreement)
        outcome = computation.result.outcome
        if (
            outcome.before_state_root != expected_private_root
            or outcome.state_revision != expected_revision
        ):
            raise ValueError("consumer checked private fold sequence is discontinuous")
        if type(computation.result) is TransitionApplied:
            expected_private_root = outcome.after_state_root
            expected_revision += 1
        elif outcome.after_state_root != expected_private_root:
            raise ValueError("consumer non-applied computation changed private fold")
    from lawvm.finland import structural_replace_transition_check

    fresh_checked_population = (
        structural_replace_transition_check
        .check_finland_structural_replace_transition_sequence(
            population=population,
            agreements=tuple(fresh_agreements),
            attempt_population=attempt_population,
            context=transition_context,
            checked_handoff=checked_handoff,
            member_effect_population=member_effect_population,
            initial_snapshot=initial_snapshot,
        )
    )
    if fresh_checked_population != checked_population:
        raise ValueError(
            "consumer fresh checked sequence does not bind carried population"
        )
    if fresh_checked_population.checked_root != checked_population.checked_root:
        raise ValueError(
            "consumer fresh sequence root does not bind carried checked root"
        )
    recomputed_checked_root = leaf_hash(
        _CHECKED_POPULATION_DOMAIN,
        {
            "population_root": population.population_root,
            "agreement_roots": [
                agreement.check_root for agreement in checked_population.agreements
            ],
        },
    )
    if checked_population.checked_root != recomputed_checked_root:
        raise ValueError("consumer checked transition root does not recompute")
    common_joins = (
        ("checked_transition_root", result.checked_transition_root, checked_population.checked_root),
        ("plan_value_root", result.plan_value_root, product.plan.plan_value_root),
        ("plan_account_root", result.plan_account_root, product.account.account_root),
        ("checked_handoff_account_root", result.checked_handoff_account_root, checked_handoff.account.account_root),
        ("affected_work_id", result.affected_work_id, checked_population.population.affected_work_id),
        ("expected_before_state_root", result.expected_before_state_root, transition_context.before_state_root),
    )
    for name, actual, expected in common_joins:
        if actual != expected:
            raise ValueError(f"consumer {name} does not join upstream input")
    if len(result.dispositions) != len(checked_population.population.computations):
        raise ValueError("consumer disposition count does not equal checked plan count")
    for order, disposition in enumerate(result.dispositions):
        _check_disposition(
            order=order,
            disposition=disposition,
            checked_population=checked_population,
        )
    negative = any(
        type(computation.result)
        in {
            TransitionRejected,
            TransitionWithheld,
            TransitionUnavailable,
            TransitionContradicted,
        }
        for computation in checked_population.population.computations
    )
    if negative != (type(result) is FinlandStructuralReplaceConsumerBlocked):
        raise ValueError("consumer fold/block species does not follow transition results")
    if final_private_fold_snapshot is None:
        if expected_private_root != transition_context.before_state_root:
            raise ValueError("changed private fold lacks its final immutable snapshot")
    elif final_private_fold_snapshot.snapshot_root != expected_private_root:
        raise ValueError("final private fold snapshot does not join computations")
    if type(result) is FinlandStructuralReplaceConsumerBlocked:
        blocked = result
        unresolved = tuple(
            computation.result.unresolved
            for computation in checked_population.population.computations
            if computation.result.unresolved is not None
        )
        if blocked.unresolved_effects != unresolved:
            raise ValueError("blocked consumer does not conserve unresolved effects")
        if blocked.blocked_root != _recompute_blocked_root(blocked):
            raise ValueError("blocked consumer root does not recompute")
    elif type(result) is FinlandStructuralReplaceConsumerAccount:
        account = result
        if final_private_fold_snapshot is None:
            raise ValueError("installable consumer lacks final private fold snapshot")
        if account.folded_state != final_private_fold_snapshot:
            raise ValueError("installable consumer fold does not join actual private fold")
        expected_paths = tuple(
            disposition.resolved_target_path
            for disposition in account.dispositions
            if type(disposition) is ReplaceSuccessorInput
        )
        if account.covered_target_paths != expected_paths:
            raise ValueError("consumer covered paths do not match successor inputs")
        if account.account_root != _recompute_account_root(account):
            raise ValueError("consumer account root does not recompute")
    else:
        raise TypeError("consumer result is outside the closed result union")


def check_finland_structural_replace_consumer_result(
    *,
    checked_population: FinlandCheckedStructuralReplaceTransitionPopulation,
    checked_plan: FinlandCheckedActualEnactedFixedDatePlan,
    checked_handoff: FinlandCheckedCompiledExactSectionReplace,
    attempt_population: FinlandReplaceAttemptPopulation,
    member_effect_population: FinlandAmendmentMemberEffectPopulation,
    transition_context: FinlandStructuralReplaceTransitionContext,
    initial_snapshot: ImmutableIRStateSnapshot | None,
    final_private_fold_snapshot: ImmutableIRStateSnapshot | None,
    result: FinlandStructuralReplaceConsumerResult,
) -> FinlandStructuralReplaceConsumerCheckResult:
    """Return typed agreement/disagreement for the complete consumer result."""

    try:
        _check_consumer_or_raise(
            checked_population=checked_population,
            checked_plan=checked_plan,
            checked_handoff=checked_handoff,
            attempt_population=attempt_population,
            member_effect_population=member_effect_population,
            transition_context=transition_context,
            initial_snapshot=initial_snapshot,
            final_private_fold_snapshot=final_private_fold_snapshot,
            result=result,
        )
    except (TypeError, ValueError) as error:
        return FinlandStructuralReplaceConsumerDisagreement(
            code="consumer_relation_disagreement",
            path="consumer_result",
            detail=str(error)[:400] or type(error).__name__,
        )
    if type(result) is FinlandStructuralReplaceConsumerAccount:
        result_root = result.account_root
    elif type(result) is FinlandStructuralReplaceConsumerBlocked:
        result_root = result.blocked_root
    else:
        raise TypeError("consumer result is outside the closed result union")
    return FinlandStructuralReplaceConsumerAgreement(
        result_root=result_root,
        checked_transition_root=checked_population.checked_root,
    )


__all__ = [
    "FinlandStructuralReplaceConsumerAgreement",
    "FinlandStructuralReplaceConsumerCheckResult",
    "FinlandStructuralReplaceConsumerDisagreement",
    "check_finland_structural_replace_consumer_result",
]
