"""Exact-prestate denominator and fresh admission evidence."""

import copy
from dataclasses import replace
from pathlib import Path

import pytest

from lawvm.core.frozen_values import FrozenDict
from lawvm.core.ir import IRNode
from lawvm.core.promotion_chain_carriers.state_snapshot import (
    ImmutableIRStateSnapshot,
)
from lawvm.core.semantic_types import IRNodeKind
from lawvm.finland.amendment_member_effect import (
    FinlandAmendmentMemberEffect,
    FinlandAmendmentMemberEffectPopulation,
)
from lawvm.finland.corpus import get_corpus
from lawvm.finland.exact_prestate_binding import (
    FinlandExactPrestateBindingTerminal,
    FinlandExactPrestateEligibilityTerminal,
    FinlandExactPrestateTargetPredicateDisposition,
    FinlandPlannedExactSectionReplaceSubject,
    FinlandExactPrestateBinding,
    bind_finland_exact_prestate,
)
from lawvm.finland.exact_prestate_binding_check import (
    check_finland_exact_prestate_binding,
)
from lawvm.finland.helpers import _fi_label_postprocessor
from lawvm.finland.phase_local_admission import (
    FinlandAdmissionAttemptTerminal,
    FinlandReplaceAttemptPopulation,
    FinlandReplaceAttemptTerminal,
    _admit_bound_attempt,
)
from lawvm.finland.phase_local_admission_check import (
    check_finland_replace_attempt_population,
)
from lawvm.finland.process_pipeline import process_muutoslaki
from lawvm.finland.process_request import ProcessAmendmentRequest
from lawvm.finland.process_result_builder import ProcessAmendmentSinks
from lawvm.finland.source_formula_carriage import (
    FinlandSourceFormulaOccurrenceRequest,
)
from lawvm.finland.statute import ReplayState, StatuteContext
from lawvm.finland.structural_replace_transition import (
    FinlandStructuralReplaceTransitionPopulation,
)


def _request() -> FinlandSourceFormulaOccurrenceRequest:
    return FinlandSourceFormulaOccurrenceRequest.exact_2026_87_to_2023_127()


def _production() -> tuple[
    FinlandAmendmentMemberEffectPopulation,
    FinlandReplaceAttemptPopulation,
    FinlandStructuralReplaceTransitionPopulation,
    IRNode,
]:
    corpus = get_corpus()
    parent_xml = corpus.read_source("2023/127")
    if parent_xml is None:
        pytest.skip("data/finlex.farchive not present; skipping real FI path")
    context = StatuteContext.from_xml(parent_xml, _fi_label_postprocessor)
    member_populations: list[FinlandAmendmentMemberEffectPopulation] = []
    attempts: list[FinlandReplaceAttemptPopulation] = []
    transitions: list[FinlandStructuralReplaceTransitionPopulation] = []
    process_muutoslaki(
        ProcessAmendmentRequest(
            amendment_id="2026/87",
            state=ReplayState(ir=copy.deepcopy(context.base_ir)),
            ctx=context,
            replay_mode="legal_pit",
            parent_id="2023/127",
            corpus=corpus,
            source_formula_occurrence_request=_request(),
        ),
        ProcessAmendmentSinks(
            source_formula_occurrence_results_out=[],
            member_effect_populations_out=member_populations,
            replace_attempt_populations_out=attempts,
            structural_replace_transition_populations_out=transitions,
        ),
    )
    assert len(member_populations) == len(attempts) == len(transitions) == 1
    return (
        member_populations[0],
        attempts[0],
        transitions[0],
        copy.deepcopy(context.base_ir),
    )


def _subject_member() -> tuple[
    FinlandPlannedExactSectionReplaceSubject,
    FinlandAmendmentMemberEffect,
    IRNode,
]:
    population, _attempts, transitions, tree = _production()
    return transitions.computations[0].subject, population.members[0], tree


def _section(label: str | None, text: str = "text") -> IRNode:
    return IRNode(
        kind=IRNodeKind.SECTION,
        label=label,
        text=text,
        children=(),
    )


