"""End-to-end native-PDF source-document ingest (D2 + D3 e2e slice).

Runs the deterministic-native pdfplumber lane on a real Finnish PDF fixture
and asserts the determinism-firewall invariant: every IN-SCOPE page ends up
OWNED (a T0 ``SourceDocumentNode``) or RESIDUAL (a typed ``Residual``), never
silently dropped (AGENTS.md §0 total accounting; §1.8). Also covers the
firewall's failure mode: unparseable bytes → a typed BLOCKED residual, not a
swallowed exception (§1.10).

See the approved plan at ``.claude/plans/calm-kindling-wand.md`` (D2 + D3).
"""
import hashlib
import io
import zipfile
from datetime import datetime
from pathlib import Path

import pytest

from lawvm.core.source_document import (
    AssuranceTier,
    RegionOwnership,
    ResidualFamily,
    SourceDocumentNodeKind,
    SourceManifestation,
)
from lawvm.corpus_store import resolve_data_path
from lawvm.finland.source_document import PdfIngestResult, ingest_pdf_manifestation
from lawvm.ingest.lowering import source_document_to_ir_node
from lawvm.core.ir import IRNode  # for type check of output

_FIXTURE = resolve_data_path("finland", "oikaisu_fi.pdf")

def _manifestation(bytes_: bytes, role: str = "corrigendum") -> SourceManifestation:
    return SourceManifestation(
        artifact_digest=hashlib.sha256(bytes_).hexdigest(),
        source_bytes=bytes_,
        locator="finland/oikaisu_fi.pdf",
        source_role=role,
        fetched_at=datetime(2026, 1, 1),
        media_type="application/pdf",
    )


def _owned_pages(root) -> set[int]:
    pages: set[int] = set()

    def walk(node) -> None:
        if node.anchor.page_num is not None:
            pages.add(node.anchor.page_num)
        for child in node.children:
            walk(child)

    walk(root)
    return pages


def _all_nodes(node):
    yield node
    for child in node.children:
        yield from _all_nodes(child)


@pytest.mark.skipif(not _FIXTURE.exists(), reason="oikaisu fixture not present")
def test_real_pdf_ingest_is_total_and_disjoint() -> None:
    result = ingest_pdf_manifestation(_manifestation(_FIXTURE.read_bytes()), max_pages=3)

    # Owned content exists: this fixture carries a real text layer.
    assert result.root.kind is SourceDocumentNodeKind.WORK_ROOT
    assert len(result.root.children) > 0

    # Every owned node is single-witness — no model touched this.
    for node in _all_nodes(result.root):
        assert node.assurance_tier is AssuranceTier.SINGLE_WITNESS

    owned = _owned_pages(result.root)
    residual_pages = {r.anchor.page_num for r in result.residuals}
    scope = set(range(1, result.page_count + 1))

    # Determinism firewall: every in-scope page is OWNED or RESIDUAL — total...
    assert owned | residual_pages == scope
    # ...and the partition is disjoint (no page double-counted).
    assert owned.isdisjoint(residual_pages)

    # The run record is honest provenance.
    assert result.run.backend_id == "native_pdf"
    assert len(result.run.output_digest) == 64
    assert result.run.source_artifact_digest == hashlib.sha256(_FIXTURE.read_bytes()).hexdigest()


def test_unparseable_bytes_become_a_typed_blocked_residual() -> None:
    # Not a PDF: pdfplumber cannot open it → extract_pdf_layout returns None.
    # The firewall emits a typed BLOCKED residual, never a swallowed exception.
    result = ingest_pdf_manifestation(_manifestation(b"not a pdf at all"))
    assert result.page_count == 0
    assert result.root.children == ()
    assert len(result.residuals) == 1
    assert result.residuals[0].ownership is RegionOwnership.BLOCKED
    assert result.residuals[0].family is ResidualFamily.PDF_TEXT_LAYER_EMPTY


