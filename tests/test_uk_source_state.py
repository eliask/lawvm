from dataclasses import replace
from typing import Any, cast

import pytest

from lawvm.corpus_store import resolve_farchive_path
from lawvm.core.source_lane import SourceLaneSelectionEvidence
from lawvm.core.target_resolution import TargetResolutionCoverage
from lawvm.uk_legislation.source_state import (
    UKStatuteXmlAcquisitionStatus,
    UKStatuteXmlContentStatus,
    UKStatuteLegalTreeStatus,
    UKSourceStatus,
    UKSourceQualityTier,
    UKSourceRootCounts,
    UKSourceState,
    UKMultipleChoiceCandidate,
    UKStatuteXmlAcquisitionState,
    UKStatuteXmlContentState,
    _uk_affecting_source_recovered_target_resolution,
    assess_uk_source_manifestation,
    classify_uk_statute_xml_acquisition,
    classify_uk_statute_xml_content,
    classify_uk_source_blob,
    uk_multiple_choice_candidate_data_urls,
    is_uk_affecting_act_xml_source_diagnostic,
    is_uk_affecting_act_xml_source_observation,
    uk_affecting_act_article_schedule_payload_source_extracted,
    uk_affecting_act_block_amendment_payload_descendant_ref_rejection,
    uk_affecting_act_compound_payload_only_block_amendment_selected,
    uk_affecting_act_current_shell_enacted_source_selected,
    uk_affecting_act_enacted_schedule_table_row_source_extracted,
    uk_affecting_act_missing_current_enacted_source_selected,
    uk_affecting_act_single_amendment_child_source_selected,
    uk_affecting_act_single_unnumbered_schedule_context_ignored,
    uk_affecting_act_xml_too_small_rejection,
    uk_enacted_blob_replay_base_usability,
    uk_root_is_metadata_only_stub,
    uk_source_state_wire_tuple,
)
from lawvm.core.xml_parse import parse_corpus_xml


_UK_ARCHIVE = resolve_farchive_path("uk_legislation.farchive", explicit_env="LAWVM_UK_LEGISLATION_FARCHIVE_DB")[0]

def test_uk_source_state_classifies_absent_too_small_and_available() -> None:
    absent = classify_uk_source_blob(None)
    assert absent.source_state_status is UKSourceStatus.ABSENT
    assert absent.size == 0
    assert absent.missing is True
    assert absent.available is False

    too_small = classify_uk_source_blob(b"<short/>")
    assert too_small.source_state_status is UKSourceStatus.TOO_SMALL
    assert too_small.size == len(b"<short/>")
    assert too_small.missing is True

    available = classify_uk_source_blob(b"x" * 100)
    assert available.source_state_status is UKSourceStatus.AVAILABLE
    assert available.size == 100
    assert available.available is True
    assert available.missing is False


def test_source_root_counts_reject_untyped_or_negative_values() -> None:
    with pytest.raises(TypeError, match="must be integers"):
        UKSourceRootCounts(body_structural=cast(Any, "1"))
    with pytest.raises(ValueError, match="non-negative"):
        UKSourceRootCounts(body_live=-1)


def test_source_manifestation_finding_rejects_untyped_blocking_flag() -> None:
    from lawvm.uk_legislation.source_state import UKSourceManifestationFinding

    with pytest.raises(TypeError, match="blocking must be bool"):
        UKSourceManifestationFinding(rule_id="finding", blocking=cast(Any, "true"))


def test_source_state_carriers_reject_untyped_scalars_and_candidates() -> None:
    with pytest.raises(TypeError, match="source state status"):
        UKSourceState(source_state_status=cast(Any, "available"), size=1)
    with pytest.raises(ValueError, match="size must be non-negative"):
        UKSourceState(source_state_status=UKSourceStatus.ABSENT, size=-1)
    with pytest.raises(TypeError, match="candidate fields must be text"):
        UKMultipleChoiceCandidate(href=cast(Any, "/ukpga/1"), title=cast(Any, 1))

    with pytest.raises(TypeError, match="candidates must be typed tuple"):
        UKStatuteXmlContentState(
            xml_content_status=UKStatuteXmlContentStatus.AVAILABLE,
            size=1,
            number_of_provisions="1",
            has_body=True,
            has_schedules=False,
            multiple_choice_candidates=cast(Any, [UKMultipleChoiceCandidate("/x", "X")]),
        )


def test_source_acquisition_carrier_rejects_untyped_status_and_parse_error() -> None:
    with pytest.raises(TypeError, match="acquisition status"):
        UKStatuteXmlAcquisitionState(
            acquisition_status=cast(Any, UKStatuteXmlAcquisitionStatus.AVAILABLE.value),
            source_status=UKSourceStatus.AVAILABLE,
            content_status=UKStatuteXmlContentStatus.AVAILABLE,
            size=1,
        )
    with pytest.raises(TypeError, match="parse_error must be text"):
        UKStatuteXmlAcquisitionState(
            acquisition_status=UKStatuteXmlAcquisitionStatus.AVAILABLE,
            source_status=UKSourceStatus.AVAILABLE,
            content_status=UKStatuteXmlContentStatus.AVAILABLE,
            size=1,
            parse_error=cast(Any, None),
        )


