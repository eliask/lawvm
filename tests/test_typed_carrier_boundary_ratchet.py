"""Typed-carrier phase-boundary registry + plane-noncollapse static check.

The boundary registry generalises the single-predicate
``test_authority_boundary_ratchet`` from
"only ``is_blocking_compile_record`` must take the typed ``CompileRecord``" to a
tree-wide ban on NEW *untyped carriers crossing a semantic phase boundary*. A
"phase-boundary function" is defined pragmatically as a PUBLIC function (no
leading underscore) in ``src/lawvm/{core,finland}`` — these are the functions a
later stage calls across a stage seam. Their signatures are where one stage hands
a value to the next, so an untyped carrier there is exactly a silent
plane/identity erosion (AGENTS.md §1.9). Banned, per-class-counted, and
classified by exact live registry rows:

  * a parameter / return annotated ``dict[str, object]`` / ``dict[str, Any]``
  * a parameter / return annotated bare ``object``
  * a parameter / return annotated as an exact unconstrained type parameter
    (generic spelling does not close an otherwise open carrier)
  * a return annotated ``tuple[...]`` of arity > 2 (a positional carrier wider
    than a pair — a record that should be a named type)
  * a ``getattr(...)`` call inside a public function body (dynamic attribute
    access erodes the typed carrier)

The approved-adapter and semantic-debt registries are explicit review
accounts. A hit's semantic identity is the relative source path, qualified
lexical symbol, kind, and (when a symbol has structurally distinct same-kind
hits) a stable AST fingerprint. Truly identical declarations retain one
identity and are accounted for by explicit multiplicity. Source line is
retained only as diagnostic evidence. Approved adapters are local, witnessed
exceptions only; debt rows are residuals and are not compliance. The
unclassified-hit ceiling remains zero.

Plane-noncollapse: the cheapest *sound static* form of "no value carries
two operational planes (surface AND legal-state authority)". Every *defaulted*
dataclass field named ``effect_execution_authorization`` MUST default to the literal ``False``
and every ``surface_only`` field MUST default to the literal ``True``. A surface
carrier that defaults ``effect_execution_authorization=True`` (or ``surface_only=False``) has
collapsed the surface and legal-state planes into one value at the type level —
the canonical plane-collapse violation. A field with NO default is a required field on a
legal-state/authority record (its value is computed, e.g.
``ExecutionAuthorization.effect_execution_authorization``) — not a surface carrier and not a
collapse; it is exempt. A non-literal default cannot be proven safe and is
flagged. (A full "no field used as two planes anywhere"
proof needs whole-program dataflow; this default-direction invariant is the
defensible static core. See ``_PLANE_LIMITATION``.)
"""
import ast
import json
from collections import Counter
from collections.abc import Callable
from pathlib import Path
from typing import Mapping, Sequence, TypedDict, cast

import pytest

from tests.typed_projection_exception_account import (
    DEBT_REGISTRY_SCHEMA_ID,
    REGISTRY_IDENTITY_SPEC,
    REGISTRY_SCHEMA_ID,
    load_registry_document,
    stable_carrier_fingerprint,
)

class _CarrierScan(TypedDict):
    counts: dict[str, int]
    hits: list[dict[str, object]]
    parse_error: bool


class _RegistryRow(TypedDict):
    file: str
    symbol: str
    line: int
    kind: str
    fingerprint: str
    multiplicity: int
    category: str
    semantic_owner: str
    rationale: str
    witness_test: str
    deletion_trigger: str


class _WitnessGroup(TypedDict):
    witness_test: str
    marker: str
    witness_mode: str


class _WitnessRow(TypedDict):
    key: str
    group: str
    witness_target: str


class _PlaneRec(TypedDict):
    field: str
    line: int
    default: object

_REPO_ROOT = Path(__file__).resolve().parents[1]
_BASELINE_PATH = "tests/data/typed_carrier_boundary_ratchet_baseline.json"
_APPROVED_REGISTRY_PATH = "tests/data/typed_carrier_boundary_approved_adapters.json"
_DEBT_REGISTRY_PATH = "tests/data/typed_carrier_boundary_semantic_debt.json"
_WITNESS_MANIFEST_PATH = "tests/data/typed_carrier_boundary_witness_manifest.json"
_SCAN_ROOTS = ("src/lawvm/core", "src/lawvm/finland")
_APPROVED_REGISTRY_CAP = 22
_DEBT_REGISTRY_CAP = 0
_IDENTITY_SCHEMA = REGISTRY_IDENTITY_SPEC
_APPROVED_IDENTITY_LOCK = frozenset(
    {
        ("src/lawvm/core/projection_rows.py", "require_string_tuple", "bare_object", "ce472bdb3c9e94c4"),
        ("src/lawvm/core/projection_rows.py", "require_mapping_string", "bare_object", "ce472bdb3c9e94c4"),
        ("src/lawvm/core/projection_rows.py", "require_string_key_mapping", "bare_object", "ce472bdb3c9e94c4"),
        ("src/lawvm/core/projection_rows.py", "require_mapping_rows", "bare_object", "ce472bdb3c9e94c4"),
        ("src/lawvm/core/projection_rows.py", "require_typed_rows", "bare_object", "ce472bdb3c9e94c4"),
        ("src/lawvm/core/projection_rows.py", "require_typed_sequence", "bare_object", "ce472bdb3c9e94c4"),
        ("src/lawvm/finland/he_johtolause_tagger.py", "TagRow.to_wire", "dict_str_object", "a6764eee8c54d5ba"),
        ("src/lawvm/finland/he_payload_verdict_store.py", "VerdictRow.to_wire", "dict_str_object", "a6764eee8c54d5ba"),
        ("src/lawvm/finland/johtolause/fallback_coverage_census.py", "FallbackParentReplayImpact.to_coverage_report_dict", "dict_str_object", "a6764eee8c54d5ba"),
        ("src/lawvm/finland/johtolause/fallback_coverage_census.py", "FallbackReplayImpactRow.to_coverage_report_dict", "dict_str_object", "a6764eee8c54d5ba"),
        ("src/lawvm/finland/johtolause/grammar/diff.py", "surface_node_wire_dict", "dict_str_object", "a6764eee8c54d5ba"),
        ("src/lawvm/finland/johtolause/grammar/diff.py", "surface_clause_wire_dict", "dict_str_object", "a6764eee8c54d5ba"),
        ("src/lawvm/finland/oracle_classify_impl.py", "main", "getattr_call", "25ab1cc886b5cd1b"),
        ("src/lawvm/finland/oracle_classify_impl.py", "main", "getattr_call", "57eef1af30efaedf"),
        ("src/lawvm/finland/oracle_classify_impl.py", "main", "getattr_call", "3e3f566060382189"),
        ("src/lawvm/finland/oracle_classify_impl.py", "main", "getattr_call", "6912d9835f3ec0cc"),
        ("src/lawvm/finland/oracle_classify_impl.py", "main", "getattr_call", "45c3ea4b77f1a3f3"),
        ("src/lawvm/finland/oracle_classify_impl.py", "main", "getattr_call", "b71f3ccdc56d2687"),
        ("src/lawvm/finland/oracle_classify_impl.py", "main", "getattr_call", "5fdb072866e241ba"),
        ("src/lawvm/finland/oracle_classify_result.py", "ClassifyResult.to_dict", "dict_str_any", "5624106cff62e140"),
        ("src/lawvm/finland/source_formula_carriage.py", "attach_source_formula_cleanup_note", "getattr_call", "c6c213e432e92090"),
        ("src/lawvm/finland/source_revision_physical_occurrence.py", "extract_xml_physical_spans.reject", "bare_object", "3aaa0e33270bec82"),
    }
)
_DEBT_IDENTITY_LOCK = frozenset()
_REGISTRY_FIELDS = frozenset(_RegistryRow.__annotations__)
_APPROVED_CATEGORIES = frozenset(
    {
        "local_projection_json",
        "wire_projection",
        "cli_namespace_adapter",
        "diagnostic_compatibility_adapter",
        "third_party_parser_callback",
    }
)
_DEBT_CATEGORIES = frozenset(
    {
        "semantic_parameter",
        "semantic_result",
        "semantic_reflection",
        "semantic_mapping",
        "semantic_comparison",
    }
)

