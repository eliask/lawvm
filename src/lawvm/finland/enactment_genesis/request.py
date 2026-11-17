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
    BaseSourceSetFrontierTerminal,
    BaseSourceSetFullWorkClaim,
    BaseSourceRoleRow,
    BaseCompartmentRow,
    FinlandBaseSourceSetAccount,
    FinlandBaseSourceSetComputation,
)
from lawvm.finland.base_source_set.request import (
    BaseSourceHorizon,
    FinlandBaseSourceSetRequest,
    FinlandSelectedBaseSourceUse,
    FinlandBaseSourceReadBinding,
    BaseSourceSetClaimedScope,
)
from lawvm.finland.exact_source_topology.account import (
    FinlandExactSourceTopologyComputation,
)
from lawvm.finland.exact_source_topology.request import (
    FI_EXACT_SOURCE_TOPOLOGY_ORIGINAL_ENACTMENT_AKN_V0,
    FinlandExactSourceTopologyRequest,
    _require_immutable_selected_use,
    _require_immutable_read_binding,
)
from lawvm.finland.exact_source_topology.syntax import (
    FI_EXACT_SOURCE_SYNTAX_FREEZE_ORIGINAL_ENACTMENT_V0,
    FinlandFrozenSourceSyntax,
    FinlandFrozenSyntaxAdmission,
    admit_finland_frozen_source_syntax,
)
from lawvm.finland.base_source_set.roles import BaseSourceRole, BaseSourceRoleTerminal
from lawvm.finland.base_source_set.compartments import BaseCompartmentKind, BaseCompartmentDisposition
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

    def __post_init__(self) -> None:
        if (
            type(self.kind) is not PredecessorObservationKind
            or (self.topology_marker is not None and type(self.topology_marker) is not str)
            or (self.normalization_marker is not None and type(self.normalization_marker) is not str)
            or any(type(value) is not str for value in (self.observation_id, self.fingerprint))
            or (type(self.frontier_marker) is not bool)
        ):
            raise TypeError("PredecessorObservationRow requires exact immutable fields")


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

    def __post_init__(self) -> None:
        if (
            type(self.admission) is not FinlandFrozenSyntaxAdmission
            or (self.syntax is not None and type(self.syntax) is not FinlandFrozenSourceSyntax)
            or any(
                type(value) is not str
                for value in (
                    self.revision_id,
                    self.owned_bytes_digest,
                    self.parser_freeze_policy_id,
                    self.binding_root,
                )
            )
        ):
            raise TypeError("FinlandRevisionSyntaxBinding requires exact immutable fields")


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

    def __post_init__(self) -> None:
        if type(self.revision_syntax_bindings) is not tuple or any(
            type(item) is not FinlandRevisionSyntaxBinding for item in self.revision_syntax_bindings
        ):
            raise TypeError(
                "FinlandEnactmentGenesisRequest.revision_syntax_bindings must be deeply immutable tuple[FinlandRevisionSyntaxBinding, ...]"
            )
        if type(self.predecessor_observations) is not tuple or any(
            type(item) is not PredecessorObservationRow for item in self.predecessor_observations
        ):
            raise TypeError(
                "FinlandEnactmentGenesisRequest.predecessor_observations must be deeply immutable tuple[PredecessorObservationRow, ...]"
            )
        if type(self.exact_negative_absence_rule_ids) is not tuple or any(
            type(item) is not str for item in self.exact_negative_absence_rule_ids
        ):
            raise TypeError(
                "FinlandEnactmentGenesisRequest.exact_negative_absence_rule_ids must be deeply immutable tuple[str, ...]"
            )
        if type(self.allow_collapse_rule_ids) is not tuple or any(
            type(item) is not str for item in self.allow_collapse_rule_ids
        ):
            raise TypeError(
                "FinlandEnactmentGenesisRequest.allow_collapse_rule_ids must be deeply immutable tuple[str, ...]"
            )
        if (
            type(self.claimed_scope) is not BaseSourceSetClaimedScope
            or type(self.source_horizon) is not BaseSourceHorizon
            or type(self.base_source_set) is not FinlandBaseSourceSetComputation
            or (self.bound_bss_source_set_root is not None and type(self.bound_bss_source_set_root) is not str)
            or (type(self.exact_source_topology) is not FinlandExactSourceTopologyComputation)
            or (self.bound_topology_root is not None and type(self.bound_topology_root) is not str)
            or any(
                type(value) is not str
                for value in (
                    self.profile_id,
                    self.tip_pin,
                    self.work_id,
                    self.bound_bss_account_root,
                    self.bound_bss_claim_root,
                    self.bound_topology_request_root,
                    self.bound_topology_account_root,
                    self.bound_topology_computation_root,
                    self.interpretation_observation_policy_id,
                    self.plain_direct_section_content_profile_id,
                    self.request_root,
                )
            )
        ):
            raise TypeError("FinlandEnactmentGenesisRequest requires exact immutable fields")
        _require_immutable_base_source_set(self.base_source_set)


