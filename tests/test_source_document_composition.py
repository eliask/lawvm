"""Cross-page composition — per-page trees → one whole-document IR.

Pins the growing-node composer: a table that runs across a page break becomes ONE
table, footnotes across pages become one unified set, a paragraph split by a page
break is stitched — and a genuine break (different column width, repeated header,
terminated sentence) is NOT merged.
"""
from lawvm.core.source_document import (
    AssuranceTier,
    SourceAnchor,
    SourceDocumentNode,
    SourceDocumentNodeKind,
    compose_pages,
)
from lawvm.core.source_document.composition import (
    ContinuedTableContribution,
    TableFragmentContribution,
)

_DIGEST = "a" * 64

def _anchor(page: int) -> SourceAnchor:
    return SourceAnchor(artifact_digest=_DIGEST, locator=f"page={page}", page_num=page)


def _cell(text: str, *, header: bool = False) -> SourceDocumentNode:
    return SourceDocumentNode(
        kind=SourceDocumentNodeKind.TABLE_CELL,
        assurance_tier=AssuranceTier.SINGLE_WITNESS,
        anchor=_anchor(1),
        text=text,
        attrs={"is_header": "1" if header else "0"},
    )


def _row(cells: tuple[str, ...], *, header: bool = False, page: int = 1) -> SourceDocumentNode:
    return SourceDocumentNode(
        kind=SourceDocumentNodeKind.TABLE_ROW,
        assurance_tier=AssuranceTier.SINGLE_WITNESS,
        anchor=_anchor(page),
        children=tuple(_cell(c, header=header) for c in cells),
    )


def _table(rows: tuple[SourceDocumentNode, ...], *, page: int = 1, tier: AssuranceTier = AssuranceTier.SINGLE_WITNESS) -> SourceDocumentNode:
    return SourceDocumentNode(
        kind=SourceDocumentNodeKind.TABLE,
        assurance_tier=tier,
        anchor=_anchor(page),
        children=rows,
    )


def _para(text: str, *, page: int = 1) -> SourceDocumentNode:
    return SourceDocumentNode(
        kind=SourceDocumentNodeKind.PARAGRAPH,
        assurance_tier=AssuranceTier.SINGLE_WITNESS,
        anchor=_anchor(page),
        text=text,
    )


def _footnote(marker: str, text: str, *, page: int = 1) -> SourceDocumentNode:
    return SourceDocumentNode(
        kind=SourceDocumentNodeKind.FOOTNOTE,
        assurance_tier=AssuranceTier.SINGLE_WITNESS,
        anchor=_anchor(page),
        label=marker,
        text=text,
    )


def _rows(root):
    for c in root.children:
        if c.kind is SourceDocumentNodeKind.TABLE:
            yield from (r for r in c.children if r.kind is SourceDocumentNodeKind.TABLE_ROW)


def test_multi_page_table_merges_into_one_table_with_unified_footnotes() -> None:
    page1 = [
        _table((
            _row(("Tuote", "Senttiä"), header=True),
            _row(("Kevyt polttoöljy", "4")),
        ), page=1),
        _footnote("1)", "Sovelletaan 2025.", page=1),
    ]
    page2 = [
        _table((
            _row(("Raskas polttoöljy", "4,49"), page=2),
            _row(("R-luokka", "4"), page=2),
        ), page=2),
        _footnote("2)", "Sovelletaan 2026.", page=2),
    ]
    doc = compose_pages([page1, page2], _anchor(0))

    tables = [c for c in doc.root.children if c.kind is SourceDocumentNodeKind.TABLE]
    assert len(tables) == 1  # the two page-tables merged into one
    assert len(list(_rows(doc.root))) == 4  # header + 3 data rows
    footnote_sets = [c for c in doc.root.children if c.kind is SourceDocumentNodeKind.FOOTNOTE]
    assert len(footnote_sets) == 1  # one unified footnote container...
    assert len(footnote_sets[0].children) == 2  # ...holding both pages' footnotes
    assert footnote_sets[0].attrs.get("role") == "unified_footnotes"
    assert any("merged table" in f for f in doc.composition_findings)


