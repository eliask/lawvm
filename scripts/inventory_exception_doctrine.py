#!/usr/bin/env python3
"""Semantic-profile exception doctrine inventory (PY-142 / PY-400 / PY-401).

Scans semantic-profile core modules for §4.5 failure-doctrine anti-patterns:

* classifying failures by exception-message text;
* prose-only exception re-wraps without ``from`` chaining;
* ``match`` arms that recover from total/invariant failure instead of raising;
* boundary adapters that mislabel external failure as malformed input.

Enforcement: ``notes/LAWVM_PYTHON_ENFORCEMENT_SPEC.md`` §4.5,
``notes/LAWVM_PYTHON_LANGUAGE_AND_EXECUTION_STANDARD.md`` PY-142 / PY-400 / PY-401.

Joins ``scripts/inventory_python_profile_assignment.py`` for semantic scope.
AST inventory only; does not prove full effect-audit completeness.
"""

from __future__ import annotations

import argparse
import ast
import json
import sys
from collections import Counter
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import cast

_REPO_ROOT = Path(__file__).resolve().parents[1]

SCHEMA_ID = "lawvm.exception_doctrine"
SCHEMA_VERSION = 1

SCAN_ROOTS = ("src/lawvm/core",)

# Every hit kind is hard-zero — forbidden doctrine, not bankable debt.
HARD_ZERO_KINDS = frozenset(
    {
        "exc_message_text_classify",
        "exc_prose_only_reraise",
        "match_invariant_recovery_arm",
        "adapter_mislabel_external_as_malformed",
    }
)

KNOWN_KINDS = HARD_ZERO_KINDS

_HARD_ZERO_RESIDUAL_KINDS = frozenset({"parse_failure", "unknown_kind"})

_DOCUMENTED_MALFORMED_EXC_TYPES = frozenset(
    {
        "JSONDecodeError",
        "UnicodeDecodeError",
        "ValueError",
        "TypeError",
    }
)

_EXTERNAL_UNTRUSTED_EXC_TYPES = frozenset(
    {
        "OSError",
        "IOError",
        "RuntimeError",
        "Exception",
        "BaseException",
        "ConnectionError",
        "TimeoutError",
        "PermissionError",
        "FileNotFoundError",
    }
)

_MALFORMED_TERMINAL_CLASS_NAMES = frozenset(
    {
        "MalformedInput",
        "InvalidInput",
        "ParseRejected",
        "DecodeRejected",
    }
)

_INVARIANT_RECOVERY_SUFFIXES = (
    "Failed",
    "Defect",
    "Invariant",
    "Impossible",
    "RootError",
    "ProgrammingError",
)


@dataclass(frozen=True, slots=True)
class DoctrineHit:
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
class DoctrineResidual:
    kind: str
    module: str
    detail: str
    path: str = ""


class ExceptionDoctrineError(RuntimeError):
    """Raised when the exception-doctrine gate fails."""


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


def _leaf_type_labels(node: ast.expr | None) -> set[str]:
    if node is None:
        return set()
    if isinstance(node, ast.Tuple):
        labels: set[str] = set()
        for item in node.elts:
            labels.update(_leaf_type_labels(item))
        return labels
    label = _type_label(node)
    if "," in label:
        return {part.strip() for part in label.split(",") if part.strip()}
    return {label}


def _is_name(node: ast.AST, name: str) -> bool:
    return isinstance(node, ast.Name) and node.id == name


def _is_str_call_on_name(node: ast.AST, name: str) -> bool:
    return (
        isinstance(node, ast.Call)
        and isinstance(node.func, ast.Name)
        and node.func.id == "str"
        and len(node.args) == 1
        and _is_name(node.args[0], name)
    )


def _expr_references_exc(node: ast.AST, exc_name: str) -> bool:
    for inner in ast.walk(node):
        if _is_name(inner, exc_name):
            return True
        if isinstance(inner, ast.Attribute) and isinstance(inner.value, ast.Name):
            if inner.value.id == exc_name and inner.attr in {"args", "message"}:
                return True
        if _is_str_call_on_name(inner, exc_name):
            return True
    return False


def _is_string_literal(node: ast.AST) -> bool:
    return isinstance(node, ast.Constant) and isinstance(node.value, str)


def _body_has_assert_never(body: list[ast.stmt]) -> bool:
    for stmt in body:
        for node in ast.walk(stmt):
            if not isinstance(node, ast.Call):
                continue
            func = node.func
            if isinstance(func, ast.Name) and func.id == "assert_never":
                return True
            if isinstance(func, ast.Attribute) and func.attr == "assert_never":
                return True
    return False


def _body_has_raise(body: list[ast.stmt]) -> bool:
    return any(isinstance(node, ast.Raise) for node in ast.walk(ast.Module(body=body, type_ignores=[])))


def _body_has_return(body: list[ast.stmt]) -> bool:
    return any(isinstance(node, ast.Return) for node in ast.walk(ast.Module(body=body, type_ignores=[])))


