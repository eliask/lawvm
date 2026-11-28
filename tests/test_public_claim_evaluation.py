"""Focused production tests for the non-authorizing public-claim foundation."""

from dataclasses import replace

import pytest

from lawvm.core.authority_verifier import (
    AUTHORITY_FOUNDATION_PROTOCOL_ID,
    AccountLeaf,
    ExpectedTransitionAccount,
    ExactStateSnapshot,
    IndependentTransitionVerifier,
    IndependentVerifierInput,
    PrimitiveAccountObservation,
    SubjectSnapshot,
)
from lawvm.core.claim_surface_manifest import ClaimSurfaceManifest, ClaimSpec
from lawvm.core.public_claim_evaluation import (
    AtomicClaimKind,
    AtomicClaimResult,
    ClaimContext,
    ClaimIssueCode,
    ContextBinding,
    ContextKind,
    EvaluationVerdict,
    EvaluatorPolicyBinding,
    PublicClaimEvaluationError,
    PublicClaimEvaluationRejection,
    PublicClaimEvaluationReport,
    PublicClaimLifecycleStatus,
    PublicClaimPolicy,
    PublicClaimRule,
    RootEqualityObservation,
    SourceAvailabilityObservation,
    SourceAvailabilityStatus,
    assess_atom,
    evaluate_artifact_integrity_fact,
    evaluate_authority_verification_fact,
    evaluate_claim,
    evaluate_manifest_root_fact,
    evaluate_source_availability_fact,
    evaluation_report,
    manifest_rules,
)
from lawvm.substrate.canonical_json import JsonValue, semantic_hash
from lawvm.substrate.roots import leaf_hash

def _root(domain: str, value: str = "x") -> str:
    return leaf_hash(domain, value)


def _manifest() -> ClaimSurfaceManifest:
    return ClaimSurfaceManifest(
        (
            ClaimSpec(
                claim_id="lawvm.test.source.v1",
                public_sentence="A bounded source fact is evaluated for one exact context.",
            ),
        )
    )


def _context(manifest: ClaimSurfaceManifest) -> ClaimContext:
    return ClaimContext(
        ContextKind.SOURCE_BUNDLE,
        (
            ContextBinding("subject_root", _root("subject")),
            ContextBinding("source_bundle_root", _root("source")),
            ContextBinding("claim_surface_manifest_root", manifest.manifest_root()),
        ),
    )


def _policy(
    manifest: ClaimSurfaceManifest,
    *bindings: EvaluatorPolicyBinding,
) -> PublicClaimPolicy:
    return PublicClaimPolicy(
        policy_id="policy:test:v1",
        trusted_evaluators=tuple(bindings),
        rule_set_root=_root("rules"),
        claim_surface_manifest_root=manifest.manifest_root(),
    )


def _authority_input() -> IndependentVerifierInput:
    subject = SubjectSnapshot(subject_id="public-claim-subject", member_ids=("member-1",))
    state = ExactStateSnapshot(namespace_id="lawvm-public-claim", generation=0, state_units=())
    value: JsonValue = {"after": "x"}
    expected = ExpectedTransitionAccount(
        leaves=(
            AccountLeaf(
                category="operation",
                key="member-1",
                value_hash=semantic_hash(value),
            ),
        )
    )
    return IndependentVerifierInput(
        proposal_id="public-claim-proposal",
        verifier_id="public-claim-verifier",
        protocol_id=AUTHORITY_FOUNDATION_PROTOCOL_ID,
        expected_subject=subject,
        actual_subject=subject,
        expected_state=state,
        actual_state=state,
        expected_account=expected,
        actual_observations=(
            PrimitiveAccountObservation(
                category="operation",
                key="member-1",
                value=value,
                source_id="public-claim-observation",
            ),
        ),
    )


def test_context_binding_is_exact_and_order_independent() -> None:
    manifest = _manifest()
    a = _context(manifest)
    b = ClaimContext(ContextKind.SOURCE_BUNDLE, tuple(reversed(a.bindings)))
    assert a.context_id == b.context_id
    assert a.to_canonical_dict() == b.to_canonical_dict()

    with pytest.raises(PublicClaimEvaluationError, match="unknown context binding"):
        ContextBinding("unbounded_scope", "anything")


