from __future__ import annotations

import hashlib
from dataclasses import replace
from typing import cast

import pytest

from lawvm.core.ir import IRNode
from lawvm.core.ir_helpers import structural_subtree_hash
from lawvm.core.transition_artifact import ReplayTransitionArtifactV0
from lawvm.core.transition_artifact import ReplayTransitionJournal
from lawvm.core.replay_contracts import (
    ReplayCheckpoint,
    ReplayCheckpointSignalOffsets,
)
from lawvm.core.semantic_types import IRNodeKind
from lawvm.finland.fi_fi_checkpoints import (
    FiFiCheckpointCapture,
    FiFiCheckpointResidual,
    FiFiFirstTransitionCheckpointCollector,
    FiFiOracleCheckpointRoots,
    FiFiReplayTransitionArtifactCollector,
    FiFiReplayTransitionArtifactResidual,
    FiFiTransitionAccountRoots,
    FiFiTransitionAccountRootResolution,
)


def _checkpoint_tree(text: str) -> IRNode:
    return IRNode(
        kind=IRNodeKind.SECTION,
        label="1",
        children=(IRNode(kind=IRNodeKind.CONTENT, text=text),),
    )


def _root(label: str) -> str:
    return f"sha256:{hashlib.sha256(label.encode()).hexdigest()}"


