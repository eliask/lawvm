"""Semantic-profile icontract curtain ratchet (PY-313 / §4.5a).

Enforcement: ``notes/LAWVM_PYTHON_ENFORCEMENT_SPEC.md`` §4.5a,
``notes/LAWVM_PYTHON_LANGUAGE_AND_EXECUTION_STANDARD.md`` §2.4.
Scanner: ``scripts/inventory_icontract_usage.py``.
Baseline: ``tests/data/icontract_curtain_baseline.json`` (shrink-only banked
sites; hard-zero for parse failures and unknown kinds; target empty baseline).
"""

import functools
import argparse
import json
from pathlib import Path
from typing import Any, cast

from scripts.inventory_icontract_usage import (
    KNOWN_KINDS,
    SCAN_ROOT,
    assert_icontract_gate,
    bankable_site_keys,
    baseline_payload,
    build_icontract_report,
    evaluate_against_baseline,
    hard_zero_residuals,
    load_baseline,
    scan_source,
)
import pytest

# One worker owns this module so its cached live-tree scan runs once.
pytestmark = pytest.mark.xdist_group("test_icontract_curtain_ratchet")

_REPO_ROOT = Path(__file__).resolve().parents[1]


@functools.cache
def _cached_build_icontract_report(repo_root: Path):
    """Run the full-tree scan once per test module."""
    return build_icontract_report(repo_root)

_BASELINE_PATH = _REPO_ROOT / "tests/data/icontract_curtain_baseline.json"
_SAMPLE = "src/lawvm/core/phase_result.py"


class TestIcontractCurtainScanIntegrity:
    def test_scan_root_exists(self) -> None:
        assert (_REPO_ROOT / SCAN_ROOT).is_dir(), f"missing scan root {SCAN_ROOT}"

    def test_known_kinds_cover_day_one_scope(self) -> None:
        assert {"import", "import_from", "decorator"} <= KNOWN_KINDS


class TestIcontractCurtainRatchet:
    def test_no_hard_zero_residuals(self) -> None:
        report = _cached_build_icontract_report(_REPO_ROOT)
        hard = hard_zero_residuals(report)
        assert hard == [], (
            "Hard-zero icontract residuals (parse_failure/unknown_kind) must be "
            "empty. Found:\n" + "\n".join(f"  {row}" for row in hard[:20])
        )

    def test_gate_clear_against_baseline(self) -> None:
        assert _BASELINE_PATH.exists(), (
            f"Missing {_BASELINE_PATH}; generate with "
            "`uv run python scripts/inventory_icontract_usage.py --update-baseline`."
        )
        report = cast(dict[str, Any], assert_icontract_gate(_REPO_ROOT, baseline_path=_BASELINE_PATH))
        assert cast(int, report["semantic_module_count"]) > 0
        assert report["hit_count"] == 0

    def test_baseline_only_shrinks(self) -> None:
        report = _cached_build_icontract_report(_REPO_ROOT)
        baseline = cast(dict[str, Any], load_baseline(_BASELINE_PATH))
        current = bankable_site_keys(report)
        banked = {str(item) for item in baseline.get("banked_sites", [])}
        stale = sorted(banked - current)
        assert stale == [], (
            "Baseline lists paid-down icontract sites — shrink the baseline:\n  "
            + "\n  ".join(stale)
        )

    def test_new_unbanked_site_fails_evaluation(self) -> None:
        report = {
            "hits": [
                {
                    "path": _SAMPLE,
                    "module": "lawvm.core.phase_result",
                    "line": 1,
                    "kind": "import",
                    "label": "icontract",
                    "snippet": "import icontract",
                }
            ],
            "residuals": [],
        }
        baseline = {"banked_sites": []}
        violations = evaluate_against_baseline(cast(dict[str, object], report), cast(dict[str, object], baseline))
        assert any(item.startswith("NEW icontract site:") for item in violations)


class TestIcontractCurtainGuardLiveness:
    def test_import_icontract_is_flagged(self) -> None:
        hits, residual = scan_source(
            rel_path=_SAMPLE,
            module="lawvm.core.phase_result",
            text="import icontract\n",
        )
        assert residual is None
        assert len(hits) == 1
        assert hits[0].kind == "import"
        assert hits[0].label == "icontract"

    def test_icontract_decorator_is_flagged(self) -> None:
        hits, residual = scan_source(
            rel_path=_SAMPLE,
            module="lawvm.core.phase_result",
            text=(
                "import icontract\n"
                "@icontract.ensure(lambda result: True)\n"
                "def foo():\n"
                "    return 1\n"
            ),
        )
        assert residual is None
        assert any(hit.kind == "decorator" for hit in hits)


class TestIcontractCurtainShardOwnership:
    def test_inventory_script_in_core_discipline_shard(self) -> None:
        from scripts.test_shard import SHARD_PATTERNS, TOOLING_SHARD_PATHS

        assert "scripts/inventory_icontract_usage.py" in TOOLING_SHARD_PATHS
        assert "core_discipline_gates" in TOOLING_SHARD_PATHS[
            "scripts/inventory_icontract_usage.py"
        ]
        assert "test_icontract_curtain_ratchet.py" in SHARD_PATTERNS[
            "core_discipline_gates"
        ]


def _update_baseline() -> None:
    report = _cached_build_icontract_report(_REPO_ROOT)
    if hard_zero_residuals(report):
        raise SystemExit(
            f"Refusing to bank hard-zero residuals: {hard_zero_residuals(report)}"
        )
    payload = baseline_payload(report)
    _BASELINE_PATH.write_text(
        json.dumps(payload, indent=2, sort_keys=True) + "\n",
        encoding="utf-8",
    )
    print(
        f"wrote {_BASELINE_PATH} (banked={len(cast(list[object], payload['banked_sites']))}, "
        f"kinds={report['kind_counts']})"
    )


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--update-baseline", action="store_true")
    args = parser.parse_args()
    if args.update_baseline:
        _update_baseline()
    else:
        raise SystemExit("pass --update-baseline or run via pytest")
