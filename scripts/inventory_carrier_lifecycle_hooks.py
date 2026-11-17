#!/usr/bin/env python3
"""Carrier pickle/copy lifecycle-hook curtain (carrier-lifecycle hard-zero detector).

Scans ``src/lawvm/core`` + ``src/lawvm/substrate`` for class-body definitions of
``__copy__`` / ``__deepcopy__`` / ``__getstate__`` / ``__setstate__`` /
``__reduce__`` / ``__reduce_ex__`` / ``__getnewargs__`` / ``__getnewargs_ex__``,
plus ``copyreg`` registrations.

Literal TypeError-only copy/reduction refusals are inventoried as denial, not
reconstruction. Their process-bound lifetime remains a review obligation.
Unauthorized reconstructing hooks are hard-zero. Tip allowlist is exactly the FrozenDict /
FrozenList hooks that already exist (shrink-only exact-site bank). Does not
authorize pickle as a LawVM codec or integrity path (PY-002 still owns that).

Evidence only — does not authorize replay. Does not touch FI apply.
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
_DEFAULT_ROOTS = (
    _REPO_ROOT / "src" / "lawvm" / "core",
    _REPO_ROOT / "src" / "lawvm" / "substrate",
)

SCHEMA_ID = "lawvm.carrier_lifecycle_hooks_inventory"
# Version 3 adds an AST structural fingerprint and explicit duplicate
# multiplicity to lifecycle-hook identities.  Lines remain diagnostic only.
SCHEMA_VERSION = 4
BASELINE_SCHEMA_ID = "lawvm.carrier_lifecycle_hooks_baseline"
BASELINE_PATH = Path("tests/data/carrier_lifecycle_hooks_baseline.json")

_HOOK_NAMES = frozenset(
    {
        "__copy__",
        "__deepcopy__",
        "__getstate__",
        "__setstate__",
        "__reduce__",
        "__reduce_ex__",
        "__getnewargs__",
        "__getnewargs_ex__",
    }
)
_HARD_ZERO_RESIDUAL_KINDS = frozenset({"parse_failure"})


@dataclass(frozen=True, slots=True)
class LifecycleHookHit:
    path: str
    line: int
    kind: str
    class_name: str | None
    label: str
    structural_fingerprint: str = ""
    denial_only: bool = False

    @property
    def site_key(self) -> str:
        owner = self.class_name or "<module>"
        # ``line`` is deliberately absent: edits above a hook must not migrate
        # an allowlist entry.  It remains on the carrier for diagnostics.
        return f"{self.path}:{owner}:{self.kind}:ast={self.structural_fingerprint}"


@dataclass(frozen=True, slots=True)
class LifecycleHookResidual:
    kind: str
    path: str
    detail: str


class CarrierLifecycleHookCurtainError(RuntimeError):
    """Raised when the carrier lifecycle-hook curtain gate fails."""


def _call_name(func: ast.expr) -> str | None:
    if isinstance(func, ast.Name):
        return func.id
    if isinstance(func, ast.Attribute):
        parts: list[str] = []
        cur: ast.expr = func
        while isinstance(cur, ast.Attribute):
            parts.append(cur.attr)
            cur = cur.value
        if isinstance(cur, ast.Name):
            parts.append(cur.id)
            return ".".join(reversed(parts))
    return None


def _stable_ast_fingerprint(node: ast.AST) -> str:
    shape = ast.dump(node, annotate_fields=True, include_attributes=False)
    return hashlib.sha256(shape.encode("utf-8")).hexdigest()[:16]


def _is_denial_only(node: ast.FunctionDef | ast.AsyncFunctionDef, *, shadowed: bool) -> bool:
    """Recognize only the inert literal refusal, never infer arbitrary behavior."""
    if (shadowed or not isinstance(node, ast.FunctionDef) or node.decorator_list
            or node.name not in {"__copy__", "__deepcopy__", "__reduce__", "__reduce_ex__"}):
        return False
    body = node.body
    if body and isinstance(body[0], ast.Expr) and isinstance(body[0].value, ast.Constant) and isinstance(body[0].value.value, str):
        body = body[1:]
    if len(body) != 1 or not isinstance(body[0], ast.Raise) or body[0].cause is not None:
        return False
    exc = body[0].exc
    return (
        isinstance(exc, ast.Call) and isinstance(exc.func, ast.Name)
        and exc.func.id == "TypeError" and not exc.keywords and len(exc.args) == 1
        and isinstance(exc.args[0], ast.Constant) and type(exc.args[0].value) is str
    )


def scan_source(
    *, rel_path: str, text: str
) -> tuple[list[LifecycleHookHit], LifecycleHookResidual | None]:
    try:
        tree = ast.parse(text, filename=rel_path)
    except SyntaxError as exc:
        return [], LifecycleHookResidual(
            kind="parse_failure", path=rel_path, detail=str(exc)
        )

    hits: list[LifecycleHookHit] = []
    # Conservative module-wide binding check: a shadowed name cannot prove
    # builtin refusal. Arbitrary same-interpreter monkeypatching is outside
    # the permitted-operations trust model (PY-121).
    shadowed_type_error = any(
        (isinstance(n, ast.Name) and n.id == "TypeError" and isinstance(n.ctx, ast.Store))
        or (isinstance(n, ast.arg) and n.arg == "TypeError")
        or (isinstance(n, ast.alias) and (n.asname or n.name) == "TypeError")
        or (isinstance(n, (ast.ClassDef, ast.FunctionDef, ast.AsyncFunctionDef)) and n.name == "TypeError")
        or (isinstance(n, ast.ExceptHandler) and n.name == "TypeError")
        or (isinstance(n, ast.ImportFrom) and any(a.name == "*" for a in n.names))
        or (isinstance(n, (ast.MatchAs, ast.MatchStar)) and n.name == "TypeError")
        or (isinstance(n, ast.MatchMapping) and n.rest == "TypeError")
        for n in ast.walk(tree)
    )
    copyreg_aliases: set[str] = set()
    pickle_from_copyreg: set[str] = set()

    for node in tree.body:
        if isinstance(node, ast.Import):
            for alias in node.names:
                if alias.name == "copyreg" or alias.name.startswith("copyreg."):
                    copyreg_aliases.add(alias.asname or alias.name.split(".", 1)[0])
        elif isinstance(node, ast.ImportFrom) and node.module == "copyreg":
            for alias in node.names:
                if alias.name == "*":
                    pickle_from_copyreg.add("pickle")
                    continue
                bound = alias.asname or alias.name
                if alias.name == "pickle":
                    pickle_from_copyreg.add(bound)
                copyreg_aliases.add("copyreg")

    class Visitor(ast.NodeVisitor):
        def __init__(self) -> None:
            self.scope: list[str] = []

        def _owner(self) -> str:
            return ".".join(self.scope) if self.scope else "<module>"

        def visit_ClassDef(self, node: ast.ClassDef) -> None:
            self.scope.append(node.name)
            owner = self._owner()
            # Only direct class-body methods are hooks.  Nested classes are
            # visited below, including classes declared inside functions.
            for stmt in node.body:
                if isinstance(stmt, (ast.FunctionDef, ast.AsyncFunctionDef)) and stmt.name in _HOOK_NAMES:
                    hits.append(
                        LifecycleHookHit(
                            path=rel_path,
                            line=stmt.lineno,
                            kind=stmt.name,
                            class_name=owner,
                            label=f"{owner}.{stmt.name}",
                            structural_fingerprint=_stable_ast_fingerprint(stmt),
                            denial_only=_is_denial_only(stmt, shadowed=shadowed_type_error),
                        )
                    )
            self.generic_visit(node)
            self.scope.pop()

        def visit_FunctionDef(self, node: ast.FunctionDef) -> None:
            if not self.scope and node.name in _HOOK_NAMES:
                hits.append(
                    LifecycleHookHit(
                        path=rel_path,
                        line=node.lineno,
                        kind=node.name,
                        class_name=None,
                        label=node.name,
                        structural_fingerprint=_stable_ast_fingerprint(node),
                    )
                )
            self.scope.append(node.name)
            self.generic_visit(node)
            self.scope.pop()

        def visit_AsyncFunctionDef(self, node: ast.AsyncFunctionDef) -> None:
            if not self.scope and node.name in _HOOK_NAMES:
                hits.append(
                    LifecycleHookHit(
                        path=rel_path,
                        line=node.lineno,
                        kind=node.name,
                        class_name=None,
                        label=node.name,
                        structural_fingerprint=_stable_ast_fingerprint(node),
                    )
                )
            self.scope.append(node.name)
            self.generic_visit(node)
            self.scope.pop()

        def visit_Call(self, node: ast.Call) -> None:
            name = _call_name(node.func)
            is_copyreg_pickle = name in pickle_from_copyreg if name else False
            if name and "." in name:
                head, _, tail = name.partition(".")
                is_copyreg_pickle |= head in copyreg_aliases and tail == "pickle"
            if is_copyreg_pickle:
                owner = self._owner()
                hits.append(
                    LifecycleHookHit(
                        path=rel_path,
                        line=node.lineno,
                        kind="copyreg_pickle",
                        class_name=None if owner == "<module>" else owner,
                        label="copyreg.pickle",
                        structural_fingerprint=_stable_ast_fingerprint(node),
                    )
                )
            self.generic_visit(node)

    Visitor().visit(tree)

    return hits, None


def _scan_file(
    path: Path, repo_root: Path
) -> tuple[list[LifecycleHookHit], LifecycleHookResidual | None]:
    rel = str(path.relative_to(repo_root))
    try:
        text = path.read_text(encoding="utf-8")
    except OSError as exc:
        return [], LifecycleHookResidual(kind="parse_failure", path=rel, detail=str(exc))
    return scan_source(rel_path=rel, text=text)


def scan_tree(
    roots: tuple[Path, ...] = _DEFAULT_ROOTS,
    *,
    repo_root: Path = _REPO_ROOT,
) -> tuple[list[LifecycleHookHit], list[LifecycleHookResidual]]:
    hits: list[LifecycleHookHit] = []
    residuals: list[LifecycleHookResidual] = []
    for root in roots:
        if not root.exists():
            continue
        for path in sorted(root.rglob("*.py")):
            file_hits, residual = _scan_file(path, repo_root)
            hits.extend(file_hits)
            if residual is not None:
                residuals.append(residual)
    return hits, residuals


def allowlisted_site_keys(hits: list[LifecycleHookHit]) -> list[str]:
    """Return site keys present in *hits* that match the tip Frozen* allowlist shape.

    The baseline owns the exact allowlist; this helper is only for payload shape.
    """
    return sorted({h.site_key for h in hits if not h.denial_only})


def site_multiplicities(hits: list[LifecycleHookHit]) -> dict[str, int]:
    return dict(sorted(Counter(h.site_key for h in hits).items()))


def hard_zero_residuals(
    residuals: list[LifecycleHookResidual],
) -> list[LifecycleHookResidual]:
    return [r for r in residuals if r.kind in _HARD_ZERO_RESIDUAL_KINDS]


def unauthorized_hits(
    hits: list[LifecycleHookHit], allowlisted: set[str]
) -> list[LifecycleHookHit]:
    return [h for h in hits if not h.denial_only and h.site_key not in allowlisted]


def load_baseline(path: Path) -> dict[str, object]:
    payload = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(payload, dict):
        raise TypeError(f"baseline must be an object: {path}")
    if payload.get("schema_id") != BASELINE_SCHEMA_ID:
        raise ValueError(f"baseline schema_id must be exactly {BASELINE_SCHEMA_ID!r}")
    if payload.get("schema_version") != SCHEMA_VERSION:
        raise ValueError(f"baseline schema_version must be exactly {SCHEMA_VERSION}")
    return payload


def baseline_payload(
    hits: list[LifecycleHookHit],
    *,
    site_notes: dict[str, str] | None = None,
) -> dict[str, object]:
    allowlisted = allowlisted_site_keys(hits)
    notes = site_notes or {}
    return {
        "_doc": (
            "Shrink-only allowlist for carrier pickle/copy lifecycle hooks "
            "(carrier-lifecycle-hook curtain). Identity is path + qualified class "
            "owner + hook kind + stable AST fingerprint for every hit; exact "
            "duplicates are accounted for by multiplicity and hit line numbers "
            "are diagnostic evidence only. "
            "Unauthorized hooks in core+substrate are "
            "hard-zero. Tip allowlist is FrozenDict/FrozenList hooks only. "
            "Does not authorize pickle as a LawVM codec (PY-002). Regenerate: "
            "uv run python scripts/inventory_carrier_lifecycle_hooks.py "
            "--update-baseline"
        ),
        "schema_id": BASELINE_SCHEMA_ID,
        "schema_version": SCHEMA_VERSION,
        "scan_roots": ["src/lawvm/core", "src/lawvm/substrate"],
        "allowlisted_sites": allowlisted,
        "allowlisted_site_multiplicities": {
            key: site_multiplicities(hits).get(key, 0) for key in allowlisted
        },
        "site_notes": {k: notes[k] for k in allowlisted if k in notes},
        "kind_counts": dict(sorted(Counter(h.kind for h in hits).items())),
    }


def evaluate_against_baseline(
    hits: list[LifecycleHookHit],
    residuals: list[LifecycleHookResidual],
    baseline: dict[str, object],
) -> None:
    hard_res = hard_zero_residuals(residuals)
    if hard_res:
        detail = "; ".join(f"{r.kind} {r.path}: {r.detail}" for r in hard_res)
        raise CarrierLifecycleHookCurtainError(f"Hard-zero residuals: {detail}")

    allow_raw = baseline.get("allowlisted_sites", [])
    if not isinstance(allow_raw, list):
        raise CarrierLifecycleHookCurtainError(
            "baseline allowlisted_sites must be a list"
    )
    allowlisted = {str(item) for item in allow_raw}
    unauthorized = unauthorized_hits(hits, allowlisted)
    if unauthorized:
        detail = "\n".join(f"  {h.site_key}" for h in unauthorized)
        raise CarrierLifecycleHookCurtainError(
            "Hard-zero unauthorized carrier lifecycle hooks:\n" + detail
        )
    expected_raw = baseline.get("allowlisted_site_multiplicities")
    if not isinstance(expected_raw, dict):
        raise CarrierLifecycleHookCurtainError(
            "baseline allowlisted_site_multiplicities must be a dict"
        )
    expected: dict[str, int] = {}
    for raw_key, raw_count in expected_raw.items():
        if isinstance(raw_count, bool) or not isinstance(raw_count, int) or raw_count <= 0:
            raise CarrierLifecycleHookCurtainError(
                f"invalid lifecycle-hook multiplicity for {raw_key!r}"
            )
        expected[str(raw_key)] = raw_count
    if set(expected) != allowlisted:
        raise CarrierLifecycleHookCurtainError(
            "baseline allowlisted_site_multiplicities must exactly cover "
            "allowlisted_sites"
        )
    observed = site_multiplicities(hits)
    mismatched = [
        (key, expected[key], observed.get(key, 0))
        for key in sorted(allowlisted)
        if observed.get(key, 0) != expected[key]
    ]
    if mismatched:
        raise CarrierLifecycleHookCurtainError(
            "lifecycle-hook identity multiplicity mismatch: "
            + ", ".join(f"{key} expected={want} observed={got}" for key, want, got in mismatched)
        )


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--json", action="store_true")
    parser.add_argument("--check", action="store_true")
    parser.add_argument("--update-baseline", action="store_true")
    parser.add_argument("--baseline", type=Path, default=None)
    args = parser.parse_args(argv)

    hits, residuals = scan_tree(repo_root=_REPO_ROOT)
    baseline_path = args.baseline or (_REPO_ROOT / BASELINE_PATH)

    if args.update_baseline:
        note_by_kind = {
            ("src/lawvm/core/frozen_values.py", "FrozenDict", "__deepcopy__"): (
                "Immutable dict subclass; deep-copies and re-closes nested "
                "containers through _freeze_value."
            ),
            ("src/lawvm/core/frozen_values.py", "FrozenDict", "__reduce_ex__"): (
                "Reconstruction via (FrozenDict, (dict(self),)); does NOT admit "
                "pickle as a LawVM integrity/codec path (PY-002)."
            ),
            ("src/lawvm/core/provenance_graph.py", "FrozenList", "__deepcopy__"): (
                "Immutable list subclass; deep-copies elements."
            ),
        }
        if hard_zero_residuals(residuals):
            raise SystemExit(
                f"Refusing to bank with residuals: {hard_zero_residuals(residuals)!r}"
            )
        # Only bank the known Frozen* tip hooks; refuse if unexpected sites exist.
        notes = {
            hit.site_key: note_by_kind[(hit.path, hit.class_name or "<module>", hit.kind)]
            for hit in hits
            if (hit.path, hit.class_name or "<module>", hit.kind) in note_by_kind
        }
        expected = set(notes)
        current = set(allowlisted_site_keys(hits))
        unexpected = sorted(current - expected)
        if unexpected:
            raise SystemExit(
                "Refusing to bank unexpected lifecycle hooks:\n  "
                + "\n  ".join(unexpected)
            )
        missing = sorted(expected - current)
        if missing:
            raise SystemExit(
                "Tip allowlist expected Frozen* hooks missing (shrink or fix):\n  "
                + "\n  ".join(missing)
            )
        payload = baseline_payload(hits, site_notes=notes)
        baseline_path.write_text(json.dumps(payload, indent=2) + "\n", encoding="utf-8")
        allow = payload["allowlisted_sites"]
        assert isinstance(allow, list)
        print(f"wrote {baseline_path} (allowlisted={len(allow)})")
        return 0

    if args.check:
        if not baseline_path.exists():
            raise SystemExit(f"missing baseline: {baseline_path}")
        baseline = load_baseline(baseline_path)
        evaluate_against_baseline(hits, residuals, baseline)
        allow_raw = baseline.get("allowlisted_sites", [])
        assert isinstance(allow_raw, list)
        print(
            "OK carrier_lifecycle_hooks "
            f"(hits={len(hits)}, allowlisted={len(allow_raw)}, "
            f"denial_only={sum(h.denial_only for h in hits)}, "
            f"unauthorized=0)"
        )
        return 0

    payload = {
        "schema_id": SCHEMA_ID,
        "schema_version": SCHEMA_VERSION,
        "total": len(hits),
        "kind_counts": dict(sorted(Counter(h.kind for h in hits).items())),
        "hits": [asdict(h) for h in hits],
        "residuals": [asdict(r) for r in residuals],
    }
    if args.json:
        json.dump(payload, sys.stdout, indent=2, sort_keys=True)
        sys.stdout.write("\n")
    else:
        print(f"total={payload['total']}")
        for kind, n in Counter(payload["kind_counts"]).most_common():
            print(f"  {n:5d}  {kind}")
        for hit in hits:
            print(f"  {hit.site_key}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
