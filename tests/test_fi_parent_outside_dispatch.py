"""Focused whole-parent Outside intake and assembly custody controls."""

import dataclasses
import datetime as dt
from typing import Any, cast

import pytest
from farchive import Farchive

from lawvm.corpus_store import resolve_farchive_path
from lawvm.core.branch_authority import DEFAULT_ENACTED_CONTEXT
from lawvm.core.ir import LegalOperation
from lawvm.core.phase_result import PhaseResult
from lawvm.core.promotion_chain_carriers.state_snapshot import ImmutableIRStateSnapshot
from lawvm.core.semantic_types import IRNodeKind, StructuralAction
from lawvm.core.timeline import materialize_compiled_pit_ex
from lawvm.core.timeline_results import TimelineCommittedVersionInput
from lawvm.core import timeline as timeline_module
from lawvm.finland import checked_transition_history_ingress_check as ingress_check
from lawvm.finland import replay_entrypoint as replay_entrypoint_module
from lawvm.finland import process_pipeline as process_pipeline_module
from lawvm.finland.apply_loop_state import AmendmentTransactionRollback
from lawvm.finland.checked_transition_history_ingress import (
    FinlandParentCompositionReceivingDisagreement,
    FinlandParentOutsideCompositionAgreement,
    FinlandParentOutsideCompositionDisagreement,
    FinlandParentReceivingFindingCode,
    FinlandParentSourceTerminalKind,
)
from lawvm.finland.checked_transition_history_ingress_check import (
    FinlandParentCompositionReceivingAgreement,
    parent_candidate_complete_nonempty_all_outside,
)
from lawvm.finland.helpers import fi_label_norm
from lawvm.finland.parser_operation_partition_check import (
    ParserOperationOutsideFamilyAgreement,
    ParserOperationPartitionCheckCode,
    ParserOperationPartitionCheckFinding,
    ParserOperationPartitionDisagreement,
)
from lawvm.finland.process_request import _ReplayParentSourceFormulaRoute
from lawvm.finland.replay_entrypoint import ReplayXmlRequest
from lawvm.finland.replay_request import ReplayXmlSinks
from lawvm.finland.source_formula_carriage import FinlandSourceFormulaOccurrenceRequest
from lawvm.finland.source_revision_physical_occurrence import (
    FinlandPhysicalOccurrenceDisposition,
)
from lawvm.finland.statute import ReplayResult
from lawvm.finland.transparent_store import TransparentCorpusStore


def _archive_available() -> bool:
    return resolve_farchive_path("finlex.farchive")[0].exists()


def _require_archive() -> None:
    if not _archive_available():
        pytest.skip("data/finlex.farchive not present; Outside archived control skipped")


def _run_outside_parent_replay(
    *,
    monkeypatch: pytest.MonkeyPatch,
    build_full_products: bool,
    adapt_calls: list[object],
    compile_kwargs: list[dict[str, object]],
    public_sinks: ReplayXmlSinks | None = None,
    lo_ops_out: list[LegalOperation] | None = None,
    source_formula_routes: tuple[_ReplayParentSourceFormulaRoute, ...] = (),
) -> ReplayResult:
    """Ordinary archived Outside replay without private source-formula controls.

    Selection disclosure: the live archived resolver for parent 2020/87 already
    returns the single Outside source 2020/326; no private route or synthetic
    selection override is installed unless an optional observer route is passed.
    """

    _require_archive()
    archive_path = resolve_farchive_path("finlex.farchive")[0]
    archive = Farchive(str(archive_path), readonly=True)
    real_adapt = ingress_check.adapt_finland_parent_receiving_to_core_input
    real_compile = timeline_module.compile_timelines_ex

    def observing_adapt(
        result: (
            FinlandParentCompositionReceivingAgreement
            | FinlandParentCompositionReceivingDisagreement
        ),
    ) -> object:
        adapt_calls.append(result)
        return real_adapt(result)

    def observing_compile(*args: Any, **kwargs: Any) -> Any:
        compile_kwargs.append(dict(kwargs))
        return real_compile(*args, **kwargs)

    sinks = public_sinks
    if lo_ops_out is not None:
        sinks = dataclasses.replace(
            sinks if sinks is not None else ReplayXmlSinks(),
            lo_ops_out=lo_ops_out,
        )
    try:
        corpus = TransparentCorpusStore(archive, cache_only=True)
        with monkeypatch.context() as scoped:
            scoped.setattr(
                ingress_check,
                "adapt_finland_parent_receiving_to_core_input",
                observing_adapt,
            )
            scoped.setattr(timeline_module, "compile_timelines_ex", observing_compile)
            return replay_entrypoint_module.replay_xml(
                request=ReplayXmlRequest(
                    parent_id="2020/87",
                    mode="official_consolidation",
                    corpus=corpus,
                    quiet=True,
                    build_full_products=build_full_products,
                    _parent_source_formula_routes=source_formula_routes,
                ),
                sinks=sinks,
            )
    finally:
        archive.close()


def _capture_outside_agreement(
    monkeypatch: pytest.MonkeyPatch,
    *,
    source_formula_routes: tuple[_ReplayParentSourceFormulaRoute, ...] = (),
) -> FinlandParentOutsideCompositionAgreement:
    holder: list[FinlandParentOutsideCompositionAgreement] = []
    real_outside = ingress_check.check_finland_parent_outside_composition_receiving

    def capture_outside(**kwargs: Any) -> object:
        result = real_outside(**kwargs)
        if type(result) is FinlandParentOutsideCompositionAgreement:
            holder.append(result)
        return result

    monkeypatch.setattr(
        ingress_check,
        "check_finland_parent_outside_composition_receiving",
        capture_outside,
    )
    _run_outside_parent_replay(
        monkeypatch=monkeypatch,
        build_full_products=True if source_formula_routes else False,
        adapt_calls=[],
        compile_kwargs=[],
        source_formula_routes=source_formula_routes,
    )
    assert holder
    return holder[0]


