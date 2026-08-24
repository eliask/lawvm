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
  * a return annotated ``tuple[...]`` of arity > 2 (a positional carrier wider
    than a pair — a record that should be a named type)
  * a ``getattr(...)`` call inside a public function body (dynamic attribute
    access erodes the typed carrier)

The approved-adapter and semantic-debt registries are explicit, occurrence-aware
review accounts. Approved adapters are local, witnessed exceptions only; debt
rows are residuals and are not compliance. The unclassified-hit ceiling remains
zero.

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
from pathlib import Path
from typing import Mapping, Sequence, TypedDict, cast

import pytest

class _CarrierScan(TypedDict):
    counts: dict[str, int]
    hits: list[dict[str, object]]
    parse_error: bool


class _RegistryRow(TypedDict):
    file: str
    symbol: str
    line: int
    kind: str
    occurrence: int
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
_DEBT_REGISTRY_CAP = 25
_APPROVED_IDENTITY_LOCK = frozenset(
    {
        ("src/lawvm/core/projection_rows.py", "require_string_tuple", 25, "bare_object", 1),
        ("src/lawvm/core/projection_rows.py", "require_mapping_string", 60, "bare_object", 1),
        ("src/lawvm/core/projection_rows.py", "require_string_key_mapping", 87, "bare_object", 1),
        ("src/lawvm/core/projection_rows.py", "require_mapping_rows", 114, "bare_object", 1),
        ("src/lawvm/core/projection_rows.py", "require_typed_rows", 153, "bare_object", 1),
        ("src/lawvm/core/projection_rows.py", "require_typed_sequence", 226, "bare_object", 1),
        ("src/lawvm/finland/he_johtolause_tagger.py", "to_wire", 179, "dict_str_object", 1),
        ("src/lawvm/finland/he_payload_verdict_store.py", "to_wire", 95, "dict_str_object", 1),
        ("src/lawvm/finland/johtolause/fallback_coverage_census.py", "to_coverage_report_dict", 196, "dict_str_object", 1),
        ("src/lawvm/finland/johtolause/fallback_coverage_census.py", "to_coverage_report_dict", 256, "dict_str_object", 1),
        ("src/lawvm/finland/johtolause/grammar/diff.py", "surface_node_wire_dict", 338, "dict_str_object", 1),
        ("src/lawvm/finland/johtolause/grammar/diff.py", "surface_clause_wire_dict", 388, "dict_str_object", 1),
        ("src/lawvm/finland/oracle_classify_impl.py", "main", 2351, "getattr_call", 1),
        ("src/lawvm/finland/oracle_classify_impl.py", "main", 2352, "getattr_call", 1),
        ("src/lawvm/finland/oracle_classify_impl.py", "main", 2353, "getattr_call", 1),
        ("src/lawvm/finland/oracle_classify_impl.py", "main", 2354, "getattr_call", 1),
        ("src/lawvm/finland/oracle_classify_impl.py", "main", 2355, "getattr_call", 1),
        ("src/lawvm/finland/oracle_classify_impl.py", "main", 2357, "getattr_call", 1),
        ("src/lawvm/finland/oracle_classify_impl.py", "main", 2359, "getattr_call", 1),
        ("src/lawvm/finland/oracle_classify_result.py", "to_dict", 35, "dict_str_any", 1),
        ("src/lawvm/finland/source_formula_carriage.py", "attach_source_formula_cleanup_note", 171, "getattr_call", 1),
        ("src/lawvm/finland/source_revision_physical_occurrence.py", "reject", 1727, "bare_object", 1),
    }
)
_DEBT_IDENTITY_LOCK = frozenset(
    {
        ("src/lawvm/core/determinism_matrix.py", "assert_metamorphic_irrelevance", 597, "bare_object", 1),
        ("src/lawvm/core/determinism_matrix.py", "assert_metamorphic_irrelevance", 597, "bare_object", 2),
        ("src/lawvm/core/exact_node_replace_check/check.py", "check_exact_node_replace_transition", 79, "bare_object", 1),
        ("src/lawvm/core/exact_node_replace_translation/reference.py", "match_transition_to_closed_replace_reference", 71, "bare_object", 1),
        ("src/lawvm/core/exact_node_replace_translation/validate.py", "translation_validate_exact_node_replace_transition", 82, "bare_object", 1),
        ("src/lawvm/finland/amendment_member_effect.py", "prove_finland_member_payload_binding", 1906, "tuple_return_gt2", 1),
        ("src/lawvm/finland/divergence_heuristics.py", "replay_section_has_future_effective_version", 430, "getattr_call", 1),
        ("src/lawvm/finland/divergence_heuristics.py", "replay_section_has_future_effective_version", 436, "getattr_call", 1),
        ("src/lawvm/finland/divergence_heuristics.py", "replay_section_has_future_effective_version", 440, "getattr_call", 1),
        ("src/lawvm/finland/divergence_heuristics.py", "replay_section_has_future_effective_version", 442, "getattr_call", 1),
        ("src/lawvm/finland/exact_node_replace_seal_adapter.py", "detail_text", 188, "getattr_call", 1),
        ("src/lawvm/finland/he_proposed_effect_reading.py", "partition_branch_ops", 1017, "getattr_call", 1),
        ("src/lawvm/finland/he_proposed_effect_reading.py", "partition_branch_ops", 1025, "getattr_call", 1),
        ("src/lawvm/finland/he_proposed_effect_reading.py", "split_locus_key", 1188, "tuple_return_gt2", 1),
        ("src/lawvm/finland/section_keys.py", "section_key_from_target_dict", 100, "dict_str_any", 1),
        ("src/lawvm/finland/section_keys.py", "section_key_from_compiled_scope_row", 115, "dict_str_any", 1),
        ("src/lawvm/finland/section_keys.py", "chapter_key_from_compiled_scope_row", 133, "dict_str_any", 1),
        ("src/lawvm/finland/section_keys.py", "section_key_from_compile_failure", 150, "getattr_call", 1),
        ("src/lawvm/finland/section_keys.py", "section_key_from_compile_failure", 153, "getattr_call", 1),
        ("src/lawvm/finland/section_keys.py", "extract_ir_sections", 160, "dict_str_any", 1),
        ("src/lawvm/finland/section_keys.py", "extract_ir_sections", 168, "getattr_call", 1),
        ("src/lawvm/finland/section_keys.py", "reconcile_unique_unscoped_aliases", 573, "dict_str_any", 1),
        ("src/lawvm/finland/section_keys.py", "reconcile_unique_unscoped_aliases", 573, "dict_str_any", 2),
        ("src/lawvm/finland/structural_section_comparison.py", "is_oracle_content_absent", 53, "getattr_call", 1),
        ("src/lawvm/finland/structural_section_comparison.py", "compute_statute_section_comparisons", 172, "getattr_call", 1),
    }
)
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


