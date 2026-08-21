"""Tests for Finland direct source-order consumer of sealed transitions."""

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
    seal_finland_structural_replace_transition_population,
)
from lawvm.finland.structural_replace_transition_check import (
    check_finland_structural_replace_transition_population,
)
from lawvm.finland.structural_replace_transition_consumer import (
    consume_finland_structural_replace_transition_outcomes,
    reject_selected_family_resolved_op_reconstruction,
    resolved_op_covered_by_structural_replace_consumer,
)
from lawvm.finland.structural_replace_transition_consumer_check import (
    check_finland_structural_replace_consumer_account,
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


def test_checker_modules_do_not_import_builders() -> None:
    check_src = Path(
        "src/lawvm/finland/structural_replace_transition_consumer_check.py"
    ).read_text(encoding="utf-8")
    tree = ast.parse(check_src)
    for node in ast.walk(tree):
        if isinstance(node, ast.ImportFrom) and node.module:
            if node.module == "lawvm.finland.structural_replace_transition":
                names = {alias.name for alias in node.names}
                assert "build_finland_structural_replace_transition" not in names
                assert "seal_finland_structural_replace_transition_population" not in names
                assert "build_finland_structural_replace_transition_population" not in names
            if node.module == "lawvm.finland.structural_replace_transition_consumer":
                names = {alias.name for alias in node.names}
                assert "consume_finland_structural_replace_transition_outcomes" not in names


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


def test_consumer_source_does_not_reference_deleted_rails() -> None:
    for relative in (
        "src/lawvm/finland/structural_replace_transition_consumer.py",
        "src/lawvm/finland/structural_replace_transition_consumer_check.py",
    ):
        text = Path(relative).read_text(encoding="utf-8")
        assert "amendment_member_prestate" not in text
        assert "amendment_member_admission" not in text
        assert "amendment_member_apply" not in text
        assert "amendment_member_serving" not in text
        assert "exact_section_replace" not in text


def test_real_witness_consumer_conserves_sequential_sealed_outcomes() -> None:
    population, parent_ir = _verified_closed_population()
    before_root = ImmutableIRStateSnapshot(
        exclusively_owned_root=parent_ir
    ).snapshot_root
    sealed, fold_state = seal_finland_structural_replace_transition_population(
        member_effect_population=population,
        immediate_state=parent_ir,
        state_revision=0,
    )
    check_finland_structural_replace_transition_population(sealed)
    account = consume_finland_structural_replace_transition_outcomes(
        sealed_population=sealed,
        fold_state=fold_state,
        expected_before_state_root=before_root,
    )
    check_finland_structural_replace_consumer_account(account)
    assert account.coverage_total == 2
    assert account.coverage_folded == 2
    assert account.coverage_residual == 0
    assert tuple(binding.label for binding in account.bindings) == ("3", "4")
    assert account.authorizes_mutation is False
    assert account.replay_authorized is False
    assert account.grants_execution_permit is False
    first, second = account.bindings
    if first.terminal is FinlandStructuralReplaceTransitionTerminal.APPLIED:
        assert second.before_state_root == first.after_state_root
    else:
        assert second.before_state_root == first.before_state_root
    assert account.folded_after_state_root == second.after_state_root
    assert fold_state is not None
    assert (
        ImmutableIRStateSnapshot(exclusively_owned_root=fold_state).snapshot_root
        == account.folded_after_state_root
    )
    # Sealing must not mutate the caller's serving tree.
    assert (
        ImmutableIRStateSnapshot(exclusively_owned_root=parent_ir).snapshot_root
        == before_root
    )


def test_consumer_rejects_forged_account_root() -> None:
    population, parent_ir = _verified_closed_population()
    before_root = ImmutableIRStateSnapshot(
        exclusively_owned_root=parent_ir
    ).snapshot_root
    sealed, fold_state = seal_finland_structural_replace_transition_population(
        member_effect_population=population,
        immediate_state=parent_ir,
        state_revision=0,
    )
    account = consume_finland_structural_replace_transition_outcomes(
        sealed_population=sealed,
        fold_state=fold_state,
        expected_before_state_root=before_root,
    )
    check_finland_structural_replace_consumer_account(account)
    object.__setattr__(
        account,
        "account_root",
        leaf_hash("forged.consumer.domain.v1", {"x": 1}),
    )
    with pytest.raises(ValueError, match="account_root"):
        check_finland_structural_replace_consumer_account(account)


def test_consumer_rejects_reordered_bindings() -> None:
    population, parent_ir = _verified_closed_population()
    before_root = ImmutableIRStateSnapshot(
        exclusively_owned_root=parent_ir
    ).snapshot_root
    sealed, fold_state = seal_finland_structural_replace_transition_population(
        member_effect_population=population,
        immediate_state=parent_ir,
        state_revision=0,
    )
    account = consume_finland_structural_replace_transition_outcomes(
        sealed_population=sealed,
        fold_state=fold_state,
        expected_before_state_root=before_root,
    )
    swapped = (account.bindings[1], account.bindings[0])
    object.__setattr__(account, "bindings", swapped)
    with pytest.raises(ValueError, match="source order|bindings"):
        check_finland_structural_replace_consumer_account(account)


def test_consumer_rejects_tampered_fold_state() -> None:
    population, parent_ir = _verified_closed_population()
    before_root = ImmutableIRStateSnapshot(
        exclusively_owned_root=parent_ir
    ).snapshot_root
    sealed, fold_state = seal_finland_structural_replace_transition_population(
        member_effect_population=population,
        immediate_state=parent_ir,
        state_revision=0,
    )
    assert fold_state is not None
    empty = IRNode(kind=IRNodeKind.BODY, label=None, text="", children=())
    with pytest.raises(ValueError, match="fold_state root"):
        consume_finland_structural_replace_transition_outcomes(
            sealed_population=sealed,
            fold_state=empty,
            expected_before_state_root=before_root,
        )


def test_process_path_consumer_folds_and_omits_selected_family_resolved_op_mint() -> None:
    if not _farchive_available():
        pytest.skip("data/finlex.farchive not present; skipping real FI path")
    corpus = get_corpus()
    parent_xml = corpus.read_source("2023/127")
    assert parent_xml is not None
    context = StatuteContext.from_xml(parent_xml, _fi_label_postprocessor)
    base_ir = copy.deepcopy(context.base_ir)
    before_root = ImmutableIRStateSnapshot(
        exclusively_owned_root=base_ir
    ).snapshot_root

    compiled: list = []
    consumers: list = []
    transitions: list = []
    result = process_muutoslaki(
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
            source_formula_occurrence_results_out=[],
            compiled_ops_out=compiled,
            structural_replace_transition_populations_out=transitions,
            structural_replace_consumer_accounts_out=consumers,
        ),
    )
    assert len(transitions) == 1
    assert len(consumers) == 1
    account = consumers[0]
    check_finland_structural_replace_consumer_account(account)
    assert account.coverage_total == 2
    assert account.expected_before_state_root == before_root
    # Selected-family ResolvedOp mint is deleted: compiled projection must not
    # carry exact whole-section REPLACE rows for sealed consumer labels.
    # Empty compiled alone is not totality — sealed account owns both members.
    assert account.coverage_folded == 2
    assert not any(
        isinstance(row, dict)
        and row.get("target_unit_kind") == "section"
        and row.get("target_norm") in {"3", "4"}
        for row in compiled
    )
    after_root = ImmutableIRStateSnapshot(
        exclusively_owned_root=result.output.ir
    ).snapshot_root
    # Consumer fold installed: after commitment matches sealed account when no
    # later non-selected ops drift the tree.  At minimum the sealed after root
    # must differ from before when an APPLIED terminal exists.
    if any(
        binding.terminal is FinlandStructuralReplaceTransitionTerminal.APPLIED
        for binding in account.bindings
    ):
        assert account.folded_after_state_root != before_root
        assert after_root != before_root


