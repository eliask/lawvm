"""Decorator-cache curtain (PY-320 / Packet1 #7).

Scanner: ``scripts/inventory_semantic_decorator_caches.py``.
Baseline: ``tests/data/semantic_decorator_caches_baseline.json``.

Hard-zero: parse failures, unknown kinds, ``cached_property``, and intish-keyed
``lru_cache``/``cache`` without ``typed=True``. Banked shrink-only: reviewed
pure finite-domain ``@lru_cache`` sites in core+substrate.
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path

import pytest

from scripts.inventory_semantic_decorator_caches import (
    DecoratorCacheCurtainError,
    DecoratorCacheHit,
    bankable_site_keys,
    baseline_payload,
    evaluate_against_baseline,
    hard_zero_hits,
    hard_zero_residuals,
    load_baseline,
    scan_source,
    scan_tree,
    untyped_intish_hits,
)

_REPO_ROOT = Path(__file__).resolve().parents[1]
_BASELINE_PATH = _REPO_ROOT / "tests/data/semantic_decorator_caches_baseline.json"


class TestDecoratorCacheCurtain:
    def test_no_hard_zero_residuals(self) -> None:
        _hits, residuals = scan_tree(_REPO_ROOT)
        hard = hard_zero_residuals(residuals)
        assert hard == [], (
            "Hard-zero residuals must be empty. Found:\n"
            + "\n".join(f"  {r.kind} {r.path} {r.detail}" for r in hard)
        )

    def test_no_cached_property(self) -> None:
        hits, _residuals = scan_tree(_REPO_ROOT)
        hard = hard_zero_hits(hits)
        assert hard == [], (
            "cached_property is hard-zero in semantic profile:\n"
            + "\n".join(f"  {h.site_key}" for h in hard)
        )

    def test_intish_keys_require_typed_true(self) -> None:
        hits, _residuals = scan_tree(_REPO_ROOT)
        bad = untyped_intish_hits(hits)
        assert bad == [], (
            "Decorator caches with int/float/bool params require typed=True:\n"
            + "\n".join(f"  {h.site_key}" for h in bad)
        )

    def test_gate_clear_against_baseline(self) -> None:
        assert _BASELINE_PATH.exists(), (
            f"Missing {_BASELINE_PATH}; generate with "
            "`uv run python scripts/inventory_semantic_decorator_caches.py "
            "--update-baseline`."
        )
        hits, residuals = scan_tree(_REPO_ROOT)
        baseline = load_baseline(_BASELINE_PATH)
        evaluate_against_baseline(hits, residuals, baseline)
        assert len(hits) >= 1

    def test_baseline_only_shrinks(self) -> None:
        hits, _residuals = scan_tree(_REPO_ROOT)
        baseline = load_baseline(_BASELINE_PATH)
        current = set(bankable_site_keys(hits))
        banked_raw = baseline.get("banked_sites", [])
        assert isinstance(banked_raw, list)
        banked = {str(item) for item in banked_raw}
        stale = sorted(banked - current)
        assert stale == [], (
            "Baseline lists paid-down decorator-cache sites — shrink it:\n  "
            + "\n  ".join(stale)
        )

    def test_new_unbanked_site_fails(self) -> None:
        hits = [
            DecoratorCacheHit(
                path="src/lawvm/core/example.py",
                module="lawvm.core.example",
                line=1,
                kind="lru_cache",
                label="_fresh",
                maxsize=128,
                typed=None,
                params=("x",),
                intish_params=(),
            )
        ]
        with pytest.raises(DecoratorCacheCurtainError, match="New unbanked"):
            evaluate_against_baseline(hits, [], {"banked_sites": []})

    def test_synthetic_intish_without_typed_fails(self) -> None:
        src = (
            "from functools import lru_cache\n"
            "@lru_cache(maxsize=8)\n"
            "def _f(x: int) -> int:\n"
            "    return x\n"
        )
        hits, residual = scan_source(
            rel_path="synthetic.py", module="synthetic", text=src
        )
        assert residual is None
        assert untyped_intish_hits(hits)
        with pytest.raises(DecoratorCacheCurtainError, match="typed=True"):
            evaluate_against_baseline(hits, [], {"banked_sites": [hits[0].site_key]})

    def test_norm_cold_warm_parity(self) -> None:
        """Pure finite-domain cache: cold and warm paths agree (PY-320)."""
        from lawvm.core.tree_ops import _norm

        _norm.cache_clear()
        cold = _norm("§ 12 a")
        warm = _norm("§ 12 a")
        assert cold == warm == _norm.__wrapped__("§ 12 a")

    def test_get_ic_pattern_typed_separates_bool_from_int(self) -> None:
        """typed=True prevents True/1 key collision on flags (Packet1 #6)."""
        from lawvm.core.regex_safety import _get_ic_pattern

        _get_ic_pattern.cache_clear()
        _get_ic_pattern("ab", True)  # type: ignore[arg-type]
        _get_ic_pattern("ab", 1)
        info = _get_ic_pattern.cache_info()
        assert info.misses >= 2
        assert info.currsize >= 2



def _update_baseline() -> None:
    hits, _residuals = scan_tree(_REPO_ROOT)
    notes = {
        h.site_key: (
            f"pure finite-domain {h.kind}; maxsize={h.maxsize}; typed={h.typed}; "
            f"params={list(h.params)}"
        )
        for h in hits
    }
    payload = baseline_payload(hits, site_notes=notes)
    _BASELINE_PATH.write_text(
        json.dumps(payload, indent=2, sort_keys=True) + "\n", encoding="utf-8"
    )
    print(f"Wrote {len(hits)} sites to {_BASELINE_PATH}")


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--update-baseline", action="store_true")
    args = parser.parse_args()
    if args.update_baseline:
        _update_baseline()
    else:
        raise SystemExit("pass --update-baseline")
