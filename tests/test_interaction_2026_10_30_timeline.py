"""Interaction review 2026-10-30, timeline issues 04.5, 04.6, and 05.4.

Production path is ``materialize_pit_ex``. Direct timelines skip compile; the
defects are in PIT materialization, not in landing.
"""

from __future__ import annotations

from typing import Literal

from lawvm.core.ir import (
    IRNode,
    LegalAddress,
    OperationSource,
    ProvisionTimeline,
    ProvisionVersion,
)
from lawvm.core.ir_helpers import irnode_to_text
from lawvm.core.semantic_types import IRNodeKind
from lawvm.core.timeline import materialize_pit_ex
from lawvm.core.timeline_results import MaterializationResult

_FILTER = "selected_address_filtered_from_active_set"
_AS_OF = "2024-01-01"


def _version(
    *,
    text: str,
    effective: str,
    source_id: str,
    kind: IRNodeKind = IRNodeKind.SECTION,
    label: str = "5",
    sequence: int = 0,
    ownership: str = "node_only",
    variant: Literal["permanent", "temporary"] = "permanent",
    children: tuple[IRNode, ...] = (),
) -> ProvisionVersion:
    return ProvisionVersion(
        effective=effective,
        enacted=effective,
        variant_kind=variant,
        operation_sequence=sequence,
        snapshot_ownership=ownership,
        content=IRNode(kind=kind, label=label, text=text, children=children),
        source=OperationSource(
            statute_id=source_id,
            enacted=effective,
            effective=effective,
        ),
    )


def _timelines(
    rows: list[tuple[LegalAddress, ProvisionVersion]],
) -> dict[LegalAddress, ProvisionTimeline]:
    return {
        address: ProvisionTimeline(address=address, versions=(version,))
        for address, version in rows
    }


def _materialize(
    rows: list[tuple[LegalAddress, ProvisionVersion]],
) -> MaterializationResult:
    return materialize_pit_ex(_timelines(rows), _AS_OF)


def _filter_issues(result: MaterializationResult) -> list:
    return [issue for issue in result.issues if issue.kind == _FILTER]


def _assert_filter_conservation(
    result: MaterializationResult,
    *,
    timeline_count: int,
) -> None:
    assert result.certificate is not None
    dropped = _filter_issues(result)
    assert result.certificate.selected_address_count + len(dropped) == timeline_count
    assert len({issue.address for issue in dropped}) == len(dropped)


def _body_text(result: MaterializationResult) -> str:
    return irnode_to_text(result.statute.body)


def test_unique_qualified_section_absorbs_newer_body_and_receipts_the_drop() -> None:
    body = LegalAddress(path=(("section", "5"),))
    qualified = LegalAddress(path=(("chapter", "1"), ("section", "5")))
    rows = [
        (body, _version(text="newer-body", effective="2022-01-01", source_id="2022/1")),
        (
            qualified,
            _version(text="older-placed", effective="2020-01-01", source_id="2020/1"),
        ),
    ]
    result = _materialize(rows)
    text = _body_text(result)
    assert "newer-body" in text
    assert "older-placed" not in text
    assert result.materialization_status == "materialized"
    _assert_filter_conservation(result, timeline_count=2)
    dropped = _filter_issues(result)
    assert [issue.address for issue in dropped] == [body]
    assert "body_level_section_absorbed_by_unique_qualified_section" in dropped[0].message
    assert dropped[0].blocking is False
    assert all(issue.kind != "ambiguous_suffix" for issue in result.issues)


