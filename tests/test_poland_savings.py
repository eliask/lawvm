from __future__ import annotations

from lawvm.poland.savings import (
    PLSavingsApplicabilityDisposition,
    PLSavingsBoundary,
    PLSavingsDisposition,
    PLSavingsSubject,
    parse_poland_savings_applicability,
)
from lawvm.poland.temporal_effects import parse_poland_temporal_effect


def _effect(text: str):
    result = parse_poland_temporal_effect(text)
    assert result.effect is not None
    return result.effect


def test_savings_applicability_carrier_owns_common_proceedings_shape() -> None:
    result = parse_poland_savings_applicability(
        _effect(
            "Do postępowań wszczętych przed dniem wejścia w życie ustawy "
            "stosuje się przepisy dotychczasowe."
        )
    )

    assert result.disposition is PLSavingsApplicabilityDisposition.PROVED
    assert result.applicability is not None
    assert result.applicability.subject is PLSavingsSubject.PROCEEDINGS
    assert result.applicability.boundary is PLSavingsBoundary.BEFORE_ENTRY_INTO_FORCE
    assert result.applicability.disposition is PLSavingsDisposition.PRIOR_RULE
    assert result.applicability.canonical_key == (
        "proceedings:before_entry_into_force:prior_rule"
    )
    assert result.to_jsonable()["replay_authorized"] is False


def test_savings_applicability_supports_cases_and_current_rule() -> None:
    result = parse_poland_savings_applicability(
        _effect(
            "Do spraw wszczętych przed dniem 1 stycznia 2025 r. "
            "stosuje się przepisy niniejszej ustawy."
        )
    )

    assert result.applicability is not None
    assert result.applicability.subject is PLSavingsSubject.CASES
    assert result.applicability.boundary is PLSavingsBoundary.BEFORE_EXPLICIT_DATE
    assert result.applicability.disposition is PLSavingsDisposition.CURRENT_RULE


def test_savings_applicability_keeps_unmapped_boundary_as_residual() -> None:
    result = parse_poland_savings_applicability(
        _effect(
            "Do wniosków złożonych przed dniem podpisania porozumienia "
            "stosuje się przepisy dotychczasowe."
        )
    )

    assert result.disposition is PLSavingsApplicabilityDisposition.RESIDUAL
    assert result.residual is not None
    assert result.residual.rule_id == "POLAND.SAVINGS.BOUNDARY_UNMAPPED"
    assert "podpisania" in result.residual.source_text


def test_savings_applicability_does_not_reinterpret_non_savings_effect() -> None:
    result = parse_poland_savings_applicability(
        _effect("przepisy mają moc z mocą wsteczną od dnia 1 stycznia 2025 r.")
    )

    assert result.disposition is PLSavingsApplicabilityDisposition.RESIDUAL
    assert result.residual is not None
    assert result.residual.rule_id == "POLAND.SAVINGS.APPLICABILITY_KIND_REQUIRED"
