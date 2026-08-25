"""LP-4: injected UTC clock yields deterministic hash-affecting outputs."""

import hashlib
import importlib
from datetime import UTC, date, datetime
from pathlib import Path

import pytest

from lawvm.core.manual_claims.composer import derive_composition_decision
from lawvm.core.manual_claims.native import attest, submit_assertion
from lawvm.core.manual_claims.precedence import LayerPrecedenceRule, PrecedenceRegistry
from lawvm.core.manual_claims.primitive import (
    ClaimConfidence,
    ClaimLayer,
    ClaimScope,
    ClaimState,
    ClaimStatus,
    ManualCompilationClaim,
    Producer,
    ReviewStatus,
    SourceLocator,
    SourceWitnessType,
    ValidatorStatus,
    _ProfileTagDeprecated as ProfileTag,
)
from lawvm.core.manual_claims.storage import ClaimStore
from lawvm.core.pipeline_capture import CaptureStore
from lawvm.core.provenance_graph import (
    Interval,
    Producer as GraphProducer,
    ProvenanceAssertion,
    SourceRef,
    assertion_canonical_payload,
    _sha256,
)
from lawvm.core.provenance_graph_storage import GraphStore
from lawvm.core.semantic_stream_store import (
    SemanticStreamAppendRequest,
    SemanticStreamStore,
)
from lawvm.core.utc_clock import ObservedUtcInstant

importlib.import_module("lawvm.finland.claim_kinds")

_FIXED_NOW = datetime(2026, 8, 20, 14, 30, 45, 123456, tzinfo=UTC)
_OBSERVED_AT = ObservedUtcInstant(value=_FIXED_NOW)
_OTHER_OBSERVED_AT = ObservedUtcInstant(
    value=datetime(2026, 8, 21, 9, 0, 0, tzinfo=UTC)
)


def _fixed_clock() -> datetime:
    return _FIXED_NOW


def _semantic_append_event_hash(tmp_path: Path) -> str:
    store = SemanticStreamStore(tmp_path / "semantic.sqlite", clock=_fixed_clock)
    payload = b"lp4-clock-test"
    object_id = "sha256:" + hashlib.sha256(payload).hexdigest()
    reference = store.put_object(
        schema_id="lawvm.test.record.v1",
        object_id=object_id,
        payload=payload,
    )
    request = SemanticStreamAppendRequest(
        stream_id="test:lp4-clock",
        expected_head_hash=None,
        expected_generation=0,
        record=reference,
        idempotency_key="lp4-request",
        actor="tests",
    )
    receipt = store.append(request)
    return receipt.event_hash


def test_semantic_stream_event_hash_is_stable_with_fixed_clock(tmp_path: Path) -> None:
    first = _semantic_append_event_hash(tmp_path / "run-a")
    second = _semantic_append_event_hash(tmp_path / "run-b")
    assert first == second


def test_semantic_stream_event_hash_differs_for_different_instants(tmp_path: Path) -> None:
    store_a = SemanticStreamStore(
        tmp_path / "a.sqlite", clock=_OBSERVED_AT.as_clock()
    )
    store_b = SemanticStreamStore(
        tmp_path / "b.sqlite", clock=_OTHER_OBSERVED_AT.as_clock()
    )
    payload = b"lp4-clock-diff"
    object_id = "sha256:" + hashlib.sha256(payload).hexdigest()

    def _hash(store: SemanticStreamStore) -> str:
        reference = store.put_object(
            schema_id="lawvm.test.record.v1",
            object_id=object_id,
            payload=payload,
        )
        receipt = store.append(
            SemanticStreamAppendRequest(
                stream_id="test:lp4-clock-diff",
                expected_head_hash=None,
                expected_generation=0,
                record=reference,
                idempotency_key="lp4-diff",
                actor="tests",
            )
        )
        return receipt.event_hash

    assert _hash(store_a) != _hash(store_b)


def _graph_producer() -> GraphProducer:
    return GraphProducer(
        producer_id="lp4.test",
        producer_kind="human",
        public_key=None,
        metadata={},
    )


