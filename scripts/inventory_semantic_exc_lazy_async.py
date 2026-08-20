#!/usr/bin/env python3
"""Generated semantic-profile exception, lazy, and async inventory (PY-EXC/LAZY/ASYNC).

Scans semantic-profile modules (day-one scope: ``src/lawvm/core/**``) for
PY-400–PY-404, PY-204/205, and PY-603 patterns listed in
``notes/LAWVM_PYTHON_ENFORCEMENT_SPEC.md`` §4.5 / §4.5a and
``notes/LAWVM_PYTHON_LANGUAGE_AND_EXECUTION_STANDARD.md`` §3.5–§3.9 / §3.11.

Joins ``scripts/inventory_python_profile_assignment.py`` so only modules assigned
``primary_profile == "semantic"`` are in scope. Does not claim a full effect-audit
harness; AST + bounded source-line inventory only.
"""

from __future__ import annotations

import argparse
import ast
import json
import sys
from collections import Counter
from dataclasses import asdict, dataclass
from pathlib import Path

_REPO_ROOT = Path(__file__).resolve().parents[1]

SCHEMA_ID = "lawvm.semantic_exc_lazy_async"
SCHEMA_VERSION = 1

BASELINE_PATH = Path("tests/data/semantic_exc_lazy_async_baseline.json")

SCAN_ROOTS = ("src/lawvm/core",)

# Bankable hit kinds (shrink-only baseline).
BANKABLE_KINDS = frozenset(
    {
        "exc_broad_handler",
        "exc_production_assert",
        "lazy_public_generator",
        "lazy_private_generator",
        "lazy_contextmanager_yield",
    }
)

# Any hit of these kinds fails the gate immediately — not bankable.
_HARD_ZERO_HIT_KINDS = frozenset(
    {
        "exc_bare_except",
        "exc_contextlib_suppress",
        "exc_exception_group",
        "exc_except_star",
        "exc_except_star_broad",
        "exc_finally_control_flow",
        "async_def",
        "async_await",
        "async_for",
        "async_with",
        "async_create_task",
        "async_ensure_future",
    }
)

KNOWN_KINDS = BANKABLE_KINDS | _HARD_ZERO_HIT_KINDS

_HARD_ZERO_RESIDUAL_KINDS = frozenset({"parse_failure", "unknown_kind"})

_CONTEXTMANAGER_DECORATORS = frozenset({"contextmanager", "asynccontextmanager"})

_BROAD_EXCEPT_TYPES = frozenset({"Exception", "BaseException"})


@dataclass(frozen=True, slots=True)
class PatternHit:
    path: str
    module: str
    line: int
    kind: str
    label: str
    snippet: str = ""

    @property
    def site_key(self) -> str:
        return f"{self.path}:{self.line}:{self.kind}:{self.label}"


@dataclass(frozen=True, slots=True)
class PatternResidual:
    kind: str
    module: str
    detail: str
    path: str = ""


class ExcLazyAsyncError(RuntimeError):
    """Raised when the exception/lazy/async gate fails."""


def _ensure_repo_import_path(repo_root: Path) -> None:
    root_text = str(repo_root.resolve())
    if root_text not in sys.path:
        sys.path.insert(0, root_text)


def _path_to_module(path: Path, src_root: Path) -> str:
    rel = path.relative_to(src_root).with_suffix("")
    parts = list(rel.parts)
    if parts and parts[-1] == "__init__":
        parts = parts[:-1]
    return ".".join(parts)


def _snippet(source_lines: list[str], lineno: int) -> str:
    if 1 <= lineno <= len(source_lines):
        return source_lines[lineno - 1].strip()[:240]
    return ""


def _line_text(source_lines: list[str], lineno: int) -> str:
    if 1 <= lineno <= len(source_lines):
        return source_lines[lineno - 1]
    return ""


def _type_label(node: ast.expr | None) -> str:
    if node is None:
        return "bare"
    if isinstance(node, ast.Name):
        return node.id
    if isinstance(node, ast.Attribute):
        prefix = _type_label(node.value)
        return f"{prefix}.{node.attr}" if prefix else node.attr
    if isinstance(node, ast.Tuple):
        return ",".join(_type_label(item) for item in node.elts)
    return ast.unparse(node)


def _call_name(func: ast.AST) -> str:
    if isinstance(func, ast.Name):
        return func.id
    if isinstance(func, ast.Attribute):
        owner = _call_name(func.value)
        return f"{owner}.{func.attr}" if owner else func.attr
    return ""


def _short_call_name(func: ast.AST) -> str:
    name = _call_name(func)
    if "." in name:
        return name.rsplit(".", 1)[-1]
    return name


