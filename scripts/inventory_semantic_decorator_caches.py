#!/usr/bin/env python3
"""Semantic-profile decorator-cache inventory (PY-320).

Scans ``src/lawvm/core`` and ``src/lawvm/substrate`` for ``@lru_cache``,
``@cache``, and ``@cached_property`` on functions (also under a ``from functools
import ... as`` alias or a module-level alias binding such as ``memo =
lru_cache`` / ``c = functools.cache``, chained), and for the call form
``functools.lru_cache(...)(f)`` / ``functools.cache(f)``. A decorator cache is
allowed only as a *bounded pure scalar memo* (PY-320); every other decorator
cache, including every call-form wrapper, is a violation and
``cached_property`` is hard zero. The gate fails on every non-conforming site,
naming the site and each unmet predicate clause. Evidence only — does not
authorize replay.

Detection limits. A zero count means no hit of the shapes above, not that no
decorator cache exists. Not detected: a cache decorator on a class; an alias
bound inside a function or imported from another module; caches other than
``functools`` (``cachetools``, custom memoizing decorators). ``cache_clear`` /
``cache_info`` use is matched by function name (attribute access or
``getattr`` with a literal name), so access through an alias of the cached
function or a non-literal ``getattr`` is not seen.
"""

import argparse
import ast
import builtins
import json
import re
import sys
from collections import Counter
from collections.abc import Callable
from dataclasses import asdict, dataclass
from pathlib import Path

_REPO_ROOT = Path(__file__).resolve().parents[1]

SCHEMA_ID = "lawvm.semantic_decorator_caches"
# ``--json`` report version 5: ``gate_failures`` names every hard-zero residual
# and every site failing the bounded pure scalar memo predicate.
SCHEMA_VERSION = 5

SCAN_ROOTS = (
    Path("src/lawvm/core"),
    Path("src/lawvm/substrate"),
)
# Production code whose ``cache_clear``/``cache_info`` access disqualifies a memo.
PRODUCTION_ROOT = Path("src/lawvm")

CACHE_DECORATOR_NAMES = frozenset({"lru_cache", "cache", "cached_property"})
_HARD_ZERO_RESIDUAL_KINDS = frozenset({"parse_failure", "unknown_kind"})

_ENUM_BASES = frozenset({"Enum", "StrEnum", "IntEnum", "Flag", "IntFlag"})
# Builtins a memo body may call: value constructors, pure functions and
# exception classes. I/O, reflection, dynamic evaluation, identity and hashing
# are excluded.
_PURE_BUILTINS = frozenset(
    {
        "abs", "all", "any", "ascii", "bin", "bool", "bytes", "callable", "chr",
        "complex", "dict", "divmod", "enumerate", "filter", "float", "format",
        "frozenset", "hex", "int", "isinstance", "issubclass", "iter", "len",
        "list", "map", "max", "min", "next", "oct", "ord", "pow", "range",
        "repr", "reversed", "round", "set", "slice", "sorted", "str", "sum",
        "tuple", "zip",
    }
) | frozenset(
    name
    for name, value in vars(builtins).items()
    if isinstance(value, type) and issubclass(value, BaseException)
)
# Public method names of the scalar receivers a memo may call; none mutates.
_SCALAR_METHODS = frozenset(
    name
    for receiver in (str, bytes, re.Pattern, re.Match)
    for name in dir(receiver)
    if not name.startswith("_")
)
_RE_FUNCTIONS = frozenset({"compile", "escape"})
_CACHE_CONTROL_ATTRS = frozenset({"cache_clear", "cache_info"})
_MAX_RESOLUTION_DEPTH = 16

_FunctionNode = ast.FunctionDef | ast.AsyncFunctionDef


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
    # Unmet clauses of the bounded pure scalar memo predicate; empty means the
    # site conforms.
    violations: tuple[str, ...] = ()
    snippet: str = ""
    # Qualified lexical owner of the decorated declaration.  ``<module>`` is
    # the explicit owner for a module-level function.
    owner: str = "<module>"

    @property
    def site(self) -> str:
        return f"{self.path}:{self.line} {self.owner}:{self.label} @{self.kind}"

    @property
    def is_bounded_pure_scalar_memo(self) -> bool:
        return not self.violations


