"""Relation tests for the request-free Finland source-expression denominator.

Each relation of ``source_expression_denominator`` (R1-R7) has a rejection
test and a preserved-freedom test; parity against the pre-change parse output
is pinned by ``tests/data/fi_source_expression_denominator_parity.json``.
"""

import ast
import hashlib
import json
import os
import re
import subprocess
import sys
from dataclasses import replace
from pathlib import Path
from typing import Any, cast

import pytest

from lawvm.core.clause_ast import ClauseAST
from lawvm.corpus_store import get_corpus_store
from lawvm.finland.johtolause import source_expression_denominator as denominator_module
from lawvm.finland.johtolause.api import ClauseParseResult, parse_clause
from lawvm.finland.johtolause.grammar import parser as grammar_parser
from lawvm.finland.johtolause.source_expression_denominator import (
    GRAMMAR_SIDE_RESIDUAL_KINDS,
    MAX_RETAINED_ACTIONS,
    MAX_RETAINED_EXPRESSIONS,
    MAX_RETAINED_ORDINARY_RESIDUALS,
    MAX_RESIDUAL_DETAIL_CHARS,
    PARSE_LEVEL_RESIDUAL_KINDS,
    SourceExpressionDenominatorAbsence,
    SourceExpressionDenominatorAccount,
    SourceExpressionDenominatorError,
    SourceExpressionDenominatorOverflow,
    SourceExpressionDenominatorRecorder,
    SourceExpressionOverflowCategory,
    SourceExpressionParseObserver,
    SourceExpressionParserLane,
    SourceExpressionResidualKind,
    SourceExpressionResidualUnit,
    SourceExpressionUnit,
    decode_source_expression_parser_lane,
    residual_detail_digest,
    residual_kind_for_terminal_code,
)
from lawvm.finland.johtolause.source_expression_denominator_check import (
    SourceExpressionDenominatorAgreement,
    SourceExpressionSourceHashBinding,
    check_source_expression_denominator,
)
from lawvm.finland.johtolause.source_expression_population import (
    SourceExpressionForm,
    SourceExpressionNumber,
    SourceExpressionPopulationRecorder,
    SourceExpressionPopulationRequest,
    SourceExpressionScope,
    SourceExpressionScopeKind,
    SourceExpressionSectionDraft,
    SourceExpressionTerminalCode,
)
from lawvm.finland.metadata import get_johtolause
from lawvm.finland.source_verb import SourceVerb
from tests.fixtures.fi_curated_cases import CURATED_CASES

_REPO_ROOT = Path(__file__).resolve().parents[1]
_PARITY_GOLDEN = _REPO_ROOT / "tests/data/fi_source_expression_denominator_parity.json"
_STATUTE_ID = "2026/87"
_EXACT_REPLACE = "muutetaan asetuksen (127/2023) 3 ja 4 § seuraavasti:"
_INSERTION = "lisätään uusi 3 § ja uusi 4 §"
_CONTINUATION = "muutetaan 3 ja 4 § ja sen edelle uusi väliotsikko"
_DECLINED = "muutetaan otsikko"
_HASH = hashlib.sha256(b"denominator fixture").hexdigest()
_OTHER_HASH = hashlib.sha256(b"other fixture").hexdigest()
_UNSPECIFIED = SourceExpressionScope(SourceExpressionScopeKind.UNSPECIFIED)
_OBJECT_ADDRESS_RE = re.compile(r" at 0x[0-9a-f]+>")


def _account(text: str) -> SourceExpressionDenominatorAccount:
    result = parse_clause(text, statute_id=_STATUTE_ID)
    account = result.source_expression_denominator
    assert type(account) is SourceExpressionDenominatorAccount
    return account


def _draft(span: tuple[int, int], *labels: str, conjunction: bool = False) -> SourceExpressionSectionDraft:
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


def _recorder(token_count: int = 1000) -> SourceExpressionDenominatorRecorder:
    return SourceExpressionDenominatorRecorder(source_hash=_HASH, parser_token_count=token_count)


def _finish(
    recorder: SourceExpressionDenominatorRecorder,
    *,
    parser_lane: str = "grammar_owned",
    parse_error: str | None = None,
    residual_kinds: tuple[str, ...] = (),
) -> SourceExpressionDenominatorAccount:
    return recorder.finish(
        parser_lane=parser_lane,
        parse_error=parse_error,
        residual_kinds=residual_kinds,
    )


def _residual_kinds(account: SourceExpressionDenominatorAccount) -> dict[SourceExpressionResidualKind, int]:
    counts: dict[SourceExpressionResidualKind, int] = {}
    for residual in account.residuals:
        counts[residual.kind] = counts.get(residual.kind, 0) + residual.multiplicity
    return counts


# ---------------------------------------------------------------------------
# R1 parser emission <-> denominator unit
# ---------------------------------------------------------------------------


def test_r1_every_recognized_section_is_one_expression_unit() -> None:
    account = _account("kumotaan 5 § ja muutetaan 3 luvun 6 §:n 1 momentti sekä 7 §")

    assert account.parser_lane is SourceExpressionParserLane.GRAMMAR_OWNED
    assert [action.value for action in account.actions] == ["kumota", "muuttaa"]
    assert [(unit.action, tuple(number.number for number in unit.draft.numbers)) for unit in account.expressions] == [
        (SourceVerb.KUMOTA, ("5",)),
        (SourceVerb.MUUTTAA, ("6",)),
        (SourceVerb.MUUTTAA, ("7",)),
    ]
    assert account.residuals == ()
    assert (account.expression_count, account.residual_count, account.unit_count) == (3, 0, 3)


def test_r1_insertion_residuals_retain_each_known_occurrence_span() -> None:
    account = _account(_INSERTION)

    assert [
        (residual.kind, residual.action, residual.span, residual.multiplicity) for residual in account.residuals
    ] == [
        (
            SourceExpressionResidualKind.NON_SECTION_TARGET,
            SourceVerb.LISATA,
            (1, 4),
            1,
        ),
        (
            SourceExpressionResidualKind.NON_SECTION_TARGET,
            SourceVerb.LISATA,
            (5, 8),
            1,
        ),
    ]
    assert account.residual_count == 2
    assert account.unit_count == 2
    assert account.expression_count == 0


def test_r1_empty_subsequent_verb_group_is_one_no_expression_residual() -> None:
    text = "muutetaan 3 § ja kumotaan"
    request = SourceExpressionPopulationRequest.exact_whole_section_replace(statute_id=_STATUTE_ID)
    plain = parse_clause(text, statute_id=_STATUTE_ID)
    requested = parse_clause(
        text,
        statute_id=_STATUTE_ID,
        source_expression_request=request,
    )
    account = plain.source_expression_denominator
    assert type(account) is SourceExpressionDenominatorAccount
    assert requested.source_expression_denominator == account
    assert account.actions == (SourceVerb.MUUTTAA, SourceVerb.KUMOTA)
    assert account.expression_count == 1
    assert account.residual_count == 1
    (residual,) = account.residuals
    assert (
        residual.kind,
        residual.action,
        residual.span,
        residual.multiplicity,
    ) == (
        SourceExpressionResidualKind.NO_EXPRESSION,
        SourceVerb.KUMOTA,
        (4, 5),
        1,
    )
    population = requested.source_expression_population
    assert population is not None
    assert SourceExpressionTerminalCode.NO_EXPRESSION not in {terminal.code for terminal in population.terminals}


