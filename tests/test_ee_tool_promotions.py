import csv
import runpy
import sys
from argparse import Namespace
from pathlib import Path
from types import SimpleNamespace

import pytest

from lawvm.tools import (
    bench_regression_guard,
    cli,
    ee_bench,
    ee_chain_quality,
    ee_corpus,
    ee_pair_status,
    ops,
)

def test_cli_parser_accepts_promoted_ee_tools() -> None:
    parser = cli._build_parser()

    args = parser.parse_args(["ee-chain-quality", "162951"])
    assert args.command == "ee-chain-quality"
    assert args.grupi_ids == ["162951"]

    args = parser.parse_args(
        ["ee-pair-status", "--base-id", "193936", "--oracle-id", "13336397", "--json"]
    )
    assert args.command == "ee-pair-status"
    assert args.base_id == "193936"
    assert args.oracle_id == "13336397"
    assert args.json is True

    args = parser.parse_args(["ee-corpus", "acquire", "--phase", "1", "--parts", "2"])
    assert args.command == "ee-corpus"
    assert args.ee_corpus_command == "acquire"
    assert args.phase == 1
    assert args.parts == "2"

    args = parser.parse_args(["ee-corpus", "curate", "--laws-only"])
    assert args.command == "ee-corpus"
    assert args.ee_corpus_command == "curate"
    assert args.laws_only is True

    args = parser.parse_args(["ee-corpus", "replayable", "--laws-only"])
    assert args.command == "ee-corpus"
    assert args.ee_corpus_command == "replayable"
    assert args.laws_only is True

    args = parser.parse_args(["ee-corpus", "current"])
    assert args.command == "ee-corpus"
    assert args.ee_corpus_command == "current"
    assert args.laws_only is False

    args = parser.parse_args(["bench", "-j", "ee"])
    assert args.command == "bench"
    assert args.jurisdiction == "ee"
    assert args.include_decrees is True
    assert args.ee_corpus is None

    args = parser.parse_args(["bench", "-j", "ee", "--laws-only"])
    assert args.include_decrees is False

    args = parser.parse_args(
        ["ops", "-j", "ee", "102032022002", "--oracle-id", "125082023003", "--json"]
    )
    assert args.command == "ops"
    assert args.jurisdiction == "ee"
    assert args.statute_id == "102032022002"
    assert args.oracle_id == "125082023003"
    assert args.json is True

    args = parser.parse_args(
        ["explain", "-j", "ee", "102032022002", "--oracle-id", "125082023003", "--json"]
    )
    assert args.command == "explain"
    assert args.jurisdiction == "ee"
    assert args.statute_id == "102032022002"
    assert args.oracle_id == "125082023003"
    assert args.json is True

    args = parser.parse_args(
        [
            "bench-regression-guard",
            "-j",
            "uk",
            "--baseline",
            "old",
            "--current",
            "new",
            "--score-column",
            "lev_similarity",
            "--duration-threshold-s",
            "2.5",
            "--max-duration-regressions",
            "1",
            "--rss-threshold-mb",
            "128",
            "--max-rss-regressions",
            "1",
            "--phase-threshold-s",
            "3.5",
            "--max-phase-regressions",
            "2",
            "--phase",
            "compile_ops",
            "--phase",
            "replay",
        ]
    )
    assert args.command == "bench-regression-guard"
    assert args.jurisdiction == "uk"
    assert args.baseline == "old"
    assert args.current == "new"
    assert args.score_column == "lev_similarity"
    assert args.duration_threshold_s == 2.5
    assert args.max_duration_regressions == 1
    assert args.rss_threshold_mb == 128
    assert args.max_rss_regressions == 1
    assert args.phase_threshold_s == 3.5
    assert args.max_phase_regressions == 2
    assert args.phase_names == ["compile_ops", "replay"]


def test_ee_bench_defaults_to_current_replayable_corpus() -> None:
    assert ee_bench._CORPUS_CSV.name == "current_replayable_corpus.csv"


def test_ee_ops_command_emits_compiled_ops_json(capsys) -> None:
    ops._ops_ee_sync(
        "102032022002",
        source_filter="125082023001",
        target_filter="section:9_1",
        oracle_id="125082023003",
        as_of="",
        verbose=False,
        emit_json=True,
    )

    out = capsys.readouterr().out
    assert '"jurisdiction": "ee"' in out
    assert '"ops_total": 1' in out
    assert '"source_statute": "ee/125082023001"' in out
    assert '"target": "section:9_1"' in out
    assert '"witness_rule_id": "ee_act_citation_section_insert_target"' in out


@pytest.mark.parametrize(("args", "exit_code"), [(["--help"], 0), (["--", "--help"], 2), (["123a"], 2)])
def test_batch_quality_checks_arguments_before_archive(monkeypatch, capsys, args, exit_code) -> None:
    def fail_open():
        pytest.fail("invalid arguments or help must exit before opening the archive")

    monkeypatch.setattr(ee_chain_quality, "open_rt_archive", fail_open)
    script = Path(__file__).resolve().parents[1] / "scripts" / "ee_batch_quality.py"
    monkeypatch.setattr(sys, "argv", [str(script), *args])
    with pytest.raises(SystemExit) as exc:
        runpy.run_path(str(script), run_name="__main__")
    assert exc.value.code == exit_code
    output = capsys.readouterr()
    assert "ee-chain-quality" in (output.out if exit_code == 0 else output.err)


