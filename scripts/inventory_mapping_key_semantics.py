#!/usr/bin/env python3
"""Census mapping / membership / key semantics for TASK-105 Packet1 #6.

Scans semantic-profile roots (core + substrate) for dict/set/frozenset
construction, view retention, MappingProxyType, int/bool admission patterns,
and custom equality/hash. Evidence only — does not amend the standard.
"""

import argparse
import ast
import json
import re
import sys
from collections import Counter
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any, cast

_REPO_ROOT = Path(__file__).resolve().parents[1]
_DEFAULT_ROOTS = (
    _REPO_ROOT / "src" / "lawvm" / "core",
    _REPO_ROOT / "src" / "lawvm" / "substrate",
)
SEMANTIC_PROFILE_ROOTS = _DEFAULT_ROOTS

SCHEMA_ID = "lawvm.mapping_key_semantics_inventory"
SCHEMA_VERSION = 1

PATTERNS = (
    "dict_comprehension",
    "dict_constructor",
    "dict_from_pairs",
    "set_constructor",
    "frozenset_constructor",
    "setdefault",
    "dict_update",
    "set_update",
    "dict_union",
    "keys_view",
    "values_view",
    "items_view",
    "mapping_proxy_type",
    "isinstance_int",
    "isinstance_int_bool_guarded",
    "type_is_int",
    "type_is_bool",
    "custom_eq",
    "custom_hash",
    "set_dedup_occurrence",
    "next_iter_selection",
    "set_pop_selection",
    "built_in_hash_call",
)

# Heuristic: set(...) / frozenset(...) whose argument looks like occurrence rows.
_OCCURRENCE_DEDUP_HINTS = (
    "occurrence",
    "candidate",
    "row",
    "member",
    "coord",
    "ref",
    "event",
    "operation",
    "address",
    "identity",
)

_BOOL_GUARD_RE = re.compile(
    r"isinstance\([^)]*,\s*bool\)|type\([^)]+\)\s+is\s+(not\s+)?bool"
)


@dataclass(frozen=True, slots=True)
class SiteRecord:
    key: str
    path: str
    line: int
    pattern: str
    detail: str
    disposition_hint: str


def _call_name(func: ast.expr) -> str:
    if isinstance(func, ast.Name):
        return func.id
    if isinstance(func, ast.Attribute):
        base = _call_name(func.value)
        return f"{base}.{func.attr}" if base else func.attr
    return ""


def _node_lineno(node: ast.AST) -> int:
    lineno = getattr(node, "lineno", None)
    if not isinstance(lineno, int):
        raise TypeError(f"AST node missing lineno: {type(node).__name__}")
    return lineno


def _node_end_lineno(node: ast.AST) -> int:
    end = getattr(node, "end_lineno", None)
    if isinstance(end, int):
        return end
    return _node_lineno(node)


def _expr_source(source_lines: list[str], node: ast.AST) -> str:
    start = _node_lineno(node) - 1
    end = _node_end_lineno(node) - 1
    return "\n".join(source_lines[start : end + 1]).strip()


def _has_bool_guard_near(source_lines: list[str], line: int, *, window: int = 6) -> bool:
    start = max(0, line - window - 1)
    end = min(len(source_lines), line + window)
    chunk = "\n".join(source_lines[start:end])
    return bool(_BOOL_GUARD_RE.search(chunk))


def _looks_like_occurrence_dedup(arg_source: str) -> bool:
    lowered = arg_source.lower()
    return any(hint in lowered for hint in _OCCURRENCE_DEDUP_HINTS)


