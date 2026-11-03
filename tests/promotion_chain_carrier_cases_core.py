"""Positive/hash tests for content-addressed promotion-chain carriers."""

from dataclasses import replace
from typing import Any, cast

import pytest

from lawvm.core.candidate_set_coverage import CandidateSetCoverage
from lawvm.core.filter_result import FilterResult
from lawvm.core.promotion_chain_carriers.candidate import CandidateClaim
from lawvm.core.promotion_chain_carriers.candidate_set import (
    CandidateRecord,
    CandidateSet,
)
from lawvm.core.promotion_chain_carriers.dossier import PromotionDossier
from lawvm.core.promotion_chain_carriers.evidence import (
    AdjudicationDecision,
    AuthorizationAssessment,
    DryRunTransitionProof,
)
from lawvm.core.promotion_chain_carriers.hashing import (
    CanonicalJsonError,
    canonical_json_bytes,
    canonical_json_hash,
    content_address,
    is_content_hash,
)
from lawvm.core.promotion_chain_carriers.mint import mint_execution_permit
from lawvm.core.promotion_chain_carriers.permit import (
    LegacyExecutionPermitV1,
    PermitMintResult,
)
from lawvm.core.promotion_chain_carriers.source_set import (
    SourceWitnessRecord,
    SourceWitnessSet,
)
from lawvm.core.promotion_chain_carriers.types import (
    AdjudicationStatus,
    AssessmentStatus,
    DependencyHead,
    DeterminismStatus,
    DryRunStatus,
    EffectiveTimeScope,
    PayloadMaterialityKind,
    PermitMintRejectionCode,
    PermitMintStatus,
    PromotionResidual,
    ProofCheckStatus,
)
from lawvm.core.source_lane import SourceLaneAttempt, SourceLaneSelectionEvidence
from lawvm.substrate.source import (
    Locator,
    SourceLocatorRef,
    SourceManifestation,
    SourceRecord,
    SourceRole,
    SourceUnit,
)

def _hash(label: str) -> str:
    return canonical_json_hash({"fixture": label})

_FIRST_LINK_FINGERPRINT = "sha256:" + "11" * 32


# ---------------------------------------------------------------------------
# First-link carrier fixture builders (kept local to this owned test module
# rather than cross-imported from tests/test_promotion_first_link_carriers.py,
# so this file's carrier-fixture set has one owner).
# ---------------------------------------------------------------------------


def _source_record(keeper: str = "keeper_a") -> SourceRecord:
    return SourceRecord(
        jurisdiction="fi",
        keeper=keeper,
        logical_kind="act_xml",
        logical_key="fi:keeper_a:act_xml:301/2004",
    )


def _source_manifestation(record_id: str) -> SourceManifestation:
    return SourceManifestation(
        source_record_id=record_id,
        raw_witness_hash="sha256:" + "ab" * 32,
        media_type="application/xml",
        fetched_at="2026-06-21T08:00:00Z",
        locator=Locator(scheme="farchive", value="cas://blob", byte_count=48213),
        availability="available_in_lawvm_cas",
    )


def _source_unit(
    manifestation_id: str, record_id: str, *, text: str = "hello §1"
) -> SourceUnit:
    return SourceUnit(
        manifestation_id=manifestation_id,
        source_record_id=record_id,
        work_id="fi:act:301/2004",
        source_role=SourceRole.ENACTED,
        extraction_profile="lawvm.extract.akn_xml.v0",
        canonical_text=text,
        source_locator=SourceLocatorRef(
            jurisdiction="fi",
            artifact_kind="akn_xml",
            source_id="src-1",
            quote_hash="sha256:" + "cd" * 32,
            normalization_policy="lawvm.canon.source_normalization.v1",
        ),
    )


def _source_lane() -> SourceLaneSelectionEvidence:
    return SourceLaneSelectionEvidence(
        rule_id="fi.source_lane.v0",
        phase="source_acquisition",
        reason="single act_xml lane available",
        selected_lane="act_xml",
        attempts=(
            SourceLaneAttempt(
                lane="act_xml",
                locator="cas://blob",
                lane_attempt_status="selected",
            ),
        ),
        selected_locator="cas://blob",
    )


def _witness_record(*, text: str = "hello §1") -> SourceWitnessRecord:
    record = _source_record()
    manifestation = _source_manifestation(record.source_record_id)
    unit = _source_unit(manifestation.manifestation_id, record.source_record_id, text=text)
    return SourceWitnessRecord(
        source_record=record,
        source_unit=unit,
        manifestation=manifestation,
        lane_selection=_source_lane(),
    )