def test_manifest_root_fact_is_typed_and_non_authorizing() -> None:
    manifest = _manifest()
    context = _context(manifest)
    evaluator = EvaluatorPolicyBinding(
        AtomicClaimKind.CLAIM_SURFACE_MANIFEST_ROOT_BOUND,
        "lawvm.manifest-root-evaluator:v1",
        _root("manifest-evaluator"),
    )
    established = evaluate_manifest_root_fact(
        context,
        evaluator,
        manifest,
        observed_root=manifest.manifest_root(),
    )
    assert established.verdict is EvaluationVerdict.ESTABLISHED
    assert established.authorizes_mutation is False

    refuted = evaluate_manifest_root_fact(
        context,
        evaluator,
        manifest,
        observed_root=_root("other-manifest"),
    )
    assert refuted.verdict is EvaluationVerdict.REFUTED
    assert refuted.reason_codes == ("manifest_root_mismatch",)


def test_source_digest_only_is_uncheckable_not_invalid() -> None:
    manifest = _manifest()
    context = _context(manifest)
    evaluator = EvaluatorPolicyBinding(
        AtomicClaimKind.SOURCE_BYTES_AVAILABLE,
        "lawvm.source-availability-evaluator:v1",
        _root("source-evaluator"),
    )
    result = evaluate_source_availability_fact(
        context,
        evaluator,
        SourceAvailabilityObservation(status=SourceAvailabilityStatus.DIGEST_ONLY, source_root=_root("source")),
    )
    assert result.verdict is EvaluationVerdict.UNCHECKABLE
    assert result.verdict is not EvaluationVerdict.INVALID


def test_policy_accepts_only_exact_evaluator_contract() -> None:
    manifest = _manifest()
    context = _context(manifest)
    trusted = EvaluatorPolicyBinding(
        AtomicClaimKind.ARTIFACT_INTEGRITY,
        "lawvm.integrity-evaluator:v1",
        _root("integrity-contract"),
    )
    policy = _policy(manifest, trusted)
    accepted = evaluate_artifact_integrity_fact(
        context,
        trusted,
        RootEqualityObservation(expected_root=_root("artifact"), observed_root=_root("artifact")),
    )
    untrusted = replace(accepted, evaluator_id="other:evaluator:v1")
    assessment = assess_atom(
        (untrusted,),
        policy,
        context_id=context.context_id,
        atom=AtomicClaimKind.ARTIFACT_INTEGRITY,
    )
    assert assessment.verdict is EvaluationVerdict.NOT_COMPUTED
    assert any(
        issue.code is ClaimIssueCode.UNTRUSTED_RESULT_IGNORED
        for issue in assessment.issues
    )


def test_assess_atom_rejects_stale_atomic_result_commitment() -> None:
    manifest = _manifest()
    context = _context(manifest)
    evaluator = EvaluatorPolicyBinding(
        AtomicClaimKind.ARTIFACT_INTEGRITY,
        "lawvm.integrity-evaluator:v1",
        _root("integrity-contract"),
    )
    policy = _policy(manifest, evaluator)
    result = evaluate_artifact_integrity_fact(
        context,
        evaluator,
        RootEqualityObservation(expected_root=_root("artifact"), observed_root=_root("artifact")),
    )
    # Simulate a decoded/frozen carrier whose semantic body changed after the
    # constructor committed its result_id.  The evaluator waist must retain a
    # typed residual and cannot let the stale positive reach a claim.
    object.__setattr__(result, "verdict", EvaluationVerdict.REFUTED)
    assessment = assess_atom(
        (result,),
        policy,
        context_id=context.context_id,
        atom=AtomicClaimKind.ARTIFACT_INTEGRITY,
    )
    assert assessment.verdict is EvaluationVerdict.INVALID
    assert any(
        issue.code is ClaimIssueCode.RESULT_ROOT_MISMATCH
        for issue in assessment.issues
    )


