#!/usr/bin/env python3
"""Numeric conversion-protocol census for WAVE5 P-11 / TASK-202.

Scans semantic-profile roots (core + substrate) for ``int(...)``, ``float(...)``,
and ``round(...)`` call sites. Classifies owned string→int parses
(``BANKED_PARSE``: hex digest, regex ``.group(...)``, digit-name locals) vs
residual coercion that invokes ``__int__`` / ``__index__`` / ``__float__`` /
``__round__`` on arbitrary objects (``UNTYPED_COERCE``).

Packet1 #6 ``isinstance(..., int)`` residual is already closed — this inventory
does not re-census isinstance. Evidence only; does not authorize replay or
amend ``notes/LAWVM_PYTHON_*``.
"""

from __future__ import annotations

import argparse
import ast
import json
import re
import sys
from collections import Counter
from collections.abc import Mapping
from dataclasses import asdict, dataclass
from pathlib import Path

_REPO_ROOT = Path(__file__).resolve().parents[1]
_DEFAULT_ROOTS = (
    _REPO_ROOT / "src" / "lawvm" / "core",
    _REPO_ROOT / "src" / "lawvm" / "substrate",
)
SEMANTIC_PROFILE_ROOTS = _DEFAULT_ROOTS

SCHEMA_ID = "lawvm.numeric_conversion_inventory"
SCHEMA_VERSION = 1
BASELINE_PATH = Path("tests/data/numeric_conversion_untyped_coerce_baseline.json")

PATTERNS = (
    "int_call",
    "float_call",
    "round_call",
)

DISPOSITIONS = (
    "BANKED_PARSE",
    "UNTYPED_COERCE",
)

_DIGIT_NAME_RE = re.compile(r"(?i)digit")


@dataclass(frozen=True, slots=True)
class ConversionSite:
    key: str
    path: str
    line: int
    pattern: str
    disposition: str
    detail: str


@dataclass(frozen=True, slots=True)
class InventoryResidual:
    kind: str
    path: str
    detail: str


class NumericConversionCurtainError(RuntimeError):
    """Raised when the numeric-conversion curtain gate fails."""


def _call_name(func: ast.expr) -> str:
    if isinstance(func, ast.Name):
        return func.id
    if isinstance(func, ast.Attribute):
        base = _call_name(func.value)
        return f"{base}.{func.attr}" if base else func.attr
    return ""


def _snippet(source_lines: list[str], node: ast.expr | ast.stmt) -> str:
    start = node.lineno - 1
    end = (node.end_lineno or node.lineno) - 1
    return "\n".join(source_lines[start : end + 1]).strip()[:240]


def _has_base_16(node: ast.Call) -> bool:
    if len(node.args) >= 2:
        base = node.args[1]
        if isinstance(base, ast.Constant) and base.value == 16:
            return True
    for kw in node.keywords:
        if kw.arg == "base" and isinstance(kw.value, ast.Constant) and kw.value.value == 16:
            return True
    return False


def _is_group_call(arg: ast.expr) -> bool:
    if not isinstance(arg, ast.Call):
        return False
    return isinstance(arg.func, ast.Attribute) and arg.func.attr == "group"


def _is_digit_name(arg: ast.expr) -> bool:
    return isinstance(arg, ast.Name) and bool(_DIGIT_NAME_RE.search(arg.id))


def _is_digit_string_constant(arg: ast.expr) -> bool:
    if isinstance(arg, ast.Constant) and isinstance(arg.value, str):
        return bool(arg.value) and arg.value.isdigit()
    return False


def _classify_int_call(node: ast.Call) -> str:
    """Owned parse vs untyped coerce for ``int(...)``."""
    if not node.args:
        return "UNTYPED_COERCE"
    if _has_base_16(node):
        return "BANKED_PARSE"
    arg = node.args[0]
    if _is_group_call(arg) or _is_digit_name(arg) or _is_digit_string_constant(arg):
        return "BANKED_PARSE"
    return "UNTYPED_COERCE"


def _classify_call(name: str, node: ast.Call) -> str:
    if name == "int":
        return _classify_int_call(node)
    # float()/round() always invoke conversion protocols on the argument.
    return "UNTYPED_COERCE"


def _pattern_for_name(name: str) -> str | None:
    if name in {"int", "builtins.int"}:
        return "int_call"
    if name in {"float", "builtins.float"}:
        return "float_call"
    if name in {"round", "builtins.round"}:
        return "round_call"
    return None