def test_ee_chain_quality_run_chain_prints_totals(capsys, monkeypatch) -> None:
    monkeypatch.setattr(
        ee_chain_quality,
        "fetch_redactions_feed",
        lambda grupi_id, archive: [
            SimpleNamespace(aktViide="a1", effective="2020-01-01"),
            SimpleNamespace(aktViide="a2", effective="2021-01-01"),
        ],
    )
    monkeypatch.setattr(
        ee_chain_quality,
        "replay_ee_to_pit",
        lambda *args, **kwargs: SimpleNamespace(
            error="",
            oracle=object(),
            oracle_id="a2",
            n_ops=5,
            n_mismatch=1,
            n_ops_missing=0,
            n_con_missing=0,
            divergences=[object()],
        ),
    )

    totals = ee_chain_quality.run_chain("162951", "Courts Act", archive=object())

    out = capsys.readouterr().out
    assert "Courts Act  (grupiId=162951)" in out
    assert "a1" in out
    assert "TOTAL" in out
    assert totals["pairs"] == 1
    assert totals["tot"] == 1


def test_ee_pair_status_main_prints_matched_and_open(capsys, monkeypatch) -> None:
    monkeypatch.setattr(ee_pair_status, "open_rt_archive", lambda path: object())
    monkeypatch.setattr(ee_pair_status, "fetch_rt_xml", lambda base_id, archive: b"<base/>")
    monkeypatch.setattr(
        ee_pair_status,
        "plan_ee_oracle_pair",
        lambda **kwargs: SimpleNamespace(plan=SimpleNamespace(source_basis=SimpleNamespace(value="pairwise_terviktekst_delta"))),
    )
    monkeypatch.setattr(
        ee_pair_status,
        "_score_one_pair",
        lambda gid, base_id, oracle_id, title, archive: SimpleNamespace(
            base_id=base_id,
            oracle_id=oracle_id,
            title=title,
            as_of="2011-03-17",
            bench_status="OK",
            comparison_class="commensurable_delta",
            core_benchmark=True,
            n_ops=217,
            n_divs=7,
            sec_match=0.99,
            r_secs=852,
            o_secs=852,
            adjudicated_residual_count=7,
            matched_current_residual_count=7,
            adjudicated_bucket_counts="appendix_display_pathology=1,source_oracle_drift=6",
            unknown_current_residual_count=0,
            open_current_divergence_count=0,
        ),
    )

    payload = ee_pair_status.build_pair_status_payload(
        base_id="193936",
        oracle_id="13336397",
        title="Liiklusseadus",
    )
    ee_pair_status.main(
        Namespace(base_id="193936", oracle_id="13336397", title="Liiklusseadus", json=False)
    )

    out = capsys.readouterr().out
    assert "=== EE Pair Status ===" in out
    assert "basis      : pairwise_terviktekst_delta" in out
    assert "reporting  : EE_CORE_COMMENSURABLE (headline=yes)" in out
    assert "drift      : 2 non-silent comparison rules" in out
    assert "classes   : lexical_institutional_drift=2, manual_exception=0" in out
    assert "rules     : politseiasutus_rename, politsei_plural_rename" in out
    assert "matched current       : 7" in out
    assert "open current          : 0" in out
    assert payload["benchmark_reporting_stratum"] == "EE_CORE_COMMENSURABLE"
    assert payload["benchmark_reporting_headline_eligible"] is True
    assert payload["comparison_policy"]["non_silent_rule_count"] == 2
    assert payload["comparison_policy"]["non_silent_rule_names"] == [
        "politseiasutus_rename",
        "politsei_plural_rename",
    ]

def test_ee_corpus_summarize_pairs_counts_laws_decrees_and_buckets() -> None:
    schema_counts, n_laws, n_decrees, amend_buckets = ee_corpus.summarize_pairs(
        [
            ("g1", "b1", "o1", 0, "tyviseadus"),
            ("g2", "b2", "o2", 2, "maarus"),
            ("g3", "b3", "o3", 12, "juurakt"),
        ]
    )

    assert schema_counts == {"tyviseadus": 1, "maarus": 1, "juurakt": 1}
    assert n_laws == 1
    assert n_decrees == 2
    assert amend_buckets == {"0": 1, "2-3": 1, "11-50": 1}


def test_ee_corpus_run_curate_writes_csv_and_notes(tmp_path, monkeypatch, capsys) -> None:
    monkeypatch.setattr(ee_corpus, "build_index", lambda archive: {"g1": SimpleNamespace()})
    monkeypatch.setattr(
        ee_corpus,
        "select_pairs",
        lambda groups, include_decrees: ([("g1", "b1", "o1", 2, "tyviseadus")], {"x": 1}),
    )
    notes_path = tmp_path / "notes.md"
    csv_path = tmp_path / "bench.csv"
    db_path = tmp_path / "archive.db"
    db_path.write_bytes(b"stub")

    class _Archive:
        def close(self) -> None:
            return None

    def open_archive(path: Path, *, readonly: bool) -> _Archive:
        assert path == db_path and readonly
        return _Archive()

    monkeypatch.setattr(ee_corpus, "open_rt_archive", open_archive)

    ee_corpus.run_curate(
        Namespace(
            db=str(db_path),
            laws_only=False,
            output_csv=str(csv_path),
            output_notes=str(notes_path),
        )
    )

    out = capsys.readouterr().out
    assert "Selected: 1 pairs" in out
    assert csv_path.exists()
    assert notes_path.exists()
    rows = list(csv.DictReader(csv_path.open()))
    assert rows[0]["grupi_id"] == "g1"
    assert rows[0]["schema"] == "tyviseadus"


def test_ee_corpus_select_replayable_pairs_uses_all_consecutive_versions() -> None:
    groups = {
        "g1": ee_corpus._GroupInfo(
            grupi_id="g1",
            terviktekst_with_body=[
                ("a3", 3000, "2022-01-01"),
                ("a1", 3000, "2020-01-01"),
                ("a2", 3000, "2021-01-01"),
            ],
            n_amendments=3,
            schemas={"tyviseadus"},
            title="Test Act",
        ),
        "g2": ee_corpus._GroupInfo(
            grupi_id="g2",
            terviktekst_with_body=[("b1", 3000, "2020-01-01")],
            n_amendments=1,
            schemas={"tyviseadus"},
        ),
    }

    pairs, excluded = ee_corpus.select_replayable_pairs(groups, include_decrees=False)

    assert excluded == {"fewer_than_2_tervikteksts": 1}
    assert [(row[1], row[2], row[7], row[8]) for row in pairs] == [
        ("a1", "a2", 1, 3),
        ("a2", "a3", 2, 3),
    ]
    assert pairs[0][5:7] == ("2020-01-01", "2021-01-01")


