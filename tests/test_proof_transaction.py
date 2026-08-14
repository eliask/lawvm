"""Guard-liveness and parity tests for the shadow P3 transaction workspace."""

from __future__ import annotations

from dataclasses import replace

import pytest

from lawvm.core.indexed_tree_snapshot import IndexedTreeSnapshot
from lawvm.core.ir import IRNode, LegalAddress
from lawvm.core.provenance import MigrationEvent
from lawvm.core.proof_transaction import (
    InsertNoCollisionEdit,
    InsertTreeEdit,
    MoveTreeEdit,
    RelabelTreeEdit,
    RemoveTreeEdit,
    ReplaceNodeFieldsEdit,
    ReplaceSameKindLabelEdit,
    ReplaceTreeEdit,
    TreeTransactionWorkspace,
    check_frozen_tree_transaction,
)
from lawvm.core.semantic_types import IRNodeKind


def _root() -> IRNode:
    return IRNode(
        kind=IRNodeKind.BODY,
        children=(
            IRNode(
                kind=IRNodeKind.CHAPTER,
                label="1",
                children=(
                    IRNode(kind=IRNodeKind.SECTION, label="2", text="first"),
                    IRNode(kind=IRNodeKind.SECTION, label="2", text="second"),
                    IRNode(kind=IRNodeKind.SECTION, label="3", text="third"),
                ),
            ),
            IRNode(kind=IRNodeKind.SECTION, label="9", text="outside"),
        ),
    )


def _section(label: str, text: str) -> IRNode:
    return IRNode(kind=IRNodeKind.SECTION, label=label, text=text)


def test_replace_workspace_handles_exact_unique_target_and_checker() -> None:
    before_root = _root()
    before = IndexedTreeSnapshot.build(before_root)
    target = LegalAddress(path=(("section", "9"),))
    edit = ReplaceTreeEdit(target=target, content=_section("9", "changed"))

    workspace = TreeTransactionWorkspace(before)
    workspace.apply(edit)
    frozen = workspace.freeze()
    report = check_frozen_tree_transaction(frozen)

    report.require_valid()
    assert frozen.after_snapshot.root.children[0] is before_root.children[0]
    assert frozen.after_snapshot.lookup(target).entry.node.text == "changed"
    assert report.independent_frontier is not None


def test_replace_fields_preserves_shape_and_child_identity() -> None:
    before_root = _root()
    before = IndexedTreeSnapshot.build(before_root)
    target = LegalAddress(path=(("chapter", "1"), ("section", "2")), ordinals=((1, 2),))
    old = before.lookup(target).entry.node
    content = IRNode(
        kind=old.kind,
        label=old.label,
        text="field-only",
        attrs={"marker": "changed"},
        children=old.children,
    )

    workspace = TreeTransactionWorkspace(before)
    workspace.apply(ReplaceNodeFieldsEdit(target=target, content=content))
    frozen = workspace.freeze()

    check_frozen_tree_transaction(frozen).require_valid()
    changed = frozen.after_snapshot.lookup(target).entry.node
    assert changed.text == "field-only"
    assert changed.attrs["marker"] == "changed"
    assert changed.kind is old.kind
    assert changed.label == old.label
    assert changed.children == old.children
    assert all(left is right for left, right in zip(changed.children, old.children, strict=True))


def test_replace_fields_checker_rejects_topology_change() -> None:
    before = IndexedTreeSnapshot.build(_root())
    target = LegalAddress(path=(("section", "9"),))
    content = IRNode(
        kind=IRNodeKind.SECTION,
        label="9",
        text="changed",
        children=(_section("9a", "smuggled"),),
    )

    workspace = TreeTransactionWorkspace(before)
    workspace.apply(ReplaceNodeFieldsEdit(target=target, content=content))
    report = check_frozen_tree_transaction(workspace.freeze())

    assert not report.valid
    assert any("topology" in reason for reason in report.reasons)


def test_same_kind_label_replacement_allows_owned_subtree_change() -> None:
    before = IndexedTreeSnapshot.build(_root())
    target = LegalAddress(path=(("section", "9"),))
    content = IRNode(
        kind=IRNodeKind.SECTION,
        label="9",
        text="changed",
        children=(_section("9a", "owned"),),
    )

    workspace = TreeTransactionWorkspace(before)
    workspace.apply(ReplaceSameKindLabelEdit(target=target, content=content))
    report = check_frozen_tree_transaction(workspace.freeze())

    report.require_valid()
    assert report.independent_frontier is not None
    assert report.independent_frontier.added_addresses


