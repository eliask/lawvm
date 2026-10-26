"""Finland source-plan membership + amendment source-unit composition.

Native primary/replication through the public process path, plus relational
hostiles for plan selected-use/read binding, unit closed evidence, ordinary
remainder denominator, and public shadow retention. Observation-only S0 —
does not claim programme complete or later redirect.
"""


import copy
from dataclasses import replace

import pytest

from lawvm.finland.amendment_source_unit import (
    FinlandAmendmentUnitClosedEvidence,
    FinlandAmendmentUnitCompilationCheckOutcome,
    FinlandAmendmentUnitCompilationCheckResult,
    FinlandAmendmentUnitCompilationOutcome,
    FinlandAmendmentUnitIncumbentComparisonOutcome,
    check_finland_amendment_whole_section_replace_compilation,
    label_scope_for_profile,
)
from lawvm.finland.compiler_source_selection import (
    FI_AMENDMENT_INSTRUCTION_W3A_PRIMARY_V0,
    FI_AMENDMENT_INSTRUCTION_W3A_REPLICATION_V0,
    SelectedSourceCompilationOutcome,
)
from lawvm.finland.compiler_source_selection.construct_process_handoff import (
    construct_selected_compiler_source_process_handoff,
)
from lawvm.finland.compiler_source_selection.process_handoff import (
    SelectedHandoffGateRefusal,
    SelectedHandoffReady,
    evaluate_selected_process_handoff_gates,
    seed_selected_compilation_binding,
)
from lawvm.finland.corpus import get_corpus, get_corpus_store
from lawvm.finland.helpers import _fi_label_postprocessor
from lawvm.finland.process_pipeline import process_muutoslaki
from lawvm.finland.process_request import ProcessAmendmentRequest
from lawvm.finland.process_result_builder import (
    FinlandProcessPhaseResult,
    ProcessAmendmentSinks,
)
from lawvm.finland.source_compilation_plan import (
    FinlandAmendmentSourcePlanDisposition,
    FinlandAmendmentVerticalOrdinaryRemainderOutcome,
    FinlandAmendmentVerticalShadowObservation,
    FinlandSourceCompilationPlanCheckOutcome,
    check_finland_amendment_vertical_ordinary_remainder_v0,
    check_finland_source_compilation_plan,
    checked_plan_membership_ref_for,
    construct_finland_amendment_vertical_plan,
    construct_finland_amendment_vertical_plan_from_refusal,
)
from lawvm.finland.source_compilation_plan.inter_source_dependency import (
    build_source_only_inter_source_dependency_account,
)
from lawvm.finland.source_compilation_plan.plan_account import (
    FinlandAmendmentVerticalPlanOutcome,
    compute_plan_account_root,
    compute_plan_row_population_root,
)
from lawvm.finland.source_compilation_plan.plan_member import (
    FinlandAmendmentSourcePlanMember,
    plan_row_root_for,
)
from lawvm.finland.source_formula_carriage import (
    FINLAND_SOURCE_FORMULA_LABELS,
    FinlandSourceFormulaOccurrenceRequest,
)
from lawvm.finland.statute import ReplayState, StatuteContext
from lawvm.finland.strict_profile import default_finland_strict_profile


