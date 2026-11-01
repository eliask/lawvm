"""Independent checker for Finland amendment-vertical source-compilation plans."""


from dataclasses import dataclass
from enum import StrEnum

from lawvm.finland.compiler_source_selection.check_compiler_source_input import (
    check_selected_compiler_source_input,
)
from lawvm.finland.compiler_source_selection.check_selection import (
    check_compiler_source_selection,
)
from lawvm.finland.compiler_source_selection.compiler_source_input import (
    bind_effective_policy_on_selected_compiler_source_input,
)
from lawvm.finland.compiler_source_selection.process_handoff import (
    SelectedCompilationAttemptBinding,
    SelectedHandoffReady,
)
from lawvm.finland.compiler_source_selection.selected_read import primary_selected_use
from lawvm.finland.source_compilation_plan.handoff_bundle import (
    FinlandSelectedFamilyProcessHandoffBundle,
)
from lawvm.finland.source_compilation_plan.inter_source_dependency import (
    FI_AMENDMENT_INSTRUCTION_W3A_V0_SOURCE_ONLY_CLOSURE,
    build_source_only_inter_source_dependency_account,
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
    compute_claim_root,
    compute_plan_subject_root,
)
from lawvm.core.source_witness import SourceWitness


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


def _fingerprint_str(ready: SelectedHandoffReady | None, binding: SelectedCompilationAttemptBinding) -> str | None:
    profile = None if ready is None else ready.effective_profile
    if profile is None:
        profile = binding.effective_profile
    if profile is None:
        return None
    items = sorted((str(k), str(v)) for k, v in profile.fingerprint_payload().items())
    return ",".join(f"{k}={v}" for k, v in items)


