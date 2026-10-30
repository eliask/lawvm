"""Docling structural producer — a learned-layout candidate witness (D4).

Docling (IBM's ``docling`` + TableFormer) reads a page with a LEARNED layout
model and a learned table-structure model. It is NOT "the parser": like
pdfplumber (geometric) and pypdfium2 (content-stream), it is one more
INDEPENDENT structural witness whose proposals feed the SAME producer-neutral
adjudication (``lawvm.core.source_document.adjudication``). Its distinctive
value is REAL TABLE STRUCTURE — TableFormer emits a cell grid, so a Docling
table lowers to a ``TABLE`` with true ``TABLE_ROW`` / ``TABLE_CELL`` children
(preserving each cell's text and a header flag), which the geometric and
content-stream producers cannot reconstruct. A different model, a different
failure mode: exactly what an adjudicator wants a second witness for.

Raw Docling output is ``SINGLE_WITNESS`` — it is ONE producer. Corroboration
(and therefore ``MULTI_WITNESS_ADJUDICATED``) happens in adjudication, never by
trusting a producer species (AGENTS.md §0; ``ir.AssuranceTier``). The producer
does not assign itself a higher tier.

Determinism firewall (AGENTS.md §2.10): the heavy ``docling`` import is LAZY —
never at module top — so this module imports with the backend absent, and the
whole pipeline runs offline with every model backend off. The
``DoclingDocument -> nodes`` conversion is factored into a PURE module-level
function (``docling_document_to_nodes``) over a minimal typed VIEW of a Docling
document, so the structural lowering is exercised by a fake WITHOUT the docling
dependency, network, or a real PDF.

Discipline (AGENTS.md §1.9, §1.10): typed frozen carriers; tuple children,
never list; a page Docling cannot read is a typed raise, never a silent empty.
"""
from dataclasses import dataclass, field
from typing import Protocol
from collections.abc import Iterable, Sequence

from lawvm.core.source_document.anchors import BBox, SourceAnchor
from lawvm.core.source_document.extraction import SourceManifestation
from lawvm.core.source_document.ir import (
    AssuranceTier,
    SourceDocumentNode,
    SourceDocumentNodeKind,
)

# The governed leaf kinds a Docling element may lower to. A block label Docling
# emits that is not in this map lowers to PARAGRAPH (honest fallback, never a
# relabel of a governed kind and never a silent drop).
_HEADING_LABELS: frozenset[str] = frozenset(
    {"section_header", "title", "page_header", "heading", "subtitle"}
)
_FOOTNOTE_LABELS: frozenset[str] = frozenset({"footnote"})

# ---------------------------------------------------------------------------
# Minimal typed VIEW of a Docling document (the pure-seam boundary).
#
# The pure converter reads ONLY these tiny structures, never the real
# ``docling.datamodel`` types, so a test drives it with a fake and no docling
# dependency. The lazy adapter (``_docling_document_to_view``) is the ONLY code
# that touches the real docling API.
# ---------------------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class DoclingBBoxView:
    """A Docling provenance bbox in its NATIVE coord system (pre-normalization).

    Docling emits geometry as a ``docling_core`` ``BoundingBox`` carrying
    ``l/t/r/b`` in PDF points and a ``coord_origin`` that is TOPLEFT for some
    inputs and BOTTOMLEFT for others. This view carries the raw fields plus the
    page height so the coord-origin normalization into the top-left ``BBox``
    convention (``anchors.py::BBox``) is a PURE function testable with a fake —
    the flip never hides inside the untested docling seam.
    """

    left: float
    top: float
    right: float
    bottom: float
    coord_origin: str = "TOPLEFT"
    page_height: float = 0.0


