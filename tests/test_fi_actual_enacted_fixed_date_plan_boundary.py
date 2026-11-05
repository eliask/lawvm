"""Adversarial tests for the fixed-date phase-A boundary.

The matrix is generated from the production phase-A exact guards.  It has no
hand-maintained field inventory or expected path-count ratchet.
"""

import ast
import copy
import dataclasses
import datetime as dt
import dis
import hashlib
import inspect
from enum import Enum
from itertools import permutations
from pathlib import Path
from typing import Any

import pytest

import lawvm.finland.actual_enacted_fixed_date_plan as plan_owner
from lawvm.core.branch_authority import BranchContext
from lawvm.core.ir import LegalAddress
from lawvm.core.promotion_chain_carriers.types import PromotionResidual
from lawvm.core.semantic_types import FacetKind
from lawvm.finland.amendment_member_effect import (
    FinlandMemberPayloadLookupFailure,
    FinlandMemberPayloadLookupPhase,
    FinlandMemberPayloadLookupTerminal,
    FinlandAmendmentMemberDisposition,
)
from lawvm.finland.compiled_exact_section_replace import CompiledExactSectionReplace
from lawvm.finland.actual_enacted_fixed_date_plan import (
    ContradictedFixedDateFact,
    ExcludedApplicability,
    ExcludedHistoryDomain,
    FinlandActualEnactedFixedDateClosedInput,
    FinlandActualEnactedFixedDateClosureProposition,
    FinlandActualEnactedFixedDateClosureReason,
    FinlandActualEnactedFixedDateFactPopulation,
    FinlandActualEnactedFixedDateOccurrenceRelation,
    FinlandActualEnactedFixedDateInputCrosswalkRow,
    FinlandActualEnactedFixedDatePlanInvariantError,
    FinlandActualEnactedFixedDatePlanInput,
    FinlandPlanInputOwnerKind,
    IncludedFixedDateOccurrence,
    InvalidBoundaryInput,
    PlanContradicted,
    PlanUnavailable,
    Produced,
    UnavailableFixedDateFact,
    produce_finland_actual_enacted_fixed_date_plan,
)
from lawvm.finland.effective_date_authority import (
    CrossActCommencementResidual,
    FixedEntryIntoForceQualification,
    FixedEntryIntoForceQualificationStatus,
)
from lawvm.finland.source_formula_carriage import FinlandSourceFormulaOccurrenceRequest
from lawvm.substrate.roots import leaf_hash
from scripts.inventory_object_setattr import scan_object_setattr_source
from tests.test_fi_actual_enacted_fixed_date_plan import (
    _CLOSED_GRAMMAR,
    _checked,
    _close,
    _cross_act_plan_input,
    _cross_source_qualification,
    _input_with_exclusion_value,
    _input_with_fused_same_sentence_qualification,
    _input_with_fused_validity_parse_calendar_gap,
    _plan_input,
    _produce,
    _real_input,
    _relation_with_date_cell,
    _replace_first_fact,
)
from tests.test_fi_compiled_exact_section_replace import _request, _run_process_route
from tests.test_fi_compiled_exact_section_replace_determinism import _synthetic_population


_ROOT_ZERO = "sha256:" + "0" * 64
_ROOT_ONE = "sha256:" + "1" * 64
_ROOT_TWO = "sha256:" + "2" * 64


@dataclasses.dataclass(frozen=True, slots=True)
class _ClosedPairReasonRule:
    alternate_reason: FinlandActualEnactedFixedDateClosureReason
    terminal_category: str
    admitted: bool


@dataclasses.dataclass(frozen=True, slots=True)
class _ClosedPairSpec:
    group_name: str
    left: str
    right: str


@dataclasses.dataclass(frozen=True, slots=True)
class _ClosedOrderPairValues:
    terminal_order: int
    crosswalk_order: int
    admitted: bool


@dataclasses.dataclass(frozen=True, slots=True)
class _ClosedIdentityPairValues:
    terminal_value: str
    row_value: str
    admitted: bool


class _OtherLogicalKind(Enum):
    ACT_XML = "act_xml"


class _TextSubclass(str):
    pass


@pytest.fixture(scope="module")
def primary_input() -> FinlandActualEnactedFixedDatePlanInput:
    return _real_input(amendment_id="2026/87", parent_id="2023/127", request=_request())


@pytest.fixture(scope="module")
def replication_input() -> FinlandActualEnactedFixedDatePlanInput:
    return _real_input(
        amendment_id="2026/100",
        parent_id="2024/716",
        request=FinlandSourceFormulaOccurrenceRequest.exact_whole_section_replace(
            affecting_work_id="2026/100",
            affected_work_id="2024/716",
            labels=("1",),
        ),
    )


@pytest.fixture(scope="module")
def mixed_positive_non_positive_input(
    primary_input: FinlandActualEnactedFixedDatePlanInput,
) -> FinlandActualEnactedFixedDatePlanInput:
    """Build one positive and one typed non-positive W2A member."""
    _, populations = _run_process_route(
        amendment_id="2026/87",
        parent_id="2023/127",
        request=_request(),
        member_sink_present=True,
    )
    population = populations[0]
    first_attempt, second_attempt = population.payload_lookup_account.attempts
    failure = FinlandMemberPayloadLookupFailure(
        phase=FinlandMemberPayloadLookupPhase.BINDING,
        exception_type="BoundaryFixtureBindingFailure",
        detail="second member remains a typed non-positive fixture",
    )
    failed_attempt = dataclasses.replace(
        second_attempt,
        payload_binding_observation=None,
        detached_payload=None,
        payload_value_root=None,
        failure=failure,
        terminal=FinlandMemberPayloadLookupTerminal.BINDING_FAILURE,
    )
    lookup = dataclasses.replace(
        population.payload_lookup_account,
        attempts=(first_attempt, failed_attempt),
    )
    failed_member = dataclasses.replace(
        population.members[1],
        payload_binding_observation=None,
        payload=None,
        payload_value_root=None,
        replace_intent=None,
        disposition=FinlandAmendmentMemberDisposition.MEMBER_PAYLOAD_BINDING_UNAVAILABLE,
        detail="second member remains a typed non-positive fixture",
        idempotence_proposition=None,
    )
    mixed_population = dataclasses.replace(
        population,
        members=(population.members[0], failed_member),
        coverage_owned=1,
        coverage_residual=1,
        payload_lookup_account=lookup,
    )
    checked = _checked(mixed_population)
    return _plan_input(
        checked,
        facts=(primary_input.date_facts.facts[0],),
        law_wide_effective_date=primary_input.law_wide_effective_date,
    )


def _path_parts(field_path: str) -> tuple[tuple[str, tuple[int, ...]], ...]:
    path = field_path.removeprefix("plan_input.")
    if path.startswith("date_fact."):
        path = "date_facts.facts[0]." + path.removeprefix("date_fact.")
    elif path.startswith("w2a_positive."):
        path = "checked_handoff.account.member_terminals[0]." + path.removeprefix(
            "w2a_positive."
        )
    parts: list[tuple[str, tuple[int, ...]]] = []
    for component in path.split("."):
        if not component:
            continue
        name, _, remainder = component.partition("[")
        if name:
            indexes = tuple(
                int(item.split("]", 1)[0])
                for item in remainder.split("[")
                if item
            )
            parts.append((name, indexes))
    return tuple(parts)


def _locate_field(root: object, field_path: str) -> tuple[object, str, tuple[int, ...]]:
    parts = _path_parts(field_path)
    if not parts:
        raise AssertionError(f"phase-A guard has no field path: {field_path!r}")
    current = root
    for part, indexes in parts[:-1]:
        current = getattr(current, part)
        for index in indexes:
            current = current[index]
    field_name, indexes = parts[-1]
    return current, field_name, indexes


def _indexed_value(value: object, indexes: tuple[int, ...]) -> object:
    for index in indexes:
        if not isinstance(value, tuple):
            raise AssertionError("indexed guard path does not select a tuple")
        value = value[index]
    return value


def _replace_indexed_value(
    value: object,
    indexes: tuple[int, ...],
    replacement: object,
) -> object:
    if not indexes:
        return replacement
    if not isinstance(value, tuple):
        raise AssertionError("indexed guard path does not select a tuple")
    values = list(value)
    values[indexes[0]] = _replace_indexed_value(values[indexes[0]], indexes[1:], replacement)
    return tuple(values)


def _wrong_species(value: object, exact_type: type) -> object:
    if exact_type is tuple:
        return list(value) if isinstance(value, tuple) else []
    if isinstance(exact_type, type) and issubclass(exact_type, Enum):
        return _OtherLogicalKind.ACT_XML
    if exact_type is str:
        return _TextSubclass(value if isinstance(value, str) else "wrong")
    if exact_type is int:
        return True
    if exact_type is dt.date:
        class _DateSubclass(dt.date):
            pass

        return _DateSubclass.fromordinal(value.toordinal()) if isinstance(value, dt.date) else _DateSubclass(2000, 1, 1)
    return object()


def _replace_guard_target(
    plan_input: FinlandActualEnactedFixedDatePlanInput,
    field_path: str,
    exact_type: type,
    original_value: object,
) -> FinlandActualEnactedFixedDatePlanInput:
    copied = copy.deepcopy(plan_input)
    owner, field_name, indexes = _locate_field(copied, field_path)
    replacement = _wrong_species(original_value, exact_type)
    if dataclasses.is_dataclass(owner):
        if not indexes:
            object.__setattr__(owner, field_name, replacement)
        else:
            object.__setattr__(
                owner,
                field_name,
                _replace_indexed_value(owner.__getattribute__(field_name), indexes, replacement),
            )
    else:
        raise AssertionError(f"guard path does not end in a dataclass field: {field_path!r}")
    return copied


@dataclasses.dataclass(frozen=True, slots=True)
class _PhaseAExactSite:
    lineno: int
    col_offset: int
    field_path: str
    exact_type: str
    allow_none: bool


@dataclasses.dataclass(frozen=True, slots=True)
class _ObservedPhaseAExact:
    site: _PhaseAExactSite
    field_path: str
    exact_type: type
    raw_is_none: bool
    raw_is_exact: bool


@dataclasses.dataclass(frozen=True, slots=True)
class _PhaseAReadTotalityAudit:
    sites: tuple[_PhaseAExactSite, ...]
    attribute_loads: int
    non_module_safe_attribute_loads: int


_PHASE_A_EXTERNAL_SCALAR_SINKS = frozenset(
    {
        "LegalAddress",
        "FinlandActualEnactedFixedDateClosureObservation",
        "FinlandActualEnactedFixedDateClosureResidual",
        "FinlandActualEnactedFixedDateInputCrosswalkRow",
        "FinlandActualEnactedFixedDateW2ABinding",
        "FinlandActualEnactedFixedDateWholeSectionWriteRegion",
        "TypeError",
        "all",
        "any",
        "bytes",
        "canonical_json_bytes",
        "dataclass",
        "dict",
        "enumerate",
        "frozenset",
        "isinstance",
        "leaf_hash",
        "len",
        "list",
        "map",
        "next",
        "range",
        "set",
        "sorted",
        "str",
        "sum",
        "tuple",
        "type",
        "zip",
        "_is_root",
        "_text_digest",
    }
)
_PHASE_A_SCALAR_EXACT_TYPES = frozenset(
    {"bool", "bytes", "date", "dict", "float", "frozenset", "int", "list", "set", "str", "tuple"}
)
_PHASE_A_ENUM_EXACT_TYPES = frozenset(
    {
        "Availability",
        "CommencementTemporalQualifier",
        "FacetKind",
        "FinlandAmendmentMemberDisposition",
        "FixedEntryIntoForceQualificationStatus",
        "LogicalKind",
        "MetaClauseScope",
        "MetaClauseTemporalShape",
        "SourceRole",
    }
)
_PHASE_A_NON_RICH_EXACT_TYPES = _PHASE_A_SCALAR_EXACT_TYPES | _PHASE_A_ENUM_EXACT_TYPES | frozenset(_CLOSED_GRAMMAR)


def _phase_a_region(source: str) -> tuple[ast.Module, tuple[ast.AST, ...], int, int]:
    tree = ast.parse(source)
    lines = source.splitlines()
    start = lines.index("# _FIXED_DATE_PHASE_A_SENTINEL") + 1
    stop = lines.index("# _FIXED_DATE_PHASE_B_SENTINEL") + 1
    roots = tuple(node for node in tree.body if start < node.lineno < stop)
    return tree, tuple(child for node in roots for child in ast.walk(node)), start, stop


def _module_safe_names(tree: ast.Module) -> set[str]:
    names = {"bytes", "dict", "list", "object", "str", "tuple", "type"}
    for node in tree.body:
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            names.add(node.name)
        elif isinstance(node, ast.Import):
            names.update(alias.asname or alias.name.split(".", 1)[0] for alias in node.names)
        elif isinstance(node, ast.ImportFrom):
            names.update(alias.asname or alias.name for alias in node.names)
    return names


def _containing_function(node: ast.AST, parents: dict[int, ast.AST]) -> str | None:
    current = parents.get(id(node))
    while current is not None:
        if isinstance(current, (ast.FunctionDef, ast.AsyncFunctionDef)):
            return current.name
        current = parents.get(id(current))
    return None


def _is_allowed_destructuring_value(value: ast.expr) -> bool:
    if isinstance(value, (ast.Tuple, ast.List, ast.ListComp, ast.SetComp, ast.DictComp, ast.GeneratorExp)):
        return True
    if isinstance(value, ast.IfExp):
        return _is_allowed_destructuring_value(value.body) and _is_allowed_destructuring_value(value.orelse)
    return (
        isinstance(value, ast.Call)
        and isinstance(value.func, ast.Name)
        and value.func.id == "_phase_a_exact"
        and len(value.args) == 5
        and isinstance(value.args[2], ast.Name)
        and value.args[2].id in {"list", "tuple"}
    )


def _exact_site(call: ast.Call, imported_modules: set[str]) -> _PhaseAExactSite:
    if len(call.args) != 5:
        raise AssertionError("_phase_a_exact requires five positional arguments")
    owner, field_name, exact_type, field_path, failures = call.args
    if not (
        isinstance(owner, ast.Name)
        or (
            isinstance(owner, ast.Call)
            and isinstance(owner.func, ast.Name)
            and owner.func.id == "_phase_a_exact"
        )
    ):
        raise AssertionError("_phase_a_exact owner is outside the phase-A read grammar")
    if not (
        isinstance(field_name, ast.Constant)
        and (
            field_name.value is None
            or (isinstance(field_name.value, str) and field_name.value.isidentifier())
        )
    ):
        raise AssertionError("_phase_a_exact field name is not a literal identifier or None")
    if not (
        isinstance(exact_type, ast.Name)
        or (
            isinstance(exact_type, ast.Attribute)
            and isinstance(exact_type.value, ast.Name)
            and exact_type.value.id in imported_modules
        )
    ):
        raise AssertionError("_phase_a_exact type is outside the phase-A read grammar")
    if isinstance(field_path, ast.Constant):
        valid_path = isinstance(field_path.value, str)
    elif isinstance(field_path, ast.JoinedStr):
        valid_path = all(
            isinstance(part, ast.Constant)
            or (
                isinstance(part, ast.FormattedValue)
                and isinstance(part.value, ast.Name)
                and part.value.id in {"index", "fact_index"}
                and part.conversion == -1
                and part.format_spec is None
            )
            for part in field_path.values
        )
    else:
        valid_path = False
    if not valid_path:
        raise AssertionError("_phase_a_exact field path is outside the bounded evidence grammar")
    if not isinstance(failures, ast.Name):
        raise AssertionError("_phase_a_exact failures argument is not a direct local name")
    if len(call.keywords) > 1 or any(
        keyword.arg != "allow_none"
        or not isinstance(keyword.value, ast.Constant)
        or keyword.value.value is not True
        for keyword in call.keywords
    ):
        raise AssertionError("_phase_a_exact allow_none is not literal True")
    return _PhaseAExactSite(
        lineno=call.lineno,
        col_offset=call.col_offset,
        field_path=ast.unparse(field_path),
        exact_type=ast.unparse(exact_type),
        allow_none=bool(call.keywords),
    )


