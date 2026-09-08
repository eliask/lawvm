"""Maintained-process tests for parser-denominator source/work receiving."""

import copy
import dataclasses
from dataclasses import dataclass
from typing import Any

import pytest

from lawvm.core.ir import LegalOperation
from lawvm.core.phase_result import PhaseResult
from lawvm.core.stage_result import StageResult
from lawvm.finland import process_acquisition, process_pipeline
from lawvm.finland.apply_events import ApplyMutationEvent
from lawvm.finland.corpus import get_corpus
from lawvm.finland.helpers import _fi_label_postprocessor
from lawvm.finland.johtolause.api import (
    ClauseParserEvidenceTape,
    parse_clause,
)
from lawvm.finland.johtolause.source_expression_denominator import (
    SourceExpressionDenominatorAccount,
)
from lawvm.finland.johtolause.source_expression_denominator_check import (
    SourceExpressionDenominatorAgreement,
)
from lawvm.finland.metadata import (
    FinlandOperativeClauseSelection,
    FinlandOperativeClauseSelectionStatus,
)
from lawvm.finland.ops import FailedOp, ResolvedOp
from lawvm.finland.parser_denominator_receiving import (
    FinlandParserDenominatorSelectionDisposition,
    FinlandParserDenominatorSelectionUnavailable,
)
from lawvm.finland.parser_denominator_receiving_check import (
    FinlandParserDenominatorReceivingAgreement,
    FinlandParserDenominatorReceivingDisagreement,
    FinlandParserDenominatorReceivingDisagreementCode,
    FinlandParserDenominatorReceivingResult,
)
from lawvm.finland.process_call import resolve_process_amendment_call
from lawvm.finland.process_request import ProcessAmendmentRequest
from lawvm.finland.process_result_builder import ProcessAmendmentSinks
from lawvm.finland.source_formula_carriage import (
    FinlandSourceFormulaOccurrenceRequest,
    FinlandSourceFormulaOccurrenceResult,
)
from lawvm.finland.statute import ReplayState, StatuteContext


@dataclass(frozen=True, slots=True)
class _ExistingProcessSurface:
    result: PhaseResult[ReplayState]
    canonical_stages: tuple[StageResult[list[ResolvedOp]], ...]
    legal_operations: tuple[LegalOperation, ...]
    failed_operations: tuple[FailedOp, ...]
    mutation_events: tuple[ApplyMutationEvent, ...]


@dataclass(frozen=True, slots=True)
class _ProcessRun:
    surface: _ExistingProcessSurface
    receiving: tuple[FinlandParserDenominatorReceivingResult, ...]
    formula_results: tuple[FinlandSourceFormulaOccurrenceResult, ...]


def _formula_request(
    amendment_id: str,
    parent_id: str,
) -> FinlandSourceFormulaOccurrenceRequest:
    labels = ("3", "4") if amendment_id == "2026/87" else ("1",)
    return FinlandSourceFormulaOccurrenceRequest.exact_whole_section_replace(
        affecting_work_id=amendment_id,
        affected_work_id=parent_id,
        labels=labels,
    )


def _run_process(
    amendment_id: str,
    parent_id: str,
    *,
    request_present: bool = False,
    receiving_sink_present: bool = True,
    receiving_rows: (
        list[FinlandParserDenominatorReceivingResult] | None
    ) = None,
) -> _ProcessRun:
    corpus = get_corpus()
    parent_xml = corpus.read_source(parent_id)
    assert parent_xml is not None
    context = StatuteContext.from_xml(parent_xml, _fi_label_postprocessor)
    request = (
        _formula_request(amendment_id, parent_id)
        if request_present
        else None
    )
    formula_results: list[FinlandSourceFormulaOccurrenceResult] = []
    canonical_stages: list[StageResult[list[ResolvedOp]]] = []
    legal_operations: list[LegalOperation] = []
    failed_operations: list[FailedOp] = []
    mutation_events: list[ApplyMutationEvent] = []
    sinks = ProcessAmendmentSinks(
        source_formula_occurrence_results_out=(
            formula_results if request is not None else None
        ),
        canonical_op_stages=canonical_stages,
        lo_ops_out=legal_operations,
        failed_ops_out=failed_operations,
        mutation_events_out=mutation_events,
    )
    process_call = resolve_process_amendment_call(
        ProcessAmendmentRequest(
            amendment_id=amendment_id,
            state=ReplayState(ir=copy.deepcopy(context.base_ir)),
            ctx=context,
            replay_mode="legal_pit",
            parent_id=parent_id,
            corpus=corpus,
            source_formula_occurrence_request=request,
        ),
        sinks,
    )
    receiving = [] if receiving_rows is None else receiving_rows
    result = process_pipeline.process_muutoslaki_resolved(
        process_call,
        parser_denominator_receiving_results_out=(
            receiving if receiving_sink_present else None
        ),
    )
    return _ProcessRun(
        surface=_ExistingProcessSurface(
            result=result,
            canonical_stages=tuple(canonical_stages),
            legal_operations=tuple(legal_operations),
            failed_operations=tuple(failed_operations),
            mutation_events=tuple(mutation_events),
        ),
        receiving=tuple(receiving),
        formula_results=tuple(formula_results),
    )


