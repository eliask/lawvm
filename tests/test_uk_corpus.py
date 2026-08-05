from __future__ import annotations

import datetime as dt
import csv
import hashlib
import io
import json
from email.message import Message
from types import SimpleNamespace
from typing import Any, cast
from urllib.error import HTTPError

import pytest

from lawvm.tools import uk_corpus as acquire_uk_corpus


class _FakeArchive:
    def __init__(self) -> None:
        self.store_calls: list[tuple[str, bytes, str]] = []
        self._data: dict[str, bytes] = {}

    def get(self, locator: str) -> bytes | None:
        return self._data.get(locator)

    def has(self, locator: str) -> bool:
        return locator in self._data

    def history(self, locator: str) -> list[object]:
        data = self._data.get(locator)
        if data is None:
            return []
        return [
            SimpleNamespace(
                digest=hashlib.sha256(data).hexdigest(),
                last_confirmed_at=dt.datetime.now(tz=dt.timezone.utc),
            )
        ]

    def locators(self, _pattern: str) -> list[str]:
        return sorted(self._data)

    def stats(self) -> object:
        return SimpleNamespace(locator_count=len(self._data), total_stored_bytes=0)

    def store(self, locator: str, data: bytes, storage_class: str = "xml") -> None:
        self.store_calls.append((locator, data, storage_class))
        self._data[locator] = data

    def close(self) -> None:
        return None


class _FakeHTTP:
    def __init__(
        self,
        status_by_url: dict[str, int],
        *,
        data_by_url: dict[str, bytes] | None = None,
    ) -> None:
        self.calls: list[str] = []
        self._status_by_url = status_by_url
        self._data_by_url = data_by_url or {}

    def get(self, url: str) -> bytes | None:
        data, _status = self.get_with_status(url)
        return data

    def get_with_status(self, url: str) -> tuple[bytes | None, int | None]:
        self.calls.append(url)
        status = self._status_by_url[url]
        if status in (404, 410):
            return None, status
        if url in self._data_by_url:
            return self._data_by_url[url], status
        if status >= 200 and status < 300:
            return b"<xml>" + b"y" * 128 + b"</xml>", status
        return None, status


def _csv_page(*rows: tuple[str, str, str]) -> bytes:
    lines = ["YEAR,NUMBER,TITLE"]
    lines.extend(",".join(row) for row in rows)
    return ("\n".join(lines) + "\n").encode()


def test_enumerate_type_accepts_a_complete_short_csv_page() -> None:
    url = acquire_uk_corpus._csv_page_url(
        "ukpga", page_size=acquire_uk_corpus._CSV_PAGE_SIZE, page=1
    )
    http = _FakeHTTP(
        {url: 200},
        data_by_url={url: _csv_page(("2020", "1", "One Act"))},
    )

    assert acquire_uk_corpus._enumerate_type("ukpga", cast(Any, http)) == [
        {"type": "ukpga", "year": "2020", "num": "1", "title": "One Act"}
    ]


def test_enumerate_type_recovers_one_failed_window_with_smaller_pages(monkeypatch) -> None:
    monkeypatch.setattr(acquire_uk_corpus, "_CSV_PAGE_SIZE", 4)
    monkeypatch.setattr(acquire_uk_corpus, "_CSV_FALLBACK_PAGE_SIZE", 2)
    page_one = acquire_uk_corpus._csv_page_url("ukpga", page_size=4, page=1)
    primary_page_two = acquire_uk_corpus._csv_page_url("ukpga", page_size=4, page=2)
    fallback_page_three = acquire_uk_corpus._csv_page_url("ukpga", page_size=2, page=3)
    fallback_page_four = acquire_uk_corpus._csv_page_url("ukpga", page_size=2, page=4)
    page_three = acquire_uk_corpus._csv_page_url("ukpga", page_size=4, page=3)
    http = _FakeHTTP(
        {
            page_one: 200,
            primary_page_two: 500,
            fallback_page_three: 200,
            fallback_page_four: 200,
            page_three: 200,
        },
        data_by_url={
            page_one: _csv_page(
                ("2020", "1", "One"),
                ("2020", "2", "Two"),
                ("2020", "3", "Three"),
                ("2020", "4", "Four"),
            ),
            fallback_page_three: _csv_page(("2020", "5", "Five"), ("2020", "6", "Six")),
            fallback_page_four: _csv_page(("2020", "7", "Seven"), ("2020", "8", "Eight")),
            page_three: _csv_page(("2020", "9", "Nine")),
        },
    )
    fallbacks: list[acquire_uk_corpus.UKCorpusEnumerationFallback] = []

    acts = acquire_uk_corpus._enumerate_type(
        "ukpga",
        cast(Any, http),
        fallbacks_out=fallbacks,
    )

    assert [row["num"] for row in acts] == [str(number) for number in range(1, 10)]
    assert fallbacks == [
        acquire_uk_corpus.UKCorpusEnumerationFallback(
            act_type="ukpga",
            failed_page=2,
            primary_page_size=4,
            fallback_page_size=2,
            fallback_pages=(3, 4),
            partial_count=4,
        )
    ]


def test_enumerate_type_does_not_hide_failed_smaller_fallback_page(monkeypatch) -> None:
    monkeypatch.setattr(acquire_uk_corpus, "_CSV_PAGE_SIZE", 4)
    monkeypatch.setattr(acquire_uk_corpus, "_CSV_FALLBACK_PAGE_SIZE", 2)
    page_one = acquire_uk_corpus._csv_page_url("ukpga", page_size=4, page=1)
    primary_page_two = acquire_uk_corpus._csv_page_url("ukpga", page_size=4, page=2)
    fallback_page_three = acquire_uk_corpus._csv_page_url("ukpga", page_size=2, page=3)
    fallback_page_four = acquire_uk_corpus._csv_page_url("ukpga", page_size=2, page=4)
    http = _FakeHTTP(
        {
            page_one: 200,
            primary_page_two: 500,
            fallback_page_three: 200,
            fallback_page_four: 503,
        },
        data_by_url={
            page_one: _csv_page(
                ("2020", "1", "One"),
                ("2020", "2", "Two"),
                ("2020", "3", "Three"),
                ("2020", "4", "Four"),
            ),
            fallback_page_three: _csv_page(("2020", "5", "Five"), ("2020", "6", "Six")),
        },
    )

    with pytest.raises(acquire_uk_corpus.UKCorpusEnumerationError) as caught:
        acquire_uk_corpus._enumerate_type("ukpga", cast(Any, http))

    assert caught.value.failure == acquire_uk_corpus.UKCorpusEnumerationFailure(
        act_type="ukpga",
        page=4,
        url=fallback_page_four,
        reason="fallback_page_payload_unavailable",
        http_status=503,
        partial_count=6,
    )


def test_http_preserves_retryable_status_after_exhaustion(monkeypatch) -> None:
    attempts = 0

    def fail_with_server_error(_request: object, *, timeout: float) -> object:
        del timeout
        nonlocal attempts
        attempts += 1
        raise HTTPError(
            "https://example.invalid/eur/data.csv",
            500,
            "server error",
            Message(),
            io.BytesIO(b"<html>error</html>"),
        )

    monkeypatch.setattr(acquire_uk_corpus, "urlopen", fail_with_server_error)
    monkeypatch.setattr(acquire_uk_corpus, "_MAX_RETRIES", 2)
    monkeypatch.setattr(acquire_uk_corpus.time, "sleep", lambda _seconds: None)

    data, status = acquire_uk_corpus._HTTP(delay=0).get_with_status(
        "https://example.invalid/eur/data.csv"
    )

    assert data is None
    assert status == 500
    assert attempts == 3


def test_http_does_not_hide_unexpected_fetch_failures(monkeypatch) -> None:
    def fail_with_programming_error(_request: object, *, timeout: float) -> object:
        del timeout
        raise RuntimeError("simulated urlopen programming failure")

    monkeypatch.setattr(acquire_uk_corpus, "urlopen", fail_with_programming_error)

    with pytest.raises(RuntimeError, match="simulated urlopen programming failure"):
        acquire_uk_corpus._HTTP(delay=0).get_with_status(
            "https://example.invalid/eur/data.csv"
        )


