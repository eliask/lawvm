"""uk_corpus.py — native ``lawvm uk-corpus`` acquisition and curation.

Acquires the UK legislation corpus into a Farchive. Single, fully resumable,
idempotent pipeline: only fetches what is missing or stale. This is the native
CLI home for UK corpus sync (harmonized with ``ee-corpus`` and ``nz-corpus``),
reachable as ``lawvm uk-corpus <subcommand>``.

Subcommands (``lawvm uk-corpus <sub>``):
  acquire    enumerate primary acts via CSV and download enacted/current/effects
  affecting  fetch enacted XML for affecting acts discovered in effects feeds
  refresh    re-fetch mutable resources (current XML + effects feeds) if stale
  repair-multiple-choices
             resolve cached Multiple Choices markers into leaf source locators
  stats      archive summary
  train-dict / repack   compression maintenance
  all        acquire + affecting + refresh + repair-multiple-choices

Immutability model:
  Enacted/affecting XML  IMMUTABLE  store once (skip if digest present)
  Current XML / effects  SLOW (TTL) re-fetch if last_confirmed > TTL
  CSV enumeration        EPHEMERAL  fetch on demand, never stored

Rate limiting: default 0.3 s between requests; HTTP 429 → backoff (respects
Retry-After); 404/410 → recorded permanent miss, never retried.
"""
import csv
import functools
import hashlib
import io
import json
import gzip
import re
import sys
import time
import xml.etree.ElementTree as ET
import zlib
from collections import Counter
from dataclasses import dataclass
from pathlib import Path
from typing import Any, NoReturn
from collections.abc import Iterable
from urllib.parse import urlsplit
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen

from farchive import CompressionPolicy, Farchive

from lawvm.corpus_store import validate_farchive_create_path
from lawvm.core.http_identity import LAWVM_USER_AGENT
from lawvm.core.regex_safety import compile_classifier_regex
from lawvm.uk_legislation.source_state import (
    UKSourceStatus,
    classify_uk_statute_xml_acquisition,
    fetch_uk_multiple_choice_candidate_sources,
    uk_multiple_choice_candidate_data_urls,
)
from lawvm.core.quirks_disposition import QuirksDisposition

_LEG_BASE = "https://www.legislation.gov.uk"
_USER_AGENT = LAWVM_USER_AGENT

# Primary act types (enumerated via CSV feeds)
PRIMARY_TYPES = ["ukpga", "asp", "asc", "nia", "eur"]

# Secondary types that appear as affecting acts in effects feeds
SECONDARY_TYPES = frozenset(
    [
        "ukpga", "uksi", "asp", "asc", "nia", "nisi", "ssi", "wsi", "mnia",
        "apni", "ukci", "eur", "ukla", "anaw", "nisr", "mwa", "eudn",
    ]
)

_DEFAULT_DELAY = 0.3  # seconds between requests
# The legislation.gov.uk CSV endpoint intermittently stalls or returns 5xx for
# 500-row windows (most visibly on the EUR feed).  Keep the normal request
# bounded to the responsive 100-row shape and retain a smaller, independently
# complete recovery window.  Pagination is row-count driven, so this changes
# transport granularity only; it cannot make a partial manifest look complete.
_CSV_PAGE_SIZE = 100
_CSV_FALLBACK_PAGE_SIZE = 50
_MAX_RETRIES = 3
_RETRYABLE_STATUS = {429, 500, 502, 503, 504}

_TTL_CURRENT = 300 * 86400  # ~30 days
_TTL_EFFECTS = 300 * 86400

_DEFAULT_ARCHIVE = Path(__file__).resolve().parents[3] / "data" / "uk_legislation.farchive"
UKActRow = dict[str, str]
_UK_CSV_UNESCAPED_TITLE_QUOTE_REPAIR_RULE_ID = (
    "uk_corpus_csv_unescaped_title_quote_repair"
)
_UK_EFFECTS_EMPTY_FEED_RULE_ID = "uk_effects_feed_explicit_empty"
_UK_MULTIPLE_CHOICE_MANIFEST_FAMILY = "source_pathology"

@dataclass(frozen=True, slots=True)
class UKCorpusEnumerationFailure:
    """Evidence for a corpus CSV enumeration that could not be completed.

    A partial CSV walk is not a valid corpus manifest: treating a transport
    failure or malformed page as the end of pagination silently narrows the
    legal source universe.  Keep the load-bearing acquisition context on the
    typed failure so callers can report or retry it without re-running the
    crawl (AGENTS.md \u00a71.10 and \u00a72.7).
    """

    act_type: str
    page: int
    url: str
    reason: str
    http_status: int | None
    partial_count: int


@dataclass(frozen=True, slots=True)
class UKCorpusEnumerationFallback:
    """Witness for a bounded smaller-page recovery during CSV enumeration.

    The legislation.gov.uk CSV endpoint has returned transient/internal errors
    for a particular 500-row window while serving the same rows through
    smaller page sizes. Keep that transport recovery explicit: it is a source
    acquisition observation, not permission to treat a partial manifest as
    complete.
    """

    act_type: str
    failed_page: int
    primary_page_size: int
    fallback_page_size: int
    fallback_pages: tuple[int, ...]
    partial_count: int


@dataclass(frozen=True, slots=True)
class UKCorpusEnumerationRepair:
    """Witness for one bounded repair of a malformed CSV title field.

    The legislation.gov.uk export has emitted literal quotes inside a quoted
    title without CSV escaping.  The row remains identifiable by its ID and a
    unique YEAR/NUMBER pair; the parser rejoins only the extra title fragments
    and preserves the repair as acquisition evidence.
    """

    act_type: str
    page: int
    row_index: int
    url: str
    rule_id: str
    source_id: str
    extra_field_count: int
    title_fragment_count: int


class UKCorpusEnumerationError(RuntimeError):
    """Raised when a UK act-type CSV enumeration is not source-complete."""

    def __init__(self, failure: UKCorpusEnumerationFailure) -> None:
        self.failure = failure
        status = (
            f"http_status={failure.http_status}"
            if failure.http_status is not None
            else "http_status=unknown"
        )
        super().__init__(
            "UK corpus enumeration incomplete: "
            f"type={failure.act_type!r} page={failure.page} "
            f"partial_count={failure.partial_count} {status} "
            f"reason={failure.reason}; url={failure.url}"
        )


@dataclass(frozen=True, slots=True)
class UKEffectsPaginationFailure:
    """Evidence for an incomplete effects-feed page chain."""

    statute_id: str
    page: int
    url: str
    reason: str
    http_status: int | None
    fetched_pages: tuple[int, ...]


@dataclass(frozen=True, slots=True)
class UKEffectsEmptyFeed:
    """Witness for an effects feed whose source explicitly has no pages.

    legislation.gov.uk uses ``totalPages=0`` for a valid feed with no affected
    provisions.  That is a complete source result, not a missing page.  Keep
    the source locator and the parsed empty-result shape so accepting it never
    becomes a silent pagination shortcut.
    """

    statute_id: str
    url: str
    http_status: int | None
    total_pages: int
    total_results: int | None
    entry_count: int
    rule_id: str = _UK_EFFECTS_EMPTY_FEED_RULE_ID


class UKEffectsPaginationError(RuntimeError):
    """Raised when an effects feed cannot be proved page-complete."""

    def __init__(self, failure: UKEffectsPaginationFailure) -> None:
        self.failure = failure
        status = (
            f"http_status={failure.http_status}"
            if failure.http_status is not None
            else "http_status=unknown"
        )
        super().__init__(
            "UK effects pagination incomplete: "
            f"statute_id={failure.statute_id!r} page={failure.page} "
            f"fetched_pages={failure.fetched_pages} {status} "
            f"reason={failure.reason}; url={failure.url}"
        )


def _missing_enacted_locator(act_id: str) -> str:
    """Negative-cache locator for permanently missing affecting-act enacted XML."""
    return f"leg://missing/uk/{act_id}/enacted/data.xml"


def _affecting_acquisition_event(
    *, affecting_act_id: str, url: str, acquisition_status: str, rule_id: str, reason: str, blocking: bool
) -> dict[str, object]:
    return {
        "rule_id": rule_id,
        "phase": "acquisition",
        "family": "source_pathology",
        "affecting_act_id": affecting_act_id,
        "locator": _missing_enacted_locator(affecting_act_id),
        "url": url,
        "acquisition_status": acquisition_status,
        "reason": reason,
        "blocking": blocking,
        "strict_disposition": "block" if blocking else "record",
        "quirks_disposition": QuirksDisposition.RECORD,
    }


def _affecting_feed_scan_event(
    *,
    locator: str,
    rule_id: str,
    reason: str,
    blocking: bool,
    **detail: object,
) -> dict[str, object]:
    """Build one typed receipt for a cached effects-feed scan residual.

    The affecting-act scanner is an acquisition coverage sensor, not a replay
    parser. A feed row it cannot safely route must remain visible as a source
    pathology instead of disappearing from the affecting-act worklist.
    """
    return {
        "rule_id": rule_id,
        "phase": "acquisition",
        "family": "source_pathology",
        "locator": locator,
        "acquisition_status": "scan_rejected",
        "reason": reason,
        "blocking": blocking,
        "strict_disposition": "block" if blocking else "record",
        "quirks_disposition": QuirksDisposition.RECORD,
        **detail,
    }


