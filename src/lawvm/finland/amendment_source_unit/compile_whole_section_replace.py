"""Produce amendment whole-section Replace unit compilation (source-only)."""


from dataclasses import dataclass

from lawvm.finland.amendment_member_effect import FinlandAmendmentMemberEffectPopulation
from lawvm.finland.amendment_source_unit.compilation_account import (
    FinlandAmendmentSourceUnitCompilationAccount,
    FinlandAmendmentUnitCompilationOutcome,
    compute_unit_account_root,
)
from lawvm.finland.amendment_source_unit.compilation_value import (
    FinlandAmendmentCompilationValue,
    compute_unit_crosswalk_root,
    label_scope_for_profile,
)
from lawvm.finland.amendment_source_unit.unit_closed_evidence import (
    FinlandAmendmentUnitClosedEvidence,
)
from lawvm.finland.compiled_exact_section_replace import (
    adapt_finland_amendment_member_effect_population,
)
from lawvm.finland.compiled_exact_section_replace_verification import (
    FinlandCompiledExactSectionReplaceVerificationAgreement,
    verify_finland_compiled_exact_section_replace,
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
from lawvm.substrate.roots import leaf_hash

_VALUE_ROOT_DOMAIN = "fi.amendment_source_unit.compilation_value.v0"


@dataclass(frozen=True, slots=True)
class FinlandAmendmentUnitCompileRequest:
    """Closed inputs for one amendment-vertical unit compile."""

    plan_account: FinlandAmendmentVerticalPlanAccount
    plan_check: FinlandSourceCompilationPlanCheckResult
    selected_input_root: str
    member_population: FinlandAmendmentMemberEffectPopulation
    requirement_id: str
    closed_evidence: FinlandAmendmentUnitClosedEvidence | None = None


def _member_labels(population: FinlandAmendmentMemberEffectPopulation) -> tuple[str, ...]:
    return tuple(member.label for member in population.members)


def compile_finland_amendment_whole_section_replace(
    request: FinlandAmendmentUnitCompileRequest,
) -> tuple[
    FinlandAmendmentCompilationValue | None,
    FinlandAmendmentSourceUnitCompilationAccount,
]:
    """Compose member population → compiled product + unit account.

    Does not invent empty member-effect algebra. Does not trust selected
    CONSUMED as unit completeness. Empty population is withheld/unavailable.
    Missing closed receiving/eligibility evidence withholds positive production.
    """
    plan = request.plan_account
    label_scope = label_scope_for_profile(plan.subject.profile_id)
    row = plan.row_for_requirement(request.requirement_id)
    if row is None:
        detail = f"requirement {request.requirement_id!r} absent from plan"
        outcome = FinlandAmendmentUnitCompilationOutcome.UNAVAILABLE
        account = FinlandAmendmentSourceUnitCompilationAccount(
            outcome=outcome,
            checked_plan_membership_ref="absent:plan_row",
            selected_input_root=request.selected_input_root,
            label_scope=label_scope,
            covered_labels=(),
            value=None,
            detail=detail,
            account_root=compute_unit_account_root(
                outcome=outcome,
                checked_plan_membership_ref="absent:plan_row",
                selected_input_root=request.selected_input_root,
                label_scope=label_scope,
                covered_labels=(),
                value_root=None,
                detail=detail,
            ),
        )
        return None, account

    if (
        request.plan_check.outcome
        is not FinlandSourceCompilationPlanCheckOutcome.AGREED
        or request.plan_check.checked_plan_account_root
        != plan.checked_plan_account_root
    ):
        detail = "unit compile requires agreed checked plan account"
        outcome = FinlandAmendmentUnitCompilationOutcome.WITHHELD
        account = FinlandAmendmentSourceUnitCompilationAccount(
            outcome=outcome,
            checked_plan_membership_ref=row.checked_plan_membership_ref,
            selected_input_root=request.selected_input_root,
            label_scope=label_scope,
            covered_labels=(),
            value=None,
            detail=detail,
            account_root=compute_unit_account_root(
                outcome=outcome,
                checked_plan_membership_ref=row.checked_plan_membership_ref,
                selected_input_root=request.selected_input_root,
                label_scope=label_scope,
                covered_labels=(),
                value_root=None,
                detail=detail,
            ),
        )
        return None, account

    if row.disposition is not FinlandAmendmentSourcePlanDisposition.COMPILE_AMENDMENT_SOURCE:
        detail = f"plan row disposition is {row.disposition.value}; unit not produced"
        outcome = FinlandAmendmentUnitCompilationOutcome.WITHHELD
        account = FinlandAmendmentSourceUnitCompilationAccount(
            outcome=outcome,
            checked_plan_membership_ref=row.checked_plan_membership_ref,
            selected_input_root=request.selected_input_root,
            label_scope=label_scope,
            covered_labels=(),
            value=None,
            detail=detail,
            account_root=compute_unit_account_root(
                outcome=outcome,
                checked_plan_membership_ref=row.checked_plan_membership_ref,
                selected_input_root=request.selected_input_root,
                label_scope=label_scope,
                covered_labels=(),
                value_root=None,
                detail=detail,
            ),
        )
        return None, account

    if request.closed_evidence is None or not request.closed_evidence.is_complete:
        detail = (
            "unit compile requires checked receiving, eligibility, and formula "
            "closed evidence"
        )
        outcome = FinlandAmendmentUnitCompilationOutcome.WITHHELD
        account = FinlandAmendmentSourceUnitCompilationAccount(
            outcome=outcome,
            checked_plan_membership_ref=row.checked_plan_membership_ref,
            selected_input_root=request.selected_input_root,
            label_scope=label_scope,
            covered_labels=(),
            value=None,
            detail=detail,
            account_root=compute_unit_account_root(
                outcome=outcome,
                checked_plan_membership_ref=row.checked_plan_membership_ref,
                selected_input_root=request.selected_input_root,
                label_scope=label_scope,
                covered_labels=(),
                value_root=None,
                detail=detail,
            ),
        )
        return None, account

    population = request.member_population
    if not population.members:
        detail = (
            "empty member-effect population is not supported unit algebra; "
            "withheld without inventing member ids"
        )
        outcome = FinlandAmendmentUnitCompilationOutcome.UNAVAILABLE
        account = FinlandAmendmentSourceUnitCompilationAccount(
            outcome=outcome,
            checked_plan_membership_ref=row.checked_plan_membership_ref,
            selected_input_root=request.selected_input_root,
            label_scope=label_scope,
            covered_labels=(),
            value=None,
            detail=detail,
            account_root=compute_unit_account_root(
                outcome=outcome,
                checked_plan_membership_ref=row.checked_plan_membership_ref,
                selected_input_root=request.selected_input_root,
                label_scope=label_scope,
                covered_labels=(),
                value_root=None,
                detail=detail,
            ),
        )
        return None, account

    compiled = adapt_finland_amendment_member_effect_population(
        checked_population=population,
    )
    verification = verify_finland_compiled_exact_section_replace(
        checked_population=population,
        product=compiled,
    )
    covered = _member_labels(population)
    if type(verification) is not FinlandCompiledExactSectionReplaceVerificationAgreement:
        detail = "compiled exact section replace verification disagreed"
        outcome = FinlandAmendmentUnitCompilationOutcome.CONTRADICTED
        account = FinlandAmendmentSourceUnitCompilationAccount(
            outcome=outcome,
            checked_plan_membership_ref=row.checked_plan_membership_ref,
            selected_input_root=request.selected_input_root,
            label_scope=label_scope,
            covered_labels=covered,
            value=None,
            detail=detail,
            account_root=compute_unit_account_root(
                outcome=outcome,
                checked_plan_membership_ref=row.checked_plan_membership_ref,
                selected_input_root=request.selected_input_root,
                label_scope=label_scope,
                covered_labels=covered,
                value_root=None,
                detail=detail,
            ),
        )
        return None, account

    crosswalk = compute_unit_crosswalk_root(
        member_population_root=population.population_root,
        compiled_account_root=compiled.account_root,
        member_labels=covered,
    )
    value_root = leaf_hash(
        _VALUE_ROOT_DOMAIN,
        {
            "checked_plan_membership_ref": row.checked_plan_membership_ref,
            "selected_input_root": request.selected_input_root,
            "label_scope": list(label_scope),
            "member_population_root": population.population_root,
            "compiled_account_root": compiled.account_root,
            "unit_crosswalk_root": crosswalk,
        },
    )
    value = FinlandAmendmentCompilationValue(
        checked_plan_membership_ref=row.checked_plan_membership_ref,
        selected_input_root=request.selected_input_root,
        label_scope=label_scope,
        member_population=population,
        compiled_product=compiled,
        unit_crosswalk_root=crosswalk,
        value_root=value_root,
    )
    outcome = FinlandAmendmentUnitCompilationOutcome.PRODUCED
    account = FinlandAmendmentSourceUnitCompilationAccount(
        outcome=outcome,
        checked_plan_membership_ref=row.checked_plan_membership_ref,
        selected_input_root=request.selected_input_root,
        label_scope=label_scope,
        covered_labels=covered,
        value=value,
        detail=None,
        account_root=compute_unit_account_root(
            outcome=outcome,
            checked_plan_membership_ref=row.checked_plan_membership_ref,
            selected_input_root=request.selected_input_root,
            label_scope=label_scope,
            covered_labels=covered,
            value_root=value.value_root,
            detail=None,
        ),
    )
    return value, account
