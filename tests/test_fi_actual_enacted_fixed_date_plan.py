"""Closure-waist tests for the internal Finland fixed-date planner."""

import ast
import copy
import dataclasses
import datetime as dt
import hashlib
import inspect
import os
import re
import subprocess
import sys
import typing
from enum import Enum, StrEnum
from pathlib import Path

import lxml.etree as etree
import pytest

import lawvm.finland.actual_enacted_fixed_date_plan as plan_owner
from lawvm.core.branch_authority import BranchContext, DEFAULT_ENACTED_CONTEXT
from lawvm.core.ir import LegalAddress
from lawvm.core.provenance import SourceAnchor
from lawvm.core.temporal import ActivationRule
from lawvm.finland.actual_enacted_fixed_date_plan import (
    FINLAND_ACTUAL_ENACTED_FIXED_DATE_PLAN_PROFILE,
    ContradictedFixedDateFact,
    ExcludedApplicability,
    ExcludedHistoryDomain,
    FinlandActualEnactedFixedDateClosureReason,
    FinlandActualEnactedFixedDateFactInput,
    FinlandActualEnactedFixedDateFactPopulation,
    FinlandActualEnactedFixedDateOccurrenceRelation,
    FinlandActualEnactedFixedDatePlanInput,
    FinlandActualEnactedFixedDatePlanInvariantError,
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
    FI_TYPED_CROSS_SOURCE_COMMENCEMENT_STEP,
    FI_TYPED_ENTRY_INTO_FORCE_STEP,
    CrossActCommencementResidual,
    CrossSourceCommencementTrigger,
    ExcludedTargetStateCommencement,
    FixedEntryIntoForceQualification,
    FixedEntryIntoForceQualificationStatus,
    qualify_fixed_entry_into_force_authority,
)
from lawvm.finland.johtolause.surface_model import MetaClauseScope
from lawvm.finland.process_acquisition import FiSourceWitnessProjection
from lawvm.finland.process_result_builder import (
    FinlandCheckedCompiledExactSectionReplace,
)
from lawvm.finland.process_temporal_authority import AmendmentTemporalAuthority
from lawvm.finland.source_formula_carriage import (
    FinlandSourceFormulaOccurrenceRequest,
)
from tests.test_fi_compiled_exact_section_replace import (
    _all_unavailable_population,
    _request,
    _run_process_route,
)


def _checked(population) -> FinlandCheckedCompiledExactSectionReplace:
    account = adapt_finland_amendment_member_effect_population(checked_population=population)
    agreement = verify_finland_compiled_exact_section_replace(
        checked_population=population,
        product=account,
    )
    assert type(agreement) is FinlandCompiledExactSectionReplaceVerificationAgreement
    return FinlandCheckedCompiledExactSectionReplace(
        account=account,
        agreement=agreement,
    )


