"""Core reflection ratchet — zero forbidden dynamic attribute access in core.

Enforces AGENTS.md §1.9 typed carriers over dynamic shape: ``src/lawvm/core``
must not use reflection to reach around typed carriers at runtime. Mirrors the
``tests/test_typed_carrier_boundary_ratchet.py`` / ``tests/test_fail_loud_ratchet.py``
shape: a hard-zero goal test plus an optional monotone per-file baseline
(``tests/data/core_reflection_ratchet_baseline.json``) that may only fall while
the tree burns down residual sites.

Forbidden (must reach zero):
  * Calls: ``getattr``, ``hasattr``, ``setattr``, ``delattr``, ``vars`` as a
    bare name or ``builtins.<name>`` call
  * ``def __getattr__`` / ``def __getattribute__`` / ``def __delattr__`` on
    classes or modules
  * Attribute reads of ``__dict__``, ``__dataclass_fields__``, ``__match_args__``
  * ``object.__getattribute__`` / ``object.__getattr__`` / ``object.__delattr__``
    calls

Allowed:
  * ``object.__setattr__(...)`` at the reflection-scanner layer (construction
    discipline for that call is owned by
    ``tests/test_object_setattr_discipline.py`` / PY-100)
  * The forbidden tokens appearing only in comments or string literals
"""
import ast
import functools
import json
from pathlib import Path
from typing import TypedDict

import pytest

# One worker owns this module so its cached live-tree scan runs once.
pytestmark = pytest.mark.xdist_group("test_core_reflection_ratchet")

_REPO_ROOT = Path(__file__).resolve().parents[1]
_BASELINE_PATH = "tests/data/core_reflection_ratchet_baseline.json"
_SCAN_ROOT = "src/lawvm/core"

_REFLECTION_CALLS = frozenset({"getattr", "hasattr", "setattr", "delattr", "vars"})
_DUUNDER_METHODS = frozenset({"__getattr__", "__getattribute__", "__delattr__"})
_FORBIDDEN_ATTRS = frozenset({"__dict__", "__dataclass_fields__", "__match_args__"})
_OBJECT_FORBIDDEN_ATTRS = frozenset({"__getattribute__", "__getattr__", "__delattr__"})

class ReflectionHit(TypedDict):
    file: str
    line: int
    kind: str


def _reflection_call_kind(func: ast.expr) -> str | None:
    if isinstance(func, ast.Name) and func.id in _REFLECTION_CALLS:
        return f"{func.id}_call"
    if (
        isinstance(func, ast.Attribute)
        and isinstance(func.value, ast.Name)
        and func.value.id == "builtins"
        and func.attr in _REFLECTION_CALLS
    ):
        return f"{func.attr}_call"
    if (
        isinstance(func, ast.Attribute)
        and isinstance(func.value, ast.Name)
        and func.value.id == "object"
        and func.attr in _OBJECT_FORBIDDEN_ATTRS
    ):
        return f"object_{func.attr}_call"
    return None


def scan_core_reflection_source(text: str, *, rel_path: str = "<synthetic>") -> list[ReflectionHit]:
    try:
        tree = ast.parse(text)
    except SyntaxError:  # pragma: no cover - defensive
        return []
    hits: list[ReflectionHit] = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Call):
            kind = _reflection_call_kind(node.func)
            if kind is not None:
                hits.append({"file": rel_path, "line": node.lineno, "kind": kind})
        elif isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            if node.name in _DUUNDER_METHODS:
                hits.append(
                    {
                        "file": rel_path,
                        "line": node.lineno,
                        "kind": f"{node.name}_def",
                    }
                )
        elif isinstance(node, ast.Attribute) and node.attr in _FORBIDDEN_ATTRS:
            hits.append(
                {
                    "file": rel_path,
                    "line": node.lineno,
                    "kind": f"{node.attr}_read",
                }
            )
    return hits


def scan_core_reflection(repo_root: Path) -> list[ReflectionHit]:
    hits: list[ReflectionHit] = []
    root = repo_root / _SCAN_ROOT
    for path in sorted(root.rglob("*.py")):
        rel = str(path.relative_to(repo_root))
        hits.extend(
            scan_core_reflection_source(path.read_text(encoding="utf-8"), rel_path=rel)
        )
    return hits