def _normalized_bbox(view: DoclingBBoxView | None) -> BBox | None:
    """Normalize a native Docling bbox into the top-left ``BBox`` convention.

    ``anchors.py::BBox`` is PDF points, origin TOP-LEFT (y grows downward, so
    ``y0`` is the top edge and ``y1`` the bottom edge, ``y1 >= y0``). A Docling
    BOTTOMLEFT bbox has its origin at the page bottom (y grows upward, ``top`` is
    the larger value), so it is flipped by ``page_height - y``; a TOPLEFT bbox is
    already in the target convention. Degenerate (page_height == 0 on a bottom-
    left box, or otherwise unorderable) geometry returns ``None`` rather than a
    bogus anchor — the cell simply carries no geometry.
    """
    if view is None:
        return None
    if view.coord_origin.strip().upper() == "BOTTOMLEFT":
        y0 = view.page_height - view.top
        y1 = view.page_height - view.bottom
    else:
        y0 = view.top
        y1 = view.bottom
    x0, x1 = view.left, view.right
    if x1 < x0:
        x0, x1 = x1, x0
    if y1 < y0:
        y0, y1 = y1, y0
    try:
        return BBox(x0=float(x0), y0=float(y0), x1=float(x1), y1=float(y1))
    except (ValueError, TypeError):
        return None


@dataclass(frozen=True, slots=True)
class DoclingCellView:
    """One TableFormer grid cell: its text, header flag, and native geometry."""

    text: str
    is_header: bool = False
    bbox: DoclingBBoxView | None = None


@dataclass(frozen=True, slots=True)
class DoclingBlockView:
    """One non-table Docling element: a governed label, text, and geometry."""

    label: str
    text: str
    bbox: DoclingBBoxView | None = None


@dataclass(frozen=True, slots=True)
class DoclingTableView:
    """A TableFormer table as a rectangular grid of cells (rows of cells)."""

    rows: tuple[tuple[DoclingCellView, ...], ...]
    caption: str = ""
    bbox: DoclingBBoxView | None = None


@dataclass(frozen=True, slots=True)
class DoclingPageView:
    """A page's Docling elements in reading order: blocks and tables interleaved.

    ``elements`` is the reading-order sequence; each entry is either a
    ``DoclingBlockView`` (heading / paragraph / footnote) or a
    ``DoclingTableView`` (a cell grid). The converter walks it in order so the
    emitted node sequence preserves Docling's reading order.
    """

    elements: tuple[object, ...] = field(default_factory=tuple)
    findings: tuple[str, ...] = ()
    established_blank: bool = False


class _DoclingDocumentLike(Protocol):
    """Structural typing for the real ``docling`` document the adapter reads.

    Only ``iterate_items`` is consumed — a docling ``DoclingDocument`` yields
    ``(item, level)`` pairs from it; each item is read via getattr, never a
    concrete docling type, so this stays a minimal structural view.
    """

    def iterate_items(self) -> Iterable[tuple[object, object]]: ...


# ---------------------------------------------------------------------------
# The PURE converter (no docling, no network, no PDF — fully testable).
# ---------------------------------------------------------------------------


def _cell_node(
    cell: DoclingCellView, *, artifact_digest: str, page_num: int, row: int, col: int
) -> SourceDocumentNode:
    return SourceDocumentNode(
        kind=SourceDocumentNodeKind.TABLE_CELL,
        assurance_tier=AssuranceTier.SINGLE_WITNESS,
        anchor=SourceAnchor(
            artifact_digest=artifact_digest,
            locator=f"docling:page={page_num};table;row={row};col={col}",
            page_num=page_num,
            bbox=_normalized_bbox(cell.bbox),
        ),
        text=cell.text,
        attrs={"is_header": "1" if cell.is_header else "0"},
    )


def _table_node(
    table: DoclingTableView, *, artifact_digest: str, page_num: int
) -> SourceDocumentNode:
    """Lower a TableFormer grid into a TABLE with TABLE_ROW/TABLE_CELL children."""
    row_nodes: list[SourceDocumentNode] = []
    for row_idx, row in enumerate(table.rows):
        cell_nodes = tuple(
            _cell_node(
                cell,
                artifact_digest=artifact_digest,
                page_num=page_num,
                row=row_idx,
                col=col_idx,
            )
            for col_idx, cell in enumerate(row)
        )
        row_nodes.append(
            SourceDocumentNode(
                kind=SourceDocumentNodeKind.TABLE_ROW,
                assurance_tier=AssuranceTier.SINGLE_WITNESS,
                anchor=SourceAnchor(
                    artifact_digest=artifact_digest,
                    locator=f"docling:page={page_num};table;row={row_idx}",
                    page_num=page_num,
                ),
                children=cell_nodes,
            )
        )
    return SourceDocumentNode(
        kind=SourceDocumentNodeKind.TABLE,
        assurance_tier=AssuranceTier.SINGLE_WITNESS,
        anchor=SourceAnchor(
            artifact_digest=artifact_digest,
            locator=f"docling:page={page_num};table",
            page_num=page_num,
            bbox=_normalized_bbox(table.bbox),
        ),
        text=table.caption,
        children=tuple(row_nodes),
    )


