"""Typed repeal-placeholder range consolidation.

``_consolidate_kumottu_range`` merges contiguous ``lawvm_repeal_placeholder``
shells.  It must not scan or write editorial ``on kumottu`` sentences.
"""
from __future__ import annotations

from lawvm.core.ir import IRNode
from lawvm.core.semantic_types import IRNodeKind
from lawvm.finland.post_process import _consolidate_kumottu_range


def _subsection_placeholder(label: str) -> IRNode:
    return IRNode(
        kind=IRNodeKind.SUBSECTION,
        label=label,
        attrs={"lawvm_repeal_placeholder": "1"},
    )


def _section_placeholder(label: str) -> IRNode:
    return IRNode(
        kind=IRNodeKind.SECTION,
        label=label,
        attrs={"lawvm_repeal_placeholder": "1"},
        children=(IRNode(kind=IRNodeKind.NUM, text=f"{label} §"),),
    )


def _p_texts(node: IRNode) -> list[str]:
    out: list[str] = []
    if node.kind == IRNodeKind.P and node.text:
        out.append(node.text)
    for child in node.children:
        out.extend(_p_texts(child))
    return out


def test_contiguous_subsection_repeals_merge_into_range() -> None:
    """3 contiguous momentti repeals in one section collapse to one range."""
    section = IRNode(
        kind=IRNodeKind.SECTION,
        label="5",
        children=(
            IRNode(kind=IRNodeKind.NUM, text="5 §"),
            _subsection_placeholder("2"),
            _subsection_placeholder("3"),
            _subsection_placeholder("4"),
        ),
    )

    result = _consolidate_kumottu_range(section)
    subs = [child for child in result.children if child.kind == IRNodeKind.SUBSECTION]
    assert [sub.label for sub in subs] == ["2–4"]
    assert subs[0].attrs.get("lawvm_repeal_placeholder") == "1"
    assert _p_texts(result) == []


def test_contiguous_section_repeals_merge_into_range() -> None:
    """Section-level repeals under a body collapse to one range.

    Section contiguity is a letter-suffix-shadow rule: a suffixed section
    (``10a``) followed by the next plain number (``11``) sharing the typed
    placeholder marker forms a contiguous run.
    """
    body = IRNode(
        kind=IRNodeKind.BODY,
        children=(
            _section_placeholder("10a"),
            _section_placeholder("11"),
        ),
    )

    result = _consolidate_kumottu_range(body)
    section_children = [c for c in result.children if c.kind == IRNodeKind.SECTION]
    assert len(section_children) == 1, [c.label for c in section_children]
    assert section_children[0].label == "10a–11"
    assert section_children[0].attrs.get("lawvm_repeal_placeholder") == "1"
    assert _p_texts(result) == []


def test_noncontiguous_subsection_repeals_not_merged() -> None:
    """Non-adjacent momentti repeals must remain distinct (no false merge)."""
    section = IRNode(
        kind=IRNodeKind.SECTION,
        label="7",
        children=(
            IRNode(kind=IRNodeKind.NUM, text="7 §"),
            _subsection_placeholder("1"),
            _subsection_placeholder("3"),
        ),
    )

    result = _consolidate_kumottu_range(section)
    subs = [child for child in result.children if child.kind == IRNodeKind.SUBSECTION]
    assert [sub.label for sub in subs] == ["1", "3"]
    assert all(sub.attrs.get("lawvm_repeal_placeholder") == "1" for sub in subs)


def test_editorial_kumottu_sentence_is_not_a_placeholder_proof() -> None:
    """Leftover editorial text does not authorize a merge or rewrite."""
    editorial = IRNode(
        kind=IRNodeKind.SECTION,
        label="5",
        children=(
            IRNode(kind=IRNodeKind.NUM, text="5 §"),
            IRNode(
                kind=IRNodeKind.SUBSECTION,
                label="2",
                children=(
                    IRNode(
                        kind=IRNodeKind.CONTENT,
                        children=(
                            IRNode(
                                kind=IRNodeKind.P,
                                text="5 § 2 momentti on kumottu L:lla 1/2020.",
                            ),
                        ),
                    ),
                ),
            ),
            IRNode(
                kind=IRNodeKind.SUBSECTION,
                label="3",
                children=(
                    IRNode(
                        kind=IRNodeKind.CONTENT,
                        children=(
                            IRNode(
                                kind=IRNodeKind.P,
                                text="5 § 3 momentti on kumottu L:lla 1/2020.",
                            ),
                        ),
                    ),
                ),
            ),
        ),
    )

    result = _consolidate_kumottu_range(editorial)
    texts = _p_texts(result)
    assert texts == [
        "5 § 2 momentti on kumottu L:lla 1/2020.",
        "5 § 3 momentti on kumottu L:lla 1/2020.",
    ]
    assert not any("momentit on kumottu" in text for text in texts)