def test_shared_label_does_not_follow_insertion_order_or_copy_the_body() -> None:
    body = LegalAddress(path=(("section", "5"),))
    first = LegalAddress(path=(("chapter", "1"), ("section", "5")))
    second = LegalAddress(path=(("chapter", "2"), ("section", "5")))
    body_version = _version(text="newer-body", effective="2023-01-01", source_id="2023/1")
    first_version = _version(text="chapter-one", effective="2020-01-01", source_id="2020/1")
    second_version = _version(text="chapter-two", effective="2021-01-01", source_id="2021/1")
    orders = [
        [(body, body_version), (first, first_version), (second, second_version)],
        [(first, first_version), (second, second_version), (body, body_version)],
        [(second, second_version), (first, first_version), (body, body_version)],
    ]
    texts = []
    for rows in orders:
        result = _materialize(rows)
        text = _body_text(result)
        texts.append(text)
        assert "chapter-one" in text
        assert "chapter-two" in text
        assert "newer-body" in text
        assert result.materialization_status == "degraded_timeline_issues"
        suffix = [issue for issue in result.issues if issue.kind == "ambiguous_suffix"]
        assert [issue.address for issue in suffix] == [body]
        assert suffix[0].blocking is True
        assert _filter_issues(result) == []
        assert result.certificate is not None
        assert result.certificate.selected_address_count == 3
        assert body not in result.ambiguous_addresses
        _assert_filter_conservation(result, timeline_count=3)
    assert len(set(texts)) == 1


def test_duplicate_body_keeps_both_part_qualified_sections() -> None:
    body = LegalAddress(path=(("section", "5"),))
    first = LegalAddress(path=(("part", "1"), ("section", "5")))
    second = LegalAddress(path=(("part", "2"), ("section", "5")))
    result = _materialize(
        [
            (second, _version(text="part-two", effective="2021-01-01", source_id="2021/2")),
            (body, _version(text="older-body", effective="2019-01-01", source_id="2019/1")),
            (first, _version(text="part-one", effective="2020-01-01", source_id="2020/1")),
        ]
    )
    text = _body_text(result)
    assert "part-one" in text
    assert "part-two" in text
    assert "older-body" in text
    assert [issue.address for issue in result.issues if issue.kind == "ambiguous_suffix"] == [
        body
    ]
    _assert_filter_conservation(result, timeline_count=3)


def _container(address: LegalAddress, source_id: str) -> tuple[LegalAddress, ProvisionVersion]:
    kind_name, label = address.path[-1]
    kind = IRNodeKind(kind_name)
    return (
        address,
        _version(
            text="",
            effective="2018-01-01",
            source_id=source_id,
            kind=kind,
            label=label,
        ),
    )


def test_two_deeper_labels_do_not_collapse_the_shallow_section() -> None:
    shallow = LegalAddress(path=(("chapter", "9"), ("section", "5")))
    deeper_a = LegalAddress(
        path=(("part", "1"), ("chapter", "1"), ("section", "5"))
    )
    deeper_b = LegalAddress(
        path=(("part", "2"), ("chapter", "1"), ("section", "5"))
    )
    deeper_a_parent = deeper_a.parent()
    deeper_b_parent = deeper_b.parent()
    assert deeper_a_parent is not None and deeper_b_parent is not None
    rows = [
        _container(LegalAddress(path=(("part", "1"),)), "2018/1"),
        _container(deeper_a_parent, "2018/1"),
        _container(LegalAddress(path=(("part", "2"),)), "2018/2"),
        _container(deeper_b_parent, "2018/2"),
        (shallow, _version(text="shallow-live", effective="2020-01-01", source_id="2020/1")),
        (deeper_a, _version(text="deeper-a", effective="2021-01-01", source_id="2021/1")),
        (deeper_b, _version(text="deeper-b", effective="2022-01-01", source_id="2022/1")),
    ]
    result = _materialize(rows)
    text = _body_text(result)
    assert "shallow-live" in text
    assert "deeper-a" in text
    assert "deeper-b" in text
    assert _filter_issues(result) == []
    _assert_filter_conservation(result, timeline_count=len(rows))


