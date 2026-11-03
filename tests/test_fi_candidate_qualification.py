"""Production-path tests for the FI pilot's deliberately incomplete D2 join."""

import base64
import copy
from dataclasses import replace
from typing import cast
from unittest.mock import Mock

from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
import pytest

from lawvm.corpus_store import CorpusStore
from lawvm.core.source_read_result import SourceReadDisposition
from lawvm.core.promotion_chain_carriers.evidence import AuthorizationAssessment
from lawvm.core.promotion_chain_carriers.types import AssessmentStatus
from lawvm.finland.corpus import get_corpus_store
from lawvm.finland.helpers import _fi_label_postprocessor
from lawvm.finland.fi_dry_run_admission_assessment import (
    FI_DRAFT_PROMOTION_POLICY_ID,
    FI_DRAFT_PROMOTION_PROFILE_ID,
    FiAuthorizationAssessmentRejected,
    FiPromotionAssessmentPolicy,
    assess_fi_draft_dry_run_eligibility,
)
from lawvm.finland.fi_candidate_account import (
    FI_DRAFT_EXECUTION_SUBJECT_COMPATIBILITY_UNPROVED,
    FI_DRAFT_SOURCE_COORDINATE_TRACE_INCOMPLETE,
    FiCandidateAccount,
)
from lawvm.finland.fi_candidate_qualification import (
    FI_DRAFT_POLICY_ADMISSION_UNPROVED,
    FI_DRAFT_QUALIFICATION_V2_IDENTITY_MIGRATION_POLICY,
    FI_DRAFT_SIGNATURE_EVIDENCE_INCOMPLETE,
    FiCandidatePopulationQualification,
    FiCandidatePopulationQualificationRejection,
    FiResidualResolutionStatus,
    qualify_fi_2000_1021_candidate_population,
)
from lawvm.finland.fi_candidate_universe_checker import (
    FI_DRAFT_EXTERNAL_UNIVERSE_RULE_ID,
    FiCandidateUniverseCheckCode,
    FiCandidateUniverseCheckInput,
    FiCandidateUniverseCheckStatus,
    FiCandidateUniverseCommitment,
    check_fi_draft_candidate_universe,
)
from lawvm.finland.fi_closed_label_account import (
    FI_DRAFT_LABEL_ATTESTATION_STATEMENT,
    FiClosedLabelAccount,
    FiClosedLabelAttestation,
    FiLabelAttestationVerdict,
    FiLabelAttestationVerification,
    FiLabelTrustPolicy,
)
from lawvm.finland.fi_substitutions_occurrence import (
    FI_DRAFT_AMENDING_WORK_ID,
    FI_DRAFT_TARGET_WORK_ID,
    FiOccurrenceScope,
)
from lawvm.finland.process_pipeline import process_muutoslaki
from lawvm.finland.process_request import ProcessAmendmentRequest
from lawvm.finland.process_result_builder import ProcessAmendmentSinks
from lawvm.finland.statute import ReplayState, StatuteContext

def _signed(
    account: FiClosedLabelAccount,
) -> tuple[FiLabelTrustPolicy, FiClosedLabelAttestation]:
    private_key = Ed25519PrivateKey.generate()
    public_key = private_key.public_key().public_bytes(
        encoding=serialization.Encoding.Raw,
        format=serialization.PublicFormat.Raw,
    )
    policy = FiLabelTrustPolicy(
        policy_id="fi.pilot.caller-supplied.qualification-test",
        profile_id="fi.pilot.closed-label.qualification-test",
        adjudicator_id="test:qualification-reviewer",
        public_key_b64=base64.b64encode(public_key).decode("ascii"),
    )
    draft = FiClosedLabelAttestation(
        account_root=account.account_root,
        presentation_root=account.presentation_root,
        trust_policy_root=policy.policy_root,
        adjudicator_id=policy.adjudicator_id,
        verdict=(
            FiLabelAttestationVerdict.LABEL_COMPLETE_HUMAN_ATTESTED
        ),
        statement=FI_DRAFT_LABEL_ATTESTATION_STATEMENT,
        signed_at="2026-07-28T12:00:00Z",
        challenge="qualification-test-review-session",
        review_conditions="unblinded exact source and machine account",
        signature_b64=base64.b64encode(bytes(64)).decode("ascii"),
    )
    signature = private_key.sign(draft.signing_payload())
    return policy, replace(
        draft,
        signature_b64=base64.b64encode(signature).decode("ascii"),
    )


