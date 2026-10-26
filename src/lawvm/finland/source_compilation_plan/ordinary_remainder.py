"""Ordinary-remainder replacement for the first amendment vertical."""


from dataclasses import dataclass
from enum import StrEnum
from typing import TYPE_CHECKING

from lawvm.finland.amendment_source_unit.compilation_value import (
    label_scope_for_profile,
)
from lawvm.finland.johtolause.source_expression_denominator import (
    SourceExpressionDenominatorAccount,
)
from lawvm.finland.parser_denominator_eligibility import (
    EligibleExactWholeSectionReplace,
)
from lawvm.finland.source_compilation_plan.check_source_compilation_plan import (
    FinlandSourceCompilationPlanCheckOutcome,
)
from lawvm.finland.source_compilation_plan.plan_account import (
    FinlandAmendmentVerticalPlanOutcome,
)
from lawvm.finland.source_compilation_plan.plan_member import (
    FinlandAmendmentSourcePlanDisposition,
)
from lawvm.finland.source_verb import SourceVerb
from lawvm.substrate.roots import leaf_hash

if TYPE_CHECKING:
    from lawvm.finland.amendment_source_unit.check_whole_section_replace_compilation import (
        FinlandAmendmentUnitCompilationCheckResult,
    )
    from lawvm.finland.amendment_source_unit.compilation_account import (
        FinlandAmendmentSourceUnitCompilationAccount,
    )
    from lawvm.finland.parser_denominator_eligibility_check import (
        FinlandParserDenominatorEligibilityAgreement,
    )
    from lawvm.finland.parser_denominator_receiving_check import (
        FinlandParserDenominatorReceivingAgreement,
    )
    from lawvm.finland.source_compilation_plan.check_source_compilation_plan import (
        FinlandSourceCompilationPlanCheckResult,
    )
    from lawvm.finland.source_compilation_plan.plan_account import (
        FinlandAmendmentVerticalPlanAccount,
    )

_ORDINARY_REMAINDER_ACCOUNT_DOMAIN = (
    "fi.amendment_vertical.ordinary_remainder_account.v0"
)


class FinlandAmendmentVerticalOrdinaryRemainderOutcome(StrEnum):
    PASS = "OrdinaryRemainderEmptyPass"
    WITHHELD = "OrdinaryRemainderWithheld"
    CONTRADICTED = "OrdinaryRemainderContradicted"


@dataclass(frozen=True, slots=True)
class FinlandAmendmentVerticalOrdinaryRemainderAccount:
    """Returned/sunk conservation object replacing normalization partition."""

    outcome: FinlandAmendmentVerticalOrdinaryRemainderOutcome
    profile_id: str
    label_scope: tuple[str, ...]
    covered_labels: tuple[str, ...]
    ordinary_op_count: int
    detail: str | None
    account_root: str


def _account_root(
    *,
    outcome: FinlandAmendmentVerticalOrdinaryRemainderOutcome,
    profile_id: str,
    label_scope: tuple[str, ...],
    covered_labels: tuple[str, ...],
    ordinary_op_count: int,
    detail: str | None,
) -> str:
    return leaf_hash(
        _ORDINARY_REMAINDER_ACCOUNT_DOMAIN,
        {
            "outcome": outcome.value,
            "profile_id": profile_id,
            "label_scope": list(label_scope),
            "covered_labels": list(covered_labels),
            "ordinary_op_count": ordinary_op_count,
            "detail": detail,
        },
    )


def _make(
    *,
    outcome: FinlandAmendmentVerticalOrdinaryRemainderOutcome,
    profile_id: str,
    label_scope: tuple[str, ...],
    covered_labels: tuple[str, ...],
    ordinary_op_count: int,
    detail: str | None,
) -> FinlandAmendmentVerticalOrdinaryRemainderAccount:
    return FinlandAmendmentVerticalOrdinaryRemainderAccount(
        outcome=outcome,
        profile_id=profile_id,
        label_scope=label_scope,
        covered_labels=covered_labels,
        ordinary_op_count=ordinary_op_count,
        detail=detail,
        account_root=_account_root(
            outcome=outcome,
            profile_id=profile_id,
            label_scope=label_scope,
            covered_labels=covered_labels,
            ordinary_op_count=ordinary_op_count,
            detail=detail,
        ),
    )


