"""Tests for Finland exact-prestate binding and phase-local admission."""

from __future__ import annotations

import ast
import copy
import os
import sqlite3
from pathlib import Path

import lxml.etree as etree
import pytest

from lawvm.core.expression_account import LanguageTag
from lawvm.core.ir import IRNode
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
    FinlandExactPrestateBindingTerminal,
    bind_finland_exact_prestate,
)
from lawvm.finland.exact_prestate_binding_check import (
    check_finland_exact_prestate_binding,
)
from lawvm.finland.helpers import _fi_label_postprocessor
from lawvm.finland.phase_local_admission import (
    FinlandReplaceAttemptTerminal,
    build_finland_replace_attempt_population,
    observe_finland_replace_attempt_population,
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


def test_checker_modules_do_not_import_builders() -> None:
    binding_check = Path(
        "src/lawvm/finland/exact_prestate_binding_check.py"
    ).read_text(encoding="utf-8")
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
                    assert "build_finland_replace_attempt_population" not in names
                    assert "observe_finland_replace_attempt_population" not in names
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
    attempts = observe_finland_replace_attempt_population(
        member_effect_population=population,
        immediate_state=parent_ir,
        state_revision=0,
        admission_mode="observe",
    )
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
    assert first.binding.terminal is FinlandExactPrestateBindingTerminal.CANDIDATE_SELECTED
    assert second.binding.terminal is FinlandExactPrestateBindingTerminal.CANDIDATE_SELECTED
    assert first.admission is not None and first.admission.admitted
    assert second.admission is not None and second.admission.admitted
    if first.terminal is FinlandReplaceAttemptTerminal.APPLIED_CANDIDATE_SELECTED:
        assert second.before_state_root == first.after_state_root
        assert first.before_state_root != first.after_state_root
    else:
        assert second.before_state_root == first.before_state_root
    # Live parent tree must remain untouched by observation dry-run.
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
    assert clean.terminal is FinlandExactPrestateBindingTerminal.CANDIDATE_SELECTED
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
    assert binding.terminal is FinlandExactPrestateBindingTerminal.BINDING_REJECTED
    assert binding.selected_candidate is None


def test_unavailable_immediate_state_is_unavailable_terminal() -> None:
    population, _parent_ir = _verified_closed_population()
    attempts = build_finland_replace_attempt_population(
        member_effect_population=population,
        immediate_state=None,
        state_revision=0,
    )
    check_finland_replace_attempt_population(attempts)
    assert attempts.coverage_applied_or_no_write == 0
    assert all(
        attempt.terminal is FinlandReplaceAttemptTerminal.UNAVAILABLE
        for attempt in attempts.attempts
    )


def test_checker_rejects_forged_population_root() -> None:
    population, parent_ir = _verified_closed_population()
    attempts = build_finland_replace_attempt_population(
        member_effect_population=population,
        immediate_state=parent_ir,
        state_revision=0,
    )
    check_finland_replace_attempt_population(attempts)
    object.__setattr__(
        attempts,
        "population_root",
        leaf_hash("forged.domain.v1", {"x": 1}),
    )
    with pytest.raises(ValueError, match="population_root"):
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


def test_without_source_formula_request_replace_attempt_builder_is_not_called(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Attempt/seal/consumer activate only on the source-formula selected-family route."""

    if not _farchive_available():
        pytest.skip("data/finlex.farchive not present; skipping real FI path")
    import lawvm.finland.phase_local_admission as admission_mod

    calls = {"n": 0}
    original = admission_mod.observe_finland_replace_attempt_population

    def _counted(*args, **kwargs):
        calls["n"] += 1
        return original(*args, **kwargs)

    monkeypatch.setattr(
        admission_mod,
        "observe_finland_replace_attempt_population",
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


def test_source_formula_route_builds_replace_attempts_without_attempt_sink(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Direct consumer seals attempts on the source-formula route even without attempt sinks."""

    if not _farchive_available():
        pytest.skip("data/finlex.farchive not present; skipping real FI path")
    import lawvm.finland.phase_local_admission as admission_mod

    calls = {"n": 0}
    original = admission_mod.observe_finland_replace_attempt_population

    def _counted(*args, **kwargs):
        calls["n"] += 1
        return original(*args, **kwargs)

    monkeypatch.setattr(
        admission_mod,
        "observe_finland_replace_attempt_population",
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
