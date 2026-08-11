#!/usr/bin/env python3
"""Inventory UK ``LegalAddress`` construction and enforce a ratchet.

The inventory is a static audit projection, not a replay parser.  It records
which constructor sites carry a root/ordinal explicitly and flags path-only
rebuilds or newly introduced dynamic constructors for review before they can
reach the executable UK waist.
"""

from __future__ import annotations

import argparse
import ast
from dataclasses import asdict, dataclass
import hashlib
import json
from pathlib import Path
from typing import Iterable


SCHEMA = "lawvm.uk_legal_address_inventory.v1"
DEFAULT_CATALOG = Path("notes/UK_LEGAL_ADDRESS_INVENTORY.json")
DEFAULT_ROOTS = (
    Path("src/lawvm/uk_legislation"),
    Path("src/lawvm/tools"),
)


@dataclass(frozen=True, slots=True)
class UKLegalAddressSite:
    site_id: str
    path: str
    line: int
    column: int
    owner: str
    function: str
    path_shape: str
    root_shape: str
    ordinal_shape: str
    classification: str
    review_reason: str

    def to_dict(self) -> dict[str, object]:
        return asdict(self)


def _relative(path: Path, repo_root: Path) -> str:
    return path.resolve().relative_to(repo_root.resolve()).as_posix()


def _shape(node: ast.AST | None) -> str:
    if node is None:
        return "omitted"
    if isinstance(node, ast.Constant):
        if isinstance(node.value, str):
            return "literal_string"
        return "literal"
    if isinstance(node, (ast.Tuple, ast.List)):
        return "literal_sequence"
    if isinstance(node, ast.Attribute):
        if node.attr == "path":
            return "derived_path_attribute"
        if node.attr == "root":
            return "derived_root_attribute"
        return "attribute"
    if isinstance(node, ast.Call):
        return "call"
    if isinstance(node, ast.Name):
        return "dynamic_name"
    return "dynamic_expression"


def _keyword(call: ast.Call, name: str) -> ast.AST | None:
    for keyword in call.keywords:
        if keyword.arg == name:
            return keyword.value
    return None


def _is_legal_address_call(call: ast.Call) -> bool:
    function = call.func
    return isinstance(function, ast.Name) and function.id == "LegalAddress" or (
        isinstance(function, ast.Attribute) and function.attr == "LegalAddress"
    )


def _classification(
    *,
    path: Path,
    path_shape: str,
    root_shape: str,
    ordinal_shape: str,
) -> tuple[str, str]:
    if path_shape == "derived_path_attribute" and root_shape == "omitted":
        return (
            "forbidden_derived_rebuild",
            "LegalAddress is rebuilt from an existing .path without an explicit root",
        )
    if path_shape == "derived_path_attribute" and ordinal_shape == "omitted":
        return (
            "forbidden_derived_rebuild",
            "LegalAddress is rebuilt from an existing .path without preserving sparse ordinals",
        )
    if path_shape == "derived_path_attribute" and root_shape not in {
        "literal_string",
        "derived_root_attribute",
    }:
        return (
            "forbidden_derived_rebuild",
            "LegalAddress derived identity must carry an explicit or preserved root",
        )
    if path_shape == "derived_path_attribute":
        return (
            "typed_coordinate_replacement",
            "derived address preserves root and sparse ordinals at the typed seam",
        )
    if path_shape in {"dynamic_name", "dynamic_expression", "call"} or root_shape in {
        "dynamic_name",
        "dynamic_expression",
        "call",
    }:
        return (
            "intentional_dynamic_source_witness",
            "dynamic constructor is retained as a reviewed source/projection seam",
        )
    if path.name in {"target_parser.py", "addressing.py", "canonicalize.py"}:
        return "primary_parse_constructor", "frontend parser/address canonicalizer owns construction"
    if root_shape == "literal_string":
        return "typed_coordinate_replacement", "constructor carries an explicit compartment root"
    return "intentional_rootless_source_witness", "rootless body/default address is explicit at this source seam"


