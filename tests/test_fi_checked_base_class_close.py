"""Finnish checked-base close removes an admitted CALS class before core.

Core withholds every ``class`` string. The caller in
``whole_work_original_consumption`` decides with the existing Finnish
classifier and keeps an admitted value beside the closure. These sections are
synthetic. They are not a checked origin.
"""

from lawvm.core.address_closed_legal_state import (
    AddressClosedClosureProduced,
    AddressClosedClosureRefusalCode,
    AddressClosedClosureUnavailable,
    AddressClosedForestInput,
    AttachmentCompleteness,
    LegalStateScope,
    LegalTitleText,
    close_address_closed_legal_state,
)
from lawvm.core.ir import IRNode
from lawvm.core.semantic_types import IRNodeKind
from lawvm.finland.enactment_genesis import whole_work_original_consumption as original

_WORK = "2099/1"
_EXPRESSION = "2099/1@fin"
_TITLE = "Laki kokeesta"


def _close(sections: tuple[IRNode, ...], attachments: tuple[IRNode, ...] = ()) -> original.CheckedBaseClosure:
    return original._close_checked_base(
        work_reference=_WORK,
        expression_reference=_EXPRESSION,
        title=_TITLE,
        sections=sections,
        attachments=attachments,
        documentary=(),
    )


def _forest(sections: tuple[IRNode, ...], attachments: tuple[IRNode, ...] = ()) -> AddressClosedForestInput:
    return AddressClosedForestInput(
        work_reference=_WORK,
        expression_reference=_EXPRESSION,
        scope=LegalStateScope.FULL_WORK,
        title=LegalTitleText(text=_TITLE),
        body=IRNode(kind=IRNodeKind.BODY, children=sections),
        attachments=attachments,
        attachment_completeness=AttachmentCompleteness.COMPLETE,
        documentary=(),
    )


def _section(*children: IRNode, class_value: str | None = None) -> IRNode:
    attrs: dict[str, str] = {"eId": "sec_1"}
    if class_value is not None:
        attrs["class"] = class_value
    return IRNode(kind=IRNodeKind.SECTION, label="1", attrs=attrs, children=children)


def _table(table_class: str | None, cell_class: str | None, header_class: str | None) -> IRNode:
    def attrs(value: str | None) -> dict[str, str]:
        return {} if value is None else {"class": value}

    return IRNode(
        kind=IRNodeKind.TABLE,
        attrs=attrs(table_class),
        children=(
            IRNode(
                kind=IRNodeKind.ROW,
                children=(
                    IRNode(kind=IRNodeKind.CELL, text="68", attrs=attrs(cell_class)),
                    IRNode(kind=IRNodeKind.HEADER_CELL, text="h", attrs=attrs(header_class)),
                ),
            ),
        ),
    )


def _class_values(node: IRNode) -> list[str]:
    found: list[str] = []
    if "class" in node.attrs:
        value = node.attrs["class"]
        assert type(value) is str
        found.append(value)
    for child in node.children:
        found.extend(_class_values(child))
    return found


def _codes(outcome: object) -> set[AddressClosedClosureRefusalCode]:
    assert type(outcome) is AddressClosedClosureUnavailable
    return {refusal.code for refusal in outcome.refusals}


def test_admitted_cals_class_is_removed_before_core_and_kept_beside_the_closure() -> None:
    """A CALS value the Finnish classifier already admits does not change the root.

    The expected root is the core closure of the same nodes with no ``class``
    attribute. Core closure of the marked nodes withholds. ``omission`` and
    ``corrigendum`` stay on the node and are not projection.
    """
    marked = _section(
        _table("frame-all", "colsep-1 rowsep-1", "rowsep-1"),
    )
    plain = _section(_table(None, None, None))
    cell = marked.children[0].children[0].children[0]
    assert cell.attrs["class"] == "colsep-1 rowsep-1"

    via = _close((marked,))
    direct = close_address_closed_legal_state(_forest((plain,)))
    withheld = close_address_closed_legal_state(_forest((marked,)))

    assert type(via.outcome) is AddressClosedClosureProduced
    assert type(direct) is AddressClosedClosureProduced
    assert via.outcome.value.value_root == direct.value.value_root
    assert via.outcome.value.body == direct.value.body
    assert via.outcome.projection == ()
    assert _class_values(via.outcome.value.body) == []
    assert cell.attrs["class"] == "colsep-1 rowsep-1"
    assert [(row.locus_id, row.value) for row in via.class_projection] == [
        ("body:0/0", "frame-all"),
        ("body:0/0/0/0", "colsep-1 rowsep-1"),
        ("body:0/0/0/1", "rowsep-1"),
    ]
    assert _codes(withheld) == {AddressClosedClosureRefusalCode.UNCLASSIFIED_ATTRIBUTE}

    attachment = IRNode(kind=IRNodeKind.APPENDIX, children=(_table("frame-none", None, None),))
    plain_attachment = IRNode(kind=IRNodeKind.APPENDIX, children=(_table(None, None, None),))
    with_attachment = _close((plain,), (attachment,))
    direct_attachment = close_address_closed_legal_state(_forest((plain,), (plain_attachment,)))
    assert type(with_attachment.outcome) is AddressClosedClosureProduced
    assert type(direct_attachment) is AddressClosedClosureProduced
    assert with_attachment.outcome.value.value_root == direct_attachment.value.value_root
    assert [(row.locus_id, row.value) for row in with_attachment.class_projection] == [
        ("attachments:0/0", "frame-none"),
    ]


def test_omission_and_corrigendum_stay_on_the_node_and_are_not_projection() -> None:
    for value in ("omission", "corrigendum", "frame-all", "frame-all striped"):
        node = _section(class_value=value)
        result = _close((node,))
        assert node.attrs["class"] == value
        assert result.class_projection == ()
        assert _codes(result.outcome) == {AddressClosedClosureRefusalCode.UNCLASSIFIED_ATTRIBUTE}
        assert type(result.outcome) is AddressClosedClosureUnavailable
        assert result.outcome.refusals[0].locus_id == "body:0"

    row = _section(IRNode(kind=IRNodeKind.ROW, attrs={"class": "frame-all"}))
    header = _section(IRNode(kind=IRNodeKind.HEADER_CELL, text="h", attrs={"class": "frame-all"}))
    for node, locus in ((row, "body:0/0"), (header, "body:0/0")):
        result = _close((node,))
        assert result.class_projection == ()
        assert _codes(result.outcome) == {AddressClosedClosureRefusalCode.UNCLASSIFIED_ATTRIBUTE}
        assert type(result.outcome) is AddressClosedClosureUnavailable
        assert result.outcome.refusals[0].locus_id == locus

    mixed_cell = IRNode(kind=IRNodeKind.CELL, text="68", attrs={"class": "colsep-1 omission"})
    mixed = _section(
        IRNode(
            kind=IRNodeKind.TABLE,
            attrs={"class": "frame-all"},
            children=(IRNode(kind=IRNodeKind.ROW, children=(mixed_cell,)),),
        ),
    )
    result = _close((mixed,))
    assert mixed_cell.attrs["class"] == "colsep-1 omission"
    assert [(row.locus_id, row.value) for row in result.class_projection] == [("body:0/0", "frame-all")]
    assert type(result.outcome) is AddressClosedClosureUnavailable
    assert [(refusal.locus_id, refusal.code) for refusal in result.outcome.refusals] == [
        ("body:0/0/0/0", AddressClosedClosureRefusalCode.UNCLASSIFIED_ATTRIBUTE),
    ]
