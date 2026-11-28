"""Guard-liveness tests for descriptor binding, rebuild, and lifecycle query seams."""

from dataclasses import replace

from lawvm.core.claim_surface_manifest import ClaimSpec, ClaimSurfaceManifest
from lawvm.core.public_claim_evaluation import (
    AtomicClaimKind,
    ClaimContext,
    ContextBinding,
    ContextKind,
    EvaluatorPolicyBinding,
    PublicClaimEvaluationReport,
    PublicClaimPolicy,
    PublicClaimRule,
    RootEqualityObservation,
    evaluate_artifact_integrity_fact,
    evaluate_claim,
    rebuild_public_claim_evaluation_report,
)
from lawvm.core.public_claim_lifecycle import (
    PublicClaimLifecycleLedger,
    PublicClaimLifecycleStatus,
    make_lifecycle_event,
    query_lifecycle_status,
    rebuild_lifecycle_ledger,
    register_lifecycle_event,
)
from lawvm.core.public_claim_surface import (
    PublicSchemaAuthority,
    PublicSchemaConsumerCrosswalk,
    PublicSchemaDescriptor,
    PublicSchemaPlane,
    PublicSchemaQualificationStatus,
    PublicSchemaRebuild,
    PublicSchemaRegistry,
    SurfaceResidualCode,
    bind_public_schema_context,
    project_public_claim,
    qualify_public_schema_projection,
    rebuild_public_claim_projection,
)
from lawvm.substrate.roots import leaf_hash

def _root(domain: str, value: str = "x") -> str:
    return leaf_hash(domain, value)


