"""Focused PC4 lifecycle tests.

Projection tests exercise the in-memory lifecycle algebra and do not use a
store. The publication test drives the store entry: an invalid family history
is refused before it can become a current account.
"""

from dataclasses import replace

import pytest

from lawvm.core.artifact_lifecycle.store import ArtifactLifecycleStore
from lawvm.core.claim_surface_manifest import ClaimSpec, ClaimSurfaceManifest
from lawvm.core.public_claim_evaluation import (
    EvaluationVerdict,
    PublicClaimEvaluation,
    PublicClaimLifecycleStatus,
    manifest_rules,
)
from lawvm.core.public_claim_lifecycle import (
    PUBLIC_CLAIM_LIFECYCLE_FAMILY,
    LifecycleResidualCode,
    PublicClaimLifecycleError,
    PublicClaimLifecycleEvent,
    PublicClaimLifecycleLedger,
    PublicClaimPublicationRefusal,
    derive_event_root,
    make_lifecycle_event,
    project_lifecycle,
    project_public_claim_historical_account,
    public_claim_account_id,
    publish_public_claim_events,
    query_public_claim_current,
    register_lifecycle_event,
)
from lawvm.substrate.roots import leaf_hash

def _root(domain: str, value: str = "x") -> str:
    return leaf_hash(domain, value)


def _manifest() -> ClaimSurfaceManifest:
    return ClaimSurfaceManifest(
        (
            ClaimSpec(
                claim_id="lawvm.test.lifecycle.v1",
                public_sentence="One exact public claim is evaluated under a named context.",
            ),
        )
    )


def _evaluation(*, verdict: EvaluationVerdict = EvaluationVerdict.ESTABLISHED) -> PublicClaimEvaluation:
    manifest = _manifest()
    rule = manifest_rules(manifest)[0]
    return PublicClaimEvaluation(
        manifest_root=manifest.manifest_root(),
        claim_id=rule.claim_id,
        claim_body_hash=rule.claim_body_hash,
        context_id=_root("claim-context"),
        policy_root=_root("claim-policy"),
        evaluator_verdict=verdict,
        reason_codes=() if verdict is EvaluationVerdict.ESTABLISHED else ("fixture_residual",),
    )


def test_event_identity_binds_exact_result_and_chain_fields() -> None:
    evaluation = _evaluation()
    event = register_lifecycle_event(evaluation, reason_code="registered", witness_root=_root("witness"))
    assert event.evaluation_id == evaluation.evaluation_id
    assert event.result_id == evaluation.evaluation_id
    assert event.event_id == replace(event).event_id
    assert event.authorizes_mutation is False
    assert event.replay_authorized is False

    changed = replace(event, reason_code="different-reason", reason="different-reason")
    assert changed.event_id != event.event_id


def test_event_and_ledger_roots_are_permutation_invariant() -> None:
    first = _evaluation()
    second = replace(first, evaluator_verdict=EvaluationVerdict.QUALIFIED, qualifiers=("bounded",))
    # The replacement is a distinct immutable evaluation because its evaluator
    # body changed; register both in the same exact claim/context only for the
    # root/permutation check.
    one = register_lifecycle_event(first)
    two = make_lifecycle_event(second, PublicClaimLifecycleStatus.ACTIVE, prior_events=(one,), evaluations=(first, second))
    ordered = PublicClaimLifecycleLedger(evaluations=(first, second), events=(one, two))
    permuted = PublicClaimLifecycleLedger(evaluations=(second, first), events=(two, one))
    assert ordered.event_root == permuted.event_root
    assert ordered.ledger_root == permuted.ledger_root
    assert derive_event_root((one, two)) == derive_event_root((two, one))


