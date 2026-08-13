from __future__ import annotations

import pytest

from lawvm.finland.fi_fi_adjudication import (
    FiFiAdjudication,
    FiFiAdjudicationStatus,
    apply_fi_fi_adjudications,
    confirm_adjudication,
)
from lawvm.finland.fi_fi_attribution import (
    FiFiCause,
    FiFiStateCoordinate,
    attribute_fi_fi_comparisons,
)
from lawvm.finland.fi_fi_closure import evaluate_fi_fi_closure
from lawvm.finland.fi_source_corrections import (
    FiSourceCorrectionCensus,
    FiSourceCorrectionKind,
    FiSourceUnitDisposition,
    FiUntouchedSourceComparison,
    FiValidatedOfficialCorrectionInstrument,
    census_untouched_fi_units,
)
from lawvm.semantic.diff import semantic_diff, semantic_diff_events
from lawvm.semantic.model import SemanticStructureNode
from lawvm.tools.structural_review import StructuralSectionComparison


def _ledger():
    left = SemanticStructureNode(kind="section", label="1", text="old")
    right = SemanticStructureNode(kind="section", label="1", text="new")
    diff = semantic_diff(left, right)
    comparison = StructuralSectionComparison(
        key="1",
        replay=left,
        oracle=right,
        events=semantic_diff_events(left, right),
        diff_kind=diff.kind,
        diff_summary=diff.summary,
        support={},
    )
    statute, events = attribute_fi_fi_comparisons(
        "2006/395",
        {"1": comparison},
        coordinate=FiFiStateCoordinate(
            mode="official_consolidation", selector_mode="bench_comparable"
        ),
    )
    from lawvm.finland.fi_fi_attribution import FiFiCorpusLedger

    return FiFiCorpusLedger(
        statute_rows=(statute,),
        event_rows=events,
        expected_statute_ids=("2006/395",),
    )


def test_source_census_keeps_unresolved_text_change_blocking() -> None:
    census = census_untouched_fi_units(
        [
            FiUntouchedSourceComparison(
                work_id="2006/395",
                address="section:1",
                source_record_id="record:1",
                raw_manifestation_id="manifestation:old",
                raw_source_unit_id="unit:old",
                consolidated_manifestation_id="manifestation:new",
                consolidated_source_unit_id="unit:new",
                raw_text="kuin20",
                consolidated_text="kuin 20",
                amendment_touched=False,
            )
        ]
    )
    assert isinstance(census, FiSourceCorrectionCensus)
    rows, events, deltas = census.rows, census.events, census.deltas
    assert rows[0].disposition is FiSourceUnitDisposition.UNTOUCHED_DIFFERENCE
    assert not events
    assert len(deltas) == 1
    assert deltas[0].source_unit_delta == "unclassified"
    assert deltas[0].recompute_scope == "legal_state"


def test_keeper_correction_reuses_typed_event_carrier() -> None:
    census = census_untouched_fi_units(
        [
            FiUntouchedSourceComparison(
                work_id="2006/395",
                address="section:1",
                source_record_id="record:1",
                raw_manifestation_id="manifestation:old",
                raw_source_unit_id="unit:old",
                consolidated_manifestation_id="manifestation:new",
                consolidated_source_unit_id="unit:new",
                raw_text="kuin20",
                consolidated_text="kuin 20",
                amendment_touched=False,
                correction_kind=FiSourceCorrectionKind.KEEPER_CORRECTION,
            )
        ]
    )
    assert census.rows[0].correction_event_id
    assert census.events[0].correction_event_id == census.rows[0].correction_event_id
    assert census.deltas[0].source_unit_delta == "text_changed"


def test_official_correction_enum_and_reference_cannot_mint_event() -> None:
    census = census_untouched_fi_units(
        [
            FiUntouchedSourceComparison(
                work_id="2006/395",
                address="section:1",
                source_record_id="record:1",
                raw_manifestation_id="manifestation:old",
                raw_source_unit_id="unit:old",
                consolidated_manifestation_id="manifestation:new",
                consolidated_source_unit_id="unit:new",
                raw_text="kuin20",
                consolidated_text="kuin 20",
                amendment_touched=False,
                correction_kind=FiSourceCorrectionKind.OFFICIAL_CORRIGENDUM,
                corrigendum_ref="FI-CORRIGENDUM-2026-01",
            )
        ]
    )
    assert census.rows[0].disposition is FiSourceUnitDisposition.UNTOUCHED_DIFFERENCE
    assert census.rows[0].correction_event_id == ""
    assert "validated instrument" in census.rows[0].reason
    assert census.events == ()
    assert len(census.deltas) == 1


