"""Tests for Finland structural Replace transition outcomes."""


import ast
import copy
import os
import sqlite3
from pathlib import Path

import lxml.etree as etree
import pytest

from lawvm.core.expression_account import LanguageTag
from lawvm.core.ir import IRNode
from lawvm.core.promotion_chain_carriers.state_snapshot import ImmutableIRStateSnapshot
from lawvm.core.semantic_types import IRNodeKind
from lawvm.finland.amendment_member_effect import (
    FinlandAmendmentMemberEffectPopulation,
    FinlandMemberEffectCompileInputs,
    build_finland_amendment_member_effect_population,
    build_finland_member_payload_lookup_account,
)
from lawvm.finland.amendment_member_effect_check import (
    check_finland_amendment_member_effect_population,
)
from lawvm.finland.corpus import get_corpus
from lawvm.finland.helpers import _fi_label_postprocessor
from lawvm.finland.phase_local_admission import (
    FinlandAdmissionAttemptTerminal,
    FinlandReplaceAttemptTerminal,
)
from lawvm.finland.process_pipeline import process_muutoslaki
from lawvm.finland.process_request import ProcessAmendmentRequest
from lawvm.finland.process_result_builder import ProcessAmendmentSinks
from lawvm.finland.source_coordinate_provenance import (
    build_finland_source_coordinate_provenance,
)
from lawvm.finland.source_formula_carriage import (
    FinlandSourceFormulaOccurrenceRequest,
    FinlandSourceFormulaOccurrenceResult,
)
from lawvm.finland.source_model import AmendmentSourceModel
from lawvm.finland.source_revision_physical_occurrence import (
    FinlandPhysicalOccurrenceDisposition,
)
from lawvm.finland.statute import ReplayState, StatuteContext
from lawvm.finland.structural_replace_transition import (
    FinlandStructuralReplaceTransitionTerminal,
    build_finland_structural_replace_transition,
    build_finland_structural_replace_transition_population,
    observe_finland_structural_replace_transition_population,
)
from lawvm.finland.structural_replace_transition_check import (
    check_finland_structural_replace_transition_outcome,
    check_finland_structural_replace_transition_population,
)
from lawvm.substrate.roots import leaf_hash

def _farchive_available() -> bool:
    configured = os.environ.get("LAWVM_FARCHIVE_DB")
    candidate = (
        Path(configured)
        if configured
        else Path(os.environ.get("LAWVM_CANONICAL_DATA_ROOT", ""), "data/finlex.farchive")
        if os.environ.get("LAWVM_CANONICAL_DATA_ROOT")
        else Path("data/finlex.farchive")
    )
    if not candidate.is_file() or candidate.stat().st_size < 128:
        return False
    try:
        with sqlite3.connect(f"file:{candidate}?mode=ro", uri=True) as connection:
            connection.execute("select name from sqlite_master limit 1").fetchone()
    except sqlite3.Error:
        return False
    return True


def _request() -> FinlandSourceFormulaOccurrenceRequest:
    return FinlandSourceFormulaOccurrenceRequest.exact_2026_87_to_2023_127()


def _verified_closed_population() -> tuple[
    FinlandAmendmentMemberEffectPopulation,
    IRNode,
]:
    if not _farchive_available():
        pytest.skip("data/finlex.farchive not present; skipping real FI path")
    from lawvm.finland.johtolause import parse_clause
    from lawvm.finland.metadata import get_johtolause_from_tree
    from lawvm.finland.process_acquisition import FiSourceWitnessProjection
    from lawvm.finland.metadata import get_johtolause_source_selection

    corpus = get_corpus()
    parent_xml = corpus.read_source("2023/127")
    amendment_xml = corpus.read_source("2026/87")
    assert parent_xml is not None
    assert amendment_xml is not None
    context = StatuteContext.from_xml(parent_xml, _fi_label_postprocessor)
    rows: list[FinlandSourceFormulaOccurrenceResult] = []
    projections: list[FiSourceWitnessProjection] = []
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
            source_formula_occurrence_results_out=rows,
            source_witness_projections_out=projections,
        ),
    )
    assert len(rows) == 1
    account = rows[0].account
    assert account.disposition is FinlandPhysicalOccurrenceDisposition.VERIFIED
    assert projections and projections[0].record is not None
    tree = etree.fromstring(amendment_xml)
    parsed = parse_clause(
        get_johtolause_from_tree(tree),
        statute_id="2026/87",
        source_expression_request=_request().source_expression_request,
    )
    assert parsed.source_expression_population is not None
    assert parsed.parser_evidence is not None
    coordinate = build_finland_source_coordinate_provenance(
        raw_bytes=amendment_xml,
        statute_id="2026/87",
        source_witness=projections[0].record,
        selection=get_johtolause_source_selection(amendment_xml),
        parser_evidence=parsed.parser_evidence,
        source_expression_population=parsed.source_expression_population,
    )
    source_model = AmendmentSourceModel.from_tree(
        tree,
        source_ref="2026/87",
        source_bytes=amendment_xml,
        payload_tree=tree,
        payload_source_bytes=amendment_xml,
        payload_language=LanguageTag(value="sv"),
    )
    population = build_finland_amendment_member_effect_population(
        request=_request(),
        formula_account=account,
        source_expression_population=parsed.source_expression_population,
        coordinate_observation=coordinate,
        payload_lookup_account=build_finland_member_payload_lookup_account(
            member_effect_inputs=FinlandMemberEffectCompileInputs(
                request=_request(),
                formula_account=account,
                source_expression_population=parsed.source_expression_population,
                coordinate_observation=coordinate,
            ),
            source_model=source_model,
        ),
    )
    check_finland_amendment_member_effect_population(population)
    assert population.coverage_owned == 2
    return population, copy.deepcopy(context.base_ir)


