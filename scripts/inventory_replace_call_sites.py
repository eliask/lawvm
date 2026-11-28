#!/usr/bin/env python3
"""Type-resolved ``dataclasses.replace`` call-site curtain (PY-124 / Option G).

Scans **uses**, not carrier definitions:

  dataclasses.replace / imported replace / dc_replace
      -> statically resolved subject type (intra-procedural)
      -> reconstruction axis (+ legacy disposition for continuity)
      -> admit / forbid / unresolved
      -> production vs tests surface

Hard-zero: production ∩ semantic cone ∩ (forbidden ∨ unresolved) is empty.
There is no exception bank for it.

Transitional bank: a production site admitted on reconstruction ``SAFE``
alone (successor axis ``NONE``) lacks PY-124 C dual clearance. Each such
site is banked exactly in ``tests/data/replace_call_site_transitional_bank.json``
by (path, lexical scope, subject class, call AST fingerprint) with
multiplicity; lines are diagnostic only. The bank only shrinks: a new site
fails, and a paid-down site must leave the bank. A site leaves by an exact
constructor or named owner replacing the call, or by an operation-scoped
successor-register row — never by a class-wide register fill.

Complements ``scripts/inventory_frozen_carrier_successors.py``, whose
``_count_replace_calls`` is file-level and cannot establish KPI B
(``illegal_generic_replace_call_sites``).

Evidence only — does not authorize replay or promote the replace-safe
register. See the successor-replacement design contract.
"""

import argparse
import ast
import hashlib
import json
import sys
from collections import Counter
from collections.abc import Mapping, Sequence
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import cast

_REPO_ROOT = Path(__file__).resolve().parents[1]

if __package__:
    from scripts.inventory_ast_bindings import (  # noqa: E402
        attr_chain_text,
        build_binding_map,
        resolve_callee,
        resolve_name,
        resolve_type_label,
    )
    from scripts.inventory_frozen_carrier_successors import (  # noqa: E402
        ClassRecord,
        scan_with_register,
    )
    from scripts.inventory_replace_register_axes import (  # noqa: E402
        classify_axes,
        load_successor_policy_register,
        reconstruction_from_legacy,
    )
else:  # Direct ``python scripts/...`` execution keeps the sibling imports local.
    from inventory_ast_bindings import (  # noqa: E402
        attr_chain_text,
        build_binding_map,
        resolve_callee,
        resolve_name,
        resolve_type_label,
    )
    from inventory_frozen_carrier_successors import (  # noqa: E402
        ClassRecord,
        scan_with_register,
    )
    from inventory_replace_register_axes import (  # noqa: E402
        classify_axes,
        load_successor_policy_register,
        reconstruction_from_legacy,
    )
_DEFAULT_PRODUCTION_ROOTS = (
    _REPO_ROOT / "src" / "lawvm" / "core",
    _REPO_ROOT / "src" / "lawvm" / "substrate",
)

SCHEMA_ID = "lawvm.replace_call_site_inventory"
SCHEMA_VERSION = 3
TRANSITIONAL_BANK_SCHEMA_ID = "lawvm.replace_call_site_transitional_bank"
# Version 3: rows are admitted successor-NONE sites (PY-124 C debt), not
# hard-zero exemptions.
TRANSITIONAL_BANK_SCHEMA_VERSION = 3
_DEFAULT_TRANSITIONAL_BANK = (
    _REPO_ROOT / "tests" / "data" / "replace_call_site_transitional_bank.json"
)

_REPLACE_CANONICAL = frozenset({"dataclasses.replace"})
# Transitional mechanical admit: reconstruction SAFE only (legacy REPLACE_SAFE).
# Not semantic-successor clearance (successor defaults NONE).
_ADMITTED_RECONSTRUCTION = frozenset({"SAFE"})
_FORBIDDEN_RECONSTRUCTION = frozenset({"FACTORY_REQUIRED", "SEALED_SHAPE"})
# Legacy aliases retained for tests that still pass disposition strings.
_ADMITTED_DISPOSITIONS = frozenset({"REPLACE_SAFE"})
_FORBIDDEN_DISPOSITIONS = frozenset(
    {
        "NAMED_SUCCESSOR_ONLY",
        "FACTORY_ONLY",
        "FORBIDDEN_SHAPE",
        "CONSTRUCTION_ONLY",
    }
)