def _record_affecting_feed_scan_event(
    diagnostics_out: list[dict[str, object]] | None,
    event: dict[str, object],
) -> None:
    if diagnostics_out is not None:
        diagnostics_out.append(event)
        return
    # ``do_stats`` has no JSONL sink. Keep scan failures audible there too;
    # omitting the receipt must never make the coverage sensor look complete.
    print(
        "  [source-frontier] affecting-feed scan residual: "
        f"rule={event.get('rule_id', '')} locator={event.get('locator', '')}",
        file=sys.stderr,
    )


def _affecting_statute_id_from_uri(uri: str) -> str | None:
    """Extract a validated calendar- or regnal-year statute id from a URI."""
    path = "/" + urlsplit(str(uri or "")).path.lstrip("/")
    calendar = re.search(
        r"/(?P<act_type>[a-z]+)/(?P<year>\d{4})/(?P<number>\d+)(?:/|$)",
        path,
        flags=re.IGNORECASE,
    )
    if calendar is not None:
        act_type = calendar.group("act_type").lower()
        return f"{act_type}/{calendar.group('year')}/{calendar.group('number')}"
    regnal = re.search(
        r"/(?P<act_type>[a-z]+)/(?P<monarch>[A-Z][A-Za-z0-9]*)/"
        r"(?P<regnal_years>\d+(?:-\d+)?)/(?P<number>\d+)(?:/|$)",
        path,
    )
    if regnal is None:
        return None
    return (
        f"{regnal.group('act_type').lower()}/{regnal.group('monarch')}/"
        f"{regnal.group('regnal_years')}/{regnal.group('number')}"
    )


def _decode_content_encoding(data: bytes, content_encoding: str | None) -> bytes:
    """Decompress an HTTP body per its ``Content-Encoding``.

    We advertise ``Accept-Encoding: gzip, deflate``, so the server may return a
    compressed body.  ``urllib`` does not auto-decompress, so the raw bytes must
    be decoded before they are stored — otherwise the archive holds gzip bytes
    that no XML parser can read (a corpus-corruption bug).
    """
    encoding = (content_encoding or "").strip().lower()
    if not encoding or encoding == "identity":
        return data
    if encoding == "gzip":
        return gzip.decompress(data)
    if encoding == "deflate":
        try:
            return zlib.decompress(data)
        except zlib.error:
            return zlib.decompress(data, -zlib.MAX_WBITS)
    return data


def _is_storable_xml(data: bytes) -> bool:
    """True if *data* looks like XML text (not gzip/zlib bytes or an error page).

    A defensive guard against the corpus-corruption class where a compressed or
    non-XML body reaches the archive under an ``xml`` storage class.  Real
    legislation XML begins with ``<`` after an optional BOM/whitespace; gzip
    (``1f 8b``) and zlib (``78 xx``) bodies do not.
    """
    head = data.lstrip(b"\xef\xbb\xbf \t\r\n")
    lower_head = head[:64].lower()
    if lower_head.startswith((b"<!doctype html", b"<html")):
        return False
    return head[:1] == b"<"


class _HTTP:
    """Rate-limited fetcher with retry/backoff."""

    def __init__(self, delay: float = _DEFAULT_DELAY):
        self.delay = delay
        self._last = 0.0
        self.requests = 0
        self.bytes = 0

    def _throttle(self) -> None:
        elapsed = time.monotonic() - self._last
        if elapsed < self.delay:
            time.sleep(self.delay - elapsed)

    def get_with_status(self, url: str) -> tuple[bytes | None, int | None]:
        self._throttle()
        attempt = 0
        last_retryable_status: int | None = None
        while attempt <= _MAX_RETRIES:
            attempt += 1
            self._last = time.monotonic()
            self.requests += 1
            req = Request(url)
            req.add_header("User-Agent", _USER_AGENT)
            req.add_header("Accept-Encoding", "gzip, deflate")
            try:
                with urlopen(req, timeout=60) as resp:
                    data = _decode_content_encoding(
                        resp.read(), resp.headers.get("Content-Encoding")
                    )
                    self.bytes += len(data)
                    return data, resp.getcode()
            except HTTPError as e:
                if e.code == 300:
                    data = _decode_content_encoding(
                        e.read(), e.headers.get("Content-Encoding")
                    )
                    self.bytes += len(data)
                    return data, e.code
                if e.code in (404, 410):
                    return None, e.code
                if e.code in _RETRYABLE_STATUS:
                    last_retryable_status = e.code
                    backoff = min(2**attempt * 0.5, 30)
                    ra = e.headers.get("Retry-After")
                    if ra:
                        try:
                            backoff = max(float(ra), backoff)
                        except ValueError:
                            pass
                        time.sleep(backoff)
                    continue
                return None, e.code
            except URLError:
                if attempt <= _MAX_RETRIES:
                    time.sleep(min(2**attempt * 0.5, 15))
                    continue
                return None, None
        return None, last_retryable_status

    def get(self, url: str) -> bytes | None:
        data, _ = self.get_with_status(url)
        return data


def _is_stale(archive: Farchive, url: str, ttl: float) -> bool:
    spans = archive.history(url)
    if not spans:
        return True
    last = spans[-1].last_confirmed_at
    if last is None:
        return True
    return (time.time() - last.timestamp()) > ttl


@functools.lru_cache(maxsize=64)
def _act_type_identity_prefix_pattern(act_type: str) -> re.Pattern[str]:
    """Compile the legislation.gov.uk identity-URI prefix matcher once per act type."""
    return compile_classifier_regex(
        rf"https?://www\.legislation\.gov\.uk/id/{re.escape(act_type)}/",
        re.I,
        classifier_id="tools.uk_corpus.act_type_identity_prefix_pattern",
        enable_prefilter=False,
    )


def _repair_csv_title_quote_row(
    *,
    fieldnames: list[str],
    values: list[str],
    act_type: str,
    source_text: str = "",
) -> tuple[dict[str, str], int, int] | None:
    """Recover one CSV row whose title contains unescaped literal quotes.

    ``csv.DictReader`` exposes extra fields for this publisher defect.  The
    repair is admitted only when the row has one unique year/number pair,
    identity is in column zero, the extra fields occur wholly in the title,
    and the shifted self-link still equals the row identity.  Every other
    malformed shape remains rejectable by strict enumeration.
    """
    expected_count = len(fieldnames)
    if len(values) <= expected_count:
        return None
    upper_names = [str(name).strip().upper() for name in fieldnames]
    try:
        year_header_index = upper_names.index("YEAR")
        number_header_index = upper_names.index("NUMBER")
    except ValueError:
        return None
    if year_header_index + 1 != number_header_index or year_header_index <= 1:
        return None
    source_id = str(values[0] or "").strip()
    if not source_id or _act_type_identity_prefix_pattern(act_type).match(source_id) is None:
        return None
    pairs = tuple(
        index
        for index in range(len(values) - 1)
        if re.fullmatch(r"\d{4}", str(values[index] or "").strip())
        and re.fullmatch(r"\d+[A-Za-z]*", str(values[index + 1] or "").strip())
    )
    if len(pairs) != 1:
        return None
    year_index = pairs[0]
    extra_count = year_index - year_header_index
    if extra_count < 1 or len(values) != expected_count + extra_count:
        return None
    title_end = 1 + extra_count + 1
    if title_end >= len(values):
        return None
    title_fragments = values[1:title_end]
    shifted_self_link = str(values[title_end] or "").strip()
    if shifted_self_link != source_id:
        return None
    if not any('"' in str(fragment) for fragment in title_fragments):
        return None
    if year_index != year_header_index + extra_count:
        return None
    canonical_title = ", ".join(
        str(fragment or "").strip() for fragment in title_fragments
    )
    # When the source line is available, recover the exact title span between
    # the first and second identity markers.  This retains literal inner quote
    # characters that ``csv.reader`` discards while recovering the malformed
    # field; the fragment join below remains the bounded fallback for callers
    # that provide only parsed values.
    first_marker = second_marker = marker_length = -1
    if source_text:
        for identity_marker in (f'"{source_id}",', f"{source_id},"):
            candidate_first = source_text.find(identity_marker)
            candidate_second = (
                source_text.find(
                    identity_marker,
                    candidate_first + len(identity_marker),
                )
                if candidate_first >= 0
                else -1
            )
            if candidate_second > candidate_first:
                first_marker = candidate_first
                second_marker = candidate_second
                marker_length = len(identity_marker)
                break
    if first_marker >= 0 and second_marker > first_marker:
        raw_title = source_text[
            first_marker + marker_length : second_marker
        ].strip()
        if raw_title.endswith(","):
            raw_title = raw_title[:-1].rstrip()
        if len(raw_title) >= 2 and raw_title[0] == '"' and raw_title[-1] == '"':
            canonical_title = raw_title[1:-1]
    canonical_values = [
        values[0],
        canonical_title,
        *values[title_end:],
    ]
    if len(canonical_values) != expected_count:
        return None
    return (
        {
            str(name): str(value or "")
            for name, value in zip(fieldnames, canonical_values, strict=True)
        },
        extra_count,
        len(title_fragments),
    )


