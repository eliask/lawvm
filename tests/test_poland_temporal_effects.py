from __future__ import annotations

import pytest

from lawvm.poland.amendment_ast import PLSourceSpan
from lawvm.poland.temporal_effects import (
    PLTemporalEffectDisposition,
    PLTemporalEffectKind,
    PLExpiryBoundary,
    parse_poland_temporal_effect,
)


def test_temporal_effect_parses_retroactive_force() -> None:
    result = parse_poland_temporal_effect(
        "przepisy mają moc z mocą wsteczną od dnia 1 stycznia 2025 r.",
        source_span=PLSourceSpan(2, 70),
    )

    assert result.disposition is PLTemporalEffectDisposition.PROVED_SHAPE
    assert result.effect is not None
    assert result.effect.kind is PLTemporalEffectKind.RETROACTIVE_FORCE
    assert result.effect.start_date == "2025-01-01"
    assert result.effect.replay_authorized is False


def test_temporal_effect_parses_expiry_and_temporary_interval() -> None:
    expiry = parse_poland_temporal_effect("przepis traci moc z dniem 2026-03-01")
    interval = parse_poland_temporal_effect(
        "przepis stosuje się w okresie od dnia 2025-01-01 do dnia 2025-12-31"
    )

    assert expiry.effect is not None
    assert expiry.effect.kind is PLTemporalEffectKind.EXPIRY
    assert expiry.effect.start_date == "2026-03-01"
    assert expiry.effect.expiry_boundary is PLExpiryBoundary.ON_DATE
    assert interval.effect is not None
    assert interval.effect.kind is PLTemporalEffectKind.TEMPORARY_INTERVAL
    assert (interval.effect.start_date, interval.effect.end_date) == (
        "2025-01-01",
        "2025-12-31",
    )


def test_temporal_effect_types_inclusive_expiry_endpoint() -> None:
    result = parse_poland_temporal_effect("przepis obowiązuje do dnia 2026-03-01")

    assert result.effect is not None
    assert result.effect.expiry_boundary is PLExpiryBoundary.INCLUSIVE_END_DATE


def test_temporal_effect_keeps_savings_formula_as_evidence() -> None:
    result = parse_poland_temporal_effect(
        "Do postępowań wszczętych przed dniem wejścia w życie ustawy stosuje się przepisy dotychczasowe."
    )

    assert result.effect is not None
    assert result.effect.kind is PLTemporalEffectKind.SAVINGS_TRANSITION
    assert "stosuje się" in result.effect.transition_formula


def test_temporal_effect_rejects_unowned_date_text() -> None:
    result = parse_poland_temporal_effect("ustawa z dnia 1 stycznia 2025 r.")

    assert result.disposition is PLTemporalEffectDisposition.RESIDUAL
    assert result.residual is not None
    assert result.residual.rule_id == "POLAND.TEMPORAL_EFFECT.UNPARSED"


def test_temporal_effect_rejects_invalid_calendar_date() -> None:
    result = parse_poland_temporal_effect("przepis traci moc z dniem 31 lutego 2026 r.")

    assert result.disposition is PLTemporalEffectDisposition.RESIDUAL
    assert result.residual is not None
    assert result.residual.rule_id == "POLAND.TEMPORAL_EFFECT.DATE_INVALID"


def test_temporal_effect_rejects_empty_input() -> None:
    with pytest.raises(ValueError, match="temporal-effect text"):
        parse_poland_temporal_effect(" ")