def _is_broad_except_type(node: ast.expr | None) -> bool:
    if node is None:
        return False
    label = _type_label(node)
    if label in _BROAD_EXCEPT_TYPES:
        return True
    return label.endswith(".Exception") or label.endswith(".BaseException")


def _is_except_star_line(line: str) -> bool:
    stripped = line.lstrip()
    return stripped.startswith("except*") or stripped.startswith("except *")


def _is_assert_never_test(node: ast.expr) -> bool:
    if isinstance(node, ast.Call):
        func = node.func
        if isinstance(func, ast.Name) and func.id == "assert_never":
            return True
        if isinstance(func, ast.Attribute) and func.attr == "assert_never":
            return True
    return False


def _is_contextmanager_function(node: ast.FunctionDef | ast.AsyncFunctionDef) -> bool:
    for decorator in node.decorator_list:
        if isinstance(decorator, ast.Name):
            if decorator.id in _CONTEXTMANAGER_DECORATORS:
                return True
        elif isinstance(decorator, ast.Attribute):
            if decorator.attr in _CONTEXTMANAGER_DECORATORS:
                return True
        elif isinstance(decorator, ast.Call):
            callee = decorator.func
            if isinstance(callee, ast.Name) and callee.id in _CONTEXTMANAGER_DECORATORS:
                return True
            if isinstance(callee, ast.Attribute) and callee.attr in _CONTEXTMANAGER_DECORATORS:
                return True
    return False


def _function_has_yield(node: ast.FunctionDef | ast.AsyncFunctionDef) -> bool:
    for inner in ast.walk(node):
        if isinstance(inner, (ast.Yield, ast.YieldFrom)):
            return True
    return False


def _finally_has_control_flow(finalbody: list[ast.stmt]) -> tuple[str, int] | None:
    for stmt in finalbody:
        for inner in ast.walk(stmt):
            if isinstance(inner, ast.Return):
                return "return", inner.lineno
            if isinstance(inner, ast.Break):
                return "break", inner.lineno
            if isinstance(inner, ast.Continue):
                return "continue", inner.lineno
    return None


class _PatternVisitor(ast.NodeVisitor):
    def __init__(
        self,
        *,
        rel_path: str,
        module: str,
        source_lines: list[str],
    ) -> None:
        self.rel_path = rel_path
        self.module = module
        self.source_lines = source_lines
        self.hits: list[PatternHit] = []
        self._seen: set[tuple[int, str, str]] = set()

    def _record(self, kind: str, label: str, node: ast.AST) -> None:
        lineno = getattr(node, "lineno", 0)
        key = (lineno, kind, label)
        if key in self._seen:
            return
        self._seen.add(key)
        self.hits.append(
            PatternHit(
                path=self.rel_path,
                module=self.module,
                line=lineno,
                kind=kind,
                label=label,
                snippet=_snippet(self.source_lines, lineno),
            )
        )

    def visit_Assert(self, node: ast.Assert) -> None:
        if not _is_assert_never_test(node.test):
            self._record("exc_production_assert", "assert", node)
        self.generic_visit(node)

    def visit_ExceptHandler(self, node: ast.ExceptHandler) -> None:
        line = _line_text(self.source_lines, node.lineno)
        is_except_star = _is_except_star_line(line)
        if node.type is None:
            if is_except_star:
                self._record("exc_except_star", "bare", node)
            else:
                self._record("exc_bare_except", "bare", node)
        elif is_except_star:
            type_label = _type_label(node.type)
            self._record("exc_except_star", type_label, node)
            if _is_broad_except_type(node.type):
                self._record("exc_except_star_broad", type_label, node)
        elif _is_broad_except_type(node.type):
            self._record("exc_broad_handler", _type_label(node.type), node)
        self.generic_visit(node)

    def visit_Try(self, node: ast.Try) -> None:
        if node.finalbody:
            control = _finally_has_control_flow(node.finalbody)
            if control is not None:
                kind, lineno = control
                self._record("exc_finally_control_flow", kind, node)
        self.generic_visit(node)

    def visit_Call(self, node: ast.Call) -> None:
        short = _short_call_name(node.func)
        full = _call_name(node.func)
        if short == "suppress" and full.endswith(".suppress"):
            self._record("exc_contextlib_suppress", full or "suppress", node)
        if short == "ExceptionGroup" or full.endswith(".ExceptionGroup"):
            self._record("exc_exception_group", full or "ExceptionGroup", node)
        if short == "create_task" or full.endswith(".create_task"):
            self._record("async_create_task", full or "create_task", node)
        if short == "ensure_future" or full.endswith(".ensure_future"):
            self._record("async_ensure_future", full or "ensure_future", node)
        self.generic_visit(node)

    def visit_Await(self, node: ast.Await) -> None:
        self._record("async_await", "await", node)
        self.generic_visit(node)

    def visit_AsyncFor(self, node: ast.AsyncFor) -> None:
        self._record("async_for", "async for", node)
        self.generic_visit(node)

    def visit_AsyncWith(self, node: ast.AsyncWith) -> None:
        self._record("async_with", "async with", node)
        self.generic_visit(node)

    def visit_AsyncFunctionDef(self, node: ast.AsyncFunctionDef) -> None:
        self._record("async_def", node.name, node)
        self._record_generator_function(node)
        self.generic_visit(node)

    def visit_FunctionDef(self, node: ast.FunctionDef) -> None:
        self._record_generator_function(node)
        self.generic_visit(node)

    def _record_generator_function(self, node: ast.FunctionDef | ast.AsyncFunctionDef) -> None:
        if not _function_has_yield(node):
            return
        if _is_contextmanager_function(node):
            self._record("lazy_contextmanager_yield", node.name, node)
            return
        if node.name.startswith("_"):
            self._record("lazy_private_generator", node.name, node)
        else:
            self._record("lazy_public_generator", node.name, node)