def _bind(
    subject: FinlandPlannedExactSectionReplaceSubject,
    member: FinlandAmendmentMemberEffect,
    tree: IRNode | None,
    *,
    snapshot: ImmutableIRStateSnapshot | None = None,
) -> FinlandExactPrestateBinding:
    return bind_finland_exact_prestate(
        subject=subject,
        member=member,
        affected_work_id=subject.plan_member.affected_work_id,
        immediate_state=tree,
        state_revision=0,
        attempt_order=0,
        prestate_snapshot=snapshot,
    )


def test_production_attempts_bind_checked_subjects_and_admit_fresh() -> None:
    _population, attempts, transitions, _tree = _production()
    check_finland_replace_attempt_population(attempts)
    assert tuple(item.label for item in attempts.attempts) == ("3", "4")
    for attempt, computation in zip(
        attempts.attempts,
        transitions.computations,
        strict=True,
    ):
        assert attempt.subject == computation.subject
        assert attempt.binding.subject == computation.subject
        assert (
            attempt.binding.terminal
            is FinlandExactPrestateBindingTerminal.BINDING_EXACTLY_ONE
        )
        assert attempt.admission_attempt is not None
        assert (
            attempt.admission_attempt.terminal
            is FinlandAdmissionAttemptTerminal.ADMITTED
        )
        assert attempt.admission_attempt.subject == computation.subject
        assert (
            attempt.terminal
            is FinlandReplaceAttemptTerminal.APPLIED_CANDIDATE_SELECTED
        )
        assert not attempt.authorizes_mutation
        assert not attempt.admission_attempt.authorizes_mutation


def test_fresh_admission_preserves_negative_species_and_precedence() -> None:
    population, attempts, transitions, _tree = _production()
    subject = transitions.computations[0].subject
    member = population.members[0]
    exact = attempts.attempts[0].binding
    admitted = _admit_bound_attempt(
        subject=subject,
        member=member,
        binding=exact,
        mode="observe",
    )
    assert admitted.terminal is FinlandAdmissionAttemptTerminal.ADMITTED

    empty = IRNode(kind=IRNodeKind.BODY, label=None, text="", children=())
    rejected = _admit_bound_attempt(
        subject=subject,
        member=member,
        binding=_bind(subject, member, empty),
        mode="observe",
    )
    assert rejected.terminal is FinlandAdmissionAttemptTerminal.REJECTED

    label = subject.plan_member.write_region.address.path[-1][1]
    duplicate = IRNode(
        kind=IRNodeKind.BODY,
        label=None,
        text="",
        children=(_section(label), _section(label)),
    )
    withheld_binding = _bind(subject, member, duplicate)
    withheld = _admit_bound_attempt(
        subject=subject,
        member=member,
        binding=withheld_binding,
        mode="observe",
    )
    assert withheld.terminal is FinlandAdmissionAttemptTerminal.WITHHELD

    unavailable = _admit_bound_attempt(
        subject=subject,
        member=member,
        binding=_bind(subject, member, None),
        mode="observe",
    )
    assert unavailable.terminal is FinlandAdmissionAttemptTerminal.UNAVAILABLE

    contradictory = copy.copy(withheld_binding)
    object.__setattr__(
        contradictory,
        "subject",
        transitions.computations[1].subject,
    )
    contradicted = _admit_bound_attempt(
        subject=subject,
        member=member,
        binding=contradictory,
        mode="observe",
    )
    assert contradicted.terminal is FinlandAdmissionAttemptTerminal.CONTRADICTED
    assert "planned_subject_binding_join" in contradicted.required_proofs
    assert "exact_prestate_candidate_selected" in contradicted.required_proofs


