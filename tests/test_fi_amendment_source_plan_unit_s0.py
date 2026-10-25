"""S0 Finland source-plan membership + amendment source-unit composition.

Exercises production unit entry for native primary and replication witnesses,
plus design hostiles (disposition-sub, split-bundle, crosswalk-only,
multi-expr, partition-poison remainder). Shadow S0 — does not claim programme
complete or S1 redirect.
"""


import copy
from dataclasses import replace

import pytest

from lawvm.finland.amendment_source_unit import (
    FinlandAmendmentUnitCompilationCheckOutcome,
    FinlandAmendmentUnitCompileRequest,
    FinlandAmendmentUnitCompilationOutcome,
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
    evaluate_selected_process_handoff_gates,
    seed_selected_compilation_binding,
)
from lawvm.finland.corpus import get_corpus, get_corpus_store
from lawvm.finland.helpers import _fi_label_postprocessor
from lawvm.finland.process_pipeline import process_muutoslaki
from lawvm.finland.process_request import ProcessAmendmentRequest
from lawvm.finland.process_result_builder import ProcessAmendmentSinks
from lawvm.finland.source_compilation_plan import (
    FinlandAmendmentSourcePlanDisposition,
    FinlandAmendmentVerticalOrdinaryRemainderOutcome,
    FinlandSourceCompilationPlanCheckOutcome,
    check_finland_amendment_vertical_ordinary_remainder_v0,
    check_finland_source_compilation_plan,
    checked_plan_membership_ref_for,
    construct_finland_amendment_vertical_plan,
    construct_finland_amendment_vertical_plan_from_refusal,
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


def _process_with_unit_spine(
    *,
    amendment_id: str,
    parent_id: str,
    bundle,
    labels: tuple[str, ...],
):
    ctx = _parent_context(parent_id)
    sinks = ProcessAmendmentSinks(
        member_effect_populations_out=[],
        source_formula_occurrence_results_out=[],
    )
    process_muutoslaki(
        ProcessAmendmentRequest(
            amendment_id=amendment_id,
            state=ReplayState(ir=copy.deepcopy(ctx.base_ir)),
            ctx=ctx,
            replay_mode="legal_pit",
            parent_id=parent_id,
            corpus=get_corpus(),
            strict_profile=default_finland_strict_profile(),
            compiler_source_handoff=bundle,
            source_formula_occurrence_request=_formula_request(
                amendment_id, parent_id, labels
            ),
        ),
        sinks=sinks,
    )
    assert sinks.member_effect_populations_out, "expected sealed Replace population"
    return sinks.member_effect_populations_out[0]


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
    from lawvm.finland.compiler_source_selection.process_handoff import SelectedHandoffReady

    if type(gate) is not SelectedHandoffReady:
        pytest.fail(f"expected Ready, got {type(gate)}: {getattr(gate, 'detail', None)}")
    plan = construct_finland_amendment_vertical_plan(
        bundle=bundle, ready=gate, binding=binding
    )
    plan_check = check_finland_source_compilation_plan(bundle=bundle, plan_account=plan)
    assert plan_check.outcome is FinlandSourceCompilationPlanCheckOutcome.AGREED
    return bundle, binding, gate, plan, plan_check


def _run_process_with_bundle(
    *,
    amendment_id: str,
    parent_id: str,
    bundle,
) -> tuple[object, object]:
    ctx = _parent_context(parent_id)
    sinks = ProcessAmendmentSinks(
        member_effect_populations_out=[],
        selected_compiler_source_compilation_accounts_out=[],
    )
    binding_holder: list = []
    request = ProcessAmendmentRequest(
        amendment_id=amendment_id,
        state=ReplayState(ir=copy.deepcopy(ctx.base_ir)),
        ctx=ctx,
        replay_mode="legal_pit",
        parent_id=parent_id,
        corpus=get_corpus(),
        strict_profile=default_finland_strict_profile(),
        compiler_source_handoff=bundle,
    )
    # Seed before resolve so we can recover the binding after process.
    from lawvm.finland.compiler_source_selection.process_handoff import (
        seed_selected_compilation_binding as _seed,
    )

    binding = _seed(bundle, amendment_id=amendment_id, parent_id=parent_id)
    binding_holder.append(binding)
    result = process_muutoslaki(request, sinks=sinks)
    # Re-seed is done inside process; recover via sinks accounts + re-run gates path
    # by constructing plan from the same bundle after Ready.
    return result, sinks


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
    bundle, binding, gate, plan, plan_check = _ready_plan(amendment_id, parent_id)
    assert plan.rows[0].disposition is (
        FinlandAmendmentSourcePlanDisposition.COMPILE_AMENDMENT_SOURCE
    )
    assert plan.inter_source.closure_rule_id
    assert len(plan.inter_source.policy_exclusion_rows) == 2

    labels = label_scope_for_profile(requirement_set.claim.profile_id)
    population = _process_with_unit_spine(
        amendment_id=amendment_id,
        parent_id=parent_id,
        bundle=bundle,
        labels=labels,
    )
    req_id = requirement_set.requirements[0].requirement_id
    value, account = compile_finland_amendment_whole_section_replace(
        FinlandAmendmentUnitCompileRequest(
            plan_account=plan,
            plan_check=plan_check,
            selected_input_root=gate.selected_input.input_root,
            member_population=population,
            requirement_id=req_id,
        )
    )
    assert account.outcome is FinlandAmendmentUnitCompilationOutcome.PRODUCED
    assert value is not None
    unit_check = check_finland_amendment_whole_section_replace_compilation(
        plan_account=plan,
        plan_check=plan_check,
        ready=gate,
        input_computation=bundle.staged_admission.input_computation,
        owned_bytes=gate.xml_bytes,
        source_witness=gate.source_read_witness,
        producer_value=value,
        producer_account=account,
        requirement_id=req_id,
    )
    assert unit_check.outcome is FinlandAmendmentUnitCompilationCheckOutcome.AGREED
    label_scope = label_scope_for_profile(plan.subject.profile_id)
    remainder = check_finland_amendment_vertical_ordinary_remainder_v0(
        plan_account=plan,
        label_scope=label_scope,
        covered_labels=account.covered_labels,
        ordinary_op_count=0,
        unit_invoked=True,
        unit_accounted=set(label_scope).issubset(set(account.covered_labels)),
    )
    assert remainder.outcome is FinlandAmendmentVerticalOrdinaryRemainderOutcome.PASS
    # C0→I1: pre-policy root differs from Ready policy-bound root.
    c0 = bundle.staged_admission.input_computation.input
    assert c0 is not None
    assert c0.input_root != gate.selected_input.input_root


def test_s0_handoff_retains_selection_computation() -> None:
    bundle = _require_bundle("2026/87", "2023/127")
    assert bundle.selection_computation.selected_set is not None
    assert (
        bundle.selection_computation.universe_population_root
        == bundle.pinned_universe.population_root
    )


def test_s0_d1_disposition_sub_hostile() -> None:
    bundle, binding, gate, plan, plan_check = _ready_plan("2026/87", "2023/127")
    row = plan.rows[0]
    # Substitute a CompileAmendmentSource row while checked plan says unavailable.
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
    from lawvm.finland.source_compilation_plan.plan_account import (
        FinlandAmendmentVerticalPlanOutcome,
        compute_plan_account_root,
        compute_plan_row_population_root,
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
        bundle=bundle, plan_account=hostile_plan
    )
    # Plan check may agree on structural roots; unit must refuse Compile admit.
    population = _process_with_unit_spine(
        amendment_id="2026/87",
        parent_id="2023/127",
        bundle=bundle,
        labels=FINLAND_SOURCE_FORMULA_LABELS,
    )
    # Forge a compile membership ref locally while checked plan row is unavailable.
    forged_ref = checked_plan_membership_ref_for(
        plan_subject_root=plan.subject.plan_subject_root,
        requirement_id=row.requirement_id,
        disposition=FinlandAmendmentSourcePlanDisposition.COMPILE_AMENDMENT_SOURCE,
        selected_use_root=row.selected_use_root,
        read_account_root=row.read_account_root,
        compiler_input_root=row.compiler_input_root,
    )
    value, account = compile_finland_amendment_whole_section_replace(
        FinlandAmendmentUnitCompileRequest(
            plan_account=hostile_plan,
            plan_check=hostile_check,
            selected_input_root=gate.selected_input.input_root,
            member_population=population,
            requirement_id=row.requirement_id,
        )
    )
    assert account.outcome is not FinlandAmendmentUnitCompilationOutcome.PRODUCED
    # Even if someone transplants a produced value with forged membership:
    if value is None:
        from lawvm.finland.amendment_source_unit.compilation_value import (
            FinlandAmendmentCompilationValue,
            compute_unit_crosswalk_root,
        )
        from lawvm.finland.compiled_exact_section_replace import (
            adapt_finland_amendment_member_effect_population,
        )
        from lawvm.substrate.roots import leaf_hash

        compiled = adapt_finland_amendment_member_effect_population(
            checked_population=population
        )
        labels = tuple(m.label for m in population.members)
        crosswalk = compute_unit_crosswalk_root(
            member_population_root=population.population_root,
            compiled_account_root=compiled.account_root,
            member_labels=labels,
        )
        forged_value = FinlandAmendmentCompilationValue(
            checked_plan_membership_ref=forged_ref,
            selected_input_root=gate.selected_input.input_root,
            label_scope=label_scope_for_profile(plan.subject.profile_id),
            member_population=population,
            compiled_product=compiled,
            unit_crosswalk_root=crosswalk,
            value_root=leaf_hash(
                "fi.amendment_source_unit.compilation_value.v0",
                {
                    "checked_plan_membership_ref": forged_ref,
                    "selected_input_root": gate.selected_input.input_root,
                    "label_scope": list(
                        label_scope_for_profile(plan.subject.profile_id)
                    ),
                    "member_population_root": population.population_root,
                    "compiled_account_root": compiled.account_root,
                    "unit_crosswalk_root": crosswalk,
                },
            ),
        )
        from lawvm.finland.amendment_source_unit.compilation_account import (
            FinlandAmendmentSourceUnitCompilationAccount,
            compute_unit_account_root,
        )

        forged_account = FinlandAmendmentSourceUnitCompilationAccount(
            outcome=FinlandAmendmentUnitCompilationOutcome.PRODUCED,
            checked_plan_membership_ref=forged_ref,
            selected_input_root=gate.selected_input.input_root,
            label_scope=forged_value.label_scope,
            covered_labels=labels,
            value=forged_value,
            detail=None,
            account_root=compute_unit_account_root(
                outcome=FinlandAmendmentUnitCompilationOutcome.PRODUCED,
                checked_plan_membership_ref=forged_ref,
                selected_input_root=gate.selected_input.input_root,
                label_scope=forged_value.label_scope,
                covered_labels=labels,
                value_root=forged_value.value_root,
                detail=None,
            ),
        )
        unit_check = check_finland_amendment_whole_section_replace_compilation(
            plan_account=hostile_plan,
            plan_check=hostile_check,
            ready=gate,
            input_computation=bundle.staged_admission.input_computation,
            owned_bytes=gate.xml_bytes,
            source_witness=gate.source_read_witness,
            producer_value=forged_value,
            producer_account=forged_account,
            requirement_id=row.requirement_id,
        )
        assert (
            unit_check.outcome
            is FinlandAmendmentUnitCompilationCheckOutcome.CONTRADICTED
        )


def test_s0_d4_crosswalk_only_hostile() -> None:
    bundle, binding, gate, plan, plan_check = _ready_plan("2026/87", "2023/127")
    population = _process_with_unit_spine(
        amendment_id="2026/87",
        parent_id="2023/127",
        bundle=bundle,
        labels=FINLAND_SOURCE_FORMULA_LABELS,
    )
    req_id = plan.rows[0].requirement_id
    value, account = compile_finland_amendment_whole_section_replace(
        FinlandAmendmentUnitCompileRequest(
            plan_account=plan,
            plan_check=plan_check,
            selected_input_root=gate.selected_input.input_root,
            member_population=population,
            requirement_id=req_id,
        )
    )
    assert value is not None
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
    check = check_finland_amendment_whole_section_replace_compilation(
        plan_account=plan,
        plan_check=plan_check,
        ready=gate,
        input_computation=bundle.staged_admission.input_computation,
        owned_bytes=gate.xml_bytes,
        source_witness=gate.source_read_witness,
        producer_value=mutated,
        producer_account=account,
        requirement_id=req_id,
    )
    assert check.outcome is FinlandAmendmentUnitCompilationCheckOutcome.CONTRADICTED
    assert any("crosswalk" in v for v in check.violations)


def test_s0_d4_multi_expr_hostile() -> None:
    bundle, binding, gate, plan, plan_check = _ready_plan("2026/87", "2023/127")
    population = _process_with_unit_spine(
        amendment_id="2026/87",
        parent_id="2023/127",
        bundle=bundle,
        labels=FINLAND_SOURCE_FORMULA_LABELS,
    )
    req_id = plan.rows[0].requirement_id
    value, account = compile_finland_amendment_whole_section_replace(
        FinlandAmendmentUnitCompileRequest(
            plan_account=plan,
            plan_check=plan_check,
            selected_input_root=gate.selected_input.input_root,
            member_population=population,
            requirement_id=req_id,
        )
    )
    check = check_finland_amendment_whole_section_replace_compilation(
        plan_account=plan,
        plan_check=plan_check,
        ready=gate,
        input_computation=bundle.staged_admission.input_computation,
        owned_bytes=gate.xml_bytes,
        source_witness=gate.source_read_witness,
        producer_value=value,
        producer_account=account,
        requirement_id=req_id,
        eligible_label_counts={"3": 1, "4": 1},
        denominator_expression_count=3,  # multi-expr attack
        denominator_residual_count=0,
        sole_muuttaa_footing=True,
    )
    assert check.outcome is FinlandAmendmentUnitCompilationCheckOutcome.CONTRADICTED
    assert any("multi_expr" in v for v in check.violations)


def test_s0_d5_partition_poison_remainder_without_normalize() -> None:
    bundle, binding, gate, plan, plan_check = _ready_plan("2026/87", "2023/127")
    label_scope = label_scope_for_profile(plan.subject.profile_id)
    # Outside-family ordinary candidate → withhold (no fabricated normalize).
    withheld = check_finland_amendment_vertical_ordinary_remainder_v0(
        plan_account=plan,
        label_scope=label_scope,
        covered_labels=label_scope,
        ordinary_op_count=0,
        unit_invoked=True,
        unit_accounted=True,
        outside_family_ordinary_candidate=True,
    )
    assert withheld.outcome is FinlandAmendmentVerticalOrdinaryRemainderOutcome.WITHHELD
    # Empty ordinary with full coverage → pass.
    ok = check_finland_amendment_vertical_ordinary_remainder_v0(
        plan_account=plan,
        label_scope=label_scope,
        covered_labels=label_scope,
        ordinary_op_count=0,
        unit_invoked=True,
        unit_accounted=True,
    )
    assert ok.outcome is FinlandAmendmentVerticalOrdinaryRemainderOutcome.PASS


def test_s0_refusal_plan_missing_policy() -> None:
    bundle = _require_bundle("2026/87", "2023/127")
    ctx = _parent_context("2023/127")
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
    check = check_finland_source_compilation_plan(bundle=bundle, plan_account=plan)
    assert check.outcome is FinlandSourceCompilationPlanCheckOutcome.AGREED


def test_s0_split_bundle_join_fails_on_foreign_crosswalk() -> None:
    """Honest components + mutated crosswalk must fail unit check join (D4-R2)."""
    test_s0_d4_crosswalk_only_hostile()