def test_evaluate_claim_rejects_tampered_atomic_carrier_at_production_waist() -> None:
    manifest = _manifest()
    context = _context(manifest)
    evaluator = EvaluatorPolicyBinding(
        AtomicClaimKind.ARTIFACT_INTEGRITY,
        "lawvm.integrity-evaluator:v1",
        _root("integrity-contract"),
    )
    policy = _policy(manifest, evaluator)
    rule = PublicClaimRule(
        manifest_root=manifest.manifest_root(),
        claim_id=manifest.claims[0].claim_id,
        claim_body_hash=manifest.claims[0].claim_body_hash(),
        required_atoms=(AtomicClaimKind.ARTIFACT_INTEGRITY,),
    )
    result = evaluate_artifact_integrity_fact(
        context,
        evaluator,
        RootEqualityObservation(expected_root=_root("artifact"), observed_root=_root("artifact")),
    )
    # The canonical JSON commitment treats a list and tuple identically.  A
    # commitment-only check would therefore trust this post-construction
    # carrier and let the stale result_id reach ESTABLISHED.  The evaluator
    # waist must retain the malformed typed carrier as INVALID instead.
    object.__setattr__(result, "evidence_roots", list(result.evidence_roots))
    evaluation = evaluate_claim(manifest, context, policy, rule, (result,))
    assert evaluation.evaluator_verdict is EvaluationVerdict.INVALID
    assert evaluation.requirements[0].verdict is EvaluationVerdict.INVALID
    assert any(
        issue.code is ClaimIssueCode.RESULT_ROOT_MISMATCH
        for issue in evaluation.issues
    )


def test_evaluate_claim_rejects_stale_context_commitment_before_atom_assessment() -> None:
    manifest = _manifest()
    context = _context(manifest)
    evaluator = EvaluatorPolicyBinding(
        AtomicClaimKind.ARTIFACT_INTEGRITY,
        "lawvm.integrity-evaluator:v1",
        _root("integrity-contract"),
    )
    policy = _policy(manifest, evaluator)
    rule = PublicClaimRule(
        manifest_root=manifest.manifest_root(),
        claim_id=manifest.claims[0].claim_id,
        claim_body_hash=manifest.claims[0].claim_body_hash(),
        required_atoms=(AtomicClaimKind.ARTIFACT_INTEGRITY,),
    )
    result = evaluate_artifact_integrity_fact(
        context,
        evaluator,
        RootEqualityObservation(expected_root=_root("artifact"), observed_root=_root("artifact")),
    )
    object.__setattr__(
        context,
        "bindings",
        tuple(
            ContextBinding(
                binding.key,
                _root("changed-subject")
                if binding.key == "subject_root"
                else binding.value,
            )
            for binding in context.bindings
        ),
    )

    evaluation = evaluate_claim(manifest, context, policy, rule, (result,))

    assert evaluation.evaluator_verdict is EvaluationVerdict.INVALID
    assert evaluation.requirements == ()
    assert any(
        issue.code is ClaimIssueCode.CONTEXT_ID_MISMATCH
        for issue in evaluation.issues
    )


def test_current_totality_lane_without_evaluator_is_unsupported() -> None:
    manifest = _manifest()
    context = _context(manifest)
    policy = _policy(manifest)
    assessment = assess_atom(
        (),
        policy,
        context_id=context.context_id,
        atom=AtomicClaimKind.WITHIN_WORK_TOTALITY_VERIFIED,
    )
    assert assessment.verdict is EvaluationVerdict.UNSUPPORTED


def test_current_totality_lane_cannot_be_promoted_by_caller_result() -> None:
    manifest = _manifest()
    context = _context(manifest)
    evaluator = EvaluatorPolicyBinding(
        AtomicClaimKind.WITHIN_WORK_TOTALITY_VERIFIED,
        "caller-totality-evaluator:v1",
        _root("caller-totality-contract"),
    )
    policy = _policy(manifest, evaluator)
    caller_result = AtomicClaimResult(
        context_id=context.context_id,
        atom=evaluator.atom,
        evaluator_id=evaluator.evaluator_id,
        evaluator_contract_root=evaluator.evaluator_contract_root,
        verdict=EvaluationVerdict.ESTABLISHED,
    )
    assessment = assess_atom(
        (caller_result,),
        policy,
        context_id=context.context_id,
        atom=AtomicClaimKind.WITHIN_WORK_TOTALITY_VERIFIED,
    )
    assert assessment.verdict is EvaluationVerdict.UNSUPPORTED


