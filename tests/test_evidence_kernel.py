"""Tests for EvidenceKernel: authorize() + AuthorizationResult.

Required by spec:
  test_authorization_deterministic_under_same_graph_profile_policy
  test_retraction_propagates_via_query_not_stored_taint
  test_negative_evidence_admissible_as_positive_attestation
  test_no_arbitrary_python_in_policy
  test_profile_tag_enum_deleted (via primitive.py deprecation)
"""
import hashlib
from dataclasses import replace

import pytest
from datetime import date, datetime, timezone
from typing import Any, cast

from lawvm.core.compile_result import StrictProfile
from lawvm.core.evidence_kernel import (
    EVIDENCE_KERNEL_SNAPSHOT_RULE_ID,
    authorize,
    query_retraction_taint,
)
from lawvm.substrate.canonical_json import JsonValue as Json
from lawvm.core.evidence_policy import (
    EvidenceGraphPredicate,
    PolicyExpr,
    count_distinct_at_least,
    exists,
    none,
)
from lawvm.core.provenance_graph import (
    ArtifactRef,
    GraphBuilder,
    GraphEdge,
    Interval,
    Producer,
    ProvenanceAssertion,
    ProvenanceAttestation,
    ProvenanceGraph,
    assertion_canonical_payload,
    attestation_canonical_payload,
    attestation_kind_registry_hash,
    _sha256,
)

# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def _reg_hash() -> str:
    return attestation_kind_registry_hash()


def _make_producer(producer_id: str = "test.prod", producer_kind: str = "human") -> Producer:
    return Producer(
        producer_id=producer_id,
        producer_kind=cast(Any, producer_kind),
        public_key=None,
        metadata={},
    )


def _make_assertion(
    kind: str = "fi.v1.TEST",
    jurisdiction: str = "fi",
) -> ProvenanceAssertion:
    now = datetime.now(tz=timezone.utc)
    temp = ProvenanceAssertion(
        assertion_id="__ph__",
        schema_version="v1",
        jurisdiction=jurisdiction,
        kind=kind,
        layer="extraction",
        scope={"statute_id": "1234/2024"},
        target={"ref": "chapter:1/section:1"},
        value={"resolution": "laki 123/2020"},
        source_refs=(),
        dependency_refs=(),
        valid_at=Interval(start=date(2024, 1, 1)),
    )
    canonical = assertion_canonical_payload(temp)
    assertion_id = _sha256(canonical)
    return ProvenanceAssertion(
        assertion_id=assertion_id,
        schema_version="v1",
        jurisdiction=jurisdiction,
        kind=kind,
        layer="extraction",
        scope={"statute_id": "1234/2024"},
        target={"ref": "chapter:1/section:1"},
        value={"resolution": "laki 123/2020"},
        source_refs=(),
        dependency_refs=(),
        valid_at=Interval(start=date(2024, 1, 1)),
    )


def _make_attestation_for(
    assertion: ProvenanceAssertion,
    kind: str,
    payload: dict | None = None,
    producer: Producer | None = None,
) -> ProvenanceAttestation:
    now = datetime.now(tz=timezone.utc)
    prod = producer or _make_producer()
    subject = ArtifactRef(
        artifact_type="assertion",
        artifact_id=assertion.assertion_id,
        content_hash=assertion.assertion_id,
    )
    temp = ProvenanceAttestation(
        attestation_id="__ph__",
        attestation_kind=kind,
        subject=subject,
        materials=(),
        producer=prod,
        produced_at=now,
        payload=payload or {},
    )
    canonical = attestation_canonical_payload(temp)
    attest_id = _sha256(canonical)
    return ProvenanceAttestation(
        attestation_id=attest_id,
        attestation_kind=kind,
        subject=subject,
        materials=(),
        producer=prod,
        produced_at=now,
        payload=payload or {},
    )


def _build_graph(
    assertions: list[ProvenanceAssertion],
    attestations: list[ProvenanceAttestation],
) -> ProvenanceGraph:
    builder = GraphBuilder(attestation_kind_registry_hash_val=_reg_hash())
    for a in assertions:
        builder.add_assertion(a)
    for a in attestations:
        builder.add_attestation(a)
    return builder.finalize()


def _make_indexes(
    assertions: list[ProvenanceAssertion],
    attestations: list[ProvenanceAttestation],
) -> tuple[dict, dict]:
    ai = {a.assertion_id: a for a in assertions}
    att_i = {a.attestation_id: a for a in attestations}
    return ai, att_i