def test_same_kind_label_checker_rejects_identity_drift() -> None:
    before = IndexedTreeSnapshot.build(_root())
    target = LegalAddress(path=(("section", "9"),))
    content = _section("10", "wrong-label")

    workspace = TreeTransactionWorkspace(before)
    workspace.apply(ReplaceSameKindLabelEdit(target=target, content=content))
    report = check_frozen_tree_transaction(workspace.freeze())

    assert not report.valid
    assert any("label" in reason for reason in report.reasons)


def test_relabel_requires_and_proves_same_parent_migration() -> None:
    before = IndexedTreeSnapshot.build(_root())
    target = LegalAddress(path=(("section", "9"),))
    destination = LegalAddress(path=(("section", "10"),))
    event = MigrationEvent(
        event_id="test:relabel:9-to-10",
        kind="renumber",
        from_address=target,
        to_address=destination,
        source_statute="synthetic",
    )

    workspace = TreeTransactionWorkspace(before)
    workspace.apply(
        RelabelTreeEdit(
            target=target,
            new_label="10",
            migration_event=event,
        )
    )
    frozen = workspace.freeze()
    report = check_frozen_tree_transaction(frozen)

    report.require_valid()
    assert frozen.after_snapshot.lookup(target).status == "missing"
    assert frozen.after_snapshot.lookup(destination).status == "unique"
    relabeled = frozen.after_snapshot.lookup(destination).entry.node
    original = before.lookup(target).entry.node
    assert relabeled.text == original.text
    assert relabeled.attrs == original.attrs
    assert all(
        before_child is after_child
        for before_child, after_child in zip(
            original.children,
            relabeled.children,
            strict=True,
        )
    )


def test_relabel_checker_rejects_forged_migration_destination() -> None:
    target = LegalAddress(path=(("section", "9"),))
    event = MigrationEvent(
        event_id="test:relabel:9-to-10",
        kind="renumber",
        from_address=target,
        to_address=LegalAddress(path=(("section", "11"),)),
        source_statute="synthetic",
    )
    with pytest.raises(ValueError, match="destination"):
        RelabelTreeEdit(target=target, new_label="10", migration_event=event)


def test_relabel_constructor_rejects_cross_parent_event() -> None:
    target = LegalAddress(path=(("chapter", "1"), ("section", "9")))
    event = MigrationEvent(
        event_id="test:relabel:cross-parent",
        kind="renumber",
        from_address=target,
        to_address=LegalAddress(
            path=(("chapter", "2"), ("section", "10")),
        ),
        source_statute="synthetic",
    )

    with pytest.raises(ValueError, match="same-parent|target parent"):
        RelabelTreeEdit(target=target, new_label="10", migration_event=event)


def test_move_workspace_preserves_subtree_and_requires_migration_event() -> None:
    before_root = _root()
    before = IndexedTreeSnapshot.build(before_root)
    target = LegalAddress(path=(('section', '9'),))
    destination_parent = LegalAddress(path=(('chapter', '1'),))
    destination = LegalAddress(path=(('chapter', '1'), ('section', '9')))
    event = MigrationEvent(
        event_id="test:move:section-9-into-chapter-1",
        kind="move",
        from_address=target,
        to_address=destination,
        source_statute="synthetic",
    )

    moved_node = before.lookup(target).entry.node
    workspace = TreeTransactionWorkspace(before)
    workspace.apply(
        MoveTreeEdit(
            target=target,
            destination_parent=destination_parent,
            child_index=0,
            migration_event=event,
        )
    )
    frozen = workspace.freeze()
    report = check_frozen_tree_transaction(frozen)

    report.require_valid()
    assert frozen.after_snapshot.lookup(target).status == "missing"
    assert frozen.after_snapshot.lookup(destination).status == "unique"
    assert frozen.after_snapshot.lookup(destination).entry.node is moved_node
    assert [child.label for child in frozen.after_snapshot.root.children] == ["1"]
    assert [
        child.label
        for child in frozen.after_snapshot.root.children[0].children
    ] == ["9", "2", "2", "3"]
    assert before_root.children[0].children[0] is frozen.after_snapshot.root.children[0].children[1]