def test_different_width_table_is_not_merged() -> None:
    page1 = [_table((_row(("a", "b")),), page=1)]
    page2 = [_table((_row(("x", "y", "z"), page=2),), page=2)]  # 3 cols ≠ 2
    doc = compose_pages([page1, page2], _anchor(0))
    tables = [c for c in doc.root.children if c.kind is SourceDocumentNodeKind.TABLE]
    assert len(tables) == 2


def test_repeated_header_starts_a_fresh_table() -> None:
    page1 = [_table((_row(("Tuote", "€"), header=True), _row(("a", "1"))), page=1)]
    page2 = [_table((_row(("Tuote", "€"), header=True, page=2), _row(("b", "2"), page=2)), page=2)]
    doc = compose_pages([page1, page2], _anchor(0))
    tables = [c for c in doc.root.children if c.kind is SourceDocumentNodeKind.TABLE]
    assert len(tables) == 2  # the re-opened header marks a new table


def test_paragraph_split_by_page_break_is_stitched() -> None:
    page1 = [_para("hakijalle palautetaan valmisteveroa verovuoden 2025 aikana", page=1)]
    page2 = [_para("kevyestä polttoöljystä 4 senttiä litralta.", page=2)]  # lowercase continuation
    doc = compose_pages([page1, page2], _anchor(0))
    paras = [c for c in doc.root.children if c.kind is SourceDocumentNodeKind.PARAGRAPH]
    assert len(paras) == 1
    assert "verovuoden 2025 aikana kevyestä polttoöljystä" in paras[0].text
    assert any("stitched paragraph" in f for f in doc.composition_findings)


def test_terminated_paragraph_is_not_stitched() -> None:
    page1 = [_para("Tämä laki tulee voimaan.", page=1)]  # terminal period
    page2 = [_para("Helsingissä x.x.2026", page=2)]
    doc = compose_pages([page1, page2], _anchor(0))
    paras = [c for c in doc.root.children if c.kind is SourceDocumentNodeKind.PARAGRAPH]
    assert len(paras) == 2


def test_continued_table_keeps_nested_note_and_paragraph_keeps_rich_children() -> None:
    def anchor(page: int) -> SourceAnchor:
        return SourceAnchor(artifact_digest="a" * 64, locator=f"page:{page}", page_num=page)

    def node(
        kind: SourceDocumentNodeKind,
        page: int,
        *,
        text: str = "",
        children: tuple[SourceDocumentNode, ...] = (),
    ) -> SourceDocumentNode:
        return SourceDocumentNode(
            kind=kind,
            assurance_tier=AssuranceTier.HUMAN_CONFIRMED,
            anchor=anchor(page),
            text=text,
            children=children,
        )

    row1 = node(
        SourceDocumentNodeKind.TABLE_ROW,
        1,
        children=(node(SourceDocumentNodeKind.TABLE_CELL, 1, text="first"),),
    )
    row2 = node(
        SourceDocumentNodeKind.TABLE_ROW,
        2,
        children=(node(SourceDocumentNodeKind.TABLE_CELL, 2, text="second"),),
    )
    note = node(SourceDocumentNodeKind.FOOTNOTE, 2, text="NOTE THAT MUST SURVIVE")
    table = compose_pages(
        (
            (node(SourceDocumentNodeKind.TABLE, 1, children=(row1,)),),
            (node(SourceDocumentNodeKind.TABLE, 2, children=(row2, note)),),
        ),
        anchor(0),
    )

    def walk(current: SourceDocumentNode):
        yield current
        for child in current.children:
            yield from walk(child)

    assert any(item.text == "NOTE THAT MUST SURVIVE" for item in walk(table.root))
    assert sum(item.kind is SourceDocumentNodeKind.TABLE_ROW for item in walk(table.root)) == 2

    paragraph = compose_pages(
        (
            (
                node(
                    SourceDocumentNodeKind.PARAGRAPH,
                    1,
                    text="A sentence",
                    children=(node(SourceDocumentNodeKind.MATH_REGION, 1, text="x = y"),),
                ),
            ),
            (
                node(
                    SourceDocumentNodeKind.PARAGRAPH,
                    2,
                    text="continues here.",
                    children=(node(SourceDocumentNodeKind.IMAGE_REGION, 2, text="image content"),),
                ),
            ),
        ),
        anchor(0),
    )
    kinds = [
        item.kind
        for item in walk(paragraph.root)
        if item.kind in (SourceDocumentNodeKind.MATH_REGION, SourceDocumentNodeKind.IMAGE_REGION)
    ]
    assert kinds == [
        SourceDocumentNodeKind.MATH_REGION,
        SourceDocumentNodeKind.IMAGE_REGION,
    ]
    joined = paragraph.root.children[0]
    assert joined.kind is SourceDocumentNodeKind.PARAGRAPH
    assert joined.assurance_tier is AssuranceTier.SINGLE_WITNESS
    assert joined.assurance_tier is not AssuranceTier.HUMAN_CONFIRMED
    assert "A sentence continues here." == joined.text