def test_archived_outside_insert_uses_outside_arm_with_zero_core_inputs(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """2020/326→2020/87 Insert completes Outside intake without Core parent input."""

    adapt_calls: list[object] = []
    compile_kwargs: list[dict[str, object]] = []
    lo_ops: list[LegalOperation] = []
    outside_results: list[object] = []
    real_outside = ingress_check.check_finland_parent_outside_composition_receiving

    def capture_outside(**kwargs: Any) -> object:
        captured = real_outside(**kwargs)
        outside_results.append(captured)
        return captured

    monkeypatch.setattr(
        ingress_check,
        "check_finland_parent_outside_composition_receiving",
        capture_outside,
    )
    result = _run_outside_parent_replay(
        monkeypatch=monkeypatch,
        build_full_products=True,
        adapt_calls=adapt_calls,
        compile_kwargs=compile_kwargs,
        lo_ops_out=lo_ops,
    )
    assert adapt_calls == []
    assert outside_results
    assert all(
        type(row) is FinlandParentOutsideCompositionAgreement for row in outside_results
    )
    assert compile_kwargs
    for kwargs in compile_kwargs:
        assert kwargs.get("parent_composition_receiving_input") is None
        assert kwargs.get("checked_history_composition") is None
        assert kwargs.get("checked_history_composition_expected_population") is None

    agreement = cast(FinlandParentOutsideCompositionAgreement, outside_results[0])
    assert type(agreement) is FinlandParentOutsideCompositionAgreement
    assert tuple(
        slot.source_work_id for slot in agreement.expected_population.source_slots
    ) == ("2020/326",)
    terminal = agreement.candidate.source_terminals[0]
    assert terminal.original_process_result is not None
    assert terminal.original_process_result.parent_source_slots == (
        agreement.expected_population.source_slots[0],
    )
    assert terminal.original_process_result.parent_source_slots[0] is (
        agreement.expected_population.source_slots[0]
    )
    assert all(
        type(row) is ParserOperationOutsideFamilyAgreement
        for row in terminal.parser_operation_partition_results
    )
    assert all(
        retained is original
        for retained, original in zip(
            terminal.parser_operation_partition_results,
            terminal.original_process_result.parser_operation_partition_results,
            strict=True,
        )
    )
    retained = terminal.parser_operation_partition_results[0]
    assert type(retained) is ParserOperationOutsideFamilyAgreement
    assert retained.evidence.inputs.affecting_work_id == "2020/326"
    assert retained.evidence.inputs.affected_work_id == "2020/87"

    section = result.find_section("4")
    assert section is not None
    subsection_labels = {
        child.label
        for child in section.children
        if child.kind is IRNodeKind.SUBSECTION and child.label is not None
    }
    assert {"1", "2"} <= subsection_labels
    insert_ops = tuple(
        operation
        for operation in lo_ops
        if operation.source is not None
        and operation.source.statute_id == "2020/326"
        and operation.action is StructuralAction.INSERT
        and operation.target.path == (("section", "4"), ("subsection", "2"))
    )
    assert insert_ops, "source-supported Insert endpoint for 2020/326 was not retained"

    # Reduced products keep the same Outside admission and IR endpoint.
    adapt_calls.clear()
    compile_kwargs.clear()
    outside_results.clear()
    reduced = _run_outside_parent_replay(
        monkeypatch=monkeypatch,
        build_full_products=False,
        adapt_calls=adapt_calls,
        compile_kwargs=compile_kwargs,
    )
    assert adapt_calls == []
    assert outside_results
    assert type(outside_results[0]) is FinlandParentOutsideCompositionAgreement
    assert reduced.products.timelines is None
    assert reduced.products.materialization_spec is None
    assert result.products.timelines is not None
    assert result.products.materialization_spec is not None
    for kwargs in compile_kwargs:
        assert kwargs.get("parent_composition_receiving_input") is None
        assert kwargs.get("checked_history_composition") is None
        assert kwargs.get("checked_history_composition_expected_population") is None
    reduced_section = reduced.find_section("4")
    assert reduced_section is not None
    reduced_labels = {
        child.label
        for child in reduced_section.children
        if child.kind is IRNodeKind.SUBSECTION
    }
    assert {"1", "2"} <= reduced_labels


def test_outside_arm_refuses_omitted_duplicated_and_mutated_source_slots(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Guard-liveness for Outside population identity/order/multiplicity faults."""

    agreement = _capture_outside_agreement(monkeypatch)
    population = agreement.expected_population
    candidate = agreement.candidate
    relation = agreement.prepared_input_relation
    assert parent_candidate_complete_nonempty_all_outside(
        expected_population=population,
        candidate=candidate,
    )

    omitted_population = dataclasses.replace(population, source_slots=())
    omitted = ingress_check.check_finland_parent_outside_composition_receiving(
        expected_population=omitted_population,
        candidate=candidate,
        prepared_input_relation=relation,
    )
    assert type(omitted) is FinlandParentOutsideCompositionDisagreement
    assert any(
        finding.code
        in {
            FinlandParentReceivingFindingCode.OUTSIDE_PROOF_ABSENT,
            FinlandParentReceivingFindingCode.POPULATION_CARDINALITY,
        }
        for finding in omitted.findings
    )

    duplicated_candidate = dataclasses.replace(
        candidate,
        source_terminals=(
            candidate.source_terminals[0],
            dataclasses.replace(candidate.source_terminals[0], order_index=1),
        ),
    )
    duplicated = ingress_check.check_finland_parent_outside_composition_receiving(
        expected_population=population,
        candidate=duplicated_candidate,
        prepared_input_relation=relation,
    )
    assert type(duplicated) is FinlandParentOutsideCompositionDisagreement
    assert any(
        finding.code
        in {
            FinlandParentReceivingFindingCode.POPULATION_CARDINALITY,
            FinlandParentReceivingFindingCode.POPULATION_ORDER,
        }
        for finding in duplicated.findings
    )

    mutated_candidate = dataclasses.replace(
        candidate,
        source_terminals=(
            dataclasses.replace(
                candidate.source_terminals[0],
                source_work_id="9999/999",
            ),
        ),
    )
    mutated = ingress_check.check_finland_parent_outside_composition_receiving(
        expected_population=population,
        candidate=mutated_candidate,
        prepared_input_relation=relation,
    )
    assert type(mutated) is FinlandParentOutsideCompositionDisagreement
    assert any(
        finding.code is FinlandParentReceivingFindingCode.POPULATION_ORDER
        for finding in mutated.findings
    )


def test_live_replay_refuses_foreign_work_proof_and_keeps_no_adapter(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Foreign Outside proof work pair cannot substitute through production."""

    adapt_calls: list[object] = []
    refused: list[FinlandParentOutsideCompositionDisagreement] = []
    real_outside = ingress_check.check_finland_parent_outside_composition_receiving

    def corrupt_work_pair(**kwargs: Any) -> object:
        candidate = kwargs["candidate"]
        terminal = candidate.source_terminals[0]
        retained = terminal.parser_operation_partition_results[0]
        assert type(retained) is ParserOperationOutsideFamilyAgreement
        foreign_inputs = dataclasses.replace(
            retained.evidence.inputs,
            affecting_work_id="9999/001",
            affected_work_id="9999/002",
        )
        foreign_evidence = dataclasses.replace(retained.evidence, inputs=foreign_inputs)
        foreign_outside = dataclasses.replace(retained, evidence=foreign_evidence)
        # Keep original_process_result partition rows aligned so the foreign
        # work-pair join is the discriminating refusal.
        original = terminal.original_process_result
        assert original is not None
        object.__setattr__(
            original,
            "parser_operation_partition_results",
            (foreign_outside,),
        )
        corrupted_terminal = dataclasses.replace(
            terminal,
            parser_operation_partition_results=(foreign_outside,),
            original_process_result=original,
        )
        corrupted_candidate = dataclasses.replace(
            candidate,
            source_terminals=(corrupted_terminal,),
        )
        result = real_outside(
            expected_population=kwargs["expected_population"],
            candidate=corrupted_candidate,
            prepared_input_relation=kwargs.get("prepared_input_relation"),
        )
        if type(result) is FinlandParentOutsideCompositionDisagreement:
            refused.append(result)
        return result

    monkeypatch.setattr(
        ingress_check,
        "check_finland_parent_outside_composition_receiving",
        corrupt_work_pair,
    )
    with pytest.raises(ingress_check.FinlandParentOutsideCompositionOutcomeRefusal) as raised:
        _run_outside_parent_replay(
            monkeypatch=monkeypatch,
            build_full_products=False,
            adapt_calls=adapt_calls,
            compile_kwargs=[],
        )
    assert adapt_calls == []
    assert refused
    assert any(
        finding.code is FinlandParentReceivingFindingCode.SOURCE_PROCESS_JOIN
        for finding in refused[0].findings
    )
    assert raised.value.finland_disagreement is refused[0]


def test_live_replay_refuses_dropped_receipt_population(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Dropped write receipts cannot remain Outside-admissible through replay."""

    adapt_calls: list[object] = []
    refused: list[FinlandParentOutsideCompositionDisagreement] = []
    real_outside = ingress_check.check_finland_parent_outside_composition_receiving

    def drop_receipts(**kwargs: Any) -> object:
        candidate = kwargs["candidate"]
        terminal = candidate.source_terminals[0]
        dropped = dataclasses.replace(terminal, write_receipts=())
        corrupted = dataclasses.replace(candidate, source_terminals=(dropped,))
        result = real_outside(
            expected_population=kwargs["expected_population"],
            candidate=corrupted,
            prepared_input_relation=kwargs.get("prepared_input_relation"),
        )
        if type(result) is FinlandParentOutsideCompositionDisagreement:
            refused.append(result)
        return result

    monkeypatch.setattr(
        ingress_check,
        "check_finland_parent_outside_composition_receiving",
        drop_receipts,
    )
    with pytest.raises(ingress_check.FinlandParentOutsideCompositionOutcomeRefusal):
        _run_outside_parent_replay(
            monkeypatch=monkeypatch,
            build_full_products=False,
            adapt_calls=adapt_calls,
            compile_kwargs=[],
        )
    assert adapt_calls == []
    assert refused
    assert any(
        finding.code
        in {
            FinlandParentReceivingFindingCode.SOURCE_PROCESS_JOIN,
            FinlandParentReceivingFindingCode.FINALIZATION_INSTALLATION,
        }
        for finding in refused[0].findings
    )


def test_live_replay_refuses_omitted_original_process_body(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Terminal copied fields alone cannot bypass the original returned body."""

    adapt_calls: list[object] = []
    refused: list[FinlandParentOutsideCompositionDisagreement] = []
    real_outside = ingress_check.check_finland_parent_outside_composition_receiving

    def omit_original(**kwargs: Any) -> object:
        candidate = kwargs["candidate"]
        terminal = candidate.source_terminals[0]
        omitted = dataclasses.replace(terminal, original_process_result=None)
        corrupted = dataclasses.replace(candidate, source_terminals=(omitted,))
        result = real_outside(
            expected_population=kwargs["expected_population"],
            candidate=corrupted,
            prepared_input_relation=kwargs.get("prepared_input_relation"),
        )
        if type(result) is FinlandParentOutsideCompositionDisagreement:
            refused.append(result)
        return result

    monkeypatch.setattr(
        ingress_check,
        "check_finland_parent_outside_composition_receiving",
        omit_original,
    )
    with pytest.raises(ingress_check.FinlandParentOutsideCompositionOutcomeRefusal):
        _run_outside_parent_replay(
            monkeypatch=monkeypatch,
            build_full_products=False,
            adapt_calls=adapt_calls,
            compile_kwargs=[],
        )
    assert adapt_calls == []
    assert refused
    assert any(
        finding.code is FinlandParentReceivingFindingCode.OUTSIDE_PROOF_ABSENT
        for finding in refused[0].findings
    )


def test_nested_partition_typeerror_escapes_as_software_fault(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Nested partition TypeError must not become an Outside domain finding."""

    def raise_on_recheck(*, inputs: object, proposal: object) -> object:
        raise TypeError("synthetic nested partition software fault")

    # Patch only the Outside receiver's bound checker so process production
    # still obtains a genuine OutsideAgreement, then the fresh recheck faults.
    monkeypatch.setattr(
        ingress_check,
        "check_parser_operation_partition",
        raise_on_recheck,
    )
    with pytest.raises(TypeError, match="synthetic nested partition software fault"):
        _run_outside_parent_replay(
            monkeypatch=monkeypatch,
            build_full_products=False,
            adapt_calls=[],
            compile_kwargs=[],
        )


def test_nested_partition_malformed_return_fails_loud(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Malformed nested partition returns raise TypeError, not domain refusal."""

    def malformed_on_recheck(*, inputs: object, proposal: object) -> object:
        return object()

    monkeypatch.setattr(
        ingress_check,
        "check_parser_operation_partition",
        malformed_on_recheck,
    )
    with pytest.raises(TypeError, match="closed result union"):
        _run_outside_parent_replay(
            monkeypatch=monkeypatch,
            build_full_products=False,
            adapt_calls=[],
            compile_kwargs=[],
        )


def test_optional_observer_request_is_neutral_with_profile_mismatch(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Optional Outside request keeps PROFILE_MISMATCH and does not change admission."""

    route = _ReplayParentSourceFormulaRoute(
        source_work_id="2020/326",
        request=FinlandSourceFormulaOccurrenceRequest.exact_whole_section_replace(
            affecting_work_id="2020/326",
            affected_work_id="2020/87",
            labels=("4",),
        ),
    )
    baseline = _capture_outside_agreement(monkeypatch)
    with_request = _capture_outside_agreement(
        monkeypatch,
        source_formula_routes=(route,),
    )
    assert type(baseline) is FinlandParentOutsideCompositionAgreement
    assert type(with_request) is FinlandParentOutsideCompositionAgreement
    terminal = with_request.candidate.source_terminals[0]
    assert terminal.source_formula_request_present is True
    assert len(terminal.source_formula_occurrence_results) == 1
    result_row = terminal.source_formula_occurrence_results[0]
    assert result_row.request == route.request
    assert (
        result_row.account.disposition
        is FinlandPhysicalOccurrenceDisposition.SOURCE_FORMULA_PROFILE_MISMATCH
    )
    # Baseline without observer request still Outside-admits the same source.
    assert tuple(
        slot.source_work_id for slot in baseline.expected_population.source_slots
    ) == ("2020/326",)


def test_outside_arm_refuses_selected_negative_and_empty_denominator_shapes(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Selected, negative, and empty-denominator cases cannot use Outside."""

    agreement = _capture_outside_agreement(monkeypatch)
    population = agreement.expected_population
    candidate = agreement.candidate
    relation = agreement.prepared_input_relation
    terminal = candidate.source_terminals[0]
    retained = terminal.parser_operation_partition_results[0]
    assert type(retained) is ParserOperationOutsideFamilyAgreement

    from lawvm.finland.johtolause.source_expression_denominator import (
        SourceExpressionDenominatorAccount,
    )

    received_denominator = retained.evidence.inputs.received_denominator
    assert type(received_denominator) is SourceExpressionDenominatorAccount
    empty_denominator = dataclasses.replace(
        received_denominator,
        expressions=received_denominator.expressions,
    )
    object.__setattr__(empty_denominator, "unit_count", 0)
    empty_inputs = dataclasses.replace(
        retained.evidence.inputs,
        received_denominator=empty_denominator,
    )
    empty_evidence = dataclasses.replace(retained.evidence, inputs=empty_inputs)
    empty_outside = dataclasses.replace(retained, evidence=empty_evidence)
    original = terminal.original_process_result
    assert original is not None
    object.__setattr__(
        original,
        "parser_operation_partition_results",
        (empty_outside,),
    )
    empty_candidate = dataclasses.replace(
        candidate,
        source_terminals=(
            dataclasses.replace(
                terminal,
                parser_operation_partition_results=(empty_outside,),
                original_process_result=original,
            ),
        ),
    )
    empty_result = ingress_check.check_finland_parent_outside_composition_receiving(
        expected_population=population,
        candidate=empty_candidate,
        prepared_input_relation=relation,
    )
    assert type(empty_result) is FinlandParentOutsideCompositionDisagreement
    assert any(
        finding.code
        in {
            FinlandParentReceivingFindingCode.OUTSIDE_EMPTY_DENOMINATOR,
            FinlandParentReceivingFindingCode.OUTSIDE_PROOF_ABSENT,
            FinlandParentReceivingFindingCode.OUTSIDE_MALFORMED_RESULT,
        }
        for finding in empty_result.findings
    )

    negative = ParserOperationPartitionDisagreement(
        evidence=retained.evidence,
        findings=(
            ParserOperationPartitionCheckFinding(
                code=ParserOperationPartitionCheckCode.UNSUPPORTED_TERMINAL,
                subject="denominator",
                detail="synthetic negative for Outside guard",
            ),
        ),
    )
    object.__setattr__(original, "parser_operation_partition_results", (negative,))
    negative_candidate = dataclasses.replace(
        candidate,
        source_terminals=(
            dataclasses.replace(
                terminal,
                parser_operation_partition_results=(negative,),
                original_process_result=original,
            ),
        ),
    )
    assert not parent_candidate_complete_nonempty_all_outside(
        expected_population=population,
        candidate=negative_candidate,
    )
    negative_result = ingress_check.check_finland_parent_outside_composition_receiving(
        expected_population=population,
        candidate=negative_candidate,
        prepared_input_relation=relation,
    )
    assert type(negative_result) is FinlandParentOutsideCompositionDisagreement
    assert any(
        finding.code is FinlandParentReceivingFindingCode.OUTSIDE_PROOF_ABSENT
        for finding in negative_result.findings
    )

    selected_marked = dataclasses.replace(
        terminal,
        terminal_kind=FinlandParentSourceTerminalKind.ORDINARY,
        parser_operation_partition_results=(),
        original_process_result=None,
    )
    selected_candidate = dataclasses.replace(
        candidate,
        source_terminals=(selected_marked,),
    )
    assert not parent_candidate_complete_nonempty_all_outside(
        expected_population=population,
        candidate=selected_candidate,
    )
    selected_result = ingress_check.check_finland_parent_outside_composition_receiving(
        expected_population=population,
        candidate=selected_candidate,
        prepared_input_relation=relation,
    )
    assert type(selected_result) is FinlandParentOutsideCompositionDisagreement
    assert any(
        finding.code
        in {
            FinlandParentReceivingFindingCode.OUTSIDE_PROOF_ABSENT,
            FinlandParentReceivingFindingCode.OUTSIDE_SELECTED_PARTICIPATION,
        }
        for finding in selected_result.findings
    )


def test_parent_mixed_outside_plus_checked_refuses_outside_arm(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Outside Insert sibling + checked kind cannot route through Outside arm."""

    agreement = _capture_outside_agreement(monkeypatch)
    population = agreement.expected_population
    candidate = agreement.candidate
    relation = agreement.prepared_input_relation
    outside_terminal = candidate.source_terminals[0]
    checked_sibling = dataclasses.replace(
        outside_terminal,
        source_work_id="2026/87",
        order_index=outside_terminal.order_index + 1,
        terminal_kind=FinlandParentSourceTerminalKind.CHECKED,
        parser_operation_partition_results=(),
        original_process_result=None,
        checked_wave_evidence=None,
        expected_source_wave=None,
    )
    mixed_candidate = dataclasses.replace(
        candidate,
        source_terminals=(outside_terminal, checked_sibling),
    )
    assert not parent_candidate_complete_nonempty_all_outside(
        expected_population=population,
        candidate=mixed_candidate,
    )
    mixed_result = ingress_check.check_finland_parent_outside_composition_receiving(
        expected_population=population,
        candidate=mixed_candidate,
        prepared_input_relation=relation,
    )
    # Outside arm must remain a typed refusal for mixed Outside+checked; the
    # checked-arm ordinary-entrypoint positive for this co-parent stays open.
    assert type(mixed_result) is FinlandParentOutsideCompositionDisagreement
    assert mixed_result.findings


def _empty_zero_output_process_evidence(
    *,
    state: ImmutableIRStateSnapshot,
    revision: int,
    amendment_id: str,
):
    """Empty ordinary rails for a ZERO_OUTPUT co-parent sibling."""

    from lawvm.finland.apply_loop_state import (
        FinlandTimelineHistoryCoalescenceResult,
        admit_final_timeline_candidates,
    )
    from lawvm.finland.process_result_builder import FinlandCompositionProcessEvidence
    from lawvm.finland.replay_history_emission import FiUnjoinedEmissionPopulationResidual

    return FinlandCompositionProcessEvidence(
        initial_state=state,
        before_apply_state=state,
        before_apply_revision=revision,
        attempted_state=state,
        attempted_revision=revision,
        returned_state=state,
        returned_revision=revision,
        resolved_operations=(),
        applied_members=(),
        coalescence=FinlandTimelineHistoryCoalescenceResult(
            input_items=(),
            candidates=(),
            recognizer_accounts=(),
            snapshot_ownership_accounts=(),
            source_complete_scaffold_accounts=(),
        ),
        candidate_admission=admit_final_timeline_candidates(
            (),
            amendment_id=amendment_id,
        ),
        emitted_operations=(),
        member_emission_captures=(),
        unjoined_emission_population=FiUnjoinedEmissionPopulationResidual(
            applied_members=(),
            emitted_operations=(),
        ),
        attempted_mutation_events=(),
        attempted_write_audits=(),
        attempted_write_receipts=(),
        attempted_temporal_events=(),
        attempted_migration_events=(),
        rollback=None,
    )


def test_parent_mixed_outside_insert_plus_checked_completes_checked_arm(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Outside Insert + checked Replace co-parent through ordinary/checked arm.

    Outside-arm refusal remains the prior witness; this qualifies the open
    checked-arm positive: empty ZERO_OUTPUT Outside sibling conserves its
    OutsideFamilyAgreement, checked Replace retains its wave, and Core
    compile→freeze→verify succeeds with attached parent custody.
    """

    from lawvm.core.timeline_output_verification import (
        TimelineOutputVerificationAgreement,
        verify_timeline_frozen_output,
    )
    from lawvm.core.timeline_results import (
        TimelineParentCheckedProcessTerminal,
        TimelineParentZeroOutputProcessTerminal,
    )
    from lawvm.finland import replay_products as product_owner
    from lawvm.finland.parser_operation_partition_check import (
        ParserOperationPartitionAgreement,
    )
    from tests.test_fi_checked_transition_history_ingress_check import (
        _build_parent_singleton_witness,
    )

    outside = _capture_outside_agreement(monkeypatch)
    checked_w = _build_parent_singleton_witness()
    outside_t = outside.candidate.source_terminals[0]
    checked_t = checked_w.finland_agreement.candidate.source_terminals[0]
    checked_pop = checked_w.finland_agreement.expected_population
    checked_cand = checked_w.finland_agreement.candidate
    assert type(outside_t.parser_operation_partition_results[0]) is (
        ParserOperationOutsideFamilyAgreement
    )
    assert type(checked_t.parser_operation_partition_results[0]) is (
        ParserOperationPartitionAgreement
    )
    assert checked_t.checked_wave_evidence is not None

    initial = checked_pop.initial_state
    initial_rev = checked_pop.initial_revision
    outside_slot = dataclasses.replace(
        outside.expected_population.source_slots[0],
        order_index=0,
        source_parent_id=checked_pop.parent_id,
        source_formula_request=None,
    )
    checked_slot = dataclasses.replace(checked_pop.source_slots[0], order_index=1)
    dual_pop = dataclasses.replace(
        checked_pop,
        source_slots=(outside_slot, checked_slot),
    )
    outside_sibling = dataclasses.replace(
        outside_t,
        order_index=0,
        terminal_kind=FinlandParentSourceTerminalKind.ZERO_OUTPUT,
        source_formula_request_present=False,
        input_state=initial,
        input_revision=initial_rev,
        returned_state=initial,
        returned_revision=initial_rev,
        process_evidence=_empty_zero_output_process_evidence(
            state=initial,
            revision=initial_rev,
            amendment_id=outside_t.source_work_id,
        ),
        operations=(),
        mutation_events=(),
        write_audits=(),
        write_receipts=(),
        temporal_events=(),
        migration_events=(),
        checked_wave_evidence=None,
        expected_source_wave=None,
        source_formula_occurrence_result=None,
        source_formula_occurrence_results=(),
        source_formula_construction_accounts=(),
    )
    checked_sibling = dataclasses.replace(
        checked_t,
        order_index=1,
        input_state=initial,
        input_revision=initial_rev,
    )
    dual_candidate = dataclasses.replace(
        checked_cand,
        pre_process_state=initial,
        pre_process_revision=initial_rev,
        source_terminals=(outside_sibling, checked_sibling),
    )
    assert not parent_candidate_complete_nonempty_all_outside(
        expected_population=dual_pop,
        candidate=dual_candidate,
    )
    fi = ingress_check.check_finland_parent_composition_receiving(
        expected_population=dual_pop,
        candidate=dual_candidate,
        prepared_input_relation=checked_w.finland_agreement.prepared_input_relation,
    )
    assert type(fi) is FinlandParentCompositionReceivingAgreement
    proj = ingress_check.adapt_finland_parent_receiving_to_core_input(fi)
    parent_input = proj.receiving_input
    assert tuple(type(t) for t in parent_input.source_terminals) == (
        TimelineParentZeroOutputProcessTerminal,
        TimelineParentCheckedProcessTerminal,
    )
    assert parent_input.source_terminals[0].execution_evidence is not None
    assert (
        parent_input.source_terminals[0].execution_evidence.unresolved_member_emission_population
        is None
    )
    assert len(proj.source_bindings) == 2
    assert type(proj.source_bindings[0].original_parser_operation_partition_results[0]) is (
        ParserOperationOutsideFamilyAgreement
    )
    assert type(proj.source_bindings[1].original_parser_operation_partition_results[0]) is (
        ParserOperationPartitionAgreement
    )

    core_call = checked_w.core_receiver_originals[0]
    composition, expected = product_owner._build_parent_checked_history_composition(
        parent_input=parent_input,
        base=checked_w.actual_base,
        operations=core_call.actual_operations or (),
        temporal_events=core_call.actual_temporal_events or (),
        migrations=core_call.actual_migration_events or (),
        base_enacted_date=core_call.actual_base_enacted_date or "",
    )
    assert len(composition.waves) == 1
    fi_checked = checked_sibling.checked_wave_evidence
    assert fi_checked is not None
    fi_wave = fi_checked.wave_evidence
    assert composition.waves[0].execution_evidence_root == fi_wave.execution_evidence_root
    assert composition.waves[0].source_subject_root == fi_wave.source_subject_root
    assert composition.retained_unresolved_influence_account is None
    assert len(composition.ordinary_intervals) >= 2

    compiled = timeline_module.compile_timelines_ex(
        checked_w.actual_base,
        list(core_call.actual_operations or ()),
        temporal_events=core_call.actual_temporal_events or (),
        migration_events=core_call.actual_migration_events or (),
        base_enacted_date=core_call.actual_base_enacted_date or "",
        label_norm=fi_label_norm,
        authority_context=core_call.actual_authority_context or DEFAULT_ENACTED_CONTEXT,
        authorizations=core_call.actual_authorizations or (),
        base_date=core_call.actual_base_date or "",
        parent_composition_receiving_input=parent_input,
        checked_history_composition=composition,
        checked_history_composition_expected_population=expected,
    )
    product = compiled.frozen_output_product
    assert product is not None
    assert type(verify_timeline_frozen_output(product)) is (
        TimelineOutputVerificationAgreement
    )
    assert compiled.checked_history_composition is not None
    assert compiled.checked_history_composition.parent_receiving_input is parent_input


def test_malformed_outside_checker_return_fails_loud(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Software-fault Outside returns must not become domain negatives."""

    _require_archive()

    def malformed(**_kwargs: object) -> object:
        return object()

    monkeypatch.setattr(
        ingress_check,
        "check_finland_parent_outside_composition_receiving",
        malformed,
    )
    with pytest.raises(TypeError, match="unsupported exact result type"):
        _run_outside_parent_replay(
            monkeypatch=monkeypatch,
            build_full_products=False,
            adapt_calls=[],
            compile_kwargs=[],
        )


def test_checked_archived_positives_still_invoke_narrow_adapter(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Preserve 2026/87 and 2026/100 automatic checked positives and adapter use."""

    from tests.test_fi_checked_transition_history_ingress_check import (
        _assert_route_free_automatic_replay_repeats_checked_pits,
        _build_parent_replication_singleton_witness,
        _build_parent_singleton_witness,
        _run_route_free_automatic_replay_with_fixed_selection,
        _traverse_checked_legal_path,
    )

    adapt_calls: list[str] = []
    real_adapt = ingress_check.adapt_finland_parent_receiving_to_core_input

    def observing_adapt(
        result: (
            FinlandParentCompositionReceivingAgreement
            | FinlandParentCompositionReceivingDisagreement
        ),
    ) -> object:
        adapt_calls.append(type(result).__name__)
        return real_adapt(result)

    monkeypatch.setattr(
        ingress_check,
        "adapt_finland_parent_receiving_to_core_input",
        observing_adapt,
    )

    for builder, effective in (
        (_build_parent_singleton_witness, "2026-01-26"),
        (_build_parent_replication_singleton_witness, "2026-02-01"),
    ):
        before_count = len(adapt_calls)
        witness = builder()
        assert type(witness.finland_agreement) is FinlandParentCompositionReceivingAgreement
        assert adapt_calls[before_count:], "checked positive did not invoke narrow adapter"
        assert all(
            name == "FinlandParentCompositionReceivingAgreement"
            for name in adapt_calls[before_count:]
        )
        pits = tuple(
            materialize_compiled_pit_ex(
                witness.compilation_result,
                (
                    dt.date.fromisoformat(effective) + dt.timedelta(days=offset)
                ).isoformat(),
                base=witness.actual_base,
                label_norm=fi_label_norm,
            )
            for offset in (-1, 0, 1)
        )
        automatic = _run_route_free_automatic_replay_with_fixed_selection(
            witness,
            monkeypatch=monkeypatch,
        )
        _assert_route_free_automatic_replay_repeats_checked_pits(
            witness,
            automatic,
            pits,
        )
        composition = witness.core_receiver_originals[0].actual_checked_history_composition
        assert composition is not None
        committed = tuple(
            terminal
            for terminal in (
                *composition.waves[0].account.member_terminals,
                *composition.waves[0].account.account_residual_terminals,
            )
            if type(terminal) is TimelineCommittedVersionInput
        )
        assert committed
        for terminal in committed:
            at_section = _traverse_checked_legal_path(
                pits[1].statute.body,
                terminal.resolved_target_path,
            )
            assert ImmutableIRStateSnapshot(exclusively_owned_root=at_section) == (
                terminal.landed_section
            )


def test_optional_public_sinks_remain_neutral_for_outside(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Optional sinks do not grant Outside admission or change the Insert endpoint."""

    emitted: list[LegalOperation] = []
    findings: list[Any] = []
    sinks = ReplayXmlSinks(lo_ops_out=emitted, findings_out=findings)
    adapt_calls: list[object] = []
    compile_kwargs: list[dict[str, object]] = []
    baseline = _run_outside_parent_replay(
        monkeypatch=monkeypatch,
        build_full_products=True,
        adapt_calls=adapt_calls,
        compile_kwargs=compile_kwargs,
    )
    result = _run_outside_parent_replay(
        monkeypatch=monkeypatch,
        build_full_products=True,
        adapt_calls=adapt_calls,
        compile_kwargs=compile_kwargs,
        public_sinks=sinks,
    )
    assert adapt_calls == []
    assert emitted
    assert ImmutableIRStateSnapshot(exclusively_owned_root=result.ir) == (
        ImmutableIRStateSnapshot(exclusively_owned_root=baseline.ir)
    )
    assert result.findings == baseline.findings
    assert result.products.required_effect_influence_account == (
        baseline.products.required_effect_influence_account
    )
    section = result.find_section("4")
    assert section is not None
    labels = {
        child.label
        for child in section.children
        if child.kind is IRNodeKind.SUBSECTION
    }
    assert {"1", "2"} <= labels


@pytest.mark.parametrize("mutation", ("equal", "date", "edge", "missing", "duplicate"))
def test_live_replay_refuses_substituted_process_selection_slot(
    monkeypatch: pytest.MonkeyPatch,
    mutation: str,
) -> None:
    """Actual Outside return must retain the exact selected input occurrence."""

    real_outside = ingress_check.check_finland_parent_outside_composition_receiving
    refused: list[FinlandParentOutsideCompositionDisagreement] = []

    def corrupt_slot(**kwargs: Any) -> object:
        positive = real_outside(**kwargs)
        assert type(positive) is FinlandParentOutsideCompositionAgreement
        population = kwargs["expected_population"]
        candidate = kwargs["candidate"]
        slot = population.source_slots[0]
        if mutation in {"equal", "date", "edge"}:
            changes = {"effective_date": "2200-01-01"} if mutation == "date" else (
                {"edge_kind": "synthetic_foreign_edge"} if mutation == "edge" else {}
            )
            changed_slot = dataclasses.replace(slot, **changes)
            assert changed_slot is not slot
            population = dataclasses.replace(population, source_slots=(changed_slot,))
        else:
            terminal = candidate.source_terminals[0]
            original = terminal.original_process_result
            assert original is not None
            object.__setattr__(
                original,
                "parent_source_slots",
                () if mutation == "missing" else (slot, slot),
            )
        result = real_outside(
            expected_population=population,
            candidate=candidate,
            prepared_input_relation=kwargs.get("prepared_input_relation"),
        )
        assert type(result) is FinlandParentOutsideCompositionDisagreement
        refused.append(result)
        return result

    monkeypatch.setattr(ingress_check, "check_finland_parent_outside_composition_receiving", corrupt_slot)
    compile_kwargs: list[dict[str, object]] = []
    with pytest.raises(ingress_check.FinlandParentOutsideCompositionOutcomeRefusal):
        _run_outside_parent_replay(
            monkeypatch=monkeypatch, build_full_products=False,
            adapt_calls=[], compile_kwargs=compile_kwargs,
        )
    assert compile_kwargs == []
    assert any(finding.path.endswith(".parent_source_slots") for finding in refused[0].findings)


@pytest.mark.parametrize("field", ("operations_after", "write_receipts_after", "write_audits_after"))
def test_live_replay_refuses_equal_foreign_finalizer_output(
    monkeypatch: pytest.MonkeyPatch,
    field: str,
) -> None:
    """Equal-valued output copies cannot satisfy original occurrence custody."""

    real_outside = ingress_check.check_finland_parent_outside_composition_receiving
    refused: list[FinlandParentOutsideCompositionDisagreement] = []

    def corrupt_output(**kwargs: Any) -> object:
        positive = real_outside(**kwargs)
        assert type(positive) is FinlandParentOutsideCompositionAgreement
        candidate = kwargs["candidate"]
        rows = getattr(candidate.finalization, field)
        assert rows
        copied = dataclasses.replace(rows[0])
        assert copied == rows[0] and copied is not rows[0]
        finalization = dataclasses.replace(candidate.finalization, **{field: (copied, *rows[1:])})
        result = real_outside(
            expected_population=kwargs["expected_population"],
            candidate=dataclasses.replace(candidate, finalization=finalization),
            prepared_input_relation=kwargs.get("prepared_input_relation"),
        )
        assert type(result) is FinlandParentOutsideCompositionDisagreement
        refused.append(result)
        return result

    monkeypatch.setattr(ingress_check, "check_finland_parent_outside_composition_receiving", corrupt_output)
    compile_kwargs: list[dict[str, object]] = []
    with pytest.raises(ingress_check.FinlandParentOutsideCompositionOutcomeRefusal):
        _run_outside_parent_replay(
            monkeypatch=monkeypatch, build_full_products=False,
            adapt_calls=[], compile_kwargs=compile_kwargs,
        )
    assert compile_kwargs == []
    assert any(finding.path == f"finalization.{field}" for finding in refused[0].findings)


@pytest.mark.parametrize("field", ("parent_id", "amendment_edge_kind"))
def test_process_entry_refuses_selected_call_context_mismatch(
    monkeypatch: pytest.MonkeyPatch,
    field: str,
) -> None:
    """The actual call validates its retained slot before parsing or replay."""

    real_process = process_pipeline_module.process_muutoslaki_resolved

    def mismatched_call(call: Any) -> object:
        assert call.parent_source_slot is not None
        return real_process(dataclasses.replace(call, **{field: "synthetic_foreign_context"}))

    monkeypatch.setattr(process_pipeline_module, "process_muutoslaki_resolved", mismatched_call)
    compile_kwargs: list[dict[str, object]] = []
    with pytest.raises(ValueError, match="FINLAND_PARENT_SOURCE_SLOT_CALL_MISMATCH"):
        _run_outside_parent_replay(
            monkeypatch=monkeypatch, build_full_products=False,
            adapt_calls=[], compile_kwargs=compile_kwargs,
        )
    assert compile_kwargs == []


def test_live_replay_refuses_unqualified_outside_rollback(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A synthetic rollback claim cannot forward attempted rows as installed output."""

    real_outside = ingress_check.check_finland_parent_outside_composition_receiving
    refused: list[FinlandParentOutsideCompositionDisagreement] = []

    def propose_rollback(**kwargs: Any) -> object:
        positive = real_outside(**kwargs)
        assert type(positive) is FinlandParentOutsideCompositionAgreement
        candidate = kwargs["candidate"]
        terminal = candidate.source_terminals[0]
        original = terminal.original_process_result
        evidence = terminal.process_evidence
        assert original is not None and evidence is not None
        rollback = AmendmentTransactionRollback(
            mutation_events=evidence.attempted_mutation_events,
            write_audits=evidence.attempted_write_audits,
            write_receipts=evidence.attempted_write_receipts,
            migration_events=original.migration_events,
            temporal_events=original.temporal_events,
        )
        changed_evidence = dataclasses.replace(evidence, rollback=rollback)
        object.__setattr__(original, "composition_process_evidence", (changed_evidence,))
        changed_terminal = dataclasses.replace(
            terminal, process_evidence=changed_evidence,
        )
        result = real_outside(
            expected_population=kwargs["expected_population"],
            candidate=dataclasses.replace(candidate, source_terminals=(changed_terminal,)),
            prepared_input_relation=kwargs.get("prepared_input_relation"),
        )
        assert type(result) is FinlandParentOutsideCompositionDisagreement
        refused.append(result)
        return result

    monkeypatch.setattr(ingress_check, "check_finland_parent_outside_composition_receiving", propose_rollback)
    compile_kwargs: list[dict[str, object]] = []
    with pytest.raises(ingress_check.FinlandParentOutsideCompositionOutcomeRefusal):
        _run_outside_parent_replay(
            monkeypatch=monkeypatch, build_full_products=False,
            adapt_calls=[], compile_kwargs=compile_kwargs,
        )
    assert compile_kwargs == []
    assert any(finding.path.endswith(".rollback") for finding in refused[0].findings)


def test_actual_outside_selection_slot_survives_absent_metadata_seed(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Selection custody does not invent or require a source metadata seed."""

    real_process = process_pipeline_module.process_muutoslaki_resolved
    calls: list[Any] = []

    def without_seed(call: Any) -> object:
        retained_call = dataclasses.replace(call, selection_metadata=None)
        assert retained_call.parent_source_slot is call.parent_source_slot
        calls.append(retained_call)
        return real_process(retained_call)

    monkeypatch.setattr(process_pipeline_module, "process_muutoslaki_resolved", without_seed)
    agreement = _capture_outside_agreement(monkeypatch)
    assert len(calls) == 1 and calls[0].selection_metadata is None
    original = agreement.candidate.source_terminals[0].original_process_result
    assert original is not None
    assert original.parent_source_slots[0] is calls[0].parent_source_slot
    assert calls[0].parent_source_slot is agreement.expected_population.source_slots[0]


def test_actual_process_selection_slot_survives_merge_and_cleanup(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Returned-body transformations conserve the actual selection occurrence."""

    agreement = _capture_outside_agreement(monkeypatch)
    original = agreement.candidate.source_terminals[0].original_process_result
    assert original is not None
    slot = agreement.expected_population.source_slots[0]
    merged = original.merge(PhaseResult(output=original.output))
    assert merged.parent_source_slots == (slot,)
    assert merged.parent_source_slots[0] is slot
    cleaned = process_pipeline_module._record_source_formula_cleanup_failure(
        original,
        error=ValueError("synthetic source-formula cleanup failure"),
        amendment_id=slot.source_work_id,
    )
    assert type(cleaned) is type(original)
    assert cleaned.parent_source_slots[0] is slot