@dataclass(frozen=True, slots=True)
class DecoratorCacheResidual:
    kind: str
    module: str
    detail: str
    path: str = ""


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


def _cache_kind(func: ast.expr, ctx: "_ModuleContext", *, require_functools: bool) -> str | None:
    """The ``functools`` cache that ``func`` names, resolving import aliases.

    Without ``require_functools`` a bare ``cache``/``lru_cache``/
    ``cached_property`` name or attribute also counts, whatever its origin.
    """

    if isinstance(func, ast.Name):
        if func.id in ctx.cache_aliases:
            return ctx.cache_aliases[func.id]
        source = ctx.imported_names.get(func.id)
        if source is not None and source[0] == "functools" and source[1] in CACHE_DECORATOR_NAMES:
            return source[1]
        if not require_functools and func.id in CACHE_DECORATOR_NAMES:
            return func.id
        return None
    if isinstance(func, ast.Attribute) and func.attr in CACHE_DECORATOR_NAMES:
        if not require_functools or (
            isinstance(func.value, ast.Name) and func.value.id in ctx.imported_modules
        ):
            return func.attr
    return None


def _call_kw_constant(call: ast.Call, name: str) -> object | None:
    for kw in call.keywords:
        if kw.arg == name and isinstance(kw.value, ast.Constant):
            return kw.value.value
    return None


# ---------------------------------------------------------------------------
# Bounded pure scalar memo predicate (PY-320)
# ---------------------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class _ModuleContext:
    """Module-level bindings the memo predicate resolves names against."""

    name: str
    functions: dict[str, _FunctionNode]
    classes: dict[str, ast.ClassDef]
    aliases: dict[str, ast.expr]
    imported_names: dict[str, tuple[str, str]]
    imported_modules: frozenset[str]
    constants: frozenset[str]
    # Module-level ``name = <functools cache>`` bindings (``memo = lru_cache``,
    # ``c = functools.cache``), chained aliases included.
    cache_aliases: dict[str, str]


def _is_constant_value(node: ast.expr, constants: set[str]) -> bool:
    """Immutable module-level value: literal, tuple, ``re`` flag, immutable constructor."""

    if isinstance(node, ast.Constant):
        return True
    if isinstance(node, ast.Name):
        return node.id in constants
    if isinstance(node, ast.Attribute):
        return isinstance(node.value, ast.Name) and node.value.id == "re"
    if isinstance(node, ast.Tuple):
        return all(_is_constant_value(elt, constants) for elt in node.elts)
    if isinstance(node, ast.UnaryOp):
        return _is_constant_value(node.operand, constants)
    if isinstance(node, ast.BinOp):
        return _is_constant_value(node.left, constants) and _is_constant_value(
            node.right, constants
        )
    if isinstance(node, ast.Call):
        func = node.func
        is_re_compile = (
            isinstance(func, ast.Attribute)
            and isinstance(func.value, ast.Name)
            and func.value.id == "re"
            and func.attr == "compile"
        )
        is_immutable_ctor = isinstance(func, ast.Name) and func.id in {"frozenset", "tuple"}
        if not (is_re_compile or is_immutable_ctor):
            return False
        for value in (*node.args, *(kw.value for kw in node.keywords)):
            elements = (
                value.elts if isinstance(value, (ast.Set, ast.List, ast.Tuple)) else [value]
            )
            if not all(_is_constant_value(elt, constants) for elt in elements):
                return False
        return True
    return False


