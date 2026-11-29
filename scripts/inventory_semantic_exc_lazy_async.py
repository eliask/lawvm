#!/usr/bin/env python3
"""Generated semantic-profile exception, lazy, and async inventory (PY-EXC/LAZY/ASYNC).

Scans semantic-profile modules (``src/lawvm/core/**`` and
``src/lawvm/substrate/**``) for
PY-400–PY-404, PY-204/205, PY-313 delayed-callable escapes, and PY-603
patterns listed in ``notes/LAWVM_PYTHON_ENFORCEMENT_SPEC.md`` §4.5 / §4.5a and
``notes/LAWVM_PYTHON_LANGUAGE_AND_EXECUTION_STANDARD.md`` §3.5–§3.9 / §3.11.

The return-escape extension extends the lazy curtain beyond generator ``def``
bodies: returning
a genexp / ``map``/``filter`` / lambda, or a nested function whose body raises,
is hard-zero; returning ``iter``/``zip``/``reversed``/``finditer`` is bankable
shrink-only.

``@contextmanager`` generators belong to the CM curtain
(``scripts/inventory_context_manager_suppress_cleanup.py``), not this scanner.
Categorical (not counted, not listed): the sole owned ``named_swallow`` primitive
(exact path, qualname and shape) and a collections.abc container's ``__iter__``
returning ``iter`` of its own declared field (PY-223), in a module that binds
neither ``iter`` nor ``tuple``.

``count_named_swallow_call_sites`` counts every load of ``named_swallow`` or
``swallow_call`` outside the primitive's module, under any import alias or
module path (no-growth count).

Detection limits: a zero count means no hit of the detected shapes, not that
the behaviour is absent. Names are resolved through imports and module-level
assignments only; access by ``getattr``/``importlib``, through a module that
re-exports an entry point, a builtin replaced via ``builtins``, or a type
supplied at runtime is not resolved.

Joins ``scripts/inventory_python_profile_assignment.py`` so only modules assigned
``primary_profile == "semantic"`` are in scope. Does not claim a full effect-audit
harness; AST + bounded source-line inventory only.
"""

import argparse
import ast
import hashlib
import json
import sys
from collections import Counter
from collections.abc import Iterator
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any, cast

from scripts.inventory_ast_bindings import (
    build_binding_map,
    module_binds_any,
    resolve_callee,
    resolve_type_label,
)
from scripts.inventory_context_manager_suppress_cleanup import (
    is_contextmanager_function,
    owned_named_swallow_try,
)

_REPO_ROOT = Path(__file__).resolve().parents[1]

SCHEMA_ID = "lawvm.semantic_exc_lazy_async"
# Version 3 makes the stable structural fingerprint part of every identity and
# records exact-duplicate multiplicity in the baseline.
SCHEMA_VERSION = 3

BASELINE_PATH = Path("tests/data/semantic_exc_lazy_async_baseline.json")

SCAN_ROOTS = ("src/lawvm/core", "src/lawvm/substrate")

# Bankable hit kinds (shrink-only baseline).
BANKABLE_KINDS = frozenset(
    {
        "exc_broad_handler",
        "exc_production_assert",
        "lazy_public_generator",
        "lazy_private_generator",
        # Return-escape rule: iterator escape across a return (materialized-tuple
        # ``__iter__`` / operational finditer); shrink-only until paid down.
        "lazy_return_iterator",
    }
)

# Any hit of these kinds fails the gate immediately — not bankable.
_HARD_ZERO_HIT_KINDS = frozenset(
    {
        "exc_bare_except",
        "exc_contextlib_suppress",
        "exc_exception_group",
        "exc_except_star",
        "exc_except_star_broad",
        "exc_finally_control_flow",
        "async_def",
        "async_await",
        "async_for",
        "async_with",
        "async_create_task",
        "async_ensure_future",
        # Delayed-work rule: delayed work/failure past the call boundary
        # (PY-204 / PY-313).
        "lazy_return_genexp",
        "lazy_return_map_filter",
        "lazy_return_lambda",
        "lazy_return_delayed_failure_closure",
    }
)

KNOWN_KINDS = BANKABLE_KINDS | _HARD_ZERO_HIT_KINDS

_HARD_ZERO_RESIDUAL_KINDS = frozenset({"parse_failure", "unknown_kind"})

_CONTAINER_ABC_BASES = frozenset(
    {
        "collections.abc.Mapping",
        "collections.abc.Sequence",
        "collections.abc.Set",
        "collections.abc.Collection",
    }
)

_BROAD_EXCEPT_TYPES = frozenset({"Exception", "BaseException"})



def _as_str_object_mapping(value: object) -> dict[str, Any] | None:
    """Narrow JSON/object dict rows for ty (isinstance alone stays Top[dict])."""
    if not isinstance(value, dict):
        return None
    return cast(dict[str, Any], value)



def _require_sized_list(payload: dict[str, object], key: str) -> list[Any]:
    value = payload[key]
    if not isinstance(value, list):
        raise TypeError(f"{key} must be a list")
    return cast(list[Any], value)


