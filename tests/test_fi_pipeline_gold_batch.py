"""Tests for the observation-only FI pipeline gold batch account."""
from datetime import UTC, datetime
import io
import json
from pathlib import Path

import pytest

from lawvm.core.pipeline_capture import AmendmentCapture, CaptureStore
from lawvm.tools import fi_pipeline_gold_batch as gold_batch
from lawvm.tools.fi_pipeline_gold_batch import (
    GoldBatchDiagnostic,
    run_batch,
    write_jsonl,
)
from lawvm.finland.citation_routing import _johtolause_references_parent
from lawvm.finland.johtolause import extract_legal_ops
from lawvm.finland.kumotaan import _extract_kumotaan_section_refs
from lawvm.finland.metadata import get_johtolause

_TEST_FIXED_NOW = datetime(2026, 8, 20, 14, 30, 45, 123456, tzinfo=UTC)
def _test_fixed_clock():
    return _TEST_FIXED_NOW


def _store(path: Path, *captures: AmendmentCapture) -> None:
    store = CaptureStore(str(path), clock=_test_fixed_clock)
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


def test_source_loader_failure_is_retained_as_infrastructure_row(tmp_path: Path) -> None:
    db_path = tmp_path / "pipeline_gold.db"
    _store(db_path, _capture("2017/794"))

    def _fail(_sid: str) -> bytes:
        raise OSError("source unavailable")

    report = run_batch(db_path, source_loader=_fail)

    preamble = next(
        result
        for result in report.results
        if result.check == "johtolause_extraction"
    )
    assert preamble.status == "infrastructure_error"
    assert preamble.reason_code == "source_loader_error"
    assert "fi_pipeline_gold_batch.source_loader" in preamble.detail
    assert "source unavailable" in preamble.detail


def test_source_store_failure_is_typed_at_cli_access_boundary(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def _fail(**_kwargs):
        raise OSError("corpus store unavailable")

    monkeypatch.setattr(gold_batch, "get_corpus_store", _fail)

    loader, status, detail, store = gold_batch._default_source_access()

    assert loader is None
    assert status == "typed_unavailable"
    assert store is None
    assert "fi_pipeline_gold_batch.source_store" in detail
    assert "corpus store unavailable" in detail


def test_non_grammar_capture_is_typed_unavailable_for_peg_check(tmp_path: Path) -> None:
    db_path = tmp_path / "pipeline_gold.db"
    capture = AmendmentCapture(
        statute_id="1958/370",
        amendment_id="2017/794",
        preamble_raw="Muutetaan 1 §.",
        preamble_normalized="Muutetaan 1 §.",
        peg_ops=[],
        extraction_path="title_fallback",
    )
    _store(db_path, capture)

    report = run_batch(db_path, source_loader=lambda _sid: None)

    peg = next(
        result
        for result in report.results
        if result.check == "peg_ops_count_and_actions"
    )
    assert peg.status == "typed_unavailable"
    assert peg.reason_code == "not_applicable"


def test_non_grammar_capture_is_not_reinterpreted_by_repeal_check(
    tmp_path: Path,
) -> None:
    """Legacy fallback payloads stay outside the grammar-only repeal check."""
    db_path = tmp_path / "pipeline_gold.db"
    capture = AmendmentCapture(
        statute_id="1958/370",
        amendment_id="2017/794",
        preamble_raw="Kumotaan 8 §.",
        preamble_normalized="Kumotaan 8 §.",
        peg_ops=[{"action": "REPEAL", "section": "8"}],
        extraction_path="title_fallback",
    )
    _store(db_path, capture)

    report = run_batch(db_path, source_loader=lambda _sid: None)

    repeal = next(
        result
        for result in report.results
        if result.check == "kumotaan_refs_overlap_peg_repeal_sections"
    )
    assert repeal.status == "typed_unavailable"
    assert repeal.reason_code == "not_applicable"


def test_historical_preamble_override_is_a_typed_observation(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    db_path = tmp_path / "pipeline_gold.db"
    capture = AmendmentCapture(
        statute_id="1734/3-000",
        amendment_id="1929/237",
        preamble_raw="legacy-last-formula-block",
        extraction_path="title_fallback",
    )
    _store(db_path, capture)
    expected = gold_batch._HISTORICAL_PREAMBLE_OVERRIDES[
        (capture.statute_id, capture.amendment_id)
    ]
    monkeypatch.setattr(gold_batch, "get_johtolause", lambda _source: expected)

    report = run_batch(db_path, source_loader=lambda _sid: b"source")

    result = next(
        result
        for result in report.results
        if result.check == "johtolause_extraction"
    )
    assert result.status == "pass"
    assert result.reason_code == "historical_capture_override"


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


def test_synthetic_saved_run_matches_historical_pure_check_contract(tmp_path: Path) -> None:
    """The batch rows match the predecessor checks on one saved capture population.

    This is a differential qualification of the runner against the existing pure
    owners, not a new check implementation and not a claim about the unavailable
    tracked corpus capture database.
    """
    first_preamble = "Muutetaan 1 §."
    second_preamble = "Kumotaan 5 §."
    first = AmendmentCapture(
        statute_id="1958/370",
        amendment_id="2017/794",
        preamble_raw=first_preamble,
        preamble_normalized=first_preamble,
        peg_ops=[{"action": "replace", "target": "section:1"}],
        extraction_path="grammar",
        citation_match=True,
    )
    second = AmendmentCapture(
        statute_id="1958/370",
        amendment_id="2017/1000",
        preamble_raw=second_preamble,
        preamble_normalized=second_preamble,
        peg_ops=[{"action": "repeal", "target": "section:5"}],
        extraction_path="grammar",
        citation_match=True,
    )
    db_path = tmp_path / "saved" / "pipeline_gold.db"
    _store(db_path, second, first)

    def source_for(amendment_id: str) -> bytes:
        preamble = {
            "2017/794": first_preamble,
            "2017/1000": second_preamble,
        }[amendment_id]
        return (
            '<akomaNtoso xmlns="http://docs.oasis-open.org/legaldocml/ns/akn/3.0">'
            "<act><preamble><formula name=\"enactingClause\"><p>"
            + preamble
            + "</p></formula></preamble><body /></act></akomaNtoso>"
        ).encode("utf-8")

    report = run_batch(db_path, source_loader=source_for)
    result_rows = {
        (result.case_id, result.check): (result.status, result.reason_code)
        for result in report.results
    }

    for capture in (first, second):
        source = source_for(capture.amendment_id)
        case_id = f"{capture.statute_id}/{capture.amendment_id}"
        assert get_johtolause(source) == capture.preamble_raw
        assert tuple(
            (operation.action.value, str(operation.target))
            for operation in extract_legal_ops(capture.preamble_normalized)
        ) == tuple((item["action"], item["target"]) for item in capture.peg_ops)
        assert _johtolause_references_parent(
            capture.preamble_raw, capture.statute_id
        ) == capture.citation_match

        if capture is first:
            expected_repeal = ("typed_unavailable", "not_applicable")
        else:
            assert set(_extract_kumotaan_section_refs(capture.preamble_raw)) == {"5"}
            expected_repeal = ("pass", "conservative_overlap_or_empty")
        assert result_rows[(case_id, "kumotaan_refs_overlap_peg_repeal_sections")] == expected_repeal
        assert result_rows[(case_id, "johtolause_extraction")] == ("pass", "exact_match")
        assert result_rows[(case_id, "peg_ops_count_and_actions")] == ("pass", "exact_match")
        assert result_rows[(case_id, "citation_match")] == ("pass", "exact_match")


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
