"""signed_by does not authorize from unverified key metadata."""

import hashlib
from dataclasses import replace
from datetime import datetime, timezone

from lawvm.core.compile_result import StrictProfile
from lawvm.core.evidence_kernel import authorize
from lawvm.core.evidence_policy import EvidenceGraphPredicate, PolicyExpr
from lawvm.core.provenance_graph import (
    ArtifactRef,
    GraphBuilder,
    Producer,
    ProvenanceAttestation,
    Signature,
    attestation_canonical_payload,
    attestation_kind_registry_hash,
)


def _attestation(signature: Signature | None) -> ProvenanceAttestation:
    subject = ArtifactRef(artifact_type="assertion", artifact_id="r7-subject", content_hash="r7-subject")
    stamp = datetime(2026, 11, 1, tzinfo=timezone.utc)
    base = ProvenanceAttestation(
        attestation_id="placeholder",
        attestation_kind="reviewed",
        subject=subject,
        materials=(),
        producer=Producer(producer_id="r7-producer", producer_kind="human", public_key=None, metadata={}),
        produced_at=stamp,
        payload={"verdict": "accept"},
        signature=signature,
    )
    digest = hashlib.sha256(attestation_canonical_payload(base).encode()).hexdigest()
    return replace(base, attestation_id=digest)


def _authorized(attestation: ProvenanceAttestation) -> bool:
    builder = GraphBuilder(attestation_kind_registry_hash())
    builder.add_attestation(attestation)
    graph = builder.finalize()
    policy = EvidenceGraphPredicate(
        predicate_id="signed-metadata",
        claim_kind="signed-claim",
        required=(PolicyExpr(op="signed_by", args={"keyring": "r7-key"}),),
    )
    result = authorize(
        attestation.subject,
        StrictProfile(name="signed-by-metadata"),
        policy,
        graph,
        assertion_index={},
        attestation_index={attestation.attestation_id: attestation},
        at=attestation.produced_at,
    )
    return result.authorized


def test_unverified_key_metadata_does_not_satisfy_signed_by() -> None:
    unsigned = _attestation(None)
    metadata = _attestation(Signature(algorithm="metadata-only", public_key="r7-key", signature_bytes=b"unverified"))
    assert _authorized(unsigned) is False
    assert _authorized(metadata) is False


def test_signed_by_still_rejects_a_missing_keyring() -> None:
    try:
        PolicyExpr(op="signed_by", args={})
    except ValueError as exc:
        assert "keyring" in str(exc)
        return
    raise AssertionError("signed_by without a keyring must fail loud")
