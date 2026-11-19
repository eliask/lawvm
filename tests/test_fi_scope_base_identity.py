import pytest

from lawvm.core.ir import IRNode, LegalAddress, LegalOperation
from lawvm.core.semantic_types import IRNodeKind, StructuralAction
from lawvm.core.xml_parse import parse_corpus_xml
from lawvm.finland.frontend_compile import normalize_and_compile_ops
from lawvm.finland.ops import AmendmentOp, ScopeConfidence, ScopeResolutionSource
from lawvm.finland.scope import (
    _descendant_path_count,
    _unique_live_chapter_for_base_descendant,
    assign_chapter_scope_from_johtolause,
    base_live_descendant_scope_steps,
)
from lawvm.finland.statute import ReplayState


def _section(label: str) -> IRNode:
    return IRNode(kind=IRNodeKind.SECTION, label=label)


def _section_with_items(label: str, *items: str) -> IRNode:
    return IRNode(
        kind=IRNodeKind.SECTION,
        label=label,
        children=(
            IRNode(
                kind=IRNodeKind.SUBSECTION,
                label="1",
                children=tuple(
                    IRNode(kind=IRNodeKind.PARAGRAPH, label=item)
                    for item in items
                ),
            ),
        ),
    )


def _chapter(label: str, *sections: IRNode) -> IRNode:
    return IRNode(
        kind=IRNodeKind.CHAPTER,
        label=label,
        children=tuple(sections),
    )


@pytest.mark.parametrize(
    ("base_part", "source_part", "expected"),
    [
        (None, None, (("chapter", "10"),)),
        ("2", "2", (("chapter", "10"),)),
        ("2", None, (("part", "2"), ("chapter", "10"))),
    ],
    ids=("chapter-only", "source-part", "inferred-part"),
)
def test_base_live_descendant_scope_requires_unique_matching_live_context(
    base_part: str | None, source_part: str | None, expected: tuple[tuple[str, str], ...],
) -> None:
    section = _section_with_items("80", "4")

    def body(*chapters: IRNode) -> IRNode:
        children = chapters if base_part is None else (
            IRNode(kind=IRNodeKind.PART, label=base_part, children=chapters),
        )
        return IRNode(kind=IRNodeKind.BODY, children=children)

    base = body(_chapter("10", section))
    prefix = () if source_part is None else (("part", source_part),)
    target = LegalAddress(path=(*prefix, ("section", "80"), ("subsection", "1"), ("item", "4")))
    assert base_live_descendant_scope_steps(ReplayState(ir=base), base, target) == expected
    ambiguous = body(_chapter("10", section), _chapter("9", section))
    moved = body(_chapter("9", section))
    assert base_live_descendant_scope_steps(ReplayState(ir=ambiguous), base, target) is None
    assert base_live_descendant_scope_steps(ReplayState(ir=moved), base, target) is None
    if base_part is None:
        moved_into_part = IRNode(kind=IRNodeKind.BODY, children=(
            IRNode(kind=IRNodeKind.PART, label="2", children=(_chapter("10", section),)),
        ))
        assert base_live_descendant_scope_steps(ReplayState(ir=moved_into_part), base, target) is None


def test_descendant_count_keeps_nested_physical_matches_ambiguous() -> None:
    subsection = IRNode(
        kind=IRNodeKind.SUBSECTION,
        label="1",
        children=(IRNode(kind=IRNodeKind.PARAGRAPH, label="2"),),
    )
    section = IRNode(
        kind=IRNodeKind.SECTION,
        label="8",
        children=(
            IRNode(kind=IRNodeKind.HCONTAINER, children=(subsection,)),
            IRNode(
                kind=IRNodeKind.CONTENT,
                children=(
                    IRNode(
                        kind=IRNodeKind.HCONTAINER,
                        children=(subsection,),
                    ),
                ),
            ),
        ),
    )

    assert _descendant_path_count(
        section,
        (("subsection", "1"), ("item", "2")),
    ) == 2


def test_descendant_count_counts_shared_ir_object_at_each_physical_position() -> None:
    subsection = IRNode(
        kind=IRNodeKind.SUBSECTION,
        label="1",
        children=(IRNode(kind=IRNodeKind.PARAGRAPH, label="2"),),
    )
    section = IRNode(
        kind=IRNodeKind.SECTION,
        label="8",
        children=(subsection, subsection),
    )

    assert _descendant_path_count(
        section,
        (("subsection", "1"), ("item", "2")),
    ) == 2