def _module_context(name: str, tree: ast.Module) -> _ModuleContext:
    functions: dict[str, _FunctionNode] = {}
    classes: dict[str, ast.ClassDef] = {}
    aliases: dict[str, ast.expr] = {}
    imported_names: dict[str, tuple[str, str]] = {}
    imported_modules: set[str] = set()
    binding_counts: Counter[str] = Counter()
    candidates: list[tuple[str, ast.expr]] = []
    for stmt in tree.body:
        if isinstance(stmt, (ast.FunctionDef, ast.AsyncFunctionDef)):
            functions[stmt.name] = stmt
            binding_counts[stmt.name] += 1
        elif isinstance(stmt, ast.ClassDef):
            classes[stmt.name] = stmt
            binding_counts[stmt.name] += 1
        elif isinstance(stmt, ast.TypeAlias):
            aliases[stmt.name.id] = stmt.value
            binding_counts[stmt.name.id] += 1
        elif isinstance(stmt, ast.ImportFrom) and stmt.module and stmt.level == 0:
            for alias in stmt.names:
                local = alias.asname or alias.name
                imported_names[local] = (stmt.module, alias.name)
                binding_counts[local] += 1
        elif isinstance(stmt, ast.Import):
            for alias in stmt.names:
                local = alias.asname or alias.name.split(".")[0]
                imported_modules.add(local)
                binding_counts[local] += 1
        elif isinstance(stmt, ast.AnnAssign) and isinstance(stmt.target, ast.Name):
            target = stmt.target.id
            binding_counts[target] += 1
            if stmt.value is None:
                continue
            if ast.unparse(stmt.annotation).endswith("TypeAlias"):
                aliases[target] = stmt.value
            else:
                candidates.append((target, stmt.value))
        elif isinstance(stmt, ast.Assign):
            for target_node in stmt.targets:
                for node in ast.walk(target_node):
                    if isinstance(node, ast.Name):
                        binding_counts[node.id] += 1
            if len(stmt.targets) == 1 and isinstance(stmt.targets[0], ast.Name):
                target = stmt.targets[0].id
                if isinstance(stmt.value, ast.Subscript) or (
                    isinstance(stmt.value, ast.BinOp)
                    and isinstance(stmt.value.op, ast.BitOr)
                ):
                    aliases[target] = stmt.value
                candidates.append((target, stmt.value))
    declared_global = {
        name
        for node in ast.walk(tree)
        if isinstance(node, ast.Global)
        for name in node.names
    }
    cache_aliases: dict[str, str] = {}
    for target, value in candidates:
        kind: str | None = None
        if isinstance(value, ast.Name):
            source = imported_names.get(value.id)
            if value.id in cache_aliases:
                kind = cache_aliases[value.id]
            elif source is not None and source[0] == "functools":
                kind = source[1] if source[1] in CACHE_DECORATOR_NAMES else None
            elif value.id in CACHE_DECORATOR_NAMES:
                kind = value.id
        elif isinstance(value, ast.Attribute) and value.attr in CACHE_DECORATOR_NAMES:
            kind = value.attr
        if kind is not None:
            cache_aliases[target] = kind
    constants: set[str] = set()
    for target, value in candidates:
        if (
            binding_counts[target] == 1
            and target not in declared_global
            and _is_constant_value(value, constants)
        ):
            constants.add(target)
    return _ModuleContext(
        name=name,
        functions=functions,
        classes=classes,
        aliases=aliases,
        imported_names=imported_names,
        imported_modules=frozenset(imported_modules),
        constants=frozenset(constants),
        cache_aliases=cache_aliases,
    )


class _ModuleIndex:
    """Lazily parsed module contexts for cross-module alias/class resolution."""

    def __init__(self, load_module: Callable[[str], str | None] | None) -> None:
        self._load_module = load_module
        self._contexts: dict[str, _ModuleContext | None] = {}

    def add(self, context: _ModuleContext) -> None:
        self._contexts[context.name] = context

    def get(self, module: str) -> _ModuleContext | None:
        if module not in self._contexts:
            text = self._load_module(module) if self._load_module is not None else None
            context: _ModuleContext | None = None
            if text is not None:
                try:
                    context = _module_context(module, ast.parse(text))
                except SyntaxError:
                    context = None
            self._contexts[module] = context
        return self._contexts[module]


