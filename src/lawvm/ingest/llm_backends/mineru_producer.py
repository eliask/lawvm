"""MinerU2.5-Pro structural table producer — a FIREWALLED, VERIFIED candidate witness.

MinerU (``opendatalab/MinerU2.5-Pro``, Apache-2.0) is a doc-parsing VLM with a
DEDICATED layout-detection stage + specialized table/formula recognition heads.
On the phase-A(3) residual — dense / nested / spanning statute appendix tables
(the ``appendix_only`` / ``xml_frame_only`` stratum where the geometric and
Docling lanes collapse) — it emits a near-exact HTML cell grid with correct
``rowspan`` / ``colspan`` topology and reading order. On ``kalavesi`` our
``struct_span`` lane returned 0 cells; MinerU rendered the same page at 215/216
cells with the nested header topology intact.

It is a CANDIDATE, never an oracle. MinerU makes rare single-glyph errors
(``INGARSKILAÅN`` → ``INGARSKILAÄN`` (Å→Ä), ``TARKEMMAT`` → ``TARKÉMMAT``), so a
MinerU cell graduates only when an INDEPENDENT witness corroborates it — see the
VERIFY GATE below. Trust it MOST for topology / structure, LEAST for rare glyphs.

CORRELATED-FAILURE CAVEAT (assessment §3b). MinerU2.5-Pro is Qwen2-VL-lineage and
our :8080 vision witness is Qwen3.6-35B — both Qwen VLMs, so at the vision-encoder
/ glyph-OCR level their priors are CORRELATED (they tend to share diacritic
mistakes). The independent leg for GLYPH adjudication is therefore the BORN-DIGITAL
TEXT LAYER (and any non-Qwen deterministic producer), NOT the Qwen vision witness.
The verify gate here uses exactly that text-layer leg.

──────────────────────────────────────────────────────────────────────────────
THE FIREWALL (the key engineering constraint)
──────────────────────────────────────────────────────────────────────────────
``mineru`` (PyPI 3.4.4) requires CPython ``<3.14``; this repo's venv is 3.14. So
MinerU is NEVER a repo dependency (it is deliberately absent from ``pyproject``).
It runs as an EXTERNAL PRODUCER in a SEPARATE ``uv venv --python 3.12`` (weights +
env live OUTSIDE the repo, gitignored) and is invoked as a SUBPROCESS. One-time
setup (documented, NOT committed)::

    uv venv --python 3.12 ~/.cache/lawvm/mineru_env
    VIRTUAL_ENV=~/.cache/lawvm/mineru_env uv pip install \
        "torch>=2.6" torchvision --index-url https://download.pytorch.org/whl/cpu
    VIRTUAL_ENV=~/.cache/lawvm/mineru_env uv pip install "mineru[vlm]"

Point the producer at that venv via ``LAWVM_MINERU_VENV`` (or the default
``~/.cache/lawvm/mineru_env``). The GPU is usually occupied by the :8080 server, so
the producer defaults to CPU (``MINERU_DEVICE_MODE=cpu``, ~3 min/page — fine for an
offline proof batch). A GPU-WHEN-FREE path (:func:`select_mineru_device`, opted in via
``device_policy="auto_gpu"``) probes ``nvidia-smi`` on a LIVE run and uses ``cuda`` ONLY
when the freest card clears the MinerU headroom threshold (:data:`MINERU_GPU_HEADROOM_MB_DEFAULT`)
— so it never contends with the :8080 server; otherwise it falls back to CPU. The chosen
device is a content-address pin, so a GPU vs CPU run RE-KEYS the store (re-verify, never
re-trust); the default (CPU) policy and the whole offline / warm-replay path stay
byte-identical. The subprocess is run from a CLEAN cwd (a stray ``profile.py`` shadows
stdlib ``profile`` and yields a misleading "install transformers" error).

PER-CELL BBOX RECOVERY. MinerU emits a cell grid with NO per-cell geometry, which alone
kept it in a parallel lane (the shared ``verify_table_exact`` / vision region tie-break /
derived-IR sink all key on a cell's OWN bbox). :func:`recover_mineru_table_bboxes` re-derives
each cell's bbox from the born-digital text layer (via the general
:func:`~lawvm.tools.fi_appendix_structure.recover_cell_bboxes_from_runs` primitive):
a cell uniquely located in the page word-tokens gets the union box of its matched runs; an
empty / absent / ambiguous cell is TYPE-DEFERRED (bbox stays None). This lets the recovered
tables thread into the shared geometry-anchored path instead of a parallel one — no faked
geometry (the no-slop bar).

──────────────────────────────────────────────────────────────────────────────
DETERMINISM FIREWALL (AGENTS.md §1.3) + content-addressed store
──────────────────────────────────────────────────────────────────────────────
MinerU decoding is greedy (``top_k=1``) — empirically byte-identical on re-run —
but bf16 numerics can differ ACROSS device / dtype / transformers version. So the
raw MinerU output is persisted CONTENT-ADDRESSED by
``(artifact_digest, page, model_id, device, dtype, transformers_version)``
(:class:`MineruTableStore`, the same immutable-source / mutable-derived pattern as
:class:`~lawvm.ingest.recovered_text_store.RecoveredTextStore` and the derived-IR
store). A WARM store replays a page deterministically (no subprocess). A COLD /
offline lookup returns ``None`` — the caller makes NO subprocess call, so the
deterministic offline sweep stays byte-identical. Re-verify (do NOT re-trust)
across a device / version change — the pins are part of the content address.

──────────────────────────────────────────────────────────────────────────────
THE VERIFY GATE (the discipline — this is the point)
──────────────────────────────────────────────────────────────────────────────
A MinerU cell grid is a CANDIDATE. :func:`verify_mineru_table_textlayer` corroborates each
cell against the BORN-DIGITAL text layer (free, deterministic, NON-Qwen → independent of
MinerU's glyph priors), POSITION-AWARE: a ``cell_exact`` claim must verify the cell's text at
its OWN location, not "the text appears SOMEWHERE". A cell WITH a per-cell bbox re-derived from
the layer (:func:`recover_mineru_table_bboxes`) is checked against ONLY the runs WITHIN that
bbox — :func:`text_equivalence`-equal → ``cell_position_verified`` (the ONLY headline-eligible
state), else ``cell_position_mismatch`` (a column-swap / wrong-row value convicted at its own
location). A cell WITHOUT a recovered bbox keeps the position-FREE anywhere check but only as
the DEFERRED ``cell_text_present_in_region`` (a substrate note, NOT a fidelity claim → never
the headline); absent from the region → ``cell_text_absent``. ONE-TO-ONE ownership: each source
occurrence is claimed by at most one cell — a reused occurrence → ``cell_ownership_conflict``.
An empty cell is ``cell_empty`` (NOT vacuously exact); a scanned page defers every cell
``cell_no_witness``. Topology stays a SEPARATE dimension (GriTS: topology / location / content),
never claimed from position. The verdict projects to the appendix lane's own
``TableVerification`` / ``TableCellDivergence`` / ``table_escalation_route`` for routing — the
``Å→Ä`` error surfaces as a typed divergence, NEVER silently graduated.

Discipline (AGENTS.md §1.9/§1.10): typed frozen carriers; tuple children never
list; the HTML parse type-DEFERS a span shape it cannot represent
(:class:`UnrepresentableSpan`) rather than faking a grid; the heavy subprocess is
the sole impure seam and is NEVER exercised in CI (tests inject a stub). Default
posture is OFF: with no store and no live flag this module makes no subprocess
call and produces nothing, so the appendix lane is byte-identical to today.
"""
import json
import os
from dataclasses import dataclass, replace
from html.parser import HTMLParser
from typing import TYPE_CHECKING, cast
from collections.abc import Sequence

