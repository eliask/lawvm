"""Catalog response and retry-queue receipt tests."""

from __future__ import annotations

import json
import fnmatch
from pathlib import Path

import pytest

import lawvm.japan.acquisition as acquisition
import lawvm.japan.cli as japan_cli

from lawvm.japan.acquisition import (
    JapanAcquisitionManifest,
    JapanAcquisitionOptions,
    JapanAcquisitionReport,
    _store_manifest,
    _store_report,
    _acquire_catalog,
    acquisition_manifest_locator,
    _retry_locators,
    _validate_retry_queue_manifest,
)
from lawvm.japan.egov_api import JapanHttpResponse
from lawvm.japan.models import catalog_page_locator, content_digest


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
        return content_digest(data)


def _catalog_response(status_code: int, body: bytes) -> JapanHttpResponse:
    return JapanHttpResponse(
        url="https://example.invalid/api/2/laws?offset=0&limit=1",
        status_code=status_code,
        content_type="application/json",
        body=body,
        body_digest="digest",
        body_preview=body[:400].decode("utf-8", errors="replace"),
        headers=(("x-test", "yes"),),
        elapsed_seconds=0.25,
        delay_seconds=0.5,
        incident_id="jp-incident:test",
    )


def test_acquisition_manifest_persists_typed_scope_before_fetch() -> None:
    options = JapanAcquisitionOptions(
        page_size=25,
        workers=2,
        current_only=True,
        max_laws=10,
        max_revisions=20,
        strict=True,
        min_interval_seconds=0,
        progress_every=5,
        history_circuit_breaker=3,
        retry_only=True,
    )
    manifest = JapanAcquisitionManifest.from_options(
        run_id="run-manifest",
        destination="data/japan.farchive",
        started_at="2026-08-12T05:00:00+03:00",
        api_base_url="https://example.invalid/api/2",
        options=options,
    )
    archive = Archive()

    digest = _store_manifest(archive, manifest)
    locator = acquisition_manifest_locator("run-manifest")
    payload = json.loads(archive.items[locator])

    assert digest == content_digest(archive.items[locator])
    assert archive.metadata[locator]["kind"] == "japan_acquisition_manifest"
    assert payload["schema_version"] == "japan.acquisition.manifest.v1"
    assert payload["page_size"] == 25
    assert payload["current_only"] is True
    assert payload["retry_only"] is True
    assert payload["max_laws"] == 10
    assert payload["max_revisions"] == 20


def test_acquisition_report_links_manifest_receipt() -> None:
    report = JapanAcquisitionReport(
        run_id="run-manifest",
        destination="data/japan.farchive",
        started_at="now",
        manifest_locator=acquisition_manifest_locator("run-manifest"),
        manifest_digest="sha256:test",
    )

    projection = report.as_dict()

    assert projection["manifest_locator"] == (
        "jp://acquisition/run/run-manifest/manifest.json"
    )
    assert projection["manifest_digest"] == "sha256:test"


