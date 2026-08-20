"""Hard-zero ``eval`` / ``exec`` / ``compile`` / pickle-family ratchet for core.

Bans in ``src/lawvm/core`` only (ladder step 3):

  * direct calls to ``eval()``, ``exec()``, ``compile()`` builtins
  * imports of ``pickle``, ``cPickle``, ``dill``, ``cloudpickle`` (top-level)

AST-only scan; no waivers — the core determinism spine must stay free of these
dynamic/serialization escape hatches.
"""
from __future__ import annotations

import ast
from pathlib import Path

import pytest

_REPO_ROOT = Path(__file__).resolve().parents[1]
_SCAN_ROOT = "src/lawvm/core"

_BANNED_BUILTINS = frozenset({"eval", "exec", "compile"})
_PICKLE_TOP_LEVEL = frozenset({"pickle", "cPickle", "dill", "cloudpickle"})


def scan_core_eval_pickle_hits(text: str, *, rel_path: str) -> list[str]:
    try:
        tree = ast.parse(text)
    except SyntaxError:  # pragma: no cover - defensive
        return []
    hits: list[str] = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                top = alias.name.split(".")[0]
                if top in _PICKLE_TOP_LEVEL:
                    hits.append(f"{rel_path}:{node.lineno} import {alias.name}")
        elif isinstance(node, ast.ImportFrom):
            mod = node.module or ""
            top = mod.split(".")[0]
            if top in _PICKLE_TOP_LEVEL:
                hits.append(f"{rel_path}:{node.lineno} from {mod}")
        elif isinstance(node, ast.Call) and isinstance(node.func, ast.Name):
            if node.func.id in _BANNED_BUILTINS:
                hits.append(f"{rel_path}:{node.lineno} {node.func.id}()")
    return hits


def scan_core_eval_pickle(repo_root: Path) -> list[str]:
    all_hits: list[str] = []
    core_root = repo_root / _SCAN_ROOT
    for path in sorted(core_root.rglob("*.py")):
        rel = str(path.relative_to(repo_root))
        all_hits.extend(
            scan_core_eval_pickle_hits(path.read_text(encoding="utf-8"), rel_path=rel)
        )
    return sorted(all_hits)


class TestCoreEvalPickleRatchet:
    def test_core_has_zero_eval_exec_compile_or_pickle(self) -> None:
        hits = scan_core_eval_pickle(_REPO_ROOT)
        if hits:
            pytest.fail(
                "\n[CORE EVAL/PICKLE] src/lawvm/core must not call eval/exec/compile "
                "or import pickle-family modules:\n"
                + "\n".join(f"  {h}" for h in hits)
            )


class TestCoreEvalPickleGuardLiveness:
    def test_eval_call_is_flagged(self) -> None:
        text = "def f():\n    eval('1')\n"
        hits = scan_core_eval_pickle_hits(text, rel_path="x.py")
        assert any("eval()" in h for h in hits)

    def test_pickle_import_is_flagged(self) -> None:
        text = "import pickle\n"
        hits = scan_core_eval_pickle_hits(text, rel_path="x.py")
        assert hits

    def test_clean_module_is_empty(self) -> None:
        text = "def f(x: int) -> int:\n    return x + 1\n"
        assert scan_core_eval_pickle_hits(text, rel_path="x.py") == []