from lawvm.ingest.farchive_paths import resolve_farchive_path
from lawvm.core.op_equivalence import DEFAULT_FOLD_PROFILE, FoldProfile, text_equivalence
from lawvm.ingest.llm_backends.prompt_fingerprint import prompt_fingerprint

if TYPE_CHECKING:  # types-only; imported lazily at runtime (offline-importable)
    from lawvm.core.source_document.disposition import Disposition
    from lawvm.ingest.appendix_table_ir import TableCellDivergence, TextRun

#: Default external mineru venv location (OUTSIDE the repo, gitignored). Overridable
#: via ``LAWVM_MINERU_VENV``. The weights (~2.2 GB) + env (~1.3 GB) never enter the repo.
MINERU_VENV_DEFAULT = os.path.expanduser("~/.cache/lawvm/mineru_env")

#: Default content-addressed MinerU output store (a farchive, sibling to the other
#: derived / recovered-text stores). Gitignored; a cold store yields no subprocess call.
MINERU_TABLE_STORE_DEFAULT = str(
    resolve_farchive_path(
        "fi_mineru_tables.farchive",
        explicit_env="LAWVM_FI_MINERU_TABLES_FARCHIVE_DB",
    )[0]
)

#: The model the assessment exercised. A model bump re-keys the store (part of the pin
#: fingerprint), so a stale read is never served under a superseded model contract.
MINERU_MODEL_ID_DEFAULT = "MinerU2.5-Pro-2605-1.2B"

#: Free-VRAM (MB) a GPU must have before the LIVE ``auto_gpu`` producer will use it — enough
#: MinerU2.5 VLM headroom that a GPU run never contends with the :8080 vision server (which
#: holds the card most of the time). Below this the producer falls back to CPU. Overridable via
#: ``LAWVM_MINERU_GPU_HEADROOM_MB``.
MINERU_GPU_HEADROOM_MB_DEFAULT = 8000

# --------------------------------------------------------------------------- #
# Determinism pins → content-address fingerprint                              #
# --------------------------------------------------------------------------- #


@dataclass(frozen=True, slots=True)
class MineruPins:
    """The numerics-affecting pins folded into the content address (AGENTS.md §1.3).

    bf16 output can differ across these, so a change to ANY of them must re-key the
    store (re-verify, never re-trust). ``transformers_version`` is included because
    the inference stack version perturbs decoding.
    """

    model_id: str = MINERU_MODEL_ID_DEFAULT
    device: str = "cpu"
    dtype: str = "bf16"
    transformers_version: str = ""

    def fingerprint(self) -> str:
        """Short deterministic fingerprint over the pins (reuses the canonical composer)."""
        return prompt_fingerprint(
            self.model_id, self.device, self.dtype, self.transformers_version
        )


# --------------------------------------------------------------------------- #
# Typed carriers (frozen; tuple children)                                     #
# --------------------------------------------------------------------------- #


class UnrepresentableSpan(ValueError):
    """A MinerU table HTML whose span shape cannot be lowered into a rectangular grid.

    A typed DEFER (AGENTS.md §1.10), never a faked grid: an overlapping / negative /
    non-integer span, or a cell landing on an already-occupied position, raises this so
    the caller records a type-deferred table rather than silently inventing cell content.
    """


@dataclass(frozen=True, slots=True)
class MineruCell:
    """One logical MinerU grid cell at its resolved TOP-LEFT ``(row, col)`` origin.

    ``rowspan`` / ``colspan`` (>=1) record the cell's footprint FAITHFULLY — a spanning
    header is placed ONCE at its origin and is NOT duplicated across the covered cells
    (that would fake content). ``is_header`` is the ``<th>`` / MinerU header flag.
    """

    row: int
    col: int
    rowspan: int
    colspan: int
    text: str
    is_header: bool = False


@dataclass(frozen=True, slots=True)
class MineruTable:
    """A MinerU table: the resolved logical cell grid + provenance.

    ``cells`` are logical cells at their top-left origins (spans recorded, not expanded).
    ``n_rows`` is the ``<tr>`` count; ``n_cols`` is the widest column reached
    (``max(col + colspan)``). ``bbox`` is MinerU's own table bbox in ITS coordinate
    system (kept verbatim for provenance; NOT used as a PDF-point cell witness — the
    verify gate reads the text layer, and per-cell bboxes are not emitted by MinerU).
    """

    locator: str
    page_num: int
    table_index: int
    n_rows: int
    n_cols: int
    caption: str
    cells: tuple[MineruCell, ...]
    bbox: tuple[float, float, float, float] | None = None


# --------------------------------------------------------------------------- #
# PURE: MinerU table HTML → logical cell grid (rowspan/colspan occupancy)      #
# --------------------------------------------------------------------------- #


class _TableGridParser(HTMLParser):
    """Walk a MinerU ``<table>`` body into logical ``(row, col, rowspan, colspan, text)``.

    Standard HTML grid-occupancy: a running ``occupied`` set carries cells claimed by an
    earlier row's ``rowspan``; each new ``<td>`` / ``<th>`` is placed at the first free
    column in its row, then its whole footprint is marked occupied. This is the ONLY way
    a nested header (``<td rowspan=3>Lääni ja kunta</td> … <td colspan=3>tukkipuu</td>``)
    lowers with faithful positions. A malformed span raises :class:`UnrepresentableSpan`.
    """

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self._row: int = -1  # incremented to 0 on the first <tr>
        self._col_cursor: int = 0
        self._occupied: set[tuple[int, int]] = set()
        self._in_cell: bool = False
        self._cur_text: list[str] = []
        self._cur_span: tuple[int, int] = (1, 1)
        self._cur_is_header: bool = False
        self._cur_origin: tuple[int, int] = (0, 0)
        self.cells: list[MineruCell] = []
        self.max_col: int = 0

    @staticmethod
    def _span(attrs: Sequence[tuple[str, str | None]], name: str) -> int:
        for key, val in attrs:
            if key == name:
                try:
                    n = int((val or "1").strip())
                except (TypeError, ValueError):
                    raise UnrepresentableSpan(f"non-integer {name}={val!r}")
                if n < 1:
                    raise UnrepresentableSpan(f"{name}={n} < 1")
                return n
        return 1

    def handle_starttag(
        self, tag: str, attrs: list[tuple[str, str | None]]
    ) -> None:
        if tag == "tr":
            self._row += 1
            self._col_cursor = 0
        elif tag in ("td", "th"):
            if self._row < 0:  # a cell before any <tr>
                self._row = 0
            # advance to the first column this row not already claimed by a rowspan above
            while (self._row, self._col_cursor) in self._occupied:
                self._col_cursor += 1
            self._in_cell = True
            self._cur_text = []
            self._cur_is_header = tag == "th"
            self._cur_span = (
                self._span(attrs, "rowspan"),
                self._span(attrs, "colspan"),
            )
            self._cur_origin = (self._row, self._col_cursor)

    def handle_data(self, data: str) -> None:
        if self._in_cell:
            self._cur_text.append(data)

    def handle_endtag(self, tag: str) -> None:
        if tag in ("td", "th") and self._in_cell:
            row, col = self._cur_origin
            rowspan, colspan = self._cur_span
            for dr in range(rowspan):
                for dc in range(colspan):
                    pos = (row + dr, col + dc)
                    if pos in self._occupied:
                        raise UnrepresentableSpan(
                            f"span overlap at {pos} (r={row},c={col},"
                            f"rs={rowspan},cs={colspan})"
                        )
                    self._occupied.add(pos)
            text = "".join(self._cur_text).strip()
            self.cells.append(
                MineruCell(
                    row=row,
                    col=col,
                    rowspan=rowspan,
                    colspan=colspan,
                    text=text,
                    is_header=self._cur_is_header,
                )
            )
            self.max_col = max(self.max_col, col + colspan)
            self._col_cursor = col + colspan
            self._in_cell = False


