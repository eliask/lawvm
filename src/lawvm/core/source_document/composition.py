"""Cross-page structural composition — per-page trees → one document IR.

Per-page extraction (each page adjudicated across producers) yields faithful but
PAGE-LOCAL structure. Strict LawVM IR needs the WHOLE-document structure: a table
that runs across 12 pages is ONE ``TABLE``; footnotes scattered over those pages
are one resolved set; a paragraph split by a page break is one paragraph. This
module composes the per-page trees into that whole-document tree — the
"growing-node" pass: it carries an OPEN trailing table/paragraph and extends it
with the next page's leading fragment when a ``ContinuationJudge`` says they
join, otherwise starts a new node.

Continuation is a judgement, not a certainty: the default judge is deterministic
and mechanical (column-count match for tables; unterminated-then-lowercase for
paragraphs), and an LLM judge may be substituted for ambiguous breaks (the
adjudication model — the composer never guesses silently; an unresolved join is
a finding). A composed node's assurance is the WEAKEST of its parts (a chain is
only as assured as its weakest link).

Discipline (AGENTS.md §1.9, §1.10): typed frozen carriers; footnotes and unjoined
fragments are accounted, never dropped.
"""
from dataclasses import dataclass
from typing import Protocol
from collections.abc import Sequence

from lawvm.core.frozen_values import FrozenDict
from lawvm.core.source_document.anchors import SourceAnchor
from lawvm.core.source_document.ir import (
    AssuranceTier,
    SourceDocumentNode,
    SourceDocumentNodeKind,
)

# Assurance ordering, most-assured first — the composed node takes the weakest.
_TIER_ORDER: tuple[AssuranceTier, ...] = (
    AssuranceTier.HUMAN_CONFIRMED,
    AssuranceTier.MULTI_WITNESS_ADJUDICATED,
    AssuranceTier.SINGLE_WITNESS,
    AssuranceTier.UNADJUDICATED_PROPOSAL,
)
_TERMINAL_PUNCT = (".", "!", "?", ":", ";", "—", "–")

def _weakest(tiers: Sequence[AssuranceTier]) -> AssuranceTier:
    """The least-assured tier among ``tiers`` (a composed node is as weak as its parts)."""
    worst = AssuranceTier.HUMAN_CONFIRMED
    worst_rank = 0
    for t in tiers:
        rank = _TIER_ORDER.index(t)
        if rank > worst_rank:
            worst, worst_rank = t, rank
    return worst


def _row_width(row: SourceDocumentNode) -> int:
    """Column count of a TABLE_ROW = its number of TABLE_CELL children."""
    return sum(1 for c in row.children if c.kind is SourceDocumentNodeKind.TABLE_CELL)


def _table_width(table: SourceDocumentNode) -> int:
    """The table's column count, taken from its first row (0 if empty)."""
    for r in table.children:
        if r.kind is SourceDocumentNodeKind.TABLE_ROW:
            return _row_width(r)
    return 0


def _row_is_header(row: SourceDocumentNode) -> bool:
    return any(c.attrs.get("is_header") == "1" for c in row.children)


class ContinuationJudge(Protocol):
    """Decides whether a page's leading fragment continues the prior page's trailing one.

    Implementations own the semantic call; the composer owns the assembly. A
    deterministic judge (``DefaultContinuationJudge``) suffices for clean cases;
    an LLM judge may replace it for ambiguous page breaks.
    """

    def continues_table(
        self, open_table: SourceDocumentNode, next_table: SourceDocumentNode
    ) -> bool:
        """Does ``next_table`` (a page's leading table) continue ``open_table``?"""
        ...

    def continues_paragraph(
        self, open_para: SourceDocumentNode, next_para: SourceDocumentNode
    ) -> bool:
        """Does ``next_para`` continue ``open_para`` across the page break?"""
        ...


class DefaultContinuationJudge:
    """Deterministic, mechanical continuation judge (no LLM, no network).

    A table continues iff the next leading table has the SAME column width and
    does NOT re-open with a header row (a repeated header marks a fresh table). A
    paragraph continues iff the open one ends WITHOUT terminal punctuation and the
    next one begins lower-case (a mid-sentence break).
    """

    def continues_table(
        self, open_table: SourceDocumentNode, next_table: SourceDocumentNode
    ) -> bool:
        width = _table_width(open_table)
        if width == 0 or _table_width(next_table) != width:
            return False
        first_rows = [r for r in next_table.children if r.kind is SourceDocumentNodeKind.TABLE_ROW]
        return not (first_rows and _row_is_header(first_rows[0]))

    def continues_paragraph(
        self, open_para: SourceDocumentNode, next_para: SourceDocumentNode
    ) -> bool:
        prev = open_para.text.rstrip()
        nxt = next_para.text.lstrip()
        if not prev or not nxt:
            return False
        if prev.endswith(_TERMINAL_PUNCT):
            return False
        return nxt[:1].islower()


