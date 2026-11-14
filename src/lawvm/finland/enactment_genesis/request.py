"""Exact Finland enactment-genesis request over a frozen base-source-set.

Consumes an already-computed ``FinlandBaseSourceSetComputation``, a checked
``FinlandExactSourceTopologyComputation`` under exact BSS content
correspondence, and revision-bound frozen-syntax admissions. Does not open
archives, call BSS role recomputation, chapter seed, replay, timeline, PIT,
or oracle code.
"""

from dataclasses import dataclass
from enum import StrEnum

from lawvm.finland.base_source_set.account import (
    BaseSourceSetOutcome,
    FinlandBaseSourceSetComputation,
)
from lawvm.finland.base_source_set.request import (
    BaseSourceHorizon,
    BaseSourceSetClaimedScope,
)
from lawvm.finland.exact_source_topology.account import (
    FinlandExactSourceTopologyComputation,
)
from lawvm.finland.exact_source_topology.request import (
    FI_EXACT_SOURCE_TOPOLOGY_ORIGINAL_ENACTMENT_AKN_V0,
    FinlandExactSourceTopologyRequest,
)
from lawvm.finland.exact_source_topology.syntax import (
    FI_EXACT_SOURCE_SYNTAX_FREEZE_ORIGINAL_ENACTMENT_V0,
    FinlandFrozenSourceSyntax,
    FinlandFrozenSyntaxAdmission,
    admit_finland_frozen_source_syntax,
)
from lawvm.substrate.roots import leaf_hash, set_root

FI_ENACTMENT_GENESIS_ORIGINAL_ENACTMENT_PROFILE_V0 = (
    "fi_enactment_genesis_original_enactment_observation_v0"
)

# Distinct versioned observation-interpretation policy (not a LegalStateValue
# construction profile; compatible with the original-enactment genesis profile).
# v0: disposition + residual reason/snippet only (superseded; unsupported).
FI_ENACTMENT_GENESIS_INTERPRETATION_OBSERVATION_V0 = (
    "fi_enactment_genesis_interpretation_observation_v0"
)
# v1: residual scope association + exact local frozen-syntax witnesses;
# newly emitted facet rows are canonicalized under revision_id order with
# source occurrence/child order retained within each revision (not transport
# attempt enumeration).
FI_ENACTMENT_GENESIS_INTERPRETATION_OBSERVATION_V1 = (
    "fi_enactment_genesis_interpretation_observation_v1"
)

# Bounded plain direct-section content profile (unplaced IRNode bank; not a
# LegalStateValue / cut-3 construction profile; distinct from observation-v1).
FI_PLAIN_DIRECT_SECTION_CONTENT_V1 = "fi_plain_direct_section_content_v1"
FI_PLAIN_DIRECT_SECTION_HEADING_OPTIONAL_V1 = (
    "fi_plain_direct_section_heading_optional_v1"
)

# Body-fragment composition profiles (cut-2 / cut-3 / cut-4 / join). Observation
# genesis remains a distinct floor; these ids do not mint CheckedFinlandBaseOrigin.
FI_PLAIN_SECTION_BODY_FRAGMENT_ELABORATION_V1 = (
    "fi_plain_section_body_fragment_elaboration_v1"
)
FI_ENACTMENT_GENESIS_CONTRIBUTION_CONSTRUCTION_V1 = (
    "fi_enactment_genesis_contribution_construction_v1"
)
FI_ENACTMENT_GENESIS_PROGRAMME_CLOSURE_V1 = (
    "fi_enactment_genesis_programme_closure_v1"
)
FI_PLAIN_SECTION_BODY_FRAGMENT_ORIGIN_COMPOSITION_V1 = (
    "fi_plain_section_body_fragment_origin_composition_v1"
)
# Scoped original BODY successor: all declared source section requirements,
# pure legal contribution commitments and construction-profile validation.
# The original-source horizon, non-BODY compartments and actual initial
# legal states remain separate. Historical plain-five profiles stay explicit.
FI_ORIGINAL_BODY_GENESIS_PROGRAMME_V1 = "fi_original_body_genesis_programme_v1"


class PredecessorObservationKind(StrEnum):
    BASE_IR_LOCUS = "base_ir_locus"
    TIMELINE_BASE_SEED_ROW = "timeline_base_seed_row"