def check_finland_source_compilation_plan(
    *,
    bundle: FinlandSelectedFamilyProcessHandoffBundle,
    plan_account: FinlandAmendmentVerticalPlanAccount,
    binding: SelectedCompilationAttemptBinding,
    ready: SelectedHandoffReady | None = None,
) -> FinlandSourceCompilationPlanCheckResult:
    """Bind claim/profile, selected use, read, C0→I1, and reconstructed dependency.

    Reconstructs dependency/exclusion evidence rather than trusting supplied
    inter-source roots alone. Positive plans require Ready; refusal plans must
    not invent a policy-bound input. A produced plan's every row disposition
    must be compile-amendment-source.
    """
    violations: list[str] = []
    computation = bundle.selection_computation
    universe = bundle.pinned_universe
    subject = plan_account.subject
    inter = plan_account.inter_source
    read_account = binding.read_account

    selection_violations = check_compiler_source_selection(universe, computation)
    if selection_violations:
        violations.extend(f"selection:{v.value}" for v in selection_violations)

    claim = computation.requirement_set.claim
    expected_claim_root = compute_claim_root(
        profile_id=claim.profile_id,
        affected_work_id=claim.affected_work_id,
        amending_work_id=claim.amending_work_id,
        tip_pin=claim.tip_pin,
        currentness_required=claim.currentness_required,
    )
    if subject.profile_id != claim.profile_id:
        violations.append("claim_profile_mismatch")
    if subject.claim_root != expected_claim_root:
        violations.append("claim_root_mismatch")

    selected_set = computation.selected_set
    expected_use_root: str | None = None
    if selected_set is None:
        if plan_account.outcome is FinlandAmendmentVerticalPlanOutcome.PRODUCED:
            violations.append("produced_plan_without_selected_set")
    else:
        if subject.selected_set_root != selected_set.selected_set_root:
            violations.append("selected_set_root_mismatch")
        if subject.selection_decision_root != selected_set.selection_decision_root:
            violations.append("selection_decision_root_mismatch")
        expected_use_root = primary_selected_use(selected_set).selected_use_root

    if subject.selected_read_population_root != read_account.account_root:
        violations.append("selected_read_population_root_mismatch")

    policy_fp = _fingerprint_str(ready, binding)
    if subject.effective_policy_fingerprint != policy_fp:
        violations.append("effective_policy_fingerprint_mismatch")

    expected_input_root: str | None
    if plan_account.outcome is FinlandAmendmentVerticalPlanOutcome.PRODUCED:
        if ready is None:
            violations.append("produced_plan_missing_ready")
            expected_input_root = None
        else:
            input_computation = binding.handoff.input_computation
            owned_bytes = ready.xml_bytes
            source_witness = ready.source_read_witness
            if type(source_witness) is not SourceWitness:
                violations.append("ready_source_witness_species")
                expected_input_root = None
            else:
                c0_violations = check_selected_compiler_source_input(
                    input_computation,
                    owned_bytes=owned_bytes,
                    source_witness=source_witness,
                )
                if c0_violations:
                    violations.extend(f"c0_input:{v.value}" for v in c0_violations)
                    expected_input_root = None
                elif input_computation.input is None:
                    violations.append("c0_input_absent")
                    expected_input_root = None
                else:
                    derived = bind_effective_policy_on_selected_compiler_source_input(
                        input_computation.input,
                        effective_policy_fingerprint=(
                            ready.effective_profile.fingerprint_payload()
                        ),
                    )
                    if derived.input_root != ready.selected_input.input_root:
                        violations.append("policy_bound_input_root_mismatch")
                    if derived.selected_use != input_computation.input.selected_use:
                        violations.append("policy_bind_selected_use_drift")
                    if (
                        derived.selected_use.selected_use_root
                        != expected_use_root
                        and expected_use_root is not None
                    ):
                        violations.append("ready_selected_use_vs_bundle_selected_set")
                    if (
                        derived.selected_use.selected_amendment_id
                        != claim.amending_work_id
                    ):
                        violations.append("ready_selected_use_vs_claim_amending")
                    if (
                        derived.selected_use.work_binding_affected
                        != claim.affected_work_id
                    ):
                        violations.append("ready_selected_use_vs_claim_affected")
                    expected_input_root = derived.input_root
                    if subject.selected_input_population_root != expected_input_root:
                        violations.append("selected_input_population_root_mismatch")
    else:
        expected_input_root = None
        if subject.selected_input_population_root != "absent:ready_input":
            violations.append("refusal_plan_invented_input_root")
        if ready is not None:
            violations.append("refusal_plan_with_ready")

    reconstructed_inter = build_source_only_inter_source_dependency_account(
        profile_id=claim.profile_id,
        selected_input_root=expected_input_root,
    )
    if inter.closure_rule_id != FI_AMENDMENT_INSTRUCTION_W3A_V0_SOURCE_ONLY_CLOSURE:
        violations.append("closure_rule_id_mismatch")
    if inter.closure_rule_id != reconstructed_inter.closure_rule_id:
        violations.append("closure_rule_id_reconstruction_mismatch")
    if inter.closure_evidence_root != reconstructed_inter.closure_evidence_root:
        violations.append("closure_evidence_root_mismatch")
    if inter.declared_nodes != () or inter.declared_edges != ():
        violations.append("nonempty_inter_source_without_nodes")
    if not inter.closure_rule_id:
        violations.append("empty_silent_dependency")
    if inter.account_root != reconstructed_inter.account_root:
        violations.append("inter_source_account_root_reconstruction_mismatch")
    if (
        inter.policy_exclusion_population_root
        != reconstructed_inter.policy_exclusion_population_root
    ):
        violations.append("policy_exclusion_population_root_reconstruction_mismatch")
    if tuple(row.exclusion_row_root for row in inter.policy_exclusion_rows) != tuple(
        row.exclusion_row_root for row in reconstructed_inter.policy_exclusion_rows
    ):
        violations.append("policy_exclusion_rows_reconstruction_mismatch")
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

    declared_ids = [r.requirement_id for r in computation.requirement_set.requirements]
    row_ids = [row.requirement_id for row in plan_account.rows]
    if row_ids != declared_ids:
        violations.append("plan_row_requirement_conservation")
    if len(row_ids) != len(set(row_ids)):
        violations.append("plan_row_requirement_duplicate")
    if len(row_ids) < len(declared_ids):
        violations.append("plan_row_requirement_omitted")
    if len(row_ids) > len(declared_ids):
        violations.append("plan_row_requirement_foreign")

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
        if row.selected_use_root != expected_use_root:
            violations.append(f"row_selected_use_root_mismatch:{row.requirement_id}")
        if row.read_account_root != read_account.account_root:
            violations.append(f"row_read_account_root_mismatch:{row.requirement_id}")
        if row.disposition is FinlandAmendmentSourcePlanDisposition.COMPILE_AMENDMENT_SOURCE:
            if expected_input_root is None:
                violations.append(
                    f"compile_row_without_checked_input:{row.requirement_id}"
                )
            elif row.compiler_input_root != expected_input_root:
                violations.append(
                    f"compile_row_input_root_mismatch:{row.requirement_id}"
                )
            if row.compiler_input_root != subject.selected_input_population_root:
                violations.append(
                    f"compile_row_input_root_vs_subject:{row.requirement_id}"
                )
        elif plan_account.outcome is FinlandAmendmentVerticalPlanOutcome.PRODUCED:
            violations.append(
                f"produced_plan_noncompile_row:{row.requirement_id}"
            )
        elif row.compiler_input_root is not None:
            violations.append(
                f"non_compile_row_invented_input:{row.requirement_id}"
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
