"""Public process retention for amendment-vertical plan/unit/remainder shadow."""


from dataclasses import dataclass
from typing import TYPE_CHECKING

from lawvm.substrate.roots import leaf_hash

if TYPE_CHECKING:
    from lawvm.finland.amendment_source_unit.check_whole_section_replace_compilation import (
        FinlandAmendmentUnitCompilationCheckResult,
    )
    from lawvm.finland.amendment_source_unit.compilation_account import (
        FinlandAmendmentSourceUnitCompilationAccount,
    )
    from lawvm.finland.amendment_source_unit.incumbent_comparison import (
        FinlandAmendmentUnitIncumbentComparisonAccount,
    )
    from lawvm.finland.source_compilation_plan.check_source_compilation_plan import (
        FinlandSourceCompilationPlanCheckResult,
    )
    from lawvm.finland.source_compilation_plan.ordinary_remainder import (
        FinlandAmendmentVerticalOrdinaryRemainderAccount,
    )
    from lawvm.finland.source_compilation_plan.plan_account import (
        FinlandAmendmentVerticalPlanAccount,
    )

_OBSERVATION_DOMAIN = "fi.amendment_vertical.shadow_observation.v0"


@dataclass(frozen=True, slots=True)
class FinlandAmendmentVerticalShadowObservation:
    """Typed returned observation for plan/unit/remainder + incumbent comparison.

    Observation-only; does not mint serving or transition authority.
    """

    plan_account: "FinlandAmendmentVerticalPlanAccount | None"
    plan_check: "FinlandSourceCompilationPlanCheckResult | None"
    unit_account: "FinlandAmendmentSourceUnitCompilationAccount | None"
    unit_check: "FinlandAmendmentUnitCompilationCheckResult | None"
    ordinary_remainder_account: "FinlandAmendmentVerticalOrdinaryRemainderAccount | None"
    incumbent_comparison_account: "FinlandAmendmentUnitIncumbentComparisonAccount | None"
    observation_root: str

    @staticmethod
    def build(
        *,
        plan_account: "FinlandAmendmentVerticalPlanAccount | None",
        plan_check: "FinlandSourceCompilationPlanCheckResult | None",
        unit_account: "FinlandAmendmentSourceUnitCompilationAccount | None",
        unit_check: "FinlandAmendmentUnitCompilationCheckResult | None",
        ordinary_remainder_account: (
            "FinlandAmendmentVerticalOrdinaryRemainderAccount | None"
        ),
        incumbent_comparison_account: (
            "FinlandAmendmentUnitIncumbentComparisonAccount | None"
        ),
    ) -> "FinlandAmendmentVerticalShadowObservation":
        observation_root = leaf_hash(
            _OBSERVATION_DOMAIN,
            {
                "plan_account_root": (
                    None
                    if plan_account is None
                    else plan_account.checked_plan_account_root
                ),
                "plan_check_outcome": (
                    None if plan_check is None else plan_check.outcome.value
                ),
                "unit_account_root": (
                    None if unit_account is None else unit_account.account_root
                ),
                "unit_check_outcome": (
                    None if unit_check is None else unit_check.outcome.value
                ),
                "ordinary_remainder_root": (
                    None
                    if ordinary_remainder_account is None
                    else ordinary_remainder_account.account_root
                ),
                "incumbent_comparison_root": (
                    None
                    if incumbent_comparison_account is None
                    else incumbent_comparison_account.account_root
                ),
            },
        )
        return FinlandAmendmentVerticalShadowObservation(
            plan_account=plan_account,
            plan_check=plan_check,
            unit_account=unit_account,
            unit_check=unit_check,
            ordinary_remainder_account=ordinary_remainder_account,
            incumbent_comparison_account=incumbent_comparison_account,
            observation_root=observation_root,
        )
