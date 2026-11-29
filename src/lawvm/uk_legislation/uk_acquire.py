"""uk_acquire.py — Per-statute UK legislation acquisition helpers.

This module backs ``lawvm uk-acquire``: the single-statute/debug acquisition
surface.  Full-corpus acquisition lives in ``lawvm.tools.uk_corpus`` because it
has different orchestration, rate-limiting, and resumability needs.

The two command surfaces must still share source-state semantics.  Common
classification and Multiple Choices candidate discovery belongs in
``lawvm.uk_legislation.source_state`` rather than in either CLI wrapper.

Handles:
  - Fetching enacted XML for a statute (immutable, stored once).
  - Fetching current XML for a statute (slow-mutable, TTL-governed).
  - Fetching effects feed pages for a statute (slow-mutable, TTL-governed).
  - Fetching one dated rendition for a statute (immutable by statute/date key),
    only when the caller asks for a PIT date explicitly.

Rate limiting and retry are handled by the caller or by the simple internal
HTTP helpers here.  This module is tuned for single-statute interactive use.
"""

import hashlib
import time
import urllib.error
import urllib.request
from dataclasses import dataclass, field
from datetime import date
from typing import Any

from lxml import etree as ET

from lawvm.core.http_identity import LAWVM_USER_AGENT
from lawvm.corpus_store import resolve_farchive_path
from lawvm.core.xml_parse import parse_corpus_xml
from lawvm.uk_legislation.archive_urls import archive_url_for_statute
from lawvm.uk_legislation.source_state import (
    UKSourceStatus,
    classify_uk_statute_xml_acquisition,
    fetch_uk_multiple_choice_candidate_sources,
)

_LEG_BASE = "https://www.legislation.gov.uk"
_USER_AGENT = LAWVM_USER_AGENT

# Default inter-request delay for interactive/single-statute use.
_DEFAULT_DELAY = 0.5

# TTLs (seconds) for mutable resources.
_TTL_CURRENT = 300 * 86400  # ~30 days
_TTL_EFFECTS = 300 * 86400  # ~30 days

# Dated renditions are immutable by (statute, requested date): they are stored
# once under the dated locator and re-observed, never overwritten with a
# different version.
#
# Rule that decides whether a response from a dated locator may enter the
# archive under that key: the document must declare a bounded
# RestrictStartDate/RestrictEndDate window that contains the requested date.
# RestrictEndDate is exclusive (the date the next version starts), matching the
# PIT filter in uk_grafter.  An open-ended response cannot be told apart from a
# superseded rendition the publisher still serves at this locator, so a missing
# bound is refused instead of being read as "still in force".
_DATED_VERSION_WINDOW_RULE_ID = "uk_dated_acquisition_declared_version_window"
_DC_ELEMENTS_NS = "http://purl.org/dc/elements/1.1/"
_DC_TERMS_NS = "http://purl.org/dc/terms/"

_DEFAULT_ARCHIVE_PATH = resolve_farchive_path(
    "uk_legislation.farchive",
    explicit_env="LAWVM_UK_LEGISLATION_FARCHIVE_DB",
)[0]

# ---------------------------------------------------------------------------
# Data types
# ---------------------------------------------------------------------------


@dataclass
class UKAcquirePlan:
    """Dry-run plan: what would be fetched for a single statute."""

    statute_id: str
    enacted_url: str
    enacted_already_cached: bool
    current_url: str
    current_stale: bool
    effects_base_url: str
    effects_stale: bool
    dated_url: str | None = None
    dated_already_cached: bool = False

    def __post_init__(self) -> None:
        for field_name, value in (
            ("statute_id", self.statute_id),
            ("enacted_url", self.enacted_url),
            ("current_url", self.current_url),
            ("effects_base_url", self.effects_base_url),
        ):
            if type(value) is not str or not value.strip():
                raise ValueError(f"acquisition plan {field_name} must be non-empty text")
        if self.dated_url is not None and (
            type(self.dated_url) is not str or not self.dated_url.strip()
        ):
            raise ValueError("acquisition plan dated_url must be non-empty text")
        for field_name, value in (
            ("enacted_already_cached", self.enacted_already_cached),
            ("current_stale", self.current_stale),
            ("effects_stale", self.effects_stale),
            ("dated_already_cached", self.dated_already_cached),
        ):
            if type(value) is not bool:
                raise TypeError(f"acquisition plan {field_name} must be bool")

    def to_dict(self) -> dict[str, Any]:
        d: dict[str, Any] = {
            "statute_id": self.statute_id,
            "enacted_url": self.enacted_url,
            "enacted_already_cached": self.enacted_already_cached,
            "current_url": self.current_url,
            "current_stale": self.current_stale,
            "effects_base_url": self.effects_base_url,
            "effects_stale": self.effects_stale,
        }
        if self.dated_url is not None:
            d["dated_url"] = self.dated_url
            d["dated_already_cached"] = self.dated_already_cached
        return d

    def would_fetch(self) -> list[str]:
        """Return list of URLs that would be fetched (not yet cached or stale)."""
        if self.dated_url is not None:
            return [] if self.dated_already_cached else [self.dated_url]
        urls: list[str] = []
        if not self.enacted_already_cached:
            urls.append(self.enacted_url)
        if self.current_stale:
            urls.append(self.current_url)
        if self.effects_stale:
            urls.append(self.effects_base_url)
        return urls


