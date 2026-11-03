"""Behavioral and structural tests for the internal fixed-date planner.

The closure is deliberately tested at its public seam.  The source/date
owners are rich inputs to phase A; only the closed thirteen-dataclass grammar
is allowed to reach phase B.
"""

import ast
import copy
import dataclasses
import datetime as dt
import hashlib
import inspect
import os
import subprocess
import sys
import typing
from enum import Enum
from pathlib import Path

import lxml.etree as etree
import pytest

import lawvm.finland.actual_enacted_fixed_date_plan as plan_owner
import lawvm.finland.process_pipeline as process_pipeline
from lawvm.core.branch_authority import BranchContext, DEFAULT_ENACTED_CONTEXT
from lawvm.core.ir import LegalAddress
from lawvm.core.provenance import SourceAnchor
from lawvm.core.promotion_chain_carriers.types import PromotionResidual
from lawvm.core.temporal import ActivationRule
from lawvm.finland.actual_enacted_fixed_date_plan import (
    FINLAND_ACTUAL_ENACTED_FIXED_DATE_PLAN_PROFILE,
    ContradictedFixedDateFact,
    ExcludedApplicability,
    ExcludedHistoryDomain,
    FinlandActualEnactedFixedDateClosedInput,
    FinlandActualEnactedFixedDateClosureObservation,
    FinlandActualEnactedFixedDateClosureProposition,
    FinlandActualEnactedFixedDateClosureReason,
    FinlandActualEnactedFixedDateClosureResidual,
    FinlandActualEnactedFixedDateFactInput,
    FinlandActualEnactedFixedDateFactPopulation,
    FinlandActualEnactedFixedDateOccurrenceRelation,
    FinlandActualEnactedFixedDatePlanInput,
    FinlandActualEnactedFixedDatePlanInvariantError,
    FinlandActualEnactedFixedDateProgrammeReceipt,
    FinlandActualEnactedFixedDatePlanProfile,
    FinlandActualEnactedFixedDateWholeSectionWriteRegion,
    FinlandActualEnactedFixedDateWriteRegionError,
    FinlandPlanComputationStatus,
    FinlandPlanInputOwnerKind,
    IncludedFixedDateOccurrence,
    InvalidBoundaryInput,
    PlanContradicted,
    PlanUnavailable,
    Produced,
    UnavailableFixedDateFact,
    close_finland_actual_enacted_fixed_date_plan_input,
    produce_finland_actual_enacted_fixed_date_plan,
)
from lawvm.finland.compiled_exact_section_replace import (
    CompiledExactSectionReplace,
    adapt_finland_amendment_member_effect_population,
)
from lawvm.finland.compiled_exact_section_replace_verification import (
    FinlandCompiledExactSectionReplaceVerificationAgreement,
    verify_finland_compiled_exact_section_replace,
)
from lawvm.finland.corpus import get_corpus
from lawvm.finland.effective_date_authority import (
    FI_CROSS_SOURCE_COMMENCEMENT_TRIGGER_RULE_ID,
    CrossSourceCommencementTrigger,
    ExcludedTargetStateCommencement,
    FixedEntryIntoForceQualification,
    FixedEntryIntoForceQualificationStatus,
    qualify_fixed_entry_into_force_authority,
)
from lawvm.finland.johtolause.surface_model import MetaClauseScope
from lawvm.finland.process_acquisition import (
    FiSourceWitnessProjection,
    project_fi_source_witness,
)
from lawvm.finland.process_result_builder import (
    FinlandCheckedCompiledExactSectionReplace,
    FinlandFixedDatePlanRouteAdmissionError,
    FinlandFixedDatePlanRouteBlockReason,
    FinlandFixedDatePlanRouteBlocked,
)
from lawvm.finland.actual_enacted_fixed_date_plan_verification import (
    FinlandActualEnactedFixedDatePlanVerificationAgreement,
    FinlandCheckedActualEnactedFixedDatePlan,
    verify_finland_actual_enacted_fixed_date_plan,
)
from lawvm.finland.source_formula_carriage import FinlandSourceFormulaOccurrenceRequest
from lawvm.finland.source_model import AmendmentSourceModel
from tests.test_fi_compiled_exact_section_replace import (
    _ProcessRouteSurface,
    _all_unavailable_population,
    _install_preseal_side_effect_traps,
    _request,
    _run_process_route,
    _selected_route_cases,
)
from tests.test_fi_effective_date_authority import _cross_act_xml


_ROOT_ZERO = "sha256:" + "0" * 64
_ROOT_ONE = "sha256:" + "1" * 64
_ROOT_TWO = "sha256:" + "2" * 64
_ROOT_THREE = "sha256:" + "3" * 64


class _OtherQualificationStatus(Enum):
    QUALIFIED = "qualified"


class _OtherLogicalKind(Enum):
    ACT_XML = "act_xml"


class _WrongSectionKind(str):
    def __eq__(self, other: object) -> bool:
        return other == "section"

    def __ne__(self, other: object) -> bool:
        return not self.__eq__(other)

    __hash__ = str.__hash__


class _EqualityRaisingSectionKind(str):
    def __eq__(self, other: object) -> bool:
        raise AssertionError("section-kind equality was evaluated")

    def __ne__(self, other: object) -> bool:
        raise AssertionError("section-kind inequality was evaluated")

    __hash__ = str.__hash__


class _TruthyEmptySectionLabel(str):
    def __bool__(self) -> bool:
        return True


class _HostileResidualReason:
    def __hash__(self) -> int:
        return hash(FinlandActualEnactedFixedDateClosureReason.EXTRA_FACT)

    def __eq__(self, other: object) -> bool:
        raise AssertionError("closure residual reason equality was evaluated")

    def __ne__(self, other: object) -> bool:
        raise AssertionError("closure residual reason inequality was evaluated")


def _checked(population) -> FinlandCheckedCompiledExactSectionReplace:
    account = adapt_finland_amendment_member_effect_population(checked_population=population)
    agreement = verify_finland_compiled_exact_section_replace(
        checked_population=population,
        product=account,
    )
    assert type(agreement) is FinlandCompiledExactSectionReplaceVerificationAgreement
    return FinlandCheckedCompiledExactSectionReplace(account=account, agreement=agreement)


def _plan_input(
    checked: FinlandCheckedCompiledExactSectionReplace,
    *,
    facts: tuple[FinlandActualEnactedFixedDateFactInput, ...] = (),
    profile: FinlandActualEnactedFixedDatePlanProfile = FINLAND_ACTUAL_ENACTED_FIXED_DATE_PLAN_PROFILE,
    policy: BranchContext = DEFAULT_ENACTED_CONTEXT,
    fact_population: FinlandActualEnactedFixedDateFactPopulation | None = None,
    law_wide_effective_date: dt.date | None = None,
) -> FinlandActualEnactedFixedDatePlanInput:
    return FinlandActualEnactedFixedDatePlanInput(
        checked_handoff=checked,
        date_facts=(
            fact_population
            if fact_population is not None
            else FinlandActualEnactedFixedDateFactPopulation.from_facts(facts)
        ),
        law_wide_effective_date=law_wide_effective_date,
        profile=profile,
        policy=policy,
    )


def _close(plan_input: FinlandActualEnactedFixedDatePlanInput) -> FinlandActualEnactedFixedDateClosedInput:
    return close_finland_actual_enacted_fixed_date_plan_input(plan_input)


def _produce(plan_input: FinlandActualEnactedFixedDatePlanInput):
    return produce_finland_actual_enacted_fixed_date_plan(_close(plan_input))


def _real_input(
    *,
    amendment_id: str,
    parent_id: str,
    request: FinlandSourceFormulaOccurrenceRequest,
) -> FinlandActualEnactedFixedDatePlanInput:
    projections: list[FiSourceWitnessProjection] = []
    _, populations = _run_process_route(
        amendment_id=amendment_id,
        parent_id=parent_id,
        request=request,
        member_sink_present=True,
        source_witness_projections_out=projections,
    )
    checked = _checked(populations[0])
    source_bytes = get_corpus().read_source(amendment_id)
    assert source_bytes is not None
    qualification = qualify_fixed_entry_into_force_authority(
        etree.fromstring(source_bytes),
        source_ref=amendment_id,
        source_bytes=source_bytes,
    )
    assert qualification.authority is not None
    facts = tuple(
        FinlandActualEnactedFixedDateFactInput.from_occurrence(
            occurrence=terminal,
            source_witness=projections[0],
            qualification=qualification,
        )
        for terminal in checked.account.member_terminals
        if type(terminal) is CompiledExactSectionReplace
    )
    return _plan_input(
        checked,
        facts=facts,
        law_wide_effective_date=qualification.authority.effective_date,
    )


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


def _replace_first_fact(
    plan_input: FinlandActualEnactedFixedDatePlanInput,
    fact: FinlandActualEnactedFixedDateFactInput,
) -> FinlandActualEnactedFixedDatePlanInput:
    return dataclasses.replace(
        plan_input,
        date_facts=FinlandActualEnactedFixedDateFactPopulation.from_facts((fact, *plan_input.date_facts.facts[1:])),
    )


def _input_with_exclusion_value(
    plan_input: FinlandActualEnactedFixedDatePlanInput,
    marker: str,
) -> FinlandActualEnactedFixedDatePlanInput:
    first = plan_input.date_facts.facts[0]
    qualification = first.qualification
    assert qualification is not None and qualification.authority is not None
    authority = qualification.authority
    clause_text = f"target-state commencement witness {marker}"
    byte_offset = authority.source_anchor.byte_offset + 100 + len(marker)
    exclusion = ExcludedTargetStateCommencement(
        source_locator=f"hcontainer:name=statuteTextWrapper/content/p[target-state@byte:{byte_offset}]",
        clause_text=clause_text,
        surface_rule_id="meta_parse:commencement_target_provision",
        scope=MetaClauseScope.TARGET_PROVISION,
        source_anchor=SourceAnchor(
            source_artifact_id=authority.source_ref,
            byte_offset=byte_offset,
            byte_len=len(clause_text.encode()),
            quote_hash="sha256:" + hashlib.sha256(clause_text.encode()).hexdigest(),
        ),
    )
    changed_authority = dataclasses.replace(
        authority,
        excluded_target_state_commencements=(exclusion,),
    )
    changed_qualification = dataclasses.replace(
        qualification,
        authority=changed_authority,
        clause_snippet=changed_authority.clause_text,
    )
    return _replace_first_fact(
        plan_input,
        dataclasses.replace(first, qualification=changed_qualification),
    )


def _cross_source_qualification(
    fact: FinlandActualEnactedFixedDateFactInput,
    *,
    display: str = "foreign commencement remains outside this profile",
) -> FixedEntryIntoForceQualification:
    projection = fact.source_witness
    assert projection is not None
    trigger_source = "2027/11"
    clause_text = "Tama myohempi saados tulee voimaan 1 paivana tammikuuta 2027."
    activation_rule = ActivationRule(
        kind="fixed_date",
        effective_date="2027-01-01",
        raw_text=clause_text,
    )
    trigger = CrossSourceCommencementTrigger(
        target_statute_id=projection.source_statute,
        target_instrument_id=trigger_source,
        trigger_source_ref=trigger_source,
        trigger_source_provision_ref="entry-into-force",
        clause_text=clause_text,
        effective_date=dt.date(2027, 1, 1),
        source_anchor=SourceAnchor(
            source_artifact_id=trigger_source,
            byte_offset=0,
            byte_len=len(clause_text.encode()),
            quote_hash="sha256:" + hashlib.sha256(clause_text.encode()).hexdigest(),
        ),
        activation_rule=activation_rule,
    )
    from lawvm.finland.effective_date_authority import CrossActCommencementResidual

    return FixedEntryIntoForceQualification(
        qualification_status=FixedEntryIntoForceQualificationStatus.QUALIFIED,
        reason_code=FI_CROSS_SOURCE_COMMENCEMENT_TRIGGER_RULE_ID,
        clause_snippet=clause_text,
        cross_source_commencement_trigger=trigger,
        cross_act_commencement_residual=CrossActCommencementResidual(
            source_ref=trigger.target_statute_id,
            reason_code="fi_cross_act_commencement_schedule_unqualified",
            clause_snippet=display,
        ),
    )


def _fused_same_sentence_qualification(
    source_ref: str = "2022/1145",
) -> FixedEntryIntoForceQualification:
    source_bytes = get_corpus().read_source(source_ref)
    assert source_bytes is not None
    qualification = qualify_fixed_entry_into_force_authority(
        etree.fromstring(source_bytes),
        source_ref=source_ref,
        source_bytes=source_bytes,
    )
    assert qualification.same_sentence_whole_act_validity is not None
    return qualification


def _input_with_fused_same_sentence_qualification(
    plan_input: FinlandActualEnactedFixedDatePlanInput,
    *,
    source_ref: str = "2022/1145",
) -> FinlandActualEnactedFixedDatePlanInput:
    qualification = _fused_same_sentence_qualification(source_ref=source_ref)
    first = plan_input.date_facts.facts[0]
    assert qualification.authority is not None
    return _replace_first_fact(
        dataclasses.replace(
            plan_input,
            law_wide_effective_date=qualification.authority.effective_date,
        ),
        dataclasses.replace(first, qualification=qualification),
    )


def _input_with_fused_validity_parse_calendar_gap(
    plan_input: FinlandActualEnactedFixedDatePlanInput,
    *,
    clear_valid_until: bool = False,
    clear_effective_from: bool = False,
) -> FinlandActualEnactedFixedDatePlanInput:
    changed = _input_with_fused_same_sentence_qualification(plan_input)
    first = changed.date_facts.facts[0]
    qualification = first.qualification
    assert qualification is not None and qualification.same_sentence_whole_act_validity is not None
    parse = qualification.same_sentence_whole_act_validity.validity_parse
    if clear_valid_until:
        object.__setattr__(parse, "valid_until", None)
    if clear_effective_from:
        object.__setattr__(parse, "effective_from", None)
    return changed


def _cross_act_plan_input(
    plan_input: FinlandActualEnactedFixedDatePlanInput,
) -> FinlandActualEnactedFixedDatePlanInput:
    first = plan_input.date_facts.facts[0]
    source = _cross_act_xml()
    qualification = qualify_fixed_entry_into_force_authority(
        etree.fromstring(source),
        source_ref="2026/100",
        source_bytes=source,
    )
    assert qualification.authority is not None
    assert qualification.cross_act_commencement_change is not None
    changed = dataclasses.replace(
        plan_input,
        law_wide_effective_date=qualification.authority.effective_date,
    )
    return _replace_first_fact(changed, dataclasses.replace(first, qualification=qualification))


def _relation_for_first(
    plan_input: FinlandActualEnactedFixedDatePlanInput,
) -> FinlandActualEnactedFixedDateOccurrenceRelation:
    return _close(plan_input).relations[0]


def _reason_set(
    relation: FinlandActualEnactedFixedDateOccurrenceRelation,
) -> set[FinlandActualEnactedFixedDateClosureReason]:
    return {observation.reason_code for observation in relation.observations}


def _assert_included(relation: FinlandActualEnactedFixedDateOccurrenceRelation) -> None:
    assert type(relation.terminal) is IncludedFixedDateOccurrence
    assert any(
        observation.reason_code is FinlandActualEnactedFixedDateClosureReason.FACT_EXACT
        for observation in relation.observations
    )
    assert all(
        type(observation) is FinlandActualEnactedFixedDateClosureObservation for observation in relation.observations
    )


def _result_roots(result: Produced) -> tuple[str, str]:
    return result.plan.plan_value_root, result.account.account_root


def _require_produced(result: object) -> Produced:
    if type(result) is Produced:
        return result
    raise AssertionError(f"expected Produced, received {type(result).__name__}")


def _checked_route_plan(
    closed_input: FinlandActualEnactedFixedDateClosedInput,
) -> FinlandCheckedActualEnactedFixedDatePlan:
    product = produce_finland_actual_enacted_fixed_date_plan(closed_input)
    agreement = verify_finland_actual_enacted_fixed_date_plan(
        closed_input=closed_input,
        product=product,
    )
    assert type(agreement) is FinlandActualEnactedFixedDatePlanVerificationAgreement
    return FinlandCheckedActualEnactedFixedDatePlan(
        closed_input=closed_input,
        product=product,
        agreement=agreement,
    )


def _replace_public_route_plan(
    kwargs: dict[str, object],
    checked_plan: FinlandCheckedActualEnactedFixedDatePlan,
) -> dict[str, object]:
    changed = dict(kwargs)
    changed["checked_plan"] = checked_plan
    return changed


def _assert_public_route_block(
    monkeypatch: pytest.MonkeyPatch,
    *,
    mutate: typing.Callable[[dict[str, object]], dict[str, object]],
    reason: FinlandFixedDatePlanRouteBlockReason,
    field_path: str,
    gate_function: typing.Callable[..., object] | None = None,
) -> FinlandFixedDatePlanRouteBlocked:
    original_gate = process_pipeline._check_fixed_date_plan_route_entry
    gate_calls = 0

    def gate(**kwargs: object) -> None:
        nonlocal gate_calls
        gate_calls += 1
        changed = mutate(dict(kwargs))
        checked_gate = typing.cast(
            typing.Callable[..., object],
            gate_function if gate_function is not None else original_gate,
        )
        assert checked_gate(**changed) is None

    monkeypatch.setattr(process_pipeline, "_check_fixed_date_plan_route_entry", gate)

    from lawvm.finland import structural_replace_transition as transition_owner
    from lawvm.finland import structural_replace_transition_consumer as consumer_owner
    from lawvm.finland.statute import ReplayState

    seal_calls: list[object] = []
    consumer_calls: list[object] = []
    fold_calls: list[object] = []
    original_seal = transition_owner.seal_finland_structural_replace_transition_population
    original_consume = consumer_owner.consume_finland_structural_replace_transition_outcomes
    original_with_ir = ReplayState.with_ir

    def seal(*args: object, **kwargs: object) -> object:
        seal_calls.append((args, kwargs))
        callable_seal = typing.cast(typing.Callable[..., object], original_seal)
        return callable_seal(*args, **kwargs)

    def consume(*args: object, **kwargs: object) -> object:
        consumer_calls.append((args, kwargs))
        callable_consume = typing.cast(typing.Callable[..., object], original_consume)
        return callable_consume(*args, **kwargs)

    def with_ir(self: object, *args: object, **kwargs: object) -> object:
        fold_calls.append((self, args, kwargs))
        callable_with_ir = typing.cast(typing.Callable[..., object], original_with_ir)
        return callable_with_ir(self, *args, **kwargs)

    monkeypatch.setattr(
        transition_owner,
        "seal_finland_structural_replace_transition_population",
        seal,
    )
    monkeypatch.setattr(
        consumer_owner,
        "consume_finland_structural_replace_transition_outcomes",
        consume,
    )
    monkeypatch.setattr(ReplayState, "with_ir", with_ir)

    caught_error: FinlandFixedDatePlanRouteBlocked | None = None
    try:
        _run_process_route(
            amendment_id="2026/87",
            parent_id="2023/127",
            request=_request(),
            member_sink_present=True,
        )
    except FinlandFixedDatePlanRouteBlocked as caught:
        caught_error = caught
    else:
        raise AssertionError(
            "the public route completed without the advertised fixed-date block"
        )
    assert gate_calls == 1
    assert caught_error is not None
    assert caught_error.reason is reason
    assert caught_error.diagnostic_code == "FI_FIXED_DATE_PLAN_ROUTE_BLOCKED"
    assert caught_error.field_path == field_path
    assert field_path in str(caught_error)
    assert not seal_calls
    assert not consumer_calls
    assert not fold_calls
    return caught_error


def _assert_unavailable_current_record_route_block(
    *,
    amendment_id: str,
    parent_id: str,
    request: FinlandSourceFormulaOccurrenceRequest,
    gate_function: typing.Callable[..., object] | None = None,
) -> FinlandFixedDatePlanRouteBlocked:
    """Assert the receiving route refuses a live unavailable source record."""

    original_gate = process_pipeline._check_fixed_date_plan_route_entry
    captured: dict[str, object] = {}
    patch = pytest.MonkeyPatch()

    def gate(**kwargs: object) -> None:
        unavailable = project_fi_source_witness(
            amendment_id=typing.cast(str, kwargs["current_amendment_id"]),
            source_model=typing.cast(AmendmentSourceModel, kwargs["source_model"]),
            read_witness=None,
            source_admission=None,
        )
        assert type(unavailable) is FiSourceWitnessProjection
        assert unavailable.record is None
        assert len(unavailable.residuals) == 1
        assert unavailable.residuals[0].code == "fi_source_witness_lane_locator_unavailable"
        assert unavailable.residuals[0].blocking
        captured["projection"] = unavailable
        captured["checked_handoff"] = kwargs["checked_handoff"]
        captured["checked_plan"] = kwargs["checked_plan"]
        changed = dict(kwargs)
        changed["source_witness_projection"] = unavailable
        checked_gate = typing.cast(
            typing.Callable[..., object],
            gate_function if gate_function is not None else original_gate,
        )
        assert checked_gate(**changed) is None

    patch.setattr(process_pipeline, "_check_fixed_date_plan_route_entry", gate)
    counts = _install_preseal_side_effect_traps(patch)
    try:
        with pytest.raises(FinlandFixedDatePlanRouteBlocked) as caught:
            _run_process_route(
                amendment_id=amendment_id,
                parent_id=parent_id,
                request=request,
                member_sink_present=True,
            )
        error = caught.value
        assert error.reason is FinlandFixedDatePlanRouteBlockReason.WRONG_CONTEXT
        assert error.field_path == (
            "route_entry.current_source_work.source_witness_projection.record"
        )
        projection = typing.cast(FiSourceWitnessProjection, captured["projection"])
        assert repr(projection.residuals) in error.detail
        assert "fi_source_witness_lane_locator_unavailable" in error.detail
        assert error.checked_handoff is captured["checked_handoff"]
        assert error.checked_plan is captured["checked_plan"]
        checked_plan = captured["checked_plan"]
        assert type(checked_plan.product) is Produced
        assert error.checked_plan.product.account is checked_plan.product.account
        coverage = error.checked_handoff.account.coverage
        assert coverage.member_terminal_total == coverage.input_member_total
        assert coverage.positive_terminal_total + coverage.non_positive_terminal_total == coverage.member_terminal_total
        assert coverage.upstream_residual_terminal_total == coverage.upstream_residual_input_total
        assert coverage.output_terminal_total == coverage.member_terminal_total + coverage.upstream_residual_terminal_total
        assert counts == {"seal": 0, "consumer": 0, "fold": 0}
        return error
    finally:
        patch.undo()


def _assert_faithful_unavailable_plan_route_block(
    *,
    amendment_id: str,
    parent_id: str,
    request: FinlandSourceFormulaOccurrenceRequest,
) -> FinlandFixedDatePlanRouteBlocked:
    """Build and receive one exact PlanUnavailable witness through the route."""

    original_builder = process_pipeline._build_checked_fixed_date_plan
    original_gate = process_pipeline._check_fixed_date_plan_route_entry
    captured: dict[str, object] = {}
    patch = pytest.MonkeyPatch()

    def build(**kwargs: object) -> object:
        source_model = typing.cast(AmendmentSourceModel, kwargs["source_model"])
        unavailable = project_fi_source_witness(
            amendment_id=source_model.source_ref,
            source_model=source_model,
            read_witness=None,
            source_admission=None,
        )
        assert type(unavailable) is FiSourceWitnessProjection
        assert unavailable.record is None
        assert unavailable.residuals[0].blocking
        captured["projection"] = unavailable
        changed = dict(kwargs)
        changed["source_witness_projection"] = unavailable
        checked_builder = typing.cast(typing.Callable[..., object], original_builder)
        return checked_builder(**changed)

    def gate(**kwargs: object) -> None:
        unavailable = captured.get("projection")
        assert type(unavailable) is FiSourceWitnessProjection
        checked_plan = typing.cast(FinlandCheckedActualEnactedFixedDatePlan, kwargs["checked_plan"])
        assert type(checked_plan.product) is PlanUnavailable
        changed = dict(kwargs)
        changed["source_witness_projection"] = unavailable
        checked_gate = typing.cast(typing.Callable[..., object], original_gate)
        assert checked_gate(**changed) is None

    patch.setattr(process_pipeline, "_build_checked_fixed_date_plan", build)
    patch.setattr(process_pipeline, "_check_fixed_date_plan_route_entry", gate)
    counts = _install_preseal_side_effect_traps(patch)
    try:
        with pytest.raises(FinlandFixedDatePlanRouteBlocked) as caught:
            _run_process_route(
                amendment_id=amendment_id,
                parent_id=parent_id,
                request=request,
                member_sink_present=True,
            )
        error = caught.value
        assert error.reason is FinlandFixedDatePlanRouteBlockReason.PLAN_UNAVAILABLE
        assert error.field_path == "route_entry.outer_result"
        assert counts == {"seal": 0, "consumer": 0, "fold": 0}
        return error
    finally:
        patch.undo()


def _run_public_route_with_plan(
    monkeypatch: pytest.MonkeyPatch,
    checked_plan: FinlandCheckedActualEnactedFixedDatePlan,
    *,
    mutate: typing.Callable[[dict[str, object]], dict[str, object]] | None = None,
) -> tuple[_ProcessRouteSurface, tuple[object, ...]]:
    original_gate = process_pipeline._check_fixed_date_plan_route_entry
    gate_calls = 0

    def gate(**kwargs: object) -> None:
        nonlocal gate_calls
        gate_calls += 1
        changed = _replace_public_route_plan(dict(kwargs), checked_plan)
        if mutate is not None:
            changed = mutate(changed)
        checked_gate = typing.cast(typing.Callable[..., object], original_gate)
        assert checked_gate(**changed) is None

    monkeypatch.setattr(process_pipeline, "_check_fixed_date_plan_route_entry", gate)
    surface, populations = _run_process_route(
        amendment_id="2026/87",
        parent_id="2023/127",
        request=_request(),
        member_sink_present=True,
    )
    assert gate_calls == 1
    return surface, populations