def test_uk_source_state_legacy_tuple_preserves_cli_wire_values() -> None:
    assert uk_source_state_wire_tuple(None) == ("absent", 0)
    assert uk_source_state_wire_tuple(b"") == ("too_small", 0)
    assert uk_source_state_wire_tuple(b"HTTP 300 Multiple Choices") == (
        "multiple_choices",
        25,
    )
    assert uk_source_state_wire_tuple(b"x" * 100) == ("available", 100)


def test_uk_statute_xml_content_classifies_multiple_choices_html() -> None:
    blob = b"""<div xmlns="http://www.w3.org/1999/xhtml" id="layout2">
  <div id="title"><h1 id="pageTitle">Multiple Choices</h1></div>
  <div id="content">
    <p>The link that you've followed could mean either of the following:</p>
    <ul>
      <li><a href="/ukpga/Eliz2/3-4/18/enacted">Army Act 1955 (repealed)</a></li>
      <li><a href="/ukpga/Eliz2/4-5/18/enacted">Aliens' Employment Act 1955</a></li>
    </ul>
  </div>
</div>"""

    state = classify_uk_statute_xml_content(blob)

    assert state.xml_content_status is UKStatuteXmlContentStatus.MULTIPLE_CHOICES
    assert state.usable_as_replay_base is False
    assert state.to_dict()["multiple_choice_candidates"] == [
        {
            "href": "/ukpga/Eliz2/3-4/18/enacted",
            "title": "Army Act 1955 (repealed)",
        },
        {
            "href": "/ukpga/Eliz2/4-5/18/enacted",
            "title": "Aliens' Employment Act 1955",
        },
    ]


def test_uk_statute_xml_content_classifies_multiple_choices_any_variant() -> None:
    blob = b"""<html><body>
    <h1>Multiple Choices</h1>
    <p>The link that you've followed could mean any of the following:</p>
    <a href="/ukpga/Geo5/12-13/3">Consolidated Fund (No. 2) Act 1922</a>
    <a href="/ukpga/Geo5/13/3">Appropriation Act 1922</a>
    <a href="/ukpga/Geo5Sess2/13/3">Appropriation (Session 2) Act 1922</a>
    </body></html>"""

    state = classify_uk_statute_xml_content(blob)

    assert state.xml_content_status is UKStatuteXmlContentStatus.MULTIPLE_CHOICES
    assert uk_multiple_choice_candidate_data_urls(blob) == (
        "https://www.legislation.gov.uk/ukpga/Geo5/12-13/3/data.xml",
        "https://www.legislation.gov.uk/ukpga/Geo5/12-13/3/enacted/data.xml",
        "https://www.legislation.gov.uk/ukpga/Geo5/13/3/data.xml",
        "https://www.legislation.gov.uk/ukpga/Geo5/13/3/enacted/data.xml",
        "https://www.legislation.gov.uk/ukpga/Geo5Sess2/13/3/data.xml",
        "https://www.legislation.gov.uk/ukpga/Geo5Sess2/13/3/enacted/data.xml",
    )


def test_uk_source_blob_classifies_multiple_choices_after_long_html_head() -> None:
    blob = (
        b"<!DOCTYPE html><html><head>"
        + (b"<meta name='x' content='y'/>" * 400)
        + b"</head><body><h1>Multiple Choices</h1>"
        + b"<p>The link that you've followed could mean either of the following:</p>"
        + b"<a href='/ukpga/Eliz2/3-4/18/enacted'>Army Act 1955</a>"
        + b"</body></html>"
    )

    assert classify_uk_source_blob(blob).source_state_status is UKSourceStatus.MULTIPLE_CHOICES


def test_uk_multiple_choice_candidate_data_urls_filters_non_candidate_links() -> None:
    blob = b"""<div id="content">
    <h1>Multiple Choices</h1>
    <p>The link that you've followed could mean either of the following:</p>
    <a href="/search">Advanced Search</a>
    <a href="/ukpga/2025-03-20T17:32:43Z/1851-08-01T00:00:00Z">Bad timestamp link</a>
    <a href="/ukpga/Eliz2/3-4/18/enacted">Army Act 1955 (repealed)</a>
    <a href="https://www.legislation.gov.uk/ukpga/Eliz2/4-5/18/enacted">Aliens</a>
    </div>"""

    assert uk_multiple_choice_candidate_data_urls(blob) == (
        "https://www.legislation.gov.uk/ukpga/Eliz2/3-4/18/enacted/data.xml",
        "https://www.legislation.gov.uk/ukpga/Eliz2/3-4/18/data.xml",
        "https://www.legislation.gov.uk/ukpga/Eliz2/4-5/18/enacted/data.xml",
        "https://www.legislation.gov.uk/ukpga/Eliz2/4-5/18/data.xml",
    )


