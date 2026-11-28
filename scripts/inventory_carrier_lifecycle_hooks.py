#!/usr/bin/env python3
"""Carrier pickle/copy lifecycle-hook curtain (carrier-lifecycle hard-zero detector).

Scans ``src/lawvm/core`` + ``src/lawvm/substrate`` for class-body definitions of
``__copy__`` / ``__deepcopy__`` / ``__getstate__`` / ``__setstate__`` /
``__reduce__`` / ``__reduce_ex__`` / ``__getnewargs__`` / ``__getnewargs_ex__``,
plus ``copyreg`` registrations.

Two categorical shapes do not count: literal TypeError-only copy/reduction
refusals (denial) and constructor-replay hooks (standard section 8.2): a reducer
that is exactly ``return (OwnClass, (<self projection>,))`` or a
``__deepcopy__`` that rebuilds ``OwnClass(...)`` from self projections, their
``deepcopy(..., memo)``, or ``{k: deepcopy(v, memo) for k, v in self.items()}``,
registers it as ``memo[id(self)]`` and returns it. Every other hook is hard-zero; there is no per-site allowlist.
Does not authorize pickle as a LawVM codec or integrity path (PY-002 still owns
that).

Evidence only — does not authorize replay. Does not touch FI apply.
"""

import argparse
import ast
import hashlib
import json
import sys
from collections import Counter
from collections.abc import Callable
from dataclasses import asdict, dataclass
from pathlib import Path

_REPO_ROOT = Path(__file__).resolve().parents[1]
_DEFAULT_ROOTS = (
    _REPO_ROOT / "src" / "lawvm" / "core",
    _REPO_ROOT / "src" / "lawvm" / "substrate",
)

SCHEMA_ID = "lawvm.carrier_lifecycle_hooks_inventory"
# Version 5 removes the per-site allowlist: the baseline only declares the
# scan roots; every non-categorical hook is hard-zero.
SCHEMA_VERSION = 5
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
    constructor_replay: bool = False

    @property
    def categorical(self) -> bool:
        return self.denial_only or self.constructor_replay

    @property
    def site_key(self) -> str:
        owner = self.class_name or "<module>"
        # ``line`` is deliberately absent so edits above a hook do not change
        # its identity.  It remains on the carrier for diagnostics.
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


_BUILTIN_PROJECTORS = frozenset({"dict", "tuple", "list"})


def _strip_docstring(body: list[ast.stmt]) -> list[ast.stmt]:
    if body and isinstance(body[0], ast.Expr) and isinstance(body[0].value, ast.Constant) and isinstance(body[0].value.value, str):
        return body[1:]
    return body


def _plain_signature(node: ast.FunctionDef, names: tuple[str, ...]) -> bool:
    a = node.args
    return (
        all(isinstance(d, ast.Name) and d.id == "override" for d in node.decorator_list)
        and not a.posonlyargs and not a.vararg and not a.kwarg
        and not a.kwonlyargs and not a.defaults
        and tuple(x.arg for x in a.args) == names
    )


def _is_self(expr: ast.expr) -> bool:
    return isinstance(expr, ast.Name) and expr.id == "self"


def _is_self_field(expr: ast.expr) -> bool:
    return isinstance(expr, ast.Attribute) and _is_self(expr.value)


def _is_self_projection(expr: ast.expr) -> bool:
    """``self.<field>``, or ``dict`` / ``tuple`` / ``list`` of ``self`` or one."""
    if isinstance(expr, ast.Call):
        return (
            isinstance(expr.func, ast.Name) and expr.func.id in _BUILTIN_PROJECTORS
            and not expr.keywords and len(expr.args) == 1
            and (_is_self(expr.args[0]) or _is_self_field(expr.args[0]))
        )
    return _is_self_field(expr)


def _is_deepcopy_of(expr: ast.expr, copied: Callable[[ast.expr], bool]) -> bool:
    """``deepcopy(<copied>, memo)``."""
    return (
        isinstance(expr, ast.Call) and isinstance(expr.func, ast.Name) and expr.func.id == "deepcopy"
        and not expr.keywords and len(expr.args) == 2 and copied(expr.args[0])
        and isinstance(expr.args[1], ast.Name) and expr.args[1].id == "memo"
    )


