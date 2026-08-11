from __future__ import annotations

from dataclasses import replace

from lawvm.core.ir import IRNode, IRStatute
from lawvm.core.semantic_types import IRNodeKind
from lawvm.tools.uk_structural_comparison_v2 import (
    UKComparisonDisposition,
    compare_snapshots,
    comparison_counts,
    snapshot_from_ir,
)


def _statute(*, body_children: tuple[IRNode, ...], supplements: tuple[IRNode, ...] = ()) -> IRStatute:
    return IRStatute(
        statute_id="ukpga/test/1",
        title="Test",
        body=IRNode(kind=IRNodeKind.BODY, children=body_children),
        supplements=supplements,
    )


def _section(label: str, text: str, *, eid: str | None = None) -> IRNode:
    attrs = {} if eid is None else {"eId": eid}
    return IRNode(kind=IRNodeKind.SECTION, label=label, text=text, attrs=attrs)


def test_rooted_snapshot_keeps_body_and_supplement_same_labels_distinct() -> None:
    body = _section("1", "Body text", eid="body-section-1")
    schedule = IRNode(
        kind=IRNodeKind.SCHEDULE,
        label="1",
        attrs={"eId": "schedule-1"},
        children=(_section("1", "Schedule text", eid="schedule-section-1"),),
    )

    snapshot = snapshot_from_ir(_statute(body_children=(body,), supplements=(schedule,)))

    keys = {node.key.address for node in snapshot.nodes}
    assert any(address.root == "body" for address in keys)
    assert any(address.root == "supplements" for address in keys)
    assert not snapshot.collisions


def test_duplicate_same_label_is_collision_not_traversal_order_winner() -> None:
    snapshot = snapshot_from_ir(
        _statute(
            body_children=(),
            supplements=(
                IRNode(kind=IRNodeKind.SCHEDULE, label="1", attrs={"eId": "schedule-a"}),
                IRNode(kind=IRNodeKind.SCHEDULE, label="1", attrs={"eId": "schedule-b"}),
            ),
        )
    )

    assert len(snapshot.collisions) == 1
    assert snapshot.collisions[0].raw_eids == ("schedule-a", "schedule-b")
    rows = compare_snapshots(snapshot, snapshot)
    assert comparison_counts(rows)[UKComparisonDisposition.COLLISION] == 1


def test_exact_comparison_does_not_delete_punctuation_or_whitespace() -> None:
    replay = snapshot_from_ir(
        _statute(body_children=(_section("1", "2(9)"),))
    )
    oracle = snapshot_from_ir(
        _statute(body_children=(_section("1", "29"),))
    )

    rows = compare_snapshots(replay, oracle)

    assert comparison_counts(rows)[UKComparisonDisposition.TEXT_DIFF] == 1


def test_label_heading_and_own_text_are_separate_components() -> None:
    heading = IRNode(kind=IRNodeKind.HEADING, text="Heading")
    replay = snapshot_from_ir(
        _statute(body_children=(_section("1", "own", eid="s1"),))
    )
    with_heading = snapshot_from_ir(
        _statute(
            body_children=(
                replace(_section("1", "own", eid="s1"), children=(heading,)),
            )
        )
    )

    rows = compare_snapshots(replay, with_heading)
    row = next(row for row in rows if row.key.address.leaf_kind() == "section")
    assert row.disposition is UKComparisonDisposition.TEXT_DIFF
    assert row.replay is not None and row.oracle is not None
    assert row.replay.own_text == row.oracle.own_text
    assert row.replay.heading_text == ""
    assert row.oracle.heading_text == "Heading"


def test_container_topology_difference_is_not_suppressed() -> None:
    replay = snapshot_from_ir(
        _statute(body_children=(_section("1", "own", eid="s1"),))
    )
    oracle = snapshot_from_ir(
        _statute(
            body_children=(
                replace(
                    _section("1", "own", eid="s1"),
                    children=(_section("1", "child", eid="child"),),
                ),
            )
        )
    )

    rows = compare_snapshots(replay, oracle)

    assert comparison_counts(rows)[UKComparisonDisposition.TEXT_DIFF] == 2
    assert comparison_counts(rows)[UKComparisonDisposition.ONLY_ORACLE] == 1