def _resolve_type(
    expr: ast.expr, ctx: _ModuleContext, index: _ModuleIndex, depth: int = 0
) -> tuple[ast.expr, _ModuleContext]:
    """Follow module-level type aliases (local and imported) to their definition."""

    if depth > _MAX_RESOLUTION_DEPTH:
        return expr, ctx
    if isinstance(expr, ast.Constant) and isinstance(expr.value, str):
        try:
            parsed = ast.parse(expr.value, mode="eval").body
        except SyntaxError:
            return expr, ctx
        return _resolve_type(parsed, ctx, index, depth + 1)
    if not isinstance(expr, ast.Name):
        return expr, ctx
    if expr.id in ctx.aliases:
        return _resolve_type(ctx.aliases[expr.id], ctx, index, depth + 1)
    if expr.id in ctx.imported_names:
        module, original = ctx.imported_names[expr.id]
        target = index.get(module)
        if target is not None and (
            original in target.aliases
            or original in target.classes
            or original in target.imported_names
        ):
            return _resolve_type(ast.Name(id=original), target, index, depth + 1)
    return expr, ctx


def _class_bases(node: ast.ClassDef) -> set[str]:
    names: set[str] = set()
    for base in node.bases:
        if isinstance(base, ast.Name):
            names.add(base.id)
        elif isinstance(base, ast.Attribute):
            names.add(base.attr)
    return names


def _dataclass_flags(node: ast.ClassDef) -> dict[str, object] | None:
    """Return the literal keyword flags of a ``@dataclass`` decorator, if any."""

    for dec in node.decorator_list:
        name, call = _decorator_name(dec)
        if name != "dataclass":
            continue
        if call is None:
            return {}
        return {
            kw.arg: kw.value.value
            for kw in call.keywords
            if kw.arg is not None and isinstance(kw.value, ast.Constant)
        }
    return None


def _tuple_elements(expr: ast.Subscript) -> list[ast.expr]:
    if not (isinstance(expr.value, ast.Name) and expr.value.id == "tuple"):
        return []
    if isinstance(expr.slice, ast.Tuple):
        return list(expr.slice.elts)
    return [expr.slice]


def _is_ellipsis(expr: ast.expr) -> bool:
    return isinstance(expr, ast.Constant) and expr.value is Ellipsis


def _param_type(
    expr: ast.expr, ctx: _ModuleContext, index: _ModuleIndex
) -> tuple[bool, bool]:
    """Return ``(allowed, int_bearing)`` for a memo parameter annotation."""

    resolved, rctx = _resolve_type(expr, ctx, index)
    if isinstance(resolved, ast.Name):
        if resolved.id in {"str", "bytes"}:
            return True, False
        if resolved.id == "int":
            return True, True
        cls = rctx.classes.get(resolved.id)
        return cls is not None and bool(_class_bases(cls) & _ENUM_BASES), False
    if isinstance(resolved, ast.BinOp) and isinstance(resolved.op, ast.BitOr):
        sides = (resolved.left, resolved.right)
        has_none = any(isinstance(s, ast.Constant) and s.value is None for s in sides)
        has_str = any(isinstance(s, ast.Name) and s.id == "str" for s in sides)
        return has_none and has_str, False
    if isinstance(resolved, ast.Subscript):
        elements = _tuple_elements(resolved)
        if len(elements) == 2 and _is_ellipsis(elements[1]):
            elements = elements[:1]
        if not elements or any(_is_ellipsis(elt) for elt in elements):
            return False, False
        shapes = {ast.dump(_resolve_type(elt, rctx, index)[0]) for elt in elements}
        if len(shapes) != 1:
            return False, False
        return _param_type(elements[0], rctx, index)
    return False, False


def _is_pattern_str(expr: ast.expr) -> bool:
    return (
        isinstance(expr, ast.Subscript)
        and isinstance(expr.value, ast.Attribute)
        and isinstance(expr.value.value, ast.Name)
        and expr.value.value.id == "re"
        and expr.value.attr == "Pattern"
        and isinstance(expr.slice, ast.Name)
        and expr.slice.id == "str"
    )


