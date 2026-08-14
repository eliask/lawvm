"""Tests for the official e-Gov law_data source lane."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from lawvm.japan import law_data as law_data_lane
from lawvm.japan.attachments import expected_attachment_members
from lawvm.japan.egov_api import JapanHttpResponse
from lawvm.japan.law_data import JapanLawDataOptions, acquire_japan_law_data
from lawvm.japan.models import (
    JPRevisionId,
    law_data_locator,
    law_data_url,
    parse_law_data,
)


def _payload(revision_id: str, attached_files_info: object) -> dict[str, object]:
    return {
        "law_info": {
            "law_id": revision_id.split("_", 1)[0],
            "law_num": "令和六年法律第一号",
            "promulgation_date": "2024-01-10",
        },
        "revision_info": {
            "law_revision_id": revision_id,
            "law_type": "Act",
            "law_title": "試験法",
            "amendment_law_id": revision_id.rsplit("_", 1)[1],
        },
        "attached_files_info": attached_files_info,
    }


def test_law_data_parser_retains_declared_attachment_members() -> None:
    revision = "401AC0000000001_20240110_000000000000000"
    raw = json.dumps(
        _payload(
            revision,
            {
                "attached_files": [
                    {
                        "law_revision_id": revision,
                        "src": "./pict/H06HO001-001.jpg",
                        "updated": "2024-01-10T00:00:00Z",
                    }
                ]
            },
        ),
        ensure_ascii=False,
    ).encode()
    parsed = parse_law_data(raw, endpoint="https://example.invalid/law_data")
    assert parsed.attached_files_info_present
    assert parsed.attached_files[0].member_name == "pict/H06HO001-001.jpg"
    assert parsed.revision.revision_id == JPRevisionId.parse(revision)


def test_law_data_attachment_declaration_precedes_xml_heuristic() -> None:
    revision = "401AC0000000001_20240110_000000000000000"
    raw = json.dumps(
        _payload(
            revision,
            {
                "attached_files": [
                    {
                        "law_revision_id": revision,
                        "src": "./pict/declared.pdf",
                    }
                ]
            },
        )
    ).encode()
    expectations = expected_attachment_members(
        b'<Law><Fig src="pict/old-observation.jpg"/></Law>',
        raw_law_data=raw,
    )
    assert [(item.name, item.source_tag) for item in expectations] == [
        ("pict/declared.pdf", "law_data.attached_files")
    ]


def test_law_data_null_attachment_info_allows_xml_compatibility_fallback() -> None:
    revision = "401AC0000000001_20240110_000000000000000"
    raw = json.dumps(_payload(revision, None)).encode()
    expectations = expected_attachment_members(
        b'<Law><Table src="pict/table.pdf"/></Law>',
        raw_law_data=raw,
    )
    assert expectations[0].name == "pict/table.pdf"
    assert expectations[0].source_tag == "table"


def test_law_data_urls_and_locators_use_encoded_identifier() -> None:
    revision = JPRevisionId.parse("401AC0000000001_20240110_000000000000000")
    assert law_data_url(revision.raw).endswith(f"/law_data/{revision.raw}")
    assert law_data_locator(revision).endswith(f"/{revision.raw}/data.json")


def test_law_data_acquisition_archives_envelope_and_expectation_index(
    monkeypatch, tmp_path: Path
) -> None:
    revision = JPRevisionId.parse("401AC0000000001_20240110_000000000000000")
    raw = json.dumps(
        _payload(
            revision.raw,
            {
                "attached_files": [
                    {"law_revision_id": revision.raw, "src": "./pict/a.pdf"}
                ]
            },
        )
    ).encode()

    class Archive:
        def __init__(self) -> None:
            self.items: dict[str, bytes] = {}
            self.metadata: dict[str, dict[str, object]] = {}

        def get(self, locator: str) -> bytes | None:
            return self.items.get(locator)

        def locators(self, pattern: str = "%") -> list[str]:
            return list(self.items)

        def store(
            self,
            locator: str,
            data: bytes,
            *,
            storage_class: str | None = None,
            metadata: dict[str, object] | None = None,
        ) -> str:
            self.items[locator] = data
            self.metadata[locator] = metadata or {}
            return "sha256:test"

        def close(self) -> None:
            return None

    archive = Archive()

    class FakeClient:
        base_url = "https://example.invalid/api/2"

        def __init__(self, **_kwargs: object) -> None:
            pass

        def fetch_law_data_response(self, identifier: str) -> JapanHttpResponse:
            return JapanHttpResponse(
                url=f"{self.base_url}/law_data/{identifier}",
                status_code=200,
                content_type="application/json",
                body=raw,
                body_digest="digest",
                body_preview=raw[:400].decode(),
            )

    monkeypatch.setattr(law_data_lane, "JapanApiClient", FakeClient)
    monkeypatch.setattr(
        law_data_lane,
        "_revision_candidates",
        lambda _destination, _max_revisions, **_kwargs: [revision],
    )
    monkeypatch.setattr(law_data_lane, "open_japan_farchive", lambda *args, **kwargs: archive)

    report = acquire_japan_law_data(
        JapanLawDataOptions(db_path=tmp_path / "japan.farchive", min_interval_seconds=0)
    )
    locator = law_data_locator(revision)
    assert report.fetched == 1
    assert report.failures == []
    assert locator in archive.items
    assert (
        "jp://acquisition/law-data/run/"
        + report.run_id
        + "/response/"
        + revision.raw
        + ".response.json"
    ) in archive.items
    index = json.loads(archive.items[f"{locator}.attachments.json"])
    assert index["attached_files"][0]["member_name"] == "pict/a.pdf"


def test_law_data_setup_failure_is_terminally_receipted(monkeypatch, tmp_path: Path) -> None:
    class Archive:
        def __init__(self) -> None:
            self.items: dict[str, bytes] = {}

        def get(self, locator: str) -> bytes | None:
            return self.items.get(locator)

        def locators(self, pattern: str = "%") -> list[str]:
            return list(self.items)

        def store(
            self,
            locator: str,
            data: bytes,
            *,
            storage_class: str | None = None,
            metadata: dict[str, object] | None = None,
        ) -> str:
            self.items[locator] = data
            return "sha256:test"

        def close(self) -> None:
            return None

    archive = Archive()

    def broken_candidates(*_args: object, **_kwargs: object) -> list[JPRevisionId]:
        raise RuntimeError("synthetic law-data setup failure")

    monkeypatch.setattr(law_data_lane, "_revision_candidates", broken_candidates)
    monkeypatch.setattr(
        law_data_lane, "open_japan_farchive", lambda *args, **kwargs: archive
    )
    with pytest.raises(RuntimeError, match="synthetic law-data setup failure"):
        acquire_japan_law_data(
            JapanLawDataOptions(
                db_path=tmp_path / "japan.farchive", min_interval_seconds=0
            )
        )

    reports = [
        json.loads(data)
        for locator, data in archive.items.items()
        if locator.startswith("jp://acquisition/law-data/run/")
        and locator.endswith(".json")
        and "/failure/" not in locator
        and not locator.endswith("retry_queue.json")
    ]
    assert reports and reports[-1]["ended_at"]
    assert reports[-1]["failures"][0]["rule_id"] == "japan_law_data_unhandled_exception"
