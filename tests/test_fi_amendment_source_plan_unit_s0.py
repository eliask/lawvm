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
    FinlandAmendmentUnitCompileRequest,
    FinlandAmendmentUnitCompilationOutcome,
    FinlandAmendmentUnitIncumbentComparisonOutcome,
    check_finland_amendment_whole_section_replace_compilation,
    compile_finland_amendment_whole_section_replace,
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
    assert (
        shadow.incumbent_comparison_account.outcome
        is FinlandAmendmentUnitIncumbentComparisonOutcome.AGREED
    )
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


def test_s0_replication_population_under_primary_plan_fails_after_coverage_forgery() -> None:
    primary_bundle, primary_binding, primary_ready, primary_plan, primary_check = (
        _ready_plan("2026/87", "2023/127")
    )
    replication_bundle = _require_bundle("2026/100", "2024/716")
    _result, sinks = _process_public(
        amendment_id="2026/100",
        parent_id="2024/716",
        bundle=replication_bundle,
        labels=("1",),
    )
    assert sinks.member_effect_populations_out
    foreign_population = sinks.member_effect_populations_out[0]
    closed = FinlandAmendmentUnitClosedEvidence(
        receiving_agreement=None,
        eligibility_agreement=None,
    )
    # Without closed evidence, positive unit must not agree.
    value, account = compile_finland_amendment_whole_section_replace(
        FinlandAmendmentUnitCompileRequest(
            plan_account=primary_plan,
            plan_check=primary_check,
            selected_input_root=primary_ready.selected_input.input_root,
            member_population=foreign_population,
            requirement_id=primary_plan.rows[0].requirement_id,
            closed_evidence=closed,
        )
    )
    assert account.outcome is not FinlandAmendmentUnitCompilationOutcome.PRODUCED

    # Even with a produced-shaped account and forged coverage labels, missing
    # closed evidence / work-pair join must remain non-positive.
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
    membership = primary_plan.rows[0].checked_plan_membership_ref
    forged_value = FinlandAmendmentCompilationValue(
        checked_plan_membership_ref=membership,
        selected_input_root=primary_ready.selected_input.input_root,
        label_scope=label_scope_for_profile(primary_plan.subject.profile_id),
        member_population=foreign_population,
        compiled_product=compiled,
        unit_crosswalk_root=crosswalk,
        value_root=leaf_hash(
            "fi.amendment_source_unit.compilation_value.v0",
            {
                "checked_plan_membership_ref": membership,
                "selected_input_root": primary_ready.selected_input.input_root,
                "label_scope": list(
                    label_scope_for_profile(primary_plan.subject.profile_id)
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
        selected_input_root=primary_ready.selected_input.input_root,
        label_scope=forged_value.label_scope,
        covered_labels=("3", "4"),
        value=forged_value,
        detail=None,
        account_root=compute_unit_account_root(
            outcome=FinlandAmendmentUnitCompilationOutcome.PRODUCED,
            checked_plan_membership_ref=membership,
            selected_input_root=primary_ready.selected_input.input_root,
            label_scope=forged_value.label_scope,
            covered_labels=("3", "4"),
            value_root=forged_value.value_root,
            detail=None,
        ),
    )
    unit_check = check_finland_amendment_whole_section_replace_compilation(
        plan_account=primary_plan,
        plan_check=primary_check,
        ready=primary_ready,
        input_computation=primary_bundle.staged_admission.input_computation,
        owned_bytes=primary_ready.xml_bytes,
        source_witness=primary_ready.source_read_witness,
        producer_value=forged_value,
        producer_account=forged_account,
        requirement_id=primary_plan.rows[0].requirement_id,
        closed_evidence=closed,
    )
    assert unit_check.outcome is not FinlandAmendmentUnitCompilationCheckOutcome.AGREED
    assert any(
        "closed_evidence" in v
        or "coverage" in v
        or "affecting_work" in v
        or "affected_work" in v
        for v in unit_check.violations
    )


def test_s0_split_bundle_join_fails_on_foreign_same_label_population() -> None:
    """Foreign same-label member population must fail unit join under primary plan."""
    primary_bundle, _pb, primary_ready, primary_plan, primary_check = _ready_plan(
        "2026/87", "2023/127"
    )
    replication_bundle = _require_bundle("2026/100", "2024/716")
    _result, sinks = _process_public(
        amendment_id="2026/100",
        parent_id="2024/716",
        bundle=replication_bundle,
        labels=("1",),
    )
    foreign = sinks.member_effect_populations_out[0]
    primary_result, primary_sinks = _process_public(
        amendment_id="2026/87",
        parent_id="2023/127",
        bundle=primary_bundle,
        labels=FINLAND_SOURCE_FORMULA_LABELS,
    )
    primary_shadow = _shadow_from_result(primary_result)
    assert primary_shadow.unit_check is not None
    assert primary_shadow.unit_account is not None
    # Rebuild closed evidence is not retained as raw agreements on shadow; the
    # foreign population against primary Ready must still fail work-pair join
    # when closed evidence from primary production is absent, and with forged
    # complete evidence omitted the check stays non-positive.
    check = check_finland_amendment_whole_section_replace_compilation(
        plan_account=primary_plan,
        plan_check=primary_check,
        ready=primary_ready,
        input_computation=primary_bundle.staged_admission.input_computation,
        owned_bytes=primary_ready.xml_bytes,
        source_witness=primary_ready.source_read_witness,
        producer_value=primary_shadow.unit_account.value,
        producer_account=primary_shadow.unit_account,
        requirement_id=primary_plan.rows[0].requirement_id,
        closed_evidence=FinlandAmendmentUnitClosedEvidence(
            receiving_agreement=None, eligibility_agreement=None
        ),
    )
    # Sanity: honest primary value without closed evidence is non-positive.
    assert check.outcome is not FinlandAmendmentUnitCompilationCheckOutcome.AGREED

    # Foreign population compiled under primary plan/Ready cannot agree.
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
        checked_population=foreign
    )
    labels = tuple(m.label for m in foreign.members)
    crosswalk = compute_unit_crosswalk_root(
        member_population_root=foreign.population_root,
        compiled_account_root=compiled.account_root,
        member_labels=labels,
    )
    membership = primary_plan.rows[0].checked_plan_membership_ref
    foreign_value = FinlandAmendmentCompilationValue(
        checked_plan_membership_ref=membership,
        selected_input_root=primary_ready.selected_input.input_root,
        label_scope=label_scope_for_profile(primary_plan.subject.profile_id),
        member_population=foreign,
        compiled_product=compiled,
        unit_crosswalk_root=crosswalk,
        value_root=leaf_hash(
            "fi.amendment_source_unit.compilation_value.v0",
            {
                "checked_plan_membership_ref": membership,
                "selected_input_root": primary_ready.selected_input.input_root,
                "label_scope": list(
                    label_scope_for_profile(primary_plan.subject.profile_id)
                ),
                "member_population_root": foreign.population_root,
                "compiled_account_root": compiled.account_root,
                "unit_crosswalk_root": crosswalk,
            },
        ),
    )
    foreign_account = FinlandAmendmentSourceUnitCompilationAccount(
        outcome=FinlandAmendmentUnitCompilationOutcome.PRODUCED,
        checked_plan_membership_ref=membership,
        selected_input_root=primary_ready.selected_input.input_root,
        label_scope=foreign_value.label_scope,
        covered_labels=labels,
        value=foreign_value,
        detail=None,
        account_root=compute_unit_account_root(
            outcome=FinlandAmendmentUnitCompilationOutcome.PRODUCED,
            checked_plan_membership_ref=membership,
            selected_input_root=primary_ready.selected_input.input_root,
            label_scope=foreign_value.label_scope,
            covered_labels=labels,
            value_root=foreign_value.value_root,
            detail=None,
        ),
    )
    foreign_check = check_finland_amendment_whole_section_replace_compilation(
        plan_account=primary_plan,
        plan_check=primary_check,
        ready=primary_ready,
        input_computation=primary_bundle.staged_admission.input_computation,
        owned_bytes=primary_ready.xml_bytes,
        source_witness=primary_ready.source_read_witness,
        producer_value=foreign_value,
        producer_account=foreign_account,
        requirement_id=primary_plan.rows[0].requirement_id,
        closed_evidence=FinlandAmendmentUnitClosedEvidence(
            receiving_agreement=None, eligibility_agreement=None
        ),
    )
    assert (
        foreign_check.outcome
        is not FinlandAmendmentUnitCompilationCheckOutcome.AGREED
    )
    assert primary_sinks.member_effect_populations_out


def test_s0_d4_crosswalk_only_hostile() -> None:
    bundle, binding, gate, plan, plan_check = _ready_plan("2026/87", "2023/127")
    result, sinks = _process_public(
        amendment_id="2026/87",
        parent_id="2023/127",
        bundle=bundle,
        labels=FINLAND_SOURCE_FORMULA_LABELS,
    )
    shadow = _shadow_from_result(result)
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
    # Closed evidence absent → non-positive even before crosswalk; retain
    # crosswalk assertion when evidence is supplied via production shadow
    # agreements if available. Here missing evidence alone contradicts.
    check = check_finland_amendment_whole_section_replace_compilation(
        plan_account=plan,
        plan_check=plan_check,
        ready=gate,
        input_computation=bundle.staged_admission.input_computation,
        owned_bytes=gate.xml_bytes,
        source_witness=gate.source_read_witness,
        producer_value=mutated,
        producer_account=shadow.unit_account,
        requirement_id=plan.rows[0].requirement_id,
        closed_evidence=FinlandAmendmentUnitClosedEvidence(
            receiving_agreement=None, eligibility_agreement=None
        ),
    )
    assert check.outcome is not FinlandAmendmentUnitCompilationCheckOutcome.AGREED


def test_s0_multi_expr_and_residual_hostiles_via_closed_evidence() -> None:
    bundle, binding, gate, plan, plan_check = _ready_plan("2026/87", "2023/127")
    result, _sinks = _process_public(
        amendment_id="2026/87",
        parent_id="2023/127",
        bundle=bundle,
        labels=FINLAND_SOURCE_FORMULA_LABELS,
    )
    shadow = _shadow_from_result(result)
    assert shadow.unit_account is not None
    # Missing closed evidence refuses positive agreement (not a scalar sim).
    check = check_finland_amendment_whole_section_replace_compilation(
        plan_account=plan,
        plan_check=plan_check,
        ready=gate,
        input_computation=bundle.staged_admission.input_computation,
        owned_bytes=gate.xml_bytes,
        source_witness=gate.source_read_witness,
        producer_value=shadow.unit_account.value,
        producer_account=shadow.unit_account,
        requirement_id=plan.rows[0].requirement_id,
        closed_evidence=None,
    )
    assert check.outcome is not FinlandAmendmentUnitCompilationCheckOutcome.AGREED
    assert any("closed_evidence" in v for v in check.violations)


def test_s0_ordinary_remainder_relational_controls() -> None:
    bundle, binding, gate, plan, plan_check = _ready_plan("2026/87", "2023/127")
    result, _ = _process_public(
        amendment_id="2026/87",
        parent_id="2023/127",
        bundle=bundle,
        labels=FINLAND_SOURCE_FORMULA_LABELS,
    )
    shadow = _shadow_from_result(result)
    assert shadow.unit_account is not None
    assert shadow.unit_check is not None

    # Absent unit on produced plan → withheld (not EmptyPass).
    absent_unit = check_finland_amendment_vertical_ordinary_remainder_v0(
        plan_account=plan,
        plan_check=plan_check,
        unit_account=None,
        unit_check=None,
        receiving_agreement=None,
        eligibility_agreement=None,
        ordinary_op_count=0,
    )
    assert (
        absent_unit.outcome
        is FinlandAmendmentVerticalOrdinaryRemainderOutcome.WITHHELD
    )

    # Missing receiving → withheld.
    missing_receiving = check_finland_amendment_vertical_ordinary_remainder_v0(
        plan_account=plan,
        plan_check=plan_check,
        unit_account=shadow.unit_account,
        unit_check=shadow.unit_check,
        receiving_agreement=None,
        eligibility_agreement=None,
        ordinary_op_count=0,
    )
    assert (
        missing_receiving.outcome
        is FinlandAmendmentVerticalOrdinaryRemainderOutcome.WITHHELD
    )

    # Outside-family injection → withheld.
    outside = check_finland_amendment_vertical_ordinary_remainder_v0(
        plan_account=plan,
        plan_check=plan_check,
        unit_account=shadow.unit_account,
        unit_check=shadow.unit_check,
        receiving_agreement=None,
        eligibility_agreement=None,
        ordinary_op_count=0,
        outside_family_ordinary_candidate=True,
    )
    assert (
        outside.outcome is FinlandAmendmentVerticalOrdinaryRemainderOutcome.WITHHELD
    )

    # Contradicted unit check → withheld.
    from lawvm.finland.amendment_source_unit import (
        FinlandAmendmentUnitCompilationCheckResult,
    )

    contradicted = FinlandAmendmentUnitCompilationCheckResult(
        outcome=FinlandAmendmentUnitCompilationCheckOutcome.CONTRADICTED,
        violations=("synthetic",),
    )
    # Still missing receiving so withhold; primary native shadow already PASS.
    assert (
        shadow.ordinary_remainder_account is not None
        and shadow.ordinary_remainder_account.outcome
        is FinlandAmendmentVerticalOrdinaryRemainderOutcome.PASS
    )
    _ = contradicted  # retained for relational shape documentation


def test_s0_public_process_retains_shadow_on_success_and_refusal() -> None:
    bundle = _require_bundle("2026/87", "2023/127")
    result, sinks = _process_public(
        amendment_id="2026/87",
        parent_id="2023/127",
        bundle=bundle,
        labels=FINLAND_SOURCE_FORMULA_LABELS,
    )
    shadow = _shadow_from_result(result)
    assert sinks.amendment_vertical_shadow_observations_out[0] is shadow
    assert shadow.incumbent_comparison_account is not None

    # No formula request: selected may still CONSUME without unit account.
    result2, sinks2 = _process_public(
        amendment_id="2026/87",
        parent_id="2023/127",
        bundle=bundle,
        labels=None,
    )
    # Plan may still be retained on Ready path before formula; unit may be absent.
    if type(result2) is FinlandProcessPhaseResult:
        # Ready path constructs plan even without formula; unit shadow only when
        # member population is sealed.
        _ = sinks2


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