class _AddressVisitor(ast.NodeVisitor):
    def __init__(
        self,
        *,
        source_path: Path,
        relative: str,
        sites: list[UKLegalAddressSite],
    ) -> None:
        self.source_path = source_path
        self.relative = relative
        self.sites = sites
        self.owner_stack: list[str] = []
        self._call_ordinal = 0

    def visit_FunctionDef(self, node: ast.FunctionDef) -> None:
        self.owner_stack.append(node.name)
        self.generic_visit(node)
        self.owner_stack.pop()

    def visit_AsyncFunctionDef(self, node: ast.AsyncFunctionDef) -> None:
        self.owner_stack.append(node.name)
        self.generic_visit(node)
        self.owner_stack.pop()

    def visit_ClassDef(self, node: ast.ClassDef) -> None:
        self.owner_stack.append(node.name)
        self.generic_visit(node)
        self.owner_stack.pop()

    def visit_Call(self, node: ast.Call) -> None:
        if _is_legal_address_call(node):
            self._call_ordinal += 1
            path_shape = _shape(_keyword(node, "path") or (node.args[0] if node.args else None))
            root_shape = _shape(_keyword(node, "root"))
            ordinal_shape = _shape(_keyword(node, "ordinals"))
            classification, reason = _classification(
                path=self.source_path,
                path_shape=path_shape,
                root_shape=root_shape,
                ordinal_shape=ordinal_shape,
            )
            # The call AST is not an identity: two identical constructors in
            # one function otherwise receive the same digest and one can
            # silently replace the other in the catalogue.  A per-file source
            # ordinal is the smallest deterministic discriminator for this
            # static audit projection; it is not used as a legal identity.
            site_id = hashlib.sha256(
                f"{self.relative}:{self._call_ordinal}".encode("utf-8")
            ).hexdigest()[:20]
            self.sites.append(
                UKLegalAddressSite(
                    site_id=site_id,
                    path=self.relative,
                    line=node.lineno,
                    column=node.col_offset,
                    owner=(
                        self.relative.split("/")[1]
                        if self.relative.startswith("src/")
                        else "tests"
                    ),
                    function="::".join(self.owner_stack),
                    path_shape=path_shape,
                    root_shape=root_shape,
                    ordinal_shape=ordinal_shape,
                    classification=classification,
                    review_reason=reason,
                )
            )
        self.generic_visit(node)


def inventory_paths(
    paths: Iterable[Path],
    *,
    repo_root: Path,
) -> tuple[UKLegalAddressSite, ...]:
    sites: list[UKLegalAddressSite] = []
    source_candidates = (
        path
        for root in paths
        for path in root.rglob("*.py")
        if root.name != "tools" or path.name.startswith("uk_")
    )
    for source_path in sorted(source_candidates):
        if not source_path.is_file():
            continue
        relative = _relative(source_path, repo_root)
        try:
            tree = ast.parse(source_path.read_text(encoding="utf-8"), filename=relative)
        except (OSError, SyntaxError) as exc:
            raise RuntimeError(f"cannot parse {relative}: {exc}") from exc
        _AddressVisitor(
            source_path=source_path,
            relative=relative,
            sites=sites,
        ).visit(tree)
    return tuple(sorted(sites, key=lambda site: (site.path, site.line, site.column, site.site_id)))


def inventory_violations(
    current: Iterable[UKLegalAddressSite],
    baseline: Iterable[UKLegalAddressSite],
) -> tuple[str, ...]:
    current_rows = tuple(current)
    baseline_rows = tuple(baseline)
    baseline_by_id = {site.site_id: site for site in baseline_rows}
    current_ids = {site.site_id for site in current_rows}
    violations: list[str] = []
    for previous in baseline_rows:
        if previous.site_id not in current_ids:
            violations.append(
                "inventory site disappeared and requires review: "
                f"{previous.path}:{previous.line} ({previous.site_id})"
            )
    for site in current_rows:
        previous = baseline_by_id.get(site.site_id)
        if previous is None:
            if site.classification == "forbidden_derived_rebuild":
                violations.append(f"new forbidden derived rebuild: {site.path}:{site.line}")
            elif site.path_shape in {
                "derived_path_attribute",
                "dynamic_name",
                "dynamic_expression",
                "call",
            } or site.root_shape in {"dynamic_name", "dynamic_expression", "call"}:
                violations.append(f"new dynamic LegalAddress site requires review: {site.path}:{site.line}")
        elif previous.classification != site.classification:
            violations.append(
                f"classification changed for {site.path}:{site.line}: "
                f"{previous.classification} -> {site.classification}"
            )
    return tuple(violations)


def _read_catalog(path: Path) -> tuple[UKLegalAddressSite, ...]:
    data = json.loads(path.read_text(encoding="utf-8"))
    rows = data.get("sites")
    if not isinstance(rows, list):
        raise ValueError("address inventory catalog must contain a sites list")
    return tuple(UKLegalAddressSite(**row) for row in rows)


def _write_catalog(path: Path, sites: tuple[UKLegalAddressSite, ...]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    payload = {
        "schema": SCHEMA,
        "site_count": len(sites),
        "sites": [site.to_dict() for site in sites],
    }
    path.write_text(json.dumps(payload, indent=2, sort_keys=True) + "\n", encoding="utf-8")


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--repo-root", type=Path, default=Path.cwd())
    parser.add_argument("--catalog", type=Path, default=DEFAULT_CATALOG)
    parser.add_argument("--write", action="store_true")
    parser.add_argument("--check", action="store_true")
    args = parser.parse_args()
    roots = tuple(args.repo_root / root for root in DEFAULT_ROOTS)
    sites = inventory_paths(roots, repo_root=args.repo_root)
    if args.write:
        _write_catalog(args.catalog, sites)
    if args.check:
        baseline = _read_catalog(args.catalog)
        violations = inventory_violations(sites, baseline)
        if violations:
            for violation in violations:
                print(f"ERROR: {violation}")
            return 1
        print(f"UK LegalAddress inventory clean: {len(sites)} sites")
    elif not args.write:
        print(json.dumps({"schema": SCHEMA, "site_count": len(sites), "sites": [site.to_dict() for site in sites]}, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