@dataclass(frozen=True, slots=True)
class ReplaceCallSite:
    path: str
    line: int
    surface: str  # production | tests | other
    enclosing: str
    callee: str
    subject_expr: str
    subject_key: str | None
    disposition: str | None
    verdict: str  # admitted | forbidden | unresolved
    resolution: str
    changed_fields: tuple[str, ...]
    inside_successor_method: bool = False
    reconstruction: str | None = None
    successor: str | None = None
    structural_fingerprint: str = ""

    @property
    def site_key(self) -> str:
        subject = self.subject_key or "unresolved"
        return f"{self.path}:{self.enclosing}:{self.verdict}:{subject}:ast={self.structural_fingerprint}"


@dataclass(frozen=True, slots=True)
class ReplaceCallResidual:
    kind: str
    path: str
    line: int
    detail: str


def _module_key_prefix(rel_path: str) -> str:
    module = rel_path.replace("/", ".").removesuffix(".py")
    if module.startswith("src."):
        module = module[4:]
    return module


def _classify_surface(rel_path: str) -> str:
    if rel_path.startswith("tests/") or "/tests/" in rel_path:
        return "tests"
    name = Path(rel_path).name
    if name.startswith("test_") and name.endswith(".py"):
        return "tests"
    if rel_path.startswith("src/lawvm/"):
        return "production"
    return "other"


def _build_parents(tree: ast.AST) -> dict[ast.AST, ast.AST]:
    parents: dict[ast.AST, ast.AST] = {}
    for parent in ast.walk(tree):
        for child in ast.iter_child_nodes(parent):
            parents[child] = parent
    return parents


def _stable_ast_fingerprint(node: ast.AST) -> str:
    shape = ast.dump(node, annotate_fields=True, include_attributes=False)
    return hashlib.sha256(shape.encode("utf-8")).hexdigest()[:16]


def _lexical_scope(
    node: ast.AST, parents: Mapping[ast.AST, ast.AST]
) -> str:
    names: list[str] = []
    cur = parents.get(node)
    while cur is not None:
        if isinstance(cur, (ast.ClassDef, ast.FunctionDef, ast.AsyncFunctionDef)):
            names.append(cur.name)
        cur = parents.get(cur)
    return ".".join(reversed(names)) or "<module>"


def _ancestor_function(
    node: ast.AST, parents: dict[ast.AST, ast.AST]
) -> ast.FunctionDef | ast.AsyncFunctionDef | None:
    cur: ast.AST | None = node
    while cur is not None:
        if isinstance(cur, (ast.FunctionDef, ast.AsyncFunctionDef)):
            return cur
        cur = parents.get(cur)
    return None


def _ancestor_class(
    node: ast.AST, parents: dict[ast.AST, ast.AST]
) -> ast.ClassDef | None:
    cur: ast.AST | None = node
    while cur is not None:
        if isinstance(cur, ast.ClassDef):
            return cur
        cur = parents.get(cur)
    return None


def _is_replace_callee(func: ast.expr, bindings: Mapping[str, str]) -> tuple[bool, str]:
    bound = dict(bindings)
    canonical, short = resolve_callee(func, bound)
    if canonical in _REPLACE_CANONICAL:
        return True, canonical
    if canonical.endswith(".replace") and canonical.startswith("dataclasses"):
        return True, canonical
    # Local alias that still resolves to dataclasses.replace after rebind chase.
    if short == "replace" and canonical == "dataclasses.replace":
        return True, canonical
    if short in {"dc_replace", "replace"} and "dataclasses.replace" in canonical:
        return True, canonical
    # Binding map may leave alias as the local name when imported as
    # ``replace as dc_replace`` — resolve_name on the local id.
    if isinstance(func, ast.Name):
        resolved = resolve_name(func.id, bound)
        if resolved in _REPLACE_CANONICAL or resolved.endswith("dataclasses.replace"):
            return True, resolved
    return False, canonical or short


def _annotation_to_class_key(
    ann: ast.expr | None,
    *,
    bindings: Mapping[str, str],
    module: str,
) -> str | None:
    if ann is None:
        return None
    label = resolve_type_label(ann, dict(bindings))
    if not label or label == "bare":
        return None
    # Strip quoting / typing wrappers we commonly see.
    if label.startswith("Optional[") and label.endswith("]"):
        label = label[len("Optional[") : -1]
    # T | None / None | T — resolve the non-None arm (local optional locals).
    if "|" in label:
        parts = [part.strip() for part in label.split("|")]
        non_none = [part for part in parts if part and part != "None"]
        if len(non_none) != 1:
            return None
        label = non_none[0]
    if "." in label:
        # Imported class: lawvm.core.foo.Bar or foo.Bar
        parts = label.split(".")
        class_name = parts[-1]
        mod = ".".join(parts[:-1])
        if mod.startswith("lawvm."):
            return f"{mod}:{class_name}"
        # Relative-looking import alias — join with current module package.
        return f"{mod}:{class_name}"
    # Bare local / imported name — chase import bindings before assuming
    # the annotation lives in the scanned module.
    resolved = resolve_name(label, dict(bindings))
    if "." in resolved:
        parts = resolved.split(".")
        return f"{'.'.join(parts[:-1])}:{parts[-1]}"
    return f"{module}:{resolved}"


