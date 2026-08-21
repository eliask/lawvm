from typing import Any, cast
"""Focused tests for the opt-in Finland source-expression observation seam."""

import dataclasses
from dataclasses import fields, is_dataclass, replace

import pytest

from lawvm.finland.johtolause.api import parse_clause
from lawvm.finland.johtolause.grammar.combinators import Span
from lawvm.finland.johtolause.grammar.sections import (
    ParsedSection,
    SectionForm,
    _source_expression_draft,
)
from lawvm.finland.johtolause.source_expression_population import (
    SourceExpressionCardinalityOverflow,
    SourceExpressionCoverage,
    SourceExpressionForm,
    SourceExpressionNumber,
    SourceExpressionPopulationRequest,
    SourceExpressionPopulationRecorder,
    SourceExpressionPopulationStatus,
    SourceExpressionSectionDraft,
    SourceExpressionNumericInterval,
    SourceExpressionScope,
    SourceExpressionScopeKind,
    SourceExpressionSubReference,
    SourceExpressionTerminalCode,
    is_exact_source_expression_profile,
    validate_source_expression_population,
)
from lawvm.finland.johtolause import source_expression_population as population_module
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
    assert population.observed_expressions == population.expressions
    assert population.terminal_count == 0
    validate_source_expression_population(population)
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
    assert expression.chapter_scope is expression.members[0].chapter_scope


def test_shape_matched_population_requires_exact_expected_action_population() -> None:
    population = _population(_EXACT_REPLACE)
    object.__setattr__(population, "observed_actions", ())
    with pytest.raises(ValueError, match="exactly the expected action"):
        validate_source_expression_population(population)

    population = _population(_EXACT_REPLACE)
    object.__setattr__(population, "observed_actions", (SourceVerb.KUMOTA,))
    with pytest.raises(ValueError, match="exactly the expected action"):
        validate_source_expression_population(population)


def test_numeric_range_is_retained_separately_from_expanded_member_numbers() -> None:
    population = _population("muutetaan 3–4 §")
    (expression,) = population.observed_expressions

    assert tuple(number.number for number in expression.numbers) == ("3", "4")
    assert expression.numeric_intervals == (
        SourceExpressionNumericInterval(3, 4, None),
    )
    assert population.population_status is SourceExpressionPopulationStatus.WITHHELD
    assert SourceExpressionTerminalCode.NON_CONJUNCTIVE_FANOUT in _codes(population)

    enumeration = _population("muutetaan 3 ja 4 §")
    (enumerated_expression,) = enumeration.expressions
    assert enumerated_expression.numeric_intervals == ()
    assert enumerated_expression.numbers == expression.numbers
    assert enumeration.observation_root != population.observation_root


def test_numeric_intervals_match_ordered_subruns_around_enumerated_labels() -> None:
    labels = ("1", "3", "4", "5", "8", "10", "11")
    population = _population(
        "muutetaan 1 ja 3–5 ja 8 ja 10–11 §",
    )
    (expression,) = population.observed_expressions

    assert tuple(member.label for member in expression.members) == labels
    assert expression.numeric_intervals == (
        SourceExpressionNumericInterval(3, 5, None, 1),
        SourceExpressionNumericInterval(10, 11, None, 5),
    )
    assert population.population_status is SourceExpressionPopulationStatus.WITHHELD
    assert SourceExpressionTerminalCode.UNSUPPORTED_TARGET_SHAPE in _codes(population)


def test_numeric_range_position_distinguishes_same_expanded_labels() -> None:
    range_first = _population("muutetaan 1–3 ja 4 §")
    enumeration_first = _population("muutetaan 1 ja 2–4 §")

    first_expression = range_first.observed_expressions[0]
    second_expression = enumeration_first.observed_expressions[0]
    assert first_expression.numbers == second_expression.numbers
    assert first_expression.numeric_intervals == (
        SourceExpressionNumericInterval(1, 3, None, 0),
    )
    assert second_expression.numeric_intervals == (
        SourceExpressionNumericInterval(2, 4, None, 1),
    )
    assert range_first.observation_root != enumeration_first.observation_root


