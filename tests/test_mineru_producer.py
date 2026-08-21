"""MinerU firewalled table producer — pure HTML-parse / lowering / VERIFY-GATE tests.

Hermetic: the grid-occupancy HTML parse, the ``MineruTable`` → ``StructuredTable``
lowering, and the born-digital text-layer VERIFY GATE are exercised with plain data
and a STUB ``content_list`` — NO mineru subprocess, NO external py3.12 venv, NO PDF,
NO network. The subprocess seam (:meth:`MineruProducer._run_subprocess`) is the
firewall boundary and is never driven in CI; only the store-replay / cold-offline
control flow of ``propose_page`` is tested (with an in-memory / tmp store).

Covers the brief's G4 verify-gate assertions:
  (a) agreement → ``cell_exact``;
  (b) a glyph disagreement (``INGARSKILAÅN`` vs MinerU's ``INGARSKILAÄN``) → a TYPED
      divergence, NOT graduated;
  (c) a rowspan/colspan table lowers with faithful positions, a malformed span
      type-DEFERS (``UnrepresentableSpan``), never a faked grid;
  (d) no-store / offline → ``propose_page`` returns ``None`` and makes no subprocess call.
"""
from typing import cast

import pytest

import lawvm.ingest.llm_backends.mineru_producer as mineru_producer
from lawvm.ingest.llm_backends.mineru_producer import (
    CELL_EMPTY,
    CELL_NO_WITNESS,
    CELL_OWNERSHIP_CONFLICT,
    CELL_POSITION_MISMATCH,
    CELL_POSITION_VERIFIED,
    CELL_TEXT_ABSENT,
    CELL_TEXT_PRESENT_IN_REGION,
    MINERU_DEVICE_CPU,
    MINERU_DEVICE_CUDA,
    BboxRecovery,
    DeferredMineruTable,
    MineruCell,
    MineruPins,
    MineruProducer,
    MineruTable,
    MineruTableStore,
    MineruTableVerification,
    UnrepresentableSpan,
    _parse_nvidia_smi_free_mb,
    lower_mineru_table,
    mineru_table_locator,
    mineru_tables_for_page,
    mineru_tables_from_content_list,
    parse_mineru_table_html,
    recover_mineru_table_bboxes,
    verify_mineru_table_textlayer,
)
from lawvm.ingest.appendix_table_ir import recover_cell_bboxes_from_runs
from lawvm.tools.fi_appendix_structure import (
    ROUTE_NO_WITNESS_DEFERRED,
    ROUTE_SELF_VERIFIED,
    ROUTE_VISION_ESCALATE,
    StructuredTable,
    TextRun,
    table_escalation_route,
    verify_table_exact,
)

# --------------------------------------------------------------------------- #
# HTML grid-occupancy parse (rowspan / colspan)                               #
# --------------------------------------------------------------------------- #


def test_flat_table_parses_to_row_major_cells() -> None:
    html = "<table><tr><td>a</td><td>b</td></tr><tr><td>1</td><td>2</td></tr></table>"
    cells, n_rows, n_cols = parse_mineru_table_html(html)
    assert (n_rows, n_cols) == (2, 2)
    assert [(c.row, c.col, c.text) for c in cells] == [
        (0, 0, "a"),
        (0, 1, "b"),
        (1, 0, "1"),
        (1, 1, "2"),
    ]
    assert all(c.rowspan == 1 and c.colspan == 1 for c in cells)


def test_nested_rowspan_colspan_lowers_with_faithful_positions() -> None:
    # The metsavero nested header shape: a rowspan=3 label, two colspan=3 groups, a rowspan=2.
    html = (
        "<table>"
        '<tr><td rowspan="3">Lääni ja kunta</td><td>Mänty-</td><td>Kuusi-</td>'
        '<td>Koivu-</td><td rowspan="2">Hukkapuu</td></tr>'
        '<tr><td colspan="3">tukkipuu</td></tr>'
        '<tr><td colspan="4">%</td></tr>'
        "</table>"
    )
    cells, n_rows, n_cols = parse_mineru_table_html(html)
    assert n_rows == 3
    by_text = {c.text: c for c in cells}
    # The rowspan=3 label sits at (0,0) and records its footprint, not duplicated.
    assert (by_text["Lääni ja kunta"].row, by_text["Lääni ja kunta"].col) == (0, 0)
    assert by_text["Lääni ja kunta"].rowspan == 3
    # The colspan=3 "tukkipuu" starts at row 1, col 1 (col 0 claimed by the rowspan above).
    assert (by_text["tukkipuu"].row, by_text["tukkipuu"].col) == (1, 1)
    assert by_text["tukkipuu"].colspan == 3
    # "Hukkapuu" (rowspan=2) placed at the last column of row 0.
    assert by_text["Hukkapuu"].rowspan == 2
    # The '%' colspan=4 on row 2 starts at col 1 (col 0 still under the rowspan=3 label).
    assert (by_text["%"].row, by_text["%"].col) == (2, 1)


