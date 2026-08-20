#!/usr/bin/env python3
"""Census @property / descriptor patterns for TASK-101 Packet1 #2.

Scans semantic-profile roots (core + substrate) for property and descriptor
surface area, heuristically buckets each @property, and flags reliance-adjacent
names. Evidence only — does not amend the standard or authorize replay.
"""

from __future__ import annotations

import argparse
import ast
import json
import re
import sys
from collections import Counter
from dataclasses import asdict, dataclass
from pathlib import Path

_REPO_ROOT = Path(__file__).resolve().parents[1]
_DEFAULT_ROOTS = (
    _REPO_ROOT / "src" / "lawvm" / "core",
    _REPO_ROOT / "src" / "lawvm" / "substrate",
)

SCHEMA_ID = "lawvm.descriptor_property_inertness_inventory"
SCHEMA_VERSION = 1

DISPOSITIONS = (
    "STORED_FIELD_ONLY",  # no @property; dataclass field access
    "CONSTANT_SENTINEL",
    "FIELD_ALIAS",
    "PURE_IDENTITY_ROOT",
    "PURE_DERIVED_PROJECTION",
    "AUTHORITY_ADJACENT",  # name or body touches authority/admission/eligible
    "UNCATEGORIZED",
)

_AUTHORITY_NAME_RE = re.compile(
    r"(authoriz|eligible|permit|authority|admission|standing|denominator|"
    r"replay_authorized|certif|validity|mutation)",
    re.I,
)
_ID_ROOT_RE = re.compile(r"(leaf_hash|content_address|_id$|_root$|_hash$)", re.I)
_SIDE_EFFECT_HINTS = (
    "open(",
    "os.environ",
    "getenv",
    "time.",
    "datetime.",
    "random.",
    "uuid.",
    "lru_cache",
    "cached_property",
    "global ",
    "self._cache",
    "self._mut",
)


@dataclass(frozen=True, slots=True)
class PropertyRecord:
    key: str
    path: str
    line: int
    class_name: str
    prop_name: str
    frozen_dataclass: bool
    disposition: str
    reliance_adjacent_name: bool
    body_lines: int
    side_effect_hints: tuple[str, ...]
    reasons: tuple[str, ...]


def _decorator_name(deco: ast.expr) -> str:
    if isinstance(deco, ast.Call):
        func = deco.func
    else:
        func = deco
    if isinstance(func, ast.Name):
        return func.id
    if isinstance(func, ast.Attribute):
        parts: list[str] = []
        cur: ast.AST = func
        while isinstance(cur, ast.Attribute):
            parts.append(cur.attr)
            cur = cur.value
        if isinstance(cur, ast.Name):
            parts.append(cur.id)
        return ".".join(reversed(parts))
    return ""


def _dataclass_frozen(class_node: ast.ClassDef) -> bool:
    for deco in class_node.decorator_list:
        name = _decorator_name(deco)
        if name not in {"dataclass", "dataclasses.dataclass"}:
            continue
        if not isinstance(deco, ast.Call):
            return False
        for keyword in deco.keywords:
            if keyword.arg == "frozen":
                if isinstance(keyword.value, ast.Constant):
                    return keyword.value.value is True
    return False


def _property_body_source(source_lines: list[str], node: ast.FunctionDef) -> str:
    start = node.lineno - 1
    end = node.end_lineno or node.lineno
    return "\n".join(source_lines[start:end])


def _classify_property(
    prop_name: str,
    body: str,
) -> tuple[str, tuple[str, ...]]:
    reasons: list[str] = []
    stripped = body.strip()
    side_hints = tuple(h for h in _SIDE_EFFECT_HINTS if h in body)

    if _AUTHORITY_NAME_RE.search(prop_name):
        reasons.append("authority_adjacent_name")
        return "AUTHORITY_ADJACENT", tuple(reasons)

    # Constant return: return False / return True / return None
    if re.search(r"^\s*return\s+(False|True|None)\s*$", stripped, re.M):
        reasons.append("constant_return")
        return "CONSTANT_SENTINEL", tuple(reasons)

    # Alias: return self.<field> possibly with comment only
    if re.search(r"^\s*return\s+self\.\w+\s*$", stripped, re.M) and "leaf_hash" not in body:
        reasons.append("field_alias")
        return "FIELD_ALIAS", tuple(reasons)

    if _ID_ROOT_RE.search(prop_name) or "leaf_hash(" in body or "content_address(" in body:
        reasons.append("identity_root_pattern")
        return "PURE_IDENTITY_ROOT", tuple(reasons)

    if side_hints:
        reasons.append("side_effect_hint")
        return "UNCATEGORIZED", tuple(reasons)

    if "return " in body:
        reasons.append("derived_projection")
        return "PURE_DERIVED_PROJECTION", tuple(reasons)

    reasons.append("empty_or_non_return")
    return "UNCATEGORIZED", tuple(reasons)


