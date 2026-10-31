"""Interaction review 2026-10-30, timeline issues 04.5, 04.6, and 05.4.

Production path is ``materialize_pit_ex``. Direct timelines skip compile; the
defects are in PIT materialization, not in landing.
"""

from __future__ import annotations

from typing import Literal

from lawvm.core.ir import (
    IRNode,
    IRStatute,
    LegalAddress,
    LegalOperation,
    OperationSource,
    ProvisionTimeline,
    ProvisionVersion,
)
from lawvm.core.ir_helpers import irnode_to_text
from lawvm.core.provenance import MigrationEvent
from lawvm.core.semantic_types import IRNodeKind, StructuralAction
from lawvm.core.temporal import ActivationRule, TemporalEvent, TemporalScope
from lawvm.core.timeline import compile_timelines_ex, materialize_pit, materialize_pit_ex
from lawvm.core.timeline_occurrence import _iter_timeline_base_seed_nodes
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


def _section_texts(body: IRNode) -> dict[tuple[tuple[str, str], ...], str]:
    found: dict[tuple[tuple[str, str], ...], str] = {}

    def walk(node: IRNode, path: tuple[tuple[str, str], ...]) -> None:
        for child in node.children:
            if child.label is None:
                walk(child, path)
                continue
            child_path = path + ((child.kind.value, child.label),)
            if child.kind is IRNodeKind.SECTION:
                found[child_path] = child.text or ""
            walk(child, child_path)

    walk(body, ())
    return found


def _assert_kept_at_addresses(
    timelines: dict[LegalAddress, ProvisionTimeline],
    expected: dict[tuple[tuple[str, str], ...], str],
    *,
    absent: tuple[str, ...] = (),
) -> MaterializationResult:
    result = materialize_pit_ex(timelines, _AS_OF)
    statute = materialize_pit(timelines, _AS_OF)
    for carrier in (result.statute.body, statute.body):
        texts = _section_texts(carrier)
        for path, text in expected.items():
            assert texts[path] == text
        rendered = irnode_to_text(carrier)
        for missing in absent:
            assert missing not in rendered
    assert result.materialization_status == "materialized"
    assert _filter_issues(result) == []
    assert all(issue.kind != "ambiguous_suffix" for issue in result.issues)
    return result


def test_unique_qualified_section_keeps_body_and_qualified_text() -> None:
    """A shared label does not move the later body text onto the qualified address."""

    body = LegalAddress(path=(("section", "1"),))
    qualified = LegalAddress(path=(("chapter", "1"), ("section", "1")))
    body_versions = (
        _version(text="BODY_OLD", effective="2020-01-01", source_id="2020/1", label="1"),
        _version(text="BODY_NEW", effective="2023-01-01", source_id="2023/1", label="1"),
    )
    qualified_version = _version(
        text="QUALIFIED_KEEP",
        effective="2021-01-01",
        source_id="2021/1",
        label="1",
    )
    expected = {
        (("section", "1"),): "BODY_NEW",
        (("chapter", "1"), ("section", "1")): "QUALIFIED_KEEP",
    }
    for pairs in (
        ((body, body_versions), (qualified, (qualified_version,))),
        ((qualified, (qualified_version,)), (body, body_versions)),
    ):
        timelines = {
            address: ProvisionTimeline(address=address, versions=versions)
            for address, versions in pairs
        }
        result = _assert_kept_at_addresses(
            timelines,
            expected,
            absent=("BODY_OLD",),
        )
        _assert_filter_conservation(result, timeline_count=2)
        assert "body_level_section_absorbed_by_unique_qualified_section" not in (
            issue.message for issue in result.issues
        )


def test_different_qualified_label_keeps_both_texts() -> None:
    body = LegalAddress(path=(("section", "1"),))
    qualified = LegalAddress(path=(("chapter", "1"), ("section", "2")))
    timelines = {
        body: ProvisionTimeline(
            address=body,
            versions=(
                _version(text="BODY_OLD", effective="2020-01-01", source_id="2020/1", label="1"),
                _version(text="BODY_NEW", effective="2023-01-01", source_id="2023/1", label="1"),
            ),
        ),
        qualified: ProvisionTimeline(
            address=qualified,
            versions=(
                _version(
                    text="OTHER_KEEP",
                    effective="2021-01-01",
                    source_id="2021/1",
                    label="2",
                ),
            ),
        ),
    }
    _assert_kept_at_addresses(
        timelines,
        {
            (("section", "1"),): "BODY_NEW",
            (("chapter", "1"), ("section", "2")): "OTHER_KEEP",
        },
    )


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
    expected = {
        (("section", "5"),): "newer-body",
        (("chapter", "1"), ("section", "5")): "chapter-one",
        (("chapter", "2"), ("section", "5")): "chapter-two",
    }
    texts = []
    for rows in orders:
        result = _materialize(rows)
        statute = materialize_pit(_timelines(rows), _AS_OF)
        texts.append(_body_text(result))
        assert _section_texts(result.statute.body) == expected
        assert _section_texts(statute.body) == expected
        assert result.materialization_status == "materialized"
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
    assert _section_texts(result.statute.body) == {
        (("part", "2"), ("section", "5")): "part-two",
        (("section", "5"),): "older-body",
        (("part", "1"), ("section", "5")): "part-one",
    }
    assert result.materialization_status == "materialized"
    assert [issue for issue in result.issues if issue.kind == "ambiguous_suffix"] == []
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


