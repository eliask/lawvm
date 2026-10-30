"""Base-less PIT must graft a selected grandchild through an unlabeled carrier.

``materialize_body`` passes no prefix index when there is no base. That
absence is not an empty descendant set: the selected item stays in the
active population and must replace the stale item carried under the
unlabeled intro. A built prefix set already did this; both paths are the
production ``materialize_pit_ex`` consumer.
"""

from __future__ import annotations

from lawvm.core.ir import (
    IRNode,
    IRStatute,
    LegalAddress,
    ProvisionTimeline,
    ProvisionVersion,
)
from lawvm.core.ir_helpers import irnode_to_text
from lawvm.core.semantic_types import IRNodeKind
from lawvm.core.timeline import materialize_pit_ex
from lawvm.core.timeline_results import MaterializationResult

_AS_OF = "2023-01-01"
_FILTER = "selected_address_filtered_from_active_set"
_SECTION = LegalAddress(path=(("section", "1"),))
_ITEM = LegalAddress(
    path=(("section", "1"), ("subsection", "1"), ("item", "a")),
)


def _version(content: IRNode) -> ProvisionVersion:
    return ProvisionVersion(
        effective=_AS_OF,
        enacted=_AS_OF,
        content=content,
    )


def _section_with_stale_item() -> IRNode:
    return IRNode(
        kind=IRNodeKind.SECTION,
        label="1",
        children=(
            IRNode(
                kind=IRNodeKind.INTRO,
                children=(
                    IRNode(
                        kind=IRNodeKind.SUBSECTION,
                        label="1",
                        children=(
                            IRNode(
                                kind=IRNodeKind.ITEM,
                                label="a",
                                text="stale-item",
                            ),
                        ),
                    ),
                ),
            ),
        ),
    )


def _timelines() -> dict[LegalAddress, ProvisionTimeline]:
    rows = (
        (_SECTION, _section_with_stale_item()),
        (
            _ITEM,
            IRNode(kind=IRNodeKind.ITEM, label="a", text="live-item"),
        ),
    )
    return {address: ProvisionTimeline(address=address, versions=(_version(content),)) for address, content in rows}


def _assert_live_grandchild(result: MaterializationResult) -> None:
    assert result.certificate is not None
    assert result.certificate.selected_address_count == 2
    assert not any(issue.kind == _FILTER for issue in result.issues)
    assert irnode_to_text(result.statute.body) == "live-item"
    assert "stale-item" not in irnode_to_text(result.statute.body)
    assert not any(node.attrs.get("lawvm_repeal_placeholder") == "1" for node in _walk(result.statute.body))


def _walk(node: IRNode) -> tuple[IRNode, ...]:
    found = [node]
    for child in node.children:
        found.extend(_walk(child))
    return tuple(found)


def _find(node: IRNode, kind: IRNodeKind, label: str) -> IRNode | None:
    if node.kind is kind and node.label == label:
        return node
    for child in node.children:
        found = _find(child, kind, label)
        if found is not None:
            return found
    return None


def test_baseless_pit_grafts_selected_grandchild_under_unlabeled_intro() -> None:
    """No base and an IRStatute base both materialize the selected item."""

    timelines = _timelines()
    baseless = materialize_pit_ex(timelines, _AS_OF)
    based = materialize_pit_ex(
        timelines,
        _AS_OF,
        base=IRStatute(
            statute_id="synthetic/baseless-grandchild",
            title="",
            body=IRNode(
                kind=IRNodeKind.BODY,
                children=(_section_with_stale_item(),),
            ),
        ),
    )

    _assert_live_grandchild(baseless)
    _assert_live_grandchild(based)


def test_duplicate_preservation_index_does_not_graft_unstructured_sibling() -> None:
    """Passing the parent index must not select an item the child does not carry."""

    section_addr = LegalAddress(
        path=(("chapter", "2"), ("division", "2"), ("section", "20")),
    )
    subsection_addr = LegalAddress(
        path=section_addr.path + (("subsection", "1"),),
    )
    item_a = LegalAddress(path=subsection_addr.path + (("item", "a"),))
    item_b = LegalAddress(path=subsection_addr.path + (("item", "b"),))
    selected_section = IRNode(
        kind=IRNodeKind.SECTION,
        label="20",
        text="Section 20",
        children=(
            IRNode(
                kind=IRNodeKind.SUBSECTION,
                label="1",
                text="first",
                children=(IRNode(kind=IRNodeKind.ITEM, label="a", text="stale-a"),),
            ),
            IRNode(kind=IRNodeKind.SUBSECTION, label="2", text="subsection 2"),
            IRNode(kind=IRNodeKind.SUBSECTION, label="1", text="second"),
        ),
    )
    timelines = {
        section_addr: ProvisionTimeline(
            address=section_addr,
            versions=(_version(selected_section),),
        ),
        subsection_addr: ProvisionTimeline(
            address=subsection_addr,
            versions=(_version(IRNode(kind=IRNodeKind.SUBSECTION, label="1", text="override subsection 1")),),
        ),
        item_a: ProvisionTimeline(
            address=item_a,
            versions=(_version(IRNode(kind=IRNodeKind.ITEM, label="a", text="live-a")),),
        ),
        item_b: ProvisionTimeline(
            address=item_b,
            versions=(_version(IRNode(kind=IRNodeKind.ITEM, label="b", text="live-b")),),
        ),
    }
    base = IRStatute(
        statute_id="synthetic/duplicate-preservation-index",
        title="",
        body=IRNode(
            kind=IRNodeKind.BODY,
            children=(
                IRNode(
                    kind=IRNodeKind.CHAPTER,
                    label="2",
                    children=(
                        IRNode(
                            kind=IRNodeKind.DIVISION,
                            label="2",
                            children=(
                                IRNode(
                                    kind=IRNodeKind.SECTION,
                                    label="20",
                                    text="Section 20",
                                ),
                            ),
                        ),
                    ),
                ),
            ),
        ),
    )

    result = materialize_pit_ex(timelines, _AS_OF, base=base)
    section = _find(result.statute.body, IRNodeKind.SECTION, "20")
    assert section is not None
    assert [(child.label, child.text) for child in section.children] == [
        ("1", "first"),
        ("2", "subsection 2"),
        ("1", "second"),
    ]
    assert [(child.label, child.text) for child in section.children[0].children] == [
        ("a", "live-a"),
    ]
    assert section.children[2].children == ()
    assert "live-b" not in irnode_to_text(result.statute.body)
    assert result.certificate is not None
    assert result.certificate.selected_address_count == 4
    assert any(
        issue.kind == "duplicate_selected_address_descendant_overlay" and issue.address == subsection_addr
        for issue in result.issues
    )
    assert not any(issue.kind == _FILTER for issue in result.issues)