def test_invalid_transition_is_typed_and_does_not_choose_a_winner() -> None:
    evaluation = _evaluation()
    registered = register_lifecycle_event(evaluation)
    # Active → active is not a lifecycle transition.  Deliberately provide a
    # forged head root so the residual set proves both transition and chain
    # validation remain visible.
    invalid = PublicClaimLifecycleEvent(
        sequence=1,
        evaluation_id=evaluation.evaluation_id,
        status=PublicClaimLifecycleStatus.ACTIVE,
        reason_code="duplicate-active",
        predecessor_root=registered.status_head_root,
        status_head_root=registered.status_head_root,
    )
    projection = project_lifecycle((evaluation,), (registered, invalid))
    codes = {item.code for item in projection.residuals}
    assert LifecycleResidualCode.INVALID_TRANSITION in codes
    entry = projection.status_for(evaluation.evaluation_id)
    assert entry is not None
    assert entry.status is PublicClaimLifecycleStatus.ACTIVE


def test_dense_duplicate_sequence_conflict_is_not_resolved_by_order() -> None:
    evaluation = _evaluation()
    registered = register_lifecycle_event(evaluation)
    conflicting = replace(registered, reason_code="different-registration")
    # Keep both rows at sequence zero.  Projection must retain the conflict
    # rather than choosing whichever row happened to be first in the tuple.
    projection = project_lifecycle((evaluation,), (conflicting, registered))
    codes = {item.code for item in projection.residuals}
    assert LifecycleResidualCode.DUPLICATE_SEQUENCE in codes
    assert LifecycleResidualCode.CONFLICTING_SEQUENCE in codes
    assert projection.status_for(evaluation.evaluation_id) is None


def test_duplicate_evaluation_rows_change_root_without_being_dropped() -> None:
    evaluation = _evaluation()
    clean = project_lifecycle((evaluation,), ())
    duplicate = project_lifecycle((evaluation, evaluation), ())

    assert any(
        item.code is LifecycleResidualCode.DUPLICATE_EVALUATION
        for item in duplicate.residuals
    )
    assert duplicate.evaluations == (evaluation, evaluation)
    assert duplicate.ledger_root != clean.ledger_root


def test_non_dense_sequence_is_reported_without_silent_resequencing() -> None:
    evaluation = _evaluation()
    registered = register_lifecycle_event(evaluation)
    skipped = replace(registered, sequence=2)
    projection = project_lifecycle((evaluation,), (skipped,))
    assert any(item.code is LifecycleResidualCode.NON_DENSE_SEQUENCE for item in projection.residuals)
    assert projection.events[0].sequence == 2


def test_stale_head_and_tampered_event_are_residuals() -> None:
    evaluation = _evaluation()
    event = register_lifecycle_event(evaluation)
    ledger = PublicClaimLifecycleLedger(evaluations=(evaluation,), events=(event,))
    stale = ledger.project(expected_head_root=_root("stale"))
    assert any(item.code is LifecycleResidualCode.STALE_HEAD for item in stale.residuals)

    tampered = replace(event, reason_code="different", reason="different")
    object.__setattr__(tampered, "event_id", event.event_id)
    projection = project_lifecycle((evaluation,), (tampered,))
    assert any(item.code is LifecycleResidualCode.EVENT_ID_MISMATCH for item in projection.residuals)


def test_withdraw_taint_restore_and_supersede_are_separate_status_events() -> None:
    old = _evaluation()
    registered = register_lifecycle_event(old)
    withdrawn = make_lifecycle_event(
        old,
        PublicClaimLifecycleStatus.WITHDRAWN,
        prior_events=(registered,),
        evaluations=(old,),
        reason_code="source_retracted",
    )
    restored = make_lifecycle_event(
        old,
        PublicClaimLifecycleStatus.ACTIVE,
        prior_events=(registered, withdrawn),
        evaluations=(old,),
        reason_code="source_restored",
    )
    tainted = make_lifecycle_event(
        old,
        PublicClaimLifecycleStatus.TAINTED,
        prior_events=(registered, withdrawn, restored),
        evaluations=(old,),
        reason_code="witness_tainted",
    )
    new = replace(old, evaluator_verdict=EvaluationVerdict.QUALIFIED, qualifiers=("new-check",))
    new_registered = make_lifecycle_event(
        new,
        PublicClaimLifecycleStatus.ACTIVE,
        prior_events=(registered, withdrawn, restored, tainted),
        evaluations=(old, new),
        reason_code="replacement_registered",
    )
    superseded = make_lifecycle_event(
        old,
        PublicClaimLifecycleStatus.SUPERSEDED,
        prior_events=(registered, withdrawn, restored, tainted, new_registered),
        evaluations=(old, new),
        replacement_evaluation=new,
        reason_code="new_evaluation",
    )
    projection = project_lifecycle(
        (old, new),
        (registered, withdrawn, restored, tainted, new_registered, superseded),
    )
    old_entry = projection.status_for(old.evaluation_id)
    new_entry = projection.status_for(new.evaluation_id)
    assert old_entry is not None
    assert new_entry is not None
    assert old_entry.status is PublicClaimLifecycleStatus.SUPERSEDED
    assert new_entry.status is PublicClaimLifecycleStatus.ACTIVE
    assert old.evaluation_id == registered.evaluation_id
    assert old.evaluation_id == old.evaluation_id


