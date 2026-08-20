"""Monotone unguarded ``isinstance(..., int)`` ratchet for semantic-profile roots.

Numeric admission in core + substrate must use ``type(x) is int`` or an
explicit ``bool`` rejection — bare ``isinstance(x, int)`` admits ``bool``
because ``bool`` subclasses ``int``. Shrink-only per-file baseline.

Baseline: ``tests/data/isinstance_int_unguarded_baseline.json``.
Inventory: ``scripts/inventory_mapping_key_semantics.py``.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

import pytest

_REPO_ROOT = Path(__file__).resolve().parents[1]
if str(_REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(_REPO_ROOT))

from scripts.inventory_mapping_key_semantics import (
    SEMANTIC_PROFILE_ROOTS,
    isinstance_int_unguarded_counts,
    scan_isinstance_int_unguarded_sites,
)

_BASELINE_PATH = "tests/data/isinstance_int_unguarded_baseline.json"


def _load_baseline() -> dict[str, object]:
    path = _REPO_ROOT / _BASELINE_PATH
    assert path.exists(), (
        f"Missing isinstance_int unguarded baseline at {path}. Generate with "
        "`uv run python tests/test_isinstance_int_unguarded_ratchet.py "
        "--update-baseline`."
    )
    return json.loads(path.read_text(encoding="utf-8"))


def _baseline_counts(baseline: dict[str, object]) -> dict[str, int]:
    counts = baseline["unguarded_isinstance_int_counts"]
    assert isinstance(counts, dict)
    return {str(k): int(v) for k, v in counts.items() if isinstance(v, int)}


class TestIsinstanceIntUnguardedRatchet:
    def test_no_new_unguarded_isinstance_int_in_semantic_profile(self) -> None:
        baseline = _load_baseline()
        allowed = _baseline_counts(baseline)
        current = isinstance_int_unguarded_counts(_REPO_ROOT)
        increases = [
            f"  {rel}: {count} unguarded isinstance(..., int) site(s) "
            f"(baseline {allowed.get(rel, 0)})"
            for rel, count in sorted(current.items())
            if count > allowed.get(rel, 0)
        ]
        if increases:
            pytest.fail(
                "\n[ISINSTANCE_INT] NEW unguarded isinstance(..., int) under "
                "core + substrate:\n"
                + "\n".join(increases)
                + "\n\nUse type(x) is int or reject bool explicitly."
            )

    def test_ratchet_only_tightens(self) -> None:
        baseline = _load_baseline()
        allowed = _baseline_counts(baseline)
        current = isinstance_int_unguarded_counts(_REPO_ROOT)
        decreases = [
            f"  {rel}: now {current.get(rel, 0)} (baseline {a})"
            for rel, a in sorted(allowed.items())
            if current.get(rel, 0) < a
        ]
        if decreases:
            pytest.fail(
                "\n[ISINSTANCE_INT] Count DROPPED — lower the baseline:\n"
                + "\n".join(decreases)
                + "\n\n  uv run python "
                "tests/test_isinstance_int_unguarded_ratchet.py --update-baseline"
            )

    def test_total_is_consistent_upper_bound(self) -> None:
        baseline = _load_baseline()
        allowed = _baseline_counts(baseline)
        current = isinstance_int_unguarded_counts(_REPO_ROOT)
        total = baseline["total_unguarded_isinstance_int"]
        assert isinstance(total, int)
        assert total == sum(allowed.values())
        assert sum(current.values()) <= total


class TestIsinstanceIntUnguardedGuardLiveness:
    def test_inventory_flags_bare_isinstance_int(self) -> None:
        synthetic = _REPO_ROOT / "tests" / "_synthetic_isinstance_int_probe.py"
        text = "def f(x):\n    return isinstance(x, int)\n"
        synthetic.write_text(text, encoding="utf-8")
        try:
            sites = scan_isinstance_int_unguarded_sites(
                _REPO_ROOT,
                roots=(synthetic.parent,),
            )
            rel = synthetic.relative_to(_REPO_ROOT).as_posix()
            hits = [site for site in sites if site.path == rel and site.line == 2]
            assert hits, "inventory must flag bare isinstance(..., int)"
        finally:
            synthetic.unlink(missing_ok=True)

    def test_inventory_ignores_type_is_int(self) -> None:
        synthetic = _REPO_ROOT / "tests" / "_synthetic_type_is_int_probe.py"
        text = "def f(x):\n    return type(x) is int\n"
        synthetic.write_text(text, encoding="utf-8")
        try:
            sites = scan_isinstance_int_unguarded_sites(
                _REPO_ROOT,
                roots=(synthetic.parent,),
            )
            rel = synthetic.relative_to(_REPO_ROOT).as_posix()
            assert not any(site.path == rel for site in sites)
        finally:
            synthetic.unlink(missing_ok=True)


def _update_baseline() -> None:
    per_file = isinstance_int_unguarded_counts(_REPO_ROOT)
    payload = {
        "_doc": (
            "Monotone unguarded isinstance(..., int) ratchet for semantic-profile "
            "roots (core + substrate). Per-file counts may only FALL. Regenerate: "
            "uv run python tests/test_isinstance_int_unguarded_ratchet.py "
            "--update-baseline"
        ),
        "scan_roots": [root.relative_to(_REPO_ROOT).as_posix() for root in SEMANTIC_PROFILE_ROOTS],
        "unguarded_isinstance_int_counts": per_file,
        "total_unguarded_isinstance_int": sum(per_file.values()),
    }
    out = _REPO_ROOT / _BASELINE_PATH
    out.write_text(json.dumps(payload, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    print(f"wrote {out} (total {payload['total_unguarded_isinstance_int']})")


if __name__ == "__main__":
    if "--update-baseline" in sys.argv:
        _update_baseline()
    else:
        print(json.dumps(isinstance_int_unguarded_counts(_REPO_ROOT), indent=2))