def scan_source(
    *,
    rel_path: str,
    module: str,
    text: str,
) -> tuple[list[PatternHit], PatternResidual | None]:
    source_lines = text.splitlines()
    try:
        tree = ast.parse(text, filename=rel_path)
    except SyntaxError as exc:
        return [], PatternResidual(
            kind="parse_failure",
            module=module,
            detail=f"{type(exc).__name__}: {str(exc)[:240]}",
            path=rel_path,
        )

    visitor = _PatternVisitor(rel_path=rel_path, module=module, source_lines=source_lines)
    visitor.visit(tree)
    return visitor.hits, None


def _semantic_core_modules(repo_root: Path) -> dict[str, Path]:
    _ensure_repo_import_path(repo_root)
    from scripts.inventory_python_profile_assignment import build_profile_assignment_report

    src_root = repo_root / "src"
    report = build_profile_assignment_report(repo_root)
    assignments = report.get("assignments")
    if not isinstance(assignments, list):
        raise TypeError("profile assignment report missing assignments list")

    semantic_modules = {
        str(row["module"])
        for row in assignments
        if isinstance(row, dict) and row.get("primary_profile") == "semantic"
    }

    selected: dict[str, Path] = {}
    for rel_root in SCAN_ROOTS:
        root = repo_root / rel_root
        if not root.exists():
            continue
        for path in sorted(root.rglob("*.py")):
            module = _path_to_module(path, src_root)
            if module not in semantic_modules:
                continue
            selected[module] = path
    return selected


def build_exc_lazy_async_report(repo_root: Path | None = None) -> dict[str, object]:
    root = (repo_root or _REPO_ROOT).resolve()
    modules = _semantic_core_modules(root)

    hits: list[PatternHit] = []
    residuals: list[PatternResidual] = []

    for module, path in sorted(modules.items()):
        rel = str(path.relative_to(root))
        file_hits, parse_residual = scan_source(
            rel_path=rel,
            module=module,
            text=path.read_text(encoding="utf-8"),
        )
        hits.extend(file_hits)
        if parse_residual is not None:
            residuals.append(parse_residual)

    unknown = [hit for hit in hits if hit.kind not in KNOWN_KINDS]
    for hit in unknown:
        residuals.append(
            PatternResidual(
                kind="unknown_kind",
                module=hit.module,
                detail=hit.site_key,
                path=hit.path,
            )
        )

    kind_counts = Counter(hit.kind for hit in hits)
    module_counts = Counter(hit.path for hit in hits)

    return {
        "schema_id": SCHEMA_ID,
        "schema_version": SCHEMA_VERSION,
        "scan_roots": list(SCAN_ROOTS),
        "semantic_module_count": len(modules),
        "hit_count": len(hits),
        "kind_counts": dict(sorted(kind_counts.items())),
        "module_hit_counts": dict(sorted(module_counts.items())),
        "hits": [asdict(hit) for hit in sorted(hits, key=lambda h: h.site_key)],
        "residuals": [asdict(item) for item in sorted(
            residuals, key=lambda item: (item.kind, item.module, item.detail)
        )],
    }