def _transition_account_roots() -> FiFiTransitionAccountRoots:
    return FiFiTransitionAccountRoots(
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


def _checkpoint_capture() -> FiFiCheckpointCapture:
    before = _checkpoint_tree("before")
    after = _checkpoint_tree("after")
    return FiFiCheckpointCapture(
        parent_id="2006/395",
        amendment_id="2007/1",
        step_index=0,
        replay_before_state_root=structural_subtree_hash(before),
        replay_after_state_root=structural_subtree_hash(after),
        oracle_before_state_root="oracle-before",
        oracle_after_state_root="oracle-after",
        oracle_manifestation_id="sha256:oracle-manifestation",
    )


def test_checkpoint_collector_captures_exact_oracle_roots_and_binds_transition() -> None:
    initial = _checkpoint_tree("old")
    after = _checkpoint_tree("replay after")
    captures: list[FiFiCheckpointCapture] = []
    residuals: list[FiFiCheckpointResidual] = []
    collector = FiFiFirstTransitionCheckpointCollector(
        parent_id="2006/395",
        initial_replay_state_root=structural_subtree_hash(initial),
        oracle_roots={
            "2007/1": FiFiOracleCheckpointRoots(
                amendment_id="2007/1",
                oracle_before_state_root=structural_subtree_hash(initial),
                oracle_after_state_root="oracle-after",
                oracle_manifestation_id="sha256:oracle-manifestation",
                oracle_version_tag="20070001",
            )
        },
        captures_out=captures,
        residuals_out=residuals,
    )

    collector(
        ReplayCheckpoint(
            parent_id="2006/395",
            amendment_id="2007/1",
            step_index=0,
            total_steps=1,
            serialize_text=lambda: "replay after",
            ir_snapshot=lambda: after,
        )
    )

    assert residuals == []
    assert len(captures) == 1
    capture = captures[0]
    assert capture.oracle_manifestation_id == "sha256:oracle-manifestation"
    capture_row = capture.to_dict()
    assert capture_row["step_index"] == 0
    assert capture_row["replay_authorized"] is False
    bound = capture.bind(
        operation_occurrence_id="fi-fi-operation:one",
        event_ids=("fi-fi-event:one",),
        operation_sequence=4,
    )
    witness = bound.prove()
    assert witness.sequence == 4
    assert witness.source_statute == "2007/1"
    assert witness.replay_before_state_root == witness.oracle_before_state_root
    assert witness.replay_after_state_root != witness.oracle_after_state_root


def test_checkpoint_collector_keeps_missing_pit_as_typed_residual() -> None:
    tree = _checkpoint_tree("state")
    captures: list[FiFiCheckpointCapture] = []
    residuals: list[FiFiCheckpointResidual] = []
    collector = FiFiFirstTransitionCheckpointCollector(
        parent_id="2006/395",
        initial_replay_state_root=structural_subtree_hash(tree),
        oracle_roots={},
        captures_out=captures,
        residuals_out=residuals,
    )

    collector(
        ReplayCheckpoint(
            parent_id="2006/395",
            amendment_id="2007/1",
            step_index=0,
            total_steps=1,
            serialize_text=lambda: "state",
            ir_snapshot=lambda: tree,
        )
    )

    assert captures == []
    assert len(residuals) == 1
    assert residuals[0].missing_proofs == (
        "oracle_checkpoint_roots",
        "oracle_manifestation",
    )
    residual_row = residuals[0].to_dict()
    assert residual_row["missing_proofs"] == [
        "oracle_checkpoint_roots",
        "oracle_manifestation",
    ]
    assert residual_row["replay_authorized"] is False


def test_checkpoint_collector_requires_authoritative_snapshot() -> None:
    tree = _checkpoint_tree("state")
    collector = FiFiFirstTransitionCheckpointCollector(
        parent_id="2006/395",
        initial_replay_state_root=structural_subtree_hash(tree),
        oracle_roots={},
        captures_out=[],
        residuals_out=[],
    )
    with pytest.raises(ValueError, match="ir_snapshot"):
        collector(
            ReplayCheckpoint(
                parent_id="2006/395",
                amendment_id="2007/1",
                step_index=0,
                total_steps=1,
                serialize_text=lambda: "state",
            )
        )


def test_checkpoint_capture_adapts_complete_inert_transition_artifact() -> None:
    capture = _checkpoint_capture()
    artifact = capture.to_transition_artifact(
        _transition_account_roots(),
        atomic_group_ref="fi-fi:2007/1",
    )

    assert artifact.transition_ref == capture.replay_transition_ref
    assert artifact.pre_state_root == (
        "sha256:" + capture.replay_before_state_root
    )
    assert artifact.post_state_root == (
        "sha256:" + capture.replay_after_state_root
    )
    assert artifact.transition_key.startswith("sha256:")
    assert artifact.complete_account_roots == (
        artifact.post_state_root,
        artifact.receipt_root,
        artifact.audit_root,
        artifact.migration_root,
        artifact.lineage_root,
        artifact.temporal_root,
        artifact.evidence_root,
        artifact.residual_root,
        artifact.finding_root,
        artifact.coverage_root,
    )
    assert capture.to_dict()["replay_authorized"] is False

    assert artifact.from_bytes(artifact.canonical_bytes()) == artifact


def test_checkpoint_replay_transition_identity_ignores_oracle_reroot() -> None:
    capture = _checkpoint_capture()
    rerooted = replace(
        capture,
        oracle_after_state_root="different-oracle-after",
        oracle_manifestation_id="sha256:other-manifestation",
    )

    assert capture.replay_transition_ref == rerooted.replay_transition_ref
    assert capture.transition_id != rerooted.transition_id


def test_checkpoint_transition_adapter_requires_all_canonical_roots() -> None:
    capture = _checkpoint_capture()
    with pytest.raises(ValueError, match="lowercase SHA-256 root"):
        replace(_transition_account_roots(), coverage_root="not-a-root")
    with pytest.raises(ValueError, match="sorted and unique"):
        replace(
            _transition_account_roots(),
            dependency_refs=("sha256:" + "f" * 64, "sha256:" + "0" * 64),
        )
    with pytest.raises(TypeError, match="exact FiFiTransitionAccountRoots"):
        capture.to_transition_artifact(cast(FiFiTransitionAccountRoots, object()))


def test_replay_transition_artifact_collector_emits_only_with_complete_roots() -> None:
    initial = _checkpoint_tree("before")
    after = _checkpoint_tree("after")
    artifacts: list[ReplayTransitionArtifactV0] = []
    residuals: list[FiFiReplayTransitionArtifactResidual] = []
    collector = FiFiReplayTransitionArtifactCollector(
        parent_id="2006/395",
        initial_replay_state_root=structural_subtree_hash(initial),
        account_root_provider=lambda _checkpoint: (
            FiFiTransitionAccountRootResolution.complete(_transition_account_roots())
        ),
        artifacts_out=artifacts,
        residuals_out=residuals,
    )

    collector(
        ReplayCheckpoint(
            parent_id="2006/395",
            amendment_id="2007/1",
            step_index=0,
            total_steps=1,
            serialize_text=lambda: "after",
            ir_snapshot=lambda: after,
            signal_offsets=ReplayCheckpointSignalOffsets(),
        )
    )

    assert residuals == []
    assert len(artifacts) == 1
    artifact = artifacts[0]
    assert artifact.pre_state_root == "sha256:" + structural_subtree_hash(initial)
    assert artifact.post_state_root == "sha256:" + structural_subtree_hash(after)
    assert artifact.transition_ref.startswith("fi-fi-replay-transition:")
    assert "replay_authorized" not in artifact.to_wire()


def test_transition_journal_joins_real_checkpoint_collector_outputs() -> None:
    initial = _checkpoint_tree("before")
    first_after = _checkpoint_tree("after one")
    second_after = _checkpoint_tree("after two")
    artifacts: list[ReplayTransitionArtifactV0] = []
    residuals: list[FiFiReplayTransitionArtifactResidual] = []
    collector = FiFiReplayTransitionArtifactCollector(
        parent_id="2006/395",
        initial_replay_state_root=structural_subtree_hash(initial),
        account_root_provider=lambda _checkpoint: (
            FiFiTransitionAccountRootResolution.complete(_transition_account_roots())
        ),
        artifacts_out=artifacts,
        residuals_out=residuals,
    )
    checkpoints = (
        ReplayCheckpoint(
            parent_id="2006/395",
            amendment_id="2007/1",
            step_index=0,
            total_steps=2,
            serialize_text=lambda: "after one",
            ir_snapshot=lambda: first_after,
            signal_offsets=ReplayCheckpointSignalOffsets(),
        ),
        ReplayCheckpoint(
            parent_id="2006/395",
            amendment_id="2007/2",
            step_index=1,
            total_steps=2,
            serialize_text=lambda: "after two",
            ir_snapshot=lambda: second_after,
            signal_offsets=ReplayCheckpointSignalOffsets(),
        ),
    )
    collector(checkpoints[0])
    collector(checkpoints[1])

    assert residuals == []
    journal = ReplayTransitionJournal.from_checkpoints_and_artifacts(
        parent_id="2006/395",
        checkpoints=checkpoints,
        artifacts=tuple(artifacts),
    )

    assert journal.complete is True
    assert journal.entries[0].amendment_id == "2007/1"
    assert journal.entries[1].amendment_id == "2007/2"
    assert journal.to_wire()["replay_authorized"] is False


def test_replay_transition_artifact_collector_conserves_missing_root_residual() -> None:
    tree = _checkpoint_tree("state")
    artifacts: list[ReplayTransitionArtifactV0] = []
    residuals: list[FiFiReplayTransitionArtifactResidual] = []
    collector = FiFiReplayTransitionArtifactCollector(
        parent_id="2006/395",
        initial_replay_state_root=structural_subtree_hash(tree),
        account_root_provider=lambda _checkpoint: (
            FiFiTransitionAccountRootResolution.incomplete(
                reason="receipt and finding account producers are not yet connected",
                missing_proofs=("receipt_root", "finding_root"),
            )
        ),
        artifacts_out=artifacts,
        residuals_out=residuals,
    )

    collector(
        ReplayCheckpoint(
            parent_id="2006/395",
            amendment_id="2007/1",
            step_index=0,
            total_steps=1,
            serialize_text=lambda: "state",
            ir_snapshot=lambda: tree,
            signal_offsets=ReplayCheckpointSignalOffsets(),
        )
    )

    assert artifacts == []
    assert len(residuals) == 1
    assert residuals[0].missing_proofs == ("receipt_root", "finding_root")
    assert residuals[0].to_dict()["safe_default"] == (
        "preserve_residual_without_replay_mutation"
    )


def test_replay_transition_artifact_collector_requires_complete_signal_boundary() -> None:
    tree = _checkpoint_tree("state")
    artifacts: list[ReplayTransitionArtifactV0] = []
    residuals: list[FiFiReplayTransitionArtifactResidual] = []
    provider_calls = 0

    def provider(_checkpoint: ReplayCheckpoint) -> FiFiTransitionAccountRootResolution:
        nonlocal provider_calls
        provider_calls += 1
        return FiFiTransitionAccountRootResolution.complete(_transition_account_roots())

    collector = FiFiReplayTransitionArtifactCollector(
        parent_id="2006/395",
        initial_replay_state_root=structural_subtree_hash(tree),
        account_root_provider=provider,
        artifacts_out=artifacts,
        residuals_out=residuals,
    )

    collector(
        ReplayCheckpoint(
            parent_id="2006/395",
            amendment_id="2007/1",
            step_index=0,
            total_steps=1,
            serialize_text=lambda: "state",
            ir_snapshot=lambda: tree,
        )
    )

    assert artifacts == []
    assert len(residuals) == 1
    assert residuals[0].missing_proofs == ("checkpoint_signal_offsets",)
    assert provider_calls == 0


def test_replay_transition_artifact_collector_keeps_sequence_failures_loud() -> None:
    tree = _checkpoint_tree("state")
    collector = FiFiReplayTransitionArtifactCollector(
        parent_id="2006/395",
        initial_replay_state_root=structural_subtree_hash(tree),
        account_root_provider=lambda _checkpoint: (
            FiFiTransitionAccountRootResolution.complete(_transition_account_roots())
        ),
        artifacts_out=[],
        residuals_out=[],
    )
    checkpoint = ReplayCheckpoint(
        parent_id="2006/395",
        amendment_id="2007/1",
        step_index=0,
        total_steps=3,
        serialize_text=lambda: "state",
        ir_snapshot=lambda: tree,
        signal_offsets=ReplayCheckpointSignalOffsets(),
    )
    collector(checkpoint)

    with pytest.raises(ValueError, match="contiguous step indexes"):
        collector(
            ReplayCheckpoint(
                parent_id="2006/395",
                amendment_id="2007/2",
                step_index=2,
                total_steps=3,
                serialize_text=lambda: "state",
                ir_snapshot=lambda: tree,
                signal_offsets=ReplayCheckpointSignalOffsets(),
            )
        )

    with pytest.raises(ValueError, match="duplicate amendment"):
        collector(
            ReplayCheckpoint(
                parent_id="2006/395",
                amendment_id="2007/1",
                step_index=1,
                total_steps=3,
                serialize_text=lambda: "state",
                ir_snapshot=lambda: tree,
                signal_offsets=ReplayCheckpointSignalOffsets(),
            )
        )


def test_replay_transition_artifact_collector_rejects_untyped_provider_result() -> None:
    tree = _checkpoint_tree("state")
    collector = FiFiReplayTransitionArtifactCollector(
        parent_id="2006/395",
        initial_replay_state_root=structural_subtree_hash(tree),
        account_root_provider=lambda _checkpoint: cast(
            FiFiTransitionAccountRootResolution, object()
        ),
        artifacts_out=[],
        residuals_out=[],
    )

    with pytest.raises(TypeError, match="must return an exact"):
        collector(
            ReplayCheckpoint(
                parent_id="2006/395",
                amendment_id="2007/1",
                step_index=0,
                total_steps=1,
                serialize_text=lambda: "state",
                ir_snapshot=lambda: tree,
                signal_offsets=ReplayCheckpointSignalOffsets(),
            )
        )
