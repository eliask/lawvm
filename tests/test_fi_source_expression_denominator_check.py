"""Independent-checker tests for the request-free source-expression denominator.

Every guard of ``source_expression_denominator_check`` has an isolating
forgery: the forged account is re-rooted with the checker's own stored-field
recipe so that only the targeted relation fails.  The meta-test proves each
guard is load-bearing (removing it would let its forgery pass) by requiring
that every forgery fires exactly its declared code set and that the suite
covers every code in the closed vocabulary.
"""

import ast
import hashlib
from collections.abc import Callable
from dataclasses import replace
from pathlib import Path
from typing import Any, cast

import pytest

from lawvm.finland.johtolause import source_expression_denominator as emitter
from lawvm.finland.johtolause import source_expression_denominator_check as checker
from lawvm.finland.johtolause.api import parse_clause
from lawvm.finland.johtolause.dotted_coordinate import DottedProvisionCoordinate
from lawvm.finland.johtolause.source_expression_denominator import (
    SourceExpressionDenominatorAbsence,
    SourceExpressionDenominatorAccount,
    SourceExpressionDenominatorError,
    SourceExpressionDenominatorOverflow,
    SourceExpressionDenominatorRecorder,
    SourceExpressionParserLane,
    SourceExpressionResidualKind,
    SourceExpressionResidualUnit,
    SourceExpressionUnit,
)
from lawvm.finland.johtolause.source_expression_denominator_check import (
    SourceExpressionDenominatorAgreement,
    SourceExpressionDenominatorCheckCode,
    SourceExpressionDenominatorDisagreement,
    SourceExpressionSourceHashBinding,
    check_account_root,
    check_source_expression_denominator,
)
from lawvm.finland.johtolause.source_expression_population import (
    SourceExpressionForm,
    SourceExpressionNumber,
    SourceExpressionScope,
    SourceExpressionScopeKind,
    SourceExpressionSectionDraft,
)
from lawvm.finland.source_verb import SourceVerb

Code = SourceExpressionDenominatorCheckCode
_EXACT_REPLACE = "muutetaan asetuksen (127/2023) 3 ja 4 § seuraavasti:"
_INSERTION = "lisätään uusi 3 § ja uusi 4 §"
_CONTINUATION = "muutetaan 3 ja 4 § ja sen edelle uusi väliotsikko"
_TWO_EXPRESSIONS = "muutetaan 3 ja 4 § ja 5 §"
_HASH = hashlib.sha256(b"checker fixture").hexdigest()
_OTHER_HASH = hashlib.sha256(b"other checker fixture").hexdigest()
_UNSPECIFIED = SourceExpressionScope(SourceExpressionScopeKind.UNSPECIFIED)


def _parsed(text: str) -> SourceExpressionDenominatorAccount:
    account = parse_clause(text).source_expression_denominator
    assert type(account) is SourceExpressionDenominatorAccount
    return account


def _draft(span: tuple[int, int], *labels: str) -> SourceExpressionSectionDraft:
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
        last_separator_is_conjunction=False,
    )


def _empty_account() -> SourceExpressionDenominatorAccount:
    recorder = SourceExpressionDenominatorRecorder(source_hash=_HASH, parser_token_count=0)
    return recorder.finish(parser_lane="grammar_owned", parse_error=None, residual_kinds=())


def _overflowing_account() -> SourceExpressionDenominatorAccount:
    recorder = SourceExpressionDenominatorRecorder(source_hash=_HASH, parser_token_count=1000)
    for index in range(emitter.MAX_RETAINED_EXPRESSIONS + 2):
        recorder.record_expression(_draft((index, index + 1), "3"), action=SourceVerb.MUUTTAA)
    return recorder.finish(parser_lane="grammar_owned", parse_error=None, residual_kinds=())


def _set(target: object, **fields: Any) -> None:
    for name, value in fields.items():
        object.__setattr__(target, name, value)


def _reroot(account: SourceExpressionDenominatorAccount) -> None:
    """Re-seal the stored fields with the checker's own recipe (self-consistent forgery)."""
    _set(
        account,
        account_root=check_account_root(
            source_hash=account.source_hash,
            parser_token_count=account.parser_token_count,
            parser_lane=account.parser_lane,
            actions=account.actions,
            expression_roots=tuple(unit.root for unit in account.expressions),
            residual_roots=tuple(unit.root for unit in account.residuals),
            overflow_roots=tuple(unit.root for unit in account.overflows),
            action_count=account.action_count,
            expression_count=account.expression_count,
            residual_count=account.residual_count,
            unit_count=account.unit_count,
        ),
    )


def _codes(verdict: object) -> tuple[Code, ...]:
    assert type(verdict) is SourceExpressionDenominatorDisagreement
    return tuple(finding.code for finding in verdict.findings)


