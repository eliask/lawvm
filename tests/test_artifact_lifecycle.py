"""Artifact-family lifecycle ledgers — shared protocol + family owners.

Strongest falsifier (Pro 21e §8): a historically valid event tuple that omits
a later withdrawal must not read as current status.
"""

from dataclasses import replace

from lawvm.core.artifact_lifecycle import (
    ArtifactFamilyId,
    ArtifactLifecycleResidualCode,
    ArtifactLifecycleStore,
    LifecycleEventKind,
    LifecycleViewKind,
    StageArtifactLifecycleOwner,
    observe_dependency_staleness,
    query_artifact_lifecycle,
)
from lawvm.core.claim_surface_manifest import ClaimSpec, ClaimSurfaceManifest
from lawvm.core.public_claim_evaluation import (
    EvaluationVerdict,
    PublicClaimEvaluation,
    PublicClaimLifecycleStatus,
    manifest_rules,
)
from lawvm.core.public_claim_lifecycle import (
    make_lifecycle_event,
    project_lifecycle,
    publish_public_claim_events,
    query_public_claim_current,
    register_lifecycle_event,
)
from lawvm.substrate.roots import leaf_hash


def _root(domain: str, value: str = "x") -> str:
    return leaf_hash(domain, value)


def _evaluation() -> PublicClaimEvaluation:
    manifest = ClaimSurfaceManifest(
        (
            ClaimSpec(
                claim_id="lawvm.test.artifact_lifecycle.v1",
                public_sentence="One exact public claim is evaluated under a named context.",
            ),
        )
    )
    rule = manifest_rules(manifest)[0]
    return PublicClaimEvaluation(
        manifest_root=manifest.manifest_root,
        claim_id=rule.claim_id,
        claim_body_hash=rule.claim_body_hash,
        context_id=_root("claim-context"),
        policy_root=_root("claim-policy"),
        evaluator_verdict=EvaluationVerdict.ESTABLISHED,
        reason_codes=(),
    )


def test_historical_tuple_omitting_withdrawal_is_not_current_status() -> None:
    """Strongest falsifier: truncated historical tuple ≠ current head."""

    store = ArtifactLifecycleStore()
    owner = StageArtifactLifecycleOwner(
        store=store,
        stage_id="stage.test",
        request_root=_root("request"),
    )
    published, _head = owner.publish(
        artifact_root=_root("artifact"),
        witness_root=_root("witness-publish"),
    )
    owner.record(
        artifact_root=_root("artifact"),
        event_kind=LifecycleEventKind.WITHDRAWAL,
        reason_code="source_retracted",
        witness_root=_root("witness-withdraw"),
    )

    historical = query_artifact_lifecycle(
        (published,),
        family_id=ArtifactFamilyId.STAGE_ARTIFACT,
        account_id=owner.account_id,
        view_kind=LifecycleViewKind.HISTORICAL,
    )
    assert historical.claims_current is False
    assert historical.latest_kind_for(published.subject_id) is LifecycleEventKind.PUBLICATION
    assert historical.valid

    forged_current = owner.query_current(events=(published,))
    assert forged_current.claims_current is False
    assert forged_current.view_kind is LifecycleViewKind.CURRENT
    codes = {item.code for item in forged_current.residuals}
    assert ArtifactLifecycleResidualCode.HISTORICAL_TUPLE_CLAIMED_AS_CURRENT in codes

    live = owner.query_current()
    assert live.claims_current is True
    assert live.latest_kind_for(published.subject_id) is LifecycleEventKind.WITHDRAWAL


def test_public_claim_family_current_query_rejects_omitted_withdrawal() -> None:
    evaluation = _evaluation()
    registered = register_lifecycle_event(evaluation)
    withdrawn = make_lifecycle_event(
        evaluation,
        PublicClaimLifecycleStatus.WITHDRAWN,
        prior_events=(registered,),
        evaluations=(evaluation,),
        reason_code="source_retracted",
    )
    store = ArtifactLifecycleStore()
    publish_public_claim_events(store, (evaluation,), (registered, withdrawn))

    historical = project_lifecycle((evaluation,), (registered,))
    assert historical.current_status(evaluation.evaluation_id) is PublicClaimLifecycleStatus.ACTIVE

    forged = query_public_claim_current(store, (evaluation,), (registered,))
    assert forged.claims_current is False
    assert any(
        item.code is ArtifactLifecycleResidualCode.HISTORICAL_TUPLE_CLAIMED_AS_CURRENT
        for item in forged.residuals
    )

    live = query_public_claim_current(store, (evaluation,))
    assert live.claims_current is True
    assert live.latest_kind_for(evaluation.evaluation_id) is LifecycleEventKind.WITHDRAWAL


