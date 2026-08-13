from __future__ import annotations

from pathlib import Path

from farchive import Farchive

from lawvm.poland.acquisition import (
    PLAcquisitionConfig,
    PLHttpResponse,
    PLPolandAcquirer,
)
from lawvm.poland.eli_api import build_openapi_request
from lawvm.poland.source_account_rebuild import rebuild_poland_source_account_farchive


_FIXTURE = Path("tests/fixtures/poland/eli_detail_2020_1280.json")


class _TinyEliTransport:
    def __init__(self, *, official_pdf: bytes = b"%PDF-tiny") -> None:
        self.official_pdf = official_pdf
        self.calls: list[str] = []

    def fetch(self, url: str, *, timeout_seconds: float, user_agent: str) -> PLHttpResponse:
        del timeout_seconds, user_agent
        self.calls.append(url)
        if url.endswith("/openapi/"):
            body = b"openapi: 3.0.3\ninfo:\n  version: '1.0'\n"
        elif url == "https://api.sejm.gov.pl/eli/acts":
            body = b'[{"code":"DU","name":"Dziennik Ustaw","actsCount":1,"years":[2020]}]'
        elif url == "https://api.sejm.gov.pl/eli/acts/DU/2020":
            body = (
                b'[{"publisher":"DU","year":2020,"volume":0,"pos":1280,'
                b'"ELI":"DU/2020/1280","address":"WDU20200001280"}]'
            )
        elif url.endswith("/references"):
            body = b"{}"
        elif url.endswith("/struct"):
            body = b"{}"
        elif url.endswith("/text.html"):
            body = b"<html><body><article id='art_1'>Art. 1</article></body></html>"
        elif "/text/" in url:
            body = b"%PDF-or-text-file"
        elif url == "https://dziennikustaw.gov.pl/DU/2020/1280":
            body = b"<html><a href='/DU/2020/1280/D2020000128001.pdf'>plik 1</a></html>"
        elif url.endswith("/DU/2020/1280/D2020000128001.pdf"):
            body = self.official_pdf
        elif url.endswith("/text.pdf"):
            body = b"%PDF-eli"
        elif url == "https://api.sejm.gov.pl/eli/acts/DU/2020/1280":
            body = _FIXTURE.read_bytes()
        else:
            return PLHttpResponse(status=404, url=url, body=b"", headers={})
        return PLHttpResponse(status=200, url=url, body=body, headers={"content-type": "application/octet-stream"})


class _BadLengthTransport:
    def fetch(self, url: str, *, timeout_seconds: float, user_agent: str) -> PLHttpResponse:
        del timeout_seconds, user_agent
        return PLHttpResponse(status=200, url=url, body=b"short", headers={"content-length": "99"})


def test_poland_tiny_acquisition_populates_farchive_and_account(tmp_path: Path) -> None:
    archive_path = tmp_path / "poland.farchive"
    transport = _TinyEliTransport()
    report = PLPolandAcquirer(
        archive_path,
        config=PLAcquisitionConfig(workers=2, min_interval_seconds=0, retries=0),
        transport=transport,
    ).acquire(publisher="DU", years=(2020,), max_publications=1, account_id="tiny")

    assert report.account.head.status.value == "complete"
    assert report.account.head.expected_publications == 1
    assert report.account.head.acquired_publications == 1
    assert report.parsed_detail_rows == 1
    assert report.account.replay_authorized is False
    assert any(url.endswith("/openapi/") for url in transport.calls)
    assert any(url.endswith("D2020000128001.pdf") for url in transport.calls)

    with Farchive(archive_path, readonly=True) as archive:
        assert archive.get(report.head_locator) is not None
        assert archive.get(report.manifest_locator) is not None
        assert archive.get("https://api.sejm.gov.pl/eli/acts/DU/2020/1280") == _FIXTURE.read_bytes()
        classes = archive.stats().storage_class_distribution
        assert classes["pdf"]["count"] >= 1
        assert classes["html"]["count"] >= 1
        assert classes["json"]["count"] >= 1


