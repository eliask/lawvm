"""Counterexamples for a frozen synthetic, non-authorizing reliance model."""

from typing import Literal

import pytest

from lawvm.core.assumption_register import AssumptionRegister
from tests.fixtures.public_reliance_model import (
    AssumptionExpiryPredicate,
    AssumptionLiveStatus,
    AssumptionUniverseStatus,
    AssumptionWorldSnapshot,
    ExpiryPredicateKind,
    ExternalCheckerDisposition,
    ExternalCheckerIdentity,
    ExternalCheckerResult,
    PublicRelianceCertificate,
    PublicRelianceLedger,
    ReliancePublicStatus,
    RelianceQueryClass,
    assess_assumption,
    mark_stale,
    mint_public_reliance_certificate,
    publish_certificate,
    query_current,
    query_historical,
    query_stale,
    query_withdrawn,
    supersede,
    withdraw,
)
from lawvm.substrate.roots import leaf_hash

_AssumptionEffect = Literal["blocks_clean", "qualifies", "outside_claim"]


def _root(label: str) -> str:
    return leaf_hash("public_reliance_test", {"label": label})


def _assumption(
    *,
    effect: _AssumptionEffect = "outside_claim",
    scope: str = "demo-scope",
) -> AssumptionRegister:
    return AssumptionRegister(
        kind="parser_incomplete",
        scope=scope,
        effect=effect,
        expires_when="parser/schema version changes for demo-scope",
        public_message="demo boundary is not guaranteed",
        witness_rule_id="demo.witness",
    )


def _predicate() -> AssumptionExpiryPredicate:
    return AssumptionExpiryPredicate(
        kind=ExpiryPredicateKind.PARSER_SCHEMA_VERSION_CHANGES,
        subject="parser.schema",
        expected_token="schema.v1",
        owner="core/public-reliance",
    )


def _world(*, schema_token: str = "schema.v1") -> AssumptionWorldSnapshot:
    return AssumptionWorldSnapshot(observed_tokens={"parser.schema": schema_token})


def _checker(
    *,
    checker_id: str = "lawvm.external.demo_checker",
    version: str = "1.0.0",
    disposition: ExternalCheckerDisposition = ExternalCheckerDisposition.PASSED,
    detail: str = "roots matched",
) -> ExternalCheckerResult:
    identity = ExternalCheckerIdentity(
        checker_id=checker_id,
        implementation_digest=_root(f"impl:{checker_id}:{version}"),
        version=version,
    )
    return ExternalCheckerResult(
        identity=identity,
        disposition=disposition,
        result_digest=_root(f"result:{disposition.value}:{detail}"),
        detail=detail,
    )


def _mint(
    *,
    effect: _AssumptionEffect = "outside_claim",
    policy_label: str = "policy",
    checker: ExternalCheckerResult | None = None,
    source_label: str = "source-current",
    lifecycle_label: str = "lifecycle-head",
    schema_token: str = "schema.v1",
    semantic_label: str = "semantic-output",
    subject_id: str = "work:demo",
) -> PublicRelianceCertificate:
    assumption = _assumption(effect=effect)
    predicate = _predicate()
    world = _world(schema_token=schema_token)
    assessment = assess_assumption(
        assumption,
        predicate,
        world,
        evidence_head=_root("evidence-head"),
        lifecycle_head=_root(lifecycle_label),
    )
    return mint_public_reliance_certificate(
        subject_id=subject_id,
        semantic_output_root=_root(semantic_label),
        assumptions=(assumption,),
        assessments=(assessment,),
        assumption_universe_status=AssumptionUniverseStatus.CLOSED,
        policy_root=_root(policy_label),
        checker_result=checker if checker is not None else _checker(),
        source_currentness_root=_root(source_label),
        lifecycle_head=_root(lifecycle_label),
        world=world,
    )


def test_effect_change_blocks_clean_changes_reliance_identity_not_semantic_root() -> None:
    """Different live assumptions remain distinct from semantic identity."""

    outside = _mint(effect="outside_claim")
    blocked = _mint(effect="blocks_clean")
    assert outside.semantic_output_root == blocked.semantic_output_root
    assert outside.reliance_certificate_root != blocked.reliance_certificate_root
    assert outside.public_status is ReliancePublicStatus.RELIANCE_QUALIFIED
    assert blocked.public_status is ReliancePublicStatus.BLOCKED_BY_ASSUMPTION


