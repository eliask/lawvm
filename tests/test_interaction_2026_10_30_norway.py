"""Norway text-replace writes stay inside the resolved target and admitted occurrence.

Synthetic trees only: no archive. The production entry is ``apply_no_ops_conserved``.
"""

from lawvm.core.ir import (
    IRNode,
    IRStatute,
    LegalAddress,
    LegalOperation,
    OperationSource,
    TextPatchSpec,
    TextSelector,
)
from lawvm.core.semantic_types import IRNodeKind, StructuralAction, TextPatchKindEnum
from lawvm.norway.grafter import apply_no_ops_conserved


def _paragraph(text: str, label: str | None = None) -> IRNode:
    return IRNode(kind=IRNodeKind.PARAGRAPH, label=label, text=text)


def _section(label: str, *paragraphs: IRNode) -> IRNode:
    return IRNode(kind=IRNodeKind.SECTION, label=label, children=paragraphs)


def _statute(*chapters: IRNode) -> IRStatute:
    return IRStatute(
        statute_id="no/lov/2025-01-01-1",
        title="Text replace confinement",
        body=IRNode(kind=IRNodeKind.BODY, children=chapters),
    )


def _chapter(label: str, *sections: IRNode) -> IRNode:
    return IRNode(kind=IRNodeKind.CHAPTER, label=label, children=sections)


def _text_replace(
    op_id: str,
    path: tuple[tuple[str, str], ...],
    *,
    match_text: str = "alpha",
    replacement: str = "beta",
    occurrence: int = 0,
) -> LegalOperation:
    return LegalOperation(
        op_id=op_id,
        sequence=1,
        action=StructuralAction.TEXT_PATCH,
        target=LegalAddress(path=path),
        text_patch=TextPatchSpec(
            kind=TextPatchKindEnum.REPLACE,
            selector=TextSelector(match_text=match_text, occurrence=occurrence),
            replacement=replacement,
        ),
        source=OperationSource(statute_id="no/lovtid/2026-10-30-1", raw_text="synthetic"),
    )


def _texts(node: IRNode) -> list[str]:
    found = [node.text] if node.text else []
    for child in node.children:
        found.extend(_texts(child))
    return found


def test_empty_text_replace_path_is_rejected_without_a_statute_write() -> None:
    statute = _statute(_chapter("1", _section("1", _paragraph("alpha stays"))))
    op = _text_replace("empty-path", ())

    result = apply_no_ops_conserved(statute, [op])

    assert result.statute.body == statute.body
    assert _texts(result.statute.body) == ["alpha stays"]
    assert [item.item.op_id for item in result.skipped_items] == ["empty-path"]
    assert result.applied_ops == ()
    rejected = result.skipped_items[0]
    assert rejected.reason_code == "replay_noop"
    assert rejected.blocking is True


def test_one_admitted_occurrence_does_not_rewrite_a_second_phrase() -> None:
    statute = _statute(
        _chapter(
            "1",
            _section(
                "1",
                _paragraph("alpha one", "1"),
                _paragraph("alpha two", "2"),
            ),
        )
    )
    op = _text_replace("two-phrases", (("section", "1"),), occurrence=0)

    result = apply_no_ops_conserved(statute, [op])

    assert result.statute.body == statute.body
    assert _texts(result.statute.body) == ["alpha one", "alpha two"]
    assert result.applied_ops == ()
    rejected = result.skipped_items[0]
    assert rejected.reason_code == "replay_unsupported_action"
    assert rejected.blocking is True


def test_repeated_phrase_in_one_text_node_is_not_rewritten() -> None:
    statute = _statute(_chapter("1", _section("1", _paragraph("alpha and alpha"))))
    op = _text_replace("repeated-text", (("section", "1"),), occurrence=0)

    result = apply_no_ops_conserved(statute, [op])

    assert result.statute.body == statute.body
    assert _texts(result.statute.body) == ["alpha and alpha"]
    assert result.applied_ops == ()


