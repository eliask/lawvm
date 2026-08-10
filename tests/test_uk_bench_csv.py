from __future__ import annotations

import csv
import concurrent.futures
import hashlib
import json
from argparse import Namespace
from dataclasses import replace
from pathlib import Path
from typing import Any, cast

from farchive import Farchive
from lawvm.core.ir import IRNode, IRStatute
from lawvm.core.semantic_types import IRNodeKind
from lawvm.replay_adjudication import CompileAdjudication
from lawvm.tools import uk_bench
from lawvm.tools.uk_bench import _BenchResult, _BenchScoreWitnessRow, _primary_score_mode


def _fake_bench_result_from_entry(entry: dict[str, object]) -> _BenchResult:
    return _BenchResult(
        statute_id=str(entry["statute_id"]),
        act_type=str(entry["type"]),
        year=int(cast(Any, entry["year"])),
        n_effects=int(cast(Any, entry["n_effects"])),
        n_enacted_eids=1,
        n_oracle_eids=1,
        n_common=1,
        score=1.0,
        bench_status="OK",
    )


def test_uk_bench_commencement_score_requires_commenced_eid_evidence() -> None:
    assert uk_bench._score_commenced_eids(set(), {"section-1"}) == -1.0
    assert uk_bench._score_commenced_eids({"section-1"}, {"section-1", "section-2"}) == 0.5


def test_uk_bench_text_similarity_reuses_local_long_ratio_cache(monkeypatch) -> None:
    calls = 0

    def fake_ratio(left: str, right: str) -> float:
        nonlocal calls
        calls += 1
        assert len(left) + len(right) > uk_bench._TEXT_RATIO_CACHE_MAX_CHARS
        return 0.75

    monkeypatch.setattr(uk_bench.Levenshtein, "ratio", fake_ratio)
    source = "alpha " * 700
    oracle = "alpha " * 699 + "beta"
    local_cache: dict[tuple[str, str], float] = {}

    score = uk_bench._text_similarity_score(
        {"section-1": source, "section-2": source},
        {"section-1": oracle, "section-2": oracle},
        local_ratio_cache=local_cache,
    )

    assert score.score == 0.75
    assert score.compared_count == 2
    assert calls == 1
    assert len(local_cache) == 1


def test_uk_bench_parallel_default_respects_cpu_count() -> None:
    # After source-root eviction (commit 89e0e152) per-worker peak RSS dropped
    # to ~860 MB; the old replay cap of 4 is no longer needed.  Both replay and
    # non-replay paths now use min(cpu_count, 8).
    assert uk_bench._default_uk_bench_workers(do_replay=True, cpu_count=1) == 1
    assert uk_bench._default_uk_bench_workers(do_replay=True, cpu_count=4) == 4
    assert uk_bench._default_uk_bench_workers(do_replay=True, cpu_count=8) == 8
    assert uk_bench._default_uk_bench_workers(do_replay=True, cpu_count=16) == 8
    assert uk_bench._default_uk_bench_workers(do_replay=True, cpu_count=32) == 8


def test_uk_bench_parallel_user_override() -> None:
    # do_replay=False path is unchanged: min(cpu_count, 8).
    assert uk_bench._default_uk_bench_workers(do_replay=False, cpu_count=4) == 4
    assert uk_bench._default_uk_bench_workers(do_replay=False, cpu_count=32) == 8


def test_uk_bench_replay_heavy_rows_are_partitioned_for_isolated_lane() -> None:
    ordinary: dict[str, object] = {
        "statute_id": "ukpga/2000/1",
        "n_effects": "4",
        "n_effect_feed_pages": "4",
        "enacted_source_size": "1000",
        "oracle_source_size": "2000",
    }
    effect_heavy: dict[str, object] = {
        **ordinary,
        "statute_id": "ukpga/1988/1",
        "n_effects": "274",
    }
    source_heavy: dict[str, object] = {
        **ordinary,
        "statute_id": "ukpga/2010/4",
        "enacted_source_size": str(6 * 1024 * 1024),
        "oracle_source_size": str(8 * 1024 * 1024),
    }

    normal, heavy = uk_bench._partition_uk_replay_heavy_entries(
        [ordinary, effect_heavy, source_heavy]
    )

    assert [entry["statute_id"] for entry in normal] == ["ukpga/2000/1"]
    assert [entry["statute_id"] for entry in heavy] == [
        "ukpga/1988/1",
        "ukpga/2010/4",
    ]
    assert uk_bench._uk_bench_replay_heavy_reasons(effect_heavy) == ("effect_pages>=50",)
    assert uk_bench._uk_bench_replay_heavy_reasons(source_heavy) == ("source_mb>=12",)


def test_uk_bench_row_start_message_surfaces_straggler_inputs() -> None:
    entry = {
        "statute_id": "ukpga/1970/9",
        "n_effects": "66",
        "n_effect_feed_pages": "66",
        "enacted_source_size": str(5 * 1024 * 1024),
        "oracle_source_size": str(8 * 1024 * 1024),
    }

    message = uk_bench._format_uk_bench_row_start(
        index=12,
        total=21,
        entry=entry,
        do_replay=True,
    )

    assert "[start 12/21] ukpga/1970/9" in message
    assert "replay" in message
    assert "effect_pages=66" in message
    assert "source_mb=13.0" in message
    assert "heavy=effect_pages>=50,source_mb>=12" in message


def test_uk_bench_progress_score_marks_noncore_rows_not_applicable() -> None:
    result = _BenchResult(
        statute_id="ukpga/1956/58",
        act_type="ukpga",
        year=1956,
        n_effects=1,
        n_effect_feed_pages=1,
        n_effect_rows=0,
        n_enacted_eids=0,
        n_oracle_eids=0,
        n_common=0,
        score=0.0,
        bench_status="OK",
        comparison_class="no_oracle_eids",
        core_benchmark=False,
    )

    assert uk_bench._format_uk_bench_progress_score(result, has_commencement=False) == (
        "score=n/a raw=0.0%"
    )
    assert uk_bench._format_uk_bench_progress_diagnostics(result) == (
        "class=no_oracle_eids core=0 effect_rows=0 eids=0/0/0"
    )


def test_uk_bench_progress_score_preserves_core_scores() -> None:
    result = _BenchResult(
        statute_id="ukpga/2000/1",
        act_type="ukpga",
        year=2000,
        n_effects=3,
        n_effect_feed_pages=1,
        n_effect_rows=3,
        n_enacted_eids=10,
        n_oracle_eids=12,
        n_common=9,
        score=0.75,
        bench_status="OK",
        replay_score=0.8,
        comparison_class="commensurable",
        core_benchmark=True,
    )

    assert uk_bench._format_uk_bench_progress_score(result, has_commencement=False) == (
        "score=75.0%"
    )
    assert uk_bench._format_uk_bench_progress_replay(result, has_commencement=False) == (
        " replay=80.0%"
    )


def test_uk_bench_residual_claim_classifies_source_backed_renumber_oracle_branch() -> None:
    tier, kind, section_claim_count = uk_bench._classify_uk_residual_claim_for_bench(
        comparison_class="commensurable",
        only_in_replayed={"schedule-1-paragraph-14"},
        only_in_oracle={"section-16-9"},
        replay_adjudication_kind_counts={},
        lowering_observations=[
            {
                "rule_id": "uk_effect_metadata_sibling_renumber_lowered",
                "source_target": "section:16/subsection:9",
                "destination": "section:16/subsection:8",
            }
        ],
    )

    assert tier == "UNRESOLVED"
    assert kind == "uk_source_backed_renumber_oracle_branch_mixed_residual_eids"
    assert section_claim_count == 0


def test_uk_bench_residual_claim_ignores_unrelated_source_backed_renumber() -> None:
    tier, kind, section_claim_count = uk_bench._classify_uk_residual_claim_for_bench(
        comparison_class="commensurable",
        only_in_replayed={"schedule-1-paragraph-14"},
        only_in_oracle={"section-16-9"},
        replay_adjudication_kind_counts={},
        lowering_observations=[
            {
                "rule_id": "uk_effect_metadata_sibling_renumber_lowered",
                "source_target": "section:20/subsection:9",
                "destination": "section:20/subsection:8",
            }
        ],
    )

    assert tier == "UNRESOLVED"
    assert kind == "uk_mixed_residual_eids"
    assert section_claim_count == 0


def test_uk_bench_commencement_oracle_uses_same_temporal_lens() -> None:
    assert uk_bench._commenced_oracle_eids(
        {"section-1", "section-2", "section-3"},
        {"section-1", "section-3", "section-4"},
    ) == {"section-1", "section-3"}
    assert uk_bench._commenced_oracle_eids({"section-1"}, set()) == set()
    assert uk_bench._score_witness_labels("commencement") == (
        "commenced_enacted",
        "commenced_oracle",
    )
    assert uk_bench._score_witness_labels("replay_commencement") == (
        "commenced_replay",
        "commenced_oracle",
    )


def test_uk_bench_primary_score_prefers_commencement_when_active() -> None:
    raw_low_commenced_high = _BenchResult(
        statute_id="ukpga/2000/1",
        act_type="ukpga",
        year=2000,
        n_effects=1,
        n_enacted_eids=10,
        n_oracle_eids=10,
        n_common=5,
        score=0.5,
        bench_status="OK",
        commencement_score=0.9,
        replay_score=0.4,
        replay_commencement_score=0.95,
    )
    raw_high_no_commencement = _BenchResult(
        statute_id="ukpga/2000/2",
        act_type="ukpga",
        year=2000,
        n_effects=1,
        n_enacted_eids=10,
        n_oracle_eids=10,
        n_common=8,
        score=0.8,
        bench_status="OK",
        commencement_score=-1.0,
        replay_score=0.7,
        replay_commencement_score=-1.0,
    )

    assert uk_bench._bench_primary_score(
        raw_low_commenced_high,
        has_commencement=True,
    ) == 0.9
    assert uk_bench._bench_primary_replay_score(
        raw_low_commenced_high,
        has_commencement=True,
    ) == 0.95
    average = uk_bench._average_primary_ok_score(
        [raw_low_commenced_high, raw_high_no_commencement],
        has_commencement=True,
    )
    assert round(average, 6) == 0.85


def test_uk_bench_report_surfaces_slowest_rows(capsys) -> None:
    fast = _BenchResult(
        statute_id="ukpga/2000/1",
        act_type="ukpga",
        year=2000,
        n_effects=1,
        n_effect_feed_pages=1,
        n_effect_rows=1,
        n_enacted_eids=10,
        n_oracle_eids=10,
        n_common=10,
        score=1.0,
        bench_status="OK",
        comparison_class="commensurable",
        duration_s=0.5,
    )
    slow = _BenchResult(
        statute_id="ukpga/2010/4",
        act_type="ukpga",
        year=2010,
        n_effects=120,
        n_effect_feed_pages=12,
        n_effect_rows=120,
        n_enacted_eids=100,
        n_oracle_eids=100,
        n_common=90,
        score=0.9,
        bench_status="OK",
        replay_score=0.8,
        n_ops=1900,
        enacted_source_size=2_000_000,
        oracle_source_size=3_000_000,
        comparison_class="commensurable",
        duration_s=42.25,
        process_maxrss_kb=98_304,
    )

    uk_bench._print_slowest_rows([fast, slow], has_commencement=False, limit=1)

    output = capsys.readouterr().out
    assert "Slowest 1 rows by wall time:" in output
    assert "ukpga/2010/4" in output
    assert "42.25s" in output
    assert "replay=80.0%" in output
    assert "ops= 1900" in output
    assert "source_mb=5.0" in output
    assert "rss_mb=96" in output
    assert "ukpga/2000/1" not in output


def test_uk_bench_prints_highest_rss_rows_separately(capsys) -> None:
    low_rss_slow = _BenchResult(
        statute_id="ukpga/2000/1",
        act_type="ukpga",
        year=2000,
        n_effects=10,
        n_enacted_eids=10,
        n_oracle_eids=10,
        n_common=10,
        score=1.0,
        bench_status="OK",
        duration_s=30.0,
        process_maxrss_kb=64_000,
    )
    high_rss_fast = _BenchResult(
        statute_id="ukpga/2010/4",
        act_type="ukpga",
        year=2010,
        n_effects=120,
        n_effect_rows=120,
        n_enacted_eids=100,
        n_oracle_eids=100,
        n_common=90,
        score=0.9,
        bench_status="OK",
        replay_score=0.8,
        n_ops=1900,
        enacted_source_size=2_000_000,
        oracle_source_size=3_000_000,
        comparison_class="commensurable",
        duration_s=0.25,
        process_maxrss_kb=196_608,
    )

    uk_bench._print_highest_rss_rows([low_rss_slow, high_rss_fast], has_commencement=False, limit=1)

    output = capsys.readouterr().out
    assert "Rows after highest 1 process max RSS observations:" in output
    assert "ukpga/2010/4" in output
    assert "rss_mb=192" in output
    assert "replay=80.0%" in output
    assert "ukpga/2000/1" not in output


def test_uk_unified_summary_renders_worst_of_axes(capsys) -> None:
    """UK renders the shared unified headline (worst-of EID + text axes).

    This is the default headline main() now prints (alongside the full bespoke
    UK report). Asserts meaningful properties: the status partition, the
    worst-of mean-error headline, and the residue-reconciliation honesty line.
    A scored row with structural EID error 10% (90/100 common) above its text
    error 5% makes the worst-of headline bind on the structural axis.
    """
    from lawvm.core.bench_aggregate import render_summary

    scored = _BenchResult(
        statute_id="ukpga/2010/4",
        act_type="ukpga",
        year=2010,
        n_effects=10,
        n_enacted_eids=100,
        n_oracle_eids=100,
        n_common=90,  # Jaccard 90/110 ... but with equal sets -> score governs
        score=0.9,  # structural 10% error
        bench_status="OK",
        text_score=0.95,  # text 5% error -> worst-of is structural 10%
        comparison_class="commensurable",
    )
    no_oracle = _BenchResult(
        statute_id="ukpga/2011/1",
        act_type="ukpga",
        year=2011,
        n_effects=0,
        n_enacted_eids=0,
        n_oracle_eids=0,
        n_common=0,
        score=-1.0,
        bench_status="NO_ORACLE",
    )
    crashed = _BenchResult(
        statute_id="ukpga/2012/2",
        act_type="ukpga",
        year=2012,
        n_effects=0,
        n_enacted_eids=0,
        n_oracle_eids=0,
        n_common=0,
        score=-1.0,
        bench_status="ERR",
        error="boom",
    )

    unit_results = [
        uk_bench.uk_bench_unit_result(r, has_commencement=False)
        for r in (scored, no_oracle, crashed)
    ]
    for line in render_summary(unit_results, "demo", jurisdiction="uk"):
        print(line)

    out = capsys.readouterr().out
    assert "=== UNIFIED BENCH SUMMARY" in out
    assert "jurisdiction=uk" in out
    assert "1 scored" in out
    assert "crashed: 1" in out
    assert "excluded(non-scored): 1" in out
    # worst-of headline = max(structural 10%, text 5%) = 10.00% error.
    assert "Mean error : 10.00%" in out
    assert "Residue reconciliation: OK" in out


def test_uk_bench_report_summary_only_bounds_terminal_output(capsys) -> None:
    result = _BenchResult(
        statute_id="ukpga/2010/4",
        act_type="ukpga",
        year=2010,
        n_effects=120,
        n_effect_rows=120,
        n_enacted_eids=100,
        n_oracle_eids=100,
        n_common=90,
        score=0.9,
        bench_status="OK",
        replay_score=0.8,
        n_ops=1900,
        replay_adjudication_count=2,
        replay_adjudication_kind_counts={"uk_replay_text_match_missing": 2},
        source_parse_observation_count=3,
        source_parse_observation_rule_counts={"uk_source_observed": 3},
        lowering_observation_count=5,
        lowering_observation_rule_counts={"uk_effect_lowered": 5},
        lowering_rejection_count=5,
        lowering_rejection_rule_counts={"uk_effect_lowered": 5},
        blocking_lowering_rejection_count=1,
        blocking_lowering_rejection_rule_counts={"uk_effect_blocked": 1},
        comparison_class="commensurable",
        process_maxrss_kb=196_608,
    )

    uk_bench._print_report([result], "summary", summary_only=True)

    out = capsys.readouterr().out
    assert "=== UK Bench: summary ===" in out
    assert (
        "Enacted-baseline structural-coverage EID score (all provisions, N=1): "
        "avg=90.0% median=90.0%" in out
    )
    assert "Replay structural-coverage EID score (all provisions, regime: " in out
    assert "N=1, ops=1900): avg=80.0%" in out
    assert "Evidence totals:" in out
    assert "source_parse_obs=3" in out
    assert "lowering_rejections=5" in out
    assert "Peak observed process RSS: 192MB after ukpga/2010/4" in out
    assert "Replay adjudication kinds:" not in out
    assert "Worst 1 core rows" not in out


def test_uk_bench_report_summary_only_uses_true_even_median(capsys) -> None:
    low = _BenchResult(
        statute_id="ukpga/2000/1",
        act_type="ukpga",
        year=2000,
        n_effects=1,
        n_enacted_eids=10,
        n_oracle_eids=10,
        n_common=2,
        score=0.2,
        bench_status="OK",
        comparison_class="commensurable",
    )
    high = _BenchResult(
        statute_id="ukpga/2000/2",
        act_type="ukpga",
        year=2000,
        n_effects=1,
        n_enacted_eids=10,
        n_oracle_eids=10,
        n_common=10,
        score=1.0,
        bench_status="OK",
        comparison_class="commensurable",
    )

    uk_bench._print_report([low, high], "summary", summary_only=True)

    out = capsys.readouterr().out
    assert (
        "Enacted-baseline structural-coverage EID score (all provisions, N=2): "
        "avg=60.0% median=60.0%" in out
    )


def test_uk_bench_report_summary_only_shows_core_lane_for_mixed_rows(capsys) -> None:
    core = _BenchResult(
        statute_id="ukpga/2000/1",
        act_type="ukpga",
        year=2000,
        n_effects=1,
        n_enacted_eids=10,
        n_oracle_eids=10,
        n_common=9,
        score=0.9,
        bench_status="OK",
        replay_score=0.8,
        n_ops=100,
        comparison_class="commensurable",
    )
    noncore = _BenchResult(
        statute_id="ukpga/2000/2",
        act_type="ukpga",
        year=2000,
        n_effects=1,
        n_enacted_eids=10,
        n_oracle_eids=10,
        n_common=2,
        score=0.2,
        bench_status="OK",
        replay_score=0.1,
        n_ops=900,
        comparison_class="unapplied_oracle_expansion",
        core_benchmark=False,
    )

    uk_bench._print_report([core, noncore], "summary", summary_only=True)

    out = capsys.readouterr().out
    assert (
        "Enacted-baseline structural-coverage EID score (all provisions, N=2): "
        "avg=55.0% median=55.0%" in out
    )
    assert (
        "Core enacted-baseline structural-coverage EID score (all provisions, N=1): "
        "avg=90.0% median=90.0%" in out
    )
    assert "Replay structural-coverage EID score (all provisions, regime: " in out
    assert "N=2, ops=1000): avg=45.0%" in out
    assert "Core replay structural-coverage EID score (all provisions, N=1, ops=100): avg=80.0%" in out


def test_uk_bench_report_summary_only_shows_core_commencement_lane(capsys) -> None:
    core = _BenchResult(
        statute_id="ukpga/2000/1",
        act_type="ukpga",
        year=2000,
        n_effects=1,
        n_enacted_eids=10,
        n_oracle_eids=10,
        n_common=9,
        score=0.9,
        bench_status="OK",
        replay_score=0.8,
        commencement_score=0.95,
        replay_commencement_score=0.9,
        comparison_class="commensurable",
    )
    noncore = _BenchResult(
        statute_id="ukpga/2000/2",
        act_type="ukpga",
        year=2000,
        n_effects=1,
        n_enacted_eids=10,
        n_oracle_eids=10,
        n_common=2,
        score=0.2,
        bench_status="OK",
        replay_score=0.1,
        commencement_score=0.25,
        replay_commencement_score=0.2,
        comparison_class="commencement_current_projection",
        core_benchmark=False,
    )

    uk_bench._print_report([core, noncore], "summary", summary_only=True)

    out = capsys.readouterr().out
    assert (
        "Enacted-baseline structural-coverage EID score (commenced/in-force, N=2): "
        "avg=60.0% median=60.0%" in out
    )
    assert (
        "Core enacted-baseline structural-coverage EID score (commenced/in-force, N=1): "
        "avg=95.0% median=95.0%" in out
    )
    assert "PRIMARY FIDELITY — Replay structural-coverage EID score (commenced/in-force, " in out
    assert "N=2): avg=55.0%" in out
    assert (
        "Core replay structural-coverage EID score (commenced/in-force, N=1): avg=90.0%" in out
    )


def test_uk_bench_accumulator_keeps_report_rows_memory_bounded() -> None:
    diagnostic = {
        "kind": "replay_bug",
        "rule_id": "uk_test_rule",
        "detail": {"target": "section-1", "payload": "x" * 4096},
    }
    result = _BenchResult(
        statute_id="ukpga/2010/4",
        act_type="ukpga",
        year=2010,
        n_effects=120,
        n_effect_rows=120,
        n_enacted_eids=100,
        n_oracle_eids=100,
        n_common=50,
        score=0.5,
        bench_status="OK",
        replay_score=0.4,
        replay_adjudication_count=1,
        replay_adjudication_kind_counts={"replay_bug": 1},
        replay_adjudications=(diagnostic,),
        effect_diagnostics=(diagnostic,),
        source_parse_observations=(diagnostic,),
        lowering_rejections=(diagnostic,),
        score_witness_rows=(
            _BenchScoreWitnessRow(
                comparison_scope="raw",
                side="only_in_left",
                eid="section-1",
                rank=1,
                category_total=1,
                sample_limit=1,
                truncated=False,
                left_count=1,
                right_count=0,
                common_count=0,
                score_value=0.5,
            ),
        ),
        comparison_class="commensurable",
        duration_s=10.0,
        process_maxrss_kb=512_000,
    )
    acc = uk_bench._BenchRunAccumulator(
        has_commencement=False,
        replay_adjudication_sample_kinds=("replay_bug",),
        replay_adjudication_sample_limit=1,
    )

    acc.feed(result)

    retained = acc.worst_core[0]
    assert retained is not result
    assert retained.statute_id == "ukpga/2010/4"
    assert retained.score == 0.5
    assert retained.replay_score == 0.4
    assert retained.source_parse_observations == ()
    assert retained.effect_diagnostics == ()
    assert retained.lowering_rejections == ()
    assert retained.replay_adjudications == ()
    assert retained.score_witness_rows == ()
    sample_result, sample_record = acc.adjudication_samples["replay_bug"][0]
    assert sample_result.replay_adjudications == ()
    assert sample_record is diagnostic


def test_uk_bench_phase_timing_report_surfaces_slowest_phases(capsys) -> None:
    fast = _BenchResult(
        statute_id="ukpga/2000/1",
        act_type="ukpga",
        year=2000,
        n_effects=1,
        n_enacted_eids=10,
        n_oracle_eids=10,
        n_common=10,
        score=1.0,
        bench_status="OK",
        duration_s=0.5,
        phase_timings={"parse_oracle": 0.25, "replay": 0.10},
    )
    slow = _BenchResult(
        statute_id="ukpga/2010/4",
        act_type="ukpga",
        year=2010,
        n_effects=120,
        n_enacted_eids=100,
        n_oracle_eids=100,
        n_common=90,
        score=0.9,
        bench_status="OK",
        n_ops=1900,
        duration_s=42.25,
        phase_timings={
            "compile_ops": 12.50,
            "replay": 39.75,
            "oracle_align": 3.00,
        },
    )

    uk_bench._print_phase_timing_rows([fast, slow], limit=1)

    output = capsys.readouterr().out
    assert "Phase timing totals:" in output
    assert "rows=2 measured=55.60s row=42.75s" in output
    assert "phases: replay=39.85s compile_ops=12.50s oracle_align=3.00s parse_oracle=0.25s" in output
    assert "Slowest 1 rows by measured phase time:" in output
    assert "ukpga/2010/4" in output
    assert "measured=  55.25s" in output
    assert "row=  42.25s" in output
    assert "ops= 1900" in output
    assert "replay=39.75s" in output
    assert "compile_ops=12.50s" in output
    assert "ukpga/2000/1" not in output


def test_uk_bench_phase_timing_schema_includes_uk_compile_subphases() -> None:
    assert "compile_source_select" in uk_bench._PHASE_TIMING_KEYS
    assert "compile_source_context" in uk_bench._PHASE_TIMING_KEYS
    assert "compile_source_extract_current" in uk_bench._PHASE_TIMING_KEYS
    assert "compile_source_select_enacted" in uk_bench._PHASE_TIMING_KEYS
    assert "compile_lower_effect" in uk_bench._PHASE_TIMING_KEYS
    assert "compile_lower_targets" in uk_bench._PHASE_TIMING_KEYS
    assert "compile_source_pathology" in uk_bench._PHASE_TIMING_KEYS
    assert "phase_compile_source_context_s" in uk_bench._PHASE_TIMING_HEADERS
    assert "phase_compile_lower_targets_s" in uk_bench._PHASE_TIMING_HEADERS
    assert "phase_compile_lower_effect_s" in uk_bench._PHASE_TIMING_HEADERS

    result = _BenchResult(
        statute_id="ukpga/2010/4",
        act_type="ukpga",
        year=2010,
        n_effects=120,
        n_enacted_eids=100,
        n_oracle_eids=100,
        n_common=90,
        score=0.9,
        bench_status="OK",
        duration_s=42.25,
        phase_timings={
            "compile_lower_effect": 3.25,
            "compile_source_context": 1.5,
            "compile_source_extract_current": 0.75,
            "compile_lower_targets": 0.5,
        },
    )

    values = dict(
        zip(
            ("phase_total_s", *uk_bench._PHASE_TIMING_HEADERS),
            uk_bench._phase_timing_csv_values(result),
            strict=True,
        )
    )

    assert values["phase_total_s"] == "6.000"
    assert values["phase_compile_lower_effect_s"] == "3.250"
    assert values["phase_compile_lower_targets_s"] == "0.500"
    assert values["phase_compile_source_context_s"] == "1.500"
    assert values["phase_compile_source_extract_current_s"] == "0.750"
    assert values["phase_compile_source_select_s"] == ""
    assert values["phase_compile_ops_s"] == ""


def test_uk_bench_phase_timing_report_explains_missing_timings(capsys) -> None:
    result = _BenchResult(
        statute_id="ukpga/2000/1",
        act_type="ukpga",
        year=2000,
        n_effects=1,
        n_enacted_eids=10,
        n_oracle_eids=10,
        n_common=10,
        score=1.0,
        bench_status="OK",
    )

    uk_bench._print_phase_timing_rows([result], limit=1)

    assert "No measured phase timings available in this run." in capsys.readouterr().out


def test_uk_bench_text_similarity_skips_levenshtein_for_exact_matches(monkeypatch) -> None:
    uk_bench._cached_short_text_ratio.cache_clear()
    calls: list[tuple[str, str]] = []

    def fake_ratio(left: str, right: str) -> float:
        calls.append((left, right))
        return 0.5

    monkeypatch.setattr(uk_bench.Levenshtein, "ratio", fake_ratio)

    score, n_compared = uk_bench._text_similarity_score(
        {
            "section-1": "same text",
            "section-2": "left text",
            "section-3": "",
        },
        {
            "section-1": "same text",
            "section-2": "right text",
            "section-3": "ignored",
        },
    )

    assert n_compared == 2
    assert score == 0.75
    assert calls == [("left text", "right text")]


def test_uk_bench_text_similarity_caches_repeated_short_pairs(monkeypatch) -> None:
    uk_bench._cached_short_text_ratio.cache_clear()
    calls: list[tuple[str, str]] = []

    def fake_ratio(left: str, right: str) -> float:
        calls.append((left, right))
        return 0.25

    monkeypatch.setattr(uk_bench.Levenshtein, "ratio", fake_ratio)

    score, n_compared = uk_bench._text_similarity_score(
        {
            "section-1": "same normalized source",
            "section-2": "same normalized source",
        },
        {
            "section-1": "same normalized oracle",
            "section-2": "same normalized oracle",
        },
    )

    assert n_compared == 2
    assert score == 0.25
    assert calls == [("same normalized source", "same normalized oracle")]
    assert uk_bench._cached_short_text_ratio.cache_info().hits == 1


def test_uk_bench_text_similarity_does_not_cache_long_pairs(monkeypatch) -> None:
    uk_bench._cached_short_text_ratio.cache_clear()
    calls: list[tuple[int, int]] = []
    long_source = "a" * (uk_bench._TEXT_RATIO_CACHE_MAX_CHARS + 1)
    long_oracle = ("a" * uk_bench._TEXT_RATIO_CACHE_MAX_CHARS) + "b"

    def fake_ratio(left: str, right: str) -> float:
        calls.append((len(left), len(right)))
        return 0.75

    monkeypatch.setattr(uk_bench.Levenshtein, "ratio", fake_ratio)

    score, n_compared = uk_bench._text_similarity_score(
        {"section-1": long_source},
        {"section-1": long_oracle},
    )

    assert n_compared == 1
    assert score == 0.75
    assert calls == [(len(long_source), len(long_oracle))]
    assert uk_bench._cached_short_text_ratio.cache_info().currsize == 0


def test_uk_bench_extract_eid_texts_collects_descendant_text_once() -> None:
    statute = IRStatute(
        statute_id="ukpga/2000/1",
        title="Test",
        body=IRNode(
            kind=IRNodeKind.BODY,
            children=(
                IRNode(
                    kind=IRNodeKind.SECTION,
                    label="1",
                    text="Lead",
                    attrs={"eId": "section-1"},
                    children=(
                        IRNode(
                            kind=IRNodeKind.SUBSECTION,
                            label="1",
                            text="Child text",
                            attrs={"eId": "section-1-1"},
                        ),
                    ),
                ),
            ),
        ),
    )

    assert uk_bench._extract_eid_texts(
        statute,
        {"section-1", "section-1-1"},
    ) == {
        "section-1": "lead child text",
        "section-1-1": "child text",
    }


