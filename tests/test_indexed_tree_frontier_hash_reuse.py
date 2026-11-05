"""Frontier update must not re-encode a tree the after-root hash already encoded."""

from lawvm.core.indexed_tree_snapshot import IndexedTreeSnapshot
from lawvm.core.ir import IRNode
from lawvm.core.semantic_types import IRNodeKind


class _CountingLabel(str):
    """Count structural-hash encodings of one label without changing its text."""

    encodes: int

    def __new__(cls, value: str) -> "_CountingLabel":
        label = str.__new__(cls, value)
        label.encodes = 0
        return label

    def encode(self, encoding: str = "utf-8", errors: str = "strict") -> bytes:
        self.encodes += 1
        return str.encode(self, encoding, errors)


def _chain(prefix: str, depth: int) -> IRNode:
    node = IRNode(
        kind=IRNodeKind.SECTION,
        label=_CountingLabel(f"{prefix}-0"),
        text="leaf",
    )
    for index in range(1, depth):
        node = IRNode(
            kind=IRNodeKind.CHAPTER,
            label=_CountingLabel(f"{prefix}-{index}"),
            text="node",
            children=(node,),
        )
    return node


def _leaf(root: IRNode) -> IRNode:
    node = root
    while node.children:
        node = node.children[0]
    return node


def test_frontier_update_encodes_a_changed_chain_once() -> None:
    before = IndexedTreeSnapshot.build(_chain("before", 8))
    after_root = _chain("after", 8)
    rebuilt = IndexedTreeSnapshot.build(after_root)
    frontier = before.change_frontier(after_root)
    leaf_label = _leaf(after_root).label
    assert isinstance(leaf_label, _CountingLabel)
    leaf_label.encodes = 0

    updated = before.updated_from_frontier(after_root, frontier)

    assert leaf_label.encodes == 1
    assert updated.root is after_root
    assert updated.root_hash == rebuilt.root_hash
    assert updated.subtree_hashes == rebuilt.subtree_hashes
    assert tuple(entry.address for entry in updated.entries) == tuple(
        entry.address for entry in rebuilt.entries
    )
