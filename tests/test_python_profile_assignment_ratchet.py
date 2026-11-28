"""Generated LawVM Python profile-assignment hard gate.

Enforcement: ``notes/LAWVM_PYTHON_ENFORCEMENT_SPEC.md`` §2.
Scanner: ``scripts/inventory_python_profile_assignment.py``.
Baseline: ``tests/data/python_profile_assignment_baseline.json`` (shrink-only
banked import residuals; hard-zero for unknown/parse/unresolved cone imports).

Does not authorize replay. Does not prove deep ownership or ambient purity.
"""

import functools
import argparse
import json
from pathlib import Path
from typing import Any, cast

from scripts.inventory_python_profile_assignment import (
    assign_primary_profile,
    assert_profile_assignment_gate,
    bankable_residual_keys,
    baseline_payload,
    build_profile_assignment_report,
    evaluate_against_baseline,
    hard_zero_residuals,
    load_baseline,
)
import pytest

# One worker owns this module so its cached live-tree scan runs once.
pytestmark = pytest.mark.xdist_group("test_python_profile_assignment_ratchet")

_REPO_ROOT = Path(__file__).resolve().parents[1]
_BASELINE_PATH = _REPO_ROOT / "tests/data/python_profile_assignment_baseline.json"


def test_core_module_is_semantic() -> None:
    profile, rule = assign_primary_profile(
        "lawvm.core.tree_ops",
        rel_path="src/lawvm/core/tree_ops.py",
        in_semantic_cone=False,
    )
    assert profile == "semantic"
    assert rule == "package.core"


def test_tools_module_is_tooling() -> None:
    profile, rule = assign_primary_profile(
        "lawvm.tools.cli",
        rel_path="src/lawvm/tools/cli.py",
        in_semantic_cone=False,
    )
    assert profile == "tooling"
    assert rule == "package.tools"


def test_frontend_cli_adapter_is_tooling() -> None:
    profile, rule = assign_primary_profile(
        "lawvm.japan.cli",
        rel_path="src/lawvm/japan/cli.py",
        in_semantic_cone=False,
    )
    assert profile == "tooling"
    assert rule == "frontend_cli_adapter"


def test_unknown_profile_is_never_other() -> None:
    profile, rule = assign_primary_profile(
        "lawvm.mystery_unmapped_pkg.widget",
        rel_path="src/lawvm/mystery_unmapped_pkg/widget.py",
        in_semantic_cone=False,
    )
    assert profile == "unknown"
    assert profile != "other"
    assert rule == "unmapped_lawvm_module"


def test_unknown_profile_fails_hard_zero() -> None:
    report = {
        "residuals": [
            {
                "kind": "unknown_profile",
                "module": "lawvm.mystery_unmapped_pkg.widget",
                "detail": "rule=unmapped_lawvm_module",
                "path": "src/lawvm/mystery_unmapped_pkg/widget.py",
                "imported": "",
            }
        ]
    }
    baseline = {
        "production_imports_tooling": [],
        "semantic_imports_boundary": [],
    }
    violations = evaluate_against_baseline(cast(dict[str, object], report), cast(dict[str, object], baseline))
    assert any(item.startswith("HARD unknown_profile:") for item in violations)


def test_production_imports_tooling_fails_when_new() -> None:
    report = {
        "residuals": [
            {
                "kind": "production_imports_tooling",
                "module": "lawvm.core.example",
                "detail": "lawvm.core.example -> lawvm.tools.cli",
                "path": "src/lawvm/core/example.py",
                "imported": "lawvm.tools.cli",
            }
        ]
    }
    baseline = {
        "production_imports_tooling": [],
        "semantic_imports_boundary": [],
    }
    violations = evaluate_against_baseline(cast(dict[str, object], report), cast(dict[str, object], baseline))
    assert any(
        item.startswith("NEW production_imports_tooling:") for item in violations
    )


def test_banked_production_imports_tooling_is_allowed() -> None:
    edge = "lawvm.core.example -> lawvm.tools.cli"
    report = {
        "residuals": [
            {
                "kind": "production_imports_tooling",
                "module": "lawvm.core.example",
                "detail": edge,
                "path": "src/lawvm/core/example.py",
                "imported": "lawvm.tools.cli",
            }
        ]
    }
    baseline = {
        "production_imports_tooling": [edge],
        "semantic_imports_boundary": [],
    }
    assert evaluate_against_baseline(cast(dict[str, object], report), cast(dict[str, object], baseline)) == []


