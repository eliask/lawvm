from __future__ import annotations

from pathlib import Path

import pytest

from lawvm.poland.eli_api import (
    PLApiResourceKind,
    build_act_resource_requests,
    build_changes_request,
    build_publishers_request,
    discover_official_pdf_links,
    is_official_publication_pdf_link,
    parse_poland_changes_bytes,
    parse_poland_publisher_index_bytes,
    parse_poland_publication_index_bytes,
    plan_poland_changes_sync,
)
from lawvm.poland.identifiers import PLPublicationRef, PLSourceManifestationKind
from lawvm.poland.sources import parse_poland_act_metadata_bytes


_FIXTURE = Path("tests/fixtures/poland/eli_detail_2020_1280.json")


def test_poland_index_parser_accepts_documented_count_items_shape_and_volume() -> None:
    rows = parse_poland_publication_index_bytes(
        b'{"count":1,"items":[{"publisher":"MP","year":1946,"volume":49,'
        b'"pos":96,"ELI":"MP/1946/0490096","address":"WMP194600490096"}]}'
    )

    assert len(rows) == 1
    assert rows[0].publication.volume == 49
    assert rows[0].publication.identity_key == "MP/1946/96;volume=49;eli=MP/1946/0490096"
    assert rows[0].publication.is_volume_qualified is True


def test_poland_publisher_index_parser_pins_year_universe() -> None:
    rows = parse_poland_publisher_index_bytes(
        b'[{"code":"DU","name":"Dziennik Ustaw","actsCount":2463,"years":[2020,2021]}]'
    )

    assert rows[0].code == "DU"
    assert rows[0].years == (2020, 2021)
    assert build_publishers_request().locator == "https://api.sejm.gov.pl/eli/acts"


def test_poland_changes_lane_keeps_change_timestamp_and_bounds_page_size() -> None:
    rows = parse_poland_changes_bytes(
        b'{"count":1,"items":[{"publisher":"DU","year":2026,"volume":0,'
        b'"pos":719,"ELI":"DU/2026/719","changeDate":"2026-08-03T00:00:00"}]}'
    )

    assert rows[0].publication.canonical == "DU/2026/719"
    assert rows[0].change_date == "2026-08-03T00:00:00"
    request = build_changes_request(since="2026-08-01T00:00:00", limit=2, offset=4)
    assert request.kind is PLApiResourceKind.CHANGES_ACTS
    assert "limit=2&offset=4" in request.locator


def test_poland_changes_sync_plan_uses_explicit_overlap_and_pages() -> None:
    plan = plan_poland_changes_sync(
        since="2026-08-01T00:00:00Z",
        pages=2,
        limit=2,
        overlap_seconds=60,
    )

    assert plan.overlap_since == "2026-07-31T23:59:00Z"
    assert [request.locator.split("offset=")[1] for request in plan.pages] == ["0", "2"]
    assert plan.to_jsonable()["replay_authorized"] is False


def test_poland_publication_ref_normalizes_variant_locator_without_losing_identity() -> None:
    publication = PLPublicationRef.parse("https://eli.gov.pl/eli/DU/2020/1280/ogl/pol/html")

    assert publication.canonical == "DU/2020/1280"
    assert publication.identity_key == "DU/2020/1280;volume=none;eli=DU/2020/1280"


def test_poland_resource_plan_keeps_text_codes_and_source_roles_explicit() -> None:
    metadata = parse_poland_act_metadata_bytes(_FIXTURE.read_bytes())
    requests = build_act_resource_requests(metadata.publication_ref, metadata=metadata)

    assert any(request.kind is PLApiResourceKind.STRUCTURE_JSON for request in requests)
    assert any(request.kind is PLApiResourceKind.TEXT_HTML for request in requests)
    assert any(request.kind is PLApiResourceKind.TEXT_PDF for request in requests)
    text_files = [request for request in requests if request.kind is PLApiResourceKind.TEXT_FILE]
    assert {request.text_type_code for request in text_files} == {"H", "O", "I"}
    assert all(request.source_kind is PLSourceManifestationKind.ELI_TEXT_FILE for request in text_files)


def test_poland_official_page_archives_all_pdf_links_instead_of_choosing_one() -> None:
    links = discover_official_pdf_links(
        b"<a href='/one.pdf'>1</a><a href='/two.pdf?download=1'>2</a>",
        page_locator="https://dziennikustaw.gov.pl/DU/2020/1280",
    )

    assert links == (
        "https://dziennikustaw.gov.pl/one.pdf",
        "https://dziennikustaw.gov.pl/two.pdf?download=1",
    )
    publication = PLPublicationRef.from_components(publisher="DU", year=2020, position=1280)
    assert is_official_publication_pdf_link(publication, links[0]) is False
    assert is_official_publication_pdf_link(
        publication,
        "https://dziennikustaw.gov.pl/DU/2020/1280/D2020000128001.pdf",
    ) is True


def test_poland_index_parser_rejects_missing_items_shape() -> None:
    with pytest.raises(ValueError, match="POLAND.API.INDEX_ITEMS_REQUIRED"):
        parse_poland_publication_index_bytes(b'{"count":0}')