@dataclass(frozen=True)
class UKDatedVersionMetadata:
    """Publisher-declared identity of one dated rendition.

    ``declared_start_date`` is the rendition's own ``RestrictStartDate``;
    ``declared_end_date`` is its own ``RestrictEndDate`` and is exclusive: it is
    the date the next version starts.  It is ``None`` only for a refused
    response that declared no end, which the gate does not admit.
    ``valid_from`` and ``publisher_modified`` carry ``dcterms:valid`` and
    ``dc:modified`` from the same document when present.
    """

    requested_date: str
    declared_start_date: str
    declared_end_date: str | None
    valid_from: str | None
    publisher_modified: str | None

    def to_dict(self) -> dict[str, Any]:
        d: dict[str, Any] = {
            "requested_date": self.requested_date,
            "declared_start_date": self.declared_start_date,
        }
        if self.declared_end_date is not None:
            d["declared_end_date"] = self.declared_end_date
        if self.valid_from is not None:
            d["valid_from"] = self.valid_from
        if self.publisher_modified is not None:
            d["publisher_modified"] = self.publisher_modified
        return d


@dataclass(frozen=True)
class UKDatedVersionAssessment:
    """Dated-response gate result: the declared metadata and a refusal code."""

    metadata: UKDatedVersionMetadata | None
    error_code: str | None

    @property
    def accepted(self) -> bool:
        return self.error_code is None