def test_unique_deeper_label_collapse_receipts_the_shallow_address() -> None:
    shallow = LegalAddress(path=(("chapter", "9"), ("section", "5")))
    deeper = LegalAddress(path=(("part", "1"), ("chapter", "1"), ("section", "5")))
    parent = deeper.parent()
    assert parent is not None
    result = _materialize(
        [
            _container(LegalAddress(path=(("part", "1"),)), "2018/1"),
            _container(parent, "2018/1"),
            (shallow, _version(text="shallow-live", effective="2020-01-01", source_id="2020/1")),
            (deeper, _version(text="deeper-live", effective="2019-01-01", source_id="2019/1")),
        ]
    )
    text = _body_text(result)
    assert "shallow-live" not in text
    assert "deeper-live" in text
    dropped = _filter_issues(result)
    assert [issue.address for issue in dropped] == [shallow]
    assert "shallow_section_absorbed_by_unique_deeper_label" in dropped[0].message
    _assert_filter_conservation(result, timeline_count=4)


def test_parent_replacement_mask_receipts_the_child() -> None:
    parent = LegalAddress(path=(("section", "1"),))
    child = LegalAddress(path=(("section", "1"), ("subsection", "1")))
    result = _materialize(
        [
            (
                parent,
                _version(
                    text="parent-replacement",
                    effective="2022-01-01",
                    source_id="2022/1",
                    label="1",
                    ownership="complete_subtree",
                    children=(
                        IRNode(
                            kind=IRNodeKind.SUBSECTION,
                            label="1",
                            text="carried-child",
                        ),
                    ),
                ),
            ),
            (
                child,
                _version(
                    text="stale-child",
                    effective="2020-01-01",
                    source_id="2020/1",
                    kind=IRNodeKind.SUBSECTION,
                    label="1",
                ),
            ),
        ]
    )
    text = _body_text(result)
    assert "parent-replacement" in text
    assert "stale-child" not in text
    dropped = _filter_issues(result)
    assert [issue.address for issue in dropped] == [child]
    assert "parent_snapshot_masks_descendant" in dropped[0].message
    _assert_filter_conservation(result, timeline_count=2)


def test_temporary_ancestor_mask_receipts_the_permanent_descendant() -> None:
    parent = LegalAddress(path=(("section", "1"),))
    child = LegalAddress(path=(("section", "1"), ("subsection", "1")))
    result = _materialize(
        [
            (
                parent,
                _version(
                    text="temporary-parent",
                    effective="2021-01-01",
                    source_id="2021/1",
                    label="1",
                    variant="temporary",
                ),
            ),
            (
                child,
                _version(
                    text="older-permanent-child",
                    effective="2020-01-01",
                    source_id="2020/1",
                    kind=IRNodeKind.SUBSECTION,
                    label="1",
                ),
            ),
        ]
    )
    text = _body_text(result)
    assert "temporary-parent" in text
    assert "older-permanent-child" not in text
    dropped = _filter_issues(result)
    assert [issue.address for issue in dropped] == [child]
    assert "temporary_ancestor_masks_permanent_descendant" in dropped[0].message
    _assert_filter_conservation(result, timeline_count=2)


def _section_snapshot_rows(
    *,
    parent_source: str,
    child_source: str,
    parent_sequence: int,
    child_sequence: int,
    parent_effective: str = "2021-01-01",
    child_effective: str = "2021-01-01",
    ownership: str = "complete_subtree",
    include_child_path: bool = True,
) -> list[tuple[LegalAddress, ProvisionVersion]]:
    parent = LegalAddress(path=(("section", "1"),))
    child = LegalAddress(path=(("section", "1"), ("subsection", "1")))
    children = (
        (
            IRNode(kind=IRNodeKind.SUBSECTION, label="1", text="embedded-child"),
        )
        if include_child_path
        else ()
    )
    return [
        (
            parent,
            _version(
                text="parent-snapshot",
                effective=parent_effective,
                source_id=parent_source,
                label="1",
                sequence=parent_sequence,
                ownership=ownership,
                children=children,
            ),
        ),
        (
            child,
            _version(
                text="child-own",
                effective=child_effective,
                source_id=child_source,
                kind=IRNodeKind.SUBSECTION,
                label="1",
                sequence=child_sequence,
            ),
        ),
    ]


