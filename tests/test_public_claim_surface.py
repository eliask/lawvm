"""Tests for the registered public-claim projection/evidence seam."""

from dataclasses import replace
from typing import cast

import pytest

from lawvm.core.claim_surface_manifest import ClaimSpec, ClaimSurfaceManifest
from lawvm.core.public_claim_evaluation import (
    AtomicClaimKind,
    ClaimContext,
    ContextBinding,
    ContextKind,
    EvaluationVerdict,
    EvaluatorPolicyBinding,
    ClaimIssueCode,
    PublicClaimEvaluation,
    PublicClaimEvaluationReport,
    PublicClaimEvaluationRejection,
    PublicClaimPolicy,
    PublicClaimRule,
    RootEqualityObservation,
    evaluate_artifact_integrity_fact,
    evaluate_claim,
)
from lawvm.core.public_claim_surface import (
    PublicClaimContextProjection,
    PublicClaimImplication,
    PublicClaimImplicationRegistry,
    PublicClaimSurfaceError,
    PublicSchemaAuthority,
    PublicSchemaDescriptor,
    PublicSchemaPlane,
    PublicSchemaRebuild,
    PublicSchemaRegistry,
    SurfaceResidualCode,
    bind_public_claim_evaluation,
    check_implication_results,
    derive_dependency_observation,
    project_public_claim,
    project_public_claim_report,
    validate_implication_graph,
)
from lawvm.substrate.roots import leaf_hash

def _root(domain: str, value: str = "x") -> str:
    return leaf_hash(domain, value)


def _fixture() -> tuple[
    ClaimSurfaceManifest,
    ClaimContext,
    PublicClaimPolicy,
    PublicClaimEvaluation,
    PublicClaimEvaluationReport,
]:
    manifest = ClaimSurfaceManifest(
        (
            ClaimSpec(
                claim_id="lawvm.test.public.surface.v1",
                public_sentence="A bounded fact is evaluated for one exact context.",
                allowed_non_guarantees=(),
            ),
            ClaimSpec(
                claim_id="lawvm.test.public.narrow.v1",
                public_sentence="A narrower bounded fact is evaluated for one exact context.",
            ),
        )
    )
    context = ClaimContext(
        ContextKind.ARTIFACT,
        (
            ContextBinding("subject_root", _root("subject")),
            ContextBinding("claim_surface_manifest_root", manifest.manifest_root()),
        ),
    )
    evaluator = EvaluatorPolicyBinding(
        AtomicClaimKind.ARTIFACT_INTEGRITY,
        "lawvm.test.integrity:v1",
        _root("integrity-contract"),
    )
    policy = PublicClaimPolicy(
        policy_id="lawvm.test.policy:v1",
        trusted_evaluators=(evaluator,),
        rule_set_root=_root("rules"),
        claim_surface_manifest_root=manifest.manifest_root(),
    )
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
    evaluation = evaluate_claim(manifest, context, policy, rule, (result,))
    report = PublicClaimEvaluationReport(
        manifest_root=manifest.manifest_root(),
        context_id=context.context_id,
        policy_root=policy.policy_root,
        rows=(evaluation,),
    )
    return manifest, context, policy, evaluation, report


def test_schema_registry_binds_plane_and_non_authority() -> None:
    descriptor = PublicSchemaDescriptor(
        schema_id="lawvm.test.public.projection",
        version="v1",
        plane=PublicSchemaPlane.PROJECTION,
        authority=PublicSchemaAuthority.PROJECTION_ONLY,
        coverage=("claim_result", "context", "non_guarantees"),
        rebuild=PublicSchemaRebuild.REBUILDABLE,
        import_policy="read_only",
        consumers=("test-viewer",),
    )
    registry = PublicSchemaRegistry(descriptors=(descriptor,))
    assert registry.descriptor_for(descriptor.schema_id) is descriptor
    assert registry.authorizes_mutation is False
    assert registry.registry_root.startswith("sha256:")


