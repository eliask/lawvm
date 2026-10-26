"""Independent checker for amendment whole-section Replace unit compilation."""


from dataclasses import dataclass
from enum import StrEnum

from lawvm.finland.amendment_member_effect_check import (
    check_finland_amendment_member_effect_population,
)
from lawvm.finland.amendment_source_unit.compilation_account import (
    FinlandAmendmentSourceUnitCompilationAccount,
    FinlandAmendmentUnitCompilationOutcome,
)
from lawvm.finland.amendment_source_unit.compilation_value import (
    FinlandAmendmentCompilationValue,
    compute_unit_crosswalk_root,
    label_scope_for_profile,
)
from lawvm.finland.amendment_source_unit.unit_closed_evidence import (
    FinlandAmendmentUnitClosedEvidence,
)
from lawvm.finland.compiled_exact_section_replace_verification import (
    FinlandCompiledExactSectionReplaceVerificationAgreement,
    verify_finland_compiled_exact_section_replace,
)
from lawvm.finland.compiler_source_selection.check_compiler_source_input import (
    check_selected_compiler_source_input,
)
from lawvm.finland.compiler_source_selection.compiler_source_input import (
    CompilerSourceInputComputation,
    bind_effective_policy_on_selected_compiler_source_input,
)
from lawvm.finland.compiler_source_selection.process_handoff import SelectedHandoffReady
from lawvm.finland.johtolause.source_expression_denominator import (
    SourceExpressionDenominatorAccount,
)
from lawvm.finland.source_verb import SourceVerb
from lawvm.finland.parser_denominator_eligibility import (
    EligibleExactWholeSectionReplace,
)
from lawvm.finland.source_compilation_plan.check_source_compilation_plan import (
    FinlandSourceCompilationPlanCheckOutcome,
    FinlandSourceCompilationPlanCheckResult,
)
from lawvm.finland.source_compilation_plan.plan_account import (
    FinlandAmendmentVerticalPlanAccount,
)
from lawvm.finland.source_compilation_plan.plan_member import (
    FinlandAmendmentSourcePlanDisposition,
)
from lawvm.finland.source_formula_carriage import (
    validate_finland_source_formula_occurrence_account,
)
from lawvm.core.source_witness import SourceWitness


class FinlandAmendmentUnitCompilationCheckOutcome(StrEnum):
    AGREED = "AmendmentUnitCompilationAgreed"
    CONTRADICTED = "AmendmentUnitCompilationContradicted"
    CHECK_UNAVAILABLE = "AmendmentUnitCompilationCheckUnavailable"


@dataclass(frozen=True, slots=True)
class FinlandAmendmentUnitCompilationCheckResult:
    outcome: FinlandAmendmentUnitCompilationCheckOutcome
    violations: tuple[str, ...]


def _policy_bind_ok(
    *,
    input_computation: CompilerSourceInputComputation,
    ready: SelectedHandoffReady,
    owned_bytes: bytes,
    source_witness: SourceWitness,
) -> list[str]:
    """C0 check + bind → I1 root equality (no literal C0==I1)."""
    violations: list[str] = []
    c0_violations = check_selected_compiler_source_input(
        input_computation,
        owned_bytes=owned_bytes,
        source_witness=source_witness,
    )
    if c0_violations:
        violations.extend(f"c0_input:{v.value}" for v in c0_violations)
        return violations
    if input_computation.input is None:
        violations.append("c0_input_absent")
        return violations
    fingerprint = ready.effective_profile.fingerprint_payload()
    derived = bind_effective_policy_on_selected_compiler_source_input(
        input_computation.input,
        effective_policy_fingerprint=fingerprint,
    )
    if derived.input_root != ready.selected_input.input_root:
        violations.append("policy_bound_input_root_mismatch")
    if derived.selected_use != input_computation.input.selected_use:
        violations.append("policy_bind_selected_use_drift")
    if derived.owned_bytes != input_computation.input.owned_bytes:
        violations.append("policy_bind_owned_bytes_drift")
    if derived.effective_policy_fingerprint != ready.selected_input.effective_policy_fingerprint:
        violations.append("policy_fingerprint_mismatch")
    return violations


