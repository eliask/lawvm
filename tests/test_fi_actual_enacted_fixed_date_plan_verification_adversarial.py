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
from collections.abc import Callable
import ast
import dataclasses
import inspect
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

from tests.test_fi_actual_enacted_fixed_date_plan_verification import (
    _assert_literal_roots,
    _recommit_literal_roots,
    build_closed_case,
    build_real_closed_input,
)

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
    _assert_literal_roots(closed)
    before_closed_relation_roots = tuple(item.relation_root for item in closed.relations)
    product = produce_finland_actual_enacted_fixed_date_plan(closed)
    assert type(product) is Produced
    before_plan_root = product.plan.plan_value_root
    before_relation_account_root = product.account.relation_account_root
    before_account_root = product.account.account_root
    _recommit_product(product)
    assert product.plan.plan_value_root == before_plan_root
    assert product.account.relation_account_root == before_relation_account_root
    assert product.account.account_root == before_account_root
    _assert_literal_roots(closed)
    assert tuple(item.relation_root for item in closed.relations) == before_closed_relation_roots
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


def _assert_code(
    result: FinlandActualEnactedFixedDatePlanVerificationAgreement | FinlandActualEnactedFixedDatePlanVerificationDisagreement,
    code: FinlandActualEnactedFixedDatePlanDisagreementCode,
    *,
    path: str,
) -> None:
    assert type(result) is FinlandActualEnactedFixedDatePlanVerificationDisagreement
    assert result.code is code
    assert path
    assert result.path == path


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
    _recommit_plan_value_root_only(plan)


def _recommit_account(account: FinlandActualEnactedFixedDatePlanAccount) -> None:
    for relation in account.relations:
        _recommit_relation(relation)
    relation_roots = [relation.relation_root for relation in account.relations]
    residuals = [{"reason_code": item.reason_code.value, "witness_commitment_root": item.witness_commitment_root} for item in account.residuals]
    relation_account_root = leaf_hash(_RELATION_ACCOUNT_DOMAIN, {"schema": "lawvm.fi.actual_enacted_fixed_date_relation_population.v1", "relation_roots": relation_roots, "residuals": residuals})
    _force(account, "relation_account_root", relation_account_root)
    _recommit_account_root_only(account)


def _recommit_account_root_only(account: FinlandActualEnactedFixedDatePlanAccount) -> None:
    """Refresh only the enclosing account commitment, preserving field roots."""
    projection = {
        "schema": "lawvm.fi.actual_enacted_fixed_date_plan_account.v3",
        "producer_id": account.producer_id,
        "result_reason": account.result_reason.value,
        "closed_input_root": account.closed_input_root,
        "relation_account_root": account.relation_account_root,
        "plan_value_root": account.plan_value_root,
        "coverage": {
            "w2a_input_member_total": account.coverage.w2a_input_member_total,
            "w2a_positive_total": account.coverage.w2a_positive_total,
            "w2a_non_positive_total": account.coverage.w2a_non_positive_total,
            "w2a_upstream_residual_total": account.coverage.w2a_upstream_residual_total,
            "included_total": account.coverage.included_total,
            "history_excluded_total": account.coverage.history_excluded_total,
            "applicability_excluded_total": account.coverage.applicability_excluded_total,
            "unavailable_total": account.coverage.unavailable_total,
            "contradicted_total": account.coverage.contradicted_total,
            "invalid_total": account.coverage.invalid_total,
            "closure_residual_total": account.coverage.closure_residual_total,
            "planned_member_total": account.coverage.planned_member_total,
            "wave_total": account.coverage.wave_total,
        },
        "relation_roots": [item.relation_root for item in account.relations],
        "input_crosswalk": [
            {
                "input_ref": item.input_ref,
                "owner_kind": item.owner_kind.value,
                "owner_ref": item.owner_ref,
                "source_member_order": item.source_member_order,
            }
            for item in account.input_crosswalk
        ],
        "residuals": [
            {"reason_code": item.reason_code.value, "witness_commitment_root": item.witness_commitment_root}
            for item in account.residuals
        ],
        "event_population_root": account.event_population_root,
        "migration_population_root": account.migration_population_root,
        "committed_contribution_population_root": account.committed_contribution_population_root,
        "whole_work_programme": account.whole_work_programme.value,
        "base_origin": account.base_origin.value,
    }
    _force(account, "account_root", leaf_hash(_ACCOUNT_DOMAIN, projection))


def _recommit_relation_account_root_only(account: FinlandActualEnactedFixedDatePlanAccount) -> None:
    residuals = [
        {"reason_code": item.reason_code.value, "witness_commitment_root": item.witness_commitment_root}
        for item in account.residuals
    ]
    _force(
        account,
        "relation_account_root",
        leaf_hash(
            _RELATION_ACCOUNT_DOMAIN,
            {
                "schema": "lawvm.fi.actual_enacted_fixed_date_relation_population.v1",
                "relation_roots": [item.relation_root for item in account.relations],
                "residuals": residuals,
            },
        ),
    )
    _recommit_account_root_only(account)


def _recommit_plan_value_root_only(plan: FinlandActualEnactedFixedDatePlan) -> None:
    members = [
        {
            "member_ref": member.member_ref,
            "occurrence_id": member.occurrence_id,
            "replace_action_root": member.replace_action_root,
            "affecting_work_id": member.affecting_work_id,
            "affected_work_id": member.affected_work_id,
            "write_region": _write_region_projection(member.write_region),
            "source_member_order": member.source_member_order,
            "effective_date": member.effective_date,
        }
        for member in plan.members
    ]
    waves = [
        {"member_refs": list(wave.member_refs), "effective_dates": list(wave.effective_dates)}
        for wave in plan.waves
    ]
    _force(
        plan,
        "plan_value_root",
        leaf_hash(
            _VALUE_DOMAIN,
            {
                "schema": "lawvm.fi.actual_enacted_fixed_date_plan_value.v2",
                "profile_id": plan.profile_id,
                "profile_root": plan.profile_root,
                "policy_root": plan.policy_root,
                "members": members,
                "membership_root": plan.membership_root,
                "serialization_root": plan.serialization_root,
                "waves": waves,
                "wave_root": plan.wave_root,
            },
        ),
    )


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
    _assert_literal_roots(alternative)
    broken = copy.deepcopy(alternative)
    _force(broken, "residuals", broken.residuals[:-1])
    old_relation_roots, old_closed_root = _recommit_literal_roots(broken)
    assert old_relation_roots == tuple(item.relation_root for item in broken.relations)
    assert old_closed_root != broken.closed_input_root
    _assert_literal_roots(broken)
    with pytest.raises(
        FinlandActualEnactedFixedDatePlanVerificationInvariantError,
        match=r"\Aclosed_input\.residuals:unreadable slot receipts lack matching residual multiplicity\Z",
    ):
        _check(broken, product)


def test_product_bound_to_old_closed_subject_cannot_cross_a_coherent_alternative(
    real_case: tuple[FinlandActualEnactedFixedDateClosedInput, Produced],
) -> None:
    closed, product = real_case
    alternative = build_closed_case(closed, focal_terminal="history", positive_total=1, outer="P")
    _assert_literal_roots(alternative)
    _assert_agreement(_check(alternative, produce_finland_actual_enacted_fixed_date_plan(alternative)))
    result = _check(alternative, product)
    _assert_code(result, FinlandActualEnactedFixedDatePlanDisagreementCode.MEMBERSHIP, path="product.plan.members")


@pytest.mark.parametrize("bad_product", [None, object(), "produced", 4, True])
def test_product_species_is_exact_and_loud(real_case: tuple[FinlandActualEnactedFixedDateClosedInput, Produced], bad_product: object) -> None:
    _assert_code(
        _check_bad(real_case[0], bad_product),
        FinlandActualEnactedFixedDatePlanVerificationDisagreementCode.PRODUCT_SPECIES,
        path="product",
    )


def _assert_stale_account_root_code(
    result: FinlandActualEnactedFixedDatePlanVerificationAgreement
    | FinlandActualEnactedFixedDatePlanVerificationDisagreement,
    field: str,
    code: FinlandActualEnactedFixedDatePlanDisagreementCode,
) -> None:
    if field == "account_root":
        _assert_code(result, code, path="product.account.account_root")
    elif field == "closed_input_root":
        _assert_code(result, code, path="product.account.closed_input_root")
    elif field == "relation_account_root":
        _assert_code(result, code, path="product.account.relation_account_root")
    elif field == "event_population_root":
        _assert_code(result, code, path="product.account")
    elif field == "migration_population_root":
        _assert_code(result, code, path="product.account")
    elif field == "committed_contribution_population_root":
        _assert_code(result, code, path="product.account")
    else:
        raise AssertionError(f"unlisted account root field: {field}")