_PLANE_LIMITATION = (
    "The plane check here is the default-direction invariant "
    "(effect_execution_authorization defaults "
    "False, surface_only defaults True). A fully general 'no single value is used "
    "as both a surface fact and a legal-state authority' check needs whole-program "
    "dataflow across plane boundaries, which a bounded AST visitor cannot do "
    "soundly; this is the defensible static core, not the complete audit."
)

# Plane construction-site arm — residual (named gap, deliberately NOT a ratchet).
# A construction-site sweep ("a SURFACE carrier built with effect_execution_authorization=True /
# surface_only=False at a call site") is NOT soundly static: distinguishing a
# surface-carrier construction that collapses the plane from a LEGITIMATE
# legal-state authorization (an ExecutionAuthorization whose whole job is to set
# effect_execution_authorization=True) requires resolving the constructed type's PLANE, which
# needs cross-module type resolution a bounded AST cannot do. There are currently no literal
# true/false keyword construction sites in core/finland; the scanner's candidate set is empty.
# That is a current-site fact and a liveness limitation, not a proof that dynamically assembled
# calls cannot exist. The construction-arm test pins both facts honestly.
_PLANE_CONSTRUCTION_RESIDUAL = (
    "Plane construction-site arm is residual: a sound 'surface carrier constructed "
    "with the plane collapsed' check needs cross-module type-plane resolution. The "
    "current core/finland source has no literal true/false keyword construction sites; "
    "the empty candidate set is not a whole-program absence proof. The field-default "
    "core (TestPlaneNonCollapse) is the static ceiling."
)


_CONSTRUCTION_PLANE_LITERALS: dict[str, bool] = {
    "effect_execution_authorization": True,
    "surface_only": False,
}


def _dataclass_is_kw_only(node: ast.ClassDef) -> bool:
    for dec in node.decorator_list:
        if isinstance(dec, ast.Call):
            for kw in dec.keywords:
                if (
                    kw.arg == "kw_only"
                    and isinstance(kw.value, ast.Constant)
                    and kw.value.value is True
                ):
                    return True
    return False


def _positional_field_order(node: ast.ClassDef) -> tuple[str, ...]:
    """Annotated fields of a dataclass body that bind positional constructor args.

    ``ClassVar`` fields, ``field(init=False)`` fields and everything from a
    ``KW_ONLY`` sentinel onward take no positional argument; a class declared
    ``kw_only=True`` has no positional slots at all.
    """
    if _dataclass_is_kw_only(node):
        return ()
    order: list[str] = []
    for stmt in node.body:
        if not (isinstance(stmt, ast.AnnAssign) and isinstance(stmt.target, ast.Name)):
            continue
        ann = ast.unparse(stmt.annotation)
        if "KW_ONLY" in ann:
            break
        if "ClassVar" in ann:
            continue
        value = stmt.value
        if (
            isinstance(value, ast.Call)
            and ast.unparse(value.func).split(".")[-1] == "field"
            and any(
                kw.arg == "init"
                and isinstance(kw.value, ast.Constant)
                and kw.value.value is False
                for kw in value.keywords
            )
        ):
            continue
        order.append(stmt.target.id)
    return tuple(order)


def _plane_carrier_field_orders(source: str) -> dict[str, list[tuple[str, ...]]]:
    """Positional field order of every class that declares a plane field."""
    orders: dict[str, list[tuple[str, ...]]] = {}
    for node in ast.walk(ast.parse(source)):
        if not isinstance(node, ast.ClassDef):
            continue
        order = _positional_field_order(node)
        if any(name in _CONSTRUCTION_PLANE_LITERALS for name in order):
            orders.setdefault(node.name, []).append(order)
    return orders


def _construction_sites_from_source(
    relative_path: str,
    source: str,
    field_orders: Mapping[str, Sequence[tuple[str, ...]]] | None = None,
) -> list[dict[str, object]]:
    """Find literal plane-collapsing construction arguments in one source unit.

    A keyword argument is matched by name.  A positional argument is bound to
    the plane field at its index in the constructed class's dataclass field
    order (``field_orders``, defaulting to the classes declared in ``source``).
    """
    if field_orders is None:
        field_orders = _plane_carrier_field_orders(source)
    tree = ast.parse(source)
    sites: list[dict[str, object]] = []

    def record(node: ast.Call, name: str, positional: bool) -> None:
        sites.append(
            {
                "file": relative_path,
                "line": node.lineno,
                "kw": f"{name}={_CONSTRUCTION_PLANE_LITERALS[name]}",
                **({"positional": True} if positional else {}),
            }
        )

    for node in ast.walk(tree):
        if not isinstance(node, ast.Call):
            continue
        for kw in node.keywords:
            if (
                kw.arg in _CONSTRUCTION_PLANE_LITERALS
                and isinstance(kw.value, ast.Constant)
                and kw.value.value is _CONSTRUCTION_PLANE_LITERALS[kw.arg]
            ):
                record(node, kw.arg, False)
        func = node.func
        callee = (
            func.id
            if isinstance(func, ast.Name)
            else func.attr
            if isinstance(func, ast.Attribute)
            else None
        )
        for order in field_orders.get(callee or "", ()):
            for index, arg in enumerate(node.args):
                if isinstance(arg, ast.Starred):
                    break
                if index >= len(order):
                    break
                name = order[index]
                if (
                    name in _CONSTRUCTION_PLANE_LITERALS
                    and isinstance(arg, ast.Constant)
                    and arg.value is _CONSTRUCTION_PLANE_LITERALS[name]
                ):
                    record(node, name, True)
    return sites