def _authorize_expr(expr: PolicyExpr):
    """Run one expression through the production authorization boundary."""
    assertion = _make_assertion()
    graph = _build_graph([assertion], [])
    ai, att_i = _make_indexes([assertion], [])
    subject = ArtifactRef(
        artifact_type="assertion",
        artifact_id=assertion.assertion_id,
        content_hash=assertion.assertion_id,
    )
    policy = EvidenceGraphPredicate(
        predicate_id="test.operator-arguments",
        claim_kind="fi.v1.TEST",
        required=(expr,),
    )
    return authorize(
        subject=subject,
        profile=StrictProfile(name="test"),
        policy=policy,
        graph=graph,
        assertion_index=ai,
        attestation_index=att_i,
        at=datetime.now(tz=timezone.utc),
    )


# ---------------------------------------------------------------------------
# test_no_arbitrary_python_in_policy (required)
# ---------------------------------------------------------------------------


def test_no_arbitrary_python_in_policy():
    """PolicyExpr with unknown op raises ValueError at construction time."""
    with pytest.raises(ValueError, match="not a known evidence-policy"):
        PolicyExpr(op="__import__('os').system", args={})


def test_all_unknown_suboperation_fails_closed_through_authorize():
    """An unknown ``all`` sub-op may not silently satisfy a required clause."""
    expr = PolicyExpr(op="all", args={"sub_op": "unregistered"})
    with pytest.raises(ValueError, match="rule_id=evidence_kernel.operator_arguments"):
        _authorize_expr(expr)


def test_all_materials_suboperation_remains_admitted():
    result = _authorize_expr(
        PolicyExpr(op="all", args={"sub_op": "materials_match_dependencies"})
    )
    assert result.authorized is True


@pytest.mark.parametrize(
    "expr",
    (
        PolicyExpr(
            op="exists",
            args={"attestation_kind": False},
        ),
        PolicyExpr(
            op="count_distinct_at_least",
            args={
                "attestation_kind": "reviewed",
                "path": "producer.producer_id",
                "n": "2",
            },
        ),
        PolicyExpr(
            op="reachable",
            args={"subject": "target", "edge_types": "validates"},
        ),
        PolicyExpr(
            op="independent",
            args={"attestation_kind": "reviewed", "by": ["unregistered"]},
        ),
        PolicyExpr(op="within_time", args={"interval_start": 2026}),
    ),
)
def test_operator_argument_coercions_fail_closed_through_authorize(expr: PolicyExpr):
    """String/bool/scalar coercions cannot change policy authorization."""
    with pytest.raises((TypeError, ValueError), match="rule_id=evidence_kernel.operator_arguments"):
        _authorize_expr(expr)


# ---------------------------------------------------------------------------
# test_authorization_deterministic_under_same_graph_profile_policy (required)
# ---------------------------------------------------------------------------


def test_authorization_deterministic_under_same_graph_profile_policy():
    """Same (graph, profile, policy, at) → identical AuthorizationResult."""
    assertion = _make_assertion()
    attest = _make_attestation_for(assertion, "span_verified")
    policy = EvidenceGraphPredicate(
        predicate_id="test.p1",
        claim_kind="fi.v1.TEST",
        required=(exists("span_verified"),),
    )
    graph = _build_graph([assertion], [attest])
    ai, att_i = _make_indexes([assertion], [attest])
    profile = StrictProfile(name="test")
    subject = ArtifactRef(
        artifact_type="assertion",
        artifact_id=assertion.assertion_id,
        content_hash=assertion.assertion_id,
    )
    at = datetime.now(tz=timezone.utc)

    r1 = authorize(subject=subject, profile=profile, policy=policy, graph=graph,
                   assertion_index=ai, attestation_index=att_i, at=at)
    r2 = authorize(subject=subject, profile=profile, policy=policy, graph=graph,
                   assertion_index=ai, attestation_index=att_i, at=at)

    assert r1.authorized == r2.authorized
    assert r1.satisfied_clauses == r2.satisfied_clauses
    assert r1.evidence_bundle_hash == r2.evidence_bundle_hash


# ---------------------------------------------------------------------------
# Basic exists/none evaluation
# ---------------------------------------------------------------------------


def test_exists_satisfied_when_attestation_present():
    assertion = _make_assertion()
    attest = _make_attestation_for(assertion, "span_verified")
    policy = EvidenceGraphPredicate(
        predicate_id="test.p1",
        claim_kind="fi.v1.TEST",
        required=(exists("span_verified"),),
    )
    graph = _build_graph([assertion], [attest])
    ai, att_i = _make_indexes([assertion], [attest])
    profile = StrictProfile(name="test")
    subject = ArtifactRef(
        artifact_type="assertion",
        artifact_id=assertion.assertion_id,
        content_hash=assertion.assertion_id,
    )
    result = authorize(subject=subject, profile=profile, policy=policy,
                       graph=graph, assertion_index=ai, attestation_index=att_i,
                       at=datetime.now(tz=timezone.utc))
    assert result.authorized is True


