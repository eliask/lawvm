"""The MinerU appendix-table CELL Disposition census (T1.2 pattern, cell family).

An ADDITIVE, honest projection over the EXISTING per-cell verify states: EVERY cell maps to a
typed :class:`~lawvm.core.source_document.disposition.Unresolved` reason. It mints ZERO positives
— no cell becomes ``Corroborated`` / ``ReferenceExact`` without an owner-ratified independence +
calibration + risk bound (an OWNER-STOP, out of scope). These tests pin:

  * TOTALITY over the CLOSED state set + a FAIL-LOUD raise on any unmapped state;
  * the exact state→Disposition table (and the calibration required_action / stratum);
  * reconciliation: ``sum(cell_disposition_census) == sum(cell_status_counts)``, each state's
    count preserved into its (distinct) census bucket;
  * the additive-flag wire contract (default byte-identical; the flag adds EXACTLY the census);
  * adversarial constructions (column-swap, reused occurrence, empty, bbox-less anywhere-match,
    scanned page) all yielding ZERO ``reference_exact`` / ``corroborated``;
  * GUARD-LIVENESS: the census run over the states the REAL verify gate
    (:func:`mineru_tables_for_page`) emits — wired, not just hand-fed strings.
"""
import json

import pytest

from lawvm.core.source_document.disposition import (
    ReferenceExact,
    Unresolved,
    UnresolvedReason,
    census_key,
)
from lawvm.ingest.llm_backends.mineru_producer import (
    CELL_EMPTY,
    CELL_NO_WITNESS,
    CELL_OWNERSHIP_CONFLICT,
    CELL_POSITION_MISMATCH,
    CELL_POSITION_VERIFIED,
    CELL_TEXT_ABSENT,
    CELL_TEXT_PRESENT_IN_REGION,
    FI_MINERU_CELL_STRATUM,
    MINERU_CELL_STATES,
    MineruCell,
    MineruTable,
    MineruTableVerification,
    cell_disposition,
    mineru_tables_for_page,
    verify_mineru_table_textlayer,
)
from lawvm.ingest.appendix_table_ir import recover_cell_bboxes_from_runs
from lawvm.tools.fi_appendix_structure import (
    DOCLING_CELL_STATES,
    TABLE_CELL_GARBLE,
    TABLE_CELL_NO_WITNESS,
    TABLE_CELL_TWO_DECODER_EXACT,
    TABLE_CELL_WITNESS_DISAGREEMENT,
    CrossWitness,
    NumericRecall,
    StatuteTableReport,
    StructuralSanity,
    StructuredCell,
    StructuredTable,
    TextRun,
    cell_disposition_census,
    cell_status_counts,
    docling_cell_disposition,
    docling_cell_disposition_census,
    docling_cell_status_counts,
    reconcile_table_witness,
    run_mineru_lane,
    table_cell_disposition_states,
    verify_table_exact,
)

# The exact, hand-audited Docling table-cell state → census_key table (a BIJECTION: the four
# geometry-lane states map to four DISTINCT ``unresolved:<reason>`` keys — no positive, no collision).
_EXPECTED_DOCLING_KEY = {
    TABLE_CELL_TWO_DECODER_EXACT: "unresolved:calibration_insufficient",
    TABLE_CELL_WITNESS_DISAGREEMENT: "unresolved:witness_disagreement",
    TABLE_CELL_GARBLE: "unresolved:content_difference",
    TABLE_CELL_NO_WITNESS: "unresolved:independent_path_unavailable",
}

# The exact, hand-audited state → census_key table this family implements (a BIJECTION: all seven
# states map to seven DISTINCT ``unresolved:<reason>`` keys — no positive, no collision).
_EXPECTED_KEY = {
    CELL_POSITION_VERIFIED: "unresolved:calibration_insufficient",
    CELL_TEXT_PRESENT_IN_REGION: "unresolved:position_unverified",
    CELL_EMPTY: "unresolved:empty_no_claim",
    CELL_OWNERSHIP_CONFLICT: "unresolved:ownership_conflict",
    CELL_POSITION_MISMATCH: "unresolved:witness_disagreement",
    CELL_TEXT_ABSENT: "unresolved:content_difference",
    CELL_NO_WITNESS: "unresolved:independent_path_unavailable",
}

