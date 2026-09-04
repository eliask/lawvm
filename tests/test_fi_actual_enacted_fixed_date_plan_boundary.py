"""Hostile closure-boundary matrix for the Finland fixed-date planner."""

import copy
import dataclasses
import datetime as dt
import os
import subprocess
import sys
from enum import StrEnum
from pathlib import Path

import pytest

import lawvm.finland.actual_enacted_fixed_date_plan as plan_owner
from lawvm.core.branch_authority import BranchContext
from lawvm.core.ir import LegalAddress
from lawvm.finland.actual_enacted_fixed_date_plan import (
    ContradictedFixedDateFact,
    ExcludedApplicability,
    ExcludedHistoryDomain,
    FinlandActualEnactedFixedDateClosureReason,
    FinlandActualEnactedFixedDateFactInput,
    FinlandActualEnactedFixedDateFactPopulation,
    FinlandActualEnactedFixedDateOccurrenceRelation,
    FinlandActualEnactedFixedDatePlanInput,
    FinlandActualEnactedFixedDatePlanInvariantError,
    FinlandActualEnactedFixedDatePlanResultReason,
    FinlandActualEnactedFixedDateWholeSectionWriteRegion,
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
from lawvm.finland.amendment_member_effect import (
    FinlandAmendmentMemberDisposition,
    FinlandMemberPayloadLookupAccount,
    FinlandMemberPayloadLookupFailure,
    FinlandMemberPayloadLookupPhase,
    FinlandMemberPayloadLookupTerminal,
)
from lawvm.finland.effective_date_authority import (
    FixedEntryIntoForceQualification,
    FixedEntryIntoForceQualificationStatus,
)
from lawvm.finland.process_acquisition import FiSourceWitnessProjection
from lawvm.finland.source_formula_carriage import FinlandSourceFormulaOccurrenceRequest
from tests.test_fi_actual_enacted_fixed_date_plan import (
    _checked,
    _close,
    _closed_with_first_subject_change,
    _closed_without_first_member,
    _cross_source_temporal_facts,
    _input_with_effective_date,
    _input_with_exclusion_value,
    _plan_input,
    _produce,
    _real_input,
    _replace_first_fact,
)
from tests.test_fi_compiled_exact_section_replace import _request, _run_process_route


_ROOT_ZERO = "sha256:" + "0" * 64
_ROOT_ONE = "sha256:" + "1" * 64
_ROOT_TWO = "sha256:" + "2" * 64
_ROOT_THREE = "sha256:" + "3" * 64


class _OtherLogicalKind(StrEnum):
    ACT_XML = "act_xml"


class _HostileSourceWitnessProjection(FiSourceWitnessProjection):
    pass


class _TextSubclass(str):
    pass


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
    terminal_type: type[object],
    terminal_reason: FinlandActualEnactedFixedDateClosureReason | None,
    observation_reasons: tuple[FinlandActualEnactedFixedDateClosureReason, ...],
) -> None:
    assert type(relation) is FinlandActualEnactedFixedDateOccurrenceRelation
    assert type(relation.terminal) is terminal_type
    assert _terminal_reason(relation.terminal) is terminal_reason
    assert all(
        type(observation) is plan_owner.FinlandActualEnactedFixedDateRelationObservation
        for observation in relation.observations
    )
    assert tuple(observation.reason_code for observation in relation.observations) == tuple(
        sorted(observation_reasons, key=lambda reason: reason.value)
    )


def _assert_included(relation: FinlandActualEnactedFixedDateOccurrenceRelation) -> None:
    _assert_relation(
        relation,
        terminal_type=IncludedFixedDateOccurrence,
        terminal_reason=None,
        observation_reasons=(FinlandActualEnactedFixedDateClosureReason.EXACT_MEMBER,),
    )


def _result_roots(result: Produced) -> tuple[str, str]:
    return result.plan.plan_value_root, result.account.account_root


def _require_produced(result: object) -> Produced:
    if type(result) is Produced:
        return result
    raise AssertionError(f"expected Produced, received {type(result).__name__}")