def test_r1_freedom_valid_two_group_clause_has_two_expressions_no_residual() -> None:
    account = _account("muutetaan 3 § ja kumotaan 4 §")

    assert account.actions == (SourceVerb.MUUTTAA, SourceVerb.KUMOTA)
    assert account.expression_count == 2
    assert account.residuals == ()


def test_r1_detachment_overflow_counts_and_commits_the_omitted_expression() -> None:
    def parse_with_last(last: int) -> SourceExpressionDenominatorAccount:
        labels = (*range(1, 257), last)
        return _account("muutetaan " + ", ".join(str(label) for label in labels) + " §")

    baseline = parse_with_last(257)
    changed = parse_with_last(258)
    assert baseline.expression_count == changed.expression_count == 1
    assert baseline.residual_count == changed.residual_count == 1
    (overflow,) = baseline.overflows
    (changed_overflow,) = changed.overflows
    assert overflow.category is SourceExpressionOverflowCategory.EXPRESSIONS
    assert overflow.omitted_count == 1
    assert changed_overflow.omitted_count == 1
    assert overflow.omitted_digest != changed_overflow.omitted_digest
    assert baseline.account_root != changed.account_root
    (residual,) = baseline.residuals
    assert residual.kind is SourceExpressionResidualKind.EXPRESSION_DETACH_OVERFLOW
    assert residual.span == (1, 515)
    assert type(check_source_expression_denominator(baseline)) is SourceExpressionDenominatorAgreement


def test_r1_detachment_overflow_keeps_dual_sink_denominator_parity() -> None:
    text = "muutetaan " + ", ".join(map(str, range(1, 258))) + " §"
    request = SourceExpressionPopulationRequest.exact_whole_section_replace(statute_id=_STATUTE_ID)
    plain = parse_clause(text, statute_id=_STATUTE_ID)
    requested = parse_clause(
        text,
        statute_id=_STATUTE_ID,
        source_expression_request=request,
    )

    assert plain.source_expression_denominator == requested.source_expression_denominator
    population = requested.source_expression_population
    assert population is not None
    assert [terminal.code for terminal in population.terminals] == [
        SourceExpressionTerminalCode.NO_EXPRESSION,
        SourceExpressionTerminalCode.MULTIPLE_EXPRESSIONS,
        SourceExpressionTerminalCode.CARDINALITY_OVERFLOW,
    ]


def test_r1_rejects_truncation_beyond_the_expression_bound_with_typed_overflow() -> None:
    recorder = _recorder()
    recorder.record_verb_group(SourceVerb.MUUTTAA)
    for index in range(MAX_RETAINED_EXPRESSIONS + 3):
        recorder.record_expression(_draft((index, index + 1), "3"), action=SourceVerb.MUUTTAA)
    account = _finish(recorder)

    assert len(account.expressions) == MAX_RETAINED_EXPRESSIONS
    (overflow,) = account.overflows
    assert overflow.category is SourceExpressionOverflowCategory.EXPRESSIONS
    assert overflow.omitted_count == 3
    assert account.expression_count == MAX_RETAINED_EXPRESSIONS + 3
    assert account.unit_count == account.expression_count + account.residual_count
    assert type(check_source_expression_denominator(account)) is SourceExpressionDenominatorAgreement


def test_r1_overflow_commitment_binds_the_omitted_expression_content() -> None:
    def build(last_label: str) -> SourceExpressionDenominatorAccount:
        recorder = _recorder()
        for index in range(MAX_RETAINED_EXPRESSIONS + 1):
            label = last_label if index == MAX_RETAINED_EXPRESSIONS else "3"
            recorder.record_expression(_draft((index, index + 1), label), action=SourceVerb.MUUTTAA)
        return _finish(recorder)

    baseline = build("3")
    changed = build("4")
    assert baseline.overflows[0].omitted_digest != changed.overflows[0].omitted_digest
    assert baseline.account_root != changed.account_root


def test_r1_residual_units_beyond_the_ordinary_bound_overflow_but_parse_level_kinds_stay() -> None:
    recorder = _recorder()
    for index in range(MAX_RETAINED_ORDINARY_RESIDUALS + 5):
        recorder.record_residual(
            SourceExpressionResidualKind.CONTINUATION_CONSUMED,
            f"continuation-{index}",
            span=(index, index + 1),
        )
    account = _finish(
        recorder, parser_lane="legacy_reference_fallback" if False else "grammar_owned", parse_error="lower_error: boom"
    )

    kinds = _residual_kinds(account)
    assert kinds[SourceExpressionResidualKind.PARSE_ERROR] == 1
    assert kinds[SourceExpressionResidualKind.CONTINUATION_CONSUMED] == MAX_RETAINED_ORDINARY_RESIDUALS
    (overflow,) = account.overflows
    assert overflow.category is SourceExpressionOverflowCategory.RESIDUALS
    assert overflow.omitted_count == 5
    assert account.residual_count == MAX_RETAINED_ORDINARY_RESIDUALS + 5 + 1
    assert type(check_source_expression_denominator(account)) is SourceExpressionDenominatorAgreement


def test_r1_freedom_any_expression_cardinality_is_admitted() -> None:
    for text, expected in (
        (_EXACT_REPLACE, 1),
        ("muutetaan 3 ja 4 § ja 5 §", 2),
        ("kumotaan 5 § ja muutetaan 3 luvun 6 §:n 1 momentti sekä 7 §", 3),
    ):
        assert _account(text).expression_count == expected


def test_r1_action_population_is_bounded_with_typed_overflow() -> None:
    recorder = _recorder()
    for _ in range(MAX_RETAINED_ACTIONS + 2):
        recorder.record_verb_group(SourceVerb.MUUTTAA)
    account = _finish(recorder)

    assert len(account.actions) == MAX_RETAINED_ACTIONS
    assert account.action_count == MAX_RETAINED_ACTIONS + 2
    (overflow,) = account.overflows
    assert overflow.category is SourceExpressionOverflowCategory.ACTIONS


# ---------------------------------------------------------------------------
# R2 unit <-> identity
# ---------------------------------------------------------------------------


def test_r2_source_order_is_accounting_not_identity() -> None:
    first = SourceExpressionUnit(
        source_hash=_HASH, action=SourceVerb.MUUTTAA, draft=_draft((1, 3), "3"), source_order=0
    )
    second = SourceExpressionUnit(
        source_hash=_HASH, action=SourceVerb.MUUTTAA, draft=_draft((1, 3), "3"), source_order=7
    )

    assert first.root == second.root
    assert first != second


