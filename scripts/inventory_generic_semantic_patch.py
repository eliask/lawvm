#!/usr/bin/env python3
"""Capability-level AST gate for generic same-type semantic field patching.

Detects the *capability* (Pro §6.2), not one token:

  - ``with_fields(**…)`` method definitions
  - ``with_status(**…)`` / ``copy_with`` / ``evolve`` / ``patch`` with kwargs
  - ``dataclasses.replace`` (or alias) used with ``**`` dynamic field maps
  - ``# type: ignore[…]`` on a replace call that passes dynamic changes

Enforcement posture (day-one):

  - ``with_fields_variadic_def``: shrink-only bank; **new** defs fail (hard-zero
    growth). Existing August campaign methods stay banked until SUCCESSOR-1..3
    delete them — this lane does not mass-delete.
  - Other capability kinds: shrink-only bank / no-growth.
  - Plain ``dataclasses.replace(obj, field=…)`` with explicit keywords is
    **not** this gate (see ``inventory_replace_call_sites.py``); limits are
    documented in the design note.

This is a **definition** (+ co-located replace/**) inventory. It is **not** a
complete type-resolved call-site permission check (§6.3 residual).

Evidence only — does not authorize replay.
"""

from __future__ import annotations

import argparse
import ast
import json
import sys
import tokenize
from collections import Counter
from collections.abc import Sequence
from dataclasses import asdict, dataclass
from io import BytesIO
from pathlib import Path

_REPO_ROOT = Path(__file__).resolve().parents[1]
_DEFAULT_ROOTS = (
    _REPO_ROOT / "src" / "lawvm" / "core",
    _REPO_ROOT / "src" / "lawvm" / "substrate",
)

SCHEMA_ID = "lawvm.generic_semantic_patch_inventory"
SCHEMA_VERSION = 1
BASELINE_SCHEMA_ID = "lawvm.generic_semantic_patch_baseline"
BASELINE_PATH = Path("tests/data/generic_semantic_patch_baseline.json")

# All detected capability kinds are banked shrink-only (no growth).
# New with_fields defs are the primary hard-zero-growth tooth.
KINDS = frozenset(
    {
        "with_fields_variadic_def",
        "with_status_variadic_def",
        "copy_with_evolve_patch_variadic_def",
        "replace_starstar_call",
        "type_ignore_on_replace",
    }
)
_GENERIC_PATCH_METHOD_NAMES = frozenset({"copy_with", "evolve", "patch"})
_REPLACE_CALLEE_NAMES = frozenset({"replace", "dc_replace"})


@dataclass(frozen=True, slots=True)
class GenericPatchHit:
    path: str
    line: int
    kind: str
    class_name: str | None
    method_name: str | None
    label: str

    @property
    def site_key(self) -> str:
        owner = self.class_name or "<module>"
        method = self.method_name or "<none>"
        return f"{self.path}:{self.line}:{self.kind}:{owner}.{method}"


@dataclass(frozen=True, slots=True)
class GenericPatchResidual:
    kind: str
    path: str
    detail: str


class GenericSemanticPatchCurtainError(RuntimeError):
    """Raised when the generic semantic-patch curtain gate fails."""


def _has_variadic_kwonly(func: ast.FunctionDef | ast.AsyncFunctionDef) -> bool:
    return func.args.kwarg is not None


def _is_replace_call(node: ast.Call) -> bool:
    func = node.func
    if isinstance(func, ast.Name) and func.id in _REPLACE_CALLEE_NAMES:
        return True
    if isinstance(func, ast.Attribute) and func.attr == "replace":
        return True
    return False


def _call_uses_starstar(node: ast.Call) -> bool:
    return any(kw.arg is None for kw in node.keywords)


def _build_parents(tree: ast.AST) -> dict[ast.AST, ast.AST]:
    parents: dict[ast.AST, ast.AST] = {}
    for parent in ast.walk(tree):
        for child in ast.iter_child_nodes(parent):
            parents[child] = parent
    return parents