def test_uk_statute_xml_content_classifies_metadata_only_enacted_envelope() -> None:
    blob = b"""<?xml version="1.0"?>
<Legislation xmlns="http://www.legislation.gov.uk/namespaces/legislation"
    NumberOfProvisions="0">
  <ukm:Metadata xmlns:ukm="http://www.legislation.gov.uk/namespaces/metadata"/>
</Legislation>"""

    state = classify_uk_statute_xml_content(blob)

    assert state.xml_content_status is UKStatuteXmlContentStatus.METADATA_ONLY
    assert state.number_of_provisions == "0"
    assert state.has_body is False
    assert state.has_schedules is False
    assert state.usable_as_replay_base is False
    assert state.to_dict()["xml_content_status"] == "metadata_only"


def test_source_manifestation_assessment_is_complete_and_non_authoritative() -> None:
    blob = b"""<?xml version="1.0"?>
<Legislation xmlns="http://www.legislation.gov.uk/namespaces/legislation"
    NumberOfProvisions="0">
  <ukm:Metadata xmlns:ukm="http://www.legislation.gov.uk/namespaces/metadata"/>
</Legislation>"""

    assessment = assess_uk_source_manifestation(
        work_id="ukpga/1907/51",
        requested_manifestation="enacted",
        source_locator="https://example.test/1907/51/enacted/data.xml",
        blob=blob,
        retrieved_at="2026-08-11T00:00:00Z",
    )

    assert assessment.source_quality_tier is UKSourceQualityTier.METADATA_ONLY
    assert assessment.legal_tree_status is UKStatuteLegalTreeStatus.METADATA_ONLY
    assert assessment.replay_base_admissible is False
    assert assessment.body_sha256
    assert assessment.schema_identity.endswith("#Legislation")
    assert assessment.root_counts == UKSourceRootCounts()
    assert assessment.findings[0].blocking is True
    assert assessment.replay_base_block_reason(require_nonempty=True) == (
        "enacted_base_not_replayable:metadata_only"
    )
    assert assessment.replay_base_block_reason(require_nonempty=False) == (
        "oracle_manifestation_not_legal_tree:metadata_only"
    )
    assert assessment.to_dict()["source_locator"].endswith("data.xml")


def test_source_manifestation_assessment_rejects_untyped_findings() -> None:
    assessment = assess_uk_source_manifestation(
        work_id="ukpga/1907/51",
        requested_manifestation="enacted",
        source_locator="https://example.test/1907/51/enacted/data.xml",
        blob=b"<Legislation xmlns='http://www.legislation.gov.uk/namespaces/legislation'><Body><P1 id='section-1'/></Body></Legislation>",
    )
    with pytest.raises(TypeError, match="findings must be typed tuple"):
        from lawvm.uk_legislation.source_state import UKSourceManifestationFinding

        replace(
            assessment,
            findings=cast(Any, [UKSourceManifestationFinding(rule_id="finding", blocking=False)]),
        )


def test_source_manifestation_assessment_preserves_typed_empty_state() -> None:
    blob = b"""<?xml version="1.0"?>
<Legislation xmlns="http://www.legislation.gov.uk/namespaces/legislation"
    RestrictStartDate="2017-12-01">
  <Body Status="Repealed"><P1 id="section-1" Status="Repealed"/></Body>
</Legislation>"""

    assessment = assess_uk_source_manifestation(
        work_id="ukpga/1985/66",
        requested_manifestation="latest_revised",
        source_locator="https://example.test/1985/66/data.xml",
        blob=blob,
    )

    assert assessment.source_quality_tier is UKSourceQualityTier.STRUCTURED_XML
    assert (
        assessment.legal_tree_status
        is UKStatuteLegalTreeStatus.PARSED_EMPTY_TYPED_LEGAL_STATE
    )
    assert assessment.replay_base_admissible is False
    assert assessment.findings[0].rule_id.endswith("typed_empty_legal_state")


def test_source_manifestation_assessment_types_malformed_xml() -> None:
    assessment = assess_uk_source_manifestation(
        work_id="ukpga/1907/51",
        requested_manifestation="enacted",
        source_locator="https://example.test/malformed.xml",
        blob=b"<Legislation>" + b"x" * 100,
    )

    assert assessment.source_quality_tier is UKSourceQualityTier.MALFORMED
    assert assessment.legal_tree_status is UKStatuteLegalTreeStatus.MALFORMED
    assert assessment.replay_base_admissible is False
    assert assessment.findings[0].blocking is True


