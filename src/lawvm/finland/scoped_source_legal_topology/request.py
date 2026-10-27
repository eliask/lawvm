"""Scoped source→legal topology request over a produced exact source topology.

Consumes a checked ``FinlandExactSourceTopologyComputation`` and its request-
bound owned bytes / frozen-syntax admissions. Does not open archives, reselect
BSS, call fold / oracle / PIT / live legal state, or mint selected state.
"""

from dataclasses import dataclass

from lawvm.finland.enactment_genesis.request import (
    FinlandRevisionSyntaxBinding,
    admit_revision_syntax_bindings,
    revision_syntax_binding_root_for,
)
from lawvm.finland.exact_source_topology.account import (
    FinlandExactSourceTopologyComputation,
    SourceTopologyOutcome,
)
from lawvm.finland.exact_source_topology.request import (
    FI_EXACT_SOURCE_TOPOLOGY_ORIGINAL_ENACTMENT_AKN_V0,
    FinlandExactSourceTopologyRequest,
)
from lawvm.finland.exact_source_topology.syntax import (
    FI_EXACT_SOURCE_SYNTAX_FREEZE_ORIGINAL_ENACTMENT_V0,
)
from lawvm.finland.scoped_source_legal_topology.profile import (
    FI_SCOPED_SOURCE_LEGAL_TOPOLOGY_TRANSPARENT_DIRECT_SECTION_V0,
)
from lawvm.substrate.roots import leaf_hash, set_root


@dataclass(frozen=True, slots=True)
class FinlandScopedSourceLegalTopologyRequest:
    """Sealed request for scoped source→legal topology evidence (§2.2 / W4A-2)."""

    profile_id: str
    tip_pin: str
    work_id: str
    topology_profile_id: str
    parser_freeze_policy_id: str
    exact_source_topology: FinlandExactSourceTopologyComputation
    bound_topology_request_root: str
    bound_topology_account_root: str
    bound_topology_computation_root: str
    bound_topology_root: str | None
    topology_outcome: SourceTopologyOutcome
    revision_syntax_bindings: tuple[FinlandRevisionSyntaxBinding, ...]
    request_root: str


def scoped_source_legal_topology_request_root(
    *,
    profile_id: str,
    tip_pin: str,
    work_id: str,
    topology_profile_id: str,
    parser_freeze_policy_id: str,
    topology_request_root: str,
    topology_account_root: str,
    topology_computation_root: str,
    topology_root: str | None,
    topology_outcome: SourceTopologyOutcome,
    revision_syntax_bindings: tuple[FinlandRevisionSyntaxBinding, ...],
) -> str:
    return leaf_hash(
        "fi.scoped_source_legal_topology.request",
        {
            "profile_id": profile_id,
            "tip_pin": tip_pin,
            "work_id": work_id,
            "topology_profile_id": topology_profile_id,
            "parser_freeze_policy_id": parser_freeze_policy_id,
            "topology_request_root": topology_request_root,
            "topology_account_root": topology_account_root,
            "topology_computation_root": topology_computation_root,
            "topology_root": topology_root,
            "topology_outcome": str(topology_outcome),
            "revision_syntax_bindings_root": set_root(
                "fi.scoped_source_legal_topology.request.syntax_bindings",
                (binding.binding_root for binding in revision_syntax_bindings),
            ),
        },
    )


def make_scoped_source_legal_topology_request(
    *,
    tip_pin: str,
    exact_source_topology: FinlandExactSourceTopologyComputation,
    profile_id: str = FI_SCOPED_SOURCE_LEGAL_TOPOLOGY_TRANSPARENT_DIRECT_SECTION_V0,
    revision_syntax_bindings: tuple[FinlandRevisionSyntaxBinding, ...] | None = None,
) -> FinlandScopedSourceLegalTopologyRequest:
    """Seal a scoped topology-evidence request from a fixed exact-source computation."""
    topology_request: FinlandExactSourceTopologyRequest = exact_source_topology.request
    if revision_syntax_bindings is None:
        revision_syntax_bindings = admit_revision_syntax_bindings(topology_request)
    # Re-seal binding roots so a caller-supplied tuple cannot smuggle foreign roots.
    sealed_bindings = tuple(
        FinlandRevisionSyntaxBinding(
            revision_id=binding.revision_id,
            owned_bytes_digest=binding.owned_bytes_digest,
            parser_freeze_policy_id=binding.parser_freeze_policy_id,
            admission=binding.admission,
            syntax=binding.syntax,
            binding_root=revision_syntax_binding_root_for(
                revision_id=binding.revision_id,
                owned_bytes_digest=binding.owned_bytes_digest,
                parser_freeze_policy_id=binding.parser_freeze_policy_id,
                admission_root=binding.admission.admission_root,
                syntax_root=(
                    None if binding.syntax is None else binding.syntax.syntax_root
                ),
            ),
        )
        for binding in revision_syntax_bindings
    )
    request_root = scoped_source_legal_topology_request_root(
        profile_id=profile_id,
        tip_pin=tip_pin,
        work_id=topology_request.work_id,
        topology_profile_id=topology_request.profile_id,
        parser_freeze_policy_id=topology_request.parser_freeze_policy_id,
        topology_request_root=topology_request.request_root,
        topology_account_root=exact_source_topology.account.account_root,
        topology_computation_root=exact_source_topology.computation_root,
        topology_root=exact_source_topology.topology_root,
        topology_outcome=exact_source_topology.outcome,
        revision_syntax_bindings=sealed_bindings,
    )
    return FinlandScopedSourceLegalTopologyRequest(
        profile_id=profile_id,
        tip_pin=tip_pin,
        work_id=topology_request.work_id,
        topology_profile_id=topology_request.profile_id
        if topology_request.profile_id
        else FI_EXACT_SOURCE_TOPOLOGY_ORIGINAL_ENACTMENT_AKN_V0,
        parser_freeze_policy_id=topology_request.parser_freeze_policy_id
        if topology_request.parser_freeze_policy_id
        else FI_EXACT_SOURCE_SYNTAX_FREEZE_ORIGINAL_ENACTMENT_V0,
        exact_source_topology=exact_source_topology,
        bound_topology_request_root=topology_request.request_root,
        bound_topology_account_root=exact_source_topology.account.account_root,
        bound_topology_computation_root=exact_source_topology.computation_root,
        bound_topology_root=exact_source_topology.topology_root,
        topology_outcome=exact_source_topology.outcome,
        revision_syntax_bindings=sealed_bindings,
        request_root=request_root,
    )
