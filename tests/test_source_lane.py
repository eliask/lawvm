from dataclasses import replace
from typing import Any, cast

import pytest

from lawvm.core.frozen_values import FrozenDict
from lawvm.core.source_lane import (
    SourceLaneAttempt,
    SourceLaneSelectionEvidence,
    source_lane_attempt_from_mapping,
)

def test_source_lane_selection_projects_diagnostic_detail() -> None:
    evidence = SourceLaneSelectionEvidence(
        rule_id="test_source_lane_selected",
        phase="acquisition",
        reason="fallback lane selected with evidence",
        selected_lane="legacy",
        selected_locator="https://example.test/source.pdf",
        attempts=(
            SourceLaneAttempt(
                lane="legacy",
                locator="https://example.test/source.pdf",
                lane_attempt_status="valid",
                detail={"payload_digest": "abc"},
            ),
        ),
        detail={"source_id": "source-1"},
    )

    assert evidence.to_diagnostic_detail() == {
        "rule_id": "test_source_lane_selected",
        "family": "source_lane_selection",
        "phase": "acquisition",
        "reason": "fallback lane selected with evidence",
        "blocking": False,
        "strict_disposition": "record",
        "quirks_disposition": "record",
        "selected_source_lane": "legacy",
        "selected_source_locator": "https://example.test/source.pdf",
        "source_lane_attempts": (
            {
                "lane": "legacy",
                "lane_attempt_status": "valid",
                "locator": "https://example.test/source.pdf",
                "payload_digest": "abc",
            },
        ),
        "source_id": "source-1",
    }


def test_source_lane_attempt_from_mapping_accepts_url_alias() -> None:
    attempt = source_lane_attempt_from_mapping(
        {
            "lane": "official_pdf",
            "url": "https://example.test/source.pdf",
            "lane_attempt_status": "valid_pdf",
        }
    )

    assert attempt == SourceLaneAttempt(
        lane="official_pdf",
        locator="https://example.test/source.pdf",
        lane_attempt_status="valid_pdf",
    )


def test_source_lane_selection_normalizes_attempts_and_detail() -> None:
    detail = {"nested": {"key": ["value"]}}
    attempt = SourceLaneAttempt(
        lane="legacy",
        lane_attempt_status="valid",
        detail=cast(Any, detail),
    )
    attempts = [attempt]

    evidence = SourceLaneSelectionEvidence(
        rule_id="test_source_lane_selected",
        phase="acquisition",
        reason="fallback lane selected with evidence",
        selected_lane="legacy",
        attempts=cast(Any, attempts),
        detail={"source_id": "source-1"},
    )

    attempts.clear()
    detail["nested"]["key"].append("mutated")

    assert evidence.attempts == (attempt,)
    assert isinstance(attempt.detail, FrozenDict)
    assert attempt.detail["nested"]["key"] == ("value",)
    diagnostic_detail = cast(dict[str, Any], evidence.to_diagnostic_detail())
    attempts_detail = cast(
        tuple[dict[str, Any], ...], diagnostic_detail["source_lane_attempts"]
    )
    assert attempts_detail[0]["nested"]["key"] == (
        "value",
    )


def test_source_lane_attempt_wire_projection_rejects_unsupported_detail_values() -> None:
    with pytest.raises(TypeError, match=r"frozen_values\.diagnostic_value"):
        SourceLaneAttempt(
            lane="legacy",
            lane_attempt_status="selected",
            detail=cast(Any, {"unsupported": object()}),
        )


def test_source_lane_selection_rejects_unowned_selection_shape() -> None:
    with pytest.raises(ValueError, match="selected_lane"):
        SourceLaneSelectionEvidence(
            rule_id="test_source_lane_selected",
            phase="acquisition",
            reason="fallback lane selected with evidence",
            selected_lane="",
            attempts=(SourceLaneAttempt(lane="legacy", lane_attempt_status="valid"),),
        )

    with pytest.raises(ValueError, match="attempts"):
        SourceLaneSelectionEvidence(
            rule_id="test_source_lane_selected",
            phase="acquisition",
            reason="fallback lane selected with evidence",
            selected_lane="legacy",
            attempts=(),
        )

    with pytest.raises(ValueError, match="override source-lane keys"):
        SourceLaneAttempt(lane="legacy", lane_attempt_status="valid", detail={"lane_attempt_status": "override"})

    with pytest.raises(ValueError, match="override source-lane keys"):
        SourceLaneSelectionEvidence(
            rule_id="test_source_lane_selected",
            phase="acquisition",
            reason="fallback lane selected with evidence",
            selected_lane="legacy",
            attempts=(SourceLaneAttempt(lane="legacy", lane_attempt_status="valid"),),
            detail={"selected_source_lane": "override"},
        )

    with pytest.raises(ValueError, match="attempts must contain SourceLaneAttempt"):
        SourceLaneSelectionEvidence(
            rule_id="test_source_lane_selected",
            phase="acquisition",
            reason="fallback lane selected with evidence",
            selected_lane="legacy",
            attempts=cast(Any, ("not-an-attempt",)),
        )

    with pytest.raises(ValueError, match="detail must be a mapping"):
        SourceLaneAttempt(lane="legacy", lane_attempt_status="valid", detail=cast(Any, []))


