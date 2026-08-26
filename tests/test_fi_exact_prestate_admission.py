"""Tests for Finland exact-prestate binding and phase-local admission."""


import ast
import copy
import os
import sqlite3
from dataclasses import replace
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
from lawvm.finland.exact_prestate_binding import (
    FinlandExactPrestateSectionLabel,
    FinlandExactPrestateEligibilityTerminal,
    FinlandExactPrestateBindingTerminal,
    bind_finland_exact_prestate,
)
from lawvm.finland.exact_prestate_binding_check import (
    check_finland_exact_prestate_binding,
)
from lawvm.finland.helpers import _fi_label_postprocessor
from lawvm.finland.phase_local_admission import (
    FinlandAdmissionAttemptTerminal,
    FinlandReplaceAttemptTerminal,
)
from lawvm.finland.phase_local_admission_check import (
    check_finland_replace_attempt_population,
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
    FinlandStructuralReplaceTransitionContext,
    build_finland_structural_replace_transition_population,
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


def _transition_context(
    base_ir: IRNode | None,
    revision: int = 0,
) -> FinlandStructuralReplaceTransitionContext:
    root = (
        "sha256:" + ("00" * 32)
        if base_ir is None
        else ImmutableIRStateSnapshot(exclusively_owned_root=base_ir).snapshot_root
    )
    return FinlandStructuralReplaceTransitionContext(
        before_state_root=root,
        initial_state_revision=revision,
    )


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


def _synthetic_body(*children: IRNode) -> IRNode:
    return IRNode(kind=IRNodeKind.BODY, label=None, text="", children=children)


def _synthetic_section(label: str, text: str = "section text") -> IRNode:
    return IRNode(kind=IRNodeKind.SECTION, label=label, text=text, children=())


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
        transition_context=_transition_context(immediate_state, state_revision),
        replace_attempt_populations_out=attempts,
    )
    assert len(attempts) == 1
    return attempts[0]


def test_checker_modules_do_not_import_builders() -> None:
    binding_check = Path(
        "src/lawvm/finland/exact_prestate_binding_check.py"
    ).read_text(encoding="utf-8")
    assert "plan_equivalent_candidate_root" not in binding_check
    assert "occupancy_fact_root" not in binding_check
    assert "_iter_section_paths" not in binding_check
    admission_check = Path(
        "src/lawvm/finland/phase_local_admission_check.py"
    ).read_text(encoding="utf-8")
    binding_tree = ast.parse(binding_check)
    admission_tree = ast.parse(admission_check)
    for tree in (binding_tree, admission_tree):
        for node in ast.walk(tree):
            if isinstance(node, ast.ImportFrom) and node.module:
                assert "exact_prestate_binding" not in (node.module or "") or node.module.endswith(
                    "_check"
                ) or node.module == "lawvm.finland.exact_prestate_binding"
                if node.module == "lawvm.finland.exact_prestate_binding":
                    names = {alias.name for alias in node.names}
                    assert "bind_finland_exact_prestate" not in names
                if node.module == "lawvm.finland.phase_local_admission":
                    names = {alias.name for alias in node.names}
                    assert "build_finland_replace_attempt" not in names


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


