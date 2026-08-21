#!/usr/bin/env python3
"""Generated semantic-profile ambient effect inventory (PY-300 day-one gate).

Scans semantic-profile modules (day-one scope: ``src/lawvm/core/**``) for ambient
effect imports/calls listed in ``notes/LAWVM_PYTHON_ENFORCEMENT_SPEC.md`` §4.4 and
``notes/LAWVM_PYTHON_LANGUAGE_AND_EXECUTION_STANDARD.md`` §3.7.

Joins ``scripts/inventory_python_profile_assignment.py`` so only modules assigned
``primary_profile == "semantic"`` are in scope. Does not claim a full effect-audit
harness; AST call/attribute inventory only.
"""

import argparse
from typing import Any, cast
import ast
import json
import sys
from collections import Counter
from dataclasses import asdict, dataclass
from pathlib import Path

_REPO_ROOT = Path(__file__).resolve().parents[1]

SCHEMA_ID = "lawvm.semantic_ambient_effects"
SCHEMA_VERSION = 1

BASELINE_PATH = Path("tests/data/semantic_ambient_effects_baseline.json")

# Day-one scan roots (semantic cone waist first).
SCAN_ROOTS = ("src/lawvm/core",)

KNOWN_KINDS = frozenset(
    {
        "wall_clock",
        "nondeterministic_random",
        "environment",
        "cwd",
        "locale",
    }
)

_HARD_ZERO_RESIDUAL_KINDS = frozenset({"parse_failure", "unknown_kind"})

_WALL_CLOCK_ATTR_CALLS = frozenset(
    {
        ("datetime", "now"),
        ("datetime", "utcnow"),
        ("datetime", "today"),
        ("date", "today"),
        ("time", "time"),
        ("time", "monotonic"),
    }
)

_NONDET_MODULE_PREFIXES = frozenset({"random", "secrets", "uuid"})

_ENVIRONMENT_ATTRS = frozenset(
    {
        ("os", "environ"),
        ("os", "getenv"),
    }
)

_CWD_ATTRS = frozenset({("os", "getcwd"), ("Path", "cwd")})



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
class AmbientHit:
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
class AmbientResidual:
    kind: str
    module: str
    detail: str
    path: str = ""


class AmbientEffectsError(RuntimeError):
    """Raised when the ambient-effects gate fails."""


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


def _attr_chain(node: ast.AST) -> list[str]:
    parts: list[str] = []
    cur = node
    while isinstance(cur, ast.Attribute):
        parts.append(cur.attr)
        cur = cur.value
    if isinstance(cur, ast.Name):
        parts.append(cur.id)
    else:
        parts.append("")
    return list(reversed(parts))


def _classify_call(func: ast.AST) -> tuple[str, str] | None:
    if not isinstance(func, ast.Attribute):
        return None
    chain = _attr_chain(func)
    if len(chain) < 2:
        return None
    owner, attr = chain[-2], chain[-1]
    pair = (owner, attr)
    if pair in _WALL_CLOCK_ATTR_CALLS:
        return "wall_clock", f"{owner}.{attr}"
    if pair in _ENVIRONMENT_ATTRS:
        return "environment", f"{owner}.{attr}"
    if pair in _CWD_ATTRS:
        return "cwd", f"{owner}.{attr}"
    if owner in _NONDET_MODULE_PREFIXES:
        if owner == "uuid" and attr != "uuid4":
            return None
        return "nondeterministic_random", f"{owner}.{attr}"
    if owner == "locale":
        return "locale", f"locale.{attr}"
    return None


def _classify_environ_access(node: ast.AST) -> tuple[str, str] | None:
    """``os.environ[...]`` or bare ``os.environ`` load (not already a .get call)."""
    if isinstance(node, ast.Subscript):
        base = node.value
    elif isinstance(node, ast.Attribute) and isinstance(node.ctx, ast.Load):
        base = node
    else:
        return None
    chain = _attr_chain(base)
    if len(chain) >= 2 and (chain[-2], chain[-1]) == ("os", "environ"):
        return "environment", "os.environ"
    return None


def _snippet(source_lines: list[str], lineno: int) -> str:
    if 1 <= lineno <= len(source_lines):
        return source_lines[lineno - 1].strip()[:240]
    return ""