def _plan_input(
    checked: FinlandCheckedCompiledExactSectionReplace,
    *,
    facts: tuple[FinlandActualEnactedFixedDateFactInput, ...] = (),
    profile: FinlandActualEnactedFixedDatePlanProfile = (FINLAND_ACTUAL_ENACTED_FIXED_DATE_PLAN_PROFILE),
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


def _close(
    plan_input: FinlandActualEnactedFixedDatePlanInput,
):
    return close_finland_actual_enacted_fixed_date_plan_input(
        plan_owner._project_ingress(plan_input)
    )


def _produce(
    plan_input: FinlandActualEnactedFixedDatePlanInput,
):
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
    authority = qualification.authority
    assert authority is not None
    temporal = AmendmentTemporalAuthority(
        effective_date=authority.effective_date,
        expiry_date=None,
        issue_date=None,
        effective_step=FI_TYPED_ENTRY_INTO_FORCE_STEP,
        primary_activation_rule=authority.activation_rule,
        typed_contingent=False,
        fixed_entry_into_force_authority=authority,
    )
    facts = tuple(
        FinlandActualEnactedFixedDateFactInput.from_occurrence(
            occurrence=terminal,
            source_witness=projections[0],
            qualification=qualification,
            temporal_authority=temporal,
        )
        for terminal in checked.account.member_terminals
        if type(terminal) is CompiledExactSectionReplace
    )
    return _plan_input(
        checked,
        facts=facts,
        law_wide_effective_date=authority.effective_date,
    )


@pytest.fixture(scope="module")
def primary_input() -> FinlandActualEnactedFixedDatePlanInput:
    return _real_input(
        amendment_id="2026/87",
        parent_id="2023/127",
        request=_request(),
    )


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
    """Change source evidence wording without changing plan semantics."""

    first = plan_input.date_facts.facts[0]
    qualification = first.qualification
    temporal = first.temporal_authority
    assert qualification is not None and temporal is not None
    authority = qualification.authority
    assert authority is not None
    clause_text = f"target-state commencement witness {marker}"
    byte_offset = authority.source_anchor.byte_offset + 100 + len(marker)
    exclusion = ExcludedTargetStateCommencement(
        source_locator=(f"hcontainer:name=statuteTextWrapper/content/p[target-state@byte:{byte_offset}]"),
        clause_text=clause_text,
        surface_rule_id="meta_parse:commencement_target_provision",
        scope=MetaClauseScope.TARGET_PROVISION,
        source_anchor=SourceAnchor(
            source_artifact_id=authority.source_ref,
            byte_offset=byte_offset,
            byte_len=len(clause_text.encode()),
            quote_hash=("sha256:" + hashlib.sha256(clause_text.encode()).hexdigest()),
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
    changed_temporal = dataclasses.replace(
        temporal,
        fixed_entry_into_force_authority=changed_authority,
    )
    return _replace_first_fact(
        plan_input,
        dataclasses.replace(
            first,
            qualification=changed_qualification,
            temporal_authority=changed_temporal,
        ),
    )


def _cross_source_temporal_facts(
    fact: FinlandActualEnactedFixedDateFactInput,
    *,
    display: str = "foreign commencement remains outside this profile",
) -> tuple[FixedEntryIntoForceQualification, AmendmentTemporalAuthority]:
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
    qualification = FixedEntryIntoForceQualification(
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
    temporal = AmendmentTemporalAuthority(
        effective_date=trigger.effective_date,
        expiry_date=None,
        issue_date=None,
        effective_step=FI_TYPED_CROSS_SOURCE_COMMENCEMENT_STEP,
        primary_activation_rule=trigger.activation_rule,
        typed_contingent=False,
        cross_source_commencement_trigger=trigger,
    )
    return qualification, temporal


def _relation_for_first(
    plan_input: FinlandActualEnactedFixedDatePlanInput,
) -> FinlandActualEnactedFixedDateOccurrenceRelation:
    return _close(plan_input).relations[0]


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
    assert [type(relation.terminal) for relation in closed.relations] == [
        IncludedFixedDateOccurrence,
        IncludedFixedDateOccurrence,
    ]
    assert [member.effective_date for member in result.plan.members] == [
        "2026-01-26",
        "2026-01-26",
    ]
    assert [member.write_region.address.path[0][1] for member in result.plan.members] == [
        "3",
        "4",
    ]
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
    result = _produce(_plan_input(_checked(_all_unavailable_population())))

    assert type(result) is Produced
    assert result.plan.members == ()
    assert result.plan.waves == ()
    assert result.account.coverage.wave_total == 0
    assert result.account.coverage.included_total == 0
    assert len(result.account.input_crosswalk) == (
        result.account.coverage.w2a_input_member_total + result.account.coverage.w2a_upstream_residual_total
    )
    assert result.account.event_population_root == plan_owner._EMPTY_EVENT_ROOT
    assert result.account.migration_population_root == plan_owner._EMPTY_MIGRATION_ROOT
    assert result.account.committed_contribution_population_root == plan_owner._EMPTY_CONTRIBUTION_ROOT


def test_six_terminal_shapes_and_outer_results_are_total(
    primary_input: FinlandActualEnactedFixedDatePlanInput,
) -> None:
    included = _relation_for_first(primary_input).terminal
    history_input = dataclasses.replace(
        primary_input,
        profile=dataclasses.replace(
            primary_input.profile,
            source_role="coherent_other_history_domain",
        ),
    )
    history = _relation_for_first(history_input).terminal
    applicability_input = dataclasses.replace(
        primary_input,
        policy=BranchContext(
            authority_layer="proposal",
            legal_status="commenced",
            branch_id="synthetic-proposal",
        ),
    )
    applicability = _relation_for_first(applicability_input).terminal
    unavailable_input = dataclasses.replace(
        primary_input,
        date_facts=FinlandActualEnactedFixedDateFactPopulation.from_facts(()),
    )
    unavailable = _relation_for_first(unavailable_input).terminal
    first = primary_input.date_facts.facts[0]
    projection = first.source_witness
    assert projection is not None
    contradicted_input = _replace_first_fact(
        primary_input,
        dataclasses.replace(
            first,
            source_witness=dataclasses.replace(
                projection,
                source_statute="2099/999",
            ),
        ),
    )
    contradicted = _relation_for_first(contradicted_input).terminal
    invalid_input = dataclasses.replace(
        primary_input,
        date_facts=FinlandActualEnactedFixedDateFactPopulation.from_facts(
            (first, first, *primary_input.date_facts.facts[1:])
        ),
    )
    invalid = _relation_for_first(invalid_input).terminal

    assert type(included) is IncludedFixedDateOccurrence
    assert type(history) is ExcludedHistoryDomain
    assert type(applicability) is ExcludedApplicability
    assert type(unavailable) is UnavailableFixedDateFact
    assert type(contradicted) is ContradictedFixedDateFact
    assert type(invalid) is InvalidBoundaryInput
    history_result = _produce(history_input)
    applicability_result = _produce(applicability_input)
    assert type(history_result) is Produced and history_result.plan.members == ()
    assert type(applicability_result) is Produced and applicability_result.plan.members == ()
    assert type(_produce(unavailable_input)) is PlanUnavailable
    assert type(_produce(contradicted_input)) is PlanContradicted
    assert type(_produce(invalid_input)) is PlanUnavailable


def test_terminal_precedence_preserves_nonwinning_reason_codes(
    primary_input: FinlandActualEnactedFixedDatePlanInput,
) -> None:
    first = primary_input.date_facts.facts[0]
    unresolved = FixedEntryIntoForceQualification(
        qualification_status=FixedEntryIntoForceQualificationStatus.UNRESOLVED,
        reason_code="fi_entry_into_force_act_ambiguous",
    )
    changed = _replace_first_fact(
        primary_input,
        dataclasses.replace(
            first,
            source_witness=None,
            qualification=unresolved,
            temporal_authority=None,
        ),
    )
    closed = _close(changed)
    relation = closed.relations[0]
    reasons = {observation.reason_code for observation in relation.observations}

    assert type(relation.terminal) is UnavailableFixedDateFact
    assert FinlandActualEnactedFixedDateClosureReason.SOURCE_PROJECTION_ABSENT in reasons
    assert FinlandActualEnactedFixedDateClosureReason.QUALIFICATION_UNRESOLVED in reasons
    assert FinlandActualEnactedFixedDateClosureReason.POLICY_EXCLUDED not in reasons
    assert type(produce_finland_actual_enacted_fixed_date_plan(closed)) is PlanUnavailable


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
        temporal_authority=None,
    )
    second = primary_input.date_facts.facts[1]
    populations = (
        FinlandActualEnactedFixedDateFactPopulation.from_facts((qualified, unresolved, second)),
        FinlandActualEnactedFixedDateFactPopulation.from_facts((unresolved, qualified, second)),
    )
    closed = tuple(_close(dataclasses.replace(primary_input, date_facts=population)) for population in populations)
    results = tuple(produce_finland_actual_enacted_fixed_date_plan(item) for item in closed)

    assert populations[0].claimed_population_root == populations[1].claimed_population_root
    assert type(closed[0].relations[0].terminal) is InvalidBoundaryInput
    assert type(closed[1].relations[0].terminal) is InvalidBoundaryInput
    assert closed[0].relations[0].observations == closed[1].relations[0].observations
    assert tuple(relation.relation_root for relation in closed[0].relations) == tuple(
        relation.relation_root for relation in closed[1].relations
    )
    assert closed[0].closed_input_root == closed[1].closed_input_root
    assert type(results[0]) is PlanUnavailable and type(results[1]) is PlanUnavailable
    assert results[0].account.account_root == results[1].account.account_root
    assert results[0] == results[1]


def test_extra_fact_is_conserved_as_an_unavailable_population_residual(
    primary_input: FinlandActualEnactedFixedDatePlanInput,
) -> None:
    extra = dataclasses.replace(
        primary_input.date_facts.facts[0],
        occurrence_id="sha256:" + "9" * 64,
    )
    changed = dataclasses.replace(
        primary_input,
        date_facts=FinlandActualEnactedFixedDateFactPopulation.from_facts((*primary_input.date_facts.facts, extra)),
    )
    closed = _close(changed)
    result = produce_finland_actual_enacted_fixed_date_plan(closed)

    assert type(result) is PlanUnavailable
    assert len(closed.residuals) == 1
    assert closed.residuals[0].reason_code is FinlandActualEnactedFixedDateClosureReason.EXTRA_FACT
    assert closed.residuals[0].fact_ref == plan_owner._declared_fact_commitment_root(extra)


def test_mixed_occurrence_dates_contradict_the_handoff_date(
    primary_input: FinlandActualEnactedFixedDatePlanInput,
) -> None:
    first = _fact_with_effective_date(primary_input.date_facts.facts[0], dt.date(2026, 1, 27))
    mixed = _replace_first_fact(primary_input, first)
    closed = _close(mixed)
    result = produce_finland_actual_enacted_fixed_date_plan(closed)

    assert [type(relation.terminal) for relation in closed.relations] == [
        ContradictedFixedDateFact,
        IncludedFixedDateOccurrence,
    ]
    assert closed.law_wide_effective_date == "2026-01-26"
    assert type(result) is PlanContradicted
    assert result.account.plan_value_root is None


def test_invalid_boundary_terminal_rejects_exact_member_reason(
    primary_input: FinlandActualEnactedFixedDatePlanInput,
) -> None:
    terminal = _relation_for_first(primary_input).terminal
    assert type(terminal) is IncludedFixedDateOccurrence
    observation = plan_owner.FinlandActualEnactedFixedDateRelationObservation(
        reason_code=FinlandActualEnactedFixedDateClosureReason.EXACT_MEMBER,
        witness_refs=(terminal.subject.occurrence_id,),
    )

    with pytest.raises(
        FinlandActualEnactedFixedDatePlanInvariantError,
        match="outside its closed subset",
    ):
        InvalidBoundaryInput(
            subject=terminal.subject,
            reason_code=observation.reason_code,
            witness_refs=observation.witness_refs,
        )


@pytest.mark.parametrize(
    ("terminal_type", "wrong_reason"),
    [
        (ExcludedHistoryDomain, FinlandActualEnactedFixedDateClosureReason.POLICY_EXCLUDED),
        (ExcludedApplicability, FinlandActualEnactedFixedDateClosureReason.SOURCE_DOMAIN_EXCLUDED),
        (UnavailableFixedDateFact, FinlandActualEnactedFixedDateClosureReason.SOURCE_DOMAIN_EXCLUDED),
        (ContradictedFixedDateFact, FinlandActualEnactedFixedDateClosureReason.MISSING_FACT),
    ],
)
def test_nonmember_terminal_constructors_reject_reasons_outside_closed_subset(
    primary_input: FinlandActualEnactedFixedDatePlanInput,
    terminal_type: (
        type[ExcludedHistoryDomain]
        | type[ExcludedApplicability]
        | type[UnavailableFixedDateFact]
        | type[ContradictedFixedDateFact]
    ),
    wrong_reason: FinlandActualEnactedFixedDateClosureReason,
) -> None:
    included = _relation_for_first(primary_input).terminal
    assert type(included) is IncludedFixedDateOccurrence

    with pytest.raises(
        FinlandActualEnactedFixedDatePlanInvariantError,
        match="outside its closed subset",
    ):
        terminal_type(
            subject=included.subject,
            reason_code=wrong_reason,
            witness_refs=(included.subject.occurrence_id,),
        )


def test_included_terminal_relation_rejects_a_nonmember_winner(
    primary_input: FinlandActualEnactedFixedDatePlanInput,
) -> None:
    included = _relation_for_first(primary_input).terminal
    assert type(included) is IncludedFixedDateOccurrence
    observation = plan_owner.FinlandActualEnactedFixedDateRelationObservation(
        reason_code=FinlandActualEnactedFixedDateClosureReason.POLICY_EXCLUDED,
        witness_refs=(included.subject.occurrence_id,),
    )

    with pytest.raises(
        FinlandActualEnactedFixedDatePlanInvariantError,
        match="applicability winner",
    ):
        FinlandActualEnactedFixedDateOccurrenceRelation(
            terminal=included,
            observations=(observation,),
        )


@pytest.mark.parametrize(
    ("higher_reason", "lower_reason"),
    [
        (
            FinlandActualEnactedFixedDateClosureReason.DUPLICATE_FACT,
            FinlandActualEnactedFixedDateClosureReason.MISSING_FACT,
        ),
        (
            FinlandActualEnactedFixedDateClosureReason.MISSING_FACT,
            FinlandActualEnactedFixedDateClosureReason.SOURCE_SUBJECT_DISAGREEMENT,
        ),
        (
            FinlandActualEnactedFixedDateClosureReason.SOURCE_SUBJECT_DISAGREEMENT,
            FinlandActualEnactedFixedDateClosureReason.SOURCE_DOMAIN_EXCLUDED,
        ),
        (
            FinlandActualEnactedFixedDateClosureReason.SOURCE_DOMAIN_EXCLUDED,
            FinlandActualEnactedFixedDateClosureReason.POLICY_EXCLUDED,
        ),
        (
            FinlandActualEnactedFixedDateClosureReason.POLICY_EXCLUDED,
            FinlandActualEnactedFixedDateClosureReason.EXACT_MEMBER,
        ),
    ],
)
def test_relation_constructor_rejects_each_adjacent_lower_precedence_terminal(
    primary_input: FinlandActualEnactedFixedDatePlanInput,
    higher_reason: FinlandActualEnactedFixedDateClosureReason,
    lower_reason: FinlandActualEnactedFixedDateClosureReason | None,
) -> None:
    included = _relation_for_first(primary_input).terminal
    assert type(included) is IncludedFixedDateOccurrence
    subject = included.subject
    witness_refs = (subject.occurrence_id,)
    observations = [
        plan_owner.FinlandActualEnactedFixedDateRelationObservation(
            reason_code=higher_reason,
            witness_refs=witness_refs,
        )
    ]
    if lower_reason is FinlandActualEnactedFixedDateClosureReason.MISSING_FACT:
        lower = UnavailableFixedDateFact(
            subject=subject,
            reason_code=lower_reason,
            witness_refs=witness_refs,
        )
    elif lower_reason is FinlandActualEnactedFixedDateClosureReason.SOURCE_SUBJECT_DISAGREEMENT:
        lower = ContradictedFixedDateFact(
            subject=subject,
            reason_code=lower_reason,
            witness_refs=witness_refs,
        )
    elif lower_reason is FinlandActualEnactedFixedDateClosureReason.SOURCE_DOMAIN_EXCLUDED:
        lower = ExcludedHistoryDomain(
            subject=subject,
            reason_code=lower_reason,
            witness_refs=witness_refs,
        )
    elif lower_reason is FinlandActualEnactedFixedDateClosureReason.POLICY_EXCLUDED:
        lower = ExcludedApplicability(
            subject=subject,
            reason_code=lower_reason,
            witness_refs=witness_refs,
        )
    else:
        lower = included
    if lower_reason is not None:
        lower_witness_refs = (
            (subject.occurrence_id, subject.replace_action_root)
            if lower_reason is FinlandActualEnactedFixedDateClosureReason.EXACT_MEMBER
            else witness_refs
        )
        observations.append(
            plan_owner.FinlandActualEnactedFixedDateRelationObservation(
                reason_code=lower_reason,
                witness_refs=lower_witness_refs,
            )
        )
    canonical = tuple(sorted(observations, key=lambda item: (item.reason_code.value, item.witness_refs)))

    with pytest.raises(
        FinlandActualEnactedFixedDatePlanInvariantError,
        match="relation terminal disagrees",
    ):
        FinlandActualEnactedFixedDateOccurrenceRelation(
            terminal=lower,
            observations=canonical,
        )


def test_relation_constructor_rejects_reason_and_witness_mismatches(
    primary_input: FinlandActualEnactedFixedDatePlanInput,
) -> None:
    included = _relation_for_first(primary_input).terminal
    assert type(included) is IncludedFixedDateOccurrence
    subject = included.subject
    duplicate = plan_owner.FinlandActualEnactedFixedDateRelationObservation(
        reason_code=FinlandActualEnactedFixedDateClosureReason.DUPLICATE_FACT,
        witness_refs=(subject.occurrence_id,),
    )
    stale = plan_owner.FinlandActualEnactedFixedDateRelationObservation(
        reason_code=FinlandActualEnactedFixedDateClosureReason.STALE_W2A_BINDING,
        witness_refs=(subject.occurrence_id,),
    )
    wrong_reason = InvalidBoundaryInput(
        subject=subject,
        reason_code=FinlandActualEnactedFixedDateClosureReason.STALE_W2A_BINDING,
        witness_refs=stale.witness_refs,
    )
    wrong_witness = InvalidBoundaryInput(
        subject=subject,
        reason_code=FinlandActualEnactedFixedDateClosureReason.DUPLICATE_FACT,
        witness_refs=(subject.replace_action_root,),
    )

    with pytest.raises(FinlandActualEnactedFixedDatePlanInvariantError, match="invalid-boundary winner"):
        FinlandActualEnactedFixedDateOccurrenceRelation(
            terminal=wrong_reason,
            observations=tuple(sorted((duplicate, stale), key=lambda item: item.reason_code.value)),
        )
    with pytest.raises(FinlandActualEnactedFixedDatePlanInvariantError, match="invalid-boundary winner"):
        FinlandActualEnactedFixedDateOccurrenceRelation(
            terminal=wrong_witness,
            observations=(duplicate,),
        )


def test_closed_input_constructor_rejects_an_inconsistent_relation_population(
    primary_input: FinlandActualEnactedFixedDatePlanInput,
) -> None:
    closed = _close(primary_input)
    inconsistent = copy.copy(closed.relations[0])
    object.__setattr__(
        inconsistent,
        "observations",
        (
            plan_owner.FinlandActualEnactedFixedDateRelationObservation(
                reason_code=FinlandActualEnactedFixedDateClosureReason.POLICY_EXCLUDED,
                witness_refs=(inconsistent.terminal.subject.occurrence_id,),
            ),
        ),
    )

    with pytest.raises(FinlandActualEnactedFixedDatePlanInvariantError, match="applicability winner"):
        dataclasses.replace(
            closed,
            relations=(inconsistent, *closed.relations[1:]),
        )


def test_included_terminal_cannot_duplicate_population_owned_facts(
    primary_input: FinlandActualEnactedFixedDatePlanInput,
) -> None:
    closed = _close(primary_input)
    relation = closed.relations[0]
    terminal = relation.terminal
    assert type(terminal) is IncludedFixedDateOccurrence
    duplicate_fields = {
        "effective_date": "2026-01-27",
        "profile_id": closed.profile_id,
        "profile_root": closed.profile_root,
        "policy_root": closed.policy_root,
        "source_use_evidence_root": terminal.subject.w2a_source_evidence_root,
    }
    assert set(duplicate_fields).isdisjoint(
        field.name for field in dataclasses.fields(IncludedFixedDateOccurrence)
    )
    for field_name, value in duplicate_fields.items():
        with pytest.raises(TypeError, match="unexpected keyword argument"):
            dataclasses.replace(terminal, **{field_name: value})


def test_closed_subject_requires_the_typed_whole_section_region(
    primary_input: FinlandActualEnactedFixedDatePlanInput,
) -> None:
    terminal = _relation_for_first(primary_input).terminal
    assert type(terminal) is IncludedFixedDateOccurrence
    subsection = LegalAddress(path=(("subsection", "1"),))

    with pytest.raises(TypeError, match="whole-section type"):
        dataclasses.replace(terminal.subject, write_region=subsection)
    with pytest.raises(
        FinlandActualEnactedFixedDateWriteRegionError,
        match="whole-section address",
    ):
        FinlandActualEnactedFixedDateWholeSectionWriteRegion(address=subsection)


def test_missing_facts_preserve_stale_w2a_invalidity(
    primary_input: FinlandActualEnactedFixedDatePlanInput,
) -> None:
    stale_account = copy.copy(primary_input.checked_handoff.account)
    object.__setattr__(stale_account, "account_root", "sha256:" + "0" * 64)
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
    for relation in closed.relations:
        reasons = {item.reason_code for item in relation.observations}
        assert FinlandActualEnactedFixedDateClosureReason.STALE_W2A_BINDING in reasons
        assert FinlandActualEnactedFixedDateClosureReason.MISSING_FACT in reasons
    assert any(
        residual.reason_code is FinlandActualEnactedFixedDateClosureReason.STALE_W2A_BINDING
        for residual in closed.residuals
    )


class _OtherQualificationStatus(StrEnum):
    QUALIFIED = "qualified"


class _OtherLogicalKind(StrEnum):
    ACT_XML = "act_xml"


def test_wrong_exact_boundary_species_is_invalid(
    primary_input: FinlandActualEnactedFixedDatePlanInput,
) -> None:
    copied = copy.deepcopy(primary_input)
    first = copied.date_facts.facts[0]
    qualification = first.qualification
    assert qualification is not None
    object.__setattr__(
        qualification,
        "qualification_status",
        _OtherQualificationStatus.QUALIFIED,
    )

    closed = _close(copied)

    assert type(closed.relations[0].terminal) is InvalidBoundaryInput
    assert any(
        observation.reason_code is FinlandActualEnactedFixedDateClosureReason.WRONG_BOUNDARY_SPECIES
        for observation in closed.relations[0].observations
    )


def test_same_wire_value_wrong_enum_species_is_not_admitted(
    primary_input: FinlandActualEnactedFixedDatePlanInput,
) -> None:
    first = primary_input.date_facts.facts[0]
    projection = copy.deepcopy(first.source_witness)
    assert projection is not None and projection.record is not None
    object.__setattr__(
        projection.record.source_record,
        "logical_kind",
        _OtherLogicalKind.ACT_XML,
    )
    changed = _replace_first_fact(
        primary_input,
        dataclasses.replace(first, source_witness=projection),
    )

    relation = _relation_for_first(changed)

    assert type(relation.terminal) is InvalidBoundaryInput
    assert any(
        item.reason_code is FinlandActualEnactedFixedDateClosureReason.WRONG_BOUNDARY_SPECIES
        for item in relation.observations
    )


@pytest.mark.parametrize(
    ("mutation", "terminal_type"),
    (
        ("missing_source", UnavailableFixedDateFact),
        ("wrong_profile", ExcludedHistoryDomain),
        ("wrong_source_subject", ContradictedFixedDateFact),
        ("absent_authority", UnavailableFixedDateFact),
        ("deferred_authority", ExcludedHistoryDomain),
        ("unresolved_authority", ContradictedFixedDateFact),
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
        profile = dataclasses.replace(
            profile,
            source_role="coherent_other_history_domain",
        )
    elif mutation == "wrong_source_subject":
        projection = first.source_witness
        assert projection is not None
        changed_fact = dataclasses.replace(
            first,
            source_witness=dataclasses.replace(
                projection,
                source_statute="2099/999",
            ),
        )
    elif mutation == "absent_authority":
        changed_fact = dataclasses.replace(
            first,
            qualification=FixedEntryIntoForceQualification(
                qualification_status=FixedEntryIntoForceQualificationStatus.ABSENT,
                reason_code="fi_entry_into_force_source_unavailable",
            ),
            temporal_authority=None,
        )
    elif mutation == "deferred_authority":
        changed_fact = dataclasses.replace(
            first,
            qualification=FixedEntryIntoForceQualification(
                qualification_status=(FixedEntryIntoForceQualificationStatus.DEFERRED_TO_METADATA),
                reason_code="fi_entry_into_force_explicit_metadata_present",
            ),
            temporal_authority=None,
        )
    elif mutation == "unresolved_authority":
        changed_fact = dataclasses.replace(
            first,
            qualification=FixedEntryIntoForceQualification(
                qualification_status=(FixedEntryIntoForceQualificationStatus.UNRESOLVED),
                reason_code="fi_entry_into_force_act_ambiguous",
            ),
            temporal_authority=None,
        )
    elif mutation == "nondefault_policy":
        policy = BranchContext(
            authority_layer="proposal",
            legal_status="commenced",
            branch_id="synthetic-proposal",
        )
    elif mutation == "unknown_policy":
        policy = BranchContext(
            authority_layer="unbound",
            legal_status="unknown",
        )
    changed = dataclasses.replace(
        _replace_first_fact(primary_input, changed_fact),
        profile=profile,
        policy=policy,
    )

    assert type(_relation_for_first(changed).terminal) is terminal_type


def test_source_evidence_and_population_staleness_are_invalid(
    primary_input: FinlandActualEnactedFixedDatePlanInput,
) -> None:
    first = primary_input.date_facts.facts[0]
    projection = copy.deepcopy(first.source_witness)
    assert projection is not None and projection.record is not None
    object.__setattr__(
        projection.record,
        "record_leaf_hash",
        "sha256:" + "0" * 64,
    )
    stale_evidence = _replace_first_fact(
        primary_input,
        dataclasses.replace(first, source_witness=projection),
    )
    stale_population = dataclasses.replace(
        primary_input,
        date_facts=dataclasses.replace(
            primary_input.date_facts,
            claimed_population_root="sha256:" + "0" * 64,
        ),
    )

    assert type(_relation_for_first(stale_evidence).terminal) is InvalidBoundaryInput
    assert type(_relation_for_first(stale_population).terminal) is InvalidBoundaryInput


def test_cross_source_family_is_excluded_and_absent_authority_unavailable(
    primary_input: FinlandActualEnactedFixedDatePlanInput,
) -> None:
    first = primary_input.date_facts.facts[0]
    qualification, temporal = _cross_source_temporal_facts(first)
    cross_source = _replace_first_fact(
        primary_input,
        dataclasses.replace(
            first,
            qualification=qualification,
            temporal_authority=temporal,
        ),
    )
    absent = _replace_first_fact(
        primary_input,
        dataclasses.replace(
            first,
            qualification=FixedEntryIntoForceQualification(
                qualification_status=FixedEntryIntoForceQualificationStatus.ABSENT,
                reason_code="fi_entry_into_force_source_unavailable",
            ),
            temporal_authority=None,
        ),
    )

    assert type(_relation_for_first(cross_source).terminal) is ExcludedHistoryDomain
    assert type(_relation_for_first(absent).terminal) is UnavailableFixedDateFact


def test_caller_mutation_after_closure_cannot_change_plan_or_roots(
    primary_input: FinlandActualEnactedFixedDatePlanInput,
) -> None:
    copied = copy.deepcopy(primary_input)
    closed = _close(copied)
    before = produce_finland_actual_enacted_fixed_date_plan(closed)
    first = copied.date_facts.facts[0]
    qualification = first.qualification
    assert qualification is not None and qualification.authority is not None
    object.__setattr__(
        qualification.authority,
        "clause_text",
        "caller-mutated text after closure",
    )
    after = produce_finland_actual_enacted_fixed_date_plan(closed)

    assert before == after
    assert type(after) is Produced
    assert closed.closed_input_root == after.account.closed_input_root


def test_post_closure_corruption_fails_loud(
    primary_input: FinlandActualEnactedFixedDatePlanInput,
) -> None:
    closed = copy.copy(_close(primary_input))
    object.__setattr__(closed, "profile_root", "sha256:" + "0" * 64)

    with pytest.raises(
        FinlandActualEnactedFixedDatePlanInvariantError,
        match="closed input commitment changed",
    ):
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
    primary_input: FinlandActualEnactedFixedDatePlanInput,
) -> None:
    first_fact = primary_input.date_facts.facts[0]
    first_qualification, first_temporal = _cross_source_temporal_facts(
        first_fact,
        display="display alpha",
    )
    second_qualification, second_temporal = _cross_source_temporal_facts(
        first_fact,
        display="display beta",
    )
    first = _produce(
        _replace_first_fact(
            primary_input,
            dataclasses.replace(
                first_fact,
                qualification=first_qualification,
                temporal_authority=first_temporal,
            ),
        )
    )
    second = _produce(
        _replace_first_fact(
            primary_input,
            dataclasses.replace(
                first_fact,
                qualification=second_qualification,
                temporal_authority=second_temporal,
            ),
        )
    )

    assert type(first) is Produced and type(second) is Produced
    assert first.plan.plan_value_root == second.plan.plan_value_root
    assert first.account.account_root == second.account.account_root


def _input_with_effective_date(
    plan_input: FinlandActualEnactedFixedDatePlanInput,
    value: dt.date,
) -> FinlandActualEnactedFixedDatePlanInput:
    changed_facts = tuple(_fact_with_effective_date(fact, value) for fact in plan_input.date_facts.facts)
    return dataclasses.replace(
        plan_input,
        date_facts=FinlandActualEnactedFixedDateFactPopulation.from_facts(changed_facts),
        law_wide_effective_date=value,
    )


def _fact_with_effective_date(
    fact: FinlandActualEnactedFixedDateFactInput,
    value: dt.date,
) -> FinlandActualEnactedFixedDateFactInput:
    qualification = fact.qualification
    temporal = fact.temporal_authority
    assert qualification is not None and qualification.authority is not None
    assert temporal is not None
    rule = dataclasses.replace(
        qualification.authority.activation_rule,
        effective_date=value.isoformat(),
    )
    authority = dataclasses.replace(
        qualification.authority,
        effective_date=value,
        activation_rule=rule,
    )
    return dataclasses.replace(
        fact,
        qualification=dataclasses.replace(qualification, authority=authority),
        temporal_authority=dataclasses.replace(
            temporal,
            effective_date=value,
            primary_activation_rule=rule,
            fixed_entry_into_force_authority=authority,
        ),
    )


def _closed_without_first_member(
    plan_input: FinlandActualEnactedFixedDatePlanInput,
):
    closed = _close(plan_input)
    relation = closed.relations[0]
    terminal = relation.terminal
    assert type(terminal) is IncludedFixedDateOccurrence
    reason = FinlandActualEnactedFixedDateClosureReason.SOURCE_DOMAIN_EXCLUDED
    observation = plan_owner.FinlandActualEnactedFixedDateRelationObservation(
        reason_code=reason,
        witness_refs=(terminal.subject.occurrence_id,),
    )
    replacement = FinlandActualEnactedFixedDateOccurrenceRelation(
        terminal=ExcludedHistoryDomain(
            subject=terminal.subject,
            reason_code=reason,
            witness_refs=observation.witness_refs,
        ),
        observations=(observation,),
    )
    return dataclasses.replace(
        closed,
        relations=(replacement, *closed.relations[1:]),
    )


def _closed_with_first_subject_change(
    plan_input: FinlandActualEnactedFixedDatePlanInput,
    **changes: object,
):
    closed = _close(plan_input)
    relation = closed.relations[0]
    terminal = relation.terminal
    assert type(terminal) is IncludedFixedDateOccurrence
    old_subject = terminal.subject
    new_subject = dataclasses.replace(old_subject, **changes)
    new_terminal = dataclasses.replace(terminal, subject=new_subject)
    observations = tuple(
        dataclasses.replace(
            observation,
            witness_refs=(new_subject.occurrence_id, new_subject.replace_action_root),
        )
        if observation.reason_code is FinlandActualEnactedFixedDateClosureReason.EXACT_MEMBER
        else observation
        for observation in relation.observations
    )
    new_relation = FinlandActualEnactedFixedDateOccurrenceRelation(
        terminal=new_terminal,
        observations=observations,
    )
    rows = []
    for row in closed.input_crosswalk:
        if (
            row.owner_kind is FinlandPlanInputOwnerKind.POSITIVE_OCCURRENCE
            and row.input_ref == old_subject.occurrence_id
            and row.owner_ref == old_subject.replace_action_root
        ):
            rows.append(
                dataclasses.replace(
                    row,
                    input_ref=new_subject.occurrence_id,
                    owner_ref=new_subject.replace_action_root,
                )
            )
        else:
            rows.append(row)
    return dataclasses.replace(
        closed,
        relations=(new_relation, *closed.relations[1:]),
        input_crosswalk=tuple(sorted(rows, key=plan_owner._crosswalk_sort_key)),
    )


def _assert_plan_and_account_change(first: Produced, second: Produced) -> None:
    assert first.plan.plan_value_root != second.plan.plan_value_root
    assert first.account.account_root != second.account.account_root


def test_nine_row_equality_matrix_is_exact(
    primary_input: FinlandActualEnactedFixedDatePlanInput,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    base_closed = _close(primary_input)
    base = produce_finland_actual_enacted_fixed_date_plan(base_closed)
    assert type(base) is Produced
    original_producer_id = plan_owner._PLAN_PRODUCER_ID

    changed_date = _produce(_input_with_effective_date(primary_input, dt.date(2026, 1, 27)))
    assert type(changed_date) is Produced
    _assert_plan_and_account_change(base, changed_date)

    changed_inclusion = produce_finland_actual_enacted_fixed_date_plan(_closed_without_first_member(primary_input))
    assert isinstance(changed_inclusion, Produced)
    _assert_plan_and_account_change(base, changed_inclusion)

    changed_occurrence = produce_finland_actual_enacted_fixed_date_plan(
        _closed_with_first_subject_change(
            primary_input,
            occurrence_id="sha256:" + "1" * 64,
        )
    )
    assert isinstance(changed_occurrence, Produced)
    _assert_plan_and_account_change(base, changed_occurrence)

    changed_action = produce_finland_actual_enacted_fixed_date_plan(
        _closed_with_first_subject_change(
            primary_input,
            replace_action_root="sha256:" + "2" * 64,
        )
    )
    assert isinstance(changed_action, Produced)
    _assert_plan_and_account_change(base, changed_action)

    changed_region = produce_finland_actual_enacted_fixed_date_plan(
        _closed_with_first_subject_change(
            primary_input,
            write_region=FinlandActualEnactedFixedDateWholeSectionWriteRegion(
                address=LegalAddress(path=(("section", "99"),))
            ),
        )
    )
    assert isinstance(changed_region, Produced)
    _assert_plan_and_account_change(base, changed_region)

    changed_profile = _produce(
        dataclasses.replace(
            primary_input,
            profile=dataclasses.replace(
                primary_input.profile,
                source_role="coherent_other_history_domain",
            ),
        )
    )
    changed_policy = _produce(
        dataclasses.replace(
            primary_input,
            policy=BranchContext(
                authority_layer="proposal",
                legal_status="commenced",
                branch_id="synthetic-proposal",
            ),
        )
    )
    assert type(changed_profile) is Produced and type(changed_policy) is Produced
    _assert_plan_and_account_change(base, changed_profile)
    _assert_plan_and_account_change(base, changed_policy)

    evidence_first = _produce(_input_with_exclusion_value(primary_input, "alpha"))
    evidence_second = _produce(_input_with_exclusion_value(primary_input, "beta"))
    assert type(evidence_first) is Produced and type(evidence_second) is Produced
    assert evidence_first.plan.plan_value_root == evidence_second.plan.plan_value_root
    assert evidence_first.account.account_root != evidence_second.account.account_root

    first_fact = primary_input.date_facts.facts[0]
    diagnostic_inputs = []
    for display in ("display alpha", "display beta"):
        qualification, temporal = _cross_source_temporal_facts(
            first_fact,
            display=display,
        )
        diagnostic_inputs.append(
            _replace_first_fact(
                primary_input,
                dataclasses.replace(
                    first_fact,
                    qualification=qualification,
                    temporal_authority=temporal,
                ),
            )
        )
    diagnostic_first = _produce(diagnostic_inputs[0])
    diagnostic_second = _produce(diagnostic_inputs[1])
    assert type(diagnostic_first) is Produced
    assert type(diagnostic_second) is Produced
    assert diagnostic_first.plan.plan_value_root == diagnostic_second.plan.plan_value_root
    assert diagnostic_first.account.account_root == diagnostic_second.account.account_root

    monkeypatch.setattr(plan_owner, "_PLAN_PRODUCER_ID", "producer-version-alpha")
    producer_first = produce_finland_actual_enacted_fixed_date_plan(base_closed)
    monkeypatch.setattr(plan_owner, "_PLAN_PRODUCER_ID", "producer-version-beta")
    producer_second = produce_finland_actual_enacted_fixed_date_plan(base_closed)
    assert isinstance(producer_first, Produced)
    assert isinstance(producer_second, Produced)
    assert producer_first.plan.plan_value_root == producer_second.plan.plan_value_root
    assert producer_first.account.account_root != producer_second.account.account_root

    monkeypatch.setattr(plan_owner, "_PLAN_PRODUCER_ID", original_producer_id)
    reordered = _produce(
        dataclasses.replace(
            primary_input,
            date_facts=FinlandActualEnactedFixedDateFactPopulation.from_facts(
                tuple(reversed(primary_input.date_facts.facts))
            ),
        )
    )
    assert type(reordered) is Produced
    assert base.plan.plan_value_root == reordered.plan.plan_value_root
    assert base.account.account_root == reordered.account.account_root


def test_closure_and_planner_surfaces_enforce_one_physical_waist() -> None:
    closure_signature = inspect.signature(close_finland_actual_enacted_fixed_date_plan_input)
    planner_signature = inspect.signature(produce_finland_actual_enacted_fixed_date_plan)
    assert tuple(closure_signature.parameters) == ("ingress",)
    assert tuple(planner_signature.parameters) == ("closed_input",)
    hints = typing.get_type_hints(produce_finland_actual_enacted_fixed_date_plan)
    surface = " ".join(repr(value) for value in hints.values())
    assert "FinlandActualEnactedFixedDateClosedInput" in surface
    for forbidden in (
        "FinlandCheckedCompiledExactSectionReplace",
        "CompiledExactSectionReplace",
        "FiSourceWitnessProjection",
        "FixedEntryIntoForceQualification",
        "AmendmentTemporalAuthority",
        "ResolvedOp",
        "LegalOperation",
        "ReplayState",
        "IRNode",
    ):
        assert forbidden not in surface


def test_closure_phase_wall_has_one_rich_reader_and_closed_helper_types() -> None:
    rich_names = (
        "SourceWitnessRecord",
        "FiSourceWitnessProjection",
        "FixedEntryIntoForceQualification",
        "FixedEntryIntoForceAuthority",
        "AmendmentTemporalAuthority",
        "BranchContext",
        "FinlandCheckedCompiledExactSectionReplace",
        "CompiledExactSectionReplace",
        "FinlandSourceFormulaOccurrence",
        "FinlandActualEnactedFixedDatePlanInput",
    )
    for helper in plan_owner._CLOSURE_PHASE_B_HELPERS:
        hints = typing.get_type_hints(helper)
        hint_surface = " ".join(repr(value) for value in hints.values())
        source_surface = inspect.getsource(helper)
        hint_names = set(re.findall(r"[A-Za-z_][A-Za-z0-9_]*", hint_surface))
        source_names = set(re.findall(r"[A-Za-z_][A-Za-z0-9_]*", source_surface))
        for rich_name in rich_names:
            assert rich_name not in hint_names
            assert rich_name not in source_names

    rich_readers = []
    for _, function in inspect.getmembers(plan_owner, inspect.isfunction):
        hints = typing.get_type_hints(function)
        if any(
            value is FinlandActualEnactedFixedDatePlanInput
            for name, value in hints.items()
            if name != "return"
        ):
            rich_readers.append(function)
    assert rich_readers == [plan_owner._project_ingress]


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
        "def __setattr__",
        "verify_finland_compiled_exact_section_replace",
        "recompute_leaf_hash",
        "recompute_residuals",
        "recompute_id",
        "_relation_runtime_type_shape",
        "restore_plan_input",
        "SameDate",
        "Withheld",
        "TemporalStandaloneEvent",
    ):
        assert forbidden not in source
    tree = compile(source, str(Path(plan_owner.__file__)), "exec", flags=0x400)
    assert tree is not None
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
    _project_ingress,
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
r = produce_finland_actual_enacted_fixed_date_plan(
    close_finland_actual_enacted_fixed_date_plan_input(_project_ingress(i))
)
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
    PlanUnavailable,
    _project_ingress,
    close_finland_actual_enacted_fixed_date_plan_input,
    produce_finland_actual_enacted_fixed_date_plan,
)
from lawvm.finland.effective_date_authority import (
    FixedEntryIntoForceQualification,
    FixedEntryIntoForceQualificationStatus,
)
from tests.test_fi_actual_enacted_fixed_date_plan import _real_input
from tests.test_fi_compiled_exact_section_replace import _request
i = _real_input(amendment_id="2026/87", parent_id="2023/127", request=_request())
qualified = i.date_facts.facts[0]
unresolved = dataclasses.replace(
    qualified,
    qualification=FixedEntryIntoForceQualification(
        qualification_status=FixedEntryIntoForceQualificationStatus.UNRESOLVED,
        reason_code="fi_entry_into_force_act_ambiguous",
    ),
    temporal_authority=None,
)
second = i.date_facts.facts[1]
populations = (
    FinlandActualEnactedFixedDateFactPopulation.from_facts((qualified, unresolved, second)),
    FinlandActualEnactedFixedDateFactPopulation.from_facts((unresolved, qualified, second)),
)
closed = tuple(
    close_finland_actual_enacted_fixed_date_plan_input(
        _project_ingress(dataclasses.replace(i, date_facts=p))
    )
    for p in populations
)
results = tuple(produce_finland_actual_enacted_fixed_date_plan(item) for item in closed)
assert closed[0].closed_input_root == closed[1].closed_input_root
assert closed[0].relations[0].observations == closed[1].relations[0].observations
assert type(results[0]) is PlanUnavailable and type(results[1]) is PlanUnavailable
assert results[0].account.account_root == results[1].account.account_root
print(
    populations[0].claimed_population_root,
    closed[0].closed_input_root,
    results[0].account.account_root,
    type(results[0]).__name__,
)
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
