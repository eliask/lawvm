"""Closed complete overlays install only at a proved relative anchor."""

from typing import Any, cast

from lawvm.core.ir import IRNode, LegalAddress, ProvisionVersion
from lawvm.core.semantic_types import IRNodeKind
from lawvm.core.timeline_materialization import (
    _SNAPSHOT_OWNERSHIP,
    apply_overlays,
    materialize_body,
)
from lawvm.core.timeline_occurrence import TimelineSnapshotOwnership
from lawvm.core.timeline_results import TimelineIssue


def _record_issue(sink: list[TimelineIssue] | None, **kwargs: object) -> None:
    if sink is None:
        return
    kwargs.pop("emit_warnings", None)
    sink.append(TimelineIssue(**cast(Any, kwargs)))


def _texts(node: IRNode) -> list[str | None]:
    return [child.text for child in node.children]


def test_unmatched_label_and_wrong_ordinal_do_not_add_a_child() -> None:
    """A complete parent does not gain an unmatched label or a gap ordinal."""

    parent_address = LegalAddress(path=(("section", "1"),))
    unmatched = LegalAddress(path=(("section", "1"), ("subsection", "9")))
    wrong_ordinal = LegalAddress(
        path=(("section", "1"), ("subsection", "1")),
        ordinals=((1, 3),),
    )
    parent = IRNode(
        kind=IRNodeKind.SECTION,
        label="1",
        children=(IRNode(kind=IRNodeKind.SUBSECTION, label="1", text="only"),),
    )
    unmatched_node = IRNode(kind=IRNodeKind.SUBSECTION, label="9", text="unmatched")
    ordinal_node = IRNode(kind=IRNodeKind.SUBSECTION, label="1", text="ordinal three")
    active: dict[LegalAddress, IRNode | None] = {
        parent_address: parent,
        unmatched: unmatched_node,
        wrong_ordinal: ordinal_node,
    }
    issues: list[TimelineIssue] = []
    token = _SNAPSHOT_OWNERSHIP.set(
        {
            parent_address: TimelineSnapshotOwnership.COMPLETE_SUBTREE,
            unmatched: TimelineSnapshotOwnership.COMPLETE_SUBTREE,
            wrong_ordinal: TimelineSnapshotOwnership.COMPLETE_SUBTREE,
        }
    )
    try:
        result = apply_overlays(
            parent,
            parent_address,
            active,
            issue_sink=issues,
            emit_warnings=False,
            record_issue=_record_issue,
        )
    finally:
        _SNAPSHOT_OWNERSHIP.reset(token)

    assert result is not None
    assert [(child.label, child.text) for child in result.children] == [("1", "only")]
    refused = [issue.address for issue in issues if issue.kind == "missing_replace_target"]
    assert unmatched in refused
    assert wrong_ordinal in refused


def test_wrong_ordinal_is_refused_without_appending_a_second_child() -> None:
    """Ordinal 3 against one child is not installed as a sibling."""

    parent_address = LegalAddress(path=(("section", "1"),))
    wrong_ordinal = LegalAddress(
        path=(("section", "1"), ("subsection", "1")),
        ordinals=((1, 3),),
    )
    parent = IRNode(
        kind=IRNodeKind.SECTION,
        label="1",
        children=(IRNode(kind=IRNodeKind.SUBSECTION, label="1", text="only"),),
    )
    issues: list[TimelineIssue] = []
    result = apply_overlays(
        parent,
        parent_address,
        {
            wrong_ordinal: IRNode(
                kind=IRNodeKind.SUBSECTION,
                label="1",
                text="ordinal three",
            )
        },
        issue_sink=issues,
        emit_warnings=False,
        record_issue=_record_issue,
    )

    assert result is not None
    assert _texts(result) == ["only"]
    assert [issue.kind for issue in issues] == ["missing_replace_target"]
    assert issues[0].address == wrong_ordinal