def test_production_acquisition_writes_manifest_before_first_request(
    monkeypatch, tmp_path: Path
) -> None:
    catalog_body = json.dumps(
        {
            "total_count": 1,
            "next_offset": None,
            "laws": [
                {
                    "law_info": {
                        "law_id": "401AC0000000001",
                        "law_num": "令和六年法律第一号",
                        "law_type": "Act",
                    },
                    "current_revision_info": {
                        "law_revision_id": "401AC0000000001_20240101_000000000000000",
                        "law_title": "試験法",
                    },
                }
            ],
        },
        ensure_ascii=False,
    ).encode()
    history_body = json.dumps(
        {
            "law_info": {
                "law_id": "401AC0000000001",
                "law_num": "令和六年法律第一号",
                "law_type": "Act",
            },
            "revisions": [
                {
                    "law_revision_id": "401AC0000000001_20240101_000000000000000",
                    "law_type": "Act",
                    "law_title": "試験法",
                }
            ],
        },
        ensure_ascii=False,
    ).encode()

    class ProductionArchive(Archive):
        closed = False

        def close(self) -> None:
            self.closed = True

    archive = ProductionArchive()

    class Client:
        base_url = "https://example.invalid/api/2"

        def __init__(self, **_kwargs) -> None:
            pass

        @staticmethod
        def _response(url: str, body: bytes, content_type: str) -> JapanHttpResponse:
            return JapanHttpResponse(
                url=url,
                status_code=200,
                content_type=content_type,
                body=body,
                body_digest="digest",
                body_preview=body[:400].decode("utf-8", errors="replace"),
            )

        def fetch_laws_response(self, *, offset: int, limit: int) -> JapanHttpResponse:
            assert any(locator.endswith("/manifest.json") for locator in archive.items)
            return self._response(
                f"{self.base_url}/laws?offset={offset}&limit={limit}",
                catalog_body,
                "application/json",
            )

        def fetch_history_response(self, identifier: str) -> JapanHttpResponse:
            assert any(locator.endswith("/manifest.json") for locator in archive.items)
            return self._response(
                f"{self.base_url}/law_revisions/{identifier}",
                history_body,
                "application/json",
            )

        def fetch_revision_xml_response(self, revision_id) -> JapanHttpResponse:
            assert any(locator.endswith("/manifest.json") for locator in archive.items)
            return self._response(
                f"{self.base_url}/law_revisions/{revision_id.raw}/xml",
                b"<Law><LawBody/></Law>",
                "application/xml",
            )

    monkeypatch.setattr(acquisition, "open_japan_farchive", lambda *args, **kwargs: archive)
    monkeypatch.setattr(acquisition, "JapanApiClient", Client)

    report = acquisition.acquire_japan_corpus(
        acquisition.JapanAcquisitionOptions(
            db_path=tmp_path / "japan-test.farchive",
            workers=1,
            page_size=1,
            min_interval_seconds=0,
            progress_every=1,
        )
    )

    manifest_locators = [
        locator for locator in archive.items if locator.endswith("/manifest.json")
    ]
    assert len(manifest_locators) == 1
    assert report.manifest_locator == manifest_locators[0]
    assert report.manifest_digest == content_digest(
        archive.items[report.manifest_locator]
    )
    assert json.loads(archive.items[manifest_locators[0]])["workers"] == 1
    queue = json.loads(
        archive.items["jp://acquisition/run/" + report.run_id + "/retry_queue.json"]
    )
    assert queue["manifest_locator"] == report.manifest_locator
    assert queue["manifest_digest"] == report.manifest_digest
    assert queue["manifest_schema_version"] == JapanAcquisitionManifest.schema_version
    assert _validate_retry_queue_manifest(archive) is None
    assert archive.closed


def test_unhandled_coordinator_failure_is_terminally_receipted(
    monkeypatch, tmp_path: Path
) -> None:
    class ProductionArchive(Archive):
        closed = False

        def close(self) -> None:
            self.closed = True

    archive = ProductionArchive()

    class Client:
        base_url = "https://example.invalid/api/2"

        def __init__(self, **_kwargs: object) -> None:
            pass

        def fetch_laws_response(self, *, offset: int, limit: int) -> JapanHttpResponse:
            raise ValueError("synthetic coordinator break")

    monkeypatch.setattr(acquisition, "open_japan_farchive", lambda *args, **kwargs: archive)
    monkeypatch.setattr(acquisition, "JapanApiClient", Client)

    with pytest.raises(ValueError, match="synthetic coordinator break"):
        acquisition.acquire_japan_corpus(
            acquisition.JapanAcquisitionOptions(
                db_path=tmp_path / "japan-test.farchive",
                workers=1,
                page_size=1,
                min_interval_seconds=0,
                progress_every=1,
            )
        )

    report_locators = [
        locator
        for locator in archive.items
        if locator.startswith("jp://acquisition/run/")
        and locator.endswith(".json")
        and "/" not in locator[len("jp://acquisition/run/") : -5]
    ]
    assert len(report_locators) == 1
    report = json.loads(archive.items[report_locators[0]])
    assert report["ended_at"]
    assert report["failures"][0]["rule_id"] == "japan_acquisition_unhandled_exception"
    assert report["failures"][0]["phase"] == "acquisition"
    assert archive.closed


def test_unhandled_initialization_failure_is_terminally_receipted(
    monkeypatch, tmp_path: Path
) -> None:
    class ProductionArchive(Archive):
        closed = False

        def close(self) -> None:
            self.closed = True

    archive = ProductionArchive()

    class Client:
        base_url = "https://example.invalid/api/2"

        def __init__(self, **_kwargs: object) -> None:
            raise RuntimeError("synthetic client initialization break")

    monkeypatch.setattr(acquisition, "open_japan_farchive", lambda *args, **kwargs: archive)
    monkeypatch.setattr(acquisition, "JapanApiClient", Client)

    with pytest.raises(RuntimeError, match="synthetic client initialization break"):
        acquisition.acquire_japan_corpus(
            acquisition.JapanAcquisitionOptions(
                db_path=tmp_path / "japan-init-test.farchive",
                workers=1,
                page_size=1,
                min_interval_seconds=0,
                progress_every=1,
            )
        )

    report_locators = [
        locator
        for locator in archive.items
        if locator.startswith("jp://acquisition/run/")
        and locator.endswith(".json")
        and "/" not in locator[len("jp://acquisition/run/") : -5]
    ]
    assert len(report_locators) == 1
    report = json.loads(archive.items[report_locators[0]])
    assert report["ended_at"]
    assert report["failures"][0]["rule_id"] == "japan_acquisition_unhandled_exception"
    assert archive.closed