def _require_object_list(value: object) -> list[Any]:
    if not isinstance(value, list):
        raise TypeError("expected a list")
    return cast(list[Any], value)


@dataclass(frozen=True, slots=True)
class PatternHit:
    path: str
    module: str
    line: int
    kind: str
    label: str
    snippet: str = ""
    # Qualified lexical/structural owner.  This is the semantic identity
    # anchor; ``line`` is retained only as diagnostic evidence.
    owner: str = "<module>"
    # AST shape is part of every semantic identity; exact duplicate
    # declarations share the key and are counted by the multiplicity ledger.
    structural_fingerprint: str = ""
    identity_fingerprint: str = ""

    @property
    def site_key(self) -> str:
        key = f"{self.path}:{self.owner}:{self.kind}:{self.label}"
        fingerprint = self.structural_fingerprint or self.identity_fingerprint
        return f"{key}:ast={fingerprint}"


@dataclass(frozen=True, slots=True)
class PatternResidual:
    kind: str
    module: str
    detail: str
    path: str = ""


class ExcLazyAsyncError(RuntimeError):
    """Raised when the exception/lazy/async gate fails."""


def _ensure_repo_import_path(repo_root: Path) -> None:
    root_text = str(repo_root.resolve())
    if root_text not in sys.path:
        sys.path.insert(0, root_text)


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


def _stable_ast_fingerprint(node: ast.AST) -> str:
    """Hash syntax shape without source locations or traversal order."""

    shape = ast.dump(node, annotate_fields=True, include_attributes=False)
    return hashlib.sha256(shape.encode("utf-8")).hexdigest()[:16]


def _line_text(source_lines: list[str], lineno: int) -> str:
    if 1 <= lineno <= len(source_lines):
        return source_lines[lineno - 1]
    return ""


def _type_label(node: ast.expr | None, bindings: dict[str, str]) -> str:
    return resolve_type_label(node, bindings)


def _is_broad_except_type(node: ast.expr | None, bindings: dict[str, str]) -> bool:
    if node is None:
        return False
    label = _type_label(node, bindings)
    if label in _BROAD_EXCEPT_TYPES:
        return True
    return label.endswith(".Exception") or label.endswith(".BaseException")


def _is_except_star_line(line: str) -> bool:
    stripped = line.lstrip()
    return stripped.startswith("except*") or stripped.startswith("except *")


def _is_assert_never_test(node: ast.expr) -> bool:
    if isinstance(node, ast.Call):
        func = node.func
        if isinstance(func, ast.Name) and func.id == "assert_never":
            return True
        if isinstance(func, ast.Attribute) and func.attr == "assert_never":
            return True
    return False


_NESTED_SCOPE_TYPES = (ast.FunctionDef, ast.AsyncFunctionDef, ast.Lambda, ast.ClassDef)


def _iter_own_body_nodes(node: ast.AST) -> Iterator[ast.AST]:
    """Yield AST nodes in ``node``'s body without descending into nested scopes."""
    for child in ast.iter_child_nodes(node):
        if isinstance(child, _NESTED_SCOPE_TYPES):
            continue
        stack: list[ast.AST] = [child]
        while stack:
            current = stack.pop()
            yield current
            for grandchild in ast.iter_child_nodes(current):
                if isinstance(grandchild, _NESTED_SCOPE_TYPES):
                    continue
                stack.append(grandchild)


def _function_has_own_yield(node: ast.FunctionDef | ast.AsyncFunctionDef) -> bool:
    """True when this function itself yields (nested generators do not count)."""
    return any(
        isinstance(inner, (ast.Yield, ast.YieldFrom)) for inner in _iter_own_body_nodes(node)
    )


def _nested_scope_has_raise(node: ast.FunctionDef | ast.AsyncFunctionDef | ast.Lambda) -> bool:
    return any(isinstance(inner, ast.Raise) for inner in _iter_own_body_nodes(node))


def _call_short_name(func: ast.expr) -> str:
    if isinstance(func, ast.Name):
        return func.id
    if isinstance(func, ast.Attribute):
        return func.attr
    return ""


def _is_name_target(node: ast.expr, name: str) -> bool:
    return isinstance(node, ast.Name) and node.id == name


def _is_declared_self_field(expr: ast.expr, self_name: str, fields: set[str]) -> bool:
    """``self.<field>`` with ``<field>`` declared on the class."""
    return (
        isinstance(expr, ast.Attribute)
        and isinstance(expr.value, ast.Name)
        and expr.value.id == self_name
        and expr.attr in fields
    )


_CONTAINER_ITER_BUILTINS = frozenset({"iter", "tuple"})


def _is_name_pattern(target: ast.expr) -> bool:
    """A comprehension target made only of plain names (no attribute/subscript store)."""
    if isinstance(target, ast.Name):
        return True
    if isinstance(target, ast.Starred):
        return _is_name_pattern(target.value)
    if isinstance(target, ast.Tuple | ast.List):
        return all(_is_name_pattern(elt) for elt in target.elts)
    return False


