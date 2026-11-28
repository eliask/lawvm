#!/usr/bin/env python3
"""Census frozen semantic carriers for replace/successor disposition (TASK-100).

Scans AST for construction markers (PY-100 / PY-120–124) and heuristically
assigns each frozen @dataclass one **legacy** disposition bucket:

  REPLACE_SAFE | FACTORY_ONLY | NAMED_SUCCESSOR_ONLY | CONSTRUCTION_ONLY
  | FORBIDDEN_SHAPE

Applies the machine replace-safe register
(``tests/data/frozen_carrier_replace_safe_register.json``) so reviewed
validation/normalization carriers can override a conservative heuristic. The
register is frozen: its key set may only shrink.

Shape debt: frozen carriers with a ``compare=False`` private seal or a custom
``__init__`` are banked by class key and AST fingerprint in
``tests/data/frozen_carrier_shape_debt_bank.json`` (shrink-only).

**Dual-axis split (Pro SUCCESSOR-4):** this legacy disposition conflates
mechanical reconstruction safety with semantic successor permission. Prefer
``scripts/inventory_replace_register_axes.py`` for the independent axes
(``reconstruction`` + ``successor``, default successor ``NONE``). Do not read
``REPLACE_SAFE`` as permission to mint same-type semantic successors.

Evidence only — does not authorize replay or amend the standard.
"""

import argparse
import ast
import hashlib
import json
import re
import sys
from collections import Counter
from collections.abc import Mapping, Sequence
from dataclasses import asdict, dataclass, replace
from pathlib import Path
from typing import Any

_REPO_ROOT = Path(__file__).resolve().parents[1]
_DEFAULT_ROOTS = (
    _REPO_ROOT / "src" / "lawvm" / "core",
    _REPO_ROOT / "src" / "lawvm" / "substrate",
)
_REGISTER_PATH = _REPO_ROOT / "tests" / "data" / "frozen_carrier_replace_safe_register.json"
_SHAPE_DEBT_BANK_PATH = _REPO_ROOT / "tests" / "data" / "frozen_carrier_shape_debt_bank.json"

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
REGISTER_SCHEMA_ID = "lawvm.frozen_carrier_replace_safe_register"
REGISTER_SCHEMA_VERSION = 1
SHAPE_DEBT_SCHEMA_ID = "lawvm.frozen_carrier_shape_debt_bank"
SHAPE_DEBT_SCHEMA_VERSION = 1


@dataclass(frozen=True, slots=True)
class ClassRecord:
    key: str
    path: str
    line: int
    frozen: bool
    kw_only: bool
    disposition: str
    heuristic_disposition: str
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
    override_applied: bool = False
    override_reason: str | None = None
    # Shape-debt kinds (private compare=False seal, custom __init__) and the
    # AST fingerprint of the statements that carry them; empty when clean.
    shape_debt: tuple[str, ...] = ()
    shape_fingerprint: str = ""

    @property
    def shape_debt_key(self) -> str:
        return f"{self.key}:{'+'.join(self.shape_debt)}:ast={self.shape_fingerprint}"


@dataclass(frozen=True, slots=True)
class ReplaceSafeRegister:
    replace_safe: tuple[str, ...]
    disposition_overrides: Mapping[str, str]
    override_reasons: Mapping[str, str]
    raw: Mapping[str, Any]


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
        init_flag = flags.get("init")
        if isinstance(init_flag, ast.Constant) and init_flag.value is False:
            init_false.append(target.id)
        compare_flag = flags.get("compare")
        if isinstance(compare_flag, ast.Constant) and compare_flag.value is False:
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
    has_init = any(
        isinstance(s, (ast.FunctionDef, ast.AsyncFunctionDef)) and s.name == "__init__"
        for s in class_node.body
    )
    has_new = any(
        isinstance(s, (ast.FunctionDef, ast.AsyncFunctionDef)) and s.name == "__new__"
        for s in class_node.body
    )
    return has_init, has_new


def _count_replace_calls(tree: ast.AST, class_name: str) -> int:
    del class_name  # reserved for per-class join; file-level count retained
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


def _is_private_seal_field(name: str) -> bool:
    return name.startswith("_") or "seal" in name or "token" in name