def test_move_checker_rejects_destination_collision() -> None:
    before_root = IRNode(
        kind=IRNodeKind.BODY,
        children=(
            IRNode(
                kind=IRNodeKind.CHAPTER,
                label="1",
                children=(IRNode(kind=IRNodeKind.SECTION, label="9", text="occupied"),),
            ),
            IRNode(kind=IRNodeKind.SECTION, label="9", text="moved"),
        ),
    )
    before = IndexedTreeSnapshot.build(before_root)
    target = LegalAddress(path=(('section', '9'),))
    destination_parent = LegalAddress(path=(('chapter', '1'),))
    destination = LegalAddress(path=(('chapter', '1'), ('section', '9')))
    event = MigrationEvent(
        event_id="test:move:collision",
        kind="move",
        from_address=target,
        to_address=destination,
        source_statute="synthetic",
    )

    workspace = TreeTransactionWorkspace(before)
    workspace.apply(
        MoveTreeEdit(
            target=target,
            destination_parent=destination_parent,
            child_index=1,
            migration_event=event,
        )
    )
    report = check_frozen_tree_transaction(workspace.freeze())

    assert not report.valid
    assert any("occupied" in reason or "uniquely" in reason for reason in report.reasons)


def test_move_constructor_rejects_descendant_destination() -> None:
    target = LegalAddress(path=(('chapter', '1'),))
    destination_parent = LegalAddress(
        path=(('chapter', '1'), ('section', '2')),
    )
    destination = LegalAddress(
        path=(('chapter', '1'), ('section', '2'), ('chapter', '1')),
    )
    event = MigrationEvent(
        event_id="test:move:cycle",
        kind="move",
        from_address=target,
        to_address=destination,
        source_statute="synthetic",
    )

    with pytest.raises(ValueError, match="inside target"):
        MoveTreeEdit(
            target=target,
            destination_parent=destination_parent,
            child_index=0,
            migration_event=event,
        )


def test_move_constructor_rejects_same_parent_reordering() -> None:
    target = LegalAddress(path=(('chapter', '1'), ('section', '3')))
    destination_parent = LegalAddress(path=(('chapter', '1'),))
    destination = LegalAddress(path=(('chapter', '1'), ('section', '3')))
    event = MigrationEvent(
        event_id="test:move:reorder",
        kind="move",
        from_address=target,
        to_address=destination,
        source_statute="synthetic",
    )

    with pytest.raises(ValueError, match="same-parent"):
        MoveTreeEdit(
            target=target,
            destination_parent=destination_parent,
            child_index=0,
            migration_event=event,
        )


def test_no_collision_insert_accepts_free_kind_label_key() -> None:
    before = IndexedTreeSnapshot.build(_root())
    parent = LegalAddress(path=(("chapter", "1"),))
    content = _section("4", "new")

    workspace = TreeTransactionWorkspace(before)
    workspace.apply(
        InsertNoCollisionEdit(parent=parent, child_index=3, content=content)
    )
    report = check_frozen_tree_transaction(workspace.freeze())

    report.require_valid()
    children = workspace.current_root.children[0].children
    assert [child.label for child in children] == ["2", "2", "3", "4"]


def test_no_collision_insert_checker_rejects_occupied_kind_label_key() -> None:
    before = IndexedTreeSnapshot.build(_root())
    parent = LegalAddress(path=(("chapter", "1"),))
    content = _section("2", "duplicate")

    workspace = TreeTransactionWorkspace(before)
    workspace.apply(
        InsertNoCollisionEdit(parent=parent, child_index=1, content=content)
    )
    report = check_frozen_tree_transaction(workspace.freeze())

    assert not report.valid
    assert any("occupied" in reason for reason in report.reasons)


