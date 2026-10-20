"""Focused Estonia replay source-lane typed-until-nest pins."""

import pytest

from lawvm.core.source_lane import SourceLaneSelectionEvidence
from lawvm.estonia.replay import (
    _EE_AMENDMENT_PARSE_FAILED_RULE,
    _EE_AMENDMENT_SOURCE_FETCH_FAILED_RULE,
    _EE_CANCELLED_PENDING_REF_FETCH_FAILED_RULE,
    _EE_EXTRACT_ACT_TITLE_PARSE_FAILED_RULE,
    _EE_PENDING_AMENDMENT_METAPASS_PARSE_FAILED_RULE,
    _EE_PENDING_SOURCE_ACT_COMMENCEMENT_FETCH_FAILED_RULE,
    _EE_TEMPORAL_SOURCE_SCAN_FAILED_RULE,
    _ee_rt_xml_source_lane_detail,
    _nest_ee_rt_xml_source_lane_selection,
)

_AKT_VIIDE = "108072025001"


def _assert_ee_rt_xml_source_lane_stays_typed_until_nest(
    typed: SourceLaneSelectionEvidence,
) -> dict[str, object]:
    assert type(typed) is SourceLaneSelectionEvidence
    expected_wire = typed.to_diagnostic_detail()
    nest = _nest_ee_rt_xml_source_lane_selection(typed)
    assert nest == expected_wire
    assert nest["family"] == "source_lane_selection"
    return nest


@pytest.mark.parametrize(
    (
        "rule_id",
        "phase",
        "reason",
        "attempt_status",
        "selected_lane",
        "selected",
        "blocking",
        "expected_strict_disposition",
    ),
    (
        (
            _EE_EXTRACT_ACT_TITLE_PARSE_FAILED_RULE,
            "parse",
            "act_title_source_xml_parse_failed",
            "selected_parse_failed",
            "riigi_teataja_xml",
            True,
            False,
            "record",
        ),
        (
            _EE_CANCELLED_PENDING_REF_FETCH_FAILED_RULE,
            "acquisition",
            "pending_ref_source_fetch_failed",
            "fetch_failed",
            "no_source_lane_selected_fetch_failed",
            False,
            True,
            "block",
        ),
        (
            _EE_PENDING_SOURCE_ACT_COMMENCEMENT_FETCH_FAILED_RULE,
            "acquisition",
            "pending_source_act_commencement_source_fetch_failed",
            "fetch_failed",
            "no_source_lane_selected_fetch_failed",
            False,
            True,
            "block",
        ),
        (
            _EE_PENDING_AMENDMENT_METAPASS_PARSE_FAILED_RULE,
            "parse",
            "metapass_parse_failed",
            "selected_parse_failed",
            "riigi_teataja_xml",
            True,
            False,
            "record",
        ),
        (
            _EE_AMENDMENT_SOURCE_FETCH_FAILED_RULE,
            "acquisition",
            "amendment_source_fetch_failed",
            "fetch_failed",
            "no_source_lane_selected_fetch_failed",
            False,
            True,
            "block",
        ),
        (
            _EE_AMENDMENT_PARSE_FAILED_RULE,
            "parse",
            "amendment_parse_failed",
            "selected_parse_failed",
            "riigi_teataja_xml",
            True,
            True,
            "block",
        ),
        (
            _EE_TEMPORAL_SOURCE_SCAN_FAILED_RULE,
            "temporal",
            "temporal_source_scan_failed",
            "selected_scan_failed",
            "riigi_teataja_xml",
            True,
            True,
            "block",
        ),
    ),
    ids=[
        "prefilter_act_title_xml_parse_failed",
        "cancelled_pending_ref_fetch_failed",
        "pending_source_act_commencement_fetch_failed",
        "pending_amendment_metapass_parse_failed",
        "amendment_source_fetch_failed",
        "amendment_parse_failed",
        "temporal_source_scan_failed",
    ],
)
def test_ee_rt_xml_source_lane_detail_stays_typed_until_nest(
    rule_id: str,
    phase: str,
    reason: str,
    attempt_status: str,
    selected_lane: str,
    selected: bool,
    blocking: bool,
    expected_strict_disposition: str,
) -> None:
    typed = _ee_rt_xml_source_lane_detail(
        rule_id=rule_id,
        phase=phase,
        reason=reason,
        akt_viide=_AKT_VIIDE,
        attempt_status=attempt_status,
        selected_lane=selected_lane,
        selected=selected,
        blocking=blocking,
    )
    nest = _assert_ee_rt_xml_source_lane_stays_typed_until_nest(typed)
    assert nest["rule_id"] == rule_id
    assert nest["phase"] == phase
    assert nest["reason"] == reason
    assert nest["blocking"] is blocking
    assert nest["strict_disposition"] == expected_strict_disposition
    assert nest["selected_source_lane"] == selected_lane
    if selected:
        assert nest["selected_source_locator"] == f"ee/{_AKT_VIIDE}"
    else:
        assert nest["selected_source_locator"] == ""
    assert nest["source_lane_attempts"] == (
        {
            "lane": "riigi_teataja_xml",
            "lane_attempt_status": attempt_status,
            "locator": f"ee/{_AKT_VIIDE}",
        },
    )
