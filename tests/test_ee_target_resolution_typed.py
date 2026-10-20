"""Focused Estonia target_resolution typed-until-nest pins."""

from lawvm.core.target_resolution import (
    TARGET_REJECTED,
    TargetResolutionCandidate,
    TargetResolutionCoverage,
)
from lawvm.core.diagnostic_records import diagnostic_detail
from lawvm.core.quirks_disposition import QuirksDisposition
from lawvm.estonia.target_resolution import (
    _ee_parse_rejection_target_resolution_coverage,
    _record_ee_parse_rejection,
)
from lawvm.replay_adjudication import CompileAdjudication


def test_ee_parse_rejection_target_resolution_stays_typed_until_nest() -> None:
    rule_id = "ee_new_format_op_text_target_title_mismatch"
    reason = "target_title_mismatch"
    target_title = "Karistusseadustik"
    statute_fragment = "Võlaõigusseadus"
    source_id = "ee/12345678901234"

    typed = _ee_parse_rejection_target_resolution_coverage(
        rule_id=rule_id,
        reason=reason,
        source_id=source_id,
        target_title=target_title,
        statute_fragment=statute_fragment,
        candidates=(
            TargetResolutionCandidate(
                target=statute_fragment,
                reason="source_statute_fragment",
            ),
        ),
    )
    assert type(typed) is TargetResolutionCoverage

    expected_wire = typed.to_diagnostic_detail()
    nest = diagnostic_detail(
        rule_id=rule_id,
        phase="parse",
        family="target_resolution_recovery",
        reason=reason,
        blocking=True,
        strict_disposition="block",
        quirks_disposition=QuirksDisposition.RECORD,
        detail={
            "target_title": target_title,
            "statute_fragment": statute_fragment,
            "target_resolution": typed.to_diagnostic_detail(),
        },
    )
    assert nest["target_resolution"] == expected_wire
    assert nest["target_resolution"]["target_resolution_status"] == TARGET_REJECTED
    assert nest["target_resolution"]["source_target"] == target_title
    assert nest["target_title"] == target_title
    assert nest["statute_fragment"] == statute_fragment


def test_ee_record_parse_rejection_nest_matches_typed_coverage() -> None:
    adjudications: list[CompileAdjudication] = []
    _record_ee_parse_rejection(
        adjudications,
        kind="ee_parse_constitutional_review_rejected",
        message="synthetic witness",
        source_id="ee/synthetic",
        rule_id="ee_parse_constitutional_review_missing_target_title",
        reason="missing_target_title",
        family="target_resolution_recovery",
    )
    assert len(adjudications) == 1
    detail = adjudications[0].detail
    assert detail["target_resolution"]["target_resolution_status"] == TARGET_REJECTED
    assert detail["target_resolution"]["source_target"] == "ee/synthetic"