def parse_mineru_table_html(html: str) -> tuple[tuple[MineruCell, ...], int, int]:
    """Parse a MinerU ``<table>`` body into ``(cells, n_rows, n_cols)`` (PURE).

    ``cells`` are logical cells at their resolved top-left ``(row, col)`` with faithful
    ``rowspan`` / ``colspan`` (never expanded/duplicated). ``n_rows`` is the ``<tr>``
    count; ``n_cols`` is the widest column reached. A span shape that cannot lower to a
    rectangular grid raises :class:`UnrepresentableSpan` (a typed defer, never a fake).
    """
    parser = _TableGridParser()
    parser.feed(html)
    parser.close()
    n_rows = parser._row + 1 if parser.cells else 0
    return tuple(parser.cells), n_rows, parser.max_col


def _as_bbox(
    raw: object,
) -> tuple[float, float, float, float] | None:
    """Coerce a MinerU ``[x0,y0,x1,y1]`` bbox to a float 4-tuple (None if malformed)."""
    if not isinstance(raw, (list, tuple)) or len(raw) != 4:
        return None
    vals = [cast("str | float | int", x) for x in cast("Sequence[object]", raw)]
    try:
        return (float(vals[0]), float(vals[1]), float(vals[2]), float(vals[3]))
    except (TypeError, ValueError):
        return None


@dataclass(frozen=True, slots=True)
class DeferredMineruTable:
    """A MinerU table block whose HTML could not be lowered — recorded, never faked."""

    locator: str
    page_num: int
    table_index: int
    reason: str


def mineru_tables_from_content_list(
    content_list: Sequence[object],
    *,
    locator: str,
    page_offset: int = 1,
) -> tuple[tuple[MineruTable, ...], tuple[DeferredMineruTable, ...]]:
    """Lower a MinerU ``*_content_list.json`` into ``(tables, deferred)`` (PURE).

    Every ``type == "table"`` block's ``table_body`` HTML is parsed into a
    :class:`MineruTable`; a block whose span shape cannot be represented becomes a typed
    :class:`DeferredMineruTable` (never dropped, never faked). ``page_num`` = the block's
    0-indexed ``page_idx`` + ``page_offset`` (MinerU is 0-indexed; the appendix IR is
    1-indexed). ``table_index`` is assigned in document order over the TABLE blocks.
    """
    tables: list[MineruTable] = []
    deferred: list[DeferredMineruTable] = []
    t_idx = 0
    for raw_block in content_list:
        if not isinstance(raw_block, dict):
            continue
        block = cast("dict[str, object]", raw_block)
        if block.get("type") != "table":
            continue
        page_num = int(cast("int", block.get("page_idx", 0))) + page_offset
        body = str(block.get("table_body", "") or "")
        caption_raw = block.get("table_caption", [])
        caption = (
            " ".join(str(c) for c in caption_raw)
            if isinstance(caption_raw, (list, tuple))
            else str(caption_raw or "")
        ).strip()
        try:
            cells, n_rows, n_cols = parse_mineru_table_html(body)
        except UnrepresentableSpan as exc:
            deferred.append(
                DeferredMineruTable(
                    locator=locator,
                    page_num=page_num,
                    table_index=t_idx,
                    reason=f"unrepresentable_span: {exc}",
                )
            )
            t_idx += 1
            continue
        tables.append(
            MineruTable(
                locator=locator,
                page_num=page_num,
                table_index=t_idx,
                n_rows=n_rows,
                n_cols=n_cols,
                caption=caption,
                cells=cells,
                bbox=_as_bbox(block.get("bbox")),
            )
        )
        t_idx += 1
    return tuple(tables), tuple(deferred)


# --------------------------------------------------------------------------- #
# PURE: MinerU table → appendix-lane StructuredTable IR                       #
# --------------------------------------------------------------------------- #


def lower_mineru_table(
    table: MineruTable,
    bbox_by_origin: dict[tuple[int, int], tuple[float, float, float, float]] | None = None,
):  # noqa: ANN201 (return type is the lane's IR)
    """Lower a :class:`MineruTable` into the appendix lane's ``StructuredTable`` IR (PURE).

    Each logical cell is placed ONCE at its top-left ``(row, col)`` (spans recorded on the
    :class:`MineruTable`, never expanded into duplicate cells). ``bbox_by_origin`` maps a
    cell's ``(row, col)`` to a bbox RE-DERIVED from the born-digital text layer by
    :func:`recover_mineru_table_bboxes`; a cell absent from it (empty / unlocatable /
    ambiguous) keeps ``bbox=None`` — TYPE-DEFERRED, never a faked geometry. With the default
    ``None`` map EVERY cell's bbox is ``None`` (byte-identical to the pre-recovery lowering).
    Imported here (not at module top) so this module does not hard-couple to the tools layer
    at import time."""
    from lawvm.ingest.appendix_table_ir import StructuredCell, StructuredTable

    origins = bbox_by_origin or {}
    cells = tuple(
        StructuredCell(
            row=c.row,
            col=c.col,
            text=c.text,
            is_header=c.is_header,
            bbox=origins.get((c.row, c.col)),
        )
        for c in table.cells
    )
    return StructuredTable(
        locator=table.locator,
        page_num=table.page_num,
        table_index=table.table_index,
        n_rows=table.n_rows,
        n_cols=table.n_cols,
        caption=table.caption,
        cells=cells,
    )


# --------------------------------------------------------------------------- #
# PER-CELL BBOX RECOVERY: geometry-anchor a MinerU grid from the text layer     #
# --------------------------------------------------------------------------- #


@dataclass(frozen=True, slots=True)
class BboxRecovery:
    """Per-table census of the per-cell bbox recovery: recovered vs type-deferred (no fakes).

    ``recovered`` is the ``((row, col), bbox)`` pairs whose cell text was UNIQUELY located in
    the page text layer (sorted, deterministic). ``n_deferred_empty`` counts empty spacer cells
    (nothing to locate); ``n_deferred_unlocatable`` counts non-empty cells that were absent or
    ambiguous — both keep ``bbox=None`` (TYPE-DEFERRED, never a faked geometry)."""

    n_cells: int
    n_recovered: int
    n_deferred_empty: int
    n_deferred_unlocatable: int
    recovered: tuple[tuple[tuple[int, int], tuple[float, float, float, float]], ...]

    def as_map(self) -> dict[tuple[int, int], tuple[float, float, float, float]]:
        """The ``(row, col) -> bbox`` map (for :func:`lower_mineru_table`)."""
        return {origin: bbox for origin, bbox in self.recovered}