def test_th_marks_header_cells() -> None:
    cells, _, _ = parse_mineru_table_html("<table><tr><th>H</th><td>v</td></tr></table>")
    assert cells[0].is_header is True
    assert cells[1].is_header is False


def test_malformed_span_type_defers_never_fakes() -> None:
    # colspan=0 and a negative rowspan are unrepresentable spans → typed defer, not a fake grid.
    with pytest.raises(UnrepresentableSpan):
        parse_mineru_table_html('<table><tr><td colspan="0">x</td></tr></table>')
    with pytest.raises(UnrepresentableSpan):
        parse_mineru_table_html('<table><tr><td rowspan="-1">x</td></tr></table>')
    with pytest.raises(UnrepresentableSpan):
        parse_mineru_table_html('<table><tr><td colspan="foo">x</td></tr></table>')


def test_overlapping_span_type_defers() -> None:
    # A rowspan from row 0 col 0 collides with an explicit cell placed at the same slot.
    html = '<table><tr><td rowspan="2">A</td></tr><tr></tr></table>'
    cells, _, _ = parse_mineru_table_html(html)  # this one is representable
    assert cells[0].rowspan == 2
    # A genuine overlap (a colspan FOOTPRINT overrunning a column a prior rowspan claimed)
    # raises: B's rowspan holds (1,1); C starts free at (1,0) but its colspan=3 fill hits (1,1).
    bad = (
        "<table>"
        '<tr><td>A</td><td rowspan="2">B</td></tr>'
        '<tr><td colspan="3">C</td></tr>'  # C at (1,0) col-fills into (1,1) held by B
        "</table>"
    )
    with pytest.raises(UnrepresentableSpan):
        parse_mineru_table_html(bad)


# --------------------------------------------------------------------------- #
# Lowering MinerU → StructuredTable IR                                        #
# --------------------------------------------------------------------------- #


def test_lower_mineru_table_places_cells_without_faking_bbox() -> None:
    mt = MineruTable(
        locator="finlex://x",
        page_num=3,
        table_index=0,
        n_rows=1,
        n_cols=4,
        caption="cap",
        cells=(
            MineruCell(row=0, col=0, rowspan=1, colspan=3, text="span", is_header=True),
            MineruCell(row=0, col=3, rowspan=1, colspan=1, text="tail", is_header=False),
        ),
    )
    st = lower_mineru_table(mt)
    assert isinstance(st, StructuredTable)
    assert st.page_num == 3 and st.n_cols == 4
    # Each logical cell placed ONCE at its top-left; NO per-cell bbox is invented.
    assert [(c.row, c.col, c.text, c.is_header) for c in st.cells] == [
        (0, 0, "span", True),
        (0, 3, "tail", False),
    ]
    assert all(c.bbox is None for c in st.cells)


# --------------------------------------------------------------------------- #
# THE VERIFY GATE                                                             #
# --------------------------------------------------------------------------- #


def _table(*texts: str) -> MineruTable:
    return MineruTable(
        locator="finlex://x",
        page_num=1,
        table_index=0,
        n_rows=1,
        n_cols=len(texts),
        caption="",
        cells=tuple(
            MineruCell(row=0, col=i, rowspan=1, colspan=1, text=t)
            for i, t in enumerate(texts)
        ),
    )


def _states(verif: MineruTableVerification) -> list[str]:
    return [v.state for v in verif.verdicts]


# --- POSITION LANE (a cell WITH a recovered bbox is verified against its OWN runs) ---------- #


