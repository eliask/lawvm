"""Totality and maintained-route tests for request-free FI eligibility."""

import contextlib
import re
import copy
import dataclasses
import hashlib
import os
from pathlib import Path
import subprocess
import sys
from typing import Any, Never, cast

import pytest

from lawvm.corpus_store import resolve_farchive_path
from lawvm.core.promotion_chain_carriers.types import PromotionResidual
from lawvm.core.phase_result import PhaseResult
from lawvm.core.timeline_results import (
    TimelineCompleteHistoryInputAgreement,
    TimelineHistoryInputSourceTerminalKind,
    TimelineRequiredEffectUnresolvedInput,
    TimelineSourceCompilationSourceNegativeArm,
    check_timeline_complete_history_input_account,
)
from lawvm.finland import process_pipeline
from lawvm.finland.corpus import get_corpus
from lawvm.finland.helpers import _fi_label_postprocessor
from lawvm.finland.johtolause.api import (
    ClauseParseResult,
    ClauseParserEvidenceTape,
    parse_clause,
)
from lawvm.finland.johtolause.lexicon import Token
from lawvm.finland.johtolause.source_expression_denominator import (
    MAX_RETAINED_ACTIONS,
    MAX_RETAINED_EXPRESSIONS,
    SourceExpressionDenominatorAccount,
    SourceExpressionDenominatorRecorder,
    SourceExpressionOverflowCategory,
    SourceExpressionResidualKind,
)
from lawvm.finland.johtolause.source_expression_denominator_check import (
    SourceExpressionDenominatorAgreement,
    SourceExpressionDenominatorDisagreement,
    check_source_expression_denominator,
)
from lawvm.finland.johtolause.source_expression_population import (
    SourceExpressionForm,
    SourceExpressionNumber,
    SourceExpressionPopulation,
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
    FinlandParserDenominatorEmittedAccountCheck,
    FinlandParserDenominatorReceived,
    FinlandParserDenominatorReceivingRelation,
    FinlandParserDenominatorSelectionFact,
    FinlandParserDenominatorSelectionDisposition,
    build_finland_parser_denominator_receiving_relation,
    retain_finland_parser_denominator_emitted_account_check,
)
from lawvm.finland.parser_denominator_receiving_check import (
    FinlandParserDenominatorReceivingAgreement,
    FinlandParserDenominatorReceivingDisagreement,
    FinlandParserDenominatorReceivingDisagreementCode,
    check_finland_parser_denominator_receiving,
)
from lawvm.finland.process_call import resolve_process_amendment_call
from lawvm.finland.process_request import ProcessAmendmentRequest
from lawvm.finland.process_result_builder import (
    FinlandProcessPhaseResult,
    ProcessAmendmentSinks,
)
from lawvm.finland.strict_profile import default_finland_strict_profile
from lawvm.finland.compiler_source_selection.selected_compilation_failure import (
    SelectedCompilerSourceCompilationFailure,
)
from lawvm.finland.process_acquisition import (
    ProcessAcquisitionContext,
    ProcessAcquisitionResult,
    FiSourceWitnessProjection,
)
from lawvm.finland.amendment_member_effect import (
    FinlandAmendmentMemberEffectPopulation,
    FinlandMemberEffectCompileInputs,
    _member_effect_compile_inputs_from_checked_subject,
    build_finland_amendment_member_effect_population,
    observe_finland_member_effect_population,
    member_effect_compile_inputs_from_formula_products,
)
from lawvm.finland.amendment_member_effect_check import (
    check_finland_amendment_member_effect_population,
)
from lawvm.finland.metadata import FinlandOperativeClauseSelection
from lawvm.finland.source_revision_physical_occurrence import (
    FinlandPhysicalOccurrenceDisposition,
)
from lawvm.finland.source_formula_carriage import (
    FinlandSourceFormulaAccountInvalid,
    FinlandSourceFormulaOccurrenceRequest,
    FinlandSourceFormulaOccurrenceResult,
    _source_formula_result_from_checked_subject,
    _source_formula_result_from_checked_subject_impl,
    build_finland_source_formula_occurrence_result,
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


def _maintained_process_handoff(amendment_id: str, parent_id: str):
    from lawvm.finland.compiler_source_selection.construct_process_handoff import (
        construct_selected_compiler_source_process_handoff,
    )
    from lawvm.finland.corpus import get_corpus

    return construct_selected_compiler_source_process_handoff(
        get_corpus(), amendment_id=amendment_id, parent_id=parent_id
    )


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
    formula_results: tuple[FinlandSourceFormulaOccurrenceResult, ...]
    member_effect_populations: tuple[FinlandAmendmentMemberEffectPopulation, ...]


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
    attach_maintained_handoff: bool = True,
) -> _ProcessEligibilityRun:
    from lawvm.finland.compiler_source_selection.construct_process_handoff import (
        construct_selected_compiler_source_process_handoff,
    )

    corpus = get_corpus()
    parent_xml = corpus.read_source(parent_id)
    assert parent_xml is not None
    context = StatuteContext.from_xml(parent_xml, _fi_label_postprocessor)
    observer = FinlandParserDenominatorEligibilityObserver()
    formula_result_rows: list[FinlandSourceFormulaOccurrenceResult] = []
    formula_request = (
        _formula_request(amendment_id, parent_id)
        if request_present
        else None
    )
    # Maintained pairs require the complete handoff bundle; absence is a typed
    # missing-binding terminal. Tests that exercise the ordinary partition
    # adversary on an outside pair leave attach_maintained_handoff True and
    # simply get None for unbound pairs.
    handoff = (
        construct_selected_compiler_source_process_handoff(
            corpus, amendment_id=amendment_id, parent_id=parent_id
        )
        if attach_maintained_handoff
        else None
    )
    sink_arguments: dict[str, Any] = {
        "source_formula_occurrence_results_out": (
            formula_result_rows if formula_request is not None else None
        ),
    }
    if sinks_out is not None:
        sink_arguments.update(sinks_out)
    member_populations: list[Any] = []
    if formula_request is not None:
        sink_arguments.setdefault(
            "member_effect_populations_out",
            member_populations,
        )
    from lawvm.finland.strict_profile import default_finland_strict_profile

    process_call = resolve_process_amendment_call(
        ProcessAmendmentRequest(
            amendment_id=amendment_id,
            state=ReplayState(ir=copy.deepcopy(context.base_ir)),
            ctx=context,
            replay_mode="legal_pit",
            parent_id=parent_id,
            corpus=corpus,
            strict_profile=default_finland_strict_profile(),
            source_formula_occurrence_request=formula_request,
            compiler_source_handoff=handoff,
            explicit_outside_selected_family_compatibility=handoff is None,
        ),
        ProcessAmendmentSinks(**sink_arguments),
    )
    result = process_pipeline.process_muutoslaki_resolved(
        process_call,
        parser_denominator_eligibility_observer=(
            observer if sink_present else None
        ),
    )
    formula_out = sink_arguments.get("source_formula_occurrence_results_out")
    member_out = sink_arguments.get("member_effect_populations_out")
    formula_results: tuple[FinlandSourceFormulaOccurrenceResult, ...]
    if type(formula_out) is list:
        formula_results = tuple(formula_out)
    else:
        formula_results = ()
    member_effect_populations: tuple[FinlandAmendmentMemberEffectPopulation, ...]
    if type(member_out) is list:
        member_effect_populations = tuple(member_out)
    else:
        member_effect_populations = ()
    return _ProcessEligibilityRun(
        result=result,
        eligibility=observer.observed,
        formula_results=formula_results,
        member_effect_populations=member_effect_populations,
    )


def test_expanded_citation_block_binds_condensed_johtolause_selection() -> None:
    """The block keeps the cited title; selection binds the normalized johtolause."""

    from lawvm.core.xml_parse import parse_corpus_xml
    from lawvm.finland.metadata import get_johtolause_from_tree
    from lawvm.finland.parser_denominator_receiving_check import (
        _selection_source_profile,
    )

    corpus = get_corpus()
    raw = corpus.read_source("2021/194")
    assert raw is not None
    root = parse_corpus_xml(raw)
    normalized = get_johtolause_from_tree(root)
    assert normalized == "muutetaan (186/2021) 2 ja 3 § seuraavasti:"
    profile = _selection_source_profile(
        root,
        acquisition_preamble_text=normalized,
    )
    assert profile.formula is not None
    assert profile.container is not None
    assert profile.block is not None
    assert profile.block.get("name") == "substitutions"


def test_cross_law_description_strip_retains_source_char_map() -> None:
    """The named strip projects text without losing source character positions."""

    from lawvm.finland.metadata import _strip_cross_law_description_with_map

    source = (
        "muutetaan valmiuslain 106 §:n 1 momentissa ja 107 §:ssä "
        "säädettyjen toimivaltuuksien käyttöönotosta annetun "
        "valtioneuvoston asetuksen ( 186/2021 ) 2 ja 3 § seuraavasti:"
    )
    stripped, char_map = _strip_cross_law_description_with_map(source)
    assert stripped == "muutetaan (186/2021) 2 ja 3 § seuraavasti:"
    assert char_map is not None
    assert len(char_map) == len(stripped)
    assert all(
        source[source_index] == character
        for character, source_index in zip(stripped, char_map, strict=True)
    )
    assert tuple(sorted(char_map)) == char_map

    unaffected = "muutetaan 3 § seuraavasti:"
    assert _strip_cross_law_description_with_map(unaffected) == (unaffected, None)


def test_expanded_citation_amendment_binds_checked_multi_target_wave() -> None:
    """2021/194 -> 2021/186 binds both ordinary Replace targets as one wave."""

    from lawvm.core.ir_helpers import irnode_to_text
    from lawvm.core.timeline_results import TimelineCommittedVersionInput
    from lawvm.finland.section_keys import extract_ir_sections
    from lawvm.finland.statute import StatuteContext

    run = _run_process("2021/194", "2021/186")
    assert type(run.result) is FinlandProcessPhaseResult
    result = run.result
    assert result.source_compilation_history_accounts == ()
    assert len(result.checked_transition_history_evidence) == 1
    evidence = result.checked_transition_history_evidence[0]
    account = evidence.account
    assert account.influence_count == 0
    committed = tuple(
        terminal
        for terminal in account.member_terminals
        if type(terminal) is TimelineCommittedVersionInput
    )
    assert tuple(terminal.resolved_target_path for terminal in committed) == (
        (("section", "2"),),
        (("section", "3"),),
    )

    raw = get_corpus().read_source("2021/194")
    assert type(raw) is bytes
    amendment_sections = extract_ir_sections(
        StatuteContext.from_xml(raw, _fi_label_postprocessor).base_ir
    )
    output_sections = extract_ir_sections(result.output.ir)
    for label in ("2", "3"):
        assert irnode_to_text(
            output_sections[f"section:{label}"]
        ) == irnode_to_text(amendment_sections[f"section:{label}"])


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
    from lawvm.finland.compiler_source_selection.construct_process_handoff import (
        construct_selected_compiler_source_process_handoff,
    )
    from lawvm.finland.strict_profile import default_finland_strict_profile

    corpus = get_corpus()
    parent_xml = corpus.read_source("2023/127")
    assert parent_xml is not None
    handoff = construct_selected_compiler_source_process_handoff(
        corpus, amendment_id="2026/87", parent_id="2023/127"
    )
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
                strict_profile=default_finland_strict_profile(),
                compiler_source_handoff=handoff,
            ),
            ProcessAmendmentSinks(**{sink_name: shared}),  # ty: ignore[invalid-argument-type]
        )
        # Whether the incumbent sink contract tolerates the snapshot or
        # refuses it, the snapshot must not become a channel: recording
        # rebinds, so what the sink holds can never receive an observation.
        from lawvm.finland.compiler_source_selection.selected_compilation_failure import (
            SelectedCompilerSourceCompilationFailure,
        )

        with contextlib.suppress(
            TypeError,
            AttributeError,
            ValueError,
            SelectedCompilerSourceCompilationFailure,
        ):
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
            strict_profile=default_finland_strict_profile(),
            compiler_source_handoff=_maintained_process_handoff("2026/87", "2023/127"),
        ),
        ProcessAmendmentSinks(),
    )
    with pytest.raises(
        (TypeError, SelectedCompilerSourceCompilationFailure)
    ) as raised:
        process_pipeline.process_muutoslaki_resolved(
            process_call,
            parser_denominator_eligibility_observer=[],  # ty: ignore[invalid-argument-type]
        )
    err = raised.value
    if type(err) is SelectedCompilerSourceCompilationFailure:
        err = err.__cause__
    assert type(err) is TypeError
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
    if not _farchive_available():
        pytest.skip("data/finlex.farchive not present; skipping receiving path")
    original_receiving_check = (
        process_pipeline.check_finland_parser_denominator_receiving
    )

    checked_results: list[FinlandParserDenominatorReceivingDisagreement] = []

    def substitute_receiving(*args: Any, **kwargs: Any) -> object:
        relation = args[0]
        relation_snapshot = copy.deepcopy(relation)
        denominator = kwargs["received_denominator"]
        denominator_snapshot = copy.deepcopy(denominator)
        emitted_check = kwargs["emitted_account_check"]
        altered_arguments = dict(kwargs)
        altered_arguments["emitted_account_check"] = None
        checked = original_receiving_check(*args, **altered_arguments)
        assert type(checked) is FinlandParserDenominatorReceivingDisagreement
        assert len(checked.findings) == 1
        finding = checked.findings[0]
        assert finding.code is FinlandParserDenominatorReceivingDisagreementCode.ACCOUNT_CHECK
        assert finding.path == "emitted_account_check"
        assert finding.detail == (
            "emitted account-check result was non-positive or did not reconstruct"
        )
        assert args[0] is relation
        assert relation == relation_snapshot
        assert kwargs["received_denominator"] is denominator
        assert denominator == denominator_snapshot
        assert kwargs["emitted_account_check"] is emitted_check
        assert emitted_check is not None
        checked_results.append(checked)
        return checked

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
    monkeypatch.setattr(
        process_pipeline,
        "_route_checked_subject_member_effect_compile_inputs",
        forbidden_classification,
    )
    baseline = _run_process("2026/87", "2023/127")
    run = _run_process("2026/87", "2023/127")
    requested = _run_process("2026/87", "2023/127", request_present=True)
    assert len(checked_results) == 3
    assert run.eligibility == ()
    assert requested.eligibility == ()
    assert run.result == baseline.result
    assert requested.result == baseline.result
    assert baseline.member_effect_populations == ()
    assert requested.member_effect_populations == ()
    assert baseline.formula_results == ()
    assert len(requested.formula_results) == 1
    row = requested.formula_results[0]
    assert row.request == _formula_request("2026/87", "2023/127")
    assert row.account.disposition is FinlandPhysicalOccurrenceDisposition.SOURCE_OCCURRENCE_WITHHELD
    assert row.account.occurrence is None
    assert "account_check" in row.account.detail
    assert "emitted account-check result was non-positive or did not reconstruct" in row.account.detail
    # Maintained handoff poisons ordinary partition; receiving disagreement still
    # withholds eligibility/member meaning without restoring predecessor partition.
    for result in (baseline, requested):
        partition_findings = [
            finding for finding in result.result.findings()
            if finding.detail.get("rule_id") == "fi.parser_operation_partition.v1"
        ]
        assert partition_findings == []
        phase = result.result
        assert type(phase) is FinlandProcessPhaseResult
        assert phase.checked_transition_history_evidence == ()


