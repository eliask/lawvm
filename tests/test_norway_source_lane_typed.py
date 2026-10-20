"""Focused Norway source-lane typed-until-nest pins."""

import hashlib
from typing import cast

from lawvm.core.source_lane import SourceLaneSelectionEvidence, nest_source_lane_selection_detail
from lawvm.norway.index import (
    NO_ACQUISITION_DUPLICATE_LOGICAL_LOCATOR,
    _no_duplicate_logical_locator_source_lane_evidence,
    _no_index_duplicate_logical_locator_diagnostic,
)
from lawvm.norway.sources import (
    NOLocatedArtifact,
    _no_ingest_duplicate_locator_source_lane_evidence,
)


def _assert_source_lane_stays_typed_until_nest(typed: SourceLaneSelectionEvidence) -> dict[str, object]:
    assert type(typed) is SourceLaneSelectionEvidence
    expected_wire = typed.to_diagnostic_detail()
    nest = nest_source_lane_selection_detail(typed)
    assert nest == expected_wire
    assert nest["family"] == "source_lane_selection"
    return nest


def test_no_index_duplicate_logical_locator_source_lane_stays_typed_until_nest() -> None:
    payload = b"<html><body>witness</body></html>"
    artifacts = [
        NOLocatedArtifact(
            locator="no://lovtid/2025-02-02-5/amendment.xml",
            logical_id="no/lovtid/2025-02-02-5",
            source_name="lovtidend-avd1-2025-2026.tar.bz2",
            member_name="lti/2025/nl-20250202-005.xml",
            payload=payload,
        ),
        NOLocatedArtifact(
            locator="no://lovtid/2025-02-02-5/amendment.xml",
            logical_id="no/lovtid/2025-02-02-5",
            source_name="lovtidend-avd1-2025.tar.bz2",
            member_name="lti/2025/nl-20250202-005.xml",
            payload=payload,
        ),
    ]
    selected = min(artifacts, key=lambda item: (item.source_name, item.member_name))
    typed = _no_duplicate_logical_locator_source_lane_evidence(
        logical_id="no/lovtid/2025-02-02-5",
        locator="no://lovtid/2025-02-02-5/amendment.xml",
        artifacts=artifacts,
        identical_payloads=True,
        selected=selected,
    )
    nest = _assert_source_lane_stays_typed_until_nest(typed)
    assert nest["rule_id"] == NO_ACQUISITION_DUPLICATE_LOGICAL_LOCATOR

    diagnostic = _no_index_duplicate_logical_locator_diagnostic(
        logical_id="no/lovtid/2025-02-02-5",
        locator="no://lovtid/2025-02-02-5/amendment.xml",
        artifacts=artifacts,
        identical_payloads=True,
    )
    assert diagnostic["source_lane_selection"] == nest


def test_no_ingest_duplicate_locator_source_lane_stays_typed_until_nest() -> None:
    existing_payload = b"<html><body>existing</body></html>"
    incoming_payload = b"<html><body>incoming</body></html>"
    artifact = NOLocatedArtifact(
        locator="no://lovtid/2025-02-02-5/amendment.xml",
        logical_id="no/lovtid/2025-02-02-5",
        source_name="lovtidend-avd1-2025-2026.tar.bz2",
        member_name="lti/2025/nl-20250202-005.xml",
        payload=incoming_payload,
    )
    typed = _no_ingest_duplicate_locator_source_lane_evidence(
        artifact=artifact,
        identical_payloads=False,
        existing_payload=existing_payload,
    )
    nest = _assert_source_lane_stays_typed_until_nest(typed)
    assert nest["rule_id"] == "no_acquisition_duplicate_logical_locator"
    assert nest["selected_source_lane"] == "existing_farchive_locator"
    attempts = cast(list[dict[str, object]], nest["source_lane_attempts"])
    assert hashlib.sha256(existing_payload).hexdigest() in {
        attempt["payload_digest"]
        for attempt in attempts
        if "payload_digest" in attempt
    }