@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class TableFragmentContribution:
    """Root identity of one fragment that joined a continued table.

    The projected table keeps the first fragment's text, attrs, label, and
    anchor. This record is the ordered account of what each fragment supplied,
    so a later caption or attr map is not treated as never having been present.
    """

    text: str
    attrs: FrozenDict
    label: str | None
    anchor: SourceAnchor

    def __post_init__(self) -> None:
        if not isinstance(self.text, str):
            raise TypeError("TableFragmentContribution.text must be a string")
        if self.label is not None and not isinstance(self.label, str):
            raise TypeError("TableFragmentContribution.label must be a string or None")
        if not isinstance(self.anchor, SourceAnchor):
            raise TypeError("TableFragmentContribution.anchor must be a SourceAnchor")
        if type(self.attrs) is not FrozenDict:
            raise TypeError("TableFragmentContribution.attrs must be a FrozenDict")
        for key, value in self.attrs.items():
            if type(key) is not str or type(value) is not str:
                raise TypeError("TableFragmentContribution.attrs keys and values must be strings")


@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class ContinuedTableContribution:
    """Ordered root contributions of one table that crossed a page break."""

    fragments: tuple[TableFragmentContribution, ...]

    def __post_init__(self) -> None:
        if not isinstance(self.fragments, tuple):
            raise TypeError("ContinuedTableContribution.fragments must be a tuple")
        if len(self.fragments) < 2:
            raise ValueError("a continued table records every joined fragment, at least two")
        if not all(isinstance(fragment, TableFragmentContribution) for fragment in self.fragments):
            raise TypeError(
                "ContinuedTableContribution.fragments must contain TableFragmentContribution values"
            )


@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class ComposedDocument:
    """A whole-document SourceDocumentIR composed from per-page block sequences.

    ``root`` holds the composed body followed (if any) by one unified FOOTNOTE
    container. ``composition_findings`` records every join the judge made and any
    fragment it could not resolve — nothing is silently merged or dropped.
    ``continued_table_contributions`` is the ordered root identity of each
    fragment of each continued table. The projected table node may keep the
    first fragment's text, attrs, label, and anchor; the contribution is what
    shows that later fragments were supplied.
    """

    root: SourceDocumentNode
    page_count: int
    composition_findings: tuple[str, ...]
    continued_table_contributions: tuple[ContinuedTableContribution, ...]


def _table_fragment(node: SourceDocumentNode) -> TableFragmentContribution:
    """Capture one table fragment's root identity before projection drops it."""
    attrs = node.attrs if type(node.attrs) is FrozenDict else FrozenDict(node.attrs)
    return TableFragmentContribution(
        text=node.text,
        attrs=attrs,
        label=node.label,
        anchor=node.anchor,
    )


def _merge_table(open_table: SourceDocumentNode, next_table: SourceDocumentNode) -> SourceDocumentNode:
    """Grow ``open_table`` by appending every child of ``next_table``.

    Rows continue the grid. A nested footnote or other non-row child is an
    explicit source occurrence and stays with the table; it is not dropped
    because it is not a ``TABLE_ROW``. Root text, attrs, label, and anchor stay
    the first fragment's projection. Later fragments are not concatenated into
    that text; ``compose_pages`` records them on the composition result.
    """
    tiers = [open_table.assurance_tier, next_table.assurance_tier]
    return SourceDocumentNode(
        kind=SourceDocumentNodeKind.TABLE,
        assurance_tier=_weakest(tiers),
        anchor=open_table.anchor,
        label=open_table.label,
        text=open_table.text,
        children=open_table.children + next_table.children,
        attrs=open_table.attrs,
    )


def _merge_paragraph(
    open_para: SourceDocumentNode,
    next_para: SourceDocumentNode,
    *,
    heuristic: bool,
) -> SourceDocumentNode:
    """Stitch two paragraph fragments split by a page break into one.

    A mechanical continuation join is derived text. Its assurance cannot stay
    above ``SINGLE_WITNESS``, the tier this module already uses for one
    mechanical witness, and it cannot rise above a weaker part. The join is
    not a legal placement decision.
    """
    joined = f"{open_para.text.rstrip()} {next_para.text.lstrip()}".strip()
    tiers = [open_para.assurance_tier, next_para.assurance_tier]
    if heuristic:
        tiers.append(AssuranceTier.SINGLE_WITNESS)
    return SourceDocumentNode(
        kind=SourceDocumentNodeKind.PARAGRAPH,
        assurance_tier=_weakest(tiers),
        anchor=open_para.anchor,
        label=open_para.label,
        text=joined,
        children=open_para.children + next_para.children,
        attrs=open_para.attrs,
    )