def test_projection_rebuilds_from_exact_declaration_and_report() -> None:
    manifest, context, _policy, evaluation, report = _fixture()
    projection, residuals = project_public_claim(manifest, report, evaluation, context)
    assert not residuals
    assert projection is not None
    assert projection.result_state is EvaluationVerdict.ESTABLISHED
    assert projection.public_sentence == manifest.claims[0].public_sentence
    assert projection.authorizes_mutation is False

    batch = project_public_claim_report(manifest, report, context)
    assert len(batch.rows) == 1
    assert any(item.code is SurfaceResidualCode.MISSING_PROJECTION_ROW for item in batch.residuals)


def test_projection_rejects_tampered_context_with_stale_commitment() -> None:
    manifest, context, _policy, evaluation, report = _fixture()
    tampered = replace(context)
    object.__setattr__(
        tampered,
        "bindings",
        tuple(
            ContextBinding(
                binding.key,
                _root("tampered-context")
                if binding.key == "subject_root"
                else binding.value,
            )
            for binding in context.bindings
        ),
    )

    projection, residuals = project_public_claim(
        manifest,
        report,
        evaluation,
        tampered,
    )

    assert projection is None
    assert any(
        item.code is SurfaceResidualCode.CONTEXT_ID_MISMATCH
        for item in residuals
    )


def test_projection_report_retains_typed_rejection_lane_as_residual() -> None:
    manifest, context, policy, evaluation, _report = _fixture()
    rejection = PublicClaimEvaluationRejection(
        claim_id=manifest.claims[1].claim_id,
        code=ClaimIssueCode.TRUSTED_RESULT_MISSING,
        detail="the second declaration has no owned evaluator result",
        manifest_root=manifest.manifest_root(),
    )
    report = PublicClaimEvaluationReport(
        manifest_root=manifest.manifest_root(),
        context_id=context.context_id,
        policy_root=policy.policy_root,
        rows=(evaluation,),
        rejections=(rejection,),
    )

    batch = project_public_claim_report(manifest, report, context)

    assert len(batch.rows) == 1
    retained = [
        item
        for item in batch.residuals
        if item.code is SurfaceResidualCode.CLAIM_REJECTED
    ]
    assert len(retained) == 1
    assert retained[0].subject == rejection.claim_id
    assert retained[0].references == (rejection.rejection_id,)
    assert not any(
        item.code is SurfaceResidualCode.MISSING_PROJECTION_ROW
        and item.subject == rejection.claim_id
        for item in batch.residuals
    )
    assert batch.authorizes_mutation is False
    assert batch.replay_authorized is False


def test_implication_graph_is_acyclic_and_positive_edges_are_checked() -> None:
    manifest, _context, _policy, evaluation, _report = _fixture()
    edge = PublicClaimImplication(
        antecedent_claim_id=manifest.claims[0].claim_id,
        consequent_claim_id=manifest.claims[1].claim_id,
        context_projection_root=_root("context-projection"),
        rule_id="lawvm.test.implication:v1",
    )
    assert not validate_implication_graph(manifest, (edge,))
    residuals = check_implication_results(manifest, (edge,), (evaluation,))
    assert any(
        item.code is SurfaceResidualCode.IMPLICATION_RULE_REGISTRY_MISSING
        for item in residuals
    )


def test_implication_positive_result_requires_exact_context_projection_witness() -> None:
    manifest, context, policy, evaluation, _report = _fixture()
    edge = PublicClaimImplication(
        antecedent_claim_id=manifest.claims[0].claim_id,
        consequent_claim_id=manifest.claims[1].claim_id,
        context_projection_root=_root("context-projection", "exact"),
        rule_id="lawvm.test.implication:context-bound",
    )
    consequent = replace(
        evaluation,
        claim_id=manifest.claims[1].claim_id,
        claim_body_hash=manifest.claims[1].claim_body_hash(),
    )
    projection = PublicClaimContextProjection(
        antecedent_context_id=context.context_id,
        consequent_context_id=context.context_id,
        rule_id=edge.rule_id,
    )
    matching_edge = replace(edge, context_projection_root=projection.projection_root)
    registry = PublicClaimImplicationRegistry(manifest_root=manifest.manifest_root(), rules=(matching_edge,))

    residuals = check_implication_results(
        manifest,
        (matching_edge,),
        (evaluation, consequent),
        (projection,),
        registry,
    )
    assert not residuals
    assert projection.authorizes_mutation is False
    assert projection.replay_authorized is False


