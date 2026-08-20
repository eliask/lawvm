#!/usr/bin/env python3
"""Census frozen semantic carriers for replace/successor disposition (TASK-100).

Scans AST for construction markers (PY-100 / PY-120–124) and heuristically
assigns each frozen @dataclass one disposition bucket:

  REPLACE_SAFE | FACTORY_ONLY | NAMED_SUCCESSOR_ONLY | CONSTRUCTION_ONLY
  | FORBIDDEN_SHAPE

Evidence only — does not authorize replay or amend the standard.
"""

from __future__ import annotations

import argparse
import ast
import json
import re
import sys
from collections import Counter
from dataclasses import asdict, dataclass
from pathlib import Path

_REPO_ROOT = Path(__file__).resolve().parents[1]
_DEFAULT_ROOTS = (
    _REPO_ROOT / "src" / "lawvm" / "core",
    _REPO_ROOT / "src" / "lawvm" / "substrate",
)

DISPOSITIONS = (
    "REPLACE_SAFE",
    "FACTORY_ONLY",
    "NAMED_SUCCESSOR_ONLY",
    "CONSTRUCTION_ONLY",
    "FORBIDDEN_SHAPE",
)

_IDENTITY_FIELD_RE = re.compile(
    r"(^_|_id$|_root$|_hash$|_token$|_seal$|_commitment$|identity|occurrence_id|"
    r"population_root|binding_id|validation_id|proof_id|permit|authority|schema$)",
    re.I,
)
_SUCCESSOR_METHOD_RE = re.compile(r"^(with_|append_|rebind_|_from_)")
_FACTORY_METHOD_RE = re.compile(r"^(from_|build_|create_|make_|_from_)")

SCHEMA_ID = "lawvm.frozen_carrier_successor_inventory"
SCHEMA_VERSION = 1


@dataclass(frozen=True, slots=True)
class ClassRecord:
    key: str
    path: str
    line: int
    frozen: bool
    kw_only: bool
    disposition: str
    init_false_fields: tuple[str, ...]
    initvar_fields: tuple[str, ...]
    has_post_init: bool
    post_init_setattr_count: int
    has_custom_init: bool
    has_custom_new: bool
    compare_false_fields: tuple[str, ...]
    identity_like_fields: tuple[str, ...]
    named_successor_methods: tuple[str, ...]
    factory_methods: tuple[str, ...]
    replace_call_count: int
    reasons: tuple[str, ...]


def _dataclass_info(class_node: ast.ClassDef) -> tuple[bool, bool, bool]:
    is_dc = False
    frozen = False
    kw_only = False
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
            if kw.arg == "frozen" and isinstance(kw.value, ast.Constant):
                frozen = kw.value.value is True
            if kw.arg == "kw_only" and isinstance(kw.value, ast.Constant):
                kw_only = kw.value.value is True
    return is_dc, frozen, kw_only


def _field_names(class_node: ast.ClassDef) -> list[tuple[str, ast.AST | None]]:
    out: list[tuple[str, ast.AST | None]] = []
    for stmt in class_node.body:
        if isinstance(stmt, ast.AnnAssign) and isinstance(stmt.target, ast.Name):
            out.append((stmt.target.id, stmt.value))
        elif isinstance(stmt, ast.Assign):
            for target in stmt.targets:
                if isinstance(target, ast.Name):
                    out.append((target.id, None))
    return out


