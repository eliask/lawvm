"""Per-boundary public-schema owner ratification falsifiers."""

from dataclasses import replace

import pytest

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
    build_public_claim_projection_ratification,
    project_public_claim,
    qualify_public_schema_projection,
    rebuild_public_claim_projection,
)
from lawvm.core.public_schema_ratification import (
    PUBLIC_CLAIM_PROJECTION_SCHEMA_OWNER_ID,
    PublicSchemaMigrationDisposition,
    PublicSchemaMigrationEvidence,
    PublicSchemaVersionPolicyKind,
)
from lawvm.substrate.roots import leaf_hash


def _root(domain: str, value: str = "x") -> str:
    return leaf_hash(domain, value)


_PROJECTION_CONSUMER = PUBLIC_CLAIM_PROJECTION_SCHEMA_OWNER_ID


def _fixture():
    manifest = ClaimSurfaceManifest(
        (
            ClaimSpec(
                claim_id="lawvm.test.schema_ratification.v1",
                public_sentence="A bounded fact is evaluated under an exact schema context.",
            ),
        )
    )
    descriptor = PublicSchemaDescriptor(
        schema_id="lawvm.test.schema_ratification.projection",
        version="internal-v0",
        plane=PublicSchemaPlane.PROJECTION,
        authority=PublicSchemaAuthority.PROJECTION_ONLY,
        coverage=("claim_result", "context", "non_guarantees"),
        rebuild=PublicSchemaRebuild.REBUILDABLE,
        import_policy="read_only",
        consumers=(_PROJECTION_CONSUMER,),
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
        "lawvm.test.schema-ratification-evaluator:v1",
        _root("contract"),
    )
    policy = PublicClaimPolicy(
        policy_id="lawvm.test.schema-ratification-policy:v1",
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


def _projection_and_rebuild():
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
    crosswalk = PublicSchemaConsumerCrosswalk(
        consumer_id=_PROJECTION_CONSUMER,
        descriptor_schema_id=descriptor.schema_id,
        descriptor_version=descriptor.version,
        descriptor_root=descriptor.descriptor_root,
        registry_root=registry.registry_root,
        rule_id="lawvm.public_schema.consumer_crosswalk.v0",
    )
    return descriptor, registry, projection, rebuilt, crosswalk


def test_omit_owner_ratification_keeps_blocked_frontier() -> None:
    _descriptor, registry, projection, rebuilt, crosswalk = _projection_and_rebuild()

    qualification = qualify_public_schema_projection(
        registry,
        projection,
        crosswalk=crosswalk,
        rebuilt_projection_root=rebuilt.projection_root,
    )

    assert qualification.status is PublicSchemaQualificationStatus.BLOCKED_OWNER_FRONTIER
    assert qualification.qualified() is False
    assert qualification.schema_freeze() is False
    assert qualification.has_code(SurfaceResidualCode.SCHEMA_OWNER_RATIFICATION_MISSING)
    assert qualification.authorizes_mutation is False
    assert qualification.replay_authorized is False


def test_landed_projection_owner_ratifies_boundary() -> None:
    descriptor, registry, projection, rebuilt, crosswalk = _projection_and_rebuild()
    ratification = build_public_claim_projection_ratification(descriptor, registry)

    qualification = qualify_public_schema_projection(
        registry,
        projection,
        crosswalk=crosswalk,
        rebuilt_projection_root=rebuilt.projection_root,
        ratification=ratification,
    )

    # Caller-built ratification is candidate-consistent only — not a freeze.
    assert qualification.status is PublicSchemaQualificationStatus.CANDIDATE_CONSISTENT
    assert qualification.qualified() is False
    assert qualification.schema_freeze() is False
    assert qualification.ratification_root == ratification.ratification_root
    assert qualification.residuals == ()
    assert qualification.authorizes_mutation is False
    assert qualification.replay_authorized is False
    assert qualification.grants_execution_permit is False
    assert ratification.owner_id == PUBLIC_CLAIM_PROJECTION_SCHEMA_OWNER_ID
    assert ratification.version_policy is PublicSchemaVersionPolicyKind.EXACT
    assert (
        ratification.migration.disposition
        is PublicSchemaMigrationDisposition.NO_PREDECESSOR
    )

    from lawvm.core.public_claim_surface import admit_owner_public_schema_qualification
    from lawvm.substrate.roots import leaf_hash

    admitted = admit_owner_public_schema_qualification(
        qualification,
        owner_admission_root=leaf_hash(
            "public_schema.owner_admission",
            {"act": "owner", "schema": descriptor.schema_id},
        ),
        independent_consumer_census=descriptor.consumers,
        expected_consumer_census=descriptor.consumers,
    )
    assert admitted.status is PublicSchemaQualificationStatus.OWNER_RATIFIED
    assert admitted.qualified() is True
    assert admitted.schema_freeze() is True
    assert admitted.ratification_root != ratification.ratification_root


def test_self_minted_ratification_root_cannot_double_as_owner_admission() -> None:
    descriptor, registry, projection, rebuilt, crosswalk = _projection_and_rebuild()
    ratification = build_public_claim_projection_ratification(descriptor, registry)
    qualification = qualify_public_schema_projection(
        registry,
        projection,
        crosswalk=crosswalk,
        rebuilt_projection_root=rebuilt.projection_root,
        ratification=ratification,
    )
    from lawvm.core.public_claim_surface import (
        PublicClaimSurfaceError,
        admit_owner_public_schema_qualification,
    )

    with pytest.raises(PublicClaimSurfaceError, match="distinct from candidate"):
        admit_owner_public_schema_qualification(
            qualification,
            owner_admission_root=qualification.ratification_root or "",
            independent_consumer_census=descriptor.consumers,
            expected_consumer_census=descriptor.consumers,
        )


def test_wrong_consumer_census_blocks_ratification() -> None:
    """Strongest falsifier: omit the real consumer from the ratified census."""

    descriptor, registry, projection, rebuilt, crosswalk = _projection_and_rebuild()
    ratification = build_public_claim_projection_ratification(descriptor, registry)
    tampered = replace(ratification, consumer_census=("other.consumer",))

    qualification = qualify_public_schema_projection(
        registry,
        projection,
        crosswalk=crosswalk,
        rebuilt_projection_root=rebuilt.projection_root,
        ratification=tampered,
    )

    assert qualification.status is PublicSchemaQualificationStatus.BLOCKED_OWNER_FRONTIER
    assert qualification.qualified() is False
    assert qualification.schema_freeze() is False
    assert qualification.has_code(SurfaceResidualCode.SCHEMA_CONSUMER_CENSUS_MISMATCH)


def test_version_policy_rejects_descriptor_drift() -> None:
    descriptor, registry, projection, rebuilt, crosswalk = _projection_and_rebuild()
    ratification = build_public_claim_projection_ratification(descriptor, registry)
    tampered = replace(ratification, version="internal-v1")

    qualification = qualify_public_schema_projection(
        registry,
        projection,
        crosswalk=crosswalk,
        rebuilt_projection_root=rebuilt.projection_root,
        ratification=tampered,
    )

    assert qualification.status is PublicSchemaQualificationStatus.BLOCKED_OWNER_FRONTIER
    assert qualification.has_code(SurfaceResidualCode.SCHEMA_VERSION_POLICY_VIOLATION)


def test_missing_rebuild_proof_blocks_even_with_owner() -> None:
    descriptor, registry, projection, _rebuilt, crosswalk = _projection_and_rebuild()
    ratification = build_public_claim_projection_ratification(descriptor, registry)

    qualification = qualify_public_schema_projection(
        registry,
        projection,
        crosswalk=crosswalk,
        ratification=ratification,
    )

    assert qualification.status is PublicSchemaQualificationStatus.BLOCKED_OWNER_FRONTIER
    assert qualification.has_code(SurfaceResidualCode.SCHEMA_REBUILD_EVIDENCE_MISSING)


def test_crosswalk_without_owner_still_does_not_ratify() -> None:
    _descriptor, registry, projection, rebuilt, crosswalk = _projection_and_rebuild()

    qualification = qualify_public_schema_projection(
        registry,
        projection,
        crosswalk=crosswalk,
        rebuilt_projection_root=rebuilt.projection_root,
    )

    assert qualification.status is PublicSchemaQualificationStatus.BLOCKED_OWNER_FRONTIER
    assert qualification.has_code(SurfaceResidualCode.SCHEMA_OWNER_RATIFICATION_MISSING)
    assert not qualification.has_code(SurfaceResidualCode.SCHEMA_CONSUMER_CROSSWALK_MISSING)


def test_stale_ratification_root_is_detected() -> None:
    descriptor, registry, projection, rebuilt, crosswalk = _projection_and_rebuild()
    ratification = build_public_claim_projection_ratification(descriptor, registry)
    object.__setattr__(ratification, "owner_id", "lawvm.forged.owner")

    qualification = qualify_public_schema_projection(
        registry,
        projection,
        crosswalk=crosswalk,
        rebuilt_projection_root=rebuilt.projection_root,
        ratification=ratification,
    )

    assert qualification.status is PublicSchemaQualificationStatus.BLOCKED_OWNER_FRONTIER
    assert qualification.has_code(SurfaceResidualCode.SCHEMA_RATIFICATION_ROOT_MISMATCH)


def test_no_predecessor_migration_evidence_is_required_shape() -> None:
    evidence = PublicSchemaMigrationEvidence(
        disposition=PublicSchemaMigrationDisposition.NO_PREDECESSOR,
        predecessor_schema_id=None,
        migration_implementation_root=None,
        crosswalk_rule_id="lawvm.public_schema.migration.no_predecessor.v1",
        old_population_account_root=None,
        new_population_account_root=None,
    )
    assert evidence.evidence_root.startswith("sha256:")