def _request(
    *,
    policy: FiLabelTrustPolicy | None = None,
    attestation: FiClosedLabelAttestation | None = None,
    promotion_policy: FiPromotionAssessmentPolicy | None = None,
    corpus: CorpusStore | None = None,
) -> ProcessAmendmentRequest:
    store = get_corpus_store()
    parent_xml = store.read_source(FI_DRAFT_TARGET_WORK_ID)
    assert parent_xml is not None
    context = StatuteContext.from_xml(parent_xml, _fi_label_postprocessor)
    return ProcessAmendmentRequest(
        amendment_id=FI_DRAFT_AMENDING_WORK_ID,
        state=ReplayState(ir=copy.deepcopy(context.base_ir)),
        ctx=context,
        replay_mode="legal_pit",
        parent_id=FI_DRAFT_TARGET_WORK_ID,
        corpus=corpus or store,
        draft_label_trust_policy=policy,
        draft_closed_label_attestation=attestation,
        draft_promotion_assessment_policy=promotion_policy,
    )


def _production_accounts(
    *,
    policy: FiLabelTrustPolicy | None = None,
    attestation: FiClosedLabelAttestation | None = None,
) -> tuple[
    FiCandidateAccount,
    FiClosedLabelAccount,
    FiLabelAttestationVerification,
]:
    candidates: list = []
    labels: list = []
    verifications: list = []
    process_muutoslaki(
        _request(policy=policy, attestation=attestation),
        ProcessAmendmentSinks(
            draft_candidate_accounts_out=candidates,
            draft_closed_label_accounts_out=labels,
            draft_label_attestation_verifications_out=verifications,
        ),
    )
    assert len(candidates) == len(labels) == len(verifications) == 1
    candidate = candidates[0]
    label = labels[0]
    verification = verifications[0]
    assert type(candidate) is FiCandidateAccount
    assert type(label) is FiClosedLabelAccount
    assert type(verification) is FiLabelAttestationVerification
    return candidate, label, verification


def _qualify(
    candidate: FiCandidateAccount,
    label: FiClosedLabelAccount,
    verification: FiLabelAttestationVerification,
    *,
    policy: FiLabelTrustPolicy | None = None,
    attestation: FiClosedLabelAttestation | None = None,
) -> (
    FiCandidatePopulationQualification
    | FiCandidatePopulationQualificationRejection
):
    return qualify_fi_2000_1021_candidate_population(
        candidate,
        label,
        verification,
        policy,
        attestation,
    )


def test_real_machine_join_preserves_closed_population_and_closes_source_crosswalk() -> None:
    candidate, label, verification = _production_accounts()
    result = _qualify(candidate, label, verification)

    assert type(result) is FiCandidatePopulationQualification
    assert result.qualification_root
    assert FI_DRAFT_QUALIFICATION_V2_IDENTITY_MIGRATION_POLICY == (
        "v1_qualification_was_process_local_observation_only;"
        "v2_binds_the_closed_bounded_candidate_population_and_rephased_frontier;"
        "no_known_persisted_v1_qualification_population_exists_to_crosswalk"
    )
    assert result.candidate_account_root == candidate.account_root
    assert result.closed_label_account_root == label.account_root
    assert result.label_verification_root == verification.verification_root
    assert len(result.residual_resolutions) == 1
    resolution = result.residual_resolutions[0]
    source_residual = next(
        item.residual
        for item in candidate.frontier_residuals
        if item.residual.code == FI_DRAFT_SOURCE_COORDINATE_TRACE_INCOMPLETE
    )
    assert resolution.original_residual_id == source_residual.residual_id
    assert (
        resolution.resolution_status
        is FiResidualResolutionStatus.RESOLVED_BY_EXACT_SOURCE_CROSSWALK
    )
    assert {blocker.blocker_code for blocker in result.blockers} == {
        FI_DRAFT_EXECUTION_SUBJECT_COMPATIBILITY_UNPROVED,
        FI_DRAFT_POLICY_ADMISSION_UNPROVED,
        FI_DRAFT_SIGNATURE_EVIDENCE_INCOMPLETE,
    }
    assert result.proves_declared_compiler_candidate_population_complete
    assert (
        result.candidate_account.candidate_set.coverage.candidate_set_kind
        == "compiler_emitted_interpretations"
    )
    assert not result.proves_legal_interpretation_exhaustiveness
    assert not result.grants_policy_admission
    assert not result.promotion_allowed
    assert not result.authorizes_mutation
    assert not result.grants_execution_permit
    assert not result.effect_execution_authorization