def _init_false_and_initvar(class_node: ast.ClassDef) -> tuple[list[str], list[str], list[str]]:
    init_false: list[str] = []
    initvar: list[str] = []
    compare_false: list[str] = []
    for stmt in class_node.body:
        target: ast.expr | None = None
        call: ast.Call | None = None
        if isinstance(stmt, ast.AnnAssign):
            target = stmt.target
            call = stmt.value if isinstance(stmt.value, ast.Call) else None
        elif isinstance(stmt, ast.Assign) and len(stmt.targets) == 1:
            target = stmt.targets[0]
            call = stmt.value if isinstance(stmt.value, ast.Call) else None
        if not isinstance(target, ast.Name) or call is None:
            continue
        if not (
            isinstance(call.func, ast.Name)
            and call.func.id == "field"
            or isinstance(call.func, ast.Attribute)
            and call.func.attr == "field"
        ):
            continue
        flags = {kw.arg: kw.value for kw in call.keywords if kw.arg}
        if flags.get("init") == ast.Constant(value=False) or (
            isinstance(flags.get("init"), ast.Constant) and flags["init"].value is False
        ):
            init_false.append(target.id)
        if flags.get("compare") == ast.Constant(value=False) or (
            isinstance(flags.get("compare"), ast.Constant) and flags["compare"].value is False
        ):
            compare_false.append(target.id)
        for kw in call.keywords:
            if kw.arg == "init" and isinstance(kw.value, ast.Constant) and kw.value.value is False:
                init_false.append(target.id)
            if kw.arg == "compare" and isinstance(kw.value, ast.Constant) and kw.value.value is False:
                compare_false.append(target.id)
        if any(kw.arg == "init" and isinstance(kw.value, ast.Constant) and kw.value.value is False for kw in call.keywords):
            pass
        # InitVar(...) assignment form
        if isinstance(call.func, ast.Name) and call.func.id == "InitVar":
            initvar.append(target.id)
        if isinstance(call.func, ast.Name) and call.func.id == "field":
            for kw in call.keywords:
                if kw.arg == "init" and isinstance(kw.value, ast.Constant) and kw.value.value is False:
                    if target.id not in init_false:
                        init_false.append(target.id)
    # InitVar annotations: foo: InitVar[T]
    for stmt in class_node.body:
        if isinstance(stmt, ast.AnnAssign) and isinstance(stmt.target, ast.Name):
            ann = stmt.annotation
            if isinstance(ann, ast.Subscript) and isinstance(ann.value, ast.Name) and ann.value.id == "InitVar":
                initvar.append(stmt.target.id)
            elif isinstance(ann, ast.Name) and ann.id == "InitVar":
                initvar.append(stmt.target.id)
    return sorted(set(init_false)), sorted(set(initvar)), sorted(set(compare_false))


def _method_names(class_node: ast.ClassDef) -> list[str]:
    names: list[str] = []
    for stmt in class_node.body:
        if isinstance(stmt, (ast.FunctionDef, ast.AsyncFunctionDef)):
            names.append(stmt.name)
    return names


def _post_init_setattr_count(class_node: ast.ClassDef) -> tuple[bool, int]:
    count = 0
    has = False
    for stmt in class_node.body:
        if isinstance(stmt, ast.FunctionDef) and stmt.name == "__post_init__":
            has = True
            for node in ast.walk(stmt):
                if (
                    isinstance(node, ast.Call)
                    and isinstance(node.func, ast.Attribute)
                    and node.func.attr == "__setattr__"
                    and isinstance(node.func.value, ast.Name)
                    and node.func.value.id == "object"
                ):
                    count += 1
    return has, count


def _has_custom_init_new(class_node: ast.ClassDef) -> tuple[bool, bool]:
    has_init = any(isinstance(s, ast.FunctionDef) and s.name == "__init__" for s in class_node.body)
    has_new = any(isinstance(s, ast.FunctionDef) and s.name == "__new__" for s in class_node.body)
    return has_init, has_new


def _count_replace_calls(tree: ast.AST, class_name: str) -> int:
    count = 0
    for node in ast.walk(tree):
        if not isinstance(node, ast.Call):
            continue
        func = node.func
        if isinstance(func, ast.Name) and func.id in {"replace", "dc_replace"}:
            count += 1
        elif isinstance(func, ast.Attribute) and func.attr == "replace":
            count += 1
    return count


def _identity_like_fields(fields: list[tuple[str, ast.AST | None]]) -> list[str]:
    return sorted(name for name, _ in fields if _IDENTITY_FIELD_RE.search(name))


