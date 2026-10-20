"""Focused Norway replay typed-until-nest pins for target resolution."""

from lawvm.core.diagnostic_records import diagnostic_detail
from lawvm.core.quirks_disposition import QuirksDisposition
from lawvm.core.target_resolution import (
    TARGET_REJECTED,
    TARGET_RESOLUTION_FAMILY,
    TargetResolutionCandidate,
    TargetResolutionCoverage,
)
from lawvm.norway.replay import (
    NO_REPLAY_NO_MATCHING_CHANGE_GROUP,
    _no_replay_no_matching_change_group_target_resolution_coverage,
)


def test_no_replay_no_matching_change_group_target_resolution_stays_typed_until_nest() -> None:
    rule_id = NO_REPLAY_NO_MATCHING_CHANGE_GROUP
    reason = "parsed_change_groups_did_not_target_indexed_base"
    expected_base_id = "no/lov/2025-01-01-1"
    parsed_group_bases = ("no/lov/2025-01-01-2",)

    typed = _no_replay_no_matching_change_group_target_resolution_coverage(
        rule_id=rule_id,
        reason=reason,
        expected_base_id=expected_base_id,
        parsed_group_bases=parsed_group_bases,
    )
    assert type(typed) is TargetResolutionCoverage

    expected_wire = typed.to_diagnostic_detail()
    nest = diagnostic_detail(
        rule_id=rule_id,
        phase="replay",
        family=TARGET_RESOLUTION_FAMILY,
        reason=reason,
        blocking=True,
        strict_disposition="block",
        quirks_disposition=QuirksDisposition.RECORD,
        detail={
            "base_id": expected_base_id,
            "effective_date": "2025-02-10",
            "parsed_group_bases": parsed_group_bases,
            "parser_adjudication_count": 0,
            "target_resolution": typed.to_diagnostic_detail(),
        },
    )
    assert nest["target_resolution"] == expected_wire
    assert nest["target_resolution"]["target_resolution_status"] == TARGET_REJECTED
    assert nest["target_resolution"]["source_target"] == expected_base_id
    assert nest["target_resolution"]["target_candidates"] == (
        TargetResolutionCandidate(
            target="no/lov/2025-01-01-2",
            reason="parsed_change_group_base",
        )._to_diagnostic_dict(),
    )
    assert nest["base_id"] == expected_base_id
    assert nest["parsed_group_bases"] == parsed_group_bases