def test_real_witness_binds_and_admits_sections_sequentially() -> None:
    population, parent_ir = _verified_closed_population()
    attempts = _transaction_attempt_population(population, parent_ir)
    check_finland_replace_attempt_population(attempts)
    assert attempts.coverage_total == 2
    assert attempts.authorizes_mutation is False
    assert attempts.replay_authorized is False
    assert tuple(attempt.label for attempt in attempts.attempts) == ("3", "4")
    assert all(
        attempt.terminal
        in {
            FinlandReplaceAttemptTerminal.APPLIED_CANDIDATE_SELECTED,
            FinlandReplaceAttemptTerminal.NO_WRITE,
        }
        for attempt in attempts.attempts
    )
    first, second = attempts.attempts
    assert first.binding.terminal is FinlandExactPrestateBindingTerminal.BINDING_EXACTLY_ONE
    assert second.binding.terminal is FinlandExactPrestateBindingTerminal.BINDING_EXACTLY_ONE
    assert first.admission_attempt is not None
    assert first.admission_attempt.terminal is FinlandAdmissionAttemptTerminal.ADMITTED
    assert first.admission_attempt.authorizes_mutation is False
    assert first.admission_attempt.replay_authorized is False
    assert first.admission_attempt.grants_execution_permit is False
    assert second.admission_attempt is not None
    assert second.admission_attempt.terminal is FinlandAdmissionAttemptTerminal.ADMITTED
    if first.terminal is FinlandReplaceAttemptTerminal.APPLIED_CANDIDATE_SELECTED:
        assert second.before_state_root == first.after_state_root
        assert second.binding.prestate_snapshot_root == first.after_state_root
        assert first.before_state_root != first.after_state_root
    else:
        assert second.before_state_root == first.before_state_root
    # The source-order transaction folds private copies; serving input remains untouched.
    from lawvm.core.promotion_chain_carriers.state_snapshot import ImmutableIRStateSnapshot

    assert (
        ImmutableIRStateSnapshot(exclusively_owned_root=parent_ir).snapshot_root
        == first.before_state_root
    )


def test_attrs_tamper_flips_prestate_commitment() -> None:
    population, parent_ir = _verified_closed_population()
    member = population.members[0]
    clean = bind_finland_exact_prestate(
        member=member,
        affected_work_id=population.request.affected_work_id,
        immediate_state=parent_ir,
        state_revision=0,
        attempt_order=0,
    )
    check_finland_exact_prestate_binding(clean)
    assert clean.terminal is FinlandExactPrestateBindingTerminal.BINDING_EXACTLY_ONE
    from lawvm.core.frozen_values import FrozenDict

    def _with_attr(node: IRNode) -> IRNode:
        attrs = dict(node.attrs)
        attrs["fi_test_prestate_tamper"] = "1"
        return IRNode(
            kind=node.kind,
            label=node.label,
            text=node.text,
            attrs=FrozenDict(attrs),
            children=tuple(_with_attr(child) for child in node.children),
        )

    tampered = _with_attr(parent_ir)
    dirty = bind_finland_exact_prestate(
        member=member,
        affected_work_id=population.request.affected_work_id,
        immediate_state=tampered,
        state_revision=0,
        attempt_order=0,
    )
    assert dirty.prestate_snapshot_root != clean.prestate_snapshot_root


def test_supplied_snapshot_rejects_live_prestate_drift() -> None:
    population, parent_ir = _verified_closed_population()
    member = population.members[0]
    from lawvm.core.promotion_chain_carriers.state_snapshot import (
        ImmutableIRStateSnapshot,
    )

    snapshot = ImmutableIRStateSnapshot(exclusively_owned_root=parent_ir)
    drifted = IRNode(
        kind=parent_ir.kind,
        label=parent_ir.label,
        text=parent_ir.text + " drift",
        attrs=parent_ir.attrs,
        children=parent_ir.children,
    )
    binding = bind_finland_exact_prestate(
        member=member,
        affected_work_id=population.request.affected_work_id,
        immediate_state=drifted,
        state_revision=0,
        attempt_order=0,
        prestate_snapshot=snapshot,
    )
    assert binding.terminal is FinlandExactPrestateBindingTerminal.BINDING_UNAVAILABLE
    assert "differs" in binding.detail


def test_absent_target_is_binding_rejected_not_silent_fallback() -> None:
    population, parent_ir = _verified_closed_population()
    empty = IRNode(kind=IRNodeKind.BODY, label=None, text="", children=())
    member = population.members[0]
    binding = bind_finland_exact_prestate(
        member=member,
        affected_work_id=population.request.affected_work_id,
        immediate_state=empty,
        state_revision=0,
        attempt_order=0,
    )
    check_finland_exact_prestate_binding(binding)
    assert (
        binding.terminal
        is FinlandExactPrestateBindingTerminal.BINDING_NO_ELIGIBLE_CANDIDATE
    )
    assert binding.selected_candidate is None