def test_unique_live_descendant_scope_uses_direct_chapter_section_index() -> None:
    live = ReplayState(
        ir=IRNode(
            kind=IRNodeKind.BODY,
            children=(
                _chapter("2", _section_with_items("8", "4")),
                IRNode(
                    kind=IRNodeKind.CHAPTER,
                    label="3",
                    children=(
                        IRNode(
                            kind=IRNodeKind.HCONTAINER,
                            children=(_section_with_items("8", "4"),),
                        ),
                    ),
                ),
            ),
        )
    )

    assert _unique_live_chapter_for_base_descendant(
        live,
        "8",
        (("subsection", "1"), ("item", "4")),
        base_chapter="2",
    ) == "2"


def test_unscoped_insert_uses_unique_base_chapter_when_live_label_reborn() -> None:
    """The mutable first occurrence is not a target resolver."""

    base_ir = IRNode(
        kind=IRNodeKind.BODY,
        children=(
            IRNode(
                kind=IRNodeKind.PART,
                label="2",
                children=(_chapter("2", _section("8")),),
            ),
        ),
    )
    live = ReplayState(
        ir=IRNode(
            kind=IRNodeKind.BODY,
            children=(
                IRNode(
                    kind=IRNodeKind.PART,
                    label="2",
                    children=(
                        _chapter("1", _section("8")),
                        _chapter("2", _section("8")),
                    ),
                ),
            ),
        )
    )
    op = LegalOperation(
        op_id="insert-8-4a",
        sequence=0,
        action=StructuralAction.INSERT,
        target=LegalAddress(path=(("section", "8"), ("subsection", "1"), ("item", "4a"))),
    )

    [scoped] = assign_chapter_scope_from_johtolause(
        [op],
        "",
        live,
        base_ir=base_ir,
    )

    assert scoped.target.path[:2] == (("chapter", "2"), ("section", "8"))
    assert "chapter_scope_from_base_unique_section" in scoped.provenance_tags


def test_unscoped_replace_uses_base_when_live_rebirths_duplicate_section() -> None:
    """The unique base chapter wins for a direct section target."""

    base_ir = IRNode(
        kind=IRNodeKind.BODY,
        children=(_chapter("2", _section("8")),),
    )
    live = ReplayState(
        ir=IRNode(
            kind=IRNodeKind.BODY,
            children=(_chapter("2", _section("8")), _chapter("2a", _section("8"))),
        )
    )
    op = LegalOperation(
        op_id="replace-8",
        sequence=0,
        action=StructuralAction.REPLACE,
        target=LegalAddress(path=(("section", "8"),)),
    )

    [scoped] = assign_chapter_scope_from_johtolause(
        [op],
        "muutetaan asetuksen 8 §, sellaisena kuin se on asetuksessa 1156/2017, seuraavasti",
        live,
        base_ir=base_ir,
    )

    assert scoped.target.path == (("chapter", "2"), ("section", "8"))
    assert "chapter_scope_from_base_unique_section" in scoped.provenance_tags


def test_unscoped_replace_does_not_follow_live_rebirth_after_base_identity_gone() -> None:
    base_ir = IRNode(
        kind=IRNodeKind.BODY,
        children=(_chapter("2", _section("8")),),
    )
    live = ReplayState(
        ir=IRNode(
            kind=IRNodeKind.BODY,
            children=(_chapter("2a", _section("8")),),
        )
    )
    op = LegalOperation(
        op_id="replace-8-gone",
        sequence=0,
        action=StructuralAction.REPLACE,
        target=LegalAddress(path=(("section", "8"),)),
    )

    [scoped] = assign_chapter_scope_from_johtolause(
        [op],
        "muutetaan 8 § seuraavasti",
        live,
        base_ir=base_ir,
    )

    assert scoped.target.path == (("section", "8"),)
    assert "chapter_scope_from_live_unique_substantive_section" not in scoped.provenance_tags


