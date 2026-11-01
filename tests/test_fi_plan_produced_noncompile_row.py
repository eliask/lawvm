"""Produced source-compilation plans reject a noncompile row disposition.

The row membership, population, and account roots are recomputed and the
plan outcome stays PRODUCED, so agreement cannot come from a stale root.
"""

from dataclasses import replace

import pytest

from lawvm.finland.compiler_source_selection.construct_process_handoff import (
    construct_selected_compiler_source_process_handoff,
)
from lawvm.finland.compiler_source_selection.process_handoff import (
    SelectedHandoffReady,
    evaluate_selected_process_handoff_gates,
    seed_selected_compilation_binding,
)
from lawvm.finland.corpus import get_corpus, get_corpus_store
from lawvm.finland.helpers import _fi_label_postprocessor
from lawvm.finland.source_compilation_plan import (
    FinlandAmendmentSourcePlanDisposition,
    FinlandSourceCompilationPlanCheckOutcome,
    check_finland_source_compilation_plan,
    checked_plan_membership_ref_for,
    construct_finland_amendment_vertical_plan,
)
from lawvm.finland.compiler_source_selection.check_selection import (
    _recomputed_selected_set_root,
)
from lawvm.finland.compiler_source_selection.selection import (
    RequirementSelectionTerminal,
    _decision_root,
)
from lawvm.finland.source_compilation_plan.plan_account import (
    FinlandAmendmentVerticalPlanOutcome,
    compute_plan_account_root,
    compute_plan_row_population_root,
)
from lawvm.finland.source_compilation_plan.plan_subject import compute_plan_subject_root
from lawvm.finland.source_compilation_plan.plan_member import (
    FinlandAmendmentSourcePlanMember,
    plan_row_root_for,
)
from lawvm.finland.statute import StatuteContext
from lawvm.finland.strict_profile import default_finland_strict_profile

_NONCOMPILE_DISPOSITIONS = (
    FinlandAmendmentSourcePlanDisposition.SOURCE_INPUT_UNAVAILABLE,
    FinlandAmendmentSourcePlanDisposition.SOURCE_INPUT_CONTRADICTED,
    FinlandAmendmentSourcePlanDisposition.WITHHELD_BY_COMPILATION_POLICY,
    FinlandAmendmentSourcePlanDisposition.WITHHELD_BY_SOURCE_DEPENDENCY,
)


def _parent_context(parent_id: str) -> StatuteContext:
    corpus = get_corpus()
    parent_xml = corpus.read_source(parent_id)
    if parent_xml is None:
        pytest.skip(f"parent {parent_id} not present in local farchive")
    return StatuteContext.from_xml(parent_xml, _fi_label_postprocessor)


def _require_bundle(amendment_id: str, parent_id: str):
    store = get_corpus_store()
    bundle = construct_selected_compiler_source_process_handoff(
        store, amendment_id=amendment_id, parent_id=parent_id
    )
    if bundle is None:
        pytest.skip(f"no selected-family bundle for {amendment_id}→{parent_id}")
    return bundle


def _ready_plan(amendment_id: str, parent_id: str):
    bundle = _require_bundle(amendment_id, parent_id)
    ctx = _parent_context(parent_id)
    binding = seed_selected_compilation_binding(
        bundle, amendment_id=amendment_id, parent_id=parent_id
    )
    gate = evaluate_selected_process_handoff_gates(
        binding=binding,
        amendment_id=amendment_id,
        parent_id=parent_id,
        ctx=ctx,
        strict_profile=default_finland_strict_profile(),
        expression_source_pair=None,
        expression_source_gap=None,
    )
    if type(gate) is not SelectedHandoffReady:
        pytest.fail(f"expected Ready, got {type(gate)}: {getattr(gate, 'detail', None)}")
    plan = construct_finland_amendment_vertical_plan(
        bundle=bundle, ready=gate, binding=binding
    )
    plan_check = check_finland_source_compilation_plan(
        bundle=bundle, plan_account=plan, binding=binding, ready=gate
    )
    assert plan_check.outcome is FinlandSourceCompilationPlanCheckOutcome.AGREED
    return bundle, binding, gate, plan, plan_check