def test_uk_bench_score_statute_can_skip_text_similarity(monkeypatch) -> None:
    class FakeArchive:
        def get(self, _url: str) -> bytes:
            return b"<xml>" + (b"x" * 200)

    statute = IRStatute(
        statute_id="ukpga/test/1",
        title="Demo",
        body=IRNode(
            kind=IRNodeKind.BODY,
            children=(
                IRNode(
                    kind=IRNodeKind.SECTION,
                    text="Source text",
                    attrs={"eId": "section-1"},
                ),
            ),
        ),
    )

    def fail_text_score(*_args, **_kwargs):
        raise AssertionError("text similarity should be skipped")

    monkeypatch.setattr(uk_bench, "parse_uk_statute_ir_bytes", lambda *args, **kwargs: statute)
    monkeypatch.setattr(
        uk_bench,
        "extract_eid_map_bytes",
        lambda _data: {"eid_map": {"section-1": "section-1"}, "text_map": {"section-1": "oracle"}},
    )
    monkeypatch.setattr(uk_bench, "_load_effect_row_counts", lambda _sid, _archive: (0, 0, {}, 0, {}, ()))
    monkeypatch.setattr(uk_bench, "_text_similarity_score", fail_text_score)

    result = uk_bench._score_statute(
        {
            "statute_id": "ukpga/test/1",
            "type": "ukpga",
            "year": 2025,
            "n_effects": 0,
            "n_effect_feed_pages": 0,
            "enacted_url": "https://www.legislation.gov.uk/ukpga/test/1/enacted/data.xml",
            "current_url": "https://www.legislation.gov.uk/ukpga/test/1/data.xml",
        },
        cast(Farchive, FakeArchive()),
        score_text=False,
    )

    assert result.bench_status == "OK"
    assert result.score == 1.0
    assert result.text_score == -1.0
    assert result.n_text_compared == 0
    assert "score_enacted_eids" in result.phase_timings
    assert "text_score_enacted" not in result.phase_timings


def test_uk_bench_records_successful_commencement_filter_observations(monkeypatch) -> None:
    from lawvm.uk_legislation import effects as effects_mod
    from lawvm.uk_legislation.effects import UKEffectRecord

    class FakeArchive:
        def get(self, _url: str) -> bytes:
            return b"<xml>" + (b"x" * 200)

    statute = IRStatute(
        statute_id="asp/test/1",
        title="Demo",
        body=IRNode(
            kind=IRNodeKind.BODY,
            children=(IRNode(kind=IRNodeKind.SECTION, attrs={"eId": "section-1"}),),
        ),
    )
    effect = UKEffectRecord(
        effect_id="undated-appointed-day",
        effect_type="Appointed Day(s)",
        applied=True,
        requires_applied=False,
        modified="",
        affected_uri="/id/asp/test/1",
        affected_class="ScottishAct",
        affected_year="2025",
        affected_number="1",
        affected_provisions="specified provision(s)",
        affecting_uri="/id/ssi/2025/1",
        affecting_class="ScottishStatutoryInstrument",
        affecting_year="2025",
        affecting_number="1",
        affecting_provisions="art. 2",
        affecting_title="Test Appointed Day Order",
        in_force_dates=[],
    )

    monkeypatch.setattr(uk_bench, "parse_uk_statute_ir_bytes", lambda *args, **kwargs: statute)
    monkeypatch.setattr(
        uk_bench,
        "extract_eid_map_bytes",
        lambda _data: {"eid_map": {"section-1": "section-1"}, "text_map": {}},
    )
    monkeypatch.setattr(
        uk_bench,
        "_load_effect_row_counts",
        lambda _sid, _archive: uk_bench._EffectRowCounts(
            1,
            0,
            {},
            0,
            {},
            (),
            (effect,),
        ),
    )

    def fail_reload(*_args: object, **_kwargs: object) -> list[UKEffectRecord]:
        raise AssertionError("commencement scoring should reuse preloaded effect rows")

    monkeypatch.setattr(
        effects_mod,
        "load_effects_for_statute_from_archive",
        fail_reload,
    )

    result = uk_bench._score_statute(
        {
            "statute_id": "asp/test/1",
            "type": "asp",
            "year": 2025,
            "n_effects": 1,
            "n_effect_feed_pages": 1,
            "enacted_url": "https://www.legislation.gov.uk/asp/test/1/enacted/data.xml",
            "current_url": "https://www.legislation.gov.uk/asp/test/1/data.xml",
        },
        cast(Farchive, FakeArchive()),
        do_commencement=True,
    )

    assert result.commencement_score == -1.0
    assert result.effect_feed_observation_count == 1
    assert result.effect_feed_observation_rule_counts == {
        "uk_commencement_undated_effects_block_self_commencement": 1,
    }


def test_uk_bench_score_witness_helper_is_bounded_and_deterministic() -> None:
    rows = uk_bench._build_eid_score_witness_rows(
        comparison_scope="raw",
        left_side="only_in_enacted",
        left_eids={"section-3", "section-1", "section-2", "section-4"},
        right_eids={"section-2", "section-5"},
        sample_limit=2,
    )

    assert [(row.side, row.eid, row.rank) for row in rows] == [
        ("only_in_enacted", "section-1", 1),
        ("only_in_enacted", "section-3", 2),
        ("only_in_oracle", "section-5", 1),
    ]
    assert rows[0].category_total == 3
    assert rows[0].sample_limit == 2
    assert rows[0].truncated is True
    assert rows[0].left_count == 4
    assert rows[0].right_count == 2
    assert rows[0].common_count == 1
    assert rows[0].score_value == 0.25


def test_uk_bench_effect_feed_rows_without_blocking_default_to_rejections(monkeypatch) -> None:
    def fake_load_effects(statute_id, archive, *, parse_rejections_out=None):
        del archive
        assert statute_id == "ukpga/2000/1"
        assert parse_rejections_out is not None
        parse_rejections_out.extend(
            (
                {"rule_id": "legacy_feed_parse_row"},
                {"rule_id": "feed_observation", "blocking": False},
                {"rule_id": "record_observation", "strict_disposition": "record"},
            )
        )
        return [object()]

    monkeypatch.setattr(
        "lawvm.uk_legislation.effects.load_effects_for_statute_from_archive",
        fake_load_effects,
    )

    counts = uk_bench._load_effect_row_counts("ukpga/2000/1", cast(Farchive, object()))

    assert counts.n_effect_rows == 1
    assert counts.rejection_count == 1
    assert counts.rejection_rule_counts == {"legacy_feed_parse_row": 1}
    assert counts.observation_count == 3
    assert counts.observation_rule_counts == {
        "feed_observation": 1,
        "legacy_feed_parse_row": 1,
        "record_observation": 1,
    }
    assert counts.observations == (
        {"rule_id": "legacy_feed_parse_row"},
        {"rule_id": "feed_observation", "blocking": False},
        {"rule_id": "record_observation", "strict_disposition": "record"},
    )
    assert len(counts.effects) == 1


def test_uk_bench_source_parse_rejections_are_blocking_subset() -> None:
    rows = [
        {"rule_id": "uk_oracle_xml_parse_rejected", "blocking": True},
        {
            "rule_id": "uk_oracle_xml_parse_observed",
            "strict_disposition": "record",
        },
        {"rule_id": "uk_oracle_xml_parse_note", "blocking": False},
    ]

    assert uk_bench._blocking_source_parse_rows(rows) == (rows[0],)


def test_uk_bench_loads_custom_statute_id_corpus(monkeypatch, tmp_path) -> None:
    corpus = tmp_path / "uk_curated.txt"
    corpus.write_text(
        "# source-complete smoke slice\n"
        "ukpga/1990/42\n"
        "asp/2000/1\n",
        encoding="utf-8",
    )
    monkeypatch.setattr(uk_bench, "_CORPUS_CSV", tmp_path / "missing_default.csv")

    rows = uk_bench._load_corpus_csv(corpus_csv=corpus, types=frozenset({"ukpga"}))

    assert rows == [
        {
            "statute_id": "ukpga/1990/42",
            "type": "ukpga",
            "year": 1990,
            "source_locator_form": "numeric",
            "metadata_statute_id": "",
            "has_enacted": True,
            "has_consolidated": True,
            "n_effects": 0,
            "n_effect_feed_pages": 0,
            "enacted_url": "https://www.legislation.gov.uk/ukpga/1990/42/enacted/data.xml",
            "current_url": "https://www.legislation.gov.uk/ukpga/1990/42/data.xml",
            "enacted_source_status": "unknown",
            "oracle_source_status": "unknown",
            "enacted_source_size": 0,
            "oracle_source_size": 0,
            "enacted_source_sha256": "",
            "oracle_source_sha256": "",
        }
    ]


def test_uk_bench_hydrates_custom_statute_id_corpus_from_default(monkeypatch, tmp_path) -> None:
    default_corpus = tmp_path / "bench_corpus.csv"
    default_corpus.write_text(
        "statute_id,type,year,has_enacted,has_consolidated,n_effects,n_effect_feed_pages,"
        "enacted_source_status,oracle_source_status\n"
        "ukpga/1990/42,ukpga,1990,True,True,1173,24,available,available\n",
        encoding="utf-8",
    )
    curated = tmp_path / "curated.txt"
    curated.write_text("ukpga/1990/42\n", encoding="utf-8")
    monkeypatch.setattr(uk_bench, "_CORPUS_CSV", default_corpus)

    rows = uk_bench._load_corpus_csv(corpus_csv=curated)

    assert rows[0]["n_effects"] == 1173
    assert rows[0]["n_effect_feed_pages"] == 24
    assert rows[0]["enacted_source_status"] == "available"


def test_uk_bench_loads_custom_generated_corpus_csv(tmp_path) -> None:
    corpus = tmp_path / "uk_generated.csv"
    corpus.write_text(
        "statute_id,type,year,has_enacted,has_consolidated,n_effects,n_effect_feed_pages,"
        "enacted_source_status,oracle_source_status,enacted_source_size,oracle_source_size\n"
        "ukpga/1990/42,ukpga,1990,True,True,1173,24,available,available,2285611,3294293\n",
        encoding="utf-8",
    )

    rows = uk_bench._load_corpus_csv(corpus_csv=corpus)

    assert rows[0]["statute_id"] == "ukpga/1990/42"
    assert rows[0]["n_effects"] == 1173
    assert rows[0]["n_effect_feed_pages"] == 24
    assert rows[0]["enacted_source_status"] == "available"
    assert rows[0]["oracle_source_size"] == 3294293


def test_uk_bench_curated_sample_keeps_only_source_complete_rows() -> None:
    rows = [
        {
            "statute_id": "ukpga/1990/42",
            "type": "ukpga",
            "year": 1990,
            "n_effect_feed_pages": 24,
            "enacted_source_status": "available",
            "oracle_source_status": "available",
        },
        {
            "statute_id": "ukpga/1991/1",
            "type": "ukpga",
            "year": 1991,
            "n_effect_feed_pages": 1,
            "enacted_source_status": "missing",
            "oracle_source_status": "available",
        },
        {
            "statute_id": "asp/2000/1",
            "type": "asp",
            "year": 2000,
            "n_effect_feed_pages": 0,
            "enacted_source_status": "available",
            "oracle_source_status": "available",
        },
    ]

    selected = uk_bench._stratified_source_complete_sample(cast(list[dict[str, object]], rows), size=10)

    assert [row["statute_id"] for row in selected] == ["asp/2000/1", "ukpga/1990/42"]


def test_uk_bench_corpus_source_closure_summary_separates_affecting_xml(
    monkeypatch,
) -> None:
    from lawvm.uk_legislation import effects as uk_effects_model

    def make_effect(
        effect_id: str,
        *,
        effect_type: str,
        affecting_number: str,
        applied: bool = True,
    ) -> uk_effects_model.UKEffectRecord:
        return uk_effects_model.UKEffectRecord(
            effect_id=effect_id,
            effect_type=effect_type,
            applied=applied,
            requires_applied=False,
            modified="2026-01-01",
            affected_uri="",
            affected_class="UnitedKingdomPublicGeneralAct",
            affected_year="2000",
            affected_number="1",
            affected_provisions="s. 1",
            affecting_uri="",
            affecting_class="UnitedKingdomPublicGeneralAct",
            affecting_year="2020",
            affecting_number=affecting_number,
            affecting_provisions="s. 1",
            affecting_title="Affecting Act",
        )

    effect_rows = {
        "ukpga/2000/1": [
            make_effect("eff-1", effect_type="inserted", affecting_number="1"),
            make_effect(
                "eff-2",
                effect_type="commencement order",
                affecting_number="9",
            ),
        ],
        "ukpga/2000/2": [
            make_effect("eff-3", effect_type="inserted", affecting_number="2"),
            make_effect("eff-4", effect_type="words substituted", affecting_number="3"),
        ],
    }

    monkeypatch.setattr(
        uk_effects_model,
        "load_effects_for_statute_from_archive",
        lambda statute_id, _archive, parse_rejections_out=None: effect_rows[statute_id],
    )
    monkeypatch.setattr(
        uk_effects_model,
        "get_affecting_act_xml_from_archive",
        lambda act_id, _archive: {
            "ukpga/2020/1": b"x" * 100,
            "ukpga/2020/2": None,
            "ukpga/2020/3": b"<short/>",
        }[act_id],
    )

    entries: tuple[dict[str, object], ...] = (
            {"statute_id": "ukpga/2000/1"},
            {"statute_id": "ukpga/2000/2"},
    )
    summary = uk_bench._corpus_source_closure_summary(
        entries,
        archive=cast(Farchive, object()),
        applicability_mode="effective_date_plus_feed_applied",
    )

    assert summary["effect_row_count"] == 4
    assert summary["required_effect_count"] == 3
    assert summary["required_affecting_act_ref_count"] == 3
    assert summary["unique_required_affecting_act_count"] == 3
    assert summary["row_closure_counts"] == {"full": 1, "missing": 1}
    assert summary["required_affecting_act_source_status_counts"] == {
        "absent": 1,
        "available": 1,
        "too_small": 1,
    }
    assert summary["row_required_affecting_act_ids"] == {
        "ukpga/2000/1": ("ukpga/2020/1",),
        "ukpga/2000/2": ("ukpga/2020/2", "ukpga/2020/3"),
    }


def test_uk_bench_filter_replay_source_closed_entries_keeps_full_or_not_required() -> None:
    rows = [
        {"statute_id": "ukpga/2000/1"},
        {"statute_id": "ukpga/2000/2"},
        {"statute_id": "ukpga/2000/3"},
        {"statute_id": "ukpga/2000/4"},
    ]

    filtered = uk_bench._filter_replay_source_closed_entries(
        cast(list[dict[str, object]], rows),
        source_closure_summary={
            "row_closure_statuses": {
                "ukpga/2000/1": "full",
                "ukpga/2000/2": "partial",
                "ukpga/2000/3": "missing",
                "ukpga/2000/4": "not_required",
            }
        },
    )

    assert filtered == [
        {"statute_id": "ukpga/2000/1"},
        {"statute_id": "ukpga/2000/4"},
    ]


def test_uk_bench_source_closure_gate_requires_base_and_affecting_sources() -> None:
    rows = [
        {
            "statute_id": "ukpga/2000/1",
            "enacted_source_status": "available",
            "oracle_source_status": "available",
            "enacted_source_sha256": "a" * 64,
            "oracle_source_sha256": "b" * 64,
        },
        {
            "statute_id": "ukpga/2000/2",
            "enacted_source_status": "available",
            "oracle_source_status": "too_small",
            "enacted_source_sha256": "e" * 64,
        },
        {
            "statute_id": "ukpga/2000/3",
            "enacted_source_status": "available",
            "oracle_source_status": "available",
            "enacted_source_sha256": "c" * 64,
            "oracle_source_sha256": "d" * 64,
        },
    ]

    violations = uk_bench._source_closure_gate_violations(
        cast(list[dict[str, object]], rows),
        source_closure_summary={
            "row_closure_statuses": {
                "ukpga/2000/1": "full",
                "ukpga/2000/2": "full",
                "ukpga/2000/3": "partial",
            }
        },
    )

    assert violations == (
        uk_bench.UKSourceClosureViolation(
            statute_id="ukpga/2000/2",
            reason_codes=("oracle_source_hash_missing", "oracle_source_unavailable"),
        ),
        uk_bench.UKSourceClosureViolation(
            statute_id="ukpga/2000/3",
            reason_codes=("affecting_source_closure_partial",),
        ),
    )


def test_uk_bench_source_closure_gate_does_not_treat_unknown_status_as_closed() -> None:
    violations = uk_bench._source_closure_gate_violations(
        [{"statute_id": "ukpga/2000/1"}],
        source_closure_summary={"row_closure_statuses": {"ukpga/2000/1": "full"}},
    )

    assert violations[0].statute_id == "ukpga/2000/1"
    assert violations[0].reason_codes == (
        "enacted_source_hash_missing",
        "enacted_source_unavailable",
        "oracle_source_hash_missing",
        "oracle_source_unavailable",
    )


def test_uk_bench_hard_curated_sample_keeps_source_complete_effectful_heavy_rows() -> None:
    rows = [
        {
            "statute_id": "ukpga/2000/1",
            "type": "ukpga",
            "year": 2000,
            "n_effects": 10,
            "n_effect_feed_pages": 4,
            "enacted_source_status": "available",
            "oracle_source_status": "available",
            "enacted_source_size": 100,
            "oracle_source_size": 100,
        },
        {
            "statute_id": "ukpga/2000/2",
            "type": "ukpga",
            "year": 2000,
            "n_effects": 50,
            "n_effect_feed_pages": 4,
            "enacted_source_status": "available",
            "oracle_source_status": "available",
            "enacted_source_size": 100,
            "oracle_source_size": 100,
        },
        {
            "statute_id": "ukpga/2000/3",
            "type": "ukpga",
            "year": 2000,
            "n_effects": 0,
            "n_effect_feed_pages": 0,
            "enacted_source_status": "available",
            "oracle_source_status": "available",
        },
        {
            "statute_id": "ukpga/2000/4",
            "type": "ukpga",
            "year": 2000,
            "n_effects": 100,
            "n_effect_feed_pages": 4,
            "enacted_source_status": "missing",
            "oracle_source_status": "available",
        },
    ]

    selected = uk_bench._stratified_source_complete_sample(cast(list[dict[str, object]], rows), size=10, hard=True)

    assert [row["statute_id"] for row in selected] == ["ukpga/2000/2", "ukpga/2000/1"]


def test_uk_bench_hard_curated_sample_orders_strata_by_heaviest_available_row() -> None:
    rows = [
        {
            "statute_id": "asc/2020/1",
            "type": "asc",
            "year": 2020,
            "n_effects": 1,
            "n_effect_feed_pages": 1,
            "enacted_source_status": "available",
            "oracle_source_status": "available",
        },
        {
            "statute_id": "ukpga/1990/42",
            "type": "ukpga",
            "year": 1990,
            "n_effects": 1173,
            "n_effect_feed_pages": 24,
            "enacted_source_status": "available",
            "oracle_source_status": "available",
        },
    ]

    selected = uk_bench._stratified_source_complete_sample(cast(list[dict[str, object]], rows), size=1, hard=True)

    assert [row["statute_id"] for row in selected] == ["ukpga/1990/42"]


def test_uk_bench_write_curated_corpus_uses_full_corpus_schema(tmp_path) -> None:
    output = tmp_path / "tight.csv"
    rows = [
        {
            "statute_id": "ukpga/1990/42",
            "type": "ukpga",
            "year": 1990,
            "has_enacted": True,
            "has_consolidated": True,
            "n_effects": 24,
            "n_effect_feed_pages": 24,
            "enacted_url": "https://www.legislation.gov.uk/ukpga/1990/42/enacted/data.xml",
            "current_url": "https://www.legislation.gov.uk/ukpga/1990/42/data.xml",
            "enacted_source_status": "available",
            "oracle_source_status": "available",
            "enacted_source_size": 1,
            "oracle_source_size": 2,
            "enacted_source_sha256": "a",
            "oracle_source_sha256": "b",
        }
    ]

    selected = uk_bench._write_curated_corpus(cast(list[dict[str, object]], rows), output=output, size=1)

    assert selected == rows
    text = output.read_text(encoding="utf-8")
    assert text.startswith(",".join(uk_bench._CORPUS_FIELDNAMES))
    assert "ukpga/1990/42" in text


def test_uk_bench_curated_preset_uses_default_path_and_size(monkeypatch, tmp_path) -> None:
    corpus_csv = tmp_path / "bench_corpus.csv"
    monkeypatch.setattr(uk_bench, "_CORPUS_CSV", corpus_csv)
    args = Namespace(curate_preset="canary", curate_size=None, curate_corpus=None)

    output, size, preset = uk_bench._curated_corpus_request(args)

    assert output == tmp_path / "bench_corpus_smoke.csv"
    assert size == 40
    assert preset == "canary"


def test_uk_bench_modern_curated_preset_uses_modern_path_and_size(monkeypatch, tmp_path) -> None:
    corpus_csv = tmp_path / "bench_corpus.csv"
    monkeypatch.setattr(uk_bench, "_CORPUS_CSV", corpus_csv)
    args = Namespace(curate_preset="modern-tight", curate_size=None, curate_corpus=None)

    output, size, preset = uk_bench._curated_corpus_request(args)

    assert output == tmp_path / "bench_corpus_modern_tight.csv"
    assert size == 200
    assert preset == "modern-tight"


def test_uk_bench_hard_curated_preset_uses_hard_path_and_size(monkeypatch, tmp_path) -> None:
    corpus_csv = tmp_path / "bench_corpus.csv"
    monkeypatch.setattr(uk_bench, "_CORPUS_CSV", corpus_csv)
    args = Namespace(curate_preset="hard-tight", curate_size=None, curate_corpus=None)

    output, size, preset = uk_bench._curated_corpus_request(args)

    assert output == tmp_path / "bench_corpus_hard_tight.csv"
    assert size == 200
    assert preset == "hard-tight"


def test_uk_bench_curated_preset_allows_explicit_output_and_size(tmp_path) -> None:
    explicit_output = tmp_path / "custom.csv"
    args = Namespace(
        curate_preset="stress",
        curate_size=25,
        curate_corpus=str(explicit_output),
    )

    output, size, preset = uk_bench._curated_corpus_request(args)

    assert output == explicit_output
    assert size == 25
    assert preset == "stress"