def test_exists_unsatisfied_when_attestation_absent():
    assertion = _make_assertion()
    policy = EvidenceGraphPredicate(
        predicate_id="test.p1",
        claim_kind="fi.v1.TEST",
        required=(exists("span_verified"),),
    )
    graph = _build_graph([assertion], [])
    ai, att_i = _make_indexes([assertion], [])
    profile = StrictProfile(name="test")
    subject = ArtifactRef(
        artifact_type="assertion",
        artifact_id=assertion.assertion_id,
        content_hash=assertion.assertion_id,
    )
    result = authorize(subject=subject, profile=profile, policy=policy,
                       graph=graph, assertion_index=ai, attestation_index=att_i,
                       at=datetime.now(tz=timezone.utc))
    assert result.authorized is False
    assert len(result.unsatisfied_clauses) == 1


def test_forbidden_blocks_authorization():
    assertion = _make_assertion()
    attest_span = _make_attestation_for(assertion, "span_verified")
    attest_retracted = _make_attestation_for(assertion, "retracted")
    policy = EvidenceGraphPredicate(
        predicate_id="test.p1",
        claim_kind="fi.v1.TEST",
        required=(exists("span_verified"),),
        forbidden=(exists("retracted"),),
    )
    graph = _build_graph([assertion], [attest_span, attest_retracted])
    ai, att_i = _make_indexes([assertion], [attest_span, attest_retracted])
    profile = StrictProfile(name="test")
    subject = ArtifactRef(
        artifact_type="assertion",
        artifact_id=assertion.assertion_id,
        content_hash=assertion.assertion_id,
    )
    result = authorize(subject=subject, profile=profile, policy=policy,
                       graph=graph, assertion_index=ai, attestation_index=att_i,
                       at=datetime.now(tz=timezone.utc))
    assert result.authorized is False
    assert len(result.forbidden_present) == 1


# ---------------------------------------------------------------------------
# test_retraction_propagates_via_query_not_stored_taint (required)
# ---------------------------------------------------------------------------


def test_retraction_propagates_via_query_not_stored_taint():
    """Retracting an assertion makes authorization False; no stored taint in nodes."""
    assertion = _make_assertion()
    attest_span = _make_attestation_for(assertion, "span_verified")
    policy = EvidenceGraphPredicate(
        predicate_id="test.p1",
        claim_kind="fi.v1.TEST",
        required=(exists("span_verified"),),
        forbidden=(exists("retracted"),),
    )
    subject = ArtifactRef(
        artifact_type="assertion",
        artifact_id=assertion.assertion_id,
        content_hash=assertion.assertion_id,
    )
    profile = StrictProfile(name="test")

    # Before retraction: authorized
    graph_before = _build_graph([assertion], [attest_span])
    ai, att_i = _make_indexes([assertion], [attest_span])
    r1 = authorize(subject=subject, profile=profile, policy=policy,
                   graph=graph_before, assertion_index=ai, attestation_index=att_i,
                   at=datetime.now(tz=timezone.utc))
    assert r1.authorized is True

    # After retraction: unauthorized (retraction is an attestation, not a node mutation)
    attest_retracted = _make_attestation_for(assertion, "retracted", payload={"reason": "test"})
    graph_after = _build_graph([assertion], [attest_span, attest_retracted])

    # The assertion node payload_hash is UNCHANGED — no stored taint
    node_before = next(n for n in graph_before.nodes if n.node_id == assertion.assertion_id)
    node_after = next(n for n in graph_after.nodes if n.node_id == assertion.assertion_id)
    assert node_before.payload_hash == node_after.payload_hash  # no stored taint

    ai2, att_i2 = _make_indexes([assertion], [attest_span, attest_retracted])
    r2 = authorize(subject=subject, profile=profile, policy=policy,
                   graph=graph_after, assertion_index=ai2, attestation_index=att_i2,
                   at=datetime.now(tz=timezone.utc))
    assert r2.authorized is False
    assert "exists:retracted" in " ".join(r2.forbidden_present) or len(r2.forbidden_present) > 0


# ---------------------------------------------------------------------------
# test_negative_evidence_admissible_as_positive_attestation (required)
# ---------------------------------------------------------------------------


