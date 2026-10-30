"""Untouched IR snapshots must not rebuild a tree to reread a stored root."""

from lawvm.core.ir import IRNode
from lawvm.core.promotion_chain_carriers import state_snapshot as snapshot_mod
from lawvm.core.promotion_chain_carriers.state_snapshot import (
    IRStateSnapshotError,
    ImmutableIRStateSnapshot,
)
from lawvm.core.semantic_types import IRNodeKind


def _node() -> IRNode:
    return IRNode(
        kind=IRNodeKind.SECTION,
        label="1",
        text="owned",
        children=(IRNode(kind=IRNodeKind.SUBSECTION, label="1", text="child"),),
    )


def test_untouched_snapshot_rereads_do_not_rebuild_the_tree(monkeypatch) -> None:
    snapshot = ImmutableIRStateSnapshot(exclusively_owned_root=_node())
    calls = {"n": 0}
    real = snapshot_mod.irnode_from_dict

    def _count(data):
        calls["n"] += 1
        return real(data)

    monkeypatch.setattr(snapshot_mod, "irnode_from_dict", _count)
    assert snapshot.recompute_root() == snapshot.snapshot_root
    projection = snapshot.canonical_projection()
    assert projection["text"] == "owned"
    assert [child["text"] for child in projection["children"]] == ["child"]
    assert calls["n"] == 0
    rebuilt = snapshot.to_ir_node()
    assert calls["n"] == 1
    assert rebuilt.text == "owned"
    assert rebuilt.children[0].text == "child"


def test_snapshot_tree_equality_does_not_rebuild_either_tree(monkeypatch) -> None:
    left = ImmutableIRStateSnapshot(exclusively_owned_root=_node())
    right = ImmutableIRStateSnapshot(exclusively_owned_root=_node())
    different = ImmutableIRStateSnapshot(
        exclusively_owned_root=IRNode(kind=IRNodeKind.SECTION, label="1", text="other")
    )
    calls = {"n": 0}
    real = snapshot_mod.irnode_from_dict

    def _count(data):
        calls["n"] += 1
        return real(data)

    monkeypatch.setattr(snapshot_mod, "irnode_from_dict", _count)
    assert left.same_canonical_tree(right)
    assert not left.same_canonical_tree(different)
    assert calls["n"] == 0


def test_changed_snapshot_root_still_fails_closed() -> None:
    snapshot = ImmutableIRStateSnapshot(exclusively_owned_root=_node())
    object.__setattr__(
        snapshot,
        "snapshot_root",
        "sha256:" + ("ab" * 32),
    )
    try:
        snapshot.recompute_root()
    except IRStateSnapshotError as error:
        assert "snapshot_root" in str(error)
    else:
        raise AssertionError("a replaced snapshot root was accepted")
    peer = ImmutableIRStateSnapshot(exclusively_owned_root=_node())
    try:
        snapshot.same_canonical_tree(peer)
    except IRStateSnapshotError as error:
        assert "snapshot_root" in str(error)
    else:
        raise AssertionError("a replaced snapshot root was treated as equal")