def _ancestor_class(
    node: ast.AST, parents: dict[ast.AST, ast.AST]
) -> ast.ClassDef | None:
    cur: ast.AST | None = node
    while cur is not None:
        if isinstance(cur, ast.ClassDef):
            return cur
        cur = parents.get(cur)
    return None


def _ancestor_function(
    node: ast.AST, parents: dict[ast.AST, ast.AST]
) -> ast.FunctionDef | ast.AsyncFunctionDef | None:
    cur: ast.AST | None = node
    while cur is not None:
        if isinstance(cur, (ast.FunctionDef, ast.AsyncFunctionDef)):
            return cur
        cur = parents.get(cur)
    return None


def _type_ignore_lines(text: str) -> set[int]:
    """Return 1-based line numbers that carry a ``type: ignore`` comment."""
    lines: set[int] = set()
    try:
        tokens = tokenize.tokenize(BytesIO(text.encode("utf-8")).readline)
    except tokenize.TokenError:
        return lines
    for tok in tokens:
        if tok.type != tokenize.COMMENT:
            continue
        comment = tok.string.lstrip("#").strip().lower()
        if comment.startswith("type: ignore"):
            lines.add(tok.start[0])
    return lines


def scan_source(
    *, rel_path: str, text: str
) -> tuple[list[GenericPatchHit], GenericPatchResidual | None]:
    try:
        tree = ast.parse(text, filename=rel_path)
    except SyntaxError as exc:
        return [], GenericPatchResidual(
            kind="parse_failure", path=rel_path, detail=str(exc)
        )

    parents = _build_parents(tree)
    ignore_lines = _type_ignore_lines(text)
    hits: list[GenericPatchHit] = []

    for node in ast.walk(tree):
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            class_node = _ancestor_class(node, parents)
            class_name = class_node.name if class_node is not None else None
            if node.name == "with_fields" and _has_variadic_kwonly(node):
                hits.append(
                    GenericPatchHit(
                        path=rel_path,
                        line=node.lineno,
                        kind="with_fields_variadic_def",
                        class_name=class_name,
                        method_name=node.name,
                        label=f"{class_name or '<module>'}.with_fields(**)",
                    )
                )
            elif node.name == "with_status" and _has_variadic_kwonly(node):
                hits.append(
                    GenericPatchHit(
                        path=rel_path,
                        line=node.lineno,
                        kind="with_status_variadic_def",
                        class_name=class_name,
                        method_name=node.name,
                        label=f"{class_name or '<module>'}.with_status(**)",
                    )
                )
            elif node.name in _GENERIC_PATCH_METHOD_NAMES and _has_variadic_kwonly(node):
                hits.append(
                    GenericPatchHit(
                        path=rel_path,
                        line=node.lineno,
                        kind="copy_with_evolve_patch_variadic_def",
                        class_name=class_name,
                        method_name=node.name,
                        label=f"{class_name or '<module>'}.{node.name}(**)",
                    )
                )

        if isinstance(node, ast.Call) and _is_replace_call(node) and _call_uses_starstar(
            node
        ):
            class_node = _ancestor_class(node, parents)
            func = _ancestor_function(node, parents)
            class_name = class_node.name if class_node is not None else None
            method_name = func.name if func is not None else None
            hits.append(
                GenericPatchHit(
                    path=rel_path,
                    line=node.lineno,
                    kind="replace_starstar_call",
                    class_name=class_name,
                    method_name=method_name,
                    label=(
                        f"{class_name or '<module>'}."
                        f"{method_name or '<expr>'}:replace(**)"
                    ),
                )
            )
            if node.lineno in ignore_lines:
                hits.append(
                    GenericPatchHit(
                        path=rel_path,
                        line=node.lineno,
                        kind="type_ignore_on_replace",
                        class_name=class_name,
                        method_name=method_name,
                        label=(
                            f"{class_name or '<module>'}."
                            f"{method_name or '<expr>'}:replace(**)#type:ignore"
                        ),
                    )
                )

    return hits, None