def _function_without_guard(
    function: typing.Callable[..., object],
    function_name: str,
    field_path: str | tuple[str, ...],
) -> typing.Callable[..., object]:
    source = inspect.cleandoc(inspect.getsource(function))
    tree = ast.parse(source)

    def _field_path_matches(value: ast.AST) -> bool:
        constants = tuple(
            item.value
            for item in ast.walk(value)
            if isinstance(item, ast.Constant) and type(item.value) is str
        )
        if isinstance(field_path, tuple):
            return all(fragment in constants for fragment in field_path)
        return field_path in constants

    def _is_direct_route_block(node: ast.If) -> bool:
        """Identify one guard without treating an enclosing branch as it."""

        for statement in (*node.body, *node.orelse):
            if isinstance(statement, ast.If):
                continue
            for item in ast.walk(statement):
                if not isinstance(item, ast.Call):
                    continue
                if not isinstance(item.func, ast.Name):
                    continue
                if item.func.id != "_raise_fixed_date_plan_route_block":
                    continue
                field_keyword = next(
                    (
                        keyword
                        for keyword in item.keywords
                        if keyword.arg == "field_path"
                    ),
                    None,
                )
                if field_keyword is not None and _field_path_matches(
                    field_keyword.value
                ):
                    return True
        return False

    class _CountGuards(ast.NodeVisitor):
        count = 0

        def visit_If(self, node: ast.If) -> None:
            if _is_direct_route_block(node):
                self.count += 1
            self.generic_visit(node)

    count = _CountGuards()
    count.visit(tree)
    expected_matches = 2 if field_path == "route_entry.outer_result" else 1
    assert count.count == expected_matches, (
        f"expected {expected_matches} direct guards for {field_path!r}, "
        f"found {count.count}"
    )

    class _RemoveGuard(ast.NodeTransformer):
        seen = 0
        removed = 0

        def visit_If(self, node: ast.If) -> ast.If | None:
            if _is_direct_route_block(node):
                if self.seen == 0:
                    self.removed += 1
                    self.seen += 1
                    return None
                self.seen += 1
            visited = self.generic_visit(node)
            assert isinstance(visited, ast.If)
            return visited

    remover = _RemoveGuard()
    transformed = remover.visit(tree)
    assert transformed is not None
    assert remover.removed == 1, (
        f"guard-removal meta-test must remove exactly one guard for {field_path!r}"
    )
    ast.fix_missing_locations(transformed)
    namespace = vars(process_pipeline).copy()
    exec(compile(transformed, "<route-guard-removal>", "exec"), namespace)
    return typing.cast(
        typing.Callable[..., object],
        namespace[function_name],
    )


def _route_gate_without_guard(field_path: str) -> typing.Callable[..., object]:
    return _function_without_guard(
        process_pipeline._check_fixed_date_plan_route_entry,
        "_check_fixed_date_plan_route_entry",
        field_path,
    )


def _assert_route_guard_is_live(
    *,
    mutate: typing.Callable[[dict[str, object]], dict[str, object]],
    reason: FinlandFixedDatePlanRouteBlockReason,
    field_path: str,
) -> None:
    baseline_patch = pytest.MonkeyPatch()
    try:
        _assert_public_route_block(
            baseline_patch,
            mutate=mutate,
            reason=reason,
            field_path=field_path,
        )
    finally:
        baseline_patch.undo()

    removed_gate = _route_gate_without_guard(field_path)
    removed_patch = pytest.MonkeyPatch()
    try:
        with pytest.raises(AssertionError):
            _assert_public_route_block(
                removed_patch,
                mutate=mutate,
                reason=reason,
                field_path=field_path,
                gate_function=removed_gate,
            )
    except FinlandFixedDatePlanRouteAdmissionError:
        # Removing either shared outer-result arm exposes the exact species
        # admission that the route gate intentionally precedes.
        assert field_path == "route_entry.outer_result"
    finally:
        removed_patch.undo()