class _PropertyVisitor(ast.NodeVisitor):
    def __init__(self, *, path: str, source_lines: list[str]) -> None:
        self.path = path
        self.source_lines = source_lines
        self.records: list[PropertyRecord] = []
        self._class_stack: list[str] = []
        self._frozen_stack: list[bool] = []

    def visit_ClassDef(self, node: ast.ClassDef) -> None:
        self._class_stack.append(node.name)
        self._frozen_stack.append(_dataclass_frozen(node))
        self.generic_visit(node)
        self._class_stack.pop()
        self._frozen_stack.pop()

    def visit_FunctionDef(self, node: ast.FunctionDef) -> None:
        if not any(_decorator_name(d) == "property" for d in node.decorator_list):
            return
        class_name = self._class_stack[-1] if self._class_stack else "<module>"
        frozen = self._frozen_stack[-1] if self._frozen_stack else False
        body = _property_body_source(self.source_lines, node)
        disposition, reasons = _classify_property(node.name, body)
        side_hints = tuple(h for h in _SIDE_EFFECT_HINTS if h in body)
        self.records.append(
            PropertyRecord(
                key=f"{self.path}:{node.lineno}:{class_name}.{node.name}",
                path=self.path,
                line=node.lineno,
                class_name=class_name,
                prop_name=node.name,
                frozen_dataclass=frozen,
                disposition=disposition,
                reliance_adjacent_name=bool(_AUTHORITY_NAME_RE.search(node.name)),
                body_lines=(node.end_lineno or node.lineno) - node.lineno + 1,
                side_effect_hints=side_hints,
                reasons=reasons,
            )
        )


def _scan_file(path: Path, repo_root: Path) -> tuple[list[PropertyRecord], str | None]:
    rel = path.relative_to(repo_root).as_posix()
    try:
        text = path.read_text(encoding="utf-8")
        tree = ast.parse(text, filename=str(path))
    except SyntaxError as exc:
        return [], f"syntax_error:{rel}:{exc.lineno}"
    visitor = _PropertyVisitor(path=rel, source_lines=text.splitlines())
    visitor.visit(tree)
    return visitor.records, None


def _scan_roots(roots: tuple[Path, ...], repo_root: Path) -> dict[str, object]:
    records: list[PropertyRecord] = []
    residuals: list[str] = []
    cached_property_hits: list[str] = []
    custom_descriptor_hits: list[str] = []
    getattribute_hits: list[str] = []

    for root in roots:
        if not root.exists():
            residuals.append(f"missing_root:{root}")
            continue
        for path in sorted(root.rglob("*.py")):
            rel = path.relative_to(repo_root).as_posix()
            text = path.read_text(encoding="utf-8")
            if "cached_property" in text:
                cached_property_hits.append(rel)
            if re.search(r"def __get__|def __set__|def __delete__", text):
                custom_descriptor_hits.append(rel)
            if re.search(r"def __getattribute__|def __getattr__", text):
                getattribute_hits.append(rel)
            file_records, residual = _scan_file(path, repo_root)
            if residual:
                residuals.append(residual)
            records.extend(file_records)

    disposition_counts = Counter(r.disposition for r in records)
    frozen_with_prop = sum(1 for r in records if r.frozen_dataclass)
    authority_adjacent = [r for r in records if r.disposition == "AUTHORITY_ADJACENT"]
    side_effect = [r for r in records if r.side_effect_hints]

    return {
        "schema_id": SCHEMA_ID,
        "schema_version": SCHEMA_VERSION,
        "property_count": len(records),
        "property_files": len({r.path for r in records}),
        "frozen_dataclass_property_count": frozen_with_prop,
        "disposition_counts": dict(sorted(disposition_counts.items())),
        "cached_property_files": sorted(set(cached_property_hits)),
        "custom_descriptor_files": sorted(set(custom_descriptor_hits)),
        "getattribute_files": sorted(set(getattribute_hits)),
        "authority_adjacent_properties": [asdict(r) for r in authority_adjacent[:40]],
        "authority_adjacent_total": len(authority_adjacent),
        "side_effect_hint_properties": [asdict(r) for r in side_effect[:20]],
        "side_effect_hint_total": len(side_effect),
        "residuals": residuals,
        "records_sample": [asdict(r) for r in records[:15]],
    }


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--json",
        action="store_true",
        help="Emit full JSON report to stdout",
    )
    parser.add_argument(
        "--repo-root",
        type=Path,
        default=_REPO_ROOT,
        help="Repository root (default: parent of scripts/)",
    )
    args = parser.parse_args()
    report = _scan_roots(_DEFAULT_ROOTS, args.repo_root)
    if args.json:
        print(json.dumps(report, indent=2, sort_keys=True))
    else:
        print(f"properties: {report['property_count']} in {report['property_files']} files")
        print(f"frozen-dataclass properties: {report['frozen_dataclass_property_count']}")
        print("dispositions:", report["disposition_counts"])
        print(f"cached_property files: {len(report['cached_property_files'])}")
        print(f"custom descriptor files: {len(report['custom_descriptor_files'])}")
        print(f"__getattribute__/__getattr__ files: {len(report['getattribute_files'])}")
        print(f"authority-adjacent: {report['authority_adjacent_total']}")
        print(f"side-effect hints: {report['side_effect_hint_total']}")
        if report["residuals"]:
            print("residuals:", report["residuals"])
    return 1 if report["residuals"] else 0


if __name__ == "__main__":
    sys.exit(main())