def _unit_check_binds_supplied_evidence(
    *,
    unit_check: "FinlandAmendmentUnitCompilationCheckResult",
    plan_account: "FinlandAmendmentVerticalPlanAccount",
    unit_account: "FinlandAmendmentSourceUnitCompilationAccount",
    receiving_agreement: "FinlandParserDenominatorReceivingAgreement",
    eligibility_agreement: "FinlandParserDenominatorEligibilityAgreement",
) -> str | None:
    """Return a withhold detail when unit check is unbound from supplied evidence."""
    if (
        unit_check.checked_plan_account_root
        != plan_account.checked_plan_account_root
    ):
        return "unit check plan account root unbound from supplied plan"
    if (
        unit_check.checked_plan_row_population_root
        != plan_account.checked_plan_row_population_root
    ):
        return "unit check plan row population unbound from supplied plan"
    if (
        unit_check.checked_selected_input_root
        != unit_account.selected_input_root
    ):
        return "unit check selected input unbound from unit account"
    if unit_check.checked_unit_account_root != unit_account.account_root:
        return "unit check account root unbound from supplied unit account"
    expected_value_root = (
        None if unit_account.value is None else unit_account.value.value_root
    )
    if unit_check.checked_unit_value_root != expected_value_root:
        return "unit check value root unbound from supplied unit account"
    if (
        unit_check.checked_receiving_relation_root
        != receiving_agreement.relation_root
    ):
        return "unit check receiving relation unbound from supplied receiving"
    if (
        unit_check.checked_eligibility_account_root
        != eligibility_agreement.account_root
    ):
        return "unit check eligibility account unbound from supplied eligibility"
    if unit_check.checked_covered_labels != unit_account.covered_labels:
        return "unit check covered labels unbound from unit account coverage"
    return None


def _full_source_population_has_unbound_remainder(
    *,
    receiving_agreement: "FinlandParserDenominatorReceivingAgreement",
    eligibility_agreement: "FinlandParserDenominatorEligibilityAgreement",
    label_scope: tuple[str, ...],
    covered_labels: tuple[str, ...],
) -> str | None:
    """Derive leftover ordinary/source material from the full denominator population."""
    denominator = receiving_agreement.relation.received_denominator
    if type(denominator) is not SourceExpressionDenominatorAccount:
        return "receiving denominator absent for ordinary remainder population"
    if (
        denominator.action_count != 1
        or denominator.expression_count != 1
        or denominator.residual_count != 0
        or denominator.unit_count != 1
        or len(denominator.overflows) != 0
        or denominator.actions != (SourceVerb.MUUTTAA,)
    ):
        return (
            "full source population is not sole-MUUTTAA footing; "
            "ordinary remainder withheld"
        )
    eligible_labels: set[str] = set()
    for terminal in eligibility_agreement.account.terminals:
        if type(terminal) is EligibleExactWholeSectionReplace:
            eligible_labels.update(terminal.subject.profile.target_labels)
    uncovered_eligible = tuple(
        label for label in label_scope if label in eligible_labels and label not in covered_labels
    )
    if uncovered_eligible:
        return f"eligible source labels uncovered by unit: {uncovered_eligible!r}"
    foreign_eligible = tuple(
        sorted(label for label in eligible_labels if label not in label_scope)
    )
    if foreign_eligible:
        return f"source population has out-of-scope eligible labels: {foreign_eligible!r}"
    return None


