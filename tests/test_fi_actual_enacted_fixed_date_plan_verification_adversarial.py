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
    path: str | None = None,
) -> None:
    assert type(result) is FinlandActualEnactedFixedDatePlanVerificationDisagreement
    assert result.code is code
    if path is not None:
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
    _assert_code(_check_bad(real_case[0], bad_product), FinlandActualEnactedFixedDatePlanVerificationDisagreementCode.PRODUCT_SPECIES)


@pytest.mark.parametrize("field_code", (("account_root", FinlandActualEnactedFixedDatePlanDisagreementCode.ROOTS), ("closed_input_root", FinlandActualEnactedFixedDatePlanDisagreementCode.SUBJECT), ("relation_account_root", FinlandActualEnactedFixedDatePlanDisagreementCode.ROOTS), ("event_population_root", FinlandActualEnactedFixedDatePlanDisagreementCode.EMPTY_ARMS), ("migration_population_root", FinlandActualEnactedFixedDatePlanDisagreementCode.EMPTY_ARMS), ("committed_contribution_population_root", FinlandActualEnactedFixedDatePlanDisagreementCode.EMPTY_ARMS)))
def test_stale_account_roots_are_not_trusted(real_case: tuple[FinlandActualEnactedFixedDateClosedInput, Produced], field_code: tuple[str, FinlandActualEnactedFixedDatePlanDisagreementCode]) -> None:
    field, code = field_code
    closed, product = real_case
    forged = copy.deepcopy(product)
    _force(forged.account, field, _root("stale:" + field))
    if field != "account_root":
        _recommit_account_root_only(forged.account)
    expected_path = (
        "product.account"
        if field in {"event_population_root", "migration_population_root", "committed_contribution_population_root"}
        else f"product.account.{field}"
    )
    _assert_code(_check(closed, forged), code, path=expected_path)


@pytest.mark.parametrize("field", ("membership_root", "serialization_root", "wave_root", "plan_value_root"))
def test_stale_value_roots_are_not_trusted(real_case: tuple[FinlandActualEnactedFixedDateClosedInput, Produced], field: str) -> None:
    closed, product = real_case
    forged = copy.deepcopy(product)
    _force(forged.plan, field, _root("stale:" + field))
    if field != "plan_value_root":
        _recommit_plan_value_root_only(forged.plan)
    _force(forged.account, "plan_value_root", forged.plan.plan_value_root)
    _recommit_account_root_only(forged.account)
    _assert_code(
        _check(closed, forged),
        FinlandActualEnactedFixedDatePlanVerificationDisagreementCode.ROOTS,
        path=f"product.plan.{field}",
    )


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
        _assert_code(
            _check(closed, forged),
            FinlandActualEnactedFixedDatePlanVerificationDisagreementCode.ROOTS,
            path=f"product.plan.{field}",
        )


@pytest.mark.parametrize("field", ("profile_root", "policy_root"))
def test_different_valid_plan_roots_are_rejected_without_rebinding(real_case: tuple[FinlandActualEnactedFixedDateClosedInput, Produced], field: str) -> None:
    closed, product = real_case
    forged = copy.deepcopy(product)
    _force(forged.plan, field, _root("different-valid-" + field))
    _recommit_plan_value_root_only(forged.plan)
    _force(forged.account, "plan_value_root", forged.plan.plan_value_root)
    _recommit_account_root_only(forged.account)
    _assert_code(
        _check(closed, forged),
        FinlandActualEnactedFixedDatePlanVerificationDisagreementCode.ROOTS,
        path=f"product.plan.{field}",
    )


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
    _recommit_account_root_only(forged.account)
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
    before_plan_root = plan.plan_value_root
    before_account_root = product.account.account_root
    _recommit_plan(hostile)
    assert hostile.plan_value_root == before_plan_root
    forged = copy.deepcopy(product)
    _force(forged, "plan", hostile)
    _force(forged.account, "plan_value_root", hostile.plan_value_root)
    _recommit_account_root_only(forged.account)
    assert forged.account.account_root == before_account_root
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
    before_account_root = account.account_root
    _recommit_account(hostile)
    assert hostile.account_root == before_account_root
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
    before_plan_root = product.plan.plan_value_root
    before_account_root = product.account.account_root
    forged = copy.deepcopy(product)
    _force(forged.plan, "members", (hostile, *forged.plan.members[1:]))
    _recommit_plan(forged.plan)
    assert forged.plan.plan_value_root == before_plan_root
    _force(forged.account, "plan_value_root", forged.plan.plan_value_root)
    _recommit_account_root_only(forged.account)
    assert forged.account.account_root == before_account_root
    _assert_code(_check(closed, forged), FinlandActualEnactedFixedDatePlanVerificationDisagreementCode.PRODUCT_SPECIES)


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


def test_checked_wrapper_cannot_bind_swapped_agreement_subject(real_case: tuple[FinlandActualEnactedFixedDateClosedInput, Produced]) -> None:
    closed, product = real_case
    agreement = _agreement_only(_check(closed, product))
    swapped = replace(agreement, plan_value_root=agreement.account_root, account_root=agreement.closed_input_root)
    with pytest.raises(ValueError, match=r"\Achecked report subject does not match its agreement\Z"):
        FinlandCheckedActualEnactedFixedDatePlan(closed_input=closed, product=product, agreement=swapped)


