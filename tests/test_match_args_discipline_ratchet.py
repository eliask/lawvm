"""Monotone ``match_args=False`` ratchet for semantic-profile ``@dataclass`` carriers.

LawVM Python PY-142 profile requires explicit ``match_args=False`` on semantic
``@dataclass`` carriers so structural ``match`` / ``case`` cannot unpack fields
positionally. This gate counts omissions under ``src/lawvm/core`` and
``src/lawvm/substrate``. It does NOT mass-retrofit ~1100 legacy carriers — the
committed per-file baseline may only shrink.

``match_args=True`` is hard-zero (no baseline allowance).

Baseline: ``tests/data/match_args_discipline_baseline.json``.
Inventory: ``scripts/inventory_match_args_discipline.py``.
"""

import json
import sys
from pathlib import Path

import pytest

_REPO_ROOT = Path(__file__).resolve().parents[1]
if str(_REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(_REPO_ROOT))

from scripts.inventory_match_args_discipline import (
    SEMANTIC_PROFILE_ROOTS,
    match_args_true_rows,
    missing_match_args_counts,
    scan_match_args_source,
    scan_match_args_tree,
    scan_semantic_profile_missing_match_args,
)

_BASELINE_PATH = "tests/data/match_args_discipline_baseline.json"


def _load_baseline() -> dict[str, object]:
    path = _REPO_ROOT / _BASELINE_PATH
    assert path.exists(), (
        f"Missing match_args discipline baseline at {path}. Generate with "
        "`uv run python tests/test_match_args_discipline_ratchet.py "
        "--update-baseline`."
    )
    return json.loads(path.read_text(encoding="utf-8"))


def _baseline_counts(baseline: dict[str, object]) -> dict[str, int]:
    counts = baseline["missing_match_args_counts"]
    assert isinstance(counts, dict)
    return {str(k): int(v) for k, v in counts.items() if isinstance(v, int)}


class TestMatchArgsDisciplineRatchet:
    def test_no_match_args_true_in_semantic_profile(self) -> None:
        rows = scan_match_args_tree(SEMANTIC_PROFILE_ROOTS, repo_root=_REPO_ROOT)
        true_rows = match_args_true_rows(rows)
        if true_rows:
            lines = [
                f"  {row.path}:{row.line}  {row.class_name} sets match_args=True"
                for row in sorted(true_rows, key=lambda r: (r.path, r.line, r.class_name))
            ]
            pytest.fail(
                "\n[MATCH_ARGS] match_args=True is forbidden in semantic-profile "
                f"@dataclass carriers ({len(true_rows)} site(s)):\n"
                + "\n".join(lines)
            )

    def test_no_new_missing_match_args_in_semantic_profile(self) -> None:
        baseline = _load_baseline()
        allowed = _baseline_counts(baseline)
        current = scan_semantic_profile_missing_match_args(_REPO_ROOT)
        increases = [
            f"  {rel}: {count} @dataclass(es) omit match_args=False "
            f"(baseline {allowed.get(rel, 0)})"
            for rel, count in sorted(current.items())
            if count > allowed.get(rel, 0)
        ]
        if increases:
            pytest.fail(
                "\n[MATCH_ARGS] NEW @dataclass missing explicit match_args=False "
                "under core + substrate:\n"
                + "\n".join(increases)
                + "\n\nAdd match_args=False to new carriers, or consciously "
                "shrink the baseline via --update-baseline after fixing legacy "
                "carriers in the touched file(s)."
            )

    def test_ratchet_only_tightens(self) -> None:
        baseline = _load_baseline()
        allowed = _baseline_counts(baseline)
        current = scan_semantic_profile_missing_match_args(_REPO_ROOT)
        decreases = [
            f"  {rel}: now {current.get(rel, 0)} (baseline {a})"
            for rel, a in sorted(allowed.items())
            if current.get(rel, 0) < a
        ]
        if decreases:
            pytest.fail(
                "\n[MATCH_ARGS] Count DROPPED — lower the baseline:\n"
                + "\n".join(decreases)
                + "\n\n  uv run python "
                "tests/test_match_args_discipline_ratchet.py --update-baseline"
            )

    def test_total_is_consistent_upper_bound(self) -> None:
        baseline = _load_baseline()
        allowed = _baseline_counts(baseline)
        current = scan_semantic_profile_missing_match_args(_REPO_ROOT)
        total = baseline["total_missing_match_args"]
        assert isinstance(total, int)
        assert total == sum(allowed.values())
        assert sum(current.values()) <= total


class TestMatchArgsDisciplineGuardLiveness:
    def test_scan_flags_missing_match_args(self) -> None:
        source = (
            "from dataclasses import dataclass\n\n"
            "@dataclass(frozen=True, slots=True)\n"
            "class Example:\n"
            "    x: int = 0\n"
        )
        rows = scan_match_args_source(source, rel_path="src/lawvm/core/sample.py")
        assert len(rows) == 1
        assert rows[0].explicit_match_args is False
        assert missing_match_args_counts(rows) == {"src/lawvm/core/sample.py": 1}

    def test_scan_accepts_explicit_match_args_false(self) -> None:
        source = (
            "from dataclasses import dataclass\n\n"
            "@dataclass(frozen=True, slots=True, match_args=False)\n"
            "class Example:\n"
            "    x: int = 0\n"
        )
        rows = scan_match_args_source(source, rel_path="src/lawvm/core/sample.py")
        assert len(rows) == 1
        assert rows[0].explicit_match_args is True
        assert rows[0].match_args_value is False
        assert missing_match_args_counts(rows) == {}

    def test_scan_flags_match_args_true(self) -> None:
        source = (
            "from dataclasses import dataclass\n\n"
            "@dataclass(frozen=True, match_args=True)\n"
            "class Example:\n"
            "    x: int = 0\n"
        )
        rows = scan_match_args_source(source, rel_path="src/lawvm/core/sample.py")
        assert match_args_true_rows(rows) == rows


def _update_baseline() -> None:
    per_file = scan_semantic_profile_missing_match_args(_REPO_ROOT)
    payload = {
        "_doc": (
            "Monotone declining baseline for @dataclass carriers missing explicit "
            "match_args=False under src/lawvm/core and src/lawvm/substrate. "
            "Per-file counts may only fall. match_args=True is hard-zero. "
            "Regenerate: uv run python "
            "tests/test_match_args_discipline_ratchet.py --update-baseline"
        ),
        "missing_match_args_counts": per_file,
        "total_missing_match_args": sum(per_file.values()),
        "rule": "PY-142",
        "schema_id": "lawvm.match_args_discipline_baseline",
        "schema_version": 1,
    }
    out = _REPO_ROOT / _BASELINE_PATH
    out.write_text(json.dumps(payload, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    print(f"wrote {out} (total {payload['total_missing_match_args']})")


if __name__ == "__main__":
    if "--update-baseline" in sys.argv:
        _update_baseline()
    else:
        current = scan_semantic_profile_missing_match_args(_REPO_ROOT)
        print(
            json.dumps(
                {"total": sum(current.values()), "per_file": current},
                indent=2,
            )
        )