def test_uk_bench_save_load_round_trips_commencement_scores(monkeypatch, tmp_path, capsys) -> None:
    bench_dir = tmp_path / "runs"
    history_csv = tmp_path / "history.csv"
    monkeypatch.setattr(uk_bench, "_BENCH_DIR", bench_dir)
    monkeypatch.setattr(uk_bench, "_HISTORY_CSV", history_csv)
    result = _BenchResult(
        statute_id="ukpga/2000/1",
        act_type="ukpga",
        year=2000,
        n_effects=2,
        n_effect_feed_pages=2,
        n_effect_rows=7,
        effect_feed_rejection_count=1,
        effect_feed_rejection_rule_counts={"uk_effect_feed_xml_parse_rejected": 1},
        effect_feed_observation_count=3,
        effect_feed_observation_rule_counts={
            "uk_effect_feed_pages_absent_recorded": 2,
            "uk_effect_feed_xml_parse_rejected": 1,
        },
        effect_feed_observations=(
            {
                "rule_id": "uk_effect_feed_xml_parse_rejected",
                "family": "source_pathology",
                "phase": "parse",
                "blocking": True,
            },
            {
                "rule_id": "uk_effect_feed_pages_absent_recorded",
                "family": "source_pathology",
                "phase": "acquisition",
                "strict_disposition": "record",
            },
            {
                "rule_id": "uk_effect_feed_pages_absent_recorded",
                "family": "source_pathology",
                "phase": "acquisition",
                "blocking": False,
            },
        ),
        effect_feed_count_error="ValueError: bad effect feed",
        bench_exception_count=1,
        bench_exception_rule_counts={"uk_bench_unclassified_exception": 1},
        bench_exception_observations=(
            {
                "rule_id": "uk_bench_unclassified_exception",
                "family": "benchmark_execution",
                "phase": "benchmark",
                "statute_id": "ukpga/2000/1",
                "blocking": True,
            },
        ),
        source_parse_rejection_count=1,
        source_parse_rejection_rule_counts={"uk_oracle_xml_parse_rejected": 1},
        source_parse_observation_count=1,
        source_parse_observation_rule_counts={"uk_oracle_xml_parse_rejected": 1},
        source_parse_observations=(
            {
                "rule_id": "uk_oracle_xml_parse_rejected",
                "family": "source_pathology",
                "phase": "parse",
                "blocking": True,
            },
        ),
        effect_diagnostics=(
            {
                "rule_id": "uk_affecting_act_xml_missing_rejected",
                "family": "source_pathology",
                "phase": "acquisition",
                "blocking": True,
            },
            {
                "rule_id": "uk_effect_source_pathology_classified",
                "source_pathology": "missing_extracted_source",
                "blocking": False,
            },
            {
                "rule_id": "uk_manual_compile_frontier_classified",
                "family": "manual_compile_frontier",
                "phase": "lowering",
                "manual_compile_status": "unclassified_frontier",
                "manual_compile_rule_id": "uk_manual_frontier_unclassified",
                "blocking": False,
            },
        ),
        manual_compile_status_counts={"unclassified_frontier": 1},
        manual_compile_rule_counts={"uk_manual_frontier_unclassified": 1},
        enacted_source_status="available",
        oracle_source_status="too_small",
        enacted_source_size=456,
        oracle_source_size=7,
        enacted_source_sha256="enacted-sha",
        oracle_source_sha256="oracle-sha",
        enacted_source_url="https://example.test/ukpga/2000/1/enacted/data.xml",
        oracle_source_url="https://example.test/ukpga/2000/1/data.xml",
        oracle_alignment_changed_count=4,
        oracle_alignment_oracle_assigned_count=3,
        oracle_alignment_local_fallback_count=1,
        oracle_alignment_transparent_wrapper_cleared_count=2,
        oracle_alignment_before_node_count=10,
        oracle_alignment_after_node_count=11,
        oracle_alignment_node_count_mismatch=True,
        oracle_alignment_match_method_counts={"flat": 3, "local_fallback": 1},
        uk_metadata_backfill_enabled=False,
        uk_oracle_alignment_enabled=False,
        uk_metadata_only_effects_enabled=False,
        uk_applicability_mode="effective_date_only",
        uk_authority_mode="source_text_only",
        uk_source_purity_lane="source_backed_effects_assisted",
        uk_source_semantics_clean=True,
        uk_source_first_candidate=False,
        uk_source_first_candidate_reasons=("applicability_selection_not_feed_applied",),
        uk_authority_rejection_count=2,
        uk_authority_rejection_rule_counts={"uk_authority_source_text_only_missing": 2},
        uk_authority_observations=(
            {
                "rule_id": "uk_authority_source_text_only_missing",
                "family": "authority_filter",
                "phase": "lowering",
                "blocking": True,
            },
        ),
        lowering_observation_count=5,
        lowering_observation_rule_counts={
            "uk_effect_payload_missing": 2,
            "uk_effect_lowering_no_ops_rejected": 3,
        },
        lowering_rejection_count=5,
        lowering_rejection_rule_counts={"uk_effect_payload_missing": 2, "uk_effect_lowering_no_ops_rejected": 3},
        blocking_lowering_rejection_count=3,
        blocking_lowering_rejection_rule_counts={"uk_effect_lowering_no_ops_rejected": 3},
        lowering_rejections=(
            {
                "rule_id": "uk_effect_payload_missing",
                "family": "lowering_filter",
                "phase": "lowering",
                "blocking": True,
            },
        ),
        n_enacted_eids=10,
        n_oracle_eids=12,
        n_common=4,
        score=0.4,
        bench_status="OK",
        n_replayed_eids=11,
        n_replay_common=8,
        replay_score=0.8,
        n_ops=3,
        replay_adjudication_count=2,
        replay_adjudication_kind_counts={"uk_replay_target_not_found": 2},
        replay_adjudications=(
            {
                "kind": "uk_replay_target_not_found",
                "message": "Target missing",
                "source_statute": "ukpga/2000/1",
                "op_id": "op-1",
                "detail": {"target": "section:1"},
            },
        ),
        uk_residual_claim_tier="PROVED_REPLAY_BUG",
        uk_residual_claim_kind="uk_replay_target_not_found",
        uk_residual_claim_comparison_class="commensurable",
        uk_residual_claim_core_comparison=True,
        uk_residual_only_in_replayed_count=2,
        uk_residual_only_in_oracle_count=3,
        uk_residual_section_claim_count=1,
        uk_residual_section_claim_emitted=True,
        text_score=0.55,
        n_text_compared=4,
        replay_text_score=0.65,
        commencement_score=0.7,
        n_commenced_eids=5,
        replay_commencement_score=0.9,
        comparison_class="commensurable",
        core_benchmark=False,
        duration_s=12.345,
        process_maxrss_kb=123456,
        phase_timings={
            "compile_ops": 1.25,
            "replay": 2.5,
            "oracle_align": 0.125,
        },
        score_witness_rows=(
            _BenchScoreWitnessRow(
                comparison_scope="raw",
                side="only_in_enacted",
                eid="section-1",
                rank=1,
                category_total=2,
                sample_limit=10,
                truncated=False,
                left_count=10,
                right_count=12,
                common_count=4,
                score_value=0.4,
            ),
        ),
    )

    uk_bench._save_results([result], "demo")
    saved_out = capsys.readouterr().out
    loaded = uk_bench._load_run("demo")
    assert "Score witnesses saved:" in saved_out
    assert "demo.score_witnesses.csv rows=1" in saved_out
    assert "Bench diagnostics saved:" in saved_out
    assert "demo.diagnostics.jsonl rows=11" in saved_out

    with open(bench_dir / "demo.csv", newline="") as handle:
        rows = list(csv.DictReader(handle))
    assert rows[0]["score"] == "0.7000"
    assert rows[0]["raw_score"] == "0.4000"
    assert rows[0]["n_effect_feed_pages"] == "2"
    assert rows[0]["n_effect_rows"] == "7"
    assert rows[0]["effect_feed_rejection_count"] == "1"
    assert json.loads(rows[0]["effect_feed_rejection_rule_counts"]) == {
        "uk_effect_feed_xml_parse_rejected": 1,
    }
    assert rows[0]["effect_feed_observation_count"] == "3"
    assert json.loads(rows[0]["effect_feed_observation_rule_counts"]) == {
        "uk_effect_feed_pages_absent_recorded": 2,
        "uk_effect_feed_xml_parse_rejected": 1,
    }
    assert rows[0]["effect_feed_count_error"] == "ValueError: bad effect feed"
    assert rows[0]["bench_exception_count"] == "1"
    assert json.loads(rows[0]["bench_exception_rule_counts"]) == {
        "uk_bench_unclassified_exception": 1,
    }
    assert json.loads(rows[0]["bench_exception_observations"]) == [
        {
            "rule_id": "uk_bench_unclassified_exception",
            "family": "benchmark_execution",
            "phase": "benchmark",
            "statute_id": "ukpga/2000/1",
            "blocking": True,
        },
    ]
    assert rows[0]["source_parse_rejection_count"] == "1"
    assert json.loads(rows[0]["source_parse_rejection_rule_counts"]) == {
        "uk_oracle_xml_parse_rejected": 1,
    }
    assert rows[0]["source_parse_observation_count"] == "1"
    assert json.loads(rows[0]["source_parse_observation_rule_counts"]) == {
        "uk_oracle_xml_parse_rejected": 1,
    }
    assert rows[0]["enacted_source_status"] == "available"
    assert rows[0]["oracle_source_status"] == "too_small"
    assert rows[0]["enacted_source_size"] == "456"
    assert rows[0]["oracle_source_size"] == "7"
    assert rows[0]["enacted_source_sha256"] == "enacted-sha"
    assert rows[0]["oracle_source_sha256"] == "oracle-sha"
    assert rows[0]["enacted_source_url"] == "https://example.test/ukpga/2000/1/enacted/data.xml"
    assert rows[0]["oracle_source_url"] == "https://example.test/ukpga/2000/1/data.xml"
    assert rows[0]["oracle_alignment_changed_count"] == "4"
    assert rows[0]["oracle_alignment_oracle_assigned_count"] == "3"
    assert rows[0]["oracle_alignment_local_fallback_count"] == "1"
    assert rows[0]["oracle_alignment_transparent_wrapper_cleared_count"] == "2"
    assert rows[0]["oracle_alignment_before_node_count"] == "10"
    assert rows[0]["oracle_alignment_after_node_count"] == "11"
    assert rows[0]["oracle_alignment_node_count_mismatch"] == "1"
    assert json.loads(rows[0]["oracle_alignment_match_method_counts"]) == {
        "flat": 3,
        "local_fallback": 1,
    }
    assert rows[0]["uk_metadata_backfill_enabled"] == "0"
    assert rows[0]["uk_oracle_alignment_enabled"] == "0"
    assert rows[0]["uk_metadata_only_effects_enabled"] == "0"
    assert rows[0]["uk_applicability_mode"] == "effective_date_only"
    assert rows[0]["uk_authority_mode"] == "source_text_only"
    assert rows[0]["uk_source_purity_lane"] == "source_backed_effects_assisted"
    assert rows[0]["uk_source_semantics_clean"] == "1"
    assert rows[0]["uk_source_first_candidate"] == "0"
    assert json.loads(rows[0]["uk_source_first_candidate_reasons"]) == [
        "applicability_selection_not_feed_applied",
    ]
    assert rows[0]["uk_authority_rejection_count"] == "2"
    assert json.loads(rows[0]["uk_authority_rejection_rule_counts"]) == {
        "uk_authority_source_text_only_missing": 2,
    }
    assert rows[0]["lowering_observation_count"] == "5"
    assert json.loads(rows[0]["lowering_observation_rule_counts"]) == {
        "uk_effect_lowering_no_ops_rejected": 3,
        "uk_effect_payload_missing": 2,
    }
    assert rows[0]["lowering_rejection_count"] == "5"
    assert json.loads(rows[0]["lowering_rejection_rule_counts"]) == {
        "uk_effect_lowering_no_ops_rejected": 3,
        "uk_effect_payload_missing": 2,
    }
    assert rows[0]["blocking_lowering_rejection_count"] == "3"
    assert json.loads(rows[0]["blocking_lowering_rejection_rule_counts"]) == {
        "uk_effect_lowering_no_ops_rejected": 3,
    }
    assert rows[0]["replay_adjudication_count"] == "2"
    assert json.loads(rows[0]["replay_adjudication_kind_counts"]) == {
        "uk_replay_target_not_found": 2,
    }
    assert rows[0]["uk_residual_claim_tier"] == "PROVED_REPLAY_BUG"
    assert rows[0]["uk_residual_claim_kind"] == "uk_replay_target_not_found"
    assert rows[0]["uk_residual_claim_comparison_class"] == "commensurable"
    assert rows[0]["uk_residual_claim_core_comparison"] == "1"
    assert rows[0]["uk_residual_only_in_replayed_count"] == "2"
    assert rows[0]["uk_residual_only_in_oracle_count"] == "3"
    assert rows[0]["uk_residual_section_claim_count"] == "1"
    assert rows[0]["uk_residual_section_claim_emitted"] == "1"
    assert rows[0]["replay_commencement_score"] == "0.9000"
    assert rows[0]["duration_s"] == "12.345"
    assert rows[0]["process_maxrss_kb"] == "123456"
    assert rows[0]["phase_total_s"] == "3.875"
    assert rows[0]["phase_compile_ops_s"] == "1.250"
    assert rows[0]["phase_replay_s"] == "2.500"
    assert rows[0]["phase_oracle_align_s"] == "0.125"
    assert rows[0]["phase_parse_oracle_s"] == ""
    assert json.loads(rows[0]["manual_compile_status_counts"]) == {
        "unclassified_frontier": 1,
    }
    assert json.loads(rows[0]["manual_compile_rule_counts"]) == {
        "uk_manual_frontier_unclassified": 1,
    }
    with open(bench_dir / "demo.score_witnesses.csv", newline="") as handle:
        witness_rows = list(csv.DictReader(handle))
    assert witness_rows == [
        {
            "schema": "uk_bench_score_witness.v1",
            "label": "demo",
            "statute_id": "ukpga/2000/1",
            "comparison_scope": "raw",
            "score_formula": "common/max(left,right)",
            "left_label": "enacted",
            "right_label": "oracle",
            "side": "only_in_enacted",
            "eid": "section-1",
            "rank": "1",
            "category_total": "2",
            "sample_limit": "10",
            "truncated": "0",
            "left_count": "10",
            "right_count": "12",
            "common_count": "4",
            "score_value": "0.4000",
            "comparison_class": "commensurable",
            "core_benchmark": "0",
            "enacted_source_status": "available",
            "oracle_source_status": "too_small",
            "enacted_source_size": "456",
            "oracle_source_size": "7",
            "enacted_source_sha256": "enacted-sha",
            "oracle_source_sha256": "oracle-sha",
            "enacted_source_url": "https://example.test/ukpga/2000/1/enacted/data.xml",
            "oracle_source_url": "https://example.test/ukpga/2000/1/data.xml",
            "uk_metadata_backfill_enabled": "0",
            "uk_oracle_alignment_enabled": "0",
            "uk_metadata_only_effects_enabled": "0",
            "uk_applicability_mode": "effective_date_only",
            "uk_authority_mode": "source_text_only",
        }
    ]
    with open(bench_dir / "demo.diagnostics.jsonl", encoding="utf-8") as handle:
        diagnostic_rows = [json.loads(line) for line in handle]
    replay_diagnostic = [
        row for row in diagnostic_rows if row["diagnostic_lane"] == "replay_adjudication"
    ][0]
    assert replay_diagnostic["replay_adjudication_bucket"] == "replay_bug"
    assert [
        (
            row["schema"],
            row["label"],
            row["statute_id"],
            row["diagnostic_lane"],
            row["index"],
            row["rule_id"],
            row["blocking"],
        )
        for row in diagnostic_rows
    ] == [
        (
            "uk_bench_diagnostic.v1",
            "demo",
            "ukpga/2000/1",
            "source_parse",
            0,
            "uk_oracle_xml_parse_rejected",
            True,
        ),
        (
            "uk_bench_diagnostic.v1",
            "demo",
            "ukpga/2000/1",
            "effect_feed",
            0,
            "uk_effect_feed_xml_parse_rejected",
            True,
        ),
        (
            "uk_bench_diagnostic.v1",
            "demo",
            "ukpga/2000/1",
            "effect_feed",
            1,
            "uk_effect_feed_pages_absent_recorded",
            False,
        ),
        (
            "uk_bench_diagnostic.v1",
            "demo",
            "ukpga/2000/1",
            "effect_feed",
            2,
            "uk_effect_feed_pages_absent_recorded",
            False,
        ),
        (
            "uk_bench_diagnostic.v1",
            "demo",
            "ukpga/2000/1",
            "source_acquisition",
            0,
            "uk_affecting_act_xml_missing_rejected",
            True,
        ),
        (
            "uk_bench_diagnostic.v1",
            "demo",
            "ukpga/2000/1",
            "effect_source_pathology",
            0,
            "uk_effect_source_pathology_classified",
            False,
        ),
        (
            "uk_bench_diagnostic.v1",
            "demo",
            "ukpga/2000/1",
            "manual_compile_frontier",
            0,
            "uk_manual_compile_frontier_classified",
            False,
        ),
        (
            "uk_bench_diagnostic.v1",
            "demo",
            "ukpga/2000/1",
            "authority",
            0,
            "uk_authority_source_text_only_missing",
            True,
        ),
        (
            "uk_bench_diagnostic.v1",
            "demo",
            "ukpga/2000/1",
            "lowering",
            0,
            "uk_effect_payload_missing",
            True,
        ),
        (
            "uk_bench_diagnostic.v1",
            "demo",
            "ukpga/2000/1",
            "replay_adjudication",
            0,
            "uk_replay_target_not_found",
            False,
        ),
        (
            "uk_bench_diagnostic.v1",
            "demo",
            "ukpga/2000/1",
            "bench_exception",
            0,
            "uk_bench_unclassified_exception",
            True,
        ),
    ]
    assert diagnostic_rows[0]["record"] == {
        "rule_id": "uk_oracle_xml_parse_rejected",
        "family": "source_pathology",
        "phase": "parse",
        "blocking": True,
    }

    assert len(loaded) == 1
    loaded_result = loaded[0]
    assert loaded_result.score_witness_rows == ()
    assert loaded_result.source_parse_observations == (
        {
            "rule_id": "uk_oracle_xml_parse_rejected",
            "family": "source_pathology",
            "phase": "parse",
            "blocking": True,
        },
    )
    assert loaded_result.effect_diagnostics == (
        {
            "rule_id": "uk_affecting_act_xml_missing_rejected",
            "family": "source_pathology",
            "phase": "acquisition",
            "blocking": True,
        },
        {
            "rule_id": "uk_effect_source_pathology_classified",
            "source_pathology": "missing_extracted_source",
            "blocking": False,
        },
        {
            "rule_id": "uk_manual_compile_frontier_classified",
            "family": "manual_compile_frontier",
            "phase": "lowering",
            "manual_compile_status": "unclassified_frontier",
            "manual_compile_rule_id": "uk_manual_frontier_unclassified",
            "blocking": False,
        },
    )
    assert loaded_result.manual_compile_status_counts == {"unclassified_frontier": 1}
    assert loaded_result.manual_compile_rule_counts == {"uk_manual_frontier_unclassified": 1}
    assert loaded_result.uk_authority_observations == (
        {
            "rule_id": "uk_authority_source_text_only_missing",
            "family": "authority_filter",
            "phase": "lowering",
            "blocking": True,
        },
    )
    assert loaded_result.lowering_rejections == (
        {
            "rule_id": "uk_effect_payload_missing",
            "family": "lowering_filter",
            "phase": "lowering",
            "blocking": True,
        },
    )
    assert loaded_result.replay_adjudications == (
        {
            "kind": "uk_replay_target_not_found",
            "message": "Target missing",
            "source_statute": "ukpga/2000/1",
            "op_id": "op-1",
            "detail": {"target": "section:1"},
        },
    )
    assert loaded_result.uk_residual_claim_tier == "PROVED_REPLAY_BUG"
    assert loaded_result.uk_residual_claim_kind == "uk_replay_target_not_found"
    assert loaded_result.uk_residual_claim_comparison_class == "commensurable"
    assert loaded_result.uk_residual_claim_core_comparison is True
    assert loaded_result.uk_residual_only_in_replayed_count == 2
    assert loaded_result.uk_residual_only_in_oracle_count == 3
    assert loaded_result.uk_residual_section_claim_count == 1
    assert loaded_result.uk_residual_section_claim_emitted is True
    assert loaded_result.score == 0.4
    assert loaded_result.commencement_score == 0.7
    assert loaded_result.n_effect_feed_pages == 2
    assert loaded_result.n_effect_rows == 7
    assert loaded_result.effect_feed_rejection_count == 1
    assert loaded_result.effect_feed_rejection_rule_counts == {
        "uk_effect_feed_xml_parse_rejected": 1,
    }
    assert loaded_result.effect_feed_observation_count == 3
    assert loaded_result.effect_feed_observation_rule_counts == {
        "uk_effect_feed_pages_absent_recorded": 2,
        "uk_effect_feed_xml_parse_rejected": 1,
    }
    assert loaded_result.effect_feed_observations == (
        {
            "rule_id": "uk_effect_feed_xml_parse_rejected",
            "family": "source_pathology",
            "phase": "parse",
            "blocking": True,
        },
        {
            "rule_id": "uk_effect_feed_pages_absent_recorded",
            "family": "source_pathology",
            "phase": "acquisition",
            "strict_disposition": "record",
        },
        {
            "rule_id": "uk_effect_feed_pages_absent_recorded",
            "family": "source_pathology",
            "phase": "acquisition",
            "blocking": False,
        },
    )
    assert loaded_result.effect_feed_count_error == "ValueError: bad effect feed"
    assert loaded_result.bench_exception_count == 1
    assert loaded_result.bench_exception_rule_counts == {
        "uk_bench_unclassified_exception": 1,
    }
    assert loaded_result.bench_exception_observations == (
        {
            "rule_id": "uk_bench_unclassified_exception",
            "family": "benchmark_execution",
            "phase": "benchmark",
            "statute_id": "ukpga/2000/1",
            "blocking": True,
        },
    )
    assert loaded_result.source_parse_rejection_count == 1
    assert loaded_result.source_parse_rejection_rule_counts == {
        "uk_oracle_xml_parse_rejected": 1,
    }
    assert loaded_result.source_parse_observation_count == 1
    assert loaded_result.source_parse_observation_rule_counts == {
        "uk_oracle_xml_parse_rejected": 1,
    }
    assert loaded_result.enacted_source_status == "available"
    assert loaded_result.oracle_source_status == "too_small"
    assert loaded_result.enacted_source_size == 456
    assert loaded_result.oracle_source_size == 7
    assert loaded_result.enacted_source_sha256 == "enacted-sha"
    assert loaded_result.oracle_source_sha256 == "oracle-sha"
    assert loaded_result.enacted_source_url == "https://example.test/ukpga/2000/1/enacted/data.xml"
    assert loaded_result.oracle_source_url == "https://example.test/ukpga/2000/1/data.xml"
    assert loaded_result.oracle_alignment_changed_count == 4
    assert loaded_result.oracle_alignment_oracle_assigned_count == 3
    assert loaded_result.oracle_alignment_local_fallback_count == 1
    assert loaded_result.oracle_alignment_transparent_wrapper_cleared_count == 2
    assert loaded_result.oracle_alignment_before_node_count == 10
    assert loaded_result.oracle_alignment_after_node_count == 11
    assert loaded_result.oracle_alignment_node_count_mismatch is True
    assert loaded_result.oracle_alignment_match_method_counts == {"flat": 3, "local_fallback": 1}
    assert loaded_result.uk_metadata_backfill_enabled is False
    assert loaded_result.uk_oracle_alignment_enabled is False
    assert loaded_result.uk_metadata_only_effects_enabled is False
    assert loaded_result.uk_applicability_mode == "effective_date_only"
    assert loaded_result.uk_authority_mode == "source_text_only"
    assert loaded_result.uk_source_purity_lane == "source_backed_effects_assisted"
    assert loaded_result.uk_source_semantics_clean is True
    assert loaded_result.uk_source_first_candidate is False
    assert loaded_result.uk_source_first_candidate_reasons == (
        "applicability_selection_not_feed_applied",
    )
    assert loaded_result.uk_authority_rejection_count == 2
    assert loaded_result.uk_authority_rejection_rule_counts == {
        "uk_authority_source_text_only_missing": 2,
    }
    assert loaded_result.lowering_rejection_count == 5
    assert loaded_result.lowering_observation_count == 5
    assert loaded_result.lowering_observation_rule_counts == {
        "uk_effect_lowering_no_ops_rejected": 3,
        "uk_effect_payload_missing": 2,
    }
    assert loaded_result.lowering_rejection_rule_counts == {
        "uk_effect_lowering_no_ops_rejected": 3,
        "uk_effect_payload_missing": 2,
    }
    assert loaded_result.blocking_lowering_rejection_count == 3
    assert loaded_result.blocking_lowering_rejection_rule_counts == {
        "uk_effect_lowering_no_ops_rejected": 3,
    }
    assert loaded_result.replay_adjudication_count == 2
    assert loaded_result.replay_adjudication_kind_counts == {
        "uk_replay_target_not_found": 2,
    }
    assert loaded_result.replay_score == 0.8
    assert loaded_result.replay_commencement_score == 0.9
    assert loaded_result.n_commenced_eids == 5
    assert loaded_result.comparison_class == "commensurable"
    assert loaded_result.core_benchmark is False
    assert loaded_result.duration_s == 12.345
    assert loaded_result.process_maxrss_kb == 123456
    assert loaded_result.phase_timings == {
        "compile_ops": 1.25,
        "replay": 2.5,
        "oracle_align": 0.125,
    }


def test_uk_bench_load_legacy_replay_csv_marks_residual_claim_unknown(
    monkeypatch,
    tmp_path,
) -> None:
    bench_dir = tmp_path / "runs"
    bench_dir.mkdir()
    monkeypatch.setattr(uk_bench, "_BENCH_DIR", bench_dir)
    path = bench_dir / "legacy.csv"
    with open(path, "w", newline="") as handle:
        writer = csv.writer(handle)
        writer.writerow(
            [
                "statute_id",
                "act_type",
                "year",
                "n_effects",
                "n_enacted_eids",
                "n_oracle_eids",
                "n_common",
                "score",
                "bench_status",
                "n_replayed_eids",
                "n_replay_common",
                "replay_score",
                "n_ops",
                "replay_error",
                "replay_adjudication_count",
                "replay_adjudication_kind_counts",
            ]
        )
        writer.writerow(
            [
                "ukpga/2000/1",
                "ukpga",
                "2000",
                "1",
                "10",
                "11",
                "9",
                "0.8182",
                "OK",
                "10",
                "8",
                "0.7273",
                "2",
                "",
                "1",
                '{"uk_replay_target_not_found": 1}',
            ]
        )

    loaded = uk_bench._load_run("legacy")

    assert len(loaded) == 1
    assert loaded[0].uk_residual_claim_tier == "UNRESOLVED"
    assert loaded[0].uk_residual_claim_kind == "unknown_legacy_missing"
    assert loaded[0].uk_residual_section_claim_emitted is False


def test_uk_bench_save_results_omits_empty_score_witness_sidecar(monkeypatch, tmp_path) -> None:
    bench_dir = tmp_path / "runs"
    history_csv = tmp_path / "history.csv"
    monkeypatch.setattr(uk_bench, "_BENCH_DIR", bench_dir)
    monkeypatch.setattr(uk_bench, "_HISTORY_CSV", history_csv)
    bench_dir.mkdir()
    stale_sidecar = bench_dir / "empty.score_witnesses.csv"
    stale_sidecar.write_text("stale\n", encoding="utf-8")
    stale_diagnostics = bench_dir / "empty.diagnostics.jsonl"
    stale_diagnostics.write_text("stale\n", encoding="utf-8")
    result = _BenchResult(
        statute_id="ukpga/2000/1",
        act_type="ukpga",
        year=2000,
        n_effects=0,
        n_enacted_eids=1,
        n_oracle_eids=1,
        n_common=1,
        score=1.0,
        bench_status="OK",
    )

    uk_bench._save_results([result], "empty")

    assert (bench_dir / "empty.csv").exists()
    assert not stale_sidecar.exists()
    assert not stale_diagnostics.exists()


def test_uk_bench_history_records_replay_evidence_summary(monkeypatch, tmp_path) -> None:
    bench_dir = tmp_path / "runs"
    history_csv = tmp_path / "history.csv"
    monkeypatch.setattr(uk_bench, "_BENCH_DIR", bench_dir)
    monkeypatch.setattr(uk_bench, "_HISTORY_CSV", history_csv)
    ok_result = _BenchResult(
        statute_id="ukpga/2000/1",
        act_type="ukpga",
        year=2000,
        n_effects=2,
        n_effect_feed_pages=2,
        n_effect_rows=7,
        effect_feed_rejection_count=1,
        effect_feed_rejection_rule_counts={"uk_effect_feed_xml_parse_rejected": 1},
        effect_feed_observation_count=3,
        effect_feed_observation_rule_counts={"uk_effect_feed_pages_absent_recorded": 3},
        source_acquisition_observation_count=2,
        source_acquisition_observation_rule_counts={
            "uk_affecting_act_xml_cached_recorded": 2,
        },
        uk_metadata_backfill_enabled=False,
        uk_oracle_alignment_enabled=False,
        uk_metadata_only_effects_enabled=False,
        uk_applicability_mode="effective_date_only",
        uk_authority_mode="source_text_only",
        uk_authority_rejection_count=2,
        uk_authority_rejection_rule_counts={"uk_authority_source_text_only_missing": 2},
        lowering_observation_count=5,
        lowering_observation_rule_counts={
            "uk_effect_lowering_no_ops_rejected": 3,
            "uk_effect_payload_missing": 2,
        },
        lowering_rejection_count=5,
        lowering_rejection_rule_counts={
            "uk_effect_lowering_no_ops_rejected": 3,
            "uk_effect_payload_missing": 2,
        },
        blocking_lowering_rejection_count=3,
        blocking_lowering_rejection_rule_counts={"uk_effect_lowering_no_ops_rejected": 3},
        n_enacted_eids=10,
        n_oracle_eids=12,
        n_common=4,
        score=0.4,
        bench_status="OK",
        enacted_source_status="available",
        oracle_source_status="available",
        replay_score=0.8,
        n_ops=3,
        replay_adjudication_count=2,
        replay_adjudication_kind_counts={"uk_replay_target_not_found": 2},
        uk_residual_claim_tier="PROVED_REPLAY_BUG",
        uk_residual_claim_kind="uk_replay_target_not_found",
        uk_residual_section_claim_count=1,
        uk_residual_section_claim_emitted=True,
        commencement_score=0.7,
        n_commenced_eids=5,
        comparison_class="commensurable",
        core_benchmark=True,
        process_maxrss_kb=98_304,
        score_witness_rows=(
            _BenchScoreWitnessRow(
                comparison_scope="raw",
                side="only_in_enacted",
                eid="section-1",
                rank=1,
                category_total=1,
                sample_limit=10,
                truncated=False,
                left_count=10,
                right_count=12,
                common_count=4,
                score_value=0.4,
            ),
        ),
    )
    error_result = _BenchResult(
        statute_id="ukpga/2001/2",
        act_type="ukpga",
        year=2001,
        n_effects=0,
        n_enacted_eids=0,
        n_oracle_eids=0,
        n_common=0,
        score=0.0,
        bench_status="ERR",
        enacted_source_status="absent",
        oracle_source_status="available",
        source_parse_rejection_count=1,
        source_parse_rejection_rule_counts={"uk_enacted_xml_parse_rejected": 1},
        source_parse_observation_count=1,
        source_parse_observation_rule_counts={"uk_enacted_xml_parse_rejected": 1},
        effect_feed_rejection_count=2,
        effect_feed_rejection_rule_counts={"uk_effect_feed_count_error": 2},
        effect_feed_observation_count=2,
        effect_feed_observation_rule_counts={"uk_effect_feed_count_error": 2},
        uk_authority_rejection_count=1,
        uk_authority_rejection_rule_counts={"uk_authority_source_text_only_missing": 1},
        lowering_observation_count=1,
        lowering_observation_rule_counts={"uk_effect_payload_missing": 1},
        lowering_rejection_count=1,
        lowering_rejection_rule_counts={"uk_effect_payload_missing": 1},
        blocking_lowering_rejection_count=1,
        blocking_lowering_rejection_rule_counts={"uk_effect_payload_missing": 1},
        replay_error="RuntimeError: replay failed",
        replay_adjudication_count=1,
        replay_adjudication_kind_counts={"uk_replay_error": 1},
        commencement_error="ValueError: commencement failed",
        process_maxrss_kb=196_608,
    )

    uk_bench._save_results([ok_result, error_result], "history-demo")

    with open(history_csv, newline="") as handle:
        rows = list(csv.DictReader(handle))
    assert rows == [
        {
            "label": "history-demo",
            "n_total": "2",
            "n_ok": "1",
            "n_core_ok": "1",
            "row_status_counts": '{"ERR": 1, "OK": 1}',
            "enacted_source_status_counts": '{"absent": 1, "available": 1}',
            "oracle_source_status_counts": '{"available": 2}',
            "score_mode": "commencement",
            "avg_score": "0.7000",
            "n_perfect": "0",
            "avg_raw_score": "0.4000",
            "avg_replay_score": "0.8000",
            "avg_commencement_score": "0.7000",
            "n_commencement_scored": "1",
            "n_replay_scored": "1",
            "n_replay_errors": "1",
            "n_commencement_errors": "1",
            "source_parse_observations": "1",
            "source_parse_observation_rules": '{"uk_enacted_xml_parse_rejected": 1}',
            "source_parse_rejections": "1",
            "source_parse_rejection_rules": '{"uk_enacted_xml_parse_rejected": 1}',
            "effect_source_pathology_counts": "{}",
            "manual_compile_status_counts": "{}",
            "manual_compile_rule_counts": "{}",
            "source_acquisition_observations": "2",
            "source_acquisition_observation_rules": (
                '{"uk_affecting_act_xml_cached_recorded": 2}'
            ),
            "source_acquisition_rejections": "0",
            "source_acquisition_rejection_rules": "{}",
            "bench_exceptions": "0",
            "bench_exception_rules": "{}",
            "effect_feed_observations": "5",
            "effect_feed_observation_rules": (
                '{"uk_effect_feed_count_error": 2, '
                '"uk_effect_feed_pages_absent_recorded": 3}'
            ),
            "effect_feed_rejections": "3",
            "effect_feed_rejection_rules": (
                '{"uk_effect_feed_count_error": 2, '
                '"uk_effect_feed_xml_parse_rejected": 1}'
            ),
            "authority_observations": "0",
            "authority_observation_rules": "{}",
            "authority_rejections": "3",
            "authority_rejection_rules": '{"uk_authority_source_text_only_missing": 3}',
            "lowering_observations": "6",
            "lowering_observation_rules": (
                '{"uk_effect_lowering_no_ops_rejected": 3, '
                '"uk_effect_payload_missing": 3}'
            ),
            "lowering_rejections": "6",
            "lowering_rejection_rules": (
                '{"uk_effect_lowering_no_ops_rejected": 3, '
                '"uk_effect_payload_missing": 3}'
            ),
            "blocking_lowering_rejections": "4",
            "blocking_lowering_rejection_rules": (
                '{"uk_effect_lowering_no_ops_rejected": 3, '
                '"uk_effect_payload_missing": 1}'
            ),
            "replay_adjudications": "3",
            "replay_adjudication_kinds": '{"uk_replay_error": 1, "uk_replay_target_not_found": 2}',
            "replay_adjudication_buckets": '{"replay_bug": 2, "unknown": 1}',
            "uk_residual_claim_tiers": '{"PROVED_REPLAY_BUG": 1, "UNRESOLVED": 1}',
            "uk_residual_claim_kinds": '{"not_run": 1, "uk_replay_target_not_found": 1}',
            "uk_residual_section_claims": "1",
            "score_witness_rows": "1",
            "replay_regimes": (
                '{"metadata_backfill=0;oracle_alignment=0;'
                'metadata_only_effects=0;'
                'applicability=effective_date_only;authority=source_text_only": 1, '
                '"metadata_backfill=1;oracle_alignment=1;metadata_only_effects=1;'
                'applicability=effective_date_plus_feed_applied;authority=current_mixed": 1}'
            ),
            "max_process_maxrss_kb": "196608",
            "max_process_maxrss_statute_id": "ukpga/2001/2",
            "timestamp": rows[0]["timestamp"],
        }
    ]


def test_uk_bench_history_records_all_source_failed_runs(monkeypatch, tmp_path) -> None:
    bench_dir = tmp_path / "runs"
    history_csv = tmp_path / "history.csv"
    monkeypatch.setattr(uk_bench, "_BENCH_DIR", bench_dir)
    monkeypatch.setattr(uk_bench, "_HISTORY_CSV", history_csv)
    no_oracle = _BenchResult(
        statute_id="ukpga/2000/1",
        act_type="ukpga",
        year=2000,
        n_effects=0,
        n_enacted_eids=0,
        n_oracle_eids=0,
        n_common=0,
        score=0.0,
        bench_status="NO_ORACLE",
        enacted_source_status="available",
        oracle_source_status="too_small",
        uk_metadata_backfill_enabled=False,
        uk_oracle_alignment_enabled=False,
        uk_metadata_only_effects_enabled=False,
        uk_applicability_mode="effective_date_only",
        uk_authority_mode="source_text_only",
    )
    no_enacted = _BenchResult(
        statute_id="ukpga/2001/2",
        act_type="ukpga",
        year=2001,
        n_effects=0,
        n_enacted_eids=0,
        n_oracle_eids=0,
        n_common=0,
        score=0.0,
        bench_status="NO_ENACTED",
        enacted_source_status="absent",
        oracle_source_status="available",
    )

    uk_bench._save_results([no_oracle, no_enacted], "source-failed")

    with open(history_csv, newline="") as handle:
        rows = list(csv.DictReader(handle))
    assert len(rows) == 1
    assert rows[0]["label"] == "source-failed"
    assert rows[0]["n_total"] == "2"
    assert rows[0]["n_ok"] == "0"
    assert rows[0]["score_mode"] == "none"
    assert rows[0]["avg_score"] == ""
    assert rows[0]["row_status_counts"] == '{"NO_ENACTED": 1, "NO_ORACLE": 1}'
    assert rows[0]["enacted_source_status_counts"] == '{"absent": 1, "available": 1}'
    assert rows[0]["oracle_source_status_counts"] == '{"available": 1, "too_small": 1}'
    assert rows[0]["replay_regimes"] == (
        '{"metadata_backfill=0;oracle_alignment=0;metadata_only_effects=0;'
        'applicability=effective_date_only;authority=source_text_only": 1, '
        '"metadata_backfill=1;oracle_alignment=1;metadata_only_effects=1;'
        'applicability=effective_date_plus_feed_applied;authority=current_mixed": 1}'
    )


