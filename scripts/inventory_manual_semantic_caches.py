#!/usr/bin/env python3
"""Manual semantic-profile cache census (PY-320).

Scans ``src/lawvm/core`` and ``src/lawvm/substrate`` for manual (non-decorator)
caches: module-global ``*_cache`` / ``_CACHE`` dicts, instance ``*_cache`` fields,
function-local ``*_cache`` dicts, and known service types (``StateHeadCache``).

Day-one gate: shrink-only bank for **module globals** only. Instance/local hits
are observation-first (reported; not shrink-gated). Evidence only — does not
authorize replay or claim every hit is a defect. Does not replace the decorator
curtain (``inventory_semantic_decorator_caches.py``).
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

SCHEMA_ID = "lawvm.manual_semantic_caches"
SCHEMA_VERSION = 1

BASELINE_PATH = Path("tests/data/manual_semantic_caches_baseline.json")

SCAN_ROOTS = (
    Path("src/lawvm/core"),
    Path("src/lawvm/substrate"),
)

KNOWN_SERVICE_TYPE_NAMES = frozenset(
    {
        "StateHeadCache",
        "StateHeadMemo",
        "_CanonicalNodeBytesCache",
    }
)

_CACHE_NAME_RE = re.compile(r"(^_?CACHE$|_cache$|_CACHE$)")
_HARD_ZERO_RESIDUAL_KINDS = frozenset({"parse_failure", "unknown_kind"})
_INVALIDATION_NAME_RE = re.compile(r"clear_.*cache|evict_.*cache|reset_.*cache", re.I)


@dataclass(frozen=True, slots=True)
class ManualCacheHit:
    path: str
    module: str
    line: int
    symbol: str
    scope: str  # module | instance | local | known_type
    kind: str
    key_type_hint: str
    invalidation_hint: str
    snippet: str = ""

    @property
    def site_key(self) -> str:
        return f"{self.path}:{self.line}:{self.scope}:{self.symbol}"


@dataclass(frozen=True, slots=True)
class ManualCacheResidual:
    kind: str
    module: str
    detail: str
    path: str = ""


class ManualCacheCurtainError(RuntimeError):
    """Raised when the manual-cache module-global curtain gate fails."""


def _path_to_module(path: Path, src_root: Path) -> str:
    rel = path.relative_to(src_root).with_suffix("")
    parts = list(rel.parts)
    if parts and parts[-1] == "__init__":
        parts = parts[:-1]
    return ".".join(parts)


def _is_cache_symbol(name: str) -> bool:
    return bool(_CACHE_NAME_RE.search(name))


def _ann_text(ann: ast.AST | None) -> str:
    if ann is None:
        return ""
    try:
        return ast.unparse(ann)
    except Exception:
        return type(ann).__name__


def _value_looks_like_dict_cache(value: ast.AST | None) -> bool:
    if value is None:
        return False
    if isinstance(value, ast.Dict):
        return True
    if isinstance(value, ast.Call):
        if isinstance(value.func, ast.Name) and value.func.id in {"dict", "Dict"}:
            return True
        if isinstance(value.func, ast.Name) and value.func.id in KNOWN_SERVICE_TYPE_NAMES:
            return True
        if isinstance(value.func, ast.Attribute) and value.func.attr in {
            "field",
            "Field",
        }:
            for kw in value.keywords:
                if kw.arg == "default_factory" and isinstance(kw.value, ast.Name):
                    if kw.value.id in {"dict", "Dict"}:
                        return True
                    if kw.value.id in KNOWN_SERVICE_TYPE_NAMES:
                        return True
                if kw.arg == "default" and isinstance(kw.value, ast.Dict):
                    return True
    return False


def _key_type_hint(ann: ast.AST | None, value: ast.AST | None) -> str:
    text = _ann_text(ann)
    if text:
        return text[:120]
    if isinstance(value, ast.Call) and isinstance(value.func, ast.Name):
        if value.func.id in KNOWN_SERVICE_TYPE_NAMES:
            return value.func.id
        if value.func.id == "dict":
            return "dict"
    if isinstance(value, ast.Dict):
        return "dict"
    return ""


def _collect_invalidation_hints(tree: ast.AST) -> dict[str, str]:
    """Map cache symbol → heuristic invalidation callee name in the same module."""
    hints: dict[str, str] = {}
    for node in ast.walk(tree):
        if isinstance(node, ast.FunctionDef) and _INVALIDATION_NAME_RE.search(node.name):
            for child in ast.walk(node):
                if isinstance(child, ast.Name) and _is_cache_symbol(child.id):
                    hints.setdefault(child.id, node.name)
                if isinstance(child, ast.Attribute) and _is_cache_symbol(child.attr):
                    hints.setdefault(child.attr, node.name)
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute):
            if node.func.attr in {"clear", "pop", "popitem"}:
                base = node.func.value
                if isinstance(base, ast.Name) and _is_cache_symbol(base.id):
                    hints.setdefault(base.id, f"{base.id}.{node.func.attr}")
                if isinstance(base, ast.Attribute) and _is_cache_symbol(base.attr):
                    hints.setdefault(base.attr, f"{base.attr}.{node.func.attr}")
    return hints


def _scope_for_stack(stack: list[ast.AST]) -> str:
    for node in reversed(stack):
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            return "local"
        if isinstance(node, ast.ClassDef):
            return "instance"
    return "module"


def scan_source(
    *, rel_path: str, module: str, text: str
) -> tuple[list[ManualCacheHit], ManualCacheResidual | None]:
    hits: list[ManualCacheHit] = []
    try:
        tree = ast.parse(text, filename=rel_path)
    except SyntaxError as exc:
        return [], ManualCacheResidual(
            kind="parse_failure",
            module=module,
            detail=str(exc),
            path=rel_path,
        )

    invalidation = _collect_invalidation_hints(tree)
    seen: set[str] = set()

    def _emit(
        *,
        name: str,
        line: int,
        scope: str,
        kind: str,
        ann: ast.AST | None,
        value: ast.AST | None,
        snippet: str,
    ) -> None:
        site = f"{rel_path}:{line}:{scope}:{name}"
        if site in seen:
            return
        seen.add(site)
        hits.append(
            ManualCacheHit(
                path=rel_path,
                module=module,
                line=line,
                symbol=name,
                scope=scope,
                kind=kind,
                key_type_hint=_key_type_hint(ann, value),
                invalidation_hint=invalidation.get(name, ""),
                snippet=snippet[:200],
            )
        )

    stack: list[ast.AST] = []

    class Visitor(ast.NodeVisitor):
        def generic_visit(self, node: ast.AST) -> None:
            stack.append(node)
            super().generic_visit(node)
            stack.pop()

        def visit_ClassDef(self, node: ast.ClassDef) -> None:
            if node.name in KNOWN_SERVICE_TYPE_NAMES:
                _emit(
                    name=node.name,
                    line=node.lineno,
                    scope="known_type",
                    kind="named_service_class",
                    ann=None,
                    value=None,
                    snippet=f"class {node.name}",
                )
            self.generic_visit(node)

        def visit_AnnAssign(self, node: ast.AnnAssign) -> None:
            if isinstance(node.target, ast.Name):
                name = node.target.id
                ann_text = _ann_text(node.annotation)
                is_known_type = any(t in ann_text for t in KNOWN_SERVICE_TYPE_NAMES)
                if _is_cache_symbol(name) or is_known_type:
                    if _is_cache_symbol(name) or _value_looks_like_dict_cache(node.value) or is_known_type:
                        scope = _scope_for_stack(stack)
                        kind = (
                            "typed_service"
                            if is_known_type
                            else "dataclass_field"
                            if scope == "instance"
                            else "dict_assign"
                        )
                        snippet = ast.get_source_segment(text, node) or name
                        _emit(
                            name=name,
                            line=node.lineno,
                            scope=scope,
                            kind=kind,
                            ann=node.annotation,
                            value=node.value,
                            snippet=snippet,
                        )
            self.generic_visit(node)

        def visit_Assign(self, node: ast.Assign) -> None:
            for target in node.targets:
                names: list[str] = []
                if isinstance(target, ast.Name):
                    names.append(target.id)
                elif isinstance(target, ast.Tuple):
                    for elt in target.elts:
                        if isinstance(elt, ast.Name):
                            names.append(elt.id)
                for name in names:
                    if not _is_cache_symbol(name):
                        continue
                    if not _value_looks_like_dict_cache(node.value):
                        # Still census name-hit assigns that look cache-shaped
                        # (e.g. StateHeadCache()) via known type call.
                        if not (
                            isinstance(node.value, ast.Call)
                            and isinstance(node.value.func, ast.Name)
                            and node.value.func.id in KNOWN_SERVICE_TYPE_NAMES
                        ):
                            continue
                    scope = _scope_for_stack(stack)
                    snippet = ast.get_source_segment(text, node) or name
                    _emit(
                        name=name,
                        line=node.lineno,
                        scope=scope,
                        kind="dict_assign",
                        ann=None,
                        value=node.value,
                        snippet=snippet,
                    )
            self.generic_visit(node)

    Visitor().visit(tree)
    return hits, None


def scan_tree(repo_root: Path) -> tuple[list[ManualCacheHit], list[ManualCacheResidual]]:
    hits: list[ManualCacheHit] = []
    residuals: list[ManualCacheResidual] = []
    src_root = repo_root / "src"
    for root in SCAN_ROOTS:
        abs_root = repo_root / root
        if not abs_root.exists():
            continue
        for path in sorted(abs_root.rglob("*.py")):
            rel = path.relative_to(repo_root).as_posix()
            module = _path_to_module(path, src_root)
            text = path.read_text(encoding="utf-8")
            file_hits, residual = scan_source(rel_path=rel, module=module, text=text)
            hits.extend(file_hits)
            if residual is not None:
                residuals.append(residual)
    return hits, residuals


def module_global_hits(hits: list[ManualCacheHit]) -> list[ManualCacheHit]:
    return [h for h in hits if h.scope == "module"]


def bankable_site_keys(hits: list[ManualCacheHit]) -> list[str]:
    """Day-one shrink-only bank covers module globals only."""
    return sorted(h.site_key for h in module_global_hits(hits))


def baseline_payload(
    hits: list[ManualCacheHit],
    *,
    site_notes: dict[str, str] | None = None,
) -> dict[str, object]:
    module_hits = module_global_hits(hits)
    return {
        "_doc": (
            "Shrink-only banked manual module-global caches in semantic-profile "
            "core+substrate (PY-320). Instance/local/known_type hits "
            "are observation-first and not banked. New unbanked module globals "
            "fail. Regenerate with "
            "`uv run python scripts/inventory_manual_semantic_caches.py "
            "--update-baseline` after paying down or consciously registering a "
            "boundary/session cache with a named lifecycle owner. Does not "
            "authorize replay or prove full cache-key lifecycle completeness."
        ),
        "schema_id": SCHEMA_ID,
        "schema_version": SCHEMA_VERSION,
        "banked_sites": bankable_site_keys(hits),
        "scope_counts": dict(sorted(Counter(h.scope for h in hits).items())),
        "module_global_count": len(module_hits),
        "site_notes": site_notes
        or {
            h.site_key: (
                f"owner={h.module}; kind={h.kind}; key={h.key_type_hint or '?'}; "
                f"invalidation={h.invalidation_hint or 'none-detected'}"
            )
            for h in module_hits
        },
    }


def load_baseline(path: Path) -> dict[str, object]:
    return json.loads(path.read_text(encoding="utf-8"))


def hard_zero_residuals(residuals: list[ManualCacheResidual]) -> list[ManualCacheResidual]:
    return [r for r in residuals if r.kind in _HARD_ZERO_RESIDUAL_KINDS]


def evaluate_against_baseline(
    hits: list[ManualCacheHit],
    residuals: list[ManualCacheResidual],
    baseline: dict[str, object],
) -> None:
    hard_r = hard_zero_residuals(residuals)
    if hard_r:
        raise ManualCacheCurtainError(
            "Hard-zero residuals:\n"
            + "\n".join(f"  {r.kind} {r.path} {r.detail}" for r in hard_r)
        )
    banked_raw = baseline.get("banked_sites", [])
    if not isinstance(banked_raw, list):
        raise ManualCacheCurtainError("baseline banked_sites must be a list")
    banked = {str(item) for item in banked_raw}
    current = set(bankable_site_keys(hits))
    new = sorted(current - banked)
    if new:
        raise ManualCacheCurtainError(
            "New unbanked manual module-global caches "
            "(route to session/service or bank with a named lifecycle owner):\n  "
            + "\n  ".join(new)
        )
    stale = sorted(banked - current)
    if stale:
        raise ManualCacheCurtainError(
            "Baseline lists paid-down module-global caches — shrink the baseline:\n  "
            + "\n  ".join(stale)
        )


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--json", action="store_true")
    parser.add_argument("--update-baseline", action="store_true")
    parser.add_argument(
        "--baseline",
        type=Path,
        default=_REPO_ROOT / BASELINE_PATH,
    )
    args = parser.parse_args(argv)
    hits, residuals = scan_tree(_REPO_ROOT)
    module_hits = module_global_hits(hits)
    notes = {
        h.site_key: (
            f"owner={h.module}; kind={h.kind}; key={h.key_type_hint or '?'}; "
            f"invalidation={h.invalidation_hint or 'none-detected'}"
        )
        for h in module_hits
    }
    if args.update_baseline:
        payload = baseline_payload(hits, site_notes=notes)
        args.baseline.write_text(
            json.dumps(payload, indent=2, sort_keys=True) + "\n",
            encoding="utf-8",
        )
        print(
            f"Wrote {len(module_hits)} banked module globals "
            f"({len(hits)} total hits) to {args.baseline}"
        )
        return 0
    payload = {
        "schema_id": SCHEMA_ID,
        "schema_version": SCHEMA_VERSION,
        "hit_count": len(hits),
        "module_global_count": len(module_hits),
        "scope_counts": dict(sorted(Counter(h.scope for h in hits).items())),
        "hits": [asdict(h) for h in hits],
        "residuals": [asdict(r) for r in residuals],
        "bankable_sites": bankable_site_keys(hits),
    }
    if args.json:
        json.dump(payload, sys.stdout, indent=2, sort_keys=True)
        sys.stdout.write("\n")
        return 0
    print(
        f"hits={len(hits)} module_globals={len(module_hits)} "
        f"residuals={len(residuals)}"
    )
    for scope, n in Counter(h.scope for h in hits).most_common():
        print(f"  {n:5d}  {scope}")
    print("module globals:")
    for h in module_hits:
        inv = h.invalidation_hint or "none-detected"
        print(f"  {h.site_key}  inv={inv}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
