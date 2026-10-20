from lawvm.core.source_lane import SourceLaneSelectionEvidence
from lawvm.estonia.fetch import RTXmlMetadataDiagnostic, RedactionsFeedDiagnostic


def test_ee_redactions_feed_source_lane_stays_typed_until_nest() -> None:
    diagnostic = RedactionsFeedDiagnostic(
        rule_id="ee_redactions_feed_unavailable",
        family="source_pathology",
        phase="acquisition",
        reason="feed unavailable",
        grupi_id="123",
        url="https://example.test/feed",
        exception_type="RuntimeError",
    )
    typed = diagnostic.source_lane_selection_evidence()
    assert type(typed) is SourceLaneSelectionEvidence
    expected_wire = typed.to_diagnostic_detail()
    detail = diagnostic.as_detail()
    assert detail["source_lane_selection"] == expected_wire
    assert expected_wire["family"] == "source_lane_selection"
    assert expected_wire["selected_source_lane"] == "no_source_lane_selected_fetch_failed"


def test_redactions_feed_diagnostic_detail_uses_standard_envelope() -> None:
    diagnostic = RedactionsFeedDiagnostic(
        rule_id="ee_redactions_feed_unavailable",
        family="source_pathology",
        phase="acquisition",
        reason="feed unavailable",
        grupi_id="123",
        url="https://example.test/feed",
        exception_type="RuntimeError",
    )

    projected_lane = diagnostic.source_lane_selection_evidence().to_diagnostic_detail()

    assert diagnostic.as_detail() == {
        "rule_id": "ee_redactions_feed_unavailable",
        "phase": "acquisition",
        "blocking": True,
        "strict_disposition": "block",
        "quirks_disposition": "record",
        "family": "source_pathology",
        "reason": "feed unavailable",
        "grupi_id": "123",
        "url": "https://example.test/feed",
        "exception_type": "RuntimeError",
        "source_lane_selection": projected_lane,
    }


def test_rt_xml_metadata_diagnostic_detail_preserves_nested_detail() -> None:
    diagnostic = RTXmlMetadataDiagnostic(
        rule_id="ee_rt_xml_metadata_parse_failed",
        family="source_pathology",
        phase="extraction",
        reason="metadata parse failed",
        extractor="extract_amendment_refs",
        exception_type="ParseError",
        element_name="muutmismarge",
        detail={"aktViide": "456"},
        blocking=False,
    )

    assert diagnostic.as_detail() == {
        "rule_id": "ee_rt_xml_metadata_parse_failed",
        "phase": "extraction",
        "blocking": False,
        "strict_disposition": "block",
        "quirks_disposition": "record",
        "family": "source_pathology",
        "reason": "metadata parse failed",
        "extractor": "extract_amendment_refs",
        "exception_type": "ParseError",
        "element_name": "muutmismarge",
        "detail": {"aktViide": "456"},
    }
