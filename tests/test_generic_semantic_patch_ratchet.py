"""Capability gate for generic same-type semantic field patching (Pro §6.2).

Scanner: ``scripts/inventory_generic_semantic_patch.py``.
Baseline: ``tests/data/generic_semantic_patch_baseline.json``.

Shrink-only / no-growth on banked capability sites. New ``with_fields(**)``
defs are hard-zero growth. Does **not** mass-delete existing methods.
Does **not** claim a complete type-resolved call-site gate (§6.3 residual).
"""

from pathlib import Path
from typing import cast

import pytest

from scripts.inventory_generic_semantic_patch import (
    GenericPatchHit,
    GenericSemanticPatchCurtainError,
    bankable_site_keys,
    baseline_payload,
    evaluate_against_baseline,
    hard_zero_residuals,
    load_baseline,
    scan_source,
    scan_tree,
    with_fields_site_keys,
)

_REPO_ROOT = Path(__file__).resolve().parents[1]
_BASELINE_PATH = _REPO_ROOT / "tests/data/generic_semantic_patch_baseline.json"


class TestGenericSemanticPatchCurtain:
    def test_no_hard_zero_residuals(self) -> None:
        _hits, residuals = scan_tree(repo_root=_REPO_ROOT)
        hard = hard_zero_residuals(residuals)
        assert hard == [], (
            "Hard-zero residuals must be empty. Found:\n"
            + "\n".join(f"  {r.kind} {r.path} {r.detail}" for r in hard)
        )

    def test_gate_clear_against_baseline(self) -> None:
        assert _BASELINE_PATH.exists(), (
            f"Missing {_BASELINE_PATH}; generate with "
            "`uv run python scripts/inventory_generic_semantic_patch.py "
            "--update-baseline`."
        )
        hits, residuals = scan_tree(repo_root=_REPO_ROOT)
        baseline = load_baseline(_BASELINE_PATH)
        evaluate_against_baseline(hits, residuals, baseline)
        # Tip may be fully paid down (0 defs). Non-empty banks must match the scan;
        # empty banks + empty scan is the SUCCESSOR-1..3 success state.
        banked_wf = {
            str(k)
            for k in cast(list[object], baseline.get("banked_sites", []))
            if isinstance(k, str) and ":with_fields_variadic_def:" in k
        }
        assert set(with_fields_site_keys(hits)) == banked_wf

    def test_baseline_only_shrinks(self) -> None:
        hits, _residuals = scan_tree(repo_root=_REPO_ROOT)
        baseline = load_baseline(_BASELINE_PATH)
        current = set(bankable_site_keys(hits))
        banked_raw = baseline.get("banked_sites", [])
        assert isinstance(banked_raw, list)
        banked = {str(item) for item in banked_raw}
        stale = sorted(banked - current)
        assert stale == [], (
            "Baseline lists paid-down generic-patch sites — shrink it:\n  "
            + "\n  ".join(stale)
        )

    def test_synthetic_with_fields_variadic_is_detected(self) -> None:
        """Guard-liveness: a fresh generic with_fields(**) is a capability hit."""
        hits, residual = scan_source(
            rel_path="src/lawvm/core/synthetic_patch.py",
            text=(
                "from dataclasses import dataclass, replace\n"
                "from typing import Self\n"
                "\n"
                "@dataclass(frozen=True)\n"
                "class Carrier:\n"
                "    x: int\n"
                "\n"
                "    def with_fields(self, **changes: object) -> Self:\n"
                "        return replace(self, **changes)  # type: ignore[arg-type]\n"
            ),
        )
        assert residual is None
        kinds = {h.kind for h in hits}
        assert "with_fields_variadic_def" in kinds
        assert "replace_starstar_call" in kinds
        assert "type_ignore_on_replace" in kinds

    def test_new_unbanked_with_fields_fails_gate(self) -> None:
        """Guard-liveness: unbanked with_fields(**) fails the curtain."""
        hits = [
            GenericPatchHit(
                path="src/lawvm/core/fresh.py",
                line=10,
                kind="with_fields_variadic_def",
                class_name="FreshCarrier",
                method_name="with_fields",
                label="FreshCarrier.with_fields(**)",
            )
        ]
        with pytest.raises(
            GenericSemanticPatchCurtainError, match="with_fields|unbanked"
        ):
            evaluate_against_baseline(hits, [], {"banked_sites": []})

    def test_explicit_keyword_replace_is_out_of_scope(self) -> None:
        """Limits: explicit-field replace is not this capability gate."""
        hits, residual = scan_source(
            rel_path="src/lawvm/core/synthetic_explicit.py",
            text=(
                "from dataclasses import dataclass, replace\n"
                "\n"
                "@dataclass(frozen=True)\n"
                "class Leaf:\n"
                "    n: int\n"
                "\n"
                "def bump(leaf: Leaf) -> Leaf:\n"
                "    return replace(leaf, n=leaf.n + 1)\n"
            ),
        )
        assert residual is None
        assert hits == []

    def test_with_status_variadic_detected(self) -> None:
        hits, residual = scan_source(
            rel_path="src/lawvm/core/synthetic_status.py",
            text=(
                "from dataclasses import dataclass, replace\n"
                "\n"
                "@dataclass(frozen=True)\n"
                "class Row:\n"
                "    status: str\n"
                "\n"
                "    def with_status(self, **axes: str) -> \"Row\":\n"
                "        return replace(self, **axes)\n"
            ),
        )
        assert residual is None
        assert any(h.kind == "with_status_variadic_def" for h in hits)

    def test_baseline_payload_counts_with_fields(self) -> None:
        hits = [
            GenericPatchHit(
                path="src/lawvm/core/a.py",
                line=1,
                kind="with_fields_variadic_def",
                class_name="A",
                method_name="with_fields",
                label="A.with_fields(**)",
            )
        ]
        payload = baseline_payload(hits)
        assert payload["with_fields_def_count"] == 1
        banked = payload["banked_sites"]
        assert isinstance(banked, list)
        assert len(banked) == 1
