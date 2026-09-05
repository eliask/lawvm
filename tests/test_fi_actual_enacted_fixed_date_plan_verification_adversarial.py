"""Adversarial battery for the independent fixed-date plan checker.

The checker is an assessment seam, not an authority mint.  This module owns
the negative corpus for the production entry point and deliberately does not
import producer decision tables, checker helpers, or private test builders.

Claim basis (one basis per obligation): closed population/account grammar,
terminal precedence and conservation, membership/date/write-region/order and
reference relations, empty-arm/wave/coverage rules, independent roots, and
outer-result dispatch are reconstructed by the checker.  Faithful Phase-A
closure and interpretation of the source are outside this claim.
"""

import copy
import dataclasses
import os
import subprocess
import sys
from dataclasses import replace
from enum import Enum

import pytest
import lawvm.finland.actual_enacted_fixed_date_plan_verification as checker_owner

from lawvm.finland.actual_enacted_fixed_date_plan import (
    FinlandActualEnactedFixedDateClosedInput,
    FinlandActualEnactedFixedDateOccurrenceRelation,
    FinlandActualEnactedFixedDateInputCrosswalkRow,
    FinlandActualEnactedFixedDateClosureResidual,
    FinlandActualEnactedFixedDatePlan,
    FinlandActualEnactedFixedDatePlanMember,
    FinlandActualEnactedFixedDatePlanAccount,
    FinlandActualEnactedFixedDatePlanResultReason,
    FinlandActualEnactedFixedDatePlanResult,
    FinlandActualEnactedFixedDateClosureReason,
    FinlandActualEnactedFixedDateClosureObservation,
    FinlandActualEnactedFixedDateOccurrenceTerminal,
    FinlandActualEnactedFixedDateWholeSectionWriteRegion,
    ExcludedApplicability,
    ExcludedHistoryDomain,
    UnavailableFixedDateFact,
    ContradictedFixedDateFact,
    InvalidBoundaryInput,
    IncludedFixedDateOccurrence,
    FinlandActualEnactedFixedDateWave,
    FinlandPlanInputOwnerKind,
    Produced,
    produce_finland_actual_enacted_fixed_date_plan,
)
from lawvm.finland.actual_enacted_fixed_date_plan_verification import (
    FinlandActualEnactedFixedDatePlanVerificationAgreement,
    FinlandActualEnactedFixedDatePlanVerificationDisagreement,
    FinlandActualEnactedFixedDatePlanVerificationInvariantError,
    FinlandCheckedActualEnactedFixedDatePlan,
    FinlandActualEnactedFixedDatePlanDisagreementCode,
    verify_finland_actual_enacted_fixed_date_plan,
)
from lawvm.substrate.roots import leaf_hash

from tests.test_fi_actual_enacted_fixed_date_plan_verification import build_closed_case, build_real_closed_input

# Keep the test call sites readable while binding to the public enum spelling.
FinlandActualEnactedFixedDatePlanVerificationDisagreementCode = FinlandActualEnactedFixedDatePlanDisagreementCode


_RELATION_DOMAIN = "fi.actual_enacted_fixed_date_plan.occurrence_relation.v4"
_MEMBERSHIP_DOMAIN = "fi.actual_enacted_fixed_date_plan.membership.v2"
_SERIALIZATION_DOMAIN = "fi.actual_enacted_fixed_date_plan.serialization.v1"
_WAVE_DOMAIN = "fi.actual_enacted_fixed_date_plan.waves.v2"
_VALUE_DOMAIN = "fi.actual_enacted_fixed_date_plan.value.v2"
_RELATION_ACCOUNT_DOMAIN = _RELATION_DOMAIN + ".population.v1"
_ACCOUNT_DOMAIN = "fi.actual_enacted_fixed_date_plan.account.v3"
_EVENT_DOMAIN = "fi.actual_enacted_fixed_date_plan.events.v2"
_MIGRATION_DOMAIN = "fi.actual_enacted_fixed_date_plan.migrations.v2"
_CONTRIBUTION_DOMAIN = "fi.actual_enacted_fixed_date_plan.contributions.v2"


def _root(label: str) -> str:
    return leaf_hash("fi.test.actual_enacted_fixed_date.adversarial.v1", {"label": label})


def _count_root(domain: str, schema: str, count: int) -> str:
    return leaf_hash(domain, {"schema": schema, "count": count})


def _base() -> tuple[FinlandActualEnactedFixedDateClosedInput, Produced]:
    closed = build_real_closed_input()
    product = produce_finland_actual_enacted_fixed_date_plan(closed)
    assert type(product) is Produced
    return closed, product


def _check(closed: FinlandActualEnactedFixedDateClosedInput, product: FinlandActualEnactedFixedDatePlanResult) -> FinlandActualEnactedFixedDatePlanVerificationAgreement | FinlandActualEnactedFixedDatePlanVerificationDisagreement:
    return verify_finland_actual_enacted_fixed_date_plan(
        closed_input=closed,
        product=product,
    )


def _check_bad(closed: FinlandActualEnactedFixedDateClosedInput, product: object) -> FinlandActualEnactedFixedDatePlanVerificationAgreement | FinlandActualEnactedFixedDatePlanVerificationDisagreement:
    # Intentional hostile-boundary injection; the one invalid call is expected
    # to become a PRODUCT_SPECIES disagreement at the production entry point.
    return verify_finland_actual_enacted_fixed_date_plan(closed_input=closed, product=product)  # ty: ignore[invalid-argument-type]


def _assert_code(result: FinlandActualEnactedFixedDatePlanVerificationAgreement | FinlandActualEnactedFixedDatePlanVerificationDisagreement, code: FinlandActualEnactedFixedDatePlanDisagreementCode) -> None:
    assert type(result) is FinlandActualEnactedFixedDatePlanVerificationDisagreement
    assert result.code is code


def _assert_agreement(result: FinlandActualEnactedFixedDatePlanVerificationAgreement | FinlandActualEnactedFixedDatePlanVerificationDisagreement) -> None:
    assert type(result) is FinlandActualEnactedFixedDatePlanVerificationAgreement
    assert result.account_root.startswith("sha256:")


def _agreement_only(result: FinlandActualEnactedFixedDatePlanVerificationAgreement | FinlandActualEnactedFixedDatePlanVerificationDisagreement) -> FinlandActualEnactedFixedDatePlanVerificationAgreement:
    if type(result) is not FinlandActualEnactedFixedDatePlanVerificationAgreement:
        raise AssertionError("expected checker agreement")
    return result


def _included_terminal(relation: FinlandActualEnactedFixedDateOccurrenceRelation) -> IncludedFixedDateOccurrence:
    if type(relation.terminal) is not IncludedFixedDateOccurrence:
        raise AssertionError("real fixture must contain an included terminal")
    return relation.terminal


def _singleton_order_one(base: FinlandActualEnactedFixedDateClosedInput) -> FinlandActualEnactedFixedDateClosedInput:
    """Make an ordinary typed singleton whose paired source order is one."""
    singleton = build_closed_case(base, focal_terminal="included", positive_total=1, outer="P")
    relation = singleton.relations[0]
    terminal = replace(_included_terminal(relation), source_member_order=1)
    changed_relation = FinlandActualEnactedFixedDateOccurrenceRelation.from_phase_a(
        terminal=terminal,
        observations=relation.observations,
    )
    rows = tuple(
        replace(row, source_member_order=1)
        if row.owner_ref == terminal.replace_action_root
        else row
        for row in singleton.input_crosswalk
    )
    return FinlandActualEnactedFixedDateClosedInput.from_phase_a(
        w2a_binding=singleton.w2a_binding,
        law_wide_effective_date=singleton.law_wide_effective_date,
        fact_population_root=singleton.fact_population_root,
        population_observations=singleton.population_observations,
        relations=(changed_relation,),
        input_crosswalk=rows,
        residuals=singleton.residuals,
    )