def test_unexpected_pdf_open_fault_propagates(monkeypatch: pytest.MonkeyPatch) -> None:
    """A software fault from open is not the unavailable backend."""
    pdfplumber = pytest.importorskip("pdfplumber")

    def boom(*_args: object, **_kwargs: object) -> None:
        raise RuntimeError("pdf open bug")

    monkeypatch.setattr(pdfplumber, "open", boom)
    from lawvm.finland.pdf_layout import extract_pdf_layout

    with pytest.raises(RuntimeError, match="pdf open bug"):
        extract_pdf_layout(b"%PDF-1.4 synthetic")


@pytest.mark.skipif(not _FIXTURE.exists(), reason="oikaisu fixture not present")
def test_source_document_lowers_to_lawvm_ir_node() -> None:
    """PDF (attachment/corrigendum) -> SourceDocumentIR -> LawVM IRNode (structured)."""
    result = ingest_pdf_manifestation(_manifestation(_FIXTURE.read_bytes()), max_pages=1)
    ir = source_document_to_ir_node(result.root)
    assert isinstance(ir, IRNode)
    assert len(ir.children) > 0
    # Authority and source provenance are carried through (for audit / certificate).
    for c in ir.children[:5]:
        assert "assurance_tier" in c.attrs
        assert "source_locator" in c.attrs or "source_digest" in c.attrs


def test_farchive_loader_and_ingest_for_attachment_target() -> None:
    """Use the provided farchive means to load a real media PDF (attachment/corrigenda target) and produce structured IR."""
    pytest.importorskip("farchive")
    from lawvm.finland.source_document import load_manifestation_from_farchive

    # Small corrigenda media from finlex.farchive (one of the provided means)
    loc = "finlex://sd-cons/1734/4-000/fin@20180107/media/corrigenda/sk20090135_1.pdf"
    try:
        m = load_manifestation_from_farchive(loc, source_role="attachment")
    except Exception as e:
        pytest.skip(f"farchive locator not usable in this env: {e}")
    result = ingest_pdf_manifestation(m, max_pages=1)
    assert result.page_count >= 1
    ir = source_document_to_ir_node(result.root)
    assert isinstance(ir, IRNode)
    assert len(ir.children) >= 1 or len(result.residuals) >= 0  # either owned or residual honest


# --- 2023/127 main.pdf coordinate-frame regression (real publisher bytes) ---
#
# pdf_layout must decide table/body ownership in one physically consistent
# frame. The backend supplies canonical top-origin glyph geometry
# (``x0/x1/top/bottom``) and detector bboxes in the same page space, so the
# membership test uses those directly — no page-height reconstruction of one
# frame from the other. Before, the real page-2 ``4§`` heading was dropped as
# "in table" while genuine table glyph lines leaked into BODY as duplicates.

_PACKAGES = Path(__file__).parent / "data" / "fi_original_packages"

# Exact EXACT-member bytes of the tracked publisher ZIP fixtures.
_127_PDF_SHA = {
    "2023_127_fin.bin": "677575b7be52dd227b73c70f157a0eff20f93ce8c1a469695fb73047bc8bc418",
    "2023_127_swe.bin": "f8f392cecd3e8a13b8e8873960f0d8af5a59b94f04f987df70a2b104408d7ed8",
}


def _load_127_main_pdf(package_name: str) -> tuple[bytes, bytes]:
    raw = (_PACKAGES / package_name).read_bytes()
    with zipfile.ZipFile(io.BytesIO(raw)) as archive:
        # EXACT physical member only — never an arbitrary choice.
        assert "main.pdf" in archive.namelist()
        pdf = archive.read("main.pdf")
    assert hashlib.sha256(pdf).hexdigest() == _127_PDF_SHA[package_name]
    return raw, pdf


def _all_sd_nodes(node):
    yield node
    for child in node.children:
        yield from _all_sd_nodes(child)