def _shape_debt(
    class_node: ast.ClassDef, compare_false_fields: Sequence[str]
) -> tuple[tuple[str, ...], str]:
    """Shape-debt kinds and the fingerprint of the statements carrying them."""
    seals = {f for f in compare_false_fields if _is_private_seal_field(f)}
    kinds: list[str] = []
    shape_nodes: list[ast.stmt] = []
    for stmt in class_node.body:
        if (
            isinstance(stmt, ast.AnnAssign)
            and isinstance(stmt.target, ast.Name)
            and stmt.target.id in seals
        ):
            shape_nodes.append(stmt)
        elif isinstance(stmt, (ast.FunctionDef, ast.AsyncFunctionDef)) and stmt.name == "__init__":
            shape_nodes.append(stmt)
    if seals:
        kinds.append("compare_false_private_seal")
    if any(isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef)) for n in shape_nodes):
        kinds.append("custom_init")
    if not kinds:
        return (), ""
    shape = "\n".join(
        ast.dump(n, annotate_fields=True, include_attributes=False) for n in shape_nodes
    )
    return tuple(kinds), hashlib.sha256(shape.encode("utf-8")).hexdigest()[:16]


def _classify(record: ClassRecord) -> tuple[str, tuple[str, ...]]:
    reasons: list[str] = []
    if any(_is_private_seal_field(f) for f in record.compare_false_fields):
        reasons.append("compare_false_private_seal")
        return "FORBIDDEN_SHAPE", tuple(reasons)
    if record.initvar_fields:
        reasons.append("initvar")
        return "FACTORY_ONLY", tuple(reasons)
    if record.named_successor_methods and (
        record.init_false_fields or record.identity_like_fields
    ):
        reasons.append("named_successor_plus_derived_identity")
        return "NAMED_SUCCESSOR_ONLY", tuple(reasons)
    if record.init_false_fields and record.post_init_setattr_count > 0:
        if record.identity_like_fields:
            reasons.append("init_false_identity_recompute")
            return "NAMED_SUCCESSOR_ONLY", tuple(reasons)
        reasons.append("init_false_derived")
        return "FACTORY_ONLY", tuple(reasons)
    if record.has_custom_init:
        reasons.append("custom_init")
        return "FACTORY_ONLY", tuple(reasons)
    if record.has_custom_new:
        reasons.append("custom_new")
        return "FORBIDDEN_SHAPE", tuple(reasons)
    if record.has_post_init and record.post_init_setattr_count > 0:
        reasons.append("post_init_setattr_normalization")
        return "FACTORY_ONLY", tuple(reasons)
    if record.has_post_init:
        reasons.append("post_init_validation_only")
        return "REPLACE_SAFE", tuple(reasons)
    reasons.append("plain_frozen_dataclass")
    return "REPLACE_SAFE", tuple(reasons)


def scan_source_text(*, rel_path: str, text: str) -> list[ClassRecord]:
    """Parse ``text`` as if it lived at ``rel_path`` (census + liveness helper)."""
    try:
        tree = ast.parse(text, filename=rel_path)
    except SyntaxError:
        return []

    module = rel_path.replace("/", ".").removesuffix(".py")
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
        shape_debt, shape_fingerprint = _shape_debt(node, compare_false)
        draft = ClassRecord(
            key=key,
            path=rel_path,
            line=node.lineno,
            frozen=True,
            kw_only=kw_only,
            disposition="",
            heuristic_disposition="",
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
            shape_debt=shape_debt,
            shape_fingerprint=shape_fingerprint,
        )
        disposition, reasons = _classify(draft)
        records.append(
            replace(
                draft,
                disposition=disposition,
                heuristic_disposition=disposition,
                reasons=reasons,
            )
        )
    return records


def scan_file(path: Path, *, repo_root: Path) -> list[ClassRecord]:
    rel = path.relative_to(repo_root).as_posix()
    try:
        text = path.read_text(encoding="utf-8")
    except OSError:
        return []
    return scan_source_text(rel_path=rel, text=text)


def scan_roots(roots: list[Path], *, repo_root: Path) -> list[ClassRecord]:
    records: list[ClassRecord] = []
    for root in roots:
        if not root.exists():
            continue
        for path in sorted(root.rglob("*.py")):
            records.extend(scan_file(path, repo_root=repo_root))
    return records


