from __future__ import annotations

import pytest

from lawvm.finland.fi_fi_attribution import (
    FiFiCause,
    FiFiCorpusLedger,
    FiFiStateCoordinate,
    FiFiStatuteRow,
    FiFiStatuteStatus,
    attribute_fi_fi_comparisons,
    build_fi_fi_ledger,
    default_fi_fi_statute_ids,
)
from lawvm.finland.fi_fi_dossiers import build_first_divergence_dossiers
from lawvm.semantic.diff import semantic_diff, semantic_diff_events
from lawvm.semantic.model import SemanticDiffEvent, SemanticStructureNode
from lawvm.tools.structural_review import StructuralSectionComparison


def _comparison(
    left: SemanticStructureNode | None,
    right: SemanticStructureNode | None,
    *,
    key: str = "1",
    exact_text_relayout: bool = False,
    amb_alternate_match: bool = False,
    amb_witness: str | None = None,
    seg_displacement_match: bool = False,
) -> StructuralSectionComparison:
    result = semantic_diff(left, right)
    return StructuralSectionComparison(
        key=key,
        replay=left,
        oracle=right,
        events=semantic_diff_events(left, right),
        diff_kind=result.kind,
        diff_summary=result.summary,
        support={},
        exact_text_relayout=exact_text_relayout,
        amb_alternate_match=amb_alternate_match,
        amb_witness=amb_witness,
        seg_displacement_match=seg_displacement_match,
    )


def _section(text: str, *, label: str = "1") -> SemanticStructureNode:
    return SemanticStructureNode(
        kind="section",
        label=label,
        children=(
            SemanticStructureNode(
                kind="subsection",
                label="1",
                text=text,
            ),
        ),
    )


def test_attribute_rows_keep_unknown_as_unclassified() -> None:
    left = _section("same legal wording")
    right = _section("different legal wording")
    coordinate = FiFiStateCoordinate(
        mode="official_consolidation",
        selector_mode="bench_comparable",
    )

    statute, events = attribute_fi_fi_comparisons(
        "2006/395",
        {"1": _comparison(left, right)},
        coordinate=coordinate,
    )

    assert statute.status is FiFiStatuteStatus.DIVERGENCE
    assert statute.event_count == len(events) == 1
    assert events[0].cause is FiFiCause.UNCLASSIFIED
    assert events[0].raw_edit_mass > 0
    assert events[0].event_id.startswith("fi-fi-event:")
    assert events[0].coordinate == coordinate


def test_ctsf_equal_representation_event_is_not_replay_bug() -> None:
    left = _section("1. text with  extra whitespace")
    right = _section("text with extra whitespace")
    coordinate = FiFiStateCoordinate(mode="official_consolidation", selector_mode="bench_comparable")

    comparison = _comparison(left, right)
    # The semantic diff normalizer quite correctly suppresses this pure
    # presentation edit.  Inject a typed event to exercise the attribution
    # seam without re-scanning raw text or weakening that comparator.
    comparison = StructuralSectionComparison(
        key=comparison.key,
        replay=comparison.replay,
        oracle=comparison.oracle,
        events=(
            SemanticDiffEvent(
                kind="wording_text_changed",
                semantic_path=("section:1", "subsection:1"),
                match_basis="exact_label",
                unit_kind="subsection",
                unit_label="1",
                left_text="1. text with  extra whitespace",
                right_text="text with extra whitespace",
            ),
        ),
        diff_kind=comparison.diff_kind,
        diff_summary=comparison.diff_summary,
        support=comparison.support,
    )
    statute, events = attribute_fi_fi_comparisons(
        "1968/796",
        {"1": comparison},
        coordinate=coordinate,
    )

    assert statute.status is FiFiStatuteStatus.DIVERGENCE
    assert events[0].section_ctsf_equal is True
    assert events[0].cause is FiFiCause.REPRESENTATION_ONLY


def test_ledger_requires_total_statute_and_event_accounting() -> None:
    coordinate = FiFiStateCoordinate(mode="official_consolidation", selector_mode="bench_comparable")
    row = FiFiStatuteRow(
        statute_id="2000/1",
        status=FiFiStatuteStatus.AGREEMENT,
        section_count=0,
        event_count=0,
        coordinate=coordinate,
    )
    ledger = FiFiCorpusLedger(
        statute_rows=(row,),
        event_rows=(),
        expected_statute_ids=("2000/1",),
    )
    ledger.validate()
    assert ledger.summary()["statute_count"] == 1

    bad = FiFiCorpusLedger(
        statute_rows=(),
        event_rows=(),
        expected_statute_ids=("2000/1",),
    )
    with pytest.raises(ValueError, match="statute conservation"):
        bad.validate()


def test_default_ids_are_the_fi_fi_bench_and_not_sv() -> None:
    ids = default_fi_fi_statute_ids()
    assert len(ids) == 3546
    assert ids[0] == "1925/34"
    assert all("sv" not in sid.casefold() for sid in ids)


def test_parallel_fi_fi_export_preserves_deterministic_records() -> None:
    ids = ("1962/420", "1997/746")

    serial = build_fi_fi_ledger(ids, mode="legal_pit", workers=1)
    parallel = build_fi_fi_ledger(ids, mode="legal_pit", workers=2)

    assert parallel.records() == serial.records()
    assert tuple(row.statute_id for row in parallel.statute_rows) == ids
    parallel.validate()


def test_duplicate_structural_event_is_accounted_by_typed_multiplicity() -> None:
    ledger = build_fi_fi_ledger(
        ("2015/549",),
        mode="official_consolidation",
        workers=1,
    )

    statute = ledger.statute_rows[0]
    duplicate_rows = [
        row for row in ledger.event_rows if row.occurrence_count > 1
    ]

    assert statute.event_count == 12
    assert len(ledger.event_rows) == 11
    assert [row.occurrence_count for row in duplicate_rows] == [2]
    ledger.validate()


def test_first_divergence_dossier_links_cascade_without_claiming_transition() -> None:
    left = _section("one")
    right = _section("two")
    coordinate = FiFiStateCoordinate(mode="official_consolidation", selector_mode="bench_comparable")
    statute, events = attribute_fi_fi_comparisons(
        "2006/395",
        {
            "1": _comparison(left, right),
            "2": _comparison(left, right, key="2"),
        },
        coordinate=coordinate,
    )
    ledger = FiFiCorpusLedger(
        statute_rows=(statute,),
        event_rows=events,
        expected_statute_ids=("2006/395",),
    )
    dossiers = build_first_divergence_dossiers(ledger)
    assert len(dossiers) == 2
    assert all(d.status == "candidate_unresolved" for d in dossiers)
    assert all(not d.first_divergent_transition_id for d in dossiers)
    assert all(d.candidate_root_event_id in d.event_ids for d in dossiers)