def test_complete_denominator_retains_nonmatching_rows() -> None:
    subject, member, _tree = _subject_member()
    body = IRNode(
        kind=IRNodeKind.BODY,
        label=None,
        text="",
        children=(_section("1"), _section("3"), _section("9")),
    )
    binding = _bind(subject, member, body)
    check_finland_exact_prestate_binding(
        binding,
        prestate_snapshot=ImmutableIRStateSnapshot(exclusively_owned_root=body),
        planning_envelope=binding.planning_envelope,
    )
    assert len(binding.candidate_population) == 3
    assert (
        sum(
            item.eligibility_terminal
            is FinlandExactPrestateEligibilityTerminal.ELIGIBLE
            for item in binding.candidate_population
        )
        == 1
    )
    assert (
        binding.terminal
        is FinlandExactPrestateBindingTerminal.BINDING_EXACTLY_ONE
    )


def test_address_bearing_chapter_scope_is_retained_but_not_eligible() -> None:
    subject, member, _tree = _subject_member()
    body = IRNode(
        kind=IRNodeKind.BODY,
        label=None,
        text="",
        children=(
            IRNode(
                kind=IRNodeKind.CHAPTER,
                label="9",
                text="",
                children=(_section("3"),),
            ),
        ),
    )
    binding = _bind(subject, member, body)
    assert (
        binding.terminal
        is FinlandExactPrestateBindingTerminal.BINDING_NO_ELIGIBLE_CANDIDATE
    )
    assert len(binding.candidate_population) == 1
    row = binding.candidate_population[0]
    assert row.resolved_path == (("chapter", "9"), ("section", "3"))
    assert (
        row.source_target_predicate_disposition
        is FinlandExactPrestateTargetPredicateDisposition
        .REJECTED_CANONICAL_SCOPE_MISMATCH
    )
    assert (
        row.eligibility_terminal
        is FinlandExactPrestateEligibilityTerminal.REJECTED_BY_EXACT_PREDICATE
    )


def test_transparent_hcontainer_preserves_top_level_target_address() -> None:
    subject, member, _tree = _subject_member()
    body = IRNode(
        kind=IRNodeKind.BODY,
        label=None,
        text="",
        children=(
            IRNode(
                kind=IRNodeKind.HCONTAINER,
                label=None,
                text="",
                children=(_section("3"),),
            ),
        ),
    )
    binding = _bind(subject, member, body)
    assert (
        binding.terminal
        is FinlandExactPrestateBindingTerminal.BINDING_EXACTLY_ONE
    )
    assert binding.selected_candidate is not None
    assert binding.selected_candidate.resolved_path == (("section", "3"),)
    assert (
        binding.selected_candidate.source_target_predicate_disposition
        is FinlandExactPrestateTargetPredicateDisposition.EXACT_MATCH
    )


def test_no_match_is_rejected_with_complete_rows() -> None:
    subject, member, _tree = _subject_member()
    body = IRNode(
        kind=IRNodeKind.BODY,
        label=None,
        text="",
        children=(_section("1"), _section("2")),
    )
    binding = _bind(subject, member, body)
    assert (
        binding.terminal
        is FinlandExactPrestateBindingTerminal.BINDING_NO_ELIGIBLE_CANDIDATE
    )
    assert len(binding.candidate_population) == 2
    assert binding.selected_candidate is None


def test_true_empty_body_is_computed_not_unavailable() -> None:
    subject, member, _tree = _subject_member()
    body = IRNode(kind=IRNodeKind.BODY, label=None, text="", children=())
    binding = _bind(subject, member, body)
    assert binding.candidate_population == ()
    assert (
        binding.terminal
        is FinlandExactPrestateBindingTerminal.BINDING_NO_ELIGIBLE_CANDIDATE
    )
    assert binding.planning_envelope is not None


def test_wrong_kind_does_not_become_a_section_candidate() -> None:
    subject, member, _tree = _subject_member()
    body = IRNode(
        kind=IRNodeKind.BODY,
        label=None,
        text="",
        children=(
            IRNode(
                kind=IRNodeKind.SUBSECTION,
                label="3",
                text="wrong kind",
                children=(),
            ),
        ),
    )
    binding = _bind(subject, member, body)
    assert binding.candidate_population == ()
    assert (
        binding.terminal
        is FinlandExactPrestateBindingTerminal.BINDING_NO_ELIGIBLE_CANDIDATE
    )