def resolve_register_class_key(key: str) -> type:
    """Resolve ``module.path:ClassName`` to the live class object."""

    if key.count(":") != 1:
        raise ValueError(f"register key must be module.path:ClassName, got {key!r}")
    module_name, class_name = key.split(":", 1)
    if not module_name or not class_name:
        raise ValueError(f"register key must be module.path:ClassName, got {key!r}")
    import importlib

    module = importlib.import_module(module_name)
    target = getattr(module, class_name, None)
    if target is None:
        raise LookupError(f"register key {key!r} does not resolve to a live symbol")
    if not isinstance(target, type):
        raise TypeError(
            f"register key {key!r} resolves to {type(target).__name__}, not type"
        )
    return target


def validate_replace_safe_register(
    register: ReplaceSafeRegister,
    *,
    records_by_key: Mapping[str, ClassRecord] | None = None,
) -> list[str]:
    """Return human-readable violations for stale/duplicate register keys."""

    violations: list[str] = []
    seen_replace_safe: set[str] = set()
    for key in register.replace_safe:
        if key in seen_replace_safe:
            violations.append(f"duplicate replace_safe key: {key}")
        seen_replace_safe.add(key)
        try:
            resolve_register_class_key(key)
        except (LookupError, TypeError, ValueError) as exc:
            violations.append(f"replace_safe key does not resolve: {key} ({exc})")
    seen_overrides: set[str] = set()
    for key in register.disposition_overrides:
        if key in seen_overrides:
            violations.append(f"duplicate disposition_overrides key: {key}")
        seen_overrides.add(key)
        if key not in register.replace_safe:
            violations.append(
                f"disposition_overrides key missing from replace_safe: {key}"
            )
        try:
            resolve_register_class_key(key)
        except (LookupError, TypeError, ValueError) as exc:
            violations.append(f"override key does not resolve: {key} ({exc})")
    for key in register.override_reasons:
        if key not in register.disposition_overrides:
            violations.append(
                f"override_reasons key missing from disposition_overrides: {key}"
            )
    if records_by_key is not None:
        missing = [key for key in register.replace_safe if key not in records_by_key]
        if missing:
            violations.append(
                "replace_safe keys missing from frozen-carrier census: "
                + ", ".join(missing)
            )
    return violations


def load_replace_safe_register(path: Path | None = None) -> ReplaceSafeRegister:
    register_path = path if path is not None else _REGISTER_PATH
    raw = json.loads(register_path.read_text(encoding="utf-8"))
    if not isinstance(raw, dict):
        raise ValueError(f"replace-safe register must be a JSON object: {register_path}")
    schema_id = raw.get("schema_id")
    if schema_id != REGISTER_SCHEMA_ID:
        raise ValueError(
            f"replace-safe register schema_id must be {REGISTER_SCHEMA_ID!r}, got {schema_id!r}"
        )
    schema_version = raw.get("schema_version")
    if schema_version != REGISTER_SCHEMA_VERSION:
        raise ValueError(
            "replace-safe register schema_version must be "
            f"{REGISTER_SCHEMA_VERSION}, got {schema_version!r}"
        )
    replace_safe_raw = raw.get("replace_safe")
    if not isinstance(replace_safe_raw, list) or not all(isinstance(k, str) for k in replace_safe_raw):
        raise ValueError("replace_safe must be a list of strings")
    overrides_raw = raw.get("disposition_overrides", {})
    if not isinstance(overrides_raw, dict):
        raise ValueError("disposition_overrides must be an object")
    overrides: dict[str, str] = {}
    for key, value in overrides_raw.items():
        if not isinstance(key, str) or not isinstance(value, str):
            raise ValueError("disposition_overrides keys/values must be strings")
        if value not in DISPOSITIONS:
            raise ValueError(f"override disposition {value!r} for {key} not in DISPOSITIONS")
        overrides[key] = value
    reasons_raw = raw.get("override_reasons", {})
    if not isinstance(reasons_raw, dict):
        raise ValueError("override_reasons must be an object")
    reasons: dict[str, str] = {}
    for key, value in reasons_raw.items():
        if not isinstance(key, str) or not isinstance(value, str):
            raise ValueError("override_reasons keys/values must be strings")
        reasons[key] = value
    return ReplaceSafeRegister(
        replace_safe=tuple(replace_safe_raw),
        disposition_overrides=overrides,
        override_reasons=reasons,
        raw=raw,
    )