def _source_witness_set() -> SourceWitnessSet:
    return SourceWitnessSet(
        records=(_witness_record(),),
        source_policy_fingerprint=_FIRST_LINK_FINGERPRINT,
    )


def _candidate_record(candidate_id: str = "candidate:fi:1") -> CandidateRecord:
    return CandidateRecord(
        candidate_id=candidate_id,
        action_family="replace",
        target_address=(("section", "1"),),
        target_region=("section:1",),
        payload_materiality_kind=PayloadMaterialityKind.PAYLOAD,
        payload_materiality_commitment=_hash("payload"),
        effective_time_scope=EffectiveTimeScope(
            valid_from="2026-01-01",
            recorded_at="2026-07-16T08:00:00Z",
        ),
        extent_commitment=_hash("extent"),
        branch_id="actual",
        authority_regime="enacted",
        jurisdiction="fi",
        expected_migration_paths=("section:1",),
    )


def _candidate_set_coverage() -> CandidateSetCoverage:
    return CandidateSetCoverage(
        scope_id="section:1",
        candidate_set_kind="operation_interpretation",
        phase="candidate_construction",
        rule_id="fi.candidate.v0",
        reason="single interpretation",
        completeness_status="complete",
        candidate_count=1,
        candidate_ids=("candidate:fi:1",),
        selected_candidate_ids=("candidate:fi:1",),
        next_promotion_allowed=True,
    )


def _candidate_set() -> CandidateSet:
    return CandidateSet(
        construction_family="fi.johtolause.v0",
        scope_id="section:1",
        candidates=FilterResult(accepted_items=(_candidate_record(),)),
        coverage=_candidate_set_coverage(),
        generator_fingerprint=_FIRST_LINK_FINGERPRINT,
    )


def _promotion_fixture():
    dependency = DependencyHead(
        dependency_id="source-ledger:fi:1",
        head_hash=_hash("dependency-head"),
    )
    source_witness_set = _source_witness_set()
    candidate_set = _candidate_set()
    claim = CandidateClaim(
        source_witness_set_id=source_witness_set.source_witness_set_id,
        candidate_set_hash=candidate_set.candidate_set_hash,
        candidate=CandidateRecord(
            candidate_id="candidate:fi:1",
            action_family="replace",
            target_address=(("section", "1"),),
            target_region=("section:1",),
            payload_materiality_kind=PayloadMaterialityKind.PAYLOAD,
            payload_materiality_commitment=_hash("payload"),
            effective_time_scope=EffectiveTimeScope(valid_from="2026-01-01", recorded_at="2026-07-16T08:00:00Z"),
            extent_commitment=_hash("extent"),
            branch_id="actual",
            authority_regime="enacted",
            jurisdiction="fi",
            expected_migration_paths=("section:1",),
            expected_recovery_paths=(),
            expected_editorial_projection_paths=(),
        ),
        parser_lineage_id="parser:fi:v1",
        elaborator_lineage_id="elaborator:fi:v1",
        lowerer_lineage_id="lowerer:fi:v1",
        forbidden_shortcuts=("landed_write_as_authority",),
    )
    assessment = AuthorizationAssessment(
        candidate_claim_id=claim.candidate_claim_id,
        policy_id="policy:promotion:strict:v1",
        profile_id="profile:strict:v1",
        policy_profile_fingerprint=_hash("policy-profile"),
        authorization_status=AssessmentStatus.ELIGIBLE_FOR_DRY_RUN,
        satisfied_clauses=("source_complete", "candidate_complete"),
        strict_disposition="proceed_to_isolated_dry_run",
        permissive_disposition="proceed_to_isolated_dry_run",
        safe_default="block_without_complete_promotion_chain",
        forbidden_shortcuts=("assessment_as_replay_authority",),
        evidence_bundle_root=_hash("assessment-evidence"),
    )
    proof = DryRunTransitionProof(
        candidate_claim_id=claim.candidate_claim_id,
        assessment_id=assessment.assessment_id,
        policy_id=assessment.policy_id,
        profile_id=assessment.profile_id,
        policy_profile_fingerprint=assessment.policy_profile_fingerprint,
        before_state_root=_hash("before-state"),
        after_state_root=_hash("after-state"),
        resolver_binding="resolver:canonical-target:v1",
        candidate_resolution_proof_root=_hash("resolution-proof"),
        predicted_write_receipt_ids=("receipt:1", "receipt:2"),
        predicted_migration_ids=("migration:1",),
        predicted_finding_ids=("finding:nonblocking:1",),
        rejected_item_ids=(),
        observed_write_audit_root=_hash("observed-write-audit"),
        mutation_boundary_status=ProofCheckStatus.CLEAN,
        occupancy_status=ProofCheckStatus.CLEAN,
        conservation_status=ProofCheckStatus.CLEAN,
        deterministic_runner_id="runner:isolated:v1",
        determinism_status=DeterminismStatus.PROVED,
        determinism_proof_root=_hash("determinism-proof"),
        determinism_execution_count=2,
        checker_equivalent_proof=False,
        phase_status=DryRunStatus.PROVED,
    )
    decision = AdjudicationDecision(
        candidate_claim_id=claim.candidate_claim_id,
        dry_run_proof_id=proof.dry_run_proof_id,
        policy_id=assessment.policy_id,
        authority_regime=claim.authority_regime,
        resolution_status=AdjudicationStatus.SOURCE_PROOF_SUFFICIENT,
        finding_ids=("finding:nonblocking:1",),
        dependency_heads=(dependency,),
    )
    dossier = PromotionDossier(
        policy_id=assessment.policy_id,
        profile_id=assessment.profile_id,
        policy_profile_fingerprint=assessment.policy_profile_fingerprint,
        checker_id="checker:promotion:v1",
        code_id="lawvm:test-revision",
        authority_regime=claim.authority_regime,
        jurisdiction=claim.jurisdiction,
        source_witness_set=source_witness_set,
        candidate_set=candidate_set,
        candidate_claim=claim,
        authorization_assessment=assessment,
        dry_run_transition_proof=proof,
        adjudication_decision=decision,
        finding_ids=("finding:nonblocking:1",),
        dependencies=(dependency,),
    )
    return dependency, claim, assessment, proof, decision, dossier