def test_evaluation_identity_excludes_lifecycle_status() -> None:
    manifest = _manifest()
    context = _context(manifest)
    evaluator = EvaluatorPolicyBinding(
        AtomicClaimKind.ARTIFACT_INTEGRITY,
        "lawvm.integrity-evaluator:v1",
        _root("integrity-contract"),
    )
    policy = _policy(manifest, evaluator)
    result = evaluate_artifact_integrity_fact(
        context,
        evaluator,
        RootEqualityObservation(expected_root=_root("artifact"), observed_root=_root("artifact")),
    )
    row = manifest_rules(manifest)[0]
    from lawvm.core.public_claim_evaluation import PublicClaimEvaluation

    active = PublicClaimEvaluation(
        manifest_root=manifest.manifest_root(),
        claim_id=row.claim_id,
        claim_body_hash=row.claim_body_hash,
        context_id=context.context_id,
        policy_root=policy.policy_root,
        evaluator_verdict=result.verdict,
        requirements=(),
    )
    withdrawn = replace(active, lifecycle_status=PublicClaimLifecycleStatus.WITHDRAWN)
    assert active.evaluation_id == withdrawn.evaluation_id
    assert active.evaluator_verdict is EvaluationVerdict.ESTABLISHED
    assert withdrawn.lifecycle_status is PublicClaimLifecycleStatus.WITHDRAWN


def test_report_rows_are_typed_tuple_and_root_is_deterministic() -> None:
    manifest = _manifest()
    context = _context(manifest)
    policy = _policy(manifest)
    row_spec = manifest_rules(manifest)[0]
    from lawvm.core.public_claim_evaluation import PublicClaimEvaluation

    row = PublicClaimEvaluation(
        manifest_root=manifest.manifest_root(),
        claim_id=row_spec.claim_id,
        claim_body_hash=row_spec.claim_body_hash,
        context_id=context.context_id,
        policy_root=policy.policy_root,
        evaluator_verdict=EvaluationVerdict.NOT_COMPUTED,
        issues=(),
    )
    report_a = PublicClaimEvaluationReport(
        manifest_root=manifest.manifest_root(),
        context_id=context.context_id,
        policy_root=policy.policy_root,
        rows=(row,),
    )
    report_b = PublicClaimEvaluationReport(
        manifest_root=manifest.manifest_root(),
        context_id=context.context_id,
        policy_root=policy.policy_root,
        rows=tuple(reversed((row,))),
    )
    assert isinstance(report_a.rows, tuple)
    assert report_a.report_root == report_b.report_root
    assert report_a.authorizes_mutation is False

    withdrawn_row = replace(row, lifecycle_status=PublicClaimLifecycleStatus.WITHDRAWN)
    withdrawn_report = PublicClaimEvaluationReport(
        manifest_root=manifest.manifest_root(),
        context_id=context.context_id,
        policy_root=policy.policy_root,
        rows=(withdrawn_row,),
    )
    assert withdrawn_row.evaluation_id == row.evaluation_id
    assert withdrawn_report.report_root != report_a.report_root


def test_evaluation_report_conserves_each_declared_claim_across_lanes() -> None:
    manifest = ClaimSurfaceManifest(
        (
            *_manifest().claims,
            ClaimSpec(
                claim_id="lawvm.test.rejected.v1",
                public_sentence="A second claim is retained in the typed rejection lane.",
            ),
        )
    )
    context = _context(manifest)
    policy = _policy(manifest)
    row_spec = manifest_rules(manifest)[0]
    from lawvm.core.public_claim_evaluation import PublicClaimEvaluation

    row = PublicClaimEvaluation(
        manifest_root=manifest.manifest_root(),
        claim_id=row_spec.claim_id,
        claim_body_hash=row_spec.claim_body_hash,
        context_id=context.context_id,
        policy_root=policy.policy_root,
        evaluator_verdict=EvaluationVerdict.NOT_COMPUTED,
        reason_codes=("synthetic_not_computed",),
    )
    rejection = PublicClaimEvaluationRejection(
        claim_id=manifest.claims[1].claim_id,
        code=ClaimIssueCode.TRUSTED_RESULT_MISSING,
        detail="synthetic rejection",
        manifest_root=manifest.manifest_root(),
    )
    report = evaluation_report(manifest, context, policy, (row,), (rejection,))
    assert report.rows == (row,)
    assert report.rejections == (rejection,)


def test_evaluation_report_strictly_rejects_unaccounted_claim() -> None:
    manifest = _manifest()
    context = _context(manifest)
    policy = _policy(manifest)

    with pytest.raises(PublicClaimEvaluationError, match="report_claim_accounting_mismatch"):
        evaluation_report(manifest, context, policy, ())