def test_retry_only_queue_without_manifest_is_a_blocking_receipt() -> None:
    archive = Archive()
    archive.items["jp://acquisition/retry_queue.json"] = json.dumps(
        {"run_id": "legacy-run", "items": [], "count": 0}
    ).encode()

    failure = _validate_retry_queue_manifest(archive)

    assert failure is not None
    assert failure.rule_id == "japan_retry_queue_manifest_link_missing"
    assert failure.disposition == "retry_blocked"
    assert failure.phase == "retry_queue"


def test_retry_queue_requires_conserved_items_and_receipt_identity() -> None:
    archive = Archive()
    archive.items["jp://acquisition/retry_queue.json"] = json.dumps(
        {
            "run_id": "run",
            "items": [{"phase": "history", "locator": "jp://law/x/history.json"}],
            "count": 2,
        }
    ).encode()

    failure = _validate_retry_queue_manifest(archive)

    assert failure is not None
    assert failure.rule_id == "japan_retry_queue_count_mismatch"


def test_retry_queue_rejects_manifest_digest_drift() -> None:
    archive = Archive()
    manifest = JapanAcquisitionManifest.from_options(
        run_id="run",
        destination="test",
        started_at="now",
        api_base_url="https://example.invalid/api/2",
        options=JapanAcquisitionOptions(min_interval_seconds=0.0),
    )
    locator = acquisition_manifest_locator("run")
    _store_manifest(archive, manifest)
    archive.items["jp://acquisition/retry_queue.json"] = json.dumps(
        {
            "run_id": "run",
            "manifest_locator": locator,
            "manifest_digest": "sha256:" + "0" * 64,
            "manifest_schema_version": manifest.schema_version,
            "items": [],
            "count": 0,
        }
    ).encode()

    failure = _validate_retry_queue_manifest(archive)

    assert failure is not None
    assert failure.rule_id == "japan_retry_manifest_digest_mismatch"


def test_retry_queue_rejects_terminal_receipts() -> None:
    archive = Archive()
    archive.items["jp://acquisition/retry_queue.json"] = json.dumps(
        {
            "run_id": "run",
            "items": [
                {
                    "phase": "history",
                    "locator": "jp://law/x/history.json",
                    "rule_id": "publisher_not_found",
                    "disposition": "publisher_not_found",
                }
            ],
            "count": 1,
        }
    ).encode()

    failure = _validate_retry_queue_manifest(archive)

    assert failure is not None
    assert failure.rule_id == "japan_retry_queue_disposition_not_retryable"


def test_retry_only_production_path_preserves_missing_queue_as_failure(
    monkeypatch, tmp_path: Path
) -> None:
    class RetryArchive(Archive):
        closed = False

        def close(self) -> None:
            self.closed = True

    archive = RetryArchive()

    class Client:
        base_url = "https://example.invalid/api/2"

        def __init__(self, **_kwargs) -> None:
            pass

        def fetch_laws_response(self, *, offset: int, limit: int) -> JapanHttpResponse:
            raise AssertionError("retry-only acquisition must not fetch an absent catalog page")

    monkeypatch.setattr(acquisition, "open_japan_farchive", lambda *args, **kwargs: archive)
    monkeypatch.setattr(acquisition, "JapanApiClient", Client)

    report = acquisition.acquire_japan_corpus(
        acquisition.JapanAcquisitionOptions(
            db_path=tmp_path / "japan-retry.farchive",
            workers=1,
            page_size=1,
            min_interval_seconds=0,
            retry_only=True,
        )
    )

    assert any(
        failure.rule_id == "japan_retry_queue_manifest_missing"
        for failure in report.failures
    )
    assert archive.closed


