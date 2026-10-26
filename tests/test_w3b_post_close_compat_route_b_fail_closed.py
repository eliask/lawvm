"""Route B fail-closed maintained-compat obligation at the consuming boundary.

Hostile axes H1–H9 plus native positives and an honestly outside-profile
control. Does not claim mint, serving, §4.4 deletion, capability-trim, or
compat retirement.
"""

import ast
import copy
from collections.abc import Mapping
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
from lawvm.finland.compiler_source_selection.selected_compilation_account import (
    SelectedSourceCompilationOutcome,
)
from lawvm.finland.source_compilation_plan.amendment_vertical_unavailable import (
    MAINTAINED_BINDING_MISSING_FINDING_KIND,
    OUTSIDE_SELECTED_FAMILY_COMPATIBILITY_FINDING_KIND,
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
    """H3: maintained obligation without complete handoff is typed refusal."""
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


def test_h7_disclosed_retry_after_maintained_failure_fail_closed(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """H7: disclosure after contradicted maintained attempt cannot restore compat."""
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
    first, sinks, state = _process_maintained(
        amendment_id="2026/87",
        parent_id="2023/127",
        labels=FINLAND_SOURCE_FORMULA_LABELS,
        sinks=sinks,
        state=state,
    )
    _assert_fail_closed(
        result=first,
        sinks=sinks,
        state=state,
        revision_before=before,
        counts=counts,
    )
    # Retry without handoff, with disclosure flag: still maintained-obligated.
    sinks = _empty_sinks()
    retry = process_muutoslaki(
        ProcessAmendmentRequest(
            amendment_id="2026/87",
            state=state,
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
    kinds = {finding.kind for finding in retry.findings()}
    assert MAINTAINED_BINDING_MISSING_FINDING_KIND in kinds
    assert counts["normalize"] == 0
    assert counts["compile"] == 0
    assert counts["residual"] == 0
    assert sinks.structural_replace_consumer_accounts_out == []
    assert state.revision == before


def test_h8_bare_staged_admission_fail_closed(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """H8: bare staged admission is not complete maintained custody."""
    counts = _poison_predecessor_paths(monkeypatch)
    bundle = _require_bundle("2026/87", "2023/127")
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
            compiler_source_handoff=bundle.staged_admission,
            source_formula_occurrence_request=_formula_request(
                "2026/87", "2023/127", FINLAND_SOURCE_FORMULA_LABELS
            ),
        ),
        sinks=sinks,
    )
    kinds = {finding.kind for finding in result.findings()}
    assert MAINTAINED_BINDING_MISSING_FINDING_KIND in kinds
    assert type(result) is FinlandProcessPhaseResult
    assert len(result.selected_compiler_source_compilation_accounts) == 1
    account = result.selected_compiler_source_compilation_accounts[0]
    assert account.outcome is SelectedSourceCompilationOutcome.COMPILATION_WITHHELD
    assert sinks.selected_compiler_source_compilation_accounts_out == [account]
    assert counts["normalize"] == 0
    assert counts["compile"] == 0
    assert counts["residual"] == 0
    assert sinks.structural_replace_consumer_accounts_out == []
    assert state.revision == before


@pytest.mark.parametrize("direct_resolved", [False, True])
@pytest.mark.parametrize("sink_mode", ["absent", "empty", "prior"])
def test_bare_staged_admission_withheld_terminal_matrix(
    monkeypatch: pytest.MonkeyPatch,
    direct_resolved: bool,
    sink_mode: str,
) -> None:
    """Bare staged admission: one withheld terminal across wrapper/direct × sinks."""
    from lawvm.core.promotion_chain_carriers.state_snapshot import (
        ImmutableIRStateSnapshot,
    )
    from lawvm.finland.compiler_source_selection import process_handoff as handoff_mod
    from lawvm.finland.compiler_source_selection.process_handoff import (
        SelectedCompilationAttemptBinding,
    )
    from lawvm.finland.process_call import resolve_process_amendment_call
    from lawvm.finland.process_pipeline import process_muutoslaki_resolved

    bundle = _require_bundle("2026/87", "2023/127")
    ctx = _parent_context("2023/127")
    prior_account = None
    if sink_mode == "prior":
        # Produce a real prior sink row without relying on parametrize order.
        prior_counts = _poison_predecessor_paths(monkeypatch)
        prior_sinks = _empty_sinks()
        prior_state = ReplayState(ir=copy.deepcopy(ctx.base_ir))
        prior_result = process_muutoslaki(
            ProcessAmendmentRequest(
                amendment_id="2026/87",
                state=prior_state,
                ctx=ctx,
                replay_mode="legal_pit",
                parent_id="2023/127",
                corpus=get_corpus(),
                strict_profile=default_finland_strict_profile(),
                compiler_source_handoff=bundle.staged_admission,
                source_formula_occurrence_request=_formula_request(
                    "2026/87", "2023/127", FINLAND_SOURCE_FORMULA_LABELS
                ),
            ),
            sinks=prior_sinks,
        )
        assert type(prior_result) is FinlandProcessPhaseResult
        (prior_account,) = prior_result.selected_compiler_source_compilation_accounts
        assert prior_counts["normalize"] == 0

    counts = _poison_predecessor_paths(monkeypatch)
    seeded: list[SelectedCompilationAttemptBinding] = []
    real_seed = handoff_mod.seed_selected_compilation_binding

    def seed(*args, **kwargs):
        binding = real_seed(*args, **kwargs)
        seeded.append(binding)
        return binding

    monkeypatch.setattr(handoff_mod, "seed_selected_compilation_binding", seed)
    state = ReplayState(ir=copy.deepcopy(ctx.base_ir))
    before_revision = state.revision
    before_snapshot = ImmutableIRStateSnapshot(
        exclusively_owned_root=copy.deepcopy(state.ir)
    ).snapshot_root
    sinks = None if sink_mode == "absent" else _empty_sinks()
    if sink_mode == "prior":
        assert prior_account is not None
        assert sinks is not None
        prior_out = sinks.selected_compiler_source_compilation_accounts_out
        assert prior_out is not None
        prior_out.append(prior_account)
    formula_request = (
        None
        if sinks is None
        else _formula_request("2026/87", "2023/127", FINLAND_SOURCE_FORMULA_LABELS)
    )
    request = ProcessAmendmentRequest(
        amendment_id="2026/87",
        state=state,
        ctx=ctx,
        replay_mode="legal_pit",
        parent_id="2023/127",
        corpus=get_corpus(),
        strict_profile=default_finland_strict_profile(),
        compiler_source_handoff=bundle.staged_admission,
        source_formula_occurrence_request=formula_request,
    )
    if direct_resolved:
        result = process_muutoslaki_resolved(
            resolve_process_amendment_call(request, sinks)
        )
    else:
        result = process_muutoslaki(request, sinks)
    kinds = {finding.kind for finding in result.findings()}
    assert MAINTAINED_BINDING_MISSING_FINDING_KIND in kinds
    assert type(result) is FinlandProcessPhaseResult
    assert len(result.selected_compiler_source_compilation_accounts) == 1
    account = result.selected_compiler_source_compilation_accounts[0]
    assert len(seeded) == 1
    assert seeded[0].account is account
    assert account.outcome is SelectedSourceCompilationOutcome.COMPILATION_WITHHELD
    assert account.staged_result is bundle.staged_admission.staged_result
    assert account.read_account is bundle.staged_admission.input_computation.read_account
    assert counts["normalize"] == 0
    assert counts["compile"] == 0
    assert counts["residual"] == 0
    assert state.revision == before_revision
    assert (
        ImmutableIRStateSnapshot(
            exclusively_owned_root=copy.deepcopy(state.ir)
        ).snapshot_root
        == before_snapshot
    )
    assert result.checked_transition_history_evidence == ()
    if sinks is not None:
        rows = sinks.selected_compiler_source_compilation_accounts_out
        assert rows is not None
        if sink_mode == "prior":
            assert rows == [prior_account, account]
            assert rows[0] is prior_account
        else:
            assert rows == [account]
        assert sinks.structural_replace_consumer_accounts_out == []


def test_h9_maintained_bundle_survives_formula_custody_failure(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """H9: missing/wrong formula custody still poisons predecessor meaning."""
    counts = _poison_predecessor_paths(monkeypatch)
    bundle = _require_bundle("2026/87", "2023/127")
    ctx = _parent_context("2023/127")

    for name, formula in (
        ("missing_request", None),
        (
            "wrong_labels",
            _formula_request("2026/87", "2023/127", ("1",)),
        ),
    ):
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
                compiler_source_handoff=bundle,
                source_formula_occurrence_request=formula,
            ),
            sinks=sinks,
        )
        assert type(result) is FinlandProcessPhaseResult, name
        assert counts["normalize"] == 0, name
        assert counts["compile"] == 0, name
        assert counts["residual"] == 0, name
        assert sinks.structural_replace_consumer_accounts_out == [], name
        assert state.revision == before, name
        assert result.checked_transition_history_evidence == (), name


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
    """Genuine outside pair + disclosure retains bounded compat."""
    import lawvm.finland.compile_amendment as compile_mod
    import lawvm.finland.process_frontend_normalization as norm_mod
    import lawvm.finland.process_pipeline as pipeline_mod

    # Requirement-owner outside (not a disclosed maintained pair).
    outside_amendment = "2019/222"
    outside_parent = "2004/699"
    assert (
        maintained_selected_family_requirement_set(
            amendment_id=outside_amendment, parent_id=outside_parent
        )
        is None
    )
    counts = {"normalize": 0, "compile": 0}
    real_normalize = norm_mod.ProcessFrontendNormalizationContext.run
    real_compile = compile_mod.compile_amendment_ops

    def _count_normalize(self, *a, **k):
        counts["normalize"] += 1
        return real_normalize(self, *a, **k)

    def _count_compile(*a, **k):
        counts["compile"] += 1
        return real_compile(*a, **k)

    monkeypatch.setattr(
        norm_mod.ProcessFrontendNormalizationContext, "run", _count_normalize
    )
    monkeypatch.setattr(compile_mod, "compile_amendment_ops", _count_compile)
    monkeypatch.setattr(pipeline_mod, "compile_amendment_ops", _count_compile)
    ctx = _parent_context(outside_parent)
    sinks = ProcessAmendmentSinks(
        member_effect_populations_out=[],
        source_formula_occurrence_results_out=[],
        structural_replace_consumer_accounts_out=[],
    )
    result = process_muutoslaki(
        ProcessAmendmentRequest(
            amendment_id=outside_amendment,
            state=ReplayState(ir=copy.deepcopy(ctx.base_ir)),
            ctx=ctx,
            replay_mode="legal_pit",
            parent_id=outside_parent,
            corpus=get_corpus(),
            strict_profile=default_finland_strict_profile(),
            compiler_source_handoff=None,
            explicit_outside_selected_family_compatibility=True,
        ),
        sinks=sinks,
    )
    kinds = {finding.kind for finding in result.findings()}
    assert MAINTAINED_BINDING_MISSING_FINDING_KIND not in kinds
    assert OUTSIDE_SELECTED_FAMILY_COMPATIBILITY_FINDING_KIND in kinds
    outside_rows = [
        finding
        for finding in result.findings()
        if finding.kind == OUTSIDE_SELECTED_FAMILY_COMPATIBILITY_FINDING_KIND
    ]
    assert len(outside_rows) == 1
    assert outside_rows[0].detail.get(
        "explicit_outside_selected_family_compatibility"
    ) is True
    assert outside_rows[0].detail.get("maintained_requirement_membership") is False
    assert counts["normalize"] >= 1
    assert counts["compile"] >= 1
    assert type(result) is FinlandProcessPhaseResult


def test_unmatched_replay_returns_outside_disposition() -> None:
    """Unmatched replay construction discloses and returns outside disposition."""
    import importlib.util

    outside_amendment = "2019/222"
    outside_parent = "2004/699"
    assert (
        maintained_selected_family_requirement_set(
            amendment_id=outside_amendment, parent_id=outside_parent
        )
        is None
    )
    seen: list[dict[str, object]] = []

    def process(request, sinks=None):
        assert request.compiler_source_handoff is None
        assert request.explicit_outside_selected_family_compatibility is True
        result = process_muutoslaki(request, sinks)
        kinds = {finding.kind for finding in result.findings()}
        seen.append(
            {
                "outside": OUTSIDE_SELECTED_FAMILY_COMPATIBILITY_FINDING_KIND in kinds,
                "missing": MAINTAINED_BINDING_MISSING_FINDING_KIND in kinds,
                "disclosed": request.explicit_outside_selected_family_compatibility,
            }
        )
        return result

    helper_path = (
        Path(__file__).resolve().parents[1]
        / "tests"
        / "test_w3a_compiler_source_selection_maintained_caller.py"
    )
    spec = importlib.util.spec_from_file_location(
        "_maintained_caller_helper",
        helper_path,
    )
    assert spec is not None and spec.loader is not None
    helper = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(helper)
    helper._run_maintained_execute_replay_plan(
        amendment_id=outside_amendment,
        parent_id=outside_parent,
        process_fn=process,
    )
    assert seen == [
        {"outside": True, "missing": False, "disclosed": True}
    ]


def test_direct_tool_diagnose_request_discloses_outside_disposition(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Direct diagnose-tool edge constructs disclosed outside disposition."""
    from types import SimpleNamespace

    import lawvm.finland.amendment_selection as selection
    import lawvm.finland.process_pipeline as pipeline_mod
    import lawvm.finland.replay_request as replay_request
    import lawvm.tools.diagnose_phase as diagnose

    outside_amendment = "2019/222"
    outside_parent = "2004/699"
    assert (
        maintained_selected_family_requirement_set(
            amendment_id=outside_amendment, parent_id=outside_parent
        )
        is None
    )
    ctx = _parent_context(outside_parent)
    real_process = pipeline_mod.process_muutoslaki
    seen: list[Mapping[str, object]] = []

    monkeypatch.setattr(
        selection,
        "resolve_applicable_amendment_records",
        lambda *_a, **_k: ([{"statute_id": outside_amendment}], None, None),
    )

    def replay_stub(*_args, **_kwargs):
        state = ReplayState(ir=copy.deepcopy(ctx.base_ir))
        return SimpleNamespace(replay_fold_state=state, state=state)

    monkeypatch.setattr(replay_request, "call_replay_xml", replay_stub)
    monkeypatch.setattr(
        diagnose,
        "_timeline_diagnostic_explanation",
        lambda **_kwargs: SimpleNamespace(
            to_wire=lambda: {"probe": "unrelated timeline stub"}
        ),
    )

    def observed_process(request, sinks=None):
        assert request.explicit_outside_selected_family_compatibility is True
        assert request.amendment_id == outside_amendment
        assert request.parent_id == outside_parent
        result = real_process(request, sinks)
        rows = [
            finding
            for finding in result.findings()
            if finding.kind == OUTSIDE_SELECTED_FAMILY_COMPATIBILITY_FINDING_KIND
        ]
        assert len(rows) == 1
        seen.append(rows[0].detail)
        return result

    monkeypatch.setattr(pipeline_mod, "process_muutoslaki", observed_process)
    bundle = diagnose.build_diagnose_phase_bundle(
        outside_parent, outside_amendment, "legal_pit"
    )
    assert bundle["source_id"] == outside_amendment
    assert len(seen) == 1
    assert seen[0].get("maintained_requirement_membership") is False
    assert seen[0].get("explicit_outside_selected_family_compatibility") is True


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