def test_source_lane_selection_requires_selected_lane_to_be_attempted_or_explicit_none() -> None:
    with pytest.raises(ValueError, match="selected_lane must match an attempted lane"):
        SourceLaneSelectionEvidence(
            rule_id="test_source_lane_selected",
            phase="acquisition",
            reason="selected lane was not listed among attempts",
            selected_lane="enacted_xml",
            attempts=(SourceLaneAttempt(lane="current_xml", lane_attempt_status="too_small"),),
        )

    evidence = SourceLaneSelectionEvidence(
        rule_id="test_source_lane_failed",
        phase="acquisition",
        reason="all lanes failed",
        selected_lane="no_source_lane_selected_fetch_failed",
        attempts=(SourceLaneAttempt(lane="official_xml", lane_attempt_status="fetch_failed"),),
        blocking=True,
        strict_disposition="block",
    )
    assert evidence.to_diagnostic_detail()["selected_source_lane"] == "no_source_lane_selected_fetch_failed"

    with pytest.raises(ValueError, match="selected_lane_route_from"):
        SourceLaneSelectionEvidence(
            rule_id="test_source_lane_selected_route",
            phase="acquisition",
            reason="selected route lacks explicit routing evidence",
            selected_lane="sec1_fallback_pre_routing",
            attempts=(SourceLaneAttempt(lane="sec1_fallback", lane_attempt_status="selected"),),
        )

    routed = SourceLaneSelectionEvidence(
        rule_id="test_source_lane_selected_route",
        phase="acquisition",
        reason="selected route is a more specific variant of the selected lane",
        selected_lane="sec1_fallback_pre_routing",
        attempts=(SourceLaneAttempt(lane="sec1_fallback", lane_attempt_status="selected"),),
        detail={
            "selected_lane_route_from": "sec1_fallback",
            "selected_lane_routing_rule": "pre-routing fallback",
        },
    )
    routed_detail = routed.to_diagnostic_detail()
    routed_attempts = cast(
        tuple[dict[str, Any], ...], routed_detail["source_lane_attempts"]
    )
    assert routed_attempts[0]["lane_attempt_status"] == "selected"
    assert routed_detail["selected_lane_route_from"] == "sec1_fallback"

    with pytest.raises(ValueError, match="selected_lane_route_from"):
        SourceLaneSelectionEvidence(
            rule_id="test_source_lane_failed_route",
            phase="acquisition",
            reason="a parse failure must not prove a routed selection",
            selected_lane="sec1_fallback_pre_routing",
            attempts=(
                SourceLaneAttempt(
                    lane="sec1_fallback",
                    lane_attempt_status="selected_parse_failed",
                ),
            ),
            detail={
                "selected_lane_route_from": "sec1_fallback",
                "selected_lane_routing_rule": "pre-routing fallback",
            },
        )

    identical = SourceLaneSelectionEvidence(
        rule_id="test_source_lane_existing_identical",
        phase="acquisition",
        reason="an existing byte-identical source was selected",
        selected_lane="existing",
        attempts=(
            SourceLaneAttempt(
                lane="existing",
                lane_attempt_status="selected_existing_identical",
            ),
        ),
    )
    assert identical.selected_lane == "existing"