def _external_call_has_rich_guard_result(call: ast.Call) -> bool:
    arguments = (*call.args, *(keyword.value for keyword in call.keywords))
    guard_calls = (
        node
        for argument in arguments
        for node in ast.walk(argument)
        if isinstance(node, ast.Call)
        and isinstance(node.func, ast.Name)
        and node.func.id == "_phase_a_exact"
    )
    return any(
        len(guard.args) < 3
        or not isinstance(guard.args[2], ast.Name)
        or guard.args[2].id not in _PHASE_A_NON_RICH_EXACT_TYPES
        for guard in guard_calls
    )


def _return_has_rich_guard_result(value: ast.expr) -> bool:
    return any(
        isinstance(node, ast.Call)
        and isinstance(node.func, ast.Name)
        and node.func.id == "_phase_a_exact"
        and (
            len(node.args) < 3
            or not isinstance(node.args[2], ast.Name)
            or node.args[2].id not in _PHASE_A_NON_RICH_EXACT_TYPES
        )
        for node in ast.walk(value)
    )


def _phase_a_read_totality_audit(source: str) -> _PhaseAReadTotalityAudit:
    tree, nodes, start, stop = _phase_a_region(source)
    parents = {id(child): parent for parent in ast.walk(tree) for child in ast.iter_child_nodes(parent)}
    module_safe = _module_safe_names(tree)
    imported_modules = {
        alias.asname or alias.name.split(".", 1)[0]
        for node in tree.body
        if isinstance(node, ast.Import)
        for alias in node.names
    }
    region_functions = {
        node.name
        for node in tree.body
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef))
        and start < node.lineno < stop
    }
    region_classes = {
        node.name
        for node in tree.body
        if isinstance(node, ast.ClassDef) and start < node.lineno < stop
    }
    sites: list[_PhaseAExactSite] = []
    violations: list[str] = []
    attribute_loads = 0
    non_module_safe_attribute_loads = 0
    for node in nodes:
        if isinstance(node, ast.Return) and node.value is not None and _return_has_rich_guard_result(node.value):
            violations.append(f"rich-return:{node.lineno}")
        if isinstance(node, ast.Attribute) and isinstance(node.ctx, ast.Load):
            attribute_loads += 1
            function = _containing_function(node, parents)
            audited_append = function == "_phase_a_exact" and isinstance(node.value, ast.Name) and node.value.id == "failures" and node.attr == "append"
            module_read = isinstance(node.value, ast.Name) and node.value.id in module_safe
            if not (audited_append or module_read):
                non_module_safe_attribute_loads += 1
                violations.append(f"attribute:{node.lineno}:{ast.unparse(node)}")
            if node.attr == "__getattribute__" and not (function == "_phase_a_exact" and isinstance(node.value, ast.Name) and node.value.id == "object"):
                violations.append(f"direct-getattribute:{node.lineno}:{ast.unparse(node)}")
        if isinstance(node, ast.Call):
            if isinstance(node.func, ast.Name) and node.func.id == "_phase_a_exact":
                sites.append(_exact_site(node, imported_modules))
            elif isinstance(node.func, ast.Name) and node.func.id in {"getattr", "hasattr", "vars"}:
                violations.append(f"dynamic-reader:{node.lineno}:{node.func.id}")
            elif isinstance(node.func, ast.Attribute) and isinstance(node.func.value, ast.Name) and node.func.value.id == "dataclasses" and node.func.attr == "asdict":
                violations.append(f"dynamic-reader:{node.lineno}:dataclasses.asdict")
            elif isinstance(node.func, ast.Name) and node.func.id in region_functions:
                pass
            elif isinstance(node.func, ast.Name) and node.func.id in region_classes | _PHASE_A_EXTERNAL_SCALAR_SINKS | {"cls"} and _external_call_has_rich_guard_result(node):
                violations.append(f"rich-guard-to-constructor-or-scalar-sink:{node.lineno}:{node.func.id}")
            elif isinstance(node.func, ast.Name) and node.func.id not in region_classes | _PHASE_A_EXTERNAL_SCALAR_SINKS | {"cls"}:
                violations.append(f"external-call:{node.lineno}:{node.func.id}")
        if isinstance(node, (ast.Assign, ast.AnnAssign)) and node.value is not None:
            targets = (node.target,) if isinstance(node, ast.AnnAssign) else tuple(node.targets)
            if any(isinstance(target, (ast.Tuple, ast.List)) for target in targets) and not _is_allowed_destructuring_value(node.value):
                violations.append(f"destructuring:{node.lineno}:{ast.unparse(node.value)}")
    if violations:
        raise AssertionError("phase-A read grammar violations: " + ", ".join(sorted(set(violations))))
    return _PhaseAReadTotalityAudit(
        sites=tuple(sorted(sites, key=lambda site: (site.lineno, site.col_offset))),
        attribute_loads=attribute_loads,
        non_module_safe_attribute_loads=non_module_safe_attribute_loads,
    )


def _input_with_provision_scoped_commencements(
    plan_input: FinlandActualEnactedFixedDatePlanInput,
) -> FinlandActualEnactedFixedDatePlanInput:
    """Cover every provision-scoped commencement exact read, including optional address facets."""

    first = plan_input.date_facts.facts[0]
    qualification = first.qualification
    assert qualification is not None and qualification.authority is not None
    authority = qualification.authority

    def companion(section: str) -> plan_owner.OwnLawProvisionScopedCommencement:
        clause_text = f"provision-scoped commencement witness {section}"
        encoded = clause_text.encode()
        byte_offset = authority.source_anchor.byte_offset + 400 + int(section)
        return plan_owner.OwnLawProvisionScopedCommencement(
            source_locator=(
                "hcontainer:name=entryIntoForce/content/p"
                f"[provision-scoped@byte:{byte_offset}]"
            ),
            clause_text=clause_text,
            surface_rule_id="meta_parse:commencement_target_provision",
            scope=plan_owner.MetaClauseScope.TARGET_PROVISION,
            target_statute_id=authority.source_ref,
            provision=LegalAddress(path=(("chapter", "1"), ("section", section))),
            effective_date=authority.effective_date - dt.timedelta(days=1),
            temporal_qualifier=plan_owner.CommencementTemporalQualifier.JO,
            source_anchor=plan_owner.SourceAnchor(
                source_artifact_id=authority.source_ref,
                byte_offset=byte_offset,
                byte_len=len(encoded),
                quote_hash="sha256:" + hashlib.sha256(encoded).hexdigest(),
            ),
        )

    plain = companion("2")
    faceted = companion("3")
    changed_authority = dataclasses.replace(
        authority,
        provision_scoped_commencements=(plain, faceted),
    )
    object.__setattr__(faceted.provision, "root", "body")
    object.__setattr__(faceted.provision, "special", FacetKind.BODY)
    changed_qualification = dataclasses.replace(qualification, authority=changed_authority)
    return _replace_first_fact(
        plan_input,
        dataclasses.replace(first, qualification=changed_qualification),
    )


def _phase_a_coverage_inputs(
    primary_input: FinlandActualEnactedFixedDatePlanInput,
    replication_input: FinlandActualEnactedFixedDatePlanInput,
    mixed_input: FinlandActualEnactedFixedDatePlanInput,
) -> tuple[FinlandActualEnactedFixedDatePlanInput, ...]:
    first = primary_input.date_facts.facts[0]
    blocking_projection = copy.deepcopy(first.source_witness)
    assert blocking_projection is not None and blocking_projection.record is not None
    blocking_residual = PromotionResidual(code="phase-a-matrix", blocking=True)
    object.__setattr__(blocking_projection, "residuals", (blocking_residual,))
    object.__setattr__(blocking_projection.record, "residuals", (blocking_residual,))
    residual_qualification = FixedEntryIntoForceQualification(
        qualification_status=FixedEntryIntoForceQualificationStatus.UNRESOLVED,
        reason_code="fi_entry_into_force_act_ambiguous",
        clause_snippet="cross-act residual remains unresolved",
        cross_act_commencement_residual=CrossActCommencementResidual(
            source_ref=first.source_witness.source_statute if first.source_witness is not None else "2026/87",
            reason_code="fi_cross_act_commencement_schedule_unqualified",
            clause_snippet="cross-act residual remains unresolved",
        ),
    )
    cross_act_with_facets = copy.deepcopy(_cross_act_plan_input(replication_input))
    cross_act_qualification = cross_act_with_facets.date_facts.facts[0].qualification
    assert cross_act_qualification is not None and cross_act_qualification.cross_act_commencement_change is not None
    cross_act_address = cross_act_qualification.cross_act_commencement_change.target_address
    assert cross_act_address is not None
    object.__setattr__(cross_act_qualification.cross_act_commencement_change, "target_address", LegalAddress(path=cross_act_address.path, special=FacetKind.BODY, ordinals=((0, 1),), root="body"))
    assert first.source_witness is not None
    projection_without_record = copy.deepcopy(first.source_witness)
    object.__setattr__(projection_without_record, "record", None)
    source_without_record = _replace_first_fact(primary_input, dataclasses.replace(first, source_witness=projection_without_record))
    positive_address_with_facets = copy.deepcopy(primary_input)
    positive_terminal = positive_address_with_facets.checked_handoff.account.member_terminals[0]
    assert type(positive_terminal) is CompiledExactSectionReplace
    positive_address = positive_terminal.occurrence.construction.target.address
    object.__setattr__(positive_address, "root", "body")
    object.__setattr__(positive_address, "special", FacetKind.BODY)
    return (
        primary_input,
        mixed_input,
        _input_with_provision_scoped_commencements(primary_input),
        _input_with_exclusion_value(primary_input, "phase-a-matrix"),
        _cross_act_plan_input(replication_input),
        cross_act_with_facets,
        _replace_first_fact(primary_input, dataclasses.replace(first, qualification=residual_qualification)),
        _replace_first_fact(primary_input, dataclasses.replace(first, qualification=_cross_source_qualification(first))),
        _input_with_fused_same_sentence_qualification(primary_input),
        _input_with_fused_validity_parse_calendar_gap(
            primary_input,
            clear_valid_until=True,
        ),
        _input_with_fused_validity_parse_calendar_gap(
            primary_input,
            clear_effective_from=True,
        ),
        _replace_first_fact(primary_input, dataclasses.replace(first, source_witness=blocking_projection)),
        source_without_record,
        positive_address_with_facets,
        dataclasses.replace(primary_input, law_wide_effective_date=None),
        _replace_first_fact(primary_input, dataclasses.replace(first, source_witness=None, qualification=None)),
        _plan_input(_checked(_synthetic_population(labels=("7", "8"), with_excess=True))),
        dataclasses.replace(
            primary_input,
            date_facts=FinlandActualEnactedFixedDateFactPopulation.from_facts(
                (*primary_input.date_facts.facts, object())  # ty: ignore[invalid-argument-type]
            ),
        ),
    )


def _runtime_exact_site(sites: tuple[_PhaseAExactSite, ...]) -> _PhaseAExactSite:
    frame = inspect.currentframe()
    assert frame is not None and frame.f_back is not None and frame.f_back.f_back is not None
    caller = frame.f_back.f_back
    instruction = next(item for item in dis.get_instructions(caller.f_code) if item.offset == caller.f_lasti)
    position = instruction.positions
    assert position is not None and position.lineno is not None and position.col_offset is not None
    return next(site for site in sites if (site.lineno, site.col_offset) == (position.lineno, position.col_offset))


def test_phase_a_read_grammar_is_total() -> None:
    audit = _phase_a_read_totality_audit(Path(plan_owner.__file__).read_text())
    assert audit.attribute_loads > 0
    assert audit.non_module_safe_attribute_loads == 0
    assert audit.sites


def test_closed_derived_assignments_are_py100_categorical() -> None:
    hits = scan_object_setattr_source(
        Path(plan_owner.__file__).read_text(),
        rel_path="src/lawvm/finland/actual_enacted_fixed_date_plan.py",
    )
    assert hits
    assert all(hit.kind == "allowed_categorical" for hit in hits)


_OUTPUT_DATACLASS_SPECIES = frozenset(
    {
        "FinlandActualEnactedFixedDatePlanMember",
        "FinlandActualEnactedFixedDateWave",
        "FinlandActualEnactedFixedDatePlanCoverage",
        "FinlandActualEnactedFixedDatePlan",
        "FinlandActualEnactedFixedDatePlanAccount",
        "Produced",
        "PlanUnavailable",
        "PlanContradicted",
    }
)
_PLANNER_EXCEPTION_SPECIES = frozenset(
    {
        "FinlandActualEnactedFixedDatePlanInvariantError",
        "FinlandActualEnactedFixedDateClosureAdmissionError",
        "FinlandActualEnactedFixedDateWriteRegionError",
    }
)
_PLANNER_ENUM_SPECIES = frozenset(
    {
        "FinlandActualEnactedFixedDateClosureProposition",
        "FinlandActualEnactedFixedDateClosureReason",
        "FinlandPlanInputOwnerKind",
        "FinlandPlanComputationStatus",
        "FinlandActualEnactedFixedDatePlanResultReason",
    }
)
_RICH_INPUT_CARRIER_SPECIES = frozenset(
    {
        "FinlandActualEnactedFixedDatePlanProfile",
        "FinlandActualEnactedFixedDateProgrammeReceipt",
        "FinlandActualEnactedFixedDateFactInput",
        "FinlandActualEnactedFixedDateFactPopulation",
        "FinlandActualEnactedFixedDatePlanInput",
        "_FinlandActualEnactedFixedDatePhaseAPositive",
        "_FinlandActualEnactedFixedDatePhaseAFactDecision",
        "_PhaseAObservationState",
        "_PhaseAW2ABindingValues",
        "_PhaseACrosswalkState",
        "_PhaseAW2AClosedState",
    }
)


def _assert_module_class_census(source: str) -> None:
    categories = (
        frozenset(_CLOSED_GRAMMAR),
        _OUTPUT_DATACLASS_SPECIES,
        _PLANNER_EXCEPTION_SPECIES,
        _PLANNER_ENUM_SPECIES,
        _RICH_INPUT_CARRIER_SPECIES,
    )
    class_names = [node.name for node in ast.walk(ast.parse(source)) if isinstance(node, ast.ClassDef)]
    assert len(class_names) == len(set(class_names)), "planner class names must be unique"
    assert sum(map(len, categories)) == len(set().union(*categories)), "planner class categories must be disjoint"
    assert set(class_names) == set().union(*categories), "planner ClassDef census has an unclassified species"