def test_numeric_interval_validation_uses_exact_indexed_slice_and_bounds() -> None:
    population = _population("muutetaan 1 ja 3–5 ja 8 ja 10–11 §")
    expression = population.observed_expressions[0]
    interval = expression.numeric_intervals[1]

    object.__setattr__(interval, "expanded_member_start_index", 0)
    with pytest.raises(ValueError, match="overlaps or reorders"):
        validate_source_expression_population(population)

    object.__setattr__(interval, "expanded_member_start_index", 500)
    with pytest.raises(ValueError, match="out of bounds"):
        validate_source_expression_population(population)


def test_renumber_base_boundary_is_optional_without_backreference_and_interior_with_one() -> None:
    scope = SourceExpressionScope(SourceExpressionScopeKind.UNSPECIFIED)
    base = dict(
        form=SourceExpressionForm.RENUMBER,
        span=(2, 10),
        witness_rule_id="fi.section_renumber",
        numbers=(SourceExpressionNumber("3"),),
        numeric_intervals=(),
        chapter_scope=scope,
        part_scope=scope,
        subreferences=(),
        renumber_targets=(SourceExpressionNumber("4"),),
        last_separator_is_conjunction=False,
    )

    SourceExpressionSectionDraft(
        **cast(Any, base),
        renumber_backref_subreferences=(),
        renumber_base_span_end=None,
    )
    SourceExpressionSectionDraft(
        **cast(Any, base),
        renumber_backref_subreferences=(SourceExpressionSubReference(momentti=1),),
        renumber_base_span_end=7,
    )
    with pytest.raises(ValueError, match="does not precede"):
        SourceExpressionSectionDraft(
            **cast(Any, base),
            renumber_backref_subreferences=(SourceExpressionSubReference(momentti=1),),
            renumber_base_span_end=10,
        )


def test_numeric_interval_width_is_inclusive_and_bounded() -> None:
    assert SourceExpressionNumericInterval(1, 256).end_number == 256
    with pytest.raises(SourceExpressionCardinalityOverflow, match="inclusive"):
        SourceExpressionNumericInterval(1, 257)


def test_oversized_opt_in_section_is_withheld_as_typed_overflow() -> None:
    labels = " ja ".join(str(index) for index in range(1, 258))
    result = parse_clause(
        "muutetaan " + labels + " §",
        statute_id=_STATUTE_ID,
        source_expression_request=SourceExpressionPopulationRequest.exact_whole_section_replace(
            statute_id=_STATUTE_ID,
        ),
    )
    population = result.source_expression_population
    assert population is not None
    assert population.population_status is SourceExpressionPopulationStatus.WITHHELD
    assert any(
        terminal.code is SourceExpressionTerminalCode.CARDINALITY_OVERFLOW
        for terminal in population.terminals
    )
    validate_source_expression_population(population)


def test_exact_profile_rejects_ranges_renumber_and_request_shape() -> None:
    population = _population(_EXACT_REPLACE)
    request = population.request
    expression = population.expressions[0]
    assert is_exact_source_expression_profile(expression, request)

    ranged = replace(
        expression,
        numeric_intervals=(SourceExpressionNumericInterval(3, 4),),
    )
    assert not is_exact_source_expression_profile(ranged, request)

    renumbered = replace(
        expression,
        form=SourceExpressionForm.RENUMBER,
        renumber_targets=(
            SourceExpressionNumber("5"),
            SourceExpressionNumber("6"),
        ),
    )
    assert not is_exact_source_expression_profile(renumbered, request)
    wrong_labels = replace(request, expected_labels=("3", "5"))
    assert not is_exact_source_expression_profile(expression, wrong_labels)