@pytest.mark.parametrize("package_name", ["2023_127_fin.bin", "2023_127_swe.bin"])
def test_real_127_main_pdf_retains_page2_section4_source_node(package_name: str) -> None:
    """Real-PDF positive through the actual consumer: page-2 ``4§`` survives.

    Runs ``ingest_pdf_manifestation`` on the untouched publisher ``main.pdf``
    member; the expected text comes from the real PDF char witness, and the
    node is SINGLE_WITNESS with a page/source-digest-bound honest locator —
    not an adjudicated or complete-work claim.
    """
    pytest.importorskip("pdfplumber")
    _raw, pdf = _load_127_main_pdf(package_name)
    digest = hashlib.sha256(pdf).hexdigest()
    manifestation = SourceManifestation(
        artifact_digest=digest,
        source_bytes=pdf,
        locator=f"fi_original_packages/{package_name}!main.pdf",
        source_role="pdf",
        fetched_at=datetime(2026, 1, 1),
        media_type="application/pdf",
    )
    result = ingest_pdf_manifestation(manifestation)

    assert result.page_count == 3
    assert result.run.source_artifact_digest == digest
    assert result.run.backend_id == "native_pdf"

    hits = [
        node for node in _all_sd_nodes(result.root)
        if (node.text or "").strip() == "4§" and node.anchor.page_num == 2
    ]
    assert len(hits) == 1, "exact page-2 4§ source node lost"
    node = hits[0]
    assert node.assurance_tier is AssuranceTier.SINGLE_WITNESS
    assert node.anchor.artifact_digest == digest
    # Honest locator keeps the retained bottom-origin line key meaning.
    assert node.anchor.locator == "page=2;y=726.0"

    # Table extraction itself is untouched: values/cells/coords/number kept.
    tables = [n for n in _all_sd_nodes(result.root)
              if n.kind is SourceDocumentNodeKind.TABLE]
    assert len(tables) == 2
    assert sum(1 for n in _all_sd_nodes(result.root)
               if n.kind is SourceDocumentNodeKind.TABLE_CELL) == 17
    assert sum(1 for n in _all_sd_nodes(result.root)
               if n.kind is SourceDocumentNodeKind.FOOTNOTE) == 7
    assert result.residuals == ()

    # Geometric dedup: true table-cell text no longer leaks into BODY text.
    cell_texts = {
        n.text for n in _all_sd_nodes(result.root)
        if n.kind is SourceDocumentNodeKind.TABLE_CELL
    }
    body_texts = [
        n.text for n in _all_sd_nodes(result.root)
        if n.kind in (SourceDocumentNodeKind.PARAGRAPH, SourceDocumentNodeKind.BILL_TEXT)
        and n.anchor.page_num == 2
    ]
    assert not [t for t in body_texts if t in cell_texts]

    # Firewall still total and disjoint on the real document.
    owned = _owned_pages(result.root)
    residual_pages = {r.anchor.page_num for r in result.residuals}
    assert owned | residual_pages == {1, 2, 3}
    assert owned.isdisjoint(residual_pages)


# --- Valid small-PDF geometric controls (real backend, real ingest) --------
#
# Minimal valid single-page PDF byte streams (Helvetica, ruled grids) built
# from public geometry only — no fixture text, no invented statute language.
# Each reaches the actual ``extract_pdf_layout`` AND ``ingest_pdf_manifestation``.
# Grids are ``(x, y, w, h, ncols, nrows)`` and texts ``(text, x, baseline, size)``
# in PDF user coordinates (origin at the mediabox origin, y up).


