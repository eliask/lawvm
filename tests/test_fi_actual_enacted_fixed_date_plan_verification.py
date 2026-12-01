"""Independent verification of the Finnish fixed-date plan account.

The checker is a non-authorizing, closed-subject reconstruction.  This test
module deliberately owns a small literal oracle rather than importing the
producer's decision tables.  The real fixtures are made through the public
process route; the bounded matrix uses the public closed-input constructor,
with source derivation explicitly assumed for those relation-focused cases.

Claim table (one basis per obligation):

* closed population and account grammar: independently reconstructed here;
* terminal precedence and denominator/crosswalk conservation: independently
  reconstructed here;
* membership, fixed-date schedule, write regions, source order and roots:
  independently reconstructed here;
* faithful source/date closure and opaque Phase-A evidence preimages: assumed;
* correct interpretation of source: not established by this checker.

Agreement is exact closed-subject + product-bound agreement and never a permit.
"""

import copy
import ast
import dataclasses
import datetime as dt
import inspect
import re
import sqlite3
from pathlib import Path

import lxml.etree as etree
import pytest

from lawvm.corpus_store import resolve_farchive_path
from lawvm.core.branch_authority import DEFAULT_ENACTED_CONTEXT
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
    FinlandActualEnactedFixedDateInputCrosswalkRow,
    FinlandActualEnactedFixedDateFactInput,
    FinlandActualEnactedFixedDateFactPopulation,
    FinlandActualEnactedFixedDateOccurrenceRelation,
    FinlandActualEnactedFixedDateOccurrenceTerminal,
    FinlandActualEnactedFixedDatePlanInput,
    FinlandActualEnactedFixedDatePlanResult,
    FinlandActualEnactedFixedDatePlanAccount,
    FinlandPlanInputOwnerKind,
    IncludedFixedDateOccurrence,
    InvalidBoundaryInput,
    PlanContradicted,
    PlanUnavailable,
    Produced,
    UnavailableFixedDateFact,
    produce_finland_actual_enacted_fixed_date_plan,
    close_finland_actual_enacted_fixed_date_plan_input,
)
from lawvm.finland.compiled_exact_section_replace import (
    CompiledExactSectionReplace,
    adapt_finland_amendment_member_effect_population,
)
from lawvm.finland.amendment_member_effect import FinlandAmendmentMemberEffectPopulation
from lawvm.finland.compiled_exact_section_replace_verification import (
    FinlandCompiledExactSectionReplaceVerificationAgreement,
    verify_finland_compiled_exact_section_replace,
)
from lawvm.finland.compiler_source_selection.construct_process_handoff import (
    construct_selected_compiler_source_process_handoff,
)
from lawvm.finland.corpus import get_corpus
from lawvm.finland.effective_date_authority import qualify_fixed_entry_into_force_authority
from lawvm.finland.labels import normalize_raw_label
from lawvm.finland.process_acquisition import FiSourceWitnessProjection
from lawvm.finland.process_pipeline import process_muutoslaki
from lawvm.finland.process_request import ProcessAmendmentRequest
from lawvm.finland.process_result_builder import ProcessAmendmentSinks, FinlandCheckedCompiledExactSectionReplace
from lawvm.finland.source_formula_carriage import FinlandSourceFormulaOccurrenceRequest, FinlandSourceFormulaOccurrenceResult
from lawvm.finland.statute import ReplayState, StatuteContext
from lawvm.finland.strict_profile import default_finland_strict_profile
from lawvm.substrate.roots import leaf_hash
from lawvm.finland.actual_enacted_fixed_date_plan_verification import (
    FinlandActualEnactedFixedDatePlanVerificationAgreement,
    FinlandActualEnactedFixedDatePlanVerificationDisagreement,
    FinlandActualEnactedFixedDatePlanVerificationInvariantError,
    verify_finland_actual_enacted_fixed_date_plan,
)
import lawvm.finland.actual_enacted_fixed_date_plan_verification as checker_owner
import lawvm.finland.actual_enacted_fixed_date_plan as producer_owner


_ROOT = "sha256:" + "a" * 64
_ROOT_B = "sha256:" + "b" * 64
_ROOT_C = "sha256:" + "c" * 64

class _UnhashableSpeciesMeta(type):
    """Make hashing the supplied product species fail immediately."""

    __hash__ = None


class _UnhashableSpecies(Produced, metaclass=_UnhashableSpeciesMeta):
    pass


def _unhashable_product() -> _UnhashableSpecies:
    return object.__new__(_UnhashableSpecies)


class _ExplosiveSpeciesMeta(type):
    equality_calls = 0

    def __eq__(cls, other: object) -> bool:
        cls.equality_calls += 1
        raise AssertionError("supplied terminal species equality was executed")

    __hash__ = type.__hash__


class _ExplosiveSpecies(metaclass=_ExplosiveSpeciesMeta):
    pass

@dataclasses.dataclass(frozen=True, slots=True)
class _RelationInventoryEntry:
    name: str
    predicate: str
    test_symbol: str
    rejection_witness: str
    coherent_witness: str
    producer_locus: str


_RELATION_INVENTORY = (
    _RelationInventoryEntry("SPECIES", "_root", "test_wrong_enum_species_and_malformed_primitives_are_rejected", "bool-as-int", "detached equal object", "ClosedInput.require_root"),
    _RelationInventoryEntry("OBSERVATIONS", "_check_observations", "test_extra_fact_observation_is_residual_only_even_with_invalid_terminal", "duplicate reason", "alternate evidence root", "ClosureObservation.__post_init__"),
    _RelationInventoryEntry("PREREQUISITES", "_validate_prerequisites", "test_all_eight_prerequisite_iff_cells_have_acceptance_and_loud_corruption", "wrong not-evaluated cell", "blocked closure", "ClosedInput.validate_not_evaluated"),
    _RelationInventoryEntry("TERMINAL", "_terminal_expected", "test_each_feasible_terminal_has_a_coherent_public_alternative", "wrong winner", "competing nonwinner", "OccurrenceRelation.terminal_type_for_reasons"),
    _RelationInventoryEntry("DATE", "_validate_date", "test_wrong_effective_date_is_rejected_after_rehashing_value", "present unavailable", "absent unavailable", "ClosedInput.validate_relation_terminal"),
    _RelationInventoryEntry("CROSSWALK", "_crosswalk_row", "test_all_crosswalk_owner_kinds_and_unreadable_receipts_are_conserved", "missing positive row", "readable nonpositive row", "ClosedInput.__post_init__"),
    _RelationInventoryEntry("ORDER", "_row_sort", "test_included_and_crosswalk_order_99_are_paired", "permuted included order", "permuted failed relations", "ClosedInput.canonical_relations"),
    _RelationInventoryEntry("MEMBERSHIP", "_check_product_relation", "test_distinct_pairs_with_equal_works_region_and_order_remain_two_members", "cross-occurrence swap", "empty membership", "ClosedInput.build_plan"),
    _RelationInventoryEntry("REFERENCES", "_member_ref", "test_input_subject_root_cannot_be_used_as_member_reference", "wrong subject root", "detached equal ref", "PlanMember.from_terminal"),
    _RelationInventoryEntry("EMPTY_ARMS", "_empty", "test_empty_arms_must_be_the_declared_empty_roots", "fresh count-one root", "exact zero roots", "ClosedInput.__post_init__"),
    _RelationInventoryEntry("WAVES", "_wave_roots", "test_waves_and_coverage_cannot_lie_about_members", "wrong wave count", "ordered singleton", "ClosedInput.build_plan"),
    _RelationInventoryEntry("COVERAGE", "_check_product_account", "test_coverage_census_is_independent_of_the_supplied_counter", "stale census", "mixed terminal census", "ClosedInput.coverage"),
    _RelationInventoryEntry("ROOTS", "_validate_closed", "test_stale_account_roots_are_not_trusted", "stale account root", "independent detached roots", "ClosedInput.assert_integrity"),
    _RelationInventoryEntry("OUTER", "_outer_reason", "test_outer_result_reason_is_not_caller_selected", "wrong outer class", "benign exclusion", "ClosedInput.result_reason"),
    _RelationInventoryEntry("WRITE_REGION", "_address", "test_wrong_write_region_and_source_order_are_rejected", "subsection region", "section region", "WholeSectionWriteRegion.__post_init__"),
)
_TERMINAL_PRECEDENCE = (
    "invalid", "unavailable", "contradicted", "history_excluded", "applicability_excluded", "included"
)


@dataclasses.dataclass(frozen=True, slots=True)
class _PacketExpectation:
    """Read-back packet produced by the independent test oracle."""

    terminal_categories: tuple[str, ...]
    positive_total: int
    outer: str
    citation: str


@dataclasses.dataclass(frozen=True, slots=True)
class _PrerequisiteCell:
    proposition: str
    not_evaluated_reason: str
    coherent_witness: str
    corruption_witness: str


@dataclasses.dataclass(frozen=True, slots=True)
class _DateCell:
    effective_date: str | None
    relation: FinlandActualEnactedFixedDateOccurrenceRelation
    reason: FinlandActualEnactedFixedDateClosureReason


_PREREQUISITE_CELLS = (
    _PrerequisiteCell("SOURCE_AVAILABILITY", "SOURCE_AVAILABILITY_NOT_EVALUATED", "fact-exact baseline", "availability remains success"),
    _PrerequisiteCell("SOURCE_DOMAIN_ADMISSION", "SOURCE_DOMAIN_NOT_EVALUATED", "source available baseline", "domain remains admitted"),
    _PrerequisiteCell("OCCURRENCE_PROFILE_ADMISSION", "OCCURRENCE_PROFILE_NOT_EVALUATED", "current W2A/order baseline", "profile remains admitted"),
    _PrerequisiteCell("QUALIFICATION_DISPOSITION", "QUALIFICATION_NOT_EVALUATED", "exact fact baseline", "qualification remains fixed"),
    _PrerequisiteCell("FIXED_AUTHORITY_COHERENCE", "FIXED_AUTHORITY_NOT_EVALUATED", "fixed qualification baseline", "authority remains coherent"),
    _PrerequisiteCell("SUBJECT_AGREEMENT", "SUBJECT_AGREEMENT_NOT_EVALUATED", "W2A/source/date coherent", "subject remains agreeing"),
    _PrerequisiteCell("SOURCE_USE_ROOT_AGREEMENT", "SOURCE_USE_ROOT_NOT_EVALUATED", "W2A/source coherent", "source root remains agreeing"),
    _PrerequisiteCell("LAW_WIDE_DATE_AGREEMENT", "LAW_WIDE_DATE_NOT_EVALUATED", "authority coherent", "law date remains evaluated"),
)


_POPULATION_PROPOSITIONS = {
    "W2A_CHECKED_BINDING", "SELECTED_PLAN_PROFILE", "SELECTED_POLICY", "CLAIMED_FACT_POPULATION_ROOT"
}
_RELATION_PROPOSITIONS = {
    "SOURCE_AVAILABILITY", "SOURCE_DOMAIN_ADMISSION", "OCCURRENCE_PROFILE_ADMISSION",
    "QUALIFICATION_DISPOSITION", "FIXED_AUTHORITY_COHERENCE", "SUBJECT_AGREEMENT",
    "SOURCE_USE_ROOT_AGREEMENT", "LAW_WIDE_DATE_AGREEMENT", "FACT_MULTIPLICITY_JOIN",
}
_DATE_ALLOWED = {
    (False, "LAW_WIDE_FIXED_DATE_AGREES"): False,
    (False, "LAW_WIDE_FIXED_DATE_UNAVAILABLE"): True,
    (False, "LAW_WIDE_FIXED_DATE_DISAGREEMENT"): False,
    (True, "LAW_WIDE_FIXED_DATE_AGREES"): True,
    (True, "LAW_WIDE_FIXED_DATE_UNAVAILABLE"): False,
    (True, "LAW_WIDE_FIXED_DATE_DISAGREEMENT"): True,
}
_SUCCESS_REASON_BY_PROPOSITION = {
    "SOURCE_AVAILABILITY": "SOURCE_AVAILABLE",
    "SOURCE_DOMAIN_ADMISSION": "SOURCE_DOMAIN_ADMITTED",
    "OCCURRENCE_PROFILE_ADMISSION": "OCCURRENCE_PROFILE_ADMITTED",
    "QUALIFICATION_DISPOSITION": "QUALIFICATION_FIXED_DATE",
    "FIXED_AUTHORITY_COHERENCE": "FIXED_AUTHORITY_COHERENT",
    "SUBJECT_AGREEMENT": "SUBJECTS_AGREE",
    "SOURCE_USE_ROOT_AGREEMENT": "SOURCE_EVIDENCE_AGREES",
    "LAW_WIDE_DATE_AGREEMENT": "LAW_WIDE_FIXED_DATE_AGREES",
}
_PACKET_CITATION = "Independent terminal-category and precedence tables"


