#!/usr/bin/env python3
"""Day-one/day-two capability inventories for PY-223 / PY-803 / PY-703.

Three shrink-only gate families in one scanner:

* **dunder** (PY-223): frozen semantic-core dataclass dunders that encode status,
  custom eq/hash, total ordering, and deep-ownership inert population dunders.
* **doc** (PY-803): runtime docstring-as-authority anti-patterns (hard-zero) plus
  a closed allowlist of load-bearing symbols whose docstrings must declare
  required section headers (AST/static inventory only; hard-zero on allowlist).
* **parser** (PY-703): permissive XML/HTML recovery call sites and live-cursor
  export stubs (recovery banked; cursor export hard-zero).

Does not prove semantic correctness, full docstring section coverage beyond the
closed allowlist, or full parser/store boundary audit coverage.
"""

import argparse
import ast
import json
import re
import sys
from collections import Counter
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import cast

from scripts.inventory_ast_bindings import (
    attr_chain,
    build_binding_map,
    is_dataclass_decorator,
    resolve_callee,
    resolve_name,
)

_REPO_ROOT = Path(__file__).resolve().parents[1]

SCHEMA_ID = "lawvm.python_capability_gates"
SCHEMA_VERSION = 2

BASELINE_PATH = Path("tests/data/python_capability_gates_baseline.json")

DUNDER_SCAN_ROOT = "src/lawvm/core"
DOC_SCAN_ROOTS = ("src/lawvm",)
PARSER_SCAN_ROOTS = ("src/lawvm",)

_CANONICAL_XML_PARSE_MODULE = "src/lawvm/core/xml_parse.py"

_GLOBAL_HARD_ZERO_RESIDUAL_KINDS = frozenset({"parse_failure", "unknown_kind"})

GATE_SPECS: dict[str, dict[str, frozenset[str]]] = {
    "dunder": {
        "bankable_kinds": frozenset(
            {
                "status_bool_dunder",
                "custom_eq_hash_dunder",
                "total_ordering_dunder",
                "dataclass_order_true",
                "inert_deep_ownership_dunder",
            }
        ),
        "hard_zero_kinds": frozenset(),
    },
    "doc": {
        "bankable_kinds": frozenset(),
        "hard_zero_kinds": frozenset(
            {
                "docstring_runtime_parse",
                "docstring_identity_hash",
                "doctest_assurance",
                "docstring_codec_generation",
                "docstring_missing_section",
            }
        ),
    },
    "parser": {
        "bankable_kinds": frozenset(
            {
                "permissive_xml_recovery",
                "recovering_parser_ctor",
            }
        ),
        "hard_zero_kinds": frozenset({"live_sqlite_cursor_export"}),
    },
}

KNOWN_KINDS = frozenset(
    kind
    for spec in GATE_SPECS.values()
    for kind in spec["bankable_kinds"] | spec["hard_zero_kinds"]
)

_INERT_LP1_METHODS = frozenset({"__len__", "__iter__"})
_ORDERING_METHODS = frozenset({"__lt__", "__le__", "__gt__", "__ge__"})
_DOC_PARSE_ATTRS = frozenset({("inspect", "getdoc"), ("inspect", "cleandoc")})
_RECOVERING_PARSER_CTORS = frozenset(
    {("etree", "XMLParser"), ("etree", "HTMLParser"), ("lxml.etree", "XMLParser"), ("lxml.etree", "HTMLParser")}
)

# PY-803 day-two: closed allowlist of load-bearing waist/codec/checker symbols.
# Keys use ``module:qualname`` (same shape as LAWVM-PY-CONTRACT-1 pilot binding).
# Values are required section headers per the Python standard §PY-803; ``Args``
# satisfies ``Inputs``. Static AST extraction only — never runtime ``__doc__``.
LOAD_BEARING_DOC_SECTION_REQUIREMENTS: dict[str, frozenset[str]] = {
    "lawvm.core.xml_parse:parse_recovering_lovdata_markup": frozenset(
        {"Subject", "Inputs", "Returns", "Nonclaims"}
    ),
    "lawvm.core.xml_parse:parse_corpus_xml": frozenset({"Returns", "Raises"}),
    "lawvm.core.regex_safety:compile_classifier_regex": frozenset(
        {"Returns", "Raises"}
    ),
    "lawvm.core.compile_metadata_verify:verify_artifact_metadata": frozenset(
        {"Returns"}
    ),
}

