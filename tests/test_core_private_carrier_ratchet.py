"""Monotone untyped-carrier ratchet for ALL core functions (ladder step 3).

Stricter than FW-09 (``tests/test_typed_carrier_boundary_ratchet.py``), which
scans PUBLIC functions in ``src/lawvm/{core,finland}`` only. This gate scans
every ``FunctionDef`` / ``AsyncFunctionDef`` in ``src/lawvm/core`` — including
``_private`` helpers — and bans NEW:

  * ``dict[str, object]`` / ``dict[str, Any]`` param or return annotations
  * bare ``object`` param or return annotations
  * fixed ``tuple[...]`` return annotations with arity > 2

Committed baseline: ``tests/data/core_private_carrier_ratchet_baseline.json``.
Counts may only fall.
"""
from __future__ import annotations

import ast
import json
from pathlib import Path
from typing import TypedDict

import pytest

_REPO_ROOT = Path(__file__).resolve().parents[1]
_BASELINE_PATH = "tests/data/core_private_carrier_ratchet_baseline.json"
_SCAN_ROOT = "src/lawvm/core"


class _CarrierScan(TypedDict):
    counts: dict[str, int]
    hits: list[dict[str, object]]
    parse_error: bool


def _ann_carrier_kind(node: ast.expr | None) -> str | None:
    if node is None:
        return None
    if isinstance(node, ast.Name) and node.id == "object":
        return "bare_object"
    if isinstance(node, ast.Subscript):
        base = node.value
        base_id = base.id if isinstance(base, ast.Name) else None
        if base_id in ("dict", "Dict"):
            sl = node.slice
            elts = sl.elts if isinstance(sl, ast.Tuple) else []
            if len(elts) == 2 and isinstance(elts[0], ast.Name) and elts[0].id == "str":
                val = elts[1]
                if isinstance(val, ast.Name) and val.id == "object":
                    return "dict_str_object"
                if isinstance(val, ast.Name) and val.id == "Any":
                    return "dict_str_any"
                if isinstance(val, ast.Attribute) and val.attr == "Any":
                    return "dict_str_any"
    return None


def _return_tuple_arity_gt2(node: ast.expr | None) -> bool:
    if not isinstance(node, ast.Subscript):
        return False
    base = node.value
    if not (isinstance(base, ast.Name) and base.id in ("tuple", "Tuple")):
        return False
    sl = node.slice
    if not isinstance(sl, ast.Tuple):
        return False
    elts = sl.elts
    if any(isinstance(e, ast.Constant) and e.value is Ellipsis for e in elts):
        return False
    return len(elts) > 2


class _CorePrivateCarrierVisitor(ast.NodeVisitor):
    """Counts untyped-carrier offenders in every function (public and private)."""

    def __init__(self) -> None:
        self.counts: dict[str, int] = {
            "bare_object": 0,
            "dict_str_object": 0,
            "dict_str_any": 0,
            "tuple_return_gt2": 0,
        }
        self.hits: list[dict[str, object]] = []

    def _visit_func(self, node: ast.FunctionDef | ast.AsyncFunctionDef) -> None:
        a = node.args
        params = list(a.args) + list(a.posonlyargs) + list(a.kwonlyargs)
        if a.vararg:
            params.append(a.vararg)
        if a.kwarg:
            params.append(a.kwarg)
        for p in params:
            kind = _ann_carrier_kind(p.annotation)
            if kind is not None:
                self.counts[kind] += 1
                self.hits.append({"fn": node.name, "line": node.lineno, "kind": kind})
        rk = _ann_carrier_kind(node.returns)
        if rk is not None:
            self.counts[rk] += 1
            self.hits.append({"fn": node.name, "line": node.lineno, "kind": rk})
        if _return_tuple_arity_gt2(node.returns):
            self.counts["tuple_return_gt2"] += 1
            self.hits.append(
                {"fn": node.name, "line": node.lineno, "kind": "tuple_return_gt2"}
            )

    def visit_FunctionDef(self, node: ast.FunctionDef) -> None:
        self._visit_func(node)
        self.generic_visit(node)

    def visit_AsyncFunctionDef(self, node: ast.AsyncFunctionDef) -> None:
        self._visit_func(node)
        self.generic_visit(node)


def scan_core_private_carrier_source(text: str) -> _CarrierScan:
    try:
        tree = ast.parse(text)
    except SyntaxError:  # pragma: no cover - defensive
        return {"counts": {}, "hits": [], "parse_error": True}
    v = _CorePrivateCarrierVisitor()
    v.visit(tree)
    return {"counts": dict(v.counts), "hits": v.hits, "parse_error": False}


def scan_core_private_carriers(repo_root: Path) -> dict[str, int]:
    """Per-file TOTAL untyped-carrier count under ``src/lawvm/core``."""
    per_file: dict[str, int] = {}
    core_root = repo_root / _SCAN_ROOT
    for path in sorted(core_root.rglob("*.py")):
        res = scan_core_private_carrier_source(path.read_text(encoding="utf-8"))
        total = sum(res["counts"].values())
        if total:
            per_file[str(path.relative_to(repo_root))] = total
    return per_file