class _MappingVisitor(ast.NodeVisitor):
    def __init__(self, *, path: str, source_lines: list[str]) -> None:
        self.path = path
        self.source_lines = source_lines
        self.records: list[SiteRecord] = []
        self._class_stack: list[str] = []

    def _add(
        self,
        node: ast.AST,
        pattern: str,
        detail: str,
        disposition_hint: str = "REVIEW",
    ) -> None:
        line = _node_lineno(node)
        self.records.append(
            SiteRecord(
                key=f"{self.path}:{line}:{pattern}",
                path=self.path,
                line=line,
                pattern=pattern,
                detail=detail[:240],
                disposition_hint=disposition_hint,
            )
        )

    def visit_ClassDef(self, node: ast.ClassDef) -> None:
        self._class_stack.append(node.name)
        for item in node.body:
            if isinstance(item, ast.FunctionDef):
                if item.name == "__eq__":
                    self._add(item, "custom_eq", f"{node.name}.__eq__", "CLOSED_NOMINAL_KEY_CANDIDATE")
                if item.name == "__hash__":
                    self._add(item, "custom_hash", f"{node.name}.__hash__", "CUSTOM_EQ_HASH_REVIEW")
        self.generic_visit(node)
        self._class_stack.pop()

    def visit_DictComp(self, node: ast.DictComp) -> None:
        self._add(node, "dict_comprehension", _expr_source(self.source_lines, node))
        self.generic_visit(node)

    def visit_SetComp(self, node: ast.SetComp) -> None:
        self._add(node, "set_constructor", "set comprehension", "LOCAL_INDEX")
        self.generic_visit(node)

    def visit_Compare(self, node: ast.Compare) -> None:
        for op, comparator in zip(node.ops, node.comparators, strict=True):
            if isinstance(op, ast.Is):
                if isinstance(comparator, ast.Name) and comparator.id == "int":
                    left = _expr_source(self.source_lines, node.left)
                    self._add(node, "type_is_int", left, "EXACT_INT_ADMISSION")
                if isinstance(comparator, ast.Name) and comparator.id == "bool":
                    left = _expr_source(self.source_lines, node.left)
                    self._add(node, "type_is_bool", left, "EXACT_BOOL_ADMISSION")
        self.generic_visit(node)

    def visit_Call(self, node: ast.Call) -> None:
        name = _call_name(node.func)
        if name in {"isinstance", "builtins.isinstance"} and len(node.args) >= 2:
            type_arg = node.args[1]
            int_hit = False
            if isinstance(type_arg, ast.Name) and type_arg.id == "int":
                int_hit = True
            elif isinstance(type_arg, ast.Tuple):
                int_hit = any(isinstance(elt, ast.Name) and elt.id == "int" for elt in type_arg.elts)
            if int_hit:
                guarded = _has_bool_guard_near(self.source_lines, node.lineno)
                pattern = "isinstance_int_bool_guarded" if guarded else "isinstance_int"
                hint = "EXACT_INT_ADMISSION" if guarded else "BOOL_COLLISION_RISK"
                self._add(node, pattern, _expr_source(self.source_lines, node), hint)
        # Delegate to first visit_Call body
        name = _call_name(node.func)
        if name in {"dict", "builtins.dict"}:
            self._add(node, "dict_constructor", name)
        elif name in {"set", "builtins.set"}:
            arg_src = _expr_source(self.source_lines, node.args[0]) if node.args else ""
            hint = "OCCURRENCE_DEDUP_SUSPECT" if _looks_like_occurrence_dedup(arg_src) else "LOCAL_INDEX"
            self._add(node, "set_constructor", arg_src or name, hint)
        elif name in {"frozenset", "builtins.frozenset"}:
            self._add(node, "frozenset_constructor", name, "MATHEMATICAL_MEMBERSHIP")
        elif name.endswith("setdefault"):
            self._add(node, "setdefault", name)
        elif name.endswith("update"):
            kind = "dict_update" if name == "update" or ".update" in name else "set_update"
            self._add(node, kind, name)
        elif name.endswith("union") or name.endswith("__or__"):
            self._add(node, "dict_union", name)
        elif name in {"next"} and node.args and isinstance(node.args[0], ast.Call):
            inner = _call_name(node.args[0].func)
            if inner in {"iter", "builtins.iter"}:
                self._add(node, "next_iter_selection", _expr_source(self.source_lines, node), "ORDER_SELECTION_RISK")
        elif isinstance(node.func, ast.Attribute) and node.func.attr == "pop":
            if isinstance(node.func.value, ast.Name) and node.func.value.id == "set":
                self._add(node, "set_pop_selection", _expr_source(self.source_lines, node), "ORDER_SELECTION_RISK")
        elif name in {"hash", "builtins.hash"}:
            self._add(node, "built_in_hash_call", _expr_source(self.source_lines, node), "HASH_MECHANICS")
        elif "MappingProxyType" in name:
            self._add(node, "mapping_proxy_type", name, "SHALLOW_FREEZE_NOT_DEEP_OWNERSHIP")
        self.generic_visit(node)

    def visit_Attribute(self, node: ast.Attribute) -> None:
        if node.attr == "keys" and isinstance(node.ctx, ast.Load):
            self._add(node, "keys_view", _expr_source(self.source_lines, node), "LIVE_VIEW_RISK")
        elif node.attr == "values" and isinstance(node.ctx, ast.Load):
            self._add(node, "values_view", _expr_source(self.source_lines, node), "LIVE_VIEW_RISK")
        elif node.attr == "items" and isinstance(node.ctx, ast.Load):
            self._add(node, "items_view", _expr_source(self.source_lines, node), "LIVE_VIEW_RISK")
        self.generic_visit(node)

    def visit_Assign(self, node: ast.Assign) -> None:
        value = node.value
        if isinstance(value, ast.Call):
            name = _call_name(value.func)
            if "MappingProxyType" in name:
                targets = ", ".join(_expr_source(self.source_lines, t) for t in node.targets)
                self._add(node, "mapping_proxy_type", f"{targets} = MappingProxyType(...)", "SHALLOW_FREEZE_NOT_DEEP_OWNERSHIP")
        self.generic_visit(node)


