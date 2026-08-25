#!/usr/bin/env python3
"""Semantic-profile decorator-cache inventory (PY-320).

Scans ``src/lawvm/core`` and ``src/lawvm/substrate`` for ``@lru_cache``,
``@cache``, and ``@cached_property``. Decorator caches are forbidden in the
semantic profile unless banked as pure finite-domain operational exceptions
(PY-320). Evidence only — does not authorize replay.
"""

import argparse
import ast
import hashlib
import json
import sys
from collections import Counter
from dataclasses import asdict, dataclass
from pathlib import Path

_REPO_ROOT = Path(__file__).resolve().parents[1]

SCHEMA_ID = "lawvm.semantic_decorator_caches"
# Version 3 makes the stable structural fingerprint part of every identity and
# records exact-duplicate multiplicity in the baseline.
SCHEMA_VERSION = 3

BASELINE_PATH = Path("tests/data/semantic_decorator_caches_baseline.json")

SCAN_ROOTS = (
    Path("src/lawvm/core"),
    Path("src/lawvm/substrate"),
)

CACHE_DECORATOR_NAMES = frozenset({"lru_cache", "cache", "cached_property"})
KNOWN_KINDS = frozenset({"lru_cache", "cache", "cached_property"})
_HARD_ZERO_RESIDUAL_KINDS = frozenset({"parse_failure", "unknown_kind"})


@dataclass(frozen=True, slots=True)
class DecoratorCacheHit:
    path: str
    module: str
    line: int
    kind: str
    label: str
    maxsize: int | None
    typed: bool | None
    params: tuple[str, ...]
    intish_params: tuple[str, ...]
    snippet: str = ""
    # Qualified lexical owner of the decorated declaration.  ``<module>`` is
    # the explicit owner for a module-level function; line numbers remain
    # diagnostic evidence only.
    owner: str = "<module>"
    # AST shape is part of every semantic identity; exact duplicate
    # declarations share the key and are counted by the multiplicity ledger.
    structural_fingerprint: str = ""
    identity_fingerprint: str = ""

    @property
    def site_key(self) -> str:
        key = (
            f"{self.path}:{self.owner}:{self.kind}:{self.label}"
        )
        fingerprint = self.structural_fingerprint or self.identity_fingerprint
        return f"{key}:ast={fingerprint}"


@dataclass(frozen=True, slots=True)
class DecoratorCacheResidual:
    kind: str
    module: str
    detail: str
    path: str = ""


class DecoratorCacheCurtainError(RuntimeError):
    """Raised when the decorator-cache curtain gate fails."""


def _path_to_module(path: Path, src_root: Path) -> str:
    rel = path.relative_to(src_root).with_suffix("")
    parts = list(rel.parts)
    if parts and parts[-1] == "__init__":
        parts = parts[:-1]
    return ".".join(parts)


def _decorator_name(node: ast.AST) -> tuple[str | None, ast.Call | None]:
    if isinstance(node, ast.Name):
        return node.id, None
    if isinstance(node, ast.Attribute):
        return node.attr, None
    if isinstance(node, ast.Call):
        name, _ = _decorator_name(node.func)
        return name, node
    return None, None


def _annotation_is_intish(ann: ast.AST | None) -> bool:
    if ann is None:
        return False
    if isinstance(ann, ast.Name) and ann.id in {"int", "float", "bool"}:
        return True
    if isinstance(ann, ast.Attribute) and ann.attr in {"int", "float", "bool"}:
        return True
    return False


def _call_kw_constant(call: ast.Call, name: str) -> object | None:
    for kw in call.keywords:
        if kw.arg == name and isinstance(kw.value, ast.Constant):
            return kw.value.value
    return None


def _stable_ast_fingerprint(node: ast.AST) -> str:
    """Hash syntax shape without source locations or traversal order."""

    shape = ast.dump(node, annotate_fields=True, include_attributes=False)
    return hashlib.sha256(shape.encode("utf-8")).hexdigest()[:16]