def test_policy_change_changes_reliance_identity() -> None:
    a = _mint(policy_label="policy-a")
    b = _mint(policy_label="policy-b")
    assert a.semantic_output_root == b.semantic_output_root
    assert a.reliance_certificate_root != b.reliance_certificate_root


def test_checker_identity_change_changes_reliance_identity() -> None:
    a = _mint(checker=_checker(version="1.0.0"))
    b = _mint(checker=_checker(version="1.0.1"))
    assert a.semantic_output_root == b.semantic_output_root
    assert a.reliance_certificate_root != b.reliance_certificate_root
    assert a.checker_result.identity.identity_root != b.checker_result.identity.identity_root


def test_source_currentness_change_changes_reliance_identity() -> None:
    a = _mint(source_label="source-a")
    b = _mint(source_label="source-b")
    assert a.semantic_output_root == b.semantic_output_root
    assert a.reliance_certificate_root != b.reliance_certificate_root


def test_lifecycle_head_change_changes_reliance_identity() -> None:
    a = _mint(lifecycle_label="life-a")
    b = _mint(lifecycle_label="life-b")
    assert a.semantic_output_root == b.semantic_output_root
    assert a.reliance_certificate_root != b.reliance_certificate_root


def test_machine_expiry_triggers_when_schema_token_advances() -> None:
    assumption = _assumption()
    predicate = _predicate()
    live = assess_assumption(assumption, predicate, _world(schema_token="schema.v1"))
    triggered = assess_assumption(
        assumption, predicate, _world(schema_token="schema.v2")
    )
    assert live.live_status is AssumptionLiveStatus.LIVE
    assert triggered.live_status is AssumptionLiveStatus.TRIGGERED
    assert live.assessment_id != triggered.assessment_id


def test_certificate_never_grants_mutation_authority() -> None:
    cert = _mint()
    assert PublicRelianceCertificate.authorizes_mutation is False
    assert PublicRelianceCertificate.grants_execution_permit is False
    assert PublicRelianceCertificate.replay_authorized is False
    assert cert.authorizes_mutation is False
    body = cert.to_canonical_dict()
    assert body["authorizes_mutation"] is False
    assert body["grants_execution_permit"] is False


def test_queries_current_stale_historical_withdrawn() -> None:
    first = _mint(policy_label="p1")
    second = _mint(policy_label="p2")
    ledger = PublicRelianceLedger()
    ledger = publish_certificate(ledger, first)
    assert query_current(ledger, subject_id="work:demo").certificate_roots == (
        first.reliance_certificate_root,
    )

    ledger = supersede(
        ledger,
        old_certificate_root=first.reliance_certificate_root,
        new_certificate=second,
        reason="policy advanced",
    )
    current = query_current(ledger, subject_id="work:demo")
    historical = query_historical(ledger, subject_id="work:demo")
    assert current.certificate_roots == (second.reliance_certificate_root,)
    assert first.reliance_certificate_root in historical.certificate_roots
    assert second.reliance_certificate_root not in historical.certificate_roots

    ledger = mark_stale(
        ledger,
        certificate_root=second.reliance_certificate_root,
        subject_id="work:demo",
        reason="source currentness advanced",
    )
    assert query_stale(ledger, subject_id="work:demo").certificate_roots == (
        second.reliance_certificate_root,
    )
    assert query_current(ledger, subject_id="work:demo").certificate_roots == ()

    third = _mint(policy_label="p3")
    ledger = publish_certificate(ledger, third)
    ledger = withdraw(
        ledger,
        certificate_root=third.reliance_certificate_root,
        subject_id="work:demo",
        reason="owner withdrew reliance claim",
    )
    withdrawn = query_withdrawn(ledger, subject_id="work:demo")
    assert withdrawn.certificate_roots == (third.reliance_certificate_root,)
    assert withdrawn.query_class is RelianceQueryClass.WITHDRAWN


def test_checker_failure_blocks_public_status() -> None:
    cert = _mint(
        checker=_checker(
            disposition=ExternalCheckerDisposition.FAILED,
            detail="independent roots mismatched",
        )
    )
    assert cert.public_status is ReliancePublicStatus.BLOCKED_BY_CHECKER