def _block_kind(label: str) -> SourceDocumentNodeKind:
    key = label.strip().lower()
    if key in _HEADING_LABELS:
        return SourceDocumentNodeKind.HEADING
    if key in _FOOTNOTE_LABELS:
        return SourceDocumentNodeKind.FOOTNOTE
    return SourceDocumentNodeKind.PARAGRAPH


def _block_node(
    block: DoclingBlockView, *, artifact_digest: str, page_num: int
) -> SourceDocumentNode:
    return SourceDocumentNode(
        kind=_block_kind(block.label),
        assurance_tier=AssuranceTier.SINGLE_WITNESS,
        anchor=SourceAnchor(
            artifact_digest=artifact_digest,
            locator=f"docling:page={page_num}",
            page_num=page_num,
            bbox=_normalized_bbox(block.bbox),
        ),
        text=block.text,
    )


class DoclingItemDropped(RuntimeError):
    """An element Docling returned that this producer will not lower silently."""


def docling_document_to_nodes(
    page: DoclingPageView,
    *,
    artifact_digest: str,
    page_num: int,
    findings: list[str] | None = None,
) -> tuple[SourceDocumentNode, ...]:
    """Lower one page's Docling elements into typed ``SourceDocumentNode``s.

    PURE: takes a minimal typed VIEW of an already-parsed Docling page (no
    docling dependency, no network, no PDF). Reading order is preserved.
    Headings→HEADING, footnotes→FOOTNOTE, other blocks→PARAGRAPH; a table→TABLE
    with real TABLE_ROW/TABLE_CELL children (cell text + ``is_header`` flag).
    Every node is ``SINGLE_WITNESS`` (one producer; corroboration is
    adjudication's job) and carries a ``docling:page={page_num}`` anchor.
    """
    nodes: list[SourceDocumentNode] = []
    for element in page.elements:
        if isinstance(element, DoclingTableView):
            nodes.append(
                _table_node(element, artifact_digest=artifact_digest, page_num=page_num)
            )
        elif isinstance(element, DoclingBlockView):
            nodes.append(
                _block_node(element, artifact_digest=artifact_digest, page_num=page_num)
            )
        else:
            message = (
                "docling element dropped "
                f"(ungoverned view kind {type(element).__name__})"
            )
            if findings is not None:
                findings.append(message)
            else:
                raise DoclingItemDropped(message)
    return tuple(nodes)


# ---------------------------------------------------------------------------
# The lazy adapter: real ``DoclingDocument`` -> per-page views. The ONLY code
# that touches the docling API; imported inside the method so the module is
# importable offline.
# ---------------------------------------------------------------------------


def _as_float(value: object) -> float | None:
    """A numeric ``value`` as a float, or ``None`` (bools are not coordinates)."""
    if isinstance(value, bool):
        return None
    if isinstance(value, (int, float)):
        return float(value)
    return None


def _bbox_view_from_docling(raw_bbox: object, page_height: float) -> DoclingBBoxView | None:
    """Read a docling ``BoundingBox`` into the native ``DoclingBBoxView``.

    Reads ``l/t/r/b`` and the ``coord_origin`` (a docling ``CoordOrigin`` enum
    exposing ``.value`` == ``"TOPLEFT"`` / ``"BOTTOMLEFT"``) via getattr, so a
    field rename narrows to text-only cells rather than crashing. The pure
    ``_normalized_bbox`` does the coord flip; this seam only transcribes.
    """
    if raw_bbox is None:
        return None
    left = _as_float(getattr(raw_bbox, "l", None))
    top = _as_float(getattr(raw_bbox, "t", None))
    right = _as_float(getattr(raw_bbox, "r", None))
    bottom = _as_float(getattr(raw_bbox, "b", None))
    if left is None or top is None or right is None or bottom is None:
        return None
    origin = getattr(raw_bbox, "coord_origin", None)
    origin_str = str(getattr(origin, "value", None) or getattr(origin, "name", None) or origin or "TOPLEFT")
    return DoclingBBoxView(
        left=left,
        top=top,
        right=right,
        bottom=bottom,
        coord_origin=origin_str,
        page_height=float(page_height),
    )


