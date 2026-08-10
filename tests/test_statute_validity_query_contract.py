"""Direct-call contract for the statute-validity temporal boundary."""

from __future__ import annotations

import datetime as dt

import pytest

from lawvm.core.ir import LegalAddress
from lawvm.core.statute_validity import (
    StatuteValidityBound,
    expires_on_from_valid_until,
    governing_bound,
    is_expired_at,
)


def _bound() -> StatuteValidityBound:
    valid_until = dt.date(2026, 12, 31)
    return StatuteValidityBound(
        statute_id="2099/1",
        scope="whole_statute",
        effective="2025-01-01",
        enacted="2024-12-01",
        valid_until=valid_until.isoformat(),
        expires_on=expires_on_from_valid_until(valid_until).isoformat(),
        source_provision=LegalAddress(path=(("section", "7"),)),
        source_version_id="2099/1",
        source_hash="hash",
        source_span=None,
        rule_id="fixed_term_whole_statute_expiry",
        source_text="Tämä laki on voimassa.",
    )


def test_governing_bound_rejects_unknown_query_rail() -> None:
    with pytest.raises(ValueError, match="query_type must be one of"):
        governing_bound((), as_of="2026-01-01", query_type="unknown")


@pytest.mark.parametrize("as_of", ["2026-2-1", "2026-02-30", "not-a-date"])
def test_governing_bound_rejects_malformed_query_date(as_of: str) -> None:
    with pytest.raises(ValueError, match="as_of"):
        governing_bound((), as_of=as_of)


def test_base_sentinel_remains_a_valid_precommencement_query() -> None:
    assert governing_bound((_bound(),), as_of="0000-00-00") is None


def test_is_expired_at_rejects_malformed_query_date() -> None:
    with pytest.raises(ValueError, match="as_of"):
        is_expired_at(_bound(), "2026-02-30")