def test_verify_gate_position_verified_at_own_location() -> None:
    # (correct positioned cell) a cell whose OWN bbox holds runs spelling its text → the ONLY
    # headline-eligible state, cell_position_verified; the table self-verifies.
    runs = _char_runs("Nimi PIELINEN Arvo 04.411")
    bbox_by_origin = recover_cell_bboxes_from_runs(
        [(0, 0, "PIELINEN"), (0, 1, "04.411")], runs
    )
    table = _table("PIELINEN", "04.411")
    verif = verify_mineru_table_textlayer(
        table, "Nimi PIELINEN Arvo 04.411", runs=runs, bbox_by_origin=bbox_by_origin
    )
    assert isinstance(verif, MineruTableVerification)
    assert _states(verif) == [CELL_POSITION_VERIFIED, CELL_POSITION_VERIFIED]
    assert verif.n_exact == 2 and verif.n_position_verified == 2
    assert verif.divergences == ()
    assert table_escalation_route(verif.to_table_verification()) == ROUTE_SELF_VERIFIED


def test_verify_gate_column_swap_is_not_position_verified() -> None:
    # (column-swapped / wrong-row) the grid slot at (0,0) is LABELLED "Alpha" but the runs WITHIN
    # that slot's bbox actually spell "Beta" (the neighbour value) → position constraint bites:
    # NOT cell_position_verified — a typed cell_position_mismatch, escalated not graduated.
    runs = _char_runs("Alpha Beta")
    beta_bbox = recover_cell_bboxes_from_runs([(0, 0, "Beta")], runs)[(0, 0)]
    table = _table("Alpha")  # MinerU put "Alpha" at a slot whose geometry holds "Beta"
    verif = verify_mineru_table_textlayer(
        table, "Alpha Beta", runs=runs, bbox_by_origin={(0, 0): beta_bbox}
    )
    assert _states(verif) == [CELL_POSITION_MISMATCH]
    assert verif.n_position_verified == 0 and verif.n_exact == 0
    d = verif.divergences[0]
    assert d.descriptor == CELL_POSITION_MISMATCH
    assert d.witness_text == "Beta"  # the runs actually at that slot
    # The bare anywhere-in-region check WOULD have (falsely) passed — "Alpha" is present.
    assert table_escalation_route(verif.to_table_verification()) == ROUTE_VISION_ESCALATE


def test_verify_gate_glyph_error_at_own_location_is_divergence() -> None:
    # MinerU's Å→Ä (INGARSKILAÄN) does NOT match the correct-Å runs at its own bbox → a typed
    # divergence, NEVER graduated (the case/diacritic-sensitive quotient).
    runs = _char_runs("17 INGARSKILAÅN 0,4")
    ring_bbox = recover_cell_bboxes_from_runs([(0, 0, "INGARSKILAÅN")], runs)[(0, 0)]
    table = _table("INGARSKILAÄN")  # the umlaut error
    verif = verify_mineru_table_textlayer(
        table, "17 INGARSKILAÅN 0,4", runs=runs, bbox_by_origin={(0, 0): ring_bbox}
    )
    assert _states(verif) == [CELL_POSITION_MISMATCH]
    assert verif.exact is False and verif.n_exact == 0


def test_verify_gate_bbox_lane_reused_occurrence_is_ownership_conflict() -> None:
    # ONE-TO-ONE ownership (bbox lane): two cells recover to the SAME single "%" occurrence →
    # the first owns it (position-verified), the second is a cell_ownership_conflict (not a
    # second graduation of one source occurrence).
    runs = _char_runs("foo % bar")
    pct_bbox = recover_cell_bboxes_from_runs([(0, 0, "%")], runs)[(0, 0)]
    table = MineruTable(
        locator="finlex://x", page_num=1, table_index=0, n_rows=1, n_cols=2, caption="",
        cells=(
            MineruCell(0, 0, 1, 1, "%"),
            MineruCell(0, 1, 1, 1, "%"),
        ),
    )
    verif = verify_mineru_table_textlayer(
        table, "foo % bar", runs=runs,
        bbox_by_origin={(0, 0): pct_bbox, (0, 1): pct_bbox},
    )
    assert _states(verif) == [CELL_POSITION_VERIFIED, CELL_OWNERSHIP_CONFLICT]
    assert verif.n_position_verified == 1 and verif.n_ownership_conflict == 1


