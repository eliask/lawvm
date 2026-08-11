from __future__ import annotations

import pytest

from lawvm.core.ir import IRNode
from lawvm.core.semantic_types import IRNodeKind
from lawvm.core.tree_ops import insert_relative_witnessed, move_at_witnessed


def _tree() -> IRNode:
    return IRNode(
        kind=IRNodeKind.BODY,
        label="root",
        children=(
            IRNode(
                kind=IRNodeKind.SECTION,
                label="1",
                children=(IRNode(kind=IRNodeKind.SUBSECTION, label="a", text="A"),),
            ),
            IRNode(kind=IRNodeKind.SECTION, label="2"),
        ),
    )


def test_move_at_witnessed_accounts_source_and_destination() -> None:
    outcome = move_at_witnessed(
        _tree(),
        (("section", "1"), ("subsection", "a")),
        (("section", "2"),),
        destination_label="b",
        op_id="move",
    )
    assert outcome.audit.audit_status == "clean"
    assert outcome.receipt.action == "move"
    assert outcome.receipt.bound_target_path == (
        ("section", "1"),
        ("subsection", "a"),
    )
    assert outcome.tree.children[0].children == ()
    assert outcome.tree.children[1].children[0].label == "b"
    assert outcome.receipt.replaced_paths


def test_move_at_witnessed_rejects_occupied_destination() -> None:
    occupied = IRNode(
        kind=IRNodeKind.BODY,
        label="root",
        children=(
            IRNode(
                kind=IRNodeKind.SECTION,
                label="1",
                children=(IRNode(kind=IRNodeKind.SUBSECTION, label="a", text="A"),),
            ),
            IRNode(
                kind=IRNodeKind.SECTION,
                label="2",
                children=(IRNode(kind=IRNodeKind.SUBSECTION, label="b", text="B"),),
            ),
        ),
    )
    with pytest.raises(ValueError, match="occupied"):
        move_at_witnessed(
            occupied,
            (("section", "1"), ("subsection", "a")),
            (("section", "2"),),
            destination_label="b",
            op_id="move-occupied",
        )


def test_insert_relative_witnessed_preserves_before_direction() -> None:
    outcome = insert_relative_witnessed(
        _tree(),
        (("section", "1"),),
        "a",
        IRNode(kind=IRNodeKind.SUBSECTION, label="x", text="X"),
        before=True,
        op_id="insert-before",
    )
    assert [child.label for child in outcome.tree.children[0].children] == ["x", "a"]
    assert outcome.receipt.action == "insert"