def _replay_true_construction_sites(repo_root: Path) -> list[dict[str, object]]:
    """Return literal construction candidates over core/finland.

    This is observation-only: soundness needs type-plane resolution, so it is
    not wired as a compliance ratchet.
    """
    sources: dict[str, str] = {}
    for rel in _SCAN_ROOTS:
        for path in sorted((repo_root / rel).rglob("*.py")):
            sources[str(path.relative_to(repo_root))] = path.read_text(encoding="utf-8")
    field_orders: dict[str, list[tuple[str, ...]]] = {}
    for source in sources.values():
        for name, orders in _plane_carrier_field_orders(source).items():
            field_orders.setdefault(name, []).extend(orders)
    sites: list[dict[str, object]] = []
    for rel_path, source in sources.items():
        sites.extend(_construction_sites_from_source(rel_path, source, field_orders))
    return sites


# ---------------------------------------------------------------------------
# Typed-carrier phase-boundary AST scan
# ---------------------------------------------------------------------------


def _ann_carrier_kind(
    node: ast.expr | None,
    *,
    unconstrained_type_parameters: frozenset[str] = frozenset(),
) -> str | None:
    """Classify an annotation as an untyped carrier, else None."""
    if node is None:
        return None
    if isinstance(node, ast.Name) and node.id in unconstrained_type_parameters:
        return "unconstrained_generic"
    if isinstance(node, ast.Name) and node.id == "object":
        return "bare_object"
    if isinstance(node, ast.Subscript):
        base = node.value
        base_id = base.id if isinstance(base, ast.Name) else None
        if base_id in ("dict", "Dict"):
            sl = node.slice
            elts = sl.elts if isinstance(sl, ast.Tuple) else []
            if len(elts) == 2 and isinstance(elts[0], ast.Name) and elts[0].id == "str":
                val = elts[1]
                if isinstance(val, ast.Name) and val.id == "object":
                    return "dict_str_object"
                if isinstance(val, ast.Name) and val.id == "Any":
                    return "dict_str_any"
                # Attribute form ``typing.Any``
                if isinstance(val, ast.Attribute) and val.attr == "Any":
                    return "dict_str_any"
    return None


def _return_tuple_arity_gt2(node: ast.expr | None) -> bool:
    """A return annotated ``tuple[A, B, C, ...]`` with > 2 fixed members
    (variadic ``tuple[X, ...]`` excluded)."""
    if not isinstance(node, ast.Subscript):
        return False
    base = node.value
    if not (isinstance(base, ast.Name) and base.id in ("tuple", "Tuple")):
        return False
    sl = node.slice
    if not isinstance(sl, ast.Tuple):
        return False
    elts = sl.elts
    if any(isinstance(e, ast.Constant) and e.value is Ellipsis for e in elts):
        return False
    return len(elts) > 2


def _is_public(name: str) -> bool:
    return not name.startswith("_")


class _CarrierVisitor(ast.NodeVisitor):
    """Counts boundary hits and records their lexical owner.

    The owner is the complete lexical symbol path (classes and functions), not
    merely the final function name.  Body scanning deliberately stops at a
    nested function/class so a hit is owned exactly once by its nearest
    enclosing function.  This keeps the identity independent of source line
    numbers while retaining the line as diagnostic evidence.
    """

    def __init__(self) -> None:
        self.counts: dict[str, int] = {
            "bare_object": 0,
            "dict_str_object": 0,
            "dict_str_any": 0,
            "tuple_return_gt2": 0,
            "getattr_call": 0,
            "unconstrained_generic": 0,
        }
        self.hits: list[dict[str, object]] = []
        self._symbol_stack: list[str] = []

    @property
    def _qualified_symbol(self) -> str:
        return ".".join(self._symbol_stack)

    def _append_hit(
        self,
        *,
        symbol: str,
        line: int,
        kind: str,
        role: str,
        node: ast.AST | None,
    ) -> None:
        self.counts[kind] += 1
        self.hits.append(
            {
                "fn": symbol,
                "line": line,
                "kind": kind,
                "fingerprint": stable_carrier_fingerprint(kind, role, node),
            }
        )

    def _visit_func(self, node: ast.FunctionDef | ast.AsyncFunctionDef) -> None:
        if not _is_public(node.name):
            # Still descend for nested public funcs / getattr only inside public.
            return
        symbol = self._qualified_symbol
        unconstrained_type_parameters = frozenset(
            parameter.name
            for parameter in node.type_params
            if isinstance(parameter, ast.TypeVar)
            and parameter.bound is None
            and parameter.default_value is None
        )
        a = node.args
        params = list(a.args) + list(a.posonlyargs) + list(a.kwonlyargs)
        if a.vararg:
            params.append(a.vararg)
        if a.kwarg:
            params.append(a.kwarg)
        for p in params:
            kind = _ann_carrier_kind(
                p.annotation,
                unconstrained_type_parameters=unconstrained_type_parameters,
            )
            if kind is not None:
                self._append_hit(
                    symbol=symbol,
                    line=node.lineno,
                    kind=kind,
                    role=f"param:{p.arg}",
                    node=p.annotation,
                )
        rk = _ann_carrier_kind(
            node.returns,
            unconstrained_type_parameters=unconstrained_type_parameters,
        )
        if rk is not None:
            self._append_hit(
                symbol=symbol,
                line=node.lineno,
                kind=rk,
                role="return",
                node=node.returns,
            )
        if _return_tuple_arity_gt2(node.returns):
            self._append_hit(
                symbol=symbol,
                line=node.lineno,
                kind="tuple_return_gt2",
                role="return",
                node=node.returns,
            )
        # getattr() in the public function body.  Nested functions and classes
        # are separate lexical owners and are visited by the outer visitor.
        body_visitor = _DirectFunctionBodyVisitor()
        for statement in node.body:
            body_visitor.visit(statement)
        for call in body_visitor.getattr_calls:
            self._append_hit(
                symbol=symbol,
                line=call.lineno,
                kind="getattr_call",
                role="call",
                node=call,
            )

    def visit_FunctionDef(self, node: ast.FunctionDef) -> None:
        self._symbol_stack.append(node.name)
        self._visit_func(node)
        self.generic_visit(node)
        self._symbol_stack.pop()

    def visit_AsyncFunctionDef(self, node: ast.AsyncFunctionDef) -> None:
        self._symbol_stack.append(node.name)
        self._visit_func(node)
        self.generic_visit(node)
        self._symbol_stack.pop()

    def visit_ClassDef(self, node: ast.ClassDef) -> None:
        self._symbol_stack.append(node.name)
        self.generic_visit(node)
        self._symbol_stack.pop()