@pytest.mark.parametrize("boundary", ("receiving", "eligibility"))
@pytest.mark.parametrize("malformed", (None, object()), ids=("none", "object"))
@pytest.mark.parametrize("request_present", (False, True))
def test_malformed_checker_return_fails_loud_before_dispatch(
    boundary: str,
    malformed: object,
    request_present: bool,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    if not _farchive_available():
        pytest.skip("data/finlex.farchive not present; skipping checker boundary")
    corpus = get_corpus()
    parent_xml = corpus.read_source("2023/127")
    assert parent_xml is not None
    context = StatuteContext.from_xml(parent_xml, _fi_label_postprocessor)
    initial_ir = copy.deepcopy(context.base_ir)
    rows: list[FinlandSourceFormulaOccurrenceResult] = []
    partitions: list[Any] = []

    def malformed_check(*_args: Any, **_kwargs: Any) -> object:
        return malformed

    def forbidden_dispatch(**_kwargs: Any) -> Never:
        raise AssertionError("malformed checker return reached canonical dispatch")

    monkeypatch.setattr(
        process_pipeline,
        f"check_finland_parser_denominator_{boundary}",
        malformed_check,
    )
    monkeypatch.setattr(
        process_pipeline,
        "_route_checked_subject_member_effect_compile_inputs",
        forbidden_dispatch,
    )
    with pytest.raises(
        (TypeError, SelectedCompilerSourceCompilationFailure),
        match=f"FI_PARSER_DENOMINATOR_{boundary.upper()}_RESULT_SPECIES|SELECTED_COMPILER_SOURCE_COMPILATION_FAILED",
    ) as raised:
        process_pipeline.process_muutoslaki(
            ProcessAmendmentRequest(
                amendment_id="2026/87",
                state=ReplayState(ir=copy.deepcopy(context.base_ir)),
                ctx=context,
                replay_mode="legal_pit",
                parent_id="2023/127",
                corpus=corpus,
                source_formula_occurrence_request=(
                    _formula_request("2026/87", "2023/127")
                    if request_present else None
                ),
                strict_profile=default_finland_strict_profile(),
                compiler_source_handoff=_maintained_process_handoff("2026/87", "2023/127"),
            ),
            ProcessAmendmentSinks(
                source_formula_occurrence_results_out=rows if request_present else None,
                parser_operation_partition_results_out=partitions,
            ),
        )
    err = raised.value
    if type(err) is SelectedCompilerSourceCompilationFailure:
        err = err.__cause__
    assert type(err) is TypeError
    assert re.search(
        f"FI_PARSER_DENOMINATOR_{boundary.upper()}_RESULT_SPECIES",
        str(err),
    )
    assert context.base_ir == initial_ir
    assert partitions == []
    if request_present:
        assert len(rows) == 1
        assert rows[0].account.disposition is FinlandPhysicalOccurrenceDisposition.SOURCE_OCCURRENCE_WITHHELD
        assert rows[0].account.occurrence is None
        assert rows[0].account.detail == (
            "source formula occurrence was not produced by the completed process path"
        )
    else:
        assert rows == []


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


def _farchive_available() -> bool:
    return resolve_farchive_path("finlex.farchive")[0].is_file()



@dataclasses.dataclass(frozen=True, slots=True)
class CheckedSubjectCapture:
    """Actual request-free acquisition, one parse, and checked agreements."""

    amendment_id: str
    parent_id: str
    labels: tuple[str, ...]
    acquisition: ProcessAcquisitionResult
    parse_result: ClauseParseResult
    receiving_agreement: FinlandParserDenominatorReceivingAgreement
    eligibility_agreement: FinlandParserDenominatorEligibilityAgreement
    selected_terminal: EligibleExactWholeSectionReplace
    process_result: PhaseResult[ReplayState]
    parse_calls: list[ClauseParseResult]

    @property
    def parse_count(self) -> int:
        return len(self.parse_calls)


def capture_checked_subject_products(
    monkeypatch: pytest.MonkeyPatch,
    amendment_id: str,
    parent_id: str,
    labels: tuple[str, ...],
) -> CheckedSubjectCapture:
    """Capture original products from one request-free process parse."""

    if not _farchive_available():
        pytest.skip("data/finlex.farchive not present; skipping real checked-subject path")

    captured_parses: list[ClauseParseResult] = []
    captured_parse_kwargs: list[dict[str, Any]] = []
    captured_acquisitions: list[ProcessAcquisitionResult] = []
    real_parse_clause = process_pipeline.parse_clause
    real_acquire = ProcessAcquisitionContext.acquire

    def capture_parse(*args: Any, **kwargs: Any) -> ClauseParseResult:
        captured_parse_kwargs.append(dict(kwargs))
        result = real_parse_clause(*args, **kwargs)
        assert type(result) is ClauseParseResult
        captured_parses.append(result)
        return result

    def capture_acquire(self: ProcessAcquisitionContext) -> ProcessAcquisitionResult:
        result = real_acquire(self)
        assert type(result) is ProcessAcquisitionResult
        captured_acquisitions.append(result)
        return result

    monkeypatch.setattr(process_pipeline, "parse_clause", capture_parse)
    monkeypatch.setattr(ProcessAcquisitionContext, "acquire", capture_acquire)

    from lawvm.finland.compiler_source_selection.construct_process_handoff import (
        construct_selected_compiler_source_process_handoff,
    )
    from lawvm.finland.strict_profile import default_finland_strict_profile

    receiving_rows: list[Any] = []
    corpus = get_corpus()
    parent_xml = corpus.read_source(parent_id)
    assert parent_xml is not None
    context = StatuteContext.from_xml(parent_xml, _fi_label_postprocessor)
    observer = FinlandParserDenominatorEligibilityObserver()
    handoff = construct_selected_compiler_source_process_handoff(
        corpus, amendment_id=amendment_id, parent_id=parent_id
    )
    process_call = resolve_process_amendment_call(
        ProcessAmendmentRequest(
            amendment_id=amendment_id,
            state=ReplayState(ir=copy.deepcopy(context.base_ir)),
            ctx=context,
            replay_mode="legal_pit",
            parent_id=parent_id,
            corpus=corpus,
            strict_profile=default_finland_strict_profile(),
            source_formula_occurrence_request=None,
            compiler_source_handoff=handoff,
            explicit_outside_selected_family_compatibility=handoff is None,
        ),
        ProcessAmendmentSinks(),
    )
    process_result = process_pipeline.process_muutoslaki_resolved(
        process_call,
        parser_denominator_receiving_results_out=receiving_rows,
        parser_denominator_eligibility_observer=observer,
    )

    assert len(captured_parses) == 1
    assert len(captured_parse_kwargs) == 1
    assert "source_expression_request" not in captured_parse_kwargs[0]
    assert len(captured_acquisitions) == 1
    assert len(receiving_rows) == 1
    assert len(observer.observed) == 1
    receiving = receiving_rows[0]
    eligibility = observer.observed[0]
    assert type(receiving) is FinlandParserDenominatorReceivingAgreement
    assert type(eligibility) is FinlandParserDenominatorEligibilityAgreement
    eligible = tuple(
        terminal
        for terminal in eligibility.account.terminals
        if type(terminal) is EligibleExactWholeSectionReplace
    )
    assert len(eligible) == 1
    (selected_terminal,) = eligible
    assert selected_terminal.subject.profile.target_labels == labels
    return CheckedSubjectCapture(
        amendment_id=amendment_id,
        parent_id=parent_id,
        labels=labels,
        acquisition=captured_acquisitions[0],
        parse_result=captured_parses[0],
        receiving_agreement=receiving,
        eligibility_agreement=eligibility,
        selected_terminal=selected_terminal,
        process_result=process_result,
        parse_calls=captured_parses,
    )


def _checked_agreements_for_denominator(
    capture: CheckedSubjectCapture,
    denominator: SourceExpressionDenominatorAccount,
) -> tuple[
    ClauseParseResult,
    FinlandParserDenominatorReceivingAgreement,
    FinlandParserDenominatorEligibilityAgreement,
    EligibleExactWholeSectionReplace,
]:
    """Rebuild receiving/eligibility for a synthetic denominator on real capture facts."""

    parse_result = dataclasses.replace(
        capture.parse_result,
        source_expression_denominator=denominator,
    )
    denom_verdict = check_source_expression_denominator(
        denominator,
        parser_input_text=parse_result.parser_input_text,
    )
    assert type(denom_verdict) is SourceExpressionDenominatorAgreement
    emitted = retain_finland_parser_denominator_emitted_account_check(denom_verdict)
    acquisition = capture.acquisition
    lane = acquisition.acquisition
    raw_bytes = acquisition.source_model.source_bytes
    assert type(raw_bytes) is bytes
    relation = build_finland_parser_denominator_receiving_relation(
        raw_source_bytes=raw_bytes,
        acquired_clause_text=acquisition.johto,
        acquisition_raw_clause_text=lane.decision.chosen_operative_text,
        acquisition_preamble_text=lane.preamble_text,
        acquisition_selected_lane=lane.decision.selected_lane,
        selection=acquisition.operative_clause_selection,
        received_denominator=denominator,
        parse_result=parse_result,
        emitted_account_check=emitted,
        affecting_work_id=capture.amendment_id,
        affected_work_id=capture.parent_id,
    )
    evidence = parse_result.parser_evidence
    assert type(evidence) is ClauseParserEvidenceTape
    receiving = check_finland_parser_denominator_receiving(
        relation,
        raw_source_bytes=raw_bytes,
        acquired_clause_text=acquisition.johto,
        acquisition_raw_clause_text=lane.decision.chosen_operative_text,
        acquisition_preamble_text=lane.preamble_text,
        acquisition_selected_lane=lane.decision.selected_lane,
        selection=acquisition.operative_clause_selection,
        received_denominator=denominator,
        parser_input_text=parse_result.parser_input_text,
        normalized_parser_text=evidence.parser_text,
        parser_tokens=evidence.parser_tokens,
        normalization_rule_ids=evidence.normalization_rule_ids,
        emitted_account_check=emitted,
        affecting_work_id=capture.amendment_id,
        affected_work_id=capture.parent_id,
    )
    assert type(receiving) is FinlandParserDenominatorReceivingAgreement
    eligibility_account = classify_finland_parser_denominator_eligibility(
        denominator,
        receiving_relation_root=receiving.relation_root,
        selection_disposition=receiving.selection_disposition,
        affecting_work_id=capture.amendment_id,
        affected_work_id=capture.parent_id,
    )
    eligibility = check_finland_parser_denominator_eligibility(
        eligibility_account,
        denominator=denominator,
        receiving_relation_root=receiving.relation_root,
        selection_disposition=receiving.selection_disposition,
        affecting_work_id=capture.amendment_id,
        affected_work_id=capture.parent_id,
    )
    assert type(eligibility) is FinlandParserDenominatorEligibilityAgreement
    matching = tuple(
        terminal
        for terminal in eligibility.account.terminals
        if (
            type(terminal) is EligibleExactWholeSectionReplace
            and terminal.subject.profile.target_labels == capture.labels
        )
    )
    assert matching
    return parse_result, receiving, eligibility, matching[0]


def _denominator_with_footing_extra(
    original: SourceExpressionDenominatorAccount,
    *,
    extra: str,
) -> SourceExpressionDenominatorAccount:
    """Keep original sole expression and add one footing-breaking unit/overflow."""

    assert len(original.expressions) == 1
    (unit,) = original.expressions
    recorder = SourceExpressionDenominatorRecorder(
        source_hash=original.source_hash,
        parser_token_count=original.parser_token_count,
    )
    for action in original.actions:
        recorder.record_verb_group(action)
    if extra == "action":
        recorder.record_verb_group(SourceVerb.MUUTTAA)
    recorder.record_expression(
        unit.draft,
        action=unit.action,
        sentinel_continuation_span=unit.sentinel_continuation_span,
    )
    if extra == "expression":
        recorder.record_expression(
            _draft((0, 1), "99"),
            action=SourceVerb.MUUTTAA,
        )
    if extra == "residual":
        recorder.record_residual(
            SourceExpressionResidualKind.NO_EXPRESSION,
            "synthetic footing residual",
            action=SourceVerb.MUUTTAA,
            span=(0, 1),
        )
    if extra == "overflow":
        for index in range(MAX_RETAINED_EXPRESSIONS):
            recorder.record_expression(
                _draft((0, 1), str(100 + index)),
                action=SourceVerb.MUUTTAA,
            )
    return recorder.finish(
        parser_lane=original.parser_lane.value,
        parse_error=None,
        residual_kinds=(),
    )


@pytest.mark.parametrize(
    ("amendment_id", "parent_id", "labels"),
    (
        ("2026/87", "2023/127", ("3", "4")),
        ("2026/100", "2024/716", ("1",)),
    ),
)
def test_checked_subject_formula_and_member_match_explicit_request_products(
    amendment_id: str,
    parent_id: str,
    labels: tuple[str, ...],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    capture = capture_checked_subject_products(
        monkeypatch, amendment_id, parent_id, labels
    )
    assert capture.parse_count == 1
    selection = capture.acquisition.operative_clause_selection
    assert type(selection) is FinlandOperativeClauseSelection

    formula = _source_formula_result_from_checked_subject(
        amendment_id=capture.amendment_id,
        parent_id=capture.parent_id,
        acquisition=capture.acquisition,
        parse_result=capture.parse_result,
        receiving_agreement=capture.receiving_agreement,
        eligibility_agreement=capture.eligibility_agreement,
        selected_terminal=capture.selected_terminal,
    )
    assert capture.parse_count == 1
    assert type(formula) is FinlandSourceFormulaOccurrenceResult
    assert formula.account.disposition is FinlandPhysicalOccurrenceDisposition.VERIFIED
    assert formula.request.affecting_work_id == amendment_id
    assert formula.request.affected_work_id == parent_id
    assert formula.request.source_expression_request.expected_labels == labels

    explicit_request = FinlandSourceFormulaOccurrenceRequest.exact_whole_section_replace(
        affecting_work_id=amendment_id,
        affected_work_id=parent_id,
        labels=labels,
    )
    explicit_formula = build_finland_source_formula_occurrence_result(
        request=explicit_request,
        amendment_id=amendment_id,
        parent_id=parent_id,
        raw_bytes=capture.acquisition.source_model.source_bytes,
        source_witness=capture.acquisition.source_witness_projection.record,
        selection=selection,
        parser_evidence=capture.parse_result.parser_evidence,
        source_expression_population=(
            capture.parse_result.source_expression_population
        ),
    )
    assert formula.request == explicit_formula.request
    assert formula.account.evidence_root == explicit_formula.account.evidence_root
    assert formula.account.disposition == explicit_formula.account.disposition

    member_inputs = _member_effect_compile_inputs_from_checked_subject(
        amendment_id=capture.amendment_id,
        parent_id=capture.parent_id,
        acquisition=capture.acquisition,
        parse_result=capture.parse_result,
        receiving_agreement=capture.receiving_agreement,
        eligibility_agreement=capture.eligibility_agreement,
        selected_terminal=capture.selected_terminal,
    )
    assert type(member_inputs) is FinlandMemberEffectCompileInputs
    explicit_member = member_effect_compile_inputs_from_formula_products(
        request=explicit_request,
        formula_account=explicit_formula.account,
        source_expression_population=(
            capture.parse_result.source_expression_population
        ),
        raw_bytes=capture.acquisition.source_model.source_bytes,
        source_witness=capture.acquisition.source_witness_projection.record,
        selection=selection,
        parser_evidence=capture.parse_result.parser_evidence,
    )
    assert member_inputs.request == explicit_member.request
    assert member_inputs.formula_account.evidence_root == (
        explicit_member.formula_account.evidence_root
    )
    assert member_inputs.source_expression_population is (
        capture.parse_result.source_expression_population
    )
    population = observe_finland_member_effect_population(
        member_effect_inputs=member_inputs,
        source_model=capture.acquisition.source_model,
    )
    explicit_population = observe_finland_member_effect_population(
        member_effect_inputs=explicit_member,
        source_model=capture.acquisition.source_model,
    )
    check_finland_amendment_member_effect_population(population)
    check_finland_amendment_member_effect_population(explicit_population)
    assert population.population_root == explicit_population.population_root
    assert population.coverage_total == len(labels)
    assert population.coverage_owned == len(labels)
    assert capture.parse_count == 1


def test_checked_subject_construction_preserves_captured_process_products(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    capture = capture_checked_subject_products(
        monkeypatch, "2026/87", "2023/127", ("3", "4")
    )
    assert capture.parse_count == 1

    process_result_before = copy.deepcopy(capture.process_result)
    assert process_result_before == capture.process_result
    assert isinstance(capture.process_result, PhaseResult)
    process_output = capture.process_result.output
    assert type(process_output) is ReplayState
    output_ir_before = copy.deepcopy(process_output.ir)
    output_revision_before = process_output.revision

    parse_result_before = copy.deepcopy(capture.parse_result)
    receiving_agreement_before = copy.deepcopy(capture.receiving_agreement)
    eligibility_agreement_before = copy.deepcopy(capture.eligibility_agreement)
    assert parse_result_before == capture.parse_result
    assert receiving_agreement_before == capture.receiving_agreement
    assert eligibility_agreement_before == capture.eligibility_agreement

    formula = _source_formula_result_from_checked_subject(
        amendment_id=capture.amendment_id,
        parent_id=capture.parent_id,
        acquisition=capture.acquisition,
        parse_result=capture.parse_result,
        receiving_agreement=capture.receiving_agreement,
        eligibility_agreement=capture.eligibility_agreement,
        selected_terminal=capture.selected_terminal,
    )
    assert formula.account.disposition is FinlandPhysicalOccurrenceDisposition.VERIFIED
    member_inputs = _member_effect_compile_inputs_from_checked_subject(
        amendment_id=capture.amendment_id,
        parent_id=capture.parent_id,
        acquisition=capture.acquisition,
        parse_result=capture.parse_result,
        receiving_agreement=capture.receiving_agreement,
        eligibility_agreement=capture.eligibility_agreement,
        selected_terminal=capture.selected_terminal,
    )
    assert type(member_inputs) is FinlandMemberEffectCompileInputs

    assert capture.process_result == process_result_before
    assert capture.process_result.output.ir == output_ir_before
    assert capture.process_result.output.revision == output_revision_before
    assert capture.parse_result == parse_result_before
    assert capture.receiving_agreement == receiving_agreement_before
    assert capture.eligibility_agreement == eligibility_agreement_before
    assert capture.parse_count == 1


def test_checked_subject_missing_population_keeps_negative_formula_account(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    capture = capture_checked_subject_products(
        monkeypatch, "2026/87", "2023/127", ("3", "4")
    )
    parse_without_population = dataclasses.replace(
        capture.parse_result,
        source_expression_population=None,
    )
    formula = _source_formula_result_from_checked_subject(
        amendment_id=capture.amendment_id,
        parent_id=capture.parent_id,
        acquisition=capture.acquisition,
        parse_result=parse_without_population,
        receiving_agreement=capture.receiving_agreement,
        eligibility_agreement=capture.eligibility_agreement,
        selected_terminal=capture.selected_terminal,
    )
    assert formula.account.disposition is (
        FinlandPhysicalOccurrenceDisposition.SOURCE_FORMULA_PROFILE_MISMATCH
    )
    member_inputs = _member_effect_compile_inputs_from_checked_subject(
        amendment_id=capture.amendment_id,
        parent_id=capture.parent_id,
        acquisition=capture.acquisition,
        parse_result=parse_without_population,
        receiving_agreement=capture.receiving_agreement,
        eligibility_agreement=capture.eligibility_agreement,
        selected_terminal=capture.selected_terminal,
    )
    assert member_inputs.formula_account.disposition is (
        FinlandPhysicalOccurrenceDisposition.SOURCE_FORMULA_PROFILE_MISMATCH
    )
    population = build_finland_amendment_member_effect_population(
        request=member_inputs.request,
        formula_account=member_inputs.formula_account,
        source_expression_population=member_inputs.source_expression_population,
        coordinate_observation=member_inputs.coordinate_observation,
    )
    assert population.coverage_owned == 0


def test_checked_subject_missing_witness_keeps_negative_formula_account(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    capture = capture_checked_subject_products(
        monkeypatch, "2026/87", "2023/127", ("3", "4")
    )
    missing_witness = FiSourceWitnessProjection(
        source_statute=capture.amendment_id,
        record=None,
        residuals=(
            PromotionResidual(
                code="fi_source_witness_checked_subject_missing",
                blocking=True,
                subject_id=capture.amendment_id,
            ),
        ),
    )
    acquisition = dataclasses.replace(
        capture.acquisition,
        source_witness_projection=missing_witness,
    )
    formula = _source_formula_result_from_checked_subject(
        amendment_id=capture.amendment_id,
        parent_id=capture.parent_id,
        acquisition=acquisition,
        parse_result=capture.parse_result,
        receiving_agreement=capture.receiving_agreement,
        eligibility_agreement=capture.eligibility_agreement,
        selected_terminal=capture.selected_terminal,
    )
    assert formula.account.disposition is (
        FinlandPhysicalOccurrenceDisposition.SOURCE_REVISION_UNAVAILABLE
    )


def test_checked_subject_mixed_overflow_account_conserves_full_terminals() -> None:
    # Existing multi-expression/overflow fixture remains a full-account witness;
    # the private entry is not invoked without a caller-selected eligible terminal.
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
    assert sum(terminal.unit_count for terminal in eligibility.terminals) == (
        denominator.unit_count
    )
    assert eligibility.eligible_count == MAX_RETAINED_EXPRESSIONS
    assert {type(terminal) for terminal in eligibility.terminals} <= _TERMINAL_TYPES


def test_checked_subject_foreign_work_pair_is_formula_account_error(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    capture = capture_checked_subject_products(
        monkeypatch, "2026/87", "2023/127", ("3", "4")
    )
    with pytest.raises(FinlandSourceFormulaAccountInvalid, match="correspond"):
        _source_formula_result_from_checked_subject(
            amendment_id="2026/100",
            parent_id="2024/716",
            acquisition=capture.acquisition,
            parse_result=capture.parse_result,
            receiving_agreement=capture.receiving_agreement,
            eligibility_agreement=capture.eligibility_agreement,
            selected_terminal=capture.selected_terminal,
        )


def test_checked_subject_retained_denominator_checker_survives_module_rebind(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    import lawvm.finland.johtolause.source_expression_denominator_check as denom_mod
    import lawvm.finland.source_formula_carriage as carriage

    capture = capture_checked_subject_products(
        monkeypatch, "2026/87", "2023/127", ("3", "4")
    )

    def hostile_checker(*_args: Any, **_kwargs: Any) -> Never:
        raise AssertionError("rebound denominator checker must not run")

    monkeypatch.setattr(
        denom_mod, "check_source_expression_denominator", hostile_checker
    )
    monkeypatch.setattr(
        carriage, "check_source_expression_denominator", hostile_checker
    )
    positive = _source_formula_result_from_checked_subject(
        amendment_id=capture.amendment_id,
        parent_id=capture.parent_id,
        acquisition=capture.acquisition,
        parse_result=capture.parse_result,
        receiving_agreement=capture.receiving_agreement,
        eligibility_agreement=capture.eligibility_agreement,
        selected_terminal=capture.selected_terminal,
    )
    assert positive.account.disposition is FinlandPhysicalOccurrenceDisposition.VERIFIED

    original_denominator = capture.parse_result.source_expression_denominator
    assert type(original_denominator) is SourceExpressionDenominatorAccount
    stale_denominator = copy.deepcopy(original_denominator)
    object.__setattr__(stale_denominator, "account_root", "sha256:" + "a" * 64)
    assert stale_denominator.account_root != original_denominator.account_root
    stale_parse_result = dataclasses.replace(
        capture.parse_result,
        source_expression_denominator=stale_denominator,
    )
    with pytest.raises(
        FinlandSourceFormulaAccountInvalid,
        match="complete denominator failed canonical recheck",
    ):
        _source_formula_result_from_checked_subject(
            amendment_id=capture.amendment_id,
            parent_id=capture.parent_id,
            acquisition=capture.acquisition,
            parse_result=stale_parse_result,
            receiving_agreement=capture.receiving_agreement,
            eligibility_agreement=capture.eligibility_agreement,
            selected_terminal=capture.selected_terminal,
        )


def test_checked_subject_retained_receiving_checker_survives_module_rebind(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    import lawvm.finland.parser_denominator_receiving_check as receiving_mod
    import lawvm.finland.source_formula_carriage as carriage

    capture = capture_checked_subject_products(
        monkeypatch, "2026/87", "2023/127", ("3", "4")
    )

    def hostile_checker(*_args: Any, **_kwargs: Any) -> Never:
        raise AssertionError("rebound receiving checker must not run")

    monkeypatch.setattr(
        receiving_mod, "check_finland_parser_denominator_receiving", hostile_checker
    )
    monkeypatch.setattr(
        carriage, "check_finland_parser_denominator_receiving", hostile_checker
    )
    positive = _source_formula_result_from_checked_subject(
        amendment_id=capture.amendment_id,
        parent_id=capture.parent_id,
        acquisition=capture.acquisition,
        parse_result=capture.parse_result,
        receiving_agreement=capture.receiving_agreement,
        eligibility_agreement=capture.eligibility_agreement,
        selected_terminal=capture.selected_terminal,
    )
    assert positive.account.disposition is FinlandPhysicalOccurrenceDisposition.VERIFIED

    conflicting_acquisition = dataclasses.replace(
        capture.acquisition,
        johto=capture.acquisition.johto + " ",
    )
    with pytest.raises(
        FinlandSourceFormulaAccountInvalid,
        match="receiving relation failed fresh canonical recheck",
    ):
        _source_formula_result_from_checked_subject(
            amendment_id=capture.amendment_id,
            parent_id=capture.parent_id,
            acquisition=conflicting_acquisition,
            parse_result=capture.parse_result,
            receiving_agreement=capture.receiving_agreement,
            eligibility_agreement=capture.eligibility_agreement,
            selected_terminal=capture.selected_terminal,
        )


def test_checked_subject_retained_eligibility_checker_survives_module_rebind(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    import lawvm.finland.parser_denominator_eligibility_check as eligibility_mod
    import lawvm.finland.source_formula_carriage as carriage

    capture = capture_checked_subject_products(
        monkeypatch, "2026/87", "2023/127", ("3", "4")
    )

    def hostile_checker(*_args: Any, **_kwargs: Any) -> Never:
        raise AssertionError("rebound eligibility checker must not run")

    monkeypatch.setattr(
        eligibility_mod,
        "check_finland_parser_denominator_eligibility",
        hostile_checker,
    )
    monkeypatch.setattr(
        carriage,
        "check_finland_parser_denominator_eligibility",
        hostile_checker,
    )
    positive = _source_formula_result_from_checked_subject(
        amendment_id=capture.amendment_id,
        parent_id=capture.parent_id,
        acquisition=capture.acquisition,
        parse_result=capture.parse_result,
        receiving_agreement=capture.receiving_agreement,
        eligibility_agreement=capture.eligibility_agreement,
        selected_terminal=capture.selected_terminal,
    )
    assert positive.account.disposition is FinlandPhysicalOccurrenceDisposition.VERIFIED

    original_account = capture.eligibility_agreement.account
    original_denominator = capture.parse_result.source_expression_denominator
    assert type(original_denominator) is SourceExpressionDenominatorAccount
    assert capture.selected_terminal in original_account.terminals
    assert sum(terminal.unit_count for terminal in original_account.terminals) == (
        original_denominator.unit_count
    )
    assert original_account.denominator_account_root == (
        original_denominator.account_root
    )
    assert original_account.receiving_relation_root == (
        capture.receiving_agreement.relation_root
    )
    assert type(original_account.account_root) is str
    assert type(original_account.denominator_account_root) is str
    assert type(original_account.receiving_relation_root) is str

    stale_account = copy.deepcopy(original_account)
    object.__setattr__(stale_account, "account_root", "sha256:" + "b" * 64)
    assert stale_account.account_root != original_account.account_root
    assert stale_account.terminals == original_account.terminals
    authored_agreement = FinlandParserDenominatorEligibilityAgreement(
        account=stale_account
    )
    with pytest.raises(
        FinlandSourceFormulaAccountInvalid,
        match="eligibility account failed fresh canonical recheck",
    ):
        _source_formula_result_from_checked_subject(
            amendment_id=capture.amendment_id,
            parent_id=capture.parent_id,
            acquisition=capture.acquisition,
            parse_result=capture.parse_result,
            receiving_agreement=capture.receiving_agreement,
            eligibility_agreement=authored_agreement,
            selected_terminal=capture.selected_terminal,
        )


def test_checked_subject_foreign_receiving_return_fails_correspondence(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    capture = capture_checked_subject_products(
        monkeypatch, "2026/87", "2023/127", ("3", "4")
    )

    def foreign_positive_receiving(
        relation: FinlandParserDenominatorReceivingRelation,
        *,
        raw_source_bytes: bytes,
        acquired_clause_text: str,
        acquisition_raw_clause_text: str,
        acquisition_preamble_text: str,
        acquisition_selected_lane: str,
        selection: FinlandParserDenominatorSelectionFact,
        received_denominator: FinlandParserDenominatorReceived,
        parser_input_text: str,
        normalized_parser_text: str | None,
        parser_tokens: list[Token] | None,
        normalization_rule_ids: tuple[str, ...] | None,
        emitted_account_check: FinlandParserDenominatorEmittedAccountCheck,
        affecting_work_id: str,
        affected_work_id: str,
    ) -> FinlandParserDenominatorReceivingAgreement:
        forged_relation = dataclasses.replace(
            relation,
            affecting_work_id="forged-affecting/1",
            affected_work_id="forged-affected/1",
        )
        return FinlandParserDenominatorReceivingAgreement(relation=forged_relation)

    with pytest.raises(FinlandSourceFormulaAccountInvalid, match="correspond"):
        _source_formula_result_from_checked_subject_impl(
            amendment_id=capture.amendment_id,
            parent_id=capture.parent_id,
            acquisition=capture.acquisition,
            parse_result=capture.parse_result,
            receiving_agreement=capture.receiving_agreement,
            eligibility_agreement=capture.eligibility_agreement,
            selected_terminal=capture.selected_terminal,
            _check_receiving=foreign_positive_receiving,
        )


def test_checked_subject_foreign_denominator_return_fails_correspondence(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    capture = capture_checked_subject_products(
        monkeypatch, "2026/87", "2023/127", ("3", "4")
    )

    def foreign_positive_denominator(
        account: SourceExpressionDenominatorAccount,
        *,
        parser_input_text: str | None = None,
    ) -> (
        SourceExpressionDenominatorAgreement
        | SourceExpressionDenominatorDisagreement
    ):
        real = check_source_expression_denominator(
            account,
            parser_input_text=parser_input_text,
        )
        if type(real) is not SourceExpressionDenominatorAgreement:
            raise AssertionError("the original denominator must be valid")
        return dataclasses.replace(
            real,
            account_root="sha256:" + "a" * 64,
            expression_count=real.expression_count + 1,
            unit_count=real.unit_count + 1,
        )

    # Keep the private impl fixture; do not expose a public checker-replacement API.
    with pytest.raises(FinlandSourceFormulaAccountInvalid, match="correspond|recheck"):
        _source_formula_result_from_checked_subject_impl(
            amendment_id=capture.amendment_id,
            parent_id=capture.parent_id,
            acquisition=capture.acquisition,
            parse_result=capture.parse_result,
            receiving_agreement=capture.receiving_agreement,
            eligibility_agreement=capture.eligibility_agreement,
            selected_terminal=capture.selected_terminal,
            _check_denominator=foreign_positive_denominator,
        )


def test_checked_subject_foreign_eligibility_return_fails_correspondence(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    capture = capture_checked_subject_products(
        monkeypatch, "2026/87", "2023/127", ("3", "4")
    )
    foreign = capture_checked_subject_products(
        monkeypatch, "2026/100", "2024/716", ("1",)
    )

    def foreign_positive_eligibility(
        account: FinlandExactWholeSectionReplaceEligibilityAccount,
        *,
        denominator: SourceExpressionDenominatorAccount,
        receiving_relation_root: str,
        selection_disposition: FinlandParserDenominatorSelectionDisposition,
        affecting_work_id: str,
        affected_work_id: str,
    ) -> FinlandParserDenominatorEligibilityAgreement:
        assert type(account) is FinlandExactWholeSectionReplaceEligibilityAccount
        return foreign.eligibility_agreement

    with pytest.raises(FinlandSourceFormulaAccountInvalid, match="correspond|recheck"):
        _source_formula_result_from_checked_subject_impl(
            amendment_id=capture.amendment_id,
            parent_id=capture.parent_id,
            acquisition=capture.acquisition,
            parse_result=capture.parse_result,
            receiving_agreement=capture.receiving_agreement,
            eligibility_agreement=capture.eligibility_agreement,
            selected_terminal=capture.selected_terminal,
            _check_eligibility=foreign_positive_eligibility,
        )


@pytest.mark.parametrize("extra", ("action", "expression", "residual", "overflow"))
def test_checked_subject_incomplete_denominator_footing_keeps_negative_formula(
    extra: str,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    capture = capture_checked_subject_products(
        monkeypatch, "2026/87", "2023/127", ("3", "4")
    )
    original = capture.parse_result.source_expression_denominator
    assert type(original) is SourceExpressionDenominatorAccount
    denominator = _denominator_with_footing_extra(original, extra=extra)
    if extra == "overflow":
        assert denominator.expression_count == MAX_RETAINED_EXPRESSIONS + 1
    parse_result, receiving, eligibility, selected = _checked_agreements_for_denominator(
        capture,
        denominator,
    )
    # Earlier checkers admit the synthetic eligible-bearing account.
    assert type(receiving) is FinlandParserDenominatorReceivingAgreement
    assert type(eligibility) is FinlandParserDenominatorEligibilityAgreement
    assert type(selected) is EligibleExactWholeSectionReplace
    population = capture.parse_result.source_expression_population
    assert type(population) is SourceExpressionPopulation
    validate_source_expression_population(population)
    parse_with_population = dataclasses.replace(
        parse_result,
        source_expression_population=population,
    )
    formula = _source_formula_result_from_checked_subject(
        amendment_id=capture.amendment_id,
        parent_id=capture.parent_id,
        acquisition=capture.acquisition,
        parse_result=parse_with_population,
        receiving_agreement=receiving,
        eligibility_agreement=eligibility,
        selected_terminal=selected,
    )
    assert formula.account.disposition is (
        FinlandPhysicalOccurrenceDisposition.SOURCE_FORMULA_PROFILE_MISMATCH
    )
    assert "footing" in formula.account.detail


def test_checked_subject_coherent_population_draft_mismatch_keeps_negative(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    capture = capture_checked_subject_products(
        monkeypatch, "2026/87", "2023/127", ("3", "4")
    )
    population = capture.parse_result.source_expression_population
    assert type(population) is SourceExpressionPopulation
    (record,) = population.expressions
    mismatched_record = dataclasses.replace(
        record,
        witness_rule_id=record.witness_rule_id + ".coherent-mismatch",
    )
    mismatched_population = dataclasses.replace(
        population,
        expressions=(mismatched_record,),
        observed_expressions=(mismatched_record,),
    )
    validate_source_expression_population(mismatched_population)
    assert mismatched_population.request.expected_labels == capture.labels
    parse_result = dataclasses.replace(
        capture.parse_result,
        source_expression_population=mismatched_population,
    )
    formula = _source_formula_result_from_checked_subject(
        amendment_id=capture.amendment_id,
        parent_id=capture.parent_id,
        acquisition=capture.acquisition,
        parse_result=parse_result,
        receiving_agreement=capture.receiving_agreement,
        eligibility_agreement=capture.eligibility_agreement,
        selected_terminal=capture.selected_terminal,
    )
    assert formula.account.disposition is (
        FinlandPhysicalOccurrenceDisposition.SOURCE_FORMULA_PROFILE_MISMATCH
    )
    assert "population record" in formula.account.detail


def test_checked_subject_non_grammar_parser_frame_refuses_positive_handoff(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    capture = capture_checked_subject_products(
        monkeypatch, "2026/87", "2023/127", ("3", "4")
    )
    positive = _source_formula_result_from_checked_subject(
        amendment_id=capture.amendment_id,
        parent_id=capture.parent_id,
        acquisition=capture.acquisition,
        parse_result=capture.parse_result,
        receiving_agreement=capture.receiving_agreement,
        eligibility_agreement=capture.eligibility_agreement,
        selected_terminal=capture.selected_terminal,
    )
    assert positive.account.disposition is FinlandPhysicalOccurrenceDisposition.VERIFIED

    fallback_parse_result = dataclasses.replace(
        capture.parse_result,
        parser_lane="grammar_declined",
    )
    assert (
        fallback_parse_result.source_expression_denominator
        is capture.parse_result.source_expression_denominator
    )
    with pytest.raises(
        FinlandSourceFormulaAccountInvalid,
        match="actual parser frame must be grammar_owned with no parse error",
    ):
        _source_formula_result_from_checked_subject(
            amendment_id=capture.amendment_id,
            parent_id=capture.parent_id,
            acquisition=capture.acquisition,
            parse_result=fallback_parse_result,
            receiving_agreement=capture.receiving_agreement,
            eligibility_agreement=capture.eligibility_agreement,
            selected_terminal=capture.selected_terminal,
        )


@pytest.mark.parametrize("parse_error", ("retained compiler failure", ""))
def test_checked_subject_parse_error_frame_refuses_positive_handoff(
    parse_error: str,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    capture = capture_checked_subject_products(
        monkeypatch, "2026/87", "2023/127", ("3", "4")
    )
    positive = _source_formula_result_from_checked_subject(
        amendment_id=capture.amendment_id,
        parent_id=capture.parent_id,
        acquisition=capture.acquisition,
        parse_result=capture.parse_result,
        receiving_agreement=capture.receiving_agreement,
        eligibility_agreement=capture.eligibility_agreement,
        selected_terminal=capture.selected_terminal,
    )
    assert positive.account.disposition is FinlandPhysicalOccurrenceDisposition.VERIFIED

    failed_parse_result = dataclasses.replace(
        capture.parse_result,
        parse_error=parse_error,
    )
    assert (
        failed_parse_result.source_expression_denominator
        is capture.parse_result.source_expression_denominator
    )
    with pytest.raises(
        FinlandSourceFormulaAccountInvalid,
        match="actual parser frame must be grammar_owned with no parse error",
    ):
        _source_formula_result_from_checked_subject(
            amendment_id=capture.amendment_id,
            parent_id=capture.parent_id,
            acquisition=capture.acquisition,
            parse_result=failed_parse_result,
            receiving_agreement=capture.receiving_agreement,
            eligibility_agreement=capture.eligibility_agreement,
            selected_terminal=capture.selected_terminal,
        )


@pytest.mark.parametrize(
    ("amendment_id", "parent_id", "labels"),
    (
        ("2026/87", "2023/127", ("3", "4")),
        ("2026/100", "2024/716", ("1",)),
    ),
)
def test_requested_process_uses_checked_subject_once_without_profile_forwarding(
    amendment_id: str,
    parent_id: str,
    labels: tuple[str, ...],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    if not _farchive_available():
        pytest.skip("data/finlex.farchive not present; skipping requested process path")

    explicit_control = capture_checked_subject_products(
        monkeypatch, amendment_id, parent_id, labels
    )
    assert explicit_control.parse_count == 1
    selection = explicit_control.acquisition.operative_clause_selection
    assert type(selection) is FinlandOperativeClauseSelection
    explicit_request = _formula_request(amendment_id, parent_id)
    parser_evidence = explicit_control.parse_result.parser_evidence
    population = explicit_control.parse_result.source_expression_population
    assert type(parser_evidence) is ClauseParserEvidenceTape
    assert type(population) is SourceExpressionPopulation
    explicit_formula = build_finland_source_formula_occurrence_result(
        request=explicit_request,
        amendment_id=amendment_id,
        parent_id=parent_id,
        raw_bytes=explicit_control.acquisition.source_model.source_bytes,
        source_witness=explicit_control.acquisition.source_witness_projection.record,
        selection=selection,
        parser_evidence=parser_evidence,
        source_expression_population=population,
    )
    assert (
        explicit_formula.account.disposition
        is FinlandPhysicalOccurrenceDisposition.VERIFIED
    )
    explicit_member = member_effect_compile_inputs_from_formula_products(
        request=explicit_request,
        formula_account=explicit_formula.account,
        source_expression_population=population,
        raw_bytes=explicit_control.acquisition.source_model.source_bytes,
        source_witness=explicit_control.acquisition.source_witness_projection.record,
        selection=selection,
        parser_evidence=parser_evidence,
    )
    private_control = _member_effect_compile_inputs_from_checked_subject(
        amendment_id=explicit_control.amendment_id,
        parent_id=explicit_control.parent_id,
        acquisition=explicit_control.acquisition,
        parse_result=explicit_control.parse_result,
        receiving_agreement=explicit_control.receiving_agreement,
        eligibility_agreement=explicit_control.eligibility_agreement,
        selected_terminal=explicit_control.selected_terminal,
    )
    assert private_control.formula_account.evidence_root == (
        explicit_member.formula_account.evidence_root
    )

    captured_parse_kwargs: list[dict[str, Any]] = []
    checked_helper_calls: list[dict[str, Any]] = []
    real_parse_clause = process_pipeline.parse_clause
    real_checked_helper = (
        process_pipeline._route_checked_subject_member_effect_compile_inputs
    )

    def capture_parse(*args: Any, **kwargs: Any) -> Any:
        captured_parse_kwargs.append(dict(kwargs))
        return real_parse_clause(*args, **kwargs)

    def capture_checked_helper(**kwargs: Any) -> FinlandMemberEffectCompileInputs:
        checked_helper_calls.append(dict(kwargs))
        return real_checked_helper(**kwargs)

    monkeypatch.setattr(process_pipeline, "parse_clause", capture_parse)
    monkeypatch.setattr(
        process_pipeline,
        "_route_checked_subject_member_effect_compile_inputs",
        capture_checked_helper,
    )
    run = _run_process(amendment_id, parent_id, request_present=True)
    assert len(captured_parse_kwargs) == 1
    assert "source_expression_request" not in captured_parse_kwargs[0]
    assert len(checked_helper_calls) == 1
    helper_kwargs = checked_helper_calls[0]
    assert type(helper_kwargs["acquisition"]) is ProcessAcquisitionResult
    assert type(helper_kwargs["parse_result"]) is ClauseParseResult
    assert type(helper_kwargs["receiving_agreement"]) is (
        FinlandParserDenominatorReceivingAgreement
    )
    assert type(helper_kwargs["eligibility_agreement"]) is (
        FinlandParserDenominatorEligibilityAgreement
    )
    assert type(helper_kwargs["selected_terminal"]) is EligibleExactWholeSectionReplace
    assert helper_kwargs["acquisition"] is not explicit_control.acquisition
    assert len(run.formula_results) == 1
    assert run.formula_results[0].request == _formula_request(amendment_id, parent_id)
    assert (
        run.formula_results[0].account.disposition
        is FinlandPhysicalOccurrenceDisposition.VERIFIED
    )
    assert (
        run.formula_results[0].account.evidence_root
        == explicit_member.formula_account.evidence_root
    )
    assert len(run.member_effect_populations) == 1
    check_finland_amendment_member_effect_population(
        run.member_effect_populations[0]
    )
    explicit_population = observe_finland_member_effect_population(
        member_effect_inputs=explicit_member,
        source_model=explicit_control.acquisition.source_model,
    )
    check_finland_amendment_member_effect_population(explicit_population)
    assert (
        run.member_effect_populations[0].population_root
        == explicit_population.population_root
    )
    run_eligibility = run.eligibility[0]
    assert type(run_eligibility) is FinlandParserDenominatorEligibilityAgreement
    assert run_eligibility.account is not None
    assert (
        run_eligibility.account.terminals
        == helper_kwargs["eligibility_agreement"].account.terminals
    )


def test_requested_process_substituted_unavailable_eligibility_withholds_occurrence(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    if not _farchive_available():
        pytest.skip("data/finlex.farchive not present; skipping requested process path")

    positive = _run_process("2026/87", "2023/127", request_present=True)
    assert (
        positive.formula_results[0].account.disposition
        is FinlandPhysicalOccurrenceDisposition.VERIFIED
    )
    assert len(positive.member_effect_populations) == 1

    original_eligibility = (
        process_pipeline.check_finland_parser_denominator_eligibility
    )

    def no_eligible(*args: Any, **kwargs: Any) -> Any:
        agreement = original_eligibility(*args, **kwargs)
        assert type(agreement) is FinlandParserDenominatorEligibilityAgreement
        rewritten_terminals = tuple(
            ExactWholeSectionReplaceEligibilityUnavailable(
                source_order=terminal.source_order,
                unit_kind=FinlandEligibilityUnitKind.EXPRESSION,
                unit_count=terminal.unit_count,
                source_unit_root=terminal.source_unit_root,
                reason=(
                    FinlandExactWholeSectionReplaceUnavailableReason
                    .MEMBER_LABELS_UNAVAILABLE
                ),
            )
            if type(terminal) is EligibleExactWholeSectionReplace
            else terminal
            for terminal in agreement.account.terminals
        )
        rewritten_account = dataclasses.replace(
            agreement.account,
            terminals=rewritten_terminals,
        )
        return FinlandParserDenominatorEligibilityAgreement(account=rewritten_account)

    def forbidden_checked_helper(**_kwargs: Any) -> Never:
        raise AssertionError("checked member helper must not run without eligible terminal")

    monkeypatch.setattr(
        process_pipeline,
        "check_finland_parser_denominator_eligibility",
        no_eligible,
    )
    monkeypatch.setattr(
        process_pipeline,
        "_route_checked_subject_member_effect_compile_inputs",
        forbidden_checked_helper,
    )
    run = _run_process("2026/87", "2023/127", request_present=True)
    assert len(run.formula_results) == 1
    assert run.formula_results[0].request == _formula_request("2026/87", "2023/127")
    assert (
        run.formula_results[0].account.disposition
        is FinlandPhysicalOccurrenceDisposition.SOURCE_OCCURRENCE_WITHHELD
    )
    assert "no eligible exact whole-section Replace source subject" in (
        run.formula_results[0].account.detail
    )
    assert run.member_effect_populations == ()
    assert type(run.eligibility[0]) is FinlandParserDenominatorEligibilityAgreement
    assert all(
        type(terminal) is not EligibleExactWholeSectionReplace
        for terminal in run.eligibility[0].account.terminals
    )


def test_requested_process_retains_source_compilation_negative_history_account(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Unavailable eligibility reaches process history with acquired provenance."""

    if not _farchive_available():
        pytest.skip("data/finlex.farchive not present; skipping requested process path")

    original_eligibility = (
        process_pipeline.check_finland_parser_denominator_eligibility
    )

    def no_eligible(*args: Any, **kwargs: Any) -> Any:
        agreement = original_eligibility(*args, **kwargs)
        assert type(agreement) is FinlandParserDenominatorEligibilityAgreement
        rewritten_terminals = tuple(
            ExactWholeSectionReplaceEligibilityUnavailable(
                source_order=terminal.source_order,
                unit_kind=FinlandEligibilityUnitKind.EXPRESSION,
                unit_count=terminal.unit_count,
                source_unit_root=terminal.source_unit_root,
                reason=(
                    FinlandExactWholeSectionReplaceUnavailableReason
                    .MEMBER_LABELS_UNAVAILABLE
                ),
            )
            if type(terminal) is EligibleExactWholeSectionReplace
            else terminal
            for terminal in agreement.account.terminals
        )
        rewritten_account = dataclasses.replace(
            agreement.account,
            terminals=rewritten_terminals,
        )
        return FinlandParserDenominatorEligibilityAgreement(account=rewritten_account)

    def forbidden_checked_helper(**_kwargs: Any) -> Never:
        raise AssertionError("checked member helper must not run without eligible terminal")

    monkeypatch.setattr(
        process_pipeline,
        "check_finland_parser_denominator_eligibility",
        no_eligible,
    )
    monkeypatch.setattr(
        process_pipeline,
        "_route_checked_subject_member_effect_compile_inputs",
        forbidden_checked_helper,
    )
    run = _run_process("2026/87", "2023/127", request_present=True)
    assert type(run.result) is FinlandProcessPhaseResult
    assert len(run.result.source_compilation_history_accounts) == 1
    account = run.result.source_compilation_history_accounts[0]
    provenance = account.source_compilation_provenance
    assert provenance is not None
    corpus = get_corpus()
    acquired = corpus.read_source("2026/87")
    assert acquired is not None
    assert provenance.acquired_revision_root == (
        "sha256:" + hashlib.sha256(acquired).hexdigest()
    )
    assert provenance.affecting_work_id == "2026/87"
    assert provenance.affected_work_id == "2023/127"
    assert provenance.unit_rows
    assert all(
        type(row.disposition) is TimelineSourceCompilationSourceNegativeArm
        for row in provenance.unit_rows
    )
    unresolved = tuple(
        terminal
        for terminal in account.member_terminals
        if type(terminal) is TimelineRequiredEffectUnresolvedInput
    )
    assert unresolved
    assert all(
        terminal.source_terminal_kind
        is TimelineHistoryInputSourceTerminalKind.SOURCE_COMPILATION_UNIT_UNRESOLVED
        for terminal in unresolved
    )
    assert type(check_timeline_complete_history_input_account(account)) is (
        TimelineCompleteHistoryInputAgreement
    )
    assert run.result.checked_transition_history_evidence == ()
    assert run.member_effect_populations == ()


def test_source_compilation_adapter_refuses_forged_acquired_revision_bytes(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Acquired revision root must join the receiving XML hash, not a forge."""

    from lawvm.finland.checked_transition_history_ingress import (
        adapt_finland_source_compilation_eligibility_negatives_to_history_input,
    )

    capture = capture_checked_subject_products(
        monkeypatch, "2026/87", "2023/127", ("3", "4")
    )
    eligibility = capture.eligibility_agreement.account
    unavailable_terminals = tuple(
        ExactWholeSectionReplaceEligibilityUnavailable(
            source_order=terminal.source_order,
            unit_kind=FinlandEligibilityUnitKind.EXPRESSION,
            unit_count=terminal.unit_count,
            source_unit_root=terminal.source_unit_root,
            reason=(
                FinlandExactWholeSectionReplaceUnavailableReason
                .MEMBER_LABELS_UNAVAILABLE
            ),
        )
        if type(terminal) is EligibleExactWholeSectionReplace
        else terminal
        for terminal in eligibility.terminals
    )
    negative_account = dataclasses.replace(
        eligibility,
        terminals=unavailable_terminals,
    )
    denominator = (
        capture.receiving_agreement.relation.received_denominator
    )
    assert type(denominator) is SourceExpressionDenominatorAccount
    with pytest.raises(ValueError, match="acquired revision differs"):
        adapt_finland_source_compilation_eligibility_negatives_to_history_input(
            eligibility_account=negative_account,
            receiving_relation=capture.receiving_agreement.relation,
            acquired_source_bytes=b"<forged/>",
            denominator=denominator,
        )


@pytest.mark.parametrize(
    "mode",
    (
        "omit",
        "weight_plus_one",
        "single_row_weight_inflation",
        "foreign_acquired_root",
        "equal_weight_duplicate",
        "overflow_category_swap",
    ),
)
def test_process_refuses_altered_source_compilation_adapter_returns(
    monkeypatch: pytest.MonkeyPatch,
    mode: str,
) -> None:
    """Process independently reconstructs and refuses forged adapter custody."""

    if not _farchive_available():
        pytest.skip("data/finlex.farchive not present; skipping requested process path")

    from lawvm.core.timeline_results import (
        TimelineSourceCompilationActionOverflowMetadata,
        TimelineSourceCompilationProvenanceRoots,
        TimelineSourceCompilationSourceNegativeArm,
        TimelineSourceCompilationUnitRow,
    )
    from lawvm.finland import checked_transition_history_ingress as ingress
    from lawvm.finland.checked_transition_history_ingress import (
        adapt_finland_source_compilation_eligibility_negatives_to_history_input,
    )

    original_eligibility = (
        process_pipeline.check_finland_parser_denominator_eligibility
    )
    real_adapt = adapt_finland_source_compilation_eligibility_negatives_to_history_input

    def no_eligible(*args: Any, **kwargs: Any) -> Any:
        agreement = original_eligibility(*args, **kwargs)
        assert type(agreement) is FinlandParserDenominatorEligibilityAgreement
        rewritten_terminals = tuple(
            ExactWholeSectionReplaceEligibilityUnavailable(
                source_order=terminal.source_order,
                unit_kind=FinlandEligibilityUnitKind.EXPRESSION,
                unit_count=terminal.unit_count,
                source_unit_root=terminal.source_unit_root,
                reason=(
                    FinlandExactWholeSectionReplaceUnavailableReason
                    .MEMBER_LABELS_UNAVAILABLE
                ),
            )
            if type(terminal) is EligibleExactWholeSectionReplace
            else terminal
            for terminal in agreement.account.terminals
        )
        rewritten_account = dataclasses.replace(
            agreement.account,
            terminals=rewritten_terminals,
        )
        return FinlandParserDenominatorEligibilityAgreement(account=rewritten_account)

    def forged_adapt(**kwargs: Any) -> Any:
        honest = real_adapt(**kwargs)
        assert honest is not None
        provenance = honest.source_compilation_provenance
        assert provenance is not None
        if mode == "omit":
            return None
        if mode == "weight_plus_one":
            first = provenance.unit_rows[0]
            assert type(first.disposition) is TimelineSourceCompilationSourceNegativeArm
            duplicate = TimelineSourceCompilationUnitRow(
                source_unit_root=first.source_unit_root,
                eligibility_terminal_root=(
                    "sha256:" + ("ab" * 32)
                ),
                represented_unit_count=first.represented_unit_count,
                disposition=TimelineSourceCompilationSourceNegativeArm(
                    history_terminal_root=first.disposition.history_terminal_root,
                    upstream_negative_root=first.disposition.upstream_negative_root,
                ),
            )
            # Inflated weight via an extra coherent-looking row is refused
            # before Core accepts the malformed account; force provenance
            # rebuild through from_terminals by cloning honest then patching
            # retained count through a rebuilt provenance carrier.
            forged_provenance = TimelineSourceCompilationProvenanceRoots(
                affecting_work_id=provenance.affecting_work_id,
                affected_work_id=provenance.affected_work_id,
                acquired_revision_root=provenance.acquired_revision_root,
                denominator_account_root=provenance.denominator_account_root,
                receiving_relation_root=provenance.receiving_relation_root,
                eligibility_account_root=provenance.eligibility_account_root,
                unit_rows=provenance.unit_rows + (duplicate,),
                expression_overflow=provenance.expression_overflow,
                residual_overflow=provenance.residual_overflow,
                action_overflow=provenance.action_overflow,
            )
            return dataclasses.replace(
                honest,
                source_compilation_provenance=forged_provenance,
            )
        if mode == "single_row_weight_inflation":
            # Stronger than duplicate-row: one coherent row whose represented
            # weight alone differs from independent reconstruction.
            first = provenance.unit_rows[0]
            inflated = TimelineSourceCompilationUnitRow(
                source_unit_root=first.source_unit_root,
                eligibility_terminal_root=first.eligibility_terminal_root,
                represented_unit_count=first.represented_unit_count + 1,
                disposition=first.disposition,
            )
            forged_provenance = TimelineSourceCompilationProvenanceRoots(
                affecting_work_id=provenance.affecting_work_id,
                affected_work_id=provenance.affected_work_id,
                acquired_revision_root=provenance.acquired_revision_root,
                denominator_account_root=provenance.denominator_account_root,
                receiving_relation_root=provenance.receiving_relation_root,
                eligibility_account_root=provenance.eligibility_account_root,
                unit_rows=(inflated, *provenance.unit_rows[1:]),
                expression_overflow=provenance.expression_overflow,
                residual_overflow=provenance.residual_overflow,
                action_overflow=provenance.action_overflow,
            )
            return dataclasses.replace(
                honest,
                source_compilation_provenance=forged_provenance,
            )
        if mode == "foreign_acquired_root":
            forged_provenance = TimelineSourceCompilationProvenanceRoots(
                affecting_work_id=provenance.affecting_work_id,
                affected_work_id=provenance.affected_work_id,
                acquired_revision_root="sha256:" + ("ff" * 32),
                denominator_account_root=provenance.denominator_account_root,
                receiving_relation_root=provenance.receiving_relation_root,
                eligibility_account_root=provenance.eligibility_account_root,
                unit_rows=provenance.unit_rows,
                expression_overflow=provenance.expression_overflow,
                residual_overflow=provenance.residual_overflow,
                action_overflow=provenance.action_overflow,
            )
            return dataclasses.replace(
                honest,
                source_compilation_provenance=forged_provenance,
            )
        if mode == "equal_weight_duplicate":
            first = provenance.unit_rows[0]
            duplicate = TimelineSourceCompilationUnitRow(
                source_unit_root=first.source_unit_root,
                eligibility_terminal_root=first.eligibility_terminal_root,
                represented_unit_count=first.represented_unit_count,
                disposition=first.disposition,
            )
            forged_provenance = TimelineSourceCompilationProvenanceRoots(
                affecting_work_id=provenance.affecting_work_id,
                affected_work_id=provenance.affected_work_id,
                acquired_revision_root=provenance.acquired_revision_root,
                denominator_account_root=provenance.denominator_account_root,
                receiving_relation_root=provenance.receiving_relation_root,
                eligibility_account_root=provenance.eligibility_account_root,
                unit_rows=(first, duplicate),
                expression_overflow=provenance.expression_overflow,
                residual_overflow=provenance.residual_overflow,
                action_overflow=provenance.action_overflow,
            )
            return dataclasses.replace(
                honest,
                source_compilation_provenance=forged_provenance,
            )
        assert mode == "overflow_category_swap"
        from lawvm.core.timeline_results import TimelineSourceCompilationCountedOverflow

        # Hold original bodies fixed and swap in a coherent nonzero overflow
        # commitment that independent reconstruction from the denominator
        # cannot produce.
        forged_expression_overflow = TimelineSourceCompilationCountedOverflow(
            original_overflow_root="sha256:" + ("11" * 32),
            omitted_count=1,
            omitted_digest="sha256:" + ("22" * 32),
        )
        forged_provenance = TimelineSourceCompilationProvenanceRoots(
            affecting_work_id=provenance.affecting_work_id,
            affected_work_id=provenance.affected_work_id,
            acquired_revision_root=provenance.acquired_revision_root,
            denominator_account_root=provenance.denominator_account_root,
            receiving_relation_root=provenance.receiving_relation_root,
            eligibility_account_root=provenance.eligibility_account_root,
            unit_rows=provenance.unit_rows,
            expression_overflow=forged_expression_overflow,
            residual_overflow=provenance.residual_overflow,
            action_overflow=TimelineSourceCompilationActionOverflowMetadata(
                action_overflow_root=provenance.action_overflow.action_overflow_root
            ),
        )
        return dataclasses.replace(
            honest,
            source_compilation_provenance=forged_provenance,
        )

    monkeypatch.setattr(
        process_pipeline,
        "check_finland_parser_denominator_eligibility",
        no_eligible,
    )
    monkeypatch.setattr(
        ingress,
        "adapt_finland_source_compilation_eligibility_negatives_to_history_input",
        forged_adapt,
    )
    with pytest.raises(SelectedCompilerSourceCompilationFailure) as raised:
        _run_process("2026/87", "2023/127", request_present=True)
    cause = raised.value.__cause__
    assert cause is not None
    assert type(cause) in (ValueError, TypeError, RuntimeError)
    assert re.search(
        (
            "FI_SOURCE_COMPILATION_HISTORY_BINDING_REFUSED|"
            "eligibility_terminal_root values must be unique|"
            "source-compilation provenance"
        ),
        str(cause),
    )


@pytest.mark.parametrize(
    "disposition",
    (
        FinlandPhysicalOccurrenceDisposition.SOURCE_OCCURRENCE_WITHHELD,
        FinlandPhysicalOccurrenceDisposition.SOURCE_FORMULA_PROFILE_MISMATCH,
        FinlandPhysicalOccurrenceDisposition.SOURCE_ANCHOR_UNAVAILABLE,
        FinlandPhysicalOccurrenceDisposition.SOURCE_OCCURRENCE_RESOURCE_LIMIT,
    ),
)
def test_process_retains_eligible_pre_occurrence_construction_refusals_as_unresolved(
    monkeypatch: pytest.MonkeyPatch,
    disposition: FinlandPhysicalOccurrenceDisposition,
) -> None:
    """Eligible typed construction refusals retain unresolved history custody."""

    if not _farchive_available():
        pytest.skip("data/finlex.farchive not present; skipping requested process path")

    from lawvm.finland.source_revision_physical_occurrence import (
        build_finland_source_formula_occurrence_terminal_account,
    )

    real_helper = process_pipeline._route_checked_subject_member_effect_compile_inputs

    def refuse_construction(**kwargs: Any) -> Any:
        compile_inputs = real_helper(**kwargs)
        refused = build_finland_source_formula_occurrence_terminal_account(
            disposition=disposition,
            detail=f"synthetic eligible pre-occurrence refusal:{disposition.value}",
        )
        return dataclasses.replace(compile_inputs, formula_account=refused)

    monkeypatch.setattr(
        process_pipeline,
        "_route_checked_subject_member_effect_compile_inputs",
        refuse_construction,
    )
    run = _run_process("2026/87", "2023/127", request_present=True)
    assert type(run.result) is FinlandProcessPhaseResult
    assert len(run.result.source_formula_construction_accounts) == 1
    construction = run.result.source_formula_construction_accounts[0]
    assert construction.disposition is disposition
    assert run.result.checked_transition_history_evidence == ()
    assert len(run.result.source_compilation_history_accounts) == 1
    account = run.result.source_compilation_history_accounts[0]
    provenance = account.source_compilation_provenance
    assert provenance is not None
    assert provenance.retained_source_negative_count >= 1
    assert provenance.represented_unit_weight >= 1
    assert all(
        type(row.disposition) is TimelineSourceCompilationSourceNegativeArm
        for row in provenance.unit_rows
    )
    for row in provenance.unit_rows:
        row_disposition = row.disposition
        assert type(row_disposition) is TimelineSourceCompilationSourceNegativeArm
        assert row_disposition.upstream_negative_root == construction.evidence_root
        assert row_disposition.upstream_negative_root != row.eligibility_terminal_root
    unresolved = tuple(
        terminal
        for terminal in account.member_terminals
        if type(terminal) is TimelineRequiredEffectUnresolvedInput
    )
    assert unresolved
    assert all(
        terminal.source_terminal_kind
        is TimelineHistoryInputSourceTerminalKind.SOURCE_COMPILATION_UNIT_UNRESOLVED
        and terminal.compiled_occurrence_root is None
        and terminal.plan_member_ref is None
        and terminal.checked_transition_outcome_root is None
        and f"eligible_pre_occurrence_block:{disposition.value}"
        in terminal.reason_codes
        for terminal in unresolved
    )
    assert type(check_timeline_complete_history_input_account(account)) is (
        TimelineCompleteHistoryInputAgreement
    )


@pytest.mark.parametrize(
    (
        "selected_operation_count",
        "member_effect_inputs_present",
        "source_compilation_history_account_count",
        "draft_sink_requested",
        "expect_custody_loss",
        "expect_strip",
    ),
    [
        (1, False, 0, False, True, None),
        (1, False, 0, True, True, None),
        (1, True, 0, False, False, True),
        (1, True, 0, True, False, True),
        (1, False, 1, False, False, True),
        (1, False, 1, True, False, True),
        (1, True, 1, False, False, True),
        (0, False, 0, False, False, False),
    ],
)
def test_selected_partition_ordinary_routing_establishes_custody_first(
    selected_operation_count: int,
    member_effect_inputs_present: bool,
    source_compilation_history_account_count: int,
    draft_sink_requested: bool,
    expect_custody_loss: bool,
    expect_strip: bool | None,
) -> None:
    """Missing selected custody refuses; draft sinks stay draft-neutral on strip."""

    if expect_custody_loss:
        with pytest.raises(
            RuntimeError,
            match="FI_SELECTED_PARTITION_CUSTODY_LOSS",
        ):
            process_pipeline.route_selected_partition_ordinary_ops(
                selected_operation_count=selected_operation_count,
                member_effect_inputs_present=member_effect_inputs_present,
                source_compilation_history_account_count=(
                    source_compilation_history_account_count
                ),
                draft_sink_requested=draft_sink_requested,
            )
        return
    routing = process_pipeline.route_selected_partition_ordinary_ops(
        selected_operation_count=selected_operation_count,
        member_effect_inputs_present=member_effect_inputs_present,
        source_compilation_history_account_count=(
            source_compilation_history_account_count
        ),
        draft_sink_requested=draft_sink_requested,
    )
    assert routing.strip_selected_from_ordinary is expect_strip


def test_unregistered_whole_section_replace_reaches_checked_history(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Unregistered eligible Replace reaches checked-transition history.

    Pair ``2000/1021``→``1995/283`` stays outside maintained membership.
    Process still yields ``ParserOperationPartitionAgreement``. The selected
    operation is not an argument of ``compile_amendment_ops``. History
    receives the adapter's checked-transition account. The pre-occurrence
    source rebuild is not the history input. The subject has no intrinsic
    eId. That surface token does not contradict the seal and is not
    provision identity. Compiled lineage stays ``NOT_ASSERTED``.
    """

    if not _farchive_available():
        pytest.skip("data/finlex.farchive not present; skipping requested process path")

    import lawvm.finland.checked_transition_history_ingress as ingress
    from lawvm.core.timeline_results import TimelineCommittedVersionInput
    from lawvm.finland.compiled_exact_section_replace import (
        FinlandCompiledLineageStatus,
    )
    from lawvm.finland.compiler_source_selection.construct_process_handoff import (
        _MAINTAINED_SELECTED_FAMILY_REQUIREMENT_SETS,
        construct_selected_compiler_source_process_handoff,
        maintained_selected_family_requirement_set,
    )
    from lawvm.finland.compiler_source_selection.universe import (
        _W3A_REVIEWED_REVISION_POPULATION,
    )
    from lawvm.finland.parser_operation_partition_check import (
        ParserOperationPartitionAgreement,
    )
    from lawvm.finland.process_result_builder import (
        FinlandCheckedTransitionHistoryProcessEvidence,
    )
    from lawvm.finland.source_compilation_plan.amendment_vertical_unavailable import (
        OUTSIDE_SELECTED_FAMILY_COMPATIBILITY_FINDING_KIND,
    )
    from lawvm.finland.structural_replace_transition import TransitionApplied

    amendment_id = "2000/1021"
    parent_id = "1995/283"
    assert (
        maintained_selected_family_requirement_set(
            amendment_id=amendment_id, parent_id=parent_id
        )
        is None
    )
    assert (
        construct_selected_compiler_source_process_handoff(
            get_corpus(),
            amendment_id=amendment_id,
            parent_id=parent_id,
        )
        is None
    )
    registered_pairs = {
        (
            requirement_set.claim.amending_work_id,
            requirement_set.claim.affected_work_id,
        )
        for requirement_set in _MAINTAINED_SELECTED_FAMILY_REQUIREMENT_SETS
    }
    assert (amendment_id, parent_id) not in registered_pairs
    assert amendment_id not in {
        reviewed_amendment
        for _tip, reviewed_amendment in _W3A_REVIEWED_REVISION_POPULATION
    }

    real_compile = process_pipeline.compile_amendment_ops
    real_checked = ingress.adapt_finland_checked_transitions_to_history_input
    real_source = (
        ingress.adapt_finland_source_compilation_eligible_pre_occurrence_block_to_history_input
    )
    compiled_inputs: list[tuple[Any, ...]] = []
    adapter_returns: list[Any] = []
    adapter_calls = {"checked": 0, "source": 0}

    def observe_compile(state: Any, ops: list[Any], *args: Any, **kwargs: Any) -> Any:
        compiled_inputs.append(tuple(ops))
        return real_compile(state, ops, *args, **kwargs)

    def observe_checked(*args: Any, **kwargs: Any) -> Any:
        adapter_calls["checked"] += 1
        account = real_checked(*args, **kwargs)
        adapter_returns.append(account)
        return account

    def observe_source(*args: Any, **kwargs: Any) -> Any:
        adapter_calls["source"] += 1
        return real_source(*args, **kwargs)

    monkeypatch.setattr(process_pipeline, "compile_amendment_ops", observe_compile)
    monkeypatch.setattr(
        ingress,
        "adapt_finland_checked_transitions_to_history_input",
        observe_checked,
    )
    monkeypatch.setattr(
        ingress,
        "adapt_finland_source_compilation_eligible_pre_occurrence_block_to_history_input",
        observe_source,
    )
    run = _run_process(
        amendment_id,
        parent_id,
        request_present=False,
    )
    assert type(run.result) is FinlandProcessPhaseResult
    assert run.result.source_compilation_history_accounts == ()
    assert adapter_calls == {"checked": 1, "source": 0}
    assert len(adapter_returns) == 1
    assert len(run.result.source_formula_construction_accounts) == 1
    assert (
        run.result.source_formula_construction_accounts[0].disposition
        is FinlandPhysicalOccurrenceDisposition.VERIFIED
    )
    assert any(
        finding.kind == OUTSIDE_SELECTED_FAMILY_COMPATIBILITY_FINDING_KIND
        for finding in run.result.findings()
    )
    assert len(run.result.checked_transition_history_evidence) == 1
    evidence = run.result.checked_transition_history_evidence[0]
    assert type(evidence) is FinlandCheckedTransitionHistoryProcessEvidence
    assert evidence.executes_operations is False
    assert evidence.account is adapter_returns[0]
    bodies = evidence.ingress.transition_bodies
    assert bodies is not None
    dispositions = bodies.consumer_result.dispositions
    assert len(dispositions) == 1
    (disposition,) = dispositions
    from lawvm.finland.structural_replace_transition_consumer import (
        ReplaceSuccessorInput,
    )

    assert type(disposition) is ReplaceSuccessorInput
    owned_outcome_root = disposition.outcome_root
    history_terminals = tuple(
        terminal
        for terminal in evidence.account.member_terminals
        if type(terminal) is TimelineCommittedVersionInput
    )
    assert len(history_terminals) == 1
    (history_terminal,) = history_terminals
    assert history_terminal.checked_transition_outcome_root == owned_outcome_root
    assert history_terminal.checked_transition_outcome_root
    computations = bodies.checked_population.population.computations
    assert len(computations) == 1
    (computation,) = computations
    assert type(computation.result) is TransitionApplied
    assert computation.result.reason_codes == ()
    assert history_terminal.checked_postcondition_root == (
        disposition.checked_postcondition_root
    )
    subject_eid = computation.subject.construction.payload.attrs.get("eId")
    assert type(subject_eid) is not str or not subject_eid.strip()
    assert (
        computation.subject.compiled_occurrence.source_claims.lineage
        is FinlandCompiledLineageStatus.NOT_ASSERTED
    )
    assert "eId" not in computation.result.outcome.detail
    assert "identity" not in computation.result.outcome.detail.lower()
    partitions = cast(Any, run.result).parser_operation_partition_results
    assert len(partitions) == 1
    partition = partitions[0]
    assert type(partition) is ParserOperationPartitionAgreement
    assert partition.selected_operations
    assert compiled_inputs
    assert all(
        all(selected is not compiled for compiled in compiled_ops)
        for compiled_ops in compiled_inputs
        for selected in partition.selected_operations
    )


@pytest.mark.parametrize(
    ("amendment_id", "chapter", "section"),
    (
        ("2013/42", "10", "164"),
        ("2009/526", "14", "206"),
        ("2014/1230", "3", "53"),
        ("2016/701", "9", "128"),
    ),
)
def test_base_unique_chapter_scope_enrichment_partitions(
    amendment_id: str,
    chapter: str,
    section: str,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A unique section label is scoped to the same part/chapter and work pair."""

    if not _farchive_available():
        pytest.skip("data/finlex.farchive not present; skipping requested process path")

    from lawvm.finland.ops import (
        ScopeResolutionConfidence,
        ScopeResolutionSource,
    )
    from lawvm.finland.parser_operation_partition_check import (
        ParserOperationPartitionAgreement,
    )
    from lawvm.finland.process_result_builder import (
        FinlandCheckedCompiledExactSectionReplace,
        FinlandFixedDatePlanRouteAdmissionError,
    )
    from lawvm.core.ir import IRNode, IRNodeKind, LegalAddress
    from lawvm.core.timeline_results import (
        TimelineCommittedVersionInput,
        TimelineCompositionConsumerDisposition,
        TimelineCompositionMemberDisposition,
    )
    from lawvm.finland.effective_time_programme_consumption import (
        EffectiveTimeProgrammeStatus,
        EffectiveTimeProgrammeWithholdReason,
        select_owned_history_point_in_time,
    )
    from lawvm.finland.scope import (
        FINLAND_EXACT_PRESTATE_TRANSPARENT_WRAPPER_KINDS,
        checked_whole_section_replace_address,
    )
    from lawvm.finland.section_keys import extract_ir_sections, section_key_from_path
    from lawvm.finland.structural_replace_transition import TransitionApplied

    checked_calls: list[tuple[Any, Any, str, str]] = []
    real_check = process_pipeline._check_compiled_section_scope_partition

    def observe_check(
        handoff: Any,
        partition: Any,
        *,
        expected_affecting_work_id: str,
        expected_affected_work_id: str,
    ) -> None:
        checked_calls.append(
            (
                handoff,
                partition,
                expected_affecting_work_id,
                expected_affected_work_id,
            )
        )
        return real_check(
            handoff,
            partition,
            expected_affecting_work_id=expected_affecting_work_id,
            expected_affected_work_id=expected_affected_work_id,
        )

    monkeypatch.setattr(
        process_pipeline,
        "_check_compiled_section_scope_partition",
        observe_check,
    )
    run = _run_process(amendment_id, "2006/395")
    assert type(run.result) is FinlandProcessPhaseResult
    (partition,) = run.result.parser_operation_partition_results
    assert type(partition) is ParserOperationPartitionAgreement
    assert len(checked_calls) == 1
    handoff, checked_partition, affecting_work_id, affected_work_id = checked_calls[0]
    assert checked_partition is partition
    assert affecting_work_id == amendment_id
    assert affected_work_id == "2006/395"
    assert len(partition.selected_operations) == 1
    [normalized] = partition.evidence.inputs.normalization.ops
    assert normalized.lo is not None
    assert normalized.lo.target.path == (
        ("chapter", chapter),
        ("section", section),
    )
    assert normalized.scope_confidence is not None
    assert normalized.scope_confidence.tag == (
        "chapter_scope_from_base_unique_section"
    )
    assert (
        normalized.scope_confidence.source
        is ScopeResolutionSource.IMMUTABLE_BASE_IDENTITY
    )
    assert (
        normalized.scope_confidence.confidence
        is ScopeResolutionConfidence.INFERRED
    )
    assert normalized.scope_confidence.resolved_chapter == chapter

    evidence, = run.result.checked_transition_history_evidence
    assert evidence.account.affecting_work_id == amendment_id
    assert evidence.account.affected_work_id == "2006/395"
    committed = tuple(
        terminal
        for terminal in evidence.account.member_terminals
        if type(terminal) is TimelineCommittedVersionInput
    )
    assert len(committed) == 1
    (terminal,) = committed
    expected_target = checked_whole_section_replace_address(
        LegalAddress(path=(("section", section),)),
        handoff.account.scope_base,
    )
    assert expected_target is not None
    assert len(expected_target.path) == 3
    assert expected_target.path[-2:] == (("chapter", chapter), ("section", section))
    assert terminal.resolved_target_path == expected_target.path
    assert terminal.compiled_occurrence_root == terminal.input_unit_ref
    assert terminal.source_member_order == 0
    assert terminal.transition_instant
    assert terminal.landed_section.to_ir_node().label == section
    assert terminal.checked_postcondition_root == terminal.returned_afterstate_root
    output_section = extract_ir_sections(run.result.output.ir)[
        section_key_from_path(terminal.resolved_target_path)
    ]
    assert output_section.to_jsonable_dict() == terminal.landed_section.to_ir_node().to_jsonable_dict()
    assert evidence.account.unresolved_required_effect_terminal_count == 0
    assert evidence.wave_evidence.consumer_disposition is (
        TimelineCompositionConsumerDisposition.INSTALLED_CHANGED
    )
    assert tuple(member.disposition for member in evidence.wave_evidence.members) == (
        TimelineCompositionMemberDisposition.APPLIED,
    )
    transition_bodies = evidence.ingress.transition_bodies
    assert transition_bodies is not None
    (computation,) = transition_bodies.checked_population.population.computations
    assert type(computation.result) is TransitionApplied
    assert computation.result.reason_codes == ()

    # The source supplies a section reference only. The Part and Chapter are
    # taken from one unique immutable-base address, never from parser text.
    source_clause = partition.evidence.inputs.acquired_clause_text
    assert section in source_clause
    if amendment_id == "2013/42":
        assert "395/2006" in source_clause
        assert "10 luku" not in source_clause.lower()
        assert "osa" not in source_clause.lower()
        assert expected_target.path[0] == ("part", "3")

    def visible_children(node: IRNode) -> tuple[IRNode, ...]:
        visible: list[IRNode] = []
        for child in node.children:
            if child.kind.value in FINLAND_EXACT_PRESTATE_TRANSPARENT_WRAPPER_KINDS:
                visible.extend(visible_children(child))
            else:
                visible.append(child)
        return tuple(visible)

    def clone(node: IRNode) -> IRNode:
        return IRNode(
            kind=node.kind,
            label=node.label,
            text=node.text,
            attrs=node.attrs,
            children=tuple(clone(child) for child in node.children),
        )

    base = handoff.account.scope_base
    assert base is not None
    part = next(
        child
        for child in visible_children(base)
        if child.kind is IRNodeKind.PART
        and child.label == expected_target.path[0][1]
    )
    base_chapter = next(
        child
        for child in visible_children(part)
        if child.kind is IRNodeKind.CHAPTER and child.label == chapter
    )
    second_part = IRNode(
        kind=IRNodeKind.PART,
        label="999",
        children=(clone(base_chapter),),
    )
    duplicate_base = IRNode(
        kind=base.kind,
        label=base.label,
        text=base.text,
        attrs=base.attrs,
        children=base.children + (second_part,),
    )
    assert checked_whole_section_replace_address(
        LegalAddress(path=(("section", section),)),
        duplicate_base,
    ) is None
    assert not process_pipeline._base_unique_part_chapter_projection_matches(
        handoff.account.member_terminals[0],
        partition.selected_operations[0],
        scope_base=duplicate_base,
    )

    # The actual check rejects both a foreign affected-work expectation and a
    # duplicate section label in a second Part.
    with pytest.raises(FinlandFixedDatePlanRouteAdmissionError) as wrong_work:
        real_check(
            handoff,
            partition,
            expected_affecting_work_id=amendment_id,
            expected_affected_work_id="1995/283",
        )
    assert wrong_work.value.diagnostic_code == "FI_FIXED_DATE_PLAN_ROUTE_CHAPTER_SCOPE_MISMATCH"
    from types import SimpleNamespace

    duplicate_handoff = cast(
        FinlandCheckedCompiledExactSectionReplace,
        SimpleNamespace(
            account=SimpleNamespace(
                scope_base=duplicate_base,
                member_terminals=handoff.account.member_terminals,
                source_population=handoff.account.source_population,
            )
        ),
    )
    with pytest.raises(FinlandFixedDatePlanRouteAdmissionError) as duplicate_part_error:
        real_check(
            duplicate_handoff,
            partition,
            expected_affecting_work_id=amendment_id,
            expected_affected_work_id="2006/395",
        )
    assert duplicate_part_error.value.diagnostic_code == (
        "FI_FIXED_DATE_PLAN_ROUTE_CHAPTER_SCOPE_MISMATCH"
    )

    if amendment_id == "2013/42":
        # The archived payload omits its publisher eId. The checked local
        # consumer instead binds the full path and source occurrence; no
        # compiled-lineage claim is made. The whole-work programme remains
        # withheld, so its future selector must not serve this local result.
        from lawvm.finland.compiled_exact_section_replace import (
            FinlandCompiledLineageStatus,
        )

        computation, = transition_bodies.checked_population.population.computations
        assert computation.subject.construction.payload.attrs.get("eId") is None
        assert computation.subject.compiled_occurrence.source_claims.lineage is (
            FinlandCompiledLineageStatus.NOT_ASSERTED
        )
        assert terminal.landed_section.to_ir_node().attrs.get("eId") is None
        assert output_section.attrs.get("eId") is None
        consumption = evidence.programme_consumption
        assert consumption is not None
        assert consumption.programme_status is (
            EffectiveTimeProgrammeStatus.WITHHELD
        )
        assert consumption.withhold_reason is (
            EffectiveTimeProgrammeWithholdReason.PROGRAMME_WITHHELD
        )
        with pytest.raises(
            ValueError,
            match="selector requires the consumed history projection",
        ):
            select_owned_history_point_in_time(
                consumption,
                as_of=terminal.transition_instant,
                occurrence_id=terminal.compiled_occurrence_root,
            )

        def find_visible_path(
            node: IRNode,
            wanted: tuple[tuple[str, str], ...],
            prefix: tuple[tuple[str, str], ...] = (),
        ) -> IRNode | None:
            for child in node.children:
                next_prefix = prefix
                if child.kind.value not in FINLAND_EXACT_PRESTATE_TRANSPARENT_WRAPPER_KINDS:
                    if child.label is not None:
                        next_prefix = prefix + ((child.kind.value, child.label),)
                    else:
                        next_prefix = prefix
                if next_prefix == wanted:
                    return child
                found = find_visible_path(child, wanted, next_prefix)
                if found is not None:
                    return found
            return None

        output_ir = run.result.output.ir
        for sibling in ("163",):
            address = (
                expected_target.path[0],
                ("chapter", chapter),
                ("section", sibling),
            )
            before = find_visible_path(base, address)
            after = find_visible_path(output_ir, address)
            assert before is not None and after is not None
            assert before.to_jsonable_dict() == after.to_jsonable_dict()


def test_cross_expression_conjunction_does_not_contradict_single_section() -> None:
    """A ``ja`` before a single section is not that expression's member list."""

    if not _farchive_available():
        pytest.skip("data/finlex.farchive not present; skipping requested process path")

    from lawvm.finland.parser_denominator_eligibility import (
        ExactWholeSectionReplaceEligibilityContradicted,
        FinlandExactWholeSectionReplaceContradictionReason,
    )
    from lawvm.finland.parser_operation_partition_check import (
        ParserOperationOutsideFamilyAgreement,
    )

    run = _run_process("2006/1121", "2006/395")
    eligibility = run.eligibility[0]
    account = eligibility.account
    assert account is not None
    assert not any(
        type(terminal) is ExactWholeSectionReplaceEligibilityContradicted
        and terminal.reason
        is FinlandExactWholeSectionReplaceContradictionReason.CONJUNCTION_CARDINALITY
        for terminal in account.terminals
    )
    results = cast(Any, run.result).parser_operation_partition_results
    denominator = results[0].evidence.inputs.received_denominator
    expression = next(
        row
        for row in denominator.expressions
        if tuple(number.number for number in row.draft.numbers) == ("201",)
        and not row.draft.subreferences
    )
    assert expression.draft.last_separator_is_conjunction is False
    [partition] = results
    assert type(partition) is ParserOperationOutsideFamilyAgreement
    assert partition.normalized_operations


@pytest.mark.parametrize(
    (
        "amendment_id",
        "parent_id",
        "selected_count",
        "ordinary_count",
        "expected_version_source",
    ),
    (
        ("2006/1292", "2006/395", 1, 5, None),
        ("2016/945", "2006/395", 1, 2, "2016/69"),
        ("2013/985", "2008/878", 1, 2, "2011/1242"),
    ),
)
def test_mixed_selected_ordinary_partition_admits_named_scope_enrichments(
    amendment_id: str,
    parent_id: str,
    selected_count: int,
    ordinary_count: int,
    expected_version_source: str | None,
) -> None:
    """One selected whole-section Replace plus ordinary subreference families."""

    if not _farchive_available():
        pytest.skip("data/finlex.farchive not present; skipping requested process path")

    from lawvm.finland.parser_operation_partition_check import (
        ParserOperationPartitionAgreement,
    )

    run = _run_process(amendment_id, parent_id)
    [partition] = cast(Any, run.result).parser_operation_partition_results
    assert type(partition) is ParserOperationPartitionAgreement
    assert len(partition.selected_operations) == selected_count
    assert len(partition.ordinary_operations) == ordinary_count
    assert partition.selected_operations and partition.ordinary_operations
    normalized = partition.evidence.inputs.normalization.ops
    tags = {
        operation.scope_confidence.tag
        for operation in normalized
        if operation.scope_confidence is not None
    }
    assert tags & {
        "chapter_scope_from_base_unique_section",
        "chapter_scope_from_base_unique_descendant",
        "chapter_scope_carry_forward",
        "chapter_scope_from_cited_version_binding",
        "chapter_scope_from_cited_version_part_root",
    }
    descendant_scopes = tuple(
        operation
        for operation in normalized
        if operation.scope_confidence is not None
        and operation.scope_confidence.tag
        == "chapter_scope_from_base_unique_descendant"
    )
    assert all(
        operation.lo is not None
        and len(operation.lo.target.path) >= 2
        and operation.lo.target.path[0][0] == "part"
        and operation.lo.target.path[1][0] == "chapter"
        for operation in descendant_scopes
    )
    if amendment_id in {"2006/1292", "2016/945"}:
        assert descendant_scopes
    if expected_version_source is not None:
        assert any(
            operation.target_version_statute_id == expected_version_source
            for operation in normalized
        )


def test_full_part_chapter_scope_partition_is_sink_independent() -> None:
    """The typed full scope admission does not depend on an observer sink."""

    if not _farchive_available():
        pytest.skip("data/finlex.farchive not present; skipping requested process path")

    from lawvm.finland.parser_operation_partition_check import (
        ParserOperationPartitionAgreement,
    )

    run = _run_process("2006/1292", "2006/395", sink_present=False)
    [partition] = cast(Any, run.result).parser_operation_partition_results
    assert type(partition) is ParserOperationPartitionAgreement
    assert len(partition.selected_operations) == 1
    assert len(partition.ordinary_operations) == 5


def test_descendant_partition_recheck_joins_parent_base_and_process_input() -> None:
    from lawvm.core.promotion_chain_carriers.state_snapshot import ImmutableIRStateSnapshot
    from lawvm.finland.parser_operation_partition_check import (
        ParserOperationPartitionAgreement,
        ParserOperationPartitionCheckCode,
        ParserOperationPartitionDisagreement,
        check_parser_operation_partition,
        recheck_parser_operation_partition,
    )

    run = _run_process("2006/1292", "2006/395")
    result = run.result
    assert type(result) is FinlandProcessPhaseResult
    [partition] = result.parser_operation_partition_results
    assert type(partition) is ParserOperationPartitionAgreement
    evidence = partition.evidence
    inputs = evidence.inputs
    context = inputs.descendant_context
    assert context is not None
    base = ImmutableIRStateSnapshot(exclusively_owned_root=context.base_ir)
    live = ImmutableIRStateSnapshot(exclusively_owned_root=context.live_ir)
    assert type(recheck_parser_operation_partition(
        evidence, base_state=base, input_state=live, input_revision=context.live_revision,
    )) is ParserOperationPartitionAgreement

    different_live = dataclasses.replace(context.live_ir, text="different input")
    different_base = dataclasses.replace(context.base_ir, text="different base")
    for changed in (
        dataclasses.replace(context, base_ir=different_base),
        dataclasses.replace(context, live_ir=different_live),
        dataclasses.replace(context, live_revision=context.live_revision + 1),
    ):
        changed_inputs = dataclasses.replace(inputs, descendant_context=changed)
        # These contexts would prove the same scope labels in isolation.
        assert type(check_parser_operation_partition(
            inputs=changed_inputs, proposal=evidence.proposal,
        )) is ParserOperationPartitionAgreement
        assert recheck_parser_operation_partition(
            dataclasses.replace(evidence, inputs=changed_inputs),
            base_state=base, input_state=live, input_revision=context.live_revision,
        ) is None

    foreign_inputs = dataclasses.replace(
        inputs, descendant_context=dataclasses.replace(context, affected_work_id="2016/1397"),
    )
    assert type(check_parser_operation_partition(
        inputs=foreign_inputs, proposal=evidence.proposal,
    )) is ParserOperationPartitionDisagreement

    empty_live = dataclasses.replace(context.live_ir, children=())
    no_descendant = dataclasses.replace(
        inputs, descendant_context=dataclasses.replace(context, live_ir=empty_live),
    )
    refusal = check_parser_operation_partition(inputs=no_descendant, proposal=evidence.proposal)
    assert type(refusal) is ParserOperationPartitionDisagreement
    assert any(
        finding.code is ParserOperationPartitionCheckCode.NORMALIZED_OPERATION
        and finding.subject == "normalized_operations[0]"
        for finding in refusal.findings
    )


def test_full_part_chapter_scope_public_checker_rejects_shape_variants() -> None:
    """The public partition checker owns the full-shape rejection boundary."""

    if not _farchive_available():
        pytest.skip("data/finlex.farchive not present; skipping requested process path")

    from lawvm.finland.frontend_compile import _amendment_op_value_root
    from lawvm.finland.ops import (
        OpType,
        ScopeResolutionConfidence,
        ScopeResolutionSource,
    )
    from lawvm.finland.parser_operation_partition import (
        propose_parser_operation_partition,
    )
    from lawvm.finland.parser_operation_partition_check import (
        ParserOperationPartitionAgreement,
        ParserOperationPartitionCheckCode,
        ParserOperationPartitionDisagreement,
        check_parser_operation_partition,
    )

    run = _run_process("2006/1292", "2006/395")
    [partition] = cast(Any, run.result).parser_operation_partition_results
    assert type(partition) is ParserOperationPartitionAgreement
    inputs = partition.evidence.inputs
    stage = inputs.normalization
    original = stage.ops[0]
    assert original.lo is not None
    original_path = original.lo.target.path
    assert original_path == (
        ("part", "2"),
        ("chapter", "8"),
        ("section", "120"),
        ("subsection", "1"),
    )

    def with_target_path(path: tuple[tuple[str, str], ...]) -> Any:
        assert original.lo is not None
        mutated_lo = dataclasses.replace(
            original.lo,
            target=dataclasses.replace(original.lo.target, path=path),
        )
        return dataclasses.replace(original, lo=mutated_lo)

    def with_scope(
        *,
        source: ScopeResolutionSource,
        tag: str,
    ) -> Any:
        assert original.lo is not None
        scope = original.scope_confidence
        assert scope is not None
        mutated_scope = dataclasses.replace(
            scope,
            tag=tag,
            source=source,
            confidence=ScopeResolutionConfidence.INFERRED,
        )
        mutated_lo = dataclasses.replace(
            original.lo,
            provenance_tags=(tag,),
            scope_confidence=mutated_scope,
        )
        return dataclasses.replace(
            original,
            lo=mutated_lo,
            scope_provenance_tags=(tag,),
            scope_confidence=mutated_scope,
        )

    def check_mutation(mutated: Any) -> None:
        operations = (mutated, *stage.ops[1:])
        mutated_stage = dataclasses.replace(
            stage,
            ops=operations,
            normalized_operation_value_roots=tuple(
                _amendment_op_value_root(operation) for operation in operations
            ),
        )
        mutated_inputs = dataclasses.replace(inputs, normalization=mutated_stage)
        proposal = propose_parser_operation_partition(
            parse_result=mutated_stage.parse_result,
            original_product=mutated_stage.original_legal_operation_product,
            normalized_operations=mutated_stage.ops,
        )
        result = check_parser_operation_partition(
            inputs=mutated_inputs,
            proposal=proposal,
        )
        assert type(result) is ParserOperationPartitionDisagreement
        assert any(
            finding.code is ParserOperationPartitionCheckCode.NORMALIZED_OPERATION
            for finding in result.findings
        )

    # The complete descendant suffix is part of the admitted delta; neither
    # adding nor dropping a level is a local scope enrichment.
    check_mutation(with_target_path((*original_path, ("item", "1"))))
    check_mutation(with_target_path(original_path[:-1]))

    # A full part+chapter path is not admitted under an unrelated tag/source,
    # even when its labels and suffix otherwise have the right shape.
    check_mutation(
        with_scope(
            source=ScopeResolutionSource.IMMUTABLE_BASE_IDENTITY,
            tag="chapter_scope_from_base_unique_section",
        )
    )
    check_mutation(
        with_scope(
            source=ScopeResolutionSource.LIVE_UNIQUE_SECTION,
            tag="chapter_scope_from_base_unique_descendant",
        )
    )

    # A scope-only admission cannot change operation family or payload-bearing
    # fields.  The public checker must retain the ordinary conversion contract.
    check_mutation(dataclasses.replace(original, op_type=OpType.INSERT))


def test_full_part_chapter_scope_rejects_forged_whole_section_publicly() -> None:
    """A real whole-section member cannot borrow descendant scope metadata."""

    if not _farchive_available():
        pytest.skip("data/finlex.farchive not present; skipping requested process path")

    from lawvm.finland.frontend_compile import _amendment_op_value_root
    from lawvm.finland.ops import TargetSelectorCodecV1, _lo_target_record
    from lawvm.finland.parser_operation_partition import (
        propose_parser_operation_partition,
    )
    from lawvm.finland.parser_operation_partition_check import (
        ParserOperationPartitionAgreement,
        ParserOperationPartitionCheckCode,
        ParserOperationPartitionDisagreement,
        check_parser_operation_partition,
    )

    run = _run_process("2006/1292", "2006/395")
    [partition] = cast(Any, run.result).parser_operation_partition_results
    assert type(partition) is ParserOperationPartitionAgreement
    inputs = partition.evidence.inputs
    stage = inputs.normalization
    descendant = stage.ops[0]
    whole_section = stage.ops[5]
    assert descendant.lo is not None
    assert whole_section.lo is not None
    assert whole_section.lo.target.path == (
        ("chapter", "12"),
        ("section", "181"),
    )
    assert descendant.lo.target.path[-1][0] != "section"

    forged_path = (
        ("part", "999"),
        ("chapter", "8"),
        ("section", "181"),
    )
    forged_lo = dataclasses.replace(
        whole_section.lo,
        target=dataclasses.replace(whole_section.lo.target, path=forged_path),
        provenance_tags=descendant.lo.provenance_tags,
        scope_confidence=descendant.lo.scope_confidence,
    )
    forged = dataclasses.replace(
        whole_section,
        lo=forged_lo,
        target_selector=TargetSelectorCodecV1.from_legacy(
            _lo_target_record(forged_lo)
        ),
        scope_provenance_tags=descendant.scope_provenance_tags,
        scope_confidence=descendant.scope_confidence,
        _provenance=descendant._provenance,
        witness_rule_id=descendant.witness_rule_id,
    )
    operations = (*stage.ops[:5], forged)
    mutated_stage = dataclasses.replace(
        stage,
        ops=operations,
        normalized_operation_value_roots=tuple(
            _amendment_op_value_root(operation) for operation in operations
        ),
    )
    mutated_inputs = dataclasses.replace(inputs, normalization=mutated_stage)
    proposal = propose_parser_operation_partition(
        parse_result=mutated_stage.parse_result,
        original_product=mutated_stage.original_legal_operation_product,
        normalized_operations=mutated_stage.ops,
    )
    result = check_parser_operation_partition(
        inputs=mutated_inputs,
        proposal=proposal,
    )
    assert type(result) is ParserOperationPartitionDisagreement
    assert any(
        finding.code is ParserOperationPartitionCheckCode.NORMALIZED_OPERATION
        and finding.subject == "normalized_operations[5]"
        for finding in result.findings
    )


def _base_unique_chapter_scope_fixture() -> tuple[Any, Any, Any]:
    from dataclasses import replace

    from lawvm.core.ir import LegalAddress, LegalOperation
    from lawvm.core.semantic_types import StructuralAction
    from lawvm.finland.ops import (
        AmendmentOp,
        OpType,
        ScopeConfidence,
        ScopeResolutionConfidence,
        ScopeResolutionSource,
        TargetSelectorCodecV1,
        _lo_target_record,
    )

    before = LegalOperation(
        op_id="",
        sequence=0,
        action=StructuralAction.REPLACE,
        target=LegalAddress(path=(("section", "164"),)),
    )
    expected_lo = replace(before, op_id="op_0")
    expected = AmendmentOp(
        op_id="op_0",
        op_type=OpType.REPLACE,
        lo=expected_lo,
        witness_rule_id="fi.section_ref",
    )
    confidence = ScopeConfidence(
        tag="chapter_scope_from_base_unique_section",
        source=ScopeResolutionSource.IMMUTABLE_BASE_IDENTITY,
        confidence=ScopeResolutionConfidence.INFERRED,
        resolved_chapter="10",
    )
    enriched_lo = replace(
        expected_lo,
        target=LegalAddress(path=(("chapter", "10"), ("section", "164"))),
        provenance_tags=("chapter_scope_from_base_unique_section",),
        scope_confidence=confidence,
    )
    enriched = replace(
        expected,
        lo=enriched_lo,
        target_selector=TargetSelectorCodecV1.from_legacy(
            _lo_target_record(enriched_lo)
        ),
        scope_provenance_tags=("chapter_scope_from_base_unique_section",),
        scope_confidence=confidence,
    )
    return expected, expected_lo, enriched


def test_base_unique_chapter_scope_admission_hostiles() -> None:
    """Only the exact immutable-base chapter witness is admitted."""

    from dataclasses import replace

    from lawvm.core.ir import LegalAddress
    from lawvm.finland.ops import (
        ScopeResolutionSource,
        TargetSelectorCodecV1,
        _lo_target_record,
    )
    from lawvm.finland.parser_operation_partition_check import (
        _admit_base_unique_section_chapter_scope,
    )

    expected, expected_lo, enriched = _base_unique_chapter_scope_fixture()
    assert (
        _admit_base_unique_section_chapter_scope(
            expected=expected,
            expected_lo=expected_lo,
            after=enriched,
        )
        is not None
    )

    def rejected(after: Any) -> bool:
        return (
            _admit_base_unique_section_chapter_scope(
                expected=expected,
                expected_lo=expected_lo,
                after=after,
            )
            is None
        )

    assert enriched.scope_confidence is not None
    assert enriched.lo is not None
    assert enriched.lo.scope_confidence is not None
    assert rejected(
        replace(
            enriched,
            lo=replace(
                enriched.lo,
                scope_confidence=replace(
                    enriched.lo.scope_confidence,
                    resolved_chapter="11",
                ),
            ),
        )
    )

    explicit_expected_lo = replace(
        expected_lo,
        target=LegalAddress(
            path=(
                ("part", "1"),
                ("chapter", "10"),
                ("section", "164"),
            )
        ),
    )
    explicit_expected = replace(
        expected,
        lo=explicit_expected_lo,
        target_selector=TargetSelectorCodecV1.from_legacy(
            _lo_target_record(explicit_expected_lo)
        ),
    )
    explicit_overwrite_lo = replace(
        explicit_expected_lo,
        target=LegalAddress(
            path=(
                ("part", "2"),
                ("chapter", "11"),
                ("section", "164"),
            )
        ),
    )
    explicit_overwrite = replace(
        explicit_expected,
        lo=explicit_overwrite_lo,
        target_selector=TargetSelectorCodecV1.from_legacy(
            _lo_target_record(explicit_overwrite_lo)
        ),
    )
    assert (
        _admit_base_unique_section_chapter_scope(
            expected=explicit_expected,
            expected_lo=explicit_expected_lo,
            after=explicit_overwrite,
        )
        is None
    )
    assert rejected(
        replace(
            enriched,
            lo=replace(
                enriched.lo,
                scope_confidence=replace(
                    enriched.lo.scope_confidence,
                    source=ScopeResolutionSource.LIVE_UNIQUE_SECTION,
                ),
            ),
        )
    )
    assert rejected(
        replace(
            enriched,
            scope_provenance_tags=(
                "chapter_scope_from_base_unique_section",
                "extra_scope_tag",
            ),
        )
    )
    assert rejected(
        replace(
            enriched,
            lo=replace(
                enriched.lo,
                target=LegalAddress(
                    path=(
                        ("part", "1"),
                        ("chapter", "10"),
                        ("section", "164"),
                    )
                ),
            ),
        )
    )


def test_draft_compile_gate_refuses_eligible_replace_and_keeps_outside_insert(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Eligible Replace is not a compile argument; an outside Insert still is.

    Unregistered ``2000/1021``→``1995/283`` is an eligible exact whole-section
    Replace. Draft observation opens the predecessor compile gate, and that
    Replace must not be an argument. Its checked-history account stays.
    Outside-family ``2020/326``→``2020/87`` is a non-Replace and still compiles.
    """

    if not _farchive_available():
        pytest.skip("data/finlex.farchive not present; skipping requested process path")

    from lawvm.core.semantic_types import StructuralAction
    from lawvm.finland.compiled_exact_section_replace import (
        FinlandCompiledLineageStatus,
    )
    from lawvm.finland.parser_denominator_eligibility import (
        EligibleExactWholeSectionReplace,
    )
    from lawvm.finland.parser_operation_partition_check import (
        ParserOperationOutsideFamilyAgreement,
        ParserOperationPartitionAgreement,
    )
    from lawvm.finland.process_result_builder import (
        FinlandCheckedTransitionHistoryProcessEvidence,
    )
    from lawvm.finland.structural_replace_transition import TransitionApplied

    real_compile = process_pipeline.compile_amendment_ops
    compiled_inputs: list[tuple[Any, ...]] = []

    def observe_compile(state: Any, ops: list[Any], *args: Any, **kwargs: Any) -> Any:
        compiled_inputs.append(tuple(ops))
        return real_compile(state, ops, *args, **kwargs)

    monkeypatch.setattr(process_pipeline, "compile_amendment_ops", observe_compile)
    run = _run_process(
        "2000/1021",
        "1995/283",
        request_present=False,
        sinks_out={"draft_candidate_accounts_out": []},
    )
    assert type(run.result) is FinlandProcessPhaseResult
    assert len(run.eligibility) == 1
    eligibility = run.eligibility[0]
    assert type(eligibility) is FinlandParserDenominatorEligibilityAgreement
    assert any(
        type(terminal) is EligibleExactWholeSectionReplace
        for terminal in eligibility.account.terminals
    )
    assert len(run.result.parser_operation_partition_results) == 1
    partition = run.result.parser_operation_partition_results[0]
    assert type(partition) is ParserOperationPartitionAgreement
    assert partition.selected_operations
    assert compiled_inputs
    assert all(
        all(selected is not compiled for compiled in compiled_ops)
        for compiled_ops in compiled_inputs
        for selected in partition.selected_operations
    )
    assert len(run.result.checked_transition_history_evidence) == 1
    evidence = run.result.checked_transition_history_evidence[0]
    assert type(evidence) is FinlandCheckedTransitionHistoryProcessEvidence
    assert evidence.executes_operations is False
    bodies = evidence.ingress.transition_bodies
    assert bodies is not None
    computations = bodies.checked_population.population.computations
    assert len(computations) == 1
    assert type(computations[0].result) is TransitionApplied
    assert computations[0].result.reason_codes == ()
    subject_eid = computations[0].subject.construction.payload.attrs.get("eId")
    assert type(subject_eid) is not str or not subject_eid.strip()
    assert (
        computations[0].subject.compiled_occurrence.source_claims.lineage
        is FinlandCompiledLineageStatus.NOT_ASSERTED
    )
    assert "identity" not in computations[0].result.outcome.detail.lower()

    compiled_inputs.clear()
    outside = _run_process("2020/326", "2020/87", request_present=False)
    assert type(outside.result) is FinlandProcessPhaseResult
    assert len(outside.eligibility) == 1
    outside_eligibility = outside.eligibility[0]
    assert type(outside_eligibility) is FinlandParserDenominatorEligibilityAgreement
    assert not any(
        type(terminal) is EligibleExactWholeSectionReplace
        for terminal in outside_eligibility.account.terminals
    )
    assert len(outside.result.parser_operation_partition_results) == 1
    outside_partition = outside.result.parser_operation_partition_results[0]
    assert type(outside_partition) is ParserOperationOutsideFamilyAgreement
    assert compiled_inputs
    compiled_actions = [
        operation.lo.action
        for compiled_ops in compiled_inputs
        for operation in compiled_ops
        if operation.lo is not None
    ]
    assert StructuralAction.INSERT in compiled_actions
    assert StructuralAction.REPLACE not in compiled_actions


def test_unregistered_eligible_refusal_stays_off_the_ordinary_compiler(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """An unregistered eligible refusal keeps the selected operation uncompiled.

    ``2012/9``→``2010/373`` is not a maintained claim. A refused formula
    account retains unresolved source-compilation history. The selected
    operation is not an argument of ``compile_amendment_ops``.
    """

    if not _farchive_available():
        pytest.skip("data/finlex.farchive not present; skipping requested process path")

    import lawvm.finland.checked_transition_history_ingress as ingress
    from lawvm.core.timeline_results import (
        TimelineCompleteHistoryInputAgreement,
        TimelineHistoryInputSourceTerminalKind,
        TimelineRequiredEffectUnresolvedInput,
        TimelineSourceCompilationSourceNegativeArm,
        check_timeline_complete_history_input_account,
    )
    from lawvm.finland.compiler_source_selection.construct_process_handoff import (
        maintained_selected_family_requirement_set,
    )
    from lawvm.finland.parser_operation_partition_check import (
        ParserOperationPartitionAgreement,
    )
    from lawvm.finland.source_revision_physical_occurrence import (
        build_finland_source_formula_occurrence_terminal_account,
    )

    amendment_id = "2012/9"
    parent_id = "2010/373"
    assert (
        maintained_selected_family_requirement_set(
            amendment_id=amendment_id,
            parent_id=parent_id,
        )
        is None
    )
    disposition = FinlandPhysicalOccurrenceDisposition.SOURCE_OCCURRENCE_WITHHELD
    real_helper = process_pipeline._route_checked_subject_member_effect_compile_inputs

    def refuse_construction(**kwargs: Any) -> Any:
        compile_inputs = real_helper(**kwargs)
        refused = build_finland_source_formula_occurrence_terminal_account(
            disposition=disposition,
            detail=f"synthetic eligible pre-occurrence refusal:{disposition.value}",
        )
        return dataclasses.replace(compile_inputs, formula_account=refused)

    real_compile = process_pipeline.compile_amendment_ops
    compiled_inputs: list[tuple[Any, ...]] = []
    adapter_calls = {"checked": 0, "source": 0}
    real_checked = ingress.adapt_finland_checked_transitions_to_history_input
    real_source = (
        ingress.adapt_finland_source_compilation_eligible_pre_occurrence_block_to_history_input
    )

    def observe_compile(state: Any, ops: list[Any], *args: Any, **kwargs: Any) -> Any:
        compiled_inputs.append(tuple(ops))
        return real_compile(state, ops, *args, **kwargs)

    def observe_checked(*args: Any, **kwargs: Any) -> Any:
        adapter_calls["checked"] += 1
        return real_checked(*args, **kwargs)

    def observe_source(*args: Any, **kwargs: Any) -> Any:
        adapter_calls["source"] += 1
        return real_source(*args, **kwargs)

    monkeypatch.setattr(
        process_pipeline,
        "_route_checked_subject_member_effect_compile_inputs",
        refuse_construction,
    )
    monkeypatch.setattr(process_pipeline, "compile_amendment_ops", observe_compile)
    monkeypatch.setattr(
        ingress,
        "adapt_finland_checked_transitions_to_history_input",
        observe_checked,
    )
    monkeypatch.setattr(
        ingress,
        "adapt_finland_source_compilation_eligible_pre_occurrence_block_to_history_input",
        observe_source,
    )
    run = _run_process(amendment_id, parent_id, request_present=False)
    assert type(run.result) is FinlandProcessPhaseResult
    assert adapter_calls == {"checked": 0, "source": 1}
    assert run.result.checked_transition_history_evidence == ()
    assert len(run.result.source_formula_construction_accounts) == 1
    construction = run.result.source_formula_construction_accounts[0]
    assert construction.disposition is disposition
    assert len(run.result.source_compilation_history_accounts) == 1
    account = run.result.source_compilation_history_accounts[0]
    provenance = account.source_compilation_provenance
    assert provenance is not None
    unresolved = tuple(
        terminal
        for terminal in account.member_terminals
        if type(terminal) is TimelineRequiredEffectUnresolvedInput
    )
    assert unresolved
    assert all(
        terminal.source_terminal_kind
        is TimelineHistoryInputSourceTerminalKind.SOURCE_COMPILATION_UNIT_UNRESOLVED
        and f"eligible_pre_occurrence_block:{disposition.value}"
        in terminal.reason_codes
        for terminal in unresolved
    )
    assert all(
        type(row.disposition) is TimelineSourceCompilationSourceNegativeArm
        for row in provenance.unit_rows
    )
    assert type(check_timeline_complete_history_input_account(account)) is (
        TimelineCompleteHistoryInputAgreement
    )
    assert len(run.result.parser_operation_partition_results) == 1
    partition = run.result.parser_operation_partition_results[0]
    assert type(partition) is ParserOperationPartitionAgreement
    assert partition.selected_operations
    assert compiled_inputs
    assert all(
        all(selected is not compiled for compiled in compiled_ops)
        for compiled_ops in compiled_inputs
        for selected in partition.selected_operations
    )


def test_maintained_replace_pairs_still_reach_checked_history_or_missing_binding() -> None:
    """Registered pairs keep checked history, or the existing missing-binding refusal."""

    if not _farchive_available():
        pytest.skip("data/finlex.farchive not present; skipping requested process path")

    from lawvm.finland.compiler_source_selection.construct_process_handoff import (
        maintained_selected_family_requirement_set,
    )
    from lawvm.finland.process_result_builder import (
        FinlandCheckedTransitionHistoryProcessEvidence,
    )
    from lawvm.finland.source_compilation_plan.amendment_vertical_unavailable import (
        MAINTAINED_BINDING_MISSING_FINDING_KIND,
    )

    pairs = (("2026/87", "2023/127"), ("2026/100", "2024/716"))
    for amendment_id, parent_id in pairs:
        assert (
            maintained_selected_family_requirement_set(
                amendment_id=amendment_id,
                parent_id=parent_id,
            )
            is not None
        )
        withheld = _run_process(
            amendment_id,
            parent_id,
            request_present=True,
            attach_maintained_handoff=False,
        )
        assert any(
            finding.kind == MAINTAINED_BINDING_MISSING_FINDING_KIND
            for finding in withheld.result.findings()
        )
        assert getattr(withheld.result, "checked_transition_history_evidence", ()) == ()
        reached = _run_process(
            amendment_id,
            parent_id,
            request_present=True,
        )
        assert type(reached.result) is FinlandProcessPhaseResult
        assert len(reached.result.checked_transition_history_evidence) == 1
        evidence = reached.result.checked_transition_history_evidence[0]
        assert type(evidence) is FinlandCheckedTransitionHistoryProcessEvidence
        assert evidence.executes_operations is False
        assert evidence.ingress.transition_bodies is not None
        assert evidence.account.member_terminals


def test_process_retains_eligible_real_helper_revision_unavailable_as_unresolved(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Real checked-subject helper revision unavailability retains unresolved history."""

    if not _farchive_available():
        pytest.skip("data/finlex.farchive not present; skipping requested process path")

    real_helper = process_pipeline._route_checked_subject_member_effect_compile_inputs

    def missing_witness_construction(**kwargs: Any) -> Any:
        acquisition = kwargs["acquisition"]
        missing_witness = FiSourceWitnessProjection(
            source_statute=acquisition.source_witness_projection.source_statute,
            record=None,
            residuals=(
                PromotionResidual(
                    code="fi_source_witness_checked_subject_missing",
                    blocking=True,
                    subject_id=acquisition.source_witness_projection.source_statute,
                ),
            ),
        )
        return real_helper(
            **{
                **kwargs,
                "acquisition": dataclasses.replace(
                    acquisition,
                    source_witness_projection=missing_witness,
                ),
            }
        )

    monkeypatch.setattr(
        process_pipeline,
        "_route_checked_subject_member_effect_compile_inputs",
        missing_witness_construction,
    )
    run = _run_process("2026/87", "2023/127", request_present=True)
    assert type(run.result) is FinlandProcessPhaseResult
    assert len(run.result.source_formula_construction_accounts) == 1
    construction = run.result.source_formula_construction_accounts[0]
    assert (
        construction.disposition
        is FinlandPhysicalOccurrenceDisposition.SOURCE_REVISION_UNAVAILABLE
    )
    assert run.result.checked_transition_history_evidence == ()
    assert len(run.result.source_compilation_history_accounts) == 1
    account = run.result.source_compilation_history_accounts[0]
    provenance = account.source_compilation_provenance
    assert provenance is not None
    assert provenance.represented_unit_weight >= 1
    for row in provenance.unit_rows:
        row_disposition = row.disposition
        assert type(row_disposition) is TimelineSourceCompilationSourceNegativeArm
        assert row_disposition.upstream_negative_root == construction.evidence_root
    unresolved = tuple(
        terminal
        for terminal in account.member_terminals
        if type(terminal) is TimelineRequiredEffectUnresolvedInput
    )
    assert unresolved
    assert all(
        terminal.compiled_occurrence_root is None
        and terminal.plan_member_ref is None
        and terminal.checked_transition_outcome_root is None
        for terminal in unresolved
    )
    assert type(check_timeline_complete_history_input_account(account)) is (
        TimelineCompleteHistoryInputAgreement
    )


def test_requested_process_substituted_multiple_eligible_checker_return_is_profile_mismatch(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    if not _farchive_available():
        pytest.skip("data/finlex.farchive not present; skipping requested process path")

    positive = _run_process("2026/87", "2023/127", request_present=True)
    assert (
        positive.formula_results[0].account.disposition
        is FinlandPhysicalOccurrenceDisposition.VERIFIED
    )

    original_eligibility = (
        process_pipeline.check_finland_parser_denominator_eligibility
    )

    def duplicate_eligible(*args: Any, **kwargs: Any) -> Any:
        agreement = original_eligibility(*args, **kwargs)
        assert type(agreement) is FinlandParserDenominatorEligibilityAgreement
        eligible = tuple(
            terminal
            for terminal in agreement.account.terminals
            if type(terminal) is EligibleExactWholeSectionReplace
        )
        assert len(eligible) == 1
        rewritten_account = dataclasses.replace(
            agreement.account,
            terminals=agreement.account.terminals + eligible,
        )
        return FinlandParserDenominatorEligibilityAgreement(account=rewritten_account)

    def forbidden_checked_helper(**_kwargs: Any) -> Never:
        raise AssertionError("checked member helper must not run with multiple eligible")

    monkeypatch.setattr(
        process_pipeline,
        "check_finland_parser_denominator_eligibility",
        duplicate_eligible,
    )
    monkeypatch.setattr(
        process_pipeline,
        "_route_checked_subject_member_effect_compile_inputs",
        forbidden_checked_helper,
    )
    # Duplicate eligibility terminal roots are a malformed substitution: retain
    # the loud refusal rather than inventing a second history owner. Bound
    # selected compilation wraps the ValueError in the selected-failure carrier.
    from lawvm.finland.compiler_source_selection.selected_compilation_failure import (
        SelectedCompilerSourceCompilationFailure,
    )

    with pytest.raises(SelectedCompilerSourceCompilationFailure) as raised:
        _run_process("2026/87", "2023/127", request_present=True)
    cause = raised.value.__cause__
    assert type(cause) is ValueError
    assert "source-compilation unit specs repeat an eligibility terminal root" in str(
        cause
    )


def test_requested_process_caller_label_mismatch_is_profile_mismatch(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    if not _farchive_available():
        pytest.skip("data/finlex.farchive not present; skipping requested process path")

    checked_calls = {"count": 0}
    real_helper = process_pipeline._route_checked_subject_member_effect_compile_inputs

    def counting_helper(**kwargs: Any) -> FinlandMemberEffectCompileInputs:
        checked_calls["count"] += 1
        return real_helper(**kwargs)

    monkeypatch.setattr(
        process_pipeline,
        "_route_checked_subject_member_effect_compile_inputs",
        counting_helper,
    )

    corpus = get_corpus()
    parent_xml = corpus.read_source("2023/127")
    assert parent_xml is not None
    context = StatuteContext.from_xml(parent_xml, _fi_label_postprocessor)
    mismatched = FinlandSourceFormulaOccurrenceRequest.exact_whole_section_replace(
        affecting_work_id="2026/87",
        affected_work_id="2023/127",
        labels=("9",),
    )
    formula_results: list[FinlandSourceFormulaOccurrenceResult] = []
    member_populations: list[Any] = []
    process_call = resolve_process_amendment_call(
        ProcessAmendmentRequest(
            amendment_id="2026/87",
            state=ReplayState(ir=copy.deepcopy(context.base_ir)),
            ctx=context,
            replay_mode="legal_pit",
            parent_id="2023/127",
            corpus=corpus,
            source_formula_occurrence_request=mismatched,
            strict_profile=default_finland_strict_profile(),
            compiler_source_handoff=_maintained_process_handoff("2026/87", "2023/127"),
        ),
        ProcessAmendmentSinks(
            source_formula_occurrence_results_out=formula_results,
            member_effect_populations_out=member_populations,
        ),
    )
    process_pipeline.process_muutoslaki_resolved(process_call)
    assert checked_calls["count"] == 1
    assert len(formula_results) == 1
    assert formula_results[0].request == mismatched
    assert (
        formula_results[0].account.disposition
        is FinlandPhysicalOccurrenceDisposition.SOURCE_FORMULA_PROFILE_MISMATCH
    )
    assert "does not match the original validated caller request" in (
        formula_results[0].account.detail
    )
    assert formula_results[0].account.occurrence is None
    # The near-miss is an observation. The verified subject still enters
    # the sealed Replace spine.
    assert len(member_populations) == 1


def test_requested_process_receiving_disagreement_withholds_without_checked_helper(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    if not _farchive_available():
        pytest.skip("data/finlex.farchive not present; skipping requested process path")

    original_receiving_check = (
        process_pipeline.check_finland_parser_denominator_receiving
    )

    def substitute_receiving(*args: Any, **kwargs: Any) -> object:
        altered_arguments = dict(kwargs)
        altered_arguments["emitted_account_check"] = None
        checked = original_receiving_check(*args, **altered_arguments)
        assert type(checked) is FinlandParserDenominatorReceivingDisagreement
        assert len(checked.findings) == 1
        finding = checked.findings[0]
        assert finding.code is FinlandParserDenominatorReceivingDisagreementCode.ACCOUNT_CHECK
        assert finding.path == "emitted_account_check"
        assert finding.detail == (
            "emitted account-check result was non-positive or did not reconstruct"
        )
        return checked

    def forbidden_checked_helper(**_kwargs: Any) -> Never:
        raise AssertionError("checked member helper must not run on receiving disagreement")

    monkeypatch.setattr(
        process_pipeline,
        "check_finland_parser_denominator_receiving",
        substitute_receiving,
    )
    monkeypatch.setattr(
        process_pipeline,
        "_route_checked_subject_member_effect_compile_inputs",
        forbidden_checked_helper,
    )
    run = _run_process("2026/87", "2023/127", request_present=True)
    assert run.eligibility == ()
    assert len(run.formula_results) == 1
    assert run.formula_results[0].request == _formula_request("2026/87", "2023/127")
    assert (
        run.formula_results[0].account.disposition
        is FinlandPhysicalOccurrenceDisposition.SOURCE_OCCURRENCE_WITHHELD
    )
    assert "parser-denominator receiving disagreed" in (
        run.formula_results[0].account.detail
    )
    assert "account_check" in run.formula_results[0].account.detail
    assert run.formula_results[0].account.occurrence is None
    assert "emitted account-check result was non-positive or did not reconstruct" in run.formula_results[0].account.detail
    assert run.member_effect_populations == ()
    # Maintained complete handoff poisons ordinary partition; receiving
    # disagreement still withholds formula/member meaning without restoring it.
    partition_findings = [
        finding for finding in run.result.findings()
        if finding.detail.get("rule_id") == "fi.parser_operation_partition.v1"
    ]
    assert partition_findings == []
    assert type(run.result) is FinlandProcessPhaseResult
    assert run.result.checked_transition_history_evidence == ()


def test_requested_process_mixed_footing_keeps_helper_nonpositive_full_account(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    if not _farchive_available():
        pytest.skip("data/finlex.farchive not present; skipping requested process path")

    capture = capture_checked_subject_products(
        monkeypatch, "2026/87", "2023/127", ("3", "4")
    )
    original_denominator = capture.parse_result.source_expression_denominator
    assert type(original_denominator) is SourceExpressionDenominatorAccount
    mixed_denominator = _denominator_with_footing_extra(
        original_denominator,
        extra="residual",
    )
    (
        mixed_parse,
        mixed_receiving,
        mixed_eligibility,
        mixed_terminal,
    ) = _checked_agreements_for_denominator(capture, mixed_denominator)
    assert sum(
        type(terminal) is EligibleExactWholeSectionReplace
        for terminal in mixed_eligibility.account.terminals
    ) == 1
    private = _member_effect_compile_inputs_from_checked_subject(
        amendment_id=capture.amendment_id,
        parent_id=capture.parent_id,
        acquisition=capture.acquisition,
        parse_result=mixed_parse,
        receiving_agreement=mixed_receiving,
        eligibility_agreement=mixed_eligibility,
        selected_terminal=mixed_terminal,
    )
    assert private.formula_account.disposition is (
        FinlandPhysicalOccurrenceDisposition.SOURCE_FORMULA_PROFILE_MISMATCH
    )

    helper_calls = {"count": 0}
    real_helper = process_pipeline._route_checked_subject_member_effect_compile_inputs

    def acquire_capture(self: ProcessAcquisitionContext) -> ProcessAcquisitionResult:
        del self
        return capture.acquisition

    def parse_mixed(*_args: Any, **_kwargs: Any) -> ClauseParseResult:
        return mixed_parse

    def receiving_mixed(*_args: Any, **_kwargs: Any) -> Any:
        return mixed_receiving

    def eligibility_mixed(*_args: Any, **_kwargs: Any) -> Any:
        return mixed_eligibility

    def counting_helper(**kwargs: Any) -> FinlandMemberEffectCompileInputs:
        helper_calls["count"] += 1
        assert kwargs["parse_result"] is mixed_parse
        assert kwargs["receiving_agreement"] is mixed_receiving
        assert kwargs["eligibility_agreement"] is mixed_eligibility
        assert kwargs["selected_terminal"] == mixed_terminal
        return real_helper(**kwargs)

    monkeypatch.setattr(ProcessAcquisitionContext, "acquire", acquire_capture)
    monkeypatch.setattr(process_pipeline, "parse_clause", parse_mixed)
    monkeypatch.setattr(
        process_pipeline,
        "check_finland_parser_denominator_receiving",
        receiving_mixed,
    )
    monkeypatch.setattr(
        process_pipeline,
        "check_finland_parser_denominator_eligibility",
        eligibility_mixed,
    )
    monkeypatch.setattr(
        process_pipeline,
        "_route_checked_subject_member_effect_compile_inputs",
        counting_helper,
    )
    # Keep classify producing an account the checker substitute replaces.
    run = _run_process("2026/87", "2023/127", request_present=True)
    assert helper_calls["count"] == 1
    assert len(run.formula_results) == 1
    assert run.formula_results[0].request == _formula_request("2026/87", "2023/127")
    assert (
        run.formula_results[0].account.disposition
        is FinlandPhysicalOccurrenceDisposition.SOURCE_FORMULA_PROFILE_MISMATCH
    )
    assert (
        run.formula_results[0].account.evidence_root
        == private.formula_account.evidence_root
    )
    assert run.member_effect_populations == ()
    assert type(run.eligibility[0]) is FinlandParserDenominatorEligibilityAgreement
    assert run.eligibility[0].account.terminals == mixed_eligibility.account.terminals


def _checked_footing_agreements_for_denominator(
    capture: CheckedSubjectCapture,
    denominator: SourceExpressionDenominatorAccount,
) -> tuple[
    ClauseParseResult,
    FinlandParserDenominatorReceivingAgreement,
    FinlandParserDenominatorEligibilityAgreement,
]:
    """Rebuild receiving/eligibility with real checkers; eligible optional."""

    parse_result = dataclasses.replace(
        capture.parse_result,
        source_expression_denominator=denominator,
    )
    denom_verdict = check_source_expression_denominator(
        denominator,
        parser_input_text=parse_result.parser_input_text,
    )
    assert type(denom_verdict) is SourceExpressionDenominatorAgreement
    emitted = retain_finland_parser_denominator_emitted_account_check(denom_verdict)
    acquisition = capture.acquisition
    lane = acquisition.acquisition
    raw_bytes = acquisition.source_model.source_bytes
    assert type(raw_bytes) is bytes
    relation = build_finland_parser_denominator_receiving_relation(
        raw_source_bytes=raw_bytes,
        acquired_clause_text=acquisition.johto,
        acquisition_raw_clause_text=lane.decision.chosen_operative_text,
        acquisition_preamble_text=lane.preamble_text,
        acquisition_selected_lane=lane.decision.selected_lane,
        selection=acquisition.operative_clause_selection,
        received_denominator=denominator,
        parse_result=parse_result,
        emitted_account_check=emitted,
        affecting_work_id=capture.amendment_id,
        affected_work_id=capture.parent_id,
    )
    evidence = parse_result.parser_evidence
    assert type(evidence) is ClauseParserEvidenceTape
    receiving = check_finland_parser_denominator_receiving(
        relation,
        raw_source_bytes=raw_bytes,
        acquired_clause_text=acquisition.johto,
        acquisition_raw_clause_text=lane.decision.chosen_operative_text,
        acquisition_preamble_text=lane.preamble_text,
        acquisition_selected_lane=lane.decision.selected_lane,
        selection=acquisition.operative_clause_selection,
        received_denominator=denominator,
        parser_input_text=parse_result.parser_input_text,
        normalized_parser_text=evidence.parser_text,
        parser_tokens=evidence.parser_tokens,
        normalization_rule_ids=evidence.normalization_rule_ids,
        emitted_account_check=emitted,
        affecting_work_id=capture.amendment_id,
        affected_work_id=capture.parent_id,
    )
    assert type(receiving) is FinlandParserDenominatorReceivingAgreement
    eligibility_account = classify_finland_parser_denominator_eligibility(
        denominator,
        receiving_relation_root=receiving.relation_root,
        selection_disposition=receiving.selection_disposition,
        affecting_work_id=capture.amendment_id,
        affected_work_id=capture.parent_id,
    )
    eligibility = check_finland_parser_denominator_eligibility(
        eligibility_account,
        denominator=denominator,
        receiving_relation_root=receiving.relation_root,
        selection_disposition=receiving.selection_disposition,
        affecting_work_id=capture.amendment_id,
        affected_work_id=capture.parent_id,
    )
    assert type(eligibility) is FinlandParserDenominatorEligibilityAgreement
    return parse_result, receiving, eligibility


def test_requested_process_genuine_no_eligible_footing_refuses_selected_custody(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Substituted no-eligible footing disagrees with selected parse custody.

    Selected compilation refuses before the checked-member helper or the
    older profile-mismatch formula arm. Live no-eligible checker-return
    coverage remains on
    ``test_requested_process_substituted_unavailable_eligibility_withholds_occurrence``.
    """

    if not _farchive_available():
        pytest.skip("data/finlex.farchive not present; skipping requested process path")

    from lawvm.finland.compiler_source_selection.selected_compilation_account import (
        SelectedSourceCompilationOutcome,
    )

    capture = capture_checked_subject_products(
        monkeypatch, "2026/87", "2023/127", ("3", "4")
    )
    positive = _run_process("2026/87", "2023/127", request_present=True)
    assert (
        positive.formula_results[0].account.disposition
        is FinlandPhysicalOccurrenceDisposition.VERIFIED
    )
    original = capture.parse_result.source_expression_denominator
    assert type(original) is SourceExpressionDenominatorAccount
    (unit,) = original.expressions
    recorder = SourceExpressionDenominatorRecorder(
        source_hash=original.source_hash,
        parser_token_count=original.parser_token_count,
    )
    recorder.record_verb_group(SourceVerb.KUMOTA)
    recorder.record_expression(
        unit.draft,
        action=SourceVerb.KUMOTA,
        sentinel_continuation_span=unit.sentinel_continuation_span,
    )
    no_eligible_denominator = recorder.finish(
        parser_lane=original.parser_lane.value,
        parse_error=None,
        residual_kinds=(),
    )
    parse_result, receiving, eligibility = _checked_footing_agreements_for_denominator(
        capture,
        no_eligible_denominator,
    )
    assert type(receiving) is FinlandParserDenominatorReceivingAgreement
    assert type(eligibility) is FinlandParserDenominatorEligibilityAgreement
    assert all(
        type(terminal) is not EligibleExactWholeSectionReplace
        for terminal in eligibility.account.terminals
    )
    assert any(
        type(terminal) is OutsideExactWholeSectionReplaceFamily
        for terminal in eligibility.account.terminals
    )

    forbidden_hits = {"count": 0}

    def forbidden_checked_helper(**_kwargs: Any) -> Never:
        forbidden_hits["count"] += 1
        raise AssertionError(
            "checked member helper must not run without eligible terminal"
        )

    def acquire_capture(self: ProcessAcquisitionContext) -> ProcessAcquisitionResult:
        del self
        return capture.acquisition

    def parse_footing(*_args: Any, **_kwargs: Any) -> ClauseParseResult:
        return parse_result

    def receiving_footing(*_args: Any, **_kwargs: Any) -> (
        FinlandParserDenominatorReceivingAgreement
    ):
        return receiving

    def eligibility_footing(*_args: Any, **_kwargs: Any) -> (
        FinlandParserDenominatorEligibilityAgreement
    ):
        return eligibility

    monkeypatch.setattr(ProcessAcquisitionContext, "acquire", acquire_capture)
    monkeypatch.setattr(process_pipeline, "parse_clause", parse_footing)
    monkeypatch.setattr(
        process_pipeline,
        "check_finland_parser_denominator_receiving",
        receiving_footing,
    )
    monkeypatch.setattr(
        process_pipeline,
        "check_finland_parser_denominator_eligibility",
        eligibility_footing,
    )
    monkeypatch.setattr(
        process_pipeline,
        "_route_checked_subject_member_effect_compile_inputs",
        forbidden_checked_helper,
    )
    with pytest.raises(SelectedCompilerSourceCompilationFailure) as raised:
        _run_process("2026/87", "2023/127", request_present=True)
    assert forbidden_hits["count"] == 0
    wrapped = raised.value
    assert (
        wrapped.account.outcome
        is SelectedSourceCompilationOutcome.COMPILATION_UNAVAILABLE
    )
    cause = wrapped.__cause__
    assert type(cause) is ValueError
    assert str(cause) == (
        "source-expression population facts disagree with retained "
        "checked denominator for selected parse footing"
    )


def test_requested_process_genuine_multiple_eligible_footing_refuses_selected_custody(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Substituted multi-eligible footing disagrees with selected parse custody.

    Selected compilation refuses before the checked-member helper. Live
    multi-eligible checker-return coverage remains on
    ``test_requested_process_substituted_multiple_eligible_checker_return_is_profile_mismatch``.
    """

    if not _farchive_available():
        pytest.skip("data/finlex.farchive not present; skipping requested process path")

    from lawvm.finland.compiler_source_selection.selected_compilation_account import (
        SelectedSourceCompilationOutcome,
    )

    capture = capture_checked_subject_products(
        monkeypatch, "2026/87", "2023/127", ("3", "4")
    )
    positive = _run_process("2026/87", "2023/127", request_present=True)
    assert (
        positive.formula_results[0].account.disposition
        is FinlandPhysicalOccurrenceDisposition.VERIFIED
    )
    original = capture.parse_result.source_expression_denominator
    assert type(original) is SourceExpressionDenominatorAccount
    recorder = SourceExpressionDenominatorRecorder(
        source_hash=original.source_hash,
        parser_token_count=original.parser_token_count,
    )
    recorder.record_verb_group(SourceVerb.MUUTTAA)
    recorder.record_expression(
        _draft((0, 1), "3"),
        action=SourceVerb.MUUTTAA,
    )
    recorder.record_expression(
        _draft((2, 3), "4"),
        action=SourceVerb.MUUTTAA,
    )
    multiple_denominator = recorder.finish(
        parser_lane=original.parser_lane.value,
        parse_error=None,
        residual_kinds=(),
    )
    parse_result, receiving, eligibility = _checked_footing_agreements_for_denominator(
        capture,
        multiple_denominator,
    )
    eligible_count = sum(
        type(terminal) is EligibleExactWholeSectionReplace
        for terminal in eligibility.account.terminals
    )
    assert eligible_count == 2

    forbidden_hits = {"count": 0}

    def forbidden_checked_helper(**_kwargs: Any) -> Never:
        forbidden_hits["count"] += 1
        raise AssertionError(
            "checked member helper must not run with multiple eligible terminals"
        )

    def acquire_capture(self: ProcessAcquisitionContext) -> ProcessAcquisitionResult:
        del self
        return capture.acquisition

    def parse_footing(*_args: Any, **_kwargs: Any) -> ClauseParseResult:
        return parse_result

    def receiving_footing(*_args: Any, **_kwargs: Any) -> (
        FinlandParserDenominatorReceivingAgreement
    ):
        return receiving

    def eligibility_footing(*_args: Any, **_kwargs: Any) -> (
        FinlandParserDenominatorEligibilityAgreement
    ):
        return eligibility

    monkeypatch.setattr(ProcessAcquisitionContext, "acquire", acquire_capture)
    monkeypatch.setattr(process_pipeline, "parse_clause", parse_footing)
    monkeypatch.setattr(
        process_pipeline,
        "check_finland_parser_denominator_receiving",
        receiving_footing,
    )
    monkeypatch.setattr(
        process_pipeline,
        "check_finland_parser_denominator_eligibility",
        eligibility_footing,
    )
    monkeypatch.setattr(
        process_pipeline,
        "_route_checked_subject_member_effect_compile_inputs",
        forbidden_checked_helper,
    )
    with pytest.raises(SelectedCompilerSourceCompilationFailure) as raised:
        _run_process("2026/87", "2023/127", request_present=True)
    assert forbidden_hits["count"] == 0
    wrapped = raised.value
    assert (
        wrapped.account.outcome
        is SelectedSourceCompilationOutcome.COMPILATION_UNAVAILABLE
    )
    cause = wrapped.__cause__
    assert type(cause) is ValueError
    assert str(cause) == (
        "source-expression population facts disagree with retained "
        "checked denominator for selected parse footing"
    )


def test_requested_process_retains_checked_helper_after_producer_alias_rebind(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    if not _farchive_available():
        pytest.skip("data/finlex.farchive not present; skipping requested process path")

    import lawvm.finland.amendment_member_effect as member_effect

    positive = _run_process("2026/87", "2023/127", request_present=True)
    assert (
        positive.formula_results[0].account.disposition
        is FinlandPhysicalOccurrenceDisposition.VERIFIED
    )

    def hostile_helper(**_kwargs: Any) -> Never:
        raise AssertionError(
            "definition-time checked-subject binding must ignore alias rebinds"
        )

    monkeypatch.setattr(
        member_effect,
        "_member_effect_compile_inputs_from_checked_subject",
        hostile_helper,
    )
    monkeypatch.setattr(
        process_pipeline,
        "_member_effect_compile_inputs_from_checked_subject",
        hostile_helper,
    )
    run = _run_process("2026/87", "2023/127", request_present=True)
    assert len(run.formula_results) == 1
    assert (
        run.formula_results[0].account.disposition
        is FinlandPhysicalOccurrenceDisposition.VERIFIED
    )
    assert len(run.member_effect_populations) == 1


def _execution_observation(
    result: FinlandProcessPhaseResult,
) -> tuple[int, tuple[tuple[object, ...], ...], tuple[tuple[object, ...], ...]]:
    """Terminals, state revision, and unresolved influence. Not the observation account."""

    checked_rows: list[tuple[object, ...]] = []
    for evidence in result.checked_transition_history_evidence:
        account = evidence.account
        terminals = tuple(
            (
                type(terminal).__name__,
                getattr(terminal, "reason_codes", ()),
                getattr(terminal, "resolved_target_path", None),
                getattr(terminal, "source_terminal_kind", None),
            )
            for terminal in account.member_terminals
        )
        influences = tuple(
            influence.influence_root
            for influence in account.influence_account.influences
        )
        checked_rows.append((terminals, account.influence_count, influences))
    source_rows: list[tuple[object, ...]] = []
    for account in result.source_compilation_history_accounts:
        terminals = tuple(
            (
                type(terminal).__name__,
                getattr(terminal, "reason_codes", ()),
                getattr(terminal, "source_terminal_kind", None),
            )
            for terminal in account.member_terminals
        )
        influences = tuple(
            influence.influence_root
            for influence in account.influence_account.influences
        )
        source_rows.append((terminals, account.influence_count, influences))
    return (
        result.output.revision,
        tuple(checked_rows),
        tuple(source_rows),
    )


def test_verified_maintained_subject_activates_without_an_observation_request(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Observation request and sinks do not decide production execution.

    No request, a matching request, and a request that does not name the
    route share one source, prestate, and maintained handoff. Each installs
    the amendment's sections 3 and 4: the committed text differs from the
    parent, matches the amendment source, and is the successor on 2026-01-26.
    The selected Replace stays out of both compile calls. An outside-family
    Insert still compiles.
    """

    from lawvm.core.ir_helpers import irnode_to_text
    from lawvm.core.semantic_types import StructuralAction
    from lawvm.core.timeline_results import TimelineCommittedVersionInput
    from lawvm.finland.effective_time_programme_consumption import (
        EffectiveTimeProgrammeStatus,
        OwnedHistorySelectionStatus,
        select_owned_history_point_in_time,
    )
    from lawvm.finland.section_keys import extract_ir_sections
    from lawvm.finland.parser_operation_partition_check import (
        ParserOperationOutsideFamilyAgreement,
        ParserOperationPartitionAgreement,
    )
    from lawvm.finland.source_formula_carriage import (
        FinlandSourceFormulaOccurrenceRequest,
    )
    from lawvm.finland.source_revision_physical_occurrence import (
        FinlandPhysicalOccurrenceDisposition,
    )

    if not _farchive_available():
        pytest.skip("data/finlex.farchive not present; skipping production activation")

    amendment_id = "2026/87"
    parent_id = "2023/127"
    corpus = get_corpus()
    parent_xml = corpus.read_source(parent_id)
    assert type(parent_xml) is bytes and parent_xml
    amendment_xml = corpus.read_source(amendment_id)
    assert type(amendment_xml) is bytes and amendment_xml
    assert b"2026-01-26" in amendment_xml
    effective = "2026-01-26"
    added_phrase = "vuosittaisen hakemuksen viimeisestä jättämispäivästä"
    removed_phrase = "Edellä mainitussa osuudessa ei oteta huomioon"
    assert added_phrase.encode("utf-8") in amendment_xml
    assert removed_phrase.encode("utf-8") in parent_xml

    def _section_text(root: Any, label: str) -> str:
        node = extract_ir_sections(root)[f"section:{label}"]
        return irnode_to_text(node)

    parent_ir = StatuteContext.from_xml(parent_xml, _fi_label_postprocessor).base_ir
    parent_sections = {
        label: _section_text(parent_ir, label) for label in ("3", "4")
    }
    amendment_sections = {
        label: _section_text(
            StatuteContext.from_xml(amendment_xml, _fi_label_postprocessor).base_ir,
            label,
        )
        for label in ("3", "4")
    }
    assert parent_sections != amendment_sections
    assert added_phrase in amendment_sections["3"]
    assert added_phrase not in parent_sections["3"]
    assert removed_phrase in parent_sections["4"]
    assert removed_phrase not in amendment_sections["4"]
    matching = _formula_request(amendment_id, parent_id)
    nonmatching = FinlandSourceFormulaOccurrenceRequest.exact_whole_section_replace(
        affecting_work_id=amendment_id,
        affected_work_id="1999/1",
        labels=("3", "4"),
    )
    assert matching.matches_route(amendment_id=amendment_id, parent_id=parent_id)
    assert not nonmatching.matches_route(
        amendment_id=amendment_id,
        parent_id=parent_id,
    )
    real_compile = process_pipeline.compile_amendment_ops
    compiled_inputs: list[tuple[Any, ...]] = []

    def observe_compile(state: Any, ops: list[Any], *args: Any, **kwargs: Any) -> Any:
        compiled_inputs.append(tuple(ops))
        return real_compile(state, ops, *args, **kwargs)

    monkeypatch.setattr(process_pipeline, "compile_amendment_ops", observe_compile)

    def run_case(
        request: FinlandSourceFormulaOccurrenceRequest | None,
        *,
        sinks_present: bool,
    ) -> FinlandProcessPhaseResult:
        compiled_inputs.clear()
        context = StatuteContext.from_xml(parent_xml, _fi_label_postprocessor)
        prestate = copy.deepcopy(context.base_ir)
        formula_rows: list[Any] | None = [] if request is not None else None
        member_rows: list[Any] | None = [] if sinks_present else None
        process_call = resolve_process_amendment_call(
            ProcessAmendmentRequest(
                amendment_id=amendment_id,
                state=ReplayState(ir=copy.deepcopy(prestate)),
                ctx=context,
                replay_mode="legal_pit",
                parent_id=parent_id,
                corpus=corpus,
                strict_profile=default_finland_strict_profile(),
                source_formula_occurrence_request=request,
                compiler_source_handoff=_maintained_process_handoff(
                    amendment_id,
                    parent_id,
                ),
                explicit_outside_selected_family_compatibility=False,
            ),
            ProcessAmendmentSinks(
                source_formula_occurrence_results_out=formula_rows,
                member_effect_populations_out=member_rows,
            ),
        )
        result = process_pipeline.process_muutoslaki_resolved(
            process_call,
            parser_denominator_eligibility_observer=(
                FinlandParserDenominatorEligibilityObserver()
                if sinks_present
                else None
            ),
        )
        assert type(result) is FinlandProcessPhaseResult
        assert compiled_inputs == []
        if member_rows is not None:
            assert len(member_rows) == 1
        if formula_rows is not None and request is matching:
            assert len(formula_rows) == 1
            assert (
                formula_rows[0].account.disposition
                is FinlandPhysicalOccurrenceDisposition.VERIFIED
            )
        if formula_rows is not None and request is nonmatching:
            assert len(formula_rows) == 1
            assert (
                formula_rows[0].account.disposition
                is not FinlandPhysicalOccurrenceDisposition.VERIFIED
            )
        return result

    results = [
        run_case(request, sinks_present=sinks_present)
        for request in (None, matching, nonmatching)
        for sinks_present in (False, True)
    ]
    executions = [_execution_observation(result) for result in results]
    assert len(executions) == 6
    assert len({execution for execution in executions}) == 1
    revision, checked_rows, _source_rows = executions[0]
    assert revision == 1
    assert checked_rows
    assert checked_rows[0][0]
    for result in results:
        evidence = result.checked_transition_history_evidence
        assert len(evidence) == 1
        account = evidence[0].account
        committed = tuple(
            terminal
            for terminal in account.member_terminals
            if type(terminal) is TimelineCommittedVersionInput
        )
        assert len(committed) == 2
        assert evidence[0].wave_evidence.process_pre_revision == 0
        assert evidence[0].wave_evidence.process_post_revision == 1
        consumption = evidence[0].programme_consumption
        assert consumption is not None
        assert consumption.programme_status is EffectiveTimeProgrammeStatus.CONSUMED
        output_sections = extract_ir_sections(result.output.ir)
        for terminal in committed:
            assert terminal.resolved_target_path[-1][0] == "section"
            label = terminal.resolved_target_path[-1][1]
            assert label in amendment_sections
            landed = irnode_to_text(terminal.landed_section.to_ir_node())
            assert landed == amendment_sections[label]
            assert landed != parent_sections[label]
            assert irnode_to_text(output_sections[f"section:{label}"]) == landed
            assert terminal.transition_instant == effective
            successor = select_owned_history_point_in_time(
                consumption,
                as_of=effective,
                occurrence_id=terminal.compiled_occurrence_root,
            )
            assert successor.selection_status is OwnedHistorySelectionStatus.TRANSITION_SUCCESSOR
            assert successor.terminal_root == terminal.terminal_root
            prior = select_owned_history_point_in_time(
                consumption,
                as_of="2026-01-25",
                occurrence_id=terminal.compiled_occurrence_root,
            )
            assert prior.selection_status is OwnedHistorySelectionStatus.NOT_YET

    compiled_inputs.clear()
    selected_run = _run_process(
        "2000/1021",
        "1995/283",
        request_present=False,
        sinks_out={"draft_candidate_accounts_out": []},
    )
    assert type(selected_run.result) is FinlandProcessPhaseResult
    assert len(selected_run.result.parser_operation_partition_results) == 1
    partition = selected_run.result.parser_operation_partition_results[0]
    assert type(partition) is ParserOperationPartitionAgreement
    assert partition.selected_operations
    assert len(compiled_inputs) == 2
    assert all(
        all(selected is not compiled for compiled in compiled_ops)
        for compiled_ops in compiled_inputs
        for selected in partition.selected_operations
    )

    compiled_inputs.clear()
    outside = _run_process("2020/326", "2020/87", request_present=False)
    assert type(outside.result) is FinlandProcessPhaseResult
    outside_partition = outside.result.parser_operation_partition_results[0]
    assert type(outside_partition) is ParserOperationOutsideFamilyAgreement
    compiled_actions = [
        operation.lo.action
        for compiled_ops in compiled_inputs
        for operation in compiled_ops
        if operation.lo is not None
    ]
    assert StructuralAction.INSERT in compiled_actions