@dataclass
class UKAcquireReport:
    """Machine-readable result of a uk-acquire run."""

    statute_id: str
    enacted_fetched: bool = False
    enacted_already_cached: bool = False
    enacted_error: str | None = None
    current_fetched: bool = False
    current_already_cached: bool = False
    current_error: str | None = None
    effects_pages_fetched: int = 0
    effects_already_cached: bool = False
    effects_error: str | None = None
    dated_url: str | None = None
    dated_fetched: bool = False
    dated_already_cached: bool = False
    dated_error: str | None = None
    dated_version: UKDatedVersionMetadata | None = None
    affecting_fetched: int = 0
    affecting_cached: int = 0
    affecting_errors: int = 0
    affecting_events: list[dict[str, Any]] = field(default_factory=list)
    multiple_choice_candidate_sources_fetched: int = 0

    def __post_init__(self) -> None:
        if type(self.statute_id) is not str or not self.statute_id.strip():
            raise ValueError("acquisition report statute_id must be non-empty text")
        for field_name in (
            "enacted_fetched",
            "enacted_already_cached",
            "current_fetched",
            "current_already_cached",
            "dated_fetched",
            "dated_already_cached",
            "effects_already_cached",
        ):
            if type(getattr(self, field_name)) is not bool:
                raise TypeError(f"acquisition report {field_name} must be bool")
        for field_name in (
            "effects_pages_fetched",
            "affecting_fetched",
            "affecting_cached",
            "affecting_errors",
            "multiple_choice_candidate_sources_fetched",
        ):
            value = getattr(self, field_name)
            if type(value) is not int or value < 0:
                raise ValueError(f"acquisition report {field_name} must be non-negative int")
        for field_name in ("enacted_error", "current_error", "effects_error", "dated_error"):
            value = getattr(self, field_name)
            if value is not None and type(value) is not str:
                raise TypeError(f"acquisition report {field_name} must be text or None")
        if self.dated_url is not None and (
            type(self.dated_url) is not str or not self.dated_url.strip()
        ):
            raise ValueError("acquisition report dated_url must be non-empty text or None")
        if self.dated_version is not None and not isinstance(
            self.dated_version, UKDatedVersionMetadata
        ):
            raise TypeError(
                "acquisition report dated_version must be UKDatedVersionMetadata or None"
            )
        if type(self.affecting_events) is not list:
            raise TypeError("acquisition report affecting_events must be a list")
        if any(type(event) is not dict for event in self.affecting_events):
            raise TypeError("acquisition report affecting_events must contain dict values")

    def to_dict(self) -> dict[str, Any]:
        d: dict[str, Any] = {
            "statute_id": self.statute_id,
            "enacted_fetched": self.enacted_fetched,
            "enacted_already_cached": self.enacted_already_cached,
            "current_fetched": self.current_fetched,
            "current_already_cached": self.current_already_cached,
            "effects_pages_fetched": self.effects_pages_fetched,
            "effects_already_cached": self.effects_already_cached,
            "affecting_fetched": self.affecting_fetched,
            "affecting_cached": self.affecting_cached,
            "affecting_errors": self.affecting_errors,
            "multiple_choice_candidate_sources_fetched": (
                self.multiple_choice_candidate_sources_fetched
            ),
        }
        if self.enacted_error:
            d["enacted_error"] = self.enacted_error
        if self.current_error:
            d["current_error"] = self.current_error
        if self.effects_error:
            d["effects_error"] = self.effects_error
        if self.dated_url is not None:
            d["dated_url"] = self.dated_url
            d["dated_fetched"] = self.dated_fetched
            d["dated_already_cached"] = self.dated_already_cached
            d["dated_version_rule"] = _DATED_VERSION_WINDOW_RULE_ID
        if self.dated_error:
            d["dated_error"] = self.dated_error
        if self.dated_version is not None:
            d["dated_version"] = self.dated_version.to_dict()
        if self.affecting_events:
            d["affecting_events"] = self.affecting_events
        return d

    @property
    def has_errors(self) -> bool:
        return bool(
            self.enacted_error
            or self.current_error
            or self.effects_error
            or self.dated_error
            or self.affecting_errors
        )


# ---------------------------------------------------------------------------
# Internal HTTP helpers
# ---------------------------------------------------------------------------


def _http_get(url: str, delay: float = _DEFAULT_DELAY, last_time: list[float] | None = None) -> tuple[bytes | None, int | None]:
    """Fetch URL with minimal rate-limiting.

    Returns ``(data, status_code)`` where data is None on failure.
    ``last_time`` is a one-element list used as a mutable counter for delay.
    """
    if last_time is not None and last_time:
        elapsed = time.monotonic() - last_time[0]
        if elapsed < delay:
            time.sleep(delay - elapsed)

    req = urllib.request.Request(url, headers={"User-Agent": _USER_AGENT})
    try:
        with urllib.request.urlopen(req, timeout=60) as resp:
            data = resp.read()
            if last_time is not None:
                last_time[:] = [time.monotonic()]
            return data, getattr(resp, "status", 200)
    except urllib.error.HTTPError as exc:
        if exc.code == 300:
            data = exc.read()
            if last_time is not None:
                last_time[:] = [time.monotonic()]
            return data, exc.code
        if last_time is not None:
            last_time[:] = [time.monotonic()]
        return None, exc.code
    except (urllib.error.URLError, TimeoutError, ConnectionError, OSError):
        if last_time is not None:
            last_time[:] = [time.monotonic()]
        return None, None


def _is_stale(archive: Any, url: str, ttl: float) -> bool:
    """Return True if locator is missing or last_confirmed_at > ttl seconds ago."""
    spans = archive.history(url)
    if not spans:
        return True
    last = spans[-1].last_confirmed_at
    if last is None:
        return True
    return (time.time() - last.timestamp()) > ttl


def _store_if_new(archive: Any, url: str, data: bytes, sc: str = "xml") -> bool:
    """Store only if content digest differs from what is already stored."""
    spans = archive.history(url)
    digest = hashlib.sha256(data).hexdigest()
    if spans:
        if spans[-1].digest == digest:
            observe = getattr(archive, "observe", None)
            if callable(observe):
                observe(url, digest)
            return False
    archive.store(url, data, storage_class=sc)
    return True