def _construction_sites_from_source(
    relative_path: str, source: str
) -> list[dict[str, object]]:
    """Find the two documented construction keywords in one parsed source unit."""
    tree = ast.parse(source)
    sites: list[dict[str, object]] = []
    for node in ast.walk(tree):
        if not isinstance(node, ast.Call):
            continue
        for kw in node.keywords:
            val = kw.value
            if not isinstance(val, ast.Constant):
                continue
            if kw.arg == "effect_execution_authorization" and val.value is True:
                sites.append(
                    {
                        "file": relative_path,
                        "line": node.lineno,
                        "kw": "effect_execution_authorization=True",
                    }
                )
            if kw.arg == "surface_only" and val.value is False:
                sites.append(
                    {
                        "file": relative_path,
                        "line": node.lineno,
                        "kw": "surface_only=False",
                    }
                )
    return sites


def _replay_true_construction_sites(repo_root: Path) -> list[dict[str, object]]:
    """Return literal construction candidates over core/finland.

    This is observation-only: soundness needs type-plane resolution, so it is
    not wired as a compliance ratchet.
    """
    sites: list[dict[str, object]] = []
    for rel in _SCAN_ROOTS:
        for path in sorted((repo_root / rel).rglob("*.py")):
            try:
                source = path.read_text(encoding="utf-8")
            except SyntaxError:  # pragma: no cover - defensive
                continue
            sites.extend(
                _construction_sites_from_source(
                    str(path.relative_to(repo_root)), source
                )
            )
    return sites