_DOC_SECTION_HEADER_RE = re.compile(
    r"^\s*(Subject|Inputs|Args|Returns|Side effects|Raises|Nonclaims|Specification owner)\s*:",
    re.MULTILINE | re.IGNORECASE,
)
_DOC_SECTION_CANONICAL = {
    "subject": "Subject",
    "inputs": "Inputs",
    "args": "Args",
    "returns": "Returns",
    "side effects": "Side effects",
    "raises": "Raises",
    "nonclaims": "Nonclaims",
    "specification owner": "Specification owner",
}


@dataclass(frozen=True, slots=True)
class CapabilityHit:
    gate: str
    kind: str
    path: str
    module: str
    line: int
    label: str
    class_name: str = ""
    snippet: str = ""

    @property
    def site_key(self) -> str:
        label = self.label
        if self.class_name:
            label = f"{self.class_name}:{label}"
        return f"{self.gate}:{self.path}:{self.line}:{self.kind}:{label}"


@dataclass(frozen=True, slots=True)
class CapabilityResidual:
    gate: str
    kind: str
    module: str
    detail: str
    path: str = ""


class CapabilityGatesError(RuntimeError):
    """Raised when a capability gate fails."""


def _ensure_repo_import_path(repo_root: Path) -> None:
    root_text = str(repo_root.resolve())
    if root_text not in sys.path:
        sys.path.insert(0, root_text)


def _path_to_module(path: Path, src_root: Path) -> str:
    rel = path.relative_to(src_root).with_suffix("")
    parts = list(rel.parts)
    if parts and parts[-1] == "__init__":
        parts = parts[:-1]
    return ".".join(parts)


def _snippet(source_lines: list[str], lineno: int) -> str:
    if 1 <= lineno <= len(source_lines):
        return source_lines[lineno - 1].strip()[:240]
    return ""


def _attr_chain(node: ast.AST) -> list[str]:
    return attr_chain(node)


def _call_name(func: ast.expr) -> str:
    if isinstance(func, ast.Name):
        return func.id
    if isinstance(func, ast.Attribute):
        base = _call_name(func.value)
        return f"{base}.{func.attr}" if base else func.attr
    return ""


def _constant_bool(node: ast.expr) -> bool | None:
    if isinstance(node, ast.Constant) and type(node.value) is bool:
        return node.value
    return None


def _decorator_name(deco: ast.expr, bindings: dict[str, str]) -> str:
    if isinstance(deco, ast.Call):
        return resolve_callee(deco.func, bindings)[0]
    return resolve_callee(deco, bindings)[0]


def _dataclass_options(
    decorators: list[ast.expr],
    bindings: dict[str, str],
) -> dict[str, bool | None]:
    opts: dict[str, bool | None] = {
        "dataclass": False,
        "frozen": None,
        "eq": None,
        "order": None,
        "unsafe_hash": None,
    }
    for deco in decorators:
        if not is_dataclass_decorator(deco, bindings):
            continue
        opts["dataclass"] = True
        if not isinstance(deco, ast.Call):
            continue
        for keyword in deco.keywords:
            key = keyword.arg
            if key is None:
                continue
            if key in {"frozen", "eq", "order", "unsafe_hash"}:
                opts[key] = _constant_bool(keyword.value)
    return opts


def _function_raises_type_error(func: ast.FunctionDef) -> bool:
    for node in ast.walk(func):
        if isinstance(node, ast.Raise) and node.exc is not None:
            exc = node.exc
            if isinstance(exc, ast.Call) and _call_name(exc.func) in {"TypeError", "builtins.TypeError"}:
                return True
            if isinstance(exc, ast.Name) and exc.id == "TypeError":
                return True
    return False