@pytest.mark.parametrize("field_code", (("account_root", FinlandActualEnactedFixedDatePlanDisagreementCode.ROOTS), ("closed_input_root", FinlandActualEnactedFixedDatePlanDisagreementCode.SUBJECT), ("relation_account_root", FinlandActualEnactedFixedDatePlanDisagreementCode.ROOTS), ("event_population_root", FinlandActualEnactedFixedDatePlanDisagreementCode.EMPTY_ARMS), ("migration_population_root", FinlandActualEnactedFixedDatePlanDisagreementCode.EMPTY_ARMS), ("committed_contribution_population_root", FinlandActualEnactedFixedDatePlanDisagreementCode.EMPTY_ARMS)))
def test_stale_account_roots_are_not_trusted(real_case: tuple[FinlandActualEnactedFixedDateClosedInput, Produced], field_code: tuple[str, FinlandActualEnactedFixedDatePlanDisagreementCode]) -> None:
    field, code = field_code
    closed, product = real_case
    forged = copy.deepcopy(product)
    _force(forged.account, field, _root("stale:" + field))
    if field != "account_root":
        _recommit_account_root_only(forged.account)
    _assert_stale_account_root_code(_check(closed, forged), field, code)


def _assert_plan_root_code(
    result: FinlandActualEnactedFixedDatePlanVerificationAgreement
    | FinlandActualEnactedFixedDatePlanVerificationDisagreement,
    field: str,
) -> None:
    if field == "membership_root":
        _assert_code(result, FinlandActualEnactedFixedDatePlanDisagreementCode.ROOTS, path="product.plan.membership_root")
    elif field == "serialization_root":
        _assert_code(result, FinlandActualEnactedFixedDatePlanDisagreementCode.ROOTS, path="product.plan.serialization_root")
    elif field == "wave_root":
        _assert_code(result, FinlandActualEnactedFixedDatePlanDisagreementCode.ROOTS, path="product.plan.wave_root")
    elif field == "plan_value_root":
        _assert_code(result, FinlandActualEnactedFixedDatePlanDisagreementCode.ROOTS, path="product.plan.plan_value_root")
    elif field == "profile_root":
        _assert_code(result, FinlandActualEnactedFixedDatePlanDisagreementCode.ROOTS, path="product.plan.profile_root")
    elif field == "policy_root":
        _assert_code(result, FinlandActualEnactedFixedDatePlanDisagreementCode.ROOTS, path="product.plan.policy_root")
    else:
        raise AssertionError(f"unlisted plan root field: {field}")


@pytest.mark.parametrize("field", ("membership_root", "serialization_root", "wave_root", "plan_value_root"))
def test_stale_value_roots_are_not_trusted(real_case: tuple[FinlandActualEnactedFixedDateClosedInput, Produced], field: str) -> None:
    closed, product = real_case
    forged = copy.deepcopy(product)
    _force(forged.plan, field, _root("stale:" + field))
    if field != "plan_value_root":
        _recommit_plan_value_root_only(forged.plan)
    _force(forged.account, "plan_value_root", forged.plan.plan_value_root)
    _recommit_account_root_only(forged.account)
    _assert_plan_root_code(_check(closed, forged), field)


def test_stale_relation_root_is_not_trusted(real_case: tuple[FinlandActualEnactedFixedDateClosedInput, Produced]) -> None:
    closed, product = real_case
    forged = copy.deepcopy(product)
    _force(forged.account.relations[0], "relation_root", _root("stale:relation"))
    _recommit_relation_account_root_only(forged.account)
    _assert_code(
        _check(closed, forged),
        FinlandActualEnactedFixedDatePlanVerificationDisagreementCode.ROOTS,
        path="product.account.relations[0].relation_root",
    )


def test_stale_closed_root_is_not_trusted(real_case: tuple[FinlandActualEnactedFixedDateClosedInput, Produced]) -> None:
    closed, product = copy.deepcopy(real_case)
    _force(closed, "closed_input_root", _root("stale:closed"))
    with pytest.raises(
        FinlandActualEnactedFixedDatePlanVerificationInvariantError,
        match=r"\Aclosed_input\.closed_input_root:closed root does not bind fields\Z",
    ):
        _check(closed, product)


def test_missing_terminal_and_duplicate_terminal_are_rejected(real_case: tuple[FinlandActualEnactedFixedDateClosedInput, Produced]) -> None:
    closed, product = real_case
    forged = copy.deepcopy(product)
    _force(forged.account, "relations", forged.account.relations[:-1])
    _recommit_account(forged.account)
    _assert_code(_check(closed, forged), FinlandActualEnactedFixedDatePlanVerificationDisagreementCode.ORDER, path="product.account.relations")
    duplicate = copy.deepcopy(product)
    _force(duplicate.account, "relations", (duplicate.account.relations[0], duplicate.account.relations[0]))
    _recommit_account(duplicate.account)
    _assert_code(_check(closed, duplicate), FinlandActualEnactedFixedDatePlanVerificationDisagreementCode.TERMINAL, path="product.account.relations[1]")


def test_extra_terminal_and_crosswalk_rows_are_rejected(real_case: tuple[FinlandActualEnactedFixedDateClosedInput, Produced]) -> None:
    closed, product = real_case
    extra_terminal = copy.deepcopy(product)
    relation = extra_terminal.account.relations[0]
    _force(extra_terminal.account, "relations", (*extra_terminal.account.relations, relation))
    _recommit_account(extra_terminal.account)
    _assert_code(_check(closed, extra_terminal), FinlandActualEnactedFixedDatePlanVerificationDisagreementCode.ORDER, path="product.account.relations")
    extra_row = copy.deepcopy(product)
    row = extra_row.account.input_crosswalk[0]
    _force(extra_row.account, "input_crosswalk", (*extra_row.account.input_crosswalk, row))
    _recommit_account(extra_row.account)
    _assert_code(_check(closed, extra_row), FinlandActualEnactedFixedDatePlanVerificationDisagreementCode.CROSSWALK, path="product.account.input_crosswalk")


@pytest.mark.parametrize("terminal_type", (ExcludedHistoryDomain, ExcludedApplicability, UnavailableFixedDateFact, ContradictedFixedDateFact, InvalidBoundaryInput))
def test_forged_nonincluded_terminal_from_each_species_is_rejected(real_case: tuple[FinlandActualEnactedFixedDateClosedInput, Produced], terminal_type: type[object]) -> None:
    closed, product = real_case
    forged = copy.deepcopy(product)
    terminal = forged.account.relations[0].terminal
    forged_terminal = terminal_type(occurrence_id=terminal.occurrence_id, replace_action_root=terminal.replace_action_root)
    _force(forged.account.relations[0], "terminal", forged_terminal)
    _recommit_relation(forged.account.relations[0])
    _recommit_account(forged.account)
    _assert_code(_check(closed, forged), FinlandActualEnactedFixedDatePlanVerificationDisagreementCode.TERMINAL, path="product.account.relations[0]")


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
    _assert_code(_check(nonincluded, forged), FinlandActualEnactedFixedDatePlanVerificationDisagreementCode.TERMINAL, path="product.account.relations[0]")


def test_policy_and_profile_roots_are_bound_to_the_closed_subject(real_case: tuple[FinlandActualEnactedFixedDateClosedInput, Produced]) -> None:
    closed, product = real_case
    for field in ("profile_root", "policy_root"):
        forged = copy.deepcopy(product)
        _force(forged.plan, field, _root("forged:" + field))
        _recommit_plan(forged.plan)
        _force(forged.account, "plan_value_root", forged.plan.plan_value_root)
        _recommit_account(forged.account)
        _assert_plan_root_code(_check(closed, forged), field)


@pytest.mark.parametrize("field", ("profile_root", "policy_root"))
def test_different_valid_plan_roots_are_rejected_without_rebinding(real_case: tuple[FinlandActualEnactedFixedDateClosedInput, Produced], field: str) -> None:
    closed, product = real_case
    forged = copy.deepcopy(product)
    _force(forged.plan, field, _root("different-valid-" + field))
    _recommit_plan_value_root_only(forged.plan)
    _force(forged.account, "plan_value_root", forged.plan.plan_value_root)
    _recommit_account_root_only(forged.account)
    _assert_plan_root_code(_check(closed, forged), field)


def test_wrong_effective_date_is_rejected_after_rehashing_value(real_case: tuple[FinlandActualEnactedFixedDateClosedInput, Produced]) -> None:
    closed, product = real_case
    forged = copy.deepcopy(product)
    member = forged.plan.members[0]
    _force(member, "effective_date", "2099-12-31")
    _recommit_plan(forged.plan)
    _force(forged.account, "plan_value_root", forged.plan.plan_value_root)
    _recommit_account(forged.account)
    _assert_code(_check(closed, forged), FinlandActualEnactedFixedDatePlanVerificationDisagreementCode.DATE, path="product.plan.members[0].effective_date")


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
    _assert_code(_check(closed, forged), FinlandActualEnactedFixedDatePlanVerificationDisagreementCode.MEMBERSHIP, path="product.plan.members[0].replace_action_root")