def _codes(
    result: FinlandParserDenominatorReceivingResult,
) -> tuple[FinlandParserDenominatorReceivingDisagreementCode, ...]:
    assert type(result) is FinlandParserDenominatorReceivingDisagreement
    return tuple(finding.code for finding in result.findings)


@pytest.mark.parametrize(
    ("amendment_id", "parent_id"),
    (("2026/87", "2023/127"), ("2026/100", "2024/716")),
)
def test_request_free_real_process_joins_selected_clause_account_and_work_pair(
    amendment_id: str,
    parent_id: str,
) -> None:
    run = _run_process(amendment_id, parent_id)
    assert len(run.receiving) == 1
    joined = run.receiving[0]
    assert type(joined) is FinlandParserDenominatorReceivingAgreement
    assert (
        joined.selection_disposition
        is FinlandParserDenominatorSelectionDisposition.SELECTED
    )
    assert joined.affecting_work_id == amendment_id
    assert joined.affected_work_id == parent_id
    assert type(joined.relation.received_denominator) is (
        SourceExpressionDenominatorAccount
    )
    assert (
        joined.account_root
        == joined.relation.received_denominator.account_root
    )
    assert type(joined.relation.emitted_account_check) is (
        SourceExpressionDenominatorAgreement
    )
    selection = joined.relation.selection
    assert type(selection) is FinlandOperativeClauseSelection
    assert selection.selection_status is (
        FinlandOperativeClauseSelectionStatus.SELECTED
    )
    assert selection.formula_xml_path
    assert selection.block_container_xml_path
    assert selection.block_xml_path