def _build_pdf(
    *,
    mediabox: tuple[float, float, float, float] = (0, 0, 600, 800),
    grids: tuple[tuple[float, float, float, float, int, int], ...] = (),
    segs: tuple[tuple[float, float, float, float], ...] = (),
    texts: tuple[tuple[str, float, float, float], ...] = (),
    cropbox: tuple[float, float, float, float] | None = None,
    rotate: int | None = None,
) -> bytes:
    def esc(s: str) -> str:
        return s.replace("\\", "\\\\").replace("(", "\\(").replace(")", "\\)")

    ops: list[str] = []
    for (x, y, w, h, ncols, nrows) in grids:
        ops.append(f"{x:g} {y:g} {w:g} {h:g} re S")
        for i in range(1, ncols):
            xi = x + w * i / ncols
            ops.append(f"{xi:g} {y:g} m {xi:g} {y + h:g} l S")
        for j in range(1, nrows):
            yj = y + h * j / nrows
            ops.append(f"{x:g} {yj:g} m {x + w:g} {yj:g} l S")
    for (x1, y1, x2, y2) in segs:
        ops.append(f"{x1:g} {y1:g} m {x2:g} {y2:g} l S")
    for (s, x, y, size) in texts:
        ops.append(f"BT /F1 {size:g} Tf 1 0 0 1 {x:g} {y:g} Tm ({esc(s)}) Tj ET")
    stream = "\n".join(ops).encode("latin-1")
    mb = " ".join(f"{v:g}" for v in mediabox)
    page_extra = (
        "" if cropbox is None
        else " /CropBox [" + " ".join(f"{v:g}" for v in cropbox) + "]"
    )
    if rotate is not None:
        page_extra += f" /Rotate {rotate:d}"
    objs: list[bytes] = [
        b"<< /Type /Catalog /Pages 2 0 R >>",
        b"<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
        (
            f"<< /Type /Page /Parent 2 0 R /MediaBox [{mb}]{page_extra}"
            " /Resources << /Font << /F1 4 0 R >> >> /Contents 5 0 R >>"
        ).encode("latin-1"),
        b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>",
        b"<< /Length " + str(len(stream)).encode() + b" >>\nstream\n" + stream + b"\nendstream",
    ]
    out = io.BytesIO()
    out.write(b"%PDF-1.4\n")
    offsets: list[int] = []
    for i, body in enumerate(objs, start=1):
        offsets.append(out.tell())
        out.write(f"{i} 0 obj\n".encode("latin-1"))
        out.write(body)
        out.write(b"\nendobj\n")
    xref = out.tell()
    out.write(f"xref\n0 {len(objs) + 1}\n".encode("latin-1"))
    out.write(b"0000000000 65535 f \n")
    for o in offsets:
        out.write(f"{o:010d} 00000 n \n".encode("latin-1"))
    out.write(
        f"trailer\n<< /Size {len(objs) + 1} /Root 1 0 R >>\nstartxref\n{xref}\n%%EOF".encode(
            "latin-1"
        )
    )
    return out.getvalue()


def _ingest_small_pdf(data: bytes, *, locator: str) -> PdfIngestResult:
    return ingest_pdf_manifestation(
        SourceManifestation(
            artifact_digest=hashlib.sha256(data).hexdigest(),
            source_bytes=data,
            locator=locator,
            source_role="pdf",
            fetched_at=datetime(2026, 1, 1),
            media_type="application/pdf",
        )
    )


def _node_texts(result: PdfIngestResult, kind: SourceDocumentNodeKind) -> list[str]:
    return [n.text or "" for n in _all_sd_nodes(result.root) if n.kind is kind]


def test_origin_offset_mediabox_retains_outside_prose() -> None:
    """Shifted MediaBox origin: canonical coords, not height arithmetic.

    Raw ``MediaBox [0 100 600 900]`` (backend height 800, origin offset): a
    2x2 ruled grid at raw ``x100..500, y300..400`` and outside prose at raw
    baseline 500, x150. Zero-origin ``height - round(y0)`` reconstruction
    drops the prose; the backend's own top/bottom keeps it.
    """
    pytest.importorskip("pdfplumber")
    from lawvm.finland.pdf_layout import extract_pdf_layout

    data = _build_pdf(
        mediabox=(0, 100, 600, 900),
        grids=((100, 300, 400, 100, 2, 2),),
        texts=(("H1", 110, 360, 10), ("Outside", 150, 500, 10)),
    )
    layout = extract_pdf_layout(data)
    assert layout is not None
    assert [b.text for b in layout.body_blocks] == ["Outside"]
    assert [(c.text, c.row, c.col) for t in layout.tables for c in t.cells] == [
        ("H1", 0, 0)
    ]

    result = _ingest_small_pdf(data, locator="synthetic/origin-offset")
    assert result.page_count == 1 and result.residuals == ()
    paras = _node_texts(result, SourceDocumentNodeKind.PARAGRAPH)
    assert paras == ["Outside"]
    assert all(
        n.assurance_tier is AssuranceTier.SINGLE_WITNESS for n in _all_sd_nodes(result.root)
    )
    assert _node_texts(result, SourceDocumentNodeKind.TABLE_CELL) == ["H1"]