def test_shape_matched_population_cannot_accept_a_rerooted_non_profile_record() -> None:
    population = _population(_EXACT_REPLACE)
    ranged = replace(
        population.expressions[0],
        numeric_intervals=(SourceExpressionNumericInterval(3, 4),),
    )
    object.__setattr__(population, "observed_expressions", (ranged,))
    object.__setattr__(population, "expressions", (ranged,))
    object.__setattr__(population, "observation_root", "sha256:" + "0" * 64)

    with pytest.raises(ValueError, match="exact source-expression profile"):
        validate_source_expression_population(population)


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


def test_withheld_population_preserves_parser_record_order_and_multiplicity() -> None:
    population = _population("muutetaan 3 ja 4 § ja 5 §")

    assert population.population_status is SourceExpressionPopulationStatus.WITHHELD
    assert population.expressions == ()
    assert tuple(
        tuple(member.label for member in expression.members)
        for expression in population.observed_expressions
    ) == (("3", "4"), ("5",))
    assert population.observed_expressions[0] is not population.observed_expressions[1]
    assert population.terminal_count == len(population.terminals)


def test_residual_terminals_preserve_order_and_multiplicity() -> None:
    request = SourceExpressionPopulationRequest.exact_whole_section_replace(
        statute_id=_STATUTE_ID,
    )
    parsed = parse_clause(_EXACT_REPLACE, statute_id=_STATUTE_ID)
    if parsed.surface_clause is None:
        raise AssertionError("exact fixture must produce a surface clause")
    surface_clause = parsed.surface_clause
    recorder = SourceExpressionPopulationRecorder(request)

    population = recorder.finish(
        parser_lane="legacy_reference_fallback",
        statute_id=_STATUTE_ID,
        surface_clause=surface_clause,
        residual_kinds=("zeta", "alpha", "zeta"),
    )

    residual_details = tuple(
        terminal.detail
        for terminal in population.terminals
        if terminal.code is SourceExpressionTerminalCode.PARSER_RESULT_RESIDUAL
    )
    assert residual_details == (
        "residual_kind=zeta",
        "residual_kind=alpha",
        "residual_kind=zeta",
    )


def test_observed_duplicate_member_labels_remain_visible_when_withheld() -> None:
    population = _population("muutetaan 3 ja 3 §")

    assert population.population_status is SourceExpressionPopulationStatus.WITHHELD
    assert population.expressions == ()
    (expression,) = population.observed_expressions
    assert tuple(member.label for member in expression.members) == ("3", "3")
    assert SourceExpressionTerminalCode.MEMBER_CORRESPONDENCE_AMBIGUOUS in _codes(
        population
    )


def test_observation_root_rejects_stale_frozen_object() -> None:
    population = _population(_EXACT_REPLACE)

    object.__setattr__(population, "observation_root", "sha256:" + "0" * 64)
    with pytest.raises(ValueError, match="stale or tampered"):
        validate_source_expression_population(population)


def test_observation_validator_rejects_tampered_nested_type_before_projection() -> None:
    population = _population(_EXACT_REPLACE)
    expression = population.observed_expressions[0]
    object.__setattr__(expression, "chapter_scope", object())

    with pytest.raises(TypeError, match="chapter scope"):
        validate_source_expression_population(population)


def test_observation_validator_revalidates_tampered_dotted_coordinate_parts() -> None:
    population = _population("muutetaan 1 §:n 3.3.2. kohta")
    coordinate = population.observed_expressions[0].subreferences[0].dotted_coordinate
    assert coordinate is not None
    object.__setattr__(coordinate, "parts", [3, 3, 2])

    with pytest.raises(TypeError, match="dotted coordinate.*parts"):
        validate_source_expression_population(population)


def test_observation_validator_revalidates_nested_subreference_bounds() -> None:
    population = _population("muutetaan 1 §:n 3.3.2. kohta")
    subreference = population.observed_expressions[0].subreferences[0]
    object.__setattr__(subreference, "item", "x" * 201)

    with pytest.raises(ValueError, match="subreferences.*item.*bounded"):
        validate_source_expression_population(population)


