#!/usr/bin/env python3
"""AST census for deep ownership on core semantic carriers (deep-ownership).

Observation-first inventory of mutable nested state, inert-carrier protocol
violations, callback/lambda ``default_factory`` shapes, class-body shared
mutables, and related patterns under ``src/lawvm/core``.  Records exact
class.field sites; does not interpret hits as defects or change
replay/authority.
"""

import argparse
import ast
import json
from collections import Counter
from dataclasses import dataclass
from pathlib import Path
from typing import Iterable

from scripts.inventory_ast_bindings import build_binding_map, resolve_callee

_REPO_ROOT = Path(__file__).resolve().parents[1]
SCHEMA_ID = "lawvm.deep_ownership_census"
SCHEMA_VERSION = 3
DEFAULT_SCAN_ROOT = "src/lawvm/core"

# PY-121: immutable ``bytes`` is an owned semantic/retained value. Do not
# classify ``bytes`` as a mutable nested root — that produced false LP-1 debt.
# Live buffer aliases (bytearray/memoryview/mmap/array.array) are separate.
_MUTABLE_ROOT_NAMES = frozenset({"list", "dict", "set"})
_BUFFER_ALIAS_NAMES = frozenset({"bytearray", "memoryview", "mmap"})
_MUTABLE_TYPING_NAMES = frozenset(
    {
        "List",
        "Dict",
        "Set",
        "MutableList",
        "MutableDict",
        "MutableSet",
        "MutableMapping",
        "MutableSequence",
        "defaultdict",
        "OrderedDict",
        "Counter",
        "ChainMap",
    }
)
_MUTABLE_FACTORY_NAMES = frozenset({"list", "dict", "set", "bytearray"})
_INERT_DUNDER_METHODS = frozenset({"__bool__", "__iter__", "__len__"})
_FREEZE_CALL_HINTS = frozenset(
    {
        "tuple",
        "frozenset",
        "freeze_mapping",
        "require_frozen_diagnostic_mapping",
        "require_typed_sequence",
        "_string_tuple",
        "_string_mapping",
        "_int_mapping",
        "_owned_source_excerpt",
        "FrozenDict",
        "deepcopy",
    }
)


@dataclass(frozen=True, slots=True)
class OwnershipSite:
    """One located deep-ownership observation."""

    site_id: str
    category: str
    path: str
    module: str
    class_name: str
    field_name: str | None
    line: int
    detail: str

    def to_dict(self) -> dict[str, object]:
        return {
            "site_id": self.site_id,
            "category": self.category,
            "path": self.path,
            "module": self.module,
            "class_name": self.class_name,
            "field_name": self.field_name,
            "line": self.line,
            "detail": self.detail,
        }


def _module_name(path: Path, root: Path) -> str:
    rel = path.relative_to(root)
    parts = list(rel.with_suffix("").parts)
    if len(parts) >= 2 and parts[:2] == ["src", "lawvm"]:
        parts = parts[2:]
    elif parts and parts[0] == "src":
        parts = parts[1:]
    if parts and parts[-1] == "__init__":
        parts = parts[:-1]
    return ".".join(parts) if parts else path.stem


def _name_text(node: ast.expr) -> str:
    if isinstance(node, ast.Name):
        return node.id
    if isinstance(node, ast.Attribute):
        base = _name_text(node.value)
        return f"{base}.{node.attr}" if base else node.attr
    return ""


def _constant_bool(node: ast.expr) -> bool | None:
    if isinstance(node, ast.Constant) and type(node.value) is bool:
        return node.value
    return None


def _annotation_mutable_roots(node: ast.expr | None) -> list[str]:
    """Return mutable collection root names found in a field annotation.

    ``bytes`` is intentionally omitted (PY-121 owned immutable bytes).
    Buffer-protocol aliases use ``_annotation_buffer_aliases`` instead.
    """
    if node is None:
        return []
    found: list[str] = []

    def walk(n: ast.expr) -> None:
        if isinstance(n, ast.Name):
            if n.id in _MUTABLE_ROOT_NAMES or n.id in _MUTABLE_TYPING_NAMES:
                found.append(n.id)
            return
        if isinstance(n, ast.Attribute):
            if n.attr in _MUTABLE_TYPING_NAMES:
                found.append(n.attr)
            walk(n.value)
            return
        if isinstance(n, ast.Subscript):
            walk(n.value)
            if isinstance(n.slice, ast.Tuple):
                for elt in n.slice.elts:
                    walk(elt)
            else:
                walk(n.slice)
            return
        if isinstance(n, ast.BinOp) and isinstance(n.op, ast.BitOr):
            walk(n.left)
            walk(n.right)

    walk(node)
    return found