def _parse_statute_id(statute_id: str) -> tuple[str, str, str]:
    """Parse 'act_type/year/number' -> (act_type, year, number)."""
    parts = statute_id.strip("/").split("/")
    if len(parts) != 3 or not all(parts):
        raise ValueError(f"invalid UK statute id: {statute_id!r}  (expected act_type/year/number, e.g. ukpga/2020/17)")
    return parts[0], parts[1], parts[2]


def normalize_pit_date(value: str) -> str:
    """Return *value* as canonical ``YYYY-MM-DD`` text, or raise ``ValueError``."""

    if type(value) is not str:
        raise TypeError("pit_date must be ISO date text")
    try:
        parsed = date.fromisoformat(value)
    except ValueError as exc:
        raise ValueError(f"pit_date must be YYYY-MM-DD, got {value!r}") from exc
    if len(value) != 10:
        raise ValueError(f"pit_date must be YYYY-MM-DD, got {value!r}")
    return parsed.isoformat()


def _publisher_iso_date(value: str | None) -> str | None:
    """Return canonical ``YYYY-MM-DD`` for a publisher date, else ``None``."""

    if value is None or len(value) != 10:
        return None
    try:
        return date.fromisoformat(value).isoformat()
    except ValueError:
        return None


def _metadata_text(root: ET._Element, tag: str, namespace: str) -> str | None:
    element = root.find(f".//{{{namespace}}}{tag}")
    if element is None or element.text is None:
        return None
    text = element.text.strip()
    return text or None


def assess_uk_dated_version(
    data: bytes,
    *,
    requested_date: str,
) -> UKDatedVersionAssessment:
    """Gate a dated-locator response on the publisher's declared version window.

    The window is the document's own ``RestrictStartDate``/``RestrictEndDate``,
    and both bounds must be declared.  ``RestrictEndDate`` is exclusive: it is
    the date the next version starts, matching the PIT filter in
    ``uk_grafter._is_zombie``.  A response whose window does not contain
    *requested_date* is not the rendition in force on that date; the caller must
    not store it under the dated key.  A response with no end bound is refused
    as well: an open-ended rendition is indistinguishable from a superseded one
    served at the same locator, which is the shape this lane must not admit.
    """

    requested = normalize_pit_date(requested_date)
    try:
        root = parse_corpus_xml(data)
    except ET.XMLSyntaxError:
        return UKDatedVersionAssessment(None, "dated_version_unparseable")

    root_name = str(root.tag).rsplit("}", 1)[-1]
    if root_name != "Legislation":
        return UKDatedVersionAssessment(None, "unexpected_dated_version_root")

    raw_start = root.get("RestrictStartDate")
    declared_start = _publisher_iso_date(raw_start)
    if declared_start is None:
        return UKDatedVersionAssessment(None, "dated_version_start_date_missing")

    raw_end = root.get("RestrictEndDate")
    declared_end = _publisher_iso_date(raw_end)
    if raw_end and declared_end is None:
        return UKDatedVersionAssessment(None, "dated_version_end_date_unreadable")

    metadata = UKDatedVersionMetadata(
        requested_date=requested,
        declared_start_date=declared_start,
        declared_end_date=declared_end,
        valid_from=_publisher_iso_date(_metadata_text(root, "valid", _DC_TERMS_NS)),
        publisher_modified=_metadata_text(root, "modified", _DC_ELEMENTS_NS),
    )
    if declared_start > requested:
        return UKDatedVersionAssessment(
            metadata, "dated_version_starts_after_requested_date"
        )
    if declared_end is not None and declared_end <= requested:
        return UKDatedVersionAssessment(
            metadata, "dated_version_ends_at_or_before_requested_date"
        )
    if metadata.valid_from is not None and metadata.valid_from > requested:
        return UKDatedVersionAssessment(
            metadata, "dated_version_valid_from_after_requested_date"
        )
    if declared_end is None:
        return UKDatedVersionAssessment(metadata, "dated_version_end_date_missing")
    return UKDatedVersionAssessment(metadata, None)


def _source_fetch_error(data: bytes | None, http_status: int | None) -> str | None:
    if not data:
        return f"http_{http_status}" if http_status else "transport_error"
    return classify_uk_statute_xml_acquisition(data).error_code