def recover_mineru_table_bboxes(
    table: MineruTable, runs: "Sequence[TextRun]", *, fold_profile: FoldProfile = DEFAULT_FOLD_PROFILE
) -> BboxRecovery:
    """Re-derive each MinerU cell's bbox from the page text-layer runs (PURE census).

    Delegates the unique-window text location to the general
    :func:`~lawvm.tools.fi_appendix_structure.recover_cell_bboxes_from_runs` primitive (imported
    lazily so this module stays offline-importable) and tallies the recovered vs type-deferred
    (empty / unlocatable) cells. Never fakes a bbox: a cell keeps ``bbox=None`` unless its text
    was uniquely located in ``runs``. With empty ``runs`` (the offline default) NOTHING recovers
    — every cell type-defers, byte-identical to the pre-recovery lowering."""
    from lawvm.ingest.appendix_table_ir import recover_cell_bboxes_from_runs

    triples = [(c.row, c.col, c.text) for c in table.cells]
    bbox_by_origin = recover_cell_bboxes_from_runs(triples, runs, fold_profile=fold_profile)
    n_recovered = len(bbox_by_origin)
    n_empty = sum(1 for c in table.cells if not c.text.strip())
    n_cells = len(table.cells)
    return BboxRecovery(
        n_cells=n_cells,
        n_recovered=n_recovered,
        n_deferred_empty=n_empty,
        n_deferred_unlocatable=n_cells - n_recovered - n_empty,
        recovered=tuple(sorted(bbox_by_origin.items())),
    )


# --------------------------------------------------------------------------- #
# THE VERIFY GATE: POSITION-AWARE per-cell corroboration (two states + owner)   #
# --------------------------------------------------------------------------- #
#
# A ``cell_exact`` claim must be POSITION-AWARE, not "the text appears SOMEWHERE in the
# region". The old gate graduated a cell as exact when ANY contiguous token window of the
# page region equalled the cell text anywhere — so a column-swapped cell, a wrong-row value,
# and a REUSED source occurrence all passed, and a whole structurally-wrong table read as
# all-exact. This gate uses the per-cell bbox RECOVERED from the text layer
# (:func:`recover_mineru_table_bboxes`) as a POSITION CONSTRAINT and enforces ONE-TO-ONE
# ownership of each source occurrence, so location is verified — not just presence.
#
# Two witnessable states (GriTS keeps topology / location / content SEPARATE — a
# ``cell_position_verified`` grid can still be ``topology_unresolved``; this gate NEVER
# claims topology from position):
#
#   * ``cell_position_verified`` — the cell HAS a recovered bbox and its text is
#     :func:`text_equivalence`-equal to the text-layer runs whose geometry falls WITHIN that
#     bbox (position-constrained). This is the ONLY state that may feed a table-exact /
#     table-corroborated headline.
#   * ``cell_text_present_in_region`` — the cell has NO recovered bbox (empty / absent /
#     ambiguous under the recovery), so only the position-FREE anywhere-in-region check is
#     available. It is a substrate-adequacy NOTE, not a fidelity claim: TYPE-DEFERRED, and it
#     does NOT feed the table-exact headline.
#
# One-to-one ownership: a source occurrence (a text-layer run in the bbox lane, a region
# token in the region lane) may be claimed by AT MOST ONE cell; a second cell claiming an
# occurrence already owned yields ``cell_ownership_conflict`` — this is what convicts a reused
# source occurrence (the old gate silently double-counted it). A logical spanning cell claims
# its own footprint ONCE, so it is not a self-conflict. An empty cell is ``cell_empty`` (NOT
# vacuously exact — it witnesses nothing). A scanned page with no text layer defers every cell
# ``cell_no_witness`` (the text-layer leg — the only independent leg here — is absent).

#: The cell HAS a recovered bbox and its text matches the runs WITHIN that bbox (position-
#: constrained). The ONLY state that may feed the table-exact / table-corroborated headline.
CELL_POSITION_VERIFIED = "cell_position_verified"
#: The cell has NO recovered bbox → only the position-FREE anywhere-in-region check applies.
#: A substrate-adequacy note (TYPE-DEFERRED); it does NOT feed the table-exact headline.
CELL_TEXT_PRESENT_IN_REGION = "cell_text_present_in_region"
#: A second cell claimed a source occurrence already owned by another cell (reuse convicted).
CELL_OWNERSHIP_CONFLICT = "cell_ownership_conflict"
#: An empty spacer cell — witnesses nothing (NOT vacuously exact).
CELL_EMPTY = "cell_empty"
#: The cell HAS a recovered bbox but the runs WITHIN it do not reproduce the cell text — the
#: position constraint bit (a column-swap / wrong-row value read against its own location).
CELL_POSITION_MISMATCH = "cell_position_mismatch"
#: The cell has no bbox AND its text is absent from the whole region (not present anywhere).
CELL_TEXT_ABSENT = "cell_text_absent"
#: A scanned page with no born-digital text layer — nothing to corroborate against (deferred).
CELL_NO_WITNESS = "cell_no_witness"

#: The states that block a table-exact headline (typed as ``TableCellDivergence`` for routing).
_HARD_DIVERGENCE_STATES = frozenset(
    {CELL_OWNERSHIP_CONFLICT, CELL_POSITION_MISMATCH, CELL_TEXT_ABSENT}
)
#: The states that neither graduate nor convict — TYPE-DEFERRED (counted ``no_witness``).
_DEFERRED_STATES = frozenset(
    {CELL_TEXT_PRESENT_IN_REGION, CELL_EMPTY, CELL_NO_WITNESS}
)

#: The CLOSED set of per-cell verify states — :func:`cell_disposition` is TOTAL over exactly
#: these; anything else FAILS LOUD (never a silent default). Keep in lock-step with the
#: ``CELL_*`` constants above.
MINERU_CELL_STATES: tuple[str, ...] = (
    CELL_POSITION_VERIFIED,
    CELL_TEXT_PRESENT_IN_REGION,
    CELL_OWNERSHIP_CONFLICT,
    CELL_EMPTY,
    CELL_POSITION_MISMATCH,
    CELL_TEXT_ABSENT,
    CELL_NO_WITNESS,
)

#: The named calibration stratum a MinerU×pdfium position-content cell corroboration must be
#: measured over before ANY cell may graduate from ``Unresolved(CALIBRATION_INSUFFICIENT)`` to
#: ``Corroborated`` (the cold-start rule — no uncalibrated positive).
FI_MINERU_CELL_STRATUM = "fi_born_digital_appendix_cells_v1"
#: The independence pattern a future calibration must bound: the MinerU cell text vs the pdfium
#: text-layer runs WITHIN the cell's own recovered bbox (two same-document producers agreeing,
#: position-constrained). It is NOT yet ``Corroborated`` — no empirical risk bound exists for it.
_MINERU_CELL_EVIDENCE_PATTERN = "mineru×pdfium_position_content"