def test_every_planner_class_has_one_exact_structural_category() -> None:
    _assert_module_class_census(Path(plan_owner.__file__).read_text())


def test_module_class_census_rejects_a_new_phase_a_dataclass() -> None:
    source = Path(plan_owner.__file__).read_text().replace(
        "# _FIXED_DATE_PHASE_B_SENTINEL",
        "@dataclass(frozen=True)\nclass UnclassifiedRichCopy:\n    owner: object\n\n# _FIXED_DATE_PHASE_B_SENTINEL",
    )
    with pytest.raises(AssertionError, match="unclassified species"):
        _assert_module_class_census(source)


def test_total_phase_a_species_matrix_is_generated_from_read_sites(
    primary_input: FinlandActualEnactedFixedDatePlanInput,
    replication_input: FinlandActualEnactedFixedDatePlanInput,
    mixed_positive_non_positive_input: FinlandActualEnactedFixedDatePlanInput,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    audit = _phase_a_read_totality_audit(Path(plan_owner.__file__).read_text())
    original = plan_owner._phase_a_exact
    observed: list[_ObservedPhaseAExact] = []

    def recording_exact(
        owner: object,
        field_name: str | None,
        exact_type: type,
        field_path: str,
        failures: list[str],
        *,
        allow_none: bool = False,
    ) -> object:
        site = _runtime_exact_site(audit.sites)
        raw = owner if field_name is None or owner is None else object.__getattribute__(owner, field_name)
        observed.append(_ObservedPhaseAExact(site=site, field_path=field_path, exact_type=exact_type, raw_is_none=raw is None, raw_is_exact=type(raw) is exact_type))
        return original(owner, field_name, exact_type, field_path, failures, allow_none=allow_none)

    scenarios = _phase_a_coverage_inputs(primary_input, replication_input, mixed_positive_non_positive_input)
    monkeypatch.setattr(plan_owner, "_phase_a_exact", recording_exact)
    observed_by_scenario: list[tuple[FinlandActualEnactedFixedDatePlanInput, frozenset[_PhaseAExactSite]]] = []
    for scenario in scenarios:
        start = len(observed)
        _close(scenario)
        observed_by_scenario.append((scenario, frozenset(item.site for item in observed[start:])))
    observed_sites = {item.site for item in observed}
    uncovered = set(audit.sites) - observed_sites
    assert len(uncovered) == 0, sorted(uncovered, key=lambda site: (site.lineno, site.col_offset))
    for site in (item for item in audit.sites if item.allow_none):
        site_observations = tuple(item for item in observed if item.site == site)
        assert any(item.raw_is_none for item in site_observations), site
        assert any(item.raw_is_exact for item in site_observations), site

    for target in audit.sites:
        injected = False

        def rejecting_exact(
            owner: object,
            field_name: str | None,
            exact_type: type,
            field_path: str,
            failures: list[str],
            *,
            allow_none: bool = False,
            target_site: _PhaseAExactSite = target,
        ) -> object:
            nonlocal injected
            if not injected and _runtime_exact_site(audit.sites) == target_site:
                injected = True
                return original(object(), None, exact_type, field_path, failures, allow_none=allow_none)
            return original(owner, field_name, exact_type, field_path, failures, allow_none=allow_none)

        monkeypatch.setattr(plan_owner, "_phase_a_exact", rejecting_exact)
        scenario = next(candidate for candidate, sites in observed_by_scenario if target in sites)
        try:
            closed = _close(scenario)
        except plan_owner.FinlandActualEnactedFixedDateClosureAdmissionError as error:
            assert error.reason_code is FinlandActualEnactedFixedDateClosureReason.WRONG_BOUNDARY_SPECIES
            assert error.field_path == "checked_handoff"
        except FinlandActualEnactedFixedDatePlanInvariantError as error:
            pytest.fail(f"{target} escaped phase A: {error}")
        else:
            result = produce_finland_actual_enacted_fixed_date_plan(closed)
            assert type(result) is PlanUnavailable, target
            observations = (*closed.population_observations, *(item for relation in closed.relations for item in relation.observations))
            reasons = (*[item.reason_code for item in observations], *[item.reason_code for item in closed.residuals])
            assert any(plan_owner._DIAGNOSTIC_REASON_BY_REASON[reason] is FinlandActualEnactedFixedDateClosureReason.WRONG_BOUNDARY_SPECIES for reason in reasons), target
        assert injected, target


_PHASE_A_READ_ATTACK_FIXTURES = (
    ("alias", "def attack(owner):\n    alias = owner\n    return alias.field"),
    ("nested_parameter", "def attack(owner):\n    def nested(parameter):\n        return parameter.field\n    return nested(owner)"),
    ("lambda", "def attack(owner):\n    return (lambda value: value.field)(owner)"),
    ("comprehension", "def attack(values):\n    return tuple(value.field for value in values)"),
    ("getattr", "def attack(owner):\n    return getattr(owner, 'field')"),
    ("destructuring", "def attack(owner):\n    first, second = owner\n    return first"),
    ("unannotated_helper", "def helper(value):\n    return value.field\ndef attack(owner):\n    return helper(owner)"),
    ("rich_method", "def attack(owner):\n    return owner.method()"),
    ("external_helper", "def attack(owner):\n    return outside_phase_a(owner)"),
    ("rich_scalar_sink", "def attack(owner, failures):\n    return tuple(_phase_a_exact(owner, None, RichOwner, 'owner', failures))"),
    ("rich_return", "def attack(owner, failures):\n    return _phase_a_exact(owner, None, RichOwner, 'owner', failures)"),
    ("rich_return_chain", "def helper(owner, failures):\n    return _phase_a_exact(owner, None, RichOwner, 'owner', failures)\ndef attack(owner, failures):\n    return helper(owner, failures)"),
    ("rich_copy_constructor", "@dataclass(frozen=True)\nclass RichCopy:\n    owner: RichOwner\n    @classmethod\n    def from_owner(cls, owner, failures):\n        return cls(owner=_phase_a_exact(owner, None, RichOwner, 'owner', failures))"),
    ("malformed_accessor", "def attack(owner, failures):\n    return _phase_a_exact(owner.field, 'field', str, 'owner.field', failures)"),
)


@pytest.mark.parametrize(("attack_name", "body"), _PHASE_A_READ_ATTACK_FIXTURES, ids=[item[0] for item in _PHASE_A_READ_ATTACK_FIXTURES])
def test_phase_a_read_grammar_attack_fixture_is_rejected(attack_name: str, body: str) -> None:
    assert attack_name
    fixture = f"# _FIXED_DATE_PHASE_A_SENTINEL\n{body}\n# _FIXED_DATE_PHASE_B_SENTINEL\n"
    with pytest.raises(AssertionError, match="phase-A read grammar violations|outside the phase-A read grammar"):
        _phase_a_read_totality_audit(fixture)


def test_phase_a_read_grammar_allows_scalar_exact_return() -> None:
    fixture = """
# _FIXED_DATE_PHASE_A_SENTINEL
def attack(owner, failures):
    return _phase_a_exact(owner, None, str, 'owner', failures)
# _FIXED_DATE_PHASE_B_SENTINEL
"""
    audit = _phase_a_read_totality_audit(fixture)
    assert audit.sites


def test_phase_a_exact_is_the_one_audited_accessor() -> None:
    source = Path(plan_owner.__file__).read_text()
    tree, nodes, _, _ = _phase_a_region(source)
    accessor = next(node for node in tree.body if isinstance(node, ast.FunctionDef) and node.name == "_phase_a_exact")
    assert [item.arg for item in accessor.args.args] == ["owner", "field_name", "exact_type", "field_path", "failures"]
    assert [item.arg for item in accessor.args.kwonlyargs] == ["allow_none"]
    assert len(accessor.args.kw_defaults) == 1 and isinstance(accessor.args.kw_defaults[0], ast.Constant) and accessor.args.kw_defaults[0].value is False
    assert all(item.annotation is not None for item in accessor.args.args)
    assert [ast.unparse(item.annotation) for item in accessor.args.args if item.annotation is not None] == ["object", "str | None", "type[T]", "str", "list[str]"]
    assert accessor.returns is not None
    assert ast.unparse(accessor.returns) == "T | None"
    assert not any(isinstance(node, (ast.Try, ast.TryStar)) for node in ast.walk(accessor))
    reads = [node for node in ast.walk(accessor) if isinstance(node, ast.Attribute) and node.attr == "__getattribute__"]
    assert len(reads) == 1 and ast.unparse(reads[0]) == "object.__getattribute__"
    assert sum(isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute) and ast.unparse(node.func) == "failures.append" for node in ast.walk(accessor)) == 2
    assert any(isinstance(node, ast.Compare) and ast.unparse(node) == "type(value) is not exact_type" for node in ast.walk(accessor))
    assert not any(isinstance(node, ast.Call) and isinstance(node.func, ast.Name) and node.func.id in {"getattr", "hasattr", "vars"} for node in nodes)
    signature = inspect.signature(plan_owner._phase_a_exact)
    assert tuple(signature.parameters) == ("owner", "field_name", "exact_type", "field_path", "failures", "allow_none")


def test_cross_act_address_container_species_is_guarded(
    replication_input: FinlandActualEnactedFixedDatePlanInput,
) -> None:
    valid = _cross_act_plan_input(replication_input)
    changed = copy.deepcopy(valid)
    qualification = changed.date_facts.facts[0].qualification
    assert qualification is not None and qualification.cross_act_commencement_change is not None
    address = qualification.cross_act_commencement_change.target_address
    assert address is not None
    object.__setattr__(address, "path", list(address.path))
    closed = _close(changed)
    assert closed.closed_input_root != _close(valid).closed_input_root
    assert type(closed.relations[0].terminal) is InvalidBoundaryInput
    assert FinlandActualEnactedFixedDateClosureReason.QUALIFICATION_WRONG_BOUNDARY_SPECIES in {
        item.reason_code for item in closed.relations[0].observations
    }


def test_nonselected_qualification_family_species_is_still_inspected(
    primary_input: FinlandActualEnactedFixedDatePlanInput,
) -> None:
    first = primary_input.date_facts.facts[0]
    qualification = copy.deepcopy(_cross_source_qualification(first))
    object.__setattr__(qualification, "cross_act_commencement_residual", object())
    closed = _close(
        _replace_first_fact(primary_input, dataclasses.replace(first, qualification=qualification))
    )
    assert type(closed.relations[0].terminal) is InvalidBoundaryInput
    assert FinlandActualEnactedFixedDateClosureReason.QUALIFICATION_WRONG_BOUNDARY_SPECIES in {
        item.reason_code for item in closed.relations[0].observations
    }


def test_w2a_positive_pair_disagreement_is_a_typed_invalid_terminal(
    primary_input: FinlandActualEnactedFixedDatePlanInput,
) -> None:
    changed = copy.deepcopy(primary_input)
    account = changed.checked_handoff.account
    terminal = account.member_terminals[0]
    assert type(terminal) is plan_owner.CompiledExactSectionReplace
    object.__setattr__(terminal.occurrence, "occurrence_id", _ROOT_ZERO)
    closed = _close(changed)
    agreement = primary_input.checked_handoff.agreement
    assert len(closed.relations) == agreement.positive_terminal_total
    relation = next(
        item for item in closed.relations
        if item.terminal.occurrence_id == agreement.occurrence_ids[0]
    )
    assert type(relation.terminal) is InvalidBoundaryInput
    assert relation.terminal.occurrence_id == agreement.occurrence_ids[0]
    assert relation.terminal.replace_action_root == agreement.replace_action_roots[0]
    assert FinlandActualEnactedFixedDateClosureReason.STALE_W2A_BINDING in {
        observation.reason_code for observation in closed.population_observations
    }


def test_w2a_account_pair_disagreement_changes_every_account_commitment(
    primary_input: FinlandActualEnactedFixedDatePlanInput,
) -> None:
    closed_inputs: list[FinlandActualEnactedFixedDateClosedInput] = []
    results: list[PlanUnavailable] = []
    for occurrence_id in (_ROOT_ZERO, _ROOT_ONE):
        changed = copy.deepcopy(primary_input)
        terminal = changed.checked_handoff.account.member_terminals[0]
        assert type(terminal) is CompiledExactSectionReplace
        object.__setattr__(terminal.occurrence, "occurrence_id", occurrence_id)
        closed = _close(changed)
        result = produce_finland_actual_enacted_fixed_date_plan(closed)
        assert type(result) is PlanUnavailable
        closed_inputs.append(closed)
        results.append(result)
    observations = [
        next(
            observation
            for observation in closed.population_observations
            if observation.proposition is FinlandActualEnactedFixedDateClosureProposition.W2A_CHECKED_BINDING
        )
        for closed in closed_inputs
    ]
    assert all(type(closed.relations[0].terminal) is InvalidBoundaryInput for closed in closed_inputs)
    assert len({observation.evidence_commitment_root for observation in observations}) == 2
    assert len({closed.closed_input_root for closed in closed_inputs}) == 2
    assert len({result.account.account_root for result in results}) == 2


def test_cross_act_residual_uses_status_owned_unavailability_reason(
    primary_input: FinlandActualEnactedFixedDatePlanInput,
) -> None:
    first = primary_input.date_facts.facts[0]
    qualification = FixedEntryIntoForceQualification(
        qualification_status=FixedEntryIntoForceQualificationStatus.UNRESOLVED,
        reason_code="fi_entry_into_force_act_ambiguous",
        cross_act_commencement_residual=CrossActCommencementResidual(
            source_ref="2026/87",
            reason_code="fi_cross_act_commencement_schedule_unqualified",
            clause_snippet="cross-act commencement remains unresolved",
        ),
    )
    relation = _close(
        _replace_first_fact(primary_input, dataclasses.replace(first, qualification=qualification))
    ).relations[0]
    assert type(relation.terminal) is UnavailableFixedDateFact
    relation_reasons = {observation.reason_code for observation in relation.observations}
    assert FinlandActualEnactedFixedDateClosureReason.QUALIFICATION_UNRESOLVED in relation_reasons
    assert FinlandActualEnactedFixedDateClosureReason.FIXED_AUTHORITY_ABSENT not in relation_reasons


def test_closed_input_has_no_reachable_rich_upstream_objects(
    primary_input: FinlandActualEnactedFixedDatePlanInput,
) -> None:
    closed = _close(primary_input)
    allowed = {
        "FinlandActualEnactedFixedDateClosedInput",
        "FinlandActualEnactedFixedDateW2ABinding",
        "FinlandActualEnactedFixedDateClosureObservation",
        "IncludedFixedDateOccurrence",
        "ExcludedHistoryDomain",
        "ExcludedApplicability",
        "UnavailableFixedDateFact",
        "ContradictedFixedDateFact",
        "InvalidBoundaryInput",
        "FinlandActualEnactedFixedDateOccurrenceRelation",
        "FinlandActualEnactedFixedDateInputCrosswalkRow",
        "FinlandActualEnactedFixedDateClosureResidual",
        "FinlandActualEnactedFixedDateWholeSectionWriteRegion",
        "LegalAddress",
    }
    seen: set[int] = set()
    stack: list[object] = [closed]
    found: set[str] = set()
    while stack:
        value = stack.pop()
        if id(value) in seen or value is None:
            continue
        seen.add(id(value))
        value_type = type(value)
        if dataclasses.is_dataclass(value):
            name = value_type.__name__
            found.add(name)
            assert name in allowed
            stack.extend(getattr(value, field.name) for field in dataclasses.fields(value))
        elif isinstance(value, tuple):
            stack.extend(value)
        elif isinstance(value, (str, int, bool, dt.date, Enum)):
            continue
    assert found
    assert not any("Ingress" in name for name in found)


