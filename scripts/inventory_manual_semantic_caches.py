#!/usr/bin/env python3
"""Manual semantic-profile cache census (PY-320).

Scans ``src/lawvm/core`` and ``src/lawvm/substrate`` for manual (non-decorator)
caches: module-global ``*_cache`` / ``*_memo`` bindings (any case, any value, at
module scope or under ``global``/``nonlocal``), function-local ones bound to a
mutable container, mutable parameter defaults (any name), and owner classes
(one site per class) named ``*Cache`` / ``*Memo`` or holding a cache-named
field, non-constant class attribute, or ``self`` attribute (assigned, or set
through ``object.__setattr__`` / ``setattr`` with a literal name).

Two categorical forms are allowed and not counted (PY-320):

- ``LOCAL_MEMO``: a function-local ``{}``/``dict()`` memo that never escapes
  its call (not returned, aliased, stored to an attribute, container or
  global, captured by a closure used other than by direct call, or passed to
  or through any call but a bare lowercase function name, or into a result
  stored to an attribute, container or global);
- ``PY320_SERVICE``: a non-frozen ``@dataclass(slots=True, eq=False)`` or
  ``__slots__`` owner class with a ``clear()`` that resets every cache
  attribute, no equality/hash/codec surface, whose instances are never a
  frozen-dataclass field or a module-scope binding.

Every other hit — module globals, mutable defaults, cache fields on frozen
carriers, escaping or rebound locals, non-conforming owners — fails the gate,
which names the site and each unmet clause. Evidence only — does not authorize
replay or prove cache-key completeness. Does not replace the decorator curtain
(``inventory_semantic_decorator_caches.py``).

Detection limits. A zero count means no hit of the shapes above, not that no
manual cache exists. Not detected: a differently named cache (including
closure-cell state, function attributes and a non-cache-named class
container); a local memo bound by walrus, ``for``/``with`` target or tuple
unpacking; a cache-named local bound to a call other than a known mutable
factory (read as a reference to existing storage); a value, iterator or live
view (``memo.items()``) read out of a memo and then escaping; what a helper
does with the memo it receives; dynamic access (``getattr``/``setattr`` with a
non-literal name, ``vars()``, ``__dict__``, ``globals()``); and a service
instance bound at module scope through a factory function rather than its
constructor or annotation. A same-named local in a nested function counts as a
rebinding (conservative).
"""

import argparse
import ast
import json
import re
import sys
from collections import Counter
from dataclasses import asdict, dataclass, replace
from pathlib import Path

_REPO_ROOT = Path(__file__).resolve().parents[1]

SCHEMA_ID = "lawvm.manual_semantic_caches"
# ``--json`` report version 5: ``gate_failures`` names every hard-zero residual
# and every hit matching no categorical allowance; class-owned caches are one
# site per owner class.
SCHEMA_VERSION = 5

SCAN_ROOTS = (
    Path("src/lawvm/core"),
    Path("src/lawvm/substrate"),
)
# Production code searched for frozen-field and module-scope service bindings.
PRODUCTION_ROOT = Path("src/lawvm")

# Detection is name-based: a binding or ``self`` attribute named ``*_cache`` /
# ``*_memo`` (any case) or a class named ``*Cache`` / ``*Memo``.
_CACHE_NAME_RE = re.compile(r"(^_?(CACHE|MEMO)$|_(cache|memo|CACHE|MEMO)$)")
_SERVICE_CLASS_RE = re.compile(r"(Cache|Memo)$")
_HARD_ZERO_RESIDUAL_KINDS = frozenset({"parse_failure", "unknown_kind"})
_FORBIDDEN_SERVICE_METHODS = frozenset({"__eq__", "__hash__"})
_CODEC_METHOD_RE = re.compile(r"^(to|from)_json")
_MUTABLE_FACTORIES = frozenset(
    {
        "dict",
        "list",
        "set",
        "OrderedDict",
        "defaultdict",
        "Counter",
        "deque",
        "WeakValueDictionary",
        "WeakKeyDictionary",
        "WeakSet",
    }
)
_MODULE_GLOBAL_VIOLATION = "module-global cache; no categorical allowance"
_MUTABLE_DEFAULT_VIOLATION = (
    "mutable parameter default persists across calls; no categorical allowance"
)
_SETATTR_NAMES = frozenset({"__setattr__", "setattr"})