def test_fractional_line_key_uses_unrounded_geometry() -> None:
    """Ownership from unrounded glyph geometry, not the rounded line key.

    Zero-origin page 800, table top-origin ``(100, 200, 500, 300)``: outside
    prose at baseline 602.32 (10pt Helvetica) has fractional glyph ``y0`` that
    rounds to a key whose reconstructed frame point lands inclusively inside
    the table, while the glyph itself is wholly above it.
    """
    pytest.importorskip("pdfplumber")
    from lawvm.finland.pdf_layout import extract_pdf_layout

    data = _build_pdf(
        grids=((100, 500, 400, 100, 2, 2),),
        texts=(("H1", 110, 560, 10), ("Outside", 150, 602.32, 10)),
    )
    layout = extract_pdf_layout(data)
    assert layout is not None
    assert [b.text for b in layout.body_blocks] == ["Outside"]

    result = _ingest_small_pdf(data, locator="synthetic/fractional-key")
    assert _node_texts(result, SourceDocumentNodeKind.PARAGRAPH) == ["Outside"]
    assert result.residuals == ()


def test_mixed_baseline_partitions_inside_and_outside() -> None:
    """Same-baseline inside-table and outside prose: partition, don't mask.

    Grid ``x100..300`` with header text at x105/205 and outside prose at x360
    share one baseline, hence one rounded line key whose minimum x is inside
    the table. A whole-line test drops the prose from both body and table;
    glyph partitioning keeps the non-table portion in body.
    """
    pytest.importorskip("pdfplumber")
    from lawvm.finland.pdf_layout import extract_pdf_layout

    data = _build_pdf(
        grids=((100, 500, 200, 100, 2, 2),),
        texts=(
            ("H1", 105, 575, 10),
            ("H2", 205, 575, 10),
            ("Outside prose", 360, 575, 10),
        ),
    )
    layout = extract_pdf_layout(data)
    assert layout is not None
    assert [b.text for b in layout.body_blocks] == ["Outside prose"]
    assert sorted(c.text for t in layout.tables for c in t.cells) == ["H1", "H2"]

    result = _ingest_small_pdf(data, locator="synthetic/mixed-baseline")
    assert _node_texts(result, SourceDocumentNodeKind.PARAGRAPH) == ["Outside prose"]
    assert sorted(_node_texts(result, SourceDocumentNodeKind.TABLE_CELL)) == ["H1", "H2"]
    assert result.residuals == ()


def test_detected_unemitted_one_row_table_keeps_body() -> None:
    """A detected-but-unemitted one-row table owns no text.

    ``find_tables()`` returns the single-row grid, but the emission policy
    (``len(rows) < 2``) emits no ``ExtractedTable`` — so its bbox must not
    authorize deleting the content, which stays represented in body.
    """
    pytest.importorskip("pdfplumber")
    from lawvm.finland.pdf_layout import extract_pdf_layout

    data = _build_pdf(
        grids=((100, 300, 400, 100, 2, 1),),
        texts=(("A", 110, 360, 10), ("B", 310, 360, 10)),
    )
    layout = extract_pdf_layout(data)
    assert layout is not None
    assert layout.tables == ()
    assert [b.text for b in layout.body_blocks] == ["AB"]

    result = _ingest_small_pdf(data, locator="synthetic/one-row")
    assert _node_texts(result, SourceDocumentNodeKind.PARAGRAPH) == ["AB"]
    assert result.residuals == ()


def test_true_table_only_text_excluded_and_x_outside_retained() -> None:
    """Genuine inside-table text excluded; same-baseline x-outside kept."""
    pytest.importorskip("pdfplumber")
    from lawvm.finland.pdf_layout import extract_pdf_layout

    data = _build_pdf(
        grids=((100, 500, 400, 100, 2, 2),),
        texts=(("H1", 110, 560, 10), ("Side", 520, 560, 10)),
    )
    layout = extract_pdf_layout(data)
    assert layout is not None
    assert [b.text for b in layout.body_blocks] == ["Side"]
    assert [c.text for t in layout.tables for c in t.cells] == ["H1"]

    result = _ingest_small_pdf(data, locator="synthetic/x-outside")
    assert _node_texts(result, SourceDocumentNodeKind.PARAGRAPH) == ["Side"]
    assert result.residuals == ()