def _row_with_disposition(plan, row, disposition: FinlandAmendmentSourcePlanDisposition):
    membership = checked_plan_membership_ref_for(
        plan_subject_root=plan.subject.plan_subject_root,
        requirement_id=row.requirement_id,
        disposition=disposition,
        selected_use_root=row.selected_use_root,
        read_account_root=row.read_account_root,
        compiler_input_root=row.compiler_input_root,
    )
    return FinlandAmendmentSourcePlanMember(
        requirement_id=row.requirement_id,
        disposition=disposition,
        selected_use_root=row.selected_use_root,
        read_account_root=row.read_account_root,
        compiler_input_root=row.compiler_input_root,
        checked_plan_membership_ref=membership,
        plan_row_root=plan_row_root_for(
            requirement_id=row.requirement_id,
            disposition=disposition,
            selected_use_root=row.selected_use_root,
            read_account_root=row.read_account_root,
            compiler_input_root=row.compiler_input_root,
            checked_plan_membership_ref=membership,
        ),
    )


def _produced_plan_with_rows(plan, rows):
    row_pop = compute_plan_row_population_root(rows)
    return replace(
        plan,
        rows=rows,
        outcome=FinlandAmendmentVerticalPlanOutcome.PRODUCED,
        checked_plan_row_population_root=row_pop,
        checked_plan_account_root=compute_plan_account_root(
            plan_subject_root=plan.subject.plan_subject_root,
            checked_plan_row_population_root=row_pop,
            inter_source_account_root=plan.inter_source.account_root,
            outcome=FinlandAmendmentVerticalPlanOutcome.PRODUCED,
            policy_footing=plan.policy_footing,
        ),
    )


def test_produced_plan_noncompile_row_contradicts_with_recomputed_roots() -> None:
    bundle, binding, gate, plan, plan_check = _ready_plan("2026/87", "2023/127")
    assert plan.outcome is FinlandAmendmentVerticalPlanOutcome.PRODUCED
    assert plan.rows
    assert all(
        row.disposition is FinlandAmendmentSourcePlanDisposition.COMPILE_AMENDMENT_SOURCE
        for row in plan.rows
    )
    agreed = check_finland_source_compilation_plan(
        bundle=bundle, plan_account=plan, binding=binding, ready=gate
    )
    assert agreed.outcome is FinlandSourceCompilationPlanCheckOutcome.AGREED
    assert agreed.violations == ()
    assert plan_check.outcome is FinlandSourceCompilationPlanCheckOutcome.AGREED

    requirement_id = plan.rows[0].requirement_id
    for disposition in _NONCOMPILE_DISPOSITIONS:
        rows = tuple(
            _row_with_disposition(plan, row, disposition) if index == 0 else row
            for index, row in enumerate(plan.rows)
        )
        hostile = _produced_plan_with_rows(plan, rows)
        assert hostile.outcome is FinlandAmendmentVerticalPlanOutcome.PRODUCED
        assert hostile.rows[0].disposition is disposition
        check = check_finland_source_compilation_plan(
            bundle=bundle, plan_account=hostile, binding=binding, ready=gate
        )
        assert (
            check.outcome is FinlandSourceCompilationPlanCheckOutcome.CONTRADICTED
        ), disposition
        assert check.violations == (
            f"produced_plan_noncompile_row:{requirement_id}",
        ), disposition