def test_fact_population_root_is_minimal_and_order_insensitive(
    primary_input: FinlandActualEnactedFixedDatePlanInput,
) -> None:
    population = primary_input.date_facts
    projection = population.facts[0]
    reordered = dataclasses.replace(
        primary_input,
        date_facts=FinlandActualEnactedFixedDateFactPopulation.from_facts(
            tuple(reversed(population.facts))
        ),
    )
    assert population.claimed_population_root == reordered.date_facts.claimed_population_root
    assert _close(primary_input).closed_input_root == _close(reordered).closed_input_root
    changed_clause = copy.deepcopy(projection)
    assert changed_clause.qualification is not None
    assert changed_clause.qualification.authority is not None
    object.__setattr__(changed_clause.qualification.authority, "clause_text", "minimal root witness")
    changed = _replace_first_fact(primary_input, changed_clause)
    assert changed.date_facts.claimed_population_root != population.claimed_population_root


def test_wrong_species_fact_multiset_roots_are_order_independent(
    primary_input: FinlandActualEnactedFixedDatePlanInput,
) -> None:
    first, second = primary_input.date_facts.facts
    wrong = object()
    placements = (
        (wrong, first, second),
        (first, wrong, second),
        (first, second, wrong),
    )
    populations = tuple(
        FinlandActualEnactedFixedDateFactPopulation.from_facts(
            facts  # ty: ignore[invalid-argument-type]
        )
        for facts in placements
    )
    closed_inputs = tuple(
        _close(dataclasses.replace(primary_input, date_facts=population))
        for population in populations
    )
    results = tuple(produce_finland_actual_enacted_fixed_date_plan(closed) for closed in closed_inputs)
    assert all(type(result) is PlanUnavailable for result in results)
    assert len({population.claimed_population_root for population in populations}) == 1
    assert len({closed.fact_population_root for closed in closed_inputs}) == 1
    assert len({closed.closed_input_root for closed in closed_inputs}) == 1
    assert len({result.account.account_root for result in results}) == 1
    doubled = FinlandActualEnactedFixedDateFactPopulation.from_facts(
        (first, second, wrong, object())  # ty: ignore[invalid-argument-type]
    )
    assert doubled.claimed_population_root != populations[0].claimed_population_root


def test_empty_fact_relation_observations_have_proposition_owned_roots(
    primary_input: FinlandActualEnactedFixedDatePlanInput,
) -> None:
    closed = _close(
        dataclasses.replace(
            primary_input,
            date_facts=FinlandActualEnactedFixedDateFactPopulation.from_facts(()),
        )
    )
    roots = tuple(observation.evidence_commitment_root for observation in closed.relations[0].observations)
    assert len(roots) == 9
    assert len(set(roots)) == 9


def test_fact_population_duplicate_and_extra_receipts_are_total(
    primary_input: FinlandActualEnactedFixedDatePlanInput,
) -> None:
    first = primary_input.date_facts.facts[0]
    duplicate = dataclasses.replace(
        primary_input,
        date_facts=FinlandActualEnactedFixedDateFactPopulation.from_facts(
            (first, first, *primary_input.date_facts.facts[1:])
        ),
    )
    closed_duplicate = _close(duplicate)
    assert type(closed_duplicate.relations[0].terminal) is InvalidBoundaryInput

    extra = dataclasses.replace(first, occurrence_id=_ROOT_TWO)
    changed = dataclasses.replace(
        primary_input,
        date_facts=FinlandActualEnactedFixedDateFactPopulation.from_facts(
            (*primary_input.date_facts.facts, extra)
        ),
    )
    closed_extra = _close(changed)
    assert type(_produce(changed)) is PlanUnavailable
    assert len(closed_extra.residuals) == 1
    assert closed_extra.residuals[0].reason_code is FinlandActualEnactedFixedDateClosureReason.EXTRA_FACT


def test_missing_fact_stays_unavailable_with_a_valid_sibling(
    primary_input: FinlandActualEnactedFixedDatePlanInput,
) -> None:
    closed = _close(
        dataclasses.replace(
            primary_input,
            date_facts=FinlandActualEnactedFixedDateFactPopulation.from_facts(
                (primary_input.date_facts.facts[0],)
            ),
        )
    )
    assert type(closed.relations[0].terminal) is IncludedFixedDateOccurrence
    assert type(closed.relations[1].terminal) is UnavailableFixedDateFact
    assert type(_produce(dataclasses.replace(
        primary_input,
        date_facts=FinlandActualEnactedFixedDateFactPopulation.from_facts(
            (primary_input.date_facts.facts[0],)
        ),
    ))) is PlanUnavailable


def test_wrong_profile_and_policy_terminals_are_distinct(
    primary_input: FinlandActualEnactedFixedDatePlanInput,
) -> None:
    profile = dataclasses.replace(primary_input.profile, profile_id="coherent_other_history_domain")
    history = _close(dataclasses.replace(primary_input, profile=profile))
    policy = BranchContext(authority_layer="proposal", legal_status="commenced", branch_id="proposal")
    applicability = _close(dataclasses.replace(primary_input, policy=policy))
    assert all(type(relation.terminal) is ExcludedHistoryDomain for relation in history.relations)
    assert all(type(relation.terminal) is ExcludedApplicability for relation in applicability.relations)
    assert type(_produce(dataclasses.replace(primary_input, profile=profile))) is Produced
    assert type(_produce(dataclasses.replace(primary_input, policy=policy))) is Produced


@pytest.mark.parametrize(
    ("perturbation", "expected_terminal"),
    (("source", ContradictedFixedDateFact), ("anchor", InvalidBoundaryInput)),
)
def test_source_and_authority_subject_perturbations_have_ruled_terminals(
    primary_input: FinlandActualEnactedFixedDatePlanInput,
    perturbation: str,
    expected_terminal: type,
) -> None:
    first = primary_input.date_facts.facts[0]
    if perturbation == "source":
        projection = first.source_witness
        assert projection is not None
        changed = dataclasses.replace(projection, source_statute="2099/999")
        candidate = _replace_first_fact(primary_input, dataclasses.replace(first, source_witness=changed))
    else:
        qualification = first.qualification
        assert qualification is not None and qualification.authority is not None
        authority = copy.deepcopy(qualification.authority)
        object.__setattr__(authority.source_anchor, "source_artifact_id", "2099/999")
        candidate = _replace_first_fact(
            primary_input,
            dataclasses.replace(first, qualification=dataclasses.replace(qualification, authority=authority)),
        )
    assert type(_close(candidate).relations[0].terminal) is expected_terminal


def test_cross_source_family_is_history_excluded_and_absent_authority_unavailable(
    primary_input: FinlandActualEnactedFixedDatePlanInput,
) -> None:
    first = primary_input.date_facts.facts[0]
    cross_source = _replace_first_fact(
        primary_input,
        dataclasses.replace(first, qualification=_cross_source_qualification(first)),
    )
    absent = _replace_first_fact(
        primary_input,
        dataclasses.replace(
            first,
            qualification=FixedEntryIntoForceQualification(
                qualification_status=FixedEntryIntoForceQualificationStatus.ABSENT,
                reason_code="fi_entry_into_force_source_unavailable",
            ),
        ),
    )
    assert type(_close(cross_source).relations[0].terminal) is ExcludedHistoryDomain
    assert type(_close(absent).relations[0].terminal) is UnavailableFixedDateFact


def test_terminal_precedence_is_invalid_over_unavailable_over_contradicted(
    primary_input: FinlandActualEnactedFixedDatePlanInput,
) -> None:
    first = primary_input.date_facts.facts[0]
    candidate = _replace_first_fact(
        primary_input,
        dataclasses.replace(
            first,
            source_witness=None,
            qualification=FixedEntryIntoForceQualification(
                qualification_status=FixedEntryIntoForceQualificationStatus.UNRESOLVED,
                reason_code="fi_entry_into_force_act_ambiguous",
            ),
        ),
    )
    relation = _close(candidate).relations[0]
    assert type(relation.terminal) is UnavailableFixedDateFact
    assert FinlandActualEnactedFixedDateClosureReason.SOURCE_PROJECTION_ABSENT in {
        observation.reason_code for observation in relation.observations
    }


def test_unknown_policy_is_unavailable_and_coherent_nonselected_policy_is_excluded(
    primary_input: FinlandActualEnactedFixedDatePlanInput,
) -> None:
    unknown = dataclasses.replace(
        primary_input,
        policy=BranchContext(authority_layer="unbound", legal_status="unknown"),
    )
    selected = dataclasses.replace(
        primary_input,
        policy=BranchContext(authority_layer="proposal", legal_status="commenced", branch_id="proposal"),
    )
    assert all(type(relation.terminal) is UnavailableFixedDateFact for relation in _close(unknown).relations)
    assert all(type(relation.terminal) is ExcludedApplicability for relation in _close(selected).relations)


def test_closed_input_mutation_is_rejected_by_planner(
    primary_input: FinlandActualEnactedFixedDatePlanInput,
) -> None:
    closed = copy.copy(_close(primary_input))
    object.__setattr__(closed, "profile_root", _ROOT_ZERO)
    with pytest.raises(Exception, match="closed input commitment"):
        produce_finland_actual_enacted_fixed_date_plan(closed)


def test_positive_constructor_is_exactly_owned() -> None:
    fields = {field.name for field in dataclasses.fields(plan_owner.IncludedFixedDateOccurrence)}
    assert fields == {
        "occurrence_id",
        "replace_action_root",
        "affecting_work_id",
        "affected_work_id",
        "write_region",
        "source_member_order",
        "source_use_evidence_root",
    }


def test_closed_profile_id_is_absent_and_profile_root_is_derived(
    primary_input: FinlandActualEnactedFixedDatePlanInput,
) -> None:
    fields = {field.name: field for field in dataclasses.fields(FinlandActualEnactedFixedDateClosedInput)}
    assert "profile_id" not in fields
    assert fields["profile_root"].init is False
    closed = _close(primary_input)
    selected = next(
        observation
        for observation in closed.population_observations
        if observation.proposition is FinlandActualEnactedFixedDateClosureProposition.SELECTED_PLAN_PROFILE
    )
    assert closed.profile_root == selected.evidence_commitment_root
    constructor_values = {
        field.name: getattr(closed, field.name)
        for field in dataclasses.fields(closed)
        if field.init
    }
    constructor_values["profile_root"] = closed.profile_root
    with pytest.raises(TypeError):
        type(closed)(**constructor_values)
    assert "profile_id" not in inspect.getsource(plan_owner._decide_source_domain)
    assert "profile_id" not in inspect.getsource(plan_owner._decide_occurrence_profile)


def test_w2a_crosswalk_conserves_member_and_residual_population() -> None:
    _, populations = _run_process_route(
        amendment_id="2026/87",
        parent_id="2023/127",
        request=_request(),
        member_sink_present=True,
    )
    checked = _checked(populations[0])
    closed = _close(_plan_input(checked))
    assert len(closed.input_crosswalk) == closed.w2a_binding.input_member_total + closed.w2a_binding.upstream_residual_terminal_total


def test_w2a_crosswalk_conserves_positive_and_nonpositive_members(
    mixed_positive_non_positive_input: FinlandActualEnactedFixedDatePlanInput,
) -> None:
    closed = _close(mixed_positive_non_positive_input)
    assert len(closed.relations) == 1
    assert type(closed.relations[0].terminal) is IncludedFixedDateOccurrence
    assert len(closed.input_crosswalk) == 2
    owner_kinds = {row.owner_kind for row in closed.input_crosswalk}
    assert owner_kinds == {
        plan_owner.FinlandPlanInputOwnerKind.POSITIVE_OCCURRENCE,
        plan_owner.FinlandPlanInputOwnerKind.NON_POSITIVE_MEMBER,
    }
    assert not closed.residuals
    result = _produce(mixed_positive_non_positive_input)
    assert type(result) is Produced
    assert result.account.coverage.w2a_non_positive_total == 1
    assert result.account.coverage.included_total == 1


def _assert_unreadable_w2a_slot(
    closed: FinlandActualEnactedFixedDateClosedInput,
    *,
    owner_kind: FinlandPlanInputOwnerKind,
    collection: str,
    slot_index: int,
    failed_field_path: str,
) -> None:
    rows = tuple(row for row in closed.input_crosswalk if row.owner_kind is owner_kind)
    assert len(rows) == 1
    row = rows[0]
    expected = leaf_hash(
        "fi.actual_enacted_fixed_date_plan.unreadable_w2a_slot.v1",
        {
            "schema": "lawvm.fi.actual_enacted_fixed_date_plan.unreadable_w2a_slot.v1",
            "checked_population_root": closed.w2a_binding.checked_population_root,
            "successful_population_root": closed.w2a_binding.successful_population_root,
            "account_root": closed.w2a_binding.account_root,
            "input_member_total": closed.w2a_binding.input_member_total,
            "positive_terminal_total": closed.w2a_binding.positive_terminal_total,
            "non_positive_terminal_total": closed.w2a_binding.non_positive_terminal_total,
            "upstream_residual_terminal_total": closed.w2a_binding.upstream_residual_terminal_total,
            "collection": collection,
            "slot_index": slot_index,
            "failed_field_path": failed_field_path,
        },
    )
    assert (row.input_ref, row.owner_ref, row.source_member_order) == (expected, None, None)
    assert sum(
        residual.reason_code is FinlandActualEnactedFixedDateClosureReason.WRONG_BOUNDARY_SPECIES
        and residual.witness_commitment_root == expected
        for residual in closed.residuals
    ) == 1


def test_wrong_nonpositive_w2a_row_is_a_conserved_unreadable_slot(
    mixed_positive_non_positive_input: FinlandActualEnactedFixedDatePlanInput,
) -> None:
    changed = copy.deepcopy(mixed_positive_non_positive_input)
    account = changed.checked_handoff.account
    object.__setattr__(account, "member_terminals", (account.member_terminals[0], object()))
    closed = _close(changed)
    assert type(produce_finland_actual_enacted_fixed_date_plan(closed)) is PlanUnavailable
    assert len(closed.input_crosswalk) == closed.w2a_binding.input_member_total + closed.w2a_binding.upstream_residual_terminal_total
    assert len(closed.relations) == 1 and type(closed.relations[0].terminal) is IncludedFixedDateOccurrence
    _assert_unreadable_w2a_slot(
        closed,
        owner_kind=FinlandPlanInputOwnerKind.UNREADABLE_NON_POSITIVE_MEMBER_SLOT,
        collection="member_terminals",
        slot_index=1,
        failed_field_path="checked_handoff.account.member_terminals[1]",
    )