# ---------------------------------------------------------------------------
# Typed-carrier phase-boundary AST scan
# ---------------------------------------------------------------------------


def _ann_carrier_kind(node: ast.expr | None) -> str | None:
    """Classify an annotation as an untyped carrier, else None."""
    if node is None:
        return None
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
    """Counts untyped-carrier offenders per function class, only in PUBLIC funcs."""

    def __init__(self) -> None:
        self.counts: dict[str, int] = {
            "bare_object": 0,
            "dict_str_object": 0,
            "dict_str_any": 0,
            "tuple_return_gt2": 0,
            "getattr_call": 0,
        }
        self.hits: list[dict[str, object]] = []

    def _visit_func(self, node: ast.FunctionDef | ast.AsyncFunctionDef) -> None:
        if not _is_public(node.name):
            # Still descend for nested public funcs / getattr only inside public.
            return
        a = node.args
        params = list(a.args) + list(a.posonlyargs) + list(a.kwonlyargs)
        if a.vararg:
            params.append(a.vararg)
        if a.kwarg:
            params.append(a.kwarg)
        for p in params:
            kind = _ann_carrier_kind(p.annotation)
            if kind is not None:
                self.counts[kind] += 1
                self.hits.append({"fn": node.name, "line": node.lineno, "kind": kind})
        rk = _ann_carrier_kind(node.returns)
        if rk is not None:
            self.counts[rk] += 1
            self.hits.append({"fn": node.name, "line": node.lineno, "kind": rk})
        if _return_tuple_arity_gt2(node.returns):
            self.counts["tuple_return_gt2"] += 1
            self.hits.append(
                {"fn": node.name, "line": node.lineno, "kind": "tuple_return_gt2"}
            )
        # getattr() in the public function body
        for sub in ast.walk(node):
            if (
                isinstance(sub, ast.Call)
                and isinstance(sub.func, ast.Name)
                and sub.func.id == "getattr"
            ):
                self.counts["getattr_call"] += 1
                self.hits.append(
                    {"fn": node.name, "line": sub.lineno, "kind": "getattr_call"}
                )

    def visit_FunctionDef(self, node: ast.FunctionDef) -> None:
        self._visit_func(node)
        self.generic_visit(node)

    def visit_AsyncFunctionDef(self, node: ast.AsyncFunctionDef) -> None:
        self._visit_func(node)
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
    """Return occurrence-aware raw hits with stable repository identities.

    The AST visitor reports two same-line occurrences for a function when two
    parameters share one annotation, and the same happens for two mapping
    inputs on one declaration line.  ``occurrence`` makes those hits distinct;
    a registry row can therefore never discharge two raw findings by accident.
    """
    hits: list[dict[str, object]] = []
    occurrences: Counter[tuple[str, str, int, str]] = Counter()
    for rel in _SCAN_ROOTS:
        for path in sorted((repo_root / rel).rglob("*.py")):
            result = scan_carrier_source(path.read_text(encoding="utf-8"))
            assert not result["parse_error"], f"cannot parse {path}"
            rel_path = str(path.relative_to(repo_root))
            for raw in result["hits"]:
                symbol = str(raw["fn"])
                line = _as_int(raw["line"])
                kind = str(raw["kind"])
                identity = (rel_path, symbol, line, kind)
                occurrences[identity] += 1
                hits.append(
                    {
                        "file": rel_path,
                        "symbol": symbol,
                        "line": line,
                        "kind": kind,
                        "occurrence": occurrences[identity],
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
    payload: object = json.loads(path.read_text(encoding="utf-8"))
    assert isinstance(payload, dict)
    payload_map = cast(dict[str, object], payload)
    declared_cap = payload_map.get("max_rows")
    assert isinstance(declared_cap, int) and declared_cap <= cap
    raw_rows = payload_map.get("rows")
    assert isinstance(raw_rows, list)
    rows: list[_RegistryRow] = []
    for raw in raw_rows:
        assert isinstance(raw, dict)
        assert set(raw) == _REGISTRY_FIELDS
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
        }
        assert isinstance(row["occurrence"], int) and row["occurrence"] > 0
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


def _witness_key_from_text(key: str) -> tuple[str, str, int, str, int]:
    parts = key.split("|")
    assert len(parts) == 5, f"invalid witness manifest key: {key!r}"
    file, symbol, line_text, kind, occurrence_text = parts
    assert line_text.isdigit() and occurrence_text.isdigit()
    return file, symbol, int(line_text), kind, int(occurrence_text)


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
    assert payload_map.get("schema") == 1
    raw_groups = payload_map.get("groups")
    raw_rows = payload_map.get("rows")
    assert isinstance(raw_groups, dict) and isinstance(raw_rows, list)
    raw_groups_map = cast(dict[str, object], raw_groups)

    registry_keys = set(_identity_counter([*approved_rows, *debt_rows]))
    registry_witnesses = {
        _hit_identity(row): str(row["witness_test"])
        for row in [*approved_rows, *debt_rows]
    }
    manifest_keys: set[tuple[str, str, int, str, int]] = set()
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


def _hit_identity(row: Mapping[str, object]) -> tuple[str, str, int, str, int]:
    return (
        str(row["file"]),
        str(row.get("symbol", row.get("fn"))),
        _as_int(row["line"]),
        str(row["kind"]),
        _as_int(row["occurrence"]),
    )


def _identity_counter(
    rows: Sequence[Mapping[str, object]],
) -> Counter[tuple[str, str, int, str, int]]:
    return Counter(_hit_identity(row) for row in rows)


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
) -> list[tuple[str, str, int, str, int]]:
    declared = _identity_counter(approved_rows) + _identity_counter(debt_rows)
    return list((_identity_counter(raw_hits) - declared).elements())