def _source_cached_available(archive: Any, url: str) -> bool:
    if not archive.has(url):
        return False
    data = archive.get(url)
    return classify_uk_statute_xml_acquisition(data).available


def _fetch_multiple_choice_candidate_sources(
    archive: Any,
    blob: bytes | None,
    *,
    include_current: bool,
    include_enacted: bool,
    delay: float,
    timer: list[float],
    source_url: str = "",
) -> int:
    return fetch_uk_multiple_choice_candidate_sources(
        blob,
        include_current=include_current,
        include_enacted=include_enacted,
        source_url=source_url,
        cached_available=lambda url: _source_cached_available(archive, url),
        fetch=lambda url: _http_get(url, delay=delay, last_time=timer),
        source_error=_source_fetch_error,
        store_available=lambda url, data: _store_if_new(archive, url, data, "xml"),
    )


def _parse_effects_feed(data: bytes) -> tuple[ET._Element | None, str | None]:
    """Parse one effects response and reject XML that is not an Atom feed."""
    try:
        root = parse_corpus_xml(data)
    except ET.XMLSyntaxError:
        return None, "malformed_effects_feed"
    root_name = str(root.tag).rsplit("}", 1)[-1].casefold()
    if root_name != "feed":
        return None, "unexpected_effects_feed_root"
    return root, None


# ---------------------------------------------------------------------------
# Per-statute acquisition logic
# ---------------------------------------------------------------------------


def build_acquire_plan(
    statute_id: str,
    archive: Any,
    *,
    pit_date: str | None = None,
) -> UKAcquirePlan:
    """Build a dry-run plan showing what would be fetched for *statute_id*.

    Does NOT make any network requests.
    """
    act_type, year, number = _parse_statute_id(statute_id)
    base = f"{_LEG_BASE}/{act_type}/{year}/{number}"
    enacted_url = f"{base}/enacted/data.xml"
    current_url = f"{base}/data.xml"
    effects_base_url = f"{_LEG_BASE}/changes/affected/{act_type}/{year}/{number}/data.feed?results-count=50&sort=modified"

    enacted_cached = _source_cached_available(archive, enacted_url)
    current_stale = _is_stale(archive, current_url, _TTL_CURRENT)
    effects_stale = _is_stale(archive, effects_base_url, _TTL_EFFECTS)

    dated_url = None
    dated_cached = False
    if pit_date is not None:
        dated_url = archive_url_for_statute(
            f"{act_type}/{year}/{number}",
            pit_date=normalize_pit_date(pit_date),
            enacted=False,
        )
        dated_cached = _source_cached_available(archive, dated_url)

    return UKAcquirePlan(
        statute_id=statute_id,
        enacted_url=enacted_url,
        enacted_already_cached=enacted_cached,
        current_url=current_url,
        current_stale=current_stale,
        effects_base_url=effects_base_url,
        effects_stale=effects_stale,
        dated_url=dated_url,
        dated_already_cached=dated_cached,
    )


def _fetch_effects_pages_for_statute(
    act_type: str,
    year: str,
    number: str,
    archive: Any,
    delay: float,
    timer: list[float],
    *,
    force: bool = False,
) -> tuple[int, str | None]:
    """Fetch effects feed pages for one statute.

    Returns ``(pages_fetched, error_message_or_None)``.
    """
    base = f"{_LEG_BASE}/changes/affected/{act_type}/{year}/{number}/data.feed"
    p1_url = f"{base}?results-count=50&sort=modified"

    if not force and not _is_stale(archive, p1_url, _TTL_EFFECTS):
        return 0, None  # already fresh

    data, status = _http_get(p1_url, delay=delay, last_time=timer)
    if not data:
        return 0, f"http_{status}" if status else "transport_error"

    root, parse_error = _parse_effects_feed(data)
    if parse_error is not None or root is None:
        # Do not cache or count a malformed effects response as a successful
        # one-page feed. Treating parse failure as ``total_pages=1`` silently
        # narrows the source effects stream and makes a corrupt response look
        # complete to the single-statute CLI.
        return 0, parse_error or "malformed_effects_feed"

    el = root.find(".//{http://www.legislation.gov.uk/namespaces/legislation}totalPages")
    page_count_text = (el.text or "").strip() if el is not None else ""
    if not page_count_text:
        total_pages = 1
    else:
        try:
            total_pages = int(page_count_text)
        except (TypeError, ValueError):
            return 0, "invalid_effects_page_count"
        if total_pages < 0:
            return 0, "invalid_effects_page_count"

    _store_if_new(archive, p1_url, data, "xml")
    pages_fetched = 1

    for p in range(2, total_pages + 1):
        purl = f"{p1_url}&page={p}"
        if not force and not _is_stale(archive, purl, _TTL_EFFECTS):
            continue
        pdata, pstatus = _http_get(purl, delay=delay, last_time=timer)
        if not pdata:
            return pages_fetched, f"http_{pstatus}" if pstatus else "transport_error"
        _page_root, page_parse_error = _parse_effects_feed(pdata)
        if page_parse_error is not None:
            return pages_fetched, page_parse_error
        _store_if_new(archive, purl, pdata, "xml")
        pages_fetched += 1

    return pages_fetched, None


