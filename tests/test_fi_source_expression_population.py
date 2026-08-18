"""Focused tests for the opt-in Finland source-expression observation seam."""

import dataclasses
from dataclasses import fields, is_dataclass, replace

import pytest

from lawvm.finland.johtolause.api import parse_clause
from lawvm.finland.johtolause.source_expression_population import (
    SourceExpressionCoverage,
    SourceExpressionForm,
    SourceExpressionPopulationRequest,
    SourceExpressionPopulationStatus,
    SourceExpressionScope,
    SourceExpressionScopeKind,
    SourceExpressionTerminalCode,
)
from lawvm.finland.source_verb import SourceVerb


_STATUTE_ID = "2026/87"
_EXACT_REPLACE = "muutetaan asetuksen (127/2023) 3 ja 4 § seuraavasti:"


def _population(
    text: str,
    *,
    parse_statute_id: str = _STATUTE_ID,
    request_statute_id: str = _STATUTE_ID,
):
    request = SourceExpressionPopulationRequest.exact_whole_section_replace(
        statute_id=request_statute_id,
    )
    result = parse_clause(
        text,
        statute_id=parse_statute_id,
        source_expression_request=request,
    )
    population = result.source_expression_population
    assert population is not None
    return population


def _codes(population) -> set[SourceExpressionTerminalCode]:
    return {terminal.code for terminal in population.terminals}


def test_exact_full_clause_records_ordered_members_and_closed_coverage() -> None:
    population = _population(_EXACT_REPLACE)

    assert population.population_status is SourceExpressionPopulationStatus.SHAPE_MATCHED
    assert population.terminals == ()
    assert population.authorizes_mutation is False
    assert population.fanout == 2
    assert population.coverage == SourceExpressionCoverage(
        total=1,
        owned=1,
        residual=0,
        benign=0,
        violation=0,
    )

    (expression,) = population.expressions
    assert expression.action is SourceVerb.MUUTTAA
    assert expression.form is SourceExpressionForm.SUFFIX
    assert expression.span == (2, 7)
    assert expression.last_separator_is_conjunction is True
    assert tuple(member.label for member in expression.members) == ("3", "4")
    assert tuple(member.source_order for member in expression.members) == (0, 1)
    assert expression.chapter_scope.kind is SourceExpressionScopeKind.UNSPECIFIED
    assert expression.chapter_scope.value is None
    assert expression.part_scope.kind is SourceExpressionScopeKind.UNSPECIFIED
    assert expression.part_scope.value is None
    assert all(
        member.chapter_scope.kind is SourceExpressionScopeKind.UNSPECIFIED
        and member.part_scope.kind is SourceExpressionScopeKind.UNSPECIFIED
        for member in expression.members
    )


@pytest.mark.parametrize(
    "text",
    (
        _EXACT_REPLACE,
        "muutetaan asetuksen (127/2023) 3 ja 4 §, seuraavasti:",
    ),
)
def test_clause_terminator_punctuation_is_benign(text: str) -> None:
    population = _population(text)

    assert population.population_status is SourceExpressionPopulationStatus.SHAPE_MATCHED
    assert population.terminals == ()
    assert population.coverage == SourceExpressionCoverage(
        total=1,
        owned=1,
        residual=0,
        benign=0,
        violation=0,
    )


def test_source_expression_observation_is_default_inert() -> None:
    baseline = parse_clause(_EXACT_REPLACE, statute_id=_STATUTE_ID)
    observed = parse_clause(
        _EXACT_REPLACE,
        statute_id=_STATUTE_ID,
        source_expression_request=(
            SourceExpressionPopulationRequest.exact_whole_section_replace(
                statute_id=_STATUTE_ID,
            )
        ),
    )

    assert baseline.source_expression_population is None
    assert replace(observed, source_expression_population=None) == baseline


@pytest.mark.parametrize(
    ("text", "required_code"),
    (
        (
            "muutetaan 3 ja 4 § ja 5 §",
            SourceExpressionTerminalCode.MULTIPLE_EXPRESSIONS,
        ),
        (
            "lisätään uusi 3 § ja uusi 4 §",
            SourceExpressionTerminalCode.UNSUPPORTED_TARGET_SHAPE,
        ),
        (
            "muutetaan 3 ja 3 §",
            SourceExpressionTerminalCode.MEMBER_CORRESPONDENCE_AMBIGUOUS,
        ),
        (
            "muutetaan 3, 4 §",
            SourceExpressionTerminalCode.NON_CONJUNCTIVE_FANOUT,
        ),
        (
            "muutetaan 3 luvun 3 ja 4 §",
            SourceExpressionTerminalCode.UNSUPPORTED_SCOPE,
        ),
        (
            "muutetaan 3 ja 4 §:n 1 momentti",
            SourceExpressionTerminalCode.UNSUPPORTED_SUBREFERENCE,
        ),
    ),
)
def test_guard_liveness_withholds_non_profile_continuations(
    text: str,
    required_code: SourceExpressionTerminalCode,
) -> None:
    population = _population(text)

    assert population.population_status is SourceExpressionPopulationStatus.WITHHELD
    assert population.expressions == ()
    assert required_code in _codes(population)
    assert population.coverage == SourceExpressionCoverage(
        total=1,
        owned=0,
        residual=1,
        benign=0,
        violation=0,
    )