def _is_field_tuple(expr: ast.expr, self_name: str, fields: set[str]) -> bool:
    """``tuple(self.<field>)`` or ``tuple(<name> for <targets> in self.<field>)``.

    The comprehension has one unfiltered generator whose target is made only of
    plain names and yields one of them, so it only projects a component of each
    stored element and stores nothing outside the comprehension.
    """
    if not (
        isinstance(expr, ast.Call)
        and isinstance(expr.func, ast.Name)
        and expr.func.id == "tuple"
        and len(expr.args) == 1
        and not expr.keywords
    ):
        return False
    arg = expr.args[0]
    if _is_declared_self_field(arg, self_name, fields):
        return True
    if not (isinstance(arg, ast.GeneratorExp) and len(arg.generators) == 1):
        return False
    (generator,) = arg.generators
    bound = {n.id for n in ast.walk(generator.target) if isinstance(n, ast.Name)}
    return (
        not generator.ifs
        and not generator.is_async
        and _is_name_pattern(generator.target)
        and isinstance(arg.elt, ast.Name)
        and arg.elt.id in bound
        and _is_declared_self_field(generator.iter, self_name, fields)
    )


_NAMED_SWALLOW_MODULE_PATH = "src/lawvm/core/named_swallow.py"
_NAMED_SWALLOW_ENTRY_POINTS = frozenset({"named_swallow", "swallow_call"})


def _is_named_swallow_entry_point(canonical: str, *, star_imported: bool) -> bool:
    parts = canonical.split(".")
    if parts[-1] not in _NAMED_SWALLOW_ENTRY_POINTS:
        return False
    if len(parts) >= 2:
        return parts[-2] == "named_swallow"
    return star_imported


def count_named_swallow_call_sites(repo_root: Path) -> int:
    """Count references to the ``named_swallow`` primitive's entry points (no-growth count).

    Counted: every load of ``named_swallow`` or its higher-order wrapper
    ``swallow_call`` in ``src/lawvm`` outside the primitive's own module, by any
    name or module path an import binds (``from ... import swallow_call as s``,
    ``import lawvm.core.named_swallow as m; m.named_swallow``, a star import, or a
    plain ``f = named_swallow`` rebinding). A load that is not a call (passing
    the function on) counts too, because it is still a containment site. Not
    counted: access by ``getattr``/``importlib`` or through a module that
    re-exports the entry points (none does today).

    Each site is a broad-failure containment the standard wants as a narrow
    handler (PY-401); the count may fall, never rise.
    """
    total = 0
    for path in sorted((repo_root / "src/lawvm").rglob("*.py")):
        if path.relative_to(repo_root).as_posix() == _NAMED_SWALLOW_MODULE_PATH:
            continue
        tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
        bindings = build_binding_map(tree)
        star_imported = any(
            isinstance(node, ast.ImportFrom)
            and (node.module or "").endswith("named_swallow")
            and any(alias.name == "*" for alias in node.names)
            for node in ast.walk(tree)
        )
        chain_inner = {id(node.value) for node in ast.walk(tree) if isinstance(node, ast.Attribute)}
        for node in ast.walk(tree):
            if not isinstance(node, ast.Name | ast.Attribute) or id(node) in chain_inner:
                continue
            if not isinstance(node.ctx, ast.Load):
                continue
            canonical, _short = resolve_callee(node, bindings)
            if _is_named_swallow_entry_point(canonical, star_imported=star_imported):
                total += 1
    return total


def _finally_has_control_flow(finalbody: list[ast.stmt]) -> tuple[str, int] | None:
    for stmt in finalbody:
        for inner in ast.walk(stmt):
            if isinstance(inner, ast.Return):
                return "return", inner.lineno
            if isinstance(inner, ast.Break):
                return "break", inner.lineno
            if isinstance(inner, ast.Continue):
                return "continue", inner.lineno
    return None