def test_real_witness_consumer_conserves_incumbent_final_root() -> None:
    """2026/87 → 2023/127: consumer fold final IR root equals incumbent apply."""

    if not _farchive_available():
        pytest.skip("data/finlex.farchive not present; skipping real FI path")
    corpus = get_corpus()
    parent_xml = corpus.read_source("2023/127")
    assert parent_xml is not None
    context = StatuteContext.from_xml(parent_xml, _fi_label_postprocessor)
    base_ir = copy.deepcopy(context.base_ir)

    consumers: list = []
    consumer_result = process_muutoslaki(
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
            source_formula_occurrence_results_out=[],
            structural_replace_consumer_accounts_out=consumers,
        ),
    )
    assert len(consumers) == 1
    check_finland_structural_replace_consumer_account(consumers[0])
    first, second = consumers[0].bindings
    assert first.terminal is FinlandStructuralReplaceTransitionTerminal.APPLIED
    assert second.before_state_root == first.after_state_root

    incumbent_result = process_muutoslaki(
        ProcessAmendmentRequest(
            amendment_id="2026/87",
            state=ReplayState(ir=copy.deepcopy(base_ir)),
            ctx=context,
            replay_mode="legal_pit",
            parent_id="2023/127",
            corpus=corpus,
        ),
        ProcessAmendmentSinks(),
    )
    consumer_root = ImmutableIRStateSnapshot(
        exclusively_owned_root=consumer_result.output.ir
    ).snapshot_root
    incumbent_root = ImmutableIRStateSnapshot(
        exclusively_owned_root=incumbent_result.output.ir
    ).snapshot_root
    assert consumer_root == incumbent_root
    assert consumer_root == consumers[0].folded_after_state_root


