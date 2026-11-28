#!/usr/bin/env python3
"""Context-manager suppression and cleanup-accounting inventory (Packet1 #8).

Scans ``src/lawvm/core`` and ``src/lawvm/substrate`` for PY-401 / PY-404 /
enforcement §4.5 shapes:

- ``contextlib.suppress`` (hard zero)
- ``ExitStack`` / ``AsyncExitStack`` (hard zero in semantic cone)
- ``__exit__`` / ``__aexit__`` returns that can suppress (truthy / non-False)
- ``@contextmanager`` that swallows after ``yield`` (owned bank: ``named_swallow``)
- mechanical ``@contextmanager`` resource scopes (shrink-only bank)
- ``finally`` control flow (return/break/continue)
- ``finally`` raise of a new exception without cause (cleanup can replace primary)

Cousin: ``scripts/inventory_semantic_exc_lazy_async.py`` (core-only suppress /
finally CF day-one). This curtain owns the CM/cleanup cone for core+substrate.
Evidence only — does not authorize replay.
"""

import argparse
import ast
import json
import sys
from collections import Counter
from dataclasses import asdict, dataclass
from pathlib import Path

_REPO_ROOT = Path(__file__).resolve().parents[1]

SCHEMA_ID = "lawvm.context_manager_suppress_cleanup"
SCHEMA_VERSION = 1

BASELINE_PATH = Path("tests/data/context_manager_suppress_cleanup_baseline.json")

SCAN_ROOTS = (
    Path("src/lawvm/core"),
    Path("src/lawvm/substrate"),
)

_CONTEXTMANAGER_DECORATORS = frozenset({"contextmanager", "asynccontextmanager"})
_EXIT_DUNDERS = frozenset({"__exit__", "__aexit__"})
_EXIT_STACK_NAMES = frozenset({"ExitStack", "AsyncExitStack"})
_SUPPRESS_NAMES = frozenset({"suppress"})

# Shrink-only bankable kinds (mechanical scopes + sole owned suppress CM).
BANKABLE_KINDS = frozenset(
    {
        "cm_contextmanager_mechanical",
        "cm_contextmanager_suppress_owned",
    }
)

# Never banked — gate fails immediately.
_HARD_ZERO_HIT_KINDS = frozenset(
    {
        "cm_contextlib_suppress",
        "cm_exit_stack",
        "cm_exit_suppress_return",
        "cm_contextmanager_suppress_unowned",
        "cm_finally_control_flow",
        "cm_finally_raise_replaces",
    }
)

KNOWN_KINDS = BANKABLE_KINDS | _HARD_ZERO_HIT_KINDS
_HARD_ZERO_RESIDUAL_KINDS = frozenset({"parse_failure", "unknown_kind"})

# Sole owned suppress-via-contextmanager in the semantic cone (AGENTS.md §1.10).
_OWNED_SUPPRESS_CM_NAMES = frozenset({"named_swallow"})


@dataclass(frozen=True, slots=True)
class CmSuppressHit:
    path: str
    module: str
    line: int
    kind: str
    label: str
    snippet: str = ""

    @property
    def site_key(self) -> str:
        return f"{self.path}:{self.kind}:{self.label}"


@dataclass(frozen=True, slots=True)
class CmSuppressResidual:
    kind: str
    module: str
    detail: str
    path: str = ""


class CmSuppressCleanupCurtainError(RuntimeError):
    """Raised when the CM suppress/cleanup curtain gate fails."""


def _path_to_module(path: Path, src_root: Path) -> str:
    rel = path.relative_to(src_root).with_suffix("")
    parts = list(rel.parts)
    if parts and parts[-1] == "__init__":
        parts = parts[:-1]
    return ".".join(parts)


def _snippet(source_lines: list[str], lineno: int) -> str:
    if 1 <= lineno <= len(source_lines):
        return source_lines[lineno - 1].strip()[:240]
    return ""


def _call_name(func: ast.expr) -> str:
    if isinstance(func, ast.Name):
        return func.id
    if isinstance(func, ast.Attribute):
        return func.attr
    return ""


def _is_contextmanager_function(node: ast.FunctionDef | ast.AsyncFunctionDef) -> bool:
    for decorator in node.decorator_list:
        if isinstance(decorator, ast.Name):
            if decorator.id in _CONTEXTMANAGER_DECORATORS:
                return True
        elif isinstance(decorator, ast.Attribute):
            if decorator.attr in _CONTEXTMANAGER_DECORATORS:
                return True
        elif isinstance(decorator, ast.Call):
            callee = decorator.func
            if isinstance(callee, ast.Name) and callee.id in _CONTEXTMANAGER_DECORATORS:
                return True
            if isinstance(callee, ast.Attribute) and callee.attr in _CONTEXTMANAGER_DECORATORS:
                return True
    return False


def _handler_suppresses(handler: ast.ExceptHandler) -> bool:
    """True when the handler can exit without re-raising (suppresses)."""
    for stmt in ast.walk(handler):
        if isinstance(stmt, ast.Raise):
            return False
    return True


