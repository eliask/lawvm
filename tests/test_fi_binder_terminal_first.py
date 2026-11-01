"""Terminal-first exact-prestate binding.

Selection follows the binding terminal.  One eligible row does not authorize
a selected root while a relevant unavailable row is still in the denominator.
"""

import copy
from dataclasses import replace

import pytest

from lawvm.core.ir import IRNode
from lawvm.core.promotion_chain_carriers.state_snapshot import (
    ImmutableIRStateSnapshot,
)
from lawvm.core.semantic_types import IRNodeKind
from lawvm.finland.amendment_member_effect import (
    FinlandAmendmentMemberEffect,
    FinlandAmendmentMemberEffectPopulation,
)
from lawvm.finland.compiler_source_selection.construct_process_handoff import (
    construct_selected_compiler_source_process_handoff,
)
from lawvm.finland.corpus import get_corpus
from lawvm.finland.exact_prestate_binding import (
    FinlandExactPrestateBinding,
    FinlandExactPrestateBindingTerminal,
    FinlandExactPrestateEligibilityTerminal,
    FinlandExactPrestateTargetPredicateDisposition,
    FinlandPlannedExactSectionReplaceSubject,
    bind_finland_exact_prestate,
)
from lawvm.finland.exact_prestate_binding_check import (
    check_finland_exact_prestate_binding,
)
from lawvm.finland.helpers import _fi_label_postprocessor
from lawvm.finland.phase_local_admission import (
    FinlandReplaceAttemptPopulation,
    FinlandReplaceAttemptTerminal,
)
from lawvm.finland.process_pipeline import process_muutoslaki
from lawvm.finland.process_request import ProcessAmendmentRequest
from lawvm.finland.process_result_builder import ProcessAmendmentSinks
from lawvm.finland.source_formula_carriage import (
    FinlandSourceFormulaOccurrenceRequest,
)
from lawvm.finland.statute import ReplayState, StatuteContext
from lawvm.finland.strict_profile import default_finland_strict_profile
from lawvm.finland.structural_replace_transition import (
    FinlandStructuralReplaceTransitionComputation,
    FinlandStructuralReplaceTransitionPopulation,
    TransitionRejected,
    TransitionUnavailable,
    TransitionWithheld,
    _build_finland_structural_replace_transition,
)

_ZERO_HASH = "sha256:" + ("00" * 32)
_PLANNED: tuple[FinlandPlannedExactSectionReplaceSubject, FinlandAmendmentMemberEffect] | None = None


def _subject_member() -> tuple[
    FinlandPlannedExactSectionReplaceSubject,
    FinlandAmendmentMemberEffect,
]:
    global _PLANNED
    if _PLANNED is None:
        _PLANNED = _load_subject_member()
    return _PLANNED


def _load_subject_member() -> tuple[
    FinlandPlannedExactSectionReplaceSubject,
    FinlandAmendmentMemberEffect,
]:
    corpus = get_corpus()
    parent_xml = corpus.read_source("2023/127")
    if parent_xml is None:
        pytest.skip("data/finlex.farchive not present; skipping real FI path")
    handoff = construct_selected_compiler_source_process_handoff(
        corpus,
        amendment_id="2026/87",
        parent_id="2023/127",
    )
    if handoff is None:
        pytest.skip("no selected-family bundle for 2026/87→2023/127")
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
            source_formula_occurrence_request=(FinlandSourceFormulaOccurrenceRequest.exact_2026_87_to_2023_127()),
            compiler_source_handoff=handoff,
            strict_profile=default_finland_strict_profile(),
        ),
        ProcessAmendmentSinks(
            source_formula_occurrence_results_out=[],
            member_effect_populations_out=member_populations,
            replace_attempt_populations_out=attempts,
            structural_replace_transition_populations_out=transitions,
        ),
    )
    assert len(member_populations) == len(transitions) == 1
    return (
        transitions[0].computations[0].subject,
        member_populations[0].members[0],
    )


def _section(label: str, text: str) -> IRNode:
    return IRNode(
        kind=IRNodeKind.SECTION,
        label=label,
        text=text,
        children=(),
    )


def _body(*children: IRNode) -> IRNode:
    return IRNode(
        kind=IRNodeKind.BODY,
        label=None,
        text="",
        children=children,
    )


def _bind(
    subject: FinlandPlannedExactSectionReplaceSubject,
    member: FinlandAmendmentMemberEffect,
    tree: IRNode,
) -> FinlandExactPrestateBinding:
    binding = bind_finland_exact_prestate(
        subject=subject,
        member=member,
        affected_work_id=subject.plan_member.affected_work_id,
        immediate_state=tree,
        state_revision=0,
        attempt_order=subject.plan_member.source_member_order,
    )
    check_finland_exact_prestate_binding(
        binding,
        prestate_snapshot=ImmutableIRStateSnapshot(exclusively_owned_root=tree),
        planning_envelope=binding.planning_envelope,
    )
    return binding


