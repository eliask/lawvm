from __future__ import annotations

import pytest

from lawvm.core.ir import IRNode
from lawvm.core.ir_helpers import structural_subtree_hash
from lawvm.core.replay_contracts import ReplayCheckpoint
from lawvm.core.semantic_types import IRNodeKind
from lawvm.finland.fi_fi_checkpoints import (
    FiFiCheckpointCapture,
    FiFiCheckpointResidual,
    FiFiFirstTransitionCheckpointCollector,
    FiFiOracleCheckpointRoots,
)


def _checkpoint_tree(text: str) -> IRNode:
    return IRNode(
        kind=IRNodeKind.SECTION,
        label="1",
        children=(IRNode(kind=IRNodeKind.CONTENT, text=text),),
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