def _stable_cache_fingerprint(
    node: ast.FunctionDef | ast.AsyncFunctionDef, decorator: ast.AST
) -> str:
    """Hash declaration semantics plus this cache's config, not decorator order."""

    def dump_nodes(nodes: object) -> str:
        if not isinstance(nodes, list):
            return repr(nodes)
        return "[" + ",".join(
            _stable_ast_fingerprint(item) for item in nodes if isinstance(item, ast.AST)
        ) + "]"

    def dump_node(node_value: object) -> str:
        if isinstance(node_value, ast.AST):
            return _stable_ast_fingerprint(node_value)
        return repr(node_value)

    # Exclude ``decorator_list`` so swapping stacked decorators preserves the
    # identity of each cache configuration.  Sort keyword arguments because
    # their order is not part of the cache configuration's meaning.
    decorator_shape = ast.dump(
        decorator, annotate_fields=True, include_attributes=False
    )
    if isinstance(decorator, ast.Call):
        keyword_shape = ",".join(
            f"{kw.arg}={_stable_ast_fingerprint(kw.value)}"
            for kw in sorted(decorator.keywords, key=lambda item: item.arg or "")
        )
        decorator_shape = (
            f"call:{_stable_ast_fingerprint(decorator.func)}:"
            f"args={dump_nodes(decorator.args)}:keywords={keyword_shape}"
        )
    shape = "|".join(
        (
            type(node).__name__,
            node.name,
            _stable_ast_fingerprint(node.args),
            dump_node(node.returns),
            dump_nodes(node.body),
            repr(node.type_comment),
            dump_nodes(getattr(node, "type_params", [])),
            decorator_shape,
        )
    )
    return hashlib.sha256(shape.encode("utf-8")).hexdigest()[:16]


def scan_source(
    *, rel_path: str, module: str, text: str
) -> tuple[list[DecoratorCacheHit], DecoratorCacheResidual | None]:
    hits: list[DecoratorCacheHit] = []
    try:
        tree = ast.parse(text, filename=rel_path)
    except SyntaxError as exc:
        return [], DecoratorCacheResidual(
            kind="parse_failure",
            module=module,
            detail=str(exc),
            path=rel_path,
        )

    class Visitor(ast.NodeVisitor):
        def __init__(self) -> None:
            self.scope: list[str] = []

        def visit_ClassDef(self, node: ast.ClassDef) -> None:
            self.scope.append(node.name)
            self.generic_visit(node)
            self.scope.pop()

        def visit_FunctionDef(self, node: ast.FunctionDef) -> None:
            self._visit_function(node)

        def visit_AsyncFunctionDef(self, node: ast.AsyncFunctionDef) -> None:
            self._visit_function(node)

        def _visit_function(
            self, node: ast.FunctionDef | ast.AsyncFunctionDef
        ) -> None:
            owner = ".".join(self.scope) if self.scope else "<module>"
            for dec in node.decorator_list:
                name, call = _decorator_name(dec)
                if name not in CACHE_DECORATOR_NAMES:
                    continue
                if name not in KNOWN_KINDS:
                    return
                maxsize: int | None = None
                typed: bool | None = None
                if call is not None:
                    raw_max = _call_kw_constant(call, "maxsize")
                    if isinstance(raw_max, int):
                        maxsize = raw_max
                    elif call.args and isinstance(call.args[0], ast.Constant):
                        if isinstance(call.args[0].value, int):
                            maxsize = call.args[0].value
                    raw_typed = _call_kw_constant(call, "typed")
                    if isinstance(raw_typed, bool):
                        typed = raw_typed
                params: list[str] = []
                intish: list[str] = []
                for arg in node.args.args:
                    if arg.arg == "self":
                        continue
                    params.append(arg.arg)
                    if _annotation_is_intish(arg.annotation):
                        intish.append(arg.arg)
                for arg in node.args.kwonlyargs:
                    params.append(arg.arg)
                    if _annotation_is_intish(arg.annotation):
                        intish.append(arg.arg)
                snippet = ast.get_source_segment(text, dec) or name
                hits.append(
                    DecoratorCacheHit(
                        path=rel_path,
                        module=module,
                        line=node.lineno,
                        kind=name,
                        label=node.name,
                        maxsize=maxsize,
                        typed=typed,
                        params=tuple(params),
                        intish_params=tuple(intish),
                        snippet=snippet[:200],
                        owner=owner,
                        structural_fingerprint=_stable_cache_fingerprint(node, dec),
                    )
                )
            self.scope.append(node.name)
            self.generic_visit(node)
            self.scope.pop()

    Visitor().visit(tree)

    # Exact duplicates share the structural identity and are accounted for by
    # ``site_multiplicities``; every declaration already carries its structural
    # fingerprint.
    return hits, None


