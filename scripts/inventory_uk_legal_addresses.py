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


SCHEMA = "lawvm.uk_legal_address_inventory.v3"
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
    site_kind: str = "constructor"

    def to_dict(self) -> dict[str, object]:
        return asdict(self)


def _relative(path: Path, repo_root: Path) -> str:
    return path.resolve().relative_to(repo_root.resolve()).as_posix()


def _shape(node: ast.AST | None) -> str:
    if node is None:
        return "omitted"
    if isinstance(node, ast.Constant):
        if node.value is None:
            return "literal_none"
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
        # A site id is a static-audit discriminator, not a legal identity.
        # It still must survive insertion of an unrelated constructor before
        # it: a file-global call ordinal made the ratchet report false
        # reclassifications whenever a new typed carrier was added.  Use the
        # normalized AST shape and the owning function as the primary
        # discriminator, with an occurrence count only for genuinely
        # indistinguishable duplicate expressions in the same owner.
        self._signature_occurrences: dict[tuple[str, str, str], int] = {}

    def _stable_site_id(self, node: ast.AST, *, site_kind: str) -> str:
        function = "::".join(self.owner_stack)
        signature = ast.dump(node, annotate_fields=True, include_attributes=False)
        key = (site_kind, function, signature)
        occurrence = self._signature_occurrences.get(key, 0)
        self._signature_occurrences[key] = occurrence + 1
        return hashlib.sha256(
            f"{self.relative}:{site_kind}:{function}:{signature}:{occurrence}".encode(
                "utf-8"
            )
        ).hexdigest()[:20]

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
            path_shape = _shape(_keyword(node, "path") or (node.args[0] if node.args else None))
            root_shape = _shape(_keyword(node, "root"))
            ordinal_shape = _shape(_keyword(node, "ordinals"))
            classification, reason = _classification(
                path=self.source_path,
                path_shape=path_shape,
                root_shape=root_shape,
                ordinal_shape=ordinal_shape,
            )
            site_id = self._stable_site_id(node, site_kind="constructor")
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
                    site_kind="constructor",
                )
            )
        elif self._is_address_replacement_call(node):
            self._record_address_replacement(node)
        elif self._is_address_identity_projection_call(node):
            self._record_projection(
                node,
                reason="typed identity-token projection preserves root and sparse ordinals",
            )
        elif self._is_path_projection_call(node):
            self._record_projection(node, reason="path-only string projection")
        self.generic_visit(node)

    def visit_Dict(self, node: ast.Dict) -> None:
        path_values = tuple(
            value
            for key, value in zip(node.keys, node.values, strict=True)
            if isinstance(key, ast.Constant)
            and key.value == "path"
            and _contains_path_attribute(value)
        )
        if path_values:
            has_root = any(
                isinstance(key, ast.Constant) and key.value == "root"
                for key in node.keys
            )
            has_ordinals = any(
                isinstance(key, ast.Constant) and key.value == "ordinals"
                for key in node.keys
            )
            reason = (
                "typed address projection carries path, root, and ordinals"
                if has_root and has_ordinals
                else "path-only serialization/projection is non-authoritative"
            )
            self._record_projection(node, reason=reason)
        self.generic_visit(node)

    @staticmethod
    def _is_address_replacement_call(node: ast.Call) -> bool:
        """Recognize dataclass replacement seams that rewrite an address path."""

        function = node.func
        function_name = (
            function.id
            if isinstance(function, ast.Name)
            else function.attr
            if isinstance(function, ast.Attribute)
            else ""
        )
        if function_name not in {"dc_replace", "replace"}:
            return False
        return any(keyword.arg == "path" for keyword in node.keywords)

    @staticmethod
    def _is_path_projection_call(node: ast.Call) -> bool:
        """Recognize narrow path-to-string projections, not semantic path use."""

        function = node.func
        function_name = (
            function.attr
            if isinstance(function, ast.Attribute)
            else function.id
            if isinstance(function, ast.Name)
            else ""
        )
        return function_name == "join" and _contains_path_attribute(node)

    @staticmethod
    def _is_address_identity_projection_call(node: ast.Call) -> bool:
        """Recognize typed address identity-token projections.

        The token is an evidence/event identity projection, not a replay
        address.  Recording it separately makes the audit prove that every
        caller uses the ordinal-preserving token rather than ``str(address)``.
        """

        function = node.func
        function_name = (
            function.attr
            if isinstance(function, ast.Attribute)
            else function.id
            if isinstance(function, ast.Name)
            else ""
        )
        return function_name == "legal_address_identity_token"

    def _record_projection(self, node: ast.Call | ast.Dict, *, reason: str) -> None:
        site_id = self._stable_site_id(node, site_kind="projection")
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
                path_shape="derived_path_attribute",
                root_shape="serialized_root_field" if "root" in reason else "omitted",
                ordinal_shape=(
                    "serialized_ordinal_field" if "ordinals" in reason else "omitted"
                ),
                classification="projection_only",
                review_reason=reason,
                site_kind="projection",
            )
        )

    def _record_address_replacement(self, node: ast.Call) -> None:
        path_node = _keyword(node, "path")
        root_node = _keyword(node, "root")
        ordinal_node = _keyword(node, "ordinals")
        path_shape = _shape(path_node)
        root_shape = (
            _shape(root_node)
            if root_node is not None
            else "preserved_by_replacement"
        )
        ordinal_shape = (
            _shape(ordinal_node)
            if ordinal_node is not None
            else "preserved_by_replacement"
        )
        if root_shape == "literal_none":
            classification = "forbidden_derived_rebuild"
            reason = "address replacement explicitly clears the compartment root"
        elif ordinal_shape == "literal_none":
            classification = "forbidden_derived_rebuild"
            reason = "address replacement explicitly clears sparse ordinals"
        else:
            classification = "typed_coordinate_replacement"
            reason = (
                "dataclass address replacement preserves the source root and "
                "sparse ordinals unless explicitly rewritten"
            )
        site_id = self._stable_site_id(node, site_kind="address_replacement")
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
                site_kind="address_replacement",
            )
        )


def _contains_path_attribute(node: ast.AST) -> bool:
    return any(
        isinstance(candidate, ast.Attribute) and candidate.attr == "path"
        for candidate in ast.walk(node)
    )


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
    if data.get("schema") != SCHEMA:
        raise ValueError(
            f"address inventory catalog schema {data.get('schema')!r} does not match {SCHEMA!r}"
        )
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