def test_complete_denominator_retains_nonmatching_rows_and_selects_one() -> None:
    population, _parent_ir = _verified_closed_population()
    member = population.members[0]
    state = _synthetic_body(
        _synthetic_section("9", "unrelated"),
        _synthetic_section(member.label, "replacement slot"),
        _synthetic_section("10", "unrelated"),
    )
    binding = bind_finland_exact_prestate(
        member=member,
        affected_work_id=population.request.affected_work_id,
        immediate_state=state,
        state_revision=0,
        attempt_order=0,
    )
    assert binding.terminal is FinlandExactPrestateBindingTerminal.BINDING_EXACTLY_ONE
    assert not hasattr(binding, "prestate_snapshot")
    assert len(binding.candidate_population) == 3
    assert sum(
        row.eligibility_terminal is FinlandExactPrestateEligibilityTerminal.ELIGIBLE
        for row in binding.candidate_population
    ) == 1
    assert binding.selected_candidate is not None
    from lawvm.core.promotion_chain_carriers.state_snapshot import ImmutableIRStateSnapshot

    check_finland_exact_prestate_binding(
        binding,
        prestate_snapshot=ImmutableIRStateSnapshot(exclusively_owned_root=state),
        planning_envelope=binding.planning_envelope,
    )


def test_no_exact_match_retains_the_complete_denominator() -> None:
    population, _parent_ir = _verified_closed_population()
    member = population.members[0]
    state = _synthetic_body(
        _synthetic_section("9", "unrelated"),
        _synthetic_section("10", "unrelated"),
    )
    binding = bind_finland_exact_prestate(
        member=member,
        affected_work_id=population.request.affected_work_id,
        immediate_state=state,
        state_revision=0,
        attempt_order=0,
    )
    assert (
        binding.terminal
        is FinlandExactPrestateBindingTerminal.BINDING_NO_ELIGIBLE_CANDIDATE
    )
    assert len(binding.candidate_population) == 2
    assert all(
        row.eligibility_terminal
        is FinlandExactPrestateEligibilityTerminal.REJECTED_BY_EXACT_PREDICATE
        for row in binding.candidate_population
    )
    assert binding.selected_candidate is None


def test_unlabeled_section_owns_a_typed_denominator_row() -> None:
    """An unlabeled section occurrence is a denominator row, never a failure.

    The complete-denominator claim requires every section occurrence in the
    envelope to own one row; an unlabeled occurrence is typed rejected, and
    the exact labeled target still binds.
    """

    population, _parent_ir = _verified_closed_population()
    member = population.members[0]
    unlabeled = IRNode(kind=IRNodeKind.SECTION, label=None, text="unlabeled occurrence", children=())
    state = _synthetic_body(
        unlabeled,
        _synthetic_section(member.label, "replacement slot"),
    )
    binding = bind_finland_exact_prestate(
        member=member,
        affected_work_id=population.request.affected_work_id,
        immediate_state=state,
        state_revision=0,
        attempt_order=0,
    )
    assert binding.terminal is FinlandExactPrestateBindingTerminal.BINDING_EXACTLY_ONE
    assert binding.selected_candidate is not None
    assert binding.selected_candidate.label == member.label
    assert len(binding.candidate_population) == 2
    unlabeled_rows = [row for row in binding.candidate_population if row.label is None]
    assert len(unlabeled_rows) == 1
    row = unlabeled_rows[0]
    assert row.eligibility_terminal is (
        FinlandExactPrestateEligibilityTerminal.REJECTED_BY_EXACT_PREDICATE
    )
    assert "section occurrence" in row.eligibility_reason
    assert row.resolved_path is None
    from lawvm.core.promotion_chain_carriers.state_snapshot import ImmutableIRStateSnapshot

    check_finland_exact_prestate_binding(
        binding,
        prestate_snapshot=ImmutableIRStateSnapshot(exclusively_owned_root=state),
        planning_envelope=binding.planning_envelope,
    )


