"""Production-path witnesses for Estonia benchmark boundary failures."""

import csv
import json
from types import SimpleNamespace

from lawvm.tools import ee_bench


def test_score_pair_retains_typed_failure_and_csv_projection(monkeypatch, tmp_path) -> None:
    def _broken_fetch(_oracle_id: str, archive=None):
        raise RuntimeError("oracle fetch unavailable")

    monkeypatch.setattr(ee_bench, "fetch_rt_xml", _broken_fetch)
    result = ee_bench._score_one_pair("g1", "base1", "oracle1", "title", None)

    assert result.failure is not None
    assert result.failure.rule_id == "lawvm_ee_bench_score_failed"
    assert result.failure.stage == "score_pair"
    assert "oracle fetch unavailable" in result.failure.detail

    monkeypatch.setattr(ee_bench, "_BENCH_DIR", tmp_path)
    monkeypatch.setattr(ee_bench, "_HISTORY_CSV", tmp_path / "history.csv")
    ee_bench._save_results([result], "failure-run")

    row = next(csv.DictReader((tmp_path / "failure-run.csv").open()))
    assert row["failure_rule"] == "lawvm_ee_bench_score_failed"
    assert row["failure_stage"] == "score_pair"
    assert "oracle fetch unavailable" in row["failure_detail"]


def test_single_statute_archive_failure_is_emitted(monkeypatch, tmp_path, capsys) -> None:
    db_path = tmp_path / "archive.farchive"
    db_path.touch()
    corpus_path = tmp_path / "pairs.csv"
    with corpus_path.open("w", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=["grupi_id", "base_id", "oracle_id"])
        writer.writeheader()
        writer.writerow({"grupi_id": "g1", "base_id": "base1", "oracle_id": "oracle1"})

    monkeypatch.setattr(
        ee_bench,
        "open_rt_archive",
        lambda *_args, **_kwargs: (_ for _ in ()).throw(RuntimeError("archive locked")),
    )
    monkeypatch.setattr(
        ee_bench,
        "_score_one_pair",
        lambda *_args: ee_bench._BenchResult(
            grupi_id="g1",
            base_id="base1",
            oracle_id="oracle1",
            title="",
            n_ops=0,
            n_divs=0,
            sec_match=0.0,
            r_secs=0,
            o_secs=0,
            bench_status="EXC:archive",
        ),
    )

    ee_bench._run_single_statute(
        "g1",
        SimpleNamespace(db=str(db_path), ee_corpus=str(corpus_path)),
    )

    payload = json.loads(capsys.readouterr().err)
    assert payload["rule_id"] == "lawvm_ee_bench_archive_open_failed"
    assert payload["stage"] == "open_archive"
    assert "archive locked" in payload["detail"]


def test_ee_bench_failure_witness_is_bounded() -> None:
    failure = ee_bench.EEBenchFailure("g" * 500, "s" * 200, "d" * 500)

    assert len(failure.grupi_id) == 200
    assert len(failure.stage) == 120
    assert len(failure.detail) == 400
    assert failure.to_dict()["rule_id"] == "lawvm_ee_bench_failure"