def _load_baseline() -> dict[str, object]:
    path = _REPO_ROOT / _BASELINE_PATH
    assert path.exists(), (
        f"Missing core private-carrier baseline at {path}. Generate with "
        "`uv run python tests/test_core_private_carrier_ratchet.py --update-baseline`."
    )
    return json.loads(path.read_text(encoding="utf-8"))


def _baseline_counts(baseline: dict[str, object]) -> dict[str, int]:
    counts = baseline["untyped_carrier_counts"]
    assert isinstance(counts, dict)
    return {str(k): int(v) for k, v in counts.items() if isinstance(v, int)}


def _baseline_total(baseline: dict[str, object]) -> int:
    total = baseline["total_untyped_carriers"]
    assert isinstance(total, int)
    return total


class TestCorePrivateCarrierRatchet:
    def test_no_new_untyped_carrier_in_core(self) -> None:
        baseline = _load_baseline()
        allowed = _baseline_counts(baseline)
        current = scan_core_private_carriers(_REPO_ROOT)
        increases = [
            f"  {rel}: {count} untyped-carrier signature(s) (baseline {allowed.get(rel, 0)})"
            for rel, count in sorted(current.items())
            if count > allowed.get(rel, 0)
        ]
        if increases:
            pytest.fail(
                "\n[CORE PRIVATE CARRIER] NEW untyped carrier in src/lawvm/core "
                "(all functions, including private):\n"
                + "\n".join(increases)
                + "\n\nIntroduce a named carrier type instead of "
                "dict[str,object]/dict[str,Any]/bare object/tuple>2."
            )

    def test_ratchet_only_tightens(self) -> None:
        baseline = _load_baseline()
        allowed = _baseline_counts(baseline)
        current = scan_core_private_carriers(_REPO_ROOT)
        decreases = [
            f"  {rel}: now {current.get(rel, 0)} (baseline {a})"
            for rel, a in sorted(allowed.items())
            if current.get(rel, 0) < a
        ]
        if decreases:
            pytest.fail(
                "\n[CORE PRIVATE CARRIER] Count DROPPED — lower the baseline:\n"
                + "\n".join(decreases)
                + "\n\n  uv run python tests/test_core_private_carrier_ratchet.py "
                "--update-baseline"
            )

    def test_total_is_consistent_upper_bound(self) -> None:
        baseline = _load_baseline()
        allowed = _baseline_counts(baseline)
        current = scan_core_private_carriers(_REPO_ROOT)
        total = _baseline_total(baseline)
        assert total == sum(allowed.values())
        assert sum(current.values()) <= total

    def test_scan_is_not_blind(self) -> None:
        result = scan_core_private_carrier_source(
            "def _private(x: dict[str, object]) -> None:\n    return None\n"
        )
        assert sum(result["counts"].values()) > 0


class TestCorePrivateCarrierTripProof:
    def test_injected_private_carrier_exceeds_baseline(self) -> None:
        baseline = _load_baseline()
        allowed = _baseline_counts(baseline)
        rel = "src/lawvm/core/coverage.py"
        clean = (_REPO_ROOT / rel).read_text(encoding="utf-8")
        injected = (
            clean
            + "\n\ndef _ratchet_trip(x: dict[str, object]) -> None:\n"
            + "    return None\n"
        )
        res = scan_core_private_carrier_source(injected)
        assert sum(res["counts"].values()) > allowed.get(rel, 0)

    def test_clean_tree_is_at_or_below_baseline(self) -> None:
        baseline = _load_baseline()
        allowed = _baseline_counts(baseline)
        current = scan_core_private_carriers(_REPO_ROOT)
        over = {rel: c for rel, c in current.items() if c > allowed.get(rel, 0)}
        assert not over


class TestCorePrivateCarrierGuardLiveness:
    def test_private_fn_is_scanned(self) -> None:
        res = scan_core_private_carrier_source(
            "def _hidden(x: dict[str, object]) -> None: ...\n"
        )
        assert res["counts"]["dict_str_object"] == 1

    def test_tuple_return_arity_two_is_clean(self) -> None:
        res = scan_core_private_carrier_source(
            "def f() -> tuple[int, str]: ...\n"
        )
        assert sum(res["counts"].values()) == 0


def _update_baseline() -> None:
    per_file = scan_core_private_carriers(_REPO_ROOT)
    payload = {
        "_doc": (
            "Monotone core private+public untyped-carrier ratchet (ladder step 3). "
            "Counts untyped signature carriers in ALL functions under "
            "src/lawvm/core. Per-file counts may only FALL. Regenerate: "
            "uv run python tests/test_core_private_carrier_ratchet.py "
            "--update-baseline"
        ),
        "untyped_carrier_counts": per_file,
        "total_untyped_carriers": sum(per_file.values()),
    }
    out = _REPO_ROOT / _BASELINE_PATH
    out.write_text(json.dumps(payload, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    print(f"wrote {out} (total {payload['total_untyped_carriers']})")


if __name__ == "__main__":
    import sys

    if "--update-baseline" in sys.argv:
        _update_baseline()
    else:
        print(json.dumps(scan_core_private_carriers(_REPO_ROOT), indent=2))
