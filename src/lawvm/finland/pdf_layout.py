"""Layout-aware extraction for Finlex attachment PDFs.

Two-strategy pipeline:

1. **Deterministic (pdfplumber)**: extracts tables as cell-level structures
   (with rowspan/colspan), separates footnotes from body text by position +
   font-size, and returns a structured ``AttachmentLayout`` that the IR
   parser consumes directly.
2. **Vision LLM fallback**: for pages where pdfplumber fails to identify
   table structure (scanned PDFs, complex merged cells), sends page images
   to a vision model that returns structured table markup.
"""
from dataclasses import dataclass
from typing import Any

from lawvm.core.ir import IRNode
from lawvm.core.semantic_types import IRNodeKind

@dataclass(frozen=True, slots=True)
class TableCell:
    text: str
    row: int
    col: int
    rowspan: int = 1
    colspan: int = 1
    is_header: bool = False


@dataclass(frozen=True, slots=True)
class ExtractedTable:
    cells: tuple[TableCell, ...]
    page_num: int
    caption: str = ""


@dataclass(frozen=True, slots=True)
class Footnote:
    marker: str
    text: str
    page_num: int


@dataclass(frozen=True, slots=True)
class BodyBlock:
    text: str
    page_num: int
    y_position: float
    font_size: float = 0.0


@dataclass(frozen=True, slots=True)
class AttachmentLayout:
    body_blocks: tuple[BodyBlock, ...] = ()
    tables: tuple[ExtractedTable, ...] = ()
    footnotes: tuple[Footnote, ...] = ()
    page_count: int = 0
    extraction_method: str = "pdfplumber"


# Footnote-marker scanner — ``1) text body`` / ``12a) text body`` form.
# Original regex form ``^(\d+[a-z]?[)])\s*(.+)`` had adjacent-variable
# backtracking (``\d+`` next to ``[a-z]?`` — overlapping starts), which
# the regex safety lint rejects. A string-based scan is simpler, faster,
# and side-steps the lint entirely (parse-time pattern, not a hot-path
# classifier — §2.4 permits string predicates for single-shape patterns).


def _extract_footnote_marker(text: str) -> str:
    """Return the marker prefix (e.g. ``1)``, ``12a)``) if ``text`` is a
    footnote-body line, else ``""``.

    The marker shape: ``<digits><optional-lower-case-letter><close paren>``.
    No regex — a tiny forward-scan suffices and avoids the safety lint's
    adjacent-variable-backtracking rejection (parse-time, not hot path).
    """
    s = text.strip()
    if not s or not s[0].isdigit():
        return ""
    i = 0
    while i < len(s) and s[i].isdigit():
        i += 1
    if i == 0:
        return ""
    if i < len(s) and s[i].isalpha() and s[i].islower():
        i += 1
    if i < len(s) and s[i] in (")", "]"):
        return s[: i + 1]
    return ""


# --- Regime-B "mojibake" cipher decoder  ----------------------
#
# The 2020s säädöskokoelma budget / lisätalousarvio PDFs (e.g. 2025/358,
# 2026/154) embed subset TrueType fonts with *no ToUnicode CMap*. pdfplumber
# then reports each glyph as ``(cid:N)`` (the raw glyph id) rather than a
# unicode character. For these particular fonts the glyph ids sit at a
# constant offset below the WinAnsi/ASCII codepoints: adding a single
# per-font delta (0x1D for the fonts seen so far, but *solved*, never
# hardcoded) recovers the printable band (letters, digits, ``.`` ``,`` ``-``
# and space). A handful of non-ASCII glyphs (Finnish ä/ö/Ä/Ö, ``§``, en-dash)
# fall outside that band and use a small shared exception table — the glyph
# ordering is identical across every observed subset (all are the same
# TimesNewRoman base subset by the same producer), so the exceptions key on
# the *glyph id*, not on the (per-PDF-random) subset tag.
#
# The decode is strictly FONT-SCOPED: only ``(cid:N)`` runs whose font
# actually aligns to a known anchor under one constant delta are rewritten.
# Clean fonts (which carry a ToUnicode CMap and so extract as real unicode,
# never as ``(cid:N)``) are left completely untouched — this is what keeps a
# blind global shift from corrupting already-correct page numbers / titles /
# cover text, and what keeps Regime-A clean PDFs (1997–2016) unaffected.