def _is_copy_projection(expr: ast.expr, *, deepcopy_bound: bool) -> bool:
    """A self projection, ``deepcopy`` of one, or ``{k: deepcopy(v, memo) for k, v in self.items()}``."""
    if _is_self_projection(expr):
        return True
    if not deepcopy_bound:
        return False
    if _is_deepcopy_of(expr, _is_self_projection):
        return True
    if not (isinstance(expr, ast.DictComp) and len(expr.generators) == 1):
        return False
    (gen,) = expr.generators
    if not (
        not gen.ifs and not gen.is_async
        and isinstance(gen.target, ast.Tuple) and len(gen.target.elts) == 2
        and all(isinstance(e, ast.Name) for e in gen.target.elts)
        and isinstance(gen.iter, ast.Call) and not gen.iter.args and not gen.iter.keywords
        and isinstance(gen.iter.func, ast.Attribute) and gen.iter.func.attr == "items"
        and _is_self(gen.iter.func.value)
    ):
        return False
    key, value = (e.id for e in gen.target.elts if isinstance(e, ast.Name))
    return (
        isinstance(expr.key, ast.Name) and expr.key.id == key
        and _is_deepcopy_of(expr.value, lambda e: isinstance(e, ast.Name) and e.id == value)
    )


def _binds_only_copy_deepcopy(tree: ast.Module) -> bool:
    """``deepcopy`` is bound in the module only by ``from copy import deepcopy``."""
    from_copy = False
    for n in ast.walk(tree):
        if isinstance(n, (ast.Import, ast.ImportFrom)):
            for a in n.names:
                if a.name == "*":
                    return False
                if (a.asname or a.name) != "deepcopy":
                    continue
                if not (isinstance(n, ast.ImportFrom) and n.module == "copy" and a.name == "deepcopy"):
                    return False
                from_copy = True
        elif (
            (isinstance(n, ast.Name) and n.id == "deepcopy" and not isinstance(n.ctx, ast.Load))
            or (isinstance(n, ast.arg) and n.arg == "deepcopy")
            or (isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)) and n.name == "deepcopy")
            or (isinstance(n, ast.ExceptHandler) and n.name == "deepcopy")
        ):
            return False
    return from_copy


def _is_constructor_replay(
    node: ast.FunctionDef | ast.AsyncFunctionDef,
    *,
    owner: str,
    shadowed: bool,
    deepcopy_bound: bool,
) -> bool:
    """Recognize standard 8.2 constructor-replay hooks; nothing arbitrary."""
    if shadowed or not isinstance(node, ast.FunctionDef):
        return False
    body = _strip_docstring(node.body)
    if node.name in {"__reduce__", "__reduce_ex__"}:
        names = ("self",) if node.name == "__reduce__" else ("self", "protocol")
        if not _plain_signature(node, names) or len(body) != 1 or not isinstance(body[0], ast.Return):
            return False
        ret = body[0].value
        if not (isinstance(ret, ast.Tuple) and len(ret.elts) == 2):
            return False
        cls, args = ret.elts
        if not (isinstance(cls, ast.Name) and cls.id == owner):
            return False
        if not (isinstance(args, ast.Tuple) and len(args.elts) == 1):
            return False
        return _is_self_projection(args.elts[0])
    if node.name == "__deepcopy__":
        if not _plain_signature(node, ("self", "memo")) or len(body) != 3:
            return False
        build, register, ret = body
        if not (
            isinstance(build, ast.Assign) and len(build.targets) == 1 and isinstance(build.targets[0], ast.Name)
            and isinstance(build.value, ast.Call) and isinstance(build.value.func, ast.Name)
            and build.value.func.id == owner and build.value.args and not build.value.keywords
            and all(_is_copy_projection(arg, deepcopy_bound=deepcopy_bound) for arg in build.value.args)
        ):
            return False
        var = build.targets[0].id
        if not (isinstance(register, ast.Assign) and len(register.targets) == 1):
            return False
        t = register.targets[0]
        return (
            isinstance(t, ast.Subscript) and isinstance(t.value, ast.Name) and t.value.id == "memo"
            and isinstance(t.slice, ast.Call) and isinstance(t.slice.func, ast.Name) and t.slice.func.id == "id"
            and not t.slice.keywords and len(t.slice.args) == 1
            and isinstance(t.slice.args[0], ast.Name) and t.slice.args[0].id == "self"
            and isinstance(register.value, ast.Name) and register.value.id == var
            and isinstance(ret, ast.Return) and isinstance(ret.value, ast.Name) and ret.value.id == var
        )
    return False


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
    # A rebound builtin or own-class name cannot prove constructor replay.
    rebound = {
        n.id for n in ast.walk(tree)
        if isinstance(n, ast.Name) and isinstance(n.ctx, ast.Store)
    } | {
        n.name for n in ast.walk(tree)
        if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef)) and n.name in _BUILTIN_PROJECTORS | {"id"}
    } | {
        n.arg for n in ast.walk(tree) if isinstance(n, ast.arg)
    } | {
        (a.asname or a.name) for n in ast.walk(tree)
        if isinstance(n, (ast.Import, ast.ImportFrom)) for a in n.names
    }
    shadowed_projector = bool(rebound & (_BUILTIN_PROJECTORS | {"id"})) or any(
        isinstance(n, ast.ImportFrom) and any(a.name == "*" for a in n.names) for n in ast.walk(tree)
    )
    deepcopy_bound = _binds_only_copy_deepcopy(tree)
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
                            constructor_replay=_is_constructor_replay(
                                stmt,
                                owner=node.name,
                                shadowed=shadowed_projector or node.name in rebound,
                                deepcopy_bound=deepcopy_bound,
                            ),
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