def _body_has_yield_excluding_nested_defs(stmts: list[ast.stmt]) -> bool:
    stack: list[ast.AST] = list(stmts)
    while stack:
        node = stack.pop()
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.Lambda, ast.ClassDef)):
            continue
        if isinstance(node, (ast.Yield, ast.YieldFrom)):
            return True
        stack.extend(ast.iter_child_nodes(node))
    return False


def _contextmanager_suppresses(node: ast.FunctionDef | ast.AsyncFunctionDef) -> bool:
    """True when a try-around-yield handler can swallow without re-raising.

    Nested helper defs (e.g. signal teardown using ``named_swallow``) are
    ignored so mechanical CMs are not false-positived.
    """
    stack: list[ast.AST] = list(node.body)
    while stack:
        cur = stack.pop()
        if isinstance(cur, (ast.FunctionDef, ast.AsyncFunctionDef, ast.Lambda, ast.ClassDef)):
            continue
        if isinstance(cur, ast.Try):
            if _body_has_yield_excluding_nested_defs(cur.body) or _body_has_yield_excluding_nested_defs(
                cur.orelse
            ):
                for handler in cur.handlers:
                    if _handler_suppresses(handler):
                        return True
        stack.extend(ast.iter_child_nodes(cur))
    return False


def _exit_return_can_suppress(node: ast.Return) -> bool:
    """Truthy returns from __exit__ suppress the active exception."""
    value = node.value
    if value is None:
        return False
    if isinstance(value, ast.Constant):
        return bool(value.value)
    # Non-constant return may suppress — hard-zero in semantic cone.
    return True


def _iter_finally_control_flow(
    finalbody: list[ast.stmt],
) -> list[tuple[str, int, ast.AST]]:
    found: list[tuple[str, int, ast.AST]] = []
    for stmt in finalbody:
        for inner in ast.walk(stmt):
            if isinstance(inner, ast.Return):
                found.append(("return", inner.lineno, inner))
            elif isinstance(inner, ast.Break):
                found.append(("break", inner.lineno, inner))
            elif isinstance(inner, ast.Continue):
                found.append(("continue", inner.lineno, inner))
    return found


