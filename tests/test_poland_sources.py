from __future__ import annotations

import json
from pathlib import Path

import pytest

from lawvm.poland.sources import (
    PolandActId,
    PolandActLocator,
    PolandMetadataParseError,
    PolandRepresentation,
    PolandSourceRole,
    PolandTextVariant,
    parse_poland_act_metadata_bytes,
    source_role_for_variant,
)


_FIXTURE = Path("tests/fixtures/poland/eli_detail_2020_1280.json")


def test_poland_act_id_and_official_locators_keep_text_roles_explicit() -> None:
    act_id = PolandActId.parse("https://eli.gov.pl/eli/DU/2020/1280")
    locator = PolandActLocator(act_id)

    assert act_id.canonical == "DU/2020/1280"
    assert locator.api_metadata == "https://api.sejm.gov.pl/eli/acts/DU/2020/1280"
    assert locator.api_structure.endswith("/struct")
    assert locator.api_text(PolandRepresentation.HTML).endswith("/text.html")
    assert locator.eli_text(PolandTextVariant.PUBLISHED, PolandRepresentation.HTML).endswith(
        "/ogl/pol/html"
    )
    assert locator.eli_text(PolandTextVariant.CONSOLIDATED, PolandRepresentation.PDF).endswith(
        "/tj/pol/pdf"
    )
    assert locator.eli_text(PolandTextVariant.CODIFIED, PolandRepresentation.PDF).endswith(
        "/uj/pol/pdf"
    )
    assert source_role_for_variant(PolandTextVariant.PUBLISHED) is PolandSourceRole.PUBLISHED_TEXT
    assert source_role_for_variant(PolandTextVariant.CONSOLIDATED) is PolandSourceRole.CONSOLIDATED_TEXT
    assert source_role_for_variant(PolandTextVariant.CODIFIED) is PolandSourceRole.CODIFIED_TEXT


def test_poland_metadata_parser_preserves_references_and_text_manifest() -> None:
    metadata = parse_poland_act_metadata_bytes(_FIXTURE.read_bytes())

    assert metadata.act_id.canonical == "DU/2020/1280"
    assert metadata.address == "WDU20200001280"
    assert metadata.entry_into_force == "2020-07-22"
    assert metadata.expiration_date == "2023-09-05"
    assert {reference.target_id for reference in metadata.references} == {
        "DU/2000/718",
        "DU/2017/1591",
    }
    assert [text.kind for text in metadata.texts] == ["H", "O", "I"]
    assert metadata.source_witness(source_bytes=_FIXTURE.read_bytes()).metadata["replay_authorized"] is False
    assert metadata.to_jsonable()["schema"] == "lawvm.poland.source_metadata.v1"


def test_poland_metadata_parser_rejects_mismatched_identity() -> None:
    payload = json.loads(_FIXTURE.read_text(encoding="utf-8"))
    payload["ELI"] = "DU/2020/1281"

    with pytest.raises(PolandMetadataParseError, match="POLAND.METADATA_ID_MISMATCH"):
        parse_poland_act_metadata_bytes(json.dumps(payload, ensure_ascii=False).encode("utf-8"))


def test_poland_metadata_parser_rejects_duplicate_json_keys() -> None:
    raw = _FIXTURE.read_text(encoding="utf-8").replace(
        '"publisher": "DU",', '"publisher": "DU",\n  "publisher": "DU",', 1
    )

    with pytest.raises(PolandMetadataParseError, match="POLAND.METADATA_DUPLICATE_KEY"):
        parse_poland_act_metadata_bytes(raw.encode("utf-8"))


def test_poland_metadata_parser_rejects_invalid_date_with_source_witness() -> None:
    payload = json.loads(_FIXTURE.read_text(encoding="utf-8"))
    payload["entryIntoForce"] = "22.07.2020"

    with pytest.raises(PolandMetadataParseError) as error:
        parse_poland_act_metadata_bytes(json.dumps(payload, ensure_ascii=False).encode("utf-8"))

    assert error.value.rule_id == "POLAND.METADATA_DATE_FORMAT"
    assert error.value.path == "entryIntoForce"
    assert "22.07.2020" in error.value.snippet