# Anchor tokens that appear in ~every budget PDF. When a ciphered glyph run
# decodes under a single constant delta to one of these, we have both the
# signature (it *is* a ciphered font) and the delta (the offset that did it).
_MOJIBAKE_ANCHORS: tuple[str, ...] = (
    "Osasto",
    "euroa",
    "lisätalousarvio",
    "TULOARVIOT",
    "MÄÄRÄRAHAT",
)

# Glyph ids whose recovered character is not in the printable ASCII band and
# so is not reachable by ``chr(cid + delta)``. Verified byte-identical on
# 2025/358 and 2026/154 (subset tags FCPBG*/IDHFE* — same base subset). These
# are added to the anchor decoder's alphabet so anchors like ``MÄÄRÄRAHAT``
# and ``lisätalousarvio`` (which contain ä/Ä) can align.
_MOJIBAKE_GLYPH_EXCEPTIONS: dict[int, str] = {
    98: "Ä",   # U+00C4  (observed in MÄÄRÄRAHAT)
    103: "Ö",  # U+00D6
    108: "ä",  # U+00E4
    124: "ö",  # U+00F6
    134: "§",  # U+00A7
    178: "–",  # U+2013 en-dash
}

# The ASCII band a constant delta is allowed to touch: adding ``delta`` to a
# glyph id must land in printable ASCII (0x20..0x7E) for the run to count as
# aligned. Glyph ids outside this (once delta is applied) must resolve via the
# exception table or the run is not treated as ciphered.
_MOJIBAKE_ASCII_LO = 0x20
_MOJIBAKE_ASCII_HI = 0x7E


def _mojibake_cid(text: str) -> int | None:
    """Return the glyph id ``N`` if ``text`` is a bare ``(cid:N)`` token, else
    ``None``. pdfplumber emits exactly this form for a glyph with no usable
    ToUnicode mapping."""
    if not (text.startswith("(cid:") and text.endswith(")")):
        return None
    inner = text[5:-1]
    if not inner.isdigit():
        return None
    return int(inner)


def _mojibake_decode_glyph(cid: int, delta: int) -> str | None:
    """Recover the unicode character for glyph ``cid`` under ``delta``.

    Returns ``None`` if the glyph is neither in the shifted printable-ASCII
    band nor in the shared exception table — i.e. this font/delta does not
    explain the glyph, so the run must not be treated as ciphered.
    """
    if cid in _MOJIBAKE_GLYPH_EXCEPTIONS:
        return _MOJIBAKE_GLYPH_EXCEPTIONS[cid]
    shifted = cid + delta
    if _MOJIBAKE_ASCII_LO <= shifted <= _MOJIBAKE_ASCII_HI:
        return chr(shifted)
    return None


def _mojibake_candidate_deltas(cids: list[int]) -> set[int]:
    """Candidate deltas derived from anchor alignment.

    For each anchor, take its first printable-ASCII character ``a`` and, for
    every glyph id ``g`` in the stream, propose ``delta = ord(a) - g`` — the
    shift that would make ``g`` decode to ``a``. This is the "solve from anchor
    alignment" step: the true delta is guaranteed to be among these (it aligns
    the anchor's first letter), and the set is tiny relative to a full range
    scan. Never hardcodes the offset.
    """
    firsts = {
        anchor[0]
        for anchor in _MOJIBAKE_ANCHORS
        if _MOJIBAKE_ASCII_LO <= ord(anchor[0]) <= _MOJIBAKE_ASCII_HI
    }
    cid_set = set(cids)
    return {ord(a) - g for a in firsts for g in cid_set}