def _force(owner: object, field_name: str, value: object) -> None:
    object.__setattr__(owner, field_name, value)


def _write_region_projection(region: FinlandActualEnactedFixedDateWholeSectionWriteRegion) -> dict[str, object]:
    return {"root": region.address.root, "path": [list(segment) for segment in region.address.path], "ordinals": [list(pair) for pair in region.address.ordinals], "special": None}


def _terminal_projection(terminal: FinlandActualEnactedFixedDateOccurrenceTerminal) -> dict[str, object]:
    if type(terminal) is IncludedFixedDateOccurrence:
        return {"terminal": "included_fixed_date_occurrence", "occurrence_id": terminal.occurrence_id, "replace_action_root": terminal.replace_action_root, "affecting_work_id": terminal.affecting_work_id, "affected_work_id": terminal.affected_work_id, "write_region": _write_region_projection(terminal.write_region), "source_member_order": terminal.source_member_order, "source_use_evidence_root": terminal.source_use_evidence_root}
    if type(terminal) is ExcludedHistoryDomain:
        label = "excluded_history_domain"
    elif type(terminal) is ExcludedApplicability:
        label = "excluded_applicability"
    elif type(terminal) is UnavailableFixedDateFact:
        label = "unavailable_fixed_date_fact"
    elif type(terminal) is ContradictedFixedDateFact:
        label = "contradicted_fixed_date_fact"
    elif type(terminal) is InvalidBoundaryInput:
        label = "invalid_boundary_input"
    else:
        raise AssertionError("unrecognized terminal in test-local encoder")
    return {"terminal": label, "occurrence_id": terminal.occurrence_id, "replace_action_root": terminal.replace_action_root}


def _observation_projection(observation: FinlandActualEnactedFixedDateClosureObservation) -> dict[str, object]:
    return {"proposition": observation.proposition.value, "reason_code": observation.reason_code.value, "evidence_commitment_root": observation.evidence_commitment_root}


def _relation_projection(relation: FinlandActualEnactedFixedDateOccurrenceRelation) -> dict[str, object]:
    return {"schema": "lawvm.fi.actual_enacted_fixed_date_occurrence_relation.v4", "terminal": _terminal_projection(relation.terminal), "observations": [_observation_projection(item) for item in relation.observations]}


def _recommit_relation(relation: FinlandActualEnactedFixedDateOccurrenceRelation) -> None:
    _force(relation, "relation_root", leaf_hash(_RELATION_DOMAIN, _relation_projection(relation)))


def _recommit_plan(plan: FinlandActualEnactedFixedDatePlan) -> None:
    members = [{"member_ref": member.member_ref, "occurrence_id": member.occurrence_id, "replace_action_root": member.replace_action_root, "affecting_work_id": member.affecting_work_id, "affected_work_id": member.affected_work_id, "write_region": _write_region_projection(member.write_region), "source_member_order": member.source_member_order, "effective_date": member.effective_date} for member in plan.members]
    member_refs = [member.member_ref for member in plan.members]
    membership = leaf_hash(_MEMBERSHIP_DOMAIN, {"schema": "lawvm.fi.actual_enacted_fixed_date_membership.v2", "member_refs": sorted(member_refs)})
    serialization = leaf_hash(_SERIALIZATION_DOMAIN, {"schema": "lawvm.fi.actual_enacted_fixed_date_serialization.v1", "member_refs": member_refs})
    waves = [{"member_refs": list(wave.member_refs), "effective_dates": list(wave.effective_dates)} for wave in plan.waves]
    wave_root = leaf_hash(_WAVE_DOMAIN, {"schema": "lawvm.fi.actual_enacted_fixed_date_waves.v2", "waves": waves})
    _force(plan, "membership_root", membership)
    _force(plan, "serialization_root", serialization)
    _force(plan, "wave_root", wave_root)
    _force(plan, "plan_value_root", leaf_hash(_VALUE_DOMAIN, {"schema": "lawvm.fi.actual_enacted_fixed_date_plan_value.v2", "profile_id": plan.profile_id, "profile_root": plan.profile_root, "policy_root": plan.policy_root, "members": members, "membership_root": membership, "serialization_root": serialization, "waves": waves, "wave_root": wave_root}))


def _recommit_account(account: FinlandActualEnactedFixedDatePlanAccount) -> None:
    for relation in account.relations:
        _recommit_relation(relation)
    relation_roots = [relation.relation_root for relation in account.relations]
    residuals = [{"reason_code": item.reason_code.value, "witness_commitment_root": item.witness_commitment_root} for item in account.residuals]
    crosswalk = [{"input_ref": item.input_ref, "owner_kind": item.owner_kind.value, "owner_ref": item.owner_ref, "source_member_order": item.source_member_order} for item in account.input_crosswalk]
    relation_account_root = leaf_hash(_RELATION_ACCOUNT_DOMAIN, {"schema": "lawvm.fi.actual_enacted_fixed_date_relation_population.v1", "relation_roots": relation_roots, "residuals": residuals})
    _force(account, "relation_account_root", relation_account_root)
    coverage = {"w2a_input_member_total": account.coverage.w2a_input_member_total, "w2a_positive_total": account.coverage.w2a_positive_total, "w2a_non_positive_total": account.coverage.w2a_non_positive_total, "w2a_upstream_residual_total": account.coverage.w2a_upstream_residual_total, "included_total": account.coverage.included_total, "history_excluded_total": account.coverage.history_excluded_total, "applicability_excluded_total": account.coverage.applicability_excluded_total, "unavailable_total": account.coverage.unavailable_total, "contradicted_total": account.coverage.contradicted_total, "invalid_total": account.coverage.invalid_total, "closure_residual_total": account.coverage.closure_residual_total, "planned_member_total": account.coverage.planned_member_total, "wave_total": account.coverage.wave_total}
    projection = {"schema": "lawvm.fi.actual_enacted_fixed_date_plan_account.v3", "producer_id": account.producer_id, "result_reason": account.result_reason.value, "closed_input_root": account.closed_input_root, "relation_account_root": relation_account_root, "plan_value_root": account.plan_value_root, "coverage": coverage, "relation_roots": relation_roots, "input_crosswalk": crosswalk, "residuals": residuals, "event_population_root": account.event_population_root, "migration_population_root": account.migration_population_root, "committed_contribution_population_root": account.committed_contribution_population_root, "whole_work_programme": account.whole_work_programme.value, "base_origin": account.base_origin.value}
    _force(account, "account_root", leaf_hash(_ACCOUNT_DOMAIN, projection))


def _recommit_product(product: Produced) -> None:
    _recommit_plan(product.plan)
    _force(product.account, "plan_value_root", product.plan.plan_value_root)
    _recommit_account(product.account)


@pytest.fixture(scope="module")
def real_case() -> tuple[FinlandActualEnactedFixedDateClosedInput, Produced]:
    return _base()


def test_real_public_entry_agrees_and_is_nonauthorizing(real_case: tuple[FinlandActualEnactedFixedDateClosedInput, Produced]) -> None:
    closed, product = real_case
    result = _check(closed, product)
    _assert_agreement(result)


