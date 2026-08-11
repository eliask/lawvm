"""Tests for the read-only accidental-complexity ledger."""

from __future__ import annotations

from pathlib import Path
from typing import cast

from scripts.inventory_complexity import (
    build_report,
    collect_complexity,
)


def _write_module(root: Path, relative: str, text: str) -> None:
    path = root / relative
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")


def test_collect_complexity_counts_control_flow_and_lexical_loc(tmp_path: Path) -> None:
    _write_module(
        tmp_path,
        "src/lawvm/example.py",
        """# comment

def choose(value: int) -> int:
    if value > 0 and value != 3:
        for candidate in (value, value + 1):
            if candidate:
                return candidate
    return 0
""",
    )

    metrics, failures = collect_complexity(tmp_path, scope="source")

    assert not failures
    assert len(metrics) == 1
    metric = metrics[0]
    assert metric.path == "src/lawvm/example.py"
    assert metric.scope == "source"
    assert metric.physical_loc == 8
    assert metric.code_loc == 6
    assert metric.function_count == 1
    assert metric.import_count == 0
    assert metric.branch_count == 4  # two ifs, one loop, and one boolean operand
    assert metric.max_control_depth == 3
    assert metric.triage_score == metric.statement_count + 3 * 4 + 5 * 3
    assert [function.qualified_name for function in metric.functions] == [
        "lawvm.example.choose"
    ]
    function = metric.functions[0]
    assert function.start_line == 3
    assert function.executable_statements == 5
    assert function.branch_count == 4
    assert function.max_control_depth == 3
    assert metric.public_exports.status == "not_declared"
    assert metric.import_evidence.status == "not_measured"


def test_function_and_export_evidence_are_typed_and_deterministic(tmp_path: Path) -> None:
    _write_module(
        tmp_path,
        "src/lawvm/example.py",
        """__all__ = [\"choose\"]

def choose(value: int) -> int:
    return value
""",
    )

    report = build_report(tmp_path, scope="source")
    rows = cast(list[dict[str, object]], report["files"])
    row = rows[0]
    exports = cast(dict[str, object], row["public_exports"])
    entrypoints = cast(dict[str, object], row["entrypoints"])
    functions = cast(tuple[dict[str, object], ...], row["functions"])

    assert exports == {
        "names": ("choose",),
        "reason": None,
        "status": "measured",
    }
    assert entrypoints["status"] == "not_measured"
    assert functions[0]["qualified_name"] == "lawvm.example.choose"
    assert functions[0]["executable_statements"] == 1
    assert report["associations"] == {
        "reason": "--with-roles was not requested",
        "status": "not_measured",
    }
    rankings = cast(dict[str, object], report["rankings"])
    assert rankings["by_function_statement_count"] == ["lawvm.example.choose"]


def test_build_report_is_sorted_and_preserves_parse_failures(tmp_path: Path) -> None:
    _write_module(tmp_path, "src/lawvm/zeta.py", "value = 1\n")
    _write_module(tmp_path, "src/lawvm/alpha.py", "if :\n")
    _write_module(tmp_path, "tests/test_small.py", "def test_small():\n    pass\n")

    report = build_report(tmp_path, scope=None)
    files = cast(list[dict[str, object]], report["files"])
    assert [row["path"] for row in files] == [
        "src/lawvm/zeta.py",
        "tests/test_small.py",
    ]
    assert report["scope"] == "all"
    assert report["schema_id"] == "lawvm.complexity_ledger"
    assert report["schema_version"] == 1
    summary = cast(dict[str, object], report["summary"])
    rankings = cast(dict[str, object], report["rankings"])
    statement_ranking = cast(list[str], rankings["by_statement_count"])
    assert summary["file_count"] == 2
    assert summary["parse_failure_count"] == 1
    assert statement_ranking[0] == "tests/test_small.py"


def test_build_report_is_deterministic_for_repeated_reads(tmp_path: Path) -> None:
    _write_module(tmp_path, "src/lawvm/a.py", "class A:\n    pass\n")
    _write_module(tmp_path, "tests/test_a.py", "assert True\n")

    first = build_report(tmp_path)
    second = build_report(tmp_path)

    assert first == second