def _acquire_dated_rendition(
    statute_id: str,
    archive: Any,
    *,
    pit_date: str,
    force_refresh: bool,
    delay: float,
    verbose: bool,
) -> UKAcquireReport:
    """Fetch and store the rendition in force on *pit_date* at its dated locator.

    The lane is targeted: it requests only the dated locator the PIT replay
    reads and never substitutes the undated ``data.xml`` response for that key.
    Only a response that declares both window bounds is considered, and its
    window must contain the requested date; anything else is refused without a
    dated write, so a superseded open-ended rendition cannot take the key.  The
    key is immutable by default; ``force_refresh`` re-observes it and records a
    new span when the publisher revised the bytes, and a refused refresh leaves
    an already admitted entry in place.
    """

    requested = normalize_pit_date(pit_date)
    act_type, year, number = _parse_statute_id(statute_id)
    dated_url = archive_url_for_statute(
        f"{act_type}/{year}/{number}",
        pit_date=requested,
        enacted=False,
    )
    report = UKAcquireReport(statute_id=statute_id, dated_url=dated_url)
    timer: list[float] = [0.0]

    if not force_refresh and _source_cached_available(archive, dated_url):
        data = archive.get(dated_url)
        report.dated_already_cached = True
        if verbose:
            print(f"  dated({requested}): cached  {dated_url}")
    else:
        data, status = _http_get(dated_url, delay=delay, last_time=timer)
        error = _source_fetch_error(data, status)
        if error is not None:
            report.dated_error = error
            if verbose:
                print(f"  dated({requested}): ERROR {error}  {dated_url}")
            return report

    if data is None:
        raise AssertionError("invariant violated: dated response is not None")
    assessment = assess_uk_dated_version(data, requested_date=requested)
    report.dated_version = assessment.metadata
    if assessment.error_code is not None:
        report.dated_error = assessment.error_code
        if verbose:
            print(f"  dated({requested}): REFUSED {assessment.error_code}  {dated_url}")
        return report

    if report.dated_already_cached:
        return report

    _store_if_new(archive, dated_url, data, "xml")
    report.dated_fetched = True
    if verbose:
        print(f"  dated({requested}): fetched  {len(data):,} bytes  {dated_url}")
    return report