def test_source_manifestation_rejects_locator_for_wrong_requested_manifestation() -> None:
    body = b"""<?xml version=\"1.0\"?>
<Legislation xmlns=\"http://www.legislation.gov.uk/namespaces/legislation\"
    NumberOfProvisions=\"1\">
  <Body><P1 id=\"section-1\"><Pnumber>1</Pnumber><P1para>Text.</P1para></P1></Body>
</Legislation>"""

    latest_at_enacted_path = assess_uk_source_manifestation(
        work_id="ukpga/test",
        requested_manifestation="latest_revised",
        source_locator="https://example.test/ukpga/test/enacted/data.xml",
        blob=body,
    )
    assert (
        latest_at_enacted_path.legal_tree_status
        is UKStatuteLegalTreeStatus.WRONG_MANIFESTATION
    )
    assert latest_at_enacted_path.source_quality_tier is UKSourceQualityTier.WRONG_MANIFESTATION
    assert latest_at_enacted_path.replay_base_admissible is False
    assert latest_at_enacted_path.findings[0].rule_id == (
        "uk_source_manifestation.wrong_manifestation"
    )
    assert latest_at_enacted_path.replay_base_block_reason(require_nonempty=False) == (
        "oracle_manifestation_not_legal_tree:wrong_manifestation"
    )

    pit_at_latest_path = assess_uk_source_manifestation(
        work_id="ukpga/test",
        requested_manifestation="point_in_time:2009-12-02",
        source_locator="https://example.test/ukpga/test/data.xml",
        blob=body,
    )
    assert pit_at_latest_path.legal_tree_status is UKStatuteLegalTreeStatus.WRONG_MANIFESTATION


def test_source_manifestation_accepts_matching_enacted_latest_and_pit_paths() -> None:
    body = b"""<?xml version=\"1.0\"?>
<Legislation xmlns=\"http://www.legislation.gov.uk/namespaces/legislation\"
    NumberOfProvisions=\"1\">
  <Body><P1 id=\"section-1\"><Pnumber>1</Pnumber><P1para>Text.</P1para></P1></Body>
</Legislation>"""

    for requested, locator in (
        ("enacted", "https://example.test/ukpga/test/enacted/data.xml"),
        ("latest_revised", "https://example.test/ukpga/test/data.xml"),
        (
            "point_in_time:2009-12-02",
            "https://example.test/ukpga/test/2009-12-02/data.xml",
        ),
    ):
        assessment = assess_uk_source_manifestation(
            work_id="ukpga/test",
            requested_manifestation=requested,
            source_locator=locator,
            blob=body,
        )
        assert assessment.legal_tree_status is UKStatuteLegalTreeStatus.PARSED_NONEMPTY
        assert assessment.source_quality_tier is UKSourceQualityTier.STRUCTURED_XML
        assert assessment.replay_base_admissible is True


_DB_PATH = _UK_ARCHIVE


def test_real_archive_source_manifestation_canaries() -> None:
    """The archived PDF-only Acts are typed metadata frontiers in production."""

    if not _DB_PATH.exists():
        import pytest

        pytest.skip("UK farchive is not available")
    from farchive import Farchive

    from lawvm.uk_legislation.source_state import UKSourceQualityTier

    with Farchive(str(_DB_PATH), readonly=True) as archive:
        for statute_id in ("ukpga/1907/51", "ukpga/1972/70", "ukpga/1984/27"):
            locator = f"https://www.legislation.gov.uk/{statute_id}/enacted/data.xml"
            blob = archive.get(locator)
            assessment = assess_uk_source_manifestation(
                work_id=statute_id,
                requested_manifestation="enacted",
                source_locator=locator,
                blob=blob,
            )
            assert assessment.source_quality_tier is UKSourceQualityTier.METADATA_ONLY
            assert assessment.replay_base_admissible is False

        modern_id = "ukpga/1985/66"
        locator = f"https://www.legislation.gov.uk/{modern_id}/enacted/data.xml"
        assessment = assess_uk_source_manifestation(
            work_id=modern_id,
            requested_manifestation="enacted",
            source_locator=locator,
            blob=archive.get(locator),
        )
        assert assessment.source_quality_tier is UKSourceQualityTier.STRUCTURED_XML
        assert assessment.replay_base_admissible is True
        assert assessment.root_counts.structural > 0


def test_uk_enacted_blob_replay_base_usability_rejects_metadata_only() -> None:
    metadata_only = b"""<?xml version="1.0"?>
<Legislation xmlns="http://www.legislation.gov.uk/namespaces/legislation"
    NumberOfProvisions="0">
  <ukm:Metadata xmlns:ukm="http://www.legislation.gov.uk/namespaces/metadata"/>
</Legislation>"""

    usable, status = uk_enacted_blob_replay_base_usability(metadata_only)

    # A metadata-only enacted envelope is well over the size floor (so the
    # size/multiple-choices wire gate calls it "available") but must NOT be used
    # as a replay base: it parses into an empty IR tree that manufactures
    # spurious self-consistency findings.
    assert uk_source_state_wire_tuple(metadata_only)[0] == "available"
    assert usable is False
    assert status == "metadata_only"


def test_uk_root_metadata_only_stub_detected() -> None:
    # A PDF-only affecting act's /data.xml is a NumberOfProvisions="0" metadata
    # envelope: well over the size floor (so the wire gate calls it "available")
    # but structure-aware detection on the parsed root must flag it as a
    # metadata-only stub so the missing-payload lowering gate can TYPE the gap.
    stub = b"""<?xml version="1.0"?>
<Legislation xmlns="http://www.legislation.gov.uk/namespaces/legislation"
    NumberOfProvisions="0">
  <ukm:Metadata xmlns:ukm="http://www.legislation.gov.uk/namespaces/metadata"/>
</Legislation>"""
    assert uk_source_state_wire_tuple(stub)[0] == "available"
    assert uk_root_is_metadata_only_stub(parse_corpus_xml(stub)) is True