def _annotation_buffer_aliases(node: ast.expr | None) -> list[str]:
    """Return live buffer-alias type names in a field annotation (PY-121).

    Flags ``bytearray``, ``memoryview``, ``mmap``, and ``array.array`` (not
    owned immutable ``bytes``).
    """
    if node is None:
        return []
    found: list[str] = []

    def walk(n: ast.expr) -> None:
        if isinstance(n, ast.Name):
            if n.id in _BUFFER_ALIAS_NAMES:
                found.append(n.id)
            return
        if isinstance(n, ast.Attribute):
            # array.array / mmap.mmap style
            if n.attr in _BUFFER_ALIAS_NAMES:
                found.append(n.attr)
            elif n.attr == "array" and isinstance(n.value, ast.Name) and n.value.id == "array":
                found.append("array.array")
            walk(n.value)
            return
        if isinstance(n, ast.Subscript):
            walk(n.value)
            if isinstance(n.slice, ast.Tuple):
                for elt in n.slice.elts:
                    walk(elt)
            else:
                walk(n.slice)
            return
        if isinstance(n, ast.BinOp) and isinstance(n.op, ast.BitOr):
            walk(n.left)
            walk(n.right)

    walk(node)
    return found


def _dataclass_options(decorators: list[ast.expr]) -> dict[str, bool | None]:
    opts: dict[str, bool | None] = {
        "frozen": None,
        "slots": None,
        "order": None,
        "unsafe_hash": None,
    }
    for decorator in decorators:
        name = _name_text(decorator.func if isinstance(decorator, ast.Call) else decorator)
        if name not in {"dataclass", "dataclasses.dataclass"}:
            continue
        if not isinstance(decorator, ast.Call):
            continue
        for keyword in decorator.keywords:
            if keyword.arg in opts:
                opts[keyword.arg] = _constant_bool(keyword.value)
    return opts


def _is_dataclass(decorators: list[ast.expr]) -> bool:
    for decorator in decorators:
        name = _name_text(decorator.func if isinstance(decorator, ast.Call) else decorator)
        if name in {"dataclass", "dataclasses.dataclass"}:
            return True
    return False


def _field_call_default_factory_expr(node: ast.expr | None) -> ast.expr | None:
    """Return the ``default_factory=`` expression from a ``field(...)`` call."""
    if not isinstance(node, ast.Call):
        return None
    func = node.func
    if isinstance(func, ast.Name) and func.id == "field":
        for keyword in node.keywords:
            if keyword.arg == "default_factory":
                return keyword.value
    return None


def _field_default_factory(node: ast.expr | None) -> str | None:
    """Named/attribute factory id only (legacy mutable-name gate).

    Lambdas, calls, and other callable expressions return ``None`` so the
    mutable-name gate stays name-shaped; callback shapes use
    ``_callback_default_factory_detail``.
    """
    factory = _field_call_default_factory_expr(node)
    if factory is None:
        return None
    if isinstance(factory, ast.Name):
        return factory.id
    if isinstance(factory, ast.Attribute):
        return factory.attr
    return None


def _callback_default_factory_detail(
    factory: ast.expr,
    *,
    function_names: frozenset[str],
) -> str | None:
    """Classify callback/lambda/nested-function ``default_factory`` shapes.

    Named mutable factories (``list``/``dict``/…) stay under
    ``mutable_default_factory``. Type-constructor names (classes / imported
    callables not defined as functions in-module) are left unflagged.
    """
    if isinstance(factory, ast.Lambda):
        return "lambda"
    if isinstance(factory, ast.Call):
        return f"call:{_name_text(factory.func) or type(factory.func).__name__}"
    if isinstance(factory, (ast.FunctionDef, ast.AsyncFunctionDef)):
        return f"nested_function:{factory.name}"
    if isinstance(factory, ast.Name) and factory.id in function_names:
        return f"function_name:{factory.id}"
    return None


def _mutable_collection_literal_or_ctor(node: ast.expr) -> str | None:
    """Return a detail string when ``node`` is a shared mutable collection seed."""
    if isinstance(node, ast.List):
        return "list_literal"
    if isinstance(node, ast.Dict):
        return "dict_literal"
    if isinstance(node, ast.Set):
        return "set_literal"
    if isinstance(node, ast.Call):
        name = _name_text(node.func)
        short = name.rsplit(".", 1)[-1] if name else ""
        if short in _MUTABLE_FACTORY_NAMES or name in _MUTABLE_FACTORY_NAMES:
            return f"call:{short or name}"
    return None