# --------------------------------------------------------------------------- #
# helpers (mirrors of test_mineru_producer's constructors)                     #
# --------------------------------------------------------------------------- #
def _char_runs(text: str) -> list[TextRun]:
    runs: list[TextRun] = []
    x = 0.0
    for ch in text:
        runs.append(TextRun(text=ch, x0=x, y0=10.0, x1=x + 5.0, y1=20.0))
        x += 5.0
    return runs


def _table(*texts: str) -> MineruTable:
    return MineruTable(
        locator="finlex://x", page_num=1, table_index=0, n_rows=1, n_cols=len(texts),
        caption="",
        cells=tuple(
            MineruCell(row=0, col=i, rowspan=1, colspan=1, text=t)
            for i, t in enumerate(texts)
        ),
    )


def _states(verif: MineruTableVerification) -> list[str]:
    return [v.state for v in verif.verdicts]


# --------------------------------------------------------------------------- #
# closed / total mapping + fail-loud                                          #
# --------------------------------------------------------------------------- #
def test_every_real_cell_state_maps_to_typed_unresolved() -> None:
    # The closed set has exactly the seven states the verify gate constructs.
    assert set(MINERU_CELL_STATES) == set(_EXPECTED_KEY)
    assert len(MINERU_CELL_STATES) == 7
    for state in MINERU_CELL_STATES:
        disp = cell_disposition(state)
        # NO positive is ever minted: every cell is a typed Unresolved. (There is no local
        # Corroborated type at all — task #23 — so a non-ReferenceExact is necessarily Unresolved.)
        assert isinstance(disp, Unresolved)
        assert not isinstance(disp, ReferenceExact)
        assert isinstance(disp.reason, UnresolvedReason)
        assert census_key(disp) == _EXPECTED_KEY[state]


def test_unknown_state_fails_loud_never_defaults() -> None:
    for bogus in ("cell_bogus", "", "corroborated", "cell_position_verified "):
        with pytest.raises(ValueError):
            cell_disposition(bogus)


def test_position_verified_carries_calibration_action_not_corroborated() -> None:
    # Two same-document producers agree in position, but there is NO calibrated risk bound → it is
    # honestly Unresolved(CALIBRATION_INSUFFICIENT), carrying the stratum a bound must be measured
    # over. It is NOT Corroborated (the cold-start rule) — the mission forbids an uncalibrated
    # positive. (Graduating it to Corroborated would be an OWNER-STOP.)
    disp = cell_disposition(CELL_POSITION_VERIFIED)
    assert isinstance(disp, Unresolved)
    assert disp.reason is UnresolvedReason.CALIBRATION_INSUFFICIENT
    assert disp.required_action == (
        f"calibrate:mineru×pdfium_position_content@{FI_MINERU_CELL_STRATUM}"
    )
    assert FI_MINERU_CELL_STRATUM == "fi_born_digital_appendix_cells_v1"


# --------------------------------------------------------------------------- #
# reconciliation + zero-positive                                              #
# --------------------------------------------------------------------------- #
def test_census_reconciles_with_status_counts_and_preserves_each_count() -> None:
    # A deliberately lopsided multiset of every state.
    states: list[str] = []
    for mult, state in enumerate(MINERU_CELL_STATES, start=1):
        states.extend([state] * mult)  # 1,2,3,4,5,6,7 → 28 cells
    status = cell_status_counts(states)
    census = cell_disposition_census(states)

    assert sum(census.values()) == sum(status.values()) == len(states) == 28
    # BIJECTION: each raw state's count lands intact in its (distinct) census bucket.
    for state, count in status.items():
        assert census[_EXPECTED_KEY[state]] == count
    assert len(census) == len(status) == 7