def test_enumerate_type_rejects_an_unavailable_page_instead_of_truncating(
    monkeypatch,
) -> None:
    monkeypatch.setattr(acquire_uk_corpus, "_CSV_PAGE_SIZE", 2)
    page_one = f"{acquire_uk_corpus._LEG_BASE}/ukpga/data.csv?results-count=2&page=1"
    page_two = f"{acquire_uk_corpus._LEG_BASE}/ukpga/data.csv?results-count=2&page=2"
    http = _FakeHTTP(
        {page_one: 200, page_two: 503},
        data_by_url={
            page_one: _csv_page(("2020", "1", "One"), ("2020", "2", "Two")),
        },
    )

    try:
        acquire_uk_corpus._enumerate_type("ukpga", cast(Any, http))
    except acquire_uk_corpus.UKCorpusEnumerationError as exc:
        assert exc.failure == acquire_uk_corpus.UKCorpusEnumerationFailure(
            act_type="ukpga",
            page=2,
            url=page_two,
            reason="page_payload_unavailable",
            http_status=503,
            partial_count=2,
        )
    else:
        raise AssertionError("an unavailable page must not be treated as pagination end")


def test_enumerate_type_rejects_non_csv_payload() -> None:
    url = acquire_uk_corpus._csv_page_url(
        "ukpga", page_size=acquire_uk_corpus._CSV_PAGE_SIZE, page=1
    )
    http = _FakeHTTP(
        {url: 200},
        data_by_url={url: b"<html><body>temporary error</body></html>"},
    )

    with pytest.raises(acquire_uk_corpus.UKCorpusEnumerationError) as caught:
        acquire_uk_corpus._enumerate_type("ukpga", cast(Any, http))

    assert caught.value.failure.reason == "csv_header_missing_year_or_number"


def test_enumerate_type_rejects_rows_missing_identity_columns() -> None:
    url = acquire_uk_corpus._csv_page_url(
        "ukpga", page_size=acquire_uk_corpus._CSV_PAGE_SIZE, page=1
    )
    http = _FakeHTTP(
        {url: 200},
        data_by_url={url: b"YEAR,NUMBER,TITLE\n2020,,Missing number\n"},
    )

    with pytest.raises(acquire_uk_corpus.UKCorpusEnumerationError) as caught:
        acquire_uk_corpus._enumerate_type("ukpga", cast(Any, http))

    assert caught.value.failure.reason.startswith("csv_row_invalid:row 2")


def test_csv_page_repairs_unescaped_title_quotes_with_receipt() -> None:
    fieldnames = [
        "ID",
        "TITLE",
        "LINK (SELF)",
        "LINK",
        "LINK (XML)",
        "LINK (RDF/XML)",
        "LINK (AKN)",
        "LINK (HTML snippet)",
        "LINK (Website (XHTML) Default View)",
        "LINK (PDF)",
        "LINK (Table of Contents)",
        "AUTHOR",
        "UPDATED",
        "PUBLISHED",
        "DocumentMainType",
        "YEAR",
        "NUMBER",
        "CreationDate",
        "SUMMARY",
        "",
    ]
    source_id = "http://www.legislation.gov.uk/id/eur/2002/1325"
    row = [
        source_id,
        'Commission Regulation with a "new exporter", review',
        source_id,
        "http://www.legislation.gov.uk/eur/2002/1325",
        "",
        "",
        "",
        "",
        "",
        "",
        "",
        "",
        "2025-10-05T10:15:01+01:00",
        "2018-11-10T12:48:14+01:00",
        "EuropeanUnionRegulation",
        "2002",
        "1325",
        "",
        "",
        "",
    ]
    buffer = io.StringIO()
    writer = csv.writer(buffer)
    writer.writerow(fieldnames)
    writer.writerow(row)
    malformed = buffer.getvalue().replace('""new exporter""', '"new exporter"').encode()
    repairs: list[acquire_uk_corpus.UKCorpusEnumerationRepair] = []

    acts = acquire_uk_corpus._parse_csv_page(
        "eur",
        malformed,
        page=55,
        url="https://example.test/eur/data.csv?page=55",
        status=200,
        partial_count=27000,
        repairs_out=repairs,
    )

    assert acts == [
        {
            "type": "eur",
            "year": "2002",
            "num": "1325",
            "title": 'Commission Regulation with a "new exporter", review',
        }
    ]
    assert repairs == [
        acquire_uk_corpus.UKCorpusEnumerationRepair(
            act_type="eur",
            page=55,
            row_index=2,
            url="https://example.test/eur/data.csv?page=55",
            rule_id="uk_corpus_csv_unescaped_title_quote_repair",
            source_id=source_id,
            extra_field_count=1,
            title_fragment_count=2,
        )
    ]


def test_csv_title_quote_repair_rejects_wrong_shifted_identity() -> None:
    data = (
        b'ID,TITLE,"LINK (SELF)",YEAR,NUMBER\n'
        b'"http://www.legislation.gov.uk/id/eur/2002/1","A "quoted", review",'
        b'"http://www.legislation.gov.uk/id/eur/2002/2",,1\n'
    )
    with pytest.raises(acquire_uk_corpus.UKCorpusEnumerationError) as caught:
        acquire_uk_corpus._parse_csv_page(
            "eur",
            data,
            page=1,
            url="https://example.test/eur/data.csv?page=1",
            status=200,
            partial_count=0,
        )

    assert caught.value.failure.reason.startswith("csv_row_invalid:row 2")


def test_scan_affecting_acts_preserves_regnal_ids_and_scan_residuals() -> None:
    feed_locator = "https://example.test/changes/affected/ukpga/2020/17/data.feed"
    malformed_locator = "https://example.test/changes/affected/ukpga/2020/18/data.feed"
    wrapped_locator = "https://example.test/changes/affected/ukpga/2020/19/data.feed"
    feed = (
        b'<feed xmlns:ukm="http://www.legislation.gov.uk/namespaces/metadata">'
        b'<ukm:Effect AffectingURI="https://www.legislation.gov.uk/id/ukpga/'
        b'Vict/45-46/61"/>'
        b'<ukm:Effect AffectingURI="https://www.legislation.gov.uk/id/uksi/2020/3"/>'
        b'<ukm:Effect AffectingURI="https://www.legislation.gov.uk/id/unknown/2020/4"/>'
        b'<ukm:Effect/>'
        b"</feed>"
    )
    archive = _FakeArchive()
    archive.store(feed_locator, feed)
    archive.store(malformed_locator, b"<feed>")
    archive.store(
        wrapped_locator,
        b'<html xmlns:ukm="http://www.legislation.gov.uk/namespaces/metadata">'
        b'<ukm:Effect AffectingURI="https://www.legislation.gov.uk/id/uksi/2020/9"/>'
        b"</html>",
    )
    diagnostics: list[dict[str, object]] = []

    affecting = acquire_uk_corpus._scan_affecting_acts(
        cast(Any, archive), diagnostics_out=diagnostics
    )

    assert affecting == {"ukpga/Vict/45-46/61", "uksi/2020/3"}
    assert {row["rule_id"] for row in diagnostics} == {
        "uk_acquire_affecting_effect_type_unowned",
        "uk_acquire_affecting_effect_uri_unresolved",
        "uk_acquire_affecting_feed_root_rejected",
        "uk_acquire_affecting_feed_xml_parse_rejected",
    }
    unknown = next(
        row for row in diagnostics
        if row["rule_id"] == "uk_acquire_affecting_effect_type_unowned"
    )
    assert unknown["statute_id"] == "unknown/2020/4"
    assert unknown["blocking"] is False
    unresolved = next(
        row for row in diagnostics
        if row["rule_id"] == "uk_acquire_affecting_effect_uri_unresolved"
    )
    assert unresolved["effect_index"] == 3
    assert unresolved["blocking"] is True
    root_rejection = next(
        row for row in diagnostics
        if row["rule_id"] == "uk_acquire_affecting_feed_root_rejected"
    )
    assert root_rejection["locator"] == wrapped_locator
    assert root_rejection["root_name"] == "html"


def test_do_affecting_marks_missing_laws_and_skips_retry(monkeypatch) -> None:
    aid = "ukpga/2010/1"
    archive = _FakeArchive()
    http = _FakeHTTP(
        {
            f"{acquire_uk_corpus._LEG_BASE}/{aid}/enacted/data.xml": 404,
        },
    )
    # `do_affecting` scans persisted effects in the archive; in this unit test
    # we force one known acting-on target.
    monkeypatch.setattr(
        acquire_uk_corpus, "_scan_affecting_acts", lambda archive, **_: {aid}
    )

    # First run: hard-miss should be persisted as a permanent marker.
    assert (
        acquire_uk_corpus.do_affecting(
            cast(Any, archive), cast(Any, http), types=None
        )
        == {"fetched": 0, "failed": 0, "gone": 1}
    )
    assert archive.has(acquire_uk_corpus._missing_enacted_locator(aid))
    assert len(http.calls) == 1

    # Re-scan should be marker-aware and should not reissue the request.
    assert (
        acquire_uk_corpus.do_affecting(
            cast(Any, archive), cast(Any, http), types=None
        )
        == {"fetched": 0, "failed": 0, "gone": 0}
    )
    assert len(http.calls) == 1