def _is_field_call(node: ast.expr | None) -> bool:
    if not isinstance(node, ast.Call):
        return False
    return _name_text(node.func) in {"field", "dataclasses.field"}


def _call_is_freeze(node: ast.expr) -> bool:
    name = _name_text(node)
    short = name.rsplit(".", 1)[-1]
    return short in _FREEZE_CALL_HINTS or name in _FREEZE_CALL_HINTS


def _is_mapping_protocol_class(
    node: ast.ClassDef,
    *,
    bindings: dict[str, str],
) -> bool:
    """Recognize an explicitly imported ``Mapping`` protocol base.

    ``__iter__`` and ``__len__`` are required population mechanics for a
    Mapping carrier; they do not imply a mutable nested value or a semantic
    status override.  Keep the exemption structural and import-resolved so a
    class merely named ``Mapping`` cannot bank arbitrary dunders.
    """

    for base in node.bases:
        base_expr = base.value if isinstance(base, ast.Subscript) else base
        canonical, _short = resolve_callee(base_expr, bindings)
        if canonical in {"collections.abc.Mapping", "typing.Mapping"}:
            return True
    return False


def _post_init_alias_risk(post_init: ast.FunctionDef, field_names: frozenset[str]) -> list[tuple[str, int, str]]:
    """Flag __post_init__ assignments that retain parameters without freeze calls."""
    risks: list[tuple[str, int, str]] = []
    params = {arg.arg for arg in post_init.args.args if arg.arg != "self"}

    class Visitor(ast.NodeVisitor):
        def visit_Call(self, node: ast.Call) -> None:
            if (
                isinstance(node.func, ast.Attribute)
                and node.func.attr == "__setattr__"
                and isinstance(node.func.value, ast.Name)
                and node.func.value.id == "object"
                and len(node.args) >= 3
                and isinstance(node.args[1], ast.Constant)
                and isinstance(node.args[1].value, str)
            ):
                field = node.args[1].value
                if field not in field_names:
                    return
                value = node.args[2]
                if _call_is_freeze(value):
                    return
                if isinstance(value, ast.Name) and value.id in params:
                    risks.append((field, node.lineno, f"retains param {value.id}"))
                elif isinstance(value, ast.Attribute) and isinstance(value.value, ast.Name):
                    if value.value.id == "self" and value.attr == field:
                        risks.append((field, node.lineno, f"self.{field} without rebuild"))
            self.generic_visit(node)

    Visitor().visit(post_init)
    return risks


def _scan_class_body_mutable_defaults(
    node: ast.ClassDef,
    *,
    path: str,
    module: str,
) -> list[OwnershipSite]:
    """Flag class-scope list/dict/set seeds shared across instances."""
    sites: list[OwnershipSite] = []
    symbol = f"{module}:{node.name}" if module else node.name
    for item in node.body:
        fname: str | None = None
        value: ast.expr | None = None
        line = item.lineno
        if isinstance(item, ast.AnnAssign) and isinstance(item.target, ast.Name):
            fname = item.target.id
            value = item.value
        elif (
            isinstance(item, ast.Assign)
            and len(item.targets) == 1
            and isinstance(item.targets[0], ast.Name)
        ):
            fname = item.targets[0].id
            value = item.value
        if fname is None or value is None or _is_field_call(value):
            continue
        detail = _mutable_collection_literal_or_ctor(value)
        if detail is None:
            continue
        sites.append(
            OwnershipSite(
                site_id=f"{symbol}.{fname}:class_body_mutable_default",
                category="class_body_mutable_default",
                path=path,
                module=module,
                class_name=node.name,
                field_name=fname,
                line=line,
                detail=detail,
            )
        )
    return sites


