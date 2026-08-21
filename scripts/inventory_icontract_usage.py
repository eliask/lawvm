#!/usr/bin/env python3
"""Generated semantic-profile icontract curtain inventory (PY-313 / §4.5a).

Scans modules assigned ``primary_profile == "semantic"`` under ``src/lawvm`` for
``import icontract``, ``from icontract import ...``, and ``@icontract.*``
decorators.  Joins ``scripts/inventory_python_profile_assignment.py`` for
profile assignment.

See ``notes/LAWVM_PYTHON_ENFORCEMENT_SPEC.md`` §4.5a and
``notes/LAWVM_PYTHON_LANGUAGE_AND_EXECUTION_STANDARD.md`` §2.4 (icontract forbidden
in semantic profile).
"""

import argparse
import ast
import json
import sys
from collections import Counter
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any, cast

_REPO_ROOT = Path(__file__).resolve().parents[1]

SCHEMA_ID = "lawvm.icontract_curtain"
SCHEMA_VERSION = 1

BASELINE_PATH = Path("tests/data/icontract_curtain_baseline.json")

SCAN_ROOT = Path("src/lawvm")

KNOWN_KINDS = frozenset({"import", "import_from", "decorator"})

_HARD_ZERO_RESIDUAL_KINDS = frozenset({"parse_failure", "unknown_kind"})

_ICONTRACT_DECORATOR_ATTRS = frozenset({"require", "ensure", "invariant", "snapshot"})



def _as_str_object_mapping(value: object) -> dict[str, Any] | None:
    """Narrow JSON/object dict rows for ty (isinstance alone stays Top[dict])."""
    if not isinstance(value, dict):
        return None
    return cast(dict[str, Any], value)



def _require_sized_list(payload: dict[str, object], key: str) -> list[Any]:
    value = payload[key]
    if not isinstance(value, list):
        raise TypeError(f"{key} must be a list")
    return cast(list[Any], value)


def _require_object_list(value: object) -> list[Any]:
    if not isinstance(value, list):
        raise TypeError("expected a list")
    return cast(list[Any], value)


@dataclass(frozen=True, slots=True)
class IcontractHit:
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
class IcontractResidual:
    kind: str
    module: str
    detail: str
    path: str = ""


class IcontractCurtainError(RuntimeError):
    """Raised when the icontract curtain gate fails."""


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


def _decorator_label(node: ast.AST) -> str | None:
    if isinstance(node, ast.Call):
        return _decorator_label(node.func)
    if isinstance(node, ast.Attribute):
        chain: list[str] = []
        cur: ast.AST = node
        while isinstance(cur, ast.Attribute):
            chain.append(cur.attr)
            cur = cur.value
        if isinstance(cur, ast.Name) and cur.id == "icontract":
            return ".".join(reversed(chain))
        return None
    if isinstance(node, ast.Name) and node.id in _ICONTRACT_DECORATOR_ATTRS:
        return node.id
    return None


def scan_source(*, rel_path: str, module: str, text: str) -> tuple[list[IcontractHit], IcontractResidual | None]:
    hits: list[IcontractHit] = []
    try:
        tree = ast.parse(text, filename=rel_path)
    except SyntaxError as exc:
        return hits, IcontractResidual(
            kind="parse_failure",
            module=module,
            detail=str(exc),
            path=rel_path,
        )

    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                if alias.name == "icontract" or alias.name.startswith("icontract."):
                    hits.append(
                        IcontractHit(
                            path=rel_path,
                            module=module,
                            line=node.lineno,
                            kind="import",
                            label=alias.name,
                            snippet=ast.get_source_segment(text, node) or "import icontract",
                        )
                    )
        elif isinstance(node, ast.ImportFrom):
            if node.module == "icontract" or (
                node.module is not None and node.module.startswith("icontract.")
            ):
                imported = ", ".join(alias.name for alias in node.names)
                hits.append(
                    IcontractHit(
                        path=rel_path,
                        module=module,
                        line=node.lineno,
                        kind="import_from",
                        label=imported or "icontract",
                        snippet=ast.get_source_segment(text, node) or "from icontract import ...",
                    )
                )
        elif isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            for decorator in node.decorator_list:
                label = _decorator_label(decorator)
                if label is None:
                    continue
                hits.append(
                    IcontractHit(
                        path=rel_path,
                        module=module,
                        line=decorator.lineno,
                        kind="decorator",
                        label=label,
                        snippet=ast.get_source_segment(text, decorator) or f"@{label}",
                    )
                )

    return hits, None