def _parse_csv_acts(
    act_type: str,
    data: bytes,
    *,
    strict: bool = False,
    repairs_out: list[UKCorpusEnumerationRepair] | None = None,
    page: int = 0,
    url: str = "",
) -> list[UKActRow]:
    text = data.decode("utf-8-sig", errors="replace")
    acts: list[UKActRow] = []
    reader = csv.DictReader(io.StringIO(text))
    for row_index, row in enumerate(reader, start=2):
        row_values: list[str] = []
        if reader.fieldnames is not None:
            for fieldname in reader.fieldnames:
                value = row.get(fieldname, "")
                row_values.append(str(value or ""))
            extras = row.get(None, [])
            if isinstance(extras, list):
                row_values.extend(str(value or "") for value in extras)
            repaired = _repair_csv_title_quote_row(
                fieldnames=list(reader.fieldnames),
                values=row_values,
                act_type=act_type,
                source_text=text,
            )
            if repaired is not None:
                row, extra_count, title_fragment_count = repaired
                if repairs_out is not None:
                    repairs_out.append(
                        UKCorpusEnumerationRepair(
                            act_type=act_type,
                            page=page,
                            row_index=row_index,
                            url=url,
                            rule_id=_UK_CSV_UNESCAPED_TITLE_QUOTE_REPAIR_RULE_ID,
                            source_id=str(row.get("ID") or ""),
                            extra_field_count=extra_count,
                            title_fragment_count=title_fragment_count,
                        )
                    )
        year = (row.get("YEAR") or row.get("Year") or "").strip()
        num = (row.get("NUMBER") or row.get("Number") or "").strip()
        title = (row.get("TITLE") or row.get("Title") or "").strip()
        if year and num:
            acts.append({"type": act_type, "year": year, "num": num, "title": title})
        elif strict and any(str(value or "").strip() for value in row.values()):
            raise ValueError(
                f"row {row_index} is missing YEAR or NUMBER; "
                f"fields={sorted(str(key) for key in row if key is not None)}"
            )
    return acts


def _csv_page_url(act_type: str, *, page_size: int, page: int) -> str:
    return f"{_LEG_BASE}/{act_type}/data.csv?results-count={page_size}&page={page}"


def _parse_csv_page(
    act_type: str,
    data: bytes,
    *,
    page: int,
    url: str,
    status: int | None,
    partial_count: int,
    repairs_out: list[UKCorpusEnumerationRepair] | None = None,
) -> list[UKActRow]:
    """Parse and validate one enumeration page with its source locator."""

    try:
        header = next(
            csv.reader(io.StringIO(data.decode("utf-8-sig", errors="replace"))),
            [],
        )
    except csv.Error as exc:
        raise UKCorpusEnumerationError(
            UKCorpusEnumerationFailure(
                act_type=act_type,
                page=page,
                url=url,
                reason=f"csv_header_parse_failed:{exc}",
                http_status=status,
                partial_count=partial_count,
            )
        ) from exc
    normalized_header = {str(field).strip().upper() for field in header}
    if not {"YEAR", "NUMBER"}.issubset(normalized_header):
        raise UKCorpusEnumerationError(
            UKCorpusEnumerationFailure(
                act_type=act_type,
                page=page,
                url=url,
                reason="csv_header_missing_year_or_number",
                http_status=status,
                partial_count=partial_count,
            )
        )
    try:
        return _parse_csv_acts(
            act_type,
            data,
            strict=True,
            repairs_out=repairs_out,
            page=page,
            url=url,
        )
    except ValueError as exc:
        raise UKCorpusEnumerationError(
            UKCorpusEnumerationFailure(
                act_type=act_type,
                page=page,
                url=url,
                reason=f"csv_row_invalid:{exc}",
                http_status=status,
                partial_count=partial_count,
            )
        ) from exc


def _enumerate_type_smaller_pages(
    act_type: str,
    http: _HTTP,
    *,
    failed_page: int,
    partial_count: int,
    primary_status: int | None,
    repairs_out: list[UKCorpusEnumerationRepair] | None = None,
) -> tuple[list[UKActRow], tuple[int, ...], bool] | None:
    """Recover one failed primary window through smaller complete pages.

    This is deliberately bounded to exactly one primary page window. It does
    not skip the failed rows or reinterpret a short page: a short fallback
    page proves that the source ended, while a full set reconstructs the
    primary window and returns control to the normal pagination loop.
    """

    primary_page_size = _CSV_PAGE_SIZE
    fallback_page_size = _CSV_FALLBACK_PAGE_SIZE
    if (
        primary_page_size <= fallback_page_size
        or primary_page_size % fallback_page_size != 0
    ):
        return None

    first_fallback_page = (
        (failed_page - 1) * primary_page_size // fallback_page_size
    ) + 1
    fallback_page_count = primary_page_size // fallback_page_size
    recovered: list[UKActRow] = []
    pages: list[int] = []
    for offset in range(fallback_page_count):
        fallback_page = first_fallback_page + offset
        url = _csv_page_url(
            act_type,
            page_size=fallback_page_size,
            page=fallback_page,
        )
        data, status = http.get_with_status(url)
        if data is None:
            raise UKCorpusEnumerationError(
                UKCorpusEnumerationFailure(
                    act_type=act_type,
                    page=fallback_page,
                    url=url,
                    reason="fallback_page_payload_unavailable",
                    http_status=status if status is not None else primary_status,
                    partial_count=partial_count + len(recovered),
                )
            )
        if status is not None and status != 200:
            raise UKCorpusEnumerationError(
                UKCorpusEnumerationFailure(
                    act_type=act_type,
                    page=fallback_page,
                    url=url,
                    reason="fallback_unexpected_http_status",
                    http_status=status,
                    partial_count=partial_count + len(recovered),
                )
            )
        acts = _parse_csv_page(
            act_type,
            data,
            page=fallback_page,
            url=url,
            status=status,
            partial_count=partial_count + len(recovered),
            repairs_out=repairs_out,
        )
        recovered.extend(acts)
        pages.append(fallback_page)
        if len(acts) < fallback_page_size:
            return recovered, tuple(pages), True
    return recovered, tuple(pages), False


def _enumerate_type(
    act_type: str,
    http: _HTTP,
    *,
    fallbacks_out: list[UKCorpusEnumerationFallback] | None = None,
    repairs_out: list[UKCorpusEnumerationRepair] | None = None,
) -> list[UKActRow]:
    all_acts: list[UKActRow] = []
    page = 1
    while True:
        url = _csv_page_url(act_type, page_size=_CSV_PAGE_SIZE, page=page)
        data, status = http.get_with_status(url)
        if data is None:
            smaller_pages = _enumerate_type_smaller_pages(
                act_type,
                http,
                failed_page=page,
                partial_count=len(all_acts),
                primary_status=status,
                repairs_out=repairs_out,
            )
            if smaller_pages is not None:
                recovered, fallback_pages, source_ended = smaller_pages
                prior_count = len(all_acts)
                all_acts.extend(recovered)
                if fallbacks_out is not None:
                    fallbacks_out.append(
                        UKCorpusEnumerationFallback(
                            act_type=act_type,
                            failed_page=page,
                            primary_page_size=_CSV_PAGE_SIZE,
                            fallback_page_size=_CSV_FALLBACK_PAGE_SIZE,
                            fallback_pages=fallback_pages,
                            partial_count=prior_count,
                        )
                    )
                if source_ended:
                    return all_acts
                page += 1
                continue
            raise UKCorpusEnumerationError(
                UKCorpusEnumerationFailure(
                    act_type=act_type,
                    page=page,
                    url=url,
                    reason="page_payload_unavailable",
                    http_status=status,
                    partial_count=len(all_acts),
                )
            )
        if status is not None and status != 200:
            raise UKCorpusEnumerationError(
                UKCorpusEnumerationFailure(
                    act_type=act_type,
                    page=page,
                    url=url,
                    reason="unexpected_http_status",
                    http_status=status,
                    partial_count=len(all_acts),
                )
            )
        acts = _parse_csv_page(
            act_type,
            data,
            page=page,
            url=url,
            status=status,
            partial_count=len(all_acts),
            repairs_out=repairs_out,
        )
        all_acts.extend(acts)
        if len(acts) < _CSV_PAGE_SIZE:
            return all_acts
        page += 1


def _store_if_new(archive: Farchive, url: str, data: bytes, sc: str = "xml") -> bool:
    if sc == "xml" and not _is_storable_xml(data):
        print(
            f"  [guard] refusing non-XML payload for {url} "
            f"(first bytes {data[:4]!r}); not stored",
            file=sys.stderr,
        )
        return False
    spans = archive.history(url)
    if spans:
        digest = hashlib.sha256(data).hexdigest()
        if spans[-1].digest == digest:
            return False
    archive.store(url, data, storage_class=sc)
    return True


def _source_xml_status(data: bytes | None) -> UKSourceStatus:
    state = classify_uk_statute_xml_acquisition(data)
    if not state.available and state.source_status is UKSourceStatus.AVAILABLE:
        return UKSourceStatus.ABSENT
    return state.source_status


def _cached_source_xml_status(archive: Farchive, url: str) -> UKSourceStatus:
    if not archive.has(url):
        return UKSourceStatus.ABSENT
    return _source_xml_status(archive.get(url))


def _source_xml_fetch_error(data: bytes | None, http_status: int | None) -> str | None:
    if not data:
        return f"http_{http_status}" if http_status is not None else "transport_error"
    return classify_uk_statute_xml_acquisition(data).error_code


def _store_source_xml_if_available(
    archive: Farchive,
    url: str,
    data: bytes,
) -> bool:
    source_error = _source_xml_fetch_error(data, 200)
    if source_error is not None:
        print(
            f"  [source-frontier] refusing {source_error} source payload for {url}; "
            "not stored as XML",
            file=sys.stderr,
        )
        return False
    return _store_if_new(archive, url, data, "xml")