class _DirectFunctionBodyVisitor(ast.NodeVisitor):
    """Collect body-level ``getattr`` calls without crossing lexical owners."""

    def __init__(self) -> None:
        self.getattr_calls: list[ast.Call] = []

    def visit_FunctionDef(self, node: ast.FunctionDef) -> None:
        return

    def visit_AsyncFunctionDef(self, node: ast.AsyncFunctionDef) -> None:
        return

    def visit_ClassDef(self, node: ast.ClassDef) -> None:
        return

    def visit_Call(self, node: ast.Call) -> None:
        if isinstance(node.func, ast.Name) and node.func.id == "getattr":
            self.getattr_calls.append(node)
        self.generic_visit(node)


def scan_carrier_source(text: str) -> _CarrierScan:
    try:
        tree = ast.parse(text)
    except SyntaxError:  # pragma: no cover - defensive
        return {"counts": {}, "hits": [], "parse_error": True}
    v = _CarrierVisitor()
    v.visit(tree)
    return {"counts": dict(v.counts), "hits": v.hits, "parse_error": False}


def scan_carrier_hits(repo_root: Path) -> list[dict[str, object]]:
    """Return raw hits with stable structural identities.

    ``line`` remains a diagnostic-only witness. Structurally distinct
    same-owner hits carry their AST fingerprint; exact duplicates share that
    identity and are counted explicitly by ``_identity_counter``.
    """
    hits: list[dict[str, object]] = []
    for rel in _SCAN_ROOTS:
        for path in sorted((repo_root / rel).rglob("*.py")):
            result = scan_carrier_source(path.read_text(encoding="utf-8"))
            assert not result["parse_error"], f"cannot parse {path}"
            rel_path = str(path.relative_to(repo_root))
            for raw in result["hits"]:
                symbol = str(raw["fn"])
                line = _as_int(raw["line"])
                kind = str(raw["kind"])
                hits.append(
                    {
                        "file": rel_path,
                        "symbol": symbol,
                        "line": line,
                        "kind": kind,
                        "fingerprint": str(raw["fingerprint"]),
                    }
                )
    return hits


def scan_carrier_boundary(repo_root: Path) -> dict[str, int]:
    """Per-file TOTAL untyped-carrier count over the scan roots."""
    per_file: dict[str, int] = {}
    for hit in scan_carrier_hits(repo_root):
        rel_path = str(hit["file"])
        per_file[rel_path] = per_file.get(rel_path, 0) + 1
    return per_file


# ---------------------------------------------------------------------------
# Plane-noncollapse static check (field default direction)
# ---------------------------------------------------------------------------

_PLANE_FIELD_DEFAULTS = {
    "effect_execution_authorization": False,
    "surface_only": True,
}


def scan_plane_fields(text: str) -> list[_PlaneRec]:
    """Every ``effect_execution_authorization``/``surface_only`` annotated field; record its
    default literal (or None if non-literal / absent)."""
    try:
        tree = ast.parse(text)
    except SyntaxError:  # pragma: no cover - defensive
        return []
    out: list[_PlaneRec] = []
    for node in ast.walk(tree):
        if isinstance(node, ast.AnnAssign) and isinstance(node.target, ast.Name):
            fname = node.target.id
            if fname in _PLANE_FIELD_DEFAULTS:
                default: object = "<<absent>>"
                if node.value is not None:
                    if isinstance(node.value, ast.Constant):
                        default = node.value.value
                    else:
                        default = "<<non-literal>>"
                out.append(
                    {"field": fname, "line": node.lineno, "default": default}
                )
    return out


def scan_plane_noncollapse(repo_root: Path) -> dict[str, list[_PlaneRec]]:
    """Return {rel_path: [violating field records]} — only fields whose default
    direction collapses the plane (or is non-literal)."""
    violations: dict[str, list[_PlaneRec]] = {}
    for rel in _SCAN_ROOTS:
        for path in sorted((repo_root / rel).rglob("*.py")):
            recs = scan_plane_fields(path.read_text(encoding="utf-8"))
            bad: list[_PlaneRec] = []
            for r in recs:
                expected = _PLANE_FIELD_DEFAULTS[r["field"]]
                default = r["default"]
                # A field with NO default is a REQUIRED field on a legal-state /
                # authority record (e.g. ExecutionAuthorization.effect_execution_authorization is
                # computed, not surface-defaulted) — not a plane collapse. Only a
                # DEFAULTED field that defaults the wrong way collapses the plane; a
                # non-literal default is flagged as suspicious (cannot prove safe).
                if default == "<<absent>>":
                    continue
                if default != expected:
                    bad.append(r)
            if bad:
                violations[str(path.relative_to(repo_root))] = bad
    return violations


def _count_plane_fields(repo_root: Path) -> int:
    n = 0
    for rel in _SCAN_ROOTS:
        for path in (repo_root / rel).rglob("*.py"):
            n += len(scan_plane_fields(path.read_text(encoding="utf-8")))
    return n


# ---------------------------------------------------------------------------
# Registry and zero-ceiling plumbing
# ---------------------------------------------------------------------------


def _load_baseline() -> dict[str, object]:
    path = _REPO_ROOT / _BASELINE_PATH
    assert path.exists(), (
        f"Missing typed-carrier unclassified-hit ceiling at {path}."
    )
    data: dict[str, object] = json.loads(path.read_text(encoding="utf-8"))
    return data


def _as_int(v: object) -> int:
    assert isinstance(v, int)
    return v


def _load_registry(
    relative_path: str,
    *,
    cap: int,
    categories: frozenset[str],
) -> list[_RegistryRow]:
    path = _REPO_ROOT / relative_path
    assert path.exists(), f"Missing typed-carrier registry at {path}"
    expected_schema_id = (
        REGISTRY_SCHEMA_ID
        if relative_path.endswith("typed_carrier_boundary_approved_adapters.json")
        else DEBT_REGISTRY_SCHEMA_ID
    )
    payload_map, raw_rows = load_registry_document(
        path, expected_schema_id=expected_schema_id
    )
    declared_cap = payload_map.get("max_rows")
    assert isinstance(declared_cap, int) and declared_cap <= cap
    rows: list[_RegistryRow] = []
    for raw in raw_rows:
        row = cast(_RegistryRow, raw)
        assert isinstance(row["file"], str) and row["file"].startswith("src/lawvm/")
        assert isinstance(row["symbol"], str) and row["symbol"]
        assert isinstance(row["line"], int) and row["line"] > 0
        assert isinstance(row["kind"], str) and row["kind"] in {
            "bare_object",
            "dict_str_object",
            "dict_str_any",
            "tuple_return_gt2",
            "getattr_call",
            "unconstrained_generic",
        }
        assert isinstance(row["fingerprint"], str) and len(row["fingerprint"]) == 16
        assert isinstance(row["category"], str) and row["category"] in categories
        assert isinstance(row["semantic_owner"], str) and row["semantic_owner"]
        assert isinstance(row["rationale"], str) and row["rationale"]
        witness = row["witness_test"]
        assert isinstance(witness, str) and witness.count("::") == 1
        witness_path, witness_name = witness.split("::")
        assert witness_path.startswith("tests/") and (_REPO_ROOT / witness_path).is_file()
        assert witness_name
        trigger = row["deletion_trigger"]
        assert isinstance(trigger, str) and trigger.startswith("Delete when ")
        rows.append(row)
    assert len(rows) <= declared_cap
    return rows