def test_unique_deeper_label_keeps_the_shallow_section() -> None:
    shallow = LegalAddress(path=(("chapter", "9"), ("section", "5")))
    deeper = LegalAddress(path=(("part", "1"), ("chapter", "1"), ("section", "5")))
    parent = deeper.parent()
    assert parent is not None
    rows = [
        _container(LegalAddress(path=(("part", "1"),)), "2018/1"),
        _container(parent, "2018/1"),
        (shallow, _version(text="shallow-live", effective="2020-01-01", source_id="2020/1")),
        (deeper, _version(text="deeper-live", effective="2019-01-01", source_id="2019/1")),
    ]
    result = _materialize(rows)
    statute = materialize_pit(_timelines(rows), _AS_OF)
    expected = {
        (("chapter", "9"), ("section", "5")): "shallow-live",
        (("part", "1"), ("chapter", "1"), ("section", "5")): "deeper-live",
    }
    assert _section_texts(result.statute.body) == expected
    assert _section_texts(statute.body) == expected
    assert "shallow_section_absorbed_by_unique_deeper_label" not in (
        issue.message for issue in result.issues
    )
    assert _filter_issues(result) == []
    _assert_filter_conservation(result, timeline_count=4)


def test_body_tombstone_removes_the_base_section_beside_a_qualified_section() -> None:
    """A repeal of the body section must not let the base node leak back."""

    base = IRStatute(
        statute_id="test/body-tombstone",
        title="Body tombstone",
        body=IRNode(
            kind=IRNodeKind.BODY,
            children=(
                IRNode(kind=IRNodeKind.SECTION, label="1", text="BASE_LEAK"),
                IRNode(
                    kind=IRNodeKind.CHAPTER,
                    label="1",
                    children=(
                        IRNode(kind=IRNodeKind.SECTION, label="1", text="QUALIFIED_KEEP"),
                    ),
                ),
            ),
        ),
    )
    source = OperationSource(
        statute_id="2024/1",
        enacted="2024-01-01",
        effective="2024-01-01",
    )
    repeal = LegalOperation(
        op_id="repeal-section-1",
        sequence=1,
        action=StructuralAction.REPEAL,
        target=LegalAddress(path=(("section", "1"),)),
        source=source,
        group_id="repeal-section-1",
    )
    event = TemporalEvent(
        event_id="repeal-section-1:commence",
        group_id="repeal-section-1",
        kind="commence",
        effective="2024-01-01",
        activation_rule=ActivationRule(kind="fixed_date", effective_date="2024-01-01"),
        scope=TemporalScope(target_statute=base.statute_id),
        source=source,
    )
    compiled = compile_timelines_ex(
        base,
        [repeal],
        base_date="2020-01-01",
        temporal_events=(event,),
    )
    assert compiled.absence_admission_context is not None
    pit = materialize_pit(
        compiled.timelines,
        "2024-06-01",
        base=base,
        admission_context=compiled.absence_admission_context,
    )
    texts = _section_texts(pit.body)
    assert (("section", "1"),) not in texts
    assert "BASE_LEAK" not in irnode_to_text(pit.body)
    assert texts[(("chapter", "1"), ("section", "1"))] == "QUALIFIED_KEEP"


def test_explicit_migration_moves_selected_text_without_label_absorption() -> None:
    """An explicit migration may still move state; label equality does not."""

    source = LegalAddress(path=(("section", "1"),))
    destination = LegalAddress(path=(("chapter", "1"), ("section", "9")))
    timelines = {
        source: ProvisionTimeline(
            address=source,
            versions=(
                _version(text="MOVED_TEXT", effective="2022-01-01", source_id="2022/1", label="1"),
            ),
        ),
    }
    migration = MigrationEvent(
        event_id="mig:section-1-to-chapter",
        kind="move",
        from_address=source,
        to_address=destination,
        effective="2023-01-01",
        source_statute="2022/1",
    )
    result = materialize_pit_ex(
        timelines,
        _AS_OF,
        migration_events=(migration,),
    )
    statute = materialize_pit(
        timelines,
        _AS_OF,
        migration_events=(migration,),
    )
    expected = {(("chapter", "1"), ("section", "9")): "MOVED_TEXT"}
    assert _section_texts(result.statute.body) == expected
    assert _section_texts(statute.body) == expected
    assert (("section", "1"),) not in _section_texts(statute.body)
    assert result.materialization_status == "materialized"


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