def test_ee_corpus_select_current_replayable_pairs_uses_latest_pair_only() -> None:
    groups = {
        "g1": ee_corpus._GroupInfo(
            grupi_id="g1",
            terviktekst_with_body=[
                ("a1", 3000, "2020-01-01"),
                ("a2", 3000, "2021-01-01"),
                ("a3", 3000, "2022-01-01"),
            ],
            n_amendments=3,
            schemas={"tyviseadus"},
            title="Test Act",
        ),
        "g2": ee_corpus._GroupInfo(
            grupi_id="g2",
            terviktekst_with_body=[
                ("b1", 3000, "2020-01-01"),
                ("b2", 3000, "2021-01-01"),
            ],
            n_amendments=0,
            schemas={"tyviseadus"},
            title="Unamended Act",
        ),
        "g3": ee_corpus._GroupInfo(
            grupi_id="g3",
            terviktekst_with_body=[("c1", 3000, "2020-01-01")],
            n_amendments=1,
            schemas={"tyviseadus"},
            title="Single Version",
        ),
    }

    pairs, excluded = ee_corpus.select_current_replayable_pairs(groups, include_decrees=False)

    assert excluded == {"no_amendments": 1, "fewer_than_2_tervikteksts": 1}
    assert [(row[1], row[2], row[7], row[8], row[9]) for row in pairs] == [
        ("a2", "a3", 2, 3, "Test Act"),
    ]


def test_bench_regression_guard_run_guard_pass_and_fail(tmp_path, monkeypatch, capsys) -> None:
    monkeypatch.setattr(bench_regression_guard, "BENCH_RUNS_DIR", tmp_path)

    baseline = tmp_path / "20260329_old.csv"
    current = tmp_path / "20260329_new.csv"
    with baseline.open("w", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, fieldnames=["statute_id", "similarity"])
        writer.writeheader()
        writer.writerow({"statute_id": "s1", "similarity": "0.90"})
        writer.writerow({"statute_id": "s2", "similarity": "0.95"})
    with current.open("w", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, fieldnames=["statute_id", "similarity"])
        writer.writeheader()
        writer.writerow({"statute_id": "s1", "similarity": "0.91"})
        writer.writerow({"statute_id": "s2", "similarity": "0.949"})

    rc = bench_regression_guard.run_guard("old", "new", threshold=0.02, max_regressions=1)
    out = capsys.readouterr().out
    assert rc == 0
    assert "RESULT: PASS" in out

    with current.open("w", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, fieldnames=["statute_id", "similarity"])
        writer.writeheader()
        writer.writerow({"statute_id": "s1", "similarity": "0.70"})
        writer.writerow({"statute_id": "s2", "similarity": "0.60"})

    rc = bench_regression_guard.run_guard("old", "new", threshold=0.02, max_regressions=0)
    out = capsys.readouterr().out
    assert rc == 1
    assert "RESULT: FAIL" in out


def test_bench_regression_guard_can_use_explicit_score_column(
    tmp_path,
    monkeypatch,
    capsys,
) -> None:
    monkeypatch.setattr(bench_regression_guard, "BENCH_RUNS_DIR", tmp_path)

    baseline = tmp_path / "20260329_old.csv"
    current = tmp_path / "20260329_new.csv"
    fieldnames = ["statute_id", "similarity", "lev_similarity"]
    with baseline.open("w", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, fieldnames=fieldnames)
        writer.writeheader()
        writer.writerow({"statute_id": "s1", "similarity": "0.80", "lev_similarity": "0.997"})
        writer.writerow({"statute_id": "s2", "similarity": "0.80", "lev_similarity": "0.996"})
    with current.open("w", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, fieldnames=fieldnames)
        writer.writeheader()
        writer.writerow({"statute_id": "s1", "similarity": "0.80", "lev_similarity": "0.990"})
        writer.writerow({"statute_id": "s2", "similarity": "0.80", "lev_similarity": "0.996"})

    rc = bench_regression_guard.run_guard(
        "old",
        "new",
        threshold=0.005,
        max_regressions=0,
        score_column="lev_similarity",
    )

    out = capsys.readouterr().out
    assert rc == 1
    assert "Score column         : lev_similarity" in out
    assert "s1" in out
    assert "RESULT: FAIL" in out


def test_bench_regression_guard_fails_without_common_scored_statutes(
    tmp_path,
    monkeypatch,
    capsys,
) -> None:
    monkeypatch.setattr(bench_regression_guard, "BENCH_RUNS_DIR", tmp_path)

    baseline = tmp_path / "20260329_old.csv"
    current = tmp_path / "20260329_new.csv"
    with baseline.open("w", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, fieldnames=["statute_id", "similarity"])
        writer.writeheader()
        writer.writerow({"statute_id": "s1", "similarity": "0.90"})
    with current.open("w", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, fieldnames=["statute_id", "similarity"])
        writer.writeheader()
        writer.writerow({"statute_id": "s2", "similarity": "0.95"})

    rc = bench_regression_guard.run_guard("old", "new", threshold=0.02, max_regressions=0)

    out = capsys.readouterr().out
    assert rc == 1
    assert "Common statutes      : 0" in out
    assert "ERROR: baseline and current have no common scored statutes" in out


