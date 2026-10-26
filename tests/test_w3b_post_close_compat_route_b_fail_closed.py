"""Route B fail-closed maintained-compat obligation at the consuming boundary.

Hostile axes H1–H6 plus native positives and an honestly outside-profile
control. Does not claim mint, serving, §4.4 deletion, capability-trim, or
compat retirement.
"""

import ast
import copy
from dataclasses import replace
from pathlib import Path

import pytest

from lawvm.finland.amendment_source_unit import (
    FinlandAmendmentUnitCompilationCheckOutcome,
)
from lawvm.finland.amendment_source_unit.compilation_account import (
    FinlandAmendmentSourceUnitCompilationAccount,
    FinlandAmendmentUnitCompilationOutcome,
    compute_unit_account_root,
)
from lawvm.finland.compiler_source_selection import (
    FI_AMENDMENT_INSTRUCTION_W3A_PRIMARY_V0,
    FI_AMENDMENT_INSTRUCTION_W3A_REPLICATION_V0,
)
from lawvm.finland.compiler_source_selection.construct_process_handoff import (
    construct_selected_compiler_source_process_handoff,
    maintained_selected_family_requirement_set,
)
from lawvm.finland.corpus import get_corpus, get_corpus_store
from lawvm.finland.helpers import _fi_label_postprocessor
from lawvm.finland.process_pipeline import process_muutoslaki
from lawvm.finland.process_request import ProcessAmendmentRequest
from lawvm.finland.process_result_builder import (
    FinlandProcessPhaseResult,
    ProcessAmendmentSinks,
)
from lawvm.finland.source_compilation_plan.amendment_vertical_unavailable import (
    MAINTAINED_BINDING_MISSING_FINDING_KIND,
)
from lawvm.finland.source_compilation_plan.check_source_compilation_plan import (
    FinlandSourceCompilationPlanCheckOutcome,
)
from lawvm.finland.source_compilation_plan.ordinary_remainder import (
    FinlandAmendmentVerticalOrdinaryRemainderOutcome,
)
from lawvm.finland.source_formula_carriage import (
    FINLAND_SOURCE_FORMULA_LABELS,
    FinlandSourceFormulaOccurrenceRequest,
)
from lawvm.finland.statute import ReplayState, StatuteContext
from lawvm.finland.strict_profile import default_finland_strict_profile


_REPO = Path(__file__).resolve().parents[1]

_OUTSIDE_ENTRY_INVOKERS = (
    "src/lawvm/finland/replay_pipeline.py",
    "src/lawvm/finland/replay_entrypoint.py",
    "src/lawvm/finland/fi_fi_attribution.py",
    "src/lawvm/tools/diagnose_phase.py",
    "src/lawvm/tools/explain.py",
    "src/lawvm/tools/verify.py",
    "src/lawvm/tools/verify_chain.py",
    "src/lawvm/tools/bisect.py",
    "src/lawvm/tools/bisect_section.py",
    "src/lawvm/tools/bisect_support.py",
    "src/lawvm/tools/invariant_bisect.py",
    "src/lawvm/tools/snapshot_debug.py",
    "src/lawvm/finland/oracle_classify_impl.py",
)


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


def _empty_sinks() -> ProcessAmendmentSinks:
    return ProcessAmendmentSinks(
        member_effect_populations_out=[],
        source_formula_occurrence_results_out=[],
        selected_compiler_source_compilation_accounts_out=[],
        amendment_vertical_shadow_observations_out=[],
        structural_replace_consumer_accounts_out=[],
    )