def _scan_file(
    path: Path, repo_root: Path
) -> tuple[list[GenericPatchHit], GenericPatchResidual | None]:
    rel = path.relative_to(repo_root).as_posix()
    try:
        text = path.read_text(encoding="utf-8")
    except OSError as exc:
        return [], GenericPatchResidual(kind="parse_failure", path=rel, detail=str(exc))
    return scan_source(rel_path=rel, text=text)


def scan_tree(
    roots: tuple[Path, ...] = _DEFAULT_ROOTS,
    *,
    repo_root: Path = _REPO_ROOT,
) -> tuple[list[GenericPatchHit], list[GenericPatchResidual]]:
    hits: list[GenericPatchHit] = []
    residuals: list[GenericPatchResidual] = []
    for root in roots:
        if not root.exists():
            continue
        for path in sorted(root.rglob("*.py")):
            file_hits, residual = _scan_file(path, repo_root)
            hits.extend(file_hits)
            if residual is not None:
                residuals.append(residual)
    return hits, residuals


def bankable_site_keys(hits: Sequence[GenericPatchHit]) -> list[str]:
    return sorted({h.site_key for h in hits if h.kind in KINDS})


def with_fields_site_keys(hits: Sequence[GenericPatchHit]) -> list[str]:
    return sorted(
        {h.site_key for h in hits if h.kind == "with_fields_variadic_def"}
    )


def hard_zero_residuals(
    residuals: Sequence[GenericPatchResidual],
) -> list[GenericPatchResidual]:
    return [r for r in residuals if r.kind == "parse_failure"]


def load_baseline(path: Path) -> dict[str, object]:
    payload = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(payload, dict):
        raise TypeError(f"baseline must be an object: {path}")
    return payload


def baseline_payload(
    hits: Sequence[GenericPatchHit],
    *,
    site_notes: dict[str, str] | None = None,
) -> dict[str, object]:
    banked = bankable_site_keys(hits)
    notes = site_notes or {}
    return {
        "_doc": (
            "Shrink-only / no-growth bank for generic same-type semantic field "
            "patching capability (Pro §6.2). New with_fields(**) defs fail. "
            "Other kinds (with_status(**), copy_with/evolve/patch(**), "
            "replace(**dynamic), type:ignore on replace) are also no-growth. "
            "Does not mass-delete existing with_fields (SUCCESSOR-1..3). "
            "Not a complete type-resolved call-site gate (§6.3 residual). "
            "Regenerate: uv run python scripts/inventory_generic_semantic_patch.py "
            "--update-baseline"
        ),
        "schema_id": BASELINE_SCHEMA_ID,
        "schema_version": SCHEMA_VERSION,
        "scan_roots": ["src/lawvm/core", "src/lawvm/substrate"],
        "banked_sites": banked,
        "with_fields_def_count": len(with_fields_site_keys(hits)),
        "site_notes": {k: notes[k] for k in banked if k in notes},
        "kind_counts": dict(sorted(Counter(h.kind for h in hits).items())),
    }


def evaluate_against_baseline(
    hits: Sequence[GenericPatchHit],
    residuals: Sequence[GenericPatchResidual],
    baseline: dict[str, object],
) -> None:
    hard_res = hard_zero_residuals(residuals)
    if hard_res:
        detail = "; ".join(f"{r.kind} {r.path}: {r.detail}" for r in hard_res)
        raise GenericSemanticPatchCurtainError(f"Hard-zero residuals: {detail}")

    banked_raw = baseline.get("banked_sites", [])
    if not isinstance(banked_raw, list):
        raise GenericSemanticPatchCurtainError("baseline banked_sites must be a list")
    banked = {str(item) for item in banked_raw}
    current = set(bankable_site_keys(hits))
    new_sites = sorted(current - banked)
    if new_sites:
        # Primary tooth: any new capability site, especially with_fields defs.
        with_fields_new = [
            s for s in new_sites if ":with_fields_variadic_def:" in s
        ]
        header = (
            "New unbanked with_fields(**) definitions (hard-zero growth):\n  "
            if with_fields_new and set(with_fields_new) == set(new_sites)
            else "New unbanked generic semantic-patch capability sites "
            "(shrink-only / no-growth):\n  "
        )
        raise GenericSemanticPatchCurtainError(header + "\n  ".join(new_sites))