# --- REGION LANE (a cell WITHOUT a recovered bbox → DEFERRED, never the headline) ----------- #


def test_verify_gate_bbox_less_cell_is_text_present_in_region_not_headline() -> None:
    # A cell with NO recovered bbox falls back to the position-FREE anywhere check, but only as
    # the DEFERRED cell_text_present_in_region — it is EXCLUDED from the exact headline (route is
    # no_witness_deferred, n_exact == 0), a substrate-adequacy note not a fidelity claim.
    table = _table("PIELINEN 62 TÖRÖKARI", "04.411")
    region = "nimi PIELINEN 62 TÖRÖKARI 04.411 7025631"
    verif = verify_mineru_table_textlayer(table, region)  # no runs / no bbox
    assert _states(verif) == [CELL_TEXT_PRESENT_IN_REGION, CELL_TEXT_PRESENT_IN_REGION]
    assert verif.n_exact == 0 and verif.n_text_present_in_region == 2
    assert verif.divergences == ()  # a substrate note, not a divergence
    assert (
        table_escalation_route(verif.to_table_verification())
        == ROUTE_NO_WITNESS_DEFERRED
    )


def test_verify_gate_region_lane_reused_occurrence_is_ownership_conflict() -> None:
    # ONE-TO-ONE ownership (region lane): two bbox-less cells both claim the SAME single "SHARED"
    # occurrence → first cell_text_present_in_region, second cell_ownership_conflict.
    table = _table("SHARED", "SHARED")
    verif = verify_mineru_table_textlayer(table, "prefix SHARED suffix")
    assert _states(verif) == [CELL_TEXT_PRESENT_IN_REGION, CELL_OWNERSHIP_CONFLICT]
    assert verif.n_ownership_conflict == 1


def test_verify_gate_bbox_less_absent_text_is_text_absent() -> None:
    table = _table("MISSING")
    verif = verify_mineru_table_textlayer(table, "only these words")
    assert _states(verif) == [CELL_TEXT_ABSENT]
    assert verif.exact is False


def test_verify_gate_sparse_page_defers_never_forces() -> None:
    # (scanned page: no born-digital tokens AND no runs) → every cell no_witness, 0 divergences.
    table = _table("value", "42")
    verif = verify_mineru_table_textlayer(table, "   ")
    assert _states(verif) == [CELL_NO_WITNESS, CELL_NO_WITNESS]
    assert verif.n_no_witness == 2
    assert verif.n_exact == 0
    assert verif.divergences == ()
    assert (
        table_escalation_route(verif.to_table_verification())
        == ROUTE_NO_WITNESS_DEFERRED
    )


def test_verify_gate_empty_cell_is_cell_empty_not_vacuously_exact() -> None:
    # An empty cell witnesses nothing → cell_empty (NOT counted exact); the "13" cell has no
    # bbox → deferred cell_text_present_in_region. Neither feeds the exact headline.
    table = _table("", "13")
    verif = verify_mineru_table_textlayer(table, "row 13 here")
    assert _states(verif) == [CELL_EMPTY, CELL_TEXT_PRESENT_IN_REGION]
    assert verif.n_empty == 1
    assert verif.n_exact == 0  # NOT vacuously exact
    assert verif.divergences == ()


# --------------------------------------------------------------------------- #
# content_list lowering + the additive per-page lane                          #
# --------------------------------------------------------------------------- #


def _content_list(table_body: str) -> list[dict[str, object]]:
    return [
        {"type": "text", "text": "heading", "bbox": [0, 0, 1, 1], "page_idx": 0},
        {
            "type": "table",
            "table_body": table_body,
            "table_caption": ["Liite 3"],
            "table_footnote": [],
            "bbox": [92, 161, 892, 806],
            "page_idx": 0,
        },
    ]


def test_content_list_lowering_and_page_offset() -> None:
    cl = _content_list("<table><tr><td>a</td><td>b</td></tr></table>")
    tables, deferred = mineru_tables_from_content_list(cl, locator="finlex://x")
    assert deferred == ()
    assert len(tables) == 1
    t = tables[0]
    assert t.page_num == 1  # 0-indexed page_idx + default offset 1
    assert t.caption == "Liite 3"
    assert t.bbox == (92.0, 161.0, 892.0, 806.0)