def test_terminal_detail_and_population_count_have_typed_overflow_metadata() -> None:
    request = SourceExpressionPopulationRequest.exact_whole_section_replace(
        statute_id=_STATUTE_ID,
    )
    parsed = parse_clause(_EXACT_REPLACE, statute_id=_STATUTE_ID)
    if parsed.surface_clause is None:
        raise AssertionError("exact fixture must produce a surface clause")
    surface_clause = parsed.surface_clause
    recorder = SourceExpressionPopulationRecorder(request)
    recorder.record_terminal(
        SourceExpressionTerminalCode.PARSER_RESULT_ERROR,
        "x" * 1000,
    )
    for index in range(70):
        recorder.record_terminal(
            SourceExpressionTerminalCode.PARSER_RESULT_RESIDUAL,
            f"residual-{index}",
        )
    population = recorder.finish(
        parser_lane="legacy_reference_fallback",
        statute_id=_STATUTE_ID,
        surface_clause=surface_clause,
    )

    assert population.population_status is SourceExpressionPopulationStatus.WITHHELD
    assert len(population.terminals) <= 64
    assert population.terminal_count > len(population.terminals)
    overflow = population.terminal_overflow
    assert overflow is not None
    assert overflow.overflow_count == population.terminal_count - (
        len(population.terminals) - 1
    )
    assert overflow.overflow_digest is not None
    assert any(terminal.detail_truncated for terminal in population.terminals)
    validate_source_expression_population(population)


def test_terminal_overflow_digest_and_root_bind_omitted_suffix() -> None:
    request = SourceExpressionPopulationRequest.exact_whole_section_replace(
        statute_id=_STATUTE_ID,
    )
    parsed = parse_clause(_EXACT_REPLACE, statute_id=_STATUTE_ID)
    if parsed.surface_clause is None:
        raise AssertionError("exact fixture must produce a surface clause")
    surface_clause = parsed.surface_clause

    def build_population(changed_index: int | None = None):
        recorder = SourceExpressionPopulationRecorder(request)
        for index in range(70):
            detail = f"residual-{index}"
            if index == changed_index:
                detail = "residual-changed"
            recorder.record_terminal(
                SourceExpressionTerminalCode.PARSER_RESULT_RESIDUAL,
                detail,
            )
        return recorder.finish(
            parser_lane="legacy_reference_fallback",
            statute_id=_STATUTE_ID,
            surface_clause=surface_clause,
        )

    baseline = build_population()
    changed = build_population(changed_index=65)
    baseline_overflow = baseline.terminal_overflow
    changed_overflow = changed.terminal_overflow
    assert baseline_overflow is not None
    assert changed_overflow is not None
    assert baseline_overflow.overflow_digest != changed_overflow.overflow_digest
    assert baseline.observation_root != changed.observation_root


def test_omitted_section_digest_commits_semantic_draft_fields() -> None:
    request = SourceExpressionPopulationRequest.exact_whole_section_replace(
        statute_id=_STATUTE_ID,
    )
    parsed = parse_clause(_EXACT_REPLACE, statute_id=_STATUTE_ID)
    if parsed.surface_clause is None:
        raise AssertionError("exact fixture must produce a surface clause")
    scope = SourceExpressionScope(SourceExpressionScopeKind.UNSPECIFIED)

    def build_population(witness_rule_id: str):
        recorder = SourceExpressionPopulationRecorder(request)
        for index in range(65):
            recorder.record_section(
                SourceExpressionSectionDraft(
                    form=SourceExpressionForm.SUFFIX,
                    span=(index, index + 1),
                    witness_rule_id=(
                        witness_rule_id if index == 64 else "fi.section_ref"
                    ),
                    numbers=(SourceExpressionNumber("3"),),
                    numeric_intervals=(),
                    chapter_scope=scope,
                    part_scope=scope,
                    subreferences=(),
                    renumber_targets=(),
                    renumber_backref_subreferences=(),
                    renumber_base_span_end=None,
                    last_separator_is_conjunction=False,
                ),
                action=SourceVerb.MUUTTAA,
            )
        return recorder.finish(
            parser_lane="legacy_reference_fallback",
            statute_id=_STATUTE_ID,
            surface_clause=cast(Any, parsed.surface_clause),
        )

    baseline = build_population("fi.section_ref")
    changed = build_population("fi.changed_semantic_witness")
    assert baseline.observation_root != changed.observation_root
    assert any(
        terminal.code is SourceExpressionTerminalCode.CARDINALITY_OVERFLOW
        for terminal in baseline.terminals
    )