def _transition(
    subject: FinlandPlannedExactSectionReplaceSubject,
    member: FinlandAmendmentMemberEffect,
    tree: IRNode,
) -> tuple[str, FinlandStructuralReplaceTransitionComputation, IRNode | None]:
    before_root = ImmutableIRStateSnapshot(exclusively_owned_root=tree).snapshot_root
    computation, next_state = _build_finland_structural_replace_transition(
        subject=subject,
        member=member,
        attempt_order=subject.plan_member.source_member_order,
        affected_work_id=subject.plan_member.affected_work_id,
        immediate_state=tree,
        state_revision=0,
        admission_mode="observe",
        e2_capture=None,
        attempt_account_out=None,
        live_witness_out=None,
    )
    return before_root, computation, next_state


def _relevant_unavailable_body(label: str) -> IRNode:
    """One exact section plus the same label under an unlabeled chapter.

    The chapter has no legal address text, so that section is a relevant
    unavailable row rather than a second eligible target.
    """

    return _body(
        _section(label, "kept"),
        IRNode(
            kind=IRNodeKind.CHAPTER,
            label=None,
            text="",
            children=(_section(label, "unaddressed"),),
        ),
    )


def test_one_eligible_and_one_relevant_unavailable_does_not_select() -> None:
    subject, member = _subject_member()
    tree = _relevant_unavailable_body(member.label)
    before_root, computation, next_state = _transition(subject, member, tree)
    binding = computation.attempt.binding
    check_finland_exact_prestate_binding(
        binding,
        prestate_snapshot=computation.before_snapshot,
        planning_envelope=binding.planning_envelope,
    )

    assert type(computation.result) is TransitionUnavailable
    assert computation.result.reason_codes == ("binding_unavailable",)
    assert computation.attempt.terminal is FinlandReplaceAttemptTerminal.UNAVAILABLE
    assert binding.terminal is FinlandExactPrestateBindingTerminal.BINDING_UNAVAILABLE
    assert binding.selected_candidate is None
    assert binding.occupancy_root == _ZERO_HASH
    assert len(binding.candidate_population) == 2
    eligible = tuple(
        row
        for row in binding.candidate_population
        if row.eligibility_terminal is FinlandExactPrestateEligibilityTerminal.ELIGIBLE
    )
    unavailable = tuple(
        row
        for row in binding.candidate_population
        if row.eligibility_terminal is FinlandExactPrestateEligibilityTerminal.UNAVAILABLE
    )
    assert len(eligible) == 1
    assert len(unavailable) == 1
    assert eligible[0].resolved_path == (("section", member.label),)
    assert unavailable[0].resolved_path is None
    assert (
        unavailable[0].source_target_predicate_disposition
        is FinlandExactPrestateTargetPredicateDisposition.CANONICAL_ADDRESS_UNAVAILABLE
    )
    assert binding.prestate_snapshot_root == before_root
    assert computation.result.outcome.before_state_root == before_root
    assert computation.result.outcome.after_state_root == before_root
    assert next_state is tree
    assert ImmutableIRStateSnapshot(exclusively_owned_root=tree).snapshot_root == before_root
    assert tree.children[0].text == "kept"

    with pytest.raises(
        ValueError,
        match="non-selected terminals cannot carry a selected candidate",
    ):
        replace(binding, selected_candidate=eligible[0])


def test_exactly_one_eligible_candidate_is_selected() -> None:
    subject, member = _subject_member()
    tree = _body(_section(member.label, "only"))
    binding = _bind(subject, member, tree)
    assert binding.terminal is FinlandExactPrestateBindingTerminal.BINDING_EXACTLY_ONE
    assert binding.selected_candidate is not None
    assert len(binding.candidate_population) == 1
    assert binding.selected_candidate.candidate_root == binding.candidate_population[0].candidate_root
    assert binding.occupancy_root != _ZERO_HASH


def test_zero_eligible_candidates_retain_the_denominator() -> None:
    subject, member = _subject_member()
    tree = _body(_section("1", "other"), _section("2", "other"))
    assert member.label not in {"1", "2"}
    before_root, computation, next_state = _transition(subject, member, tree)
    binding = computation.attempt.binding
    assert binding.terminal is FinlandExactPrestateBindingTerminal.BINDING_NO_ELIGIBLE_CANDIDATE
    assert binding.selected_candidate is None
    assert len(binding.candidate_population) == 2
    assert all(
        row.eligibility_terminal is FinlandExactPrestateEligibilityTerminal.REJECTED_BY_EXACT_PREDICATE
        for row in binding.candidate_population
    )
    assert type(computation.result) is TransitionRejected
    assert next_state is tree
    assert computation.result.outcome.before_state_root == before_root
    assert computation.result.outcome.after_state_root == before_root


def test_multiple_eligible_candidates_stay_unselected() -> None:
    subject, member = _subject_member()
    tree = _body(
        _section(member.label, "same"),
        _section(member.label, "same"),
    )
    before_root, computation, next_state = _transition(subject, member, tree)
    binding = computation.attempt.binding
    assert binding.terminal is FinlandExactPrestateBindingTerminal.BINDING_WITHHELD_AMBIGUOUS
    assert binding.selected_candidate is None
    assert len(binding.candidate_population) == 2
    assert all(
        row.eligibility_terminal is FinlandExactPrestateEligibilityTerminal.ELIGIBLE
        for row in binding.candidate_population
    )
    assert type(computation.result) is TransitionWithheld
    assert next_state is tree
    assert computation.result.outcome.after_state_root == before_root