def cell_disposition(state: str) -> "Disposition":
    """Project one POSITION-AWARE cell verify ``state`` → its typed :class:`Disposition` (pure, total).

    An ADDITIVE, honest, read-only projection over the EXISTING cell states (the T1.2 payload
    pattern applied to the MinerU appendix-table CELL family). It mints ZERO positives: EVERY
    state maps to a typed :class:`Unresolved` — no cell becomes ``Corroborated`` / ``ReferenceExact``
    without an owner-ratified independence + calibration + risk bound (out of scope). Closed
    mapping over :data:`MINERU_CELL_STATES`:

      * ``cell_position_verified``      → ``Unresolved(calibration_insufficient)`` — the MinerU cell
                                          text equals the pdfium text-layer runs WITHIN its own
                                          recovered bbox (position-constrained; two same-document
                                          producers agree). A SETTLED candidate, but NO risk bound is
                                          calibrated for this stratum, so the cold-start rule forbids
                                          ``Corroborated``; it carries the pattern+stratum to bound.
      * ``cell_text_present_in_region`` → ``Unresolved(position_unverified)`` — the text appears
                                          SOMEWHERE in the region but the cell has no recovered bbox,
                                          so its LOCATION is unverified (position-free match only).
      * ``cell_empty``                  → ``Unresolved(empty_no_claim)`` — a spacer cell witnesses
                                          nothing (NOT vacuously exact).
      * ``cell_ownership_conflict``     → ``Unresolved(ownership_conflict)`` — a second cell claimed a
                                          source occurrence already owned (a reused occurrence).
      * ``cell_position_mismatch``      → ``Unresolved(witness_disagreement)`` — the runs at the
                                          cell's OWN location do not spell its text (column-swap /
                                          wrong-row value read against its own position).
      * ``cell_text_absent``            → ``Unresolved(content_difference)`` — the cell text is absent
                                          from the whole region (present nowhere).
      * ``cell_no_witness``             → ``Unresolved(independent_path_unavailable)`` — a scanned page
                                          with no born-digital text layer: the only independent leg is
                                          absent, so no second path could corroborate.

    Raises ``ValueError`` on any other ``state`` (the mapping is TOTAL; an unmapped state FAILS
    LOUD, never defaults to a silent "fine"). Topology is a SEPARATE dimension (GriTS keeps
    location / content / topology apart) and is NEVER merged into this cell disposition.
    """
    from lawvm.core.source_document.disposition import Unresolved, UnresolvedReason

    if state == CELL_POSITION_VERIFIED:
        return Unresolved(
            reason=UnresolvedReason.CALIBRATION_INSUFFICIENT,
            required_action=(
                f"calibrate:{_MINERU_CELL_EVIDENCE_PATTERN}@{FI_MINERU_CELL_STRATUM}"
            ),
        )
    if state == CELL_TEXT_PRESENT_IN_REGION:
        return Unresolved(reason=UnresolvedReason.POSITION_UNVERIFIED)
    if state == CELL_EMPTY:
        return Unresolved(reason=UnresolvedReason.EMPTY_NO_CLAIM)
    if state == CELL_OWNERSHIP_CONFLICT:
        return Unresolved(reason=UnresolvedReason.OWNERSHIP_CONFLICT)
    if state == CELL_POSITION_MISMATCH:
        return Unresolved(reason=UnresolvedReason.WITNESS_DISAGREEMENT)
    if state == CELL_TEXT_ABSENT:
        return Unresolved(reason=UnresolvedReason.CONTENT_DIFFERENCE)
    if state == CELL_NO_WITNESS:
        return Unresolved(reason=UnresolvedReason.INDEPENDENT_PATH_UNAVAILABLE)
    raise ValueError(
        f"no cell Disposition mapping for state {state!r} "
        f"(declared: {MINERU_CELL_STATES!r})"
    )


@dataclass(frozen=True, slots=True)
class MineruCellVerdict:
    """One MinerU cell's POSITION-AWARE verify verdict (its ``state`` + the read witness)."""

    row: int
    col: int
    state: str
    mineru_text: str
    witness_text: str = ""


@dataclass(frozen=True, slots=True)
class MineruTableVerification:
    """Per-table POSITION-AWARE cell verdict (position-verified vs present-in-region vs …).

    Carries a per-cell :class:`MineruCellVerdict`; the count properties + ``divergences`` /
    ``exact`` interface MIRROR the appendix lane's ``TableVerification`` (so the canary and the
    additive lane read it unchanged), but ``n_exact`` counts ONLY ``cell_position_verified`` —
    the one state that may feed a table-exact headline. Present-in-region / empty / no-witness
    cells are deferred (counted ``n_no_witness``); ownership-conflict / position-mismatch /
    text-absent cells are typed divergences (escalated, never graduated)."""

    locator: str
    page_num: int
    table_index: int
    verdicts: tuple[MineruCellVerdict, ...]

    def state_count(self, state: str) -> int:
        return sum(1 for v in self.verdicts if v.state == state)

    @property
    def n_cells(self) -> int:
        return len(self.verdicts)

    @property
    def n_position_verified(self) -> int:
        return self.state_count(CELL_POSITION_VERIFIED)

    @property
    def n_text_present_in_region(self) -> int:
        return self.state_count(CELL_TEXT_PRESENT_IN_REGION)

    @property
    def n_ownership_conflict(self) -> int:
        return self.state_count(CELL_OWNERSHIP_CONFLICT)

    @property
    def n_empty(self) -> int:
        return self.state_count(CELL_EMPTY)

    @property
    def n_exact(self) -> int:
        """ONLY position-verified cells — the headline-eligible count (never present-in-region)."""
        return self.n_position_verified

    @property
    def n_no_witness(self) -> int:
        """Deferred cells: present-in-region + empty + scanned-no-witness (never graduated)."""
        return sum(1 for v in self.verdicts if v.state in _DEFERRED_STATES)

    @property
    def divergences(self) -> tuple["TableCellDivergence", ...]:
        """Hard-divergence cells as typed ``TableCellDivergence`` (state carried as descriptor)."""
        from lawvm.ingest.appendix_table_ir import TableCellDivergence

        return tuple(
            TableCellDivergence(
                row=v.row,
                col=v.col,
                docling_text=v.mineru_text,  # the MinerU candidate content (producer-neutral field)
                witness_text=v.witness_text,
                descriptor=v.state,
            )
            for v in self.verdicts
            if v.state in _HARD_DIVERGENCE_STATES
        )

    @property
    def exact(self) -> bool:
        """True iff NO cell is a hard divergence (mirrors ``TableVerification.exact``).

        NOTE: this is the divergence-free predicate the canary reads; the HEADLINE gate is the
        ROUTE (``self_verified`` requires ``n_exact`` > 0, i.e. a position-verified cell), so a
        table whose cells are only ``cell_text_present_in_region`` is divergence-free yet does
        NOT graduate (``n_exact`` == 0 → ``no_witness_deferred``)."""
        return not self.divergences

    def to_table_verification(self):  # noqa: ANN201 (returns the appendix lane's IR)
        """Project to the appendix lane's ``TableVerification`` (for ``table_escalation_route``)."""
        from lawvm.ingest.appendix_table_ir import TableVerification

        return TableVerification(
            locator=self.locator,
            page_num=self.page_num,
            table_index=self.table_index,
            n_cells=self.n_cells,
            n_exact=self.n_exact,
            n_no_witness=self.n_no_witness,
            divergences=self.divergences,
        )


