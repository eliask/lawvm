"""Guard-liveness tests for the public-claim evaluator waist."""

from __future__ import annotations

from collections.abc import Sequence
from types import SimpleNamespace
from typing import cast

import pytest

from lawvm.core.claim_surface_manifest import ClaimSpec, ClaimSurfaceManifest
from lawvm.core.public_claim_evaluation import (
    AtomicClaimKind,
    AtomicClaimResult,
    ClaimContext,
    ContextBinding,
    ContextKind,
    EvaluatorPolicyBinding,
    EvaluationVerdict,
    PublicClaimEvaluationError,
    PublicClaimLifecycleStatus,
    PublicClaimPolicy,
    PublicClaimRule,
    RootEqualityObservation,
    SourceAvailabilityObservation,
    SourceAvailabilityStatus,
    evaluate_artifact_integrity_fact,
    evaluate_claim,
    evaluate_manifest_root_fact,
    evaluate_source_availability_fact,
)
from lawvm.substrate.roots import leaf_hash


def _root(domain: str, value: str = "x") -> str:
    return leaf_hash(domain, value)


def test_evaluate_claim_rejects_lookalike_atomic_result_at_typed_waist() -> None:
    manifest = ClaimSurfaceManifest(
        (
            ClaimSpec(
                claim_id="lawvm.test.typed-boundary.v1",
                public_sentence="A typed evaluator result remains evidence only.",
            ),
        )
    )
    claim = manifest.claims[0]
    context = ClaimContext(
        ContextKind.SOURCE_BUNDLE,
        (ContextBinding("subject_root", _root("subject")),),
    )
    evaluator = EvaluatorPolicyBinding(
        AtomicClaimKind.ARTIFACT_INTEGRITY,
        "lawvm.test.integrity-evaluator:v1",
        _root("integrity-contract"),
    )
    policy = PublicClaimPolicy(
        policy_id="lawvm.test.policy:v1",
        trusted_evaluators=(evaluator,),
        rule_set_root=_root("rules"),
        claim_surface_manifest_root=manifest.manifest_root,
    )
    rule = PublicClaimRule(
        manifest_root=manifest.manifest_root,
        claim_id=claim.claim_id,
        claim_body_hash=claim.claim_body_hash,
        required_atoms=(AtomicClaimKind.ARTIFACT_INTEGRITY,),
    )
    lookalike = SimpleNamespace(
        context_id=context.context_id,
        atom=AtomicClaimKind.ARTIFACT_INTEGRITY,
        evaluator_id=evaluator.evaluator_id,
        evaluator_contract_root=evaluator.evaluator_contract_root,
        verdict=EvaluationVerdict.ESTABLISHED,
        result_id=_root("lookalike-result"),
        reason_codes=(),
        qualifiers=(),
    )

    with pytest.raises(
        PublicClaimEvaluationError,
        match="exact AtomicClaimResult carriers",
    ):
        evaluate_claim(
            manifest,
            context,
            policy,
            rule,
            cast(Sequence[AtomicClaimResult], (lookalike,)),
        )