def _looks_like_class_symbol(name: str) -> bool:
    """Constructors / classmethods start with an uppercase class segment."""
    leaf = name.rsplit(".", 1)[-1]
    return bool(leaf) and leaf[0].isupper() and leaf.isidentifier()


def _call_constructor_key(
    value: ast.expr,
    *,
    bindings: Mapping[str, str],
    module: str,
) -> str | None:
    if not isinstance(value, ast.Call):
        return None
    func = value.func
    # Never treat dataclasses.replace (or aliases) as a constructor — that
    # previously poisoned the local type env (subject_key=dataclasses:replace).
    is_replace, _callee = _is_replace_callee(func, bindings)
    if is_replace:
        return None
    if isinstance(func, ast.Name):
        resolved = resolve_name(func.id, dict(bindings))
        if not _looks_like_class_symbol(resolved):
            return None
        if "." in resolved:
            parts = resolved.split(".")
            return f"{'.'.join(parts[:-1])}:{parts[-1]}"
        return f"{module}:{resolved}"
    if isinstance(func, ast.Attribute):
        # Foo.factory(...) — take the root class name when chain is Class.method
        chain = attr_chain_text(func)
        if not chain:
            return None
        parts = chain.split(".")
        if len(parts) >= 2:
            root = resolve_name(parts[0], dict(bindings))
            if not _looks_like_class_symbol(root):
                return None
            if "." in root:
                rparts = root.split(".")
                return f"{'.'.join(rparts[:-1])}:{rparts[-1]}" if len(rparts) > 1 else f"{module}:{rparts[-1]}"
            # ClassName.method
            return f"{module}:{root}"
    return None


def _collect_type_env(
    func: ast.FunctionDef | ast.AsyncFunctionDef,
    *,
    bindings: Mapping[str, str],
    module: str,
    enclosing_class: ast.ClassDef | None,
) -> dict[str, str]:
    env: dict[str, str] = {}
    args = list(func.args.posonlyargs) + list(func.args.args)
    if args and enclosing_class is not None:
        first = args[0].arg
        if first in {"self", "cls"}:
            env[first] = f"{module}:{enclosing_class.name}"
    for arg in args:
        key = _annotation_to_class_key(arg.annotation, bindings=bindings, module=module)
        if key is not None:
            env[arg.arg] = key
    for node in ast.walk(func):
        if isinstance(node, ast.AnnAssign) and isinstance(node.target, ast.Name):
            key = _annotation_to_class_key(
                node.annotation, bindings=bindings, module=module
            )
            if key is not None:
                env[node.target.id] = key
            elif node.value is not None:
                ctor = _call_constructor_key(
                    node.value, bindings=bindings, module=module
                )
                if ctor is not None:
                    env[node.target.id] = ctor
        elif isinstance(node, ast.Assign):
            if len(node.targets) != 1 or not isinstance(node.targets[0], ast.Name):
                continue
            name = node.targets[0].id
            ctor = _call_constructor_key(node.value, bindings=bindings, module=module)
            if ctor is not None:
                env[name] = ctor
            elif isinstance(node.value, ast.Name) and node.value.id in env:
                env[name] = env[node.value.id]
            elif isinstance(node.value, ast.Call) and node.value.args:
                is_replace, _ = _is_replace_callee(node.value.func, bindings)
                subject = node.value.args[0]
                if (
                    is_replace
                    and isinstance(subject, ast.Name)
                    and subject.id in env
                ):
                    # replace returns same subject type — do not drop the binding.
                    env[name] = env[subject.id]
    return env


def _is_successor_method_name(name: str) -> bool:
    return name.startswith(("with_", "append_", "rebind_", "_from_"))


