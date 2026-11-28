"""Regressions for the 2026-10-30 tree-ops interaction review.

Synthetic direct calls. They pin the copy-on-write primitives, not a
frontend replay path.
"""

from typing import Any, cast

import pytest

from lawvm.core.ir import IRNode, LegalAddress
from lawvm.core.ir_helpers import structural_subtree_hash
from lawvm.core.mutation_boundary import diff_ir_paths_identity_pruned
from lawvm.core.range_migration import RangeMigrationSpec, RangeMigrationStep
from lawvm.core.semantic_types import IRNodeKind
from lawvm.core.tree_ops import (
    AmbiguousLookupError,
    MissingPathError,
    find,
    hoist_trailing_into_container,
    insert_after,
    insert_after_nth,
    insert_sorted_witnessed,
    move_at_witnessed,
    receipt_from_diff,
    relabel_range_atomic,
    remove_at_witnessed,
    remove_nth,
    replace_at_witnessed,
    replace_nth,
    resolve,
    structural_stage_result,
)
from lawvm.core.write_receipt import WriteReceipt, receipt_address_string


def _section(label: str, text: str, *children: IRNode) -> IRNode:
    return IRNode(kind=IRNodeKind.SECTION, label=label, text=text, children=children)


def _body(*children: IRNode) -> IRNode:
    return IRNode(kind=IRNodeKind.BODY, children=children)


def test_witnessed_missing_path_does_not_claim_a_landing() -> None:
    tree = _body(_section("1", "one"), _section("3", "three"))
    replacement = _section("2", "missing")

    with pytest.raises(MissingPathError):
        replace_at_witnessed(tree, [("section", "2")], replacement)
    with pytest.raises(MissingPathError):
        remove_at_witnessed(tree, [("section", "9")])
    with pytest.raises(MissingPathError):
        insert_sorted_witnessed(tree, [("chapter", "1")], _section("2", "inserted"))

    assert [child.label for child in tree.children] == ["1", "3"]
    assert [child.text for child in tree.children] == ["one", "three"]


def test_witnessed_resolved_noop_may_report_the_bound_path() -> None:
    child = IRNode(kind=IRNodeKind.CONTENT, text="same")
    section = IRNode(kind=IRNodeKind.SECTION, label="1", children=(child,))
    tree = _body(section)
    replacement = IRNode(kind=IRNodeKind.SECTION, label="1", children=(child,))

    outcome = replace_at_witnessed(tree, [("section", "1")], replacement)

    assert outcome.receipt.declared_footprint() == ()
    assert outcome.receipt.landed_primary_path == (("section", "1"),)
    assert outcome.receipt.bound_target_path == (("section", "1"),)
    assert tree.children[0] is section
    assert tree.children[0].children[0] is child


def test_empty_diff_receipt_does_not_land_an_absent_bound_path() -> None:
    tree = _body(_section("1", "one"))

    receipt = receipt_from_diff(
        tree,
        tree,
        op_id="absent",
        helper="test",
        action="replace",
        bound_target_path=(("section", "9"),),
    )

    assert receipt.declared_footprint() == ()
    assert receipt.landed_primary_path is None
    assert receipt.bound_target_path == (("section", "9"),)


def test_receipt_hash_uses_raw_unique_label_when_normalization_collides() -> None:
    keep = _section("1", "KEEP")
    before_changed = _section("1.", "OLD")
    after_changed = _section("1.", "NEW")
    before = _body(keep, before_changed)
    after = _body(keep, after_changed)
    diff_path = (("section", "1."),)

    assert diff_ir_paths_identity_pruned(before, after) == (diff_path,)
    assert resolve(before, diff_path) is before_changed
    assert resolve(after, diff_path) is after_changed

    receipt = receipt_from_diff(
        before,
        after,
        op_id="collide",
        helper="test",
        action="replace",
        bound_target_path=diff_path,
    )
    address = receipt_address_string(diff_path)
    assert receipt.pre_hashes[address] == structural_subtree_hash(before_changed)
    assert receipt.post_hashes[address] == structural_subtree_hash(after_changed)
    assert receipt.pre_hashes[address] != structural_subtree_hash(keep)


def test_move_rejects_destination_inside_source_under_a_different_spelling() -> None:
    source = _section(
        "1",
        "SRC",
        IRNode(kind=IRNodeKind.SUBSECTION, label="a", text="inner"),
    )
    tree = _body(source, _section("2", "OTHER"))

    with pytest.raises(ValueError, match="cannot be inside the source subtree"):
        move_at_witnessed(
            tree,
            [("section", "1")],
            [("section", "1."), ("subsection", "a")],
            destination_label="moved",
        )

    assert [child.text for child in tree.children] == ["SRC", "OTHER"]
    assert tree.children[0].children[0].label == "a"