def test_evaluation_report_strictly_rejects_unknown_or_overlapping_claim() -> None:
    manifest = _manifest()
    context = _context(manifest)
    policy = _policy(manifest)
    row_spec = manifest_rules(manifest)[0]
    from lawvm.core.public_claim_evaluation import PublicClaimEvaluation

    row = PublicClaimEvaluation(
        manifest_root=manifest.manifest_root(),
        claim_id=row_spec.claim_id,
        claim_body_hash=row_spec.claim_body_hash,
        context_id=context.context_id,
        policy_root=policy.policy_root,
        evaluator_verdict=EvaluationVerdict.NOT_COMPUTED,
        reason_codes=("synthetic_not_computed",),
    )
    rejection = PublicClaimEvaluationRejection(
        claim_id=row.claim_id,
        code=ClaimIssueCode.TRUSTED_RESULT_MISSING,
        detail="synthetic rejection",
        manifest_root=manifest.manifest_root(),
    )
    with pytest.raises(PublicClaimEvaluationError, match="report_claim_accounting_mismatch"):
        evaluation_report(manifest, context, policy, (row,), (rejection,))

    unknown = PublicClaimEvaluationRejection(
        claim_id="lawvm.test.unknown.v1",
        code=ClaimIssueCode.UNKNOWN_CLAIM,
        detail="synthetic unknown claim",
        manifest_root=manifest.manifest_root(),
    )
    with pytest.raises(PublicClaimEvaluationError, match="report_claim_accounting_mismatch"):
        evaluation_report(manifest, context, policy, (row,), (unknown,))


def test_evaluation_report_strictly_rejects_stale_claim_body() -> None:
    manifest = _manifest()
    context = _context(manifest)
    policy = _policy(manifest)
    row_spec = manifest_rules(manifest)[0]
    from lawvm.core.public_claim_evaluation import PublicClaimEvaluation

    row = PublicClaimEvaluation(
        manifest_root=manifest.manifest_root(),
        claim_id=row_spec.claim_id,
        claim_body_hash=_root("stale-claim-body"),
        context_id=context.context_id,
        policy_root=policy.policy_root,
        evaluator_verdict=EvaluationVerdict.NOT_COMPUTED,
        reason_codes=("synthetic_not_computed",),
    )
    with pytest.raises(PublicClaimEvaluationError, match="report_claim_accounting_mismatch"):
        evaluation_report(manifest, context, policy, (row,))


def test_manifest_crosswalk_rejects_claim_from_another_manifest() -> None:
    first = _manifest()
    second = ClaimSurfaceManifest(
        (
            ClaimSpec(
                claim_id="lawvm.test.other.v1",
                public_sentence="A different declaration has a different root.",
            ),
        )
    )
    with pytest.raises(PublicClaimEvaluationError, match="exact ClaimSpec"):
        from lawvm.core.public_claim_evaluation import rule_for_claim

        rule_for_claim(first, second.claims[0])


def test_af2_verifier_adapter_is_live_through_claim_evaluation_and_stays_blocked() -> None:
    """The real AF2 report crosses the typed public-evaluation waist."""

    manifest = _manifest()
    verifier_input = _authority_input()
    report = IndependentTransitionVerifier().check(verifier_input)
    context = ClaimContext(
        ContextKind.TRANSITION_PROPOSAL,
        (
            ContextBinding("subject_root", report.expected_subject_root),
            ContextBinding("transition_account_root", report.expected_account_root),
            ContextBinding("transition_trace_root", report.input_binding_root),
            ContextBinding("claim_surface_manifest_root", manifest.manifest_root()),
        ),
    )
    evaluator = EvaluatorPolicyBinding(
        AtomicClaimKind.INDEPENDENT_RECONSTRUCTION_VERIFIED,
        "lawvm.authority.independent-verifier.public-adapter:af2",
        _root("authority-public-adapter-contract"),
    )
    policy = _policy(manifest, evaluator)
    rule = PublicClaimRule(
        manifest_root=manifest.manifest_root(),
        claim_id=manifest.claims[0].claim_id,
        claim_body_hash=manifest.claims[0].claim_body_hash(),
        required_atoms=(AtomicClaimKind.INDEPENDENT_RECONSTRUCTION_VERIFIED,),
        required_context_bindings=(
            "subject_root",
            "transition_account_root",
            "transition_trace_root",
        ),
    )

    atomic = evaluate_authority_verification_fact(context, evaluator, report)
    evaluation = evaluate_claim(manifest, context, policy, rule, (atomic,))
    evaluation_report = PublicClaimEvaluationReport(
        manifest_root=manifest.manifest_root(),
        context_id=context.context_id,
        policy_root=policy.policy_root,
        rows=(evaluation,),
    )
    from lawvm.core.public_claim_surface import project_public_claim

    projection, projection_residuals = project_public_claim(
        manifest,
        evaluation_report,
        evaluation,
        context,
    )

    assert report.model_only is True
    assert atomic.verdict is EvaluationVerdict.BLOCKED
    assert "authority_af2_model_only" in atomic.reason_codes
    assert evaluation.evaluator_verdict is EvaluationVerdict.BLOCKED
    assert not projection_residuals
    assert projection is not None
    assert projection.result_state is EvaluationVerdict.BLOCKED
    assert atomic.authorizes_mutation is False
    assert evaluation.authorizes_mutation is False
    assert projection.authorizes_mutation is False
    assert projection.replay_authorized is False