def test_negative_evidence_admissible_as_positive_attestation():
    """no_candidate_found attestation satisfies an exists(no_candidate_found) clause."""
    assertion = _make_assertion()
    attest_neg = _make_attestation_for(
        assertion,
        "no_candidate_found",
        payload={"search_scope": "fi.corpus.statutes", "bound": 1000},
    )
    policy = EvidenceGraphPredicate(
        predicate_id="test.negative",
        claim_kind="fi.v1.TEST",
        required=(exists("no_candidate_found"),),
    )
    graph = _build_graph([assertion], [attest_neg])
    ai, att_i = _make_indexes([assertion], [attest_neg])
    profile = StrictProfile(name="test")
    subject = ArtifactRef(
        artifact_type="assertion",
        artifact_id=assertion.assertion_id,
        content_hash=assertion.assertion_id,
    )
    result = authorize(subject=subject, profile=profile, policy=policy,
                       graph=graph, assertion_index=ai, attestation_index=att_i,
                       at=datetime.now(tz=timezone.utc))
    assert result.authorized is True


# ---------------------------------------------------------------------------
# query_retraction_taint
# ---------------------------------------------------------------------------


def test_retraction_taint_query_finds_retracted_assertions():
    assertion = _make_assertion()
    attest_retracted = _make_attestation_for(assertion, "retracted")

    builder = GraphBuilder(attestation_kind_registry_hash_val=_reg_hash())
    ref = builder.add_assertion(assertion)
    builder.add_attestation(attest_retracted)
    # Add consumed_by_build edge
    edge = GraphEdge(
        edge_id=_sha256(f"consumed:{assertion.assertion_id}:build1"),
        edge_type="consumed_by_build",
        src_node_id=assertion.assertion_id,
        dst_node_id="build1",
        payload={"build_id": "build1"},
    )
    builder.add_edge(edge)
    graph = builder.finalize()

    att_i = {attest_retracted.attestation_id: attest_retracted}
    findings = query_retraction_taint(graph, ("build1",), att_i)
    assert len(findings) == 1
    assert findings[0].build_id == "build1"
    assert findings[0].retracted_assertion_id == assertion.assertion_id


def test_retraction_taint_empty_when_no_retraction():
    assertion = _make_assertion()
    attest_span = _make_attestation_for(assertion, "span_verified")
    graph = _build_graph([assertion], [attest_span])
    att_i = {attest_span.attestation_id: attest_span}
    findings = query_retraction_taint(graph, ("build1",), att_i)
    assert len(findings) == 0


@pytest.mark.parametrize("bad_build_id", (123, False, "", None))
def test_retraction_taint_rejects_coerced_build_ids(bad_build_id: object) -> None:
    """Malformed edge identifiers must not become taint evidence via ``str``."""
    assertion = _make_assertion()
    attest_retracted = _make_attestation_for(assertion, "retracted")
    builder = GraphBuilder(attestation_kind_registry_hash_val=_reg_hash())
    builder.add_assertion(assertion)
    builder.add_attestation(attest_retracted)
    builder.add_edge(
        GraphEdge(
            edge_id=_sha256(f"malformed-build-id:{bad_build_id!r}"),
            edge_type="consumed_by_build",
            src_node_id=assertion.assertion_id,
            dst_node_id="build1",
            payload={"build_id": bad_build_id},  # type: ignore[dict-item]
        )
    )
    graph = builder.finalize()

    with pytest.raises(
        ValueError,
        match=r"rule_id=evidence_kernel\.consumed_by_build_edge_payload",
    ):
        query_retraction_taint(
            graph,
            ("build1",),
            {attest_retracted.attestation_id: attest_retracted},
        )


def test_retraction_taint_rejects_missing_build_id() -> None:
    """A missing build id is an invalid edge, not an empty no-op query."""
    assertion = _make_assertion()
    attest_retracted = _make_attestation_for(assertion, "retracted")
    builder = GraphBuilder(attestation_kind_registry_hash_val=_reg_hash())
    builder.add_assertion(assertion)
    builder.add_attestation(attest_retracted)
    builder.add_edge(
        GraphEdge(
            edge_id=_sha256("missing-build-id"),
            edge_type="consumed_by_build",
            src_node_id=assertion.assertion_id,
            dst_node_id="build1",
            payload={},
        )
    )
    graph = builder.finalize()

    with pytest.raises(
        ValueError,
        match=r"rule_id=evidence_kernel\.consumed_by_build_edge_payload",
    ):
        query_retraction_taint(
            graph,
            ("build1",),
            {attest_retracted.attestation_id: attest_retracted},
        )


# ---------------------------------------------------------------------------
# AuthorizationResult fields
# ---------------------------------------------------------------------------