def _expression_labels(expression) -> tuple[str, ...]:
    labels: list[str] = []
    for number in expression.draft.numbers:
        labels.append(number.number + number.suffix)
    return tuple(labels)


def _formula_subject_composition_predicates(
    *,
    label_scope: tuple[str, ...],
    closed_evidence: FinlandAmendmentUnitClosedEvidence,
) -> list[str]:
    """Eligible-terminal / expression / sole-footing predicates from closed evidence.

    Does not call the producer formula-assembly helper. Missing evidence is a
    distinct non-positive violation, not a skipped predicate.
    """
    violations: list[str] = []
    if not closed_evidence.is_complete:
        violations.append("formula_subject_closed_evidence_absent")
        return violations
    assert closed_evidence.receiving_agreement is not None
    assert closed_evidence.eligibility_agreement is not None
    receiving = closed_evidence.receiving_agreement
    eligibility = closed_evidence.eligibility_agreement
    denominator = receiving.relation.received_denominator
    if type(denominator) is not SourceExpressionDenominatorAccount:
        violations.append("receiving_denominator_absent")
        return violations

    eligible_by_label: dict[str, list[EligibleExactWholeSectionReplace]] = {
        label: [] for label in label_scope
    }
    eligible_terminals = [
        terminal
        for terminal in eligibility.account.terminals
        if type(terminal) is EligibleExactWholeSectionReplace
    ]
    for terminal in eligible_terminals:
        for label in terminal.subject.profile.target_labels:
            if label in eligible_by_label:
                eligible_by_label[label].append(terminal)

    for label in label_scope:
        count = len(eligible_by_label[label])
        if count != 1:
            violations.append(f"eligible_terminal_not_unique:{label}:{count}")
        else:
            terminal = eligible_by_label[label][0]
            matches = [
                expression
                for expression in denominator.expressions
                if expression.root == terminal.source_unit_root
                and expression.source_order == terminal.source_order
            ]
            if len(matches) != 1:
                violations.append(
                    f"eligible_terminal_expression_join_failed:{label}:{len(matches)}"
                )
            else:
                expression = matches[0]
                if set(_expression_labels(expression)) != set(
                    terminal.subject.profile.target_labels
                ):
                    violations.append(f"eligible_terminal_label_join_mismatch:{label}")
                if (
                    terminal.subject.denominator_account_root
                    != denominator.account_root
                ):
                    violations.append(
                        f"eligible_terminal_denominator_root_mismatch:{label}"
                    )
                if (
                    terminal.subject.receiving_relation_root
                    != receiving.relation_root
                ):
                    violations.append(
                        f"eligible_terminal_receiving_root_mismatch:{label}"
                    )

    # Same-label multi-expression / residual material in the full denominator.
    for label in label_scope:
        mentioning = [
            expression
            for expression in denominator.expressions
            if label in _expression_labels(expression)
        ]
        if len(mentioning) > 1:
            violations.append(f"multi_expr_without_disposition:{label}")
    if denominator.residual_count > 0:
        violations.append("residual_without_disposition")

    if len(eligible_terminals) == 1:
        terminal = eligible_terminals[0]
        matches = [
            expression
            for expression in denominator.expressions
            if expression.root == terminal.source_unit_root
            and expression.source_order == terminal.source_order
        ]
        sole_ok = (
            denominator.action_count == 1
            and denominator.expression_count == 1
            and denominator.residual_count == 0
            and denominator.unit_count == 1
            and len(denominator.overflows) == 0
            and len(matches) == 1
            and matches[0].action is SourceVerb.MUUTTAA
        )
        if not sole_ok:
            violations.append("incomplete_sole_muuttaa_footing")
    elif not eligible_terminals:
        violations.append("incomplete_sole_muuttaa_footing")

    return violations