def test_uk_bench_show_history_formats_legacy_and_current_segments(monkeypatch, tmp_path, capsys) -> None:
    history_csv = tmp_path / "history.csv"
    monkeypatch.setattr(uk_bench, "_HISTORY_CSV", history_csv)
    with open(history_csv, "w", newline="") as handle:
        writer = csv.writer(handle)
        writer.writerow(["label", "n_total", "n_ok", "avg_score", "n_perfect", "timestamp"])
        writer.writerow(["legacy", "10", "8", "0.5000", "3", "2026-05-01 10:00"])
        writer.writerow(list(uk_bench._HISTORY_HEADERS))
        writer.writerow([
            "current",
            "2",
            "1",
            "1",
            '{"ERR": 1, "OK": 1}',
            '{"absent": 1, "available": 1}',
            '{"available": 2}',
            "commencement",
            "0.7000",
            "0",
            "0.4000",
            "0.8000",
            "0.7000",
            "1",
            "1",
            "1",
            "1",
            "1",
            '{"uk_oracle_xml_parse_rejected": 1}',
            "1",
            '{"uk_oracle_xml_parse_rejected": 1}',
            '{"missing_extracted_source": 2}',
            '{"manual_compile_candidate": 2}',
            '{"uk_manual_compile_heading_candidate": 2}',
            "3",
            (
                '{"uk_affecting_act_xml_cached_recorded": 1, '
                '"uk_affecting_act_xml_missing_rejected": 2}'
            ),
            "2",
            '{"uk_affecting_act_xml_missing_rejected": 2}',
            "1",
            '{"uk_bench_unclassified_exception": 1}',
            "3",
            '{"uk_effect_feed_pages_absent_recorded": 3}',
            "1",
            '{"uk_effect_feed_xml_parse_rejected": 1}',
            "0",
            "{}",
            "2",
            '{"uk_authority_source_text_only_missing": 2}',
            "5",
            '{"uk_effect_lowering_no_ops_rejected": 3, "uk_effect_payload_missing": 2}',
            "5",
            '{"uk_effect_lowering_no_ops_rejected": 3, "uk_effect_payload_missing": 2}',
            "3",
            '{"uk_effect_lowering_no_ops_rejected": 3}',
            "2",
            '{"uk_replay_target_not_found": 2}',
            '{"replay_bug": 2}',
            '{"PROVED_REPLAY_BUG": 1}',
            '{"uk_replay_target_not_found": 1}',
            "1",
            "1",
            '{"metadata_backfill=0;oracle_alignment=0;metadata_only_effects=1;applicability=effective_date_only;authority=source_text_only": 1}',
            "196608",
            "ukpga/2001/2",
            "2026-05-02 10:00",
        ])

    uk_bench._show_history()

    out = capsys.readouterr().out
    assert "=== UK Bench History ===" in out
    assert "legacy: score=50.0% ok=8/10 perfect=3 at=2026-05-01 10:00 schema=legacy" in out
    assert (
        "current: score=70.0% mode=commencement ok=1/2 core=1 perfect=0 "
        "raw=40.0% replay=80.0% commencement=70.0% witness_rows=1 "
        "max_rss=192MB rss_row=ukpga/2001/2 at=2026-05-02 10:00"
    ) in out
    assert (
        "evidence: source_parse_obs=1 source_parse_rejections=1 "
        "source_acquisition_obs=3 source_acquisition_rejections=2 "
        "bench_exceptions=1 feed_obs=3 "
        "feed_rejections=1 authority_obs=0 authority_blocking_rejections=2 "
        "lowering_obs=5 lowering_rejections=5 blocking_lowering=3 "
        "adjudications=2 residual_section_claims=1"
    ) in out
    assert (
        'source_status: rows={"ERR": 1, "OK": 1} '
        'enacted={"absent": 1, "available": 1} oracle={"available": 2}'
    ) in out
    assert 'feed_observation_rules: {"uk_effect_feed_pages_absent_recorded": 3}' in out
    assert 'feed_rejection_rules: {"uk_effect_feed_xml_parse_rejected": 1}' in out
    assert 'source_parse_observation_rules: {"uk_oracle_xml_parse_rejected": 1}' in out
    assert 'source_parse_rejection_rules: {"uk_oracle_xml_parse_rejected": 1}' in out
    assert 'effect_source_pathology_counts: {"missing_extracted_source": 2}' in out
    assert 'manual_compile_status_counts: {"manual_compile_candidate": 2}' in out
    assert 'manual_compile_rule_counts: {"uk_manual_compile_heading_candidate": 2}' in out
    assert (
        'source_acquisition_observation_rules: {"uk_affecting_act_xml_cached_recorded": 1, '
        '"uk_affecting_act_xml_missing_rejected": 2}'
    ) in out
    assert 'source_acquisition_rejection_rules: {"uk_affecting_act_xml_missing_rejected": 2}' in out
    assert 'bench_exception_rules: {"uk_bench_unclassified_exception": 1}' in out
    assert 'authority_blocking_rejection_rules: {"uk_authority_source_text_only_missing": 2}' in out
    assert (
        'lowering_observation_rules: {"uk_effect_lowering_no_ops_rejected": 3, '
        '"uk_effect_payload_missing": 2}'
    ) in out
    assert (
        'lowering_rejection_rules: {"uk_effect_lowering_no_ops_rejected": 3, '
        '"uk_effect_payload_missing": 2}'
    ) in out
    assert 'blocking_lowering_rejection_rules: {"uk_effect_lowering_no_ops_rejected": 3}' in out
    assert 'replay_adjudication_kinds: {"uk_replay_target_not_found": 2}' in out
    assert 'replay_adjudication_buckets: {"replay_bug": 2}' in out
    assert 'uk_residual_claim_tiers: {"PROVED_REPLAY_BUG": 1}' in out
    assert 'uk_residual_claim_kinds: {"uk_replay_target_not_found": 1}' in out
    assert "regimes:" in out


def test_uk_bench_main_history_uses_formatted_renderer(monkeypatch, tmp_path, capsys) -> None:
    history_csv = tmp_path / "history.csv"
    monkeypatch.setattr(uk_bench, "_HISTORY_CSV", history_csv)
    with open(history_csv, "w", newline="") as handle:
        writer = csv.writer(handle)
        writer.writerow(["label", "n_total", "n_ok", "avg_score", "n_perfect", "timestamp"])
        writer.writerow(["legacy", "10", "8", "0.5000", "3", "2026-05-01 10:00"])

    uk_bench.main(Namespace(history=True))

    out = capsys.readouterr().out
    assert "=== UK Bench History ===" in out
    assert "legacy: score=50.0% ok=8/10 perfect=3 at=2026-05-01 10:00 schema=legacy" in out
    assert "label,n_total,n_ok,avg_score,n_perfect,timestamp" not in out


def test_uk_bench_history_appends_one_current_header_after_legacy_segment(
    monkeypatch,
    tmp_path,
) -> None:
    bench_dir = tmp_path / "runs"
    history_csv = tmp_path / "history.csv"
    monkeypatch.setattr(uk_bench, "_BENCH_DIR", bench_dir)
    monkeypatch.setattr(uk_bench, "_HISTORY_CSV", history_csv)
    with open(history_csv, "w", newline="") as handle:
        writer = csv.writer(handle)
        writer.writerow(["label", "n_total", "n_ok", "avg_score", "n_perfect", "timestamp"])
        writer.writerow(["legacy", "10", "8", "0.5000", "3", "2026-05-01 10:00"])

    result = _BenchResult(
        statute_id="ukpga/2000/1",
        act_type="ukpga",
        year=2000,
        n_effects=1,
        n_enacted_eids=2,
        n_oracle_eids=2,
        n_common=1,
        score=0.5,
        bench_status="OK",
    )

    uk_bench._save_results([result], "current-1")
    uk_bench._save_results([result], "current-2")

    with open(history_csv, newline="") as handle:
        raw_rows = list(csv.reader(handle))
    assert raw_rows.count(list(uk_bench._HISTORY_HEADERS)) == 1
    assert [schema for schema, _row in uk_bench._history_rows()] == [
        "legacy",
        "current",
        "current",
    ]


def test_uk_bench_history_reads_previous_current_header_without_adjudication_buckets(
    monkeypatch,
    tmp_path,
) -> None:
    history_csv = tmp_path / "history.csv"
    monkeypatch.setattr(uk_bench, "_HISTORY_CSV", history_csv)
    previous_current_header = [
        field
        for field in uk_bench._HISTORY_HEADERS
        if field
        not in {
            "replay_adjudication_buckets",
            "effect_feed_rejection_rules",
            "uk_residual_claim_tiers",
            "uk_residual_claim_kinds",
            "uk_residual_section_claims",
            "max_process_maxrss_kb",
            "max_process_maxrss_statute_id",
        }
    ]
    previous_current_row = [
        "previous-current",
        "1",
        "1",
        "1",
        '{"OK": 1}',
        '{"available": 1}',
        '{"available": 1}',
        "raw",
        "1.0000",
        "1",
        "1.0000",
        "1.0000",
        "",
        "0",
        "1",
        "0",
        "0",
        "0",
        "{}",
        "0",
        "{}",
        "{}",
        "{}",
        "{}",
        "0",
        "{}",
        "0",
        "{}",
        "0",
        "{}",
        "0",
        "{}",
        "0",
        "0",
        "{}",
        "0",
        "{}",
        "0",
        "{}",
        "0",
        "{}",
        "0",
        "{}",
        "1",
        '{"uk_replay_target_not_found": 1}',
        "0",
        "{}",
        "2026-05-02 10:00",
    ]
    assert len(previous_current_row) == len(previous_current_header)
    with open(history_csv, "w", newline="") as handle:
        writer = csv.writer(handle)
        writer.writerow(previous_current_header)
        writer.writerow(previous_current_row)

    rows = uk_bench._history_rows()

    assert rows[0][0] == "current"
    assert rows[0][1]["label"] == "previous-current"
    assert rows[0][1].get("effect_feed_rejection_rules", "") == ""
    assert rows[0][1].get("replay_adjudication_buckets", "") == ""


def test_uk_bench_history_formats_incremental_current_headers(monkeypatch, tmp_path, capsys) -> None:
    history_csv = tmp_path / "history.csv"
    monkeypatch.setattr(uk_bench, "_HISTORY_CSV", history_csv)
    previous_current_header = [
        field
        for field in uk_bench._HISTORY_HEADERS
        if field
        not in {
            "effect_feed_rejection_rules",
            "max_process_maxrss_kb",
            "max_process_maxrss_statute_id",
        }
    ]
    row: dict[str, str] = {str(field): "" for field in previous_current_header}
    row.update(
        {
            "label": "previous-current",
            "n_total": "2",
            "n_ok": "1",
            "n_core_ok": "1",
            "row_status_counts": '{"OK": 2}',
            "enacted_source_status_counts": '{"available": 2}',
            "oracle_source_status_counts": '{"available": 2}',
            "score_mode": "raw",
            "avg_score": "0.7500",
            "n_perfect": "0",
            "avg_raw_score": "0.7500",
            "avg_replay_score": "0.8000",
            "score_witness_rows": "4",
            "replay_regimes": '{"metadata_backfill=1": 2}',
            "timestamp": "2026-05-18 22:50",
        }
    )
    with open(history_csv, "w", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=previous_current_header)
        writer.writeheader()
        writer.writerow(row)

    rows = uk_bench._history_rows()
    uk_bench._show_history()

    out = capsys.readouterr().out
    assert rows[0][0] == "current"
    assert "previous-current: score=75.0% mode=raw ok=1/2" in out
    assert "max_rss=n/a rss_row=n/a" in out
    assert "label=previous-current" not in out


def test_uk_bench_corpus_csv_load_preserves_source_state(monkeypatch, tmp_path) -> None:
    corpus_csv = tmp_path / "bench_corpus.csv"
    monkeypatch.setattr(uk_bench, "_CORPUS_CSV", corpus_csv)
    with open(corpus_csv, "w", newline="") as handle:
        writer = csv.DictWriter(
            handle,
            fieldnames=[
                "statute_id",
                "type",
                "year",
                "has_enacted",
                "has_consolidated",
                "n_effects",
                "n_effect_feed_pages",
                "enacted_url",
                "current_url",
                "enacted_source_status",
                "oracle_source_status",
                "enacted_source_size",
                "oracle_source_size",
                "enacted_source_sha256",
                "oracle_source_sha256",
            ],
        )
        writer.writeheader()
        writer.writerow(
            {
                "statute_id": "ukpga/2000/1",
                "type": "ukpga",
                "year": "2000",
                "has_enacted": "True",
                "has_consolidated": "True",
                "n_effects": "3",
                "n_effect_feed_pages": "2",
                "enacted_url": "archive://uk/ukpga/2000/1/enacted/data.xml",
                "current_url": "archive://uk/ukpga/2000/1/data.xml",
                "enacted_source_status": "available",
                "oracle_source_status": "too_small",
                "enacted_source_size": "456",
                "oracle_source_size": "7",
                "enacted_source_sha256": "enacted-sha",
                "oracle_source_sha256": "oracle-sha",
            }
        )

    loaded = uk_bench._load_corpus_csv()

    assert loaded == [
        {
            "statute_id": "ukpga/2000/1",
            "type": "ukpga",
            "year": 2000,
            "source_locator_form": "numeric",
            "metadata_statute_id": "",
            "has_enacted": True,
            "has_consolidated": True,
            "n_effects": 3,
            "n_effect_feed_pages": 2,
            "enacted_url": "archive://uk/ukpga/2000/1/enacted/data.xml",
            "current_url": "archive://uk/ukpga/2000/1/data.xml",
            "enacted_source_status": "available",
            "oracle_source_status": "too_small",
            "enacted_source_size": 456,
            "oracle_source_size": 7,
            "enacted_source_sha256": "enacted-sha",
            "oracle_source_sha256": "oracle-sha",
        }
    ]


def test_uk_bench_corpus_row_accepts_regnal_leaf_source_id() -> None:
    entry = uk_bench._uk_corpus_entry_from_row(
        {
            "statute_id": "ukpga/Eliz2/3-4/18",
            "type": "ukpga",
            "year": "1955",
            "metadata_statute_id": "ukpga/1955/18",
            "enacted_source_status": "available",
            "oracle_source_status": "available",
        }
    )

    assert entry["statute_id"] == "ukpga/Eliz2/3-4/18"
    assert entry["year"] == 1955
    assert entry["source_locator_form"] == "regnal"
    assert entry["metadata_statute_id"] == "ukpga/1955/18"
    assert entry["enacted_url"] == (
        "https://www.legislation.gov.uk/ukpga/Eliz2/3-4/18/enacted/data.xml"
    )
    assert entry["current_url"] == "https://www.legislation.gov.uk/ukpga/Eliz2/3-4/18/data.xml"


def test_uk_bench_build_corpus_csv_writes_source_urls(monkeypatch, tmp_path, capsys) -> None:
    corpus_csv = tmp_path / "bench_corpus.csv"
    monkeypatch.setattr(uk_bench, "_CORPUS_CSV", corpus_csv)
    monkeypatch.setattr(
        uk_bench,
        "_build_corpus_index",
        lambda archive, *, types=None: [
            {
                "statute_id": "ukpga/2000/1",
                "type": "ukpga",
                "year": 2000,
                "has_enacted": True,
                "has_consolidated": True,
                "n_effects": 3,
                "n_effect_feed_pages": 2,
                "enacted_url": "archive://uk/ukpga/2000/1/enacted/data.xml",
                "current_url": "archive://uk/ukpga/2000/1/data.xml",
                "enacted_source_status": "available",
                "oracle_source_status": "too_small",
                "enacted_source_size": 456,
                "oracle_source_size": 7,
                "enacted_source_sha256": "enacted-sha",
                "oracle_source_sha256": "oracle-sha",
            }
        ],
    )

    uk_bench._build_corpus_csv(cast(Farchive, object()))

    with open(corpus_csv, newline="") as handle:
        rows = list(csv.DictReader(handle))
    assert rows[0]["enacted_url"] == "archive://uk/ukpga/2000/1/enacted/data.xml"
    assert rows[0]["current_url"] == "archive://uk/ukpga/2000/1/data.xml"
    assert rows[0]["enacted_source_sha256"] == "enacted-sha"
    assert rows[0]["oracle_source_sha256"] == "oracle-sha"
    assert "Written:" in capsys.readouterr().out


def test_uk_bench_compare_prints_primary_score_modes(monkeypatch, tmp_path, capsys) -> None:
    raw = _BenchResult(
        statute_id="ukpga/2000/1",
        act_type="ukpga",
        year=2000,
        n_effects=1,
        enacted_source_status="available",
        oracle_source_status="available",
        source_parse_rejection_count=1,
        source_parse_rejection_rule_counts={"uk_oracle_xml_parse_rejected": 1},
        source_parse_observation_count=1,
        source_parse_observation_rule_counts={"uk_oracle_xml_parse_rejected": 1},
        effect_feed_rejection_count=1,
        effect_feed_rejection_rule_counts={"uk_effect_feed_xml_parse_rejected": 1},
        effect_feed_observation_count=2,
        effect_feed_observation_rule_counts={"uk_effect_feed_pages_absent_recorded": 2},
        oracle_alignment_changed_count=1,
        oracle_alignment_oracle_assigned_count=1,
        oracle_alignment_match_method_counts={"flat": 1},
        oracle_alignment_before_node_count=10,
        oracle_alignment_after_node_count=11,
        n_enacted_eids=10,
        n_oracle_eids=10,
        n_common=5,
        score=0.5,
        bench_status="OK",
        comparison_class="commensurable",
        text_score=0.4,
        replay_text_score=0.5,
        phase_timings={"compile_ops": 2.0, "replay": 3.0},
    )
    commencement = _BenchResult(
        statute_id="ukpga/2000/1",
        act_type="ukpga",
        year=2000,
        n_effects=1,
        enacted_source_status="available",
        oracle_source_status="available",
        enacted_source_size=456,
        oracle_source_size=789,
        enacted_source_sha256="enacted-sha",
        oracle_source_sha256="oracle-sha",
        enacted_source_url="https://example.test/ukpga/2000/1/enacted/data.xml",
        oracle_source_url="https://example.test/ukpga/2000/1/data.xml",
        effect_feed_observation_count=1,
        effect_feed_observation_rule_counts={"uk_effect_feed_pages_absent_recorded": 1},
        effect_source_pathology_counts={"missing_extracted_source": 1},
        uk_metadata_backfill_enabled=False,
        uk_oracle_alignment_enabled=False,
        uk_applicability_mode="effective_date_only",
        uk_authority_mode="source_text_only",
        uk_authority_rejection_count=1,
        uk_authority_rejection_rule_counts={"uk_authority_source_text_only_missing": 1},
        replay_adjudication_count=1,
        replay_adjudication_kind_counts={"uk_replay_target_not_found": 1},
        lowering_observation_count=2,
        lowering_observation_rule_counts={"uk_effect_lowering_no_ops_rejected": 2},
        lowering_rejection_count=2,
        lowering_rejection_rule_counts={"uk_effect_lowering_no_ops_rejected": 2},
        blocking_lowering_rejection_count=2,
        blocking_lowering_rejection_rule_counts={"uk_effect_lowering_no_ops_rejected": 2},
        oracle_alignment_changed_count=3,
        oracle_alignment_local_fallback_count=1,
        oracle_alignment_transparent_wrapper_cleared_count=1,
        oracle_alignment_match_method_counts={"local_fallback": 1, "transparent_wrapper_cleared": 1},
        oracle_alignment_before_node_count=12,
        oracle_alignment_after_node_count=12,
        n_enacted_eids=10,
        n_oracle_eids=10,
        n_common=8,
        score=0.8,
        bench_status="OK",
        comparison_class="commensurable",
        commencement_score=0.7,
        n_commenced_eids=4,
        text_score=0.45,
        replay_text_score=0.65,
        phase_timings={"compile_ops": 1.5, "replay": 6.0, "oracle_align": 1.0},
    )
    raw_only = _BenchResult(
        statute_id="ukpga/2001/2",
        act_type="ukpga",
        year=2001,
        n_effects=1,
        enacted_source_status="available",
        oracle_source_status="too_small",
        effect_feed_rejection_count=2,
        effect_feed_rejection_rule_counts={"uk_effect_feed_locator_payload_missing_rejected": 2},
        lowering_observation_count=1,
        lowering_observation_rule_counts={"uk_effect_payload_missing": 1},
        lowering_rejection_count=1,
        lowering_rejection_rule_counts={"uk_effect_payload_missing": 1},
        oracle_alignment_node_count_mismatch=True,
        n_enacted_eids=10,
        n_oracle_eids=10,
        n_common=6,
        score=0.6,
        bench_status="OK",
        comparison_class="collapsed_subtree_oracle_shape",
        core_benchmark=False,
    )
    new_only = _BenchResult(
        statute_id="ukpga/2002/3",
        act_type="ukpga",
        year=2002,
        n_effects=1,
        enacted_source_status="available",
        oracle_source_status="absent",
        uk_metadata_backfill_enabled=False,
        uk_oracle_alignment_enabled=False,
        uk_applicability_mode="effective_date_only",
        uk_authority_mode="source_text_only",
        uk_authority_rejection_count=1,
        uk_authority_rejection_rule_counts={"uk_authority_source_text_only_missing": 1},
        effect_source_pathology_counts={"nonstructural_root_gap": 2},
        replay_adjudication_count=2,
        replay_adjudication_kind_counts={"uk_replay_payload_missing": 2},
        lowering_observation_count=1,
        lowering_observation_rule_counts={"uk_effect_payload_missing": 1},
        lowering_rejection_count=1,
        lowering_rejection_rule_counts={"uk_effect_payload_missing": 1},
        blocking_lowering_rejection_count=1,
        blocking_lowering_rejection_rule_counts={"uk_effect_payload_missing": 1},
        n_enacted_eids=10,
        n_oracle_eids=10,
        n_common=9,
        score=0.9,
        bench_status="OK",
        comparison_class="no_oracle_eids",
        core_benchmark=False,
        commencement_score=0.85,
        n_commenced_eids=7,
    )
    runs = {"raw": [raw, raw_only], "comm": [commencement, new_only]}
    monkeypatch.setattr(
        uk_bench,
        "_load_run",
        lambda label, *, include_diagnostics=True: runs[label],
    )
    bench_dir = tmp_path / "runs"
    bench_dir.mkdir()
    monkeypatch.setattr(uk_bench, "_BENCH_DIR", bench_dir)
    (bench_dir / "raw.score_witnesses.csv").write_text("label\nraw\nraw2\n", encoding="utf-8")
    (bench_dir / "comm.score_witnesses.csv").write_text("label\ncomm\n", encoding="utf-8")

    uk_bench._compare_runs("raw", "comm")

    assert _primary_score_mode([raw]) == "raw"
    assert _primary_score_mode([commencement]) == "commencement"
    assert _primary_score_mode([raw, commencement]) == "mixed"
    assert _primary_score_mode([raw], replay_primary=True) == "raw"
    replay_row = replace(raw, replay_score=0.88)
    assert _primary_score_mode([replay_row], replay_primary=True) == "replay-primary"
    assert (
        _primary_score_mode([raw, replay_row], replay_primary=True)
        == "mixed replay/raw"
    )
    out = capsys.readouterr().out
    assert "Score mode: raw -> commencement" in out
    assert "Only in raw: 1" in out
    assert "Only in comm: 1" in out
    assert f"Score witness sidecars: raw={bench_dir / 'raw.score_witnesses.csv'} rows=2" in out
    assert f"comm={bench_dir / 'comm.score_witnesses.csv'} rows=1" in out
    assert "Row statuses: {'OK': 2} -> {'OK': 2}" in out
    assert (
        "Comparison classes: {'collapsed_subtree_oracle_shape': 1, 'commensurable': 1} -> "
        "{'commensurable': 1, 'no_oracle_eids': 1}"
    ) in out
    assert "Core benchmark rows: 1 -> 1" in out
    assert "Source status enacted: {'available': 2} -> {'available': 2}" in out
    assert "Source status oracle: {'available': 1, 'too_small': 1} -> {'absent': 1, 'available': 1}" in out
    assert (
        "Replay regimes: {'metadata_backfill=1;oracle_alignment=1;"
        "metadata_only_effects=1;"
        "applicability=effective_date_plus_feed_applied;authority=current_mixed': 2} -> "
        "{'metadata_backfill=0;oracle_alignment=0;"
        "metadata_only_effects=1;"
        "applicability=effective_date_only;authority=source_text_only': 2}"
    ) in out
    assert (
        "Source parse observations: 1 {'uk_oracle_xml_parse_rejected': 1} -> 0 {}"
    ) in out
    assert (
        "Source parse rejections: 1 {'uk_oracle_xml_parse_rejected': 1} -> 0 {}"
    ) in out
    assert "Bench exceptions: 0 {} -> 0 {}" in out
    assert (
        "Effect-feed rejections: 3 {'uk_effect_feed_locator_payload_missing_rejected': 2, "
        "'uk_effect_feed_xml_parse_rejected': 1} -> 0 {}"
    ) in out
    assert (
        "Effect-feed observations: 2 {'uk_effect_feed_pages_absent_recorded': 2} -> "
        "1 {'uk_effect_feed_pages_absent_recorded': 1}"
    ) in out
    assert "Authority observations: 0 {} -> 0 {}" in out
    assert "Blocking authority rejections: 0 {} -> 2 {'uk_authority_source_text_only_missing': 2}" in out
    assert (
        "Replay adjudications: 0 {} -> "
        "3 {'uk_replay_payload_missing': 2, 'uk_replay_target_not_found': 1}"
    ) in out
    assert (
        "Lowering observations: 1 {'uk_effect_payload_missing': 1} -> "
        "3 {'uk_effect_lowering_no_ops_rejected': 2, 'uk_effect_payload_missing': 1}"
    ) in out
    assert (
        "Lowering rejections: total=1 blocking=0 {'uk_effect_payload_missing': 1} -> "
        "total=3 blocking=3 {'uk_effect_lowering_no_ops_rejected': 2, "
        "'uk_effect_payload_missing': 1}"
    ) in out
    assert "Blocking lowering rules: {} -> {'uk_effect_lowering_no_ops_rejected': 2, 'uk_effect_payload_missing': 1}" in out
    assert (
        "Oracle alignment: {'changed': 1, 'oracle_assigned': 1, 'local_fallback': 0, "
        "'transparent_wrapper_cleared': 0, 'before_nodes': 10, 'after_nodes': 11, "
        "'node_mismatch_rows': 1} -> "
        "{'changed': 3, 'oracle_assigned': 0, 'local_fallback': 1, "
        "'transparent_wrapper_cleared': 1, 'before_nodes': 12, 'after_nodes': 12, "
        "'node_mismatch_rows': 0}"
    ) in out
    assert (
        "Oracle alignment methods: {'flat': 1} -> "
        "{'local_fallback': 1, 'transparent_wrapper_cleared': 1}"
    ) in out
    assert "Text scores: n=1 avg=40.0% -> n=1 avg=45.0%" in out
    assert "Replay text scores: n=1 avg=50.0% -> n=1 avg=65.0%" in out
    assert (
        "Phase timings: common_rows=1 measured=5.00s -> 8.50s (+3.50s) "
        "row=0.00s -> 0.00s (+0.00s)"
    ) in out
    assert "Phase timing deltas: replay=+3.00s oracle_align=+1.00s compile_ops=-0.50s" in out
    assert "Average: 50.0% -> 70.0%" in out
    assert (
        "ukpga/2000/1: 50.0% -> 70.0% (+20.0%) "
        "status=OK class=commensurable sources=enacted:available/oracle:available "
        "source_sizes=enacted:456/oracle:789 "
        "source_urls=enacted:https://example.test/ukpga/2000/1/enacted/data.xml"
        "/oracle:https://example.test/ukpga/2000/1/data.xml "
        "source_hashes=enacted:enacted-sha/oracle:oracle-sha "
        "regime=metadata_backfill=0;oracle_alignment=0;"
        "metadata_only_effects=1;"
        "applicability=effective_date_only;authority=source_text_only "
        "duration_s=0.000 "
        "source_purity=unknown source_clean=0 source_first=0 "
        "source_first_reasons=none "
        "ops=0 source_parse_observations=0 source_parse_rejections=0 "
        "source_pathologies=missing_extracted_source:1 "
        "manual_frontier=none "
        "source_acquisition_observations=0 source_acquisition_rejections=0 "
        "bench_exceptions=0 feed_observations=1 "
        "feed_rejections=0 feed_count_error=0 "
        "authority_observations=0 authority_blocking_rejections=1 "
        "lowering_observations=2 lowering_rejections=2 blocking_lowering=2 "
        "residual_claim=UNRESOLVED/not_run residual_comparison=unknown "
        "residual_sides=replayed:0/oracle:0 residual_section_claims=0 "
        "adjudication_buckets=replay_bug:1 adjudications=1"
    ) in out