def test_omitted_action_digest_commits_action_value() -> None:
    request = SourceExpressionPopulationRequest.exact_whole_section_replace(
        statute_id=_STATUTE_ID,
    )
    parsed = parse_clause(_EXACT_REPLACE, statute_id=_STATUTE_ID)
    if parsed.surface_clause is None:
        raise AssertionError("exact fixture must produce a surface clause")

    def build_population(omitted_action: SourceVerb):
        recorder = SourceExpressionPopulationRecorder(request)
        for index in range(65):
            recorder.record_verb_group(
                omitted_action if index == 64 else SourceVerb.MUUTTAA
            )
        return recorder.finish(
            parser_lane="legacy_reference_fallback",
            statute_id=_STATUTE_ID,
            surface_clause=cast(Any, parsed.surface_clause),
        )

    baseline = build_population(SourceVerb.MUUTTAA)
    changed = build_population(SourceVerb.KUMOTA)
    assert baseline.observation_root != changed.observation_root


def test_retained_action_population_order_is_committed_for_two_to_64_actions() -> None:
    request = SourceExpressionPopulationRequest.exact_whole_section_replace(
        statute_id=_STATUTE_ID,
    )
    parsed = parse_clause(_EXACT_REPLACE, statute_id=_STATUTE_ID)
    if parsed.surface_clause is None:
        raise AssertionError("exact fixture must produce a surface clause")

    def build_population(actions: tuple[SourceVerb, ...]):
        recorder = SourceExpressionPopulationRecorder(request)
        for action in actions:
            recorder.record_verb_group(action)
        return recorder.finish(
            parser_lane="legacy_reference_fallback",
            statute_id=_STATUTE_ID,
            surface_clause=cast(Any, parsed.surface_clause),
        )

    forward = tuple(SourceVerb.MUUTTAA for _ in range(64))
    reverse = forward[:-2] + (SourceVerb.KUMOTA, SourceVerb.MUUTTAA)
    first = build_population(forward)
    second = build_population(reverse)

    assert first.observed_actions == forward
    assert second.observed_actions == reverse
    assert first.observation_root != second.observation_root


def test_fourth_cardinality_category_stays_typed() -> None:
    request = SourceExpressionPopulationRequest.exact_whole_section_replace(
        statute_id=_STATUTE_ID,
    )
    parsed = parse_clause(_EXACT_REPLACE, statute_id=_STATUTE_ID)
    if parsed.surface_clause is None:
        raise AssertionError("exact fixture must produce a surface clause")
    recorder = SourceExpressionPopulationRecorder(request)
    recorder.record_cardinality_overflow("detached member shape overflow")
    population = recorder.finish(
        parser_lane="legacy_reference_fallback",
        statute_id=_STATUTE_ID,
        surface_clause=cast(Any, parsed.surface_clause),
    )

    assert any(
        terminal.code is SourceExpressionTerminalCode.CARDINALITY_OVERFLOW
        and terminal.detail == "detached member shape overflow"
        for terminal in population.terminals
    )
    validate_source_expression_population(population)