def _prov_bbox_view(item: object, page_heights: dict[int, float]) -> DoclingBBoxView | None:
    """Read a docling item's first provenance bbox (``item.prov[0].bbox``)."""
    prov = getattr(item, "prov", None)
    if not prov:
        return None
    first = prov[0]
    page_no = getattr(first, "page_no", None)
    page_height = page_heights.get(page_no, 0.0) if isinstance(page_no, int) else 0.0
    return _bbox_view_from_docling(getattr(first, "bbox", None), page_height)


def _row_cells_from_table_item(
    table_item: object, page_height: float
) -> tuple[tuple[DoclingCellView, ...], ...]:
    """Read a docling ``TableItem``'s grid into rows of ``DoclingCellView``.

    Docling exposes a table as ``table_item.data`` with a ``grid`` (a list of
    rows, each a list of cells carrying ``.text``, a ``.column_header`` /
    ``.row_header`` flag, and a native ``.bbox``). Read defensively via getattr so
    a docling minor-version field rename degrades to text-only cells rather than
    crashing the ingest. Each cell's ``.bbox`` is threaded (unnormalized) so the
    pure converter can populate ``SourceAnchor.bbox``.
    """
    data = getattr(table_item, "data", None)
    grid = getattr(data, "grid", None) if data is not None else None
    if not grid:
        return ()
    rows: list[tuple[DoclingCellView, ...]] = []
    for grid_row in grid:
        cells: list[DoclingCellView] = []
        for cell in grid_row:
            text = str(getattr(cell, "text", "") or "")
            is_header = bool(
                getattr(cell, "column_header", False) or getattr(cell, "row_header", False)
            )
            cells.append(
                DoclingCellView(
                    text=text,
                    is_header=is_header,
                    bbox=_bbox_view_from_docling(getattr(cell, "bbox", None), page_height),
                )
            )
        rows.append(tuple(cells))
    return tuple(rows)


class DoclingDocumentViews(dict[int, DoclingPageView]):
    """Per-page views plus residuals that have no page (missing provenance)."""

    unplaced_findings: tuple[str, ...]

    def __init__(
        self,
        *args: object,
        unplaced_findings: tuple[str, ...] = (),
        **kwargs: object,
    ) -> None:
        super().__init__(*args, **kwargs)
        self.unplaced_findings = unplaced_findings


def _docling_item_page(item: object) -> int | None:
    """1-indexed provenance page, or ``None`` when provenance is missing.

    Missing provenance is not page 1. Callers record a residual instead of
    attaching the item to an unrelated page.
    """
    prov = getattr(item, "prov", None)
    if prov:
        page_no = getattr(prov[0], "page_no", None)
        if isinstance(page_no, int) and page_no >= 1:
            return page_no
    return None


