"""Static AST extraction of LAWVM-PY-CONTRACT-1 declarations.

Does not import the semantic module under analysis. Does not evaluate
annotations or parse runtime ``__doc__``.
"""

import ast
import re
from pathlib import Path

from lawvm.tools.python_contract.ir import (
    ContractBundle,
    ContractSubject,
    FunctionContract,
    RefinementObligation,
)
from lawvm.tools.python_contract.obligations import (
    EFFECT_SURFACE_TO_ID,
    KNOWN_OBLIGATION_IDS,
)
from lawvm.core.regex_safety import compile_classifier_regex

_CONTRACT_ID_RE = compile_classifier_regex(
    r"^lawvm-contract:\s*([A-Za-z0-9_.@-]+)\s*$",
    re.MULTILINE,
    classifier_id="tools.python_contract.extract.CONTRACT_ID_RE",
    enable_prefilter=True,
)
_SECTION_RE = compile_classifier_regex(
    r"^(requires|ensures|effects|nonclaims):\s*$",
    re.MULTILINE,
    classifier_id="tools.python_contract.extract.SECTION_RE",
    enable_prefilter=False,
)
_ITEM_RE = compile_classifier_regex(
    r"^\s*-\s*([A-Za-z0-9_.-]+)\s*$",
    classifier_id="tools.python_contract.extract.ITEM_RE",
    enable_prefilter=False,
)


class ContractExtractionError(ValueError):
    """Malformed or unknown contract declaration."""


def _module_name_from_path(path: Path, repo_root: Path) -> str:
    rel = path.resolve().relative_to(repo_root.resolve())
    parts = list(rel.with_suffix("").parts)
    if parts[:2] == ["src", "lawvm"]:
        parts = parts[1:]
    return ".".join(parts)


def _parse_contract_docstring(
    docstring: str,
    *,
    module: str,
    qualname: str,
    lineno: int,
) -> FunctionContract | None:
    match = _CONTRACT_ID_RE.search(docstring)
    if match is None:
        return None
    contract_id = match.group(1)
    sections: dict[str, list[str]] = {
        "requires": [],
        "ensures": [],
        "effects": [],
        "nonclaims": [],
    }
    current: str | None = None
    for raw_line in docstring.splitlines():
        line = raw_line.rstrip()
        sec = _SECTION_RE.match(line.strip())
        if sec is not None:
            current = sec.group(1)
            continue
        if current is None:
            continue
        item = _ITEM_RE.match(line)
        if item is None:
            stripped = line.strip()
            if not stripped or stripped.startswith(('"""', "'''")):
                continue
            if stripped.startswith("lawvm-contract:"):
                continue
            raise ContractExtractionError(
                f"{module}:{qualname}:{lineno}: non-item line under {current!r}: {line!r}"
            )
        oid = item.group(1)
        if current == "effects":
            if oid not in EFFECT_SURFACE_TO_ID:
                raise ContractExtractionError(
                    f"{module}:{qualname}:{lineno}: unknown effect surface {oid!r}"
                )
            oid = EFFECT_SURFACE_TO_ID[oid]
        if oid not in KNOWN_OBLIGATION_IDS:
            raise ContractExtractionError(
                f"{module}:{qualname}:{lineno}: unknown obligation id {oid!r}"
            )
        sections[current].append(oid)

    subject = ContractSubject(
        module=module,
        qualname=qualname,
        lineno=lineno,
        contract_id=contract_id,
    )
    return FunctionContract(
        subject=subject,
        requires=tuple(sections["requires"]),
        ensures=tuple(sections["ensures"]),
        effects=tuple(sections["effects"]),
        nonclaims=tuple(sections["nonclaims"]),
    )


def _annotated_refined_by_ids(node: ast.AST) -> list[str]:
    found: list[str] = []
    if not isinstance(node, ast.Subscript):
        return found
    value = node.value
    if not isinstance(value, ast.Name) or value.id != "Annotated":
        return found
    slice_node = node.slice
    elts: list[ast.AST]
    if isinstance(slice_node, ast.Tuple):
        elts = list(slice_node.elts)
    else:
        elts = [slice_node]
    for elt in elts[1:]:
        if not isinstance(elt, ast.Call):
            continue
        func = elt.func
        name = None
        if isinstance(func, ast.Name):
            name = func.id
        elif isinstance(func, ast.Attribute):
            name = func.attr
        if name != "RefinedBy":
            continue
        rule_id: str | None = None
        if elt.args and isinstance(elt.args[0], ast.Constant) and isinstance(
            elt.args[0].value, str
        ):
            rule_id = elt.args[0].value
        for kw in elt.keywords:
            if kw.arg == "rule_id" and isinstance(kw.value, ast.Constant):
                if isinstance(kw.value.value, str):
                    rule_id = kw.value.value
        if rule_id is None:
            raise ContractExtractionError(
                f"RefinedBy at line {getattr(elt, 'lineno', '?')} needs a string rule_id"
            )
        if rule_id not in KNOWN_OBLIGATION_IDS:
            raise ContractExtractionError(f"unknown RefinedBy rule_id {rule_id!r}")
        found.append(rule_id)
    return found


def extract_contracts_from_source(
    source: str,
    *,
    module: str,
    path: str | None = None,
) -> ContractBundle:
    try:
        tree = ast.parse(source, filename=path or module)
    except SyntaxError as exc:
        raise ContractExtractionError(f"parse failure in {module}: {exc}") from exc

    functions: list[FunctionContract] = []
    refinements: list[RefinementObligation] = []
    diagnostics: list[str] = []

    for node in tree.body:
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            doc = ast.get_docstring(node)
            if doc:
                contract = _parse_contract_docstring(
                    doc,
                    module=module,
                    qualname=node.name,
                    lineno=node.lineno,
                )
                if contract is not None:
                    functions.append(contract)
        if isinstance(node, ast.ClassDef):
            for child in node.body:
                if isinstance(child, (ast.FunctionDef, ast.AsyncFunctionDef)):
                    doc = ast.get_docstring(child)
                    if not doc:
                        continue
                    qualname = f"{node.name}.{child.name}"
                    contract = _parse_contract_docstring(
                        doc,
                        module=module,
                        qualname=qualname,
                        lineno=child.lineno,
                    )
                    if contract is not None:
                        functions.append(contract)

        if isinstance(node, ast.AnnAssign) and node.annotation is not None:
            target = "<ann>"
            if isinstance(node.target, ast.Name):
                target = node.target.id
            for rule_id in _annotated_refined_by_ids(node.annotation):
                refinements.append(
                    RefinementObligation(rule_id=rule_id, target=f"{module}:{target}")
                )

        if isinstance(node, ast.Assign):
            if (
                len(node.targets) == 1
                and isinstance(node.targets[0], ast.Name)
                and isinstance(node.value, ast.Subscript)
            ):
                alias = node.targets[0].id
                for rule_id in _annotated_refined_by_ids(node.value):
                    refinements.append(
                        RefinementObligation(
                            rule_id=rule_id, target=f"{module}:{alias}"
                        )
                    )

    return ContractBundle(
        functions=tuple(functions),
        refinements=tuple(refinements),
        diagnostics=tuple(diagnostics),
    )


def extract_contracts_from_path(path: Path, *, repo_root: Path) -> ContractBundle:
    source = path.read_text(encoding="utf-8")
    module = _module_name_from_path(path, repo_root)
    return extract_contracts_from_source(source, module=module, path=str(path))