def test_census_mints_zero_positive_over_full_state_set() -> None:
    census = cell_disposition_census(list(MINERU_CELL_STATES))
    assert census.get("corroborated", 0) == 0
    assert census.get("reference_exact", 0) == 0
    assert all(k.startswith("unresolved:") for k in census)


def test_empty_states_give_empty_census() -> None:
    assert cell_status_counts([]) == {}
    assert cell_disposition_census([]) == {}


# --------------------------------------------------------------------------- #
# adversarial: real states from the verify gate → still ZERO positives         #
# --------------------------------------------------------------------------- #
def _column_swap_verif() -> MineruTableVerification:
    runs = _char_runs("Alpha Beta")
    beta_bbox = recover_cell_bboxes_from_runs([(0, 0, "Beta")], runs)[(0, 0)]
    return verify_mineru_table_textlayer(
        _table("Alpha"), "Alpha Beta", runs=runs, bbox_by_origin={(0, 0): beta_bbox}
    )


def _reused_occurrence_verif() -> MineruTableVerification:
    # Two bbox-less cells both claim the single "SHARED" occurrence → ownership conflict.
    return verify_mineru_table_textlayer(_table("SHARED", "SHARED"), "prefix SHARED suffix")


def _empty_cell_verif() -> MineruTableVerification:
    return verify_mineru_table_textlayer(_table("", "13"), "row 13 here")


def _bbox_less_anywhere_verif() -> MineruTableVerification:
    return verify_mineru_table_textlayer(
        _table("PIELINEN 62 TÖRÖKARI", "04.411"),
        "nimi PIELINEN 62 TÖRÖKARI 04.411 7025631",
    )


def _scanned_page_verif() -> MineruTableVerification:
    # No born-digital tokens and no runs → every cell no_witness (the independent leg is absent).
    return verify_mineru_table_textlayer(_table("value", "42"), "   ")


def test_adversarial_constructions_never_mint_a_positive() -> None:
    verifs = {
        "column_swap": _column_swap_verif(),
        "reused_occurrence": _reused_occurrence_verif(),
        "empty_cell": _empty_cell_verif(),
        "bbox_less_anywhere": _bbox_less_anywhere_verif(),
        "scanned_page": _scanned_page_verif(),
    }
    # The specific hostile state each construction must have produced (guards against the
    # construction silently drifting to a benign state and passing vacuously).
    assert CELL_POSITION_MISMATCH in _states(verifs["column_swap"])
    assert CELL_OWNERSHIP_CONFLICT in _states(verifs["reused_occurrence"])
    assert CELL_EMPTY in _states(verifs["empty_cell"])
    assert CELL_TEXT_PRESENT_IN_REGION in _states(verifs["bbox_less_anywhere"])
    assert _states(verifs["scanned_page"]) == [CELL_NO_WITNESS, CELL_NO_WITNESS]

    for name, verif in verifs.items():
        census = cell_disposition_census(_states(verif))
        assert census.get("corroborated", 0) == 0, name
        assert census.get("reference_exact", 0) == 0, name
        # No auto-benign: every witnessed cell is a TYPED unresolved reason, never dropped.
        assert sum(census.values()) == verif.n_cells, name