def _fixture():
    manifest = ClaimSurfaceManifest(
        (
            ClaimSpec(
                claim_id="lawvm.test.integration.v1",
                public_sentence="A bounded fact is evaluated under an exact schema context.",
            ),
        )
    )
    descriptor = PublicSchemaDescriptor(
        schema_id="lawvm.test.integration.projection",
        version="internal-v0",
        plane=PublicSchemaPlane.PROJECTION,
        authority=PublicSchemaAuthority.PROJECTION_ONLY,
        coverage=("claim_result", "context", "non_guarantees"),
        rebuild=PublicSchemaRebuild.REBUILDABLE,
        import_policy="read_only",
        consumers=("test",),
    )
    registry = PublicSchemaRegistry(descriptors=(descriptor,))
    context = ClaimContext(
        ContextKind.ARTIFACT,
        (
            ContextBinding("subject_root", _root("subject")),
            ContextBinding("claim_surface_manifest_root", manifest.manifest_root()),
            ContextBinding("public_schema_registry_root", registry.registry_root),
            ContextBinding("public_schema_descriptor_root", descriptor.descriptor_root),
        ),
    )
    evaluator = EvaluatorPolicyBinding(
        AtomicClaimKind.ARTIFACT_INTEGRITY,
        "lawvm.test.integration-evaluator:v1",
        _root("contract"),
    )
    policy = PublicClaimPolicy(
        policy_id="lawvm.test.integration-policy:v1",
        trusted_evaluators=(evaluator,),
        rule_set_root=_root("rules"),
        claim_surface_manifest_root=manifest.manifest_root(),
    )
    rule = PublicClaimRule(
        manifest_root=manifest.manifest_root(),
        claim_id=manifest.claims[0].claim_id,
        claim_body_hash=manifest.claims[0].claim_body_hash(),
        required_atoms=(AtomicClaimKind.ARTIFACT_INTEGRITY,),
        required_context_bindings=("public_schema_descriptor_root",),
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
    return manifest, descriptor, registry, context, evaluation, report


def test_descriptor_context_binding_is_live_in_projection_path() -> None:
    manifest, descriptor, registry, context, evaluation, report = _fixture()
    projection, residuals = project_public_claim(
        manifest,
        report,
        evaluation,
        context,
        schema_registry=registry,
        schema_id=descriptor.schema_id,
    )
    assert not residuals
    assert projection is not None
    assert projection.schema_binding is not None
    assert projection.schema_binding.context_id == context.context_id

    rebuilt, rebuild_residuals = rebuild_public_claim_projection(
        manifest,
        report,
        evaluation,
        context,
        projection,
        schema_registry=registry,
        schema_id=descriptor.schema_id,
    )
    assert rebuilt is not None
    assert not rebuild_residuals
    assert rebuilt.projection_root == projection.projection_root


def test_descriptor_context_mismatch_is_not_filled_from_registry() -> None:
    manifest, descriptor, registry, context, evaluation, report = _fixture()
    wrong_context = ClaimContext(
        context.kind,
        tuple(
            ContextBinding(
                item.key,
                _root("wrong-context") if item.key == "public_schema_descriptor_root" else item.value,
            )
            for item in context.bindings
        ),
    )
    binding, residuals = bind_public_schema_context(
        wrong_context,
        registry,
        descriptor.schema_id,
    )
    assert binding is None
    assert any(item.code is SurfaceResidualCode.SCHEMA_CONTEXT_MISMATCH for item in residuals)


def test_schema_context_binding_rejects_tampered_context_with_stale_commitment() -> None:
    _manifest, descriptor, registry, context, _evaluation, _report = _fixture()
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

    binding, residuals = bind_public_schema_context(
        tampered,
        registry,
        descriptor.schema_id,
    )

    assert binding is None
    assert any(
        item.code is SurfaceResidualCode.CONTEXT_ID_MISMATCH
        for item in residuals
    )


def test_real_projection_consumer_retains_schema_owner_frontier() -> None:
    manifest, descriptor, registry, context, evaluation, report = _fixture()
    projection, residuals = project_public_claim(
        manifest,
        report,
        evaluation,
        context,
        schema_registry=registry,
        schema_id=descriptor.schema_id,
    )
    assert not residuals
    assert projection is not None
    rebuilt, rebuild_residuals = rebuild_public_claim_projection(
        manifest,
        report,
        evaluation,
        context,
        projection,
        schema_registry=registry,
        schema_id=descriptor.schema_id,
    )
    assert rebuilt is not None
    assert not rebuild_residuals

    qualification = qualify_public_schema_projection(
        registry,
        projection,
        rebuilt_projection_root=rebuilt.projection_root,
    )

    assert qualification.status is PublicSchemaQualificationStatus.BLOCKED_OWNER_FRONTIER
    assert qualification.qualified() is False
    assert qualification.rebuilt_projection_root == projection.projection_root
    assert qualification.has_code(SurfaceResidualCode.SCHEMA_OWNER_RATIFICATION_MISSING)
    assert qualification.has_code(SurfaceResidualCode.SCHEMA_CONSUMER_CROSSWALK_MISSING)
    assert not qualification.has_code(SurfaceResidualCode.SCHEMA_REBUILD_EVIDENCE_MISSING)
    assert qualification.authorizes_mutation is False
    assert qualification.replay_authorized is False
    assert qualification.grants_execution_permit is False
    assert qualification.schema_freeze() is False


def test_crosswalk_is_checked_but_does_not_ratify_schema() -> None:
    manifest, descriptor, registry, context, evaluation, report = _fixture()
    projection, residuals = project_public_claim(
        manifest,
        report,
        evaluation,
        context,
        schema_registry=registry,
        schema_id=descriptor.schema_id,
    )
    assert not residuals
    assert projection is not None
    crosswalk = PublicSchemaConsumerCrosswalk(
        consumer_id="lawvm.core.public_claim_surface.project_public_claim",
        descriptor_schema_id=descriptor.schema_id,
        descriptor_version=descriptor.version,
        descriptor_root=descriptor.descriptor_root,
        registry_root=registry.registry_root,
        rule_id="lawvm.public_schema.consumer_crosswalk.v0",
    )

    qualification = qualify_public_schema_projection(
        registry,
        projection,
        crosswalk=crosswalk,
        rebuilt_projection_root=projection.projection_root,
    )

    assert qualification.status is PublicSchemaQualificationStatus.BLOCKED_OWNER_FRONTIER
    assert qualification.crosswalk_root == crosswalk.crosswalk_root
    assert qualification.has_code(SurfaceResidualCode.SCHEMA_OWNER_RATIFICATION_MISSING)
    assert not qualification.has_code(SurfaceResidualCode.SCHEMA_CONSUMER_CROSSWALK_MISSING)
    assert qualification.schema_freeze() is False


def test_crosswalk_descriptor_root_is_bound_to_registered_projection_schema() -> None:
    manifest, descriptor, registry, context, evaluation, report = _fixture()
    projection, residuals = project_public_claim(
        manifest,
        report,
        evaluation,
        context,
        schema_registry=registry,
        schema_id=descriptor.schema_id,
    )
    assert not residuals
    assert projection is not None
    crosswalk = PublicSchemaConsumerCrosswalk(
        consumer_id="lawvm.core.public_claim_surface.project_public_claim",
        descriptor_schema_id=descriptor.schema_id,
        descriptor_version=descriptor.version,
        descriptor_root=_root("wrong-descriptor"),
        registry_root=registry.registry_root,
        rule_id="lawvm.public_schema.consumer_crosswalk.v0",
    )

    qualification = qualify_public_schema_projection(
        registry,
        projection,
        crosswalk=crosswalk,
        rebuilt_projection_root=projection.projection_root,
    )

    assert qualification.has_code(SurfaceResidualCode.SCHEMA_CONSUMER_CROSSWALK_MISMATCH)
    assert qualification.qualified() is False
    assert qualification.schema_freeze() is False


def test_schema_audit_retains_missing_rebuild_evidence() -> None:
    manifest, descriptor, registry, context, evaluation, report = _fixture()
    projection, residuals = project_public_claim(
        manifest,
        report,
        evaluation,
        context,
        schema_registry=registry,
        schema_id=descriptor.schema_id,
    )
    assert not residuals
    assert projection is not None

    qualification = qualify_public_schema_projection(registry, projection)

    assert qualification.status is PublicSchemaQualificationStatus.BLOCKED_OWNER_FRONTIER
    assert qualification.has_code(SurfaceResidualCode.SCHEMA_REBUILD_EVIDENCE_MISSING)
    assert qualification.has_code(SurfaceResidualCode.SCHEMA_CONSUMER_CROSSWALK_MISSING)


def test_schema_audit_rederives_descriptor_and_registry_roots() -> None:
    manifest, descriptor, registry, context, evaluation, report = _fixture()
    projection, residuals = project_public_claim(
        manifest,
        report,
        evaluation,
        context,
        schema_registry=registry,
        schema_id=descriptor.schema_id,
    )
    assert not residuals
    assert projection is not None
    rebuilt, rebuild_residuals = rebuild_public_claim_projection(
        manifest,
        report,
        evaluation,
        context,
        projection,
        schema_registry=registry,
        schema_id=descriptor.schema_id,
    )
    assert rebuilt is not None
    assert not rebuild_residuals

    # Simulate a persisted descriptor body changed behind its old commitment.
    # The production qualification path must retain both stale descriptor and
    # stale registry commitments as typed blockers; it must not treat the
    # registry lookup as proof merely because the schema id still matches.
    object.__setattr__(descriptor, "coverage", ("tampered_claim_result",))
    qualification = qualify_public_schema_projection(
        registry,
        projection,
        rebuilt_projection_root=rebuilt.projection_root,
    )

    assert qualification.status is PublicSchemaQualificationStatus.BLOCKED_OWNER_FRONTIER
    assert qualification.qualified() is False
    assert qualification.has_code(SurfaceResidualCode.SCHEMA_DESCRIPTOR_ROOT_MISMATCH)
    assert qualification.has_code(SurfaceResidualCode.SCHEMA_REGISTRY_ROOT_MISMATCH)
    assert qualification.authorizes_mutation is False
    assert qualification.replay_authorized is False
    assert qualification.schema_freeze() is False


def test_report_rebuild_detects_mutated_committed_root() -> None:
    _manifest, _descriptor, _registry, _context, _evaluation, report = _fixture()
    tampered = replace(report)
    object.__setattr__(tampered, "report_root", _root("tampered-report"))
    rebuilt = rebuild_public_claim_evaluation_report(tampered)
    assert not rebuilt.valid()
    assert any(item.code.value == "report_root_mismatch" for item in rebuilt.issues)


def test_lifecycle_bounded_query_reports_applied_head_and_unknown_subject() -> None:
    _manifest, _descriptor, _registry, _context, evaluation, _report = _fixture()
    registered = register_lifecycle_event(evaluation)
    withdrawn = make_lifecycle_event(
        evaluation,
        PublicClaimLifecycleStatus.WITHDRAWN,
        prior_events=(registered,),
        evaluations=(evaluation,),
        reason_code="withdrawn",
    )
    query = query_lifecycle_status(
        (evaluation,),
        (registered, withdrawn),
        evaluation_id=evaluation.evaluation_id,
        at_sequence=0,
    )
    assert query.status is not None
    assert query.status.status is PublicClaimLifecycleStatus.ACTIVE
    assert query.projection.head_sequence == 0
    assert query.valid()

    unknown = query_lifecycle_status(
        (evaluation,),
        (registered,),
        evaluation_id=_root("unknown-evaluation"),
    )
    assert unknown.status is None
    assert not unknown.valid()


def test_lifecycle_rebuild_detects_persisted_root_mutation() -> None:
    _manifest, _descriptor, _registry, _context, evaluation, _report = _fixture()
    event = register_lifecycle_event(evaluation)
    ledger = PublicClaimLifecycleLedger(evaluations=(evaluation,), events=(event,))
    tampered = replace(ledger)
    object.__setattr__(tampered, "ledger_root", _root("tampered-ledger"))
    rebuilt = rebuild_lifecycle_ledger(tampered)
    assert not rebuilt.valid()
    assert any(item.code.value == "ledger_root_mismatch" for item in rebuilt.residuals)
