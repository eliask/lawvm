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
    """D4-R3: C0 check + bind → I1 root equality (no literal C0==I1)."""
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


def _d4_r4_formula_subject_predicates(
    *,
    label_scope: tuple[str, ...],
    eligible_label_counts: dict[str, int],
    denominator_expression_count: int,
    denominator_residual_count: int,
    sole_muuttaa_footing: bool,
) -> list[str]:
    """D4-R4 predicates without calling producer helper."""
    violations: list[str] = []
    for label in label_scope:
        count = eligible_label_counts.get(label, 0)
        if count != 1:
            violations.append(f"eligible_terminal_not_unique:{label}:{count}")
    # Extra same-label expressions / residuals must not silently drop.
    if denominator_expression_count > len(label_scope):
        violations.append("multi_expr_without_disposition")
    if denominator_residual_count > 0:
        violations.append("residual_without_disposition")
    if not sole_muuttaa_footing:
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
    eligible_label_counts: dict[str, int] | None = None,
    denominator_expression_count: int | None = None,
    denominator_residual_count: int | None = None,
    sole_muuttaa_footing: bool | None = None,
) -> FinlandAmendmentUnitCompilationCheckResult:
    """Independent unit check (D1-R2 admission + D4 composition joins)."""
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

    row = plan_account.row_for_requirement(requirement_id)
    if row is None:
        return FinlandAmendmentUnitCompilationCheckResult(
            outcome=FinlandAmendmentUnitCompilationCheckOutcome.CONTRADICTED,
            violations=("checked_plan_row_absent",),
        )
    if row.plan_row_root not in {
        r.plan_row_root for r in plan_account.rows
    }:
        violations.append("checked_plan_row_ref_not_in_population")
    if (
        plan_check.checked_plan_row_population_root
        != plan_account.checked_plan_row_population_root
    ):
        violations.append("checked_plan_row_population_root_mismatch")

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

    if producer_account.outcome is not FinlandAmendmentUnitCompilationOutcome.PRODUCED:
        # Honest withheld/unavailable accepted when evidence matches.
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

    # D1-R2 admission against checked row (not locally reconstructed).
    if (
        producer_value.checked_plan_membership_ref
        != row.checked_plan_membership_ref
    ):
        violations.append("checked_plan_membership_ref_mismatch")
    if producer_value.selected_input_root != row.compiler_input_root:
        violations.append("selected_input_root_vs_checked_row")
    if producer_value.selected_input_root != ready.selected_input.input_root:
        violations.append("selected_input_root_vs_ready")

    label_scope = label_scope_for_profile(plan_account.subject.profile_id)
    if producer_value.label_scope != label_scope:
        violations.append("label_scope_mismatch")

    if (
        eligible_label_counts is not None
        and denominator_expression_count is not None
        and denominator_residual_count is not None
        and sole_muuttaa_footing is not None
    ):
        violations.extend(
            _d4_r4_formula_subject_predicates(
                label_scope=label_scope,
                eligible_label_counts=eligible_label_counts,
                denominator_expression_count=denominator_expression_count,
                denominator_residual_count=denominator_residual_count,
                sole_muuttaa_footing=sole_muuttaa_footing,
            )
        )
    elif any(
        x is not None
        for x in (
            eligible_label_counts,
            denominator_expression_count,
            denominator_residual_count,
            sole_muuttaa_footing,
        )
    ):
        return FinlandAmendmentUnitCompilationCheckResult(
            outcome=FinlandAmendmentUnitCompilationCheckOutcome.CHECK_UNAVAILABLE,
            violations=("d4_r4_evidence_incomplete",),
        )

    population = producer_value.member_population
    if not population.members:
        violations.append("empty_member_population_forbidden")
    else:
        # Independent member-population check (ignores producer success flags).
        try:
            check_finland_amendment_member_effect_population(population)
        except Exception as exc:  # noqa: BLE001 — surface as violation
            violations.append(f"member_population_check_failed:{type(exc).__name__}")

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

    # Coverage: every label_scope label appears in covered_labels.
    missing = tuple(
        label
        for label in label_scope
        if label not in producer_account.covered_labels
    )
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