# --------------------------------------------------------------------------- #
# GUARD-LIVENESS: census over the states the REAL per-page verify gate emits    #
# --------------------------------------------------------------------------- #
def test_guard_liveness_census_over_real_verify_gate_states() -> None:
    # Drive the SAME per-page function run_mineru_lane calls in its inner loop, with real runs so
    # cells position-verify (and, on the second table, a column-swap → mismatch). Then census the
    # verdicts the production gate actually produced — proving the mapping is wired, not unit-only.
    content_list = [
        {"type": "text", "text": "heading", "bbox": [0, 0, 1, 1], "page_idx": 0},
        {
            "type": "table",
            "table_body": "<table><tr><td>ESIMERKKI 5</td><td>04.411</td></tr></table>",
            "table_caption": ["Liite 3"], "table_footnote": [],
            "bbox": [92, 161, 892, 806], "page_idx": 0,
        },
    ]
    region = "otsikko ESIMERKKI 5 04.411 loppu"
    runs = _char_runs(region)
    _structured, verifications, _routes, _deferred, _rec = mineru_tables_for_page(
        content_list, region, locator="finlex://x", runs=runs
    )
    real_states = [v.state for verif in verifications for v in verif.verdicts]
    assert CELL_POSITION_VERIFIED in real_states  # the gate really graduated a cell to this state

    status = cell_status_counts(real_states)
    census = cell_disposition_census(real_states)
    assert sum(census.values()) == sum(status.values()) == len(real_states) > 0
    # Even a position-VERIFIED cell is Unresolved(CALIBRATION_INSUFFICIENT) here — NOT a positive.
    assert census.get("corroborated", 0) == 0
    assert census.get("reference_exact", 0) == 0
    assert census["unresolved:calibration_insufficient"] == status[CELL_POSITION_VERIFIED]


# --------------------------------------------------------------------------- #
# run_mineru_lane wire contract: default byte-identical; the flag is additive   #
# --------------------------------------------------------------------------- #
def _lane(tmp_path, *, census: bool) -> dict:
    # locators=[] → no Farchive is opened; the summary-key wiring is exercised offline.
    return run_mineru_lane(
        [],
        finlex_path=str(tmp_path / "unused.farchive"),
        store_path=str(tmp_path / "mineru.farchive"),
        disposition_census=census,
    )


def test_run_mineru_lane_default_wire_is_byte_identical(tmp_path) -> None:
    default = _lane(tmp_path, census=False)
    # The additive keys NEVER appear without the flag.
    assert "cell_disposition_census" not in default
    assert "cell_status_counts" not in default
    # The pre-existing summary shape is untouched.
    assert set(default) == {
        "pages_with_mineru", "tables", "n_self_verified", "bbox_recovery"
    }


def test_run_mineru_lane_flag_adds_exactly_the_census_keys(tmp_path) -> None:
    default = _lane(tmp_path, census=False)
    flagged = _lane(tmp_path, census=True)

    added = set(flagged) - set(default)
    assert added == {"cell_disposition_census", "cell_status_counts"}
    # Every SHARED key is byte-identical (the default wire output is unperturbed).
    for key in default:
        assert json.dumps(flagged[key], sort_keys=True) == json.dumps(
            default[key], sort_keys=True
        )
    # The additive census is present and (empty corpus) trivially mints no positive.
    assert flagged["cell_disposition_census"].get("corroborated", 0) == 0
    assert flagged["cell_disposition_census"].get("reference_exact", 0) == 0


# --------------------------------------------------------------------------- #
# DOCLING (geometry) lane cell Disposition census — the x-band-reconciled tail   #
# --------------------------------------------------------------------------- #
def test_every_docling_cell_state_maps_to_typed_unresolved() -> None:
    # The closed set has exactly the four geometry-lane states, each a DISTINCT typed Unresolved.
    assert set(DOCLING_CELL_STATES) == set(_EXPECTED_DOCLING_KEY)
    assert len(DOCLING_CELL_STATES) == 4
    for state in DOCLING_CELL_STATES:
        disp = docling_cell_disposition(state)
        # NO positive is ever minted: an appendix cell has no independent reference (no XML op-gold)
        # so it can never be ReferenceExact, and there is no local Corroborated type (#23).
        assert isinstance(disp, Unresolved)
        assert not isinstance(disp, ReferenceExact)
        assert isinstance(disp.reason, UnresolvedReason)
        assert census_key(disp) == _EXPECTED_DOCLING_KEY[state]


