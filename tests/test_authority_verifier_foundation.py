"""Focused AF0--AF2 authority/finality foundation tests.

These tests intentionally exercise only model-level verification and the
existing ephemeral phase-local decision carrier.  They do not create a store,
lease, history commit, finality claim, or public schema.
"""

from dataclasses import replace
from typing import cast

import pytest

from lawvm.core.authority_verifier import (
    AUTHORITY_FOUNDATION_PROTOCOL_ID,
    AccountDisposition,
    AccountLeaf,
    AuthorityAdmissionIssueCode,
    AuthorityAdmissionRequest,
    AuthorityAdmissionStatus,
    AuthorityPolicy,
    AuthorityPolicyQualificationIssueCode,
    AuthorityPolicyQualificationStatus,
    AuthorityPolicyAssessmentIssueCode,
    AuthorityPolicyAssessmentStatus,
    ExactStateSnapshot,
    ExpectedTransitionAccount,
    IndependentTransitionVerifier,
    IndependentVerifierInput,
    PrimitiveAccountObservation,
    SubjectSnapshot,
    VerificationIssueCode,
    VerificationStatus,
    assess_verification,
    build_execution_authorization_projection,
    evaluate_authority_admission,
    qualify_authority_policy,
    to_phase_local_admission_decision,
)
from lawvm.core.apply_seam import PhaseLocalAdmissionRequest
from lawvm.core.ir import LegalOperation
from lawvm.substrate.canonical_json import JsonValue, semantic_hash

def _value_hash(value: JsonValue) -> str:
    return semantic_hash(value)


def _input(
    *,
    expected_state: ExactStateSnapshot | None = None,
    actual_state: ExactStateSnapshot | None = None,
    observations: tuple[PrimitiveAccountObservation, ...] | None = None,
    expected_account: ExpectedTransitionAccount | None = None,
) -> IndependentVerifierInput:
    subject = SubjectSnapshot(subject_id="subject-1", member_ids=("member-1",))
    state = ExactStateSnapshot(namespace_id="lawvm-test", generation=0, state_units=())
    expected = expected_account or ExpectedTransitionAccount(
        leaves=(
            AccountLeaf(
                category="operation",
                key="member-1",
                value_hash=_value_hash({"after": "x"}),
            ),
        )
    )
    actual = observations or (
        PrimitiveAccountObservation(
            category="operation",
            key="member-1",
            value={"after": "x"},
            source_id="independent-observation-1",
        ),
    )
    return IndependentVerifierInput(
        proposal_id="proposal-1",
        verifier_id="verifier-1",
        protocol_id=AUTHORITY_FOUNDATION_PROTOCOL_ID,
        expected_subject=subject,
        actual_subject=subject,
        expected_state=expected_state or state,
        actual_state=actual_state or state,
        expected_account=expected,
        actual_observations=actual,
    )


def test_independent_expected_universe_mismatch_is_a_blocking_residual() -> None:
    value = _input(
        observations=(
            PrimitiveAccountObservation(
                category="operation",
                key="member-1",
                value={"after": "x"},
                source_id="independent-observation-1",
            ),
            PrimitiveAccountObservation(
                category="operation",
                key="unexpected-member",
                value={"after": "y"},
                source_id="independent-observation-2",
            ),
        )
    )

    report = IndependentTransitionVerifier().check(value)

    assert report.status is VerificationStatus.UNSUPPORTED
    mismatch = [
        residual
        for residual in report.residuals
        if residual.code is VerificationIssueCode.EXPECTED_UNIVERSE_MISMATCH
    ]
    assert mismatch
    assert all(residual.blocking for residual in report.residuals)
    assert report.replay_authorized is False


