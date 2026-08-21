#!/usr/bin/env python3
"""Mutation-during-iteration curtain (atlas O-06 / TASK-300 DETECTOR).

Thin exact-name AST inventory: a ``for`` that iterates a bare container name
(or ``.keys()`` / ``.values()`` / ``.items()`` / live subscript of that name)
must not mutate **that same name** in the loop body via mutating methods,
``del container[...]``, or ``container[...] =`` / aug-assign.

Hard-zero (never banked) on the semantic cone ``src/lawvm/core`` +
``src/lawvm/substrate``. Tip residual is empty — this is a regression curtain.

Sanctioned non-hits (do not count):
  - ``while`` work-queues / stacks (BFS drain shape)
  - snapshot iterables: ``for x in list|tuple|sorted|reversed|set|frozenset(...)``
  - mutating a *different* name than the iterated container
  - attribute/alias roots (``self.xs`` / ``ctx.bucket``) — exact-name only

Prefer ``for x in tuple(xs):`` / drain-``while``-queue; never append/delete the
live ``for`` iterable.

Tools profile is observation-only when scanned (``--scope tools|all``); those
sites are not a semantic hard-zero subject. Does not touch FI apply waist.
Evidence only — does not authorize replay.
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

SCHEMA_ID = "lawvm.mutation_during_iteration_inventory"
SCHEMA_VERSION = 1

_MUTATE_METHODS = frozenset(
    {
        "append",
        "extend",
        "insert",
        "pop",
        "remove",
        "clear",
        "add",
        "discard",
        "update",
        "setdefault",
        "popitem",
    }
)
_SNAPSHOT_CALLS = frozenset({"list", "tuple", "sorted", "reversed", "set", "frozenset"})
_VIEW_METHODS = frozenset({"keys", "values", "items"})
_HARD_ZERO_RESIDUAL_KINDS = frozenset({"parse_failure"})


@dataclass(frozen=True, slots=True)
class MutationDuringIterationHit:
    path: str
    line: int
    kind: str
    container: str
    profile: str  # semantic | tooling

    @property
    def site_key(self) -> str:
        return f"{self.path}:{self.line}:{self.kind}:{self.container}"


@dataclass(frozen=True, slots=True)
class MutationDuringIterationResidual:
    kind: str
    path: str
    detail: str


class MutationDuringIterationCurtainError(RuntimeError):
    """Raised when the mutation-during-iteration curtain gate fails."""


def _is_snapshot_iterable(node: ast.expr) -> bool:
    if isinstance(node, ast.Call) and isinstance(node.func, ast.Name):
        return node.func.id in _SNAPSHOT_CALLS
    return False


def _iterated_container_name(node: ast.expr) -> str | None:
    """Return the exact bare name of a live iterated container, or None.

    Counts: ``for x in xs``, ``for k in d.keys|values|items()``,
    ``for x in xs[i]`` (live subscript of a named container).
    Does not count attribute roots (``self.xs``, ``ctx.bucket``).
    """
    if isinstance(node, ast.Name):
        return node.id
    if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute):
        if node.func.attr in _VIEW_METHODS and isinstance(node.func.value, ast.Name):
            return node.func.value.id
    if isinstance(node, ast.Subscript) and isinstance(node.value, ast.Name):
        return node.value.id
    return None


def _mutation_kind_on_name(stmt: ast.AST, name: str) -> str | None:
    """If ``stmt`` mutates exact-name ``name``, return a short kind token."""
    for node in ast.walk(stmt):
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute):
            if (
                isinstance(node.func.value, ast.Name)
                and node.func.value.id == name
                and node.func.attr in _MUTATE_METHODS
            ):
                return f"method_{node.func.attr}"
        if isinstance(node, ast.Delete):
            for target in node.targets:
                if (
                    isinstance(target, ast.Subscript)
                    and isinstance(target.value, ast.Name)
                    and target.value.id == name
                ):
                    return "del_item"
                if isinstance(target, ast.Name) and target.id == name:
                    return "del_name"
        if isinstance(node, ast.Assign):
            for target in node.targets:
                if (
                    isinstance(target, ast.Subscript)
                    and isinstance(target.value, ast.Name)
                    and target.value.id == name
                ):
                    return "setitem"
        if isinstance(node, ast.AugAssign):
            target = node.target
            if (
                isinstance(target, ast.Subscript)
                and isinstance(target.value, ast.Name)
                and target.value.id == name
            ):
                return "aug_setitem"
            if isinstance(target, ast.Name) and target.id == name:
                return "aug_name"
    return None


def scan_source(
    *, rel_path: str, text: str, profile: str
) -> tuple[list[MutationDuringIterationHit], MutationDuringIterationResidual | None]:
    try:
        tree = ast.parse(text, filename=rel_path)
    except SyntaxError as exc:
        return [], MutationDuringIterationResidual(
            kind="parse_failure", path=rel_path, detail=str(exc)
        )

    hits: list[MutationDuringIterationHit] = []
    for node in ast.walk(tree):
        if not isinstance(node, ast.For):
            continue
        if _is_snapshot_iterable(node.iter):
            continue
        container = _iterated_container_name(node.iter)
        if container is None:
            continue
        for stmt in node.body:
            kind = _mutation_kind_on_name(stmt, container)
            if kind is None:
                continue
            hits.append(
                MutationDuringIterationHit(
                    path=rel_path,
                    line=node.lineno,
                    kind=kind,
                    container=container,
                    profile=profile,
                )
            )
            break
    return hits, None


def _scan_file(
    path: Path, *, repo_root: Path, profile: str
) -> tuple[list[MutationDuringIterationHit], MutationDuringIterationResidual | None]:
    rel = str(path.relative_to(repo_root))
    try:
        text = path.read_text(encoding="utf-8")
    except OSError as exc:
        return [], MutationDuringIterationResidual(
            kind="parse_failure", path=rel, detail=str(exc)
        )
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
) -> tuple[list[MutationDuringIterationHit], list[MutationDuringIterationResidual]]:
    hits: list[MutationDuringIterationHit] = []
    residuals: list[MutationDuringIterationResidual] = []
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


def semantic_hits(hits: list[MutationDuringIterationHit]) -> list[MutationDuringIterationHit]:
    return [h for h in hits if h.profile == "semantic"]


def tooling_hits(hits: list[MutationDuringIterationHit]) -> list[MutationDuringIterationHit]:
    return [h for h in hits if h.profile == "tooling"]


def hard_zero_hits(hits: list[MutationDuringIterationHit]) -> list[MutationDuringIterationHit]:
    """Every semantic-cone hit is hard-zero (tip residual must stay empty)."""
    return semantic_hits(hits)


def hard_zero_residuals(
    residuals: list[MutationDuringIterationResidual],
) -> list[MutationDuringIterationResidual]:
    return [r for r in residuals if r.kind in _HARD_ZERO_RESIDUAL_KINDS]


def evaluate_hard_zero(
    hits: list[MutationDuringIterationHit],
    residuals: list[MutationDuringIterationResidual],
) -> None:
    hard_res = hard_zero_residuals(residuals)
    if hard_res:
        detail = "; ".join(f"{r.kind} {r.path}: {r.detail}" for r in hard_res)
        raise MutationDuringIterationCurtainError(f"Hard-zero residuals: {detail}")
    hard = hard_zero_hits(hits)
    if hard:
        detail = "\n".join(f"  {h.site_key}" for h in hard)
        raise MutationDuringIterationCurtainError(
            "Hard-zero mutation-during-iteration hits "
            "(exact-name for + same-container mutate):\n" + detail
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
    # Always scan semantic roots (hard-zero subject); tools are observation-only.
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
            "OK mutation_during_iteration "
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
        for kind, n in Counter(payload["kind_counts"]).most_common():
            print(f"  {n:5d}  {kind}")
        for hit in display_hits:
            print(f"  {hit.site_key}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