def test_public_route_rejects_live_w2a_subject_before_seal(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def mutate(kwargs: dict[str, object]) -> dict[str, object]:
        changed = dict(kwargs)
        population = copy.copy(changed["population"])
        object.__setattr__(population, "population_root", _ROOT_ZERO)
        changed["population"] = population
        return changed

    _assert_public_route_block(
        monkeypatch,
        mutate=mutate,
        reason=FinlandFixedDatePlanRouteBlockReason.WRONG_CONTEXT,
        field_path="route_entry.live_w2a_subject.account_source_population_root",
    )


def test_public_route_rejects_current_source_work_before_seal(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def mutate(kwargs: dict[str, object]) -> dict[str, object]:
        changed = dict(kwargs)
        changed["current_amendment_id"] = "2099/999"
        return changed

    _assert_public_route_block(
        monkeypatch,
        mutate=mutate,
        reason=FinlandFixedDatePlanRouteBlockReason.WRONG_CONTEXT,
        field_path="route_entry.current_source_work",
    )


@pytest.mark.parametrize(
    ("amendment_id", "parent_id", "source_request"),
    _selected_route_cases(),
    ids=("2026-87", "2026-100"),
)
def test_public_route_rejects_unavailable_current_source_record_before_seal(
    amendment_id: str,
    parent_id: str,
    source_request: FinlandSourceFormulaOccurrenceRequest,
) -> None:
    _assert_unavailable_current_record_route_block(
        amendment_id=amendment_id,
        parent_id=parent_id,
        request=source_request,
    )


@pytest.mark.parametrize(
    ("amendment_id", "parent_id", "source_request"),
    _selected_route_cases(),
    ids=("2026-87", "2026-100"),
)
def test_public_route_preserves_faithful_current_context_plan_unavailable(
    amendment_id: str,
    parent_id: str,
    source_request: FinlandSourceFormulaOccurrenceRequest,
) -> None:
    _assert_faithful_unavailable_plan_route_block(
        amendment_id=amendment_id,
        parent_id=parent_id,
        request=source_request,
    )


@pytest.mark.parametrize(
    ("amendment_id", "parent_id", "source_request"),
    _selected_route_cases(),
    ids=("2026-87", "2026-100"),
)
def test_route_guard_removal_meta_unavailable_current_source_record(
    amendment_id: str,
    parent_id: str,
    source_request: FinlandSourceFormulaOccurrenceRequest,
) -> None:
    field_path = "route_entry.current_source_work.source_witness_projection.record"
    _assert_unavailable_current_record_route_block(
        amendment_id=amendment_id,
        parent_id=parent_id,
        request=source_request,
    )
    removed_gate = _route_gate_without_guard(field_path)
    try:
        with pytest.raises(
            AssertionError, match="route seal was entered after a pre-seal refusal"
        ):
            _assert_unavailable_current_record_route_block(
                amendment_id=amendment_id,
                parent_id=parent_id,
                request=source_request,
                gate_function=removed_gate,
            )
    finally:
        _assert_unavailable_current_record_route_block(
            amendment_id=amendment_id,
            parent_id=parent_id,
            request=source_request,
        )


def test_public_route_rejects_report_binding_before_seal(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def mutate(kwargs: dict[str, object]) -> dict[str, object]:
        changed = dict(kwargs)
        checked_plan = typing.cast(
            FinlandCheckedActualEnactedFixedDatePlan,
            changed["checked_plan"],
        )
        agreement = copy.copy(checked_plan.agreement)
        object.__setattr__(agreement, "account_root", _ROOT_ZERO)
        tampered = copy.copy(checked_plan)
        object.__setattr__(tampered, "agreement", agreement)
        changed["checked_plan"] = tampered
        return changed

    _assert_public_route_block(
        monkeypatch,
        mutate=mutate,
        reason=FinlandFixedDatePlanRouteBlockReason.WRONG_CONTEXT,
        field_path="route_entry.report_binding",
    )


def test_public_route_rejects_malformed_verifier_agreement_before_seal(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    original_verify = process_pipeline.verify_finland_actual_enacted_fixed_date_plan

    def return_malformed_agreement(**kwargs: object) -> object:
        checked_verify = typing.cast(typing.Callable[..., object], original_verify)
        agreement = checked_verify(**kwargs)
        assert type(agreement) is FinlandActualEnactedFixedDatePlanVerificationAgreement
        return dataclasses.replace(agreement, checker_id="malformed-checker")

    monkeypatch.setattr(
        process_pipeline,
        "verify_finland_actual_enacted_fixed_date_plan",
        return_malformed_agreement,
    )

    from lawvm.finland import structural_replace_transition as transition_owner
    from lawvm.finland import structural_replace_transition_consumer as consumer_owner
    from lawvm.finland.statute import ReplayState

    seal_calls: list[object] = []
    consumer_calls: list[object] = []
    fold_calls: list[object] = []
    original_seal = transition_owner.seal_finland_structural_replace_transition_population
    original_consume = consumer_owner.consume_finland_structural_replace_transition_outcomes
    original_with_ir = ReplayState.with_ir

    def seal(*args: object, **kwargs: object) -> object:
        seal_calls.append((args, kwargs))
        callable_seal = typing.cast(typing.Callable[..., object], original_seal)
        return callable_seal(*args, **kwargs)

    def consume(*args: object, **kwargs: object) -> object:
        consumer_calls.append((args, kwargs))
        callable_consume = typing.cast(typing.Callable[..., object], original_consume)
        return callable_consume(*args, **kwargs)

    def with_ir(self: object, *args: object, **kwargs: object) -> object:
        fold_calls.append((self, args, kwargs))
        callable_with_ir = typing.cast(typing.Callable[..., object], original_with_ir)
        return callable_with_ir(self, *args, **kwargs)

    monkeypatch.setattr(
        transition_owner,
        "seal_finland_structural_replace_transition_population",
        seal,
    )
    monkeypatch.setattr(
        consumer_owner,
        "consume_finland_structural_replace_transition_outcomes",
        consume,
    )
    monkeypatch.setattr(ReplayState, "with_ir", with_ir)

    with pytest.raises(ValueError, match="checked report subject does not match its agreement"):
        _run_process_route(
            amendment_id="2026/87",
            parent_id="2023/127",
            request=_request(),
            member_sink_present=True,
        )
    assert not seal_calls
    assert not consumer_calls
    assert not fold_calls


def test_public_route_rejects_same_context_membership_mismatch(
    primary_input: FinlandActualEnactedFixedDatePlanInput,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    alternate = _checked_route_plan(
        _closed_with_first_change(primary_input, replace_action_root=_ROOT_THREE)
    )

    def mutate(kwargs: dict[str, object]) -> dict[str, object]:
        return _replace_public_route_plan(kwargs, alternate)

    _assert_public_route_block(
        monkeypatch,
        mutate=mutate,
        reason=FinlandFixedDatePlanRouteBlockReason.MEMBERSHIP_MISMATCH,
        field_path="route_entry.membership",
    )


@pytest.mark.parametrize("excluded", ("one", "all"))
def test_public_route_blocks_checker_agreed_excluded_population(
    primary_input: FinlandActualEnactedFixedDatePlanInput,
    excluded: str,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    changed = (
        _input_without_first_member(primary_input)
        if excluded == "one"
        else _input_without_all_members(primary_input)
    )
    alternate = _checked_route_plan(_close(changed))
    assert type(alternate.product) is Produced

    def mutate(kwargs: dict[str, object]) -> dict[str, object]:
        return _replace_public_route_plan(kwargs, alternate)

    _assert_public_route_block(
        monkeypatch,
        mutate=mutate,
        reason=FinlandFixedDatePlanRouteBlockReason.MEMBERSHIP_MISMATCH,
        field_path="route_entry.membership",
    )


def test_public_route_rejects_same_context_member_meaning_mismatch(
    primary_input: FinlandActualEnactedFixedDatePlanInput,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    alternate = _checked_route_plan(
        _closed_with_first_change(primary_input, affecting_work_id="2099/999")
    )

    def mutate(kwargs: dict[str, object]) -> dict[str, object]:
        return _replace_public_route_plan(kwargs, alternate)

    _assert_public_route_block(
        monkeypatch,
        mutate=mutate,
        reason=FinlandFixedDatePlanRouteBlockReason.MEMBERSHIP_MISMATCH,
        field_path="route_entry.member_meaning",
    )


def test_public_route_rejects_same_context_order_mismatch(
    primary_input: FinlandActualEnactedFixedDatePlanInput,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    alternate = _checked_route_plan(_closed_with_reversed_source_orders(primary_input))

    def mutate(kwargs: dict[str, object]) -> dict[str, object]:
        return _replace_public_route_plan(kwargs, alternate)

    _assert_public_route_block(
        monkeypatch,
        mutate=mutate,
        reason=FinlandFixedDatePlanRouteBlockReason.ORDER_MISMATCH,
        field_path="route_entry.order.member_source_relation",
    )


def test_public_route_rejects_same_context_instant_mismatch(
    primary_input: FinlandActualEnactedFixedDatePlanInput,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    alternate = _checked_route_plan(
        _close(_input_with_effective_date(primary_input, dt.date(2026, 1, 27)))
    )

    def mutate(kwargs: dict[str, object]) -> dict[str, object]:
        return _replace_public_route_plan(kwargs, alternate)

    _assert_public_route_block(
        monkeypatch,
        mutate=mutate,
        reason=FinlandFixedDatePlanRouteBlockReason.INSTANT_MISMATCH,
        field_path="route_entry.instant_profile",
    )


def test_public_route_rejects_coherent_wrong_context_plan_before_seal(
    replication_input: FinlandActualEnactedFixedDatePlanInput,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    alternate = _checked_route_plan(_close(replication_input))

    def mutate(kwargs: dict[str, object]) -> dict[str, object]:
        return _replace_public_route_plan(kwargs, alternate)

    _assert_public_route_block(
        monkeypatch,
        mutate=mutate,
        reason=FinlandFixedDatePlanRouteBlockReason.WRONG_CONTEXT,
        field_path="route_entry.live_w2a_subject.checked_population_root",
    )


def test_public_route_rejects_coherent_wrong_context_unavailable_plan_before_outer(
    replication_input: FinlandActualEnactedFixedDatePlanInput,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    first = replication_input.date_facts.facts[0]
    alternate = _checked_route_plan(
        _close(
            _replace_first_fact(
                replication_input,
                dataclasses.replace(first, source_witness=None),
            )
        )
    )
    assert type(alternate.product) is PlanUnavailable

    def mutate(kwargs: dict[str, object]) -> dict[str, object]:
        return _replace_public_route_plan(kwargs, alternate)

    _assert_public_route_block(
        monkeypatch,
        mutate=mutate,
        reason=FinlandFixedDatePlanRouteBlockReason.WRONG_CONTEXT,
        field_path="route_entry.live_w2a_subject.checked_population_root",
    )


@pytest.mark.parametrize(
    ("plan_input", "reason"),
    (
        pytest.param("unavailable", FinlandFixedDatePlanRouteBlockReason.PLAN_UNAVAILABLE),
        pytest.param("contradicted", FinlandFixedDatePlanRouteBlockReason.PLAN_CONTRADICTED),
    ),
)
def test_public_route_blocks_agreed_nonproduced_result_before_seal(
    primary_input: FinlandActualEnactedFixedDatePlanInput,
    plan_input: str,
    reason: FinlandFixedDatePlanRouteBlockReason,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    first = primary_input.date_facts.facts[0]
    if plan_input == "unavailable":
        changed = _replace_first_fact(
            primary_input,
            dataclasses.replace(first, source_witness=None),
        )
    else:
        changed = _replace_first_fact(
            dataclasses.replace(
                primary_input,
                law_wide_effective_date=dt.date(2026, 1, 26),
            ),
            _fact_with_effective_date(first, dt.date(2026, 1, 27)),
        )
    alternate = _checked_route_plan(_close(changed))

    def mutate(kwargs: dict[str, object]) -> dict[str, object]:
        return _replace_public_route_plan(kwargs, alternate)

    _assert_public_route_block(
        monkeypatch,
        mutate=mutate,
        reason=reason,
        field_path="route_entry.outer_result",
    )


def test_public_route_preserves_account_storage_order_freedom(
    primary_input: FinlandActualEnactedFixedDatePlanInput,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def mutate(kwargs: dict[str, object]) -> dict[str, object]:
        changed = dict(kwargs)
        handoff = typing.cast(
            FinlandCheckedCompiledExactSectionReplace,
            changed["checked_handoff"],
        )
        account = copy.copy(handoff.account)
        object.__setattr__(account, "member_terminals", tuple(reversed(account.member_terminals)))
        tampered = copy.copy(handoff)
        object.__setattr__(tampered, "account", account)
        changed["checked_handoff"] = tampered
        return changed

    surface, populations = _run_public_route_with_plan(
        monkeypatch,
        _checked_route_plan(_close(primary_input)),
        mutate=mutate,
    )
    assert surface.transition_populations
    assert surface.transition_consumers
    assert populations


def test_public_route_preserves_source_evidence_text_freedom(
    primary_input: FinlandActualEnactedFixedDatePlanInput,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    baseline = _checked_route_plan(_close(primary_input))
    alternate = _checked_route_plan(
        _close(_input_with_exclusion_value(primary_input, "route-evidence"))
    )
    assert type(baseline.product) is Produced
    assert type(alternate.product) is Produced
    assert baseline.product.plan.plan_value_root == alternate.product.plan.plan_value_root
    assert baseline.product.account.account_root != alternate.product.account.account_root
    surface, populations = _run_public_route_with_plan(monkeypatch, alternate)
    assert surface.transition_populations
    assert surface.transition_consumers
    assert populations


def test_fixed_date_route_guard_liveness_meta_contract() -> None:
    source = inspect.getsource(process_pipeline._check_fixed_date_plan_route_entry)
    for field_path in (
        "route_entry.live_w2a_subject.account_source_population_root",
        "route_entry.current_source_work",
        "route_entry.current_source_work.source_witness_projection.record",
        "route_entry.report_binding",
        "route_entry.outer_result",
        "route_entry.upstream_residuals",
        "route_entry.non_positive_members",
        "route_entry.membership",
        "route_entry.member_meaning",
        "route_entry.order",
        "route_entry.instant_profile",
    ):
        assert source.count(field_path) >= 1


def test_route_guard_removal_meta_live_subject() -> None:
    def mutate(kwargs: dict[str, object]) -> dict[str, object]:
        handoff = typing.cast(
            FinlandCheckedCompiledExactSectionReplace,
            kwargs["checked_handoff"],
        )
        account = copy.copy(handoff.account)
        source_population = copy.copy(account.source_population)
        object.__setattr__(source_population, "population_root", _ROOT_ZERO)
        object.__setattr__(account, "source_population", source_population)
        tampered = copy.copy(handoff)
        object.__setattr__(tampered, "account", account)
        kwargs["checked_handoff"] = tampered
        return kwargs

    _assert_route_guard_is_live(
        mutate=mutate,
        reason=FinlandFixedDatePlanRouteBlockReason.WRONG_CONTEXT,
        field_path="route_entry.live_w2a_subject.account_source_population_root",
    )


def test_route_guard_removal_meta_current_source_work() -> None:
    def mutate(kwargs: dict[str, object]) -> dict[str, object]:
        source_model = copy.copy(kwargs["source_model"])
        object.__setattr__(source_model, "source_ref", "2099/999")
        kwargs["source_model"] = source_model
        return kwargs

    _assert_route_guard_is_live(
        mutate=mutate,
        reason=FinlandFixedDatePlanRouteBlockReason.WRONG_CONTEXT,
        field_path="route_entry.current_source_work",
    )


def test_route_guard_removal_meta_report_binding() -> None:
    def mutate(kwargs: dict[str, object]) -> dict[str, object]:
        checked_plan = typing.cast(
            FinlandCheckedActualEnactedFixedDatePlan,
            kwargs["checked_plan"],
        )
        agreement = copy.copy(checked_plan.agreement)
        object.__setattr__(agreement, "account_root", _ROOT_ZERO)
        tampered = copy.copy(checked_plan)
        object.__setattr__(tampered, "agreement", agreement)
        kwargs["checked_plan"] = tampered
        return kwargs

    _assert_route_guard_is_live(
        mutate=mutate,
        reason=FinlandFixedDatePlanRouteBlockReason.WRONG_CONTEXT,
        field_path="route_entry.report_binding",
    )


def test_route_guard_removal_meta_upstream_residuals() -> None:
    def mutate(kwargs: dict[str, object]) -> dict[str, object]:
        handoff = typing.cast(
            FinlandCheckedCompiledExactSectionReplace,
            kwargs["checked_handoff"],
        )
        account = copy.copy(handoff.account)
        object.__setattr__(account, "upstream_residuals", (object(),))
        tampered = copy.copy(handoff)
        object.__setattr__(tampered, "account", account)
        kwargs["checked_handoff"] = tampered
        return kwargs

    _assert_route_guard_is_live(
        mutate=mutate,
        reason=FinlandFixedDatePlanRouteBlockReason.UPSTREAM_RESIDUALS,
        field_path="route_entry.upstream_residuals",
    )


def test_route_guard_removal_meta_non_positive_members() -> None:
    from lawvm.finland.amendment_member_effect import FinlandAmendmentMemberDisposition
    from lawvm.finland.compiled_exact_section_replace import NonPositiveMember

    def mutate(kwargs: dict[str, object]) -> dict[str, object]:
        handoff = typing.cast(
            FinlandCheckedCompiledExactSectionReplace,
            kwargs["checked_handoff"],
        )
        account = copy.copy(handoff.account)
        terminal = account.member_terminals[0]
        assert type(terminal) is CompiledExactSectionReplace
        replacement = NonPositiveMember(
            source_relation=terminal.source_relation,
            disposition=FinlandAmendmentMemberDisposition.UNAVAILABLE,
        )
        object.__setattr__(account, "member_terminals", (replacement, *account.member_terminals[1:]))
        tampered = copy.copy(handoff)
        object.__setattr__(tampered, "account", account)
        kwargs["checked_handoff"] = tampered
        return kwargs

    _assert_route_guard_is_live(
        mutate=mutate,
        reason=FinlandFixedDatePlanRouteBlockReason.NON_POSITIVE_MEMBERS,
        field_path="route_entry.non_positive_members",
    )


def test_route_guard_removal_meta_membership(
    primary_input: FinlandActualEnactedFixedDatePlanInput,
) -> None:
    alternate = _checked_route_plan(_close(_input_without_first_member(primary_input)))

    def mutate(kwargs: dict[str, object]) -> dict[str, object]:
        return _replace_public_route_plan(kwargs, alternate)

    _assert_route_guard_is_live(
        mutate=mutate,
        reason=FinlandFixedDatePlanRouteBlockReason.MEMBERSHIP_MISMATCH,
        field_path="route_entry.membership",
    )


def test_route_guard_removal_meta_member_meaning(
    primary_input: FinlandActualEnactedFixedDatePlanInput,
) -> None:
    alternate = _checked_route_plan(
        _closed_with_first_change(primary_input, affecting_work_id="2099/999")
    )

    def mutate(kwargs: dict[str, object]) -> dict[str, object]:
        return _replace_public_route_plan(kwargs, alternate)

    _assert_route_guard_is_live(
        mutate=mutate,
        reason=FinlandFixedDatePlanRouteBlockReason.MEMBERSHIP_MISMATCH,
        field_path="route_entry.member_meaning",
    )


def test_route_guard_removal_meta_order_member_source_relation(
    primary_input: FinlandActualEnactedFixedDatePlanInput,
) -> None:
    alternate = _checked_route_plan(_closed_with_reversed_source_orders(primary_input))

    def mutate(kwargs: dict[str, object]) -> dict[str, object]:
        return _replace_public_route_plan(kwargs, alternate)

    _assert_route_guard_is_live(
        mutate=mutate,
        reason=FinlandFixedDatePlanRouteBlockReason.ORDER_MISMATCH,
        field_path="route_entry.order.member_source_relation",
    )


def test_route_guard_removal_meta_order_sequence() -> None:
    def mutate(kwargs: dict[str, object]) -> dict[str, object]:
        checked_plan = typing.cast(
            FinlandCheckedActualEnactedFixedDatePlan,
            kwargs["checked_plan"],
        )
        product = _require_produced(checked_plan.product)
        plan = copy.copy(product.plan)
        object.__setattr__(plan, "members", tuple(reversed(plan.members)))
        changed_product = copy.copy(product)
        object.__setattr__(changed_product, "plan", plan)
        tampered = copy.copy(checked_plan)
        object.__setattr__(tampered, "product", changed_product)
        kwargs["checked_plan"] = tampered
        return kwargs

    _assert_route_guard_is_live(
        mutate=mutate,
        reason=FinlandFixedDatePlanRouteBlockReason.ORDER_MISMATCH,
        field_path="route_entry.order",
    )


def test_route_guard_removal_meta_instant(
    primary_input: FinlandActualEnactedFixedDatePlanInput,
) -> None:
    alternate = _checked_route_plan(
        _close(_input_with_effective_date(primary_input, dt.date(2026, 1, 27)))
    )

    def mutate(kwargs: dict[str, object]) -> dict[str, object]:
        return _replace_public_route_plan(kwargs, alternate)

    _assert_route_guard_is_live(
        mutate=mutate,
        reason=FinlandFixedDatePlanRouteBlockReason.INSTANT_MISMATCH,
        field_path="route_entry.instant_profile",
    )


def test_route_guard_removal_meta_outer_result(
    primary_input: FinlandActualEnactedFixedDatePlanInput,
) -> None:
    first = primary_input.date_facts.facts[0]
    changed = _replace_first_fact(
        primary_input,
        dataclasses.replace(first, source_witness=None),
    )
    alternate = _checked_route_plan(_close(changed))

    def mutate(kwargs: dict[str, object]) -> dict[str, object]:
        return _replace_public_route_plan(kwargs, alternate)

    _assert_route_guard_is_live(
        mutate=mutate,
        reason=FinlandFixedDatePlanRouteBlockReason.PLAN_UNAVAILABLE,
        field_path="route_entry.outer_result",
    )


def test_primary_closure_and_plan_are_exact_and_serving_independent(
    primary_input: FinlandActualEnactedFixedDatePlanInput,
) -> None:
    before, _ = _run_process_route(
        amendment_id="2026/87",
        parent_id="2023/127",
        request=_request(),
        member_sink_present=False,
    )
    closed = _close(primary_input)
    result = produce_finland_actual_enacted_fixed_date_plan(closed)
    after, _ = _run_process_route(
        amendment_id="2026/87",
        parent_id="2023/127",
        request=_request(),
        member_sink_present=False,
    )
    assert before == after
    assert type(result) is Produced
    assert all(type(relation.terminal) is IncludedFixedDateOccurrence for relation in closed.relations)
    assert [member.effective_date for member in result.plan.members] == [
        "2026-01-26",
        "2026-01-26",
    ]
    assert [member.write_region.address.path[0][1] for member in result.plan.members] == ["3", "4"]
    assert [member.source_member_order for member in result.plan.members] == [0, 1]
    assert len(result.plan.waves) == 1
    assert result.plan.waves[0].member_refs == tuple(member.member_ref for member in result.plan.members)
    assert result.account.plan_value_root == result.plan.plan_value_root
    assert result.account.coverage.w2a_input_member_total == 2
    assert result.account.coverage.w2a_positive_total == 2
    assert result.account.coverage.included_total == 2
    assert result.account.coverage.planned_member_total == 2
    assert len(result.account.input_crosswalk) == 2
    assert all(
        row.owner_kind is FinlandPlanInputOwnerKind.POSITIVE_OCCURRENCE for row in result.account.input_crosswalk
    )
    assert result.account.whole_work_programme is FinlandPlanComputationStatus.NOT_COMPUTED
    assert result.account.base_origin is FinlandPlanComputationStatus.NOT_COMPUTED


def test_replication_closure_and_plan_are_exact_and_serving_independent(
    replication_input: FinlandActualEnactedFixedDatePlanInput,
) -> None:
    request = FinlandSourceFormulaOccurrenceRequest.exact_whole_section_replace(
        affecting_work_id="2026/100",
        affected_work_id="2024/716",
        labels=("1",),
    )
    before, _ = _run_process_route(
        amendment_id="2026/100",
        parent_id="2024/716",
        request=request,
        member_sink_present=False,
    )
    result = _produce(replication_input)
    after, _ = _run_process_route(
        amendment_id="2026/100",
        parent_id="2024/716",
        request=request,
        member_sink_present=False,
    )
    assert before == after
    assert type(result) is Produced
    assert len(result.plan.members) == 1
    assert result.plan.members[0].effective_date == "2026-02-01"
    assert result.plan.members[0].write_region.address.path == (("section", "1"),)
    assert result.plan.members[0].source_member_order == 0
    assert len(result.plan.waves) == 1
    assert result.account.coverage.included_total == 1


def test_empty_w2a_handoff_has_zero_members_and_zero_waves() -> None:
    closed = _close(_plan_input(_checked(_all_unavailable_population())))
    result = produce_finland_actual_enacted_fixed_date_plan(closed)
    assert type(result) is Produced
    assert result.plan.members == ()
    assert result.plan.waves == ()
    assert result.account.coverage.wave_total == 0
    assert result.account.coverage.included_total == 0
    assert len(result.account.input_crosswalk) == (
        result.account.coverage.w2a_input_member_total + result.account.coverage.w2a_upstream_residual_total
    )
    assert result.account.event_population_root == closed.event_population_root
    assert result.account.migration_population_root == closed.migration_population_root
    assert result.account.committed_contribution_population_root == closed.committed_contribution_population_root


def test_six_terminal_shapes_and_outer_results_are_total(
    primary_input: FinlandActualEnactedFixedDatePlanInput,
) -> None:
    first = primary_input.date_facts.facts[0]
    projection = first.source_witness
    assert projection is not None
    contradicted_input = _replace_first_fact(
        primary_input,
        dataclasses.replace(first, source_witness=dataclasses.replace(projection, source_statute="2099/999")),
    )
    cases = (
        primary_input,
        dataclasses.replace(
            primary_input,
            profile=dataclasses.replace(primary_input.profile, profile_id="coherent_other_history_domain"),
        ),
        dataclasses.replace(
            primary_input,
            policy=BranchContext(
                authority_layer="proposal",
                legal_status="commenced",
                branch_id="synthetic-proposal",
            ),
        ),
        dataclasses.replace(
            primary_input,
            date_facts=FinlandActualEnactedFixedDateFactPopulation.from_facts(()),
        ),
        contradicted_input,
        dataclasses.replace(
            primary_input,
            date_facts=FinlandActualEnactedFixedDateFactPopulation.from_facts(
                (first, first, *primary_input.date_facts.facts[1:])
            ),
        ),
    )
    terminal_types = (
        IncludedFixedDateOccurrence,
        ExcludedHistoryDomain,
        ExcludedApplicability,
        UnavailableFixedDateFact,
        ContradictedFixedDateFact,
        InvalidBoundaryInput,
    )
    for case, expected in zip(cases, terminal_types, strict=True):
        assert type(_relation_for_first(case).terminal) is expected
    assert type(_produce(cases[1])) is Produced
    assert type(_produce(cases[2])) is Produced
    assert type(_produce(cases[3])) is PlanUnavailable
    assert type(_produce(cases[4])) is PlanContradicted
    assert type(_produce(cases[5])) is PlanUnavailable


def test_terminal_precedence_preserves_nonwinning_reason_codes(
    primary_input: FinlandActualEnactedFixedDatePlanInput,
) -> None:
    first = primary_input.date_facts.facts[0]
    unresolved = FixedEntryIntoForceQualification(
        qualification_status=FixedEntryIntoForceQualificationStatus.UNRESOLVED,
        reason_code="fi_entry_into_force_act_ambiguous",
    )
    closed = _close(
        _replace_first_fact(
            primary_input,
            dataclasses.replace(first, source_witness=None, qualification=unresolved),
        )
    )
    relation = closed.relations[0]
    reasons = _reason_set(relation)
    assert type(relation.terminal) is UnavailableFixedDateFact
    assert FinlandActualEnactedFixedDateClosureReason.SOURCE_PROJECTION_ABSENT in reasons
    assert FinlandActualEnactedFixedDateClosureReason.QUALIFICATION_UNRESOLVED in reasons


def test_duplicate_fact_set_is_canonical_and_order_independent(
    primary_input: FinlandActualEnactedFixedDatePlanInput,
) -> None:
    qualified = primary_input.date_facts.facts[0]
    unresolved = dataclasses.replace(
        qualified,
        qualification=FixedEntryIntoForceQualification(
            qualification_status=FixedEntryIntoForceQualificationStatus.UNRESOLVED,
            reason_code="fi_entry_into_force_act_ambiguous",
        ),
    )
    second = primary_input.date_facts.facts[1]
    populations = (
        FinlandActualEnactedFixedDateFactPopulation.from_facts((qualified, unresolved, second)),
        FinlandActualEnactedFixedDateFactPopulation.from_facts((unresolved, qualified, second)),
    )
    closed = tuple(_close(dataclasses.replace(primary_input, date_facts=population)) for population in populations)
    results = tuple(produce_finland_actual_enacted_fixed_date_plan(item) for item in closed)
    assert populations[0].claimed_population_root == populations[1].claimed_population_root
    assert all(type(item.relations[0].terminal) is InvalidBoundaryInput for item in closed)
    assert closed[0].relations[0].observations == closed[1].relations[0].observations
    assert tuple(item.relation_root for item in closed[0].relations) == tuple(
        item.relation_root for item in closed[1].relations
    )
    assert closed[0].closed_input_root == closed[1].closed_input_root
    assert all(type(item) is PlanUnavailable for item in results)
    assert results[0].account.account_root == results[1].account.account_root


def test_extra_fact_is_conserved_as_a_population_residual(
    primary_input: FinlandActualEnactedFixedDatePlanInput,
) -> None:
    extra = dataclasses.replace(primary_input.date_facts.facts[0], occurrence_id=_ROOT_THREE)
    changed = dataclasses.replace(
        primary_input,
        date_facts=FinlandActualEnactedFixedDateFactPopulation.from_facts((*primary_input.date_facts.facts, extra)),
    )
    closed = _close(changed)
    assert type(_produce(changed)) is PlanUnavailable
    assert len(closed.residuals) == 1
    assert closed.residuals[0].reason_code is FinlandActualEnactedFixedDateClosureReason.EXTRA_FACT
    assert closed.residuals[0].witness_commitment_root


def test_missing_facts_preserve_stale_w2a_invalidity(
    primary_input: FinlandActualEnactedFixedDatePlanInput,
) -> None:
    stale_account = copy.copy(primary_input.checked_handoff.account)
    object.__setattr__(stale_account, "account_root", _ROOT_ZERO)
    stale_checked = copy.copy(primary_input.checked_handoff)
    object.__setattr__(stale_checked, "account", stale_account)
    changed = dataclasses.replace(
        primary_input,
        checked_handoff=stale_checked,
        date_facts=FinlandActualEnactedFixedDateFactPopulation.from_facts(()),
    )
    closed = _close(changed)
    result = produce_finland_actual_enacted_fixed_date_plan(closed)
    assert type(result) is PlanUnavailable
    assert all(type(relation.terminal) is InvalidBoundaryInput for relation in closed.relations)
    assert closed.residuals == ()
    assert FinlandActualEnactedFixedDateClosureReason.STALE_W2A_BINDING in {
        item.reason_code for item in closed.population_observations
    }


def _fact_with_effective_date(
    fact: FinlandActualEnactedFixedDateFactInput,
    value: dt.date,
) -> FinlandActualEnactedFixedDateFactInput:
    qualification = fact.qualification
    assert qualification is not None and qualification.authority is not None
    authority = qualification.authority
    rule = dataclasses.replace(authority.activation_rule, effective_date=value.isoformat())
    changed_authority = dataclasses.replace(authority, effective_date=value, activation_rule=rule)
    return dataclasses.replace(
        fact,
        qualification=dataclasses.replace(
            qualification,
            authority=changed_authority,
            clause_snippet=changed_authority.clause_text,
        ),
    )


def _input_with_effective_date(
    plan_input: FinlandActualEnactedFixedDatePlanInput,
    value: dt.date,
) -> FinlandActualEnactedFixedDatePlanInput:
    return dataclasses.replace(
        plan_input,
        date_facts=FinlandActualEnactedFixedDateFactPopulation.from_facts(
            tuple(_fact_with_effective_date(fact, value) for fact in plan_input.date_facts.facts)
        ),
        law_wide_effective_date=value,
    )


def test_mixed_occurrence_dates_contradict_the_handoff_date(
    primary_input: FinlandActualEnactedFixedDatePlanInput,
) -> None:
    # Only the first fact is changed; the second remains on the law-wide date.
    changed = _replace_first_fact(
        dataclasses.replace(primary_input, law_wide_effective_date=dt.date(2026, 1, 26)),
        _fact_with_effective_date(primary_input.date_facts.facts[0], dt.date(2026, 1, 27)),
    )
    closed = _close(changed)
    result = produce_finland_actual_enacted_fixed_date_plan(closed)
    assert [type(item.terminal) for item in closed.relations] == [
        ContradictedFixedDateFact,
        IncludedFixedDateOccurrence,
    ]
    assert changed.law_wide_effective_date == dt.date(2026, 1, 26)
    assert type(result) is PlanContradicted


def test_nonpositive_terminals_own_only_occurrence_identity(
    primary_input: FinlandActualEnactedFixedDatePlanInput,
) -> None:
    included = _relation_for_first(primary_input).terminal
    assert type(included) is IncludedFixedDateOccurrence
    for terminal_type in (
        ExcludedHistoryDomain,
        ExcludedApplicability,
        UnavailableFixedDateFact,
        ContradictedFixedDateFact,
        InvalidBoundaryInput,
    ):
        terminal = terminal_type(
            occurrence_id=included.occurrence_id,
            replace_action_root=included.replace_action_root,
        )
        assert tuple(field.name for field in dataclasses.fields(terminal)) == (
            "occurrence_id",
            "replace_action_root",
        )
        for deleted in ("reason_code", "witness_commitment_root"):
            with pytest.raises(TypeError, match="unexpected keyword argument"):
                dataclasses.replace(terminal, **{deleted: _ROOT_ZERO})


def test_observation_proposition_is_derived_and_cross_proposition_reason_rejects_relation(
    primary_input: FinlandActualEnactedFixedDatePlanInput,
) -> None:
    relation = _relation_for_first(primary_input)
    source = next(
        item
        for item in relation.observations
        if item.proposition is FinlandActualEnactedFixedDateClosureProposition.SOURCE_AVAILABILITY
    )
    changed = dataclasses.replace(
        source,
        reason_code=FinlandActualEnactedFixedDateClosureReason.POLICY_EXCLUDED,
    )
    assert changed.proposition is FinlandActualEnactedFixedDateClosureProposition.SELECTED_POLICY
    with pytest.raises(FinlandActualEnactedFixedDatePlanInvariantError):
        FinlandActualEnactedFixedDateOccurrenceRelation.from_phase_a(
            terminal=relation.terminal,
            observations=tuple(changed if item is source else item for item in relation.observations),
        )


@pytest.mark.parametrize("observations", ((), (None,)))
def test_relation_constructor_rejects_missing_relation_propositions(
    primary_input: FinlandActualEnactedFixedDatePlanInput,
    observations: tuple[None, ...],
) -> None:
    relation = _relation_for_first(primary_input)
    retained = () if not observations else relation.observations[:-1]
    with pytest.raises(FinlandActualEnactedFixedDatePlanInvariantError):
        FinlandActualEnactedFixedDateOccurrenceRelation.from_phase_a(
            terminal=relation.terminal,
            observations=retained,
        )


def test_closed_input_constructor_rejects_an_inconsistent_relation_population(
    primary_input: FinlandActualEnactedFixedDatePlanInput,
) -> None:
    closed = _close(primary_input)
    with pytest.raises(FinlandActualEnactedFixedDatePlanInvariantError, match="bijection"):
        dataclasses.replace(closed, relations=(closed.relations[0], closed.relations[0]))


def test_producer_rejects_postconstruction_duplicate_relation_corruption(
    primary_input: FinlandActualEnactedFixedDatePlanInput,
) -> None:
    closed = _close(primary_input)
    object.__setattr__(closed, "relations", (closed.relations[0], closed.relations[0], *closed.relations[1:]))
    with pytest.raises(FinlandActualEnactedFixedDatePlanInvariantError, match="bijection"):
        produce_finland_actual_enacted_fixed_date_plan(closed)


def test_phase_a_relation_permutation_retains_all_objects_and_canonicalizes_outputs(
    primary_input: FinlandActualEnactedFixedDatePlanInput,
) -> None:
    closed = _close(primary_input)
    permuted = FinlandActualEnactedFixedDateClosedInput.from_phase_a(
        w2a_binding=closed.w2a_binding,
        law_wide_effective_date=closed.law_wide_effective_date,
        fact_population_root=closed.fact_population_root,
        population_observations=closed.population_observations,
        relations=tuple(reversed(closed.relations)),
        input_crosswalk=closed.input_crosswalk,
        residuals=closed.residuals,
    )
    assert sorted(map(id, permuted.relations)) == sorted(map(id, closed.relations))
    baseline_result = _require_produced(produce_finland_actual_enacted_fixed_date_plan(closed))
    permuted_result = _require_produced(produce_finland_actual_enacted_fixed_date_plan(permuted))
    assert (permuted.closed_input_root, _result_roots(permuted_result)) == (
        closed.closed_input_root,
        _result_roots(baseline_result),
    )
    assert permuted_result.account.relations == baseline_result.account.relations
    assert tuple(type(item.terminal) for item in permuted_result.account.relations) == tuple(
        type(item.terminal) for item in baseline_result.account.relations
    )


def test_phase_a_closure_conserves_duplicate_relations_before_identity_selection(
    primary_input: FinlandActualEnactedFixedDatePlanInput,
) -> None:
    closed = _close(primary_input)
    relation = closed.relations[0]
    changed_observations = tuple(
        dataclasses.replace(observation, evidence_commitment_root=_ROOT_ONE)
        if observation is relation.observations[0]
        else observation
        for observation in relation.observations
    )
    duplicate = FinlandActualEnactedFixedDateOccurrenceRelation.from_phase_a(
        terminal=relation.terminal,
        observations=changed_observations,
    )
    assert duplicate.relation_root != relation.relation_root
    for relations in ((relation, duplicate, *closed.relations[1:]), (duplicate, relation, *closed.relations[1:])):
        with pytest.raises(FinlandActualEnactedFixedDatePlanInvariantError, match="bijection"):
            FinlandActualEnactedFixedDateClosedInput.from_phase_a(
                w2a_binding=closed.w2a_binding,
                law_wide_effective_date=closed.law_wide_effective_date,
                fact_population_root=closed.fact_population_root,
                population_observations=closed.population_observations,
                relations=relations,
                input_crosswalk=closed.input_crosswalk,
                residuals=closed.residuals,
            )


def test_phase_a_closure_rejects_missing_or_extra_relation_crosswalk_pairs(
    primary_input: FinlandActualEnactedFixedDatePlanInput,
) -> None:
    closed = _close(primary_input)
    relation = closed.relations[0]
    unmatched_terminal = dataclasses.replace(relation.terminal, occurrence_id=_ROOT_THREE)
    unmatched_relation = FinlandActualEnactedFixedDateOccurrenceRelation.from_phase_a(
        terminal=unmatched_terminal,
        observations=relation.observations,
    )
    altered_crosswalk = (*closed.input_crosswalk, dataclasses.replace(closed.input_crosswalk[0], source_member_order=2))
    missing_crosswalk = closed.input_crosswalk[1:]
    none_owner_crosswalk = (
        dataclasses.replace(closed.input_crosswalk[0], owner_ref=None),
        *closed.input_crosswalk[1:],
    )
    scenarios = (
        (closed.relations[1:], closed.input_crosswalk),
        ((*closed.relations[1:], unmatched_relation), closed.input_crosswalk),
        (closed.relations, altered_crosswalk),
        (closed.relations, missing_crosswalk),
        (closed.relations, none_owner_crosswalk),
    )
    for relations, input_crosswalk in scenarios:
        with pytest.raises(FinlandActualEnactedFixedDatePlanInvariantError, match="bijection"):
            FinlandActualEnactedFixedDateClosedInput.from_phase_a(
                w2a_binding=closed.w2a_binding,
                law_wide_effective_date=closed.law_wide_effective_date,
                fact_population_root=closed.fact_population_root,
                population_observations=closed.population_observations,
                relations=relations,
                input_crosswalk=input_crosswalk,
                residuals=closed.residuals,
            )


@pytest.mark.parametrize("duplicate_root", (None, _ROOT_ONE), ids=("same-root", "different-root"))
def test_empty_phase_a_closure_rejects_duplicate_population_propositions_in_both_orders(
    duplicate_root: str | None,
) -> None:
    closed = _close(_plan_input(_checked(_all_unavailable_population())))
    selected = next(
        observation
        for observation in closed.population_observations
        if observation.proposition is FinlandActualEnactedFixedDateClosureProposition.SELECTED_PLAN_PROFILE
    )
    duplicate = dataclasses.replace(
        selected,
        evidence_commitment_root=selected.evidence_commitment_root if duplicate_root is None else duplicate_root,
    )
    others = tuple(observation for observation in closed.population_observations if observation is not selected)
    for observations in ((selected, duplicate, *others), (duplicate, selected, *others)):
        with pytest.raises(FinlandActualEnactedFixedDatePlanInvariantError, match="population observations"):
            FinlandActualEnactedFixedDateClosedInput.from_phase_a(
                w2a_binding=closed.w2a_binding,
                law_wide_effective_date=closed.law_wide_effective_date,
                fact_population_root=closed.fact_population_root,
                population_observations=observations,
                relations=closed.relations,
                input_crosswalk=closed.input_crosswalk,
                residuals=closed.residuals,
            )


def test_included_terminal_cannot_duplicate_population_owned_facts(
    primary_input: FinlandActualEnactedFixedDatePlanInput,
) -> None:
    terminal = _relation_for_first(primary_input).terminal
    assert type(terminal) is IncludedFixedDateOccurrence
    names = {field.name for field in dataclasses.fields(terminal)}
    assert names.isdisjoint({"effective_date", "profile_id", "profile_root", "policy_root", "subject"})
    for field_name in ("effective_date", "profile_id", "profile_root", "policy_root", "subject"):
        with pytest.raises(TypeError, match="unexpected keyword argument"):
            dataclasses.replace(terminal, **{field_name: _ROOT_ZERO})


def test_closed_subject_requires_the_typed_whole_section_region(
    primary_input: FinlandActualEnactedFixedDatePlanInput,
) -> None:
    terminal = _relation_for_first(primary_input).terminal
    assert type(terminal) is IncludedFixedDateOccurrence
    subsection = LegalAddress(path=(("subsection", "1"),))
    with pytest.raises(TypeError):
        dataclasses.replace(terminal, write_region=subsection)
    with pytest.raises(FinlandActualEnactedFixedDateWriteRegionError):
        FinlandActualEnactedFixedDateWholeSectionWriteRegion(address=subsection)


def test_included_terminal_owns_only_occurrence_facts(
    primary_input: FinlandActualEnactedFixedDatePlanInput,
) -> None:
    terminal = _relation_for_first(primary_input).terminal
    assert type(terminal) is IncludedFixedDateOccurrence
    names = {field.name for field in dataclasses.fields(terminal)}
    assert names == {
        "occurrence_id",
        "replace_action_root",
        "affecting_work_id",
        "affected_work_id",
        "write_region",
        "source_member_order",
        "source_use_evidence_root",
    }
    for field_name in ("effective_date", "profile_id", "profile_root", "policy_root", "subject"):
        with pytest.raises(TypeError, match="unexpected keyword argument"):
            dataclasses.replace(terminal, **{field_name: _ROOT_ZERO})


def test_whole_section_write_region_is_exact() -> None:
    subsection = LegalAddress(path=(("subsection", "1"),))
    with pytest.raises(FinlandActualEnactedFixedDateWriteRegionError):
        FinlandActualEnactedFixedDateWholeSectionWriteRegion(address=subsection)


def test_whole_section_write_region_rejects_wrong_kind_subclass_before_equality() -> None:
    wrong_kind = _WrongSectionKind("subsection")
    assert str(wrong_kind) == "subsection"
    with pytest.raises(FinlandActualEnactedFixedDateWriteRegionError):
        FinlandActualEnactedFixedDateWholeSectionWriteRegion(
            address=LegalAddress(path=((wrong_kind, "3"),)),
        )


def test_whole_section_write_region_checks_kind_species_before_comparison() -> None:
    with pytest.raises(FinlandActualEnactedFixedDateWriteRegionError):
        FinlandActualEnactedFixedDateWholeSectionWriteRegion(
            address=LegalAddress(path=((_EqualityRaisingSectionKind("section"), "3"),)),
        )


def test_whole_section_write_region_rejects_wrong_label_subclass_before_truthiness() -> None:
    wrong_label = _TruthyEmptySectionLabel("")
    with pytest.raises(FinlandActualEnactedFixedDateWriteRegionError):
        FinlandActualEnactedFixedDateWholeSectionWriteRegion(
            address=LegalAddress(path=(("section", wrong_label),)),
        )


def test_closure_residual_rejects_wrong_reason_species_before_membership() -> None:
    residual = FinlandActualEnactedFixedDateClosureResidual(
        reason_code=FinlandActualEnactedFixedDateClosureReason.EXTRA_FACT,
        witness_commitment_root=_ROOT_ZERO,
    )
    with pytest.raises(
        FinlandActualEnactedFixedDatePlanInvariantError,
        match="closure residual has no population-level owner",
    ):
        dataclasses.replace(residual, reason_code=_HostileResidualReason())


def test_wrong_exact_boundary_species_is_invalid(
    primary_input: FinlandActualEnactedFixedDatePlanInput,
) -> None:
    copied = copy.deepcopy(primary_input)
    qualification = copied.date_facts.facts[0].qualification
    assert qualification is not None
    object.__setattr__(qualification, "qualification_status", _OtherQualificationStatus.QUALIFIED)
    relation = _relation_for_first(copied)
    assert type(relation.terminal) is InvalidBoundaryInput
    assert FinlandActualEnactedFixedDateClosureReason.QUALIFICATION_WRONG_BOUNDARY_SPECIES in _reason_set(relation)


def test_same_wire_value_wrong_enum_species_is_not_admitted(
    primary_input: FinlandActualEnactedFixedDatePlanInput,
) -> None:
    first = primary_input.date_facts.facts[0]
    projection = copy.deepcopy(first.source_witness)
    assert projection is not None and projection.record is not None
    object.__setattr__(projection.record.source_record, "logical_kind", _OtherLogicalKind.ACT_XML)
    relation = _relation_for_first(
        _replace_first_fact(primary_input, dataclasses.replace(first, source_witness=projection))
    )
    assert type(relation.terminal) is InvalidBoundaryInput
    assert FinlandActualEnactedFixedDateClosureReason.SOURCE_DOMAIN_WRONG_BOUNDARY_SPECIES in _reason_set(relation)


@pytest.mark.parametrize(
    ("mutation", "terminal_type"),
    (
        ("missing_source", UnavailableFixedDateFact),
        ("wrong_profile", ExcludedHistoryDomain),
        ("wrong_source_subject", ContradictedFixedDateFact),
        ("absent_authority", UnavailableFixedDateFact),
        ("deferred_authority", ExcludedHistoryDomain),
        ("unresolved_authority", UnavailableFixedDateFact),
        ("nondefault_policy", ExcludedApplicability),
        ("unknown_policy", UnavailableFixedDateFact),
    ),
)
def test_selected_source_profile_date_and_policy_matrix_is_exact(
    primary_input: FinlandActualEnactedFixedDatePlanInput,
    mutation: str,
    terminal_type: type,
) -> None:
    first = primary_input.date_facts.facts[0]
    changed_fact = first
    profile = primary_input.profile
    policy = primary_input.policy
    if mutation == "missing_source":
        changed_fact = dataclasses.replace(first, source_witness=None)
    elif mutation == "wrong_profile":
        profile = dataclasses.replace(profile, profile_id="coherent_other_history_domain")
    elif mutation == "wrong_source_subject":
        projection = first.source_witness
        assert projection is not None
        changed_fact = dataclasses.replace(
            first,
            source_witness=dataclasses.replace(projection, source_statute="2099/999"),
        )
    elif mutation == "absent_authority":
        changed_fact = dataclasses.replace(
            first,
            qualification=FixedEntryIntoForceQualification(
                qualification_status=FixedEntryIntoForceQualificationStatus.ABSENT,
                reason_code="fi_entry_into_force_source_unavailable",
            ),
        )
    elif mutation == "deferred_authority":
        changed_fact = dataclasses.replace(
            first,
            qualification=FixedEntryIntoForceQualification(
                qualification_status=FixedEntryIntoForceQualificationStatus.DEFERRED_TO_METADATA,
                reason_code="fi_entry_into_force_explicit_metadata_present",
            ),
        )
    elif mutation == "unresolved_authority":
        changed_fact = dataclasses.replace(
            first,
            qualification=FixedEntryIntoForceQualification(
                qualification_status=FixedEntryIntoForceQualificationStatus.UNRESOLVED,
                reason_code="fi_entry_into_force_act_ambiguous",
            ),
        )
    elif mutation == "nondefault_policy":
        policy = BranchContext(authority_layer="proposal", legal_status="commenced", branch_id="synthetic-proposal")
    elif mutation == "unknown_policy":
        policy = BranchContext(authority_layer="unbound", legal_status="unknown")
    changed = dataclasses.replace(_replace_first_fact(primary_input, changed_fact), profile=profile, policy=policy)
    assert type(_relation_for_first(changed).terminal) is terminal_type


def test_source_evidence_and_population_staleness_are_invalid(
    primary_input: FinlandActualEnactedFixedDatePlanInput,
) -> None:
    first = primary_input.date_facts.facts[0]
    projection = copy.deepcopy(first.source_witness)
    assert projection is not None and projection.record is not None
    object.__setattr__(projection.record, "record_leaf_hash", _ROOT_ZERO)
    stale_evidence = _replace_first_fact(primary_input, dataclasses.replace(first, source_witness=projection))
    stale_population = dataclasses.replace(
        primary_input,
        date_facts=dataclasses.replace(primary_input.date_facts, claimed_population_root=_ROOT_ZERO),
    )
    assert type(_relation_for_first(stale_evidence).terminal) is InvalidBoundaryInput
    assert type(_relation_for_first(stale_population).terminal) is InvalidBoundaryInput


def test_source_blocking_residual_is_unavailable_and_conserved(
    primary_input: FinlandActualEnactedFixedDatePlanInput,
) -> None:
    first = primary_input.date_facts.facts[0]
    projection = copy.deepcopy(first.source_witness)
    assert projection is not None
    residual = PromotionResidual(code="phase-a-blocked", blocking=True)
    object.__setattr__(projection, "residuals", (residual,))
    changed = _replace_first_fact(
        primary_input,
        dataclasses.replace(first, source_witness=projection),
    )
    relation = _relation_for_first(changed)
    assert type(relation.terminal) is UnavailableFixedDateFact
    assert FinlandActualEnactedFixedDateClosureReason.SOURCE_WITNESS_BLOCKED in _reason_set(relation)
    assert type(_produce(changed)) is PlanUnavailable


def test_authority_anchor_subject_disagreement_is_invalid_evidence(
    primary_input: FinlandActualEnactedFixedDatePlanInput,
) -> None:
    first = copy.deepcopy(primary_input.date_facts.facts[0])
    qualification = first.qualification
    assert qualification is not None and qualification.authority is not None
    authority = copy.deepcopy(qualification.authority)
    object.__setattr__(authority.source_anchor, "source_artifact_id", "2099/998")
    changed = _replace_first_fact(
        primary_input,
        dataclasses.replace(
            first,
            qualification=dataclasses.replace(qualification, authority=authority),
        ),
    )
    relation = _relation_for_first(changed)
    assert type(relation.terminal) is InvalidBoundaryInput
    assert FinlandActualEnactedFixedDateClosureReason.FIXED_AUTHORITY_EVIDENCE_MISMATCH in _reason_set(relation)


def test_cross_source_family_is_excluded_and_absent_authority_unavailable(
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
    assert type(_relation_for_first(cross_source).terminal) is ExcludedHistoryDomain
    assert type(_relation_for_first(absent).terminal) is UnavailableFixedDateFact


def test_valid_cross_act_change_is_history_excluded_on_production_path(
    replication_input: FinlandActualEnactedFixedDatePlanInput,
) -> None:
    changed = _cross_act_plan_input(replication_input)
    closed = _close(changed)
    relation = closed.relations[0]
    assert type(relation.terminal) is ExcludedHistoryDomain
    assert FinlandActualEnactedFixedDateClosureReason.TEMPORAL_FAMILY_EXCLUDED in _reason_set(relation)
    assert type(_produce(changed)) is Produced
    assert closed.committed_contribution_population_root.startswith("sha256:")
    assert relation.observations


def test_cross_source_anchor_span_is_not_in_the_equality_domain(
    primary_input: FinlandActualEnactedFixedDatePlanInput,
) -> None:
    first = primary_input.date_facts.facts[0]
    base = _replace_first_fact(
        primary_input,
        dataclasses.replace(first, qualification=_cross_source_qualification(first)),
    )
    changed = copy.deepcopy(base)
    changed_fact = changed.date_facts.facts[0]
    qualification = changed_fact.qualification
    assert qualification is not None
    trigger = qualification.cross_source_commencement_trigger
    assert trigger is not None
    object.__setattr__(trigger.source_anchor, "byte_offset", trigger.source_anchor.byte_offset + 1)
    object.__setattr__(trigger.source_anchor, "byte_len", trigger.source_anchor.byte_len + 1)
    changed = _replace_first_fact(changed, changed_fact)

    base_closed, changed_closed = _close(base), _close(changed)
    base_result, changed_result = _produce(base), _produce(changed)
    assert base_closed.closed_input_root == changed_closed.closed_input_root
    assert base_result.account.account_root == changed_result.account.account_root


@pytest.mark.parametrize(
    "anchor_field",
    ("source_anchor", "operative_source_anchor", "affected_document_source_anchor"),
)
def test_cross_act_anchor_spans_are_not_in_the_equality_domain(
    replication_input: FinlandActualEnactedFixedDatePlanInput,
    anchor_field: str,
) -> None:
    base = _cross_act_plan_input(replication_input)
    changed = copy.deepcopy(base)
    changed_fact = changed.date_facts.facts[0]
    qualification = changed_fact.qualification
    assert qualification is not None
    change = qualification.cross_act_commencement_change
    assert change is not None
    anchor = getattr(change, anchor_field)
    object.__setattr__(anchor, "byte_offset", anchor.byte_offset + 1)
    object.__setattr__(anchor, "byte_len", anchor.byte_len + 1)
    changed = _replace_first_fact(changed, changed_fact)

    base_closed, changed_closed = _close(base), _close(changed)
    base_result, changed_result = _produce(base), _produce(changed)
    assert base_closed.closed_input_root == changed_closed.closed_input_root
    assert base_result.account.account_root == changed_result.account.account_root


@pytest.mark.parametrize("family", ("cross_source", "cross_act"))
def test_unsupported_anchor_quote_hash_remains_account_visible(
    primary_input: FinlandActualEnactedFixedDatePlanInput,
    replication_input: FinlandActualEnactedFixedDatePlanInput,
    family: str,
) -> None:
    if family == "cross_source":
        first = primary_input.date_facts.facts[0]
        base = _replace_first_fact(
            primary_input,
            dataclasses.replace(first, qualification=_cross_source_qualification(first)),
        )
        changed = copy.deepcopy(base)
        changed_fact = changed.date_facts.facts[0]
        qualification = changed_fact.qualification
        assert qualification is not None
        trigger = qualification.cross_source_commencement_trigger
        assert trigger is not None
        anchor = trigger.source_anchor
    else:
        base = _cross_act_plan_input(replication_input)
        changed = copy.deepcopy(base)
        changed_fact = changed.date_facts.facts[0]
        qualification = changed_fact.qualification
        assert qualification is not None
        change = qualification.cross_act_commencement_change
        assert change is not None
        anchor = change.source_anchor
    object.__setattr__(anchor, "quote_hash", "sha256:" + "f" * 64)
    changed = _replace_first_fact(changed, changed_fact)

    base_result, changed_result = _produce(base), _produce(changed)
    assert base_result.account.account_root != changed_result.account.account_root


def test_cross_act_raw_witness_mismatch_is_a_typed_coherence_failure(
    replication_input: FinlandActualEnactedFixedDatePlanInput,
) -> None:
    changed = copy.deepcopy(_cross_act_plan_input(replication_input))
    changed_fact = changed.date_facts.facts[0]
    qualification = changed_fact.qualification
    assert qualification is not None
    change = qualification.cross_act_commencement_change
    assert change is not None
    object.__setattr__(change, "schedule_clause_text", change.schedule_clause_text + " altered")
    changed = _replace_first_fact(changed, changed_fact)

    relation = _relation_for_first(changed)
    assert type(relation.terminal) is InvalidBoundaryInput
    assert FinlandActualEnactedFixedDateClosureReason.QUALIFICATION_EVIDENCE_MISMATCH in _reason_set(relation)


def test_caller_mutation_after_closure_cannot_change_plan_or_roots(
    primary_input: FinlandActualEnactedFixedDatePlanInput,
) -> None:
    caller_owned = copy.deepcopy(primary_input)
    closed = _close(caller_owned)
    before = produce_finland_actual_enacted_fixed_date_plan(closed)
    assert type(before) is Produced
    before_roots = (closed.closed_input_root, *_result_roots(before))
    first = caller_owned.date_facts.facts[0]
    assert first.qualification is not None and first.qualification.authority is not None
    object.__setattr__(first.qualification.authority, "clause_text", "caller mutation after closure")
    after = _require_produced(produce_finland_actual_enacted_fixed_date_plan(closed))
    assert after == before
    assert (closed.closed_input_root, *_result_roots(after)) == before_roots


def test_post_closure_corruption_fails_loud(
    primary_input: FinlandActualEnactedFixedDatePlanInput,
) -> None:
    closed = copy.copy(_close(primary_input))
    object.__setattr__(closed, "profile_root", _ROOT_ZERO)
    with pytest.raises(FinlandActualEnactedFixedDatePlanInvariantError, match="closed input commitment"):
        produce_finland_actual_enacted_fixed_date_plan(closed)


def test_source_evidence_wording_changes_account_not_plan_value(
    primary_input: FinlandActualEnactedFixedDatePlanInput,
) -> None:
    first = _produce(_input_with_exclusion_value(primary_input, "alpha"))
    second = _produce(_input_with_exclusion_value(primary_input, "beta"))
    assert type(first) is Produced and type(second) is Produced
    assert first.plan.plan_value_root == second.plan.plan_value_root
    assert [member.member_ref for member in first.plan.members] == [member.member_ref for member in second.plan.members]
    assert first.account.account_root != second.account.account_root


def test_diagnostic_display_wording_changes_neither_root(
    replication_input: FinlandActualEnactedFixedDatePlanInput,
) -> None:
    fact = replication_input.date_facts.facts[0]
    inputs = tuple(
        _replace_first_fact(
            replication_input,
            dataclasses.replace(fact, qualification=_cross_source_qualification(fact, display=display)),
        )
        for display in ("display alpha", "display beta")
    )
    first = _produce(inputs[0])
    second = _produce(inputs[1])
    assert type(first) is Produced and type(second) is Produced
    assert first.plan.plan_value_root == second.plan.plan_value_root
    assert first.account.account_root == second.account.account_root


def _closed_with_first_change(
    plan_input: FinlandActualEnactedFixedDatePlanInput,
    **changes: object,
) -> FinlandActualEnactedFixedDateClosedInput:
    closed = _close(plan_input)
    relation = closed.relations[0]
    terminal = relation.terminal
    assert type(terminal) is IncludedFixedDateOccurrence
    changed_terminal = dataclasses.replace(terminal, **changes)
    changed_relation = dataclasses.replace(relation, terminal=changed_terminal)
    rows = []
    old_identity = terminal.occurrence_id, terminal.replace_action_root
    new_identity = changed_terminal.occurrence_id, changed_terminal.replace_action_root
    for row in closed.input_crosswalk:
        if (
            row.owner_kind is FinlandPlanInputOwnerKind.POSITIVE_OCCURRENCE
            and (row.input_ref, row.owner_ref) == old_identity
        ):
            rows.append(
                dataclasses.replace(
                    row,
                    input_ref=new_identity[0],
                    owner_ref=new_identity[1],
                )
            )
        else:
            rows.append(row)
    return dataclasses.replace(
        closed,
        relations=(changed_relation, *closed.relations[1:]),
        input_crosswalk=tuple(sorted(rows, key=lambda row: row.sort_key())),
    )


def _closed_with_reversed_source_orders(
    plan_input: FinlandActualEnactedFixedDatePlanInput,
) -> FinlandActualEnactedFixedDateClosedInput:
    closed = _close(plan_input)
    positive_relations = tuple(
        relation
        for relation in closed.relations
        if type(relation.terminal) is IncludedFixedDateOccurrence
    )
    order_by_identity = {
        FinlandActualEnactedFixedDateClosedInput.terminal_identity(relation.terminal): (
            len(positive_relations) - index - 1
        )
        for index, relation in enumerate(positive_relations)
    }
    changed_relations = tuple(
        dataclasses.replace(
            relation,
            terminal=dataclasses.replace(
                relation.terminal,
                source_member_order=order_by_identity[
                    FinlandActualEnactedFixedDateClosedInput.terminal_identity(
                        relation.terminal
                    )
                ],
            ),
        )
        for relation in closed.relations
    )
    def _reorder_row(row):
        if row.owner_kind is not FinlandPlanInputOwnerKind.POSITIVE_OCCURRENCE:
            return row
        assert row.owner_ref is not None
        return dataclasses.replace(
            row,
            source_member_order=order_by_identity[(row.input_ref, row.owner_ref)],
        )

    changed_rows = tuple(_reorder_row(row) for row in closed.input_crosswalk)
    return dataclasses.replace(
        closed,
        relations=changed_relations,
        input_crosswalk=tuple(sorted(changed_rows, key=lambda row: row.sort_key())),
    )


def _terminal_for_date_cell(
    relation: FinlandActualEnactedFixedDateOccurrenceRelation,
    terminal_type: type[IncludedFixedDateOccurrence]
    | type[UnavailableFixedDateFact]
    | type[ContradictedFixedDateFact],
) -> IncludedFixedDateOccurrence | UnavailableFixedDateFact | ContradictedFixedDateFact:
    occurrence_id = relation.terminal.occurrence_id
    replace_action_root = relation.terminal.replace_action_root
    if terminal_type is IncludedFixedDateOccurrence:
        assert type(relation.terminal) is IncludedFixedDateOccurrence
        return relation.terminal
    if terminal_type is UnavailableFixedDateFact:
        return UnavailableFixedDateFact(occurrence_id=occurrence_id, replace_action_root=replace_action_root)
    assert terminal_type is ContradictedFixedDateFact
    return ContradictedFixedDateFact(occurrence_id=occurrence_id, replace_action_root=replace_action_root)


def _relation_with_date_cell(
    relation: FinlandActualEnactedFixedDateOccurrenceRelation,
    *,
    reason_code: FinlandActualEnactedFixedDateClosureReason,
    terminal_type: type[IncludedFixedDateOccurrence]
    | type[UnavailableFixedDateFact]
    | type[ContradictedFixedDateFact],
) -> FinlandActualEnactedFixedDateOccurrenceRelation:
    observations = tuple(
        dataclasses.replace(observation, reason_code=reason_code)
        if observation.proposition is FinlandActualEnactedFixedDateClosureProposition.LAW_WIDE_DATE_AGREEMENT
        else observation
        for observation in relation.observations
    )
    return FinlandActualEnactedFixedDateOccurrenceRelation.from_phase_a(
        terminal=_terminal_for_date_cell(relation, terminal_type),
        observations=observations,
    )


def _closed_with_date_cell(
    closed: FinlandActualEnactedFixedDateClosedInput,
    *,
    law_wide_effective_date: str | None,
    reason_code: FinlandActualEnactedFixedDateClosureReason,
    terminal_type: type[IncludedFixedDateOccurrence]
    | type[UnavailableFixedDateFact]
    | type[ContradictedFixedDateFact],
) -> FinlandActualEnactedFixedDateClosedInput:
    relations = tuple(
        _relation_with_date_cell(
            relation,
            reason_code=reason_code,
            terminal_type=terminal_type,
        )
        for relation in closed.relations
    )
    return dataclasses.replace(
        closed,
        law_wide_effective_date=law_wide_effective_date,
        relations=relations,
    )


@pytest.mark.parametrize(
    ("date_present", "reason_code", "terminal_type", "admitted"),
    (
        pytest.param(
            False,
            FinlandActualEnactedFixedDateClosureReason.LAW_WIDE_FIXED_DATE_AGREES,
            IncludedFixedDateOccurrence,
            False,
            id="absent-agrees-reject",
        ),
        pytest.param(
            False,
            FinlandActualEnactedFixedDateClosureReason.LAW_WIDE_FIXED_DATE_UNAVAILABLE,
            UnavailableFixedDateFact,
            True,
            id="absent-unavailable-admit",
        ),
        pytest.param(
            False,
            FinlandActualEnactedFixedDateClosureReason.LAW_WIDE_FIXED_DATE_DISAGREEMENT,
            ContradictedFixedDateFact,
            False,
            id="absent-disagreement-reject",
        ),
        pytest.param(
            True,
            FinlandActualEnactedFixedDateClosureReason.LAW_WIDE_FIXED_DATE_AGREES,
            IncludedFixedDateOccurrence,
            True,
            id="present-agrees-admit",
        ),
        pytest.param(
            True,
            FinlandActualEnactedFixedDateClosureReason.LAW_WIDE_FIXED_DATE_UNAVAILABLE,
            UnavailableFixedDateFact,
            False,
            id="present-unavailable-reject",
        ),
        pytest.param(
            True,
            FinlandActualEnactedFixedDateClosureReason.LAW_WIDE_FIXED_DATE_DISAGREEMENT,
            ContradictedFixedDateFact,
            True,
            id="present-disagreement-admit-assertion",
        ),
    ),
)
def test_closed_input_enforces_date_presence_reason_terminal_table(
    primary_input: FinlandActualEnactedFixedDatePlanInput,
    date_present: bool,
    reason_code: FinlandActualEnactedFixedDateClosureReason,
    terminal_type: type[IncludedFixedDateOccurrence]
    | type[UnavailableFixedDateFact]
    | type[ContradictedFixedDateFact],
    admitted: bool,
) -> None:
    baseline = _close(primary_input)
    date_value = baseline.law_wide_effective_date if date_present else None
    assert not date_present or date_value is not None
    if not admitted:
        with pytest.raises(FinlandActualEnactedFixedDatePlanInvariantError):
            _closed_with_date_cell(
                baseline,
                law_wide_effective_date=date_value,
                reason_code=reason_code,
                terminal_type=terminal_type,
            )
        return

    changed = _closed_with_date_cell(
        baseline,
        law_wide_effective_date=date_value,
        reason_code=reason_code,
        terminal_type=terminal_type,
    )
    assert all(type(relation.terminal) is terminal_type for relation in changed.relations)
    result = produce_finland_actual_enacted_fixed_date_plan(changed)
    expected_result = (
        Produced
        if terminal_type is IncludedFixedDateOccurrence
        else PlanUnavailable
        if terminal_type is UnavailableFixedDateFact
        else PlanContradicted
    )
    assert type(result) is expected_result


def test_closed_input_rejects_date_none_with_included_terminal_at_construction(
    primary_input: FinlandActualEnactedFixedDatePlanInput,
) -> None:
    closed = _close(primary_input)
    with pytest.raises(
        FinlandActualEnactedFixedDatePlanInvariantError,
        match="law-wide date presence disagrees with its evaluated reason",
    ):
        dataclasses.replace(closed, law_wide_effective_date=None)


def test_closed_input_rejects_sibling_date_reason_contradiction_at_construction(
    primary_input: FinlandActualEnactedFixedDatePlanInput,
) -> None:
    closed = _close(primary_input)
    changed_first = _relation_with_date_cell(
        closed.relations[0],
        reason_code=FinlandActualEnactedFixedDateClosureReason.LAW_WIDE_FIXED_DATE_UNAVAILABLE,
        terminal_type=UnavailableFixedDateFact,
    )
    with pytest.raises(
        FinlandActualEnactedFixedDatePlanInvariantError,
        match="law-wide date presence disagrees with its evaluated reason",
    ):
        dataclasses.replace(closed, relations=(changed_first, *closed.relations[1:]))


def test_member_order_owner_rejects_independent_order_alternates_at_construction(
    primary_input: FinlandActualEnactedFixedDatePlanInput,
) -> None:
    with pytest.raises(
        FinlandActualEnactedFixedDatePlanInvariantError,
        match="included terminal and positive crosswalk source orders disagree",
    ):
        _closed_with_first_change(primary_input, source_member_order=99)

    closed = _close(primary_input)
    identity = FinlandActualEnactedFixedDateClosedInput.terminal_identity(closed.relations[0].terminal)
    changed_rows = tuple(
        dataclasses.replace(row, source_member_order=99)
        if row.owner_kind is FinlandPlanInputOwnerKind.POSITIVE_OCCURRENCE
        and (row.input_ref, row.owner_ref) == identity
        else row
        for row in closed.input_crosswalk
    )
    with pytest.raises(
        FinlandActualEnactedFixedDatePlanInvariantError,
        match="included terminal and positive crosswalk source orders disagree",
    ):
        dataclasses.replace(closed, input_crosswalk=tuple(sorted(changed_rows, key=lambda row: row.sort_key())))


def test_member_order_owner_accepts_jointly_changed_order_alternate(
    primary_input: FinlandActualEnactedFixedDatePlanInput,
) -> None:
    closed = _close(primary_input)
    first_relation = closed.relations[0]
    first_terminal = first_relation.terminal
    assert type(first_terminal) is IncludedFixedDateOccurrence
    changed_relation = dataclasses.replace(first_relation, terminal=dataclasses.replace(first_terminal, source_member_order=99))
    identity = FinlandActualEnactedFixedDateClosedInput.terminal_identity(first_terminal)
    changed_rows = tuple(
        dataclasses.replace(row, source_member_order=99)
        if row.owner_kind is FinlandPlanInputOwnerKind.POSITIVE_OCCURRENCE
        and (row.input_ref, row.owner_ref) == identity
        else row
        for row in closed.input_crosswalk
    )
    changed = dataclasses.replace(
        closed,
        relations=(changed_relation, *closed.relations[1:]),
        input_crosswalk=tuple(sorted(changed_rows, key=lambda row: row.sort_key())),
    )
    result = produce_finland_actual_enacted_fixed_date_plan(changed)
    assert type(result) is Produced
    assert changed.closed_input_root != closed.closed_input_root
    baseline_result = _require_produced(produce_finland_actual_enacted_fixed_date_plan(closed))
    assert [member.source_member_order for member in result.plan.members] == [1, 99]
    assert [member.source_member_order for member in baseline_result.plan.members] == [0, 1]
    assert [member.member_ref for member in result.plan.members] != [member.member_ref for member in baseline_result.plan.members]
    assert result.account.account_root != baseline_result.account.account_root


def _input_without_first_member(
    plan_input: FinlandActualEnactedFixedDatePlanInput,
) -> FinlandActualEnactedFixedDatePlanInput:
    first = plan_input.date_facts.facts[0]
    witness = copy.deepcopy(first.source_witness)
    assert witness is not None and witness.record is not None
    object.__setattr__(witness.record.source_unit, "extraction_profile", "excluded_history_domain")
    return _replace_first_fact(plan_input, dataclasses.replace(first, source_witness=witness))


def _input_without_all_members(
    plan_input: FinlandActualEnactedFixedDatePlanInput,
) -> FinlandActualEnactedFixedDatePlanInput:
    facts = []
    for fact in plan_input.date_facts.facts:
        witness = copy.deepcopy(fact.source_witness)
        assert witness is not None and witness.record is not None
        object.__setattr__(witness.record.source_unit, "extraction_profile", "excluded_history_domain")
        facts.append(dataclasses.replace(fact, source_witness=witness))
    return dataclasses.replace(
        plan_input,
        date_facts=FinlandActualEnactedFixedDateFactPopulation.from_facts(tuple(facts)),
    )


def _assert_plan_and_account_change(first: Produced, second: Produced) -> None:
    assert first.plan.plan_value_root != second.plan.plan_value_root
    assert first.account.account_root != second.account.account_root


def test_equality_matrix_is_exact(
    primary_input: FinlandActualEnactedFixedDatePlanInput,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    base = _require_produced(_produce(primary_input))
    changed_date = _require_produced(_produce(_input_with_effective_date(primary_input, dt.date(2026, 1, 27))))
    _assert_plan_and_account_change(base, changed_date)

    changed_inclusion = _require_produced(_produce(_input_without_first_member(primary_input)))
    _assert_plan_and_account_change(base, changed_inclusion)

    for field, value in (
        ("occurrence_id", _ROOT_ONE),
        ("replace_action_root", _ROOT_TWO),
        (
            "write_region",
            FinlandActualEnactedFixedDateWholeSectionWriteRegion(address=LegalAddress(path=(("section", "99"),))),
        ),
    ):
        changed = _require_produced(
            produce_finland_actual_enacted_fixed_date_plan(_closed_with_first_change(primary_input, **{field: value}))
        )
        _assert_plan_and_account_change(base, changed)

    changed_policy = _require_produced(
        _produce(
            dataclasses.replace(
                primary_input,
                policy=BranchContext(
                    authority_layer="proposal",
                    legal_status="commenced",
                    branch_id="boundary-proposal",
                ),
            )
        )
    )
    _assert_plan_and_account_change(base, changed_policy)

    evidence_first = _require_produced(_produce(_input_with_exclusion_value(primary_input, "alpha")))
    evidence_second = _require_produced(_produce(_input_with_exclusion_value(primary_input, "beta")))
    assert evidence_first.plan.plan_value_root == evidence_second.plan.plan_value_root
    assert evidence_first.account.account_root != evidence_second.account.account_root

    original = plan_owner._PLAN_PRODUCER_ID
    monkeypatch.setattr(plan_owner, "_PLAN_PRODUCER_ID", "producer-version-alpha")
    producer_first = _require_produced(produce_finland_actual_enacted_fixed_date_plan(_close(primary_input)))
    monkeypatch.setattr(plan_owner, "_PLAN_PRODUCER_ID", "producer-version-beta")
    producer_second = _require_produced(produce_finland_actual_enacted_fixed_date_plan(_close(primary_input)))
    monkeypatch.setattr(plan_owner, "_PLAN_PRODUCER_ID", original)
    assert producer_first.plan.plan_value_root == producer_second.plan.plan_value_root
    assert producer_first.account.account_root != producer_second.account.account_root

    reordered = _require_produced(
        _produce(
            dataclasses.replace(
                primary_input,
                date_facts=FinlandActualEnactedFixedDateFactPopulation.from_facts(
                    tuple(reversed(primary_input.date_facts.facts))
                ),
            )
        )
    )
    assert base == reordered
    assert _result_roots(base) == _result_roots(reordered)


def test_closure_and_planner_surfaces_use_direct_public_closure() -> None:
    closure_signature = inspect.signature(close_finland_actual_enacted_fixed_date_plan_input)
    planner_signature = inspect.signature(produce_finland_actual_enacted_fixed_date_plan)
    assert tuple(closure_signature.parameters) == ("plan_input",)
    assert tuple(planner_signature.parameters) == ("closed_input", "whole_work_programme")
    programme_parameter = planner_signature.parameters["whole_work_programme"]
    assert programme_parameter.kind is inspect.Parameter.KEYWORD_ONLY
    assert programme_parameter.default is None
    closure_hints = typing.get_type_hints(close_finland_actual_enacted_fixed_date_plan_input)
    planner_hints = typing.get_type_hints(produce_finland_actual_enacted_fixed_date_plan)
    assert closure_hints["plan_input"] is FinlandActualEnactedFixedDatePlanInput
    assert planner_hints["closed_input"] is FinlandActualEnactedFixedDateClosedInput
    assert planner_hints["whole_work_programme"] == (
        FinlandActualEnactedFixedDateProgrammeReceipt | None
    )


_CLOSED_GRAMMAR = (
    "FinlandActualEnactedFixedDateWholeSectionWriteRegion",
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
    "FinlandActualEnactedFixedDateClosedInput",
)


def test_closed_input_grammar_has_exactly_thirteen_dataclass_species() -> None:
    for name in _CLOSED_GRAMMAR:
        value = getattr(plan_owner, name)
        assert dataclasses.is_dataclass(value)
        params = value.__dataclass_params__
        assert params.frozen and params.slots and params.kw_only
    assert len(_CLOSED_GRAMMAR) == 13
    assert [name for name in vars(plan_owner) if "Ingress" in name] == []


def test_closed_input_field_grammar_is_minimal() -> None:
    expected = {
        "FinlandActualEnactedFixedDateWholeSectionWriteRegion": ("address",),
        "FinlandActualEnactedFixedDateW2ABinding": (
            "checked_population_root",
            "successful_population_root",
            "account_root",
            "input_member_total",
            "positive_terminal_total",
            "non_positive_terminal_total",
            "upstream_residual_terminal_total",
        ),
        "FinlandActualEnactedFixedDateClosureObservation": (
            "reason_code",
            "evidence_commitment_root",
            "proposition",
        ),
        "IncludedFixedDateOccurrence": (
            "occurrence_id",
            "replace_action_root",
            "affecting_work_id",
            "affected_work_id",
            "write_region",
            "source_member_order",
            "source_use_evidence_root",
        ),
        "ExcludedHistoryDomain": ("occurrence_id", "replace_action_root"),
        "ExcludedApplicability": ("occurrence_id", "replace_action_root"),
        "UnavailableFixedDateFact": ("occurrence_id", "replace_action_root"),
        "ContradictedFixedDateFact": ("occurrence_id", "replace_action_root"),
        "InvalidBoundaryInput": ("occurrence_id", "replace_action_root"),
        "FinlandActualEnactedFixedDateOccurrenceRelation": (
            "terminal",
            "observations",
            "relation_root",
        ),
        "FinlandActualEnactedFixedDateInputCrosswalkRow": (
            "input_ref",
            "owner_kind",
            "owner_ref",
            "source_member_order",
        ),
        "FinlandActualEnactedFixedDateClosureResidual": (
            "reason_code",
            "witness_commitment_root",
        ),
        "FinlandActualEnactedFixedDateClosedInput": (
            "closure_producer_id",
            "w2a_binding",
            "profile_root",
            "policy_root",
            "law_wide_effective_date",
            "fact_population_root",
            "population_observations",
            "relations",
            "input_crosswalk",
            "residuals",
            "event_population_root",
            "migration_population_root",
            "committed_contribution_population_root",
            "whole_work_programme",
            "base_origin",
            "closed_input_root",
        ),
    }
    assert {
        name: tuple(field.name for field in dataclasses.fields(getattr(plan_owner, name))) for name in _CLOSED_GRAMMAR
    } == expected


def test_phase_a_observations_have_one_typed_commitment_per_proposition(
    primary_input: FinlandActualEnactedFixedDatePlanInput,
) -> None:
    closed = _close(primary_input)
    observations = (
        *closed.population_observations,
        *(observation for relation in closed.relations for observation in relation.observations),
    )
    assert observations
    assert all(type(item) is FinlandActualEnactedFixedDateClosureObservation for item in observations)
    population_propositions = [item.proposition for item in closed.population_observations]
    assert len(population_propositions) == len(set(population_propositions))
    for relation in closed.relations:
        relation_propositions = [item.proposition for item in relation.observations]
        assert len(relation_propositions) == len(set(relation_propositions))
    for observation in observations:
        assert observation.evidence_commitment_root.startswith("sha256:")


def _phase_b_region(
    tree: ast.Module,
    source: str | None = None,
) -> tuple[int, list[ast.AST]]:
    source = source if source is not None else Path(plan_owner.__file__).read_text()
    sentinel_lines = [
        index + 1 for index, line in enumerate(source.splitlines()) if line.strip() == "# _FIXED_DATE_PHASE_B_SENTINEL"
    ]
    assert len(sentinel_lines) == 1
    line_number = sentinel_lines[0]
    return line_number, [node for node in tree.body if node.lineno > line_number]


def _annotation_names(annotation: object) -> set[str]:
    if isinstance(annotation, str):
        return set(annotation.replace("|", " ").replace("[", " ").replace("]", " ").split())
    origin = typing.get_origin(annotation)
    args = typing.get_args(annotation)
    names = {getattr(annotation, "__name__", "")}
    if origin is not None:
        names.add(getattr(origin, "__name__", ""))
    for arg in args:
        names.update(_annotation_names(arg))
    return {name for name in names if name}


_PHASE_B_SCALAR_NAMES = {
    "NoneType",
    "type",
    "tuple",
    "list",
    "dict",
    "str",
    "int",
    "bool",
    "float",
    "date",
    "LegalAddress",
    "FinlandActualEnactedFixedDateClosureReason",
    "FinlandActualEnactedFixedDateClosureProposition",
    "FinlandPlanComputationStatus",
    "FinlandPlanInputOwnerKind",
    "UnionType",
    "Union",
    "None",
    "Literal",
    "set",
    "frozenset",
    "Sequence",
    "Mapping",
}


def _annotation_ast_names(annotation: ast.AST) -> set[str]:
    annotation_text = ast.unparse(annotation)
    if (
        isinstance(annotation, ast.Constant)
        and len(annotation_text) >= 2
        and annotation_text[0] in {"'", '"'}
        and annotation_text[-1] == annotation_text[0]
    ):
        annotation_text = annotation_text[1:-1]
        try:
            annotation = ast.parse(annotation_text, mode="eval").body
        except SyntaxError:
            return set(annotation_text.replace("|", " ").replace("[", " ").replace("]", " ").split())
    return {name.id for name in ast.walk(annotation) if isinstance(name, ast.Name)} | {
        attribute.attr for attribute in ast.walk(annotation) if isinstance(attribute, ast.Attribute)
    }


def _callable_ast_annotations(node: ast.AST) -> tuple[ast.AST, ...]:
    if isinstance(node, ast.Lambda):
        arguments = node.args
        returns: ast.AST | None = None
    elif isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
        arguments = node.args
        returns = node.returns
    else:
        return ()
    annotations = [
        argument.annotation
        for argument in (
            *arguments.posonlyargs,
            *arguments.args,
            *arguments.kwonlyargs,
        )
        if argument.annotation is not None
    ]
    if arguments.vararg is not None and arguments.vararg.annotation is not None:
        annotations.append(arguments.vararg.annotation)
    if arguments.kwarg is not None and arguments.kwarg.annotation is not None:
        annotations.append(arguments.kwarg.annotation)
    if returns is not None:
        annotations.append(returns)
    return tuple(annotations)


def _nested_phase_b_callables(node: ast.AST) -> list[ast.FunctionDef | ast.AsyncFunctionDef | ast.Lambda]:
    callable_types = (ast.FunctionDef, ast.AsyncFunctionDef, ast.Lambda)
    nested: list[ast.FunctionDef | ast.AsyncFunctionDef | ast.Lambda] = []
    for child in ast.iter_child_nodes(node):
        if isinstance(child, callable_types):
            nested.append(child)
            nested.extend(_nested_phase_b_callables(child))
        else:
            nested.extend(_nested_phase_b_callables(child))
    return nested


def _phase_b_method_parameters(
    node: ast.FunctionDef | ast.AsyncFunctionDef,
    *,
    owner: str | None,
    root_ids: set[int],
) -> tuple[ast.arg, ...]:
    parameters = (*node.args.posonlyargs, *node.args.args, *node.args.kwonlyargs)
    if owner is None or id(node) not in root_ids:
        return parameters
    decorators = {
        decorator.id
        for decorator in node.decorator_list
        if isinstance(decorator, ast.Name)
    }
    implicit_parameter_count = 0 if "staticmethod" in decorators else 1
    if "classmethod" in decorators:
        implicit_parameter_count = 1
    return parameters[implicit_parameter_count:]


def _phase_b_key_lambda_is_projection(node: ast.Lambda, parents: dict[int, ast.AST]) -> bool:
    parameters = (*node.args.posonlyargs, *node.args.args, *node.args.kwonlyargs)
    if len(parameters) != 1 or node.args.vararg is not None or node.args.kwarg is not None:
        return False
    parent = parents.get(id(node))
    if not isinstance(parent, ast.keyword) or parent.arg != "key" or parent.value is not node:
        return False

    def is_parameter_attribute(value: ast.AST) -> bool:
        if not isinstance(value, ast.Attribute):
            return False
        base = value.value
        while isinstance(base, ast.Attribute):
            base = base.value
        return isinstance(base, ast.Name) and base.id == parameters[0].arg

    return is_parameter_attribute(node.body) or (
        isinstance(node.body, ast.Tuple)
        and bool(node.body.elts)
        and all(is_parameter_attribute(item) for item in node.body.elts)
    )


def _assert_phase_b_structure(source: str) -> None:
    tree = ast.parse(source)
    parents = {id(child): parent for parent in ast.walk(tree) for child in ast.iter_child_nodes(parent)}
    source_is_module = source == Path(plan_owner.__file__).read_text()
    sentinel_line, body = _phase_b_region(tree, source)
    module_level_compound_types = (
        ast.If,
        ast.For,
        ast.AsyncFor,
        ast.While,
        ast.Try,
        ast.TryStar,
        ast.With,
        ast.AsyncWith,
        ast.Match,
    )
    assert not any(isinstance(node, module_level_compound_types) for node in body), (
        "phase-B has an unsupported module-level compound statement"
    )
    phase_a_starts = [
        index + 1 for index, line in enumerate(source.splitlines()) if line.strip() == "# _FIXED_DATE_PHASE_A_SENTINEL"
    ]
    phase_a_start = phase_a_starts[0] if len(phase_a_starts) == 1 else 0
    phase_a_callable_names = {
        node.name
        for node in tree.body
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef))
        and phase_a_start < node.lineno < sentinel_line
    }
    phase_b_loaded_names = {
        node.id
        for root in body
        for node in ast.walk(root)
        if isinstance(node, ast.Name) and isinstance(node.ctx, ast.Load)
    }
    assert not phase_b_loaded_names & phase_a_callable_names, "phase-B loads a phase-A callable"
    phase_dataclass_names = {
        node.name
        for node in body
        if isinstance(node, ast.ClassDef) and dataclasses.is_dataclass(getattr(plan_owner, node.name, None))
    }
    phase_enum_names = {
        node.name
        for node in body
        if isinstance(node, ast.ClassDef)
        and isinstance((value := getattr(plan_owner, node.name, None)), type)
        and issubclass(value, Enum)
    }
    phase_alias_names = {
        node.name.id for node in body if isinstance(node, ast.TypeAlias) and isinstance(node.name, ast.Name)
    }
    allowed_owner_names = set(_CLOSED_GRAMMAR) | phase_dataclass_names | phase_enum_names | phase_alias_names
    phase_a_rich_owner_names: set[str] = set()
    for candidate in ast.walk(tree):
        if getattr(candidate, "lineno", sentinel_line) >= sentinel_line:
            continue
        if isinstance(candidate, (ast.FunctionDef, ast.AsyncFunctionDef, ast.Lambda)):
            for annotation in _callable_ast_annotations(candidate):
                phase_a_rich_owner_names.update(_annotation_ast_names(annotation))
        elif (
            isinstance(candidate, ast.Call)
            and isinstance(candidate.func, ast.Name)
            and candidate.func.id == "_phase_a_exact"
            and len(candidate.args) >= 3
        ):
            phase_a_rich_owner_names.update(_annotation_ast_names(candidate.args[2]))
    phase_a_rich_owner_names -= allowed_owner_names | _PHASE_B_SCALAR_NAMES | {"JsonValue", "T", "dt", "object", "type"}
    callables: list[tuple[ast.FunctionDef | ast.AsyncFunctionDef | ast.Lambda, str | None]] = []
    root_ids: set[int] = set()
    for node in body:
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            callables.append((node, None))
            root_ids.add(id(node))
            callables.extend((nested, None) for nested in _nested_phase_b_callables(node))
        elif isinstance(node, ast.ClassDef):
            for child in node.body:
                if isinstance(child, (ast.FunctionDef, ast.AsyncFunctionDef)):
                    callables.append((child, node.name))
                    root_ids.add(id(child))
                    callables.extend((nested, node.name) for nested in _nested_phase_b_callables(child))
    for node, owner in callables:
        assert owner is None or owner in phase_dataclass_names, "phase-B callable has an unregistered owner"
        if isinstance(node, ast.Lambda):
            assert _phase_b_key_lambda_is_projection(node, parents), "phase-B lambda is not a key attribute projection"
        else:
            parameters = _phase_b_method_parameters(node, owner=owner, root_ids=root_ids)
            assert node.returns is not None and all(parameter.annotation is not None for parameter in parameters), (
                "phase-B callable annotations are incomplete"
            )
            assert node.args.vararg is None or node.args.vararg.annotation is not None
            assert node.args.kwarg is None or node.args.kwarg.annotation is not None
        annotation_names = set().union(
            *(_annotation_ast_names(annotation) for annotation in _callable_ast_annotations(node))
        )
        assert annotation_names <= allowed_owner_names | _PHASE_B_SCALAR_NAMES, (
            "phase-B callable annotation reaches a rich or unknown owner"
        )
        if source_is_module and id(node) in root_ids and isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            value = (
                getattr(plan_owner, node.name, None)
                if owner is None
                else getattr(getattr(plan_owner, owner, None), node.name, None)
            )
            if value is not None:
                hints = typing.get_type_hints(value)
                for annotation in hints.values():
                    assert _annotation_names(annotation) <= allowed_owner_names | _PHASE_B_SCALAR_NAMES, (
                        "phase-B callable hint reaches a rich or unknown owner"
                    )
        source_segment = ast.get_source_segment(source, node) or ""
        assert "FinlandActualEnactedFixedDatePlanInput" not in source_segment
        assert "Ingress" not in source_segment
        names = {name.id for name in ast.walk(node) if isinstance(name, ast.Name)} | {
            attribute.attr for attribute in ast.walk(node) if isinstance(attribute, ast.Attribute)
        }
        assert not names & phase_a_rich_owner_names, (
            f"phase-B callable {getattr(node, 'name', '<lambda>')} references rich phase-A owners: "
            f"{sorted(names & phase_a_rich_owner_names)}"
        )
    for root in body:
        for node in ast.walk(root):
            if isinstance(node, ast.Call) and (
                (isinstance(node.func, ast.Name) and node.func.id in {"globals", "locals", "vars", "getattr", "__dict__"})
                or (isinstance(node.func, ast.Attribute) and node.func.attr in {"globals", "locals", "vars", "getattr"})
            ):
                raise AssertionError("phase-B dynamic namespace lookup")
            if isinstance(node, ast.Attribute) and node.attr == "__dict__":
                raise AssertionError("phase-B dynamic namespace lookup: __dict__")
    assert [node.name for node in body if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef))] == [
        "produce_finland_actual_enacted_fixed_date_plan"
    ], "phase-B has an unregistered free function"
    assert sentinel_line > 0


@pytest.mark.parametrize("placement", ("module", "producer", "nested"))
@pytest.mark.parametrize(
    "expression",
    (
        'globals()["_decide_policy"](value)',
        'locals()["_decide_policy"](value)',
        'vars()["_decide_policy"](value)',
        'getattr(value, "plan")()',
        'builtins.getattr(value, "plan")()',
        'value.__dict__["plan"]()',
        '__dict__()',
    ),
)
def test_phase_b_wall_rejects_dynamic_namespace_lookup(expression: str, placement: str) -> None:
    expression_lines = {
        "module": f"{expression}\n",
        "producer": f"    {expression}\n",
        "nested": f"    def nested(value: FinlandActualEnactedFixedDateClosedInput) -> None:\n        {expression}\n",
    }
    fixture = f"""
# _FIXED_DATE_PHASE_B_SENTINEL
{expression_lines["module"] if placement == "module" else ""}class FinlandActualEnactedFixedDateClosedInput:
    def plan(self) -> None: ...
def produce_finland_actual_enacted_fixed_date_plan(value: FinlandActualEnactedFixedDateClosedInput) -> None:
{expression_lines["producer"] if placement == "producer" else expression_lines["nested"] if placement == "nested" else "    value.plan()\n"}"""
    with pytest.raises(AssertionError, match="dynamic namespace"):
        _assert_phase_b_structure(fixture)


def test_phase_b_wall_discovers_every_callable_and_checks_closed_hints() -> None:
    source = Path(plan_owner.__file__).read_text()
    _assert_phase_b_structure(source)


def _digest(marker: str) -> str:
    return "sha256:" + hashlib.sha256(marker.encode()).hexdigest()


def _excluded_programme_plan() -> tuple[object, object, object, object]:
    """One produced plan whose only positive row is a history exclusion."""

    from lawvm.core.timeline_results import (
        TimelineCheckedTransitionHistoryInputAccount,
        TimelineCheckedTransitionSourceAccountRoots,
        TimelineHistoryInputSourceTerminalKind,
        TimelineProvedExclusionInput,
    )
    from lawvm.finland.effective_time_programme_consumption import (
        assemble_effective_time_programme_consumption,
    )
    from lawvm.finland.enactment_genesis.account import EnactmentGenesisFullWorkClaim
    from lawvm.finland.enactment_genesis.whole_work_original_consumption import (
        ConsumedOriginalSection,
        WholeWorkOriginalConsumption,
        WholeWorkOriginalConsumptionStatus,
    )

    occurrence_id = _digest("synthetic-occurrence")
    action_root = _digest("synthetic-action")
    evidence = _digest("synthetic-evidence")
    reasons = {
        FinlandActualEnactedFixedDateClosureProposition.SOURCE_AVAILABILITY: (
            FinlandActualEnactedFixedDateClosureReason.SOURCE_AVAILABLE
        ),
        FinlandActualEnactedFixedDateClosureProposition.SOURCE_DOMAIN_ADMISSION: (
            FinlandActualEnactedFixedDateClosureReason.SOURCE_DOMAIN_EXCLUDED
        ),
        FinlandActualEnactedFixedDateClosureProposition.OCCURRENCE_PROFILE_ADMISSION: (
            FinlandActualEnactedFixedDateClosureReason.OCCURRENCE_PROFILE_ADMITTED
        ),
        FinlandActualEnactedFixedDateClosureProposition.QUALIFICATION_DISPOSITION: (
            FinlandActualEnactedFixedDateClosureReason.TEMPORAL_FAMILY_EXCLUDED
        ),
        FinlandActualEnactedFixedDateClosureProposition.FIXED_AUTHORITY_COHERENCE: (
            FinlandActualEnactedFixedDateClosureReason.FIXED_AUTHORITY_COHERENT
        ),
        FinlandActualEnactedFixedDateClosureProposition.SUBJECT_AGREEMENT: (
            FinlandActualEnactedFixedDateClosureReason.SUBJECTS_AGREE
        ),
        FinlandActualEnactedFixedDateClosureProposition.SOURCE_USE_ROOT_AGREEMENT: (
            FinlandActualEnactedFixedDateClosureReason.SOURCE_EVIDENCE_AGREES
        ),
        FinlandActualEnactedFixedDateClosureProposition.LAW_WIDE_DATE_AGREEMENT: (
            FinlandActualEnactedFixedDateClosureReason.LAW_WIDE_FIXED_DATE_AGREES
        ),
        FinlandActualEnactedFixedDateClosureProposition.FACT_MULTIPLICITY_JOIN: (
            FinlandActualEnactedFixedDateClosureReason.FACT_EXACT
        ),
    }
    relation = FinlandActualEnactedFixedDateOccurrenceRelation.from_phase_a(
        terminal=ExcludedHistoryDomain(
            occurrence_id=occurrence_id,
            replace_action_root=action_root,
        ),
        observations=tuple(
            FinlandActualEnactedFixedDateClosureObservation(
                reason_code=reason,
                evidence_commitment_root=evidence,
            )
            for reason in reasons.values()
        ),
    )
    row = plan_owner.FinlandActualEnactedFixedDateInputCrosswalkRow(
        input_ref=occurrence_id,
        owner_kind=FinlandPlanInputOwnerKind.POSITIVE_OCCURRENCE,
        owner_ref=action_root,
        source_member_order=0,
    )
    plan_root = _digest("synthetic-plan")
    account_root = _digest("synthetic-account")
    plan = plan_owner.FinlandActualEnactedFixedDatePlan(
        profile_id="lawvm.fi.actual_enacted_fixed_date_plan.v1",
        profile_root=_digest("synthetic-profile"),
        policy_root=_digest("synthetic-policy"),
        members=(),
        waves=(),
        membership_root=_digest("synthetic-membership"),
        serialization_root=_digest("synthetic-serialization"),
        wave_root=_digest("synthetic-wave"),
        plan_value_root=plan_root,
    )
    account = plan_owner.FinlandActualEnactedFixedDatePlanAccount(
        producer_id="lawvm.finland.actual_enacted_fixed_date_plan_producer.v2",
        result_reason=plan_owner.FinlandActualEnactedFixedDatePlanResultReason.PRODUCED,
        closed_input_root=_digest("synthetic-closed"),
        relation_account_root=_digest("synthetic-relations"),
        plan_value_root=plan_root,
        coverage=plan_owner.FinlandActualEnactedFixedDatePlanCoverage(
            w2a_input_member_total=1,
            w2a_positive_total=1,
            w2a_non_positive_total=0,
            w2a_upstream_residual_total=0,
            included_total=0,
            history_excluded_total=1,
            applicability_excluded_total=0,
            unavailable_total=0,
            contradicted_total=0,
            invalid_total=0,
            closure_residual_total=0,
            planned_member_total=0,
            wave_total=0,
        ),
        relations=(relation,),
        input_crosswalk=(row,),
        residuals=(),
        event_population_root=_digest("synthetic-events"),
        migration_population_root=_digest("synthetic-migrations"),
        committed_contribution_population_root=_digest("synthetic-contributions"),
        whole_work_programme=FinlandPlanComputationStatus.NOT_COMPUTED,
        base_origin=FinlandPlanComputationStatus.NOT_COMPUTED,
        account_root=account_root,
    )
    produced = Produced(plan=plan, account=account)
    programme = WholeWorkOriginalConsumption(
        status=WholeWorkOriginalConsumptionStatus.CONSUMED,
        work_id="1999/1",
        full_work_claim=EnactmentGenesisFullWorkClaim.OBSERVATION_ONLY,
        sections=(
            ConsumedOriginalSection(
                revision_id="rev:synthetic",
                section_eid="sec_1",
                section_occurrence_id=occurrence_id,
                placement_parent_occurrence_id=None,
                family_id="plain",
                content_text="synthetic original section",
                contribution=None,
                content_root=_digest("synthetic-section"),
            ),
        ),
        withhold_reason=None,
    )
    exclusion = TimelineProvedExclusionInput(
        profile_id="synthetic.history",
        source_terminal_kind=TimelineHistoryInputSourceTerminalKind.EXCLUDED_HISTORY_DOMAIN,
        input_unit_ref=occurrence_id,
        input_owner_ref=action_root,
        compiled_occurrence_root=occurrence_id,
        exclusion_relation_root=relation.relation_root,
        affecting_work_id="2026/1",
        affected_work_id="1999/1",
        source_member_order=0,
    )
    roots = TimelineCheckedTransitionSourceAccountRoots(
        checked_input_account_root=_digest("synthetic-w2a"),
        checked_closure_root=_digest("synthetic-closed"),
        checked_plan_account_root=account_root,
        plan_value_root=plan_root,
        checked_transition_root=None,
        checked_disposition_root=None,
    )
    history = TimelineCheckedTransitionHistoryInputAccount.from_terminals(
        profile_id="synthetic.history",
        affecting_work_id="2026/1",
        affected_work_id="1999/1",
        member_terminals=(exclusion,),
        account_residual_terminals=(),
        source_account_roots=roots,
    )
    return programme, produced, history, assemble_effective_time_programme_consumption


def test_all_excluded_plan_keeps_excluded_history_input() -> None:
    """Zero executable members are not a work mismatch and not a legal vacancy."""

    from lawvm.finland.effective_time_programme_consumption import (
        EffectiveTimeProgrammeStatus,
        ExcludedHistoryInputProjection,
        OwnedHistorySelectionStatus,
        ProgrammeHistoryProjection,
        select_owned_history_point_in_time,
    )

    programme, produced, history, assemble = _excluded_programme_plan()
    assert produced.plan.members == ()
    assert assemble(
        programme=programme,
        plan_result=produced,
        history_account=None,
    ) is None
    consumed = assemble(
        programme=programme,
        plan_result=produced,
        history_account=history,
    )
    assert consumed is not None
    assert consumed.status is EffectiveTimeProgrammeStatus.CONSUMED
    assert consumed.withhold_reason is None
    assert tuple(member.name for member in FinlandPlanComputationStatus) == (
        "NOT_COMPUTED",
    )
    projection = consumed.history_projection
    assert type(projection) is ProgrammeHistoryProjection
    assert projection.whole_work_programme is FinlandPlanComputationStatus.NOT_COMPUTED
    assert projection.base_origin is FinlandPlanComputationStatus.NOT_COMPUTED
    assert projection.claims_negative_occupancy is False
    assert projection.claims_legal_state is False
    assert ExcludedHistoryInputProjection.claims_negative_occupancy is False
    assert len(projection.excluded_inputs) == 1
    excluded = projection.excluded_inputs[0]
    assert excluded.affected_work_id == programme.work_id
    assert excluded.exclusion_relation_root == history.member_terminals[0].exclusion_relation_root
    assert excluded.claims_negative_occupancy is False
    assert projection.unresolved == ()
    selected = select_owned_history_point_in_time(
        consumed,
        as_of="2026-01-01",
        occurrence_id=excluded.occurrence_id,
    )
    assert selected.status is OwnedHistorySelectionStatus.EXCLUDED_HISTORY_INPUT
    assert selected.claims_negative_occupancy is False
    assert selected.exclusion_relation_root == excluded.exclusion_relation_root


def test_programme_history_refuses_omitted_member_and_foreign_work() -> None:
    """A required row, another plan's roots, or another work does not attach."""

    from lawvm.core.timeline_results import TimelineCheckedTransitionHistoryInputAccount
    from lawvm.finland.effective_time_programme_consumption import (
        EffectiveTimeProgrammeStatus,
        EffectiveTimeProgrammeWithholdReason,
    )

    programme, produced, history, assemble = _excluded_programme_plan()
    omitted = TimelineCheckedTransitionHistoryInputAccount.from_terminals(
        profile_id=history.profile_id,
        affecting_work_id=history.affecting_work_id,
        affected_work_id=history.affected_work_id,
        member_terminals=(),
        account_residual_terminals=(),
        source_account_roots=history.source_account_roots,
    )
    omitted_result = assemble(
        programme=programme,
        plan_result=produced,
        history_account=omitted,
    )
    assert omitted_result is not None
    assert omitted_result.status is EffectiveTimeProgrammeStatus.WITHHELD
    assert omitted_result.withhold_reason is (
        EffectiveTimeProgrammeWithholdReason.MISSING_HISTORY
    )
    assert omitted_result.history_projection is None
    foreign_roots = dataclasses.replace(
        history.source_account_roots,
        plan_value_root=_digest("other-plan"),
        checked_plan_account_root=_digest("other-account"),
    )
    foreign_plan = TimelineCheckedTransitionHistoryInputAccount.from_terminals(
        profile_id=history.profile_id,
        affecting_work_id=history.affecting_work_id,
        affected_work_id=history.affected_work_id,
        member_terminals=history.member_terminals,
        account_residual_terminals=(),
        source_account_roots=foreign_roots,
    )
    foreign_plan_result = assemble(
        programme=programme,
        plan_result=produced,
        history_account=foreign_plan,
    )
    assert foreign_plan_result is not None
    assert foreign_plan_result.withhold_reason is (
        EffectiveTimeProgrammeWithholdReason.MISSING_HISTORY
    )
    assert foreign_plan_result.history_projection is None
    foreign_work = TimelineCheckedTransitionHistoryInputAccount.from_terminals(
        profile_id=history.profile_id,
        affecting_work_id=history.affecting_work_id,
        affected_work_id="1900/1",
        member_terminals=(),
        account_residual_terminals=(),
        source_account_roots=history.source_account_roots,
    )
    foreign_work_result = assemble(
        programme=programme,
        plan_result=produced,
        history_account=foreign_work,
    )
    assert foreign_work_result is not None
    assert foreign_work_result.withhold_reason is (
        EffectiveTimeProgrammeWithholdReason.HISTORY_WORK_MISMATCH
    )
    assert foreign_work_result.history_projection is None


def _included_programme_on_plan_date(work_id: str = "1999/1"):
    """One included member effective 2026-03-01, and its planner assembler."""

    from lawvm.core.ir import IRNode
    from lawvm.core.promotion_chain_carriers.state_snapshot import (
        ImmutableIRStateSnapshot,
    )
    from lawvm.core.semantic_types import IRNodeKind
    from lawvm.core.timeline_results import (
        ExactInfluenceScope,
        KnownEffectiveInstant,
        TimelineCheckedTransitionHistoryInputAccount,
        TimelineCheckedTransitionSourceAccountRoots,
        TimelineCommittedVersionInput,
        TimelineHistoryInputSourceTerminalKind,
        TimelineRequiredEffectUnresolvedInput,
    )
    from lawvm.finland.effective_time_programme_consumption import (
        assemble_effective_time_programme_consumption,
    )
    from lawvm.finland.enactment_genesis.account import EnactmentGenesisFullWorkClaim
    from lawvm.finland.enactment_genesis.whole_work_original_consumption import (
        ConsumedOriginalSection,
        WholeWorkOriginalConsumption,
        WholeWorkOriginalConsumptionStatus,
    )

    occurrence_id = _digest("dated-occurrence")
    action_root = _digest("dated-action")
    evidence = _digest("dated-evidence")
    relation_reasons = {
        FinlandActualEnactedFixedDateClosureProposition.SOURCE_AVAILABILITY: (
            FinlandActualEnactedFixedDateClosureReason.SOURCE_AVAILABLE
        ),
        FinlandActualEnactedFixedDateClosureProposition.SOURCE_DOMAIN_ADMISSION: (
            FinlandActualEnactedFixedDateClosureReason.SOURCE_DOMAIN_ADMITTED
        ),
        FinlandActualEnactedFixedDateClosureProposition.OCCURRENCE_PROFILE_ADMISSION: (
            FinlandActualEnactedFixedDateClosureReason.OCCURRENCE_PROFILE_ADMITTED
        ),
        FinlandActualEnactedFixedDateClosureProposition.QUALIFICATION_DISPOSITION: (
            FinlandActualEnactedFixedDateClosureReason.QUALIFICATION_FIXED_DATE
        ),
        FinlandActualEnactedFixedDateClosureProposition.FIXED_AUTHORITY_COHERENCE: (
            FinlandActualEnactedFixedDateClosureReason.FIXED_AUTHORITY_COHERENT
        ),
        FinlandActualEnactedFixedDateClosureProposition.SUBJECT_AGREEMENT: (
            FinlandActualEnactedFixedDateClosureReason.SUBJECTS_AGREE
        ),
        FinlandActualEnactedFixedDateClosureProposition.SOURCE_USE_ROOT_AGREEMENT: (
            FinlandActualEnactedFixedDateClosureReason.SOURCE_EVIDENCE_AGREES
        ),
        FinlandActualEnactedFixedDateClosureProposition.LAW_WIDE_DATE_AGREEMENT: (
            FinlandActualEnactedFixedDateClosureReason.LAW_WIDE_FIXED_DATE_AGREES
        ),
        FinlandActualEnactedFixedDateClosureProposition.FACT_MULTIPLICITY_JOIN: (
            FinlandActualEnactedFixedDateClosureReason.FACT_EXACT
        ),
    }
    population_reasons = {
        FinlandActualEnactedFixedDateClosureProposition.W2A_CHECKED_BINDING: (
            FinlandActualEnactedFixedDateClosureReason.W2A_BINDING_CURRENT
        ),
        FinlandActualEnactedFixedDateClosureProposition.SELECTED_PLAN_PROFILE: (
            FinlandActualEnactedFixedDateClosureReason.PLAN_PROFILE_ADMITTED
        ),
        FinlandActualEnactedFixedDateClosureProposition.SELECTED_POLICY: (
            FinlandActualEnactedFixedDateClosureReason.POLICY_ADMITTED
        ),
        FinlandActualEnactedFixedDateClosureProposition.CLAIMED_FACT_POPULATION_ROOT: (
            FinlandActualEnactedFixedDateClosureReason.FACT_POPULATION_CURRENT
        ),
    }
    included = IncludedFixedDateOccurrence(
        occurrence_id=occurrence_id,
        replace_action_root=action_root,
        affecting_work_id="2026/1",
        affected_work_id=work_id,
        write_region=FinlandActualEnactedFixedDateWholeSectionWriteRegion(
            address=LegalAddress(path=(("section", "1"),)),
        ),
        source_member_order=0,
        source_use_evidence_root=evidence,
    )
    relation = FinlandActualEnactedFixedDateOccurrenceRelation.from_phase_a(
        terminal=included,
        observations=tuple(
            FinlandActualEnactedFixedDateClosureObservation(
                reason_code=reason,
                evidence_commitment_root=evidence,
            )
            for reason in relation_reasons.values()
        ),
    )
    closed = FinlandActualEnactedFixedDateClosedInput.from_phase_a(
        w2a_binding=plan_owner.FinlandActualEnactedFixedDateW2ABinding(
            checked_population_root=_digest("dated-w2a-checked"),
            successful_population_root=_digest("dated-w2a-successful"),
            account_root=_digest("dated-w2a-account"),
            input_member_total=1,
            positive_terminal_total=1,
            non_positive_terminal_total=0,
            upstream_residual_terminal_total=0,
        ),
        law_wide_effective_date="2026-03-01",
        fact_population_root=_digest("dated-facts"),
        population_observations=tuple(
            FinlandActualEnactedFixedDateClosureObservation(
                reason_code=reason,
                evidence_commitment_root=evidence,
            )
            for reason in population_reasons.values()
        ),
        relations=(relation,),
        input_crosswalk=(
            plan_owner.FinlandActualEnactedFixedDateInputCrosswalkRow(
                input_ref=occurrence_id,
                owner_kind=FinlandPlanInputOwnerKind.POSITIVE_OCCURRENCE,
                owner_ref=action_root,
                source_member_order=0,
            ),
        ),
        residuals=(),
    )
    produced = closed.produce()
    assert type(produced) is Produced
    member = produced.plan.members[0]
    programme = WholeWorkOriginalConsumption(
        status=WholeWorkOriginalConsumptionStatus.CONSUMED,
        work_id=work_id,
        full_work_claim=EnactmentGenesisFullWorkClaim.OBSERVATION_ONLY,
        sections=(
            ConsumedOriginalSection(
                revision_id="rev:dated",
                section_eid="sec_1",
                section_occurrence_id=occurrence_id,
                placement_parent_occurrence_id=None,
                family_id="plain",
                content_text="synthetic original section",
                contribution=None,
                content_root=_digest("dated-section"),
            ),
        ),
        withhold_reason=None,
    )
    landed = IRNode(kind=IRNodeKind.SECTION, label="1", text="original")
    committed = TimelineCommittedVersionInput(
        profile_id="synthetic.history",
        source_terminal_kind=TimelineHistoryInputSourceTerminalKind.REPLACE_SUCCESSOR_INPUT,
        input_unit_ref=occurrence_id,
        input_owner_ref=action_root,
        compiled_occurrence_root=occurrence_id,
        plan_value_root=produced.plan.plan_value_root,
        plan_member_ref=member.member_ref,
        checked_transition_outcome_root=_digest("dated-outcome"),
        transition_check_root=_digest("dated-check"),
        disposition_root=_digest("dated-disposition"),
        affecting_work_id=member.affecting_work_id,
        affected_work_id=member.affected_work_id,
        resolved_target_path=(("section", "1"),),
        transition_instant="2026-03-01",
        state_revision=0,
        source_member_order=0,
        landed_section=ImmutableIRStateSnapshot(exclusively_owned_root=landed),
        checked_postcondition_root=_digest("dated-after"),
        returned_afterstate_root=_digest("dated-after"),
    )
    rejected = TimelineRequiredEffectUnresolvedInput(
        profile_id="synthetic.history",
        source_terminal_kind=(
            TimelineHistoryInputSourceTerminalKind.REPLACE_ATTEMPT_REJECTED
        ),
        input_unit_ref=occurrence_id,
        input_owner_ref=action_root,
        source_member_order=0,
        affected_work_id=member.affected_work_id,
        affecting_work_id=member.affecting_work_id,
        compiled_occurrence_root=occurrence_id,
        plan_member_ref=member.member_ref,
        checked_transition_outcome_root=_digest("dated-negative-outcome"),
        outer_result_reason=None,
        upstream_unresolved_root=_digest("dated-unresolved"),
        scope=ExactInfluenceScope(
            write_region=(("section", "1"),),
            dependency_paths=(),
        ),
        activation=KnownEffectiveInstant(value="2026-03-01"),
        reason_codes=("rejected",),
    )

    def history_for(terminal, *, affecting_work_id: str, closure_root: str):
        roots = TimelineCheckedTransitionSourceAccountRoots(
            checked_input_account_root=_digest("dated-w2a"),
            checked_closure_root=closure_root,
            checked_plan_account_root=produced.account.account_root,
            plan_value_root=produced.plan.plan_value_root,
            checked_transition_root=None,
            checked_disposition_root=None,
        )
        return TimelineCheckedTransitionHistoryInputAccount.from_terminals(
            profile_id="synthetic.history",
            affecting_work_id=affecting_work_id,
            affected_work_id=member.affected_work_id,
            member_terminals=(terminal,),
            account_residual_terminals=(),
            source_account_roots=roots,
        )

    return (
        programme,
        produced,
        closed,
        committed,
        rejected,
        history_for,
        assemble_effective_time_programme_consumption,
    )


def test_programme_history_withholds_a_terminal_outside_the_plan_date() -> None:
    """A 2027-03-01 terminal does not join a plan effective 2026-03-01.

    The same present-but-unjoined withhold covers a different affecting work,
    checked-closure root, exact influence scope, or a substituted committed
    or benign target. The matching terminals still consume. The report names
    only the product's programme.
    """

    from lawvm.core.timeline_results import (
        ExactInfluenceScope,
        KnownEffectiveInstant,
        TimelineBenignNoWriteInput,
        TimelineHistoryInputSourceTerminalKind,
    )
    from lawvm.finland.effective_time_programme_consumption import (
        EffectiveTimeProgrammeStatus,
        EffectiveTimeProgrammeWithholdReason,
        OwnedHistorySelectionStatus,
        select_owned_history_point_in_time,
    )

    (
        programme,
        produced,
        closed,
        committed,
        rejected,
        history_for,
        assemble,
    ) = _included_programme_on_plan_date()
    assert produced.plan.waves[0].effective_dates == ("2026-03-01",)
    closure_root = produced.account.closed_input_root
    affecting = produced.plan.members[0].affecting_work_id

    def attach(terminal, **kwargs):
        return assemble(
            programme=programme,
            plan_result=produced,
            history_account=history_for(
                terminal,
                affecting_work_id=kwargs.get("affecting_work_id", affecting),
                closure_root=kwargs.get("closure_root", closure_root),
            ),
        )

    consumed = attach(committed)
    assert consumed is not None
    assert consumed.status is EffectiveTimeProgrammeStatus.CONSUMED
    assert consumed.withhold_reason is None
    assert consumed.history_projection is not None
    assert consumed.history_projection.claims_negative_occupancy is False
    selected = select_owned_history_point_in_time(
        consumed,
        as_of="2026-03-01",
        occurrence_id=committed.compiled_occurrence_root,
    )
    assert selected.status is OwnedHistorySelectionStatus.TRANSITION_SUCCESSOR
    assert selected.claims_negative_occupancy is False
    late = dataclasses.replace(committed, transition_instant="2027-03-01")
    withheld = attach(late)
    assert withheld is not None
    assert withheld.status is EffectiveTimeProgrammeStatus.WITHHELD
    assert withheld.withhold_reason is (
        EffectiveTimeProgrammeWithholdReason.MISSING_HISTORY
    )
    assert withheld.history_projection is None
    foreign_subject = dataclasses.replace(committed, affecting_work_id="2025/2")
    foreign_subject_result = attach(foreign_subject, affecting_work_id="2025/2")
    assert foreign_subject_result is not None
    assert foreign_subject_result.withhold_reason is (
        EffectiveTimeProgrammeWithholdReason.MISSING_HISTORY
    )
    foreign_closure = attach(committed, closure_root=_digest("other-closure"))
    assert foreign_closure is not None
    assert foreign_closure.withhold_reason is (
        EffectiveTimeProgrammeWithholdReason.MISSING_HISTORY
    )
    assert foreign_closure.history_projection is None
    matching_scope = attach(rejected)
    assert matching_scope is not None
    assert matching_scope.status is EffectiveTimeProgrammeStatus.CONSUMED
    foreign_scope = dataclasses.replace(
        rejected,
        scope=ExactInfluenceScope(
            write_region=(("section", "9"),),
            dependency_paths=(),
        ),
        activation=KnownEffectiveInstant(value="2026-03-01"),
    )
    foreign_scope_result = attach(foreign_scope)
    assert foreign_scope_result is not None
    assert foreign_scope_result.withhold_reason is (
        EffectiveTimeProgrammeWithholdReason.MISSING_HISTORY
    )
    assert foreign_scope_result.history_projection is None
    benign = TimelineBenignNoWriteInput(
        profile_id=committed.profile_id,
        source_terminal_kind=(
            TimelineHistoryInputSourceTerminalKind.REPLACE_BENIGN_HEAD_PRESERVED
        ),
        input_unit_ref=committed.input_unit_ref,
        input_owner_ref=committed.input_owner_ref,
        compiled_occurrence_root=committed.compiled_occurrence_root,
        plan_value_root=committed.plan_value_root,
        plan_member_ref=committed.plan_member_ref,
        checked_transition_outcome_root=committed.checked_transition_outcome_root,
        transition_check_root=committed.transition_check_root,
        disposition_root=committed.disposition_root,
        idempotence_account_root=_digest("dated-idempotence"),
        affecting_work_id=committed.affecting_work_id,
        affected_work_id=committed.affected_work_id,
        resolved_target_path=committed.resolved_target_path,
        transition_instant=committed.transition_instant,
        state_revision=committed.state_revision,
        source_member_order=committed.source_member_order,
    )
    matching_benign = attach(benign)
    assert matching_benign is not None
    assert matching_benign.status is EffectiveTimeProgrammeStatus.CONSUMED
    assert matching_benign.history_projection is not None
    substituted_committed = dataclasses.replace(
        committed,
        resolved_target_path=(("chapter", "1"), ("section", "1")),
    )
    substituted_committed_result = attach(substituted_committed)
    assert substituted_committed_result is not None
    assert substituted_committed_result.withhold_reason is (
        EffectiveTimeProgrammeWithholdReason.MISSING_HISTORY
    )
    assert substituted_committed_result.history_projection is None
    substituted_benign = dataclasses.replace(
        benign,
        resolved_target_path=(("section", "9"),),
    )
    substituted_benign_result = attach(substituted_benign)
    assert substituted_benign_result is not None
    assert substituted_benign_result.withhold_reason is (
        EffectiveTimeProgrammeWithholdReason.MISSING_HISTORY
    )
    assert substituted_benign_result.history_projection is None
    agreement = verify_finland_actual_enacted_fixed_date_plan(
        closed_input=closed,
        product=produced,
    )
    assert type(agreement) is FinlandActualEnactedFixedDatePlanVerificationAgreement
    unbound = FinlandCheckedActualEnactedFixedDatePlan(
        closed_input=closed,
        product=produced,
        agreement=agreement,
    )
    assert unbound.programme_consumption is None
    bound_product = dataclasses.replace(produced, programme_consumption=consumed)
    bound_agreement = verify_finland_actual_enacted_fixed_date_plan(
        closed_input=closed,
        product=bound_product,
    )
    assert type(bound_agreement) is FinlandActualEnactedFixedDatePlanVerificationAgreement
    bound = FinlandCheckedActualEnactedFixedDatePlan(
        closed_input=closed,
        product=bound_product,
        agreement=bound_agreement,
        programme_consumption=consumed,
    )
    assert bound.programme_consumption is bound_product.programme_consumption
    twin = attach(committed)
    assert twin is not consumed
    with pytest.raises(ValueError, match="does not join the product programme"):
        FinlandCheckedActualEnactedFixedDatePlan(
            closed_input=closed,
            product=bound_product,
            agreement=bound_agreement,
            programme_consumption=twin,
        )
    with pytest.raises(ValueError, match="does not join the product programme"):
        FinlandCheckedActualEnactedFixedDatePlan(
            closed_input=closed,
            product=produced,
            agreement=agreement,
            programme_consumption=consumed,
        )


def test_phase_b_wall_negative_meta_test_rejects_unregistered_rich_helper() -> None:
    fixture = """
# _FIXED_DATE_PHASE_B_SENTINEL
class FinlandActualEnactedFixedDateClosedInput:
    def plan(self) -> None: ...
def produce_finland_actual_enacted_fixed_date_plan(value: FinlandActualEnactedFixedDateClosedInput) -> None:
    value.plan()
def unregistered(value: RichInput) -> None:
    value.read()
"""
    with pytest.raises(AssertionError, match="annotation"):
        _assert_phase_b_structure(fixture)
    tree = ast.parse(fixture)
    helper = next(node for node in tree.body if isinstance(node, ast.FunctionDef) and node.name == "unregistered")
    annotation = helper.args.args[0].annotation
    assert isinstance(annotation, ast.Name) and annotation.id == "RichInput"


def test_phase_b_wall_negative_meta_test_rejects_nested_rich_helper() -> None:
    fixture = """
# _FIXED_DATE_PHASE_B_SENTINEL
class FinlandActualEnactedFixedDateClosedInput:
    def plan(self) -> None: ...
def produce_finland_actual_enacted_fixed_date_plan(value: FinlandActualEnactedFixedDateClosedInput) -> None:
    def nested(value: RichInput) -> None:
        value.read()
    value.plan()
"""
    with pytest.raises(AssertionError, match="annotation"):
        _assert_phase_b_structure(fixture)


def test_phase_b_wall_negative_meta_test_rejects_phase_a_call() -> None:
    fixture = """
# _FIXED_DATE_PHASE_A_SENTINEL
def _decide_policy(value: object) -> None: ...
# _FIXED_DATE_PHASE_B_SENTINEL
class FinlandActualEnactedFixedDateClosedInput:
    def plan(self) -> None: ...
def produce_finland_actual_enacted_fixed_date_plan(value: FinlandActualEnactedFixedDateClosedInput) -> None:
    _decide_policy(value)
"""
    with pytest.raises(AssertionError, match="phase-A"):
        _assert_phase_b_structure(fixture)


def test_phase_b_wall_rejects_a_phase_a_callable_alias() -> None:
    fixture = """
# _FIXED_DATE_PHASE_A_SENTINEL
def _decide_policy(value: object) -> None: ...
# _FIXED_DATE_PHASE_B_SENTINEL
class FinlandActualEnactedFixedDateClosedInput:
    def plan(self) -> None: ...
def produce_finland_actual_enacted_fixed_date_plan(value: FinlandActualEnactedFixedDateClosedInput) -> None:
    helper = _decide_policy
    helper(value)
"""
    with pytest.raises(AssertionError, match="phase-A"):
        _assert_phase_b_structure(fixture)


def test_phase_b_wall_rejects_an_unannotated_nested_callable() -> None:
    fixture = """
# _FIXED_DATE_PHASE_B_SENTINEL
class FinlandActualEnactedFixedDateClosedInput:
    def plan(self) -> None: ...
def produce_finland_actual_enacted_fixed_date_plan(value: FinlandActualEnactedFixedDateClosedInput) -> None:
    def nested(value):
        value.read()
    value.plan()
"""
    with pytest.raises(AssertionError, match="incomplete"):
        _assert_phase_b_structure(fixture)


def test_phase_b_wall_negative_meta_test_rejects_unannotated_static_method() -> None:
    source = Path(plan_owner.__file__).read_text()
    static_probe = source.replace(
        "    def assert_integrity(self) -> None:",
        "    @staticmethod\n"
        "    def review_probe(unannotated) -> None:\n"
        "        pass\n\n"
        "    def assert_integrity(self) -> None:",
    )
    with pytest.raises(AssertionError, match="incomplete"):
        _assert_phase_b_structure(static_probe)


def test_phase_b_wall_negative_meta_test_rejects_module_level_compound_callable() -> None:
    source = Path(plan_owner.__file__).read_text()
    conditional_probe = source + (
        "\nif False:\n"
        "    def review_probe(value: SourceWitnessRecord) -> None:\n"
        "        pass\n"
    )
    with pytest.raises(AssertionError, match="module-level compound"):
        _assert_phase_b_structure(conditional_probe)


def test_planner_vocabulary_uses_ordinary_enum() -> None:
    vocabularies = [
        value
        for _, value in inspect.getmembers(plan_owner, inspect.isclass)
        if value.__module__ == plan_owner.__name__ and issubclass(value, Enum)
    ]
    assert vocabularies
    assert all(not issubclass(vocabulary, str) for vocabulary in vocabularies)


def test_planner_source_has_required_deletion_pins() -> None:
    source = inspect.getsource(plan_owner)
    for forbidden in (
        "StrEnum",
        "cast(",
        "typing.cast",
        "verify_finland_compiled_exact_section_replace",
        "recompute_leaf_hash",
        "recompute_residuals",
        "recompute_id",
        "restore_plan_input",
        "SameDate",
        "Withheld",
        "TemporalStandaloneEvent",
        "temporal_authority:",
        "_CLOSURE_PHASE_B_HELPERS",
    ):
        assert forbidden not in source
    parsed = ast.parse(source)
    for function in (node for node in ast.walk(parsed) if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef))):
        object_setattr_calls = [
            node
            for node in ast.walk(function)
            if isinstance(node, ast.Call)
            and isinstance(node.func, ast.Attribute)
            and isinstance(node.func.value, ast.Name)
            and node.func.value.id == "object"
            and node.func.attr == "__setattr__"
        ]
        if object_setattr_calls:
            assert function.name == "__post_init__"


def test_empty_plan_roots_are_stable_across_three_hash_seeds() -> None:
    script = """
from lawvm.finland.actual_enacted_fixed_date_plan import (
    FINLAND_ACTUAL_ENACTED_FIXED_DATE_PLAN_PROFILE,
    FinlandActualEnactedFixedDateFactPopulation,
    FinlandActualEnactedFixedDatePlanInput,
    close_finland_actual_enacted_fixed_date_plan_input,
    produce_finland_actual_enacted_fixed_date_plan,
)
from lawvm.finland.compiled_exact_section_replace import adapt_finland_amendment_member_effect_population
from lawvm.finland.compiled_exact_section_replace_verification import verify_finland_compiled_exact_section_replace
from lawvm.finland.process_result_builder import FinlandCheckedCompiledExactSectionReplace
from tests.test_fi_compiled_exact_section_replace import _all_unavailable_population
p = _all_unavailable_population()
a = adapt_finland_amendment_member_effect_population(checked_population=p)
v = verify_finland_compiled_exact_section_replace(checked_population=p, product=a)
c = FinlandCheckedCompiledExactSectionReplace(account=a, agreement=v)
i = FinlandActualEnactedFixedDatePlanInput(
    checked_handoff=c,
    date_facts=FinlandActualEnactedFixedDateFactPopulation.from_facts(()),
    profile=FINLAND_ACTUAL_ENACTED_FIXED_DATE_PLAN_PROFILE,
)
r = produce_finland_actual_enacted_fixed_date_plan(close_finland_actual_enacted_fixed_date_plan_input(i))
print(r.plan.plan_value_root, r.account.closed_input_root, r.account.account_root)
"""
    outputs = []
    for seed in ("1", "17", "101"):
        environment = os.environ.copy()
        environment["PYTHONHASHSEED"] = seed
        completed = subprocess.run(
            [sys.executable, "-c", script],
            cwd=Path(__file__).parents[1],
            env=environment,
            check=True,
            capture_output=True,
            text=True,
        )
        outputs.append(completed.stdout.strip())
    assert len(set(outputs)) == 1


def test_duplicate_fact_permutations_are_stable_across_three_hash_seeds() -> None:
    script = """
import dataclasses
from lawvm.finland.actual_enacted_fixed_date_plan import (
    FinlandActualEnactedFixedDateFactPopulation,
    FixedEntryIntoForceQualification,
    FixedEntryIntoForceQualificationStatus,
    PlanUnavailable,
    close_finland_actual_enacted_fixed_date_plan_input,
    produce_finland_actual_enacted_fixed_date_plan,
)
from tests.test_fi_actual_enacted_fixed_date_plan import _real_input
from tests.test_fi_compiled_exact_section_replace import _request
i = _real_input(amendment_id="2026/87", parent_id="2023/127", request=_request())
qualified = i.date_facts.facts[0]
unresolved = dataclasses.replace(qualified, qualification=FixedEntryIntoForceQualification(
    qualification_status=FixedEntryIntoForceQualificationStatus.UNRESOLVED,
    reason_code="fi_entry_into_force_act_ambiguous",
))
second = i.date_facts.facts[1]
populations = (
    FinlandActualEnactedFixedDateFactPopulation.from_facts((qualified, unresolved, second)),
    FinlandActualEnactedFixedDateFactPopulation.from_facts((unresolved, qualified, second)),
)
closed = tuple(close_finland_actual_enacted_fixed_date_plan_input(dataclasses.replace(i, date_facts=p)) for p in populations)
results = tuple(produce_finland_actual_enacted_fixed_date_plan(item) for item in closed)
assert closed[0].closed_input_root == closed[1].closed_input_root
assert type(results[0]) is PlanUnavailable and type(results[1]) is PlanUnavailable
assert results[0].account.account_root == results[1].account.account_root
print(closed[0].closed_input_root, results[0].account.account_root)
"""
    outputs = []
    for seed in ("1", "17", "101"):
        environment = os.environ.copy()
        environment["PYTHONHASHSEED"] = seed
        completed = subprocess.run(
            [sys.executable, "-c", script],
            cwd=Path(__file__).parents[1],
            env=environment,
            check=True,
            capture_output=True,
            text=True,
        )
        outputs.append(completed.stdout.strip())
    assert len(set(outputs)) == 1


def test_source_owned_closure_projects_retained_date_without_flipping_not_computed() -> None:
    """Copy an archive source-owned closure onto the fixed-date plan consumption.

    Exact-source qualification for archive 2023/127: the composition owner
    retains 2023-01-31, and ``produce_finland_actual_enacted_fixed_date_plan``
    copies that date and the represented conditions. The date is not the
    plan effective date. ``NOT_COMPUTED`` stays the only programme status.
    A missing closure does not withhold history. Abridged 1990/1295 contributes
    no date, no represented condition, no grouping fact, no residual, and no
    furniture fact. A dropped retained date, or a closure marked as an
    effective state, is refused. The closure is not hashed into the
    closed-input root.

    ``compose_owned_whole_work_original`` on the same archive keeps that
    admitted date while ``expiry_strategy_plan_validity_sec_1`` stays on the
    source-construction account. The closure is not closed and is not an
    effective state. It copies the operative domain conditions with no
    calendar date, the four retained grouping classifications as grouping
    facts with no calendar date, the named residuals that account already
    keeps, and the furniture classifications that account already keeps.
    A residual is not a calendar date, a commencement, an effective
    state, or a proved vacancy. A furniture fact has no calendar date.
    Signing is issuance, not commencement, and 2023-01-26 is not a fixed
    date. ``grouping_disposition`` stays ``missing_semantics``. A grouping
    row that account already has, once its witness is removed, withholds
    the closure, including the date. A residual row that account already
    has, once its residual root is removed, withholds the closure, including
    the date. A furniture row that account already has, once its witness is
    removed, withholds the closure, including the date. Grouping facts,
    named residuals, and furniture facts are not hashed into the
    closed-input, plan, or account roots. Both plan receipts take that same
    closure object. The composition stores that projecting account. Dropping
    ``expiry_strategy_plan_validity_sec_1`` from only that stored account
    leaves the closure unchanged and is refused. Dropping that residual from
    both the closure and the stored account still agrees with the account
    projector. The date reread does not read it. A checked rebind of this
    compose request still requires the closure to name it, and that drop is
    refused. That same rebind also recomputes the sentence-3 supersession.
    The record stays on the composition as an observation. Its superseded
    residual is the residual that remains on the closure and on the
    account. The observation does not close the programme, remove the
    residual, or enter a composition, claim, check, or plan root.
    ``compose_owned_whole_work_original`` carries that same observation
    onto the receipt. The plan receipt passes it, and the closure
    projection copies it. The copy is not the composition record. It is
    not a date, commencement, or effective state. A missing observation
    is not a proved vacancy. Abridged 1990/1295 contributes no observation.
    ``close_source_owned_programme``
    still returns that same closure. Forging one operative classification onto
    both that closure and the stored dispositions still agrees with the account
    projector. The source reread refuses that classification. Forging one other
    calendar date onto both that closure's fixed date and the stored account's
    admitted occurrence still agrees with the account projector. The source
    reread refuses that date. The signing line is not the fixed date.
    """

    from lawvm.finland.effective_time_programme_consumption import (
        EffectiveTimeProgrammeStatus,
        SourceOwnedClosureProjection,
    )
    from lawvm.finland.enactment_genesis import compute_finland_body_fragment_composition
    from lawvm.finland.enactment_genesis.whole_work_original_consumption import (
        WholeWorkOriginalConsumptionStatus,
    )
    from tests.test_fi_enactment_genesis_witnesses import (
        _bss_and_bytes_for_work,
        _genesis_for_produced_bss,
    )
    from tests.test_fi_parser_denominator_eligibility import _farchive_available

    if not _farchive_available():
        pytest.skip("data/finlex.farchive not present; skipping source-owned closure projection")

    bss, payload, revision_id = _bss_and_bytes_for_work("2023/127")
    request, genesis = _genesis_for_produced_bss(bss, payload, revision_id)
    composition = compute_finland_body_fragment_composition(
        request, observation_genesis=genesis
    )
    received = composition.whole_work_original
    closure = composition.source_owned_closure
    assert received.status is WholeWorkOriginalConsumptionStatus.CONSUMED
    assert closure.closed is True
    assert closure.claims_effective_state is False
    assert closure.value_query_withheld is True
    assert [(row.section_eid, row.calendar_date) for row in closure.fixed_dates] == [
        ("sec_9", "2023-01-31")
    ]
    assert closure.represented_conditions
    assert all(row.calendar_date is None for row in closure.represented_conditions)
    assert closure.grouping_facts == ()
    assert closure.named_residuals == ()
    assert closure.furniture_facts == ()

    (
        _synthetic,
        produced,
        closed,
        committed,
        _rejected,
        history_for,
        _assemble,
    ) = _included_programme_on_plan_date(work_id=received.work_id)
    history = history_for(
        committed,
        affecting_work_id=committed.affecting_work_id,
        closure_root=produced.account.closed_input_root,
    )
    missing = produce_finland_actual_enacted_fixed_date_plan(
        closed,
        whole_work_programme=FinlandActualEnactedFixedDateProgrammeReceipt(
            programme=received,
            history_account=history,
        ),
    )
    assert type(missing) is Produced
    assert missing.programme_consumption is not None
    assert missing.programme_consumption.status is EffectiveTimeProgrammeStatus.CONSUMED
    assert missing.programme_consumption.source_owned_closure_projection is None
    assert missing.programme_consumption.history_projection is not None
    assert missing.programme_consumption.source_owned_closure_projection is not (
        missing.programme_consumption.history_projection
    )

    projected_result = produce_finland_actual_enacted_fixed_date_plan(
        closed,
        whole_work_programme=FinlandActualEnactedFixedDateProgrammeReceipt(
            programme=received,
            history_account=history,
            source_owned_closure=closure,
        ),
    )
    assert type(projected_result) is Produced
    assert projected_result.account.closed_input_root == closed.closed_input_root
    assert projected_result.account.closed_input_root == missing.account.closed_input_root
    assert projected_result.account.account_root == missing.account.account_root
    assert projected_result.plan.plan_value_root == missing.plan.plan_value_root
    assert tuple(member.name for member in FinlandPlanComputationStatus) == ("NOT_COMPUTED",)
    assert projected_result.account.whole_work_programme is FinlandPlanComputationStatus.NOT_COMPUTED
    assert projected_result.account.base_origin is FinlandPlanComputationStatus.NOT_COMPUTED
    assert closed.whole_work_programme is FinlandPlanComputationStatus.NOT_COMPUTED
    assert closed.base_origin is FinlandPlanComputationStatus.NOT_COMPUTED
    assert projected_result.plan.waves[0].effective_dates == ("2026-03-01",)
    assert "2023-01-31" not in projected_result.plan.waves[0].effective_dates
    consumption = projected_result.programme_consumption
    assert consumption is not None
    assert consumption.status is EffectiveTimeProgrammeStatus.CONSUMED
    assert consumption.history_projection is not None
    assert consumption.history_projection.whole_work_programme is FinlandPlanComputationStatus.NOT_COMPUTED
    assert consumption.history_projection.base_origin is FinlandPlanComputationStatus.NOT_COMPUTED
    assert (
        consumption.history_projection.projection_root
        == missing.programme_consumption.history_projection.projection_root
    )
    projection = consumption.source_owned_closure_projection
    assert type(projection) is SourceOwnedClosureProjection
    assert projection.closed is True
    assert projection.claims_effective_state is False
    assert projection.claims_commencement is False
    assert projection.claims_legal_state is False
    assert projection.proved_vacancy is False
    assert projection.sentence3_supersession_observation is None
    assert [(row.section_eid, row.calendar_date) for row in projection.fixed_dates] == [
        ("sec_9", "2023-01-31")
    ]
    assert all(
        copied is not original
        for copied, original in zip(projection.fixed_dates, closure.fixed_dates, strict=True)
    )
    assert [
        (row.section_eid, row.retained_classification, row.evidence_root, row.calendar_date)
        for row in projection.represented_conditions
    ] == [
        (row.section_eid, row.retained_classification, row.evidence_root, None)
        for row in closure.represented_conditions
    ]
    assert all(
        copied is not original
        for copied, original in zip(
            projection.represented_conditions,
            closure.represented_conditions,
            strict=True,
        )
    )
    assert projection.grouping_facts == ()
    assert projection.named_residuals == ()
    assert projection.furniture_facts == ()

    abridged_bss, abridged_payload, abridged_revision = _bss_and_bytes_for_work("1990/1295")
    abridged_request, abridged_genesis = _genesis_for_produced_bss(
        abridged_bss, abridged_payload, abridged_revision
    )
    abridged_composition = compute_finland_body_fragment_composition(
        abridged_request, observation_genesis=abridged_genesis
    )
    abridged_closure = abridged_composition.source_owned_closure
    assert abridged_composition.sentence3_supersession_observation is None
    assert abridged_closure.closed is False
    assert abridged_closure.fixed_dates == ()
    assert abridged_closure.represented_conditions == ()
    assert abridged_closure.grouping_facts == ()
    assert abridged_closure.named_residuals == ()
    assert abridged_closure.furniture_facts == ()
    abridged_result = produce_finland_actual_enacted_fixed_date_plan(
        closed,
        whole_work_programme=FinlandActualEnactedFixedDateProgrammeReceipt(
            programme=received,
            history_account=history,
            source_owned_closure=abridged_closure,
        ),
    )
    assert type(abridged_result) is Produced
    assert abridged_result.account.whole_work_programme is FinlandPlanComputationStatus.NOT_COMPUTED
    assert abridged_result.account.closed_input_root == closed.closed_input_root
    abridged_consumption = abridged_result.programme_consumption
    assert abridged_consumption is not None
    assert abridged_consumption.status is EffectiveTimeProgrammeStatus.CONSUMED
    assert abridged_consumption.history_projection is not None
    abridged_projection = abridged_consumption.source_owned_closure_projection
    assert type(abridged_projection) is SourceOwnedClosureProjection
    assert abridged_projection.closed is False
    assert abridged_projection.fixed_dates == ()
    assert abridged_projection.represented_conditions == ()
    assert abridged_projection.grouping_facts == ()
    assert abridged_projection.named_residuals == ()
    assert abridged_projection.furniture_facts == ()
    assert abridged_projection.proved_vacancy is False
    assert abridged_projection.claims_effective_state is False
    assert abridged_projection.sentence3_supersession_observation is None

    dropped = copy.deepcopy(closure)
    object.__setattr__(dropped.fixed_dates[0], "calendar_date", None)
    with pytest.raises(ValueError, match="retained date"):
        produce_finland_actual_enacted_fixed_date_plan(
            closed,
            whole_work_programme=FinlandActualEnactedFixedDateProgrammeReceipt(
                programme=received,
                history_account=history,
                source_owned_closure=dropped,
            ),
        )
    forged = copy.deepcopy(closure)
    object.__setattr__(forged, "claims_effective_state", True)
    with pytest.raises(ValueError, match="effective state"):
        produce_finland_actual_enacted_fixed_date_plan(
            closed,
            whole_work_programme=FinlandActualEnactedFixedDateProgrammeReceipt(
                programme=received,
                history_account=history,
                source_owned_closure=forged,
            ),
        )
    assert closed.whole_work_programme is FinlandPlanComputationStatus.NOT_COMPUTED
    assert closed.base_origin is FinlandPlanComputationStatus.NOT_COMPUTED

    import lawvm.finland.enactment_genesis.body_fragment_composition as body_mod
    import lawvm.finland.enactment_genesis.fragment_programme_claims as claims
    from lawvm.finland.corpus import get_corpus
    from lawvm.finland.enactment_genesis import (
        FragmentCompositionCheckViolation,
        check_finland_body_fragment_composition,
    )
    from lawvm.finland.enactment_genesis.body_fragment_composition import (
        SourceOwnedFurnitureFact,
        SourceOwnedGroupingFact,
        SourceOwnedNamedResidual,
        _source_owned_classification_reread_disagrees,
        _source_owned_expiry_residual_reread_disagrees,
        _stored_source_construction_account_disagrees,
        _withheld_source_owned_closure,
        close_source_owned_programme,
    )
    from lawvm.finland.enactment_genesis.fragment_programme_claims import (
        RESIDUAL_EXPIRY_STRATEGY_PLAN_VALIDITY_SEC_1,
        OccurrenceDisposition,
        SpanSupersessionRecord,
    )
    from lawvm.finland.regulated_action_validity import RETAINED_REGULATED_ACTION_CONDITION
    from lawvm.finland.enactment_genesis.furniture_source_construction import (
        DOCUMENT_NUMBER_RETAINED,
        DOCUMENT_YEAR_RETAINED,
        FORMULA_RETAINED,
        FPCP_DOCUMENT_IDENTITY_NO_TG_RELATION_V1,
        FPCP_ENACTING_AUTHORITY_NO_TG_RELATION_V1,
        FPCP_SIGNING_ISSUANCE_NO_TG_RELATION_V1,
        SIGNING_RETAINED,
    )
    from lawvm.finland.enactment_genesis.operative_source_construction import (
        SEC2_EID,
        SEC2_GROUPING_RETAINED,
        SEC2_TEMPORAL_RETAINED,
        SEC3_EID,
        SEC3_GROUPING_RETAINED,
        SEC3_TEMPORAL_RETAINED,
        SEC4_EID,
        SEC4_GROUPING_RETAINED,
        SEC4_TEMPORAL_RETAINED,
        SEC8_EID,
        SEC8_GROUPING_RETAINED,
        SEC8_TEMPORAL_RETAINED,
    )
    from lawvm.finland.enactment_genesis.whole_work_original_consumption import (
        compose_owned_whole_work_original,
    )
    from lawvm.finland.original_enactment_source_completeness import (
        fi_original_enactment_source_w3a_primary_v0,
        original_enactment_universe,
    )
    from lawvm.finland.process_pipeline import (
        _build_checked_fixed_date_plan,
        _build_checked_transition_history_process_evidence,
    )

    archive_payload = get_corpus().read_source("2023/127")
    assert archive_payload is not None
    source_accounts: list[object] = []
    compositions: list[object] = []
    real_claims = claims.compute_fragment_programme_claims
    real_compose_compute = body_mod.compute_finland_body_fragment_composition

    def _record_claims(*args, **kwargs):
        result = real_claims(*args, **kwargs)
        if (
            result.account.profile_id
            == claims.FI_FRAGMENT_PROGRAMME_CLAIM_POPULATION_V1_SPAN_TABLE_LIST_SOURCE_CONSTRUCTION_V2
        ):
            source_accounts.append(result.account)
        return result

    def _record_composition(*args, **kwargs):
        result = real_compose_compute(*args, **kwargs)
        compositions.append(result)
        return result

    claims.compute_fragment_programme_claims = _record_claims
    body_mod.compute_finland_body_fragment_composition = _record_composition
    try:
        composed = compose_owned_whole_work_original(
            work_id="2023/127",
            payload=archive_payload,
            source_universe=original_enactment_universe(
                fi_original_enactment_source_w3a_primary_v0()
            ),
        )
    finally:
        claims.compute_fragment_programme_claims = real_claims
        body_mod.compute_finland_body_fragment_composition = real_compose_compute

    composed_closure = composed.source_owned_closure
    assert composed_closure is not None
    assert composed_closure.closed is False
    assert composed_closure.claims_effective_state is False
    assert composed_closure.value_query_withheld is True
    assert composed_closure.grouping_disposition == "missing_semantics"
    assert composed_closure.grouping_evidence_root is None
    assert composed_closure.owner_profile_id is None
    assert composed_closure.owner_account_root is None
    assert [
        (row.section_eid, row.retained_classification, row.calendar_date)
        for row in composed_closure.represented_conditions
    ] == [
        ("sec_1", RETAINED_REGULATED_ACTION_CONDITION, None),
        ("sec_2", SEC2_TEMPORAL_RETAINED, None),
        ("sec_3", SEC3_TEMPORAL_RETAINED, None),
        ("sec_4", SEC4_TEMPORAL_RETAINED, None),
        ("sec_8", SEC8_TEMPORAL_RETAINED, None),
    ]
    assert [
        (row.section_eid, row.retained_classification)
        for row in composed_closure.grouping_facts
    ] == [
        ("sec_2", SEC2_GROUPING_RETAINED),
        ("sec_3", SEC3_GROUPING_RETAINED),
        ("sec_4", SEC4_GROUPING_RETAINED),
        ("sec_8", SEC8_GROUPING_RETAINED),
    ]
    assert all(type(row) is SourceOwnedGroupingFact for row in composed_closure.grouping_facts)
    assert all(row.evidence_root for row in composed_closure.grouping_facts)
    assert all(row.claims_effective_state is False for row in composed_closure.grouping_facts)
    assert all(row.claims_commencement is False for row in composed_closure.grouping_facts)
    assert "calendar_date" not in SourceOwnedGroupingFact.__dataclass_fields__
    assert {
        row.retained_classification for row in composed_closure.grouping_facts
    }.isdisjoint(
        {row.retained_classification for row in composed_closure.represented_conditions}
    )
    assert [
        (row.section_eid, row.calendar_date) for row in composed_closure.fixed_dates
    ] == [("sec_9", "2023-01-31")]
    operative_kept = {
        SEC2_EID: {SEC2_TEMPORAL_RETAINED, SEC2_GROUPING_RETAINED},
        SEC3_EID: {SEC3_TEMPORAL_RETAINED, SEC3_GROUPING_RETAINED},
        SEC4_EID: {SEC4_TEMPORAL_RETAINED, SEC4_GROUPING_RETAINED},
        SEC8_EID: {SEC8_TEMPORAL_RETAINED, SEC8_GROUPING_RETAINED},
    }
    furniture_kept = {
        DOCUMENT_YEAR_RETAINED,
        DOCUMENT_NUMBER_RETAINED,
        SIGNING_RETAINED,
        FORMULA_RETAINED,
    }
    assert source_accounts
    for account in source_accounts:
        atoms = {atom.atom_id: atom for atom in account.coverage_atoms}
        kept: dict[str, set[str]] = {}
        for row in account.atom_dispositions:
            atom = atoms.get(row.atom_id)
            if atom is None or atom.section_eid not in operative_kept:
                continue
            if row.retained_classification is None:
                continue
            kept.setdefault(atom.section_eid, set()).add(row.retained_classification)
        assert operative_kept.keys() <= kept.keys()
        assert all(operative_kept[eid] <= kept[eid] for eid in operative_kept)
        assert furniture_kept <= {
            row.retained_classification
            for row in account.atom_dispositions
            if row.retained_classification in furniture_kept
        }
    assert furniture_kept.isdisjoint(
        {
            row.retained_classification
            for row in composed_closure.represented_conditions
        }
        | {row.retained_classification for row in composed_closure.grouping_facts}
    )
    rule_by_retained = {
        DOCUMENT_YEAR_RETAINED: FPCP_DOCUMENT_IDENTITY_NO_TG_RELATION_V1,
        DOCUMENT_NUMBER_RETAINED: FPCP_DOCUMENT_IDENTITY_NO_TG_RELATION_V1,
        SIGNING_RETAINED: FPCP_SIGNING_ISSUANCE_NO_TG_RELATION_V1,
        FORMULA_RETAINED: FPCP_ENACTING_AUTHORITY_NO_TG_RELATION_V1,
    }
    assert {
        row.retained_classification for row in composed_closure.furniture_facts
    } == furniture_kept
    assert all(type(row) is SourceOwnedFurnitureFact for row in composed_closure.furniture_facts)
    assert all(row.evidence_root for row in composed_closure.furniture_facts)
    assert all(row.claims_effective_state is False for row in composed_closure.furniture_facts)
    assert all(row.claims_commencement is False for row in composed_closure.furniture_facts)
    assert "calendar_date" not in SourceOwnedFurnitureFact.__dataclass_fields__
    assert {field.name for field in dataclasses.fields(SourceOwnedFurnitureFact)} == {
        "evidence_root",
        "section_eid",
        "retained_classification",
    }
    assert any(
        row.retained_classification == SIGNING_RETAINED
        for row in composed_closure.furniture_facts
    )
    assert all(
        "2023-01-26" not in row.retained_classification
        for row in composed_closure.furniture_facts
    )
    assert "2023-01-26" not in {
        row.calendar_date for row in composed_closure.fixed_dates
    }
    assert furniture_kept.isdisjoint(
        {row.residual_id for row in composed_closure.named_residuals}
    )
    for account in source_accounts:
        account_atoms = {atom.atom_id: atom for atom in account.coverage_atoms}
        expected_furniture = []
        for row in account.atom_dispositions:
            classification = row.retained_classification
            if classification not in rule_by_retained:
                continue
            if row.irrelevance_rule_id != rule_by_retained[classification]:
                continue
            atom = account_atoms.get(row.atom_id)
            assert atom is not None and row.witness_root
            expected_furniture.append(
                (atom.section_eid, classification, row.witness_root)
            )
        assert [
            (row.section_eid, row.retained_classification, row.evidence_root)
            for row in composed_closure.furniture_facts
        ] == expected_furniture
    assert all(
        RESIDUAL_EXPIRY_STRATEGY_PLAN_VALIDITY_SEC_1
        in {row.residual_id for row in account.named_residuals}
        for account in source_accounts
    )
    closure_residuals = [
        (row.residual_id, row.locus_section_eid, row.residual_root)
        for row in composed_closure.named_residuals
    ]
    assert closure_residuals
    assert all(type(row) is SourceOwnedNamedResidual for row in composed_closure.named_residuals)
    assert all(row.residual_root for row in composed_closure.named_residuals)
    assert all(row.claims_effective_state is False for row in composed_closure.named_residuals)
    assert all(row.claims_commencement is False for row in composed_closure.named_residuals)
    assert all(row.proved_vacancy is False for row in composed_closure.named_residuals)
    assert "calendar_date" not in SourceOwnedNamedResidual.__dataclass_fields__
    assert {field.name for field in dataclasses.fields(SourceOwnedNamedResidual)} == {
        "residual_id",
        "locus_section_eid",
        "residual_root",
    }
    assert {
        row.residual_id for row in composed_closure.named_residuals
    }.isdisjoint(
        {row.calendar_date for row in composed_closure.fixed_dates}
        | {
            row.retained_classification
            for row in composed_closure.represented_conditions
        }
        | {row.retained_classification for row in composed_closure.grouping_facts}
    )
    for account in source_accounts:
        assert closure_residuals == [
            (row.residual_id, row.locus_section_eid, row.residual_root)
            for row in account.named_residuals
        ]
    assert all(
        any(
            occ.disposition is OccurrenceDisposition.ADMITTED_FIXED_DATE
            and occ.payload.calendar_date == "2023-01-31"
            for occ in account.temporal_occurrences
        )
        for account in source_accounts
    )
    outer = next(
        row for row in compositions if row.source_owned_closure is composed_closure
    )
    assert outer.check_violations == ()
    assert outer.fpcp is not None
    assert outer.fpcp.profile_id == claims.FI_FRAGMENT_PROGRAMME_CLAIM_POPULATION_V1_FIRST
    stored_account = outer.source_construction_account
    assert stored_account is not None
    assert stored_account.profile_id == (
        claims.FI_FRAGMENT_PROGRAMME_CLAIM_POPULATION_V1_SPAN_TABLE_LIST_SOURCE_CONSTRUCTION_V2
    )
    assert any(stored_account is account for account in source_accounts)
    assert RESIDUAL_EXPIRY_STRATEGY_PLAN_VALIDITY_SEC_1 in {
        row.residual_id for row in stored_account.named_residuals
    }
    assert RESIDUAL_EXPIRY_STRATEGY_PLAN_VALIDITY_SEC_1 in {
        row.residual_id for row in composed_closure.named_residuals
    }
    observation = outer.sentence3_supersession_observation
    assert type(observation) is SpanSupersessionRecord
    assert composed.sentence3_supersession_observation is observation
    assert observation.superseded_residual_id == (
        RESIDUAL_EXPIRY_STRATEGY_PLAN_VALIDITY_SEC_1
    )
    assert observation.superseded_residual_id in {
        row.residual_id for row in composed_closure.named_residuals
    }
    assert observation.superseded_residual_id in {
        row.residual_id for row in stored_account.named_residuals
    }
    assert composed_closure.closed is False
    assert composed_closure.owner_profile_id is None
    assert composed_closure.owner_account_root is None
    assert all(
        row.retained_classification != SIGNING_RETAINED
        for row in composed_closure.fixed_dates
    )
    assert "2023-01-26" not in {row.calendar_date for row in composed_closure.fixed_dates}
    residual_dropped = dataclasses.replace(
        stored_account,
        named_residuals=tuple(
            row
            for row in stored_account.named_residuals
            if row.residual_id != RESIDUAL_EXPIRY_STRATEGY_PLAN_VALIDITY_SEC_1
        ),
    )
    replaced_account = dataclasses.replace(
        outer,
        source_construction_account=residual_dropped,
    )
    assert replaced_account.source_owned_closure == composed_closure
    assert replaced_account.source_owned_closure.closed is False
    assert close_source_owned_programme(
        outer.request,
        outer.observation_genesis,
        outer.cut2,
    ) == composed_closure
    assert (
        FragmentCompositionCheckViolation.SOURCE_OWNED_CLOSURE_MISMATCH
        in check_finland_body_fragment_composition(outer.request, replaced_account)
    )
    forged_classification = SEC3_TEMPORAL_RETAINED
    assert forged_classification != SEC2_TEMPORAL_RETAINED
    forged_closure = dataclasses.replace(
        composed_closure,
        represented_conditions=tuple(
            dataclasses.replace(row, retained_classification=forged_classification)
            if row.retained_classification == SEC2_TEMPORAL_RETAINED
            else row
            for row in composed_closure.represented_conditions
        ),
    )
    forged_account = dataclasses.replace(
        stored_account,
        atom_dispositions=tuple(
            dataclasses.replace(row, retained_classification=forged_classification)
            if row.retained_classification == SEC2_TEMPORAL_RETAINED
            else row
            for row in stored_account.atom_dispositions
        ),
    )
    assert forged_closure.closed is False
    assert forged_closure.owner_profile_id is None
    assert forged_closure.owner_account_root is None
    assert RESIDUAL_EXPIRY_STRATEGY_PLAN_VALIDITY_SEC_1 in {
        row.residual_id for row in forged_closure.named_residuals
    }
    assert RESIDUAL_EXPIRY_STRATEGY_PLAN_VALIDITY_SEC_1 in {
        row.residual_id for row in forged_account.named_residuals
    }
    assert _stored_source_construction_account_disagrees(
        forged_closure,
        forged_account,
    ) is False
    assert _source_owned_classification_reread_disagrees(
        outer.request,
        composed_closure,
        stored_account,
    ) is False
    assert _source_owned_classification_reread_disagrees(
        outer.request,
        forged_closure,
        forged_account,
    ) is True
    forged_read = dataclasses.replace(
        outer,
        source_owned_closure=forged_closure,
        source_construction_account=forged_account,
    )
    real_close = body_mod.close_source_owned_programme

    def _close_returns_forged(*_args, **_kwargs):
        return forged_closure

    body_mod.close_source_owned_programme = _close_returns_forged
    try:
        reread_violations = check_finland_body_fragment_composition(
            outer.request,
            forged_read,
        )
    finally:
        body_mod.close_source_owned_programme = real_close
    assert (
        FragmentCompositionCheckViolation.SOURCE_OWNED_CLOSURE_MISMATCH
        in reread_violations
    )
    forged_fixed_date = "2020-05-04"
    assert forged_fixed_date not in {"2023-01-31", "2023-01-26"}
    date_forged_closure = dataclasses.replace(
        composed_closure,
        fixed_dates=tuple(
            dataclasses.replace(row, calendar_date=forged_fixed_date)
            for row in composed_closure.fixed_dates
        ),
    )
    fixed_date_roots = {row.evidence_root for row in composed_closure.fixed_dates}
    date_forged_account = dataclasses.replace(
        stored_account,
        temporal_occurrences=tuple(
            dataclasses.replace(
                occ,
                payload=dataclasses.replace(
                    occ.payload,
                    calendar_date=forged_fixed_date,
                ),
            )
            if (
                occ.disposition is OccurrenceDisposition.ADMITTED_FIXED_DATE
                and occ.occurrence_evidence_root in fixed_date_roots
            )
            else occ
            for occ in stored_account.temporal_occurrences
        ),
    )
    assert date_forged_closure.closed is False
    assert date_forged_closure.owner_profile_id is None
    assert date_forged_closure.owner_account_root is None
    assert date_forged_closure.grouping_evidence_root is None
    assert date_forged_closure.grouping_disposition == "missing_semantics"
    assert RESIDUAL_EXPIRY_STRATEGY_PLAN_VALIDITY_SEC_1 in {
        row.residual_id for row in date_forged_closure.named_residuals
    }
    assert [
        (row.section_eid, row.calendar_date) for row in date_forged_closure.fixed_dates
    ] == [("sec_9", forged_fixed_date)]
    assert any(
        occ.disposition is OccurrenceDisposition.ADMITTED_FIXED_DATE
        and occ.payload.calendar_date == forged_fixed_date
        and occ.occurrence_evidence_root in fixed_date_roots
        for occ in date_forged_account.temporal_occurrences
    )
    assert _stored_source_construction_account_disagrees(
        date_forged_closure,
        date_forged_account,
    ) is False
    assert _source_owned_classification_reread_disagrees(
        outer.request,
        date_forged_closure,
        date_forged_account,
    ) is True
    date_forged_read = dataclasses.replace(
        outer,
        source_owned_closure=date_forged_closure,
        source_construction_account=date_forged_account,
    )

    def _close_returns_forged_date(*_args, **_kwargs):
        return date_forged_closure

    body_mod.close_source_owned_programme = _close_returns_forged_date
    try:
        date_reread_violations = check_finland_body_fragment_composition(
            outer.request,
            date_forged_read,
        )
    finally:
        body_mod.close_source_owned_programme = real_close
    assert (
        FragmentCompositionCheckViolation.SOURCE_OWNED_CLOSURE_MISMATCH
        in date_reread_violations
    )
    both_dropped_residuals = tuple(
        row
        for row in composed_closure.named_residuals
        if row.residual_id != RESIDUAL_EXPIRY_STRATEGY_PLAN_VALIDITY_SEC_1
    )
    both_dropped_closure = dataclasses.replace(
        composed_closure,
        named_residuals=both_dropped_residuals,
    )
    both_dropped_account = dataclasses.replace(
        stored_account,
        named_residuals=tuple(
            row
            for row in stored_account.named_residuals
            if row.residual_id != RESIDUAL_EXPIRY_STRATEGY_PLAN_VALIDITY_SEC_1
        ),
    )
    assert both_dropped_closure.closed is False
    assert RESIDUAL_EXPIRY_STRATEGY_PLAN_VALIDITY_SEC_1 not in {
        row.residual_id for row in both_dropped_closure.named_residuals
    }
    assert RESIDUAL_EXPIRY_STRATEGY_PLAN_VALIDITY_SEC_1 not in {
        row.residual_id for row in both_dropped_account.named_residuals
    }
    assert _stored_source_construction_account_disagrees(
        both_dropped_closure,
        both_dropped_account,
    ) is False
    assert _source_owned_classification_reread_disagrees(
        outer.request,
        both_dropped_closure,
        both_dropped_account,
    ) is False
    assert _source_owned_expiry_residual_reread_disagrees(
        outer.request,
        composed_closure,
        stored_account,
    ) is False
    assert _source_owned_expiry_residual_reread_disagrees(
        outer.request,
        both_dropped_closure,
        both_dropped_account,
    ) is True
    both_dropped_read = dataclasses.replace(
        outer,
        source_owned_closure=both_dropped_closure,
        source_construction_account=both_dropped_account,
    )

    def _close_returns_dropped_residual(*_args, **_kwargs):
        return both_dropped_closure

    body_mod.close_source_owned_programme = _close_returns_dropped_residual
    try:
        residual_reread_violations = check_finland_body_fragment_composition(
            outer.request,
            both_dropped_read,
        )
    finally:
        body_mod.close_source_owned_programme = real_close
    assert (
        FragmentCompositionCheckViolation.SOURCE_OWNED_CLOSURE_MISMATCH
        in residual_reread_violations
    )
    assert composed_closure.closed is False
    assert RESIDUAL_EXPIRY_STRATEGY_PLAN_VALIDITY_SEC_1 in {
        row.residual_id for row in composed_closure.named_residuals
    }
    assert RESIDUAL_EXPIRY_STRATEGY_PLAN_VALIDITY_SEC_1 in {
        row.residual_id for row in stored_account.named_residuals
    }
    assert [
        (row.section_eid, row.calendar_date) for row in composed_closure.fixed_dates
    ] == [("sec_9", "2023-01-31")]
    assert composed_closure.closed is False
    assert close_source_owned_programme(
        outer.request,
        outer.observation_genesis,
        outer.cut2,
    ) == composed_closure
    forged_composition = dataclasses.replace(
        outer,
        whole_work_original=dataclasses.replace(
            outer.whole_work_original,
            work_id="not-the-work",
        ),
        source_owned_closure=_withheld_source_owned_closure(),
    )
    forged_violations = check_finland_body_fragment_composition(
        outer.request,
        forged_composition,
    )
    assert (
        FragmentCompositionCheckViolation.WHOLE_WORK_ORIGINAL_MISMATCH
        in forged_violations
    )
    assert (
        FragmentCompositionCheckViolation.SOURCE_OWNED_CLOSURE_MISMATCH
        in forged_violations
    )

    open_result = produce_finland_actual_enacted_fixed_date_plan(
        closed,
        whole_work_programme=FinlandActualEnactedFixedDateProgrammeReceipt(
            programme=composed,
            history_account=history,
            source_owned_closure=composed_closure,
            sentence3_supersession_observation=observation,
        ),
    )
    assert type(open_result) is Produced
    assert open_result.account.whole_work_programme is (
        FinlandPlanComputationStatus.NOT_COMPUTED
    )
    assert open_result.account.closed_input_root == closed.closed_input_root
    assert open_result.plan.waves[0].effective_dates == ("2026-03-01",)
    assert "2023-01-31" not in open_result.plan.waves[0].effective_dates
    assert "2023-01-26" not in open_result.plan.waves[0].effective_dates
    open_consumption = open_result.programme_consumption
    assert open_consumption is not None
    assert open_consumption.status is EffectiveTimeProgrammeStatus.CONSUMED
    open_projection = open_consumption.source_owned_closure_projection
    assert type(open_projection) is SourceOwnedClosureProjection
    assert open_projection.closed is False
    assert open_projection.claims_effective_state is False
    assert open_projection.claims_commencement is False
    assert open_projection.claims_legal_state is False
    assert open_projection.proved_vacancy is False
    assert [
        (row.section_eid, row.calendar_date) for row in open_projection.fixed_dates
    ] == [("sec_9", "2023-01-31")]
    assert [
        (row.section_eid, row.retained_classification, row.evidence_root, row.calendar_date)
        for row in open_projection.represented_conditions
    ] == [
        (row.section_eid, row.retained_classification, row.evidence_root, None)
        for row in composed_closure.represented_conditions
    ]
    assert all(
        copied is not original
        for copied, original in zip(
            open_projection.represented_conditions,
            composed_closure.represented_conditions,
            strict=True,
        )
    )
    assert all(
        copied is not original
        for copied, original in zip(
            open_projection.fixed_dates,
            composed_closure.fixed_dates,
            strict=True,
        )
    )
    assert [
        (row.section_eid, row.retained_classification, row.evidence_root)
        for row in open_projection.grouping_facts
    ] == [
        (row.section_eid, row.retained_classification, row.evidence_root)
        for row in composed_closure.grouping_facts
    ]
    assert all(
        copied is not original
        for copied, original in zip(
            open_projection.grouping_facts,
            composed_closure.grouping_facts,
            strict=True,
        )
    )
    assert all(type(row) is SourceOwnedGroupingFact for row in open_projection.grouping_facts)
    assert "2023-01-31" not in {
        row.retained_classification for row in open_projection.grouping_facts
    }
    assert [
        (row.residual_id, row.locus_section_eid, row.residual_root)
        for row in open_projection.named_residuals
    ] == [
        (row.residual_id, row.locus_section_eid, row.residual_root)
        for row in composed_closure.named_residuals
    ]
    assert all(
        copied is not original
        for copied, original in zip(
            open_projection.named_residuals,
            composed_closure.named_residuals,
            strict=True,
        )
    )
    assert all(type(row) is SourceOwnedNamedResidual for row in open_projection.named_residuals)
    projected_observation = open_projection.sentence3_supersession_observation
    assert type(projected_observation) is SpanSupersessionRecord
    assert projected_observation == observation
    assert projected_observation is not observation
    assert projected_observation.superseded_residual_id == (
        RESIDUAL_EXPIRY_STRATEGY_PLAN_VALIDITY_SEC_1
    )
    assert projected_observation.superseded_residual_id in {
        row.residual_id for row in open_projection.named_residuals
    }
    assert projected_observation.superseded_residual_id in {
        row.residual_id for row in composed_closure.named_residuals
    }
    assert "calendar_date" not in SpanSupersessionRecord.__dataclass_fields__
    assert open_projection.closed is False
    assert open_projection.proved_vacancy is False
    assert all(row.claims_effective_state is False for row in open_projection.named_residuals)
    assert all(row.claims_commencement is False for row in open_projection.named_residuals)
    assert all(row.proved_vacancy is False for row in open_projection.named_residuals)
    assert "2023-01-31" not in {
        row.residual_id for row in open_projection.named_residuals
    }
    assert [
        (row.section_eid, row.retained_classification, row.evidence_root)
        for row in open_projection.furniture_facts
    ] == [
        (row.section_eid, row.retained_classification, row.evidence_root)
        for row in composed_closure.furniture_facts
    ]
    assert all(
        copied is not original
        for copied, original in zip(
            open_projection.furniture_facts,
            composed_closure.furniture_facts,
            strict=True,
        )
    )
    assert all(type(row) is SourceOwnedFurnitureFact for row in open_projection.furniture_facts)
    assert all(row.claims_effective_state is False for row in open_projection.furniture_facts)
    assert all(row.claims_commencement is False for row in open_projection.furniture_facts)
    assert "calendar_date" not in SourceOwnedFurnitureFact.__dataclass_fields__
    assert "2023-01-26" not in {
        row.retained_classification for row in open_projection.furniture_facts
    }
    assert any(
        row.retained_classification == SIGNING_RETAINED
        for row in open_projection.furniture_facts
    )
    open_without = produce_finland_actual_enacted_fixed_date_plan(
        closed,
        whole_work_programme=FinlandActualEnactedFixedDateProgrammeReceipt(
            programme=composed,
            history_account=history,
        ),
    )
    assert type(open_without) is Produced
    assert open_without.programme_consumption is not None
    assert open_result.account.closed_input_root == open_without.account.closed_input_root
    assert open_result.account.account_root == open_without.account.account_root
    assert open_result.plan.plan_value_root == open_without.plan.plan_value_root
    assert open_consumption.history_projection is not None
    assert open_without.programme_consumption.history_projection is not None
    assert (
        open_consumption.history_projection.projection_root
        == open_without.programme_consumption.history_projection.projection_root
    )
    assert open_result.account.whole_work_programme is FinlandPlanComputationStatus.NOT_COMPUTED
    dropped_open = copy.deepcopy(composed_closure)
    object.__setattr__(dropped_open.fixed_dates[0], "calendar_date", None)
    with pytest.raises(ValueError, match="retained date"):
        produce_finland_actual_enacted_fixed_date_plan(
            closed,
            whole_work_programme=FinlandActualEnactedFixedDateProgrammeReceipt(
                programme=composed,
                history_account=history,
                source_owned_closure=dropped_open,
            ),
        )
    forged_open = copy.deepcopy(composed_closure)
    object.__setattr__(forged_open, "claims_effective_state", True)
    with pytest.raises(ValueError, match="effective state"):
        produce_finland_actual_enacted_fixed_date_plan(
            closed,
            whole_work_programme=FinlandActualEnactedFixedDateProgrammeReceipt(
                programme=composed,
                history_account=history,
                source_owned_closure=forged_open,
            ),
        )
    dated_condition = copy.deepcopy(composed_closure)
    object.__setattr__(dated_condition.represented_conditions[0], "calendar_date", "2023-01-31")
    with pytest.raises(ValueError, match="represented condition"):
        produce_finland_actual_enacted_fixed_date_plan(
            closed,
            whole_work_programme=FinlandActualEnactedFixedDateProgrammeReceipt(
                programme=composed,
                history_account=history,
                source_owned_closure=dated_condition,
            ),
        )
    mis_slotted = copy.deepcopy(composed_closure)
    object.__setattr__(mis_slotted, "grouping_facts", mis_slotted.represented_conditions)
    with pytest.raises(TypeError, match="grouping fact"):
        produce_finland_actual_enacted_fixed_date_plan(
            closed,
            whole_work_programme=FinlandActualEnactedFixedDateProgrammeReceipt(
                programme=composed,
                history_account=history,
                source_owned_closure=mis_slotted,
            ),
        )
    residual_as_date = copy.deepcopy(composed_closure)
    object.__setattr__(residual_as_date, "fixed_dates", residual_as_date.named_residuals)
    with pytest.raises(TypeError, match="temporal fact"):
        produce_finland_actual_enacted_fixed_date_plan(
            closed,
            whole_work_programme=FinlandActualEnactedFixedDateProgrammeReceipt(
                programme=composed,
                history_account=history,
                source_owned_closure=residual_as_date,
            ),
        )
    furniture_as_date = copy.deepcopy(composed_closure)
    object.__setattr__(furniture_as_date, "fixed_dates", furniture_as_date.furniture_facts)
    with pytest.raises(TypeError, match="temporal fact"):
        produce_finland_actual_enacted_fixed_date_plan(
            closed,
            whole_work_programme=FinlandActualEnactedFixedDateProgrammeReceipt(
                programme=composed,
                history_account=history,
                source_owned_closure=furniture_as_date,
            ),
        )
    date_as_furniture = copy.deepcopy(composed_closure)
    object.__setattr__(date_as_furniture, "furniture_facts", date_as_furniture.fixed_dates)
    with pytest.raises(TypeError, match="furniture fact"):
        produce_finland_actual_enacted_fixed_date_plan(
            closed,
            whole_work_programme=FinlandActualEnactedFixedDateProgrammeReceipt(
                programme=composed,
                history_account=history,
                source_owned_closure=date_as_furniture,
            ),
        )
    blanked = False
    call_depth = 0

    def _drop_grouping_witness(*args, **kwargs):
        nonlocal blanked, call_depth
        call_depth += 1
        try:
            result = real_claims(*args, **kwargs)
        finally:
            call_depth -= 1
        if call_depth != 0:
            return result
        if (
            result.account.profile_id
            != claims.FI_FRAGMENT_PROGRAMME_CLAIM_POPULATION_V1_SPAN_TABLE_LIST_SOURCE_CONSTRUCTION_V2
        ):
            return result
        rows = []
        for row in result.account.atom_dispositions:
            if (
                not blanked
                and row.retained_classification == SEC2_GROUPING_RETAINED
                and row.witness_root
            ):
                rows.append(dataclasses.replace(row, witness_root=""))
                blanked = True
            else:
                rows.append(row)
        return dataclasses.replace(
            result,
            account=dataclasses.replace(result.account, atom_dispositions=tuple(rows)),
        )

    claims.compute_fragment_programme_claims = _drop_grouping_witness
    try:
        withheld = close_source_owned_programme(
            outer.request,
            outer.observation_genesis,
            outer.cut2,
        )
    finally:
        claims.compute_fragment_programme_claims = real_claims
    assert blanked is True
    assert withheld.closed is False
    assert withheld.fixed_dates == ()
    assert withheld.represented_conditions == ()
    assert withheld.grouping_facts == ()
    assert withheld.named_residuals == ()
    assert withheld.furniture_facts == ()
    assert withheld.grouping_disposition == "missing_semantics"
    assert withheld.grouping_evidence_root is None
    assert withheld.claims_effective_state is False
    assert withheld.value_query_withheld is True
    witness_loss = produce_finland_actual_enacted_fixed_date_plan(
        closed,
        whole_work_programme=FinlandActualEnactedFixedDateProgrammeReceipt(
            programme=composed,
            history_account=history,
            source_owned_closure=withheld,
        ),
    )
    assert type(witness_loss) is Produced
    assert witness_loss.programme_consumption is not None
    assert witness_loss.account.whole_work_programme is FinlandPlanComputationStatus.NOT_COMPUTED
    assert witness_loss.account.closed_input_root == open_without.account.closed_input_root
    assert witness_loss.account.account_root == open_without.account.account_root
    assert witness_loss.plan.plan_value_root == open_without.plan.plan_value_root
    assert "2023-01-31" not in witness_loss.plan.waves[0].effective_dates
    loss_projection = witness_loss.programme_consumption.source_owned_closure_projection
    assert type(loss_projection) is SourceOwnedClosureProjection
    assert loss_projection.closed is False
    assert loss_projection.fixed_dates == ()
    assert loss_projection.represented_conditions == ()
    assert loss_projection.grouping_facts == ()
    assert loss_projection.named_residuals == ()
    assert loss_projection.furniture_facts == ()
    assert loss_projection.claims_effective_state is False
    assert loss_projection.sentence3_supersession_observation is None
    assert loss_projection.proved_vacancy is False
    root_blanked = False
    root_depth = 0

    def _drop_residual_root(*args, **kwargs):
        nonlocal root_blanked, root_depth
        root_depth += 1
        try:
            result = real_claims(*args, **kwargs)
        finally:
            root_depth -= 1
        if root_depth != 0:
            return result
        if (
            result.account.profile_id
            != claims.FI_FRAGMENT_PROGRAMME_CLAIM_POPULATION_V1_SPAN_TABLE_LIST_SOURCE_CONSTRUCTION_V2
        ):
            return result
        rows = []
        for row in result.account.named_residuals:
            if (
                not root_blanked
                and row.residual_id == RESIDUAL_EXPIRY_STRATEGY_PLAN_VALIDITY_SEC_1
                and row.residual_root
            ):
                rows.append(dataclasses.replace(row, residual_root=""))
                root_blanked = True
            else:
                rows.append(row)
        return dataclasses.replace(
            result,
            account=dataclasses.replace(result.account, named_residuals=tuple(rows)),
        )

    claims.compute_fragment_programme_claims = _drop_residual_root
    try:
        rootless = close_source_owned_programme(
            outer.request,
            outer.observation_genesis,
            outer.cut2,
        )
    finally:
        claims.compute_fragment_programme_claims = real_claims
    assert root_blanked is True
    assert rootless.closed is False
    assert rootless.fixed_dates == ()
    assert rootless.represented_conditions == ()
    assert rootless.grouping_facts == ()
    assert rootless.named_residuals == ()
    assert rootless.furniture_facts == ()
    assert rootless.grouping_disposition == "missing_semantics"
    assert rootless.claims_effective_state is False
    assert rootless.value_query_withheld is True
    root_loss = produce_finland_actual_enacted_fixed_date_plan(
        closed,
        whole_work_programme=FinlandActualEnactedFixedDateProgrammeReceipt(
            programme=composed,
            history_account=history,
            source_owned_closure=rootless,
        ),
    )
    assert type(root_loss) is Produced
    assert root_loss.programme_consumption is not None
    assert root_loss.account.whole_work_programme is FinlandPlanComputationStatus.NOT_COMPUTED
    assert root_loss.account.closed_input_root == open_without.account.closed_input_root
    assert root_loss.account.account_root == open_without.account.account_root
    assert root_loss.plan.plan_value_root == open_without.plan.plan_value_root
    assert "2023-01-31" not in root_loss.plan.waves[0].effective_dates
    root_projection = root_loss.programme_consumption.source_owned_closure_projection
    assert type(root_projection) is SourceOwnedClosureProjection
    assert root_projection.closed is False
    assert root_projection.fixed_dates == ()
    assert root_projection.represented_conditions == ()
    assert root_projection.grouping_facts == ()
    assert root_projection.named_residuals == ()
    assert root_projection.furniture_facts == ()
    assert root_projection.claims_effective_state is False
    assert root_projection.proved_vacancy is False
    furniture_blanked = False
    furniture_depth = 0

    def _drop_furniture_witness(*args, **kwargs):
        nonlocal furniture_blanked, furniture_depth
        furniture_depth += 1
        try:
            result = real_claims(*args, **kwargs)
        finally:
            furniture_depth -= 1
        if furniture_depth != 0:
            return result
        if (
            result.account.profile_id
            != claims.FI_FRAGMENT_PROGRAMME_CLAIM_POPULATION_V1_SPAN_TABLE_LIST_SOURCE_CONSTRUCTION_V2
        ):
            return result
        rows = []
        for row in result.account.atom_dispositions:
            if (
                not furniture_blanked
                and row.retained_classification == SIGNING_RETAINED
                and row.irrelevance_rule_id == FPCP_SIGNING_ISSUANCE_NO_TG_RELATION_V1
                and row.witness_root
            ):
                rows.append(dataclasses.replace(row, witness_root=""))
                furniture_blanked = True
            else:
                rows.append(row)
        return dataclasses.replace(
            result,
            account=dataclasses.replace(result.account, atom_dispositions=tuple(rows)),
        )

    claims.compute_fragment_programme_claims = _drop_furniture_witness
    try:
        unsigned = close_source_owned_programme(
            outer.request,
            outer.observation_genesis,
            outer.cut2,
        )
    finally:
        claims.compute_fragment_programme_claims = real_claims
    assert furniture_blanked is True
    assert unsigned.closed is False
    assert unsigned.fixed_dates == ()
    assert unsigned.represented_conditions == ()
    assert unsigned.grouping_facts == ()
    assert unsigned.named_residuals == ()
    assert unsigned.furniture_facts == ()
    assert unsigned.grouping_disposition == "missing_semantics"
    assert unsigned.claims_effective_state is False
    assert unsigned.value_query_withheld is True
    assert "2023-01-26" not in {row.calendar_date for row in unsigned.fixed_dates}
    furniture_loss = produce_finland_actual_enacted_fixed_date_plan(
        closed,
        whole_work_programme=FinlandActualEnactedFixedDateProgrammeReceipt(
            programme=composed,
            history_account=history,
            source_owned_closure=unsigned,
        ),
    )
    assert type(furniture_loss) is Produced
    assert furniture_loss.programme_consumption is not None
    assert furniture_loss.account.whole_work_programme is FinlandPlanComputationStatus.NOT_COMPUTED
    assert furniture_loss.account.closed_input_root == open_without.account.closed_input_root
    assert furniture_loss.account.account_root == open_without.account.account_root
    assert furniture_loss.plan.plan_value_root == open_without.plan.plan_value_root
    assert "2023-01-31" not in furniture_loss.plan.waves[0].effective_dates
    assert "2023-01-26" not in furniture_loss.plan.waves[0].effective_dates
    furniture_projection = furniture_loss.programme_consumption.source_owned_closure_projection
    assert type(furniture_projection) is SourceOwnedClosureProjection
    assert furniture_projection.closed is False
    assert furniture_projection.fixed_dates == ()
    assert furniture_projection.represented_conditions == ()
    assert furniture_projection.grouping_facts == ()
    assert furniture_projection.named_residuals == ()
    assert furniture_projection.furniture_facts == ()
    assert furniture_projection.claims_effective_state is False
    assert furniture_projection.claims_commencement is False
    plan_source = inspect.getsource(_build_checked_fixed_date_plan)
    history_source = inspect.getsource(
        _build_checked_transition_history_process_evidence
    )
    threaded = "source_owned_closure=whole_work_programme.source_owned_closure"
    observed = (
        "sentence3_supersession_observation="
        "whole_work_programme.sentence3_supersession_observation"
    )
    assert threaded in plan_source
    assert threaded in history_source
    assert observed in plan_source
    assert observed in history_source
    assert observed in inspect.getsource(produce_finland_actual_enacted_fixed_date_plan)
    with pytest.raises(TypeError, match="supersession observation"):
        produce_finland_actual_enacted_fixed_date_plan(
            closed,
            whole_work_programme=FinlandActualEnactedFixedDateProgrammeReceipt(
                programme=composed,
                history_account=history,
                source_owned_closure=composed_closure,
                sentence3_supersession_observation="2023-01-31",
            ),
        )
    assert RESIDUAL_EXPIRY_STRATEGY_PLAN_VALIDITY_SEC_1 in {
        row.residual_id for row in composed_closure.named_residuals
    }
    assert composed_closure.closed is False
    assert tuple(member.name for member in FinlandPlanComputationStatus) == ("NOT_COMPUTED",)
