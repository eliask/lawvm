"""Snapshots preserve tree occurrences independently of immutable sharing."""

import pytest

from lawvm.core.ir import IRNode
from lawvm.core.promotion_chain_carriers.state_snapshot import (
    ImmutableIRStateSnapshot,
    IRStateSnapshotError,
)
from lawvm.core.semantic_types import IRNodeKind


def _shared_dag() -> IRNode:
    child = IRNode(kind=IRNodeKind.SECTION, label="1", text="Sama")
    return IRNode(
        kind=IRNodeKind.BODY,
        children=(child, child),
    )


def _independent_tree() -> IRNode:
    return IRNode(
        kind=IRNodeKind.BODY,
        children=(
            IRNode(kind=IRNodeKind.SECTION, label="1", text="Sama"),
            IRNode(kind=IRNodeKind.SECTION, label="1", text="Sama"),
        ),
    )


def test_shared_and_independent_nodes_have_the_same_complete_tree_value() -> None:
    shared = ImmutableIRStateSnapshot(exclusively_owned_root=_shared_dag())
    independent = ImmutableIRStateSnapshot(exclusively_owned_root=_independent_tree())
    assert shared.snapshot_root == independent.snapshot_root
    assert shared.canonical_projection() == independent.canonical_projection()
    assert shared.node_count == independent.node_count == 3
    reconstructed = shared.to_ir_node()
    assert len(reconstructed.children) == 2
    assert reconstructed.children[0] is not reconstructed.children[1]


def test_shared_descendant_retains_both_parent_occurrences() -> None:
    leaf = IRNode(kind=IRNodeKind.PARAGRAPH, label="1", text="Sama")
    root = IRNode(kind=IRNodeKind.BODY, children=(
        IRNode(kind=IRNodeKind.SECTION, label="1", children=(leaf,)),
        IRNode(kind=IRNodeKind.SECTION, label="2", children=(leaf,)),
    ))
    snapshot = ImmutableIRStateSnapshot(exclusively_owned_root=root)
    reconstructed = snapshot.to_ir_node()
    assert snapshot.node_count == 5
    assert tuple(node.label for node in reconstructed.children) == ("1", "2")
    assert all(node.children[0].text == "Sama" for node in reconstructed.children)


def test_shared_capture_still_rejects_an_active_path_cycle() -> None:
    root = _shared_dag()
    object.__setattr__(root.children[0], "children", (root,))
    with pytest.raises(IRStateSnapshotError, match="cycle"):
        ImmutableIRStateSnapshot(exclusively_owned_root=root)


def test_shared_occurrences_exhaust_node_budget_before_encoding(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from lawvm.core.promotion_chain_carriers import state_snapshot

    leaf = IRNode(kind=IRNodeKind.SECTION, label="1", text="Sama")
    root = IRNode(kind=IRNodeKind.BODY, children=(leaf,) * 4)
    monkeypatch.setattr(state_snapshot, "_MAX_NODE_COUNT", 4)

    def must_not_encode(*_args, **_kwargs):
        raise AssertionError("resource rejection must precede encoding")

    monkeypatch.setattr(state_snapshot, "canonical_json_bytes", must_not_encode)
    with pytest.raises(IRStateSnapshotError, match="exceeds 4 nodes"):
        ImmutableIRStateSnapshot(exclusively_owned_root=root)
