"""Tests for the observation-only A1 guard-drill repetition census."""
from __future__ import annotations

from pathlib import Path

from scripts.inventory_guard_drill_repetitions import build_report


def test_synthetic_census_requires_and_counts_three_live_envelopes(tmp_path: Path) -> None:
    source = """
def drill_one():
    _drive_per_op_apply_gate()

def drill_two():
    _drive_per_op_apply_gate()

def drill_three():
    _drive_per_op_apply_gate()

def drill_other():
    unrelated_builder()
"""
    path = tmp_path / "tests/test_fi_guard_liveness.py"
    path.parent.mkdir()
    path.write_text(source, encoding="utf-8")

    report = build_report(tmp_path, source_path=path)

    assert report.authority == "observation_only"
    assert report.status == "measured"
    assert report.repetition_count == 3
    assert report.threshold_met is True
    assert [row.function_name for row in report.envelopes] == [
        "drill_one",
        "drill_two",
        "drill_three",
    ]


def test_real_fi_drill_census_meets_threshold_without_reauthorizing_state() -> None:
    report = build_report()

    assert report.authority == "observation_only"
    assert report.status == "measured"
    assert report.threshold_met is True
    assert report.repetition_count >= 3
    names = {row.function_name for row in report.envelopes}
    assert {
        "drill_granularity_escalation_at_op_apply_lane",
        "drill_payload_smuggling_at_op_apply_lane",
        "drill_unstated_migration_at_op_apply_lane",
    } <= names


def test_unparseable_drill_source_is_a_typed_residual(tmp_path: Path) -> None:
    path = tmp_path / "test_fi_guard_liveness.py"
    path.write_text("def drill_broken(:\n    pass\n", encoding="utf-8")

    report = build_report(tmp_path, source_path=path)

    assert report.status == "parse_failure"
    assert report.threshold_met is False
    assert report.parse_failures[0].error_type == "SyntaxError"
