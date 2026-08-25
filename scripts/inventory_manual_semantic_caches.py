#!/usr/bin/env python3
"""Manual semantic-profile cache census (PY-320).

Scans ``src/lawvm/core`` and ``src/lawvm/substrate`` for manual (non-decorator)
caches: module-global ``*_cache`` / ``_CACHE`` dicts, instance ``*_cache`` fields,
function-local ``*_cache`` dicts, and known service types (``StateHeadCache``).

Shrink-only bank: **module globals** are always bankable (must stay registered).
Lifecycle-owned instance/local/known_type hits may be **elevated** into the same
``banked_sites`` list with ``site_notes`` (named invalidation / owner). Locals
without an explicit ``.clear``/``.pop`` default to ``call_scope_drop``. Request/
bundle bags expose ``clear_*`` seams. Observation residual target is **0**.
Evidence only — does not authorize replay or claim every hit is a defect. Does
not replace the decorator curtain (``inventory_semantic_decorator_caches.py``).
"""

import argparse
import ast
import hashlib
import json
import re
import sys
from collections import Counter
from dataclasses import asdict, dataclass
from pathlib import Path

_REPO_ROOT = Path(__file__).resolve().parents[1]

SCHEMA_ID = "lawvm.manual_semantic_caches"
# Version 2 removes source line numbers from cache identities.  Lines remain
# attached to hits as diagnostic evidence only.
# Version 3 records multiplicity for each banked structural identity.  A
# duplicate declaration must remain visible even when its line-free site key
# is the same as another declaration's key.
SCHEMA_VERSION = 3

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
    # Dotted lexical owner (for example ``Outer.Inner.method``).  A module
    # declaration uses ``<module>``; the path already supplies module identity.
    owner: str = "<module>"
    # Stable AST-shape evidence is part of every semantic identity. Exact
    # duplicates share this key and are accounted for by multiplicity.
    structural_fingerprint: str = ""
    occurrence_fingerprint: str = ""

    @property
    def site_key(self) -> str:
        # ``line`` is diagnostic evidence, never identity.  ``kind`` is part
        # of the key so a symbol changing cache representation cannot silently
        # collide with its former declaration.
        base = f"{self.path}:{self.owner}:{self.scope}:{self.symbol}:{self.kind}"
        fingerprint = self.structural_fingerprint or self.occurrence_fingerprint
        return f"{base}:ast={fingerprint}"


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
        if isinstance(node, ast.ClassDef) and node.name in KNOWN_SERVICE_TYPE_NAMES:
            for item in node.body:
                if isinstance(item, ast.FunctionDef) and (
                    item.name == "clear" or _INVALIDATION_NAME_RE.search(item.name)
                ):
                    hints.setdefault(node.name, f"{node.name}.{item.name}")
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


def _lexical_owner(stack: list[ast.AST], *, current: ast.AST | None = None) -> str:
    """Return a source-structural dotted lexical owner.

    AST declaration names, unlike source line numbers or visitor ordinals, do
    not change when blank lines/comments are inserted.  The current declaration
    is included for service-class hits, whose visitor emits before descending.
    """

    parts: list[str] = []
    for node in stack:
        if isinstance(node, (ast.ClassDef, ast.FunctionDef, ast.AsyncFunctionDef)):
            parts.append(node.name)
    if isinstance(current, (ast.ClassDef, ast.FunctionDef, ast.AsyncFunctionDef)):
        parts.append(current.name)
    return ".".join(parts) if parts else "<module>"