class _PatternVisitor(ast.NodeVisitor):
    def __init__(
        self,
        *,
        rel_path: str,
        module: str,
        source_lines: list[str],
        bindings: dict[str, str],
        container_builtins_rebound: bool,
    ) -> None:
        self.rel_path = rel_path
        self.module = module
        self.source_lines = source_lines
        self.bindings = bindings
        self.container_builtins_rebound = container_builtins_rebound
        self.hits: list[PatternHit] = []
        self._fn_stack: list[ast.FunctionDef | ast.AsyncFunctionDef] = []
        self._nested_defs_by_owner: list[dict[str, ast.FunctionDef | ast.AsyncFunctionDef]] = []
        self._scope_stack: list[str] = []
        self._class_stack: list[ast.ClassDef] = []
        # Handlers of the sole owned ``named_swallow`` primitive (categorical).
        self._owned_handlers: set[int] = set()

    def _current_owner(self) -> str:
        return ".".join(self._scope_stack) if self._scope_stack else "<module>"

    def _record(
        self,
        kind: str,
        label: str,
        node: ast.AST,
        *,
        owner: str | None = None,
    ) -> None:
        lineno = getattr(node, "lineno", 0)
        self.hits.append(
            PatternHit(
                path=self.rel_path,
                module=self.module,
                line=lineno,
                kind=kind,
                label=label,
                snippet=_snippet(self.source_lines, lineno),
                owner=owner or self._current_owner(),
                structural_fingerprint=_stable_ast_fingerprint(node),
            )
        )

    def visit_Assert(self, node: ast.Assert) -> None:
        if not _is_assert_never_test(node.test):
            self._record("exc_production_assert", "assert", node)
        self.generic_visit(node)

    def visit_ExceptHandler(self, node: ast.ExceptHandler) -> None:
        if id(node) in self._owned_handlers:
            self.generic_visit(node)
            return
        line = _line_text(self.source_lines, node.lineno)
        is_except_star = _is_except_star_line(line)
        if node.type is None:
            if is_except_star:
                self._record("exc_except_star", "bare", node)
            else:
                self._record("exc_bare_except", "bare", node)
        elif is_except_star:
            type_label = _type_label(node.type, self.bindings)
            self._record("exc_except_star", type_label, node)
            if _is_broad_except_type(node.type, self.bindings):
                self._record("exc_except_star_broad", type_label, node)
        elif _is_broad_except_type(node.type, self.bindings):
            self._record("exc_broad_handler", _type_label(node.type, self.bindings), node)
        self.generic_visit(node)

    def visit_Try(self, node: ast.Try) -> None:
        if node.finalbody:
            control = _finally_has_control_flow(node.finalbody)
            if control is not None:
                kind, lineno = control
                self._record("exc_finally_control_flow", kind, node)
        self.generic_visit(node)

    def visit_Call(self, node: ast.Call) -> None:
        canonical, short = resolve_callee(node.func, self.bindings)
        if short == "suppress" and (
            canonical == "suppress"
            or canonical.endswith(".suppress")
            or canonical == "contextlib.suppress"
        ):
            self._record("exc_contextlib_suppress", canonical or "suppress", node)
        if short == "ExceptionGroup" or canonical.endswith(".ExceptionGroup"):
            self._record("exc_exception_group", canonical or "ExceptionGroup", node)
        if short == "create_task" or canonical.endswith(".create_task"):
            self._record("async_create_task", canonical or "create_task", node)
        if short == "ensure_future" or canonical.endswith(".ensure_future"):
            self._record("async_ensure_future", canonical or "ensure_future", node)
        self.generic_visit(node)

    def visit_Await(self, node: ast.Await) -> None:
        self._record("async_await", "await", node)
        self.generic_visit(node)

    def visit_AsyncFor(self, node: ast.AsyncFor) -> None:
        self._record("async_for", "async for", node)
        self.generic_visit(node)

    def visit_AsyncWith(self, node: ast.AsyncWith) -> None:
        self._record("async_with", "async with", node)
        self.generic_visit(node)

    def visit_AsyncFunctionDef(self, node: ast.AsyncFunctionDef) -> None:
        parent_owner = self._current_owner()
        self._record("async_def", node.name, node, owner=parent_owner)
        self._visit_function_like(node)

    def visit_FunctionDef(self, node: ast.FunctionDef) -> None:
        self._visit_function_like(node)

    def _visit_function_like(self, node: ast.FunctionDef | ast.AsyncFunctionDef) -> None:
        owned = owned_named_swallow_try(
            self.rel_path, node, module_level=not self._scope_stack, bindings=self.bindings
        )
        if owned is not None:
            self._owned_handlers.update(id(handler) for handler in owned.handlers)
        self._record_generator_function(node)
        nested: dict[str, ast.FunctionDef | ast.AsyncFunctionDef] = {}
        for stmt in node.body:
            if isinstance(stmt, (ast.FunctionDef, ast.AsyncFunctionDef)):
                nested[stmt.name] = stmt
        self._scope_stack.append(node.name)
        self._fn_stack.append(node)
        self._nested_defs_by_owner.append(nested)
        self.generic_visit(node)
        self._nested_defs_by_owner.pop()
        self._fn_stack.pop()
        self._scope_stack.pop()

    def visit_ClassDef(self, node: ast.ClassDef) -> None:
        self._scope_stack.append(node.name)
        self._class_stack.append(node)
        self.generic_visit(node)
        self._class_stack.pop()
        self._scope_stack.pop()

    def _record_generator_function(self, node: ast.FunctionDef | ast.AsyncFunctionDef) -> None:
        if not _function_has_own_yield(node):
            return
        owner = self._current_owner()
        if is_contextmanager_function(node, self.bindings):
            return  # CM curtain owns @contextmanager generators
        if node.name.startswith("_"):
            self._record("lazy_private_generator", node.name, node, owner=owner)
        else:
            self._record("lazy_public_generator", node.name, node, owner=owner)

    def _is_container_iter(
        self, fn: ast.FunctionDef | ast.AsyncFunctionDef, value: ast.Call
    ) -> bool:
        """PY-223 categorical: ``__iter__`` of a collections.abc container class.

        The class directly subclasses Mapping/Sequence/Set/Collection, the method
        body is exactly ``return iter(self.<field>)`` or ``return iter`` of a
        field tuple (``_is_field_tuple``), directly or after one assignment of
        it to a local name, with ``<field>`` declared on that class. ``__iter__``
        takes only ``self``, and nothing in the module may bind ``iter`` or
        ``tuple``.
        """
        if fn.name != "__iter__" or not self._class_stack or self.container_builtins_rebound:
            return False
        args = fn.args
        if (
            len(args.args) != 1
            or args.posonlyargs
            or args.vararg
            or args.kwonlyargs
            or args.kwarg
        ):
            return False
        cls = self._class_stack[-1]
        if not any(stmt is fn for stmt in cls.body) or _function_has_own_yield(fn):
            return False
        if not any(
            resolve_type_label(base.value if isinstance(base, ast.Subscript) else base, self.bindings)
            in _CONTAINER_ABC_BASES
            for base in cls.bases
        ):
            return False
        fields = {
            stmt.target.id
            for stmt in cls.body
            if isinstance(stmt, ast.AnnAssign) and isinstance(stmt.target, ast.Name)
        }
        self_name = fn.args.args[0].arg
        if not (isinstance(value.func, ast.Name) and value.func.id == "iter"):
            return False
        if len(value.args) != 1 or value.keywords:
            return False
        arg = value.args[0]
        body = [
            stmt
            for stmt in fn.body
            if not (isinstance(stmt, ast.Expr) and isinstance(stmt.value, ast.Constant))
        ]
        if not (body and isinstance(body[-1], ast.Return) and body[-1].value is value):
            return False
        if isinstance(arg, ast.Name):
            if len(body) != 2:
                return False
            local = body[0]
            return (
                isinstance(local, ast.Assign)
                and len(local.targets) == 1
                and _is_name_target(local.targets[0], arg.id)
                and _is_field_tuple(local.value, self_name, fields)
            )
        return len(body) == 1 and (
            _is_declared_self_field(arg, self_name, fields)
            or _is_field_tuple(arg, self_name, fields)
        )

    def visit_Return(self, node: ast.Return) -> None:
        if self._fn_stack and node.value is not None:
            self._record_lazy_return_escape(node, owner=self._fn_stack[-1])
        self.generic_visit(node)

    def _record_lazy_return_escape(
        self,
        node: ast.Return,
        *,
        owner: ast.FunctionDef | ast.AsyncFunctionDef,
    ) -> None:
        value = node.value
        if value is None:
            return
        owner_label = owner.name
        owner_qualified = ".".join(self._scope_stack)
        if isinstance(value, ast.GeneratorExp):
            self._record("lazy_return_genexp", owner_label, node, owner=owner_qualified)
            return
        if isinstance(value, ast.Lambda):
            self._record("lazy_return_lambda", owner_label, node, owner=owner_qualified)
            return
        if isinstance(value, ast.Name) and self._nested_defs_by_owner:
            nested = self._nested_defs_by_owner[-1].get(value.id)
            if nested is not None and _nested_scope_has_raise(nested):
                self._record(
                    "lazy_return_delayed_failure_closure",
                    f"{owner_label}->{value.id}",
                    node,
                    owner=owner_qualified,
                )
                return
        if isinstance(value, ast.Call):
            short = _call_short_name(value.func)
            if short in {"map", "filter"}:
                self._record(
                    "lazy_return_map_filter",
                    f"{owner_label}->{short}",
                    node,
                    owner=owner_qualified,
                )
                return
            if short in {"iter", "zip", "reversed", "finditer"}:
                if short == "iter" and self._is_container_iter(owner, value):
                    return
                self._record(
                    "lazy_return_iterator",
                    f"{owner_label}->{short}",
                    node,
                    owner=owner_qualified,
                )


