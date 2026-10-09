"""Totality and maintained-route tests for request-free FI eligibility."""

import contextlib
import copy
import dataclasses
import os
from pathlib import Path
import subprocess
import sys
from typing import Any

import pytest

from lawvm.core.phase_result import PhaseResult
from lawvm.finland import process_pipeline
from lawvm.finland.corpus import get_corpus
from lawvm.finland.helpers import _fi_label_postprocessor
from lawvm.finland.johtolause.api import parse_clause
from lawvm.finland.johtolause.source_expression_denominator import (
    MAX_RETAINED_ACTIONS,
    MAX_RETAINED_EXPRESSIONS,
    SourceExpressionDenominatorAccount,
    SourceExpressionDenominatorRecorder,
    SourceExpressionOverflowCategory,
    SourceExpressionResidualKind,
)
from lawvm.finland.johtolause.source_expression_population import (
    SourceExpressionForm,
    SourceExpressionNumber,
    SourceExpressionScope,
    SourceExpressionScopeKind,
    SourceExpressionSectionDraft,
    SourceExpressionPopulationStatus,
    validate_source_expression_population,
)
from lawvm.finland.parser_denominator_eligibility import (
    EligibleExactWholeSectionReplace,
    ExactWholeSectionReplaceEligibilityContradicted,
    ExactWholeSectionReplaceEligibilityInvalid,
    ExactWholeSectionReplaceEligibilityUnavailable,
    FinlandEligibilityUnitKind,
    FinlandExactWholeSectionReplaceContradictionReason,
    FinlandExactWholeSectionReplaceEligibilityAccount,
    FinlandExactWholeSectionReplaceInvalidReason,
    FinlandExactWholeSectionReplaceUnavailableReason,
    OutsideExactWholeSectionReplaceFamily,
    classify_finland_parser_denominator_eligibility,
)
from lawvm.finland.parser_denominator_eligibility_check import (
    FinlandParserDenominatorEligibilityAgreement,
    FinlandParserDenominatorEligibilityDisagreement,
    FinlandParserDenominatorEligibilityDisagreementCode,
    FinlandParserDenominatorEligibilityFinding,
    FinlandParserDenominatorEligibilityObserver,
    FinlandParserDenominatorEligibilityResult,
    check_finland_parser_denominator_eligibility,
)
from lawvm.finland.parser_denominator_receiving import (
    FinlandParserDenominatorSelectionDisposition,
)
from lawvm.finland.parser_denominator_receiving_check import (
    FinlandParserDenominatorReceivingAgreement,
    FinlandParserDenominatorReceivingDisagreement,
    FinlandParserDenominatorReceivingDisagreementCode,
    FinlandParserDenominatorReceivingFinding,
)
from lawvm.finland.process_call import resolve_process_amendment_call
from lawvm.finland.process_request import ProcessAmendmentRequest
from lawvm.finland.process_result_builder import ProcessAmendmentSinks
from lawvm.finland.source_formula_carriage import (
    FinlandSourceFormulaOccurrenceRequest,
    FinlandSourceFormulaOccurrenceResult,
)
from lawvm.finland.source_verb import SourceVerb
from lawvm.finland.statute import ReplayState, StatuteContext
from tests.fixtures.fi_curated_cases import CURATED_CASES


_RELATION_ROOT = "sha256:" + "1" * 64
_UNSPECIFIED = SourceExpressionScope(SourceExpressionScopeKind.UNSPECIFIED)
_TERMINAL_TYPES = {
    EligibleExactWholeSectionReplace,
    OutsideExactWholeSectionReplaceFamily,
    ExactWholeSectionReplaceEligibilityUnavailable,
    ExactWholeSectionReplaceEligibilityContradicted,
    ExactWholeSectionReplaceEligibilityInvalid,
}


def _account(text: str) -> SourceExpressionDenominatorAccount:
    result = parse_clause(text)
    account = result.source_expression_denominator
    assert type(account) is SourceExpressionDenominatorAccount
    return account


