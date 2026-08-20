"""Monotone ``Any`` / bare ``object`` and ``cast()`` budget ratchet for core.

Counts inventory features ``typing_any_or_object`` and ``cast`` under
``src/lawvm/core`` via ``scripts/inventory_python_language_features.py``.
Hard-zero is not required; the committed baseline locks current debt and may
only fall.

Baseline: ``tests/data/core_typing_budget_ratchet_baseline.json``.
"""

import json
from pathlib import Path

import pytest

from scripts.inventory_python_language_features import (
    core_budget_baseline_payload,
    scan_core_feature_budget,
)

_REPO_ROOT = Path(__file__).resolve().parents[1]
_BASELINE_PATH = "tests/data/core_typing_budget_ratchet_baseline.json"
_FEATURE_SPECS: tuple[tuple[str, str, str], ...] = (
    ("typing_any_or_object", "typing_any_or_object_counts", "total_typing_any_or_object"),
    ("cast", "cast_counts", "total_cast"),
)


def _load_baseline() -> dict[str, object]:
    path = _REPO_ROOT / _BASELINE_PATH
    assert path.exists(), (
        f"Missing core typing budget baseline at {path}. Generate with "
        "`uv run python tests/test_core_typing_budget_ratchet.py --update-baseline`."
    )
    return json.loads(path.read_text(encoding="utf-8"))


def _baseline_counts(baseline: dict[str, object], counts_key: str) -> dict[str, int]:
    counts = baseline[counts_key]
    assert isinstance(counts, dict)
    return {str(k): int(v) for k, v in counts.items() if isinstance(v, int)}


def _current_counts() -> dict[str, dict[str, int]]:
    return scan_core_feature_budget(_REPO_ROOT)


class TestCoreTypingBudgetRatchet:
    def test_no_new_typing_any_or_object(self) -> None:
        baseline = _load_baseline()
        allowed = _baseline_counts(baseline, "typing_any_or_object_counts")
        current = _current_counts()["typing_any_or_object"]
        increases = [
            f"  {rel}: {count} Any/object occurrence(s) (baseline {allowed.get(rel, 0)})"
            for rel, count in sorted(current.items())
            if count > allowed.get(rel, 0)
        ]
        if increases:
            pytest.fail(
                "\n[CORE TYPING BUDGET] NEW typing_any_or_object in src/lawvm/core:\n"
                + "\n".join(increases)
                + "\n\nPrefer concrete types, Protocol, or typed carriers over Any/object."
            )

    def test_no_new_cast(self) -> None:
        baseline = _load_baseline()
        allowed = _baseline_counts(baseline, "cast_counts")
        current = _current_counts()["cast"]
        increases = [
            f"  {rel}: {count} cast() call(s) (baseline {allowed.get(rel, 0)})"
            for rel, count in sorted(current.items())
            if count > allowed.get(rel, 0)
        ]
        if increases:
            pytest.fail(
                "\n[CORE TYPING BUDGET] NEW cast() in src/lawvm/core:\n"
                + "\n".join(increases)
                + "\n\nNarrow types at the waist instead of adding cast()."
            )

    def test_ratchet_only_tightens(self) -> None:
        baseline = _load_baseline()
        current = _current_counts()
        decreases: list[str] = []
        for feature, counts_key, _total_key in _FEATURE_SPECS:
            allowed = _baseline_counts(baseline, counts_key)
            for rel, baseline_count in sorted(allowed.items()):
                now = current[feature].get(rel, 0)
                if now < baseline_count:
                    decreases.append(
                        f"  {feature} {rel}: now {now} (baseline {baseline_count})"
                    )
        if decreases:
            pytest.fail(
                "\n[CORE TYPING BUDGET] Count DROPPED — lower the baseline:\n"
                + "\n".join(decreases)
                + "\n\n  uv run python tests/test_core_typing_budget_ratchet.py "
                "--update-baseline"
            )

    def test_total_is_consistent_upper_bound(self) -> None:
        baseline = _load_baseline()
        current = _current_counts()
        for feature, counts_key, total_key in _FEATURE_SPECS:
            allowed = _baseline_counts(baseline, counts_key)
            total = baseline[total_key]
            assert isinstance(total, int)
            assert total == sum(allowed.values())
            assert sum(current[feature].values()) <= total


class TestCoreTypingBudgetGuardLiveness:
    def test_any_annotation_is_flagged(self, tmp_path: Path) -> None:
        rel = "src/lawvm/core/_ratchet_probe_any.py"
        path = tmp_path / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text("from typing import Any\nvalue: Any = 1\n", encoding="utf-8")
        counts = scan_core_feature_budget(tmp_path)["typing_any_or_object"]
        assert counts[rel] >= 1

    def test_cast_call_is_flagged(self, tmp_path: Path) -> None:
        rel = "src/lawvm/core/_ratchet_probe_cast.py"
        path = tmp_path / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(
            "from typing import cast\nvalue = cast(int, '1')\n",
            encoding="utf-8",
        )
        counts = scan_core_feature_budget(tmp_path)["cast"]
        assert counts[rel] == 1

    def test_concrete_annotation_is_clean(self, tmp_path: Path) -> None:
        rel = "src/lawvm/core/_ratchet_probe_clean.py"
        path = tmp_path / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text("value: int = 1\n", encoding="utf-8")
        counts = scan_core_feature_budget(tmp_path)
        assert counts["typing_any_or_object"].get(rel, 0) == 0
        assert counts["cast"].get(rel, 0) == 0


def _update_baseline() -> None:
    payload = core_budget_baseline_payload(_REPO_ROOT)
    out = _REPO_ROOT / _BASELINE_PATH
    out.write_text(json.dumps(payload, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    print(
        f"wrote {out} "
        f"(typing_any_or_object={payload['total_typing_any_or_object']}, "
        f"cast={payload['total_cast']})"
    )


if __name__ == "__main__":
    import sys

    if str(_REPO_ROOT) not in sys.path:
        sys.path.insert(0, str(_REPO_ROOT))

    if "--update-baseline" in sys.argv:
        _update_baseline()
    else:
        counts = scan_core_feature_budget(_REPO_ROOT)
        print(
            json.dumps(
                {
                    "typing_any_or_object": counts["typing_any_or_object"],
                    "total_typing_any_or_object": sum(
                        counts["typing_any_or_object"].values()
                    ),
                    "cast": counts["cast"],
                    "total_cast": sum(counts["cast"].values()),
                },
                indent=2,
            )
        )
