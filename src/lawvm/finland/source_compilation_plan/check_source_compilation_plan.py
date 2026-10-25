"""Independent checker for Finland amendment-vertical source-compilation plans."""


from dataclasses import dataclass
from enum import StrEnum

from lawvm.finland.compiler_source_selection.check_selection import (
    check_compiler_source_selection,
)
from lawvm.finland.source_compilation_plan.handoff_bundle import (
    FinlandSelectedFamilyProcessHandoffBundle,
)
from lawvm.finland.source_compilation_plan.inter_source_dependency import (
    FI_AMENDMENT_INSTRUCTION_W3A_V0_SOURCE_ONLY_CLOSURE,
)
from lawvm.finland.source_compilation_plan.plan_account import (
    FinlandAmendmentVerticalPlanAccount,
    FinlandAmendmentVerticalPlanOutcome,
    compute_plan_account_root,
    compute_plan_row_population_root,
)
from lawvm.finland.source_compilation_plan.plan_member import (
    FinlandAmendmentSourcePlanDisposition,
    checked_plan_membership_ref_for,
)
from lawvm.finland.source_compilation_plan.plan_subject import (
    FI_AMENDMENT_VERTICAL_COMPILATION_HORIZON_V0,
    compute_plan_subject_root,
)


class FinlandSourceCompilationPlanCheckOutcome(StrEnum):
    AGREED = "SourceCompilationPlanAgreed"
    CONTRADICTED = "SourcePlanContradicted"
    CHECK_UNAVAILABLE = "SourcePlanCheckUnavailable"


@dataclass(frozen=True, slots=True)
class FinlandSourceCompilationPlanCheckResult:
    outcome: FinlandSourceCompilationPlanCheckOutcome
    violations: tuple[str, ...]
    checked_plan_account_root: str | None
    checked_plan_row_population_root: str | None


def check_finland_source_compilation_plan(
    *,
    bundle: FinlandSelectedFamilyProcessHandoffBundle,
    plan_account: FinlandAmendmentVerticalPlanAccount,
) -> FinlandSourceCompilationPlanCheckResult:
    """Recompute selection and plan roots; refuse silent empty dependency."""
    violations: list[str] = []
    computation = bundle.selection_computation
    universe = bundle.pinned_universe

    selection_violations = check_compiler_source_selection(universe, computation)
    if selection_violations:
        violations.extend(f"selection:{v.value}" for v in selection_violations)

    selected_set = computation.selected_set
    if selected_set is None:
        if plan_account.outcome is FinlandAmendmentVerticalPlanOutcome.PRODUCED:
            violations.append("produced_plan_without_selected_set")
    else:
        if plan_account.subject.selected_set_root != selected_set.selected_set_root:
            violations.append("selected_set_root_mismatch")
        if (
            plan_account.subject.selection_decision_root
            != selected_set.selection_decision_root
        ):
            violations.append("selection_decision_root_mismatch")

    subject = plan_account.subject
    recomputed_subject = compute_plan_subject_root(
        profile_id=subject.profile_id,
        claim_root=subject.claim_root,
        selected_set_root=subject.selected_set_root,
        selection_decision_root=subject.selection_decision_root,
        selected_read_population_root=subject.selected_read_population_root,
        selected_input_population_root=subject.selected_input_population_root,
        compilation_horizon_id=subject.compilation_horizon_id,
        inter_source_dependency_account_root=(
            subject.inter_source_dependency_account_root
        ),
        policy_exclusion_population_root=subject.policy_exclusion_population_root,
        effective_policy_fingerprint=subject.effective_policy_fingerprint,
    )
    if recomputed_subject != subject.plan_subject_root:
        violations.append("plan_subject_root_mismatch")
    if subject.compilation_horizon_id != FI_AMENDMENT_VERTICAL_COMPILATION_HORIZON_V0:
        violations.append("unknown_compilation_horizon")

    inter = plan_account.inter_source
    if inter.closure_rule_id != FI_AMENDMENT_INSTRUCTION_W3A_V0_SOURCE_ONLY_CLOSURE:
        violations.append("closure_rule_id_mismatch")
    if inter.declared_nodes != () or inter.declared_edges != ():
        violations.append("nonempty_inter_source_without_nodes")
    if not inter.closure_rule_id:
        violations.append("empty_silent_dependency")
    exclusion_subjects = {row.exclusion_subject for row in inter.policy_exclusion_rows}
    if exclusion_subjects != {"base_source_role", "standalone_instrument_role"}:
        violations.append("policy_exclusion_subjects_incomplete")
    if (
        inter.policy_exclusion_population_root
        != subject.policy_exclusion_population_root
    ):
        violations.append("policy_exclusion_population_root_mismatch")
    if inter.account_root != subject.inter_source_dependency_account_root:
        violations.append("inter_source_account_root_mismatch")

    declared_ids = [r.requirement_id for r in computation.requirement_set.requirements]
    row_ids = [row.requirement_id for row in plan_account.rows]
    if row_ids != declared_ids or len(row_ids) != len(set(row_ids)):
        violations.append("plan_row_requirement_conservation")

    for row in plan_account.rows:
        expected_ref = checked_plan_membership_ref_for(
            plan_subject_root=subject.plan_subject_root,
            requirement_id=row.requirement_id,
            disposition=row.disposition,
            selected_use_root=row.selected_use_root,
            read_account_root=row.read_account_root,
            compiler_input_root=row.compiler_input_root,
        )
        if expected_ref != row.checked_plan_membership_ref:
            violations.append(f"membership_ref_mismatch:{row.requirement_id}")
        if row.disposition is FinlandAmendmentSourcePlanDisposition.COMPILE_AMENDMENT_SOURCE:
            if row.compiler_input_root != subject.selected_input_population_root:
                violations.append(
                    f"compile_row_input_root_mismatch:{row.requirement_id}"
                )

    row_pop = compute_plan_row_population_root(plan_account.rows)
    if row_pop != plan_account.checked_plan_row_population_root:
        violations.append("plan_row_population_root_mismatch")
    account_root = compute_plan_account_root(
        plan_subject_root=subject.plan_subject_root,
        checked_plan_row_population_root=row_pop,
        inter_source_account_root=inter.account_root,
        outcome=plan_account.outcome,
        policy_footing=plan_account.policy_footing,
    )
    if account_root != plan_account.checked_plan_account_root:
        violations.append("plan_account_root_mismatch")

    if violations:
        return FinlandSourceCompilationPlanCheckResult(
            outcome=FinlandSourceCompilationPlanCheckOutcome.CONTRADICTED,
            violations=tuple(violations),
            checked_plan_account_root=None,
            checked_plan_row_population_root=None,
        )
    return FinlandSourceCompilationPlanCheckResult(
        outcome=FinlandSourceCompilationPlanCheckOutcome.AGREED,
        violations=(),
        checked_plan_account_root=plan_account.checked_plan_account_root,
        checked_plan_row_population_root=plan_account.checked_plan_row_population_root,
    )
