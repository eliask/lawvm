"""Tests for the observation-only FI pipeline gold batch account."""
from __future__ import annotations

import io
import json
from pathlib import Path

import pytest

from lawvm.core.pipeline_capture import AmendmentCapture, CaptureStore
from lawvm.tools.fi_pipeline_gold_batch import (
    GoldBatchDiagnostic,
    run_batch,
    write_jsonl,
)


def _store(path: Path, *captures: AmendmentCapture) -> None:
    store = CaptureStore(str(path))
    store.save_batch(list(captures))


def _capture(amendment_id: str, *, citation_match: bool = True) -> AmendmentCapture:
    return AmendmentCapture(
        statute_id="1958/370",
        amendment_id=amendment_id,
        preamble_raw="",
        preamble_normalized="",
        peg_ops=[],
        extraction_path="grammar",
        citation_match=citation_match,
    )


def test_missing_capture_db_is_typed_and_does_not_materialize_empty_store(
    tmp_path: Path,
) -> None:
    db_path = tmp_path / "missing" / "pipeline_gold.db"

    report = run_batch(db_path, source_loader=lambda _sid: None)

    assert report.availability.status == "typed_unavailable"
    assert report.population.status == "typed_unavailable"
    assert report.results == ()
    assert not db_path.exists()
    assert report.summary_json()["authority"] == "observation_only"


def test_bounded_run_accounts_for_population_and_exact_witnesses(tmp_path: Path) -> None:
    db_path = tmp_path / "pipeline_gold.db"
    first = _capture("2017/794")
    second = _capture("2017/1000")
    _store(db_path, second, first)

    report = run_batch(
        db_path,
        source_loader=lambda _sid: None,
        limit=1,
    )

    assert report.population.total_cases == 2
    assert report.population.selected_case_ids == ("1958/370/2017/794",)
    assert report.population.not_selected_case_ids == ("1958/370/2017/1000",)
    assert len(report.results) == 4
    assert {result.witness_id for result in report.results} == {
        "1958/370/2017/794::johtolause_extraction",
        "1958/370/2017/794::peg_ops_count_and_actions",
        "1958/370/2017/794::citation_match",
        "1958/370/2017/794::kumotaan_refs_overlap_peg_repeal_sections",
    }
    assert report.status_counts["typed_unavailable"] == 2
    assert report.status_counts["pass"] == 2


def test_source_missing_is_a_result_not_a_pytest_skip(tmp_path: Path) -> None:
    db_path = tmp_path / "pipeline_gold.db"
    _store(db_path, _capture("2017/794"))

    report = run_batch(db_path, source_loader=lambda _sid: None)

    preamble = next(
        result
        for result in report.results
        if result.check == "johtolause_extraction"
    )
    assert preamble.status == "typed_unavailable"
    assert preamble.reason_code == "source_missing"
    assert report.status_counts["pass"] == 2


def test_selected_case_drives_real_metadata_extractor(tmp_path: Path) -> None:
    """The batch seam reaches the canonical XML extractor, not a fake skip lane."""
    preamble = "Muutetaan 1 §."
    source = (
        '<akomaNtoso xmlns="http://docs.oasis-open.org/legaldocml/ns/akn/3.0">'
        "<act><preamble><formula name=\"enactingClause\"><p>"
        + preamble
        + "</p></formula></preamble><body /></act></akomaNtoso>"
    ).encode("utf-8")
    db_path = tmp_path / "pipeline_gold.db"
    capture = AmendmentCapture(
        statute_id="1958/370",
        amendment_id="2017/794",
        preamble_raw=preamble,
        preamble_normalized="",
        peg_ops=[],
        extraction_path="title_fallback",
        citation_match=True,
    )
    _store(db_path, capture)

    report = run_batch(db_path, source_loader=lambda _sid: source)

    preamble_result = next(
        result
        for result in report.results
        if result.check == "johtolause_extraction"
    )
    assert preamble_result.status == "pass"
    assert preamble_result.reason_code == "exact_match"


def test_exact_case_selector_is_strict_and_jsonl_preserves_receipt(tmp_path: Path) -> None:
    db_path = tmp_path / "pipeline_gold.db"
    _store(db_path, _capture("2017/794"), _capture("2017/1000"))

    report = run_batch(
        db_path,
        source_loader=lambda _sid: None,
        case_id="1958/370/2017/1000",
    )
    output = io.StringIO()
    write_jsonl(report, output)
    rows = [json.loads(line) for line in output.getvalue().splitlines()]

    assert rows[0]["record_type"] == "batch_summary"
    assert rows[0]["population"]["total_cases"] == 2
    assert rows[0]["population"]["not_selected_case_ids"] == [
        "1958/370/2017/794"
    ]
    assert all(row["record_type"] == "case_result" for row in rows[1:])
    assert all(row["case_id"] == "1958/370/2017/1000" for row in rows[1:])
    assert all(row["authority"] == "observation_only" for row in rows)

    with pytest.raises(GoldBatchDiagnostic, match="exact case selector"):
        run_batch(
            db_path,
            source_loader=lambda _sid: None,
            case_id="1958/370/2017/does-not-exist",
        )


def test_capture_shape_and_case_check_failures_are_typed(tmp_path: Path) -> None:
    db_path = tmp_path / "pipeline_gold.db"
    malformed = _capture("2017/794")
    malformed.peg_ops.append({"action": "repeal", "target": 7})
    _store(db_path, malformed)

    report = run_batch(db_path, source_loader=lambda _sid: None)

    peg = next(result for result in report.results if result.check == "peg_ops_count_and_actions")
    assert peg.status == "infrastructure_error"
    assert peg.reason_code == "case_check_boundary"
    assert "fi_pipeline_gold_batch.capture_shape" in peg.detail