def _solve_mojibake_delta(cids: list[int]) -> int | None:
    """Solve the constant per-font delta from anchor alignment.

    ``cids`` is the concatenated glyph-id stream of a single font across the
    document. Try each anchor-aligned candidate delta; accept the one whose
    fully-decoded stream contains a known anchor. Return that delta, or
    ``None`` if the font is not ciphered (Symbol, or any non-shifted font).
    """
    if not cids:
        return None
    for delta in sorted(_mojibake_candidate_deltas(cids)):
        decoded_chars: list[str] = []
        ok = True
        for cid in cids:
            ch = _mojibake_decode_glyph(cid, delta)
            if ch is None:
                ok = False
                break
            decoded_chars.append(ch)
        if not ok:
            continue
        decoded = "".join(decoded_chars)
        if any(anchor in decoded for anchor in _MOJIBAKE_ANCHORS):
            return delta
    return None


def _solve_mojibake_deltas(pages: list) -> dict[str, int]:
    """Return ``{fontname: delta}`` for every ciphered font in the document.

    A font is ciphered iff its chars are ``(cid:N)`` form and its concatenated
    glyph stream decodes, under a single constant delta, to a known anchor.
    Fonts with a ToUnicode CMap never surface as ``(cid:N)`` and so are never
    considered — clean text is untouched by construction.
    """
    per_font: dict[str, list[int]] = {}
    for page in pages:
        try:
            chars = page.chars
        except Exception:  # lawvm-failloud: char access may fail on malformed pages
            continue
        for char in chars:
            cid = _mojibake_cid(char.get("text", ""))
            if cid is None:
                continue
            per_font.setdefault(char.get("fontname", ""), []).append(cid)
    deltas: dict[str, int] = {}
    for fontname, cids in per_font.items():
        delta = _solve_mojibake_delta(cids)
        if delta is not None:
            deltas[fontname] = delta
    return deltas


def _apply_mojibake_decode(chars: list, deltas: dict[str, int]) -> list:
    """Return a char list with ciphered ``(cid:N)`` glyphs rewritten to their
    recovered unicode ``text`` (font-scoped). Non-ciphered chars are returned
    unchanged (same dict object); ciphered chars get a shallow copy with a
    corrected ``text``.
    """
    if not deltas:
        return chars
    out: list = []
    for char in chars:
        fontname = char.get("fontname", "")
        delta = deltas.get(fontname)
        if delta is None:
            out.append(char)
            continue
        cid = _mojibake_cid(char.get("text", ""))
        if cid is None:
            out.append(char)
            continue
        recovered = _mojibake_decode_glyph(cid, delta)
        if recovered is None:
            # Ciphered font but unexplained glyph — leave the raw token rather
            # than fabricate a character.
            out.append(char)
            continue
        fixed = dict(char)
        fixed["text"] = recovered
        out.append(fixed)
    return out


# A glyph test against *emitted cell* geometry in the backend's canonical
# coordinates.
#
# pdfplumber 0.11 derives char ``x0/x1/top/bottom`` and cell bboxes from the
# same page objects, so both live in one top-origin page space by
# construction — origin/crop correct with no page-height reconstruction
# (``Page.process_object``: ``top = height - y1 + mediabox_top``). The
# predicate below is the same midpoint containment the backend's own
# ``Table.extract`` uses to assign chars to rows/cells (lower-inclusive,
# upper-exclusive), applied to the original unrounded floats: rounded line
# keys stay the grouping/anchor currency, but ownership never rounds.
def _glyph_in_emitted_table(
    char: dict, cell_regions: list[tuple[float, float, float, float]]
) -> bool:
    h_mid = (char["x0"] + char["x1"]) / 2
    v_mid = (char["top"] + char["bottom"]) / 2
    return any(
        bbox[0] <= h_mid < bbox[2] and bbox[1] <= v_mid < bbox[3]
        for bbox in cell_regions
    )