def _verdict_for(
    subject_key: str | None,
    disposition: str | None,
    *,
    resolution: str,
    reconstruction: str | None = None,
) -> tuple[str, str]:
    if subject_key is None:
        return "unresolved", resolution
    # Prefer reconstruction axis when available (dual-axis split).
    if reconstruction is not None:
        if reconstruction in _ADMITTED_RECONSTRUCTION:
            return "admitted", resolution
        if reconstruction in _FORBIDDEN_RECONSTRUCTION:
            return "forbidden", resolution
        return "unresolved", f"unknown_reconstruction:{reconstruction}"
    if disposition is None:
        return "unresolved", resolution
    if disposition in _ADMITTED_DISPOSITIONS:
        return "admitted", resolution
    if disposition in _FORBIDDEN_DISPOSITIONS:
        return "forbidden", resolution
    return "unresolved", f"unknown_disposition:{disposition}"


def scan_source_text(
    *,
    rel_path: str,
    text: str,
    disposition_by_key: Mapping[str, str],
    reconstruction_by_key: Mapping[str, str] | None = None,
    successor_by_key: Mapping[str, str] | None = None,
) -> tuple[list[ReplaceCallSite], list[ReplaceCallResidual]]:
    """Parse ``text`` as ``rel_path`` and emit type-resolved replace sites."""
    try:
        tree = ast.parse(text, filename=rel_path)
    except SyntaxError as exc:
        return [], [
            ReplaceCallResidual(
                kind="parse_failure",
                path=rel_path,
                line=getattr(exc, "lineno", 0) or 0,
                detail=str(exc),
            )
        ]

    bindings = build_binding_map(tree)
    parents = _build_parents(tree)
    module = _module_key_prefix(rel_path)
    surface = _classify_surface(rel_path)
    sites: list[ReplaceCallSite] = []
    residuals: list[ReplaceCallResidual] = []

    for node in ast.walk(tree):
        if not isinstance(node, ast.Call):
            continue
        is_replace, callee = _is_replace_callee(node.func, bindings)
        if not is_replace:
            continue
        if not node.args:
            residuals.append(
                ReplaceCallResidual(
                    kind="malformed_replace_call",
                    path=rel_path,
                    line=node.lineno,
                    detail="replace call with no positional subject",
                )
            )
            continue

        subject = node.args[0]
        enclosing_class = _ancestor_class(node, parents)
        func = _ancestor_function(node, parents)
        enclosing = _lexical_scope(node, parents)
        inside_successor = bool(
            func is not None and _is_successor_method_name(func.name)
        )
        changed = tuple(kw.arg for kw in node.keywords if kw.arg)

        subject_key: str | None = None
        resolution: str
        if isinstance(subject, ast.Name):
            env: dict[str, str] = {}
            if func is not None:
                env = _collect_type_env(
                    func,
                    bindings=bindings,
                    module=module,
                    enclosing_class=enclosing_class,
                )
            subject_key = env.get(subject.id)
            resolution = "local_type_env" if subject_key else "name_untyped"
        elif isinstance(subject, ast.Attribute):
            subject_key = None
            resolution = "attribute_subject"
        else:
            subject_key = None
            resolution = "complex_subject"

        disposition = (
            disposition_by_key.get(subject_key) if subject_key is not None else None
        )
        reconstruction: str | None = None
        successor: str | None = None
        if subject_key is not None:
            if reconstruction_by_key is not None and subject_key in reconstruction_by_key:
                reconstruction = reconstruction_by_key[subject_key]
            elif disposition is not None:
                try:
                    reconstruction = reconstruction_from_legacy(disposition)
                except ValueError:
                    reconstruction = None
            if successor_by_key is not None:
                successor = successor_by_key.get(subject_key, "NONE")
            else:
                successor = "NONE"
        if subject_key is not None and disposition is None and reconstruction is None:
            resolution = "subject_not_in_census"
        verdict, resolution = _verdict_for(
            subject_key,
            disposition,
            resolution=resolution,
            reconstruction=reconstruction,
        )
        sites.append(
            ReplaceCallSite(
                path=rel_path,
                line=node.lineno,
                surface=surface,
                enclosing=enclosing,
                callee=callee,
                subject_expr=ast.unparse(subject),
                subject_key=subject_key,
                disposition=disposition,
                verdict=verdict,
                resolution=resolution,
                changed_fields=changed,
                inside_successor_method=inside_successor,
                reconstruction=reconstruction,
                successor=successor,
                structural_fingerprint=_stable_ast_fingerprint(node),
            )
        )
        if verdict == "unresolved":
            residuals.append(
                ReplaceCallResidual(
                    kind="unresolved_subject",
                    path=rel_path,
                    line=node.lineno,
                    detail=f"{resolution}; expr={ast.unparse(subject)}",
                )
            )

    return sites, residuals