def test_typed_event_kinds_cover_publication_through_migration() -> None:
    store = ArtifactLifecycleStore()
    owner = StageArtifactLifecycleOwner(
        store=store,
        stage_id="stage.kinds",
        request_root=_root("request-kinds"),
    )
    artifact = _root("artifact-kinds")
    replacement = _root("artifact-replacement")
    owner.publish(artifact_root=artifact, witness_root=_root("w0"))
    owner.record(
        artifact_root=artifact,
        event_kind=LifecycleEventKind.TAINT,
        reason_code="tainted",
        witness_root=_root("w1"),
    )
    owner.record(
        artifact_root=artifact,
        event_kind=LifecycleEventKind.RESTORATION,
        reason_code="restored",
        witness_root=_root("w2"),
    )
    owner.publish(artifact_root=replacement, witness_root=_root("w3"))
    owner.record(
        artifact_root=artifact,
        event_kind=LifecycleEventKind.SUPERSESSION,
        reason_code="superseded",
        witness_root=_root("w4"),
        replacement_artifact_root=replacement,
    )
    owner.record(
        artifact_root=replacement,
        event_kind=LifecycleEventKind.EXPIRY,
        reason_code="expired",
        witness_root=_root("w5"),
    )
    owner.record(
        artifact_root=replacement,
        event_kind=LifecycleEventKind.CORRUPTION,
        reason_code="corrupt",
        witness_root=_root("w6"),
    )
    owner.record(
        artifact_root=replacement,
        event_kind=LifecycleEventKind.MIGRATION,
        reason_code="migrated",
        witness_root=_root("w7"),
    )
    live = owner.query_current()
    assert live.claims_current is True
    kinds = {event.event_kind for event in live.events}
    assert kinds >= {
        LifecycleEventKind.PUBLICATION,
        LifecycleEventKind.TAINT,
        LifecycleEventKind.RESTORATION,
        LifecycleEventKind.SUPERSESSION,
        LifecycleEventKind.EXPIRY,
        LifecycleEventKind.CORRUPTION,
        LifecycleEventKind.MIGRATION,
    }


def test_dependency_staleness_is_typed_and_non_authorizing() -> None:
    store = ArtifactLifecycleStore()
    owner = StageArtifactLifecycleOwner(
        store=store,
        stage_id="stage.deps",
        request_root=_root("request-deps"),
    )
    bound = _root("dep-bound")
    live = _root("dep-live")
    owner.publish(
        artifact_root=_root("artifact-deps"),
        witness_root=_root("witness-deps"),
        dependency_heads=(("upstream", bound),),
    )
    stale = observe_dependency_staleness(
        family_id=ArtifactFamilyId.STAGE_ARTIFACT,
        account_id=owner.account_id,
        bound_heads=(("upstream", bound),),
        live_heads=(("upstream", live),),
    )
    assert len(stale) == 1
    assert stale[0].authorizes_mutation is False
    assert stale[0].replay_authorized is False
    residual = stale[0].to_residual()
    assert residual.code is ArtifactLifecycleResidualCode.DEPENDENCY_STALE

    query = owner.query_current(
        expected_dependency_heads=(("upstream", live),),
    )
    assert any(
        item.code is ArtifactLifecycleResidualCode.DEPENDENCY_STALE for item in query.residuals
    )
    assert query.claims_current is False


def test_no_universal_artifact_status_symbol() -> None:
    import lawvm.core.artifact_lifecycle as package

    assert "ArtifactStatus" not in package.__all__
    assert "ArtifactStatus" not in vars(package)


def test_store_replay_retains_tampered_root_as_residual() -> None:
    store = ArtifactLifecycleStore()
    owner = StageArtifactLifecycleOwner(
        store=store,
        stage_id="stage.replay",
        request_root=_root("request-replay"),
    )
    owner.publish(artifact_root=_root("artifact-replay"), witness_root=_root("w"))
    account = store.get(ArtifactFamilyId.STAGE_ARTIFACT, owner.account_id)
    assert account is not None
    tampered = replace(account)
    object.__setattr__(tampered, "account_root", _root("tampered-account"))
    rebuilt, residuals = store.replay(tampered)
    assert rebuilt.account_root != tampered.account_root
    assert any(
        item.code is ArtifactLifecycleResidualCode.ACCOUNT_ROOT_MISMATCH for item in residuals
    )