def _fetch_multiple_choice_candidate_sources(
    archive: Farchive,
    http: _HTTP,
    blob: bytes | None,
    *,
    include_current: bool,
    include_enacted: bool,
    source_url: str = "",
) -> int:
    def cached_available(url: str) -> bool:
        return _cached_source_xml_status(archive, url) is UKSourceStatus.AVAILABLE

    return fetch_uk_multiple_choice_candidate_sources(
        blob,
        include_current=include_current,
        include_enacted=include_enacted,
        source_url=source_url,
        cached_available=cached_available,
        fetch=http.get_with_status,
        source_error=_source_xml_fetch_error,
        store_available=lambda url, data: _store_source_xml_if_available(
            archive,
            url,
            data,
        ),
        unresolved_nested_multiple_choice=lambda url: print(
            f"  [source-frontier] nested Multiple Choices candidate {url}; not stored",
            file=sys.stderr,
        ),
    )


def _available_candidate_source_count(
    archive: Farchive,
    candidate_urls: tuple[str, ...],
) -> int:
    return sum(
        1
        for url in candidate_urls
        if _cached_source_xml_status(archive, url) is UKSourceStatus.AVAILABLE
    )


def _fetch_effects_pages(
    act_type: str,
    year: str,
    number: str,
    archive: Farchive,
    http: _HTTP,
    *,
    force: bool = False,
    empty_feeds_out: list[UKEffectsEmptyFeed] | None = None,
) -> int:
    statute_id = f"{act_type}/{year}/{number}"
    base = f"{_LEG_BASE}/changes/affected/{act_type}/{year}/{number}/data.feed"
    p1_url = f"{base}?results-count=50&sort=modified"
    ns = "{http://www.legislation.gov.uk/namespaces/legislation}totalPages"

    def fail(
        *,
        page: int,
        url: str,
        reason: str,
        http_status: int | None,
        fetched_pages: tuple[int, ...],
    ) -> NoReturn:
        raise UKEffectsPaginationError(
            UKEffectsPaginationFailure(
                statute_id=statute_id,
                page=page,
                url=url,
                reason=reason,
                http_status=http_status,
                fetched_pages=fetched_pages,
            )
        )

    if not force and not _is_stale(archive, p1_url, _TTL_EFFECTS):
        data = archive.get(p1_url)
        if data is None:
            fail(
                page=1,
                url=p1_url,
                reason="cached_page_payload_unavailable",
                http_status=None,
                fetched_pages=(),
            )
        http_status: int | None = None
    else:
        data, http_status = http.get_with_status(p1_url)
        if data is None:
            fail(
                page=1,
                url=p1_url,
                reason="page_payload_unavailable",
                http_status=http_status,
                fetched_pages=(),
            )
        if http_status is not None and http_status != 200:
            fail(
                page=1,
                url=p1_url,
                reason="unexpected_http_status",
                http_status=http_status,
                fetched_pages=(),
            )
    try:
        root = ET.fromstring(data)
    except ET.ParseError as exc:
        fail(
            page=1,
            url=p1_url,
            reason=f"page_xml_parse_failed:{exc}",
            http_status=http_status,
            fetched_pages=(),
        )
    root_name = str(root.tag).rsplit("}", 1)[-1].casefold()
    if root_name != "feed":
        fail(
            page=1,
            url=p1_url,
            reason="page_root_not_feed",
            http_status=http_status,
            fetched_pages=(),
        )
    el = root.find(f".//{ns}")
    if el is None or not el.text:
        fail(
            page=1,
            url=p1_url,
            reason="page_total_pages_missing",
            http_status=http_status,
            fetched_pages=(),
        )
    try:
        total_pages = int(el.text)
    except ValueError as exc:
        fail(
            page=1,
            url=p1_url,
            reason=f"page_total_pages_invalid:{exc}",
            http_status=http_status,
            fetched_pages=(),
        )
    if total_pages == 0:
        atom_entry_ns = "{http://www.w3.org/2005/Atom}entry"
        entry_count = len(root.findall(f".//{atom_entry_ns}"))
        if entry_count:
            fail(
                page=1,
                url=p1_url,
                reason="page_total_pages_zero_with_entries",
                http_status=http_status,
                fetched_pages=(),
            )
        total_results: int | None = None
        total_results_ns = "{http://a9.com/-/spec/opensearch/1.1/}totalResults"
        total_results_el = root.find(f".//{total_results_ns}")
        if total_results_el is not None and total_results_el.text:
            try:
                total_results = int(total_results_el.text)
            except ValueError as exc:
                fail(
                    page=1,
                    url=p1_url,
                    reason=f"page_total_results_invalid:{exc}",
                    http_status=http_status,
                    fetched_pages=(),
                )
            if total_results != 0:
                fail(
                    page=1,
                    url=p1_url,
                    reason="page_total_pages_zero_with_results",
                    http_status=http_status,
                    fetched_pages=(),
                )
        _store_if_new(archive, p1_url, data, "xml")
        if empty_feeds_out is not None:
            empty_feeds_out.append(
                UKEffectsEmptyFeed(
                    statute_id=statute_id,
                    url=p1_url,
                    http_status=http_status,
                    total_pages=total_pages,
                    total_results=total_results,
                    entry_count=entry_count,
                )
            )
        return 0
    if total_pages < 0:
        fail(
            page=1,
            url=p1_url,
            reason="page_total_pages_non_positive",
            http_status=http_status,
            fetched_pages=(),
        )

    # Stage a non-empty generation until every declared page has passed the
    # transport, XML, and feed-root gates below.  The previous implementation
    # stored page one before walking later pages; a failed page two therefore
    # replaced a previously valid page-one generation with a new, unusable
    # prefix.  A generation is an acquisition unit: keep the old cache intact
    # on failure and publish newly fetched pages only after the complete
    # declaration has been witnessed.
    pending_stores: list[tuple[str, bytes]] = [(p1_url, data)]
    fetched_pages = (1,)
    for p in range(2, total_pages + 1):
        purl = f"{p1_url}&page={p}"
        cached_page = False
        if not force and not _is_stale(archive, purl, _TTL_EFFECTS):
            # A fresh history row is not itself a payload witness. Archives
            # can retain a locator after its blob is unavailable, and an older
            # acquisition may have admitted well-formed non-feed XML. Treat
            # every page in the declared generation as a page-level source
            # witness before counting it as complete.
            pdata = archive.get(purl)
            page_status = None
            cached_page = True
        else:
            pdata, page_status = http.get_with_status(purl)
        if pdata is None:
            fail(
                page=p,
                url=purl,
                reason="page_payload_unavailable",
                http_status=page_status,
                fetched_pages=fetched_pages,
            )
        if page_status is not None and page_status != 200:
            fail(
                page=p,
                url=purl,
                reason="unexpected_http_status",
                http_status=page_status,
                fetched_pages=fetched_pages,
            )
        try:
            page_root = ET.fromstring(pdata)
        except ET.ParseError as exc:
            fail(
                page=p,
                url=purl,
                reason=f"page_xml_parse_failed:{exc}",
                http_status=page_status,
                fetched_pages=fetched_pages,
            )
        page_root_name = str(page_root.tag).rsplit("}", 1)[-1].casefold()
        if page_root_name != "feed":
            fail(
                page=p,
                url=purl,
                reason="page_root_not_feed",
                http_status=page_status,
                fetched_pages=fetched_pages,
            )
        if not cached_page:
            pending_stores.append((purl, pdata))
        fetched_pages += (p,)
    for pending_url, pending_data in pending_stores:
        _store_if_new(archive, pending_url, pending_data, "xml")
    return total_pages


def _scan_affecting_acts(
    archive: Farchive,
    *,
    diagnostics_out: list[dict[str, object]] | None = None,
) -> set[str]:
    ns = "http://www.legislation.gov.uk/namespaces/metadata"
    affecting: set[str] = set()
    for loc in archive.locators("%/data.feed%"):
        data = archive.get(loc)
        if not data:
            _record_affecting_feed_scan_event(
                diagnostics_out,
                _affecting_feed_scan_event(
                    locator=loc,
                    rule_id="uk_acquire_affecting_feed_payload_missing",
                    reason="cached effects-feed locator had no payload bytes",
                    blocking=True,
                ),
            )
            continue
        try:
            root = ET.fromstring(data)
        except ET.ParseError as exc:
            _record_affecting_feed_scan_event(
                diagnostics_out,
                _affecting_feed_scan_event(
                    locator=loc,
                    rule_id="uk_acquire_affecting_feed_xml_parse_rejected",
                    reason="cached effects-feed payload was not well-formed XML",
                    blocking=True,
                    parse_error=str(exc),
                    source_preview=data[:400].decode("utf-8", errors="replace"),
                ),
            )
            continue
        root_name = str(root.tag).rsplit("}", 1)[-1].casefold()
        if root_name != "feed":
            _record_affecting_feed_scan_event(
                diagnostics_out,
                _affecting_feed_scan_event(
                    locator=loc,
                    rule_id="uk_acquire_affecting_feed_root_rejected",
                    reason="cached effects-feed payload was XML but its root was not Atom feed",
                    blocking=True,
                    root_name=root_name,
                    source_preview=data[:400].decode("utf-8", errors="replace"),
                ),
            )
            continue
        for effect_index, eff in enumerate(root.findall(f".//{{{ns}}}Effect")):
            uri = eff.get("AffectingURI", "")
            statute_id = _affecting_statute_id_from_uri(uri)
            if statute_id is None:
                _record_affecting_feed_scan_event(
                    diagnostics_out,
                    _affecting_feed_scan_event(
                        locator=loc,
                        rule_id="uk_acquire_affecting_effect_uri_unresolved",
                        reason="AffectingURI did not prove a calendar- or regnal-year statute id",
                        blocking=True,
                        effect_index=effect_index,
                        affecting_uri=str(uri or "")[:400],
                    ),
                )
                continue
            act_type = statute_id.split("/", 1)[0]
            if act_type in SECONDARY_TYPES:
                affecting.add(statute_id)
                continue
            _record_affecting_feed_scan_event(
                diagnostics_out,
                _affecting_feed_scan_event(
                    locator=loc,
                    rule_id="uk_acquire_affecting_effect_type_unowned",
                    reason="AffectingURI proved a statute type outside the configured secondary corpus",
                    blocking=False,
                    effect_index=effect_index,
                    affecting_uri=str(uri or "")[:400],
                    statute_id=statute_id,
                ),
            )
    return affecting