def scan_source(
    *,
    rel_path: str,
    module: str,
    text: str,
) -> tuple[list[PatternHit], PatternResidual | None]:
    source_lines = text.splitlines()
    try:
        tree = ast.parse(text, filename=rel_path)
    except SyntaxError as exc:
        return [], PatternResidual(
            kind="parse_failure",
            module=module,
            detail=f"{type(exc).__name__}: {str(exc)[:240]}",
            path=rel_path,
        )

    bindings = build_binding_map(tree)
    visitor = _PatternVisitor(
        rel_path=rel_path,
        module=module,
        source_lines=source_lines,
        bindings=bindings,
        container_builtins_rebound=module_binds_any(tree, _CONTAINER_ITER_BUILTINS),
    )
    visitor.visit(tree)
    # Exact duplicates share the structural identity and are accounted for by
    # ``site_multiplicities``; every hit already carries its structural
    # fingerprint.
    return visitor.hits, None


def _semantic_modules(repo_root: Path) -> dict[str, Path]:
    _ensure_repo_import_path(repo_root)
    from scripts.inventory_python_profile_assignment import build_profile_assignment_report

    src_root = repo_root / "src"
    report = build_profile_assignment_report(repo_root)
    assignments = report.get("assignments")
    if not isinstance(assignments, list):
        raise TypeError("profile assignment report missing assignments list")

    semantic_modules = {
        str(row["module"])
        for raw in assignments
        if (row := _as_str_object_mapping(raw)) is not None
        and row.get("primary_profile") == "semantic"
    }

    selected: dict[str, Path] = {}
    for rel_root in SCAN_ROOTS:
        root = repo_root / rel_root
        if not root.exists():
            continue
        for path in sorted(root.rglob("*.py")):
            module = _path_to_module(path, src_root)
            if module not in semantic_modules:
                continue
            selected[module] = path
    return selected