def test_content_list_defers_unrepresentable_table() -> None:
    cl = _content_list('<table><tr><td colspan="0">x</td></tr></table>')
    tables, deferred = mineru_tables_from_content_list(cl, locator="finlex://x")
    assert tables == ()
    assert len(deferred) == 1
    assert isinstance(deferred[0], DeferredMineruTable)
    assert "unrepresentable_span" in deferred[0].reason


def test_additive_lane_offline_no_runs_defers_never_headlines() -> None:
    # With no runs supplied (the offline default) NO cell recovers a bbox → every present cell is
    # the DEFERRED cell_text_present_in_region, so the table does NOT graduate (no_witness_deferred)
    # and n_exact == 0. Bboxes stay None → byte-identical to the pre-recovery lowering.
    cl = _content_list(
        "<table><tr><td>Nimi</td><td>Arvo</td></tr>"
        "<tr><td>ESIMERKKI 5</td><td>04.411</td></tr></table>"
    )
    region = "Nimi Arvo ESIMERKKI 5 04.411"
    structured, verifications, routes, deferred, recoveries = mineru_tables_for_page(
        cl, region, locator="finlex://x"
    )
    assert deferred == ()
    assert len(structured) == 1 and isinstance(structured[0], StructuredTable)
    assert routes == (ROUTE_NO_WITNESS_DEFERRED,)
    assert verifications[0].n_exact == 0
    assert verifications[0].n_text_present_in_region == 4
    assert recoveries[0].n_recovered == 0
    assert all(c.bbox is None for c in structured[0].cells)


def test_additive_lane_with_runs_position_verifies_end_to_end() -> None:
    # WITH the page runs, uniquely-located cells recover a bbox and POSITION-verify against the
    # runs within it → the table graduates self_verified on position-verified cells only.
    cl = _content_list(
        "<table><tr><td>ESIMERKKI 5</td><td>04.411</td></tr></table>"
    )
    region = "otsikko ESIMERKKI 5 04.411 loppu"
    runs = _char_runs("otsikko ESIMERKKI 5 04.411 loppu")
    structured, verifications, routes, deferred, recoveries = mineru_tables_for_page(
        cl, region, locator="finlex://x", runs=runs
    )
    assert recoveries[0].n_recovered == 2
    assert verifications[0].n_position_verified == 2
    assert verifications[0].n_exact == 2
    assert routes == (ROUTE_SELF_VERIFIED,)
    assert all(c.bbox is not None for c in structured[0].cells)


# --------------------------------------------------------------------------- #
# Content-addressed store + offline/no-subprocess control flow                #
# --------------------------------------------------------------------------- #


def test_store_roundtrip_and_pin_rekeying(tmp_path) -> None:
    store = MineruTableStore(str(tmp_path / "mineru.farchive"))
    try:
        cl = _content_list("<table><tr><td>a</td></tr></table>")
        fp = MineruPins().fingerprint()
        assert store.get("digestA", 0, fp) is None  # cold
        store.put("digestA", 0, fp, cl)
        got = store.get("digestA", 0, fp)
        assert got is not None
        block = cast("dict[str, object]", got[1])
        assert block["type"] == "table"
        # A pin change (different transformers version) re-keys → the old read is not served.
        fp2 = MineruPins(transformers_version="9.9.9").fingerprint()
        assert fp2 != fp
        assert store.get("digestA", 0, fp2) is None
    finally:
        store.close()


def test_locator_is_content_addressed_by_pins() -> None:
    loc = mineru_table_locator("deadbeef", 3, "PINFP")
    assert loc == "mineru/deadbeef/PINFP/page/0003"


def test_propose_page_cold_offline_returns_none_no_subprocess(tmp_path) -> None:
    # (d) no warm entry + live=False → None and NO subprocess (the firewall). We assert
    #     _run_subprocess is never reached by making it raise if called.
    store = MineruTableStore(str(tmp_path / "mineru.farchive"))
    producer = MineruProducer(store=store)

    def _boom(_pdf: bytes, _pins: MineruPins | None = None) -> list[object]:  # pragma: no cover - must not run
        raise AssertionError("subprocess must not be called on a cold offline propose")

    producer._run_subprocess = _boom  # type: ignore[method-assign]  # ty: ignore[invalid-assignment]
    try:
        assert producer.propose_page(b"%PDF-1.4", 0, "digestZ", live=False) is None
    finally:
        store.close()


