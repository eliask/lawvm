"""Monotone ``dict.get(key, <literal guess>)`` ratchet for core (ladder step 3).

Flags ``Call`` nodes to ``.get`` where the default positional argument is a
non-``None`` ``ast.Constant`` (str/int/bool/etc.) — the load-bearing silent-guess
smell from AGENTS.md §1.10. Core-scoped only; committed baseline may only fall.

Baseline: ``tests/data/core_dict_get_guess_ratchet_baseline.json``.
"""
from __future__ import annotations

import ast
import json
from pathlib import Path

import pytest

_REPO_ROOT = Path(__file__).resolve().parents[1]
_BASELINE_PATH = "tests/data/core_dict_get_guess_ratchet_baseline.json"
_SCAN_ROOT = "src/lawvm/core"


def scan_dict_get_literal_guesses(text: str) -> list[int]:
    """Return line numbers of ``.get(..., <non-None literal>)`` calls."""
    try:
        tree = ast.parse(text)
    except SyntaxError:  # pragma: no cover - defensive
        return []
    hits: list[int] = []
    for node in ast.walk(tree):
        if not isinstance(node, ast.Call):
            continue
        func = node.func
        if not (isinstance(func, ast.Attribute) and func.attr == "get"):
            continue
        if len(node.args) < 2:
            continue
        default = node.args[1]
        if isinstance(default, ast.Constant) and default.value is not None:
            hits.append(node.lineno)
    return hits


def scan_core_dict_get_guesses(repo_root: Path) -> dict[str, int]:
    per_file: dict[str, int] = {}
    core_root = repo_root / _SCAN_ROOT
    for path in sorted(core_root.rglob("*.py")):
        hits = scan_dict_get_literal_guesses(path.read_text(encoding="utf-8"))
        if hits:
            per_file[str(path.relative_to(repo_root))] = len(hits)
    return per_file


def _load_baseline() -> dict[str, object]:
    path = _REPO_ROOT / _BASELINE_PATH
    assert path.exists(), (
        f"Missing core dict.get guess baseline at {path}. Generate with "
        "`uv run python tests/test_core_dict_get_guess_ratchet.py --update-baseline`."
    )
    return json.loads(path.read_text(encoding="utf-8"))


def _baseline_counts(baseline: dict[str, object]) -> dict[str, int]:
    counts = baseline["guess_get_counts"]
    assert isinstance(counts, dict)
    return {str(k): int(v) for k, v in counts.items() if isinstance(v, int)}


class TestCoreDictGetGuessRatchet:
    def test_no_new_dict_get_literal_guess(self) -> None:
        baseline = _load_baseline()
        allowed = _baseline_counts(baseline)
        current = scan_core_dict_get_guesses(_REPO_ROOT)
        increases = [
            f"  {rel}: {count} literal-default .get call(s) (baseline {allowed.get(rel, 0)})"
            for rel, count in sorted(current.items())
            if count > allowed.get(rel, 0)
        ]
        if increases:
            pytest.fail(
                "\n[CORE DICT.GET GUESS] NEW dict.get(key, <literal>) in "
                "src/lawvm/core:\n"
                + "\n".join(increases)
                + "\n\nEmit a typed diagnostic or require the key instead of "
                "guessing via a literal default."
            )

    def test_ratchet_only_tightens(self) -> None:
        baseline = _load_baseline()
        allowed = _baseline_counts(baseline)
        current = scan_core_dict_get_guesses(_REPO_ROOT)
        decreases = [
            f"  {rel}: now {current.get(rel, 0)} (baseline {a})"
            for rel, a in sorted(allowed.items())
            if current.get(rel, 0) < a
        ]
        if decreases:
            pytest.fail(
                "\n[CORE DICT.GET GUESS] Count DROPPED — lower the baseline:\n"
                + "\n".join(decreases)
                + "\n\n  uv run python tests/test_core_dict_get_guess_ratchet.py "
                "--update-baseline"
            )

    def test_total_is_consistent_upper_bound(self) -> None:
        baseline = _load_baseline()
        allowed = _baseline_counts(baseline)
        current = scan_core_dict_get_guesses(_REPO_ROOT)
        total = baseline["total_guess_gets"]
        assert isinstance(total, int)
        assert total == sum(allowed.values())
        assert sum(current.values()) <= total


class TestCoreDictGetGuessGuardLiveness:
    def test_literal_default_is_flagged(self) -> None:
        text = "def f(d):\n    return d.get('k', '')\n"
        assert scan_dict_get_literal_guesses(text) == [2]

    def test_none_default_is_clean(self) -> None:
        text = "def f(d):\n    return d.get('k', None)\n"
        assert scan_dict_get_literal_guesses(text) == []

    def test_name_default_is_clean(self) -> None:
        text = "def f(d, default):\n    return d.get('k', default)\n"
        assert scan_dict_get_literal_guesses(text) == []


def _update_baseline() -> None:
    per_file = scan_core_dict_get_guesses(_REPO_ROOT)
    payload = {
        "_doc": (
            "Monotone core dict.get literal-guess ratchet (ladder step 3). "
            "Counts .get calls with non-None Constant defaults in src/lawvm/core. "
            "Per-file counts may only FALL. Regenerate: uv run python "
            "tests/test_core_dict_get_guess_ratchet.py --update-baseline"
        ),
        "guess_get_counts": per_file,
        "total_guess_gets": sum(per_file.values()),
    }
    out = _REPO_ROOT / _BASELINE_PATH
    out.write_text(json.dumps(payload, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    print(f"wrote {out} (total {payload['total_guess_gets']})")


if __name__ == "__main__":
    import sys

    if "--update-baseline" in sys.argv:
        _update_baseline()
    else:
        print(json.dumps(scan_core_dict_get_guesses(_REPO_ROOT), indent=2))