def test_nested_frozen_payload_and_index_are_one_snapshot() -> None:
    """Policy traversal and the evidence commitment share one graph population.

    Flat and nested payload filters see the same attestation.  The nested
    value is a FrozenDict.  An attestation supplied only on a side index
    cannot satisfy a policy over the empty graph that commitment hashes.
    """

    moment = datetime(2026, 11, 1, tzinfo=timezone.utc)
    subject = ArtifactRef(artifact_type="assertion", artifact_id="fixture-subject", content_hash="fixture-content")
    seed = ProvenanceAttestation(
        attestation_id="pending-id",
        attestation_kind="reviewed",
        subject=subject,
        materials=(),
        producer=_make_producer("fixture-reviewer", "script"),
        produced_at=moment,
        payload={"detail": {"verdict": "accept"}, "flat_verdict": "accept"},
    )
    attestation = replace(
        seed,
        attestation_id=hashlib.sha256(
            attestation_canonical_payload(seed).encode("utf-8")
        ).hexdigest(),
    )
    assert type(attestation.payload["detail"]).__name__ == "FrozenDict"
    assert attestation.payload["detail"]["verdict"] == "accept"

    builder = GraphBuilder(attestation_kind_registry_hash_val=_reg_hash())
    builder.add_attestation(attestation)
    graph = builder.finalize()
    derived_index = {attestation.attestation_id: attestation}
    profile = StrictProfile(name="synthetic-policy-probe")
    empty_graph = GraphBuilder(attestation_kind_registry_hash_val=_reg_hash()).finalize()

    def evaluate(expr: PolicyExpr, *, selected_graph: ProvenanceGraph, index: dict):
        return authorize(
            subject,
            profile,
            EvidenceGraphPredicate(predicate_id="fixture-policy", claim_kind="fixture-claim", required=(expr,)),
            selected_graph,
            assertion_index={},
            attestation_index=index,
            at=moment,
        )

    flat = evaluate(
        exists("reviewed", flat_verdict="accept"),
        selected_graph=graph,
        index=derived_index,
    )
    nested = evaluate(
        exists("reviewed", **{"detail.verdict": "accept"}),
        selected_graph=graph,
        index=derived_index,
    )
    flat_count = evaluate(
        count_distinct_at_least("reviewed", "flat_verdict", 1),
        selected_graph=graph,
        index=derived_index,
    )
    nested_count = evaluate(
        count_distinct_at_least("reviewed", "detail.verdict", 1),
        selected_graph=graph,
        index=derived_index,
    )
    assert flat.authorized is True
    assert nested.authorized is True
    assert flat_count.authorized is True
    assert nested_count.authorized is True
    assert flat.evidence_bundle_hash == nested.evidence_bundle_hash

    empty = evaluate(exists("reviewed"), selected_graph=empty_graph, index={})
    assert empty.authorized is False
    with pytest.raises(ValueError, match=EVIDENCE_KERNEL_SNAPSHOT_RULE_ID):
        evaluate(
            exists("reviewed"),
            selected_graph=empty_graph,
            index=derived_index,
        )
    assert empty.evidence_bundle_hash != flat.evidence_bundle_hash


def test_index_payload_that_graph_node_does_not_commit_is_rejected() -> None:
    """A reused attestation id with a different payload is not that node."""

    moment = datetime(2026, 11, 1, tzinfo=timezone.utc)
    subject = ArtifactRef(artifact_type="assertion", artifact_id="fixture-subject", content_hash="fixture-content")
    committed = _reviewed_attestation(subject, moment, verdict="accept")
    builder = GraphBuilder(attestation_kind_registry_hash_val=_reg_hash())
    builder.add_attestation(committed)
    graph = builder.finalize()
    swapped = replace(
        committed,
        payload={"detail": {"verdict": "reject"}, "flat_verdict": "reject"},
    )
    assert swapped.attestation_id == committed.attestation_id
    with pytest.raises(ValueError, match=EVIDENCE_KERNEL_SNAPSHOT_RULE_ID):
        authorize(
            subject,
            StrictProfile(name="synthetic-policy-probe"),
            EvidenceGraphPredicate(
                predicate_id="fixture-policy",
                claim_kind="fixture-claim",
                required=(exists("reviewed", flat_verdict="reject"),),
            ),
            graph,
            assertion_index={},
            attestation_index={swapped.attestation_id: swapped},
            at=moment,
        )


