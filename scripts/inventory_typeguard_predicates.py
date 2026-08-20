#!/usr/bin/env python3
"""Census TypeGuard / TypeIs predicates for TASK-103 (packet1 #4).

AST scan for annotated narrowing predicates and heuristic qualification
buckets. Evidence only — does not authorize replay or amend the standard.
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
_DEFAULT_ROOTS = (_REPO_ROOT / "src" / "lawvm",)

QUAL_BUCKETS = (
    "EXACT_TYPE_DISPATCH",  # type(x) is T / closed tuple of exact types
    "CLOSED_VOCAB",  # exact str + membership in closed set
    "RECURSIVE_JSON_SHAPE",  # recursive json-value structural check
    "PROTOCOL_TYPEIS",  # TypeIs + runtime_checkable Protocol/isinstance
    "MAPPING_ISINSTANCE",  # isinstance(..., Mapping) shape prefilter
    "OTHER",
)

SCHEMA_ID = "lawvm.typeguard_predicate_inventory"
SCHEMA_VERSION = 1


@dataclass(frozen=True, slots=True)
class PredicateRecord:
    key: str
    path: str
    line: int
    name: str
    kind: str  # TypeGuard | TypeIs
    target: str
    qualification: str
    impl_summary: str
    uses_type_is: bool
    uses_isinstance: bool
    uses_protocol: bool
    reasons: tuple[str, ...]


def _annotation_target(ann: ast.expr | None) -> tuple[str, str]:
    if ann is None:
        return ("", "")
    if isinstance(ann, ast.Subscript):
        base = ""
        if isinstance(ann.value, ast.Name):
            base = ann.value.id
        elif isinstance(ann.value, ast.Attribute):
            base = ann.value.attr
        target = ast.unparse(ann.slice)
        return (base, target)
    return (ast.unparse(ann), "")


def _summarize_body(body: list[ast.stmt]) -> str:
    for stmt in body:
        if isinstance(stmt, ast.Return) and stmt.value is not None:
            text = ast.unparse(stmt.value)
            return text[:200]
    return ""


def _classify(
    kind: str,
    target: str,
    summary: str,
    *,
    uses_type_is: bool,
    uses_isinstance: bool,
) -> tuple[str, tuple[str, ...]]:
    reasons: list[str] = []
    lower = summary.lower()
    if kind == "TypeIs" and ("protocol" in target.lower() or "isinstance" in lower):
        reasons.append("TypeIs on protocol/isinstance surface")
        return ("PROTOCOL_TYPEIS", tuple(reasons))
    if uses_type_is and not uses_isinstance:
        if " in " in summary or ".values" in lower:
            reasons.append("exact scalar + closed vocabulary")
            return ("CLOSED_VOCAB", tuple(reasons))
        if "type(" in lower and " is " in lower:
            reasons.append("exact runtime type dispatch")
            return ("EXACT_TYPE_DISPATCH", tuple(reasons))
    if uses_isinstance and "mapping" in lower:
        reasons.append("isinstance Mapping — admits ABC/custom mapping subclasses")
        if "int" in target.lower() or "str" in target.lower():
            reasons.append("generic value parameter not validated at guard site")
        return ("MAPPING_ISINSTANCE", tuple(reasons))
    if "_is_json_value" in lower or (
        uses_isinstance and ("mapping" in lower or "list" in lower or "tuple" in lower)
    ):
        if "json" in target.lower() or "recursive" in lower or "_is_json_value" in lower:
            reasons.append("recursive JSON shape predicate")
            return ("RECURSIVE_JSON_SHAPE", tuple(reasons))
    if uses_type_is:
        reasons.append("exact type is")
        return ("EXACT_TYPE_DISPATCH", tuple(reasons))
    return ("OTHER", tuple(reasons or ("unclassified",)))


def _scan_file(path: Path) -> list[PredicateRecord]:
    rel = str(path.relative_to(_REPO_ROOT))
    try:
        tree = ast.parse(path.read_text(encoding="utf-8"), filename=rel)
    except SyntaxError:
        return []
    out: list[PredicateRecord] = []
    for node in ast.walk(tree):
        if not isinstance(node, ast.FunctionDef):
            continue
        kind, target = _annotation_target(node.returns)
        if kind not in {"TypeGuard", "TypeIs"}:
            continue
        summary = _summarize_body(node.body)
        src = path.read_text(encoding="utf-8")
        uses_type_is = bool(re.search(r"\btype\s*\(", summary))
        uses_isinstance = "isinstance(" in summary
        uses_protocol = "Protocol" in target or "Like" in target
        qual, reasons = _classify(
            kind,
            target,
            summary,
            uses_type_is=uses_type_is,
            uses_isinstance=uses_isinstance,
        )
        out.append(
            PredicateRecord(
                key=f"{rel}:{node.lineno}:{node.name}",
                path=rel,
                line=node.lineno,
                name=node.name,
                kind=kind,
                target=target,
                qualification=qual,
                impl_summary=summary,
                uses_type_is=uses_type_is,
                uses_isinstance=uses_isinstance,
                uses_protocol=uses_protocol,
                reasons=reasons,
            )
        )
    return out


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "roots",
        nargs="*",
        type=Path,
        default=list(_DEFAULT_ROOTS),
        help="Roots to scan (default: src/lawvm)",
    )
    parser.add_argument(
        "--json",
        type=Path,
        help="Write machine-readable inventory JSON",
    )
    args = parser.parse_args(argv)

    records: list[PredicateRecord] = []
    for root in args.roots:
        if not root.exists():
            print(f"skip missing root: {root}", file=sys.stderr)
            continue
        for path in sorted(root.rglob("*.py")):
            records.extend(_scan_file(path))

    counts = Counter(r.qualification for r in records)
    kind_counts = Counter(r.kind for r in records)

    print(f"schema: {SCHEMA_ID} v{SCHEMA_VERSION}")
    print(f"predicates: {len(records)}")
    print(f"TypeGuard: {kind_counts.get('TypeGuard', 0)}  TypeIs: {kind_counts.get('TypeIs', 0)}")
    for bucket in QUAL_BUCKETS:
        if counts.get(bucket):
            print(f"  {bucket}: {counts[bucket]}")
    print()
    for rec in records:
        print(
            f"{rec.path}:{rec.line}  {rec.name}  {rec.kind}[{rec.target}]"
            f"  -> {rec.qualification}"
        )
        if rec.impl_summary:
            print(f"    impl: {rec.impl_summary}")

    if args.json:
        payload = {
            "schema_id": SCHEMA_ID,
            "schema_version": SCHEMA_VERSION,
            "predicates": [asdict(r) for r in records],
            "counts": dict(counts),
            "kind_counts": dict(kind_counts),
        }
        args.json.write_text(json.dumps(payload, indent=2) + "\n", encoding="utf-8")
        print(f"\nwrote {args.json}")

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