def test_continued_table_records_every_fragment_root() -> None:
    """A continued table keeps every fragment's root text, attrs, label, and anchor.

    The projected node may keep the first caption. A bare concatenation, or a
    finding string alone, does not record the second fragment.
    """

    def anchor(page: int) -> SourceAnchor:
        return SourceAnchor(
            artifact_digest="sha256:" + "a" * 64,
            locator=f"page:{page}",
            page_num=page,
        )

    def node(
        kind: SourceDocumentNodeKind,
        page: int,
        *,
        text: str = "",
        attrs: dict[str, str] | None = None,
        label: str | None = None,
        children: tuple[SourceDocumentNode, ...] = (),
    ) -> SourceDocumentNode:
        return SourceDocumentNode(
            kind=kind,
            assurance_tier=AssuranceTier.HUMAN_CONFIRMED,
            anchor=anchor(page),
            text=text,
            attrs={} if attrs is None else attrs,
            label=label,
            children=children,
        )

    row1 = node(
        SourceDocumentNodeKind.TABLE_ROW,
        1,
        children=(node(SourceDocumentNodeKind.TABLE_CELL, 1, text="first"),),
    )
    row2 = node(
        SourceDocumentNodeKind.TABLE_ROW,
        2,
        children=(node(SourceDocumentNodeKind.TABLE_CELL, 2, text="second"),),
    )
    note = node(SourceDocumentNodeKind.FOOTNOTE, 2, text="NOTE MUST SURVIVE")
    second_attrs = {"part": "second"}
    first = node(
        SourceDocumentNodeKind.TABLE,
        1,
        text="first table caption",
        attrs={"part": "first"},
        label="first-label",
        children=(row1,),
    )
    second = node(
        SourceDocumentNodeKind.TABLE,
        2,
        text="second table caption",
        attrs=second_attrs,
        label="second-label",
        children=(row2, note),
    )
    doc = compose_pages(((first,), (second,)), anchor(0))

    table = doc.root.children[0]
    assert [child.kind for child in table.children] == [
        SourceDocumentNodeKind.TABLE_ROW,
        SourceDocumentNodeKind.TABLE_ROW,
        SourceDocumentNodeKind.FOOTNOTE,
    ]
    assert table.children[2].text == "NOTE MUST SURVIVE"
    assert table.text == "first table caption"
    assert table.attrs == {"part": "first"}
    assert "second table caption" not in table.text

    assert len(doc.continued_table_contributions) == 1
    record = doc.continued_table_contributions[0]
    assert isinstance(record, ContinuedTableContribution)
    assert len(record.fragments) == 2
    assert all(isinstance(fragment, TableFragmentContribution) for fragment in record.fragments)
    assert [(fragment.text, fragment.label, dict(fragment.attrs)) for fragment in record.fragments] == [
        ("first table caption", "first-label", {"part": "first"}),
        ("second table caption", "second-label", {"part": "second"}),
    ]
    assert record.fragments[0].anchor == first.anchor
    assert record.fragments[1].anchor == second.anchor
    second_attrs["part"] = "mutated"
    assert record.fragments[1].attrs == {"part": "second"}