def _classify(
    account: SourceExpressionDenominatorAccount,
    *,
    selection: FinlandParserDenominatorSelectionDisposition = (
        FinlandParserDenominatorSelectionDisposition.SELECTED
    ),
    affecting_work_id: str = "test-affecting/1",
    affected_work_id: str = "test-affected/1",
) -> FinlandExactWholeSectionReplaceEligibilityAccount:
    return classify_finland_parser_denominator_eligibility(
        account,
        receiving_relation_root=_RELATION_ROOT,
        selection_disposition=selection,
        affecting_work_id=affecting_work_id,
        affected_work_id=affected_work_id,
    )


def _draft(
    span: tuple[int, int],
    *labels: str,
    conjunction: bool = False,
) -> SourceExpressionSectionDraft:
    return SourceExpressionSectionDraft(
        form=SourceExpressionForm.SUFFIX,
        span=span,
        witness_rule_id="fi.section_ref",
        numbers=tuple(SourceExpressionNumber(label) for label in labels),
        numeric_intervals=(),
        chapter_scope=_UNSPECIFIED,
        part_scope=_UNSPECIFIED,
        subreferences=(),
        renumber_targets=(),
        renumber_backref_subreferences=(),
        renumber_base_span_end=None,
        last_separator_is_conjunction=conjunction,
    )


def test_closed_five_way_species_are_disjoint_and_each_has_a_witness() -> None:
    exact = _classify(
        _account("muutetaan asetuksen (127/2023) 3 ja 4 § seuraavasti:")
    ).terminals[0]
    outside = _classify(_account("kumotaan 5 §")).terminals[0]
    unavailable = _classify(_account("muutetaan otsikko")).terminals[0]
    contradicted = _classify(_account("muutetaan 3 ja 3 §")).terminals[0]

    malformed_account = _account("muutetaan 3 §")
    malformed_unit = malformed_account.expressions[0]
    object.__setattr__(malformed_unit, "action", "muuttaa")
    invalid = _classify(malformed_account).terminals[0]

    terminals = (exact, outside, unavailable, contradicted, invalid)
    assert {type(terminal) for terminal in terminals} == _TERMINAL_TYPES
    assert len({type(terminal) for terminal in terminals}) == len(terminals)
    assert all(terminal.unit_count == 1 for terminal in terminals)
    assert (
        type(contradicted)
        is ExactWholeSectionReplaceEligibilityContradicted
    )
    assert contradicted.reason is (
        FinlandExactWholeSectionReplaceContradictionReason
        .DUPLICATE_MEMBER_LABEL
    )
    assert type(invalid) is ExactWholeSectionReplaceEligibilityInvalid
    assert invalid.reason is (
        FinlandExactWholeSectionReplaceInvalidReason.EXPRESSION_FACTS
    )


def test_every_denominator_unit_including_multiplicity_and_overflow_is_owned() -> None:
    recorder = SourceExpressionDenominatorRecorder(
        source_hash="2" * 64,
        parser_token_count=1000,
    )
    for index in range(MAX_RETAINED_ACTIONS + 1):
        recorder.record_verb_group(SourceVerb.MUUTTAA)
    for index in range(MAX_RETAINED_EXPRESSIONS + 1):
        recorder.record_expression(
            _draft((index, index + 1), str(index + 1)),
            action=SourceVerb.MUUTTAA,
        )
    for _ in range(3):
        recorder.record_residual(
            SourceExpressionResidualKind.NO_EXPRESSION,
            "synthetic empty target group",
            action=SourceVerb.MUUTTAA,
            span=(100, 101),
        )
    denominator = recorder.finish(
        parser_lane="grammar_owned",
        parse_error=None,
        residual_kinds=(),
    )
    eligibility = _classify(denominator)

    assert denominator.expression_count == MAX_RETAINED_EXPRESSIONS + 1
    assert denominator.residual_count == 3
    assert eligibility.denominator_unit_count == denominator.unit_count
    assert sum(terminal.unit_count for terminal in eligibility.terminals) == (
        denominator.unit_count
    )
    assert eligibility.eligible_count == MAX_RETAINED_EXPRESSIONS
    assert eligibility.unavailable_count == 4
    assert (
        eligibility.eligible_count
        + eligibility.outside_count
        + eligibility.unavailable_count
        + eligibility.contradicted_count
        + eligibility.invalid_count
        == denominator.unit_count
    )
    overflow_terminals = tuple(
        terminal
        for terminal in eligibility.terminals
        if terminal.unit_kind
        in {
            FinlandEligibilityUnitKind.EXPRESSION_OVERFLOW,
            FinlandEligibilityUnitKind.RESIDUAL_OVERFLOW,
        }
    )
    assert len(overflow_terminals) == 1
    assert type(overflow_terminals[0]) is (
        ExactWholeSectionReplaceEligibilityUnavailable
    )
    assert overflow_terminals[0].reason is (
        FinlandExactWholeSectionReplaceUnavailableReason.EXPRESSION_OVERFLOW
    )
    assert overflow_terminals[0].unit_count == 1
    assert len(eligibility.source_action_overflows) == 1
    assert eligibility.source_action_overflows[0].category is (
        SourceExpressionOverflowCategory.ACTIONS
    )
    assert eligibility.source_action_overflows[0].omitted_count == 1