def test_omitted_attestation_cannot_satisfy_absence() -> None:
    """Dropping a graph attestation from the index is not a searched absence."""

    moment = datetime(2026, 11, 1, tzinfo=timezone.utc)
    subject = ArtifactRef(artifact_type="assertion", artifact_id="fixture-subject", content_hash="fixture-content")
    attestation = _reviewed_attestation(subject, moment, verdict="accept")
    builder = GraphBuilder(attestation_kind_registry_hash_val=_reg_hash())
    builder.add_attestation(attestation)
    graph = builder.finalize()
    with pytest.raises(ValueError, match=EVIDENCE_KERNEL_SNAPSHOT_RULE_ID):
        authorize(
            subject,
            StrictProfile(name="synthetic-policy-probe"),
            EvidenceGraphPredicate(predicate_id="fixture-policy", claim_kind="fixture-claim", required=(none("reviewed"),)),
            graph,
            assertion_index={},
            attestation_index={},
            at=moment,
        )


def _reviewed_attestation(
    subject: ArtifactRef,
    moment: datetime,
    *,
    verdict: str,
) -> ProvenanceAttestation:
    seed = ProvenanceAttestation(
        attestation_id="pending-id",
        attestation_kind="reviewed",
        subject=subject,
        materials=(),
        producer=_make_producer("fixture-reviewer", "script"),
        produced_at=moment,
        payload={"detail": {"verdict": verdict}, "flat_verdict": verdict},
    )
    return replace(
        seed,
        attestation_id=hashlib.sha256(
            attestation_canonical_payload(seed).encode("utf-8")
        ).hexdigest(),
    )


def _assertion_subject(assertion: ProvenanceAssertion) -> ArtifactRef:
    return ArtifactRef(
        artifact_type="assertion",
        artifact_id=assertion.assertion_id,
        content_hash=assertion.assertion_id,
    )


def _authorize_exists(
    subject: ArtifactRef,
    graph: ProvenanceGraph,
    assertions: list[ProvenanceAssertion],
    attestations: list[ProvenanceAttestation],
) -> bool:
    """Policy satisfaction for one reviewed-exists clause. Not a mutation permit."""
    result = authorize(
        subject=subject,
        profile=StrictProfile(name="synthetic-subject-match"),
        policy=EvidenceGraphPredicate(
            predicate_id="fixture-subject-match",
            claim_kind="fixture-claim",
            required=(exists("reviewed"),),
        ),
        graph=graph,
        assertion_index={item.assertion_id: item for item in assertions},
        attestation_index={item.attestation_id: item for item in attestations},
        at=datetime(2026, 11, 1, tzinfo=timezone.utc),
    )
    return result.authorized


def test_exists_requires_committed_content_hash_and_artifact_type() -> None:
    """Same artifact id does not satisfy exists for another hash or type.

    The attestation that really committed the queried reference still does,
    including when that reference is not the assertion node's own hash.
    A different artifact id stays unsatisfied.
    """

    moment = datetime(2026, 11, 1, tzinfo=timezone.utc)
    assertion = _make_assertion(kind="fi.v1.SUBJECT")
    other = _make_assertion(kind="fi.v1.OTHER")
    committed = _assertion_subject(assertion)
    attestation = _reviewed_attestation(committed, moment, verdict="accept")
    graph = _build_graph([assertion], [attestation])
    assert _authorize_exists(committed, graph, [assertion], [attestation]) is True
    assert (
        _authorize_exists(
            replace(committed, content_hash="different-revision"),
            graph,
            [assertion],
            [attestation],
        )
        is False
    )
    assert (
        _authorize_exists(
            replace(committed, artifact_type="build"),
            graph,
            [assertion],
            [attestation],
        )
        is False
    )
    assert (
        _authorize_exists(
            _assertion_subject(other),
            graph,
            [assertion],
            [attestation],
        )
        is False
    )

    revised = replace(committed, content_hash="different-revision")
    revised_attestation = _reviewed_attestation(revised, moment, verdict="accept")
    revised_graph = _build_graph([assertion], [revised_attestation])
    assert (
        _authorize_exists(revised, revised_graph, [assertion], [revised_attestation])
        is True
    )
    assert (
        _authorize_exists(committed, revised_graph, [assertion], [revised_attestation])
        is False
    )