def test_do_affecting_records_permanent_missing_diagnostic(monkeypatch) -> None:
    aid = "ukpga/2010/3"
    archive = _FakeArchive()
    http = _FakeHTTP(
        {
            f"{acquire_uk_corpus._LEG_BASE}/{aid}/enacted/data.xml": 404,
        },
    )
    diagnostics: list[dict[str, object]] = []
    monkeypatch.setattr(
        acquire_uk_corpus, "_scan_affecting_acts", lambda archive, **_: {aid}
    )

    result = acquire_uk_corpus.do_affecting(
        cast(Any, archive),
        cast(Any, http),
        types=None,
        diagnostics_out=diagnostics,
    )

    assert result == {"fetched": 0, "failed": 0, "gone": 1}
    assert diagnostics == [
        {
            "rule_id": "uk_acquire_affecting_enacted_permanent_missing",
            "phase": "acquisition",
            "family": "source_pathology",
            "affecting_act_id": aid,
            "locator": acquire_uk_corpus._missing_enacted_locator(aid),
            "url": f"{acquire_uk_corpus._LEG_BASE}/{aid}/enacted/data.xml",
            "acquisition_status": "permanent_missing_cached",
            "reason": "http_404",
            "blocking": False,
            "strict_disposition": "record",
            "quirks_disposition": "record",
        }
    ]


def test_do_affecting_fetches_known_urls(monkeypatch) -> None:
    aid = "ukpga/2011/2"
    archive = _FakeArchive()
    http = _FakeHTTP(
        {
            f"{acquire_uk_corpus._LEG_BASE}/{aid}/enacted/data.xml": 200,
        },
    )
    monkeypatch.setattr(
        acquire_uk_corpus, "_scan_affecting_acts", lambda archive, **_: {aid}
    )

    result = acquire_uk_corpus.do_affecting(cast(Any, archive), cast(Any, http), types=None)

    assert result == {"fetched": 1, "failed": 0, "gone": 0}
    assert not archive.has(acquire_uk_corpus._missing_enacted_locator(aid))
    assert len(http.calls) == 1


def test_do_affecting_marks_gone_on_410(monkeypatch) -> None:
    aid = "ukpga/2010/2"
    archive = _FakeArchive()
    http = _FakeHTTP(
        {
            f"{acquire_uk_corpus._LEG_BASE}/{aid}/enacted/data.xml": 410,
        },
    )
    monkeypatch.setattr(
        acquire_uk_corpus, "_scan_affecting_acts", lambda archive, **_: {aid}
    )

    result = acquire_uk_corpus.do_affecting(cast(Any, archive), cast(Any, http), types=None)

    assert result == {"fetched": 0, "failed": 0, "gone": 1}
    assert archive.has(acquire_uk_corpus._missing_enacted_locator(aid))
    assert len(http.calls) == 1


def test_do_affecting_records_fetch_failure_diagnostic(monkeypatch) -> None:
    aid = "ukpga/2010/4"
    archive = _FakeArchive()
    http = _FakeHTTP(
        {
            f"{acquire_uk_corpus._LEG_BASE}/{aid}/enacted/data.xml": 500,
        },
    )
    diagnostics: list[dict[str, object]] = []
    monkeypatch.setattr(
        acquire_uk_corpus, "_scan_affecting_acts", lambda archive, **_: {aid}
    )

    result = acquire_uk_corpus.do_affecting(
        cast(Any, archive),
        cast(Any, http),
        types=None,
        diagnostics_out=diagnostics,
    )

    assert result == {"fetched": 0, "failed": 1, "gone": 0}
    assert diagnostics == [
        {
            "rule_id": "uk_acquire_affecting_enacted_fetch_failed",
            "phase": "acquisition",
            "family": "source_pathology",
            "affecting_act_id": aid,
            "locator": acquire_uk_corpus._missing_enacted_locator(aid),
            "url": f"{acquire_uk_corpus._LEG_BASE}/{aid}/enacted/data.xml",
            "acquisition_status": "error",
            "reason": "http_500",
            "blocking": True,
            "strict_disposition": "block",
            "quirks_disposition": "record",
        }
    ]


def test_do_download_fetches_multiple_choices_leaf_candidates() -> None:
    statute_id = "ukpga/1955/18"
    base = f"{acquire_uk_corpus._LEG_BASE}/{statute_id}"
    enacted_url = f"{base}/enacted/data.xml"
    current_url = f"{base}/data.xml"
    feed_url = (
        f"{acquire_uk_corpus._LEG_BASE}/changes/affected/ukpga/1955/18/"
        "data.feed?results-count=50&sort=modified"
    )
    ambiguity_blob = b"""<div id="content">
    <h1>Multiple Choices</h1>
    <p>The link that you've followed could mean either of the following:</p>
    <a href="/ukpga/Eliz2/3-4/18/enacted">Army Act 1955 (repealed)</a>
    <a href="/ukpga/Eliz2/4-5/18/enacted">Aliens' Employment Act 1955</a>
    </div>"""
    leaf_urls = [
        "https://www.legislation.gov.uk/ukpga/Eliz2/3-4/18/enacted/data.xml",
        "https://www.legislation.gov.uk/ukpga/Eliz2/3-4/18/data.xml",
        "https://www.legislation.gov.uk/ukpga/Eliz2/4-5/18/enacted/data.xml",
        "https://www.legislation.gov.uk/ukpga/Eliz2/4-5/18/data.xml",
    ]
    leaf_xml = b"<Legislation>" + (b"leaf" * 40) + b"</Legislation>"
    archive = _FakeArchive()
    http = _FakeHTTP(
        {
            enacted_url: 300,
            current_url: 300,
            feed_url: 200,
            **{url: 200 for url in leaf_urls},
        },
        data_by_url={
            enacted_url: ambiguity_blob,
            current_url: ambiguity_blob,
            feed_url: (
                b'<feed xmlns:leg="http://www.legislation.gov.uk/namespaces/legislation">'
                b"<leg:totalPages>1</leg:totalPages></feed>"
            ),
            **{url: leaf_xml for url in leaf_urls},
        },
    )

    result = acquire_uk_corpus.do_download(
        {"ukpga": [{"type": "ukpga", "year": "1955", "num": "18"}]},
        cast(Any, archive),
        cast(Any, http),
    )

    assert result == {
        "enacted": 0,
        "current": 0,
        "effects": 1,
        "multiple_choices": 2,
        "candidate_sources": 4,
    }
    assert not archive.has(enacted_url)
    assert not archive.has(current_url)
    for url in leaf_urls:
        assert archive.has(url)


def test_do_download_refetches_cached_multiple_choices_marker_for_candidates() -> None:
    statute_id = "ukpga/1955/18"
    enacted_url = f"{acquire_uk_corpus._LEG_BASE}/{statute_id}/enacted/data.xml"
    leaf_urls = [
        "https://www.legislation.gov.uk/ukpga/Eliz2/3-4/18/enacted/data.xml",
        "https://www.legislation.gov.uk/ukpga/Eliz2/4-5/18/enacted/data.xml",
    ]
    ambiguity_blob = b"""<div id="content">
    <h1>Multiple Choices</h1>
    <p>The link that you've followed could mean either of the following:</p>
    <a href="/ukpga/Eliz2/3-4/18/enacted">Army Act 1955 (repealed)</a>
    <a href="/ukpga/Eliz2/4-5/18/enacted">Aliens' Employment Act 1955</a>
    </div>"""
    leaf_xml = b"<Legislation>" + (b"leaf" * 40) + b"</Legislation>"
    archive = _FakeArchive()
    archive.store(enacted_url, b"HTTP 300 Multiple Choices")
    archive.store_calls.clear()
    http = _FakeHTTP(
        {
            enacted_url: 300,
            **{url: 200 for url in leaf_urls},
        },
        data_by_url={
            enacted_url: ambiguity_blob,
            **{url: leaf_xml for url in leaf_urls},
        },
    )

    result = acquire_uk_corpus.do_download(
        {"ukpga": [{"type": "ukpga", "year": "1955", "num": "18"}]},
        cast(Any, archive),
        cast(Any, http),
        enacted_only=True,
    )

    assert result == {
        "enacted": 0,
        "current": 0,
        "effects": 0,
        "multiple_choices": 1,
        "candidate_sources": 2,
    }
    assert http.calls == [enacted_url, *leaf_urls]
    assert archive.store_calls == [(url, leaf_xml, "xml") for url in leaf_urls]