def test_eligible_subject_binds_actual_work_pair_and_exact_derived_profile() -> None:
    denominator = _account("muutetaan 11 a ja 12 §")
    eligibility = _classify(
        denominator,
        affecting_work_id="synthetic-affecting/77",
        affected_work_id="synthetic-affected/88",
    )
    (terminal,) = eligibility.terminals
    assert type(terminal) is EligibleExactWholeSectionReplace
    subject = terminal.subject
    assert subject.affecting_work_id == "synthetic-affecting/77"
    assert subject.affected_work_id == "synthetic-affected/88"
    assert subject.parser_input_source_hash == denominator.source_hash
    assert subject.denominator_account_root == denominator.account_root
    assert subject.receiving_relation_root == _RELATION_ROOT
    assert subject.expression_unit_root == terminal.source_unit_root
    assert subject.profile.target_labels == ("11a", "12")
    assert subject.profile.action is SourceVerb.MUUTTAA
    assert subject.profile.form is SourceExpressionForm.SUFFIX
    assert subject.profile.last_separator_is_conjunction is True
    assert type(subject).authorizes_mutation is False
    assert type(subject).replay_authorized is False


@pytest.mark.parametrize("work_id", (" retained work id ", "w" * 401))
def test_received_work_ids_remain_values_without_narrower_eligibility_rules(
    work_id: str,
) -> None:
    denominator = _account("muutetaan 3 ja 4 §")
    eligibility = _classify(
        denominator,
        affecting_work_id=work_id,
        affected_work_id=work_id,
    )
    checked = check_finland_parser_denominator_eligibility(
        eligibility,
        denominator=denominator,
        receiving_relation_root=_RELATION_ROOT,
        selection_disposition=(
            FinlandParserDenominatorSelectionDisposition.SELECTED
        ),
        affecting_work_id=work_id,
        affected_work_id=work_id,
    )
    assert type(checked) is FinlandParserDenominatorEligibilityAgreement
    (terminal,) = eligibility.terminals
    assert type(terminal) is EligibleExactWholeSectionReplace
    assert terminal.subject.affecting_work_id == work_id
    assert terminal.subject.affected_work_id == work_id


@pytest.mark.parametrize(
    ("selection", "reason"),
    (
        (
            FinlandParserDenominatorSelectionDisposition.WITHHELD,
            FinlandExactWholeSectionReplaceUnavailableReason
            .SELECTION_WITHHELD,
        ),
        (
            FinlandParserDenominatorSelectionDisposition.UNAVAILABLE,
            FinlandExactWholeSectionReplaceUnavailableReason
            .SELECTION_UNAVAILABLE,
        ),
    ),
)
def test_nonpositive_source_selection_cannot_create_a_subject(
    selection: FinlandParserDenominatorSelectionDisposition,
    reason: FinlandExactWholeSectionReplaceUnavailableReason,
) -> None:
    eligibility = _classify(
        _account("muutetaan 3 §"),
        selection=selection,
    )
    (terminal,) = eligibility.terminals
    assert type(terminal) is ExactWholeSectionReplaceEligibilityUnavailable
    assert terminal.reason is reason
    assert eligibility.subject_count == 0


