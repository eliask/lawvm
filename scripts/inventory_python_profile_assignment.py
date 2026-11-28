#!/usr/bin/env python3
"""Generated LawVM Python profile assignment (semantic | boundary | tooling).

Joins the existing module-role inventory and replay/projection import cone
(``scripts/inventory_module_roles.py``) to assign every ``src/lawvm`` module a
primary Python profile.  Does not invent a hand-maintained profile YAML,
SemanticBase, or decorator marker.

See ``notes/LAWVM_PYTHON_ENFORCEMENT_SPEC.md`` §2 and
``notes/LAWVM_PYTHON_LANGUAGE_AND_EXECUTION_STANDARD.md`` §1.

Hard residuals (gate mode):

* ``unknown_profile`` — never silently ``other``
* ``parse_failure`` — AST/import-graph parse failures fail loud
* ``unresolved_semantic_cone_import`` — cone module names a missing ``lawvm.*``
* ``production_imports_tooling`` — semantic/boundary importing tooling
* ``semantic_imports_boundary`` — semantic importing a boundary adapter

Import residuals may be banked as an exact shrink-only baseline on day one.
Unknown / parse / unresolved cone imports are always hard-zero.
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

SCHEMA_ID = "lawvm.python_profile_assignment"
SCHEMA_VERSION = 1

PROFILES = frozenset({"semantic", "boundary", "tooling"})

BASELINE_PATH = Path("tests/data/python_profile_assignment_baseline.json")

# Top-level packages that are named boundary adapters unless elevated.
_BOUNDARY_TOP_LEVEL = frozenset({"api", "integrations", "ingest"})

# Path segments that mark boundary adapters (directory names).
_BOUNDARY_PATH_SEGMENTS = frozenset(
    {
        "source_providers",
        "llm_backends",
        "acquisition",
        "providers",
        "provider",
        "storage",
        "parquet",
        "sqlite",
    }
)

# Leaf module stems that mark named boundary adapters.
_BOUNDARY_LEAF_STEMS = frozenset(
    {
        "acquisition",
        "he_acquisition",
        "process_acquisition",
        "checkpoint_acquisition",
        "fetch",
        "finlex_api",
        "corpus_store",
        "xml_ingest",
        "archive_store",
        "codec",
        "exporter",
        "parsed_store",
        "recovered_text_store",
    }
)

# Frontend / shared packages that own source meaning by default (semantic).
_SEMANTIC_OWNER_TOP_LEVEL = frozenset(
    {
        "core",
        "semantic",
        "substrate",
        "finland",
        "estonia",
        "uk_legislation",
        "norway",
        "sweden",
        "eu",
        "us_federal",
        "japan",
        "poland",
        "switzerland",
        "korea",
        "new_zealand",
        "eu_lex",
        "open_law",
    }
)

_SHARED_SEMANTIC_MODULES = frozenset(
    {
        "lawvm",
        "lawvm.contracts",
        "lawvm.graph_build",
        "lawvm.provision_state",
        "lawvm.provision_state_response",
        "lawvm.replay_adjudication",
        "lawvm.spec_ledger_report",
        "lawvm.timeline_integrity",
        "lawvm.roman",
        "lawvm.spec_ledger",
        "lawvm.blocked_p5_scaffold",
    }
)

# Console-script wrappers that only place a frame and call the real CLI.
_TOOLING_ENTRY_MODULES = frozenset({"lawvm.runtime_frame_reserve"})

_HARD_ZERO_RESIDUAL_KINDS = frozenset(
    {
        "unknown_profile",
        "parse_failure",
        "unresolved_semantic_cone_import",
    }
)

_BANKABLE_RESIDUAL_KINDS = frozenset(
    {
        "production_imports_tooling",
        "semantic_imports_boundary",
    }
)


@dataclass(frozen=True, slots=True)
class ProfileAssignment:
    module: str
    path: str
    primary_profile: str
    module_role_source: str
    importer_kind: str
    semantic_cone_reachable: bool
    production_status: str
    assignment_rule: str


@dataclass(frozen=True, slots=True)
class ProfileResidual:
    kind: str
    module: str
    detail: str
    path: str = ""
    imported: str = ""


class ProfileAssignmentError(RuntimeError):
    """Raised when profile assignment hard-fails in gate mode."""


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


def _module_path_map(src_root: Path) -> dict[str, Path]:
    return {
        _path_to_module(path, src_root): path
        for path in sorted(src_root.rglob("*.py"))
    }


def _top_level(module: str) -> str | None:
    parts = module.split(".")
    if len(parts) >= 2 and parts[0] == "lawvm":
        return parts[1]
    return None


def _leaf_stem(module: str) -> str:
    return module.rsplit(".", 1)[-1]


def _is_generated_path(rel_path: str) -> bool:
    parts = Path(rel_path).parts
    return "generated" in parts or Path(rel_path).stem.endswith("_generated")


def assign_primary_profile(
    module: str,
    *,
    rel_path: str,
    in_semantic_cone: bool,
) -> tuple[str, str]:
    """Return ``(profile, rule_id)`` for one module.

    Unknown is returned as ``("unknown", ...)`` — callers must treat it as an
    error residual, never coerce it to ``other``.
    """
    top = _top_level(module)
    leaf = _leaf_stem(module)
    path_parts = Path(rel_path).parts

    if top == "tools" or module == "lawvm.tools":
        return "tooling", "package.tools"
    if module in _TOOLING_ENTRY_MODULES:
        return "tooling", "entry_wrapper"
    if leaf == "cli" and top in _SEMANTIC_OWNER_TOP_LEVEL:
        return "tooling", "frontend_cli_adapter"
    if top == "core" or module == "lawvm.core":
        return "semantic", "package.core"
    if top == "semantic" or module == "lawvm.semantic":
        return "semantic", "package.semantic"
    if module in _SHARED_SEMANTIC_MODULES:
        return "semantic", "shared_semantic_module"
    if in_semantic_cone:
        # Stricter elevation: cone reachability forces semantic even when the
        # path looks like a projection/storage adapter.
        return "semantic", "semantic_cone_elevation"

    boundary_hit = False
    if top in _BOUNDARY_TOP_LEVEL:
        boundary_hit = True
    if any(part in _BOUNDARY_PATH_SEGMENTS for part in path_parts):
        boundary_hit = True
    if leaf in _BOUNDARY_LEAF_STEMS or leaf.endswith("_acquisition"):
        boundary_hit = True
    if boundary_hit:
        return "boundary", "boundary_path_or_package"

    if top in _SEMANTIC_OWNER_TOP_LEVEL:
        return "semantic", "semantic_owner_package"

    if module.startswith("lawvm."):
        return "unknown", "unmapped_lawvm_module"
    return "unknown", "unmapped_module"


def _production_status(classification: str, rel_path: str) -> str:
    if _is_generated_path(rel_path):
        return "generated"
    if classification == "live":
        return "production"
    if classification == "test_only_live":
        return "test_only"
    if classification == "dead":
        return "dead"
    return "unknown_role"


def _edge_key(importer: str, imported: str) -> str:
    return f"{importer} -> {imported}"


def _scan_unresolved_cone_imports(
    *,
    cone: frozenset[str],
    mod_to_path: dict[str, Path],
    all_mods: set[str],
    src_root: Path,
    repo_root: Path,
) -> list[ProfileResidual]:
    _ensure_repo_import_path(repo_root)
    from scripts import inventory_module_roles as inv

    del src_root  # caller already supplied mod_to_path
    residuals: list[ProfileResidual] = []
    for module in sorted(cone):
        path = mod_to_path.get(module)
        if path is None:
            residuals.append(
                ProfileResidual(
                    kind="unresolved_semantic_cone_import",
                    module=module,
                    detail="cone module has no source path",
                )
            )
            continue
        rel = str(path.relative_to(repo_root))
        try:
            tree = ast.parse(path.read_text(encoding="utf-8"), filename=rel)
        except (OSError, UnicodeDecodeError, SyntaxError) as exc:
            residuals.append(
                ProfileResidual(
                    kind="parse_failure",
                    module=module,
                    detail=f"{type(exc).__name__}: {str(exc)[:240]}",
                    path=rel,
                )
            )
            continue
        for node in ast.walk(tree):
            candidates: list[str] = []
            if isinstance(node, ast.Import):
                candidates.extend(
                    alias.name for alias in node.names if alias.name.startswith("lawvm")
                )
            elif isinstance(node, ast.ImportFrom):
                if node.level and node.level > 0:
                    base = inv._resolve_relative(
                        module, node.level, node.module, mod_to_path
                    )
                else:
                    base = node.module or ""
                if not base.startswith("lawvm"):
                    continue
                if base in all_mods:
                    continue
                alias_resolved = False
                for alias in node.names:
                    if alias.name == "*":
                        continue
                    sub = f"{base}.{alias.name}" if base else alias.name
                    if sub in all_mods:
                        alias_resolved = True
                        break
                if not alias_resolved:
                    candidates.append(base)
            for target in candidates:
                if target in all_mods:
                    continue
                residuals.append(
                    ProfileResidual(
                        kind="unresolved_semantic_cone_import",
                        module=module,
                        detail=f"line {getattr(node, 'lineno', 0)}: {target}",
                        path=rel,
                        imported=target,
                    )
                )
    return residuals


def build_profile_assignment_report(
    repo_root: Path | None = None,
) -> dict[str, object]:
    """Scan ``src/lawvm`` and return the profile-assignment report + residuals."""
    root = (repo_root or _REPO_ROOT).resolve()
    _ensure_repo_import_path(root)
    from scripts import inventory_module_roles as inv

    src_root = root / "src"
    role_state = inv.scan_module_roles(root)
    firewall = inv.firewall_report(root)
    graph = inv.build_import_graph(src_root)

    cone = frozenset(str(item) for item in firewall["cone"])
    role_modules = role_state["modules"]
    if not isinstance(role_modules, dict):
        raise TypeError("module-role inventory returned invalid modules")
    parse_failures = list(role_state.get("parse_failures") or [])
    parse_failures.extend(firewall.get("parse_failures") or [])
    parse_failures.extend(graph.get("parse_failures") or [])

    mod_to_path = _module_path_map(src_root)
    all_mods = set(graph["modules"])
    edges = {mod: set(targets) for mod, targets in graph["edges"].items()}

    assignments: list[ProfileAssignment] = []
    residuals: list[ProfileResidual] = []
    profile_by_module: dict[str, str] = {}

    for module in sorted(all_mods):
        path = mod_to_path.get(module)
        rel = str(path.relative_to(root)) if path is not None else ""
        role = role_modules.get(module, {})
        classification = str(role.get("classification", "unknown"))
        importer_kind = str(role.get("importer_kind", "none"))
        in_cone = module in cone
        profile, rule = assign_primary_profile(
            module, rel_path=rel, in_semantic_cone=in_cone
        )
        if profile not in PROFILES:
            residuals.append(
                ProfileResidual(
                    kind="unknown_profile",
                    module=module,
                    detail=f"rule={rule}",
                    path=rel,
                )
            )
        profile_by_module[module] = profile
        assignments.append(
            ProfileAssignment(
                module=module,
                path=rel,
                primary_profile=profile,
                module_role_source=classification,
                importer_kind=importer_kind,
                semantic_cone_reachable=in_cone,
                production_status=_production_status(classification, rel),
                assignment_rule=rule,
            )
        )

    for failure in parse_failures:
        residuals.append(
            ProfileResidual(
                kind="parse_failure",
                module="",
                detail=str(failure),
            )
        )

    residuals.extend(
        _scan_unresolved_cone_imports(
            cone=cone,
            mod_to_path=mod_to_path,
            all_mods=all_mods,
            src_root=src_root,
            repo_root=root,
        )
    )

    for importer, targets in sorted(edges.items()):
        importer_profile = profile_by_module.get(importer)
        if importer_profile is None:
            continue
        importer_path = ""
        path = mod_to_path.get(importer)
        if path is not None:
            importer_path = str(path.relative_to(root))
        for imported in sorted(targets):
            imported_profile = profile_by_module.get(imported)
            if imported_profile is None:
                continue
            if (
                importer_profile in {"semantic", "boundary"}
                and imported_profile == "tooling"
            ):
                residuals.append(
                    ProfileResidual(
                        kind="production_imports_tooling",
                        module=importer,
                        detail=_edge_key(importer, imported),
                        path=importer_path,
                        imported=imported,
                    )
                )
            if importer_profile == "semantic" and imported_profile == "boundary":
                residuals.append(
                    ProfileResidual(
                        kind="semantic_imports_boundary",
                        module=importer,
                        detail=_edge_key(importer, imported),
                        path=importer_path,
                        imported=imported,
                    )
                )

    residuals.sort(key=lambda item: (item.kind, item.module, item.detail, item.path))
    profile_counts = Counter(item.primary_profile for item in assignments)
    residual_counts = Counter(item.kind for item in residuals)

    return {
        "schema_id": SCHEMA_ID,
        "schema_version": SCHEMA_VERSION,
        "module_count": len(assignments),
        "cone_count": len(cone),
        "profile_counts": dict(sorted(profile_counts.items())),
        "residual_counts": dict(sorted(residual_counts.items())),
        "assignments": [asdict(item) for item in assignments],
        "residuals": [asdict(item) for item in residuals],
        "module_role_join": {
            "dead_count": len(role_state.get("dead") or []),
            "test_only_live_count": len(role_state.get("test_only_live") or []),
            "unresolved_owner_residual": role_state.get("unresolved_owner_residual")
            or [],
        },
        "firewall_join": {
            "cone_roots": firewall.get("roots") or [],
            "missing_roots": firewall.get("missing_roots") or [],
        },
    }



def _as_row_mapping(value: object) -> dict[str, Any] | None:
    if not isinstance(value, dict):
        return None
    return cast(dict[str, Any], value)


def _require_sized_list(payload: dict[str, object], key: str) -> list[Any]:
    value = payload[key]
    if not isinstance(value, list):
        raise TypeError(f"{key} must be a list")
    return cast(list[Any], value)

def residual_edge_key(residual: ProfileResidual | dict[str, Any]) -> str:
    if isinstance(residual, ProfileResidual):
        if residual.kind in _BANKABLE_RESIDUAL_KINDS:
            return residual.detail
        return f"{residual.kind}:{residual.module}:{residual.detail}"
    kind = str(residual.get("kind", ""))
    if kind in _BANKABLE_RESIDUAL_KINDS:
        return str(residual.get("detail", ""))
    return f"{kind}:{residual.get('module', '')}:{residual.get('detail', '')}"


def hard_zero_residuals(report: dict[str, object]) -> list[dict[str, Any]]:
    rows = report.get("residuals")
    if not isinstance(rows, list):
        return []
    out: list[dict[str, Any]] = []
    for raw in rows:
        row = _as_row_mapping(raw)
        if row is None:
            continue
        if str(row.get("kind", "")) in _HARD_ZERO_RESIDUAL_KINDS:
            out.append(row)
    return out


def bankable_residual_keys(report: dict[str, object]) -> dict[str, set[str]]:
    rows = report.get("residuals")
    buckets: dict[str, set[str]] = {kind: set() for kind in sorted(_BANKABLE_RESIDUAL_KINDS)}
    if not isinstance(rows, list):
        return buckets
    for raw in rows:
        row = _as_row_mapping(raw)
        if row is None:
            continue
        kind = str(row.get("kind", ""))
        if kind not in _BANKABLE_RESIDUAL_KINDS:
            continue
        buckets[kind].add(residual_edge_key(row))
    return buckets


def load_baseline(path: Path) -> dict[str, object]:
    payload = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(payload, dict):
        raise TypeError(f"baseline must be an object: {path}")
    return payload


def baseline_banked_keys(baseline: dict[str, object]) -> dict[str, set[str]]:
    out: dict[str, set[str]] = {kind: set() for kind in sorted(_BANKABLE_RESIDUAL_KINDS)}
    for kind in _BANKABLE_RESIDUAL_KINDS:
        raw = baseline.get(kind)
        if raw is None:
            continue
        if isinstance(raw, dict):
            out[kind] = {str(key) for key in raw}
        elif isinstance(raw, list):
            out[kind] = {str(item) for item in raw}
        else:
            raise TypeError(f"baseline[{kind!r}] must be a list or object")
    return out


def evaluate_against_baseline(
    report: dict[str, object],
    baseline: dict[str, object],
) -> list[str]:
    """Return human-readable gate violations (empty means clear)."""
    violations: list[str] = []
    for row in hard_zero_residuals(report):
        violations.append(
            f"HARD {row.get('kind')}: {row.get('module')} {row.get('detail')}"
        )
    banked = baseline_banked_keys(baseline)
    current = bankable_residual_keys(report)
    for kind in sorted(_BANKABLE_RESIDUAL_KINDS):
        new_keys = sorted(current[kind] - banked[kind])
        for key in new_keys:
            violations.append(f"NEW {kind}: {key}")
        stale = sorted(banked[kind] - current[kind])
        for key in stale:
            violations.append(f"STALE {kind} (shrink baseline): {key}")
    return violations


def assert_profile_assignment_gate(
    repo_root: Path | None = None,
    *,
    baseline_path: Path | None = None,
) -> dict[str, object]:
    """Build the report and raise ``ProfileAssignmentError`` on gate failures."""
    root = (repo_root or _REPO_ROOT).resolve()
    report = build_profile_assignment_report(root)
    path = baseline_path or (root / BASELINE_PATH)
    if not path.exists():
        hard = hard_zero_residuals(report)
        bankable = bankable_residual_keys(report)
        if hard or any(bankable.values()):
            raise ProfileAssignmentError(
                "Missing profile-assignment baseline at "
                f"{path}; hard residuals={len(hard)}; "
                f"bankable={{{', '.join(f'{k}:{len(v)}' for k, v in bankable.items())}}}"
            )
        return report
    baseline = load_baseline(path)
    violations = evaluate_against_baseline(report, baseline)
    if violations:
        sample = "\n".join(f"  {item}" for item in violations[:40])
        extra = ""
        if len(violations) > 40:
            extra = f"\n  ... and {len(violations) - 40} more"
        raise ProfileAssignmentError(
            "Python profile-assignment gate failed:\n" + sample + extra
        )
    return report


def baseline_payload(report: dict[str, object]) -> dict[str, object]:
    current = bankable_residual_keys(report)
    site_notes: dict[str, str] = {}
    for kind, keys in current.items():
        for key in sorted(keys):
            if kind == "production_imports_tooling":
                site_notes[key] = (
                    "Production (semantic/boundary) imports tooling; "
                    "split the helper into a neutral/semantic owner or "
                    "keep the call only from tools/tests."
                )
            else:
                site_notes[key] = (
                    "Semantic module imports a boundary adapter; prefer "
                    "injecting a typed boundary result or splitting the "
                    "adapter types into a semantic-neutral carrier module."
                )
    return {
        "_doc": (
            "Shrink-only banked residuals for LawVM Python profile assignment. "
            "Hard-zero kinds (unknown_profile, parse_failure, "
            "unresolved_semantic_cone_import) are never banked. Regenerate with "
            "`uv run python scripts/inventory_python_profile_assignment.py "
            "--update-baseline` after paying down edges. Does not authorize "
            "replay or prove deep ownership / ambient purity."
        ),
        "schema_id": SCHEMA_ID,
        "schema_version": SCHEMA_VERSION,
        "production_imports_tooling": sorted(current["production_imports_tooling"]),
        "semantic_imports_boundary": sorted(current["semantic_imports_boundary"]),
        "site_notes": site_notes,
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, default=_REPO_ROOT)
    parser.add_argument("--out", type=Path, default=None)
    parser.add_argument("--gate", action="store_true")
    parser.add_argument(
        "--baseline",
        type=Path,
        default=None,
        help="baseline path for --gate / --update-baseline",
    )
    parser.add_argument("--update-baseline", action="store_true")
    parser.add_argument("--json", action="store_true", dest="json_output")
    args = parser.parse_args(argv)

    root = args.root.resolve()
    report = build_profile_assignment_report(root)
    baseline_path = args.baseline or (root / BASELINE_PATH)

    if args.update_baseline:
        payload = baseline_payload(report)
        baseline_path.parent.mkdir(parents=True, exist_ok=True)
        baseline_path.write_text(
            json.dumps(payload, indent=2, sort_keys=True) + "\n",
            encoding="utf-8",
        )
        print(
            f"wrote {baseline_path} "
            f"(tooling={len(_require_sized_list(payload, 'production_imports_tooling'))}, "
            f"boundary={len(_require_sized_list(payload, 'semantic_imports_boundary'))})"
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
            assert_profile_assignment_gate(root, baseline_path=baseline_path)
        except ProfileAssignmentError as exc:
            print(str(exc), file=sys.stderr)
            return 1
        if args.json_output:
            print(json.dumps({"status": "clear", "residual_counts": report["residual_counts"]}))
        else:
            print(
                "profile-assignment gate clear: "
                f"modules={report['module_count']} "
                f"profiles={report['profile_counts']} "
                f"residuals={report['residual_counts']}"
            )
        return 0

    if args.json_output or args.out is None:
        summary = {
            "schema_id": report["schema_id"],
            "schema_version": report["schema_version"],
            "module_count": report["module_count"],
            "cone_count": report["cone_count"],
            "profile_counts": report["profile_counts"],
            "residual_counts": report["residual_counts"],
        }
        print(json.dumps(summary, indent=2, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
