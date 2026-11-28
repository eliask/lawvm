"""Runtime annotation-evaluation curtain (Packet1 #5 / PY-001 / PY-901).

Scanner: ``scripts/inventory_runtime_annotation_consumers.py``.
Baseline: ``tests/data/runtime_annotation_curtain_baseline.json``.

Hard-zero ``get_type_hints`` / ``get_annotations`` / ``annotationlib`` /
``ForwardRef`` in ``src/lawvm/core`` + ``src/lawvm/substrate``. Tests and
tooling remain exempt.
"""

import functools
import argparse
import json
from pathlib import Path

import pytest

from scripts.inventory_runtime_annotation_consumers import (
    RuntimeAnnotationCurtainError,
    baseline_payload,
    evaluate_against_baseline,
    hard_zero_hits,
    hard_zero_residuals,
    load_baseline,
    scan_source,
    scan_tree,
)

# One worker owns this module so its cached live-tree scan runs once.
pytestmark = pytest.mark.xdist_group("test_runtime_annotation_curtain_ratchet")

_REPO_ROOT = Path(__file__).resolve().parents[1]


@functools.cache
def _cached_scan_tree(repo_root: Path):
    """Run the full-tree scan once per test module."""
    return scan_tree(repo_root)

_BASELINE_PATH = _REPO_ROOT / "tests/data/runtime_annotation_curtain_baseline.json"


class TestRuntimeAnnotationCurtain:
    def test_no_hard_zero_residuals(self) -> None:
        _hits, residuals = _cached_scan_tree(_REPO_ROOT)
        hard = hard_zero_residuals(residuals)
        assert hard == [], (
            "Hard-zero residuals must be empty. Found:\n"
            + "\n".join(f"  {r.kind} {r.path} {r.detail}" for r in hard)
        )

    def test_semantic_cone_hard_zero(self) -> None:
        hits, residuals = _cached_scan_tree(_REPO_ROOT)
        evaluate_against_baseline(hits, residuals, {"banked_sites": []})
        assert hard_zero_hits(hits) == []

    def test_gate_clear_against_baseline(self) -> None:
        assert _BASELINE_PATH.exists(), (
            f"Missing {_BASELINE_PATH}; generate with "
            "`uv run python scripts/inventory_runtime_annotation_consumers.py "
            "--update-baseline`."
        )
        hits, residuals = _cached_scan_tree(_REPO_ROOT)
        baseline = load_baseline(_BASELINE_PATH)
        evaluate_against_baseline(hits, residuals, baseline)
        banked = baseline.get("banked_sites", [])
        assert banked == [], "runtime annotation curtain target is empty bank"

    def test_new_get_type_hints_fails(self) -> None:
        hits, residual = scan_source(
            rel_path="src/lawvm/core/synthetic.py",
            text=(
                "import typing\n"
                "def _probe(fn):\n"
                "    return typing.get_type_hints(fn)\n"
            ),
        )
        assert residual is None
        assert hard_zero_hits(hits)
        with pytest.raises(RuntimeAnnotationCurtainError, match="get_type_hints"):
            evaluate_against_baseline(hits, [], {"banked_sites": []})


class TestRuntimeAnnotationGuardLiveness:
    def test_from_typing_get_type_hints_import_flagged(self) -> None:
        hits, residual = scan_source(
            rel_path="src/lawvm/core/x.py",
            text="from typing import get_type_hints\n",
        )
        assert residual is None
        assert any(h.kind == "import_from_get_type_hints" for h in hits)

    def test_inspect_get_annotations_flagged(self) -> None:
        hits, residual = scan_source(
            rel_path="src/lawvm/core/x.py",
            text=(
                "import inspect\n"
                "def f():\n"
                "    return inspect.get_annotations(f)\n"
            ),
        )
        assert residual is None
        assert any(h.kind == "call_get_annotations" for h in hits)

    def test_annotationlib_import_flagged(self) -> None:
        hits, residual = scan_source(
            rel_path="src/lawvm/core/x.py",
            text="import annotationlib\n",
        )
        assert residual is None
        assert any(h.kind == "import_annotationlib" for h in hits)

    def test_get_args_not_flagged(self) -> None:
        """``typing.get_args`` unpacks bound aliases — not annotation evaluation."""
        hits, residual = scan_source(
            rel_path="src/lawvm/core/x.py",
            text=(
                "from typing import Literal, get_args\n"
                "VALUES = get_args(Literal['a', 'b'])\n"
            ),
        )
        assert residual is None
        assert hits == []


class TestRuntimeAnnotationShardOwnership:
    def test_inventory_script_in_core_discipline_shard(self) -> None:
        from scripts.test_shard import SHARD_PATTERNS, TOOLING_SHARD_PATHS

        assert (
            "scripts/inventory_runtime_annotation_consumers.py" in TOOLING_SHARD_PATHS
        )
        assert "core_discipline_gates" in TOOLING_SHARD_PATHS[
            "scripts/inventory_runtime_annotation_consumers.py"
        ]
        assert "test_runtime_annotation_curtain_ratchet.py" in SHARD_PATTERNS[
            "core_discipline_gates"
        ]


def _update_baseline() -> None:
    hits, residuals = _cached_scan_tree(_REPO_ROOT)
    if hard_zero_hits(hits) or hard_zero_residuals(residuals):
        raise SystemExit(
            "Refusing to write baseline while hard-zero hits/residuals exist"
        )
    payload = baseline_payload(hits)
    _BASELINE_PATH.write_text(
        json.dumps(payload, indent=2, sort_keys=True) + "\n", encoding="utf-8"
    )
    print(f"Wrote empty bank to {_BASELINE_PATH}")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--update-baseline", action="store_true")
    args = parser.parse_args()
    if args.update_baseline:
        _update_baseline()
    else:
        raise SystemExit("pass --update-baseline or run via pytest")