def test_bench_regression_guard_supports_uk_saved_run_shape(
    tmp_path,
    monkeypatch,
    capsys,
) -> None:
    monkeypatch.setattr(bench_regression_guard, "UK_BENCH_RUNS_DIR", tmp_path)

    baseline = tmp_path / "old.csv"
    current = tmp_path / "new.csv"
    with baseline.open("w", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, fieldnames=["statute_id", "score", "replay_score"])
        writer.writeheader()
        writer.writerow({"statute_id": "ukpga/2000/1", "score": "0.90", "replay_score": "0.95"})
        writer.writerow({"statute_id": "ukpga/2000/2", "score": "0.80", "replay_score": "0.85"})
    with current.open("w", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, fieldnames=["statute_id", "score", "replay_score"])
        writer.writeheader()
        writer.writerow({"statute_id": "ukpga/2000/1", "score": "0.91", "replay_score": "0.95"})
        writer.writerow({"statute_id": "ukpga/2000/2", "score": "0.79", "replay_score": "0.85"})

    assert bench_regression_guard.find_csv_by_label("old", jurisdiction="uk") == baseline
    assert bench_regression_guard.load_scores(baseline) == {
        "ukpga/2000/1": 0.90,
        "ukpga/2000/2": 0.80,
    }

    rc = bench_regression_guard.run_guard(
        "old",
        "new",
        threshold=0.02,
        max_regressions=0,
        jurisdiction="uk",
    )

    out = capsys.readouterr().out
    assert rc == 0
    assert "Baseline : old.csv" in out
    assert "Current  : new.csv" in out
    assert "Score column         : uk_replay_primary" in out
    assert "RESULT: PASS" in out


def test_bench_regression_guard_rejects_uk_replay_regime_mismatch(
    tmp_path,
    monkeypatch,
    capsys,
) -> None:
    monkeypatch.setattr(bench_regression_guard, "UK_BENCH_RUNS_DIR", tmp_path)

    baseline = tmp_path / "old.csv"
    current = tmp_path / "new.csv"
    fieldnames = [
        "statute_id",
        "replay_score",
        "uk_metadata_backfill_enabled",
        "uk_oracle_alignment_enabled",
        "uk_metadata_only_effects_enabled",
        "uk_applicability_mode",
        "uk_authority_mode",
    ]
    base_row = {
        "statute_id": "ukpga/2000/1",
        "replay_score": "0.95",
        "uk_metadata_backfill_enabled": "1",
        "uk_oracle_alignment_enabled": "1",
        "uk_metadata_only_effects_enabled": "0",
        "uk_applicability_mode": "effective_date_plus_feed_applied",
        "uk_authority_mode": "source_text_only",
    }
    with baseline.open("w", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, fieldnames=fieldnames)
        writer.writeheader()
        writer.writerow(base_row)
    with current.open("w", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, fieldnames=fieldnames)
        writer.writeheader()
        writer.writerow({**base_row, "uk_metadata_only_effects_enabled": "1"})

    rc = bench_regression_guard.run_guard(
        "old",
        "new",
        threshold=0.02,
        max_regressions=0,
        jurisdiction="uk",
    )

    out = capsys.readouterr().out
    assert rc == 1
    assert "UK replay regimes (common scored rows with regime evidence):" in out
    assert "ERROR: UK replay regime mismatch on 1 common scored row(s)" in out
    assert "ukpga/2000/1" in out


def test_bench_regression_guard_rejects_missing_uk_replay_regime_evidence(
    tmp_path,
    monkeypatch,
    capsys,
) -> None:
    monkeypatch.setattr(bench_regression_guard, "UK_BENCH_RUNS_DIR", tmp_path)

    baseline = tmp_path / "old.csv"
    current = tmp_path / "new.csv"
    fieldnames = [
        "statute_id",
        "replay_score",
        "uk_metadata_backfill_enabled",
        "uk_oracle_alignment_enabled",
        "uk_metadata_only_effects_enabled",
        "uk_applicability_mode",
        "uk_authority_mode",
    ]
    rows = [
        {
            "statute_id": "ukpga/2000/1",
            "replay_score": "0.95",
            "uk_metadata_backfill_enabled": "1",
            "uk_oracle_alignment_enabled": "1",
            "uk_metadata_only_effects_enabled": "0",
            "uk_applicability_mode": "effective_date_plus_feed_applied",
            "uk_authority_mode": "source_text_only",
        },
        {
            "statute_id": "ukpga/2000/2",
            "replay_score": "0.90",
            "uk_metadata_backfill_enabled": "1",
            "uk_oracle_alignment_enabled": "1",
            "uk_metadata_only_effects_enabled": "0",
            "uk_applicability_mode": "effective_date_plus_feed_applied",
            "uk_authority_mode": "source_text_only",
        },
    ]
    with baseline.open("w", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, fieldnames=fieldnames)
        writer.writeheader()
        writer.writerows(rows)
    with current.open("w", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, fieldnames=fieldnames)
        writer.writeheader()
        writer.writerow(rows[0])
        writer.writerow({**rows[1], "uk_authority_mode": ""})

    rc = bench_regression_guard.run_guard(
        "old",
        "new",
        threshold=0.02,
        max_regressions=0,
        jurisdiction="uk",
    )

    out = capsys.readouterr().out
    assert rc == 1
    assert "ERROR: UK replay regime evidence missing on common scored row(s)" in out
    assert "Current missing regime evidence: 1 row(s): ukpga/2000/2" in out