def test_do_repair_multiple_choices_scans_cached_markers_for_leaf_candidates() -> None:
    statute_id = "ukpga/1955/18"
    current_url = f"{acquire_uk_corpus._LEG_BASE}/{statute_id}/data.xml"
    enacted_url = f"{acquire_uk_corpus._LEG_BASE}/{statute_id}/enacted/data.xml"
    other_url = f"{acquire_uk_corpus._LEG_BASE}/ukpga/1852/1/data.xml"
    leaf_urls = [
        "https://www.legislation.gov.uk/ukpga/Eliz2/3-4/18/enacted/data.xml",
        "https://www.legislation.gov.uk/ukpga/Eliz2/3-4/18/data.xml",
        "https://www.legislation.gov.uk/ukpga/Eliz2/4-5/18/enacted/data.xml",
        "https://www.legislation.gov.uk/ukpga/Eliz2/4-5/18/data.xml",
    ]
    ambiguity_blob = b"""<div id="content">
    <h1>Multiple Choices</h1>
    <p>The link that you've followed could mean either of the following:</p>
    <a href="/ukpga/Eliz2/3-4/18/enacted">Army Act 1955 (repealed)</a>
    <a href="/ukpga/Eliz2/4-5/18/enacted">Aliens' Employment Act 1955</a>
    </div>"""
    leaf_xml = b"<Legislation>" + (b"leaf" * 40) + b"</Legislation>"
    archive = _FakeArchive()
    archive.store(current_url, b"HTTP 300 Multiple Choices")
    archive.store(enacted_url, b"HTTP 300 Multiple Choices")
    archive.store(other_url, b"HTTP 300 Multiple Choices")
    archive.store_calls.clear()
    http = _FakeHTTP(
        {
            current_url: 300,
            enacted_url: 300,
            **{url: 200 for url in leaf_urls},
        },
        data_by_url={
            current_url: ambiguity_blob,
            enacted_url: ambiguity_blob,
            **{url: leaf_xml for url in leaf_urls},
        },
    )

    result = acquire_uk_corpus.do_repair_multiple_choices(
        cast(Any, archive),
        cast(Any, http),
        statute_ids={statute_id},
    )

    assert result == {
        "ambiguous_locators": 2,
        "ambiguous_groups": 1,
        "repaired_locators": 1,
        "candidate_source_urls": 4,
        "candidate_sources_available": 4,
        "candidate_sources": 4,
        "direct_sources": 0,
        "no_candidates": 0,
        "failed": 0,
    }
    assert http.calls == [current_url, *leaf_urls]
    assert archive.store_calls[:4] == [(url, leaf_xml, "xml") for url in leaf_urls]
    assert archive.store_calls[4][0] == acquire_uk_corpus._multiple_choice_manifest_locator(
        current_url.removesuffix("/data.xml")
    )
    assert archive.store_calls[4][2] == "json"


def test_do_repair_multiple_choices_recurses_past_self_linking_candidate() -> None:
    statute_id = "ukpga/Geo5Sess2/13/4"
    current_url = f"{acquire_uk_corpus._LEG_BASE}/{statute_id}/data.xml"
    self_enacted_url = f"{acquire_uk_corpus._LEG_BASE}/{statute_id}/enacted/data.xml"
    leaf_urls = [
        f"{acquire_uk_corpus._LEG_BASE}/ukpga/Geo5/13/4/data.xml",
        f"{acquire_uk_corpus._LEG_BASE}/ukpga/Geo5/13/4/enacted/data.xml",
    ]
    ambiguity_blob = b"""<div id="content">
    <h1>Multiple Choices</h1>
    <p>The link that you've followed could mean either of the following:</p>
    <a href="/ukpga/Geo5Sess2/13/4">Trade Facilities and Loans Guarantee Act 1922</a>
    <a href="/ukpga/Geo5/13/4">Trade Facilities and Loans Guarantee Act 1922</a>
    </div>"""
    leaf_xml = b"<Legislation>" + (b"leaf" * 40) + b"</Legislation>"
    archive = _FakeArchive()
    archive.store(current_url, b"HTTP 300 Multiple Choices")
    archive.store_calls.clear()
    http = _FakeHTTP(
        {
            current_url: 300,
            self_enacted_url: 300,
            **{url: 200 for url in leaf_urls},
        },
        data_by_url={
            current_url: ambiguity_blob,
            self_enacted_url: ambiguity_blob,
            **{url: leaf_xml for url in leaf_urls},
        },
    )

    result = acquire_uk_corpus.do_repair_multiple_choices(
        cast(Any, archive),
        cast(Any, http),
        statute_ids={statute_id},
    )

    assert result == {
        "ambiguous_locators": 1,
        "ambiguous_groups": 1,
        "repaired_locators": 1,
        "candidate_source_urls": 4,
        "candidate_sources_available": 2,
        "candidate_sources": 2,
        "direct_sources": 0,
        "no_candidates": 0,
        "failed": 0,
    }
    assert http.calls == [current_url, self_enacted_url, *leaf_urls]
    assert archive.store_calls[:2] == [(url, leaf_xml, "xml") for url in leaf_urls]
    assert archive.store_calls[2][0] == acquire_uk_corpus._multiple_choice_manifest_locator(
        current_url.removesuffix("/data.xml")
    )
    assert archive.store_calls[2][2] == "json"


def test_do_repair_multiple_choices_reports_already_available_leaf_candidates() -> None:
    statute_id = "ukpga/1955/18"
    current_url = f"{acquire_uk_corpus._LEG_BASE}/{statute_id}/data.xml"
    leaf_urls = [
        "https://www.legislation.gov.uk/ukpga/Eliz2/3-4/18/enacted/data.xml",
        "https://www.legislation.gov.uk/ukpga/Eliz2/3-4/18/data.xml",
        "https://www.legislation.gov.uk/ukpga/Eliz2/4-5/18/enacted/data.xml",
        "https://www.legislation.gov.uk/ukpga/Eliz2/4-5/18/data.xml",
    ]
    ambiguity_blob = b"""<div id="content">
    <h1>Multiple Choices</h1>
    <p>The link that you've followed could mean either of the following:</p>
    <a href="/ukpga/Eliz2/3-4/18/enacted">Army Act 1955 (repealed)</a>
    <a href="/ukpga/Eliz2/4-5/18/enacted">Aliens' Employment Act 1955</a>
    </div>"""
    leaf_xml = b"<Legislation>" + (b"cached-leaf" * 40) + b"</Legislation>"
    archive = _FakeArchive()
    archive.store(current_url, b"HTTP 300 Multiple Choices")
    for url in leaf_urls:
        archive.store(url, leaf_xml)
    archive.store_calls.clear()
    http = _FakeHTTP({current_url: 300}, data_by_url={current_url: ambiguity_blob})

    result = acquire_uk_corpus.do_repair_multiple_choices(
        cast(Any, archive),
        cast(Any, http),
        statute_ids={statute_id},
    )

    assert result == {
        "ambiguous_locators": 1,
        "ambiguous_groups": 1,
        "repaired_locators": 1,
        "candidate_source_urls": 4,
        "candidate_sources_available": 4,
        "candidate_sources": 0,
        "direct_sources": 0,
        "no_candidates": 0,
        "failed": 0,
    }
    assert http.calls == [current_url]
    manifest_locator = acquire_uk_corpus._multiple_choice_manifest_locator(
        current_url.removesuffix("/data.xml")
    )
    assert archive.store_calls == [
        (manifest_locator, archive.get(manifest_locator), "json")
    ]
    manifest = json.loads(cast(bytes, archive.get(manifest_locator)).decode("utf-8"))
    assert manifest["truth_claim"] == "candidate_leaf_witnesses_not_source_selection"
    assert manifest["source_selection_claims"] is False
    assert manifest["replay_claims"] is False
    assert manifest["candidate_source_count"] == 4
    assert manifest["candidate_sources_available"] == 4