def _return_type(
    expr: ast.expr, ctx: _ModuleContext, index: _ModuleIndex, depth: int = 0
) -> bool:
    """Clause (2): scalar key type, ``re.Pattern[str]``, or a record/tuple of them."""

    if depth > _MAX_RESOLUTION_DEPTH:
        return False
    if _param_type(expr, ctx, index)[0] or _is_pattern_str(expr):
        return True
    resolved, rctx = _resolve_type(expr, ctx, index)
    if isinstance(resolved, ast.Subscript):
        elements = _tuple_elements(resolved)
        return bool(elements) and all(
            _is_ellipsis(elt) or _return_type(elt, rctx, index, depth + 1)
            for elt in elements
        )
    if isinstance(resolved, ast.Name) and resolved.id in rctx.classes:
        cls = rctx.classes[resolved.id]
        flags = _dataclass_flags(cls)
        is_record = "NamedTuple" in _class_bases(cls) or (
            flags is not None
            and flags.get("frozen") is True
            and flags.get("slots") is True
        )
        fields = [
            stmt.annotation
            for stmt in cls.body
            if isinstance(stmt, ast.AnnAssign)
            and not ast.unparse(stmt.annotation).startswith(("ClassVar", "typing.ClassVar"))
        ]
        return is_record and all(
            _return_type(ann, rctx, index, depth + 1) for ann in fields
        )
    return False


def _return_constructors(fn: _FunctionNode, ctx: _ModuleContext) -> frozenset[str]:
    if fn.returns is None:
        return frozenset()
    return frozenset(
        node.id
        for node in ast.walk(fn.returns)
        if isinstance(node, ast.Name)
        and (node.id in ctx.classes or node.id in ctx.imported_names)
    )


def _bound_names(fn: _FunctionNode) -> set[str]:
    names = {
        arg.arg for arg in (*fn.args.posonlyargs, *fn.args.args, *fn.args.kwonlyargs)
    }
    for node in ast.walk(fn):
        if isinstance(node, ast.Name) and isinstance(node.ctx, ast.Store):
            names.add(node.id)
        elif isinstance(node, ast.Lambda):
            names.update(arg.arg for arg in (*node.args.posonlyargs, *node.args.args))
        elif isinstance(node, ast.ExceptHandler) and node.name:
            names.add(node.name)
    return names


def _body_violations(
    fn: _FunctionNode, ctx: _ModuleContext, checking: set[str]
) -> list[str]:
    """Clause (3): read only parameters/constants, no stores, pure calls only."""

    checking.add(fn.name)
    local = _bound_names(fn)
    constructors = _return_constructors(fn, ctx)
    violations: list[str] = []
    for stmt in fn.body:
        for node in ast.walk(stmt):
            line = getattr(node, "lineno", fn.lineno)
            if isinstance(node, (ast.Global, ast.Nonlocal)):
                violations.append(f"{fn.name}: global/nonlocal at line {line}")
            elif isinstance(node, (ast.Attribute, ast.Subscript)) and isinstance(
                node.ctx, (ast.Store, ast.Del)
            ):
                violations.append(f"{fn.name}: attribute/subscript store at line {line}")
            elif isinstance(node, (ast.Yield, ast.YieldFrom, ast.Await)):
                violations.append(f"{fn.name}: yield/await at line {line}")
            elif isinstance(
                node,
                (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef, ast.Import, ast.ImportFrom),
            ):
                violations.append(f"{fn.name}: nested definition/import at line {line}")
            elif isinstance(node, ast.Name) and isinstance(node.ctx, ast.Load):
                name = node.id
                if name in local or name in ctx.constants or name in constructors:
                    continue
                if name in ctx.functions:
                    if name not in checking and _body_violations(
                        ctx.functions[name], ctx, checking
                    ):
                        violations.append(
                            f"{fn.name}: uses non-conforming same-module function {name!r}"
                        )
                    continue
                if name == "re" and "re" in ctx.imported_modules:
                    continue
                if (
                    name in _PURE_BUILTINS
                    and name not in ctx.classes
                    and name not in ctx.imported_names
                    and name not in ctx.imported_modules
                ):
                    continue
                violations.append(
                    f"{fn.name}: reads {name!r} (not a parameter, module constant or "
                    f"pure builtin) at line {line}"
                )
            elif isinstance(node, ast.Call):
                func = node.func
                if isinstance(func, ast.Name):
                    if func.id in local or func.id in ctx.constants:
                        violations.append(f"{fn.name}: calls local {func.id!r} at line {line}")
                elif isinstance(func, ast.Attribute):
                    if isinstance(func.value, ast.Name) and func.value.id == "re":
                        if func.attr not in _RE_FUNCTIONS:
                            violations.append(f"{fn.name}: calls re.{func.attr} at line {line}")
                    elif func.attr not in _SCALAR_METHODS:
                        violations.append(
                            f"{fn.name}: calls non-scalar method .{func.attr}() at line {line}"
                        )
                else:
                    violations.append(f"{fn.name}: dynamic call at line {line}")
    return violations


