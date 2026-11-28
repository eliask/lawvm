"""Monotone ``Any`` / bare ``object`` and ``cast()`` budget ratchet for core.

Counts inventory features ``typing_any_or_object`` and ``cast`` under
``src/lawvm/core`` via ``scripts/inventory_python_language_features.py``.
The committed baseline is hard zero for both features; every Core boundary
must remain there. The six deliberately witnessed local projection ingress
adapters remain in the raw inventory and are reconciled by exact
path/symbol/kind/fingerprint identity and explicit multiplicity from the public
typed-carrier registry.
No module-wide or count-based exemption exists.

Baseline: ``tests/data/core_typing_budget_ratchet_baseline.json``.
"""

import ast
import functools
import json
from collections import Counter
from pathlib import Path
from typing import TypedDict

import pytest

from scripts.inventory_python_language_features import (
    core_budget_baseline_payload,
    scan_core_feature_budget,
)
from tests.typed_projection_exception_account import (
    ProjectionExceptionIdentity,
    count_unowned_projection_identities,
    load_local_projection_identities,
    select_local_projection_identities,
    stable_carrier_fingerprint,
)

# One worker owns this module so its cached live-tree scan runs once.
pytestmark = pytest.mark.xdist_group("test_core_typing_budget_ratchet")

_REPO_ROOT = Path(__file__).resolve().parents[1]
_BASELINE_PATH = "tests/data/core_typing_budget_ratchet_baseline.json"
_FEATURE_SPECS: tuple[tuple[str, str, str], ...] = (
    ("typing_any_or_object", "typing_any_or_object_counts", "total_typing_any_or_object"),
    ("cast", "cast_counts", "total_cast"),
)


class _TypingHit(TypedDict):
    file: str
    symbol: str
    kind: str
    fingerprint: str


def _typing_any_or_object_hits(
    relative_path: str, source: str
) -> tuple[_TypingHit, ...]:
    """Return stable lexical identities for the typing-budget feature."""

    tree = ast.parse(source)
    hits: list[_TypingHit] = []
    symbol_stack: list[str] = []

    def record(annotation: ast.expr | None, *, role: str) -> None:
        if annotation is None:
            return
        names = {
            item.id for item in ast.walk(annotation) if isinstance(item, ast.Name)
        }
        if not names & {"Any", "object"}:
            return
        kind = "bare_object" if "object" in names else "Any"
        symbol = ".".join(symbol_stack) or "<module>"
        hits.append(
            {
                "file": relative_path,
                "symbol": symbol,
                "kind": kind,
                "fingerprint": stable_carrier_fingerprint(kind, role, annotation),
            }
        )

    class Visitor(ast.NodeVisitor):
        def visit_ClassDef(self, node: ast.ClassDef) -> None:
            symbol_stack.append(node.name)
            self.generic_visit(node)
            symbol_stack.pop()

        def visit_FunctionDef(self, node: ast.FunctionDef) -> None:
            symbol_stack.append(node.name)
            for argument in (
                *node.args.posonlyargs,
                *node.args.args,
                *node.args.kwonlyargs,
            ):
                record(argument.annotation, role=f"param:{argument.arg}")
            if node.args.vararg:
                record(node.args.vararg.annotation, role=f"param:{node.args.vararg.arg}")
            if node.args.kwarg:
                record(node.args.kwarg.annotation, role=f"param:{node.args.kwarg.arg}")
            record(node.returns, role="return")
            self.generic_visit(node)
            symbol_stack.pop()

        def visit_AsyncFunctionDef(self, node: ast.AsyncFunctionDef) -> None:
            symbol_stack.append(node.name)
            for argument in (
                *node.args.posonlyargs,
                *node.args.args,
                *node.args.kwonlyargs,
            ):
                record(argument.annotation, role=f"param:{argument.arg}")
            if node.args.vararg:
                record(node.args.vararg.annotation, role=f"param:{node.args.vararg.arg}")
            if node.args.kwarg:
                record(node.args.kwarg.annotation, role=f"param:{node.args.kwarg.arg}")
            record(node.returns, role="return")
            self.generic_visit(node)
            symbol_stack.pop()

        def visit_AnnAssign(self, node: ast.AnnAssign) -> None:
            target = node.target.id if isinstance(node.target, ast.Name) else "annassign"
            record(node.annotation, role=f"field:{target}")
            self.generic_visit(node)

        def visit_ImportFrom(self, node: ast.ImportFrom) -> None:
            for alias in node.names:
                if alias.name in {"Any", "object"}:
                    record(
                        ast.Name(id=alias.name, ctx=ast.Load()),
                        role=f"import:{alias.name}",
                    )

    Visitor().visit(tree)
    return tuple(hits)