def test_different_closed_population_date_does_not_join_to_old_product(real_case: tuple[FinlandActualEnactedFixedDateClosedInput, Produced]) -> None:
    closed, product = real_case
    alternative = FinlandActualEnactedFixedDateClosedInput.from_phase_a(w2a_binding=closed.w2a_binding, law_wide_effective_date="2030-01-01", fact_population_root=closed.fact_population_root, population_observations=closed.population_observations, relations=closed.relations, input_crosswalk=closed.input_crosswalk, residuals=closed.residuals)
    result = _check(alternative, product)
    _assert_code(result, FinlandActualEnactedFixedDatePlanVerificationDisagreementCode.DATE, path="product.plan.members[0].effective_date")


def test_wrong_write_region_and_source_order_are_rejected(real_case: tuple[FinlandActualEnactedFixedDateClosedInput, Produced]) -> None:
    closed, product = real_case
    forged = copy.deepcopy(product)
    member = forged.plan.members[0]
    _force(member.write_region.address, "path", (("section", "forged"),))
    _recommit_plan(forged.plan)
    _force(forged.account, "plan_value_root", forged.plan.plan_value_root)
    _recommit_account(forged.account)
    _assert_code(_check(closed, forged), FinlandActualEnactedFixedDatePlanVerificationDisagreementCode.WRITE_REGION, path="product.plan.members[0].write_region")


def test_wrong_source_member_order_is_rejected_after_value_reroot(real_case: tuple[FinlandActualEnactedFixedDateClosedInput, Produced]) -> None:
    closed, product = real_case
    forged = copy.deepcopy(product)
    _force(forged.plan.members[0], "source_member_order", forged.plan.members[0].source_member_order + 9)
    _recommit_plan(forged.plan)
    _force(forged.account, "plan_value_root", forged.plan.plan_value_root)
    _recommit_account(forged.account)
    _assert_code(_check(closed, forged), FinlandActualEnactedFixedDatePlanVerificationDisagreementCode.MEMBERSHIP, path="product.plan.members[0].source_member_order")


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
    _assert_code(_check(closed, forged), FinlandActualEnactedFixedDatePlanVerificationDisagreementCode.MALFORMED_PRIMITIVE, path="product.plan.members[0].source_member_order")


def test_order_and_equal_looking_identity_are_checked(real_case: tuple[FinlandActualEnactedFixedDateClosedInput, Produced]) -> None:
    closed, product = real_case
    forged = copy.deepcopy(product)
    member = forged.plan.members[0]
    _force(member, "member_ref", _root("equal-looking-distinct-occurrence"))
    _recommit_plan(forged.plan)
    _force(forged.account, "plan_value_root", forged.plan.plan_value_root)
    _recommit_account(forged.account)
    _assert_code(_check(closed, forged), FinlandActualEnactedFixedDatePlanVerificationDisagreementCode.REFERENCES, path="product.plan.members[0].member_ref")


def test_input_subject_root_cannot_be_used_as_member_reference(real_case: tuple[FinlandActualEnactedFixedDateClosedInput, Produced]) -> None:
    closed, product = real_case
    forged = copy.deepcopy(product)
    member = forged.plan.members[0]
    _force(member, "member_ref", leaf_hash("fi.actual_enacted_fixed_date_plan.member_ref.v3", {"schema": "lawvm.fi.actual_enacted_fixed_date_member_ref.v3", "occurrence_id": member.occurrence_id, "replace_action_root": member.replace_action_root, "input_subject_root": closed.closed_input_root}))
    _recommit_plan(forged.plan)
    _force(forged.account, "plan_value_root", forged.plan.plan_value_root)
    _recommit_account(forged.account)
    _assert_code(_check(closed, forged), FinlandActualEnactedFixedDatePlanVerificationDisagreementCode.REFERENCES, path="product.plan.members[0].member_ref")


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


def _assert_empty_arm_code(
    result: FinlandActualEnactedFixedDatePlanVerificationAgreement
    | FinlandActualEnactedFixedDatePlanVerificationDisagreement,
    field: str,
) -> None:
    if field == "event_population_root":
        _assert_code(result, FinlandActualEnactedFixedDatePlanVerificationDisagreementCode.EMPTY_ARMS, path="product.account")
    elif field == "migration_population_root":
        _assert_code(result, FinlandActualEnactedFixedDatePlanVerificationDisagreementCode.EMPTY_ARMS, path="product.account")
    elif field == "committed_contribution_population_root":
        _assert_code(result, FinlandActualEnactedFixedDatePlanVerificationDisagreementCode.EMPTY_ARMS, path="product.account")
    else:
        raise AssertionError(f"unlisted empty-arm field: {field}")


@pytest.mark.parametrize(
    ("field", "domain", "schema"),
    (
        ("event_population_root", _EVENT_DOMAIN, "lawvm.fi.actual_enacted_fixed_date_events.v2"),
        ("migration_population_root", _MIGRATION_DOMAIN, "lawvm.fi.actual_enacted_fixed_date_migrations.v2"),
        ("committed_contribution_population_root", _CONTRIBUTION_DOMAIN, "lawvm.fi.actual_enacted_fixed_date_contributions.v2"),
    ),
)
def test_empty_arms_must_be_the_declared_empty_roots(
    real_case: tuple[FinlandActualEnactedFixedDateClosedInput, Produced],
    field: str,
    domain: str,
    schema: str,
) -> None:
    closed, product = real_case
    forged = copy.deepcopy(product)
    _force(forged.account, field, _count_root(domain, schema, 1))
    _recommit_account(forged.account)
    _assert_empty_arm_code(_check(closed, forged), field)


@pytest.mark.parametrize(
    ("field", "domain", "schema"),
    (
        ("event_population_root", _EVENT_DOMAIN, "lawvm.fi.actual_enacted_fixed_date_events.v2"),
        ("migration_population_root", _MIGRATION_DOMAIN, "lawvm.fi.actual_enacted_fixed_date_migrations.v2"),
        ("committed_contribution_population_root", _CONTRIBUTION_DOMAIN, "lawvm.fi.actual_enacted_fixed_date_contributions.v2"),
    ),
)
def test_nonempty_commitment_arms_are_not_accepted(
    real_case: tuple[FinlandActualEnactedFixedDateClosedInput, Produced],
    field: str,
    domain: str,
    schema: str,
) -> None:
    closed, product = real_case
    forged = copy.deepcopy(product)
    _force(forged.account, field, _count_root(domain, schema, 1))
    _recommit_account(forged.account)
    _assert_empty_arm_code(_check(closed, forged), field)


@pytest.mark.parametrize("field", ("waves", "wave_total"))
def test_waves_and_coverage_cannot_lie_about_members(
    real_case: tuple[FinlandActualEnactedFixedDateClosedInput, Produced], field: str,
) -> None:
    closed, product = real_case
    forged = copy.deepcopy(product)
    if field == "waves":
        _force(forged.plan, "waves", ())
        _recommit_plan(forged.plan)
        _force(forged.account, "plan_value_root", forged.plan.plan_value_root)
        _recommit_account(forged.account)
        _assert_code(_check(closed, forged), FinlandActualEnactedFixedDatePlanVerificationDisagreementCode.WAVES, path="product.plan.waves")
    else:
        _force(forged.account.coverage, "wave_total", forged.account.coverage.wave_total + 1)
        _recommit_account(forged.account)
        _assert_code(_check(closed, forged), FinlandActualEnactedFixedDatePlanVerificationDisagreementCode.COVERAGE, path="product.account.coverage.wave_total")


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
    _assert_code(_check(empty, forged), FinlandActualEnactedFixedDatePlanVerificationDisagreementCode.WAVES, path="product.plan.waves")