def test_validated_official_instrument_is_evidence_only_and_bound() -> None:
    instrument = FiValidatedOfficialCorrectionInstrument.from_observed_instrument(
        source_record_id="record:1",
        old_source_unit_id="unit:old",
        new_source_unit_id="unit:new",
        affected_work_id="2006/395",
        instrument_ref="FI-CORRIGENDUM-2026-01",
        instrument_bytes=b"official correction bytes",
    )
    census = census_untouched_fi_units(
        [
            FiUntouchedSourceComparison(
                work_id="2006/395",
                address="section:1",
                source_record_id="record:1",
                raw_manifestation_id="manifestation:old",
                raw_source_unit_id="unit:old",
                consolidated_manifestation_id="manifestation:new",
                consolidated_source_unit_id="unit:new",
                raw_text="kuin20",
                consolidated_text="kuin 20",
                amendment_touched=False,
                correction_kind=FiSourceCorrectionKind.OFFICIAL_CORRIGENDUM,
                corrigendum_ref="FI-CORRIGENDUM-2026-01",
                validated_official_instrument=instrument,
            )
        ]
    )
    assert census.rows[0].correction_event_id == census.events[0].correction_event_id
    assert census.events[0].legal_effect == "evidence_only"
    assert census.deltas[0].source_unit_delta == "text_changed"


def test_validated_official_instrument_cannot_bind_foreign_work_or_relation() -> None:
    instrument = FiValidatedOfficialCorrectionInstrument.from_observed_instrument(
        source_record_id="record:1",
        old_source_unit_id="unit:old",
        new_source_unit_id="unit:new",
        affected_work_id="foreign-work",
        instrument_ref="FI-CORRIGENDUM-2026-01",
        instrument_bytes=b"official correction bytes",
    )
    census = census_untouched_fi_units(
        [
            FiUntouchedSourceComparison(
                work_id="2006/395",
                address="section:1",
                source_record_id="record:1",
                raw_manifestation_id="manifestation:old",
                raw_source_unit_id="unit:old",
                consolidated_manifestation_id="manifestation:new",
                consolidated_source_unit_id="unit:new",
                raw_text="kuin20",
                consolidated_text="kuin 20",
                amendment_touched=False,
                correction_kind=FiSourceCorrectionKind.OFFICIAL_CORRIGENDUM,
                corrigendum_ref="FI-CORRIGENDUM-2026-01",
                validated_official_instrument=instrument,
            )
        ]
    )
    assert census.events == ()
    assert "validated instrument" in census.rows[0].reason


def test_confirmed_adjudication_changes_only_descriptive_cause() -> None:
    ledger = _ledger()
    event_id = ledger.event_rows[0].event_id
    candidate = FiFiAdjudication(
        adjudication_id="fi-fi-adjudication:test",
        statute_id="2006/395",
        event_ids=(event_id,),
        cause=FiFiCause.ORACLE_EDITORIAL_PATHOLOGY,
        status=FiFiAdjudicationStatus.CANDIDATE,
        detail="typed keeper witness says consolidated wording is editorial",
        witness_kind="keeper_correction_event",
    )
    candidate_row = candidate.to_dict()
    assert candidate_row["agreement_family"] == candidate.family
    assert candidate_row["replay_authorized"] is False
    joined = apply_fi_fi_adjudications(
        ledger,
        [confirm_adjudication(candidate, witness_refs=("correction:test",))],
    )
    assert joined.event_rows[0].cause is FiFiCause.ORACLE_EDITORIAL_PATHOLOGY
    assert joined.event_rows[0].oracle_adjudication_id == candidate.adjudication_id
    assert joined.event_rows[0].adjudication_status == "confirmed"
    assert joined.event_rows[0].safe_default == "preserve_residual_without_replay_mutation"


def test_closure_reports_unclassified_and_does_not_silently_filter() -> None:
    ledger = _ledger()
    report = evaluate_fi_fi_closure(ledger, supported_event_ids=())
    assert not report.passed
    assert report.excluded_event_ids == (ledger.event_rows[0].event_id,)
    assert any(blocker.code == "EVENT_PROFILE_EXCLUSION_RECEIPT" for blocker in report.blockers)
    report_row = report.to_dict()
    assert report_row["replay_authorized"] is False
    summary = report_row["summary"]
    assert isinstance(summary, dict)
    assert summary["selected_event_count"] == 0
    assert report_row["blockers"]


def test_confirm_requires_exact_witness() -> None:
    candidate = FiFiAdjudication(
        adjudication_id="fi-fi-adjudication:test",
        statute_id="2006/395",
        event_ids=("fi-fi-event:test",),
        cause=FiFiCause.TEMPORAL_MISMATCH,
        status=FiFiAdjudicationStatus.CANDIDATE,
        detail="metadata candidate",
        witness_kind="oracle_metadata",
    )
    with pytest.raises(ValueError, match="witness"):
        confirm_adjudication(candidate, witness_refs=())
