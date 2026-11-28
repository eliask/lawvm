"""Extraction-correction review attestation against a source-history fixture."""

from dataclasses import replace

from lawvm.substrate.roots import set_root
from lawvm.substrate.source import ExtractionCorrectionAssertion, LegalEffect
from lawvm.substrate.source_history import (
    SourceAccount,
    SourceHistoryPolicy,
    SourceResidualCode,
    SourceUnitDeltaAccount,
)
from lawvm.substrate.source_review import (
    ExtractionCorrectionReviewAttestation,
    ExtractionCorrectionReviewConclusion,
    ExtractionCorrectionSubjectStatus,
    check_extraction_correction_review,
)
from tests.test_source_history import _correction_vertical_fixture

def _assertion(account: SourceAccount) -> ExtractionCorrectionAssertion:
    old_revision, new_revision = account.revisions
    return ExtractionCorrectionAssertion(
        manifestation_id=account.manifestations[0].manifestation_id(),
        old_source_unit_id=old_revision.revision_id(),
        new_source_unit_id=new_revision.revision_id(),
        reason="reviewed extraction correction",
        legal_effect=LegalEffect.EVIDENCE_ONLY,
        asserted_under_review=True,
    )


def _attestation(
    account: SourceAccount,
    policy: SourceHistoryPolicy,
    delta: SourceUnitDeltaAccount,
    assertion: ExtractionCorrectionAssertion,
) -> ExtractionCorrectionReviewAttestation:
    return ExtractionCorrectionReviewAttestation(
        correction_event_id=assertion.correction_event_id(),
        delta_account_id=delta.delta_account_id(),
        old_revision_root=set_root("source_unit_revision", delta.old_revision_ids),
        new_revision_root=set_root("source_unit_revision", delta.new_revision_ids),
        manifestation_id=assertion.manifestation_id,
        input_root=account.manifestations[0].raw_witness_hash,
        subject_root=delta.correspondence_root(),
        reviewer_id="fi:reviewer:extraction",
        reviewer_capacity="extraction-reviewer",
        protocol_id="fi:extraction-review:v1",
        policy_root=policy.policy_root(),
        conclusion=ExtractionCorrectionReviewConclusion.ACCEPTED,
        recorded_at="2026-08-16T00:00:00Z",
        evidence_root=account.manifestations[0].raw_witness_hash,
    )


def test_extraction_review_attestation_closes_over_real_delta_fixture() -> None:
    account, policy, delta, correction = _correction_vertical_fixture(extraction_revision=True)
    assert correction is not None
    assertion = _assertion(account)
    attestation = _attestation(account, policy, delta, assertion)

    assert attestation.correction_event_id == correction.correction_event_id
    assert not check_extraction_correction_review(
        account,
        assertion,
        attestation,
        expected_policy_root=policy.policy_root(),
    )
    assert not attestation.authorizes_mutation
    assert not attestation.replay_authorized


def test_extraction_review_keeps_stale_roots_and_policy_typed() -> None:
    account, policy, delta, correction = _correction_vertical_fixture(extraction_revision=True)
    assert correction is not None
    assertion = _assertion(account)
    attestation = _attestation(account, policy, delta, assertion)
    stale = replace(
        attestation,
        old_revision_root=account.revisions[0].semantic_text_hash,
        input_root=account.revisions[0].semantic_text_hash,
        policy_root=account.revisions[0].semantic_metadata_root,
    )

    codes = {
        item.code
        for item in check_extraction_correction_review(
            account,
            assertion,
            stale,
            expected_policy_root=policy.policy_root(),
        )
    }
    assert SourceResidualCode.EXTRACTION_REVIEW_OLD_ROOT_MISMATCH in codes
    assert SourceResidualCode.EXTRACTION_REVIEW_INPUT_ROOT_MISMATCH in codes
    assert SourceResidualCode.EXTRACTION_REVIEW_POLICY_MISMATCH in codes


def test_subject_change_is_an_explicit_invalidating_review_relation() -> None:
    account, policy, delta, correction = _correction_vertical_fixture(extraction_revision=True)
    assert correction is not None
    assertion = _assertion(account)
    attestation = _attestation(account, policy, delta, assertion)
    invalidated = replace(
        attestation,
        conclusion=ExtractionCorrectionReviewConclusion.WITHDRAWN,
        subject_status=ExtractionCorrectionSubjectStatus.INVALIDATED,
        retracts_attestation_id=attestation.attestation_id(),
    )

    assert not check_extraction_correction_review(
        account,
        assertion,
        invalidated,
        expected_policy_root=policy.policy_root(),
    )
    accepted_invalidated = replace(
        invalidated,
        conclusion=ExtractionCorrectionReviewConclusion.ACCEPTED,
        retracts_attestation_id=None,
    )
    codes = {
        item.code
        for item in check_extraction_correction_review(
            account,
            assertion,
            accepted_invalidated,
            expected_policy_root=policy.policy_root(),
        )
    }
    assert SourceResidualCode.EXTRACTION_REVIEW_SUBJECT_INVALIDATION in codes


def test_review_relation_retraction_requires_withdrawn_conclusion() -> None:
    account, policy, delta, correction = _correction_vertical_fixture(extraction_revision=True)
    assert correction is not None
    assertion = _assertion(account)
    attestation = _attestation(account, policy, delta, assertion)
    retracted = replace(attestation, retracts_attestation_id=attestation.attestation_id())

    codes = {
        item.code
        for item in check_extraction_correction_review(
            account,
            assertion,
            retracted,
            expected_policy_root=policy.policy_root(),
        )
    }
    assert SourceResidualCode.EXTRACTION_REVIEW_RELATION_INVALID in codes