def _text_count(nodes: IRNode | tuple[IRNode, ...], text: str) -> int:
    sequence = nodes if isinstance(nodes, tuple) else (nodes,)
    count = 0
    for node in sequence:
        if node.text == text:
            count += 1
        count += _text_count(node.children, text)
    return count


def _appendix_statute(*, body_appendix: str | None = None) -> IRStatute:
    body_children: list[IRNode] = [
        IRNode(kind=IRNodeKind.SECTION, label="9", text="BODY_OLD"),
    ]
    if body_appendix is not None:
        body_children.append(
            IRNode(kind=IRNodeKind.APPENDIX, label="B", text=body_appendix)
        )
    return IRStatute(
        statute_id="test/appendix-compartment",
        title="Appendix compartment",
        body=IRNode(kind=IRNodeKind.BODY, children=tuple(body_children)),
        supplements=(
            IRNode(
                kind=IRNodeKind.APPENDIX,
                label="A",
                children=(
                    IRNode(
                        kind=IRNodeKind.CHAPTER,
                        label="1",
                        children=(
                            IRNode(
                                kind=IRNodeKind.SECTION,
                                label="1",
                                text="APPENDIX_KEEP",
                            ),
                        ),
                    ),
                ),
            ),
        ),
    )


def _timelines_from_base_seed(
    base: IRStatute,
) -> dict[LegalAddress, ProvisionTimeline]:
    return {
        address: ProvisionTimeline(
            address=address,
            versions=(
                ProvisionVersion(
                    effective="2020-01-01",
                    enacted="2020-01-01",
                    content=node,
                ),
            ),
        )
        for address, node in _iter_timeline_base_seed_nodes(base)
    }


def _assert_appendix_once(statute: IRStatute, *, body_text: str) -> None:
    assert _section_texts(statute.body)[(("section", "9"),)] == body_text
    assert _text_count(statute.body, "APPENDIX_KEEP") == 0
    assert _text_count(statute.supplements, "APPENDIX_KEEP") == 1
    assert [node.label for node in statute.supplements] == ["A"]


def test_base_seed_iterator_keeps_the_appendix_out_of_the_body() -> None:
    """No operations and no migrations: the seeded appendix stays a supplement."""

    base = _appendix_statute()
    timelines = _timelines_from_base_seed(base)
    appendix_section = LegalAddress(
        path=(("appendix", "A"), ("chapter", "1"), ("section", "1")),
        root="supplements",
    )
    assert appendix_section in timelines
    assert timelines[appendix_section].versions[0].content is not None
    assert timelines[appendix_section].versions[0].content.text == "APPENDIX_KEEP"
    pit = materialize_pit(timelines, _AS_OF, base=base)
    _assert_appendix_once(pit, body_text="BODY_OLD")


def test_body_only_update_does_not_copy_the_seeded_appendix() -> None:
    base = _appendix_statute()
    timelines = _timelines_from_base_seed(base)
    body = LegalAddress(path=(("section", "9"),))
    seeded = timelines[body].versions[0]
    timelines[body] = ProvisionTimeline(
        address=body,
        versions=(
            seeded,
            ProvisionVersion(
                effective="2023-01-01",
                enacted="2023-01-01",
                content=IRNode(kind=IRNodeKind.SECTION, label="9", text="BODY_NEW"),
                source=OperationSource(
                    statute_id="2023/1",
                    enacted="2023-01-01",
                    effective="2023-01-01",
                ),
            ),
        ),
    )
    pit = materialize_pit(timelines, _AS_OF, base=base)
    _assert_appendix_once(pit, body_text="BODY_NEW")


def test_explicit_supplements_root_places_the_appendix_once() -> None:
    base = _appendix_statute()
    body = LegalAddress(path=(("section", "9"),))
    appendix = LegalAddress(path=(("appendix", "A"),), root="supplements")
    timelines = {
        body: ProvisionTimeline(
            address=body,
            versions=(
                _version(text="BODY_OLD", effective="2020-01-01", source_id="2020/1", label="9"),
            ),
        ),
        appendix: ProvisionTimeline(
            address=appendix,
            versions=(
                ProvisionVersion(
                    effective="2020-01-01",
                    enacted="2020-01-01",
                    content=base.supplements[0],
                ),
            ),
        ),
    }
    pit = materialize_pit(timelines, _AS_OF, base=base)
    _assert_appendix_once(pit, body_text="BODY_OLD")


def test_body_appendix_is_not_removed_by_a_supplement_kind_heuristic() -> None:
    base = _appendix_statute(body_appendix="BODY_APPENDIX")
    timelines = _timelines_from_base_seed(base)
    body_appendix = LegalAddress(path=(("appendix", "B"),))
    supplement_appendix = LegalAddress(path=(("appendix", "A"),), root="supplements")
    assert body_appendix in timelines
    assert supplement_appendix in timelines
    pit = materialize_pit(timelines, _AS_OF, base=base)
    _assert_appendix_once(pit, body_text="BODY_OLD")
    assert _text_count(pit.body, "BODY_APPENDIX") == 1
    assert _text_count(pit.supplements, "BODY_APPENDIX") == 0
