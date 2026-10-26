"""Amendment source-unit compilation value carrier."""


from dataclasses import dataclass

from lawvm.finland.amendment_member_effect import FinlandAmendmentMemberEffectPopulation
from lawvm.finland.compiled_exact_section_replace import (
    FinlandCompiledExactSectionReplaceAccount,
)
from lawvm.finland.source_formula_carriage import FINLAND_SOURCE_FORMULA_LABELS
from lawvm.substrate.roots import leaf_hash

# Replication whole-section Replace unit-profile labels only — keep out of
# requirement.py (primary labels live on FINLAND_SOURCE_FORMULA_LABELS).
FINLAND_AMENDMENT_REPLICATION_MEMBER_LABELS: tuple[str, ...] = ("1",)

_PRIMARY_PROFILE = "fi_amendment_instruction_w3a_primary_v0"
_REPLICATION_PROFILE = "fi_amendment_instruction_w3a_replication_v0"
_VALUE_ROOT_DOMAIN = "fi.amendment_source_unit.compilation_value.v0"
_CROSSWALK_DOMAIN = "fi.amendment_source_unit.unit_crosswalk.v0"


def label_scope_for_profile(profile_id: str) -> tuple[str, ...]:
    if profile_id == _PRIMARY_PROFILE:
        return FINLAND_SOURCE_FORMULA_LABELS
    if profile_id == _REPLICATION_PROFILE:
        return FINLAND_AMENDMENT_REPLICATION_MEMBER_LABELS
    raise ValueError(f"unknown amendment-vertical profile_id: {profile_id!r}")


def compute_unit_crosswalk_root(
    *,
    member_population_root: str,
    compiled_account_root: str,
    member_labels: tuple[str, ...],
) -> str:
    return leaf_hash(
        _CROSSWALK_DOMAIN,
        {
            "member_population_root": member_population_root,
            "compiled_account_root": compiled_account_root,
            "member_labels": list(member_labels),
        },
    )


@dataclass(frozen=True, slots=True)
class FinlandAmendmentCompilationValue:
    """Positive or retained unit compilation value."""

    checked_plan_membership_ref: str
    selected_input_root: str
    label_scope: tuple[str, ...]
    member_population: FinlandAmendmentMemberEffectPopulation
    compiled_product: FinlandCompiledExactSectionReplaceAccount
    unit_crosswalk_root: str
    value_root: str

    def __post_init__(self) -> None:
        expected = leaf_hash(
            _VALUE_ROOT_DOMAIN,
            {
                "checked_plan_membership_ref": self.checked_plan_membership_ref,
                "selected_input_root": self.selected_input_root,
                "label_scope": list(self.label_scope),
                "member_population_root": self.member_population.population_root,
                "compiled_account_root": self.compiled_product.account_root,
                "unit_crosswalk_root": self.unit_crosswalk_root,
            },
        )
        if expected != self.value_root:
            raise ValueError("value_root does not match committed fields")