def _witness_key_from_text(key: str) -> tuple[str, str, str, str]:
    parts = key.split("|")
    assert len(parts) == 4, f"invalid witness manifest key: {key!r}"
    file, symbol, kind, fingerprint = parts
    assert len(fingerprint) in {0, 16} and all(
        character in "0123456789abcdef" for character in fingerprint
    )
    return file, symbol, kind, fingerprint


def _test_function_node(source: str, function_name: str) -> ast.FunctionDef | ast.AsyncFunctionDef:
    tree = ast.parse(source)
    for node in ast.walk(tree):
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) and node.name == function_name:
            return node
    raise AssertionError(f"witness test function not found: {function_name}")


def _load_witness_manifest(
    approved_rows: Sequence[Mapping[str, object]],
    debt_rows: Sequence[Mapping[str, object]],
) -> list[_WitnessRow]:
    path = _REPO_ROOT / _WITNESS_MANIFEST_PATH
    assert path.exists(), f"Missing typed-carrier witness manifest at {path}"
    payload: object = json.loads(path.read_text(encoding="utf-8"))
    assert isinstance(payload, dict)
    payload_map = cast(dict[str, object], payload)
    assert payload_map.get("schema") == 3
    identity_spec = payload_map.get("identity")
    assert identity_spec == _IDENTITY_SCHEMA
    raw_groups = payload_map.get("groups")
    raw_rows = payload_map.get("rows")
    assert isinstance(raw_groups, dict) and isinstance(raw_rows, list)
    raw_groups_map = cast(dict[str, object], raw_groups)

    registry_keys = set(_identity_counter([*approved_rows, *debt_rows]))
    registry_witnesses = {
        _hit_identity(row): str(row["witness_test"])
        for row in [*approved_rows, *debt_rows]
    }
    manifest_keys: set[tuple[str, str, str, str]] = set()
    rows: list[_WitnessRow] = []
    for raw in raw_rows:
        assert isinstance(raw, dict) and set(raw) == {"key", "group", "witness_target"}
        row = cast(_WitnessRow, raw)
        identity = _witness_key_from_text(row["key"])
        assert identity in registry_keys, f"witness manifest row is not a registry hit: {identity}"
        assert identity not in manifest_keys, f"duplicate witness manifest row: {identity}"
        manifest_keys.add(identity)
        group_name = row["group"]
        assert isinstance(group_name, str) and group_name in raw_groups_map
        raw_group = raw_groups_map[group_name]
        assert isinstance(raw_group, dict)
        group = cast(dict[str, object], raw_group)
        assert set(group) == {"witness_test", "marker", "witness_mode"}
        witness = group.get("witness_test")
        marker = group.get("marker")
        mode = group.get("witness_mode")
        assert isinstance(witness, str) and witness.count("::") == 1
        assert registry_witnesses[identity] == witness
        assert isinstance(marker, str) and marker
        assert mode in {"direct", "production_path"}
        witness_path, witness_name = witness.split("::")
        test_path = _REPO_ROOT / witness_path
        assert witness_path.startswith("tests/") and test_path.is_file()
        function = _test_function_node(test_path.read_text(encoding="utf-8"), witness_name)
        constants = {
            node.value
            for node in ast.walk(function)
            if isinstance(node, ast.Constant) and isinstance(node.value, str)
        }
        assert marker in constants, f"witness marker {marker!r} is not in {witness}"
        target = row["witness_target"]
        assert isinstance(target, str) and target
        calls_target = False
        for node in ast.walk(function):
            if not isinstance(node, ast.Call):
                continue
            called = node.func
            if isinstance(called, ast.Name) and called.id == target:
                calls_target = True
            if isinstance(called, ast.Attribute) and called.attr == target:
                calls_target = True
        assert calls_target, f"witness {witness} does not call target {target}"
        rows.append(row)
    assert manifest_keys == registry_keys, (
        "witness manifest must map every current registry row exactly once; "
        f"missing={sorted(registry_keys - manifest_keys)!r}, "
        f"extra={sorted(manifest_keys - registry_keys)!r}"
    )
    return rows


def _hit_identity(row: Mapping[str, object]) -> tuple[str, str, str, str]:
    return (
        str(row["file"]),
        str(row.get("symbol", row.get("fn"))),
        str(row["kind"]),
        str(row.get("fingerprint", "")),
    )


def _identity_counter(
    rows: Sequence[Mapping[str, object]],
) -> Counter[tuple[str, str, str, str]]:
    counter: Counter[tuple[str, str, str, str]] = Counter()
    for row in rows:
        multiplicity = row.get("multiplicity", 1)
        assert isinstance(multiplicity, int) and not isinstance(multiplicity, bool)
        assert multiplicity > 0
        counter[_hit_identity(row)] += multiplicity
    return counter


def _registry_rows() -> tuple[list[_RegistryRow], list[_RegistryRow]]:
    return (
        _load_registry(
            _APPROVED_REGISTRY_PATH,
            cap=_APPROVED_REGISTRY_CAP,
            categories=_APPROVED_CATEGORIES,
        ),
        _load_registry(
            _DEBT_REGISTRY_PATH,
            cap=_DEBT_REGISTRY_CAP,
            categories=_DEBT_CATEGORIES,
        ),
    )


def _unclassified_hit_keys(
    raw_hits: Sequence[Mapping[str, object]],
    approved_rows: Sequence[Mapping[str, object]],
    debt_rows: Sequence[Mapping[str, object]],
) -> list[tuple[str, str, str, str]]:
    declared = _identity_counter(approved_rows) + _identity_counter(debt_rows)
    return list((_identity_counter(raw_hits) - declared).elements())


def _stale_registry_keys(
    raw_hits: Sequence[Mapping[str, object]],
    approved_rows: Sequence[Mapping[str, object]],
    debt_rows: Sequence[Mapping[str, object]],
) -> list[tuple[str, str, str, str]]:
    declared = _identity_counter(approved_rows) + _identity_counter(debt_rows)
    return list((declared - _identity_counter(raw_hits)).elements())


def _source_hits(relative_path: str, text: str) -> list[dict[str, object]]:
    result = scan_carrier_source(text)
    assert not result["parse_error"]
    out: list[dict[str, object]] = []
    for raw in result["hits"]:
        symbol = str(raw["fn"])
        line = _as_int(raw["line"])
        kind = str(raw["kind"])
        out.append(
            {
                "file": relative_path,
                "symbol": symbol,
                "line": line,
                "kind": kind,
                "fingerprint": str(raw["fingerprint"]),
            }
        )
    return out


