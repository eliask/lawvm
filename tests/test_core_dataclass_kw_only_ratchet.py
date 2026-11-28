"""Monotone ``kw_only=True`` ratchet for frozen core dataclasses.

AGENTS.md §1.9 prefers keyword-only dataclass fields at semantic boundaries.
This gate counts ``@dataclass(frozen=True)`` declarations under
``src/lawvm/core`` (including ``promotion_chain_carriers``) that omit
``kw_only=True``. It does NOT mass-retrofit hundreds of carriers — the
committed per-file baseline may only fall.

Baseline: ``tests/data/core_dataclass_kw_only_ratchet_baseline.json``.
"""

import functools
import json
import sys
from pathlib import Path

import pytest

_REPO_ROOT = Path(__file__).resolve().parents[1]
if str(_REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(_REPO_ROOT))

from tests.test_frozen_slots_discipline import (
    _CORE_SCAN_ROOT,
    scan_core_dataclass_records,
)

# One worker owns this module so its cached live-tree scan runs once.
pytestmark = pytest.mark.xdist_group("test_core_dataclass_kw_only_ratchet")

_BASELINE_PATH = "tests/data/core_dataclass_kw_only_ratchet_baseline.json"


def scan_core_missing_kw_only(repo_root: Path) -> dict[str, int]:
    """Per-file count of ``@dataclass(frozen=True)`` missing ``kw_only=True``."""
    counts: dict[str, int] = {}
    for rec in scan_core_dataclass_records(repo_root):
        if rec.frozen and not rec.kw_only:
            counts[rec.file] = counts.get(rec.file, 0) + 1
    return counts


@functools.cache
def _live_missing() -> dict[str, int]:
    """Live-tree counts, computed once per module and only read by tests."""
    return scan_core_missing_kw_only(_REPO_ROOT)


def _load_baseline() -> dict[str, object]:
    path = _REPO_ROOT / _BASELINE_PATH
    assert path.exists(), (
        f"Missing core kw_only baseline at {path}. Generate with "
        "`uv run python tests/test_core_dataclass_kw_only_ratchet.py "
        "--update-baseline`."
    )
    return json.loads(path.read_text(encoding="utf-8"))


def _baseline_counts(baseline: dict[str, object]) -> dict[str, int]:
    counts = baseline["missing_kw_only_counts"]
    assert isinstance(counts, dict)
    return {str(k): int(v) for k, v in counts.items() if isinstance(v, int)}


class TestCoreDataclassKwOnlyRatchet:
    def test_no_new_missing_kw_only_in_core(self) -> None:
        baseline = _load_baseline()
        allowed = _baseline_counts(baseline)
        current = _live_missing()
        increases = [
            f"  {rel}: {count} frozen @dataclass(es) missing kw_only "
            f"(baseline {allowed.get(rel, 0)})"
            for rel, count in sorted(current.items())
            if count > allowed.get(rel, 0)
        ]
        if increases:
            pytest.fail(
                "\n[CORE KW_ONLY] NEW frozen @dataclass missing kw_only=True "
                f"under {_CORE_SCAN_ROOT}:\n"
                + "\n".join(increases)
                + "\n\nAdd kw_only=True to new carriers, or consciously bump "
                "the baseline via --update-baseline (do not mass-edit legacy "
                "carriers in one sweep)."
            )

    def test_ratchet_only_tightens(self) -> None:
        baseline = _load_baseline()
        allowed = _baseline_counts(baseline)
        current = _live_missing()
        decreases = [
            f"  {rel}: now {current.get(rel, 0)} (baseline {a})"
            for rel, a in sorted(allowed.items())
            if current.get(rel, 0) < a
        ]
        if decreases:
            pytest.fail(
                "\n[CORE KW_ONLY] Count DROPPED — lower the baseline:\n"
                + "\n".join(decreases)
                + "\n\n  uv run python "
                "tests/test_core_dataclass_kw_only_ratchet.py --update-baseline"
            )

    def test_total_is_consistent_upper_bound(self) -> None:
        baseline = _load_baseline()
        allowed = _baseline_counts(baseline)
        current = _live_missing()
        total = baseline["total_missing_kw_only"]
        assert isinstance(total, int)
        assert total == sum(allowed.values())
        assert sum(current.values()) <= total


class TestCoreDataclassKwOnlyGuardLiveness:
    def test_scan_flags_frozen_without_kw_only(self) -> None:
        import tempfile

        src = "@dataclass(frozen=True)\nclass Example:\n    x: int = 0\n"
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            core = root / "src" / "lawvm" / "core"
            core.mkdir(parents=True)
            path = core / "sample.py"
            path.write_text(
                "from dataclasses import dataclass\n" + src,
                encoding="utf-8",
            )
            recs = scan_core_dataclass_records(root)
            assert len(recs) == 1
            assert recs[0].frozen is True
            assert recs[0].kw_only is False
            assert scan_core_missing_kw_only(root) == {"src/lawvm/core/sample.py": 1}

    def test_scan_accepts_frozen_kw_only(self) -> None:
        import tempfile

        src = "@dataclass(frozen=True, kw_only=True)\nclass Example:\n    x: int = 0\n"
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            core = root / "src" / "lawvm" / "core"
            core.mkdir(parents=True)
            path = core / "sample.py"
            path.write_text(
                "from dataclasses import dataclass\n" + src,
                encoding="utf-8",
            )
            recs = scan_core_dataclass_records(root)
            assert len(recs) == 1
            assert recs[0].kw_only is True
            assert scan_core_missing_kw_only(root) == {}


def _update_baseline() -> None:
    per_file = scan_core_missing_kw_only(_REPO_ROOT)
    payload = {
        "_doc": (
            "Monotone declining baseline for @dataclass(frozen=True) missing "
            "kw_only=True in src/lawvm/core. Per-file counts may only fall. "
            "Regenerate: uv run python "
            "tests/test_core_dataclass_kw_only_ratchet.py --update-baseline"
        ),
        "missing_kw_only_counts": per_file,
        "total_missing_kw_only": sum(per_file.values()),
    }
    out = _REPO_ROOT / _BASELINE_PATH
    out.write_text(json.dumps(payload, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    print(f"wrote {out} (total {payload['total_missing_kw_only']})")


if __name__ == "__main__":
    if "--update-baseline" in sys.argv:
        _update_baseline()
    else:
        current = scan_core_missing_kw_only(_REPO_ROOT)
        print(
            json.dumps(
                {"total": sum(current.values()), "per_file": current},
                indent=2,
            )
        )