def _matching_windows(
    region_tokens: Sequence[str], cell_text: str, fold_profile: FoldProfile
) -> list[tuple[int, int]]:
    """The ``(start, width)`` token windows of ``region_tokens`` that equal ``cell_text`` (PURE).

    A window matches iff it is byte-equal, or (only when NO window is byte-equal)
    :func:`text_equivalence`-equal — the SAME legally-inert quotient the op-equivalence stages
    use (diacritic- / case-SENSITIVE, so ``Å→Ä`` does not match). Returns every matching window
    (so the caller can pick the first whose tokens are UNCLAIMED); ``[]`` when absent."""
    ctoks = cell_text.split()
    k = len(ctoks)
    n = len(region_tokens)
    if k == 0 or k > n:
        return []
    cell_join = " ".join(ctoks)
    hits = [
        i for i in range(n - k + 1) if " ".join(region_tokens[i : i + k]) == cell_join
    ]
    if not hits:  # only the (rare) non-byte-matching cells pay the O(n) quotient scan
        hits = [
            i
            for i in range(n - k + 1)
            if text_equivalence(" ".join(region_tokens[i : i + k]), cell_text, fold_profile).equal
        ]
    return [(i, k) for i in hits]


def _witness_in_bbox(
    runs: "Sequence[TextRun]",
    bbox: tuple[float, float, float, float],
) -> tuple[str, list[int]]:
    """Read the text-layer runs whose CENTRE falls within ``bbox`` (``(text, run_indices)``; PURE).

    Reuses the recovered bbox geometry + each run's centre geometry (no new geometry primitive):
    a run is inside iff its centre lies in the box. Runs are joined in reading order
    (top→bottom, left→right) into the position-constrained witness text; the indices identify the
    claimed source occurrences for one-to-one ownership."""
    x0, y0, x1, y1 = bbox
    idxs = [
        j
        for j, r in enumerate(runs)
        if x0 <= r.center_x <= x1 and y0 <= r.center_y <= y1
    ]
    idxs.sort(key=lambda j: (runs[j].center_y, runs[j].x0))
    return "".join(runs[j].text for j in idxs), idxs


def verify_mineru_table_textlayer(
    table: MineruTable,
    region_text: str,
    *,
    fold_profile: FoldProfile = DEFAULT_FOLD_PROFILE,
    runs: "Sequence[TextRun] | None" = None,
    bbox_by_origin: dict[tuple[int, int], tuple[float, float, float, float]] | None = None,
) -> MineruTableVerification:
    """VERIFY GATE (POSITION-AWARE): verdict each MinerU cell against the born-digital layer.

    A cell WITH a recovered bbox (in ``bbox_by_origin``, re-derived by
    :func:`recover_mineru_table_bboxes`) is verified against ONLY the ``runs`` whose geometry
    falls WITHIN that bbox — position-constrained: :func:`text_equivalence`-equal →
    ``cell_position_verified`` (the ONLY headline-eligible state), else ``cell_position_mismatch``
    (a column-swap / wrong-row value convicted at its own location). A cell WITHOUT a recovered
    bbox keeps the position-FREE anywhere-in-region check, but as the DEFERRED
    ``cell_text_present_in_region`` (a substrate note, NOT a fidelity claim → never the headline);
    absent from the whole region → ``cell_text_absent``. ONE-TO-ONE ownership: each source
    occurrence (a run in the bbox lane, a region token in the region lane) is claimed by at most
    one cell; a second claim → ``cell_ownership_conflict`` (a reused source occurrence convicted).
    An empty cell is ``cell_empty`` (NOT vacuously exact). Topology is a SEPARATE dimension — this
    gate never claims it from position.

    SPARSE/SCANNED GUARD: with no born-digital layer (``region_text`` has no tokens AND no
    ``runs``) every non-empty cell defers ``cell_no_witness`` — never a forced divergence and
    never a graduation (the text-layer leg, the only independent leg here, is absent). With the
    default ``runs=None`` / ``bbox_by_origin=None`` (region-only, e.g. the canary) NO cell can be
    position-verified — every present cell is the deferred ``cell_text_present_in_region``."""
    page_runs = runs or ()
    origins = bbox_by_origin or {}
    region_tokens = region_text.split()
    have_layer = bool(region_tokens) or bool(page_runs)
    claimed_runs: set[int] = set()
    claimed_tokens: set[int] = set()
    verdicts: list[MineruCellVerdict] = []
    for c in table.cells:
        if not c.text.strip():
            verdicts.append(MineruCellVerdict(c.row, c.col, CELL_EMPTY, c.text))
            continue
        if not have_layer:
            verdicts.append(MineruCellVerdict(c.row, c.col, CELL_NO_WITNESS, c.text))
            continue
        bbox = origins.get((c.row, c.col))
        if bbox is not None:
            # BBOX LANE: position-constrained — verify against ONLY the runs inside this bbox.
            witness, run_idxs = _witness_in_bbox(page_runs, bbox)
            if run_idxs and all(j in claimed_runs for j in run_idxs):
                # Every run at this footprint is already owned by another cell → reuse convicted.
                verdicts.append(
                    MineruCellVerdict(
                        c.row, c.col, CELL_OWNERSHIP_CONFLICT, c.text, witness
                    )
                )
            elif text_equivalence(c.text, witness, fold_profile).equal:
                claimed_runs.update(run_idxs)  # claim this occurrence (one-to-one)
                verdicts.append(
                    MineruCellVerdict(
                        c.row, c.col, CELL_POSITION_VERIFIED, c.text, witness
                    )
                )
            else:
                # The runs at this cell's OWN location do not spell its text — position bit.
                verdicts.append(
                    MineruCellVerdict(
                        c.row, c.col, CELL_POSITION_MISMATCH, c.text, witness
                    )
                )
            continue
        # REGION LANE (no recovered bbox): position-FREE anywhere check → DEFERRED at best.
        windows = _matching_windows(region_tokens, c.text, fold_profile)
        if not windows:
            verdicts.append(MineruCellVerdict(c.row, c.col, CELL_TEXT_ABSENT, c.text))
            continue
        chosen = next(
            (
                (i, k)
                for (i, k) in windows
                if all(t not in claimed_tokens for t in range(i, i + k))
            ),
            None,
        )
        if chosen is None:
            # Its only occurrences are already owned by other cells → reuse convicted.
            verdicts.append(
                MineruCellVerdict(c.row, c.col, CELL_OWNERSHIP_CONFLICT, c.text)
            )
        else:
            i, k = chosen
            claimed_tokens.update(range(i, i + k))  # claim this occurrence (one-to-one)
            verdicts.append(
                MineruCellVerdict(c.row, c.col, CELL_TEXT_PRESENT_IN_REGION, c.text)
            )
    return MineruTableVerification(
        locator=table.locator,
        page_num=table.page_num,
        table_index=table.table_index,
        verdicts=tuple(verdicts),
    )


