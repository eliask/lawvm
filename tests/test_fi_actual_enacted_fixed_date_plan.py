"""Closed-account tests for the internal Finland fixed-date planner."""

import copy
import dataclasses
import datetime as dt
import hashlib
import inspect
import os
import subprocess
import sys
import typing
from pathlib import Path

import lxml.etree as etree
import pytest

import lawvm.finland.actual_enacted_fixed_date_plan as plan_owner
from lawvm.core.branch_authority import BranchContext, DEFAULT_ENACTED_CONTEXT
from lawvm.core.provenance import OperationSource, SourceAnchor
from lawvm.core.temporal import (
    ActivationRule,
    TemporalEvent,
    TemporalEventBindingMode,
    TemporalScope,
)
from lawvm.core.timeline_temporal_events import TemporalStandaloneEvent
from lawvm.finland.actual_enacted_fixed_date_plan import (
    FINLAND_ACTUAL_ENACTED_FIXED_DATE_PLAN_PROFILE,
    ActualEnactedFixedDateDomainExcluded,
    ActualEnactedFixedDateFactContradicted,
    ActualEnactedFixedDateFactInvalid,
    ActualEnactedFixedDateFactUnavailable,
    ActualEnactedFixedDateMember,
    Contradicted,
    ContradictedStandaloneEvent,
    Conflicting,
    ExcludedApplicability,
    ExcludedEventApplicability,
    ExcludedEventHistoryDomain,
    FinlandActualEnactedFixedDateCommittedContributionPopulation,
    FinlandActualEnactedFixedDateFactInput,
    FinlandActualEnactedFixedDateFactPopulation,
    FinlandActualEnactedFixedDateJoinReason,
    FinlandActualEnactedFixedDateMigrationPopulation,
    FinlandActualEnactedFixedDatePlanInput,
    FinlandActualEnactedFixedDatePlanInputSnapshot,
    FinlandActualEnactedFixedDatePlanProfile,
    FinlandActualEnactedFixedDatePlanReason,
    FinlandActualEnactedFixedDateStandaloneEventPopulation,
    FinlandActualEnactedFixedDateJoinCheck,
    FinlandPlanComputationStatus,
    IncludedExecutable,
    Invalid,
    InvalidStandaloneEvent,
    PlanContradicted,
    PlanUnavailable,
    Produced,
    SameDateConflict,
    Unavailable,
    UnavailableStandaloneEvent,
    Withheld,
    _same_date_conflicts,
    consume_finland_actual_enacted_fixed_date_plan_input,
    join_finland_actual_enacted_fixed_date_occurrence,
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
    FI_TYPED_ENTRY_INTO_FORCE_STEP,
    FI_TYPED_CROSS_SOURCE_COMMENCEMENT_STEP,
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
    FinlandCompiledExactSectionReplaceHandoffAlreadyConsumed,
    ProcessResultBuilder,
    _CheckedCompiledExactSectionReplaceHandoffState,
)
from lawvm.finland.process_temporal_authority import AmendmentTemporalAuthority
from lawvm.finland.source_formula_carriage import (
    FinlandSourceFormulaOccurrenceRequest,
)
from lawvm.substrate.roots import leaf_hash
from lawvm.substrate.source import SourceRole
from lawvm.core.promotion_chain_carriers.source_set import SourceWitnessRecord
from tests.test_fi_compiled_exact_section_replace import (
    _all_unavailable_population,
    _request,
    _run_process_route,
)


def _checked(population) -> FinlandCheckedCompiledExactSectionReplace:
    account = adapt_finland_amendment_member_effect_population(
        checked_population=population
    )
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
    events: tuple[TemporalStandaloneEvent, ...] = (),
    profile: FinlandActualEnactedFixedDatePlanProfile = (
        FINLAND_ACTUAL_ENACTED_FIXED_DATE_PLAN_PROFILE
    ),
    policy: BranchContext = DEFAULT_ENACTED_CONTEXT,
    fact_population: FinlandActualEnactedFixedDateFactPopulation | None = None,
    event_population: (
        FinlandActualEnactedFixedDateStandaloneEventPopulation | None
    ) = None,
    migrations: FinlandActualEnactedFixedDateMigrationPopulation | None = None,
    contributions: (
        FinlandActualEnactedFixedDateCommittedContributionPopulation | None
    ) = None,
) -> FinlandActualEnactedFixedDatePlanInput:
    return FinlandActualEnactedFixedDatePlanInput(
        checked_handoff=checked,
        date_facts=(
            fact_population
            if fact_population is not None
            else FinlandActualEnactedFixedDateFactPopulation.from_facts(facts)
        ),
        standalone_events=(
            event_population
            if event_population is not None
            else FinlandActualEnactedFixedDateStandaloneEventPopulation.from_events(
                events
            )
        ),
        profile=profile,
        policy=policy,
        migrations=(
            migrations
            if migrations is not None
            else FinlandActualEnactedFixedDateMigrationPopulation.empty()
        ),
        committed_contributions=(
            contributions
            if contributions is not None
            else FinlandActualEnactedFixedDateCommittedContributionPopulation.empty()
        ),
    )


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
        FinlandActualEnactedFixedDateFactInput(
            occurrence=terminal,
            source_witness=projections[0],
            qualification=qualification,
            temporal_authority=temporal,
        )
        for terminal in checked.account.member_terminals
        if type(terminal) is CompiledExactSectionReplace
    )
    return _plan_input(checked, facts=facts)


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