def _false_no_eligible_selection(computation, *, recompute_roots: bool):
    row = computation.account.requirement_rows[0]
    false_row = replace(
        row,
        terminal=RequirementSelectionTerminal.NO_ELIGIBLE,
        eligible_revision_keys=(),
        selected_amendment_id=None,
        selected_revision_id=None,
        content_digest=None,
    )
    decision = computation.account.selection_decision_root
    selected_set = computation.selected_set
    set_root = computation.account.selected_set_root
    if recompute_roots:
        decision = _decision_root(
            computation.requirement_set.claim.profile_id,
            computation.universe_population_root,
            (false_row,),
        )
        assert selected_set is not None
        selected_set = replace(selected_set, selection_decision_root=decision)
        set_root = _recomputed_selected_set_root(
            profile_id=selected_set.profile_id,
            tip_pin=selected_set.tip_pin,
            universe_population_root=computation.universe_population_root,
            selection_decision_root=decision,
            uses=selected_set.selected_uses,
        )
        selected_set = replace(selected_set, selected_set_root=set_root)
    account = replace(
        computation.account,
        requirement_rows=(false_row,),
        selection_decision_root=decision,
        selected_set_root=set_root,
        declared_requirement_count=1,
        selected_count=0,
        no_eligible_count=1,
        ambiguous_count=0,
        contradicted_count=0,
        universe_refused_count=0,
    )
    return replace(computation, account=account, selected_set=selected_set)


def _plan_following_selection(plan, computation):
    selected = computation.selected_set
    assert selected is not None
    subject = plan.subject
    subject_root = compute_plan_subject_root(
        profile_id=subject.profile_id,
        claim_root=subject.claim_root,
        selected_set_root=selected.selected_set_root,
        selection_decision_root=selected.selection_decision_root,
        selected_read_population_root=subject.selected_read_population_root,
        selected_input_population_root=subject.selected_input_population_root,
        compilation_horizon_id=subject.compilation_horizon_id,
        inter_source_dependency_account_root=(
            subject.inter_source_dependency_account_root
        ),
        policy_exclusion_population_root=subject.policy_exclusion_population_root,
        effective_policy_fingerprint=subject.effective_policy_fingerprint,
    )
    rebound = replace(
        plan,
        subject=replace(
            subject,
            selected_set_root=selected.selected_set_root,
            selection_decision_root=selected.selection_decision_root,
            plan_subject_root=subject_root,
        ),
    )
    rows = tuple(
        _row_with_disposition(rebound, row, row.disposition) for row in plan.rows
    )
    return _produced_plan_with_rows(rebound, rows)


def test_plan_checker_refuses_false_selection_row_before_compilation() -> None:
    """Complete-subject plan checker. This is not a served-statute result.

    The selected set and the plan-facing roots stay the honest values while
    one selection row and its counts change. A second candidate recomputes
    those roots so the refusal is the selection relation.
    """
    bundle, binding, gate, plan, _plan_check = _ready_plan("2026/87", "2023/127")
    retained = _false_no_eligible_selection(
        bundle.selection_computation, recompute_roots=False
    )
    retained_bundle = replace(bundle, selection_computation=retained)
    retained_check = check_finland_source_compilation_plan(
        bundle=retained_bundle,
        plan_account=plan,
        binding=binding,
        ready=gate,
    )
    assert (
        retained_check.outcome
        is FinlandSourceCompilationPlanCheckOutcome.CONTRADICTED
    )
    assert "selection:row_terminal_mismatch" in retained_check.violations
    assert "selection:row_population_mismatch" in retained_check.violations
    assert "selected_set_root_mismatch" not in retained_check.violations
    assert "selection_decision_root_mismatch" not in retained_check.violations

    recomputed = _false_no_eligible_selection(
        bundle.selection_computation, recompute_roots=True
    )
    recomputed_bundle = replace(bundle, selection_computation=recomputed)
    followed = _plan_following_selection(plan, recomputed)
    recomputed_check = check_finland_source_compilation_plan(
        bundle=recomputed_bundle,
        plan_account=followed,
        binding=binding,
        ready=gate,
    )
    assert (
        recomputed_check.outcome
        is FinlandSourceCompilationPlanCheckOutcome.CONTRADICTED
    )
    assert "selection:row_terminal_mismatch" in recomputed_check.violations
    assert "selection:decision_root_mismatch" in recomputed_check.violations
    assert "selected_set_root_mismatch" not in recomputed_check.violations
    assert "selection_decision_root_mismatch" not in recomputed_check.violations
    assert "plan_subject_root_mismatch" not in recomputed_check.violations
    assert "plan_account_root_mismatch" not in recomputed_check.violations