def check_finland_amendment_vertical_ordinary_remainder_v0(
    *,
    plan_account: "FinlandAmendmentVerticalPlanAccount",
    plan_check: "FinlandSourceCompilationPlanCheckResult | None",
    unit_account: "FinlandAmendmentSourceUnitCompilationAccount | None",
    unit_check: "FinlandAmendmentUnitCompilationCheckResult | None",
    receiving_agreement: "FinlandParserDenominatorReceivingAgreement | None",
    eligibility_agreement: "FinlandParserDenominatorEligibilityAgreement | None",
    ordinary_op_count: int,
    outside_family_ordinary_candidate: bool = False,
) -> FinlandAmendmentVerticalOrdinaryRemainderAccount:
    """Prove empty ordinary remainder from checked source and plan/unit dispositions.

    Derives label scope from the plan profile and coverage from the unit account.
    Requires a positive exact-subject unit check for positive coverage and binds
    plan/unit/source evidence to the same selected attempt. Derives remainder
    from the full source population. Does not accept caller-shrunk scope or
    fabricated coverage booleans. Does not call ``check_parser_operation_partition``
    and does not fabricate ``FrontendNormalizationResult``.
    """
    from lawvm.finland.amendment_source_unit.compilation_account import (
        FinlandAmendmentUnitCompilationOutcome,
    )
    from lawvm.finland.amendment_source_unit.check_whole_section_replace_compilation import (
        FinlandAmendmentUnitCompilationCheckOutcome,
    )
    from lawvm.finland.parser_denominator_eligibility_check import (
        FinlandParserDenominatorEligibilityAgreement as _EligibilityAgreement,
    )
    from lawvm.finland.parser_denominator_receiving_check import (
        FinlandParserDenominatorReceivingAgreement as _ReceivingAgreement,
    )

    profile_id = plan_account.subject.profile_id
    try:
        label_scope = label_scope_for_profile(profile_id)
    except ValueError:
        return _make(
            outcome=FinlandAmendmentVerticalOrdinaryRemainderOutcome.WITHHELD,
            profile_id=profile_id,
            label_scope=(),
            covered_labels=(),
            ordinary_op_count=ordinary_op_count,
            detail="unknown amendment-vertical profile; ordinary remainder withheld",
        )

    if outside_family_ordinary_candidate or ordinary_op_count > 0:
        covered = () if unit_account is None else unit_account.covered_labels
        return _make(
            outcome=FinlandAmendmentVerticalOrdinaryRemainderOutcome.WITHHELD,
            profile_id=profile_id,
            label_scope=label_scope,
            covered_labels=covered,
            ordinary_op_count=ordinary_op_count,
            detail=(
                "outside-family or nonempty ordinary material present; "
                "ordinary routing and conservation-dependent positive handoff withheld"
            ),
        )

    if (
        type(receiving_agreement) is not _ReceivingAgreement
        or type(eligibility_agreement) is not _EligibilityAgreement
    ):
        return _make(
            outcome=FinlandAmendmentVerticalOrdinaryRemainderOutcome.WITHHELD,
            profile_id=profile_id,
            label_scope=label_scope,
            covered_labels=() if unit_account is None else unit_account.covered_labels,
            ordinary_op_count=ordinary_op_count,
            detail="missing receiving/eligibility closed evidence; ordinary remainder withheld",
        )

    if (
        plan_check is None
        or plan_check.outcome is not FinlandSourceCompilationPlanCheckOutcome.AGREED
        or plan_check.checked_plan_account_root != plan_account.checked_plan_account_root
    ):
        return _make(
            outcome=FinlandAmendmentVerticalOrdinaryRemainderOutcome.WITHHELD,
            profile_id=profile_id,
            label_scope=label_scope,
            covered_labels=() if unit_account is None else unit_account.covered_labels,
            ordinary_op_count=ordinary_op_count,
            detail="plan check not agreed for ordinary remainder",
        )

    compile_rows = [
        row
        for row in plan_account.rows
        if row.disposition is FinlandAmendmentSourcePlanDisposition.COMPILE_AMENDMENT_SOURCE
    ]
    eligible_labels: set[str] = set()
    for terminal in eligibility_agreement.account.terminals:
        if type(terminal) is EligibleExactWholeSectionReplace:
            eligible_labels.update(terminal.subject.profile.target_labels)
    in_scope_eligible = tuple(label for label in label_scope if label in eligible_labels)

    if plan_account.outcome is FinlandAmendmentVerticalPlanOutcome.PRODUCED:
        if not compile_rows:
            return _make(
                outcome=FinlandAmendmentVerticalOrdinaryRemainderOutcome.CONTRADICTED,
                profile_id=profile_id,
                label_scope=label_scope,
                covered_labels=(),
                ordinary_op_count=ordinary_op_count,
                detail="produced plan lacks CompileAmendmentSource row",
            )
        if unit_account is None or unit_check is None:
            return _make(
                outcome=FinlandAmendmentVerticalOrdinaryRemainderOutcome.WITHHELD,
                profile_id=profile_id,
                label_scope=label_scope,
                covered_labels=(),
                ordinary_op_count=ordinary_op_count,
                detail="produced plan requires unit account and unit check for remainder",
            )
        if (
            unit_check.outcome
            is FinlandAmendmentUnitCompilationCheckOutcome.CHECK_UNAVAILABLE
        ):
            return _make(
                outcome=FinlandAmendmentVerticalOrdinaryRemainderOutcome.WITHHELD,
                profile_id=profile_id,
                label_scope=label_scope,
                covered_labels=unit_account.covered_labels,
                ordinary_op_count=ordinary_op_count,
                detail="unit check unavailable; ordinary remainder withheld",
            )
        if unit_check.outcome is FinlandAmendmentUnitCompilationCheckOutcome.CONTRADICTED:
            return _make(
                outcome=FinlandAmendmentVerticalOrdinaryRemainderOutcome.WITHHELD,
                profile_id=profile_id,
                label_scope=label_scope,
                covered_labels=unit_account.covered_labels,
                ordinary_op_count=ordinary_op_count,
                detail="unit check contradicted; ordinary remainder withheld",
            )
        if unit_check.outcome is not FinlandAmendmentUnitCompilationCheckOutcome.AGREED:
            return _make(
                outcome=FinlandAmendmentVerticalOrdinaryRemainderOutcome.WITHHELD,
                profile_id=profile_id,
                label_scope=label_scope,
                covered_labels=unit_account.covered_labels,
                ordinary_op_count=ordinary_op_count,
                detail="unit check not agreed; ordinary remainder withheld",
            )
        unbound = _unit_check_binds_supplied_evidence(
            unit_check=unit_check,
            plan_account=plan_account,
            unit_account=unit_account,
            receiving_agreement=receiving_agreement,
            eligibility_agreement=eligibility_agreement,
        )
        if unbound is not None:
            return _make(
                outcome=FinlandAmendmentVerticalOrdinaryRemainderOutcome.WITHHELD,
                profile_id=profile_id,
                label_scope=label_scope,
                covered_labels=unit_account.covered_labels,
                ordinary_op_count=ordinary_op_count,
                detail=unbound,
            )
        covered = unit_account.covered_labels
        missing = tuple(label for label in label_scope if label not in covered)
        population_gap = _full_source_population_has_unbound_remainder(
            receiving_agreement=receiving_agreement,
            eligibility_agreement=eligibility_agreement,
            label_scope=label_scope,
            covered_labels=covered,
        )
        if unit_account.outcome is FinlandAmendmentUnitCompilationOutcome.PRODUCED:
            if missing:
                return _make(
                    outcome=FinlandAmendmentVerticalOrdinaryRemainderOutcome.WITHHELD,
                    profile_id=profile_id,
                    label_scope=label_scope,
                    covered_labels=covered,
                    ordinary_op_count=ordinary_op_count,
                    detail=f"in-scope labels uncovered: {missing!r}",
                )
            if population_gap is not None:
                return _make(
                    outcome=FinlandAmendmentVerticalOrdinaryRemainderOutcome.WITHHELD,
                    profile_id=profile_id,
                    label_scope=label_scope,
                    covered_labels=covered,
                    ordinary_op_count=ordinary_op_count,
                    detail=population_gap,
                )
            return _make(
                outcome=FinlandAmendmentVerticalOrdinaryRemainderOutcome.PASS,
                profile_id=profile_id,
                label_scope=label_scope,
                covered_labels=covered,
                ordinary_op_count=0,
                detail=None,
            )
        # Known non-positive unit with bound AGREED check and complete coverage.
        if missing:
            return _make(
                outcome=FinlandAmendmentVerticalOrdinaryRemainderOutcome.WITHHELD,
                profile_id=profile_id,
                label_scope=label_scope,
                covered_labels=covered,
                ordinary_op_count=ordinary_op_count,
                detail=(
                    "non-positive unit without complete in-scope coverage; "
                    "ordinary remainder withheld"
                ),
            )
        if population_gap is not None:
            return _make(
                outcome=FinlandAmendmentVerticalOrdinaryRemainderOutcome.WITHHELD,
                profile_id=profile_id,
                label_scope=label_scope,
                covered_labels=covered,
                ordinary_op_count=ordinary_op_count,
                detail=population_gap,
            )
        return _make(
            outcome=FinlandAmendmentVerticalOrdinaryRemainderOutcome.PASS,
            profile_id=profile_id,
            label_scope=label_scope,
            covered_labels=covered,
            ordinary_op_count=0,
            detail="non-positive unit with complete non-positive coverage",
        )

    if unit_account is not None and unit_check is not None:
        if (
            unit_check.outcome
            is FinlandAmendmentUnitCompilationCheckOutcome.CHECK_UNAVAILABLE
        ):
            return _make(
                outcome=FinlandAmendmentVerticalOrdinaryRemainderOutcome.WITHHELD,
                profile_id=profile_id,
                label_scope=label_scope,
                covered_labels=unit_account.covered_labels,
                ordinary_op_count=ordinary_op_count,
                detail=(
                    "refusal/non-positive plan with unavailable unit check; "
                    "ordinary remainder withheld"
                ),
            )
        if unit_check.outcome is FinlandAmendmentUnitCompilationCheckOutcome.AGREED:
            unbound = _unit_check_binds_supplied_evidence(
                unit_check=unit_check,
                plan_account=plan_account,
                unit_account=unit_account,
                receiving_agreement=receiving_agreement,
                eligibility_agreement=eligibility_agreement,
            )
            if unbound is None:
                covered = unit_account.covered_labels
                if not (set(label_scope) - set(covered)):
                    return _make(
                        outcome=FinlandAmendmentVerticalOrdinaryRemainderOutcome.PASS,
                        profile_id=profile_id,
                        label_scope=label_scope,
                        covered_labels=covered,
                        ordinary_op_count=0,
                        detail="non-positive plan with complete non-positive coverage",
                    )
    elif in_scope_eligible and not (set(label_scope) - set(in_scope_eligible)):
        return _make(
            outcome=FinlandAmendmentVerticalOrdinaryRemainderOutcome.WITHHELD,
            profile_id=profile_id,
            label_scope=label_scope,
            covered_labels=(),
            ordinary_op_count=ordinary_op_count,
            detail=(
                "refusal/non-positive plan without unit coverage account; "
                "ordinary remainder withheld"
            ),
        )
    return _make(
        outcome=FinlandAmendmentVerticalOrdinaryRemainderOutcome.WITHHELD,
        profile_id=profile_id,
        label_scope=label_scope,
        covered_labels=() if unit_account is None else unit_account.covered_labels,
        ordinary_op_count=ordinary_op_count,
        detail=(
            "refusal/non-positive plan without checkable in-scope coverage; "
            "ordinary remainder withheld"
        ),
    )