def _assert_coverage_code(
    result: FinlandActualEnactedFixedDatePlanVerificationAgreement
    | FinlandActualEnactedFixedDatePlanVerificationDisagreement,
    field: str,
) -> None:
    if field == "w2a_input_member_total":
        _assert_code(result, FinlandActualEnactedFixedDatePlanVerificationDisagreementCode.COVERAGE, path="product.account.coverage.w2a_input_member_total")
    elif field == "w2a_positive_total":
        _assert_code(result, FinlandActualEnactedFixedDatePlanVerificationDisagreementCode.COVERAGE, path="product.account.coverage.w2a_positive_total")
    elif field == "w2a_non_positive_total":
        _assert_code(result, FinlandActualEnactedFixedDatePlanVerificationDisagreementCode.COVERAGE, path="product.account.coverage.w2a_non_positive_total")
    elif field == "w2a_upstream_residual_total":
        _assert_code(result, FinlandActualEnactedFixedDatePlanVerificationDisagreementCode.COVERAGE, path="product.account.coverage.w2a_upstream_residual_total")
    elif field == "included_total":
        _assert_code(result, FinlandActualEnactedFixedDatePlanVerificationDisagreementCode.COVERAGE, path="product.account.coverage.included_total")
    elif field == "history_excluded_total":
        _assert_code(result, FinlandActualEnactedFixedDatePlanVerificationDisagreementCode.COVERAGE, path="product.account.coverage.history_excluded_total")
    elif field == "applicability_excluded_total":
        _assert_code(result, FinlandActualEnactedFixedDatePlanVerificationDisagreementCode.COVERAGE, path="product.account.coverage.applicability_excluded_total")
    elif field == "unavailable_total":
        _assert_code(result, FinlandActualEnactedFixedDatePlanVerificationDisagreementCode.COVERAGE, path="product.account.coverage.unavailable_total")
    elif field == "contradicted_total":
        _assert_code(result, FinlandActualEnactedFixedDatePlanVerificationDisagreementCode.COVERAGE, path="product.account.coverage.contradicted_total")
    elif field == "invalid_total":
        _assert_code(result, FinlandActualEnactedFixedDatePlanVerificationDisagreementCode.COVERAGE, path="product.account.coverage.invalid_total")
    elif field == "closure_residual_total":
        _assert_code(result, FinlandActualEnactedFixedDatePlanVerificationDisagreementCode.COVERAGE, path="product.account.coverage.closure_residual_total")
    elif field == "planned_member_total":
        _assert_code(result, FinlandActualEnactedFixedDatePlanVerificationDisagreementCode.COVERAGE, path="product.account.coverage.planned_member_total")
    elif field == "wave_total":
        _assert_code(result, FinlandActualEnactedFixedDatePlanVerificationDisagreementCode.COVERAGE, path="product.account.coverage.wave_total")
    else:
        raise AssertionError(f"unlisted coverage field: {field}")


_COVERAGE_FIELDS = (
    "w2a_input_member_total",
    "w2a_positive_total",
    "w2a_non_positive_total",
    "w2a_upstream_residual_total",
    "included_total",
    "history_excluded_total",
    "applicability_excluded_total",
    "unavailable_total",
    "contradicted_total",
    "invalid_total",
    "closure_residual_total",
    "planned_member_total",
    "wave_total",
)


@pytest.mark.parametrize("field", _COVERAGE_FIELDS)
def test_coverage_census_is_independent_of_the_supplied_counter(
    real_case: tuple[FinlandActualEnactedFixedDateClosedInput, Produced], field: str,
) -> None:
    closed, product = real_case
    forged = copy.deepcopy(product)
    _force(forged.account.coverage, field, getattr(forged.account.coverage, field) + 1)
    _recommit_account(forged.account)
    _assert_coverage_code(_check(closed, forged), field)


def _remove_product_coverage_equality(field: str) -> tuple[object, object]:
    original = checker_owner._check_product_account
    removed: list[ast.Expr] = []

    class RemoveOneCoverageEquality(ast.NodeTransformer):
        def visit_Expr(self, node: ast.Expr) -> ast.AST | None:
            value = node.value
            if (
                isinstance(value, ast.Call)
                and isinstance(value.func, ast.Name)
                and value.func.id == "_equal"
                and value.args
                and isinstance(value.args[0], ast.Attribute)
                and isinstance(value.args[0].value, ast.Name)
                and value.args[0].value.id == "actual_coverage"
                and value.args[0].attr == field
            ):
                removed.append(node)
                return None
            return self.generic_visit(node)

    tree = RemoveOneCoverageEquality().visit(ast.parse(inspect.getsource(original)))
    ast.fix_missing_locations(tree)
    assert len(removed) == 1
    namespace = dict(vars(checker_owner))
    exec(compile(tree, f"<remove coverage {field}>", "exec"), namespace)
    return original, namespace["_check_product_account"]


@pytest.mark.parametrize(
    "field", ("included_total", "planned_member_total", "w2a_positive_total", "wave_total")
)
def test_each_coverage_counter_guard_is_live(
    real_case: tuple[FinlandActualEnactedFixedDateClosedInput, Produced],
    monkeypatch: pytest.MonkeyPatch,
    field: str,
) -> None:
    original, replacement = _remove_product_coverage_equality(field)
    monkeypatch.setattr(checker_owner, "_check_product_account", replacement)
    with pytest.raises(AssertionError):
        test_coverage_census_is_independent_of_the_supplied_counter(real_case, field)
    monkeypatch.setattr(checker_owner, "_check_product_account", original)
    test_coverage_census_is_independent_of_the_supplied_counter(real_case, field)


def _assert_code_path_ratchet(tree: ast.AST) -> None:
    for node in ast.walk(tree):
        if not (
            isinstance(node, ast.Call)
            and isinstance(node.func, ast.Name)
            and node.func.id == "_assert_code"
        ):
            continue
        path = next((keyword.value for keyword in node.keywords if keyword.arg == "path"), None)
        assert isinstance(path, ast.Constant)
        assert type(path.value) is str
        assert path.value


def test_assert_code_path_ratchet_requires_nonempty_literal_paths() -> None:
    source = inspect.getsource(sys.modules[__name__])
    _assert_code_path_ratchet(ast.parse(source))


@pytest.mark.parametrize("source", (
    "_assert_code(result, code)",
    "_assert_code(result, code, path='')",
    "_assert_code(result, code, path=result.path)",
))
def test_assert_code_path_ratchet_rejects_missing_path_probe(source: str) -> None:
    probe = ast.parse(source)
    with pytest.raises(AssertionError):
        _assert_code_path_ratchet(probe)


def test_crosswalk_order_and_owner_pair_are_not_repaired_by_sorting(real_case: tuple[FinlandActualEnactedFixedDateClosedInput, Produced]) -> None:
    closed, product = real_case
    if not product.account.input_crosswalk:
        pytest.skip("the public fixture has no crosswalk rows")
    forged = copy.deepcopy(product)
    row = forged.account.input_crosswalk[0]
    _force(row, "source_member_order", (row.source_member_order or 0) + 9)
    _recommit_account(forged.account)
    _assert_code(
        _check(closed, forged),
        FinlandActualEnactedFixedDatePlanVerificationDisagreementCode.CROSSWALK,
        path="product.account.input_crosswalk",
    )


def test_outer_result_reason_is_not_caller_selected(real_case: tuple[FinlandActualEnactedFixedDateClosedInput, Produced]) -> None:
    closed, product = real_case
    forged = copy.deepcopy(product)
    _force(forged.account, "result_reason", FinlandActualEnactedFixedDatePlanResultReason.CLOSED_INPUT_UNAVAILABLE)
    _recommit_account(forged.account)
    _assert_code(
        _check(closed, forged),
        FinlandActualEnactedFixedDatePlanVerificationDisagreementCode.OUTER,
        path="product.account.result_reason",
    )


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
    _assert_code(
        _check(closed, forged),
        FinlandActualEnactedFixedDatePlanVerificationDisagreementCode.MALFORMED_PRIMITIVE,
        path="product.account.coverage.included_total",
    )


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
    if field == "profile_root":
        _assert_code(_check(closed, forged), FinlandActualEnactedFixedDatePlanVerificationDisagreementCode.MALFORMED_PRIMITIVE, path="product.plan.profile_root")
    else:
        _assert_code(_check(closed, forged), FinlandActualEnactedFixedDatePlanVerificationDisagreementCode.MALFORMED_PRIMITIVE, path="product.plan.policy_root")


def test_different_valid_profile_id_is_subject_bound(real_case: tuple[FinlandActualEnactedFixedDateClosedInput, Produced]) -> None:
    closed, product = real_case
    forged = copy.deepcopy(product)
    _force(forged.plan, "profile_id", "lawvm.fi.actual_enacted_fixed_date_plan.attacker.v1")
    _recommit_plan(forged.plan)
    _force(forged.account, "plan_value_root", forged.plan.plan_value_root)
    _recommit_account(forged.account)
    _assert_code(_check(closed, forged), FinlandActualEnactedFixedDatePlanVerificationDisagreementCode.SUBJECT, path="product.plan.profile_id")


def test_different_valid_producer_id_is_subject_bound(real_case: tuple[FinlandActualEnactedFixedDateClosedInput, Produced]) -> None:
    closed, product = real_case
    forged = copy.deepcopy(product)
    _force(forged.account, "producer_id", "lawvm.finland.actual_enacted_fixed_date_plan.attacker.v2")
    _recommit_account(forged.account)
    _assert_code(_check(closed, forged), FinlandActualEnactedFixedDatePlanVerificationDisagreementCode.SUBJECT, path="product.account.producer_id")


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
    if field == "member_refs":
        _assert_code(_check(closed, forged), FinlandActualEnactedFixedDatePlanVerificationDisagreementCode.MALFORMED_PRIMITIVE, path="product.plan.waves[0].member_refs[0]")
    else:
        _assert_code(_check(closed, forged), FinlandActualEnactedFixedDatePlanVerificationDisagreementCode.MALFORMED_PRIMITIVE, path="product.plan.waves[0].effective_dates[0]")