def scan_file(
    path: Path,
    *,
    repo_root: Path,
    disposition_by_key: Mapping[str, str],
    reconstruction_by_key: Mapping[str, str] | None = None,
    successor_by_key: Mapping[str, str] | None = None,
) -> tuple[list[ReplaceCallSite], list[ReplaceCallResidual]]:
    rel = path.relative_to(repo_root).as_posix()
    try:
        text = path.read_text(encoding="utf-8")
    except OSError as exc:
        return [], [
            ReplaceCallResidual(
                kind="parse_failure", path=rel, line=0, detail=str(exc)
            )
        ]
    return scan_source_text(
        rel_path=rel,
        text=text,
        disposition_by_key=disposition_by_key,
        reconstruction_by_key=reconstruction_by_key,
        successor_by_key=successor_by_key,
    )


def _iter_py_files(root: Path) -> list[Path]:
    if not root.exists():
        return []
    return sorted(p for p in root.rglob("*.py") if p.is_file())


def load_axis_maps(
    *,
    repo_root: Path | None = None,
    register_path: Path | None = None,
    policy_path: Path | None = None,
) -> tuple[dict[str, str], dict[str, str], dict[str, str], list[ClassRecord]]:
    """Return disposition, reconstruction, successor maps plus census records."""
    root = repo_root if repo_root is not None else _REPO_ROOT
    records, _summary, _register = scan_with_register(
        repo_root=root, register_path=register_path
    )
    policy = load_successor_policy_register(policy_path)
    axes = classify_axes(records, policy=policy)
    disposition = {r.key: r.disposition for r in records}
    reconstruction = {a.key: a.reconstruction for a in axes}
    successor = {a.key: a.successor for a in axes}
    return disposition, reconstruction, successor, list(records)


def scan_roots(
    roots: Sequence[Path],
    *,
    repo_root: Path,
    disposition_by_key: Mapping[str, str],
    reconstruction_by_key: Mapping[str, str] | None = None,
    successor_by_key: Mapping[str, str] | None = None,
) -> tuple[list[ReplaceCallSite], list[ReplaceCallResidual]]:
    sites: list[ReplaceCallSite] = []
    residuals: list[ReplaceCallResidual] = []
    for root in roots:
        scan_root = root if root.is_absolute() else repo_root / root
        for path in _iter_py_files(scan_root):
            file_sites, file_residuals = scan_file(
                path,
                repo_root=repo_root,
                disposition_by_key=disposition_by_key,
                reconstruction_by_key=reconstruction_by_key,
                successor_by_key=successor_by_key,
            )
            sites.extend(file_sites)
            residuals.extend(file_residuals)
    return sites, residuals


def kpi_b_illegal_production(
    sites: Sequence[ReplaceCallSite],
) -> list[ReplaceCallSite]:
    """Semantic-profile hard-zero numerator: production forbidden sites."""
    return [
        s
        for s in sites
        if s.surface == "production" and s.verdict == "forbidden"
    ]


def kpi_b_unresolved_production(
    sites: Sequence[ReplaceCallSite],
) -> list[ReplaceCallSite]:
    return [
        s
        for s in sites
        if s.surface == "production" and s.verdict == "unresolved"
    ]


def hard_zero_violations(
    sites: Sequence[ReplaceCallSite],
) -> list[ReplaceCallSite]:
    """Production forbidden + unresolved sites (semantic-cone hard-zero set)."""
    return kpi_b_illegal_production(sites) + kpi_b_unresolved_production(sites)


def successor_debt_sites(
    sites: Sequence[ReplaceCallSite],
) -> list[ReplaceCallSite]:
    """Production sites admitted on reconstruction alone (successor ``NONE``)."""
    return [
        s
        for s in sites
        if s.surface == "production"
        and s.verdict == "admitted"
        and s.successor == "NONE"
    ]


@dataclass(frozen=True, slots=True)
class TransitionalBankRow:
    """One banked successor-debt site identity and its exact multiplicity."""

    path: str
    enclosing: str
    subject_key: str
    structural_fingerprint: str
    multiplicity: int = 1

    @property
    def bank_key(self) -> str:
        return (
            f"{self.path}:{self.enclosing}:admitted:"
            f"{self.subject_key}:ast={self.structural_fingerprint}"
        )