def extract_pdf_layout(pdf_bytes: bytes, *, max_pages: int = 5000) -> AttachmentLayout | None:
    """Extract structured layout from a Finlex attachment PDF."""
    import importlib
    import io

    try:
        # pdfplumber is an OPTIONAL runtime dependency (not declared in
        # pyproject). Import dynamically so the static type checker neither
        # resolves it (envs with pdfplumber installed) nor flags an unused
        # suppression — the env-independent form for an optional import under
        # ``unused-ignore-comment = "error"``.
        pdfplumber = importlib.import_module("pdfplumber")
    except ModuleNotFoundError:
        return None

    try:
        pdf = pdfplumber.open(io.BytesIO(pdf_bytes))
    except Exception:  # lawvm-failloud: optional PDF layout extraction degrades to text fallback
        return None

    body_blocks: list[BodyBlock] = []
    tables: list[ExtractedTable] = []
    footnotes: list[Footnote] = []
    page_count = len(pdf.pages)

    # Regime-B mojibake: solve the per-font decode delta once, over all pages
    # (an anchor may live on any page). Empty for clean PDFs — the apply step
    # is then a no-op, so Regime-A / clean fonts stay byte-identical.
    mojibake_deltas = _solve_mojibake_deltas(list(pdf.pages[:max_pages]))

    for page_idx, page in enumerate(pdf.pages[:max_pages]):
        # noqa: F841 — page_width used for column detection in follow-up
        page_height = page.height

        # --- Extract tables (one canonical detection/emission relation) ---
        # ``Page.extract_tables()`` is exactly ``[t.extract() for t in
        # find_tables()]`` under the same default settings, so iterate the
        # detected tables once. Exclusion binds ONLY to glyphs in actually
        # emitted non-None cells that retain material: ``Table.extract``
        # iterates ``self.rows`` in order appending one entry per
        # ``row.cells`` element, so ``rows_text[r][c]`` joins exactly to
        # ``tbl.rows[r].cells[c]`` (shape-guarded below). A detected-but-
        # skipped one-row/empty table, a ``None`` hole, an empty cell, or a
        # failed ``extract()`` owns no exclusion — unowned material stays in
        # body rather than authorizing its deletion.
        table_regions: list[tuple[float, float, float, float]] = []
        try:
            found_tables = page.find_tables()
        except Exception:  # lawvm-failloud: table detection may fail on malformed PDFs
            found_tables = []

        for tbl in found_tables:
            try:
                rows_text = tbl.extract()
            except Exception:  # lawvm-failloud: keep unextractable text in body
                continue
            if not rows_text or len(rows_text) < 2:
                continue
            row_geoms = tbl.rows
            shape_ok = len(row_geoms) == len(rows_text) and all(
                len(row_cells) == len(text_row)
                for row_cells, text_row in zip(
                    (row.cells for row in row_geoms), rows_text, strict=True
                )
            )
            cells: list[TableCell] = []
            regions: list[tuple[float, float, float, float]] = []
            for row_idx, text_row in enumerate(rows_text):
                geo_cells = row_geoms[row_idx].cells if shape_ok else ()
                for col_idx, cell_text in enumerate(text_row):
                    if cell_text is None:
                        continue
                    text = str(cell_text).strip()
                    if not text:
                        continue
                    is_header = row_idx == 0 and (text.isupper() or len(text) < 20)
                    cells.append(TableCell(
                        text=text, row=row_idx, col=col_idx, is_header=is_header,
                    ))
                    if shape_ok:
                        cell_bbox = geo_cells[col_idx]
                        if cell_bbox is not None:
                            regions.append(cell_bbox)
            if cells:
                table_regions.extend(regions)
                tables.append(ExtractedTable(cells=tuple(cells), page_num=page_idx + 1))

        # --- Separate footnotes from body text ---
        try:
            chars = page.chars
        except Exception:  # lawvm-failloud: character extraction failure leaves page unstructured
            chars = []

        if not chars:
            continue

        # Font-scoped mojibake decode: rewrite ``(cid:N)`` glyphs of ciphered
        # fonts to their recovered unicode before line assembly. No-op when
        # ``mojibake_deltas`` is empty (clean PDFs) or for clean-font chars.
        chars = _apply_mojibake_decode(chars, mojibake_deltas)

        lines: dict[float, list[dict]] = {}
        for char in chars:
            y = round(char["y0"], 0)
            lines.setdefault(y, []).append(char)

        sorted_y = sorted(lines.keys())
        font_sizes = [c["size"] for c in chars if c.get("size")]
        body_font_size = max(set(font_sizes), key=font_sizes.count) if font_sizes else 10.0
        footnote_threshold = body_font_size * 0.85
        footnote_zone_start = page_height * 0.75

        for y in sorted_y:
            line_chars = sorted(lines[y], key=lambda c: c["x0"])
            text = "".join(c["text"] for c in line_chars).strip()
            if not text:
                continue

            avg_size = sum(c.get("size", body_font_size) for c in line_chars) / max(len(line_chars), 1)
            is_footnote_zone = y > footnote_zone_start
            is_small_font = avg_size < footnote_threshold
            fn_marker = _extract_footnote_marker(text)

            if (is_footnote_zone and (is_small_font or fn_marker)) or fn_marker:
                if fn_marker:
                    footnotes.append(Footnote(
                        marker=fn_marker, text=text, page_num=page_idx + 1,
                    ))
            else:
                # Partition the line's own glyphs in canonical coordinates:
                # glyphs inside an *emitted cell* are owned by that cell; every
                # other glyph stays body — including prose in holes that no
                # emitted cell covers. A whole-line test would let one
                # inside-table word mask outside prose sharing its baseline.
                # Genuine table-only lines still vanish from body; mixed lines
                # keep their non-table portion.
                kept = (
                    line_chars
                    if not table_regions
                    else [c for c in line_chars if not _glyph_in_emitted_table(c, table_regions)]
                )
                kept_text = "".join(c["text"] for c in kept).strip()
                if not kept_text:
                    continue
                kept_size = sum(c.get("size", body_font_size) for c in kept) / max(len(kept), 1)
                body_blocks.append(BodyBlock(
                    text=kept_text, page_num=page_idx + 1,
                    y_position=y, font_size=kept_size,
                ))

    pdf.close()
    return AttachmentLayout(
        body_blocks=tuple(body_blocks),
        tables=tuple(tables),
        footnotes=tuple(footnotes),
        page_count=page_count,
    )