def test_equal_valued_subclass_account_plan_root_is_not_admitted(real_case: tuple[FinlandActualEnactedFixedDateClosedInput, Produced]) -> None:
    closed, product = real_case
    forged = copy.deepcopy(product)
    _force(forged.account, "plan_value_root", _EqualText(forged.account.plan_value_root))
    _recommit_account_root_only(forged.account)
    _assert_code(_check(closed, forged), FinlandActualEnactedFixedDatePlanVerificationDisagreementCode.MALFORMED_PRIMITIVE, path="product.account.plan_value_root")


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
    _assert_code(_check(residual_case, forged), FinlandActualEnactedFixedDatePlanVerificationDisagreementCode.CROSSWALK, path="product.account.residuals[0]")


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
    _assert_code(_check(closed, forged), FinlandActualEnactedFixedDatePlanVerificationDisagreementCode.OBSERVATIONS, path="product.account.relations[0].observations[0]")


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
    before_plan_root = plan.plan_value_root
    before_account_root = product.account.account_root
    _recommit_plan(hostile)
    assert hostile.plan_value_root == before_plan_root
    forged = copy.deepcopy(product)
    _force(forged, "plan", hostile)
    _force(forged.account, "plan_value_root", hostile.plan_value_root)
    _recommit_account_root_only(forged.account)
    assert forged.account.account_root == before_account_root
    _assert_code(_check(closed, forged), FinlandActualEnactedFixedDatePlanVerificationDisagreementCode.PRODUCT_SPECIES, path="product.plan")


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
    before_account_root = account.account_root
    _recommit_account(hostile)
    assert hostile.account_root == before_account_root
    forged = copy.deepcopy(product)
    _force(forged, "account", hostile)
    _assert_code(_check(closed, forged), FinlandActualEnactedFixedDatePlanVerificationDisagreementCode.PRODUCT_SPECIES, path="product.account")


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
    before_plan_root = product.plan.plan_value_root
    before_account_root = product.account.account_root
    forged = copy.deepcopy(product)
    _force(forged.plan, "members", (hostile, *forged.plan.members[1:]))
    _recommit_plan(forged.plan)
    assert forged.plan.plan_value_root == before_plan_root
    _force(forged.account, "plan_value_root", forged.plan.plan_value_root)
    _recommit_account_root_only(forged.account)
    assert forged.account.account_root == before_account_root
    _assert_code(_check(closed, forged), FinlandActualEnactedFixedDatePlanVerificationDisagreementCode.PRODUCT_SPECIES, path="product.plan.members[0]")


@pytest.mark.parametrize("field", ("closure_producer_id", "profile_root", "policy_root", "event_population_root", "migration_population_root", "committed_contribution_population_root"))
def test_closed_derived_fields_require_exact_plain_strings(real_case: tuple[FinlandActualEnactedFixedDateClosedInput, Produced], field: str) -> None:
    closed, product = copy.deepcopy(real_case)
    _force(closed, field, _EqualText(getattr(closed, field)))
    _recommit_literal_roots(closed)
    _assert_literal_roots(closed)
    if field == "closure_producer_id":
        expected = r"closed_input\.closure_producer_id:expected bounded nonblank text"
    else:
        expected = rf"closed_input\.{field}:expected lowercase sha256 digest"
    with pytest.raises(FinlandActualEnactedFixedDatePlanVerificationInvariantError, match=rf"\A{expected}\Z"):
        _check(closed, product)


@pytest.mark.parametrize("field", ("closed_input_root", "account_root", "plan_value_root"))
def test_checked_wrapper_cannot_bind_one_swapped_agreement_root(
    real_case: tuple[FinlandActualEnactedFixedDateClosedInput, Produced], field: str,
) -> None:
    closed, product = real_case
    agreement = _agreement_only(_check(closed, product))
    if field == "closed_input_root":
        swapped = replace(agreement, closed_input_root=agreement.account_root)
    elif field == "account_root":
        swapped = replace(agreement, account_root=agreement.closed_input_root)
    else:
        swapped = replace(agreement, plan_value_root=agreement.account_root)
    message = (
        "checked report plan root does not match its result"
        if field == "plan_value_root" else "checked report subject does not match its agreement"
    )
    with pytest.raises(ValueError, match=rf"\A{message}\Z"):
        FinlandCheckedActualEnactedFixedDatePlan(closed_input=closed, product=product, agreement=swapped)


@pytest.mark.parametrize("field", ("checker_id", "boundary"))
def test_checked_wrapper_cannot_bind_one_swapped_checker_scalar(
    real_case: tuple[FinlandActualEnactedFixedDateClosedInput, Produced], field: str,
) -> None:
    closed, product = real_case
    agreement = _agreement_only(_check(closed, product))
    swapped = replace(agreement, **{field: "different-checker"})
    with pytest.raises(ValueError, match=r"\Achecked report subject does not match its agreement\Z"):
        FinlandCheckedActualEnactedFixedDatePlan(closed_input=closed, product=product, agreement=swapped)


def test_checked_wrapper_accepts_coherent_agreement(real_case: tuple[FinlandActualEnactedFixedDateClosedInput, Produced]) -> None:
    closed, product = real_case
    agreement = _agreement_only(_check(closed, product))
    wrapper = FinlandCheckedActualEnactedFixedDatePlan(closed_input=closed, product=product, agreement=agreement)
    assert wrapper.agreement == agreement