def test_wrong_closed_input_outer_species_raise_named_invariant(
    real_case: tuple[FinlandActualEnactedFixedDateClosedInput, Produced],
) -> None:
    """Admit the closed species before reading fields or comparing values."""
    closed, product = real_case
    _assert_agreement(_check(closed, product))
    for alleged_closed in (None, object(), product, ()):
        with pytest.raises(FinlandActualEnactedFixedDatePlanVerificationInvariantError) as caught:
            # Intentional wrong-species injection at the public closed boundary.
            verify_finland_actual_enacted_fixed_date_plan(
                closed_input=alleged_closed, product=product,  # ty: ignore[invalid-argument-type]
            )
        assert type(caught.value) is FinlandActualEnactedFixedDatePlanVerificationInvariantError
        assert str(caught.value) == "closed_input:checker requires exact closed input"
        assert not isinstance(caught.value, (TypeError, ValueError))
    _assert_agreement(_check(closed, product))


@pytest.mark.parametrize(
    ("focal", "outer"),
    (("included", "P"), ("included", "U"), ("history", "P"),
     ("history", "U"), ("applicability", "P"), ("applicability", "U"),
     ("unavailable", "U"), ("contradicted", "C"), ("invalid", "U")),
)
def test_each_feasible_terminal_has_a_coherent_public_alternative(
    real_case: tuple[FinlandActualEnactedFixedDateClosedInput, Produced],
    focal: str,
    outer: str,
) -> None:
    closed, _ = real_case
    alternative = build_closed_case(closed, focal_terminal=focal, positive_total=1, outer=outer)
    product = produce_finland_actual_enacted_fixed_date_plan(alternative)
    _assert_agreement(_check(alternative, product))


def test_nonincluded_positive_row_may_have_no_source_order(real_case: tuple[FinlandActualEnactedFixedDateClosedInput, Produced]) -> None:
    closed, _ = real_case
    alternative = build_closed_case(closed, focal_terminal="history", positive_total=1, outer="P")
    row = alternative.input_crosswalk[0]
    row_without_order = replace(row, source_member_order=None)
    alternative = FinlandActualEnactedFixedDateClosedInput.from_phase_a(
        w2a_binding=alternative.w2a_binding,
        law_wide_effective_date=alternative.law_wide_effective_date,
        fact_population_root=alternative.fact_population_root,
        population_observations=alternative.population_observations,
        relations=alternative.relations,
        input_crosswalk=(row_without_order,),
        residuals=alternative.residuals,
    )
    _assert_agreement(_check(alternative, produce_finland_actual_enacted_fixed_date_plan(alternative)))


def test_included_and_crosswalk_order_99_are_paired(real_case: tuple[FinlandActualEnactedFixedDateClosedInput, Produced]) -> None:
    closed, _ = real_case
    relation = closed.relations[0]
    terminal = replace(relation.terminal, source_member_order=99)
    changed_relation = FinlandActualEnactedFixedDateOccurrenceRelation.from_phase_a(terminal=terminal, observations=relation.observations)
    changed_row = replace(next(row for row in closed.input_crosswalk if row.owner_ref == terminal.replace_action_root), source_member_order=99)
    rows = tuple(changed_row if row.owner_ref == changed_row.owner_ref else row for row in closed.input_crosswalk)
    alternative = FinlandActualEnactedFixedDateClosedInput.from_phase_a(
        w2a_binding=closed.w2a_binding,
        law_wide_effective_date=closed.law_wide_effective_date,
        fact_population_root=closed.fact_population_root,
        population_observations=closed.population_observations,
        relations=(changed_relation, *closed.relations[1:]),
        input_crosswalk=rows,
        residuals=closed.residuals,
    )
    _assert_agreement(_check(alternative, produce_finland_actual_enacted_fixed_date_plan(alternative)))


def test_distinct_pairs_with_equal_works_region_and_order_remain_two_members(real_case: tuple[FinlandActualEnactedFixedDateClosedInput, Produced]) -> None:
    closed, _ = real_case
    first, second = closed.relations
    first_terminal = _included_terminal(first)
    second_terminal = replace(second.terminal, affecting_work_id=first_terminal.affecting_work_id, affected_work_id=first_terminal.affected_work_id, write_region=first_terminal.write_region, source_member_order=first_terminal.source_member_order)
    alternative_relations = (FinlandActualEnactedFixedDateOccurrenceRelation.from_phase_a(terminal=first_terminal, observations=first.observations), FinlandActualEnactedFixedDateOccurrenceRelation.from_phase_a(terminal=second_terminal, observations=second.observations))
    rows = tuple(replace(row, source_member_order=first_terminal.source_member_order) if row.owner_ref == second_terminal.replace_action_root else row for row in closed.input_crosswalk)
    alternative = FinlandActualEnactedFixedDateClosedInput.from_phase_a(w2a_binding=closed.w2a_binding, law_wide_effective_date=closed.law_wide_effective_date, fact_population_root=closed.fact_population_root, population_observations=closed.population_observations, relations=alternative_relations, input_crosswalk=rows, residuals=closed.residuals)
    product = produce_finland_actual_enacted_fixed_date_plan(alternative)
    assert type(product) is Produced and len(product.plan.members) == 2
    _assert_agreement(_check(alternative, product))


def test_free_alternate_date_region_and_evidence_root_are_accepted(real_case: tuple[FinlandActualEnactedFixedDateClosedInput, Produced]) -> None:
    closed, _ = real_case
    relation = closed.relations[0]
    terminal = replace(relation.terminal, write_region=_included_terminal(closed.relations[1]).write_region, source_use_evidence_root=_root("free-source-evidence"))
    changed_relation = FinlandActualEnactedFixedDateOccurrenceRelation.from_phase_a(terminal=terminal, observations=relation.observations)
    alternative = FinlandActualEnactedFixedDateClosedInput.from_phase_a(w2a_binding=closed.w2a_binding, law_wide_effective_date="2030-01-01", fact_population_root=closed.fact_population_root, population_observations=closed.population_observations, relations=(changed_relation, *closed.relations[1:]), input_crosswalk=closed.input_crosswalk, residuals=closed.residuals)
    _assert_agreement(_check(alternative, produce_finland_actual_enacted_fixed_date_plan(alternative)))


def test_all_crosswalk_owner_kinds_and_unreadable_receipts_are_conserved(real_case: tuple[FinlandActualEnactedFixedDateClosedInput, Produced]) -> None:
    closed, _ = real_case
    positive = next(row for row in closed.input_crosswalk if row.owner_kind is FinlandPlanInputOwnerKind.POSITIVE_OCCURRENCE)
    rows = (
        positive,
        FinlandActualEnactedFixedDateInputCrosswalkRow(input_ref=_root("non-positive"), owner_kind=FinlandPlanInputOwnerKind.NON_POSITIVE_MEMBER, owner_ref=_root("non-positive-owner"), source_member_order=7),
        FinlandActualEnactedFixedDateInputCrosswalkRow(input_ref=_root("unreadable-member"), owner_kind=FinlandPlanInputOwnerKind.UNREADABLE_NON_POSITIVE_MEMBER_SLOT, owner_ref=None, source_member_order=None),
        FinlandActualEnactedFixedDateInputCrosswalkRow(input_ref=_root("upstream"), owner_kind=FinlandPlanInputOwnerKind.UPSTREAM_RESIDUAL, owner_ref=None, source_member_order=None),
        FinlandActualEnactedFixedDateInputCrosswalkRow(input_ref=_root("unreadable-upstream"), owner_kind=FinlandPlanInputOwnerKind.UNREADABLE_UPSTREAM_RESIDUAL_SLOT, owner_ref=None, source_member_order=None),
    )
    residuals = (
        FinlandActualEnactedFixedDateClosureResidual(reason_code=FinlandActualEnactedFixedDateClosureReason.WRONG_BOUNDARY_SPECIES, witness_commitment_root=_root("unreadable-member")),
        FinlandActualEnactedFixedDateClosureResidual(reason_code=FinlandActualEnactedFixedDateClosureReason.WRONG_BOUNDARY_SPECIES, witness_commitment_root=_root("unreadable-upstream")),
    )
    binding = replace(closed.w2a_binding, input_member_total=3, positive_terminal_total=1, non_positive_terminal_total=2, upstream_residual_terminal_total=2)
    alternative = FinlandActualEnactedFixedDateClosedInput.from_phase_a(w2a_binding=binding, law_wide_effective_date=closed.law_wide_effective_date, fact_population_root=closed.fact_population_root, population_observations=closed.population_observations, relations=(closed.relations[0],), input_crosswalk=rows, residuals=residuals)
    product = produce_finland_actual_enacted_fixed_date_plan(alternative)
    _assert_agreement(_check(alternative, product))
    broken = copy.deepcopy(alternative)
    _force(broken, "residuals", broken.residuals[:-1])
    with pytest.raises(FinlandActualEnactedFixedDatePlanVerificationInvariantError):
        _check(broken, product)