def test_af2_names_each_account_and_dependency_prerequisite() -> None:
    report = IndependentTransitionVerifier().check(_input())

    codes = {residual.code for residual in report.residuals}
    assert {
        VerificationIssueCode.CANONICAL_PROPOSAL_ROOT_OWNER_UNBOUND,
        VerificationIssueCode.EXECUTION_SUBJECT_OWNER_UNBOUND,
        VerificationIssueCode.INDEPENDENT_BEFORE_STATE_OWNER_UNBOUND,
        VerificationIssueCode.CANONICAL_OPERATION_ACCOUNT_ADAPTER_UNBOUND,
        VerificationIssueCode.NEUTRAL_ACCOUNT_SCHEMA_UNRATIFIED,
        VerificationIssueCode.INDEPENDENT_ACTUAL_ACCOUNT_OWNER_UNBOUND,
        VerificationIssueCode.SOURCE_DEPENDENCY_CONTEXT_UNBOUND,
        VerificationIssueCode.SOURCE_ACCOUNT_ADMISSION_CONTEXT_UNQUALIFIED,
        VerificationIssueCode.QUALIFICATION_MATRIX_INCOMPLETE,
        VerificationIssueCode.CANONICAL_ACCOUNT_OWNER_UNBOUND,
    } <= codes
    assert report.status is VerificationStatus.UNSUPPORTED
    assert report.authorizes_mutation is False


def test_observation_witness_is_evidence_and_not_an_account_root_mismatch() -> None:
    value = _input(
        observations=(
            PrimitiveAccountObservation(
                category="operation",
                key="member-1",
                value={"after": "x"},
                source_id="independent-observation-1",
                witness="receipt-witness-1",
            ),
        )
    )
    report = IndependentTransitionVerifier().check(value)
    assert report.status is VerificationStatus.UNSUPPORTED
    assert any(
        residual.code is VerificationIssueCode.CANONICAL_ACCOUNT_OWNER_UNBOUND
        for residual in report.residuals
    )


def test_protocol_is_owned_by_the_checker_and_witness_replacement_changes_binding() -> None:
    value = _input()
    forged_protocol = replace(value, protocol_id="caller-forged-protocol")
    protocol_report = IndependentTransitionVerifier().check(forged_protocol)
    assert protocol_report.status is VerificationStatus.UNSUPPORTED
    assert any(
        residual.code is VerificationIssueCode.PROTOCOL_MISMATCH
        for residual in protocol_report.residuals
    )

    witnessed = replace(
        value,
        actual_observations=(
            PrimitiveAccountObservation(
                category="operation",
                key="member-1",
                value={"after": "x"},
                source_id="independent-observation-1",
                witness="witness-a",
            ),
        ),
    )
    changed_witness = replace(
        witnessed,
        actual_observations=(
            replace(witnessed.actual_observations[0], witness="witness-b"),
        ),
    )
    assert witnessed.recompute_binding_root() != changed_witness.recompute_binding_root()


def test_root_mutation_and_aba_generation_are_not_hidden_by_equal_state_root() -> None:
    clean = _input()
    mutated_state = clean.actual_state
    object.__setattr__(mutated_state, "state_root", _value_hash({"tampered": True}))
    mutated = IndependentTransitionVerifier().check(clean)
    assert any(
        residual.code is VerificationIssueCode.STATE_ROOT_MUTATED
        for residual in mutated.residuals
    )
    assert mutated.status is VerificationStatus.UNSUPPORTED

    before = ExactStateSnapshot(namespace_id="lawvm-test", generation=0, state_units=())
    aba = ExactStateSnapshot(
        namespace_id="lawvm-test",
        generation=1,
        state_units=(),
        parent_head_id=before.head_id,
        parent_commit_id="commit-1",
    )
    report = IndependentTransitionVerifier().check(
        _input(expected_state=before, actual_state=aba)
    )
    assert report.status is VerificationStatus.UNSUPPORTED
    assert any(
        residual.code is VerificationIssueCode.STATE_GENERATION_MISMATCH
        for residual in report.residuals
    )


def test_nested_observation_mutation_recomputes_binding_and_stays_unsupported() -> None:
    value = _input()
    observation_value = value.actual_observations[0].value
    assert isinstance(observation_value, dict)
    cast(dict[str, JsonValue], observation_value)["after"] = "mutated"

    assert value.recompute_binding_root() != value.input_binding_root
    report = IndependentTransitionVerifier().check(value)
    assert report.status is VerificationStatus.UNSUPPORTED
    assert any(
        residual.code is VerificationIssueCode.INPUT_SHAPE_INVALID
        for residual in report.residuals
    )