def test_only_outside_family_declares_ordinary_route_freedom() -> None:
    unavailable = _classify(_account("muutetaan otsikko")).terminals[0]
    contradicted = _classify(_account("muutetaan 3 ja 3 §")).terminals[0]
    invalid_account = _account("muutetaan 3 §")
    object.__setattr__(invalid_account.expressions[0], "action", object())
    invalid = _classify(invalid_account).terminals[0]
    outside = _classify(_account("kumotaan 3 §")).terminals[0]

    assert type(unavailable) is ExactWholeSectionReplaceEligibilityUnavailable
    assert (
        type(contradicted)
        is ExactWholeSectionReplaceEligibilityContradicted
    )
    assert type(invalid) is ExactWholeSectionReplaceEligibilityInvalid
    assert type(outside) is OutsideExactWholeSectionReplaceFamily
    assert type(unavailable).legacy_fallback_allowed is False
    assert type(contradicted).legacy_fallback_allowed is False
    assert type(invalid).legacy_fallback_allowed is False
    assert type(outside).legacy_fallback_allowed is True


@pytest.mark.parametrize(
    "case",
    CURATED_CASES,
    ids=[str(case["name"]) for case in CURATED_CASES],
)
def test_every_curated_parser_denominator_is_total_and_independently_checked(
    case: dict[str, object],
) -> None:
    text = case["text"]
    assert type(text) is str
    denominator = _account(text)
    eligibility = _classify(denominator)
    checked = check_finland_parser_denominator_eligibility(
        eligibility,
        denominator=denominator,
        receiving_relation_root=_RELATION_ROOT,
        selection_disposition=(
            FinlandParserDenominatorSelectionDisposition.SELECTED
        ),
        affecting_work_id="test-affecting/1",
        affected_work_id="test-affected/1",
    )
    assert type(checked) is FinlandParserDenominatorEligibilityAgreement
    assert eligibility.denominator_unit_count == denominator.unit_count
    assert sum(
        terminal.unit_count for terminal in eligibility.terminals
    ) == denominator.unit_count


@dataclasses.dataclass(frozen=True, slots=True)
class _ProcessEligibilityRun:
    result: PhaseResult[ReplayState]
    eligibility: tuple[FinlandParserDenominatorEligibilityResult, ...]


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
    sink_present: bool = True,
    sinks_out: dict[str, list[Any]] | None = None,
) -> _ProcessEligibilityRun:
    corpus = get_corpus()
    parent_xml = corpus.read_source(parent_id)
    assert parent_xml is not None
    context = StatuteContext.from_xml(parent_xml, _fi_label_postprocessor)
    observer = FinlandParserDenominatorEligibilityObserver()
    formula_results: list[FinlandSourceFormulaOccurrenceResult] = []
    formula_request = (
        _formula_request(amendment_id, parent_id)
        if request_present
        else None
    )
    sink_arguments: dict[str, Any] = {
        "source_formula_occurrence_results_out": (
            formula_results if formula_request is not None else None
        ),
    }
    if sinks_out is not None:
        sink_arguments.update(sinks_out)
    process_call = resolve_process_amendment_call(
        ProcessAmendmentRequest(
            amendment_id=amendment_id,
            state=ReplayState(ir=copy.deepcopy(context.base_ir)),
            ctx=context,
            replay_mode="legal_pit",
            parent_id=parent_id,
            corpus=corpus,
            source_formula_occurrence_request=formula_request,
        ),
        ProcessAmendmentSinks(**sink_arguments),
    )
    result = process_pipeline.process_muutoslaki_resolved(
        process_call,
        parser_denominator_eligibility_observer=(
            observer if sink_present else None
        ),
    )
    return _ProcessEligibilityRun(
        result=result,
        eligibility=observer.observed,
    )