def test_public_evaluator_helpers_reject_structural_lookalikes() -> None:
    manifest = ClaimSurfaceManifest(
        (
            ClaimSpec(
                claim_id="lawvm.test.typed-boundary.helpers.v1",
                public_sentence="Evaluator helper inputs are exact typed carriers.",
            ),
        )
    )
    claim = manifest.claims[0]
    context = ClaimContext(
        ContextKind.SOURCE_BUNDLE,
        (ContextBinding("subject_root", _root("subject")),),
    )
    evaluator = EvaluatorPolicyBinding(
        AtomicClaimKind.ARTIFACT_INTEGRITY,
        "lawvm.test.integrity-evaluator:v1",
        _root("integrity-contract"),
    )
    policy = PublicClaimPolicy(
        policy_id="lawvm.test.policy:v1",
        trusted_evaluators=(evaluator,),
        rule_set_root=_root("rules"),
        claim_surface_manifest_root=manifest.manifest_root,
    )
    rule = PublicClaimRule(
        manifest_root=manifest.manifest_root,
        claim_id=claim.claim_id,
        claim_body_hash=claim.claim_body_hash,
        required_atoms=(AtomicClaimKind.ARTIFACT_INTEGRITY,),
    )

    with pytest.raises(PublicClaimEvaluationError, match="exactly ClaimSurfaceManifest"):
        evaluate_claim(
            cast(
                ClaimSurfaceManifest,
                SimpleNamespace(manifest_root=manifest.manifest_root, claims=manifest.claims),
            ),
            context,
            policy,
            rule,
        )
    with pytest.raises(PublicClaimEvaluationError, match="exactly ClaimContext"):
        evaluate_claim(
            manifest,
            cast(
                ClaimContext,
                SimpleNamespace(context_id=context.context_id, kind=context.kind, has=context.has),
            ),
            policy,
            rule,
        )
    with pytest.raises(PublicClaimEvaluationError, match="exactly PublicClaimPolicy"):
        evaluate_claim(
            manifest,
            context,
            cast(
                PublicClaimPolicy,
                SimpleNamespace(
                    policy_root=policy.policy_root,
                    claim_surface_manifest_root=manifest.manifest_root,
                ),
            ),
            rule,
        )
    with pytest.raises(PublicClaimEvaluationError, match="exactly PublicClaimRule"):
        evaluate_claim(
            manifest,
            context,
            policy,
            cast(
                PublicClaimRule,
                SimpleNamespace(
                    manifest_root=manifest.manifest_root,
                    claim_id=claim.claim_id,
                    claim_body_hash=claim.claim_body_hash,
                ),
            ),
        )
    with pytest.raises(PublicClaimEvaluationError, match="PublicClaimLifecycleStatus"):
        evaluate_claim(
            manifest,
            context,
            policy,
            rule,
            lifecycle_status=cast(
                PublicClaimLifecycleStatus,
                SimpleNamespace(value="active"),
            ),
        )

    manifest_evaluator = EvaluatorPolicyBinding(
        AtomicClaimKind.CLAIM_SURFACE_MANIFEST_ROOT_BOUND,
        "lawvm.test.manifest-evaluator:v1",
        _root("manifest-contract"),
    )
    with pytest.raises(PublicClaimEvaluationError, match="exactly ClaimContext"):
        evaluate_manifest_root_fact(
            cast(
                ClaimContext,
                SimpleNamespace(context_id=context.context_id, get=context.get),
            ),
            manifest_evaluator,
            manifest,
            observed_root=manifest.manifest_root,
        )
    with pytest.raises(PublicClaimEvaluationError, match="exactly EvaluatorPolicyBinding"):
        evaluate_manifest_root_fact(
            context,
            cast(EvaluatorPolicyBinding, SimpleNamespace(atom=manifest_evaluator.atom)),
            manifest,
            observed_root=manifest.manifest_root,
        )
    with pytest.raises(PublicClaimEvaluationError, match="exactly ClaimSurfaceManifest"):
        evaluate_manifest_root_fact(
            context,
            manifest_evaluator,
            cast(
                ClaimSurfaceManifest,
                SimpleNamespace(manifest_root=manifest.manifest_root),
            ),
            observed_root=manifest.manifest_root,
        )

    availability_evaluator = EvaluatorPolicyBinding(
        AtomicClaimKind.SOURCE_BYTES_AVAILABLE,
        "lawvm.test.availability-evaluator:v1",
        _root("availability-contract"),
    )
    with pytest.raises(
        PublicClaimEvaluationError,
        match="exactly SourceAvailabilityObservation",
    ):
        evaluate_source_availability_fact(
            context,
            availability_evaluator,
            cast(
                SourceAvailabilityObservation,
                SimpleNamespace(
                    status=SourceAvailabilityStatus.AVAILABLE,
                    source_root=_root("source"),
                ),
            ),
        )

    with pytest.raises(PublicClaimEvaluationError, match="exactly RootEqualityObservation"):
        evaluate_artifact_integrity_fact(
            context,
            evaluator,
            cast(
                RootEqualityObservation,
                SimpleNamespace(
                    expected_root=_root("artifact"),
                    observed_root=_root("artifact"),
                ),
            ),
        )