def test_product_bound_to_old_closed_subject_cannot_cross_a_coherent_alternative(
    real_case: tuple[FinlandActualEnactedFixedDateClosedInput, Produced],
) -> None:
    closed, product = real_case
    alternative = build_closed_case(closed, focal_terminal="history", positive_total=1, outer="P")
    result = _check(alternative, product)
    assert type(result) is FinlandActualEnactedFixedDatePlanVerificationDisagreement


@pytest.mark.parametrize("bad_product", [None, object(), "produced", 4, True])
def test_product_species_is_exact_and_loud(real_case: tuple[FinlandActualEnactedFixedDateClosedInput, Produced], bad_product: object) -> None:
    _assert_code(_check_bad(real_case[0], bad_product), FinlandActualEnactedFixedDatePlanVerificationDisagreementCode.PRODUCT_SPECIES)


@pytest.mark.parametrize("field_code", (("account_root", FinlandActualEnactedFixedDatePlanDisagreementCode.ROOTS), ("closed_input_root", FinlandActualEnactedFixedDatePlanDisagreementCode.SUBJECT), ("relation_account_root", FinlandActualEnactedFixedDatePlanDisagreementCode.ROOTS), ("event_population_root", FinlandActualEnactedFixedDatePlanDisagreementCode.EMPTY_ARMS), ("migration_population_root", FinlandActualEnactedFixedDatePlanDisagreementCode.EMPTY_ARMS), ("committed_contribution_population_root", FinlandActualEnactedFixedDatePlanDisagreementCode.EMPTY_ARMS)))
def test_stale_account_roots_are_not_trusted(real_case: tuple[FinlandActualEnactedFixedDateClosedInput, Produced], field_code: tuple[str, FinlandActualEnactedFixedDatePlanDisagreementCode]) -> None:
    field, code = field_code
    closed, product = real_case
    forged = copy.deepcopy(product)
    _force(forged.account, field, _root("stale:" + field))
    _assert_code(_check(closed, forged), code)


@pytest.mark.parametrize("field", ("membership_root", "serialization_root", "wave_root", "plan_value_root"))
def test_stale_value_roots_are_not_trusted(real_case: tuple[FinlandActualEnactedFixedDateClosedInput, Produced], field: str) -> None:
    closed, product = real_case
    forged = copy.deepcopy(product)
    _force(forged.plan, field, _root("stale:" + field))
    _assert_code(_check(closed, forged), FinlandActualEnactedFixedDatePlanVerificationDisagreementCode.ROOTS)


def test_stale_relation_root_is_not_trusted(real_case: tuple[FinlandActualEnactedFixedDateClosedInput, Produced]) -> None:
    closed, product = real_case
    forged = copy.deepcopy(product)
    _force(forged.account.relations[0], "relation_root", _root("stale:relation"))
    _assert_code(_check(closed, forged), FinlandActualEnactedFixedDatePlanVerificationDisagreementCode.ROOTS)


def test_stale_closed_root_is_not_trusted(real_case: tuple[FinlandActualEnactedFixedDateClosedInput, Produced]) -> None:
    closed, product = copy.deepcopy(real_case)
    _force(closed, "closed_input_root", _root("stale:closed"))
    with pytest.raises(FinlandActualEnactedFixedDatePlanVerificationInvariantError):
        _check(closed, product)


def test_missing_terminal_and_duplicate_terminal_are_rejected(real_case: tuple[FinlandActualEnactedFixedDateClosedInput, Produced]) -> None:
    closed, product = real_case
    forged = copy.deepcopy(product)
    _force(forged.account, "relations", forged.account.relations[:-1])
    _recommit_account(forged.account)
    _assert_code(_check(closed, forged), FinlandActualEnactedFixedDatePlanVerificationDisagreementCode.ORDER)
    duplicate = copy.deepcopy(product)
    _force(duplicate.account, "relations", (duplicate.account.relations[0], duplicate.account.relations[0]))
    _recommit_account(duplicate.account)
    _assert_code(_check(closed, duplicate), FinlandActualEnactedFixedDatePlanVerificationDisagreementCode.TERMINAL)


def test_extra_terminal_and_crosswalk_rows_are_rejected(real_case: tuple[FinlandActualEnactedFixedDateClosedInput, Produced]) -> None:
    closed, product = real_case
    extra_terminal = copy.deepcopy(product)
    relation = extra_terminal.account.relations[0]
    _force(extra_terminal.account, "relations", (*extra_terminal.account.relations, relation))
    _recommit_account(extra_terminal.account)
    _assert_code(_check(closed, extra_terminal), FinlandActualEnactedFixedDatePlanVerificationDisagreementCode.ORDER)
    extra_row = copy.deepcopy(product)
    row = extra_row.account.input_crosswalk[0]
    _force(extra_row.account, "input_crosswalk", (*extra_row.account.input_crosswalk, row))
    _recommit_account(extra_row.account)
    _assert_code(_check(closed, extra_row), FinlandActualEnactedFixedDatePlanVerificationDisagreementCode.CROSSWALK)


@pytest.mark.parametrize("terminal_type", (ExcludedHistoryDomain, ExcludedApplicability, UnavailableFixedDateFact, ContradictedFixedDateFact, InvalidBoundaryInput))
def test_forged_nonincluded_terminal_from_each_species_is_rejected(real_case: tuple[FinlandActualEnactedFixedDateClosedInput, Produced], terminal_type: type[object]) -> None:
    closed, product = real_case
    forged = copy.deepcopy(product)
    terminal = forged.account.relations[0].terminal
    forged_terminal = terminal_type(occurrence_id=terminal.occurrence_id, replace_action_root=terminal.replace_action_root)
    _force(forged.account.relations[0], "terminal", forged_terminal)
    _recommit_relation(forged.account.relations[0])
    _recommit_account(forged.account)
    _assert_code(_check(closed, forged), FinlandActualEnactedFixedDatePlanVerificationDisagreementCode.TERMINAL)


@pytest.mark.parametrize("focal", ("history", "applicability", "unavailable", "contradicted", "invalid"))
def test_forged_included_terminal_cannot_promote_a_nonincluded_closed_case(real_case: tuple[FinlandActualEnactedFixedDateClosedInput, Produced], focal: str) -> None:
    closed, _ = real_case
    outer = "C" if focal == "contradicted" else "U" if focal in {"unavailable", "invalid"} else "P"
    nonincluded = build_closed_case(closed, focal_terminal=focal, positive_total=1, outer=outer)
    product = produce_finland_actual_enacted_fixed_date_plan(nonincluded)
    forged = copy.deepcopy(product)
    _force(forged.account.relations[0], "terminal", closed.relations[0].terminal)
    _recommit_relation(forged.account.relations[0])
    _recommit_account(forged.account)
    _assert_code(_check(nonincluded, forged), FinlandActualEnactedFixedDatePlanVerificationDisagreementCode.TERMINAL)