def test_unique_exact_anchor_still_installs() -> None:
    parent_address = LegalAddress(path=(("section", "1"),))
    child_address = LegalAddress(path=(("section", "1"), ("subsection", "1")))
    parent = IRNode(
        kind=IRNodeKind.SECTION,
        label="1",
        children=(
            IRNode(kind=IRNodeKind.SUBSECTION, label="1", text="old"),
            IRNode(kind=IRNodeKind.SUBSECTION, label="2", text="kept"),
        ),
    )
    issues: list[TimelineIssue] = []
    token = _SNAPSHOT_OWNERSHIP.set(
        {child_address: TimelineSnapshotOwnership.COMPLETE_SUBTREE}
    )
    try:
        result = apply_overlays(
            parent,
            parent_address,
            {
                child_address: IRNode(
                    kind=IRNodeKind.SUBSECTION,
                    label="1",
                    text="new",
                )
            },
            issue_sink=issues,
            emit_warnings=False,
            record_issue=_record_issue,
        )
    finally:
        _SNAPSHOT_OWNERSHIP.reset(token)

    assert result is not None
    assert [(child.label, child.text) for child in result.children] == [
        ("1", "new"),
        ("2", "kept"),
    ]
    assert issues == []


def test_exact_second_duplicate_anchor_still_installs() -> None:
    parent_address = LegalAddress(path=(("section", "1"),), ordinals=((0, 1),))
    child_address = LegalAddress(
        path=(("section", "1"), ("subsection", "1")),
        ordinals=((0, 1), (1, 2)),
    )
    parent = IRNode(
        kind=IRNodeKind.SECTION,
        label="1",
        children=(
            IRNode(kind=IRNodeKind.SUBSECTION, label="1", text="first"),
            IRNode(kind=IRNodeKind.SUBSECTION, label="1", text="second"),
        ),
    )
    issues: list[TimelineIssue] = []
    token = _SNAPSHOT_OWNERSHIP.set(
        {child_address: TimelineSnapshotOwnership.COMPLETE_SUBTREE}
    )
    try:
        result = apply_overlays(
            parent,
            parent_address,
            {
                parent_address: parent,
                child_address: IRNode(
                    kind=IRNodeKind.SUBSECTION,
                    label="1",
                    text="new second",
                ),
            },
            issue_sink=issues,
            emit_warnings=False,
            record_issue=_record_issue,
        )
    finally:
        _SNAPSHOT_OWNERSHIP.reset(token)

    assert result is not None
    assert _texts(result) == ["first", "new second"]
    assert issues == []


def test_complete_duplicate_child_override_still_collapses_with_a_blocking_issue() -> None:
    """The nonordinal complete-child collapse keeps its existing refusal record."""

    chapter_addr = LegalAddress(path=(("chapter", "6"),))
    section_addr = LegalAddress(path=(("chapter", "6"), ("section", "85")))
    chapter = IRNode(
        kind=IRNodeKind.CHAPTER,
        label="6",
        children=(
            IRNode(kind=IRNodeKind.SECTION, label="85", text="older carried section 85"),
            IRNode(kind=IRNodeKind.SECTION, label="85", text="duplicate carried section 85"),
        ),
    )
    replacement = IRNode(kind=IRNodeKind.SECTION, label="85", text="new exact section 85")
    issues: list[TimelineIssue] = []
    body = materialize_body(
        {chapter_addr: chapter, section_addr: replacement},
        {
            section_addr: ProvisionVersion(
                effective="2021-01-01",
                enacted="2021-01-01",
                content=replacement,
                snapshot_ownership="complete_subtree",
            )
        },
        None,
        issue_sink=issues,
        emit_warnings=False,
        record_issue=_record_issue,
        snapshot_ownership={section_addr: TimelineSnapshotOwnership.COMPLETE_SUBTREE},
    )

    sections = [
        child
        for child in body.children[0].children
        if child.kind is IRNodeKind.SECTION
    ]
    assert [(section.label, section.text) for section in sections] == [
        ("85", "new exact section 85")
    ]
    assert any(
        issue.kind == "duplicate_selected_child_replaced_by_exact_child_overlay"
        and issue.address == section_addr
        for issue in issues
    )