def test_uk_bench_loads_legacy_commencement_score_column(monkeypatch, tmp_path) -> None:
    bench_dir = tmp_path / "runs"
    bench_dir.mkdir()
    monkeypatch.setattr(uk_bench, "_BENCH_DIR", bench_dir)
    with open(bench_dir / "legacy.csv", "w", newline="") as handle:
        writer = csv.DictWriter(
            handle,
            fieldnames=[
                "statute_id",
                "act_type",
                "year",
                "n_effects",
                "n_enacted_eids",
                "n_oracle_eids",
                "n_common",
                "score",
                "commencement_score",
                "n_commenced_eids",
                "bench_status",
                "error",
                "comparison_class",
                "core_benchmark",
            ],
        )
        writer.writeheader()
        writer.writerow(
            {
                "statute_id": "ukpga/2000/1",
                "act_type": "ukpga",
                "year": "2000",
                "n_effects": "2",
                "n_enacted_eids": "10",
                "n_oracle_eids": "12",
                "n_common": "5",
                "score": "0.5000",
                "commencement_score": "0.7000",
                "n_commenced_eids": "4",
                "bench_status": "OK",
                "error": "",
                "comparison_class": "commensurable",
                "core_benchmark": "1",
            }
        )

    loaded = uk_bench._load_run("legacy")

    assert len(loaded) == 1
    assert loaded[0].score == 0.5
    assert loaded[0].commencement_score == 0.7
    assert loaded[0].n_effect_feed_pages == 2
    assert loaded[0].enacted_source_status == "unknown"
    assert loaded[0].oracle_source_status == "unknown"
    assert loaded[0].enacted_source_url == "https://www.legislation.gov.uk/ukpga/2000/1/enacted/data.xml"
    assert loaded[0].oracle_source_url == "https://www.legislation.gov.uk/ukpga/2000/1/data.xml"
    assert loaded[0].n_effect_rows == 2
    assert loaded[0].effect_feed_rejection_count == 0
    assert loaded[0].effect_feed_rejection_rule_counts == {}
    assert loaded[0].effect_feed_observation_count == 0
    assert loaded[0].effect_feed_count_error == ""
    assert loaded[0].source_parse_rejection_count == 0
    assert loaded[0].source_parse_rejection_rule_counts == {}
    assert loaded[0].source_parse_observation_count == 0
    assert loaded[0].source_parse_observation_rule_counts == {}
    assert loaded[0].oracle_alignment_changed_count == 0
    assert loaded[0].oracle_alignment_oracle_assigned_count == 0
    assert loaded[0].oracle_alignment_local_fallback_count == 0
    assert loaded[0].oracle_alignment_transparent_wrapper_cleared_count == 0
    assert loaded[0].oracle_alignment_before_node_count == 0
    assert loaded[0].oracle_alignment_after_node_count == 0
    assert loaded[0].oracle_alignment_node_count_mismatch is False
    assert loaded[0].oracle_alignment_match_method_counts == {}
    assert loaded[0].uk_metadata_backfill_enabled is True
    assert loaded[0].uk_oracle_alignment_enabled is True
    assert loaded[0].uk_applicability_mode == "effective_date_plus_feed_applied"
    assert loaded[0].uk_authority_mode == "current_mixed"
    assert loaded[0].uk_authority_rejection_count == 0
    assert loaded[0].lowering_rejection_count == 0
    assert loaded[0].lowering_rejection_rule_counts == {}
    assert loaded[0].blocking_lowering_rejection_count == 0
    assert loaded[0].blocking_lowering_rejection_rule_counts == {}
    assert loaded[0].n_commenced_eids == 4
    assert loaded[0].core_benchmark is True


def test_uk_bench_load_derives_legacy_core_flag_from_comparison_class(monkeypatch, tmp_path) -> None:
    bench_dir = tmp_path / "runs"
    bench_dir.mkdir()
    monkeypatch.setattr(uk_bench, "_BENCH_DIR", bench_dir)
    with open(bench_dir / "legacy-noncore.csv", "w", newline="") as handle:
        writer = csv.DictWriter(
            handle,
            fieldnames=[
                "statute_id",
                "act_type",
                "year",
                "n_effects",
                "n_enacted_eids",
                "n_oracle_eids",
                "n_common",
                "score",
                "bench_status",
                "error",
                "comparison_class",
            ],
        )
        writer.writeheader()
        writer.writerow(
            {
                "statute_id": "ukpga/2000/1",
                "act_type": "ukpga",
                "year": "2000",
                "n_effects": "2",
                "n_enacted_eids": "10",
                "n_oracle_eids": "12",
                "n_common": "5",
                "score": "0.5000",
                "bench_status": "OK",
                "error": "",
                "comparison_class": "collapsed_subtree_oracle_shape",
            }
        )

    loaded = uk_bench._load_run("legacy-noncore")

    assert loaded[0].comparison_class == "collapsed_subtree_oracle_shape"
    assert loaded[0].core_benchmark is False


def test_uk_bench_save_load_preserves_replay_and_commencement_errors(monkeypatch, tmp_path) -> None:
    bench_dir = tmp_path / "runs"
    history_csv = tmp_path / "history.csv"
    monkeypatch.setattr(uk_bench, "_BENCH_DIR", bench_dir)
    monkeypatch.setattr(uk_bench, "_HISTORY_CSV", history_csv)
    result = _BenchResult(
        statute_id="ukpga/2000/1",
        act_type="ukpga",
        year=2000,
        n_effects=2,
        n_effect_feed_pages=2,
        n_effect_rows=0,
        effect_feed_rejection_count=1,
        effect_feed_rejection_rule_counts={"uk_effect_feed_xml_parse_rejected": 1},
        effect_feed_observation_count=1,
        effect_feed_observation_rule_counts={"uk_effect_feed_xml_parse_rejected": 1},
        oracle_alignment_changed_count=4,
        oracle_alignment_oracle_assigned_count=3,
        oracle_alignment_local_fallback_count=1,
        oracle_alignment_transparent_wrapper_cleared_count=2,
        oracle_alignment_before_node_count=10,
        oracle_alignment_after_node_count=10,
        oracle_alignment_match_method_counts={"flat": 3, "local_fallback": 1},
        n_enacted_eids=10,
        n_oracle_eids=12,
        n_common=4,
        score=0.4,
        bench_status="OK",
        n_ops=-1,
        replay_error="RuntimeError: replay failed",
        replay_adjudication_count=1,
        replay_adjudication_kind_counts={"uk_replay_payload_missing": 1},
        commencement_error="ValueError: commencement failed",
        comparison_class="commensurable",
        uk_authority_observation_count=1,
        uk_authority_observation_rule_counts={"uk_authority_source_text_only_observed": 1},
        uk_authority_rejection_count=2,
        uk_authority_rejection_rule_counts={"uk_authority_source_text_only_missing": 2},
        lowering_observation_count=3,
        lowering_observation_rule_counts={
            "uk_effect_lowering_no_ops_rejected": 2,
            "uk_effect_payload_missing": 1,
        },
        lowering_rejection_count=3,
        lowering_rejection_rule_counts={
            "uk_effect_lowering_no_ops_rejected": 2,
            "uk_effect_payload_missing": 1,
        },
        blocking_lowering_rejection_count=2,
        blocking_lowering_rejection_rule_counts={"uk_effect_lowering_no_ops_rejected": 2},
    )

    uk_bench._save_results([result], "errors")
    loaded = uk_bench._load_run("errors")

    with open(bench_dir / "errors.csv", newline="") as handle:
        rows = list(csv.DictReader(handle))
        assert handle.name
    row = rows[0]
    assert None not in row
    assert row["n_ops"] == "-1"
    assert row["n_effect_feed_pages"] == "2"
    assert row["n_effect_rows"] == "0"
    assert row["effect_feed_rejection_count"] == "1"
    assert json.loads(row["effect_feed_rejection_rule_counts"]) == {
        "uk_effect_feed_xml_parse_rejected": 1,
    }
    assert row["effect_feed_observation_count"] == "1"
    assert json.loads(row["effect_feed_observation_rule_counts"]) == {
        "uk_effect_feed_xml_parse_rejected": 1,
    }
    assert row["uk_authority_observation_count"] == "1"
    assert json.loads(row["uk_authority_observation_rule_counts"]) == {
        "uk_authority_source_text_only_observed": 1,
    }
    assert row["uk_authority_rejection_count"] == "2"
    assert json.loads(row["uk_authority_rejection_rule_counts"]) == {
        "uk_authority_source_text_only_missing": 2,
    }
    assert json.loads(row["lowering_observation_rule_counts"]) == {
        "uk_effect_lowering_no_ops_rejected": 2,
        "uk_effect_payload_missing": 1,
    }
    assert row["oracle_alignment_changed_count"] == "4"
    assert row["oracle_alignment_oracle_assigned_count"] == "3"
    assert row["oracle_alignment_local_fallback_count"] == "1"
    assert row["oracle_alignment_transparent_wrapper_cleared_count"] == "2"
    assert row["oracle_alignment_before_node_count"] == "10"
    assert row["oracle_alignment_after_node_count"] == "10"
    assert json.loads(row["oracle_alignment_match_method_counts"]) == {
        "flat": 3,
        "local_fallback": 1,
    }
    assert json.loads(row["lowering_rejection_rule_counts"]) == {
        "uk_effect_lowering_no_ops_rejected": 2,
        "uk_effect_payload_missing": 1,
    }
    assert json.loads(row["blocking_lowering_rejection_rule_counts"]) == {
        "uk_effect_lowering_no_ops_rejected": 2,
    }
    assert row["replay_score"] == ""
    assert row["replay_error"] == "RuntimeError: replay failed"
    assert row["replay_adjudication_count"] == "1"
    assert json.loads(row["replay_adjudication_kind_counts"]) == {
        "uk_replay_payload_missing": 1,
    }
    assert row["commencement_error"] == "ValueError: commencement failed"

    assert len(loaded) == 1
    loaded_result = loaded[0]
    assert loaded_result.n_ops == -1
    assert loaded_result.n_effect_rows == 0
    assert loaded_result.effect_feed_rejection_count == 1
    assert loaded_result.effect_feed_rejection_rule_counts == {
        "uk_effect_feed_xml_parse_rejected": 1,
    }
    assert loaded_result.effect_feed_observation_count == 1
    assert loaded_result.effect_feed_observation_rule_counts == {
        "uk_effect_feed_xml_parse_rejected": 1,
    }
    assert loaded_result.uk_authority_observation_count == 1
    assert loaded_result.uk_authority_observation_rule_counts == {
        "uk_authority_source_text_only_observed": 1,
    }
    assert loaded_result.uk_authority_rejection_count == 2
    assert loaded_result.uk_authority_rejection_rule_counts == {
        "uk_authority_source_text_only_missing": 2,
    }
    assert loaded_result.oracle_alignment_changed_count == 4
    assert loaded_result.oracle_alignment_oracle_assigned_count == 3
    assert loaded_result.oracle_alignment_local_fallback_count == 1
    assert loaded_result.oracle_alignment_transparent_wrapper_cleared_count == 2
    assert loaded_result.oracle_alignment_before_node_count == 10
    assert loaded_result.oracle_alignment_after_node_count == 10
    assert loaded_result.oracle_alignment_match_method_counts == {"flat": 3, "local_fallback": 1}
    assert loaded_result.lowering_observation_rule_counts == {
        "uk_effect_lowering_no_ops_rejected": 2,
        "uk_effect_payload_missing": 1,
    }
    assert loaded_result.lowering_rejection_rule_counts == {
        "uk_effect_lowering_no_ops_rejected": 2,
        "uk_effect_payload_missing": 1,
    }
    assert loaded_result.blocking_lowering_rejection_rule_counts == {
        "uk_effect_lowering_no_ops_rejected": 2,
    }
    assert loaded_result.replay_score == -1.0
    assert loaded_result.replay_error == "RuntimeError: replay failed"
    assert loaded_result.replay_adjudication_count == 1
    assert loaded_result.replay_adjudication_kind_counts == {
        "uk_replay_payload_missing": 1,
    }
    assert loaded_result.commencement_error == "ValueError: commencement failed"


def test_uk_bench_diagnostics_preserve_nonblocking_source_acquisition_observations() -> None:
    result = _BenchResult(
        statute_id="ukpga/2000/1",
        act_type="ukpga",
        year=2000,
        n_effects=0,
        n_enacted_eids=0,
        n_oracle_eids=0,
        n_common=0,
        score=0.0,
        bench_status="OK",
        source_acquisition_rejection_count=1,
        source_acquisition_rejection_rule_counts={
            "uk_affecting_act_xml_missing_rejected": 1,
        },
        effect_diagnostics=(
            {
                "rule_id": "uk_affecting_act_xml_missing_rejected",
                "phase": "acquisition",
                "blocking": True,
            },
            {
                "rule_id": "uk_affecting_act_xml_cached_recorded",
                "phase": "acquisition",
                "blocking": False,
                "strict_disposition": "record",
            },
        ),
    )

    rows = uk_bench._bench_diagnostic_rows_for_result(result, "demo")

    assert [
        (row["diagnostic_lane"], row["index"], row["rule_id"], row["blocking"])
        for row in rows
    ] == [
        ("source_acquisition", 0, "uk_affecting_act_xml_missing_rejected", True),
        ("source_acquisition", 1, "uk_affecting_act_xml_cached_recorded", False),
    ]


def test_uk_bench_diagnostics_use_lane_aware_blocking_for_manual_frontier() -> None:
    result = _BenchResult(
        statute_id="ukpga/2000/1",
        act_type="ukpga",
        year=2000,
        n_effects=0,
        n_enacted_eids=0,
        n_oracle_eids=0,
        n_common=0,
        score=0.0,
        bench_status="OK",
        effect_diagnostics=(
            {
                "rule_id": "uk_effect_source_pathology_classified",
                "phase": "lowering",
                "source_pathology": "missing_extracted_source",
            },
            {
                "rule_id": "uk_manual_compile_frontier_classified",
                "phase": "lowering",
                "manual_compile_status": "manual_compile_candidate",
                "manual_compile_rule_id": "uk_manual_frontier_heading_facet_candidate",
                "strict_disposition": "record",
            },
            {
                "rule_id": "uk_manual_compile_frontier_classified",
                "phase": "lowering",
                "manual_compile_status": "manual_compile_candidate",
                "manual_compile_rule_id": "uk_manual_frontier_crossheading_candidate",
            },
        ),
    )

    rows = uk_bench._bench_diagnostic_rows_for_result(result, "demo")

    assert [
        (row["diagnostic_lane"], row["index"], row["rule_id"], row["blocking"])
        for row in rows
    ] == [
        ("effect_source_pathology", 0, "uk_effect_source_pathology_classified", True),
        ("manual_compile_frontier", 0, "uk_manual_compile_frontier_classified", False),
        ("manual_compile_frontier", 1, "uk_manual_compile_frontier_classified", True),
    ]


def test_uk_bench_report_prints_replay_and_commencement_error_lanes(capsys) -> None:
    result = _BenchResult(
        statute_id="ukpga/2000/1",
        act_type="ukpga",
        year=2000,
        n_effects=2,
        n_effect_feed_pages=2,
        n_effect_rows=0,
        effect_feed_rejection_count=1,
        effect_feed_rejection_rule_counts={"uk_effect_feed_xml_parse_rejected": 1},
        effect_feed_observation_count=2,
        effect_feed_observation_rule_counts={
            "uk_effect_feed_pages_absent_recorded": 1,
            "uk_effect_feed_xml_parse_rejected": 1,
        },
        enacted_source_status="available",
        oracle_source_status="available",
        enacted_source_size=456,
        oracle_source_size=789,
        enacted_source_sha256="enacted-sha",
        oracle_source_sha256="oracle-sha",
        enacted_source_url="https://example.test/ukpga/2000/1/enacted/data.xml",
        oracle_source_url="https://example.test/ukpga/2000/1/data.xml",
        oracle_alignment_changed_count=4,
        oracle_alignment_oracle_assigned_count=3,
        oracle_alignment_local_fallback_count=1,
        oracle_alignment_transparent_wrapper_cleared_count=2,
        oracle_alignment_match_method_counts={"flat": 3, "local_fallback": 1},
        oracle_alignment_before_node_count=20,
        oracle_alignment_after_node_count=20,
        n_enacted_eids=10,
        n_oracle_eids=12,
        n_common=4,
        score=0.4,
        bench_status="OK",
        n_ops=-1,
        replay_score=0.2,
        replay_error="RuntimeError: replay failed",
        effect_source_pathology_counts={"missing_extracted_source": 3},
        replay_adjudication_count=2,
        replay_adjudication_kind_counts={"uk_replay_target_not_found": 2},
        commencement_error="ValueError: commencement failed",
        comparison_class="commensurable",
        uk_authority_rejection_count=2,
        uk_authority_rejection_rule_counts={"uk_authority_source_text_only_missing": 2},
        lowering_observation_count=3,
        lowering_observation_rule_counts={
            "uk_effect_lowering_no_ops_rejected": 2,
            "uk_effect_payload_missing": 1,
        },
        lowering_rejection_count=3,
        lowering_rejection_rule_counts={
            "uk_effect_lowering_no_ops_rejected": 2,
            "uk_effect_payload_missing": 1,
        },
        blocking_lowering_rejection_count=2,
        blocking_lowering_rejection_rule_counts={"uk_effect_lowering_no_ops_rejected": 2},
    )

    uk_bench._print_report([result], "errors")

    out = capsys.readouterr().out
    assert "Row statuses: {'OK': 1}" in out
    assert "Comparison classes: {'commensurable': 1}" in out
    assert "Core benchmark rows: 1" in out
    assert "Score mode: enacted baseline + replay (1 replayed rows)" in out
    assert "Core raw avg: 40.0%" in out
    assert "Source status: enacted={'available': 1} oracle={'available': 1}" in out
    assert ">=90%:" in out
    assert ">=90%%:" not in out
    assert ">=80%:" in out
    assert ">=80%%:" not in out
    assert "With parsed effect rows>0: 0" in out
    assert "With effect-feed pages>0: 1" in out
    assert "Effect-feed observations: rows=1 total=2" in out
    assert (
        "Effect-feed observation rules: uk_effect_feed_pages_absent_recorded=1, "
        "uk_effect_feed_xml_parse_rejected=1"
    ) in out
    assert "Effect-feed blocking rejections: rows=1 total=1" in out
    assert "Effect-feed rejection rules: uk_effect_feed_xml_parse_rejected=1" in out
    assert "All-row blocking authority rejections" not in out
    assert "All-row replay adjudications" not in out
    assert "All-row lowering rejections" not in out
    assert "Blocking authority rejections: 2" in out
    assert "Blocking authority rejection rules: uk_authority_source_text_only_missing=2" in out
    assert "Replay adjudications: 2" in out
    assert "Replay adjudication buckets: replay_bug=2" in out
    assert "Replay adjudication kinds: uk_replay_target_not_found=2" in out
    assert "Lowering observations: 3" in out
    assert (
        "Lowering observation rules: uk_effect_lowering_no_ops_rejected=2, "
        "uk_effect_payload_missing=1"
    ) in out
    assert "Lowering rejections: total=3 blocking=2" in out
    assert (
        "Lowering rejection rules: uk_effect_lowering_no_ops_rejected=2, "
        "uk_effect_payload_missing=1"
    ) in out
    assert "Blocking lowering rejection rules: uk_effect_lowering_no_ops_rejected=2" in out
    assert (
        "Oracle EID alignment: changed=4 oracle_assigned=3 local_fallback=1 "
        "transparent_wrapper_cleared=2 before_nodes=20 after_nodes=20 "
        "node_count_mismatch_rows=0"
    ) in out
    assert "Oracle EID alignment methods: flat=3, local_fallback=1" in out
    assert "Top regressions:" in out
    assert "ukpga/2000/1" in out
    assert "40.0% -> 20.0%  status=OK class=commensurable" in out
    assert "sources=enacted:available/oracle:available" in out
    assert "source_sizes=enacted:456/oracle:789" in out
    assert (
        "source_urls=enacted:https://example.test/ukpga/2000/1/enacted/data.xml"
        "/oracle:https://example.test/ukpga/2000/1/data.xml"
    ) in out
    assert (
        "regime=metadata_backfill=1;oracle_alignment=1;"
        "metadata_only_effects=1;"
        "applicability=effective_date_plus_feed_applied;authority=current_mixed"
    ) in out
    assert (
        "ops=-1 source_parse_observations=0 source_parse_rejections=0 "
        "source_pathologies=missing_extracted_source:3 "
        "manual_frontier=none "
        "source_acquisition_observations=0 source_acquisition_rejections=0 "
        "bench_exceptions=0 feed_observations=2 "
        "feed_rejections=1 feed_count_error=0 "
        "authority_observations=0 authority_blocking_rejections=2 "
        "lowering_observations=3 lowering_rejections=3 blocking_lowering=2 "
        "residual_claim=UNRESOLVED/not_run residual_comparison=unknown "
        "residual_sides=replayed:0/oracle:0 residual_section_claims=0 "
        "adjudication_buckets=replay_bug:2 adjudications=2"
    ) in out
    assert "Replay errors (1):" in out
    assert "ukpga/2000/1: RuntimeError: replay failed" in out
    assert "source_hashes=enacted:enacted-sha/oracle:oracle-sha" in out
    assert "hashes=enacted:enacted-sha oracle:oracle-sha" in out
    assert "Commencement errors (1):" in out
    assert "ukpga/2000/1: ValueError: commencement failed" in out
    assert (
        out.count(
            "sources: enacted=available (456 bytes) "
            "url=https://example.test/ukpga/2000/1/enacted/data.xml "
            "oracle=available (789 bytes) "
            "url=https://example.test/ukpga/2000/1/data.xml"
        )
        >= 2
    )


def test_uk_bench_report_prints_requested_replay_adjudication_samples(capsys) -> None:
    result = _BenchResult(
        statute_id="asp/2000/4",
        act_type="asp",
        year=2000,
        n_effects=1,
        n_enacted_eids=10,
        n_oracle_eids=10,
        n_common=8,
        score=0.8,
        bench_status="OK",
        n_ops=1,
        replay_score=0.7,
        replay_adjudication_count=2,
        replay_adjudication_kind_counts={
            "uk_replay_text_match_missing": 2,
        },
        replay_adjudications=(
            {
                "kind": "uk_replay_text_match_missing",
                "message": "missing",
                "source_statute": "asp/2007/10",
                "op_id": "op-1",
                "detail": {
                    "target": "section:70/subsection:1",
                    "target_granularity": "subsection",
                    "text_match": "or by any other person",
                    "replacement_text": "",
                    "source_shape": "",
                    "target_text_preview": "Where any decision ...",
                },
            },
            {
                "kind": "uk_replay_text_match_missing",
                "message": "missing",
                "source_statute": "ssi/2005/610",
                "op_id": "op-2",
                "detail": {
                    "target": "section:35/subsection:1/paragraph:b",
                    "text_match": "independent hospital",
                    "replacement_text": "independent hospital or private psychiatric hospital",
                },
            },
        ),
        comparison_class="commensurable",
    )

    uk_bench._print_report(
        [result],
        "samples",
        replay_adjudication_sample_kinds=("uk_replay_text_match_missing",),
        replay_adjudication_sample_limit=1,
    )

    out = capsys.readouterr().out
    assert "Replay adjudication samples:" in out
    assert "uk_replay_text_match_missing: shown=1 total=2 omitted=1" in out
    assert "asp/2000/4 source=asp/2007/10 op=op-1 target=section:70/subsection:1" in out
    assert "text_match=or by any other person" in out
    assert "op-2" not in out


def test_uk_bench_report_worst_rows_use_commencement_score_when_available(capsys) -> None:
    raw_low_comm_high = _BenchResult(
        statute_id="ukpga/2000/1",
        act_type="ukpga",
        year=2000,
        n_effects=1,
        n_enacted_eids=10,
        n_oracle_eids=10,
        n_common=1,
        score=0.1,
        bench_status="OK",
        n_effect_rows=1,
        n_effect_feed_pages=1,
        commencement_score=0.9,
        n_commenced_eids=9,
        replay_score=0.2,
        replay_commencement_score=0.2,
        comparison_class="commensurable",
        core_benchmark=True,
    )
    raw_high_comm_low = _BenchResult(
        statute_id="ukpga/2000/2",
        act_type="ukpga",
        year=2000,
        n_effects=1,
        n_enacted_eids=10,
        n_oracle_eids=10,
        n_common=8,
        score=0.8,
        bench_status="OK",
        n_effect_rows=1,
        n_effect_feed_pages=1,
        commencement_score=0.4,
        n_commenced_eids=4,
        replay_score=0.85,
        replay_commencement_score=0.95,
        comparison_class="commensurable",
        core_benchmark=True,
    )

    uk_bench._print_report([raw_low_comm_high, raw_high_comm_low], "commencement")

    out = capsys.readouterr().out
    assert "Worst 2 core rows (by commenced EID score):" in out
    worst_block = out.split("Worst 2 core rows (by commenced EID score):", 1)[1]
    assert worst_block.index("ukpga/2000/2") < worst_block.index("ukpga/2000/1")
    assert "ukpga/2000/2" in out
    assert "score=40.0% raw=80.0%" in out
    assert "replay=95.0% raw_replay=85.0% ops=0" in out
    assert "Worst 2 core replay rows (by replay commenced EID score):" in out
    worst_replay_block = out.split("Worst 2 core replay rows (by replay commenced EID score):", 1)[1]
    assert worst_replay_block.index("ukpga/2000/1") < worst_replay_block.index("ukpga/2000/2")
    assert "replay=20.0% raw_replay=20.0% ops=0" in out


def test_uk_bench_report_prints_source_unavailable_rows(capsys) -> None:
    results = [
        _BenchResult(
            statute_id="ukpga/2000/1",
            act_type="ukpga",
            year=2000,
            n_effects=0,
            n_enacted_eids=0,
            n_oracle_eids=0,
            n_common=0,
            score=0.0,
            bench_status="NO_ORACLE",
            enacted_source_status="available",
            oracle_source_status="too_small",
            enacted_source_size=456,
            oracle_source_size=7,
            enacted_source_sha256="enacted-sha",
            oracle_source_sha256="oracle-sha",
            enacted_source_url="https://example.test/ukpga/2000/1/enacted/data.xml",
            oracle_source_url="https://example.test/ukpga/2000/1/data.xml",
            effect_feed_rejection_count=1,
            effect_feed_rejection_rule_counts={"uk_effect_feed_xml_parse_rejected": 1},
            effect_feed_observation_count=1,
            effect_feed_observation_rule_counts={"uk_effect_feed_xml_parse_rejected": 1},
            comparison_class="no_oracle_eids",
            core_benchmark=False,
        ),
        _BenchResult(
            statute_id="ukpga/2001/2",
            act_type="ukpga",
            year=2001,
            n_effects=0,
            n_enacted_eids=0,
            n_oracle_eids=0,
            n_common=0,
            score=0.0,
            bench_status="NO_ENACTED",
            enacted_source_status="absent",
            oracle_source_status="available",
            enacted_source_size=0,
            oracle_source_size=789,
            enacted_source_sha256="",
            oracle_source_sha256="oracle-2-sha",
            enacted_source_url="https://example.test/ukpga/2001/2/enacted/data.xml",
            oracle_source_url="https://example.test/ukpga/2001/2/data.xml",
            effect_feed_observation_count=2,
            effect_feed_observation_rule_counts={"uk_effect_feed_pages_absent_recorded": 2},
            comparison_class="no_enacted_eids",
            core_benchmark=False,
        ),
    ]

    uk_bench._print_report(results, "sources")

    out = capsys.readouterr().out
    assert "Total: 2, Scored OK: 0, Source-unavailable: 2, Errors: 0" in out
    assert "Row statuses: {'NO_ENACTED': 1, 'NO_ORACLE': 1}" in out
    assert "Comparison classes: {'no_enacted_eids': 1, 'no_oracle_eids': 1}" in out
    assert "Core benchmark rows: 0" in out
    assert "Non-core/evidence rows: 2" in out
    assert "Non-core/evidence classes: no_enacted_eids=1, no_oracle_eids=1" in out
    assert "Source status: enacted={'absent': 1, 'available': 1} oracle={'available': 1, 'too_small': 1}" in out
    assert "Effect-feed observations: rows=2 total=3" in out
    assert (
        "Effect-feed observation rules: uk_effect_feed_pages_absent_recorded=2, "
        "uk_effect_feed_xml_parse_rejected=1"
    ) in out
    assert "Effect-feed blocking rejections: rows=1 total=1" in out
    assert "Effect-feed rejection rules: uk_effect_feed_xml_parse_rejected=1" in out
    assert "Source unavailable rows (2):" in out
    assert "ukpga/2000/1: status=NO_ORACLE enacted=available (456 bytes) oracle=too_small (7 bytes)" in out
    assert (
        "sources: enacted=https://example.test/ukpga/2000/1/enacted/data.xml "
        "oracle=https://example.test/ukpga/2000/1/data.xml "
        "hashes=enacted:enacted-sha oracle:oracle-sha"
    ) in out
    assert "ukpga/2001/2: status=NO_ENACTED enacted=absent (0 bytes) oracle=available (789 bytes)" in out
    assert (
        "sources: enacted=https://example.test/ukpga/2001/2/enacted/data.xml "
        "oracle=https://example.test/ukpga/2001/2/data.xml "
        "hashes=enacted:(none) oracle:oracle-2-sha"
    ) in out
    assert "No valid results to report." in out


def test_uk_bench_report_distinguishes_status_ok_from_scored_ok(capsys) -> None:
    result = _BenchResult(
        statute_id="ukpga/2000/1",
        act_type="ukpga",
        year=2000,
        n_effects=0,
        n_enacted_eids=10,
        n_oracle_eids=0,
        n_common=0,
        score=0.0,
        bench_status="OK",
        enacted_source_status="available",
        oracle_source_status="available",
        enacted_source_size=456,
        oracle_source_size=789,
        enacted_source_url="https://example.test/ukpga/2000/1/enacted/data.xml",
        oracle_source_url="https://example.test/ukpga/2000/1/data.xml",
        comparison_class="no_oracle_eids",
        core_benchmark=False,
    )

    uk_bench._print_report([result], "noncore")

    out = capsys.readouterr().out
    assert "Total: 1, Scored OK: 0, Source-unavailable: 0, Errors: 0" in out
    assert "Status OK rows: 1" in out
    assert "Row statuses: {'OK': 1}" in out
    assert "Comparison classes: {'no_oracle_eids': 1}" in out
    assert "Core benchmark rows: 0" in out
    assert "Non-core/evidence rows: 1" in out
    assert "Non-core/evidence classes: no_oracle_eids=1" in out