def _classify(record: ClassRecord) -> str:
    reasons: list[str] = []
    if record.compare_false_fields and any(
        f.startswith("_") or "seal" in f or "token" in f for f in record.compare_false_fields
    ):
        reasons.append("compare_false_private_seal")
        return "FORBIDDEN_SHAPE"
    if record.initvar_fields:
        reasons.append("initvar")
        return "FACTORY_ONLY"
    if record.named_successor_methods and (
        record.init_false_fields or record.identity_like_fields
    ):
        reasons.append("named_successor_plus_derived_identity")
        return "NAMED_SUCCESSOR_ONLY"
    if record.init_false_fields and record.post_init_setattr_count > 0:
        if record.identity_like_fields:
            reasons.append("init_false_identity_recompute")
            return "NAMED_SUCCESSOR_ONLY"
        reasons.append("init_false_derived")
        return "FACTORY_ONLY"
    if record.has_custom_init:
        reasons.append("custom_init")
        return "FACTORY_ONLY"
    if record.has_custom_new:
        reasons.append("custom_new")
        return "FORBIDDEN_SHAPE"
    if record.has_post_init and record.post_init_setattr_count > 0:
        reasons.append("post_init_setattr_normalization")
        return "FACTORY_ONLY"
    if record.has_post_init:
        reasons.append("post_init_validation_only")
        return "REPLACE_SAFE"
    reasons.append("plain_frozen_dataclass")
    return "REPLACE_SAFE"


def scan_file(path: Path, *, repo_root: Path) -> list[ClassRecord]:
    rel = path.relative_to(repo_root).as_posix()
    try:
        text = path.read_text(encoding="utf-8")
        tree = ast.parse(text)
    except SyntaxError:
        return []

    module = rel.replace("/", ".").removesuffix(".py")
    if module.startswith("src."):
        module = module[4:]
    replace_calls = _count_replace_calls(tree, "")

    records: list[ClassRecord] = []
    for node in tree.body:
        if not isinstance(node, ast.ClassDef):
            continue
        is_dc, frozen, kw_only = _dataclass_info(node)
        if not is_dc or not frozen:
            continue
        key = f"{module}:{node.name}"
        fields = _field_names(node)
        init_false, initvar, compare_false = _init_false_and_initvar(node)
        has_post_init, setattr_count = _post_init_setattr_count(node)
        has_init, has_new = _has_custom_init_new(node)
        methods = _method_names(node)
        successor = tuple(m for m in methods if _SUCCESSOR_METHOD_RE.match(m) and m != "__post_init__")
        factories = tuple(
            m for m in methods if _FACTORY_METHOD_RE.match(m) and m not in {"__post_init__", "__init__"}
        )
        identity_fields = tuple(_identity_like_fields(fields))
        draft = ClassRecord(
            key=key,
            path=rel,
            line=node.lineno,
            frozen=True,
            kw_only=kw_only,
            disposition="",
            init_false_fields=tuple(init_false),
            initvar_fields=tuple(initvar),
            has_post_init=has_post_init,
            post_init_setattr_count=setattr_count,
            has_custom_init=has_init,
            has_custom_new=has_new,
            compare_false_fields=tuple(compare_false),
            identity_like_fields=identity_fields,
            named_successor_methods=successor,
            factory_methods=factories,
            replace_call_count=replace_calls,
            reasons=(),
        )
        disposition = _classify(draft)
        records.append(
            ClassRecord(
                **{**asdict(draft), "disposition": disposition, "reasons": (disposition,)}
            )
        )
    return records


def scan_roots(roots: list[Path], *, repo_root: Path) -> list[ClassRecord]:
    records: list[ClassRecord] = []
    for root in roots:
        if not root.exists():
            continue
        for path in sorted(root.rglob("*.py")):
            records.extend(scan_file(path, repo_root=repo_root))
    return records


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--root",
        action="append",
        type=Path,
        help="Scan root (repeatable; default: core + substrate)",
    )
    parser.add_argument("--json", action="store_true", help="Emit JSON inventory")
    args = parser.parse_args(argv)
    roots = args.root if args.root else list(_DEFAULT_ROOTS)
    roots = [r if r.is_absolute() else _REPO_ROOT / r for r in roots]
    records = scan_roots(roots, repo_root=_REPO_ROOT)
    counts = Counter(r.disposition for r in records)
    payload = {
        "schema_id": SCHEMA_ID,
        "schema_version": SCHEMA_VERSION,
        "roots": [str(r.relative_to(_REPO_ROOT)) for r in roots],
        "total_frozen_dataclasses": len(records),
        "disposition_counts": dict(sorted(counts.items())),
        "records": [asdict(r) for r in records],
    }
    if args.json:
        json.dump(payload, sys.stdout, indent=2, sort_keys=True)
        sys.stdout.write("\n")
        return 0
    print(f"total={len(records)}")
    for disp, n in counts.most_common():
        print(f"  {n:5d}  {disp}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
