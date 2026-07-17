"""Promotion-chain core carriers plus transitional apply-path integrity checks.

The content-addressed carriers and pure permit minter are intentionally not wired
into replay/apply. Existing ``ExecutionAuthorization`` checks remain unchanged.
"""

from __future__ import annotations

from dataclasses import dataclass

from lawvm.core.execution_authorization import ExecutionAuthorization
from lawvm.core.promotion_chain_carriers import (
    AdjudicationDecision,
    AdjudicationStatus,
    AssessmentStatus,
    AuthorizationAssessment,
    CandidateClaim,
    CanonicalJsonError,
    DependencyHead,
    DependencyStatus,
    DeterminismStatus,
    DryRunStatus,
    DryRunTransitionProof,
    EffectiveTimeScope,
    JsonValue,
    LEGACY_EXECUTION_PERMIT_SCHEMA,
    LegacyExecutionPermitRejected,
    LegacyExecutionPermitV1,
    PayloadMaterialityKind,
    PermitConsumptionSemantics,
    PermitMintRejection,
    PermitMintRejectionCode,
    PermitMintResult,
    PermitMintStatus,
    PromotionDossier,
    PromotionResidual,
    ProofCheckStatus,
    canonical_json_bytes,
    canonical_json_hash,
    content_address,
    is_content_hash,
    mint_execution_permit,
    reject_legacy_execution_permit,
)

PROMOTION_CHAIN_LINKS: tuple[str, ...] = (
    "source_witness",
    "candidate_claim",
    "execution_authorization",
    "dry_run_proof",
    "agreement_row",
)


@dataclass(frozen=True, slots=True)
class DerivedOpAuthorityIdentity:
    """Derived identity of the op a transitional authorization gates."""

    rule_id: str
    input_node_ids: tuple[str, ...] = ()
    action_family: str = ""

    def __post_init__(self) -> None:
        object.__setattr__(self, "rule_id", str(self.rule_id or ""))
        object.__setattr__(
            self, "input_node_ids", tuple(str(n) for n in self.input_node_ids)
        )
        object.__setattr__(self, "action_family", str(self.action_family or ""))


def derive_op_authority_identity(
    *,
    op_id: str,
    target_address_key: tuple[tuple[str, str], ...] = (),
    action_family: str = "",
) -> DerivedOpAuthorityIdentity:
    """Derive the identity fields currently available on a resolved operation."""

    input_node_ids = tuple(
        f"{kind}:{label}" for kind, label in target_address_key if kind
    )
    return DerivedOpAuthorityIdentity(
        rule_id=str(op_id or "").strip(),
        input_node_ids=input_node_ids,
        action_family=str(action_family or ""),
    )


@dataclass(frozen=True, slots=True)
class AuthorizationScopeMatch:
    """Result of the transitional PROMOTE-02 authorization scope check."""

    matched: bool
    bound_rule_id: str
    derived_rule_id: str
    reason: str = ""
    unbound_identity_components: tuple[str, ...] = ()


PROMOTE02_UNBOUND_IDENTITY_COMPONENTS: tuple[str, ...] = (
    "input_node_ids",
    "policy_id",
    "candidate_set_hash",
)


def check_authorization_scope_match(
    authorization: ExecutionAuthorization,
    derived: DerivedOpAuthorityIdentity,
) -> AuthorizationScopeMatch:
    """Check the currently representable op-id binding without overclaiming."""

    bound = str(authorization.authorization_rule_id or "")
    derived_rule_id = str(derived.rule_id or "")
    if not bound:
        return AuthorizationScopeMatch(
            matched=False,
            bound_rule_id=bound,
            derived_rule_id=derived_rule_id,
            reason="authorization binds no rule_id; cannot establish scope",
            unbound_identity_components=PROMOTE02_UNBOUND_IDENTITY_COMPONENTS,
        )
    if not derived_rule_id:
        return AuthorizationScopeMatch(
            matched=False,
            bound_rule_id=bound,
            derived_rule_id=derived_rule_id,
            reason="op carries no derived rule_id (op_id) to bind authorization to",
            unbound_identity_components=PROMOTE02_UNBOUND_IDENTITY_COMPONENTS,
        )
    if bound != derived_rule_id:
        return AuthorizationScopeMatch(
            matched=False,
            bound_rule_id=bound,
            derived_rule_id=derived_rule_id,
            reason=(
                "authorization bound rule_id does not equal the op's derived "
                "identity rule_id — authority minted for a different op "
                "(smuggled authority, PROMOTE-02 / §1.5 authority analogue)"
            ),
            unbound_identity_components=PROMOTE02_UNBOUND_IDENTITY_COMPONENTS,
        )
    return AuthorizationScopeMatch(
        matched=True,
        bound_rule_id=bound,
        derived_rule_id=derived_rule_id,
        reason="",
        unbound_identity_components=PROMOTE02_UNBOUND_IDENTITY_COMPONENTS,
    )