def test_r2_expression_root_commits_hash_span_action_and_projection() -> None:
    base = SourceExpressionUnit(source_hash=_HASH, action=SourceVerb.MUUTTAA, draft=_draft((1, 3), "3"), source_order=0)
    variants = (
        SourceExpressionUnit(
            source_hash=_OTHER_HASH, action=SourceVerb.MUUTTAA, draft=_draft((1, 3), "3"), source_order=0
        ),
        SourceExpressionUnit(source_hash=_HASH, action=SourceVerb.KUMOTA, draft=_draft((1, 3), "3"), source_order=0),
        SourceExpressionUnit(source_hash=_HASH, action=SourceVerb.MUUTTAA, draft=_draft((2, 4), "3"), source_order=0),
        SourceExpressionUnit(source_hash=_HASH, action=SourceVerb.MUUTTAA, draft=_draft((1, 3), "4"), source_order=0),
        SourceExpressionUnit(
            source_hash=_HASH,
            action=SourceVerb.MUUTTAA,
            draft=_draft((1, 3), "3", conjunction=True),
            source_order=0,
        ),
        SourceExpressionUnit(
            source_hash=_HASH,
            action=SourceVerb.MUUTTAA,
            draft=replace(_draft((1, 3), "3"), witness_rule_id="fi.section_ref_pykala_prefix"),
            source_order=0,
        ),
    )
    roots = {variant.root for variant in variants}
    assert base.root not in roots
    assert len(roots) == len(variants)


def test_r2_range_and_enumeration_with_the_same_labels_have_distinct_roots() -> None:
    ranged = _account("muutetaan 3–4 §").expressions[0]
    enumerated = _account("muutetaan 3 ja 4 §").expressions[0]

    assert [n.number for n in ranged.draft.numbers] == [n.number for n in enumerated.draft.numbers]
    assert ranged.draft.numeric_intervals != ()
    assert ranged.root != enumerated.root


def test_r2_expression_root_commits_the_parser_continuation_span() -> None:
    account = _account("kumotaan 29 §, sellaisena kuin se on laissa 732/2008")
    (unit,) = account.expressions
    assert unit.draft.span == (1, 5)
    assert unit.sentinel_continuation_span == (3, 5)
    without_continuation = replace(unit, sentinel_continuation_span=None)
    changed_continuation = replace(
        unit,
        sentinel_continuation_span=(2, 5),
    )

    assert len({unit.root, without_continuation.root, changed_continuation.root}) == 3
    rebuilt = replace(account, expressions=(without_continuation,))
    assert type(check_source_expression_denominator(rebuilt)) is SourceExpressionDenominatorAgreement


@pytest.mark.parametrize(
    ("text", "detail", "spans"),
    (
        (
            _INSERTION,
            "insertion target is outside the exact section profile",
            ((1, 4), (5, 8)),
        ),
        (
            "lisätään uusi väliotsikko 3 §:n edelle",
            "heading target is outside the exact section profile",
            ((1, 6),),
        ),
        (
            "muutetaan 3 luku",
            "container target is outside the exact section profile",
            ((1, 3),),
        ),
    ),
)
def test_r2_non_section_residual_roots_commit_known_parser_spans(
    text: str,
    detail: str,
    spans: tuple[tuple[int, int], ...],
) -> None:
    account = _account(text)

    assert tuple(residual.span for residual in account.residuals) == spans
    assert {residual.detail for residual in account.residuals} == {detail}
    assert len({residual.root for residual in account.residuals}) == len(spans)
    assert type(check_source_expression_denominator(account)) is SourceExpressionDenominatorAgreement


def test_r2_residual_identity_commits_kind_action_span_detail_and_multiplicity() -> None:
    def unit(**overrides: Any) -> SourceExpressionResidualUnit:
        values: dict[str, Any] = dict(
            source_hash=_HASH,
            kind=SourceExpressionResidualKind.CONTINUATION_CONSUMED,
            action=SourceVerb.MUUTTAA,
            span=(3, 5),
            detail="named-row continuation",
            detail_truncated=False,
            detail_digest=residual_detail_digest("named-row continuation"),
            multiplicity=1,
            first_source_order=0,
        )
        values.update(overrides)
        return SourceExpressionResidualUnit(**values)

    base = unit()
    assert unit(first_source_order=9).root == base.root
    distinct = {
        unit(kind=SourceExpressionResidualKind.NON_SECTION_TARGET).root,
        unit(action=SourceVerb.KUMOTA).root,
        unit(span=(3, 6)).root,
        unit(detail="other", detail_digest=residual_detail_digest("other")).root,
        unit(multiplicity=2).root,
        unit(source_hash=_OTHER_HASH).root,
    }
    assert base.root not in distinct
    assert len(distinct) == 6


def test_r2_bounded_detail_commits_the_full_text_beyond_the_retained_prefix() -> None:
    long_a = "x" * MAX_RESIDUAL_DETAIL_CHARS + "tail-a"
    long_b = "x" * MAX_RESIDUAL_DETAIL_CHARS + "tail-b"
    recorder_a = _recorder()
    recorder_a.record_residual(SourceExpressionResidualKind.CONTINUATION_CONSUMED, long_a)
    recorder_b = _recorder()
    recorder_b.record_residual(SourceExpressionResidualKind.CONTINUATION_CONSUMED, long_b)
    (unit_a,) = _finish(recorder_a).residuals
    (unit_b,) = _finish(recorder_b).residuals

    assert unit_a.detail == unit_b.detail == "x" * MAX_RESIDUAL_DETAIL_CHARS
    assert unit_a.detail_truncated and unit_b.detail_truncated
    assert unit_a.detail_digest != unit_b.detail_digest
    assert unit_a.root != unit_b.root


def test_r2_rejects_detail_commitment_that_does_not_match_untruncated_detail() -> None:
    with pytest.raises(SourceExpressionDenominatorError, match="does not match its commitment"):
        SourceExpressionResidualUnit(
            source_hash=_HASH,
            kind=SourceExpressionResidualKind.PARSE_ERROR,
            action=None,
            span=None,
            detail="parse_error=x",
            detail_truncated=False,
            detail_digest=residual_detail_digest("parse_error=y"),
            multiplicity=1,
            first_source_order=0,
        )


@pytest.mark.parametrize(
    ("kind", "action", "span", "message"),
    (
        (SourceExpressionResidualKind.PARSE_ERROR, SourceVerb.MUUTTAA, None, "cannot carry an action"),
        (SourceExpressionResidualKind.PARSER_DECLINED, None, (1, 2), "cannot carry a span"),
        (SourceExpressionResidualKind.NO_TYPED_ACTION, SourceVerb.MUUTTAA, None, "cannot carry an action"),
    ),
)
def test_r2_residual_action_and_span_are_free_only_jointly_with_kind(
    kind: SourceExpressionResidualKind,
    action: SourceVerb | None,
    span: tuple[int, int] | None,
    message: str,
) -> None:
    with pytest.raises(SourceExpressionDenominatorError, match=message):
        SourceExpressionResidualUnit(
            source_hash=_HASH,
            kind=kind,
            action=action,
            span=span,
            detail="detail",
            detail_truncated=False,
            detail_digest=residual_detail_digest("detail"),
            multiplicity=1,
            first_source_order=0,
        )


def test_r2_freedom_residual_action_and_span_are_admitted_where_the_kind_allows() -> None:
    for kind in (
        SourceExpressionResidualKind.NON_SECTION_TARGET,
        SourceExpressionResidualKind.CONTINUATION_CONSUMED,
        SourceExpressionResidualKind.EXPRESSION_DETACH_OVERFLOW,
    ):
        unit = SourceExpressionResidualUnit(
            source_hash=_HASH,
            kind=kind,
            action=SourceVerb.LISATA,
            span=(0, 4),
            detail="detail",
            detail_truncated=False,
            detail_digest=residual_detail_digest("detail"),
            multiplicity=3,
            first_source_order=2,
        )
        assert unit.root.startswith("sha256:")


# ---------------------------------------------------------------------------
# R3 account <-> conservation
# ---------------------------------------------------------------------------