def _scan_file(path: Path, repo_root: Path) -> tuple[list[SiteRecord], str | None]:
    rel = path.relative_to(repo_root).as_posix()
    try:
        text = path.read_text(encoding="utf-8")
        tree = ast.parse(text, filename=str(path))
    except SyntaxError as exc:
        return [], f"syntax_error:{rel}:{exc.lineno}"
    visitor = _MappingVisitor(path=rel, source_lines=text.splitlines())
    visitor.visit(tree)
    return visitor.records, None


def scan_isinstance_int_unguarded_sites(
    repo_root: Path,
    *,
    roots: tuple[Path, ...] | None = None,
) -> list[SiteRecord]:
    """Return unguarded ``isinstance(..., int)`` sites under semantic-profile roots."""
    scan_roots = roots or SEMANTIC_PROFILE_ROOTS
    records: list[SiteRecord] = []
    for root in scan_roots:
        if not root.exists():
            continue
        for path in sorted(root.rglob("*.py")):
            file_records, _residual = _scan_file(path, repo_root)
            records.extend(
                record for record in file_records if record.pattern == "isinstance_int"
            )
    return records


def isinstance_int_unguarded_counts(
    repo_root: Path,
    *,
    roots: tuple[Path, ...] | None = None,
) -> dict[str, int]:
    """Per-file counts of unguarded ``isinstance(..., int)`` admission sites."""
    sites = scan_isinstance_int_unguarded_sites(repo_root, roots=roots)
    counts = Counter(site.path for site in sites)
    return dict(sorted(counts.items()))