def test_implication_context_projection_mismatch_cannot_select_same_context_fallback() -> None:
    manifest, context, policy, evaluation, _report = _fixture()
    edge = PublicClaimImplication(
        antecedent_claim_id=manifest.claims[0].claim_id,
        consequent_claim_id=manifest.claims[1].claim_id,
        context_projection_root=_root("context-projection", "mismatch"),
        rule_id="lawvm.test.implication:context-mismatch",
    )
    consequent = replace(
        evaluation,
        claim_id=manifest.claims[1].claim_id,
        claim_body_hash=manifest.claims[1].claim_body_hash(),
    )
    wrong_context = ClaimContext(
        context.kind,
        tuple(
            ContextBinding(
                item.key,
                _root("different-subject") if item.key == "subject_root" else item.value,
            )
            for item in context.bindings
        ),
    )
    projection = PublicClaimContextProjection(
        antecedent_context_id=wrong_context.context_id,
        consequent_context_id=context.context_id,
        rule_id=edge.rule_id,
    )
    mismatched_edge = replace(edge, context_projection_root=projection.projection_root)
    registry = PublicClaimImplicationRegistry(manifest_root=manifest.manifest_root(), rules=(mismatched_edge,))

    residuals = check_implication_results(
        manifest,
        (mismatched_edge,),
        (evaluation, consequent),
        (projection,),
        registry,
    )
    assert any(item.code is SurfaceResidualCode.CONTEXT_PROJECTION_MISMATCH for item in residuals)
    assert any(item.code is SurfaceResidualCode.IMPLICATION_UNPROVED for item in residuals) is False
    assert policy.policy_root == evaluation.policy_root


def test_implication_context_projection_rejects_untyped_carrier_at_production_waist() -> None:
    manifest, _context, _policy, evaluation, _report = _fixture()
    edge = PublicClaimImplication(
        antecedent_claim_id=manifest.claims[0].claim_id,
        consequent_claim_id=manifest.claims[1].claim_id,
        context_projection_root=_root("context-projection", "typed-waist"),
        rule_id="lawvm.test.implication:typed-waist",
    )

    with pytest.raises(PublicClaimSurfaceError, match="context_projections"):
        check_implication_results(
            manifest,
            (edge,),
            (evaluation,),
            cast(tuple[PublicClaimContextProjection, ...], (object(),)),
        )


def test_implication_checker_rederives_tampered_projection_root_before_matching() -> None:
    manifest, context, _policy, evaluation, _report = _fixture()
    edge = PublicClaimImplication(
        antecedent_claim_id=manifest.claims[0].claim_id,
        consequent_claim_id=manifest.claims[1].claim_id,
        context_projection_root=_root("context-projection", "tamper"),
        rule_id="lawvm.test.implication:projection-root",
    )
    consequent = replace(
        evaluation,
        claim_id=manifest.claims[1].claim_id,
        claim_body_hash=manifest.claims[1].claim_body_hash(),
    )
    projection = PublicClaimContextProjection(
        antecedent_context_id=context.context_id,
        consequent_context_id=context.context_id,
        rule_id=edge.rule_id,
    )
    edge = replace(edge, context_projection_root=projection.projection_root)
    registry = PublicClaimImplicationRegistry(manifest_root=manifest.manifest_root(), rules=(edge,))
    object.__setattr__(projection, "projection_root", _root("tampered-projection-root"))

    residuals = check_implication_results(
        manifest,
        (edge,),
        (evaluation, consequent),
        (projection,),
        registry,
    )
    codes = {item.code for item in residuals}
    assert SurfaceResidualCode.CONTEXT_PROJECTION_ROOT_MISMATCH in codes
    assert SurfaceResidualCode.CONTEXT_PROJECTION_MISSING in codes