def _memo_violations(
    node: _FunctionNode,
    decorator: ast.AST,
    *,
    kind: str,
    owner: str,
    ctx: _ModuleContext,
    index: _ModuleIndex,
    cache_controlled: frozenset[str],
) -> tuple[str, ...]:
    """Return the unmet clauses of the bounded pure scalar memo predicate."""

    if kind == "cached_property":
        return ("cached_property is hard zero",)
    if kind != "lru_cache":
        return (f"functools.{kind} is forbidden; use lru_cache(maxsize=<int>)",)
    violations: list[str] = []
    if owner != "<module>":
        violations.append("not a module-level function (method or closure)")
    if isinstance(node, ast.AsyncFunctionDef):
        violations.append("async function")
    if len(node.decorator_list) != 1:
        violations.append("stacked decorators")
    typed: object = None
    if not isinstance(decorator, ast.Call):
        violations.append("bare lru_cache; maxsize must be a positive int literal")
    else:
        maxsize = _call_kw_constant(decorator, "maxsize")
        if decorator.args or type(maxsize) is not int or maxsize <= 0:
            violations.append("maxsize must be a positive int literal keyword")
        typed = _call_kw_constant(decorator, "typed")
        if any(
            kw.arg not in {"maxsize", "typed"} or not isinstance(kw.value, ast.Constant)
            for kw in decorator.keywords
        ):
            violations.append("lru_cache keywords must be literal maxsize/typed only")
    args = node.args
    if args.vararg is not None or args.kwarg is not None:
        violations.append("*args/**kwargs")
    for default in (*args.defaults, *args.kw_defaults):
        if default is not None and not _is_constant_value(default, set(ctx.constants)):
            violations.append(
                f"parameter default {ast.unparse(default)} is not a literal or module constant"
            )
    int_bearing = False
    for arg in (*args.posonlyargs, *args.args, *args.kwonlyargs):
        if arg.annotation is None:
            violations.append(f"parameter {arg.arg!r} is unannotated")
            continue
        allowed, intish = _param_type(arg.annotation, ctx, index)
        if not allowed:
            violations.append(
                f"parameter {arg.arg!r}: {ast.unparse(arg.annotation)} is not a scalar key type"
            )
        int_bearing = int_bearing or intish
    if int_bearing and typed is not True:
        violations.append("int-bearing key requires typed=True")
    if node.returns is None or not _return_type(node.returns, ctx, index):
        returns = ast.unparse(node.returns) if node.returns is not None else "<none>"
        violations.append(f"return {returns} is not a scalar/record return type")
    violations.extend(_body_violations(node, ctx, set()))
    if node.name in cache_controlled:
        violations.append("production code calls its cache_clear/cache_info")
    return tuple(violations)