# ---------------------------------------------------------------------------
# Exact live registry gate
# ---------------------------------------------------------------------------


class TestTypedCarrierBoundaryRegistry:
    def test_shared_registry_parser_rejects_missing_or_mutated_schema(self, tmp_path: Path) -> None:
        source = _REPO_ROOT / _APPROVED_REGISTRY_PATH
        canonical = json.loads(source.read_text(encoding="utf-8"))
        assert isinstance(canonical, dict)
        for mutation in ("missing", "wrong", "schema_id", "identity"):
            payload = dict(canonical)
            if mutation == "missing":
                payload.pop("schema_version")
            elif mutation == "wrong":
                payload["schema_version"] = 999
            elif mutation == "schema_id":
                payload["schema_id"] = "lawvm.wrong_registry"
            else:
                payload["identity"] = dict(REGISTRY_IDENTITY_SPEC, line_role="semantic")
            path = tmp_path / f"registry-{mutation}.json"
            path.write_text(json.dumps(payload), encoding="utf-8")
            with pytest.raises(ValueError):
                load_registry_document(path, expected_schema_id=REGISTRY_SCHEMA_ID)

    def test_changed_inventory_loaders_reject_missing_or_mutated_schema(
        self, tmp_path: Path
    ) -> None:
        """Every changed debt/register loader fails before reading alien rows."""

        from scripts.inventory_carrier_lifecycle_hooks import (
            load_baseline as load_lifecycle,
        )
        from scripts.inventory_class_pattern_profile import (
            load_baseline as load_class_patterns,
        )
        from scripts.inventory_frozen_carrier_successors import (
            load_replace_safe_register,
        )
        from scripts.inventory_manual_semantic_caches import (
            load_baseline as load_manual_caches,
        )
        from scripts.inventory_producer_closed_constructors import load_register
        from scripts.inventory_semantic_custom_new import (
            load_baseline as load_custom_new,
        )
        from scripts.inventory_semantic_decorator_caches import (
            load_baseline as load_decorator_caches,
        )
        from scripts.inventory_semantic_exc_lazy_async import (
            load_baseline as load_exc_lazy_async,
        )
        from scripts.inventory_successor_patch_census import (
            load_baseline as load_successor_patches,
        )
        from scripts.inventory_third_party_object_protocols import (
            load_baseline as load_third_party,
        )

        loaders: tuple[tuple[str, Callable[[Path], object]], ...] = (
            ("tests/data/carrier_lifecycle_hooks_baseline.json", load_lifecycle),
            ("tests/data/class_pattern_profile_baseline.json", load_class_patterns),
            (
                "tests/data/frozen_carrier_replace_safe_register.json",
                load_replace_safe_register,
            ),
            ("tests/data/manual_semantic_caches_baseline.json", load_manual_caches),
            ("tests/data/producer_closed_constructor_owners.json", load_register),
            ("tests/data/semantic_custom_new_baseline.json", load_custom_new),
            (
                "tests/data/semantic_decorator_caches_baseline.json",
                load_decorator_caches,
            ),
            (
                "tests/data/semantic_exc_lazy_async_baseline.json",
                load_exc_lazy_async,
            ),
            (
                "tests/data/successor_generic_patch_no_growth_baseline.json",
                load_successor_patches,
            ),
            ("tests/data/third_party_object_protocols_baseline.json", load_third_party),
        )
        for index, (relative_path, loader) in enumerate(loaders):
            canonical = json.loads(
                (_REPO_ROOT / relative_path).read_text(encoding="utf-8")
            )
            assert isinstance(canonical, dict)
            for field in ("schema_id", "schema_version"):
                for mutation in ("missing", "wrong"):
                    payload = dict(canonical)
                    if mutation == "missing":
                        payload.pop(field)
                    else:
                        payload[field] = (
                            "lawvm.wrong_schema" if field == "schema_id" else 999
                        )
                    path = tmp_path / f"loader-{index}-{field}-{mutation}.json"
                    path.write_text(json.dumps(payload), encoding="utf-8")
                    with pytest.raises((TypeError, ValueError, RuntimeError)):
                        loader(path)

    def test_every_registry_row_has_an_executable_witness_manifest_entry(self) -> None:
        approved, debt = _registry_rows()
        rows = _load_witness_manifest(approved, debt)
        assert len(rows) == len(approved) + len(debt) == _APPROVED_REGISTRY_CAP

    def test_no_unclassified_hit_crosses_the_boundary(self) -> None:
        approved, debt = _registry_rows()
        raw_hits = scan_carrier_hits(_REPO_ROOT)
        unclassified = _unclassified_hit_keys(raw_hits, approved, debt)
        assert unclassified == [], (
            "Every raw typed-carrier hit must be an approved local adapter or "
            "an explicitly declared semantic debt row; unclassified ceiling is zero:\n"
            + "\n".join(f"  {item}" for item in unclassified)
        )

    def test_every_registry_row_is_current_and_used_once(self) -> None:
        approved, debt = _registry_rows()
        raw_hits = scan_carrier_hits(_REPO_ROOT)
        stale = _stale_registry_keys(raw_hits, approved, debt)
        assert stale == [], "stale typed-carrier registry rows:\n" + "\n".join(
            f"  {item}" for item in stale
        )
        assert not (_identity_counter(approved) & _identity_counter(debt))
        assert len(raw_hits) == len(approved) + len(debt)

    def test_approved_adapter_set_cannot_grow(self) -> None:
        approved, _debt = _registry_rows()
        assert len(_APPROVED_IDENTITY_LOCK) == _APPROVED_REGISTRY_CAP
        assert _identity_counter(approved) <= Counter(
            {identity: 1 for identity in _APPROVED_IDENTITY_LOCK}
        )
        assert len(approved) <= _APPROVED_REGISTRY_CAP

    def test_semantic_debt_set_can_only_shrink(self) -> None:
        _approved, debt = _registry_rows()
        assert len(_DEBT_IDENTITY_LOCK) == _DEBT_REGISTRY_CAP
        assert _identity_counter(debt) <= Counter(
            {identity: 1 for identity in _DEBT_IDENTITY_LOCK}
        )
        assert len(debt) <= _DEBT_REGISTRY_CAP

    def test_zero_unclassified_ceiling_is_committed(self) -> None:
        baseline = _load_baseline()
        assert baseline.get("total_untyped_carriers") == 0
        assert baseline.get("untyped_carrier_counts") == {}


