from __future__ import annotations

from dataclasses import replace
from pathlib import Path
from threading import Lock

import pytest

from lawvm.poland.acquisition import PLHttpResponse
from lawvm.poland.source_stack import (
    build_poland_eu_relation_request,
    build_poland_ppiop_tk_request,
    build_poland_sejm_term_page_requests,
    build_poland_sejm_term_requests,
)
from lawvm.poland.source_stack_acquisition import (
    PLPolandSourceStackAcquirer,
    PLSourceStackAccountStatus,
    PLSourceStackAcquisitionConfig,
    PLSourceStackObservationStatus,
)


class _MemoryArchive:
    def __init__(self) -> None:
        self.payloads: dict[str, bytes] = {}
        self.metadata: dict[str, dict[str, str]] = {}
        self.storage_classes: dict[str, str | None] = {}
        self._lock = Lock()

    def has(self, locator: str) -> bool:
        with self._lock:
            return locator in self.payloads

    def get(self, locator: str) -> bytes | None:
        with self._lock:
            return self.payloads.get(locator)

    def store(
        self,
        locator: str,
        data: bytes,
        *,
        storage_class: str | None = None,
        metadata: dict[str, str] | None = None,
    ) -> str:
        with self._lock:
            self.payloads[locator] = data
            self.metadata[locator] = dict(metadata or {})
            self.storage_classes[locator] = storage_class
        return locator

    def close(self) -> None:
        return None


class _Transport:
    def __init__(self, responses: dict[str, PLHttpResponse]) -> None:
        self.responses = responses
        self.calls: list[str] = []

    def fetch(self, url: str, *, timeout_seconds: float, user_agent: str) -> PLHttpResponse:
        del timeout_seconds, user_agent
        self.calls.append(url)
        return self.responses[url]


def _runner(
    tmp_path: Path,
    archive: _MemoryArchive,
    transport: _Transport,
) -> PLPolandSourceStackAcquirer:
    return PLPolandSourceStackAcquirer(
        tmp_path / "source-stack.farchive",
        config=PLSourceStackAcquisitionConfig(
            workers=1,
            min_interval_seconds=0,
            retries=0,
            timeout_seconds=1,
        ),
        transport=transport,
        archive_factory=lambda path: archive,
    )


def _response(locator: str, body: bytes, *, status: int = 200, headers: dict[str, str] | None = None) -> PLHttpResponse:
    response_headers = dict(headers or {})
    if status == 200 and "content-length" not in response_headers:
        response_headers["content-length"] = str(len(body))
    return PLHttpResponse(status=status, url=locator, body=body, headers=response_headers)


def test_source_stack_runner_fetches_planned_lanes_and_persists_account(tmp_path: Path) -> None:
    requests = (
        *build_poland_sejm_term_requests(10),
        build_poland_ppiop_tk_request(
            source_id="tk:2025:1",
            locator="https://ppiop.rcl.gov.pl/tk/2025/1",
        ),
        build_poland_eu_relation_request(
            source_id="DU/2025/1",
            locator="https://api.sejm.gov.pl/eli/acts/DU/2025/1/references",
        ),
    )
    archive = _MemoryArchive()
    transport = _Transport(
        {
            request.locator: _response(request.locator, f"payload:{request.request_id}".encode())
            for request in requests
        }
    )

    report = _runner(tmp_path, archive, transport).acquire(
        requests,
        account_id="stack-test",
        started_at="2026-08-12T00:00:00Z",
        completed_at="2026-08-12T00:00:01Z",
    )

    assert report.head.status is PLSourceStackAccountStatus.COMPLETE
    assert report.head.expected_requests == 4
    assert report.head.fetched_requests == 4
    assert report.head.residual_count == 0
    assert len(report.results) == 4
    assert all(result.fetched for result in report.results)
    assert all(not result.observation.to_jsonable()["replay_authorized"] for result in report.results)
    assert all(metadata["replay_authorized"] == "false" for metadata in archive.metadata.values())
    assert all(archive.storage_classes[request.locator] == "text" for request in requests)
    assert any(
        value == "json"
        for locator, value in archive.storage_classes.items()
        if locator not in {request.locator for request in requests}
    )
    assert any("/head/" in locator for locator in archive.payloads)
    assert any("/manifest/" in locator for locator in archive.payloads)
    assert transport.calls == [request.locator for request in requests]


def test_source_stack_runner_preserves_missing_response_as_blocking_residual(tmp_path: Path) -> None:
    request = build_poland_ppiop_tk_request(
        source_id="tk:missing",
        locator="https://ppiop.rcl.gov.pl/tk/missing",
        required=True,
    )
    archive = _MemoryArchive()
    transport = _Transport({request.locator: _response(request.locator, b"", status=404)})

    report = _runner(tmp_path, archive, transport).acquire(
        (request,),
        account_id="stack-missing",
        started_at="2026-08-12T00:00:00Z",
        completed_at="2026-08-12T00:00:01Z",
    )

    assert report.head.status is PLSourceStackAccountStatus.BLOCKED
    assert report.head.residual_count == 1
    assert report.results[0].observation.status is PLSourceStackObservationStatus.NOT_FOUND
    assert report.results[0].residual is not None
    assert report.results[0].residual.rule_id == "POLAND.SOURCE_STACK.NOT_FOUND"
    assert report.to_jsonable()["replay_authorized"] is False