def _graph_assertion() -> ProvenanceAssertion:
    src = SourceRef(
        artifact_digest="a" * 64,
        structural_locator="chapter:1/section:2",
        bounded_quote_hash="b" * 64,
        normalization_policy_id="v1",
        byte_range=(0, 100),
    )
    temp = ProvenanceAssertion(
        assertion_id="__ph__",
        schema_version="v1",
        jurisdiction="fi",
        kind="fi.v1.INLINE_STATUTE_RESOLUTION",
        layer="extraction",
        scope={"statute_id": "555/2024"},
        target={"ref": "chapter:1/section:2"},
        value={"resolution": "laki 1/2024"},
        source_refs=(src,),
        dependency_refs=(),
        valid_at=Interval(start=date(2024, 1, 1)),
    )
    assertion_id = _sha256(assertion_canonical_payload(temp))
    return ProvenanceAssertion(
        assertion_id=assertion_id,
        schema_version="v1",
        jurisdiction="fi",
        kind="fi.v1.INLINE_STATUTE_RESOLUTION",
        layer="extraction",
        scope={"statute_id": "555/2024"},
        target={"ref": "chapter:1/section:2"},
        value={"resolution": "laki 1/2024"},
        source_refs=(src,),
        dependency_refs=(),
        valid_at=Interval(start=date(2024, 1, 1)),
    )


def test_attestation_id_is_stable_with_fixed_clock(tmp_path: Path) -> None:
    store = GraphStore(tmp_path / "provenance_graph")
    assertion = _graph_assertion()
    store.write_assertion(assertion)
    producer = _graph_producer()

    first = attest(
        store,
        assertion.assertion_id,
        "reviewed",
        {"accepted": True},
        producer,
        observed_at=_OBSERVED_AT,
    )
    second = attest(
        store,
        assertion.assertion_id,
        "reviewed",
        {"accepted": True},
        producer,
        observed_at=_OBSERVED_AT,
    )
    assert first == second


def test_attestation_id_differs_for_different_instants(tmp_path: Path) -> None:
    store = GraphStore(tmp_path / "provenance_graph")
    assertion = _graph_assertion()
    store.write_assertion(assertion)
    producer = _graph_producer()

    first = attest(
        store,
        assertion.assertion_id,
        "reviewed",
        {"accepted": True},
        producer,
        observed_at=_OBSERVED_AT,
    )
    second = attest(
        store,
        assertion.assertion_id,
        "reviewed",
        {"accepted": True},
        producer,
        observed_at=_OTHER_OBSERVED_AT,
    )
    assert first != second


def _inline_claim() -> ManualCompilationClaim:
    from lawvm.core.manual_claims.hashing import compute_claim_id

    partial = ManualCompilationClaim(
        claim_id="placeholder",
        schema_version="v2.2",
        jurisdiction="fi",
        claim_kind="fi.v1.INLINE_STATUTE_RESOLUTION",
        claim_layer=ClaimLayer.EXTRACTION,
        claim_scope=ClaimScope(
            statute_id="711/2022",
            provision_ref=None,
            valid_at_start=None,
            valid_at_end=None,
        ),
        target=(
            ("statute_id", "711/2022"),
            ("section_locator", "section:3"),
            ("mention_span", (100, 120)),
        ),
        value=(
            ("resolved_statute_id", "1234/2020"),
            ("citation_form", "lain 1234/2020"),
        ),
        source_witness_type=SourceWitnessType.OPERATOR_FILING,
        producer=Producer(
            producer_kind="operator",
            handle="test",
            model_id=None,
            timestamp=datetime(2026, 6, 4, 12, 0, 0, tzinfo=UTC),
            environment="test",
        ),
        cited_source_locator=SourceLocator(
            artifact_kind="finlex_akn",
            statute_id="711/2022",
            he_id=None,
            version_id=None,
        ),
        cited_source_span=(100, 120),
        cited_source_hash="a" * 64,
        dependency_fingerprint=(("target_hash", "abc123"),),
        valid_at=(date(2022, 1, 1), None),
        supersedes=(),
        supersession_delta_reason=None,
        disputes=(),
        requested_profiles=(ProfileTag.STRICT_WITH_ATTESTED_CLAIMS,),
        rationale="lp4 clock test",
    )
    claim_id = compute_claim_id(partial)
    return ManualCompilationClaim(
        claim_id=claim_id,
        schema_version=partial.schema_version,
        jurisdiction=partial.jurisdiction,
        claim_kind=partial.claim_kind,
        claim_layer=partial.claim_layer,
        claim_scope=partial.claim_scope,
        target=partial.target,
        value=partial.value,
        source_witness_type=partial.source_witness_type,
        producer=partial.producer,
        cited_source_locator=partial.cited_source_locator,
        cited_source_span=partial.cited_source_span,
        cited_source_hash=partial.cited_source_hash,
        dependency_fingerprint=partial.dependency_fingerprint,
        valid_at=partial.valid_at,
        supersedes=partial.supersedes,
        supersession_delta_reason=partial.supersession_delta_reason,
        disputes=partial.disputes,
        requested_profiles=partial.requested_profiles,
        rationale=partial.rationale,
    )