def test_equal_duplicate_targets_are_distinct_and_withheld() -> None:
    subject, member, _tree = _subject_member()
    target = _section("3", "same")
    body = IRNode(
        kind=IRNodeKind.BODY,
        label=None,
        text="",
        children=(copy.deepcopy(target), copy.deepcopy(target)),
    )
    binding = _bind(subject, member, body)
    assert (
        binding.terminal
        is FinlandExactPrestateBindingTerminal.BINDING_WITHHELD_AMBIGUOUS
    )
    assert len(binding.candidate_population) == 2
    assert (
        binding.candidate_population[0].target_subtree_root
        == binding.candidate_population[1].target_subtree_root
    )
    assert (
        binding.candidate_population[0].snapshot_local_coordinate
        != binding.candidate_population[1].snapshot_local_coordinate
    )


def test_unlabeled_section_retains_an_ineligible_denominator_row() -> None:
    subject, member, _tree = _subject_member()
    body = IRNode(
        kind=IRNodeKind.BODY,
        label=None,
        text="",
        children=(_section("3"), _section(None)),
    )
    binding = _bind(subject, member, body)
    assert len(binding.candidate_population) == 2
    unlabeled = binding.candidate_population[1]
    assert unlabeled.label is None
    assert unlabeled.resolved_path is None
    assert (
        unlabeled.eligibility_terminal
        is FinlandExactPrestateEligibilityTerminal.REJECTED_BY_EXACT_PREDICATE
    )


def test_supplied_stale_snapshot_is_binding_unavailable() -> None:
    subject, member, tree = _subject_member()
    stale_tree = replace(tree, attrs=FrozenDict({"stale": "yes"}))
    stale = ImmutableIRStateSnapshot(exclusively_owned_root=stale_tree)
    binding = _bind(subject, member, tree, snapshot=stale)
    assert (
        binding.terminal
        is FinlandExactPrestateBindingTerminal.BINDING_UNAVAILABLE
    )
    assert "differs" in binding.detail


def test_unavailable_immediate_state_has_no_fabricated_snapshot() -> None:
    subject, member, _tree = _subject_member()
    binding = _bind(subject, member, None)
    assert (
        binding.terminal
        is FinlandExactPrestateBindingTerminal.BINDING_UNAVAILABLE
    )
    assert binding.prestate_snapshot_root == "sha256:" + ("00" * 32)
    assert binding.planning_envelope is None


def test_payload_snapshot_is_closed_against_caller_alias_mutation() -> None:
    subject, _member, _tree = _subject_member()
    root = subject.payload_snapshot.snapshot_root
    detached = subject.payload_snapshot.to_ir_node()
    object.__setattr__(detached, "text", "caller mutation")
    assert subject.payload_snapshot.snapshot_root == root
    assert subject.payload_snapshot.recompute_root() == root
    assert subject.payload_snapshot.to_ir_node().text != "caller mutation"


def test_planned_envelope_has_no_planless_origin_or_membership_branch() -> None:
    subject, member, tree = _subject_member()
    binding = _bind(subject, member, tree)
    envelope = binding.planning_envelope
    assert envelope is not None
    assert envelope.subject == subject
    assert not hasattr(envelope, "origin")
    assert not hasattr(envelope, "plan_membership_status")
    source = Path("src/lawvm/finland/exact_prestate_binding.py").read_text(
        encoding="utf-8"
    )
    assert "FinlandExactPrestateEnvelopeOrigin" not in source
    assert "FinlandExactPrestatePlanMembershipStatus" not in source


def test_binding_and_admission_checkers_remain_independent_of_producer_helpers() -> None:
    binding_source = Path(
        "src/lawvm/finland/exact_prestate_binding_check.py"
    ).read_text(encoding="utf-8")
    admission_source = Path(
        "src/lawvm/finland/phase_local_admission_check.py"
    ).read_text(encoding="utf-8")
    assert "bind_finland_exact_prestate(" not in binding_source
    assert "_admit_bound_attempt(" not in admission_source