def _reject_valid_dossier() -> PermitMintResult:
    """A fully structurally-valid dossier now yields VERIFIER_ABSENT, not a permit.

    The minter is REJECTION-ONLY until an independent PROMOTION_VERIFIER_V0 exists
    (sol dup-fork adjudication 2026-07-16 §3 step 1): every structural check passes,
    so the only remaining rejection is the absent independent verifier.
    """
    *_, dossier = _promotion_fixture()
    result = mint_execution_permit(dossier, issued_at="2026-07-16T09:00:00Z")
    assert result.status is PermitMintStatus.REJECTED
    assert result.permit is None
    assert result.rejection is not None
    assert result.rejection.code is PermitMintRejectionCode.VERIFIER_ABSENT
    return result


def _sample_execution_permit() -> LegacyExecutionPermitV1:
    """Construct a LegacyExecutionPermitV1 directly to exercise the CARRIER's properties.

    The minter no longer mints (rejection-only until VERIFIER_V0), so permit
    identity/binding properties are unit-tested on a directly-constructed carrier
    rather than through mint success. NOTE: this builds the CURRENT permit shape;
    the four-root/no-status redesign (consolidation step 3) updates this one helper.
    """
    _, claim, _, proof, _, dossier = _promotion_fixture()
    return LegacyExecutionPermitV1(
        promotion_dossier_root=dossier.promotion_dossier_root,
        candidate_claim_id=claim.candidate_claim_id,
        candidate_id=claim.candidate_id,
        operation_materiality_commitment=claim.operation_materiality_commitment,
        before_state_root=proof.before_state_root,
        expected_after_state_root=proof.after_state_root,
        predicted_receipt_set_root=proof.predicted_receipt_set_root,
        mutation_region=claim.target_region,
        declared_migration_paths=claim.expected_migration_paths,
        declared_recovery_paths=claim.expected_recovery_paths,
        declared_editorial_projection_paths=claim.expected_editorial_projection_paths,
        branch_id=claim.branch_id,
        profile_id=dossier.profile_id,
        policy_id=dossier.policy_id,
        policy_profile_fingerprint=dossier.policy_profile_fingerprint,
        checker_id=dossier.checker_id,
        authority_regime=dossier.authority_regime,
        jurisdiction=dossier.jurisdiction,
        effective_time_scope=claim.effective_time_scope,
        issued_at="2026-07-16T09:00:00Z",
        expires_at="",
        dependency_heads=dossier.dependencies,
    )


# ---------------------------------------------------------------------------
# Canonical JSON and content-address identity
# ---------------------------------------------------------------------------


def test_canonical_json_bytes_are_sorted_compact_and_preserve_bmp_escapes() -> None:
    assert canonical_json_bytes({"b": "é", "a": 1}) == b'{"a":1,"b":"\\u00e9"}'
    assert canonical_json_bytes({"astral": "😀"}) == b'{"astral":"\xf0\x9f\x98\x80"}'