def test_wrong_upstream_w2a_row_is_a_conserved_unreadable_slot() -> None:
    plan_input = _plan_input(_checked(_synthetic_population(labels=("7", "8"), with_excess=True)))
    changed = copy.deepcopy(plan_input)
    account = changed.checked_handoff.account
    assert len(account.upstream_residuals) == 1
    object.__setattr__(account, "upstream_residuals", (object(),))
    closed = _close(changed)
    assert type(produce_finland_actual_enacted_fixed_date_plan(closed)) is PlanUnavailable
    assert len(closed.input_crosswalk) == closed.w2a_binding.input_member_total + closed.w2a_binding.upstream_residual_terminal_total
    _assert_unreadable_w2a_slot(
        closed,
        owner_kind=FinlandPlanInputOwnerKind.UNREADABLE_UPSTREAM_RESIDUAL_SLOT,
        collection="upstream_residuals",
        slot_index=0,
        failed_field_path="checked_handoff.account.upstream_residuals[0]",
    )


def test_wrong_upstream_residual_id_is_a_conserved_unreadable_slot() -> None:
    plan_input = _plan_input(_checked(_synthetic_population(labels=("7", "8"), with_excess=True)))
    changed = copy.deepcopy(plan_input)
    account = changed.checked_handoff.account
    assert len(account.upstream_residuals) == 1
    object.__setattr__(account.upstream_residuals[0], "residual_id", object())
    closed = _close(changed)
    _assert_unreadable_w2a_slot(
        closed,
        owner_kind=FinlandPlanInputOwnerKind.UNREADABLE_UPSTREAM_RESIDUAL_SLOT,
        collection="upstream_residuals",
        slot_index=0,
        failed_field_path="checked_handoff.account.upstream_residuals[0].residual_id",
    )


def test_unreadable_positive_w2a_member_cannot_be_reclassified_as_nonpositive(
    mixed_positive_non_positive_input: FinlandActualEnactedFixedDatePlanInput,
) -> None:
    changed = copy.deepcopy(mixed_positive_non_positive_input)
    account = changed.checked_handoff.account
    object.__setattr__(account, "member_terminals", (object(), account.member_terminals[1]))
    with pytest.raises(plan_owner.FinlandActualEnactedFixedDateClosureAdmissionError):
        _close(changed)


def test_wrong_outer_checked_wrapper_raises_typed_admission_error(
    primary_input: FinlandActualEnactedFixedDatePlanInput,
) -> None:
    changed = copy.deepcopy(primary_input)
    object.__setattr__(changed, "checked_handoff", object())
    with pytest.raises(plan_owner.FinlandActualEnactedFixedDateClosureAdmissionError) as caught:
        _close(changed)
    assert caught.value.reason_code is FinlandActualEnactedFixedDateClosureReason.WRONG_BOUNDARY_SPECIES
    assert caught.value.field_path == "checked_handoff"
    assert caught.value.expected_owner == "FinlandCheckedCompiledExactSectionReplace"


def test_unreadable_mandatory_binding_raises_typed_admission_error(
    primary_input: FinlandActualEnactedFixedDatePlanInput,
) -> None:
    changed = copy.deepcopy(primary_input)
    object.__setattr__(changed.checked_handoff, "account", object())
    object.__setattr__(changed.checked_handoff, "agreement", object())
    with pytest.raises(plan_owner.FinlandActualEnactedFixedDateClosureAdmissionError):
        _close(changed)


def test_finite_reason_population_and_terminal_tables_are_exact() -> None:
    expected_reasons = {
        "W2A_CHECKED_BINDING": {"W2A_BINDING_CURRENT", "STALE_W2A_BINDING", "WRONG_BOUNDARY_SPECIES"},
        "SOURCE_AVAILABILITY": {"SOURCE_AVAILABLE", "SOURCE_PROJECTION_ABSENT", "SOURCE_RECORD_ABSENT", "SOURCE_WITNESS_BLOCKED", "SOURCE_AVAILABILITY_WRONG_BOUNDARY_SPECIES", "SOURCE_AVAILABILITY_NOT_EVALUATED"},
        "SOURCE_DOMAIN_ADMISSION": {"SOURCE_DOMAIN_ADMITTED", "SOURCE_DOMAIN_EXCLUDED", "SOURCE_DOMAIN_WRONG_BOUNDARY_SPECIES", "SOURCE_DOMAIN_NOT_EVALUATED"},
        "OCCURRENCE_PROFILE_ADMISSION": {"OCCURRENCE_PROFILE_ADMITTED", "OCCURRENCE_PROFILE_EXCLUDED", "OCCURRENCE_PROFILE_WRONG_BOUNDARY_SPECIES", "OCCURRENCE_PROFILE_NOT_EVALUATED"},
        "SELECTED_PLAN_PROFILE": {"PLAN_PROFILE_ADMITTED", "PLAN_PROFILE_EXCLUDED", "PLAN_PROFILE_WRONG_BOUNDARY_SPECIES"},
        "SELECTED_POLICY": {"POLICY_ADMITTED", "POLICY_EXCLUDED", "POLICY_UNAVAILABLE", "POLICY_WRONG_BOUNDARY_SPECIES"},
        "QUALIFICATION_DISPOSITION": {"QUALIFICATION_FIXED_DATE", "QUALIFICATION_ABSENT", "QUALIFICATION_UNRESOLVED", "TEMPORAL_FAMILY_EXCLUDED", "QUALIFICATION_WRONG_BOUNDARY_SPECIES", "QUALIFICATION_EVIDENCE_MISMATCH", "QUALIFICATION_NOT_EVALUATED"},
        "FIXED_AUTHORITY_COHERENCE": {"FIXED_AUTHORITY_COHERENT", "FIXED_AUTHORITY_ABSENT", "FIXED_AUTHORITY_WRONG_BOUNDARY_SPECIES", "FIXED_AUTHORITY_EVIDENCE_MISMATCH", "FIXED_AUTHORITY_NOT_EVALUATED"},
        "SUBJECT_AGREEMENT": {"SUBJECTS_AGREE", "SOURCE_SUBJECT_DISAGREEMENT", "SUBJECT_AGREEMENT_NOT_EVALUATED"},
        "SOURCE_USE_ROOT_AGREEMENT": {"SOURCE_EVIDENCE_AGREES", "SOURCE_EVIDENCE_DISAGREEMENT", "SOURCE_USE_ROOT_NOT_EVALUATED"},
        "LAW_WIDE_DATE_AGREEMENT": {"LAW_WIDE_FIXED_DATE_AGREES", "LAW_WIDE_FIXED_DATE_UNAVAILABLE", "LAW_WIDE_FIXED_DATE_DISAGREEMENT", "LAW_WIDE_DATE_WRONG_BOUNDARY_SPECIES", "LAW_WIDE_DATE_NOT_EVALUATED"},
        "FACT_MULTIPLICITY_JOIN": {"FACT_EXACT", "MISSING_FACT", "DUPLICATE_FACT", "EXTRA_FACT", "FACT_JOIN_WRONG_BOUNDARY_SPECIES"},
        "CLAIMED_FACT_POPULATION_ROOT": {"FACT_POPULATION_CURRENT", "STALE_FACT_POPULATION_ROOT", "FACT_POPULATION_WRONG_BOUNDARY_SPECIES"},
    }
    actual_reasons = {proposition.name: {reason.name for reason in reasons} for proposition, reasons in plan_owner._REASONS_BY_PROPOSITION.items()}
    assert actual_reasons == expected_reasons
    reason_sets = tuple(frozenset(reasons) for reasons in plan_owner._REASONS_BY_PROPOSITION.values())
    assert all(not (left & right) for index, left in enumerate(reason_sets) for right in reason_sets[index + 1 :])
    assert set().union(*reason_sets) == set(FinlandActualEnactedFixedDateClosureReason)
    assert plan_owner._PROPOSITION_BY_REASON == {reason: proposition for proposition, reasons in plan_owner._REASONS_BY_PROPOSITION.items() for reason in reasons}
    assert plan_owner._POPULATION_PROPOSITIONS == {
        FinlandActualEnactedFixedDateClosureProposition.W2A_CHECKED_BINDING,
        FinlandActualEnactedFixedDateClosureProposition.SELECTED_PLAN_PROFILE,
        FinlandActualEnactedFixedDateClosureProposition.SELECTED_POLICY,
        FinlandActualEnactedFixedDateClosureProposition.CLAIMED_FACT_POPULATION_ROOT,
    }
    relation_propositions = {
        FinlandActualEnactedFixedDateClosureProposition.SOURCE_AVAILABILITY,
        FinlandActualEnactedFixedDateClosureProposition.SOURCE_DOMAIN_ADMISSION,
        FinlandActualEnactedFixedDateClosureProposition.OCCURRENCE_PROFILE_ADMISSION,
        FinlandActualEnactedFixedDateClosureProposition.QUALIFICATION_DISPOSITION,
        FinlandActualEnactedFixedDateClosureProposition.FIXED_AUTHORITY_COHERENCE,
        FinlandActualEnactedFixedDateClosureProposition.SUBJECT_AGREEMENT,
        FinlandActualEnactedFixedDateClosureProposition.SOURCE_USE_ROOT_AGREEMENT,
        FinlandActualEnactedFixedDateClosureProposition.LAW_WIDE_DATE_AGREEMENT,
        FinlandActualEnactedFixedDateClosureProposition.FACT_MULTIPLICITY_JOIN,
    }
    terminal_types = {IncludedFixedDateOccurrence, ExcludedHistoryDomain, ExcludedApplicability, UnavailableFixedDateFact, ContradictedFixedDateFact, InvalidBoundaryInput}
    assert set(plan_owner._APPLICABLE_PROPOSITIONS_BY_TERMINAL) == terminal_types
    assert all(propositions == relation_propositions for propositions in plan_owner._APPLICABLE_PROPOSITIONS_BY_TERMINAL.values())
    assert len(relation_propositions) == 9
    assert all(plan_owner._DIAGNOSTIC_REASON_BY_REASON[reason] is FinlandActualEnactedFixedDateClosureReason.WRONG_BOUNDARY_SPECIES for reason in plan_owner._WRONG_BOUNDARY_REASONS)


@pytest.mark.parametrize("proposition", tuple(plan_owner._NOT_EVALUATED_REASON_BY_PROPOSITION))
def test_each_not_evaluated_reason_requires_its_prerequisite(
    primary_input: FinlandActualEnactedFixedDatePlanInput,
    proposition: FinlandActualEnactedFixedDateClosureProposition,
) -> None:
    assert FinlandActualEnactedFixedDateClosureProposition.FACT_MULTIPLICITY_JOIN not in plan_owner._NOT_EVALUATED_REASON_BY_PROPOSITION
    closed = _close(primary_input)
    relation = closed.relations[0]
    changed_observations = tuple(
        dataclasses.replace(item, reason_code=plan_owner._NOT_EVALUATED_REASON_BY_PROPOSITION[proposition]) if item.proposition is proposition else item
        for item in relation.observations
    )
    changed_relation = FinlandActualEnactedFixedDateOccurrenceRelation.from_phase_a(terminal=relation.terminal, observations=changed_observations)
    with pytest.raises(FinlandActualEnactedFixedDatePlanInvariantError, match="blocking prerequisite"):
        dataclasses.replace(closed, relations=(changed_relation, *closed.relations[1:]))


def test_missing_fact_rejects_downstream_success_observations(
    primary_input: FinlandActualEnactedFixedDatePlanInput,
) -> None:
    closed = _close(
        dataclasses.replace(
            primary_input,
            date_facts=FinlandActualEnactedFixedDateFactPopulation.from_facts(primary_input.date_facts.facts[1:]),
        )
    )
    relation = closed.relations[0]
    success_by_proposition = {
        FinlandActualEnactedFixedDateClosureProposition.SOURCE_AVAILABILITY: FinlandActualEnactedFixedDateClosureReason.SOURCE_AVAILABLE,
        FinlandActualEnactedFixedDateClosureProposition.SOURCE_DOMAIN_ADMISSION: FinlandActualEnactedFixedDateClosureReason.SOURCE_DOMAIN_ADMITTED,
        FinlandActualEnactedFixedDateClosureProposition.OCCURRENCE_PROFILE_ADMISSION: FinlandActualEnactedFixedDateClosureReason.OCCURRENCE_PROFILE_ADMITTED,
        FinlandActualEnactedFixedDateClosureProposition.QUALIFICATION_DISPOSITION: FinlandActualEnactedFixedDateClosureReason.QUALIFICATION_FIXED_DATE,
        FinlandActualEnactedFixedDateClosureProposition.FIXED_AUTHORITY_COHERENCE: FinlandActualEnactedFixedDateClosureReason.FIXED_AUTHORITY_COHERENT,
        FinlandActualEnactedFixedDateClosureProposition.SUBJECT_AGREEMENT: FinlandActualEnactedFixedDateClosureReason.SUBJECTS_AGREE,
        FinlandActualEnactedFixedDateClosureProposition.SOURCE_USE_ROOT_AGREEMENT: FinlandActualEnactedFixedDateClosureReason.SOURCE_EVIDENCE_AGREES,
        FinlandActualEnactedFixedDateClosureProposition.LAW_WIDE_DATE_AGREEMENT: FinlandActualEnactedFixedDateClosureReason.LAW_WIDE_FIXED_DATE_AGREES,
    }
    changed_relation = FinlandActualEnactedFixedDateOccurrenceRelation.from_phase_a(
        terminal=relation.terminal,
        observations=tuple(
            dataclasses.replace(observation, reason_code=success_by_proposition[observation.proposition])
            if observation.proposition in success_by_proposition
            else observation
            for observation in relation.observations
        ),
    )
    with pytest.raises(FinlandActualEnactedFixedDatePlanInvariantError, match="blocking prerequisite"):
        dataclasses.replace(closed, relations=(changed_relation, *closed.relations[1:]))


def test_closed_w2a_conservation_is_unconditional_with_residuals(
    primary_input: FinlandActualEnactedFixedDatePlanInput,
) -> None:
    first = primary_input.date_facts.facts[0]
    extra = dataclasses.replace(first, occurrence_id=_ROOT_TWO)
    closed = _close(dataclasses.replace(
        primary_input,
        date_facts=FinlandActualEnactedFixedDateFactPopulation.from_facts(
            (*primary_input.date_facts.facts, extra)
        ),
    ))
    assert closed.residuals
    with pytest.raises(FinlandActualEnactedFixedDatePlanInvariantError, match="W2A denominator"):
        dataclasses.replace(
            closed,
            relations=closed.relations[:-1],
            input_crosswalk=closed.input_crosswalk[:-1],
        )


def _closed_carrier_values(value: object) -> tuple[object, ...]:
    seen: set[int] = set()
    values: list[object] = []

    def visit(current: object) -> None:
        if current is None or id(current) in seen:
            return
        seen.add(id(current))
        if dataclasses.is_dataclass(current):
            if type(current).__module__ == plan_owner.__name__:
                values.append(current)
            for field in dataclasses.fields(current):
                visit(getattr(current, field.name))
        elif isinstance(current, tuple):
            for item in current:
                visit(item)

    visit(value)
    return tuple(values)