def test_propose_page_warm_store_replays_without_subprocess(tmp_path) -> None:
    store = MineruTableStore(str(tmp_path / "mineru.farchive"))
    producer = MineruProducer(store=store)
    cl = _content_list("<table><tr><td>a</td></tr></table>")
    store.put("digestW", 2, MineruPins().fingerprint(), cl)

    def _boom(_pdf: bytes, _pins: MineruPins | None = None) -> list[object]:  # pragma: no cover - must not run
        raise AssertionError("warm replay must not call the subprocess")

    producer._run_subprocess = _boom  # type: ignore[method-assign]  # ty: ignore[invalid-assignment]
    try:
        got = producer.propose_page(b"%PDF", 2, "digestW", live=True)
        assert got is not None
        block = cast("dict[str, object]", got[1])
        assert block["type"] == "table"
    finally:
        store.close()


def test_is_available_gates_on_external_venv(tmp_path) -> None:
    producer = MineruProducer(venv_path=str(tmp_path / "nope_env"))
    assert producer.is_available() is False


# --------------------------------------------------------------------------- #
# PART A: per-cell bbox recovery (re-derive geometry from the text layer)      #
# --------------------------------------------------------------------------- #


def _char_runs(
    text: str, *, y0: float = 10.0, y1: float = 20.0, x_start: float = 0.0, w: float = 5.0
) -> list[TextRun]:
    """Per-character :class:`TextRun`s laid left-to-right (space chars kept, as pdfium does)."""
    runs: list[TextRun] = []
    x = x_start
    for ch in text:
        runs.append(TextRun(text=ch, x0=x, y0=y0, x1=x + w, y1=y1))
        x += w
    return runs


def test_recover_bbox_uniquely_locates_and_unions_char_boxes() -> None:
    # "PIELINEN 62 TÖRÖKARI" occurs once → recovered as the union box of its chars.
    runs = _char_runs("Havaintopaikan PIELINEN 62 TÖRÖKARI 04.411")
    got = recover_cell_bboxes_from_runs([(0, 0, "PIELINEN 62 TÖRÖKARI")], runs)
    assert (0, 0) in got
    x0, y0, x1, y1 = got[(0, 0)]
    # "Havaintopaikan " = 15 chars → the cell's first glyph starts at x=75; the phrase is 20 chars.
    assert x0 == 75.0 and y0 == 10.0 and y1 == 20.0
    assert x1 == 75.0 + 20 * 5.0


def test_recover_bbox_ambiguous_text_type_defers() -> None:
    # "42" appears twice → NOT uniquely located → type-deferred (no faked bbox).
    runs = _char_runs("42 foo 42 bar")
    assert recover_cell_bboxes_from_runs([(0, 0, "42")], runs) == {}


def test_recover_bbox_absent_and_empty_type_defer() -> None:
    runs = _char_runs("only these words here")
    # Absent text → deferred; empty cell → nothing to locate → deferred.
    assert recover_cell_bboxes_from_runs([(0, 0, "MISSING")], runs) == {}
    assert recover_cell_bboxes_from_runs([(1, 1, "")], runs) == {}


def test_recover_bbox_glyph_substitution_does_not_falsely_locate() -> None:
    # The MinerU Å→Ä error must NOT match the correct-Å text layer (case/diacritic sensitive).
    runs = _char_runs("17 INGARSKILAÅN 0,4")
    assert recover_cell_bboxes_from_runs([(0, 0, "INGARSKILAÄN")], runs) == {}