# --------------------------------------------------------------------------- #
# Content-addressed store (determinism firewall — same pattern as the others) #
# --------------------------------------------------------------------------- #


def mineru_table_locator(artifact_digest: str, page_index: int, fingerprint: str) -> str:
    """Content-addressed key: ``mineru/<digest>/<pin-fingerprint>/page/<NNNN>``.

    The SOURCE artifact page (so two callers of the same page collide on one record),
    under the pin fingerprint (a model / device / dtype / transformers-version change
    writes a NEW keyed record, never overwriting the old — versioned + auditable, exactly
    like the recovered-text and parsed-IR stores).
    """
    return f"mineru/{artifact_digest}/{fingerprint}/page/{page_index:04d}"


class MineruTableStore:
    """A farchive of raw MinerU ``content_list`` outputs, content-addressed by source × page × pins.

    Stores the RAW deterministic MinerU output (the ``*_content_list.json`` blocks) so a
    warm replay re-derives the same tables via the PURE lowering — the immutable-source /
    mutable-derived firewall. A cold ``get`` returns ``None`` (the caller makes NO
    subprocess call). Sibling to ``data/fi_recovered_text.farchive`` /
    ``data/fi_parsed_ir.farchive``; gitignored.
    """

    def __init__(self, path: str = MINERU_TABLE_STORE_DEFAULT) -> None:
        from farchive import Farchive

        self._fa = Farchive(path)
        self.path = path

    def get(
        self, artifact_digest: str, page_index: int, fingerprint: str
    ) -> list[object] | None:
        """The stored ``content_list`` for ``(digest, page, pins)``, or ``None`` (cold)."""
        span = self._fa.resolve(
            mineru_table_locator(artifact_digest, page_index, fingerprint)
        )
        if span is None:
            return None
        data = self._fa.read(span.digest)
        if data is None:
            return None
        obj = json.loads(data.decode("utf-8"))
        return obj if isinstance(obj, list) else []

    def put(
        self,
        artifact_digest: str,
        page_index: int,
        fingerprint: str,
        content_list: Sequence[object],
    ) -> str:
        """Persist one page's raw MinerU ``content_list`` (deterministic JSON); returns the digest."""
        return self._fa.store(
            mineru_table_locator(artifact_digest, page_index, fingerprint),
            json.dumps(list(content_list), ensure_ascii=False, sort_keys=True).encode(
                "utf-8"
            ),
            storage_class="mineru_content_list",
            metadata={
                "source_digest": artifact_digest,
                "page_index": str(page_index),
                "fingerprint": fingerprint,
            },
        )

    def close(self) -> None:
        self._fa.close()


# --------------------------------------------------------------------------- #
# The FIREWALLED subprocess producer (the sole impure seam — never run in CI)  #
# --------------------------------------------------------------------------- #


class MineruUnavailable(RuntimeError):
    """Raised when a LIVE MinerU run is requested but the external py3.12 venv is absent.

    A typed capability gap (AGENTS.md §1.10), never a silent empty: "the mineru venv is
    not set up" and "MinerU read this page as blank" are DIFFERENT facts the caller must
    distinguish.
    """


# --------------------------------------------------------------------------- #
# GPU-WHEN-FREE device selection (the LIVE path — never contends with :8080)    #
# --------------------------------------------------------------------------- #

#: The two device modes the producer keys / runs under (both valid ``MINERU_DEVICE_MODE`` values).
MINERU_DEVICE_CPU = "cpu"
MINERU_DEVICE_CUDA = "cuda"


def _parse_nvidia_smi_free_mb(output: str) -> int:
    """Max free-VRAM (MB) across the GPUs in an ``nvidia-smi`` free-memory CSV (PURE).

    Parses ``--query-gpu=memory.free --format=csv,noheader,nounits`` output (one integer MB per
    GPU line) and returns the LARGEST free block — the card a single-GPU MinerU run would land on.
    Returns 0 if nothing parses (→ CPU fallback). Never raises on junk / blank lines."""
    best = 0
    for line in output.splitlines():
        head = line.strip().split()
        if not head:
            continue
        try:
            best = max(best, int(head[0]))
        except ValueError:
            continue
    return best


def select_mineru_device(headroom_mb: int = MINERU_GPU_HEADROOM_MB_DEFAULT) -> str:
    """Pick ``"cuda"`` iff a GPU currently has >= ``headroom_mb`` free VRAM, else ``"cpu"``.

    Queries ``nvidia-smi`` for per-GPU free memory and returns ``"cuda"`` ONLY when the freest card
    clears the MinerU headroom threshold — so a LIVE GPU run never fights the :8080 vision server
    for the card. ANY failure (no ``nvidia-smi``, non-zero exit, timeout, unparseable output) →
    ``"cpu"``: the safe, always-available fallback. IMPURE (subprocess) → only ever called on a
    LIVE run, never in CI / offline. The chosen device is a content-address pin, so a GPU vs CPU
    run RE-KEYS the store (re-verify, never re-trust)."""
    import subprocess

    try:
        proc = subprocess.run(
            ["nvidia-smi", "--query-gpu=memory.free", "--format=csv,noheader,nounits"],
            capture_output=True,
            text=True,
            check=True,
            timeout=15,
        )
    except (OSError, subprocess.SubprocessError):
        return MINERU_DEVICE_CPU
    free_mb = _parse_nvidia_smi_free_mb(proc.stdout)
    return MINERU_DEVICE_CUDA if free_mb >= headroom_mb else MINERU_DEVICE_CPU