def _replace_closed_carrier_field(
    value: object,
    target: object,
    field_name: str,
    replacement: object,
) -> Any:
    if value is target:
        if not dataclasses.is_dataclass(value):
            raise AssertionError(f"carrier target is not a dataclass: {type(value).__name__}")
        fields = dataclasses.fields(value)
        field = next(field for field in fields if field.name == field_name)
        if field.init:
            constructor_values = {
                field.name: getattr(value, field.name)
                for field in fields
                if field.init
            }
            constructor_values[field_name] = replacement
            return type(value)(**constructor_values)
        copied = copy.copy(value)
        object.__setattr__(copied, field_name, replacement)
        return copied
    if dataclasses.is_dataclass(value):
        for field in dataclasses.fields(value):
            child = getattr(value, field.name)
            changed = _replace_closed_carrier_field(
                child,
                target,
                field_name,
                replacement,
            )
            if changed is child:
                continue
            if (
                type(value) is FinlandActualEnactedFixedDateClosedInput
                and field.name == "input_crosswalk"
                and field_name == "source_member_order"
                and type(target) is FinlandActualEnactedFixedDateInputCrosswalkRow
                and target.owner_kind is FinlandPlanInputOwnerKind.NON_POSITIVE_MEMBER
            ):
                changed = tuple(
                    sorted(
                        changed,
                        key=FinlandActualEnactedFixedDateInputCrosswalkRow.sort_key,
                    )
                )
            if field.init:
                constructor_values = {
                    nested.name: getattr(value, nested.name)
                    for nested in dataclasses.fields(value)
                    if nested.init
                }
                constructor_values[field.name] = changed
                return type(value)(**constructor_values)
            copied = copy.copy(value)
            object.__setattr__(copied, field.name, changed)
            return copied
    elif isinstance(value, tuple):
        for index, child in enumerate(value):
            changed = _replace_closed_carrier_field(
                child,
                target,
                field_name,
                replacement,
            )
            if changed is child:
                continue
            items = list(value)
            items[index] = changed
            return tuple(items)
    return value


def _closed_primary_variants(
    primary_input: FinlandActualEnactedFixedDatePlanInput,
) -> tuple[FinlandActualEnactedFixedDateClosedInput, ...]:
    first = primary_input.date_facts.facts[0]
    assert first.source_witness is not None
    variants = (
        primary_input,
        _replace_first_fact(
            primary_input,
            dataclasses.replace(
                first,
                qualification=_cross_source_qualification(first),
            ),
        ),
        dataclasses.replace(
            primary_input,
            policy=BranchContext(
                authority_layer="proposal",
                legal_status="commenced",
                branch_id="proposal",
            ),
        ),
        dataclasses.replace(
            primary_input,
            date_facts=FinlandActualEnactedFixedDateFactPopulation.from_facts(()),
        ),
        _replace_first_fact(
            primary_input,
            dataclasses.replace(
                first,
                source_witness=dataclasses.replace(
                    first.source_witness,
                    source_statute="2099/999",
                ),
            ),
        ),
        dataclasses.replace(
            primary_input,
            date_facts=FinlandActualEnactedFixedDateFactPopulation.from_facts(
                (first, first, *primary_input.date_facts.facts[1:])
            ),
        ),
        dataclasses.replace(
            primary_input,
            date_facts=FinlandActualEnactedFixedDateFactPopulation.from_facts(
                (
                    *primary_input.date_facts.facts,
                    dataclasses.replace(first, occurrence_id=_ROOT_TWO),
                )
            ),
        ),
    )
    return tuple(_close(variant) for variant in variants)


def _result_account_root(result: object) -> str:
    if type(result) is Produced:
        return result.account.account_root
    if type(result) is PlanUnavailable:
        return result.account.account_root
    if type(result) is PlanContradicted:
        return result.account.account_root
    raise AssertionError(f"unexpected planner result: {type(result).__name__}")


_FIELD_QUALIFIERS: dict[tuple[str, str], tuple[str | None, ...]] = {
    ("FinlandActualEnactedFixedDateWholeSectionWriteRegion", "address"): (None,),
    **{
        ("FinlandActualEnactedFixedDateW2ABinding", name): (None,)
        for name in (
            "checked_population_root",
            "successful_population_root",
            "account_root",
            "input_member_total",
            "positive_terminal_total",
            "non_positive_terminal_total",
            "upstream_residual_terminal_total",
        )
    },
    ("FinlandActualEnactedFixedDateClosureObservation", "reason_code"): (None,),
    ("FinlandActualEnactedFixedDateClosureObservation", "evidence_commitment_root"): (None,),
    **{
        ("IncludedFixedDateOccurrence", name): (None,)
        for name in (
            "occurrence_id",
            "replace_action_root",
            "affecting_work_id",
            "affected_work_id",
            "write_region",
            "source_member_order",
            "source_use_evidence_root",
        )
    },
    **{
        (name, field_name): (None,)
        for name in (
            "ExcludedHistoryDomain",
            "ExcludedApplicability",
            "UnavailableFixedDateFact",
            "ContradictedFixedDateFact",
            "InvalidBoundaryInput",
        )
        for field_name in ("occurrence_id", "replace_action_root")
    },
    ("FinlandActualEnactedFixedDateOccurrenceRelation", "terminal"): (None,),
    ("FinlandActualEnactedFixedDateOccurrenceRelation", "observations"): (None,),
    ("FinlandActualEnactedFixedDateInputCrosswalkRow", "input_ref"): (
        "POSITIVE_OCCURRENCE",
        "NON_POSITIVE_MEMBER",
        "UPSTREAM_RESIDUAL",
        "UNREADABLE_NON_POSITIVE_MEMBER_SLOT",
        "UNREADABLE_UPSTREAM_RESIDUAL_SLOT",
    ),
    ("FinlandActualEnactedFixedDateInputCrosswalkRow", "owner_kind"): (None,),
    ("FinlandActualEnactedFixedDateInputCrosswalkRow", "owner_ref"): (
        "POSITIVE_OCCURRENCE",
        "NON_POSITIVE_MEMBER",
        "UPSTREAM_RESIDUAL",
        "UNREADABLE_NON_POSITIVE_MEMBER_SLOT",
        "UNREADABLE_UPSTREAM_RESIDUAL_SLOT",
    ),
    ("FinlandActualEnactedFixedDateInputCrosswalkRow", "source_member_order"): (
        "POSITIVE_OCCURRENCE",
        "NON_POSITIVE_MEMBER",
        "UPSTREAM_RESIDUAL",
        "UNREADABLE_NON_POSITIVE_MEMBER_SLOT",
        "UNREADABLE_UPSTREAM_RESIDUAL_SLOT",
    ),
    ("FinlandActualEnactedFixedDateClosureResidual", "reason_code"): (None,),
    ("FinlandActualEnactedFixedDateClosureResidual", "witness_commitment_root"): (
        "EXTRA_FACT",
        "UNREADABLE_W2A_SLOT",
    ),
    ("FinlandActualEnactedFixedDateClosedInput", "w2a_binding"): (None,),
    ("FinlandActualEnactedFixedDateClosedInput", "law_wide_effective_date"): (None,),
    ("FinlandActualEnactedFixedDateClosedInput", "fact_population_root"): (None,),
    ("FinlandActualEnactedFixedDateClosedInput", "population_observations"): (None,),
    ("FinlandActualEnactedFixedDateClosedInput", "relations"): (None,),
    ("FinlandActualEnactedFixedDateClosedInput", "input_crosswalk"): (None,),
    ("FinlandActualEnactedFixedDateClosedInput", "residuals"): (None,),
}


_FREE_FIELDS = frozenset(
    {
        ("FinlandActualEnactedFixedDateWholeSectionWriteRegion", "address", None),
        ("FinlandActualEnactedFixedDateW2ABinding", "checked_population_root", None),
        ("FinlandActualEnactedFixedDateW2ABinding", "successful_population_root", None),
        ("FinlandActualEnactedFixedDateW2ABinding", "account_root", None),
        ("FinlandActualEnactedFixedDateClosureObservation", "evidence_commitment_root", None),
        ("IncludedFixedDateOccurrence", "affecting_work_id", None),
        ("IncludedFixedDateOccurrence", "affected_work_id", None),
        ("IncludedFixedDateOccurrence", "write_region", None),
        ("IncludedFixedDateOccurrence", "source_member_order", None),
        ("IncludedFixedDateOccurrence", "source_use_evidence_root", None),
        ("FinlandActualEnactedFixedDateOccurrenceRelation", "observations", None),
        (
            "FinlandActualEnactedFixedDateInputCrosswalkRow",
            "source_member_order",
            "POSITIVE_OCCURRENCE",
        ),
        (
            "FinlandActualEnactedFixedDateInputCrosswalkRow",
            "input_ref",
            "NON_POSITIVE_MEMBER",
        ),
        (
            "FinlandActualEnactedFixedDateInputCrosswalkRow",
            "owner_ref",
            "NON_POSITIVE_MEMBER",
        ),
        (
            "FinlandActualEnactedFixedDateInputCrosswalkRow",
            "source_member_order",
            "NON_POSITIVE_MEMBER",
        ),
        (
            "FinlandActualEnactedFixedDateInputCrosswalkRow",
            "input_ref",
            "UPSTREAM_RESIDUAL",
        ),
        (
            "FinlandActualEnactedFixedDateClosureResidual",
            "witness_commitment_root",
            "EXTRA_FACT",
        ),
        ("FinlandActualEnactedFixedDateClosedInput", "w2a_binding", None),
        ("FinlandActualEnactedFixedDateClosedInput", "law_wide_effective_date", None),
        ("FinlandActualEnactedFixedDateClosedInput", "fact_population_root", None),
        ("FinlandActualEnactedFixedDateClosedInput", "residuals", None),
    }
)


_REJECTED_FIELDS = frozenset(
    {
        ("FinlandActualEnactedFixedDateW2ABinding", name, None)
        for name in (
            "input_member_total",
            "positive_terminal_total",
            "non_positive_terminal_total",
            "upstream_residual_terminal_total",
        )
    }
    | {
        ("FinlandActualEnactedFixedDateClosureObservation", "reason_code", None),
    }
    | {
        ("IncludedFixedDateOccurrence", name, None)
        for name in ("occurrence_id", "replace_action_root")
    }
    | {
        (name, field_name, None)
        for name in (
            "ExcludedHistoryDomain",
            "ExcludedApplicability",
            "UnavailableFixedDateFact",
            "ContradictedFixedDateFact",
            "InvalidBoundaryInput",
        )
        for field_name in ("occurrence_id", "replace_action_root")
    }
    | {
        ("FinlandActualEnactedFixedDateOccurrenceRelation", "terminal", None),
        ("FinlandActualEnactedFixedDateInputCrosswalkRow", "owner_kind", None),
        ("FinlandActualEnactedFixedDateClosureResidual", "reason_code", None),
        ("FinlandActualEnactedFixedDateClosedInput", "population_observations", None),
        ("FinlandActualEnactedFixedDateClosedInput", "relations", None),
        ("FinlandActualEnactedFixedDateClosedInput", "input_crosswalk", None),
    }
    | {
        ("FinlandActualEnactedFixedDateInputCrosswalkRow", "input_ref", qualifier)
        for qualifier in (
            "POSITIVE_OCCURRENCE",
            "UNREADABLE_NON_POSITIVE_MEMBER_SLOT",
            "UNREADABLE_UPSTREAM_RESIDUAL_SLOT",
        )
    }
    | {
        ("FinlandActualEnactedFixedDateInputCrosswalkRow", "owner_ref", qualifier)
        for qualifier in (
            "POSITIVE_OCCURRENCE",
            "UPSTREAM_RESIDUAL",
            "UNREADABLE_NON_POSITIVE_MEMBER_SLOT",
            "UNREADABLE_UPSTREAM_RESIDUAL_SLOT",
        )
    }
    | {
        ("FinlandActualEnactedFixedDateInputCrosswalkRow", "source_member_order", qualifier)
        for qualifier in (
            "UPSTREAM_RESIDUAL",
            "UNREADABLE_NON_POSITIVE_MEMBER_SLOT",
            "UNREADABLE_UPSTREAM_RESIDUAL_SLOT",
        )
    }
    | {
        (
            "FinlandActualEnactedFixedDateClosureResidual",
            "witness_commitment_root",
            "UNREADABLE_W2A_SLOT",
        )
    }
)


def _all_field_disposition_entries() -> set[tuple[str, str, str | None]]:
    return {
        (species, field.name, qualifier)
        for species in _CLOSED_GRAMMAR
        for field in dataclasses.fields(getattr(plan_owner, species))
        if field.init
        for qualifier in _FIELD_QUALIFIERS[(species, field.name)]
    }


def _assert_field_disposition_universe(
    entries: set[tuple[str, str, str | None]],
) -> None:
    assert not (_FREE_FIELDS & _REJECTED_FIELDS)
    assert _FREE_FIELDS | _REJECTED_FIELDS == entries


def _carrier_qualifier(carrier: Any) -> str | None:
    name = type(carrier).__name__
    if name == "FinlandActualEnactedFixedDateInputCrosswalkRow":
        return carrier.owner_kind.name
    if name == "FinlandActualEnactedFixedDateClosureResidual":
        return "EXTRA_FACT" if carrier.reason_code is FinlandActualEnactedFixedDateClosureReason.EXTRA_FACT else "UNREADABLE_W2A_SLOT"
    return None


def _carrier_matches(carrier: object, qualifier: str | None) -> bool:
    return qualifier is None or _carrier_qualifier(carrier) == qualifier


def _constructor_values(carrier: Any) -> dict[str, object]:
    return {
        field.name: getattr(carrier, field.name)
        for field in dataclasses.fields(carrier)
        if field.init
    }


def _alternate_for_free_field(carrier: object, field_name: str, qualifier: str | None) -> object:
    value = getattr(carrier, field_name)
    name = type(carrier).__name__
    if name == "FinlandActualEnactedFixedDateWholeSectionWriteRegion":
        return LegalAddress(path=(("section", "999"),))
    if name == "FinlandActualEnactedFixedDateClosureObservation":
        return _ROOT_ZERO if value != _ROOT_ZERO else _ROOT_ONE
    if name == "IncludedFixedDateOccurrence":
        if field_name == "write_region":
            return plan_owner.FinlandActualEnactedFixedDateWholeSectionWriteRegion(
                address=LegalAddress(path=(("section", "999"),))
            )
        if field_name in {"affecting_work_id", "affected_work_id"}:
            return "alternate-work"
        if field_name == "source_member_order":
            return 99
        return _ROOT_ZERO if value != _ROOT_ZERO else _ROOT_ONE
    if name == "FinlandActualEnactedFixedDateOccurrenceRelation":
        observations = tuple(value)
        first = observations[0]
        changed = dataclasses.replace(
            first,
            evidence_commitment_root=_ROOT_ZERO
            if first.evidence_commitment_root != _ROOT_ZERO
            else _ROOT_ONE,
        )
        return (changed, *observations[1:])
    if name == "FinlandActualEnactedFixedDateInputCrosswalkRow":
        if field_name == "source_member_order":
            return 99
        return _ROOT_ZERO if value != _ROOT_ZERO else _ROOT_ONE
    if name == "FinlandActualEnactedFixedDateClosureResidual":
        return _ROOT_ZERO if value != _ROOT_ZERO else _ROOT_ONE
    if name == "FinlandActualEnactedFixedDateW2ABinding":
        return _ROOT_ZERO if value != _ROOT_ZERO else _ROOT_ONE
    if name == "FinlandActualEnactedFixedDateClosedInput":
        if field_name == "law_wide_effective_date":
            return "2026-01-27"
        if field_name == "residuals":
            residual = value[0]
            changed = dataclasses.replace(
                residual,
                witness_commitment_root=_ROOT_ZERO
                if residual.witness_commitment_root != _ROOT_ZERO
                else _ROOT_ONE,
            )
            return (changed, *value[1:])
        if field_name == "w2a_binding":
            return dataclasses.replace(
                value,
                checked_population_root=_ROOT_ZERO
                if value.checked_population_root != _ROOT_ZERO
                else _ROOT_ONE,
            )
        return _ROOT_ZERO if value != _ROOT_ZERO else _ROOT_ONE
    raise AssertionError((name, field_name, qualifier))