class TestTypedCarrierBoundaryTripProof:
    def test_new_raw_hit_is_unclassified_until_reviewed(self) -> None:
        approved, debt = _registry_rows()
        raw_hits = _source_hits(
            "src/lawvm/core/coverage.py",
            "def registry_trip(value: dict[str, object]) -> None:\n    return None\n",
        )
        assert _unclassified_hit_keys(raw_hits, approved, debt) == [
            (
                "src/lawvm/core/coverage.py",
                "registry_trip",
                "dict_str_object",
                raw_hits[0]["fingerprint"],
            )
        ]

    def test_unconstrained_generic_input_is_unclassified_until_reviewed(self) -> None:
        approved, debt = _registry_rows()
        raw_hits = _source_hits(
            "src/lawvm/core/coverage.py",
            "def generic_trip[T](value: T) -> str:\n    return 'checked'\n",
        )
        assert _unclassified_hit_keys(raw_hits, approved, debt) == [
            (
                "src/lawvm/core/coverage.py",
                "generic_trip",
                "unconstrained_generic",
                raw_hits[0]["fingerprint"],
            )
        ]

    def test_unconstrained_generic_return_is_unclassified_until_reviewed(self) -> None:
        approved, debt = _registry_rows()
        raw_hits = _source_hits(
            "src/lawvm/core/coverage.py",
            "def generic_return_trip[T]() -> T:\n    return 'checked'\n",
        )
        assert _unclassified_hit_keys(raw_hits, approved, debt) == [
            (
                "src/lawvm/core/coverage.py",
                "generic_return_trip",
                "unconstrained_generic",
                raw_hits[0]["fingerprint"],
            )
        ]

    def test_registry_identity_typo_is_stale_and_unclassified(self) -> None:
        approved, debt = _registry_rows()
        raw_hits = scan_carrier_hits(_REPO_ROOT)
        typo = dict(approved[0])
        typo["symbol"] = str(typo["symbol"]) + ".typo"
        altered: list[Mapping[str, object]] = [typo, *approved[1:], *debt]
        assert _stale_registry_keys(raw_hits, altered[:1], altered[1:])
        assert _unclassified_hit_keys(raw_hits, altered[:1], altered[1:])

    def test_registry_line_is_diagnostic_only(self) -> None:
        approved, debt = _registry_rows()
        raw_hits = scan_carrier_hits(_REPO_ROOT)
        moved = dict(approved[0])
        moved["line"] = _as_int(moved["line"]) + 100
        altered: list[Mapping[str, object]] = [moved, *approved[1:], *debt]
        assert _stale_registry_keys(raw_hits, altered[:1], altered[1:]) == []
        assert _unclassified_hit_keys(raw_hits, altered[:1], altered[1:]) == []

    def test_blank_line_source_movement_preserves_identity(self) -> None:
        original = (
            "class Owner:\n"
            "    def collect(value: dict[str, object]) -> None:\n"
            "        return None\n"
        )
        shifted = "\n\n" + original.replace(
            "    def collect", "\n    def collect", 1
        )
        before = _source_hits("src/lawvm/core/coverage.py", original)
        after = _source_hits("src/lawvm/core/coverage.py", shifted)
        assert len(before) == len(after) == 1
        assert _hit_identity(before[0]) == _hit_identity(after[0])
        assert before[0]["line"] != after[0]["line"]

    def test_same_named_functions_under_distinct_owners_remain_distinct(self) -> None:
        source = (
            "class First:\n"
            "    def run(value: dict[str, object]) -> None:\n"
            "        return None\n"
            "class Second:\n"
            "    def run(value: dict[str, object]) -> None:\n"
            "        return None\n"
        )
        hits = _source_hits("src/lawvm/core/coverage.py", source)
        assert {row["symbol"] for row in hits} == {"First.run", "Second.run"}
        assert len({_hit_identity(row) for row in hits}) == 2

    def test_duplicate_same_kind_sites_in_one_symbol_do_not_collapse(self) -> None:
        source = (
            "def collect(first: dict[str, object], second: dict[str, object]) -> None:\n"
            "    return None\n"
        )
        hits = _source_hits("src/lawvm/core/coverage.py", source)
        assert len({_hit_identity(row) for row in hits}) == 2
        assert all(str(row["fingerprint"]) for row in hits)

    def test_structurally_distinct_same_owner_hits_are_reorder_stable(self) -> None:
        first_source = (
            "def collect(first: dict[str, object], second: dict[str, object]) -> None:\n"
            "    return None\n"
        )
        second_source = (
            "def collect(second: dict[str, object], first: dict[str, object]) -> None:\n"
            "    return None\n"
        )
        first = _source_hits("src/lawvm/core/coverage.py", first_source)
        second = _source_hits("src/lawvm/core/coverage.py", second_source)
        assert {_hit_identity(row) for row in first} == {
            _hit_identity(row) for row in second
        }

    def test_exact_duplicate_hits_use_explicit_multiplicity(self) -> None:
        source = (
            "def collect(value: dict[str, object]) -> None:\n"
            "    getattr(value, 'marker')\n"
            "    getattr(value, 'marker')\n"
        )
        hits = _source_hits("src/lawvm/core/coverage.py", source)
        assert len(hits) == 3
        getattr_hits = [hit for hit in hits if hit["kind"] == "getattr_call"]
        assert len(getattr_hits) == 2
        assert _identity_counter(getattr_hits) == Counter(
            {_hit_identity(getattr_hits[0]): 2}
        )

    def test_same_count_structural_replacement_is_not_laundered(self) -> None:
        before = _source_hits(
            "src/lawvm/core/coverage.py",
            "def collect(value):\n    return getattr(value, 'before')\n",
        )
        after = _source_hits(
            "src/lawvm/core/coverage.py",
            "def collect(value):\n    return getattr(value, 'after')\n",
        )
        assert len(before) == len(after) == 1
        assert _hit_identity(before[0]) != _hit_identity(after[0])
        assert _stale_registry_keys(after, before, []) == [_hit_identity(before[0])]
        assert _unclassified_hit_keys(after, before, []) == [_hit_identity(after[0])]

    def test_nested_lexical_qualification_is_explicit(self) -> None:
        source = (
            "class Outer:\n"
            "    def run(value: dict[str, object]) -> None:\n"
            "        def inner(other: dict[str, object]) -> None:\n"
            "            return None\n"
            "        return None\n"
        )
        hits = _source_hits("src/lawvm/core/coverage.py", source)
        assert {row["symbol"] for row in hits} == {
            "Outer.run",
            "Outer.run.inner",
        }
        assert len({_hit_identity(row) for row in hits}) == 2

    def test_scan_observes_an_injected_offender(self) -> None:
        result = scan_carrier_source(
            "def injected_public(x: dict[str, object]) -> None:\n    return None\n"
        )
        assert sum(result["counts"].values()) > 0


# ---------------------------------------------------------------------------
# Plane-noncollapse
# ---------------------------------------------------------------------------