def _input_with_exclusion_value(
    plan_input: FinlandActualEnactedFixedDatePlanInput,
    marker: str,
) -> FinlandActualEnactedFixedDatePlanInput:
    """Change only the typed target-state exclusion in one retained fact."""

    first = plan_input.date_facts.facts[0]
    qualification = first.qualification
    temporal_authority = first.temporal_authority
    assert qualification is not None
    authority = qualification.authority
    assert authority is not None
    clause_text = f"target-state commencement witness {marker}"
    byte_offset = authority.source_anchor.byte_offset + 100 + len(marker)
    exclusion = ExcludedTargetStateCommencement(
        source_locator=(
            "hcontainer:name=statuteTextWrapper/content/"
            f"p[target-state@byte:{byte_offset}]"
        ),
        clause_text=clause_text,
        surface_rule_id="meta_parse:commencement_target_provision",
        scope=MetaClauseScope.TARGET_PROVISION,
        source_anchor=SourceAnchor(
            source_artifact_id=authority.source_ref,
            byte_offset=byte_offset,
            byte_len=len(clause_text.encode("utf-8")),
            quote_hash=(
                "sha256:"
                + hashlib.sha256(clause_text.encode("utf-8")).hexdigest()
            ),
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
    assert temporal_authority is not None
    changed_temporal_authority = dataclasses.replace(
        temporal_authority,
        fixed_entry_into_force_authority=changed_authority,
    )
    changed_fact = dataclasses.replace(
        first,
        qualification=changed_qualification,
        temporal_authority=changed_temporal_authority,
    )
    return dataclasses.replace(
        plan_input,
        date_facts=FinlandActualEnactedFixedDateFactPopulation.from_facts(
            (changed_fact, *plan_input.date_facts.facts[1:])
        ),
    )


def test_typed_authority_exclusions_are_injective_in_fact_and_account_identity(
    primary_input: FinlandActualEnactedFixedDatePlanInput,
) -> None:
    first_input = _input_with_exclusion_value(primary_input, "alpha")
    second_input = _input_with_exclusion_value(primary_input, "beta")
    first = produce_finland_actual_enacted_fixed_date_plan(plan_input=first_input)
    second = produce_finland_actual_enacted_fixed_date_plan(plan_input=second_input)

    assert type(first) is Produced
    assert type(second) is Produced
    assert first.plan.plan_value_root == second.plan.plan_value_root
    assert first.account.plan_value_root == second.account.plan_value_root
    assert (
        first_input.date_facts.claimed_population_root
        != second_input.date_facts.claimed_population_root
    )
    assert first.account.account_root != second.account.account_root
    assert (
        type(first.account.input_package)
        is FinlandActualEnactedFixedDatePlanInputSnapshot
    )
    assert (
        type(second.account.input_package)
        is FinlandActualEnactedFixedDatePlanInputSnapshot
    )
    assert (
        first.account.input_package.projection_root
        != second.account.input_package.projection_root
    )
    assert (
        first.account.input_package.input_subject_root
        == first.account.input_subject_root
    )
    assert (
        second.account.input_package.input_subject_root
        == second.account.input_subject_root
    )
    first_facts = first.account.input_package.projection["date_facts"]
    second_facts = second.account.input_package.projection["date_facts"]
    assert first_facts != second_facts
    with pytest.raises(TypeError):
        first.account.input_package.projection["date_facts"] = second_facts
    assert first.account.input_subject_root != second.account.input_subject_root


def test_primary_join_and_disjoint_wave_are_exact(
    primary_input: FinlandActualEnactedFixedDatePlanInput,
) -> None:
    result = produce_finland_actual_enacted_fixed_date_plan(
        plan_input=primary_input
    )
    assert type(result) is Produced
    assert [type(joined.terminal) for joined in result.account.joins] == [
        ActualEnactedFixedDateMember,
        ActualEnactedFixedDateMember,
    ]
    assert [member.effective_instant for member in result.plan.members] == [
        "2026-01-26",
        "2026-01-26",
    ]
    assert [member.write_regions[0].path[0][1] for member in result.plan.members] == [
        "3",
        "4",
    ]
    assert result.plan.dependencies == ()
    assert result.plan.conflicts == ()
    assert len(result.plan.waves) == 1
    assert result.plan.waves[0].occurrence_member_refs == (
        result.plan.linearization.occurrence_member_refs
    )
    assert result.account.whole_work_programme is FinlandPlanComputationStatus.NOT_COMPUTED
    assert result.account.base_origin is FinlandPlanComputationStatus.NOT_COMPUTED
    assert result.authorizes_mutation is False
    assert result.replay_authorized is False
    assert result.plan.authorizes_mutation is False
    assert result.plan.replay_authorized is False


def test_replication_join_is_singleton_at_exact_date(
    replication_input: FinlandActualEnactedFixedDatePlanInput,
) -> None:
    result = produce_finland_actual_enacted_fixed_date_plan(
        plan_input=replication_input
    )
    assert type(result) is Produced
    assert len(result.plan.members) == 1
    assert result.plan.members[0].effective_instant == "2026-02-01"
    assert result.plan.members[0].write_regions[0].path == (("section", "1"),)
    assert result.plan.dependencies == result.plan.conflicts == ()


def test_join_has_nine_checks_and_explicit_terminal_precedence(
    primary_input: FinlandActualEnactedFixedDatePlanInput,
) -> None:
    fact = primary_input.date_facts.facts[0]
    occurrence = fact.occurrence
    joined = join_finland_actual_enacted_fixed_date_occurrence(
        checked=primary_input.checked_handoff,
        occurrence=occurrence,
        source_witness=None,
        qualification=None,
        temporal_authority=None,
        policy=BranchContext(
            authority_layer="proposal",
            legal_status="commenced",
            branch_id="synthetic-proposal",
        ),
        profile=FINLAND_ACTUAL_ENACTED_FIXED_DATE_PLAN_PROFILE,
        aggregate_root_matches=False,
    )
    assert tuple(result.check for result in joined.check_results) == tuple(
        FinlandActualEnactedFixedDateJoinCheck
    )
    assert len(joined.check_results) == 9
    assert type(joined.terminal) is ActualEnactedFixedDateFactUnavailable


@pytest.mark.parametrize(
    ("mutation", "expected"),
    (
        ("missing_source", ActualEnactedFixedDateFactUnavailable),
        ("wrong_profile", ActualEnactedFixedDateDomainExcluded),
        ("wrong_source", ActualEnactedFixedDateFactContradicted),
        ("absent_authority", ActualEnactedFixedDateFactUnavailable),
        ("deferred_authority", ActualEnactedFixedDateDomainExcluded),
        ("unresolved_authority", ActualEnactedFixedDateFactContradicted),
        ("nondefault_policy", ActualEnactedFixedDateDomainExcluded),
        ("stale_w2a_root", ActualEnactedFixedDateFactInvalid),
        ("mismatched_aggregate", ActualEnactedFixedDateFactContradicted),
    ),
)
def test_join_negative_domain_matrix(
    primary_input: FinlandActualEnactedFixedDatePlanInput,
    mutation: str,
    expected: type,
) -> None:
    fact = primary_input.date_facts.facts[0]
    checked = primary_input.checked_handoff
    projection = fact.source_witness
    qualification = fact.qualification
    temporal = fact.temporal_authority
    policy = primary_input.policy
    profile = primary_input.profile
    aggregate_matches = True
    if mutation == "missing_source":
        projection = None
    elif mutation == "wrong_profile":
        profile = dataclasses.replace(profile, source_role="official_checkpoint")
    elif mutation == "wrong_source":
        assert projection is not None
        projection = dataclasses.replace(projection, source_statute="2099/999")
    elif mutation == "absent_authority":
        qualification = FixedEntryIntoForceQualification(
            qualification_status=FixedEntryIntoForceQualificationStatus.ABSENT,
            reason_code="fi_entry_into_force_source_unavailable",
        )
    elif mutation == "deferred_authority":
        qualification = FixedEntryIntoForceQualification(
            qualification_status=(
                FixedEntryIntoForceQualificationStatus.DEFERRED_TO_METADATA
            ),
            reason_code="fi_entry_into_force_explicit_metadata_present",
        )
    elif mutation == "unresolved_authority":
        qualification = FixedEntryIntoForceQualification(
            qualification_status=FixedEntryIntoForceQualificationStatus.UNRESOLVED,
            reason_code="fi_entry_into_force_act_ambiguous",
        )
    elif mutation == "nondefault_policy":
        policy = BranchContext(
            authority_layer="proposal",
            legal_status="commenced",
            branch_id="synthetic-proposal",
        )
    elif mutation == "stale_w2a_root":
        stale_account = copy.copy(checked.account)
        object.__setattr__(stale_account, "account_root", "sha256:" + "0" * 64)
        checked = copy.copy(checked)
        object.__setattr__(checked, "account", stale_account)
    elif mutation == "mismatched_aggregate":
        aggregate_matches = False
    joined = join_finland_actual_enacted_fixed_date_occurrence(
        checked=checked,
        occurrence=fact.occurrence,
        source_witness=projection,
        qualification=qualification,
        temporal_authority=temporal,
        policy=policy,
        profile=profile,
        aggregate_root_matches=aggregate_matches,
    )
    assert type(joined.terminal) is expected


def _cross_source_temporal_facts(
    fact: FinlandActualEnactedFixedDateFactInput,
) -> tuple[FixedEntryIntoForceQualification, AmendmentTemporalAuthority]:
    trigger_source = "2027/11"
    clause_text = (
        "Tama myohempi saados tulee voimaan 1 paivana tammikuuta 2027."
    )
    activation_rule = ActivationRule(
        kind="fixed_date",
        effective_date="2027-01-01",
        raw_text=clause_text,
    )
    trigger = CrossSourceCommencementTrigger(
        target_statute_id=(
            fact.occurrence.occurrence.source.request.affecting_work_id
        ),
        target_instrument_id=trigger_source,
        trigger_source_ref=trigger_source,
        trigger_source_provision_ref="entry-into-force",
        clause_text=clause_text,
        effective_date=dt.date(2027, 1, 1),
        source_anchor=SourceAnchor(
            source_artifact_id=trigger_source,
            byte_offset=0,
            byte_len=len(clause_text.encode("utf-8")),
            quote_hash=(
                "sha256:"
                + hashlib.sha256(clause_text.encode("utf-8")).hexdigest()
            ),
        ),
        activation_rule=activation_rule,
    )
    residual = CrossActCommencementResidual(
        source_ref=trigger.target_statute_id,
        reason_code="fi_cross_act_commencement_schedule_unqualified",
        clause_snippet="foreign commencement remains outside this profile",
    )
    qualification = FixedEntryIntoForceQualification(
        qualification_status=FixedEntryIntoForceQualificationStatus.QUALIFIED,
        reason_code=FI_CROSS_SOURCE_COMMENCEMENT_TRIGGER_RULE_ID,
        clause_snippet=clause_text,
        cross_source_commencement_trigger=trigger,
        cross_act_commencement_residual=residual,
    )
    temporal_authority = AmendmentTemporalAuthority(
        effective_date=trigger.effective_date,
        expiry_date=None,
        issue_date=None,
        effective_step=FI_TYPED_CROSS_SOURCE_COMMENCEMENT_STEP,
        primary_activation_rule=trigger.activation_rule,
        typed_contingent=False,
        cross_source_commencement_trigger=trigger,
    )
    return qualification, temporal_authority


def test_cross_source_temporal_family_is_excluded_but_absent_authority_is_unavailable(
    primary_input: FinlandActualEnactedFixedDatePlanInput,
) -> None:
    fact = primary_input.date_facts.facts[0]
    qualification, temporal_authority = _cross_source_temporal_facts(fact)
    excluded = join_finland_actual_enacted_fixed_date_occurrence(
        checked=primary_input.checked_handoff,
        occurrence=fact.occurrence,
        source_witness=fact.source_witness,
        qualification=qualification,
        temporal_authority=temporal_authority,
        policy=primary_input.policy,
        profile=primary_input.profile,
    )
    assert type(excluded.terminal) is ActualEnactedFixedDateDomainExcluded
    assert (
        excluded.terminal.reason
        is FinlandActualEnactedFixedDateJoinReason.TEMPORAL_FAMILY_EXCLUDED
    )

    absent = FixedEntryIntoForceQualification(
        qualification_status=FixedEntryIntoForceQualificationStatus.ABSENT,
        reason_code="fi_entry_into_force_source_unavailable",
    )
    unavailable = join_finland_actual_enacted_fixed_date_occurrence(
        checked=primary_input.checked_handoff,
        occurrence=fact.occurrence,
        source_witness=fact.source_witness,
        qualification=absent,
        temporal_authority=None,
        policy=primary_input.policy,
        profile=primary_input.profile,
    )
    assert type(unavailable.terminal) is ActualEnactedFixedDateFactUnavailable


def test_missing_fact_runs_each_join_and_preserves_stale_w2a_invalidity(
    primary_input: FinlandActualEnactedFixedDatePlanInput,
) -> None:
    stale_account = copy.copy(primary_input.checked_handoff.account)
    object.__setattr__(stale_account, "account_root", "sha256:" + "0" * 64)
    stale_checked = copy.copy(primary_input.checked_handoff)
    object.__setattr__(stale_checked, "account", stale_account)
    empty_facts = FinlandActualEnactedFixedDateFactPopulation.from_facts(())
    result = produce_finland_actual_enacted_fixed_date_plan(
        plan_input=dataclasses.replace(
            primary_input,
            checked_handoff=stale_checked,
            date_facts=empty_facts,
        )
    )

    assert type(result) is PlanUnavailable
    positives = tuple(
        terminal
        for terminal in stale_account.member_terminals
        if type(terminal) is CompiledExactSectionReplace
    )
    assert len(result.account.joins) == len(positives)
    assert all(
        type(joined.terminal) is ActualEnactedFixedDateFactInvalid
        for joined in result.account.joins
    )
    for joined in result.account.joins:
        terminal = joined.terminal
        assert type(terminal) is ActualEnactedFixedDateFactInvalid
        assert terminal.reason is FinlandActualEnactedFixedDateJoinReason.STALE_W2A_ROOT
    assert len(result.account.occurrence_terminals) == len(positives)
    assert all(
        type(row.terminal) is Invalid
        and row.terminal.reason
        is FinlandActualEnactedFixedDatePlanReason.JOIN_INVALID
        for row in result.account.occurrence_terminals
    )
    invalid_residuals = tuple(
        residual
        for residual in result.account.residuals
        if residual.reason is FinlandActualEnactedFixedDatePlanReason.JOIN_INVALID
    )
    assert len(invalid_residuals) == 1
    assert invalid_residuals[0].unit_ref == stale_account.account_root


def test_join_runtime_type_inputs_are_total_invalid_terminals(
    primary_input: FinlandActualEnactedFixedDatePlanInput,
) -> None:
    fact = primary_input.date_facts.facts[0]
    wrong_occurrence = join_finland_actual_enacted_fixed_date_occurrence(
        checked=primary_input.checked_handoff,
        occurrence=object(),  # ty: ignore[invalid-argument-type]
        source_witness=fact.source_witness,
        qualification=fact.qualification,
        temporal_authority=fact.temporal_authority,
        policy=primary_input.policy,
        profile=primary_input.profile,
    )
    assert type(wrong_occurrence.terminal) is ActualEnactedFixedDateFactInvalid
    assert (
        wrong_occurrence.terminal.reason
        is FinlandActualEnactedFixedDateJoinReason.RUNTIME_TYPE
    )

    wrong_source_witness = join_finland_actual_enacted_fixed_date_occurrence(
        checked=primary_input.checked_handoff,
        occurrence=fact.occurrence,
        source_witness=object(),  # ty: ignore[invalid-argument-type]
        qualification=fact.qualification,
        temporal_authority=fact.temporal_authority,
        policy=primary_input.policy,
        profile=primary_input.profile,
    )
    assert (
        type(wrong_source_witness.terminal)
        is ActualEnactedFixedDateFactInvalid
    )
    assert (
        wrong_source_witness.terminal.reason
        is FinlandActualEnactedFixedDateJoinReason.RUNTIME_TYPE
    )


@pytest.mark.parametrize(
    "role",
    (SourceRole.PREPARATORY, SourceRole.CURRENT_CONSOLIDATION_ORACLE),
)
def test_non_authorizing_source_roles_remain_unavailable(
    primary_input: FinlandActualEnactedFixedDatePlanInput,
    role: SourceRole,
) -> None:
    fact = primary_input.date_facts.facts[0]
    projection = fact.source_witness
    assert projection is not None and projection.record is not None
    record = projection.record
    blocked_record = SourceWitnessRecord(
        source_record=record.source_record,
        source_unit=dataclasses.replace(record.source_unit, source_role=role),
        manifestation=record.manifestation,
        lane_selection=record.lane_selection,
    )
    assert blocked_record.residuals
    joined = join_finland_actual_enacted_fixed_date_occurrence(
        checked=primary_input.checked_handoff,
        occurrence=fact.occurrence,
        source_witness=FiSourceWitnessProjection(
            source_statute=projection.source_statute,
            record=blocked_record,
        ),
        qualification=fact.qualification,
        temporal_authority=fact.temporal_authority,
        policy=primary_input.policy,
        profile=primary_input.profile,
    )
    assert type(joined.terminal) is ActualEnactedFixedDateFactUnavailable


def test_empty_and_event_only_outcomes_are_total() -> None:
    checked = _checked(_all_unavailable_population())
    empty = produce_finland_actual_enacted_fixed_date_plan(
        plan_input=_plan_input(checked)
    )
    assert type(empty) is Produced
    assert empty.plan.members == empty.plan.standalone_event_members == ()
    assert empty.plan.waves == ()
    assert empty.account.coverage.crosswalk_rows == (
        empty.account.coverage.w2a_member_inputs
        + empty.account.coverage.w2a_residual_inputs
    )
    event = TemporalEvent(
        event_id="synthetic-event",
        kind="commence",
        scope=TemporalScope(target_statute="2098/11"),
        effective="2099-01-02",
    )
    event_only = produce_finland_actual_enacted_fixed_date_plan(
        plan_input=_plan_input(
            checked,
            events=(
                TemporalStandaloneEvent(
                    execution_date="2099-01-02",
                    event_id="synthetic-event",
                    event=event,
                ),
            ),
        )
    )
    assert type(event_only) is Produced
    assert len(event_only.plan.standalone_event_members) == 1
    assert event_only.plan.waves[0].event_refs == (
        event_only.plan.standalone_event_members[0].event_ref,
    )


def test_all_excluded_invalid_unavailable_and_contradicted_outcomes_are_total(
    primary_input: FinlandActualEnactedFixedDatePlanInput,
) -> None:
    excluded = produce_finland_actual_enacted_fixed_date_plan(
        plan_input=dataclasses.replace(
            primary_input,
            policy=BranchContext(
                authority_layer="proposal",
                legal_status="commenced",
                branch_id="synthetic-proposal",
            ),
        )
    )
    assert type(excluded) is Produced
    assert excluded.plan.members == ()
    assert all(
        type(row.terminal) is ExcludedApplicability
        for row in excluded.account.occurrence_terminals
    )

    unavailable = produce_finland_actual_enacted_fixed_date_plan(
        plan_input=dataclasses.replace(
            primary_input,
            date_facts=FinlandActualEnactedFixedDateFactPopulation.from_facts(()),
        )
    )
    assert type(unavailable) is PlanUnavailable
    assert all(
        type(row.terminal) is Unavailable
        for row in unavailable.account.occurrence_terminals
    )

    first = primary_input.date_facts.facts[0]
    invalid = produce_finland_actual_enacted_fixed_date_plan(
        plan_input=dataclasses.replace(
            primary_input,
            date_facts=FinlandActualEnactedFixedDateFactPopulation.from_facts(
                (first, first, *primary_input.date_facts.facts[1:])
            ),
        )
    )
    assert type(invalid) is PlanUnavailable
    duplicate_rows = tuple(
        row
        for row in invalid.account.occurrence_terminals
        if row.occurrence_id == first.occurrence.occurrence.occurrence_id
    )
    assert len(duplicate_rows) == 1
    duplicate_terminal = duplicate_rows[0].terminal
    assert type(duplicate_terminal) is Unavailable
    assert (
        duplicate_terminal.reason
        is FinlandActualEnactedFixedDatePlanReason.DUPLICATE_FACT
    )
    assert any(
        type(row.terminal) is IncludedExecutable
        for row in invalid.account.occurrence_terminals
    )
    assert any(
        residual.reason
        is FinlandActualEnactedFixedDatePlanReason.DUPLICATE_FACT
        for residual in invalid.account.residuals
    )

    stale_population = dataclasses.replace(
        primary_input.date_facts,
        claimed_population_root="sha256:" + "0" * 64,
    )
    contradicted = produce_finland_actual_enacted_fixed_date_plan(
        plan_input=dataclasses.replace(primary_input, date_facts=stale_population)
    )
    assert type(contradicted) is PlanContradicted
    assert all(
        type(row.terminal) is Contradicted
        for row in contradicted.account.occurrence_terminals
    )


def test_same_section_conflict_is_symmetric_and_never_executable(
    primary_input: FinlandActualEnactedFixedDatePlanInput,
) -> None:
    produced = produce_finland_actual_enacted_fixed_date_plan(
        plan_input=primary_input
    )
    assert type(produced) is Produced
    first = produced.plan.members[0]
    second = dataclasses.replace(
        produced.plan.members[1],
        member_ref=leaf_hash("synthetic.same_section_member.v1", {"member": 2}),
        write_regions=first.write_regions,
    )
    conflicts = _same_date_conflicts((first, second))
    assert len(conflicts) == 1
    conflict = conflicts[0]
    assert type(conflict) is SameDateConflict
    assert conflict.connects(first.member_ref, second.member_ref)
    assert conflict.connects(second.member_ref, first.member_ref)
    executable = tuple(
        member
        for member in (first, second)
        if member.member_ref not in (conflict.first, conflict.second)
    )
    assert executable == ()


def test_conflict_terminals_force_the_outer_withheld_arm(
    primary_input: FinlandActualEnactedFixedDatePlanInput,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(plan_owner, "_addresses_overlap", lambda _left, _right: True)
    result = produce_finland_actual_enacted_fixed_date_plan(
        plan_input=primary_input
    )
    assert type(result) is Withheld
    assert result.account.members == ()
    assert result.account.plan_value_root is None
    assert len(result.account.conflicts) == 1
    assert all(
        type(row.terminal) is Conflicting
        for row in result.account.occurrence_terminals
    )


def test_standalone_event_terminal_algebra_is_total(
    primary_input: FinlandActualEnactedFixedDatePlanInput,
) -> None:
    included_event = TemporalEvent(
        event_id="event-terminal-vector",
        kind="commence",
        scope=TemporalScope(target_statute="2023/127"),
        effective="2026-01-26",
    )

    history = produce_finland_actual_enacted_fixed_date_plan(
        plan_input=dataclasses.replace(
            primary_input,
            standalone_events=(
                FinlandActualEnactedFixedDateStandaloneEventPopulation.from_events(
                    (
                        TemporalStandaloneEvent(
                            execution_date="2026-01-26",
                            event_id=included_event.event_id,
                            event=dataclasses.replace(
                                included_event,
                                scope=TemporalScope(target_statute="2099/999"),
                            ),
                        ),
                    )
                )
            ),
        )
    )
    assert type(history) is Produced
    assert type(history.account.event_terminals[0].terminal) is ExcludedEventHistoryDomain

    applicability_event = dataclasses.replace(
        included_event,
        source=OperationSource(
            statute_id="2026/87",
            authority_layer="proposal",
            branch_id="synthetic-proposal",
        ),
    )
    applicability = produce_finland_actual_enacted_fixed_date_plan(
        plan_input=dataclasses.replace(
            primary_input,
            standalone_events=(
                FinlandActualEnactedFixedDateStandaloneEventPopulation.from_events(
                    (
                        TemporalStandaloneEvent(
                            execution_date="2026-01-26",
                            event_id=applicability_event.event_id,
                            event=applicability_event,
                        ),
                    )
                )
            ),
        )
    )
    assert type(applicability) is Produced
    assert (
        type(applicability.account.event_terminals[0].terminal)
        is ExcludedEventApplicability
    )

    invalid_event = dataclasses.replace(
        included_event,
        group_id="synthetic-group",
        binding_mode=TemporalEventBindingMode.OPERATION_GROUP,
    )
    invalid = produce_finland_actual_enacted_fixed_date_plan(
        plan_input=dataclasses.replace(
            primary_input,
            standalone_events=(
                FinlandActualEnactedFixedDateStandaloneEventPopulation.from_events(
                    (
                        TemporalStandaloneEvent(
                            execution_date="2026-01-26",
                            event_id=invalid_event.event_id,
                            event=invalid_event,
                        ),
                    )
                )
            ),
        )
    )
    assert type(invalid) is PlanUnavailable
    assert type(invalid.account.event_terminals[0].terminal) is InvalidStandaloneEvent

    unavailable_event = dataclasses.replace(included_event, effective="")
    unavailable = produce_finland_actual_enacted_fixed_date_plan(
        plan_input=dataclasses.replace(
            primary_input,
            standalone_events=(
                FinlandActualEnactedFixedDateStandaloneEventPopulation.from_events(
                    (
                        TemporalStandaloneEvent(
                            execution_date="",
                            event_id=unavailable_event.event_id,
                            event=unavailable_event,
                        ),
                    )
                )
            ),
        )
    )
    assert type(unavailable) is PlanUnavailable
    assert (
        type(unavailable.account.event_terminals[0].terminal)
        is UnavailableStandaloneEvent
    )

    contradicted = produce_finland_actual_enacted_fixed_date_plan(
        plan_input=dataclasses.replace(
            primary_input,
            standalone_events=(
                FinlandActualEnactedFixedDateStandaloneEventPopulation.from_events(
                    (
                        TemporalStandaloneEvent(
                            execution_date="2026-01-27",
                            event_id=included_event.event_id,
                            event=included_event,
                        ),
                    )
                )
            ),
        )
    )
    assert type(contradicted) is PlanContradicted
    assert (
        type(contradicted.account.event_terminals[0].terminal)
        is ContradictedStandaloneEvent
    )


def test_input_reorder_preserves_all_roots(
    primary_input: FinlandActualEnactedFixedDatePlanInput,
) -> None:
    forward = produce_finland_actual_enacted_fixed_date_plan(
        plan_input=primary_input
    )
    reverse = produce_finland_actual_enacted_fixed_date_plan(
        plan_input=dataclasses.replace(
            primary_input,
            date_facts=FinlandActualEnactedFixedDateFactPopulation.from_facts(
                tuple(reversed(primary_input.date_facts.facts))
            ),
        )
    )
    assert type(forward) is Produced
    assert type(reverse) is Produced
    assert forward.account == reverse.account
    assert forward.plan == reverse.plan


def test_root_perturbation_stays_in_its_owned_domains() -> None:
    checked = _checked(_all_unavailable_population())
    base = produce_finland_actual_enacted_fixed_date_plan(plan_input=_plan_input(checked))
    assert type(base) is Produced
    changed_profile = dataclasses.replace(
        FINLAND_ACTUAL_ENACTED_FIXED_DATE_PLAN_PROFILE,
        source_role="coherent_other_role",
    )
    changed = produce_finland_actual_enacted_fixed_date_plan(
        plan_input=_plan_input(checked, profile=changed_profile)
    )
    assert type(changed) is Produced
    assert changed.account.input_subject_root != base.account.input_subject_root
    assert changed.account.account_root != base.account.account_root
    assert changed.account.occurrence_terminal_root == base.account.occurrence_terminal_root
    assert changed.account.event_terminal_root == base.account.event_terminal_root
    assert changed.account.membership_root == base.account.membership_root
    assert changed.account.plan_value_root == base.account.plan_value_root


def test_empty_arm_nonempty_and_root_disagreement_refuse() -> None:
    checked = _checked(_all_unavailable_population())
    nonempty = FinlandActualEnactedFixedDateMigrationPopulation(
        unit_refs=("synthetic-migration",),
        claimed_population_root=leaf_hash(
            "fi.actual_enacted_fixed_date_plan.migrations.v1",
            {
                "schema": "lawvm.fi.actual_enacted_fixed_date_migrations.v1",
                "count": 1,
                "unit_refs": ["synthetic-migration"],
            },
        ),
    )
    invalid = produce_finland_actual_enacted_fixed_date_plan(
        plan_input=_plan_input(checked, migrations=nonempty)
    )
    assert type(invalid) is PlanUnavailable
    stale = dataclasses.replace(
        FinlandActualEnactedFixedDateCommittedContributionPopulation.empty(),
        claimed_population_root="sha256:" + "0" * 64,
    )
    contradicted = produce_finland_actual_enacted_fixed_date_plan(
        plan_input=_plan_input(checked, contributions=stale)
    )
    assert type(contradicted) is PlanContradicted


def test_consume_operation_builds_the_only_closed_input_and_refuses_reuse() -> None:
    checked = _checked(_all_unavailable_population())
    builder = object.__new__(ProcessResultBuilder)
    object.__setattr__(
        builder,
        "_checked_compiled_exact_section_replace_state",
        _CheckedCompiledExactSectionReplaceHandoffState.EMPTY,
    )
    builder.retain_checked_compiled_exact_section_replace(checked)
    plan_input = consume_finland_actual_enacted_fixed_date_plan_input(
        result_builder=builder,
        date_facts=FinlandActualEnactedFixedDateFactPopulation.from_facts(()),
        standalone_events=(
            FinlandActualEnactedFixedDateStandaloneEventPopulation.from_events(())
        ),
        profile=FINLAND_ACTUAL_ENACTED_FIXED_DATE_PLAN_PROFILE,
        policy=DEFAULT_ENACTED_CONTEXT,
        migrations=FinlandActualEnactedFixedDateMigrationPopulation.empty(),
        committed_contributions=(
            FinlandActualEnactedFixedDateCommittedContributionPopulation.empty()
        ),
    )
    assert plan_input.checked_handoff is checked
    with pytest.raises(FinlandCompiledExactSectionReplaceHandoffAlreadyConsumed):
        consume_finland_actual_enacted_fixed_date_plan_input(
            result_builder=builder,
            date_facts=plan_input.date_facts,
            standalone_events=plan_input.standalone_events,
            profile=plan_input.profile,
            policy=plan_input.policy,
            migrations=plan_input.migrations,
            committed_contributions=plan_input.committed_contributions,
        )


def test_producer_surface_cannot_accept_operations_or_mutable_state() -> None:
    signature = inspect.signature(produce_finland_actual_enacted_fixed_date_plan)
    assert tuple(signature.parameters) == ("plan_input",)
    hints = typing.get_type_hints(produce_finland_actual_enacted_fixed_date_plan)
    surface = " ".join(repr(value) for value in hints.values())
    for forbidden in (
        "ResolvedOp",
        "LegalOperation",
        "ReplayState",
        "IRNode",
        "_TimelineExecutionSelection",
    ):
        assert forbidden not in surface


def test_empty_plan_roots_are_stable_across_three_hash_seeds() -> None:
    script = """
from lawvm.core.branch_authority import DEFAULT_ENACTED_CONTEXT
from lawvm.finland.actual_enacted_fixed_date_plan import *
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
    standalone_events=FinlandActualEnactedFixedDateStandaloneEventPopulation.from_events(()),
    profile=FINLAND_ACTUAL_ENACTED_FIXED_DATE_PLAN_PROFILE,
    policy=DEFAULT_ENACTED_CONTEXT,
    migrations=FinlandActualEnactedFixedDateMigrationPopulation.empty(),
    committed_contributions=FinlandActualEnactedFixedDateCommittedContributionPopulation.empty(),
)
r = produce_finland_actual_enacted_fixed_date_plan(plan_input=i)
print(r.account.input_subject_root, r.account.plan_value_root, r.account.account_root)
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