def hard_zero_residuals(report: dict[str, object]) -> list[dict[str, object]]:
    rows = report.get("residuals")
    if not isinstance(rows, list):
        return []
    return [
        row
        for row in rows
        if isinstance(row, dict) and str(row.get("kind", "")) in _HARD_ZERO_RESIDUAL_KINDS
    ]


def hard_zero_hits(report: dict[str, object]) -> list[dict[str, object]]:
    hits = report.get("hits")
    if not isinstance(hits, list):
        return []
    return [
        row
        for row in hits
        if isinstance(row, dict) and str(row.get("kind", "")) in _HARD_ZERO_HIT_KINDS
    ]


def bankable_site_keys(report: dict[str, object]) -> set[str]:
    hits = report.get("hits")
    if not isinstance(hits, list):
        return set()
    keys: set[str] = set()
    for row in hits:
        if not isinstance(row, dict):
            continue
        kind = str(row.get("kind", ""))
        if kind not in BANKABLE_KINDS:
            continue
        path = str(row.get("path", ""))
        line = int(row.get("line", 0))
        label = str(row.get("label", ""))
        keys.add(f"{path}:{line}:{kind}:{label}")
    return keys


def load_baseline(path: Path) -> dict[str, object]:
    payload = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(payload, dict):
        raise TypeError(f"baseline must be an object: {path}")
    return payload


def baseline_banked_keys(baseline: dict[str, object]) -> set[str]:
    raw = baseline.get("banked_sites")
    if raw is None:
        return set()
    if isinstance(raw, dict):
        return {str(key) for key in raw}
    if isinstance(raw, list):
        return {str(item) for item in raw}
    raise TypeError("baseline['banked_sites'] must be a list or object")


def evaluate_against_baseline(
    report: dict[str, object],
    baseline: dict[str, object],
) -> list[str]:
    violations: list[str] = []
    for row in hard_zero_residuals(report):
        violations.append(
            f"HARD {row.get('kind')}: {row.get('module')} {row.get('detail')}"
        )
    for row in hard_zero_hits(report):
        path = row.get("path", "")
        line = row.get("line", "")
        kind = row.get("kind", "")
        label = row.get("label", "")
        violations.append(f"HARD-ZERO {kind}: {path}:{line}:{kind}:{label}")
    banked = baseline_banked_keys(baseline)
    current = bankable_site_keys(report)
    for key in sorted(current - banked):
        violations.append(f"NEW bankable site: {key}")
    for key in sorted(banked - current):
        violations.append(f"STALE banked site (shrink baseline): {key}")
    return violations


def assert_exc_lazy_async_gate(
    repo_root: Path | None = None,
    *,
    baseline_path: Path | None = None,
) -> dict[str, object]:
    root = (repo_root or _REPO_ROOT).resolve()
    report = build_exc_lazy_async_report(root)
    path = baseline_path or (root / BASELINE_PATH)
    if not path.exists():
        hard_residuals = hard_zero_residuals(report)
        hard_hits = hard_zero_hits(report)
        unbanked = bankable_site_keys(report)
        if hard_residuals or hard_hits or unbanked:
            raise ExcLazyAsyncError(
                "Missing exc/lazy/async baseline at "
                f"{path}; hard_residuals={len(hard_residuals)} "
                f"hard_hits={len(hard_hits)} unbanked={len(unbanked)}"
            )
        return report
    baseline = load_baseline(path)
    violations = evaluate_against_baseline(report, baseline)
    if violations:
        sample = "\n".join(f"  {item}" for item in violations[:40])
        extra = ""
        if len(violations) > 40:
            extra = f"\n  ... and {len(violations) - 40} more"
        raise ExcLazyAsyncError(
            "Semantic exception/lazy/async gate failed:\n" + sample + extra
        )
    return report