def test_real_production_candidate_path_reports_missing_external_universe_owner() -> None:
    """The live FI producer cannot certify its own finite-selection universe."""

    candidate, _, _ = _production_accounts()
    result = check_fi_draft_candidate_universe(
        FiCandidateUniverseCheckInput(candidate_result=candidate)
    )

    assert result.status is FiCandidateUniverseCheckStatus.NOT_COMPUTED
    assert not result.valid
    assert not result.replay_authorized
    assert not result.authorizes_mutation
    assert result.derivation_rule_id == FI_DRAFT_EXTERNAL_UNIVERSE_RULE_ID
    assert result.actual_account_head_root == candidate.account_root
    assert len(result.missing_owner_commitments) == 9
    assert {
        requirement.commitment
        for requirement in result.missing_owner_commitments
    } == set(FiCandidateUniverseCommitment)
    assert {
        issue.code for issue in result.issues
    } == {
        FiCandidateUniverseCheckCode.EXPECTED_OWNER_MISSING,
        FiCandidateUniverseCheckCode.FINITE_CELL_DOMAIN_OWNER_MISSING,
    }
    assert sum(
        issue.code is FiCandidateUniverseCheckCode.FINITE_CELL_DOMAIN_OWNER_MISSING
        for issue in result.issues
    ) == 1
    assert {
        issue.commitment for issue in result.issues
    } == set(FiCandidateUniverseCommitment)