def test_multiple_choice_candidate_source_summary_counts_available_leaves() -> None:
    statute_id = "ukpga/1955/18"
    current_url = f"{acquire_uk_corpus._LEG_BASE}/{statute_id}/data.xml"
    leaf_urls = [
        "https://www.legislation.gov.uk/ukpga/Eliz2/3-4/18/enacted/data.xml",
        "https://www.legislation.gov.uk/ukpga/Eliz2/3-4/18/data.xml",
        "https://www.legislation.gov.uk/ukpga/Eliz2/4-5/18/enacted/data.xml",
        "https://www.legislation.gov.uk/ukpga/Eliz2/4-5/18/data.xml",
    ]
    ambiguity_blob = b"""<div id="content">
    <h1>Multiple Choices</h1>
    <p>The link that you've followed could mean either of the following:</p>
    <a href="/ukpga/Eliz2/3-4/18/enacted">Army Act 1955 (repealed)</a>
    <a href="/ukpga/Eliz2/4-5/18/enacted">Aliens' Employment Act 1955</a>
    </div>"""
    leaf_xml = b"<Legislation>" + (b"cached-leaf" * 40) + b"</Legislation>"
    archive = _FakeArchive()
    archive.store(current_url, ambiguity_blob)
    for url in leaf_urls:
        archive.store(url, leaf_xml)

    assert acquire_uk_corpus._multiple_choice_candidate_source_summary(
        cast(Any, archive)
    ) == {
        "ambiguous_locators": 1,
        "ambiguous_groups": 1,
        "groups_with_candidates": 1,
        "candidate_source_urls": 4,
        "candidate_sources_available": 4,
        "groups_fully_available": 1,
        "groups_partially_available": 0,
        "groups_without_available_candidates": 0,
        "groups_without_candidate_urls": 0,
    }


def test_multiple_choice_candidate_source_summary_keeps_partial_gaps_visible() -> None:
    statute_id = "ukpga/Geo5Sess2/13/4"
    current_url = f"{acquire_uk_corpus._LEG_BASE}/{statute_id}/data.xml"
    available_leaf = f"{acquire_uk_corpus._LEG_BASE}/ukpga/Geo5/13/4/data.xml"
    ambiguity_blob = b"""<div id="content">
    <h1>Multiple Choices</h1>
    <p>The link that you've followed could mean either of the following:</p>
    <a href="/ukpga/Geo5Sess2/13/4">Trade Facilities and Loans Guarantee Act 1922</a>
    <a href="/ukpga/Geo5/13/4">Trade Facilities and Loans Guarantee Act 1922</a>
    </div>"""
    archive = _FakeArchive()
    archive.store(current_url, ambiguity_blob)
    archive.store(available_leaf, b"<Legislation>" + (b"leaf" * 40) + b"</Legislation>")

    summary = acquire_uk_corpus._multiple_choice_candidate_source_summary(
        cast(Any, archive)
    )

    assert summary["ambiguous_locators"] == 1
    assert summary["candidate_source_urls"] == 4
    assert summary["candidate_sources_available"] == 1
    assert summary["groups_fully_available"] == 0
    assert summary["groups_partially_available"] == 1
    assert summary["groups_without_available_candidates"] == 0


def test_multiple_choice_candidate_source_summary_uses_manifest_for_short_markers() -> None:
    statute_id = "ukpga/1955/18"
    current_url = f"{acquire_uk_corpus._LEG_BASE}/{statute_id}/data.xml"
    base_locator = current_url.removesuffix("/data.xml")
    leaf_urls = [
        "https://www.legislation.gov.uk/ukpga/Eliz2/3-4/18/enacted/data.xml",
        "https://www.legislation.gov.uk/ukpga/Eliz2/3-4/18/data.xml",
    ]
    leaf_xml = b"<Legislation>" + (b"cached-leaf" * 40) + b"</Legislation>"
    archive = _FakeArchive()
    archive.store(current_url, b"HTTP 300 Multiple Choices")
    for url in leaf_urls:
        archive.store(url, leaf_xml)
    acquire_uk_corpus._store_multiple_choice_manifest(
        cast(Any, archive),
        base_locator=base_locator,
        ambiguity_locators=[current_url],
        candidate_urls=leaf_urls,
    )

    summary = acquire_uk_corpus._multiple_choice_candidate_source_summary(
        cast(Any, archive)
    )

    assert summary["ambiguous_locators"] == 1
    assert summary["candidate_source_urls"] == 2
    assert summary["candidate_sources_available"] == 2
    assert summary["groups_fully_available"] == 1
    assert summary["groups_without_candidate_urls"] == 0


def test_multiple_choice_candidate_source_summary_records_corrupt_manifest() -> None:
    statute_id = "ukpga/1955/19"
    current_url = f"{acquire_uk_corpus._LEG_BASE}/{statute_id}/data.xml"
    base_locator = current_url.removesuffix("/data.xml")
    archive = _FakeArchive()
    archive.store(current_url, b"HTTP 300 Multiple Choices")
    archive.store(
        acquire_uk_corpus._multiple_choice_manifest_locator(base_locator),
        b"{not valid json",
        storage_class="json",
    )
    diagnostics: list[dict[str, object]] = []

    summary = acquire_uk_corpus._multiple_choice_candidate_source_summary(
        cast(Any, archive),
        diagnostics_out=diagnostics,
    )

    assert summary["ambiguous_groups"] == 1
    assert summary["groups_without_candidate_urls"] == 1
    assert len(diagnostics) == 1
    assert diagnostics[0]["rule_id"] == "uk_multiple_choice_manifest_json_rejected"
    assert diagnostics[0]["blocking"] is False
    assert diagnostics[0]["source_preview"] == "{not valid json"


def test_multiple_choice_candidate_source_summary_keeps_valid_manifest_urls_and_records_bad_entries() -> None:
    statute_id = "ukpga/1955/20"
    current_url = f"{acquire_uk_corpus._LEG_BASE}/{statute_id}/data.xml"
    base_locator = current_url.removesuffix("/data.xml")
    candidate_url = (
        "https://www.legislation.gov.uk/ukpga/Eliz2/3-4/20/enacted/data.xml"
    )
    archive = _FakeArchive()
    archive.store(current_url, b"HTTP 300 Multiple Choices")
    archive.store(candidate_url, b"<Legislation>" + (b"leaf" * 40) + b"</Legislation>")
    archive.store(
        acquire_uk_corpus._multiple_choice_manifest_locator(base_locator),
        json.dumps({"candidate_urls": [candidate_url, 17, ""]}).encode(),
        storage_class="json",
    )
    diagnostics: list[dict[str, object]] = []

    summary = acquire_uk_corpus._multiple_choice_candidate_source_summary(
        cast(Any, archive),
        diagnostics_out=diagnostics,
    )

    assert summary["candidate_source_urls"] == 1
    assert summary["candidate_sources_available"] == 1
    assert summary["groups_fully_available"] == 1
    assert [row["candidate_index"] for row in diagnostics] == [1, 2]
    assert all(
        row["rule_id"] == "uk_multiple_choice_manifest_candidate_url_rejected"
        for row in diagnostics
    )


def test_do_repair_multiple_choices_reports_no_candidate_pages() -> None:
    url = f"{acquire_uk_corpus._LEG_BASE}/ukpga/1955/18/data.xml"
    ambiguity_blob = b"""<div id="content">
    <h1>Multiple Choices</h1>
    <p>The link that you've followed could mean either of the following:</p>
    <a href="/search">Advanced Search</a>
    </div>"""
    archive = _FakeArchive()
    archive.store(url, b"HTTP 300 Multiple Choices")
    archive.store_calls.clear()
    http = _FakeHTTP({url: 300}, data_by_url={url: ambiguity_blob})

    result = acquire_uk_corpus.do_repair_multiple_choices(
        cast(Any, archive),
        cast(Any, http),
    )

    assert result == {
        "ambiguous_locators": 1,
        "ambiguous_groups": 1,
        "repaired_locators": 0,
        "candidate_source_urls": 0,
        "candidate_sources_available": 0,
        "candidate_sources": 0,
        "direct_sources": 0,
        "no_candidates": 1,
        "failed": 0,
    }
    assert archive.store_calls == []