def _literal_category(reason_name: str) -> str:
    """Literal test oracle, intentionally independent of checker code."""
    if reason_name in {
        "STALE_W2A_BINDING", "STALE_FACT_POPULATION_ROOT", "DUPLICATE_FACT",
        "SOURCE_EVIDENCE_DISAGREEMENT", "QUALIFICATION_EVIDENCE_MISMATCH",
        "FIXED_AUTHORITY_EVIDENCE_MISMATCH", "WRONG_BOUNDARY_SPECIES",
        "SOURCE_AVAILABILITY_WRONG_BOUNDARY_SPECIES", "SOURCE_DOMAIN_WRONG_BOUNDARY_SPECIES",
        "OCCURRENCE_PROFILE_WRONG_BOUNDARY_SPECIES", "PLAN_PROFILE_WRONG_BOUNDARY_SPECIES",
        "POLICY_WRONG_BOUNDARY_SPECIES", "QUALIFICATION_WRONG_BOUNDARY_SPECIES",
        "FIXED_AUTHORITY_WRONG_BOUNDARY_SPECIES", "LAW_WIDE_DATE_WRONG_BOUNDARY_SPECIES",
        "FACT_JOIN_WRONG_BOUNDARY_SPECIES", "FACT_POPULATION_WRONG_BOUNDARY_SPECIES",
    }:
        return "invalid"
    if reason_name in {
        "MISSING_FACT", "SOURCE_PROJECTION_ABSENT", "SOURCE_RECORD_ABSENT",
        "SOURCE_WITNESS_BLOCKED", "POLICY_UNAVAILABLE", "QUALIFICATION_ABSENT",
        "QUALIFICATION_UNRESOLVED", "FIXED_AUTHORITY_ABSENT", "LAW_WIDE_FIXED_DATE_UNAVAILABLE",
    }:
        return "unavailable"
    if reason_name in {"SOURCE_SUBJECT_DISAGREEMENT", "LAW_WIDE_FIXED_DATE_DISAGREEMENT"}:
        return "contradicted"
    if reason_name in {"PLAN_PROFILE_EXCLUDED", "SOURCE_DOMAIN_EXCLUDED", "OCCURRENCE_PROFILE_EXCLUDED", "TEMPORAL_FAMILY_EXCLUDED"}:
        return "history_excluded"
    if reason_name == "POLICY_EXCLUDED":
        return "applicability_excluded"
    if reason_name == "EXTRA_FACT":
        return "residual_only"
    if reason_name in {
        "W2A_BINDING_CURRENT", "SOURCE_AVAILABLE", "SOURCE_DOMAIN_ADMITTED",
        "OCCURRENCE_PROFILE_ADMITTED", "PLAN_PROFILE_ADMITTED", "POLICY_ADMITTED",
        "QUALIFICATION_FIXED_DATE", "FIXED_AUTHORITY_COHERENT", "SUBJECTS_AGREE",
        "SOURCE_EVIDENCE_AGREES", "LAW_WIDE_FIXED_DATE_AGREES", "FACT_EXACT",
        "FACT_POPULATION_CURRENT",
    }:
        return "success"
    if reason_name in {
        "SOURCE_AVAILABILITY_NOT_EVALUATED", "SOURCE_DOMAIN_NOT_EVALUATED",
        "OCCURRENCE_PROFILE_NOT_EVALUATED", "QUALIFICATION_NOT_EVALUATED",
        "FIXED_AUTHORITY_NOT_EVALUATED", "SUBJECT_AGREEMENT_NOT_EVALUATED",
        "SOURCE_USE_ROOT_NOT_EVALUATED", "LAW_WIDE_DATE_NOT_EVALUATED",
    }:
        return "neutral"
    raise AssertionError(f"unowned closure reason in literal oracle: {reason_name}")


def _packet_oracle(closed: FinlandActualEnactedFixedDateClosedInput) -> _PacketExpectation:
    """Derive expected packet fields from finished closed reads only."""
    population_categories = tuple(
        _literal_category(observation.reason_code.name)
        for observation in closed.population_observations
    )
    terminal_categories: list[str] = []
    for relation in closed.relations:
        categories = tuple(
            _literal_category(observation.reason_code.name)
            for observation in (*closed.population_observations, *relation.observations)
        )
        category = _literal_terminal_winner(categories)
        if category == "history_excluded":
            terminal_categories.append("history")
        elif category == "applicability_excluded":
            terminal_categories.append("applicability")
        else:
            terminal_categories.append(category)
    positive_total = sum(
        row.owner_kind is FinlandPlanInputOwnerKind.POSITIVE_OCCURRENCE
        for row in closed.input_crosswalk
    )
    all_categories = (*population_categories, *terminal_categories)
    outer = (
        "C" if "contradicted" in all_categories
        else "U" if "invalid" in all_categories or "unavailable" in all_categories or closed.residuals
        else "P"
    )
    return _PacketExpectation(
        terminal_categories=tuple(terminal_categories),
        positive_total=positive_total,
        outer=outer,
        citation=_PACKET_CITATION,
    )




def _literal_terminal_winner(categories: tuple[str, ...]) -> str:
    """Choose a winner only after removing explicitly neutral categories."""
    meaningful = tuple(category for category in categories if category in _TERMINAL_PRECEDENCE)
    if not meaningful:
        return "included"
    return next(category for category in _TERMINAL_PRECEDENCE if category in meaningful)


@dataclasses.dataclass(frozen=True, slots=True)
class _MatrixCell:
    """One literal terminal-presence/outer-result matrix cell."""

    focal_terminal: str
    positive_total: int
    outer: str
    feasible: bool
    impossible_reason: str | None


def _label_postprocessor(tag: str, normalized: str) -> str:
    """Adapt the public label normalizer to StatuteContext's callback shape."""
    return normalize_raw_label(normalized, tag)


def _farchive_available() -> bool:
    candidate = resolve_farchive_path("finlex.farchive")[0]
    if not candidate.is_file() or candidate.stat().st_size < 128:
        return False
    try:
        with sqlite3.connect(f"file:{candidate}?mode=ro", uri=True) as connection:
            connection.execute("select name from sqlite_master limit 1").fetchone()
    except sqlite3.Error:
        return False
    return True



def _public_population(
    *, amendment_id: str, parent_id: str, request: FinlandSourceFormulaOccurrenceRequest,
) -> tuple[FinlandAmendmentMemberEffectPopulation, tuple[FiSourceWitnessProjection, ...]]:
    """Read the selected archive source and capture the process's member evidence."""
    if not _farchive_available():
        pytest.skip("data/finlex.farchive not present; skipping real FI path")
    corpus = get_corpus()
    handoff = construct_selected_compiler_source_process_handoff(
        corpus, amendment_id=amendment_id, parent_id=parent_id,
    )
    assert handoff is not None
    parent_xml = corpus.read_source(parent_id)
    assert parent_xml is not None
    context = StatuteContext.from_xml(parent_xml, _label_postprocessor)
    populations: list[FinlandAmendmentMemberEffectPopulation] = []
    witnesses: list[FiSourceWitnessProjection] = []
    formula_results: list[FinlandSourceFormulaOccurrenceResult] = []
    process_muutoslaki(
        ProcessAmendmentRequest(
            amendment_id=amendment_id,
            parent_id=parent_id,
            state=ReplayState(ir=copy.deepcopy(context.base_ir)),
            ctx=context,
            replay_mode="legal_pit",
            corpus=corpus,
            source_formula_occurrence_request=request,
            compiler_source_handoff=handoff,
            strict_profile=default_finland_strict_profile(),
        ),
        ProcessAmendmentSinks(
            member_effect_populations_out=populations,
            source_witness_projections_out=witnesses,
            source_formula_occurrence_results_out=formula_results,
        ),
    )
    assert len(populations) == 1
    assert len(formula_results) == 1
    return populations[0], tuple(witnesses)


def build_real_closed_input(
    amendment_id: str = "2026/87",
    parent_id: str = "2023/127",
    labels: tuple[str, ...] = ("3", "4"),
) -> FinlandActualEnactedFixedDateClosedInput:
    """Build a real closed input without importing another test's helper."""
    request = FinlandSourceFormulaOccurrenceRequest.exact_whole_section_replace(
        affecting_work_id=amendment_id, affected_work_id=parent_id, labels=labels
    )
    population, projections = _public_population(
        amendment_id=amendment_id, parent_id=parent_id, request=request
    )
    checked_population = population
    account = adapt_finland_amendment_member_effect_population(
        checked_population=checked_population,
    )
    verification = verify_finland_compiled_exact_section_replace(
        checked_population=checked_population, product=account
    )
    assert type(verification) is FinlandCompiledExactSectionReplaceVerificationAgreement
    checked = FinlandCheckedCompiledExactSectionReplace(account=account, agreement=verification)
    source_bytes = get_corpus().read_source(amendment_id)
    assert source_bytes is not None
    qualification = qualify_fixed_entry_into_force_authority(
        etree.fromstring(source_bytes), source_ref=amendment_id, source_bytes=source_bytes
    )
    assert qualification.authority is not None
    projection = projections[0] if projections else None
    facts = tuple(
        # Public source/date constructor; only exact Replace terminals have a
        # rich date fact in this first-profile input.
        FinlandActualEnactedFixedDateFactInput.from_occurrence(
            occurrence=terminal, source_witness=projection, qualification=qualification
        )
        for terminal in account.member_terminals
        if type(terminal) is CompiledExactSectionReplace
    )
    plan_input = FinlandActualEnactedFixedDatePlanInput(
        checked_handoff=checked,
        date_facts=FinlandActualEnactedFixedDateFactPopulation.from_facts(facts),
        law_wide_effective_date=qualification.authority.effective_date,
        profile=FINLAND_ACTUAL_ENACTED_FIXED_DATE_PLAN_PROFILE,
        policy=DEFAULT_ENACTED_CONTEXT,
    )
    return close_finland_actual_enacted_fixed_date_plan_input(plan_input)


def _build_real_checked_handoff(
    amendment_id: str, parent_id: str, labels: tuple[str, ...]
) -> FinlandCheckedCompiledExactSectionReplace:
    request = FinlandSourceFormulaOccurrenceRequest.exact_whole_section_replace(
        affecting_work_id=amendment_id, affected_work_id=parent_id, labels=labels
    )
    population, _ = _public_population(
        amendment_id=amendment_id, parent_id=parent_id, request=request
    )
    account = adapt_finland_amendment_member_effect_population(
        checked_population=population
    )
    verification = verify_finland_compiled_exact_section_replace(
        checked_population=population, product=account
    )
    assert type(verification) is FinlandCompiledExactSectionReplaceVerificationAgreement
    return FinlandCheckedCompiledExactSectionReplace(account=account, agreement=verification)


def _rooted_observation(
    observation: FinlandActualEnactedFixedDateClosureObservation,
    reason: FinlandActualEnactedFixedDateClosureReason,
) -> FinlandActualEnactedFixedDateClosureObservation:
    return dataclasses.replace(observation, reason_code=reason)


_RELATION_ROOT_DOMAIN = "fi.actual_enacted_fixed_date_plan.occurrence_relation.v4"
_CLOSED_INPUT_ROOT_DOMAIN = "fi.actual_enacted_fixed_date_plan.closed_input.v3"


def _wire_relation(relation: FinlandActualEnactedFixedDateOccurrenceRelation) -> dict[str, object]:
    # This is an observation-only reuse of the adversarial battery's literal
    # relation encoder.  The function-local import avoids a module cycle.
    from tests.test_fi_actual_enacted_fixed_date_plan_verification_adversarial import _relation_projection

    return _relation_projection(relation)