def test_uk_bench_report_prints_err_rows_before_empty_ok_return(capsys) -> None:
    result = _BenchResult(
        statute_id="ukpga/2000/1",
        act_type="ukpga",
        year=2000,
        n_effects=0,
        n_enacted_eids=0,
        n_oracle_eids=0,
        n_common=0,
        score=0.0,
        bench_status="ERR",
        error="ValueError: parse failed",
        bench_exception_count=1,
        bench_exception_rule_counts={"uk_bench_unclassified_exception": 1},
        uk_authority_rejection_count=1,
        uk_authority_rejection_rule_counts={"uk_authority_source_text_only_missing": 1},
        replay_adjudication_count=1,
        replay_adjudication_kind_counts={"uk_replay_error": 1},
        lowering_observation_count=2,
        lowering_observation_rule_counts={"uk_effect_payload_missing": 2},
        lowering_rejection_count=2,
        lowering_rejection_rule_counts={"uk_effect_payload_missing": 2},
        blocking_lowering_rejection_count=1,
        blocking_lowering_rejection_rule_counts={"uk_effect_payload_missing": 1},
        enacted_source_status="available",
        oracle_source_status="too_small",
        enacted_source_size=456,
        oracle_source_size=7,
        enacted_source_sha256="enacted-sha",
        oracle_source_sha256="oracle-sha",
        enacted_source_url="https://example.test/ukpga/2000/1/enacted/data.xml",
        oracle_source_url="https://example.test/ukpga/2000/1/data.xml",
    )

    uk_bench._print_report([result], "errors")

    out = capsys.readouterr().out
    assert "Total: 1, Scored OK: 0, Source-unavailable: 0, Errors: 1" in out
    assert "Bench exceptions: rows=1 total=1" in out
    assert "Bench exception rules: uk_bench_unclassified_exception=1" in out
    assert "All-row blocking authority rejections: 1" in out
    assert "All-row blocking authority rejection rules: uk_authority_source_text_only_missing=1" in out
    assert "All-row replay adjudications: 1" in out
    assert "All-row replay adjudication kinds: uk_replay_error=1" in out
    assert "All-row lowering observations: 2" in out
    assert "All-row lowering observation rules: uk_effect_payload_missing=2" in out
    assert "All-row lowering rejections: total=2 blocking=1" in out
    assert "All-row lowering rejection rules: uk_effect_payload_missing=2" in out
    assert "All-row blocking lowering rejection rules: uk_effect_payload_missing=1" in out
    assert "Error rows (1):" in out
    assert "bench_exception_rules: uk_bench_unclassified_exception=1" in out
    assert (
        "ukpga/2000/1: ValueError: parse failed "
        "enacted=available (456 bytes) oracle=too_small (7 bytes)"
    ) in out
    assert (
        "sources: enacted=https://example.test/ukpga/2000/1/enacted/data.xml "
        "oracle=https://example.test/ukpga/2000/1/data.xml "
        "hashes=enacted:enacted-sha oracle:oracle-sha"
    ) in out
    assert "No valid results to report." in out


def test_uk_bench_show_run_reports_persisted_evidence_lanes(monkeypatch, tmp_path, capsys) -> None:
    bench_dir = tmp_path / "runs"
    history_csv = tmp_path / "history.csv"
    monkeypatch.setattr(uk_bench, "_BENCH_DIR", bench_dir)
    monkeypatch.setattr(uk_bench, "_HISTORY_CSV", history_csv)
    result = _BenchResult(
        statute_id="ukpga/2000/1",
        act_type="ukpga",
        year=2000,
        n_effects=2,
        n_effect_feed_pages=2,
        n_effect_rows=7,
        effect_feed_rejection_count=1,
        effect_feed_rejection_rule_counts={"uk_effect_feed_xml_parse_rejected": 1},
        effect_feed_observation_count=3,
        effect_feed_observation_rule_counts={
            "uk_effect_feed_pages_absent_recorded": 2,
            "uk_effect_feed_xml_parse_rejected": 1,
        },
        effect_feed_count_error="ValueError: bad effect feed",
        source_parse_rejection_count=1,
        source_parse_rejection_rule_counts={"uk_oracle_xml_parse_rejected": 1},
        source_parse_observation_count=1,
        source_parse_observation_rule_counts={"uk_oracle_xml_parse_rejected": 1},
        source_parse_observations=(
            {
                "rule_id": "uk_oracle_xml_parse_rejected",
                "family": "source_pathology",
                "phase": "parse",
                "blocking": True,
            },
        ),
        enacted_source_status="available",
        oracle_source_status="too_small",
        enacted_source_size=456,
        oracle_source_size=7,
        oracle_alignment_changed_count=4,
        oracle_alignment_oracle_assigned_count=3,
        oracle_alignment_local_fallback_count=1,
        oracle_alignment_transparent_wrapper_cleared_count=2,
        oracle_alignment_match_method_counts={"flat": 3, "local_fallback": 1},
        oracle_alignment_before_node_count=30,
        oracle_alignment_after_node_count=31,
        uk_metadata_backfill_enabled=False,
        uk_oracle_alignment_enabled=False,
        uk_metadata_only_effects_enabled=False,
        uk_applicability_mode="effective_date_only",
        uk_authority_mode="source_text_only",
        uk_authority_rejection_count=2,
        uk_authority_rejection_rule_counts={"uk_authority_source_text_only_missing": 2},
        lowering_observation_count=5,
        lowering_observation_rule_counts={
            "uk_effect_lowering_no_ops_rejected": 3,
            "uk_effect_payload_missing": 2,
        },
        lowering_rejection_count=5,
        lowering_rejection_rule_counts={
            "uk_effect_lowering_no_ops_rejected": 3,
            "uk_effect_payload_missing": 2,
        },
        blocking_lowering_rejection_count=3,
        blocking_lowering_rejection_rule_counts={"uk_effect_lowering_no_ops_rejected": 3},
        n_enacted_eids=10,
        n_oracle_eids=12,
        n_common=4,
        score=0.4,
        bench_status="OK",
        n_replayed_eids=11,
        n_replay_common=8,
        replay_score=0.8,
        n_ops=3,
        commencement_score=0.7,
        n_commenced_eids=5,
        replay_commencement_score=0.9,
        comparison_class="commensurable",
        core_benchmark=False,
        score_witness_rows=(
            _BenchScoreWitnessRow(
                comparison_scope="raw",
                side="only_in_enacted",
                eid="section-1",
                rank=1,
                category_total=1,
                sample_limit=10,
                truncated=False,
                left_count=10,
                right_count=12,
                common_count=4,
                score_value=0.4,
            ),
        ),
    )

    uk_bench._save_results([result], "show")
    uk_bench._show_run("show")

    out = capsys.readouterr().out
    assert "Source status: enacted={'available': 1} oracle={'too_small': 1}" in out
    assert "Source parse observations: rows=1 total=1" in out
    assert "Source parse observation rules: uk_oracle_xml_parse_rejected=1" in out
    assert "Source parse blocking rejections: rows=1 total=1" in out
    assert "Source parse rejection rules: uk_oracle_xml_parse_rejected=1" in out
    assert "Effect-feed observations: rows=1 total=3" in out
    assert (
        "Effect-feed observation rules: uk_effect_feed_pages_absent_recorded=2, "
        "uk_effect_feed_xml_parse_rejected=1"
    ) in out
    assert "Effect-feed blocking rejections: rows=1 total=1" in out
    assert "Effect-feed rejection rules: uk_effect_feed_xml_parse_rejected=1" in out
    assert "Effect-feed count errors: rows=1" in out
    assert "ukpga/2000/1: ValueError: bad effect feed" in out
    assert "Replay regime: source-first (honest" in out
    assert (
        "  flags: metadata_backfill=False oracle_alignment=False "
        "metadata_only_effects=False "
        "applicability=effective_date_only authority=source_text_only"
    ) in out
    assert "Blocking authority rejections: 2" in out
    assert "Blocking authority rejection rules: uk_authority_source_text_only_missing=2" in out
    assert "Lowering observations: 5" in out
    assert (
        "Lowering observation rules: uk_effect_lowering_no_ops_rejected=3, "
        "uk_effect_payload_missing=2"
    ) in out
    assert "Lowering rejections: total=5 blocking=3" in out
    assert (
        "Lowering rejection rules: uk_effect_lowering_no_ops_rejected=3, "
        "uk_effect_payload_missing=2"
    ) in out
    assert "Blocking lowering rejection rules: uk_effect_lowering_no_ops_rejected=3" in out
    assert (
        "Oracle EID alignment: changed=4 oracle_assigned=3 local_fallback=1 "
        "transparent_wrapper_cleared=2 before_nodes=30 after_nodes=31 "
        "node_count_mismatch_rows=0"
    ) in out
    assert "Oracle EID alignment methods: flat=3, local_fallback=1" in out
    assert "Worst 1 non-core rows:" in out
    assert (
        "sources: enacted=available (456 bytes) "
        "url=https://www.legislation.gov.uk/ukpga/2000/1/enacted/data.xml "
        "oracle=too_small (7 bytes) "
        "url=https://www.legislation.gov.uk/ukpga/2000/1/data.xml"
    ) in out
    assert "Score witness sidecar:" in out
    assert "show.score_witnesses.csv rows=1" in out
    assert "Bench diagnostics sidecar:" in out
    assert "show.diagnostics.jsonl rows=1" in out


def test_uk_bench_show_run_does_not_load_diagnostics_without_sample_request(
    monkeypatch,
    tmp_path,
    capsys,
) -> None:
    bench_dir = tmp_path / "runs"
    history_csv = tmp_path / "history.csv"
    monkeypatch.setattr(uk_bench, "_BENCH_DIR", bench_dir)
    monkeypatch.setattr(uk_bench, "_HISTORY_CSV", history_csv)
    result = _BenchResult(
        statute_id="ukpga/2000/1",
        act_type="ukpga",
        year=2000,
        n_effects=1,
        n_enacted_eids=10,
        n_oracle_eids=10,
        n_common=8,
        score=0.8,
        bench_status="OK",
        n_ops=1,
        replay_score=0.7,
        replay_adjudication_count=1,
        replay_adjudication_kind_counts={"uk_replay_text_match_missing": 1},
        replay_adjudications=(
            {
                "kind": "uk_replay_text_match_missing",
                "message": "missing",
                "source_statute": "ukpga/2001/2",
                "op_id": "op-1",
                "detail": {"target": "section:1"},
            },
        ),
        comparison_class="commensurable",
    )

    uk_bench._save_results([result], "show-no-load")
    capsys.readouterr()

    def fail_load(_label: str) -> dict[str, dict[str, tuple[dict[str, object], ...]]]:
        raise AssertionError("diagnostics sidecar should not be loaded")

    monkeypatch.setattr(uk_bench, "_load_bench_diagnostic_rows", fail_load)

    uk_bench._show_run("show-no-load")

    out = capsys.readouterr().out
    assert "Replay adjudications: 1" in out
    assert "Replay adjudication samples:" not in out
    assert "Bench diagnostics sidecar:" in out
    assert "show-no-load.diagnostics.jsonl rows=1" in out


def test_uk_bench_show_run_summary_only_does_not_count_diagnostics_rows(
    monkeypatch,
    tmp_path,
    capsys,
) -> None:
    bench_dir = tmp_path / "runs"
    history_csv = tmp_path / "history.csv"
    monkeypatch.setattr(uk_bench, "_BENCH_DIR", bench_dir)
    monkeypatch.setattr(uk_bench, "_HISTORY_CSV", history_csv)
    result = _BenchResult(
        statute_id="ukpga/2000/1",
        act_type="ukpga",
        year=2000,
        n_effects=1,
        n_enacted_eids=10,
        n_oracle_eids=10,
        n_common=8,
        score=0.8,
        bench_status="OK",
        replay_score=0.7,
        replay_adjudication_count=1,
        replay_adjudication_kind_counts={"uk_replay_text_match_missing": 1},
        replay_adjudications=(
            {
                "kind": "uk_replay_text_match_missing",
                "message": "missing",
                "source_statute": "ukpga/2001/2",
                "op_id": "op-1",
                "detail": {"target": "section:1"},
            },
        ),
        comparison_class="commensurable",
    )

    uk_bench._save_results([result], "show-summary-no-count")
    capsys.readouterr()

    def fail_count(_path: Path) -> int:
        raise AssertionError("summary-only should not count diagnostics rows")

    monkeypatch.setattr(uk_bench, "_count_jsonl_rows", fail_count)

    uk_bench._show_run("show-summary-no-count", summary_only=True)

    out = capsys.readouterr().out
    assert "Bench diagnostics sidecar:" in out
    assert "show-summary-no-count.diagnostics.jsonl" in out
    assert "rows=not-counted" in out
    assert "Replay adjudication kinds:" not in out


def test_uk_bench_show_run_summary_only_ignores_sample_request_diagnostics_load(
    monkeypatch,
    tmp_path,
    capsys,
) -> None:
    bench_dir = tmp_path / "runs"
    history_csv = tmp_path / "history.csv"
    monkeypatch.setattr(uk_bench, "_BENCH_DIR", bench_dir)
    monkeypatch.setattr(uk_bench, "_HISTORY_CSV", history_csv)
    result = _BenchResult(
        statute_id="ukpga/2000/1",
        act_type="ukpga",
        year=2000,
        n_effects=1,
        n_enacted_eids=10,
        n_oracle_eids=10,
        n_common=8,
        score=0.8,
        bench_status="OK",
        n_ops=1,
        replay_score=0.7,
        replay_adjudication_count=1,
        replay_adjudication_kind_counts={"uk_replay_text_match_missing": 1},
        replay_adjudications=(
            {
                "kind": "uk_replay_text_match_missing",
                "message": "missing",
                "source_statute": "ukpga/2001/2",
                "op_id": "op-1",
                "detail": {"target": "section:1"},
            },
        ),
        comparison_class="commensurable",
    )

    uk_bench._save_results([result], "show-summary-samples-no-load")
    capsys.readouterr()

    def fail_load(_label: str) -> dict[str, dict[str, tuple[dict[str, object], ...]]]:
        raise AssertionError("summary-only should not load diagnostics for suppressed samples")

    monkeypatch.setattr(uk_bench, "_load_bench_diagnostic_rows", fail_load)

    uk_bench._show_run(
        "show-summary-samples-no-load",
        replay_adjudication_sample_kinds=("uk_replay_text_match_missing",),
        summary_only=True,
    )

    out = capsys.readouterr().out
    assert "Replay adjudication samples:" not in out
    assert "Replay adjudication kinds:" not in out
    assert "rows=not-counted" in out


def test_uk_bench_show_run_streams_diagnostic_sidecar_samples(
    monkeypatch,
    tmp_path,
    capsys,
) -> None:
    bench_dir = tmp_path / "runs"
    history_csv = tmp_path / "history.csv"
    monkeypatch.setattr(uk_bench, "_BENCH_DIR", bench_dir)
    monkeypatch.setattr(uk_bench, "_HISTORY_CSV", history_csv)
    result = _BenchResult(
        statute_id="ukpga/2000/1",
        act_type="ukpga",
        year=2000,
        n_effects=1,
        n_enacted_eids=10,
        n_oracle_eids=10,
        n_common=8,
        score=0.8,
        bench_status="OK",
        replay_score=0.7,
        source_acquisition_observation_count=1,
        source_acquisition_rejection_count=1,
        source_acquisition_rejection_rule_counts={
            "uk_affecting_act_xml_missing_rejected": 1
        },
        effect_diagnostics=(
            {
                "rule_id": "uk_affecting_act_xml_missing_rejected",
                "effect_id": "eff-1",
                "affecting_act_id": "ukpga/2020/1",
                "affecting_provisions": "s. 1(2)",
                "locator": "https://www.legislation.gov.uk/ukpga/2020/1/data.xml",
                "reason": "missing affecting source",
                "blocking": True,
                "strict_disposition": "block",
            },
        ),
        comparison_class="commensurable",
    )

    uk_bench._save_results([result], "show-diagnostic-samples")
    capsys.readouterr()

    uk_bench._show_run(
        "show-diagnostic-samples",
        diagnostic_sample_lane="source_acquisition",
        diagnostic_sample_pattern="no_extracted_preview",
        diagnostic_sample_blocking=True,
        summary_only=True,
    )

    out = capsys.readouterr().out
    assert (
        "Diagnostic samples: lane=source_acquisition rule=* "
        "pattern=no_extracted_preview blocking_only=True matched=1 lane_total=1"
    ) in out
    assert "Rules: uk_affecting_act_xml_missing_rejected=1" in out
    assert "Statutes: ukpga/2000/1=1" in out
    assert "effect=eff-1" in out
    assert "affecting=ukpga/2020/1" in out
    assert "reason=missing affecting source" in out


def test_uk_bench_compare_does_not_load_diagnostics_sidecars(
    monkeypatch,
    tmp_path,
    capsys,
) -> None:
    bench_dir = tmp_path / "runs"
    history_csv = tmp_path / "history.csv"
    monkeypatch.setattr(uk_bench, "_BENCH_DIR", bench_dir)
    monkeypatch.setattr(uk_bench, "_HISTORY_CSV", history_csv)
    before = _BenchResult(
        statute_id="ukpga/2000/1",
        act_type="ukpga",
        year=2000,
        n_effects=1,
        n_enacted_eids=10,
        n_oracle_eids=10,
        n_common=8,
        score=0.8,
        bench_status="OK",
        n_ops=1,
        replay_score=0.7,
        replay_adjudication_count=1,
        replay_adjudication_kind_counts={"uk_replay_text_match_missing": 1},
        replay_adjudications=(
            {
                "kind": "uk_replay_text_match_missing",
                "message": "missing",
                "source_statute": "ukpga/2001/2",
                "op_id": "op-1",
                "detail": {"target": "section:1"},
            },
        ),
        comparison_class="commensurable",
    )
    after = _BenchResult(
        statute_id="ukpga/2000/1",
        act_type="ukpga",
        year=2000,
        n_effects=1,
        n_enacted_eids=10,
        n_oracle_eids=10,
        n_common=9,
        score=0.9,
        bench_status="OK",
        n_ops=1,
        replay_score=0.8,
        replay_adjudication_count=1,
        replay_adjudication_kind_counts={"uk_replay_text_match_missing": 1},
        replay_adjudications=before.replay_adjudications,
        comparison_class="commensurable",
    )

    uk_bench._save_results([before], "before-no-load")
    uk_bench._save_results([after], "after-no-load")
    capsys.readouterr()

    def fail_load(_label: str) -> dict[str, dict[str, tuple[dict[str, object], ...]]]:
        raise AssertionError("diagnostics sidecar should not be loaded")

    monkeypatch.setattr(uk_bench, "_load_bench_diagnostic_rows", fail_load)

    uk_bench._compare_runs("before-no-load", "after-no-load")

    out = capsys.readouterr().out
    assert "Score mode: replay-primary -> replay-primary" in out
    assert "Average: 70.0% -> 80.0% (+10.0%)" in out
    assert "Replay adjudications: 1 {'uk_replay_text_match_missing': 1} -> 1" in out


def test_uk_bench_compare_summary_only_bounds_terminal_output(
    monkeypatch,
    tmp_path,
    capsys,
) -> None:
    before = _BenchResult(
        statute_id="ukpga/2000/1",
        act_type="ukpga",
        year=2000,
        n_effects=1,
        n_enacted_eids=10,
        n_oracle_eids=10,
        n_common=8,
        score=0.8,
        bench_status="OK",
        replay_adjudication_count=5,
        replay_adjudication_kind_counts={"uk_replay_text_match_missing": 5},
        lowering_rejection_count=12,
        blocking_lowering_rejection_count=3,
        enacted_source_status="available",
        oracle_source_status="available",
        comparison_class="commensurable",
    )
    after = _BenchResult(
        statute_id="ukpga/2000/1",
        act_type="ukpga",
        year=2000,
        n_effects=1,
        n_enacted_eids=10,
        n_oracle_eids=10,
        n_common=9,
        score=0.9,
        bench_status="OK",
        replay_adjudication_count=7,
        replay_adjudication_kind_counts={"uk_replay_text_match_missing": 7},
        lowering_rejection_count=10,
        blocking_lowering_rejection_count=2,
        enacted_source_status="available",
        oracle_source_status="available",
        comparison_class="commensurable",
    )
    monkeypatch.setattr(
        uk_bench,
        "_load_run",
        lambda label, *, include_diagnostics=True: {"before": [before], "after": [after]}[label],
    )
    bench_dir = tmp_path / "runs"
    bench_dir.mkdir()
    monkeypatch.setattr(uk_bench, "_BENCH_DIR", bench_dir)

    uk_bench._compare_runs("before", "after", summary_only=True)

    out = capsys.readouterr().out
    assert "Score mode: raw -> raw" in out
    assert "Average: 80.0% -> 90.0% (+10.0%)" in out
    assert "Improved: 1, Regressed: 0" in out
    assert "Evidence totals:" in out
    assert "lowering_rejections=12->10" in out
    assert "replay_adjudications=5->7" in out
    assert "Replay regimes:" not in out
    assert "Replay adjudications: 5" not in out
    assert "Improvements (top" not in out


def test_uk_bench_compare_prefers_replay_primary_scores_when_present(
    monkeypatch,
    tmp_path,
    capsys,
) -> None:
    before = _BenchResult(
        statute_id="ukpga/2000/1",
        act_type="ukpga",
        year=2000,
        n_effects=1,
        n_enacted_eids=10,
        n_oracle_eids=10,
        n_common=5,
        score=0.5,
        bench_status="OK",
        replay_score=0.8,
        comparison_class="commensurable",
    )
    after = _BenchResult(
        statute_id="ukpga/2000/1",
        act_type="ukpga",
        year=2000,
        n_effects=1,
        n_enacted_eids=10,
        n_oracle_eids=10,
        n_common=5,
        score=0.5,
        bench_status="OK",
        replay_score=0.9,
        comparison_class="commensurable",
    )
    monkeypatch.setattr(
        uk_bench,
        "_load_run",
        lambda label, *, include_diagnostics=True: {"before": [before], "after": [after]}[label],
    )
    bench_dir = tmp_path / "runs"
    bench_dir.mkdir()
    monkeypatch.setattr(uk_bench, "_BENCH_DIR", bench_dir)

    uk_bench._compare_runs("before", "after", summary_only=True)

    out = capsys.readouterr().out
    assert "Score mode: replay-primary -> replay-primary" in out
    assert "Average: 80.0% -> 90.0% (+10.0%)" in out


def test_uk_bench_compare_rejects_mixed_replay_and_raw_score_lanes(
    monkeypatch,
    tmp_path,
    capsys,
) -> None:
    replay_row = _BenchResult(
        statute_id="ukpga/2000/1",
        act_type="ukpga",
        year=2000,
        n_effects=1,
        n_enacted_eids=10,
        n_oracle_eids=10,
        n_common=5,
        score=0.5,
        bench_status="OK",
        replay_score=0.8,
        comparison_class="commensurable",
    )
    raw_fallback_row = _BenchResult(
        statute_id="ukpga/2000/2",
        act_type="ukpga",
        year=2000,
        n_effects=1,
        n_enacted_eids=10,
        n_oracle_eids=10,
        n_common=5,
        score=0.7,
        bench_status="OK",
        comparison_class="commensurable",
    )
    after = [
        replace(replay_row, replay_score=0.9),
        replace(raw_fallback_row, score=0.8),
    ]
    monkeypatch.setattr(
        uk_bench,
        "_load_run",
        lambda label, *, include_diagnostics=True: {
            "before": [replay_row, raw_fallback_row],
            "after": after,
        }[label],
    )
    bench_dir = tmp_path / "runs"
    bench_dir.mkdir()
    monkeypatch.setattr(uk_bench, "_BENCH_DIR", bench_dir)

    uk_bench._compare_runs("before", "after", summary_only=True)

    out = capsys.readouterr().out
    assert "Score mode: mixed replay/raw -> mixed replay/raw" in out
    assert "ERROR: baseline mixes replay-primary rows with fallback raw/commencement rows" in out
    assert "ERROR: current mixes replay-primary rows with fallback raw/commencement rows" in out
    assert "Missing baseline replay-primary examples: ukpga/2000/2" in out
    assert "Average:" not in out


def test_uk_bench_compare_same_label_disambiguates_only_in_lines(
    monkeypatch,
    tmp_path,
    capsys,
) -> None:
    row = _BenchResult(
        statute_id="ukpga/2000/1",
        act_type="ukpga",
        year=2000,
        n_effects=1,
        n_enacted_eids=10,
        n_oracle_eids=10,
        n_common=9,
        score=0.9,
        bench_status="OK",
        comparison_class="commensurable",
    )
    monkeypatch.setattr(
        uk_bench,
        "_load_run",
        lambda label, *, include_diagnostics=True: {"same": [row]}[label],
    )
    bench_dir = tmp_path / "runs"
    bench_dir.mkdir()
    monkeypatch.setattr(uk_bench, "_BENCH_DIR", bench_dir)

    uk_bench._compare_runs("same", "same", summary_only=True)

    out = capsys.readouterr().out
    assert "Only in same (left): 0" in out
    assert "Only in same (right): 0" in out
    assert "Only in same: 0" not in out


def test_uk_bench_show_run_can_print_persisted_phase_timings(
    monkeypatch,
    tmp_path,
    capsys,
) -> None:
    bench_dir = tmp_path / "runs"
    history_csv = tmp_path / "history.csv"
    monkeypatch.setattr(uk_bench, "_BENCH_DIR", bench_dir)
    monkeypatch.setattr(uk_bench, "_HISTORY_CSV", history_csv)
    result = _BenchResult(
        statute_id="ukpga/2010/4",
        act_type="ukpga",
        year=2010,
        n_effects=120,
        n_enacted_eids=100,
        n_oracle_eids=100,
        n_common=90,
        score=0.9,
        bench_status="OK",
        n_ops=1900,
        replay_score=0.8,
        duration_s=42.25,
        comparison_class="commensurable",
        phase_timings={
            "compile_ops": 12.50,
            "replay": 39.75,
            "oracle_align": 3.00,
        },
    )

    uk_bench._save_results([result], "show-phases")
    capsys.readouterr()

    uk_bench._show_run("show-phases", phase_timings=True)

    out = capsys.readouterr().out
    assert "Phase timing totals:" in out
    assert "rows=1 measured=55.25s row=42.25s" in out
    assert "phases: replay=39.75s compile_ops=12.50s oracle_align=3.00s" in out
    assert "Slowest 1 rows by measured phase time:" in out
    assert "ukpga/2010/4" in out
    assert "measured=  55.25s" in out
    assert "row=  42.25s" in out
    assert "replay=39.75s" in out
    assert "compile_ops=12.50s" in out


def test_uk_bench_show_run_prints_persisted_replay_adjudication_samples(
    monkeypatch,
    tmp_path,
    capsys,
) -> None:
    bench_dir = tmp_path / "runs"
    history_csv = tmp_path / "history.csv"
    monkeypatch.setattr(uk_bench, "_BENCH_DIR", bench_dir)
    monkeypatch.setattr(uk_bench, "_HISTORY_CSV", history_csv)
    result = _BenchResult(
        statute_id="asp/2000/4",
        act_type="asp",
        year=2000,
        n_effects=1,
        n_enacted_eids=10,
        n_oracle_eids=10,
        n_common=8,
        score=0.8,
        bench_status="OK",
        n_ops=1,
        replay_score=0.7,
        replay_adjudication_count=2,
        replay_adjudication_kind_counts={"uk_replay_text_match_missing": 2},
        replay_adjudications=(
            {
                "kind": "uk_replay_text_match_missing",
                "message": "missing",
                "source_statute": "asp/2007/10",
                "op_id": "op-1",
                "detail": {
                    "target": "section:70/subsection:1",
                    "text_match": "or by any other person",
                },
            },
            {
                "kind": "uk_replay_text_match_missing",
                "message": "missing",
                "source_statute": "ssi/2005/610",
                "op_id": "op-2",
                "detail": {"target": "section:35/subsection:1/paragraph:b"},
            },
        ),
        comparison_class="commensurable",
    )

    uk_bench._save_results([result], "show-samples")
    capsys.readouterr()

    uk_bench._show_run(
        "show-samples",
        replay_adjudication_sample_kinds=("uk_replay_text_match_missing",),
        replay_adjudication_sample_limit=1,
    )

    out = capsys.readouterr().out
    assert "Replay adjudication samples:" in out
    assert "uk_replay_text_match_missing: shown=1 total=2 omitted=1" in out
    assert "asp/2000/4 source=asp/2007/10 op=op-1 target=section:70/subsection:1" in out
    assert "text_match=or by any other person" in out
    assert "op-2" not in out
    assert "Bench diagnostics sidecar:" in out
    assert "show-samples.diagnostics.jsonl rows=2" in out