@pytest.mark.parametrize(
    "text",
    (
        "muutetaan otsikko",
        "lisätään uusi 3 momentti",
    ),
)
def test_parser_decline_is_a_typed_withheld_terminal(text: str) -> None:
    population = _population(text)

    assert population.population_status is SourceExpressionPopulationStatus.WITHHELD
    assert population.expressions == ()
    assert SourceExpressionTerminalCode.PARSER_DECLINED in _codes(population)
    assert population.coverage.residual == 1


@pytest.mark.parametrize(
    "text",
    (
        "muutetaan 3 ja 4 §, lukuun ottamatta 3 a §",
        "muutetaan 3 § ja mainitun pykälän 2 momentti",
        "muutetaan 3 ja 4 § sekä mainittujen pykälien otsikot",
        "muutetaan 3 §:n edellä oleva väliotsikko",
        "muutetaan 3 luvun 5 § sekä mainitun luvun 6 §",
        "muutetaan 3 § numero 4:ksi",
    ),
)
def test_surface_conservation_withholds_specialized_helper_output(text: str) -> None:
    population = _population(text)

    assert population.population_status is SourceExpressionPopulationStatus.WITHHELD
    assert population.expressions == ()
    assert SourceExpressionTerminalCode.NON_PROFILE_SURFACE_OUTPUT in _codes(population)


@pytest.mark.parametrize(
    "text",
    (
        "lisätään lakiin uusi 5 § ja sanottuun lakiin uusi 6 § seuraavasti:",
        "lisätään päätökseen uuden 6 a §:n seuraavasti:",
        "muutetaan 3 §, joka samalla siirretään 5 lukuun, 4 §",
        "lisätään lakiin uusi 53 a § ja 53 §:n edelle uusi luvun otsikko",
    ),
)
def test_surface_profile_does_not_authorize_other_helper_families(text: str) -> None:
    population = _population(text)

    assert population.population_status is SourceExpressionPopulationStatus.WITHHELD
    assert population.expressions == ()
    assert population.coverage.residual == 1


@pytest.mark.parametrize(
    "text",
    (
        "muutetaan 3 ja 4 § ja sen edelle uusi väliotsikko",
        "muutetaan 3 ja 4 § ja mainitun osan 5 §",
        "muutetaan 3 ja 4 § ja sanottuun lakiin uusi 5 §",
        "muutetaan 3 ja 4 § extra",
        "muutetaan 3 ja 4 § näistä 3 § sellaisena kuin se on muutettuna",
        "muutetaan 3 ja 4 § näistä 3 §:n 1 momentti sellaisena kuin se on muutettuna",
        "muutetaan 3 ja 4 § joista 3 § sellaisena kuin se on muutettuna",
        "muutetaan 3 ja 4 § niistä 3 § sellaisena kuin se on muutettuna",
    ),
)
def test_zero_output_continuations_are_typed_and_withheld(text: str) -> None:
    population = _population(text)

    assert population.population_status is SourceExpressionPopulationStatus.WITHHELD
    assert population.expressions == ()
    assert (
        SourceExpressionTerminalCode.NON_PROFILE_CONTINUATION_CONSUMED
        in _codes(population)
    )
    assert population.coverage == SourceExpressionCoverage(
        total=1,
        owned=0,
        residual=1,
        benign=0,
        violation=0,
    )


def test_request_statute_binding_is_checked_at_finalization() -> None:
    population = _population(
        _EXACT_REPLACE,
        parse_statute_id="2023/127",
        request_statute_id=_STATUTE_ID,
    )

    assert population.population_status is SourceExpressionPopulationStatus.WITHHELD
    assert population.expressions == ()
    assert SourceExpressionTerminalCode.SOURCE_REQUEST_MISMATCH in _codes(population)
    assert population.coverage.owned == 0
    assert population.coverage.residual == 1


def test_scope_carrier_distinguishes_bare_explicit_and_inherited() -> None:
    unspecified = SourceExpressionScope.from_context(explicit=None, inherited="")
    explicit = SourceExpressionScope.from_context(explicit="3", inherited="2")
    inherited = SourceExpressionScope.from_context(explicit=None, inherited="2")

    assert (unspecified.kind, unspecified.value) == (
        SourceExpressionScopeKind.UNSPECIFIED,
        None,
    )
    assert (explicit.kind, explicit.value) == (
        SourceExpressionScopeKind.EXPLICIT,
        "3",
    )
    assert (inherited.kind, inherited.value) == (
        SourceExpressionScopeKind.INHERITED,
        "2",
    )


def test_observation_is_deeply_frozen_and_has_no_forbidden_objects() -> None:
    population = _population(_EXACT_REPLACE)
    pending = [population]
    seen: set[int] = set()
    forbidden_names = {
        "raw_source",
        "source_text",
        "legal_operation",
        "resolved_op",
        "parser_node",
        "python_identity",
        "prestate",
        "authority",
        "root",
        "op_id",
    }
    while pending:
        value = pending.pop()
        if not is_dataclass(value) or id(value) in seen:
            continue
        seen.add(id(value))
        for field in fields(value):
            assert field.name not in forbidden_names
            child = getattr(value, field.name)
            if is_dataclass(child):
                pending.append(child)
            elif isinstance(child, tuple):
                pending.extend(item for item in child if is_dataclass(item))

    with pytest.raises((AttributeError, TypeError, dataclasses.FrozenInstanceError)):
        population.population_status = SourceExpressionPopulationStatus.WITHHELD

    rendered = repr(population).lower()
    assert "raw_source" not in rendered
    assert "source_text" not in rendered
    assert "legaloperation" not in rendered
    assert "resolvedop" not in rendered
    assert "parser_node" not in rendered
    assert "authority" not in rendered
    assert "prestate" not in rendered