@dataclass(frozen=True, slots=True)
class PredecessorObservationRow:
    """Observation-only predecessor fingerprint for delta classification.

    Carries a supplied fingerprint from ``ctx.base_ir`` locus inventory or
    ``TimelineBaseSeedAccount`` seeded-occurrence observation — never authority
    to mint genesis members.
    """

    observation_id: str
    kind: PredecessorObservationKind
    fingerprint: str
    topology_marker: str | None
    normalization_marker: str | None
    frontier_marker: bool


@dataclass(frozen=True, slots=True)
class FinlandRevisionSyntaxBinding:
    """Nominal adapter: revision → genuine frozen-syntax admission.

    Carries the trusted freezer product over request-bound owned bytes. Not a
    second source-topology model; receivers re-admit bytes under the same
    policy and require digest/policy/syntax-root correspondence.
    """

    revision_id: str
    owned_bytes_digest: str
    parser_freeze_policy_id: str
    admission: FinlandFrozenSyntaxAdmission
    syntax: FinlandFrozenSourceSyntax | None
    binding_root: str


@dataclass(frozen=True, slots=True)
class FinlandEnactmentGenesisRequest:
    profile_id: str
    tip_pin: str
    work_id: str
    claimed_scope: BaseSourceSetClaimedScope
    source_horizon: BaseSourceHorizon
    base_source_set: FinlandBaseSourceSetComputation
    bound_bss_account_root: str
    bound_bss_source_set_root: str | None
    bound_bss_claim_root: str
    exact_source_topology: FinlandExactSourceTopologyComputation
    bound_topology_request_root: str
    bound_topology_account_root: str
    bound_topology_computation_root: str
    bound_topology_root: str | None
    revision_syntax_bindings: tuple[FinlandRevisionSyntaxBinding, ...]
    predecessor_observations: tuple[PredecessorObservationRow, ...]
    exact_negative_absence_rule_ids: tuple[str, ...]
    allow_collapse_rule_ids: tuple[str, ...]
    interpretation_observation_policy_id: str
    plain_direct_section_content_profile_id: str
    request_root: str


def predecessor_observation_leaf(row: PredecessorObservationRow) -> str:
    return leaf_hash(
        "fi.enactment_genesis.predecessor_observation",
        {
            "observation_id": row.observation_id,
            "kind": str(row.kind),
            "fingerprint": row.fingerprint,
            "topology_marker": row.topology_marker,
            "normalization_marker": row.normalization_marker,
            "frontier_marker": row.frontier_marker,
        },
    )


def revision_syntax_binding_root_for(
    *,
    revision_id: str,
    owned_bytes_digest: str,
    parser_freeze_policy_id: str,
    admission_root: str,
    syntax_root: str | None,
) -> str:
    return leaf_hash(
        "fi.enactment_genesis.revision_syntax_binding",
        {
            "revision_id": revision_id,
            "owned_bytes_digest": owned_bytes_digest,
            "parser_freeze_policy_id": parser_freeze_policy_id,
            "admission_root": admission_root,
            "syntax_root": syntax_root,
            "policy": FI_ENACTMENT_GENESIS_ORIGINAL_ENACTMENT_PROFILE_V0,
        },
    )


def revision_syntax_binding_leaf(row: FinlandRevisionSyntaxBinding) -> str:
    return leaf_hash(
        "fi.enactment_genesis.revision_syntax_binding_leaf",
        {
            "revision_id": row.revision_id,
            "owned_bytes_digest": row.owned_bytes_digest,
            "parser_freeze_policy_id": row.parser_freeze_policy_id,
            "admission_root": row.admission.admission_root,
            "syntax_root": None if row.syntax is None else row.syntax.syntax_root,
            "binding_root": row.binding_root,
        },
    )


def admit_revision_syntax_bindings(
    topology_request: FinlandExactSourceTopologyRequest,
) -> tuple[FinlandRevisionSyntaxBinding, ...]:
    """Admit frozen syntax over each owned-byte row under the request policy."""
    bindings: list[FinlandRevisionSyntaxBinding] = []
    for row in topology_request.owned_byte_rows:
        admission = admit_finland_frozen_source_syntax(
            row.owned_bytes,
            parser_freeze_policy_id=topology_request.parser_freeze_policy_id,
        )
        syntax = admission.syntax
        binding_root = revision_syntax_binding_root_for(
            revision_id=row.revision_id,
            owned_bytes_digest=row.observed_content_digest,
            parser_freeze_policy_id=topology_request.parser_freeze_policy_id,
            admission_root=admission.admission_root,
            syntax_root=None if syntax is None else syntax.syntax_root,
        )
        bindings.append(
            FinlandRevisionSyntaxBinding(
                revision_id=row.revision_id,
                owned_bytes_digest=row.observed_content_digest,
                parser_freeze_policy_id=topology_request.parser_freeze_policy_id,
                admission=admission,
                syntax=syntax,
                binding_root=binding_root,
            )
        )
    return tuple(bindings)


