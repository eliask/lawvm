"""Artifact-family lifecycle ledgers — shared protocol + family owners.

Strongest falsifier (Pro 21e §8): a historically valid event tuple that omits
a later withdrawal must not read as current status.
"""

from dataclasses import replace

import pytest

from lawvm.core.artifact_lifecycle import (
    ArtifactFamilyId,
    ArtifactLifecycleAccount,
    ArtifactLifecycleError,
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
    PublicClaimLifecycleError,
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
        manifest_root=manifest.manifest_root(),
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
    assert store.get(ArtifactFamilyId.STAGE_ARTIFACT, owner.account_id) is account


def _withdrawn_owner() -> tuple[StageArtifactLifecycleOwner, ArtifactLifecycleAccount]:
    store = ArtifactLifecycleStore()
    owner = StageArtifactLifecycleOwner(
        store=store, stage_id="stage.adoption", request_root=_root("adoption-request"),
    )
    owner.publish(artifact_root=_root("adoption-artifact"), witness_root=_root("adoption-publish"))
    prefix = store.get(ArtifactFamilyId.STAGE_ARTIFACT, owner.account_id)
    assert prefix is not None
    owner.record(
        artifact_root=_root("adoption-artifact"), event_kind=LifecycleEventKind.WITHDRAWAL,
        reason_code="source_retracted", witness_root=_root("adoption-withdraw"),
    )
    return owner, prefix


@pytest.mark.parametrize("operation", ("install", "replay", "replay_bad_root"))
def test_historical_recovery_cannot_rewind_actual_current_query(operation: str) -> None:
    owner, prefix = _withdrawn_owner()
    current = owner.store.get(ArtifactFamilyId.STAGE_ARTIFACT, owner.account_id)
    before = owner.query_current()
    subject = prefix.events[0].subject_id
    assert before.latest_kind_for(subject) is LifecycleEventKind.WITHDRAWAL
    assert not owner.query_current(events=prefix.events).claims_current
    if operation == "install":
        with pytest.raises(ArtifactLifecycleError, match="nonempty lifecycle account"):
            owner.store.install_account(prefix)
    else:
        proposed = replace(prefix)
        if operation == "replay_bad_root":
            object.__setattr__(proposed, "account_root", _root("bad-persisted-root"))
        rebuilt, residuals = owner.store.replay(proposed)
        assert rebuilt == prefix
        assert bool(residuals) is (operation == "replay_bad_root")
        assert not owner.query_current(events=rebuilt.events).claims_current
    assert owner.store.get(ArtifactFamilyId.STAGE_ARTIFACT, owner.account_id) is current
    assert owner.query_current() == before


@pytest.mark.parametrize("opened_empty", (False, True))
def test_bootstrap_exact_retry_and_append_remain_positive(opened_empty: bool) -> None:
    owner, prefix = _withdrawn_owner()
    store = ArtifactLifecycleStore()
    if opened_empty:
        store.open_account(family_id=prefix.family_id, account_id=prefix.account_id)
    rebuilt, residuals = store.replay(prefix)
    assert not residuals and rebuilt == prefix
    initial = store.get(prefix.family_id, prefix.account_id)
    if opened_empty:
        assert initial is not None and not initial.events
    else:
        assert initial is None
    head = store.install_account(rebuilt)
    assert head == store.install_account(replace(rebuilt))
    restored_owner = StageArtifactLifecycleOwner(
        store=store, stage_id=owner.stage_id, request_root=owner.request_root,
    )
    assert restored_owner.query_current().latest_kind_for(prefix.events[0].subject_id) is LifecycleEventKind.PUBLICATION
    restored_owner.record(
        artifact_root=_root("adoption-artifact"), event_kind=LifecycleEventKind.WITHDRAWAL,
        reason_code="source_retracted", witness_root=_root("adoption-withdraw"),
    )
    assert restored_owner.query_current().latest_kind_for(prefix.events[0].subject_id) is LifecycleEventKind.WITHDRAWAL
    assert store.current_head(prefix.family_id, prefix.account_id) == owner.current_head()


@pytest.mark.parametrize("longer", (False, True))
def test_install_refuses_divergent_history_without_changing_other_accounts(longer: bool) -> None:
    owner, prefix = _withdrawn_owner()
    before = owner.query_current()
    fork_store = ArtifactLifecycleStore()
    fork_store.install_account(prefix)
    fork_owner = StageArtifactLifecycleOwner(
        store=fork_store, stage_id=owner.stage_id, request_root=owner.request_root,
    )
    fork_owner.record(
        artifact_root=_root("adoption-artifact"), event_kind=LifecycleEventKind.TAINT,
        reason_code="different_history", witness_root=_root("fork-taint"),
    )
    if longer:
        fork_owner.record(
            artifact_root=_root("adoption-artifact"), event_kind=LifecycleEventKind.RESTORATION,
            reason_code="fork_restored", witness_root=_root("fork-restore"),
        )
    fork = fork_store.get(prefix.family_id, prefix.account_id)
    assert fork is not None
    with pytest.raises(ArtifactLifecycleError, match="nonempty lifecycle account"):
        owner.store.install_account(fork)
    assert owner.query_current() == before
    other = StageArtifactLifecycleOwner(
        store=owner.store, stage_id="unrelated", request_root=_root("other-request"),
    )
    other.publish(artifact_root=_root("other-artifact"), witness_root=_root("other-publish"))
    assert other.query_current().claims_current
    assert owner.query_current() == before


@pytest.mark.parametrize("field", ("event_root", "account_head_root", "account_root", "head_sequence", "head_sequence_bool"))
def test_corrupted_persisted_fields_remain_evidence_without_adoption(field: str) -> None:
    owner, prefix = _withdrawn_owner()
    before = owner.query_current()
    candidate = replace(prefix)
    if field.startswith("head_sequence"):
        object.__setattr__(candidate, "head_sequence", True if field.endswith("bool") else 99)
    else:
        object.__setattr__(candidate, field, _root("tampered-" + field))
    rebuilt, residuals = owner.store.replay(candidate)
    assert rebuilt == prefix and residuals
    assert {row.subject for row in residuals} == {"head_sequence" if field.startswith("head_sequence") else field}
    with pytest.raises(ArtifactLifecycleError, match="persisted account disagreements"):
        owner.store.install_account(candidate)
    assert owner.query_current() == before


def test_invalid_history_cannot_initialize_an_account() -> None:
    _owner, prefix = _withdrawn_owner()
    invalid = ArtifactLifecycleAccount(
        family_id=prefix.family_id, account_id=prefix.account_id,
        events=(replace(prefix.events[0], sequence=2),),
    )
    store = ArtifactLifecycleStore()
    with pytest.raises(ArtifactLifecycleError, match="account with residuals"):
        store.install_account(invalid)
    assert store.current_head(prefix.family_id, prefix.account_id) is None


def test_replay_refuses_foreign_root_behavior_without_changing_head() -> None:
    class HostileRoot:
        def __eq__(self, other: object) -> bool:
            raise AssertionError("unadmitted persisted root delegated equality")

    owner, prefix = _withdrawn_owner()
    before = owner.query_current()
    candidate = replace(prefix)
    object.__setattr__(candidate, "account_root", HostileRoot())
    with pytest.raises(ArtifactLifecycleError, match="roots must be exact strings"):
        owner.store.replay(candidate)
    with pytest.raises(ArtifactLifecycleError, match="roots must be exact strings"):
        owner.store.install_account(candidate)
    assert owner.query_current() == before


def test_install_guard_is_live_at_the_store_owned_current_query(monkeypatch: pytest.MonkeyPatch) -> None:
    import lawvm.core.artifact_lifecycle.store as lifecycle_store

    owner, prefix = _withdrawn_owner()
    subject = prefix.events[0].subject_id
    with pytest.raises(ArtifactLifecycleError, match="nonempty lifecycle account"):
        owner.store.install_account(prefix)
    assert owner.query_current().latest_kind_for(subject) is LifecycleEventKind.WITHDRAWAL
    monkeypatch.setattr(lifecycle_store, "_installation_preserves_current_head", lambda *args: True)
    owner.store.install_account(prefix)
    unsafe = owner.query_current()
    assert unsafe.claims_current and unsafe.latest_kind_for(subject) is LifecycleEventKind.PUBLICATION


def test_public_publisher_and_query_keep_their_current_withdrawal() -> None:
    evaluation = _evaluation()
    registered = register_lifecycle_event(evaluation)
    withdrawn = make_lifecycle_event(
        evaluation, PublicClaimLifecycleStatus.WITHDRAWN, prior_events=(registered,),
        evaluations=(evaluation,), reason_code="source_retracted",
    )
    store = ArtifactLifecycleStore()
    head = publish_public_claim_events(store, (evaluation,), (registered, withdrawn))
    current = store.get(head.family_id, head.account_id)
    assert current is not None
    prefix = ArtifactLifecycleAccount(
        family_id=current.family_id, account_id=current.account_id, events=current.events[:1],
    )
    before = query_public_claim_current(store, (evaluation,))
    with pytest.raises(PublicClaimLifecycleError, match="already has store-backed events"):
        publish_public_claim_events(store, (evaluation,), (registered,))
    with pytest.raises(ArtifactLifecycleError, match="nonempty lifecycle account"):
        store.install_account(prefix)
    rebuilt, residuals = store.replay(prefix)
    assert rebuilt == prefix and not residuals
    assert query_public_claim_current(store, (evaluation,)) == before
    assert before.latest_kind_for(evaluation.evaluation_id) is LifecycleEventKind.WITHDRAWAL
