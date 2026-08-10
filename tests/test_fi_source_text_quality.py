from __future__ import annotations

from lawvm.finland.fi_fi_attribution import (
    FI_SOURCE_TEXT_QUALITY_RULE_ID,
    FiFiCause,
    FiFiEvidenceReason,
    FiFiStateCoordinate,
    attribute_fi_fi_comparisons,
)
from lawvm.semantic.diff import semantic_diff, semantic_diff_events
from lawvm.semantic.model import SemanticStructureNode
from lawvm.tools.structural_review import StructuralSectionComparison


def _section(text: str) -> SemanticStructureNode:
    return SemanticStructureNode(
        kind="section",
        label="1",
        children=(SemanticStructureNode(kind="subsection", label="1", text=text),),
    )


def _comparison(
    left: SemanticStructureNode,
    right: SemanticStructureNode,
) -> StructuralSectionComparison:
    result = semantic_diff(left, right)
    return StructuralSectionComparison(
        key="section:1",
        replay=left,
        oracle=right,
        events=semantic_diff_events(left, right),
        diff_kind=result.kind,
        diff_summary=result.summary,
        support={},
    )


def _coordinate() -> FiFiStateCoordinate:
    return FiFiStateCoordinate(
        mode="official_consolidation",
        selector_mode="bench_comparable",
    )


def test_source_text_quality_candidate_is_evidence_only() -> None:
    prefix = "Tässä pitkässä säännöksessä käsitellään kunnan jaotuksen vaikutuksia "
    left = _section(prefix + "Millojn jaotuksen muutos koskee kolmea tai useampaa kuntaa.")
    right = _section(prefix + "Milloin jaotuksen muutos koskee kolmea tai useampaa kuntaa.")

    _, events = attribute_fi_fi_comparisons(
        "synthetic/source-quality",
        {"section:1": _comparison(left, right)},
        coordinate=_coordinate(),
    )

    assert len(events) == 1
    event = events[0]
    assert event.cause is FiFiCause.SOURCE_FOOTING_GAP
    assert event.evidence_reason is FiFiEvidenceReason.SOURCE_TEXT_QUALITY_CANDIDATE
    assert event.source_text_quality_witness is not None
    assert event.source_text_quality_witness.rule_id == FI_SOURCE_TEXT_QUALITY_RULE_ID
    assert event.source_text_quality_witness.changed_left_token == "Millojn"
    assert event.source_text_quality_witness.changed_right_token == "Milloin"
    assert "source_unit_join" in event.source_text_quality_witness.missing_proofs
    assert event.safe_default == "preserve_residual_without_replay_mutation"


def test_source_text_quality_candidate_rejects_negation_change() -> None:
    prefix = "Tässä pitkässä säännöksessä käsitellään kunnan jaotuksen vaikutuksia "
    left = _section(prefix + "Määräystä ei sovelleta tähän tilanteeseen eikä seuraavaan.")
    right = _section(prefix + "Määräystä on sovelleta tähän tilanteeseen eikä seuraavaan.")

    _, events = attribute_fi_fi_comparisons(
        "synthetic/source-quality-negation",
        {"section:1": _comparison(left, right)},
        coordinate=_coordinate(),
    )

    assert len(events) == 1
    assert events[0].source_text_quality_witness is None
    assert events[0].evidence_reason is FiFiEvidenceReason.TEXT_SOURCE_JOIN_UNPROVED


def test_real_1972_572_millojn_residual_gets_source_quality_candidate() -> None:
    from lawvm.tools.structural_review import compute_statute_section_comparisons

    comparisons, oracle_content_absent = compute_statute_section_comparisons(
        "1972/572",
        support_mode="diff_only",
    )
    assert not oracle_content_absent
    _, events = attribute_fi_fi_comparisons(
        "1972/572",
        comparisons,
        coordinate=_coordinate(),
    )

    witness_events = [
        event
        for event in events
        if event.source_text_quality_witness is not None
        and event.source_text_quality_witness.changed_left_token == "Millojn"
    ]
    assert len(witness_events) == 1
    assert witness_events[0].cause is FiFiCause.SOURCE_FOOTING_GAP
