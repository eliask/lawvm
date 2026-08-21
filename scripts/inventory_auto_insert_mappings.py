#!/usr/bin/env python3
"""Auto-insert mapping curtain (atlas O-05 / TASK-323 DETECTOR).

Census + ratchet for ``defaultdict`` / ``Counter`` / ``ChainMap`` on the
semantic cone (``src/lawvm/core`` + ``src/lawvm/substrate``).

Hard-zero (never banked):
  - any ``ChainMap`` import, annotation, constructor, or field factory

Observation + shrink-only retained bank:
  - ``defaultdict`` / ``Counter`` classified as **retained** when assigned to a
    class-body field, used as ``field(default_factory=...)``, assigned to
    ``self.*``, or returned as a raw constructor call
  - otherwise constructors are **phase_local** (local accumulation; Pro
    guidance: project to sorted rows / ``tuple`` / ``FrozenDict`` before escape)

``OrderedDict`` LRU workspaces are intentionally **out of scope** (documented
phase-local caches; not O-05 debt). Does not ban Counter in cnf/filter
accounting. Does not touch FI apply. Evidence only — does not authorize replay.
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

SCHEMA_ID = "lawvm.auto_insert_mappings_inventory"
SCHEMA_VERSION = 1
BASELINE_PATH = Path("tests/data/auto_insert_mappings_baseline.json")

_AUTO_INSERT_MECHANISMS = frozenset({"defaultdict", "Counter", "ChainMap"})
_RETAINED_MECHANISMS = frozenset({"defaultdict", "Counter"})
_HARD_ZERO_RESIDUAL_KINDS = frozenset({"parse_failure"})


@dataclass(frozen=True, slots=True)
class AutoInsertHit:
    path: str
    line: int
    mechanism: str  # defaultdict | Counter | ChainMap
    kind: str  # import | annotation | constructor | field_default_factory
    disposition: str  # hard_zero | retained | phase_local
    symbol: str
    profile: str  # semantic
    detail: str = ""

    @property
    def site_key(self) -> str:
        return (
            f"{self.path}:{self.line}:{self.mechanism}:"
            f"{self.kind}:{self.disposition}:{self.symbol}"
        )


@dataclass(frozen=True, slots=True)
class AutoInsertResidual:
    kind: str
    path: str
    detail: str


class AutoInsertCurtainError(RuntimeError):
    """Raised when the auto-insert mapping curtain gate fails."""


def _call_leaf_name(func: ast.expr) -> str:
    if isinstance(func, ast.Name):
        return func.id
    if isinstance(func, ast.Attribute):
        return func.attr
    return ""


def _annotation_mentions(node: ast.expr | None, names: frozenset[str]) -> list[str]:
    if node is None:
        return []
    found: list[str] = []

    def walk(n: ast.expr) -> None:
        if isinstance(n, ast.Name):
            if n.id in names:
                found.append(n.id)
            return
        if isinstance(n, ast.Attribute):
            if n.attr in names:
                found.append(n.attr)
            walk(n.value)
            return
        if isinstance(n, ast.Subscript):
            walk(n.value)
            if isinstance(n.slice, ast.Tuple):
                for elt in n.slice.elts:
                    walk(elt)
            else:
                walk(n.slice)
            return
        if isinstance(n, ast.BinOp) and isinstance(n.op, ast.BitOr):
            walk(n.left)
            walk(n.right)

    walk(node)
    return found


def _field_default_factory_name(node: ast.expr | None) -> str | None:
    if not isinstance(node, ast.Call):
        return None
    if _call_leaf_name(node.func) != "field":
        return None
    for keyword in node.keywords:
        if keyword.arg != "default_factory":
            continue
        if isinstance(keyword.value, ast.Name):
            return keyword.value.id
        if isinstance(keyword.value, ast.Attribute):
            return keyword.value.attr
    return None


class _AutoInsertVisitor(ast.NodeVisitor):
    def __init__(self, *, rel_path: str) -> None:
        self.rel_path = rel_path
        self.hits: list[AutoInsertHit] = []
        self._func_depth = 0
        self._class_stack: list[str] = []

    def _add(
        self,
        *,
        line: int,
        mechanism: str,
        kind: str,
        disposition: str,
        symbol: str,
        detail: str = "",
    ) -> None:
        self.hits.append(
            AutoInsertHit(
                path=self.rel_path,
                line=line,
                mechanism=mechanism,
                kind=kind,
                disposition=disposition,
                symbol=symbol,
                profile="semantic",
                detail=detail,
            )
        )

    def visit_ImportFrom(self, node: ast.ImportFrom) -> None:
        if node.module not in {"collections", "collections.abc"}:
            return
        for alias in node.names:
            name = alias.name
            # Imports of defaultdict/Counter are not escapes; ChainMap import
            # is hard-zero (tip residual must stay empty).
            if name != "ChainMap":
                continue
            self._add(
                line=node.lineno,
                mechanism=name,
                kind="import",
                disposition="hard_zero",
                symbol=alias.asname or name,
                detail=f"from {node.module} import {name}",
            )

    def visit_ClassDef(self, node: ast.ClassDef) -> None:
        self._class_stack.append(node.name)
        self.generic_visit(node)
        self._class_stack.pop()

    def visit_FunctionDef(self, node: ast.FunctionDef) -> None:
        self._func_depth += 1
        self.generic_visit(node)
        self._func_depth -= 1

    def visit_AsyncFunctionDef(self, node: ast.AsyncFunctionDef) -> None:
        self._func_depth += 1
        self.generic_visit(node)
        self._func_depth -= 1

    def visit_AnnAssign(self, node: ast.AnnAssign) -> None:
        mentioned = _annotation_mentions(node.annotation, _AUTO_INSERT_MECHANISMS)
        factory = _field_default_factory_name(node.value)
        in_class_body = bool(self._class_stack) and self._func_depth == 0
        target_name = ""
        if isinstance(node.target, ast.Name):
            target_name = node.target.id
        elif isinstance(node.target, ast.Attribute):
            target_name = node.target.attr

        for mechanism in mentioned:
            if mechanism == "ChainMap":
                disposition = "hard_zero"
            elif in_class_body:
                disposition = "retained"
            else:
                disposition = "phase_local"
            self._add(
                line=node.lineno,
                mechanism=mechanism,
                kind="annotation",
                disposition=disposition,
                symbol=target_name or mechanism,
                detail="class_body" if in_class_body else "local_or_param",
            )

        if factory in _AUTO_INSERT_MECHANISMS:
            assert factory is not None
            if factory == "ChainMap":
                disposition = "hard_zero"
            elif in_class_body:
                disposition = "retained"
            else:
                disposition = "phase_local"
            self._add(
                line=node.lineno,
                mechanism=factory,
                kind="field_default_factory",
                disposition=disposition,
                symbol=target_name or factory,
                detail="field(default_factory=...)",
            )

        # Constructor on the RHS of a local annotated assign (counts: Counter = Counter()).
        if isinstance(node.value, ast.Call):
            leaf = _call_leaf_name(node.value.func)
            if leaf in _AUTO_INSERT_MECHANISMS:
                self._record_constructor(node.value, leaf, assigned_to=target_name)
        self.generic_visit(node)

    def visit_Assign(self, node: ast.Assign) -> None:
        if isinstance(node.value, ast.Call):
            leaf = _call_leaf_name(node.value.func)
            if leaf in _AUTO_INSERT_MECHANISMS:
                assigned_to = ""
                disposition_hint: str | None = None
                for target in node.targets:
                    if (
                        isinstance(target, ast.Attribute)
                        and isinstance(target.value, ast.Name)
                        and target.value.id == "self"
                    ):
                        assigned_to = target.attr
                        disposition_hint = "retained"
                        break
                    if isinstance(target, ast.Name):
                        assigned_to = target.id
                self._record_constructor(
                    node.value,
                    leaf,
                    assigned_to=assigned_to,
                    disposition_override=disposition_hint,
                )
        self.generic_visit(node)

    def visit_Return(self, node: ast.Return) -> None:
        if node.value is None:
            return
        if isinstance(node.value, ast.Call):
            leaf = _call_leaf_name(node.value.func)
            if leaf in _AUTO_INSERT_MECHANISMS:
                if leaf == "ChainMap":
                    disposition = "hard_zero"
                else:
                    disposition = "retained"
                self._add(
                    line=node.lineno,
                    mechanism=leaf,
                    kind="constructor",
                    disposition=disposition,
                    symbol=leaf,
                    detail="return_raw_constructor",
                )
        self.generic_visit(node)

    def visit_Call(self, node: ast.Call) -> None:
        # Constructors already recorded from Assign/AnnAssign/Return parents;
        # catch bare expression calls (rare) and nested uses.
        leaf = _call_leaf_name(node.func)
        if leaf not in _AUTO_INSERT_MECHANISMS:
            self.generic_visit(node)
            return
        # Nested Call visited after parent Assign/Return may double-count.
        # Only record bare/expression constructors not already owned by a
        # parent recorder — use a marker via parent stack is heavy; instead
        # skip generic_visit's re-entry by recording only when parent did not.
        # Practical approach: record all Call sites once via generic walk, but
        # Assign/AnnAssign/Return already recorded — avoid double by not
        # recording here and only using those entry points + a final walk for
        # unowned calls.
        self.generic_visit(node)

    def _record_constructor(
        self,
        node: ast.Call,
        mechanism: str,
        *,
        assigned_to: str = "",
        disposition_override: str | None = None,
    ) -> None:
        if mechanism == "ChainMap":
            disposition = "hard_zero"
        elif disposition_override is not None:
            disposition = disposition_override
        else:
            disposition = "phase_local"
        self._add(
            line=node.lineno,
            mechanism=mechanism,
            kind="constructor",
            disposition=disposition,
            symbol=assigned_to or mechanism,
            detail=disposition_override or "local_accumulation",
        )


def scan_source(
    *, rel_path: str, text: str, profile: str = "semantic"
) -> tuple[list[AutoInsertHit], AutoInsertResidual | None]:
    del profile  # semantic-only curtain today
    try:
        tree = ast.parse(text, filename=rel_path)
    except SyntaxError as exc:
        return [], AutoInsertResidual(kind="parse_failure", path=rel_path, detail=str(exc))

    visitor = _AutoInsertVisitor(rel_path=rel_path)
    visitor.visit(tree)

    # Catch constructor calls not reached via Assign/AnnAssign/Return owners
    # (e.g. Counter(x for x in xs) as a call-arg, or expression statement).
    owned_lines = {
        (h.line, h.mechanism)
        for h in visitor.hits
        if h.kind in {"constructor", "field_default_factory"}
    }
    for node in ast.walk(tree):
        if not isinstance(node, ast.Call):
            continue
        leaf = _call_leaf_name(node.func)
        if leaf not in _AUTO_INSERT_MECHANISMS:
            continue
        if (node.lineno, leaf) in owned_lines:
            continue
        if leaf == "ChainMap":
            disposition = "hard_zero"
        else:
            disposition = "phase_local"
        visitor.hits.append(
            AutoInsertHit(
                path=rel_path,
                line=node.lineno,
                mechanism=leaf,
                kind="constructor",
                disposition=disposition,
                symbol=leaf,
                profile="semantic",
                detail="unowned_call",
            )
        )

    return visitor.hits, None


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


def _scan_file(
    path: Path, *, repo_root: Path
) -> tuple[list[AutoInsertHit], AutoInsertResidual | None]:
    rel = str(path.relative_to(repo_root))
    try:
        text = path.read_text(encoding="utf-8")
    except OSError as exc:
        return [], AutoInsertResidual(kind="parse_failure", path=rel, detail=str(exc))
    return scan_source(rel_path=rel, text=text)


def scan_tree(
    *,
    repo_root: Path = _REPO_ROOT,
    semantic_roots: tuple[Path, ...] = _SEMANTIC_ROOTS,
) -> tuple[list[AutoInsertHit], list[AutoInsertResidual]]:
    hits: list[AutoInsertHit] = []
    residuals: list[AutoInsertResidual] = []
    for root in semantic_roots:
        for path in _iter_py_files(root):
            file_hits, residual = _scan_file(path, repo_root=repo_root)
            hits.extend(file_hits)
            if residual is not None:
                residuals.append(residual)
    hits.sort(key=lambda h: (h.path, h.line, h.mechanism, h.kind, h.disposition))
    return hits, residuals


def hard_zero_hits(hits: list[AutoInsertHit]) -> list[AutoInsertHit]:
    return [h for h in hits if h.disposition == "hard_zero" or h.mechanism == "ChainMap"]


def retained_hits(hits: list[AutoInsertHit]) -> list[AutoInsertHit]:
    return [
        h
        for h in hits
        if h.disposition == "retained" and h.mechanism in _RETAINED_MECHANISMS
    ]


def phase_local_hits(hits: list[AutoInsertHit]) -> list[AutoInsertHit]:
    return [h for h in hits if h.disposition == "phase_local"]


def hard_zero_residuals(
    residuals: list[AutoInsertResidual],
) -> list[AutoInsertResidual]:
    return [r for r in residuals if r.kind in _HARD_ZERO_RESIDUAL_KINDS]


def retained_site_keys(hits: list[AutoInsertHit]) -> list[str]:
    return sorted({h.site_key for h in retained_hits(hits)})


def load_baseline(path: Path) -> dict[str, object]:
    return json.loads(path.read_text(encoding="utf-8"))


def baseline_payload(hits: list[AutoInsertHit]) -> dict[str, object]:
    retained = retained_hits(hits)
    return {
        "_doc": (
            "Shrink-only banked retained defaultdict/Counter sites on the "
            "semantic cone (atlas O-05 / TASK-323). ChainMap is hard-zero "
            "(never banked). Phase-local constructors stay observation-only. "
            "OrderedDict LRU workspaces are out of scope. Regenerate with "
            "`uv run python scripts/inventory_auto_insert_mappings.py "
            "--update-baseline`. Does not authorize replay."
        ),
        "schema_id": SCHEMA_ID,
        "schema_version": SCHEMA_VERSION,
        "banked_retained_sites": retained_site_keys(hits),
        "retained_count": len(retained_site_keys(hits)),
        "mechanism_counts": dict(
            sorted(Counter(h.mechanism for h in hits).items())
        ),
        "disposition_counts": dict(
            sorted(Counter(h.disposition for h in hits).items())
        ),
        "site_notes": {
            h.site_key: (
                "retained auto-insert mapping field/return; project to "
                "sorted rows / FrozenDict before waist escape, or delete"
            )
            for h in retained
        },
    }


def evaluate_hard_zero(
    hits: list[AutoInsertHit],
    residuals: list[AutoInsertResidual],
) -> None:
    hard_res = hard_zero_residuals(residuals)
    if hard_res:
        detail = "; ".join(f"{r.kind} {r.path}: {r.detail}" for r in hard_res)
        raise AutoInsertCurtainError(f"Hard-zero residuals: {detail}")
    hard = hard_zero_hits(hits)
    if hard:
        detail = "\n".join(f"  {h.site_key}" for h in hard)
        raise AutoInsertCurtainError(
            "Hard-zero ChainMap / auto-insert hits on semantic cone:\n" + detail
        )


def evaluate_against_baseline(
    hits: list[AutoInsertHit],
    residuals: list[AutoInsertResidual],
    baseline: dict[str, object],
) -> None:
    evaluate_hard_zero(hits, residuals)
    banked_raw = baseline.get("banked_retained_sites", [])
    if not isinstance(banked_raw, list):
        raise AutoInsertCurtainError("baseline.banked_retained_sites must be a list")
    banked = {str(item) for item in banked_raw}
    current = set(retained_site_keys(hits))
    new_sites = sorted(current - banked)
    if new_sites:
        raise AutoInsertCurtainError(
            "New unbanked retained defaultdict/Counter sites:\n  "
            + "\n  ".join(new_sites)
        )
    stale = sorted(banked - current)
    if stale:
        raise AutoInsertCurtainError(
            "Baseline lists paid-down retained sites — shrink it:\n  "
            + "\n  ".join(stale)
        )


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--json", action="store_true")
    parser.add_argument(
        "--check",
        action="store_true",
        help="Fail on ChainMap / hard-zero residuals and new retained sites",
    )
    parser.add_argument(
        "--update-baseline",
        action="store_true",
        help="Rewrite tests/data/auto_insert_mappings_baseline.json from tip scan",
    )
    args = parser.parse_args(argv)

    hits, residuals = scan_tree(repo_root=_REPO_ROOT)

    if args.update_baseline:
        evaluate_hard_zero(hits, residuals)
        path = _REPO_ROOT / BASELINE_PATH
        path.write_text(
            json.dumps(baseline_payload(hits), indent=2, sort_keys=True) + "\n",
            encoding="utf-8",
        )
        print(f"Wrote {path} retained={len(retained_site_keys(hits))}")
        return 0

    if args.check:
        baseline_path = _REPO_ROOT / BASELINE_PATH
        if not baseline_path.exists():
            raise SystemExit(f"Missing baseline {baseline_path}; run --update-baseline")
        evaluate_against_baseline(hits, residuals, load_baseline(baseline_path))
        print(
            "OK auto_insert_mappings "
            f"(hits={len(hits)}, retained={len(retained_hits(hits))}, "
            f"phase_local={len(phase_local_hits(hits))}, "
            f"hard_zero={len(hard_zero_hits(hits))})"
        )
        return 0

    payload = {
        "schema_id": SCHEMA_ID,
        "schema_version": SCHEMA_VERSION,
        "total": len(hits),
        "mechanism_counts": dict(sorted(Counter(h.mechanism for h in hits).items())),
        "disposition_counts": dict(
            sorted(Counter(h.disposition for h in hits).items())
        ),
        "kind_counts": dict(sorted(Counter(h.kind for h in hits).items())),
        "hits": [asdict(h) for h in hits],
        "residuals": [asdict(r) for r in residuals],
    }
    if args.json:
        json.dump(payload, sys.stdout, indent=2, sort_keys=True)
        sys.stdout.write("\n")
    else:
        print(f"total={payload['total']}")
        for key, n in Counter(payload["disposition_counts"]).most_common():
            print(f"  disposition {n:5d}  {key}")
        for key, n in Counter(payload["mechanism_counts"]).most_common():
            print(f"  mechanism   {n:5d}  {key}")
        for hit in retained_hits(hits):
            print(f"  RETAINED {hit.site_key}")
        for hit in hard_zero_hits(hits):
            print(f"  HARD_ZERO {hit.site_key}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
