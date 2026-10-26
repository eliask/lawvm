"""Observation-only unit product versus incumbent checked-handoff comparison."""


from dataclasses import dataclass
from enum import StrEnum

from lawvm.substrate.roots import leaf_hash

_COMPARISON_DOMAIN = "fi.amendment_source_unit.incumbent_comparison.v0"


class FinlandAmendmentUnitIncumbentComparisonOutcome(StrEnum):
    AGREED = "AmendmentUnitIncumbentAgreed"
    DISAGREED = "AmendmentUnitIncumbentDisagreed"
    WITHHELD = "AmendmentUnitIncumbentComparisonWithheld"
    REFUSED = "AmendmentUnitIncumbentComparisonRefused"


@dataclass(frozen=True, slots=True)
class FinlandAmendmentUnitIncumbentComparisonAccount:
    """Retained S0 observation comparing unit product to incumbent handoff."""

    outcome: FinlandAmendmentUnitIncumbentComparisonOutcome
    incumbent_compiled_account_root: str | None
    unit_compiled_account_root: str | None
    incumbent_population_root: str | None
    unit_population_root: str | None
    detail: str | None
    account_root: str


def compare_finland_amendment_unit_to_incumbent(
    *,
    incumbent_compiled_account_root: str | None,
    unit_compiled_account_root: str | None,
    incumbent_population_root: str | None,
    unit_population_root: str | None,
    unit_produced: bool,
) -> FinlandAmendmentUnitIncumbentComparisonAccount:
    """Observation-only root comparison; disagreement does not mint authority."""
    if not unit_produced or unit_compiled_account_root is None:
        outcome = FinlandAmendmentUnitIncumbentComparisonOutcome.WITHHELD
        detail = "unit product absent or non-positive; comparison withheld"
    elif incumbent_compiled_account_root is None or incumbent_population_root is None:
        outcome = FinlandAmendmentUnitIncumbentComparisonOutcome.REFUSED
        detail = "incumbent checked handoff roots unavailable"
    elif (
        incumbent_compiled_account_root == unit_compiled_account_root
        and incumbent_population_root == unit_population_root
    ):
        outcome = FinlandAmendmentUnitIncumbentComparisonOutcome.AGREED
        detail = None
    else:
        outcome = FinlandAmendmentUnitIncumbentComparisonOutcome.DISAGREED
        detail = "unit compiled/population roots disagree with incumbent handoff"
    account_root = leaf_hash(
        _COMPARISON_DOMAIN,
        {
            "outcome": outcome.value,
            "incumbent_compiled_account_root": incumbent_compiled_account_root,
            "unit_compiled_account_root": unit_compiled_account_root,
            "incumbent_population_root": incumbent_population_root,
            "unit_population_root": unit_population_root,
            "detail": detail,
        },
    )
    return FinlandAmendmentUnitIncumbentComparisonAccount(
        outcome=outcome,
        incumbent_compiled_account_root=incumbent_compiled_account_root,
        unit_compiled_account_root=unit_compiled_account_root,
        incumbent_population_root=incumbent_population_root,
        unit_population_root=unit_population_root,
        detail=detail,
        account_root=account_root,
    )