def _split_statute_id(statute_id: str) -> tuple[str, str, str]:
    """Split a UK statute id into ``(act_type, year, number)`` URL components.

    Delegates to :func:`pdf_acquire._parse_statute_id` so regnal-year ids
    (pre-1963, e.g. ``ukpga/Vict/45-46/61`` -> ``("ukpga", "Vict/45-46",
    "61")``) split identically to every other acquisition lane instead of
    crashing on the extra path segment. Modern calendar-year ids
    (``ukpga/2020/17``) are unchanged.
    """
    from lawvm.uk_legislation.pdf_acquire import _parse_statute_id

    return _parse_statute_id(statute_id)


def _statute_id_from_effect_feed_locator(locator: str) -> str:
    """Recover the statute id from one archive-backed effects-feed URL.

    Page locators carry their page number in the query string, so strip the
    query before removing the stable ``data.feed`` suffix. The returned id is
    still validated by ``_split_statute_id`` at the acquisition seam; malformed
    archive locators therefore cannot be silently turned into a neighboring
    statute.
    """
    prefix = f"{_LEG_BASE}/changes/affected/"
    if not locator.startswith(prefix):
        raise ValueError(
            f"invalid UK effects-feed locator: {locator[:400]!r} "
            "(expected legislation.gov.uk changes/affected URL)"
        )
    path = locator.split("?", 1)[0]
    suffix = "/data.feed"
    if not path.endswith(suffix):
        raise ValueError(
            f"invalid UK effects-feed locator: {locator[:400]!r} "
            "(expected /data.feed path)"
        )
    statute_id = path[len(prefix) : -len(suffix)].strip("/")
    if not statute_id:
        raise ValueError(
            f"invalid UK effects-feed locator: {locator[:400]!r} "
            "(missing statute id)"
        )
    return statute_id


# ── Phases ──────────────────────────────────────────────────────────────────


def do_enumerate(
    types: list[str],
    http: _HTTP,
    *,
    fallbacks_out: list[UKCorpusEnumerationFallback] | None = None,
    repairs_out: list[UKCorpusEnumerationRepair] | None = None,
) -> dict[str, list[UKActRow]]:
    manifest: dict[str, list[UKActRow]] = {}
    total = 0
    for t in types:
        acts = _enumerate_type(
            t,
            http,
            fallbacks_out=fallbacks_out,
            repairs_out=repairs_out,
        )
        manifest[t] = acts
        total += len(acts)
        print(f"  {t}: {len(acts):,} acts")
    print(f"  Total: {total:,} acts")
    return manifest


def do_download(
    manifest: dict[str, list[UKActRow]],
    archive: Farchive,
    http: _HTTP,
    *,
    enacted_only: bool = False,
    empty_effects_out: list[UKEffectsEmptyFeed] | None = None,
) -> dict[str, int]:
    all_acts = [(t, a) for t, acts in manifest.items() for a in acts]
    total = len(all_acts)
    n_enacted = n_current = n_effects = n_multiple_choices = n_candidate_sources = 0
    for i, (_, act) in enumerate(all_acts, 1):
        t, y, n = act["type"], act["year"], act["num"]
        base = f"{_LEG_BASE}/{t}/{y}/{n}"
        enacted_url = f"{base}/enacted/data.xml"
        enacted_cached_status = _cached_source_xml_status(archive, enacted_url)
        if enacted_cached_status in {UKSourceStatus.ABSENT, UKSourceStatus.MULTIPLE_CHOICES}:
            data, status = http.get_with_status(enacted_url)
            source_error = _source_xml_fetch_error(data, status)
            if data and source_error == UKSourceStatus.MULTIPLE_CHOICES.value:
                n_multiple_choices += 1
                n_candidate_sources += _fetch_multiple_choice_candidate_sources(
                    archive,
                    http,
                    data,
                    include_current=not enacted_only,
                    include_enacted=True,
                    source_url=enacted_url,
                )
            elif data and source_error is None and _store_source_xml_if_available(
                archive,
                enacted_url,
                data,
            ):
                n_enacted += 1
        if not enacted_only:
            current_url = f"{base}/data.xml"
            current_cached_status = _cached_source_xml_status(archive, current_url)
            if (
                current_cached_status in {
                    UKSourceStatus.ABSENT,
                    UKSourceStatus.MULTIPLE_CHOICES,
                }
                or _is_stale(archive, current_url, _TTL_CURRENT)
            ):
                data, status = http.get_with_status(current_url)
                source_error = _source_xml_fetch_error(data, status)
                if data and source_error == UKSourceStatus.MULTIPLE_CHOICES.value:
                    n_multiple_choices += 1
                    n_candidate_sources += _fetch_multiple_choice_candidate_sources(
                        archive,
                        http,
                        data,
                        include_current=True,
                        include_enacted=True,
                        source_url=current_url,
                    )
                elif data and source_error is None and _store_source_xml_if_available(
                    archive,
                    current_url,
                    data,
                ):
                    n_current += 1
            if _fetch_effects_pages(
                t,
                y,
                n,
                archive,
                http,
                empty_feeds_out=empty_effects_out,
            ) > 0:
                n_effects += 1
        if i % 500 == 0 or i == total:
            st = archive.stats()
            print(
                f"  [{i:,}/{total:,}]  enacted+{n_enacted:,}  current+{n_current:,}  "
                f"effects+{n_effects:,}  multi={n_multiple_choices:,}  "
                f"candidate_sources+{n_candidate_sources:,}  "
                f"archive={st.locator_count:,} locators  last={t}/{y}/{n}"
            )
    return {
        "enacted": n_enacted,
        "current": n_current,
        "effects": n_effects,
        "multiple_choices": n_multiple_choices,
        "candidate_sources": n_candidate_sources,
    }


def do_affecting(
    archive: Farchive, http: _HTTP, *, types: set[str] | None = None,
    diagnostics_out: list[dict[str, object]] | None = None,
) -> dict[str, int]:
    affecting = _scan_affecting_acts(archive, diagnostics_out=diagnostics_out)
    if types:
        affecting = {a for a in affecting if a.split("/")[0] in types}
    to_fetch = [
        a for a in sorted(affecting)
        if (
            _cached_source_xml_status(archive, f"{_LEG_BASE}/{a}/enacted/data.xml")
            is not UKSourceStatus.AVAILABLE
        )
        and (not archive.has(_missing_enacted_locator(a)))
    ]
    print(f"  {len(affecting) - len(to_fetch):,} cached, {len(to_fetch):,} to fetch")
    n_ok = n_fail = n_404 = 0
    for i, aid in enumerate(to_fetch, 1):
        url = f"{_LEG_BASE}/{aid}/enacted/data.xml"
        data, status = http.get_with_status(url)
        source_error = _source_xml_fetch_error(data, status)
        if data and source_error == UKSourceStatus.MULTIPLE_CHOICES.value:
            _fetch_multiple_choice_candidate_sources(
                archive,
                http,
                data,
                include_current=False,
                include_enacted=True,
                source_url=url,
            )
            n_fail += 1
            if diagnostics_out is not None:
                diagnostics_out.append(_affecting_acquisition_event(
                    affecting_act_id=aid, url=url, acquisition_status="ambiguous",
                    rule_id="uk_acquire_affecting_enacted_multiple_choices",
                    reason="multiple_choices", blocking=True))
        elif data and source_error is None and _store_source_xml_if_available(archive, url, data):
            n_ok += 1
        elif status in {404, 410}:
            archive.store(_missing_enacted_locator(aid), b"404", storage_class="text")
            n_404 += 1
            if diagnostics_out is not None:
                diagnostics_out.append(_affecting_acquisition_event(
                    affecting_act_id=aid, url=url, acquisition_status="permanent_missing_cached",
                    rule_id="uk_acquire_affecting_enacted_permanent_missing",
                    reason=f"http_{status}", blocking=False))
        else:
            n_fail += 1
            if diagnostics_out is not None:
                diagnostics_out.append(_affecting_acquisition_event(
                    affecting_act_id=aid, url=url, acquisition_status="error",
                    rule_id="uk_acquire_affecting_enacted_fetch_failed",
                    reason=source_error or (
                        f"http_{status}" if status is not None else "transport_error"
                    ),
                    blocking=True))
        if i % 1000 == 0 or i == len(to_fetch):
            print(f"  [{i:,}/{len(to_fetch):,}]  ok={n_ok:,}  fail={n_fail:,}  404={n_404:,}  last={aid}")
    return {"fetched": n_ok, "failed": n_fail, "gone": n_404}