def test_checked_wrapper_has_one_verification_owner(
    real_case: tuple[FinlandActualEnactedFixedDateClosedInput, Produced],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    closed, product = real_case
    original = checker_owner.verify_finland_actual_enacted_fixed_date_plan
    calls = 0

    def counted(
        *, closed_input: FinlandActualEnactedFixedDateClosedInput,
        product: FinlandActualEnactedFixedDatePlanResult,
    ) -> FinlandActualEnactedFixedDatePlanVerificationAgreement | FinlandActualEnactedFixedDatePlanVerificationDisagreement:
        nonlocal calls
        calls += 1
        return original(closed_input=closed_input, product=product)

    monkeypatch.setattr(checker_owner, "verify_finland_actual_enacted_fixed_date_plan", counted)
    agreement = _agreement_only(checker_owner.verify_finland_actual_enacted_fixed_date_plan(closed_input=closed, product=product))
    wrapper = FinlandCheckedActualEnactedFixedDatePlan(
        closed_input=closed, product=product, agreement=agreement,
    )
    assert wrapper.agreement == agreement
    assert calls == 1


def test_verification_count_assertion_detects_repeated_checker_call(
    real_case: tuple[FinlandActualEnactedFixedDateClosedInput, Produced],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    original = FinlandCheckedActualEnactedFixedDatePlan.__post_init__

    def repeated(report: FinlandCheckedActualEnactedFixedDatePlan) -> None:
        checker_owner.verify_finland_actual_enacted_fixed_date_plan(
            closed_input=report.closed_input, product=report.product,
        )
        original(report)

    with monkeypatch.context() as changed:
        changed.setattr(FinlandCheckedActualEnactedFixedDatePlan, "__post_init__", repeated)
        with pytest.raises(AssertionError):
            test_checked_wrapper_has_one_verification_owner(real_case, changed)
    test_checked_wrapper_has_one_verification_owner(real_case, monkeypatch)


@pytest.mark.parametrize("focal,outer", (("unavailable", "U"), ("contradicted", "C")))
def test_checked_wrapper_binds_nonproduced_agreement(
    real_case: tuple[FinlandActualEnactedFixedDateClosedInput, Produced],
    focal: str, outer: str,
) -> None:
    closed = build_closed_case(real_case[0], focal_terminal=focal, positive_total=1, outer=outer)
    product = produce_finland_actual_enacted_fixed_date_plan(closed)
    agreement = _agreement_only(_check(closed, product))
    wrapper = FinlandCheckedActualEnactedFixedDatePlan(closed_input=closed, product=product, agreement=agreement)
    assert wrapper.agreement.plan_value_root is None


@pytest.mark.parametrize("path", (
    ("closed_input", "closed_input_root"),
    ("product", "account", "closed_input_root"),
    ("product", "account", "account_root"),
    ("product", "account", "plan_value_root"),
    ("product", "plan", "plan_value_root"),
))
def test_checked_wrapper_admits_counterpart_roots_before_equality(
    real_case: tuple[FinlandActualEnactedFixedDateClosedInput, Produced], path: tuple[str, ...],
) -> None:
    closed, product = copy.deepcopy(real_case)
    agreement = _agreement_only(_check(closed, product))
    root_owner = closed if path[0] == "closed_input" else product
    field_owner = _fixture_field(root_owner, path[1:-1])
    value = getattr(field_owner, path[-1])
    _force(field_owner, path[-1], _EqualText(value))
    with pytest.raises(ValueError) as failure:
        FinlandCheckedActualEnactedFixedDatePlan(closed_input=closed, product=product, agreement=agreement)
    assert str(failure.value) == f"malformed_primitive:checked_report.{'.'.join(path)}:expected lowercase sha256 digest"


def test_wrong_enum_species_and_malformed_primitives_are_rejected(real_case: tuple[FinlandActualEnactedFixedDateClosedInput, Produced]) -> None:
    closed, product = copy.deepcopy(real_case)
    forged = copy.deepcopy(product)
    _force(forged.account, "whole_work_programme", _WrongStatus.NOT_COMPUTED)
    _recommit_account(forged.account)
    _assert_code(_check(closed, forged), FinlandActualEnactedFixedDatePlanVerificationDisagreementCode.EMPTY_ARMS, path="product.account")
    malformed = copy.deepcopy(product)
    _force(malformed.plan.members[0], "effective_date", "not-a-date")
    _recommit_plan(malformed.plan)
    _force(malformed.account, "plan_value_root", malformed.plan.plan_value_root)
    _recommit_account(malformed.account)
    _assert_code(_check(closed, malformed), FinlandActualEnactedFixedDatePlanVerificationDisagreementCode.MALFORMED_PRIMITIVE, path="product.plan.members[0].effective_date")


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
    _assert_code(_check(closed, forged), FinlandActualEnactedFixedDatePlanVerificationDisagreementCode.OBSERVATIONS, path="product.account.relations[0].observations[0]")
    corrupted_closed = copy.deepcopy(closed)
    closed_observation = corrupted_closed.relations[0].observations[0]
    _force(closed_observation, "reason_code", counterfeit)
    old_relation_roots, old_closed_root = _recommit_literal_roots(corrupted_closed)
    assert old_relation_roots == tuple(item.relation_root for item in corrupted_closed.relations)
    assert old_closed_root == corrupted_closed.closed_input_root
    _assert_literal_roots(corrupted_closed)
    with pytest.raises(
        FinlandActualEnactedFixedDatePlanVerificationInvariantError,
        match=r"\Aclosed_input\.relations\[0\]\.observations\[0\]:unknown enum member\Z",
    ):
        _check(corrupted_closed, product)


def test_deepcopy_is_valid_and_alias_identity_is_irrelevant(real_case: tuple[FinlandActualEnactedFixedDateClosedInput, Produced]) -> None:
    closed, product = real_case
    _assert_agreement(_check(copy.deepcopy(closed), copy.deepcopy(product)))
    alias = copy.deepcopy(product)
    _force(alias.account, "producer_id", "different-but-equal-semantics")
    _recommit_account(alias.account)
    _assert_code(_check(closed, alias), FinlandActualEnactedFixedDatePlanVerificationDisagreementCode.SUBJECT, path="product.account.producer_id")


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
    with pytest.raises(
        FinlandActualEnactedFixedDatePlanVerificationInvariantError,
        match=r"\Aclosed_input\.closed_input_root:closed root does not bind fields\Z",
    ):
        _check(closed, product)


@pytest.mark.parametrize(
    ("diagnostic", "case"),
    (
        ("unreadable slot receipts lack matching residual multiplicity", "receipts"),
        ("closed root does not bind fields", "closed_root"),
    ),
)
def test_closed_validation_rejection_guards_are_live(
    real_case: tuple[FinlandActualEnactedFixedDateClosedInput, Produced],
    monkeypatch: pytest.MonkeyPatch,
    diagnostic: str,
    case: str,
) -> None:
    original = checker_owner._validate_closed
    removed = []

    class RemoveClosedRejection(ast.NodeTransformer):
        def visit_If(self, node):
            if any(
                isinstance(item, ast.Constant) and item.value == diagnostic
                for item in ast.walk(node)
            ):
                removed.append(node)
                return None
            return self.generic_visit(node)

    tree = RemoveClosedRejection().visit(ast.parse(inspect.getsource(original)))
    ast.fix_missing_locations(tree)
    assert len(removed) == 1
    namespace = dict(vars(checker_owner))
    exec(compile(tree, "<closed guard probe>", "exec"), namespace)
    monkeypatch.setattr(checker_owner, "_validate_closed", namespace["_validate_closed"])
    try:
        with pytest.raises((AssertionError, pytest.fail.Exception)):
            if case == "receipts":
                test_all_crosswalk_owner_kinds_and_unreadable_receipts_are_conserved(real_case)
            else:
                test_stale_closed_root_is_not_trusted(real_case)
    finally:
        monkeypatch.setattr(checker_owner, "_validate_closed", original)
    if case == "receipts":
        test_all_crosswalk_owner_kinds_and_unreadable_receipts_are_conserved(real_case)
    else:
        test_stale_closed_root_is_not_trusted(real_case)


@pytest.mark.parametrize(
    ("guard", "field"),
    (("_root", "profile_root"), ("_text", "closure_producer_id")),
)
def test_closed_derived_field_admission_guards_are_live(
    real_case: tuple[FinlandActualEnactedFixedDateClosedInput, Produced],
    monkeypatch: pytest.MonkeyPatch,
    guard: str,
    field: str,
) -> None:
    original = checker_owner._root if guard == "_root" else checker_owner._text

    def disabled(value: object, *_args: object, **_kwargs: object) -> object:
        return value

    monkeypatch.setattr(checker_owner, guard, disabled)
    try:
        with pytest.raises((AssertionError, pytest.fail.Exception)):
            test_closed_derived_fields_require_exact_plain_strings(real_case, field)
    finally:
        monkeypatch.setattr(checker_owner, guard, original)
    test_closed_derived_fields_require_exact_plain_strings(real_case, field)


def test_unknown_enum_member_admission_guard_is_live(
    real_case: tuple[FinlandActualEnactedFixedDateClosedInput, Produced],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    original = checker_owner._observation
    removed = []

    class RemoveUnknownMemberRejection(ast.NodeTransformer):
        def visit_If(self, node):
            if any(
                isinstance(item, ast.Constant) and item.value == "unknown enum member"
                for item in ast.walk(node)
            ):
                removed.append(node)
                return None
            return self.generic_visit(node)

    tree = RemoveUnknownMemberRejection().visit(ast.parse(inspect.getsource(original)))
    ast.fix_missing_locations(tree)
    assert len(removed) == 1
    namespace = dict(vars(checker_owner))
    exec(compile(tree, "<enum guard probe>", "exec"), namespace)
    monkeypatch.setattr(checker_owner, "_observation", namespace["_observation"])
    try:
        with pytest.raises((AssertionError, pytest.fail.Exception)):
            test_counterfeit_reason_member_with_known_wire_value_is_not_admitted(real_case)
    finally:
        monkeypatch.setattr(checker_owner, "_observation", original)
    test_counterfeit_reason_member_with_known_wire_value_is_not_admitted(real_case)


@pytest.mark.parametrize("error_type", (AssertionError, AttributeError, TypeError))
def test_unexpected_checker_failure_is_not_swallowed(real_case: tuple[FinlandActualEnactedFixedDateClosedInput, Produced], monkeypatch: pytest.MonkeyPatch, error_type: type[Exception]) -> None:
    closed, product = real_case

    def explode(_domain: str, _value: object) -> str:
        raise error_type("unexpected checker failure")

    monkeypatch.setattr(checker_owner, "leaf_hash", explode)
    with pytest.raises(error_type, match=r"\Aunexpected checker failure\Z"):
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
    _assert_code(_check(closed, forged), FinlandActualEnactedFixedDatePlanVerificationDisagreementCode.TERMINAL, path="product.account.relations[0]")


def test_hash_seed_determinism(real_case: tuple[FinlandActualEnactedFixedDateClosedInput, Produced]) -> None:
    del real_case
    code = """from tests.test_fi_actual_enacted_fixed_date_plan_verification_adversarial import _base, _recommit_account_root_only
from lawvm.finland.actual_enacted_fixed_date_plan import produce_finland_actual_enacted_fixed_date_plan
from lawvm.finland.actual_enacted_fixed_date_plan_verification import verify_finland_actual_enacted_fixed_date_plan
from lawvm.finland.actual_enacted_fixed_date_plan_verification import FinlandActualEnactedFixedDatePlanVerificationAgreement, FinlandActualEnactedFixedDatePlanVerificationDisagreement, FinlandActualEnactedFixedDatePlanDisagreementCode
c,p=_base(); r=verify_finland_actual_enacted_fixed_date_plan(closed_input=c, product=p)
object.__setattr__(p.account, 'event_population_root', 'sha256:' + 'f' * 64)
_recommit_account_root_only(p.account)
bad=verify_finland_actual_enacted_fixed_date_plan(closed_input=c, product=p)
assert type(r) is FinlandActualEnactedFixedDatePlanVerificationAgreement
assert type(bad) is FinlandActualEnactedFixedDatePlanVerificationDisagreement
assert bad.code is FinlandActualEnactedFixedDatePlanDisagreementCode.EMPTY_ARMS
assert bad.path == 'product.account'
print(r.account_root, bad.code)
"""
    outputs: list[str] = []
    for seed in ("1", "2", "3"):
        env = dict(os.environ, PYTHONHASHSEED=seed)
        run = subprocess.run([sys.executable, "-c", code], check=True, capture_output=True, text=True, env=env)
        outputs.append(run.stdout)
    assert outputs[0] == outputs[1] == outputs[2]


@dataclasses.dataclass(frozen=True, slots=True)
class _AdmissionMutation:
    apply: Callable[[object], None]
    path: str
    detail: str
    code: FinlandActualEnactedFixedDatePlanDisagreementCode
    encodable: bool = False


# This test-only adapter selects fixture fields for hostile slot mutations.
# Its dynamic values enter a production carrier only at the explicit mutation.
def _fixture_field(owner: object, path: tuple[str | int, ...]) -> object:
    for part in path:
        if type(part) is int:
            owner = owner[part]  # ty: ignore[not-subscriptable]
        else:
            assert type(part) is str
            owner = getattr(owner, part)
    return owner


def _field_mutation(path: tuple[str | int, ...], value: object) -> Callable[[object], None]:
    def mutate(owner: object) -> None:
        field = path[-1]
        assert type(field) is str
        _force(_fixture_field(owner, path[:-1]), field, copy.deepcopy(value))
    return mutate


def test_positive_owner_is_admitted_before_crosswalk_sort(
    real_case: tuple[FinlandActualEnactedFixedDateClosedInput, Produced],
) -> None:
    closed, _ = real_case
    first, second = closed.relations
    first_terminal = _included_terminal(first)
    second_terminal = replace(
        _included_terminal(second),
        occurrence_id=first_terminal.occurrence_id,
        source_member_order=first_terminal.source_member_order,
    )
    tied_relation = FinlandActualEnactedFixedDateOccurrenceRelation.from_phase_a(
        terminal=second_terminal, observations=second.observations,
    )
    tied_rows = tuple(
        replace(row, input_ref=first_terminal.occurrence_id, source_member_order=first_terminal.source_member_order)
        if row.owner_ref == second_terminal.replace_action_root else row
        for row in closed.input_crosswalk
    )
    tied = FinlandActualEnactedFixedDateClosedInput.from_phase_a(
        w2a_binding=closed.w2a_binding,
        law_wide_effective_date=closed.law_wide_effective_date,
        fact_population_root=closed.fact_population_root,
        population_observations=closed.population_observations,
        relations=(first, tied_relation),
        input_crosswalk=tied_rows,
        residuals=closed.residuals,
    )
    _assert_literal_roots(tied)
    product = produce_finland_actual_enacted_fixed_date_plan(tied)
    _assert_agreement(_check(tied, product))
    bad = copy.deepcopy(tied)
    positive_row = bad.input_crosswalk[1]
    object.__setattr__(positive_row, "owner_ref", None)
    # The literal closed encoder requires a positive-owner join; this shape
    # has no such preimage. Require the admission diagnostic before sorting.
    with pytest.raises(
        FinlandActualEnactedFixedDatePlanVerificationInvariantError,
        match=r"\Aclosed_input\.input_crosswalk\[1\]:positive row lacks action identity\Z",
    ):
        verify_finland_actual_enacted_fixed_date_plan(closed_input=bad, product=product)
    _assert_agreement(_check(closed, produce_finland_actual_enacted_fixed_date_plan(closed)))


def test_equal_order_and_input_reference_with_distinct_actions_agrees(
    real_case: tuple[FinlandActualEnactedFixedDateClosedInput, Produced],
) -> None:
    closed, _ = real_case
    first, second = closed.relations
    first_terminal = _included_terminal(first)
    second_terminal = replace(
        _included_terminal(second),
        occurrence_id=first_terminal.occurrence_id,
        source_member_order=first_terminal.source_member_order,
    )
    assert first_terminal.replace_action_root != second_terminal.replace_action_root
    relation = FinlandActualEnactedFixedDateOccurrenceRelation.from_phase_a(
        terminal=second_terminal, observations=second.observations,
    )
    rows = tuple(
        replace(row, input_ref=first_terminal.occurrence_id, source_member_order=first_terminal.source_member_order)
        if row.owner_ref == second_terminal.replace_action_root else row
        for row in closed.input_crosswalk
    )
    tied = FinlandActualEnactedFixedDateClosedInput.from_phase_a(
        w2a_binding=closed.w2a_binding, law_wide_effective_date=closed.law_wide_effective_date,
        fact_population_root=closed.fact_population_root, population_observations=closed.population_observations,
        relations=(first, relation), input_crosswalk=rows, residuals=closed.residuals,
    )
    _assert_literal_roots(tied)
    product = produce_finland_actual_enacted_fixed_date_plan(tied)
    assert type(product) is Produced
    assert len(product.plan.members) == 2
    assert len({member.member_ref for member in product.plan.members}) == 2
    _assert_agreement(_check(tied, product))


def test_closed_field_admission_precedes_sorting_and_projection(
    real_case: tuple[FinlandActualEnactedFixedDateClosedInput, Produced],
) -> None:
    closed, product = real_case
    primitive = FinlandActualEnactedFixedDatePlanDisagreementCode.MALFORMED_PRIMITIVE
    cases = (
        _AdmissionMutation(_field_mutation(("input_crosswalk", 0, "source_member_order"), "1"), "closed_input.input_crosswalk[0].source_member_order", "expected nonnegative integer", primitive, True),
        _AdmissionMutation(_field_mutation(("input_crosswalk", 0, "input_ref"), []), "closed_input.input_crosswalk[0].input_ref", "expected lowercase sha256 digest", primitive),
        _AdmissionMutation(_field_mutation(("input_crosswalk", 0, "owner_ref"), []), "closed_input.input_crosswalk[0].owner_ref", "expected lowercase sha256 digest", primitive),
        _AdmissionMutation(_field_mutation(("input_crosswalk",), list(closed.input_crosswalk)), "closed_input.input_crosswalk", "expected exact tuple", primitive, True),
        _AdmissionMutation(_field_mutation(("relations",), list(closed.relations)), "closed_input.relations", "expected exact tuple", primitive, True),
        _AdmissionMutation(_field_mutation(("population_observations",), list(closed.population_observations)), "closed_input.population_observations", "expected exact tuple", primitive, True),
        _AdmissionMutation(_field_mutation(("input_crosswalk", 0, "source_member_order"), 10**5000), "closed_input.input_crosswalk[0].source_member_order", "value is not canonical JSON", primitive),
        _AdmissionMutation(_field_mutation(("relations", 0, "terminal", "affecting_work_id"), "work-\ud800"), "closed_input.relations[0].terminal.affecting_work_id", "value is not canonical JSON", primitive),
        _AdmissionMutation(_field_mutation(("relations", 0, "terminal", "write_region", "address", "path"), (("section", "12\ud800"),)), "closed_input.relations[0].terminal.write_region.address.path[0][1]", "value is not canonical JSON", primitive),
    )
    _assert_literal_roots(closed)
    # Deterministically exercise the active encoder limit, then restore it.
    before = sys.get_int_max_str_digits()
    sys.set_int_max_str_digits(4300)
    try:
        for case in cases:
            forged = copy.deepcopy(closed)
            case.apply(forged)
            if case.encodable:
                _recommit_literal_roots(forged)
                _assert_literal_roots(forged)
            with pytest.raises(FinlandActualEnactedFixedDatePlanVerificationInvariantError) as failure:
                _check(forged, product)
            assert str(failure.value) == f"{case.path}:{case.detail}"
    finally:
        sys.set_int_max_str_digits(before)


def _assert_product_admission_code(
    result: FinlandActualEnactedFixedDatePlanVerificationAgreement
    | FinlandActualEnactedFixedDatePlanVerificationDisagreement,
    case: _AdmissionMutation,
) -> None:
    if case.path == "product.plan.members":
        _assert_code(result, case.code, path="product.plan.members")
    elif case.path == "product.plan.waves":
        _assert_code(result, case.code, path="product.plan.waves")
    elif case.path == "product.plan.waves[0].member_refs":
        _assert_code(result, case.code, path="product.plan.waves[0].member_refs")
    elif case.path == "product.account.relations":
        _assert_code(result, case.code, path="product.account.relations")
    elif case.path == "product.account.input_crosswalk[0]":
        _assert_code(result, case.code, path="product.account.input_crosswalk[0]")
    elif case.path == "product.plan.members[0].source_member_order":
        _assert_code(result, case.code, path="product.plan.members[0].source_member_order")
    elif case.path == "product.plan.members[0].affecting_work_id":
        _assert_code(result, case.code, path="product.plan.members[0].affecting_work_id")
    else:
        raise AssertionError(f"unlisted product admission path: {case.path}")


def test_product_field_admission_precedes_comparison(
    real_case: tuple[FinlandActualEnactedFixedDateClosedInput, Produced],
) -> None:
    closed, product = real_case
    primitive = FinlandActualEnactedFixedDatePlanDisagreementCode.MALFORMED_PRIMITIVE
    species = FinlandActualEnactedFixedDatePlanDisagreementCode.PRODUCT_SPECIES
    cases = (
        _AdmissionMutation(_field_mutation(("plan", "members"), list(product.plan.members)), "product.plan.members", "expected exact tuple", species, True),
        _AdmissionMutation(_field_mutation(("plan", "waves"), list(product.plan.waves)), "product.plan.waves", "expected exact tuple", species, True),
        _AdmissionMutation(_field_mutation(("plan", "waves", 0, "member_refs"), list(product.plan.waves[0].member_refs)), "product.plan.waves[0].member_refs", "expected exact tuple", species, True),
        _AdmissionMutation(_field_mutation(("account", "relations"), list(product.account.relations)), "product.account.relations", "expected exact tuple", species, True),
        _AdmissionMutation(_field_mutation(("account", "input_crosswalk", 0, "owner_ref"), None), "product.account.input_crosswalk[0]", "positive row lacks action identity", FinlandActualEnactedFixedDatePlanDisagreementCode.CROSSWALK, True),
        _AdmissionMutation(_field_mutation(("plan", "members", 0, "source_member_order"), "1"), "product.plan.members[0].source_member_order", "expected nonnegative integer", primitive, True),
        _AdmissionMutation(_field_mutation(("plan", "members", 0, "source_member_order"), 10**5000), "product.plan.members[0].source_member_order", "value is not canonical JSON", primitive),
        _AdmissionMutation(_field_mutation(("plan", "members", 0, "affecting_work_id"), _EqualText(product.plan.members[0].affecting_work_id)), "product.plan.members[0].affecting_work_id", "expected bounded nonblank text", primitive, True),
    )
    before = sys.get_int_max_str_digits()
    sys.set_int_max_str_digits(4300)
    try:
        for case in cases:
            forged = copy.deepcopy(product)
            case.apply(forged)
            if case.encodable:
                _recommit_product(forged)
            result = _check(closed, forged)
            _assert_product_admission_code(result, case)
            assert type(result) is FinlandActualEnactedFixedDatePlanVerificationDisagreement
            assert result.detail == case.detail
    finally:
        sys.set_int_max_str_digits(before)


@pytest.mark.parametrize("side", ("closed", "product"))
def test_deleted_slots_are_postclosure_corruption_and_fail_loudly(
    real_case: tuple[FinlandActualEnactedFixedDateClosedInput, Produced], side: str,
) -> None:
    closed, product = real_case
    _assert_agreement(_check(closed, product))
    # Each tuple denotes fixture navigation, not a stored domain address.
    paths = (
        (("w2a_binding", "account_root"), ("population_observations", 0, "reason_code"), ("relations", 0, "relation_root"),
         ("relations", 0, "terminal", "occurrence_id"), ("relations", 0, "terminal", "write_region", "address"),
         ("relations", 0, "terminal", "write_region", "address", "path"), ("input_crosswalk", 0, "owner_ref"), ("closed_input_root",))
        if side == "closed" else
        (("account",), ("account", "account_root"), ("plan", "members"), ("plan", "members", 0, "member_ref"),
         ("plan", "members", 0, "write_region", "address"), ("plan", "members", 0, "write_region", "address", "path"),
         ("plan", "waves", 0, "member_refs"), ("account", "coverage", "included_total"),
         ("account", "relations", 0, "relation_root"), ("account", "relations", 0, "terminal", "occurrence_id"),
         ("account", "relations", 0, "observations", 0, "reason_code"), ("account", "input_crosswalk", 0, "owner_ref"))
    )
    for path in paths:
        changed_closed, changed_product = (copy.deepcopy(closed), copy.deepcopy(product))
        field = path[-1]
        assert type(field) is str
        owner = changed_closed if side == "closed" else changed_product
        slot_owner = _fixture_field(owner, path[:-1])
        object.__delattr__(slot_owner, field)
        with pytest.raises(AttributeError) as failure:
            _check(changed_closed, changed_product)
        assert failure.value.name == field
        assert failure.value.obj is slot_owner
    residual_closed = build_closed_case(closed, focal_terminal="included", positive_total=1, outer="U")
    residual_product = produce_finland_actual_enacted_fixed_date_plan(residual_closed)
    _assert_agreement(_check(residual_closed, residual_product))
    if side == "closed":
        slot_owner = residual_closed.residuals[0]
        object.__delattr__(slot_owner, "witness_commitment_root")
        with pytest.raises(AttributeError) as failure:
            _check(residual_closed, residual_product)
        assert failure.value.name == "witness_commitment_root"
        assert failure.value.obj is slot_owner
    else:
        # Producer account and closed input may alias; corrupt a detached copy.
        residual_product = copy.deepcopy(residual_product)
        slot_owner = residual_product.account.residuals[0]
        object.__delattr__(slot_owner, "witness_commitment_root")
        with pytest.raises(AttributeError) as failure:
            _check(residual_closed, residual_product)
        assert failure.value.name == "witness_commitment_root"
        assert failure.value.obj is slot_owner


@pytest.mark.parametrize("field", ("checker_id", "boundary", "closed_input_root", "account_root", "plan_value_root"))
def test_checked_wrapper_admits_agreement_scalars_before_equality(
    real_case: tuple[FinlandActualEnactedFixedDateClosedInput, Produced], field: str,
) -> None:
    closed, product = real_case
    agreement = _agreement_only(_check(closed, product))
    value = getattr(agreement, field)
    assert type(value) is str
    _force(agreement, field, _EqualText(value))
    detail = "expected bounded nonblank text" if field in {"checker_id", "boundary"} else "expected lowercase sha256 digest"
    with pytest.raises(ValueError) as failure:
        FinlandCheckedActualEnactedFixedDatePlan(closed_input=closed, product=product, agreement=agreement)
    assert str(failure.value) == f"malformed_primitive:checked_report.agreement.{field}:{detail}"


@pytest.mark.parametrize("side", ("closed", "product", "agreement"))
def test_checked_wrapper_admits_nested_carriers_before_subject_comparison(
    real_case: tuple[FinlandActualEnactedFixedDateClosedInput, Produced], side: str,
) -> None:
    closed, product = copy.deepcopy(real_case)
    agreement = _agreement_only(_check(closed, product))
    if side == "closed":
        object.__delattr__(closed.w2a_binding, "account_root")
        # The report wrapper binds the supplied agreement; it does not rerun
        # closed-input validation or inspect nested W2A binding slots.
        wrapper = FinlandCheckedActualEnactedFixedDatePlan(
            closed_input=closed, product=product, agreement=agreement
        )
        assert wrapper.agreement == agreement
    elif side == "product":
        _force(product, "account", None)
        with pytest.raises(TypeError, match=r"\Achecked report requires exact account species\Z"):
            FinlandCheckedActualEnactedFixedDatePlan(closed_input=closed, product=product, agreement=agreement)
    else:
        object.__delattr__(agreement, "account_root")
        with pytest.raises(AttributeError) as failure:
            FinlandCheckedActualEnactedFixedDatePlan(closed_input=closed, product=product, agreement=agreement)
        assert failure.value.name == "account_root"
        assert failure.value.obj is agreement


def test_closed_relation_root_is_admitted_before_commitment_equality(
    real_case: tuple[FinlandActualEnactedFixedDateClosedInput, Produced],
) -> None:
    closed, product = copy.deepcopy(real_case)
    _assert_literal_roots(closed)
    _force(closed.relations[0], "relation_root", "not-a-digest")
    # Only the target digest is malformed; refresh its enclosing commitment.
    from tests.test_fi_actual_enacted_fixed_date_plan_verification import _wire_closed_input

    _force(closed, "closed_input_root", leaf_hash(
        "fi.actual_enacted_fixed_date_plan.closed_input.v3", _wire_closed_input(closed)
    ))
    with pytest.raises(FinlandActualEnactedFixedDatePlanVerificationInvariantError) as failure:
        _check(closed, product)
    assert str(failure.value) == "closed_input.relations[0].relation_root:expected lowercase sha256 digest"