@functools.cache
def _live_hits() -> list[ReflectionHit]:
    """Live-tree scan, computed once per module and only read by tests."""
    return scan_core_reflection(_REPO_ROOT)


def _per_file_counts(hits: list[ReflectionHit]) -> dict[str, int]:
    counts: dict[str, int] = {}
    for hit in hits:
        counts[hit["file"]] = counts.get(hit["file"], 0) + 1
    return counts


def _load_baseline() -> dict[str, object]:
    path = _REPO_ROOT / _BASELINE_PATH
    assert path.exists(), (
        f"Missing core reflection ratchet baseline at {path}. Generate it with "
        "`uv run python tests/test_core_reflection_ratchet.py --update-baseline`."
    )
    data: dict[str, object] = json.loads(path.read_text(encoding="utf-8"))
    return data


def _as_int(value: object) -> int:
    assert isinstance(value, int)
    return value


def _baseline_counts(baseline: dict[str, object]) -> dict[str, int]:
    counts = baseline["reflection_counts"]
    assert isinstance(counts, dict)
    return {str(k): _as_int(v) for k, v in counts.items()}


def _baseline_total(baseline: dict[str, object]) -> int:
    return _as_int(baseline["total_reflection_hits"])


# ---------------------------------------------------------------------------
# Hard-zero goal + monotone baseline ratchet
# ---------------------------------------------------------------------------


class TestCoreReflectionRatchet:
    def test_core_has_zero_forbidden_reflection(self) -> None:
        """Hard-zero goal — active only once baseline debt is fully burned down."""
        baseline = _load_baseline()
        if _baseline_total(baseline) > 0:
            pytest.skip(
                "Residual reflection debt is frozen in the baseline ratchet; "
                "hard-zero activates when total_reflection_hits reaches 0."
            )
        hits = _live_hits()
        if hits:
            lines = [
                f"  {hit['file']}:{hit['line']}  {hit['kind']}"
                for hit in sorted(hits, key=lambda h: (h["file"], h["line"], h["kind"]))
            ]
            pytest.fail(
                "\n[CORE REFLECTION RATCHET] Forbidden reflection in core "
                f"({len(hits)} hit(s)):\n"
                + "\n".join(lines)
                + "\n\nCore must use typed carriers and explicit field access, not "
                "runtime reflection (AGENTS.md §1.9). Replace getattr/hasattr/"
                "__getattr__/__dataclass_fields__ reads with named carriers or "
                "dataclass field metadata imported at module scope."
            )

    def test_no_new_reflection_hits(self) -> None:
        baseline = _load_baseline()
        allowed = _baseline_counts(baseline)
        current = _per_file_counts(_live_hits())
        increases = [
            f"  {rel}: {count} reflection hit(s) (baseline {allowed.get(rel, 0)})"
            for rel, count in sorted(current.items())
            if count > allowed.get(rel, 0)
        ]
        if increases:
            pytest.fail(
                "\n[CORE REFLECTION RATCHET] NEW forbidden reflection site(s):\n"
                + "\n".join(increases)
                + "\n\nIntroduce typed field access instead of dynamic reflection."
            )

    def test_ratchet_only_tightens(self) -> None:
        baseline = _load_baseline()
        allowed = _baseline_counts(baseline)
        current = _per_file_counts(_live_hits())
        decreases = [
            f"  {rel}: now {current.get(rel, 0)} (baseline {allowed_count})"
            for rel, allowed_count in sorted(allowed.items())
            if current.get(rel, 0) < allowed_count
        ]
        if decreases:
            pytest.fail(
                "\n[CORE REFLECTION RATCHET] A reflection count DROPPED — lower "
                "the baseline to lock the gain in:\n"
                + "\n".join(decreases)
                + "\n\n  uv run python tests/test_core_reflection_ratchet.py "
                "--update-baseline\n(the baseline is a one-way ratchet)."
            )

    def test_total_is_consistent_upper_bound(self) -> None:
        baseline = _load_baseline()
        allowed = _baseline_counts(baseline)
        current = _per_file_counts(_live_hits())
        total = _baseline_total(baseline)
        assert total == sum(allowed.values())
        assert sum(current.values()) <= total
        if total == 0:
            assert current == {}