def test_repeated_cardinality_reports_aggregate_by_category_in_order() -> None:
    request = SourceExpressionPopulationRequest.exact_whole_section_replace(
        statute_id=_STATUTE_ID,
    )
    parsed = parse_clause(_EXACT_REPLACE, statute_id=_STATUTE_ID)
    if parsed.surface_clause is None:
        raise AssertionError("exact fixture must produce a surface clause")

    def build(details: tuple[str, ...]):
        recorder = SourceExpressionPopulationRecorder(request)
        for detail in details:
            recorder.record_cardinality_overflow(detail)
        return recorder.finish(
            parser_lane="legacy_reference_fallback",
            statute_id=_STATUTE_ID,
            surface_clause=cast(Any, parsed.surface_clause),
        )

    forward = build(tuple(f"shape-{index}" for index in range(10)))
    reverse = build(tuple(f"shape-{index}" for index in reversed(range(10))))
    rows = tuple(
        terminal
        for terminal in forward.terminals
        if terminal.code is SourceExpressionTerminalCode.CARDINALITY_OVERFLOW
        and terminal.category == "detached_source_shapes"
    )
    assert len(rows) == 1
    assert rows[0].overflow_count == 10
    assert forward.terminal_overflow is None
    reverse_row = next(
        terminal
        for terminal in reverse.terminals
        if terminal.code is SourceExpressionTerminalCode.CARDINALITY_OVERFLOW
        and terminal.category == "detached_source_shapes"
    )
    assert reverse_row.overflow_count == rows[0].overflow_count
    assert reverse_row.overflow_digest != rows[0].overflow_digest
    validate_source_expression_population(forward)
    validate_source_expression_population(reverse)


def test_single_cardinality_report_preserves_truncation_metadata_and_root_binding() -> None:
    request = SourceExpressionPopulationRequest.exact_whole_section_replace(
        statute_id=_STATUTE_ID,
    )
    parsed = parse_clause(_EXACT_REPLACE, statute_id=_STATUTE_ID)
    if parsed.surface_clause is None:
        raise AssertionError("exact fixture must produce a surface clause")

    detail = "x" * 1000
    recorder = SourceExpressionPopulationRecorder(request)
    recorder.record_cardinality_overflow(detail)
    population = recorder.finish(
        parser_lane="legacy_reference_fallback",
        statute_id=_STATUTE_ID,
        surface_clause=cast(Any, parsed.surface_clause),
    )

    row = next(
        terminal
        for terminal in population.terminals
        if terminal.code is SourceExpressionTerminalCode.CARDINALITY_OVERFLOW
        and terminal.category == "detached_source_shapes"
    )
    assert row.detail == detail[:400]
    assert row.detail_truncated is True
    assert row.detail_digest == population_module._terminal_detail_digest((detail,))
    assert row.overflow_count == 1
    validate_source_expression_population(population)

    object.__setattr__(
        row,
        "detail_digest",
        population_module._terminal_detail_digest(("tampered",)),
    )
    with pytest.raises(ValueError, match="stale or tampered"):
        validate_source_expression_population(population)


def test_oversized_scalar_label_is_withheld_before_detached_construction() -> None:
    population = _population("muutetaan " + "1" * 201 + " §")

    assert population.population_status is SourceExpressionPopulationStatus.WITHHELD
    assert population.expressions == ()
    overflow = next(
        terminal
        for terminal in population.terminals
        if terminal.code is SourceExpressionTerminalCode.CARDINALITY_OVERFLOW
    )
    assert "bounded text length" in overflow.detail
    validate_source_expression_population(population)