def test_uk_bench_classifies_with_parsed_effect_rows_not_feed_pages(monkeypatch) -> None:
    class FakeArchive:
        def get(self, _url: str) -> bytes:
            return b"<xml>" + (b"x" * 200)

    enacted_ir = IRStatute(
        statute_id="ukpga/2000/1",
        title="Demo",
        body=IRNode(
            kind=IRNodeKind.BODY,
            children=(IRNode(kind=IRNodeKind.SECTION, attrs={"eId": "section-1"}),),
        ),
    )
    oracle_map = {f"node-{i}": f"section-{i}" for i in range(1, 31)}
    monkeypatch.setattr(uk_bench, "parse_uk_statute_ir_bytes", lambda *args, **kwargs: enacted_ir)
    monkeypatch.setattr(uk_bench, "extract_eid_map_bytes", lambda _data: {"eid_map": oracle_map, "text_map": {}})
    monkeypatch.setattr(uk_bench, "_load_effect_row_counts", lambda _sid, _archive: (0, 0, {}, 0, {}, ()))

    result = uk_bench._score_statute(
        {
            "statute_id": "ukpga/2000/1",
            "type": "ukpga",
            "year": 2000,
            "n_effects": 5,
            "n_effect_feed_pages": 5,
            "enacted_url": "https://www.legislation.gov.uk/ukpga/2000/1/enacted/data.xml",
            "current_url": "https://www.legislation.gov.uk/ukpga/2000/1/data.xml",
        },
        cast(Farchive, FakeArchive()),
    )

    assert result.n_effects == 5
    assert result.n_effect_feed_pages == 5
    assert result.n_effect_rows == 0
    assert result.enacted_source_status == "available"
    assert result.oracle_source_status == "available"
    assert result.enacted_source_size > 100
    assert result.oracle_source_size > 100
    assert result.comparison_class == "oracle_expansion_without_effects"
    assert [(row.comparison_scope, row.side, row.eid) for row in result.score_witness_rows[:3]] == [
        ("raw", "only_in_oracle", "section-10"),
        ("raw", "only_in_oracle", "section-11"),
        ("raw", "only_in_oracle", "section-12"),
    ]
    assert result.score_witness_rows[0].category_total == 29
    assert result.score_witness_rows[0].truncated is True


def test_uk_bench_effect_feed_count_error_is_persisted(monkeypatch) -> None:
    class FakeArchive:
        def get(self, _url: str) -> bytes:
            return b"<xml>" + (b"x" * 200)

    def fail_effect_counts(
        _sid: str,
        _archive: object,
    ) -> tuple[int, int, dict[str, int], int, dict[str, int], tuple[dict[str, object], ...]]:
        raise ValueError("bad effect feed")

    enacted_ir = IRStatute(
        statute_id="ukpga/2000/1",
        title="Example",
        body=IRNode(kind=IRNodeKind.BODY, children=()),
    )

    monkeypatch.setattr(uk_bench, "_load_effect_row_counts", fail_effect_counts)
    monkeypatch.setattr(uk_bench, "parse_uk_statute_ir_bytes", lambda *args, **kwargs: enacted_ir)
    monkeypatch.setattr(uk_bench, "extract_eid_map_bytes", lambda _data: {"eid_map": {}, "text_map": {}})

    result = uk_bench._score_statute(
        {
            "statute_id": "ukpga/2000/1",
            "type": "ukpga",
            "year": 2000,
            "n_effects": 5,
            "n_effect_feed_pages": 5,
            "enacted_url": "https://www.legislation.gov.uk/ukpga/2000/1/enacted/data.xml",
            "current_url": "https://www.legislation.gov.uk/ukpga/2000/1/data.xml",
        },
        cast(Farchive, FakeArchive()),
    )

    assert result.bench_status == "OK"
    assert result.effect_feed_rejection_count == 1
    assert result.effect_feed_rejection_rule_counts == {"uk_effect_feed_count_error": 1}
    assert result.effect_feed_observation_count == 1
    assert result.effect_feed_observation_rule_counts == {"uk_effect_feed_count_error": 1}
    assert result.effect_feed_observations == (
        {
            "rule_id": "uk_effect_feed_count_error",
            "family": "source_pathology",
            "phase": "acquisition",
            "statute_id": "ukpga/2000/1",
            "reason": "UK effect feed count failed during benchmark preflight.",
            "exception_type": "ValueError",
            "exception_message": "bad effect feed",
            "blocking": True,
            "strict_disposition": "block",
            "quirks_disposition": "record",
        },
    )
    assert result.effect_feed_count_error == "ValueError: bad effect feed"


def test_uk_bench_records_available_enacted_source_parse_failure(monkeypatch) -> None:
    class FakeArchive:
        def get(self, _url: str) -> bytes:
            return b"<xml>" + (b"x" * 200)

    def fail_enacted_parse(*args, **kwargs) -> IRStatute:
        raise ValueError("bad enacted XML")

    monkeypatch.setattr(uk_bench, "_load_effect_row_counts", lambda _sid, _archive: (0, 0, {}, 0, {}, ()))
    monkeypatch.setattr(uk_bench, "parse_uk_statute_ir_bytes", fail_enacted_parse)

    result = uk_bench._score_statute(
        {
            "statute_id": "ukpga/2000/1",
            "type": "ukpga",
            "year": 2000,
            "n_effects": 0,
            "n_effect_feed_pages": 0,
            "enacted_url": "https://www.legislation.gov.uk/ukpga/2000/1/enacted/data.xml",
            "current_url": "https://www.legislation.gov.uk/ukpga/2000/1/data.xml",
        },
        cast(Farchive, FakeArchive()),
    )

    assert result.bench_status == "ERR"
    assert result.comparison_class == "exception"
    assert result.enacted_source_status == "available"
    assert result.oracle_source_status == "available"
    assert result.source_parse_rejection_count == 1
    assert result.source_parse_rejection_rule_counts == {"uk_enacted_xml_parse_rejected": 1}
    assert result.source_parse_observation_count == 1
    assert result.source_parse_observation_rule_counts == {"uk_enacted_xml_parse_rejected": 1}
    assert result.error == "ValueError: bad enacted XML"


def test_uk_bench_records_available_oracle_source_parse_failure(monkeypatch) -> None:
    class FakeArchive:
        def get(self, _url: str) -> bytes:
            return b"<xml>" + (b"x" * 200)

    enacted_ir = IRStatute(
        statute_id="ukpga/2000/1",
        title="Example",
        body=IRNode(kind=IRNodeKind.BODY, children=()),
    )

    monkeypatch.setattr(uk_bench, "_load_effect_row_counts", lambda _sid, _archive: (0, 0, {}, 0, {}, ()))
    monkeypatch.setattr(uk_bench, "parse_uk_statute_ir_bytes", lambda *args, **kwargs: enacted_ir)

    def fail_oracle_parse(_data: bytes) -> dict[str, dict[str, str]]:
        raise ValueError("bad oracle XML")

    monkeypatch.setattr(uk_bench, "extract_eid_map_bytes", fail_oracle_parse)

    result = uk_bench._score_statute(
        {
            "statute_id": "ukpga/2000/1",
            "type": "ukpga",
            "year": 2000,
            "n_effects": 0,
            "n_effect_feed_pages": 0,
            "enacted_url": "https://www.legislation.gov.uk/ukpga/2000/1/enacted/data.xml",
            "current_url": "https://www.legislation.gov.uk/ukpga/2000/1/data.xml",
        },
        cast(Farchive, FakeArchive()),
    )

    assert result.bench_status == "ERR"
    assert result.comparison_class == "exception"
    assert result.enacted_source_status == "available"
    assert result.oracle_source_status == "available"
    assert result.source_parse_rejection_count == 1
    assert result.source_parse_rejection_rule_counts == {"uk_oracle_xml_parse_rejected": 1}
    assert result.source_parse_observation_count == 1
    assert result.source_parse_observation_rule_counts == {"uk_oracle_xml_parse_rejected": 1}
    assert result.bench_exception_count == 0
    assert result.error == "ValueError: bad oracle XML"


def test_uk_bench_records_unclassified_exception_as_typed_observation(monkeypatch) -> None:
    class FakeArchive:
        def get(self, url: str) -> bytes:
            if url.endswith("/enacted/data.xml"):
                return b"<Legislation>" + (b"x" * 200) + b"</Legislation>"
            raise RuntimeError("archive backend failed")

    monkeypatch.setattr(uk_bench, "_load_effect_row_counts", lambda _sid, _archive: (0, 0, {}, 0, {}, ()))

    result = uk_bench._score_statute(
        {
            "statute_id": "ukpga/2000/1",
            "type": "ukpga",
            "year": 2000,
            "n_effects": 0,
            "n_effect_feed_pages": 0,
            "enacted_url": "https://www.legislation.gov.uk/ukpga/2000/1/enacted/data.xml",
            "current_url": "https://www.legislation.gov.uk/ukpga/2000/1/data.xml",
        },
        cast(Farchive, FakeArchive()),
    )

    assert result.bench_status == "ERR"
    assert result.comparison_class == "exception"
    assert result.error == "RuntimeError: archive backend failed"
    assert result.source_parse_rejection_count == 0
    assert result.bench_exception_count == 1
    assert result.bench_exception_rule_counts == {"uk_bench_unclassified_exception": 1}
    assert result.bench_exception_observations == (
        {
            "rule_id": "uk_bench_unclassified_exception",
            "family": "benchmark_execution",
            "phase": "benchmark",
            "statute_id": "ukpga/2000/1",
            "exception_type": "RuntimeError",
            "exception_message": "archive backend failed",
            "reason": "UK benchmark row failed outside a narrower source/replay diagnostic lane.",
            "blocking": True,
            "strict_disposition": "block",
            "quirks_disposition": "record",
        },
    )


def test_uk_bench_worker_archive_open_failure_becomes_typed_row(monkeypatch) -> None:
    # _score_statute_worker now uses open_farchive_immutable (from _worker_pool)
    # instead of Farchive directly.  Patch the function at its source module so
    # the local import inside the worker body picks up the replacement (#223).
    from lawvm.tools import _worker_pool

    def fail_open(_path: object) -> Farchive:
        raise RuntimeError("worker archive open failed")

    monkeypatch.setattr(_worker_pool, "open_farchive_immutable", fail_open)
    monkeypatch.setattr(uk_bench, "_WORKER_DB_PATH", "missing.farchive")
    monkeypatch.setattr(uk_bench, "_WORKER_ALLOW_METADATA_BACKFILL", False)
    monkeypatch.setattr(uk_bench, "_WORKER_ALLOW_ORACLE_ALIGNMENT", False)
    monkeypatch.setattr(uk_bench, "_WORKER_APPLICABILITY_MODE", "effective_date_only")
    monkeypatch.setattr(uk_bench, "_WORKER_AUTHORITY_MODE", "source_text_only")
    monkeypatch.setattr(uk_bench, "_WORKER_ALLOW_METADATA_ONLY_EFFECTS", False)

    result = uk_bench._score_statute_worker(
        {
            "statute_id": "ukpga/2000/1",
            "type": "ukpga",
            "year": 2000,
            "n_effects": 2,
            "n_effect_feed_pages": 3,
            "enacted_source_status": "available",
            "oracle_source_status": "unknown",
            "enacted_url": "enacted-url",
            "current_url": "oracle-url",
        }
    )

    assert result.bench_status == "ERR"
    assert result.comparison_class == "exception"
    assert result.error == "RuntimeError: worker archive open failed"
    assert result.n_effects == 2
    assert result.n_effect_feed_pages == 3
    assert result.enacted_source_url == "enacted-url"
    assert result.oracle_source_url == "oracle-url"
    assert result.uk_metadata_backfill_enabled is False
    assert result.uk_oracle_alignment_enabled is False
    assert result.uk_applicability_mode == "effective_date_only"
    assert result.uk_authority_mode == "source_text_only"
    assert result.uk_metadata_only_effects_enabled is False
    assert result.bench_exception_rule_counts == {"uk_bench_unclassified_exception": 1}
    assert result.bench_exception_observations[0]["exception_message"] == "worker archive open failed"


def test_uk_bench_parallel_future_failure_becomes_typed_row(monkeypatch) -> None:
    class FakeFuture:
        def result(self) -> _BenchResult:
            raise RuntimeError("worker future failed")

    class FakePool:
        submitted: list[FakeFuture]

        def __init__(self, max_workers: int, **kwargs: object):
            # Accept initializer/initargs forwarded by _run_bench_parallel_entries
            # after the #223 fix that always passes the initializer for
            # forkserver safety.
            self.max_workers = max_workers
            self.submitted = []

        def __enter__(self) -> "FakePool":
            return self

        def __exit__(self, exc_type, exc, tb) -> None:
            return None

        def submit(self, fn, entry):
            future = FakeFuture()
            self.submitted.append(future)
            return future

    def fake_as_completed(futures):
        return list(futures)

    monkeypatch.setattr(concurrent.futures, "ProcessPoolExecutor", FakePool)
    monkeypatch.setattr(concurrent.futures, "as_completed", fake_as_completed)

    class FakeArchive:
        _db_path = "uk.farchive"

    results = list(
        uk_bench._run_bench(
            [
                {
                    "statute_id": "ukpga/2000/1",
                    "type": "ukpga",
                    "year": 2000,
                    "n_effects": 0,
                }
            ],
            cast(Farchive, FakeArchive()),
            workers=2,
            allow_metadata_backfill=False,
            allow_oracle_alignment=False,
            applicability_mode="effective_date_only",
            authority_mode="source_text_only",
            allow_metadata_only_effects=False,
        )
    )

    assert len(results) == 1
    result = results[0]
    assert result.bench_status == "ERR"
    assert result.error == "RuntimeError: worker future failed"
    assert result.bench_exception_count == 1
    assert result.bench_exception_rule_counts == {"uk_bench_unclassified_exception": 1}
    assert result.uk_metadata_backfill_enabled is False
    assert result.uk_oracle_alignment_enabled is False
    assert result.uk_applicability_mode == "effective_date_only"
    assert result.uk_authority_mode == "source_text_only"
    assert result.uk_metadata_only_effects_enabled is False


def test_uk_bench_parallel_submits_predicted_heavy_rows_first(monkeypatch) -> None:
    submitted: list[str] = []

    class FakeFuture:
        def __init__(self, entry: dict[str, object]) -> None:
            self.entry = entry

        def result(self) -> _BenchResult:
            return _fake_bench_result_from_entry(self.entry)

    class FakePool:
        def __init__(self, max_workers: int, **kwargs: object):
            self.max_workers = max_workers

        def __enter__(self) -> "FakePool":
            return self

        def __exit__(self, exc_type, exc, tb) -> None:
            return None

        def submit(self, fn, entry):
            submitted.append(str(entry["statute_id"]))
            return FakeFuture(entry)

    def fake_as_completed(futures):
        return list(futures)

    monkeypatch.setattr(concurrent.futures, "ProcessPoolExecutor", FakePool)
    monkeypatch.setattr(concurrent.futures, "as_completed", fake_as_completed)

    class FakeArchive:
        _db_path = "uk.farchive"

    corpus = [
        {
            "statute_id": "ukpga/2000/1",
            "type": "ukpga",
            "year": 2000,
            "n_effects": 0,
            "n_effect_feed_pages": 0,
            "enacted_source_size": 100,
            "oracle_source_size": 100,
        },
        {
            "statute_id": "ukpga/2010/4",
            "type": "ukpga",
            "year": 2010,
            "n_effects": 1900,
            "n_effect_feed_pages": 2131,
            "enacted_source_size": 9_000_000,
            "oracle_source_size": 10_000_000,
        },
        {
            "statute_id": "ukpga/2020/17",
            "type": "ukpga",
            "year": 2020,
            "n_effects": 621,
            "n_effect_feed_pages": 700,
            "enacted_source_size": 4_000_000,
            "oracle_source_size": 5_000_000,
        },
    ]

    results = list(uk_bench._run_bench(corpus, cast(Farchive, FakeArchive()), workers=2))

    assert submitted == ["ukpga/2010/4", "ukpga/2020/17", "ukpga/2000/1"]
    assert sorted([result.statute_id for result in results]) == [
        "ukpga/2000/1",
        "ukpga/2010/4",
        "ukpga/2020/17",
    ]


def test_uk_bench_parallel_reports_row_start_on_submission(monkeypatch) -> None:
    starts: list[tuple[int, int, str]] = []

    class FakeFuture:
        def __init__(self, entry: dict[str, object]) -> None:
            self.entry = entry

        def result(self) -> _BenchResult:
            return _fake_bench_result_from_entry(self.entry)

    class FakePool:
        def __init__(self, max_workers: int, **kwargs: object):
            self.max_workers = max_workers

        def __enter__(self) -> "FakePool":
            return self

        def __exit__(self, exc_type, exc, tb) -> None:
            return None

        def submit(self, fn, entry):
            return FakeFuture(entry)

    def fake_as_completed(futures):
        return list(futures)

    monkeypatch.setattr(concurrent.futures, "ProcessPoolExecutor", FakePool)
    monkeypatch.setattr(concurrent.futures, "as_completed", fake_as_completed)

    class FakeArchive:
        _db_path = "uk.farchive"

    corpus = [
        {
            "statute_id": "ukpga/2000/1",
            "type": "ukpga",
            "year": 2000,
            "n_effects": 0,
        },
        {
            "statute_id": "ukpga/2010/4",
            "type": "ukpga",
            "year": 2010,
            "n_effects": 1900,
        },
        {
            "statute_id": "ukpga/2020/17",
            "type": "ukpga",
            "year": 2020,
            "n_effects": 621,
        },
    ]

    list(
        uk_bench._run_bench(
            corpus,
            cast(Farchive, FakeArchive()),
            workers=2,
            progress_start=lambda index, total, entry: starts.append(
                (index, total, str(entry["statute_id"]))
            ),
        )
    )

    assert starts == [
        (1, 3, "ukpga/2010/4"),
        (2, 3, "ukpga/2020/17"),
        (3, 3, "ukpga/2000/1"),
    ]


def test_uk_bench_parallel_releases_completed_futures_before_result(monkeypatch) -> None:
    live_future_mapping = None

    class FakeFuture:
        def __init__(self, entry: dict[str, object]) -> None:
            self.entry = entry

        def result(self) -> _BenchResult:
            assert live_future_mapping is not None
            assert self not in live_future_mapping
            return _fake_bench_result_from_entry(self.entry)

    class FakePool:
        def __init__(self, max_workers: int, **kwargs: object):
            self.max_workers = max_workers

        def __enter__(self) -> "FakePool":
            return self

        def __exit__(self, exc_type, exc, tb) -> None:
            return None

        def submit(self, fn, entry):
            return FakeFuture(entry)

    def fake_as_completed(futures):
        nonlocal live_future_mapping
        live_future_mapping = futures
        return list(futures)

    monkeypatch.setattr(concurrent.futures, "ProcessPoolExecutor", FakePool)
    monkeypatch.setattr(concurrent.futures, "as_completed", fake_as_completed)

    class FakeArchive:
        _db_path = "uk.farchive"

    results = list(
        uk_bench._run_bench(
            [
                {
                    "statute_id": "ukpga/2000/1",
                    "type": "ukpga",
                    "year": 2000,
                    "n_effects": 0,
                }
            ],
            cast(Farchive, FakeArchive()),
            workers=2,
        )
    )

    assert [result.statute_id for result in results] == ["ukpga/2000/1"]


def test_uk_bench_parallel_bounds_in_flight_futures(monkeypatch) -> None:
    submitted: list[str] = []
    submitted_at_first_wait: int | None = None

    class FakeFuture:
        def __init__(self, entry: dict[str, object]) -> None:
            self.entry = entry

        def result(self) -> _BenchResult:
            return _fake_bench_result_from_entry(self.entry)

    class FakePool:
        def __init__(self, max_workers: int, **kwargs: object):
            self.max_workers = max_workers

        def __enter__(self) -> "FakePool":
            return self

        def __exit__(self, exc_type, exc, tb) -> None:
            return None

        def submit(self, fn, entry):
            submitted.append(str(entry["statute_id"]))
            return FakeFuture(entry)

    def fake_as_completed(futures):
        nonlocal submitted_at_first_wait
        if submitted_at_first_wait is None:
            submitted_at_first_wait = len(submitted)
        return [next(iter(futures))]

    monkeypatch.setattr(concurrent.futures, "ProcessPoolExecutor", FakePool)
    monkeypatch.setattr(concurrent.futures, "as_completed", fake_as_completed)

    class FakeArchive:
        _db_path = "uk.farchive"

    corpus = [
        {
            "statute_id": f"ukpga/2000/{idx}",
            "type": "ukpga",
            "year": 2000,
            "n_effects": 0,
        }
        for idx in range(1, 6)
    ]

    results = list(uk_bench._run_bench(corpus, cast(Farchive, FakeArchive()), workers=2))

    assert submitted_at_first_wait == 4
    assert len(submitted) == 5
    assert len(results) == 5


def test_uk_bench_parallel_worker_recycling_sets_initializer(monkeypatch) -> None:
    pool_kwargs_seen: dict[str, object] = {}

    class FakeFuture:
        def __init__(self, entry: dict[str, object]) -> None:
            self.entry = entry

        def result(self) -> _BenchResult:
            return _fake_bench_result_from_entry(self.entry)

    class FakePool:
        def __init__(self, max_workers: int, **kwargs: object):
            self.max_workers = max_workers
            pool_kwargs_seen.update(kwargs)

        def __enter__(self) -> "FakePool":
            initializer = pool_kwargs_seen.get("initializer")
            initargs = pool_kwargs_seen.get("initargs")
            assert initializer is uk_bench._configure_uk_bench_worker
            assert isinstance(initargs, tuple)
            cast(Any, initializer)(*initargs)
            return self

        def __exit__(self, exc_type, exc, tb) -> None:
            return None

        def submit(self, fn, entry):
            return FakeFuture(entry)

    def fake_as_completed(futures):
        return list(futures)

    monkeypatch.setattr(concurrent.futures, "ProcessPoolExecutor", FakePool)
    monkeypatch.setattr(concurrent.futures, "as_completed", fake_as_completed)

    class FakeArchive:
        _db_path = "uk.farchive"

    results = list(
        uk_bench._run_bench(
            [
                {
                    "statute_id": "ukpga/2000/1",
                    "type": "ukpga",
                    "year": 2000,
                    "n_effects": 0,
                }
            ],
            cast(Farchive, FakeArchive()),
            workers=2,
            worker_max_tasks_per_child=7,
        )
    )

    assert pool_kwargs_seen["max_tasks_per_child"] == 7
    assert len(results) == 1


def test_uk_bench_worker_recycling_uses_process_pool_with_one_worker(monkeypatch) -> None:
    pool_kwargs_seen: dict[str, object] = {}

    class FakeFuture:
        def __init__(self, entry: dict[str, object]) -> None:
            self.entry = entry

        def result(self) -> _BenchResult:
            return _fake_bench_result_from_entry(self.entry)

    class FakePool:
        def __init__(self, max_workers: int, **kwargs: object):
            self.max_workers = max_workers
            pool_kwargs_seen["max_workers"] = max_workers
            pool_kwargs_seen.update(kwargs)

        def __enter__(self) -> "FakePool":
            initializer = pool_kwargs_seen.get("initializer")
            initargs = pool_kwargs_seen.get("initargs")
            assert initializer is uk_bench._configure_uk_bench_worker
            assert isinstance(initargs, tuple)
            cast(Any, initializer)(*initargs)
            return self

        def __exit__(self, exc_type, exc, tb) -> None:
            return None

        def submit(self, fn, entry):
            return FakeFuture(entry)

    def fake_as_completed(futures):
        return list(futures)

    monkeypatch.setattr(concurrent.futures, "ProcessPoolExecutor", FakePool)
    monkeypatch.setattr(concurrent.futures, "as_completed", fake_as_completed)

    class FakeArchive:
        _db_path = "uk.farchive"

    results = list(
        uk_bench._run_bench(
            [
                {
                    "statute_id": "ukpga/2000/1",
                    "type": "ukpga",
                    "year": 2000,
                    "n_effects": 0,
                }
            ],
            cast(Farchive, FakeArchive()),
            workers=1,
            worker_max_tasks_per_child=3,
        )
    )

    assert pool_kwargs_seen["max_workers"] == 1
    assert pool_kwargs_seen["max_tasks_per_child"] == 3
    assert [result.statute_id for result in results] == ["ukpga/2000/1"]


def test_uk_bench_parallel_submit_failure_becomes_typed_row(monkeypatch) -> None:
    class FakePool:
        def __init__(self, max_workers: int, **kwargs: object):
            self.max_workers = max_workers

        def __enter__(self) -> "FakePool":
            return self

        def __exit__(self, exc_type, exc, tb) -> None:
            return None

        def submit(self, fn, entry):
            raise RuntimeError("worker submit failed")

    def fake_as_completed(futures):
        return list(futures)

    monkeypatch.setattr(concurrent.futures, "ProcessPoolExecutor", FakePool)
    monkeypatch.setattr(concurrent.futures, "as_completed", fake_as_completed)

    class FakeArchive:
        _db_path = "uk.farchive"

    results = list(
        uk_bench._run_bench(
            [
                {
                    "statute_id": "ukpga/2000/1",
                    "type": "ukpga",
                    "year": 2000,
                    "n_effects": 0,
                }
            ],
            cast(Farchive, FakeArchive()),
            workers=2,
        )
    )

    assert len(results) == 1
    result = results[0]
    assert result.bench_status == "ERR"
    assert result.error == "RuntimeError: worker submit failed"
    assert result.bench_exception_count == 1
    assert result.bench_exception_rule_counts == {"uk_bench_unclassified_exception": 1}


def test_uk_bench_sequential_scorer_failure_becomes_typed_row(monkeypatch) -> None:
    def fail_score(*args, **kwargs):
        raise RuntimeError("sequential scorer failed")

    monkeypatch.setattr(uk_bench, "_score_statute", fail_score)

    class FakeArchive:
        _db_path = "uk.farchive"

    results = list(
        uk_bench._run_bench(
            [
                {
                    "statute_id": "ukpga/2000/1",
                    "type": "ukpga",
                    "year": 2000,
                    "n_effects": 0,
                }
            ],
            cast(Farchive, FakeArchive()),
            workers=1,
            allow_metadata_backfill=False,
            allow_oracle_alignment=False,
            applicability_mode="effective_date_only",
            authority_mode="source_text_only",
            allow_metadata_only_effects=False,
        )
    )

    assert len(results) == 1
    result = results[0]
    assert result.bench_status == "ERR"
    assert result.error == "RuntimeError: sequential scorer failed"
    assert result.bench_exception_count == 1
    assert result.bench_exception_rule_counts == {"uk_bench_unclassified_exception": 1}
    assert result.uk_metadata_backfill_enabled is False
    assert result.uk_oracle_alignment_enabled is False
    assert result.uk_applicability_mode == "effective_date_only"
    assert result.uk_authority_mode == "source_text_only"
    assert result.uk_metadata_only_effects_enabled is False


def test_uk_bench_classifies_too_small_oracle_source(monkeypatch) -> None:
    class FakeArchive:
        def get(self, url: str) -> bytes:
            if url.endswith("/enacted/data.xml"):
                return b"<xml>" + (b"x" * 200)
            return b"<short/>"

    monkeypatch.setattr(uk_bench, "_load_effect_row_counts", lambda _sid, _archive: (0, 0, {}, 0, {}, ()))

    result = uk_bench._score_statute(
        {
            "statute_id": "ukpga/2000/1",
            "type": "ukpga",
            "year": 2000,
            "n_effects": 0,
            "n_effect_feed_pages": 0,
            "enacted_url": "https://www.legislation.gov.uk/ukpga/2000/1/enacted/data.xml",
            "current_url": "https://www.legislation.gov.uk/ukpga/2000/1/data.xml",
        },
        cast(Farchive, FakeArchive()),
    )

    assert result.bench_status == "NO_ORACLE"
    assert result.enacted_source_status == "available"
    assert result.oracle_source_status == "too_small"
    assert result.oracle_source_size == len(b"<short/>")
    assert result.enacted_source_sha256 == hashlib.sha256(b"<xml>" + (b"x" * 200)).hexdigest()
    assert result.oracle_source_sha256 == hashlib.sha256(b"<short/>").hexdigest()
    assert result.comparison_class == "no_oracle_eids"


def test_uk_bench_no_enacted_preserves_oracle_source_state(monkeypatch) -> None:
    class FakeArchive:
        def get(self, url: str) -> bytes:
            if url.endswith("/enacted/data.xml"):
                return b"<short/>"
            return b"<xml>" + (b"x" * 200)

    monkeypatch.setattr(uk_bench, "_load_effect_row_counts", lambda _sid, _archive: (0, 0, {}, 0, {}, ()))

    result = uk_bench._score_statute(
        {
            "statute_id": "ukpga/2000/1",
            "type": "ukpga",
            "year": 2000,
            "n_effects": 0,
            "n_effect_feed_pages": 0,
            "enacted_url": "https://www.legislation.gov.uk/ukpga/2000/1/enacted/data.xml",
            "current_url": "https://www.legislation.gov.uk/ukpga/2000/1/data.xml",
        },
        cast(Farchive, FakeArchive()),
    )

    assert result.bench_status == "NO_ENACTED"
    assert result.enacted_source_status == "too_small"
    assert result.enacted_source_size == len(b"<short/>")
    assert result.enacted_source_sha256 == hashlib.sha256(b"<short/>").hexdigest()
    assert result.oracle_source_status == "available"
    assert result.oracle_source_size > 100
    assert result.oracle_source_sha256 == hashlib.sha256(b"<xml>" + (b"x" * 200)).hexdigest()
    assert result.comparison_class == "no_enacted_eids"


def test_uk_bench_classifies_multiple_choices_enacted_source(monkeypatch) -> None:
    class FakeArchive:
        def get(self, url: str) -> bytes:
            if url.endswith("/enacted/data.xml"):
                return b"HTTP 300 Multiple Choices"
            return b"<xml>" + (b"x" * 200)

    monkeypatch.setattr(uk_bench, "_load_effect_row_counts", lambda _sid, _archive: (0, 0, {}, 0, {}, ()))

    result = uk_bench._score_statute(
        {
            "statute_id": "ukpga/1955/18",
            "type": "ukpga",
            "year": 1955,
            "n_effects": 0,
            "n_effect_feed_pages": 0,
            "enacted_url": "https://www.legislation.gov.uk/ukpga/1955/18/enacted/data.xml",
            "current_url": "https://www.legislation.gov.uk/ukpga/1955/18/data.xml",
        },
        cast(Farchive, FakeArchive()),
    )

    assert result.bench_status == "NO_ENACTED"
    assert result.enacted_source_status == "multiple_choices"
    assert result.enacted_source_size == len(b"HTTP 300 Multiple Choices")
    assert result.oracle_source_status == "available"
    assert result.comparison_class == "no_enacted_eids"