# ---------------------------------------------------------------------------
# Guard-liveness: synthetic sources through the real scanner.
# ---------------------------------------------------------------------------


class TestCoreReflectionGuardLiveness:
    _F = "src/lawvm/core/x.py"

    def test_getattr_call_is_flagged(self) -> None:
        hits = scan_core_reflection_source(
            "def f(o):\n    return getattr(o, 'x')\n",
            rel_path=self._F,
        )
        assert any(hit["kind"] == "getattr_call" for hit in hits)

    def test_hasattr_call_is_flagged(self) -> None:
        hits = scan_core_reflection_source(
            "def f(o):\n    return hasattr(o, 'x')\n",
            rel_path=self._F,
        )
        assert any(hit["kind"] == "hasattr_call" for hit in hits)

    def test_dunder_getattr_def_is_flagged(self) -> None:
        hits = scan_core_reflection_source(
            "class C:\n    def __getattr__(self, name):\n        raise AttributeError\n",
            rel_path=self._F,
        )
        assert any(hit["kind"] == "__getattr___def" for hit in hits)

    def test_dataclass_fields_read_is_flagged(self) -> None:
        hits = scan_core_reflection_source(
            "def f(rec):\n    return rec.__dataclass_fields__\n",
            rel_path=self._F,
        )
        assert any(hit["kind"] == "__dataclass_fields___read" for hit in hits)

    def test_object_setattr_is_allowed(self) -> None:
        hits = scan_core_reflection_source(
            "class C:\n"
            "    def __post_init__(self):\n"
            "        object.__setattr__(self, 'x', 1)\n",
            rel_path=self._F,
        )
        assert hits == []

    def test_getattr_in_comment_is_allowed(self) -> None:
        hits = scan_core_reflection_source(
            "# getattr(o, 'x') is forbidden in production code\n"
            "def f(o):\n    return o.x\n",
            rel_path=self._F,
        )
        assert hits == []

    def test_getattr_in_docstring_is_allowed(self) -> None:
        hits = scan_core_reflection_source(
            'def f(o):\n    """Do not use getattr(o, \'x\') here."""\n    return o.x\n',
            rel_path=self._F,
        )
        assert hits == []

    def test_hasattr_in_string_literal_is_allowed(self) -> None:
        hits = scan_core_reflection_source(
            "msg = 'hasattr(o, \\'x\\') is forbidden in production code'\n",
            rel_path=self._F,
        )
        assert hits == []

    def test_builtins_getattr_call_is_flagged(self) -> None:
        hits = scan_core_reflection_source(
            "def f(o):\n    return builtins.getattr(o, 'x')\n",
            rel_path=self._F,
        )
        assert any(hit["kind"] == "getattr_call" for hit in hits)

    def test_object_getattribute_call_is_flagged(self) -> None:
        hits = scan_core_reflection_source(
            "def f(o):\n    return object.__getattribute__(o, 'x')\n",
            rel_path=self._F,
        )
        assert any(hit["kind"] == "object___getattribute___call" for hit in hits)


# ---------------------------------------------------------------------------
# Baseline regeneration entry point.
# ---------------------------------------------------------------------------


def _update_baseline() -> None:
    per_file = _per_file_counts(scan_core_reflection(_REPO_ROOT))
    payload = {
        "_doc": (
            "Core reflection ratchet baseline. Per-file forbidden reflection hit "
            "counts in src/lawvm/core; may only fall. Regenerate: uv run python "
            "tests/test_core_reflection_ratchet.py --update-baseline"
        ),
        "reflection_counts": per_file,
        "total_reflection_hits": sum(per_file.values()),
    }
    out = _REPO_ROOT / _BASELINE_PATH
    out.write_text(json.dumps(payload, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    print(f"wrote {out} (total {payload['total_reflection_hits']})")


if __name__ == "__main__":
    import sys

    if "--update-baseline" in sys.argv:
        _update_baseline()
    else:
        hits = scan_core_reflection(_REPO_ROOT)
        print(json.dumps({"total": len(hits), "per_file": _per_file_counts(hits)}, indent=2))
