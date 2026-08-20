#!/usr/bin/env python3
"""Classify ``object.__setattr__`` / ``setattr`` sites for LawVM Python PY-100.

Observation and gate shared scanner. Does not authorize replay. Semantic-floor
default scan root is ``src/lawvm/core``.

Categories:

* ``allowed_categorical`` — frozen dataclass construction with ``self`` and a
  literal field name inside ``__post_init__`` or transitional ``__init__``
* ``forbidden_*`` — everything else (builtin ``setattr``, non-self, dynamic
  field name, outside construction, non-frozen class, …)

See ``notes/LAWVM_PYTHON_LANGUAGE_AND_EXECUTION_STANDARD.md`` PY-100 and
``notes/LAWVM_PYTHON_ENFORCEMENT_SPEC.md`` §4.0.
"""

import argparse
import ast
import json
import sys
from collections import Counter
from dataclasses import asdict, dataclass
from pathlib import Path

_REPO_ROOT = Path(__file__).resolve().parents[1]
_DEFAULT_ROOT = _REPO_ROOT / "src" / "lawvm" / "core"

_CONSTRUCTION_METHODS = frozenset({"__post_init__", "__init__"})

SCHEMA_ID = "lawvm.object_setattr_inventory"
SCHEMA_VERSION = 1


@dataclass(frozen=True, slots=True)
class ObjectSetattrHit:
    path: str
    line: int
    kind: str
    detail: str
    class_name: str
    function_name: str


def _is_object_setattr(func: ast.expr) -> bool:
    return (
        isinstance(func, ast.Attribute)
        and func.attr == "__setattr__"
        and isinstance(func.value, ast.Name)
        and func.value.id == "object"
    )


def _is_setattr_builtin(func: ast.expr) -> bool:
    if isinstance(func, ast.Name) and func.id == "setattr":
        return True
    return (
        isinstance(func, ast.Attribute)
        and isinstance(func.value, ast.Name)
        and func.value.id == "builtins"
        and func.attr == "setattr"
    )


def _dataclass_frozen_info(class_node: ast.ClassDef) -> tuple[bool, bool]:
    is_dc = False
    frozen = False
    for dec in class_node.decorator_list:
        name: str | None = None
        call: ast.Call | None = None
        if isinstance(dec, ast.Name):
            name = dec.id
        elif isinstance(dec, ast.Attribute):
            name = dec.attr
        elif isinstance(dec, ast.Call):
            call = dec
            if isinstance(dec.func, ast.Name):
                name = dec.func.id
            elif isinstance(dec.func, ast.Attribute):
                name = dec.func.attr
        if name != "dataclass":
            continue
        is_dc = True
        if call is None:
            continue
        for kw in call.keywords:
            if (
                kw.arg == "frozen"
                and isinstance(kw.value, ast.Constant)
                and kw.value.value is True
            ):
                frozen = True
    return is_dc, frozen


def _field_names(class_node: ast.ClassDef) -> set[str]:
    names: set[str] = set()
    for stmt in class_node.body:
        if isinstance(stmt, ast.AnnAssign) and isinstance(stmt.target, ast.Name):
            names.add(stmt.target.id)
        elif isinstance(stmt, ast.Assign):
            for target in stmt.targets:
                if isinstance(target, ast.Name):
                    names.add(target.id)
    return names


def _parent_map(tree: ast.AST) -> dict[ast.AST, ast.AST]:
    parents: dict[ast.AST, ast.AST] = {}
    for parent in ast.walk(tree):
        for child in ast.iter_child_nodes(parent):
            parents[child] = parent
    return parents


def _enclosing(
    node: ast.AST, parents: dict[ast.AST, ast.AST]
) -> tuple[ast.ClassDef | None, ast.FunctionDef | ast.AsyncFunctionDef | None]:
    fn: ast.FunctionDef | ast.AsyncFunctionDef | None = None
    cls: ast.ClassDef | None = None
    cur: ast.AST | None = node
    while cur in parents:
        cur = parents[cur]
        if fn is None and isinstance(cur, (ast.FunctionDef, ast.AsyncFunctionDef)):
            fn = cur
        if cls is None and isinstance(cur, ast.ClassDef):
            cls = cur
    return cls, fn