def test_source_lane_rejects_untyped_direct_metadata() -> None:
    attempt = SourceLaneAttempt(
        lane="legacy",
        locator="source://legacy",
        lane_attempt_status="selected",
    )
    evidence = SourceLaneSelectionEvidence(
        rule_id="test_source_lane_selected",
        phase="acquisition",
        reason="typed lane selected",
        selected_lane="legacy",
        selected_locator="source://legacy",
        attempts=(attempt,),
    )

    with pytest.raises(TypeError, match="lane.*string"):
        replace(attempt, lane=cast(Any, 1))
    with pytest.raises(TypeError, match="locator.*string"):
        replace(attempt, locator=cast(Any, 1))
    with pytest.raises(TypeError, match="lane_attempt_status.*string"):
        replace(attempt, lane_attempt_status=cast(Any, 1))
    with pytest.raises(TypeError, match="rule_id.*string"):
        replace(evidence, rule_id=cast(Any, 1))
    with pytest.raises(TypeError, match="selected_locator.*string"):
        replace(evidence, selected_locator=cast(Any, 1))
    with pytest.raises(TypeError, match="blocking.*boolean"):
        replace(evidence, blocking=cast(Any, 1))
    with pytest.raises(TypeError, match="strict_disposition.*string"):
        replace(evidence, strict_disposition=cast(Any, 1))
    with pytest.raises(TypeError, match="quirks_disposition.*QuirksDisposition"):
        replace(evidence, quirks_disposition=cast(Any, "record"))
    with pytest.raises(TypeError, match="selected_lane_route_from.*string"):
        SourceLaneSelectionEvidence(
            rule_id="test_source_lane_route",
            phase="acquisition",
            reason="route proof must stay typed",
            selected_lane="legacy_pre_routing",
            attempts=(attempt,),
            detail={
                "selected_lane_route_from": 1,
                "selected_lane_routing_rule": "named route",
            },
        )


def test_source_lane_mapping_rejects_untyped_wire_metadata() -> None:
    with pytest.raises(TypeError, match="lane.*string"):
        source_lane_attempt_from_mapping(
            {"lane": 1, "lane_attempt_status": "selected"}
        )
    with pytest.raises(TypeError, match="locator.*string"):
        source_lane_attempt_from_mapping(
            {"lane": "legacy", "locator": 1, "lane_attempt_status": "selected"}
        )
    with pytest.raises(TypeError, match="lane_attempt_status.*string"):
        source_lane_attempt_from_mapping(
            {"lane": "legacy", "lane_attempt_status": 1}
        )

def test_source_lane_detail_defaults_are_frozen_dicts() -> None:
    attempt = SourceLaneAttempt(lane="legacy", lane_attempt_status="valid")
    evidence = SourceLaneSelectionEvidence(
        rule_id="test_source_lane_selected",
        phase="acquisition",
        reason="fallback lane selected with evidence",
        selected_lane="legacy",
        attempts=(attempt,),
    )
    assert type(attempt.detail) is FrozenDict
    assert attempt.detail == FrozenDict()
    assert type(evidence.detail) is FrozenDict
    assert evidence.detail == FrozenDict()


def test_source_lane_detail_survives_caller_and_nested_mutation() -> None:
    attempt_caller: dict[str, object] = {
        "payload_digest": "abc",
        "labels": ["lane"],
    }
    attempt = SourceLaneAttempt(
        lane="legacy",
        lane_attempt_status="valid",
        detail=cast(Any, attempt_caller),
    )
    attempt_expected = attempt.detail
    attempt_caller["extra"] = "injected"
    attempt_caller["labels"] = ["mutated"]
    assert attempt.detail == attempt_expected
    assert attempt.detail["labels"] == ("lane",)
    assert isinstance(attempt.detail, FrozenDict)
    with pytest.raises(TypeError, match="FrozenDict is immutable"):
        cast(Any, attempt.detail)["payload_digest"] = "mutated"

    evidence_caller: dict[str, object] = {
        "source_id": "source-1",
        "tags": ["selected"],
    }
    evidence = SourceLaneSelectionEvidence(
        rule_id="test_source_lane_selected",
        phase="acquisition",
        reason="fallback lane selected with evidence",
        selected_lane="legacy",
        attempts=(attempt,),
        detail=cast(Any, evidence_caller),
    )
    evidence_expected = evidence.detail
    evidence_caller["extra"] = "injected"
    evidence_caller["tags"] = ["mutated"]
    assert evidence.detail == evidence_expected
    assert evidence.detail["tags"] == ("selected",)
    assert isinstance(evidence.detail, FrozenDict)
    with pytest.raises(TypeError, match="FrozenDict is immutable"):
        cast(Any, evidence.detail)["source_id"] = "mutated"