def _match_class_leaf_name(pattern: ast.pattern) -> str | None:
    if isinstance(pattern, ast.MatchClass):
        return _type_label(pattern.cls).rsplit(".", 1)[-1]
    if isinstance(pattern, ast.MatchAs) and pattern.pattern is not None:
        return _match_class_leaf_name(pattern.pattern)
    if isinstance(pattern, ast.MatchOr):
        names = {_match_class_leaf_name(item) for item in pattern.patterns}
        names.discard(None)
        if len(names) == 1:
            return next(iter(names))
    return None


def _looks_like_invariant_failure_class(name: str) -> bool:
    return any(name.endswith(suffix) for suffix in _INVARIANT_RECOVERY_SUFFIXES)


def _is_malformed_terminal_name(name: str) -> bool:
    return name in _MALFORMED_TERMINAL_CLASS_NAMES


def _expr_is_malformed_terminal_construction(node: ast.AST) -> bool:
    if isinstance(node, ast.Call):
        func = node.func
        if isinstance(func, ast.Name):
            return _is_malformed_terminal_name(func.id)
        if isinstance(func, ast.Attribute):
            return _is_malformed_terminal_name(func.attr)
    if isinstance(node, ast.Name):
        return _is_malformed_terminal_name(node.id)
    return False


def _handler_is_message_text_classify(body: list[ast.stmt], exc_name: str | None) -> tuple[str, int] | None:
    if exc_name is None:
        return None
    for stmt in body:
        for node in ast.walk(stmt):
            if isinstance(node, ast.If):
                test = node.test
                if _expr_references_exc(test, exc_name) and _contains_message_literal_compare(test, exc_name):
                    return ("if_message_branch", node.lineno)
            if isinstance(node, ast.Match) and _is_str_call_on_name(node.subject, exc_name):
                return ("match_str_exc", node.lineno)
            if isinstance(node, ast.Compare) and _expr_references_exc(node, exc_name):
                if _contains_message_literal_compare(node, exc_name):
                    return ("compare_message", node.lineno)
    return None


def _contains_message_literal_compare(node: ast.AST, exc_name: str) -> bool:
    if isinstance(node, ast.Compare):
        has_literal = any(_is_string_literal(item) for item in node.comparators)
        has_literal = has_literal or _is_string_literal(node.left)
        if has_literal and _expr_references_exc(node, exc_name):
            for op in node.ops:
                if isinstance(op, (ast.In, ast.NotIn, ast.Eq, ast.NotEq)):
                    return True
    if isinstance(node, ast.BoolOp):
        return any(
            _contains_message_literal_compare(value, exc_name) for value in node.values
        )
    if isinstance(node, ast.Call):
        func = node.func
        if isinstance(func, ast.Attribute) and func.attr in {"search", "match", "fullmatch"}:
            if func.value.id == "re" if isinstance(func.value, ast.Name) else False:
                if node.args and _expr_references_exc(node.args[-1], exc_name):
                    return True
    return False


def _handler_is_prose_only_reraise(body: list[ast.stmt], exc_name: str | None) -> tuple[str, int] | None:
    if exc_name is None:
        return None
    for stmt in body:
        for node in ast.walk(stmt):
            if not isinstance(node, ast.Raise):
                continue
            if node.cause is not None:
                continue
            exc = node.exc
            if exc is None:
                continue
            if _expr_references_exc(exc, exc_name):
                return ("raise_without_from", node.lineno)
            if isinstance(exc, ast.Call) and exc.args:
                if any(_expr_references_exc(arg, exc_name) for arg in exc.args):
                    return ("raise_wrap_without_from", node.lineno)
    return None


def _handler_is_external_mislabel(
    handler_type: ast.expr | None,
    body: list[ast.stmt],
) -> tuple[str, int] | None:
    caught = _leaf_type_labels(handler_type)
    if not caught:
        return None
    if caught <= _DOCUMENTED_MALFORMED_EXC_TYPES:
        return None
    if not (caught & _EXTERNAL_UNTRUSTED_EXC_TYPES):
        return None
    for stmt in body:
        for node in ast.walk(stmt):
            if isinstance(node, ast.Return) and node.value is not None:
                if _expr_is_malformed_terminal_construction(node.value):
                    return ("return_malformed_terminal", node.lineno)
            if isinstance(node, ast.Raise) and node.exc is not None:
                if _expr_is_malformed_terminal_construction(node.exc):
                    return ("raise_malformed_terminal", node.lineno)
    return None