def _transaction_attempt_population(
    population: FinlandAmendmentMemberEffectPopulation,
    immediate_state: IRNode | None,
    *,
    state_revision: int = 0,
):
    """Return post-transaction attempt evidence for one sealed population."""

    attempts: list = []
    build_finland_structural_replace_transition_population(
        member_effect_population=population,
        immediate_state=immediate_state,
        state_revision=state_revision,
        replace_attempt_populations_out=attempts,
    )
    assert len(attempts) == 1
    return attempts[0]


def test_checker_modules_do_not_import_builders() -> None:
    check_src = Path(
        "src/lawvm/finland/structural_replace_transition_check.py"
    ).read_text(encoding="utf-8")
    tree = ast.parse(check_src)
    for node in ast.walk(tree):
        if isinstance(node, ast.ImportFrom) and node.module:
            if node.module == "lawvm.finland.structural_replace_transition":
                names = {alias.name for alias in node.names}
                assert "build_finland_structural_replace_transition" not in names
                assert "build_finland_structural_replace_transition_population" not in names
                assert "observe_finland_structural_replace_transition_population" not in names
                assert "replace_at_witnessed" not in names


def test_deleted_scaffold_paths_remain_absent() -> None:
    forbidden = (
        "src/lawvm/finland/amendment_member_prestate.py",
        "src/lawvm/finland/amendment_member_admission.py",
        "src/lawvm/finland/amendment_member_apply.py",
        "src/lawvm/finland/amendment_member_serving.py",
        "src/lawvm/finland/exact_section_replace.py",
    )
    for path in forbidden:
        assert not Path(path).exists(), path


def test_builder_source_does_not_reference_deleted_rails() -> None:
    text = Path(
        "src/lawvm/finland/structural_replace_transition.py"
    ).read_text(encoding="utf-8")
    assert "amendment_member_prestate" not in text
    assert "amendment_member_admission" not in text
    assert "amendment_member_apply" not in text
    assert "amendment_member_serving" not in text
    assert "exact_section_replace" not in text


def test_real_witness_seals_sequential_transition_outcomes() -> None:
    population, parent_ir = _verified_closed_population()
    live_before = ImmutableIRStateSnapshot(exclusively_owned_root=parent_ir).snapshot_root
    outcomes = observe_finland_structural_replace_transition_population(
        member_effect_population=population,
        immediate_state=parent_ir,
        state_revision=0,
        admission_mode="observe",
    )
    check_finland_structural_replace_transition_population(outcomes)
    assert outcomes.coverage_total == 2
    assert outcomes.authorizes_mutation is False
    assert outcomes.replay_authorized is False
    assert outcomes.grants_execution_permit is False
    assert tuple(outcome.label for outcome in outcomes.outcomes) == ("3", "4")
    assert all(
        outcome.terminal
        in {
            FinlandStructuralReplaceTransitionTerminal.APPLIED,
            FinlandStructuralReplaceTransitionTerminal.NO_WRITE,
        }
        for outcome in outcomes.outcomes
    )
    first, second = outcomes.outcomes
    assert first.receipt_root is not None
    assert first.audit_root is not None
    assert first.boundary_root is not None
    assert first.admission_decision_root is not None
    if first.terminal is FinlandStructuralReplaceTransitionTerminal.APPLIED:
        assert second.before_state_root == first.after_state_root
        assert first.before_state_root != first.after_state_root
    else:
        assert second.before_state_root == first.before_state_root
    # Serving parent tree remains untouched by observation transition.
    assert (
        ImmutableIRStateSnapshot(exclusively_owned_root=parent_ir).snapshot_root
        == live_before
        == first.before_state_root
    )


def test_unavailable_immediate_state_is_unavailable_terminal() -> None:
    population, _parent_ir = _verified_closed_population()
    outcomes = build_finland_structural_replace_transition_population(
        member_effect_population=population,
        immediate_state=None,
        state_revision=0,
    )
    check_finland_structural_replace_transition_population(outcomes)
    assert outcomes.coverage_applied_or_no_write == 0
    assert all(
        outcome.terminal is FinlandStructuralReplaceTransitionTerminal.UNAVAILABLE
        for outcome in outcomes.outcomes
    )


