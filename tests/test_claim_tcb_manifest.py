"""Guard-liveness for claim-specific TCB / common-cause manifests.

Pins the neutral operation-account producer + ordinary checker pair: shared
canonicalization is ``shared_common_cause``, so agreeing wrong roots cannot be
treated as independent corroboration.  Evidence only — never mutation authority.
"""

import hashlib
from collections.abc import Mapping

from lawvm.core.claim_tcb import (
    OPERATION_ACCOUNT_CHECKER_MODULE,
    OPERATION_ACCOUNT_CLAIM_ID,
    OPERATION_ACCOUNT_PRODUCER_MODULE,
    SHARED_CANONICAL_JSON_MODULE,
    SHARED_SEMANTIC_HASH_SYMBOL,
    ClaimTcbComponent,
    ClaimTcbManifest,
    CommonCauseEdge,
    ComponentTrustClass,
    DiversityStatus,
    attach_claim_tcb_evidence,
    independent_corroboration_allowed,
    producer_checker_common_cause_edges,
)
from lawvm.substrate.canonical_json import canonical_json_bytes
from lawvm.substrate.roots import leaf_hash


def _corrupt_shared_root(payload: Mapping[str, object], *, salt: str) -> str:
    """Simulate a shared canonicalizer/hash bug both producer and checker use.

    Real ``canonical_json`` / ``semantic_hash`` stay untouched; both sides of
    the ordinary pair are modeled as calling the same corrupted routine.
    """

    body = canonical_json_bytes(dict(payload)) + salt.encode("utf-8")
    return "sha256:" + hashlib.sha256(body).hexdigest()


def test_operation_account_tcb_marks_shared_canonicalizer_common_cause() -> None:
    from lawvm.core.operation_account_checker import (
        operation_account_claim_tcb_manifest,
    )

    manifest = operation_account_claim_tcb_manifest()

    assert manifest.authorizes_mutation is False
    assert manifest.claim_id == OPERATION_ACCOUNT_CLAIM_ID
    assert OPERATION_ACCOUNT_PRODUCER_MODULE in manifest.producer_module_ids
    assert OPERATION_ACCOUNT_CHECKER_MODULE in manifest.checker_module_ids
    assert SHARED_CANONICAL_JSON_MODULE in manifest.trusted_codec_ids
    assert SHARED_SEMANTIC_HASH_SYMBOL in manifest.trusted_hash_ids
    assert manifest.diversity_status is DiversityStatus.NONE

    by_id = {item.component_id: item for item in manifest.components}
    assert (
        by_id["shared.canonical_json"].trust_class
        is ComponentTrustClass.SHARED_COMMON_CAUSE
    )
    assert (
        by_id["shared.semantic_hash"].trust_class
        is ComponentTrustClass.SHARED_COMMON_CAUSE
    )

    bridging = producer_checker_common_cause_edges(manifest)
    assert bridging
    assert {edge.shared_dependency_id for edge in bridging} >= {
        "shared.canonical_json",
        "shared.semantic_hash",
    }
    assert independent_corroboration_allowed(manifest) is False


def test_corrupt_shared_canonicalizer_agreement_is_not_independent_corroboration() -> None:
    """Guard-liveness: producer + ordinary checker agree on a wrong root.

    Agreement through a shared corrupted hasher must not flip the TCB account
    into independent corroboration.
    """

    from lawvm.core.operation_account_checker import (
        operation_account_claim_tcb_manifest,
    )

    manifest = operation_account_claim_tcb_manifest()
    payload = {
        "schema": "lawvm.operation_account.neutral_transition.fixture",
        "account": "synthetic-wrong-root-victim",
    }
    # Both sides call the same corrupted shared routine (common cause).
    producer_root = _corrupt_shared_root(payload, salt="corrupt-canonicalizer-v0")
    checker_root = _corrupt_shared_root(payload, salt="corrupt-canonicalizer-v0")
    assert producer_root == checker_root
    # Honest hash differs — the corruption is load-bearing.
    honest = "sha256:" + hashlib.sha256(canonical_json_bytes(payload)).hexdigest()
    assert producer_root != honest

    assert producer_checker_common_cause_edges(manifest)
    assert independent_corroboration_allowed(manifest) is False

    attachment = attach_claim_tcb_evidence(manifest)
    assert attachment.authorizes_mutation is False
    assert attachment.tcb_manifest_root == manifest.manifest_root
    assert attachment.claim_id == OPERATION_ACCOUNT_CLAIM_ID


def test_diverse_pair_without_common_cause_may_count_as_independent() -> None:
    producer = ClaimTcbComponent(
        component_id="producer.demo",
        module_id="lawvm.core.demo_producer",
        trust_class=ComponentTrustClass.TRUSTED,
        role="producer",
    )
    diverse_checker = ClaimTcbComponent(
        component_id="checker.demo_diverse",
        module_id="lawvm.external.demo_diverse_checker",
        trust_class=ComponentTrustClass.DIVERSE,
        role="diverse_checker",
    )
    outside = ClaimTcbComponent(
        component_id="outside.runtime",
        module_id="cpython.runtime",
        trust_class=ComponentTrustClass.OUTSIDE_CLAIM,
        role="outside_claim",
    )
    manifest = ClaimTcbManifest(
        claim_id="lawvm.demo.claim.internal.v0",
        claim_predicate="demo predicate with a diverse checker cut",
        components=(producer, diverse_checker, outside),
        common_cause_edges=(),
        trusted_codec_ids=(),
        trusted_hash_ids=(),
        producer_module_ids=(producer.module_id,),
        checker_module_ids=(diverse_checker.module_id,),
        shared_dependency_ids=(),
        outside_claim_component_ids=(outside.component_id,),
        diversity_status=DiversityStatus.FULL,
        premise_id_ref="lawvm.demo.claim.internal.v0",
        premise_digest=leaf_hash("claim_tcb_test_premise", {"id": "demo"}),
    )
    assert independent_corroboration_allowed(manifest) is True
    # Introducing a shared-canonicalizer edge defeats independence.
    blocked = ClaimTcbManifest(
        claim_id=manifest.claim_id,
        claim_predicate=manifest.claim_predicate,
        components=(
            producer,
            diverse_checker,
            outside,
            ClaimTcbComponent(
                component_id="shared.canonical_json",
                module_id=SHARED_CANONICAL_JSON_MODULE,
                trust_class=ComponentTrustClass.SHARED_COMMON_CAUSE,
                role="shared_codec",
            ),
        ),
        common_cause_edges=(
            CommonCauseEdge(
                left_component_id=producer.component_id,
                right_component_id=diverse_checker.component_id,
                shared_dependency_id="shared.canonical_json",
                reason="still shares canonical_json despite diverse checker label",
            ),
        ),
        trusted_codec_ids=(SHARED_CANONICAL_JSON_MODULE,),
        trusted_hash_ids=(),
        producer_module_ids=manifest.producer_module_ids,
        checker_module_ids=manifest.checker_module_ids,
        shared_dependency_ids=("shared.canonical_json",),
        outside_claim_component_ids=manifest.outside_claim_component_ids,
        diversity_status=DiversityStatus.PARTIAL,
        premise_id_ref=manifest.premise_id_ref,
        premise_digest=manifest.premise_digest,
    )
    assert independent_corroboration_allowed(blocked) is False