def test_expected_account_cached_leaf_and_universe_roots_are_checked() -> None:
    value = _input()
    expected = value.expected_account
    object.__setattr__(expected, "universe_root", _value_hash({"tampered": "universe"}))
    object.__setattr__(expected.leaves[0], "leaf_hash", _value_hash({"tampered": "leaf"}))

    report = IndependentTransitionVerifier().check(value)
    codes = {residual.code for residual in report.residuals}
    assert VerificationIssueCode.EXPECTED_ACCOUNT_UNIVERSE_ROOT_MUTATED in codes
    assert VerificationIssueCode.EXPECTED_ACCOUNT_LEAF_ROOT_MUTATED in codes
    assert report.status is VerificationStatus.UNSUPPORTED


def test_policy_assessment_and_phase_local_admission_are_separate() -> None:
    value = _input()
    report = IndependentTransitionVerifier().check(value)
    policy = AuthorityPolicy(policy_id="policy-1", trusted_verifier_ids=("verifier-1",))
    assessment = assess_verification(report, value, policy)
    projection = build_execution_authorization_projection(assessment)

    assert assessment.status is AuthorityPolicyAssessmentStatus.REJECTED
    assert any(
        residual.code is AuthorityPolicyAssessmentIssueCode.POLICY_OWNER_UNBOUND
        for residual in assessment.residuals
    )
    assert projection.replay_authorized is False
    assert projection.execution_authorization.assessment_satisfied() is False
    assert projection.execution_authorization.assessment_verdict.value == "unsatisfied"

    request = AuthorityAdmissionRequest(verifier_input=value, report=report, policy=policy, assessment=assessment, projection=projection)
    admitted = evaluate_authority_admission(request)
    assert admitted.status is AuthorityAdmissionStatus.REJECTED
    assert admitted.replay_authorized is False
    admission_codes = {residual.code for residual in admitted.residuals}
    assert {
        AuthorityAdmissionIssueCode.ACTIVE_APPLY_TRANSACTION_OWNER_UNBOUND,
        AuthorityAdmissionIssueCode.CALLER_ADMISSION_CALLBACK_FORBIDDEN,
        AuthorityAdmissionIssueCode.PORTABLE_AUTHORIZATION_CARRIER_FORBIDDEN,
        AuthorityAdmissionIssueCode.TRUSTED_KERNEL_OWNER_UNRATIFIED,
        AuthorityAdmissionIssueCode.VERIFIER_POLICY_OWNER_UNBOUND,
        AuthorityAdmissionIssueCode.EXACT_HEAD_GENERATION_CAS_OWNER_UNBOUND,
        AuthorityAdmissionIssueCode.NAMESPACE_ISOLATION_UNPROVED,
        AuthorityAdmissionIssueCode.DURABLE_NAMESPACE_STORE_UNBOUND,
        AuthorityAdmissionIssueCode.CRASH_RECOVERY_CONTRACT_UNPROVED,
        AuthorityAdmissionIssueCode.CURRENT_DEPENDENCY_RECHECK_OWNER_UNBOUND,
        AuthorityAdmissionIssueCode.HISTORY_RELIANCE_OWNER_UNBOUND,
        AuthorityAdmissionIssueCode.MODEL_ONLY_BRIDGE_BLOCKED,
    } <= admission_codes
    assert admitted.request_binding_root == request.request_binding_root
    assert admitted.expected_subject_root == value.expected_subject.subject_root
    assert admitted.expected_state_head_id == value.expected_state.head_id
    clean_request = AuthorityAdmissionRequest(verifier_input=value, report=report, policy=policy, assessment=assessment, projection=projection)

    object.__setattr__(request, "request_binding_root", _value_hash({"forged": True}))
    stale_request_root = evaluate_authority_admission(request)
    assert stale_request_root.status is AuthorityAdmissionStatus.REJECTED

    later_state = ExactStateSnapshot(
        namespace_id="lawvm-test",
        generation=1,
        state_units=(),
        parent_head_id=value.actual_state.head_id,
        parent_commit_id="commit-1",
    )
    stale_request = AuthorityAdmissionRequest(
        verifier_input=replace(value, actual_state=later_state),
        report=report,
        policy=policy,
        assessment=assessment,
        projection=projection,
    )
    stale = evaluate_authority_admission(stale_request)
    assert stale.status is AuthorityAdmissionStatus.REJECTED
    assert stale.replay_authorized is False

    apply_request = PhaseLocalAdmissionRequest(
        # The existing seam owns operation typing; this test pins identity
        # binding only.
        op=cast(LegalOperation, object()),
        before_state=object(),
        candidate_state=object(),
        authorization_assessment=projection.execution_authorization,
        mutation_boundary_status="proved",
        mutation_boundary_proof=None,
    )
    seam_decision = to_phase_local_admission_decision(apply_request, clean_request)
    assert seam_decision.request is apply_request
    assert seam_decision.admitted is False
    for code in (
        AuthorityAdmissionIssueCode.ACTIVE_APPLY_TRANSACTION_OWNER_UNBOUND,
        AuthorityAdmissionIssueCode.CALLER_ADMISSION_CALLBACK_FORBIDDEN,
        AuthorityAdmissionIssueCode.PORTABLE_AUTHORIZATION_CARRIER_FORBIDDEN,
        AuthorityAdmissionIssueCode.TRUSTED_KERNEL_OWNER_UNRATIFIED,
        AuthorityAdmissionIssueCode.VERIFIER_POLICY_OWNER_UNBOUND,
        AuthorityAdmissionIssueCode.EXACT_HEAD_GENERATION_CAS_OWNER_UNBOUND,
        AuthorityAdmissionIssueCode.NAMESPACE_ISOLATION_UNPROVED,
        AuthorityAdmissionIssueCode.DURABLE_NAMESPACE_STORE_UNBOUND,
        AuthorityAdmissionIssueCode.CRASH_RECOVERY_CONTRACT_UNPROVED,
        AuthorityAdmissionIssueCode.CURRENT_DEPENDENCY_RECHECK_OWNER_UNBOUND,
        AuthorityAdmissionIssueCode.HISTORY_RELIANCE_OWNER_UNBOUND,
        AuthorityAdmissionIssueCode.MODEL_ONLY_BRIDGE_BLOCKED,
    ):
        assert any(code.value in proof for proof in seam_decision.required_proofs)