def test_move_still_rejects_raw_prefix_destination_inside_source() -> None:
    source = _section(
        "1",
        "SRC",
        IRNode(kind=IRNodeKind.SUBSECTION, label="a", text="inner"),
    )
    tree = _body(source, _section("2", "OTHER"))

    with pytest.raises(ValueError, match="cannot be inside the source subtree"):
        move_at_witnessed(
            tree,
            [("section", "1")],
            [("section", "1"), ("subsection", "a")],
            destination_label="moved",
        )

    assert [child.text for child in tree.children] == ["SRC", "OTHER"]


def test_move_to_ancestor_still_reparents() -> None:
    source = _section("1", "SRC")
    tree = _body(
        IRNode(kind=IRNodeKind.CHAPTER, label="1", children=(source,)),
        _section("9", "stay"),
    )

    outcome = move_at_witnessed(
        tree,
        [("chapter", "1"), ("section", "1")],
        [],
        destination_label="1",
    )

    assert [child.label for child in outcome.tree.children[0].children] == []
    assert [(child.kind, child.label) for child in outcome.tree.children] == [
        (IRNodeKind.CHAPTER, "1"),
        (IRNodeKind.SECTION, "1"),
        (IRNodeKind.SECTION, "9"),
    ]
    assert outcome.tree.children[1].text == "SRC"


def test_relabel_range_backtracks_to_the_unique_parent() -> None:
    empty_part = IRNode(kind=IRNodeKind.PART, label="1")
    real_part = IRNode(
        kind=IRNodeKind.PART,
        label="1",
        children=(
            IRNode(
                kind=IRNodeKind.CHAPTER,
                label="1",
                children=(_section("8", "eight"),),
            ),
        ),
    )
    body = _body(empty_part, real_part)
    spec = RangeMigrationSpec(
        steps=(
            RangeMigrationStep(
                source=LegalAddress(
                    path=(("part", "1"), ("chapter", "1"), ("section", "8"))
                ),
                destination=LegalAddress(
                    path=(("part", "1"), ("chapter", "1"), ("section", "8a"))
                ),
            ),
        )
    )

    result = relabel_range_atomic(body, spec)

    assert result.status == "applied"
    assert result.node is not None
    assert result.node.children[0] is empty_part
    assert result.node.children[1].children[0].children[0].label == "8a"
    assert real_part.children[0].children[0].label == "8"


def test_relabel_range_does_not_take_the_first_of_two_parents() -> None:
    def part_with_section() -> IRNode:
        return IRNode(
            kind=IRNodeKind.PART,
            label="1",
            children=(
                IRNode(
                    kind=IRNodeKind.CHAPTER,
                    label="1",
                    children=(_section("8", "eight"),),
                ),
            ),
        )

    first = part_with_section()
    second = part_with_section()
    body = _body(first, second)
    spec = RangeMigrationSpec(
        steps=(
            RangeMigrationStep(
                source=LegalAddress(
                    path=(("part", "1"), ("chapter", "1"), ("section", "8"))
                ),
                destination=LegalAddress(
                    path=(("part", "1"), ("chapter", "1"), ("section", "8a"))
                ),
            ),
        )
    )

    result = relabel_range_atomic(body, spec)

    assert result.status == "blocked"
    assert result.reason_code == "core_range_migration_parent_unresolved"
    assert result.node is None
    assert first.children[0].children[0].label == "8"
    assert second.children[0].children[0].label == "8"


def test_relabel_range_ordinal_still_selects_that_parent_only() -> None:
    empty_part = IRNode(kind=IRNodeKind.PART, label="1")
    real_part = IRNode(
        kind=IRNodeKind.PART,
        label="1",
        children=(
            IRNode(
                kind=IRNodeKind.CHAPTER,
                label="1",
                children=(_section("8", "eight"),),
            ),
        ),
    )
    body = _body(empty_part, real_part)
    spec = RangeMigrationSpec(
        steps=(
            RangeMigrationStep(
                source=LegalAddress(
                    path=(("part", "1"), ("chapter", "1"), ("section", "8")),
                    ordinals=((0, 2),),
                ),
                destination=LegalAddress(
                    path=(("part", "1"), ("chapter", "1"), ("section", "8a")),
                    ordinals=((0, 2),),
                ),
            ),
        )
    )

    result = relabel_range_atomic(body, spec)

    assert result.status == "applied"
    assert result.node is not None
    assert result.node.children[0] is empty_part
    assert result.node.children[1].children[0].children[0].label == "8a"


