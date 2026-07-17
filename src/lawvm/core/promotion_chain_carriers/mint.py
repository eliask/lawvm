"""Pure dossier verifier and execution-permit minter; no replay/apply imports."""

from __future__ import annotations

from .dossier import PromotionDossier
from .hashing import (
    _require_enum,
    canonical_json_hash,
)
from .permit import (
    PermitMintResult,
    _dependency_dicts,
    _rejected,
)
from .types import (
    _PERMIT_ELIGIBLE_ADJUDICATION_STATUSES,
    AdjudicationStatus,
    AssessmentStatus,
    DependencyStatus,
    DeterminismStatus,
    DryRunStatus,
    PermitConsumptionSemantics,
    PermitMintRejectionCode,
    ProofCheckStatus,
)

def mint_execution_permit(
    dossier: PromotionDossier,
    *,
    issued_at: str,
    expires_at: str = "",
    consumption_semantics: PermitConsumptionSemantics = (
        PermitConsumptionSemantics.SINGLE_USE
    ),
) -> PermitMintResult:
    """Run the full structural dossier check chain; REJECTION-ONLY for now.

    The minter is total: it returns ``PermitMintResult`` for every typed dossier
    and never ``None``.  It performs no apply/replay call and publishes no state.

    It runs every structural/binding/conservation check in order (so a caller can
    see EXACTLY which link is incomplete), but it does NOT currently mint a permit:
    producer self-verification is not independent verification, so until an
    independent ``PROMOTION_VERIFIER_V0`` over the closed transition-account
    vocabulary exists, a structurally-complete dossier returns a typed
    ``VERIFIER_ABSENT`` rejection rather than an :class:`ExecutionPermit` (sol
    dup-fork adjudication 2026-07-16 §3; normative rule §7). The four-root/no-status
    permit redesign and the verifier land next in the consolidation.
    """

    if not isinstance(dossier, PromotionDossier):
        raise TypeError("dossier must be PromotionDossier")
    _require_enum(
        consumption_semantics,
        PermitConsumptionSemantics,
        "consumption_semantics",
    )

    if dossier.promotion_dossier_root != dossier.recompute_root():
        return _rejected(
            PermitMintRejectionCode.CARRIER_HASH_MISMATCH,
            "promotion dossier root does not match its canonical content",
            carrier="promotion_dossier",
            expected=dossier.recompute_root(),
            actual=dossier.promotion_dossier_root,
        )

    missing = dossier.missing_carriers()
    if missing:
        return _rejected(
            PermitMintRejectionCode.MISSING_CARRIER,
            "promotion dossier is missing one or more required carriers",
            carrier=",".join(missing),
            expected="source_witness_set,candidate_set,candidate_claim,authorization_assessment,dry_run_transition_proof,adjudication_decision",
            actual=",".join(dossier._present_carriers()),
        )

    source_witness_set = dossier.source_witness_set
    candidate_set = dossier.candidate_set
    claim = dossier.candidate_claim
    assessment = dossier.authorization_assessment
    proof = dossier.dry_run_transition_proof
    decision = dossier.adjudication_decision
    if (
        source_witness_set is None
        or candidate_set is None
        or claim is None
        or assessment is None
        or proof is None
        or decision is None
    ):
        raise AssertionError("dossier missing-carrier check failed to narrow carriers")

    carrier_checks = (
        (
            "source_witness_set",
            source_witness_set.source_witness_set_id,
            source_witness_set.recompute_id(),
            dossier.source_witness_set_id,
        ),
        (
            "candidate_set",
            candidate_set.candidate_set_hash,
            candidate_set.recompute_hash(),
            dossier.candidate_set_id,
        ),
        (
            "candidate_claim",
            claim.candidate_claim_id,
            claim.recompute_id(),
            dossier.candidate_claim_id,
        ),
        (
            "authorization_assessment",
            assessment.assessment_id,
            assessment.recompute_id(),
            dossier.assessment_id,
        ),
        (
            "dry_run_transition_proof",
            proof.dry_run_proof_id,
            proof.recompute_id(),
            dossier.dry_run_proof_id,
        ),
        (
            "adjudication_decision",
            decision.adjudication_decision_id,
            decision.recompute_id(),
            dossier.adjudication_decision_id,
        ),
    )
    for carrier_name, carried_id, recomputed_id, dossier_id in carrier_checks:
        if carried_id != recomputed_id:
            return _rejected(
                PermitMintRejectionCode.CARRIER_HASH_MISMATCH,
                f"{carrier_name} id does not match its canonical content",
                carrier=carrier_name,
                expected=recomputed_id,
                actual=carried_id,
            )
        if dossier_id != recomputed_id:
            return _rejected(
                PermitMintRejectionCode.CARRIER_HASH_MISMATCH,
                f"dossier reference does not match the {carrier_name} content id",
                carrier=carrier_name,
                expected=recomputed_id,
                actual=dossier_id,
            )

    if proof.predicted_receipt_set_root != proof.recompute_predicted_receipt_set_root():
        return _rejected(
            PermitMintRejectionCode.CARRIER_HASH_MISMATCH,
            "predicted receipt-set root does not match predicted receipt ids",
            carrier="dry_run_transition_proof.predicted_receipt_set_root",
            expected=proof.recompute_predicted_receipt_set_root(),
            actual=proof.predicted_receipt_set_root,
        )

    bindings: tuple[tuple[str, str, str], ...] = (
        (
            "assessment.candidate_claim_id",
            claim.candidate_claim_id,
            assessment.candidate_claim_id,
        ),
        (
            "proof.candidate_claim_id",
            claim.candidate_claim_id,
            proof.candidate_claim_id,
        ),
        ("proof.assessment_id", assessment.assessment_id, proof.assessment_id),
        (
            "decision.candidate_claim_id",
            claim.candidate_claim_id,
            decision.candidate_claim_id,
        ),
        (
            "decision.dry_run_proof_id",
            proof.dry_run_proof_id,
            decision.dry_run_proof_id,
        ),
        ("assessment.policy_id", dossier.policy_id, assessment.policy_id),
        ("proof.policy_id", dossier.policy_id, proof.policy_id),
        ("decision.policy_id", dossier.policy_id, decision.policy_id),
        ("assessment.profile_id", dossier.profile_id, assessment.profile_id),
        ("proof.profile_id", dossier.profile_id, proof.profile_id),
        (
            "assessment.policy_profile_fingerprint",
            dossier.policy_profile_fingerprint,
            assessment.policy_profile_fingerprint,
        ),
        (
            "proof.policy_profile_fingerprint",
            dossier.policy_profile_fingerprint,
            proof.policy_profile_fingerprint,
        ),
        (
            "claim.authority_regime",
            dossier.authority_regime,
            claim.authority_regime,
        ),
        (
            "decision.authority_regime",
            dossier.authority_regime,
            decision.authority_regime,
        ),
        ("claim.jurisdiction", dossier.jurisdiction, claim.jurisdiction),
    )
    for binding_name, expected, actual in bindings:
        if expected != actual:
            return _rejected(
                PermitMintRejectionCode.CARRIER_BINDING_MISMATCH,
                f"promotion-chain binding mismatch at {binding_name}",
                carrier=binding_name,
                expected=expected,
                actual=actual,
            )

    if _dependency_dicts(dossier.dependencies) != _dependency_dicts(
        decision.dependency_heads
    ):
        return _rejected(
            PermitMintRejectionCode.CARRIER_BINDING_MISMATCH,
            "dossier dependency heads differ from adjudication dependency heads",
            carrier="dependencies",
            expected=canonical_json_hash(list(_dependency_dicts(decision.dependency_heads))),
            actual=canonical_json_hash(list(_dependency_dicts(dossier.dependencies))),
        )

    for residual in dossier.residuals:
        recomputed_residual_id = residual.recompute_id()
        if residual.residual_id != recomputed_residual_id:
            return _rejected(
                PermitMintRejectionCode.CARRIER_HASH_MISMATCH,
                "promotion residual id does not match its canonical content",
                carrier="promotion_residual",
                expected=recomputed_residual_id,
                actual=residual.residual_id,
            )
    dossier_residual_ids = {residual.residual_id for residual in dossier.residuals}
    omitted_claim_residuals = tuple(
        sorted(set(claim.residual_ids) - dossier_residual_ids)
    )
    if omitted_claim_residuals:
        return _rejected(
            PermitMintRejectionCode.CARRIER_BINDING_MISMATCH,
            "promotion dossier omits residuals committed by the candidate claim",
            carrier="residuals",
            expected=",".join(claim.residual_ids),
            actual=",".join(sorted(dossier_residual_ids)),
            residual_ids=omitted_claim_residuals,
        )

    expected_finding_ids = set(proof.predicted_finding_ids) | set(
        decision.finding_ids
    )
    omitted_findings = tuple(
        sorted(expected_finding_ids - set(dossier.finding_ids))
    )
    if omitted_findings:
        return _rejected(
            PermitMintRejectionCode.CARRIER_BINDING_MISMATCH,
            "promotion dossier omits findings emitted by an earlier chain carrier",
            carrier="finding_ids",
            expected=",".join(sorted(expected_finding_ids)),
            actual=",".join(dossier.finding_ids),
        )

    blocking = tuple(
        residual.residual_id
        for residual in dossier.residuals
        if residual.is_open_blocking
    )
    if blocking:
        return _rejected(
            PermitMintRejectionCode.BLOCKING_RESIDUAL,
            "promotion dossier contains an open blocking residual",
            carrier="residuals",
            residual_ids=blocking,
        )

    retracted = tuple(
        dependency.dependency_id
        for dependency in dossier.dependencies
        if dependency.dependency_status is DependencyStatus.RETRACTED
    )
    if retracted:
        return _rejected(
            PermitMintRejectionCode.RETRACTED_DEPENDENCY,
            "promotion dossier depends on a retracted dependency head",
            carrier="dependencies",
            dependency_ids=retracted,
        )
    superseded = tuple(
        dependency.dependency_id
        for dependency in dossier.dependencies
        if dependency.dependency_status is DependencyStatus.SUPERSEDED
    )
    if superseded:
        return _rejected(
            PermitMintRejectionCode.SUPERSEDED_DEPENDENCY,
            "promotion dossier depends on a superseded dependency head",
            carrier="dependencies",
            dependency_ids=superseded,
        )

    if assessment.authorization_status is not AssessmentStatus.ELIGIBLE_FOR_DRY_RUN:
        return _rejected(
            PermitMintRejectionCode.ASSESSMENT_NOT_ELIGIBLE,
            "authorization assessment is not eligible for dry run",
            carrier="authorization_assessment.authorization_status",
            expected=AssessmentStatus.ELIGIBLE_FOR_DRY_RUN.value,
            actual=assessment.authorization_status.value,
        )

    if proof.phase_status is not DryRunStatus.PROVED:
        return _rejected(
            PermitMintRejectionCode.DRY_RUN_NOT_PROVED,
            "dry-run transition proof is not proved",
            carrier="dry_run_transition_proof.phase_status",
            expected=DryRunStatus.PROVED.value,
            actual=proof.phase_status.value,
        )
    check_statuses = (
        ("mutation_boundary_status", proof.mutation_boundary_status),
        ("occupancy_status", proof.occupancy_status),
        ("conservation_status", proof.conservation_status),
    )
    for field_name, status in check_statuses:
        if status is not ProofCheckStatus.CLEAN:
            return _rejected(
                PermitMintRejectionCode.DRY_RUN_CHECK_NOT_CLEAN,
                f"dry-run {field_name} is not clean",
                carrier=f"dry_run_transition_proof.{field_name}",
                expected=ProofCheckStatus.CLEAN.value,
                actual=status.value,
            )
    determinism_complete = (
        proof.determinism_status is DeterminismStatus.PROVED
        and (
            proof.determinism_execution_count >= 2
            or proof.checker_equivalent_proof
        )
    )
    if not determinism_complete:
        return _rejected(
            PermitMintRejectionCode.DETERMINISM_NOT_PROVED,
            "dry-run determinism proof is incomplete",
            carrier="dry_run_transition_proof.determinism",
            expected="proved with >=2 executions or checker-equivalent proof",
            actual=(
                f"status={proof.determinism_status.value};"
                f"executions={proof.determinism_execution_count};"
                f"checker_equivalent={proof.checker_equivalent_proof}"
            ),
        )

    if decision.resolution_status is AdjudicationStatus.REJECTED:
        return _rejected(
            PermitMintRejectionCode.ADJUDICATION_REJECTED,
            "adjudication decision rejects the candidate transition",
            carrier="adjudication_decision.resolution_status",
            expected="policy-allowed adjudication status",
            actual=decision.resolution_status.value,
        )
    if decision.resolution_status not in _PERMIT_ELIGIBLE_ADJUDICATION_STATUSES:
        return _rejected(
            PermitMintRejectionCode.ADJUDICATION_NOT_ALLOWED,
            "adjudication status is not permit-eligible",
            carrier="adjudication_decision.resolution_status",
            expected=",".join(
                sorted(
                    status.value
                    for status in _PERMIT_ELIGIBLE_ADJUDICATION_STATUSES
                )
            ),
            actual=decision.resolution_status.value,
        )
    if decision.resolution_status not in dossier.allowed_adjudication_statuses:
        return _rejected(
            PermitMintRejectionCode.ADJUDICATION_NOT_ALLOWED,
            "adjudication status is not allowed by the dossier policy",
            carrier="adjudication_decision.resolution_status",
            expected=",".join(
                status.value for status in dossier.allowed_adjudication_statuses
            ),
            actual=decision.resolution_status.value,
        )

    # REJECTION-ONLY (sol dup-fork adjudication 2026-07-16 §3 step 1). Every
    # structural check above has passed, but no INDEPENDENT verifier over the
    # closed transition-account vocabulary exists yet. This minter is the carrier
    # producer, and producer self-verification is NOT independent verification
    # (PROMOTION_CHAIN_AUTHORIZATION_SUBJECT.md §7). Until PROMOTION_VERIFIER_V0
    # supplies a typed, content-addressed verification result that the minter
    # recomputes, a structurally-complete dossier yields VERIFIER_ABSENT — never a
    # permit. The four-root/no-status ExecutionPermit redesign and the independent
    # verifier land next in the consolidation; do NOT re-enable minting without
    # both. `issued_at`/`expires_at` remain in the signature for that seam.
    return _rejected(
        PermitMintRejectionCode.VERIFIER_ABSENT,
        "no independent PROMOTION_VERIFIER_V0 exists; permit minting is "
        "rejection-only until an independent verifier over the closed "
        "transition-account vocabulary is supplied and its result recomputed",
        carrier="promotion_verifier",
        expected="independent typed verification result",
        actual="verifier_absent",
    )