def test_fi_owner_gap_does_not_call_the_finite_selector(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The production qualification seam must stay independent of selection."""

    import lawvm.substrate.selection as selection_module

    def fail_selector(*_args: object, **_kwargs: object) -> object:
        raise AssertionError("finite selector must not run in FI owner-gap qualification")

    monkeypatch.setattr(
        selection_module,
        "derive_finite_selection_index",
        fail_selector,
    )

    candidate, _, _ = _production_accounts()
    result = check_fi_draft_candidate_universe(
        FiCandidateUniverseCheckInput(candidate_result=candidate)
    )

    assert result.status is FiCandidateUniverseCheckStatus.NOT_COMPUTED
    assert result.has_code(
        FiCandidateUniverseCheckCode.FINITE_CELL_DOMAIN_OWNER_MISSING
    )
    assert result.replay_authorized is False
    assert result.authorizes_mutation is False


def test_live_valid_signature_removes_only_signature_evidence_blocker() -> None:
    _, unsigned_label, _ = _production_accounts()
    policy, attestation = _signed(unsigned_label)
    candidate, label, verification = _production_accounts(
        policy=policy,
        attestation=attestation,
    )

    result = _qualify(
        candidate,
        label,
        verification,
        policy=policy,
        attestation=attestation,
    )

    assert type(result) is FiCandidatePopulationQualification
    assert {blocker.blocker_code for blocker in result.blockers} == {
        FI_DRAFT_EXECUTION_SUBJECT_COMPATIBILITY_UNPROVED,
        FI_DRAFT_POLICY_ADMISSION_UNPROVED,
    }
    assert result.proves_declared_compiler_candidate_population_complete
    assert not result.proves_legal_interpretation_exhaustiveness
    assert not result.grants_policy_admission
    assert not result.promotion_allowed


def test_forged_signature_valid_carrier_fails_live_reverification() -> None:
    candidate, label, verification = _production_accounts()
    forged = replace(
        verification,
        verification_status=(
            verification.verification_status.SIGNATURE_VALID_UNDER_SUPPLIED_POLICY
        ),
        trust_policy_root=label.account_root,
        attestation_id=label.account_root,
        reason_code="forged_signature_valid",
        reason="constructed without running detached signature verification",
    )

    result = _qualify(candidate, label, forged)

    assert type(result) is FiCandidatePopulationQualificationRejection
    assert "live detached-signature checking" in result.reason
    assert not result.authorizes_mutation
    assert not result.promotion_allowed


def test_output_carrier_rejects_forged_blocker_frontier_and_bindings() -> None:
    candidate, label, verification = _production_accounts()
    result = _qualify(candidate, label, verification)
    assert type(result) is FiCandidatePopulationQualification
    signature_free = tuple(
        blocker
        for blocker in result.blockers
        if blocker.blocker_code != FI_DRAFT_SIGNATURE_EVIDENCE_INCOMPLETE
    )
    with pytest.raises(ValueError, match="exact registered frontier"):
        replace(result, blockers=signature_free)

    subject_index = next(
        index
        for index, blocker in enumerate(result.blockers)
        if blocker.blocker_code
        == FI_DRAFT_EXECUTION_SUBJECT_COMPATIBILITY_UNPROVED
    )
    forged_blockers = list(result.blockers)
    forged_blockers[subject_index] = replace(
        forged_blockers[subject_index],
        original_residual_id="",
        subject_root=label.account_root,
    )
    with pytest.raises(ValueError, match="preserve its rephased residual identity"):
        replace(result, blockers=tuple(forged_blockers))

    forged_resolution = replace(
        result.residual_resolutions[0],
        original_residual_id=label.account_root,
    )
    with pytest.raises(ValueError, match="rephased source residual"):
        replace(result, residual_resolutions=(forged_resolution,))
    object.__setattr__(
        result.residual_resolutions[0],
        "resolution_root",
        label.account_root,
    )
    with pytest.raises(ValueError, match="resolution cached identity is stale"):
        replace(result)
    object.__setattr__(
        result.residual_resolutions[0],
        "resolution_root",
        result.residual_resolutions[0].recompute_resolution_root(),
    )
    object.__setattr__(
        result.blockers[0],
        "blocker_root",
        label.account_root,
    )
    with pytest.raises(ValueError, match="blocker cached identity is stale"):
        replace(result)
    object.__setattr__(
        result.blockers[0],
        "blocker_root",
        result.blockers[0].recompute_blocker_root(),
    )
    forged_proof = replace(
        result.residual_resolutions[0],
        proof_root=label.account_root,
    )
    with pytest.raises(ValueError, match="exact account crosswalk"):
        replace(result, residual_resolutions=(forged_proof,))
    with pytest.raises(ValueError, match="pinned replacement"):
        replace(result, accepted_candidate_id="forged-candidate-id")


def test_coherently_rebuilt_wrong_action_candidate_is_rejected() -> None:
    candidate, label, verification = _production_accounts()
    primary = candidate.candidate_set.candidates.accepted_items[0]
    forged_primary = replace(primary, action_family="repeal")
    forged_partition = replace(
        candidate.candidate_set.candidates,
        accepted_items=(forged_primary,),
    )
    forged_set = replace(
        candidate.candidate_set,
        candidates=forged_partition,
    )
    forged_claim = replace(
        candidate.selected_claim,
        candidate=replace(candidate.selected_claim.candidate, action_family="repeal"),
        candidate_set_hash=forged_set.candidate_set_hash,
    )
    with pytest.raises(
        ValueError,
        match="differs from live parser/stage derivation",
    ):
        replace(
            candidate,
            candidate_set=forged_set,
            selected_claim=forged_claim,
        )


def test_stale_candidate_identity_is_rejected_without_mutating_inputs() -> None:
    candidate, label, verification = _production_accounts()
    original_root = candidate.account_root
    object.__setattr__(candidate, "account_root", label.account_root)

    result = _qualify(candidate, label, verification)

    assert type(result) is FiCandidatePopulationQualificationRejection
    assert "live reconstruction" in result.reason
    assert candidate.candidate_set.candidate_set_hash == (
        candidate.candidate_set.recompute_hash()
    )
    object.__setattr__(candidate, "account_root", original_root)
    assert candidate.supplied_account_reconciled


def test_qualification_does_not_mutate_or_rewrite_residual_ledger() -> None:
    candidate, label, verification = _production_accounts()
    residual_rows_before = tuple(
        item.residual.to_canonical_dict()
        for item in candidate.frontier_residuals
    )
    candidate_root_before = candidate.account_root
    label_root_before = label.account_root
    verification_root_before = verification.verification_root

    result = _qualify(candidate, label, verification)

    assert type(result) is FiCandidatePopulationQualification
    assert tuple(
        item.residual.to_canonical_dict()
        for item in candidate.frontier_residuals
    ) == residual_rows_before
    assert candidate.candidate_set.residuals == ()
    assert candidate.account_root == candidate_root_before
    assert label.account_root == label_root_before
    assert verification.verification_root == verification_root_before


def test_qualification_only_sink_drives_the_real_internal_accounts() -> None:
    qualifications: list = []

    process_muutoslaki(
        _request(),
        ProcessAmendmentSinks(
            draft_candidate_population_qualifications_out=qualifications,
        ),
    )

    assert len(qualifications) == 1
    result = qualifications[0]
    assert type(result) is FiCandidatePopulationQualification
    assert {blocker.blocker_code for blocker in result.blockers} == {
        FI_DRAFT_EXECUTION_SUBJECT_COMPATIBILITY_UNPROVED,
        FI_DRAFT_POLICY_ADMISSION_UNPROVED,
        FI_DRAFT_SIGNATURE_EVIDENCE_INCOMPLETE,
    }
    assert not result.authorizes_mutation
    assert not result.promotion_allowed


def test_qualification_only_sink_owns_missing_staged_source_once() -> None:
    store = get_corpus_store()
    corpus = Mock(spec=CorpusStore, wraps=store)
    staged = store.read_source_staged(FI_DRAFT_AMENDING_WORK_ID)
    corpus.read_source_staged.return_value = staged.unavailable(
        disposition=SourceReadDisposition.SOURCE_NOT_PRESENT,
        reason="test provider reports the requested source absent",
    )
    qualifications: list = []

    process_muutoslaki(
        _request(corpus=cast(CorpusStore, corpus)),
        ProcessAmendmentSinks(
            draft_candidate_population_qualifications_out=qualifications,
        ),
    )

    assert len(qualifications) == 1
    result = qualifications[0]
    assert type(result) is FiCandidatePopulationQualificationRejection
    assert (
        result.rejection_code
        == "fi_pilot_candidate_population_qualification_unavailable"
    )
    assert "no staged source occurrence" in result.reason
    assert not result.authorizes_mutation
    assert not result.promotion_allowed


def test_qualification_only_sink_owns_out_of_scope_amendment_once() -> None:
    qualifications: list = []
    request = replace(_request(), amendment_id="2000/1022")

    process_muutoslaki(
        request,
        ProcessAmendmentSinks(
            draft_candidate_population_qualifications_out=qualifications,
        ),
    )

    assert len(qualifications) == 1
    result = qualifications[0]
    assert type(result) is FiCandidatePopulationQualificationRejection
    assert (
        result.rejection_code
        == "fi_pilot_candidate_population_qualification_out_of_scope"
    )
    assert result.source_snippet == "2000/1022"


def test_aliased_candidate_and_qualification_sinks_cannot_suppress_join() -> None:
    aliased_sink: list = []

    process_muutoslaki(
        _request(),
        ProcessAmendmentSinks(
            draft_candidate_accounts_out=aliased_sink,
            draft_candidate_population_qualifications_out=aliased_sink,
        ),
    )

    assert len(aliased_sink) == 2
    assert type(aliased_sink[0]) is FiCandidateAccount
    assert type(aliased_sink[1]) is FiCandidatePopulationQualification


def test_aliased_occurrence_sink_key_error_propagates_without_receipt(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A post-acquisition KeyError is an implementation error and stays loud.

    Only the staged corpus read is under missing-source recovery; a KeyError
    raised by the machine-cue builder propagates through the public process
    entry instead of being converted into a pilot rejection receipt and a
    successful unchanged result.  The aliased sink keeps only what was
    appended before the failure.
    """
    import lawvm.finland.fi_machine_cue_account as cue_module

    def raise_key_error(_source_bytes: bytes, _occurrence: object) -> None:
        raise KeyError("synthetic qualification guard-liveness witness")

    monkeypatch.setattr(
        cue_module,
        "build_fi_2000_1021_machine_cue_account",
        raise_key_error,
    )
    aliased_sink: list = []

    with pytest.raises(KeyError, match="synthetic qualification guard-liveness witness"):
        process_muutoslaki(
            _request(),
            ProcessAmendmentSinks(
                draft_occurrence_scopes_out=aliased_sink,
                draft_candidate_population_qualifications_out=aliased_sink,
            ),
        )

    assert len(aliased_sink) == 1
    assert type(aliased_sink[0]) is FiOccurrenceScope
    assert not any(
        type(item) is FiCandidatePopulationQualificationRejection for item in aliased_sink
    )


def test_assessment_only_sink_blocks_without_policy_or_signature() -> None:
    assessments: list = []

    process_muutoslaki(
        _request(),
        ProcessAmendmentSinks(
            draft_authorization_assessments_out=assessments,
        ),
    )

    assert len(assessments) == 1
    assessment = assessments[0]
    assert type(assessment) is AuthorizationAssessment
    assert assessment.authorization_status is AssessmentStatus.BLOCKED
    assert assessment.policy_id == FI_DRAFT_PROMOTION_POLICY_ID
    assert assessment.profile_id == FI_DRAFT_PROMOTION_PROFILE_ID
    assert set(assessment.unsatisfied_clauses) == {
        FI_DRAFT_POLICY_ADMISSION_UNPROVED,
        FI_DRAFT_SIGNATURE_EVIDENCE_INCOMPLETE,
    }
    assert assessment.forbidden_proof_clauses == (
        FI_DRAFT_EXECUTION_SUBJECT_COMPATIBILITY_UNPROVED,
    )
    assert assessment.grants_execution_permit is False
    assert assessment.authorizes_mutation is False
    assert not hasattr(assessment, "dry_run_transition_proof")


def test_explicit_policy_qualifies_only_the_exact_signed_pilot_claim() -> None:
    _, unsigned_label, _ = _production_accounts()
    trust_policy, attestation = _signed(unsigned_label)
    candidate, label, verification = _production_accounts(
        policy=trust_policy,
        attestation=attestation,
    )
    qualification = _qualify(
        candidate,
        label,
        verification,
        policy=trust_policy,
        attestation=attestation,
    )
    assert type(qualification) is FiCandidatePopulationQualification
    promotion_policy = FiPromotionAssessmentPolicy(
        qualification_root=qualification.qualification_root,
        candidate_claim_id=candidate.selected_claim.candidate_claim_id,
    )
    qualifications: list = []
    assessments: list = []

    process_muutoslaki(
        _request(
            policy=trust_policy,
            attestation=attestation,
            promotion_policy=promotion_policy,
        ),
        ProcessAmendmentSinks(
            draft_candidate_population_qualifications_out=qualifications,
            draft_authorization_assessments_out=assessments,
        ),
    )

    assert len(qualifications) == len(assessments) == 1
    emitted_qualification = qualifications[0]
    assessment = assessments[0]
    assert type(emitted_qualification) is FiCandidatePopulationQualification
    assert emitted_qualification.qualification_root == qualification.qualification_root
    assert emitted_qualification.candidate_account_root == (
        qualification.candidate_account_root
    )
    assert type(assessment) is AuthorizationAssessment
    assert assessment.authorization_status is AssessmentStatus.ELIGIBLE_FOR_DRY_RUN
    assert assessment.candidate_claim_id == candidate.selected_claim.candidate_claim_id
    assert assessment.policy_profile_fingerprint == (
        promotion_policy.policy_profile_fingerprint
    )
    assert assessment.unsatisfied_clauses == ()
    assert assessment.forbidden_proof_clauses == (
        FI_DRAFT_EXECUTION_SUBJECT_COMPATIBILITY_UNPROVED,
    )
    assert assessment.authorizes_mutation is False
    assert assessment.grants_execution_permit is False


@pytest.mark.parametrize(
    ("qualification_root", "candidate_claim_id"),
    [
        ("sha256:" + "1" * 64, None),
        (None, "sha256:" + "2" * 64),
    ],
)
def test_policy_for_another_qualification_or_claim_cannot_bind(
    qualification_root: str | None,
    candidate_claim_id: str | None,
) -> None:
    candidate, label, verification = _production_accounts()
    qualification = _qualify(candidate, label, verification)
    assert type(qualification) is FiCandidatePopulationQualification
    wrong_policy = FiPromotionAssessmentPolicy(
        qualification_root=(
            qualification_root or qualification.qualification_root
        ),
        candidate_claim_id=(
            candidate_claim_id
            or candidate.selected_claim.candidate_claim_id
        ),
    )

    result = assess_fi_draft_dry_run_eligibility(
        qualification,
        wrong_policy,
    )

    assert type(result) is FiAuthorizationAssessmentRejected
    assert "another qualification or claim" in result.diagnostic


@pytest.mark.parametrize(
    "field_name",
    ["qualification_root", "candidate_account_root"],
)
def test_assessment_rejects_stale_qualification_identity_without_repair(
    field_name: str,
) -> None:
    candidate, label, verification = _production_accounts()
    qualification = _qualify(candidate, label, verification)
    assert type(qualification) is FiCandidatePopulationQualification
    stale = replace(qualification)
    object.__setattr__(stale, field_name, "sha256:" + "0" * 64)
    before = (stale.qualification_root, stale.candidate_account_root)

    result = assess_fi_draft_dry_run_eligibility(stale, None)

    assert type(result) is FiAuthorizationAssessmentRejected
    assert (stale.qualification_root, stale.candidate_account_root) == before


@pytest.mark.parametrize(
    "field_name",
    ["policy_profile_fingerprint", "policy_selection_root"],
)
def test_assessment_rejects_stale_policy_identity_without_repair(
    field_name: str,
) -> None:
    candidate, label, verification = _production_accounts()
    qualification = _qualify(candidate, label, verification)
    assert type(qualification) is FiCandidatePopulationQualification
    policy = FiPromotionAssessmentPolicy(
        qualification_root=qualification.qualification_root,
        candidate_claim_id=candidate.selected_claim.candidate_claim_id,
    )
    object.__setattr__(policy, field_name, "sha256:" + "0" * 64)
    before = (
        policy.policy_profile_fingerprint,
        policy.policy_selection_root,
    )

    result = assess_fi_draft_dry_run_eligibility(qualification, policy)

    assert type(result) is FiAuthorizationAssessmentRejected
    assert (
        policy.policy_profile_fingerprint,
        policy.policy_selection_root,
    ) == before


def test_aliased_qualification_and_assessment_sinks_conserve_both_lanes() -> None:
    aliased: list = ["preexisting"]

    process_muutoslaki(
        _request(),
        ProcessAmendmentSinks(
            draft_candidate_population_qualifications_out=aliased,
            draft_authorization_assessments_out=aliased,
        ),
    )

    assert len(aliased) == 3
    assert aliased[0] == "preexisting"
    assert type(aliased[1]) is FiCandidatePopulationQualification
    assert type(aliased[2]) is AuthorizationAssessment


def test_aliased_qualification_and_assessment_sinks_key_error_propagates_without_receipts(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Aliased pilot sinks receive no fabricated receipts for a loud KeyError.

    The machine-cue builder's KeyError is a post-acquisition implementation
    error: it propagates through the public process entry, and neither the
    qualification nor the assessment sink gains a rejection receipt.
    """
    import lawvm.finland.fi_machine_cue_account as cue_module

    def raise_key_error(_source_bytes: bytes, _occurrence: object) -> None:
        raise KeyError("synthetic assessment alias guard-liveness witness")

    monkeypatch.setattr(
        cue_module,
        "build_fi_2000_1021_machine_cue_account",
        raise_key_error,
    )
    aliased: list = ["preexisting"]

    with pytest.raises(KeyError, match="synthetic assessment alias guard-liveness witness"):
        process_muutoslaki(
            _request(),
            ProcessAmendmentSinks(
                draft_candidate_population_qualifications_out=aliased,
                draft_authorization_assessments_out=aliased,
            ),
        )

    assert aliased == ["preexisting"]
    assert not any(
        type(item) in {FiCandidatePopulationQualificationRejection, FiAuthorizationAssessmentRejected}
        for item in aliased
    )