# ---------------------------------------------------------------------------
# Agreement on real parses; typed outcome, never a boolean
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("text", (_EXACT_REPLACE, _INSERTION, _CONTINUATION, _TWO_EXPRESSIONS, "muutetaan otsikko"))
def test_checker_agrees_with_every_maintained_parse_and_binds_the_input(text: str) -> None:
    result = parse_clause(text)
    account = result.source_expression_denominator
    assert type(account) is SourceExpressionDenominatorAccount
    bound = check_source_expression_denominator(account, parser_input_text=result.parser_input_text)
    unbound = check_source_expression_denominator(account)
    assert type(bound) is SourceExpressionDenominatorAgreement
    assert type(unbound) is SourceExpressionDenominatorAgreement
    assert bound.source_hash_binding is SourceExpressionSourceHashBinding.BOUND_TO_PARSER_INPUT
    assert unbound.source_hash_binding is SourceExpressionSourceHashBinding.UNBOUND
    assert bound.account_root == account.account_root
    assert bound.unit_count == account.unit_count == bound.expression_count + bound.residual_count
    assert bound.guard_count == checker._GUARD_COUNT


def test_checker_returns_typed_outcomes_without_status_dunders() -> None:
    for outcome in (SourceExpressionDenominatorAgreement, SourceExpressionDenominatorDisagreement):
        assert "__bool__" not in outcome.__dict__
        assert "__len__" not in outcome.__dict__
        assert "__iter__" not in outcome.__dict__
    with pytest.raises(ValueError, match="at least one finding"):
        SourceExpressionDenominatorDisagreement(findings=())


def test_checker_and_emitter_schema_constants_agree() -> None:
    assert checker.CHECK_SCHEMA == emitter.SOURCE_EXPRESSION_DENOMINATOR_SCHEMA
    assert checker.CHECK_EXPRESSION_DOMAIN == emitter.SOURCE_EXPRESSION_DENOMINATOR_EXPRESSION_DOMAIN
    assert checker.CHECK_RESIDUAL_DOMAIN == emitter.SOURCE_EXPRESSION_DENOMINATOR_RESIDUAL_DOMAIN
    assert checker.CHECK_OVERFLOW_DOMAIN == emitter.SOURCE_EXPRESSION_DENOMINATOR_OVERFLOW_DOMAIN
    assert checker.CHECK_DETAIL_DOMAIN == emitter.SOURCE_EXPRESSION_DENOMINATOR_DETAIL_DOMAIN
    assert checker.CHECK_MAX_RETAINED_EXPRESSIONS == emitter.MAX_RETAINED_EXPRESSIONS
    assert checker.CHECK_MAX_RETAINED_ORDINARY_RESIDUALS == emitter.MAX_RETAINED_ORDINARY_RESIDUALS
    assert checker.CHECK_MAX_RETAINED_ACTIONS == emitter.MAX_RETAINED_ACTIONS
    assert checker.CHECK_MAX_RESIDUAL_DETAIL_CHARS == emitter.MAX_RESIDUAL_DETAIL_CHARS
    assert checker.CHECK_MAX_EXPRESSION_MEMBER_COUNT == emitter.MAX_EXPRESSION_MEMBER_COUNT
    assert checker.CHECK_MAX_EXPRESSION_LABEL_CHARS == emitter.MAX_EXPRESSION_LABEL_CHARS


def test_checker_rejects_absence_and_lying_subclass_as_account_type() -> None:
    absent = check_source_expression_denominator(
        cast(Any, SourceExpressionDenominatorAbsence.RESULT_NOT_FROM_MAINTAINED_PARSE)
    )
    assert _codes(absent) == (Code.ACCOUNT_TYPE,)

    # ``@final`` is a static seal only; the runtime guard is ``type() is``.
    class LyingAccount(SourceExpressionDenominatorAccount):  # ty: ignore[subclass-of-final-class]
        pass

    real = _parsed(_EXACT_REPLACE)
    lying = LyingAccount(
        source_hash=real.source_hash,
        parser_token_count=real.parser_token_count,
        parser_lane=real.parser_lane,
        actions=real.actions,
        expressions=real.expressions,
        residuals=real.residuals,
        overflows=real.overflows,
    )
    assert _codes(check_source_expression_denominator(lying)) == (Code.ACCOUNT_TYPE,)


# ---------------------------------------------------------------------------
# Isolating forgeries: one per guarded relation
# ---------------------------------------------------------------------------


def _forge_authority(monkeypatch: pytest.MonkeyPatch) -> tuple[SourceExpressionDenominatorAccount, str | None]:
    account = _parsed(_EXACT_REPLACE)
    monkeypatch.setattr(SourceExpressionDenominatorAccount, "authorizes_mutation", True)
    return account, None


def _forge_source_hash_malformed(_: pytest.MonkeyPatch) -> tuple[SourceExpressionDenominatorAccount, str | None]:
    account = _empty_account()
    _set(account, source_hash="not-a-digest")
    return account, None


