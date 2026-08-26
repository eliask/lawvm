"""Tests for Finland direct source-order consumer of sealed transitions."""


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
from lawvm.core.mutation_boundary import build_mutation_boundary_report
from lawvm.core.promotion_chain_carriers.state_snapshot import ImmutableIRStateSnapshot
from lawvm.core.semantic_types import IRNodeKind
from lawvm.core.tree_ops import replace_at_witnessed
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
from lawvm.finland.e2_shadow_history import FinlandE2CaptureBuffer
from lawvm.finland.exact_replace_idempotence_check import (
    check_finland_exact_replace_idempotence_account,
)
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
    FinlandStructuralReplaceTransitionContext,
    FinlandStructuralReplaceTransitionTerminal,
    build_finland_structural_replace_transition_population,
    structural_replace_audit_root,
    structural_replace_boundary_root,
    structural_replace_receipt_root,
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


def _transition_context(base_ir: IRNode, revision: int = 0) -> FinlandStructuralReplaceTransitionContext:
    return FinlandStructuralReplaceTransitionContext(
        before_state_root=ImmutableIRStateSnapshot(
            exclusively_owned_root=base_ir
        ).snapshot_root,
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


def _e2_buffer_fields(buffer: FinlandE2CaptureBuffer) -> tuple[object, ...]:
    """Capture every mutable E2 field for pre-write no-mutation assertions."""

    return (
        buffer.affecting_work_id,
        buffer.affected_work_id,
        buffer.subject_labels,
        buffer.member_effect_population,
        buffer.member_effect_population_root,
        buffer.transition_context,
        buffer.next_expected_before_state_root,
        buffer.next_expected_state_revision,
        buffer.base_state_root,
        dict(buffer.content_by_ref),
        list(buffer.base_content_refs),
        list(buffer.attempt_records),
        list(buffer.index_deltas),
        list(buffer.non_indexed),
        buffer.wave_before_root,
        buffer.wave_after_root,
        buffer.temporal,
    )


def test_e2_begin_rejects_base_root_foreign_to_transition_context() -> None:
    from lawvm.finland.e2_shadow_history import begin_finland_e2_capture_buffer

    population, parent_ir = _verified_closed_population()
    foreign_base = IRNode(kind=IRNodeKind.BODY, label=None, text="foreign", children=())
    with pytest.raises(ValueError, match="base IR root|trusted transition context"):
        begin_finland_e2_capture_buffer(
            member_effect_population=population,
            base_ir=foreign_base,
            transition_context=_transition_context(parent_ir),
            temporal=None,
        )


@pytest.mark.parametrize(
    ("field_name", "foreign_value"),
    (
        (
            "next_expected_before_state_root",
            leaf_hash("test.foreign.e2.expected.root.v1", {"x": 1}),
        ),
        ("next_expected_state_revision", 99),
    ),
)
def test_e2_builder_preflights_context_before_base_seed_write(
    field_name: str,
    foreign_value: object,
) -> None:
    from lawvm.finland.e2_shadow_history import begin_finland_e2_capture_buffer

    population, parent_ir = _verified_closed_population()
    transition_context = _transition_context(parent_ir)
    e2_capture = begin_finland_e2_capture_buffer(
        member_effect_population=population,
        base_ir=parent_ir,
        transition_context=transition_context,
        temporal=None,
    )
    object.__setattr__(e2_capture, field_name, foreign_value)
    before_fields = _e2_buffer_fields(e2_capture)
    with pytest.raises(ValueError, match="E2 transition expected"):
        build_finland_structural_replace_transition_population(
            member_effect_population=population,
            immediate_state=parent_ir,
            state_revision=0,
            transition_context=transition_context,
            e2_capture=e2_capture,
        )
    assert _e2_buffer_fields(e2_capture) == before_fields


def test_real_witness_consumer_conserves_sequential_sealed_outcomes() -> None:
    population, parent_ir = _verified_closed_population()
    before_root = ImmutableIRStateSnapshot(
        exclusively_owned_root=parent_ir
    ).snapshot_root
    seal_result = seal_finland_structural_replace_transition_population(
        member_effect_population=population,
        immediate_state=parent_ir,
        state_revision=0,
        transition_context=_transition_context(parent_ir),
    )
    sealed, fold_state = seal_result.population, seal_result.fold_state
    check_finland_structural_replace_transition_population(sealed)
    account = consume_finland_structural_replace_transition_outcomes(
        sealed_population=sealed,
        attempt_population=seal_result.attempt_population,
        fold_state=fold_state,
        expected_before_state_root=before_root,
            member_effect_population=population,
            transition_context=_transition_context(parent_ir),
            live_witnesses=seal_result.live_witnesses,
    )
    check_finland_structural_replace_consumer_account(
        account, transition_context=_transition_context(parent_ir)
    )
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


def test_rehashed_foreign_no_write_account_is_rejected_by_consumer_and_e2() -> None:
    """A coherent foreign proposition cannot replace source-owned joins."""

    from lawvm.finland.e2_shadow_history import (
        begin_finland_e2_capture_buffer,
        record_finland_e2_transition_capture,
    )

    population, parent_ir = _verified_closed_population()
    first = seal_finland_structural_replace_transition_population(
        member_effect_population=population,
        immediate_state=parent_ir,
        state_revision=0,
        transition_context=_transition_context(parent_ir),
    )
    assert first.fold_state is not None
    applied_count = sum(
        outcome.terminal is FinlandStructuralReplaceTransitionTerminal.APPLIED
        for outcome in first.population.outcomes
    )
    second = seal_finland_structural_replace_transition_population(
        member_effect_population=population,
        immediate_state=first.fold_state,
        state_revision=applied_count,
        transition_context=_transition_context(first.fold_state, applied_count),
    )
    assert all(
        outcome.terminal is FinlandStructuralReplaceTransitionTerminal.NO_WRITE
        for outcome in second.population.outcomes
    )
    target_order = 0
    genuine_outcome = second.population.outcomes[target_order]
    genuine_account = genuine_outcome.idempotence_account
    assert genuine_account is not None
    foreign_payload_root = leaf_hash(
        "test.foreign.exact_replace_payload.v1",
        {"payload": "foreign"},
    )
    foreign_proposition = replace(
        genuine_account.proposition,
        payload_value_root=foreign_payload_root,
    )
    forged_account = replace(
        genuine_account,
        proposition=foreign_proposition,
        selected_node_root=foreign_payload_root,
        requested_payload_root=foreign_payload_root,
        observed_candidate_selected_node_root=foreign_payload_root,
    )
    # The forged account is internally coherent: all changed body fields and
    # both proposition/account roots were rebuilt.  Only the production joins
    # to the genuine member and live witness can reject it.
    check_finland_exact_replace_idempotence_account(forged_account)
    forged_outcome = replace(
        genuine_outcome,
        idempotence_account=forged_account,
    )
    forged_population = replace(
        second.population,
        outcomes=(forged_outcome, *second.population.outcomes[1:]),
    )
    member = population.members[target_order]
    witness = second.live_witnesses.witnesses[target_order]
    e2_capture = begin_finland_e2_capture_buffer(
        member_effect_population=population,
        base_ir=first.fold_state,
        transition_context=_transition_context(first.fold_state, applied_count),
        temporal=None,
    )
    before_tree = witness.before_snapshot.to_ir_node()
    after_tree = witness.after_snapshot.to_ir_node()
    with pytest.raises(ValueError, match="source proposition|idempotence account|typed attempt"):
        record_finland_e2_transition_capture(
            e2_capture,
            member=member,
            outcome=forged_outcome,
            attempt=witness.attempt,
            before_tree=before_tree,
            after_tree=after_tree,
            live_witness=witness,
        )
    assert e2_capture.content_by_ref == {}
    assert e2_capture.attempt_records == []
    assert e2_capture.index_deltas == []
    assert e2_capture.non_indexed == []
    with pytest.raises(ValueError, match="source proposition|idempotence account|typed attempt"):
        consume_finland_structural_replace_transition_outcomes(
            sealed_population=forged_population,
            attempt_population=second.attempt_population,
            fold_state=second.fold_state,
            expected_before_state_root=ImmutableIRStateSnapshot(
                exclusively_owned_root=first.fold_state
            ).snapshot_root,
            member_effect_population=population,
            transition_context=_transition_context(first.fold_state, applied_count),
            live_witnesses=second.live_witnesses,
        )


def test_rehashed_foreign_formula_source_chain_is_rejected_before_writes() -> None:
    """A rehashed foreign formula chain cannot cross the population waist."""

    from lawvm.finland.e2_shadow_history import (
        begin_finland_e2_capture_buffer,
        record_finland_e2_transition_capture,
    )

    population, parent_ir = _verified_closed_population()
    seal_result = seal_finland_structural_replace_transition_population(
        member_effect_population=population,
        immediate_state=parent_ir,
        state_revision=0,
        transition_context=_transition_context(parent_ir),
    )
    account = population.formula_account
    assert account is not None
    occurrence = account.occurrence
    assert occurrence is not None
    assert occurrence.source_anchor is not None
    foreign_anchor = replace(
        occurrence.source_anchor,
        source_artifact_id="foreign-formula-source",
    )
    foreign_occurrence = replace(
        occurrence,
        source_anchor=foreign_anchor,
        physical_occurrence_id="",
    )
    foreign_account = replace(account, occurrence=foreign_occurrence)
    foreign_population = replace(population, formula_account=foreign_account)
    assert foreign_population.population_root != population.population_root
    # The occurrence, account, and population roots were all rebuilt.  The
    # fixed source-formula profile is the independent provenance boundary.
    with pytest.raises(ValueError, match="source artifact|SOURCE_ARTIFACT"):
        consume_finland_structural_replace_transition_outcomes(
            sealed_population=seal_result.population,
            attempt_population=seal_result.attempt_population,
            fold_state=seal_result.fold_state,
            expected_before_state_root=ImmutableIRStateSnapshot(
                exclusively_owned_root=parent_ir
            ).snapshot_root,
            member_effect_population=foreign_population,
            transition_context=_transition_context(parent_ir),
            live_witnesses=seal_result.live_witnesses,
        )

    from lawvm.finland.e2_shadow_history import (
        FinlandE2CaptureBuffer,
    )

    e2_capture = begin_finland_e2_capture_buffer(
        member_effect_population=population,
        base_ir=parent_ir,
        transition_context=_transition_context(parent_ir),
        temporal=None,
    )
    assert isinstance(e2_capture, FinlandE2CaptureBuffer)
    e2_capture.member_effect_population = foreign_population
    witness = seal_result.live_witnesses.witnesses[0]
    before_tree = witness.before_snapshot.to_ir_node()
    after_tree = witness.after_snapshot.to_ir_node()
    with pytest.raises(ValueError, match="source artifact|SOURCE_ARTIFACT"):
        record_finland_e2_transition_capture(
            e2_capture,
            member=population.members[0],
            outcome=seal_result.population.outcomes[0],
            attempt=witness.attempt,
            before_tree=before_tree,
            after_tree=after_tree,
            live_witness=witness,
        )
    assert e2_capture.content_by_ref == {}
    assert e2_capture.attempt_records == []
    assert e2_capture.index_deltas == []
    assert e2_capture.non_indexed == []


def test_applied_foreign_candidate_witness_is_rejected_by_consumer_and_e2() -> None:
    """A nonzero candidate root still must be the checked selected row."""

    from lawvm.finland.e2_shadow_history import (
        begin_finland_e2_capture_buffer,
        record_finland_e2_transition_capture,
    )

    population, parent_ir = _verified_closed_population()
    seal_result = seal_finland_structural_replace_transition_population(
        member_effect_population=population,
        immediate_state=parent_ir,
        state_revision=0,
        transition_context=_transition_context(parent_ir),
    )
    sealed = seal_result.population
    order = next(
        outcome.attempt_order
        for outcome in sealed.outcomes
        if outcome.terminal is FinlandStructuralReplaceTransitionTerminal.APPLIED
    )
    outcome = sealed.outcomes[order]
    member = population.members[order]
    witness = seal_result.live_witnesses.witnesses[order]
    forged_witness = replace(
        witness,
        selected_candidate_root=leaf_hash(
            "test.foreign.selected_candidate.v1",
            {"order": order},
        ),
    )
    before_tree = witness.before_snapshot.to_ir_node()
    after_tree = witness.after_snapshot.to_ir_node()
    e2_capture = begin_finland_e2_capture_buffer(
        member_effect_population=population,
        base_ir=parent_ir,
        transition_context=_transition_context(parent_ir),
        temporal=None,
    )
    with pytest.raises(ValueError, match="selected candidate"):
        record_finland_e2_transition_capture(
            e2_capture,
            member=member,
            outcome=outcome,
            attempt=witness.attempt,
            before_tree=before_tree,
            after_tree=after_tree,
            live_witness=forged_witness,
        )
    assert e2_capture.content_by_ref == {}
    assert e2_capture.attempt_records == []
    assert e2_capture.index_deltas == []
    assert e2_capture.non_indexed == []

    forged_witnesses = replace(
        seal_result.live_witnesses,
        witnesses=tuple(
            forged_witness if row.attempt_order == order else row
            for row in seal_result.live_witnesses.witnesses
        ),
    )
    with pytest.raises(ValueError, match="selected candidate"):
        consume_finland_structural_replace_transition_outcomes(
            sealed_population=sealed,
            attempt_population=seal_result.attempt_population,
            fold_state=seal_result.fold_state,
            expected_before_state_root=ImmutableIRStateSnapshot(
                exclusively_owned_root=parent_ir
            ).snapshot_root,
            member_effect_population=population,
            transition_context=_transition_context(parent_ir),
            live_witnesses=forged_witnesses,
        )


def test_applied_rehashed_attempt_metadata_is_rejected_by_consumer_and_e2() -> None:
    """Rehashing attempt metadata cannot replace source-owned identities."""

    from lawvm.finland.e2_shadow_history import (
        begin_finland_e2_capture_buffer,
        record_finland_e2_transition_capture,
    )
    from lawvm.finland.phase_local_admission_check import (
        check_finland_replace_attempt_account,
    )

    population, parent_ir = _verified_closed_population()
    seal_result = seal_finland_structural_replace_transition_population(
        member_effect_population=population,
        immediate_state=parent_ir,
        state_revision=0,
        transition_context=_transition_context(parent_ir),
    )
    sealed = seal_result.population
    order = next(
        outcome.attempt_order
        for outcome in sealed.outcomes
        if outcome.terminal is FinlandStructuralReplaceTransitionTerminal.APPLIED
    )
    outcome = sealed.outcomes[order]
    member = population.members[order]
    attempt = seal_result.attempt_population.attempts[order]
    witness = seal_result.live_witnesses.witnesses[order]
    foreign_operation = leaf_hash(
        "test.foreign.applied.operation.v1",
        {"order": order},
    )
    foreign_transaction = leaf_hash(
        "test.foreign.applied.transaction.v1",
        {"order": order},
    )
    assert attempt.binding.planning_envelope is not None
    forged_envelope = replace(
        attempt.binding.planning_envelope,
        operation_identity=foreign_operation,
    )
    forged_candidates = tuple(
        replace(
            candidate,
            planning_envelope_root=forged_envelope.envelope_root,
        )
        for candidate in attempt.binding.candidate_population
    )
    selected_index = attempt.binding.candidate_population.index(
        attempt.binding.selected_candidate
    )
    forged_binding = replace(
        attempt.binding,
        operation_identity=foreign_operation,
        transaction_identity=foreign_transaction,
        planning_envelope=forged_envelope,
        candidate_population=forged_candidates,
        selected_candidate=forged_candidates[selected_index],
    )
    assert attempt.admission_attempt is not None
    forged_admission = replace(
        attempt.admission_attempt,
        binding_root=forged_binding.binding_root,
        operation_identity=foreign_operation,
        transaction_identity=foreign_transaction,
    )
    forged_attempt = replace(
        attempt,
        binding=forged_binding,
        admission_attempt=forged_admission,
    )
    check_finland_replace_attempt_account(forged_attempt)
    forged_outcome = replace(
        outcome,
        attempt_root=forged_attempt.attempt_root,
        admission_decision_root=forged_admission.decision_root,
        operation_identity=foreign_operation,
        transaction_identity=foreign_transaction,
    )
    forged_attempt_population = replace(
        seal_result.attempt_population,
        attempts=tuple(
            forged_attempt
            if row.attempt_order == order
            else row
            for row in seal_result.attempt_population.attempts
        ),
    )
    forged_population = replace(
        sealed,
        attempt_population_root=forged_attempt_population.population_root,
        outcomes=tuple(
            forged_outcome if row.attempt_order == order else row
            for row in sealed.outcomes
        ),
    )
    forged_witness = replace(
        witness,
        attempt=forged_attempt,
        operation_identity=foreign_operation,
        transaction_identity=foreign_transaction,
    )
    forged_witnesses = replace(
        seal_result.live_witnesses,
        witnesses=tuple(
            forged_witness if row.attempt_order == order else row
            for row in seal_result.live_witnesses.witnesses
        ),
    )
    before_tree = witness.before_snapshot.to_ir_node()
    after_tree = witness.after_snapshot.to_ir_node()
    e2_capture = begin_finland_e2_capture_buffer(
        member_effect_population=population,
        base_ir=parent_ir,
        transition_context=_transition_context(parent_ir),
        temporal=None,
    )
    with pytest.raises(ValueError, match="operation"):
        record_finland_e2_transition_capture(
            e2_capture,
            member=member,
            outcome=forged_outcome,
            attempt=forged_attempt,
            before_tree=before_tree,
            after_tree=after_tree,
            live_witness=forged_witness,
        )
    assert e2_capture.content_by_ref == {}
    assert e2_capture.attempt_records == []
    assert e2_capture.index_deltas == []
    assert e2_capture.non_indexed == []
    with pytest.raises(ValueError, match="operation"):
        consume_finland_structural_replace_transition_outcomes(
            sealed_population=forged_population,
            attempt_population=forged_attempt_population,
            fold_state=seal_result.fold_state,
            expected_before_state_root=ImmutableIRStateSnapshot(
                exclusively_owned_root=parent_ir
            ).snapshot_root,
            member_effect_population=population,
            transition_context=_transition_context(parent_ir),
            live_witnesses=forged_witnesses,
        )


@pytest.mark.parametrize("wave", ("initial", "second_row"))
def test_rehashed_state_revision_is_rejected_before_consumer_or_e2_writes(
    wave: str,
) -> None:
    """A rehashed revision cannot bypass the trusted wave sequence."""

    from lawvm.finland.e2_shadow_history import (
        begin_finland_e2_capture_buffer,
        record_finland_e2_transition_capture,
    )
    from lawvm.finland.exact_prestate_binding_check import (
        recompute_finland_exact_prestate_transaction_identity,
    )

    population, parent_ir = _verified_closed_population()
    initial = seal_finland_structural_replace_transition_population(
        member_effect_population=population,
        immediate_state=parent_ir,
        state_revision=0,
        transition_context=_transition_context(parent_ir),
    )
    assert initial.fold_state is not None
    if wave == "initial":
        sealed_result = initial
        base_ir = parent_ir
        transition_context = _transition_context(parent_ir)
        target_order = 0
    else:
        applied_count = sum(
            outcome.terminal
            is FinlandStructuralReplaceTransitionTerminal.APPLIED
            for outcome in initial.population.outcomes
        )
        sealed_result = seal_finland_structural_replace_transition_population(
            member_effect_population=population,
            immediate_state=initial.fold_state,
            state_revision=applied_count,
            transition_context=_transition_context(initial.fold_state, applied_count),
        )
        base_ir = initial.fold_state
        transition_context = _transition_context(initial.fold_state, applied_count)
        target_order = 1

    sealed = sealed_result.population
    outcome = sealed.outcomes[target_order]
    member = population.members[target_order]
    attempt = sealed_result.attempt_population.attempts[target_order]
    witness = sealed_result.live_witnesses.witnesses[target_order]
    assert attempt.admission_attempt is not None
    foreign_transaction = recompute_finland_exact_prestate_transaction_identity(
        member_effect_root=member.effect_root,
        state_revision=99,
        prestate_snapshot_root=attempt.binding.prestate_snapshot_root,
        attempt_order=target_order,
    )
    forged_binding = replace(
        attempt.binding,
        state_revision=99,
        transaction_identity=foreign_transaction,
    )
    forged_admission = replace(
        attempt.admission_attempt,
        binding_root=forged_binding.binding_root,
        transaction_identity=foreign_transaction,
    )
    forged_attempt = replace(
        attempt,
        binding=forged_binding,
        admission_attempt=forged_admission,
    )
    forged_outcome = replace(
        outcome,
        attempt_root=forged_attempt.attempt_root,
        admission_decision_root=forged_admission.decision_root,
        transaction_identity=foreign_transaction,
        state_revision=99,
    )
    forged_attempt_population = replace(
        sealed_result.attempt_population,
        attempts=tuple(
            forged_attempt if row.attempt_order == target_order else row
            for row in sealed_result.attempt_population.attempts
        ),
    )
    forged_population = replace(
        sealed,
        attempt_population_root=forged_attempt_population.population_root,
        outcomes=tuple(
            forged_outcome if row.attempt_order == target_order else row
            for row in sealed.outcomes
        ),
    )
    forged_witness = replace(
        witness,
        attempt=forged_attempt,
        transaction_identity=foreign_transaction,
    )
    forged_witnesses = replace(
        sealed_result.live_witnesses,
        witnesses=tuple(
            forged_witness if row.attempt_order == target_order else row
            for row in sealed_result.live_witnesses.witnesses
        ),
    )

    e2_capture = begin_finland_e2_capture_buffer(
        member_effect_population=population,
        base_ir=base_ir,
        transition_context=transition_context,
        temporal=None,
    )
    if target_order:
        prior_member = population.members[0]
        prior_outcome = sealed.outcomes[0]
        prior_witness = sealed_result.live_witnesses.witnesses[0]
        record_finland_e2_transition_capture(
            e2_capture,
            member=prior_member,
            outcome=prior_outcome,
            attempt=prior_witness.attempt,
            before_tree=prior_witness.before_snapshot.to_ir_node(),
            after_tree=prior_witness.after_snapshot.to_ir_node(),
            live_witness=prior_witness,
        )
    before_forged_record = (
        dict(e2_capture.content_by_ref),
        list(e2_capture.base_content_refs),
        list(e2_capture.attempt_records),
        list(e2_capture.index_deltas),
        list(e2_capture.non_indexed),
        e2_capture.wave_before_root,
        e2_capture.wave_after_root,
        e2_capture.next_expected_before_state_root,
        e2_capture.next_expected_state_revision,
    )
    with pytest.raises(ValueError, match="state revision|trusted sequence"):
        record_finland_e2_transition_capture(
            e2_capture,
            member=member,
            outcome=forged_outcome,
            attempt=forged_attempt,
            before_tree=witness.before_snapshot.to_ir_node(),
            after_tree=witness.after_snapshot.to_ir_node(),
            live_witness=forged_witness,
        )
    assert (
        e2_capture.content_by_ref,
        e2_capture.base_content_refs,
        e2_capture.attempt_records,
        e2_capture.index_deltas,
        e2_capture.non_indexed,
        e2_capture.wave_before_root,
        e2_capture.wave_after_root,
        e2_capture.next_expected_before_state_root,
        e2_capture.next_expected_state_revision,
    ) == before_forged_record

    with pytest.raises(ValueError, match="state revision|trusted sequence"):
        consume_finland_structural_replace_transition_outcomes(
            sealed_population=forged_population,
            attempt_population=forged_attempt_population,
            fold_state=sealed_result.fold_state,
            expected_before_state_root=ImmutableIRStateSnapshot(
                exclusively_owned_root=base_ir
            ).snapshot_root,
            member_effect_population=population,
            transition_context=transition_context,
            live_witnesses=forged_witnesses,
        )


def test_fully_rehashed_foreign_admission_chain_is_rejected_before_writes() -> None:
    """A rehashed admission decision cannot cross the attempt-population waist."""

    from lawvm.finland.e2_shadow_history import (
        begin_finland_e2_capture_buffer,
        record_finland_e2_transition_capture,
    )
    from lawvm.finland.phase_local_admission_check import (
        check_finland_replace_attempt_account,
    )

    population, parent_ir = _verified_closed_population()
    seal_result = seal_finland_structural_replace_transition_population(
        member_effect_population=population,
        immediate_state=parent_ir,
        state_revision=0,
        transition_context=_transition_context(parent_ir),
    )
    order = next(
        outcome.attempt_order
        for outcome in seal_result.population.outcomes
        if outcome.terminal is FinlandStructuralReplaceTransitionTerminal.APPLIED
    )
    outcome = seal_result.population.outcomes[order]
    attempt = seal_result.attempt_population.attempts[order]
    witness = seal_result.live_witnesses.witnesses[order]
    admission = attempt.admission_attempt
    assert admission is not None
    foreign_reason = "foreign-admission-reason"
    foreign_decision_root = leaf_hash(
        "fi.replace_attempt_phase_local_admission.v2",
        {
            "admitted": True,
            "rule_id": admission.rule_id,
            "reason_code": foreign_reason,
            "required_proofs": list(admission.required_proofs),
            "mode": admission.mode,
        },
    )
    forged_admission = replace(
        admission,
        reason_code=foreign_reason,
        decision_root=foreign_decision_root,
    )
    forged_attempt = replace(attempt, admission_attempt=forged_admission)
    forged_attempt_population = replace(
        seal_result.attempt_population,
        attempts=tuple(
            forged_attempt if row.attempt_order == order else row
            for row in seal_result.attempt_population.attempts
        ),
    )
    forged_outcome = replace(
        outcome,
        attempt_root=forged_attempt.attempt_root,
        admission_decision_root=forged_admission.decision_root,
    )
    forged_population = replace(
        seal_result.population,
        attempt_population_root=forged_attempt_population.population_root,
        outcomes=tuple(
            forged_outcome if row.attempt_order == order else row
            for row in seal_result.population.outcomes
        ),
    )
    forged_witness = replace(witness, attempt=forged_attempt)
    forged_witnesses = replace(
        seal_result.live_witnesses,
        witnesses=tuple(
            forged_witness if row.attempt_order == order else row
            for row in seal_result.live_witnesses.witnesses
        ),
    )
    # Every detached admission/attempt/population/transition/live carrier was
    # rebuilt.  Only the source-owned admission reason remains foreign.
    with pytest.raises(ValueError, match="unexpected reason"):
        check_finland_replace_attempt_account(forged_attempt)
    e2_capture = begin_finland_e2_capture_buffer(
        member_effect_population=population,
        base_ir=parent_ir,
        transition_context=_transition_context(parent_ir),
        temporal=None,
    )
    before_tree = witness.before_snapshot.to_ir_node()
    after_tree = witness.after_snapshot.to_ir_node()
    with pytest.raises(ValueError, match="unexpected reason"):
        record_finland_e2_transition_capture(
            e2_capture,
            member=population.members[order],
            outcome=forged_outcome,
            attempt=forged_attempt,
            before_tree=before_tree,
            after_tree=after_tree,
            live_witness=forged_witness,
        )
    assert e2_capture.content_by_ref == {}
    assert e2_capture.attempt_records == []
    assert e2_capture.index_deltas == []
    assert e2_capture.non_indexed == []
    with pytest.raises(ValueError, match="unexpected reason"):
        consume_finland_structural_replace_transition_outcomes(
            sealed_population=forged_population,
            attempt_population=forged_attempt_population,
            fold_state=seal_result.fold_state,
            expected_before_state_root=ImmutableIRStateSnapshot(
                exclusively_owned_root=parent_ir
            ).snapshot_root,
            member_effect_population=population,
            transition_context=_transition_context(parent_ir),
            live_witnesses=forged_witnesses,
        )


@pytest.mark.parametrize(
    "field_name",
    (
        "member_identity",
        "member_effect_root",
        "binding_root",
        "operation_identity",
        "transaction_identity",
    ),
)
def test_admission_attempt_join_fields_are_live_on_consumer_and_e2(
    field_name: str,
) -> None:
    """Admission joins cannot be replaced by one forged detached field."""

    from lawvm.finland.e2_shadow_history import (
        begin_finland_e2_capture_buffer,
        record_finland_e2_transition_capture,
    )

    population, parent_ir = _verified_closed_population()
    seal_result = seal_finland_structural_replace_transition_population(
        member_effect_population=population,
        immediate_state=parent_ir,
        state_revision=0,
        transition_context=_transition_context(parent_ir),
    )
    sealed = seal_result.population
    order = next(
        outcome.attempt_order
        for outcome in sealed.outcomes
        if outcome.terminal is FinlandStructuralReplaceTransitionTerminal.APPLIED
    )
    outcome = sealed.outcomes[order]
    member = population.members[order]
    attempt = seal_result.attempt_population.attempts[order]
    witness = seal_result.live_witnesses.witnesses[order]
    assert attempt.admission_attempt is not None
    foreign_value = leaf_hash(
        f"test.foreign.admission.{field_name}.v1",
        {"order": order, "field": field_name},
    )
    forged_admission = replace(
        attempt.admission_attempt,
        **{field_name: foreign_value},
    )
    forged_attempt = copy.copy(attempt)
    object.__setattr__(forged_attempt, "admission_attempt", forged_admission)
    object.__setattr__(
        forged_attempt,
        "attempt_root",
        leaf_hash(
            "fi.replace_attempt_account.v3",
            {
                "attempt_order": forged_attempt.attempt_order,
                "label": forged_attempt.label,
                "member_identity": forged_attempt.member_identity,
                "member_effect_root": forged_attempt.member_effect_root,
                "binding_root": forged_attempt.binding.binding_root,
                "admission_attempt_root": forged_admission.evidence_root,
                "before_state_root": forged_attempt.before_state_root,
                "after_state_root": forged_attempt.after_state_root,
                "candidate_after_state_root": forged_attempt.candidate_after_state_root,
                "idempotence_account_root": (
                    None
                    if forged_attempt.idempotence_account is None
                    else forged_attempt.idempotence_account.account_root
                ),
                "terminal": forged_attempt.terminal.value,
                "detail": forged_attempt.detail,
            },
        ),
    )
    forged_attempt_population = replace(
        seal_result.attempt_population,
        attempts=tuple(
            forged_attempt if row.attempt_order == order else row
            for row in seal_result.attempt_population.attempts
        ),
    )
    forged_outcome = replace(
        outcome,
        attempt_root=forged_attempt.attempt_root,
        admission_decision_root=forged_admission.decision_root,
    )
    forged_population = replace(
        sealed,
        attempt_population_root=forged_attempt_population.population_root,
        outcomes=tuple(
            forged_outcome if row.attempt_order == order else row
            for row in sealed.outcomes
        ),
    )
    forged_witness = copy.copy(witness)
    object.__setattr__(forged_witness, "attempt", forged_attempt)
    forged_witnesses = replace(
        seal_result.live_witnesses,
        witnesses=tuple(
            forged_witness if row.attempt_order == order else row
            for row in seal_result.live_witnesses.witnesses
        ),
    )
    before_tree = witness.before_snapshot.to_ir_node()
    after_tree = witness.after_snapshot.to_ir_node()
    e2_capture = begin_finland_e2_capture_buffer(
        member_effect_population=population,
        base_ir=parent_ir,
        transition_context=_transition_context(parent_ir),
        temporal=None,
    )
    with pytest.raises(ValueError, match=f"admission attempt {field_name}"):
        record_finland_e2_transition_capture(
            e2_capture,
            member=member,
            outcome=forged_outcome,
            attempt=forged_attempt,
            before_tree=before_tree,
            after_tree=after_tree,
            live_witness=forged_witness,
        )
    assert e2_capture.content_by_ref == {}
    assert e2_capture.attempt_records == []
    assert e2_capture.index_deltas == []
    assert e2_capture.non_indexed == []
    with pytest.raises(ValueError, match=f"admission attempt {field_name}"):
        consume_finland_structural_replace_transition_outcomes(
            sealed_population=forged_population,
            attempt_population=forged_attempt_population,
            fold_state=seal_result.fold_state,
            expected_before_state_root=ImmutableIRStateSnapshot(
                exclusively_owned_root=parent_ir
            ).snapshot_root,
            member_effect_population=population,
            transition_context=_transition_context(parent_ir),
            live_witnesses=forged_witnesses,
        )


def test_no_write_foreign_candidate_account_is_rejected_by_consumer_and_e2() -> None:
    """A coherent no-write account cannot substitute a foreign candidate."""

    from lawvm.finland.e2_shadow_history import (
        begin_finland_e2_capture_buffer,
        record_finland_e2_transition_capture,
    )

    population, parent_ir = _verified_closed_population()
    first = seal_finland_structural_replace_transition_population(
        member_effect_population=population,
        immediate_state=parent_ir,
        state_revision=0,
        transition_context=_transition_context(parent_ir),
    )
    assert first.fold_state is not None
    applied_count = sum(
        outcome.terminal is FinlandStructuralReplaceTransitionTerminal.APPLIED
        for outcome in first.population.outcomes
    )
    second = seal_finland_structural_replace_transition_population(
        member_effect_population=population,
        immediate_state=first.fold_state,
        state_revision=applied_count,
        transition_context=_transition_context(first.fold_state, applied_count),
    )
    order = 0
    outcome = second.population.outcomes[order]
    account = outcome.idempotence_account
    assert account is not None
    witness = second.live_witnesses.witnesses[order]
    foreign_candidate_root = leaf_hash(
        "test.foreign.no_write_candidate.v1",
        {"order": order},
    )
    forged_account = replace(
        account,
        selected_candidate_root=foreign_candidate_root,
    )
    check_finland_exact_replace_idempotence_account(forged_account)
    forged_outcome = replace(outcome, idempotence_account=forged_account)
    forged_population = replace(
        second.population,
        outcomes=(forged_outcome, *second.population.outcomes[1:]),
    )
    forged_witness = replace(
        witness,
        selected_candidate_root=foreign_candidate_root,
    )
    forged_witnesses = replace(
        second.live_witnesses,
        witnesses=(forged_witness, *second.live_witnesses.witnesses[1:]),
    )
    before_tree = witness.before_snapshot.to_ir_node()
    after_tree = witness.after_snapshot.to_ir_node()
    e2_capture = begin_finland_e2_capture_buffer(
        member_effect_population=population,
        base_ir=first.fold_state,
        transition_context=_transition_context(first.fold_state, applied_count),
        temporal=None,
    )
    with pytest.raises(ValueError, match="typed attempt|selected candidate|idempotence account"):
        record_finland_e2_transition_capture(
            e2_capture,
            member=population.members[order],
            outcome=forged_outcome,
            attempt=witness.attempt,
            before_tree=before_tree,
            after_tree=after_tree,
            live_witness=forged_witness,
        )
    assert e2_capture.content_by_ref == {}
    assert e2_capture.attempt_records == []
    assert e2_capture.index_deltas == []
    assert e2_capture.non_indexed == []
    with pytest.raises(ValueError, match="typed attempt|selected candidate|idempotence account"):
        consume_finland_structural_replace_transition_outcomes(
            sealed_population=forged_population,
            attempt_population=second.attempt_population,
            fold_state=second.fold_state,
            expected_before_state_root=ImmutableIRStateSnapshot(
                exclusively_owned_root=first.fold_state
            ).snapshot_root,
            member_effect_population=population,
            transition_context=_transition_context(first.fold_state, applied_count),
            live_witnesses=forged_witnesses,
        )


@pytest.mark.parametrize(
    "field_name",
    (
        "attempt_root",
        "admission_decision_root",
        "operation_identity",
        "transaction_identity",
    ),
)
def test_applied_outcome_join_fields_are_live_from_consumer_and_e2(
    field_name: str,
) -> None:
    """Each outcome join field is checked on the real E2 and consumer lanes."""

    from lawvm.finland.e2_shadow_history import (
        begin_finland_e2_capture_buffer,
        record_finland_e2_transition_capture,
    )

    population, parent_ir = _verified_closed_population()
    seal_result = seal_finland_structural_replace_transition_population(
        member_effect_population=population,
        immediate_state=parent_ir,
        state_revision=0,
        transition_context=_transition_context(parent_ir),
    )
    sealed = seal_result.population
    order = next(
        outcome.attempt_order
        for outcome in sealed.outcomes
        if outcome.terminal is FinlandStructuralReplaceTransitionTerminal.APPLIED
    )
    outcome = sealed.outcomes[order]
    member = population.members[order]
    attempt = seal_result.attempt_population.attempts[order]
    witness = seal_result.live_witnesses.witnesses[order]
    forged_value = leaf_hash(
        f"test.foreign.applied.outcome.{field_name}.v1",
        {"order": order, "field": field_name},
    )
    forged_outcome = replace(outcome, **{field_name: forged_value})
    forged_population = replace(
        sealed,
        outcomes=tuple(
            forged_outcome if row.attempt_order == order else row
            for row in sealed.outcomes
        ),
    )
    before_tree = witness.before_snapshot.to_ir_node()
    after_tree = witness.after_snapshot.to_ir_node()
    e2_capture = begin_finland_e2_capture_buffer(
        member_effect_population=population,
        base_ir=parent_ir,
        transition_context=_transition_context(parent_ir),
        temporal=None,
    )
    with pytest.raises(ValueError):
        record_finland_e2_transition_capture(
            e2_capture,
            member=member,
            outcome=forged_outcome,
            attempt=attempt,
            before_tree=before_tree,
            after_tree=after_tree,
            live_witness=witness,
        )
    assert e2_capture.content_by_ref == {}
    assert e2_capture.attempt_records == []
    assert e2_capture.index_deltas == []
    assert e2_capture.non_indexed == []
    with pytest.raises(ValueError):
        consume_finland_structural_replace_transition_outcomes(
            sealed_population=forged_population,
            attempt_population=seal_result.attempt_population,
            fold_state=seal_result.fold_state,
            expected_before_state_root=ImmutableIRStateSnapshot(
                exclusively_owned_root=parent_ir
            ).snapshot_root,
            member_effect_population=population,
            transition_context=_transition_context(parent_ir),
            live_witnesses=seal_result.live_witnesses,
        )


def test_consumer_rejects_foreign_attempt_population_root_before_fold() -> None:
    """The typed attempt population, not a detached root, is the consumer input."""

    population, parent_ir = _verified_closed_population()
    seal_result = seal_finland_structural_replace_transition_population(
        member_effect_population=population,
        immediate_state=parent_ir,
        state_revision=0,
        transition_context=_transition_context(parent_ir),
    )
    forged_population = replace(
        seal_result.population,
        attempt_population_root=leaf_hash(
            "test.foreign.attempt_population.v1",
            {"population": "foreign"},
        ),
    )
    with pytest.raises(ValueError, match="attempt population root"):
        consume_finland_structural_replace_transition_outcomes(
            sealed_population=forged_population,
            attempt_population=seal_result.attempt_population,
            fold_state=seal_result.fold_state,
            expected_before_state_root=ImmutableIRStateSnapshot(
                exclusively_owned_root=parent_ir
            ).snapshot_root,
            member_effect_population=population,
            transition_context=_transition_context(parent_ir),
            live_witnesses=seal_result.live_witnesses,
        )


def test_seal_result_requires_named_fields_without_legacy_unpacking() -> None:
    """The seal result cannot silently discard its live witness population."""

    population, parent_ir = _verified_closed_population()
    result = seal_finland_structural_replace_transition_population(
        member_effect_population=population,
        immediate_state=parent_ir,
        state_revision=0,
        transition_context=_transition_context(parent_ir),
    )
    assert not hasattr(type(result), "__iter__")
    assert result.population.outcomes
    assert result.live_witnesses.witnesses


def test_rehashed_created_path_profile_is_rejected_by_consumer_and_e2() -> None:
    """A changed path moved to ``created_paths`` is not exact Replace."""

    from lawvm.core.observed_write_audit import build_observed_write_audit
    from lawvm.finland.e2_shadow_history import (
        begin_finland_e2_capture_buffer,
        record_finland_e2_transition_capture,
    )

    population, parent_ir = _verified_closed_population()
    sealed_result = seal_finland_structural_replace_transition_population(
        member_effect_population=population,
        immediate_state=parent_ir,
        state_revision=0,
        transition_context=_transition_context(parent_ir),
    )
    sealed = sealed_result.population
    order = next(
        outcome.attempt_order
        for outcome in sealed.outcomes
        if outcome.terminal is FinlandStructuralReplaceTransitionTerminal.APPLIED
    )
    outcome = sealed.outcomes[order]
    member = population.members[order]
    witness = sealed_result.live_witnesses.witnesses[order]
    before_tree = witness.before_snapshot.to_ir_node()
    after_tree = witness.after_snapshot.to_ir_node()
    forged_receipt = replace(
        witness.receipt,
        created_paths=witness.receipt.replaced_paths,
        replaced_paths=(),
    )
    forged_audit = build_observed_write_audit(
        before_tree,
        after_tree,
        forged_receipt,
    )
    forged_witness = replace(
        witness,
        receipt=forged_receipt,
        audit=forged_audit,
    )
    forged_outcome = replace(
        outcome,
        receipt_root=structural_replace_receipt_root(forged_receipt),
        audit_root=structural_replace_audit_root(forged_audit),
    )
    forged_population = replace(
        sealed,
        outcomes=tuple(
            forged_outcome if row.attempt_order == order else row
            for row in sealed.outcomes
        ),
    )
    forged_witnesses = replace(
        sealed_result.live_witnesses,
        witnesses=tuple(
            forged_witness if row.attempt_order == order else row
            for row in sealed_result.live_witnesses.witnesses
        ),
    )
    e2_capture = begin_finland_e2_capture_buffer(
        member_effect_population=population,
        base_ir=parent_ir,
        transition_context=_transition_context(parent_ir),
        temporal=None,
    )
    with pytest.raises(ValueError, match="replaced paths"):
        record_finland_e2_transition_capture(
            e2_capture,
            member=member,
            outcome=forged_outcome,
            attempt=forged_witness.attempt,
            before_tree=before_tree,
            after_tree=after_tree,
            live_witness=forged_witness,
        )
    assert e2_capture.content_by_ref == {}
    assert e2_capture.attempt_records == []
    assert e2_capture.index_deltas == []
    assert e2_capture.non_indexed == []
    with pytest.raises(ValueError, match="replaced paths"):
        consume_finland_structural_replace_transition_outcomes(
            sealed_population=forged_population,
            attempt_population=sealed_result.attempt_population,
            fold_state=sealed_result.fold_state,
            expected_before_state_root=ImmutableIRStateSnapshot(
                exclusively_owned_root=parent_ir
            ).snapshot_root,
            member_effect_population=population,
            transition_context=_transition_context(parent_ir),
            live_witnesses=forged_witnesses,
        )


def test_consumer_rejects_forged_account_root() -> None:
    population, parent_ir = _verified_closed_population()
    before_root = ImmutableIRStateSnapshot(
        exclusively_owned_root=parent_ir
    ).snapshot_root
    seal_result = seal_finland_structural_replace_transition_population(
        member_effect_population=population,
        immediate_state=parent_ir,
        state_revision=0,
        transition_context=_transition_context(parent_ir),
    )
    sealed, fold_state = seal_result.population, seal_result.fold_state
    account = consume_finland_structural_replace_transition_outcomes(
        sealed_population=sealed,
        attempt_population=seal_result.attempt_population,
        fold_state=fold_state,
        expected_before_state_root=before_root,
            member_effect_population=population,
            transition_context=_transition_context(parent_ir),
            live_witnesses=seal_result.live_witnesses,
    )
    check_finland_structural_replace_consumer_account(
        account, transition_context=_transition_context(parent_ir)
    )
    object.__setattr__(
        account,
        "account_root",
        leaf_hash("forged.consumer.domain.v1", {"x": 1}),
    )
    with pytest.raises(ValueError, match="account_root"):
        check_finland_structural_replace_consumer_account(
            account, transition_context=_transition_context(parent_ir)
        )


def test_consumer_checker_rejects_rehashed_foreign_transition_context() -> None:
    population, parent_ir = _verified_closed_population()
    transition_context = _transition_context(parent_ir)
    seal_result = seal_finland_structural_replace_transition_population(
        member_effect_population=population,
        immediate_state=parent_ir,
        state_revision=0,
        transition_context=transition_context,
    )
    account = consume_finland_structural_replace_transition_outcomes(
        sealed_population=seal_result.population,
        attempt_population=seal_result.attempt_population,
        fold_state=seal_result.fold_state,
        expected_before_state_root=transition_context.before_state_root,
        member_effect_population=population,
        transition_context=transition_context,
        live_witnesses=seal_result.live_witnesses,
    )
    forged_account = replace(
        account,
        transition_context_initial_state_revision=99,
    )
    assert forged_account.account_root != account.account_root
    with pytest.raises(ValueError, match="trusted context"):
        check_finland_structural_replace_consumer_account(
            forged_account,
            transition_context=transition_context,
        )


def test_consumer_rejects_reordered_bindings() -> None:
    population, parent_ir = _verified_closed_population()
    before_root = ImmutableIRStateSnapshot(
        exclusively_owned_root=parent_ir
    ).snapshot_root
    seal_result = seal_finland_structural_replace_transition_population(
        member_effect_population=population,
        immediate_state=parent_ir,
        state_revision=0,
        transition_context=_transition_context(parent_ir),
    )
    sealed, fold_state = seal_result.population, seal_result.fold_state
    account = consume_finland_structural_replace_transition_outcomes(
        sealed_population=sealed,
        attempt_population=seal_result.attempt_population,
        fold_state=fold_state,
        expected_before_state_root=before_root,
            member_effect_population=population,
            transition_context=_transition_context(parent_ir),
            live_witnesses=seal_result.live_witnesses,
    )
    swapped = (account.bindings[1], account.bindings[0])
    object.__setattr__(account, "bindings", swapped)
    with pytest.raises(ValueError, match="source order|bindings"):
        check_finland_structural_replace_consumer_account(
            account, transition_context=_transition_context(parent_ir)
        )


def test_consumer_rejects_tampered_fold_state() -> None:
    population, parent_ir = _verified_closed_population()
    before_root = ImmutableIRStateSnapshot(
        exclusively_owned_root=parent_ir
    ).snapshot_root
    seal_result = seal_finland_structural_replace_transition_population(
        member_effect_population=population,
        immediate_state=parent_ir,
        state_revision=0,
        transition_context=_transition_context(parent_ir),
    )
    sealed, fold_state = seal_result.population, seal_result.fold_state
    assert fold_state is not None
    empty = IRNode(kind=IRNodeKind.BODY, label=None, text="", children=())
    with pytest.raises(ValueError, match="fold_state root"):
        consume_finland_structural_replace_transition_outcomes(
            sealed_population=sealed,
            attempt_population=seal_result.attempt_population,
            fold_state=empty,
            expected_before_state_root=before_root,
            member_effect_population=population,
            transition_context=_transition_context(parent_ir),
            live_witnesses=seal_result.live_witnesses,
        )


def test_coherently_rehashed_false_live_payload_is_rejected_by_e2_and_consumer() -> None:
    """Rehashing every detached body cannot promote an unowned payload."""

    from lawvm.finland.e2_shadow_history import (
        begin_finland_e2_capture_buffer,
        record_finland_e2_transition_capture,
    )

    population, parent_ir = _verified_closed_population()
    before_root = ImmutableIRStateSnapshot(
        exclusively_owned_root=parent_ir
    ).snapshot_root
    seal_result = seal_finland_structural_replace_transition_population(
        member_effect_population=population,
        immediate_state=parent_ir,
        state_revision=0,
        transition_context=_transition_context(parent_ir),
    )
    sealed, fold_state = seal_result.population, seal_result.fold_state
    foldable = tuple(
        outcome
        for outcome in sealed.outcomes
        if outcome.terminal
        in {
            FinlandStructuralReplaceTransitionTerminal.APPLIED,
            FinlandStructuralReplaceTransitionTerminal.NO_WRITE,
        }
    )[-1]
    member = next(
        member
        for member in population.members
        if member.member_identity == foldable.member_identity
    )
    witness = next(
        witness
        for witness in seal_result.live_witnesses.witnesses
        if witness.attempt_order == foldable.attempt_order
    )
    assert foldable.terminal is FinlandStructuralReplaceTransitionTerminal.APPLIED
    assert witness.canonical_legal_path != witness.native_mutation_path
    assert any(
        kind in {"body", "hcontainer"}
        for kind, _label in witness.native_mutation_path
    )
    assert member.payload is not None
    forged_payload = replace(
        member.payload,
        text=member.payload.text + " forged live payload",
    )
    before_tree = witness.before_snapshot.to_ir_node()
    forged_write = replace_at_witnessed(
        before_tree,
        witness.native_mutation_path,
        forged_payload,
        op_id=member.member_identity,
        helper="finland.structural_replace_transition.replace_at_witnessed",
    )
    forged_after = ImmutableIRStateSnapshot(
        exclusively_owned_root=forged_write.tree
    )
    forged_boundary = build_mutation_boundary_report(
        before_tree,
        forged_write.tree,
        (witness.native_mutation_path,),
    )
    forged_witness = replace(
        witness,
        after_snapshot=forged_after,
        receipt=forged_write.receipt,
        audit=forged_write.audit,
        boundary=forged_boundary,
    )
    forged_outcome = replace(
        foldable,
        after_state_root=forged_after.snapshot_root,
        after_node_count=forged_after.node_count,
        receipt_root=structural_replace_receipt_root(forged_write.receipt),
        audit_root=structural_replace_audit_root(forged_write.audit),
        boundary_root=structural_replace_boundary_root(forged_boundary),
    )
    forged_outcomes = tuple(
        forged_outcome if outcome.attempt_order == foldable.attempt_order else outcome
        for outcome in sealed.outcomes
    )
    forged_population = replace(sealed, outcomes=forged_outcomes)
    forged_witnesses = replace(
        seal_result.live_witnesses,
        witnesses=tuple(
            forged_witness
            if candidate.attempt_order == foldable.attempt_order
            else candidate
            for candidate in seal_result.live_witnesses.witnesses
        ),
    )

    e2_capture = begin_finland_e2_capture_buffer(
        member_effect_population=population,
        base_ir=parent_ir,
        transition_context=_transition_context(parent_ir),
        temporal=None,
    )
    first_member = population.members[0]
    first_outcome = sealed.outcomes[0]
    first_witness = seal_result.live_witnesses.witnesses[0]
    record_finland_e2_transition_capture(
        e2_capture,
        member=first_member,
        outcome=first_outcome,
        attempt=first_witness.attempt,
        before_tree=first_witness.before_snapshot.to_ir_node(),
        after_tree=first_witness.after_snapshot.to_ir_node(),
        live_witness=first_witness,
    )
    captured_before_forgery = (
        dict(e2_capture.content_by_ref),
        list(e2_capture.attempt_records),
        list(e2_capture.index_deltas),
        list(e2_capture.non_indexed),
    )
    with pytest.raises(
        ValueError, match="payload root|attempt after-state|transition after-state"
    ):
        record_finland_e2_transition_capture(
            e2_capture,
            member=member,
            outcome=forged_outcome,
            attempt=forged_witness.attempt,
            before_tree=before_tree,
            after_tree=forged_write.tree,
            live_witness=forged_witness,
        )
    assert (
        e2_capture.content_by_ref,
        e2_capture.attempt_records,
        e2_capture.index_deltas,
        e2_capture.non_indexed,
    ) == captured_before_forgery

    with pytest.raises(
        ValueError, match="payload root|attempt after-state|transition after-state"
    ):
        consume_finland_structural_replace_transition_outcomes(
            sealed_population=forged_population,
            attempt_population=seal_result.attempt_population,
            fold_state=fold_state,
            expected_before_state_root=before_root,
            member_effect_population=population,
            transition_context=_transition_context(parent_ir),
            live_witnesses=forged_witnesses,
        )


def test_consumer_rejects_missing_wrong_and_reordered_live_witnesses() -> None:
    population, parent_ir = _verified_closed_population()
    before_root = ImmutableIRStateSnapshot(
        exclusively_owned_root=parent_ir
    ).snapshot_root
    seal_result = seal_finland_structural_replace_transition_population(
        member_effect_population=population,
        immediate_state=parent_ir,
        state_revision=0,
        transition_context=_transition_context(parent_ir),
    )
    sealed, fold_state = seal_result.population, seal_result.fold_state
    live_population = seal_result.live_witnesses
    with pytest.raises(ValueError, match="missing, extra, or out of source order"):
        consume_finland_structural_replace_transition_outcomes(
            sealed_population=sealed,
            attempt_population=seal_result.attempt_population,
            fold_state=fold_state,
            expected_before_state_root=before_root,
            member_effect_population=population,
            transition_context=_transition_context(parent_ir),
            live_witnesses=replace(live_population, witnesses=()),
        )

    witness = live_population.witnesses[0]
    with pytest.raises(ValueError, match="transaction"):
        replace(
            witness,
            transaction_identity=leaf_hash("test.wrong.live.transaction.v1", {"x": 1}),
        )

    if len(live_population.witnesses) > 1:
        with pytest.raises(ValueError, match="strict source order"):
            replace(
                live_population,
                witnesses=tuple(reversed(live_population.witnesses)),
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
    check_finland_structural_replace_consumer_account(
        account, transition_context=_transition_context(base_ir)
    )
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
    check_finland_structural_replace_consumer_account(
        consumers[0], transition_context=_transition_context(base_ir)
    )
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
    seal_result = seal_finland_structural_replace_transition_population(
        member_effect_population=population,
        immediate_state=parent_ir,
        state_revision=0,
        transition_context=_transition_context(parent_ir),
    )
    sealed, fold_state = seal_result.population, seal_result.fold_state
    account = consume_finland_structural_replace_transition_outcomes(
        sealed_population=sealed,
        attempt_population=seal_result.attempt_population,
        fold_state=fold_state,
        expected_before_state_root=before_root,
            member_effect_population=population,
            transition_context=_transition_context(parent_ir),
            live_witnesses=seal_result.live_witnesses,
    )
    check_finland_structural_replace_consumer_account(
        account, transition_context=_transition_context(parent_ir)
    )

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
    seal_result = seal_finland_structural_replace_transition_population(
        member_effect_population=population,
        immediate_state=parent_ir,
        state_revision=0,
        transition_context=_transition_context(parent_ir),
    )
    sealed, fold_state = seal_result.population, seal_result.fold_state
    account = consume_finland_structural_replace_transition_outcomes(
        sealed_population=sealed,
        attempt_population=seal_result.attempt_population,
        fold_state=fold_state,
        expected_before_state_root=before_root,
            member_effect_population=population,
            transition_context=_transition_context(parent_ir),
            live_witnesses=seal_result.live_witnesses,
    )
    check_finland_structural_replace_consumer_account(
        account, transition_context=_transition_context(parent_ir)
    )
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
    seal_result = seal_finland_structural_replace_transition_population(
        member_effect_population=population,
        immediate_state=parent_ir,
        state_revision=0,
        transition_context=_transition_context(parent_ir),
    )
    sealed, fold_state = seal_result.population, seal_result.fold_state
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
            attempt_population=seal_result.attempt_population,
            fold_state=fold_state,
            expected_before_state_root=before_root,
            member_effect_population=population,
            transition_context=_transition_context(parent_ir),
            live_witnesses=seal_result.live_witnesses,
        )
