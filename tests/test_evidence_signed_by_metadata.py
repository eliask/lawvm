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
    subject = ArtifactRef("assertion", "r7-subject", "r7-subject")
    stamp = datetime(2026, 11, 1, tzinfo=timezone.utc)
    base = ProvenanceAttestation(
        attestation_id="placeholder",
        attestation_kind="reviewed",
        subject=subject,
        materials=(),
        producer=Producer("r7-producer", "human", None, {}),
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
        "signed-metadata",
        "signed-claim",
        required=(PolicyExpr("signed_by", {"keyring": "r7-key"}),),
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
    metadata = _attestation(Signature("metadata-only", "r7-key", b"unverified"))
    assert _authorized(unsigned) is False
    assert _authorized(metadata) is False


def test_signed_by_still_rejects_a_missing_keyring() -> None:
    try:
        PolicyExpr("signed_by", {})
    except ValueError as exc:
        assert "keyring" in str(exc)
        return
    raise AssertionError("signed_by without a keyring must fail loud")