def apply_disposition_overrides(
    records: Sequence[ClassRecord],
    register: ReplaceSafeRegister,
) -> tuple[list[ClassRecord], dict[str, Any]]:
    by_key = {record.key: record for record in records}
    applied: list[str] = []
    missing: list[str] = []
    noop: list[str] = []
    unknown_disposition: list[str] = []
    out: list[ClassRecord] = []
    overridden_keys = set(register.disposition_overrides)

    for record in records:
        override = register.disposition_overrides.get(record.key)
        if override is None:
            out.append(record)
            continue
        if override not in DISPOSITIONS:
            unknown_disposition.append(record.key)
            out.append(record)
            continue
        if override == record.heuristic_disposition:
            noop.append(record.key)
            out.append(
                replace(
                    record,
                    disposition=override,
                    override_applied=True,
                    override_reason=register.override_reasons.get(record.key),
                )
            )
            continue
        applied.append(record.key)
        out.append(
            replace(
                record,
                disposition=override,
                override_applied=True,
                override_reason=register.override_reasons.get(record.key),
            )
        )

    for key in sorted(overridden_keys):
        if key not in by_key:
            missing.append(key)

    summary = {
        "override_count_requested": len(register.disposition_overrides),
        "overrides_applied": sorted(applied),
        "overrides_noop_same_as_heuristic": sorted(noop),
        "overrides_missing_from_census": sorted(missing),
        "overrides_unknown_disposition": sorted(unknown_disposition),
        "replace_safe_register_size": len(register.replace_safe),
    }
    return out, summary


def build_inventory_payload(
    records: Sequence[ClassRecord],
    *,
    roots: Sequence[Path],
    repo_root: Path,
    override_summary: Mapping[str, Any] | None = None,
) -> dict[str, Any]:
    counts = Counter(r.disposition for r in records)
    heuristic_counts = Counter(r.heuristic_disposition for r in records)
    payload: dict[str, Any] = {
        "schema_id": SCHEMA_ID,
        "schema_version": SCHEMA_VERSION,
        "roots": [str(r.relative_to(repo_root)) for r in roots],
        "total_frozen_dataclasses": len(records),
        "disposition_counts": dict(sorted(counts.items())),
        "heuristic_disposition_counts": dict(sorted(heuristic_counts.items())),
        "shape_debt_count": len(shape_debt_keys(records)),
        "records": [asdict(r) for r in records],
    }
    if override_summary is not None:
        payload["override_application"] = dict(override_summary)
    return payload


def shape_debt_keys(records: Sequence[ClassRecord]) -> list[str]:
    """Sorted shape-debt identities; duplicates are kept as multiplicity."""
    return sorted(r.shape_debt_key for r in records if r.shape_debt)


def load_shape_debt_bank(path: Path | None = None) -> tuple[str, ...]:
    bank_path = path if path is not None else _SHAPE_DEBT_BANK_PATH
    raw = json.loads(bank_path.read_text(encoding="utf-8"))
    if not isinstance(raw, dict):
        raise TypeError(f"{bank_path}: shape-debt bank must be a JSON object")
    if raw.get("schema_id") != SHAPE_DEBT_SCHEMA_ID:
        raise ValueError(f"{bank_path}: expected schema_id={SHAPE_DEBT_SCHEMA_ID!r}")
    if raw.get("schema_version") != SHAPE_DEBT_SCHEMA_VERSION:
        raise ValueError(
            f"{bank_path}: expected schema_version={SHAPE_DEBT_SCHEMA_VERSION}"
        )
    keys = raw.get("shape_debt_keys")
    if not isinstance(keys, list) or not all(isinstance(k, str) for k in keys):
        raise TypeError(f"{bank_path}: shape_debt_keys must be a list of strings")
    return tuple(keys)


def shape_debt_delta(
    current: Sequence[str], bank: Sequence[str]
) -> tuple[list[str], list[str]]:
    """Return (unbanked, stale) shape-debt identities, counting multiplicity."""
    live = Counter(current)
    banked = Counter(bank)
    return sorted((live - banked).elements()), sorted((banked - live).elements())


