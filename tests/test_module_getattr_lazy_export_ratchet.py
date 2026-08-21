"""Module ``__getattr__`` / lazy-export curtain (atlas I-04 / TASK-303).

Scanner: ``scripts/inventory_module_getattr_lazy_exports.py``.
Baseline: ``tests/data/module_getattr_lazy_export_baseline.json``.

Semantic cone (core+substrate): bank package module ``__getattr__`` re-export
shims shrink-only; class ``__getattr__`` / ``__getattribute__`` /
``__delattr__`` hard-zero. Core reflection ratchet already owns core hard-zero.
Tooling class shims are banked under ``tooling_shim_sites``.
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path

import pytest

from scripts.inventory_module_getattr_lazy_exports import (
    GetAttrHit,
    ModuleGetAttrCurtainError,
    bankable_semantic_site_keys,
    baseline_payload,
    evaluate_against_baseline,
    hard_zero_residuals,
    hard_zero_semantic_hits,
    load_baseline,
    scan_source,
    scan_tree,
    tooling_shim_site_keys,
)
from tests.test_core_reflection_ratchet import scan_core_reflection

_REPO_ROOT = Path(__file__).resolve().parents[1]
_BASELINE_PATH = _REPO_ROOT / "tests/data/module_getattr_lazy_export_baseline.json"


class TestModuleGetAttrCurtain:
    def test_no_hard_zero_residuals(self) -> None:
        _hits, residuals = scan_tree(repo_root=_REPO_ROOT)
        hard = hard_zero_residuals(residuals)
        assert hard == [], (
            "Hard-zero residuals must be empty. Found:\n"
            + "\n".join(f"  {r.kind} {r.path} {r.detail}" for r in hard)
        )

    def test_no_semantic_class_getattr_hard_zero(self) -> None:
        hits, _residuals = scan_tree(repo_root=_REPO_ROOT)
        hard = hard_zero_semantic_hits(hits)
        assert hard == [], (
            "Semantic class __getattr__/__getattribute__/__delattr__ must be empty:\n"
            + "\n".join(f"  {h.site_key}" for h in hard)
        )

    def test_core_reflection_confirms_zero_getattr_defs(self) -> None:
        """I-04 confirm: core reflection already hard-zeros module/class hooks."""
        hits = scan_core_reflection(_REPO_ROOT)
        getattr_defs = [
            h
            for h in hits
            if h["kind"]
            in {
                "__getattr___def",
                "__getattribute___def",
                "__delattr___def",
            }
        ]
        assert getattr_defs == [], (
            "Core reflection must stay at zero __getattr__ defs:\n"
            + "\n".join(f"  {h['file']}:{h['line']} {h['kind']}" for h in getattr_defs)
        )

    def test_gate_clear_against_baseline(self) -> None:
        assert _BASELINE_PATH.exists(), (
            f"Missing {_BASELINE_PATH}; generate with "
            "`uv run python scripts/inventory_module_getattr_lazy_exports.py "
            "--update-baseline`."
        )
        hits, residuals = scan_tree(repo_root=_REPO_ROOT)
        baseline = load_baseline(_BASELINE_PATH)
        evaluate_against_baseline(hits, residuals, baseline)
        assert len(bankable_semantic_site_keys(hits)) == 1
        assert len(tooling_shim_site_keys(hits)) >= 1

    def test_baseline_only_shrinks(self) -> None:
        hits, _residuals = scan_tree(repo_root=_REPO_ROOT)
        baseline = load_baseline(_BASELINE_PATH)
        current = set(bankable_semantic_site_keys(hits))
        banked_raw = baseline.get("banked_sites", [])
        assert isinstance(banked_raw, list)
        banked = {str(item) for item in banked_raw}
        stale = sorted(banked - current)
        assert stale == [], (
            "Baseline lists paid-down module __getattr__ sites — shrink it:\n  "
            + "\n  ".join(stale)
        )
        tooling_current = set(tooling_shim_site_keys(hits))
        tooling_raw = baseline.get("tooling_shim_sites", [])
        assert isinstance(tooling_raw, list)
        tooling_banked = {str(item) for item in tooling_raw}
        stale_tooling = sorted(tooling_banked - tooling_current)
        assert stale_tooling == [], (
            "Baseline lists paid-down tooling shims — shrink it:\n  "
            + "\n  ".join(stale_tooling)
        )

    def test_new_unbanked_module_getattr_fails(self) -> None:
        hits = [
            GetAttrHit(
                path="src/lawvm/core/example.py",
                line=1,
                kind="module___getattr___def",
                owner="<module>",
                profile="semantic",
            )
        ]
        with pytest.raises(ModuleGetAttrCurtainError, match="New unbanked"):
            evaluate_against_baseline(
                hits, [], {"banked_sites": [], "tooling_shim_sites": []}
            )

    def test_semantic_class_getattr_is_hard_zero(self) -> None:
        hits, residual = scan_source(
            rel_path="src/lawvm/core/synthetic.py",
            text=(
                "class Carrier:\n"
                "    def __getattr__(self, name):\n"
                "        raise AttributeError(name)\n"
            ),
            profile="semantic",
        )
        assert residual is None
        assert hard_zero_semantic_hits(hits)
        with pytest.raises(ModuleGetAttrCurtainError, match="Hard-zero"):
            evaluate_against_baseline(
                hits, [], {"banked_sites": [], "tooling_shim_sites": []}
            )


def _update_baseline() -> None:
    hits, residuals = scan_tree(repo_root=_REPO_ROOT)
    if hard_zero_semantic_hits(hits) or hard_zero_residuals(residuals):
        raise SystemExit("Refusing to bank with hard-zero semantic hits present")
    payload = baseline_payload(hits)
    _BASELINE_PATH.write_text(json.dumps(payload, indent=2) + "\n", encoding="utf-8")
    banked = payload["banked_sites"]
    tooling = payload["tooling_shim_sites"]
    assert isinstance(banked, list) and isinstance(tooling, list)
    print(
        f"Wrote banked={len(banked)} tooling_shims={len(tooling)} to {_BASELINE_PATH}"
    )


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--update-baseline", action="store_true")
    args = parser.parse_args()
    if args.update_baseline:
        _update_baseline()
    else:
        raise SystemExit("pass --update-baseline")