@functools.cache
def _repo_profile_report() -> dict[str, Any]:
    return cast(dict[str, Any], build_profile_assignment_report(_REPO_ROOT))


class TestPythonProfileAssignmentRatchet:
    def test_no_hard_zero_residuals(self) -> None:
        report = _repo_profile_report()
        hard = hard_zero_residuals(report)
        assert hard == [], (
            "Hard-zero profile residuals must be empty "
            "(unknown/parse/unresolved). Found:\n"
            + "\n".join(f"  {row}" for row in hard[:20])
        )

    def test_every_assignment_uses_known_profile_or_is_residual(self) -> None:
        report = _repo_profile_report()
        rows = report["assignments"]
        assert isinstance(rows, list)
        bad = [
            row
            for row in rows
            if isinstance(row, dict)
            and row.get("primary_profile") not in {"semantic", "boundary", "tooling", "unknown"}
        ]
        assert bad == []
        unknowns = [
            row
            for row in rows
            if isinstance(row, dict) and row.get("primary_profile") == "unknown"
        ]
        # Unknown must appear only as a residual, never silently as other.
        residual_unknown = {
            str(row.get("module"))
            for row in report["residuals"]
            if isinstance(row, dict) and row.get("kind") == "unknown_profile"
        }
        for row in unknowns:
            assert str(row.get("module")) in residual_unknown

    def test_gate_clear_against_baseline(self) -> None:
        assert _BASELINE_PATH.exists(), (
            f"Missing {_BASELINE_PATH}; generate with "
            "`uv run python scripts/inventory_python_profile_assignment.py "
            "--update-baseline`."
        )
        report = cast(dict[str, Any], assert_profile_assignment_gate(
            _REPO_ROOT, baseline_path=_BASELINE_PATH
        ))
        assert report["module_count"]
        assert report["profile_counts"]["semantic"]
        assert report["profile_counts"]["tooling"]

    def test_baseline_only_shrinks(self) -> None:
        report = _repo_profile_report()
        baseline = cast(dict[str, Any], load_baseline(_BASELINE_PATH))
        current = bankable_residual_keys(report)
        banked = {
            "production_imports_tooling": set(
                str(item) for item in baseline.get("production_imports_tooling", [])
            ),
            "semantic_imports_boundary": set(
                str(item) for item in baseline.get("semantic_imports_boundary", [])
            ),
        }
        for kind in ("production_imports_tooling", "semantic_imports_boundary"):
            stale = sorted(banked[kind] - current[kind])
            assert stale == [], (
                f"Baseline lists paid-down {kind} edges — shrink the baseline:\n  "
                + "\n  ".join(stale)
            )

    def test_core_happy_path_assignment_in_report(self) -> None:
        report = _repo_profile_report()
        by_module = {
            str(row["module"]): row
            for row in report["assignments"]
            if isinstance(row, dict) and "module" in row
        }
        sample = by_module["lawvm.core.tree_ops"]
        assert sample["primary_profile"] == "semantic"
        assert sample["assignment_rule"] in {"package.core", "semantic_cone_elevation"}


def _update_baseline() -> None:
    report = _repo_profile_report()
    if hard_zero_residuals(report):
        raise SystemExit(f"Refusing to bank hard-zero residuals: {hard_zero_residuals(report)}")
    payload = baseline_payload(report)
    _BASELINE_PATH.write_text(
        json.dumps(payload, indent=2, sort_keys=True) + "\n", encoding="utf-8"
    )
    print(
        f"wrote {_BASELINE_PATH} "
        f"(tooling={len(cast(list[object], payload['production_imports_tooling']))}, "
        f"boundary={len(cast(list[object], payload['semantic_imports_boundary']))})"
    )


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--update-baseline", action="store_true")
    args = parser.parse_args()
    if args.update_baseline:
        _update_baseline()
    else:
        raise SystemExit("pass --update-baseline or run via pytest")