def test_uk_root_metadata_only_stub_false_for_body() -> None:
    with_body = b"""<?xml version="1.0"?>
<Legislation xmlns="http://www.legislation.gov.uk/namespaces/legislation"
    NumberOfProvisions="1">
  <Body><P1 id="section-1"><Pnumber>1</Pnumber><P1para>Text.</P1para></P1></Body>
</Legislation>"""
    # A real body is not a stub; absent/too-small carry their own upstream typing.
    assert uk_root_is_metadata_only_stub(parse_corpus_xml(with_body)) is False


def test_uk_enacted_blob_replay_base_usability_accepts_body() -> None:
    with_body = b"""<?xml version="1.0"?>
<Legislation xmlns="http://www.legislation.gov.uk/namespaces/legislation"
    NumberOfProvisions="1">
  <Body><P1 id="section-1"><Pnumber>1</Pnumber><P1para>Text.</P1para></P1></Body>
</Legislation>"""

    usable, status = uk_enacted_blob_replay_base_usability(with_body)

    assert usable is True
    assert status == "available"


def test_uk_statute_xml_content_available_when_body_present() -> None:
    blob = b"""<?xml version="1.0"?>
<Legislation xmlns="http://www.legislation.gov.uk/namespaces/legislation"
    NumberOfProvisions="1">
  <Body><P1 id="section-1"><Pnumber>1</Pnumber><P1para>Text.</P1para></P1></Body>
</Legislation>"""

    state = classify_uk_statute_xml_content(blob)

    assert state.xml_content_status is UKStatuteXmlContentStatus.AVAILABLE
    assert state.number_of_provisions == "1"
    assert state.has_body is True
    assert state.usable_as_replay_base is True
    assert state.legal_tree_status is UKStatuteLegalTreeStatus.PARSED_NONEMPTY
    assert state.structural_node_count == 1
    assert state.live_structural_node_count == 1


def test_uk_statute_xml_content_distinguishes_typed_empty_current_state() -> None:
    """A repealed current manifestation is not a parser-empty base."""

    blob = b"""<?xml version="1.0"?>
<Legislation xmlns="http://www.legislation.gov.uk/namespaces/legislation"
    RestrictStartDate="2017-12-01">
  <Body Status="Repealed" Match="false">
    <P1 id="section-1" Status="Repealed"><Pnumber>1</Pnumber><P1para>Old text.</P1para></P1>
  </Body>
  <Schedules Status="Repealed" Match="false">
    <Schedule id="schedule-1" Status="Repealed" />
  </Schedules>
</Legislation>"""

    state = classify_uk_statute_xml_content(blob)

    assert state.xml_content_status is UKStatuteXmlContentStatus.AVAILABLE
    assert state.legal_tree_status is UKStatuteLegalTreeStatus.PARSED_EMPTY_TYPED_LEGAL_STATE
    assert state.structural_node_count == 2
    assert state.live_structural_node_count == 0
    assert state.usable_as_replay_base is False


def test_uk_statute_xml_content_does_not_call_unmarked_empty_tree_typed() -> None:
    blob = b"""<?xml version="1.0"?>
<Legislation xmlns="http://www.legislation.gov.uk/namespaces/legislation">
  <Body><P1><Pnumber>1</Pnumber></P1></Body>
</Legislation>"""

    state = classify_uk_statute_xml_content(blob)

    assert state.legal_tree_status is UKStatuteLegalTreeStatus.SCHEMA_UNSUPPORTED
    assert state.usable_as_replay_base is False


def test_uk_statute_xml_content_marks_schedule_without_body() -> None:
    blob = b"""<?xml version="1.0"?>
<Legislation xmlns="http://www.legislation.gov.uk/namespaces/legislation"
    NumberOfProvisions="0">
  <Schedules><Schedule id="schedule-1" /></Schedules>
</Legislation>"""

    state = classify_uk_statute_xml_content(blob)

    assert state.xml_content_status is UKStatuteXmlContentStatus.AVAILABLE
    assert state.has_body is False
    assert state.has_schedules is True
    assert state.usable_as_replay_base is True


def test_uk_statute_xml_content_ignores_comments_when_scanning_shape() -> None:
    blob = b"""<?xml version="1.0"?>
<Legislation xmlns="http://www.legislation.gov.uk/namespaces/legislation"
    NumberOfProvisions="1">
  <!-- publisher comment -->
  <Body><P1 id="section-1"><Pnumber>1</Pnumber><P1para>Text.</P1para></P1></Body>
</Legislation>"""

    state = classify_uk_statute_xml_content(blob)

    assert state.xml_content_status is UKStatuteXmlContentStatus.AVAILABLE
    assert state.has_body is True