def test_insert_after_lands_once_and_fails_when_ambiguous() -> None:
    inserted = _section("9", "added")
    chapter = IRNode(
        kind=IRNodeKind.CHAPTER,
        label="1",
        children=(_section("1", "only"),),
    )
    unique = insert_after(_body(chapter), [("chapter", "1")], "1", inserted)
    assert [child.label for child in unique.children[0].children] == ["1", "9"]
    assert unique.children[0].children[1] is inserted

    root = insert_after(_body(_section("1", "a"), _section("2", "b")), [], "1", inserted)
    assert [child.label for child in root.children] == ["1", "9", "2"]

    duplicated = _body(
        IRNode(kind=IRNodeKind.CHAPTER, label="1", children=(_section("1", "a"),)),
        IRNode(kind=IRNodeKind.CHAPTER, label="1", children=(_section("1", "b"),)),
    )
    with pytest.raises(ValueError, match="exactly one"):
        insert_after(duplicated, [("chapter", "1")], "1", inserted)
    assert [len(child.children) for child in duplicated.children] == [1, 1]

    two_anchors = _body(_section("1", "a"), _section("1", "b"))
    with pytest.raises(ValueError, match="exactly one"):
        insert_after(two_anchors, [], "1", inserted)
    assert [child.label for child in two_anchors.children] == ["1", "1"]


def test_hoist_trailing_runs_inside_nested_body_and_hcontainer() -> None:
    chapter = IRNode(
        kind=IRNodeKind.CHAPTER,
        label="1",
        children=(_section("1", "first"),),
    )
    trailing = _section("2", "second")
    nested_body = _body(chapter, trailing)
    act = IRNode(kind=IRNodeKind.HCONTAINER, label="act", children=(nested_body,))

    hoisted_act = hoist_trailing_into_container(act, "chapter", "section")

    hoisted_body = hoisted_act.children[0]
    assert [child.kind for child in hoisted_body.children] == [IRNodeKind.CHAPTER]
    assert [child.label for child in hoisted_body.children[0].children] == ["1", "2"]
    assert nested_body.children[1] is trailing

    wrapper = IRNode(kind=IRNodeKind.HCONTAINER, label="wrap", children=(chapter, trailing))
    wrapped = hoist_trailing_into_container(_body(wrapper), "chapter", "section")
    assert [child.label for child in wrapped.children[0].children] == ["1"]
    assert [child.label for child in wrapped.children[0].children[0].children] == ["1", "2"]

    direct = hoist_trailing_into_container(_body(chapter, trailing), "chapter", "section")
    assert [child.label for child in direct.children] == ["1"]
    assert [child.label for child in direct.children[0].children] == ["1", "2"]


def test_hoist_trailing_keeps_a_non_monotonic_sibling() -> None:
    chapter = IRNode(
        kind=IRNodeKind.CHAPTER,
        label="1",
        children=(_section("2", "later"),),
    )
    earlier = _section("1", "earlier")
    wrapper = IRNode(kind=IRNodeKind.HCONTAINER, label="wrap", children=(chapter, earlier))

    result = hoist_trailing_into_container(_body(wrapper), "chapter", "section")

    assert [child.label for child in result.children[0].children] == ["1", "1"]
    assert [child.label for child in result.children[0].children[0].children] == ["2"]


def test_nth_past_end_raises_and_does_not_return_a_copy() -> None:
    body = _body(_section("1", "one"), _section("2", "two"))
    replacement = _section("9", "nine")

    with pytest.raises(ValueError, match="replace_nth index 5 is past the last section child"):
        replace_nth(body, "section", 5, replacement)
    with pytest.raises(ValueError, match="remove_nth index 5 is past the last section child"):
        remove_nth(body, "section", 5)
    with pytest.raises(ValueError, match="insert_after_nth index 5 is past the last section child"):
        insert_after_nth(body, "section", 5, replacement)

    assert [child.label for child in body.children] == ["1", "2"]
    replaced = replace_nth(body, "section", 1, replacement)
    assert [child.label for child in replaced.children] == ["1", "9"]
    assert [child.label for child in body.children] == ["1", "2"]