def build_exc_lazy_async_report(repo_root: Path | None = None) -> dict[str, object]:
    root = (repo_root or _REPO_ROOT).resolve()
    modules = _semantic_modules(root)

    hits: list[PatternHit] = []
    residuals: list[PatternResidual] = []

    for module, path in sorted(modules.items()):
        rel = str(path.relative_to(root))
        file_hits, parse_residual = scan_source(
            rel_path=rel,
            module=module,
            text=path.read_text(encoding="utf-8"),
        )
        hits.extend(file_hits)
        if parse_residual is not None:
            residuals.append(parse_residual)

    unknown = [hit for hit in hits if hit.kind not in KNOWN_KINDS]
    for hit in unknown:
        residuals.append(
            PatternResidual(
                kind="unknown_kind",
                module=hit.module,
                detail=hit.site_key,
                path=hit.path,
            )
        )

    kind_counts = Counter(hit.kind for hit in hits)
    module_counts = Counter(hit.path for hit in hits)

    return {
        "schema_id": SCHEMA_ID,
        "schema_version": SCHEMA_VERSION,
        "scan_roots": list(SCAN_ROOTS),
        "semantic_module_count": len(modules),
        "hit_count": len(hits),
        "kind_counts": dict(sorted(kind_counts.items())),
        "module_hit_counts": dict(sorted(module_counts.items())),
        "hits": [asdict(hit) for hit in sorted(hits, key=lambda h: h.site_key)],
        "residuals": [asdict(item) for item in sorted(
            residuals, key=lambda item: (item.kind, item.module, item.detail)
        )],
    }


def hard_zero_residuals(report: dict[str, object]) -> list[dict[str, Any]]:
    rows = report.get("residuals")
    if not isinstance(rows, list):
        return []
    out: list[dict[str, Any]] = []
    for raw in rows:
        row = _as_str_object_mapping(raw)
        if row is not None and str(row.get("kind", "")) in _HARD_ZERO_RESIDUAL_KINDS:
            out.append(row)
    return out


def hard_zero_hits(report: dict[str, object]) -> list[dict[str, Any]]:
    hits = report.get("hits")
    if not isinstance(hits, list):
        return []
    out: list[dict[str, Any]] = []
    for raw in hits:
        row = _as_str_object_mapping(raw)
        if row is not None and str(row.get("kind", "")) in _HARD_ZERO_HIT_KINDS:
            out.append(row)
    return out


def bankable_site_keys(report: dict[str, object]) -> set[str]:
    hits = report.get("hits")
    if not isinstance(hits, list):
        return set()
    keys: set[str] = set()
    for raw in hits:
        row = _as_str_object_mapping(raw)
        if row is None:
            continue
        kind = str(row.get("kind", ""))
        if kind not in BANKABLE_KINDS:
            continue
        path = str(row.get("path", ""))
        owner = str(row.get("owner", "<module>"))
        label = str(row.get("label", ""))
        key = f"{path}:{owner}:{kind}:{label}"
        structural_fingerprint = str(row.get("structural_fingerprint", ""))
        identity_fingerprint = str(row.get("identity_fingerprint", ""))
        key += f":ast={structural_fingerprint or identity_fingerprint}"
        keys.add(key)
    return keys


def site_multiplicities(report: dict[str, object]) -> dict[str, int]:
    """Count exact duplicate hits under their stable site identity."""

    hits = report.get("hits")
    if not isinstance(hits, list):
        return {}
    counts: Counter[str] = Counter()
    for raw in hits:
        row = _as_str_object_mapping(raw)
        if row is None:
            continue
        kind = str(row.get("kind", ""))
        if kind not in BANKABLE_KINDS:
            continue
        path = str(row.get("path", ""))
        owner = str(row.get("owner", "<module>"))
        label = str(row.get("label", ""))
        key = f"{path}:{owner}:{kind}:{label}"
        structural_fingerprint = str(row.get("structural_fingerprint", ""))
        identity_fingerprint = str(row.get("identity_fingerprint", ""))
        key += f":ast={structural_fingerprint or identity_fingerprint}"
        counts[key] += 1
    return dict(sorted(counts.items()))


def load_baseline(path: Path) -> dict[str, object]:
    payload = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(payload, dict):
        raise TypeError(f"baseline must be an object: {path}")
    if payload.get("schema_id") != SCHEMA_ID:
        raise ValueError(f"baseline schema_id must be exactly {SCHEMA_ID!r}")
    if payload.get("schema_version") != SCHEMA_VERSION:
        raise ValueError(
            f"baseline schema_version must be exactly {SCHEMA_VERSION}"
        )
    return payload


