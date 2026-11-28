"""Monotone ``dict.get(key, <literal guess>)`` ratchet for core (ladder step 3).

Flags ``Call`` nodes to ``.get`` where the default positional argument is a
non-``None`` ``ast.Constant`` (str/int/bool/etc.) — the load-bearing silent-guess
smell from AGENTS.md §1.10. Core-scoped only; committed baseline may only fall.

Bound form ``receiver.get(key, default)`` uses positional index 1. Builtin form
``dict.get(mapping, key, default)`` uses index 2 only when the receiver is the
unshadowed name ``dict`` and no starred positionals appear. Whole-file
conservative shadow detection is intentional; unrelated-scope false positives
are acceptable. Alias / expression receivers are not resolved as builtin.

Baseline: ``tests/data/core_dict_get_guess_ratchet_baseline.json``.
"""
import ast
import functools
import json
from pathlib import Path

import pytest

# One worker owns this module so its cached live-tree scan runs once.
pytestmark = pytest.mark.xdist_group("test_core_dict_get_guess_ratchet")

_REPO_ROOT = Path(__file__).resolve().parents[1]
_BASELINE_PATH = "tests/data/core_dict_get_guess_ratchet_baseline.json"
_SCAN_ROOT = "src/lawvm/core"


def _dict_name_conservatively_shadowed(tree: ast.AST) -> bool:
    """Return True if any whole-file binding may shadow the builtin name ``dict``.

    Explicit AST variants only — not a scope engine. Unrelated-scope hits are
    acceptable false positives that disable builtin ``dict.get`` special-casing.
    """
    for node in ast.walk(tree):
        if isinstance(node, ast.Name) and node.id == "dict":
            if isinstance(node.ctx, (ast.Store, ast.Del)):
                return True
        elif isinstance(node, ast.arg) and node.arg == "dict":
            return True
        elif (
            isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef))
            and node.name == "dict"
        ):
            return True
        elif (
            isinstance(node, (ast.TypeVar, ast.ParamSpec, ast.TypeVarTuple))
            and node.name == "dict"
        ):
            return True
        elif isinstance(node, ast.Import):
            for alias in node.names:
                bound = (
                    alias.asname
                    if alias.asname is not None
                    else alias.name.split(".", 1)[0]
                )
                if bound == "dict":
                    return True
        elif isinstance(node, ast.ImportFrom):
            for alias in node.names:
                if alias.name == "*":
                    return True
                bound = alias.asname if alias.asname is not None else alias.name
                if bound == "dict":
                    return True
        elif isinstance(node, ast.ExceptHandler) and node.name == "dict":
            return True
        elif isinstance(node, ast.MatchAs) and node.name == "dict":
            return True
        elif isinstance(node, ast.MatchStar) and node.name == "dict":
            return True
        elif isinstance(node, ast.MatchMapping) and node.rest == "dict":
            return True
    return False


def scan_dict_get_literal_guesses(text: str) -> list[int]:
    """Return line numbers of ``.get(..., <non-None literal>)`` calls."""
    try:
        tree = ast.parse(text)
    except SyntaxError:  # pragma: no cover - defensive
        return []
    dict_shadowed = _dict_name_conservatively_shadowed(tree)
    hits: list[int] = []
    for node in ast.walk(tree):
        if not isinstance(node, ast.Call):
            continue
        func = node.func
        if not (isinstance(func, ast.Attribute) and func.attr == "get"):
            continue
        default_index = 1
        if (
            isinstance(func.value, ast.Name)
            and func.value.id == "dict"
            and not dict_shadowed
            and not any(isinstance(arg, ast.Starred) for arg in node.args)
        ):
            # Builtin ``dict.get(mapping, key, default)`` — default at index 2.
            default_index = 2
        if len(node.args) <= default_index:
            continue
        default = node.args[default_index]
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


@functools.cache
def _live_counts() -> dict[str, int]:
    """Live-tree counts, computed once per module and only read by tests."""
    return scan_core_dict_get_guesses(_REPO_ROOT)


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
        current = _live_counts()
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
        current = _live_counts()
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
        current = _live_counts()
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

    @pytest.mark.parametrize(
        ("text", "expected"),
        [
            ("dict.get(m, 'k')\n", []),
            ("dict.get(m, 'k', None)\n", []),
            ("dict.get(m, 'k', default)\n", []),
            ("dict.get(m, 'k', '')\n", [1]),
            ("d.get('k', '')\n", [1]),
            ("alias.get(m, 'k')\n", [1]),
            ("dict.get(m, *rest)\n", []),
            ("dict.get(m, 'k', *rest)\n", [1]),
        ],
        ids=[
            "builtin_two_arg_key_literal_clean",
            "builtin_none_default_clean",
            "builtin_named_default_clean",
            "builtin_literal_default_flagged",
            "bound_literal_default_flagged",
            "alias_no_builtin_exemption",
            "starred_two_arg_not_constant_default",
            "starred_no_builtin_exemption",
        ],
    )
    def test_call_argument_roles(self, text: str, expected: list[int]) -> None:
        assert scan_dict_get_literal_guesses(text) == expected

    @pytest.mark.parametrize(
        ("text", "expected"),
        [
            ("dict = {}\ndef f(m):\n    return dict.get(m, 'k')\n", [3]),
            ("del dict\ndef f(m):\n    return dict.get(m, 'k')\n", [3]),
            ("def f(dict, m):\n    return dict.get(m, 'k')\n", [2]),
            ("def dict(m):\n    return dict.get(m, 'k')\n", [2]),
            ("class dict:\n    def f(self, m):\n        return dict.get(m, 'k')\n", [3]),
            ("import dict\ndef f(m):\n    return dict.get(m, 'k')\n", [3]),
            ("import collections.abc as dict\ndef f(m):\n    return dict.get(m, 'k')\n", [3]),
            (
                "from collections import OrderedDict as dict\ndef f(m):\n"
                "    return dict.get(m, 'k')\n",
                [3],
            ),
            ("from collections import *\ndef f(m):\n    return dict.get(m, 'k')\n", [3]),
            ("try:\n    pass\nexcept Exception as dict:\n    dict.get(m, 'k')\n", [4]),
            ("match x:\n    case dict:\n        dict.get(m, 'k')\n", [3]),
            ("match x:\n    case [dict]:\n        dict.get(m, 'k')\n", [3]),
            ("match x:\n    case [*dict]:\n        dict.get(m, 'k')\n", [3]),
            ("match x:\n    case {**dict}:\n        dict.get(m, 'k')\n", [3]),
            ("def f[dict](m):\n    return dict.get(m, 'k')\n", [2]),
            ("def f[*dict](m):\n    return dict.get(m, 'k')\n", [2]),
            ("def f[**dict](m):\n    return dict.get(m, 'k')\n", [2]),
        ],
        ids=[
            "name_store",
            "name_delete",
            "parameter",
            "function_name",
            "class_name",
            "import_name",
            "import_asname",
            "from_import_asname",
            "wildcard_import",
            "except_name",
            "match_as_capture",
            "match_sequence_capture",
            "match_star_capture",
            "match_mapping_rest",
            "typevar",
            "typevartuple",
            "paramspec",
        ],
    )
    def test_shadow_disables_builtin_special_case(
        self, text: str, expected: list[int]
    ) -> None:
        assert scan_dict_get_literal_guesses(text) == expected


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