def _wire_observation(observation: FinlandActualEnactedFixedDateClosureObservation) -> dict[str, object]:
    from tests.test_fi_actual_enacted_fixed_date_plan_verification_adversarial import _observation_projection

    return _observation_projection(observation)


def _wire_crosswalk(row: FinlandActualEnactedFixedDateInputCrosswalkRow) -> dict[str, object]:
    return {
        "input_ref": row.input_ref,
        "owner_kind": row.owner_kind.value,
        "owner_ref": row.owner_ref,
        "source_member_order": row.source_member_order,
    }


def _wire_residual(residual: FinlandActualEnactedFixedDateClosureResidual) -> dict[str, object]:
    return {
        "reason_code": residual.reason_code.value,
        "witness_commitment_root": residual.witness_commitment_root,
    }


def _wire_closed_input(closed: FinlandActualEnactedFixedDateClosedInput) -> dict[str, object]:
    """Encode the finite relation fixtures without producer/checker decisions.

    Retain this test-only seam while recommitted corruptions exercise the
    production checker; replace it if an independent canonical codec owns
    this projection. New grammar or persistent-schema needs require review.
    """
    by_identity = {
        (relation.terminal.occurrence_id, relation.terminal.replace_action_root): relation
        for relation in closed.relations
    }
    assert len(by_identity) == len(closed.relations)
    canonical_relations: list[FinlandActualEnactedFixedDateOccurrenceRelation] = []
    for row in closed.input_crosswalk:
        if row.owner_kind is FinlandPlanInputOwnerKind.POSITIVE_OCCURRENCE:
            assert row.owner_ref is not None
            canonical_relations.append(by_identity[(row.input_ref, row.owner_ref)])
    return {
        "schema": "lawvm.fi.actual_enacted_fixed_date_closed_input.v3",
        "closure_producer_id": closed.closure_producer_id,
        "w2a_binding": {
            "checked_population_root": closed.w2a_binding.checked_population_root,
            "successful_population_root": closed.w2a_binding.successful_population_root,
            "account_root": closed.w2a_binding.account_root,
            "input_member_total": closed.w2a_binding.input_member_total,
            "positive_terminal_total": closed.w2a_binding.positive_terminal_total,
            "non_positive_terminal_total": closed.w2a_binding.non_positive_terminal_total,
            "upstream_residual_terminal_total": closed.w2a_binding.upstream_residual_terminal_total,
        },
        "profile_root": closed.profile_root,
        "policy_root": closed.policy_root,
        "law_wide_effective_date": closed.law_wide_effective_date,
        "fact_population_root": closed.fact_population_root,
        "population_observations": [_wire_observation(item) for item in closed.population_observations],
        "relations": [
            {**_wire_relation(item), "relation_root": item.relation_root}
            for item in canonical_relations
        ],
        "input_crosswalk": [_wire_crosswalk(item) for item in closed.input_crosswalk],
        "residuals": [_wire_residual(item) for item in closed.residuals],
        "event_population_root": closed.event_population_root,
        "migration_population_root": closed.migration_population_root,
        "committed_contribution_population_root": closed.committed_contribution_population_root,
        "whole_work_programme": closed.whole_work_programme.value,
        "base_origin": closed.base_origin.value,
    }


def _recommit_literal_roots(
    closed: FinlandActualEnactedFixedDateClosedInput,
) -> tuple[tuple[str, ...], str]:
    old_relation_roots = tuple(item.relation_root for item in closed.relations)
    old_closed_root = closed.closed_input_root
    from tests.test_fi_actual_enacted_fixed_date_plan_verification_adversarial import _recommit_relation

    for relation in closed.relations:
        _recommit_relation(relation)
    object.__setattr__(
        closed,
        "closed_input_root",
        leaf_hash(_CLOSED_INPUT_ROOT_DOMAIN, _wire_closed_input(closed)),
    )
    return old_relation_roots, old_closed_root


def _assert_literal_roots(closed: FinlandActualEnactedFixedDateClosedInput) -> None:
    assert tuple(item.relation_root for item in closed.relations) == tuple(
        leaf_hash(_RELATION_ROOT_DOMAIN, _wire_relation(item)) for item in closed.relations
    )
    assert closed.closed_input_root == leaf_hash(_CLOSED_INPUT_ROOT_DOMAIN, _wire_closed_input(closed))


def _terminal_for_category(
    relation: FinlandActualEnactedFixedDateOccurrenceRelation,
    category: str,
) -> FinlandActualEnactedFixedDateOccurrenceTerminal:
    old = relation.terminal
    if category == "included":
        return old
    if category == "history":
        return ExcludedHistoryDomain(occurrence_id=old.occurrence_id, replace_action_root=old.replace_action_root)
    if category == "applicability":
        return ExcludedApplicability(occurrence_id=old.occurrence_id, replace_action_root=old.replace_action_root)
    if category == "unavailable":
        return UnavailableFixedDateFact(occurrence_id=old.occurrence_id, replace_action_root=old.replace_action_root)
    if category == "contradicted":
        return ContradictedFixedDateFact(occurrence_id=old.occurrence_id, replace_action_root=old.replace_action_root)
    if category == "invalid":
        return InvalidBoundaryInput(occurrence_id=old.occurrence_id, replace_action_root=old.replace_action_root)
    raise ValueError(f"unknown closed category: {category}")


def _relation_with_category(
    relation: FinlandActualEnactedFixedDateOccurrenceRelation, category: str
) -> FinlandActualEnactedFixedDateOccurrenceRelation:
    replacements = {
        "history": (
            FinlandActualEnactedFixedDateClosureProposition.SOURCE_DOMAIN_ADMISSION,
            FinlandActualEnactedFixedDateClosureReason.SOURCE_DOMAIN_EXCLUDED,
        ),
        "applicability": (
            FinlandActualEnactedFixedDateClosureProposition.SELECTED_POLICY,
            FinlandActualEnactedFixedDateClosureReason.POLICY_EXCLUDED,
        ),
        "unavailable": (
            FinlandActualEnactedFixedDateClosureProposition.SOURCE_AVAILABILITY,
            FinlandActualEnactedFixedDateClosureReason.SOURCE_PROJECTION_ABSENT,
        ),
        "contradicted": (
            FinlandActualEnactedFixedDateClosureProposition.LAW_WIDE_DATE_AGREEMENT,
            FinlandActualEnactedFixedDateClosureReason.LAW_WIDE_FIXED_DATE_DISAGREEMENT,
        ),
        "invalid": (
            FinlandActualEnactedFixedDateClosureProposition.SOURCE_USE_ROOT_AGREEMENT,
            FinlandActualEnactedFixedDateClosureReason.SOURCE_EVIDENCE_DISAGREEMENT,
        ),
    }
    unavailable_reasons = {
        FinlandActualEnactedFixedDateClosureProposition.SOURCE_DOMAIN_ADMISSION: FinlandActualEnactedFixedDateClosureReason.SOURCE_DOMAIN_NOT_EVALUATED,
        FinlandActualEnactedFixedDateClosureProposition.SUBJECT_AGREEMENT: FinlandActualEnactedFixedDateClosureReason.SUBJECT_AGREEMENT_NOT_EVALUATED,
        FinlandActualEnactedFixedDateClosureProposition.SOURCE_USE_ROOT_AGREEMENT: FinlandActualEnactedFixedDateClosureReason.SOURCE_USE_ROOT_NOT_EVALUATED,
    }
    observations = tuple(
        _rooted_observation(
            item,
            unavailable_reasons[item.proposition]
            if item.proposition in unavailable_reasons
            else replacements[category][1],
        )
        if category == "unavailable" and item.proposition in {
            FinlandActualEnactedFixedDateClosureProposition.SOURCE_AVAILABILITY,
            FinlandActualEnactedFixedDateClosureProposition.SOURCE_DOMAIN_ADMISSION,
            FinlandActualEnactedFixedDateClosureProposition.SUBJECT_AGREEMENT,
            FinlandActualEnactedFixedDateClosureProposition.SOURCE_USE_ROOT_AGREEMENT,
        }
        else _rooted_observation(item, replacements[category][1])
        if category != "included" and item.proposition is replacements[category][0]
        else item
        for item in relation.observations
    )
    return FinlandActualEnactedFixedDateOccurrenceRelation.from_phase_a(
        terminal=_terminal_for_category(relation, category), observations=observations
    )


def build_closed_case(
    base: FinlandActualEnactedFixedDateClosedInput,
    *,
    focal_terminal: str = "included",
    positive_total: int | None = None,
    outer: str = "P",
) -> FinlandActualEnactedFixedDateClosedInput:
    """Construct a bounded closed alternative for checker/adversarial tests.

    These alternatives exercise the closed grammar only; source/date closure
    is deliberately assumed, as required by the verification boundary.
    """
    if focal_terminal not in {"included", "history", "applicability", "unavailable", "contradicted", "invalid"}:
        raise ValueError(focal_terminal)
    if outer not in {"P", "U", "C"}:
        raise ValueError(outer)
    total = len(base.relations) if positive_total is None else positive_total
    if total not in {0, 1, 2}:
        raise ValueError(total)
    if total == 0:
        binding = dataclasses.replace(base.w2a_binding, input_member_total=0, positive_terminal_total=0, non_positive_terminal_total=0)
        residuals = (
            (FinlandActualEnactedFixedDateClosureResidual(
                reason_code=FinlandActualEnactedFixedDateClosureReason.EXTRA_FACT,
                witness_commitment_root=_ROOT_C,
            ),)
            if outer == "U" else ()
        )
        return FinlandActualEnactedFixedDateClosedInput.from_phase_a(
            w2a_binding=binding,
            law_wide_effective_date=None,
            fact_population_root=base.fact_population_root,
            population_observations=base.population_observations,
            relations=(), input_crosswalk=(), residuals=residuals,
        )
    # The fixture's relations are already in source/crosswalk order.  Read
    # that finished closed carrier directly; no producer canonicalization
    # helper is part of the oracle or alternative builder.
    relations = list(base.relations[:total])
    companion = "applicability" if focal_terminal == "applicability" else "included"
    categories = [focal_terminal] + ([companion] if total == 2 else [])
    if outer == "C" and total == 2:
        categories[1] = "contradicted"
    elif outer == "U" and total == 2 and focal_terminal in {"unavailable", "invalid"}:
        categories[1] = focal_terminal
    for index, category in enumerate(categories):
        relations[index] = _relation_with_category(relations[index], category)
    policy_observations = base.population_observations
    if focal_terminal == "applicability":
        policy_observations = tuple(
            _rooted_observation(item, FinlandActualEnactedFixedDateClosureReason.POLICY_EXCLUDED)
            if item.proposition is FinlandActualEnactedFixedDateClosureProposition.SELECTED_POLICY else item
            for item in policy_observations
        )
    # The two positive keys are (occurrence_id, action_root); retain exact rows.
    identities = {(r.terminal.occurrence_id, r.terminal.replace_action_root) for r in relations}
    crosswalk = tuple(row for row in base.input_crosswalk if row.owner_kind is not FinlandPlanInputOwnerKind.POSITIVE_OCCURRENCE or (row.input_ref, row.owner_ref) in identities)
    date = base.law_wide_effective_date
    residuals = base.residuals
    if outer == "U" and focal_terminal in {"included", "history", "applicability"}:
        residuals = (*residuals, FinlandActualEnactedFixedDateClosureResidual(reason_code=FinlandActualEnactedFixedDateClosureReason.EXTRA_FACT, witness_commitment_root=_ROOT_C))
    if focal_terminal == "contradicted" or (outer == "C" and total == 2):
        date = base.law_wide_effective_date
    binding = dataclasses.replace(base.w2a_binding, input_member_total=total, positive_terminal_total=total, non_positive_terminal_total=0)
    return FinlandActualEnactedFixedDateClosedInput.from_phase_a(
        w2a_binding=binding,
        law_wide_effective_date=date,
        fact_population_root=base.fact_population_root,
        population_observations=policy_observations,
        relations=tuple(relations), input_crosswalk=crosswalk, residuals=residuals,
    )


@pytest.fixture(scope="module")
def primary_closed() -> FinlandActualEnactedFixedDateClosedInput:
    return build_real_closed_input()


@pytest.fixture(scope="module")
def replication_closed() -> FinlandActualEnactedFixedDateClosedInput:
    return build_real_closed_input("2026/100", "2024/716", ("1",))