def _forge_source_hash_unbound(_: pytest.MonkeyPatch) -> tuple[SourceExpressionDenominatorAccount, str | None]:
    return _parsed(_EXACT_REPLACE), "some other parser input"


def _forge_token_count(_: pytest.MonkeyPatch) -> tuple[SourceExpressionDenominatorAccount, str | None]:
    account = _empty_account()
    _set(account, parser_token_count=-1)
    _reroot(account)
    return account, None


def _forge_lane_type(_: pytest.MonkeyPatch) -> tuple[SourceExpressionDenominatorAccount, str | None]:
    account = _parsed(_EXACT_REPLACE)
    _set(account, parser_lane="grammar_owned")
    return account, None


def _forge_population_type(_: pytest.MonkeyPatch) -> tuple[SourceExpressionDenominatorAccount, str | None]:
    account = _parsed(_EXACT_REPLACE)
    _set(account, actions=list(account.actions))
    return account, None


def _forge_action_type(_: pytest.MonkeyPatch) -> tuple[SourceExpressionDenominatorAccount, str | None]:
    account = _parsed(_EXACT_REPLACE)
    _set(account, actions=("muuttaa",))
    return account, None


def _forge_action_bound(_: pytest.MonkeyPatch) -> tuple[SourceExpressionDenominatorAccount, str | None]:
    account = _empty_account()
    actions = tuple(SourceVerb.MUUTTAA for _ in range(emitter.MAX_RETAINED_ACTIONS + 1))
    _set(account, actions=actions, action_count=len(actions))
    _reroot(account)
    return account, None


def _forge_expression_type(_: pytest.MonkeyPatch) -> tuple[SourceExpressionDenominatorAccount, str | None]:
    account = _parsed(_EXACT_REPLACE)
    _set(account, expressions=(object(),))
    return account, None


def _forge_residual_type(_: pytest.MonkeyPatch) -> tuple[SourceExpressionDenominatorAccount, str | None]:
    account = _parsed(_INSERTION)
    _set(account, residuals=(object(),))
    return account, None


def _forge_overflow_type(_: pytest.MonkeyPatch) -> tuple[SourceExpressionDenominatorAccount, str | None]:
    account = _overflowing_account()
    _set(account, overflows=(object(),))
    return account, None


def _forge_expression_bound(_: pytest.MonkeyPatch) -> tuple[SourceExpressionDenominatorAccount, str | None]:
    account = _empty_account()
    _set(account, parser_token_count=1000)
    units = tuple(
        SourceExpressionUnit(
            source_hash=_HASH, action=SourceVerb.MUUTTAA, draft=_draft((index, index + 1), "3"), source_order=index
        )
        for index in range(emitter.MAX_RETAINED_EXPRESSIONS + 1)
    )
    _set(account, expressions=units, expression_count=len(units), unit_count=len(units))
    _reroot(account)
    return account, None


def _forge_expression_hash(_: pytest.MonkeyPatch) -> tuple[SourceExpressionDenominatorAccount, str | None]:
    account = _parsed(_EXACT_REPLACE)
    unit = account.expressions[0]
    _set(unit, source_hash=_OTHER_HASH)
    _set(unit, root=checker.check_expression_root(source_hash=_OTHER_HASH, action=unit.action, draft=unit.draft))
    _reroot(account)
    return account, None


def _forge_expression_source_order_invalid(
    _: pytest.MonkeyPatch,
) -> tuple[SourceExpressionDenominatorAccount, str | None]:
    account = _parsed(_EXACT_REPLACE)
    _set(account.expressions[0], source_order=-1)
    return account, None


def _forge_expression_draft(_: pytest.MonkeyPatch) -> tuple[SourceExpressionDenominatorAccount, str | None]:
    account = _parsed(_EXACT_REPLACE)
    _set(account.expressions[0].draft, witness_rule_id="")
    return account, None


def _forge_expression_span(_: pytest.MonkeyPatch) -> tuple[SourceExpressionDenominatorAccount, str | None]:
    account = _parsed(_EXACT_REPLACE)
    _set(account, parser_token_count=account.expressions[0].draft.span[1] - 1)
    _reroot(account)
    return account, None


def _forge_expression_root(_: pytest.MonkeyPatch) -> tuple[SourceExpressionDenominatorAccount, str | None]:
    account = _parsed(_EXACT_REPLACE)
    _set(account.expressions[0], root="sha256:" + "0" * 64)
    _reroot(account)
    return account, None