def test_unscoped_replace_uses_live_unique_scope_when_base_has_no_section() -> None:
    base_ir = IRNode(
        kind=IRNodeKind.BODY,
        children=(_chapter("2", _section("7")),),
    )
    live = ReplayState(
        ir=IRNode(
            kind=IRNodeKind.BODY,
            children=(_chapter("2a", _section("8")),),
        )
    )
    op = LegalOperation(
        op_id="replace-8-new",
        sequence=0,
        action=StructuralAction.REPLACE,
        target=LegalAddress(path=(("section", "8"),)),
    )

    [scoped] = assign_chapter_scope_from_johtolause(
        [op],
        "muutetaan 8 § seuraavasti",
        live,
        base_ir=base_ir,
    )

    assert scoped.target.path == (("chapter", "2a"), ("section", "8"))
    assert "chapter_scope_from_live_unique_substantive_section" in scoped.provenance_tags


def test_unscoped_replace_leaves_scope_unresolved_when_base_is_ambiguous() -> None:
    base_ir = IRNode(
        kind=IRNodeKind.BODY,
        children=(_chapter("1", _section("8")), _chapter("2", _section("8"))),
    )
    live = ReplayState(
        ir=IRNode(
            kind=IRNodeKind.BODY,
            children=(_chapter("1", _section("8")), _chapter("2", _section("8"))),
        )
    )
    op = LegalOperation(
        op_id="replace-8-ambiguous",
        sequence=0,
        action=StructuralAction.REPLACE,
        target=LegalAddress(path=(("section", "8"),)),
    )

    [scoped] = assign_chapter_scope_from_johtolause(
        [op],
        "muutetaan 8 § seuraavasti",
        live,
        base_ir=base_ir,
    )

    assert scoped.target.path == (("section", "8"),)
    assert "chapter_scope_from_base_unique_section" not in scoped.provenance_tags


def test_unscoped_replace_rejects_duplicate_base_sections_in_one_chapter() -> None:
    base_ir = IRNode(
        kind=IRNodeKind.BODY,
        children=(
            _chapter("2", _section("8"), _section("8")),
        ),
    )
    live = ReplayState(
        ir=IRNode(kind=IRNodeKind.BODY, children=(_chapter("2", _section("8")),))
    )
    op = LegalOperation(
        op_id="replace-8-duplicate-base",
        sequence=0,
        action=StructuralAction.REPLACE,
        target=LegalAddress(path=(("section", "8"),)),
    )

    [scoped] = assign_chapter_scope_from_johtolause(
        [op],
        "muutetaan 8 § seuraavasti",
        live,
        base_ir=base_ir,
    )

    assert scoped.target.path == (("section", "8"),)
    assert "chapter_scope_from_base_unique_section" not in scoped.provenance_tags


def test_unscoped_insert_does_not_use_live_unique_rebirth_over_base_witness() -> None:
    base_ir = IRNode(
        kind=IRNodeKind.BODY,
        children=(_chapter("2", _section("8")),),
    )
    live = ReplayState(
        ir=IRNode(
            kind=IRNodeKind.BODY,
            children=(_chapter("1", _section("8")),),
        )
    )
    op = LegalOperation(
        op_id="insert-8-gone-base",
        sequence=0,
        action=StructuralAction.INSERT,
        target=LegalAddress(path=(('section', '8'),)),
    )

    [scoped] = assign_chapter_scope_from_johtolause(
        [op],
        "",
        live,
        base_ir=base_ir,
    )

    assert scoped.target.path == (("section", "8"),)
    assert "chapter_scope_from_base_unique_section" not in scoped.provenance_tags


def test_unscoped_item_replace_uses_base_chapter_and_unique_live_descendant() -> None:
    base_ir = IRNode(
        kind=IRNodeKind.BODY,
        children=(
            IRNode(
                kind=IRNodeKind.PART,
                label="2",
                children=(_chapter("2", _section_with_items("8", "2")),),
            ),
        ),
    )
    live = ReplayState(
        ir=IRNode(
            kind=IRNodeKind.BODY,
            children=(
                IRNode(
                    kind=IRNodeKind.PART,
                    label="2",
                    children=(
                        _chapter("1", _section_with_items("8", "11")),
                        _chapter("2", _section_with_items("8", "2")),
                    ),
                ),
            ),
        )
    )
    op = LegalOperation(
        op_id="replace-8-1-2",
        sequence=0,
        action=StructuralAction.REPLACE,
        target=LegalAddress(
            path=(("section", "8"), ("subsection", "1"), ("item", "2"))
        ),
    )

    [scoped] = assign_chapter_scope_from_johtolause(
        [op],
        "",
        live,
        base_ir=base_ir,
    )

    assert scoped.target.path == (
        ("part", "2"),
        ("chapter", "2"),
        ("section", "8"),
        ("subsection", "1"),
        ("item", "2"),
    )
    assert "chapter_scope_from_base_unique_descendant" in scoped.provenance_tags
    assert isinstance(scoped.scope_confidence, ScopeConfidence)
    assert scoped.scope_confidence.resolved_chapter == "2"

    [amendment] = AmendmentOp.from_lo(scoped, 0)
    assert amendment.target_cols.target_part == "2"
    assert amendment.target_cols.target_chapter == "2"