def _product(closed: FinlandActualEnactedFixedDateClosedInput) -> FinlandActualEnactedFixedDatePlanResult:
    """Produce the account through the public planner seam."""
    return produce_finland_actual_enacted_fixed_date_plan(closed)


def _account(product: FinlandActualEnactedFixedDatePlanResult) -> FinlandActualEnactedFixedDatePlanAccount:
    return product.account


def _outer_result(result: FinlandActualEnactedFixedDatePlanResult) -> str:
    if type(result) is Produced:
        return "P"
    if type(result) is PlanUnavailable:
        return "U"
    if type(result) is PlanContradicted:
        return "C"
    raise AssertionError(f"unknown fixed-date result: {type(result)!r}")


def _terminal_category(terminal: FinlandActualEnactedFixedDateOccurrenceTerminal) -> str:
    species = {
        IncludedFixedDateOccurrence: "included",
        ExcludedHistoryDomain: "history",
        ExcludedApplicability: "applicability",
        UnavailableFixedDateFact: "unavailable",
        ContradictedFixedDateFact: "contradicted",
        InvalidBoundaryInput: "invalid",
    }
    for terminal_type, category in species.items():
        if type(terminal) is terminal_type:
            return category
    raise AssertionError(f"unknown terminal species: {type(terminal)!r}")


class _SpeciesAdmissionAst(ast.NodeVisitor):
    """Collect the source forms that can execute supplied-type semantics."""

    def __init__(self) -> None:
        self.function_stack: list[str] = []
        self.membership_comparisons: list[ast.Compare] = []
        self.direct_type_comparisons: list[ast.Compare] = []
        self.isinstance_calls: list[ast.Call] = []
        self.bypassed_type_calls: list[ast.Call] = []

    def visit_FunctionDef(self, node: ast.FunctionDef) -> None:
        self.function_stack.append(node.name)
        self.generic_visit(node)
        self.function_stack.pop()

    def visit_AsyncFunctionDef(self, node: ast.AsyncFunctionDef) -> None:
        self.function_stack.append(node.name)
        self.generic_visit(node)
        self.function_stack.pop()

    def visit_Call(self, node: ast.Call) -> None:
        if isinstance(node.func, ast.Name) and node.func.id == "isinstance":
            self.isinstance_calls.append(node)
        if (
            isinstance(node.func, ast.Name)
            and node.func.id == "type"
            and (not self.function_stack or self.function_stack[-1] != "_is_exact")
        ):
            self.bypassed_type_calls.append(node)
        self.generic_visit(node)

    def visit_Compare(self, node: ast.Compare) -> None:
        type_operands = (
            node.left,
            *node.comparators,
        )
        if any(
            isinstance(operand, ast.Call)
            and isinstance(operand.func, ast.Name)
            and operand.func.id == "type"
            for operand in type_operands
        ):
            if any(isinstance(op, (ast.In, ast.NotIn)) for op in node.ops):
                self.membership_comparisons.append(node)
            if (
                any(isinstance(op, (ast.Is, ast.IsNot)) for op in node.ops)
                and (not self.function_stack or self.function_stack[-1] != "_is_exact")
            ):
                self.direct_type_comparisons.append(node)
        self.generic_visit(node)


def _assert_identity_only_species_admission(source: str) -> None:
    tree = ast.parse(source)
    helpers = [
        node
        for node in ast.walk(tree)
        if isinstance(node, ast.FunctionDef) and node.name == "_is_exact"
    ]
    assert len(helpers) == 1, "checker must have exactly one species helper"
    helper = helpers[0]
    body = [
        statement
        for statement in helper.body
        if not (
            isinstance(statement, ast.Expr)
            and isinstance(statement.value, ast.Constant)
            and isinstance(statement.value.value, str)
        )
    ]
    assert len(body) == 1, "_is_exact must be one any(type(value) is candidate ...) return"
    statement = body[0]
    assert isinstance(statement, ast.Return)
    assert isinstance(statement.value, ast.Call)
    assert isinstance(statement.value.func, ast.Name)
    assert statement.value.func.id == "any"
    assert len(statement.value.args) == 1
    generator = statement.value.args[0]
    assert isinstance(generator, ast.GeneratorExp)
    assert len(generator.generators) == 1
    comprehension = generator.generators[0]
    assert isinstance(comprehension.target, ast.Name)
    assert isinstance(comprehension.iter, ast.Name)
    assert comprehension.iter.id == "species"
    assert not comprehension.ifs and not comprehension.is_async
    assert isinstance(generator.elt, ast.Compare)
    assert len(generator.elt.ops) == 1 and isinstance(generator.elt.ops[0], ast.Is)
    assert isinstance(generator.elt.left, ast.Call)
    assert isinstance(generator.elt.left.func, ast.Name)
    assert generator.elt.left.func.id == "type"
    assert len(generator.elt.left.args) == 1
    assert isinstance(generator.elt.left.args[0], ast.Name)
    assert generator.elt.left.args[0].id == "value"
    assert len(generator.elt.comparators) == 1
    assert isinstance(generator.elt.comparators[0], ast.Name)
    assert generator.elt.comparators[0].id == comprehension.target.id

    visitor = _SpeciesAdmissionAst()
    visitor.visit(tree)
    assert not visitor.membership_comparisons, "type() membership is not identity-only"
    assert not visitor.direct_type_comparisons, "supplied species bypasses _is_exact"
    assert not visitor.isinstance_calls, "isinstance is not exact species admission"
    assert not visitor.bypassed_type_calls, "type() call bypasses _is_exact"


def test_checker_species_admission_is_identity_only() -> None:
    _assert_identity_only_species_admission(inspect.getsource(checker_owner))


@pytest.mark.parametrize(
    ("probe", "rule"),
    (
        (
            """
def _is_exact(value, *species):
    return any(type(value) is species_type for species_type in species)

def _probe(value):
    return type(value) in {str, int}
""",
            r"type\(\) membership",
        ),
        (
            """
def _is_exact(value, *species):
    return any(type(value) is species_type for species_type in species)

def _probe(value):
    return type(value) is str
""",
            "supplied species bypasses",
        ),
        (
            """
def _is_exact(value, *species):
    return any(type(value) is species_type for species_type in species)

def _probe(value):
    return str is type(value)
""",
            "supplied species bypasses",
        ),
        (
            """
def _is_exact(value, *species):
    return any(type(value) is species_type for species_type in species)

def _probe(value):
    actual = type(value)
    return actual is str
""",
            r"type\(\) call bypasses",
        ),
        (
            """
def _is_exact(value, *species):
    return any(type(value) is species_type for species_type in species)

def _probe(value):
    return isinstance(value, str)
""",
            "isinstance",
        ),
    ),
)
def test_checker_species_ast_ratchet_rejects_bypass_probes(probe: str, rule: str) -> None:
    with pytest.raises(AssertionError, match=rule):
        _assert_identity_only_species_admission(probe)


def _assert_no_cast(source: str) -> None:
    """Static narrowing must follow the identity predicate, never a cast."""
    tree = ast.parse(source)
    cast_calls = [
        node
        for node in ast.walk(tree)
        if isinstance(node, ast.Call)
        and (
            (isinstance(node.func, ast.Name) and node.func.id == "cast")
            or (isinstance(node.func, ast.Attribute) and node.func.attr == "cast")
        )
    ]
    assert not cast_calls, "cast() does not establish species; narrow through the identity predicate"
    cast_imports = [
        alias
        for node in ast.walk(tree)
        if isinstance(node, ast.ImportFrom) and node.module == "typing"
        for alias in node.names
        if alias.name == "cast"
    ]
    assert not cast_imports, "typing.cast must not be imported by the checker"


def test_checker_has_no_cast() -> None:
    _assert_no_cast(inspect.getsource(checker_owner))


@pytest.mark.parametrize(
    "probe",
    (
        """
from typing import cast

def _probe(value):
    return cast(str, value)
""",
        """
import typing

def _probe(value):
    return typing.cast(str, value)
""",
    ),
)
def test_checker_no_cast_ratchet_rejects_probe(probe: str) -> None:
    with pytest.raises(AssertionError, match="cast"):
        _assert_no_cast(probe)


def test_product_species_admission_does_not_hash_supplied_class(
    primary_closed: FinlandActualEnactedFixedDateClosedInput,
) -> None:
    result = verify_finland_actual_enacted_fixed_date_plan(
        closed_input=primary_closed,
        product=_unhashable_product(),
    )
    assert type(result) is FinlandActualEnactedFixedDatePlanVerificationDisagreement
    assert result.code is checker_owner.FinlandActualEnactedFixedDatePlanDisagreementCode.PRODUCT_SPECIES
    assert result.path == "product"


def test_terminal_species_admission_does_not_execute_supplied_equality(
    primary_closed: FinlandActualEnactedFixedDateClosedInput,
) -> None:
    corrupted = copy.deepcopy(primary_closed)
    relation = copy.deepcopy(corrupted.relations[0])
    object.__setattr__(relation, "terminal", _ExplosiveSpecies())
    object.__setattr__(corrupted, "relations", (relation, *corrupted.relations[1:]))
    _ExplosiveSpeciesMeta.equality_calls = 0
    with pytest.raises(
        FinlandActualEnactedFixedDatePlanVerificationInvariantError,
        match=r"\Aclosed_input\.relations\[0\]\.terminal:wrong terminal species\Z",
    ):
        verify_finland_actual_enacted_fixed_date_plan(
            closed_input=corrupted, product=_product(primary_closed)
        )
    assert _ExplosiveSpeciesMeta.equality_calls == 0


@pytest.mark.parametrize(
    ("category", "outer"),
    (
        ("included", "P"),
        ("history", "P"),
        ("applicability", "P"),
        ("unavailable", "U"),
        ("contradicted", "C"),
        ("invalid", "U"),
    ),
)
def test_all_six_exact_terminal_species_remain_admitted(
    primary_closed: FinlandActualEnactedFixedDateClosedInput,
    category: str,
    outer: str,
) -> None:
    closed = build_closed_case(
        primary_closed, focal_terminal=category, positive_total=1, outer=outer
    )
    result = verify_finland_actual_enacted_fixed_date_plan(
        closed_input=closed, product=_product(closed)
    )
    assert type(result) is FinlandActualEnactedFixedDatePlanVerificationAgreement


def test_real_primary_is_an_independent_nonauthorizing_agreement(primary_closed: FinlandActualEnactedFixedDateClosedInput) -> None:
    product = _product(primary_closed)
    packet = _packet_oracle(primary_closed)
    assert packet.terminal_categories == ("included", "included")
    assert packet.positive_total == 2
    assert packet.outer == "P"
    result = verify_finland_actual_enacted_fixed_date_plan(closed_input=primary_closed, product=product)
    assert type(result) is FinlandActualEnactedFixedDatePlanVerificationAgreement
    assert result.closed_input_root == primary_closed.closed_input_root
    assert result.plan_value_root is not None
    assert result.account_root == _account(product).account_root
    assert not hasattr(result, "authorizes_mutation")


def test_checker_import_and_call_surface_has_no_producer_authority() -> None:
    tree = ast.parse(inspect.getsource(checker_owner))
    producer_imports = [
        node
        for node in ast.walk(tree)
        if isinstance(node, ast.ImportFrom)
        and node.module == "lawvm.finland.actual_enacted_fixed_date_plan"
    ]
    assert len(producer_imports) == 1
    assert all(alias.name[:1] != "_" and alias.asname is None for alias in producer_imports[0].names)
    forbidden = {
        "produce_finland_actual_enacted_fixed_date_plan",
        "close_finland_actual_enacted_fixed_date_plan_input",
        "canonical_relations",
        "build_plan",
        "build_account",
        "result_reason",
        "coverage",
        "assert_integrity",
        "produce",
        "from_phase_a",
        "from_terminal",
        "terminal_type_for_reasons",
        "terminal_from_phase_a",
        "validate_relation_terminal",
        "validate_not_evaluated",
        "sort_key",
        "require_root",
        "require_text",
        "require_date",
    }
    assert not any(
        isinstance(node, ast.Call)
        and isinstance(node.func, ast.Attribute)
        and node.func.attr in forbidden
        for node in ast.walk(tree)
    )


