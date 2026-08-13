"""Typed, non-authorizing Japan amendment-family qualification tests."""

from __future__ import annotations

from lawvm.japan.amendment_ast import JPAmendmentParse
from lawvm.japan.amendment_parser import parse_japanese_amendments
from lawvm.japan.family_qualification import (
    build_japan_family_qualification_matrix,
)
from lawvm.japan.house_text import parse_house_manifestation


def test_family_matrix_conserves_accepted_and_residual_family_candidates() -> None:
    raw = (
        "<html><body>"
        "<p>第五条第五号中「旧文言」を「新文言」に改める。</p>"
        "<p>第六条の次に次の一条を加える。</p>"
        "<p>第六条の二　新しい本文。</p>"
        "<p>第七条を削る。</p>"
        "<p>第八条に次の一条を加える。</p>"
        "</body></html>"
    ).encode()
    manifestation = parse_house_manifestation(
        raw, locator="jp://test/family-matrix.html", artifact_id="family-matrix"
    )
    parsed = parse_japanese_amendments(manifestation)

    matrix = build_japan_family_qualification_matrix(
        parsed.value,
        residual_kinds=tuple(item.kind for item in parsed.residuals),
    )

    by_family = {row.family: row for row in matrix.rows}
    assert by_family["exact_quote"].accepted_count == 1
    assert by_family["exact_quote"].status == "qualified"
    assert by_family["repeal"].accepted_count == 1
    assert by_family["repeal"].status == "qualified"
    assert by_family["insert"].residual_count == 1
    assert by_family["insert"].status == "partial"
    assert matrix.scanned_candidates == (
        matrix.accepted_candidates
        + matrix.residual_candidates
        + matrix.unclassified_candidates
    )
    assert matrix.unclassified_candidates == 0
    assert matrix.qualified is False
    assert matrix.replay_authorized is False
    assert matrix.as_dict()["replay_authorized"] is False


def test_family_matrix_retains_unclassified_manual_parse_as_blocking() -> None:
    parsed = JPAmendmentParse(
        manifestation_id="jp://test/manual",
        clauses=(),
        scanned_candidates=2,
        family_counts=(("exact_quote", 1),),
    )

    matrix = build_japan_family_qualification_matrix(parsed)

    assert matrix.accepted_candidates == 0
    assert matrix.residual_candidates == 0
    assert matrix.unclassified_candidates == 2
    assert matrix.qualified is False
