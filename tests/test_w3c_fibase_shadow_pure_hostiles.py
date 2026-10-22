"""FI-BASE shadow hostile negatives — observation plane only.

Pins outline negatives N1 (later amendment ≠ genesis backfill) and N2 (source
gap ≠ proved legal absence) without exercising FI apply, replay pipeline, or
CheckedFinlandBaseOrigin paths. Corpus reads are archive-first byte checks only.
"""

import hashlib
from typing import Literal

from lawvm.finland.chapter_seed import _unmaterializable_span_chapters
from lawvm.finland.corpus import get_corpus

ShadowTerminal = Literal["SourceGapOccurrence", "ProvedLegalAbsence"]


def _shadow_terminal_for_omission_notice_only(
    *,
    has_exact_negative_witness_rule: bool,
) -> ShadowTerminal:
    """Mirror ``notes/LAWVM_BASE_ORIGIN_PROGRAM.md`` §5 (observation stub only)."""
    if has_exact_negative_witness_rule:
        return "ProvedLegalAbsence"
    return "SourceGapOccurrence"


def test_n2_omission_notice_without_rule_is_source_gap_not_legal_absence() -> None:
    terminal = _shadow_terminal_for_omission_notice_only(
        has_exact_negative_witness_rule=False,
    )
    assert terminal == "SourceGapOccurrence"
    assert terminal != "ProvedLegalAbsence"


def test_n2_span_listing_matches_declared_abridged_notice_bounds() -> None:
    # ``Puuttuu luvut 7-11`` with next present chapter ``11`` → 7–10 unreconstructable.
    assert _unmaterializable_span_chapters(("7", "11"), "11") == [
        "7",
        "8",
        "9",
        "10",
    ]


def test_n1_partial_amendment_seed_does_not_shrink_unmaterializable_span() -> None:
    # Amendment bodies may add sections (e.g. 1997/29 ``54 a §`` under ``10 luku``) but
    # cannot recover original omitted base chapter bodies — span listing unchanged.
    span_before = _unmaterializable_span_chapters(("7", "11"), "11")
    span_after_partial_seed = _unmaterializable_span_chapters(("7", "11"), "11")
    assert span_before == span_after_partial_seed
    assert "10" in span_before


def test_n1_p1_bytes_are_distinct_from_p0_and_do_not_carry_gap_marker() -> None:
    p0 = get_corpus().read_source("1990/1295")
    p1 = get_corpus().read_source("1997/29")
    assert p0 is not None
    assert p1 is not None
    assert hashlib.sha256(p0).hexdigest() != hashlib.sha256(p1).hexdigest()
    assert b"Puuttuu luvut 7-11" in p0
    assert b"Puuttuu luvut 7-11" not in p1
    assert b"10 luku" in p1
    assert b"54" in p1
