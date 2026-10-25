"""Construct amendment-vertical plans from Ready or gate-refusal (D1/D3-R4)."""


from lawvm.core.compile_result import StrictProfile
from lawvm.finland.compiler_source_selection.process_handoff import (
    SelectedCompilationAttemptBinding,
    SelectedHandoffGateRefusal,
    SelectedHandoffReady,
)
from lawvm.finland.compiler_source_selection.selected_compilation_account import (
    SelectedSourceCompilationOutcome,
)
from lawvm.finland.compiler_source_selection.selected_read import primary_selected_use
from lawvm.finland.source_compilation_plan.handoff_bundle import (
    FinlandSelectedFamilyProcessHandoffBundle,
)
from lawvm.finland.source_compilation_plan.inter_source_dependency import (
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
    FinlandAmendmentSourcePlanMember,
    checked_plan_membership_ref_for,
    plan_row_root_for,
)
from lawvm.finland.source_compilation_plan.plan_subject import (
    FI_AMENDMENT_VERTICAL_COMPILATION_HORIZON_V0,
    FinlandAmendmentVerticalPlanSubject,
    compute_claim_root,
    compute_plan_subject_root,
)


def _fingerprint_str(profile: StrictProfile | None) -> str | None:
    if profile is None:
        return None
    payload = profile.fingerprint_payload()
    # Stable string form for plan subject commitment.
    items = sorted((str(k), str(v)) for k, v in payload.items())
    return ",".join(f"{k}={v}" for k, v in items)


def _build_row(
    *,
    plan_subject_root: str,
    requirement_id: str,
    disposition: FinlandAmendmentSourcePlanDisposition,
    selected_use_root: str | None,
    read_account_root: str | None,
    compiler_input_root: str | None,
) -> FinlandAmendmentSourcePlanMember:
    membership = checked_plan_membership_ref_for(
        plan_subject_root=plan_subject_root,
        requirement_id=requirement_id,
        disposition=disposition,
        selected_use_root=selected_use_root,
        read_account_root=read_account_root,
        compiler_input_root=compiler_input_root,
    )
    return FinlandAmendmentSourcePlanMember(
        requirement_id=requirement_id,
        disposition=disposition,
        selected_use_root=selected_use_root,
        read_account_root=read_account_root,
        compiler_input_root=compiler_input_root,
        checked_plan_membership_ref=membership,
        plan_row_root=plan_row_root_for(
            requirement_id=requirement_id,
            disposition=disposition,
            selected_use_root=selected_use_root,
            read_account_root=read_account_root,
            compiler_input_root=compiler_input_root,
            checked_plan_membership_ref=membership,
        ),
    )


def _disposition_for_refusal(
    outcome: SelectedSourceCompilationOutcome,
) -> tuple[FinlandAmendmentSourcePlanDisposition, FinlandAmendmentVerticalPlanOutcome, str]:
    if outcome is SelectedSourceCompilationOutcome.READ_UNAVAILABLE:
        return (
            FinlandAmendmentSourcePlanDisposition.SOURCE_INPUT_UNAVAILABLE,
            FinlandAmendmentVerticalPlanOutcome.UNAVAILABLE,
            "gate:READ_UNAVAILABLE",
        )
    if outcome is SelectedSourceCompilationOutcome.READ_CONTRADICTED:
        return (
            FinlandAmendmentSourcePlanDisposition.SOURCE_INPUT_CONTRADICTED,
            FinlandAmendmentVerticalPlanOutcome.CONTRADICTED,
            "gate:READ_CONTRADICTED",
        )
    if outcome is SelectedSourceCompilationOutcome.COMPILATION_WITHHELD:
        return (
            FinlandAmendmentSourcePlanDisposition.WITHHELD_BY_COMPILATION_POLICY,
            FinlandAmendmentVerticalPlanOutcome.WITHHELD,
            "gate:COMPILATION_WITHHELD",
        )
    # Other gate species map to withheld with explicit footing note.
    return (
        FinlandAmendmentSourcePlanDisposition.WITHHELD_BY_COMPILATION_POLICY,
        FinlandAmendmentVerticalPlanOutcome.WITHHELD,
        f"gate:{outcome.value}",
    )