def test_do_repair_multiple_choices_stores_direct_xml_when_marker_goes_stale() -> None:
    url = f"{acquire_uk_corpus._LEG_BASE}/ukpga/1859/27/enacted/data.xml"
    direct_xml = b"<Legislation>" + (b"direct" * 40) + b"</Legislation>"
    archive = _FakeArchive()
    archive.store(url, b"HTTP 300 Multiple Choices")
    archive.store_calls.clear()
    http = _FakeHTTP({url: 200}, data_by_url={url: direct_xml})

    result = acquire_uk_corpus.do_repair_multiple_choices(
        cast(Any, archive),
        cast(Any, http),
    )

    assert result == {
        "ambiguous_locators": 1,
        "ambiguous_groups": 1,
        "repaired_locators": 1,
        "candidate_source_urls": 0,
        "candidate_sources_available": 0,
        "candidate_sources": 0,
        "direct_sources": 1,
        "no_candidates": 0,
        "failed": 0,
    }
    assert archive.store_calls == [(url, direct_xml, "xml")]


def test_uk_corpus_all_runs_multiple_choices_repair(monkeypatch) -> None:
    archive = _FakeArchive()
    calls: list[str] = []

    monkeypatch.setattr(acquire_uk_corpus, "_open_archive", lambda _path, **_kwargs: archive)
    monkeypatch.setattr(
        acquire_uk_corpus,
        "run_acquire",
        lambda *_args, **_kwargs: calls.append("acquire"),
    )
    monkeypatch.setattr(
        acquire_uk_corpus,
        "run_affecting",
        lambda *_args, **_kwargs: calls.append("affecting"),
    )
    monkeypatch.setattr(
        acquire_uk_corpus,
        "run_refresh",
        lambda *_args, **_kwargs: calls.append("refresh"),
    )
    monkeypatch.setattr(
        acquire_uk_corpus,
        "run_repair_multiple_choices",
        lambda *_args, **_kwargs: calls.append("repair-multiple-choices"),
    )

    acquire_uk_corpus.main(
        SimpleNamespace(
            uk_corpus_command="all",
            db=".tmp/uk.farchive",
            types=["ukpga"],
            enacted_only=False,
            delay=0,
            affecting_types=None,
            events_jsonl=None,
            statute=[],
            force_refresh=False,
            limit=0,
        )
    )

    assert calls == ["acquire", "affecting", "refresh", "repair-multiple-choices"]


def test_uk_corpus_stats_does_not_create_missing_archive(tmp_path) -> None:
    missing_archive = tmp_path / "unused"

    try:
        acquire_uk_corpus.main(
            SimpleNamespace(
                uk_corpus_command="stats",
                db=str(missing_archive),
            )
        )
    except SystemExit as exc:
        assert exc.code == f"ERROR: archive not found: {missing_archive}"
    else:
        raise AssertionError("missing stats archive should fail")

    assert not missing_archive.exists()


def test_uk_corpus_writable_archive_rejects_extensionless_creation(tmp_path) -> None:
    missing_archive = tmp_path / "unused"

    try:
        acquire_uk_corpus._open_archive(missing_archive, readonly=False)
    except ValueError as exc:
        assert "refusing to create extensionless farchive destination" in str(exc)
    else:
        raise AssertionError("extensionless writable farchive path should fail")

    assert not missing_archive.exists()


def test_do_refresh_can_force_one_statute_current_and_effects() -> None:
    sid = "ukpga/2020/17"
    current_url = f"{acquire_uk_corpus._LEG_BASE}/{sid}/data.xml"
    feed_url = (
        f"{acquire_uk_corpus._LEG_BASE}/changes/affected/ukpga/2020/17/"
        "data.feed?results-count=50&sort=modified"
    )
    feed_page_2_url = f"{feed_url}&page=2"
    feed = (
        b'<feed xmlns:ukm="http://www.legislation.gov.uk/namespaces/legislation">'
        b"<ukm:totalPages>2</ukm:totalPages>"
        b"</feed>"
    )
    archive = _FakeArchive()
    archive.store(current_url, b"<xml>" + b"old" * 30 + b"</xml>")
    http = _FakeHTTP(
        {
            current_url: 200,
            feed_url: 200,
            feed_page_2_url: 200,
        },
        data_by_url={
            current_url: b"<xml>" + b"new" * 30 + b"</xml>",
            feed_url: feed,
            feed_page_2_url: b"<feed>page2</feed>",
        },
    )
    archive.store_calls.clear()

    result = acquire_uk_corpus.do_refresh(
        cast(Any, archive),
        cast(Any, http),
        statute_ids={sid},
        force=True,
    )

    assert result == {"current": 1, "effects": 1}
    assert http.calls == [current_url, feed_url, feed_page_2_url]
    assert archive.store_calls == [
        (current_url, b"<xml>" + b"new" * 30 + b"</xml>", "xml"),
        (feed_url, feed, "xml"),
        (feed_page_2_url, b"<feed>page2</feed>", "xml"),
    ]


def test_do_refresh_without_statutes_reuses_complete_effects_pager() -> None:
    sid = "ukpga/2020/21"
    current_url = f"{acquire_uk_corpus._LEG_BASE}/{sid}/data.xml"
    feed_url = (
        f"{acquire_uk_corpus._LEG_BASE}/changes/affected/{sid}/"
        "data.feed?results-count=50&sort=modified"
    )
    feed_page_2_url = f"{feed_url}&page=2"
    feed = (
        b'<feed xmlns:leg="http://www.legislation.gov.uk/namespaces/legislation">'
        b"<leg:totalPages>2</leg:totalPages></feed>"
    )
    class _PatternArchive(_FakeArchive):
        def locators(self, _pattern: str) -> list[str]:
            if _pattern == "%/data.xml":
                return sorted(url for url in self._data if url.endswith("/data.xml"))
            if _pattern == "%/data.feed%":
                return sorted(url for url in self._data if "/data.feed" in url)
            return super().locators(_pattern)

    archive = _PatternArchive()
    archive.store(current_url, b"<Legislation>" + b"old" * 40 + b"</Legislation>")
    archive.store(
        feed_url,
        b'<feed xmlns:leg="http://www.legislation.gov.uk/namespaces/legislation">'
        b"<leg:totalPages>1</leg:totalPages></feed>",
    )
    archive.store(feed_page_2_url, b"<feed>old-page-2</feed>")
    archive.store_calls.clear()
    http = _FakeHTTP(
        {current_url: 200, feed_url: 200, feed_page_2_url: 200},
        data_by_url={
            current_url: b"<Legislation>" + b"new" * 40 + b"</Legislation>",
            feed_url: feed,
            feed_page_2_url: b"<feed>new-page-2</feed>",
        },
    )

    result = acquire_uk_corpus.do_refresh(
        cast(Any, archive),
        cast(Any, http),
        force=True,
    )

    assert result == {"current": 1, "effects": 1}
    assert http.calls == [current_url, feed_url, feed_page_2_url]
    assert archive.store_calls == [
        (current_url, b"<Legislation>" + b"new" * 40 + b"</Legislation>", "xml"),
        (feed_url, feed, "xml"),
        (feed_page_2_url, b"<feed>new-page-2</feed>", "xml"),
    ]


def test_effect_feed_locator_parser_rejects_unowned_shapes() -> None:
    with pytest.raises(ValueError, match="invalid UK effects-feed locator"):
        acquire_uk_corpus._statute_id_from_effect_feed_locator(
            f"{acquire_uk_corpus._LEG_BASE}/changes/affected/ukpga/2020/21/data.feed/extra"
        )


def test_fetch_effects_pages_rejects_missing_page_instead_of_returning_partial_success() -> None:
    act_type, year, number = "ukpga", "2020", "17"
    feed_url = (
        f"{acquire_uk_corpus._LEG_BASE}/changes/affected/{act_type}/{year}/{number}/"
        "data.feed?results-count=50&sort=modified"
    )
    page_two_url = f"{feed_url}&page=2"
    feed = (
        b'<feed xmlns:leg="http://www.legislation.gov.uk/namespaces/legislation">'
        b"<leg:totalPages>2</leg:totalPages></feed>"
    )
    archive = _FakeArchive()
    http = _FakeHTTP(
        {feed_url: 200, page_two_url: 503},
        data_by_url={feed_url: feed},
    )

    with pytest.raises(acquire_uk_corpus.UKEffectsPaginationError) as caught:
        acquire_uk_corpus._fetch_effects_pages(
            act_type,
            year,
            number,
            cast(Any, archive),
            cast(Any, http),
            force=True,
        )

    assert caught.value.failure == acquire_uk_corpus.UKEffectsPaginationFailure(
        statute_id="ukpga/2020/17",
        page=2,
        url=page_two_url,
        reason="page_payload_unavailable",
        http_status=503,
        fetched_pages=(1,),
    )
    # Non-empty generations publish atomically: a later-page failure must not
    # leave a newly fetched page-one prefix that can be mistaken for a complete
    # feed.  An already valid prior generation would remain untouched.
    assert not archive.has(feed_url)
    assert not archive.has(page_two_url)