def test_checker_rejects_forged_population_root() -> None:
    population, parent_ir = _verified_closed_population()
    outcomes = build_finland_structural_replace_transition_population(
        member_effect_population=population,
        immediate_state=parent_ir,
        state_revision=0,
    )
    check_finland_structural_replace_transition_population(outcomes)
    object.__setattr__(
        outcomes,
        "population_root",
        leaf_hash("forged.domain.v1", {"x": 1}),
    )
    with pytest.raises(ValueError, match="population_root"):
        check_finland_structural_replace_transition_population(outcomes)


def test_process_path_observation_is_noninterfering() -> None:
    if not _farchive_available():
        pytest.skip("data/finlex.farchive not present; skipping real FI path")
    corpus = get_corpus()
    parent_xml = corpus.read_source("2023/127")
    assert parent_xml is not None
    context = StatuteContext.from_xml(parent_xml, _fi_label_postprocessor)
    base_ir = copy.deepcopy(context.base_ir)

    formula_rows: list[FinlandSourceFormulaOccurrenceResult] = []
    operations_off: list = []
    process_muutoslaki(
        ProcessAmendmentRequest(
            amendment_id="2026/87",
            state=ReplayState(ir=copy.deepcopy(base_ir)),
            ctx=context,
            replay_mode="legal_pit",
            parent_id="2023/127",
            corpus=corpus,
            source_formula_occurrence_request=_request(),
        ),
        ProcessAmendmentSinks(
            source_formula_occurrence_results_out=formula_rows,
            lo_ops_out=operations_off,
        ),
    )

    formula_rows_on: list[FinlandSourceFormulaOccurrenceResult] = []
    operations_on: list = []
    transitions: list = []
    process_muutoslaki(
        ProcessAmendmentRequest(
            amendment_id="2026/87",
            state=ReplayState(ir=copy.deepcopy(base_ir)),
            ctx=context,
            replay_mode="legal_pit",
            parent_id="2023/127",
            corpus=corpus,
            source_formula_occurrence_request=_request(),
        ),
        ProcessAmendmentSinks(
            source_formula_occurrence_results_out=formula_rows_on,
            lo_ops_out=operations_on,
            structural_replace_transition_populations_out=transitions,
        ),
    )
    assert len(transitions) == 1
    population = transitions[0]
    check_finland_structural_replace_transition_population(population)
    assert population.authorizes_mutation is False
    assert population.coverage_total == 2
    assert [op.op_id for op in operations_off] == [op.op_id for op in operations_on]
    assert len(operations_off) == len(operations_on)
    assert formula_rows and formula_rows_on


