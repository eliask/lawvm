"""Production-path audit for Sweden's three second-frontend seams."""

from __future__ import annotations

from lawvm.substrate.canonical_json import JsonValue
from lawvm.substrate.roots import leaf_hash
from lawvm.substrate.source import Availability
from lawvm.substrate.source_account_checker import (
    SourceAccountExpectedEvent,
    SourceAccountExpectedUniverse,
)
from lawvm.sweden.fetch import SEOfficialArtifacts, SESourceBundle
from lawvm.sweden.grafter import parse_se_source_record, parse_se_statute
from lawvm.sweden.second_frontend_qualification import (
    SESecondFrontendQualificationArea,
    SESecondFrontendQualificationStatus,
    SESecondFrontendRequirementCode,
    qualify_se_second_frontend,
)
from lawvm.sweden.source_history_adapter import (
    SESourceHistoryInput,
    SESourceHistoryProjection,
    build_se_source_history,
    check_se_source_history_account,
    qualify_se_source_history,
)


def _bundle() -> SESourceBundle:
    payload: dict[str, JsonValue] = {
        "beteckning": "2025:399",
        "rubrik": "Förordning (2025:399) om riktålder",
        "ikraftDateTime": "2025-07-01T00:00:00",
        "forfattningstypNamn": "Förordning",
        "organisation": {"namn": "Socialdepartementet"},
        "fulltext": {
            "utfardadDateTime": "2025-05-22T00:00:00",
            "forfattningstext": "1 § Testbestämmelse.",
        },
        "publiceradDateTime": "2025-05-26T08:54:29.3888676",
        "andringsforfattningar": [],
    }
    return SESourceBundle(
        source_record=parse_se_source_record(payload),
        current_statute=parse_se_statute(payload),
        official_artifacts=SEOfficialArtifacts(
            sfs_id="2025:399",
            doc_url="https://svenskforfattningssamling.se/doc/2025399.html",
            doc_locator="se://sfs/2025:399/official.doc.html",
            pdf_url="https://svenskforfattningssamling.se/sites/default/files/sfs/2025-05/SFS2025-399.pdf",
            pdf_locator="se://sfs/2025:399/official.pdf",
            pdf_text_url="se://sfs/2025:399/official.pdf.txt",
            pdf_cleaned_text_url="se://sfs/2025:399/official.cleaned.txt",
        ),
    )


def _projection() -> SESourceHistoryProjection:
    source_input = SESourceHistoryInput(
        bundle=_bundle(),
        raw_witness_hash=leaf_hash("se-second-frontend-raw", {"version": "v1"}),
        semantic_text_hash=leaf_hash("se-second-frontend-text", {"version": "v1"}),
        structure_root=leaf_hash("se-second-frontend-structure", {"version": "v1"}),
        fetched_at="2026-01-01T00:00:00Z",
        locator="se://sfs/2025:399/official.pdf",
        availability=Availability.AVAILABLE_IN_EXTERNAL_ARCHIVE,
        source_anchor_hash=leaf_hash("se-second-frontend-anchor", {"version": "v1"}),
    )
    return build_se_source_history(source_input, corpus_version="se:sfs:2025:399")


def _expected(projection: SESourceHistoryProjection) -> SourceAccountExpectedUniverse:
    account = projection.account
    return SourceAccountExpectedUniverse(
        source_record_ids=tuple(item.source_record_id for item in account.records),
        manifestation_ids=tuple(item.manifestation_id for item in account.manifestations),
        coordinate_ids=tuple(item.coordinate_id for item in account.coordinates),
        revision_ids=tuple(item.revision_id for item in account.revisions),
        delta_account_ids=tuple(item.delta_account_id for item in account.delta_accounts),
        correction_event_ids=tuple(
            item.correction_event_id for item in account.corrections
        ),
        events=tuple(
            SourceAccountExpectedEvent(event.account_seq, event.event_id)
            for event in account.events
        ),
    )


def test_real_sweden_source_path_reports_exact_second_frontend_owner_blockers() -> None:
    projection = _projection()
    account_check = check_se_source_history_account(projection, _expected(projection))
    qualification = qualify_se_source_history(
        projection,
        _expected(projection),
    )
    assert account_check.valid
    assert qualification.qualified

    report = qualify_se_second_frontend(projection, qualification)

    assert report.status is SESecondFrontendQualificationStatus.BLOCKED_MISSING_OWNER
    assert not report.qualified
    assert report.source_facts.source_account_head_root == (
        projection.account.account_head.source_account_root
    )
    assert report.source_facts.source_account_check_status is account_check.status
    assert report.authorizes_mutation is False
    assert report.replay_authorized is False
    assert report.grants_execution_permit is False
    assert set(item.area for item in report.requirements) == {
        SESecondFrontendQualificationArea.FINITE_SELECTION,
        SESecondFrontendQualificationArea.CNF,
        SESecondFrontendQualificationArea.PUBLIC_CLAIMS,
    }
    assert {item.code for item in report.requirements} == set(
        SESecondFrontendRequirementCode
    )
    assert report.has_requirement(
        SESecondFrontendRequirementCode.CNF_SELECTED_STATE_IDENTITY_OWNER_MISSING
    )
    assert report.has_requirement(
        SESecondFrontendRequirementCode.FINITE_EXPECTED_UNIVERSE_ROOT_OWNER_MISSING
    )
    assert report.has_requirement(
        SESecondFrontendRequirementCode.PUBLIC_SCHEMA_DESCRIPTOR_OWNER_MISSING
    )
    canonical = report.to_canonical_dict()
    assert canonical["replay_authorized"] is False
    assert canonical["grants_execution_permit"] is False
    assert "forfattningstext" not in repr(canonical)