class _ConversionVisitor(ast.NodeVisitor):
    def __init__(self, *, path: str, source_lines: list[str]) -> None:
        self.path = path
        self.source_lines = source_lines
        self.records: list[ConversionSite] = []

    def visit_Call(self, node: ast.Call) -> None:
        name = _call_name(node.func)
        pattern = _pattern_for_name(name)
        if pattern is not None:
            disposition = _classify_call(
                "int" if pattern == "int_call" else name.split(".")[-1],
                node,
            )
            detail = _snippet(self.source_lines, node)
            self.records.append(
                ConversionSite(
                    key=f"{self.path}:{node.lineno}:{pattern}:{disposition}",
                    path=self.path,
                    line=node.lineno,
                    pattern=pattern,
                    disposition=disposition,
                    detail=detail,
                )
            )
        self.generic_visit(node)


def scan_source(*, rel_path: str, text: str) -> tuple[list[ConversionSite], InventoryResidual | None]:
    try:
        tree = ast.parse(text, filename=rel_path)
    except SyntaxError as exc:
        return [], InventoryResidual(
            kind="parse_failure",
            path=rel_path,
            detail=str(exc)[:240],
        )
    visitor = _ConversionVisitor(path=rel_path, source_lines=text.splitlines())
    visitor.visit(tree)
    return visitor.records, None


def _scan_file(path: Path, repo_root: Path) -> tuple[list[ConversionSite], InventoryResidual | None]:
    rel = path.relative_to(repo_root).as_posix()
    text = path.read_text(encoding="utf-8")
    return scan_source(rel_path=rel, text=text)


def scan_conversion_sites(
    repo_root: Path,
    *,
    roots: tuple[Path, ...] | None = None,
) -> tuple[list[ConversionSite], list[InventoryResidual]]:
    scan_roots = roots or SEMANTIC_PROFILE_ROOTS
    records: list[ConversionSite] = []
    residuals: list[InventoryResidual] = []
    for root in scan_roots:
        if not root.exists():
            residuals.append(
                InventoryResidual(kind="missing_root", path=str(root), detail="absent")
            )
            continue
        for path in sorted(root.rglob("*.py")):
            file_records, residual = _scan_file(path, repo_root)
            records.extend(file_records)
            if residual is not None:
                residuals.append(residual)
    return records, residuals


def untyped_coerce_sites(
    repo_root: Path,
    *,
    roots: tuple[Path, ...] | None = None,
) -> list[ConversionSite]:
    records, _residuals = scan_conversion_sites(repo_root, roots=roots)
    return [r for r in records if r.disposition == "UNTYPED_COERCE"]


def untyped_coerce_counts(
    repo_root: Path,
    *,
    roots: tuple[Path, ...] | None = None,
) -> dict[str, int]:
    """Per-file counts of ``UNTYPED_COERCE`` conversion sites (shrink-only)."""
    sites = untyped_coerce_sites(repo_root, roots=roots)
    counts = Counter(site.path for site in sites)
    return dict(sorted(counts.items()))


def bankable_site_keys(sites: list[ConversionSite]) -> list[str]:
    return sorted(s.key for s in sites if s.disposition == "UNTYPED_COERCE")


def hard_zero_residuals(
    residuals: list[InventoryResidual],
) -> list[InventoryResidual]:
    return [r for r in residuals if r.kind == "parse_failure"]


def build_report(
    repo_root: Path,
    *,
    roots: tuple[Path, ...] | None = None,
) -> dict[str, object]:
    records, residuals = scan_conversion_sites(repo_root, roots=roots)
    pattern_counts = Counter(r.pattern for r in records)
    disposition_counts = Counter(r.disposition for r in records)
    untyped = [r for r in records if r.disposition == "UNTYPED_COERCE"]
    banked = [r for r in records if r.disposition == "BANKED_PARSE"]
    return {
        "schema_id": SCHEMA_ID,
        "schema_version": SCHEMA_VERSION,
        "site_count": len(records),
        "file_count": len({r.path for r in records}),
        "pattern_counts": dict(sorted(pattern_counts.items())),
        "disposition_counts": dict(sorted(disposition_counts.items())),
        "untyped_coerce_count": len(untyped),
        "banked_parse_count": len(banked),
        "untyped_coerce_per_file": untyped_coerce_counts(repo_root, roots=roots),
        "untyped_coerce_site_keys": bankable_site_keys(records),
        "untyped_coerce_sample": [asdict(r) for r in untyped[:25]],
        "banked_parse_sample": [asdict(r) for r in banked[:15]],
        "residuals": [asdict(r) for r in residuals],
    }


def baseline_payload(
    repo_root: Path,
    *,
    roots: tuple[Path, ...] | None = None,
) -> dict[str, object]:
    scan_roots = roots or SEMANTIC_PROFILE_ROOTS
    per_file = untyped_coerce_counts(repo_root, roots=scan_roots)
    return {
        "_doc": (
            "Shrink-only UNTYPED_COERCE numeric conversion ratchet for semantic "
            "profile roots (core + substrate). int()/float()/round() sites that "
            "are not owned hex/group/digit parses. Per-file counts may only FALL. "
            "BANKED_PARSE (hex base-16, regex .group, digit-name locals) is "
            "owned and not banked as debt. Regenerate: `uv run python "
            "scripts/inventory_numeric_conversion.py --update-baseline`. "
            "Does not reopen isinstance residual; does not authorize replay."
        ),
        "schema_id": SCHEMA_ID,
        "schema_version": SCHEMA_VERSION,
        "scan_roots": [
            root.relative_to(repo_root).as_posix() for root in scan_roots
        ],
        "untyped_coerce_counts": per_file,
        "total_untyped_coerce": sum(per_file.values()),
    }