def test_uk_bench_build_corpus_index_records_source_states() -> None:
    class SimpleRows:
        def __init__(self, rows: list[tuple[str]]) -> None:
            self._rows = rows

        def fetchall(self) -> list[tuple[str]]:
            return self._rows

    class FakeConnection:
        def execute(self, query: str):
            if "%/enacted/data.xml" in query:
                return SimpleRows([
                    ("https://www.legislation.gov.uk/ukpga/2000/1/enacted/data.xml",),
                    ("https://www.legislation.gov.uk/ukpga/2000/2/enacted/data.xml",),
                ])
            if "%/data.feed%" in query:
                return SimpleRows([
                    ("https://www.legislation.gov.uk/changes/affected/ukpga/2000/1/data.feed",),
                ])
            return SimpleRows([
                ("https://www.legislation.gov.uk/ukpga/2000/1/data.xml",),
                ("https://www.legislation.gov.uk/ukpga/2000/2/data.xml",),
            ])

    class FakeArchive:
        _conn = FakeConnection()

        def get(self, url: str) -> bytes | None:
            if url.endswith("/ukpga/2000/1/enacted/data.xml"):
                return b"x" * 100
            if url.endswith("/ukpga/2000/1/data.xml"):
                return b"<short/>"
            if url.endswith("/ukpga/2000/2/enacted/data.xml"):
                return None
            return b"x" * 100

    rows = uk_bench._build_corpus_index(cast(Farchive, FakeArchive()))

    assert rows == [
        {
            "statute_id": "ukpga/2000/1",
            "type": "ukpga",
            "year": 2000,
            "source_locator_form": "numeric",
            "metadata_statute_id": "ukpga/2000/1",
            "has_enacted": True,
            "has_consolidated": True,
            "n_effects": 1,
            "n_effect_feed_pages": 1,
            "enacted_url": "https://www.legislation.gov.uk/ukpga/2000/1/enacted/data.xml",
            "current_url": "https://www.legislation.gov.uk/ukpga/2000/1/data.xml",
            "enacted_source_status": "available",
            "oracle_source_status": "too_small",
            "enacted_source_size": 100,
            "oracle_source_size": len(b"<short/>"),
            "enacted_source_sha256": hashlib.sha256(b"x" * 100).hexdigest(),
            "oracle_source_sha256": hashlib.sha256(b"<short/>").hexdigest(),
        },
        {
            "statute_id": "ukpga/2000/2",
            "type": "ukpga",
            "year": 2000,
            "source_locator_form": "numeric",
            "metadata_statute_id": "ukpga/2000/2",
            "has_enacted": True,
            "has_consolidated": True,
            "n_effects": 0,
            "n_effect_feed_pages": 0,
            "enacted_url": "https://www.legislation.gov.uk/ukpga/2000/2/enacted/data.xml",
            "current_url": "https://www.legislation.gov.uk/ukpga/2000/2/data.xml",
            "enacted_source_status": "absent",
            "oracle_source_status": "available",
            "enacted_source_size": 0,
            "oracle_source_size": 100,
            "enacted_source_sha256": "",
            "oracle_source_sha256": hashlib.sha256(b"x" * 100).hexdigest(),
        },
    ]


def test_uk_bench_build_corpus_index_suppresses_repaired_multiple_choice_aliases() -> None:
    regnal_enacted = b"""<?xml version="1.0"?>
<Legislation xmlns="http://www.legislation.gov.uk/namespaces/legislation"
             xmlns:ukm="http://www.legislation.gov.uk/namespaces/metadata"
             NumberOfProvisions="1">
  <ukm:Metadata>
    <ukm:Year Value="1955"/>
    <ukm:Number Value="18"/>
  </ukm:Metadata>
  <Body><P1 id="p1"><Pnumber>1</Pnumber><P1para><Text>leaf enacted</Text></P1para></P1></Body>
</Legislation>"""
    regnal_current = regnal_enacted.replace(b"leaf enacted", b"leaf current")

    class SimpleRows:
        def __init__(self, rows: list[tuple[str]]) -> None:
            self._rows = rows

        def fetchall(self) -> list[tuple[str]]:
            return self._rows

    class FakeConnection:
        def execute(self, query: str):
            if "%/enacted/data.xml" in query:
                return SimpleRows([
                    ("https://www.legislation.gov.uk/ukpga/1955/18/enacted/data.xml",),
                    ("https://www.legislation.gov.uk/ukpga/Eliz2/3-4/18/enacted/data.xml",),
                ])
            if "%/data.feed%" in query:
                return SimpleRows([
                    ("https://www.legislation.gov.uk/changes/affected/ukpga/1955/18/data.feed",),
                ])
            return SimpleRows([
                ("https://www.legislation.gov.uk/ukpga/1955/18/data.xml",),
                ("https://www.legislation.gov.uk/ukpga/Eliz2/3-4/18/data.xml",),
            ])

    class FakeArchive:
        _conn = FakeConnection()

        def get(self, url: str) -> bytes | None:
            if "/ukpga/1955/18/" in url:
                return b"HTTP 300 Multiple Choices"
            if url.endswith("/ukpga/Eliz2/3-4/18/enacted/data.xml"):
                return regnal_enacted
            if url.endswith("/ukpga/Eliz2/3-4/18/data.xml"):
                return regnal_current
            return None

    rows = uk_bench._build_corpus_index(cast(Farchive, FakeArchive()))

    assert rows == [
        {
            "statute_id": "ukpga/Eliz2/3-4/18",
            "type": "ukpga",
            "year": 1955,
            "source_locator_form": "regnal",
            "metadata_statute_id": "ukpga/1955/18",
            "has_enacted": True,
            "has_consolidated": True,
            "n_effects": 0,
            "n_effect_feed_pages": 0,
            "enacted_url": "https://www.legislation.gov.uk/ukpga/Eliz2/3-4/18/enacted/data.xml",
            "current_url": "https://www.legislation.gov.uk/ukpga/Eliz2/3-4/18/data.xml",
            "enacted_source_status": "available",
            "oracle_source_status": "available",
            "enacted_source_size": len(regnal_enacted),
            "oracle_source_size": len(regnal_current),
            "enacted_source_sha256": hashlib.sha256(regnal_enacted).hexdigest(),
            "oracle_source_sha256": hashlib.sha256(regnal_current).hexdigest(),
        },
    ]


def test_uk_bench_replay_regime_threads_compile_and_skips_oracle_adapter(monkeypatch, tmp_path) -> None:
    from lawvm.uk_legislation import oracle_align, replay_conserved, uk_amendment_replay
    from lawvm.uk_legislation.replay_conserved import UKApplyResult
    from lawvm.core.filter_result import FilterResult, assert_filter_result_conservation
    from lawvm.uk_legislation.effects import UKEffectRecord

    class FakeArchive:
        def get(self, _url: str) -> bytes:
            return b"<xml>" + (b"x" * 200)

    enacted_ir = IRStatute(
        statute_id="ukpga/2000/1",
        title="Demo",
        body=IRNode(
            kind=IRNodeKind.BODY,
            children=(IRNode(kind=IRNodeKind.SECTION, attrs={"eId": "section-1"}),),
        ),
    )
    compile_seen: dict[str, object] = {}
    replay_seen: dict[str, object] = {}

    class FakePipeline:
        def __init__(self, repo_root: Path):
            compile_seen["repo_root"] = repo_root

        def compile_ops_for_statute(
            self,
            statute_id: str,
            *,
            archive: Farchive,
            allow_metadata_backfill: bool,
            applicability_mode: str,
            authority_mode: str,
            allow_metadata_only_effects: bool,
            authority_rejections_out: list[dict[str, object]],
            lowering_rejections_out: list[dict[str, object]],
            effect_diagnostics_out: list[dict[str, object]] | None = None,
            compile_phase_timings_out: dict[str, float] | None = None,
            diagnostic_replay_filter_mode: object | None = None,
            preloaded_effects: object | None = None,
        ) -> list[object]:
            compile_seen["statute_id"] = statute_id
            compile_seen["archive"] = archive
            compile_seen["allow_metadata_backfill"] = allow_metadata_backfill
            compile_seen["allow_metadata_only_effects"] = allow_metadata_only_effects
            compile_seen["applicability_mode"] = applicability_mode
            compile_seen["authority_mode"] = authority_mode
            compile_seen["diagnostic_replay_filter_mode"] = diagnostic_replay_filter_mode
            compile_seen["preloaded_effects"] = preloaded_effects
            authority_rejections_out.append({"rule_id": "uk_authority_source_text_only_missing"})
            lowering_rejections_out.append({"rule_id": "uk_effect_lowering_no_ops_rejected", "blocking": True})
            lowering_rejections_out.append({"rule_id": "uk_effect_legacy_unmarked_rejected"})
            lowering_rejections_out.append({"rule_id": "uk_effect_nonstructural_no_ops_rejected", "blocking": False})
            if compile_phase_timings_out is not None:
                compile_phase_timings_out["compile_lower_effect"] = 0.25
            if effect_diagnostics_out is not None:
                effect_diagnostics_out.append(
                    {
                        "rule_id": "uk_effect_source_pathology_classified",
                        "phase": "lowering",
                        "source_pathology": "missing_extracted_source",
                        "blocking": False,
                    }
                )
                effect_diagnostics_out.append(
                    {
                        "rule_id": "uk_manual_compile_frontier_classified",
                        "phase": "lowering",
                        "manual_compile_status": "source_insufficient",
                        "manual_compile_rule_id": "uk_manual_frontier_missing_payload_source_insufficient",
                        "blocking": False,
                    }
                )
                effect_diagnostics_out.append(
                    {
                        "rule_id": "uk_affecting_act_xml_missing_rejected",
                        "phase": "acquisition",
                        "blocking": True,
                    }
                )
            return []

    # Production routes replay through the §1.8 conserved wrapper
    # (``replay_uk_ops_conserved``), consuming its ``.statute``. The fake mirrors
    # that wrapper's signature (it forwards the SAME replay kwargs) and returns a
    # ``UKApplyResult`` so the bench's ``.statute`` unwrap is exercised.
    def fake_replay_uk_ops_conserved(
        ir: IRStatute,
        ops: list[object],
        *,
        eid_map: dict[str, str],
        text_map: dict[str, str],
        allow_oracle_alignment: bool,
        adjudications_out: list[object],
        replay_phase_timings_out: dict[str, float] | None = None,
    ) -> UKApplyResult:
        replay_seen["ir"] = ir
        replay_seen["ops"] = ops
        replay_seen["eid_map"] = eid_map
        replay_seen["text_map"] = text_map
        replay_seen["allow_oracle_alignment"] = allow_oracle_alignment
        replay_seen["replay_phase_timings_out"] = replay_phase_timings_out
        if replay_phase_timings_out is not None:
            replay_phase_timings_out["replay_apply_insert"] = 0.125
        adjudications_out.append(
            CompileAdjudication(
                kind="uk_replay_target_not_found",
                message="Target missing",
                source_statute="ukpga/2000/1",
                blocking=True,
                phase="replay",
                op_id="op-1",
                detail={"target": "section:1"},
            )
        )
        filter_result = FilterResult(accepted_items=(), rejected_items=())
        return UKApplyResult(
            statute=ir,
            filter_result=filter_result,
            conservation_report=assert_filter_result_conservation((), filter_result),
        )

    def fail_align(*_args: object, **_kwargs: object) -> object:
        raise AssertionError("post-replay oracle adapter must be disabled")

    monkeypatch.setattr(uk_bench, "parse_uk_statute_ir_bytes", lambda *args, **kwargs: enacted_ir)
    monkeypatch.setattr(
        uk_bench,
        "extract_eid_map_bytes",
        lambda _data: {"eid_map": {"oracle-node": "section-1"}, "text_map": {}},
    )
    effect_sentinel = UKEffectRecord(
        effect_id="effect-1",
        effect_type="repealed",
        applied=True,
        requires_applied=False,
        modified="",
        affected_uri="",
        affected_class="UnitedKingdomPublicGeneralAct",
        affected_year="2000",
        affected_number="1",
        affected_provisions="s. 1",
        affecting_uri="",
        affecting_class="UnitedKingdomPublicGeneralAct",
        affecting_year="2001",
        affecting_number="1",
        affecting_provisions="s. 2",
        affecting_title="",
        in_force_dates=[],
    )
    monkeypatch.setattr(
        uk_bench,
        "_load_effect_row_counts",
        lambda _sid, _archive: uk_bench._EffectRowCounts(
            1,
            0,
            {},
            0,
            {},
            (),
            (effect_sentinel,),
        ),
    )
    monkeypatch.setattr(uk_amendment_replay, "UKReplayPipeline", FakePipeline)
    monkeypatch.setattr(
        replay_conserved, "replay_uk_ops_conserved", fake_replay_uk_ops_conserved
    )
    monkeypatch.setattr(oracle_align, "align_uk_replay_to_oracle_with_report", fail_align)

    archive = cast(Farchive, FakeArchive())
    result = uk_bench._score_statute(
        {
            "statute_id": "ukpga/2000/1",
            "type": "ukpga",
            "year": 2000,
            "n_effects": 1,
            "n_effect_feed_pages": 1,
            "enacted_url": "https://www.legislation.gov.uk/ukpga/2000/1/enacted/data.xml",
            "current_url": "https://www.legislation.gov.uk/ukpga/2000/1/data.xml",
        },
        archive,
        do_replay=True,
        repo_root=tmp_path,
        allow_metadata_backfill=False,
        allow_oracle_alignment=False,
        applicability_mode="effective_date_only",
        authority_mode="source_text_only",
        allow_metadata_only_effects=False,
        record_replay_subphases=True,
    )

    assert compile_seen["repo_root"] == tmp_path
    assert compile_seen["statute_id"] == "ukpga/2000/1"
    assert compile_seen["archive"] is archive
    assert compile_seen["allow_metadata_backfill"] is False
    assert compile_seen["allow_metadata_only_effects"] is False
    assert compile_seen["applicability_mode"] == "effective_date_only"
    assert compile_seen["authority_mode"] == "source_text_only"
    assert compile_seen["preloaded_effects"] == (effect_sentinel,)
    assert replay_seen["allow_oracle_alignment"] is False
    assert replay_seen["replay_phase_timings_out"] == {"replay_apply_insert": 0.125}
    assert result.phase_timings["replay_apply_insert"] == 0.125
    assert "replay" not in result.phase_timings
    assert result.uk_metadata_backfill_enabled is False
    assert result.uk_oracle_alignment_enabled is False
    assert result.uk_metadata_only_effects_enabled is False
    assert result.uk_authority_rejection_count == 1
    assert result.uk_authority_rejection_rule_counts == {
        "uk_authority_source_text_only_missing": 1,
    }
    assert result.effect_source_pathology_counts == {"missing_extracted_source": 1}
    assert result.manual_compile_status_counts == {"source_insufficient": 1}
    assert result.manual_compile_rule_counts == {
        "uk_manual_frontier_missing_payload_source_insufficient": 1,
    }
    assert result.source_acquisition_observation_count == 1
    assert result.source_acquisition_observation_rule_counts == {
        "uk_affecting_act_xml_missing_rejected": 1,
    }
    assert result.source_acquisition_rejection_count == 1
    assert result.source_acquisition_rejection_rule_counts == {
        "uk_affecting_act_xml_missing_rejected": 1,
    }
    assert result.uk_authority_observations == (
        {"rule_id": "uk_authority_source_text_only_missing"},
    )
    assert result.lowering_rejections == (
        {"rule_id": "uk_effect_lowering_no_ops_rejected", "blocking": True},
        {"rule_id": "uk_effect_legacy_unmarked_rejected"},
        {"rule_id": "uk_effect_nonstructural_no_ops_rejected", "blocking": False},
    )
    assert [row["rule_id"] for row in result.effect_diagnostics] == [
        "uk_effect_source_pathology_classified",
        "uk_manual_compile_frontier_classified",
        "uk_affecting_act_xml_missing_rejected",
    ]
    assert result.lowering_rejection_count == 3
    assert result.lowering_observation_count == 3
    assert result.lowering_observation_rule_counts == {
        "uk_effect_legacy_unmarked_rejected": 1,
        "uk_effect_lowering_no_ops_rejected": 1,
        "uk_effect_nonstructural_no_ops_rejected": 1,
    }
    assert result.lowering_rejection_rule_counts == {
        "uk_effect_legacy_unmarked_rejected": 1,
        "uk_effect_lowering_no_ops_rejected": 1,
        "uk_effect_nonstructural_no_ops_rejected": 1,
    }
    assert result.blocking_lowering_rejection_count == 2
    assert result.blocking_lowering_rejection_rule_counts == {
        "uk_effect_legacy_unmarked_rejected": 1,
        "uk_effect_lowering_no_ops_rejected": 1,
    }
    assert result.replay_adjudication_count == 1
    assert result.replay_adjudication_kind_counts == {
        "uk_replay_target_not_found": 1,
    }
    assert result.replay_adjudications == (
        {
            "kind": "uk_replay_target_not_found",
            "message": "Target missing",
            "source_statute": "ukpga/2000/1",
            "op_id": "op-1",
            "detail": {"target": "section:1"},
        },
    )
    assert result.uk_applicability_mode == "effective_date_only"
    assert result.uk_authority_mode == "source_text_only"
    assert result.uk_authority_rejection_count == 1
    assert result.oracle_alignment_changed_count == 0


def test_uk_bench_replay_preimage_gap_reclassifies_manual_frontier_row() -> None:
    diagnostics = [
        {
            "rule_id": "uk_manual_compile_frontier_classified",
            "effect_id": "key-gap",
            "owner_phase": "canonical_op_compilation",
            "manual_compile_status": "deterministic_frontend_supported",
            "manual_compile_rule_id": "uk_manual_frontier_deterministic_supported",
            "manual_compile_reason": "The row already lowers to replay operations.",
            "execution_authorization": {
                "executable": True,
                "effect_execution_authorization": True,
                "authorization_status": "effect_execution_authorization",
                "authorization_rule_id": "uk_execution_authorization_deterministic_supported",
            },
            "executable": True,
            "effect_execution_authorization": True,
            "authorization_status": "effect_execution_authorization",
            "authorization_rule_id": "uk_execution_authorization_deterministic_supported",
            "frontier_work_item": {
                "executable": True,
                "effect_execution_authorization": True,
                "authorization_status": "effect_execution_authorization",
                "detail": {
                    "execution_authorization": {
                        "executable": True,
                        "effect_execution_authorization": True,
                        "authorization_status": "effect_execution_authorization",
                    }
                },
            },
            "blocking": False,
        },
        {
            "rule_id": "uk_manual_compile_frontier_classified",
            "effect_id": "key-ok",
            "manual_compile_status": "deterministic_frontend_supported",
            "manual_compile_rule_id": "uk_manual_frontier_deterministic_supported",
            "manual_compile_reason": "The row already lowers to replay operations.",
            "blocking": False,
        },
    ]

    uk_bench._apply_replay_preimage_frontier_to_effect_diagnostics(
        diagnostics,
        (
            {
                "kind": "uk_replay_text_monetary_amount_preimage_gap",
                "op_id": "key-gap",
            },
        ),
    )

    assert diagnostics[0]["manual_compile_status"] == "source_insufficient"
    assert (
        diagnostics[0]["manual_compile_rule_id"]
        == "uk_manual_frontier_text_patch_preimage_chain_gap"
    )
    assert diagnostics[0]["replay_adjudication_kind"] == (
        "uk_replay_text_monetary_amount_preimage_gap"
    )
    assert diagnostics[0]["executable"] is False
    assert diagnostics[0]["effect_execution_authorization"] is False
    assert diagnostics[0]["authorization_status"] == "source_insufficient"
    assert diagnostics[0]["authorization_rule_id"] == (
        "uk_execution_authorization_source_insufficient"
    )
    assert diagnostics[0]["execution_authorization"]["effect_execution_authorization"] is False
    assert diagnostics[0]["authorization_reconciliation_rule_id"] == (
        "uk_manual_frontier_preimage_gap_authorization_reconciled"
    )
    assert diagnostics[0]["frontier_work_item"]["effect_execution_authorization"] is False
    assert diagnostics[0]["frontier_work_item"]["detail"]["execution_authorization"][
        "effect_execution_authorization"
    ] is False
    assert diagnostics[1]["manual_compile_status"] == "deterministic_frontend_supported"
    assert diagnostics[1]["manual_compile_rule_id"] == "uk_manual_frontier_deterministic_supported"


def test_uk_bench_replay_preimage_gap_reclassifies_frontier_shapes() -> None:
    for replay_kind in (
        "uk_replay_heading_text_preimage_gap",
        "uk_replay_text_insert_anchor_preimage_gap",
        "uk_replay_text_parenthetical_omission_preimage_gap",
    ):
        diagnostics = [
            {
                "rule_id": "uk_manual_compile_frontier_classified",
                "effect_id": "key-gap",
                "manual_compile_status": "deterministic_frontend_supported",
                "manual_compile_rule_id": "uk_manual_frontier_deterministic_supported",
                "manual_compile_reason": "The row already lowers to replay operations.",
                "blocking": False,
            },
        ]

        uk_bench._apply_replay_preimage_frontier_to_effect_diagnostics(
            diagnostics,
            ({"kind": replay_kind, "op_id": "key-gap"},),
        )

        assert diagnostics[0]["manual_compile_status"] == "source_insufficient"
        assert (
            diagnostics[0]["manual_compile_rule_id"]
            == "uk_manual_frontier_text_patch_preimage_chain_gap"
        )
        assert diagnostics[0]["replay_adjudication_kind"] == replay_kind


def test_uk_bench_score_statute_preserves_compile_diagnostics_on_replay_exception(
    monkeypatch,
    tmp_path,
) -> None:
    from lawvm.uk_legislation import uk_amendment_replay

    class FakeArchive:
        def get(self, _url: str) -> bytes:
            return b"<xml>" + (b"x" * 200)

    enacted_ir = IRStatute(
        statute_id="ukpga/2000/1",
        title="Demo",
        body=IRNode(
            kind=IRNodeKind.BODY,
            children=(IRNode(kind=IRNodeKind.SECTION, attrs={"eId": "section-1"}),),
        ),
    )

    class FakePipeline:
        def __init__(self, _repo_root: Path):
            pass

        def compile_ops_for_statute(
            self,
            _statute_id: str,
            *,
            archive: Farchive,
            allow_metadata_backfill: bool,
            applicability_mode: str,
            authority_mode: str,
            allow_metadata_only_effects: bool,
            authority_rejections_out: list[dict[str, object]],
            lowering_rejections_out: list[dict[str, object]],
            effect_diagnostics_out: list[dict[str, object]] | None = None,
            compile_phase_timings_out: dict[str, float] | None = None,
            diagnostic_replay_filter_mode: object | None = None,
            preloaded_effects: object | None = None,
        ) -> list[object]:
            assert archive is not None
            assert allow_metadata_backfill is True
            assert allow_metadata_only_effects is True
            assert applicability_mode == "effective_date_plus_feed_applied"
            assert authority_mode == "current_mixed"
            assert preloaded_effects is None
            if compile_phase_timings_out is not None:
                compile_phase_timings_out["compile_source_select"] = 0.125
            authority_rejections_out.append(
                {
                    "rule_id": "uk_authority_source_text_only_observed",
                    "blocking": False,
                }
            )
            authority_rejections_out.append(
                {
                    "rule_id": "uk_authority_source_text_only_missing",
                    "blocking": True,
                }
            )
            lowering_rejections_out.append(
                {
                    "rule_id": "uk_effect_lowering_no_ops_rejected",
                    "blocking": True,
                }
            )
            lowering_rejections_out.append(
                {
                    "rule_id": "uk_effect_nonstructural_no_ops_rejected",
                    "blocking": False,
                }
            )
            if effect_diagnostics_out is not None:
                effect_diagnostics_out.append(
                    {
                        "rule_id": "uk_effect_source_pathology_classified",
                        "source_pathology": "missing_extracted_source",
                        "blocking": False,
                    }
                )
                effect_diagnostics_out.append(
                    {
                        "rule_id": "uk_manual_compile_frontier_classified",
                        "manual_compile_status": "source_insufficient",
                        "manual_compile_rule_id": "uk_manual_frontier_missing_payload_source_insufficient",
                        "blocking": False,
                    }
                )
                effect_diagnostics_out.append(
                    {
                        "rule_id": "uk_affecting_act_xml_missing_rejected",
                        "blocking": True,
                    }
                )
            raise RuntimeError("compile blew up after diagnostics")

    monkeypatch.setattr(uk_bench, "parse_uk_statute_ir_bytes", lambda *args, **kwargs: enacted_ir)
    monkeypatch.setattr(
        uk_bench,
        "extract_eid_map_bytes",
        lambda _data: {"eid_map": {"oracle-node": "section-1"}, "text_map": {}},
    )
    monkeypatch.setattr(uk_bench, "_load_effect_row_counts", lambda _sid, _archive: (1, 0, {}, 0, {}, ()))
    monkeypatch.setattr(uk_amendment_replay, "UKReplayPipeline", FakePipeline)

    result = uk_bench._score_statute(
        {
            "statute_id": "ukpga/2000/1",
            "type": "ukpga",
            "year": 2000,
            "n_effects": 1,
            "n_effect_feed_pages": 1,
            "enacted_url": "https://www.legislation.gov.uk/ukpga/2000/1/enacted/data.xml",
            "current_url": "https://www.legislation.gov.uk/ukpga/2000/1/data.xml",
        },
        cast(Farchive, FakeArchive()),
        do_replay=True,
        repo_root=tmp_path,
    )

    assert result.n_ops == -1
    assert result.replay_error == "RuntimeError: compile blew up after diagnostics"
    assert result.uk_authority_observation_count == 2
    assert result.uk_authority_observation_rule_counts == {
        "uk_authority_source_text_only_missing": 1,
        "uk_authority_source_text_only_observed": 1,
    }
    assert result.uk_authority_rejection_count == 1
    assert result.uk_authority_rejection_rule_counts == {
        "uk_authority_source_text_only_missing": 1,
    }
    assert result.lowering_rejection_count == 2
    assert result.lowering_observation_count == 2
    assert result.lowering_observation_rule_counts == {
        "uk_effect_lowering_no_ops_rejected": 1,
        "uk_effect_nonstructural_no_ops_rejected": 1,
    }
    assert result.lowering_rejection_rule_counts == {
        "uk_effect_lowering_no_ops_rejected": 1,
        "uk_effect_nonstructural_no_ops_rejected": 1,
    }
    assert result.blocking_lowering_rejection_count == 1
    assert result.blocking_lowering_rejection_rule_counts == {
        "uk_effect_lowering_no_ops_rejected": 1,
    }
    assert result.effect_source_pathology_counts == {"missing_extracted_source": 1}
    assert result.manual_compile_status_counts == {"source_insufficient": 1}
    assert result.manual_compile_rule_counts == {
        "uk_manual_frontier_missing_payload_source_insufficient": 1,
    }
    assert result.source_acquisition_observation_count == 1
    assert result.source_acquisition_observation_rule_counts == {
        "uk_affecting_act_xml_missing_rejected": 1,
    }
    assert result.source_acquisition_rejection_count == 1
    assert result.source_acquisition_rejection_rule_counts == {
        "uk_affecting_act_xml_missing_rejected": 1,
    }
    assert result.uk_authority_observations == (
        {
            "rule_id": "uk_authority_source_text_only_observed",
            "blocking": False,
        },
        {
            "rule_id": "uk_authority_source_text_only_missing",
            "blocking": True,
        },
    )
    assert result.lowering_rejections == (
        {
            "rule_id": "uk_effect_lowering_no_ops_rejected",
            "blocking": True,
        },
        {
            "rule_id": "uk_effect_nonstructural_no_ops_rejected",
            "blocking": False,
        },
    )
    assert [row["rule_id"] for row in result.effect_diagnostics] == [
        "uk_effect_source_pathology_classified",
        "uk_manual_compile_frontier_classified",
        "uk_affecting_act_xml_missing_rejected",
    ]


def test_uk_bench_commencement_error_preserves_effect_feed_parse_observations(
    monkeypatch,
) -> None:
    from lawvm.uk_legislation import effects as effects_mod

    class FakeArchive:
        def get(self, _url: str) -> bytes:
            return b"<xml>" + (b"x" * 200)

    enacted_ir = IRStatute(
        statute_id="ukpga/2000/1",
        title="Demo",
        body=IRNode(
            kind=IRNodeKind.BODY,
            children=(IRNode(kind=IRNodeKind.SECTION, attrs={"eId": "section-1"}),),
        ),
    )

    def fake_load_effects_for_statute_from_archive(
        _statute_id: str,
        _archive: Farchive,
        *,
        parse_rejections_out: list[dict[str, object]] | None = None,
    ) -> list[object]:
        if parse_rejections_out is not None:
            parse_rejections_out.append(
                {
                    "rule_id": "uk_effect_feed_xml_parse_rejected",
                    "blocking": True,
                }
            )
        raise ValueError("commencement feed parse failed")

    monkeypatch.setattr(uk_bench, "parse_uk_statute_ir_bytes", lambda *args, **kwargs: enacted_ir)
    monkeypatch.setattr(
        uk_bench,
        "extract_eid_map_bytes",
        lambda _data: {"eid_map": {"oracle-node": "section-1"}, "text_map": {}},
    )
    monkeypatch.setattr(uk_bench, "_load_effect_row_counts", lambda _sid, _archive: (1, 0, {}, 0, {}, ()))
    monkeypatch.setattr(
        effects_mod,
        "load_effects_for_statute_from_archive",
        fake_load_effects_for_statute_from_archive,
    )

    result = uk_bench._score_statute(
        {
            "statute_id": "ukpga/2000/1",
            "type": "ukpga",
            "year": 2000,
            "n_effects": 1,
            "n_effect_feed_pages": 1,
            "enacted_url": "https://www.legislation.gov.uk/ukpga/2000/1/enacted/data.xml",
            "current_url": "https://www.legislation.gov.uk/ukpga/2000/1/data.xml",
        },
        cast(Farchive, FakeArchive()),
        do_commencement=True,
    )

    assert result.commencement_error == "ValueError: commencement feed parse failed"
    assert result.effect_feed_rejection_count == 1
    assert result.effect_feed_rejection_rule_counts == {
        "uk_effect_feed_xml_parse_rejected": 1,
    }
    assert result.effect_feed_observation_count == 1
    assert result.effect_feed_observation_rule_counts == {
        "uk_effect_feed_xml_parse_rejected": 1,
    }