def test_checker_does_not_call_producer_methods(
    primary_closed: FinlandActualEnactedFixedDateClosedInput,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The independent checker must not delegate to producer projections."""
    product = _product(primary_closed)

    def bomb(*args: object, **kwargs: object) -> None:
        raise AssertionError("producer method called by independent checker")

    monkeypatch.setattr(producer_owner.FinlandActualEnactedFixedDateClosedInput, "canonical_relations", bomb)
    monkeypatch.setattr(producer_owner.FinlandActualEnactedFixedDateClosedInput, "build_plan", bomb)
    monkeypatch.setattr(producer_owner.FinlandActualEnactedFixedDateClosedInput, "build_account", bomb)
    monkeypatch.setattr(producer_owner.FinlandActualEnactedFixedDateClosedInput, "result_reason", bomb)
    monkeypatch.setattr(producer_owner.FinlandActualEnactedFixedDateClosedInput, "coverage", bomb)
    monkeypatch.setattr(producer_owner.FinlandActualEnactedFixedDateClosedInput, "assert_integrity", bomb)
    monkeypatch.setattr(producer_owner.FinlandActualEnactedFixedDateClosedInput, "produce", bomb)
    monkeypatch.setattr(producer_owner, "produce_finland_actual_enacted_fixed_date_plan", bomb)
    monkeypatch.setattr(producer_owner, "close_finland_actual_enacted_fixed_date_plan_input", bomb)
    monkeypatch.setattr(producer_owner.FinlandActualEnactedFixedDateW2ABinding, "projection", bomb)
    monkeypatch.setattr(producer_owner.FinlandActualEnactedFixedDateClosureObservation, "projection", bomb)
    monkeypatch.setattr(producer_owner.FinlandActualEnactedFixedDateOccurrenceRelation, "projection", bomb)
    monkeypatch.setattr(producer_owner.FinlandActualEnactedFixedDateInputCrosswalkRow, "projection", bomb)
    monkeypatch.setattr(producer_owner.FinlandActualEnactedFixedDateClosureResidual, "projection", bomb)
    monkeypatch.setattr(producer_owner.FinlandActualEnactedFixedDateClosedInput, "projection", bomb)
    monkeypatch.setattr(producer_owner.FinlandActualEnactedFixedDateWholeSectionWriteRegion, "projection", bomb)
    monkeypatch.setattr(producer_owner.IncludedFixedDateOccurrence, "projection", bomb)
    monkeypatch.setattr(producer_owner.ExcludedHistoryDomain, "projection", bomb)
    monkeypatch.setattr(producer_owner.FinlandActualEnactedFixedDatePlanMember, "projection", bomb)
    monkeypatch.setattr(producer_owner.FinlandActualEnactedFixedDateWave, "projection", bomb)
    monkeypatch.setattr(producer_owner.FinlandActualEnactedFixedDatePlanCoverage, "projection", bomb)
    result = verify_finland_actual_enacted_fixed_date_plan(closed_input=primary_closed, product=product)
    assert type(result) is FinlandActualEnactedFixedDatePlanVerificationAgreement


def test_real_replication_is_an_exact_subject_agreement(replication_closed: FinlandActualEnactedFixedDateClosedInput) -> None:
    result = verify_finland_actual_enacted_fixed_date_plan(closed_input=replication_closed, product=_product(replication_closed))
    assert type(result) is FinlandActualEnactedFixedDatePlanVerificationAgreement
    assert result.closed_input_root == replication_closed.closed_input_root


def test_real_public_closure_missing_fact_is_unavailable_and_checkable() -> None:
    checked = _build_real_checked_handoff("2026/87", "2023/127", ("3", "4"))
    plan_input = FinlandActualEnactedFixedDatePlanInput(
        checked_handoff=checked,
        date_facts=FinlandActualEnactedFixedDateFactPopulation.from_facts(()),
        law_wide_effective_date=dt.date(2026, 1, 26),
        profile=FINLAND_ACTUAL_ENACTED_FIXED_DATE_PLAN_PROFILE,
        policy=DEFAULT_ENACTED_CONTEXT,
    )
    closed = close_finland_actual_enacted_fixed_date_plan_input(plan_input)
    assert all(
        any(observation.reason_code is FinlandActualEnactedFixedDateClosureReason.MISSING_FACT for observation in relation.observations)
        for relation in closed.relations
    )
    product = _product(closed)
    assert type(product) is PlanUnavailable
    result = verify_finland_actual_enacted_fixed_date_plan(closed_input=closed, product=product)
    assert type(result) is FinlandActualEnactedFixedDatePlanVerificationAgreement


def test_literal_reason_categories_mirror_producer_table_in_test_only() -> None:
    owner = __import__("lawvm.finland.actual_enacted_fixed_date_plan", fromlist=["_TERMINAL_CATEGORY_BY_REASON"])
    literal = {
        reason.name: _literal_category(reason.name)
        for reason in FinlandActualEnactedFixedDateClosureReason
    }
    producer = {
        reason.name: owner._TERMINAL_CATEGORY_BY_REASON[reason]
        for reason in FinlandActualEnactedFixedDateClosureReason
    }
    assert literal == producer


_LITERAL_REASON_GROUPS = {
    "W2A_CHECKED_BINDING": frozenset({"W2A_BINDING_CURRENT", "STALE_W2A_BINDING", "WRONG_BOUNDARY_SPECIES"}),
    "SOURCE_AVAILABILITY": frozenset({"SOURCE_AVAILABLE", "SOURCE_PROJECTION_ABSENT", "SOURCE_RECORD_ABSENT", "SOURCE_WITNESS_BLOCKED", "SOURCE_AVAILABILITY_WRONG_BOUNDARY_SPECIES", "SOURCE_AVAILABILITY_NOT_EVALUATED"}),
    "SOURCE_DOMAIN_ADMISSION": frozenset({"SOURCE_DOMAIN_ADMITTED", "SOURCE_DOMAIN_EXCLUDED", "SOURCE_DOMAIN_WRONG_BOUNDARY_SPECIES", "SOURCE_DOMAIN_NOT_EVALUATED"}),
    "OCCURRENCE_PROFILE_ADMISSION": frozenset({"OCCURRENCE_PROFILE_ADMITTED", "OCCURRENCE_PROFILE_EXCLUDED", "OCCURRENCE_PROFILE_WRONG_BOUNDARY_SPECIES", "OCCURRENCE_PROFILE_NOT_EVALUATED"}),
    "SELECTED_PLAN_PROFILE": frozenset({"PLAN_PROFILE_ADMITTED", "PLAN_PROFILE_EXCLUDED", "PLAN_PROFILE_WRONG_BOUNDARY_SPECIES"}),
    "SELECTED_POLICY": frozenset({"POLICY_ADMITTED", "POLICY_EXCLUDED", "POLICY_UNAVAILABLE", "POLICY_WRONG_BOUNDARY_SPECIES"}),
    "QUALIFICATION_DISPOSITION": frozenset({"QUALIFICATION_FIXED_DATE", "QUALIFICATION_ABSENT", "QUALIFICATION_UNRESOLVED", "TEMPORAL_FAMILY_EXCLUDED", "QUALIFICATION_WRONG_BOUNDARY_SPECIES", "QUALIFICATION_EVIDENCE_MISMATCH", "QUALIFICATION_NOT_EVALUATED"}),
    "FIXED_AUTHORITY_COHERENCE": frozenset({"FIXED_AUTHORITY_COHERENT", "FIXED_AUTHORITY_ABSENT", "FIXED_AUTHORITY_WRONG_BOUNDARY_SPECIES", "FIXED_AUTHORITY_EVIDENCE_MISMATCH", "FIXED_AUTHORITY_NOT_EVALUATED"}),
    "SUBJECT_AGREEMENT": frozenset({"SUBJECTS_AGREE", "SOURCE_SUBJECT_DISAGREEMENT", "SUBJECT_AGREEMENT_NOT_EVALUATED"}),
    "SOURCE_USE_ROOT_AGREEMENT": frozenset({"SOURCE_EVIDENCE_AGREES", "SOURCE_EVIDENCE_DISAGREEMENT", "SOURCE_USE_ROOT_NOT_EVALUATED"}),
    "LAW_WIDE_DATE_AGREEMENT": frozenset({"LAW_WIDE_FIXED_DATE_AGREES", "LAW_WIDE_FIXED_DATE_UNAVAILABLE", "LAW_WIDE_FIXED_DATE_DISAGREEMENT", "LAW_WIDE_DATE_WRONG_BOUNDARY_SPECIES", "LAW_WIDE_DATE_NOT_EVALUATED"}),
    "FACT_MULTIPLICITY_JOIN": frozenset({"FACT_EXACT", "MISSING_FACT", "DUPLICATE_FACT", "EXTRA_FACT", "FACT_JOIN_WRONG_BOUNDARY_SPECIES"}),
    "CLAIMED_FACT_POPULATION_ROOT": frozenset({"FACT_POPULATION_CURRENT", "STALE_FACT_POPULATION_ROOT", "FACT_POPULATION_WRONG_BOUNDARY_SPECIES"}),
}


def test_literal_reason_proposition_population_relation_and_date_tables_are_complete() -> None:
    owner = __import__("lawvm.finland.actual_enacted_fixed_date_plan", fromlist=["_REASONS_BY_PROPOSITION"])
    producer_groups = {
        proposition.name: frozenset(reason.name for reason in reasons)
        for proposition, reasons in owner._REASONS_BY_PROPOSITION.items()
    }
    literal_groups = _LITERAL_REASON_GROUPS
    assert literal_groups == producer_groups
    assert set(literal_groups) == _POPULATION_PROPOSITIONS | _RELATION_PROPOSITIONS
    assert _POPULATION_PROPOSITIONS.isdisjoint(_RELATION_PROPOSITIONS)
    assert _DATE_ALLOWED == {
        (False, "LAW_WIDE_FIXED_DATE_AGREES"): False,
        (False, "LAW_WIDE_FIXED_DATE_UNAVAILABLE"): True,
        (False, "LAW_WIDE_FIXED_DATE_DISAGREEMENT"): False,
        (True, "LAW_WIDE_FIXED_DATE_AGREES"): True,
        (True, "LAW_WIDE_FIXED_DATE_UNAVAILABLE"): False,
        (True, "LAW_WIDE_FIXED_DATE_DISAGREEMENT"): True,
    }


def test_extra_fact_observation_is_residual_only_even_with_invalid_terminal(
    primary_closed: FinlandActualEnactedFixedDateClosedInput,
) -> None:
    """A relation observation may not smuggle the residual-only reason."""
    _assert_literal_roots(primary_closed)
    source_relation = primary_closed.relations[0]
    identity = (source_relation.terminal.occurrence_id, source_relation.terminal.replace_action_root)
    positive_row = next(
        row
        for row in primary_closed.input_crosswalk
        if (row.input_ref, row.owner_ref) == identity
    )
    blocked_reasons = {
        "SOURCE_AVAILABILITY": FinlandActualEnactedFixedDateClosureReason.SOURCE_AVAILABILITY_NOT_EVALUATED,
        "SOURCE_DOMAIN_ADMISSION": FinlandActualEnactedFixedDateClosureReason.SOURCE_DOMAIN_NOT_EVALUATED,
        "QUALIFICATION_DISPOSITION": FinlandActualEnactedFixedDateClosureReason.QUALIFICATION_NOT_EVALUATED,
        "FIXED_AUTHORITY_COHERENCE": FinlandActualEnactedFixedDateClosureReason.FIXED_AUTHORITY_NOT_EVALUATED,
        "SUBJECT_AGREEMENT": FinlandActualEnactedFixedDateClosureReason.SUBJECT_AGREEMENT_NOT_EVALUATED,
        "SOURCE_USE_ROOT_AGREEMENT": FinlandActualEnactedFixedDateClosureReason.SOURCE_USE_ROOT_NOT_EVALUATED,
        "LAW_WIDE_DATE_AGREEMENT": FinlandActualEnactedFixedDateClosureReason.LAW_WIDE_DATE_NOT_EVALUATED,
        "FACT_MULTIPLICITY_JOIN": FinlandActualEnactedFixedDateClosureReason.FACT_JOIN_WRONG_BOUNDARY_SPECIES,
    }
    blocked_observations = tuple(
        dataclasses.replace(item, reason_code=blocked_reasons[item.proposition.name])
        if item.proposition.name in blocked_reasons else item
        for item in source_relation.observations
    )
    blocked_relation = FinlandActualEnactedFixedDateOccurrenceRelation.from_phase_a(
        terminal=InvalidBoundaryInput(
            occurrence_id=source_relation.terminal.occurrence_id,
            replace_action_root=source_relation.terminal.replace_action_root,
        ),
        observations=blocked_observations,
    )
    blocked_binding = dataclasses.replace(
        primary_closed.w2a_binding,
        input_member_total=1,
        positive_terminal_total=1,
        non_positive_terminal_total=0,
        upstream_residual_terminal_total=0,
    )
    control = FinlandActualEnactedFixedDateClosedInput.from_phase_a(
        w2a_binding=blocked_binding,
        law_wide_effective_date=primary_closed.law_wide_effective_date,
        fact_population_root=primary_closed.fact_population_root,
        population_observations=primary_closed.population_observations,
        relations=(blocked_relation,),
        input_crosswalk=(positive_row,),
        residuals=(),
    )

    def with_fact_reason(
        source: FinlandActualEnactedFixedDateClosedInput,
        reason: FinlandActualEnactedFixedDateClosureReason,
    ) -> FinlandActualEnactedFixedDateClosedInput:
        changed = copy.deepcopy(source)
        relation = copy.deepcopy(changed.relations[0])
        object.__setattr__(
            relation,
            "observations",
            tuple(
                dataclasses.replace(item, reason_code=reason)
                if item.proposition is FinlandActualEnactedFixedDateClosureProposition.FACT_MULTIPLICITY_JOIN
                else item
                for item in relation.observations
            ),
        )
        object.__setattr__(changed, "relations", (relation, *changed.relations[1:]))
        old_relation_roots, old_closed_root = _recommit_literal_roots(changed)
        assert old_relation_roots != tuple(item.relation_root for item in changed.relations)
        assert old_closed_root != changed.closed_input_root
        _assert_literal_roots(changed)
        return changed

    # A constructor-valid blocked prerequisite is the control.  The only
    # subsequent checked-field mutation is FACT_MULTIPLICITY_JOIN -> EXTRA_FACT.
    control_product = _product(control)
    control_result = verify_finland_actual_enacted_fixed_date_plan(
        closed_input=control, product=control_product
    )
    assert type(control_result) is FinlandActualEnactedFixedDatePlanVerificationAgreement
    corrupted = with_fact_reason(control, FinlandActualEnactedFixedDateClosureReason.EXTRA_FACT)
    control_reasons = tuple(item.reason_code for item in control.relations[0].observations)
    corrupted_reasons = tuple(item.reason_code for item in corrupted.relations[0].observations)
    assert sum(left != right for left, right in zip(control_reasons, corrupted_reasons, strict=True)) == 1
    assert corrupted_reasons != control_reasons
    with pytest.raises(
        FinlandActualEnactedFixedDatePlanVerificationInvariantError,
        match=(
            r"\Aclosed_input\.relations\[0\]\.observations\.fact_multiplicity_join:"
            r"extra-fact is residual-only\Z"
        ),
    ):
        verify_finland_actual_enacted_fixed_date_plan(
            closed_input=corrupted, product=control_product
        )


def test_checker_literal_tables_match_independent_packet_tables() -> None:
    checker_categories = {
        reason: category.value for reason, category in checker_owner._CATEGORIES.items()
    }
    expected_categories = {}
    for reason in FinlandActualEnactedFixedDateClosureReason:
        category = _literal_category(reason.name)
        if category == "history_excluded":
            category = "history"
        elif category == "applicability_excluded":
            category = "applicability"
        elif category == "residual_only":
            category = "residual"
        if category not in {"success", "neutral"}:
            expected_categories[reason.value] = category
    assert checker_categories == expected_categories
    assert checker_owner._POPULATION == {
        proposition.value for proposition in FinlandActualEnactedFixedDateClosureProposition
        if proposition.name in _POPULATION_PROPOSITIONS
    }
    assert checker_owner._RELATIONS == {
        proposition.value for proposition in FinlandActualEnactedFixedDateClosureProposition
        if proposition.name in _RELATION_PROPOSITIONS
    }
    assert checker_owner._OBS_ALLOWED == {
        proposition.lower(): frozenset(
            FinlandActualEnactedFixedDateClosureReason[reason].value
            for reason in reasons
        )
        for proposition, reasons in _LITERAL_REASON_GROUPS.items()
    }
    assert checker_owner._NOT_EVALUATED_REASON_BY_PROPOSITION == {
        FinlandActualEnactedFixedDateClosureProposition[cell.proposition]:
        FinlandActualEnactedFixedDateClosureReason[cell.not_evaluated_reason]
        for cell in _PREREQUISITE_CELLS
    }
    assert checker_owner._NOT_EVALUATED_REASONS == frozenset(
        FinlandActualEnactedFixedDateClosureReason[cell.not_evaluated_reason]
        for cell in _PREREQUISITE_CELLS
    )
    assert checker_owner._SUCCESS == {
        reason.value
        for reason in FinlandActualEnactedFixedDateClosureReason
        if _literal_category(reason.name) == "success"
    }


def test_terminal_precedence_is_literal_and_complete(primary_closed: FinlandActualEnactedFixedDateClosedInput) -> None:
    assert _TERMINAL_PRECEDENCE == (
        "invalid", "unavailable", "contradicted", "history_excluded", "applicability_excluded", "included"
    )
    for relation in primary_closed.relations:
        categories = tuple(
            _literal_category(observation.reason_code.name)
            for observation in (*primary_closed.population_observations, *relation.observations)
        )
        assert _literal_terminal_winner(categories) == "included"
    assert len(primary_closed.relations) == 2


def test_all_fifteen_terminal_precedence_pairs_use_distinct_reason_slots(
    primary_closed: FinlandActualEnactedFixedDateClosedInput,
) -> None:
    categories = ("invalid", "unavailable", "contradicted", "history", "applicability", "included")
    global_reasons = {
        "invalid": (
            FinlandActualEnactedFixedDateClosureProposition.CLAIMED_FACT_POPULATION_ROOT,
            FinlandActualEnactedFixedDateClosureReason.STALE_FACT_POPULATION_ROOT,
        ),
        "history": (
            FinlandActualEnactedFixedDateClosureProposition.SELECTED_PLAN_PROFILE,
            FinlandActualEnactedFixedDateClosureReason.PLAN_PROFILE_EXCLUDED,
        ),
        "applicability": (
            FinlandActualEnactedFixedDateClosureProposition.SELECTED_POLICY,
            FinlandActualEnactedFixedDateClosureReason.POLICY_EXCLUDED,
        ),
    }
    local_reasons = {
        "invalid": (
            FinlandActualEnactedFixedDateClosureProposition.FACT_MULTIPLICITY_JOIN,
            FinlandActualEnactedFixedDateClosureReason.FACT_JOIN_WRONG_BOUNDARY_SPECIES,
        ),
        "unavailable": (
            FinlandActualEnactedFixedDateClosureProposition.SOURCE_AVAILABILITY,
            FinlandActualEnactedFixedDateClosureReason.SOURCE_PROJECTION_ABSENT,
        ),
        "contradicted": (
            FinlandActualEnactedFixedDateClosureProposition.LAW_WIDE_DATE_AGREEMENT,
            FinlandActualEnactedFixedDateClosureReason.LAW_WIDE_FIXED_DATE_DISAGREEMENT,
        ),
        "history": (
            FinlandActualEnactedFixedDateClosureProposition.SOURCE_DOMAIN_ADMISSION,
            FinlandActualEnactedFixedDateClosureReason.SOURCE_DOMAIN_EXCLUDED,
        ),
        "applicability": (
            FinlandActualEnactedFixedDateClosureProposition.SELECTED_POLICY,
            FinlandActualEnactedFixedDateClosureReason.POLICY_EXCLUDED,
        ),
    }
    unavailable_prerequisites = {
        FinlandActualEnactedFixedDateClosureProposition.SOURCE_DOMAIN_ADMISSION: FinlandActualEnactedFixedDateClosureReason.SOURCE_DOMAIN_NOT_EVALUATED,
        FinlandActualEnactedFixedDateClosureProposition.SUBJECT_AGREEMENT: FinlandActualEnactedFixedDateClosureReason.SUBJECT_AGREEMENT_NOT_EVALUATED,
        FinlandActualEnactedFixedDateClosureProposition.SOURCE_USE_ROOT_AGREEMENT: FinlandActualEnactedFixedDateClosureReason.SOURCE_USE_ROOT_NOT_EVALUATED,
    }
    relation = primary_closed.relations[0]
    singleton_binding = dataclasses.replace(
        primary_closed.w2a_binding,
        input_member_total=1,
        positive_terminal_total=1,
        non_positive_terminal_total=0,
        upstream_residual_terminal_total=0,
    )
    positive_identity = (relation.terminal.occurrence_id, relation.terminal.replace_action_root)
    row = next(
        candidate
        for candidate in primary_closed.input_crosswalk
        if (candidate.input_ref, candidate.owner_ref) == positive_identity
    )
    for left_index, left in enumerate(categories):
        for right in categories[left_index + 1 :]:
            pair = (left, right)
            global_category = next((category for category in pair if category in global_reasons), None)
            population = tuple(
                dataclasses.replace(item, reason_code=global_reasons[global_category][1])
                if global_category is not None and item.proposition is global_reasons[global_category][0]
                else item
                for item in primary_closed.population_observations
            )
            updates = {
                local_reasons[category][0]: local_reasons[category][1]
                for category in pair
                if category in local_reasons and category != global_category
            }
            if "unavailable" in pair and global_category != "unavailable":
                updates.update(unavailable_prerequisites)
            observations = tuple(
                dataclasses.replace(item, reason_code=updates[item.proposition])
                if item.proposition in updates else item
                for item in relation.observations
            )
            expected_categories = tuple(
                _literal_category(item.reason_code.name)
                for item in (*population, *observations)
            )
            expected_literal = _literal_terminal_winner(expected_categories)
            expected = (
                "history" if expected_literal == "history_excluded"
                else "applicability" if expected_literal == "applicability_excluded"
                else expected_literal
            )
            terminal = _terminal_for_category(relation, expected)
            paired_relation = FinlandActualEnactedFixedDateOccurrenceRelation.from_phase_a(
                terminal=terminal, observations=observations
            )
            coherent = FinlandActualEnactedFixedDateClosedInput.from_phase_a(
                w2a_binding=singleton_binding,
                law_wide_effective_date=primary_closed.law_wide_effective_date,
                fact_population_root=primary_closed.fact_population_root,
                population_observations=population,
                relations=(paired_relation,),
                input_crosswalk=(row,),
                residuals=(),
            )
            _assert_literal_roots(coherent)
            packet = _packet_oracle(coherent)
            assert packet.terminal_categories == (expected,)
            assert type(coherent.relations[0].terminal) is type(terminal)
            result = verify_finland_actual_enacted_fixed_date_plan(
                closed_input=coherent, product=_product(coherent)
            )
            assert type(result) is FinlandActualEnactedFixedDatePlanVerificationAgreement

            forced = copy.deepcopy(coherent)
            lower = pair[1]
            forced_relation = copy.deepcopy(forced.relations[0])
            object.__setattr__(forced_relation, "terminal", _terminal_for_category(relation, lower))
            object.__setattr__(forced, "relations", (forced_relation,))
            old_relation_roots, old_closed_root = _recommit_literal_roots(forced)
            assert old_relation_roots != tuple(item.relation_root for item in forced.relations)
            assert old_closed_root != forced.closed_input_root
            _assert_literal_roots(forced)
            with pytest.raises(
                FinlandActualEnactedFixedDatePlanVerificationInvariantError,
                match=(
                    r"\Aclosed_input\.relations\[0\]\.terminal:"
                    r"terminal precedence disagrees with observations\Z"
                ),
            ):
                verify_finland_actual_enacted_fixed_date_plan(
                    closed_input=forced, product=_product(coherent)
                )


def test_terminal_precedence_assertions_fail_when_checker_guard_disabled(
    primary_closed: FinlandActualEnactedFixedDateClosedInput,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    original = checker_owner._validate_closed
    removed = []

    class RemoveTerminalRejection(ast.NodeTransformer):
        def visit_If(self, node):
            if ast.unparse(node.test) == "not _is_exact(relation.terminal, expected_type)":
                removed.append(node)
                return None
            return self.generic_visit(node)

    tree = RemoveTerminalRejection().visit(ast.parse(inspect.getsource(original)))
    ast.fix_missing_locations(tree)
    assert len(removed) == 1
    namespace = dict(vars(checker_owner))
    exec(compile(tree, "<terminal guard probe>", "exec"), namespace)
    monkeypatch.setattr(checker_owner, "_validate_closed", namespace["_validate_closed"])
    try:
        with pytest.raises((AssertionError, pytest.fail.Exception)):
            test_all_fifteen_terminal_precedence_pairs_use_distinct_reason_slots(primary_closed)
    finally:
        monkeypatch.setattr(checker_owner, "_validate_closed", original)
    test_all_fifteen_terminal_precedence_pairs_use_distinct_reason_slots(primary_closed)


def test_extra_fact_assertion_fails_when_checker_guard_disabled(
    primary_closed: FinlandActualEnactedFixedDateClosedInput,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    original = checker_owner._check_observations
    removed = []

    class RemoveExtraFactRejection(ast.NodeTransformer):
        def visit_If(self, node):
            if any(
                isinstance(item, ast.Constant) and item.value == "extra-fact is residual-only"
                for item in ast.walk(node)
            ):
                removed.append(node)
                return None
            return self.generic_visit(node)

    tree = RemoveExtraFactRejection().visit(ast.parse(inspect.getsource(original)))
    ast.fix_missing_locations(tree)
    assert len(removed) == 1
    namespace = dict(vars(checker_owner))
    exec(compile(tree, "<extra fact guard probe>", "exec"), namespace)
    monkeypatch.setattr(checker_owner, "_check_observations", namespace["_check_observations"])
    try:
        with pytest.raises((AssertionError, pytest.fail.Exception)):
            test_extra_fact_observation_is_residual_only_even_with_invalid_terminal(primary_closed)
    finally:
        monkeypatch.setattr(checker_owner, "_check_observations", original)
    test_extra_fact_observation_is_residual_only_even_with_invalid_terminal(primary_closed)


def test_relation_inventory_is_explicit_and_each_relation_has_witness(primary_closed: FinlandActualEnactedFixedDateClosedInput) -> None:
    assert len(_RELATION_INVENTORY) == 15
    assert tuple(entry.name for entry in _RELATION_INVENTORY) == (
        "SPECIES", "OBSERVATIONS", "PREREQUISITES", "TERMINAL", "DATE",
        "CROSSWALK", "ORDER", "MEMBERSHIP", "REFERENCES", "EMPTY_ARMS",
        "WAVES", "COVERAGE", "ROOTS", "OUTER", "WRITE_REGION",
    )
    assert len({entry.name for entry in _RELATION_INVENTORY}) == len(_RELATION_INVENTORY)
    checker_functions = {
        node.name
        for node in ast.walk(ast.parse(inspect.getsource(checker_owner)))
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) and node.name is not None
    }
    test_functions = {
        node.name
        for node in ast.walk(ast.parse(Path(__file__).read_text(encoding="utf-8")))
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) and node.name is not None
    }
    adversarial_functions = {
        node.name
        for node in ast.walk(
            ast.parse(
                Path(__file__).with_name(
                    "test_fi_actual_enacted_fixed_date_plan_verification_adversarial.py"
                ).read_text(encoding="utf-8")
            )
        )
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) and node.name is not None
    }
    assert all(entry.predicate in checker_functions for entry in _RELATION_INVENTORY)
    assert all(entry.test_symbol in test_functions | adversarial_functions for entry in _RELATION_INVENTORY)
    assert all(entry.rejection_witness and entry.coherent_witness and entry.producer_locus for entry in _RELATION_INVENTORY)
    for relation in primary_closed.relations:
        assert len(relation.observations) == 9
        assert relation.terminal.occurrence_id
        assert relation.relation_root.startswith("sha256:")


def test_permuted_closed_relations_are_a_coherent_alternative(primary_closed: FinlandActualEnactedFixedDateClosedInput) -> None:
    permuted = FinlandActualEnactedFixedDateClosedInput.from_phase_a(
        w2a_binding=primary_closed.w2a_binding,
        law_wide_effective_date=primary_closed.law_wide_effective_date,
        fact_population_root=primary_closed.fact_population_root,
        population_observations=primary_closed.population_observations,
        relations=tuple(reversed(primary_closed.relations)),
        input_crosswalk=primary_closed.input_crosswalk,
        residuals=primary_closed.residuals,
    )
    result = verify_finland_actual_enacted_fixed_date_plan(
        closed_input=permuted, product=_product(permuted)
    )
    assert type(result) is FinlandActualEnactedFixedDatePlanVerificationAgreement


def test_all_eight_prerequisite_iff_cells_have_acceptance_and_loud_corruption(
    primary_closed: FinlandActualEnactedFixedDateClosedInput,
) -> None:
    """Each corrupted fixture first violates one named prerequisite iff.

    A coherent blocked fixture carries the cell's ``not-evaluated`` reason;
    its corruption flips that reason to an evaluated success. The opposite
    corruption marks the unblocked primary relation ``not-evaluated``. Every changed
    observation therefore refreshes its relation root and the encompassing
    closed-input root.  The supplied product remains the coherent product
    from before corruption; its later mismatch is not the witness.
    """
    _assert_literal_roots(primary_closed)
    baseline_product = _product(primary_closed)
    baseline = verify_finland_actual_enacted_fixed_date_plan(closed_input=primary_closed, product=baseline_product)
    assert type(baseline) is FinlandActualEnactedFixedDatePlanVerificationAgreement

    relation = primary_closed.relations[0]
    identity = (relation.terminal.occurrence_id, relation.terminal.replace_action_root)
    positive_row = next(row for row in primary_closed.input_crosswalk if (row.input_ref, row.owner_ref) == identity)
    binding = dataclasses.replace(primary_closed.w2a_binding, input_member_total=1, positive_terminal_total=1, non_positive_terminal_total=0)

    def blocked_case(cell: _PrerequisiteCell) -> FinlandActualEnactedFixedDateClosedInput:
        replacements: dict[str, FinlandActualEnactedFixedDateClosureReason] = {
            cell.proposition: FinlandActualEnactedFixedDateClosureReason[cell.not_evaluated_reason],
        }
        population = primary_closed.population_observations
        positive_row = next(row for row in primary_closed.input_crosswalk if (row.input_ref, row.owner_ref) == identity)
        date: str | None = primary_closed.law_wide_effective_date
        terminal_type: type[FinlandActualEnactedFixedDateOccurrenceTerminal] = UnavailableFixedDateFact
        if cell.proposition in {"SOURCE_AVAILABILITY", "QUALIFICATION_DISPOSITION"}:
            replacements.update({
                "SOURCE_AVAILABILITY": FinlandActualEnactedFixedDateClosureReason.SOURCE_AVAILABILITY_NOT_EVALUATED,
                "SOURCE_DOMAIN_ADMISSION": FinlandActualEnactedFixedDateClosureReason.SOURCE_DOMAIN_NOT_EVALUATED,
                "QUALIFICATION_DISPOSITION": FinlandActualEnactedFixedDateClosureReason.QUALIFICATION_NOT_EVALUATED,
                "FIXED_AUTHORITY_COHERENCE": FinlandActualEnactedFixedDateClosureReason.FIXED_AUTHORITY_NOT_EVALUATED,
                "SUBJECT_AGREEMENT": FinlandActualEnactedFixedDateClosureReason.SUBJECT_AGREEMENT_NOT_EVALUATED,
                "SOURCE_USE_ROOT_AGREEMENT": FinlandActualEnactedFixedDateClosureReason.SOURCE_USE_ROOT_NOT_EVALUATED,
                "LAW_WIDE_DATE_AGREEMENT": FinlandActualEnactedFixedDateClosureReason.LAW_WIDE_DATE_NOT_EVALUATED,
                "FACT_MULTIPLICITY_JOIN": FinlandActualEnactedFixedDateClosureReason.MISSING_FACT,
            })
            date = None
        elif cell.proposition in {"SOURCE_DOMAIN_ADMISSION", "SUBJECT_AGREEMENT", "SOURCE_USE_ROOT_AGREEMENT"}:
            replacements.update({
                "SOURCE_AVAILABILITY": FinlandActualEnactedFixedDateClosureReason.SOURCE_PROJECTION_ABSENT,
                "SOURCE_DOMAIN_ADMISSION": FinlandActualEnactedFixedDateClosureReason.SOURCE_DOMAIN_NOT_EVALUATED,
                "SUBJECT_AGREEMENT": FinlandActualEnactedFixedDateClosureReason.SUBJECT_AGREEMENT_NOT_EVALUATED,
                "SOURCE_USE_ROOT_AGREEMENT": FinlandActualEnactedFixedDateClosureReason.SOURCE_USE_ROOT_NOT_EVALUATED,
            })
        elif cell.proposition in {"FIXED_AUTHORITY_COHERENCE", "LAW_WIDE_DATE_AGREEMENT"}:
            replacements.update({
                "QUALIFICATION_DISPOSITION": FinlandActualEnactedFixedDateClosureReason.QUALIFICATION_ABSENT,
                "FIXED_AUTHORITY_COHERENCE": FinlandActualEnactedFixedDateClosureReason.FIXED_AUTHORITY_NOT_EVALUATED,
                "SUBJECT_AGREEMENT": FinlandActualEnactedFixedDateClosureReason.SUBJECT_AGREEMENT_NOT_EVALUATED,
                "LAW_WIDE_DATE_AGREEMENT": FinlandActualEnactedFixedDateClosureReason.LAW_WIDE_DATE_NOT_EVALUATED,
            })
            date = None
        elif cell.proposition == "OCCURRENCE_PROFILE_ADMISSION":
            replacements.update({
                "OCCURRENCE_PROFILE_ADMISSION": FinlandActualEnactedFixedDateClosureReason.OCCURRENCE_PROFILE_NOT_EVALUATED,
                "SUBJECT_AGREEMENT": FinlandActualEnactedFixedDateClosureReason.SUBJECT_AGREEMENT_NOT_EVALUATED,
                "SOURCE_USE_ROOT_AGREEMENT": FinlandActualEnactedFixedDateClosureReason.SOURCE_USE_ROOT_NOT_EVALUATED,
                "W2A_CHECKED_BINDING": FinlandActualEnactedFixedDateClosureReason.STALE_W2A_BINDING,
            })
            population = tuple(
                dataclasses.replace(item, reason_code=replacements["W2A_CHECKED_BINDING"])
                if item.proposition is FinlandActualEnactedFixedDateClosureProposition.W2A_CHECKED_BINDING else item
                for item in population
            )
            positive_row = dataclasses.replace(positive_row, source_member_order=None)
            terminal_type = InvalidBoundaryInput
        observations = tuple(
            dataclasses.replace(item, reason_code=replacements[item.proposition.name])
            if item.proposition.name in replacements else item
            for item in relation.observations
        )
        terminal = terminal_type(occurrence_id=relation.terminal.occurrence_id, replace_action_root=relation.terminal.replace_action_root)
        blocked_relation = FinlandActualEnactedFixedDateOccurrenceRelation.from_phase_a(terminal=terminal, observations=observations)
        closed = FinlandActualEnactedFixedDateClosedInput.from_phase_a(
            w2a_binding=binding, law_wide_effective_date=date,
            fact_population_root=primary_closed.fact_population_root,
            population_observations=population, relations=(blocked_relation,),
            input_crosswalk=(positive_row,), residuals=(),
        )
        old_relation_roots, old_closed_root = _recommit_literal_roots(closed)
        assert old_relation_roots == tuple(item.relation_root for item in closed.relations)
        assert old_closed_root == closed.closed_input_root
        _assert_literal_roots(closed)
        return closed

    def corrupt_reason(value: FinlandActualEnactedFixedDateClosedInput, proposition: str, reason_name: str) -> FinlandActualEnactedFixedDateClosedInput:
        corrupted = copy.deepcopy(value)
        relation_value = corrupted.relations[0]
        observations = tuple(
            dataclasses.replace(item, reason_code=FinlandActualEnactedFixedDateClosureReason[reason_name])
            if item.proposition.name == proposition else item
            for item in relation_value.observations
        )
        object.__setattr__(relation_value, "observations", observations)
        old_relation_roots, old_closed_root = _recommit_literal_roots(corrupted)
        assert old_relation_roots != tuple(item.relation_root for item in corrupted.relations)
        assert old_closed_root != corrupted.closed_input_root
        _assert_literal_roots(corrupted)
        return corrupted

    for cell in _PREREQUISITE_CELLS:
        unblocked = verify_finland_actual_enacted_fixed_date_plan(
            closed_input=primary_closed, product=baseline_product
        )
        assert type(unblocked) is FinlandActualEnactedFixedDatePlanVerificationAgreement
        blocked = blocked_case(cell)
        accepted = verify_finland_actual_enacted_fixed_date_plan(closed_input=blocked, product=_product(blocked))
        assert type(accepted) is FinlandActualEnactedFixedDatePlanVerificationAgreement
        expected = (
            f"closed_input.relations[0].{cell.proposition.lower()}:"
            "not-evaluated reason disagrees with prerequisites"
        )
        with pytest.raises(FinlandActualEnactedFixedDatePlanVerificationInvariantError, match=rf"\A{re.escape(expected)}\Z"):
            verify_finland_actual_enacted_fixed_date_plan(
                closed_input=corrupt_reason(
                    blocked, cell.proposition, _SUCCESS_REASON_BY_PROPOSITION[cell.proposition]
                ),
                product=_product(blocked),
            )
        with pytest.raises(FinlandActualEnactedFixedDatePlanVerificationInvariantError, match=rf"\A{re.escape(expected)}\Z"):
            verify_finland_actual_enacted_fixed_date_plan(
                closed_input=corrupt_reason(primary_closed, cell.proposition, cell.not_evaluated_reason),
                product=baseline_product,
            )


def test_six_literal_date_cells_have_three_coherent_and_three_rejected_forms(
    primary_closed: FinlandActualEnactedFixedDateClosedInput,
) -> None:
    """Pin date presence/reason coupling independently of terminal choice.

    The three rejected forms begin with a coherent relation/closed fixture and
    then violate the date presence/reason relation. The changed closed-input
    root is refreshed; the relation root remains coherent, so the checker
    date diagnostic is the first witness rather than constructor rejection or
    a later product mismatch.
    """
    relation = primary_closed.relations[0]
    date_proposition = FinlandActualEnactedFixedDateClosureProposition.LAW_WIDE_DATE_AGREEMENT
    identity = (relation.terminal.occurrence_id, relation.terminal.replace_action_root)
    row = next(candidate for candidate in primary_closed.input_crosswalk if (candidate.input_ref, candidate.owner_ref) == identity)
    binding = dataclasses.replace(primary_closed.w2a_binding, input_member_total=1, positive_terminal_total=1, non_positive_terminal_total=0)

    def with_date_reason(source_relation: FinlandActualEnactedFixedDateOccurrenceRelation, reason: FinlandActualEnactedFixedDateClosureReason) -> FinlandActualEnactedFixedDateOccurrenceRelation:
        observations = tuple(
            dataclasses.replace(item, reason_code=reason) if item.proposition is date_proposition else item
            for item in source_relation.observations
        )
        return FinlandActualEnactedFixedDateOccurrenceRelation.from_phase_a(terminal=source_relation.terminal, observations=observations)

    def singleton(date: str | None, source_relation: FinlandActualEnactedFixedDateOccurrenceRelation, reason: FinlandActualEnactedFixedDateClosureReason) -> FinlandActualEnactedFixedDateClosedInput:
        closed = FinlandActualEnactedFixedDateClosedInput.from_phase_a(
            w2a_binding=binding, law_wide_effective_date=date,
            fact_population_root=primary_closed.fact_population_root,
            population_observations=primary_closed.population_observations,
            relations=(with_date_reason(source_relation, reason),), input_crosswalk=(row,), residuals=(),
        )
        old_relation_roots, old_closed_root = _recommit_literal_roots(closed)
        assert old_relation_roots == tuple(item.relation_root for item in closed.relations)
        assert old_closed_root == closed.closed_input_root
        _assert_literal_roots(closed)
        return closed

    valid = (
        _DateCell(primary_closed.law_wide_effective_date, relation, FinlandActualEnactedFixedDateClosureReason.LAW_WIDE_FIXED_DATE_AGREES),
        _DateCell(None, _relation_with_category(relation, "unavailable"), FinlandActualEnactedFixedDateClosureReason.LAW_WIDE_FIXED_DATE_UNAVAILABLE),
        _DateCell(primary_closed.law_wide_effective_date, _relation_with_category(relation, "contradicted"), FinlandActualEnactedFixedDateClosureReason.LAW_WIDE_FIXED_DATE_DISAGREEMENT),
    )
    for cell in valid:
        closed = singleton(cell.effective_date, cell.relation, cell.reason)
        agreement = verify_finland_actual_enacted_fixed_date_plan(closed_input=closed, product=_product(closed))
        assert type(agreement) is FinlandActualEnactedFixedDatePlanVerificationAgreement

    invalid = (
        _DateCell(None, relation, FinlandActualEnactedFixedDateClosureReason.LAW_WIDE_FIXED_DATE_AGREES),
        _DateCell(primary_closed.law_wide_effective_date, _relation_with_category(relation, "unavailable"), FinlandActualEnactedFixedDateClosureReason.LAW_WIDE_FIXED_DATE_UNAVAILABLE),
        _DateCell(None, _relation_with_category(relation, "contradicted"), FinlandActualEnactedFixedDateClosureReason.LAW_WIDE_FIXED_DATE_DISAGREEMENT),
    )
    for cell in invalid:
        coherent = (
            _DateCell(primary_closed.law_wide_effective_date, relation, FinlandActualEnactedFixedDateClosureReason.LAW_WIDE_FIXED_DATE_AGREES)
            if cell.reason is FinlandActualEnactedFixedDateClosureReason.LAW_WIDE_FIXED_DATE_AGREES
            else _DateCell(None, _relation_with_category(relation, "unavailable"), FinlandActualEnactedFixedDateClosureReason.LAW_WIDE_FIXED_DATE_UNAVAILABLE)
            if cell.reason is FinlandActualEnactedFixedDateClosureReason.LAW_WIDE_FIXED_DATE_UNAVAILABLE
            else _DateCell(primary_closed.law_wide_effective_date, _relation_with_category(relation, "contradicted"), FinlandActualEnactedFixedDateClosureReason.LAW_WIDE_FIXED_DATE_DISAGREEMENT)
        )
        coherent_closed = singleton(coherent.effective_date, coherent.relation, coherent.reason)
        product = _product(coherent_closed)
        old_closed_root = coherent_closed.closed_input_root
        object.__setattr__(coherent_closed, "law_wide_effective_date", cell.effective_date)
        _recommit_literal_roots(coherent_closed)
        assert old_closed_root != coherent_closed.closed_input_root
        _assert_literal_roots(coherent_closed)
        expected = (
            "law_wide_effective_date:"
            "date presence disagrees with evaluated reason"
        )
        with pytest.raises(FinlandActualEnactedFixedDatePlanVerificationInvariantError, match=rf"\A{re.escape(expected)}\Z"):
            verify_finland_actual_enacted_fixed_date_plan(closed_input=coherent_closed, product=product)


def test_prerequisite_relation_assertions_fail_when_checker_guard_disabled(
    primary_closed: FinlandActualEnactedFixedDateClosedInput,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    original = checker_owner._validate_prerequisites

    def disabled(*args: object, **kwargs: object) -> None:
        return None

    monkeypatch.setattr(checker_owner, "_validate_prerequisites", disabled)
    try:
        with pytest.raises((AssertionError, pytest.fail.Exception)):
            test_all_eight_prerequisite_iff_cells_have_acceptance_and_loud_corruption(primary_closed)
    finally:
        monkeypatch.setattr(checker_owner, "_validate_prerequisites", original)
    test_all_eight_prerequisite_iff_cells_have_acceptance_and_loud_corruption(primary_closed)


def test_date_relation_assertions_fail_when_checker_guard_disabled(
    primary_closed: FinlandActualEnactedFixedDateClosedInput,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    original = checker_owner._validate_date

    def disabled(*args: object, **kwargs: object) -> None:
        return None

    monkeypatch.setattr(checker_owner, "_validate_date", disabled)
    try:
        with pytest.raises((AssertionError, pytest.fail.Exception)):
            test_six_literal_date_cells_have_three_coherent_and_three_rejected_forms(primary_closed)
    finally:
        monkeypatch.setattr(checker_owner, "_validate_date", original)
    test_six_literal_date_cells_have_three_coherent_and_three_rejected_forms(primary_closed)


def _matrix_row(focal: str, total: int, outer: str) -> _MatrixCell:
    feasible = total > 0 and (
        (total == 1 and ((focal in {"included", "history", "applicability"} and outer in {"P", "U"}) or (focal == "unavailable" and outer == "U") or (focal == "contradicted" and outer == "C") or (focal == "invalid" and outer == "U")))
        or (total == 2 and ((focal in {"included", "history", "applicability"} and outer in {"P", "U", "C"}) or (focal in {"unavailable", "invalid"} and outer in {"U", "C"}) or (focal == "contradicted" and outer == "C")))
    )
    reason = None if feasible else (
        "no terminal can inhabit an empty positive denominator"
        if total == 0
        else "singleton outer class is incompatible with focal terminal"
        if total == 1
        else "multiple-terminal outer precedence is incompatible with focal terminal"
    )
    return _MatrixCell(focal_terminal=focal, positive_total=total, outer=outer, feasible=feasible, impossible_reason=reason)


def test_terminal_outer_matrix_has_specified_23_31_partition() -> None:
    cells = tuple(
        _matrix_row(focal, total, outer)
        for focal in ("included", "history", "applicability", "unavailable", "contradicted", "invalid")
        for total in (0, 1, 2)
        for outer in ("P", "U", "C")
    )
    assert len(cells) == 54
    assert sum(cell.feasible for cell in cells) == 23
    assert sum(not cell.feasible for cell in cells) == 31


def test_empty_positive_controls_cover_produced_and_unavailable(
    primary_closed: FinlandActualEnactedFixedDateClosedInput,
) -> None:
    for outer in ("P", "U"):
        closed = build_closed_case(primary_closed, focal_terminal="included", positive_total=0, outer=outer)
        product = _product(closed)
        packet = _packet_oracle(closed)
        assert packet.positive_total == 0
        assert packet.terminal_categories == ()
        assert packet.outer == outer
        agreement = verify_finland_actual_enacted_fixed_date_plan(closed_input=closed, product=product)
        assert type(agreement) is FinlandActualEnactedFixedDatePlanVerificationAgreement


@pytest.mark.parametrize(
    "cell",
    [_matrix_row(focal, total, outer) for focal in ("included", "history", "applicability", "unavailable", "contradicted", "invalid") for total in (0, 1, 2) for outer in ("P", "U", "C")],
)
def test_realized_54_cell_terminal_outer_matrix(
    primary_closed: FinlandActualEnactedFixedDateClosedInput,
    cell: _MatrixCell,
) -> None:
    focal, total, outer, feasible = cell.focal_terminal, cell.positive_total, cell.outer, cell.feasible
    if total == 0:
        assert not feasible
        assert cell.impossible_reason == "no terminal can inhabit an empty positive denominator"
        return
    if total == 2 and len(primary_closed.relations) < 2:
        pytest.skip("matrix requires the two-member primary witness")
    closed = build_closed_case(primary_closed, focal_terminal=focal, positive_total=total, outer=outer)
    product = _product(closed)
    result = verify_finland_actual_enacted_fixed_date_plan(closed_input=closed, product=product)
    assert type(result) is FinlandActualEnactedFixedDatePlanVerificationAgreement
    packet = _packet_oracle(closed)
    observed_categories = tuple(_terminal_category(relation.terminal) for relation in closed.relations)
    assert packet.terminal_categories == observed_categories
    assert packet.positive_total == total
    assert focal in packet.terminal_categories
    actual_outer = _outer_result(product)
    assert actual_outer == packet.outer
    if feasible:
        assert actual_outer == outer
    else:
        # An impossible advertised cell must remain a coherent account with
        # its literal outer result, never be manufactured as a disagreement.
        assert actual_outer != outer
        assert cell.impossible_reason is not None