def _cache_controlled_names(tree: ast.AST) -> set[str]:
    """Names whose ``cache_clear``/``cache_info`` is read, written or ``getattr``-ed."""

    names: set[str] = set()
    for node in ast.walk(tree):
        if (
            isinstance(node, ast.Call)
            and isinstance(node.func, ast.Name)
            and node.func.id == "getattr"
            and len(node.args) >= 2
            and isinstance(node.args[1], ast.Constant)
            and node.args[1].value in _CACHE_CONTROL_ATTRS
        ):
            base = node.args[0]
        elif isinstance(node, ast.Attribute) and node.attr in _CACHE_CONTROL_ATTRS:
            base = node.value
        else:
            continue
        if isinstance(base, ast.Name):
            names.add(base.id)
        elif isinstance(base, ast.Attribute):
            names.add(base.attr)
    return names


def scan_source(
    *,
    rel_path: str,
    module: str,
    text: str,
    load_module: Callable[[str], str | None] | None = None,
    cache_controlled: frozenset[str] = frozenset(),
    index: _ModuleIndex | None = None,
) -> tuple[list[DecoratorCacheHit], DecoratorCacheResidual | None]:
    """Scan one module.

    ``load_module`` returns another module's source for cross-module alias and
    class resolution; ``cache_controlled`` names functions whose
    ``cache_clear``/``cache_info`` production code touches elsewhere.
    """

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
    module_index = index if index is not None else _ModuleIndex(load_module)
    ctx = _module_context(module, tree)
    module_index.add(ctx)
    controlled = cache_controlled | frozenset(_cache_controlled_names(tree))
    decorators = {
        id(dec)
        for node in ast.walk(tree)
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef))
        for dec in node.decorator_list
    }

    wrapped_calls: set[int] = set()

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

        def visit_Call(self, node: ast.Call) -> None:
            # ``lru_cache(...)(f)`` is one site at the outer call; ``cache(f)``
            # is one site at its own call.
            factory = node.func if isinstance(node.func, ast.Call) else node
            kind = None
            if id(factory) not in decorators and id(node) not in wrapped_calls:
                kind = _cache_kind(factory.func, ctx, require_functools=True)
            if kind is not None:
                wrapped_calls.add(id(factory))
                wrapped = node.args[0] if node.args else None
                hits.append(
                    DecoratorCacheHit(
                        path=rel_path,
                        module=module,
                        line=node.lineno,
                        kind=kind,
                        label=wrapped.id if isinstance(wrapped, ast.Name) else "<call>",
                        maxsize=None,
                        typed=None,
                        params=(),
                        violations=(
                            "call-form cache wrapper; only the decorator form on a "
                            "module-level function is allowed",
                        ),
                        snippet=(ast.get_source_segment(text, node) or kind)[:200],
                        owner=".".join(self.scope) if self.scope else "<module>",
                    )
                )
            self.generic_visit(node)

        def _visit_function(self, node: _FunctionNode) -> None:
            owner = ".".join(self.scope) if self.scope else "<module>"
            for dec in node.decorator_list:
                call = dec if isinstance(dec, ast.Call) else None
                name = _cache_kind(
                    call.func if call is not None else dec, ctx, require_functools=False
                )
                if name is None:
                    continue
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
                params = tuple(
                    arg.arg
                    for arg in (*node.args.posonlyargs, *node.args.args, *node.args.kwonlyargs)
                    if arg.arg != "self"
                )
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
                        params=params,
                        violations=_memo_violations(
                            node,
                            dec,
                            kind=name,
                            owner=owner,
                            ctx=ctx,
                            index=module_index,
                            cache_controlled=controlled,
                        ),
                        snippet=snippet[:200],
                        owner=owner,
                    )
                )
            self.scope.append(node.name)
            self.generic_visit(node)
            self.scope.pop()

    Visitor().visit(tree)
    return hits, None


def _source_loader(src_root: Path) -> Callable[[str], str | None]:
    def load(module: str) -> str | None:
        base = src_root.joinpath(*module.split("."))
        for candidate in (base.with_suffix(".py"), base / "__init__.py"):
            if candidate.is_file():
                return candidate.read_text(encoding="utf-8")
        return None

    return load