_FunctionNode = ast.FunctionDef | ast.AsyncFunctionDef


@dataclass(frozen=True, slots=True)
class ManualCacheHit:
    path: str
    module: str
    line: int
    symbol: str
    scope: str  # module | service | local | default
    kind: str
    # Unmet clauses of the categorical allowance for this scope; empty means
    # the hit is a LOCAL_MEMO or PY320_SERVICE.
    violations: tuple[str, ...] = ()
    snippet: str = ""
    # Dotted lexical owner (for example ``Outer.Inner.method``).  A module
    # declaration uses ``<module>``; the path already supplies module identity.
    owner: str = "<module>"

    @property
    def site(self) -> str:
        return f"{self.path}:{self.line} {self.owner}:{self.symbol} ({self.scope})"

    @property
    def is_categorical(self) -> bool:
        return not self.violations


@dataclass(frozen=True, slots=True)
class ManualCacheResidual:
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


def _is_cache_symbol(name: str) -> bool:
    return bool(_CACHE_NAME_RE.search(name))


def _callee_name(node: ast.AST | None) -> str | None:
    if not isinstance(node, ast.Call):
        return None
    func = node.func
    if isinstance(func, ast.Name):
        return func.id
    if isinstance(func, ast.Attribute):
        return func.attr
    return None


def _default_factory(value: ast.AST | None) -> str | None:
    """Name of ``field(default_factory=<name>)``, if that is the value."""

    if _callee_name(value) not in {"field", "Field"} or not isinstance(value, ast.Call):
        return None
    for kw in value.keywords:
        if kw.arg == "default_factory":
            if isinstance(kw.value, ast.Name):
                return kw.value.id
            if isinstance(kw.value, ast.Attribute):
                return kw.value.attr
            return "<expr>"
    return None


def _is_service_type_name(name: str | None) -> bool:
    return name is not None and bool(_SERVICE_CLASS_RE.search(name))


def _value_is_mutable_cache(value: ast.AST | None) -> bool:
    """A mutable container, or a service instance, as the bound value."""

    if isinstance(value, (ast.Dict, ast.List, ast.Set)):
        return True
    for name in (_callee_name(value), _default_factory(value)):
        if name in _MUTABLE_FACTORIES or _is_service_type_name(name):
            return True
    return False


def _annotation_names(ann: ast.AST | None) -> set[str]:
    names: set[str] = set()
    if ann is None:
        return names
    for node in ast.walk(ann):
        if isinstance(node, ast.Name):
            names.add(node.id)
        elif isinstance(node, ast.Attribute):
            names.add(node.attr)
        elif isinstance(node, ast.Constant) and isinstance(node.value, str):
            try:
                names |= _annotation_names(ast.parse(node.value, mode="eval"))
            except SyntaxError:
                continue
    return names