def test_duplicate_section_label_does_not_rewrite_the_first() -> None:
    statute = _statute(
        _chapter(
            "1",
            _section("1", _paragraph("alpha first")),
            _section("2", _paragraph("alpha sibling")),
        ),
        _chapter("2", _section("1", _paragraph("alpha second"))),
    )
    op = _text_replace("ambiguous-section", (("section", "1"),))

    result = apply_no_ops_conserved(statute, [op])

    assert result.statute.body == statute.body
    assert _texts(result.statute.body) == ["alpha first", "alpha sibling", "alpha second"]
    assert result.applied_ops == ()
    rejected = result.skipped_items[0]
    assert rejected.reason_code == "replay_unresolved_target"
    assert rejected.blocking is True


def _section_replace(op_id: str, path: tuple[tuple[str, str], ...], text: str) -> LegalOperation:
    return LegalOperation(
        op_id=op_id,
        sequence=1,
        action=StructuralAction.REPLACE,
        target=LegalAddress(path=path),
        payload=IRNode(
            kind=IRNodeKind.SECTION,
            label=path[-1][1],
            children=(IRNode(kind=IRNodeKind.PARAGRAPH, text=text),),
        ),
        source=OperationSource(statute_id="no/lovtid/2026-10-30-1", raw_text="synthetic"),
    )


def test_ambiguous_structural_section_does_not_replace_the_first() -> None:
    statute = _statute(
        _chapter("1", _section("1", _paragraph("alpha first")), _section("2", _paragraph("alpha sibling"))),
        _chapter("2", _section("1", _paragraph("alpha second"))),
    )
    op = _section_replace("ambiguous-structural", (("section", "1"),), "MUTATED")

    result = apply_no_ops_conserved(statute, [op])

    assert result.statute.body == statute.body
    assert _texts(result.statute.body) == ["alpha first", "alpha sibling", "alpha second"]
    assert result.applied_ops == ()
    rejected = result.skipped_items[0]
    assert rejected.reason_code == "replay_unresolved_target"
    assert rejected.blocking is True


def test_ambiguous_structural_child_does_not_replace_the_first_inside_the_parent() -> None:
    """Two section 1 nodes under one chapter, in different divisions, are not the first hit."""
    statute = _statute(
        _chapter(
            "1",
            IRNode(
                kind=IRNodeKind.DIVISION,
                label="1",
                children=(_section("1", _paragraph("first inside")),),
            ),
            IRNode(
                kind=IRNodeKind.DIVISION,
                label="2",
                children=(_section("1", _paragraph("second inside")),),
            ),
        )
    )
    op = _section_replace("ambiguous-inside-parent", (("chapter", "1"), ("section", "1")), "MUTATED")

    result = apply_no_ops_conserved(statute, [op])

    assert result.statute.body == statute.body
    assert _texts(result.statute.body) == ["first inside", "second inside"]
    assert result.applied_ops == ()
    assert result.skipped_items[0].reason_code == "replay_unresolved_target"


def test_unique_structural_path_still_replaces_the_qualified_section() -> None:
    statute = _statute(
        _chapter("1", _section("1", _paragraph("alpha first")), _section("2", _paragraph("alpha sibling"))),
        _chapter("2", _section("1", _paragraph("alpha second"))),
    )
    op = _section_replace("unique-structural", (("chapter", "1"), ("section", "1")), "MUTATED")

    result = apply_no_ops_conserved(statute, [op])

    assert [item.op_id for item in result.applied_ops] == ["unique-structural"]
    assert result.skipped_items == ()
    assert _texts(result.statute.body) == ["MUTATED", "alpha sibling", "alpha second"]
    assert result.statute.body.children[0].children[1] == statute.body.children[0].children[1]
    assert result.statute.body.children[1] == statute.body.children[1]


def test_unique_target_replaces_one_match_and_leaves_outside_copies() -> None:
    statute = _statute(
        _chapter(
            "1",
            _section("1", _paragraph("alpha first")),
            _section("2", _paragraph("alpha sibling")),
        ),
        _chapter("2", _section("1", _paragraph("alpha second"))),
    )
    op = _text_replace(
        "unique-section",
        (("chapter", "1"), ("section", "1")),
    )

    result = apply_no_ops_conserved(statute, [op])

    assert [item.op_id for item in result.applied_ops] == ["unique-section"]
    assert result.skipped_items == ()
    assert _texts(result.statute.body) == ["beta first", "alpha sibling", "alpha second"]
    assert result.statute.body.children[0].children[1] == statute.body.children[0].children[1]
    assert result.statute.body.children[1] == statute.body.children[1]