def test_unexplained_divergence_counts_one_violation_outside_the_footprint() -> None:
    bound = (("section", "1"),)
    landed = (("section", "2"),)
    receipt = WriteReceipt(
        op_id="op",
        helper="test",
        action="replace",
        bound_target_path=bound,
        landed_primary_path=landed,
        replaced_paths=(landed,),
    )
    assert receipt.divergence_explained() is False
    assert bound not in receipt.declared_footprint()

    staged = structural_stage_result(_body(_section("1", "one")), receipt)

    assert staged.has_blocking_residual()
    assert len(staged.residuals) == 1
    assert staged.coverage.violation == 1
    assert staged.coverage.residual == 0
    assert staged.coverage.owned == 1
    assert staged.coverage.total == 2
    assert staged.coverage.is_partition()
    assert staged.coverage.is_clean() is False


def test_witnessed_collision_without_a_raw_exact_walk_is_ambiguous_before_write() -> None:
    keep = _section("1", "KEEP")
    old = _section("1.", "OLD")
    tree = _body(keep, old)

    with pytest.raises(AmbiguousLookupError, match="complete normalized walks"):
        remove_at_witnessed(tree, [("section", "1 ")])
    with pytest.raises(AmbiguousLookupError, match="complete normalized walks"):
        replace_at_witnessed(tree, [("section", "1 ")], _section("1", "NEW"))
    with pytest.raises(AmbiguousLookupError, match="complete normalized walks"):
        replace_at_witnessed(tree, [("section", "1 ")], _section("1", "NEW"))
    with pytest.raises(AmbiguousLookupError, match="complete normalized walks"):
        move_at_witnessed(tree, [("section", "1 ")], [], destination_label="9")

    assert [child.text for child in tree.children] == ["KEEP", "OLD"]
    assert tree.children[0] is keep
    assert tree.children[1] is old
    assert find(tree, "section", "1.") == (("section", "1"),)


def test_witnessed_unique_raw_label_still_edits_that_node() -> None:
    only = _section("1.", "ONLY")
    removed = remove_at_witnessed(_body(only, _section("2", "TWO")), [("section", "1.")])
    assert [child.label for child in removed.tree.children] == ["2"]
    assert removed.audit.audit_status == "clean"
    assert only.text == "ONLY"

    replaced = replace_at_witnessed(
        _body(_section("1.", "OLD"), _section("2", "TWO")),
        [("section", "1.")],
        _section("1.", "NEW"),
    )
    assert [(child.label, child.text) for child in replaced.tree.children] == [
        ("1.", "NEW"),
        ("2", "TWO"),
    ]
    assert replaced.audit.audit_status == "clean"

    moved = move_at_witnessed(
        _body(_section("1.", "SRC"), _section("2", "OTHER")),
        [("section", "1.")],
        [],
        destination_label="9",
    )
    assert [(child.label, child.text) for child in moved.tree.children] == [
        ("2", "OTHER"),
        ("9", "SRC"),
    ]
    assert moved.audit.audit_status == "clean"


def test_witnessed_exact_duplicate_labels_stay_first_match() -> None:
    tree = _body(_section("6", "FIRST"), _section("6", "SECOND"))

    outcome = remove_at_witnessed(tree, [("section", "6")])

    assert [child.text for child in outcome.tree.children] == ["SECOND"]
    assert outcome.audit.audit_status == "clean"
    assert [child.text for child in tree.children] == ["FIRST", "SECOND"]
    assert find(tree, "section", "6") == (("section", "6"),)


def test_relabel_range_punctuation_spelling_of_source_is_not_occupied() -> None:
    section = _section("8", "eight")
    body = _body(section)
    spec = RangeMigrationSpec(
        steps=(
            RangeMigrationStep(
                source=LegalAddress(path=(("section", "8"),)),
                destination=LegalAddress(path=(("section", "8."),)),
            ),
        )
    )

    result = relabel_range_atomic(body, spec)

    assert result.status == "applied"
    assert result.node is not None
    assert result.reason_code == ""
    assert [(child.label, child.text) for child in result.node.children] == [("8.", "eight")]
    assert section.label == "8"