def test_policy_and_profile_roots_are_bound_to_the_closed_subject(real_case: tuple[FinlandActualEnactedFixedDateClosedInput, Produced]) -> None:
    closed, product = real_case
    for field in ("profile_root", "policy_root"):
        forged = copy.deepcopy(product)
        _force(forged.plan, field, _root("forged:" + field))
        _recommit_plan(forged.plan)
        _force(forged.account, "plan_value_root", forged.plan.plan_value_root)
        _recommit_account(forged.account)
        _assert_code(_check(closed, forged), FinlandActualEnactedFixedDatePlanVerificationDisagreementCode.ROOTS)


@pytest.mark.parametrize("field", ("profile_root", "policy_root"))
def test_different_valid_plan_roots_are_rejected_without_rebinding(real_case: tuple[FinlandActualEnactedFixedDateClosedInput, Produced], field: str) -> None:
    closed, product = real_case
    forged = copy.deepcopy(product)
    _force(forged.plan, field, _root("different-valid-" + field))
    _assert_code(_check(closed, forged), FinlandActualEnactedFixedDatePlanVerificationDisagreementCode.ROOTS)


def test_wrong_effective_date_is_rejected_after_rehashing_value(real_case: tuple[FinlandActualEnactedFixedDateClosedInput, Produced]) -> None:
    closed, product = real_case
    forged = copy.deepcopy(product)
    member = forged.plan.members[0]
    _force(member, "effective_date", "2099-12-31")
    _recommit_plan(forged.plan)
    _force(forged.account, "plan_value_root", forged.plan.plan_value_root)
    _recommit_account(forged.account)
    _assert_code(_check(closed, forged), FinlandActualEnactedFixedDatePlanVerificationDisagreementCode.DATE)


def test_cross_occurrence_date_and_action_join_cannot_be_swapped(real_case: tuple[FinlandActualEnactedFixedDateClosedInput, Produced]) -> None:
    closed, product = real_case
    if len(product.plan.members) < 2:
        pytest.skip("the public real fixture has one positive occurrence")
    forged = copy.deepcopy(product)
    first, second = forged.plan.members[:2]
    _force(forged.plan, "members", (replace(first, replace_action_root=second.replace_action_root), second))
    _recommit_plan(forged.plan)
    _force(forged.account, "plan_value_root", forged.plan.plan_value_root)
    _recommit_account(forged.account)
    _assert_code(_check(closed, forged), FinlandActualEnactedFixedDatePlanVerificationDisagreementCode.MEMBERSHIP)


def test_different_closed_population_date_does_not_join_to_old_product(real_case: tuple[FinlandActualEnactedFixedDateClosedInput, Produced]) -> None:
    closed, product = real_case
    alternative = FinlandActualEnactedFixedDateClosedInput.from_phase_a(w2a_binding=closed.w2a_binding, law_wide_effective_date="2030-01-01", fact_population_root=closed.fact_population_root, population_observations=closed.population_observations, relations=closed.relations, input_crosswalk=closed.input_crosswalk, residuals=closed.residuals)
    result = _check(alternative, product)
    _assert_code(result, FinlandActualEnactedFixedDatePlanVerificationDisagreementCode.DATE)


def test_wrong_write_region_and_source_order_are_rejected(real_case: tuple[FinlandActualEnactedFixedDateClosedInput, Produced]) -> None:
    closed, product = real_case
    forged = copy.deepcopy(product)
    member = forged.plan.members[0]
    _force(member.write_region.address, "path", (("section", "forged"),))
    _recommit_plan(forged.plan)
    _force(forged.account, "plan_value_root", forged.plan.plan_value_root)
    _recommit_account(forged.account)
    _assert_code(_check(closed, forged), FinlandActualEnactedFixedDatePlanVerificationDisagreementCode.WRITE_REGION)


def test_wrong_source_member_order_is_rejected_after_value_reroot(real_case: tuple[FinlandActualEnactedFixedDateClosedInput, Produced]) -> None:
    closed, product = real_case
    forged = copy.deepcopy(product)
    _force(forged.plan.members[0], "source_member_order", forged.plan.members[0].source_member_order + 9)
    _recommit_plan(forged.plan)
    _force(forged.account, "plan_value_root", forged.plan.plan_value_root)
    _recommit_account(forged.account)
    _assert_code(_check(closed, forged), FinlandActualEnactedFixedDatePlanVerificationDisagreementCode.MEMBERSHIP)


def test_boolean_source_order_is_malformed_before_membership_equality(
    real_case: tuple[FinlandActualEnactedFixedDateClosedInput, Produced],
) -> None:
    closed = _singleton_order_one(real_case[0])
    product = produce_finland_actual_enacted_fixed_date_plan(closed)
    assert type(product) is Produced
    _assert_agreement(_check(closed, product))
    forged = copy.deepcopy(product)
    _force(forged.plan.members[0], "source_member_order", True)
    _recommit_plan(forged.plan)
    _force(forged.account, "plan_value_root", forged.plan.plan_value_root)
    _recommit_account(forged.account)
    _assert_code(_check(closed, forged), FinlandActualEnactedFixedDatePlanVerificationDisagreementCode.MALFORMED_PRIMITIVE)


def test_order_and_equal_looking_identity_are_checked(real_case: tuple[FinlandActualEnactedFixedDateClosedInput, Produced]) -> None:
    closed, product = real_case
    forged = copy.deepcopy(product)
    member = forged.plan.members[0]
    _force(member, "occurrence_id", str(member.occurrence_id))
    _force(member, "member_ref", _root("equal-looking-distinct-occurrence"))
    _recommit_plan(forged.plan)
    _force(forged.account, "plan_value_root", forged.plan.plan_value_root)
    _recommit_account(forged.account)
    _assert_code(_check(closed, forged), FinlandActualEnactedFixedDatePlanVerificationDisagreementCode.REFERENCES)


def test_input_subject_root_cannot_be_used_as_member_reference(real_case: tuple[FinlandActualEnactedFixedDateClosedInput, Produced]) -> None:
    closed, product = real_case
    forged = copy.deepcopy(product)
    member = forged.plan.members[0]
    _force(member, "member_ref", leaf_hash("fi.actual_enacted_fixed_date_plan.member_ref.v3", {"schema": "lawvm.fi.actual_enacted_fixed_date_member_ref.v3", "occurrence_id": member.occurrence_id, "replace_action_root": member.replace_action_root, "input_subject_root": closed.closed_input_root}))
    _recommit_plan(forged.plan)
    _force(forged.account, "plan_value_root", forged.plan.plan_value_root)
    _recommit_account(forged.account)
    _assert_code(_check(closed, forged), FinlandActualEnactedFixedDatePlanVerificationDisagreementCode.REFERENCES)


def _detached(value: str) -> str:
    return bytes(value, "utf-8").decode("utf-8")


def test_equal_looking_distinct_occurrence_strings_are_conserved(real_case: tuple[FinlandActualEnactedFixedDateClosedInput, Produced]) -> None:
    closed, product = real_case
    forged = copy.deepcopy(product)
    member = forged.plan.members[0]
    _force(member, "occurrence_id", _detached(member.occurrence_id))
    _force(member, "replace_action_root", _detached(member.replace_action_root))
    _force(member, "member_ref", leaf_hash("fi.actual_enacted_fixed_date_plan.member_ref.v3", {"schema": "lawvm.fi.actual_enacted_fixed_date_member_ref.v3", "occurrence_id": member.occurrence_id, "replace_action_root": member.replace_action_root}))
    _recommit_plan(forged.plan)
    _force(forged.account, "plan_value_root", forged.plan.plan_value_root)
    _recommit_account(forged.account)
    _assert_agreement(_check(closed, forged))