def test_uk_statute_xml_content_records_parse_error() -> None:
    state = classify_uk_statute_xml_content(b"<Legislation>" + b"x" * 100)

    assert state.xml_content_status is UKStatuteXmlContentStatus.PARSE_ERROR
    assert state.usable_as_replay_base is False
    assert state.parse_error


def test_uk_statute_xml_acquisition_gate_distinguishes_transport_shapes() -> None:
    malformed = classify_uk_statute_xml_acquisition(b"<Legislation>" + b"x" * 100)
    assert malformed.acquisition_status is UKStatuteXmlAcquisitionStatus.XML_PARSE_ERROR
    assert malformed.error_code == "xml_parse_error"
    assert malformed.available is False
    assert malformed.parse_error

    html = classify_uk_statute_xml_acquisition(
        b"<html><body>temporary error</body></html>" + b"x" * 100
    )
    assert html.acquisition_status is UKStatuteXmlAcquisitionStatus.NON_XML
    assert html.error_code == "non_xml"
    assert html.available is False


def test_uk_statute_xml_acquisition_gate_accepts_metadata_only_source() -> None:
    metadata_only = (
        b"<?xml version=\"1.0\"?>\n"
        b"<Legislation NumberOfProvisions=\"0\"><Metadata>"
        + (b"x" * 100)
        + b"</Metadata></Legislation>"
    )

    state = classify_uk_statute_xml_acquisition(metadata_only)

    assert state.acquisition_status is UKStatuteXmlAcquisitionStatus.AVAILABLE
    assert state.content_status is UKStatuteXmlContentStatus.METADATA_ONLY
    assert state.error_code is None


def test_affecting_act_xml_too_small_rejection_is_typed_source_diagnostic() -> None:
    rejection = uk_affecting_act_xml_too_small_rejection(
        effect_id="eff-1",
        affecting_act_id="ukpga/2025/1",
        locator="https://www.legislation.gov.uk/ukpga/2025/1/data.xml",
        source_size=8,
    )

    assert rejection["rule_id"] == "uk_affecting_act_xml_too_small_rejected"
    assert rejection["family"] == "source_pathology"
    assert rejection["phase"] == "acquisition"
    assert rejection["source_size"] == 8
    assert rejection["blocking"] is True
    assert rejection["strict_disposition"] == "block"
    assert is_uk_affecting_act_xml_source_observation(rejection) is True
    assert is_uk_affecting_act_xml_source_diagnostic(rejection) is True


def test_affecting_act_xml_source_observation_includes_nonblocking_records() -> None:
    observation = {
        "rule_id": "uk_affecting_act_xml_cached_recorded",
        "phase": "acquisition",
        "blocking": False,
        "strict_disposition": "record",
    }

    assert is_uk_affecting_act_xml_source_observation(observation) is True
    assert is_uk_affecting_act_xml_source_diagnostic(observation) is True


def test_block_amendment_payload_descendant_rejection_is_typed_source_diagnostic() -> None:
    rejection = uk_affecting_act_block_amendment_payload_descendant_ref_rejection(
        effect_id="eff-1",
        affecting_act_id="ukpga/2022/32",
        affecting_provisions="s. 175(2)(b)",
        locator="https://www.legislation.gov.uk/ukpga/2022/32/data.xml",
        authority_layer="AFFECTING_ACT_TEXT",
        extracted_tag="P3",
        extracted_label="b",
        extracted_text_preview="b require the offender to do anything described in the order.",
        amendment_container_tag="BlockAmendment",
        source_instruction_ancestor_tag="P3",
        source_instruction_ancestor_id="section-175-2-a",
        source_instruction_ancestor_label="a",
        source_instruction_ancestor_text_preview="a for subsection (1) substitute...",
    )

    assert rejection["rule_id"] == "uk_affecting_act_block_amendment_payload_descendant_ref_rejected"
    assert rejection["family"] == "source_pathology"
    assert rejection["phase"] == "extraction"
    assert rejection["source_instruction_ancestor_tag"] == "P3"
    assert rejection["source_instruction_ancestor_id"] == "section-175-2-a"
    assert rejection["source_instruction_ancestor_label"] == "a"
    assert rejection["blocking"] is True
    assert rejection["strict_disposition"] == "block"
    assert is_uk_affecting_act_xml_source_observation(rejection) is True
    assert is_uk_affecting_act_xml_source_diagnostic(rejection) is True