def _forge_residual_bound(_: pytest.MonkeyPatch) -> tuple[SourceExpressionDenominatorAccount, str | None]:
    account = _empty_account()
    units = tuple(
        SourceExpressionResidualUnit(
            source_hash=_HASH,
            kind=SourceExpressionResidualKind.PARSE_RESULT_RESIDUAL,
            action=None,
            span=None,
            detail=f"residual_kind=r{index}",
            detail_truncated=False,
            detail_digest=emitter.residual_detail_digest(f"residual_kind=r{index}"),
            multiplicity=1,
            first_source_order=index,
        )
        for index in range(emitter.MAX_RETAINED_ORDINARY_RESIDUALS + 1)
    )
    _set(account, residuals=units, residual_count=len(units), unit_count=len(units))
    _reroot(account)
    return account, None


def _forge_residual_hash(_: pytest.MonkeyPatch) -> tuple[SourceExpressionDenominatorAccount, str | None]:
    account = _parsed(_INSERTION)
    unit = account.residuals[0]
    _set(unit, source_hash=_OTHER_HASH)
    _set(
        unit,
        root=checker.check_residual_root(
            source_hash=_OTHER_HASH,
            kind=unit.kind,
            action=unit.action,
            span=unit.span,
            detail_digest=unit.detail_digest,
            multiplicity=unit.multiplicity,
        ),
    )
    _reroot(account)
    return account, None


def _forge_residual_shape(_: pytest.MonkeyPatch) -> tuple[SourceExpressionDenominatorAccount, str | None]:
    account = _parsed(_CONTINUATION)
    _set(account.residuals[0], kind=SourceExpressionResidualKind.PARSE_ERROR)
    return account, None


def _forge_residual_detail(_: pytest.MonkeyPatch) -> tuple[SourceExpressionDenominatorAccount, str | None]:
    account = _parsed(_INSERTION)
    _set(account.residuals[0], detail="a different witness")
    return account, None


def _forge_residual_multiplicity(_: pytest.MonkeyPatch) -> tuple[SourceExpressionDenominatorAccount, str | None]:
    account = _parsed(_INSERTION)
    unit = account.residuals[0]
    original_multiplicity = unit.multiplicity
    _set(unit, multiplicity=0)
    _set(
        unit,
        root=checker.check_residual_root(
            source_hash=unit.source_hash,
            kind=unit.kind,
            action=unit.action,
            span=unit.span,
            detail_digest=unit.detail_digest,
            multiplicity=0,
        ),
    )
    _set(
        account,
        residual_count=account.residual_count - original_multiplicity,
        unit_count=account.unit_count - original_multiplicity,
    )
    _reroot(account)
    return account, None


def _forge_residual_span(_: pytest.MonkeyPatch) -> tuple[SourceExpressionDenominatorAccount, str | None]:
    account = _parsed(_CONTINUATION)
    residual_span = account.residuals[0].span
    assert residual_span is not None
    _set(account, parser_token_count=residual_span[1] - 1)
    _reroot(account)
    return account, None


def _forge_residual_identity(_: pytest.MonkeyPatch) -> tuple[SourceExpressionDenominatorAccount, str | None]:
    account = _parsed(_INSERTION)
    unit = account.residuals[0]
    twin = replace(unit, first_source_order=unit.first_source_order + 100)
    _set(
        account,
        residuals=(unit, twin),
    )
    _reroot(account)
    return account, None


def _forge_residual_root(_: pytest.MonkeyPatch) -> tuple[SourceExpressionDenominatorAccount, str | None]:
    account = _parsed(_INSERTION)
    _set(account.residuals[0], root="sha256:" + "1" * 64)
    _reroot(account)
    return account, None


def _forge_overflow_hash(_: pytest.MonkeyPatch) -> tuple[SourceExpressionDenominatorAccount, str | None]:
    account = _overflowing_account()
    overflow = account.overflows[0]
    _set(overflow, source_hash=_OTHER_HASH)
    _set(
        overflow,
        root=checker.check_overflow_root(
            source_hash=_OTHER_HASH,
            category=overflow.category,
            omitted_count=overflow.omitted_count,
            omitted_digest=overflow.omitted_digest,
        ),
    )
    _reroot(account)
    return account, None


def _forge_overflow_category(_: pytest.MonkeyPatch) -> tuple[SourceExpressionDenominatorAccount, str | None]:
    account = _overflowing_account()
    overflow = account.overflows[0]
    _set(
        account,
        overflows=(overflow, overflow),
        expression_count=account.expression_count + overflow.omitted_count,
        unit_count=account.unit_count + overflow.omitted_count,
    )
    _reroot(account)
    return account, None


def _forge_overflow_invalid(_: pytest.MonkeyPatch) -> tuple[SourceExpressionDenominatorAccount, str | None]:
    account = _overflowing_account()
    overflow = account.overflows[0]
    omitted = overflow.omitted_count
    _set(overflow, omitted_count=0)
    _set(
        overflow,
        root=checker.check_overflow_root(
            source_hash=overflow.source_hash,
            category=overflow.category,
            omitted_count=0,
            omitted_digest=overflow.omitted_digest,
        ),
    )
    _set(account, expression_count=account.expression_count - omitted, unit_count=account.unit_count - omitted)
    _reroot(account)
    return account, None