def test_poland_farchive_retains_new_bytes_behind_same_locator(tmp_path: Path) -> None:
    archive_path = tmp_path / "poland.farchive"
    first = _TinyEliTransport(official_pdf=b"%PDF-first")
    PLPolandAcquirer(
        archive_path,
        config=PLAcquisitionConfig(workers=1, min_interval_seconds=0, retries=0),
        transport=first,
    ).acquire(publisher="DU", years=(2020,), max_publications=1, account_id="first")

    second = _TinyEliTransport(official_pdf=b"%PDF-second")
    second_report = PLPolandAcquirer(
        archive_path,
        config=PLAcquisitionConfig(workers=1, min_interval_seconds=0, retries=0, force_refresh=True),
        transport=second,
    ).acquire(publisher="DU", years=(2020,), max_publications=1, account_id="second")

    changed_pdf_observations = tuple(
        item
        for item in second_report.account.observations
        if item.locator.endswith("/DU/2020/1280/D2020000128001.pdf")
    )
    assert changed_pdf_observations[0].supersedes_observation_id is not None

    with Farchive(archive_path, readonly=True) as archive:
        history = archive.history("https://dziennikustaw.gov.pl/DU/2020/1280/D2020000128001.pdf")
        assert len(history) == 2
        assert archive.get("https://dziennikustaw.gov.pl/DU/2020/1280/D2020000128001.pdf") == b"%PDF-second"


def test_poland_acquisition_rejects_content_length_mismatch(tmp_path: Path) -> None:
    acquirer = PLPolandAcquirer(
        tmp_path / "poland.farchive",
        config=PLAcquisitionConfig(workers=1, min_interval_seconds=0, retries=0),
        transport=_BadLengthTransport(),
    )
    try:
        item = acquirer.fetch_request(build_openapi_request())
    finally:
        acquirer.close_thread_archive()

    assert item.payload is None
    assert item.residual is not None
    assert item.residual.code == "POLAND.ACQUISITION.CONTENT_LENGTH"


def test_poland_targeted_publication_selection_is_explicit(tmp_path: Path) -> None:
    archive_path = tmp_path / "poland.farchive"
    report = PLPolandAcquirer(
        archive_path,
        config=PLAcquisitionConfig(workers=1, min_interval_seconds=0, retries=0),
        transport=_TinyEliTransport(),
    ).acquire(
        publisher="DU",
        years=(2020,),
        publication_ids=("DU/2020/1280",),
        account_id="targeted",
    )
    assert tuple(row.canonical for row in report.account.publications) == ("DU/2020/1280",)


def test_poland_targeted_publication_missing_is_blocking(tmp_path: Path) -> None:
    archive_path = tmp_path / "poland.farchive"
    report = PLPolandAcquirer(
        archive_path,
        config=PLAcquisitionConfig(workers=1, min_interval_seconds=0, retries=0),
        transport=_TinyEliTransport(),
    ).acquire(
        publisher="DU",
        years=(2020,),
        publication_ids=("DU/2020/9999",),
        account_id="targeted-missing",
    )
    assert any(
        residual.code == "POLAND.DISCOVERY.PUBLICATION_SELECTION_MISSING"
        and residual.blocking
        for residual in report.account.residuals
    )


def test_poland_source_account_can_be_rebuilt_from_existing_archive(tmp_path: Path) -> None:
    archive_path = tmp_path / "poland.farchive"
    PLPolandAcquirer(
        archive_path,
        config=PLAcquisitionConfig(workers=1, min_interval_seconds=0, retries=0),
        transport=_TinyEliTransport(),
    ).acquire(publisher="DU", years=(2020,), max_publications=1, account_id="initial")

    rebuilt = rebuild_poland_source_account_farchive(archive_path, account_id="rebuilt")
    assert rebuilt.account.head.account_id == "rebuilt"
    assert rebuilt.account.head.expected_publications == 1
    assert rebuilt.account.head.acquired_publications == 1
    with Farchive(archive_path, readonly=True) as archive:
        assert archive.get(rebuilt.head_locator) is not None
        assert archive.get(rebuilt.manifest_locator) is not None