def test_empty_arms_must_be_the_declared_empty_roots(real_case: tuple[FinlandActualEnactedFixedDateClosedInput, Produced]) -> None:
    closed, product = real_case
    forged = copy.deepcopy(product)
    _force(forged.account, "event_population_root", _count_root(_EVENT_DOMAIN, "lawvm.fi.actual_enacted_fixed_date_events.v2", 1))
    _recommit_account(forged.account)
    _assert_code(_check(closed, forged), FinlandActualEnactedFixedDatePlanVerificationDisagreementCode.EMPTY_ARMS)


def test_nonempty_commitment_arms_are_not_accepted(real_case: tuple[FinlandActualEnactedFixedDateClosedInput, Produced]) -> None:
    closed, product = real_case
    forged = copy.deepcopy(product)
    _force(forged.account, "migration_population_root", _count_root(_MIGRATION_DOMAIN, "lawvm.fi.actual_enacted_fixed_date_migrations.v2", 1))
    _force(forged.account, "committed_contribution_population_root", _count_root(_CONTRIBUTION_DOMAIN, "lawvm.fi.actual_enacted_fixed_date_contributions.v2", 1))
    _recommit_account(forged.account)
    _assert_code(_check(closed, forged), FinlandActualEnactedFixedDatePlanVerificationDisagreementCode.EMPTY_ARMS)


def test_waves_and_coverage_cannot_lie_about_members(real_case: tuple[FinlandActualEnactedFixedDateClosedInput, Produced]) -> None:
    closed, product = real_case
    forged = copy.deepcopy(product)
    _force(forged.plan, "waves", ())
    _recommit_plan(forged.plan)
    _force(forged.account, "plan_value_root", forged.plan.plan_value_root)
    _force(forged.account.coverage, "wave_total", 0)
    _force(forged.account, "coverage", forged.account.coverage)
    _recommit_account(forged.account)
    _assert_code(_check(closed, forged), FinlandActualEnactedFixedDatePlanVerificationDisagreementCode.WAVES)


def test_wave_for_empty_membership_is_rejected(real_case: tuple[FinlandActualEnactedFixedDateClosedInput, Produced]) -> None:
    empty = build_closed_case(real_case[0], positive_total=0, outer="P")
    product = produce_finland_actual_enacted_fixed_date_plan(empty)
    assert type(product) is Produced
    forged = copy.deepcopy(product)
    date = real_case[0].law_wide_effective_date
    assert date is not None
    wave = FinlandActualEnactedFixedDateWave(member_refs=(real_case[1].plan.members[0].member_ref,), effective_dates=(date,))
    _force(forged.plan, "waves", (wave,))
    _recommit_plan(forged.plan)
    _force(forged.account, "plan_value_root", forged.plan.plan_value_root)
    _recommit_account(forged.account)
    _assert_code(_check(empty, forged), FinlandActualEnactedFixedDatePlanVerificationDisagreementCode.WAVES)


def test_coverage_census_is_independent_of_the_supplied_counter(real_case: tuple[FinlandActualEnactedFixedDateClosedInput, Produced]) -> None:
    closed, product = real_case
    forged = copy.deepcopy(product)
    _force(forged.account.coverage, "included_total", forged.account.coverage.included_total + 1)
    _force(forged.account.coverage, "planned_member_total", forged.account.coverage.planned_member_total + 1)
    _recommit_account(forged.account)
    _assert_code(_check(closed, forged), FinlandActualEnactedFixedDatePlanVerificationDisagreementCode.COVERAGE)


def test_crosswalk_order_and_owner_pair_are_not_repaired_by_sorting(real_case: tuple[FinlandActualEnactedFixedDateClosedInput, Produced]) -> None:
    closed, product = real_case
    if not product.account.input_crosswalk:
        pytest.skip("the public fixture has no crosswalk rows")
    forged = copy.deepcopy(product)
    row = forged.account.input_crosswalk[0]
    _force(row, "source_member_order", (row.source_member_order or 0) + 9)
    _recommit_account(forged.account)
    _assert_code(_check(closed, forged), FinlandActualEnactedFixedDatePlanVerificationDisagreementCode.CROSSWALK)


def test_outer_result_reason_is_not_caller_selected(real_case: tuple[FinlandActualEnactedFixedDateClosedInput, Produced]) -> None:
    closed, product = real_case
    forged = copy.deepcopy(product)
    _force(forged.account, "result_reason", FinlandActualEnactedFixedDatePlanResultReason.CLOSED_INPUT_UNAVAILABLE)
    _recommit_account(forged.account)
    _assert_code(_check(closed, forged), FinlandActualEnactedFixedDatePlanVerificationDisagreementCode.OUTER)


def test_boolean_coverage_counter_is_malformed_before_census_equality(
    real_case: tuple[FinlandActualEnactedFixedDateClosedInput, Produced],
) -> None:
    closed = _singleton_order_one(real_case[0])
    product = produce_finland_actual_enacted_fixed_date_plan(closed)
    assert type(product) is Produced
    _assert_agreement(_check(closed, product))
    forged = copy.deepcopy(product)
    _force(forged.account.coverage, "included_total", True)
    _recommit_account(forged.account)
    _assert_code(_check(closed, forged), FinlandActualEnactedFixedDatePlanVerificationDisagreementCode.MALFORMED_PRIMITIVE)


class _WrongStatus(Enum):
    NOT_COMPUTED = "not_computed"


class _EqualText(str):
    """Equal-looking but wrong-species scalar for exact boundary probes."""


class _PlanSubclass(FinlandActualEnactedFixedDatePlan):
    pass


class _AccountSubclass(FinlandActualEnactedFixedDatePlanAccount):
    pass


class _MemberSubclass(FinlandActualEnactedFixedDatePlanMember):
    pass


@pytest.mark.parametrize("field", ("profile_root", "policy_root"))
def test_plan_policy_roots_require_exact_plain_strings(real_case: tuple[FinlandActualEnactedFixedDateClosedInput, Produced], field: str) -> None:
    closed, product = real_case
    forged = copy.deepcopy(product)
    _force(forged.plan, field, _EqualText(getattr(forged.plan, field)))
    _recommit_plan(forged.plan)
    _force(forged.account, "plan_value_root", forged.plan.plan_value_root)
    _recommit_account(forged.account)
    _assert_code(_check(closed, forged), FinlandActualEnactedFixedDatePlanVerificationDisagreementCode.MALFORMED_PRIMITIVE)


def test_different_valid_profile_id_is_subject_bound(real_case: tuple[FinlandActualEnactedFixedDateClosedInput, Produced]) -> None:
    closed, product = real_case
    forged = copy.deepcopy(product)
    _force(forged.plan, "profile_id", "lawvm.fi.actual_enacted_fixed_date_plan.attacker.v1")
    _recommit_plan(forged.plan)
    _force(forged.account, "plan_value_root", forged.plan.plan_value_root)
    _recommit_account(forged.account)
    _assert_code(_check(closed, forged), FinlandActualEnactedFixedDatePlanVerificationDisagreementCode.SUBJECT)


