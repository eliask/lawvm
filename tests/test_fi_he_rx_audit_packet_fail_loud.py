"""Fail-loud witnesses for RX packet geometry fallbacks."""
from __future__ import annotations

from lawvm.tools import fi_he_rx_audit_packet as packet


def test_band_geometry_failure_is_retained() -> None:
    failures: list[packet.RxAuditPacketFailure] = []

    location = packet._band_fractions(
        b"not a pdf", 0, ["anchor"], failure_sink=failures
    )

    assert location == (None, None, "full_page_with_hint")
    assert failures
    assert failures[0].rule_id == "lawvm_fi_he_rx_band_geometry_failed"
    assert failures[0].stage == "pdfium_band_geometry"


def test_page_geometry_failure_is_retained() -> None:
    failures: list[packet.RxAuditPacketFailure] = []

    size = packet._page_size_pts(b"not a pdf", 0, failure_sink=failures)

    assert size == (0.0, 0.0)
    assert failures
    assert failures[0].rule_id == "lawvm_fi_he_rx_page_geometry_failed"
    assert failures[0].stage == "pdfium_page_geometry"


def test_failure_witness_fields_are_bounded() -> None:
    failure = packet.RxAuditPacketFailure("s" * 200, "d" * 600, page_index=3, rule_id="r" * 200)

    assert len(failure.stage) == 120
    assert len(failure.detail) == 400
    assert failure.page_index == 3
    assert len(failure.rule_id) == 120
