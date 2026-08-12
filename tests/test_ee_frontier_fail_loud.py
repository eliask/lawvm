"""Production-path witnesses for Estonia frontier enrichment failures."""

import csv
from types import SimpleNamespace

from lawvm.tools import ee_frontier


def _write_run(path) -> None:
    fields = [
        "grupi_id",
        "base_id",
        "oracle_id",
        "title",
        "n_ops",
        "n_divs",
        "sec_match",
        "r_secs",
        "o_secs",
        "bench_status",
        "comparison_class",
        "source_basis",
        "core_benchmark",
        "adjudicated_residual_count",
        "matched_current_residual_count",
        "adjudicated_bucket_counts",
        "unknown_current_residual_count",
        "open_current_divergence_count",
    ]
    with path.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=fields)
        writer.writeheader()
        writer.writerow(
            {
                "grupi_id": "g1",
                "base_id": "base1",
                "oracle_id": "oracle1",
                "title": "Pair",
                "n_ops": "1",
                "n_divs": "0",
                "sec_match": "1.0",
                "r_secs": "1",
                "o_secs": "1",
                "bench_status": "OK",
                "core_benchmark": "1",
            }
        )


def test_frontier_retains_archive_open_failure(tmp_path, monkeypatch) -> None:
    run_path = tmp_path / "run.csv"
    _write_run(run_path)
    monkeypatch.setattr(
        ee_frontier,
        "open_rt_archive",
        lambda **_kwargs: (_ for _ in ()).throw(RuntimeError("archive unavailable")),
    )

    payload = ee_frontier.build_frontier_payload(str(run_path))

    assert payload["failures"][0]["rule_id"] == "lawvm_ee_frontier_archive_open_failed"
    assert payload["failures"][0]["stage"] == "open_archive"
    assert "archive unavailable" in payload["failures"][0]["detail"]


def test_frontier_retains_source_basis_failure(tmp_path, monkeypatch) -> None:
    run_path = tmp_path / "run.csv"
    _write_run(run_path)
    archive = SimpleNamespace(close=lambda: None)
    monkeypatch.setattr(ee_frontier, "open_rt_archive", lambda **_kwargs: archive)
    monkeypatch.setattr(
        ee_frontier,
        "fetch_rt_xml",
        lambda *_args, **_kwargs: (_ for _ in ()).throw(RuntimeError("pair unavailable")),
    )

    payload = ee_frontier.build_frontier_payload(str(run_path))

    assert payload["failures"][0]["rule_id"] == "lawvm_ee_frontier_source_basis_failed"
    assert payload["failures"][0]["stage"] == "resolve_source_basis"
    assert "pair unavailable" in payload["failures"][0]["detail"]


def test_ee_frontier_failure_witness_is_bounded() -> None:
    failure = ee_frontier.EEFrontierFailure("r" * 500, "s" * 200, "d" * 500)

    assert len(failure.row_id) == 200
    assert len(failure.stage) == 120
    assert len(failure.detail) == 400
    assert failure.to_dict()["rule_id"] == "lawvm_ee_frontier_failure"
