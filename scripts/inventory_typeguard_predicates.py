#!/usr/bin/env python3
"""TypeGuard / TypeIs predicate census + curtain (Packet1 #4 / PY-143).

AST scan for annotated narrowing predicates in ``src/lawvm/core`` and
``src/lawvm/substrate``, heuristic qualification buckets, and a shrink-only
bank for existing sites.

Hard-zero (never banked as new debt without review):
  - parse failures
  - ``OVERCLAIMED_MAPPING_VALUE`` — ``TypeGuard[Mapping[str, T]]`` /
    ``TypeIs[...]`` where ``T`` is more precise than JsonValue/Any/object and
    the body does not walk values (unqualified narrowing used as validation)

All other annotated TypeGuard/TypeIs sites are banked shrink-only. Evidence
only — does not authorize replay or amend the standard.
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

QUAL_BUCKETS = (
    "EXACT_TYPE_DISPATCH",  # type(x) is T / closed tuple of exact types
    "CLOSED_VOCAB",  # exact str + membership in closed set
    "RECURSIVE_JSON_SHAPE",  # recursive json-value structural check
    "PROTOCOL_TYPEIS",  # TypeIs + runtime_checkable Protocol/isinstance
    "MAPPING_ISINSTANCE",  # isinstance(..., Mapping) shape prefilter
    "OVERCLAIMED_MAPPING_VALUE",  # Mapping[str, T] claim without value walk
    "OTHER",
)

SCHEMA_ID = "lawvm.typeguard_predicate_inventory"
SCHEMA_VERSION = 2
BASELINE_SCHEMA_ID = "lawvm.typeguard_predicate_baseline"
BASELINE_PATH = Path("tests/data/typeguard_predicate_baseline.json")

_HARD_ZERO_RESIDUAL_KINDS = frozenset({"parse_failure"})
_HARD_ZERO_QUALIFICATIONS = frozenset({"OVERCLAIMED_MAPPING_VALUE"})

_VALUE_WALK_HINTS = (
    "all(",
    "any(",
    "for ",
    ".values()",
    ".items()",
    "isinstance(",
    "type(",
)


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

    @property
    def bank_key(self) -> str:
        """Stable shrink-only key (path:name — line moves are inert)."""
        return f"{self.path}:{self.name}"


@dataclass(frozen=True, slots=True)
class InventoryResidual:
    kind: str
    path: str
    detail: str


class TypeGuardCurtainError(RuntimeError):
    """Raised when the TypeGuard/TypeIs curtain gate fails."""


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


def _summarize_body(node: ast.FunctionDef | ast.AsyncFunctionDef) -> str:
    """Prefer a non-trivial return expression from the function body."""
    returns: list[str] = []
    for child in ast.walk(node):
        if isinstance(child, ast.Return) and child.value is not None:
            text = ast.unparse(child.value)
            returns.append(text)
            if text not in {"False", "True", "None"}:
                return text[:200]
    if returns:
        # Prefer True over False when both exist (guard shape).
        for text in returns:
            if text == "True":
                return text
        return returns[0][:200]
    return ""


def _body_source(node: ast.FunctionDef | ast.AsyncFunctionDef) -> str:
    return ast.unparse(node)


def _mapping_value_type(target: str) -> str | None:
    """Extract ``T`` from ``Mapping[str, T]`` / ``collections.abc.Mapping[str, T]``."""
    match = re.search(
        r"(?:collections\.abc\.)?Mapping\[\s*str\s*,\s*(.+)\s*\]\s*$",
        target,
        re.I,
    )
    if match is None:
        return None
    return match.group(1).strip()


def _is_loose_mapping_value(value_type: str) -> bool:
    loose = {
        "JsonValue",
        "object",
        "Any",
        "typing.Any",
        "Json",
        "JSON",
    }
    return value_type in loose or value_type.endswith("JsonValue")


def _body_walks_mapping_values(body_src: str, summary: str) -> bool:
    combined = f"{body_src}\n{summary}"
    # Pure isinstance(x, Mapping) alone never validates values.
    if re.fullmatch(r"isinstance\s*\(\s*\w+\s*,\s*Mapping\s*\)", summary.strip()):
        return False
    return any(hint in combined for hint in _VALUE_WALK_HINTS if hint != "isinstance(")


def _classify(
    kind: str,
    target: str,
    summary: str,
    body_src: str,
    *,
    uses_type_is: bool,
    uses_isinstance: bool,
) -> tuple[str, tuple[str, ...]]:
    reasons: list[str] = []
    lower = summary.lower()
    body_lower = body_src.lower()

    mapping_value = _mapping_value_type(target)
    if mapping_value is not None and uses_isinstance and "mapping" in body_lower:
        if not _is_loose_mapping_value(mapping_value) and not _body_walks_mapping_values(
            body_src, summary
        ):
            reasons.append(
                f"TypeGuard claims Mapping[str, {mapping_value}] without value walk"
            )
            return ("OVERCLAIMED_MAPPING_VALUE", tuple(reasons))
        reasons.append("isinstance Mapping — admits ABC/custom mapping subclasses")
        if not _is_loose_mapping_value(mapping_value):
            reasons.append("generic value parameter not validated at guard site")
        return ("MAPPING_ISINSTANCE", tuple(reasons))

    if kind == "TypeIs" and ("protocol" in target.lower() or "isinstance" in lower):
        reasons.append("TypeIs on protocol/isinstance surface")
        return ("PROTOCOL_TYPEIS", tuple(reasons))
    # Closed vocab: exact scalar species + membership (before bare type-is dispatch).
    if re.search(r"\btype\s*\([^)]+\)\s+is\s+\w+", summary) and " in " in summary:
        reasons.append("exact scalar + closed vocabulary")
        return ("CLOSED_VOCAB", tuple(reasons))
    if "type(" in lower and (
        re.search(r"\btype\s*\([^)]+\)\s+is\b", summary)
        or re.search(r"\btype\s*\([^)]+\)\s+in\b", summary)
    ):
        reasons.append("exact runtime type dispatch")
        return ("EXACT_TYPE_DISPATCH", tuple(reasons))
    if uses_isinstance and "mapping" in lower:
        reasons.append("isinstance Mapping — admits ABC/custom mapping subclasses")
        return ("MAPPING_ISINSTANCE", tuple(reasons))
    if (
        "_is_json_value" in body_lower
        or "jsonvalue" in target.lower()
        or (
            "isinstance" in body_lower
            and ("mapping" in body_lower or "list" in body_lower or "tuple" in body_lower)
        )
    ):
        if (
            "json" in target.lower()
            or "recursive" in body_lower
            or "_is_json_value" in body_lower
            or "Mapping" in body_src
        ):
            reasons.append("recursive JSON shape predicate")
            return ("RECURSIVE_JSON_SHAPE", tuple(reasons))
    if uses_type_is and " in " in summary:
        reasons.append("exact scalar + closed vocabulary")
        return ("CLOSED_VOCAB", tuple(reasons))
    return ("OTHER", tuple(reasons or ("unclassified",)))


def scan_source(
    *, rel_path: str, text: str
) -> tuple[list[PredicateRecord], InventoryResidual | None]:
    try:
        tree = ast.parse(text, filename=rel_path)
    except SyntaxError as exc:
        return [], InventoryResidual(
            kind="parse_failure", path=rel_path, detail=str(exc)
        )

    out: list[PredicateRecord] = []
    for node in ast.walk(tree):
        if not isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            continue
        kind, target = _annotation_target(node.returns)
        if kind not in {"TypeGuard", "TypeIs"}:
            continue
        summary = _summarize_body(node)
        body_src = _body_source(node)
        uses_type_is = bool(re.search(r"\btype\s*\(", summary + "\n" + body_src))
        uses_isinstance = "isinstance(" in body_src
        uses_protocol = "Protocol" in target or "Like" in target
        qual, reasons = _classify(
            kind,
            target,
            summary,
            body_src,
            uses_type_is=uses_type_is,
            uses_isinstance=uses_isinstance,
        )
        out.append(
            PredicateRecord(
                key=f"{rel_path}:{node.lineno}:{node.name}",
                path=rel_path,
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
    return out, None


def _scan_file(path: Path, repo_root: Path) -> tuple[list[PredicateRecord], InventoryResidual | None]:
    rel = str(path.relative_to(repo_root))
    try:
        text = path.read_text(encoding="utf-8")
    except OSError as exc:
        return [], InventoryResidual(kind="parse_failure", path=rel, detail=str(exc))
    return scan_source(rel_path=rel, text=text)


def scan_tree(
    roots: tuple[Path, ...] = _DEFAULT_ROOTS,
    *,
    repo_root: Path = _REPO_ROOT,
) -> tuple[list[PredicateRecord], list[InventoryResidual]]:
    records: list[PredicateRecord] = []
    residuals: list[InventoryResidual] = []
    for root in roots:
        if not root.exists():
            continue
        for path in sorted(root.rglob("*.py")):
            file_records, residual = _scan_file(path, repo_root)
            records.extend(file_records)
            if residual is not None:
                residuals.append(residual)
    return records, residuals


def bankable_site_keys(records: list[PredicateRecord]) -> list[str]:
    """All annotated TypeGuard/TypeIs sites (including overclaimed debt)."""
    return sorted({r.bank_key for r in records})


def hard_zero_residuals(residuals: list[InventoryResidual]) -> list[InventoryResidual]:
    return [r for r in residuals if r.kind in _HARD_ZERO_RESIDUAL_KINDS]


def overclaimed_mapping_hits(records: list[PredicateRecord]) -> list[PredicateRecord]:
    return [r for r in records if r.qualification in _HARD_ZERO_QUALIFICATIONS]


def load_baseline(path: Path) -> dict[str, object]:
    payload = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(payload, dict):
        raise TypeError(f"baseline must be an object: {path}")
    return payload


def baseline_payload(
    records: list[PredicateRecord],
    *,
    site_notes: dict[str, str] | None = None,
) -> dict[str, object]:
    return {
        "_doc": (
            "Shrink-only banked TypeGuard/TypeIs predicates in core+substrate "
            "(PY-143 / Packet1 #4). OVERCLAIMED_MAPPING_VALUE sites are banked "
            "debt (do not mass-rewrite); new unbanked sites and parse failures "
            "fail. Regenerate with "
            "`uv run python scripts/inventory_typeguard_predicates.py "
            "--update-baseline`. Does not authorize replay."
        ),
        "schema_id": BASELINE_SCHEMA_ID,
        "schema_version": SCHEMA_VERSION,
        "banked_sites": bankable_site_keys(records),
        "qualification_counts": dict(
            sorted(Counter(r.qualification for r in records).items())
        ),
        "kind_counts": dict(sorted(Counter(r.kind for r in records).items())),
        "overclaimed_mapping_sites": sorted(
            r.bank_key for r in overclaimed_mapping_hits(records)
        ),
        "site_notes": site_notes or {},
    }


def evaluate_against_baseline(
    records: list[PredicateRecord],
    residuals: list[InventoryResidual],
    baseline: dict[str, object],
) -> None:
    hard_r = hard_zero_residuals(residuals)
    if hard_r:
        raise TypeGuardCurtainError(
            "Hard-zero residuals:\n"
            + "\n".join(f"  {r.kind} {r.path} {r.detail}" for r in hard_r)
        )
    banked_raw = baseline.get("banked_sites", [])
    if not isinstance(banked_raw, list):
        raise TypeGuardCurtainError("baseline banked_sites must be a list")
    banked = {str(item) for item in banked_raw}
    current = set(bankable_site_keys(records))
    new = sorted(current - banked)
    if new:
        # Surface overclaim debt explicitly in the failure message.
        overclaim_new = [
            r.bank_key
            for r in overclaimed_mapping_hits(records)
            if r.bank_key in set(new)
        ]
        detail = "New unbanked TypeGuard/TypeIs sites:\n  " + "\n  ".join(new)
        if overclaim_new:
            detail += (
                "\nUnqualified Mapping[str, T] narrowing (hard debt class):\n  "
                + "\n  ".join(overclaim_new)
            )
        raise TypeGuardCurtainError(detail)
    stale = sorted(banked - current)
    if stale:
        raise TypeGuardCurtainError(
            "Baseline lists paid-down TypeGuard/TypeIs sites — shrink it:\n  "
            + "\n  ".join(stale)
        )


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "roots",
        nargs="*",
        type=Path,
        default=list(_DEFAULT_ROOTS),
        help="Roots to scan (default: core + substrate)",
    )
    parser.add_argument("--json", action="store_true", help="Emit JSON report")
    parser.add_argument(
        "--update-baseline",
        action="store_true",
        help="Rewrite shrink-only baseline from current scan",
    )
    parser.add_argument(
        "--check",
        action="store_true",
        help="Evaluate current scan against the baseline (curtain gate)",
    )
    parser.add_argument(
        "--baseline",
        type=Path,
        default=_REPO_ROOT / BASELINE_PATH,
    )
    args = parser.parse_args(argv)

    records, residuals = scan_tree(tuple(args.roots), repo_root=_REPO_ROOT)
    notes = {
        r.bank_key: (
            f"{r.kind}[{r.target}] -> {r.qualification}; "
            f"impl={r.impl_summary!r}; reasons={list(r.reasons)}"
        )
        for r in records
    }

    if args.update_baseline:
        if hard_zero_residuals(residuals):
            raise SystemExit(
                f"Refusing to bank hard-zero residuals: {hard_zero_residuals(residuals)}"
            )
        payload = baseline_payload(records, site_notes=notes)
        args.baseline.write_text(
            json.dumps(payload, indent=2, sort_keys=True) + "\n",
            encoding="utf-8",
        )
        banked = payload["banked_sites"]
        overclaimed = payload["overclaimed_mapping_sites"]
        assert isinstance(banked, list)
        assert isinstance(overclaimed, list)
        print(
            f"wrote {args.baseline} (banked={len(banked)}, "
            f"overclaimed={len(overclaimed)})"
        )
        return 0

    if args.check:
        baseline = load_baseline(args.baseline)
        try:
            evaluate_against_baseline(records, residuals, baseline)
        except TypeGuardCurtainError as exc:
            print(exc, file=sys.stderr)
            return 1
        print(
            f"typeguard curtain clear "
            f"(banked={len(bankable_site_keys(records))}, "
            f"overclaimed={len(overclaimed_mapping_hits(records))})"
        )
        return 0

    counts = Counter(r.qualification for r in records)
    kind_counts = Counter(r.kind for r in records)
    payload = {
        "schema_id": SCHEMA_ID,
        "schema_version": SCHEMA_VERSION,
        "predicates": [asdict(r) for r in records],
        "counts": dict(counts),
        "kind_counts": dict(kind_counts),
        "residuals": [asdict(r) for r in residuals],
        "overclaimed_mapping_sites": [
            r.bank_key for r in overclaimed_mapping_hits(records)
        ],
    }
    if args.json:
        json.dump(payload, sys.stdout, indent=2, sort_keys=True)
        sys.stdout.write("\n")
        return 0

    print(f"schema: {SCHEMA_ID} v{SCHEMA_VERSION}")
    print(f"predicates: {len(records)}")
    print(
        f"TypeGuard: {kind_counts.get('TypeGuard', 0)}  "
        f"TypeIs: {kind_counts.get('TypeIs', 0)}"
    )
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
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