def test_r3_caller_cannot_supply_counts_or_roots() -> None:
    for forbidden in ("unit_count", "expression_count", "residual_count", "action_count", "account_root"):
        with pytest.raises(TypeError):
            SourceExpressionDenominatorAccount(
                **cast(
                    Any,
                    {
                        "source_hash": _HASH,
                        "parser_token_count": 0,
                        "parser_lane": SourceExpressionParserLane.GRAMMAR_OWNED,
                        "actions": (),
                        "expressions": (),
                        "residuals": (),
                        "overflows": (),
                        forbidden: 5,
                    },
                )
            )
    with pytest.raises(TypeError):
        SourceExpressionUnit(
            **cast(
                Any,
                {
                    "source_hash": _HASH,
                    "action": SourceVerb.MUUTTAA,
                    "draft": _draft((1, 2), "3"),
                    "source_order": 0,
                    "root": "sha256:" + "0" * 64,
                },
            )
        )


@pytest.mark.parametrize(
    "text",
    (
        _EXACT_REPLACE,
        _INSERTION,
        _CONTINUATION,
        _DECLINED,
        "muutetaan 3 ja 4 § ja 5 §",
        "muutetaan 3 §, joka samalla siirretään 5 lukuun, 4 §",
    ),
)
def test_r3_unit_count_is_the_sum_of_expression_and_residual_events(text: str) -> None:
    account = _account(text)

    assert account.expression_count == len(account.expressions) + sum(
        overflow.omitted_count
        for overflow in account.overflows
        if overflow.category is SourceExpressionOverflowCategory.EXPRESSIONS
    )
    assert account.residual_count == sum(unit.multiplicity for unit in account.residuals) + sum(
        overflow.omitted_count
        for overflow in account.overflows
        if overflow.category is SourceExpressionOverflowCategory.RESIDUALS
    )
    assert account.unit_count == account.expression_count + account.residual_count


def test_r3_rejects_a_unit_from_another_source_and_out_of_range_spans() -> None:
    foreign = SourceExpressionUnit(
        source_hash=_OTHER_HASH, action=SourceVerb.MUUTTAA, draft=_draft((1, 3), "3"), source_order=0
    )
    with pytest.raises(SourceExpressionDenominatorError, match="source hash differs"):
        SourceExpressionDenominatorAccount(
            source_hash=_HASH,
            parser_token_count=10,
            parser_lane=SourceExpressionParserLane.GRAMMAR_OWNED,
            actions=(),
            expressions=(foreign,),
            residuals=(),
            overflows=(),
        )
    unit = SourceExpressionUnit(
        source_hash=_HASH, action=SourceVerb.MUUTTAA, draft=_draft((1, 30), "3"), source_order=0
    )
    with pytest.raises(SourceExpressionDenominatorError, match="exceeds the parser token count"):
        SourceExpressionDenominatorAccount(
            source_hash=_HASH,
            parser_token_count=10,
            parser_lane=SourceExpressionParserLane.GRAMMAR_OWNED,
            actions=(),
            expressions=(unit,),
            residuals=(),
            overflows=(),
        )


def test_r3_rejects_repeated_source_orders_and_repeated_residual_identity() -> None:
    first = SourceExpressionUnit(
        source_hash=_HASH, action=SourceVerb.MUUTTAA, draft=_draft((1, 3), "3"), source_order=0
    )
    second = SourceExpressionUnit(
        source_hash=_HASH, action=SourceVerb.MUUTTAA, draft=_draft((4, 6), "4"), source_order=0
    )
    with pytest.raises(SourceExpressionDenominatorError, match="repeats a source order"):
        SourceExpressionDenominatorAccount(
            source_hash=_HASH,
            parser_token_count=10,
            parser_lane=SourceExpressionParserLane.GRAMMAR_OWNED,
            actions=(),
            expressions=(first, second),
            residuals=(),
            overflows=(),
        )
    residual = SourceExpressionResidualUnit(
        source_hash=_HASH,
        kind=SourceExpressionResidualKind.PARSE_RESULT_RESIDUAL,
        action=None,
        span=None,
        detail="residual_kind=unconsumed_tokens",
        detail_truncated=False,
        detail_digest=residual_detail_digest("residual_kind=unconsumed_tokens"),
        multiplicity=1,
        first_source_order=0,
    )
    twin = replace(residual, first_source_order=1)
    with pytest.raises(SourceExpressionDenominatorError, match="repeats a residual identity"):
        SourceExpressionDenominatorAccount(
            source_hash=_HASH,
            parser_token_count=10,
            parser_lane=SourceExpressionParserLane.GRAMMAR_OWNED,
            actions=(),
            expressions=(),
            residuals=(residual, twin),
            overflows=(),
        )


def test_r3_freedom_the_empty_grammar_owned_account_is_admitted() -> None:
    account = _finish(_recorder(0))
    assert (account.action_count, account.expression_count, account.residual_count, account.unit_count) == (0, 0, 0, 0)
    assert account.account_root.startswith("sha256:")


# ---------------------------------------------------------------------------
# R4 account <-> parse result
# ---------------------------------------------------------------------------


def test_r4_parse_clause_carries_the_account_without_any_request() -> None:
    result = parse_clause(_EXACT_REPLACE)
    assert result.source_expression_population is None
    assert type(result.source_expression_denominator) is SourceExpressionDenominatorAccount
    assert (
        result.source_expression_denominator.source_hash
        == hashlib.sha256(result.parser_input_text.encode("utf-8")).hexdigest()
    )


def test_r4_result_outside_the_maintained_parse_carries_typed_absence_never_none() -> None:
    stub = ClauseParseResult(clause_ast=ClauseAST(verb_groups=(), source_text="x"))
    assert stub.source_expression_denominator is SourceExpressionDenominatorAbsence.RESULT_NOT_FROM_MAINTAINED_PARSE
    assert stub.source_expression_denominator is not None


def test_r4_rejects_untyped_denominator_absence() -> None:
    with pytest.raises(TypeError, match="source_expression_denominator"):
        ClauseParseResult(
            clause_ast=ClauseAST(verb_groups=(), source_text="x"),
            source_expression_denominator=cast(Any, None),
        )


def test_r4_request_shaped_population_is_unchanged_and_the_account_is_request_free() -> None:
    request = SourceExpressionPopulationRequest.exact_whole_section_replace(statute_id=_STATUTE_ID)
    baseline = parse_clause(_EXACT_REPLACE, statute_id=_STATUTE_ID)
    observed = parse_clause(_EXACT_REPLACE, statute_id=_STATUTE_ID, source_expression_request=request)

    assert baseline.source_expression_population is None
    assert observed.source_expression_population is not None
    assert observed.source_expression_denominator == baseline.source_expression_denominator
    assert replace(observed, source_expression_population=None) == baseline


def _digest_repr(value: object) -> str:
    return hashlib.sha256(_OBJECT_ADDRESS_RE.sub(" at 0x0>", repr(value)).encode("utf-8")).hexdigest()