_BANK_ROW_FIELDS = frozenset(
    {"path", "enclosing", "subject_key", "structural_fingerprint", "multiplicity"}
)


def load_transitional_bank(
    path: Path | None = None,
) -> tuple[TransitionalBankRow, ...]:
    bank_path = path if path is not None else _DEFAULT_TRANSITIONAL_BANK
    raw = json.loads(bank_path.read_text(encoding="utf-8"))
    if not isinstance(raw, dict):
        raise TypeError(f"{bank_path}: root must be object")
    if raw.get("schema_id") != TRANSITIONAL_BANK_SCHEMA_ID:
        raise ValueError(
            f"{bank_path}: expected schema_id={TRANSITIONAL_BANK_SCHEMA_ID!r}"
        )
    if raw.get("schema_version") != TRANSITIONAL_BANK_SCHEMA_VERSION:
        raise ValueError(
            f"{bank_path}: expected schema_version={TRANSITIONAL_BANK_SCHEMA_VERSION}"
        )
    rows = raw.get("sites")
    if not isinstance(rows, list):
        raise TypeError(f"{bank_path}: sites must be a list")
    out: list[TransitionalBankRow] = []
    seen: set[str] = set()
    for row in rows:
        if not isinstance(row, dict) or set(row) != _BANK_ROW_FIELDS:
            raise ValueError(
                f"{bank_path}: site row must be an object with exactly "
                f"{sorted(_BANK_ROW_FIELDS)}"
            )
        fingerprint = row["structural_fingerprint"]
        multiplicity = row["multiplicity"]
        if not isinstance(fingerprint, str) or len(fingerprint) != 16 or any(
            char not in "0123456789abcdef" for char in fingerprint
        ):
            raise ValueError(f"{bank_path}: structural_fingerprint must be 16 lowercase hex chars")
        if isinstance(multiplicity, bool) or not isinstance(multiplicity, int) or multiplicity <= 0:
            raise ValueError(f"{bank_path}: multiplicity must be a positive integer")
        bank_row = TransitionalBankRow(
            path=str(row["path"]),
            enclosing=str(row["enclosing"]),
            subject_key=str(row["subject_key"]),
            structural_fingerprint=fingerprint,
            multiplicity=multiplicity,
        )
        if bank_row.bank_key in seen:
            raise ValueError(
                f"{bank_path}: duplicate site identity {bank_row.bank_key!r}; "
                "use one row with explicit multiplicity"
            )
        seen.add(bank_row.bank_key)
        out.append(bank_row)
    return tuple(out)


def unbanked_successor_debt(
    sites: Sequence[ReplaceCallSite],
    bank: Sequence[TransitionalBankRow],
) -> list[ReplaceCallSite]:
    """Successor-debt sites beyond their banked multiplicity (new debt fails)."""
    remaining = Counter({row.bank_key: row.multiplicity for row in bank})
    unbanked: list[ReplaceCallSite] = []
    for site in successor_debt_sites(sites):
        if remaining[site.site_key] > 0:
            remaining[site.site_key] -= 1
            continue
        unbanked.append(site)
    return unbanked


def stale_transitional_rows(
    sites: Sequence[ReplaceCallSite],
    bank: Sequence[TransitionalBankRow],
) -> list[TransitionalBankRow]:
    """Bank rows whose live multiplicity fell below the banked one (must shrink)."""
    live = Counter(site.site_key for site in successor_debt_sites(sites))
    return [row for row in bank if live[row.bank_key] < row.multiplicity]


def transitional_bank_rows(
    sites: Sequence[ReplaceCallSite],
) -> list[TransitionalBankRow]:
    """Exact bank rows for the live successor-debt population."""
    counts: Counter[tuple[str, str, str, str]] = Counter(
        (s.path, s.enclosing, s.subject_key or "", s.structural_fingerprint)
        for s in successor_debt_sites(sites)
    )
    return [
        TransitionalBankRow(
            path=path,
            enclosing=enclosing,
            subject_key=subject_key,
            structural_fingerprint=fingerprint,
            multiplicity=count,
        )
        for (path, enclosing, subject_key, fingerprint), count in sorted(counts.items())
    ]