@pytest.fixture(scope="module")
def mixed_positive_non_positive_input(
    primary_input: FinlandActualEnactedFixedDatePlanInput,
) -> FinlandActualEnactedFixedDatePlanInput:
    """Build one positive and one non-positive W2A member via public carriers."""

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
    lookup = FinlandMemberPayloadLookupAccount(
        expected_count=population.payload_lookup_account.expected_count,
        supplied_count=population.payload_lookup_account.supplied_count,
        missing_count=population.payload_lookup_account.missing_count,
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
    valid_fact = primary_input.date_facts.facts[0]
    probe = _close(
        _plan_input(
            checked,
            facts=(valid_fact,),
            law_wide_effective_date=primary_input.law_wide_effective_date,
        )
    )
    non_positive_rows = tuple(
        row
        for row in probe.input_crosswalk
        if row.owner_kind is FinlandPlanInputOwnerKind.NON_POSITIVE_MEMBER
    )
    assert len(non_positive_rows) == 1
    non_positive_row = non_positive_rows[0]
    non_positive_fact = dataclasses.replace(
        valid_fact,
        occurrence_id=non_positive_row.input_ref,
        replace_action_root=non_positive_row.owner_ref,
    )
    return _plan_input(
        checked,
        facts=(valid_fact, non_positive_fact),
        law_wide_effective_date=primary_input.law_wide_effective_date,
    )


# 1. Exact species at every closure input.


@pytest.mark.parametrize(
    "mutation",
    (
        "wrong_runtime_class",
        "hostile_subclass",
        "same_wire_enum",
        "bool_for_int",
        "str_subclass",
        "policy_authority_layer",
        "profile_id",
        "claimed_population_root",
        "source_evidence_root",
        "w2a_checked_population_root",
        "w2a_successful_population_root",
        "w2a_account_root",
    ),
)
def test_rich_boundary_species_are_total_invalid_terminals(
    primary_input: FinlandActualEnactedFixedDatePlanInput,
    mutation: str,
) -> None:
    changed = copy.deepcopy(primary_input)
    fact = changed.date_facts.facts[0]
    if mutation == "wrong_runtime_class":
        object.__setattr__(fact, "source_witness", object())
    elif mutation == "hostile_subclass":
        projection = fact.source_witness
        assert projection is not None
        hostile = _HostileSourceWitnessProjection(
            source_statute=projection.source_statute,
            record=projection.record,
            residuals=projection.residuals,
        )
        object.__setattr__(fact, "source_witness", hostile)
    elif mutation == "same_wire_enum":
        projection = fact.source_witness
        assert projection is not None and projection.record is not None
        object.__setattr__(projection.record.source_record, "logical_kind", _OtherLogicalKind.ACT_XML)
        changed = _replace_first_fact(changed, fact)
    elif mutation == "bool_for_int":
        qualification = fact.qualification
        assert qualification is not None and qualification.authority is not None
        object.__setattr__(qualification.authority.source_anchor, "byte_offset", True)
        changed = _replace_first_fact(changed, fact)
    elif mutation == "str_subclass":
        projection = fact.source_witness
        assert projection is not None
        object.__setattr__(
            projection,
            "source_statute",
            _TextSubclass(projection.source_statute),
        )
        changed = _replace_first_fact(changed, fact)
    elif mutation == "policy_authority_layer":
        policy = BranchContext(
            authority_layer="enacted",
            legal_status="commenced",
        )
        object.__setattr__(
            policy,
            "authority_layer",
            _TextSubclass("enacted"),
        )
        changed = dataclasses.replace(
            changed,
            policy=policy,
        )
    elif mutation == "profile_id":
        object.__setattr__(
            changed.profile,
            "profile_id",
            _TextSubclass(changed.profile.profile_id),
        )
    elif mutation == "claimed_population_root":
        object.__setattr__(
            changed.date_facts,
            "claimed_population_root",
            _TextSubclass(changed.date_facts.claimed_population_root),
        )
    elif mutation == "source_evidence_root":
        projection = fact.source_witness
        assert projection is not None and projection.record is not None
        object.__setattr__(
            projection.record,
            "record_leaf_hash",
            _TextSubclass(projection.record.record_leaf_hash),
        )
    elif mutation == "w2a_checked_population_root":
        object.__setattr__(
            changed.checked_handoff.agreement,
            "checked_population_root",
            _TextSubclass(changed.checked_handoff.agreement.checked_population_root),
        )
    elif mutation == "w2a_successful_population_root":
        object.__setattr__(
            changed.checked_handoff.agreement,
            "successful_population_root",
            _TextSubclass(changed.checked_handoff.agreement.successful_population_root),
        )
    elif mutation == "w2a_account_root":
        object.__setattr__(
            changed.checked_handoff.agreement,
            "account_root",
            _TextSubclass(changed.checked_handoff.agreement.account_root),
        )
    else:
        raise AssertionError(f"unhandled exact-species mutation: {mutation}")

    closed = _close(changed)
    for relation in closed.relations:
        _assert_relation(
            relation,
            terminal_type=InvalidBoundaryInput,
            terminal_reason=FinlandActualEnactedFixedDateClosureReason.WRONG_BOUNDARY_SPECIES,
            observation_reasons=(FinlandActualEnactedFixedDateClosureReason.WRONG_BOUNDARY_SPECIES,),
        )
    result = produce_finland_actual_enacted_fixed_date_plan(closed)
    assert type(result) is PlanUnavailable


# 2. Fact population accounting.


def test_fact_population_outcomes_conserve_a_separate_valid_occurrence(
    primary_input: FinlandActualEnactedFixedDatePlanInput,
    mixed_positive_non_positive_input: FinlandActualEnactedFixedDatePlanInput,
) -> None:
    first, second = primary_input.date_facts.facts

    missing = _close(
        dataclasses.replace(
            primary_input,
            date_facts=FinlandActualEnactedFixedDateFactPopulation.from_facts((second,)),
        )
    )
    _assert_relation(
        missing.relations[0],
        terminal_type=UnavailableFixedDateFact,
        terminal_reason=FinlandActualEnactedFixedDateClosureReason.MISSING_FACT,
        observation_reasons=(FinlandActualEnactedFixedDateClosureReason.MISSING_FACT,),
    )
    _assert_included(missing.relations[1])
    missing_result = produce_finland_actual_enacted_fixed_date_plan(missing)
    assert type(missing_result) is PlanUnavailable
    assert missing_result.account.result_reason is FinlandActualEnactedFixedDatePlanResultReason.CLOSED_INPUT_UNAVAILABLE

    extra_fact = dataclasses.replace(
        first,
        occurrence_id=_ROOT_ONE,
        replace_action_root=_ROOT_TWO,
    )
    extra = _close(
        dataclasses.replace(
            primary_input,
            date_facts=FinlandActualEnactedFixedDateFactPopulation.from_facts((first, second, extra_fact)),
        )
    )
    _assert_included(extra.relations[0])
    _assert_included(extra.relations[1])
    assert tuple(residual.reason_code for residual in extra.residuals) == (
        FinlandActualEnactedFixedDateClosureReason.EXTRA_FACT,
    )
    assert extra.residuals[0].fact_ref == plan_owner._fact_commitment_root(extra_fact)
    assert extra.residuals[0].witness_refs == (
        extra_fact.occurrence_id,
        extra_fact.replace_action_root,
    )
    extra_result = produce_finland_actual_enacted_fixed_date_plan(extra)
    assert type(extra_result) is PlanUnavailable
    assert extra_result.account.result_reason is FinlandActualEnactedFixedDatePlanResultReason.CLOSED_INPUT_UNAVAILABLE

    duplicate = _close(
        dataclasses.replace(
            primary_input,
            date_facts=FinlandActualEnactedFixedDateFactPopulation.from_facts((first, first, second)),
        )
    )
    _assert_relation(
        duplicate.relations[0],
        terminal_type=InvalidBoundaryInput,
        terminal_reason=FinlandActualEnactedFixedDateClosureReason.DUPLICATE_FACT,
        observation_reasons=(FinlandActualEnactedFixedDateClosureReason.DUPLICATE_FACT,),
    )
    duplicate_fact_roots = tuple(
        sorted(
            (
                plan_owner._fact_commitment_root(first),
                plan_owner._fact_commitment_root(first),
            )
        )
    )
    duplicate_witnesses = (
        first.occurrence_id,
        first.replace_action_root,
        *duplicate_fact_roots,
    )
    assert duplicate.relations[0].terminal.witness_refs == duplicate_witnesses
    assert duplicate.relations[0].observations[0].witness_refs == duplicate_witnesses
    _assert_included(duplicate.relations[1])
    duplicate_result = produce_finland_actual_enacted_fixed_date_plan(duplicate)
    assert type(duplicate_result) is PlanUnavailable
    assert duplicate_result.account.result_reason is FinlandActualEnactedFixedDatePlanResultReason.CLOSED_INPUT_UNAVAILABLE

    non_positive = _close(mixed_positive_non_positive_input)
    assert len(non_positive.relations) == 1
    _assert_included(non_positive.relations[0])
    assert tuple(residual.reason_code for residual in non_positive.residuals) == (
        FinlandActualEnactedFixedDateClosureReason.EXTRA_FACT,
    )
    non_positive_rows = tuple(
        row
        for row in non_positive.input_crosswalk
        if row.owner_kind is FinlandPlanInputOwnerKind.NON_POSITIVE_MEMBER
    )
    assert len(non_positive_rows) == 1
    non_positive_fact = next(
        fact
        for fact in mixed_positive_non_positive_input.date_facts.facts
        if fact.occurrence_id == non_positive_rows[0].input_ref
    )
    assert non_positive.residuals[0].fact_ref == plan_owner._fact_commitment_root(non_positive_fact)
    assert non_positive.residuals[0].witness_refs == (
        non_positive_rows[0].input_ref,
        non_positive_rows[0].owner_ref,
    )
    non_positive_result = produce_finland_actual_enacted_fixed_date_plan(non_positive)
    assert type(non_positive_result) is PlanUnavailable
    assert (
        non_positive_result.account.result_reason
        is FinlandActualEnactedFixedDatePlanResultReason.CLOSED_INPUT_UNAVAILABLE
    )


# 3. Domain exclusions and unavailable facts.


def test_domain_exclusions_and_unavailable_facts_remain_distinct(
    primary_input: FinlandActualEnactedFixedDatePlanInput,
) -> None:
    other_role = dataclasses.replace(
        primary_input,
        profile=dataclasses.replace(
            primary_input.profile,
            source_role="coherent_other_history_domain",
        ),
    )
    other_role_closed = _close(other_role)
    for relation in other_role_closed.relations:
        _assert_relation(
            relation,
            terminal_type=ExcludedHistoryDomain,
            terminal_reason=FinlandActualEnactedFixedDateClosureReason.OCCURRENCE_PROFILE_EXCLUDED,
            observation_reasons=(
                FinlandActualEnactedFixedDateClosureReason.OCCURRENCE_PROFILE_EXCLUDED,
                FinlandActualEnactedFixedDateClosureReason.SOURCE_DOMAIN_EXCLUDED,
            ),
        )
    other_role_result = produce_finland_actual_enacted_fixed_date_plan(other_role_closed)
    assert type(other_role_result) is Produced
    assert other_role_result.account.result_reason is FinlandActualEnactedFixedDatePlanResultReason.PRODUCED
    assert other_role_result.plan.members == ()

    first = primary_input.date_facts.facts[0]
    qualification, temporal = _cross_source_temporal_facts(first)
    unsupported = _replace_first_fact(
        primary_input,
        dataclasses.replace(
            first,
            qualification=qualification,
            temporal_authority=temporal,
        ),
    )
    unsupported_closed = _close(unsupported)
    _assert_relation(
        unsupported_closed.relations[0],
        terminal_type=ExcludedHistoryDomain,
        terminal_reason=FinlandActualEnactedFixedDateClosureReason.TEMPORAL_FAMILY_EXCLUDED,
        observation_reasons=(FinlandActualEnactedFixedDateClosureReason.TEMPORAL_FAMILY_EXCLUDED,),
    )
    _assert_included(unsupported_closed.relations[1])

    non_selected = dataclasses.replace(
        primary_input,
        policy=BranchContext(
            authority_layer="proposal",
            legal_status="commenced",
            branch_id="boundary-proposal",
        ),
    )
    non_selected_closed = _close(non_selected)
    for relation in non_selected_closed.relations:
        _assert_relation(
            relation,
            terminal_type=ExcludedApplicability,
            terminal_reason=FinlandActualEnactedFixedDateClosureReason.POLICY_EXCLUDED,
            observation_reasons=(FinlandActualEnactedFixedDateClosureReason.POLICY_EXCLUDED,),
        )

    unknown_policy = dataclasses.replace(
        primary_input,
        policy=BranchContext(authority_layer="unbound", legal_status="unknown"),
    )
    unknown_closed = _close(unknown_policy)
    for relation in unknown_closed.relations:
        _assert_relation(
            relation,
            terminal_type=UnavailableFixedDateFact,
            terminal_reason=FinlandActualEnactedFixedDateClosureReason.POLICY_UNAVAILABLE,
            observation_reasons=(FinlandActualEnactedFixedDateClosureReason.POLICY_UNAVAILABLE,),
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
    absent_closed = _close(absent)
    _assert_relation(
        absent_closed.relations[0],
        terminal_type=UnavailableFixedDateFact,
        terminal_reason=FinlandActualEnactedFixedDateClosureReason.FIXED_AUTHORITY_ABSENT,
        observation_reasons=(FinlandActualEnactedFixedDateClosureReason.FIXED_AUTHORITY_ABSENT,),
    )
    _assert_included(absent_closed.relations[1])

    assert type(produce_finland_actual_enacted_fixed_date_plan(unsupported_closed)) is Produced
    assert type(produce_finland_actual_enacted_fixed_date_plan(non_selected_closed)) is Produced
    assert type(produce_finland_actual_enacted_fixed_date_plan(unknown_closed)) is PlanUnavailable
    assert type(produce_finland_actual_enacted_fixed_date_plan(absent_closed)) is PlanUnavailable


# 4. Contradiction is a subject disagreement, not malformed carriage.


@pytest.mark.parametrize("perturbation", ("anchor_only", "source_only"))
def test_subject_disagreement_is_contradicted_never_invalid(
    primary_input: FinlandActualEnactedFixedDatePlanInput,
    perturbation: str,
) -> None:
    first = copy.deepcopy(primary_input.date_facts.facts[0])
    if perturbation == "anchor_only":
        qualification = first.qualification
        temporal = first.temporal_authority
        assert qualification is not None and qualification.authority is not None
        assert temporal is not None
        authority = copy.deepcopy(qualification.authority)
        object.__setattr__(
            authority.source_anchor,
            "source_artifact_id",
            "2099/998",
        )
        first = dataclasses.replace(
            first,
            qualification=dataclasses.replace(qualification, authority=authority),
            temporal_authority=dataclasses.replace(
                temporal,
                fixed_entry_into_force_authority=authority,
            ),
        )
    elif perturbation == "source_only":
        projection = first.source_witness
        assert projection is not None
        first = dataclasses.replace(
            first,
            source_witness=dataclasses.replace(
                projection,
                source_statute="2099/999",
            ),
        )
    else:
        raise AssertionError(f"unhandled subject perturbation: {perturbation}")

    closed = _close(_replace_first_fact(primary_input, first))
    expected_reasons = (
        FinlandActualEnactedFixedDateClosureReason.SOURCE_SUBJECT_DISAGREEMENT,
    )
    if perturbation == "source_only":
        expected_reasons = (
            FinlandActualEnactedFixedDateClosureReason.SOURCE_DOMAIN_EXCLUDED,
            FinlandActualEnactedFixedDateClosureReason.SOURCE_SUBJECT_DISAGREEMENT,
        )
    _assert_relation(
        closed.relations[0],
        terminal_type=ContradictedFixedDateFact,
        terminal_reason=FinlandActualEnactedFixedDateClosureReason.SOURCE_SUBJECT_DISAGREEMENT,
        observation_reasons=expected_reasons,
    )
    _assert_included(closed.relations[1])
    assert all(
        observation.reason_code
        not in {
            FinlandActualEnactedFixedDateClosureReason.WRONG_BOUNDARY_SPECIES,
            FinlandActualEnactedFixedDateClosureReason.STALE_W2A_BINDING,
            FinlandActualEnactedFixedDateClosureReason.STALE_FACT_POPULATION_ROOT,
            FinlandActualEnactedFixedDateClosureReason.SOURCE_EVIDENCE_DISAGREEMENT,
        }
        for observation in closed.relations[0].observations
    )
    result = produce_finland_actual_enacted_fixed_date_plan(closed)
    assert type(result) is PlanContradicted
    assert result.account.result_reason is FinlandActualEnactedFixedDatePlanResultReason.CLOSED_INPUT_CONTRADICTED


# 5. Stale supplied roots are invalid boundary inputs.


def test_stale_supplied_roots_are_invalid_not_contradicted(
    primary_input: FinlandActualEnactedFixedDatePlanInput,
) -> None:
    stale_population = dataclasses.replace(
        primary_input,
        date_facts=dataclasses.replace(
            primary_input.date_facts,
            claimed_population_root=_ROOT_ZERO,
        ),
    )
    stale_population_closed = _close(stale_population)
    _assert_relation(
        stale_population_closed.relations[0],
        terminal_type=InvalidBoundaryInput,
        terminal_reason=FinlandActualEnactedFixedDateClosureReason.STALE_FACT_POPULATION_ROOT,
        observation_reasons=(FinlandActualEnactedFixedDateClosureReason.STALE_FACT_POPULATION_ROOT,),
    )

    stale_evidence = copy.deepcopy(primary_input)
    evidence_fact = stale_evidence.date_facts.facts[0]
    projection = evidence_fact.source_witness
    assert projection is not None and projection.record is not None
    object.__setattr__(projection.record, "record_leaf_hash", _ROOT_ZERO)
    stale_evidence = _replace_first_fact(stale_evidence, evidence_fact)
    stale_evidence_closed = _close(stale_evidence)
    _assert_relation(
        stale_evidence_closed.relations[0],
        terminal_type=InvalidBoundaryInput,
        terminal_reason=FinlandActualEnactedFixedDateClosureReason.SOURCE_EVIDENCE_DISAGREEMENT,
        observation_reasons=(FinlandActualEnactedFixedDateClosureReason.SOURCE_EVIDENCE_DISAGREEMENT,),
    )

    stale_w2a = copy.deepcopy(primary_input)
    object.__setattr__(stale_w2a.checked_handoff.account, "account_root", _ROOT_ZERO)
    stale_w2a_closed = _close(stale_w2a)
    for relation in stale_w2a_closed.relations:
        _assert_relation(
            relation,
            terminal_type=InvalidBoundaryInput,
            terminal_reason=FinlandActualEnactedFixedDateClosureReason.STALE_W2A_BINDING,
            observation_reasons=(FinlandActualEnactedFixedDateClosureReason.STALE_W2A_BINDING,),
        )

    for closed in (stale_population_closed, stale_evidence_closed, stale_w2a_closed):
        assert all(
            type(relation.terminal) is not ContradictedFixedDateFact
            for relation in closed.relations
        )
        result = produce_finland_actual_enacted_fixed_date_plan(closed)
        assert type(result) is PlanUnavailable
        assert result.account.result_reason is FinlandActualEnactedFixedDatePlanResultReason.CLOSED_INPUT_UNAVAILABLE


# 6. Adjacent terminal precedence pairs.


@pytest.mark.parametrize(
    ("pair", "terminal_type", "terminal_reason", "observation_reasons"),
    (
        (
            "invalid_over_unavailable",
            InvalidBoundaryInput,
            FinlandActualEnactedFixedDateClosureReason.DUPLICATE_FACT,
            (
                FinlandActualEnactedFixedDateClosureReason.DUPLICATE_FACT,
                FinlandActualEnactedFixedDateClosureReason.SOURCE_PROJECTION_ABSENT,
            ),
        ),
        (
            "unavailable_over_contradicted",
            UnavailableFixedDateFact,
            FinlandActualEnactedFixedDateClosureReason.SOURCE_PROJECTION_ABSENT,
            (
                FinlandActualEnactedFixedDateClosureReason.QUALIFICATION_UNRESOLVED,
                FinlandActualEnactedFixedDateClosureReason.SOURCE_PROJECTION_ABSENT,
            ),
        ),
        (
            "contradicted_over_history",
            ContradictedFixedDateFact,
            FinlandActualEnactedFixedDateClosureReason.SOURCE_SUBJECT_DISAGREEMENT,
            (
                FinlandActualEnactedFixedDateClosureReason.OCCURRENCE_PROFILE_EXCLUDED,
                FinlandActualEnactedFixedDateClosureReason.SOURCE_DOMAIN_EXCLUDED,
                FinlandActualEnactedFixedDateClosureReason.SOURCE_DOMAIN_EXCLUDED,
                FinlandActualEnactedFixedDateClosureReason.SOURCE_SUBJECT_DISAGREEMENT,
            ),
        ),
        (
            "history_over_applicability",
            ExcludedHistoryDomain,
            FinlandActualEnactedFixedDateClosureReason.OCCURRENCE_PROFILE_EXCLUDED,
            (
                FinlandActualEnactedFixedDateClosureReason.OCCURRENCE_PROFILE_EXCLUDED,
                FinlandActualEnactedFixedDateClosureReason.POLICY_EXCLUDED,
                FinlandActualEnactedFixedDateClosureReason.SOURCE_DOMAIN_EXCLUDED,
            ),
        ),
        (
            "applicability_over_inclusion",
            ExcludedApplicability,
            FinlandActualEnactedFixedDateClosureReason.POLICY_EXCLUDED,
            (FinlandActualEnactedFixedDateClosureReason.POLICY_EXCLUDED,),
        ),
    ),
)
def test_adjacent_terminal_precedence_is_exact(
    primary_input: FinlandActualEnactedFixedDatePlanInput,
    pair: str,
    terminal_type: type[object],
    terminal_reason: FinlandActualEnactedFixedDateClosureReason,
    observation_reasons: tuple[FinlandActualEnactedFixedDateClosureReason, ...],
) -> None:
    first, second = primary_input.date_facts.facts
    changed = primary_input

    if pair == "invalid_over_unavailable":
        bad = dataclasses.replace(first, source_witness=None)
        changed = dataclasses.replace(
            primary_input,
            date_facts=FinlandActualEnactedFixedDateFactPopulation.from_facts((bad, bad, second)),
        )
    elif pair == "unavailable_over_contradicted":
        bad = dataclasses.replace(
            first,
            source_witness=None,
            qualification=FixedEntryIntoForceQualification(
                qualification_status=FixedEntryIntoForceQualificationStatus.UNRESOLVED,
                reason_code="fi_entry_into_force_act_ambiguous",
            ),
            temporal_authority=None,
        )
        changed = _replace_first_fact(primary_input, bad)
    elif pair == "contradicted_over_history":
        projection = first.source_witness
        assert projection is not None
        bad = dataclasses.replace(
            first,
            source_witness=dataclasses.replace(projection, source_statute="2099/999"),
        )
        changed = dataclasses.replace(
            _replace_first_fact(primary_input, bad),
            profile=dataclasses.replace(
                primary_input.profile,
                source_role="coherent_other_history_domain",
            ),
        )
    elif pair == "history_over_applicability":
        changed = dataclasses.replace(
            primary_input,
            profile=dataclasses.replace(
                primary_input.profile,
                source_role="coherent_other_history_domain",
            ),
            policy=BranchContext(
                authority_layer="proposal",
                legal_status="commenced",
                branch_id="boundary-proposal",
            ),
        )
    elif pair == "applicability_over_inclusion":
        changed = dataclasses.replace(
            primary_input,
            policy=BranchContext(
                authority_layer="proposal",
                legal_status="commenced",
                branch_id="boundary-proposal",
            ),
        )
    else:
        raise AssertionError(f"unhandled precedence pair: {pair}")

    relation = _close(changed).relations[0]
    _assert_relation(
        relation,
        terminal_type=terminal_type,
        terminal_reason=terminal_reason,
        observation_reasons=observation_reasons,
    )


# 7. Outer population dominance and exclusion accounting.


def test_outer_population_rule_is_exact(
    primary_input: FinlandActualEnactedFixedDatePlanInput,
) -> None:
    first, second = primary_input.date_facts.facts
    projection = first.source_witness
    assert projection is not None
    contradicted = dataclasses.replace(
        first,
        source_witness=dataclasses.replace(projection, source_statute="2099/999"),
    )
    contradicted_and_invalid = dataclasses.replace(
        primary_input,
        date_facts=FinlandActualEnactedFixedDateFactPopulation.from_facts(
            (contradicted, second, second)
        ),
    )
    contradicted_closed = _close(contradicted_and_invalid)
    _assert_relation(
        contradicted_closed.relations[0],
        terminal_type=ContradictedFixedDateFact,
        terminal_reason=FinlandActualEnactedFixedDateClosureReason.SOURCE_SUBJECT_DISAGREEMENT,
        observation_reasons=(
            FinlandActualEnactedFixedDateClosureReason.SOURCE_DOMAIN_EXCLUDED,
            FinlandActualEnactedFixedDateClosureReason.SOURCE_SUBJECT_DISAGREEMENT,
        ),
    )
    _assert_relation(
        contradicted_closed.relations[1],
        terminal_type=InvalidBoundaryInput,
        terminal_reason=FinlandActualEnactedFixedDateClosureReason.DUPLICATE_FACT,
        observation_reasons=(FinlandActualEnactedFixedDateClosureReason.DUPLICATE_FACT,),
    )
    contradicted_result = produce_finland_actual_enacted_fixed_date_plan(contradicted_closed)
    assert type(contradicted_result) is PlanContradicted
    assert (
        contradicted_result.account.result_reason
        is FinlandActualEnactedFixedDatePlanResultReason.CLOSED_INPUT_CONTRADICTED
    )

    unavailable_closed = _close(
        dataclasses.replace(
            primary_input,
            date_facts=FinlandActualEnactedFixedDateFactPopulation.from_facts((second,)),
        )
    )
    _assert_relation(
        unavailable_closed.relations[0],
        terminal_type=UnavailableFixedDateFact,
        terminal_reason=FinlandActualEnactedFixedDateClosureReason.MISSING_FACT,
        observation_reasons=(FinlandActualEnactedFixedDateClosureReason.MISSING_FACT,),
    )
    _assert_included(unavailable_closed.relations[1])
    unavailable_result = produce_finland_actual_enacted_fixed_date_plan(unavailable_closed)
    assert type(unavailable_result) is PlanUnavailable
    assert unavailable_result.account.result_reason is FinlandActualEnactedFixedDatePlanResultReason.CLOSED_INPUT_UNAVAILABLE

    qualification, temporal = _cross_source_temporal_facts(first)
    partly_excluded = _replace_first_fact(
        primary_input,
        dataclasses.replace(
            first,
            qualification=qualification,
            temporal_authority=temporal,
        ),
    )
    partly_closed = _close(partly_excluded)
    _assert_relation(
        partly_closed.relations[0],
        terminal_type=ExcludedHistoryDomain,
        terminal_reason=FinlandActualEnactedFixedDateClosureReason.TEMPORAL_FAMILY_EXCLUDED,
        observation_reasons=(FinlandActualEnactedFixedDateClosureReason.TEMPORAL_FAMILY_EXCLUDED,),
    )
    _assert_included(partly_closed.relations[1])
    partly_result = produce_finland_actual_enacted_fixed_date_plan(partly_closed)
    assert type(partly_result) is Produced
    assert partly_result.account.result_reason is FinlandActualEnactedFixedDatePlanResultReason.PRODUCED
    assert len(partly_result.plan.members) == 1
    assert partly_result.account.coverage.history_excluded_total == 1
    assert len(partly_result.account.input_crosswalk) == 2

    excluded_facts: list[FinlandActualEnactedFixedDateFactInput] = []
    for fact in primary_input.date_facts.facts:
        fact_qualification, fact_temporal = _cross_source_temporal_facts(fact)
        excluded_facts.append(
            dataclasses.replace(
                fact,
                qualification=fact_qualification,
                temporal_authority=fact_temporal,
            )
        )
    wholly_excluded = dataclasses.replace(
        primary_input,
        date_facts=FinlandActualEnactedFixedDateFactPopulation.from_facts(tuple(excluded_facts)),
    )
    wholly_closed = _close(wholly_excluded)
    for relation in wholly_closed.relations:
        _assert_relation(
            relation,
            terminal_type=ExcludedHistoryDomain,
            terminal_reason=FinlandActualEnactedFixedDateClosureReason.TEMPORAL_FAMILY_EXCLUDED,
            observation_reasons=(FinlandActualEnactedFixedDateClosureReason.TEMPORAL_FAMILY_EXCLUDED,),
        )
    wholly_result = produce_finland_actual_enacted_fixed_date_plan(wholly_closed)
    assert type(wholly_result) is Produced
    assert wholly_result.account.result_reason is FinlandActualEnactedFixedDatePlanResultReason.PRODUCED
    assert wholly_result.plan.members == ()
    assert wholly_result.plan.waves == ()
    assert wholly_result.account.coverage.wave_total == 0
    assert wholly_result.account.coverage.history_excluded_total == 2


# 8. Ownership after closure and loud corruption failure.


def test_caller_mutation_after_closure_cannot_change_outputs(
    primary_input: FinlandActualEnactedFixedDatePlanInput,
) -> None:
    caller_owned = copy.deepcopy(primary_input)
    closed = _close(caller_owned)
    for relation in closed.relations:
        _assert_included(relation)
    before = produce_finland_actual_enacted_fixed_date_plan(closed)
    assert type(before) is Produced
    before_roots = (
        closed.closed_input_root,
        tuple(relation.relation_root for relation in closed.relations),
        *_result_roots(before),
    )

    first = caller_owned.date_facts.facts[0]
    qualification = first.qualification
    projection = first.source_witness
    assert qualification is not None and qualification.authority is not None
    assert projection is not None
    object.__setattr__(qualification.authority, "clause_text", "caller mutation after closure")
    object.__setattr__(projection, "source_statute", "2099/999")

    after = produce_finland_actual_enacted_fixed_date_plan(closed)
    assert type(after) is Produced
    for relation in closed.relations:
        _assert_included(relation)
    after_roots = (
        closed.closed_input_root,
        tuple(relation.relation_root for relation in closed.relations),
        *_result_roots(after),
    )
    assert after == before
    assert after_roots == before_roots


def test_post_closure_corruption_fails_loud(
    primary_input: FinlandActualEnactedFixedDatePlanInput,
) -> None:
    closed = copy.deepcopy(_close(primary_input))
    _assert_included(closed.relations[0])
    terminal = closed.relations[0].terminal
    assert type(terminal) is IncludedFixedDateOccurrence
    object.__setattr__(terminal, "fixed_date_relation_root", _ROOT_ZERO)

    with pytest.raises(
        FinlandActualEnactedFixedDatePlanInvariantError,
        match="closed input commitment changed after closure",
    ):
        produce_finland_actual_enacted_fixed_date_plan(closed)


# 9. Equality domains.


def test_equality_effective_date_changes_both_roots(
    primary_input: FinlandActualEnactedFixedDatePlanInput,
) -> None:
    base_closed = _close(primary_input)
    changed_closed = _close(_input_with_effective_date(primary_input, dt.date(2026, 1, 27)))
    _assert_included(base_closed.relations[0])
    _assert_included(changed_closed.relations[0])
    base = produce_finland_actual_enacted_fixed_date_plan(base_closed)
    changed = produce_finland_actual_enacted_fixed_date_plan(changed_closed)
    assert type(base) is Produced
    assert type(changed) is Produced
    assert base.plan.plan_value_root != changed.plan.plan_value_root
    assert base.account.account_root != changed.account.account_root


def test_equality_included_occurrence_changes_both_roots(
    primary_input: FinlandActualEnactedFixedDatePlanInput,
) -> None:
    base_closed = _close(primary_input)
    changed_closed = _closed_with_first_subject_change(
        primary_input,
        occurrence_id=_ROOT_ONE,
    )
    _assert_included(base_closed.relations[0])
    _assert_included(changed_closed.relations[0])
    base = produce_finland_actual_enacted_fixed_date_plan(base_closed)
    changed = produce_finland_actual_enacted_fixed_date_plan(changed_closed)
    assert type(base) is Produced
    assert type(changed) is Produced
    assert base.plan.plan_value_root != changed.plan.plan_value_root
    assert base.account.account_root != changed.account.account_root

    removed_closed = _closed_without_first_member(primary_input)
    _assert_relation(
        removed_closed.relations[0],
        terminal_type=ExcludedHistoryDomain,
        terminal_reason=FinlandActualEnactedFixedDateClosureReason.SOURCE_DOMAIN_EXCLUDED,
        observation_reasons=(FinlandActualEnactedFixedDateClosureReason.SOURCE_DOMAIN_EXCLUDED,),
    )
    removed = produce_finland_actual_enacted_fixed_date_plan(removed_closed)
    assert type(removed) is Produced
    assert base.plan.plan_value_root != removed.plan.plan_value_root
    assert base.account.account_root != removed.account.account_root


def test_equality_replace_action_root_changes_both_roots(
    primary_input: FinlandActualEnactedFixedDatePlanInput,
) -> None:
    base_closed = _close(primary_input)
    changed_closed = _closed_with_first_subject_change(
        primary_input,
        replace_action_root=_ROOT_TWO,
    )
    _assert_included(base_closed.relations[0])
    _assert_included(changed_closed.relations[0])
    base = produce_finland_actual_enacted_fixed_date_plan(base_closed)
    changed = produce_finland_actual_enacted_fixed_date_plan(changed_closed)
    assert type(base) is Produced
    assert type(changed) is Produced
    assert base.plan.plan_value_root != changed.plan.plan_value_root
    assert base.account.account_root != changed.account.account_root


def test_equality_exact_write_region_changes_both_roots(
    primary_input: FinlandActualEnactedFixedDatePlanInput,
) -> None:
    base_closed = _close(primary_input)
    changed_closed = _closed_with_first_subject_change(
        primary_input,
        write_region=FinlandActualEnactedFixedDateWholeSectionWriteRegion(
            address=LegalAddress(path=(("section", "99"),))
        ),
    )
    _assert_included(base_closed.relations[0])
    _assert_included(changed_closed.relations[0])
    base = produce_finland_actual_enacted_fixed_date_plan(base_closed)
    changed = produce_finland_actual_enacted_fixed_date_plan(changed_closed)
    assert type(base) is Produced
    assert type(changed) is Produced
    assert base.plan.plan_value_root != changed.plan.plan_value_root
    assert base.account.account_root != changed.account.account_root


def test_equality_membership_policy_changes_both_roots(
    primary_input: FinlandActualEnactedFixedDatePlanInput,
) -> None:
    base_closed = _close(primary_input)
    changed_closed = _close(
        dataclasses.replace(
            primary_input,
            policy=BranchContext(
                authority_layer="proposal",
                legal_status="commenced",
                branch_id="boundary-proposal",
            ),
        )
    )
    _assert_included(base_closed.relations[0])
    for relation in changed_closed.relations:
        _assert_relation(
            relation,
            terminal_type=ExcludedApplicability,
            terminal_reason=FinlandActualEnactedFixedDateClosureReason.POLICY_EXCLUDED,
            observation_reasons=(FinlandActualEnactedFixedDateClosureReason.POLICY_EXCLUDED,),
        )
    base = produce_finland_actual_enacted_fixed_date_plan(base_closed)
    changed = produce_finland_actual_enacted_fixed_date_plan(changed_closed)
    assert type(base) is Produced
    assert type(changed) is Produced
    assert base.plan.plan_value_root != changed.plan.plan_value_root
    assert base.account.account_root != changed.account.account_root


def test_equality_source_evidence_changes_only_account_root_and_not_member_ref(
    primary_input: FinlandActualEnactedFixedDatePlanInput,
) -> None:
    first_closed = _close(_input_with_exclusion_value(primary_input, "alpha"))
    second_closed = _close(_input_with_exclusion_value(primary_input, "beta"))
    _assert_included(first_closed.relations[0])
    _assert_included(second_closed.relations[0])
    first = produce_finland_actual_enacted_fixed_date_plan(first_closed)
    second = produce_finland_actual_enacted_fixed_date_plan(second_closed)
    assert type(first) is Produced
    assert type(second) is Produced
    assert first.plan.plan_value_root == second.plan.plan_value_root
    assert first.account.account_root != second.account.account_root
    assert tuple(member.member_ref for member in first.plan.members) == tuple(
        member.member_ref for member in second.plan.members
    )

    changed_subject_closed = _closed_with_first_subject_change(
        primary_input,
        w2a_source_evidence_root=_ROOT_THREE,
    )
    _assert_included(changed_subject_closed.relations[0])
    baseline = _require_produced(_produce(primary_input))
    changed_subject = _require_produced(
        produce_finland_actual_enacted_fixed_date_plan(changed_subject_closed)
    )
    assert baseline.plan.members[0].member_ref == changed_subject.plan.members[0].member_ref
    assert baseline.plan.plan_value_root == changed_subject.plan.plan_value_root
    assert baseline.account.account_root != changed_subject.account.account_root


def test_equality_diagnostic_display_wording_changes_neither_root(
    primary_input: FinlandActualEnactedFixedDatePlanInput,
) -> None:
    first_fact = primary_input.date_facts.facts[0]
    inputs: list[FinlandActualEnactedFixedDatePlanInput] = []
    for display in ("display alpha", "display beta"):
        qualification, temporal = _cross_source_temporal_facts(first_fact, display=display)
        inputs.append(
            _replace_first_fact(
                primary_input,
                dataclasses.replace(
                    first_fact,
                    qualification=qualification,
                    temporal_authority=temporal,
                ),
            )
        )
    first_closed = _close(inputs[0])
    second_closed = _close(inputs[1])
    for closed in (first_closed, second_closed):
        _assert_relation(
            closed.relations[0],
            terminal_type=ExcludedHistoryDomain,
            terminal_reason=FinlandActualEnactedFixedDateClosureReason.TEMPORAL_FAMILY_EXCLUDED,
            observation_reasons=(FinlandActualEnactedFixedDateClosureReason.TEMPORAL_FAMILY_EXCLUDED,),
        )
        _assert_included(closed.relations[1])
    first = produce_finland_actual_enacted_fixed_date_plan(first_closed)
    second = produce_finland_actual_enacted_fixed_date_plan(second_closed)
    assert type(first) is Produced
    assert type(second) is Produced
    assert first.plan.plan_value_root == second.plan.plan_value_root
    assert first.account.account_root == second.account.account_root


def test_equality_producer_identity_changes_only_account_root(
    primary_input: FinlandActualEnactedFixedDatePlanInput,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    closed = _close(primary_input)
    for relation in closed.relations:
        _assert_included(relation)
    monkeypatch.setattr(plan_owner, "_PLAN_PRODUCER_ID", "boundary-producer-alpha")
    first = produce_finland_actual_enacted_fixed_date_plan(closed)
    monkeypatch.setattr(plan_owner, "_PLAN_PRODUCER_ID", "boundary-producer-beta")
    second = produce_finland_actual_enacted_fixed_date_plan(closed)
    assert type(first) is Produced
    assert type(second) is Produced
    assert first.plan.plan_value_root == second.plan.plan_value_root
    assert first.account.account_root != second.account.account_root


def test_equality_input_order_changes_neither_root(
    primary_input: FinlandActualEnactedFixedDatePlanInput,
) -> None:
    base_closed = _close(primary_input)
    reordered_closed = _close(
        dataclasses.replace(
            primary_input,
            date_facts=FinlandActualEnactedFixedDateFactPopulation.from_facts(
                tuple(reversed(primary_input.date_facts.facts))
            ),
        )
    )
    for relation in (*base_closed.relations, *reordered_closed.relations):
        _assert_included(relation)
    base = produce_finland_actual_enacted_fixed_date_plan(base_closed)
    reordered = produce_finland_actual_enacted_fixed_date_plan(reordered_closed)
    assert type(base) is Produced
    assert type(reordered) is Produced
    assert base_closed == reordered_closed
    assert base == reordered
    assert base.plan.plan_value_root == reordered.plan.plan_value_root
    assert base.account.account_root == reordered.account.account_root


# 10. Determinism across input order and interpreter hash seeds.


def test_nonempty_roots_are_stable_across_reorder_and_hash_seeds() -> None:
    script = """
import dataclasses
from lawvm.finland.actual_enacted_fixed_date_plan import (
    FinlandActualEnactedFixedDateFactPopulation,
    FinlandActualEnactedFixedDateClosureReason,
    IncludedFixedDateOccurrence,
    Produced,
    close_finland_actual_enacted_fixed_date_plan_input,
    produce_finland_actual_enacted_fixed_date_plan,
)
from tests.test_fi_actual_enacted_fixed_date_plan import _real_input
from tests.test_fi_compiled_exact_section_replace import _request

plan_input = _real_input(
    amendment_id="2026/87",
    parent_id="2023/127",
    request=_request(),
)
outputs = []
for facts in (plan_input.date_facts.facts, tuple(reversed(plan_input.date_facts.facts))):
    changed = dataclasses.replace(
        plan_input,
        date_facts=FinlandActualEnactedFixedDateFactPopulation.from_facts(facts),
    )
    closed = close_finland_actual_enacted_fixed_date_plan_input(changed)
    assert all(type(relation.terminal) is IncludedFixedDateOccurrence for relation in closed.relations)
    assert all(
        tuple(observation.reason_code for observation in relation.observations)
        == (FinlandActualEnactedFixedDateClosureReason.EXACT_MEMBER,)
        for relation in closed.relations
    )
    result = produce_finland_actual_enacted_fixed_date_plan(closed)
    assert type(result) is Produced
    outputs.append((closed, result))
assert outputs[0] == outputs[1]
print(repr(outputs[0]))
"""
    outputs: list[str] = []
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
        outputs.append(completed.stdout.splitlines()[-1])
    assert len(set(outputs)) == 1


# 11. Primary and replication real-route witnesses.


def test_real_witnesses_reproduce_dates_members_order_and_coverage(
    primary_input: FinlandActualEnactedFixedDatePlanInput,
    replication_input: FinlandActualEnactedFixedDatePlanInput,
) -> None:
    primary_closed = close_finland_actual_enacted_fixed_date_plan_input(primary_input)
    for relation in primary_closed.relations:
        _assert_included(relation)
    primary = produce_finland_actual_enacted_fixed_date_plan(primary_closed)
    assert type(primary) is Produced
    assert [member.effective_date for member in primary.plan.members] == [
        "2026-01-26",
        "2026-01-26",
    ]
    assert [member.write_region.address.path for member in primary.plan.members] == [
        (("section", "3"),),
        (("section", "4"),),
    ]
    assert [member.source_member_order for member in primary.plan.members] == [0, 1]
    assert primary.account.coverage.w2a_input_member_total == 2
    assert primary.account.coverage.w2a_positive_total == 2
    assert primary.account.coverage.included_total == 2
    assert primary.account.coverage.planned_member_total == 2
    assert primary.account.coverage.wave_total == 1
    assert primary.account.result_reason is FinlandActualEnactedFixedDatePlanResultReason.PRODUCED

    replication_closed = close_finland_actual_enacted_fixed_date_plan_input(replication_input)
    assert len(replication_closed.relations) == 1
    _assert_included(replication_closed.relations[0])
    replication = produce_finland_actual_enacted_fixed_date_plan(replication_closed)
    assert type(replication) is Produced
    assert [member.effective_date for member in replication.plan.members] == ["2026-02-01"]
    assert [member.write_region.address.path for member in replication.plan.members] == [
        (("section", "1"),),
    ]
    assert [member.source_member_order for member in replication.plan.members] == [0]
    assert replication.account.coverage.w2a_input_member_total == 1
    assert replication.account.coverage.w2a_positive_total == 1
    assert replication.account.coverage.included_total == 1
    assert replication.account.coverage.planned_member_total == 1
    assert replication.account.coverage.wave_total == 1
    assert replication.account.result_reason is FinlandActualEnactedFixedDatePlanResultReason.PRODUCED