def test_composer_event_is_stable_with_fixed_clock() -> None:
    claim = _inline_claim()
    state = ClaimState(
        claim_id=claim.claim_id,
        claim_state_status=ClaimStatus.ACCEPTED,
        review_status=ReviewStatus.VERIFIED_MANUAL,
        validator_status=ValidatorStatus.SPAN_VERIFIED,
        claim_confidence=ClaimConfidence.HIGH,
        last_updated=datetime(2026, 6, 4, 12, 0, tzinfo=UTC),
    )
    registry = PrecedenceRegistry(
        rules=(
            LayerPrecedenceRule(
                layer="extraction",
                rule="validator_status=entailment_verified > span_verified",
                rationale="lp4",
            ),
        ),
        source_path="<test>",
    )

    _decision_a, event_a = derive_composition_decision(
        claim=claim,
        state=state,
        profile=ProfileTag.DETERMINISTIC_ONLY,
        build_id="build-lp4",
        precedence_registry=registry,
        observed_at=_OBSERVED_AT,
    )
    _decision_b, event_b = derive_composition_decision(
        claim=claim,
        state=state,
        profile=ProfileTag.DETERMINISTIC_ONLY,
        build_id="build-lp4",
        precedence_registry=registry,
        observed_at=_OBSERVED_AT,
    )

    assert event_a == event_b
    assert event_a.timestamp == _FIXED_NOW
    assert event_a.producer.timestamp == _FIXED_NOW


def test_claim_store_list_apis_return_sorted_ids(tmp_path: Path) -> None:
    from tests.test_fi_manual_claims_storage import _make_claim, _make_state

    store = ClaimStore(tmp_path / "mc")
    claim_b = _make_claim("712/2022")
    claim_a = _make_claim("711/2022")
    store.write_claim(claim_b)
    store.write_claim(claim_a)
    store.write_by_kind(claim_b)
    store.write_by_kind(claim_a)
    store.write_state(_make_state(claim_b.claim_id))
    store.write_state(_make_state(claim_a.claim_id))

    assert store.list_all_claim_ids() == tuple(sorted((claim_a.claim_id, claim_b.claim_id)))
    assert store.list_claims_by_kind("fi.v1.INLINE_STATUTE_RESOLUTION") == tuple(
        sorted((claim_a.claim_id, claim_b.claim_id))
    )
    assert store.list_state_ids() == tuple(sorted((claim_a.claim_id, claim_b.claim_id)))


def test_omit_observed_at_fails_closed_for_hash_affecting_apis(tmp_path: Path) -> None:
    """Missing observed_at/clock must TypeError — never silently read wall time."""
    from typing import Any, cast

    store = GraphStore(tmp_path / "provenance_graph")
    assertion = _graph_assertion()
    producer = _graph_producer()

    submit_fn = cast(Any, submit_assertion)
    attest_fn = cast(Any, attest)
    compose_fn = cast(Any, derive_composition_decision)
    capture_ctor = cast(Any, CaptureStore)
    stream_ctor = cast(Any, SemanticStreamStore)

    with pytest.raises(TypeError):
        submit_fn(store, assertion, producer)

    store.write_assertion(assertion)
    with pytest.raises(TypeError):
        attest_fn(
            store,
            assertion.assertion_id,
            "reviewed",
            {"accepted": True},
            producer,
        )

    claim = _inline_claim()
    state = ClaimState(
        claim_id=claim.claim_id,
        claim_state_status=ClaimStatus.ACCEPTED,
        review_status=ReviewStatus.VERIFIED_MANUAL,
        validator_status=ValidatorStatus.SPAN_VERIFIED,
        claim_confidence=ClaimConfidence.HIGH,
        last_updated=datetime(2026, 6, 4, 12, 0, tzinfo=UTC),
    )
    registry = PrecedenceRegistry(
        rules=(
            LayerPrecedenceRule(
                layer="extraction",
                rule="validator_status=entailment_verified > span_verified",
                rationale="lp4",
            ),
        ),
        source_path="<test>",
    )
    with pytest.raises(TypeError):
        compose_fn(
            claim=claim,
            state=state,
            profile=ProfileTag.DETERMINISTIC_ONLY,
            build_id="build-lp4",
            precedence_registry=registry,
        )

    with pytest.raises(TypeError):
        capture_ctor(str(tmp_path / "pipeline_gold.db"))

    with pytest.raises(TypeError):
        stream_ctor(tmp_path / "semantic.sqlite")


def test_semantic_core_utc_clock_has_no_wall_read() -> None:
    from pathlib import Path as P

    source = (P("src/lawvm/core/utc_clock.py")).read_text(encoding="utf-8")
    assert "datetime.now" not in source
    assert "resolve_clock" not in source
    assert "\ndef utc_now(" not in source
    assert "def utc_now()" not in source