@pytest.mark.parametrize(
    ("amendment_id", "parent_id", "labels"),
    (
        ("2026/87", "2023/127", ("3", "4")),
        ("2026/100", "2024/716", ("1",)),
    ),
)
def test_real_request_free_process_derives_actual_source_subjects(
    amendment_id: str,
    parent_id: str,
    labels: tuple[str, ...],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    captured_parses: list[Any] = []
    captured_parse_kwargs: list[dict[str, Any]] = []
    real_parse_clause = process_pipeline.parse_clause

    def capture_parse(*args: Any, **kwargs: Any) -> Any:
        captured_parse_kwargs.append(dict(kwargs))
        result = real_parse_clause(*args, **kwargs)
        captured_parses.append(result)
        return result

    # Capture the maintained process parse(s) so the same parse-frame population
    # can join the unchanged eligibility subjects without a fabricated source.
    monkeypatch.setattr(process_pipeline, "parse_clause", capture_parse)
    run = _run_process(amendment_id, parent_id)
    assert len(run.eligibility) == 1
    checked = run.eligibility[0]
    assert type(checked) is FinlandParserDenominatorEligibilityAgreement
    assert checked.denominator_unit_count == 1
    assert checked.subject_count == 1
    (terminal,) = checked.account.terminals
    assert type(terminal) is EligibleExactWholeSectionReplace
    assert terminal.subject.affecting_work_id == amendment_id
    assert terminal.subject.affected_work_id == parent_id
    assert terminal.subject.profile.target_labels == labels
    assert len(captured_parses) == 1
    assert len(captured_parse_kwargs) == 1
    assert "source_expression_request" not in captured_parse_kwargs[0]
    (parse_result,) = captured_parses
    denominator = parse_result.source_expression_denominator
    assert type(denominator) is SourceExpressionDenominatorAccount
    assert denominator.account_root == terminal.subject.denominator_account_root
    assert denominator.source_hash == terminal.subject.parser_input_source_hash
    assert len(denominator.expressions) == 1
    (expression_unit,) = denominator.expressions
    assert expression_unit.root == terminal.subject.expression_unit_root
    population = parse_result.source_expression_population
    assert population is not None
    validate_source_expression_population(population)
    assert population.population_status is SourceExpressionPopulationStatus.SHAPE_MATCHED
    assert population.request.statute_id == amendment_id
    assert population.request.expected_labels == labels
    assert terminal.subject.profile.target_labels == population.request.expected_labels


def test_caller_request_presence_does_not_change_eligibility() -> None:
    # The ordinary result legitimately differs between request modes; that is
    # incumbent request-driven behavior this lane neither creates nor asserts
    # away.  What must not differ is the eligibility the classifier derives.
    request_free = _run_process("2026/87", "2023/127")
    requested = _run_process(
        "2026/87",
        "2023/127",
        request_present=True,
    )
    free_checked = request_free.eligibility[0]
    requested_checked = requested.eligibility[0]
    assert type(free_checked) is FinlandParserDenominatorEligibilityAgreement
    assert type(requested_checked) is FinlandParserDenominatorEligibilityAgreement
    assert free_checked.account_root == requested_checked.account_root
    assert free_checked.account.terminals == requested_checked.account.terminals


def test_observer_presence_changes_neither_eligibility_nor_ordinary_result(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    with_observer = _run_process("2026/87", "2023/127")
    observed_without_observer: list[
        FinlandParserDenominatorEligibilityResult
    ] = []
    original_check = (
        process_pipeline.check_finland_parser_denominator_eligibility
    )

    def observe(*args: Any, **kwargs: Any) -> object:
        result = original_check(*args, **kwargs)
        observed_without_observer.append(result)
        return result

    monkeypatch.setattr(
        process_pipeline,
        "check_finland_parser_denominator_eligibility",
        observe,
    )
    without_observer = _run_process(
        "2026/87",
        "2023/127",
        sink_present=False,
    )
    assert len(observed_without_observer) == 1
    observed = observed_without_observer[0]
    assert type(observed) is FinlandParserDenominatorEligibilityAgreement
    checked = with_observer.eligibility[0]
    assert type(checked) is FinlandParserDenominatorEligibilityAgreement
    assert checked.account_root == observed.account_root
    assert checked.account.terminals == observed.account.terminals
    assert with_observer.result == without_observer.result


def _sink_list_field_names() -> tuple[str, ...]:
    names: list[str] = []
    for field in dataclasses.fields(ProcessAmendmentSinks):
        # Every sink is declared as an optional list.  Assert the OUTER shape
        # rather than selecting fields by name or matching a substring, so
        # that a future `dict[str, list[...]] | None` sink fails here instead
        # of quietly dropping out of the population below.  The annotations
        # are strings and some name TYPE_CHECKING-only carriers, so they are
        # not resolved.
        annotation = " ".join(str(field.type).split())
        assert annotation.startswith("list["), field.name
        assert annotation.endswith("] | None"), field.name
        names.append(field.name)
    return tuple(names)


def _disagreement_of(
    agreement: FinlandParserDenominatorEligibilityAgreement,
) -> FinlandParserDenominatorEligibilityDisagreement:
    return FinlandParserDenominatorEligibilityDisagreement(
        account=agreement.account,
        findings=(
            FinlandParserDenominatorEligibilityFinding(
                code=(
                    FinlandParserDenominatorEligibilityDisagreementCode
                    .CONSERVATION
                ),
                path="eligibility.account",
                detail="synthetic distinct-species observation",
            ),
        ),
    )


_ELIGIBILITY_CARRIERS = (
    FinlandParserDenominatorEligibilityAgreement,
    FinlandParserDenominatorEligibilityDisagreement,
    FinlandParserDenominatorEligibilityObserver,
)


def test_observer_storage_handed_to_a_sink_receives_no_observation() -> None:
    # The observer retains an immutable sequence and rebinds it on record, so
    # a caller who reads its storage and passes it to an ordinary sink hands
    # over an inert snapshot.  This is the counterexample that a
    # wrapper-versus-list type argument does NOT rule out.
    corpus = get_corpus()
    parent_xml = corpus.read_source("2023/127")
    assert parent_xml is not None
    for sink_name in (
        "compiled_ops_out",
        "lo_ops_out",
        "failed_ops_out",
        "source_formula_occurrence_results_out",
    ):
        observer = FinlandParserDenominatorEligibilityObserver()
        shared = observer._observed
        assert type(shared) is tuple
        context = StatuteContext.from_xml(parent_xml, _fi_label_postprocessor)
        process_call = resolve_process_amendment_call(
            ProcessAmendmentRequest(
                amendment_id="2026/87",
                state=ReplayState(ir=copy.deepcopy(context.base_ir)),
                ctx=context,
                replay_mode="legal_pit",
                parent_id="2023/127",
                corpus=corpus,
            ),
            ProcessAmendmentSinks(**{sink_name: shared}),  # ty: ignore[invalid-argument-type]
        )
        # Whether the incumbent sink contract tolerates the snapshot or
        # refuses it, the snapshot must not become a channel: recording
        # rebinds, so what the sink holds can never receive an observation.
        with contextlib.suppress(TypeError, AttributeError, ValueError):
            process_pipeline.process_muutoslaki_resolved(
                process_call,
                parser_denominator_eligibility_observer=observer,
            )
        # Recording must actually have been reached, or the snapshot staying
        # empty would be vacuous.
        assert len(observer.observed) == 1
        assert shared == ()
        for recorded in observer.observed:
            assert recorded not in shared


def test_recording_never_writes_through_a_previously_read_snapshot() -> None:
    observer = FinlandParserDenominatorEligibilityObserver()
    first = observer.observed
    run = _run_process("2026/87", "2023/127")
    agreement = run.eligibility[0]
    assert type(agreement) is FinlandParserDenominatorEligibilityAgreement
    disagreement = _disagreement_of(agreement)
    observer.record(agreement)
    assert first == ()
    second = observer.observed
    assert second == (agreement,)
    observer.record(disagreement)
    # The earlier snapshots must not have grown.
    assert first == ()
    assert second == (agreement,)
    assert observer.observed == (agreement, disagreement)


def test_no_ordinary_sink_can_receive_an_eligibility_observation() -> None:
    names = _sink_list_field_names()
    assert "compiled_ops_out" in names
    assert "lo_ops_out" in names
    assert "failed_ops_out" in names
    # Supplying the incumbent sinks changes the finding ledger on its own, so
    # the comparison holds the sinks fixed and varies only the observer.
    baseline_sinks: dict[str, list[Any]] = {name: [] for name in names}
    baseline = _run_process(
        "2026/87",
        "2023/127",
        sink_present=False,
        sinks_out=baseline_sinks,
    )
    sinks_out: dict[str, list[Any]] = {name: [] for name in names}
    supplied = _run_process("2026/87", "2023/127", sinks_out=sinks_out)
    assert supplied.result == baseline.result
    assert baseline.eligibility == ()
    assert len(supplied.eligibility) == 1
    for name, collected in sinks_out.items():
        assert collected == baseline_sinks[name], name
    for name, collected in sinks_out.items():
        for row in collected:
            assert type(row) not in _ELIGIBILITY_CARRIERS, name


def test_observer_refuses_a_foreign_transport_and_a_foreign_result() -> None:
    corpus = get_corpus()
    parent_xml = corpus.read_source("2023/127")
    assert parent_xml is not None
    context = StatuteContext.from_xml(parent_xml, _fi_label_postprocessor)
    process_call = resolve_process_amendment_call(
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
    with pytest.raises(TypeError):
        process_pipeline.process_muutoslaki_resolved(
            process_call,
            parser_denominator_eligibility_observer=[],  # ty: ignore[invalid-argument-type]
        )
    with pytest.raises(TypeError):
        FinlandParserDenominatorEligibilityObserver().record(
            object(),  # ty: ignore[invalid-argument-type]
        )


def test_observer_hands_back_every_result_it_recorded() -> None:
    observer = FinlandParserDenominatorEligibilityObserver()
    assert observer.observed == ()
    run = _run_process("2026/87", "2023/127")
    agreement = run.eligibility[0]
    assert type(agreement) is FinlandParserDenominatorEligibilityAgreement
    disagreement = _disagreement_of(agreement)
    observer.record(agreement)
    assert observer.observed == (agreement,)
    observer.record(disagreement)
    # The two recorded results are of DIFFERENT species and in this order, so
    # a getter that repeated the first result once per entry — which would
    # pass a same-value witness — fails here.
    assert observer.observed == (agreement, disagreement)


def test_unaccepted_receiving_result_neither_classifies_nor_changes_ordinary_result(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    baseline = _run_process("2026/87", "2023/127")
    original_receiving_check = (
        process_pipeline.check_finland_parser_denominator_receiving
    )

    def substitute_receiving(*args: Any, **kwargs: Any) -> object:
        accepted = original_receiving_check(*args, **kwargs)
        assert type(accepted) is FinlandParserDenominatorReceivingAgreement
        return FinlandParserDenominatorReceivingDisagreement(
            relation=accepted.relation,
            findings=(
                FinlandParserDenominatorReceivingFinding(
                    code=(
                        FinlandParserDenominatorReceivingDisagreementCode
                        .ACCOUNT_CHECK
                    ),
                    path="emitted_account_check",
                    detail="synthetic accepted-account prerequisite disagreement",
                ),
            ),
        )

    def forbidden_classification(*_args: Any, **_kwargs: Any) -> object:
        raise AssertionError("unaccepted denominator reached eligibility")

    monkeypatch.setattr(
        process_pipeline,
        "check_finland_parser_denominator_receiving",
        substitute_receiving,
    )
    monkeypatch.setattr(
        process_pipeline,
        "classify_finland_parser_denominator_eligibility",
        forbidden_classification,
    )
    run = _run_process("2026/87", "2023/127")
    assert run.eligibility == ()
    assert run.result == baseline.result


def test_eligibility_root_is_deterministic_across_python_hash_seeds() -> None:
    script = """
from lawvm.finland.johtolause.api import parse_clause
from lawvm.finland.parser_denominator_eligibility import classify_finland_parser_denominator_eligibility
from lawvm.finland.parser_denominator_eligibility_check import check_finland_parser_denominator_eligibility
from lawvm.finland.parser_denominator_receiving import FinlandParserDenominatorSelectionDisposition
account = parse_clause('muutetaan asetuksen (127/2023) 3 ja 4 § seuraavasti:').source_expression_denominator
arguments = dict(
    receiving_relation_root='sha256:' + '1' * 64,
    selection_disposition=FinlandParserDenominatorSelectionDisposition.SELECTED,
    affecting_work_id='2026/87',
    affected_work_id='2023/127',
)
eligibility = classify_finland_parser_denominator_eligibility(account, **arguments)
checked = check_finland_parser_denominator_eligibility(
    eligibility, denominator=account, **arguments
)
print(type(checked).__name__)
print(eligibility.account_root)
print(*(terminal.terminal_root for terminal in eligibility.terminals))
"""
    outputs: list[str] = []
    for seed in ("1", "17", "101"):
        environment = os.environ.copy()
        environment["PYTHONHASHSEED"] = seed
        completed = subprocess.run(
            [sys.executable, "-c", script],
            cwd=Path(__file__).parents[1],
            env=environment,
            check=True,
            capture_output=True,
            text=True,
        )
        outputs.append(completed.stdout)
    assert len(set(outputs)) == 1