def test_relabel_range_shift_applies_and_foreign_sibling_stays_occupied() -> None:
    body = _body(_section("8", "eight"), _section("9", "nine"))
    shift = RangeMigrationSpec(
        steps=(
            RangeMigrationStep(
                source=LegalAddress(path=(("section", "8"),)),
                destination=LegalAddress(path=(("section", "9"),)),
            ),
            RangeMigrationStep(
                source=LegalAddress(path=(("section", "9"),)),
                destination=LegalAddress(path=(("section", "10"),)),
            ),
        )
    )

    applied = relabel_range_atomic(body, shift)

    assert applied.status == "applied"
    assert applied.node is not None
    assert [(child.label, child.text) for child in applied.node.children] == [
        ("9", "eight"),
        ("10", "nine"),
    ]

    occupied = relabel_range_atomic(
        body,
        RangeMigrationSpec(
            steps=(
                RangeMigrationStep(
                    source=LegalAddress(path=(("section", "8"),)),
                    destination=LegalAddress(path=(("section", "9"),)),
                ),
            )
        ),
    )
    assert occupied.status == "blocked"
    assert occupied.reason_code == "core_range_migration_destination_occupied"
    assert occupied.node is None
    assert [child.label for child in body.children] == ["8", "9"]


def _terminal_relabel(steps: tuple[tuple[str, str], ...]) -> RangeMigrationSpec:
    return RangeMigrationSpec(
        steps=tuple(
            RangeMigrationStep(
                source=LegalAddress(path=(("section", source),)),
                destination=LegalAddress(path=(("section", destination),)),
            )
            for source, destination in steps
        )
    )


def test_relabel_range_destination_ordinal_must_name_the_remaining_child() -> None:
    body = _body(_section("8", "eight"), _section("9", "nine"))
    second = relabel_range_atomic(
        body,
        RangeMigrationSpec(
            steps=(
                RangeMigrationStep(
                    source=LegalAddress(path=(("section", "8"),)),
                    destination=LegalAddress(
                        path=(("section", "10"),),
                        ordinals=((0, 2),),
                    ),
                ),
            )
        ),
    )

    assert second.status == "blocked"
    assert second.reason_code == "core_range_migration_destination_ordinal_not_singleton"
    assert second.node is None
    assert [child.label for child in body.children] == ["8", "9"]

    first = relabel_range_atomic(
        body,
        RangeMigrationSpec(
            steps=(
                RangeMigrationStep(
                    source=LegalAddress(path=(("section", "8"),)),
                    destination=LegalAddress(
                        path=(("section", "10"),),
                        ordinals=((0, 1),),
                    ),
                ),
            )
        ),
    )
    assert first.status == "applied"
    assert first.node is not None
    assert [child.label for child in first.node.children] == ["10", "9"]

    occupied = relabel_range_atomic(
        body,
        RangeMigrationSpec(
            steps=(
                RangeMigrationStep(
                    source=LegalAddress(path=(("section", "8"),)),
                    destination=LegalAddress(
                        path=(("section", "9"),),
                        ordinals=((0, 1),),
                    ),
                ),
            )
        ),
    )
    assert occupied.status == "blocked"
    assert occupied.reason_code == "core_range_migration_destination_occupied"
    assert occupied.node is None


def test_relabel_range_ambiguous_destination_is_not_vacant() -> None:
    body = _body(_section("8", "eight"), _section("9", "nine"), _section("9.", "dotted"))

    result = relabel_range_atomic(body, _terminal_relabel((("8", "9"),)))

    assert result.status == "blocked"
    assert result.reason_code == "core_range_migration_destination_ambiguous"
    assert result.node is None
    assert [(child.label, child.text) for child in body.children] == [
        ("8", "eight"),
        ("9", "nine"),
        ("9.", "dotted"),
    ]


def test_relabel_range_normalized_sources_must_be_distinct_children() -> None:
    only = _section("8", "eight")
    body = _body(only)

    result = relabel_range_atomic(body, _terminal_relabel((("8", "9"), ("8.", "10"))))

    assert result.status == "blocked"
    assert result.reason_code == "core_range_migration_source_not_distinct"
    assert result.node is None
    assert body.children[0] is only
    assert only.label == "8"


def test_relabel_range_normalized_destinations_must_not_collide() -> None:
    body = _body(_section("8", "eight"), _section("9", "nine"))

    absent = relabel_range_atomic(body, _terminal_relabel((("8", "10"), ("9", "10."))))
    overlap = relabel_range_atomic(body, _terminal_relabel((("8", "9"), ("9", "9."))))

    assert absent.status == "blocked"
    assert absent.reason_code == "core_range_migration_destination_collision"
    assert absent.node is None
    assert overlap.status == "blocked"
    assert overlap.reason_code == "core_range_migration_destination_collision"
    assert overlap.node is None
    assert [(child.label, child.text) for child in body.children] == [
        ("8", "eight"),
        ("9", "nine"),
    ]