def compose_pages(
    pages: Sequence[Sequence[SourceDocumentNode]],
    root_anchor,
    *,
    judge: ContinuationJudge | None = None,
) -> ComposedDocument:
    """Compose per-page top-level block sequences into one document tree.

    ``pages[i]`` is page i's top-level blocks in reading order. Footnotes are
    pulled out of every page and gathered into ONE trailing FOOTNOTE container
    (the "one giant footnote set" for a multi-page table). Tables and paragraphs
    that cross a page break are merged when ``judge`` says they continue.

    A continued table's projected node keeps the first fragment's root text,
    attrs, label, and anchor. Each joined fragment is appended, in supply
    order, to that table's contribution. The contribution cannot be recovered
    from the projected node: a later merge still carries the first fragment's
    root fields, so the record is accumulated as fragments are admitted.
    """
    judge = judge or DefaultContinuationJudge()
    heuristic_paragraph_join = isinstance(judge, DefaultContinuationJudge)
    body: list[SourceDocumentNode] = []
    footnotes: list[SourceDocumentNode] = []
    findings: list[str] = []
    # Parallel to ``body``. A table run accumulates every admitted fragment;
    # other blocks hold None. Re-reading the projected node would see only the
    # first fragment's root fields.
    fragment_runs: list[list[TableFragmentContribution] | None] = []

    def _last_open() -> SourceDocumentNode | None:
        return body[-1] if body else None

    def _append_block(node: SourceDocumentNode) -> None:
        body.append(node)
        if node.kind is SourceDocumentNodeKind.TABLE:
            fragment_runs.append([_table_fragment(node)])
        else:
            fragment_runs.append(None)

    def _continue_table(open_table: SourceDocumentNode, next_table: SourceDocumentNode) -> None:
        body[-1] = _merge_table(open_table, next_table)
        run = fragment_runs[-1]
        if run is None:
            raise RuntimeError("a continued table is missing its fragment record")
        run.append(_table_fragment(next_table))

    for page_idx, blocks in enumerate(pages):
        for pos, node in enumerate(blocks):
            if node.kind is SourceDocumentNodeKind.FOOTNOTE:
                footnotes.append(node)
                continue
            open_node = _last_open()
            # Only a page's LEADING non-footnote block may continue the prior page.
            is_page_lead = pos == 0 or all(
                b.kind is SourceDocumentNodeKind.FOOTNOTE for b in blocks[:pos]
            )
            if (
                is_page_lead
                and page_idx > 0
                and open_node is not None
                and open_node.kind is SourceDocumentNodeKind.TABLE
                and node.kind is SourceDocumentNodeKind.TABLE
                and judge.continues_table(open_node, node)
            ):
                _continue_table(open_node, node)
                findings.append(f"merged table across page {page_idx}→{page_idx + 1}")
                continue
            if (
                is_page_lead
                and page_idx > 0
                and open_node is not None
                and open_node.kind is SourceDocumentNodeKind.PARAGRAPH
                and node.kind is SourceDocumentNodeKind.PARAGRAPH
                and judge.continues_paragraph(open_node, node)
            ):
                body[-1] = _merge_paragraph(
                    open_node,
                    node,
                    heuristic=heuristic_paragraph_join,
                )
                findings.append(f"stitched paragraph across page {page_idx}→{page_idx + 1}")
                continue
            _append_block(node)

    children = tuple(body)
    if footnotes:
        footnote_root = SourceDocumentNode(
            kind=SourceDocumentNodeKind.FOOTNOTE,
            assurance_tier=_weakest([f.assurance_tier for f in footnotes]),
            anchor=root_anchor,
            label="footnotes",
            children=tuple(footnotes),
            attrs={"role": "unified_footnotes"},
        )
        children = children + (footnote_root,)

    root = SourceDocumentNode(
        kind=SourceDocumentNodeKind.WORK_ROOT,
        assurance_tier=_weakest([c.assurance_tier for c in children]) if children else AssuranceTier.UNADJUDICATED_PROPOSAL,
        anchor=root_anchor,
        children=children,
    )
    continued = tuple(
        ContinuedTableContribution(fragments=tuple(run))
        for run in fragment_runs
        if run is not None and len(run) > 1
    )
    return ComposedDocument(
        root=root,
        page_count=len(pages),
        composition_findings=tuple(findings),
        continued_table_contributions=continued,
    )