def _scan_class(
    node: ast.ClassDef,
    *,
    path: str,
    module: str,
    function_names: frozenset[str],
    bindings: dict[str, str],
) -> list[OwnershipSite]:
    sites: list[OwnershipSite] = []
    sites.extend(_scan_class_body_mutable_defaults(node, path=path, module=module))

    if not _is_dataclass(node.decorator_list):
        return sites

    opts = _dataclass_options(node.decorator_list)
    frozen = opts.get("frozen") is True
    slots = opts.get("slots") is True
    symbol = f"{module}:{node.name}" if module else node.name
    class_function_names = frozenset(
        item.name
        for item in node.body
        if isinstance(item, (ast.FunctionDef, ast.AsyncFunctionDef))
    )
    known_functions = function_names | class_function_names
    mapping_protocol = _is_mapping_protocol_class(node, bindings=bindings)

    if node.bases and not slots:
        sites.append(
            OwnershipSite(
                site_id=f"{symbol}:inheritance_no_slots",
                category="inheritance_reintroduces_dict",
                path=path,
                module=module,
                class_name=node.name,
                field_name=None,
                line=node.lineno,
                detail="dataclass with bases and slots!=True",
            )
        )

    if opts.get("order") is True:
        sites.append(
            OwnershipSite(
                site_id=f"{symbol}:dataclass_order",
                category="custom_order",
                path=path,
                module=module,
                class_name=node.name,
                field_name=None,
                line=node.lineno,
                detail="dataclass(order=True)",
            )
        )
    if opts.get("unsafe_hash") is True:
        sites.append(
            OwnershipSite(
                site_id=f"{symbol}:unsafe_hash",
                category="custom_hash",
                path=path,
                module=module,
                class_name=node.name,
                field_name=None,
                line=node.lineno,
                detail="dataclass(unsafe_hash=True)",
            )
        )

    field_names: set[str] = set()
    for item in node.body:
        if isinstance(item, ast.AnnAssign) and isinstance(item.target, ast.Name):
            field_names.add(item.target.id)
            fname = item.target.id
            mutable_roots = _annotation_mutable_roots(item.annotation)
            if mutable_roots and frozen:
                sites.append(
                    OwnershipSite(
                        site_id=f"{symbol}.{fname}:mutable_field_type",
                        category="mutable_nested_field_type",
                        path=path,
                        module=module,
                        class_name=node.name,
                        field_name=fname,
                        line=item.lineno,
                        detail=f"frozen field annotation uses {','.join(mutable_roots)}",
                    )
                )
            buffer_aliases = _annotation_buffer_aliases(item.annotation)
            if buffer_aliases and frozen:
                sites.append(
                    OwnershipSite(
                        site_id=f"{symbol}.{fname}:buffer_alias_field_type",
                        category="buffer_alias_field_type",
                        path=path,
                        module=module,
                        class_name=node.name,
                        field_name=fname,
                        line=item.lineno,
                        detail=(
                            "frozen field annotation admits live buffer alias "
                            f"{','.join(buffer_aliases)}; own bytes via copy/"
                            ".tobytes() at admission (PY-121)"
                        ),
                    )
                )
            factory = _field_default_factory(item.value)
            if factory in _MUTABLE_FACTORY_NAMES and frozen:
                sites.append(
                    OwnershipSite(
                        site_id=f"{symbol}.{fname}:mutable_default_factory",
                        category="mutable_default_factory",
                        path=path,
                        module=module,
                        class_name=node.name,
                        field_name=fname,
                        line=item.lineno,
                        detail=f"default_factory={factory}",
                    )
                )
            factory_expr = _field_call_default_factory_expr(item.value)
            if factory_expr is not None:
                callback_detail = _callback_default_factory_detail(
                    factory_expr,
                    function_names=known_functions,
                )
                if callback_detail is not None:
                    sites.append(
                        OwnershipSite(
                            site_id=f"{symbol}.{fname}:callback_default_factory",
                            category="callback_default_factory",
                            path=path,
                            module=module,
                            class_name=node.name,
                            field_name=fname,
                            line=item.lineno,
                            detail=callback_detail,
                        )
                    )
        elif (
            isinstance(item, ast.FunctionDef)
            and item.name in _INERT_DUNDER_METHODS
            and not (mapping_protocol and item.name in {"__iter__", "__len__"})
        ):
            sites.append(
                OwnershipSite(
                    site_id=f"{symbol}:{item.name}",
                    category="inert_protocol_dunder",
                    path=path,
                    module=module,
                    class_name=node.name,
                    field_name=None,
                    line=item.lineno,
                    detail=item.name,
                )
            )
        elif isinstance(item, ast.FunctionDef) and item.name == "__post_init__":
            if not frozen:
                continue
            for field, line, detail in _post_init_alias_risk(item, frozenset(field_names)):
                sites.append(
                    OwnershipSite(
                        site_id=f"{symbol}.{field}:alias_retention",
                        category="constructor_alias_retention",
                        path=path,
                        module=module,
                        class_name=node.name,
                        field_name=field,
                        line=line,
                        detail=detail,
                    )
                )

    return sites