def do_refresh(
    archive: Farchive,
    http: _HTTP,
    *,
    statute_ids: set[str] | None = None,
    force: bool = False,
    empty_effects_out: list[UKEffectsEmptyFeed] | None = None,
) -> dict[str, int]:
    n_current = n_effects = 0
    if statute_ids:
        for sid in sorted(statute_ids):
            act_type, year, number = _split_statute_id(sid)
            current_url = f"{_LEG_BASE}/{act_type}/{year}/{number}/data.xml"
            cached_status = _cached_source_xml_status(archive, current_url)
            if (
                force
                or cached_status
                in {UKSourceStatus.ABSENT, UKSourceStatus.MULTIPLE_CHOICES}
                or _is_stale(archive, current_url, _TTL_CURRENT)
            ):
                data, status = http.get_with_status(current_url)
                source_error = _source_xml_fetch_error(data, status)
                if data and source_error == UKSourceStatus.MULTIPLE_CHOICES.value:
                    _fetch_multiple_choice_candidate_sources(
                        archive,
                        http,
                        data,
                        include_current=True,
                        include_enacted=True,
                        source_url=current_url,
                    )
                elif data and source_error is None and _store_source_xml_if_available(
                    archive,
                    current_url,
                    data,
                ):
                    n_current += 1
            if _fetch_effects_pages(
                act_type,
                year,
                number,
                archive,
                http,
                force=force,
                empty_feeds_out=empty_effects_out,
            ) > 0:
                n_effects += 1
        return {"current": n_current, "effects": n_effects}
    for loc in archive.locators("%/data.xml"):
        if "/enacted/" in loc:
            continue
        cached_status = _cached_source_xml_status(archive, loc)
        if (
            force
            or cached_status
            in {UKSourceStatus.ABSENT, UKSourceStatus.MULTIPLE_CHOICES}
            or _is_stale(archive, loc, _TTL_CURRENT)
        ):
            data, status = http.get_with_status(loc)
            source_error = _source_xml_fetch_error(data, status)
            if data and source_error == UKSourceStatus.MULTIPLE_CHOICES.value:
                _fetch_multiple_choice_candidate_sources(
                    archive,
                    http,
                    data,
                    include_current=True,
                    include_enacted=True,
                    source_url=loc,
                )
            elif data and source_error is None:
                _store_source_xml_if_available(archive, loc, data)
                n_current += 1
    # Refresh one complete, validated generation per statute. The old broad
    # path refreshed each cached page locator independently, ignored HTTP/root
    # failures, and ignored ``force``; that could publish a bad page or count a
    # partial page refresh as an effects success. Reuse the same pager as the
    # targeted path so pagination, root validation, atomic publication, and
    # zero-page witnesses are shared across both entry points.
    effect_statute_ids = {
        _statute_id_from_effect_feed_locator(locator)
        for locator in archive.locators("%/data.feed%")
    }
    for statute_id in sorted(effect_statute_ids):
        act_type, year, number = _split_statute_id(statute_id)
        if _fetch_effects_pages(
            act_type,
            year,
            number,
            archive,
            http,
            force=force,
            empty_feeds_out=empty_effects_out,
        ) > 0:
            n_effects += 1
    return {"current": n_current, "effects": n_effects}


def _locator_matches_statute_ids(locator: str, statute_ids: set[str] | None) -> bool:
    if not statute_ids:
        return True
    return any(f"/{sid.strip('/')}/" in locator for sid in statute_ids)


def _multiple_choice_base_locator(locator: str) -> str:
    if locator.endswith("/enacted/data.xml"):
        return locator.removesuffix("/enacted/data.xml")
    return locator.removesuffix("/data.xml")


def _multiple_choice_manifest_locator(base_locator: str) -> str:
    digest = hashlib.sha256(base_locator.encode("utf-8")).hexdigest()[:24]
    return f"leg://source-frontier/uk/multiple-choices/{digest}.json"


def _multiple_choice_manifest_event(
    *,
    locator: str,
    base_locator: str,
    rule_id: str,
    reason: str,
    **detail: object,
) -> dict[str, object]:
    """Build an auditable residual for a cached candidate manifest.

    Candidate manifests are acquisition evidence only; a malformed manifest
    must never select a replay source.  Keeping the residual at this seam also
    prevents a corrupt evidence blob from silently turning into a clean
    ``groups_without_candidate_urls`` statistic.
    """
    return {
        "rule_id": rule_id,
        "phase": "acquisition",
        "family": _UK_MULTIPLE_CHOICE_MANIFEST_FAMILY,
        "locator": locator,
        "base_locator": base_locator,
        "reason": reason,
        "blocking": False,
        "strict_disposition": "record",
        "quirks_disposition": QuirksDisposition.RECORD,
        **detail,
    }


def _record_multiple_choice_manifest_event(
    diagnostics_out: list[dict[str, object]] | None,
    event: dict[str, object],
) -> None:
    if diagnostics_out is not None:
        diagnostics_out.append(event)
        return
    print(
        "  [source-frontier] multiple-choice manifest residual: "
        f"rule={event.get('rule_id', '')} locator={event.get('locator', '')}",
        file=sys.stderr,
    )


def _store_multiple_choice_manifest(
    archive: Farchive,
    *,
    base_locator: str,
    ambiguity_locators: Iterable[str],
    candidate_urls: Iterable[str],
) -> None:
    urls = tuple(sorted({url for url in candidate_urls if url}))
    if not urls:
        return
    available = _available_candidate_source_count(archive, urls)
    payload = {
        "schema": "lawvm.uk.multiple_choice_candidate_manifest.v1",
        "truth_claim": "candidate_leaf_witnesses_not_source_selection",
        "base_locator": base_locator,
        "ambiguity_locators": sorted({loc for loc in ambiguity_locators if loc}),
        "candidate_urls": list(urls),
        "candidate_source_count": len(urls),
        "candidate_sources_available": available,
        "source_selection_claims": False,
        "replay_claims": False,
        "safe_default": "keep_ambiguous_locator_non_authoritative",
        "forbidden_shortcuts": [
            "multiple_choice_first_candidate_as_source_truth",
            "candidate_leaf_presence_as_replay_authorization",
            "ambiguous_locator_as_replay_source",
        ],
    }
    archive.store(
        _multiple_choice_manifest_locator(base_locator),
        json.dumps(payload, sort_keys=True).encode("utf-8"),
        storage_class="json",
    )


def _load_multiple_choice_manifest_candidate_urls(
    archive: Farchive,
    base_locator: str,
    *,
    diagnostics_out: list[dict[str, object]] | None = None,
) -> tuple[str, ...]:
    locator = _multiple_choice_manifest_locator(base_locator)
    if not archive.has(locator):
        return ()
    raw = archive.get(locator)
    if raw is None:
        _record_multiple_choice_manifest_event(
            diagnostics_out,
            _multiple_choice_manifest_event(
                locator=locator,
                base_locator=base_locator,
                rule_id="uk_multiple_choice_manifest_payload_missing_recorded",
                reason="Cached Multiple Choices manifest locator had no payload bytes.",
            ),
        )
        return ()
    try:
        payload = json.loads(raw.decode("utf-8"))
    except (AttributeError, UnicodeDecodeError, json.JSONDecodeError, TypeError) as exc:
        source_preview = (
            raw[:400].decode("utf-8", errors="replace")
            if isinstance(raw, bytes)
            else str(raw)[:400]
        )
        _record_multiple_choice_manifest_event(
            diagnostics_out,
            _multiple_choice_manifest_event(
                locator=locator,
                base_locator=base_locator,
                rule_id="uk_multiple_choice_manifest_json_rejected",
                reason="Cached Multiple Choices manifest was not valid UTF-8 JSON.",
                exception_type=type(exc).__name__,
                source_preview=source_preview,
            ),
        )
        return ()
    if not isinstance(payload, dict):
        _record_multiple_choice_manifest_event(
            diagnostics_out,
            _multiple_choice_manifest_event(
                locator=locator,
                base_locator=base_locator,
                rule_id="uk_multiple_choice_manifest_shape_rejected",
                reason="Cached Multiple Choices manifest root was not an object.",
                payload_type=type(payload).__name__,
            ),
        )
        return ()
    values = payload.get("candidate_urls")
    if not isinstance(values, list):
        _record_multiple_choice_manifest_event(
            diagnostics_out,
            _multiple_choice_manifest_event(
                locator=locator,
                base_locator=base_locator,
                rule_id="uk_multiple_choice_manifest_candidates_rejected",
                reason="Cached Multiple Choices manifest candidate_urls was not a list.",
                value_type=type(values).__name__,
            ),
        )
        return ()
    candidate_urls: list[str] = []
    for index, value in enumerate(values):
        if not isinstance(value, str) or not value.strip():
            _record_multiple_choice_manifest_event(
                diagnostics_out,
                _multiple_choice_manifest_event(
                    locator=locator,
                    base_locator=base_locator,
                    rule_id="uk_multiple_choice_manifest_candidate_url_rejected",
                    reason="Cached Multiple Choices manifest contained a non-string or empty candidate URL.",
                    candidate_index=index,
                    value_type=type(value).__name__,
                ),
            )
            continue
        candidate_urls.append(value)
    return tuple(candidate_urls)