def write_shape_debt_bank(records: Sequence[ClassRecord], path: Path | None = None) -> list[str]:
    """Write the live shape debt; an existing bank may only shrink.

    Returns the unbanked identities that blocked the write (empty on success).
    The bank is seeded only when no bank file exists.
    """
    bank_path = path if path is not None else _SHAPE_DEBT_BANK_PATH
    current = shape_debt_keys(records)
    if bank_path.exists():
        unbanked, _stale = shape_debt_delta(current, load_shape_debt_bank(bank_path))
        if unbanked:
            return unbanked
    payload = {
        "_doc": (
            "Shrink-only shape debt for frozen carriers (PY-124 A): a "
            "compare=False private seal or a custom __init__. Identity is "
            "module:Class:kinds:ast=<fingerprint of the seal fields and __init__>. "
            "New or changed shapes fail; paid-down rows must be removed. "
            "Shrink: uv run python scripts/inventory_frozen_carrier_successors.py "
            "--update-shape-debt-bank"
        ),
        "schema_id": SHAPE_DEBT_SCHEMA_ID,
        "schema_version": SHAPE_DEBT_SCHEMA_VERSION,
        "shape_debt_keys": current,
    }
    bank_path.write_text(json.dumps(payload, indent=2) + "\n", encoding="utf-8")
    return []


def scan_with_register(
    roots: list[Path] | None = None,
    *,
    repo_root: Path | None = None,
    register_path: Path | None = None,
) -> tuple[list[ClassRecord], dict[str, Any], ReplaceSafeRegister]:
    root = repo_root if repo_root is not None else _REPO_ROOT
    scan_roots_list = list(roots) if roots is not None else list(_DEFAULT_ROOTS)
    scan_roots_list = [r if r.is_absolute() else root / r for r in scan_roots_list]
    register = load_replace_safe_register(register_path)
    records = scan_roots(scan_roots_list, repo_root=root)
    effective, summary = apply_disposition_overrides(records, register)
    return effective, summary, register


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--root",
        action="append",
        type=Path,
        help="Scan root (repeatable; default: core + substrate)",
    )
    parser.add_argument("--json", action="store_true", help="Emit JSON inventory")
    parser.add_argument(
        "--register",
        type=Path,
        default=None,
        help="Path to replace-safe register JSON",
    )
    parser.add_argument(
        "--update-shape-debt-bank",
        action="store_true",
        help=(
            "Shrink frozen_carrier_shape_debt_bank.json to the live shape debt "
            "(refuses growth; seeds only when the file is absent)"
        ),
    )
    parser.add_argument(
        "--no-register",
        action="store_true",
        help="Skip register overrides (heuristic dispositions only)",
    )
    args = parser.parse_args(argv)
    roots = args.root if args.root else list(_DEFAULT_ROOTS)
    roots = [r if r.is_absolute() else _REPO_ROOT / r for r in roots]
    records = scan_roots(roots, repo_root=_REPO_ROOT)
    override_summary: dict[str, Any] | None = None
    if not args.no_register:
        register = load_replace_safe_register(args.register)
        records, override_summary = apply_disposition_overrides(records, register)
    if args.update_shape_debt_bank:
        unbanked = write_shape_debt_bank(records)
        if unbanked:
            print("refusing to grow the shape-debt bank:", file=sys.stderr)
            for key in unbanked:
                print(f"  {key}", file=sys.stderr)
            return 1
        print(f"Wrote {len(shape_debt_keys(records))} shape-debt keys to {_SHAPE_DEBT_BANK_PATH}")
        return 0
    payload = build_inventory_payload(
        records,
        roots=roots,
        repo_root=_REPO_ROOT,
        override_summary=override_summary,
    )
    if args.json:
        json.dump(payload, sys.stdout, indent=2, sort_keys=True)
        sys.stdout.write("\n")
        return 0
    print(f"total={payload['total_frozen_dataclasses']}")
    for disp, n in Counter(payload["disposition_counts"]).most_common():
        print(f"  {n:5d}  {disp}")
    print(f"shape_debt={payload['shape_debt_count']}")
    if override_summary is not None:
        applied = override_summary["overrides_applied"]
        print(f"overrides_applied={len(applied)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