def test_exists_rejects_edge_whose_attestation_subject_differs() -> None:
    """A reviews edge does not select an attestation committed to another subject.

    The subject that attestation actually committed still satisfies exists.
    """

    moment = datetime(2026, 11, 1, tzinfo=timezone.utc)
    first = _make_assertion(kind="fi.v1.FIRST")
    second = _make_assertion(kind="fi.v1.SECOND")
    subject = _assertion_subject(first)
    other_subject = _assertion_subject(second)
    attestation = _reviewed_attestation(other_subject, moment, verdict="accept")
    builder = GraphBuilder(attestation_kind_registry_hash_val=_reg_hash())
    builder.add_assertion(first)
    builder.add_assertion(second)
    builder.add_attestation(attestation)
    builder.add_edge(
        GraphEdge(
            edge_id="audit-edge",
            edge_type="reviews",
            src_node_id=first.assertion_id,
            dst_node_id=attestation.attestation_id,
            payload={},
        )
    )
    graph = builder.finalize()
    population = [first, second]
    attestations = [attestation]
    assert _authorize_exists(subject, graph, population, attestations) is False
    assert _authorize_exists(other_subject, graph, population, attestations) is True

    about_subject = _reviewed_attestation(subject, moment, verdict="accept")
    matched = GraphBuilder(attestation_kind_registry_hash_val=_reg_hash())
    matched.add_assertion(first)
    matched.add_attestation(about_subject)
    matched.add_edge(
        GraphEdge(
            edge_id="audit-edge-matched",
            edge_type="reviews",
            src_node_id=first.assertion_id,
            dst_node_id=about_subject.attestation_id,
            payload={},
        )
    )
    matched_graph = matched.finalize()
    assert (
        _authorize_exists(subject, matched_graph, [first], [about_subject]) is True
    )


def test_exists_accepts_external_artifact_subject_attestation_committed() -> None:
    """An attestation may name an artifact that is not a local assertion node."""

    moment = datetime(2026, 11, 1, tzinfo=timezone.utc)
    external = ArtifactRef(artifact_type="build", artifact_id="external-build", content_hash="external-content")
    attestation = _reviewed_attestation(external, moment, verdict="accept")
    builder = GraphBuilder(attestation_kind_registry_hash_val=_reg_hash())
    builder.add_attestation(attestation)
    graph = builder.finalize()
    assert not any(node.node_type == "assertion" for node in graph.nodes)
    assert _authorize_exists(external, graph, [], [attestation]) is True
    assert (
        _authorize_exists(
            replace(external, content_hash="different-revision"),
            graph,
            [],
            [attestation],
        )
        is False
    )
    assert (
        _authorize_exists(
            replace(external, artifact_type="assertion"),
            graph,
            [],
            [attestation],
        )
        is False
    )


def test_authorize_refuses_snapshot_hash_from_another_graph() -> None:
    """A caller-supplied root is not evaluated, even when the policy would pass.

    An honest graph, including one with no nodes, still evaluates under its
    own hash. Satisfaction of that evaluation is not a mutation permit.
    """

    assertion = _make_assertion()
    attestation = _make_attestation_for(assertion, "reviewed")
    honest = _build_graph([assertion], [])
    other = _build_graph([assertion], [attestation])
    assert honest.snapshot_hash != other.snapshot_hash
    stale = replace(honest, snapshot_hash=other.snapshot_hash)
    subject = _assertion_subject(assertion)
    absence = EvidenceGraphPredicate(
        predicate_id="fixture-snapshot-root",
        claim_kind="fi.v1.TEST",
        required=(none("reviewed"),),
    )
    at = datetime(2026, 11, 1, tzinfo=timezone.utc)
    with pytest.raises(
        ValueError,
        match=(
            r"snapshot_hash is not the hash of this graph;.*"
            rf"rule_id={EVIDENCE_KERNEL_SNAPSHOT_RULE_ID}"
        ),
    ):
        authorize(
            subject=subject,
            profile=StrictProfile(name="synthetic-snapshot-root"),
            policy=absence,
            graph=stale,
            assertion_index={assertion.assertion_id: assertion},
            attestation_index={},
            at=at,
        )
    evaluated = authorize(
        subject=subject,
        profile=StrictProfile(name="synthetic-snapshot-root"),
        policy=absence,
        graph=honest,
        assertion_index={assertion.assertion_id: assertion},
        attestation_index={},
        at=at,
    )
    assert evaluated.authorized is True
    assert honest.snapshot_hash == _build_graph([assertion], []).snapshot_hash

    empty = GraphBuilder(attestation_kind_registry_hash_val=_reg_hash()).finalize()
    empty_result = authorize(
        subject=subject,
        profile=StrictProfile(name="synthetic-snapshot-root"),
        policy=EvidenceGraphPredicate(
            predicate_id="fixture-empty-graph",
            claim_kind="fixture-claim",
            required=(exists("reviewed"),),
        ),
        graph=empty,
        assertion_index={},
        attestation_index={},
        at=at,
    )
    assert empty_result.authorized is False


