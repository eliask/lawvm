"""Focused Korea acquisition source-lane typed-until-nest pins."""

from lawvm.core.frozen_values import FrozenDiagnosticValue
from lawvm.core.source_lane import SourceLaneAttempt, SourceLaneSelectionEvidence, nest_source_lane_selection_detail
from lawvm.korea.acquisition import (
    KOREAN_LANE_SPECS,
    KoreanSourceLane,
    _nest_kr_acquisition_source_lane_selection,
    _source_lane_evidence,
)


def _assert_kr_source_lane_stays_typed_until_nest(
    typed: SourceLaneSelectionEvidence,
) -> dict[str, FrozenDiagnosticValue]:
    assert type(typed) is SourceLaneSelectionEvidence
    expected_wire = typed.to_diagnostic_detail()
    nest = _nest_kr_acquisition_source_lane_selection(typed)
    assert nest == expected_wire
    assert nest == nest_source_lane_selection_detail(typed)
    assert nest["family"] == "source_lane_selection"
    return nest


def test_kr_acquisition_blocking_http_error_source_lane_stays_typed_until_nest() -> None:
    spec = KOREAN_LANE_SPECS[KoreanSourceLane.GAZETTE]
    attempts = (
        SourceLaneAttempt(
            lane=spec.lane.value,
            locator="kr://gazette/list",
            lane_attempt_status="http_error",
            detail={"url": "https://gwanbo.go.kr/example"},
        ),
    )
    typed = _source_lane_evidence(
        spec=spec,
        locator="kr://gazette/list",
        reason="HTTP status 403",
        attempts=attempts,
        blocking=True,
    )
    nest = _assert_kr_source_lane_stays_typed_until_nest(typed)
    assert nest["rule_id"] == "kr_acquisition_source_lane_selection"
    assert nest["selected_source_lane"] == f"no_source_lane_selected_{spec.lane.value}"
    assert nest["selected_source_locator"] == ""
    assert nest["source_lane_attempts"][0]["lane"] == spec.lane.value
    assert nest["source_lane_attempts"][0]["lane_attempt_status"] == "http_error"


def test_kr_acquisition_successful_lane_source_lane_stays_typed_until_nest() -> None:
    spec = KOREAN_LANE_SPECS[KoreanSourceLane.LAW_CENTER_LAW]
    attempts = (
        SourceLaneAttempt(
            lane=spec.lane.value,
            locator="kr://law-center/list/page-1",
            lane_attempt_status="selected",
            detail={"url": "https://www.law.go.kr/example"},
        ),
    )
    typed = _source_lane_evidence(
        spec=spec,
        locator="kr://law-center/list/page-1",
        reason="list page acquired",
        attempts=attempts,
        blocking=False,
    )
    nest = _assert_kr_source_lane_stays_typed_until_nest(typed)
    assert nest["selected_source_lane"] == spec.lane.value
    assert nest["selected_source_locator"] == "kr://law-center/list/page-1"
    assert nest["strict_disposition"] == "record"
