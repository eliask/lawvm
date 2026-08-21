"""Semantic-profile ``__new__`` curtain (atlas C-02 / TASK-302 DETECTOR_REFINED).

Scanner: ``scripts/inventory_semantic_custom_new.py``.
Baseline: ``tests/data/semantic_custom_new_baseline.json``.

Hard-zero frozen-dataclass / plain-class / module-level ``__new__`` in
core+substrate (cannot qualify REPLACE_SAFE). Shrink-only bank metaclass
``__new__``. Companion tooth in ``tests/test_frozen_carrier_replace_successor.py``
asserts ``has_custom_new == 0`` on the frozen-carrier census.
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path

import pytest

from scripts.inventory_semantic_custom_new import (
    CustomNewHit,
    SemanticCustomNewCurtainError,
    bankable_site_keys,
    baseline_payload,
    evaluate_against_baseline,
    hard_zero_hits,
    hard_zero_residuals,
    load_baseline,
    scan_source,
    scan_tree,
)

_REPO_ROOT = Path(__file__).resolve().parents[1]
_BASELINE_PATH = _REPO_ROOT / "tests/data/semantic_custom_new_baseline.json"


class TestSemanticCustomNewCurtain:
    def test_no_hard_zero_residuals(self) -> None:
        _hits, residuals = scan_tree(repo_root=_REPO_ROOT)
        hard = hard_zero_residuals(residuals)
        assert hard == [], (
            "Hard-zero residuals must be empty. Found:\n"
            + "\n".join(f"  {r.kind} {r.path} {r.detail}" for r in hard)
        )

    def test_no_hard_zero_hits(self) -> None:
        hits, _residuals = scan_tree(repo_root=_REPO_ROOT)
        hard = hard_zero_hits(hits)
        assert hard == [], (
            "Hard-zero semantic __new__ (frozen/plain/module) must be empty:\n"
            + "\n".join(f"  {h.site_key}" for h in hard)
        )

    def test_gate_clear_against_baseline(self) -> None:
        assert _BASELINE_PATH.exists(), (
            f"Missing {_BASELINE_PATH}; generate with "
            "`uv run python scripts/inventory_semantic_custom_new.py "
            "--update-baseline`."
        )
        hits, residuals = scan_tree(repo_root=_REPO_ROOT)
        baseline = load_baseline(_BASELINE_PATH)
        evaluate_against_baseline(hits, residuals, baseline)
        assert len(bankable_site_keys(hits)) >= 1

    def test_baseline_only_shrinks(self) -> None:
        hits, _residuals = scan_tree(repo_root=_REPO_ROOT)
        baseline = load_baseline(_BASELINE_PATH)
        current = set(bankable_site_keys(hits))
        banked_raw = baseline.get("banked_sites", [])
        assert isinstance(banked_raw, list)
        banked = {str(item) for item in banked_raw}
        stale = sorted(banked - current)
        assert stale == [], (
            "Baseline lists paid-down metaclass __new__ sites — shrink it:\n  "
            + "\n  ".join(stale)
        )

    def test_frozen_dataclass_new_is_hard_zero(self) -> None:
        hits, residual = scan_source(
            rel_path="src/lawvm/core/synthetic.py",
            text=(
                "from dataclasses import dataclass\n"
                "@dataclass(frozen=True)\n"
                "class Carrier:\n"
                "    x: int\n"
                "    def __new__(cls, x: int):\n"
                "        return object.__new__(cls)\n"
            ),
        )
        assert residual is None
        assert hard_zero_hits(hits)
        with pytest.raises(SemanticCustomNewCurtainError, match="Hard-zero"):
            evaluate_against_baseline(hits, [], {"banked_sites": []})

    def test_new_unbanked_metaclass_fails(self) -> None:
        hits = [
            CustomNewHit(
                path="src/lawvm/core/example.py",
                line=1,
                kind="metaclass",
                class_name="FreshMeta",
                label="FreshMeta.__new__",
            )
        ]
        with pytest.raises(SemanticCustomNewCurtainError, match="New unbanked"):
            evaluate_against_baseline(hits, [], {"banked_sites": []})


def _update_baseline() -> None:
    hits, residuals = scan_tree(repo_root=_REPO_ROOT)
    if hard_zero_hits(hits) or hard_zero_residuals(residuals):
        raise SystemExit(
            f"Refusing to bank hard-zero: hits={hard_zero_hits(hits)!r} "
            f"residuals={hard_zero_residuals(residuals)!r}"
        )
    notes = {
        "src/lawvm/core/source_instruction_scope.py:1351:metaclass:_FinalMeta": (
            "Metaclass finality helper (subclass forbid). Not a frozen "
            "carrier; does not mint REPLACE_SAFE. I-05 adjacent."
        ),
    }
    payload = baseline_payload(hits, site_notes=notes)
    _BASELINE_PATH.write_text(json.dumps(payload, indent=2) + "\n", encoding="utf-8")
    banked = payload["banked_sites"]
    assert isinstance(banked, list)
    print(f"Wrote {len(banked)} sites to {_BASELINE_PATH}")


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--update-baseline", action="store_true")
    args = parser.parse_args()
    if args.update_baseline:
        _update_baseline()
    else:
        raise SystemExit("pass --update-baseline")