def _scan_dunder_class(
    node: ast.ClassDef,
    *,
    rel_path: str,
    module: str,
    source_lines: list[str],
    bindings: dict[str, str],
) -> list[CapabilityHit]:
    opts = _dataclass_options(node.decorator_list, bindings)
    if not opts["dataclass"]:
        return []
    frozen = opts["frozen"] is True
    mapping_protocol = False
    for base in node.bases:
        base_expr = base.value if isinstance(base, ast.Subscript) else base
        canonical_base, _short_base = resolve_callee(base_expr, bindings)
        if canonical_base in {"collections.abc.Mapping", "typing.Mapping"}:
            mapping_protocol = True
            break
    hits: list[CapabilityHit] = []

    if opts["order"] is True:
        hits.append(
            CapabilityHit(
                gate="dunder",
                kind="dataclass_order_true",
                path=rel_path,
                module=module,
                line=node.lineno,
                label="order=True",
                class_name=node.name,
                snippet=_snippet(source_lines, node.lineno),
            )
        )

    custom_eq = False
    custom_hash = False
    ordering = False
    status_bool = False
    inert: set[str] = set()

    for item in node.body:
        if not isinstance(item, ast.FunctionDef):
            continue
        if item.name == "__eq__":
            custom_eq = True
        elif item.name == "__hash__":
            custom_hash = True
        elif item.name in _ORDERING_METHODS:
            ordering = True
        elif item.name == "__bool__":
            if frozen and not _function_raises_type_error(item):
                status_bool = True
        elif item.name in _INERT_LP1_METHODS and frozen and not mapping_protocol:
            inert.add(item.name)

    if frozen and (
        custom_eq
        or custom_hash
        or (opts["eq"] is False and not mapping_protocol)
    ):
        hits.append(
            CapabilityHit(
                gate="dunder",
                kind="custom_eq_hash_dunder",
                path=rel_path,
                module=module,
                line=node.lineno,
                label="custom_eq_or_hash",
                class_name=node.name,
                snippet=_snippet(source_lines, node.lineno),
            )
        )

    if ordering:
        hits.append(
            CapabilityHit(
                gate="dunder",
                kind="total_ordering_dunder",
                path=rel_path,
                module=module,
                line=node.lineno,
                label="ordering_methods",
                class_name=node.name,
                snippet=_snippet(source_lines, node.lineno),
            )
        )

    if status_bool:
        hits.append(
            CapabilityHit(
                gate="dunder",
                kind="status_bool_dunder",
                path=rel_path,
                module=module,
                line=node.lineno,
                label="__bool__",
                class_name=node.name,
                snippet=_snippet(source_lines, node.lineno),
            )
        )

    for method in sorted(inert):
        hits.append(
            CapabilityHit(
                gate="dunder",
                kind="inert_deep_ownership_dunder",
                path=rel_path,
                module=module,
                line=node.lineno,
                label=method,
                class_name=node.name,
                snippet=_snippet(source_lines, node.lineno),
            )
        )

    return hits


def _scan_doc_tree(
    tree: ast.AST,
    *,
    rel_path: str,
    module: str,
    source_lines: list[str],
    bindings: dict[str, str],
) -> list[CapabilityHit]:
    hits: list[CapabilityHit] = []
    seen: set[tuple[int, str]] = set()

    def record(kind: str, label: str, node: ast.AST) -> None:
        lineno = getattr(node, "lineno", 0)
        key = (lineno, kind)
        if key in seen:
            return
        seen.add(key)
        hits.append(
            CapabilityHit(
                gate="doc",
                kind=kind,
                path=rel_path,
                module=module,
                line=lineno,
                label=label,
                snippet=_snippet(source_lines, lineno),
            )
        )

    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                if alias.name == "doctest" or alias.name.startswith("doctest."):
                    record("doctest_assurance", alias.name, node)
        elif isinstance(node, ast.ImportFrom):
            if node.module == "doctest":
                record("doctest_assurance", "doctest", node)
        elif isinstance(node, ast.Call):
            canonical, _short = resolve_callee(node.func, bindings)
            if canonical:
                parts = canonical.rsplit(".", 1)
                if len(parts) == 2 and (parts[0], parts[1]) in _DOC_PARSE_ATTRS:
                    record("docstring_runtime_parse", canonical, node)
            if isinstance(node.func, ast.Name) and resolve_name(node.func.id, bindings) == "hash":
                for arg in node.args:
                    if isinstance(arg, ast.Attribute) and arg.attr == "__doc__":
                        record("docstring_identity_hash", "hash(__doc__)", node)
                    if isinstance(arg, ast.Call):
                        callee = resolve_callee(arg.func, bindings)[0]
                        if callee in {"inspect.getdoc", "getdoc"} or callee.endswith(".getdoc"):
                            record("docstring_identity_hash", "hash(getdoc(...))", node)
    return hits