class TestPlaneNonCollapse:
    def test_no_plane_field_default_collapses(self) -> None:
        violations = scan_plane_noncollapse(_REPO_ROOT)
        if violations:
            lines = []
            for rel, recs in sorted(violations.items()):
                for r in recs:
                    lines.append(
                        f"  {rel}:{r['line']}  {r['field']} default={r['default']!r} "
                        f"(must be {_PLANE_FIELD_DEFAULTS[r['field']]!r})"
                    )
            pytest.fail(
                "\n[PLANE NON-COLLAPSE] A surface-carrier field collapses the surface "
                "and legal-state planes by defaulting the wrong way:\n"
                + "\n".join(lines)
                + f"\n\n{_PLANE_LIMITATION}"
            )

    def test_plane_fields_are_actually_present(self) -> None:
        """Liveness: there must be real effect_execution_authorization/surface_only fields, else
        the check is vacuous."""
        assert _count_plane_fields(_REPO_ROOT) > 0

    def test_plane_construction_arm_is_residual(self) -> None:
        """Pin current emptiness while proving both keyword arms are live."""
        sites = _replay_true_construction_sites(_REPO_ROOT)
        assert sites == [], _PLANE_CONSTRUCTION_RESIDUAL

        synthetic = _construction_sites_from_source(
            "synthetic_construction.py",
            """
def build():
    return Carrier(
        effect_execution_authorization=True,
        surface_only=False,
    )
""",
        )
        assert synthetic == [
            {
                "file": "synthetic_construction.py",
                "line": 3,
                "kw": "effect_execution_authorization=True",
            },
            {
                "file": "synthetic_construction.py",
                "line": 3,
                "kw": "surface_only=False",
            },
        ]
        assert _construction_sites_from_source(
            "synthetic_construction.py",
            "def build():\n    return Carrier(assessment_satisfied=True)\n",
        ) == []

    def test_positional_literal_bound_to_plane_field_is_flagged(self) -> None:
        """A positional literal reaches the plane field by dataclass field order."""
        carrier = (
            "@dataclass(frozen=True)\n"
            "class Carrier:\n"
            "    effect_execution_authorization: bool\n"
            "    reason_code: str\n"
        )
        flagged = _construction_sites_from_source(
            "synthetic_positional.py",
            carrier + "def build():\n    return Carrier(True, 'r')\n",
        )
        assert flagged == [
            {
                "file": "synthetic_positional.py",
                "line": 6,
                "kw": "effect_execution_authorization=True",
                "positional": True,
            }
        ]
        # The collapsing direction only: False, a non-literal and a non-plane slot are clean.
        for call in ("Carrier(False, 'r')", "Carrier(flag, 'r')", "Carrier(x, True)"):
            assert (
                _construction_sites_from_source(
                    "synthetic_positional.py", carrier + f"def build():\n    return {call}\n"
                )
                == []
            )
        # surface_only takes the same positional resolution, at its own index.
        surface = (
            "@dataclass\nclass Surface:\n    name: str\n    surface_only: bool = True\n"
            "def build():\n    return Surface('n', False)\n"
        )
        assert [s["kw"] for s in _construction_sites_from_source("s.py", surface)] == [
            "surface_only=False"
        ]
        # A kw_only class has no positional slots, so a positional call is not a binding.
        kw_only = carrier.replace("@dataclass(frozen=True)", "@dataclass(frozen=True, kw_only=True)")
        assert (
            _construction_sites_from_source(
                "synthetic_positional.py", kw_only + "def build():\n    return Carrier(True, 'r')\n"
            )
            == []
        )


# ---------------------------------------------------------------------------
# Guard-liveness: synthetic inputs through the real scan functions.
# ---------------------------------------------------------------------------


class TestCarrierGuardLiveness:
    def test_dict_str_object_param_is_flagged(self) -> None:
        res = scan_carrier_source("def f(row: dict[str, object]) -> None: ...\n")
        assert res["counts"]["dict_str_object"] == 1

    def test_dict_str_any_return_is_flagged(self) -> None:
        res = scan_carrier_source(
            "from typing import Any\ndef f() -> dict[str, Any]: ...\n"
        )
        assert res["counts"]["dict_str_any"] == 1

    def test_bare_object_param_is_flagged(self) -> None:
        res = scan_carrier_source("def f(x: object) -> None: ...\n")
        assert res["counts"]["bare_object"] == 1

    def test_tuple_return_arity_three_is_flagged(self) -> None:
        res = scan_carrier_source("def f() -> tuple[int, str, bool]: ...\n")
        assert res["counts"]["tuple_return_gt2"] == 1

    def test_tuple_return_arity_two_is_clean(self) -> None:
        res = scan_carrier_source("def f() -> tuple[int, str]: ...\n")
        assert res["counts"]["tuple_return_gt2"] == 0

    def test_variadic_tuple_return_is_clean(self) -> None:
        res = scan_carrier_source("def f() -> tuple[int, ...]: ...\n")
        assert res["counts"]["tuple_return_gt2"] == 0

    def test_getattr_in_public_fn_is_flagged(self) -> None:
        res = scan_carrier_source("def f(o):\n    return getattr(o, 'x')\n")
        assert res["counts"]["getattr_call"] == 1

    def test_private_fn_signature_is_not_scanned(self) -> None:
        res = scan_carrier_source("def _f(row: dict[str, object]) -> None: ...\n")
        assert res["counts"]["dict_str_object"] == 0
        # ...but a typed named carrier is never an offender either:
        res2 = scan_carrier_source("def f(rec: CompileRecord) -> bool: ...\n")
        assert sum(res2["counts"].values()) == 0

    def test_dict_str_str_is_clean(self) -> None:
        res = scan_carrier_source("def f(d: dict[str, str]) -> None: ...\n")
        assert sum(res["counts"].values()) == 0

    # ---- plane noncollapse ----

    def test_effect_execution_authorization_true_default_is_a_collapse(self) -> None:
        recs = scan_plane_fields("class C:\n    effect_execution_authorization: bool = True\n")
        assert recs[0]["default"] is True
        # and the file-level check would flag it:
        text = "class C:\n    effect_execution_authorization: bool = True\n"
        bad = [r for r in scan_plane_fields(text) if r["default"] is not False]
        assert bad

    def test_effect_execution_authorization_false_default_is_clean(self) -> None:
        text = "class C:\n    effect_execution_authorization: bool = False\n"
        bad = [r for r in scan_plane_fields(text) if r["default"] is not False]
        assert bad == []

    def test_surface_only_false_default_is_a_collapse(self) -> None:
        text = "class C:\n    surface_only: bool = False\n"
        bad = [r for r in scan_plane_fields(text) if r["default"] is not True]
        assert bad

    def test_non_literal_default_is_flagged(self) -> None:
        text = "class C:\n    effect_execution_authorization: bool = some_flag\n"
        recs = scan_plane_fields(text)
        assert recs[0]["default"] == "<<non-literal>>"


if __name__ == "__main__":
    print(json.dumps(scan_carrier_hits(_REPO_ROOT), indent=2, sort_keys=True))