def _docling_document_to_page_views(doc: _DoclingDocumentLike) -> DoclingDocumentViews:
    """Group a real ``DoclingDocument``'s items into per-(1-indexed)-page views.

    Reads only the docling item surface (``label``, ``text``, provenance page
    number, and ``TableItem`` grid) via getattr, so a docling version skew
    narrows recall rather than raising. This is the sole docling-API-touching
    seam; the conversion into typed nodes is the pure function above. The docling
    import is dynamic (``import_module``) so this module resolves offline.
    """
    import importlib

    table_item_cls = importlib.import_module("docling_core.types.doc").TableItem

    # Per-(1-indexed)-page height (PDF points) for the bottom-left→top-left flip.
    page_heights: dict[int, float] = {}
    for page_no, page_item in getattr(doc, "pages", {}).items():
        size = getattr(page_item, "size", None)
        height = getattr(size, "height", None)
        if isinstance(page_no, int) and isinstance(height, (int, float)):
            page_heights[page_no] = float(height)

    by_page: dict[int, list[object]] = {}
    page_findings: dict[int, list[str]] = {}
    unplaced: list[str] = []

    for item, _level in doc.iterate_items():
        page = _docling_item_page(item)
        label = str(getattr(item, "label", "") or type(item).__name__)
        if page is None:
            unplaced.append(
                f"docling item dropped (missing provenance; label={label!r})"
            )
            continue
        bucket = by_page.setdefault(page, [])
        if isinstance(item, table_item_cls):
            # Docling exposes the caption as ``caption_text(doc)`` (a method) on
            # some versions and a plain attr on others — read defensively.
            caption_attr = getattr(item, "caption_text", "")
            caption = caption_attr(doc) if callable(caption_attr) else caption_attr
            bucket.append(
                DoclingTableView(
                    rows=_row_cells_from_table_item(item, page_heights.get(page, 0.0)),
                    caption=str(caption or ""),
                    bbox=_prov_bbox_view(item, page_heights),
                )
            )
        else:
            text = str(getattr(item, "text", "") or "")
            if not text.strip():
                page_findings.setdefault(page, []).append(
                    f"docling empty-text item dropped (page={page} label={label!r})"
                )
                continue
            bucket.append(
                DoclingBlockView(
                    label=label, text=text, bbox=_prov_bbox_view(item, page_heights)
                )
            )

    views = DoclingDocumentViews(unplaced_findings=tuple(unplaced))
    pages = set(by_page) | set(page_findings)
    for page in pages:
        views[page] = DoclingPageView(
            elements=tuple(by_page.get(page, ())),
            findings=tuple(page_findings.get(page, ())),
        )
    return views


class DoclingStructuralProducer:
    """Docling learned-layout + TableFormer producer (satisfies ``_VisionProducer``).

    A candidate structural witness with a DIFFERENT failure mode than the
    geometric (pdfplumber) and content-stream (pypdfium2) producers, whose
    distinctive contribution is real table cell grids. ``propose_page`` returns
    typed ``SourceDocumentNode``s (a table carries its TABLE_ROW/TABLE_CELL
    children — richer than a flat ``ExtractionAssertion``), matching the ingest
    producer protocol shape so a caller can pass it as the structural producer.
    Every node is ``SINGLE_WITNESS``; the adjudicator raises assurance.
    """

    def __init__(self) -> None:
        self._converted_cache: dict[str, dict[int, DoclingPageView]] = {}
        self._residuals: list[str] = []
        self._residual_seen: set[str] = set()

    @property
    def residuals(self) -> tuple[str, ...]:
        """Empty-text drops and items with no provenance. Not a silent ``()``."""
        return tuple(self._residuals)

    def _remember_residual(self, text: str) -> None:
        if text in self._residual_seen:
            return
        self._residual_seen.add(text)
        self._residuals.append(text)

    @property
    def producer_id(self) -> str:
        return "docling"

    def is_available(self) -> bool:
        """True iff the ``docling`` extra is importable (the determinism firewall)."""
        import importlib.util

        return importlib.util.find_spec("docling") is not None

    def _page_views(self, manifestation: SourceManifestation) -> dict[int, DoclingPageView]:
        """Convert (once, cached per artifact) the PDF into per-page Docling views."""
        cached = self._converted_cache.get(manifestation.artifact_digest)
        if cached is not None:
            return cached
        import importlib
        import io

        # Dynamic imports so the module resolves offline (docling extra only).
        converter_cls = importlib.import_module("docling.document_converter").DocumentConverter
        stream_cls = importlib.import_module("docling.datamodel.base_models").DocumentStream

        # Docling's stream source needs a filename hint for format detection.
        stream = stream_cls(
            name=f"{manifestation.artifact_digest[:16]}.pdf",
            stream=io.BytesIO(manifestation.source_bytes),
        )
        result = converter_cls().convert(stream)
        views = _docling_document_to_page_views(result.document)
        self._converted_cache[manifestation.artifact_digest] = views
        return views

    def propose_page(
        self, manifestation: SourceManifestation, page_num: int
    ) -> tuple[SourceDocumentNode, ...]:
        """Return 1-indexed ``page_num``'s Docling structural nodes.

        The whole document is converted once (cached per artifact digest); this
        returns the requested page's slice. A page absent from that conversion
        raises ``DoclingPageUnread`` — never a silent ``()``. Empty-text drops
        and items with no provenance are recorded on ``residuals``.
        """
        views = self._page_views(manifestation)
        for text in getattr(views, "unplaced_findings", ()):
            self._remember_residual(text)
        page = views.get(page_num)
        if page is None:
            raise DoclingPageUnread(page_num, reason="page_absent")
        for text in page.findings:
            self._remember_residual(text)
        dropped: list[str] = []
        nodes = docling_document_to_nodes(
            page,
            artifact_digest=manifestation.artifact_digest,
            page_num=page_num,
            findings=dropped,
        )
        for text in dropped:
            self._remember_residual(text)
        return nodes