def _doc_section_headers(docstring: str) -> set[str]:
    found: set[str] = set()
    for match in _DOC_SECTION_HEADER_RE.finditer(docstring):
        raw = match.group(1)
        canonical = _DOC_SECTION_CANONICAL.get(raw.lower(), raw)
        found.add(canonical)
    return found


def _doc_section_satisfied(required: str, present: set[str]) -> bool:
    if required in present:
        return True
    if required == "Inputs" and "Args" in present:
        return True
    return False


def _is_overload_stub(node: ast.AST) -> bool:
    """True for a ``@overload`` / ``@typing.overload`` signature stub."""
    if not isinstance(node, ast.FunctionDef | ast.AsyncFunctionDef):
        return False
    for deco in node.decorator_list:
        if isinstance(deco, ast.Name) and deco.id == "overload":
            return True
        if isinstance(deco, ast.Attribute) and deco.attr == "overload":
            return True
    return False


def _find_ast_node(
    tree: ast.Module, qualname: str
) -> ast.FunctionDef | ast.AsyncFunctionDef | ast.ClassDef | None:
    parts = qualname.split(".")
    if len(parts) == 1:
        for node in tree.body:
            if isinstance(node, ast.FunctionDef | ast.AsyncFunctionDef | ast.ClassDef):
                if node.name == qualname and not _is_overload_stub(node):
                    return node
        return None
    if len(parts) != 2:
        return None
    class_name, member_name = parts
    for node in tree.body:
        if not isinstance(node, ast.ClassDef) or node.name != class_name:
            continue
        for item in node.body:
            if isinstance(item, ast.FunctionDef | ast.AsyncFunctionDef):
                if item.name == member_name and not _is_overload_stub(item):
                    return item
            elif isinstance(item, ast.ClassDef) and item.name == member_name:
                return item
    return None


def _scan_load_bearing_doc_sections(
    repo_root: Path,
    *,
    modules: dict[str, Path],
) -> tuple[list[CapabilityHit], list[CapabilityResidual]]:
    hits: list[CapabilityHit] = []
    residuals: list[CapabilityResidual] = []

    for symbol_key, required_sections in sorted(
        LOAD_BEARING_DOC_SECTION_REQUIREMENTS.items()
    ):
        module_name, _, qualname = symbol_key.partition(":")
        path = modules.get(module_name)
        if path is None:
            residuals.append(
                CapabilityResidual(
                    gate="doc",
                    kind="unknown_kind",
                    module=module_name,
                    detail=f"load-bearing doc allowlist module missing: {symbol_key}",
                    path="",
                )
            )
            continue

        rel_path = str(path.relative_to(repo_root))
        text = path.read_text(encoding="utf-8")
        try:
            parsed = ast.parse(text, filename=rel_path)
        except SyntaxError as exc:
            residuals.append(
                CapabilityResidual(
                    gate="doc",
                    kind="parse_failure",
                    module=module_name,
                    detail=f"{type(exc).__name__}: {str(exc)[:240]}",
                    path=rel_path,
                )
            )
            continue
        if not isinstance(parsed, ast.Module):
            continue
        tree = parsed

        node = _find_ast_node(tree, qualname)
        if node is None:
            hits.append(
                CapabilityHit(
                    gate="doc",
                    kind="docstring_missing_section",
                    path=rel_path,
                    module=module_name,
                    line=1,
                    label=f"{qualname}:symbol_not_found",
                    snippet=symbol_key,
                )
            )
            continue

        docstring = ast.get_docstring(node)
        lineno = getattr(node, "lineno", 1)
        if not docstring:
            for section in sorted(required_sections):
                hits.append(
                    CapabilityHit(
                        gate="doc",
                        kind="docstring_missing_section",
                        path=rel_path,
                        module=module_name,
                        line=lineno,
                        label=f"{qualname}:{section}",
                        snippet=f"missing docstring ({symbol_key})",
                    )
                )
            continue

        present = _doc_section_headers(docstring)
        for section in sorted(required_sections):
            if not _doc_section_satisfied(section, present):
                hits.append(
                    CapabilityHit(
                        gate="doc",
                        kind="docstring_missing_section",
                        path=rel_path,
                        module=module_name,
                        line=lineno,
                        label=f"{qualname}:{section}",
                        snippet=f"missing section {section!r}",
                    )
                )

    return hits, residuals