def test_af2_verifier_adapter_rejects_stale_report_or_context_roots() -> None:
    manifest = _manifest()
    report = IndependentTransitionVerifier().check(_authority_input())
    evaluator = EvaluatorPolicyBinding(
        AtomicClaimKind.INDEPENDENT_RECONSTRUCTION_VERIFIED,
        "lawvm.authority.independent-verifier.public-adapter:af2",
        _root("authority-public-adapter-contract"),
    )
    context = ClaimContext(
        ContextKind.TRANSITION_PROPOSAL,
        (
            ContextBinding("subject_root", report.expected_subject_root),
            ContextBinding("transition_account_root", report.expected_account_root),
            ContextBinding("transition_trace_root", _root("wrong-trace")),
            ContextBinding("claim_surface_manifest_root", manifest.manifest_root()),
        ),
    )

    mismatched = evaluate_authority_verification_fact(context, evaluator, report)
    assert mismatched.verdict is EvaluationVerdict.INVALID
    assert mismatched.reason_codes == ("authority_context_transition_trace_root_mismatch",)

    missing_context = ClaimContext(
        ContextKind.TRANSITION_PROPOSAL,
        tuple(
            binding
            for binding in context.bindings
            if binding.key != "transition_trace_root"
        ),
    )
    missing = evaluate_authority_verification_fact(
        missing_context,
        evaluator,
        report,
    )
    assert missing.verdict is EvaluationVerdict.INVALID
    assert missing.reason_codes == ("authority_context_transition_trace_root_missing",)

    stale = replace(report)
    object.__setattr__(stale, "report_root", _root("tampered-authority-report"))
    intact_context = replace(
        context,
        bindings=tuple(
            ContextBinding(
                binding.key,
                report.input_binding_root if binding.key == "transition_trace_root" else binding.value,
            )
            for binding in context.bindings
        ),
    )
    stale_result = evaluate_authority_verification_fact(intact_context, evaluator, stale)
    assert stale_result.verdict is EvaluationVerdict.INVALID
    assert stale_result.reason_codes == ("authority_report_root_mutated",)


def test_af2_verifier_adapter_never_promotes_forged_verified_model_shape() -> None:
    manifest = _manifest()
    report = IndependentTransitionVerifier().check(_authority_input())
    forged_verified = replace(report, residuals=())
    assert forged_verified.status.value == "VERIFIED"
    context = ClaimContext(
        ContextKind.TRANSITION_PROPOSAL,
        (
            ContextBinding("subject_root", forged_verified.expected_subject_root),
            ContextBinding("transition_account_root", forged_verified.expected_account_root),
            ContextBinding("transition_trace_root", forged_verified.input_binding_root),
            ContextBinding("claim_surface_manifest_root", manifest.manifest_root()),
        ),
    )
    evaluator = EvaluatorPolicyBinding(
        AtomicClaimKind.INDEPENDENT_RECONSTRUCTION_VERIFIED,
        "lawvm.authority.independent-verifier.public-adapter:af2",
        _root("authority-public-adapter-contract"),
    )

    result = evaluate_authority_verification_fact(context, evaluator, forged_verified)

    assert result.verdict is EvaluationVerdict.BLOCKED
    assert "authority_af2_model_only" in result.reason_codes
    assert "authority_verification_status_verified" in result.reason_codes
    assert result.authorizes_mutation is False