def test_different_valid_producer_id_is_subject_bound(real_case: tuple[FinlandActualEnactedFixedDateClosedInput, Produced]) -> None:
    closed, product = real_case
    forged = copy.deepcopy(product)
    _force(forged.account, "producer_id", "lawvm.finland.actual_enacted_fixed_date_plan.attacker.v2")
    _recommit_account(forged.account)
    _assert_code(_check(closed, forged), FinlandActualEnactedFixedDatePlanVerificationDisagreementCode.SUBJECT)


@pytest.mark.parametrize("field", ("member_refs", "effective_dates"))
def test_wave_equal_valued_subclass_scalars_are_not_admitted(real_case: tuple[FinlandActualEnactedFixedDateClosedInput, Produced], field: str) -> None:
    closed, product = real_case
    forged = copy.deepcopy(product)
    wave = forged.plan.waves[0]
    if field == "member_refs":
        _force(wave, field, tuple(_EqualText(value) for value in wave.member_refs))
    else:
        _force(wave, field, tuple(_EqualText(value) for value in wave.effective_dates))
    _recommit_plan(forged.plan)
    _force(forged.account, "plan_value_root", forged.plan.plan_value_root)
    _recommit_account(forged.account)
    _assert_code(_check(closed, forged), FinlandActualEnactedFixedDatePlanVerificationDisagreementCode.MALFORMED_PRIMITIVE)


def test_equal_valued_subclass_account_plan_root_is_not_admitted(real_case: tuple[FinlandActualEnactedFixedDateClosedInput, Produced]) -> None:
    closed, product = real_case
    forged = copy.deepcopy(product)
    _force(forged.account, "plan_value_root", _EqualText(forged.account.plan_value_root))
    _assert_code(_check(closed, forged), FinlandActualEnactedFixedDatePlanVerificationDisagreementCode.MALFORMED_PRIMITIVE)


@pytest.mark.parametrize("wire_value", ("extra_fact", "wrong_boundary_species"))
def test_equal_valued_counterfeit_residual_reason_is_not_admitted(real_case: tuple[FinlandActualEnactedFixedDateClosedInput, Produced], wire_value: str) -> None:
    closed, _ = real_case
    residual_case = build_closed_case(closed, focal_terminal="history", positive_total=1, outer="U")
    product = produce_finland_actual_enacted_fixed_date_plan(residual_case)
    forged = copy.deepcopy(product)
    assert forged.account.residuals
    counterfeit = object.__new__(FinlandActualEnactedFixedDateClosureReason)
    object.__setattr__(counterfeit, "_name_", "UNKNOWN")
    object.__setattr__(counterfeit, "_value_", wire_value)
    _force(forged.account.residuals[0], "reason_code", counterfeit)
    _recommit_account(forged.account)
    _assert_code(_check(residual_case, forged), FinlandActualEnactedFixedDatePlanVerificationDisagreementCode.CROSSWALK)


def test_observation_reason_wrong_enum_species_with_same_wire_is_rejected(
    real_case: tuple[FinlandActualEnactedFixedDateClosedInput, Produced],
) -> None:
    closed, product = real_case
    forged = copy.deepcopy(product)
    observation = forged.account.relations[0].observations[0]
    foreign_reason = Enum("ForeignObservationReason", {"SAME_WIRE": observation.reason_code.value}).SAME_WIRE
    _force(observation, "reason_code", foreign_reason)
    _recommit_relation(forged.account.relations[0])
    _recommit_account(forged.account)
    _assert_code(_check(closed, forged), FinlandActualEnactedFixedDatePlanVerificationDisagreementCode.OBSERVATIONS)


def test_exact_plan_species_is_required_even_for_a_public_subclass(
    real_case: tuple[FinlandActualEnactedFixedDateClosedInput, Produced],
) -> None:
    closed, product = real_case
    plan = product.plan
    hostile = _PlanSubclass(
        profile_id=plan.profile_id,
        profile_root=plan.profile_root,
        policy_root=plan.policy_root,
        members=plan.members,
        waves=plan.waves,
        membership_root=plan.membership_root,
        serialization_root=plan.serialization_root,
        wave_root=plan.wave_root,
        plan_value_root=plan.plan_value_root,
    )
    forged = copy.deepcopy(product)
    _force(forged, "plan", hostile)
    _assert_code(_check(closed, forged), FinlandActualEnactedFixedDatePlanVerificationDisagreementCode.PRODUCT_SPECIES)


def test_exact_account_species_is_required_even_for_a_public_subclass(
    real_case: tuple[FinlandActualEnactedFixedDateClosedInput, Produced],
) -> None:
    closed, product = real_case
    account = product.account
    hostile = _AccountSubclass(
        producer_id=account.producer_id,
        result_reason=account.result_reason,
        closed_input_root=account.closed_input_root,
        relation_account_root=account.relation_account_root,
        plan_value_root=account.plan_value_root,
        coverage=account.coverage,
        relations=account.relations,
        input_crosswalk=account.input_crosswalk,
        residuals=account.residuals,
        event_population_root=account.event_population_root,
        migration_population_root=account.migration_population_root,
        committed_contribution_population_root=account.committed_contribution_population_root,
        whole_work_programme=account.whole_work_programme,
        base_origin=account.base_origin,
        account_root=account.account_root,
    )
    forged = copy.deepcopy(product)
    _force(forged, "account", hostile)
    _assert_code(_check(closed, forged), FinlandActualEnactedFixedDatePlanVerificationDisagreementCode.PRODUCT_SPECIES)


def test_exact_member_species_is_required_even_for_a_public_subclass(
    real_case: tuple[FinlandActualEnactedFixedDateClosedInput, Produced],
) -> None:
    closed, product = real_case
    member = product.plan.members[0]
    hostile = _MemberSubclass(
        member_ref=member.member_ref,
        occurrence_id=member.occurrence_id,
        replace_action_root=member.replace_action_root,
        affecting_work_id=member.affecting_work_id,
        affected_work_id=member.affected_work_id,
        write_region=member.write_region,
        source_member_order=member.source_member_order,
        effective_date=member.effective_date,
    )
    forged = copy.deepcopy(product)
    _force(forged.plan, "members", (hostile, *forged.plan.members[1:]))
    _assert_code(_check(closed, forged), FinlandActualEnactedFixedDatePlanVerificationDisagreementCode.PRODUCT_SPECIES)


@pytest.mark.parametrize("field", ("closure_producer_id", "profile_root", "policy_root", "event_population_root", "migration_population_root", "committed_contribution_population_root"))
def test_closed_derived_fields_require_exact_plain_strings(real_case: tuple[FinlandActualEnactedFixedDateClosedInput, Produced], field: str) -> None:
    closed, product = copy.deepcopy(real_case)
    _force(closed, field, _EqualText(getattr(closed, field)))
    with pytest.raises(FinlandActualEnactedFixedDatePlanVerificationInvariantError):
        _check(closed, product)


def test_checked_wrapper_cannot_bind_swapped_agreement_subject(real_case: tuple[FinlandActualEnactedFixedDateClosedInput, Produced]) -> None:
    closed, product = real_case
    agreement = _agreement_only(_check(closed, product))
    swapped = replace(agreement, plan_value_root=agreement.account_root, account_root=agreement.closed_input_root)
    with pytest.raises(ValueError):
        FinlandCheckedActualEnactedFixedDatePlan(closed_input=closed, product=product, agreement=swapped)


def test_checked_wrapper_cannot_bind_checker_identity_or_boundary(real_case: tuple[FinlandActualEnactedFixedDateClosedInput, Produced]) -> None:
    closed, product = real_case
    agreement = _agreement_only(_check(closed, product))
    swapped = replace(agreement, checker_id="attacker", boundary="attacker-boundary")
    with pytest.raises(ValueError):
        FinlandCheckedActualEnactedFixedDatePlan(closed_input=closed, product=product, agreement=swapped)