def test_unlabeled_candidate_row_can_never_be_eligible_or_exact_match() -> None:
    population, _parent_ir = _verified_closed_population()
    member = population.members[0]
    state = _synthetic_body(_synthetic_section(member.label, "replacement slot"))
    binding = bind_finland_exact_prestate(
        member=member,
        affected_work_id=population.request.affected_work_id,
        immediate_state=state,
        state_revision=0,
        attempt_order=0,
    )
    assert binding.selected_candidate is not None
    template = binding.selected_candidate
    from dataclasses import replace as dc_replace

    assert template.resolved_path is not None
    with pytest.raises(ValueError, match="unlabeled section rows"):
        dc_replace(
            template,
            section_label=FinlandExactPrestateSectionLabel(value=None),
            resolved_path=template.resolved_path[:-1] + (("section", ""),),
            snapshot_local_coordinate=template.snapshot_local_coordinate[:-1]
            + (
            dc_replace(
                template.snapshot_local_coordinate[-1],
                label=FinlandExactPrestateSectionLabel(value=None),
            ),
            ),
        )


def test_equal_duplicate_exact_rows_remain_eligible_but_binding_is_withheld() -> None:
    population, _parent_ir = _verified_closed_population()
    member = population.members[0]
    duplicate_a = _synthetic_section(member.label, "equal content")
    duplicate_b = _synthetic_section(member.label, "equal content")
    state = _synthetic_body(duplicate_a, duplicate_b)
    binding = bind_finland_exact_prestate(
        member=member,
        affected_work_id=population.request.affected_work_id,
        immediate_state=state,
        state_revision=0,
        attempt_order=0,
    )
    assert (
        binding.terminal
        is FinlandExactPrestateBindingTerminal.BINDING_WITHHELD_AMBIGUOUS
    )
    assert binding.selected_candidate is None
    assert len(binding.candidate_population) == 2
    assert all(
        row.eligibility_terminal is FinlandExactPrestateEligibilityTerminal.ELIGIBLE
        for row in binding.candidate_population
    )
    assert binding.candidate_population[0].snapshot_local_coordinate != (
        binding.candidate_population[1].snapshot_local_coordinate
    )
    assert binding.candidate_population[0].candidate_root != (
        binding.candidate_population[1].candidate_root
    )


def test_unavailable_exact_row_is_a_blocking_binding_terminal(monkeypatch: pytest.MonkeyPatch) -> None:
    """The producer blocker is typed; the full checker rejects forged absence."""

    population, _parent_ir = _verified_closed_population()
    member = population.members[0]
    state = _synthetic_body(_synthetic_section(member.label, "target"))
    import lawvm.finland.exact_prestate_binding as producer_module
    import lawvm.finland.exact_prestate_binding_check as checker_module

    original_capture = producer_module._capture_state_snapshot
    original_check = checker_module.check_finland_exact_prestate_binding

    def _unavailable_target(node: IRNode):
        if node.kind is IRNodeKind.SECTION and node.label == member.label:
            return None, "synthetic target snapshot unavailable"
        return original_capture(node)

    monkeypatch.setattr(producer_module, "_capture_state_snapshot", _unavailable_target)
    monkeypatch.setattr(
        checker_module,
        "check_finland_exact_prestate_binding",
        lambda *args, **kwargs: None,
    )
    binding = producer_module.bind_finland_exact_prestate(
        member=member,
        affected_work_id=population.request.affected_work_id,
        immediate_state=state,
        state_revision=0,
        attempt_order=0,
    )
    assert binding.terminal is FinlandExactPrestateBindingTerminal.BINDING_UNAVAILABLE
    assert binding.selected_candidate is None
    assert len(binding.candidate_population) == 1
    assert (
        binding.candidate_population[0].eligibility_terminal
        is FinlandExactPrestateEligibilityTerminal.UNAVAILABLE
    )
    original_check(
        binding,
    )
    from lawvm.core.promotion_chain_carriers.state_snapshot import ImmutableIRStateSnapshot

    with pytest.raises(ValueError, match="candidate subtree root"):
        original_check(
            binding,
            prestate_snapshot=ImmutableIRStateSnapshot(exclusively_owned_root=state),
            planning_envelope=binding.planning_envelope,
        )