def _stale_registry_keys(
    raw_hits: Sequence[Mapping[str, object]],
    approved_rows: Sequence[Mapping[str, object]],
    debt_rows: Sequence[Mapping[str, object]],
) -> list[tuple[str, str, int, str, int]]:
    declared = _identity_counter(approved_rows) + _identity_counter(debt_rows)
    return list((declared - _identity_counter(raw_hits)).elements())


def _source_hits(relative_path: str, text: str) -> list[dict[str, object]]:
    result = scan_carrier_source(text)
    assert not result["parse_error"]
    occurrences: Counter[tuple[str, str, int, str]] = Counter()
    out: list[dict[str, object]] = []
    for raw in result["hits"]:
        symbol = str(raw["fn"])
        line = _as_int(raw["line"])
        kind = str(raw["kind"])
        identity = (relative_path, symbol, line, kind)
        occurrences[identity] += 1
        out.append(
            {
                "file": relative_path,
                "symbol": symbol,
                "line": line,
                "kind": kind,
                "occurrence": occurrences[identity],
            }
        )
    return out


# ---------------------------------------------------------------------------
# Exact live registry gate
# ---------------------------------------------------------------------------


class TestTypedCarrierBoundaryRegistry:
    def test_every_registry_row_has_an_executable_witness_manifest_entry(self) -> None:
        approved, debt = _registry_rows()
        rows = _load_witness_manifest(approved, debt)
        assert len(rows) == len(approved) + len(debt) == 33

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
            ("src/lawvm/core/coverage.py", "registry_trip", 1, "dict_str_object", 1)
        ]

    def test_registry_identity_typo_is_stale_and_unclassified(self) -> None:
        approved, debt = _registry_rows()
        raw_hits = scan_carrier_hits(_REPO_ROOT)
        typo = dict(approved[0])
        typo["line"] = _as_int(typo["line"]) + 1
        altered: list[Mapping[str, object]] = [typo, *approved[1:], *debt]
        assert _stale_registry_keys(raw_hits, altered[:1], altered[1:])
        assert _unclassified_hit_keys(raw_hits, altered[:1], altered[1:])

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