def test_unscoped_item_replace_withholds_when_live_descendant_is_in_wrong_part() -> None:
    base_ir = IRNode(
        kind=IRNodeKind.BODY,
        children=(
            IRNode(
                kind=IRNodeKind.PART,
                label="2",
                children=(_chapter("2", _section_with_items("8", "2")),),
            ),
        ),
    )
    live = ReplayState(
        ir=IRNode(
            kind=IRNodeKind.BODY,
            children=(
                IRNode(
                    kind=IRNodeKind.PART,
                    label="1",
                    children=(_chapter("2", _section_with_items("8", "2")),),
                ),
            ),
        )
    )
    op = LegalOperation(
        op_id="replace-8-wrong-live-part",
        sequence=0,
        action=StructuralAction.REPLACE,
        target=LegalAddress(
            path=(("section", "8"), ("subsection", "1"), ("item", "2"))
        ),
    )

    [scoped] = assign_chapter_scope_from_johtolause(
        [op],
        "",
        live,
        base_ir=base_ir,
    )

    assert scoped.target.path == (
        ("section", "8"),
        ("subsection", "1"),
        ("item", "2"),
    )
    assert "chapter_scope_from_base_unique_descendant" not in scoped.provenance_tags


@pytest.mark.parametrize("competing_items", [("1",), ("2",), ("2", "2")])
@pytest.mark.parametrize("repeated_host", [False, True])
def test_compiled_item_replace_requires_one_live_descendant_across_parts(
    competing_items: tuple[str, ...],
    repeated_host: bool,
) -> None:
    base_ir = IRNode(
        kind=IRNodeKind.BODY,
        children=(
            IRNode(
                kind=IRNodeKind.PART,
                label="2",
                children=(_chapter("2", _section_with_items("8", "2")),),
            ),
        ),
    )
    competing_sections = [_section_with_items("8", *competing_items)]
    if repeated_host:
        competing_sections.insert(0, _section_with_items("8", "1"))
    live = ReplayState(
        ir=IRNode(
            kind=IRNodeKind.BODY,
            children=(
                IRNode(
                    kind=IRNodeKind.PART,
                    label="1",
                    children=(_chapter("2", *competing_sections),),
                ),
                IRNode(
                    kind=IRNodeKind.PART,
                    label="2",
                    children=(_chapter("2", _section_with_items("8", "2")),),
                ),
            ),
        )
    )
    clause = "muutetaan (1/2099) 8 §:n 1 momentin 2 kohta seuraavasti:"
    source = parse_corpus_xml(
        f"""<akomaNtoso xmlns="http://docs.oasis-open.org/legaldocml/ns/akn/3.0">
        <act>
          <preamble><formula><p>{clause}</p></formula></preamble>
          <body><section eId="sec_8"><num>8 §</num>
            <subsection eId="sec_8__subsec_1"><num>1</num>
              <paragraph eId="sec_8__subsec_1__para_2"><num>2)</num>
                <content><p>Muutettu kohta.</p></content>
              </paragraph>
            </subsection>
          </section></body>
        </act>
        </akomaNtoso>""".encode()
    )
    [compiled] = normalize_and_compile_ops(
        clause,
        source,
        live,
        "2099/2",
        "Muutossäädös",
        False,
        parent_id="2099/1",
        base_ir=base_ir,
    ).output
    scoped = compiled.lo
    assert scoped is not None
    descendant_path = (
        ("section", "8"),
        ("subsection", "1"),
        ("item", "2"),
    )
    if competing_items == ("1",):
        assert scoped.target.path == (("part", "2"), ("chapter", "2"), *descendant_path)
        assert "chapter_scope_from_base_unique_descendant" in scoped.provenance_tags
    else:
        assert scoped.target.path == descendant_path
        assert "chapter_scope_from_base_unique_descendant" not in scoped.provenance_tags