class MineruProducer:
    """Firewalled MinerU producer: warm-store replay + an opt-in LIVE subprocess.

    ``propose_page`` returns a page's ``content_list`` blocks. It ALWAYS consults the
    content-addressed store first; on a hit it replays deterministically with NO
    subprocess. On a miss it makes a subprocess call ONLY when ``live=True`` (the default
    ``live=False`` returns ``None`` — the cold/offline path, so the deterministic sweep is
    byte-identical). The subprocess (writing the page PDF to a temp file, running the
    external ``mineru`` CLI CPU-only from a clean cwd, reading ``*_content_list.json``) is
    the ONLY impure code and is NEVER exercised in CI — tests inject the parsed
    ``content_list`` directly through the pure functions above.

    DEVICE POLICY (PART B). The default ``device_policy="cpu"`` keeps the CPU pins verbatim →
    the offline / warm-replay path is byte-identical. ``device_policy="auto_gpu"`` engages the
    GPU-WHEN-FREE path: on a LIVE run only, the device is resolved NOW from
    :func:`select_mineru_device` (``cuda`` iff a card clears the headroom threshold, else ``cpu``),
    so a GPU run never contends with the :8080 server. The resolved device is a content-address
    pin, so a GPU vs CPU run RE-KEYS the store (re-verify, never re-trust). The offline path NEVER
    probes the GPU — it uses the configured pins unchanged, staying deterministic.
    """

    def __init__(
        self,
        *,
        store: MineruTableStore | None = None,
        pins: MineruPins | None = None,
        venv_path: str | None = None,
        device_policy: str = MINERU_DEVICE_CPU,
        gpu_headroom_mb: int | None = None,
    ) -> None:
        self._store = store
        self._pins = pins or MineruPins()
        self._venv_path = venv_path or os.environ.get(
            "LAWVM_MINERU_VENV", MINERU_VENV_DEFAULT
        )
        #: ``"cpu"`` (default; byte-identical) | ``"auto_gpu"`` (GPU-when-free on a LIVE run).
        self._device_policy = device_policy
        self._gpu_headroom_mb = (
            gpu_headroom_mb
            if gpu_headroom_mb is not None
            else int(
                os.environ.get(
                    "LAWVM_MINERU_GPU_HEADROOM_MB", MINERU_GPU_HEADROOM_MB_DEFAULT
                )
            )
        )

    @property
    def producer_id(self) -> str:
        return "mineru"

    def _binary(self) -> str:
        return os.path.join(self._venv_path, "bin", "mineru")

    def is_available(self) -> bool:
        """True iff the external mineru venv binary exists (the firewall gate)."""
        return os.path.isfile(self._binary())

    def _effective_pins(self, *, live: bool) -> MineruPins:
        """The pins to key + run under (the GPU-when-free resolution point).

        In ``auto_gpu`` policy on a LIVE run the device is resolved NOW from GPU free-VRAM (a GPU
        run re-keys the store); EVERY other path (offline replay, ``cpu`` policy) returns the
        configured pins unchanged, so the offline / warm-replay path stays deterministic and never
        probes ``nvidia-smi``."""
        if live and self._device_policy == "auto_gpu":
            device = select_mineru_device(self._gpu_headroom_mb)
            if device != self._pins.device:
                return replace(self._pins, device=device)
        return self._pins

    def propose_page(
        self,
        pdf_bytes: bytes,
        page_index: int,
        artifact_digest: str,
        *,
        live: bool = False,
    ) -> list[object] | None:
        """This page's MinerU ``content_list`` blocks (store-replayed, else optionally live).

        Store hit → replay (no subprocess). Cold + ``live=False`` → ``None`` (no subprocess,
        byte-identical offline). Cold + ``live=True`` → resolve the device (GPU-when-free under
        ``auto_gpu``), run the firewalled subprocess, persist under the resolved-device key,
        return. ``page_index`` is 0-indexed on the SOURCE artifact (the store key).
        """
        pins = self._effective_pins(live=live)
        fp = pins.fingerprint()
        if self._store is not None:
            cached = self._store.get(artifact_digest, page_index, fp)
            if cached is not None:
                return cached
        if not live:
            return None  # COLD offline: never a subprocess call, never a GPU probe
        content_list = self._run_subprocess(pdf_bytes, pins)
        if self._store is not None:
            self._store.put(artifact_digest, page_index, fp, content_list)
        return content_list

    def _run_subprocess(
        self, pdf_bytes: bytes, pins: MineruPins | None = None
    ) -> list[object]:
        """Run the external mineru CLI on ``pdf_bytes`` and read its content_list.

        THE FIREWALL BOUNDARY — the only impure code in this module, never run in CI. Writes
        the PDF to a temp file, invokes ``<venv>/bin/mineru -p <pdf> -o <out> -b vlm-engine``
        from a CLEAN cwd (a stray ``profile.py`` shadows stdlib ``profile``) on the device in
        ``pins`` (CPU by default; ``cuda`` only when the GPU-when-free path resolved it), and
        returns the parsed ``*_content_list.json``."""
        import subprocess
        import tempfile

        pins = pins or self._pins
        if not self.is_available():
            raise MineruUnavailable(
                f"mineru venv not found at {self._venv_path!r}; set up the external "
                "py3.12 venv (see the module docstring) or LAWVM_MINERU_VENV"
            )
        with tempfile.TemporaryDirectory() as work:
            pdf_path = os.path.join(work, "page.pdf")
            out_dir = os.path.join(work, "out")
            with open(pdf_path, "wb") as fh:
                fh.write(pdf_bytes)
            env = dict(os.environ)
            env["MINERU_MODEL_SOURCE"] = env.get("MINERU_MODEL_SOURCE", "huggingface")
            env["MINERU_DEVICE_MODE"] = pins.device
            subprocess.run(
                [self._binary(), "-p", pdf_path, "-o", out_dir, "-b", "vlm-engine"],
                cwd=work,  # clean cwd: no profile.py shadow
                env=env,
                check=True,
                capture_output=True,
            )
            content_path = os.path.join(
                out_dir, "page", "vlm", "page_content_list.json"
            )
            with open(content_path, encoding="utf-8") as fh:
                obj = json.load(fh)
            return obj if isinstance(obj, list) else []


# --------------------------------------------------------------------------- #
# Opt-in additive lane: one PDF's MinerU tables + their text-layer verdicts     #
# --------------------------------------------------------------------------- #


def mineru_tables_for_page(
    content_list: Sequence[object],
    region_text: str,
    *,
    locator: str,
    page_offset: int = 1,
    fold_profile: FoldProfile = DEFAULT_FOLD_PROFILE,
    runs: "Sequence[TextRun] | None" = None,
):  # noqa: ANN201 (returns lane IR tuples)
    """Lower + VERIFY + BBOX-RECOVER one page's MinerU tables (PURE; the additive-lane core).

    Given an already-produced ``content_list`` (from the store or a stub), the page's
    born-digital ``region_text``, and (optionally) the page's per-character text-layer ``runs``,
    returns ``(structured_tables, verifications, routes, deferred, recoveries)`` where each table
    is a ``StructuredTable`` (its cells carrying a bbox RE-DERIVED from ``runs`` where uniquely
    located, else ``None`` — type-deferred), each verification a ``TableVerification`` from the
    text-layer VERIFY GATE, each route a ``table_escalation_route`` verdict, and each recovery a
    :class:`BboxRecovery` census (recovered vs type-deferred cells). With ``runs=None`` (the
    offline default) NO bbox recovers — every cell keeps ``bbox=None``, byte-identical to the
    pre-recovery lowering. Span shapes that could not be represented are returned as typed
    :class:`DeferredMineruTable`. No subprocess, no PDF, no network — hermetically testable; the
    production caller supplies the store-replayed ``content_list``, the pdfium page text, and the
    page runs (:func:`~lawvm.tools.fi_appendix_structure.page_text_runs_by_index`).
    """
    from lawvm.ingest.appendix_table_ir import table_escalation_route

    tables, deferred = mineru_tables_from_content_list(
        content_list, locator=locator, page_offset=page_offset
    )
    page_runs = runs or ()
    recoveries = tuple(recover_mineru_table_bboxes(t, page_runs, fold_profile=fold_profile) for t in tables)
    structured = tuple(
        lower_mineru_table(t, rec.as_map())
        for t, rec in zip(tables, recoveries, strict=True)
    )
    # POSITION-AWARE verify: each table sees the page runs + its OWN recovered bbox map, so a
    # cell with a bbox is verified against the runs WITHIN it (position-constrained), and a
    # bbox-less cell falls back to the DEFERRED anywhere-in-region check (never the headline).
    verifications = tuple(
        verify_mineru_table_textlayer(
            t, region_text, runs=page_runs, bbox_by_origin=rec.as_map(), fold_profile=fold_profile
        )
        for t, rec in zip(tables, recoveries, strict=True)
    )
    routes = tuple(
        table_escalation_route(v.to_table_verification()) for v in verifications
    )
    return structured, verifications, routes, deferred, recoveries