def test_article_schedule_payload_source_observation_is_typed_source_diagnostic() -> None:
    typed_selection = uk_affecting_act_article_schedule_payload_source_extracted(
        effect_id="eff-1",
        affecting_act_id="uksi/2003/3076",
        affecting_provisions="art. 2 Sch.",
        locator="https://www.legislation.gov.uk/uksi/2003/3076/data.xml",
        authority_layer="AFFECTING_ACT_TEXT",
        article_ref="art. 2",
        article_element_id="article-2",
        schedule_element_id="schedule",
        article_text_preview="For Part 1 of Schedule 3A, substitute the text set out in the Schedule.",
    )
    assert type(typed_selection) is SourceLaneSelectionEvidence
    observation = typed_selection.to_diagnostic_detail()

    assert observation["rule_id"] == "uk_affecting_act_article_schedule_payload_source_extracted"
    assert observation["family"] == "source_lane_selection"
    assert observation["phase"] == "extraction"
    assert observation["blocking"] is False
    assert observation["strict_disposition"] == "record"
    assert observation["selected_source_lane"] == "attached_schedule_payload"
    assert observation["selected_source_locator"] == (
        "https://www.legislation.gov.uk/uksi/2003/3076/data.xml#schedule"
    )
    assert observation["source_lane_attempts"] == (
        {
            "lane": "article_source_context",
            "lane_attempt_status": "context_selected_not_payload",
            "locator": "https://www.legislation.gov.uk/uksi/2003/3076/data.xml#article-2",
            "article_ref": "art. 2",
            "article_text_preview": "For Part 1 of Schedule 3A, substitute the text set out in the Schedule.",
        },
        {
            "lane": "attached_schedule_payload",
            "lane_attempt_status": "selected",
            "locator": "https://www.legislation.gov.uk/uksi/2003/3076/data.xml#schedule",
            "schedule_element_id": "schedule",
        },
    )
    assert is_uk_affecting_act_xml_source_observation(observation) is True
    assert is_uk_affecting_act_xml_source_diagnostic(observation) is True


def test_single_unnumbered_schedule_context_observation_is_typed_source_diagnostic() -> None:
    typed_coverage = _uk_affecting_source_recovered_target_resolution(
        rule_id="uk_affecting_act_single_unnumbered_schedule_context_ignored",
        reason=(
            "UK effects metadata named Schedule 1 while the affecting-source XML "
            "exposes a single unnumbered Schedule context."
        ),
        source_target="Sch. 1 para. 8",
        selected_target="Sch. para. 8",
        detail={
            "requested_schedule_label": "1",
            "schedule_element_id": "schedule",
            "source_instruction_id": "schedule-paragraph-8",
            "extracted_element_id": "",
            "authority_layer": "AFFECTING_ACT_TEXT",
            "jurisdiction_status": "single_unnumbered_schedule_context_ignored",
        },
    )
    assert type(typed_coverage) is TargetResolutionCoverage

    observation = uk_affecting_act_single_unnumbered_schedule_context_ignored(
        effect_id="eff-1",
        affecting_act_id="ssi/2006/536",
        affecting_provisions="Sch. 1 para. 8",
        locator="https://www.legislation.gov.uk/ssi/2006/536/data.xml",
        authority_layer="AFFECTING_ACT_TEXT",
        requested_schedule_label="1",
        normalized_affecting_provisions="Sch. para. 8",
        schedule_element_id="schedule",
        source_instruction_id="schedule-paragraph-8",
        extracted_element_id="",
    )

    assert observation["rule_id"] == "uk_affecting_act_single_unnumbered_schedule_context_ignored"
    assert observation["family"] == "target_resolution_recovery"
    assert observation["phase"] == "extraction"
    assert observation["blocking"] is False
    assert observation["strict_disposition"] == "record"
    assert observation["requested_schedule_label"] == "1"
    assert observation["normalized_affecting_provisions"] == "Sch. para. 8"
    assert observation["source_instruction_id"] == "schedule-paragraph-8"
    target_resolution = observation["target_resolution"]
    assert target_resolution == typed_coverage.to_diagnostic_detail()
    assert target_resolution["target_resolution_status"] == "recovered"
    assert target_resolution["source_target"] == "Sch. 1 para. 8"
    assert target_resolution["selected_target"] == "Sch. para. 8"
    assert target_resolution["scope_confidence"] == "explicit_source_with_context"
    assert is_uk_affecting_act_xml_source_observation(observation) is True
    assert is_uk_affecting_act_xml_source_diagnostic(observation) is True


def test_single_amendment_child_source_selection_uses_shared_source_lane_evidence() -> None:
    typed_selection = uk_affecting_act_single_amendment_child_source_selected(
        effect_id="eff-1",
        affecting_act_id="uksi/2003/3076",
        affecting_provisions="art. 2",
        locator="https://www.legislation.gov.uk/uksi/2003/3076/enacted/data.xml",
        authority_layer="AFFECTING_ACT_ENACTED_TEXT",
        source_container_id="article-2",
        selected_child_id="article-2-2",
        selected_child_label="2",
        selected_child_text_preview="except in Scotland",
    )
    assert type(typed_selection) is SourceLaneSelectionEvidence
    observation = typed_selection.to_diagnostic_detail()

    assert observation["rule_id"] == "uk_affecting_act_single_amendment_child_source_selected"
    assert observation["selected_source_lane"] == "single_amendment_child_payload"
    assert observation["selected_source_locator"] == (
        "https://www.legislation.gov.uk/uksi/2003/3076/enacted/data.xml#article-2-2"
    )
    assert [attempt["lane_attempt_status"] for attempt in observation["source_lane_attempts"]] == [
        "context_selected_not_payload",
        "selected",
    ]
    assert observation["source_container_id"] == "article-2"
    assert observation["selected_child_id"] == "article-2-2"