def test_renumber_target_count_is_preflighted_before_detached_number_allocation(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    parsed = ParsedSection(
        form=SectionForm.RENUMBER,
        span=Span(0, 2),
        nums=(("3", ""),),
        renumber_targets=tuple(("4", "") for _ in range(257)),
    )
    allocations: list[tuple[object, ...]] = []

    class HostileNumber:
        def __new__(cls, *args: object, **kwargs: object):
            allocations.append(args + tuple(kwargs.values()))
            raise AssertionError("detached number allocation was not preflighted")

    monkeypatch.setattr(population_module, "SourceExpressionNumber", HostileNumber)
    with pytest.raises(SourceExpressionCardinalityOverflow, match="renumber targets"):
        _source_expression_draft(parsed, "", "")
    assert allocations == []


@pytest.mark.parametrize(
    ("parsed_kwargs", "chapter", "part"),
    (
        ({}, "x" * 201, ""),
        ({}, "", "x" * 201),
        ({"explicit_chapter": "x" * 201}, "", ""),
        ({"explicit_part": "x" * 201}, "", ""),
    ),
)
def test_scope_bounds_are_preflighted_before_detached_construction(
    parsed_kwargs: dict[str, str],
    chapter: str,
    part: str,
) -> None:
    parsed = ParsedSection(
        form=SectionForm.SUFFIX,
        span=Span(0, 2),
        nums=(("3", ""),),
        **cast(Any, parsed_kwargs),
    )
    with pytest.raises(SourceExpressionCardinalityOverflow, match="scope"):
        _source_expression_draft(parsed, chapter, part)


def test_recorder_finish_is_one_shot_and_recording_closes() -> None:
    request = SourceExpressionPopulationRequest.exact_whole_section_replace(
        statute_id=_STATUTE_ID,
    )
    parsed = parse_clause(_EXACT_REPLACE, statute_id=_STATUTE_ID)
    if parsed.surface_clause is None:
        raise AssertionError("exact fixture must produce a surface clause")
    recorder = SourceExpressionPopulationRecorder(request)
    first = recorder.finish(
        parser_lane="legacy_reference_fallback",
        statute_id=_STATUTE_ID,
        surface_clause=cast(Any, parsed.surface_clause),
    )
    assert first.population_status is SourceExpressionPopulationStatus.WITHHELD
    with pytest.raises(ValueError, match="source-expression recorder is closed"):
        recorder.finish(
            parser_lane="legacy_reference_fallback",
            statute_id=_STATUTE_ID,
            surface_clause=cast(Any, parsed.surface_clause),
        )
    with pytest.raises(ValueError, match="source-expression recorder is closed"):
        recorder.record_terminal(
            SourceExpressionTerminalCode.PARSER_RESULT_ERROR,
            "late terminal",
        )


def test_recorder_finish_failure_closes_without_committing_generated_terminals() -> None:
    request = SourceExpressionPopulationRequest.exact_whole_section_replace(
        statute_id=_STATUTE_ID,
    )
    parsed = parse_clause(_EXACT_REPLACE, statute_id=_STATUTE_ID)
    if parsed.surface_clause is None:
        raise AssertionError("exact fixture must produce a surface clause")
    recorder = SourceExpressionPopulationRecorder(request)

    with pytest.raises(TypeError, match="parser surface clause"):
        recorder.finish(
            parser_lane="legacy_reference_fallback",
            statute_id=_STATUTE_ID,
            surface_clause=None,  # ty: ignore[invalid-argument-type]
            parse_error="would otherwise become a terminal",
        )
    assert recorder._terminals.snapshot() == ()
    with pytest.raises(ValueError, match="source-expression recorder is closed"):
        recorder.finish(
            parser_lane="legacy_reference_fallback",
            statute_id=_STATUTE_ID,
            surface_clause=cast(Any, parsed.surface_clause),
        )


def test_residual_kind_cardinality_and_detail_are_bounded() -> None:
    request = SourceExpressionPopulationRequest.exact_whole_section_replace(
        statute_id=_STATUTE_ID,
    )
    parsed = parse_clause(_EXACT_REPLACE, statute_id=_STATUTE_ID)
    if parsed.surface_clause is None:
        raise AssertionError("exact fixture must produce a surface clause")
    population = SourceExpressionPopulationRecorder(request).finish(
        parser_lane="legacy_reference_fallback",
        statute_id=_STATUTE_ID,
        surface_clause=cast(Any, parsed.surface_clause),
        residual_kinds=("r" * 1000,)
        + tuple(f"residual-{index}" for index in range(70)),
    )

    overflow = next(
        terminal
        for terminal in population.terminals
        if terminal.code is SourceExpressionTerminalCode.CARDINALITY_OVERFLOW
    )
    assert overflow.overflow_count == 7
    long_residual = next(
        terminal
        for terminal in population.terminals
        if terminal.code is SourceExpressionTerminalCode.PARSER_RESULT_RESIDUAL
        and terminal.detail_truncated
    )
    assert long_residual.detail_digest is not None
    validate_source_expression_population(population)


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
    assert population.observation_root.startswith("sha256:")