def hard_zero_residuals(
    residuals: list[LifecycleHookResidual],
) -> list[LifecycleHookResidual]:
    return [r for r in residuals if r.kind in _HARD_ZERO_RESIDUAL_KINDS]


def unauthorized_hits(hits: list[LifecycleHookHit]) -> list[LifecycleHookHit]:
    return [h for h in hits if not h.categorical]


def load_baseline(path: Path) -> dict[str, object]:
    payload = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(payload, dict):
        raise TypeError(f"baseline must be an object: {path}")
    if payload.get("schema_id") != BASELINE_SCHEMA_ID:
        raise ValueError(f"baseline schema_id must be exactly {BASELINE_SCHEMA_ID!r}")
    if payload.get("schema_version") != SCHEMA_VERSION:
        raise ValueError(f"baseline schema_version must be exactly {SCHEMA_VERSION}")
    return payload


def baseline_payload() -> dict[str, object]:
    return {
        "_doc": (
            "Scan-root declaration for the carrier pickle/copy lifecycle-hook "
            "curtain. Every hook outside the denial-only and constructor-replay "
            "categories (standard section 8.2) in core+substrate is hard-zero; "
            "there is no per-site allowlist. Does not authorize pickle as a "
            "LawVM codec (PY-002). Regenerate: "
            "uv run python scripts/inventory_carrier_lifecycle_hooks.py "
            "--update-baseline"
        ),
        "schema_id": BASELINE_SCHEMA_ID,
        "schema_version": SCHEMA_VERSION,
        "scan_roots": ["src/lawvm/core", "src/lawvm/substrate"],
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
    if baseline.get("scan_roots") != baseline_payload()["scan_roots"]:
        raise CarrierLifecycleHookCurtainError("baseline scan_roots do not match the scanner")
    unauthorized = unauthorized_hits(hits)
    if unauthorized:
        detail = "\n".join(f"  {h.site_key}" for h in unauthorized)
        raise CarrierLifecycleHookCurtainError(
            "Hard-zero unauthorized carrier lifecycle hooks:\n" + detail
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
        if hard_zero_residuals(residuals):
            raise SystemExit(
                f"Refusing to bank with residuals: {hard_zero_residuals(residuals)!r}"
            )
        unexpected = sorted(h.site_key for h in unauthorized_hits(hits))
        if unexpected:
            raise SystemExit(
                "Refusing to bank unexpected lifecycle hooks:\n  "
                + "\n  ".join(unexpected)
            )
        baseline_path.write_text(json.dumps(baseline_payload(), indent=2) + "\n", encoding="utf-8")
        print(f"wrote {baseline_path}")
        return 0

    if args.check:
        if not baseline_path.exists():
            raise SystemExit(f"missing baseline: {baseline_path}")
        evaluate_against_baseline(hits, residuals, load_baseline(baseline_path))
        print(
            "OK carrier_lifecycle_hooks "
            f"(hits={len(hits)}, denial_only={sum(h.denial_only for h in hits)}, "
            f"constructor_replay={sum(h.constructor_replay for h in hits)}, unauthorized=0)"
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