def test_recover_mineru_table_bboxes_census_counts() -> None:
    # Two distinct locatable cells, one ambiguous ("%", appears twice), one empty spacer.
    runs = _char_runs("Nimi PIELINEN Arvo 04.411 % foo %")
    table = MineruTable(
        locator="finlex://x",
        page_num=1,
        table_index=0,
        n_rows=2,
        n_cols=2,
        caption="",
        cells=(
            MineruCell(row=0, col=0, rowspan=1, colspan=1, text="PIELINEN"),
            MineruCell(row=0, col=1, rowspan=1, colspan=1, text="04.411"),
            MineruCell(row=1, col=0, rowspan=1, colspan=1, text="%"),  # ambiguous
            MineruCell(row=1, col=1, rowspan=1, colspan=1, text=""),  # empty spacer
        ),
    )
    rec = recover_mineru_table_bboxes(table, runs)
    assert isinstance(rec, BboxRecovery)
    assert rec.n_cells == 4
    assert rec.n_recovered == 2  # PIELINEN + 04.411
    assert rec.n_deferred_empty == 1
    assert rec.n_deferred_unlocatable == 1  # the ambiguous "%"
    assert set(rec.as_map().keys()) == {(0, 0), (0, 1)}


def test_recovered_table_threads_into_shared_verify_table_exact() -> None:
    # PART A unblock: a MinerU grid with recovered bboxes now passes the SHARED exact-verify
    # contract (the entry to the vision tie-break / derived sink), deferred cells → no_witness.
    runs = _char_runs("Nimi PIELINEN Arvo 04.411 uniquevalue")
    table = MineruTable(
        locator="finlex://x",
        page_num=1,
        table_index=0,
        n_rows=1,
        n_cols=3,
        caption="",
        cells=(
            MineruCell(row=0, col=0, rowspan=1, colspan=1, text="PIELINEN"),
            MineruCell(row=0, col=1, rowspan=1, colspan=1, text="04.411"),
            MineruCell(row=0, col=2, rowspan=1, colspan=1, text="ABSENT"),  # deferred
        ),
    )
    rec = recover_mineru_table_bboxes(table, runs)
    st = lower_mineru_table(table, rec.as_map())
    assert [c.bbox is not None for c in st.cells] == [True, True, False]

    def _bbox_reader(page_num, bbox):
        x0, y0, x1, y1 = bbox
        inside = [
            r
            for r in runs
            if x0 <= (r.x0 + r.x1) / 2 <= x1 and y0 <= (r.y0 + r.y1) / 2 <= y1
        ]
        return "".join(r.text for r in sorted(inside, key=lambda r: (r.y0, r.x0)))

    verif = verify_table_exact(st, _bbox_reader)
    assert verif.n_exact == 2  # the two recovered cells cross-verify against the text layer
    assert verif.n_no_witness == 1  # the deferred (bbox=None) cell
    assert verif.exact is True


# --------------------------------------------------------------------------- #
# PART B: GPU-when-free device selection + determinism firewall                #
# --------------------------------------------------------------------------- #


def test_parse_nvidia_smi_free_mb_takes_largest_and_tolerates_junk() -> None:
    assert _parse_nvidia_smi_free_mb("1024\n8123\n512\n") == 8123
    assert _parse_nvidia_smi_free_mb("") == 0
    assert _parse_nvidia_smi_free_mb("garbage\n\n77\n") == 77


def test_cpu_policy_effective_pins_are_byte_identical() -> None:
    # The DEFAULT (cpu) policy never re-keys: same fingerprint as the plain CPU pins, even live.
    producer = MineruProducer()
    pins = producer._effective_pins(live=True)
    assert pins.device == MINERU_DEVICE_CPU
    assert pins.fingerprint() == MineruPins().fingerprint()


def test_auto_gpu_policy_rekeys_when_gpu_free(monkeypatch) -> None:
    monkeypatch.setattr(mineru_producer, "select_mineru_device", lambda _mb: MINERU_DEVICE_CUDA)
    producer = MineruProducer(device_policy="auto_gpu")
    live_pins = producer._effective_pins(live=True)
    assert live_pins.device == MINERU_DEVICE_CUDA
    assert live_pins.fingerprint() != MineruPins().fingerprint()  # a GPU run RE-KEYS the store
    # The OFFLINE path never probes the GPU → stays CPU-keyed (deterministic / byte-identical).
    assert producer._effective_pins(live=False).device == MINERU_DEVICE_CPU


def test_auto_gpu_policy_falls_back_to_cpu_when_busy(monkeypatch) -> None:
    monkeypatch.setattr(mineru_producer, "select_mineru_device", lambda _mb: MINERU_DEVICE_CPU)
    producer = MineruProducer(device_policy="auto_gpu")
    assert producer._effective_pins(live=True).device == MINERU_DEVICE_CPU