def test_canonical_json_hash_is_mapping_order_independent() -> None:
    assert canonical_json_hash({"a": 1, "b": [2, 3]}) == canonical_json_hash(
        {"b": [2, 3], "a": 1}
    )


def test_canonical_json_rejects_ambiguous_types() -> None:
    with pytest.raises(CanonicalJsonError, match="float"):
        canonical_json_bytes({"ratio": 0.5})
    with pytest.raises(CanonicalJsonError, match="set"):
        canonical_json_bytes(cast(Any, {"items": {"a", "b"}}))
    with pytest.raises(CanonicalJsonError, match="surrogate code point"):
        canonical_json_bytes({"nested": ["\ud83d\ude00"]})


def test_content_address_is_domain_separated() -> None:
    body = {"candidate": "1"}
    assert content_address("candidate", body) != content_address("permit", body)
    assert is_content_hash(content_address("candidate", body))


def test_canonical_json_helpers_match_substrate_trust_spine() -> None:
    from lawvm.substrate.canonical_json import (
        canonical_json_bytes as substrate_canonical_json_bytes,
    )
    from lawvm.substrate.roots import leaf_hash

    body = {"z": ["§", "😀", 3], "a": {"enabled": True}}
    assert canonical_json_bytes(body) == substrate_canonical_json_bytes(body)
    assert content_address("promotion-test", body) == leaf_hash(
        "promotion-test", body
    )


def test_all_promotion_carriers_recompute_their_content_ids() -> None:
    _, claim, assessment, proof, decision, dossier = _promotion_fixture()
    result = _reject_valid_dossier()
    permit = _sample_execution_permit()
    assert dossier.source_witness_set is not None
    assert dossier.candidate_set is not None
    identities = (
        (
            dossier.source_witness_set.source_witness_set_id,
            dossier.source_witness_set.recompute_id(),
        ),
        (
            dossier.candidate_set.candidate_set_hash,
            dossier.candidate_set.recompute_hash(),
        ),
        (claim.candidate_claim_id, claim.recompute_id()),
        (assessment.assessment_id, assessment.recompute_id()),
        (proof.dry_run_proof_id, proof.recompute_id()),
        (decision.adjudication_decision_id, decision.recompute_id()),
        (dossier.promotion_dossier_root, dossier.recompute_root()),
        (permit.permit_id, permit.recompute_id()),
        (result.permit_mint_result_id, result.recompute_id()),
    )
    for declared, recomputed in identities:
        assert declared == recomputed
        assert is_content_hash(declared)


def test_boolean_carrier_fields_reject_truthy_non_booleans() -> None:
    *_, proof, _, _ = _promotion_fixture()
    with pytest.raises(TypeError, match="checker_equivalent_proof must be bool"):
        replace(proof, checker_equivalent_proof=cast(Any, "yes"))
    with pytest.raises(TypeError, match="blocking must be bool"):
        PromotionResidual(
            code="PROMOTION.INVALID_BOOL",
            blocking=cast(Any, 1),
        )


def test_requested_carriers_are_frozen_and_slotted() -> None:
    for carrier in (
        CandidateClaim,
        AuthorizationAssessment,
        DryRunTransitionProof,
        AdjudicationDecision,
        PromotionDossier,
        LegacyExecutionPermitV1,
        PermitMintResult,
    ):
        params = carrier.__dataclass_params__
        assert params.frozen, carrier.__name__
        assert hasattr(carrier, "__slots__"), carrier.__name__


# ---------------------------------------------------------------------------
# Authority firewall and successful mint
# ---------------------------------------------------------------------------


def test_assessment_and_dry_run_are_evidence_only() -> None:
    _, claim, assessment, proof, decision, dossier = _promotion_fixture()
    for carrier in (claim, assessment, proof, decision, dossier):
        assert carrier.authorizes_mutation is False
    assert assessment.grants_execution_permit is False
    assert proof.grants_execution_permit is False
    assert proof.commits_state is False
    assessment_wire = assessment.to_canonical_dict()
    assert assessment_wire["grants_execution_permit"] is False
    assert "effect_execution_authorization" not in assessment_wire


def test_legacy_permit_is_permanently_non_authorizing() -> None:
    # AUTHORITY CONTAINMENT (S0): the legacy permit can NEVER authorize a mutation,
    # even when constructed with permit_status=VALID. The runtime property is a hard
    # False; the content-address body byte stays True ONLY for old-artifact
    # addressability (the permit_id must remain stable), never as a capability.
    result = _reject_valid_dossier()
    permit = _sample_execution_permit()
    assert result.authorizes_mutation is False
    assert permit.authorizes_mutation is False
    # Body byte preserved for addressability; the runtime capability is severed.
    assert permit.to_canonical_dict()["authorizes_mutation"] is True


