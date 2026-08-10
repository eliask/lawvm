from __future__ import annotations

import pytest

from lawvm.finland.fi_fi_attribution import (
    FI_ALIGNMENT_ORDINAL_RULE_ID,
    FiFiCause,
    FiFiStateCoordinate,
    attribute_fi_fi_comparisons,
)
from lawvm.semantic.diff import semantic_diff
from lawvm.semantic.model import SemanticDiffEvent, SemanticStructureNode
from lawvm.tools.structural_review import StructuralSectionComparison


def _coordinate() -> FiFiStateCoordinate:
    return FiFiStateCoordinate(
        mode="official_consolidation",
        selector_mode="bench_comparable",
    )


def _comparison(event: SemanticDiffEvent) -> StructuralSectionComparison:
    left = SemanticStructureNode(kind="section", label="1", text="left")
    right = SemanticStructureNode(kind="section", label="1", text="right")
    diff = semantic_diff(left, right)
    return StructuralSectionComparison(
        key="section:1",
        replay=left,
        oracle=right,
        events=(event,),
        diff_kind=diff.kind,
        diff_summary=diff.summary,
        support={},
    )


def test_ordinal_alignment_witness_owns_punctuation_residual() -> None:
    event = SemanticDiffEvent(
        kind="wording_text_changed",
        semantic_path=("section:1", "subsection:1"),
        match_basis="ordinal_fallback",
        unit_kind="subsection",
        unit_label="1",
        left_text="Sovelletaan myös alueeseen, mitä edellä on säädetty.",
        right_text="Sovelletaan myös alueeseen mitä edellä on säädetty.",
    )
    _statute, events = attribute_fi_fi_comparisons(
        "synthetic/alignment",
        {"section:1": _comparison(event)},
        coordinate=_coordinate(),
    )

    row = events[0]
    assert row.cause is FiFiCause.SOURCE_FOOTING_GAP
    assert row.alignment_ordinal_witness is not None
    witness = row.alignment_ordinal_witness
    assert witness.rule_id == FI_ALIGNMENT_ORDINAL_RULE_ID
    assert witness.change_profile == "punctuation_or_spacing"
    assert witness.to_dict()["replay_authorized"] is False
    assert "alignment_source_join" in witness.missing_proofs
    assert "alignment_source_join" in row.missing_proofs


def test_ordinal_alignment_witness_distinguishes_citation_digits() -> None:
    event = SemanticDiffEvent(
        kind="wording_text_changed",
        semantic_path=("section:1", "subsection:1"),
        match_basis="ordinal_fallback",
        unit_kind="subsection",
        unit_label="1",
        left_text="Laki (968/74) ja laki (969/744).",
        right_text="Laki (968/74) ja laki (969/74).",
    )
    _statute, events = attribute_fi_fi_comparisons(
        "synthetic/alignment-digits",
        {"section:1": _comparison(event)},
        coordinate=_coordinate(),
    )

    witness = events[0].alignment_ordinal_witness
    assert witness is not None
    assert witness.change_profile == "citation_digit_discrepancy"
    assert witness.left_digit_sequence != witness.right_digit_sequence


@pytest.mark.xfail(
    strict=True,
    reason=(
        "The current diff-only 1972/572 and 1974/970 fixtures expose no "
        "ordinal-fallback rows; synthetic typed-owner witnesses remain active."
    ),
)
def test_real_alignment_rows_have_typed_owners() -> None:
    from lawvm.tools.structural_review import compute_statute_section_comparisons

    comparisons_572, absent_572 = compute_statute_section_comparisons(
        "1972/572",
        support_mode="diff_only",
    )
    comparisons_970, absent_970 = compute_statute_section_comparisons(
        "1974/970",
        support_mode="diff_only",
    )
    assert not absent_572 and not absent_970
    _row_572, events_572 = attribute_fi_fi_comparisons(
        "1972/572",
        comparisons_572,
        coordinate=_coordinate(),
    )
    _row_970, events_970 = attribute_fi_fi_comparisons(
        "1974/970",
        comparisons_970,
        coordinate=_coordinate(),
    )
    owned = tuple(
        event
        for event in (*events_572, *events_970)
        if event.match_basis == "ordinal_fallback"
    )
    assert owned
    assert all(event.alignment_ordinal_witness is not None for event in owned)
    profiles = {
        event.alignment_ordinal_witness.change_profile
        for event in owned
        if event.alignment_ordinal_witness is not None
    }
    assert "single_token_source_quality_candidate" in profiles
    assert "citation_digit_discrepancy" in profiles
    assert "punctuation_or_spacing" in profiles
