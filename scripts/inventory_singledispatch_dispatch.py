#!/usr/bin/env python3
"""Singledispatch dispatch curtain (atlas F-05 / TASK-330 DETECTOR).

Thin AST inventory for ``functools.singledispatch`` /
``singledispatchmethod`` (and tight ``.register`` on names bound by those
decorators). Hard-zero on the semantic cone ``src/lawvm/core`` +
``src/lawvm/substrate``. Tip residual is empty — regression curtain only.

Counts:
  - imports of ``singledispatch`` / ``singledispatchmethod`` (incl. aliases)
  - ``@singledispatch`` / ``@singledispatchmethod`` /
    ``@functools.singledispatch[method]``
  - ``@fn.register`` / ``@fn.register(T)`` / ``fn.register(...)`` when ``fn``
    was bound by a singledispatch decorator in the same module

Does not count bare ``ABC.register``, attribute-root aliases, or unrelated
``.register`` names. Prefer explicit ``match`` / nominal variant tables.

Tools profile is observation-only when scanned (``--scope tools|all``).
Does not touch FI apply waist. Evidence only — does not authorize replay.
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
_SEMANTIC_ROOTS = (
    _REPO_ROOT / "src" / "lawvm" / "core",
    _REPO_ROOT / "src" / "lawvm" / "substrate",
)
_TOOLING_ROOTS = (_REPO_ROOT / "src" / "lawvm" / "tools",)

SCHEMA_ID = "lawvm.singledispatch_dispatch_inventory"
SCHEMA_VERSION = 1

_DISPATCH_ATTRS = frozenset({"singledispatch", "singledispatchmethod"})
_HARD_ZERO_RESIDUAL_KINDS = frozenset({"parse_failure"})


@dataclass(frozen=True, slots=True)
class SingledispatchHit:
    path: str
    line: int
    kind: str
    name: str
    profile: str  # semantic | tooling

    @property
    def site_key(self) -> str:
        return f"{self.path}:{self.line}:{self.kind}:{self.name}"


@dataclass(frozen=True, slots=True)
class SingledispatchResidual:
    kind: str
    path: str
    detail: str


class SingledispatchCurtainError(RuntimeError):
    """Raised when the singledispatch hard-zero curtain gate fails."""


def _decorator_expr(node: ast.expr) -> ast.expr:
    return node.func if isinstance(node, ast.Call) else node


def _dispatch_decorator_origin(
    node: ast.expr,
    *,
    dispatch_alias_to_origin: dict[str, str],
    functools_modules: frozenset[str],
) -> str | None:
    """Return ``singledispatch`` / ``singledispatchmethod`` if ``node`` is one."""
    expr = _decorator_expr(node)
    if isinstance(expr, ast.Name) and expr.id in dispatch_alias_to_origin:
        return dispatch_alias_to_origin[expr.id]
    if (
        isinstance(expr, ast.Attribute)
        and expr.attr in _DISPATCH_ATTRS
        and isinstance(expr.value, ast.Name)
        and expr.value.id in functools_modules
    ):
        return expr.attr
    return None


def _is_register_on_dispatched(dec: ast.expr, dispatched: set[str]) -> bool:
    expr = _decorator_expr(dec)
    return (
        isinstance(expr, ast.Attribute)
        and expr.attr == "register"
        and isinstance(expr.value, ast.Name)
        and expr.value.id in dispatched
    )


def _call_is_function_decorator(tree: ast.AST, call: ast.Call) -> bool:
    for node in ast.walk(tree):
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            if call in node.decorator_list:
                return True
    return False


def scan_source(
    *,
    rel_path: str,
    text: str,
    profile: str,
) -> tuple[list[SingledispatchHit], SingledispatchResidual | None]:
    try:
        tree = ast.parse(text, filename=rel_path)
    except SyntaxError as exc:
        return [], SingledispatchResidual(kind="parse_failure", path=rel_path, detail=str(exc))

    hits: list[SingledispatchHit] = []
    dispatch_alias_to_origin: dict[str, str] = {}
    functools_modules: set[str] = set()

    for node in tree.body:
        if isinstance(node, ast.Import):
            for alias in node.names:
                if alias.name == "functools" or alias.name.startswith("functools."):
                    functools_modules.add(alias.asname or alias.name.split(".", 1)[0])
        elif isinstance(node, ast.ImportFrom):
            if node.module != "functools":
                continue
            for alias in node.names:
                if alias.name in _DISPATCH_ATTRS:
                    local = alias.asname or alias.name
                    dispatch_alias_to_origin[local] = alias.name
                    hits.append(
                        SingledispatchHit(
                            path=rel_path,
                            line=node.lineno,
                            kind=f"import_{alias.name}",
                            name=local,
                            profile=profile,
                        )
                    )

    functools_mods = frozenset(functools_modules)
    dispatched_fn_names: set[str] = set()

    for node in ast.walk(tree):
        if not isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            continue
        for dec in node.decorator_list:
            origin = _dispatch_decorator_origin(
                dec,
                dispatch_alias_to_origin=dispatch_alias_to_origin,
                functools_modules=functools_mods,
            )
            if origin is not None:
                hits.append(
                    SingledispatchHit(
                        path=rel_path,
                        line=node.lineno,
                        kind=f"decorator_{origin}",
                        name=node.name,
                        profile=profile,
                    )
                )
                dispatched_fn_names.add(node.name)
                continue
            if _is_register_on_dispatched(dec, dispatched_fn_names):
                hits.append(
                    SingledispatchHit(
                        path=rel_path,
                        line=node.lineno,
                        kind="register_decorator",
                        name=node.name,
                        profile=profile,
                    )
                )

    # Call-form registration: fn.register(T)(...) or fn.register(T)
    for node in ast.walk(tree):
        if not isinstance(node, ast.Call):
            continue
        func = node.func
        if not (
            isinstance(func, ast.Attribute)
            and func.attr == "register"
            and isinstance(func.value, ast.Name)
            and func.value.id in dispatched_fn_names
        ):
            continue
        # Decorator Call nodes are already counted via FunctionDef.decorator_list.
        if _call_is_function_decorator(tree, node):
            continue
        hits.append(
            SingledispatchHit(
                path=rel_path,
                line=node.lineno,
                kind="register_call",
                name=func.value.id,
                profile=profile,
            )
        )

    return hits, None


def _scan_file(
    path: Path, *, repo_root: Path, profile: str
) -> tuple[list[SingledispatchHit], SingledispatchResidual | None]:
    rel = str(path.relative_to(repo_root))
    try:
        text = path.read_text(encoding="utf-8")
    except OSError as exc:
        return [], SingledispatchResidual(kind="parse_failure", path=rel, detail=str(exc))
    return scan_source(rel_path=rel, text=text, profile=profile)


def _iter_py_files(root: Path) -> list[Path]:
    if not root.exists():
        return []
    out: list[Path] = []
    for path in sorted(root.rglob("*.py")):
        rel = path.as_posix()
        if "/tests/" in f"/{rel}" or path.name.startswith("test_"):
            continue
        out.append(path)
    return out


def scan_tree(
    *,
    repo_root: Path = _REPO_ROOT,
    semantic_roots: tuple[Path, ...] = _SEMANTIC_ROOTS,
    tooling_roots: tuple[Path, ...] = _TOOLING_ROOTS,
    include_tooling: bool = False,
) -> tuple[list[SingledispatchHit], list[SingledispatchResidual]]:
    hits: list[SingledispatchHit] = []
    residuals: list[SingledispatchResidual] = []
    profiles: list[tuple[str, tuple[Path, ...]]] = [("semantic", semantic_roots)]
    if include_tooling:
        profiles.append(("tooling", tooling_roots))
    for profile, roots in profiles:
        for root in roots:
            for path in _iter_py_files(root):
                file_hits, residual = _scan_file(path, repo_root=repo_root, profile=profile)
                hits.extend(file_hits)
                if residual is not None:
                    residuals.append(residual)
    return hits, residuals


def semantic_hits(hits: list[SingledispatchHit]) -> list[SingledispatchHit]:
    return [h for h in hits if h.profile == "semantic"]


def tooling_hits(hits: list[SingledispatchHit]) -> list[SingledispatchHit]:
    return [h for h in hits if h.profile == "tooling"]


def hard_zero_hits(hits: list[SingledispatchHit]) -> list[SingledispatchHit]:
    """Every semantic-cone hit is hard-zero (tip residual must stay empty)."""
    return semantic_hits(hits)


def hard_zero_residuals(
    residuals: list[SingledispatchResidual],
) -> list[SingledispatchResidual]:
    return [r for r in residuals if r.kind in _HARD_ZERO_RESIDUAL_KINDS]


def evaluate_hard_zero(
    hits: list[SingledispatchHit],
    residuals: list[SingledispatchResidual],
) -> None:
    hard_res = hard_zero_residuals(residuals)
    if hard_res:
        detail = "; ".join(f"{r.kind} {r.path}: {r.detail}" for r in hard_res)
        raise SingledispatchCurtainError(f"Hard-zero residuals: {detail}")
    hard = hard_zero_hits(hits)
    if hard:
        detail = "\n".join(f"  {h.site_key}" for h in hard)
        raise SingledispatchCurtainError(
            "Hard-zero singledispatch_dispatch hits (import/decorator/register on semantic cone):\n" + detail
        )


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--scope",
        choices=("semantic", "tools", "all"),
        default="semantic",
        help="semantic=core+substrate hard-zero; tools/all add observation-only tooling hits",
    )
    parser.add_argument("--json", action="store_true")
    parser.add_argument(
        "--check",
        action="store_true",
        help="Fail on any semantic-cone hit or parse residual (hard-zero)",
    )
    args = parser.parse_args(argv)

    include_tooling = args.scope in {"tools", "all"}
    hits, residuals = scan_tree(
        repo_root=_REPO_ROOT,
        include_tooling=include_tooling,
    )
    if args.scope == "tools":
        display_hits = tooling_hits(hits)
    elif args.scope == "all":
        display_hits = hits
    else:
        display_hits = semantic_hits(hits)

    if args.check:
        evaluate_hard_zero(hits, residuals)
        print(
            "OK singledispatch_dispatch "
            f"(semantic_hits={len(semantic_hits(hits))}, "
            f"tooling_hits={len(tooling_hits(hits))}, "
            f"hard_zero={len(hard_zero_hits(hits))})"
        )
        return 0

    payload = {
        "schema_id": SCHEMA_ID,
        "schema_version": SCHEMA_VERSION,
        "scope": args.scope,
        "total": len(display_hits),
        "kind_counts": dict(sorted(Counter(h.kind for h in display_hits).items())),
        "hits": [asdict(h) for h in display_hits],
        "residuals": [asdict(r) for r in residuals],
    }
    if args.json:
        json.dump(payload, sys.stdout, indent=2, sort_keys=True)
        sys.stdout.write("\n")
    else:
        print(f"scope={args.scope} total={payload['total']}")
        for kind, n in sorted(Counter(h.kind for h in display_hits).items()):
            print(f"  {n:5d}  {kind}")
        for hit in display_hits:
            print(f"  {hit.site_key}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