DOCLING_PAGE_ABSENT_RULE_ID = "lawvm_docling_page_absent"
DOCLING_PAGE_NO_ITEMS_RULE_ID = "lawvm_docling_page_no_items"
DOCLING_PAGE_BLANK_RULE_ID = "lawvm_docling_page_blank"
DOCLING_PAGE_POPULATION_RULE_ID = "lawvm_docling_expected_page_population"


def docling_page_status(page: object) -> str:
    """``represented``, ``blank``, or ``unread`` for one expected page.

    A view that is not a ``DoclingPageView`` is already a represented page (a
    caller-supplied sentinel). An empty element tuple is unread unless the view
    says the page was independently established blank. Emptiness is not that
    witness.
    """
    if page is None:
        return "unread"
    if not isinstance(page, DoclingPageView):
        return "represented"
    if page.elements:
        return "represented"
    if page.established_blank:
        return "blank"
    return "unread"


class DoclingPagePopulationUnread(RuntimeError):
    """The input PDF's page count could not be read. Not a view-derived guess."""

    rule_id = DOCLING_PAGE_POPULATION_RULE_ID

    def __init__(self, detail: str) -> None:
        self.detail = detail
        super().__init__(f"{self.rule_id}: {detail}")


def pdf_page_count(pdf_bytes: bytes) -> int:
    """Page count of ``pdf_bytes``. A read failure stays typed."""
    import importlib

    from lawvm.ingest.visual import PDFIUM_LOCK

    pdfium = importlib.import_module("pypdfium2")
    try:
        with PDFIUM_LOCK:
            doc = pdfium.PdfDocument(pdf_bytes)
            try:
                return len(doc)
            finally:
                doc.close()
    except Exception as exc:
        raise DoclingPagePopulationUnread(str(exc)) from exc


def _docling_population_limit(
    expected_page_count: int, max_pages: int
) -> int:
    if expected_page_count < 0:
        raise ValueError("expected_page_count must be >= 0")
    if max_pages < 0:
        raise ValueError("max_pages must be >= 0")
    return min(expected_page_count, max_pages)


def _record_docling_view_findings(
    producer: DoclingStructuralProducer, views: DoclingDocumentViews | dict[int, DoclingPageView]
) -> None:
    """Copy unplaced and per-page findings onto ``producer.residuals``.

    Recording happens before a ``DoclingPageUnread`` raise so a gap does not
    drop the findings already attached to the conversion. The expected-page
    population is recorded by ``structural_pages``, not by ``max(views)``.
    """
    for text in getattr(views, "unplaced_findings", ()):
        producer._remember_residual(text)
    for page in views.values():
        for text in page.findings:
            producer._remember_residual(text)


