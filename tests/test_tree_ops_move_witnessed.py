import pytest

from lawvm.core.ir import IRNode
from lawvm.core.semantic_types import IRNodeKind
from lawvm.core.tree_ops import (
    _move_content_at_bound_walks,
    insert_relative_witnessed,
    move_at_witnessed,
)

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


def test_bound_move_keeps_duplicate_physical_destination_occurrence() -> None:
    source = IRNode(kind=IRNodeKind.SECTION, label="16", text="source")
    shared_destination = IRNode(kind=IRNodeKind.CHAPTER, label="9")
    tree = IRNode(
        kind=IRNodeKind.BODY,
        label="root",
        children=(
            IRNode(
                kind=IRNodeKind.PART,
                label="2",
                children=(IRNode(kind=IRNodeKind.CHAPTER, label="7", children=(source,)), shared_destination),
            ),
            IRNode(
                kind=IRNodeKind.PART,
                label="2",
                children=(shared_destination,),
            ),
        ),
    )
    after, destination_after = _move_content_at_bound_walks(
        tree,
        (0, 0, 0),
        (1, 0),
        source,
    )
    assert destination_after == (1, 0)
    assert after.children[0].children[1].children == ()
    assert after.children[1].children[0].children[0] == source


def test_bound_move_rebases_destination_after_source_sibling_removal() -> None:
    source = IRNode(kind=IRNodeKind.SECTION, label="1", text="source")
    destination = IRNode(kind=IRNodeKind.SECTION, label="2")
    tree = IRNode(kind=IRNodeKind.BODY, label="root", children=(source, destination))
    after, destination_after = _move_content_at_bound_walks(
        tree,
        (0,),
        (1,),
        IRNode(kind=IRNodeKind.SECTION, label="3", text="moved"),
    )
    assert destination_after == (0,)
    assert after.children[0].children[0].label == "3"


def test_bound_move_replaces_bound_child_after_source_shift() -> None:
    source = IRNode(kind=IRNodeKind.SECTION, label="1", text="source")
    destination = IRNode(
        kind=IRNodeKind.SECTION,
        label="2",
        children=(IRNode(kind=IRNodeKind.SECTION, label="3", text="old"),),
    )
    tree = IRNode(kind=IRNodeKind.BODY, label="root", children=(source, destination))
    content = IRNode(kind=IRNodeKind.SECTION, label="3", text="new")
    after, destination_after = _move_content_at_bound_walks(
        tree,
        (0,),
        (1,),
        content,
        replacement_walk=(1, 0),
    )
    assert destination_after == (0,)
    assert after.children[0].children[0].text == "new"