def test_nested_section_occurrence_is_in_denominator_with_structural_coordinate() -> None:
    population, _parent_ir = _verified_closed_population()
    member = population.members[0]
    nested = IRNode(
        kind=IRNodeKind.CHAPTER,
        label="I",
        text="chapter",
        children=(
            _synthetic_section(member.label, "nested target"),
            _synthetic_section("9", "nested other"),
        ),
    )
    state = _synthetic_body(nested, _synthetic_section("10", "sibling"))
    binding = bind_finland_exact_prestate(
        member=member,
        affected_work_id=population.request.affected_work_id,
        immediate_state=state,
        state_revision=0,
        attempt_order=0,
    )
    assert binding.terminal is FinlandExactPrestateBindingTerminal.BINDING_EXACTLY_ONE
    assert len(binding.candidate_population) == 3
    assert binding.selected_candidate is not None
    assert binding.selected_candidate.resolved_path == (
        ("chapter", "I"),
        ("section", member.label),
    )


def test_full_checker_rejects_a_coherently_rehashed_row_tamper() -> None:
    population, _parent_ir = _verified_closed_population()
    member = population.members[0]
    state = _synthetic_body(
        _synthetic_section(member.label, "target"),
        _synthetic_section("9", "unrelated"),
    )
    binding = bind_finland_exact_prestate(
        member=member,
        affected_work_id=population.request.affected_work_id,
        immediate_state=state,
        state_revision=0,
        attempt_order=0,
    )
    forged = replace(
        binding.candidate_population[1],
        resolved_path=(("chapter", "forged"), ("section", "9")),
    )
    object.__setattr__(binding, "candidate_population", (binding.candidate_population[0], forged))
    from lawvm.finland.exact_prestate_binding_check import (
        recompute_finland_exact_prestate_binding_root,
    )

    object.__setattr__(binding, "binding_root", recompute_finland_exact_prestate_binding_root(binding))
    from lawvm.core.promotion_chain_carriers.state_snapshot import ImmutableIRStateSnapshot

    with pytest.raises(ValueError, match="independent enumeration"):
        check_finland_exact_prestate_binding(
            binding,
            prestate_snapshot=ImmutableIRStateSnapshot(exclusively_owned_root=state),
            planning_envelope=binding.planning_envelope,
        )