def _scan_asdict_calls(tree: ast.AST, *, path: str, module: str) -> list[OwnershipSite]:
    sites: list[OwnershipSite] = []
    for node in ast.walk(tree):
        if not isinstance(node, ast.Call):
            continue
        name = _name_text(node.func)
        short = name.rsplit(".", 1)[-1]
        if short not in {"asdict", "astuple"} and name not in {"dataclasses.asdict", "dataclasses.astuple"}:
            continue
        sites.append(
            OwnershipSite(
                site_id=f"{module}:asdict:{node.lineno}",
                category="dataclasses_asdict_astuple",
                path=path,
                module=module,
                class_name="",
                field_name=None,
                line=node.lineno,
                detail=name or short,
            )
        )
    return sites


def _module_function_names(tree: ast.Module) -> frozenset[str]:
    return frozenset(
        node.name
        for node in tree.body
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef))
    )


def scan_source(text: str, *, path: str, module: str) -> list[OwnershipSite]:
    try:
        tree = ast.parse(text)
    except SyntaxError:
        return []
    function_names = _module_function_names(tree)
    bindings = build_binding_map(tree)
    sites: list[OwnershipSite] = []
    for node in tree.body:
        if isinstance(node, ast.ClassDef):
            sites.extend(
                _scan_class(
                    node,
                    path=path,
                    module=module,
                    function_names=function_names,
                    bindings=bindings,
                )
            )
    sites.extend(_scan_asdict_calls(tree, path=path, module=module))
    return sites


def scan_tree(root: Path, scan_root: str) -> tuple[list[OwnershipSite], list[dict[str, str]]]:
    core = root / scan_root
    sites: list[OwnershipSite] = []
    parse_failures: list[dict[str, str]] = []
    if not core.exists():
        return sites, [{"path": scan_root, "error": "missing scan root"}]
    for path in sorted(core.rglob("*.py")):
        rel = str(path.relative_to(root))
        module = _module_name(path, root)
        try:
            text = path.read_text(encoding="utf-8")
        except OSError as exc:
            parse_failures.append({"path": rel, "error": str(exc)})
            continue
        try:
            ast.parse(text)
        except SyntaxError as exc:
            parse_failures.append({"path": rel, "error": str(exc)})
            continue
        sites.extend(scan_source(text, path=rel, module=module))
    return sites, parse_failures


def build_report(
    sites: Iterable[OwnershipSite],
    *,
    root: Path,
    scan_root: str,
    parse_failures: list[dict[str, str]],
) -> dict[str, object]:
    site_list = [site.to_dict() for site in sites]
    by_category = dict(Counter(str(site["category"]) for site in site_list))
    by_class: dict[str, int] = Counter(
        f"{site['module']}:{site['class_name']}" for site in site_list if site["class_name"]
    )
    top_classes = [
        {"symbol": symbol, "count": count}
        for symbol, count in by_class.most_common(25)
    ]
    return {
        "schema_id": SCHEMA_ID,
        "schema_version": SCHEMA_VERSION,
        "scan_root": scan_root,
        "files_scanned": len(list((root / scan_root).rglob("*.py"))) if (root / scan_root).exists() else 0,
        "parse_failures": parse_failures,
        "total_sites": len(site_list),
        "by_category": dict(sorted(by_category.items())),
        "top_offender_classes": top_classes,
        "sites": sorted(site_list, key=lambda row: (row["category"], row["path"], row["line"], row["site_id"])),
    }


def _print_summary(report: dict[str, object]) -> None:
    print(f"scan_root={report['scan_root']} files={report['files_scanned']} sites={report['total_sites']}")
    by_category = report["by_category"]
    assert isinstance(by_category, dict)
    for category, count in sorted(by_category.items()):
        print(f"  {category}: {count}")
    top = report["top_offender_classes"]
    assert isinstance(top, list)
    if top:
        print("top classes:")
        for row in top[:10]:
            assert isinstance(row, dict)
            print(f"  {row['symbol']}: {row['count']}")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, default=_REPO_ROOT)
    parser.add_argument("--scan-root", default=DEFAULT_SCAN_ROOT)
    parser.add_argument("--json", action="store_true", help="Emit full JSON report on stdout")
    parser.add_argument("--out", type=Path, help="Write JSON report to this path")
    args = parser.parse_args(argv)

    sites, parse_failures = scan_tree(args.root, args.scan_root)
    report = build_report(sites, root=args.root, scan_root=args.scan_root, parse_failures=parse_failures)

    if args.out:
        args.out.parent.mkdir(parents=True, exist_ok=True)
        args.out.write_text(json.dumps(report, indent=2, sort_keys=False) + "\n", encoding="utf-8")
    if args.json:
        print(json.dumps(report, indent=2, sort_keys=False))
    else:
        _print_summary(report)
        if args.out:
            print(f"wrote {args.out}")
    return 1 if parse_failures else 0


if __name__ == "__main__":
    raise SystemExit(main())