def _keyword_true(call: ast.Call, name: str) -> bool:
    for keyword in call.keywords:
        if keyword.arg == name and _constant_bool(keyword.value) is True:
            return True
    return False


def _scan_parser_tree(
    tree: ast.AST,
    *,
    rel_path: str,
    module: str,
    source_lines: list[str],
    bindings: dict[str, str],
) -> list[CapabilityHit]:
    hits: list[CapabilityHit] = []
    seen: set[tuple[int, str, str]] = set()

    def record(kind: str, label: str, node: ast.AST) -> None:
        lineno = getattr(node, "lineno", 0)
        key = (lineno, kind, label)
        if key in seen:
            return
        seen.add(key)
        hits.append(
            CapabilityHit(
                gate="parser",
                kind=kind,
                path=rel_path,
                module=module,
                line=lineno,
                label=label,
                snippet=_snippet(source_lines, lineno),
            )
        )

    for node in ast.walk(tree):
        if isinstance(node, ast.FunctionDef | ast.AsyncFunctionDef):
            if rel_path.startswith("src/lawvm/core/") and node.name.startswith("_"):
                continue
            returns = node.returns
            if returns is not None:
                ret_text = ast.unparse(returns)
                if "sqlite3.Cursor" in ret_text or "Iterator[sqlite3.Row" in ret_text:
                    record(
                        "live_sqlite_cursor_export",
                        node.name,
                        node,
                    )
        if not isinstance(node, ast.Call):
            continue
        callee = resolve_callee(node.func, bindings)[0]
        if (
            callee in {"parse_corpus_xml", "lawvm.core.xml_parse.parse_corpus_xml"}
            and _keyword_true(node, "recover")
        ):
            if rel_path == _CANONICAL_XML_PARSE_MODULE:
                continue
            record("permissive_xml_recovery", "parse_corpus_xml(recover=True)", node)
        if callee:
            parts = callee.rsplit(".", 1)
            if len(parts) == 2:
                pair = (parts[0], parts[1])
                short_pair = (resolve_name(parts[0], bindings), parts[1])
                if (
                    pair in _RECOVERING_PARSER_CTORS or short_pair in _RECOVERING_PARSER_CTORS
                ) and _keyword_true(node, "recover"):
                    if rel_path == _CANONICAL_XML_PARSE_MODULE:
                        continue
                    record("recovering_parser_ctor", callee, node)
    return hits


def scan_source(
    *,
    rel_path: str,
    module: str,
    text: str,
    gates: frozenset[str],
) -> tuple[list[CapabilityHit], CapabilityResidual | None]:
    source_lines = text.splitlines()
    try:
        tree = ast.parse(text, filename=rel_path)
    except SyntaxError as exc:
        gate = next(iter(gates)) if len(gates) == 1 else "dunder"
        return [], CapabilityResidual(
            gate=gate,
            kind="parse_failure",
            module=module,
            detail=f"{type(exc).__name__}: {str(exc)[:240]}",
            path=rel_path,
        )

    bindings = build_binding_map(tree)
    hits: list[CapabilityHit] = []
    if "dunder" in gates:
        for node in ast.walk(tree):
            if isinstance(node, ast.ClassDef):
                hits.extend(
                    _scan_dunder_class(
                        node,
                        rel_path=rel_path,
                        module=module,
                        source_lines=source_lines,
                        bindings=bindings,
                    )
                )
    if "doc" in gates:
        hits.extend(
            _scan_doc_tree(
                tree,
                rel_path=rel_path,
                module=module,
                source_lines=source_lines,
                bindings=bindings,
            )
        )
    if "parser" in gates:
        hits.extend(
            _scan_parser_tree(
                tree,
                rel_path=rel_path,
                module=module,
                source_lines=source_lines,
                bindings=bindings,
            )
        )
    return hits, None


