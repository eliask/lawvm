"""Amendment source-unit compilation account."""


from dataclasses import dataclass
from enum import StrEnum

from lawvm.finland.amendment_source_unit.compilation_value import (
    FinlandAmendmentCompilationValue,
)
from lawvm.substrate.roots import leaf_hash

_ACCOUNT_DOMAIN = "fi.amendment_source_unit.compilation_account.v0"


class FinlandAmendmentUnitCompilationOutcome(StrEnum):
    PRODUCED = "AmendmentUnitCompilationProduced"
    WITHHELD = "AmendmentUnitCompilationWithheld"
    UNAVAILABLE = "AmendmentUnitCompilationUnavailable"
    CONTRADICTED = "AmendmentUnitCompilationContradicted"


@dataclass(frozen=True, slots=True)
class FinlandAmendmentSourceUnitCompilationAccount:
    """Unit compilation account bound to a checked plan membership ref."""

    outcome: FinlandAmendmentUnitCompilationOutcome
    checked_plan_membership_ref: str
    selected_input_root: str
    label_scope: tuple[str, ...]
    covered_labels: tuple[str, ...]
    value: FinlandAmendmentCompilationValue | None
    detail: str | None
    account_root: str

    def __post_init__(self) -> None:
        expected = leaf_hash(
            _ACCOUNT_DOMAIN,
            {
                "outcome": self.outcome.value,
                "checked_plan_membership_ref": self.checked_plan_membership_ref,
                "selected_input_root": self.selected_input_root,
                "label_scope": list(self.label_scope),
                "covered_labels": list(self.covered_labels),
                "value_root": None if self.value is None else self.value.value_root,
                "detail": self.detail,
            },
        )
        if expected != self.account_root:
            raise ValueError("account_root does not match committed fields")


def compute_unit_account_root(
    *,
    outcome: FinlandAmendmentUnitCompilationOutcome,
    checked_plan_membership_ref: str,
    selected_input_root: str,
    label_scope: tuple[str, ...],
    covered_labels: tuple[str, ...],
    value_root: str | None,
    detail: str | None,
) -> str:
    return leaf_hash(
        _ACCOUNT_DOMAIN,
        {
            "outcome": outcome.value,
            "checked_plan_membership_ref": checked_plan_membership_ref,
            "selected_input_root": selected_input_root,
            "label_scope": list(label_scope),
            "covered_labels": list(covered_labels),
            "value_root": value_root,
            "detail": detail,
        },
    )