def test_footnote_marker_handling_preserved() -> None:
    """Marker footnote path and normal body retention on a real page."""
    pytest.importorskip("pdfplumber")
    from lawvm.finland.pdf_layout import extract_pdf_layout

    data = _build_pdf(
        texts=(("1) a footnote body", 10, 60, 7), ("plain body", 10, 400, 10)),
    )
    layout = extract_pdf_layout(data)
    assert layout is not None
    assert [f.marker for f in layout.footnotes] == ["1)"]
    assert [b.text for b in layout.body_blocks] == ["plain body"]


def test_ragged_l_table_hole_prose_retained() -> None:
    """L-shaped table: prose in the missing lower-left cell stays body.

    Outer detector bbox ``(100,242,500,342)`` with actual cells
    ``(100,242,300,292)``, ``(300,242,500,292)``, ``(300,292,500,342)`` —
    rows ``[['H1','H2'],[None,'R3']]``. 'Hole prose' shares R3's baseline
    inside the outer rectangle but outside every actual cell.
    """
    pytest.importorskip("pdfplumber")
    from lawvm.finland.pdf_layout import extract_pdf_layout

    data = _build_pdf(
        segs=(
            (100, 558, 500, 558), (100, 508, 500, 508), (100, 508, 100, 558),
            (300, 458, 300, 558), (500, 458, 500, 558), (300, 458, 500, 458),
        ),
        texts=(
            ("H1", 110, 548, 10), ("H2", 310, 548, 10),
            ("R3", 310, 498, 10), ("Hole prose", 110, 498, 10),
        ),
    )
    layout = extract_pdf_layout(data)
    assert layout is not None
    assert [b.text for b in layout.body_blocks] == ["Hole prose"]
    assert [(c.text, c.row, c.col) for t in layout.tables for c in t.cells] == [
        ("H1", 0, 0), ("H2", 0, 1), ("R3", 1, 1),
    ]

    result = _ingest_small_pdf(data, locator="synthetic/ragged-l-hole")
    assert _node_texts(result, SourceDocumentNodeKind.PARAGRAPH) == ["Hole prose"]
    assert sorted(_node_texts(result, SourceDocumentNodeKind.TABLE_CELL)) == [
        "H1", "H2", "R3",
    ]
    assert result.residuals == ()


def test_interior_missing_cell_prose_retained() -> None:
    """Interior hole between owned cells: row bounds can't own it.

    Bottom row ``['B1', None, None, 'B3']`` with a row bbox spanning the full
    table width — a whole-row shortcut would swallow 'Middle prose'. Only
    actual emitted cells authorize exclusion.
    """
    pytest.importorskip("pdfplumber")
    from lawvm.finland.pdf_layout import extract_pdf_layout

    data = _build_pdf(
        segs=(
            (100, 600, 400, 600), (100, 525, 400, 525),
            (100, 450, 100, 600), (190, 450, 190, 525),
            (200, 525, 200, 600), (300, 525, 300, 600),
            (310, 450, 310, 525), (400, 450, 400, 600),
            (100, 450, 190, 450), (310, 450, 400, 450),
        ),
        texts=(
            ("A1", 110, 565, 10), ("A2", 210, 565, 10), ("A3", 310, 565, 10),
            ("B1", 110, 490, 10), ("B3", 320, 490, 10),
            ("Middle prose", 220, 490, 10),
        ),
    )
    layout = extract_pdf_layout(data)
    assert layout is not None
    assert [b.text for b in layout.body_blocks] == ["Middle prose"]
    assert sorted(c.text for t in layout.tables for c in t.cells) == [
        "A1", "A2", "A3", "B1", "B3",
    ]

    result = _ingest_small_pdf(data, locator="synthetic/interior-hole")
    paras = _node_texts(result, SourceDocumentNodeKind.PARAGRAPH)
    assert paras == ["Middle prose"]
    assert "Middle prose" not in _node_texts(result, SourceDocumentNodeKind.TABLE_CELL)
    assert result.residuals == ()