def acquire_statute(
    statute_id: str,
    archive: Any,
    *,
    enacted_only: bool = False,
    affecting: bool = False,
    pit_date: str | None = None,
    force_refresh: bool = False,
    delay: float = _DEFAULT_DELAY,
    verbose: bool = False,
) -> UKAcquireReport:
    """Download enacted XML, current XML, and effects feed pages for *statute_id*.

    Args:
        statute_id:     UK statute ID, e.g. ``ukpga/2020/17``.
        archive:        Open :class:`farchive.Farchive` instance.
        enacted_only:   Only fetch enacted XML; skip current + effects.
        affecting:      Also run affecting-act prefetch after primary fetch.
        pit_date:       Fetch only the rendition in force on this ``YYYY-MM-DD``
                        date and store it at its dated locator, which is the
                        locator PIT replay reads.  Cannot be combined with
                        ``enacted_only`` or ``affecting``.
        force_refresh:  Re-fetch mutable resources even if TTL says fresh.
        delay:          Seconds between HTTP requests.
        verbose:        Print progress lines to stdout.
    """
    if pit_date is not None:
        if enacted_only or affecting:
            raise ValueError(
                "pit_date acquisition is a targeted dated fetch; "
                "it cannot be combined with enacted_only or affecting"
            )
        return _acquire_dated_rendition(
            statute_id,
            archive,
            pit_date=pit_date,
            force_refresh=force_refresh,
            delay=delay,
            verbose=verbose,
        )

    act_type, year, number = _parse_statute_id(statute_id)
    base = f"{_LEG_BASE}/{act_type}/{year}/{number}"
    enacted_url = f"{base}/enacted/data.xml"
    current_url = f"{base}/data.xml"

    report = UKAcquireReport(statute_id=statute_id)
    timer: list[float] = [0.0]

    # --- Enacted XML (immutable: store once) ---
    if _source_cached_available(archive, enacted_url):
        report.enacted_already_cached = True
        if verbose:
            print(f"  enacted: cached  {enacted_url}")
    else:
        data, status = _http_get(enacted_url, delay=delay, last_time=timer)
        error = _source_fetch_error(data, status)
        if data and error == UKSourceStatus.MULTIPLE_CHOICES.value:
            report.multiple_choice_candidate_sources_fetched += (
                _fetch_multiple_choice_candidate_sources(
                    archive,
                    data,
                    include_current=not enacted_only,
                    include_enacted=True,
                    delay=delay,
                    timer=timer,
                    source_url=enacted_url,
                )
            )
            report.enacted_error = error
            if verbose:
                print(f"  enacted: ERROR {report.enacted_error}  {enacted_url}")
        elif data and error is None:
            archive.store(enacted_url, data, storage_class="xml")
            report.enacted_fetched = True
            if verbose:
                print(f"  enacted: fetched  {len(data):,} bytes  {enacted_url}")
        else:
            report.enacted_error = error
            if verbose:
                print(f"  enacted: ERROR {report.enacted_error}  {enacted_url}")

    if enacted_only:
        return report

    # --- Current XML (slow-mutable: TTL-governed) ---
    if (
        not force_refresh
        and _source_cached_available(archive, current_url)
        and not _is_stale(archive, current_url, _TTL_CURRENT)
    ):
        report.current_already_cached = True
        if verbose:
            print(f"  current: cached  {current_url}")
    else:
        data, status = _http_get(current_url, delay=delay, last_time=timer)
        error = _source_fetch_error(data, status)
        if data and error == UKSourceStatus.MULTIPLE_CHOICES.value:
            report.multiple_choice_candidate_sources_fetched += (
                _fetch_multiple_choice_candidate_sources(
                    archive,
                    data,
                    include_current=True,
                    include_enacted=True,
                    delay=delay,
                    timer=timer,
                    source_url=current_url,
                )
            )
            report.current_error = error
            if verbose:
                print(f"  current: ERROR {report.current_error}  {current_url}")
        elif data and error is None:
            _store_if_new(archive, current_url, data, "xml")
            report.current_fetched = True
            if verbose:
                print(f"  current: fetched  {len(data):,} bytes  {current_url}")
        else:
            report.current_error = error
            if verbose:
                print(f"  current: ERROR {report.current_error}  {current_url}")

    # --- Effects feed pages (slow-mutable: TTL-governed) ---
    pages_fetched, err = _fetch_effects_pages_for_statute(
        act_type,
        year,
        number,
        archive,
        delay=delay,
        timer=timer,
        force=force_refresh,
    )
    if err:
        report.effects_error = err
        if verbose:
            print(f"  effects: ERROR {err}")
    elif pages_fetched == 0:
        report.effects_already_cached = True
        if verbose:
            print("  effects: cached")
    else:
        report.effects_pages_fetched = pages_fetched
        if verbose:
            print(f"  effects: fetched {pages_fetched} page(s)")

    # --- Affecting acts (optional) ---
    if affecting:
        from lawvm.uk_legislation.uk_prefetch import fetch_missing_for_statute

        prefetch = fetch_missing_for_statute(
            statute_id,
            archive,
            delay=delay,
            dry_run=False,
            verbose=verbose,
        )
        report.affecting_fetched = prefetch.fetched_count
        report.affecting_cached = prefetch.already_cached_count
        report.affecting_errors = prefetch.error_count
        report.affecting_events = list(prefetch.events)

    return report