def test_source_stack_runner_uses_cached_bytes_without_network(tmp_path: Path) -> None:
    request = build_poland_eu_relation_request(
        source_id="DU/2025/2",
        locator="https://api.sejm.gov.pl/eli/acts/DU/2025/2/references",
    )
    archive = _MemoryArchive()
    archive.store(request.locator, b"cached", metadata={"replay_authorized": "false"})
    transport = _Transport({})

    report = _runner(tmp_path, archive, transport).acquire(
        (request,),
        account_id="stack-cache",
        started_at="2026-08-12T00:00:00Z",
        completed_at="2026-08-12T00:00:01Z",
    )

    assert report.head.status is PLSourceStackAccountStatus.COMPLETE
    assert report.results[0].observation.cache_hit is True
    assert transport.calls == []


def test_source_stack_runner_rejects_content_length_mismatch(tmp_path: Path) -> None:
    request = build_poland_eu_relation_request(
        source_id="DU/2025/3",
        locator="https://api.sejm.gov.pl/eli/acts/DU/2025/3/references",
    )
    archive = _MemoryArchive()
    transport = _Transport(
        {request.locator: _response(request.locator, b"short", headers={"content-length": "999"})}
    )

    report = _runner(tmp_path, archive, transport).acquire(
        (request,),
        account_id="stack-length",
        started_at="2026-08-12T00:00:00Z",
        completed_at="2026-08-12T00:00:01Z",
    )

    assert report.results[0].observation.status is PLSourceStackObservationStatus.CONTENT_LENGTH_ERROR
    assert report.results[0].residual is not None
    assert report.results[0].residual.rule_id == "POLAND.SOURCE_STACK.CONTENT_LENGTH"
    assert request.locator not in archive.payloads


def test_source_stack_runner_retains_proven_incomplete_page(tmp_path: Path) -> None:
    request = build_poland_sejm_term_page_requests(10, offset=0, limit=2)[0]
    archive = _MemoryArchive()
    transport = _Transport(
        {
            request.locator: _response(
                request.locator,
                b"[]",
                headers={"content-range": "items 0-1/5", "x-total-count": "5"},
            )
        }
    )

    report = _runner(tmp_path, archive, transport).acquire(
        (request,),
        account_id="stack-page-incomplete",
        started_at="2026-08-12T00:00:00Z",
        completed_at="2026-08-12T00:00:01Z",
    )

    assert report.results[0].fetched
    assert report.head.status is PLSourceStackAccountStatus.PARTIAL
    assert report.residuals[0].rule_id == "POLAND.SOURCE_STACK.PAGE_INCOMPLETE"
    assert "next explicit offset" in report.residuals[0].reason


def test_source_stack_runner_accepts_complete_page_range(tmp_path: Path) -> None:
    request = build_poland_sejm_term_page_requests(10, offset=0, limit=5)[0]
    archive = _MemoryArchive()
    transport = _Transport(
        {
            request.locator: _response(
                request.locator,
                b"[]",
                headers={"content-range": "items 0-4/5", "x-total-count": "5"},
            )
        }
    )

    report = _runner(tmp_path, archive, transport).acquire(
        (request,),
        account_id="stack-page-complete",
        started_at="2026-08-12T00:00:00Z",
        completed_at="2026-08-12T00:00:01Z",
    )

    assert report.head.status is PLSourceStackAccountStatus.COMPLETE
    assert not report.residuals


def test_source_stack_runner_retains_malformed_page_range(tmp_path: Path) -> None:
    request = build_poland_sejm_term_page_requests(10, offset=0, limit=5)[0]
    archive = _MemoryArchive()
    transport = _Transport(
        {
            request.locator: _response(
                request.locator,
                b"[]",
                headers={"content-range": "invalid"},
            )
        }
    )

    report = _runner(tmp_path, archive, transport).acquire(
        (request,),
        account_id="stack-page-invalid",
        started_at="2026-08-12T00:00:00Z",
        completed_at="2026-08-12T00:00:01Z",
    )

    assert report.head.status is PLSourceStackAccountStatus.PARTIAL
    assert report.residuals[0].rule_id == "POLAND.SOURCE_STACK.PAGE_RANGE_INVALID"


def test_source_stack_runner_rejects_duplicate_request_identity(tmp_path: Path) -> None:
    request = build_poland_eu_relation_request(
        source_id="DU/2025/4",
        locator="https://api.sejm.gov.pl/eli/acts/DU/2025/4/references",
    )
    duplicate = replace(request, source_id="different-source")
    archive = _MemoryArchive()
    transport = _Transport({})
    runner = _runner(tmp_path, archive, transport)

    with pytest.raises(ValueError, match="REQUEST_ID_DUPLICATE"):
        runner.acquire((request, duplicate), account_id="stack-duplicate")


def test_source_stack_runner_writes_a_real_farchive(tmp_path: Path) -> None:
    from farchive import Farchive

    request = build_poland_eu_relation_request(
        source_id="DU/2025/5",
        locator="https://api.sejm.gov.pl/eli/acts/DU/2025/5/references",
    )
    body = b'{"relation": "metadata-only"}'
    transport = _Transport({request.locator: _response(request.locator, body)})
    archive_path = tmp_path / "source-stack.farchive"
    runner = PLPolandSourceStackAcquirer(
        archive_path,
        config=PLSourceStackAcquisitionConfig(
            workers=1,
            min_interval_seconds=0,
            retries=0,
            timeout_seconds=1,
        ),
        transport=transport,
    )

    report = runner.acquire(
        (request,),
        account_id="stack-real-farchive",
        started_at="2026-08-12T00:00:00Z",
        completed_at="2026-08-12T00:00:01Z",
    )

    with Farchive(archive_path, readonly=True) as archive:
        assert archive.get(request.locator) == body
        head = archive.get(
            f"pl://source-stack-account/stack-real-farchive/head/{report.head.head_id}.json"
        )
        manifest = archive.get(
            f"pl://source-stack-account/stack-real-farchive/manifest/{report.head.head_id}.json"
        )
    assert head is not None
    assert manifest is not None