def _process_maintained(
    *,
    amendment_id: str,
    parent_id: str,
    labels: tuple[str, ...],
    sinks: ProcessAmendmentSinks | None = None,
    state: ReplayState | None = None,
):
    bundle = _require_bundle(amendment_id, parent_id)
    ctx = _parent_context(parent_id)
    if sinks is None:
        sinks = _empty_sinks()
    if state is None:
        state = ReplayState(ir=copy.deepcopy(ctx.base_ir))
    result = process_muutoslaki(
        ProcessAmendmentRequest(
            amendment_id=amendment_id,
            state=state,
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
    return result, sinks, state


def _poison_predecessor_paths(monkeypatch: pytest.MonkeyPatch) -> dict[str, int]:
    import lawvm.finland.compile_amendment as compile_mod
    import lawvm.finland.process_frontend_normalization as norm_mod
    import lawvm.finland.process_pipeline as pipeline_mod

    counts = {"normalize": 0, "compile": 0, "residual": 0}

    def _boom_normalize(*_a, **_k):
        counts["normalize"] += 1
        raise AssertionError("normalize must stay poisoned on maintained attempt")

    def _boom_compile(*_a, **_k):
        counts["compile"] += 1
        raise AssertionError("compile_amendment_ops must stay poisoned")

    def _boom_residual(**_k):
        counts["residual"] += 1
        raise AssertionError(
            "residual _construct_checked_compiled_exact_section_replace "
            "must stay poisoned on maintained fail-closed path"
        )

    monkeypatch.setattr(
        norm_mod.ProcessFrontendNormalizationContext, "run", _boom_normalize
    )
    monkeypatch.setattr(compile_mod, "compile_amendment_ops", _boom_compile)
    monkeypatch.setattr(pipeline_mod, "compile_amendment_ops", _boom_compile)
    monkeypatch.setattr(
        pipeline_mod,
        "_construct_checked_compiled_exact_section_replace",
        _boom_residual,
    )
    return counts


def _assert_fail_closed(
    *,
    result: FinlandProcessPhaseResult,
    sinks: ProcessAmendmentSinks,
    state: ReplayState,
    revision_before: int,
    counts: dict[str, int],
) -> None:
    assert type(result) is FinlandProcessPhaseResult
    assert counts["normalize"] == 0
    assert counts["compile"] == 0
    assert counts["residual"] == 0
    assert sinks.structural_replace_consumer_accounts_out == []
    assert result.checked_transition_history_evidence == ()
    assert state.revision == revision_before


def test_h1_plan_contradicted_fail_closed(monkeypatch: pytest.MonkeyPatch) -> None:
    """H1: plan CONTRADICTED stays typed negative; no residual fold."""
    import lawvm.finland.source_compilation_plan.check_source_compilation_plan as checker

    counts = _poison_predecessor_paths(monkeypatch)
    real_check = checker.check_finland_source_compilation_plan

    def _contradict(**kwargs):
        checked = real_check(**kwargs)
        return replace(
            checked,
            outcome=FinlandSourceCompilationPlanCheckOutcome.CONTRADICTED,
            violations=("hostile_injected_plan_disagreement",),
            checked_plan_account_root=None,
            checked_plan_row_population_root=None,
        )

    monkeypatch.setattr(checker, "check_finland_source_compilation_plan", _contradict)
    ctx = _parent_context("2023/127")
    state = ReplayState(ir=copy.deepcopy(ctx.base_ir))
    before = state.revision
    sinks = _empty_sinks()
    result, sinks, state = _process_maintained(
        amendment_id="2026/87",
        parent_id="2023/127",
        labels=FINLAND_SOURCE_FORMULA_LABELS,
        sinks=sinks,
        state=state,
    )
    _assert_fail_closed(
        result=result,
        sinks=sinks,
        state=state,
        revision_before=before,
        counts=counts,
    )
    shadow = result.amendment_vertical_shadow_observations[0]
    assert shadow.plan_check is not None
    assert (
        shadow.plan_check.outcome
        is FinlandSourceCompilationPlanCheckOutcome.CONTRADICTED
    )
    assert shadow.unit_account is not None
    assert (
        shadow.unit_account.outcome
        is FinlandAmendmentUnitCompilationOutcome.WITHHELD
    )


def test_h2_plan_check_unavailable_fail_closed(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """H2: plan CHECK_UNAVAILABLE stays typed negative; no residual fold."""
    import lawvm.finland.source_compilation_plan.check_source_compilation_plan as checker

    counts = _poison_predecessor_paths(monkeypatch)
    real_check = checker.check_finland_source_compilation_plan

    def _unavailable(**kwargs):
        checked = real_check(**kwargs)
        return replace(
            checked,
            outcome=FinlandSourceCompilationPlanCheckOutcome.CHECK_UNAVAILABLE,
            violations=("hostile_injected_plan_check_unavailable",),
            checked_plan_account_root=None,
            checked_plan_row_population_root=None,
        )

    monkeypatch.setattr(checker, "check_finland_source_compilation_plan", _unavailable)
    ctx = _parent_context("2023/127")
    state = ReplayState(ir=copy.deepcopy(ctx.base_ir))
    before = state.revision
    sinks = _empty_sinks()
    result, sinks, state = _process_maintained(
        amendment_id="2026/87",
        parent_id="2023/127",
        labels=FINLAND_SOURCE_FORMULA_LABELS,
        sinks=sinks,
        state=state,
    )
    _assert_fail_closed(
        result=result,
        sinks=sinks,
        state=state,
        revision_before=before,
        counts=counts,
    )
    shadow = result.amendment_vertical_shadow_observations[0]
    assert shadow.plan_check is not None
    assert (
        shadow.plan_check.outcome
        is FinlandSourceCompilationPlanCheckOutcome.CHECK_UNAVAILABLE
    )


def test_h3_missing_maintained_binding_fail_closed(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """H3: maintained + formula without handoff is typed refusal, not outside."""
    counts = _poison_predecessor_paths(monkeypatch)
    assert (
        maintained_selected_family_requirement_set(
            amendment_id="2026/87", parent_id="2023/127"
        )
        is FI_AMENDMENT_INSTRUCTION_W3A_PRIMARY_V0
    )
    ctx = _parent_context("2023/127")
    state = ReplayState(ir=copy.deepcopy(ctx.base_ir))
    before = state.revision
    sinks = _empty_sinks()
    result = process_muutoslaki(
        ProcessAmendmentRequest(
            amendment_id="2026/87",
            state=state,
            ctx=ctx,
            replay_mode="legal_pit",
            parent_id="2023/127",
            corpus=get_corpus(),
            strict_profile=default_finland_strict_profile(),
            compiler_source_handoff=None,
            source_formula_occurrence_request=_formula_request(
                "2026/87", "2023/127", FINLAND_SOURCE_FORMULA_LABELS
            ),
        ),
        sinks=sinks,
    )
    kinds = {finding.kind for finding in result.findings()}
    assert MAINTAINED_BINDING_MISSING_FINDING_KIND in kinds
    assert counts["normalize"] == 0
    assert counts["compile"] == 0
    assert counts["residual"] == 0
    assert sinks.structural_replace_consumer_accounts_out == []
    assert state.revision == before
    # Early typed refusal finishes before vertical shadow / consumer fold.
    assert getattr(result, "amendment_vertical_shadow_observations", ()) in (
        (),
        None,
    ) or not getattr(result, "amendment_vertical_shadow_observations", ())


def test_h4_unit_withheld_fail_closed(monkeypatch: pytest.MonkeyPatch) -> None:
    """H4: unit WITHHELD withholds fold; predecessor stays poisoned."""
    import lawvm.finland.amendment_source_unit.compile_whole_section_replace as compile_mod

    counts = _poison_predecessor_paths(monkeypatch)
    real_compile = compile_mod.compile_finland_amendment_whole_section_replace

    def _withhold(request):
        _value, account = real_compile(request)
        detail = "hostile_unit_compile_withheld"
        withheld = FinlandAmendmentSourceUnitCompilationAccount(
            outcome=FinlandAmendmentUnitCompilationOutcome.WITHHELD,
            checked_plan_membership_ref=account.checked_plan_membership_ref,
            selected_input_root=account.selected_input_root,
            label_scope=account.label_scope,
            covered_labels=(),
            value=None,
            detail=detail,
            account_root=compute_unit_account_root(
                outcome=FinlandAmendmentUnitCompilationOutcome.WITHHELD,
                checked_plan_membership_ref=account.checked_plan_membership_ref,
                selected_input_root=account.selected_input_root,
                label_scope=account.label_scope,
                covered_labels=(),
                value_root=None,
                detail=detail,
            ),
        )
        return None, withheld

    monkeypatch.setattr(
        compile_mod,
        "compile_finland_amendment_whole_section_replace",
        _withhold,
    )
    ctx = _parent_context("2023/127")
    state = ReplayState(ir=copy.deepcopy(ctx.base_ir))
    before = state.revision
    sinks = _empty_sinks()
    result, sinks, state = _process_maintained(
        amendment_id="2026/87",
        parent_id="2023/127",
        labels=FINLAND_SOURCE_FORMULA_LABELS,
        sinks=sinks,
        state=state,
    )
    _assert_fail_closed(
        result=result,
        sinks=sinks,
        state=state,
        revision_before=before,
        counts=counts,
    )
    shadow = result.amendment_vertical_shadow_observations[0]
    assert shadow.unit_account is not None
    assert (
        shadow.unit_account.outcome
        is FinlandAmendmentUnitCompilationOutcome.WITHHELD
    )


def test_h5_unit_check_disagreement_fail_closed(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """H5: unit-check disagreement remains blocking; no residual fold."""
    import lawvm.finland.amendment_source_unit.check_whole_section_replace_compilation as check_mod

    counts = _poison_predecessor_paths(monkeypatch)
    real_check = check_mod.check_finland_amendment_whole_section_replace_compilation

    def _disagree(**kwargs):
        checked = real_check(**kwargs)
        return replace(
            checked,
            outcome=FinlandAmendmentUnitCompilationCheckOutcome.CONTRADICTED,
            violations=("hostile_injected_unit_check_disagreement",),
            checked_unit_account_root=None,
            checked_unit_value_root=None,
        )

    monkeypatch.setattr(
        check_mod,
        "check_finland_amendment_whole_section_replace_compilation",
        _disagree,
    )
    ctx = _parent_context("2023/127")
    state = ReplayState(ir=copy.deepcopy(ctx.base_ir))
    before = state.revision
    sinks = _empty_sinks()
    result, sinks, state = _process_maintained(
        amendment_id="2026/87",
        parent_id="2023/127",
        labels=FINLAND_SOURCE_FORMULA_LABELS,
        sinks=sinks,
        state=state,
    )
    _assert_fail_closed(
        result=result,
        sinks=sinks,
        state=state,
        revision_before=before,
        counts=counts,
    )
    shadow = result.amendment_vertical_shadow_observations[0]
    assert shadow.unit_check is not None
    assert (
        shadow.unit_check.outcome
        is FinlandAmendmentUnitCompilationCheckOutcome.CONTRADICTED
    )


def test_h6_remainder_failure_fail_closed(monkeypatch: pytest.MonkeyPatch) -> None:
    """H6: remainder failure withholds fold despite otherwise positive unit."""
    import lawvm.finland.source_compilation_plan.ordinary_remainder as rem_mod
    from lawvm.finland.source_compilation_plan.ordinary_remainder import (
        FinlandAmendmentVerticalOrdinaryRemainderAccount,
    )
    from lawvm.substrate.roots import leaf_hash

    counts = _poison_predecessor_paths(monkeypatch)
    real_remainder = rem_mod.check_finland_amendment_vertical_ordinary_remainder_v0

    def _fail(**kwargs):
        account = real_remainder(**kwargs)
        detail = "hostile_injected_remainder_failure"
        outcome = FinlandAmendmentVerticalOrdinaryRemainderOutcome.CONTRADICTED
        return FinlandAmendmentVerticalOrdinaryRemainderAccount(
            outcome=outcome,
            profile_id=account.profile_id,
            label_scope=account.label_scope,
            covered_labels=account.covered_labels,
            ordinary_op_count=account.ordinary_op_count,
            detail=detail,
            account_root=leaf_hash(
                "fi.amendment_vertical.ordinary_remainder_account.v0",
                {
                    "outcome": outcome.value,
                    "profile_id": account.profile_id,
                    "label_scope": list(account.label_scope),
                    "covered_labels": list(account.covered_labels),
                    "ordinary_op_count": account.ordinary_op_count,
                    "detail": detail,
                },
            ),
        )

    monkeypatch.setattr(
        rem_mod,
        "check_finland_amendment_vertical_ordinary_remainder_v0",
        _fail,
    )
    ctx = _parent_context("2023/127")
    state = ReplayState(ir=copy.deepcopy(ctx.base_ir))
    before = state.revision
    sinks = _empty_sinks()
    result, sinks, state = _process_maintained(
        amendment_id="2026/87",
        parent_id="2023/127",
        labels=FINLAND_SOURCE_FORMULA_LABELS,
        sinks=sinks,
        state=state,
    )
    _assert_fail_closed(
        result=result,
        sinks=sinks,
        state=state,
        revision_before=before,
        counts=counts,
    )
    shadow = result.amendment_vertical_shadow_observations[0]
    assert shadow.ordinary_remainder_account is not None
    assert (
        shadow.ordinary_remainder_account.outcome
        is FinlandAmendmentVerticalOrdinaryRemainderOutcome.CONTRADICTED
    )


def test_native_primary_positive_still_unit_owned(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    counts = _poison_predecessor_paths(monkeypatch)
    result, _sinks, _state = _process_maintained(
        amendment_id="2026/87",
        parent_id="2023/127",
        labels=FINLAND_SOURCE_FORMULA_LABELS,
    )
    assert counts["normalize"] == 0
    assert counts["compile"] == 0
    assert counts["residual"] == 0
    shadow = result.amendment_vertical_shadow_observations[0]
    assert shadow.unit_check is not None
    assert (
        shadow.unit_check.outcome
        is FinlandAmendmentUnitCompilationCheckOutcome.AGREED
    )
    assert FI_AMENDMENT_INSTRUCTION_W3A_PRIMARY_V0


def test_native_replication_positive_still_unit_owned(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    counts = _poison_predecessor_paths(monkeypatch)
    result, _sinks, _state = _process_maintained(
        amendment_id="2026/100",
        parent_id="2024/716",
        labels=("1",),
    )
    assert counts["normalize"] == 0
    assert counts["compile"] == 0
    assert counts["residual"] == 0
    shadow = result.amendment_vertical_shadow_observations[0]
    assert shadow.unit_check is not None
    assert (
        shadow.unit_check.outcome
        is FinlandAmendmentUnitCompilationCheckOutcome.AGREED
    )
    assert FI_AMENDMENT_INSTRUCTION_W3A_REPLICATION_V0


def test_honest_outside_profile_compatibility_control(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Explicit outside disclosure retains bounded compat; not migrated authority."""
    import lawvm.finland.compile_amendment as compile_mod
    import lawvm.finland.process_frontend_normalization as norm_mod
    import lawvm.finland.process_pipeline as pipeline_mod

    counts = {"normalize": 0, "compile": 0, "residual": 0}
    real_normalize = norm_mod.ProcessFrontendNormalizationContext.run
    real_compile = compile_mod.compile_amendment_ops
    real_residual = pipeline_mod._construct_checked_compiled_exact_section_replace

    def _count_normalize(self, *a, **k):
        counts["normalize"] += 1
        return real_normalize(self, *a, **k)

    def _count_compile(*a, **k):
        counts["compile"] += 1
        return real_compile(*a, **k)

    def _count_residual(**k):
        counts["residual"] += 1
        return real_residual(**k)

    monkeypatch.setattr(
        norm_mod.ProcessFrontendNormalizationContext, "run", _count_normalize
    )
    monkeypatch.setattr(compile_mod, "compile_amendment_ops", _count_compile)
    monkeypatch.setattr(pipeline_mod, "compile_amendment_ops", _count_compile)
    monkeypatch.setattr(
        pipeline_mod,
        "_construct_checked_compiled_exact_section_replace",
        _count_residual,
    )
    ctx = _parent_context("2023/127")
    sinks = ProcessAmendmentSinks(
        member_effect_populations_out=[],
        source_formula_occurrence_results_out=[],
        structural_replace_consumer_accounts_out=[],
    )
    # Explicit outside-profile disclosure on a maintained statute pair without
    # handoff: retained compatibility under disclosed profile, not migrated
    # unit authority and not silent reclassification of a failed maintained
    # attempt (contrast H3, which omits disclosure).
    result = process_muutoslaki(
        ProcessAmendmentRequest(
            amendment_id="2026/87",
            state=ReplayState(ir=copy.deepcopy(ctx.base_ir)),
            ctx=ctx,
            replay_mode="legal_pit",
            parent_id="2023/127",
            corpus=get_corpus(),
            strict_profile=default_finland_strict_profile(),
            compiler_source_handoff=None,
            explicit_outside_selected_family_compatibility=True,
            source_formula_occurrence_request=_formula_request(
                "2026/87", "2023/127", FINLAND_SOURCE_FORMULA_LABELS
            ),
        ),
        sinks=sinks,
    )
    kinds = {finding.kind for finding in result.findings()}
    assert MAINTAINED_BINDING_MISSING_FINDING_KIND not in kinds
    assert counts["normalize"] >= 1
    assert counts["compile"] >= 1
    assert counts["residual"] >= 1
    assert type(result) is FinlandProcessPhaseResult


def test_outside_entry_invoker_pins_disclose_or_replay_handoff() -> None:
    """Finite BANK OUTSIDE entry pins: tools disclose; replay constructs handoff."""
    assert len(_OUTSIDE_ENTRY_INVOKERS) == 13
    tool_and_oracle = [
        path
        for path in _OUTSIDE_ENTRY_INVOKERS
        if path.startswith("src/lawvm/tools/")
        or path.endswith("oracle_classify_impl.py")
    ]
    for rel in tool_and_oracle:
        source = (_REPO / rel).read_text(encoding="utf-8")
        tree = ast.parse(source, filename=rel)
        saw_request = False
        for node in ast.walk(tree):
            if not isinstance(node, ast.Call):
                continue
            func = node.func
            name = (
                func.id
                if isinstance(func, ast.Name)
                else func.attr
                if isinstance(func, ast.Attribute)
                else None
            )
            if name != "ProcessAmendmentRequest":
                continue
            saw_request = True
            keys = {kw.arg for kw in node.keywords if kw.arg is not None}
            assert (
                "explicit_outside_selected_family_compatibility" in keys
            ), f"{rel} ProcessAmendmentRequest missing outside-profile disclosure"
        assert saw_request, f"{rel} must construct ProcessAmendmentRequest"

    replay_src = (_REPO / "src/lawvm/finland/replay_pipeline.py").read_text(
        encoding="utf-8"
    )
    assert "construct_selected_compiler_source_process_handoff" in replay_src
    attribution_src = (_REPO / "src/lawvm/finland/fi_fi_attribution.py").read_text(
        encoding="utf-8"
    )
    assert "replay_xml" in attribution_src
    entry_src = (_REPO / "src/lawvm/finland/replay_entrypoint.py").read_text(
        encoding="utf-8"
    )
    assert "execute_replay_plan" in entry_src or "replay" in entry_src
