"""Amendment-vertical plan subject and subject-root commitment."""


from dataclasses import dataclass

from lawvm.substrate.roots import leaf_hash

FI_AMENDMENT_VERTICAL_COMPILATION_HORIZON_V0 = (
    "fi_amendment_instruction_vertical_horizon_v0"
)

_CLAIM_ROOT_DOMAIN = "fi.amendment_vertical.claim_root.v0"
_PLAN_SUBJECT_DOMAIN = "fi.amendment_vertical.plan_subject.v0"


def compute_claim_root(
    *,
    profile_id: str,
    affected_work_id: str,
    amending_work_id: str,
    tip_pin: str,
    currentness_required: bool,
) -> str:
    return leaf_hash(
        _CLAIM_ROOT_DOMAIN,
        {
            "profile_id": profile_id,
            "affected_work_id": affected_work_id,
            "amending_work_id": amending_work_id,
            "tip_pin": tip_pin,
            "currentness_required": currentness_required,
        },
    )


def compute_plan_subject_root(
    *,
    profile_id: str,
    claim_root: str,
    selected_set_root: str,
    selection_decision_root: str,
    selected_read_population_root: str,
    selected_input_population_root: str,
    compilation_horizon_id: str,
    inter_source_dependency_account_root: str,
    policy_exclusion_population_root: str,
    effective_policy_fingerprint: str | None,
) -> str:
    return leaf_hash(
        _PLAN_SUBJECT_DOMAIN,
        {
            "profile_id": profile_id,
            "claim_root": claim_root,
            "selected_set_root": selected_set_root,
            "selection_decision_root": selection_decision_root,
            "selected_read_population_root": selected_read_population_root,
            "selected_input_population_root": selected_input_population_root,
            "compilation_horizon_id": compilation_horizon_id,
            "inter_source_dependency_account_root": inter_source_dependency_account_root,
            "policy_exclusion_population_root": policy_exclusion_population_root,
            "effective_policy_fingerprint": effective_policy_fingerprint,
        },
    )


@dataclass(frozen=True, slots=True)
class FinlandAmendmentVerticalPlanSubject:
    """Commits one planning instance for the amendment vertical."""

    profile_id: str
    claim_root: str
    selected_set_root: str
    selection_decision_root: str
    selected_read_population_root: str
    selected_input_population_root: str
    compilation_horizon_id: str
    inter_source_dependency_account_root: str
    policy_exclusion_population_root: str
    effective_policy_fingerprint: str | None
    plan_subject_root: str

    def __post_init__(self) -> None:
        recomputed = compute_plan_subject_root(
            profile_id=self.profile_id,
            claim_root=self.claim_root,
            selected_set_root=self.selected_set_root,
            selection_decision_root=self.selection_decision_root,
            selected_read_population_root=self.selected_read_population_root,
            selected_input_population_root=self.selected_input_population_root,
            compilation_horizon_id=self.compilation_horizon_id,
            inter_source_dependency_account_root=(
                self.inter_source_dependency_account_root
            ),
            policy_exclusion_population_root=self.policy_exclusion_population_root,
            effective_policy_fingerprint=self.effective_policy_fingerprint,
        )
        if recomputed != self.plan_subject_root:
            raise ValueError("plan_subject_root does not match committed fields")