def test_implication_checker_rejects_arbitrary_rule_id_outside_validated_registry() -> None:
    manifest, context, _policy, evaluation, _report = _fixture()
    registered_edge = PublicClaimImplication(
        antecedent_claim_id=manifest.claims[0].claim_id,
        consequent_claim_id=manifest.claims[1].claim_id,
        context_projection_root=_root("context-projection", "registered"),
        rule_id="lawvm.test.implication:registered",
    )
    arbitrary_edge = PublicClaimImplication(
        antecedent_claim_id=manifest.claims[0].claim_id,
        consequent_claim_id=manifest.claims[1].claim_id,
        context_projection_root=_root("context-projection", "arbitrary"),
        rule_id="lawvm.test.implication:arbitrary-unregistered",
    )
    consequent = replace(
        evaluation,
        claim_id=manifest.claims[1].claim_id,
        claim_body_hash=manifest.claims[1].claim_body_hash(),
    )
    projection = PublicClaimContextProjection(
        antecedent_context_id=context.context_id,
        consequent_context_id=context.context_id,
        rule_id=arbitrary_edge.rule_id,
    )
    arbitrary_edge = replace(arbitrary_edge, context_projection_root=projection.projection_root)
    registry = PublicClaimImplicationRegistry(manifest_root=manifest.manifest_root(), rules=(registered_edge,))

    residuals = check_implication_results(
        manifest,
        (arbitrary_edge,),
        (evaluation, consequent),
        (projection,),
        registry,
    )
    assert any(
        item.code is SurfaceResidualCode.IMPLICATION_RULE_UNREGISTERED
        for item in residuals
    )
    assert not any(item.code is SurfaceResidualCode.IMPLICATION_UNPROVED for item in residuals)


def test_implication_graph_rejects_supplied_edge_not_matching_rule_registry() -> None:
    manifest, _context, _policy, _evaluation, _report = _fixture()
    registered_edge = PublicClaimImplication(
        antecedent_claim_id=manifest.claims[0].claim_id,
        consequent_claim_id=manifest.claims[1].claim_id,
        context_projection_root=_root("context-projection", "registered-graph"),
        rule_id="lawvm.test.implication:graph-registered",
    )
    supplied_edge = replace(
        registered_edge,
        context_projection_root=_root("context-projection", "different-body"),
    )
    registry = PublicClaimImplicationRegistry(manifest_root=manifest.manifest_root(), rules=(registered_edge,))

    residuals = validate_implication_graph(
        manifest,
        (supplied_edge,),
        registry,
    )
    assert any(
        item.code is SurfaceResidualCode.IMPLICATION_RULE_REGISTRY_MISMATCH
        for item in residuals
    )


def test_implication_checker_rejects_lookalike_manifest_edge_and_evaluation() -> None:
    manifest, _context, _policy, evaluation, _report = _fixture()
    edge = PublicClaimImplication(
        antecedent_claim_id=manifest.claims[0].claim_id,
        consequent_claim_id=manifest.claims[1].claim_id,
        context_projection_root=_root("context-projection", "typed-carrier"),
        rule_id="lawvm.test.implication:typed-carrier",
    )

    class LookalikeManifest(ClaimSurfaceManifest):
        pass

    class LookalikeImplication(PublicClaimImplication):
        pass

    class LookalikeEvaluation(PublicClaimEvaluation):
        pass

    lookalike_manifest = LookalikeManifest(manifest.claims)
    lookalike_edge = LookalikeImplication(
        antecedent_claim_id=edge.antecedent_claim_id,
        consequent_claim_id=edge.consequent_claim_id,
        context_projection_root=edge.context_projection_root,
        rule_id=edge.rule_id,
    )
    lookalike_evaluation = LookalikeEvaluation(
        manifest_root=evaluation.manifest_root,
        claim_id=evaluation.claim_id,
        claim_body_hash=evaluation.claim_body_hash,
        context_id=evaluation.context_id,
        policy_root=evaluation.policy_root,
        evaluator_verdict=evaluation.evaluator_verdict,
        lifecycle_status=evaluation.lifecycle_status,
        requirements=evaluation.requirements,
        disclosures=evaluation.disclosures,
        reason_codes=evaluation.reason_codes,
        qualifiers=evaluation.qualifiers,
        issues=evaluation.issues,
        non_guarantees=evaluation.non_guarantees,
    )

    with pytest.raises(PublicClaimSurfaceError, match="exactly ClaimSurfaceManifest"):
        validate_implication_graph(cast(ClaimSurfaceManifest, lookalike_manifest), (edge,))
    with pytest.raises(PublicClaimSurfaceError, match="exact PublicClaimImplication"):
        validate_implication_graph(manifest, cast(tuple[PublicClaimImplication, ...], (lookalike_edge,)))
    with pytest.raises(PublicClaimSurfaceError, match="exact PublicClaimEvaluation"):
        check_implication_results(
            manifest,
            (edge,),
            cast(tuple[PublicClaimEvaluation, ...], (lookalike_evaluation,)),
        )


