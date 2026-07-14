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
from __future__ import annotations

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
from lawvm.tools.fi_appendix_structure import (
    TextRun,
    cell_disposition_census,
    cell_status_counts,
    recover_cell_bboxes_from_runs,
    run_mineru_lane,
)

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
