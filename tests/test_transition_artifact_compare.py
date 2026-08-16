"""Complete-account parity tests for transition artifact shadows."""

from __future__ import annotations

from dataclasses import replace
import hashlib
from typing import Any, cast

import pytest

from lawvm.core.transition_artifact import ReplayTransitionArtifactV0
from lawvm.core.transition_artifact_compare import (
    TransitionArtifactComparison,
    TransitionArtifactMismatch,
    compare_transition_artifacts,
)


def _root(label: str) -> str:
    return f"sha256:{hashlib.sha256(label.encode()).hexdigest()}"


def _artifact() -> ReplayTransitionArtifactV0:
    return ReplayTransitionArtifactV0(
        transition_ref="fi:2017/320:step-4",
        checkpoint_ref="fi:2017/320:checkpoint-4",
        atomic_group_ref="fi:2017/320:group-4",
        pre_state_root=_root("before"),
        post_state_root=_root("after"),
        operation_root=_root("operations"),
        apply_policy_root=_root("policy"),
        profile_root=_root("profile"),
        implementation_root=_root("implementation"),
        receipt_root=_root("receipts"),
        audit_root=_root("audits"),
        migration_root=_root("migration"),
        lineage_root=_root("lineage"),
        temporal_root=_root("temporal"),
        evidence_root=_root("evidence"),
        residual_root=_root("residual"),
        finding_root=_root("findings"),
        coverage_root=_root("coverage"),
        dependency_refs=(_root("source"),),
    )


def test_transition_artifact_comparator_accepts_exact_roundtrip() -> None:
    artifact = _artifact()
    comparison = compare_transition_artifacts(
        artifact,
        ReplayTransitionArtifactV0.from_bytes(artifact.canonical_bytes()),
    )

    assert comparison.equivalent is True
    assert comparison.mismatches == ()


def test_transition_artifact_comparator_reports_all_changed_planes() -> None:
    expected = _artifact()
    actual = replace(
        expected,
        post_state_root=_root("different-after"),
        receipt_root=_root("different-receipts"),
        finding_root=_root("different-findings"),
        dependency_refs=(_root("another-source"),),
    )

    comparison = compare_transition_artifacts(expected, actual)

    assert comparison.equivalent is False
    assert tuple(item.field for item in comparison.mismatches) == (
        "post_state_root",
        "receipt_root",
        "finding_root",
        "dependency_refs",
    )
    assert comparison.mismatches[0].expected == expected.post_state_root
    assert comparison.mismatches[0].actual == actual.post_state_root


def test_transition_comparison_carriers_reject_positional_semantics() -> None:
    mismatch = TransitionArtifactMismatch(
        field="post_state_root",
        expected=_root("before"),
        actual=_root("after"),
    )
    comparison = TransitionArtifactComparison(
        equivalent=False,
        mismatches=(mismatch,),
    )

    assert not hasattr(TransitionArtifactMismatch, "__match_args__")
    assert not hasattr(TransitionArtifactComparison, "__match_args__")
    assert not hasattr(mismatch, "__dict__")
    assert not hasattr(comparison, "__dict__")
    with pytest.raises(TypeError):
        cast(Any, TransitionArtifactMismatch)("post_state_root", "before", "after")
    with pytest.raises(TypeError):
        cast(Any, TransitionArtifactComparison)(False, (mismatch,))