def baseline_banked_keys(baseline: dict[str, object]) -> set[str]:
    raw = baseline.get("banked_sites")
    if raw is None:
        return set()
    if isinstance(raw, dict):
        return {str(key) for key in raw}
    if isinstance(raw, list):
        return {str(item) for item in raw}
    raise TypeError("baseline['banked_sites'] must be a list or object")


def evaluate_against_baseline(
    report: dict[str, object],
    baseline: dict[str, object],
) -> list[str]:
    violations: list[str] = []
    for row in hard_zero_residuals(report):
        violations.append(
            f"HARD {row.get('kind')}: {row.get('module')} {row.get('detail')}"
        )
    for row in hard_zero_hits(report):
        path = row.get("path", "")
        line = row.get("line", "")
        kind = row.get("kind", "")
        label = row.get("label", "")
        violations.append(f"HARD-ZERO {kind}: {path}:{line}:{kind}:{label}")
    raw_banked = baseline.get("banked_sites")
    if isinstance(raw_banked, list):
        banked_items = [str(item) for item in raw_banked]
        if len(set(banked_items)) != len(banked_items):
            violations.append(
                "baseline banked_sites contains duplicate identities; use "
                "banked_site_multiplicities for explicit occurrence accounting"
            )
    banked = baseline_banked_keys(baseline)
    current = bankable_site_keys(report)
    for key in sorted(current - banked):
        violations.append(f"NEW bankable site: {key}")
    for key in sorted(banked - current):
        violations.append(f"STALE banked site (shrink baseline): {key}")
    expected_raw = baseline.get("banked_site_multiplicities")
    if expected_raw is None:
        # v2 baselines had one list entry per identity.  Treat each old entry
        # as one occurrence while rejecting any newly discovered duplicate.
        expected = {key: 1 for key in banked}
    elif not isinstance(expected_raw, dict):
        violations.append("baseline banked_site_multiplicities must be a dict")
        expected = {}
    else:
        expected = {}
        for raw_key, raw_count in expected_raw.items():
            key = str(raw_key)
            if isinstance(raw_count, bool) or not isinstance(raw_count, int):
                violations.append(
                    "baseline banked_site_multiplicities values must be "
                    f"positive integers: {key}"
                )
                continue
            if raw_count <= 0:
                violations.append(
                    "baseline banked_site_multiplicities values must be "
                    f"positive integers: {key}"
                )
                continue
            expected[key] = raw_count
        if set(expected) != banked:
            violations.append(
                "baseline banked_site_multiplicities must exactly cover "
                f"banked_sites (missing={sorted(banked - set(expected))}, "
                f"extra={sorted(set(expected) - banked)})"
            )
    current_multiplicities = site_multiplicities(report)
    for key in sorted(banked):
        observed = current_multiplicities.get(key, 0)
        expected_count = expected.get(key, 1)
        if observed != expected_count:
            violations.append(
                "Banked exc/lazy/async identity multiplicity mismatch: "
                f"{key}: expected {expected_count}, observed {observed}"
            )
    return violations


def assert_exc_lazy_async_gate(
    repo_root: Path | None = None,
    *,
    baseline_path: Path | None = None,
) -> dict[str, object]:
    root = (repo_root or _REPO_ROOT).resolve()
    report = build_exc_lazy_async_report(root)
    path = baseline_path or (root / BASELINE_PATH)
    if not path.exists():
        hard_residuals = hard_zero_residuals(report)
        hard_hits = hard_zero_hits(report)
        unbanked = bankable_site_keys(report)
        if hard_residuals or hard_hits or unbanked:
            raise ExcLazyAsyncError(
                "Missing exc/lazy/async baseline at "
                f"{path}; hard_residuals={len(hard_residuals)} "
                f"hard_hits={len(hard_hits)} unbanked={len(unbanked)}"
            )
        return report
    baseline = load_baseline(path)
    violations = evaluate_against_baseline(report, baseline)
    if violations:
        sample = "\n".join(f"  {item}" for item in violations[:40])
        extra = ""
        if len(violations) > 40:
            extra = f"\n  ... and {len(violations) - 40} more"
        raise ExcLazyAsyncError(
            "Semantic exception/lazy/async gate failed:\n" + sample + extra
        )
    return report