def test_bench_regression_guard_prefers_uk_replay_score_when_present(
    tmp_path,
    monkeypatch,
    capsys,
) -> None:
    monkeypatch.setattr(bench_regression_guard, "UK_BENCH_RUNS_DIR", tmp_path)

    baseline = tmp_path / "old.csv"
    current = tmp_path / "new.csv"
    fieldnames = ["statute_id", "score", "replay_score"]
    with baseline.open("w", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, fieldnames=fieldnames)
        writer.writeheader()
        writer.writerow({"statute_id": "ukpga/2000/1", "score": "0.70", "replay_score": "0.95"})
    with current.open("w", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, fieldnames=fieldnames)
        writer.writeheader()
        writer.writerow({"statute_id": "ukpga/2000/1", "score": "0.70", "replay_score": "0.70"})

    rc = bench_regression_guard.run_guard(
        "old",
        "new",
        threshold=0.02,
        max_regressions=0,
        jurisdiction="uk",
    )

    out = capsys.readouterr().out
    assert rc == 1
    assert "Score column         : uk_replay_primary" in out
    assert "ukpga/2000/1" in out
    assert "RESULT: FAIL" in out


def test_bench_regression_guard_uses_rowwise_uk_replay_primary_score(
    tmp_path,
    monkeypatch,
    capsys,
) -> None:
    monkeypatch.setattr(bench_regression_guard, "UK_BENCH_RUNS_DIR", tmp_path)

    baseline = tmp_path / "old.csv"
    current = tmp_path / "new.csv"
    fieldnames = ["statute_id", "score", "replay_score", "replay_commencement_score"]
    with baseline.open("w", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, fieldnames=fieldnames)
        writer.writeheader()
        writer.writerow(
            {
                "statute_id": "ukpga/2000/1",
                "score": "0.70",
                "replay_score": "0.90",
                "replay_commencement_score": "",
            }
        )
        writer.writerow(
            {
                "statute_id": "ukpga/2000/2",
                "score": "0.70",
                "replay_score": "0.80",
                "replay_commencement_score": "0.95",
            }
        )
    with current.open("w", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, fieldnames=fieldnames)
        writer.writeheader()
        writer.writerow(
            {
                "statute_id": "ukpga/2000/1",
                "score": "0.70",
                "replay_score": "0.90",
                "replay_commencement_score": "",
            }
        )
        writer.writerow(
            {
                "statute_id": "ukpga/2000/2",
                "score": "0.70",
                "replay_score": "0.80",
                "replay_commencement_score": "0.95",
            }
        )

    rc = bench_regression_guard.run_guard(
        "old",
        "new",
        threshold=0.02,
        max_regressions=0,
        jurisdiction="uk",
    )

    out = capsys.readouterr().out
    assert rc == 0
    assert "Statutes in baseline : 2" in out
    assert "Score column         : uk_replay_primary" in out


def test_bench_regression_guard_rejects_mixed_uk_replay_and_raw_score_lanes(
    tmp_path,
    monkeypatch,
    capsys,
) -> None:
    monkeypatch.setattr(bench_regression_guard, "UK_BENCH_RUNS_DIR", tmp_path)

    baseline = tmp_path / "old.csv"
    current = tmp_path / "new.csv"
    fieldnames = ["statute_id", "score", "replay_score", "replay_commencement_score"]
    for path in (baseline, current):
        with path.open("w", newline="", encoding="utf-8") as f:
            writer = csv.DictWriter(f, fieldnames=fieldnames)
            writer.writeheader()
            writer.writerow(
                {
                    "statute_id": "ukpga/2000/1",
                    "score": "0.70",
                    "replay_score": "0.90",
                    "replay_commencement_score": "",
                }
            )
            writer.writerow(
                {
                    "statute_id": "ukpga/2000/2",
                    "score": "0.80",
                    "replay_score": "",
                    "replay_commencement_score": "",
                }
            )

    rc = bench_regression_guard.run_guard(
        "old",
        "new",
        threshold=0.02,
        max_regressions=0,
        jurisdiction="uk",
    )

    out = capsys.readouterr().out
    assert rc == 1
    assert "ERROR loading CSV" in out
    assert "mixed UK score lanes are not valid guard evidence" in out
    assert "ukpga/2000/2" in out


def test_bench_regression_guard_can_fail_on_duration_regressions(
    tmp_path,
    monkeypatch,
    capsys,
) -> None:
    monkeypatch.setattr(bench_regression_guard, "UK_BENCH_RUNS_DIR", tmp_path)

    baseline = tmp_path / "old.csv"
    current = tmp_path / "new.csv"
    fieldnames = ["statute_id", "score", "duration_s"]
    with baseline.open("w", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, fieldnames=fieldnames)
        writer.writeheader()
        writer.writerow({"statute_id": "ukpga/2000/1", "score": "0.90", "duration_s": "1.0"})
        writer.writerow({"statute_id": "ukpga/2000/2", "score": "0.80", "duration_s": "2.0"})
    with current.open("w", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, fieldnames=fieldnames)
        writer.writeheader()
        writer.writerow({"statute_id": "ukpga/2000/1", "score": "0.90", "duration_s": "1.4"})
        writer.writerow({"statute_id": "ukpga/2000/2", "score": "0.80", "duration_s": "4.5"})

    rc = bench_regression_guard.run_guard(
        "old",
        "new",
        threshold=0.02,
        max_regressions=0,
        jurisdiction="uk",
        duration_threshold_s=1.0,
        max_duration_regressions=0,
    )

    out = capsys.readouterr().out
    assert rc == 1
    assert "Duration regressions > 1.000s : 1 statute(s)" in out
    assert "ukpga/2000/2" in out
    assert "RESULT: FAIL" in out