def check_finland_amendment_whole_section_replace_compilation(
    *,
    plan_account: FinlandAmendmentVerticalPlanAccount,
    plan_check: FinlandSourceCompilationPlanCheckResult,
    ready: SelectedHandoffReady,
    input_computation: CompilerSourceInputComputation,
    owned_bytes: bytes,
    source_witness: SourceWitness,
    producer_value: FinlandAmendmentCompilationValue | None,
    producer_account: FinlandAmendmentSourceUnitCompilationAccount,
    requirement_id: str,
    closed_evidence: FinlandAmendmentUnitClosedEvidence | None = None,
) -> FinlandAmendmentUnitCompilationCheckResult:
    """Independent unit check: plan admission + closed receiving/eligibility joins."""
    violations: list[str] = []
    if type(source_witness) is not SourceWitness:
        return FinlandAmendmentUnitCompilationCheckResult(
            outcome=FinlandAmendmentUnitCompilationCheckOutcome.CHECK_UNAVAILABLE,
            violations=("source_witness_species",),
        )

    if plan_check.outcome is not FinlandSourceCompilationPlanCheckOutcome.AGREED:
        if producer_account.outcome is FinlandAmendmentUnitCompilationOutcome.PRODUCED:
            violations.append("produced_without_agreed_plan")
        return FinlandAmendmentUnitCompilationCheckResult(
            outcome=(
                FinlandAmendmentUnitCompilationCheckOutcome.CONTRADICTED
                if violations
                else FinlandAmendmentUnitCompilationCheckOutcome.CHECK_UNAVAILABLE
            ),
            violations=tuple(violations) or ("plan_check_not_agreed",),
        )

    if (
        plan_check.checked_plan_account_root
        != plan_account.checked_plan_account_root
    ):
        violations.append("checked_plan_account_root_mismatch")
    if (
        plan_check.checked_plan_row_population_root
        != plan_account.checked_plan_row_population_root
    ):
        violations.append("checked_plan_row_population_root_mismatch")

    row = plan_account.row_for_requirement(requirement_id)
    if row is None:
        return FinlandAmendmentUnitCompilationCheckResult(
            outcome=FinlandAmendmentUnitCompilationCheckOutcome.CONTRADICTED,
            violations=("checked_plan_row_absent",),
        )
    if row.plan_row_root not in {r.plan_row_root for r in plan_account.rows}:
        violations.append("checked_plan_row_ref_not_in_population")

    violations.extend(
        _policy_bind_ok(
            input_computation=input_computation,
            ready=ready,
            owned_bytes=owned_bytes,
            source_witness=source_witness,
        )
    )

    if row.disposition is not FinlandAmendmentSourcePlanDisposition.COMPILE_AMENDMENT_SOURCE:
        if producer_account.outcome is FinlandAmendmentUnitCompilationOutcome.PRODUCED:
            violations.append("produced_for_non_compile_disposition")
        return FinlandAmendmentUnitCompilationCheckResult(
            outcome=(
                FinlandAmendmentUnitCompilationCheckOutcome.CONTRADICTED
                if violations
                else FinlandAmendmentUnitCompilationCheckOutcome.AGREED
            ),
            violations=tuple(violations),
        )

    if closed_evidence is None or not closed_evidence.is_complete:
        # Missing required closed evidence is never a positive agreement.
        if producer_account.outcome is FinlandAmendmentUnitCompilationOutcome.PRODUCED:
            violations.append("produced_without_closed_evidence")
        violations.append("formula_subject_closed_evidence_absent")
        return FinlandAmendmentUnitCompilationCheckResult(
            outcome=FinlandAmendmentUnitCompilationCheckOutcome.CHECK_UNAVAILABLE
            if not violations
            or violations == ["formula_subject_closed_evidence_absent"]
            else FinlandAmendmentUnitCompilationCheckOutcome.CONTRADICTED,
            violations=tuple(dict.fromkeys(violations)),
        )

    label_scope = label_scope_for_profile(plan_account.subject.profile_id)
    violations.extend(
        _formula_subject_composition_predicates(
            label_scope=label_scope,
            closed_evidence=closed_evidence,
        )
    )

    if producer_account.outcome is not FinlandAmendmentUnitCompilationOutcome.PRODUCED:
        if producer_value is not None:
            violations.append("non_produced_account_with_value")
        return FinlandAmendmentUnitCompilationCheckResult(
            outcome=(
                FinlandAmendmentUnitCompilationCheckOutcome.CONTRADICTED
                if violations
                else FinlandAmendmentUnitCompilationCheckOutcome.AGREED
            ),
            violations=tuple(violations),
        )

    if producer_value is None:
        return FinlandAmendmentUnitCompilationCheckResult(
            outcome=FinlandAmendmentUnitCompilationCheckOutcome.CONTRADICTED,
            violations=("produced_without_value",),
        )

    if (
        producer_value.checked_plan_membership_ref
        != row.checked_plan_membership_ref
    ):
        violations.append("checked_plan_membership_ref_mismatch")
    if producer_value.selected_input_root != row.compiler_input_root:
        violations.append("selected_input_root_vs_checked_row")
    if producer_value.selected_input_root != ready.selected_input.input_root:
        violations.append("selected_input_root_vs_ready")

    if producer_value.label_scope != label_scope:
        violations.append("label_scope_mismatch")

    population = producer_value.member_population
    request = population.request
    selected_use = ready.selected_input.selected_use
    if request.affecting_work_id != selected_use.selected_amendment_id:
        violations.append("population_affecting_work_vs_ready")
    if request.affected_work_id != selected_use.work_binding_affected:
        violations.append("population_affected_work_vs_ready")

    assert closed_evidence.eligibility_agreement is not None
    for terminal in closed_evidence.eligibility_agreement.account.terminals:
        if type(terminal) is not EligibleExactWholeSectionReplace:
            continue
        if terminal.subject.affecting_work_id != selected_use.selected_amendment_id:
            violations.append("eligibility_affecting_work_vs_ready")
        if terminal.subject.affected_work_id != selected_use.work_binding_affected:
            violations.append("eligibility_affected_work_vs_ready")

    if not population.members:
        violations.append("empty_member_population_forbidden")
    else:
        try:
            check_finland_amendment_member_effect_population(population)
        except Exception as exc:  # noqa: BLE001 — surface as violation
            violations.append(f"member_population_check_failed:{type(exc).__name__}")

    if closed_evidence.formula_account is not None:
        try:
            validate_finland_source_formula_occurrence_account(
                closed_evidence.formula_account,
                request=population.request,
            )
        except Exception as exc:  # noqa: BLE001 — surface as violation
            violations.append(
                f"formula_account_validation_failed:{type(exc).__name__}"
            )
        if (
            population.formula_account is not None
            and (
                closed_evidence.formula_account.evidence_root
                != population.formula_account.evidence_root
            )
        ):
            violations.append("formula_account_vs_population_mismatch")

    verification = verify_finland_compiled_exact_section_replace(
        checked_population=population,
        product=producer_value.compiled_product,
    )
    if type(verification) is not FinlandCompiledExactSectionReplaceVerificationAgreement:
        violations.append("compiled_product_verification_disagreement")

    expected_crosswalk = compute_unit_crosswalk_root(
        member_population_root=population.population_root,
        compiled_account_root=producer_value.compiled_product.account_root,
        member_labels=tuple(m.label for m in population.members),
    )
    if expected_crosswalk != producer_value.unit_crosswalk_root:
        violations.append("unit_crosswalk_mismatch")

    actual_labels = tuple(member.label for member in population.members)
    if producer_account.covered_labels != actual_labels:
        violations.append("covered_labels_vs_population")
    missing = tuple(label for label in label_scope if label not in actual_labels)
    if missing:
        violations.append(f"coverage_incomplete:{missing!r}")

    if violations:
        return FinlandAmendmentUnitCompilationCheckResult(
            outcome=FinlandAmendmentUnitCompilationCheckOutcome.CONTRADICTED,
            violations=tuple(violations),
        )
    return FinlandAmendmentUnitCompilationCheckResult(
        outcome=FinlandAmendmentUnitCompilationCheckOutcome.AGREED,
        violations=(),
    )