@dataclass(frozen=True, slots=True)
class PromotionChainLinks:
    """Transitional snapshot of materialized links on the current apply path."""

    source_witness: bool
    candidate_claim: bool
    execution_authorization: bool
    dry_run_proof: bool
    agreement_row: bool
    unmaterialized_links: tuple[str, ...] = ()

    def _link_flags(self) -> dict[str, bool]:
        return {
            "source_witness": self.source_witness,
            "candidate_claim": self.candidate_claim,
            "execution_authorization": self.execution_authorization,
            "dry_run_proof": self.dry_run_proof,
            "agreement_row": self.agreement_row,
        }

    def present(self, link: str) -> bool:
        return bool(self._link_flags().get(link, False))

    def materialized_links(self) -> tuple[str, ...]:
        unmaterialized = set(self.unmaterialized_links)
        return tuple(
            link for link in PROMOTION_CHAIN_LINKS if link not in unmaterialized
        )


@dataclass(frozen=True, slots=True)
class PromotionChainVerdict:
    """Result of the transitional CHAIN-01/CHAIN-02 snapshot check."""

    complete: bool
    monotone: bool
    missing_links: tuple[str, ...] = ()
    accumulation_links: tuple[str, ...] = ()
    unmaterialized_links: tuple[str, ...] = ()
    reason: str = ""


def check_promotion_chain(links: PromotionChainLinks) -> PromotionChainVerdict:
    """Check completeness and monotonicity over currently materialized links."""

    materialized = links.materialized_links()
    materialized_set = set(materialized)
    missing = tuple(link for link in materialized if not links.present(link))
    complete = not missing

    accumulation: list[str] = []
    seen_present = True
    for link in PROMOTION_CHAIN_LINKS:
        if link not in materialized_set:
            continue
        present = links.present(link)
        if present and not seen_present:
            accumulation.append(link)
        if not present:
            seen_present = False
    monotone = not accumulation

    reasons: list[str] = []
    if missing:
        reasons.append(
            "promotion chain incomplete: missing materialized link(s) "
            f"{list(missing)} (CHAIN-01)"
        )
    if accumulation:
        reasons.append(
            "promotion chain acquired authority by accumulation: link(s) "
            f"{accumulation} present with an absent materialized predecessor "
            "(CHAIN-02, never by accumulation)"
        )
    return PromotionChainVerdict(
        complete=complete,
        monotone=monotone,
        missing_links=missing,
        accumulation_links=tuple(accumulation),
        unmaterialized_links=tuple(links.unmaterialized_links),
        reason="; ".join(reasons),
    )


@dataclass(frozen=True, slots=True)
class DownchainRetractionVerdict:
    """Result of the transitional one-hop retraction-propagation check."""

    immediate_consumers_reopened: bool
    stale_downstream: tuple[str, ...] = ()
    multi_hop_residual: str = ""
    reason: str = ""


PROMOTE01_MULTI_HOP_RESIDUAL: str = (
    "EV-09 propagates retraction to the immediate consuming build only "
    "(one hop); multi-hop sub-chain propagation (build -> downstream build "
    "-> ...) is unrepresentable without a typed inter-link consumption edge "
    "the apply path does not emit yet"
)


def check_downchain_retraction_reopened(
    *,
    retracted_link: str,
    downstream_links: tuple[str, ...],
    reopened_links: frozenset[str],
) -> DownchainRetractionVerdict:
    """Check that every represented downstream consumer was reopened/tainted."""

    stale = tuple(link for link in downstream_links if link not in reopened_links)
    immediate_ok = not stale
    reason = ""
    if stale:
        reason = (
            f"retracted link {retracted_link!r} has downstream link(s) "
            f"{list(stale)} left standing without reopen/taint "
            "(PROMOTE-01 stale-downstream)"
        )
    return DownchainRetractionVerdict(
        immediate_consumers_reopened=immediate_ok,
        stale_downstream=stale,
        multi_hop_residual=PROMOTE01_MULTI_HOP_RESIDUAL,
        reason=reason,
    )


__all__ = [
    "CanonicalJsonError",
    "JsonValue",
    "canonical_json_bytes",
    "canonical_json_hash",
    "content_address",
    "is_content_hash",
    "PayloadMaterialityKind",
    "AssessmentStatus",
    "DryRunStatus",
    "ProofCheckStatus",
    "DeterminismStatus",
    "AdjudicationStatus",
    "DependencyStatus",
    "PermitConsumptionSemantics",
    "PermitMintStatus",
    "PermitMintRejectionCode",
    "EffectiveTimeScope",
    "DependencyHead",
    "PromotionResidual",
    "CandidateClaim",
    "AuthorizationAssessment",
    "DryRunTransitionProof",
    "AdjudicationDecision",
    "PromotionDossier",
    "LegacyExecutionPermitV1",
    "LegacyExecutionPermitRejected",
    "LEGACY_EXECUTION_PERMIT_SCHEMA",
    "reject_legacy_execution_permit",
    "PermitMintRejection",
    "PermitMintResult",
    "mint_execution_permit",
    "PROMOTION_CHAIN_LINKS",
    "DerivedOpAuthorityIdentity",
    "derive_op_authority_identity",
    "AuthorizationScopeMatch",
    "PROMOTE02_UNBOUND_IDENTITY_COMPONENTS",
    "check_authorization_scope_match",
    "PromotionChainLinks",
    "PromotionChainVerdict",
    "check_promotion_chain",
    "DownchainRetractionVerdict",
    "PROMOTE01_MULTI_HOP_RESIDUAL",
    "check_downchain_retraction_reopened",
]