def test_policy_does_not_accept_a_caller_forged_verified_report() -> None:
    value = _input()
    clean = IndependentTransitionVerifier().check(value)
    forged = replace(
        clean,
        expected_account_root=_value_hash({"forged": "account"}),
    )
    policy = AuthorityPolicy(policy_id="policy-1", trusted_verifier_ids=("verifier-1",))

    assessment = assess_verification(forged, value, policy)

    assert assessment.status is AuthorityPolicyAssessmentStatus.REJECTED


def test_policy_qualification_is_structural_and_owner_blocker_remains_live() -> None:
    value = _input()
    policy = AuthorityPolicy(policy_id="policy-1", trusted_verifier_ids=("verifier-1",))

    qualification = qualify_authority_policy(
        policy,
        verifier_id=value.verifier_id,
        protocol_id=value.protocol_id,
    )
    assert qualification.status is AuthorityPolicyQualificationStatus.STRUCTURALLY_VALID
    assert qualification.structurally_valid()
    assert qualification.residuals == ()
    assert qualification.authorizes_mutation is False
    assert qualification.replay_authorized is False
    assert qualification.qualification_root == qualification.recompute_root()

    assessment = assess_verification(
        IndependentTransitionVerifier().check(value), value, policy
    )
    assert assessment.policy_qualification == qualification
    assert assessment.status is AuthorityPolicyAssessmentStatus.REJECTED
    assert any(
        residual.code is AuthorityPolicyAssessmentIssueCode.POLICY_OWNER_UNBOUND
        for residual in assessment.residuals
    )
    assert not any(
        residual.code is AuthorityPolicyAssessmentIssueCode.POLICY_CONTRACT_UNQUALIFIED
        for residual in assessment.residuals
    )