def test_successive_continuations_keep_each_fragment_in_order() -> None:
    def anchor(page: int) -> SourceAnchor:
        return SourceAnchor(artifact_digest="b" * 64, locator=f"page:{page}", page_num=page)

    def table(page: int, caption: str, part: str, width: int) -> SourceDocumentNode:
        cells = tuple(
            SourceDocumentNode(
                kind=SourceDocumentNodeKind.TABLE_CELL,
                assurance_tier=AssuranceTier.SINGLE_WITNESS,
                anchor=anchor(page),
                text=f"{caption}-{index}",
            )
            for index in range(width)
        )
        row = SourceDocumentNode(
            kind=SourceDocumentNodeKind.TABLE_ROW,
            assurance_tier=AssuranceTier.SINGLE_WITNESS,
            anchor=anchor(page),
            children=cells,
        )
        return SourceDocumentNode(
            kind=SourceDocumentNodeKind.TABLE,
            assurance_tier=AssuranceTier.SINGLE_WITNESS,
            anchor=anchor(page),
            text=caption,
            label=part,
            attrs={"part": part},
            children=(row,),
        )

    pages = (
        (table(1, "first table caption", "first", 1),),
        (table(2, "middle table caption", "middle", 1),),
        (table(3, "last table caption", "last", 1),),
        (table(4, "other first caption", "other-first", 2),),
        (table(5, "other second caption", "other-second", 2),),
    )
    doc = compose_pages(pages, anchor(0))
    tables = [child for child in doc.root.children if child.kind is SourceDocumentNodeKind.TABLE]
    assert [item.text for item in tables] == ["first table caption", "other first caption"]
    assert len(doc.continued_table_contributions) == 2
    first_run, second_run = doc.continued_table_contributions
    assert [fragment.text for fragment in first_run.fragments] == [
        "first table caption",
        "middle table caption",
        "last table caption",
    ]
    assert [dict(fragment.attrs) for fragment in first_run.fragments] == [
        {"part": "first"},
        {"part": "middle"},
        {"part": "last"},
    ]
    assert [fragment.label for fragment in first_run.fragments] == ["first", "middle", "last"]
    assert [fragment.anchor.page_num for fragment in first_run.fragments] == [1, 2, 3]
    assert [fragment.text for fragment in second_run.fragments] == [
        "other first caption",
        "other second caption",
    ]
    assert [dict(fragment.attrs) for fragment in second_run.fragments] == [
        {"part": "other-first"},
        {"part": "other-second"},
    ]


def test_unjoined_tables_record_no_continued_contribution() -> None:
    page1 = [
        SourceDocumentNode(
            kind=SourceDocumentNodeKind.TABLE,
            assurance_tier=AssuranceTier.SINGLE_WITNESS,
            anchor=_anchor(1),
            text="only first",
            attrs={"part": "first"},
            label="keep-first",
            children=(_row(("a", "b")),),
        )
    ]
    page2 = [
        SourceDocumentNode(
            kind=SourceDocumentNodeKind.TABLE,
            assurance_tier=AssuranceTier.SINGLE_WITNESS,
            anchor=_anchor(2),
            text="only second",
            attrs={"part": "second"},
            label="keep-second",
            children=(_row(("x", "y", "z"), page=2),),
        )
    ]
    doc = compose_pages([page1, page2], _anchor(0))
    tables = [child for child in doc.root.children if child.kind is SourceDocumentNodeKind.TABLE]
    assert doc.continued_table_contributions == ()
    assert [(table.text, table.label, dict(table.attrs)) for table in tables] == [
        ("only first", "keep-first", {"part": "first"}),
        ("only second", "keep-second", {"part": "second"}),
    ]


def test_composed_table_takes_the_weakest_assurance() -> None:
    # A single-witness page-2 fragment drags a multi-witness open table down.
    page1 = [_table((_row(("a", "b")),), page=1, tier=AssuranceTier.MULTI_WITNESS_ADJUDICATED)]
    page2 = [_table((_row(("c", "d"), page=2),), page=2, tier=AssuranceTier.SINGLE_WITNESS)]
    doc = compose_pages([page1, page2], _anchor(0))
    table = next(c for c in doc.root.children if c.kind is SourceDocumentNodeKind.TABLE)
    assert table.assurance_tier is AssuranceTier.SINGLE_WITNESS