def test_retry_only_progress_does_not_replace_input_queue_until_end() -> None:
    archive = Archive()
    archive.items["jp://acquisition/retry_queue.json"] = json.dumps(
        {"run_id": "old-run", "items": [{"phase": "history"}], "count": 1}
    ).encode()
    report = JapanAcquisitionReport(
        run_id="new-run",
        destination="test",
        started_at="now",
        retry_only=True,
    )

    _store_report(archive, "jp://acquisition/run/new-run.json", report)
    assert json.loads(archive.items["jp://acquisition/retry_queue.json"])["run_id"] == (
        "old-run"
    )

    report.ended_at = "later"
    _store_report(archive, "jp://acquisition/run/new-run.json", report)
    assert json.loads(archive.items["jp://acquisition/retry_queue.json"])["run_id"] == (
        "new-run"
    )


def test_inventory_separates_run_reports_from_nested_manifests_and_receipts(
    monkeypatch, tmp_path: Path
) -> None:
    class InventoryArchive:
        def __init__(self) -> None:
            self.items = {
                "jp://acquisition/run/run-a.json": b"{}",
                "jp://acquisition/run/run-b.json": b"{}",
                "jp://acquisition/run/run-a/manifest.json": b"{}",
                "jp://acquisition/run/run-a/retry_queue.json": b"{}",
                "jp://acquisition/run/run-a/failure/00000001.json": b"{}",
            }
            self.closed = False

        def get(self, locator: str) -> bytes | None:
            return self.items.get(locator)

        def locators(self, pattern: str = "%") -> list[str]:
            glob = pattern.replace("%", "*")
            return [
                locator
                for locator in self.items
                if fnmatch.fnmatchcase(locator, glob)
            ]

        def close(self) -> None:
            self.closed = True

    archive = InventoryArchive()
    destination = tmp_path / "japan.farchive"
    destination.touch()
    monkeypatch.setattr(japan_cli, "open_japan_farchive", lambda *args, **kwargs: archive)

    inventory = japan_cli.inventory_japan(destination)

    assert inventory.acquisition_run_count == 2
    assert inventory.acquisition_manifest_count == 1
    assert inventory.acquisition_failure_count == 1
    assert archive.closed


def test_catalog_success_stores_response_envelope_next_to_body() -> None:
    body = json.dumps(
        {
            "total_count": 1,
            "next_offset": None,
            "laws": [
                {
                    "law_info": {
                        "law_id": "401AC0000000001",
                        "law_num": "令和六年法律第一号",
                        "law_type": "Act",
                    },
                    "current_revision_info": {
                        "law_revision_id": "401AC0000000001_20240101_000000000000000",
                        "law_title": "試験法",
                    },
                }
            ],
        },
        ensure_ascii=False,
    ).encode()

    class Client:
        base_url = "https://example.invalid/api/2"

        def fetch_laws_response(self, *, offset: int, limit: int) -> JapanHttpResponse:
            assert (offset, limit) == (0, 1)
            return _catalog_response(200, body)

    archive = Archive()
    report = JapanAcquisitionReport(run_id="run", destination="test", started_at="now")
    laws = _acquire_catalog(
        archive,
        Client(),
        JapanAcquisitionOptions(page_size=1, workers=1, min_interval_seconds=0),
        report,
        "jp://acquisition/run/run.json",
    )
    assert [law.law_id for law in laws] == ["401AC0000000001"]
    assert report.catalog_terminal_status == "complete"
    assert report.phase_terminal_counts["catalog"] == {"fetched": 1}
    envelope = "jp://acquisition/run/run/catalog/000000000000.response.json"
    assert json.loads(archive.items[envelope])["status_code"] == 200
    assert archive.metadata[catalog_page_locator(0, 1)]["status_code"] == 200


def test_catalog_http_failure_keeps_envelope_and_typed_retry_receipt() -> None:
    body = b'{"code":"temporary","message":"try again"}'

    class Client:
        base_url = "https://example.invalid/api/2"

        def fetch_laws_response(self, *, offset: int, limit: int) -> JapanHttpResponse:
            return _catalog_response(503, body)

    archive = Archive()
    report = JapanAcquisitionReport(run_id="run", destination="test", started_at="now")
    laws = _acquire_catalog(
        archive,
        Client(),
        JapanAcquisitionOptions(page_size=1, workers=1, min_interval_seconds=0),
        report,
        "jp://acquisition/run/run.json",
    )
    assert laws == []
    assert report.failures[0].phase == "catalog"
    assert report.failures[0].disposition == "transport_retryable"
    assert report.phase_terminal_counts["catalog"] == {"transport_retryable": 1}
    assert _retry_locators(archive, "catalog") == {catalog_page_locator(0, 1)}
    assert "jp://acquisition/run/run/catalog/000000000000.body" in archive.items