def test_forged_protocol_set_is_a_typed_production_path_policy_blocker() -> None:
    value = _input()
    policy = AuthorityPolicy(
        policy_id="policy-1",
        trusted_verifier_ids=("verifier-1",),
        trusted_protocol_ids=(AUTHORITY_FOUNDATION_PROTOCOL_ID, "caller-protocol"),
    )

    qualification = qualify_authority_policy(
        policy,
        verifier_id=value.verifier_id,
        protocol_id=value.protocol_id,
    )
    assert qualification.status is AuthorityPolicyQualificationStatus.BLOCKED
    assert any(
        residual.code
        is AuthorityPolicyQualificationIssueCode.PROTOCOL_SET_NOT_CANONICAL
        for residual in qualification.residuals
    )

    assessment = assess_verification(
        IndependentTransitionVerifier().check(value), value, policy
    )
    assert assessment.status is AuthorityPolicyAssessmentStatus.REJECTED
    assert any(
        residual.code is AuthorityPolicyAssessmentIssueCode.POLICY_CONTRACT_UNQUALIFIED
        for residual in assessment.residuals
    )


def test_stale_policy_root_reaches_the_live_acceptance_assessment() -> None:
    value = _input()
    policy = AuthorityPolicy(policy_id="policy-1", trusted_verifier_ids=("verifier-1",))
    object.__setattr__(policy, "policy_root", _value_hash({"forged": "policy"}))

    qualification = qualify_authority_policy(
        policy,
        verifier_id=value.verifier_id,
        protocol_id=value.protocol_id,
    )
    assert qualification.status is AuthorityPolicyQualificationStatus.BLOCKED
    assert any(
        residual.code is AuthorityPolicyQualificationIssueCode.POLICY_ROOT_MUTATED
        for residual in qualification.residuals
    )

    assessment = assess_verification(
        IndependentTransitionVerifier().check(value), value, policy
    )
    assert assessment.status is AuthorityPolicyAssessmentStatus.REJECTED
    assert any(
        residual.code is AuthorityPolicyAssessmentIssueCode.POLICY_CONTRACT_UNQUALIFIED
        for residual in assessment.residuals
    )


def test_nested_policy_qualification_root_cannot_hide_from_projection() -> None:
    value = _input()
    policy = AuthorityPolicy(policy_id="policy-1", trusted_verifier_ids=("verifier-1",))
    assessment = assess_verification(
        IndependentTransitionVerifier().check(value), value, policy
    )
    object.__setattr__(
        assessment.policy_qualification,
        "qualification_root",
        _value_hash({"forged": "qualification"}),
    )

    assert assessment.assessment_root != assessment.recompute_root()
    with pytest.raises(ValueError, match="assessment root is stale"):
        build_execution_authorization_projection(assessment)


def test_untrusted_verifier_is_not_promoted_by_policy_qualification() -> None:
    value = _input()
    policy = AuthorityPolicy(policy_id="policy-1", trusted_verifier_ids=("other-verifier",))

    qualification = qualify_authority_policy(
        policy,
        verifier_id=value.verifier_id,
        protocol_id=value.protocol_id,
    )
    assert qualification.status is AuthorityPolicyQualificationStatus.BLOCKED
    assert any(
        residual.code is AuthorityPolicyQualificationIssueCode.VERIFIER_NOT_TRUSTED
        for residual in qualification.residuals
    )
    assessment = assess_verification(
        IndependentTransitionVerifier().check(value), value, policy
    )
    assert assessment.status is AuthorityPolicyAssessmentStatus.REJECTED
    assert any(
        residual.code is AuthorityPolicyAssessmentIssueCode.VERIFIER_NOT_TRUSTED
        for residual in assessment.residuals
    )