def scan_object_setattr_source(
    text: str, *, rel_path: str = "<synthetic>"
) -> list[ObjectSetattrHit]:
    try:
        tree = ast.parse(text)
    except SyntaxError:
        return [
            ObjectSetattrHit(
                path=rel_path,
                line=0,
                kind="parse_error",
                detail="",
                class_name="",
                function_name="",
            )
        ]

    parents = _parent_map(tree)
    hits: list[ObjectSetattrHit] = []

    for node in ast.walk(tree):
        if isinstance(node, ast.Assign):
            for target in node.targets:
                if (
                    isinstance(target, ast.Subscript)
                    and isinstance(target.value, ast.Attribute)
                    and target.value.attr == "__dict__"
                ):
                    cls, fn = _enclosing(node, parents)
                    hits.append(
                        ObjectSetattrHit(
                            path=rel_path,
                            line=node.lineno,
                            kind="forbidden_dict_write",
                            detail="",
                            class_name="" if cls is None else cls.name,
                            function_name="" if fn is None else fn.name,
                        )
                    )

        if not isinstance(node, ast.Call):
            continue

        cls, fn = _enclosing(node, parents)
        class_name = "" if cls is None else cls.name
        function_name = "" if fn is None else fn.name

        if _is_setattr_builtin(node.func):
            hits.append(
                ObjectSetattrHit(
                    path=rel_path,
                    line=node.lineno,
                    kind="forbidden_setattr_builtin",
                    detail="",
                    class_name=class_name,
                    function_name=function_name,
                )
            )
            continue

        if not _is_object_setattr(node.func):
            continue

        if fn is None:
            kind = "forbidden_module_level"
            detail = ""
        elif isinstance(fn, ast.AsyncFunctionDef):
            kind = "forbidden_async"
            detail = fn.name
        elif fn.name not in _CONSTRUCTION_METHODS:
            kind = "forbidden_outside_construction"
            detail = fn.name
        elif cls is None:
            kind = "forbidden_no_class"
            detail = ""
        else:
            is_dc, frozen = _dataclass_frozen_info(cls)
            if not is_dc or not frozen:
                kind = "forbidden_not_frozen_dataclass"
                detail = cls.name
            elif len(node.args) < 3:
                kind = "forbidden_bad_arity"
                detail = ""
            else:
                recv, name_node = node.args[0], node.args[1]
                if not (isinstance(recv, ast.Name) and recv.id == "self"):
                    kind = "forbidden_non_self_receiver"
                    detail = ast.unparse(recv)
                elif not (
                    isinstance(name_node, ast.Constant)
                    and isinstance(name_node.value, str)
                ):
                    kind = "forbidden_dynamic_field_name"
                    detail = ast.unparse(name_node)
                elif name_node.value not in _field_names(cls):
                    kind = "forbidden_unknown_field"
                    detail = f"{cls.name}.{name_node.value}"
                else:
                    kind = "allowed_categorical"
                    detail = f"{cls.name}.{name_node.value}"

        hits.append(
            ObjectSetattrHit(
                path=rel_path,
                line=node.lineno,
                kind=kind,
                detail=detail,
                class_name=class_name,
                function_name=function_name,
            )
        )

    return hits


def scan_object_setattr_tree(root: Path, *, repo_root: Path) -> list[ObjectSetattrHit]:
    hits: list[ObjectSetattrHit] = []
    for path in sorted(root.rglob("*.py")):
        rel = path.relative_to(repo_root).as_posix()
        hits.extend(
            scan_object_setattr_source(
                path.read_text(encoding="utf-8"),
                rel_path=rel,
            )
        )
    return hits


def forbidden_site_key(hit: ObjectSetattrHit) -> str:
    return f"{hit.path}:{hit.line}:{hit.kind}"


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--root",
        type=Path,
        default=_DEFAULT_ROOT,
        help="Directory to scan (default: src/lawvm/core)",
    )
    parser.add_argument(
        "--json",
        action="store_true",
        help="Emit machine-readable inventory JSON on stdout",
    )
    parser.add_argument(
        "--forbidden-only",
        action="store_true",
        help="List only forbidden sites",
    )
    args = parser.parse_args(argv)
    root = args.root if args.root.is_absolute() else _REPO_ROOT / args.root
    hits = scan_object_setattr_tree(root, repo_root=_REPO_ROOT)
    counts = Counter(hit.kind for hit in hits)
    forbidden = [hit for hit in hits if not hit.kind.startswith("allowed")]

    if args.json:
        payload = {
            "schema_id": SCHEMA_ID,
            "schema_version": SCHEMA_VERSION,
            "root": root.relative_to(_REPO_ROOT).as_posix(),
            "counts": dict(sorted(counts.items())),
            "forbidden_site_keys": sorted(forbidden_site_key(hit) for hit in forbidden),
            "hits": [asdict(hit) for hit in hits],
        }
        json.dump(payload, sys.stdout, indent=2, sort_keys=True)
        sys.stdout.write("\n")
        return 0

    print(f"root={root.relative_to(_REPO_ROOT).as_posix()}")
    print(f"total={len(hits)} forbidden={len(forbidden)}")
    for kind, count in counts.most_common():
        print(f"  {count:5d}  {kind}")
    if args.forbidden_only or forbidden:
        print("forbidden sites:")
        for hit in forbidden:
            print(f"  {forbidden_site_key(hit)} {hit.detail}".rstrip())
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