def _default_site_note(site_key: str) -> str:
    if ":exc_broad_handler:" in site_key:
        if "compile_metadata_default" in site_key:
            return (
                "Fail-loud metadata diagnostic owner; broad handler converts to "
                "typed compile metadata failure — replace with narrow types."
            )
        if "promotion_chain_carriers" in site_key:
            return (
                "Carrier reconstruction boundary: broad handler becomes typed "
                "CARRIER_FIELD_INVALID — narrow to exact constructor failures."
            )
        if "assessment_bundle" in site_key:
            return (
                "Census completeness owner: broad handler emits typed "
                "Unresolved(CENSUS_INCOMPLETE) — keep witness visible."
            )
        return (
            "Banked PY-401 broad handler; replace with exact leaf exception or "
            "typed domain outcome at the owning boundary."
        )
    if ":exc_production_assert:" in site_key:
        return (
            "Banked PY-402 production assert; replace with explicit validation, "
            "typed residual, or invariant exception (behavior must match python -O)."
        )
    if ":lazy_public_generator:" in site_key:
        return (
            "Banked PY-204 public generator API; materialize complete population "
            "or return a typed streaming artifact with owned protocol."
        )
    if ":lazy_private_generator:" in site_key:
        return (
            "Banked PY-205 private generator; verify immediate complete consumption "
            "by owner with terminal disposition for every yielded member."
        )
    if ":lazy_return_iterator:" in site_key:
        return (
            "Banked PY-204 iterator escape on return; materialize the complete "
            "population before the semantic waist, or confine streaming to an "
            "owned boundary protocol (return-escape rule)."
        )
    return (
        "Banked day-one semantic exception/lazy/async site; replace with typed "
        "boundary input or synchronous exact-value materialization."
    )


def baseline_payload(report: dict[str, object]) -> dict[str, object]:
    keys = sorted(bankable_site_keys(report))
    site_notes = {key: _default_site_note(key) for key in keys}
    return {
        "_doc": (
            "Shrink-only banked exception/lazy/async sites in semantic-profile "
            "core+substrate modules (PY-EXC-1 / PY-LAZY-1 / PY-ASYNC-1 day-one; return-escape "
            "curtain kinds). Identity is relative path + qualified lexical/structural "
            "owner + kind + label + structural fingerprint for every hit; "
            "exact duplicate declarations are accounted for by multiplicity; source "
            "line is diagnostic-only. Hard-zero kinds (parse_failure, unknown_kind, "
            "bare/broad except*, ExceptionGroup, finally control flow, async "
            "tokens, return genexp/map/filter/lambda/raise-bearing nested "
            "closure) are never banked. Regenerate with "
            "`uv run python -m scripts.inventory_semantic_exc_lazy_async "
            "--update-baseline` after paying down sites. Does not authorize "
            "replay or prove full effect-audit completeness."
        ),
        "schema_id": SCHEMA_ID,
        "schema_version": SCHEMA_VERSION,
        "scan_roots": list(SCAN_ROOTS),
        "banked_sites": keys,
        "banked_site_multiplicities": {
            key: site_multiplicities(report).get(key, 0) for key in keys
        },
        "site_notes": site_notes,
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, default=_REPO_ROOT)
    parser.add_argument("--out", type=Path, default=None)
    parser.add_argument("--gate", action="store_true")
    parser.add_argument("--baseline", type=Path, default=None)
    parser.add_argument("--update-baseline", action="store_true")
    parser.add_argument("--json", action="store_true", dest="json_output")
    args = parser.parse_args(argv)

    root = args.root.resolve()
    report = build_exc_lazy_async_report(root)
    baseline_path = args.baseline or (root / BASELINE_PATH)

    if args.update_baseline:
        if hard_zero_residuals(report) or hard_zero_hits(report):
            print(
                "Refusing to bank hard-zero residuals/hits: "
                f"residuals={hard_zero_residuals(report)} "
                f"hits={hard_zero_hits(report)[:5]}",
                file=sys.stderr,
            )
            return 1
        payload = baseline_payload(report)
        baseline_path.parent.mkdir(parents=True, exist_ok=True)
        baseline_path.write_text(
            json.dumps(payload, indent=2, sort_keys=True) + "\n",
            encoding="utf-8",
        )
        print(
            f"wrote {baseline_path} (banked={len(_require_sized_list(payload, 'banked_sites'))}, "
            f"kinds={report['kind_counts']})"
        )
        return 0

    if args.out is not None:
        args.out.parent.mkdir(parents=True, exist_ok=True)
        args.out.write_text(
            json.dumps(report, indent=2, sort_keys=True) + "\n",
            encoding="utf-8",
        )

    if args.gate:
        try:
            assert_exc_lazy_async_gate(root, baseline_path=baseline_path)
        except ExcLazyAsyncError as exc:
            print(str(exc), file=sys.stderr)
            return 1
        if args.json_output:
            print(json.dumps({"status": "clear", "kind_counts": report["kind_counts"]}))
        else:
            print(
                "semantic exc/lazy/async gate clear: "
                f"modules={report['semantic_module_count']} "
                f"hits={report['hit_count']} kinds={report['kind_counts']}"
            )
        return 0

    if args.json_output or args.out is None:
        summary = {
            "schema_id": report["schema_id"],
            "schema_version": report["schema_version"],
            "semantic_module_count": report["semantic_module_count"],
            "hit_count": report["hit_count"],
            "kind_counts": report["kind_counts"],
            "hard_zero_hit_count": len(hard_zero_hits(report)),
            "residual_counts": dict(
                Counter(
                    str(row.get("kind", ""))
                    for row in _require_object_list(report.get("residuals", []))
                    if isinstance(row, dict)
                )
            ),
        }
        print(json.dumps(summary, indent=2, sort_keys=True, default=dict))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