def test_noop_tombstone_and_account_gap_residuals_remain_blocking() -> None:
    expected = ExpectedTransitionAccount(
        leaves=(
            AccountLeaf(
                category="declared_noop",
                key="noop-1",
                value_hash=_value_hash({"unchanged": True}),
                disposition=AccountDisposition.DECLARED_NOOP,
            ),
            AccountLeaf(
                category="tombstone",
                key="tombstone-1",
                value_hash=_value_hash({"removed": True}),
                disposition=AccountDisposition.TOMBSTONE,
            ),
        )
    )
    value = _input(
        expected_account=expected,
        observations=(
            PrimitiveAccountObservation(
                category="declared_noop",
                key="noop-1",
                value={"unchanged": True},
                source_id="observation-noop",
                disposition=AccountDisposition.DECLARED_NOOP,
            ),
            PrimitiveAccountObservation(
                category="tombstone",
                key="tombstone-1",
                value={"removed": True},
                source_id="observation-tombstone",
                disposition=AccountDisposition.TOMBSTONE,
            ),
        ),
    )
    report = IndependentTransitionVerifier().check(value)
    codes = {residual.code for residual in report.residuals}
    assert VerificationIssueCode.NOOP_WITNESS_MISSING in codes
    assert VerificationIssueCode.TOMBSTONE_WITNESS_MISSING in codes
    assert report.status is VerificationStatus.UNSUPPORTED

    gap = replace(
        value,
        actual_observations=(
            PrimitiveAccountObservation(
                category="operation",
                key="member-1",
                value={"after": "x"},
                source_id="observation-gap",
                disposition=AccountDisposition.RESIDUAL,
            ),
        ),
    )
    gap_report = IndependentTransitionVerifier().check(gap)
    assert any(residual.code is VerificationIssueCode.ACCOUNT_GAP for residual in gap_report.residuals)
    assert all(residual.blocking for residual in gap_report.residuals)


def test_model_only_surface_has_no_store_or_crash_authority() -> None:
    value = _input()
    report = IndependentTransitionVerifier().check(value)
    assert report.model_only is True
    assert report.authorizes_mutation is False
    assert report.replay_authorized is False
    assert not hasattr(IndependentTransitionVerifier, "store")
    assert not hasattr(IndependentTransitionVerifier, "crash")
    assert not hasattr(report, "to_canonical_dict")


def test_admission_names_absent_production_cas_store_and_recovery_owners() -> None:
    """Pin the three current unbound-owner residual details after model banking."""

    value = _input()
    report = IndependentTransitionVerifier().check(value)
    policy = AuthorityPolicy(policy_id="policy-1", trusted_verifier_ids=("verifier-1",))
    assessment = assess_verification(report, value, policy)
    projection = build_execution_authorization_projection(assessment)
    request = AuthorityAdmissionRequest(verifier_input=value, report=report, policy=policy, assessment=assessment, projection=projection)

    admitted = evaluate_authority_admission(request)

    assert admitted.status is AuthorityAdmissionStatus.REJECTED
    assert admitted.replay_authorized is False
    assert admitted.authorizes_mutation is False
    by_code = {residual.code: residual.detail for residual in admitted.residuals}
    assert (
        by_code[AuthorityAdmissionIssueCode.EXACT_HEAD_GENERATION_CAS_OWNER_UNBOUND]
        == (
            "no maintained production owner binds exact-head/generation CAS to "
            "reservation and commit; the banked mechanism model is not that owner"
        )
    )
    assert (
        by_code[AuthorityAdmissionIssueCode.DURABLE_NAMESPACE_STORE_UNBOUND]
        == (
            "no maintained production namespace-store owner binds crash-safe "
            "head/history publication to this admission path"
        )
    )
    assert (
        by_code[AuthorityAdmissionIssueCode.CRASH_RECOVERY_CONTRACT_UNPROVED]
        == (
            "the banked model witnesses do not prove a production old-or-new "
            "recovery contract or bind reservation consumption into this path"
        )
    )