def test_docling_unknown_state_fails_loud_never_defaults() -> None:
    for bogus in ("table_cell_bogus", "", "reference_exact", "corroborated"):
        with pytest.raises(ValueError):
            docling_cell_disposition(bogus)


def _wrapped_tail_table() -> StructuredTable:
    # A 2-col row whose col0 LABEL wraps to a second physical line; the wrapped tail's glyphs get
    # drawn under col1's bbox (the dominant ~8% STRUCTURAL appendix failure), so a plain per-cell
    # bbox read of col0 comes back EMPTY.
    return StructuredTable(
        locator="finlex://sd/2003/917/fin/media/x.pdf", page_num=1, table_index=0,
        n_rows=1, n_cols=2, caption="",
        cells=(
            StructuredCell(0, 0, "Sähkön kulutus", is_header=False, bbox=(0.0, 0.0, 10.0, 10.0)),
            StructuredCell(0, 1, "1,2", is_header=False, bbox=(10.0, 0.0, 20.0, 10.0)),
        ),
    )


def _per_bbox_under_read(bb: tuple[float, float, float, float]) -> str:
    # col0 under-reads EMPTY (wrapped tail drawn under col1); col1 reads its value fine.
    return "" if bb[0] < 10 else "1,2"


def test_xband_reconciliation_moves_wrap_cell_from_disagreement_to_settled() -> None:
    # THE BEFORE/AFTER OF THE GEOMETRY UNLOCK, in disposition terms. WITHOUT reconciliation col0's
    # per-bbox witness is empty → a witness_disagreement divergence (a FALSE mis-assignment).
    # WITH the x-band reconciliation the col0 chars ("Sähkön" line 1, "kulutus" wrapped tail — both
    # centred in col0's x-band) are reassigned to col0, so it verifies exactly → a settled
    # two-decoder candidate. NO positive is minted on either side.
    table = _wrapped_tail_table()
    runs = [
        TextRun("Sähkön", x0=1.0, y0=0.0, x1=9.0, y1=4.0),   # col0, top line
        TextRun("kulutus", x0=1.0, y0=5.0, x1=9.0, y1=9.0),  # col0, wrapped tail
        TextRun("1,2", x0=11.0, y0=0.0, x1=19.0, y1=4.0),    # col1
    ]

    # BEFORE — plain per-bbox witness (no geometry reconciliation).
    before = verify_table_exact(table, lambda _pn, bb: _per_bbox_under_read(bb))
    before_states = table_cell_disposition_states(table, before)
    before_census = docling_cell_disposition_census(before_states)
    assert before_census.get("unresolved:witness_disagreement", 0) == 1  # col0 mis-assigned
    assert before_census.get("unresolved:calibration_insufficient", 0) == 1  # col1 exact

    # AFTER — the x-band-reconciled witness (re-uniting the wrapped tail to col0).
    recon = reconcile_table_witness(table, runs, _per_bbox_under_read)
    assert recon[(0, 0)] == "Sähkön\nkulutus"  # rescued from the column x-band
    after = verify_table_exact(
        table, lambda _pn, bb: recon[(0, 0) if bb[0] < 10 else (0, 1)]
    )
    after_states = table_cell_disposition_states(table, after)
    after_census = docling_cell_disposition_census(after_states)
    assert after_census.get("unresolved:witness_disagreement", 0) == 0  # mis-assignment repaired
    assert after_census.get("unresolved:calibration_insufficient", 0) == 2  # both cells settled

    # DISCIPLINE (both sides): ZERO positives, a fully typed Unresolved tail, sum reconciles.
    for census in (before_census, after_census):
        assert census.get("reference_exact", 0) == 0
        assert census.get("corroborated", 0) == 0
        assert all(k.startswith("unresolved:") for k in census)
        assert sum(census.values()) == len(table.cells) == 2
    # The improvement is exactly ONE wrap-continuation mis-assignment reconciled (no over-claim).
    assert before_states.count(TABLE_CELL_WITNESS_DISAGREEMENT) == 1
    assert after_states.count(TABLE_CELL_WITNESS_DISAGREEMENT) == 0
    assert after_states.count(TABLE_CELL_TWO_DECODER_EXACT) == 2


