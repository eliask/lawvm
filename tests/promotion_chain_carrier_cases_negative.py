"""Negative permit-minting tests for promotion-chain carriers."""

from __future__ import annotations

from dataclasses import replace

import pytest

from lawvm.core.promotion_chain import (
    AdjudicationStatus,
    DependencyStatus,
    PermitMintRejectionCode,
    PermitMintResult,
    PermitMintStatus,
    PromotionResidual,
    mint_execution_permit,
)
from tests.promotion_chain_carrier_cases_core import _hash, _promotion_fixture

@pytest.mark.parametrize(
    "field_name",
    (
        "source_witness_set",
        "candidate_set",
        "candidate_claim",
        "authorization_assessment",
        "dry_run_transition_proof",
        "adjudication_decision",
    ),
)
def test_missing_carrier_returns_typed_rejection(field_name: str) -> None:
    *_, dossier = _promotion_fixture()
    incomplete = replace(dossier, **{field_name: None})
    result = mint_execution_permit(
        incomplete,
        issued_at="2026-07-16T09:00:00Z",
    )
    assert result.status is PermitMintStatus.REJECTED
    assert result.permit is None
    assert result.rejection is not None
    assert result.rejection.code is PermitMintRejectionCode.MISSING_CARRIER
    assert field_name in result.rejection.carrier


def test_carrier_hash_mismatch_returns_typed_rejection() -> None:
    *_, dossier = _promotion_fixture()
    mismatched = replace(dossier, candidate_claim_id=_hash("wrong-claim-ref"))
    result = mint_execution_permit(
        mismatched,
        issued_at="2026-07-16T09:00:00Z",
    )
    assert result.rejection is not None
    assert result.rejection.code is PermitMintRejectionCode.CARRIER_HASH_MISMATCH
    assert result.rejection.carrier == "candidate_claim"


def test_tampered_carrier_content_id_returns_typed_rejection() -> None:
    _, claim, _, _, _, dossier = _promotion_fixture()
    object.__setattr__(claim, "candidate_claim_id", _hash("tampered-claim-id"))
    result = mint_execution_permit(
        dossier,
        issued_at="2026-07-16T09:00:00Z",
    )
    assert result.rejection is not None
    assert result.rejection.code is PermitMintRejectionCode.CARRIER_HASH_MISMATCH
    assert result.rejection.carrier == "candidate_claim"


def test_open_blocking_residual_returns_typed_rejection() -> None:
    *_, dossier = _promotion_fixture()
    residual = PromotionResidual(
        code="PROMOTION.TEST_BLOCKER",
        blocking=True,
        detail_hash=_hash("blocking-residual-detail"),
    )
    blocked = replace(dossier, residuals=(residual,))
    result = mint_execution_permit(
        blocked,
        issued_at="2026-07-16T09:00:00Z",
    )
    assert result.rejection is not None
    assert result.rejection.code is PermitMintRejectionCode.BLOCKING_RESIDUAL
    assert result.rejection.residual_ids == (residual.residual_id,)


def test_rejected_adjudication_returns_typed_rejection() -> None:
    dependency, claim, assessment, proof, decision, dossier = _promotion_fixture()
    rejected_decision = replace(decision, resolution_status=AdjudicationStatus.REJECTED)
    rejected_dossier = replace(
        dossier,
        adjudication_decision=rejected_decision,
        adjudication_decision_id="",
        dependencies=(dependency,),
    )
    result = mint_execution_permit(
        rejected_dossier,
        issued_at="2026-07-16T09:00:00Z",
    )
    assert result.rejection is not None
    assert result.rejection.code is PermitMintRejectionCode.ADJUDICATION_REJECTED
    assert result.permit is None
    # Keep fixture variables live so a mistaken helper rewrite cannot silently
    # drop the exact candidate/proof bindings this negative case depends on.
    assert rejected_decision.candidate_claim_id == claim.candidate_claim_id
    assert rejected_decision.dry_run_proof_id == proof.dry_run_proof_id
    assert rejected_decision.policy_id == assessment.policy_id


@pytest.mark.parametrize(
    "resolution_status",
    (
        AdjudicationStatus.MANUAL_FRONTIER,
        AdjudicationStatus.NON_COMMENSURABLE,
        AdjudicationStatus.UNRESOLVED,
    ),
)
def test_nonterminal_adjudication_cannot_be_made_permit_eligible(
    resolution_status: AdjudicationStatus,
) -> None:
    dependency, _, _, _, decision, dossier = _promotion_fixture()
    nonterminal_decision = replace(decision, resolution_status=resolution_status)
    permissive_dossier = replace(
        dossier,
        adjudication_decision=nonterminal_decision,
        adjudication_decision_id="",
        dependencies=(dependency,),
        allowed_adjudication_statuses=(resolution_status,),
    )
    result = mint_execution_permit(
        permissive_dossier,
        issued_at="2026-07-16T09:00:00Z",
    )
    assert result.rejection is not None
    assert result.rejection.code is PermitMintRejectionCode.ADJUDICATION_NOT_ALLOWED
    assert result.rejection.actual == resolution_status.value
    assert result.permit is None


def test_retracted_dependency_returns_typed_rejection() -> None:
    dependency, _, _, _, decision, dossier = _promotion_fixture()
    retracted = replace(dependency, dependency_status=DependencyStatus.RETRACTED)
    retracted_decision = replace(decision, dependency_heads=(retracted,))
    retracted_dossier = replace(
        dossier,
        adjudication_decision=retracted_decision,
        adjudication_decision_id="",
        dependencies=(retracted,),
    )
    result = mint_execution_permit(
        retracted_dossier,
        issued_at="2026-07-16T09:00:00Z",
    )
    assert result.rejection is not None
    assert result.rejection.code is PermitMintRejectionCode.RETRACTED_DEPENDENCY
    assert result.rejection.dependency_ids == (dependency.dependency_id,)


def test_permit_minter_never_returns_none() -> None:
    *_, dossier = _promotion_fixture()
    good = mint_execution_permit(dossier, issued_at="2026-07-16T09:00:00Z")
    bad = mint_execution_permit(
        replace(dossier, dry_run_transition_proof=None),
        issued_at="2026-07-16T09:00:00Z",
    )
    assert isinstance(good, PermitMintResult)
    assert isinstance(bad, PermitMintResult)
    assert good.permit_mint_result_id == good.recompute_id()
    assert bad.permit_mint_result_id == bad.recompute_id()


__all__ = [
    name for name in globals() if name.startswith("test_")
]