def test_default_path_without_source_formula_is_noninterfering() -> None:
    if not _farchive_available():
        pytest.skip("data/finlex.farchive not present; skipping real FI path")
    corpus = get_corpus()
    parent_xml = corpus.read_source("2023/127")
    assert parent_xml is not None
    context = StatuteContext.from_xml(parent_xml, _fi_label_postprocessor)
    base_ir = copy.deepcopy(context.base_ir)

    consumers: list = []
    compiled: list = []
    process_muutoslaki(
        ProcessAmendmentRequest(
            amendment_id="2026/87",
            state=ReplayState(ir=copy.deepcopy(base_ir)),
            ctx=context,
            replay_mode="legal_pit",
            parent_id="2023/127",
            corpus=corpus,
        ),
        ProcessAmendmentSinks(
            structural_replace_consumer_accounts_out=consumers,
            compiled_ops_out=compiled,
        ),
    )
    assert consumers == []
    # Without the source-formula route, ordinary ResolvedOp mint remains for
    # other-family / incumbent path — selected-family omit labels are inactive.
    assert any(
        isinstance(row, dict)
        and row.get("target_unit_kind") == "section"
        and row.get("target_norm") in {"3", "4"}
        for row in compiled
    )


def test_reconstruction_leak_guard_rejects_covered_resolved_op() -> None:
    population, parent_ir = _verified_closed_population()
    before_root = ImmutableIRStateSnapshot(
        exclusively_owned_root=parent_ir
    ).snapshot_root
    sealed, fold_state = seal_finland_structural_replace_transition_population(
        member_effect_population=population,
        immediate_state=parent_ir,
        state_revision=0,
    )
    account = consume_finland_structural_replace_transition_outcomes(
        sealed_population=sealed,
        fold_state=fold_state,
        expected_before_state_root=before_root,
    )
    check_finland_structural_replace_consumer_account(account)

    from lawvm.core.ir import LegalAddress
    from lawvm.finland.ops import AmendmentOp, OpType, ResolvedOp

    covered_paths = list(account.covered_target_paths)
    assert covered_paths
    path = covered_paths[0]
    label = path[-1][1]
    leaked = ResolvedOp(
        op=AmendmentOp(
            op_type=OpType.REPLACE,
            target_unit_kind="section",
            target_section=label,
            source_statute="synthetic",
        ),
        muutos_ir=None,
        cross_ir=None,
        amend_sub_ir=None,
        target_norm=label,
        target_unit_kind="section",
        op_id="synthetic_leak",
        _target_address_override=LegalAddress(path=path),
    )
    assert resolved_op_covered_by_structural_replace_consumer(leaked, account)
    with pytest.raises(ValueError, match="FI_SELECTED_FAMILY_RESOLVEDOP_RECONSTRUCTION"):
        reject_selected_family_resolved_op_reconstruction([leaked], account)

    other = ResolvedOp(
        op=AmendmentOp(
            op_type=OpType.REPLACE,
            target_unit_kind="section",
            target_section="99",
            source_statute="synthetic",
        ),
        muutos_ir=None,
        cross_ir=None,
        amend_sub_ir=None,
        target_norm="99",
        target_unit_kind="section",
        op_id="synthetic_other",
        _target_address_override=LegalAddress(path=(("section", "99"),)),
    )
    kept = reject_selected_family_resolved_op_reconstruction([other], account)
    assert kept == [other]


