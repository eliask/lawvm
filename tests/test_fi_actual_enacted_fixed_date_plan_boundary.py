"""Adversarial tests for the fixed-date phase-A boundary.

The matrix is generated from the production phase-A exact guards.  It has no
hand-maintained field inventory or expected path-count ratchet.
"""

import ast
import copy
import dataclasses
import datetime as dt
from enum import Enum
from pathlib import Path

import pytest

import lawvm.finland.actual_enacted_fixed_date_plan as plan_owner
from lawvm.core.branch_authority import BranchContext
from lawvm.core.promotion_chain_carriers.types import PromotionResidual
from lawvm.finland.amendment_member_effect import (
    FinlandMemberPayloadLookupFailure,
    FinlandMemberPayloadLookupPhase,
    FinlandMemberPayloadLookupTerminal,
    FinlandAmendmentMemberDisposition,
)
from lawvm.finland.actual_enacted_fixed_date_plan import (
    ContradictedFixedDateFact,
    ExcludedApplicability,
    ExcludedHistoryDomain,
    FinlandActualEnactedFixedDateClosureReason,
    FinlandActualEnactedFixedDateFactPopulation,
    FinlandActualEnactedFixedDateOccurrenceRelation,
    FinlandActualEnactedFixedDatePlanInput,
    IncludedFixedDateOccurrence,
    InvalidBoundaryInput,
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
from tests.test_fi_actual_enacted_fixed_date_plan import (
    _checked,
    _close,
    _cross_act_plan_input,
    _cross_source_qualification,
    _input_with_exclusion_value,
    _plan_input,
    _produce,
    _real_input,
    _replace_first_fact,
)
from tests.test_fi_compiled_exact_section_replace import _request, _run_process_route
from tests.test_fi_compiled_exact_section_replace_determinism import _synthetic_population


_ROOT_ZERO = "sha256:" + "0" * 64
_ROOT_ONE = "sha256:" + "1" * 64
_ROOT_TWO = "sha256:" + "2" * 64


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


def _terminal_reason(terminal: object) -> FinlandActualEnactedFixedDateClosureReason | None:
    if type(terminal) is IncludedFixedDateOccurrence:
        return None
    if type(terminal) is ExcludedHistoryDomain:
        return terminal.reason_code
    if type(terminal) is ExcludedApplicability:
        return terminal.reason_code
    if type(terminal) is UnavailableFixedDateFact:
        return terminal.reason_code
    if type(terminal) is ContradictedFixedDateFact:
        return terminal.reason_code
    if type(terminal) is InvalidBoundaryInput:
        return terminal.reason_code
    raise AssertionError(f"unexpected terminal type: {type(terminal).__name__}")


def _assert_relation(
    relation: FinlandActualEnactedFixedDateOccurrenceRelation,
    *,
    terminal_type: type,
    reason: FinlandActualEnactedFixedDateClosureReason | None = None,
) -> None:
    assert type(relation) is FinlandActualEnactedFixedDateOccurrenceRelation
    assert type(relation.terminal) is terminal_type
    assert _terminal_reason(relation.terminal) is reason
    assert relation.observations
    assert all(
        type(observation) is plan_owner.FinlandActualEnactedFixedDateClosureObservation
        for observation in relation.observations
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


def _phase_a_definitions(tree: ast.Module) -> dict[str, ast.FunctionDef | ast.AsyncFunctionDef]:
    return {
        node.name: node
        for node in ast.walk(tree)
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef))
    }


def _reachable_phase_a_guard_calls(source: str) -> tuple[tuple[str, str], ...]:
    tree = ast.parse(source)
    definitions = _phase_a_definitions(tree)
    pending = ["close_finland_actual_enacted_fixed_date_plan_input"]
    visited: set[str] = set()
    calls: list[tuple[str, str]] = []
    while pending:
        name = pending.pop()
        if name in visited or name not in definitions:
            continue
        visited.add(name)
        for node in ast.walk(definitions[name]):
            if not isinstance(node, ast.Call):
                continue
            if isinstance(node.func, ast.Name) and node.func.id == "_phase_a_exact":
                if len(node.args) < 3:
                    raise AssertionError("phase-A guard has no field-path argument")
                path = (
                    str(node.args[2].value)
                    if isinstance(node.args[2], ast.Constant)
                    else "<dynamic>"
                )
                expected = (
                    ast.unparse(node.args[1])
                    if isinstance(node.args[1], (ast.Name, ast.Attribute))
                    else "<dynamic>"
                )
                if expected in {"dt.date", "datetime.date"}:
                    expected = "date"
                calls.append((path, expected))
            elif isinstance(node.func, ast.Name) and node.func.id in definitions:
                pending.append(node.func.id)
    return tuple(dict.fromkeys(calls))


