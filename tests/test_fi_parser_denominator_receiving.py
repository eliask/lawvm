"""Maintained-process tests for parser-denominator source/work receiving."""

import copy
import dataclasses
from dataclasses import dataclass
import hashlib
from typing import Any

import pytest

from lawvm.core.compile_result import StrictProfile, strict_fail_reasons_from_finding_ledger
from lawvm.core.ir import LegalOperation
from lawvm.core.phase_result import Finding, PhaseResult
from lawvm.core.temporal import TemporalEvent, TemporalScope
from lawvm.finland.process_result_builder import FinlandProcessPhaseResult
from lawvm.core.source_read_result import SourceReadProduced
from lawvm.core.source_witness import DigestWitness, SourceWitness
from lawvm.core.stage_result import StageResult
from lawvm.finland import process_acquisition, process_pipeline
from lawvm.finland.apply_events import ApplyMutationEvent
from lawvm.finland.corpus import get_corpus
from lawvm.finland.frontend_compile import (
    FI_ORIGINAL_OPERATION_CAPTURE_DENOMINATOR_HASH_UNBOUND,
    FiOriginalOperationCaptureDenominatorHashUnbound,
    FiOriginalOperationCaptureRefusalCustody,
    _capture_legal_operation_product,
)
from lawvm.finland.helpers import _fi_label_postprocessor
from lawvm.finland.johtolause.api import (
    ClauseParserEvidenceTape,
    parse_clause,
)
from lawvm.finland.johtolause.source_expression_denominator import (
    SourceExpressionDenominatorAbsence,
    SourceExpressionDenominatorAccount,
)
from lawvm.finland.process_acquisition import ProcessAcquisitionResult
from lawvm.finland.johtolause.source_expression_denominator_check import (
    SourceExpressionDenominatorAgreement,
    SourceExpressionDenominatorDisagreement,
)
from lawvm.finland.metadata import (
    FinlandOperativeClauseSelection,
    FinlandOperativeClauseSelectionStatus,
)
from lawvm.finland.ops import FailedOp, ResolvedOp
from lawvm.finland.parser_denominator_receiving import (
    FinlandParserDenominatorAccountCheckUnavailable,
    FinlandParserDenominatorParseFacts,
    FinlandParserDenominatorSelectionDisposition,
    FinlandParserDenominatorSelectionUnavailable,
    retain_finland_parser_denominator_emitted_account_check,
    snapshot_finland_parser_denominator_parse_result,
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


_ACTIONABLE_COMMENCEMENT_JOHTO = (
    "muutetaan 1 §. Tämä laki tulee voimaan 1 päivänä tammikuuta 2026."
)


def _install_foreign_account_parse(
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

    monkeypatch.setattr(process_pipeline, "parse_clause", substitute_account)


def _install_actionable_commencement_johto(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Use the Astra REWORK3 empty-op commencement probe johto shape."""
    from lawvm.finland.process_acquisition import ProcessAcquisitionContext

    original_acquire = ProcessAcquisitionContext.acquire

    def acquire_with_commencement(
        self: ProcessAcquisitionContext,
    ) -> ProcessAcquisitionResult:
        acquired = original_acquire(self)
        return dataclasses.replace(
            acquired,
            johto=_ACTIONABLE_COMMENCEMENT_JOHTO,
        )

    monkeypatch.setattr(
        ProcessAcquisitionContext,
        "acquire",
        acquire_with_commencement,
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
    prior_temporal_events: tuple[TemporalEvent, ...] = (),
    history_ops: list[LegalOperation] | None = None,
    history_temporal_events: list[TemporalEvent] | None = None,
    strict_profile: StrictProfile | None = None,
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
    legal_operations = [] if history_ops is None else history_ops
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
        temporal_events_out=history_temporal_events,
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
            prior_temporal_events=prior_temporal_events,
            strict_profile=strict_profile,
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


def _assert_capture_refusal_result(
    run: _ProcessRun,
    *,
    expect_receiving_rows: int | None = 1,
) -> FiOriginalOperationCaptureRefusalCustody:
    result = run.surface.result
    assert type(result) is FinlandProcessPhaseResult
    assert len(result.original_operation_capture_refusal_accounts) == 1
    custody = result.original_operation_capture_refusal_accounts[0]
    assert type(custody) is FiOriginalOperationCaptureRefusalCustody
    assert type(custody.parse_result.source_expression_denominator) is (
        SourceExpressionDenominatorAccount
    )
    assert custody.capture_finding.kind == (
        FI_ORIGINAL_OPERATION_CAPTURE_DENOMINATOR_HASH_UNBOUND
    )
    assert any(
        finding.kind == FI_ORIGINAL_OPERATION_CAPTURE_DENOMINATOR_HASH_UNBOUND
        for finding in result.findings()
    )
    assert type(custody.receiving_result) is (
        FinlandParserDenominatorReceivingDisagreement
    )
    assert FinlandParserDenominatorReceivingDisagreementCode.ACCOUNT_CHECK in (
        finding.code for finding in custody.receiving_result.findings
    )
    if expect_receiving_rows is not None:
        assert len(run.receiving) == expect_receiving_rows
        if expect_receiving_rows:
            assert FinlandParserDenominatorReceivingDisagreementCode.ACCOUNT_CHECK in (
                _codes(run.receiving[0])
            )
    return custody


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


def test_parse_snapshot_preserves_input_at_the_previous_text_boundary() -> None:
    prefix = "muutetaan"
    suffix = "3 §"
    text = prefix + " " * (100_000 - len(prefix) - len(suffix)) + suffix
    assert len(text) == 100_000
    parsed = parse_clause(text)
    facts = snapshot_finland_parser_denominator_parse_result(parsed)
    assert type(facts) is FinlandParserDenominatorParseFacts
    assert facts.parser_input_text == text
    assert facts.normalized_parser_text == "muutetaan 3 §"


def test_long_parser_input_preserves_ordinary_process_and_total_receiving(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    corpus = get_corpus()
    original_read = corpus.read_source_staged
    original_bytes = corpus.read_source("2026/87")
    assert original_bytes is not None
    changed_bytes = original_bytes.replace(
        b"muutetaan",
        b"muutetaan" + b" " * 100_001,
        1,
    )
    assert changed_bytes != original_bytes

    def read_with_long_parser_input(source_id: str):
        staged = original_read(source_id)
        if source_id != "2026/87":
            return staged
        assert type(staged.value) is SourceReadProduced
        assert len(staged.evidence.witnesses) == 1
        witness = staged.evidence.witnesses[0]
        assert type(witness) is SourceWitness
        assert type(witness.digest) is DigestWitness
        changed_witness = dataclasses.replace(
            witness,
            digest=dataclasses.replace(
                witness.digest,
                digest=hashlib.sha256(changed_bytes).hexdigest(),
            ),
        )
        return dataclasses.replace(
            staged,
            value=SourceReadProduced(data=changed_bytes),
            account=dataclasses.replace(
                staged.account,
                evidence=dataclasses.replace(
                    staged.evidence,
                    witnesses=(changed_witness,),
                ),
            ),
        )

    monkeypatch.setattr(
        corpus,
        "read_source_staged",
        read_with_long_parser_input,
    )
    run = _run_process("2026/87", "2023/127")
    assert type(run.surface.result) is FinlandProcessPhaseResult
    assert len(run.receiving) == 1
    joined = run.receiving[0]
    assert type(joined) is FinlandParserDenominatorReceivingAgreement
    assert (
        joined.selection_disposition
        is FinlandParserDenominatorSelectionDisposition.SELECTED
    )
    parse_facts = joined.relation.parse_facts
    assert type(parse_facts) is FinlandParserDenominatorParseFacts
    assert len(parse_facts.parser_input_text) == 100_128
    assert (
        parse_facts.parser_input_text
        == joined.relation.acquired_clause_text
    )
    assert len(parse_facts.normalized_parser_text) < 100_000
    assert parse_facts.normalized_parser_text.startswith("muutetaan ")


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
        assert (
            joined.relation.selection.detail
            == "synthetic selector boundary failure"
        )
    assert request_free.formula_results == ()
    assert len(requested.formula_results) == 1
    assert (
        "synthetic selector boundary failure"
        in requested.formula_results[0].account.detail
    )


class _StatefulSelectorError(RuntimeError):
    def __init__(self) -> None:
        super().__init__()
        self.format_count = 0

    def __str__(self) -> str:
        self.format_count += 1
        return f"selector error {self.format_count}"


def test_selector_failure_is_formatted_once_for_both_observers(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    error = _StatefulSelectorError()

    def fail_selector(_raw: bytes) -> FinlandOperativeClauseSelection:
        raise error

    monkeypatch.setattr(
        process_acquisition,
        "get_johtolause_source_selection",
        fail_selector,
    )
    run = _run_process(
        "2026/87",
        "2023/127",
        request_present=True,
    )
    joined = run.receiving[0]
    assert type(joined) is FinlandParserDenominatorReceivingAgreement
    selection = joined.relation.selection
    assert type(selection) is FinlandParserDenominatorSelectionUnavailable
    assert error.format_count == 1
    assert selection.detail == "selector error 1"
    assert run.formula_results[0].account.detail == (
        "FI_SOURCE_FORMULA_SELECTOR_FAILURE: "
        "_StatefulSelectorError: selector error 1"
    )


class _HostileSelectorFormattingError(RuntimeError):
    def __str__(self) -> str:
        raise ValueError("hostile selector formatting")


def test_hostile_selector_formatting_preserves_both_typed_observers(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def fail_selector(_raw: bytes) -> FinlandOperativeClauseSelection:
        raise _HostileSelectorFormattingError()

    monkeypatch.setattr(
        process_acquisition,
        "get_johtolause_source_selection",
        fail_selector,
    )
    run = _run_process(
        "2026/87",
        "2023/127",
        request_present=True,
    )
    joined = run.receiving[0]
    assert type(joined) is FinlandParserDenominatorReceivingAgreement
    selection = joined.relation.selection
    assert type(selection) is FinlandParserDenominatorSelectionUnavailable
    assert selection.detail == "<no exception message>"
    assert run.formula_results[0].account.detail == (
        "FI_SOURCE_FORMULA_SELECTOR_FAILURE: "
        "_HostileSelectorFormattingError: <no exception message>"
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
    _install_foreign_account_parse(monkeypatch)
    run = _run_process("2026/87", "2023/127")
    custody = _assert_capture_refusal_result(run)
    assert len(custody.operations) >= 1
    assert run.surface.result.temporal_events == ()
    assert run.surface.result.effect_lifecycle_events == ()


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


@pytest.mark.parametrize(
    ("replacement", "expected_disposition"),
    (
        (
            None,
            FinlandParserDenominatorAccountCheckUnavailable
            .EMITTED_RESULT_MISSING,
        ),
        (
            True,
            FinlandParserDenominatorAccountCheckUnavailable
            .EMITTED_RESULT_SCALAR,
        ),
    ),
)
def test_missing_or_scalar_emitted_check_uses_typed_receiving_failure(
    replacement: object,
    expected_disposition: FinlandParserDenominatorAccountCheckUnavailable,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def substitute_check(*_args: Any, **_kwargs: Any) -> object:
        return replacement

    monkeypatch.setattr(
        process_pipeline,
        "check_source_expression_denominator",
        substitute_check,
    )
    run = _run_process("2026/87", "2023/127")
    # Hash remains bound: capture must succeed (no original-operation refusal).
    # Tip-bank surface equality vs honest baseline remains tip debt; this land
    # pins the capture/refusal distinction only.
    assert type(run.surface.result) is FinlandProcessPhaseResult
    assert run.surface.result.original_operation_capture_refusal_accounts == ()
    assert not any(
        finding.kind == FI_ORIGINAL_OPERATION_CAPTURE_DENOMINATOR_HASH_UNBOUND
        for finding in run.surface.result.findings()
    )
    assert len(run.receiving) == 1
    result = run.receiving[0]
    assert _codes(result) == (
        FinlandParserDenominatorReceivingDisagreementCode.ACCOUNT_CHECK,
    )
    assert type(result) is FinlandParserDenominatorReceivingDisagreement
    assert result.relation is not None
    assert result.relation.emitted_account_check is expected_disposition


def test_typed_emitted_check_disagreement_remains_in_receiving_channel(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    original_check = process_pipeline.check_source_expression_denominator
    emitted: list[SourceExpressionDenominatorDisagreement] = []

    def substitute_check(
        account: SourceExpressionDenominatorAccount,
        *,
        parser_input_text: str,
    ) -> SourceExpressionDenominatorDisagreement:
        result = original_check(
            account,
            parser_input_text=parser_input_text + " mismatch",
        )
        assert type(result) is SourceExpressionDenominatorDisagreement
        emitted.append(result)
        return result

    monkeypatch.setattr(
        process_pipeline,
        "check_source_expression_denominator",
        substitute_check,
    )
    run = _run_process("2026/87", "2023/127")
    assert type(run.surface.result) is FinlandProcessPhaseResult
    assert run.surface.result.original_operation_capture_refusal_accounts == ()
    assert not any(
        finding.kind == FI_ORIGINAL_OPERATION_CAPTURE_DENOMINATOR_HASH_UNBOUND
        for finding in run.surface.result.findings()
    )
    result = run.receiving[0]
    assert _codes(result) == (
        FinlandParserDenominatorReceivingDisagreementCode.ACCOUNT_CHECK,
    )
    assert type(result) is FinlandParserDenominatorReceivingDisagreement
    assert result.relation is not None
    assert result.relation.emitted_account_check is emitted[0]


def test_emitted_check_postcondition_rejects_non_scalar_objects() -> None:
    with pytest.raises(
        TypeError,
        match="unsupported non-scalar result",
    ):
        retain_finland_parser_denominator_emitted_account_check(
            object(),  # ty: ignore[invalid-argument-type]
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


def test_wrong_received_account_hash_refusal_without_receiving_sink(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _install_foreign_account_parse(monkeypatch)
    run = _run_process(
        "2026/87",
        "2023/127",
        receiving_sink_present=False,
    )
    custody = _assert_capture_refusal_result(run, expect_receiving_rows=0)
    assert len(custody.operations) >= 1
    assert type(custody.receiving_result) is (
        FinlandParserDenominatorReceivingDisagreement
    )


def test_capture_denominator_hash_unbound_finding_is_constructible() -> None:
    finding = Finding(
        kind=FI_ORIGINAL_OPERATION_CAPTURE_DENOMINATOR_HASH_UNBOUND,
        role="obligation",
        stage="original_operation_capture",
        source_statute="2026/87",
        blocking=True,
        detail={
            "capture_code": FI_ORIGINAL_OPERATION_CAPTURE_DENOMINATOR_HASH_UNBOUND,
            "parser_input_hash": "0" * 64,
            "account_source_hash": "1" * 64,
            "account_root": "sha256:" + "2" * 64,
            "clause_text": "muutetaan 1 §",
            "corrective_action": "restore bound Account",
            "operation_count": 0,
            "lowering_diagnostic_count": 0,
            "strict_disposition": "block",
        },
    )
    assert finding.kind == FI_ORIGINAL_OPERATION_CAPTURE_DENOMINATOR_HASH_UNBOUND
    with pytest.raises(ValueError):
        Finding(
            kind=FI_ORIGINAL_OPERATION_CAPTURE_DENOMINATOR_HASH_UNBOUND,
            role="violation",
            stage="original_operation_capture",
            source_statute="2026/87",
            blocking=True,
            detail={},
        )


def test_direct_capture_unbound_account_stays_loud() -> None:
    parse_result = parse_clause("muutetaan 1 §")
    foreign = parse_clause("muutetaan 1 § muu")
    foreign_account = foreign.source_expression_denominator
    assert type(foreign_account) is SourceExpressionDenominatorAccount
    parse_result.source_expression_denominator = foreign_account
    with pytest.raises(FiOriginalOperationCaptureDenominatorHashUnbound) as raised:
        _capture_legal_operation_product(
            parse_result=parse_result,
            operations=(),
            lowering_diagnostics=(),
        )
    assert raised.value.account_source_hash == foreign_account.source_hash


def test_absence_denominator_capture_remains_distinct_from_unbound_account() -> None:
    parse_result = parse_clause("muutetaan 1 §")
    parse_result.source_expression_denominator = (
        SourceExpressionDenominatorAbsence.RESULT_NOT_FROM_MAINTAINED_PARSE
    )
    product = _capture_legal_operation_product(
        parse_result=parse_result,
        operations=(),
        lowering_diagnostics=(),
    )
    assert product.denominator_source_hash is None
    assert product.denominator_account_root is None


def test_capture_mismatch_with_receiving_agreement_stays_loud(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # Receiving remains Agreement on the honest parse; capture alone raises
    # the typed unbound refusal. Process must not divert into custody.
    from lawvm.finland import frontend_compile

    def raise_unbound(**kwargs: Any) -> object:
        parse_result = kwargs["parse_result"]
        parser_input_hash = hashlib.sha256(
            parse_result.parser_input_text.encode("utf-8")
        ).hexdigest()
        raise FiOriginalOperationCaptureDenominatorHashUnbound(
            parser_input_hash=parser_input_hash,
            account_source_hash="f" * 64,
            account_root="sha256:" + "e" * 64,
            clause_text=parse_result.parser_input_text[:400],
            corrective_action="restore bound Account",
            operations=kwargs["operations"],
            lowering_diagnostics=kwargs["lowering_diagnostics"],
        )

    monkeypatch.setattr(
        frontend_compile,
        "_capture_legal_operation_product",
        raise_unbound,
    )
    with pytest.raises(FiOriginalOperationCaptureDenominatorHashUnbound):
        _run_process("2026/87", "2023/127")


def test_refusal_under_strict_profile_surfaces_capture_code(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _install_foreign_account_parse(monkeypatch)
    run = _run_process(
        "2026/87",
        "2023/127",
        strict_profile=StrictProfile(name="strict"),
    )
    custody = _assert_capture_refusal_result(run)
    reasons = strict_fail_reasons_from_finding_ledger(
        StrictProfile(name="strict"),
        compiled_ops=(),
        canonical_ops=(),
        failures=(),
        findings=run.surface.result.findings(),
    )
    assert FI_ORIGINAL_OPERATION_CAPTURE_DENOMINATOR_HASH_UNBOUND in reasons
    assert custody.capture_finding.blocking is True


def test_empty_op_compile_temporal_events_parked_on_refusal_custody(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _install_foreign_account_parse(monkeypatch)
    _install_actionable_commencement_johto(monkeypatch)
    run = _run_process("2026/87", "2023/127")
    custody = _assert_capture_refusal_result(run)
    assert len(custody.refused_compile_temporal_events) >= 1
    assert all(
        event.kind == "commence"
        for event in custody.refused_compile_temporal_events
    )
    # Refused compile events must not enter the executable amendment stream.
    assert run.surface.result.temporal_events == ()
    assert run.surface.result.effect_lifecycle_events == ()


def test_refusal_preserves_prior_temporal_history(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    prior = TemporalEvent(
        event_id="prior-commence",
        kind="commence",
        scope=TemporalScope(target_statute="2023/127"),
        effective="2020-01-01",
        group_id="finland-johto:prior",
    )
    history_events = [prior]
    prior_ops: list[LegalOperation] = []
    before_events = tuple(history_events)
    before_ops = tuple(prior_ops)
    _install_foreign_account_parse(monkeypatch)
    run = _run_process(
        "2026/87",
        "2023/127",
        prior_temporal_events=(prior,),
        history_ops=prior_ops,
        history_temporal_events=history_events,
    )
    _assert_capture_refusal_result(run)
    assert tuple(history_events) == before_events
    assert tuple(prior_ops) == before_ops
    assert history_events[0] is prior


def test_refusal_does_not_append_law_level_patches(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _install_foreign_account_parse(monkeypatch)
    _install_actionable_commencement_johto(monkeypatch)
    history_events: list[TemporalEvent] = []
    run = _run_process(
        "2026/87",
        "2023/127",
        history_temporal_events=history_events,
    )
    _assert_capture_refusal_result(run)
    # Temporal postprocess is bypassed: no new historical temporal rows.
    assert history_events == []


def test_other_account_check_hostiles_still_bind_matching_hash(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # Hash-bound Account with substituted emitted checker still captures;
    # do not divert into original-operation capture refusal.
    baseline = _run_process("2026/87", "2023/127")
    assert type(baseline.surface.result) is FinlandProcessPhaseResult
    assert baseline.surface.result.original_operation_capture_refusal_accounts == ()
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
    run = _run_process("2026/87", "2023/127")
    assert type(run.surface.result) is FinlandProcessPhaseResult
    assert run.surface.result.original_operation_capture_refusal_accounts == ()
    assert FinlandParserDenominatorReceivingDisagreementCode.ACCOUNT_CHECK in (
        _codes(run.receiving[0])
    )