def test_lifecycle_never_authorizes_replay() -> None:
    evaluation = _evaluation()
    projection = project_lifecycle((evaluation,), (register_lifecycle_event(evaluation),))
    assert projection.authorizes_mutation is False
    assert projection.replay_authorized is False


def test_unknown_event_reference_is_preserved() -> None:
    known = _evaluation()
    unknown = _root("unknown-evaluation")
    event = PublicClaimLifecycleEvent(
        sequence=0,
        evaluation_id=unknown,
        status=PublicClaimLifecycleStatus.ACTIVE,
        reason_code="foreign",
        status_head_root=_root("foreign-head"),
    )
    projection = project_lifecycle((known,), (event,))
    assert any(item.code is LifecycleResidualCode.UNKNOWN_EVALUATION for item in projection.residuals)


def test_publication_does_not_repair_non_dense_history_into_current() -> None:
    """Probe: a rehashed sequence-7 event is not stored as a current head.

    A dense history starting at sequence 0, including a gap-free successor,
    still publishes and can be current. The evaluation does not authorize
    mutation.
    """

    evaluation = PublicClaimEvaluation(
        manifest_root="sha256:" + "1" * 64,
        claim_id="synthetic-lifecycle-probe",
        claim_body_hash="sha256:" + "2" * 64,
        context_id="sha256:" + "3" * 64,
        policy_root="sha256:" + "4" * 64,
        evaluator_verdict=EvaluationVerdict.NOT_COMPUTED,
    )
    valid_event = register_lifecycle_event(evaluation)
    non_dense_event = replace(valid_event, sequence=7)
    family_projection = project_lifecycle((evaluation,), (non_dense_event,))
    assert non_dense_event.sequence == 7
    assert any(
        item.code is LifecycleResidualCode.NON_DENSE_SEQUENCE
        for item in family_projection.residuals
    )
    assert family_projection.events[0].sequence == 7

    store = ArtifactLifecycleStore()
    account_id = public_claim_account_id((evaluation,))
    with pytest.raises(PublicClaimPublicationRefusal, match="non_dense_sequence") as caught:
        publish_public_claim_events(store, (evaluation,), (non_dense_event,))
    assert any(
        item.code is LifecycleResidualCode.NON_DENSE_SEQUENCE
        for item in caught.value.residuals
    )
    assert caught.value.authorizes_mutation is False
    assert store.get(PUBLIC_CLAIM_LIFECYCLE_FAMILY, account_id) is None
    assert store.current_head(PUBLIC_CLAIM_LIFECYCLE_FAMILY, account_id) is None

    current = query_public_claim_current(store, (evaluation,))
    assert current.claims_current is False
    assert current.residuals
    assert current.head_sequence != 0
    assert not evaluation.authorizes_mutation

    published = publish_public_claim_events(store, (evaluation,), (valid_event,))
    assert published.head_sequence == 0
    live = query_public_claim_current(store, (evaluation,))
    assert live.claims_current is True
    assert not live.residuals
    assert tuple(event.sequence for event in live.events) == (0,)

    withdrawn = make_lifecycle_event(
        evaluation,
        PublicClaimLifecycleStatus.WITHDRAWN,
        prior_events=(valid_event,),
        evaluations=(evaluation,),
        reason_code="source_retracted",
    )
    assert (valid_event.sequence, withdrawn.sequence) == (0, 1)
    dense_store = ArtifactLifecycleStore()
    dense_head = publish_public_claim_events(
        dense_store,
        (evaluation,),
        (valid_event, withdrawn),
    )
    assert dense_head.head_sequence == 1
    dense_current = query_public_claim_current(dense_store, (evaluation,))
    assert dense_current.claims_current is True
    assert not dense_current.residuals
    assert tuple(event.sequence for event in dense_current.events) == (0, 1)
    assert not evaluation.authorizes_mutation