def test_unscoped_item_replace_withholds_duplicate_base_scopes() -> None:
    base_ir = IRNode(
        kind=IRNodeKind.BODY,
        children=(
            IRNode(
                kind=IRNodeKind.PART,
                label="1",
                children=(_chapter("2", _section_with_items("8", "2")),),
            ),
            IRNode(
                kind=IRNodeKind.PART,
                label="2",
                children=(_chapter("2", _section_with_items("8", "2")),),
            ),
        ),
    )
    live = ReplayState(
        ir=IRNode(
            kind=IRNodeKind.BODY,
            children=(
                IRNode(
                    kind=IRNodeKind.PART,
                    label="2",
                    children=(_chapter("2", _section_with_items("8", "2")),),
                ),
            ),
        )
    )
    op = LegalOperation(
        op_id="replace-8-base-duplicate-parts",
        sequence=0,
        action=StructuralAction.REPLACE,
        target=LegalAddress(
            path=(("section", "8"), ("subsection", "1"), ("item", "2"))
        ),
    )

    [scoped] = assign_chapter_scope_from_johtolause(
        [op],
        "",
        live,
        base_ir=base_ir,
    )

    assert scoped.target.path == (
        ("section", "8"),
        ("subsection", "1"),
        ("item", "2"),
    )
    assert "chapter_scope_from_base_unique_descendant" not in scoped.provenance_tags


def test_unscoped_item_replace_withholds_duplicate_base_scopes_same_parent() -> None:
    base_ir = IRNode(
        kind=IRNodeKind.BODY,
        children=(
            IRNode(
                kind=IRNodeKind.PART,
                label="2",
                children=(
                    _chapter(
                        "2",
                        _section_with_items("8", "2"),
                        _section_with_items("8", "2"),
                    ),
                ),
            ),
        ),
    )
    live = ReplayState(
        ir=IRNode(
            kind=IRNodeKind.BODY,
            children=(
                IRNode(
                    kind=IRNodeKind.PART,
                    label="2",
                    children=(_chapter("2", _section_with_items("8", "2")),),
                ),
            ),
        )
    )
    op = LegalOperation(
        op_id="replace-8-base-duplicate-same-parent",
        sequence=0,
        action=StructuralAction.REPLACE,
        target=LegalAddress(
            path=(
                ("section", "8"),
                ("subsection", "1"),
                ("item", "2"),
            )
        ),
    )

    [scoped] = assign_chapter_scope_from_johtolause(
        [op],
        "",
        live,
        base_ir=base_ir,
    )

    assert scoped.target.path == (
        ("section", "8"),
        ("subsection", "1"),
        ("item", "2"),
    )
    assert "chapter_scope_from_base_unique_descendant" not in scoped.provenance_tags


def test_unscoped_item_replace_withholds_raw_normalized_live_collision() -> None:
    base_ir = IRNode(
        kind=IRNodeKind.BODY,
        children=(
            IRNode(
                kind=IRNodeKind.PART,
                label="2",
                children=(_chapter("2", _section_with_items("8", "2")),),
            ),
        ),
    )
    live = ReplayState(
        ir=IRNode(
            kind=IRNodeKind.BODY,
            children=(
                IRNode(
                    kind=IRNodeKind.PART,
                    label="2",
                    children=(
                        _chapter(
                            "2",
                            _section_with_items("8", "2"),
                            _section_with_items("8.", "2"),
                        ),
                    ),
                ),
            ),
        )
    )
    op = LegalOperation(
        op_id="replace-8-live-normalized-collision",
        sequence=0,
        action=StructuralAction.REPLACE,
        target=LegalAddress(
            path=(
                ("section", "8"),
                ("subsection", "1"),
                ("item", "2"),
            )
        ),
    )

    [scoped] = assign_chapter_scope_from_johtolause(
        [op],
        "",
        live,
        base_ir=base_ir,
    )

    assert scoped.target.path == (
        ("section", "8"),
        ("subsection", "1"),
        ("item", "2"),
    )
    assert "chapter_scope_from_base_unique_descendant" not in scoped.provenance_tags