def test_docling_census_reconciles_with_status_counts_over_all_states() -> None:
    # A lopsided multiset of every geometry-lane state → the census preserves each count into its
    # DISTINCT bucket and reconciles with the raw status tally (a true bijection, no collision).
    states: list[str] = []
    for mult, state in enumerate(DOCLING_CELL_STATES, start=1):
        states.extend([state] * mult)  # 1,2,3,4 → 10 cells
    status = docling_cell_status_counts(states)
    census = docling_cell_disposition_census(states)
    assert sum(census.values()) == sum(status.values()) == len(states) == 10
    for state, count in status.items():
        assert census[_EXPECTED_DOCLING_KEY[state]] == count
    assert len(census) == len(status) == 4
    assert census.get("reference_exact", 0) == 0
    assert census.get("corroborated", 0) == 0


def test_wire2_structural_disagreement_types_every_cell_disagreement_not_exact() -> None:
    # A topology-wrong (dual-merge) table: even though its per-cell content read would be exact,
    # the Wire-2 gate types EVERY cell witness_disagreement — a topology-wrong cell must NOT
    # graduate settled on content (the axes stay separate: topology ≠ content).
    table = _wrapped_tail_table()
    verif = verify_table_exact(table, lambda _pn, bb: {True: "Sähkön kulutus", False: "1,2"}[bb[0] < 10])
    exact_states = table_cell_disposition_states(table, verif, structural_disagreement=False)
    assert exact_states == [TABLE_CELL_TWO_DECODER_EXACT, TABLE_CELL_TWO_DECODER_EXACT]
    gated_states = table_cell_disposition_states(table, verif, structural_disagreement=True)
    assert gated_states == [TABLE_CELL_WITNESS_DISAGREEMENT, TABLE_CELL_WITNESS_DISAGREEMENT]
    census = docling_cell_disposition_census(gated_states)
    assert census == {"unresolved:witness_disagreement": 2}


def test_report_cell_disposition_census_aggregates_and_appears_in_json() -> None:
    # The report-level census flattens the per-table projection and surfaces in to_jsonable — an
    # honest, mostly-Unresolved tail with ZERO positives (a no-witness cell + a settled cell).
    table = StructuredTable(
        locator="finlex://x", page_num=1, table_index=0, n_rows=1, n_cols=2, caption="",
        cells=(
            StructuredCell(0, 0, "settled", is_header=False, bbox=(0.0, 0.0, 10.0, 10.0)),
            StructuredCell(0, 1, "nobbox", is_header=False, bbox=None),  # no cross-witness leg
        ),
    )
    verif = verify_table_exact(table, lambda _pn, _bb: "settled")
    sanity = StructuralSanity(
        rectangular=True, header_row_found=False, dual_table_merge_suspected=False,
        repeated_header_labels=(), n_bbox_cells=1, n_cells=2, detail="",
    )
    report = StatuteTableReport(
        locator="finlex://x", artifact_digest="0" * 64, n_pages=1,
        mean_text_chars_per_page=500.0, tables=(table,), sanities=(sanity,),
        numeric=NumericRecall(0, 0, ()), crosswitness=CrossWitness(0, 0, 0, (), ()),
        verifications=(verif,),
    )
    census = report.cell_disposition_census()
    assert census == {
        "unresolved:calibration_insufficient": 1,   # the settled two-decoder cell
        "unresolved:independent_path_unavailable": 1,  # the bbox-less no-witness cell
    }
    assert census.get("reference_exact", 0) == 0
    assert census.get("corroborated", 0) == 0
    js = report.to_jsonable()
    assert js["cell_disposition_census"] == census