def write_transitional_bank(
    sites: Sequence[ReplaceCallSite],
    path: Path | None = None,
) -> list[ReplaceCallSite]:
    """Shrink the bank to the live successor debt; an existing bank never grows.

    Returns the unbanked sites that blocked the write (empty on success). The
    bank is seeded only when no bank file exists.
    """
    bank_path = path if path is not None else _DEFAULT_TRANSITIONAL_BANK
    if bank_path.exists():
        unbanked = unbanked_successor_debt(sites, load_transitional_bank(bank_path))
        if unbanked:
            return unbanked
    payload = {
        "schema_id": TRANSITIONAL_BANK_SCHEMA_ID,
        "schema_version": TRANSITIONAL_BANK_SCHEMA_VERSION,
        "_doc": (
            "Shrink-only bank of production dataclasses.replace sites admitted on "
            "reconstruction SAFE alone (successor NONE): PY-124 C dual-clearance "
            "debt. Identity is (path, lexical scope, subject class, call AST "
            "fingerprint) with multiplicity; lines are diagnostic only. New sites "
            "fail; paid-down sites must leave. Exit only by exact constructor, "
            "named owner, or an operation-scoped successor-register row. Shrink: "
            "uv run python scripts/inventory_replace_call_sites.py "
            "--update-transitional-bank"
        ),
        "sites": [asdict(row) for row in transitional_bank_rows(sites)],
    }
    bank_path.write_text(json.dumps(payload, indent=2) + "\n", encoding="utf-8")
    return []


def kpi_c_required_successor_missing(
    sites: Sequence[ReplaceCallSite],
    records: Sequence[ClassRecord],
) -> list[str]:
    """Carrier keys with production illegal sites and no named successor/factory."""
    by_key = {r.key: r for r in records}
    needed: set[str] = set()
    for site in kpi_b_illegal_production(sites):
        if site.subject_key is None:
            continue
        record = by_key.get(site.subject_key)
        if record is None:
            continue
        if record.disposition not in {"NAMED_SUCCESSOR_ONLY", "FACTORY_ONLY"}:
            continue
        if record.named_successor_methods or record.factory_methods:
            continue
        needed.add(site.subject_key)
    return sorted(needed)


def build_payload(
    sites: Sequence[ReplaceCallSite],
    residuals: Sequence[ReplaceCallResidual],
    *,
    records: Sequence[ClassRecord],
    roots: Sequence[Path],
    repo_root: Path,
) -> dict[str, object]:
    illegal = kpi_b_illegal_production(sites)
    unresolved = kpi_b_unresolved_production(sites)
    kpi_c = kpi_c_required_successor_missing(sites, records)
    verdict_counts = dict(sorted(Counter(s.verdict for s in sites).items()))
    surface_counts = dict(sorted(Counter(s.surface for s in sites).items()))
    successor_debt = successor_debt_sites(sites)
    return {
        "schema_id": SCHEMA_ID,
        "schema_version": SCHEMA_VERSION,
        "_doc": (
            "Type-resolved dataclasses.replace call-site inventory. "
            "Admit uses reconstruction=SAFE only; production admitted sites with "
            "successor NONE are banked shrink-only dual-clearance debt."
        ),
        "roots": [
            str(r.relative_to(repo_root)) if r.is_absolute() else str(r) for r in roots
        ],
        "kpi": {
            "B_illegal_generic_replace_call_sites": {
                "forbidden_production_count": len(illegal),
                "unresolved_production_count": len(unresolved),
                "zero_target": "semantic_production_hard_zero",
                "note": (
                    "CI hard-zero on production forbidden+unresolved. Admit is "
                    "reconstruction-SAFE only, not successor clearance."
                ),
            },
            "C_required_successor_missing": {
                "count": len(kpi_c),
                "keys": kpi_c,
                "zero_target": "maintained_caller_needs_only",
            },
        },
        "successor_debt": {
            "production_admitted_successor_none_count": len(successor_debt),
            "subject_counts": dict(
                sorted(Counter(s.subject_key or "" for s in successor_debt).items())
            ),
            "zero_target": "shrink_only_transitional_bank",
        },
        "verdict_counts": verdict_counts,
        "surface_counts": surface_counts,
        "site_count": len(sites),
        "sites": [asdict(s) for s in sites],
        "residuals": [asdict(r) for r in residuals],
    }