def scan_tree(repo_root: Path) -> tuple[list[DecoratorCacheHit], list[DecoratorCacheResidual]]:
    hits: list[DecoratorCacheHit] = []
    residuals: list[DecoratorCacheResidual] = []
    src_root = repo_root / "src"
    controlled: set[str] = set()
    for path in sorted((repo_root / PRODUCTION_ROOT).rglob("*.py")):
        text = path.read_text(encoding="utf-8")
        if "cache_clear" not in text and "cache_info" not in text:
            continue
        try:
            controlled |= _cache_controlled_names(ast.parse(text))
        except SyntaxError as exc:
            residuals.append(
                DecoratorCacheResidual(
                    kind="parse_failure",
                    module=_path_to_module(path, src_root),
                    detail=str(exc),
                    path=path.relative_to(repo_root).as_posix(),
                )
            )
    index = _ModuleIndex(_source_loader(src_root))
    for root in SCAN_ROOTS:
        abs_root = repo_root / root
        if not abs_root.exists():
            continue
        for path in sorted(abs_root.rglob("*.py")):
            rel = path.relative_to(repo_root).as_posix()
            module = _path_to_module(path, src_root)
            text = path.read_text(encoding="utf-8")
            file_hits, residual = scan_source(
                rel_path=rel,
                module=module,
                text=text,
                cache_controlled=frozenset(controlled),
                index=index,
            )
            hits.extend(file_hits)
            if residual is not None:
                residuals.append(residual)
    return hits, residuals


def violating_hits(hits: list[DecoratorCacheHit]) -> list[DecoratorCacheHit]:
    """Sites failing the bounded pure scalar memo predicate."""

    return [h for h in hits if not h.is_bounded_pure_scalar_memo]


def memo_hits(hits: list[DecoratorCacheHit]) -> list[DecoratorCacheHit]:
    """Sites satisfying the bounded pure scalar memo predicate."""

    return [h for h in hits if h.is_bounded_pure_scalar_memo]


def hard_zero_residuals(residuals: list[DecoratorCacheResidual]) -> list[DecoratorCacheResidual]:
    return [r for r in residuals if r.kind in _HARD_ZERO_RESIDUAL_KINDS]


def gate_failures(
    hits: list[DecoratorCacheHit], residuals: list[DecoratorCacheResidual]
) -> list[str]:
    """One message per hard-zero residual and per non-conforming site.

    A site message names the site and every unmet clause of the bounded pure
    scalar memo predicate (``cached_property`` is one such clause).
    """

    failures = [
        f"{r.kind} {r.path}: {r.detail}" for r in hard_zero_residuals(residuals)
    ]
    failures.extend(
        f"{h.site} is not a bounded pure scalar memo (PY-320): "
        + "; ".join(h.violations)
        for h in violating_hits(hits)
    )
    return failures


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--json", action="store_true")
    args = parser.parse_args(argv)
    hits, residuals = scan_tree(_REPO_ROOT)
    failures = gate_failures(hits, residuals)
    if args.json:
        payload = {
            "schema_id": SCHEMA_ID,
            "schema_version": SCHEMA_VERSION,
            "hit_count": len(hits),
            "kind_counts": dict(sorted(Counter(h.kind for h in hits).items())),
            "hits": [asdict(h) for h in hits],
            "residuals": [asdict(r) for r in residuals],
            "gate_failures": failures,
        }
        json.dump(payload, sys.stdout, indent=2, sort_keys=True)
        sys.stdout.write("\n")
        return 1 if failures else 0
    print(
        f"hits={len(hits)} memos={len(memo_hits(hits))} "
        f"violations={len(violating_hits(hits))}"
    )
    for h in memo_hits(hits):
        print(f"  memo  {h.module}:{h.owner}:{h.label}")
    for failure in failures:
        print(f"  FAIL  {failure}")
    return 1 if failures else 0


if __name__ == "__main__":
    raise SystemExit(main())
