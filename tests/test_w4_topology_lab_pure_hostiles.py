"""Pure synthetic W4 topology hostile minimizers (Lane T/V).

Uses only ``lawvm.core`` IRNode/tree_ops/occupancy — no corpus, replay, or FI waist.
Each test banks an observation about incumbent structural helpers; it does not
claim ``SourceTopologyProduced`` or serving topology authority.
"""

import pytest

from lawvm.core.ir import IRNode
from lawvm.core.occupancy import (
    InvalidOccupancyTransition,
    OccupancyAction,
    OccupancyClass,
    validate_transition,
)
from lawvm.core.semantic_types import IRNodeKind
from lawvm.core.tree_ops import find_all, find_provisions_parent


def _provisions_wrapper(*children: IRNode) -> IRNode:
    return IRNode(
        kind=IRNodeKind.HCONTAINER,
        attrs={"name": "statuteProvisionsWrapper"},
        children=children,
    )


def _attachments(*children: IRNode) -> IRNode:
    return IRNode(
        kind=IRNodeKind.HCONTAINER,
        attrs={"name": "attachments"},
        children=children,
    )


def test_top1_nested_transparent_wrapper_depth_collapses_to_outer_parent() -> None:
    """W4A-TOP1-SYN: nested carriers — ``find_provisions_parent`` names only the outer frame."""
    inner_section = IRNode(kind=IRNodeKind.SECTION, label="1", text="nested operative")
    body = IRNode(
        kind=IRNodeKind.BODY,
        children=(
            _provisions_wrapper(
                _provisions_wrapper(inner_section),
                IRNode(kind=IRNodeKind.SECTION, label="2", text="outer sibling"),
            ),
        ),
    )

    parent_path = find_provisions_parent(body)
    assert parent_path == (("hcontainer", ""),)

    outer = body.children[0]
    direct_labels = tuple(
        child.label for child in outer.children if child.kind is IRNodeKind.SECTION
    )
    assert direct_labels == ("2",)
    assert inner_section.label not in direct_labels


def test_top1_duplicate_sibling_wrappers_first_match_wins() -> None:
    """W4A-TOP1-SYN: duplicate transparent carriers — helper prefers first sibling only."""
    first = _provisions_wrapper(
        IRNode(kind=IRNodeKind.SECTION, label="1", text="first wrapper"),
    )
    second = _provisions_wrapper(
        IRNode(kind=IRNodeKind.SECTION, label="2", text="second wrapper"),
    )
    body = IRNode(kind=IRNodeKind.BODY, children=(first, second))

    wrapper_paths = find_all(body, "hcontainer", "")
    assert len(wrapper_paths) == 2

    chosen = find_provisions_parent(body)
    assert chosen == (("hcontainer", ""),)
    assert body.children[0] is first
    assert body.children[1] is second


def test_top2_heterogeneous_body_roots_have_no_shared_provisions_parent() -> None:
    """W4B-TOP2-SYN: direct section + chapter at BODY — no invented common wrapper."""
    body = IRNode(
        kind=IRNodeKind.BODY,
        children=(
            IRNode(kind=IRNodeKind.SECTION, label="1", text="bare operative"),
            IRNode(
                kind=IRNodeKind.CHAPTER,
                label="1",
                children=(
                    IRNode(kind=IRNodeKind.SECTION, label="2", text="chapter-hosted"),
                ),
            ),
        ),
    )

    assert find_provisions_parent(body) == ()
    bare_sections = find_all(body, "section", "1")
    assert len(bare_sections) == 1
    assert bare_sections[0] == (("section", "1"),)


def test_top3_attachment_compartment_does_not_hide_section_from_find_all() -> None:
    """W4C-TOP3-SYN: section-shaped node under ``attachments`` remains a global lookup hit."""
    annex_section = IRNode(kind=IRNodeKind.SECTION, label="9", text="annex-shaped operative")
    body = IRNode(
        kind=IRNodeKind.BODY,
        children=(
            _provisions_wrapper(
                IRNode(kind=IRNodeKind.SECTION, label="1", text="operative"),
            ),
            _attachments(annex_section),
        ),
    )

    assert find_provisions_parent(body) == (("hcontainer", ""),)
    annex_hits = find_all(body, "section", "9")
    assert annex_hits == [(("hcontainer", ""), ("section", "9"))]
    assert annex_hits[0][0] != find_provisions_parent(body)


def test_w4f_explicit_absent_rejects_repeal_and_second_insert() -> None:
    """W4F-NEG-SYN: ``ABSENT`` ≠ repealable slot; tombstone is a distinct occupancy class."""
    assert (
        validate_transition(OccupancyAction.INSERT, OccupancyClass.ABSENT)
        is OccupancyClass.SUBSTANTIVE
    )
    with pytest.raises(InvalidOccupancyTransition):
        validate_transition(OccupancyAction.REPEAL, OccupancyClass.ABSENT)
    with pytest.raises(InvalidOccupancyTransition):
        validate_transition(OccupancyAction.INSERT, OccupancyClass.SUBSTANTIVE)

    assert (
        validate_transition(OccupancyAction.REPEAL, OccupancyClass.SUBSTANTIVE)
        is OccupancyClass.TOMBSTONE
    )
    assert OccupancyClass.TOMBSTONE is not OccupancyClass.ABSENT
