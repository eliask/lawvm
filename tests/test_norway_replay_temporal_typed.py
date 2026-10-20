"""Focused Norway replay typed-until-nest pins for temporal skip adjudication."""

import pytest

from lawvm.core.temporal_resolution import (
    TEMPORAL_FUTURE_EFFECTIVE_DATE,
    TEMPORAL_RESOLUTION_FAMILY,
    TEMPORAL_UNKNOWN_EFFECTIVE_DATE,
    TEMPORAL_UNRESOLVED_CONTINGENT,
    TemporalResolutionEvidence,
    TemporalResolutionStatus,
)
from lawvm.norway.replay import (
    NO_REPLAY_CONTINGENT_COMMENCEMENT_SKIPPED,
    NO_REPLAY_FUTURE_EFFECTIVE_SKIPPED,
    NO_REPLAY_UNKNOWN_EFFECTIVE_SKIPPED,
    _no_replay_temporal_skip_adjudication,
    _no_replay_temporal_skip_evidence,
)

_SOURCE_ID = "no/lov/2025-06-01-99/amend/1"


@pytest.mark.parametrize(
    (
        "kind",
        "message",
        "temporal_status",
        "blocking",
        "effective_date",
        "as_of",
        "effective_status",
        "expected_strict_disposition",
    ),
    (
        (
            NO_REPLAY_CONTINGENT_COMMENCEMENT_SKIPPED,
            "Norway replay skipped amendment: commencement is contingent and unresolved.",
            TEMPORAL_UNRESOLVED_CONTINGENT,
            True,
            "",
            "",
            "contingent",
            "block",
        ),
        (
            NO_REPLAY_UNKNOWN_EFFECTIVE_SKIPPED,
            "Norway replay skipped amendment: effective date is missing or unknown.",
            TEMPORAL_UNKNOWN_EFFECTIVE_DATE,
            True,
            "",
            "",
            "unknown",
            "block",
        ),
        (
            NO_REPLAY_FUTURE_EFFECTIVE_SKIPPED,
            "Norway replay skipped amendment: effective date is after the requested point in time.",
            TEMPORAL_FUTURE_EFFECTIVE_DATE,
            False,
            "2026-01-01",
            "2025-06-15",
            "fixed",
            "record",
        ),
    ),
)
def test_no_replay_temporal_skip_evidence_stays_typed_until_nest(
    kind: str,
    message: str,
    temporal_status: TemporalResolutionStatus,
    blocking: bool,
    effective_date: str,
    as_of: str,
    effective_status: str,
    expected_strict_disposition: str,
) -> None:
    detail = {"effective_status": effective_status}

    typed = _no_replay_temporal_skip_evidence(
        kind=kind,
        message=message,
        source_id=_SOURCE_ID,
        temporal_status=temporal_status,
        detail=detail,
        blocking=blocking,
        effective_date=effective_date,
        as_of=as_of,
    )
    assert type(typed) is TemporalResolutionEvidence

    expected_wire = typed.to_diagnostic_detail()
    detail_out: list[dict[str, object]] = []
    detail_out.append(expected_wire)
    assert detail_out[0] == expected_wire
    assert detail_out[0]["temporal_resolution_status"] == temporal_status
    assert detail_out[0]["family"] == TEMPORAL_RESOLUTION_FAMILY
    assert detail_out[0]["phase"] == "temporal"
    assert detail_out[0]["rule_id"] == kind
    assert detail_out[0]["reason"] == message
    assert detail_out[0]["blocking"] is blocking
    assert detail_out[0]["strict_disposition"] == expected_strict_disposition
    assert detail_out[0]["source_id"] == _SOURCE_ID
    assert detail_out[0]["effective_status"] == effective_status
    if effective_date:
        assert detail_out[0]["effective_date"] == effective_date
    if as_of:
        assert detail_out[0]["as_of"] == as_of

    adjudication = _no_replay_temporal_skip_adjudication(
        kind=kind,
        message=message,
        source_id=_SOURCE_ID,
        temporal_status=temporal_status,
        detail=detail,
        blocking=blocking,
        effective_date=effective_date,
        as_of=as_of,
    )
    assert adjudication.detail == expected_wire
    assert adjudication.kind == kind
    assert adjudication.phase == "temporal"
    assert adjudication.blocking is blocking