def _is_known_service_value(ann: ast.AST | None, value: ast.AST | None) -> bool:
    return (
        any(_is_service_type_name(name) for name in _annotation_names(ann))
        or _is_service_type_name(_callee_name(value))
        or _is_service_type_name(_default_factory(value))
    )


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
    not change when blank lines/comments are inserted.
    """

    parts: list[str] = []
    for node in stack:
        if isinstance(node, (ast.ClassDef, ast.FunctionDef, ast.AsyncFunctionDef)):
            parts.append(node.name)
    if isinstance(current, (ast.ClassDef, ast.FunctionDef, ast.AsyncFunctionDef)):
        parts.append(current.name)
    return ".".join(parts) if parts else "<module>"


# ---------------------------------------------------------------------------
# LOCAL_MEMO
# ---------------------------------------------------------------------------


def _store_escape(stmt: ast.stmt, global_names: set[str]) -> str | None:
    """Why a statement storing a value lets it escape the call, if it does."""

    if not isinstance(stmt, (ast.Assign, ast.AnnAssign, ast.AugAssign)):
        return None
    targets = stmt.targets if isinstance(stmt, ast.Assign) else [stmt.target]
    for target in targets:
        for node in ast.walk(target):
            if isinstance(node, (ast.Attribute, ast.Subscript)):
                return "stored to an attribute or container"
            if isinstance(node, ast.Name) and node.id in global_names:
                return "stored to a global"
    return None


def _helper_call_escape(
    call: ast.Call, parents: dict[ast.AST, ast.AST], global_names: set[str]
) -> str | None:
    """Why passing the memo as an argument of ``call`` lets it escape, if it does.

    Every call receiving the memo, or that call's result through enclosing
    expressions, is a bare lowercase function name (not a method, constructor
    or computed callee), and the result is not stored to an attribute,
    container or global.  What the callee does with its parameter is not
    checked.
    """

    node: ast.AST = call
    receiver: ast.Call | None = call
    while True:
        if receiver is not None:
            func = receiver.func
            if isinstance(func, ast.Attribute):
                return f"passed to method {func.attr}()"
            if not isinstance(func, ast.Name):
                return "passed to a computed callee"
            if func.id.lstrip("_")[:1].isupper():
                return f"passed to constructor {func.id}()"
        parent = parents.get(node)
        if parent is None or isinstance(parent, ast.Lambda):
            return None
        if isinstance(parent, ast.stmt):
            break
        receiver = None
        if isinstance(parent, ast.keyword):
            parent = parents[parent]
            assert isinstance(parent, ast.Call)
            receiver = parent
        elif isinstance(parent, ast.Call) and parent.func is not node:
            receiver = parent
        node = parent
    reason = _store_escape(parent, global_names)
    return None if reason is None else f"passed to a helper whose result is {reason}"


def _memo_use_escape(
    node: ast.Name, parents: dict[ast.AST, ast.AST], global_names: set[str]
) -> str | None:
    """Why one load of the memo name lets the memo escape its call, if it does."""

    parent = parents.get(node)
    if isinstance(parent, ast.Subscript) and parent.value is node:
        return None
    if isinstance(parent, ast.Attribute) and parent.value is node:
        method_call = parents.get(parent)
        if isinstance(method_call, ast.Call) and method_call.func is parent:
            return None
        return f"bound method .{parent.attr} escapes"
    if isinstance(parent, ast.Compare):
        return None
    if isinstance(parent, ast.Call) and node in parent.args:
        return _helper_call_escape(parent, parents, global_names)
    if isinstance(parent, ast.keyword):
        call = parents[parent]
        assert isinstance(call, ast.Call)
        return _helper_call_escape(call, parents, global_names)
    if isinstance(parent, (ast.For, ast.AsyncFor, ast.comprehension)) and parent.iter is node:
        return None
    if isinstance(parent, (ast.If, ast.While, ast.IfExp)) and parent.test is node:
        return None
    if isinstance(parent, ast.UnaryOp) and isinstance(parent.op, ast.Not):
        return None
    if isinstance(parent, ast.Return):
        return "returned"
    if isinstance(parent, (ast.Assign, ast.AnnAssign, ast.AugAssign)):
        targets = parent.targets if isinstance(parent, ast.Assign) else [parent.target]
        if any(isinstance(t, (ast.Attribute, ast.Subscript)) for t in targets):
            return "stored to an attribute or container"
        return "aliased"
    return f"escapes as {type(parent).__name__}"


def _is_empty_memo(value: ast.AST | None) -> bool:
    """``{}`` or ``dict()``."""

    if isinstance(value, ast.Dict):
        return not value.keys
    return (
        isinstance(value, ast.Call)
        and _callee_name(value) == "dict"
        and not value.args
        and not value.keywords
    )


def _local_memo_violations(name: str, value: ast.AST | None, fn: _FunctionNode) -> list[str]:
    violations: list[str] = []
    if not _is_empty_memo(value):
        violations.append("not an empty {}/dict() memo")
    parents: dict[ast.AST, ast.AST] = {}
    for parent in ast.walk(fn):
        for child in ast.iter_child_nodes(parent):
            parents[child] = parent
    # Every other binding of the name must reset it to an empty memo.
    for node in ast.walk(fn):
        if not (isinstance(node, ast.Name) and node.id == name and isinstance(node.ctx, ast.Store)):
            continue
        stmt = parents.get(node)
        if isinstance(stmt, (ast.Assign, ast.AnnAssign)) and stmt.value is value:
            continue
        resets = (
            isinstance(stmt, ast.Assign) and stmt.targets == [node]
            or isinstance(stmt, ast.AnnAssign) and stmt.target is node
        ) and _is_empty_memo(stmt.value)
        if not resets:
            violations.append(f"rebound to a non-empty-memo value at line {node.lineno}")
    capturing: set[ast.AST] = set()
    global_names = {
        declared
        for node in ast.walk(fn)
        if isinstance(node, (ast.Global, ast.Nonlocal))
        for declared in node.names
    }
    for node in ast.walk(fn):
        if isinstance(node, (ast.Global, ast.Nonlocal)) and name in node.names:
            violations.append(f"declared global/nonlocal at line {node.lineno}")
        if not (isinstance(node, ast.Name) and node.id == name and isinstance(node.ctx, ast.Load)):
            continue
        reason = _memo_use_escape(node, parents, global_names)
        if reason is not None:
            violations.append(f"{reason} at line {node.lineno}")
        scope = parents.get(node)
        while scope is not None and scope is not fn:
            if isinstance(scope, (ast.FunctionDef, ast.AsyncFunctionDef, ast.Lambda)):
                capturing.add(scope)
            scope = parents.get(scope)
    for closure in capturing:
        if isinstance(closure, ast.Lambda):
            violations.append(f"captured by a lambda at line {closure.lineno}")
            continue
        assert isinstance(closure, (ast.FunctionDef, ast.AsyncFunctionDef))
        for node in ast.walk(fn):
            if not (
                isinstance(node, ast.Name)
                and node.id == closure.name
                and isinstance(node.ctx, ast.Load)
            ):
                continue
            parent = parents.get(node)
            if not (isinstance(parent, ast.Call) and parent.func is node):
                violations.append(
                    f"captured by closure {closure.name!r} that escapes at line {node.lineno}"
                )
    return sorted(set(violations))


# ---------------------------------------------------------------------------
# PY320_SERVICE
# ---------------------------------------------------------------------------


def _dataclass_flags(node: ast.ClassDef) -> dict[str, object] | None:
    for dec in node.decorator_list:
        target = dec.func if isinstance(dec, ast.Call) else dec
        name = (
            target.id
            if isinstance(target, ast.Name)
            else target.attr
            if isinstance(target, ast.Attribute)
            else None
        )
        if name != "dataclass":
            continue
        if not isinstance(dec, ast.Call):
            return {}
        return {
            kw.arg: kw.value.value
            for kw in dec.keywords
            if kw.arg is not None and isinstance(kw.value, ast.Constant)
        }
    return None


def _self_attr(node: ast.AST) -> str | None:
    if (
        isinstance(node, ast.Attribute)
        and isinstance(node.value, ast.Name)
        and node.value.id == "self"
    ):
        return node.attr
    return None


def _setattr_self_attr(node: ast.AST) -> tuple[str, ast.expr] | None:
    """``(name, value)`` of ``object.__setattr__(self, "<name>", value)`` / ``setattr(...)``."""

    if not (isinstance(node, ast.Call) and _callee_name(node) in _SETATTR_NAMES):
        return None
    if len(node.args) != 3:
        return None
    owner, name, value = node.args
    if (
        isinstance(owner, ast.Name)
        and owner.id == "self"
        and isinstance(name, ast.Constant)
        and isinstance(name.value, str)
    ):
        return name.value, value
    return None


def _service_cache_attributes(cls: ast.ClassDef, *, is_dataclass: bool) -> tuple[set[str], list[str]]:
    """Return ``(cache attributes, class-level cache violations)``."""

    attrs: set[str] = set()
    violations: list[str] = []
    for stmt in cls.body:
        if isinstance(stmt, ast.AnnAssign) and isinstance(stmt.target, ast.Name):
            if "ClassVar" in _annotation_names(stmt.annotation):
                continue
            target = stmt.target.id
            if is_dataclass:
                if _default_factory(stmt.value) is not None or _is_cache_symbol(target):
                    attrs.add(target)
            elif stmt.value is not None and _is_cache_symbol(target):
                violations.append(f"class-level cache attribute {target!r}")
        elif isinstance(stmt, ast.Assign):
            for target_node in stmt.targets:
                if isinstance(target_node, ast.Name) and _is_cache_symbol(target_node.id):
                    violations.append(f"class-level cache attribute {target_node.id!r}")
    for stmt in cls.body:
        if not isinstance(stmt, (ast.FunctionDef, ast.AsyncFunctionDef)):
            continue
        in_init = stmt.name == "__init__" and not is_dataclass
        for node in ast.walk(stmt):
            via_setattr = _setattr_self_attr(node)
            if via_setattr is not None:
                attr, value = via_setattr
                if _is_cache_symbol(attr) or (in_init and _value_is_mutable_cache(value)):
                    attrs.add(attr)
                continue
            if not isinstance(node, (ast.Assign, ast.AnnAssign)):
                continue
            targets = node.targets if isinstance(node, ast.Assign) else [node.target]
            for target_node in targets:
                attr = _self_attr(target_node)
                if attr is None:
                    continue
                if _is_cache_symbol(attr) or (in_init and _value_is_mutable_cache(node.value)):
                    attrs.add(attr)
    return attrs, violations


def _service_violations(cls: ast.ClassDef, tree: ast.Module) -> list[str]:
    flags = _dataclass_flags(cls)
    if flags is not None and flags.get("frozen") is True:
        return ["frozen carrier holds a cache field"]
    violations: list[str] = []
    if flags is not None:
        if flags.get("slots") is not True:
            violations.append("dataclass without slots=True")
        if flags.get("eq") is not False:
            violations.append("dataclass without eq=False generates __eq__")
        if flags.get("unsafe_hash") is True:
            violations.append("dataclass with unsafe_hash=True generates __hash__")
    elif not any(
        isinstance(stmt, ast.Assign)
        and any(isinstance(t, ast.Name) and t.id == "__slots__" for t in stmt.targets)
        for stmt in cls.body
    ):
        violations.append("neither a slots dataclass nor a __slots__ class")
    attrs, class_level = _service_cache_attributes(cls, is_dataclass=flags is not None)
    violations.extend(class_level)
    methods = {
        stmt.name: stmt
        for stmt in cls.body
        if isinstance(stmt, (ast.FunctionDef, ast.AsyncFunctionDef))
    }
    violations.extend(
        f"assigns {target.id}"
        for stmt in cls.body
        if isinstance(stmt, (ast.Assign, ast.AnnAssign))
        for target in (stmt.targets if isinstance(stmt, ast.Assign) else [stmt.target])
        if isinstance(target, ast.Name) and target.id in _FORBIDDEN_SERVICE_METHODS
    )
    clear = methods.get("clear")
    if clear is None:
        violations.append("defines no clear()")
    else:
        reset: set[str] = set()
        for node in ast.walk(clear):
            if (via_setattr := _setattr_self_attr(node)) is not None:
                reset.add(via_setattr[0])
            elif isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute):
                if node.func.attr == "clear" and (attr := _self_attr(node.func.value)):
                    reset.add(attr)
            elif isinstance(node, (ast.Assign, ast.AnnAssign, ast.AugAssign)):
                targets = node.targets if isinstance(node, ast.Assign) else [node.target]
                reset.update(attr for t in targets if (attr := _self_attr(t)))
        violations.extend(
            f"clear() does not reset {attr!r}" for attr in sorted(attrs - reset)
        )
    violations.extend(
        f"defines {name}"
        for name in sorted(methods)
        if name in _FORBIDDEN_SERVICE_METHODS or _CODEC_METHOD_RE.match(name)
    )
    for node in ast.walk(tree):
        callee = _callee_name(node)
        if callee is not None and "codec" in callee.lower() and isinstance(node, ast.Call):
            if cls.name in {
                n.id for arg in node.args for n in ast.walk(arg) if isinstance(n, ast.Name)
            }:
                violations.append(f"registered by {callee}()")
    return violations


def _binding_violations(owner: str, tree: ast.Module, rel_path: str) -> list[str]:
    """Instances of ``owner`` held by a frozen dataclass field or bound at module scope."""

    violations: list[str] = []
    for node in ast.walk(tree):
        if not isinstance(node, ast.ClassDef):
            continue
        flags = _dataclass_flags(node)
        if flags is None or flags.get("frozen") is not True:
            continue
        for stmt in node.body:
            if isinstance(stmt, ast.AnnAssign) and owner in _annotation_names(stmt.annotation):
                violations.append(
                    f"instance is a field of frozen dataclass {node.name} ({rel_path})"
                )
    for stmt in _module_scope_statements(tree.body):
        if not isinstance(stmt, (ast.Assign, ast.AnnAssign, ast.AugAssign)):
            continue
        constructs = stmt.value is not None and any(
            _callee_name(node) == owner for node in ast.walk(stmt.value)
        )
        annotated = isinstance(stmt, ast.AnnAssign) and owner in _annotation_names(
            stmt.annotation
        )
        if constructs or annotated:
            violations.append(f"instance bound at module scope ({rel_path}:{stmt.lineno})")
    return violations


def _module_scope_statements(body: list[ast.stmt]) -> list[ast.stmt]:
    """Statements executed at module scope, through compound statements."""

    found: list[ast.stmt] = []
    for stmt in body:
        if isinstance(stmt, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            continue
        found.append(stmt)
        for field in ("body", "orelse", "finalbody"):
            found.extend(_module_scope_statements(getattr(stmt, field, [])))
        for handler in getattr(stmt, "handlers", []):
            found.extend(_module_scope_statements(handler.body))
        for case in getattr(stmt, "cases", []):
            found.extend(_module_scope_statements(case.body))
    return found


# ---------------------------------------------------------------------------
# Scanner
# ---------------------------------------------------------------------------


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

    stack: list[ast.AST] = []
    owners: dict[str, ast.ClassDef] = {}

    def nearest(kind: type[ast.AST] | tuple[type[ast.AST], ...]) -> ast.AST:
        return next(node for node in reversed(stack) if isinstance(node, kind))

    def record(
        node: ast.AnnAssign | ast.Assign,
        name: str,
        ann: ast.AST | None,
        value: ast.AST | None,
    ) -> None:
        known = _is_known_service_value(ann, value)
        scope = _scope_for_stack(stack)
        if scope == "instance":
            cls = nearest(ast.ClassDef)
            assert isinstance(cls, ast.ClassDef)
            owner = _lexical_owner(stack[: stack.index(cls)], current=cls)
            owners.setdefault(owner, cls)
            return
        call_scoped = scope == "local" and not _binds_shared_state(name, value)
        if call_scoped and _is_service_type_name(_callee_name(value)):
            return  # a use of a service instance; the owner class is the site
        if call_scoped and not (_is_cache_symbol(name) or _value_is_mutable_cache(value)):
            return  # a typed reference to a service, not cache storage
        if scope == "module":
            violations: tuple[str, ...] = (_MODULE_GLOBAL_VIOLATION,)
        else:
            fn = nearest((ast.FunctionDef, ast.AsyncFunctionDef))
            assert isinstance(fn, (ast.FunctionDef, ast.AsyncFunctionDef))
            violations = tuple(_local_memo_violations(name, value, fn))
        hits.append(
            ManualCacheHit(
                path=rel_path,
                module=module,
                line=node.lineno,
                symbol=name,
                scope=scope,
                kind="typed_service" if known else "dict_assign",
                violations=violations,
                snippet=(ast.get_source_segment(text, node) or name)[:200],
                owner=_lexical_owner(stack),
            )
        )

    def _binds_shared_state(name: str, value: ast.AST | None) -> bool:
        """A cache-named binding that outlives the call.

        Any value at module scope or under ``global``/``nonlocal``; at class
        scope any value but a literal constant (an enum member value).
        """

        scope = _scope_for_stack(stack)
        if scope == "module":
            return True
        if scope == "instance":
            return not isinstance(value, ast.Constant)
        fn = nearest((ast.FunctionDef, ast.AsyncFunctionDef))
        return any(
            isinstance(node, (ast.Global, ast.Nonlocal)) and name in node.names
            for node in ast.walk(fn)
        )

    class Visitor(ast.NodeVisitor):
        def generic_visit(self, node: ast.AST) -> None:
            stack.append(node)
            super().generic_visit(node)
            stack.pop()

        def visit_ClassDef(self, node: ast.ClassDef) -> None:
            # A Protocol declares an interface and holds no cache storage.
            is_protocol = "Protocol" in {
                name for base in node.bases for name in _annotation_names(base)
            }
            if _is_service_type_name(node.name) and not is_protocol:
                owners.setdefault(_lexical_owner(stack, current=node), node)
            self.generic_visit(node)

        def visit_FunctionDef(self, node: ast.FunctionDef) -> None:
            self.record_mutable_defaults(node)
            self.generic_visit(node)

        def visit_AsyncFunctionDef(self, node: ast.AsyncFunctionDef) -> None:
            self.record_mutable_defaults(node)
            self.generic_visit(node)

        def visit_Lambda(self, node: ast.Lambda) -> None:
            self.record_mutable_defaults(node)
            self.generic_visit(node)

        def record_mutable_defaults(self, node: _FunctionNode | ast.Lambda) -> None:
            args = node.args
            positional = (*args.posonlyargs, *args.args)
            pairs = [
                *zip(positional[len(positional) - len(args.defaults) :], args.defaults, strict=True),
                *((arg, default) for arg, default in zip(args.kwonlyargs, args.kw_defaults, strict=True)
                  if default is not None),
            ]
            for arg, default in pairs:
                if not _value_is_mutable_cache(default):
                    continue
                hits.append(
                    ManualCacheHit(
                        path=rel_path,
                        module=module,
                        line=default.lineno,
                        symbol=arg.arg,
                        scope="default",
                        kind="mutable_default",
                        violations=(_MUTABLE_DEFAULT_VIOLATION,),
                        snippet=(ast.get_source_segment(text, default) or arg.arg)[:200],
                        owner=_lexical_owner(
                            stack, current=None if isinstance(node, ast.Lambda) else node
                        ),
                    )
                )

        def visit_Call(self, node: ast.Call) -> None:
            via_setattr = _setattr_self_attr(node)
            if via_setattr is not None:
                self.record_self_attribute_name(*via_setattr)
            self.generic_visit(node)

        def record_self_attribute(self, target: ast.AST, value: ast.AST | None) -> None:
            attr = _self_attr(target)
            if attr is not None:
                self.record_self_attribute_name(attr, value)

        def record_self_attribute_name(self, attr: str, value: ast.AST | None) -> None:
            if not (_is_cache_symbol(attr) or _is_known_service_value(None, value)):
                return
            classes = [n for n in stack if isinstance(n, ast.ClassDef)]
            if classes:
                cls = classes[-1]
                owners.setdefault(_lexical_owner(stack[: stack.index(cls)], current=cls), cls)

        def visit_AnnAssign(self, node: ast.AnnAssign) -> None:
            if isinstance(node.target, ast.Name):
                name = node.target.id
                if _is_cache_symbol(name) or _is_known_service_value(node.annotation, None):
                    record(node, name, node.annotation, node.value)
            else:
                self.record_self_attribute(node.target, node.value)
            self.generic_visit(node)

        def visit_Assign(self, node: ast.Assign) -> None:
            for target in node.targets:
                elts = target.elts if isinstance(target, ast.Tuple) else [target]
                for elt in elts:
                    if (
                        isinstance(elt, ast.Name)
                        and _is_cache_symbol(elt.id)
                        and (
                            _value_is_mutable_cache(node.value)
                            or _binds_shared_state(elt.id, node.value)
                        )
                    ):
                        record(node, elt.id, None, node.value)
                    else:
                        self.record_self_attribute(elt, node.value)
            self.generic_visit(node)

    Visitor().visit(tree)

    for owner, cls in owners.items():
        hits.append(
            ManualCacheHit(
                path=rel_path,
                module=module,
                line=cls.lineno,
                symbol=cls.name,
                scope="service",
                kind="service_owner",
                violations=tuple(
                    _service_violations(cls, tree)
                    + _binding_violations(cls.name, tree, rel_path)
                ),
                snippet=f"class {cls.name}",
                owner=owner,
            )
        )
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
    # Service bindings anywhere in production code falsify the service form.
    owner_names = {h.symbol for h in hits if h.scope == "service"}
    external: dict[tuple[str, str], list[str]] = {}
    for path in sorted((repo_root / PRODUCTION_ROOT).rglob("*.py")):
        text = path.read_text(encoding="utf-8")
        present = sorted(name for name in owner_names if name in text)
        if not present:
            continue
        rel = path.relative_to(repo_root).as_posix()
        try:
            tree = ast.parse(text, filename=rel)
        except SyntaxError as exc:
            residuals.append(
                ManualCacheResidual(
                    kind="parse_failure",
                    module=_path_to_module(path, src_root),
                    detail=str(exc),
                    path=rel,
                )
            )
            continue
        for name in present:
            found = _binding_violations(name, tree, rel)
            if found:
                external.setdefault((name, rel), []).extend(found)
    if external:
        hits = [
            replace(
                hit,
                violations=hit.violations
                + tuple(
                    violation
                    for (name, rel), found in sorted(external.items())
                    if name == hit.symbol and rel != hit.path
                    for violation in found
                ),
            )
            if hit.scope == "service"
            else hit
            for hit in hits
        ]
    return hits, residuals


def violating_hits(hits: list[ManualCacheHit]) -> list[ManualCacheHit]:
    """Hits matching no categorical allowance (LOCAL_MEMO / PY320_SERVICE)."""

    return [h for h in hits if not h.is_categorical]


def hard_zero_residuals(residuals: list[ManualCacheResidual]) -> list[ManualCacheResidual]:
    return [r for r in residuals if r.kind in _HARD_ZERO_RESIDUAL_KINDS]


def gate_failures(
    hits: list[ManualCacheHit], residuals: list[ManualCacheResidual]
) -> list[str]:
    """One message per hard-zero residual and per non-categorical hit.

    A hit message names the site and every unmet clause of its scope's
    categorical allowance.
    """

    failures = [
        f"{r.kind} {r.path}: {r.detail}" for r in hard_zero_residuals(residuals)
    ]
    failures.extend(
        f"{h.site} is neither a LOCAL_MEMO nor a PY320_SERVICE (PY-320): "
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
            "scope_counts": dict(sorted(Counter(h.scope for h in hits).items())),
            "hits": [asdict(h) for h in hits],
            "residuals": [asdict(r) for r in residuals],
            "gate_failures": failures,
        }
        json.dump(payload, sys.stdout, indent=2, sort_keys=True)
        sys.stdout.write("\n")
        return 1 if failures else 0
    violating = violating_hits(hits)
    print(
        f"hits={len(hits)} categorical={len(hits) - len(violating)} "
        f"violations={len(violating)}"
    )
    for h in hits:
        if h.is_categorical:
            print(f"  ok    {h.scope:7s}  {h.module}:{h.owner}:{h.symbol}")
    for failure in failures:
        print(f"  FAIL  {failure}")
    return 1 if failures else 0


if __name__ == "__main__":
    raise SystemExit(main())