def test_relabel_range_missing_source_stays_unresolved() -> None:
    body = _body(_section("8", "eight"))

    result = relabel_range_atomic(body, _terminal_relabel((("7", "9"),)))

    assert result.status == "blocked"
    assert result.reason_code == "core_range_migration_source_unresolved"
    assert result.node is None
    assert [child.label for child in body.children] == ["8"]


def test_relabel_range_punctuation_overlap_still_writes() -> None:
    body = _body(_section("8", "eight"), _section("9", "nine"), _section("10", "ten"))

    result = relabel_range_atomic(
        body,
        _terminal_relabel((("8", "9."), ("9", "10"), ("10", "11"))),
    )

    assert result.status == "applied"
    assert result.node is not None
    assert [(child.label, child.text) for child in result.node.children] == [
        ("9.", "eight"),
        ("10", "nine"),
        ("11", "ten"),
    ]
    assert [child.label for child in body.children] == ["8", "9", "10"]


def test_relabel_range_ordinal_shift_off_duplicate_spellings_still_writes() -> None:
    body = _body(_section("9", "nine"), _section("9.", "dotted"), _section("8", "eight"))
    spec = RangeMigrationSpec(
        steps=(
            RangeMigrationStep(
                source=LegalAddress(path=(("section", "9"),), ordinals=((0, 1),)),
                destination=LegalAddress(path=(("section", "1"),)),
            ),
            RangeMigrationStep(
                source=LegalAddress(path=(("section", "9."),), ordinals=((0, 2),)),
                destination=LegalAddress(path=(("section", "2"),)),
            ),
            RangeMigrationStep(
                source=LegalAddress(path=(("section", "8"),)),
                destination=LegalAddress(path=(("section", "9"),)),
            ),
        )
    )

    result = relabel_range_atomic(body, spec)

    assert result.status == "applied"
    assert result.node is not None
    assert [(child.label, child.text) for child in result.node.children] == [
        ("1", "nine"),
        ("2", "dotted"),
        ("9", "eight"),
    ]
    assert [child.label for child in body.children] == ["9", "9.", "8"]


def test_hoist_trailing_nested_string_kinds_use_kind_name() -> None:
    chapter = IRNode(
        kind=cast(Any, "chapter"),
        label="1",
        children=(IRNode(kind=cast(Any, "section"), label="1", text="first"),),
    )
    trailing = IRNode(kind=cast(Any, "section"), label="2", text="second")
    body = IRNode(kind=cast(Any, "body"), children=(chapter, trailing))
    act = IRNode(kind=cast(Any, "hcontainer"), children=(body,))

    hoisted = hoist_trailing_into_container(act, "chapter", "section")

    nested = hoisted.children[0]
    assert [child.label for child in nested.children] == ["1"]
    assert [child.label for child in nested.children[0].children] == ["1", "2"]
    assert [child.label for child in body.children] == ["1", "2"]

    direct = hoist_trailing_into_container(body, "chapter", "section")
    assert [child.label for child in direct.children] == ["1"]
    assert [child.label for child in direct.children[0].children] == ["1", "2"]

    later_chapter = IRNode(
        kind=cast(Any, "chapter"),
        label="1",
        children=(IRNode(kind=cast(Any, "section"), label="2", text="later"),),
    )
    earlier = IRNode(kind=cast(Any, "section"), label="1", text="earlier")
    wrapper = IRNode(kind=cast(Any, "hcontainer"), children=(later_chapter, earlier))
    kept = hoist_trailing_into_container(
        IRNode(kind=cast(Any, "body"), children=(wrapper,)),
        "chapter",
        "section",
    )
    assert [child.label for child in kept.children[0].children] == ["1", "1"]
    assert [child.label for child in kept.children[0].children[0].children] == ["2"]


def test_explained_divergence_coverage_stays_fully_owned() -> None:
    receipt = WriteReceipt(
        op_id="op",
        helper="test",
        action="replace",
        bound_target_path=(("section", "1"),),
        landed_primary_path=(("section", "2"),),
        replaced_paths=((("section", "2"),),),
        recovery_rule_ids=("named_recovery_rule",),
    )

    staged = structural_stage_result(_body(_section("1", "one")), receipt)

    assert staged.residuals == ()
    assert staged.coverage.violation == 0
    assert staged.coverage.residual == 0
    assert staged.coverage.owned == 1
    assert staged.coverage.total == 1
    assert staged.coverage.is_clean()