def build_inventory_payload(
    hits: Sequence[GenericPatchHit],
    residuals: Sequence[GenericPatchResidual],
) -> dict[str, object]:
    return {
        "schema_id": SCHEMA_ID,
        "schema_version": SCHEMA_VERSION,
        "_doc": (
            "Capability inventory for generic same-type semantic field patching. "
            "Definition-focused; not a complete §6.3 type-resolved call-site gate."
        ),
        "site_count": len(hits),
        "with_fields_def_count": len(with_fields_site_keys(hits)),
        "kind_counts": dict(sorted(Counter(h.kind for h in hits).items())),
        "residual_counts": dict(sorted(Counter(r.kind for r in residuals).items())),
        "sites": [asdict(h) for h in hits],
        "residuals": [asdict(r) for r in residuals],
        "nonclaims": [
            "Not a type-resolved production call-site permission check.",
            "Does not authorize deletion or retention of banked with_fields.",
            "Explicit-keyword dataclasses.replace is out of scope here.",
        ],
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--json", action="store_true")
    parser.add_argument("--check", action="store_true")
    parser.add_argument("--update-baseline", action="store_true")
    parser.add_argument("--baseline", type=Path, default=None)
    args = parser.parse_args(argv)

    hits, residuals = scan_tree(repo_root=_REPO_ROOT)
    baseline_path = (
        args.baseline
        if args.baseline is not None
        else _REPO_ROOT / BASELINE_PATH
    )

    if args.update_baseline:
        payload = baseline_payload(hits)
        baseline_path.parent.mkdir(parents=True, exist_ok=True)
        baseline_path.write_text(
            json.dumps(payload, indent=2, sort_keys=True) + "\n", encoding="utf-8"
        )
        banked_raw = payload["banked_sites"]
        assert isinstance(banked_raw, list)
        with_fields_count = payload["with_fields_def_count"]
        assert isinstance(with_fields_count, int)
        print(
            f"Wrote {len(banked_raw)} banked sites "
            f"({with_fields_count} with_fields defs) to {baseline_path}"
        )
        return 0

    if args.check:
        if not baseline_path.exists():
            print(f"Missing baseline: {baseline_path}", file=sys.stderr)
            return 1
        baseline = load_baseline(baseline_path)
        try:
            evaluate_against_baseline(hits, residuals, baseline)
        except GenericSemanticPatchCurtainError as exc:
            print(str(exc), file=sys.stderr)
            return 1
        current = set(bankable_site_keys(hits))
        banked_raw = baseline.get("banked_sites", [])
        if not isinstance(banked_raw, list):
            print("baseline banked_sites must be a list", file=sys.stderr)
            return 1
        banked = {str(x) for x in banked_raw}
        stale = sorted(banked - current)
        if stale:
            print(
                "Baseline lists paid-down sites — shrink it:\n  "
                + "\n  ".join(stale),
                file=sys.stderr,
            )
            return 1
        print(
            f"OK: {len(current)} banked capability sites "
            f"({len(with_fields_site_keys(hits))} with_fields defs); no growth"
        )
        return 0

    payload = build_inventory_payload(hits, residuals)
    if args.json:
        print(json.dumps(payload, indent=2, sort_keys=True))
        return 0

    print(f"sites={payload['site_count']}")
    print(f"with_fields_defs={payload['with_fields_def_count']}")
    kind_counts_raw = payload["kind_counts"]
    assert isinstance(kind_counts_raw, dict)
    ranked: list[tuple[str, int]] = []
    for key, value in kind_counts_raw.items():
        assert isinstance(value, int)
        ranked.append((str(key), value))
    for kind, count in sorted(ranked, key=lambda item: (-item[1], item[0])):
        print(f"  {kind}: {count}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