def _semantic_core_modules(repo_root: Path) -> dict[str, Path]:
    _ensure_repo_import_path(repo_root)
    from scripts.inventory_python_profile_assignment import build_profile_assignment_report

    src_root = repo_root / "src"
    report = build_profile_assignment_report(repo_root)
    assignments = report.get("assignments")
    if not isinstance(assignments, list):
        raise TypeError("profile assignment report missing assignments list")

    semantic_modules = {
        str(cast(dict[str, object], row)["module"])
        for row in assignments
        if isinstance(row, dict)
        and cast(dict[str, object], row).get("primary_profile") == "semantic"
    }

    selected: dict[str, Path] = {}
    root = repo_root / DUNDER_SCAN_ROOT
    if root.exists():
        for path in sorted(root.rglob("*.py")):
            module = _path_to_module(path, src_root)
            if module not in semantic_modules:
                continue
            selected[module] = path
    return selected


def _modules_under_roots(repo_root: Path, rel_roots: tuple[str, ...]) -> dict[str, Path]:
    src_root = repo_root / "src"
    selected: dict[str, Path] = {}
    for rel_root in rel_roots:
        root = repo_root / rel_root
        if not root.exists():
            continue
        for path in sorted(root.rglob("*.py")):
            module = _path_to_module(path, src_root)
            selected[module] = path
    return selected


def build_capability_gates_report(repo_root: Path | None = None) -> dict[str, object]:
    root = (repo_root or _REPO_ROOT).resolve()

    dunder_modules = _semantic_core_modules(root)
    doc_modules = _modules_under_roots(root, DOC_SCAN_ROOTS)
    parser_modules = _modules_under_roots(root, PARSER_SCAN_ROOTS)

    hits: list[CapabilityHit] = []
    residuals: list[CapabilityResidual] = []

    def scan_modules(modules: dict[str, Path], gates: frozenset[str]) -> None:
        for module, path in sorted(modules.items()):
            rel = str(path.relative_to(root))
            file_hits, parse_residual = scan_source(
                rel_path=rel,
                module=module,
                text=path.read_text(encoding="utf-8"),
                gates=gates,
            )
            hits.extend(file_hits)
            if parse_residual is not None:
                residuals.append(parse_residual)

    scan_modules(dunder_modules, frozenset({"dunder"}))
    scan_modules(doc_modules, frozenset({"doc"}))
    scan_modules(parser_modules, frozenset({"parser"}))

    doc_section_hits, doc_section_residuals = _scan_load_bearing_doc_sections(
        root,
        modules={**doc_modules, **dunder_modules},
    )
    hits.extend(doc_section_hits)
    residuals.extend(doc_section_residuals)

    unknown = [hit for hit in hits if hit.kind not in KNOWN_KINDS]
    for hit in unknown:
        residuals.append(
            CapabilityResidual(
                gate=hit.gate,
                kind="unknown_kind",
                module=hit.module,
                detail=hit.site_key,
                path=hit.path,
            )
        )

    gate_kind_counts: dict[str, dict[str, int]] = {}
    for gate in GATE_SPECS:
        gate_hits = [hit for hit in hits if hit.gate == gate]
        gate_kind_counts[gate] = dict(
            sorted(Counter(hit.kind for hit in gate_hits).items())
        )

    return {
        "schema_id": SCHEMA_ID,
        "schema_version": SCHEMA_VERSION,
        "dunder_scan_root": DUNDER_SCAN_ROOT,
        "doc_scan_roots": list(DOC_SCAN_ROOTS),
        "parser_scan_roots": list(PARSER_SCAN_ROOTS),
        "dunder_semantic_module_count": len(dunder_modules),
        "hit_count": len(hits),
        "gate_kind_counts": gate_kind_counts,
        "hits": [asdict(hit) for hit in sorted(hits, key=lambda item: item.site_key)],
        "residuals": [
            asdict(item)
            for item in sorted(
                residuals,
                key=lambda item: (item.gate, item.kind, item.module, item.detail),
            )
        ],
        "modules_scanned": {
            "dunder": len(dunder_modules),
            "doc": len(doc_modules),
            "parser": len(parser_modules),
        },
    }