def scan_tree(repo_root: Path) -> tuple[list[DecoratorCacheHit], list[DecoratorCacheResidual]]:
    hits: list[DecoratorCacheHit] = []
    residuals: list[DecoratorCacheResidual] = []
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


def bankable_site_keys(hits: list[DecoratorCacheHit]) -> list[str]:
    return sorted(h.site_key for h in hits)


def site_multiplicities(hits: list[DecoratorCacheHit]) -> dict[str, int]:
    """Count exact duplicate declarations under their stable site identity."""

    return dict(sorted(Counter(hit.site_key for hit in hits).items()))


def baseline_payload(
    hits: list[DecoratorCacheHit],
    *,
    site_notes: dict[str, str] | None = None,
) -> dict[str, object]:
    return {
        "_doc": (
            "Shrink-only banked decorator-cache sites in semantic-profile core+substrate "
            "(PY-320 / decorator-cache curtain). Identity is relative path + "
            "qualified lexical owner + cache kind + declaration label + cache "
            "configuration/declaration fingerprint for every declaration; exact "
            "duplicate declarations are accounted for by multiplicity; source line "
            "is diagnostic-only. Hard-zero kinds (parse_failure, unknown_kind) and "
            "cached_property on carriers are never banked. New unbanked @lru_cache/@cache "
            "sites fail. Regenerate with "
            "`uv run python scripts/inventory_semantic_decorator_caches.py --update-baseline` "
            "after paying down sites. Does not authorize replay or prove full cache-key "
            "lifecycle completeness for manual dict caches."
        ),
        "schema_id": SCHEMA_ID,
        "schema_version": SCHEMA_VERSION,
        "banked_sites": sorted(set(bankable_site_keys(hits))),
        "banked_site_multiplicities": {
            key: site_multiplicities(hits).get(key, 0)
            for key in sorted(set(bankable_site_keys(hits)))
        },
        "kind_counts": dict(sorted(Counter(h.kind for h in hits).items())),
        "site_notes": site_notes or {},
    }


def load_baseline(path: Path) -> dict[str, object]:
    payload = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(payload, dict):
        raise DecoratorCacheCurtainError("baseline must be a JSON object")
    if payload.get("schema_id") != SCHEMA_ID:
        raise DecoratorCacheCurtainError(
            f"baseline schema_id must be exactly {SCHEMA_ID!r}"
        )
    if payload.get("schema_version") != SCHEMA_VERSION:
        raise DecoratorCacheCurtainError(
            f"baseline schema_version must be exactly {SCHEMA_VERSION}"
        )
    return payload


def hard_zero_residuals(residuals: list[DecoratorCacheResidual]) -> list[DecoratorCacheResidual]:
    return [r for r in residuals if r.kind in _HARD_ZERO_RESIDUAL_KINDS]


def hard_zero_hits(hits: list[DecoratorCacheHit]) -> list[DecoratorCacheHit]:
    # cached_property on semantic carriers is hard-zero (PY-320 / §4.2).
    return [h for h in hits if h.kind == "cached_property"]


def untyped_intish_hits(hits: list[DecoratorCacheHit]) -> list[DecoratorCacheHit]:
    """Sites whose key domain includes int/float/bool without typed=True."""
    return [
        h
        for h in hits
        if h.intish_params and h.typed is not True and h.kind in {"lru_cache", "cache"}
    ]


