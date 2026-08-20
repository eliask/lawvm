#!/usr/bin/env python3
"""Read-only census of runtime annotation evaluation consumers (Packet1 #5 / T-01..T-02).

Records located calls to ``typing.get_type_hints``, ``inspect.get_annotations``,
``annotationlib`` entry points, direct ``__annotations__`` reads used as evaluation
inputs, and ``ForwardRef`` construction — joined to module role. Evidence only; does
not interpret a site as a defect.

Usage::

    uv run python scripts/inventory_runtime_annotation_consumers.py
    uv run python scripts/inventory_runtime_annotation_consumers.py --json
"""

from __future__ import annotations

import argparse
import ast
import json
import sys
from dataclasses import asdict, dataclass
from pathlib import Path

_REPO_ROOT = Path(__file__).resolve().parents[1]
_SCHEMA_ID = "lawvm.runtime_annotation_consumers"
_SCHEMA_VERSION = 1

_SCAN_ROOTS = ("src/lawvm", "tests", "scripts", "subprojects")

_EXACT_CALLEES: frozenset[str] = frozenset(
    {
        "get_type_hints",
        "typing.get_type_hints",
        "inspect.get_annotations",
        "annotationlib.get_annotations",
        "ForwardRef",
        "typing.ForwardRef",
        "annotationlib.ForwardRef",
    }
)


@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class ConsumerHit:
    path: str
    line: int
    kind: str
    callee: str
    detail: str


def _call_callee(func: ast.expr) -> str:
    if isinstance(func, ast.Name):
        return func.id
    if isinstance(func, ast.Attribute):
        base = _call_callee(func.value)
        return f"{base}.{func.attr}" if base else func.attr
    return ""


def _module_role(rel_path: str) -> str:
    if rel_path.startswith("tests/"):
        return "tests"
    if rel_path.startswith("scripts/"):
        return "tooling"
    if rel_path.startswith("subprojects/"):
        return "subprojects"
    if rel_path.startswith("src/lawvm/core/"):
        return "semantic_cone"
    if rel_path.startswith("src/lawvm/tools/"):
        return "tooling"
    if rel_path.startswith("src/lawvm/"):
        return "frontend"
    return "other"


def scan_source(text: str, *, rel_path: str) -> list[ConsumerHit]:
    try:
        tree = ast.parse(text)
    except SyntaxError:
        return []
    hits: list[ConsumerHit] = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Call):
            callee = _call_callee(node.func)
            if callee in _EXACT_CALLEES or (
                callee.endswith(".get_annotations")
                and callee.split(".", 1)[0] in {"inspect", "annotationlib"}
            ):
                hits.append(
                    ConsumerHit(
                        path=rel_path,
                        line=node.lineno,
                        kind="call",
                        callee=callee,
                        detail=ast.get_source_segment(text, node) or callee,
                    )
                )
        elif isinstance(node, ast.Attribute) and node.attr == "__annotations__":
            if isinstance(node.value, ast.Name):
                hits.append(
                    ConsumerHit(
                        path=rel_path,
                        line=node.lineno,
                        kind="__annotations__",
                        callee=f"{node.value.id}.__annotations__",
                        detail=ast.get_source_segment(text, node) or node.attr,
                    )
                )
        elif isinstance(node, ast.ImportFrom) and node.module == "annotationlib":
            hits.append(
                ConsumerHit(
                    path=rel_path,
                    line=node.lineno,
                    kind="import",
                    callee="annotationlib",
                    detail=ast.get_source_segment(text, node) or "annotationlib",
                )
            )
    return hits


def build_report(repo_root: Path) -> dict[str, object]:
    hits: list[ConsumerHit] = []
    for scan_root in _SCAN_ROOTS:
        root = repo_root / scan_root
        if not root.exists():
            continue
        for path in sorted(root.rglob("*.py")):
            rel = str(path.relative_to(repo_root))
            if any(part.startswith(".") for part in path.parts):
                continue
            hits.extend(
                scan_source(path.read_text(encoding="utf-8"), rel_path=rel)
            )
    by_role: dict[str, int] = {}
    by_kind: dict[str, int] = {}
    for hit in hits:
        role = _module_role(hit.path)
        by_role[role] = by_role.get(role, 0) + 1
        by_kind[hit.kind] = by_kind.get(hit.kind, 0) + 1
    return {
        "schema_id": _SCHEMA_ID,
        "schema_version": _SCHEMA_VERSION,
        "total_hits": len(hits),
        "by_role": dict(sorted(by_role.items())),
        "by_kind": dict(sorted(by_kind.items())),
        "hits": [asdict(h) for h in hits],
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--json", action="store_true", help="Emit JSON report")
    args = parser.parse_args(argv)
    report = build_report(_REPO_ROOT)
    if args.json:
        json.dump(report, sys.stdout, indent=2, sort_keys=True)
        sys.stdout.write("\n")
    else:
        print(
            f"runtime annotation consumers: {report['total_hits']} hit(s) "
            f"by_role={report['by_role']}"
        )
        for hit in report["hits"]:
            h = hit if isinstance(hit, dict) else {}
            print(f"  {h.get('path')}:{h.get('line')} {h.get('kind')} {h.get('callee')}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
