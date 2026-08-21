"""Manual semantic-cache census (PY-320).

Scanner: ``scripts/inventory_manual_semantic_caches.py``.
Baseline: ``tests/data/manual_semantic_caches_baseline.json``.

Day-one gate: shrink-only bank for **module globals** only. Instance/local/
known_type hits are observation-first. Hard-zero: parse failures.

One cold/warm falsifier pins the ``active_selection_cache`` local memo pattern
used by timeline compile (warm hit must equal cold ``select_active_version_ex``).
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path

import pytest

from lawvm.core.ir import IRNode, LegalAddress, ProvisionTimeline, ProvisionVersion
from lawvm.core.semantic_types import IRNodeKind
from lawvm.core.timeline_selection import (
    VersionSelectionResult,
    select_active_version_ex,
)
from scripts.inventory_manual_semantic_caches import (
    ManualCacheCurtainError,
    ManualCacheHit,
    bankable_site_keys,
    baseline_payload,
    evaluate_against_baseline,
    hard_zero_residuals,
    load_baseline,
    module_global_hits,
    scan_source,
    scan_tree,
)

_REPO_ROOT = Path(__file__).resolve().parents[1]
_BASELINE_PATH = _REPO_ROOT / "tests/data/manual_semantic_caches_baseline.json"


class TestManualSemanticCacheCurtain:
    def test_no_hard_zero_residuals(self) -> None:
        _hits, residuals = scan_tree(_REPO_ROOT)
        hard = hard_zero_residuals(residuals)
        assert hard == [], (
            "Hard-zero residuals must be empty. Found:\n"
            + "\n".join(f"  {r.kind} {r.path} {r.detail}" for r in hard)
        )

    def test_gate_clear_against_baseline(self) -> None:
        assert _BASELINE_PATH.exists(), (
            f"Missing {_BASELINE_PATH}; generate with "
            "`uv run python scripts/inventory_manual_semantic_caches.py "
            "--update-baseline`."
        )
        hits, residuals = scan_tree(_REPO_ROOT)
        baseline = load_baseline(_BASELINE_PATH)
        evaluate_against_baseline(hits, residuals, baseline)
        assert len(module_global_hits(hits)) >= 1

    def test_baseline_only_shrinks(self) -> None:
        hits, _residuals = scan_tree(_REPO_ROOT)
        baseline = load_baseline(_BASELINE_PATH)
        current = set(bankable_site_keys(hits))
        banked_raw = baseline.get("banked_sites", [])
        assert isinstance(banked_raw, list)
        banked = {str(item) for item in banked_raw}
        stale = sorted(banked - current)
        assert stale == [], (
            "Baseline lists paid-down module-global caches — shrink it:\n  "
            + "\n  ".join(stale)
        )

    def test_new_unbanked_module_global_fails(self) -> None:
        hits = [
            ManualCacheHit(
                path="src/lawvm/core/example.py",
                module="lawvm.core.example",
                line=1,
                symbol="_FRESH_CACHE",
                scope="module",
                kind="dict_assign",
                key_type_hint="dict[str, int]",
                invalidation_hint="",
            )
        ]
        with pytest.raises(ManualCacheCurtainError, match="New unbanked"):
            evaluate_against_baseline(hits, [], {"banked_sites": []})

    def test_instance_fields_are_observation_not_banked(self) -> None:
        hits, _residuals = scan_tree(_REPO_ROOT)
        instance = [h for h in hits if h.scope == "instance"]
        assert instance, "expected observation hits for instance *_cache fields"
        banked = set(bankable_site_keys(hits))
        for h in instance:
            assert h.site_key not in banked

    def test_banked_module_globals_have_invalidation_owners(self) -> None:
        """Legitimate boundary caches must keep a named clear/evict owner."""
        hits, _residuals = scan_tree(_REPO_ROOT)
        for h in module_global_hits(hits):
            assert h.invalidation_hint, (
                f"banked module global {h.site_key} has no detected invalidation "
                "owner — do not mint ambient caches without clear_* lifecycle"
            )

    def test_synthetic_module_global_dict_is_detected(self) -> None:
        src = "_AMBIENT_CACHE: dict[str, int] = {}\n"
        hits, residual = scan_source(
            rel_path="synthetic.py", module="synthetic", text=src
        )
        assert residual is None
        assert any(h.scope == "module" and h.symbol == "_AMBIENT_CACHE" for h in hits)

    def test_active_selection_cache_cold_warm_parity(self) -> None:
        """Local memo pattern from timeline compile: warm == cold (PY-320).

        Mirrors ``active_selection_cache`` in ``timeline.compile`` without
        touching the FI apply waist. Caching is safe only if a second lookup
        returns the same ``VersionSelectionResult`` as a fresh select.
        """
        address = LegalAddress(path=(("section", "1"),))
        timeline = ProvisionTimeline(
            address=address,
            versions=(
                ProvisionVersion(
                    effective="2024-01-01",
                    enacted="2023-12-01",
                    content=IRNode(
                        kind=IRNodeKind.SECTION, label="1", text="Selected text."
                    ),
                ),
            ),
        )
        active_selection_cache: dict[
            LegalAddress, dict[str, VersionSelectionResult]
        ] = {}

        def _select_active_cached(
            tl: ProvisionTimeline, effective: str
        ) -> VersionSelectionResult:
            address_cache = active_selection_cache.get(tl.address)
            cached = (
                address_cache.get(effective) if address_cache is not None else None
            )
            if cached is not None:
                return cached
            selected = select_active_version_ex(
                tl,
                effective,
                query_type="governing",
                territory=None,
            )
            if address_cache is None:
                active_selection_cache[tl.address] = {effective: selected}
            else:
                address_cache[effective] = selected
            return selected

        active_selection_cache.clear()
        cold = _select_active_cached(timeline, "2024-06-01")
        warm = _select_active_cached(timeline, "2024-06-01")
        direct = select_active_version_ex(
            timeline,
            "2024-06-01",
            query_type="governing",
            territory=None,
        )
        assert cold == warm == direct
        assert cold.version is not None
        assert address in active_selection_cache


def _update_baseline() -> None:
    hits, _residuals = scan_tree(_REPO_ROOT)
    module_hits = module_global_hits(hits)
    notes = {
        h.site_key: (
            f"owner={h.module}; kind={h.kind}; key={h.key_type_hint or '?'}; "
            f"invalidation={h.invalidation_hint or 'none-detected'}"
        )
        for h in module_hits
    }
    payload = baseline_payload(hits, site_notes=notes)
    _BASELINE_PATH.write_text(
        json.dumps(payload, indent=2, sort_keys=True) + "\n", encoding="utf-8"
    )
    print(f"Wrote {len(module_hits)} module globals to {_BASELINE_PATH}")


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--update-baseline", action="store_true")
    args = parser.parse_args()
    if args.update_baseline:
        _update_baseline()
    else:
        raise SystemExit("pass --update-baseline")