def structural_pages(
    producer: DoclingStructuralProducer,
    manifestation: SourceManifestation,
    *,
    max_pages: int = 200,
    expected_page_count: int | None = None,
) -> Sequence[tuple[SourceDocumentNode, ...]]:
    """Convenience: every expected page's Docling nodes, ready for ``compose_pages``.

    A caller that wants a whole-document Docling read (instead of one page)
    passes these page sequences straight into
    ``lawvm.core.source_document.composition.compose_pages`` — the multi-page
    table / footnote composition then runs producer-neutrally over Docling's
    output exactly as over any other producer's.

    The population is ``1..min(expected_page_count, max_pages)``.
    ``expected_page_count`` is the input's page count; when omitted it is read
    from the PDF bytes. ``max_pages`` is an explicit sampling limit: pages past
    it are outside the population. Every page in the population is represented,
    an independently established blank (an aligned empty tuple), or unread.
    Unread pages are recorded, then the first one raises ``DoclingPageUnread``.
    A view with no converted items is unread, not blank.
    """
    views = producer._page_views(manifestation)
    _record_docling_view_findings(producer, views)
    if expected_page_count is None:
        expected_page_count = pdf_page_count(manifestation.source_bytes)
    limit = _docling_population_limit(expected_page_count, max_pages)
    unread: list[tuple[int, str]] = []
    for page_num in range(1, limit + 1):
        page = views.get(page_num)
        status = docling_page_status(page)
        if status == "blank":
            producer._remember_residual(
                f"docling page blank page={page_num} rule_id={DOCLING_PAGE_BLANK_RULE_ID}"
            )
        elif status == "unread":
            if page is None:
                rule_id = DOCLING_PAGE_ABSENT_RULE_ID
                reason = "page_absent"
                detail = "absent"
            else:
                rule_id = DOCLING_PAGE_NO_ITEMS_RULE_ID
                reason = "no_items"
                detail = "no items"
            producer._remember_residual(
                f"docling page {detail} page={page_num} rule_id={rule_id}"
            )
            unread.append((page_num, reason))
    pages: list[tuple[SourceDocumentNode, ...]] = []
    unread_at = {page_num: reason for page_num, reason in unread}
    for page_num in range(1, limit + 1):
        if page_num in unread_at:
            raise DoclingPageUnread(page_num, reason=unread_at[page_num])
        page = views.get(page_num)
        if not isinstance(page, DoclingPageView):
            raise DoclingPageUnread(page_num, reason="page_absent")
        if docling_page_status(page) == "blank":
            pages.append(())
            continue
        dropped: list[str] = []
        pages.append(
            docling_document_to_nodes(
                page,
                artifact_digest=manifestation.artifact_digest,
                page_num=page_num,
                findings=dropped,
            )
        )
        for text in dropped:
            producer._remember_residual(text)
    return pages


class DoclingPageUnread(RuntimeError):
    """A page Docling did not return a view for.

    Distinct from ``DoclingUnavailable`` (the extra is missing). A missing page
    is a typed raise, never a silent empty tuple.
    """

    def __init__(self, page_num: int, *, reason: str) -> None:
        self.page_num = page_num
        self.reason = reason
        super().__init__(f"docling page {page_num} unread ({reason})")


class DoclingUnavailable(RuntimeError):
    """Raised when Docling page nodes are requested but the ``docling`` extra is absent.

    A typed raise, never a silent empty (AGENTS.md §1.10): "docling not installed"
    and "docling read this page as blank" are DIFFERENT facts — the former is a
    capability gap the caller must route around, the latter is a genuine residual.
    """


def docling_page_nodes(
    manifestation: SourceManifestation,
    page_num: int,
    *,
    producer: DoclingStructuralProducer | None = None,
) -> tuple[SourceDocumentNode, ...]:
    """Thin ``is_available``-gated adapter: one page's Docling structural nodes.

    The reader calls this to obtain Docling's structural proposal for a single
    page — a ``TABLE`` carries real ``TABLE_ROW``/``TABLE_CELL`` children, the
    distinctive contribution a dense municipality×tax-class grid needs. It reuses
    the producer's existing lowering verbatim (no new conversion path); this is
    only the availability gate + a page slice, so routing stays central (the
    caller wires it into ``converge_page``, not this function).

    Determinism firewall (AGENTS.md §2.10): if the ``docling`` extra is not
    importable, this raises ``DoclingUnavailable`` — a typed capability gap, never
    a silent ``()`` that a caller could mistake for "Docling saw a blank page".
    Every returned node is ``SINGLE_WITNESS``; corroboration is adjudication's job.

    ``producer`` is injectable so a hermetic test drives the gate and page routing
    with a pre-populated producer and no docling dependency, network, or PDF.
    """
    producer = producer if producer is not None else DoclingStructuralProducer()
    if not producer.is_available():
        raise DoclingUnavailable(
            "docling extra not installed; cannot produce Docling page nodes "
            "(install `docling` to enable the TableFormer structural witness)"
        )
    return producer.propose_page(manifestation, page_num)
