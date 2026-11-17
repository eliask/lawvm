"""Snapshot root hashing must not re-encode a tree whose canonical JSON is held."""

import json

from lawvm.core.ir import IRNode
from lawvm.core.promotion_chain_carriers import state_snapshot as snapshot_mod
from lawvm.core.promotion_chain_carriers.state_snapshot import (
    SCHEMA_IR_STATE_SNAPSHOT,
    ImmutableIRStateSnapshot,
)
from lawvm.core.semantic_types import IRNodeKind
from lawvm.substrate import canonical_json as canonical_json_mod
from lawvm.substrate import roots
from lawvm.substrate.roots import leaf_hash


def _node() -> IRNode:
    return IRNode(
        kind=IRNodeKind.SECTION,
        label='1 § "a"',
        text="owned \\ 𠀋",
        attrs={"flag": True, "n": 2, "note": None, "tags": ("§", "b")},
        children=(
            IRNode(kind=IRNodeKind.SUBSECTION, label="1", text="child"),
        ),
    )


def test_snapshot_root_does_not_reencode_the_owned_tree(monkeypatch) -> None:
    peer = ImmutableIRStateSnapshot(exclusively_owned_root=_node())
    calls = {"canonical": 0, "dumps": 0}
    real_canonical = canonical_json_mod.canonical_json_bytes
    real_dumps = json.dumps

    def _canonical(value):
        calls["canonical"] += 1
        return real_canonical(value)

    def _dumps(*args, **kwargs):
        calls["dumps"] += 1
        return real_dumps(*args, **kwargs)

    monkeypatch.setattr(canonical_json_mod, "canonical_json_bytes", _canonical)
    monkeypatch.setattr(snapshot_mod, "canonical_json_bytes", _canonical)
    monkeypatch.setattr(roots, "canonical_json_bytes", _canonical)
    monkeypatch.setattr(json, "dumps", _dumps)
    snapshot = ImmutableIRStateSnapshot(exclusively_owned_root=_node())
    assert snapshot.recompute_root() == snapshot.snapshot_root
    assert snapshot.same_canonical_tree(peer)
    assert calls == {"canonical": 1, "dumps": 1}
    monkeypatch.undo()

    body = {
        "schema": SCHEMA_IR_STATE_SNAPSHOT,
        "surface": "irnode_root",
        "attrs": "included_complete",
        "child_order": "document_order",
        "canonical_json_profile": "lawvm.canonical_json.v1",
        "tree": snapshot.canonical_projection(),
    }
    assert snapshot.snapshot_root == leaf_hash(snapshot.root_recipe, body)
    assert snapshot.canonical_projection()["text"] == "owned \\ 𠀋"
