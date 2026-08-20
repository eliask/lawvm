#!/usr/bin/env python3
"""Census explicit ``match_args=False`` on semantic-profile ``@dataclass`` carriers.

Scans semantic-profile roots (core + substrate) for ``@dataclass`` declarations
that omit ``match_args=False`` or set ``match_args=True``. Observation and
gate shared scanner — does not authorize replay.

Companion ratchet: ``tests/test_match_args_discipline_ratchet.py``.
Spec: ``notes/LAWVM_PYTHON_LANGUAGE_AND_EXECUTION_STANDARD.md`` (PY-142 profile).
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
SEMANTIC_PROFILE_ROOTS = (
    _REPO_ROOT / "src" / "lawvm" / "core",
    _REPO_ROOT / "src" / "lawvm" / "substrate",
)

SCHEMA_ID = "lawvm.match_args_discipline_inventory"
SCHEMA_VERSION = 1


@dataclass(frozen=True, slots=True)
class MatchArgsDataclassRecord:
    path: str
    line: int
    class_name: str
    explicit_match_args: bool
    match_args_value: bool | None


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


def dataclass_match_args(class_node: ast.ClassDef) -> tuple[bool, bool, bool | None]:
    """Return ``(is_dataclass, explicit_match_args, match_args_value)``."""
    for deco in class_node.decorator_list:
        name = _decorator_name(deco)
        if name not in {"dataclass", "dataclasses.dataclass"}:
            continue
        if not isinstance(deco, ast.Call):
            return True, False, None
        for keyword in deco.keywords:
            if keyword.arg == "match_args":
                if isinstance(keyword.value, ast.Constant) and isinstance(
                    keyword.value.value, bool
                ):
                    return True, True, keyword.value.value
                return True, True, None
        return True, False, None
    return False, False, None


def scan_match_args_source(
    text: str, *, rel_path: str = "<synthetic>"
) -> list[MatchArgsDataclassRecord]:
    try:
        tree = ast.parse(text)
    except SyntaxError:  # pragma: no cover - defensive
        return []
    rows: list[MatchArgsDataclassRecord] = []
    for node in ast.walk(tree):
        if not isinstance(node, ast.ClassDef):
            continue
        is_dataclass, explicit, value = dataclass_match_args(node)
        if not is_dataclass:
            continue
        rows.append(
            MatchArgsDataclassRecord(
                path=rel_path,
                line=node.lineno,
                class_name=node.name,
                explicit_match_args=explicit,
                match_args_value=value,
            )
        )
    return rows


def scan_match_args_tree(
    roots: tuple[Path, ...] = SEMANTIC_PROFILE_ROOTS,
    *,
    repo_root: Path = _REPO_ROOT,
) -> list[MatchArgsDataclassRecord]:
    rows: list[MatchArgsDataclassRecord] = []
    for root in roots:
        if not root.exists():
            continue
        for path in sorted(root.rglob("*.py")):
            rel = path.relative_to(repo_root).as_posix()
            rows.extend(
                scan_match_args_source(path.read_text(encoding="utf-8"), rel_path=rel)
            )
    return rows


def missing_match_args_counts(
    rows: list[MatchArgsDataclassRecord],
) -> dict[str, int]:
    counts: dict[str, int] = {}
    for row in rows:
        if row.explicit_match_args and row.match_args_value is False:
            continue
        if row.explicit_match_args and row.match_args_value is True:
            continue
        if not row.explicit_match_args:
            counts[row.path] = counts.get(row.path, 0) + 1
    return counts


def match_args_true_rows(
    rows: list[MatchArgsDataclassRecord],
) -> list[MatchArgsDataclassRecord]:
    return [
        row
        for row in rows
        if row.explicit_match_args and row.match_args_value is True
    ]


def scan_semantic_profile_missing_match_args(
    repo_root: Path = _REPO_ROOT,
) -> dict[str, int]:
    rows = scan_match_args_tree(SEMANTIC_PROFILE_ROOTS, repo_root=repo_root)
    return missing_match_args_counts(rows)


def _inventory_report(repo_root: Path) -> dict[str, object]:
    rows = scan_match_args_tree(SEMANTIC_PROFILE_ROOTS, repo_root=repo_root)
    missing = missing_match_args_counts(rows)
    true_rows = match_args_true_rows(rows)
    explicit_false = sum(
        1
        for row in rows
        if row.explicit_match_args and row.match_args_value is False
    )
    return {
        "schema_id": SCHEMA_ID,
        "schema_version": SCHEMA_VERSION,
        "scan_roots": [
            str(p.relative_to(repo_root)) for p in SEMANTIC_PROFILE_ROOTS
        ],
        "dataclass_count": len(rows),
        "explicit_match_args_false": explicit_false,
        "explicit_match_args_true": len(true_rows),
        "missing_match_args": sum(missing.values()),
        "missing_match_args_by_file": dict(sorted(missing.items())),
        "match_args_true_sample": [asdict(row) for row in true_rows[:10]],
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
    report = _inventory_report(args.repo_root)
    if args.json:
        print(json.dumps(report, indent=2, sort_keys=True))
    else:
        print("scan roots:", report["scan_roots"])
        print("dataclasses:", report["dataclass_count"])
        print(
            "match_args:",
            f"explicit_false={report['explicit_match_args_false']}",
            f"explicit_true={report['explicit_match_args_true']}",
            f"missing={report['missing_match_args']}",
        )
        by_file = report["missing_match_args_by_file"]
        assert isinstance(by_file, dict)
        top = Counter(by_file).most_common(5)
        if top:
            print("top missing-by-file:", top)
    return 0


if __name__ == "__main__":
    sys.exit(main())