def test_cross_source_equal_date_sequence_does_not_mask_the_descendant() -> None:
    result = _materialize(
        _section_snapshot_rows(
            parent_source="2021/1",
            child_source="2021/2",
            parent_sequence=9,
            child_sequence=1,
        )
    )
    text = _body_text(result)
    assert "child-own" in text
    assert _filter_issues(result) == []
    _assert_filter_conservation(result, timeline_count=2)


def test_same_source_equal_date_sequence_still_masks_a_carried_child() -> None:
    child = LegalAddress(path=(("section", "1"), ("subsection", "1")))
    result = _materialize(
        _section_snapshot_rows(
            parent_source="2021/1",
            child_source="2021/1",
            parent_sequence=9,
            child_sequence=1,
        )
    )
    text = _body_text(result)
    assert "child-own" not in text
    assert "embedded-child" in text
    dropped = _filter_issues(result)
    assert [issue.address for issue in dropped] == [child]
    _assert_filter_conservation(result, timeline_count=2)


def test_later_date_still_masks_across_sources() -> None:
    child = LegalAddress(path=(("section", "1"), ("subsection", "1")))
    result = _materialize(
        _section_snapshot_rows(
            parent_source="2022/1",
            child_source="2021/2",
            parent_sequence=1,
            child_sequence=9,
            parent_effective="2022-01-01",
            child_effective="2021-01-01",
        )
    )
    text = _body_text(result)
    assert "child-own" not in text
    dropped = _filter_issues(result)
    assert [issue.address for issue in dropped] == [child]


def test_incomplete_snapshot_and_missing_relative_path_do_not_use_sequence() -> None:
    """The sequence tie-break still requires a complete snapshot and a real path.

    A section parent with no carried child is not the same-source section
    snapshot mask. A chapter parent is outside that mask, so node-only
    ownership is decided only by the descendant-overlay clock.
    """

    missing_path = _materialize(
        _section_snapshot_rows(
            parent_source="2021/1",
            child_source="2021/1",
            parent_sequence=9,
            child_sequence=1,
            include_child_path=False,
        )
    )
    assert "child-own" in _body_text(missing_path)
    assert _filter_issues(missing_path) == []

    chapter = LegalAddress(path=(("chapter", "1"),))
    section = LegalAddress(path=(("chapter", "1"), ("section", "5")))
    node_only = _materialize(
        [
            (
                chapter,
                _version(
                    text="",
                    effective="2021-01-01",
                    source_id="2021/1",
                    kind=IRNodeKind.CHAPTER,
                    label="1",
                    sequence=9,
                    ownership="node_only",
                    children=(
                        IRNode(kind=IRNodeKind.SECTION, label="5", text="embedded-section"),
                    ),
                ),
            ),
            (
                section,
                _version(
                    text="child-own",
                    effective="2021-01-01",
                    source_id="2021/1",
                    sequence=1,
                ),
            ),
        ]
    )
    assert "child-own" in _body_text(node_only)
    assert _filter_issues(node_only) == []


def test_chapter_same_source_sequence_suppresses_and_cross_source_does_not() -> None:
    chapter = LegalAddress(path=(("chapter", "1"),))
    section = LegalAddress(path=(("chapter", "1"), ("section", "5")))

    def rows(child_source: str) -> list[tuple[LegalAddress, ProvisionVersion]]:
        return [
            (
                chapter,
                _version(
                    text="",
                    effective="2021-01-01",
                    source_id="2021/1",
                    kind=IRNodeKind.CHAPTER,
                    label="1",
                    sequence=9,
                    ownership="complete_subtree",
                    children=(
                        IRNode(kind=IRNodeKind.SECTION, label="5", text="embedded-section"),
                    ),
                ),
            ),
            (
                section,
                _version(
                    text="child-own",
                    effective="2021-01-01",
                    source_id=child_source,
                    sequence=1,
                ),
            ),
        ]

    same = _materialize(rows("2021/1"))
    assert "child-own" not in _body_text(same)
    assert "embedded-section" in _body_text(same)
    other = _materialize(rows("2021/9"))
    assert "child-own" in _body_text(other)
    assert _filter_issues(other) == []