def hard_zero_hits(report: dict[str, object]) -> list[dict[str, object]]:
    rows = report.get("hits")
    if not isinstance(rows, list):
        return []
    hard: list[dict[str, object]] = []
    for row in rows:
        if not isinstance(row, dict):
            continue
        row_dict = cast(dict[str, object], row)
        gate = str(row_dict.get("gate", ""))
        kind = str(row_dict.get("kind", ""))
        spec = GATE_SPECS.get(gate)
        if spec is None:
            continue
        if kind in spec["hard_zero_kinds"]:
            hard.append(row_dict)
    return hard


def hard_zero_residuals(report: dict[str, object]) -> list[dict[str, object]]:
    rows = report.get("residuals")
    if not isinstance(rows, list):
        return []
    return [
        cast(dict[str, object], row)
        for row in rows
        if isinstance(row, dict)
        and str(cast(dict[str, object], row).get("kind", "")) in _GLOBAL_HARD_ZERO_RESIDUAL_KINDS
    ]


def bankable_site_keys(report: dict[str, object]) -> set[str]:
    rows = report.get("hits")
    if not isinstance(rows, list):
        return set()
    keys: set[str] = set()
    for row in rows:
        if not isinstance(row, dict):
            continue
        row_dict = cast(dict[str, object], row)
        gate = str(row_dict.get("gate", ""))
        kind = str(row_dict.get("kind", ""))
        spec = GATE_SPECS.get(gate)
        if spec is None or kind not in spec["bankable_kinds"]:
            continue
        path = str(row_dict.get("path", ""))
        line = int(cast(int | str, row_dict.get("line", 0)))
        label = str(row_dict.get("label", ""))
        class_name = str(row_dict.get("class_name", ""))
        if class_name:
            label = f"{class_name}:{label}"
        keys.add(f"{gate}:{path}:{line}:{kind}:{label}")
    return keys


def load_baseline(path: Path) -> dict[str, object]:
    payload = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(payload, dict):
        raise TypeError(f"baseline must be an object: {path}")
    return payload


def baseline_banked_keys(baseline: dict[str, object]) -> set[str]:
    raw = baseline.get("banked_sites")
    if raw is None:
        return set()
    if isinstance(raw, list):
        return {str(item) for item in raw}
    raise TypeError("baseline['banked_sites'] must be a list")


def evaluate_against_baseline(
    report: dict[str, object],
    baseline: dict[str, object],
) -> list[str]:
    violations: list[str] = []
    for row in hard_zero_residuals(report):
        violations.append(
            f"HARD residual {row.get('kind')}: {row.get('module')} {row.get('detail')}"
        )
    for row in hard_zero_hits(report):
        violations.append(
            "HARD capability hit "
            f"{row.get('gate')}/{row.get('kind')}: "
            f"{row.get('path')}:{row.get('line')} {row.get('label')}"
        )
    banked = baseline_banked_keys(baseline)
    current = bankable_site_keys(report)
    for key in sorted(current - banked):
        violations.append(f"NEW bankable site: {key}")
    for key in sorted(banked - current):
        violations.append(f"STALE banked site (shrink baseline): {key}")
    return violations


def assert_capability_gates(
    repo_root: Path | None = None,
    *,
    baseline_path: Path | None = None,
) -> dict[str, object]:
    root = (repo_root or _REPO_ROOT).resolve()
    report = build_capability_gates_report(root)
    path = baseline_path or (root / BASELINE_PATH)
    if not path.exists():
        hard_hits = hard_zero_hits(report)
        hard_residuals = hard_zero_residuals(report)
        unbanked = bankable_site_keys(report)
        if hard_hits or hard_residuals or unbanked:
            raise CapabilityGatesError(
                "Missing capability-gates baseline at "
                f"{path}; hard_hits={len(hard_hits)} "
                f"hard_residuals={len(hard_residuals)} unbanked={len(unbanked)}"
            )
        return report
    baseline = load_baseline(path)
    violations = evaluate_against_baseline(report, baseline)
    if violations:
        sample = "\n".join(f"  {item}" for item in violations[:40])
        extra = ""
        if len(violations) > 40:
            extra = f"\n  ... and {len(violations) - 40} more"
        raise CapabilityGatesError(
            "Python capability gates failed:\n" + sample + extra
        )
    return report


