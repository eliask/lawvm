"""Inter-source dependency closure and policy exclusions (D2)."""


from dataclasses import dataclass
from typing import Literal

from lawvm.substrate.roots import leaf_hash, set_root

FI_AMENDMENT_INSTRUCTION_W3A_V0_SOURCE_ONLY_CLOSURE = (
    "fi_amendment_instruction_w3a_v0_source_only_closure"
)

_EXCLUSION_ROW_DOMAIN = "fi.amendment_vertical.policy_exclusion_row.v0"
_EXCLUSION_POP_DOMAIN = "fi.amendment_vertical.policy_exclusion_population.v0"
_INTER_SOURCE_ACCOUNT_DOMAIN = "fi.amendment_vertical.inter_source_dependency.v0"
_CLOSURE_EVIDENCE_DOMAIN = "fi.amendment_vertical.closure_evidence.v0"

PolicyExclusionSubject = Literal["base_source_role", "standalone_instrument_role"]


@dataclass(frozen=True, slots=True)
class FinlandSourcePlanPolicyExclusionRow:
    exclusion_subject: PolicyExclusionSubject
    reason_code: str
    policy_ref: str
    exclusion_row_root: str

    def __post_init__(self) -> None:
        expected = leaf_hash(
            _EXCLUSION_ROW_DOMAIN,
            {
                "exclusion_subject": self.exclusion_subject,
                "reason_code": self.reason_code,
                "policy_ref": self.policy_ref,
            },
        )
        if expected != self.exclusion_row_root:
            raise ValueError("exclusion_row_root does not match committed fields")


@dataclass(frozen=True, slots=True)
class FinlandAmendmentVerticalInterSourceDependencyAccount:
    """Finite inter-source graph + closure witness for this vertical."""

    declared_nodes: tuple[()]  # v0: empty only under source-only closure
    declared_edges: tuple[()]
    closure_rule_id: str
    closure_evidence_root: str
    account_root: str
    policy_exclusion_rows: tuple[FinlandSourcePlanPolicyExclusionRow, ...]
    policy_exclusion_population_root: str

    def __post_init__(self) -> None:
        if self.declared_nodes != ():
            raise ValueError("v0 inter-source nodes must be empty under source-only closure")
        if self.declared_edges != ():
            raise ValueError("v0 inter-source edges must be empty under source-only closure")


def build_source_only_inter_source_dependency_account(
    *,
    profile_id: str,
    selected_input_root: str | None,
) -> FinlandAmendmentVerticalInterSourceDependencyAccount:
    """Empty inter-source graph with written source-only closure witness."""
    closure_evidence_root = leaf_hash(
        _CLOSURE_EVIDENCE_DOMAIN,
        {
            "closure_rule_id": FI_AMENDMENT_INSTRUCTION_W3A_V0_SOURCE_ONLY_CLOSURE,
            "profile_id": profile_id,
            "selected_input_root": selected_input_root,
        },
    )
    exclusions = (
        FinlandSourcePlanPolicyExclusionRow(
            exclusion_subject="base_source_role",
            reason_code="amendment_vertical_only_v0",
            policy_ref="fi_amendment_instruction_w3a_exact_compilation_policy_v0",
            exclusion_row_root=leaf_hash(
                _EXCLUSION_ROW_DOMAIN,
                {
                    "exclusion_subject": "base_source_role",
                    "reason_code": "amendment_vertical_only_v0",
                    "policy_ref": (
                        "fi_amendment_instruction_w3a_exact_compilation_policy_v0"
                    ),
                },
            ),
        ),
        FinlandSourcePlanPolicyExclusionRow(
            exclusion_subject="standalone_instrument_role",
            reason_code="amendment_vertical_only_v0",
            policy_ref="fi_amendment_instruction_w3a_exact_compilation_policy_v0",
            exclusion_row_root=leaf_hash(
                _EXCLUSION_ROW_DOMAIN,
                {
                    "exclusion_subject": "standalone_instrument_role",
                    "reason_code": "amendment_vertical_only_v0",
                    "policy_ref": (
                        "fi_amendment_instruction_w3a_exact_compilation_policy_v0"
                    ),
                },
            ),
        ),
    )
    policy_exclusion_population_root = set_root(
        _EXCLUSION_POP_DOMAIN,
        (row.exclusion_row_root for row in exclusions),
    )
    account_root = leaf_hash(
        _INTER_SOURCE_ACCOUNT_DOMAIN,
        {
            "closure_rule_id": FI_AMENDMENT_INSTRUCTION_W3A_V0_SOURCE_ONLY_CLOSURE,
            "closure_evidence_root": closure_evidence_root,
            "nodes": [],
            "edges": [],
            "policy_exclusion_population_root": policy_exclusion_population_root,
        },
    )
    return FinlandAmendmentVerticalInterSourceDependencyAccount(
        declared_nodes=(),
        declared_edges=(),
        closure_rule_id=FI_AMENDMENT_INSTRUCTION_W3A_V0_SOURCE_ONLY_CLOSURE,
        closure_evidence_root=closure_evidence_root,
        account_root=account_root,
        policy_exclusion_rows=exclusions,
        policy_exclusion_population_root=policy_exclusion_population_root,
    )