def _alternate_for_rejected_field(carrier: object, field_name: str, qualifier: str | None) -> object:
    value = getattr(carrier, field_name)
    name = type(carrier).__name__
    if name == "FinlandActualEnactedFixedDateW2ABinding":
        return value + 1
    if name == "FinlandActualEnactedFixedDateClosureObservation":
        reasons = tuple(FinlandActualEnactedFixedDateClosureReason)
        return next(item for item in reasons if item is not value)
    if name in {
        "IncludedFixedDateOccurrence",
        "ExcludedHistoryDomain",
        "ExcludedApplicability",
        "UnavailableFixedDateFact",
        "ContradictedFixedDateFact",
        "InvalidBoundaryInput",
    }:
        if field_name == "terminal":
            return value
        return _ROOT_ZERO if value != _ROOT_ZERO else _ROOT_ONE
    if name == "FinlandActualEnactedFixedDateOccurrenceRelation":
        return dataclasses.replace(value, occurrence_id=_ROOT_ZERO)
    if name == "FinlandActualEnactedFixedDateInputCrosswalkRow":
        if field_name == "owner_kind":
            return (
                FinlandPlanInputOwnerKind.POSITIVE_OCCURRENCE
                if value is FinlandPlanInputOwnerKind.UPSTREAM_RESIDUAL
                else FinlandPlanInputOwnerKind.UPSTREAM_RESIDUAL
            )
        if field_name == "source_member_order":
            return 99
        return _ROOT_ZERO if value != _ROOT_ZERO else _ROOT_ONE
    if name == "FinlandActualEnactedFixedDateClosureResidual":
        if field_name == "reason_code":
            return FinlandActualEnactedFixedDateClosureReason.SOURCE_AVAILABLE
        return _ROOT_ZERO if value != _ROOT_ZERO else _ROOT_ONE
    if name == "FinlandActualEnactedFixedDateClosedInput":
        if field_name in {"population_observations", "relations", "input_crosswalk"}:
            return value[:-1]
    raise AssertionError((name, field_name, qualifier))


def _replace_positive_order_pair(
    closed: FinlandActualEnactedFixedDateClosedInput,
    *,
    carrier: IncludedFixedDateOccurrence | FinlandActualEnactedFixedDateInputCrosswalkRow,
    source_member_order: int,
) -> FinlandActualEnactedFixedDateClosedInput:
    """Perturb the one owned positive order commitment in both carriers."""

    if type(carrier) is IncludedFixedDateOccurrence:
        identity = (carrier.occurrence_id, carrier.replace_action_root)
    elif type(carrier) is FinlandActualEnactedFixedDateInputCrosswalkRow:
        if (
            carrier.owner_kind is not FinlandPlanInputOwnerKind.POSITIVE_OCCURRENCE
            or carrier.owner_ref is None
        ):
            raise AssertionError("order owner must be a positive crosswalk row")
        identity = (carrier.input_ref, carrier.owner_ref)
    else:
        raise AssertionError("order owner must be an included terminal or positive row")
    changed_relations = tuple(
        dataclasses.replace(
            relation,
            terminal=dataclasses.replace(relation.terminal, source_member_order=source_member_order)
            if (
                type(relation.terminal) is IncludedFixedDateOccurrence
                and (relation.terminal.occurrence_id, relation.terminal.replace_action_root) == identity
            )
            else relation.terminal,
        )
        for relation in closed.relations
    )
    changed_crosswalk = tuple(
        dataclasses.replace(item, source_member_order=source_member_order)
        if (
            item.owner_kind is FinlandPlanInputOwnerKind.POSITIVE_OCCURRENCE
            and (item.input_ref, item.owner_ref) == identity
        )
        else item
        for item in closed.input_crosswalk
    )
    return dataclasses.replace(
        closed,
        relations=changed_relations,
        input_crosswalk=tuple(
            sorted(
                changed_crosswalk,
                key=FinlandActualEnactedFixedDateInputCrosswalkRow.sort_key,
            )
        ),
    )


def _representative_closed_carriers(
    primary_input: FinlandActualEnactedFixedDatePlanInput,
    mixed_input: FinlandActualEnactedFixedDatePlanInput,
) -> tuple[tuple[FinlandActualEnactedFixedDateClosedInput, Any], ...]:
    extra_fact = dataclasses.replace(
        primary_input.date_facts.facts[0],
        occurrence_id=_ROOT_TWO,
    )
    upstream_input = _plan_input(_checked(_synthetic_population(labels=("7", "8"), with_excess=True)))
    closed_inputs = (
        *_closed_primary_variants(primary_input),
        _close(mixed_input),
        _close(upstream_input),
        _close(
            dataclasses.replace(
                primary_input,
                date_facts=FinlandActualEnactedFixedDateFactPopulation.from_facts(
                    (*primary_input.date_facts.facts, extra_fact)
                ),
            )
        ),
    )
    return tuple(
        (closed, carrier)
        for closed in closed_inputs
        for carrier in _closed_carrier_values(closed)
    )


def test_closed_field_dispositions_are_constructor_total(
    primary_input: FinlandActualEnactedFixedDatePlanInput,
    mixed_positive_non_positive_input: FinlandActualEnactedFixedDatePlanInput,
) -> None:
    fields = {
        (species, field.name): field
        for species in _CLOSED_GRAMMAR
        for field in dataclasses.fields(getattr(plan_owner, species))
    }
    total = len(fields)
    init_total = sum(field.init for field in fields.values())
    derived_total = sum(not field.init for field in fields.values())
    assert (total, init_total, derived_total) == (53, 42, 11)
    primary_entries = _all_field_disposition_entries()
    _assert_field_disposition_universe(primary_entries)
    assert len(_FREE_FIELDS) == 21
    carriers = _representative_closed_carriers(primary_input, mixed_positive_non_positive_input)
    for species in _CLOSED_GRAMMAR:
        assert any(type(carrier).__name__ == species for _, carrier in carriers), species

    for closed, carrier in carriers:
        species = type(carrier).__name__
        for field in dataclasses.fields(carrier):
            if field.init:
                continue
            with pytest.raises(TypeError):
                type(carrier)(**_constructor_values(carrier), **{field.name: getattr(carrier, field.name)})

        for field in dataclasses.fields(carrier):
            if not field.init:
                continue
            for qualifier in _FIELD_QUALIFIERS[(species, field.name)]:
                disposition = (
                    "FREE"
                    if (species, field.name, qualifier) in _FREE_FIELDS
                    else "REJECTED"
                )
                if not _carrier_matches(carrier, qualifier):
                    continue
                if disposition == "FREE":
                    if species == "FinlandActualEnactedFixedDateClosedInput" and field.name == "residuals" and not carrier.residuals:
                        continue
                    replacement = _alternate_for_free_field(carrier, field.name, qualifier)
                    try:
                        if (
                            species == "IncludedFixedDateOccurrence"
                            and field.name == "source_member_order"
                        ):
                            assert type(replacement) is int
                            perturbed = _replace_positive_order_pair(
                                closed,
                                carrier=carrier,
                                source_member_order=replacement,
                            )
                        elif (
                            species == "FinlandActualEnactedFixedDateInputCrosswalkRow"
                            and field.name == "source_member_order"
                            and qualifier == "POSITIVE_OCCURRENCE"
                        ):
                            assert type(replacement) is int
                            perturbed = _replace_positive_order_pair(
                                closed,
                                carrier=carrier,
                                source_member_order=replacement,
                            )
                        else:
                            perturbed = _replace_closed_carrier_field(
                                closed,
                                carrier,
                                field.name,
                                replacement,
                            )
                    except Exception as error:
                        pytest.fail(f"free field {species}.{field.name}[{qualifier}] failed during construction: {error}")
                    try:
                        result = produce_finland_actual_enacted_fixed_date_plan(perturbed)
                    except Exception as error:
                        pytest.fail(f"free field {species}.{field.name}[{qualifier}] failed: {error}")
                    baseline = produce_finland_actual_enacted_fixed_date_plan(closed)
                    assert type(result) is type(baseline), (species, field.name, qualifier)
                    assert perturbed.closed_input_root != closed.closed_input_root
                    assert _result_account_root(result) != _result_account_root(baseline)
                    break
                if field.name == "relations" and not carrier.relations:
                    continue
                replacement = _alternate_for_rejected_field(carrier, field.name, qualifier)
                try:
                    _replace_closed_carrier_field(closed, carrier, field.name, replacement)
                except (FinlandActualEnactedFixedDatePlanInvariantError, plan_owner.FinlandActualEnactedFixedDateWriteRegionError):
                    pass
                else:
                    pytest.fail(f"rejected field {species}.{field.name}[{qualifier}] was accepted")
                break


def test_field_disposition_union_rejects_an_unclassified_primary_field() -> None:
    entries = _all_field_disposition_entries()
    synthetic = entries | {("SyntheticClosedCarrier", "new_primary", None)}
    with pytest.raises(AssertionError):
        _assert_field_disposition_universe(synthetic)