def test_authorization_result_has_evidence_bundle_hash():
    assertion = _make_assertion()
    attest = _make_attestation_for(assertion, "span_verified")
    policy = EvidenceGraphPredicate(
        predicate_id="test.p1",
        claim_kind="fi.v1.TEST",
        required=(exists("span_verified"),),
    )
    graph = _build_graph([assertion], [attest])
    ai, att_i = _make_indexes([assertion], [attest])
    profile = StrictProfile(name="test")
    subject = ArtifactRef(
        artifact_type="assertion",
        artifact_id=assertion.assertion_id,
        content_hash=assertion.assertion_id,
    )
    result = authorize(subject=subject, profile=profile, policy=policy,
                       graph=graph, assertion_index=ai, attestation_index=att_i,
                       at=datetime.now(tz=timezone.utc))
    assert isinstance(result.evidence_bundle_hash, str)
    assert len(result.evidence_bundle_hash) == 64  # sha256 hex


def test_authorization_result_policy_id_and_profile_name():
    assertion = _make_assertion()
    policy = EvidenceGraphPredicate(
        predicate_id="fi.v1.INLINE_STATUTE_RESOLUTION.strict",
        claim_kind="fi.v1.INLINE_STATUTE_RESOLUTION",
        required=(exists("span_verified"),),
    )
    graph = _build_graph([assertion], [])
    ai, att_i = _make_indexes([assertion], [])
    profile = StrictProfile(name="fi_strict")
    subject = ArtifactRef(
        artifact_type="assertion",
        artifact_id=assertion.assertion_id,
        content_hash=assertion.assertion_id,
    )
    result = authorize(subject=subject, profile=profile, policy=policy,
                       graph=graph, assertion_index=ai, attestation_index=att_i,
                       at=datetime.now(tz=timezone.utc))
    assert result.policy_id == "fi.v1.INLINE_STATUTE_RESOLUTION.strict"
    assert result.profile_name == "fi_strict"


# ---------------------------------------------------------------------------
# test_profile_tag_enum_deleted (required)
# ---------------------------------------------------------------------------


def test_profile_tag_enum_deleted():
    """The deprecated profile enum has no public ``ProfileTag`` alias."""
    from lawvm.core.manual_claims import primitive

    pt = primitive._ProfileTagDeprecated
    assert not hasattr(primitive, "ProfileTag")
    assert pt.DETERMINISTIC_ONLY.value == "deterministic_only"


def test_profile_tag_not_in_new_init_direct_import():
    """ProfileTag should NOT be in the direct imports of manual_claims __init__."""
    import lawvm.core.manual_claims as mc
    # ProfileTag should not be directly exported
    assert "ProfileTag" not in mc.__all__


def test_internal_profile_tag_compat_imports_do_not_warn():
    """Legacy internals use the private transition enum, not the public warning alias."""
    import importlib
    import warnings

    module_names = (
        "lawvm.core.manual_claims.storage",
        "lawvm.tools.build_index_db",
        "lawvm.tools.cmd_propose_claims",
        "lawvm.tools.cmd_validate_claims",
        "lawvm.tools.export_fi_refs",
    )
    # ``importlib.reload`` re-executes each module in its EXISTING namespace,
    # replacing that module's class/enum objects in place. Any already-imported
    # test module that did ``from <mod> import X`` keeps the pre-reload ``X``
    # while the live module now holds a fresh, non-identical ``X`` — a
    # duplicate-class / enum-identity leak that fails unrelated tests co-located
    # on the same worker (e.g. tests/test_fi_export_parity.py's repealedBy
    # candidate identity checks, which reference export_fi_refs enums). This
    # check only needs to observe that reloading emits no DeprecationWarning, so
    # snapshot each module namespace and restore it afterwards, leaving no
    # duplicated objects behind for the rest of the process.
    snapshots: list[tuple[Any, dict[str, Any]]] = []
    try:
        with warnings.catch_warnings():
            warnings.simplefilter("error", DeprecationWarning)
            for module_name in module_names:
                module = importlib.import_module(module_name)
                snapshots.append((module, dict(module.__dict__)))
                importlib.reload(module)
    finally:
        for module, snapshot in snapshots:
            module.__dict__.clear()
            module.__dict__.update(snapshot)


def test_json_alias_is_constrained_recursive_type_not_object() -> None:
    # Static checker waist: JsonValue is intentionally typing.Any because ty
    # collapses recursive JSON aliases (astral-sh/ty#3699). Runtime shape stays
    # gated by canonical_json._reject_non_canonical — not by the old
    # ``Json = object`` annotation escape hatch.
    assert Json is not object
    from lawvm.substrate import canonical_json as cj

    assert cj.JsonValue is Json
    # Runtime gate still rejects non-canonical values.
    with pytest.raises(cj.CanonicalJsonError, match="float is forbidden"):
        cj.canonical_json_bytes({"bad": 1.5})