def enactment_genesis_request_root(
    *,
    profile_id: str,
    tip_pin: str,
    work_id: str,
    claimed_scope: BaseSourceSetClaimedScope,
    source_horizon: BaseSourceHorizon,
    bss_claim_root: str,
    bss_account_root: str,
    bss_source_set_root: str | None,
    bss_outcome: BaseSourceSetOutcome,
    topology_request_root: str,
    topology_account_root: str,
    topology_computation_root: str,
    topology_root: str | None,
    topology_outcome: str,
    topology_profile_id: str,
    parser_freeze_policy_id: str,
    revision_syntax_bindings: tuple[FinlandRevisionSyntaxBinding, ...],
    predecessor_observations: tuple[PredecessorObservationRow, ...],
    exact_negative_absence_rule_ids: tuple[str, ...],
    allow_collapse_rule_ids: tuple[str, ...],
    interpretation_observation_policy_id: str,
    plain_direct_section_content_profile_id: str,
) -> str:
    return leaf_hash(
        "fi.enactment_genesis.request",
        {
            "profile_id": profile_id,
            "tip_pin": tip_pin,
            "work_id": work_id,
            "claimed_scope": str(claimed_scope),
            "source_horizon": str(source_horizon),
            "bss_claim_root": bss_claim_root,
            "bss_account_root": bss_account_root,
            "bss_source_set_root": bss_source_set_root,
            "bss_outcome": str(bss_outcome),
            "topology_request_root": topology_request_root,
            "topology_account_root": topology_account_root,
            "topology_computation_root": topology_computation_root,
            "topology_root": topology_root,
            "topology_outcome": topology_outcome,
            "topology_profile_id": topology_profile_id,
            "parser_freeze_policy_id": parser_freeze_policy_id,
            "revision_syntax_bindings_root": set_root(
                "fi.enactment_genesis.request.syntax_bindings",
                (
                    revision_syntax_binding_leaf(row)
                    for row in revision_syntax_bindings
                ),
            ),
            "predecessor_observations_root": set_root(
                "fi.enactment_genesis.request.predecessors",
                (
                    predecessor_observation_leaf(row)
                    for row in predecessor_observations
                ),
            ),
            "exact_negative_absence_rule_ids_root": set_root(
                "fi.enactment_genesis.request.negative_rules",
                (
                    leaf_hash(
                        "fi.enactment_genesis.negative_rule",
                        {"rule_id": rule_id},
                    )
                    for rule_id in exact_negative_absence_rule_ids
                ),
            ),
            "allow_collapse_rule_ids_root": set_root(
                "fi.enactment_genesis.request.collapse_rules",
                (
                    leaf_hash(
                        "fi.enactment_genesis.collapse_rule",
                        {"rule_id": rule_id},
                    )
                    for rule_id in allow_collapse_rule_ids
                ),
            ),
            "interpretation_observation_policy_id": (
                interpretation_observation_policy_id
            ),
            "plain_direct_section_content_profile_id": (
                plain_direct_section_content_profile_id
            ),
            "policy": FI_ENACTMENT_GENESIS_ORIGINAL_ENACTMENT_PROFILE_V0,
        },
    )