def evaluate_against_baseline(
    hits: list[DecoratorCacheHit],
    residuals: list[DecoratorCacheResidual],
    baseline: dict[str, object],
) -> None:
    hard_r = hard_zero_residuals(residuals)
    if hard_r:
        raise DecoratorCacheCurtainError(
            "Hard-zero residuals:\n"
            + "\n".join(f"  {r.kind} {r.path} {r.detail}" for r in hard_r)
        )
    hard_h = hard_zero_hits(hits)
    if hard_h:
        raise DecoratorCacheCurtainError(
            "cached_property is hard-zero in semantic profile:\n"
            + "\n".join(f"  {h.site_key}" for h in hard_h)
        )
    untyped = untyped_intish_hits(hits)
    if untyped:
        raise DecoratorCacheCurtainError(
            "Decorator caches with int/float/bool params require typed=True "
            "(typed-key contract / PY-320):\n"
            + "\n".join(
                f"  {h.site_key} params={list(h.intish_params)}" for h in untyped
            )
        )
    banked_raw = baseline.get("banked_sites", [])
    if not isinstance(banked_raw, list):
        raise DecoratorCacheCurtainError("baseline banked_sites must be a list")
    banked_items = [str(item) for item in banked_raw]
    if len(set(banked_items)) != len(banked_items):
        raise DecoratorCacheCurtainError(
            "baseline banked_sites contains duplicate identities; use "
            "banked_site_multiplicities for explicit occurrence accounting"
        )
    banked = set(banked_items)
    current = set(bankable_site_keys(hits))
    new = sorted(current - banked)
    if new:
        raise DecoratorCacheCurtainError(
            "New unbanked decorator-cache sites:\n  " + "\n  ".join(new)
        )
    expected_raw = baseline.get("banked_site_multiplicities")
    if expected_raw is None:
        # v2 baselines had one list entry per identity.  Treat each old entry
        # as one occurrence, while still rejecting a newly discovered exact
        # duplicate.
        expected = {key: 1 for key in banked}
    elif not isinstance(expected_raw, dict):
        raise DecoratorCacheCurtainError(
            "baseline banked_site_multiplicities must be a dict"
        )
    else:
        expected = {}
        for raw_key, raw_count in expected_raw.items():
            key = str(raw_key)
            if isinstance(raw_count, bool) or not isinstance(raw_count, int):
                raise DecoratorCacheCurtainError(
                    "baseline banked_site_multiplicities values must be "
                    f"positive integers: {key}"
                )
            if raw_count <= 0:
                raise DecoratorCacheCurtainError(
                    "baseline banked_site_multiplicities values must be "
                    f"positive integers: {key}"
                )
            expected[key] = raw_count
        if set(expected) != banked:
            missing = sorted(banked - set(expected))
            extra = sorted(set(expected) - banked)
            raise DecoratorCacheCurtainError(
                "baseline banked_site_multiplicities must exactly cover "
                f"banked_sites (missing={missing}, extra={extra})"
            )
    current_multiplicities = site_multiplicities(hits)
    mismatched = [
        (key, expected[key], current_multiplicities.get(key, 0))
        for key in sorted(banked)
        if current_multiplicities.get(key, 0) != expected[key]
    ]
    if mismatched:
        detail = "\n".join(
            f"  {key}: expected {expected_count}, observed {observed_count}"
            for key, expected_count, observed_count in mismatched
        )
        raise DecoratorCacheCurtainError(
            "Banked decorator-cache identity multiplicity mismatch:\n" + detail
        )
    stale = sorted(banked - current)
    if stale:
        raise DecoratorCacheCurtainError(
            "Baseline lists paid-down sites — shrink the baseline:\n  "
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
    notes = {
        h.site_key: (
            f"pure finite-domain {h.kind}; maxsize={h.maxsize}; typed={h.typed}; "
            f"params={list(h.params)}"
        )
        for h in hits
    }
    if args.update_baseline:
        payload = baseline_payload(hits, site_notes=notes)
        args.baseline.write_text(
            json.dumps(payload, indent=2, sort_keys=True) + "\n",
            encoding="utf-8",
        )
        print(f"Wrote {len(hits)} banked sites to {args.baseline}")
        return 0
    payload = {
        "schema_id": SCHEMA_ID,
        "schema_version": SCHEMA_VERSION,
        "hit_count": len(hits),
        "kind_counts": dict(sorted(Counter(h.kind for h in hits).items())),
        "hits": [asdict(h) for h in hits],
        "residuals": [asdict(r) for r in residuals],
        "untyped_intish": [h.site_key for h in untyped_intish_hits(hits)],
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