def _forge_overflow_root(_: pytest.MonkeyPatch) -> tuple[SourceExpressionDenominatorAccount, str | None]:
    account = _overflowing_account()
    _set(account.overflows[0], root="sha256:" + "2" * 64)
    _reroot(account)
    return account, None


def _forge_source_order(_: pytest.MonkeyPatch) -> tuple[SourceExpressionDenominatorAccount, str | None]:
    account = _parsed(_TWO_EXPRESSIONS)
    _set(account.expressions[1], source_order=account.expressions[0].source_order)
    return account, None


def _forge_lane_relation(_: pytest.MonkeyPatch) -> tuple[SourceExpressionDenominatorAccount, str | None]:
    account = _parsed(_EXACT_REPLACE)
    _set(account, parser_lane=SourceExpressionParserLane.LEGACY_REFERENCE_FALLBACK)
    _reroot(account)
    return account, None


def _forge_action_count(_: pytest.MonkeyPatch) -> tuple[SourceExpressionDenominatorAccount, str | None]:
    account = _parsed(_EXACT_REPLACE)
    _set(account, action_count=account.action_count + 1)
    _reroot(account)
    return account, None


def _forge_expression_count(_: pytest.MonkeyPatch) -> tuple[SourceExpressionDenominatorAccount, str | None]:
    account = _parsed(_EXACT_REPLACE)
    _set(account, expression_count=account.expression_count + 1)
    _reroot(account)
    return account, None


def _forge_residual_count(_: pytest.MonkeyPatch) -> tuple[SourceExpressionDenominatorAccount, str | None]:
    account = _parsed(_INSERTION)
    _set(account, residual_count=account.residual_count + 1)
    _reroot(account)
    return account, None


def _forge_unit_count(_: pytest.MonkeyPatch) -> tuple[SourceExpressionDenominatorAccount, str | None]:
    account = _parsed(_EXACT_REPLACE)
    _set(account, unit_count=account.unit_count + 1)
    _reroot(account)
    return account, None


def _forge_account_root(_: pytest.MonkeyPatch) -> tuple[SourceExpressionDenominatorAccount, str | None]:
    account = _parsed(_EXACT_REPLACE)
    _set(account, account_root="sha256:" + "3" * 64)
    return account, None


_FORGERIES: tuple[
    tuple[str, Callable[[pytest.MonkeyPatch], tuple[SourceExpressionDenominatorAccount, str | None]], frozenset[Code]],
    ...,
] = (
    ("authority_constant", _forge_authority, frozenset({Code.AUTHORITY_CONSTANT_ALTERED})),
    ("source_hash_malformed", _forge_source_hash_malformed, frozenset({Code.SOURCE_HASH_MALFORMED})),
    ("source_hash_unbound", _forge_source_hash_unbound, frozenset({Code.SOURCE_HASH_UNBOUND_TO_PARSER_INPUT})),
    ("token_count", _forge_token_count, frozenset({Code.PARSER_TOKEN_COUNT_INVALID})),
    ("lane_type", _forge_lane_type, frozenset({Code.PARSER_LANE_TYPE})),
    ("population_type", _forge_population_type, frozenset({Code.POPULATION_TYPE})),
    ("action_type", _forge_action_type, frozenset({Code.ACTION_TYPE})),
    ("action_bound", _forge_action_bound, frozenset({Code.ACTION_BOUND_EXCEEDED})),
    ("expression_type", _forge_expression_type, frozenset({Code.EXPRESSION_TYPE})),
    ("residual_type", _forge_residual_type, frozenset({Code.RESIDUAL_TYPE})),
    ("overflow_type", _forge_overflow_type, frozenset({Code.OVERFLOW_TYPE})),
    ("expression_bound", _forge_expression_bound, frozenset({Code.EXPRESSION_BOUND_EXCEEDED})),
    ("expression_hash", _forge_expression_hash, frozenset({Code.EXPRESSION_SOURCE_HASH_MISMATCH})),
    (
        "expression_source_order_invalid",
        _forge_expression_source_order_invalid,
        frozenset({Code.EXPRESSION_SOURCE_ORDER_INVALID}),
    ),
    ("expression_draft", _forge_expression_draft, frozenset({Code.EXPRESSION_DRAFT_INVALID})),
    ("expression_span", _forge_expression_span, frozenset({Code.EXPRESSION_SPAN_OUT_OF_RANGE})),
    ("expression_root", _forge_expression_root, frozenset({Code.EXPRESSION_ROOT_MISMATCH})),
    ("residual_bound", _forge_residual_bound, frozenset({Code.RESIDUAL_BOUND_EXCEEDED})),
    ("residual_hash", _forge_residual_hash, frozenset({Code.RESIDUAL_SOURCE_HASH_MISMATCH})),
    ("residual_shape", _forge_residual_shape, frozenset({Code.RESIDUAL_SHAPE_INVALID})),
    ("residual_detail", _forge_residual_detail, frozenset({Code.RESIDUAL_DETAIL_COMMITMENT_MISMATCH})),
    ("residual_multiplicity", _forge_residual_multiplicity, frozenset({Code.RESIDUAL_MULTIPLICITY_INVALID})),
    ("residual_span", _forge_residual_span, frozenset({Code.RESIDUAL_SPAN_OUT_OF_RANGE})),
    ("residual_identity", _forge_residual_identity, frozenset({Code.RESIDUAL_IDENTITY_DUPLICATED})),
    ("residual_root", _forge_residual_root, frozenset({Code.RESIDUAL_ROOT_MISMATCH})),
    ("overflow_hash", _forge_overflow_hash, frozenset({Code.OVERFLOW_SOURCE_HASH_MISMATCH})),
    ("overflow_category", _forge_overflow_category, frozenset({Code.OVERFLOW_CATEGORY_DUPLICATED})),
    ("overflow_invalid", _forge_overflow_invalid, frozenset({Code.OVERFLOW_INVALID})),
    ("overflow_root", _forge_overflow_root, frozenset({Code.OVERFLOW_ROOT_MISMATCH})),
    ("source_order", _forge_source_order, frozenset({Code.SOURCE_ORDER_DUPLICATED})),
    ("lane_relation", _forge_lane_relation, frozenset({Code.PARSER_LANE_RELATION_VIOLATED})),
    ("action_count", _forge_action_count, frozenset({Code.ACTION_COUNT_MISMATCH})),
    ("expression_count", _forge_expression_count, frozenset({Code.EXPRESSION_COUNT_MISMATCH})),
    ("residual_count", _forge_residual_count, frozenset({Code.RESIDUAL_COUNT_MISMATCH})),
    ("unit_count", _forge_unit_count, frozenset({Code.UNIT_COUNT_MISMATCH})),
    ("account_root", _forge_account_root, frozenset({Code.ACCOUNT_ROOT_MISMATCH})),
)