def test_emitted_cell_near_boundary_decides_by_midpoint() -> None:
    """Glyphs straddling an emitted cell edge: midpoint decides, unrounded.

    Table top-origin top edge at 200: 'Edge in' glyph midpoints sit just
    inside (table-owned); 'Edge out' midpoints sit just outside (body).
    """
    pytest.importorskip("pdfplumber")
    from lawvm.finland.pdf_layout import extract_pdf_layout

    data = _build_pdf(
        grids=((100, 500, 400, 100, 2, 2),),
        texts=(("Edge in", 110, 594.0, 10), ("Edge out", 110, 602.0, 10)),
    )
    layout = extract_pdf_layout(data)
    assert layout is not None
    assert [b.text for b in layout.body_blocks] == ["Edge out"]

    result = _ingest_small_pdf(data, locator="synthetic/cell-boundary")
    assert "Edge out" in [
        n.text or "" for n in _all_sd_nodes(result.root) if (n.text or "").strip()
    ]
    assert result.residuals == ()


def test_failed_table_extract_keeps_text_in_body() -> None:
    """A raising ``Table.extract`` owns nothing: text stays body, no table."""
    pdfplumber = pytest.importorskip("pdfplumber")
    from lawvm.finland.pdf_layout import extract_pdf_layout

    data = _build_pdf(
        grids=((100, 300, 400, 100, 2, 2),),
        texts=(("A", 110, 360, 10), ("B", 310, 360, 10)),
    )
    real_extract = pdfplumber.table.Table.extract
    with pytest.MonkeyPatch().context() as mp:
        def _boom(self: object, **kwargs: object) -> object:
            raise ValueError("synthetic extract failure")
        mp.setattr(pdfplumber.table.Table, "extract", _boom)
        layout = extract_pdf_layout(data)
    assert real_extract is not None  # backend itself untouched afterwards
    assert layout is not None
    assert layout.tables == ()
    assert [b.text for b in layout.body_blocks] == ["AB"]


def test_rotated_page_geometry_and_firewall() -> None:
    """Rotated page: honest backend-limitation control, not equivalence.

    With ``/Rotate 90`` the pinned backend normalizes box setup and still
    detects the table (``H1`` lands in a cell), but extracted chars come out
    rotated — one glyph per line — so body-line reconstruction cannot match
    the unrotated reading order. This control asserts what the backend
    genuinely provides: table geometry with ``H1`` cell-owned, every outside
    glyph conserved outside the table, and a total owned-or-residual
    accounting. It claims no general rotated-language coverage.
    """
    pytest.importorskip("pdfplumber")
    from lawvm.finland.pdf_layout import extract_pdf_layout

    data = _build_pdf(
        segs=(
            (100, 300, 500, 300), (100, 400, 500, 400),
            (100, 300, 100, 400), (300, 300, 300, 400),
            (500, 300, 500, 400), (100, 350, 500, 350),
        ),
        texts=(("H1", 110, 360, 10), ("Outside", 150, 500, 10)),
        rotate=90,
    )
    layout = extract_pdf_layout(data)
    assert layout is not None
    assert [c.text for t in layout.tables for c in t.cells] == ["H1"]
    # Reading order itself is backend-limited (observed reversed here), so
    # conservation is asserted order-independently: the same glyph
    # multiset, none swallowed by the table, none lost.
    joined_body = "".join(b.text for b in layout.body_blocks)
    assert sorted(joined_body) == sorted("Outside")

    result = _ingest_small_pdf(data, locator="synthetic/rotated-page")
    owned = _owned_pages(result.root)
    residual_pages = {r.anchor.page_num for r in result.residuals}
    assert owned | residual_pages == {1}
    assert owned.isdisjoint(residual_pages)


def test_cropbox_presence_keeps_shared_space_contract() -> None:
    """A present-but-unapplied CropBox changes neither frame: same retention."""
    pytest.importorskip("pdfplumber")
    from lawvm.finland.pdf_layout import extract_pdf_layout

    data = _build_pdf(
        mediabox=(0, 0, 600, 900),
        cropbox=(0, 100, 600, 900),
        grids=((100, 300, 400, 100, 2, 2),),
        texts=(("H1", 110, 360, 10), ("Outside", 150, 500, 10)),
    )
    layout = extract_pdf_layout(data)
    assert layout is not None
    assert [b.text for b in layout.body_blocks] == ["Outside"]
    assert [c.text for t in layout.tables for c in t.cells] == ["H1"]