def _formula_request(amendment_id: str, parent_id: str, labels: tuple[str, ...]):
    return FinlandSourceFormulaOccurrenceRequest.exact_whole_section_replace(
        affecting_work_id=amendment_id,
        affected_work_id=parent_id,
        labels=labels,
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


def _process_public(
    *,
    amendment_id: str,
    parent_id: str,
    bundle,
    labels: tuple[str, ...] | None,
):
    ctx = _parent_context(parent_id)
    sinks = ProcessAmendmentSinks(
        member_effect_populations_out=[],
        source_formula_occurrence_results_out=[],
        selected_compiler_source_compilation_accounts_out=[],
        amendment_vertical_shadow_observations_out=[],
    )
    result = process_muutoslaki(
        ProcessAmendmentRequest(
            amendment_id=amendment_id,
            state=ReplayState(ir=copy.deepcopy(ctx.base_ir)),
            ctx=ctx,
            replay_mode="legal_pit",
            parent_id=parent_id,
            corpus=get_corpus(),
            strict_profile=default_finland_strict_profile(),
            compiler_source_handoff=bundle,
            source_formula_occurrence_request=(
                None
                if labels is None
                else _formula_request(amendment_id, parent_id, labels)
            ),
        ),
        sinks=sinks,
    )
    return result, sinks


def _shadow_from_result(result) -> FinlandAmendmentVerticalShadowObservation:
    assert type(result) is FinlandProcessPhaseResult
    assert result.amendment_vertical_shadow_observations
    return result.amendment_vertical_shadow_observations[0]


def _rebuild_row(*, plan, row, selected_use_root, read_account_root, compiler_input_root):
    membership = checked_plan_membership_ref_for(
        plan_subject_root=plan.subject.plan_subject_root,
        requirement_id=row.requirement_id,
        disposition=row.disposition,
        selected_use_root=selected_use_root,
        read_account_root=read_account_root,
        compiler_input_root=compiler_input_root,
    )
    return FinlandAmendmentSourcePlanMember(
        requirement_id=row.requirement_id,
        disposition=row.disposition,
        selected_use_root=selected_use_root,
        read_account_root=read_account_root,
        compiler_input_root=compiler_input_root,
        checked_plan_membership_ref=membership,
        plan_row_root=plan_row_root_for(
            requirement_id=row.requirement_id,
            disposition=row.disposition,
            selected_use_root=selected_use_root,
            read_account_root=read_account_root,
            compiler_input_root=compiler_input_root,
            checked_plan_membership_ref=membership,
        ),
    )


def _capture_unit_check_closed_evidence(
    monkeypatch: pytest.MonkeyPatch,
    *,
    amendment_id: str,
    parent_id: str,
    labels: tuple[str, ...],
):
    """Run public process and capture the closed evidence supplied to the unit checker."""
    import lawvm.finland.amendment_source_unit.check_whole_section_replace_compilation as unit_mod

    real = unit_mod.check_finland_amendment_whole_section_replace_compilation
    captured: dict = {}

    def _wrap(**kwargs):
        captured["kwargs"] = kwargs
        captured["closed_evidence"] = kwargs.get("closed_evidence")
        return real(**kwargs)

    monkeypatch.setattr(
        unit_mod,
        "check_finland_amendment_whole_section_replace_compilation",
        _wrap,
    )
    bundle = _require_bundle(amendment_id, parent_id)
    result, sinks = _process_public(
        amendment_id=amendment_id,
        parent_id=parent_id,
        bundle=bundle,
        labels=labels,
    )
    assert "closed_evidence" in captured
    closed = captured["closed_evidence"]
    assert type(closed) is FinlandAmendmentUnitClosedEvidence
    assert closed.is_complete
    return result, sinks, captured, closed


def _elig_helpers():
    import importlib.util
    from pathlib import Path

    path = Path(__file__).resolve().parent / "test_fi_parser_denominator_eligibility.py"
    spec = importlib.util.spec_from_file_location(
        "fi_parser_denominator_eligibility_helpers",
        path,
    )
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _primary_complete_subject(monkeypatch: pytest.MonkeyPatch):
    """Honest primary plan/unit products with complete closed evidence."""
    elig = _elig_helpers()
    bundle, binding, gate, plan, plan_check = _ready_plan("2026/87", "2023/127")
    result, sinks, captured, closed = _capture_unit_check_closed_evidence(
        monkeypatch,
        amendment_id="2026/87",
        parent_id="2023/127",
        labels=FINLAND_SOURCE_FORMULA_LABELS,
    )
    shadow = _shadow_from_result(result)
    assert shadow.unit_check is not None
    assert (
        shadow.unit_check.outcome
        is FinlandAmendmentUnitCompilationCheckOutcome.AGREED
    )
    capture = elig.capture_checked_subject_products(
        monkeypatch, "2026/87", "2023/127", FINLAND_SOURCE_FORMULA_LABELS
    )
    return {
        "bundle": bundle,
        "binding": binding,
        "gate": gate,
        "plan": plan,
        "plan_check": plan_check,
        "result": result,
        "sinks": sinks,
        "captured_kwargs": captured["kwargs"],
        "closed": closed,
        "shadow": shadow,
        "capture": capture,
        "elig": elig,
    }


def _unit_check_with(
    *,
    subject: dict,
    closed: FinlandAmendmentUnitClosedEvidence,
    producer_value=None,
    producer_account=None,
):
    kwargs = subject["captured_kwargs"]
    return check_finland_amendment_whole_section_replace_compilation(
        plan_account=kwargs["plan_account"],
        plan_check=kwargs["plan_check"],
        ready=kwargs["ready"],
        input_computation=kwargs["input_computation"],
        owned_bytes=kwargs["owned_bytes"],
        source_witness=kwargs["source_witness"],
        producer_value=(
            kwargs["producer_value"] if producer_value is None else producer_value
        ),
        producer_account=(
            kwargs["producer_account"]
            if producer_account is None
            else producer_account
        ),
        requirement_id=kwargs["requirement_id"],
        closed_evidence=closed,
    )


def _denominator_with_reversed_labels(original):
    """Reverse the sole expression's ordered number tuple (e.g. 3,4 → 4,3)."""
    from lawvm.finland.johtolause.source_expression_denominator import (
        SourceExpressionDenominatorRecorder,
    )

    assert len(original.expressions) == 1
    (unit,) = original.expressions
    reversed_draft = replace(
        unit.draft,
        numbers=tuple(reversed(unit.draft.numbers)),
    )
    recorder = SourceExpressionDenominatorRecorder(
        source_hash=original.source_hash,
        parser_token_count=original.parser_token_count,
    )
    for action in original.actions:
        recorder.record_verb_group(action)
    recorder.record_expression(
        reversed_draft,
        action=unit.action,
        sentinel_continuation_span=unit.sentinel_continuation_span,
    )
    return recorder.finish(
        parser_lane=original.parser_lane.value,
        parse_error=None,
        residual_kinds=(),
    )


def _checked_agreements_for_reversed(capture, denominator):
    """Rebuild receiving/eligibility for reversed labels (not capture.labels)."""
    from lawvm.finland.johtolause.api import ClauseParserEvidenceTape
    from lawvm.finland.johtolause.source_expression_denominator_check import (
        SourceExpressionDenominatorAgreement,
        check_source_expression_denominator,
    )
    from lawvm.finland.parser_denominator_eligibility import (
        EligibleExactWholeSectionReplace,
        classify_finland_parser_denominator_eligibility,
    )
    from lawvm.finland.parser_denominator_eligibility_check import (
        FinlandParserDenominatorEligibilityAgreement,
        check_finland_parser_denominator_eligibility,
    )
    from lawvm.finland.parser_denominator_receiving import (
        build_finland_parser_denominator_receiving_relation,
        retain_finland_parser_denominator_emitted_account_check,
    )
    from lawvm.finland.parser_denominator_receiving_check import (
        FinlandParserDenominatorReceivingAgreement,
        check_finland_parser_denominator_receiving,
    )

    parse_result = replace(
        capture.parse_result,
        source_expression_denominator=denominator,
    )
    denom_verdict = check_source_expression_denominator(
        denominator,
        parser_input_text=parse_result.parser_input_text,
    )
    assert type(denom_verdict) is SourceExpressionDenominatorAgreement
    emitted = retain_finland_parser_denominator_emitted_account_check(denom_verdict)
    acquisition = capture.acquisition
    lane = acquisition.acquisition
    raw_bytes = acquisition.source_model.source_bytes
    assert type(raw_bytes) is bytes
    relation = build_finland_parser_denominator_receiving_relation(
        raw_source_bytes=raw_bytes,
        acquired_clause_text=acquisition.johto,
        acquisition_raw_clause_text=lane.decision.chosen_operative_text,
        acquisition_preamble_text=lane.preamble_text,
        acquisition_selected_lane=lane.decision.selected_lane,
        selection=acquisition.operative_clause_selection,
        received_denominator=denominator,
        parse_result=parse_result,
        emitted_account_check=emitted,
        affecting_work_id=capture.amendment_id,
        affected_work_id=capture.parent_id,
    )
    evidence = parse_result.parser_evidence
    assert type(evidence) is ClauseParserEvidenceTape
    receiving = check_finland_parser_denominator_receiving(
        relation,
        raw_source_bytes=raw_bytes,
        acquired_clause_text=acquisition.johto,
        acquisition_raw_clause_text=lane.decision.chosen_operative_text,
        acquisition_preamble_text=lane.preamble_text,
        acquisition_selected_lane=lane.decision.selected_lane,
        selection=acquisition.operative_clause_selection,
        received_denominator=denominator,
        parser_input_text=parse_result.parser_input_text,
        normalized_parser_text=evidence.parser_text,
        parser_tokens=evidence.parser_tokens,
        normalization_rule_ids=evidence.normalization_rule_ids,
        emitted_account_check=emitted,
        affecting_work_id=capture.amendment_id,
        affected_work_id=capture.parent_id,
    )
    assert type(receiving) is FinlandParserDenominatorReceivingAgreement
    eligibility_account = classify_finland_parser_denominator_eligibility(
        denominator,
        receiving_relation_root=receiving.relation_root,
        selection_disposition=receiving.selection_disposition,
        affecting_work_id=capture.amendment_id,
        affected_work_id=capture.parent_id,
    )
    eligibility = check_finland_parser_denominator_eligibility(
        eligibility_account,
        denominator=denominator,
        receiving_relation_root=receiving.relation_root,
        selection_disposition=receiving.selection_disposition,
        affecting_work_id=capture.amendment_id,
        affected_work_id=capture.parent_id,
    )
    assert type(eligibility) is FinlandParserDenominatorEligibilityAgreement
    eligible = tuple(
        terminal
        for terminal in eligibility.account.terminals
        if type(terminal) is EligibleExactWholeSectionReplace
    )
    assert eligible
    return receiving, eligibility


@pytest.mark.parametrize(
    ("amendment_id", "parent_id", "requirement_set"),
    [
        ("2026/87", "2023/127", FI_AMENDMENT_INSTRUCTION_W3A_PRIMARY_V0),
        ("2026/100", "2024/716", FI_AMENDMENT_INSTRUCTION_W3A_REPLICATION_V0),
    ],
)
def test_s0_native_plan_and_unit_through_production_entry(
    amendment_id: str,
    parent_id: str,
    requirement_set,
) -> None:
    bundle = _require_bundle(amendment_id, parent_id)
    labels = label_scope_for_profile(requirement_set.claim.profile_id)
    result, sinks = _process_public(
        amendment_id=amendment_id,
        parent_id=parent_id,
        bundle=bundle,
        labels=labels,
    )
    shadow = _shadow_from_result(result)
    assert sinks.amendment_vertical_shadow_observations_out
    assert shadow.plan_check is not None
    assert (
        shadow.plan_check.outcome is FinlandSourceCompilationPlanCheckOutcome.AGREED
    )
    assert shadow.unit_check is not None
    assert (
        shadow.unit_check.outcome
        is FinlandAmendmentUnitCompilationCheckOutcome.AGREED
    )
    assert shadow.ordinary_remainder_account is not None
    assert (
        shadow.ordinary_remainder_account.outcome
        is FinlandAmendmentVerticalOrdinaryRemainderOutcome.PASS
    )
    assert shadow.incumbent_comparison_account is not None
    # Unit-owned redirect computes no incumbent product; retain REFUSED
    # rather than self-comparing unit roots as incumbent agreement.
    assert (
        shadow.incumbent_comparison_account.outcome
        is FinlandAmendmentUnitIncumbentComparisonOutcome.REFUSED
    )
    assert shadow.incumbent_comparison_account.incumbent_compiled_account_root is None
    assert shadow.incumbent_comparison_account.incumbent_population_root is None
    accounts = result.selected_compiler_source_compilation_accounts
    assert accounts
    assert accounts[0].outcome is SelectedSourceCompilationOutcome.CONSUMED


def test_s0_handoff_retains_selection_computation() -> None:
    bundle = _require_bundle("2026/87", "2023/127")
    assert bundle.selection_computation.selected_set is not None
    assert (
        bundle.selection_computation.universe_population_root
        == bundle.pinned_universe.population_root
    )


def test_s0_plan_rejects_primary_bundle_with_replication_ready() -> None:
    primary_bundle, _pb, _pg, _pp, _pc = _ready_plan("2026/87", "2023/127")
    _rb, replication_binding, replication_ready, _rp, _rc = _ready_plan(
        "2026/100", "2024/716"
    )
    mismatched = construct_finland_amendment_vertical_plan(
        bundle=primary_bundle,
        ready=replication_ready,
        binding=replication_binding,
    )
    check = check_finland_source_compilation_plan(
        bundle=primary_bundle,
        plan_account=mismatched,
        binding=replication_binding,
        ready=replication_ready,
    )
    assert check.outcome is FinlandSourceCompilationPlanCheckOutcome.CONTRADICTED
    assert check.violations


def test_s0_plan_rejects_forged_selected_use_and_read_roots() -> None:
    bundle, binding, gate, plan, _ = _ready_plan("2026/87", "2023/127")
    row = plan.rows[0]
    forged_use = "sha256:" + ("ab" * 32)
    forged_read = "sha256:" + ("cd" * 32)
    forged_row = _rebuild_row(
        plan=plan,
        row=row,
        selected_use_root=forged_use,
        read_account_root=forged_read,
        compiler_input_root=row.compiler_input_root,
    )
    row_pop = compute_plan_row_population_root((forged_row,))
    # Forge only row roots; subject stays honest so the row/chain mismatch is
    # the discriminating signal against binding + selected-set reconstruction.
    hostile = replace(
        plan,
        rows=(forged_row,),
        checked_plan_row_population_root=row_pop,
        checked_plan_account_root=compute_plan_account_root(
            plan_subject_root=plan.subject.plan_subject_root,
            checked_plan_row_population_root=row_pop,
            inter_source_account_root=plan.inter_source.account_root,
            outcome=plan.outcome,
            policy_footing=plan.policy_footing,
        ),
    )
    check = check_finland_source_compilation_plan(
        bundle=bundle, plan_account=hostile, binding=binding, ready=gate
    )
    assert check.outcome is FinlandSourceCompilationPlanCheckOutcome.CONTRADICTED
    assert any("selected_use" in v or "read" in v for v in check.violations)


def test_s0_plan_rejects_empty_closure_evidence_root() -> None:
    bundle, binding, gate, plan, _ = _ready_plan("2026/87", "2023/127")
    hostile_inter = replace(plan.inter_source, closure_evidence_root="")
    hostile = replace(plan, inter_source=hostile_inter)
    check = check_finland_source_compilation_plan(
        bundle=bundle, plan_account=hostile, binding=binding, ready=gate
    )
    assert check.outcome is FinlandSourceCompilationPlanCheckOutcome.CONTRADICTED
    assert any("closure_evidence" in v for v in check.violations)


def test_s0_plan_rejects_wrong_exclusion_policy_and_omitted_row() -> None:
    bundle, binding, gate, plan, _ = _ready_plan("2026/87", "2023/127")
    wrong = build_source_only_inter_source_dependency_account(
        profile_id="fi_amendment_instruction_w3a_replication_v0",
        selected_input_root=gate.selected_input.input_root,
    )
    hostile = replace(
        plan,
        inter_source=wrong,
        checked_plan_account_root=compute_plan_account_root(
            plan_subject_root=plan.subject.plan_subject_root,
            checked_plan_row_population_root=plan.checked_plan_row_population_root,
            inter_source_account_root=wrong.account_root,
            outcome=plan.outcome,
            policy_footing=plan.policy_footing,
        ),
    )
    check = check_finland_source_compilation_plan(
        bundle=bundle, plan_account=hostile, binding=binding, ready=gate
    )
    assert check.outcome is FinlandSourceCompilationPlanCheckOutcome.CONTRADICTED

    empty_rows = replace(
        plan,
        rows=(),
        checked_plan_row_population_root=compute_plan_row_population_root(()),
        checked_plan_account_root=compute_plan_account_root(
            plan_subject_root=plan.subject.plan_subject_root,
            checked_plan_row_population_root=compute_plan_row_population_root(()),
            inter_source_account_root=plan.inter_source.account_root,
            outcome=plan.outcome,
            policy_footing=plan.policy_footing,
        ),
    )
    omitted = check_finland_source_compilation_plan(
        bundle=bundle, plan_account=empty_rows, binding=binding, ready=gate
    )
    assert omitted.outcome is FinlandSourceCompilationPlanCheckOutcome.CONTRADICTED
    assert any("omitted" in v or "conservation" in v for v in omitted.violations)


def test_s0_unit_guard_liveness_on_public_process_path(monkeypatch: pytest.MonkeyPatch) -> None:
    import lawvm.finland.amendment_source_unit.check_whole_section_replace_compilation as unit_mod
    from lawvm.finland.compiler_source_selection.selected_compilation_failure import (
        SelectedCompilerSourceCompilationFailure,
    )

    calls = {"n": 0}

    def _boom(
        *,
        label_scope: tuple[str, ...],
        closed_evidence: FinlandAmendmentUnitClosedEvidence,
    ) -> list[str]:
        calls["n"] += 1
        raise RuntimeError("formula_subject_predicates_must_be_reached")

    monkeypatch.setattr(
        unit_mod,
        "_formula_subject_composition_predicates",
        _boom,
    )
    bundle = _require_bundle("2026/87", "2023/127")
    with pytest.raises(
        (RuntimeError, SelectedCompilerSourceCompilationFailure)
    ):
        _process_public(
            amendment_id="2026/87",
            parent_id="2023/127",
            bundle=bundle,
            labels=FINLAND_SOURCE_FORMULA_LABELS,
        )
    assert calls["n"] >= 1


def test_s0_complete_evidence_formula_composition_hostiles(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Astra complete-evidence probes: formula required, sole footing, ordered join."""
    subject = _primary_complete_subject(monkeypatch)
    closed = subject["closed"]
    elig = subject["elig"]
    capture = subject["capture"]
    honest = _unit_check_with(subject=subject, closed=closed)
    assert honest.outcome is FinlandAmendmentUnitCompilationCheckOutcome.AGREED
    assert closed.is_complete
    assert closed.formula_account is not None

    # Absent formula_account alone → incomplete evidence; non-positive.
    missing_formula = FinlandAmendmentUnitClosedEvidence(
        receiving_agreement=closed.receiving_agreement,
        eligibility_agreement=closed.eligibility_agreement,
        formula_account=None,
    )
    assert not missing_formula.is_complete
    missing_check = _unit_check_with(subject=subject, closed=missing_formula)
    assert (
        missing_check.outcome
        is not FinlandAmendmentUnitCompilationCheckOutcome.AGREED
    )
    assert any("closed_evidence" in v for v in missing_check.violations)

    original = closed.receiving_agreement.relation.received_denominator

    # Second eligible expression must not bypass sole-MUUTTAA footing.
    extra_expr = elig._denominator_with_footing_extra(original, extra="expression")
    _pr, recv_x, elig_x, _t = elig._checked_agreements_for_denominator(
        capture, extra_expr
    )
    # Matching helper looks for capture.labels; extra expression 99 still keeps
    # the primary terminal. Force via the rebuilt agreements even if helper
    # picks the primary terminal — sole footing must still contradict.
    extra_closed = FinlandAmendmentUnitClosedEvidence(
        receiving_agreement=recv_x,
        eligibility_agreement=elig_x,
        formula_account=closed.formula_account,
    )
    extra_check = _unit_check_with(subject=subject, closed=extra_closed)
    assert (
        extra_check.outcome
        is FinlandAmendmentUnitCompilationCheckOutcome.CONTRADICTED
    )
    assert any("incomplete_sole_muuttaa_footing" in v for v in extra_check.violations)

    # Second action / residual controls still contradict when reached.
    for extra in ("action", "residual"):
        hostile_den = elig._denominator_with_footing_extra(original, extra=extra)
        _p, recv_h, elig_h, _th = elig._checked_agreements_for_denominator(
            capture, hostile_den
        )
        hostile_closed = FinlandAmendmentUnitClosedEvidence(
            receiving_agreement=recv_h,
            eligibility_agreement=elig_h,
            formula_account=closed.formula_account,
        )
        hostile_check = _unit_check_with(subject=subject, closed=hostile_closed)
        assert (
            hostile_check.outcome
            is FinlandAmendmentUnitCompilationCheckOutcome.CONTRADICTED
        )
        assert any(
            "incomplete_sole_muuttaa_footing" in v or "residual_without_disposition" in v
            for v in hostile_check.violations
        )

    # Split-bundle order 4,3 vs formula/member 3,4 must contradict.
    reversed_den = _denominator_with_reversed_labels(original)
    recv_r, elig_r = _checked_agreements_for_reversed(capture, reversed_den)
    split_closed = FinlandAmendmentUnitClosedEvidence(
        receiving_agreement=recv_r,
        eligibility_agreement=elig_r,
        formula_account=closed.formula_account,
    )
    split_check = _unit_check_with(subject=subject, closed=split_closed)
    assert (
        split_check.outcome
        is FinlandAmendmentUnitCompilationCheckOutcome.CONTRADICTED
    )
    assert any(
        "ordered_" in v or "eligible_terminal_label_join_mismatch" in v
        for v in split_check.violations
    )

    # Replication population under primary plan with complete primary evidence.
    replication_bundle = _require_bundle("2026/100", "2024/716")
    _rr, rsinks = _process_public(
        amendment_id="2026/100",
        parent_id="2024/716",
        bundle=replication_bundle,
        labels=("1",),
    )
    foreign_population = rsinks.member_effect_populations_out[0]
    from lawvm.finland.amendment_source_unit.compilation_account import (
        FinlandAmendmentSourceUnitCompilationAccount,
        compute_unit_account_root,
    )
    from lawvm.finland.amendment_source_unit.compilation_value import (
        FinlandAmendmentCompilationValue,
        compute_unit_crosswalk_root,
    )
    from lawvm.finland.compiled_exact_section_replace import (
        adapt_finland_amendment_member_effect_population,
    )
    from lawvm.substrate.roots import leaf_hash

    compiled = adapt_finland_amendment_member_effect_population(
        checked_population=foreign_population
    )
    labels = tuple(m.label for m in foreign_population.members)
    crosswalk = compute_unit_crosswalk_root(
        member_population_root=foreign_population.population_root,
        compiled_account_root=compiled.account_root,
        member_labels=labels,
    )
    membership = subject["plan"].rows[0].checked_plan_membership_ref
    forged_value = FinlandAmendmentCompilationValue(
        checked_plan_membership_ref=membership,
        selected_input_root=subject["gate"].selected_input.input_root,
        label_scope=label_scope_for_profile(subject["plan"].subject.profile_id),
        member_population=foreign_population,
        compiled_product=compiled,
        unit_crosswalk_root=crosswalk,
        value_root=leaf_hash(
            "fi.amendment_source_unit.compilation_value.v0",
            {
                "checked_plan_membership_ref": membership,
                "selected_input_root": subject["gate"].selected_input.input_root,
                "label_scope": list(
                    label_scope_for_profile(subject["plan"].subject.profile_id)
                ),
                "member_population_root": foreign_population.population_root,
                "compiled_account_root": compiled.account_root,
                "unit_crosswalk_root": crosswalk,
            },
        ),
    )
    forged_account = FinlandAmendmentSourceUnitCompilationAccount(
        outcome=FinlandAmendmentUnitCompilationOutcome.PRODUCED,
        checked_plan_membership_ref=membership,
        selected_input_root=subject["gate"].selected_input.input_root,
        label_scope=forged_value.label_scope,
        covered_labels=("3", "4"),
        value=forged_value,
        detail=None,
        account_root=compute_unit_account_root(
            outcome=FinlandAmendmentUnitCompilationOutcome.PRODUCED,
            checked_plan_membership_ref=membership,
            selected_input_root=subject["gate"].selected_input.input_root,
            label_scope=forged_value.label_scope,
            covered_labels=("3", "4"),
            value_root=forged_value.value_root,
            detail=None,
        ),
    )
    foreign_check = _unit_check_with(
        subject=subject,
        closed=closed,
        producer_value=forged_value,
        producer_account=forged_account,
    )
    assert (
        foreign_check.outcome
        is FinlandAmendmentUnitCompilationCheckOutcome.CONTRADICTED
    )
    assert any(
        "affecting_work" in v
        or "affected_work" in v
        or "coverage" in v
        or "formula_account" in v
        for v in foreign_check.violations
    )


def test_s0_d4_crosswalk_only_hostile(monkeypatch: pytest.MonkeyPatch) -> None:
    subject = _primary_complete_subject(monkeypatch)
    shadow = subject["shadow"]
    assert shadow.unit_account is not None and shadow.unit_account.value is not None
    value = shadow.unit_account.value
    from lawvm.finland.amendment_source_unit.compilation_value import (
        FinlandAmendmentCompilationValue,
    )
    from lawvm.substrate.roots import leaf_hash

    wrong_crosswalk = "sha256:" + ("ab" * 32)
    mutated = FinlandAmendmentCompilationValue(
        checked_plan_membership_ref=value.checked_plan_membership_ref,
        selected_input_root=value.selected_input_root,
        label_scope=value.label_scope,
        member_population=value.member_population,
        compiled_product=value.compiled_product,
        unit_crosswalk_root=wrong_crosswalk,
        value_root=leaf_hash(
            "fi.amendment_source_unit.compilation_value.v0",
            {
                "checked_plan_membership_ref": value.checked_plan_membership_ref,
                "selected_input_root": value.selected_input_root,
                "label_scope": list(value.label_scope),
                "member_population_root": value.member_population.population_root,
                "compiled_account_root": value.compiled_product.account_root,
                "unit_crosswalk_root": wrong_crosswalk,
            },
        ),
    )
    check = _unit_check_with(
        subject=subject,
        closed=subject["closed"],
        producer_value=mutated,
        producer_account=shadow.unit_account,
    )
    assert check.outcome is FinlandAmendmentUnitCompilationCheckOutcome.CONTRADICTED
    assert any("crosswalk" in v for v in check.violations)


def test_s0_ordinary_remainder_binds_selected_attempt_evidence(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    subject = _primary_complete_subject(monkeypatch)
    plan = subject["plan"]
    plan_check = subject["plan_check"]
    shadow = subject["shadow"]
    closed = subject["closed"]
    assert shadow.unit_account is not None
    assert shadow.unit_check is not None
    assert (
        shadow.ordinary_remainder_account is not None
        and shadow.ordinary_remainder_account.outcome
        is FinlandAmendmentVerticalOrdinaryRemainderOutcome.PASS
    )

    honest = check_finland_amendment_vertical_ordinary_remainder_v0(
        plan_account=plan,
        plan_check=plan_check,
        unit_account=shadow.unit_account,
        unit_check=shadow.unit_check,
        receiving_agreement=closed.receiving_agreement,
        eligibility_agreement=closed.eligibility_agreement,
        ordinary_op_count=0,
    )
    assert honest.outcome is FinlandAmendmentVerticalOrdinaryRemainderOutcome.PASS

    # CHECK_UNAVAILABLE must not EmptyPass.
    unavailable = FinlandAmendmentUnitCompilationCheckResult(
        outcome=FinlandAmendmentUnitCompilationCheckOutcome.CHECK_UNAVAILABLE,
        violations=("synthetic_unavailable",),
        checked_plan_account_root=shadow.unit_check.checked_plan_account_root,
        checked_plan_row_population_root=(
            shadow.unit_check.checked_plan_row_population_root
        ),
        checked_selected_input_root=shadow.unit_check.checked_selected_input_root,
        checked_receiving_relation_root=(
            shadow.unit_check.checked_receiving_relation_root
        ),
        checked_eligibility_account_root=(
            shadow.unit_check.checked_eligibility_account_root
        ),
        checked_formula_evidence_root=shadow.unit_check.checked_formula_evidence_root,
        checked_unit_account_root=shadow.unit_check.checked_unit_account_root,
        checked_unit_value_root=shadow.unit_check.checked_unit_value_root,
        checked_covered_labels=shadow.unit_check.checked_covered_labels,
    )
    unavailable_rem = check_finland_amendment_vertical_ordinary_remainder_v0(
        plan_account=plan,
        plan_check=plan_check,
        unit_account=shadow.unit_account,
        unit_check=unavailable,
        receiving_agreement=closed.receiving_agreement,
        eligibility_agreement=closed.eligibility_agreement,
        ordinary_op_count=0,
    )
    assert (
        unavailable_rem.outcome
        is FinlandAmendmentVerticalOrdinaryRemainderOutcome.WITHHELD
    )

    # CONTRADICTED unit check → withheld.
    contradicted = FinlandAmendmentUnitCompilationCheckResult(
        outcome=FinlandAmendmentUnitCompilationCheckOutcome.CONTRADICTED,
        violations=("synthetic",),
        checked_plan_account_root=shadow.unit_check.checked_plan_account_root,
        checked_plan_row_population_root=(
            shadow.unit_check.checked_plan_row_population_root
        ),
        checked_selected_input_root=shadow.unit_check.checked_selected_input_root,
        checked_receiving_relation_root=(
            shadow.unit_check.checked_receiving_relation_root
        ),
        checked_eligibility_account_root=(
            shadow.unit_check.checked_eligibility_account_root
        ),
        checked_formula_evidence_root=shadow.unit_check.checked_formula_evidence_root,
        checked_unit_account_root=shadow.unit_check.checked_unit_account_root,
        checked_unit_value_root=shadow.unit_check.checked_unit_value_root,
        checked_covered_labels=shadow.unit_check.checked_covered_labels,
    )
    contradicted_rem = check_finland_amendment_vertical_ordinary_remainder_v0(
        plan_account=plan,
        plan_check=plan_check,
        unit_account=shadow.unit_account,
        unit_check=contradicted,
        receiving_agreement=closed.receiving_agreement,
        eligibility_agreement=closed.eligibility_agreement,
        ordinary_op_count=0,
    )
    assert (
        contradicted_rem.outcome
        is FinlandAmendmentVerticalOrdinaryRemainderOutcome.WITHHELD
    )

    # Foreign / swapped receiving from replication must not EmptyPass.
    _rr, rsinks, rcaptured, rclosed = _capture_unit_check_closed_evidence(
        monkeypatch,
        amendment_id="2026/100",
        parent_id="2024/716",
        labels=("1",),
    )
    foreign_recv = check_finland_amendment_vertical_ordinary_remainder_v0(
        plan_account=plan,
        plan_check=plan_check,
        unit_account=shadow.unit_account,
        unit_check=shadow.unit_check,
        receiving_agreement=rclosed.receiving_agreement,
        eligibility_agreement=closed.eligibility_agreement,
        ordinary_op_count=0,
    )
    assert (
        foreign_recv.outcome
        is FinlandAmendmentVerticalOrdinaryRemainderOutcome.WITHHELD
    )
    replication_shadow = _shadow_from_result(_rr)
    assert replication_shadow.unit_check is not None
    swapped_unit = check_finland_amendment_vertical_ordinary_remainder_v0(
        plan_account=plan,
        plan_check=plan_check,
        unit_account=shadow.unit_account,
        unit_check=replication_shadow.unit_check,
        receiving_agreement=closed.receiving_agreement,
        eligibility_agreement=closed.eligibility_agreement,
        ordinary_op_count=0,
    )
    assert (
        swapped_unit.outcome
        is FinlandAmendmentVerticalOrdinaryRemainderOutcome.WITHHELD
    )

    # Forged coverage labels unbound from unit check commitments.
    from lawvm.finland.amendment_source_unit.compilation_account import (
        FinlandAmendmentSourceUnitCompilationAccount,
        compute_unit_account_root,
    )

    forged_account = FinlandAmendmentSourceUnitCompilationAccount(
        outcome=shadow.unit_account.outcome,
        checked_plan_membership_ref=shadow.unit_account.checked_plan_membership_ref,
        selected_input_root=shadow.unit_account.selected_input_root,
        label_scope=shadow.unit_account.label_scope,
        covered_labels=("9", "9"),
        value=shadow.unit_account.value,
        detail=shadow.unit_account.detail,
        account_root=compute_unit_account_root(
            outcome=shadow.unit_account.outcome,
            checked_plan_membership_ref=shadow.unit_account.checked_plan_membership_ref,
            selected_input_root=shadow.unit_account.selected_input_root,
            label_scope=shadow.unit_account.label_scope,
            covered_labels=("9", "9"),
            value_root=(
                None
                if shadow.unit_account.value is None
                else shadow.unit_account.value.value_root
            ),
            detail=shadow.unit_account.detail,
        ),
    )
    forged_rem = check_finland_amendment_vertical_ordinary_remainder_v0(
        plan_account=plan,
        plan_check=plan_check,
        unit_account=forged_account,
        unit_check=shadow.unit_check,
        receiving_agreement=closed.receiving_agreement,
        eligibility_agreement=closed.eligibility_agreement,
        ordinary_op_count=0,
    )
    assert (
        forged_rem.outcome
        is FinlandAmendmentVerticalOrdinaryRemainderOutcome.WITHHELD
    )

    # Added source units with unbound evidence (extra expression denominator).
    elig = subject["elig"]
    capture = subject["capture"]
    original = closed.receiving_agreement.relation.received_denominator
    extra_den = elig._denominator_with_footing_extra(original, extra="expression")
    _p, recv_x, elig_x, _t = elig._checked_agreements_for_denominator(
        capture, extra_den
    )
    added_units = check_finland_amendment_vertical_ordinary_remainder_v0(
        plan_account=plan,
        plan_check=plan_check,
        unit_account=shadow.unit_account,
        unit_check=shadow.unit_check,
        receiving_agreement=recv_x,
        eligibility_agreement=elig_x,
        ordinary_op_count=0,
    )
    assert (
        added_units.outcome
        is FinlandAmendmentVerticalOrdinaryRemainderOutcome.WITHHELD
    )

    # Absent unit / missing receiving / outside-family remain withheld.
    assert (
        check_finland_amendment_vertical_ordinary_remainder_v0(
            plan_account=plan,
            plan_check=plan_check,
            unit_account=None,
            unit_check=None,
            receiving_agreement=None,
            eligibility_agreement=None,
            ordinary_op_count=0,
        ).outcome
        is FinlandAmendmentVerticalOrdinaryRemainderOutcome.WITHHELD
    )
    assert (
        check_finland_amendment_vertical_ordinary_remainder_v0(
            plan_account=plan,
            plan_check=plan_check,
            unit_account=shadow.unit_account,
            unit_check=shadow.unit_check,
            receiving_agreement=None,
            eligibility_agreement=None,
            ordinary_op_count=0,
            outside_family_ordinary_candidate=True,
        ).outcome
        is FinlandAmendmentVerticalOrdinaryRemainderOutcome.WITHHELD
    )
    _ = rsinks


def test_s0_public_process_retains_shadow_on_success_and_refusal() -> None:
    bundle = _require_bundle("2026/87", "2023/127")
    result, sinks = _process_public(
        amendment_id="2026/87",
        parent_id="2023/127",
        bundle=bundle,
        labels=FINLAND_SOURCE_FORMULA_LABELS,
    )
    shadow = _shadow_from_result(result)
    assert len(sinks.amendment_vertical_shadow_observations_out) == 1
    assert sinks.amendment_vertical_shadow_observations_out[0] is shadow
    assert shadow.incumbent_comparison_account is not None
    assert shadow.unit_check is not None
    assert (
        shadow.unit_check.outcome
        is FinlandAmendmentUnitCompilationCheckOutcome.AGREED
    )

    # No formula request: plan-only observation on Ready; CONSUMED ≠ unit complete.
    result2, sinks2 = _process_public(
        amendment_id="2026/87",
        parent_id="2023/127",
        bundle=bundle,
        labels=None,
    )
    assert type(result2) is FinlandProcessPhaseResult
    assert len(sinks2.amendment_vertical_shadow_observations_out) == 1
    plan_only = _shadow_from_result(result2)
    assert plan_only.plan_account is not None
    assert plan_only.plan_check is not None
    assert (
        plan_only.plan_check.outcome
        is FinlandSourceCompilationPlanCheckOutcome.AGREED
    )
    assert plan_only.unit_account is None
    assert plan_only.unit_check is None
    typed_result2: FinlandProcessPhaseResult = result2
    accounts = typed_result2.selected_compiler_source_compilation_accounts
    assert accounts
    assert accounts[0].outcome is SelectedSourceCompilationOutcome.CONSUMED

    # Gate refusal retains plan shadow (no explicit StrictProfile).
    from lawvm.finland.process_request import ProcessAmendmentRequest as _Req

    ctx = _parent_context("2023/127")
    refusal_sinks = ProcessAmendmentSinks(
        selected_compiler_source_compilation_accounts_out=[],
        amendment_vertical_shadow_observations_out=[],
        source_formula_occurrence_results_out=[],
    )
    refusal_result = process_muutoslaki(
        _Req(
            amendment_id="2026/87",
            state=ReplayState(ir=copy.deepcopy(ctx.base_ir)),
            ctx=ctx,
            replay_mode="legal_pit",
            parent_id="2023/127",
            corpus=get_corpus(),
            strict_profile=None,
            compiler_source_handoff=bundle,
            source_formula_occurrence_request=None,
        ),
        sinks=refusal_sinks,
    )
    assert type(refusal_result) is FinlandProcessPhaseResult
    assert refusal_sinks.amendment_vertical_shadow_observations_out
    refusal_shadow = _shadow_from_result(refusal_result)
    assert refusal_shadow.plan_account is not None
    assert refusal_shadow.plan_check is not None


def test_s0_refusal_plan_missing_policy() -> None:
    bundle = _require_bundle("2026/87", "2023/127")
    binding = seed_selected_compilation_binding(
        bundle, amendment_id="2026/87", parent_id="2023/127"
    )
    refusal = SelectedHandoffGateRefusal(
        outcome=SelectedSourceCompilationOutcome.COMPILATION_WITHHELD,
        detail="bound selected lane requires an explicit StrictProfile",
    )
    plan = construct_finland_amendment_vertical_plan_from_refusal(
        bundle=bundle, refusal=refusal, binding=binding
    )
    assert plan.rows[0].disposition is (
        FinlandAmendmentSourcePlanDisposition.WITHHELD_BY_COMPILATION_POLICY
    )
    assert "COMPILATION_WITHHELD" in plan.policy_footing
    check = check_finland_source_compilation_plan(
        bundle=bundle, plan_account=plan, binding=binding, ready=None
    )
    assert check.outcome is FinlandSourceCompilationPlanCheckOutcome.AGREED


def test_s0_disposition_sub_hostile() -> None:
    bundle, binding, gate, plan, plan_check = _ready_plan("2026/87", "2023/127")
    row = plan.rows[0]
    unavailable_ref = checked_plan_membership_ref_for(
        plan_subject_root=plan.subject.plan_subject_root,
        requirement_id=row.requirement_id,
        disposition=FinlandAmendmentSourcePlanDisposition.SOURCE_INPUT_UNAVAILABLE,
        selected_use_root=row.selected_use_root,
        read_account_root=row.read_account_root,
        compiler_input_root=row.compiler_input_root,
    )
    unavailable_row = FinlandAmendmentSourcePlanMember(
        requirement_id=row.requirement_id,
        disposition=FinlandAmendmentSourcePlanDisposition.SOURCE_INPUT_UNAVAILABLE,
        selected_use_root=row.selected_use_root,
        read_account_root=row.read_account_root,
        compiler_input_root=row.compiler_input_root,
        checked_plan_membership_ref=unavailable_ref,
        plan_row_root=plan_row_root_for(
            requirement_id=row.requirement_id,
            disposition=FinlandAmendmentSourcePlanDisposition.SOURCE_INPUT_UNAVAILABLE,
            selected_use_root=row.selected_use_root,
            read_account_root=row.read_account_root,
            compiler_input_root=row.compiler_input_root,
            checked_plan_membership_ref=unavailable_ref,
        ),
    )
    hostile_rows = (unavailable_row,)
    row_pop = compute_plan_row_population_root(hostile_rows)
    hostile_plan = replace(
        plan,
        rows=hostile_rows,
        outcome=FinlandAmendmentVerticalPlanOutcome.UNAVAILABLE,
        checked_plan_row_population_root=row_pop,
        checked_plan_account_root=compute_plan_account_root(
            plan_subject_root=plan.subject.plan_subject_root,
            checked_plan_row_population_root=row_pop,
            inter_source_account_root=plan.inter_source.account_root,
            outcome=FinlandAmendmentVerticalPlanOutcome.UNAVAILABLE,
            policy_footing=plan.policy_footing,
        ),
    )
    hostile_check = check_finland_source_compilation_plan(
        bundle=bundle, plan_account=hostile_plan, binding=binding, ready=gate
    )
    # Ready present with non-produced plan must contradict.
    assert (
        hostile_check.outcome
        is FinlandSourceCompilationPlanCheckOutcome.CONTRADICTED
    )


def test_s0_unit_check_binds_account_value_subject(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """B2.a: remainder joins checked unit account/value, not only input+labels."""
    from lawvm.finland.amendment_source_unit.compilation_account import (
        FinlandAmendmentSourceUnitCompilationAccount,
        compute_unit_account_root,
    )
    from lawvm.finland.amendment_source_unit.compile_whole_section_replace import (
        FinlandAmendmentUnitCompileRequest,
        compile_finland_amendment_whole_section_replace,
    )

    subject = _primary_complete_subject(monkeypatch)
    plan = subject["plan"]
    plan_check = subject["plan_check"]
    shadow = subject["shadow"]
    closed = subject["closed"]
    kwargs = subject["captured_kwargs"]
    assert shadow.unit_account is not None
    assert shadow.unit_check is not None
    assert shadow.unit_check.checked_unit_account_root == shadow.unit_account.account_root
    assert shadow.unit_account.value is not None
    assert (
        shadow.unit_check.checked_unit_value_root
        == shadow.unit_account.value.value_root
    )

    # Replication population compiled under primary plan/input/complete evidence.
    replication_bundle = _require_bundle("2026/100", "2024/716")
    _rr, rsinks = _process_public(
        amendment_id="2026/100",
        parent_id="2024/716",
        bundle=replication_bundle,
        labels=("1",),
    )
    foreign_population = rsinks.member_effect_populations_out[0]
    membership = plan.rows[0].checked_plan_membership_ref
    selected_input_root = subject["gate"].selected_input.input_root
    forged_value, _native_account = compile_finland_amendment_whole_section_replace(
        FinlandAmendmentUnitCompileRequest(
            plan_account=plan,
            plan_check=plan_check,
            selected_input_root=selected_input_root,
            member_population=foreign_population,
            requirement_id=kwargs["requirement_id"],
            closed_evidence=closed,
        )
    )
    assert forged_value is not None
    assert tuple(m.label for m in forged_value.member_population.members) == ("1",)

    foreign_account = FinlandAmendmentSourceUnitCompilationAccount(
        outcome=FinlandAmendmentUnitCompilationOutcome.PRODUCED,
        checked_plan_membership_ref=membership,
        selected_input_root=selected_input_root,
        label_scope=forged_value.label_scope,
        covered_labels=("3", "4"),
        value=forged_value,
        detail=None,
        account_root=compute_unit_account_root(
            outcome=FinlandAmendmentUnitCompilationOutcome.PRODUCED,
            checked_plan_membership_ref=membership,
            selected_input_root=selected_input_root,
            label_scope=forged_value.label_scope,
            covered_labels=("3", "4"),
            value_root=forged_value.value_root,
            detail=None,
        ),
    )
    foreign_check = _unit_check_with(
        subject=subject,
        closed=closed,
        producer_value=forged_value,
        producer_account=foreign_account,
    )
    assert (
        foreign_check.outcome
        is FinlandAmendmentUnitCompilationCheckOutcome.CONTRADICTED
    )
    assert foreign_check.checked_unit_account_root == foreign_account.account_root

    # Stale honest primary agreement + foreign account must not EmptyPass.
    stale_rem = check_finland_amendment_vertical_ordinary_remainder_v0(
        plan_account=plan,
        plan_check=plan_check,
        unit_account=foreign_account,
        unit_check=shadow.unit_check,
        receiving_agreement=closed.receiving_agreement,
        eligibility_agreement=closed.eligibility_agreement,
        ordinary_op_count=0,
    )
    assert (
        stale_rem.outcome
        is FinlandAmendmentVerticalOrdinaryRemainderOutcome.WITHHELD
    )
    assert "account root" in (stale_rem.detail or "")

    # Honest primary value beside foreign account must not AGREED.
    split_check = _unit_check_with(
        subject=subject,
        closed=closed,
        producer_value=shadow.unit_account.value,
        producer_account=foreign_account,
    )
    assert (
        split_check.outcome
        is FinlandAmendmentUnitCompilationCheckOutcome.CONTRADICTED
    )
    assert any(
        "producer_value_vs_account_value_mismatch" in v
        or "account_" in v
        for v in split_check.violations
    )
    split_rem = check_finland_amendment_vertical_ordinary_remainder_v0(
        plan_account=plan,
        plan_check=plan_check,
        unit_account=foreign_account,
        unit_check=split_check,
        receiving_agreement=closed.receiving_agreement,
        eligibility_agreement=closed.eligibility_agreement,
        ordinary_op_count=0,
    )
    assert (
        split_rem.outcome
        is FinlandAmendmentVerticalOrdinaryRemainderOutcome.WITHHELD
    )

    # Public compiler seam: honest value returned with foreign account.
    import lawvm.finland.amendment_source_unit.compile_whole_section_replace as compile_mod

    real_compile = compile_mod.compile_finland_amendment_whole_section_replace

    def _wrap_compile(request):
        value, account = real_compile(request)
        assert value is not None
        assert account.account_root == shadow.unit_account.account_root
        return value, foreign_account

    monkeypatch.setattr(
        compile_mod,
        "compile_finland_amendment_whole_section_replace",
        _wrap_compile,
    )
    bundle = subject["bundle"]
    result, sinks = _process_public(
        amendment_id="2026/87",
        parent_id="2023/127",
        bundle=bundle,
        labels=FINLAND_SOURCE_FORMULA_LABELS,
    )
    public_shadow = _shadow_from_result(result)
    assert public_shadow.unit_check is not None
    assert (
        public_shadow.unit_check.outcome
        is FinlandAmendmentUnitCompilationCheckOutcome.CONTRADICTED
    )
    assert public_shadow.ordinary_remainder_account is not None
    assert (
        public_shadow.ordinary_remainder_account.outcome
        is FinlandAmendmentVerticalOrdinaryRemainderOutcome.WITHHELD
    )
    assert sinks.amendment_vertical_shadow_observations_out[0] is public_shadow
    assert rsinks is not None and _rr is not None


def test_s0_non_positive_coverage_requires_disposition(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """B2.b: claimed coverage on WITHHELD must not EmptyPass without dispositions."""
    from lawvm.finland.amendment_source_unit.compilation_account import (
        FinlandAmendmentSourceUnitCompilationAccount,
        compute_unit_account_root,
    )
    from lawvm.finland.amendment_source_unit.compile_whole_section_replace import (
        FinlandAmendmentUnitCompileRequest,
        compile_finland_amendment_whole_section_replace,
    )

    subject = _primary_complete_subject(monkeypatch)
    plan = subject["plan"]
    plan_check = subject["plan_check"]
    closed = subject["closed"]
    kwargs = subject["captured_kwargs"]
    population = kwargs["producer_value"].member_population

    # Honest missing closed evidence → WITHHELD, empty coverage.
    _value, withheld = compile_finland_amendment_whole_section_replace(
        FinlandAmendmentUnitCompileRequest(
            plan_account=plan,
            plan_check=plan_check,
            selected_input_root=subject["gate"].selected_input.input_root,
            member_population=population,
            requirement_id=kwargs["requirement_id"],
            closed_evidence=None,
        )
    )
    assert _value is None
    assert withheld.outcome is FinlandAmendmentUnitCompilationOutcome.WITHHELD
    assert withheld.covered_labels == ()

    honest_check = check_finland_amendment_whole_section_replace_compilation(
        plan_account=plan,
        plan_check=plan_check,
        ready=kwargs["ready"],
        input_computation=kwargs["input_computation"],
        owned_bytes=kwargs["owned_bytes"],
        source_witness=kwargs["source_witness"],
        producer_value=None,
        producer_account=withheld,
        requirement_id=kwargs["requirement_id"],
        closed_evidence=closed,
    )
    assert honest_check.outcome is FinlandAmendmentUnitCompilationCheckOutcome.AGREED
    assert honest_check.checked_covered_labels == ()
    assert honest_check.checked_unit_account_root == withheld.account_root
    honest_rem = check_finland_amendment_vertical_ordinary_remainder_v0(
        plan_account=plan,
        plan_check=plan_check,
        unit_account=withheld,
        unit_check=honest_check,
        receiving_agreement=closed.receiving_agreement,
        eligibility_agreement=closed.eligibility_agreement,
        ordinary_op_count=0,
    )
    assert (
        honest_rem.outcome
        is FinlandAmendmentVerticalOrdinaryRemainderOutcome.WITHHELD
    )

    # Invented coverage on the same withheld account must not EmptyPass.
    invented = FinlandAmendmentSourceUnitCompilationAccount(
        outcome=withheld.outcome,
        checked_plan_membership_ref=withheld.checked_plan_membership_ref,
        selected_input_root=withheld.selected_input_root,
        label_scope=withheld.label_scope,
        covered_labels=("3", "4"),
        value=None,
        detail=withheld.detail,
        account_root=compute_unit_account_root(
            outcome=withheld.outcome,
            checked_plan_membership_ref=withheld.checked_plan_membership_ref,
            selected_input_root=withheld.selected_input_root,
            label_scope=withheld.label_scope,
            covered_labels=("3", "4"),
            value_root=None,
            detail=withheld.detail,
        ),
    )
    invented_check = check_finland_amendment_whole_section_replace_compilation(
        plan_account=plan,
        plan_check=plan_check,
        ready=kwargs["ready"],
        input_computation=kwargs["input_computation"],
        owned_bytes=kwargs["owned_bytes"],
        source_witness=kwargs["source_witness"],
        producer_value=None,
        producer_account=invented,
        requirement_id=kwargs["requirement_id"],
        closed_evidence=closed,
    )
    assert (
        invented_check.outcome
        is FinlandAmendmentUnitCompilationCheckOutcome.CONTRADICTED
    )
    assert any(
        "non_positive_coverage_without_disposition" in v
        for v in invented_check.violations
    )
    assert invented_check.checked_covered_labels == ()
    invented_rem = check_finland_amendment_vertical_ordinary_remainder_v0(
        plan_account=plan,
        plan_check=plan_check,
        unit_account=invented,
        unit_check=invented_check,
        receiving_agreement=closed.receiving_agreement,
        eligibility_agreement=closed.eligibility_agreement,
        ordinary_op_count=0,
    )
    assert (
        invented_rem.outcome
        is FinlandAmendmentVerticalOrdinaryRemainderOutcome.WITHHELD
    )

    # Public path: compiler returns invented coverage after real withheld.
    import lawvm.finland.amendment_source_unit.compile_whole_section_replace as compile_mod

    real_compile = compile_mod.compile_finland_amendment_whole_section_replace

    def _wrap_compile(request):
        value, account = real_compile(replace(request, closed_evidence=None))
        assert value is None
        assert account.covered_labels == ()
        forged = FinlandAmendmentSourceUnitCompilationAccount(
            outcome=account.outcome,
            checked_plan_membership_ref=account.checked_plan_membership_ref,
            selected_input_root=account.selected_input_root,
            label_scope=account.label_scope,
            covered_labels=("3", "4"),
            value=None,
            detail=account.detail,
            account_root=compute_unit_account_root(
                outcome=account.outcome,
                checked_plan_membership_ref=account.checked_plan_membership_ref,
                selected_input_root=account.selected_input_root,
                label_scope=account.label_scope,
                covered_labels=("3", "4"),
                value_root=None,
                detail=account.detail,
            ),
        )
        return None, forged

    monkeypatch.setattr(
        compile_mod,
        "compile_finland_amendment_whole_section_replace",
        _wrap_compile,
    )
    result, sinks = _process_public(
        amendment_id="2026/87",
        parent_id="2023/127",
        bundle=subject["bundle"],
        labels=FINLAND_SOURCE_FORMULA_LABELS,
    )
    public_shadow = _shadow_from_result(result)
    assert public_shadow.unit_check is not None
    assert (
        public_shadow.unit_check.outcome
        is FinlandAmendmentUnitCompilationCheckOutcome.CONTRADICTED
    )
    assert public_shadow.ordinary_remainder_account is not None
    assert (
        public_shadow.ordinary_remainder_account.outcome
        is FinlandAmendmentVerticalOrdinaryRemainderOutcome.WITHHELD
    )
    assert sinks.amendment_vertical_shadow_observations_out[0] is public_shadow