def scan_source(
    *, rel_path: str, module: str, text: str
) -> tuple[list[CmSuppressHit], CmSuppressResidual | None]:
    hits: list[CmSuppressHit] = []
    source_lines = text.splitlines()
    try:
        tree = ast.parse(text, filename=rel_path)
    except SyntaxError as exc:
        return [], CmSuppressResidual(
            kind="parse_failure",
            module=module,
            detail=str(exc)[:240],
            path=rel_path,
        )

    def record(kind: str, label: str, node: ast.AST) -> None:
        lineno = getattr(node, "lineno", 0)
        hits.append(
            CmSuppressHit(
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
            name = _call_name(node.func)
            if name in _SUPPRESS_NAMES:
                record("cm_contextlib_suppress", name, node)
            if name in _EXIT_STACK_NAMES:
                record("cm_exit_stack", name, node)

        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            if node.name in _EXIT_DUNDERS:
                for stmt in ast.walk(node):
                    if isinstance(stmt, ast.Return) and _exit_return_can_suppress(stmt):
                        record("cm_exit_suppress_return", node.name, stmt)

            if _is_contextmanager_function(node):
                if _contextmanager_suppresses(node):
                    if node.name in _OWNED_SUPPRESS_CM_NAMES:
                        record("cm_contextmanager_suppress_owned", node.name, node)
                    else:
                        record("cm_contextmanager_suppress_unowned", node.name, node)
                else:
                    record("cm_contextmanager_mechanical", node.name, node)

        if isinstance(node, ast.Try) and node.finalbody:
            for kind, _lineno, inner in _iter_finally_control_flow(node.finalbody):
                record("cm_finally_control_flow", kind, inner)
            for stmt in node.finalbody:
                for inner in ast.walk(stmt):
                    if isinstance(inner, ast.Raise) and inner.exc is not None:
                        # Bare ``raise`` has exc=None (re-raise). A new exception
                        # without cause can replace the primary (PY-404).
                        if inner.cause is None:
                            record("cm_finally_raise_replaces", "raise", inner)

    unknown = [h for h in hits if h.kind not in KNOWN_KINDS]
    if unknown:
        return hits, CmSuppressResidual(
            kind="unknown_kind",
            module=module,
            detail=f"{unknown[0].site_key} (line {unknown[0].line})",
            path=rel_path,
        )
    return hits, None


def scan_tree(repo_root: Path) -> tuple[list[CmSuppressHit], list[CmSuppressResidual]]:
    hits: list[CmSuppressHit] = []
    residuals: list[CmSuppressResidual] = []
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


def bankable_hits(hits: list[CmSuppressHit]) -> list[CmSuppressHit]:
    return [h for h in hits if h.kind in BANKABLE_KINDS]


def bankable_site_keys(hits: list[CmSuppressHit]) -> list[str]:
    return sorted(h.site_key for h in bankable_hits(hits))


def hard_zero_hits(hits: list[CmSuppressHit]) -> list[CmSuppressHit]:
    return [h for h in hits if h.kind in _HARD_ZERO_HIT_KINDS]


def hard_zero_residuals(
    residuals: list[CmSuppressResidual],
) -> list[CmSuppressResidual]:
    return [r for r in residuals if r.kind in _HARD_ZERO_RESIDUAL_KINDS]


def baseline_payload(
    hits: list[CmSuppressHit],
    *,
    site_notes: dict[str, str] | None = None,
) -> dict[str, object]:
    return {
        "_doc": (
            "Shrink-only banked context-manager sites in semantic-profile "
            "core+substrate (PY-401 / PY-404 / Packet1 #8). Hard-zero kinds "
            "(contextlib.suppress, ExitStack, truthy __exit__ returns, "
            "unowned suppress-via-@contextmanager, finally control flow, "
            "finally raise-without-cause) are never banked. Regenerate with "
            "`uv run python scripts/inventory_context_manager_suppress_cleanup.py "
            "--update-baseline` after paying down sites. Does not authorize "
            "replay or prove full cleanup-account completeness at boundaries."
        ),
        "schema_id": SCHEMA_ID,
        "schema_version": SCHEMA_VERSION,
        "banked_sites": bankable_site_keys(hits),
        "kind_counts": dict(sorted(Counter(h.kind for h in hits).items())),
        "site_notes": site_notes or {},
    }


def load_baseline(path: Path) -> dict[str, object]:
    return json.loads(path.read_text(encoding="utf-8"))


def evaluate_against_baseline(
    hits: list[CmSuppressHit],
    residuals: list[CmSuppressResidual],
    baseline: dict[str, object],
) -> None:
    hard_r = hard_zero_residuals(residuals)
    if hard_r:
        raise CmSuppressCleanupCurtainError(
            "Hard-zero residuals:\n"
            + "\n".join(f"  {r.kind} {r.path} {r.detail}" for r in hard_r)
        )
    hard_h = hard_zero_hits(hits)
    if hard_h:
        raise CmSuppressCleanupCurtainError(
            "Hard-zero CM suppress/cleanup sites:\n"
            + "\n".join(f"  {h.path}:{h.line} {h.kind} {h.label}" for h in hard_h)
        )
    banked_raw = baseline.get("banked_sites", [])
    if not isinstance(banked_raw, list):
        raise CmSuppressCleanupCurtainError("baseline banked_sites must be a list")
    # Keys omit the line so unrelated edits do not churn the baseline; compare
    # as multisets so a second same-named site in one file is still new.
    banked = Counter(str(item) for item in banked_raw)
    current = Counter(bankable_site_keys(hits))
    new = sorted((current - banked).elements())
    if new:
        raise CmSuppressCleanupCurtainError(
            "New unbanked context-manager sites:\n  " + "\n  ".join(new)
        )
    stale = sorted((banked - current).elements())
    if stale:
        raise CmSuppressCleanupCurtainError(
            "Baseline lists paid-down sites — shrink the baseline:\n  "
            + "\n  ".join(stale)
        )


def _default_site_notes(hits: list[CmSuppressHit]) -> dict[str, str]:
    notes: dict[str, str] = {}
    for h in bankable_hits(hits):
        if h.kind == "cm_contextmanager_suppress_owned":
            notes[h.site_key] = (
                "Owned suppress-via-@contextmanager (named_swallow): emits typed "
                "Finding; programming bugs re-raise; sole semantic-cone swallow CM."
            )
        else:
            notes[h.site_key] = (
                "Mechanical @contextmanager resource/lifetime scope; must not "
                "suppress exceptions or change semantic state (PY-122 / PY-401)."
            )
    return notes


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
    notes = _default_site_notes(hits)
    if args.update_baseline:
        payload = baseline_payload(hits, site_notes=notes)
        args.baseline.write_text(
            json.dumps(payload, indent=2, sort_keys=True) + "\n",
            encoding="utf-8",
        )
        print(f"Wrote {len(bankable_site_keys(hits))} banked sites to {args.baseline}")
        return 0
    payload = {
        "schema_id": SCHEMA_ID,
        "schema_version": SCHEMA_VERSION,
        "hit_count": len(hits),
        "kind_counts": dict(sorted(Counter(h.kind for h in hits).items())),
        "hits": [asdict(h) for h in hits],
        "residuals": [asdict(r) for r in residuals],
        "hard_zero": [f"{h.path}:{h.line}:{h.kind}:{h.label}" for h in hard_zero_hits(hits)],
        "bankable": bankable_site_keys(hits),
    }
    if args.json:
        json.dump(payload, sys.stdout, indent=2, sort_keys=True)
        sys.stdout.write("\n")
        return 0
    print(f"hits={len(hits)} residuals={len(residuals)}")
    for kind, n in Counter(h.kind for h in hits).most_common():
        print(f"  {n:5d}  {kind}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