def test_complete_dossier_is_rejected_verifier_absent() -> None:
    # A structurally-complete dossier passes every check but still does NOT mint:
    # the minter is rejection-only until an independent verifier exists.
    result = _reject_valid_dossier()
    assert result.status is PermitMintStatus.REJECTED
    assert result.permit is None
    assert result.rejection is not None
    assert result.rejection.code is PermitMintRejectionCode.VERIFIER_ABSENT


def test_dossier_v2_requires_six_carriers_for_completeness() -> None:
    # Dossier v2 (sol permit design 2026-07-16 §4.3): source_witness_set and
    # candidate_set join the four previously-required carriers as the first
    # two links, in promotion order, of a SIX-carrier completeness set.
    *_, dossier = _promotion_fixture()
    assert dossier.missing_carriers() == ()
    assert dossier._present_carriers() == (
        "source_witness_set",
        "candidate_set",
        "candidate_claim",
        "authorization_assessment",
        "dry_run_transition_proof",
        "adjudication_decision",
    )
    body = dossier.to_canonical_dict()
    assert body["completeness"]["required_carriers"] == [
        "source_witness_set",
        "candidate_set",
        "candidate_claim",
        "authorization_assessment",
        "dry_run_transition_proof",
        "adjudication_decision",
    ]
    assert body["completeness"]["complete"] is True


@pytest.mark.parametrize("field_name", ("source_witness_set", "candidate_set"))
def test_dossier_missing_first_link_carrier_is_missing_and_rejects_mint(
    field_name: str,
) -> None:
    *_, dossier = _promotion_fixture()
    incomplete = replace(dossier, **{field_name: None, f"{field_name}_id": ""})
    assert field_name in incomplete.missing_carriers()
    result = mint_execution_permit(incomplete, issued_at="2026-07-16T09:00:00Z")
    assert result.status is PermitMintStatus.REJECTED
    assert result.permit is None
    assert result.rejection is not None
    assert result.rejection.code is PermitMintRejectionCode.MISSING_CARRIER
    assert field_name in result.rejection.carrier


def test_execution_permit_binds_dossier_and_proof_fields() -> None:
    _, claim, assessment, proof, _, dossier = _promotion_fixture()
    permit = _sample_execution_permit()
    assert permit.promotion_dossier_root == dossier.promotion_dossier_root
    assert permit.candidate_claim_id == claim.candidate_claim_id
    assert permit.candidate_id == claim.candidate_id
    assert permit.before_state_root == proof.before_state_root
    assert permit.expected_after_state_root == proof.after_state_root
    assert permit.predicted_receipt_set_root == proof.predicted_receipt_set_root
    assert permit.profile_id == assessment.profile_id
    assert permit.policy_id == assessment.policy_id


def test_permit_identity_binds_every_required_subject_dimension() -> None:
    permit = _sample_execution_permit()
    variants = (
        replace(permit, promotion_dossier_root=_hash("other-dossier")),
        replace(permit, candidate_claim_id=_hash("other-claim")),
        replace(permit, candidate_id="candidate:fi:2"),
        replace(
            permit,
            operation_materiality_commitment=_hash("other-materiality"),
        ),
        replace(permit, before_state_root=_hash("other-before")),
        replace(permit, expected_after_state_root=_hash("other-after")),
        replace(
            permit,
            predicted_receipt_set_root=_hash("other-receipt-set"),
        ),
        replace(permit, mutation_region=("section:2",)),
        replace(permit, branch_id="draft"),
        replace(permit, profile_id="profile:strict:v2"),
        replace(permit, policy_id="policy:promotion:strict:v2"),
        replace(
            permit,
            policy_profile_fingerprint=_hash("other-policy-profile"),
        ),
        replace(
            permit,
            effective_time_scope=EffectiveTimeScope(valid_from="2027-01-01"),
        ),
        replace(permit, issued_at="2026-07-16T10:00:00Z"),
        replace(
            permit,
            dependency_heads=(
                DependencyHead(
                    dependency_id="source-ledger:fi:2",
                    head_hash=_hash("other-dependency"),
                ),
            ),
        ),
    )
    ids = {permit.permit_id, *(variant.permit_id for variant in variants)}
    assert len(ids) == len(variants) + 1


__all__ = [
    name for name in globals() if name.startswith("test_")
]