def test_unscoped_item_replace_preserves_explicit_wrong_part() -> None:
    base_ir = IRNode(
        kind=IRNodeKind.BODY,
        children=(
            IRNode(
                kind=IRNodeKind.PART,
                label="2",
                children=(_chapter("2", _section_with_items("8", "2")),),
            ),
        ),
    )
    live = ReplayState(
        ir=IRNode(
            kind=IRNodeKind.BODY,
            children=(
                IRNode(
                    kind=IRNodeKind.PART,
                    label="1",
                    children=(_chapter("2", _section_with_items("8", "2")),),
                ),
            ),
        )
    )
    op = LegalOperation(
        op_id="replace-8-explicit-wrong-part",
        sequence=0,
        action=StructuralAction.REPLACE,
        target=LegalAddress(
            path=(
                ("part", "1"),
                ("section", "8"),
                ("subsection", "1"),
                ("item", "2"),
            )
        ),
    )

    [scoped] = assign_chapter_scope_from_johtolause(
        [op],
        "",
        live,
        base_ir=base_ir,
    )

    assert scoped.target.path == (
        ("part", "1"),
        ("chapter", "2"),
        ("section", "8"),
        ("subsection", "1"),
        ("item", "2"),
    )
    assert "chapter_scope_from_base_unique_descendant" not in scoped.provenance_tags


def test_unscoped_item_replace_stays_unresolved_when_descendant_is_ambiguous() -> None:
    base_ir = IRNode(
        kind=IRNodeKind.BODY,
        children=(_chapter("2", _section_with_items("8", "2")),),
    )
    live = ReplayState(
        ir=IRNode(
            kind=IRNodeKind.BODY,
            children=(
                _chapter("1", _section_with_items("8", "2")),
                _chapter("2", _section_with_items("8", "2")),
            ),
        )
    )
    op = LegalOperation(
        op_id="replace-8-ambiguous-item",
        sequence=0,
        action=StructuralAction.REPLACE,
        target=LegalAddress(
            path=(("section", "8"), ("subsection", "1"), ("item", "2"))
        ),
    )

    [scoped] = assign_chapter_scope_from_johtolause(
        [op],
        "",
        live,
        base_ir=base_ir,
    )

    assert scoped.target.path == (
        ("section", "8"),
        ("subsection", "1"),
        ("item", "2"),
    )
    assert "chapter_scope_from_base_unique_descendant" not in scoped.provenance_tags


def test_unscoped_item_replace_withholds_nested_duplicate_descendant() -> None:
    repeated_subsection = IRNode(
        kind=IRNodeKind.SUBSECTION,
        label="1",
        children=(IRNode(kind=IRNodeKind.PARAGRAPH, label="2"),),
    )
    base_ir = IRNode(
        kind=IRNodeKind.BODY,
        children=(_chapter("2", _section_with_items("8", "2")),),
    )
    live = ReplayState(
        ir=IRNode(
            kind=IRNodeKind.BODY,
            children=(
                _chapter(
                    "2",
                    IRNode(
                        kind=IRNodeKind.SECTION,
                        label="8",
                        children=(
                            IRNode(
                                kind=IRNodeKind.HCONTAINER,
                                children=(repeated_subsection,),
                            ),
                            IRNode(
                                kind=IRNodeKind.CONTENT,
                                children=(
                                    IRNode(
                                        kind=IRNodeKind.HCONTAINER,
                                        children=(repeated_subsection,),
                                    ),
                                ),
                            ),
                        ),
                    ),
                ),
            ),
        )
    )
    op = LegalOperation(
        op_id="replace-8-nested-duplicate-item",
        sequence=0,
        action=StructuralAction.REPLACE,
        target=LegalAddress(
            path=(("section", "8"), ("subsection", "1"), ("item", "2"))
        ),
    )

    [scoped] = assign_chapter_scope_from_johtolause(
        [op],
        "",
        live,
        base_ir=base_ir,
    )

    assert scoped.target.path == op.target.path
    assert "chapter_scope_from_base_unique_descendant" not in scoped.provenance_tags