def test_fetch_effects_pages_preserves_prior_generation_on_later_page_failure() -> None:
    act_type, year, number = "ukpga", "2020", "20"
    feed_url = (
        f"{acquire_uk_corpus._LEG_BASE}/changes/affected/{act_type}/{year}/{number}/"
        "data.feed?results-count=50&sort=modified"
    )
    page_two_url = f"{feed_url}&page=2"
    prior_feed = (
        b'<feed xmlns:leg="http://www.legislation.gov.uk/namespaces/legislation">'
        b"<leg:totalPages>1</leg:totalPages></feed>"
    )
    refreshed_feed = (
        b'<feed xmlns:leg="http://www.legislation.gov.uk/namespaces/legislation">'
        b"<leg:totalPages>2</leg:totalPages></feed>"
    )
    archive = _FakeArchive()
    archive.store(feed_url, prior_feed)
    archive.store_calls.clear()
    http = _FakeHTTP(
        {feed_url: 200, page_two_url: 503},
        data_by_url={feed_url: refreshed_feed},
    )

    with pytest.raises(acquire_uk_corpus.UKEffectsPaginationError):
        acquire_uk_corpus._fetch_effects_pages(
            act_type,
            year,
            number,
            cast(Any, archive),
            cast(Any, http),
            force=True,
        )

    assert archive.get(feed_url) == prior_feed
    assert not archive.has(page_two_url)
    assert archive.store_calls == []


def test_fetch_effects_pages_rejects_well_formed_non_feed_later_page() -> None:
    act_type, year, number = "ukpga", "2020", "19"
    feed_url = (
        f"{acquire_uk_corpus._LEG_BASE}/changes/affected/{act_type}/{year}/{number}/"
        "data.feed?results-count=50&sort=modified"
    )
    page_two_url = f"{feed_url}&page=2"
    feed = (
        b'<feed xmlns:leg="http://www.legislation.gov.uk/namespaces/legislation">'
        b"<leg:totalPages>2</leg:totalPages></feed>"
    )
    archive = _FakeArchive()
    http = _FakeHTTP(
        {feed_url: 200, page_two_url: 200},
        data_by_url={
            feed_url: feed,
            page_two_url: b"<html><body>temporary error</body></html>",
        },
    )

    with pytest.raises(acquire_uk_corpus.UKEffectsPaginationError) as caught:
        acquire_uk_corpus._fetch_effects_pages(
            act_type,
            year,
            number,
            cast(Any, archive),
            cast(Any, http),
            force=True,
        )

    assert caught.value.failure == acquire_uk_corpus.UKEffectsPaginationFailure(
        statute_id="ukpga/2020/19",
        page=2,
        url=page_two_url,
        reason="page_root_not_feed",
        http_status=200,
        fetched_pages=(1,),
    )
    assert not archive.has(feed_url)
    assert not archive.has(page_two_url)


def test_fetch_effects_pages_rejects_invalid_cached_later_page() -> None:
    act_type, year, number = "ukpga", "2020", "22"
    feed_url = (
        f"{acquire_uk_corpus._LEG_BASE}/changes/affected/{act_type}/{year}/{number}/"
        "data.feed?results-count=50&sort=modified"
    )
    page_two_url = f"{feed_url}&page=2"
    feed = (
        b'<feed xmlns:leg="http://www.legislation.gov.uk/namespaces/legislation">'
        b"<leg:totalPages>2</leg:totalPages></feed>"
    )
    archive = _FakeArchive()
    archive.store(feed_url, feed)
    archive.store(page_two_url, b"<html><body>cached error</body></html>")
    archive.store_calls.clear()

    with pytest.raises(acquire_uk_corpus.UKEffectsPaginationError) as caught:
        acquire_uk_corpus._fetch_effects_pages(
            act_type,
            year,
            number,
            cast(Any, archive),
            cast(Any, _FakeHTTP({})),
        )

    assert caught.value.failure == acquire_uk_corpus.UKEffectsPaginationFailure(
        statute_id="ukpga/2020/22",
        page=2,
        url=page_two_url,
        reason="page_root_not_feed",
        http_status=None,
        fetched_pages=(1,),
    )
    assert archive.get(feed_url) == feed
    assert archive.get(page_two_url) == b"<html><body>cached error</body></html>"
    assert archive.store_calls == []


def test_fetch_effects_pages_accepts_source_proved_empty_feed() -> None:
    act_type, year, number = "ukpga", "2026", "27"
    feed_url = (
        f"{acquire_uk_corpus._LEG_BASE}/changes/affected/{act_type}/{year}/{number}/"
        "data.feed?results-count=50&sort=modified"
    )
    feed = (
        b'<feed xmlns="http://www.w3.org/2005/Atom" '
        b'xmlns:leg="http://www.legislation.gov.uk/namespaces/legislation" '
        b'xmlns:openSearch="http://a9.com/-/spec/opensearch/1.1/">'
        b"<leg:totalPages>0</leg:totalPages>"
        b"<openSearch:totalResults>0</openSearch:totalResults>"
        b"</feed>"
    )
    archive = _FakeArchive()
    http = _FakeHTTP({feed_url: 200}, data_by_url={feed_url: feed})
    empty_feeds: list[acquire_uk_corpus.UKEffectsEmptyFeed] = []

    assert (
        acquire_uk_corpus._fetch_effects_pages(
            act_type,
            year,
            number,
            cast(Any, archive),
            cast(Any, http),
            force=True,
            empty_feeds_out=empty_feeds,
        )
        == 0
    )
    assert http.calls == [feed_url]
    assert archive.has(feed_url)
    assert empty_feeds == [
        acquire_uk_corpus.UKEffectsEmptyFeed(
            statute_id="ukpga/2026/27",
            url=feed_url,
            http_status=200,
            total_pages=0,
            total_results=0,
            entry_count=0,
        )
    ]


def test_fetch_effects_pages_rejects_zero_page_feed_with_entries() -> None:
    act_type, year, number = "ukpga", "2026", "28"
    feed_url = (
        f"{acquire_uk_corpus._LEG_BASE}/changes/affected/{act_type}/{year}/{number}/"
        "data.feed?results-count=50&sort=modified"
    )
    feed = (
        b'<feed xmlns="http://www.w3.org/2005/Atom" '
        b'xmlns:leg="http://www.legislation.gov.uk/namespaces/legislation">'
        b"<leg:totalPages>0</leg:totalPages><entry/></feed>"
    )
    archive = _FakeArchive()
    http = _FakeHTTP({feed_url: 200}, data_by_url={feed_url: feed})

    with pytest.raises(acquire_uk_corpus.UKEffectsPaginationError) as caught:
        acquire_uk_corpus._fetch_effects_pages(
            act_type,
            year,
            number,
            cast(Any, archive),
            cast(Any, http),
            force=True,
        )

    assert caught.value.failure.reason == "page_total_pages_zero_with_entries"
    assert not archive.has(feed_url)


def test_do_download_records_empty_effects_feed_without_counting_effects() -> None:
    statute_id = "ukpga/2026/27"
    feed_url = (
        f"{acquire_uk_corpus._LEG_BASE}/changes/affected/{statute_id}/"
        "data.feed?results-count=50&sort=modified"
    )
    feed = (
        b'<feed xmlns="http://www.w3.org/2005/Atom" '
        b'xmlns:leg="http://www.legislation.gov.uk/namespaces/legislation" '
        b'xmlns:openSearch="http://a9.com/-/spec/opensearch/1.1/">'
        b"<leg:totalPages>0</leg:totalPages>"
        b"<openSearch:totalResults>0</openSearch:totalResults>"
        b"</feed>"
    )
    archive = _FakeArchive()
    base = f"{acquire_uk_corpus._LEG_BASE}/{statute_id}"
    http = _FakeHTTP(
        {
            f"{base}/enacted/data.xml": 404,
            f"{base}/data.xml": 404,
            feed_url: 200,
        },
        data_by_url={feed_url: feed},
    )
    empty_feeds: list[acquire_uk_corpus.UKEffectsEmptyFeed] = []

    result = acquire_uk_corpus.do_download(
        {"ukpga": [{"type": "ukpga", "year": "2026", "num": "27"}]},
        cast(Any, archive),
        cast(Any, http),
        empty_effects_out=empty_feeds,
    )

    assert result == {
        "enacted": 0,
        "current": 0,
        "effects": 0,
        "multiple_choices": 0,
        "candidate_sources": 0,
    }
    assert http.calls == [f"{base}/enacted/data.xml", f"{base}/data.xml", feed_url]
    assert archive.has(feed_url)
    assert len(empty_feeds) == 1
    assert empty_feeds[0].statute_id == statute_id