def test_total_phase_a_species_matrix_is_generated_from_actual_guard_calls(
    primary_input: FinlandActualEnactedFixedDatePlanInput,
    replication_input: FinlandActualEnactedFixedDatePlanInput,
    mixed_positive_non_positive_input: FinlandActualEnactedFixedDatePlanInput,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    source = Path(plan_owner.__file__).read_text()
    guard_calls = _reachable_phase_a_guard_calls(source)
    assert guard_calls

    observed: list[tuple[str, type]] = []
    original = plan_owner._phase_a_exact

    def recording_guard(value: object, exact_type: type, field_path: str, failures: list[str]) -> object:
        observed.append((field_path, exact_type))
        return original(value, exact_type, field_path, failures)

    monkeypatch.setattr(plan_owner, "_phase_a_exact", recording_guard)
    first = primary_input.date_facts.facts[0]
    blocking_projection = copy.deepcopy(first.source_witness)
    assert blocking_projection is not None and blocking_projection.record is not None
    blocking_residual = PromotionResidual(code="phase-a-matrix", blocking=True)
    object.__setattr__(blocking_projection, "residuals", (blocking_residual,))
    object.__setattr__(blocking_projection.record, "residuals", (blocking_residual,))
    residual_input = _replace_first_fact(
        primary_input,
        dataclasses.replace(first, source_witness=blocking_projection),
    )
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
    residual_qualification_input = _replace_first_fact(
        primary_input,
        dataclasses.replace(first, qualification=residual_qualification),
    )
    coverage_inputs = (
        mixed_positive_non_positive_input,
        primary_input,
        _input_with_exclusion_value(primary_input, "phase-a-matrix"),
        _cross_act_plan_input(replication_input),
        residual_qualification_input,
        _replace_first_fact(
            primary_input,
            dataclasses.replace(first, qualification=_cross_source_qualification(first)),
        ),
        residual_input,
        _plan_input(_checked(_synthetic_population(labels=("7", "8"), with_excess=True))),
    )
    observed_by_scenario: list[
        tuple[FinlandActualEnactedFixedDatePlanInput, tuple[tuple[str, type], ...]]
    ] = []
    for scenario in coverage_inputs:
        start = len(observed)
        _close(scenario)
        observed_by_scenario.append((scenario, tuple(observed[start:])))
    assert observed
    literal_guard_calls = {
        item for item in guard_calls if item[0] != "<dynamic>" and item[1] != "<dynamic>"
    }
    assert literal_guard_calls <= {
        (path, expected.__name__) for path, expected in observed
    }

    # Every production guard call gets one generated wrong-species execution.
    # The path list comes from the AST and has no expected-count target.
    unique_calls = tuple(dict.fromkeys(observed))
    for field_path, exact_type in unique_calls:
        source_scenario: FinlandActualEnactedFixedDatePlanInput | None = None
        original_value: object | None = None
        for candidate, candidate_calls in observed_by_scenario:
            if (field_path, exact_type) not in candidate_calls:
                continue
            try:
                owner, field_name, indexes = _locate_field(candidate, field_path)
                field_value = owner.__getattribute__(field_name)
                candidate_value = _indexed_value(field_value, indexes)
            except (AssertionError, AttributeError, IndexError):
                continue
            if type(candidate_value) is not exact_type:
                continue
            source_scenario = candidate
            original_value = candidate_value
            break
        assert source_scenario is not None, field_path
        scenario = _replace_guard_target(
            source_scenario,
            field_path,
            exact_type,
            original_value,
        )
        if field_path == "checked_handoff":
            with pytest.raises(TypeError, match="wrong-species W2A wrapper"):
                _close(scenario)
            continue
        closed = _close(scenario)
        assert type(produce_finland_actual_enacted_fixed_date_plan(closed)) is PlanUnavailable, (
            field_path,
            tuple(item.reason_code for item in closed.population_observations),
            tuple(type(item.terminal).__name__ for item in closed.relations),
        )
        assert all(
            type(relation.terminal) is InvalidBoundaryInput for relation in closed.relations
        ), field_path
        observations = (
            *closed.population_observations,
            *(observation for relation in closed.relations for observation in relation.observations),
        )
        assert any(
            observation.reason_code is FinlandActualEnactedFixedDateClosureReason.WRONG_BOUNDARY_SPECIES
            for observation in observations
        ) or any(
            residual.reason_code
            is FinlandActualEnactedFixedDateClosureReason.WRONG_BOUNDARY_SPECIES
            for residual in closed.residuals
        )


def test_phase_a_species_matrix_includes_wire_and_container_cases(
    primary_input: FinlandActualEnactedFixedDatePlanInput,
) -> None:
    source = Path(plan_owner.__file__).read_text()
    guard_calls = _reachable_phase_a_guard_calls(source)
    names = " ".join(path for path, _ in guard_calls)
    assert any("facts" in path for path, _ in guard_calls)
    assert any("policy" in path or "profile" in path for path, _ in guard_calls)
    assert names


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


@pytest.mark.parametrize("perturbation", ("source", "anchor"))
def test_source_and_authority_subject_disagreement_is_contradicted(
    primary_input: FinlandActualEnactedFixedDatePlanInput,
    perturbation: str,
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
    assert type(_close(candidate).relations[0].terminal) is ContradictedFixedDateFact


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
        "fixed_date_relation_root",
    }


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