def test_invalid_family_history_is_refused_before_query_translation() -> None:
    """A replaced family root must not translate into a clean current account.

    The protocol query residual channel cannot carry status_head_root_mismatch,
    so current and historical adapters raise PublicClaimPublicationRefusal with
    the family validator's residuals. A valid sequence-0 history still publishes
    and is current; a second publication and a non-dense sequence still refuse.
    """

    evaluation = _evaluation()
    valid = register_lifecycle_event(evaluation)
    bad_predecessor = replace(valid, predecessor_root=_root("bad-predecessor"))
    bad_head = replace(valid, status_head_root=_root("bad-head"))
    non_dense = replace(valid, sequence=7)
    assert non_dense.sequence == 7
    assert not evaluation.authorizes_mutation

    store = ArtifactLifecycleStore()
    account_id = public_claim_account_id((evaluation,))
    refused = (
        ((non_dense,), LifecycleResidualCode.NON_DENSE_SEQUENCE),
        ((bad_predecessor,), LifecycleResidualCode.PREDECESSOR_ROOT_MISMATCH),
        ((bad_head,), LifecycleResidualCode.STATUS_HEAD_ROOT_MISMATCH),
        ((valid, valid), LifecycleResidualCode.DUPLICATE_SEQUENCE),
    )
    for events, code in refused:
        with pytest.raises(PublicClaimPublicationRefusal) as caught:
            publish_public_claim_events(store, (evaluation,), events)
        assert any(item.code is code for item in caught.value.residuals)
        assert caught.value.authorizes_mutation is False
        assert store.get(PUBLIC_CLAIM_LIFECYCLE_FAMILY, account_id) is None
    assert non_dense.sequence == 7

    published = publish_public_claim_events(store, (evaluation,), (valid,))
    assert published.head_sequence == 0
    live = query_public_claim_current(store, (evaluation,))
    assert live.claims_current is True
    assert not live.residuals

    with pytest.raises(PublicClaimLifecycleError, match="already has store-backed"):
        publish_public_claim_events(store, (evaluation,), (valid,))
    assert query_public_claim_current(store, (evaluation,)).claims_current is True

    for bad, code in (
        (bad_predecessor, LifecycleResidualCode.PREDECESSOR_ROOT_MISMATCH),
        (bad_head, LifecycleResidualCode.STATUS_HEAD_ROOT_MISMATCH),
    ):
        family = project_lifecycle((evaluation,), (bad,))
        assert any(item.code is code for item in family.residuals)
        with pytest.raises(PublicClaimPublicationRefusal) as current:
            query_public_claim_current(store, (evaluation,), (bad,))
        assert {item.code for item in current.value.residuals} == {
            item.code for item in family.residuals
        }
        assert current.value.authorizes_mutation is False
        with pytest.raises(PublicClaimPublicationRefusal) as historical:
            project_public_claim_historical_account((evaluation,), (bad,))
        assert {item.code for item in historical.value.residuals} == {
            item.code for item in family.residuals
        }
        assert historical.value.authorizes_mutation is False

    still_live = query_public_claim_current(store, (evaluation,))
    assert still_live.claims_current is True
    assert not still_live.residuals
    valid_history = project_public_claim_historical_account((evaluation,), (valid,))
    assert valid_history.claims_current is False
    assert not valid_history.residuals
    assert not evaluation.authorizes_mutation


def test_strict_event_shape_rejects_conflicting_aliases() -> None:
    with pytest.raises(PublicClaimLifecycleError, match="evaluation_id and result_id"):
        PublicClaimLifecycleEvent(
            sequence=0,
            evaluation_id=_root("one"),
            result_id=_root("two"),
            reason_code="conflict",
        )
