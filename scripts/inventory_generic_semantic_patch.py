#!/usr/bin/env python3
"""Hard-zero AST gate for generic same-type semantic field patching (PY-124).

Detects the *capability*, not one token:

  - ``with_fields(**…)`` / ``with_status(**…)`` / ``copy_with`` / ``evolve`` /
    ``patch`` definitions taking ``**kwargs``, and any other ``with_*``
    definition taking ``**kwargs`` — everywhere under ``src/lawvm``;
  - ``dataclasses.replace`` (or alias) called with a ``**`` dynamic field map,
    and ``# type: ignore`` on such a call — under ``src/lawvm/core`` and
    ``src/lawvm/substrate``.

Every kind is hard-zero; there is no bank. Explicit-keyword
``dataclasses.replace(obj, field=…)`` is the call-site curtain's subject
(``inventory_replace_call_sites.py``), not this gate.

Evidence only — does not authorize replay.
"""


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
_SCAN_ROOT = _REPO_ROOT / "src" / "lawvm"
# Dynamic ``replace(**…)`` is gated in the semantic cone only; frontend
# recovery code in other ``src/lawvm`` packages is outside this gate.
_CALL_KIND_PREFIXES = ("src/lawvm/core/", "src/lawvm/substrate/")

SCHEMA_ID = "lawvm.generic_semantic_patch_inventory"
SCHEMA_VERSION = 2

DEF_KINDS = frozenset(
    {
        "with_fields_variadic_def",
        "with_status_variadic_def",
        "copy_with_evolve_patch_variadic_def",
        "with_variadic_def",
    }
)
CALL_KINDS = frozenset({"replace_starstar_call", "type_ignore_on_replace"})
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


def _is_replace_call(node: ast.Call) -> bool:
    func = node.func
    if isinstance(func, ast.Name) and func.id in _REPLACE_CALLEE_NAMES:
        return True
    return isinstance(func, ast.Attribute) and func.attr == "replace"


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


def _def_kind(name: str) -> str | None:
    """Kind of a ``**kwargs`` definition named ``name`` when it is a patch."""
    if name == "with_fields":
        return "with_fields_variadic_def"
    if name == "with_status":
        return "with_status_variadic_def"
    if name in _GENERIC_PATCH_METHOD_NAMES:
        return "copy_with_evolve_patch_variadic_def"
    if name.startswith("with_"):
        return "with_variadic_def"
    return None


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
            kind = _def_kind(node.name) if node.args.kwarg is not None else None
            if kind is not None:
                class_node = _ancestor_class(node, parents)
                class_name = class_node.name if class_node is not None else None
                hits.append(
                    GenericPatchHit(
                        path=rel_path,
                        line=node.lineno,
                        kind=kind,
                        class_name=class_name,
                        method_name=node.name,
                        label=f"{class_name or '<module>'}.{node.name}(**)",
                    )
                )

        if (
            isinstance(node, ast.Call)
            and _is_replace_call(node)
            and any(kw.arg is None for kw in node.keywords)
        ):
            class_node = _ancestor_class(node, parents)
            func = _ancestor_function(node, parents)
            class_name = class_node.name if class_node is not None else None
            method_name = func.name if func is not None else None
            label = f"{class_name or '<module>'}.{method_name or '<expr>'}:replace(**)"
            hits.append(
                GenericPatchHit(
                    path=rel_path,
                    line=node.lineno,
                    kind="replace_starstar_call",
                    class_name=class_name,
                    method_name=method_name,
                    label=label,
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
                        label=f"{label}#type:ignore",
                    )
                )

    return hits, None


def scan_tree(
    root: Path = _SCAN_ROOT,
    *,
    repo_root: Path = _REPO_ROOT,
) -> tuple[list[GenericPatchHit], list[GenericPatchResidual]]:
    hits: list[GenericPatchHit] = []
    residuals: list[GenericPatchResidual] = []
    if not root.exists():
        return hits, residuals
    for path in sorted(root.rglob("*.py")):
        rel = path.relative_to(repo_root).as_posix()
        try:
            text = path.read_text(encoding="utf-8")
        except OSError as exc:
            residuals.append(
                GenericPatchResidual(kind="parse_failure", path=rel, detail=str(exc))
            )
            continue
        file_hits, residual = scan_source(rel_path=rel, text=text)
        hits.extend(file_hits)
        if residual is not None:
            residuals.append(residual)
    return hits, residuals


def gated_hits(hits: Sequence[GenericPatchHit]) -> list[GenericPatchHit]:
    """Hits the hard-zero gate counts: every definition kind, call kinds in-cone."""
    return [
        h
        for h in hits
        if h.kind in DEF_KINDS
        or (h.kind in CALL_KINDS and h.path.startswith(_CALL_KIND_PREFIXES))
    ]


def build_inventory_payload(
    hits: Sequence[GenericPatchHit],
    residuals: Sequence[GenericPatchResidual],
) -> dict[str, object]:
    gated = gated_hits(hits)
    return {
        "schema_id": SCHEMA_ID,
        "schema_version": SCHEMA_VERSION,
        "_doc": (
            "Generic same-type semantic field patching capability (PY-124). "
            "gated_sites must be empty; dynamic replace(**) calls outside "
            "core/substrate are listed in sites but not gated."
        ),
        "site_count": len(hits),
        "gated_site_count": len(gated),
        "kind_counts": dict(sorted(Counter(h.kind for h in hits).items())),
        "residual_counts": dict(sorted(Counter(r.kind for r in residuals).items())),
        "gated_sites": [h.site_key for h in gated],
        "sites": [asdict(h) for h in hits],
        "residuals": [asdict(r) for r in residuals],
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--json", action="store_true")
    parser.add_argument(
        "--check",
        action="store_true",
        help="Exit non-zero on any gated site or parse failure",
    )
    args = parser.parse_args(argv)

    hits, residuals = scan_tree()
    payload = build_inventory_payload(hits, residuals)
    if args.json:
        print(json.dumps(payload, indent=2, sort_keys=True))
    else:
        print(f"sites={payload['site_count']} gated={payload['gated_site_count']}")
    if not args.check:
        return 0
    for residual in residuals:
        print(f"parse_failure {residual.path}: {residual.detail}", file=sys.stderr)
    gated = gated_hits(hits)
    for hit in gated:
        print(f"generic patch site: {hit.site_key}", file=sys.stderr)
    return 1 if gated or residuals else 0


if __name__ == "__main__":
    raise SystemExit(main())