def test_checked_wrapper_cannot_bind_checker_identity_or_boundary(real_case: tuple[FinlandActualEnactedFixedDateClosedInput, Produced]) -> None:
    closed, product = real_case
    agreement = _agreement_only(_check(closed, product))
    swapped = replace(agreement, checker_id="attacker", boundary="attacker-boundary")
    with pytest.raises(ValueError, match=r"\Achecked report subject does not match its agreement\Z"):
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
    _assert_code(_check(closed, forged), FinlandActualEnactedFixedDatePlanVerificationDisagreementCode.TERMINAL)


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
    closed, product = real_case
    _assert_literal_roots(closed)
    bad = copy.deepcopy(closed)
    first, second = bad.input_crosswalk[:2]
    object.__setattr__(second, "input_ref", first.input_ref)
    object.__setattr__(second, "source_member_order", first.source_member_order)
    object.__setattr__(second, "owner_ref", None)
    # The literal closed encoder requires a positive-owner join; this shape
    # has no such preimage. Require the admission diagnostic before sorting.
    with pytest.raises(
        FinlandActualEnactedFixedDatePlanVerificationInvariantError,
        match=r"\Aclosed_input\.input_crosswalk\[1\]:positive row lacks action identity\Z",
    ):
        verify_finland_actual_enacted_fixed_date_plan(closed_input=bad, product=product)
    _assert_agreement(_check(closed, product))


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
            _assert_code(result, case.code, path=case.path)
            assert type(result) is FinlandActualEnactedFixedDatePlanVerificationDisagreement
            assert result.detail == case.detail
    finally:
        sys.set_int_max_str_digits(before)


@pytest.mark.parametrize("side", ("closed", "product"))
def test_required_slots_are_admitted_before_field_reads(
    real_case: tuple[FinlandActualEnactedFixedDateClosedInput, Produced], side: str,
) -> None:
    closed, product = real_case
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
        object.__delattr__(_fixture_field(owner, path[:-1]), field)
        expected_path = ("closed_input" if side == "closed" else "product") + "".join(
            f"[{part}]" if type(part) is int else f".{part}" for part in path
        )
        if side == "closed":
            with pytest.raises(FinlandActualEnactedFixedDatePlanVerificationInvariantError) as failure:
                _check(changed_closed, changed_product)
            assert str(failure.value) == f"{expected_path}:required field is absent"
        else:
            code = FinlandActualEnactedFixedDatePlanDisagreementCode.PRODUCT_SPECIES
            if "write_region" in path:
                code = FinlandActualEnactedFixedDatePlanDisagreementCode.WRITE_REGION
            elif "observations" in path:
                code = FinlandActualEnactedFixedDatePlanDisagreementCode.OBSERVATIONS
            elif "terminal" in path:
                code = FinlandActualEnactedFixedDatePlanDisagreementCode.TERMINAL
            elif "input_crosswalk" in path:
                code = FinlandActualEnactedFixedDatePlanDisagreementCode.CROSSWALK
            result = _check(changed_closed, changed_product)
            _assert_code(result, code, path=expected_path)
            assert type(result) is FinlandActualEnactedFixedDatePlanVerificationDisagreement
            assert result.detail == "required field is absent"
    residual_closed = build_closed_case(closed, focal_terminal="included", positive_total=1, outer="U")
    residual_product = produce_finland_actual_enacted_fixed_date_plan(residual_closed)
    _assert_agreement(_check(residual_closed, residual_product))
    if side == "closed":
        object.__delattr__(residual_closed.residuals[0], "witness_commitment_root")
        with pytest.raises(FinlandActualEnactedFixedDatePlanVerificationInvariantError) as residual_failure:
            _check(residual_closed, residual_product)
        assert str(residual_failure.value) == "closed_input.residuals[0].witness_commitment_root:required field is absent"
    else:
        # Producer account and closed input may alias; corrupt a detached copy.
        residual_product = copy.deepcopy(residual_product)
        object.__delattr__(residual_product.account.residuals[0], "witness_commitment_root")
        result = _check(residual_closed, residual_product)
        _assert_code(result, FinlandActualEnactedFixedDatePlanDisagreementCode.CROSSWALK, path="product.account.residuals[0].witness_commitment_root")
        assert type(result) is FinlandActualEnactedFixedDatePlanVerificationDisagreement
        assert result.detail == "required field is absent"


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
        with pytest.raises(FinlandActualEnactedFixedDatePlanVerificationInvariantError) as failure:
            FinlandCheckedActualEnactedFixedDatePlan(closed_input=closed, product=product, agreement=agreement)
        assert str(failure.value) == "closed_input.w2a_binding.account_root:required field is absent"
    elif side == "product":
        _force(product, "account", None)
        with pytest.raises(ValueError) as product_failure:
            FinlandCheckedActualEnactedFixedDatePlan(closed_input=closed, product=product, agreement=agreement)
        assert str(product_failure.value) == "checked report product disagrees:product_species:product.account:wrong account species"
    else:
        object.__delattr__(agreement, "account_root")
        with pytest.raises(ValueError) as agreement_failure:
            FinlandCheckedActualEnactedFixedDatePlan(closed_input=closed, product=product, agreement=agreement)
        assert str(agreement_failure.value) == "product_species:checked_report.agreement.account_root:required field is absent"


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