def test_fetch_effects_pages_rejects_malformed_first_page_without_caching_it() -> None:
    act_type, year, number = "ukpga", "2020", "18"
    feed_url = (
        f"{acquire_uk_corpus._LEG_BASE}/changes/affected/{act_type}/{year}/{number}/"
        "data.feed?results-count=50&sort=modified"
    )
    archive = _FakeArchive()
    http = _FakeHTTP(
        {feed_url: 200},
        data_by_url={feed_url: b"<feed>broken"},
    )

    with pytest.raises(acquire_uk_corpus.UKEffectsPaginationError) as caught:
        acquire_uk_corpus._fetch_effects_pages(
            act_type,
            year,
            number,
            cast(Any, archive),
            cast(Any, http),
            force=True,
        )

    assert caught.value.failure.reason.startswith("page_xml_parse_failed:")
    assert not archive.has(feed_url)


def test_main_targeted_refresh_skips_corpus_enumeration(monkeypatch, tmp_path, capsys) -> None:
    calls: dict[str, object] = {}

    class FakeArchive:
        def __init__(self, *_args: object, **_kwargs: object) -> None:
            pass

        def stats(self) -> object:
            return SimpleNamespace(locator_count=3, total_stored_bytes=1234)

        def close(self) -> None:
            calls["closed"] = True

    def fake_do_refresh(
        _archive: object,
        _http: object,
        *,
        statute_ids: set[str] | None,
        force: bool,
        empty_effects_out: list[object] | None,
    ) -> dict[str, int]:
        calls["statute_ids"] = statute_ids
        calls["force"] = force
        assert empty_effects_out == []
        return {"current": 1, "effects": 1}

    def fail_enumerate(*_args: object, **_kwargs: object) -> list[dict[str, str]]:
        raise AssertionError("targeted refresh must not enumerate corpus CSV feeds")

    monkeypatch.setattr(acquire_uk_corpus, "Farchive", FakeArchive)
    monkeypatch.setattr(acquire_uk_corpus, "_HTTP", lambda delay: object())
    monkeypatch.setattr(acquire_uk_corpus, "do_refresh", fake_do_refresh)
    monkeypatch.setattr(acquire_uk_corpus, "_enumerate_type", fail_enumerate)

    args = SimpleNamespace(
        uk_corpus_command="refresh",
        db=str(tmp_path / "uk.farchive"),
        statute=["ukpga/2020/17"],
        force_refresh=True,
        delay=0.0,
    )
    acquire_uk_corpus.main(args)

    assert calls == {
        "statute_ids": {"ukpga/2020/17"},
        "force": True,
        "closed": True,
    }
    out = capsys.readouterr().out
    assert "[refresh] mutable resources" in out
    assert "current+1  effects+1" in out


def test_decode_content_encoding_gzip_roundtrip() -> None:
    import gzip

    xml = b"<Legislation><Body/></Legislation>"
    body = gzip.compress(xml)
    assert acquire_uk_corpus._decode_content_encoding(body, "gzip") == xml


def test_decode_content_encoding_deflate_zlib_and_raw() -> None:
    import zlib

    xml = b"<Legislation/>"
    assert acquire_uk_corpus._decode_content_encoding(zlib.compress(xml), "deflate") == xml
    raw = zlib.compressobj(wbits=-zlib.MAX_WBITS)
    raw_deflate = raw.compress(xml) + raw.flush()
    assert acquire_uk_corpus._decode_content_encoding(raw_deflate, "deflate") == xml


def test_decode_content_encoding_identity_passthrough() -> None:
    xml = b"<Legislation/>"
    assert acquire_uk_corpus._decode_content_encoding(xml, None) == xml
    assert acquire_uk_corpus._decode_content_encoding(xml, "identity") == xml
    assert acquire_uk_corpus._decode_content_encoding(xml, "") == xml


def test_is_storable_xml_accepts_xml_rejects_gzip() -> None:
    assert acquire_uk_corpus._is_storable_xml(b"<Legislation/>")
    assert acquire_uk_corpus._is_storable_xml(b"\xef\xbb\xbf  \n<Legislation/>")  # BOM + ws
    assert acquire_uk_corpus._is_storable_xml(b"<?xml version='1.0'?><x/>")
    assert not acquire_uk_corpus._is_storable_xml(b"\x1f\x8b\x08\x00rest")  # gzip magic
    assert not acquire_uk_corpus._is_storable_xml(b"\x78\x9crest")  # zlib magic
    assert not acquire_uk_corpus._is_storable_xml(b"<!DOCTYPE html><html></html>")
    assert not acquire_uk_corpus._is_storable_xml(b"  <html><body>error</body></html>")
    assert not acquire_uk_corpus._is_storable_xml(b"<!doctype html>error".replace(b"<!d", b"err"))


def test_store_if_new_refuses_gzip_payload() -> None:
    ar = cast(Any, _FakeArchive())
    stored = acquire_uk_corpus._store_if_new(ar, "u", b"\x1f\x8b\x08\x00gzipbytes", "xml")
    assert stored is False
    assert ar.store_calls == []
    # a valid XML payload is stored
    assert acquire_uk_corpus._store_if_new(ar, "u", b"<Legislation/>", "xml") is True
    assert len(ar.store_calls) == 1


def test_source_xml_fetch_rejects_malformed_xml_and_invalidates_cached_copy() -> None:
    malformed = b"<Legislation>" + (b"truncated" * 20)
    assert acquire_uk_corpus._source_xml_fetch_error(malformed, 200) == "xml_parse_error"

    archive = _FakeArchive()
    url = f"{acquire_uk_corpus._LEG_BASE}/ukpga/2020/17/data.xml"
    archive.store(url, malformed)
    assert acquire_uk_corpus._cached_source_xml_status(cast(Any, archive), url) is acquire_uk_corpus.UKSourceStatus.ABSENT

    html_url = f"{acquire_uk_corpus._LEG_BASE}/ukpga/2020/18/data.xml"
    archive.store(html_url, b"<html><body>temporary error</body></html>" + (b"x" * 100))
    assert acquire_uk_corpus._cached_source_xml_status(cast(Any, archive), html_url) is acquire_uk_corpus.UKSourceStatus.ABSENT


def test_do_download_reacquires_malformed_fresh_current_source() -> None:
    statute_id = "ukpga/2020/17"
    base = f"{acquire_uk_corpus._LEG_BASE}/{statute_id}"
    enacted_url = f"{base}/enacted/data.xml"
    current_url = f"{base}/data.xml"
    effects_url = (
        f"{acquire_uk_corpus._LEG_BASE}/changes/affected/{statute_id}/"
        "data.feed?results-count=50&sort=modified"
    )
    malformed = b"<Legislation>" + (b"truncated" * 20)
    valid = b"<Legislation><Body>" + (b"x" * 128) + b"</Body></Legislation>"
    empty_feed = (
        b'<feed xmlns="http://www.w3.org/2005/Atom" '
        b'xmlns:leg="http://www.legislation.gov.uk/namespaces/legislation" '
        b'xmlns:openSearch="http://a9.com/-/spec/opensearch/1.1/">'
        b"<leg:totalPages>0</leg:totalPages>"
        b"<openSearch:totalResults>0</openSearch:totalResults></feed>"
    )
    archive = _FakeArchive()
    archive.store(current_url, malformed)
    archive.store_calls.clear()
    http = _FakeHTTP(
        {
            enacted_url: 200,
            current_url: 200,
            effects_url: 200,
        },
        data_by_url={
            enacted_url: valid,
            current_url: valid,
            effects_url: empty_feed,
        },
    )

    result = acquire_uk_corpus.do_download(
        {"ukpga": [{"type": "ukpga", "year": "2020", "num": "17"}]},
        cast(Any, archive),
        cast(Any, http),
    )

    assert result["enacted"] == 1
    assert result["current"] == 1
    assert result["effects"] == 0
    assert http.calls == [enacted_url, current_url, effects_url]
    assert archive.get(current_url) == valid