class _DoctrineVisitor(ast.NodeVisitor):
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
        self.hits: list[DoctrineHit] = []
        self._seen: set[tuple[int, str, str]] = set()

    def _record(self, kind: str, label: str, node: ast.AST) -> None:
        lineno = getattr(node, "lineno", 0)
        key = (lineno, kind, label)
        if key in self._seen:
            return
        self._seen.add(key)
        self.hits.append(
            DoctrineHit(
                path=self.rel_path,
                module=self.module,
                line=lineno,
                kind=kind,
                label=label,
                snippet=_snippet(self.source_lines, lineno),
            )
        )

    def visit_ExceptHandler(self, node: ast.ExceptHandler) -> None:
        body = list(node.body)
        exc_name = node.name
        message_hit = _handler_is_message_text_classify(body, exc_name)
        if message_hit is not None:
            label, lineno = message_hit
            self._record("exc_message_text_classify", label, node)
            _ = lineno
        prose_hit = _handler_is_prose_only_reraise(body, exc_name)
        if prose_hit is not None:
            label, _ = prose_hit
            self._record("exc_prose_only_reraise", label, node)
        mislabel_hit = _handler_is_external_mislabel(node.type, body)
        if mislabel_hit is not None:
            label, _ = mislabel_hit
            self._record("adapter_mislabel_external_as_malformed", label, node)
        self.generic_visit(node)

    def visit_Match(self, node: ast.Match) -> None:
        for case in node.cases:
            class_name = _match_class_leaf_name(case.pattern)
            if class_name is None:
                continue
            if not _looks_like_invariant_failure_class(class_name):
                continue
            if _body_has_return(case.body) and not _body_has_raise(case.body):
                if not _body_has_assert_never(case.body):
                    self._record(
                        "match_invariant_recovery_arm",
                        class_name,
                        case,
                    )
        self.generic_visit(node)


def scan_source(
    *,
    rel_path: str,
    module: str,
    text: str,
) -> tuple[list[DoctrineHit], DoctrineResidual | None]:
    source_lines = text.splitlines()
    try:
        tree = ast.parse(text, filename=rel_path)
    except SyntaxError as exc:
        return [], DoctrineResidual(
            kind="parse_failure",
            module=module,
            detail=f"{type(exc).__name__}: {str(exc)[:240]}",
            path=rel_path,
        )

    visitor = _DoctrineVisitor(rel_path=rel_path, module=module, source_lines=source_lines)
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
        str(cast(dict[str, object], row)["module"])
        for row in assignments
        if isinstance(row, dict)
        and cast(dict[str, object], row).get("primary_profile") == "semantic"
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


def build_exception_doctrine_report(repo_root: Path | None = None) -> dict[str, object]:
    root = (repo_root or _REPO_ROOT).resolve()
    modules = _semantic_core_modules(root)

    hits: list[DoctrineHit] = []
    residuals: list[DoctrineResidual] = []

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
            DoctrineResidual(
                kind="unknown_kind",
                module=hit.module,
                detail=hit.site_key,
                path=hit.path,
            )
        )

    kind_counts = Counter(hit.kind for hit in hits)

    return {
        "schema_id": SCHEMA_ID,
        "schema_version": SCHEMA_VERSION,
        "scan_roots": list(SCAN_ROOTS),
        "semantic_module_count": len(modules),
        "hit_count": len(hits),
        "kind_counts": dict(sorted(kind_counts.items())),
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
        cast(dict[str, object], row)
        for row in rows
        if isinstance(row, dict)
        and str(cast(dict[str, object], row).get("kind", "")) in _HARD_ZERO_RESIDUAL_KINDS
    ]


def hard_zero_hits(report: dict[str, object]) -> list[dict[str, object]]:
    hits = report.get("hits")
    if not isinstance(hits, list):
        return []
    return [
        cast(dict[str, object], row)
        for row in hits
        if isinstance(row, dict)
        and str(cast(dict[str, object], row).get("kind", "")) in HARD_ZERO_KINDS
    ]


def evaluate_report(report: dict[str, object]) -> list[str]:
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
    return violations


def assert_exception_doctrine_gate(repo_root: Path | None = None) -> dict[str, object]:
    root = (repo_root or _REPO_ROOT).resolve()
    report = build_exception_doctrine_report(root)
    violations = evaluate_report(report)
    if violations:
        sample = "\n".join(f"  {item}" for item in violations[:40])
        extra = ""
        if len(violations) > 40:
            extra = f"\n  ... and {len(violations) - 40} more"
        raise ExceptionDoctrineError(
            "Exception doctrine gate failed:\n" + sample + extra
        )
    return report


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, default=_REPO_ROOT)
    parser.add_argument("--out", type=Path, default=None)
    parser.add_argument("--gate", action="store_true")
    parser.add_argument("--json", action="store_true", dest="json_output")
    args = parser.parse_args(argv)

    root = args.root.resolve()
    report = build_exception_doctrine_report(root)

    if args.out is not None:
        args.out.parent.mkdir(parents=True, exist_ok=True)
        args.out.write_text(
            json.dumps(report, indent=2, sort_keys=True) + "\n",
            encoding="utf-8",
        )

    if args.gate:
        try:
            assert_exception_doctrine_gate(root)
        except ExceptionDoctrineError as exc:
            print(str(exc), file=sys.stderr)
            return 1
        if args.json_output:
            print(json.dumps({"status": "clear", "kind_counts": report["kind_counts"]}))
        else:
            print(
                "exception doctrine gate clear: "
                f"modules={report['semantic_module_count']} "
                f"hits={report['hit_count']}"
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
                    str(cast(dict[str, object], row).get("kind", ""))
                    for row in cast(list[object], report.get("residuals", []))
                    if isinstance(row, dict)
                )
            ),
        }
        print(json.dumps(summary, indent=2, sort_keys=True, default=dict))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