def layout_to_ir_node(layout: AttachmentLayout, *, source_ref: str = "") -> IRNode:
    """Build an IRNode tree from a structured ``AttachmentLayout``.

    Uses the same ``_Builder`` pattern as ``pdf_text_to_ir_node``.
    """
    from lawvm.finland.attachment_ir import (
        _Builder,
        _ITEM_ALPHA_RE,
        _LIITE_RE,
        _OSA_RE,
        _PARA_NUM_RE,
        _is_caps_heading,
    )

    root = _Builder(
        IRNodeKind.HCONTAINER,
        attrs={"source_ref": source_ref} if source_ref else {},
    )
    stack: list[_Builder] = [root]
    current_leaf: _Builder | None = None

    def close_paragraph() -> None:
        nonlocal current_leaf
        while stack and stack[-1].kind in (IRNodeKind.PARAGRAPH, IRNodeKind.ITEM):
            stack.pop()
        current_leaf = None

    @dataclass(frozen=True, slots=True)
    class _LayoutItem:
        kind: str
        page: int
        y: float
        data: Any

    items: list[_LayoutItem] = []
    for b in layout.body_blocks:
        items.append(_LayoutItem("body", b.page_num, b.y_position, b))
    for t in layout.tables:
        items.append(_LayoutItem("table", t.page_num, 0.0, t))
    for f in layout.footnotes:
        items.append(_LayoutItem("footnote", f.page_num, 99999.0, f))
    items.sort(key=lambda i: (i.page, i.y))

    for item in items:
        if item.kind == "body":
            text = item.data.text.strip()
            if not text:
                continue
            m = _OSA_RE.match(text)
            if m:
                close_paragraph()
                del stack[1:]
                appendix = _Builder(
                    IRNodeKind.APPENDIX,
                    label=f"osa_{m.group(1)}",
                    attrs={"osa_label": m.group(1), "source_text": text},
                )
                root.children.append(appendix)
                stack.append(appendix)
                continue
            m = _LIITE_RE.match(text)
            if m:
                close_paragraph()
                if not any(b.kind == IRNodeKind.APPENDIX for b in stack):
                    auto = _Builder(
                        IRNodeKind.APPENDIX,
                        label="osa_auto",
                        attrs={"auto_created": "no_osa_header_for_liite"},
                    )
                    root.children.append(auto)
                    del stack[1:]
                    stack.append(auto)
                else:
                    while stack[-1].kind in (
                        IRNodeKind.SCHEDULE, IRNodeKind.PARAGRAPH, IRNodeKind.ITEM,
                    ):
                        stack.pop()
                schedule = _Builder(
                    IRNodeKind.SCHEDULE,
                    label=f"liite_{m.group(1)}",
                    attrs={"liite_label": m.group(1), "source_text": text},
                )
                stack[-1].children.append(schedule)
                stack.append(schedule)
                continue
            m = _PARA_NUM_RE.match(text)
            if m:
                close_paragraph()
                para = _Builder(
                    IRNodeKind.PARAGRAPH, label=m.group(1),
                    attrs={"source_text": text},
                )
                stack[-1].children.append(para)
                stack.append(para)
                current_leaf = para
                rest = text[m.end():].strip()
                if rest:
                    current_leaf.append_text(rest)
                continue
            m = _ITEM_ALPHA_RE.match(text)
            if m:
                item_b = _Builder(
                    IRNodeKind.ITEM, label=m.group(1),
                    attrs={"source_text": text},
                )
                parent = next(
                    (b for b in reversed(stack)
                     if b.kind == IRNodeKind.PARAGRAPH),
                    stack[-1],
                )
                parent.children.append(item_b)
                stack.append(item_b)
                current_leaf = item_b
                rest = text[m.end():].strip()
                if rest:
                    current_leaf.append_text(rest)
                continue
            if _is_caps_heading(text):
                close_paragraph()
                heading = _Builder(IRNodeKind.HEADING)
                heading.append_text(text)
                stack[-1].children.append(heading)
                current_leaf = heading
                continue
            if current_leaf is not None:
                current_leaf.append_text(text)
            else:
                p = _Builder(IRNodeKind.P)
                p.append_text(text)
                stack[-1].children.append(p)
                current_leaf = p

        elif item.kind == "table":
            tbl: ExtractedTable = item.data
            rows: dict[int, list[TableCell]] = {}
            for cell in tbl.cells:
                rows.setdefault(cell.row, []).append(cell)
            row_builders: list[_Builder] = []
            for row_idx in sorted(rows.keys()):
                cells = sorted(rows[row_idx], key=lambda c: c.col)
                cell_builders = [
                    _Builder(
                        IRNodeKind.HEADER_CELL if c.is_header else IRNodeKind.CELL,
                        text_parts=[c.text],
                        attrs={"rowspan": c.rowspan, "colspan": c.colspan}
                        if c.rowspan > 1 or c.colspan > 1
                        else {},
                    )
                    for c in cells
                ]
                rb = _Builder(IRNodeKind.ROW, children=cell_builders)
                row_builders.append(rb)
            if row_builders:
                tbl_builder = _Builder(
                    IRNodeKind.TABLE,
                    attrs={"page": str(tbl.page_num)} if tbl.page_num else {},
                    children=row_builders,
                )
                stack[-1].children.append(tbl_builder)

        elif item.kind == "footnote":
            fn: Footnote = item.data
            fn_builder = _Builder(
                IRNodeKind.SCHEDULE_ENTRY,
                label=fn.marker,
                text_parts=[fn.text],
                attrs={"page": str(fn.page_num)},
            )
            target = next(
                (b for b in reversed(stack)
                 if b.kind == IRNodeKind.SCHEDULE),
                root,
            )
            target.children.append(fn_builder)

    return root.to_ir_node()