def test_empty_resolved_is_not_totality_without_sealed_account() -> None:
    """Conservation: absence of ResolvedOp mint is not proof of accounting."""

    population, parent_ir = _verified_closed_population()
    before_root = ImmutableIRStateSnapshot(
        exclusively_owned_root=parent_ir
    ).snapshot_root
    sealed, fold_state = seal_finland_structural_replace_transition_population(
        member_effect_population=population,
        immediate_state=parent_ir,
        state_revision=0,
    )
    account = consume_finland_structural_replace_transition_outcomes(
        sealed_population=sealed,
        fold_state=fold_state,
        expected_before_state_root=before_root,
    )
    check_finland_structural_replace_consumer_account(account)
    # Empty apply remainder is allowed only because the sealed account still
    # owns both accepted terminals with typed receipts — not because mint is
    # gone.
    assert reject_selected_family_resolved_op_reconstruction([], account) == []
    assert account.coverage_total == 2
    assert account.coverage_folded == 2
    assert account.coverage_residual == 0
    assert all(
        binding.terminal is FinlandStructuralReplaceTransitionTerminal.APPLIED
        for binding in account.bindings
    )
    assert sealed.coverage_residual == 0


def test_consumer_refuses_residual_terminals_as_resolvedop_fallback() -> None:
    """Hostile: residual sealed terminals must not authorize ResolvedOp fallback."""

    population, parent_ir = _verified_closed_population()
    before_root = ImmutableIRStateSnapshot(
        exclusively_owned_root=parent_ir
    ).snapshot_root
    sealed, fold_state = seal_finland_structural_replace_transition_population(
        member_effect_population=population,
        immediate_state=parent_ir,
        state_revision=0,
    )
    check_finland_structural_replace_transition_population(sealed)
    # Forge a residual terminal on the sealed population without changing
    # coverage math to match — consumer must fail before any ResolvedOp path.
    first = sealed.outcomes[0]
    object.__setattr__(
        first,
        "terminal",
        FinlandStructuralReplaceTransitionTerminal.ADMISSION_ABSENT,
    )
    object.__setattr__(
        sealed,
        "coverage_residual",
        1,
    )
    object.__setattr__(
        sealed,
        "coverage_applied_or_no_write",
        sealed.coverage_total - 1,
    )
    with pytest.raises(ValueError, match="admission_absent|residual|coverage|terminal|account_root"):
        consume_finland_structural_replace_transition_outcomes(
            sealed_population=sealed,
            fold_state=fold_state,
            expected_before_state_root=before_root,
        )