def _default_site_note(site_key: str) -> str:
    if "status_bool_dunder" in site_key and "identity_ledger" in site_key:
        return (
            "deep-ownership bank: IdentityLedger emptiness uses __bool__; migrate to explicit "
            "population predicate or .events field access."
        )
    if "dataclass_order_true" in site_key:
        return (
            "deep-ownership bank: dataclass(order=True) timeline address/event ordering; "
            "replace with named sort keys when timeline ordering contract stabilizes."
        )
    if "inert_deep_ownership_dunder" in site_key:
        return (
            "deep-ownership bank: explicit population __len__/__iter__ on frozen carrier; "
            "documented inert protocol — not replay authority."
        )
    if "permissive_xml_recovery" in site_key or "recovering_parser_ctor" in site_key:
        return (
            "Boundary bank: known-broken source recovery via parse_corpus_xml/recovering "
            "parser; must not silently mint clean semantic input."
        )
    return "Banked day-one capability gate site; pay down or re-bank with owner note."


def baseline_payload(report: dict[str, object]) -> dict[str, object]:
    keys = sorted(bankable_site_keys(report))
    site_notes = {key: _default_site_note(key) for key in keys}
    return {
        "_doc": (
            "Shrink-only banked capability-gate sites for PY-223 dunder, PY-803 "
            "doc anti-patterns (hard-zero kinds must stay empty), PY-803 day-two "
            "load-bearing doc section presence on the closed allowlist, and PY-703 "
            "parser recovery inventory. Target state is hard-zero bankable debt "
            "(empty banked_sites). Regenerate with "
            "`uv run python scripts/inventory_python_capability_gates.py "
            "--update-baseline`. Does not authorize replay or prove full boundary "
            "audit completeness."
        ),
        "schema_id": SCHEMA_ID,
        "schema_version": SCHEMA_VERSION,
        "banked_sites": keys,
        "site_notes": site_notes,
        "gate_kind_counts": report.get("gate_kind_counts", {}),
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, default=_REPO_ROOT)
    parser.add_argument("--out", type=Path, default=None)
    parser.add_argument("--gate", action="store_true")
    parser.add_argument("--baseline", type=Path, default=None)
    parser.add_argument("--update-baseline", action="store_true")
    parser.add_argument("--json", action="store_true", dest="json_output")
    args = parser.parse_args(argv)

    root = args.root.resolve()
    report = build_capability_gates_report(root)
    baseline_path = args.baseline or (root / BASELINE_PATH)

    if args.update_baseline:
        if hard_zero_residuals(report) or hard_zero_hits(report):
            print(
                "Refusing to bank while hard-zero hits/residuals remain:",
                file=sys.stderr,
            )
            for row in hard_zero_hits(report)[:10]:
                print(f"  hit: {row}", file=sys.stderr)
            for row in hard_zero_residuals(report)[:10]:
                print(f"  residual: {row}", file=sys.stderr)
            return 1
        payload = baseline_payload(report)
        banked_sites = cast(list[str], payload["banked_sites"])
        baseline_path.parent.mkdir(parents=True, exist_ok=True)
        baseline_path.write_text(
            json.dumps(payload, indent=2, sort_keys=True) + "\n",
            encoding="utf-8",
        )
        print(
            f"wrote {baseline_path} (banked={len(banked_sites)}, "
            f"counts={payload['gate_kind_counts']})"
        )
        return 0

    if args.gate:
        try:
            assert_capability_gates(root, baseline_path=baseline_path)
        except CapabilityGatesError as exc:
            print(str(exc), file=sys.stderr)
            return 1
        print("capability gates: OK")
        return 0

    if args.out is not None:
        args.out.write_text(
            json.dumps(report, indent=2, sort_keys=True) + "\n",
            encoding="utf-8",
        )
    elif args.json_output:
        print(json.dumps(report, indent=2, sort_keys=True))
    else:
        print(json.dumps(report["gate_kind_counts"], indent=2, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