def test_bench_regression_guard_can_fail_on_rss_regressions(
    tmp_path,
    monkeypatch,
    capsys,
) -> None:
    monkeypatch.setattr(bench_regression_guard, "UK_BENCH_RUNS_DIR", tmp_path)

    baseline = tmp_path / "old.csv"
    current = tmp_path / "new.csv"
    fieldnames = ["statute_id", "score", "process_maxrss_kb"]
    with baseline.open("w", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, fieldnames=fieldnames)
        writer.writeheader()
        writer.writerow({"statute_id": "ukpga/2000/1", "score": "0.90", "process_maxrss_kb": "102400"})
        writer.writerow({"statute_id": "ukpga/2000/2", "score": "0.80", "process_maxrss_kb": "204800"})
    with current.open("w", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, fieldnames=fieldnames)
        writer.writeheader()
        writer.writerow({"statute_id": "ukpga/2000/1", "score": "0.90", "process_maxrss_kb": "122880"})
        writer.writerow({"statute_id": "ukpga/2000/2", "score": "0.80", "process_maxrss_kb": "358400"})

    rc = bench_regression_guard.run_guard(
        "old",
        "new",
        threshold=0.02,
        max_regressions=0,
        jurisdiction="uk",
        rss_threshold_mb=64.0,
        max_rss_regressions=0,
    )

    out = capsys.readouterr().out
    assert rc == 1
    assert "Peak process_maxrss_mb (measured rows):" in out
    assert "RSS peak regression > 64.0 MB : 1 run(s)" in out
    assert "ukpga/2000/2" in out
    assert "RESULT: FAIL" in out


def test_bench_regression_guard_rejects_unmeasured_zero_rss_rows(
    tmp_path,
    monkeypatch,
    capsys,
) -> None:
    monkeypatch.setattr(bench_regression_guard, "UK_BENCH_RUNS_DIR", tmp_path)

    baseline = tmp_path / "old.csv"
    current = tmp_path / "new.csv"
    fieldnames = ["statute_id", "score", "process_maxrss_kb"]
    for path in (baseline, current):
        with path.open("w", newline="", encoding="utf-8") as f:
            writer = csv.DictWriter(f, fieldnames=fieldnames)
            writer.writeheader()
            writer.writerow({"statute_id": "ukpga/2000/1", "score": "0.90", "process_maxrss_kb": "0"})

    rc = bench_regression_guard.run_guard(
        "old",
        "new",
        threshold=0.02,
        max_regressions=0,
        jurisdiction="uk",
        max_rss_regressions=0,
    )

    out = capsys.readouterr().out
    assert rc == 1
    assert "ERROR: baseline and current must both have positive process_maxrss_kb rows" in out


def test_bench_regression_guard_prints_phase_timing_deltas(
    tmp_path,
    monkeypatch,
    capsys,
) -> None:
    monkeypatch.setattr(bench_regression_guard, "UK_BENCH_RUNS_DIR", tmp_path)

    baseline = tmp_path / "old.csv"
    current = tmp_path / "new.csv"
    fieldnames = [
        "statute_id",
        "score",
        "phase_total_s",
        "phase_compile_ops_s",
        "phase_replay_s",
    ]
    with baseline.open("w", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, fieldnames=fieldnames)
        writer.writeheader()
        writer.writerow(
            {
                "statute_id": "ukpga/2000/1",
                "score": "0.90",
                "phase_total_s": "3.0",
                "phase_compile_ops_s": "2.0",
                "phase_replay_s": "1.0",
            }
        )
        writer.writerow(
            {
                "statute_id": "ukpga/2000/2",
                "score": "0.80",
                "phase_total_s": "7.0",
                "phase_compile_ops_s": "5.0",
                "phase_replay_s": "2.0",
            }
        )
    with current.open("w", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, fieldnames=fieldnames)
        writer.writeheader()
        writer.writerow(
            {
                "statute_id": "ukpga/2000/1",
                "score": "0.90",
                "phase_total_s": "4.0",
                "phase_compile_ops_s": "2.5",
                "phase_replay_s": "1.5",
            }
        )
        writer.writerow(
            {
                "statute_id": "ukpga/2000/2",
                "score": "0.80",
                "phase_total_s": "9.5",
                "phase_compile_ops_s": "6.0",
                "phase_replay_s": "3.5",
            }
        )

    rc = bench_regression_guard.run_guard(
        "old",
        "new",
        threshold=0.02,
        max_regressions=0,
        jurisdiction="uk",
    )

    out = capsys.readouterr().out
    assert rc == 0
    assert "Aggregate phase timings (common rows):" in out
    assert "Rows          : 2" in out
    assert "Baseline total: 10.000s" in out
    assert "Current total : 13.500s" in out
    assert "Delta         : +3.500s" in out
    assert "replay=+2.000s" in out
    assert "compile_ops=+1.500s" in out
    assert "RESULT: PASS" in out