def construct_finland_amendment_vertical_plan(
    *,
    bundle: FinlandSelectedFamilyProcessHandoffBundle,
    ready: SelectedHandoffReady,
    binding: SelectedCompilationAttemptBinding,
) -> FinlandAmendmentVerticalPlanAccount:
    """Construct the positive CompileAmendmentSource plan after Ready."""
    computation = bundle.selection_computation
    selected_set = computation.selected_set
    if selected_set is None:
        raise ValueError("Ready-path plan requires a selected set on the bundle")
    claim = computation.requirement_set.claim
    use = primary_selected_use(selected_set)
    read_account = binding.read_account
    selected_input_root = ready.selected_input.input_root
    inter_source = build_source_only_inter_source_dependency_account(
        profile_id=claim.profile_id,
        selected_input_root=selected_input_root,
    )
    claim_root = compute_claim_root(
        profile_id=claim.profile_id,
        affected_work_id=claim.affected_work_id,
        amending_work_id=claim.amending_work_id,
        tip_pin=claim.tip_pin,
        currentness_required=claim.currentness_required,
    )
    policy_fp = _fingerprint_str(ready.effective_profile)
    subject_root = compute_plan_subject_root(
        profile_id=claim.profile_id,
        claim_root=claim_root,
        selected_set_root=selected_set.selected_set_root,
        selection_decision_root=selected_set.selection_decision_root,
        selected_read_population_root=read_account.account_root,
        selected_input_population_root=selected_input_root,
        compilation_horizon_id=FI_AMENDMENT_VERTICAL_COMPILATION_HORIZON_V0,
        inter_source_dependency_account_root=inter_source.account_root,
        policy_exclusion_population_root=inter_source.policy_exclusion_population_root,
        effective_policy_fingerprint=policy_fp,
    )
    subject = FinlandAmendmentVerticalPlanSubject(
        profile_id=claim.profile_id,
        claim_root=claim_root,
        selected_set_root=selected_set.selected_set_root,
        selection_decision_root=selected_set.selection_decision_root,
        selected_read_population_root=read_account.account_root,
        selected_input_population_root=selected_input_root,
        compilation_horizon_id=FI_AMENDMENT_VERTICAL_COMPILATION_HORIZON_V0,
        inter_source_dependency_account_root=inter_source.account_root,
        policy_exclusion_population_root=inter_source.policy_exclusion_population_root,
        effective_policy_fingerprint=policy_fp,
        plan_subject_root=subject_root,
    )
    rows = tuple(
        _build_row(
            plan_subject_root=subject_root,
            requirement_id=req.requirement_id,
            disposition=FinlandAmendmentSourcePlanDisposition.COMPILE_AMENDMENT_SOURCE,
            selected_use_root=use.selected_use_root,
            read_account_root=read_account.account_root,
            compiler_input_root=selected_input_root,
        )
        for req in computation.requirement_set.requirements
    )
    row_pop = compute_plan_row_population_root(rows)
    outcome = FinlandAmendmentVerticalPlanOutcome.PRODUCED
    account_root = compute_plan_account_root(
        plan_subject_root=subject_root,
        checked_plan_row_population_root=row_pop,
        inter_source_account_root=inter_source.account_root,
        outcome=outcome,
        policy_footing="ready:effective_profile",
    )
    return FinlandAmendmentVerticalPlanAccount(
        subject=subject,
        rows=rows,
        inter_source=inter_source,
        outcome=outcome,
        policy_footing="ready:effective_profile",
        checked_plan_row_population_root=row_pop,
        checked_plan_account_root=account_root,
    )


def construct_finland_amendment_vertical_plan_from_refusal(
    *,
    bundle: FinlandSelectedFamilyProcessHandoffBundle,
    refusal: SelectedHandoffGateRefusal,
    binding: SelectedCompilationAttemptBinding,
) -> FinlandAmendmentVerticalPlanAccount:
    """Non-positive plan account from gate refusal (D3-R4). Never invents Ready input."""
    computation = bundle.selection_computation
    claim = computation.requirement_set.claim
    selected_set = computation.selected_set
    read_account = binding.read_account
    disposition, plan_outcome, footing = _disposition_for_refusal(refusal.outcome)
    policy_fp = _fingerprint_str(binding.effective_profile)
    if policy_fp is None:
        footing = f"{footing}|policy_footing=unknown"
    selected_set_root = (
        selected_set.selected_set_root
        if selected_set is not None
        else computation.account.selected_set_root or "absent:selected_set"
    )
    selection_decision_root = computation.account.selection_decision_root
    use_root: str | None = None
    if selected_set is not None:
        use_root = primary_selected_use(selected_set).selected_use_root
    # Refusal must not invent Ready policy-bound input root.
    compiler_input_root: str | None = None
    inter_source = build_source_only_inter_source_dependency_account(
        profile_id=claim.profile_id,
        selected_input_root=None,
    )
    claim_root = compute_claim_root(
        profile_id=claim.profile_id,
        affected_work_id=claim.affected_work_id,
        amending_work_id=claim.amending_work_id,
        tip_pin=claim.tip_pin,
        currentness_required=claim.currentness_required,
    )
    subject_root = compute_plan_subject_root(
        profile_id=claim.profile_id,
        claim_root=claim_root,
        selected_set_root=selected_set_root,
        selection_decision_root=selection_decision_root,
        selected_read_population_root=read_account.account_root,
        selected_input_population_root="absent:ready_input",
        compilation_horizon_id=FI_AMENDMENT_VERTICAL_COMPILATION_HORIZON_V0,
        inter_source_dependency_account_root=inter_source.account_root,
        policy_exclusion_population_root=inter_source.policy_exclusion_population_root,
        effective_policy_fingerprint=policy_fp,
    )
    subject = FinlandAmendmentVerticalPlanSubject(
        profile_id=claim.profile_id,
        claim_root=claim_root,
        selected_set_root=selected_set_root,
        selection_decision_root=selection_decision_root,
        selected_read_population_root=read_account.account_root,
        selected_input_population_root="absent:ready_input",
        compilation_horizon_id=FI_AMENDMENT_VERTICAL_COMPILATION_HORIZON_V0,
        inter_source_dependency_account_root=inter_source.account_root,
        policy_exclusion_population_root=inter_source.policy_exclusion_population_root,
        effective_policy_fingerprint=policy_fp,
        plan_subject_root=subject_root,
    )
    rows = tuple(
        _build_row(
            plan_subject_root=subject_root,
            requirement_id=req.requirement_id,
            disposition=disposition,
            selected_use_root=use_root,
            read_account_root=read_account.account_root,
            compiler_input_root=compiler_input_root,
        )
        for req in computation.requirement_set.requirements
    )
    row_pop = compute_plan_row_population_root(rows)
    account_root = compute_plan_account_root(
        plan_subject_root=subject_root,
        checked_plan_row_population_root=row_pop,
        inter_source_account_root=inter_source.account_root,
        outcome=plan_outcome,
        policy_footing=footing,
    )
    return FinlandAmendmentVerticalPlanAccount(
        subject=subject,
        rows=rows,
        inter_source=inter_source,
        outcome=plan_outcome,
        policy_footing=footing,
        checked_plan_row_population_root=row_pop,
        checked_plan_account_root=account_root,
        detail=refusal.detail,
    )