def test_r4_parity_every_curated_fixture_is_byte_identical_to_the_pre_change_golden() -> None:
    golden = json.loads(_PARITY_GOLDEN.read_text(encoding="utf-8"))
    rows = list(golden["cases"])
    texts = [str(case.get("text") or "") for case in CURATED_CASES if case.get("text")]
    assert len(texts) == golden["case_count"] == len(rows)
    request = SourceExpressionPopulationRequest.exact_whole_section_replace(statute_id=golden["statute_id"])
    mismatches: list[str] = []
    for expected, text in zip(rows, texts, strict=True):
        assert expected["text"] == text
        plain = parse_clause(text, statute_id=golden["statute_id"])
        observed = parse_clause(text, statute_id=golden["statute_id"], source_expression_request=request)
        population = observed.source_expression_population
        assert population is not None
        actual = {
            "clause_ast": _digest_repr(plain.clause_ast),
            "surface_clause": _digest_repr(plain.surface_clause),
            "enriched_surface_clause": _digest_repr(plain.enriched_surface_clause),
            "resolved": _digest_repr(plain.resolved),
            "parsed_ops": _digest_repr(plain.parsed_ops),
            "residual_kinds": [str(row["kind"]) for row in plain.residuals if isinstance(row, dict) and "kind" in row],
            "diagnostics": list(plain.diagnostics),
            "parse_error": plain.parse_error,
            "parser_lane": plain.parser_lane,
            "grammar_decline_reason": plain.grammar_decline_reason,
            "typed_diagnostic_ids": [d.diagnostic_id for d in plain.typed_diagnostics],
            "observed_clause_ast": _digest_repr(observed.clause_ast),
            "observed_diagnostics": list(observed.diagnostics),
            "population_observation_root": population.observation_root,
            "population_status": population.population_status.value,
            "population_terminal_codes": [t.code.value for t in population.terminals],
        }
        for key, value in actual.items():
            if expected[key] != value:
                mismatches.append(f"{text!r}: {key}")
        account = plain.source_expression_denominator
        assert type(account) is SourceExpressionDenominatorAccount
        assert account == observed.source_expression_denominator
        verdict = check_source_expression_denominator(account, parser_input_text=plain.parser_input_text)
        assert type(verdict) is SourceExpressionDenominatorAgreement, (text, verdict)
        assert verdict.source_hash_binding is SourceExpressionSourceHashBinding.BOUND_TO_PARSER_INPUT
    assert mismatches == []


# ---------------------------------------------------------------------------
# R6 non-authorizing
# ---------------------------------------------------------------------------


def test_r6_account_is_non_authorizing_and_carries_no_forbidden_objects() -> None:
    account = _account(_EXACT_REPLACE)
    assert SourceExpressionDenominatorAccount.authorizes_mutation is False
    assert SourceExpressionDenominatorAccount.replay_authorized is False
    assert account.authorizes_mutation is False
    assert account.replay_authorized is False
    with pytest.raises((AttributeError, TypeError)):
        account.authorizes_mutation = True  # ty: ignore[invalid-assignment]
    rendered = repr(account).lower()
    for forbidden in ("legaloperation", "resolvedop", "source_text", "authority", "op_id", "work_id", "eligib"):
        assert forbidden not in rendered


# ---------------------------------------------------------------------------
# R7 parser lane <-> residual population
# ---------------------------------------------------------------------------


def test_r7_legacy_fallback_carries_exactly_one_parser_declined_residual() -> None:
    account = _account(_DECLINED)
    assert account.parser_lane is SourceExpressionParserLane.LEGACY_REFERENCE_FALLBACK
    assert _residual_kinds(account)[SourceExpressionResidualKind.PARSER_DECLINED] == 1
    assert account.expressions == ()


