"""False editorial repeal when projection drops unrecognized structure.

A num-only repeal placeholder on both sides still classifies as repeal.
That path does not depend on dropped wording.  A side that is empty only
because an unrecognized descendant was omitted is not a repeal agreement.
"""

from lxml import etree

from lawvm.core.ir import IRNode
from lawvm.core.semantic_types import IRNodeKind
from lawvm.semantic.diff import DROPPED_UNRECOGNIZED_STRUCTURE_RESIDUAL
from lawvm.semantic.model import SEMANTIC_STRUCTURE_KINDS
from lawvm.semantic.projection import PROJECTION_DROPPED_UNRECOGNIZED_STRUCTURE
from lawvm.semantic.structure import (
    semantic_diff_events,
    semantic_diff_stats,
    semantic_structure_from_ir,
    semantic_structure_from_oracle,
)

_DROPPED_TEXT = "Säilyvä säännös joka ei ole kumottu."


def _num_only_placeholder(label: str) -> IRNode:
    return IRNode(
        kind=IRNodeKind.SECTION,
        label=label,
        attrs={"lawvm_repeal_placeholder": "1"},
        children=(IRNode(kind=IRNodeKind.NUM, text=f"{label} §"),),
    )


def _assert_no_folded_wording(node) -> None:
    assert node is not None
    assert _DROPPED_TEXT not in (node.text or "")
    assert all(_DROPPED_TEXT not in (facet.text or "") for facet in node.facets)
    for child in node.children:
        _assert_no_folded_wording(child)


def test_structure_kinds_are_not_widened_for_the_dropped_carrier() -> None:
    assert "hcontainer" not in SEMANTIC_STRUCTURE_KINDS
    assert "chapter" not in SEMANTIC_STRUCTURE_KINDS


def test_num_only_placeholder_pair_still_classifies_as_repeal() -> None:
    left = semantic_structure_from_ir(_num_only_placeholder("4"))
    right = semantic_structure_from_ir(_num_only_placeholder("4"))

    assert left is not None and right is not None
    assert left.label_basis == "repeal_placeholder"
    assert right.label_basis == "repeal_placeholder"
    assert PROJECTION_DROPPED_UNRECOGNIZED_STRUCTURE not in left.defects
    assert PROJECTION_DROPPED_UNRECOGNIZED_STRUCTURE not in right.defects
    assert not (left.text or "").strip()
    assert not (right.text or "").strip()

    events = semantic_diff_events(left, right)
    assert [event.kind for event in events] == ["editorial_repeal_notice"]
    stats = semantic_diff_stats(left, right)
    assert stats.editorial == 1
    assert stats.structural == 0
    assert stats.text == 0


def test_dropped_unrecognized_sibling_is_not_a_repeal_agreement() -> None:
    placeholder = semantic_structure_from_ir(_num_only_placeholder("4"))
    retained = semantic_structure_from_ir(
        IRNode(
            kind=IRNodeKind.SECTION,
            label="4",
            children=(
                IRNode(kind=IRNodeKind.NUM, text="4 §"),
                IRNode(kind=IRNodeKind.HCONTAINER, text=_DROPPED_TEXT),
            ),
        )
    )

    assert placeholder is not None and retained is not None
    assert PROJECTION_DROPPED_UNRECOGNIZED_STRUCTURE in retained.defects
    _assert_no_folded_wording(retained)

    events = semantic_diff_events(placeholder, retained)
    assert [event.kind for event in events] == [DROPPED_UNRECOGNIZED_STRUCTURE_RESIDUAL]
    assert "editorial_repeal_notice" not in {event.kind for event in events}
    stats = semantic_diff_stats(placeholder, retained)
    assert stats.editorial == 0
    assert stats.structural == 1


def test_nested_dropped_structure_is_not_a_repeal_agreement() -> None:
    placeholder = semantic_structure_from_ir(_num_only_placeholder("4"))
    retained = semantic_structure_from_ir(
        IRNode(
            kind=IRNodeKind.SECTION,
            label="4",
            children=(
                IRNode(kind=IRNodeKind.NUM, text="4 §"),
                IRNode(
                    kind=IRNodeKind.SUBSECTION,
                    label="1",
                    children=(IRNode(kind=IRNodeKind.HCONTAINER, text=_DROPPED_TEXT),),
                ),
            ),
        )
    )

    assert placeholder is not None and retained is not None
    assert retained.children
    assert PROJECTION_DROPPED_UNRECOGNIZED_STRUCTURE in retained.children[0].defects
    assert PROJECTION_DROPPED_UNRECOGNIZED_STRUCTURE not in retained.defects
    _assert_no_folded_wording(retained)

    events = semantic_diff_events(placeholder, retained)
    assert events
    assert all(event.kind != "editorial_repeal_notice" for event in events)
    assert any(event.kind == DROPPED_UNRECOGNIZED_STRUCTURE_RESIDUAL for event in events)


def test_oracle_unrecognized_element_is_not_a_repeal_agreement() -> None:
    placeholder = semantic_structure_from_ir(_num_only_placeholder("4"))
    oracle = semantic_structure_from_oracle(
        etree.fromstring(
            f"""
            <section xmlns="urn:akn">
              <num>4 §</num>
              <hcontainer><p>{_DROPPED_TEXT}</p></hcontainer>
            </section>
            """
        )
    )

    assert placeholder is not None and oracle is not None
    assert PROJECTION_DROPPED_UNRECOGNIZED_STRUCTURE in oracle.defects
    _assert_no_folded_wording(oracle)

    events = semantic_diff_events(placeholder, oracle)
    assert [event.kind for event in events] == [DROPPED_UNRECOGNIZED_STRUCTURE_RESIDUAL]
    stats = semantic_diff_stats(placeholder, oracle)
    assert stats.editorial == 0
    assert stats.structural == 1


def test_kumottu_notice_against_num_only_placeholder_stays_repeal() -> None:
    placeholder = semantic_structure_from_ir(_num_only_placeholder("4"))
    oracle = semantic_structure_from_oracle(
        etree.fromstring(
            """
            <section xmlns="urn:akn">
              <num>4 §</num>
              <content><p>4 § on kumottu L:lla 11.4.2014/321.</p></content>
            </section>
            """
        )
    )

    assert placeholder is not None and oracle is not None
    assert oracle.label_basis == "editorial_repeal_notice"
    assert PROJECTION_DROPPED_UNRECOGNIZED_STRUCTURE not in oracle.defects
    assert "kumottu" in (oracle.text or "")

    events = semantic_diff_events(placeholder, oracle)
    assert [event.kind for event in events] == ["editorial_repeal_notice"]
    stats = semantic_diff_stats(placeholder, oracle)
    assert stats.editorial == 1
    assert stats.structural == 0