def _scan_roots(roots: tuple[Path, ...], repo_root: Path) -> dict[str, object]:
    records: list[SiteRecord] = []
    residuals: list[str] = []
    mapping_proxy_import_files: list[str] = []

    for root in roots:
        if not root.exists():
            residuals.append(f"missing_root:{root}")
            continue
        for path in sorted(root.rglob("*.py")):
            rel = path.relative_to(repo_root).as_posix()
            text = path.read_text(encoding="utf-8")
            if "MappingProxyType" in text:
                mapping_proxy_import_files.append(rel)
            file_records, residual = _scan_file(path, repo_root)
            if residual:
                residuals.append(residual)
            records.extend(file_records)

    pattern_counts = Counter(r.pattern for r in records)
    hint_counts = Counter(r.disposition_hint for r in records)
    isinstance_int = [r for r in records if r.pattern == "isinstance_int"]
    isinstance_guarded = [r for r in records if r.pattern == "isinstance_int_bool_guarded"]
    type_is_int = [r for r in records if r.pattern == "type_is_int"]
    occurrence_dedup = [r for r in records if r.disposition_hint == "OCCURRENCE_DEDUP_SUSPECT"]
    order_selection = [r for r in records if r.disposition_hint == "ORDER_SELECTION_RISK"]
    mapping_proxy = [r for r in records if r.pattern == "mapping_proxy_type"]

    return {
        "schema_id": SCHEMA_ID,
        "schema_version": SCHEMA_VERSION,
        "site_count": len(records),
        "file_count": len({r.path for r in records}),
        "pattern_counts": dict(sorted(pattern_counts.items())),
        "disposition_hint_counts": dict(sorted(hint_counts.items())),
        "isinstance_int_unguarded": len(isinstance_int),
        "isinstance_int_bool_guarded": len(isinstance_guarded),
        "type_is_int_sites": len(type_is_int),
        "occurrence_dedup_suspect_sites": len(occurrence_dedup),
        "order_selection_risk_sites": len(order_selection),
        "mapping_proxy_type_sites": len(mapping_proxy),
        "mapping_proxy_files": sorted(set(mapping_proxy_import_files)),
        "custom_eq_sites": sum(1 for r in records if r.pattern == "custom_eq"),
        "custom_hash_sites": sum(1 for r in records if r.pattern == "custom_hash"),
        "isinstance_int_unguarded_sample": [asdict(r) for r in isinstance_int[:25]],
        "occurrence_dedup_suspect_sample": [asdict(r) for r in occurrence_dedup[:20]],
        "mapping_proxy_sample": [asdict(r) for r in mapping_proxy[:15]],
        "order_selection_sample": [asdict(r) for r in order_selection[:10]],
        "type_is_int_sample": [asdict(r) for r in type_is_int[:15]],
        "residuals": residuals,
    }


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--json", action="store_true", help="Emit full JSON report")
    parser.add_argument(
        "--root",
        action="append",
        type=Path,
        help="Additional scan root (repeatable); defaults to core+substrate",
    )
    args = parser.parse_args()
    roots = tuple(args.root) if args.root else _DEFAULT_ROOTS
    report = _scan_roots(roots, _REPO_ROOT)
    if args.json:
        print(json.dumps(report, indent=2, sort_keys=True))
    else:
        print(f"schema: {report['schema_id']} v{report['schema_version']}")
        print(f"sites: {report['site_count']} in {report['file_count']} files")
        print(f"isinstance(int) unguarded: {report['isinstance_int_unguarded']}")
        print(f"isinstance(int) bool-guarded: {report['isinstance_int_bool_guarded']}")
        print(f"type(x) is int: {report['type_is_int_sites']}")
        print(f"MappingProxyType sites: {report['mapping_proxy_type_sites']}")
        print(f"occurrence-dedup suspect set(): {report['occurrence_dedup_suspect_sites']}")
        print(f"order-selection risks: {report['order_selection_risk_sites']}")
        print("pattern_counts:")
        pattern_counts = report["pattern_counts"]
        if not isinstance(pattern_counts, dict):
            raise TypeError("pattern_counts must be a mapping")
        for key, count in cast(dict[str, Any], pattern_counts).items():
            print(f"  {key}: {count}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