def do_repair_multiple_choices(
    archive: Farchive,
    http: _HTTP,
    *,
    statute_ids: set[str] | None = None,
    limit: int = 0,
) -> dict[str, int]:
    """Fetch candidate leaf XML for cached UK Multiple Choices source locators.

    Older corpus fetches stored short ``HTTP 300 Multiple Choices`` bodies under
    XML locators.  This repair keeps those ambiguous locators non-authoritative:
    it refetches the ambiguity page only to discover candidate leaf URLs, then
    stores the leaf XML under each candidate's actual legislation.gov.uk URL.
    """
    candidate_locators = [
        loc
        for loc in archive.locators("%/data.xml")
        if _locator_matches_statute_ids(loc, statute_ids)
        and _cached_source_xml_status(archive, loc) is UKSourceStatus.MULTIPLE_CHOICES
    ]
    if limit > 0:
        candidate_locators = candidate_locators[:limit]
    grouped: dict[str, list[str]] = {}
    for loc in candidate_locators:
        grouped.setdefault(_multiple_choice_base_locator(loc), []).append(loc)
    groups = [(base, sorted(locs)) for base, locs in sorted(grouped.items())]
    print(
        f"  found {len(candidate_locators):,} cached Multiple Choices locator(s) "
        f"across {len(groups):,} ambiguous base(s)",
        flush=True,
    )
    n_repaired = n_candidate_sources = n_direct_sources = n_no_candidates = n_failed = 0
    n_candidate_source_urls = n_candidate_sources_available = 0
    for i, (_base, locs) in enumerate(groups, 1):
        last_loc = locs[-1]
        group_failed = True
        group_no_candidates = False
        group_repaired = False
        for loc in locs:
            last_loc = loc
            data, status = http.get_with_status(loc)
            source_error = _source_xml_fetch_error(data, status)
            if data and source_error is None:
                if _store_source_xml_if_available(archive, loc, data):
                    n_direct_sources += 1
                group_repaired = True
                group_failed = False
                continue
            if not data or source_error != UKSourceStatus.MULTIPLE_CHOICES.value:
                continue
            group_failed = False
            candidate_urls = uk_multiple_choice_candidate_data_urls(
                data,
                include_current=True,
                include_enacted=True,
            )
            if not candidate_urls:
                group_no_candidates = True
                continue
            n_candidate_source_urls += len(candidate_urls)
            n_candidate_sources += _fetch_multiple_choice_candidate_sources(
                archive,
                http,
                data,
                include_current=True,
                include_enacted=True,
                source_url=loc,
            )
            n_candidate_sources_available += _available_candidate_source_count(
                archive,
                candidate_urls,
            )
            _store_multiple_choice_manifest(
                archive,
                base_locator=_multiple_choice_base_locator(loc),
                ambiguity_locators=locs,
                candidate_urls=candidate_urls,
            )
            group_repaired = True
            break
        if group_failed:
            n_failed += 1
        elif group_repaired:
            n_repaired += 1
        elif group_no_candidates:
            n_no_candidates += 1
        if i % 10 == 0 or i == len(groups):
            print(
                f"  [{i:,}/{len(groups):,}]  repaired={n_repaired:,}  "
                f"candidate_urls={n_candidate_source_urls:,}  "
                f"candidate_sources_available={n_candidate_sources_available:,}  "
                f"candidate_sources+{n_candidate_sources:,}  direct_sources+{n_direct_sources:,}  "
                f"no_candidates={n_no_candidates:,}  failed={n_failed:,}  last={last_loc}",
                flush=True,
            )
    return {
        "ambiguous_locators": len(candidate_locators),
        "ambiguous_groups": len(groups),
        "repaired_locators": n_repaired,
        "candidate_source_urls": n_candidate_source_urls,
        "candidate_sources_available": n_candidate_sources_available,
        "candidate_sources": n_candidate_sources,
        "direct_sources": n_direct_sources,
        "no_candidates": n_no_candidates,
        "failed": n_failed,
    }


def _multiple_choice_candidate_source_summary(
    archive: Farchive,
    *,
    diagnostics_out: list[dict[str, object]] | None = None,
) -> dict[str, int]:
    """Summarize whether cached ambiguity markers have fetched leaf witnesses.

    Multiple Choices locators remain non-authoritative even when every leaf is
    cached.  This summary is acquisition evidence only: it answers whether the
    candidate source witnesses are present without selecting any leaf for replay.
    """
    grouped: dict[str, set[str]] = {}
    no_candidate_groups: set[str] = set()
    ambiguous_locators = 0
    for loc in archive.locators("%/data.xml"):
        if _cached_source_xml_status(archive, loc) is not UKSourceStatus.MULTIPLE_CHOICES:
            continue
        ambiguous_locators += 1
        blob = archive.get(loc)
        base = _multiple_choice_base_locator(loc)
        candidate_urls = set(
            uk_multiple_choice_candidate_data_urls(
                blob,
                include_current=True,
                include_enacted=True,
            )
        )
        if not candidate_urls:
            candidate_urls.update(
                _load_multiple_choice_manifest_candidate_urls(
                    archive,
                    base,
                    diagnostics_out=diagnostics_out,
                )
            )
        if not candidate_urls:
            no_candidate_groups.add(base)
            grouped.setdefault(base, set())
            continue
        grouped.setdefault(base, set()).update(candidate_urls)

    candidate_source_urls = 0
    candidate_sources_available = 0
    groups_with_candidates = 0
    groups_fully_available = 0
    groups_partially_available = 0
    groups_without_available_candidates = 0
    for urls in grouped.values():
        if not urls:
            continue
        groups_with_candidates += 1
        available = _available_candidate_source_count(archive, tuple(sorted(urls)))
        candidate_source_urls += len(urls)
        candidate_sources_available += available
        if available == len(urls):
            groups_fully_available += 1
        elif available > 0:
            groups_partially_available += 1
        else:
            groups_without_available_candidates += 1

    return {
        "ambiguous_locators": ambiguous_locators,
        "ambiguous_groups": len(grouped),
        "groups_with_candidates": groups_with_candidates,
        "candidate_source_urls": candidate_source_urls,
        "candidate_sources_available": candidate_sources_available,
        "groups_fully_available": groups_fully_available,
        "groups_partially_available": groups_partially_available,
        "groups_without_available_candidates": groups_without_available_candidates,
        "groups_without_candidate_urls": len(no_candidate_groups),
    }


def do_stats(archive: Farchive) -> None:
    st = archive.stats()
    print(f"\n{'=' * 60}\nArchive: {st.db_path}\n{'=' * 60}")
    print(f"  Locators:     {st.locator_count:,}")
    print(f"  Blobs:        {st.blob_count:,}")
    print(f"  Raw:          {st.total_raw_bytes / 1e6:.1f} MB")
    print(f"  Stored:       {st.total_stored_bytes / 1e6:.1f} MB")
    print(f"  Compression:  {(st.compression_ratio or 0.0):.1f}x")
    cats: Counter[str] = Counter()
    for loc in archive.locators("%"):
        if "/data.csv" in loc:
            cats["csv"] += 1
        elif "/enacted/data.xml" in loc:
            cats["enacted"] += 1
        elif "/data.feed" in loc:
            cats["effects"] += 1
        elif "/data.xml" in loc:
            cats["current"] += 1
        else:
            cats["other"] += 1
    for k, v in sorted(cats.items()):
        print(f"    {k:10s}: {v:,}")
    source_states: Counter[str] = Counter()
    for loc in archive.locators("%/data.xml"):
        source_states[_cached_source_xml_status(archive, loc).value] += 1
    if source_states:
        print(
            "  Source states: "
            + ", ".join(f"{k}={v:,}" for k, v in sorted(source_states.items()))
        )
    multiple_choice_manifest_diagnostics: list[dict[str, object]] = []
    multiple_choice_summary = _multiple_choice_candidate_source_summary(
        archive,
        diagnostics_out=multiple_choice_manifest_diagnostics,
    )
    if multiple_choice_summary["ambiguous_locators"]:
        print(
            "  Multiple Choices leaves: "
            f"ambiguous_locators={multiple_choice_summary['ambiguous_locators']:,}, "
            f"ambiguous_groups={multiple_choice_summary['ambiguous_groups']:,}, "
            f"candidate_urls={multiple_choice_summary['candidate_source_urls']:,}, "
            f"candidate_sources_available="
            f"{multiple_choice_summary['candidate_sources_available']:,}, "
            f"groups_fully_available="
            f"{multiple_choice_summary['groups_fully_available']:,}, "
            f"groups_partially_available="
            f"{multiple_choice_summary['groups_partially_available']:,}, "
            f"groups_without_available_candidates="
            f"{multiple_choice_summary['groups_without_available_candidates']:,}, "
            f"groups_without_candidate_urls="
            f"{multiple_choice_summary['groups_without_candidate_urls']:,}"
        )
    if multiple_choice_manifest_diagnostics:
        print(
            "  Multiple Choices manifest residuals: "
            f"{len(multiple_choice_manifest_diagnostics):,}"
        )
    affecting = _scan_affecting_acts(archive)
    missing = sum(
        1 for a in affecting
        if not archive.has(f"{_LEG_BASE}/{a}/enacted/data.xml")
        and not archive.has(_missing_enacted_locator(a))
    )
    print(f"  Affecting: {len(affecting):,} referenced, {missing:,} missing")


# ── CLI orchestration ────────────────────────────────────────────────────────


def _open_archive(db_path: Path, *, readonly: bool = False) -> Farchive:
    if readonly:
        if not db_path.exists():
            raise SystemExit(f"ERROR: archive not found: {db_path}")
    else:
        validate_farchive_create_path(db_path)
        db_path.parent.mkdir(parents=True, exist_ok=True)
    return Farchive(
        db_path,
        compression=CompressionPolicy(
            auto_train_thresholds={"xml": 1000, "csv": 100},
            dict_target_sizes={"xml": 112 * 1024},
            compression_level=9,
        ),
        readonly=readonly,
    )


def _manifest(
    types: list[str],
    http: _HTTP,
    *,
    fallbacks_out: list[UKCorpusEnumerationFallback] | None = None,
    repairs_out: list[UKCorpusEnumerationRepair] | None = None,
) -> dict[str, list[UKActRow]]:
    print("\n[enumerate] CSV feeds (not stored)")
    return do_enumerate(
        types,
        http,
        fallbacks_out=fallbacks_out,
        repairs_out=repairs_out,
    )