@pytest.mark.parametrize(
    ("amendment_id", "parent_id"),
    (("2026/87", "2023/127"), ("2026/100", "2024/716")),
)
def test_request_and_receiving_sink_do_not_change_join_or_existing_outputs(
    amendment_id: str,
    parent_id: str,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    request_free = _run_process(amendment_id, parent_id)
    observed_without_sink: list[FinlandParserDenominatorReceivingResult] = []
    original_check = (
        process_pipeline.check_finland_parser_denominator_receiving
    )

    def observe_without_sink(*args: Any, **kwargs: Any) -> object:
        result = original_check(*args, **kwargs)
        observed_without_sink.append(result)
        return result

    monkeypatch.setattr(
        process_pipeline,
        "check_finland_parser_denominator_receiving",
        observe_without_sink,
    )
    without_sink = _run_process(
        amendment_id,
        parent_id,
        receiving_sink_present=False,
    )
    requested_without_sink = _run_process(
        amendment_id,
        parent_id,
        request_present=True,
        receiving_sink_present=False,
    )
    monkeypatch.setattr(
        process_pipeline,
        "check_finland_parser_denominator_receiving",
        original_check,
    )
    requested = _run_process(
        amendment_id,
        parent_id,
        request_present=True,
    )

    assert len(observed_without_sink) == 2
    assert all(
        type(result) is FinlandParserDenominatorReceivingAgreement
        for result in observed_without_sink
    )
    observed_request_free = observed_without_sink[0]
    observed_requested = observed_without_sink[1]
    request_free_join = request_free.receiving[0]
    requested_join = requested.receiving[0]
    assert type(observed_request_free) is (
        FinlandParserDenominatorReceivingAgreement
    )
    assert type(observed_requested) is (
        FinlandParserDenominatorReceivingAgreement
    )
    assert type(request_free_join) is (
        FinlandParserDenominatorReceivingAgreement
    )
    assert type(requested_join) is (
        FinlandParserDenominatorReceivingAgreement
    )
    assert (
        observed_request_free.relation_root
        == observed_requested.relation_root
        == request_free_join.relation_root
        == requested_join.relation_root
    )
    assert without_sink.receiving == ()
    assert requested_without_sink.receiving == ()
    assert request_free.surface == without_sink.surface
    assert requested_without_sink.surface == requested.surface
    assert request_free.formula_results == ()
    assert len(requested.formula_results) == 1


def test_selector_failure_is_typed_nonpositive_and_preserves_request_observer(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def fail_selector(_raw: bytes) -> FinlandOperativeClauseSelection:
        raise RuntimeError("synthetic selector boundary failure")

    monkeypatch.setattr(
        process_acquisition,
        "get_johtolause_source_selection",
        fail_selector,
    )
    request_free = _run_process("2026/87", "2023/127")
    requested = _run_process(
        "2026/87",
        "2023/127",
        request_present=True,
    )

    for run in (request_free, requested):
        joined = run.receiving[0]
        assert type(joined) is FinlandParserDenominatorReceivingAgreement
        assert (
            joined.selection_disposition
            is FinlandParserDenominatorSelectionDisposition.UNAVAILABLE
        )
        assert type(joined.relation.selection) is (
            FinlandParserDenominatorSelectionUnavailable
        )
        assert (
            joined.relation.selection.exception_type == "RuntimeError"
        )
    assert request_free.formula_results == ()
    assert len(requested.formula_results) == 1
    assert (
        "synthetic selector boundary failure"
        in requested.formula_results[0].account.detail
    )


def test_substituted_withheld_and_stale_selected_paths_are_disagreements(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    original_selector = (
        process_acquisition.get_johtolause_source_selection
    )

    def substituted_withheld(
        raw: bytes,
    ) -> FinlandOperativeClauseSelection:
        selected = original_selector(raw)
        assert selected.candidate_count == 1
        return FinlandOperativeClauseSelection(
            selection_status=(
                FinlandOperativeClauseSelectionStatus.WITHHELD
            ),
            rule_id=selected.rule_id,
            candidate_count=0,
            detail="synthetic selected candidate was withheld",
        )

    monkeypatch.setattr(
        process_acquisition,
        "get_johtolause_source_selection",
        substituted_withheld,
    )
    withheld = _run_process("2026/87", "2023/127").receiving[0]
    assert _codes(withheld) == (
        FinlandParserDenominatorReceivingDisagreementCode.SELECTION,
    )

    def stale_path(raw: bytes) -> FinlandOperativeClauseSelection:
        selected = original_selector(raw)
        return dataclasses.replace(
            selected,
            block_xml_path=(
                *selected.block_xml_path[:-1],
                (selected.block_xml_path[-1][0], "999"),
            ),
        )

    monkeypatch.setattr(
        process_acquisition,
        "get_johtolause_source_selection",
        stale_path,
    )
    stale = _run_process("2026/87", "2023/127").receiving[0]
    assert _codes(stale) == (
        FinlandParserDenominatorReceivingDisagreementCode.SELECTION,
    )


def test_different_parse_result_fails_parse_and_account_relations(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def substitute_parse(_text: str, **kwargs: Any) -> object:
        return parse_clause(
            "kumotaan 99 §",
            statute_id=kwargs["statute_id"],
            totality_policy=kwargs["totality_policy"],
        )

    monkeypatch.setattr(process_pipeline, "parse_clause", substitute_parse)
    receiving: list[FinlandParserDenominatorReceivingResult] = []
    with pytest.raises(
        ValueError,
        match="FI_SOURCE_DESCENDANT_SCOPE_PARSE_SOURCE_MISMATCH",
    ):
        _run_process(
            "2026/87",
            "2023/127",
            receiving_rows=receiving,
        )
    result = receiving[0]
    assert set(_codes(result)) == {
        FinlandParserDenominatorReceivingDisagreementCode.PARSE_BINDING,
        FinlandParserDenominatorReceivingDisagreementCode.ACCOUNT_CHECK,
    }


def test_wrong_received_account_hash_fails_exact_account_check(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    original_parse = process_pipeline.parse_clause

    def substitute_account(text: str, **kwargs: Any) -> object:
        result = original_parse(text, **kwargs)
        other = parse_clause(text + " muu")
        other_account = other.source_expression_denominator
        assert type(other_account) is SourceExpressionDenominatorAccount
        result.source_expression_denominator = other_account
        return result

    monkeypatch.setattr(
        process_pipeline,
        "parse_clause",
        substitute_account,
    )
    result = _run_process("2026/87", "2023/127").receiving[0]
    assert FinlandParserDenominatorReceivingDisagreementCode.ACCOUNT_CHECK in (
        _codes(result)
    )


@pytest.mark.parametrize(
    "field_name",
    ("acquired_clause_text", "source_xml_hash"),
)
def test_wrong_acquired_clause_or_xml_hash_fails_source_join(
    field_name: str,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    original_build = (
        process_pipeline.build_finland_parser_denominator_receiving_relation
    )

    def substitute_source_fact(**kwargs: Any) -> object:
        relation = original_build(**kwargs)
        wrong_value = (
            relation.acquired_clause_text + " synthetic mismatch"
            if field_name == "acquired_clause_text"
            else "0" * 64
        )
        return dataclasses.replace(relation, **{field_name: wrong_value})

    monkeypatch.setattr(
        process_pipeline,
        "build_finland_parser_denominator_receiving_relation",
        substitute_source_fact,
    )
    result = _run_process("2026/87", "2023/127").receiving[0]
    assert _codes(result) == (
        FinlandParserDenominatorReceivingDisagreementCode.SOURCE_ACQUISITION,
    )


def test_normalized_parser_offset_mismatch_is_typed_disagreement(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    original_parse = process_pipeline.parse_clause

    def shift_offset(text: str, **kwargs: Any) -> object:
        result = original_parse(text, **kwargs)
        evidence = result.parser_evidence
        assert type(evidence) is ClauseParserEvidenceTape
        assert evidence.parser_tokens
        changed = list(evidence.parser_tokens)
        changed[0] = dataclasses.replace(
            changed[0],
            char_end=len(evidence.parser_text) + 1,
        )
        result.parser_evidence = dataclasses.replace(
            evidence,
            parser_tokens=changed,
        )
        return result

    monkeypatch.setattr(process_pipeline, "parse_clause", shift_offset)
    result = _run_process("2026/87", "2023/127").receiving[0]
    assert _codes(result) == (
        FinlandParserDenominatorReceivingDisagreementCode.PARSE_BINDING,
    )


@pytest.mark.parametrize(
    ("field_name", "wrong_value"),
    (
        ("affecting_work_id", "2026/999"),
        ("affected_work_id", "2023/999"),
    ),
)
def test_same_clause_with_substituted_work_binding_fails(
    field_name: str,
    wrong_value: str,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    original_build = (
        process_pipeline.build_finland_parser_denominator_receiving_relation
    )

    def substitute_work(**kwargs: Any) -> object:
        kwargs[field_name] = wrong_value
        return original_build(**kwargs)

    monkeypatch.setattr(
        process_pipeline,
        "build_finland_parser_denominator_receiving_relation",
        substitute_work,
    )
    result = _run_process("2026/87", "2023/127").receiving[0]
    assert _codes(result) == (
        FinlandParserDenominatorReceivingDisagreementCode.WORK_PAIR,
    )


def test_substituted_emitted_account_checker_result_is_detected(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    original_check = process_pipeline.check_source_expression_denominator

    def substitute_check(*args: Any, **kwargs: Any) -> object:
        agreement = original_check(*args, **kwargs)
        assert type(agreement) is SourceExpressionDenominatorAgreement
        return dataclasses.replace(
            agreement,
            account_root="sha256:" + "0" * 64,
        )

    monkeypatch.setattr(
        process_pipeline,
        "check_source_expression_denominator",
        substitute_check,
    )
    result = _run_process("2026/87", "2023/127").receiving[0]
    assert _codes(result) == (
        FinlandParserDenominatorReceivingDisagreementCode.ACCOUNT_CHECK,
    )


def test_receiving_capture_requires_an_exact_list() -> None:
    corpus = get_corpus()
    parent_xml = corpus.read_source("2023/127")
    assert parent_xml is not None
    context = StatuteContext.from_xml(parent_xml, _fi_label_postprocessor)
    process_call = resolve_process_amendment_call(
        ProcessAmendmentRequest(
            amendment_id="2026/87",
            state=ReplayState(ir=copy.deepcopy(context.base_ir)),
            ctx=context,
            parent_id="2023/127",
            corpus=corpus,
        )
    )
    with pytest.raises(TypeError, match="must be exactly list"):
        process_pipeline.process_muutoslaki_resolved(
            process_call,
            parser_denominator_receiving_results_out=(),  # ty: ignore[invalid-argument-type]
        )


def test_receiving_capture_rejects_source_formula_sink_alias() -> None:
    corpus = get_corpus()
    parent_xml = corpus.read_source("2023/127")
    assert parent_xml is not None
    context = StatuteContext.from_xml(parent_xml, _fi_label_postprocessor)
    formula_results: list[FinlandSourceFormulaOccurrenceResult] = []
    process_call = resolve_process_amendment_call(
        ProcessAmendmentRequest(
            amendment_id="2026/87",
            state=ReplayState(ir=copy.deepcopy(context.base_ir)),
            ctx=context,
            parent_id="2023/127",
            corpus=corpus,
            source_formula_occurrence_request=_formula_request(
                "2026/87",
                "2023/127",
            ),
        ),
        ProcessAmendmentSinks(
            source_formula_occurrence_results_out=formula_results,
        ),
    )
    before = tuple(formula_results)
    with pytest.raises(ValueError, match="RECEIVING_SINK_ALIAS"):
        process_pipeline.process_muutoslaki_resolved(
            process_call,
            parser_denominator_receiving_results_out=formula_results,  # ty: ignore[invalid-argument-type]
        )
    assert tuple(formula_results) == before
