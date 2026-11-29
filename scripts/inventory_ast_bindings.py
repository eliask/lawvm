"""Shared AST binding resolution for inventory gate scanners.

Best-effort structural resolution of import aliases, assignment rebinding, and
nested-scope bindings. Does not perform interprocedural dataflow; it
intentionally over-approximates (a site matches if any visible binding could
resolve to the canonical target) so gate scanners are not fooled by renamed
imports or local aliases.

Does not authorize replay or prove totality of AST coverage.
"""

import ast


def attr_chain(node: ast.AST) -> list[str]:
    """Return dotted-name parts for an ``Attribute``/``Name`` expression."""
    parts: list[str] = []
    cur: ast.AST = node
    while isinstance(cur, ast.Attribute):
        parts.append(cur.attr)
        cur = cur.value
    if isinstance(cur, ast.Name):
        parts.append(cur.id)
    elif parts:
        parts.append("")
    return list(reversed(parts))


def attr_chain_text(node: ast.AST) -> str:
    """Return a dotted string for an expression chain, or ``""``."""
    parts = attr_chain(node)
    if not parts or parts == [""]:
        return ""
    return ".".join(part for part in parts if part != "")


def build_binding_map(tree: ast.AST) -> dict[str, str]:
    """Map local names to canonical dotted targets from imports and rebinds."""
    bindings: dict[str, str] = {}

    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                local = alias.asname or alias.name.split(".")[-1]
                bindings[local] = alias.name
        elif isinstance(node, ast.ImportFrom):
            module = node.module or ""
            for alias in node.names:
                if alias.name == "*":
                    continue
                local = alias.asname or alias.name
                qualified = f"{module}.{alias.name}" if module else alias.name
                bindings[local] = qualified

    for node in ast.walk(tree):
        targets: tuple[ast.expr, ...] = ()
        value: ast.expr | None = None
        if isinstance(node, ast.Assign):
            targets = tuple(node.targets)
            value = node.value
        elif isinstance(node, ast.AnnAssign):
            targets = (node.target,)
            value = node.value
        else:
            continue
        if value is None:
            continue
        bound_value = ""
        if isinstance(value, ast.Name):
            bound_value = value.id
        elif isinstance(value, ast.Attribute):
            bound_value = attr_chain_text(value)
        if not bound_value:
            continue
        for target in targets:
            if isinstance(target, ast.Name):
                bindings[target.id] = bound_value
    return bindings


def resolve_name(name: str, bindings: dict[str, str]) -> str:
    """Follow import/assignment alias chains to a canonical dotted name."""
    seen: set[str] = set()
    cur = name
    while cur in bindings and cur not in seen:
        seen.add(cur)
        nxt = bindings[cur]
        if nxt in bindings and "." not in nxt:
            cur = nxt
            continue
        if "." in nxt:
            head, dot, tail = nxt.partition(".")
            resolved_head = head
            if head in bindings:
                head_seen: set[str] = set()
                while resolved_head in bindings and resolved_head not in head_seen:
                    head_seen.add(resolved_head)
                    resolved_head = bindings[resolved_head]
            cur = f"{resolved_head}.{tail}" if dot else resolved_head
            continue
        cur = nxt
    return cur


def resolve_callee(
    func: ast.expr,
    bindings: dict[str, str],
) -> tuple[str, str]:
    """Return ``(canonical_dotted, short_name)`` for a call target expression."""
    if isinstance(func, ast.Name):
        canonical = resolve_name(func.id, bindings)
        short = canonical.rsplit(".", 1)[-1] if canonical else func.id
        return canonical, short
    if isinstance(func, ast.Attribute):
        chain = attr_chain(func)
        if not chain:
            return "", ""
        head = resolve_name(chain[0], bindings)
        if "." in head:
            parts = head.split(".") + chain[1:]
        else:
            parts = [head, *chain[1:]]
        canonical = ".".join(part for part in parts if part)
        short = parts[-1] if parts else ""
        return canonical, short
    return "", ""


def resolve_decorator_name(deco: ast.expr, bindings: dict[str, str]) -> str:
    """Return the canonical dotted decorator target."""
    if isinstance(deco, ast.Call):
        return resolve_callee(deco.func, bindings)[0]
    return resolve_callee(deco, bindings)[0]


def resolve_type_label(node: ast.expr | None, bindings: dict[str, str]) -> str:
    """Return an except/type label with import and assignment aliases chased."""
    if node is None:
        return "bare"
    if isinstance(node, ast.Name):
        return resolve_name(node.id, bindings)
    if isinstance(node, ast.Attribute):
        chain = attr_chain(node)
        if not chain:
            return ast.unparse(node)
        head = resolve_name(chain[0], bindings)
        if "." in head:
            parts = head.split(".") + chain[1:]
        else:
            parts = [head, *chain[1:]]
        return ".".join(part for part in parts if part)
    if isinstance(node, ast.Tuple):
        return ",".join(resolve_type_label(item, bindings) for item in node.elts)
    return ast.unparse(node)


def callee_matches(
    func: ast.expr,
    bindings: dict[str, str],
    *,
    canonical_names: frozenset[str],
    short_names: frozenset[str] | None = None,
    attr_pairs: frozenset[tuple[str, str]] | None = None,
) -> bool:
    """True when a call target resolves to any declared canonical form."""
    canonical, short = resolve_callee(func, bindings)
    if canonical in canonical_names:
        return True
    if short_names is not None and short in short_names:
        return True
    if attr_pairs is not None and canonical:
        parts = canonical.rsplit(".", 1)
        if len(parts) == 2:
            pair = (parts[0], parts[1])
            if pair in attr_pairs:
                return True
            tail = parts[1]
            head = resolve_name(parts[0], bindings)
            if (head, tail) in attr_pairs:
                return True
    return False


def is_dataclass_decorator(deco: ast.expr, bindings: dict[str, str]) -> bool:
    """True when a decorator resolves to ``dataclass`` / ``dataclasses.dataclass``."""
    name = resolve_decorator_name(deco, bindings)
    return name in {"dataclass", "dataclasses.dataclass"} or name.endswith(".dataclass")


def module_binds_any(tree: ast.AST, names: frozenset[str]) -> bool:
    """True when any scope of the module could bind one of ``names``.

    Over-approximates (any store, def/class, import, parameter, handler or
    pattern name anywhere in the module; a star import binds every name) so a
    shadowed builtin fails closed.
    """
    for node in ast.walk(tree):
        bound: list[str] = []
        if isinstance(node, ast.Name) and not isinstance(node.ctx, ast.Load):
            bound.append(node.id)
        elif isinstance(node, ast.FunctionDef | ast.AsyncFunctionDef | ast.ClassDef):
            bound.append(node.name)
        elif isinstance(node, ast.ImportFrom) and any(alias.name == "*" for alias in node.names):
            return True
        elif isinstance(node, ast.Import | ast.ImportFrom):
            bound.extend(alias.asname or alias.name.split(".")[0] for alias in node.names)
        elif isinstance(node, ast.Global | ast.Nonlocal):
            bound.extend(node.names)
        elif isinstance(node, ast.arg):
            bound.append(node.arg)
        elif isinstance(node, ast.ExceptHandler) and node.name:
            bound.append(node.name)
        elif isinstance(node, ast.MatchAs | ast.MatchStar) and node.name:
            bound.append(node.name)
        elif isinstance(node, ast.MatchMapping) and node.rest:
            bound.append(node.rest)
        if names.intersection(bound):
            return True
    return False
