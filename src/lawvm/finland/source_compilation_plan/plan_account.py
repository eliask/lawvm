"""Checked amendment-vertical plan account."""


from dataclasses import dataclass
from enum import StrEnum

from lawvm.finland.source_compilation_plan.inter_source_dependency import (
    FinlandAmendmentVerticalInterSourceDependencyAccount,
)
from lawvm.finland.source_compilation_plan.plan_member import (
    FinlandAmendmentSourcePlanMember,
)
from lawvm.finland.source_compilation_plan.plan_subject import (
    FinlandAmendmentVerticalPlanSubject,
)
from lawvm.substrate.roots import leaf_hash, set_root

_PLAN_ACCOUNT_DOMAIN = "fi.amendment_vertical.plan_account.v0"
_PLAN_ROW_POPULATION_DOMAIN = "fi.amendment_vertical.plan_row_population.v0"


class FinlandAmendmentVerticalPlanOutcome(StrEnum):
    PRODUCED = "ProgramCompilationPlanProduced"
    WITHHELD = "ProgramCompilationWithheld"
    UNAVAILABLE = "ProgramCompilationUnavailable"
    CONTRADICTED = "ProgramCompilationContradicted"


@dataclass(frozen=True, slots=True)
class FinlandAmendmentVerticalPlanAccount:
    """Immutable plan account for one selected-family attempt."""

    subject: FinlandAmendmentVerticalPlanSubject
    rows: tuple[FinlandAmendmentSourcePlanMember, ...]
    inter_source: FinlandAmendmentVerticalInterSourceDependencyAccount
    outcome: FinlandAmendmentVerticalPlanOutcome
    policy_footing: str
    checked_plan_row_population_root: str
    checked_plan_account_root: str
    detail: str | None = None

    def row_for_requirement(
        self, requirement_id: str
    ) -> FinlandAmendmentSourcePlanMember | None:
        for row in self.rows:
            if row.requirement_id == requirement_id:
                return row
        return None


def compute_plan_row_population_root(
    rows: tuple[FinlandAmendmentSourcePlanMember, ...],
) -> str:
    return set_root(
        _PLAN_ROW_POPULATION_DOMAIN,
        (row.plan_row_root for row in rows),
    )


def compute_plan_account_root(
    *,
    plan_subject_root: str,
    checked_plan_row_population_root: str,
    inter_source_account_root: str,
    outcome: FinlandAmendmentVerticalPlanOutcome,
    policy_footing: str,
) -> str:
    return leaf_hash(
        _PLAN_ACCOUNT_DOMAIN,
        {
            "plan_subject_root": plan_subject_root,
            "checked_plan_row_population_root": checked_plan_row_population_root,
            "inter_source_account_root": inter_source_account_root,
            "outcome": outcome.value,
            "policy_footing": policy_footing,
        },
    )