def load_baseline(path: Path) -> dict[str, object]:
    payload = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(payload, dict):
        raise NumericConversionCurtainError("baseline must be a JSON object")
    return {str(k): v for k, v in payload.items()}


def evaluate_against_baseline(
    repo_root: Path,
    baseline: Mapping[str, object],
    *,
    roots: tuple[Path, ...] | None = None,
) -> None:
    _records, residuals = scan_conversion_sites(repo_root, roots=roots)
    hard = hard_zero_residuals(residuals)
    if hard:
        raise NumericConversionCurtainError(
            "Hard-zero residuals:\n"
            + "\n".join(f"  {r.kind} {r.path} {r.detail}" for r in hard)
        )
    allowed_raw = baseline.get("untyped_coerce_counts", {})
    if not isinstance(allowed_raw, dict):
        raise NumericConversionCurtainError("baseline untyped_coerce_counts must be a dict")
    allowed = {str(k): int(v) for k, v in allowed_raw.items() if isinstance(v, int)}
    current = untyped_coerce_counts(repo_root, roots=roots)
    increases = [
        f"  {rel}: {count} UNTYPED_COERCE site(s) (baseline {allowed.get(rel, 0)})"
        for rel, count in sorted(current.items())
        if count > allowed.get(rel, 0)
    ]
    if increases:
        raise NumericConversionCurtainError(
            "NEW UNTYPED_COERCE int()/float()/round() under core + substrate:\n"
            + "\n".join(increases)
            + "\n\nPrefer type(x) is int admission for counts/ordinals; "
            "do not rely on int(x) / int(True)==1."
        )
    decreases = [
        f"  {rel}: now {current.get(rel, 0)} (baseline {a})"
        for rel, a in sorted(allowed.items())
        if current.get(rel, 0) < a
    ]
    if decreases:
        raise NumericConversionCurtainError(
            "UNTYPED_COERCE count DROPPED — lower the baseline:\n"
            + "\n".join(decreases)
            + "\n\n  uv run python scripts/inventory_numeric_conversion.py "
            "--update-baseline"
        )


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--json", action="store_true")
    parser.add_argument("--update-baseline", action="store_true")
    parser.add_argument("--gate", action="store_true")
    parser.add_argument(
        "--baseline",
        type=Path,
        default=_REPO_ROOT / BASELINE_PATH,
    )
    parser.add_argument(
        "--root",
        action="append",
        type=Path,
        help="Scan root (repeatable); defaults to core+substrate",
    )
    args = parser.parse_args(argv)
    roots = tuple(args.root) if args.root else None

    if args.update_baseline:
        hard = hard_zero_residuals(scan_conversion_sites(_REPO_ROOT, roots=roots)[1])
        if hard:
            raise SystemExit(f"Refusing to bank hard-zero residuals: {hard}")
        payload = baseline_payload(_REPO_ROOT, roots=roots)
        args.baseline.write_text(
            json.dumps(payload, indent=2, sort_keys=True) + "\n",
            encoding="utf-8",
        )
        print(
            f"wrote {args.baseline} "
            f"(total_untyped_coerce={payload['total_untyped_coerce']})"
        )
        return 0

    if args.gate:
        baseline = load_baseline(args.baseline)
        evaluate_against_baseline(_REPO_ROOT, baseline, roots=roots)
        print(
            f"numeric_conversion gate clear "
            f"(untyped={sum(untyped_coerce_counts(_REPO_ROOT, roots=roots).values())})"
        )
        return 0

    report = build_report(_REPO_ROOT, roots=roots)
    if args.json:
        print(json.dumps(report, indent=2, sort_keys=True))
    else:
        print(f"schema: {report['schema_id']} v{report['schema_version']}")
        print(f"sites: {report['site_count']} in {report['file_count']} files")
        print(f"BANKED_PARSE: {report['banked_parse_count']}")
        print(f"UNTYPED_COERCE: {report['untyped_coerce_count']}")
        print("pattern_counts:")
        pattern_counts = report["pattern_counts"]
        assert isinstance(pattern_counts, dict)
        for key, count in pattern_counts.items():
            print(f"  {key}: {count}")
        print("disposition_counts:")
        disposition_counts = report["disposition_counts"]
        assert isinstance(disposition_counts, dict)
        for key, count in disposition_counts.items():
            print(f"  {key}: {count}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