def test_primary_closed_input_rejects_or_admits_every_ruled_field_pair(
    primary_input: FinlandActualEnactedFixedDatePlanInput,
) -> None:
    """Exercise the finite cross-field rules without repairing extra fields."""

    closed = _close(primary_input)
    assert len(closed.relations) == 2
    population_propositions = tuple(
        sorted(plan_owner._POPULATION_PROPOSITIONS, key=lambda item: item.value)
    )
    relation_propositions = tuple(
        sorted(
            plan_owner._APPLICABLE_PROPOSITIONS_BY_TERMINAL[IncludedFixedDateOccurrence],
            key=lambda item: item.value,
        )
    )
    all_propositions = (*population_propositions, *relation_propositions)
    assert len(population_propositions) == 4
    assert len(relation_propositions) == 9

    reason_rules = {
        FinlandActualEnactedFixedDateClosureProposition.W2A_CHECKED_BINDING: _ClosedPairReasonRule(
            alternate_reason=FinlandActualEnactedFixedDateClosureReason.STALE_W2A_BINDING,
            terminal_category="invalid",
            admitted=False,
        ),
        FinlandActualEnactedFixedDateClosureProposition.SELECTED_PLAN_PROFILE: _ClosedPairReasonRule(
            alternate_reason=FinlandActualEnactedFixedDateClosureReason.PLAN_PROFILE_EXCLUDED,
            terminal_category="history_excluded",
            admitted=False,
        ),
        FinlandActualEnactedFixedDateClosureProposition.SELECTED_POLICY: _ClosedPairReasonRule(
            alternate_reason=FinlandActualEnactedFixedDateClosureReason.POLICY_EXCLUDED,
            terminal_category="applicability_excluded",
            admitted=False,
        ),
        FinlandActualEnactedFixedDateClosureProposition.CLAIMED_FACT_POPULATION_ROOT: _ClosedPairReasonRule(
            alternate_reason=FinlandActualEnactedFixedDateClosureReason.STALE_FACT_POPULATION_ROOT,
            terminal_category="invalid",
            admitted=False,
        ),
        FinlandActualEnactedFixedDateClosureProposition.SOURCE_AVAILABILITY: _ClosedPairReasonRule(
            alternate_reason=FinlandActualEnactedFixedDateClosureReason.SOURCE_PROJECTION_ABSENT,
            terminal_category="unavailable",
            admitted=False,
        ),
        FinlandActualEnactedFixedDateClosureProposition.SOURCE_DOMAIN_ADMISSION: _ClosedPairReasonRule(
            alternate_reason=FinlandActualEnactedFixedDateClosureReason.SOURCE_DOMAIN_EXCLUDED,
            terminal_category="history_excluded",
            admitted=True,
        ),
        FinlandActualEnactedFixedDateClosureProposition.OCCURRENCE_PROFILE_ADMISSION: _ClosedPairReasonRule(
            alternate_reason=FinlandActualEnactedFixedDateClosureReason.OCCURRENCE_PROFILE_EXCLUDED,
            terminal_category="history_excluded",
            admitted=True,
        ),
        FinlandActualEnactedFixedDateClosureProposition.QUALIFICATION_DISPOSITION: _ClosedPairReasonRule(
            alternate_reason=FinlandActualEnactedFixedDateClosureReason.TEMPORAL_FAMILY_EXCLUDED,
            terminal_category="history_excluded",
            admitted=False,
        ),
        FinlandActualEnactedFixedDateClosureProposition.FIXED_AUTHORITY_COHERENCE: _ClosedPairReasonRule(
            alternate_reason=FinlandActualEnactedFixedDateClosureReason.FIXED_AUTHORITY_ABSENT,
            terminal_category="unavailable",
            admitted=False,
        ),
        FinlandActualEnactedFixedDateClosureProposition.SUBJECT_AGREEMENT: _ClosedPairReasonRule(
            alternate_reason=FinlandActualEnactedFixedDateClosureReason.SOURCE_SUBJECT_DISAGREEMENT,
            terminal_category="contradicted",
            admitted=True,
        ),
        FinlandActualEnactedFixedDateClosureProposition.SOURCE_USE_ROOT_AGREEMENT: _ClosedPairReasonRule(
            alternate_reason=FinlandActualEnactedFixedDateClosureReason.SOURCE_EVIDENCE_DISAGREEMENT,
            terminal_category="invalid",
            admitted=True,
        ),
        FinlandActualEnactedFixedDateClosureProposition.LAW_WIDE_DATE_AGREEMENT: _ClosedPairReasonRule(
            alternate_reason=FinlandActualEnactedFixedDateClosureReason.LAW_WIDE_FIXED_DATE_DISAGREEMENT,
            terminal_category="contradicted",
            admitted=True,
        ),
        FinlandActualEnactedFixedDateClosureProposition.FACT_MULTIPLICITY_JOIN: _ClosedPairReasonRule(
            alternate_reason=FinlandActualEnactedFixedDateClosureReason.DUPLICATE_FACT,
            terminal_category="invalid",
            admitted=False,
        ),
    }
    assert set(reason_rules) == set(all_propositions)
    for proposition, rule in reason_rules.items():
        assert rule.alternate_reason in plan_owner._REASONS_BY_PROPOSITION[proposition]
        assert plan_owner._TERMINAL_CATEGORY_BY_REASON[rule.alternate_reason] == rule.terminal_category

    terminal_type_by_category = {
        "invalid": InvalidBoundaryInput,
        "unavailable": UnavailableFixedDateFact,
        "contradicted": ContradictedFixedDateFact,
        "history_excluded": ExcludedHistoryDomain,
        "applicability_excluded": ExcludedApplicability,
    }
    result_type_by_category = {
        "invalid": PlanUnavailable,
        "unavailable": PlanUnavailable,
        "contradicted": PlanContradicted,
        "history_excluded": Produced,
        "applicability_excluded": Produced,
    }
    date_proposition = FinlandActualEnactedFixedDateClosureProposition.LAW_WIDE_DATE_AGREEMENT
    date_cells = {
        (
            False,
            FinlandActualEnactedFixedDateClosureReason.LAW_WIDE_FIXED_DATE_AGREES,
        ): (IncludedFixedDateOccurrence, False),
        (
            False,
            FinlandActualEnactedFixedDateClosureReason.LAW_WIDE_FIXED_DATE_UNAVAILABLE,
        ): (UnavailableFixedDateFact, True),
        (
            False,
            FinlandActualEnactedFixedDateClosureReason.LAW_WIDE_FIXED_DATE_DISAGREEMENT,
        ): (ContradictedFixedDateFact, False),
        (
            True,
            FinlandActualEnactedFixedDateClosureReason.LAW_WIDE_FIXED_DATE_AGREES,
        ): (IncludedFixedDateOccurrence, True),
        (
            True,
            FinlandActualEnactedFixedDateClosureReason.LAW_WIDE_FIXED_DATE_UNAVAILABLE,
        ): (UnavailableFixedDateFact, False),
        (
            True,
            FinlandActualEnactedFixedDateClosureReason.LAW_WIDE_FIXED_DATE_DISAGREEMENT,
        ): (ContradictedFixedDateFact, True),
    }
    assert {
        cell: admitted for cell, (_, admitted) in date_cells.items()
    } == plan_owner._LAW_WIDE_DATE_PRESENCE_REASON_ALLOWED
    date_reason_field = f"relation_reason:{date_proposition.value}"
    pair_groups = (
        (
            "date",
            ("law_wide_effective_date", date_reason_field, "relation_terminal"),
        ),
        ("order", ("terminal_order", "crosswalk_order")),
        (
            "occurrence_identity",
            ("terminal_occurrence_id", "crosswalk_input_ref"),
        ),
        (
            "action_identity",
            ("terminal_replace_action_root", "crosswalk_owner_ref"),
        ),
    )
    reason_groups = tuple(
        (
            f"population_reason:{proposition.value}",
            (f"population_reason:{proposition.value}", "relation_terminal"),
        )
        for proposition in population_propositions
    ) + tuple(
        (
            f"relation_reason:{proposition.value}",
            (f"relation_reason:{proposition.value}", "relation_terminal"),
        )
        for proposition in relation_propositions
    )
    pair_specs: list[_ClosedPairSpec] = []
    seen_pairs: set[tuple[str, str]] = set()
    for group_name, fields in (*pair_groups, *reason_groups):
        for left, right in permutations(fields, 2):
            if (left, right) in seen_pairs:
                continue
            seen_pairs.add((left, right))
            pair_specs.append(
                _ClosedPairSpec(group_name=group_name, left=left, right=right)
            )
    assert len(pair_specs) == 36

    def terminal_for_category(
        relation: FinlandActualEnactedFixedDateOccurrenceRelation,
        category: str,
    ) -> (
        ExcludedHistoryDomain
        | ExcludedApplicability
        | UnavailableFixedDateFact
        | ContradictedFixedDateFact
        | InvalidBoundaryInput
    ):
        occurrence_id = relation.terminal.occurrence_id
        replace_action_root = relation.terminal.replace_action_root
        terminal_type = terminal_type_by_category[category]
        if terminal_type is InvalidBoundaryInput:
            return InvalidBoundaryInput(
                occurrence_id=occurrence_id,
                replace_action_root=replace_action_root,
            )
        if terminal_type is UnavailableFixedDateFact:
            return UnavailableFixedDateFact(
                occurrence_id=occurrence_id,
                replace_action_root=replace_action_root,
            )
        if terminal_type is ContradictedFixedDateFact:
            return ContradictedFixedDateFact(
                occurrence_id=occurrence_id,
                replace_action_root=replace_action_root,
            )
        if terminal_type is ExcludedHistoryDomain:
            return ExcludedHistoryDomain(
                occurrence_id=occurrence_id,
                replace_action_root=replace_action_root,
            )
        if terminal_type is ExcludedApplicability:
            return ExcludedApplicability(
                occurrence_id=occurrence_id,
                replace_action_root=replace_action_root,
            )
        raise AssertionError(f"unexpected finite terminal category: {category}")

    value_cases = 0
    for relation_index in range(len(closed.relations)):
        relation = closed.relations[relation_index]
        assert type(relation.terminal) is IncludedFixedDateOccurrence
        terminal = relation.terminal
        identity = (terminal.occurrence_id, terminal.replace_action_root)
        positive_row = next(
            row
            for row in closed.input_crosswalk
            if row.owner_kind is FinlandPlanInputOwnerKind.POSITIVE_OCCURRENCE
            and (row.input_ref, row.owner_ref) == identity
        )

        for spec in pair_specs:
            coordinates = {spec.left, spec.right}
            if spec.group_name == "date":
                value_cases += 1
                if coordinates == {"law_wide_effective_date", date_reason_field}:
                    cell_terminal_type, cell_admitted = date_cells[
                        (
                            True,
                            reason_rules[date_proposition].alternate_reason,
                        )
                    ]
                    changed_relation = _relation_with_date_cell(
                        relation,
                        reason_code=reason_rules[date_proposition].alternate_reason,
                        terminal_type=IncludedFixedDateOccurrence,
                    )
                    expected_admitted = (
                        cell_admitted and cell_terminal_type is IncludedFixedDateOccurrence
                    )
                    expected_result_type = (
                        result_type_by_category[reason_rules[date_proposition].terminal_category]
                        if expected_admitted
                        else None
                    )
                    candidate_date = "2026-01-27"
                elif coordinates == {"law_wide_effective_date", "relation_terminal"}:
                    cell_terminal_type, cell_admitted = date_cells[
                        (
                            False,
                            FinlandActualEnactedFixedDateClosureReason.LAW_WIDE_FIXED_DATE_AGREES,
                        )
                    ]
                    changed_relation = _relation_with_date_cell(
                        relation,
                        reason_code=FinlandActualEnactedFixedDateClosureReason.LAW_WIDE_FIXED_DATE_AGREES,
                        terminal_type=UnavailableFixedDateFact,
                    )
                    expected_admitted = (
                        cell_admitted and cell_terminal_type is UnavailableFixedDateFact
                    )
                    expected_result_type = (
                        result_type_by_category["unavailable"]
                        if expected_admitted
                        else None
                    )
                    candidate_date = None
                elif coordinates == {date_reason_field, "relation_terminal"}:
                    cell_terminal_type, cell_admitted = date_cells[
                        (
                            True,
                            reason_rules[date_proposition].alternate_reason,
                        )
                    ]
                    changed_relation = _relation_with_date_cell(
                        relation,
                        reason_code=reason_rules[date_proposition].alternate_reason,
                        terminal_type=ContradictedFixedDateFact,
                    )
                    expected_admitted = (
                        cell_admitted and cell_terminal_type is ContradictedFixedDateFact
                    )
                    expected_result_type = (
                        result_type_by_category[reason_rules[date_proposition].terminal_category]
                        if expected_admitted
                        else None
                    )
                    candidate_date = closed.law_wide_effective_date
                else:
                    raise AssertionError((spec.left, spec.right))
                try:
                    candidate = dataclasses.replace(
                        closed,
                        law_wide_effective_date=candidate_date,
                        relations=(
                            *closed.relations[:relation_index],
                            changed_relation,
                            *closed.relations[relation_index + 1 :],
                        ),
                    )
                except FinlandActualEnactedFixedDatePlanInvariantError:
                    assert not expected_admitted, (spec, relation_index)
                    continue
                assert expected_admitted, (spec, relation_index)
                assert type(produce_finland_actual_enacted_fixed_date_plan(candidate)) is expected_result_type
                continue

            if spec.group_name == "order":
                for values in (
                    _ClosedOrderPairValues(
                        terminal_order=99,
                        crosswalk_order=99,
                        admitted=True,
                    ),
                    _ClosedOrderPairValues(
                        terminal_order=99,
                        crosswalk_order=98,
                        admitted=False,
                    ),
                ):
                    value_cases += 1
                    if values.admitted:
                        try:
                            candidate = _replace_positive_order_pair(
                                closed,
                                carrier=terminal,
                                source_member_order=values.terminal_order,
                            )
                        except FinlandActualEnactedFixedDatePlanInvariantError:
                            pytest.fail(f"matching order pair rejected for relation {relation_index}")
                    else:
                        changed_relation = dataclasses.replace(
                            relation,
                            terminal=dataclasses.replace(
                                terminal,
                                source_member_order=values.terminal_order,
                            ),
                        )
                        changed_rows = tuple(
                            dataclasses.replace(
                                row,
                                source_member_order=values.crosswalk_order,
                            )
                            if row is positive_row
                            else row
                            for row in closed.input_crosswalk
                        )
                        try:
                            candidate = dataclasses.replace(
                                closed,
                                relations=(
                                    *closed.relations[:relation_index],
                                    changed_relation,
                                    *closed.relations[relation_index + 1 :],
                                ),
                                input_crosswalk=tuple(
                                    sorted(
                                        changed_rows,
                                        key=FinlandActualEnactedFixedDateInputCrosswalkRow.sort_key,
                                    )
                                ),
                            )
                        except FinlandActualEnactedFixedDatePlanInvariantError:
                            continue
                        pytest.fail(f"mismatching order pair was accepted for relation {relation_index}")
                    changed_row = next(
                        row
                        for row in candidate.input_crosswalk
                        if row.owner_kind is FinlandPlanInputOwnerKind.POSITIVE_OCCURRENCE
                        and (row.input_ref, row.owner_ref)
                        == (terminal.occurrence_id, terminal.replace_action_root)
                    )
                    changed_terminal = candidate.relations[relation_index].terminal
                    assert type(changed_terminal) is IncludedFixedDateOccurrence
                    assert changed_terminal.source_member_order == values.terminal_order
                    assert changed_row.source_member_order == values.terminal_order
                    assert type(produce_finland_actual_enacted_fixed_date_plan(candidate)) is Produced
                continue

            if spec.group_name in {"occurrence_identity", "action_identity"}:
                for values in (
                    _ClosedIdentityPairValues(
                        terminal_value=_ROOT_ONE,
                        row_value=_ROOT_ONE,
                        admitted=True,
                    ),
                    _ClosedIdentityPairValues(
                        terminal_value=_ROOT_ONE,
                        row_value=_ROOT_TWO,
                        admitted=False,
                    ),
                ):
                    value_cases += 1
                    if spec.group_name == "occurrence_identity":
                        changed_terminal = dataclasses.replace(
                            terminal,
                            occurrence_id=values.terminal_value,
                        )
                        changed_rows = tuple(
                            dataclasses.replace(row, input_ref=values.row_value)
                            if row is positive_row
                            else row
                            for row in closed.input_crosswalk
                        )
                    else:
                        changed_terminal = dataclasses.replace(
                            terminal,
                            replace_action_root=values.terminal_value,
                        )
                        changed_rows = tuple(
                            dataclasses.replace(row, owner_ref=values.row_value)
                            if row is positive_row
                            else row
                            for row in closed.input_crosswalk
                        )
                    changed_relation = dataclasses.replace(
                        relation,
                        terminal=changed_terminal,
                    )
                    try:
                        candidate = dataclasses.replace(
                            closed,
                            relations=(
                                *closed.relations[:relation_index],
                                changed_relation,
                                *closed.relations[relation_index + 1 :],
                            ),
                            input_crosswalk=tuple(
                                sorted(
                                    changed_rows,
                                    key=FinlandActualEnactedFixedDateInputCrosswalkRow.sort_key,
                                )
                            ),
                        )
                    except FinlandActualEnactedFixedDatePlanInvariantError:
                        assert not values.admitted, (spec, relation_index)
                        continue
                    assert values.admitted, (spec, relation_index)
                    changed_positive_row = next(
                        row
                        for row in candidate.input_crosswalk
                        if row.owner_kind is FinlandPlanInputOwnerKind.POSITIVE_OCCURRENCE
                        and (row.input_ref, row.owner_ref)
                        == (
                            values.terminal_value
                            if spec.group_name == "occurrence_identity"
                            else terminal.occurrence_id,
                            values.terminal_value
                            if spec.group_name == "action_identity"
                            else terminal.replace_action_root,
                        )
                    )
                    changed_candidate_terminal = candidate.relations[relation_index].terminal
                    assert type(changed_candidate_terminal) is IncludedFixedDateOccurrence
                    if spec.group_name == "occurrence_identity":
                        assert changed_candidate_terminal.occurrence_id == values.terminal_value
                        assert changed_positive_row.input_ref == values.row_value
                    else:
                        assert changed_candidate_terminal.replace_action_root == values.terminal_value
                        assert changed_positive_row.owner_ref == values.row_value
                    assert type(produce_finland_actual_enacted_fixed_date_plan(candidate)) is Produced
                continue

            if spec.group_name.startswith(("population_reason:", "relation_reason:")):
                value_cases += 1
                proposition = next(
                    item
                    for item in all_propositions
                    if (
                        spec.group_name
                        == f"population_reason:{item.value}"
                        or spec.group_name == f"relation_reason:{item.value}"
                    )
                )
                rule = reason_rules[proposition]
                changed_terminal = terminal_for_category(relation, rule.terminal_category)
                if spec.group_name.startswith("population_reason:"):
                    changed_population = tuple(
                        dataclasses.replace(item, reason_code=rule.alternate_reason)
                        if item.proposition is proposition
                        else item
                        for item in closed.population_observations
                    )
                    changed_relation = dataclasses.replace(
                        relation,
                        terminal=changed_terminal,
                    )
                    try:
                        candidate = dataclasses.replace(
                            closed,
                            population_observations=changed_population,
                            relations=(
                                *closed.relations[:relation_index],
                                changed_relation,
                                *closed.relations[relation_index + 1 :],
                            ),
                        )
                    except FinlandActualEnactedFixedDatePlanInvariantError:
                        assert not rule.admitted, (spec, relation_index)
                        continue
                else:
                    changed_observations = tuple(
                        dataclasses.replace(item, reason_code=rule.alternate_reason)
                        if item.proposition is proposition
                        else item
                        for item in relation.observations
                    )
                    changed_relation = FinlandActualEnactedFixedDateOccurrenceRelation.from_phase_a(
                        terminal=changed_terminal,
                        observations=changed_observations,
                    )
                    try:
                        candidate = dataclasses.replace(
                            closed,
                            relations=(
                                *closed.relations[:relation_index],
                                changed_relation,
                                *closed.relations[relation_index + 1 :],
                            ),
                        )
                    except FinlandActualEnactedFixedDatePlanInvariantError:
                        assert not rule.admitted, (spec, relation_index)
                        continue
                assert rule.admitted, (spec, relation_index)
                expected_result_type = result_type_by_category[rule.terminal_category]
                assert type(produce_finland_actual_enacted_fixed_date_plan(candidate)) is expected_result_type
                continue

            raise AssertionError((spec.group_name, spec.left, spec.right))

    assert value_cases == 84