def make_enactment_genesis_request(
    *,
    tip_pin: str,
    base_source_set: FinlandBaseSourceSetComputation,
    exact_source_topology: FinlandExactSourceTopologyComputation,
    predecessor_observations: tuple[PredecessorObservationRow, ...] = (),
    exact_negative_absence_rule_ids: tuple[str, ...] = (),
    allow_collapse_rule_ids: tuple[str, ...] = (),
    profile_id: str = FI_ENACTMENT_GENESIS_ORIGINAL_ENACTMENT_PROFILE_V0,
    interpretation_observation_policy_id: str = (
        FI_ENACTMENT_GENESIS_INTERPRETATION_OBSERVATION_V1
    ),
    plain_direct_section_content_profile_id: str = (
        FI_PLAIN_DIRECT_SECTION_HEADING_OPTIONAL_V1
    ),
    revision_syntax_bindings: tuple[FinlandRevisionSyntaxBinding, ...] | None = None,
) -> FinlandEnactmentGenesisRequest:
    """Bind genesis request to frozen BSS + exact source-topology computation.

    Admits revision syntax over topology-request owned bytes when bindings are
    not supplied. Does not re-role BSS or re-enumerate source structure.
    """
    bss_request = base_source_set.request
    account_root = base_source_set.account.account_root
    source_set_root = base_source_set.source_set_root
    claim_root = base_source_set.claim_root
    topology_request = exact_source_topology.request
    if revision_syntax_bindings is None:
        revision_syntax_bindings = admit_revision_syntax_bindings(topology_request)
    request_root = enactment_genesis_request_root(
        profile_id=profile_id,
        tip_pin=tip_pin,
        work_id=bss_request.work_id,
        claimed_scope=bss_request.claimed_scope,
        source_horizon=bss_request.source_horizon,
        bss_claim_root=claim_root,
        bss_account_root=account_root,
        bss_source_set_root=source_set_root,
        bss_outcome=base_source_set.outcome,
        topology_request_root=topology_request.request_root,
        topology_account_root=exact_source_topology.account.account_root,
        topology_computation_root=exact_source_topology.computation_root,
        topology_root=exact_source_topology.topology_root,
        topology_outcome=str(exact_source_topology.outcome),
        topology_profile_id=topology_request.profile_id,
        parser_freeze_policy_id=topology_request.parser_freeze_policy_id,
        revision_syntax_bindings=revision_syntax_bindings,
        predecessor_observations=predecessor_observations,
        exact_negative_absence_rule_ids=exact_negative_absence_rule_ids,
        allow_collapse_rule_ids=allow_collapse_rule_ids,
        interpretation_observation_policy_id=interpretation_observation_policy_id,
        plain_direct_section_content_profile_id=(
            plain_direct_section_content_profile_id
        ),
    )
    return FinlandEnactmentGenesisRequest(
        profile_id=profile_id,
        tip_pin=tip_pin,
        work_id=bss_request.work_id,
        claimed_scope=bss_request.claimed_scope,
        source_horizon=bss_request.source_horizon,
        base_source_set=base_source_set,
        bound_bss_account_root=account_root,
        bound_bss_source_set_root=source_set_root,
        bound_bss_claim_root=claim_root,
        exact_source_topology=exact_source_topology,
        bound_topology_request_root=topology_request.request_root,
        bound_topology_account_root=exact_source_topology.account.account_root,
        bound_topology_computation_root=exact_source_topology.computation_root,
        bound_topology_root=exact_source_topology.topology_root,
        revision_syntax_bindings=revision_syntax_bindings,
        predecessor_observations=predecessor_observations,
        exact_negative_absence_rule_ids=exact_negative_absence_rule_ids,
        allow_collapse_rule_ids=allow_collapse_rule_ids,
        interpretation_observation_policy_id=interpretation_observation_policy_id,
        plain_direct_section_content_profile_id=(
            plain_direct_section_content_profile_id
        ),
        request_root=request_root,
    )


# Re-export pinned consumer policies for request/check correspondence.
SUPPORTED_TOPOLOGY_PROFILE_ID = FI_EXACT_SOURCE_TOPOLOGY_ORIGINAL_ENACTMENT_AKN_V0
SUPPORTED_PARSER_FREEZE_POLICY_ID = FI_EXACT_SOURCE_SYNTAX_FREEZE_ORIGINAL_ENACTMENT_V0
SUPPORTED_INTERPRETATION_OBSERVATION_POLICY_ID = (
    FI_ENACTMENT_GENESIS_INTERPRETATION_OBSERVATION_V1
)
SUPPORTED_PLAIN_DIRECT_SECTION_CONTENT_PROFILE_ID = (
    FI_PLAIN_DIRECT_SECTION_CONTENT_V1
)
SUPPORTED_PLAIN_DIRECT_SECTION_CONTENT_PROFILE_IDS = frozenset(
    {
        FI_PLAIN_DIRECT_SECTION_CONTENT_V1,
        FI_PLAIN_DIRECT_SECTION_HEADING_OPTIONAL_V1,
    }
)