def test_context_carry_reproves_full_part_for_later_descendant() -> None:
    base_ir = IRNode(
        kind=IRNodeKind.BODY,
        children=(
            IRNode(
                kind=IRNodeKind.PART,
                label="2",
                children=(_chapter("2", _section_with_items("8", "2", "3")),),
            ),
        ),
    )
    live = ReplayState(ir=base_ir)
    first = LegalOperation(
        op_id="context-8-subsection",
        sequence=0,
        action=StructuralAction.REPLACE,
        target=LegalAddress(path=(("section", "8"), ("subsection", "1"))),
    )
    second = LegalOperation(
        op_id="context-8-item",
        sequence=1,
        action=StructuralAction.REPLACE,
        target=LegalAddress(
            path=(("section", "8"), ("subsection", "1"), ("item", "3"))
        ),
    )

    scoped = assign_chapter_scope_from_johtolause(
        [first, second],
        "muutetaan 2 luvun 8 §:n 1 momentti",
        live,
        base_ir=base_ir,
    )

    assert scoped[0].target.path == (
        ("chapter", "2"),
        ("section", "8"),
        ("subsection", "1"),
    )
    assert scoped[1].target.path == (
        ("part", "2"),
        ("chapter", "2"),
        ("section", "8"),
        ("subsection", "1"),
        ("item", "3"),
    )
    assert "chapter_scope_from_base_unique_descendant" in scoped[1].provenance_tags


def test_unscoped_inserted_descendant_uses_unique_base_live_section_host() -> None:
    """A new child inherits only its independently checked section host scope."""

    base_ir = IRNode(
        kind=IRNodeKind.BODY,
        children=(
            IRNode(
                kind=IRNodeKind.PART,
                label="2",
                children=(_chapter("2", _section_with_items("8", "2")),),
            ),
        ),
    )
    live = ReplayState(ir=base_ir)
    op = LegalOperation(
        op_id="insert-8-subsection-3",
        sequence=0,
        action=StructuralAction.INSERT,
        target=LegalAddress(path=(("section", "8"), ("subsection", "3"))),
    )

    [scoped] = assign_chapter_scope_from_johtolause(
        [op],
        "",
        live,
        base_ir=base_ir,
    )

    assert scoped.target.path == (
        ("part", "2"),
        ("chapter", "2"),
        ("section", "8"),
        ("subsection", "3"),
    )
    assert "chapter_scope_from_base_unique_section" in scoped.provenance_tags
    scope_confidence = scoped.scope_confidence
    assert type(scope_confidence) is ScopeConfidence
    assert scope_confidence.source is ScopeResolutionSource.IMMUTABLE_BASE_IDENTITY


def test_unscoped_inserted_descendant_withholds_full_scope_for_duplicate_live_hosts() -> None:
    base_ir = IRNode(
        kind=IRNodeKind.BODY,
        children=(
            IRNode(
                kind=IRNodeKind.PART,
                label="2",
                children=(_chapter("2", _section_with_items("8", "2")),),
            ),
        ),
    )
    live = ReplayState(
        ir=IRNode(
            kind=IRNodeKind.BODY,
            children=(
                IRNode(
                    kind=IRNodeKind.PART,
                    label="1",
                    children=(_chapter("2", _section_with_items("8", "2")),),
                ),
                IRNode(
                    kind=IRNodeKind.PART,
                    label="2",
                    children=(_chapter("2", _section_with_items("8", "2")),),
                ),
            ),
        )
    )
    op = LegalOperation(
        op_id="insert-8-duplicate-host",
        sequence=0,
        action=StructuralAction.INSERT,
        target=LegalAddress(path=(("section", "8"), ("subsection", "3"))),
    )

    [scoped] = assign_chapter_scope_from_johtolause(
        [op],
        "",
        live,
        base_ir=base_ir,
    )

    assert scoped.target.path[:1] != (("part", "2"),)


def test_unscoped_item_replace_does_not_follow_descendant_in_wrong_rebirth() -> None:
    base_ir = IRNode(
        kind=IRNodeKind.BODY,
        children=(_chapter("2", _section_with_items("8", "2")),),
    )
    live = ReplayState(
        ir=IRNode(
            kind=IRNodeKind.BODY,
            children=(
                _chapter("1", _section_with_items("8", "2")),
                _chapter("2", _section_with_items("8", "11")),
            ),
        )
    )
    op = LegalOperation(
        op_id="replace-8-wrong-rebirth",
        sequence=0,
        action=StructuralAction.REPLACE,
        target=LegalAddress(
            path=(("section", "8"), ("subsection", "1"), ("item", "2"))
        ),
    )

    [scoped] = assign_chapter_scope_from_johtolause(
        [op],
        "",
        live,
        base_ir=base_ir,
    )

    assert scoped.target.path == (
        ("section", "8"),
        ("subsection", "1"),
        ("item", "2"),
    )
    assert "chapter_scope_from_base_unique_descendant" not in scoped.provenance_tags