def run_acquire(archive: Farchive, http: _HTTP, *, types: list[str], enacted_only: bool) -> None:
    enumeration_fallbacks: list[UKCorpusEnumerationFallback] = []
    enumeration_repairs: list[UKCorpusEnumerationRepair] = []
    manifest = _manifest(
        types,
        http,
        fallbacks_out=enumeration_fallbacks,
        repairs_out=enumeration_repairs,
    )
    if enumeration_fallbacks:
        for fallback in enumeration_fallbacks:
            pages = ",".join(str(page) for page in fallback.fallback_pages)
            print(
                "  [enumeration-recovery] "
                f"{fallback.act_type} primary_page={fallback.failed_page} "
                f"results-count={fallback.primary_page_size} recovered via "
                f"results-count={fallback.fallback_page_size} pages={pages} "
                f"partial_count={fallback.partial_count}"
            )
    for repair in enumeration_repairs:
        print(
            "  [enumeration-repair] "
            f"{repair.act_type} page={repair.page} row={repair.row_index} "
            f"source={repair.source_id} rule={repair.rule_id} "
            f"extra_fields={repair.extra_field_count} "
            f"title_fragments={repair.title_fragment_count}"
        )
    print(f"\n[download] enacted={'only' if enacted_only else '+current+effects'}")
    empty_effects: list[UKEffectsEmptyFeed] = []
    r = do_download(
        manifest,
        archive,
        http,
        enacted_only=enacted_only,
        empty_effects_out=empty_effects,
    )
    print(
        f"  enacted+{r['enacted']:,}  current+{r['current']:,}  "
        f"effects+{r['effects']:,}  multiple_choices={r['multiple_choices']:,}  "
        f"candidate_sources+{r['candidate_sources']:,}"
    )
    if empty_effects:
        print(
            "  [effects-empty] "
            f"rule={_UK_EFFECTS_EMPTY_FEED_RULE_ID} feeds={len(empty_effects):,}"
        )


def run_affecting(
    archive: Farchive, http: _HTTP, *, affecting_types: list[str] | None, events_jsonl: str | None
) -> None:
    print("\n[affecting] missing enacted XML")
    diagnostics: list[dict[str, object]] = []
    r = do_affecting(
        archive, http,
        types=set(affecting_types) if affecting_types else None,
        diagnostics_out=diagnostics,
    )
    print(f"  fetched={r['fetched']:,}  failed={r['failed']:,}  404={r['gone']:,}")
    if events_jsonl:
        path = Path(events_jsonl)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(
            "".join(json.dumps(row, ensure_ascii=False) + "\n" for row in diagnostics),
            encoding="utf-8",
        )
        print(f"  acquisition_events={len(diagnostics):,}  events_jsonl={path}")


def run_refresh(
    archive: Farchive, http: _HTTP, *, statutes: list[str], force: bool
) -> None:
    print("\n[refresh] mutable resources")
    empty_effects: list[UKEffectsEmptyFeed] = []
    r = do_refresh(
        archive,
        http,
        statute_ids=set(statutes) if statutes else None,
        force=force,
        empty_effects_out=empty_effects,
    )
    print(f"  current+{r['current']:,}  effects+{r['effects']:,}")
    if empty_effects:
        print(
            "  [effects-empty] "
            f"rule={_UK_EFFECTS_EMPTY_FEED_RULE_ID} feeds={len(empty_effects):,}"
        )


def run_repair_multiple_choices(
    archive: Farchive,
    http: _HTTP,
    *,
    statutes: list[str],
    limit: int,
) -> None:
    print("\n[repair-multiple-choices] cached ambiguity locators")
    r = do_repair_multiple_choices(
        archive,
        http,
        statute_ids=set(statutes) if statutes else None,
        limit=limit,
    )
    print(
        f"  ambiguous={r['ambiguous_locators']:,}  "
        f"groups={r['ambiguous_groups']:,}  "
        f"repaired={r['repaired_locators']:,}  "
        f"candidate_urls={r['candidate_source_urls']:,}  "
        f"candidate_sources_available={r['candidate_sources_available']:,}  "
        f"candidate_sources+{r['candidate_sources']:,}  "
        f"direct_sources+{r['direct_sources']:,}  "
        f"no_candidates={r['no_candidates']:,}  failed={r['failed']:,}"
    )


def run_pdf(
    archive: Farchive,
    *,
    limit: int,
    pdf_only: bool,
    delay: float,
    worklist_only: bool,
) -> None:
    """Resumable, bounded crawl of the PDF-only worklist (no network discovery).

    The worklist is a pure in-archive scan (enacted stubs that name their own
    PDF inline and whose PDF blob is not yet in the ``leg://pdf/`` lane), so the
    crawl skips already-acquired PDFs and resumes cleanly.  Output is bounded:
    aggregate counts plus (on failure) a capped tail of failing per-act reports.
    """
    from lawvm.uk_legislation.pdf_acquire import crawl_pdf_worklist, iter_pdf_worklist

    lane = "pdf-only" if pdf_only else "all-pdf-named"
    if worklist_only:
        pending = iter_pdf_worklist(archive, pdf_only=pdf_only)
        print(f"\n[pdf] {lane} worklist remaining: {len(pending):,}  (fetch nothing)")
        return

    print(f"\n[pdf] {lane} crawl  limit={limit or 'ALL'}  delay={delay}s")
    report = crawl_pdf_worklist(
        archive, limit=limit, pdf_only=pdf_only, delay=delay, verbose=True
    )
    print(
        f"  worklist={report.worklist_total:,}  attempted={report.attempted:,}  "
        f"acquired={report.acquired:,}  cached={report.already_cached:,}  "
        f"errors={report.errors:,}  bytes={report.total_bytes:,}  "
        f"remaining={report.remaining:,}"
    )
    if report.error_reports:
        # Bounded failure tail (never dump the whole corpus on stdout).
        by_error: dict[str, int] = {}
        for r in report.error_reports:
            by_error[r.error or "unknown"] = by_error.get(r.error or "unknown", 0) + 1
        print("  error breakdown: " + "  ".join(f"{k}={v}" for k, v in sorted(by_error.items())))
        for r in report.error_reports[:10]:
            print(f"    ! {r.statute_id}: {r.error}")


def main(args: Any) -> None:
    command = getattr(args, "uk_corpus_command", None) or "stats"
    db_path = Path(getattr(args, "db", _DEFAULT_ARCHIVE))
    worklist_only = bool(getattr(args, "worklist_only", False))
    archive = _open_archive(
        db_path, readonly=command == "stats" or (command == "pdf" and worklist_only)
    )
    try:
        if command == "stats":
            do_stats(archive)
            return
        if command == "train-dict":
            print(f"Dictionary trained: dict_id={archive.train_dict(storage_class='xml')}")
            return
        if command == "repack":
            st = archive.repack(storage_class="xml")
            print(f"Repacked: {st.blobs_repacked:,} blobs, saved {st.bytes_saved:,} bytes")
            return

        if command == "pdf":
            # PDF lane uses its own courteous fetcher (pdf_acquire), not _HTTP.
            print(f"UK corpus → {db_path}")
            run_pdf(
                archive,
                limit=int(getattr(args, "limit", 0) or 0),
                pdf_only=not bool(getattr(args, "all_pdf_named", False)),
                delay=float(getattr(args, "delay", 1.0)),
                worklist_only=worklist_only,
            )
            st = archive.stats()
            print(f"\nDone. {st.locator_count:,} locators, {st.total_stored_bytes / 1e6:.1f} MB stored")
            return

        http = _HTTP(delay=getattr(args, "delay", _DEFAULT_DELAY))
        print(f"UK corpus → {db_path}")
        if command in ("acquire", "all"):
            run_acquire(
                archive, http,
                types=getattr(args, "types", None) or PRIMARY_TYPES,
                enacted_only=bool(getattr(args, "enacted_only", False)),
            )
        if command in ("affecting", "all"):
            run_affecting(
                archive, http,
                affecting_types=getattr(args, "affecting_types", None),
                events_jsonl=getattr(args, "events_jsonl", None),
            )
        if command in ("refresh", "all"):
            run_refresh(
                archive, http,
                statutes=getattr(args, "statute", None) or [],
                force=bool(getattr(args, "force_refresh", False)),
            )
        if command in ("repair-multiple-choices", "all"):
            run_repair_multiple_choices(
                archive,
                http,
                statutes=getattr(args, "statute", None) or [],
                limit=int(getattr(args, "limit", 0) or 0),
            )
        if command not in ("acquire", "affecting", "refresh", "repair-multiple-choices", "all"):
            raise SystemExit(f"Unknown uk-corpus subcommand: {command}")
        st = archive.stats()
        print(f"\nDone. {st.locator_count:,} locators, {st.total_stored_bytes / 1e6:.1f} MB stored")
    finally:
        archive.close()


__all__ = [
    "PRIMARY_TYPES",
    "SECONDARY_TYPES",
    "UKCorpusEnumerationFailure",
    "UKCorpusEnumerationFallback",
    "UKCorpusEnumerationRepair",
    "UKCorpusEnumerationError",
    "UKEffectsEmptyFeed",
    "do_affecting",
    "do_download",
    "do_enumerate",
    "run_pdf",
    "do_repair_multiple_choices",
    "do_refresh",
    "do_stats",
    "main",
]


if __name__ == "__main__":  # pragma: no cover — convenience for direct execution
    sys.exit("Run via: lawvm uk-corpus <subcommand>")