def _print_summary(payload: dict[str, object]) -> None:
    kpi_raw = payload.get("kpi")
    if not isinstance(kpi_raw, dict):
        raise TypeError("payload.kpi must be a dict")
    kpi = cast(dict[str, object], kpi_raw)
    b_raw = kpi.get("B_illegal_generic_replace_call_sites")
    c_raw = kpi.get("C_required_successor_missing")
    debt_raw = payload.get("successor_debt")
    if not isinstance(b_raw, dict) or not isinstance(c_raw, dict) or not isinstance(debt_raw, dict):
        raise TypeError("payload.kpi children and successor_debt must be dicts")
    b = cast(dict[str, object], b_raw)
    c = cast(dict[str, object], c_raw)
    debt = cast(dict[str, object], debt_raw)
    print(f"sites={payload.get('site_count')}")
    print(
        f"KPI_B_forbidden_production={b.get('forbidden_production_count')} "
        f"unresolved_production={b.get('unresolved_production_count')}"
    )
    print(f"KPI_C_required_successor_missing={c.get('count')}")
    print(
        "successor_debt_admitted_production="
        f"{debt.get('production_admitted_successor_none_count')}"
    )
    verdict_raw = payload.get("verdict_counts")
    if isinstance(verdict_raw, dict):
        verdicts = cast(dict[str, object], verdict_raw)
        ranked = sorted(
            ((str(k), int(v) if isinstance(v, int) else 0) for k, v in verdicts.items()),
            key=lambda item: (-item[1], item[0]),
        )
        for verdict, n in ranked:
            print(f"  verdict {verdict}: {n}")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--root",
        action="append",
        type=Path,
        help="Scan root (repeatable; default: core + substrate)",
    )
    parser.add_argument(
        "--include-tests",
        action="store_true",
        help="Also scan tests/ (report-only surface)",
    )
    parser.add_argument("--json", action="store_true", help="Emit JSON inventory")
    parser.add_argument(
        "--register",
        type=Path,
        default=None,
        help="Path to replace-safe register JSON",
    )
    parser.add_argument(
        "--check",
        action="store_true",
        help=(
            "Exit non-zero on any semantic-production forbidden/unresolved site, "
            "unbanked successor debt, or stale transitional-bank row"
        ),
    )
    parser.add_argument(
        "--update-transitional-bank",
        action="store_true",
        help=(
            "Shrink the transitional bank to the live successor debt (refuses "
            "growth; seeds only when the bank file is absent)"
        ),
    )
    args = parser.parse_args(argv)
    if args.root and (args.check or args.update_transitional_bank):
        parser.error("--check / --update-transitional-bank use the default production roots")
    roots = list(args.root) if args.root else list(_DEFAULT_PRODUCTION_ROOTS)
    roots = [r if r.is_absolute() else _REPO_ROOT / r for r in roots]
    if args.include_tests:
        roots.append(_REPO_ROOT / "tests")

    disposition_by_key, reconstruction_by_key, successor_by_key, records = (
        load_axis_maps(repo_root=_REPO_ROOT, register_path=args.register)
    )
    sites, residuals = scan_roots(
        roots,
        repo_root=_REPO_ROOT,
        disposition_by_key=disposition_by_key,
        reconstruction_by_key=reconstruction_by_key,
        successor_by_key=successor_by_key,
    )
    payload = build_payload(
        sites,
        residuals,
        records=records,
        roots=roots,
        repo_root=_REPO_ROOT,
    )
    if args.update_transitional_bank:
        blocked = write_transitional_bank(sites)
        if blocked:
            print("refusing to grow the transitional bank:", file=sys.stderr)
            for site in blocked:
                print(f"  {site.path}:{site.line} {site.site_key}", file=sys.stderr)
            return 1
        print(
            f"Wrote {len(successor_debt_sites(sites))} successor-debt sites to "
            f"{_DEFAULT_TRANSITIONAL_BANK}"
        )
        return 0

    if args.json:
        json.dump(payload, sys.stdout, indent=2, sort_keys=True)
        sys.stdout.write("\n")
    else:
        _print_summary(payload)
    if not args.check:
        return 0

    bank = load_transitional_bank()
    failures = 0
    for site in hard_zero_violations(sites):
        failures += 1
        print(
            f"hard-zero: {site.path}:{site.line} {site.verdict} "
            f"{site.subject_key or site.resolution} fields={list(site.changed_fields)}",
            file=sys.stderr,
        )
    for site in unbanked_successor_debt(sites, bank):
        failures += 1
        print(
            f"unbanked successor debt: {site.path}:{site.line} {site.site_key}",
            file=sys.stderr,
        )
    for row in stale_transitional_rows(sites, bank):
        failures += 1
        print(f"stale transitional bank row (shrink): {row.bank_key}", file=sys.stderr)
    if failures:
        return 1
    print("replace_call_site_curtain=CLEAR")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
