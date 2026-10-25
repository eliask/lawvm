"""Plan member rows and checked membership refs."""


from dataclasses import dataclass
from enum import StrEnum

from lawvm.substrate.roots import leaf_hash

_MEMBERSHIP_REF_DOMAIN = "fi.amendment_vertical.checked_plan_membership_ref.v0"
_PLAN_ROW_ROOT_DOMAIN = "fi.amendment_vertical.plan_row.v0"


class FinlandAmendmentSourcePlanDisposition(StrEnum):
    COMPILE_AMENDMENT_SOURCE = "CompileAmendmentSource"
    SOURCE_INPUT_UNAVAILABLE = "SourceInputUnavailable"
    SOURCE_INPUT_CONTRADICTED = "SourceInputContradicted"
    WITHHELD_BY_COMPILATION_POLICY = "WithheldByCompilationPolicy"
    WITHHELD_BY_SOURCE_DEPENDENCY = "WithheldBySourceDependency"


def checked_plan_membership_ref_for(
    *,
    plan_subject_root: str,
    requirement_id: str,
    disposition: FinlandAmendmentSourcePlanDisposition,
    selected_use_root: str | None,
    read_account_root: str | None,
    compiler_input_root: str | None,
) -> str:
    return leaf_hash(
        _MEMBERSHIP_REF_DOMAIN,
        {
            "plan_subject_root": plan_subject_root,
            "requirement_id": requirement_id,
            "disposition": disposition.value,
            "selected_use_root": selected_use_root,
            "read_account_root": read_account_root,
            "compiler_input_root": compiler_input_root,
        },
    )


def plan_row_root_for(
    *,
    requirement_id: str,
    disposition: FinlandAmendmentSourcePlanDisposition,
    selected_use_root: str | None,
    read_account_root: str | None,
    compiler_input_root: str | None,
    checked_plan_membership_ref: str,
) -> str:
    return leaf_hash(
        _PLAN_ROW_ROOT_DOMAIN,
        {
            "requirement_id": requirement_id,
            "disposition": disposition.value,
            "selected_use_root": selected_use_root,
            "read_account_root": read_account_root,
            "compiler_input_root": compiler_input_root,
            "checked_plan_membership_ref": checked_plan_membership_ref,
        },
    )


@dataclass(frozen=True, slots=True)
class FinlandAmendmentSourcePlanMember:
    """One plan row for a registered requirement."""

    requirement_id: str
    disposition: FinlandAmendmentSourcePlanDisposition
    selected_use_root: str | None
    read_account_root: str | None
    compiler_input_root: str | None
    checked_plan_membership_ref: str
    plan_row_root: str

    def __post_init__(self) -> None:
        expected_row = plan_row_root_for(
            requirement_id=self.requirement_id,
            disposition=self.disposition,
            selected_use_root=self.selected_use_root,
            read_account_root=self.read_account_root,
            compiler_input_root=self.compiler_input_root,
            checked_plan_membership_ref=self.checked_plan_membership_ref,
        )
        if expected_row != self.plan_row_root:
            raise ValueError("plan_row_root does not match committed fields")