def _stable_ast_fingerprint(node: ast.AST) -> str:
    """Hash syntax shape without source locations or traversal ordinals."""

    shape = ast.dump(node, annotate_fields=True, include_attributes=False)
    return hashlib.sha256(shape.encode("utf-8")).hexdigest()[:16]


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
    def _emit(
        *,
        name: str,
        line: int,
        scope: str,
        kind: str,
        ann: ast.AST | None,
        value: ast.AST | None,
        snippet: str,
        owner: str,
        structure: ast.AST,
    ) -> None:
        hint = invalidation.get(name, "")
        if not hint and isinstance(value, ast.Call):
            # Local/instance construction of a known service inherits its clear.
            func = value.func
            if isinstance(func, ast.Name) and func.id in KNOWN_SERVICE_TYPE_NAMES:
                hint = invalidation.get(func.id, f"{func.id}.clear")
        if not hint and scope == "local":
            # Function-local memo: lifetime ends with the frame (honest owner).
            hint = "call_scope_drop"
        hits.append(
            ManualCacheHit(
                path=rel_path,
                module=module,
                line=line,
                symbol=name,
                scope=scope,
                kind=kind,
                key_type_hint=_key_type_hint(ann, value),
                invalidation_hint=hint,
                snippet=snippet[:200],
                owner=owner,
                structural_fingerprint=_stable_ast_fingerprint(structure),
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
                    owner=_lexical_owner(stack, current=node),
                    structure=node,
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
                            owner=_lexical_owner(stack),
                            structure=node,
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
                        owner=_lexical_owner(stack),
                        structure=node,
                    )
            self.generic_visit(node)

    Visitor().visit(tree)

    # Exact duplicates share the structural identity and are accounted for by
    # ``site_multiplicities``; distinct declarations already differ by their
    # always-present structural fingerprint.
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
    """Module globals that must appear in the shrink-only bank."""
    return sorted(h.site_key for h in module_global_hits(hits))


def all_site_keys(hits: list[ManualCacheHit]) -> set[str]:
    return {h.site_key for h in hits}


def site_multiplicities(hits: list[ManualCacheHit]) -> dict[str, int]:
    """Count every hit by its stable identity without laundering duplicates.

    ``site_key`` deliberately has no source-line or traversal-ordinal component.
    Exact duplicate declarations therefore share an identity, and their count
    is the required accounting for distinguishing one declaration from two.
    """

    return dict(sorted(Counter(hit.site_key for hit in hits).items()))


_LEGACY_SITE_KEY_RE = re.compile(
    r"^(?P<path>.+):(?P<line>[0-9]+):(?P<scope>module|instance|local|known_type):"
    r"(?P<symbol>[^:]+)$"
)
_PRE_FINGERPRINT_SITE_KEY_RE = re.compile(
    r"^(?P<path>.+):(?P<owner>[^:]+):(?P<scope>module|instance|local|known_type):"
    r"(?P<symbol>[^:]+):(?P<kind>[^:]+)$"
)


def migrate_site_keys(
    keys: list[str], hits: list[ManualCacheHit]
) -> list[str]:
    """Map v1 line-based keys to v2 structural keys during one baseline update.

    The source line is consulted only as migration evidence when an old key is
    ambiguous (for example, repeated symbols in one file).  Returned keys are
    always the v2 path/owner/scope/symbol/kind identities; unresolved old sites
    are treated as paid-down and omitted by the shrink-only updater.
    """

    by_current = {hit.site_key: hit for hit in hits}
    migrated: list[str] = []
    for raw in keys:
        if raw in by_current:
            migrated.append(raw)
            continue
        match = _LEGACY_SITE_KEY_RE.fullmatch(raw)
        if match is None:
            old = _PRE_FINGERPRINT_SITE_KEY_RE.fullmatch(raw)
            if old is None:
                continue
            candidates = [
                hit
                for hit in hits
                if hit.path == old.group("path")
                and hit.owner == old.group("owner")
                and hit.scope == old.group("scope")
                and hit.symbol == old.group("symbol")
                and hit.kind == old.group("kind")
            ]
            if len(candidates) == 1:
                migrated.append(candidates[0].site_key)
                continue
            if len(candidates) > 1:
                raise ManualCacheCurtainError(
                    "Cannot migrate ambiguous pre-fingerprint cache key; "
                    f"provide an explicit owner/fingerprint mapping: {raw}"
                )
            continue
        path = match.group("path")
        scope = match.group("scope")
        symbol = match.group("symbol")
        candidates = [
            hit
            for hit in hits
            if hit.path == path and hit.scope == scope and hit.symbol == symbol
        ]
        if len(candidates) == 1:
            migrated.append(candidates[0].site_key)
            continue
        if len(candidates) > 1:
            line = int(match.group("line"))
            exact = [candidate for candidate in candidates if candidate.line == line]
            if len(exact) == 1:
                migrated.append(exact[0].site_key)
                continue
            raise ManualCacheCurtainError(
                "Cannot migrate ambiguous legacy cache key; provide an explicit "
                f"owner mapping (path={path}, line={line}, scope={scope}, "
                f"symbol={symbol})"
            )
    return sorted(set(migrated))


def default_site_note(hit: ManualCacheHit) -> str:
    return (
        f"owner={hit.module}; scope={hit.scope}; kind={hit.kind}; "
        f"key={hit.key_type_hint or '?'}; "
        f"invalidation={hit.invalidation_hint or 'none-detected'}"
    )


def baseline_payload(
    hits: list[ManualCacheHit],
    *,
    site_notes: dict[str, str] | None = None,
    elevated_sites: list[str] | None = None,
) -> dict[str, object]:
    module_hits = module_global_hits(hits)
    module_keys = bankable_site_keys(hits)
    elevated = sorted(elevated_sites or [])
    banked = sorted(set(module_keys) | set(elevated))
    current_multiplicities = site_multiplicities(hits)
    hit_by_key = {h.site_key: h for h in hits}
    notes = dict(site_notes or {})
    for key in banked:
        if key not in notes:
            hit = hit_by_key.get(key)
            notes[key] = default_site_note(hit) if hit is not None else "missing-hit"
    return {
        "_doc": (
            "Shrink-only banked manual caches in semantic-profile core+substrate "
            "(PY-320). Identity is path + qualified lexical owner + scope + "
            "symbol + cache kind; hit line numbers are diagnostic evidence only. "
            "Module-global *_cache / _CACHE dicts must stay banked. "
            "Lifecycle-owned instance/local/known_type sites are elevated into "
            "banked_sites with site_notes (named invalidation/owner). Locals "
            "without an explicit clear/pop use call_scope_drop; request/bundle "
            "bags expose clear_* seams. Observation residual target is 0. New "
            "unbanked module globals fail; removed banked sites must shrink the "
            "baseline. Regenerate with `uv run python "
            "scripts/inventory_manual_semantic_caches.py --update-baseline` "
            "after paydown or conscious elevation. Does not authorize replay or "
            "prove full cache-key lifecycle completeness."
        ),
        "schema_id": SCHEMA_ID,
        "schema_version": SCHEMA_VERSION,
        "banked_sites": banked,
        "banked_site_multiplicities": {
            key: current_multiplicities.get(key, 0) for key in banked
        },
        "elevated_sites": elevated,
        "scope_counts": dict(sorted(Counter(h.scope for h in hits).items())),
        "module_global_count": len(module_hits),
        "site_notes": {k: notes[k] for k in sorted(notes)},
    }


def load_baseline(path: Path) -> dict[str, object]:
    payload = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(payload, dict):
        raise ManualCacheCurtainError("baseline must be a JSON object")
    if payload.get("schema_id") != SCHEMA_ID:
        raise ManualCacheCurtainError(
            f"baseline schema_id must be exactly {SCHEMA_ID!r}"
        )
    if payload.get("schema_version") != SCHEMA_VERSION:
        raise ManualCacheCurtainError(
            f"baseline schema_version must be exactly {SCHEMA_VERSION}"
        )
    return payload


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
    banked_items = [str(item) for item in banked_raw]
    if len(set(banked_items)) != len(banked_items):
        raise ManualCacheCurtainError(
            "baseline banked_sites contains duplicate identities; use "
            "banked_site_multiplicities for explicit occurrence accounting"
        )
    banked = set(banked_items)
    current_module = set(bankable_site_keys(hits))
    current_all = all_site_keys(hits)
    new_module = sorted(current_module - banked)
    if new_module:
        raise ManualCacheCurtainError(
            "New unbanked manual module-global caches "
            "(route to session/service or bank with a named lifecycle owner):\n  "
            + "\n  ".join(new_module)
        )
    expected_raw = baseline.get("banked_site_multiplicities")
    if expected_raw is None:
        # v2 baselines had one list entry per identity.  Treat each old entry
        # as one occurrence, but still reject a newly discovered duplicate.
        expected = {key: 1 for key in banked}
    elif not isinstance(expected_raw, dict):
        raise ManualCacheCurtainError(
            "baseline banked_site_multiplicities must be a dict"
        )
    else:
        expected = {}
        for raw_key, raw_count in expected_raw.items():
            key = str(raw_key)
            if isinstance(raw_count, bool) or not isinstance(raw_count, int):
                raise ManualCacheCurtainError(
                    "baseline banked_site_multiplicities values must be "
                    f"positive integers: {key}"
                )
            if raw_count <= 0:
                raise ManualCacheCurtainError(
                    "baseline banked_site_multiplicities values must be "
                    f"positive integers: {key}"
                )
            expected[key] = raw_count
        if set(expected) != banked:
            missing = sorted(banked - set(expected))
            extra = sorted(set(expected) - banked)
            raise ManualCacheCurtainError(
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
        raise ManualCacheCurtainError(
            "Banked manual-cache identity multiplicity mismatch:\n" + detail
        )
    stale = sorted(banked - current_all)
    if stale:
        raise ManualCacheCurtainError(
            "Baseline lists paid-down banked caches — shrink the baseline:\n  "
            + "\n  ".join(stale)
        )
    notes_raw = baseline.get("site_notes", {})
    if not isinstance(notes_raw, dict):
        raise ManualCacheCurtainError("baseline site_notes must be a dict")
    notes: dict[str, str] = {
        str(key): str(value) for key, value in notes_raw.items()
    }
    missing_notes = sorted(
        key for key in banked if key not in notes or not notes[key].strip()
    )
    if missing_notes:
        raise ManualCacheCurtainError(
            "Banked sites missing site_notes (owner/invalidation):\n  "
            + "\n  ".join(missing_notes)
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
    existing_elevated: list[str] = []
    existing_notes: dict[str, str] = {}
    if args.baseline.exists():
        existing = load_baseline(args.baseline)
        elev_raw = existing.get("elevated_sites", [])
        if isinstance(elev_raw, list):
            existing_elevated = migrate_site_keys(
                [str(item) for item in elev_raw], hits
            )
        notes_raw = existing.get("site_notes", {})
        if isinstance(notes_raw, dict):
            for raw_key, raw_value in notes_raw.items():
                migrated = migrate_site_keys([str(raw_key)], hits)
                if migrated:
                    existing_notes[migrated[0]] = str(raw_value)
    notes = dict(existing_notes)
    for h in hits:
        if h.scope == "module" or h.site_key in existing_elevated:
            notes.setdefault(h.site_key, default_site_note(h))
    if args.update_baseline:
        payload = baseline_payload(
            hits,
            site_notes=notes,
            elevated_sites=existing_elevated,
        )
        args.baseline.write_text(
            json.dumps(payload, indent=2, sort_keys=True) + "\n",
            encoding="utf-8",
        )
        banked = payload["banked_sites"]
        assert isinstance(banked, list)
        print(
            f"Wrote {len(banked)} banked sites "
            f"({len(module_hits)} module globals, "
            f"{len(existing_elevated)} elevated; {len(hits)} total hits) "
            f"to {args.baseline}"
        )
        return 0
    payload = {
        "schema_id": SCHEMA_ID,
        "schema_version": SCHEMA_VERSION,
        "hit_count": len(hits),
        "module_global_count": len(module_hits),
        "scope_counts": dict(sorted(Counter(h.scope for h in hits).items())),
        "hits": [asdict(h) for h in hits],
        "site_multiplicities": site_multiplicities(hits),
        "residuals": [asdict(r) for r in residuals],
        "bankable_sites": bankable_site_keys(hits),
        "elevated_sites": existing_elevated,
    }
    if args.json:
        json.dump(payload, sys.stdout, indent=2, sort_keys=True)
        sys.stdout.write("\n")
        return 0
    print(
        f"hits={len(hits)} module_globals={len(module_hits)} "
        f"elevated={len(existing_elevated)} residuals={len(residuals)}"
    )
    for scope, n in Counter(h.scope for h in hits).most_common():
        print(f"  {n:5d}  {scope}")
    print("module globals:")
    for h in module_hits:
        inv = h.invalidation_hint or "none-detected"
        print(f"  {h.site_key}  inv={inv}")
    if existing_elevated:
        print("elevated:")
        for key in existing_elevated:
            print(f"  {key}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