@functools.cache
def _live_budget() -> dict[str, dict[str, int]]:
    """Live-tree feature budget, computed once per module and only read."""
    return scan_core_feature_budget(_REPO_ROOT)


def _reconciled_typing_any_or_object_counts() -> dict[str, int]:
    """Apply only the registry's six exact adapter identities to raw counts."""

    current = _live_budget()["typing_any_or_object"]
    reconciled = dict(current)
    relative_path = "src/lawvm/core/projection_rows.py"
    raw_hits = _typing_any_or_object_hits(
        relative_path,
        (_REPO_ROOT / relative_path).read_text(encoding="utf-8"),
    )
    approved = load_local_projection_identities(_REPO_ROOT)
    observed_identities = tuple(
        ProjectionExceptionIdentity(
            str(hit["file"]),
            str(hit["symbol"]),
            str(hit["kind"]),
            str(hit["fingerprint"]),
        )
        for hit in raw_hits
    )
    assert approved <= Counter(observed_identities)
    assert len(raw_hits) == current.get(relative_path, 0)
    matched = len(observed_identities) - count_unowned_projection_identities(
        observed_identities, approved
    )
    reconciled_count = len(raw_hits) - matched
    if reconciled_count:
        reconciled[relative_path] = reconciled_count
    else:
        reconciled.pop(relative_path, None)
    return reconciled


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


@functools.cache
def _current_counts() -> dict[str, dict[str, int]]:
    counts = dict(_live_budget())
    counts["typing_any_or_object"] = _reconciled_typing_any_or_object_counts()
    return counts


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
    def test_projection_exception_is_exact_and_registry_owned(self) -> None:
        relative_path = "src/lawvm/core/projection_rows.py"
        raw_hits = _typing_any_or_object_hits(
            relative_path,
            """
def require_string_tuple(value: object, extra: object) -> None:
    return None

def _unregistered_projection_helper(value: object) -> None:
    return None
""",
        )
        assert len(raw_hits) == 3
        identities = tuple(
            ProjectionExceptionIdentity(
                str(hit["file"]),
                str(hit["symbol"]),
                str(hit["kind"]),
                str(hit["fingerprint"]),
            )
            for hit in raw_hits
        )
        approved = load_local_projection_identities(_REPO_ROOT)
        assert len(identities) - count_unowned_projection_identities(identities, approved) == 1
        assert count_unowned_projection_identities(identities, approved) == 2

        added = approved.copy()
        added[
            ProjectionExceptionIdentity(
                relative_path,
                "_unregistered_projection_helper",
                "bare_object",
                str(identities[2].fingerprint),
            )
        ] += 1
        assert count_unowned_projection_identities(identities, added) == 1

        removed = approved.copy()
        del removed[
            ProjectionExceptionIdentity(
                relative_path,
                "require_string_tuple",
                "bare_object",
                str(identities[0].fingerprint),
            )
        ]
        assert count_unowned_projection_identities(identities, removed) == 3

        payload = json.loads(
            (
                _REPO_ROOT
                / "tests/data/typed_carrier_boundary_approved_adapters.json"
            ).read_text(encoding="utf-8")
        )
        assert isinstance(payload, dict)
        rows = payload.get("rows")
        assert isinstance(rows, list)
        category_changed = dict(payload)
        category_changed["rows"] = [
            {
                **row,
                "category": "unrelated_projection_json",
            }
            if isinstance(row, dict)
            and row.get("file") == relative_path
            and row.get("symbol") == "require_string_tuple"
            else row
            for row in rows
        ]
        changed = select_local_projection_identities(category_changed)
        assert count_unowned_projection_identities(identities, changed) == 3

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
    reconciled = _reconciled_typing_any_or_object_counts()
    payload["typing_any_or_object_counts"] = reconciled
    payload["total_typing_any_or_object"] = sum(reconciled.values())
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