@pytest.mark.parametrize(("name", "forge", "expected"), _FORGERIES, ids=[row[0] for row in _FORGERIES])
def test_each_guard_fires_exactly_on_its_isolating_forgery(
    name: str,
    forge: Callable[[pytest.MonkeyPatch], tuple[SourceExpressionDenominatorAccount, str | None]],
    expected: frozenset[Code],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    account, parser_input_text = forge(monkeypatch)
    verdict = check_source_expression_denominator(account, parser_input_text=parser_input_text)
    codes = _codes(verdict)
    assert set(codes) == expected, (name, codes)


def test_diagnostic_census_every_code_is_owned_by_an_isolating_forgery() -> None:
    covered: set[Code] = set()
    for _, _, expected in _FORGERIES:
        assert len(expected) == 1
        (code,) = expected
        assert code not in covered, code
        covered.add(code)
    assert covered | {Code.ACCOUNT_TYPE} == set(Code)


_RUNTIME_GUARD_FORGERIES: tuple[tuple[str, tuple[str, ...]], ...] = (
    ("_guard_authority", ("authority_constant",)),
    (
        "_guard_source_hash",
        ("source_hash_malformed", "source_hash_unbound"),
    ),
    ("_guard_token_count", ("token_count",)),
    ("_guard_actions", ("action_bound",)),
    (
        "_guard_expressions",
        (
            "expression_bound",
            "expression_hash",
            "expression_source_order_invalid",
            "expression_draft",
            "expression_span",
            "expression_root",
        ),
    ),
    (
        "_guard_residuals",
        (
            "residual_bound",
            "residual_hash",
            "residual_shape",
            "residual_detail",
            "residual_multiplicity",
            "residual_span",
            "residual_identity",
            "residual_root",
        ),
    ),
    (
        "_guard_overflows",
        (
            "overflow_hash",
            "overflow_category",
            "overflow_invalid",
            "overflow_root",
        ),
    ),
    ("_guard_source_orders", ("source_order",)),
    ("_guard_lane_relation", ("lane_relation",)),
    (
        "_guard_counts",
        (
            "action_count",
            "expression_count",
            "residual_count",
            "unit_count",
        ),
    ),
    ("_guard_account_root", ("account_root",)),
)
_FORGERY_BY_NAME = {name: (forge, expected) for name, forge, expected in _FORGERIES}


@pytest.mark.parametrize(
    ("guard_name", "forgery_names"),
    _RUNTIME_GUARD_FORGERIES,
    ids=[row[0] for row in _RUNTIME_GUARD_FORGERIES],
)
def test_removing_each_runtime_guard_admits_its_isolating_forgeries(
    guard_name: str,
    forgery_names: tuple[str, ...],
) -> None:
    """Actually remove one guard, prove its rejections die, and restore it."""
    freedom_accounts = (
        _empty_account(),
        _overflowing_account(),
        _parsed(_CONTINUATION),
        _parsed(_TWO_EXPRESSIONS),
    )
    for forgery_name in forgery_names:
        forge, expected = _FORGERY_BY_NAME[forgery_name]
        baseline_patch = pytest.MonkeyPatch()
        try:
            account, parser_input_text = forge(baseline_patch)
            assert (
                set(
                    _codes(
                        check_source_expression_denominator(
                            account,
                            parser_input_text=parser_input_text,
                        )
                    )
                )
                == expected
            )
        finally:
            baseline_patch.undo()

    guard_patch = pytest.MonkeyPatch()
    original_guard = getattr(checker, guard_name)
    guard_patch.setattr(checker, guard_name, lambda *args, **kwargs: ())
    try:
        for forgery_name in forgery_names:
            forge, _ = _FORGERY_BY_NAME[forgery_name]
            forgery_patch = pytest.MonkeyPatch()
            try:
                account, parser_input_text = forge(forgery_patch)
                verdict = check_source_expression_denominator(
                    account,
                    parser_input_text=parser_input_text,
                )
                assert type(verdict) is SourceExpressionDenominatorAgreement
            finally:
                forgery_patch.undo()
        for account in freedom_accounts:
            assert type(check_source_expression_denominator(account)) is SourceExpressionDenominatorAgreement
    finally:
        guard_patch.undo()
    assert getattr(checker, guard_name) is original_guard


def test_forgery_fixtures_agree_before_they_are_forged() -> None:
    for account in (_empty_account(), _overflowing_account(), _parsed(_CONTINUATION), _parsed(_TWO_EXPRESSIONS)):
        assert type(check_source_expression_denominator(account)) is SourceExpressionDenominatorAgreement


def test_checker_reconstructs_the_expression_continuation_span() -> None:
    account = _parsed("kumotaan 29 §, sellaisena kuin se on laissa 732/2008")
    unit = account.expressions[0]
    assert unit.sentinel_continuation_span == (3, 5)
    _set(unit, sentinel_continuation_span=None)

    assert _codes(check_source_expression_denominator(account)) == (Code.EXPRESSION_ROOT_MISMATCH,)


@pytest.mark.parametrize(
    ("text", "target_index", "bad_order", "expected_code"),
    (
        (_EXACT_REPLACE, 0, -1, Code.EXPRESSION_SOURCE_ORDER_INVALID),
        (_EXACT_REPLACE, 0, True, Code.EXPRESSION_SOURCE_ORDER_INVALID),
        (
            _EXACT_REPLACE,
            0,
            "bad-order",
            Code.EXPRESSION_SOURCE_ORDER_INVALID,
        ),
        (_TWO_EXPRESSIONS, 1, 0, Code.SOURCE_ORDER_DUPLICATED),
    ),
    ids=("negative", "bool", "non-integer", "duplicate"),
)
def test_live_api_receiving_boundary_rejects_invalid_expression_source_order(
    text: str,
    target_index: int,
    bad_order: object,
    expected_code: Code,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    original_finish = SourceExpressionDenominatorRecorder.finish

    def forged_finish(
        self: SourceExpressionDenominatorRecorder,
        **kwargs: Any,
    ) -> SourceExpressionDenominatorAccount:
        account = original_finish(self, **kwargs)
        _set(account.expressions[target_index], source_order=bad_order)
        return account

    monkeypatch.setattr(
        SourceExpressionDenominatorRecorder,
        "finish",
        forged_finish,
    )
    with pytest.raises(
        SourceExpressionDenominatorError,
        match=expected_code.value,
    ):
        parse_clause(text)


def test_checker_preserves_valid_source_order_freedom_outside_identity() -> None:
    account = _parsed(_TWO_EXPRESSIONS)
    roots = tuple(unit.root for unit in account.expressions)
    first_order = account.expressions[0].source_order
    second_order = account.expressions[1].source_order
    _set(account.expressions[0], source_order=second_order)
    _set(account.expressions[1], source_order=first_order)

    assert tuple(unit.root for unit in account.expressions) == roots
    assert type(check_source_expression_denominator(account)) is SourceExpressionDenominatorAgreement


def test_checker_excludes_unadmitted_source_orders_from_distinctness() -> None:
    account = _parsed(_TWO_EXPRESSIONS)
    _set(account.expressions[0], source_order=-1)
    _set(account.expressions[1], source_order=-1)

    codes = _codes(check_source_expression_denominator(account))
    assert codes.count(Code.EXPRESSION_SOURCE_ORDER_INVALID) == 2
    assert Code.SOURCE_ORDER_DUPLICATED not in codes


def test_checker_rejects_expression_member_count_beyond_draft_bound() -> None:
    account = _parsed(_EXACT_REPLACE)
    draft = account.expressions[0].draft
    _set(
        draft,
        numbers=tuple(SourceExpressionNumber(str(index)) for index in range(1, 258)),
    )

    assert _codes(check_source_expression_denominator(account)) == (Code.EXPRESSION_DRAFT_INVALID,)


def test_checker_rejects_nonpositive_dotted_coordinate_parts() -> None:
    account = _parsed("muutetaan 3 §:n 1 momentti")
    reference = account.expressions[0].draft.subreferences[0]
    coordinate = DottedProvisionCoordinate(parts=(1, 2))
    _set(coordinate, parts=(1, 0))
    _set(reference, dotted_coordinate=coordinate)

    assert _codes(check_source_expression_denominator(account)) == (Code.EXPRESSION_DRAFT_INVALID,)


def test_checker_validates_residual_kind_before_set_membership() -> None:
    account = _parsed(_INSERTION)
    _set(account.residuals[0], kind=[])

    assert _codes(check_source_expression_denominator(account)) == (Code.RESIDUAL_SHAPE_INVALID,)


def test_checker_reports_every_failed_relation_not_only_the_first() -> None:
    account = _parsed(_TWO_EXPRESSIONS)
    _set(account.expressions[0], root="sha256:" + "0" * 64)
    _set(account, unit_count=account.unit_count + 5)
    verdict = check_source_expression_denominator(account)
    codes = set(_codes(verdict))
    assert {Code.EXPRESSION_ROOT_MISMATCH, Code.UNIT_COUNT_MISMATCH, Code.ACCOUNT_ROOT_MISMATCH} <= codes


def test_checker_does_not_call_the_parser_or_the_recorder(monkeypatch: pytest.MonkeyPatch) -> None:
    account = _parsed(_EXACT_REPLACE)

    def forbidden(*args: object, **kwargs: object) -> object:
        raise AssertionError("checker must not re-enter the parser or recorder")

    monkeypatch.setattr("lawvm.finland.johtolause.api.parse_clause", forbidden)
    monkeypatch.setattr("lawvm.finland.parser_facade.parse_tokens_production", forbidden)
    monkeypatch.setattr(SourceExpressionDenominatorRecorder, "finish", forbidden)
    monkeypatch.setattr(SourceExpressionDenominatorRecorder, "record_expression", forbidden)
    assert type(check_source_expression_denominator(account)) is SourceExpressionDenominatorAgreement


def test_checker_ast_has_no_parser_emitter_or_recorder_reentry() -> None:
    checker_path = Path(checker.__file__)
    tree = ast.parse(checker_path.read_text(encoding="utf-8"))
    forbidden_modules = {
        "lawvm.finland.johtolause.api",
        "lawvm.finland.johtolause.grammar.parser",
        "lawvm.finland.johtolause.grammar.sections",
        "lawvm.finland.parser_facade",
    }
    forbidden_emitter_imports = {
        "SourceExpressionDenominatorRecorder",
        "SourceExpressionParseObserver",
        "account_identity",
        "expression_unit_identity",
        "overflow_identity",
        "residual_detail_digest",
        "residual_unit_identity",
    }
    forbidden_calls = {
        "SourceExpressionDenominatorRecorder",
        "account_identity",
        "emit_section_nodes",
        "expression_unit_identity",
        "grammar_parse",
        "overflow_identity",
        "parse_clause",
        "parse_tokens_production",
        "residual_detail_digest",
        "residual_unit_identity",
    }
    imported_forbidden_modules: set[str] = set()
    imported_forbidden_emitter_names: set[str] = set()
    called_forbidden_names: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            imported_forbidden_modules.update(alias.name for alias in node.names if alias.name in forbidden_modules)
        elif isinstance(node, ast.ImportFrom):
            if node.module in forbidden_modules:
                imported_forbidden_modules.add(node.module)
            if node.module == "lawvm.finland.johtolause.source_expression_denominator":
                imported_forbidden_emitter_names.update(
                    alias.name for alias in node.names if alias.name in forbidden_emitter_imports
                )
        elif isinstance(node, ast.Call):
            called_name = (
                node.func.id
                if isinstance(node.func, ast.Name)
                else node.func.attr
                if isinstance(node.func, ast.Attribute)
                else ""
            )
            if called_name in forbidden_calls:
                called_forbidden_names.add(called_name)
    assert imported_forbidden_modules == set()
    assert imported_forbidden_emitter_names == set()
    assert called_forbidden_names == set()


def test_checker_parser_input_text_must_be_text() -> None:
    with pytest.raises(TypeError, match="parser_input_text"):
        check_source_expression_denominator(_parsed(_EXACT_REPLACE), parser_input_text=cast(Any, b"bytes"))
    assert SourceExpressionDenominatorOverflow is emitter.SourceExpressionDenominatorOverflow