def test_checked_wrapper_accepts_coherent_agreement(real_case: tuple[FinlandActualEnactedFixedDateClosedInput, Produced]) -> None:
    closed, product = real_case
    agreement = _agreement_only(_check(closed, product))
    wrapper = FinlandCheckedActualEnactedFixedDatePlan(closed_input=closed, product=product, agreement=agreement)
    assert wrapper.agreement == agreement


def test_wrong_enum_species_and_malformed_primitives_are_rejected(real_case: tuple[FinlandActualEnactedFixedDateClosedInput, Produced]) -> None:
    closed, product = copy.deepcopy(real_case)
    forged = copy.deepcopy(product)
    _force(forged.account, "whole_work_programme", _WrongStatus.NOT_COMPUTED)
    _recommit_account(forged.account)
    _assert_code(_check(closed, forged), FinlandActualEnactedFixedDatePlanVerificationDisagreementCode.EMPTY_ARMS)
    malformed = copy.deepcopy(product)
    _force(malformed.plan.members[0], "effective_date", "not-a-date")
    _recommit_plan(malformed.plan)
    _force(malformed.account, "plan_value_root", malformed.plan.plan_value_root)
    _recommit_account(malformed.account)
    _assert_code(_check(closed, malformed), FinlandActualEnactedFixedDatePlanVerificationDisagreementCode.MALFORMED_PRIMITIVE)


def test_counterfeit_reason_member_with_known_wire_value_is_not_admitted(real_case: tuple[FinlandActualEnactedFixedDateClosedInput, Produced]) -> None:
    closed, product = real_case
    forged = copy.deepcopy(product)
    observation = forged.account.relations[0].observations[0]
    counterfeit = object.__new__(FinlandActualEnactedFixedDateClosureReason)
    object.__setattr__(counterfeit, "_name_", "UNKNOWN")
    object.__setattr__(counterfeit, "_value_", observation.reason_code.value)
    _force(observation, "reason_code", counterfeit)
    _recommit_relation(forged.account.relations[0])
    _recommit_account(forged.account)
    _assert_code(_check(closed, forged), FinlandActualEnactedFixedDatePlanVerificationDisagreementCode.OBSERVATIONS)
    corrupted_closed = copy.deepcopy(closed)
    closed_observation = corrupted_closed.relations[0].observations[0]
    _force(closed_observation, "reason_code", counterfeit)
    with pytest.raises(FinlandActualEnactedFixedDatePlanVerificationInvariantError):
        _check(corrupted_closed, product)


def test_deepcopy_is_valid_and_alias_identity_is_irrelevant(real_case: tuple[FinlandActualEnactedFixedDateClosedInput, Produced]) -> None:
    closed, product = real_case
    _assert_agreement(_check(copy.deepcopy(closed), copy.deepcopy(product)))
    alias = copy.deepcopy(product)
    _force(alias.account, "producer_id", "different-but-equal-semantics")
    _recommit_account(alias.account)
    _assert_code(_check(closed, alias), FinlandActualEnactedFixedDatePlanVerificationDisagreementCode.SUBJECT)


def test_local_recommitter_is_identity_preserving_for_honest_values(real_case: tuple[FinlandActualEnactedFixedDateClosedInput, Produced]) -> None:
    closed, product = real_case
    forged = copy.deepcopy(product)
    before_plan_root = forged.plan.plan_value_root
    before_relation_account_root = forged.account.relation_account_root
    before_account_root = forged.account.account_root
    _recommit_product(forged)
    assert forged.plan.plan_value_root == before_plan_root
    assert forged.account.relation_account_root == before_relation_account_root
    assert forged.account.account_root == before_account_root
    _assert_agreement(_check(closed, forged))


def test_frozen_inputs_reject_normal_mutation_and_forced_corruption_fails_loud(real_case: tuple[FinlandActualEnactedFixedDateClosedInput, Produced]) -> None:
    closed, product = copy.deepcopy(real_case)
    with pytest.raises(dataclasses.FrozenInstanceError):
        closed.law_wide_effective_date = closed.law_wide_effective_date  # ty: ignore[invalid-assignment]
    _force(closed, "closed_input_root", _root("forced-corruption"))
    with pytest.raises(FinlandActualEnactedFixedDatePlanVerificationInvariantError):
        _check(closed, product)


def test_unexpected_checker_failure_is_not_swallowed(real_case: tuple[FinlandActualEnactedFixedDateClosedInput, Produced], monkeypatch: pytest.MonkeyPatch) -> None:
    closed, product = real_case

    def explode(_domain: str, _value: object) -> str:
        raise AssertionError("unexpected checker failure")

    monkeypatch.setattr(checker_owner, "leaf_hash", explode)
    with pytest.raises(AssertionError, match="unexpected checker failure"):
        _check(closed, product)


def test_reordered_input_is_semantically_canonical(real_case: tuple[FinlandActualEnactedFixedDateClosedInput, Produced]) -> None:
    closed, product = real_case
    reordered_relations = tuple(reversed(closed.relations))
    reordered = replace(closed, relations=reordered_relations)
    assert reordered.relations == reordered_relations
    assert reordered.relations != closed.relations
    rebuilt = produce_finland_actual_enacted_fixed_date_plan(reordered)
    _assert_agreement(_check(reordered, rebuilt))
    assert rebuilt.account.account_root == product.account.account_root


def test_reordered_product_relations_cannot_change_account_order(real_case: tuple[FinlandActualEnactedFixedDateClosedInput, Produced]) -> None:
    closed, product = real_case
    forged = copy.deepcopy(product)
    _force(forged.account, "relations", tuple(reversed(forged.account.relations)))
    for relation in forged.account.relations:
        _recommit_relation(relation)
    _recommit_account(forged.account)
    _assert_code(_check(closed, forged), FinlandActualEnactedFixedDatePlanVerificationDisagreementCode.TERMINAL)


def test_hash_seed_determinism(real_case: tuple[FinlandActualEnactedFixedDateClosedInput, Produced]) -> None:
    del real_case
    code = """from tests.test_fi_actual_enacted_fixed_date_plan_verification import build_real_closed_input
from lawvm.finland.actual_enacted_fixed_date_plan import produce_finland_actual_enacted_fixed_date_plan
from lawvm.finland.actual_enacted_fixed_date_plan_verification import verify_finland_actual_enacted_fixed_date_plan
from lawvm.finland.actual_enacted_fixed_date_plan_verification import FinlandActualEnactedFixedDatePlanVerificationAgreement, FinlandActualEnactedFixedDatePlanVerificationDisagreement, FinlandActualEnactedFixedDatePlanDisagreementCode
c=build_real_closed_input(); p=produce_finland_actual_enacted_fixed_date_plan(c); r=verify_finland_actual_enacted_fixed_date_plan(closed_input=c, product=p)
object.__setattr__(p.account, 'event_population_root', 'sha256:' + 'f' * 64)
bad=verify_finland_actual_enacted_fixed_date_plan(closed_input=c, product=p)
assert type(r) is FinlandActualEnactedFixedDatePlanVerificationAgreement
assert type(bad) is FinlandActualEnactedFixedDatePlanVerificationDisagreement
assert bad.code is FinlandActualEnactedFixedDatePlanDisagreementCode.EMPTY_ARMS
print(r.account_root, bad.code)
"""
    outputs: list[str] = []
    for seed in ("1", "2", "3"):
        env = dict(os.environ, PYTHONHASHSEED=seed)
        run = subprocess.run([sys.executable, "-c", code], check=True, capture_output=True, text=True, env=env)
        outputs.append(run.stdout)
    assert outputs[0] == outputs[1] == outputs[2]