def test_bench_regression_guard_phase_summary_uses_comparable_phase_cells(
    tmp_path,
    monkeypatch,
    capsys,
) -> None:
    monkeypatch.setattr(bench_regression_guard, "UK_BENCH_RUNS_DIR", tmp_path)

    baseline = tmp_path / "old.csv"
    current = tmp_path / "new.csv"
    with baseline.open("w", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(
            f,
            fieldnames=["statute_id", "score", "phase_total_s", "phase_compile_ops_s"],
        )
        writer.writeheader()
        writer.writerow(
            {
                "statute_id": "ukpga/2000/1",
                "score": "0.90",
                "phase_total_s": "3.0",
                "phase_compile_ops_s": "2.0",
            }
        )
    with current.open("w", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(
            f,
            fieldnames=["statute_id", "score", "phase_total_s", "phase_replay_s"],
        )
        writer.writeheader()
        writer.writerow(
            {
                "statute_id": "ukpga/2000/1",
                "score": "0.90",
                "phase_total_s": "4.0",
                "phase_replay_s": "3.0",
            }
        )

    rc = bench_regression_guard.run_guard(
        "old",
        "new",
        threshold=0.02,
        max_regressions=0,
        jurisdiction="uk",
    )

    out = capsys.readouterr().out
    assert rc == 0
    assert "Aggregate phase timings (common rows):" in out
    assert "Phase deltas" not in out
    assert "compile_ops=-2.000s" not in out
    assert "replay=+3.000s" not in out
    assert "RESULT: PASS" in out


def test_bench_regression_guard_can_fail_on_phase_regressions(
    tmp_path,
    monkeypatch,
    capsys,
) -> None:
    monkeypatch.setattr(bench_regression_guard, "UK_BENCH_RUNS_DIR", tmp_path)

    baseline = tmp_path / "old.csv"
    current = tmp_path / "new.csv"
    fieldnames = [
        "statute_id",
        "score",
        "phase_total_s",
        "phase_compile_ops_s",
        "phase_replay_s",
    ]
    with baseline.open("w", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, fieldnames=fieldnames)
        writer.writeheader()
        writer.writerow(
            {
                "statute_id": "ukpga/2000/1",
                "score": "0.90",
                "phase_total_s": "4.0",
                "phase_compile_ops_s": "2.0",
                "phase_replay_s": "2.0",
            }
        )
    with current.open("w", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, fieldnames=fieldnames)
        writer.writeheader()
        writer.writerow(
            {
                "statute_id": "ukpga/2000/1",
                "score": "0.90",
                "phase_total_s": "7.0",
                "phase_compile_ops_s": "2.2",
                "phase_replay_s": "4.5",
            }
        )

    rc = bench_regression_guard.run_guard(
        "old",
        "new",
        threshold=0.02,
        max_regressions=0,
        jurisdiction="uk",
        phase_threshold_s=1.0,
        max_phase_regressions=0,
    )

    out = capsys.readouterr().out
    assert rc == 1
    assert "Phase regressions > 1.000s : 1 row/phase cell(s)" in out
    assert "ukpga/2000/1" in out
    assert "replay" in out
    assert "RESULT: FAIL" in out


def test_bench_regression_guard_can_limit_phase_regressions_to_selected_phases(
    tmp_path,
    monkeypatch,
    capsys,
) -> None:
    monkeypatch.setattr(bench_regression_guard, "UK_BENCH_RUNS_DIR", tmp_path)

    baseline = tmp_path / "old.csv"
    current = tmp_path / "new.csv"
    fieldnames = [
        "statute_id",
        "score",
        "phase_total_s",
        "phase_compile_ops_s",
        "phase_replay_s",
    ]
    with baseline.open("w", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, fieldnames=fieldnames)
        writer.writeheader()
        writer.writerow(
            {
                "statute_id": "ukpga/2000/1",
                "score": "0.90",
                "phase_total_s": "4.0",
                "phase_compile_ops_s": "1.0",
                "phase_replay_s": "3.0",
            }
        )
    with current.open("w", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, fieldnames=fieldnames)
        writer.writeheader()
        writer.writerow(
            {
                "statute_id": "ukpga/2000/1",
                "score": "0.90",
                "phase_total_s": "8.0",
                "phase_compile_ops_s": "4.0",
                "phase_replay_s": "3.1",
            }
        )

    rc = bench_regression_guard.run_guard(
        "old",
        "new",
        threshold=0.02,
        max_regressions=0,
        jurisdiction="uk",
        phase_threshold_s=1.0,
        max_phase_regressions=0,
        phase_names=("replay",),
    )

    out = capsys.readouterr().out
    assert rc == 0
    assert "Phase regressions for phase(s) replay > 1.000s : 0  (none)" in out
    assert "RESULT: PASS" in out


def test_bench_regression_guard_fails_when_selected_phase_has_no_cells(
    tmp_path,
    monkeypatch,
    capsys,
) -> None:
    monkeypatch.setattr(bench_regression_guard, "UK_BENCH_RUNS_DIR", tmp_path)

    baseline = tmp_path / "old.csv"
    current = tmp_path / "new.csv"
    fieldnames = ["statute_id", "score", "phase_total_s", "phase_replay_s"]
    with baseline.open("w", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, fieldnames=fieldnames)
        writer.writeheader()
        writer.writerow(
            {
                "statute_id": "ukpga/2000/1",
                "score": "0.90",
                "phase_total_s": "2.0",
                "phase_replay_s": "2.0",
            }
        )
    with current.open("w", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, fieldnames=fieldnames)
        writer.writeheader()
        writer.writerow(
            {
                "statute_id": "ukpga/2000/1",
                "score": "0.90",
                "phase_total_s": "2.5",
                "phase_replay_s": "2.5",
            }
        )

    rc = bench_regression_guard.run_guard(
        "old",
        "new",
        threshold=0.02,
        max_regressions=0,
        jurisdiction="uk",
        phase_threshold_s=1.0,
        max_phase_regressions=0,
        phase_names=("compile_ops",),
    )

    out = capsys.readouterr().out
    assert rc == 1
    assert "no comparable timing cells for selected phase(s): compile_ops" in out


def test_bench_regression_guard_requires_selected_phase_on_both_runs(
    tmp_path,
    monkeypatch,
    capsys,
) -> None:
    monkeypatch.setattr(bench_regression_guard, "UK_BENCH_RUNS_DIR", tmp_path)

    baseline = tmp_path / "old.csv"
    current = tmp_path / "new.csv"
    with baseline.open("w", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(
            f,
            fieldnames=["statute_id", "score", "phase_total_s", "phase_compile_ops_s"],
        )
        writer.writeheader()
        writer.writerow(
            {
                "statute_id": "ukpga/2000/1",
                "score": "0.90",
                "phase_total_s": "2.0",
                "phase_compile_ops_s": "2.0",
            }
        )
    with current.open("w", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(
            f,
            fieldnames=["statute_id", "score", "phase_total_s", "phase_replay_s"],
        )
        writer.writeheader()
        writer.writerow(
            {
                "statute_id": "ukpga/2000/1",
                "score": "0.90",
                "phase_total_s": "2.5",
                "phase_replay_s": "2.5",
            }
        )

    rc = bench_regression_guard.run_guard(
        "old",
        "new",
        threshold=0.02,
        max_regressions=0,
        jurisdiction="uk",
        phase_threshold_s=1.0,
        max_phase_regressions=0,
        phase_names=("compile_ops",),
    )

    out = capsys.readouterr().out
    assert rc == 1
    assert "no comparable timing cells for selected phase(s): compile_ops" in out


def test_bench_regression_guard_requires_phase_timing_columns_when_enabled(
    tmp_path,
    monkeypatch,
    capsys,
) -> None:
    monkeypatch.setattr(bench_regression_guard, "UK_BENCH_RUNS_DIR", tmp_path)

    baseline = tmp_path / "old.csv"
    current = tmp_path / "new.csv"
    fieldnames = ["statute_id", "score"]
    with baseline.open("w", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, fieldnames=fieldnames)
        writer.writeheader()
        writer.writerow({"statute_id": "ukpga/2000/1", "score": "0.90"})
    with current.open("w", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, fieldnames=fieldnames)
        writer.writeheader()
        writer.writerow({"statute_id": "ukpga/2000/1", "score": "0.90"})

    rc = bench_regression_guard.run_guard(
        "old",
        "new",
        threshold=0.02,
        max_regressions=0,
        jurisdiction="uk",
        max_phase_regressions=0,
    )

    out = capsys.readouterr().out
    assert rc == 1
    assert "ERROR: baseline and current have no common phase timing rows" in out


def test_bench_regression_guard_requires_duration_column_when_enabled(
    tmp_path,
    monkeypatch,
    capsys,
) -> None:
    monkeypatch.setattr(bench_regression_guard, "UK_BENCH_RUNS_DIR", tmp_path)

    baseline = tmp_path / "old.csv"
    current = tmp_path / "new.csv"
    with baseline.open("w", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, fieldnames=["statute_id", "score"])
        writer.writeheader()
        writer.writerow({"statute_id": "ukpga/2000/1", "score": "0.90"})
    with current.open("w", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, fieldnames=["statute_id", "score"])
        writer.writeheader()
        writer.writerow({"statute_id": "ukpga/2000/1", "score": "0.90"})

    rc = bench_regression_guard.run_guard(
        "old",
        "new",
        threshold=0.02,
        max_regressions=0,
        jurisdiction="uk",
        max_duration_regressions=0,
    )

    out = capsys.readouterr().out
    assert rc == 1
    assert "ERROR loading duration CSV data" in out
    assert "missing expected column 'duration_s'" in out


def test_bench_regression_guard_fails_without_common_duration_rows(
    tmp_path,
    monkeypatch,
    capsys,
) -> None:
    monkeypatch.setattr(bench_regression_guard, "UK_BENCH_RUNS_DIR", tmp_path)

    baseline = tmp_path / "old.csv"
    current = tmp_path / "new.csv"
    fieldnames = ["statute_id", "score", "duration_s"]
    with baseline.open("w", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, fieldnames=fieldnames)
        writer.writeheader()
        writer.writerow({"statute_id": "ukpga/2000/1", "score": "0.90", "duration_s": "1.0"})
    with current.open("w", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, fieldnames=fieldnames)
        writer.writeheader()
        writer.writerow({"statute_id": "ukpga/2000/1", "score": "0.90", "duration_s": ""})

    rc = bench_regression_guard.run_guard(
        "old",
        "new",
        threshold=0.02,
        max_regressions=0,
        jurisdiction="uk",
        max_duration_regressions=0,
    )

    out = capsys.readouterr().out
    assert rc == 1
    assert "ERROR: baseline and current have no common duration_s rows" in out


def test_bench_regression_guard_rejects_negative_limits(capsys) -> None:
    rc = bench_regression_guard.run_guard(
        "old",
        "new",
        threshold=-0.1,
    )
    out = capsys.readouterr().out
    assert rc == 1
    assert "ERROR: --threshold must be nonnegative" in out

    rc = bench_regression_guard.run_guard(
        "old",
        "new",
        max_regressions=-1,
    )
    out = capsys.readouterr().out
    assert rc == 1
    assert "ERROR: --max-regressions must be nonnegative" in out

    rc = bench_regression_guard.run_guard(
        "old",
        "new",
        duration_threshold_s=-0.1,
        max_duration_regressions=0,
    )
    out = capsys.readouterr().out
    assert rc == 1
    assert "ERROR: --duration-threshold-s must be nonnegative" in out

    rc = bench_regression_guard.run_guard(
        "old",
        "new",
        max_duration_regressions=-1,
    )
    out = capsys.readouterr().out
    assert rc == 1
    assert "ERROR: --max-duration-regressions must be nonnegative" in out

    rc = bench_regression_guard.run_guard(
        "old",
        "new",
        rss_threshold_mb=-0.1,
        max_rss_regressions=0,
    )
    out = capsys.readouterr().out
    assert rc == 1
    assert "ERROR: --rss-threshold-mb must be nonnegative" in out

    rc = bench_regression_guard.run_guard(
        "old",
        "new",
        max_rss_regressions=-1,
    )
    out = capsys.readouterr().out
    assert rc == 1
    assert "ERROR: --max-rss-regressions must be nonnegative" in out

    rc = bench_regression_guard.run_guard(
        "old",
        "new",
        phase_threshold_s=-0.1,
        max_phase_regressions=0,
    )
    out = capsys.readouterr().out
    assert rc == 1
    assert "ERROR: --phase-threshold-s must be nonnegative" in out

    rc = bench_regression_guard.run_guard(
        "old",
        "new",
        max_phase_regressions=-1,
    )
    out = capsys.readouterr().out
    assert rc == 1
    assert "ERROR: --max-phase-regressions must be nonnegative" in out