def test_r7_old_parser_forced_carries_not_attempted_and_nothing_grammar_owned(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("LAWVM_FI_NEW_PARSER", "0")
    account = _account(_EXACT_REPLACE)
    assert account.parser_lane is SourceExpressionParserLane.OLD_PARSER_FORCED
    assert account.actions == ()
    assert account.expressions == ()
    assert _residual_kinds(account) == {SourceExpressionResidualKind.GRAMMAR_PARSE_NOT_ATTEMPTED: 1}
    assert type(check_source_expression_denominator(account)) is SourceExpressionDenominatorAgreement


def test_r7_rejects_lane_residual_combinations_that_cannot_occur() -> None:
    declined = _recorder()
    declined.record_residual(SourceExpressionResidualKind.PARSER_DECLINED, "declined")
    with pytest.raises(SourceExpressionDenominatorError, match="grammar-owned"):
        _finish(declined, parser_lane="grammar_owned")
    with pytest.raises(SourceExpressionDenominatorError, match="exactly one parser-declined"):
        _finish(_recorder(), parser_lane="legacy_reference_fallback")
    forced = _recorder()
    forced.record_expression(_draft((1, 2), "3"), action=SourceVerb.MUUTTAA)
    with pytest.raises(SourceExpressionDenominatorError, match="old-parser-forced"):
        _finish(forced, parser_lane="old_parser_forced")
    with pytest.raises(SourceExpressionDenominatorError, match="not a production parser lane"):
        _finish(_recorder(), parser_lane="grammar_shadow")


def test_r7_freedom_each_lane_admits_its_proper_population() -> None:
    declined = _recorder()
    declined.record_verb_group(SourceVerb.MUUTTAA)
    declined.record_residual(SourceExpressionResidualKind.PARSER_DECLINED, "declined")
    fallback = _finish(declined, parser_lane="legacy_reference_fallback")
    forced = _finish(_recorder(), parser_lane="old_parser_forced", residual_kinds=("unconsumed_tokens",))
    owned = _finish(_recorder(), parser_lane="grammar_owned")
    assert {fallback.parser_lane, forced.parser_lane, owned.parser_lane} == set(SourceExpressionParserLane)
    assert decode_source_expression_parser_lane("grammar_owned") is SourceExpressionParserLane.GRAMMAR_OWNED


# ---------------------------------------------------------------------------
# Observer: parser-facing mapping and byte-identical forwarding
# ---------------------------------------------------------------------------


def test_observer_maps_every_parser_facing_terminal_code_and_rejects_request_side_codes() -> None:
    mapped = {
        SourceExpressionTerminalCode.PARSER_DECLINED: SourceExpressionResidualKind.PARSER_DECLINED,
        SourceExpressionTerminalCode.NO_EXPRESSION: SourceExpressionResidualKind.NO_EXPRESSION,
        SourceExpressionTerminalCode.UNSUPPORTED_ACTION: SourceExpressionResidualKind.NO_TYPED_ACTION,
        SourceExpressionTerminalCode.UNSUPPORTED_TARGET_SHAPE: SourceExpressionResidualKind.NON_SECTION_TARGET,
        SourceExpressionTerminalCode.NON_PROFILE_CONTINUATION_CONSUMED: SourceExpressionResidualKind.CONTINUATION_CONSUMED,
        SourceExpressionTerminalCode.CARDINALITY_OVERFLOW: SourceExpressionResidualKind.EXPRESSION_DETACH_OVERFLOW,
    }
    for code, kind in mapped.items():
        assert residual_kind_for_terminal_code(code) is kind
    for code in SourceExpressionTerminalCode:
        if code in mapped:
            continue
        with pytest.raises(SourceExpressionDenominatorError, match="request-side"):
            residual_kind_for_terminal_code(code)


def test_observer_forwards_every_event_unchanged_to_the_request_recorder() -> None:
    request = SourceExpressionPopulationRequest.exact_whole_section_replace(statute_id=_STATUTE_ID)
    direct = SourceExpressionPopulationRecorder(request)
    forwarded = SourceExpressionPopulationRecorder(request)
    observer = SourceExpressionParseObserver(denominator=_recorder(), population=forwarded)
    draft = _draft((2, 7), "3", "4", conjunction=True)
    for target in (direct, observer):
        target.record_verb_group(SourceVerb.MUUTTAA)
        target.record_non_profile_continuation("sentinel", action=SourceVerb.MUUTTAA, span=(7, 8))
        target.record_terminal(
            SourceExpressionTerminalCode.UNSUPPORTED_TARGET_SHAPE, "insertion", action=SourceVerb.MUUTTAA
        )
        target.record_section(draft, action=SourceVerb.MUUTTAA)
        target.record_cardinality_overflow("withheld")
        target.record_parser_decline("declined")
    surface = parse_clause(_EXACT_REPLACE, statute_id=_STATUTE_ID).surface_clause
    assert surface is not None
    direct_population = direct.finish(parser_lane="grammar_owned", statute_id=_STATUTE_ID, surface_clause=surface)
    forwarded_population = forwarded.finish(parser_lane="grammar_owned", statute_id=_STATUTE_ID, surface_clause=surface)
    assert forwarded_population == direct_population
    assert forwarded_population.observation_root == direct_population.observation_root


def test_observer_admits_only_exact_recorder_types() -> None:
    class LyingDenominator(SourceExpressionDenominatorRecorder):
        pass

    class LyingPopulation(SourceExpressionPopulationRecorder):
        pass

    request = SourceExpressionPopulationRequest.exact_whole_section_replace(statute_id=_STATUTE_ID)
    with pytest.raises(TypeError, match="exactly SourceExpressionDenominatorRecorder"):
        SourceExpressionParseObserver(
            denominator=LyingDenominator(source_hash=_HASH, parser_token_count=1),
            population=None,
        )
    with pytest.raises(TypeError, match="exactly SourceExpressionPopulationRecorder"):
        SourceExpressionParseObserver(denominator=_recorder(), population=LyingPopulation(request))
    with pytest.raises(TypeError, match="unexpected source-expression observer"):
        grammar_parser._record_non_profile_continuation(cast(Any, object()), "detail")


def test_recorder_is_one_shot_and_rejects_events_after_finish() -> None:
    recorder = _recorder()
    _finish(recorder)
    with pytest.raises(SourceExpressionDenominatorError, match="closed"):
        _finish(recorder)
    with pytest.raises(SourceExpressionDenominatorError, match="closed"):
        recorder.record_verb_group(SourceVerb.MUUTTAA)
    with pytest.raises(SourceExpressionDenominatorError, match="closed"):
        recorder.record_residual(SourceExpressionResidualKind.CONTINUATION_CONSUMED, "late")


def test_recorder_rejects_spans_outside_the_parser_token_stream() -> None:
    recorder = _recorder(5)
    with pytest.raises(SourceExpressionDenominatorError, match="exceeds"):
        recorder.record_expression(_draft((1, 9), "3"), action=SourceVerb.MUUTTAA)
    with pytest.raises(SourceExpressionDenominatorError, match="exceeds"):
        recorder.record_residual(SourceExpressionResidualKind.CONTINUATION_CONSUMED, "x", span=(4, 9))


def test_api_residual_events_reach_the_account_with_multiplicity() -> None:
    account = _finish(
        _recorder(), parse_error="resolve_error: RuntimeError: x", residual_kinds=("zeta", "alpha", "zeta")
    )
    kinds = _residual_kinds(account)
    assert kinds[SourceExpressionResidualKind.PARSE_ERROR] == 1
    assert kinds[SourceExpressionResidualKind.PARSE_RESULT_RESIDUAL] == 3
    details = sorted(
        (unit.detail, unit.multiplicity)
        for unit in account.residuals
        if unit.kind is SourceExpressionResidualKind.PARSE_RESULT_RESIDUAL
    )
    assert details == [("residual_kind=alpha", 1), ("residual_kind=zeta", 2)]


def test_parse_error_path_is_owned_by_the_account(monkeypatch: pytest.MonkeyPatch) -> None:
    def failing_resolver(clause: object) -> object:
        raise RuntimeError("synthetic resolver failure")

    monkeypatch.setattr("lawvm.finland.johtolause.surface_resolve.resolve_surface_clause", failing_resolver)
    result = parse_clause(_EXACT_REPLACE)
    assert result.parse_error is not None
    account = result.source_expression_denominator
    assert type(account) is SourceExpressionDenominatorAccount
    kinds = _residual_kinds(account)
    assert kinds[SourceExpressionResidualKind.PARSE_ERROR] == 1
    assert account.expression_count == 1
    assert (
        type(check_source_expression_denominator(account, parser_input_text=result.parser_input_text))
        is SourceExpressionDenominatorAgreement
    )


def test_parse_clause_fails_loud_when_the_independent_checker_disagrees(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from lawvm.finland.johtolause import api as api_module
    from lawvm.finland.johtolause.source_expression_denominator_check import (
        SourceExpressionDenominatorCheckCode,
        SourceExpressionDenominatorCheckFinding,
        SourceExpressionDenominatorDisagreement,
    )

    def disagreeing(account: object, *, parser_input_text: str | None = None) -> object:
        return SourceExpressionDenominatorDisagreement(
            findings=(
                SourceExpressionDenominatorCheckFinding(
                    code=SourceExpressionDenominatorCheckCode.ACCOUNT_ROOT_MISMATCH,
                    subject="account.account_root",
                    detail="synthetic disagreement",
                ),
            )
        )

    monkeypatch.setattr(api_module, "check_source_expression_denominator", disagreeing)
    with pytest.raises(SourceExpressionDenominatorError, match="independent reconstruction.*account_root_mismatch"):
        parse_clause(_EXACT_REPLACE)


def test_grammar_side_and_parse_level_kind_sets_are_disjoint_from_api_kinds() -> None:
    assert SourceExpressionResidualKind.PARSE_RESULT_RESIDUAL not in GRAMMAR_SIDE_RESIDUAL_KINDS
    assert SourceExpressionResidualKind.PARSE_ERROR in PARSE_LEVEL_RESIDUAL_KINDS
    assert PARSE_LEVEL_RESIDUAL_KINDS & GRAMMAR_SIDE_RESIDUAL_KINDS == {SourceExpressionResidualKind.PARSER_DECLINED}


# ---------------------------------------------------------------------------
# Determinism
# ---------------------------------------------------------------------------


_HASHSEED_SCRIPT = """
import sys
from lawvm.finland.johtolause.api import parse_clause
for text in sys.argv[1:]:
    print(parse_clause(text).source_expression_denominator.account_root)
"""


def test_account_roots_are_identical_across_three_hash_seeds() -> None:
    texts = (_EXACT_REPLACE, _INSERTION, _CONTINUATION, _DECLINED, "muutetaan 3 ja 4 § ja 5 §")
    outputs: list[str] = []
    for seed in ("0", "1", "2"):
        env = dict(os.environ)
        env["PYTHONHASHSEED"] = seed
        completed = subprocess.run(
            [sys.executable, "-c", _HASHSEED_SCRIPT, *texts],
            env=env,
            check=True,
            capture_output=True,
            text=True,
            cwd=str(_REPO_ROOT),
        )
        outputs.append(completed.stdout)
    assert outputs[0] == outputs[1] == outputs[2]
    assert len(outputs[0].split()) == len(texts)


def test_account_root_is_invariant_under_emission_order_permutation() -> None:
    def build(order: tuple[int, ...]) -> SourceExpressionDenominatorAccount:
        recorder = _recorder()
        recorder.record_verb_group(SourceVerb.MUUTTAA)
        events = (
            lambda: recorder.record_expression(_draft((1, 3), "3"), action=SourceVerb.MUUTTAA),
            lambda: recorder.record_expression(_draft((5, 7), "4"), action=SourceVerb.MUUTTAA),
            lambda: recorder.record_residual(SourceExpressionResidualKind.CONTINUATION_CONSUMED, "a", span=(8, 9)),
            lambda: recorder.record_residual(
                SourceExpressionResidualKind.NON_SECTION_TARGET, "b", action=SourceVerb.MUUTTAA
            ),
            lambda: recorder.record_residual(SourceExpressionResidualKind.CONTINUATION_CONSUMED, "a", span=(8, 9)),
        )
        for index in order:
            events[index]()
        return _finish(recorder, residual_kinds=("unconsumed_tokens",))

    forward = build((0, 1, 2, 3, 4))
    permuted = build((4, 3, 1, 0, 2))
    assert forward.account_root == permuted.account_root
    assert [unit.source_order for unit in forward.expressions] != [unit.source_order for unit in permuted.expressions]
    assert forward != permuted


def test_action_order_is_semantic_and_committed() -> None:
    def build(actions: tuple[SourceVerb, ...]) -> SourceExpressionDenominatorAccount:
        recorder = _recorder()
        for action in actions:
            recorder.record_verb_group(action)
        return _finish(recorder)

    assert (
        build((SourceVerb.KUMOTA, SourceVerb.MUUTTAA)).account_root
        != build((SourceVerb.MUUTTAA, SourceVerb.KUMOTA)).account_root
    )


def test_module_constants_are_the_declared_schema_ids() -> None:
    assert denominator_module.SOURCE_EXPRESSION_DENOMINATOR_SCHEMA == "lawvm.fi.source_expression_denominator.v1"
    overflow = SourceExpressionDenominatorOverflow(
        source_hash=_HASH,
        category=SourceExpressionOverflowCategory.RESIDUALS,
        omitted_count=2,
        omitted_digest="sha256:" + "a" * 64,
    )
    assert overflow.root.startswith("sha256:")
    with pytest.raises(SourceExpressionDenominatorError, match="at least one"):
        SourceExpressionDenominatorOverflow(
            source_hash=_HASH,
            category=SourceExpressionOverflowCategory.RESIDUALS,
            omitted_count=0,
            omitted_digest="sha256:" + "a" * 64,
        )


def test_residual_builder_uses_named_detail_and_identity_carriers() -> None:
    bounded = denominator_module._bounded_detail("detail")
    assert type(bounded) is denominator_module._BoundedResidualDetail
    assert (
        bounded.retained,
        bounded.truncated,
        bounded.digest,
    ) == (
        "detail",
        False,
        residual_detail_digest("detail"),
    )
    recorder = _recorder()
    recorder.record_residual(
        SourceExpressionResidualKind.CONTINUATION_CONSUMED,
        "detail",
    )
    (identity,) = recorder._residuals
    assert type(identity) is denominator_module._ResidualIdentityKey
    assert identity.kind is SourceExpressionResidualKind.CONTINUATION_CONSUMED
    assert identity.detail_digest == bounded.digest
    positional_constructor = cast(
        Any,
        denominator_module._BoundedResidualDetail,
    )
    with pytest.raises(TypeError):
        positional_constructor(
            "detail",
            False,
            bounded.digest,
        )


# ---------------------------------------------------------------------------
# Structural observation totality
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    (
        "text",
        "expression_count",
        "nested_span",
        "chapter_scope",
        "part_scope",
        "labels",
        "request_expression_spans",
        "continuation_span",
    ),
    (
        (
            "muutetaan 1-5 §, lukuun ottamatta 3 §:n 1 ja 2 momenttia",
            2,
            (8, 14),
            (SourceExpressionScopeKind.UNSPECIFIED, None),
            (SourceExpressionScopeKind.UNSPECIFIED, None),
            ("3",),
            ((1, 5),),
            (6, 14),
        ),
        (
            "muutetaan 2 luvun otsikko, mainitun luvun 1 §:n numero 144:ksi, "
            "2 §:n numero 145:ksi",
            2,
            (7, 11),
            (SourceExpressionScopeKind.INHERITED, "2"),
            (SourceExpressionScopeKind.UNSPECIFIED, None),
            ("1",),
            ((12, 16),),
            (7, 11),
        ),
        (
            "muutetaan II A osan numero III:ksi, mainitun osan 1 luvun "
            "1 §:n numero 136:ksi, 2 §:n numero 137:ksi, "
            "3 §:n numero 138:ksi",
            3,
            (9, 15),
            (SourceExpressionScopeKind.EXPLICIT, "1"),
            (SourceExpressionScopeKind.INHERITED, "IIa"),
            ("1",),
            ((16, 20), (21, 25)),
            (9, 15),
        ),
    ),
    ids=("exception", "chapter-resumption", "part-resumption"),
)
def test_r1_nested_section_emissions_are_denominator_only_expressions(
    text: str,
    expression_count: int,
    nested_span: tuple[int, int],
    chapter_scope: tuple[SourceExpressionScopeKind, str | None],
    part_scope: tuple[SourceExpressionScopeKind, str | None],
    labels: tuple[str, ...],
    request_expression_spans: tuple[tuple[int, int], ...],
    continuation_span: tuple[int, int],
) -> None:
    request = SourceExpressionPopulationRequest.exact_whole_section_replace(
        statute_id=_STATUTE_ID
    )
    plain = parse_clause(text, statute_id=_STATUTE_ID)
    requested = parse_clause(
        text,
        statute_id=_STATUTE_ID,
        source_expression_request=request,
    )
    account = plain.source_expression_denominator
    assert type(account) is SourceExpressionDenominatorAccount
    assert account == requested.source_expression_denominator
    assert account.parser_lane is SourceExpressionParserLane.GRAMMAR_OWNED
    assert account.expression_count == expression_count
    nested = next(unit for unit in account.expressions if unit.draft.span == nested_span)
    assert nested.action is SourceVerb.MUUTTAA
    assert (nested.draft.chapter_scope.kind, nested.draft.chapter_scope.value) == chapter_scope
    assert (nested.draft.part_scope.kind, nested.draft.part_scope.value) == part_scope
    assert tuple(number.number + number.suffix for number in nested.draft.numbers) == labels
    if nested_span == (8, 14):
        assert nested.draft.form is SourceExpressionForm.SUFFIX
        assert tuple(reference.momentti for reference in nested.draft.subreferences) == (
            1,
            2,
        )
        assert nested.draft.renumber_targets == ()
    else:
        assert nested.draft.form is SourceExpressionForm.RENUMBER
        assert nested.draft.subreferences == ()
        assert tuple(
            number.number for number in nested.draft.renumber_targets
        ) == ("136" if part_scope[1] == "IIa" else "144",)
    assert any(
        residual.kind is SourceExpressionResidualKind.CONTINUATION_CONSUMED
        and residual.action is SourceVerb.MUUTTAA
        and residual.span == continuation_span
        for residual in account.residuals
    )
    population = requested.source_expression_population
    assert population is not None
    assert tuple(expression.span for expression in population.observed_expressions) == request_expression_spans
    assert type(check_source_expression_denominator(account)) is SourceExpressionDenominatorAgreement
    assert account.authorizes_mutation is False
    assert account.replay_authorized is False


@pytest.mark.parametrize(
    ("module_name", "text", "nested_span", "replacement_label"),
    (
        (
            "tail",
            "muutetaan 1-5 §, lukuun ottamatta 3 §:n 1 ja 2 momenttia",
            (8, 14),
            "4",
        ),
        (
            "backrefs",
            "muutetaan 2 luvun otsikko, mainitun luvun 1 §:n numero 144:ksi, "
            "2 §:n numero 145:ksi",
            (7, 11),
            "3",
        ),
        (
            "backrefs",
            "muutetaan II A osan numero III:ksi, mainitun osan 1 luvun "
            "1 §:n numero 136:ksi, 2 §:n numero 137:ksi, "
            "3 §:n numero 138:ksi",
            (9, 15),
            "4",
        ),
    ),
    ids=("exception", "chapter-resumption", "part-resumption"),
)
def test_r2_nested_section_identity_changes_with_detached_label(
    module_name: str,
    text: str,
    nested_span: tuple[int, int],
    replacement_label: str,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from lawvm.finland.johtolause.grammar import backrefs, tail

    module = tail if module_name == "tail" else backrefs
    original_emit = module.emit_section_nodes
    baseline = _account(text)

    def emit_with_changed_label(
        parsed: Any,
        *args: Any,
        **kwargs: Any,
    ) -> list[Any]:
        if (parsed.span.start, parsed.span.end) == nested_span:
            parsed = replace(parsed, nums=((replacement_label, ""),))
        return original_emit(parsed, *args, **kwargs)

    monkeypatch.setattr(module, "emit_section_nodes", emit_with_changed_label)
    changed = _account(text)
    assert changed.source_hash == baseline.source_hash
    assert changed.account_root != baseline.account_root
    nested = next(unit for unit in changed.expressions if unit.draft.span == nested_span)
    assert tuple(number.number for number in nested.draft.numbers) == (
        replacement_label,
    )
    assert type(check_source_expression_denominator(changed)) is SourceExpressionDenominatorAgreement


def test_r1_nearby_ordinary_sections_keep_one_expression_per_emission() -> None:
    account = _account("muutetaan 3 § ja 4 §")

    assert account.expression_count == 2
    assert tuple(unit.draft.span for unit in account.expressions) == ((1, 3), (4, 6))
    assert account.residuals == ()


def test_r2_word_skip_retry_keeps_governing_action_denominator_only() -> None:
    text = (
        "lisätään 4 §:ään uusi 2 momentti ja päätökseen "
        "uuden 4 a §:n seuraavasti:"
    )
    request = SourceExpressionPopulationRequest.exact_whole_section_replace(
        statute_id=_STATUTE_ID
    )
    plain = parse_clause(text, statute_id=_STATUTE_ID)
    requested = parse_clause(
        text,
        statute_id=_STATUTE_ID,
        source_expression_request=request,
    )
    account = plain.source_expression_denominator
    assert type(account) is SourceExpressionDenominatorAccount
    assert account == requested.source_expression_denominator
    assert account.parser_lane is SourceExpressionParserLane.GRAMMAR_OWNED
    target_rows = tuple(
        residual
        for residual in account.residuals
        if residual.kind is SourceExpressionResidualKind.NON_SECTION_TARGET
    )
    assert tuple((row.action, row.span) for row in target_rows) == (
        (SourceVerb.LISATA, (1, 6)),
        (SourceVerb.LISATA, (8, 12)),
    )
    without_known_action = replace(target_rows[1], action=None)
    assert without_known_action.root != target_rows[1].root
    population = requested.source_expression_population
    assert population is not None
    request_target_actions = tuple(
        terminal.action
        for terminal in population.terminals
        if terminal.code is SourceExpressionTerminalCode.UNSUPPORTED_TARGET_SHAPE
    )
    assert request_target_actions == (SourceVerb.LISATA, None)
    assert (
        population.observation_root
        == "sha256:3becad74021f6bb72413c37c4a17208111998757df4667828abaa0cf893d885f"
    )
    assert type(check_source_expression_denominator(account)) is SourceExpressionDenominatorAgreement


@pytest.mark.parametrize(
    ("amendment_id", "retry_span"),
    (
        ("1981/227", (43, 47)),
        ("1994/1134", (14, 18)),
        ("1995/49", (48, 52)),
    ),
)
def test_r2_archived_word_skip_retry_keeps_governing_action(
    amendment_id: str,
    retry_span: tuple[int, int],
) -> None:
    store = get_corpus_store(readonly=True)
    try:
        source = store.read_source(amendment_id)
    finally:
        store.close()
    assert source is not None
    text = " ".join(get_johtolause(source).split())
    result = parse_clause(text)
    account = result.source_expression_denominator
    assert type(account) is SourceExpressionDenominatorAccount
    row = next(
        residual
        for residual in account.residuals
        if residual.kind is SourceExpressionResidualKind.NON_SECTION_TARGET
        and residual.span == retry_span
    )
    assert row.action is SourceVerb.LISATA
    assert type(check_source_expression_denominator(account)) is SourceExpressionDenominatorAgreement


def test_section_and_target_observation_population_has_structural_context() -> None:
    production_paths = (
        _REPO_ROOT / "src/lawvm/finland/johtolause/grammar/parser.py",
        _REPO_ROOT / "src/lawvm/finland/johtolause/grammar/tail.py",
        _REPO_ROOT / "src/lawvm/finland/johtolause/grammar/backrefs.py",
    )
    calls: dict[str, list[ast.Call]] = {
        "emit_chapter_backref_nodes": [],
        "emit_exception_nodes": [],
        "emit_part_backref_nodes": [],
        "emit_section_nodes": [],
        "_recognize_one_target": [],
    }
    for path in production_paths:
        tree = ast.parse(path.read_text(encoding="utf-8"))
        for node in ast.walk(tree):
            if not isinstance(node, ast.Call):
                continue
            name = (
                node.func.id
                if isinstance(node.func, ast.Name)
                else node.func.attr
                if isinstance(node.func, ast.Attribute)
                else ""
            )
            if name in calls:
                calls[name].append(node)

    assert {name: len(sites) for name, sites in calls.items()} == {
        "emit_chapter_backref_nodes": 1,
        "emit_exception_nodes": 1,
        "emit_part_backref_nodes": 1,
        "emit_section_nodes": 5,
        "_recognize_one_target": 8,
    }
    for sites in calls.values():
        for call in sites:
            assert any(
                keyword.arg == "observation" for keyword in call.keywords
            )

    sections_path = (
        _REPO_ROOT / "src/lawvm/finland/johtolause/grammar/sections.py"
    )
    sections_tree = ast.parse(sections_path.read_text(encoding="utf-8"))
    record_calls = [
        node
        for node in ast.walk(sections_tree)
        if isinstance(node, ast.Call)
        and isinstance(node.func, ast.Name)
        and node.func.id == "_record_source_expression_section"
    ]
    assert len(record_calls) == 1