def _default_site_note(site_key: str) -> str:
    if ":exc_broad_handler:" in site_key:
        if "named_swallow" in site_key:
            return (
                "Owned fail-loud primitive: broad handler emits typed Finding; "
                "migrate callers to narrow handlers where possible."
            )
        if "compile_metadata_default" in site_key:
            return (
                "Fail-loud metadata diagnostic owner; broad handler converts to "
                "typed compile metadata failure — replace with narrow types."
            )
        if "promotion_chain_carriers" in site_key:
            return (
                "Carrier reconstruction boundary: broad handler becomes typed "
                "CARRIER_FIELD_INVALID — narrow to exact constructor failures."
            )
        if "assessment_bundle" in site_key:
            return (
                "Census completeness owner: broad handler emits typed "
                "Unresolved(CENSUS_INCOMPLETE) — keep witness visible."
            )
        return (
            "Banked PY-401 broad handler; replace with exact leaf exception or "
            "typed domain outcome at the owning boundary."
        )
    if ":exc_production_assert:" in site_key:
        return (
            "Banked PY-402 production assert; replace with explicit validation, "
            "typed residual, or invariant exception (behavior must match python -O)."
        )
    if ":lazy_public_generator:" in site_key:
        return (
            "Banked PY-204 public generator API; materialize complete population "
            "or return a typed streaming artifact with owned protocol."
        )
    if ":lazy_private_generator:" in site_key:
        return (
            "Banked PY-205 private generator; verify immediate complete consumption "
            "by owner with terminal disposition for every yielded member."
        )
    if ":lazy_contextmanager_yield:" in site_key:
        return (
            "Mechanical @contextmanager yield (not a lazy semantic API); keep "
            "resource/lifetime scope local and non-semantic."
        )
    return (
        "Banked day-one semantic exception/lazy/async site; replace with typed "
        "boundary input or synchronous exact-value materialization."
    )


def baseline_payload(report: dict[str, object]) -> dict[str, object]:
    keys = sorted(bankable_site_keys(report))
    site_notes = {key: _default_site_note(key) for key in keys}
    return {
        "_doc": (
            "Shrink-only banked exception/lazy/async sites in semantic-profile "
            "core modules (PY-EXC-1 / PY-LAZY-1 / PY-ASYNC-1 day-one). Hard-zero "
            "kinds (parse_failure, unknown_kind, bare/broad except*, "
            "ExceptionGroup, finally control flow, async tokens) are never "
            "banked. Regenerate with "
            "`uv run python scripts/inventory_semantic_exc_lazy_async.py "
            "--update-baseline` after paying down sites. Does not authorize "
            "replay or prove full effect-audit completeness."
        ),
        "schema_id": SCHEMA_ID,
        "schema_version": SCHEMA_VERSION,
        "scan_roots": list(SCAN_ROOTS),
        "banked_sites": keys,
        "site_notes": site_notes,
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, default=_REPO_ROOT)
    parser.add_argument("--out", type=Path, default=None)
    parser.add_argument("--gate", action="store_true")
    parser.add_argument("--baseline", type=Path, default=None)
    parser.add_argument("--update-baseline", action="store_true")
    parser.add_argument("--json", action="store_true", dest="json_output")
    args = parser.parse_args(argv)

    root = args.root.resolve()
    report = build_exc_lazy_async_report(root)
    baseline_path = args.baseline or (root / BASELINE_PATH)

    if args.update_baseline:
        if hard_zero_residuals(report) or hard_zero_hits(report):
            print(
                "Refusing to bank hard-zero residuals/hits: "
                f"residuals={hard_zero_residuals(report)} "
                f"hits={hard_zero_hits(report)[:5]}",
                file=sys.stderr,
            )
            return 1
        payload = baseline_payload(report)
        baseline_path.parent.mkdir(parents=True, exist_ok=True)
        baseline_path.write_text(
            json.dumps(payload, indent=2, sort_keys=True) + "\n",
            encoding="utf-8",
        )
        print(
            f"wrote {baseline_path} (banked={len(payload['banked_sites'])}, "
            f"kinds={report['kind_counts']})"
        )
        return 0

    if args.out is not None:
        args.out.parent.mkdir(parents=True, exist_ok=True)
        args.out.write_text(
            json.dumps(report, indent=2, sort_keys=True) + "\n",
            encoding="utf-8",
        )

    if args.gate:
        try:
            assert_exc_lazy_async_gate(root, baseline_path=baseline_path)
        except ExcLazyAsyncError as exc:
            print(str(exc), file=sys.stderr)
            return 1
        if args.json_output:
            print(json.dumps({"status": "clear", "kind_counts": report["kind_counts"]}))
        else:
            print(
                "semantic exc/lazy/async gate clear: "
                f"modules={report['semantic_module_count']} "
                f"hits={report['hit_count']} kinds={report['kind_counts']}"
            )
        return 0

    if args.json_output or args.out is None:
        summary = {
            "schema_id": report["schema_id"],
            "schema_version": report["schema_version"],
            "semantic_module_count": report["semantic_module_count"],
            "hit_count": report["hit_count"],
            "kind_counts": report["kind_counts"],
            "hard_zero_hit_count": len(hard_zero_hits(report)),
            "residual_counts": dict(
                Counter(
                    str(row.get("kind", ""))
                    for row in report.get("residuals", [])
                    if isinstance(row, dict)
                )
            ),
        }
        print(json.dumps(summary, indent=2, sort_keys=True, default=dict))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