def test_open_assumption_universe_is_not_reliance_grade() -> None:
    assumption = _assumption()
    predicate = _predicate()
    world = _world()
    assessment = assess_assumption(
        assumption,
        predicate,
        world,
        evidence_head=_root("evidence-head"),
        lifecycle_head=_root("lifecycle-head"),
    )
    cert = mint_public_reliance_certificate(
        subject_id="work:demo",
        semantic_output_root=_root("semantic-output"),
        assumptions=(assumption,),
        assessments=(assessment,),
        assumption_universe_status=AssumptionUniverseStatus.OPEN,
        policy_root=_root("policy"),
        checker_result=_checker(),
        source_currentness_root=_root("source-current"),
        lifecycle_head=_root("lifecycle-head"),
        world=world,
    )
    assert cert.public_status is ReliancePublicStatus.NOT_RELIANCE_GRADE


def test_omitted_assumption_assessment_fails_closed() -> None:
    from tests.fixtures.public_reliance_model import PublicRelianceCertificateError

    assumption = _assumption()
    with pytest.raises(PublicRelianceCertificateError, match="assumption register ids"):
        mint_public_reliance_certificate(
            subject_id="work:demo",
            semantic_output_root=_root("semantic-output"),
            assumptions=(assumption, _assumption(scope="other-scope")),
            assessments=(
                assess_assumption(
                    assumption,
                    _predicate(),
                    _world(),
                    evidence_head=_root("evidence-head"),
                    lifecycle_head=_root("lifecycle-head"),
                ),
            ),
            assumption_universe_status=AssumptionUniverseStatus.CLOSED,
            policy_root=_root("policy"),
            checker_result=_checker(),
            source_currentness_root=_root("source-current"),
            lifecycle_head=_root("lifecycle-head"),
            world=_world(),
        )


def test_caller_supplied_public_status_must_rederive() -> None:
    from tests.fixtures.public_reliance_model import PublicRelianceCertificateError

    cert = _mint()
    with pytest.raises(PublicRelianceCertificateError, match="public_status must rederive"):
        PublicRelianceCertificate(
            subject_id=cert.subject_id,
            semantic_output_root=cert.semantic_output_root,
            assumption_register_root=cert.assumption_register_root,
            assumption_universe_status=cert.assumption_universe_status,
            assumption_assessments=cert.assumption_assessments,
            assumption_assessments_root=cert.assumption_assessments_root,
            policy_root=cert.policy_root,
            checker_result=cert.checker_result,
            source_currentness_root=cert.source_currentness_root,
            lifecycle_head=cert.lifecycle_head,
            world_snapshot_id=cert.world_snapshot_id,
            public_status=ReliancePublicStatus.RELIANCE_QUALIFIED
            if cert.public_status is not ReliancePublicStatus.RELIANCE_QUALIFIED
            else ReliancePublicStatus.NOT_RELIANCE_GRADE,
        )


def test_public_reliance_assurance_consumption_quarantined() -> None:
    from tests.fixtures.public_reliance_model import (
        PUBLIC_RELIANCE_ASSURANCE_CONSUMPTION_PROHIBITED,
        PublicRelianceCertificateError,
        assert_public_reliance_not_assurance_premise,
    )

    assert PUBLIC_RELIANCE_ASSURANCE_CONSUMPTION_PROHIBITED is True
    with pytest.raises(PublicRelianceCertificateError, match="quarantined"):
        assert_public_reliance_not_assurance_premise()


def test_human_review_obligation_stays_triggered_until_ack() -> None:
    assumption = _assumption(effect="qualifies")
    predicate = AssumptionExpiryPredicate(
        kind=ExpiryPredicateKind.HUMAN_REVIEW_OBLIGATION,
        subject="review.demo",
        expected_token="acked:2026-08-21",
        owner="owner/demo",
        human_review_required=True,
    )
    pending = assess_assumption(
        assumption, predicate, AssumptionWorldSnapshot(observed_tokens={})
    )
    acked = assess_assumption(
        assumption,
        predicate,
        AssumptionWorldSnapshot(
            observed_tokens={"review.demo": "acked:2026-08-21"}
        ),
    )
    assert pending.live_status is AssumptionLiveStatus.TRIGGERED
    assert acked.live_status is AssumptionLiveStatus.EXPIRED