def test_enacted_schedule_table_row_source_selection_uses_shared_source_lane_evidence() -> None:
    typed_selection = uk_affecting_act_enacted_schedule_table_row_source_extracted(
        effect_id="eff-1",
        affecting_act_id="asp/2004/3",
        affected_provisions="sch. 1 para. 32B",
        affecting_provisions="Sch. 1",
        locator="https://www.legislation.gov.uk/asp/2004/3/enacted/data.xml",
        authority_layer="AFFECTING_ACT_ENACTED_TEXT",
        schedule_label="1",
        part_label="4",
        target_label="32b",
        source_row_text="32B NHS Health Scotland",
    )
    assert type(typed_selection) is SourceLaneSelectionEvidence
    observation = typed_selection.to_diagnostic_detail()

    assert observation["rule_id"] == "uk_affecting_act_enacted_schedule_table_row_source_extracted"
    assert observation["selected_source_lane"] == "enacted_schedule_table_row_payload"
    assert observation["source_lane_attempts"][0]["lane_attempt_status"] == "selected"
    assert observation["source_lane_attempts"][0]["target_label"] == "32b"
    assert observation["part_label"] == "4"
    assert observation["source_row_text"] == "32B NHS Health Scotland"


def test_compound_payload_only_source_selection_uses_shared_source_lane_evidence() -> None:
    typed_selection = uk_affecting_act_compound_payload_only_block_amendment_selected(
        effect_id="eff-1",
        affecting_act_id="ukpga/2023/1",
        affecting_provisions="Sch. 2 Pt. 1 para. 1(2)(a)",
        locator="https://www.legislation.gov.uk/ukpga/2023/1/data.xml",
        authority_layer="AFFECTING_ACT_TEXT",
        source_row_tag="P3",
        source_row_id="schedule-2-paragraph-1-2-a",
        source_row_label="a",
        payload_container_tag="BlockAmendment",
        payload_text_preview="the 1996 Act means...",
    )
    assert type(typed_selection) is SourceLaneSelectionEvidence
    observation = typed_selection.to_diagnostic_detail()

    assert observation["rule_id"] == "uk_affecting_act_compound_payload_only_block_amendment_selected"
    assert observation["selected_source_lane"] == "block_amendment_payload_container"
    assert [attempt["lane"] for attempt in observation["source_lane_attempts"]] == [
        "numbered_source_row_context",
        "block_amendment_payload_container",
    ]
    assert observation["payload_container_tag"] == "BlockAmendment"
    assert observation["source_row_id"] == "schedule-2-paragraph-1-2-a"


def test_current_shell_enacted_source_selection_uses_shared_source_lane_evidence() -> None:
    typed_selection = uk_affecting_act_current_shell_enacted_source_selected(
        effect_id="eff-1",
        affecting_act_id="ukpga/2022/32",
        affecting_provisions="s. 175(2)(b)",
        current_locator="current.xml",
        enacted_locator="enacted.xml",
        current_source_size=123,
        enacted_source_size=456,
        current_text_preview="...",
        enacted_text_preview="substantive amendment text",
    )
    assert type(typed_selection) is SourceLaneSelectionEvidence
    observation = typed_selection.to_diagnostic_detail()

    assert observation["rule_id"] == "uk_affecting_act_current_shell_enacted_source_selected"
    assert observation["family"] == "source_lane_selection"
    assert observation["selected_source_lane"] == "enacted_xml"
    assert observation["selected_source_locator"] == "enacted.xml"
    assert observation["source_lane_attempts"] == (
        {
            "lane": "current_xml",
            "lane_attempt_status": "rejected_non_substantive_shell",
            "locator": "current.xml",
            "source_size": 123,
            "text_preview": "...",
        },
        {
            "lane": "enacted_xml",
            "lane_attempt_status": "selected",
            "locator": "enacted.xml",
            "source_size": 456,
            "text_preview": "substantive amendment text",
        },
    )
    assert observation["current_locator"] == "current.xml"
    assert observation["enacted_locator"] == "enacted.xml"
    assert observation["blocking"] is False


def test_missing_current_enacted_source_selection_uses_shared_source_lane_evidence() -> None:
    typed_selection = uk_affecting_act_missing_current_enacted_source_selected(
        effect_id="eff-1",
        affecting_act_id="ukpga/2022/32",
        affecting_provisions="s. 175(2)(b)",
        current_locator="current.xml",
        enacted_locator="enacted.xml",
        current_source_size=0,
        enacted_source_size=456,
        enacted_text_preview="substantive amendment text",
    )
    assert type(typed_selection) is SourceLaneSelectionEvidence
    observation = typed_selection.to_diagnostic_detail()

    assert observation["rule_id"] == "uk_affecting_act_missing_current_enacted_source_selected"
    assert observation["family"] == "source_lane_selection"
    assert observation["selected_source_lane"] == "enacted_xml"
    assert observation["source_lane_attempts"][0]["lane_attempt_status"] == "missing_same_provision_source"
    assert observation["source_lane_attempts"][1]["lane_attempt_status"] == "selected"
    assert observation["blocking"] is False