def test_implication_results_retain_duplicate_and_contradictory_subjects() -> None:
    manifest, _context, _policy, evaluation, _report = _fixture()
    edge = PublicClaimImplication(
        antecedent_claim_id=manifest.claims[0].claim_id,
        consequent_claim_id=manifest.claims[1].claim_id,
        context_projection_root=_root("context-projection"),
        rule_id="lawvm.test.implication:duplicate-guard",
    )

    duplicate = check_implication_results(
        manifest,
        (edge,),
        (evaluation, replace(evaluation)),
    )
    assert any(
        item.code is SurfaceResidualCode.DUPLICATE_IMPLICATION_RESULT
        and set(item.references) == {evaluation.evaluation_id, "count:2"}
        for item in duplicate
    )

    contradictory_evaluation = replace(
        evaluation,
        evaluator_verdict=EvaluationVerdict.REFUTED,
    )
    contradictory = check_implication_results(
        manifest,
        (edge,),
        (evaluation, contradictory_evaluation),
    )
    assert any(
        item.code is SurfaceResidualCode.CONTRADICTORY_IMPLICATION_RESULT
        and set(item.references)
        == {evaluation.evaluation_id, contradictory_evaluation.evaluation_id, "count:2"}
        for item in contradictory
    )


def test_dependency_observation_distinguishes_stable_stale_and_missing() -> None:
    expected = _root("dependency", "expected")
    stable = derive_dependency_observation(_root("evaluation"), "source", expected, expected)
    stale = derive_dependency_observation(_root("evaluation"), "source", expected, _root("other"))
    missing = derive_dependency_observation(_root("evaluation"), "source", expected, None)
    assert (stable.status, stale.status, missing.status) == ("stable", "stale", "missing")


def test_binding_rejects_row_from_a_different_report() -> None:
    manifest, context, policy, evaluation, report = _fixture()
    other = PublicClaimEvaluationReport(
        manifest_root=manifest.manifest_root(),
        context_id=context.context_id,
        policy_root=policy.policy_root,
        rows=(),
    )
    binding, residuals = bind_public_claim_evaluation(manifest, other, evaluation)
    assert binding is None
    assert any(item.code is SurfaceResidualCode.MISSING_PROJECTION_ROW for item in residuals)
    assert report.report_root != other.report_root


def test_binding_rejects_semantically_tampered_row_with_stale_id() -> None:
    manifest, context, policy, evaluation, report = _fixture()
    tampered = replace(evaluation)
    object.__setattr__(tampered, "evaluator_verdict", EvaluationVerdict.REFUTED)
    tampered_report = replace(report)
    object.__setattr__(tampered_report, "rows", (tampered,))

    binding, residuals = bind_public_claim_evaluation(
        manifest,
        tampered_report,
        evaluation,
    )

    assert binding is None
    assert any(
        item.code is SurfaceResidualCode.REPORT_EVALUATION_BODY_MISMATCH
        for item in residuals
    )
    assert context.context_id == report.context_id
    assert policy.policy_root == report.policy_root