def _semantic_modules(repo_root: Path) -> dict[str, Path]:
    _ensure_repo_import_path(repo_root)
    from scripts.inventory_python_profile_assignment import build_profile_assignment_report

    src_root = repo_root / "src"
    report = build_profile_assignment_report(repo_root)
    assignments = report.get("assignments")
    if not isinstance(assignments, list):
        raise TypeError("profile assignment report missing assignments list")

    semantic_modules = {
        str(row["module"])
        for raw in assignments
        if (row := _as_str_object_mapping(raw)) is not None
        and row.get("primary_profile") == "semantic"
    }

    scan_root = repo_root / SCAN_ROOT
    selected: dict[str, Path] = {}
    if scan_root.exists():
        for path in sorted(scan_root.rglob("*.py")):
            module = _path_to_module(path, src_root)
            if module not in semantic_modules:
                continue
            selected[module] = path
    return selected


def build_icontract_report(repo_root: Path | None = None) -> dict[str, object]:
    root = (repo_root or _REPO_ROOT).resolve()
    modules = _semantic_modules(root)

    hits: list[IcontractHit] = []
    residuals: list[IcontractResidual] = []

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
            IcontractResidual(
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
        "scan_root": str(SCAN_ROOT),
        "semantic_module_count": len(modules),
        "hit_count": len(hits),
        "kind_counts": dict(sorted(kind_counts.items())),
        "module_hit_counts": dict(sorted(module_counts.items())),
        "hits": [asdict(hit) for hit in sorted(hits, key=lambda item: item.site_key)],
        "residuals": [
            asdict(item)
            for item in sorted(
                residuals, key=lambda item: (item.kind, item.module, item.detail)
            )
        ],
    }


def hard_zero_residuals(report: dict[str, object]) -> list[dict[str, Any]]:
    rows = report.get("residuals")
    if not isinstance(rows, list):
        return []
    out: list[dict[str, Any]] = []
    for raw in rows:
        row = _as_str_object_mapping(raw)
        if row is not None and str(row.get("kind", "")) in _HARD_ZERO_RESIDUAL_KINDS:
            out.append(row)
    return out


def bankable_site_keys(report: dict[str, object]) -> set[str]:
    hits = report.get("hits")
    if not isinstance(hits, list):
        return set()
    keys: set[str] = set()
    for raw in hits:
        row = _as_str_object_mapping(raw)
        if row is None:
            continue
        kind = str(row.get("kind", ""))
        if kind not in KNOWN_KINDS:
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
    banked = baseline_banked_keys(baseline)
    current = bankable_site_keys(report)
    for key in sorted(current - banked):
        violations.append(f"NEW icontract site: {key}")
    for key in sorted(banked - current):
        violations.append(f"STALE baseline site (shrink baseline): {key}")
    return violations


def baseline_payload(report: dict[str, object]) -> dict[str, object]:
    return {
        "_doc": (
            "Shrink-only banked icontract sites in semantic-profile modules "
            "(PY-313 / §4.5a). Hard-zero kinds (parse_failure, unknown_kind) are "
            "never banked. Regenerate with "
            "`uv run python scripts/inventory_icontract_usage.py --update-baseline` "
            "after paying down sites. Target state is hard-zero (empty banked_sites)."
        ),
        "schema_id": SCHEMA_ID,
        "schema_version": SCHEMA_VERSION,
        "banked_sites": sorted(bankable_site_keys(report)),
        "kind_counts": report.get("kind_counts", {}),
    }


def assert_icontract_gate(
    repo_root: Path | None = None,
    *,
    baseline_path: Path = BASELINE_PATH,
) -> dict[str, object]:
    root = (repo_root or _REPO_ROOT).resolve()
    report = build_icontract_report(root)
    baseline = load_baseline(root / baseline_path)
    violations = evaluate_against_baseline(report, baseline)
    if violations:
        raise IcontractCurtainError(
            "icontract curtain gate failed:\n  " + "\n  ".join(violations)
        )
    return report


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--update-baseline", action="store_true")
    parser.add_argument("--json", action="store_true")
    args = parser.parse_args()

    report = build_icontract_report(_REPO_ROOT)
    if args.update_baseline:
        if hard_zero_residuals(report):
            raise SystemExit(
                "Refusing to bank hard-zero residuals: "
                f"{hard_zero_residuals(report)}"
            )
        payload = baseline_payload(report)
        out_path = _REPO_ROOT / BASELINE_PATH
        out_path.write_text(
            json.dumps(payload, indent=2, sort_keys=True) + "\n",
            encoding="utf-8",
        )
        print(
            f"wrote {out_path} (banked={len(_require_sized_list(payload, 'banked_sites'))}, "
            f"kinds={report['kind_counts']})"
        )
        return 0

    if args.json:
        print(json.dumps(report, indent=2, sort_keys=True))
        return 0

    try:
        assert_icontract_gate(_REPO_ROOT)
    except IcontractCurtainError as exc:
        print(exc, file=sys.stderr)
        return 1
    print(
        "icontract curtain gate clear "
        f"(semantic_modules={report['semantic_module_count']}, hits={report['hit_count']})"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