def _require_immutable_base_source_set(bss: FinlandBaseSourceSetComputation) -> None:
    """Admit the external BSS graph without changing its owner or copying it."""
    if type(bss.request) is not FinlandBaseSourceSetRequest:
        raise TypeError("FinlandBaseSourceSetComputation.request must be deeply immutable FinlandBaseSourceSetRequest")
    if type(bss.outcome) is not BaseSourceSetOutcome:
        raise TypeError("FinlandBaseSourceSetComputation.outcome must be deeply immutable BaseSourceSetOutcome")
    if type(bss.account) is not FinlandBaseSourceSetAccount:
        raise TypeError("FinlandBaseSourceSetComputation.account must be deeply immutable FinlandBaseSourceSetAccount")
    if bss.source_set_root is not None and type(bss.source_set_root) is not str:
        raise TypeError("FinlandBaseSourceSetComputation.source_set_root must be deeply immutable str | None")
    if type(bss.claim_root) is not str:
        raise TypeError("FinlandBaseSourceSetComputation.claim_root must be an exact str")

    request = bss.request
    account = bss.account
    if type(request.claimed_scope) is not BaseSourceSetClaimedScope:
        raise TypeError("FinlandBaseSourceSetRequest.claimed_scope must be deeply immutable BaseSourceSetClaimedScope")
    if type(request.source_horizon) is not BaseSourceHorizon:
        raise TypeError("FinlandBaseSourceSetRequest.source_horizon must be deeply immutable BaseSourceHorizon")
    if type(request.declared_roles) is not tuple or any(
        type(item) is not BaseSourceRole for item in request.declared_roles
    ):
        raise TypeError(
            "FinlandBaseSourceSetRequest.declared_roles must be deeply immutable tuple[BaseSourceRole, ...]"
        )
    if type(request.declared_compartments) is not tuple or any(
        type(item) is not BaseCompartmentKind for item in request.declared_compartments
    ):
        raise TypeError(
            "FinlandBaseSourceSetRequest.declared_compartments must be deeply immutable tuple[BaseCompartmentKind, ...]"
        )
    if type(request.selected_uses) is not tuple or any(
        type(item) is not FinlandSelectedBaseSourceUse for item in request.selected_uses
    ):
        raise TypeError(
            "FinlandBaseSourceSetRequest.selected_uses must be deeply immutable tuple[FinlandSelectedBaseSourceUse, ...]"
        )
    if type(request.read_bindings) is not tuple or any(
        type(item) is not FinlandBaseSourceReadBinding for item in request.read_bindings
    ):
        raise TypeError(
            "FinlandBaseSourceSetRequest.read_bindings must be deeply immutable tuple[FinlandBaseSourceReadBinding, ...]"
        )
    if type(request.later_amendment_digests) is not tuple or any(
        type(item) is not str for item in request.later_amendment_digests
    ):
        raise TypeError("FinlandBaseSourceSetRequest.later_amendment_digests must be deeply immutable tuple[str, ...]")
    if request.unresolved_owned_digest is not None and type(request.unresolved_owned_digest) is not str:
        raise TypeError("FinlandBaseSourceSetRequest.unresolved_owned_digest must be deeply immutable str | None")
    if request.unresolved_owned_revision_id is not None and type(request.unresolved_owned_revision_id) is not str:
        raise TypeError("FinlandBaseSourceSetRequest.unresolved_owned_revision_id must be deeply immutable str | None")
    if any(
        type(value) is not str
        for value in (
            request.profile_id,
            request.tip_pin,
            request.work_id,
            request.request_root,
        )
    ):
        raise TypeError("FinlandBaseSourceSetRequest requires exact str fields")
    for use in request.selected_uses:
        _require_immutable_selected_use(use)
    for binding in request.read_bindings:
        _require_immutable_read_binding(binding)
    if type(account.role_rows) is not tuple or any(type(item) is not BaseSourceRoleRow for item in account.role_rows):
        raise TypeError("FinlandBaseSourceSetAccount.role_rows must be deeply immutable tuple[BaseSourceRoleRow, ...]")
    if type(account.compartment_rows) is not tuple or any(
        type(item) is not BaseCompartmentRow for item in account.compartment_rows
    ):
        raise TypeError(
            "FinlandBaseSourceSetAccount.compartment_rows must be deeply immutable tuple[BaseCompartmentRow, ...]"
        )
    if type(account.source_horizon) is not BaseSourceHorizon:
        raise TypeError("FinlandBaseSourceSetAccount.source_horizon must be deeply immutable BaseSourceHorizon")
    if type(account.frontier_terminal) is not BaseSourceSetFrontierTerminal:
        raise TypeError(
            "FinlandBaseSourceSetAccount.frontier_terminal must be deeply immutable BaseSourceSetFrontierTerminal"
        )
    if type(account.full_work_claim) is not BaseSourceSetFullWorkClaim:
        raise TypeError(
            "FinlandBaseSourceSetAccount.full_work_claim must be deeply immutable BaseSourceSetFullWorkClaim"
        )
    if any(
        type(value) is not int
        for value in (
            account.declared_role_count,
            account.bound_count,
            account.not_applicable_count,
            account.unavailable_count,
            account.ambiguous_count,
            account.contradicted_count,
            account.declared_compartment_count,
            account.included_legal_count,
            account.evidence_only_count,
            account.publication_only_count,
            account.outside_scoped_count,
            account.compartment_unavailable_count,
            account.unclassified_count,
            account.compartment_contradicted_count,
        )
    ):
        raise TypeError("FinlandBaseSourceSetAccount requires exact int fields")
    if type(account.account_root) is not str:
        raise TypeError("FinlandBaseSourceSetAccount.account_root must be an exact str")

    for row in account.role_rows:
        if type(row.role) is not BaseSourceRole:
            raise TypeError("BaseSourceRoleRow.role must be deeply immutable BaseSourceRole")
        if type(row.terminal) is not BaseSourceRoleTerminal:
            raise TypeError("BaseSourceRoleRow.terminal must be deeply immutable BaseSourceRoleTerminal")
        if row.selected_use_root is not None and type(row.selected_use_root) is not str:
            raise TypeError("BaseSourceRoleRow.selected_use_root must be deeply immutable str | None")
        if row.content_digest is not None and type(row.content_digest) is not str:
            raise TypeError("BaseSourceRoleRow.content_digest must be deeply immutable str | None")
        if row.revision_id is not None and type(row.revision_id) is not str:
            raise TypeError("BaseSourceRoleRow.revision_id must be deeply immutable str | None")
    for row in account.compartment_rows:
        if type(row.compartment) is not BaseCompartmentKind:
            raise TypeError("BaseCompartmentRow.compartment must be deeply immutable BaseCompartmentKind")
        if type(row.disposition) is not BaseCompartmentDisposition:
            raise TypeError("BaseCompartmentRow.disposition must be deeply immutable BaseCompartmentDisposition")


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