def test_full_checker_isolated_from_producer_enumerator_and_root_helpers(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    population, _parent_ir = _verified_closed_population()
    member = population.members[0]
    state = _synthetic_body(_synthetic_section(member.label, "target"))
    binding = bind_finland_exact_prestate(
        member=member,
        affected_work_id=population.request.affected_work_id,
        immediate_state=state,
        state_revision=0,
        attempt_order=0,
    )
    import lawvm.finland.exact_prestate_binding as producer_module

    def _poison(*args, **kwargs):
        raise AssertionError("checker called a producer helper")

    monkeypatch.setattr(producer_module, "_iter_section_paths", _poison)
    monkeypatch.setattr(producer_module, "plan_equivalent_candidate_root", _poison)
    monkeypatch.setattr(producer_module, "occupancy_fact_root", _poison)
    from lawvm.core.promotion_chain_carriers.state_snapshot import ImmutableIRStateSnapshot

    check_finland_exact_prestate_binding(
        binding,
        prestate_snapshot=ImmutableIRStateSnapshot(exclusively_owned_root=state),
        planning_envelope=binding.planning_envelope,
    )


def test_production_binder_invokes_full_ephemeral_checker(monkeypatch: pytest.MonkeyPatch) -> None:
    population, _parent_ir = _verified_closed_population()
    member = population.members[0]
    state = _synthetic_body(_synthetic_section(member.label, "target"))
    import lawvm.finland.exact_prestate_binding_check as checker_module

    calls = {"full": 0}
    original = checker_module.check_finland_exact_prestate_binding

    def _counted(*args, **kwargs):
        assert kwargs.get("prestate_snapshot") is not None
        assert kwargs.get("planning_envelope") is not None
        calls["full"] += 1
        return original(*args, **kwargs)

    monkeypatch.setattr(checker_module, "check_finland_exact_prestate_binding", _counted)
    bind_finland_exact_prestate(
        member=member,
        affected_work_id=population.request.affected_work_id,
        immediate_state=state,
        state_revision=0,
        attempt_order=0,
    )
    assert calls["full"] == 1


def test_no_eligible_and_ambiguous_bindings_share_admission_absent_path() -> None:
    population, _parent_ir = _verified_closed_population()
    first_member = population.members[0]
    state = _synthetic_body(
        _synthetic_section(first_member.label, "duplicate"),
        _synthetic_section(first_member.label, "duplicate"),
    )
    attempts = _transaction_attempt_population(population, state)
    check_finland_replace_attempt_population(attempts)
    assert attempts.attempts[0].binding.terminal is (
        FinlandExactPrestateBindingTerminal.BINDING_WITHHELD_AMBIGUOUS
    )
    assert attempts.attempts[1].binding.terminal is (
        FinlandExactPrestateBindingTerminal.BINDING_NO_ELIGIBLE_CANDIDATE
    )
    assert all(
        attempt.terminal is FinlandReplaceAttemptTerminal.BINDING_REJECTED
        and attempt.admission_attempt is None
        for attempt in attempts.attempts
    )


def test_unavailable_immediate_state_is_unavailable_terminal() -> None:
    population, _parent_ir = _verified_closed_population()
    attempts = _transaction_attempt_population(population, None)
    check_finland_replace_attempt_population(attempts)
    assert attempts.coverage_applied_or_no_write == 0
    assert all(
        attempt.terminal is FinlandReplaceAttemptTerminal.UNAVAILABLE
        for attempt in attempts.attempts
    )


def test_checker_rejects_forged_population_root() -> None:
    population, parent_ir = _verified_closed_population()
    attempts = _transaction_attempt_population(population, parent_ir)
    check_finland_replace_attempt_population(attempts)
    object.__setattr__(
        attempts,
        "population_root",
        leaf_hash("forged.domain.v1", {"x": 1}),
    )
    with pytest.raises(ValueError, match="population_root"):
        check_finland_replace_attempt_population(attempts)


def test_checker_rejects_forged_retained_admission_decision() -> None:
    population, parent_ir = _verified_closed_population()
    attempts = _transaction_attempt_population(population, parent_ir)
    account = attempts.attempts[0].admission_attempt
    assert account is not None
    object.__setattr__(
        account,
        "decision_root",
        leaf_hash("forged.admission.decision.v2", {"admitted": True}),
    )
    with pytest.raises(ValueError, match="decision root"):
        check_finland_replace_attempt_population(attempts)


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
    attempts: list = []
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
            replace_attempt_populations_out=attempts,
        ),
    )
    assert len(attempts) == 1
    population = attempts[0]
    check_finland_replace_attempt_population(population)
    assert population.authorizes_mutation is False
    assert population.coverage_total == 2
    assert [op.op_id for op in operations_off] == [op.op_id for op in operations_on]
    assert len(operations_off) == len(operations_on)
    assert formula_rows and formula_rows_on


def test_without_source_formula_request_transaction_is_not_called(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Transaction sealing activates only on the selected-family source route."""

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


def test_source_formula_route_seals_replace_transactions_without_attempt_sink(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Direct consumer seals transactions on the source-formula route."""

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


def test_builder_source_does_not_reference_deleted_rails() -> None:
    for path in (
        "src/lawvm/finland/exact_prestate_binding.py",
        "src/lawvm/finland/phase_local_admission.py",
    ):
        text = Path(path).read_text(encoding="utf-8")
        assert "amendment_member_prestate" not in text
        assert "amendment_member_admission" not in text
        assert "exact_section_replace" not in text
        assert "structural_subtree_hash" not in text
        assert "_dry_run_after_state" not in text
        assert "from lawvm.core.tree_ops import replace_at" not in text