def scan_source(
    *,
    rel_path: str,
    module: str,
    text: str,
) -> tuple[list[AmbientHit], AmbientResidual | None]:
    source_lines = text.splitlines()
    try:
        tree = ast.parse(text, filename=rel_path)
    except SyntaxError as exc:
        return [], AmbientResidual(
            kind="parse_failure",
            module=module,
            detail=f"{type(exc).__name__}: {str(exc)[:240]}",
            path=rel_path,
        )

    hits: list[AmbientHit] = []
    seen: set[tuple[int, str, str]] = set()

    def record(kind: str, label: str, node: ast.AST) -> None:
        lineno = getattr(node, "lineno", 0)
        key = (lineno, kind, label)
        if key in seen:
            return
        seen.add(key)
        hits.append(
            AmbientHit(
                path=rel_path,
                module=module,
                line=lineno,
                kind=kind,
                label=label,
                snippet=_snippet(source_lines, lineno),
            )
        )

    for node in ast.walk(tree):
        if isinstance(node, ast.Call):
            classified = _classify_call(node.func)
            if classified is not None:
                record(*classified, node)
        else:
            classified = _classify_environ_access(node)
            if classified is not None:
                record(*classified, node)

    return hits, None


def _semantic_core_modules(repo_root: Path) -> dict[str, Path]:
    """Return ``module -> path`` for semantic-profile modules under SCAN_ROOTS."""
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


def build_ambient_effects_report(repo_root: Path | None = None) -> dict[str, object]:
    root = (repo_root or _REPO_ROOT).resolve()
    modules = _semantic_core_modules(root)

    hits: list[AmbientHit] = []
    residuals: list[AmbientResidual] = []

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
            AmbientResidual(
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
        violations.append(f"NEW ambient site: {key}")
    for key in sorted(banked - current):
        violations.append(f"STALE banked site (shrink baseline): {key}")
    return violations


def assert_ambient_effects_gate(
    repo_root: Path | None = None,
    *,
    baseline_path: Path | None = None,
) -> dict[str, object]:
    root = (repo_root or _REPO_ROOT).resolve()
    report = build_ambient_effects_report(root)
    path = baseline_path or (root / BASELINE_PATH)
    if not path.exists():
        hard = hard_zero_residuals(report)
        unbanked = bankable_site_keys(report)
        if hard or unbanked:
            raise AmbientEffectsError(
                "Missing ambient-effects baseline at "
                f"{path}; hard={len(hard)} unbanked={len(unbanked)}"
            )
        return report
    baseline = load_baseline(path)
    violations = evaluate_against_baseline(report, baseline)
    if violations:
        sample = "\n".join(f"  {item}" for item in violations[:40])
        extra = ""
        if len(violations) > 40:
            extra = f"\n  ... and {len(violations) - 40} more"
        raise AmbientEffectsError(
            "Semantic ambient-effects gate failed:\n" + sample + extra
        )
    return report


def _default_site_note(site_key: str) -> str:
    if "utc_clock.py" in site_key:
        return (
            "Injectable UTC clock boundary owner; semantic callers must pass an "
            "explicit clock rather than relying on wall time."
        )
    if "pipeline_capture.py" in site_key:
        return (
            "Pipeline capture store metadata timestamp; orchestration boundary "
            "not replay spine — migrate to caller-supplied clock."
        )
    if "archive_safety.py" in site_key:
        return (
            "Archive safety cap reads environment at open; migrate to typed "
            "boundary config injection."
        )
    if "mutation_boundary_proof.py" in site_key or "probe_adjudication.py" in site_key:
        return (
            "Default-off env-flag probe/gate reader; must not branch semantic "
            "replay — keep at harness entry only."
        )
    return (
        "Banked day-one semantic ambient site; replace with caller-supplied or "
        "boundary-observed typed input."
    )


def baseline_payload(report: dict[str, object]) -> dict[str, object]:
    keys = sorted(bankable_site_keys(report))
    site_notes = {key: _default_site_note(key) for key in keys}
    return {
        "_doc": (
            "Shrink-only banked ambient-effect sites in semantic-profile core "
            "modules (PY-300 day-one). Hard-zero kinds (parse_failure, "
            "unknown_kind) are never banked. Regenerate with "
            "`uv run python scripts/inventory_semantic_ambient_effects.py "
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
    report = build_ambient_effects_report(root)
    baseline_path = args.baseline or (root / BASELINE_PATH)

    if args.update_baseline:
        if hard_zero_residuals(report):
            print(
                "Refusing to bank hard-zero residuals: "
                f"{hard_zero_residuals(report)}",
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
            f"wrote {baseline_path} (banked={len(_require_sized_list(payload, 'banked_sites'))}, "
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
            assert_ambient_effects_gate(root, baseline_path=baseline_path)
        except AmbientEffectsError as exc:
            print(str(exc), file=sys.stderr)
            return 1
        if args.json_output:
            print(json.dumps({"status": "clear", "kind_counts": report["kind_counts"]}))
        else:
            print(
                "semantic ambient-effects gate clear: "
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
            "residual_counts": Counter(
                str(row.get("kind", ""))
                for row in _require_object_list(report.get("residuals", []))
                if isinstance(row, dict)
            ),
        }
        print(json.dumps(summary, indent=2, sort_keys=True, default=dict))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
