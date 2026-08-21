"""Carrier pickle/copy lifecycle-hook curtain (atlas C-10 / TASK-321 DETECTOR).

Scanner: ``scripts/inventory_carrier_lifecycle_hooks.py``.
Baseline: ``tests/data/carrier_lifecycle_hooks_baseline.json``.

Hard-zero unauthorized ``__copy__`` / ``__deepcopy__`` / ``__getstate__`` /
``__setstate__`` / ``__reduce__`` / ``__reduce_ex__`` / ``__getnewargs__*`` /
``copyreg`` hooks on the semantic cone (core+substrate). Tip allowlist is
exactly FrozenDict/FrozenList hooks (shrink-only). Does not authorize pickle
as a LawVM codec (PY-002).
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path

import pytest

from scripts.inventory_carrier_lifecycle_hooks import (
    CarrierLifecycleHookCurtainError,
    LifecycleHookHit,
    baseline_payload,
    evaluate_against_baseline,
    hard_zero_residuals,
    load_baseline,
    scan_source,
    scan_tree,
    unauthorized_hits,
)

_REPO_ROOT = Path(__file__).resolve().parents[1]
_BASELINE_PATH = _REPO_ROOT / "tests/data/carrier_lifecycle_hooks_baseline.json"


class TestCarrierLifecycleHookCurtain:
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
            "`uv run python scripts/inventory_carrier_lifecycle_hooks.py "
            "--update-baseline`."
        )
        hits, residuals = scan_tree(repo_root=_REPO_ROOT)
        baseline = load_baseline(_BASELINE_PATH)
        evaluate_against_baseline(hits, residuals, baseline)
        allow_raw = baseline.get("allowlisted_sites", [])
        assert isinstance(allow_raw, list)
        assert len(allow_raw) == 4
        assert unauthorized_hits(hits, {str(s) for s in allow_raw}) == []

    def test_baseline_only_shrinks(self) -> None:
        hits, _residuals = scan_tree(repo_root=_REPO_ROOT)
        baseline = load_baseline(_BASELINE_PATH)
        current = {h.site_key for h in hits}
        allow_raw = baseline.get("allowlisted_sites", [])
        assert isinstance(allow_raw, list)
        banked = {str(item) for item in allow_raw}
        stale = sorted(banked - current)
        assert stale == [], (
            "Baseline lists paid-down Frozen* lifecycle hooks — shrink it:\n  "
            + "\n  ".join(stale)
        )

    def test_allowlist_is_exactly_frozen_containers(self) -> None:
        baseline = load_baseline(_BASELINE_PATH)
        allow_raw = baseline.get("allowlisted_sites", [])
        assert isinstance(allow_raw, list)
        owners = {str(s).rsplit(":", 1)[-1] for s in allow_raw}
        assert owners == {"FrozenDict", "FrozenList"}

    def test_unauthorized_reduce_is_hard_zero(self) -> None:
        hits, residual = scan_source(
            rel_path="src/lawvm/core/synthetic.py",
            text=(
                "class Carrier:\n"
                "    def __reduce__(self):\n"
                "        return (Carrier, ())\n"
            ),
        )
        assert residual is None
        assert unauthorized_hits(hits, set())
        with pytest.raises(CarrierLifecycleHookCurtainError, match="Hard-zero"):
            evaluate_against_baseline(hits, [], {"allowlisted_sites": []})

    def test_unauthorized_getstate_is_hard_zero(self) -> None:
        hits, residual = scan_source(
            rel_path="src/lawvm/core/synthetic.py",
            text=(
                "class Carrier:\n"
                "    def __getstate__(self):\n"
                "        return {}\n"
            ),
        )
        assert residual is None
        assert [h.kind for h in hits] == ["__getstate__"]

    def test_copyreg_pickle_is_hard_zero(self) -> None:
        hits, residual = scan_source(
            rel_path="src/lawvm/core/synthetic.py",
            text=(
                "import copyreg\n"
                "class Carrier:\n"
                "    pass\n"
                "copyreg.pickle(Carrier, lambda c: (Carrier, ()))\n"
            ),
        )
        assert residual is None
        assert any(h.kind == "copyreg_pickle" for h in hits)
        with pytest.raises(CarrierLifecycleHookCurtainError, match="Hard-zero"):
            evaluate_against_baseline(hits, [], {"allowlisted_sites": []})

    def test_new_unallowlisted_site_fails(self) -> None:
        hits = [
            LifecycleHookHit(
                path="src/lawvm/core/example.py",
                line=1,
                kind="__deepcopy__",
                class_name="FreshCarrier",
                label="FreshCarrier.__deepcopy__",
            )
        ]
        with pytest.raises(CarrierLifecycleHookCurtainError, match="unauthorized"):
            evaluate_against_baseline(hits, [], {"allowlisted_sites": []})

    def test_frozen_dict_reduce_is_not_admitted_codec_path(self) -> None:
        """Negative doc: ``__reduce_ex__`` ≠ pickle integrity/codec admission."""
        from lawvm.core.frozen_values import FrozenDict

        reduced = FrozenDict({"k": 1}).__reduce_ex__(4)
        assert reduced[0] is FrozenDict
        assert reduced[1] == ({"k": 1},)
        # Reconstruction is constructor-shaped; PY-002 still forbids retained
        # pickle artifacts and core pickle imports (see eval/pickle ratchet).


def _update_baseline() -> None:
    hits, residuals = scan_tree(repo_root=_REPO_ROOT)
    if hard_zero_residuals(residuals):
        raise SystemExit(
            f"Refusing to bank residuals: {hard_zero_residuals(residuals)!r}"
        )
    notes = {
        "src/lawvm/core/frozen_values.py:56:__copy__:FrozenDict": (
            "Immutable dict subclass; shallow copy returns FrozenDict(self)."
        ),
        "src/lawvm/core/frozen_values.py:59:__deepcopy__:FrozenDict": (
            "Immutable dict subclass; deep-copies nested payloads."
        ),
        "src/lawvm/core/frozen_values.py:67:__reduce_ex__:FrozenDict": (
            "Reconstruction via (FrozenDict, (dict(self),)); does NOT admit "
            "pickle as a LawVM integrity/codec path (PY-002)."
        ),
        "src/lawvm/core/provenance_graph.py:78:__deepcopy__:FrozenList": (
            "Immutable list subclass; deep-copies elements."
        ),
    }
    expected = set(notes)
    current = {h.site_key for h in hits}
    unexpected = sorted(current - expected)
    if unexpected:
        raise SystemExit(
            "Refusing to bank unexpected lifecycle hooks:\n  "
            + "\n  ".join(unexpected)
        )
    payload = baseline_payload(hits, site_notes=notes)
    _BASELINE_PATH.write_text(json.dumps(payload, indent=2) + "\n", encoding="utf-8")
    allow = payload["allowlisted_sites"]
    assert isinstance(allow, list)
    print(f"Wrote {len(allow)} sites to {_BASELINE_PATH}")


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--update-baseline", action="store_true")
    args = parser.parse_args()
    if args.update_baseline:
        _update_baseline()
    else:
        raise SystemExit("pass --update-baseline")