def test_duplicate_target_requires_ordinal_and_preserves_sibling_identity() -> None:
    before = IndexedTreeSnapshot.build(_root())
    ambiguous = LegalAddress(path=(("chapter", "1"), ("section", "2")))
    exact_second = LegalAddress(
        path=(("chapter", "1"), ("section", "2")),
        ordinals=((1, 2),),
    )

    workspace = TreeTransactionWorkspace(before)
    with pytest.raises(ValueError, match="ambiguous"):
        workspace.apply(
            ReplaceTreeEdit(target=ambiguous, content=_section("2", "bad"))
        )

    workspace.apply(
        ReplaceTreeEdit(target=exact_second, content=_section("2", "second-new"))
    )
    frozen = workspace.freeze()
    check_frozen_tree_transaction(frozen).require_valid()
    chapter = frozen.after_snapshot.lookup(LegalAddress(path=(("chapter", "1"),))).entry
    assert chapter.node.children[0].text == "first"
    assert chapter.node.children[1].text == "second-new"


def test_remove_and_insert_have_exact_child_vector_proofs() -> None:
    before = IndexedTreeSnapshot.build(_root())
    chapter = LegalAddress(path=(("chapter", "1"),))
    second = LegalAddress(
        path=(("chapter", "1"), ("section", "2")),
        ordinals=((1, 2),),
    )

    remove_workspace = TreeTransactionWorkspace(before)
    remove_workspace.apply(RemoveTreeEdit(target=second))
    removed = remove_workspace.freeze()
    check_frozen_tree_transaction(removed).require_valid()
    assert len(removed.after_snapshot.lookup(chapter).entry.node.children) == 2

    insert_workspace = TreeTransactionWorkspace(before)
    insert_workspace.apply(
        InsertTreeEdit(
            parent=chapter,
            child_index=1,
            content=_section("2a", "inserted"),
        )
    )
    inserted = insert_workspace.freeze()
    check_frozen_tree_transaction(inserted).require_valid()
    children = inserted.after_snapshot.lookup(chapter).entry.node.children
    assert [child.label for child in children] == ["2", "2a", "2", "3"]


def test_workspace_is_one_operation_and_freeze_once() -> None:
    before = IndexedTreeSnapshot.build(_root())
    workspace = TreeTransactionWorkspace(before)
    workspace.apply(
        ReplaceTreeEdit(
            target=LegalAddress(path=(("section", "9"),)),
            content=_section("9", "changed"),
        )
    )
    with pytest.raises(RuntimeError, match="exactly one operation"):
        workspace.apply(
            ReplaceTreeEdit(
                target=LegalAddress(path=(("section", "9"),)),
                content=_section("9", "changed-again"),
            )
        )
    workspace.freeze()
    with pytest.raises(RuntimeError, match="frozen"):
        workspace.freeze()


def test_checker_rejects_a_lying_candidate_frontier() -> None:
    before = IndexedTreeSnapshot.build(_root())
    workspace = TreeTransactionWorkspace(before)
    workspace.apply(
        ReplaceTreeEdit(
            target=LegalAddress(path=(("section", "9"),)),
            content=_section("9", "changed"),
        )
    )
    frozen = workspace.freeze()
    forged_frontier = replace(frozen.candidate_frontier, reused_subtree_roots=())
    forged = replace(frozen, candidate_frontier=forged_frontier)

    report = check_frozen_tree_transaction(forged)

    assert not report.valid
    assert any("candidate frontier" in reason for reason in report.reasons)


def test_checker_rejects_unrelated_change_outside_declared_boundary() -> None:
    before_root = _root()
    before = IndexedTreeSnapshot.build(before_root)
    target = LegalAddress(path=(("section", "9"),))
    edit = ReplaceTreeEdit(target=target, content=_section("9", "changed"))

    workspace = TreeTransactionWorkspace(before)
    workspace.apply(edit)
    frozen = workspace.freeze()

    changed_chapter = IRNode(
        kind=IRNodeKind.CHAPTER,
        label="1",
        text="unrelated",
        children=before_root.children[0].children,
    )
    forged_root = IRNode(
        kind=IRNodeKind.BODY,
        children=(changed_chapter, frozen.after_snapshot.root.children[1]),
    )
    forged_after = IndexedTreeSnapshot.build(forged_root)
    forged = replace(
        frozen,
        after_snapshot=forged_after,
        candidate_frontier=before.change_frontier(forged_root),
    )

    report = check_frozen_tree_transaction(forged)

    assert not report.valid
    assert any("mutation boundary" in reason for reason in report.reasons)