def test_source_formula_route_seals_even_without_transition_sink(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Selected-family consumer seals on the maintained route without an opt-in sink."""

    if not _farchive_available():
        pytest.skip("data/finlex.farchive not present; skipping real FI path")
    import lawvm.finland.structural_replace_transition as transition_mod

    calls = {"n": 0}
    original = transition_mod.seal_finland_structural_replace_transition_population

    def _counted(*args, **kwargs):
        calls["n"] += 1
        return original(*args, **kwargs)

    monkeypatch.setattr(
        transition_mod,
        "seal_finland_structural_replace_transition_population",
        _counted,
    )
    corpus = get_corpus()
    parent_xml = corpus.read_source("2023/127")
    assert parent_xml is not None
    context = StatuteContext.from_xml(parent_xml, _fi_label_postprocessor)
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
        ),
    )
    assert calls["n"] == 1


def test_no_source_formula_means_no_transition_seal(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    if not _farchive_available():
        pytest.skip("data/finlex.farchive not present; skipping real FI path")
    import lawvm.finland.structural_replace_transition as transition_mod

    calls = {"n": 0}
    original = transition_mod.seal_finland_structural_replace_transition_population

    def _counted(*args, **kwargs):
        calls["n"] += 1
        return original(*args, **kwargs)

    monkeypatch.setattr(
        transition_mod,
        "seal_finland_structural_replace_transition_population",
        _counted,
    )
    corpus = get_corpus()
    parent_xml = corpus.read_source("2023/127")
    assert parent_xml is not None
    context = StatuteContext.from_xml(parent_xml, _fi_label_postprocessor)
    process_muutoslaki(
        ProcessAmendmentRequest(
            amendment_id="2026/87",
            state=ReplayState(ir=copy.deepcopy(context.base_ir)),
            ctx=context,
            replay_mode="legal_pit",
            parent_id="2023/127",
            corpus=corpus,
        ),
        ProcessAmendmentSinks(),
    )
    assert calls["n"] == 0


def test_transaction_sink_evidence_does_not_change_serving_input() -> None:
    population, parent_ir = _verified_closed_population()
    attempts: list = []
    outcomes = observe_finland_structural_replace_transition_population(
        member_effect_population=population,
        immediate_state=parent_ir,
        state_revision=0,
        replace_attempt_populations_out=attempts,
    )
    assert len(attempts) == 1
    attempt_population = attempts[0]
    assert all(
        attempt.terminal
        in {
            FinlandReplaceAttemptTerminal.APPLIED_CANDIDATE_SELECTED,
            FinlandReplaceAttemptTerminal.NO_WRITE,
        }
        for attempt in attempt_population.attempts
    )
    check_finland_structural_replace_transition_population(outcomes)
    assert outcomes.attempt_population_root == attempt_population.population_root
    assert outcomes.coverage_total == attempt_population.coverage_total
    if outcomes.outcomes[0].terminal is FinlandStructuralReplaceTransitionTerminal.APPLIED:
        assert outcomes.outcomes[1].state_revision == outcomes.outcomes[0].state_revision + 1
    else:
        assert outcomes.outcomes[1].state_revision == outcomes.outcomes[0].state_revision


def test_direct_transaction_checks_its_exact_prestate_once(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    population, parent_ir = _verified_closed_population()
    member = population.members[0]
    import lawvm.finland.exact_prestate_binding_check as checker_module

    calls: list[tuple[str, str]] = []
    original = checker_module.check_finland_exact_prestate_binding

    def _counted(binding, **kwargs):
        snapshot = kwargs.get("prestate_snapshot")
        envelope = kwargs.get("planning_envelope")
        assert snapshot is not None
        assert envelope is not None
        calls.append((binding.prestate_snapshot_root, snapshot.snapshot_root))
        return original(binding, **kwargs)

    monkeypatch.setattr(checker_module, "check_finland_exact_prestate_binding", _counted)
    outcome, _next_state = build_finland_structural_replace_transition(
        member=member,
        affected_work_id=population.request.affected_work_id,
        immediate_state=parent_ir,
        state_revision=0,
    )
    assert outcome.terminal is FinlandStructuralReplaceTransitionTerminal.APPLIED
    assert calls == [(outcome.before_state_root, outcome.before_state_root)]


def test_direct_positive_transaction_calls_witnessed_replace_once(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    population, parent_ir = _verified_closed_population()
    member = population.members[0]
    import lawvm.finland.structural_replace_transition as transition_module

    calls = {"count": 0}
    original = transition_module.replace_at_witnessed

    def _counted(*args, **kwargs):
        calls["count"] += 1
        return original(*args, **kwargs)

    monkeypatch.setattr(transition_module, "replace_at_witnessed", _counted)
    outcome, _next_state = build_finland_structural_replace_transition(
        member=member,
        affected_work_id=population.request.affected_work_id,
        immediate_state=parent_ir,
        state_revision=0,
    )
    assert outcome.terminal is FinlandStructuralReplaceTransitionTerminal.APPLIED
    assert calls["count"] == 1


def test_witnessed_write_failure_keeps_prestate_without_candidate_root(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    population, parent_ir = _verified_closed_population()
    member = population.members[0]
    import lawvm.finland.structural_replace_transition as transition_module

    calls = {"count": 0}

    def _fail_once(*_args, **_kwargs):
        calls["count"] += 1
        raise ValueError("forced witnessed write failure")

    monkeypatch.setattr(transition_module, "replace_at_witnessed", _fail_once)
    outcome, next_state = build_finland_structural_replace_transition(
        member=member,
        affected_work_id=population.request.affected_work_id,
        immediate_state=parent_ir,
        state_revision=0,
    )
    assert calls["count"] == 1
    assert outcome.terminal is FinlandStructuralReplaceTransitionTerminal.FAILED_AFTER_DURING_AUDIT
    assert outcome.after_state_root == outcome.before_state_root
    assert outcome.candidate_after_state_root is None
    assert next_state is parent_ir
    check_finland_structural_replace_transition_outcome(outcome)


def test_selected_node_attrs_root_join_blocks_wrong_resolver(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    population, parent_ir = _verified_closed_population()
    member = population.members[0]
    import lawvm.finland.structural_replace_transition as transition_module

    original_resolve = transition_module.resolve_required
    calls = {"count": 0}

    def _wrong_node(tree, path):
        selected = original_resolve(tree, path)
        return IRNode(
            kind=selected.kind,
            label=selected.label,
            text=selected.text + " forged",
            attrs=selected.attrs,
            children=selected.children,
        )

    def _unexpected_write(*_args, **_kwargs):
        calls["count"] += 1
        raise AssertionError("candidate/node join failure reached witnessed replace")

    monkeypatch.setattr(transition_module, "resolve_required", _wrong_node)
    monkeypatch.setattr(transition_module, "replace_at_witnessed", _unexpected_write)
    outcome, _next_state = build_finland_structural_replace_transition(
        member=member,
        affected_work_id=population.request.affected_work_id,
        immediate_state=parent_ir,
        state_revision=0,
    )
    assert outcome.terminal is FinlandStructuralReplaceTransitionTerminal.FAILED_BEFORE
    assert calls["count"] == 0


def test_empty_tree_binding_rejected_maps_to_admission_absent() -> None:
    population, _parent_ir = _verified_closed_population()
    empty = IRNode(kind=IRNodeKind.BODY, label=None, text="", children=())
    attempts: list = []
    outcomes = build_finland_structural_replace_transition_population(
        member_effect_population=population,
        immediate_state=empty,
        state_revision=0,
        replace_attempt_populations_out=attempts,
    )
    check_finland_structural_replace_transition_population(outcomes)
    assert outcomes.coverage_applied_or_no_write == 0
    assert all(
        outcome.terminal
        is FinlandStructuralReplaceTransitionTerminal.ADMISSION_ABSENT
        for outcome in outcomes.outcomes
    )
    assert all(outcome.before_state_root == outcome.after_state_root for outcome in outcomes.outcomes)


def test_nonpositive_bindings_do_not_call_witnessed_replace(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    population, _parent_ir = _verified_closed_population()
    duplicate = IRNode(
        kind=IRNodeKind.BODY,
        label=None,
        text="",
        children=(
            IRNode(kind=IRNodeKind.SECTION, label=population.members[0].label, text="x", children=()),
            IRNode(kind=IRNodeKind.SECTION, label=population.members[0].label, text="y", children=()),
        ),
    )
    import lawvm.finland.structural_replace_transition as transition_module

    calls = {"count": 0}

    def _counted(*_args, **_kwargs):
        calls["count"] += 1
        raise AssertionError("non-positive binding reached witnessed replace")

    monkeypatch.setattr(transition_module, "replace_at_witnessed", _counted)
    outcomes = build_finland_structural_replace_transition_population(
        member_effect_population=population,
        immediate_state=duplicate,
        state_revision=0,
    )
    assert calls["count"] == 0
    assert all(
        outcome.terminal is FinlandStructuralReplaceTransitionTerminal.ADMISSION_ABSENT
        for outcome in outcomes.outcomes
    )


def test_failed_first_member_keeps_committed_prestate_for_next_binding(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A poisoned post-write seal cannot escape as the next committed state."""

    from lawvm.core.exact_node_replace_check import PayloadMismatch
    from lawvm.finland.exact_node_replace_seal_adapter import (
        ExactNodeReplaceSealRejected,
    )
    from lawvm.finland.e2_shadow_history import (
        begin_finland_e2_capture_buffer,
        seal_finland_e2_shadow_history,
    )
    import lawvm.finland.exact_node_replace_seal_adapter as adapter

    population, parent_ir = _verified_closed_population()
    original = adapter.require_checked_exact_node_replace_for_applied_seal
    calls = {"count": 0}

    def _poison_first(*args, **kwargs):
        calls["count"] += 1
        if calls["count"] == 1:
            raise ExactNodeReplaceSealRejected(
                result=PayloadMismatch(detail="poisoned post-write validation")
            )
        return original(*args, **kwargs)

    monkeypatch.setattr(
        adapter,
        "require_checked_exact_node_replace_for_applied_seal",
        _poison_first,
    )
    e2_capture = begin_finland_e2_capture_buffer(
        member_effect_population=population,
        base_ir=parent_ir,
        temporal=None,
    )
    attempts: list = []
    sealed = build_finland_structural_replace_transition_population(
        member_effect_population=population,
        immediate_state=parent_ir,
        state_revision=0,
        e2_capture=e2_capture,
        replace_attempt_populations_out=attempts,
    )
    assert calls["count"] == 2
    assert len(attempts) == 1
    first, second = attempts[0].attempts
    assert first.terminal is FinlandReplaceAttemptTerminal.FAILED_AFTER_DURING_AUDIT
    assert first.after_state_root == first.before_state_root
    assert first.candidate_after_state_root is not None
    assert first.candidate_after_state_root != first.before_state_root
    assert second.before_state_root == first.before_state_root
    assert sealed.outcomes[0].after_state_root == sealed.outcomes[0].before_state_root
    assert sealed.outcomes[0].candidate_after_state_root is not None
    assert sealed.outcomes[0].state_revision == 0
    assert sealed.outcomes[1].state_revision == 0
    history = seal_finland_e2_shadow_history(
        e2_capture,
        sealed_population_root=sealed.population_root,
    )
    assert history.waves[0].after_state_root == sealed.outcomes[1].after_state_root
    assert history.waves[0].after_state_root != first.candidate_after_state_root
    check_finland_structural_replace_transition_population(sealed)


def test_applied_seal_requires_core_checker_acceptance(monkeypatch) -> None:
    """Production-path guard-liveness: non-Checked blocks APPLIED sealing."""

    from lawvm.core.exact_node_replace_check import PayloadMismatch
    import lawvm.finland.exact_node_replace_seal_adapter as adapter

    population, parent_ir = _verified_closed_population()
    monkeypatch.setattr(
        adapter,
        "check_exact_node_replace_transition",
        lambda _transition: PayloadMismatch(
            detail="forced exact-node seal rejection for guard-liveness"
        ),
    )
    outcomes = build_finland_structural_replace_transition_population(
        member_effect_population=population,
        immediate_state=parent_ir,
        state_revision=0,
    )
    check_finland_structural_replace_transition_population(outcomes)
    assert all(
        outcome.terminal
        is not FinlandStructuralReplaceTransitionTerminal.APPLIED
        for outcome in outcomes.outcomes
    )
    failed = [
        outcome
        for outcome in outcomes.outcomes
        if outcome.terminal
        is FinlandStructuralReplaceTransitionTerminal.FAILED_AFTER_DURING_AUDIT
    ]
    assert failed, "checker reject must land as failed_after_during_audit"
    assert any("exact_node_replace_check rejected" in outcome.detail for outcome in failed)
    assert outcomes.authorizes_mutation is False
    assert outcomes.replay_authorized is False
    assert outcomes.grants_execution_permit is False


def test_good_fixture_applied_outcomes_pass_core_checker_projection() -> None:
    """Real witness APPLIED seals remain Available and independently Checked."""

    from lawvm.finland.exact_node_replace_seal_adapter import (
        project_finland_exact_node_replace_transition,
    )
    from lawvm.core.exact_node_replace_check import Checked, check_exact_node_replace_transition
    from lawvm.core.tree_ops import replace_at_witnessed
    from lawvm.core.promotion_chain_carriers.state_snapshot import ImmutableIRStateSnapshot

    population, parent_ir = _verified_closed_population()
    outcomes = observe_finland_structural_replace_transition_population(
        member_effect_population=population,
        immediate_state=copy.deepcopy(parent_ir),
        state_revision=0,
        admission_mode="observe",
    )
    applied = [
        outcome
        for outcome in outcomes.outcomes
        if outcome.terminal is FinlandStructuralReplaceTransitionTerminal.APPLIED
    ]
    assert applied, "fixture must still seal at least one APPLIED outcome"
    # Re-drive one applied member through the projection seam and assert Checked.
    attempts = _transaction_attempt_population(population, copy.deepcopy(parent_ir))
    state = copy.deepcopy(parent_ir)
    checked_count = 0
    for member, attempt in zip(population.members, attempts.attempts, strict=True):
        if (
            attempt.admission_attempt is None
            or attempt.admission_attempt.terminal
            is not FinlandAdmissionAttemptTerminal.ADMITTED
        ):
            continue
        assert attempt.binding.selected_candidate is not None
        assert member.payload is not None
        assert member.payload_value_root is not None
        assert member.replace_action_root is not None
        selected = attempt.binding.selected_candidate.resolved_path
        before_snap = ImmutableIRStateSnapshot(exclusively_owned_root=state)
        before_tree = before_snap.to_ir_node()
        write = replace_at_witnessed(
            before_tree,
            selected,
            member.payload,
            op_id=member.member_identity,
            helper="finland.structural_replace_transition.replace_at_witnessed",
        )
        after_snap = ImmutableIRStateSnapshot(exclusively_owned_root=write.tree)
        if after_snap.snapshot_root == before_snap.snapshot_root:
            continue
        transition = project_finland_exact_node_replace_transition(
            operation_id=member.member_identity,
            subject_path=selected,
            payload_value_root=member.payload_value_root,
            replace_action_root=member.replace_action_root,
            before_state_root=before_snap.snapshot_root,
            after_state_root=after_snap.snapshot_root,
            before_tree=before_tree,
            after_tree=write.tree,
            receipt=write.receipt,
            audit=write.audit,
            population_complete=True,
        )
        result = check_exact_node_replace_transition(transition)
        assert type(result) is Checked
        assert result.authorizes_mutation is False
        checked_count += 1
        state = write.tree
    assert checked_count == len(applied)


@pytest.mark.parametrize(
    ("reject_name", "mutate"),
    [
        ("PayloadMismatch", "payload"),
        ("SubjectMismatch", "subject"),
        ("UndeclaredMutation", "undeclared"),
        ("ReceiptMismatch", "receipt"),
        ("IdentityMismatch", "identity"),
        ("IncompletePopulation", "incomplete"),
    ],
)
def test_checker_reject_classes_block_applied_seal_projection(
    reject_name: str,
    mutate: str,
) -> None:
    """Forged/bad projected transitions cannot satisfy the seal checker."""

    from dataclasses import replace

    from lawvm.core.exact_node_replace_check import (
        IdentityAddressEffect,
        IdentityAddressEffects,
        check_exact_node_replace_transition,
    )
    from lawvm.core.promotion_chain_carriers.state_snapshot import ImmutableIRStateSnapshot
    from lawvm.core.tree_ops import replace_at_witnessed
    from lawvm.finland.exact_node_replace_seal_adapter import (
        project_finland_exact_node_replace_transition,
    )

    population, parent_ir = _verified_closed_population()
    attempts = _transaction_attempt_population(population, parent_ir)
    member = population.members[0]
    attempt = attempts.attempts[0]
    assert attempt.binding.selected_candidate is not None
    assert member.payload is not None
    assert member.payload_value_root is not None
    assert member.replace_action_root is not None
    selected = attempt.binding.selected_candidate.resolved_path
    before_snap = ImmutableIRStateSnapshot(exclusively_owned_root=parent_ir)
    before_tree = before_snap.to_ir_node()
    write = replace_at_witnessed(
        before_tree,
        selected,
        member.payload,
        op_id=member.member_identity,
        helper="probe",
    )
    after_snap = ImmutableIRStateSnapshot(exclusively_owned_root=write.tree)
    assert after_snap.snapshot_root != before_snap.snapshot_root
    good = project_finland_exact_node_replace_transition(
        operation_id=member.member_identity,
        subject_path=selected,
        payload_value_root=member.payload_value_root,
        replace_action_root=member.replace_action_root,
        before_state_root=before_snap.snapshot_root,
        after_state_root=after_snap.snapshot_root,
        before_tree=before_tree,
        after_tree=write.tree,
        receipt=write.receipt,
        audit=write.audit,
        population_complete=True,
    )
    if mutate == "payload":
        forged = replace(
            good,
            after=replace(
                good.after,
                subject_root=leaf_hash("pkt3.forge.v1", "wrong-payload"),
            ),
        )
    elif mutate == "subject":
        forged = replace(
            good,
            before=replace(good.before, subject_path=(("section", "999"),)),
        )
    elif mutate == "undeclared":
        sibling = (("section", "sibling-forge"),)
        forged = replace(
            good,
            footprint=replace(
                good.footprint,
                observed_paths=good.footprint.observed_paths + (sibling,),
            ),
        )
    elif mutate == "receipt":
        forged = replace(
            good,
            receipt=replace(
                good.receipt,
                changed_paths=(),
                receipt_root=leaf_hash(
                    "lawvm.exact_node_replace_check.receipt.v1",
                    {
                        "operation_id": good.receipt.operation_id,
                        "changed_paths": [],
                    },
                ),
            ),
        )
    elif mutate == "identity":
        forged = replace(
            good,
            identity_effects=IdentityAddressEffects(
                declared=good.identity_effects.declared,
                observed=(
                    IdentityAddressEffect(
                        path=good.operation.subject_path,
                        identity_token="forged-identity-token",
                    ),
                ),
            ),
        )
    else:
        forged = replace(
            good,
            footprint=replace(good.footprint, population_complete=False),
        )
    result = check_exact_node_replace_transition(forged)
    assert type(result).__name__ == reject_name


def test_seal_adapter_does_not_import_into_checker_package() -> None:
    for path in (
        Path("src/lawvm/core/exact_node_replace_check/__init__.py"),
        Path("src/lawvm/core/exact_node_replace_check/check.py"),
        Path("src/lawvm/core/exact_node_replace_check/carriers.py"),
    ):
        tree = ast.parse(path.read_text(encoding="utf-8"))
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                for alias in node.names:
                    assert "finland" not in alias.name
                    assert "tree_ops" not in alias.name
                    assert "exact_node_replace_seal_adapter" not in alias.name
            elif isinstance(node, ast.ImportFrom) and node.module:
                assert not node.module.startswith("lawvm.finland")
                assert "tree_ops" not in node.module
                assert "exact_node_replace_seal_adapter" not in node.module


def test_source_owned_payload_mismatch_rejects_self_consistent_after_state() -> None:
    """Expected payload is upstream-owned, not derived from after-state."""

    from dataclasses import replace

    from lawvm.core.exact_node_replace_check import (
        PayloadMismatch,
        check_exact_node_replace_transition,
    )
    from lawvm.core.promotion_chain_carriers.state_snapshot import ImmutableIRStateSnapshot
    from lawvm.core.tree_ops import replace_at_witnessed
    from lawvm.finland.exact_node_replace_seal_adapter import (
        project_finland_exact_node_replace_transition,
    )

    population, parent_ir = _verified_closed_population()
    attempts = _transaction_attempt_population(population, parent_ir)
    member = population.members[0]
    attempt = attempts.attempts[0]
    assert attempt.binding.selected_candidate is not None
    assert member.payload is not None
    assert member.payload_value_root is not None
    assert member.replace_action_root is not None
    selected = attempt.binding.selected_candidate.resolved_path
    before_snap = ImmutableIRStateSnapshot(exclusively_owned_root=parent_ir)
    before_tree = before_snap.to_ir_node()
    write = replace_at_witnessed(
        before_tree,
        selected,
        member.payload,
        op_id=member.member_identity,
        helper="probe",
    )
    after_snap = ImmutableIRStateSnapshot(exclusively_owned_root=write.tree)
    good = project_finland_exact_node_replace_transition(
        operation_id=member.member_identity,
        subject_path=selected,
        payload_value_root=member.payload_value_root,
        replace_action_root=member.replace_action_root,
        before_state_root=before_snap.snapshot_root,
        after_state_root=after_snap.snapshot_root,
        before_tree=before_tree,
        after_tree=write.tree,
        receipt=write.receipt,
        audit=write.audit,
        population_complete=True,
    )
    # After-state is self-consistent, but the closed operation claims a different
    # source-owned payload root — must reject (circular after==after is forbidden).
    foreign_payload = leaf_hash("replace-assurance-4.foreign_payload.v1", "A")
    forged = replace(
        good,
        operation=replace(
            good.operation,
            payload_root=foreign_payload,
            operation_root=leaf_hash(
                "lawvm.exact_node_replace_check.operation.v1",
                {
                    "operation_id": good.operation.operation_id,
                    "subject_path": [[k, v] for k, v in good.operation.subject_path],
                    "payload_root": foreign_payload,
                    "replace_action_root": good.operation.replace_action_root,
                },
            ),
        ),
    )
    result = check_exact_node_replace_transition(forged)
    assert type(result) is PayloadMismatch


def test_distinct_replace_action_roots_yield_distinct_closed_operation_subjects() -> None:
    """Same target/payload under a different action commitment is a different closed op."""

    from dataclasses import replace

    from lawvm.core.exact_node_replace_check import (
        Checked,
        InvalidInput,
        check_exact_node_replace_transition,
    )
    from lawvm.core.promotion_chain_carriers.state_snapshot import ImmutableIRStateSnapshot
    from lawvm.core.tree_ops import replace_at_witnessed
    from lawvm.finland.exact_node_replace_seal_adapter import (
        project_finland_exact_node_replace_transition,
    )
    from lawvm.substrate.roots import leaf_hash

    population, parent_ir = _verified_closed_population()
    attempts = _transaction_attempt_population(population, parent_ir)
    member = population.members[0]
    attempt = attempts.attempts[0]
    assert attempt.binding.selected_candidate is not None
    assert member.payload is not None
    assert member.payload_value_root is not None
    assert member.replace_action_root is not None
    selected = attempt.binding.selected_candidate.resolved_path
    before_snap = ImmutableIRStateSnapshot(exclusively_owned_root=parent_ir)
    before_tree = before_snap.to_ir_node()
    write = replace_at_witnessed(
        before_tree,
        selected,
        member.payload,
        op_id=member.member_identity,
        helper="probe",
    )
    after_snap = ImmutableIRStateSnapshot(exclusively_owned_root=write.tree)
    source_owned = project_finland_exact_node_replace_transition(
        operation_id=member.member_identity,
        subject_path=selected,
        payload_value_root=member.payload_value_root,
        replace_action_root=member.replace_action_root,
        before_state_root=before_snap.snapshot_root,
        after_state_root=after_snap.snapshot_root,
        before_tree=before_tree,
        after_tree=write.tree,
        receipt=write.receipt,
        audit=write.audit,
        population_complete=True,
    )
    foreign_action = leaf_hash("replace-assurance-4.foreign_action.v1", "B")
    foreign_action_subject = project_finland_exact_node_replace_transition(
        operation_id=member.member_identity,
        subject_path=selected,
        payload_value_root=member.payload_value_root,
        replace_action_root=foreign_action,
        before_state_root=before_snap.snapshot_root,
        after_state_root=after_snap.snapshot_root,
        before_tree=before_tree,
        after_tree=write.tree,
        receipt=write.receipt,
        audit=write.audit,
        population_complete=True,
    )
    assert type(check_exact_node_replace_transition(source_owned)) is Checked
    assert type(check_exact_node_replace_transition(foreign_action_subject)) is Checked
    assert (
        foreign_action_subject.operation.operation_root
        != source_owned.operation.operation_root
    )
    # Changing only the action field without recomputing operation_root is InvalidInput.
    forged = replace(
        source_owned,
        operation=replace(
            source_owned.operation,
            replace_action_root=foreign_action,
        ),
    )
    assert type(check_exact_node_replace_transition(forged)) is InvalidInput


def test_attrs_only_payload_alteration_is_visible_to_seal_adapter() -> None:
    """Attrs-inclusive root recipe sees attr-only drift the structural hash misses."""

    from lawvm.core.ir import IRNode
    from lawvm.core.semantic_types import IRNodeKind
    from lawvm.core.ir_helpers import structural_subtree_hash
    from lawvm.finland.exact_node_replace_seal_adapter import (
        attrs_inclusive_payload_value_root,
    )

    base = IRNode(kind=IRNodeKind.SECTION, label="1", text="body", attrs={"eId": "sec_1"})
    attrs_only = IRNode(
        kind=IRNodeKind.SECTION,
        label="1",
        text="body",
        attrs={"eId": "sec_1", "note": "drift"},
    )
    assert structural_subtree_hash(base) == structural_subtree_hash(attrs_only)
    assert attrs_inclusive_payload_value_root(base) != attrs_inclusive_payload_value_root(
        attrs_only
    )
