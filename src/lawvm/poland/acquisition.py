"""Rate-limited, resumable Polish ELI acquisition into ``data/poland.farchive``.

Acquisition is staged deliberately:

1. pin the OpenAPI document;
2. enumerate publisher/year inventories;
3. fetch act details (the dependency for ``texts[]``);
4. fetch references, structure, HTML/PDF, listed files, and official journal
   landing pages;
5. discover and fetch each official journal PDF;
6. persist an immutable source-account head and manifest.

Workers are parallel within a phase, never across dependency phases.  A
global per-process limiter defaults to four workers and four requests/second;
the upstream documentation reviewed for this frontend publishes no rate-limit
contract, so the defaults are intentionally conservative and configurable.
"""

from __future__ import annotations

import threading
import time
import urllib.error
import urllib.request
from collections.abc import Iterable, Mapping, Sequence
from concurrent.futures import Future, ThreadPoolExecutor, as_completed
from dataclasses import dataclass
from datetime import datetime, timezone
from hashlib import sha256
from pathlib import Path
from threading import local
from typing import Final, Protocol, cast

from lawvm.poland.eli_api import (
    PLApiParseError,
    PLApiResourceKind,
    PLResourceRequest,
    build_act_resource_requests,
    build_index_request,
    build_official_pdf_request,
    build_openapi_request,
    build_publishers_request,
    discover_official_pdf_links,
    is_official_publication_pdf_link,
    parse_poland_publisher_index_bytes,
    parse_poland_publication_index_bytes,
)
from lawvm.poland.identifiers import PLPublicationRef
from lawvm.poland.source_accounts import (
    PLArchiveWriter,
    PLSourceAccount,
    PLSourceAccountResidual,
    build_source_account,
    persist_source_account,
)
from lawvm.poland.source_manifestations import (
    PLObservationStatus,
    PLResponseObservation,
)
from lawvm.poland.sources import PolandActMetadata, PolandMetadataParseError, parse_poland_act_metadata_bytes
from lawvm.poland.storage import poland_storage_class
from lawvm.substrate.canonical_json import JsonValue


POLAND_DEFAULT_ARCHIVE = Path(__file__).resolve().parents[3] / "data" / "poland.farchive"
POLAND_DEFAULT_WORKERS: Final[int] = 4
POLAND_DEFAULT_MIN_INTERVAL_SECONDS: Final[float] = 0.25
POLAND_DEFAULT_RETRIES: Final[int] = 4
POLAND_DEFAULT_TIMEOUT_SECONDS: Final[float] = 30.0
POLAND_USER_AGENT: Final[str] = "LawVM/0.1 (Poland source acquisition; contact repository maintainers)"


class PLTransportError(RuntimeError):
    """Typed transport failure retained as a response residual."""


@dataclass(frozen=True, slots=True)
class PLHttpResponse:
    status: int
    url: str
    body: bytes
    headers: Mapping[str, str]


class PLTransport(Protocol):
    def fetch(self, url: str, *, timeout_seconds: float, user_agent: str) -> PLHttpResponse: ...


class PLArchive(PLArchiveWriter, Protocol):
    def has(self, locator: str, *, max_age_hours: float = float("inf")) -> bool: ...

    def get(self, locator: str) -> bytes | None: ...

    def history(self, locator: str) -> Sequence["PLArchiveHistoryRow"]: ...

    def close(self) -> None: ...


class PLArchiveHistoryRow(Protocol):
    last_metadata: Mapping[str, object] | None


class PLArchiveFactory(Protocol):
    def __call__(self, path: Path) -> PLArchive: ...


class PLUrllibTransport:
    """Small standard-library transport with explicit response status rows."""

    def fetch(self, url: str, *, timeout_seconds: float, user_agent: str) -> PLHttpResponse:
        request = urllib.request.Request(
            url,
            headers={
                "Accept": "application/json, text/html, application/pdf, text/plain, */*",
                "User-Agent": user_agent,
            },
            method="GET",
        )
        try:
            with urllib.request.urlopen(request, timeout=timeout_seconds) as response:
                headers = {key.lower(): value for key, value in response.headers.items()}
                return PLHttpResponse(
                    status=int(response.status),
                    url=str(response.url),
                    body=response.read(),
                    headers=headers,
                )
        except urllib.error.HTTPError as exc:
            headers = {key.lower(): value for key, value in exc.headers.items()}
            return PLHttpResponse(
                status=int(exc.code),
                url=url,
                body=b"",
                headers=headers,
            )
        except (urllib.error.URLError, TimeoutError, OSError) as exc:
            raise PLTransportError(f"transport failed for {url}: {exc}") from exc


@dataclass(frozen=True, slots=True)
class PLAcquisitionConfig:
    workers: int = POLAND_DEFAULT_WORKERS
    min_interval_seconds: float = POLAND_DEFAULT_MIN_INTERVAL_SECONDS
    retries: int = POLAND_DEFAULT_RETRIES
    timeout_seconds: float = POLAND_DEFAULT_TIMEOUT_SECONDS
    user_agent: str = POLAND_USER_AGENT
    force_refresh: bool = False

    def __post_init__(self) -> None:
        if self.workers < 1 or self.workers > 8:
            raise ValueError("Poland acquisition workers must be between 1 and 8")
        if self.min_interval_seconds < 0:
            raise ValueError("Poland acquisition min_interval_seconds must be non-negative")
        if self.retries < 0:
            raise ValueError("Poland acquisition retries must be non-negative")
        if self.timeout_seconds <= 0:
            raise ValueError("Poland acquisition timeout_seconds must be positive")
        if not self.user_agent:
            raise ValueError("Poland acquisition user_agent is required")


class _RateLimiter:
    def __init__(self, min_interval_seconds: float) -> None:
        self._min_interval_seconds = min_interval_seconds
        self._lock = threading.Lock()
        self._last_started = 0.0

    def wait(self) -> None:
        with self._lock:
            now = time.monotonic()
            delay = self._min_interval_seconds - (now - self._last_started)
            if delay > 0:
                time.sleep(delay)
            self._last_started = time.monotonic()


@dataclass(frozen=True, slots=True)
class PLAcquisitionItem:
    observation: PLResponseObservation
    payload: bytes | None
    residual: PLSourceAccountResidual | None


@dataclass(frozen=True, slots=True)
class PLPolandAcquisitionReport:
    archive_path: str
    account: PLSourceAccount
    index_rows: int
    parsed_detail_rows: int
    head_locator: str
    manifest_locator: str

    def to_jsonable(self) -> dict[str, JsonValue]:
        return {
            "schema": "lawvm.poland.acquisition_report.v1",
            "archive_path": self.archive_path,
            "account": self.account.to_jsonable(),
            "index_rows": self.index_rows,
            "parsed_detail_rows": self.parsed_detail_rows,
            "head_locator": self.head_locator,
            "manifest_locator": self.manifest_locator,
            "replay_authorized": False,
        }


def _now_iso() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z")


def _default_archive_factory(path: Path) -> PLArchive:
    from farchive import Farchive

    return cast(PLArchive, Farchive(path))


def _residual_for(
    request: PLResourceRequest,
    observation: PLResponseObservation,
    *,
    code: str,
    reason: str,
    blocking: bool | None = None,
) -> PLSourceAccountResidual:
    return PLSourceAccountResidual(
        residual_id=f"{observation.observation_id}:{code}",
        code=code,
        request_id=request.request_id,
        locator=request.locator,
        reason=reason,
        blocking=request.required if blocking is None else blocking,
        snippet=observation.bounded_preview,
    )


class PLPolandAcquirer:
    """Phase-aware acquisition runner; no parser or replay authority."""

    def __init__(
        self,
        archive_path: Path = POLAND_DEFAULT_ARCHIVE,
        *,
        config: PLAcquisitionConfig | None = None,
        transport: PLTransport | None = None,
        archive_factory: PLArchiveFactory = _default_archive_factory,
    ) -> None:
        self.archive_path = archive_path
        self.config = config or PLAcquisitionConfig()
        self.transport = transport or PLUrllibTransport()
        self.archive_factory = archive_factory
        self._limiter = _RateLimiter(self.config.min_interval_seconds)
        self._thread_local = local()

    def _archive(self) -> PLArchive:
        archive = getattr(self._thread_local, "archive", None)
        if archive is None:
            archive = self.archive_factory(self.archive_path)
            self._thread_local.archive = archive
        return cast(PLArchive, archive)

    def close_thread_archive(self) -> None:
        archive = getattr(self._thread_local, "archive", None)
        if archive is not None:
            archive.close()
            self._thread_local.archive = None

    @staticmethod
    def _previous_observation_id(archive: PLArchive, locator: str) -> str | None:
        history = archive.history(locator)
        if not history:
            return None
        metadata = history[0].last_metadata
        if metadata is None:
            return None
        observation_id = metadata.get("observation_id")
        return observation_id if isinstance(observation_id, str) else None

    def fetch_request(self, request: PLResourceRequest) -> PLAcquisitionItem:
        archive = self._archive()
        if not self.config.force_refresh and archive.has(request.locator):
            cached = archive.get(request.locator)
            if cached is not None:
                observation = PLResponseObservation.fetched(
                    request,
                    cached,
                    observed_at=_now_iso(),
                    http_status=200,
                    cache_hit=True,
                )
                return PLAcquisitionItem(observation=observation, payload=cached, residual=None)
            observation = PLResponseObservation.failed(
                request,
                observed_at=_now_iso(),
                status=PLObservationStatus.TRANSPORT_ERROR,
                reason="archive reported a cached locator but returned no bytes",
            )
            return PLAcquisitionItem(
                observation=observation,
                payload=None,
                residual=_residual_for(
                    request,
                    observation,
                    code="POLAND.ARCHIVE.CACHE_READ",
                    reason="cached response could not be read from poland.farchive",
                ),
            )

        retryable_statuses = frozenset({429, 500, 502, 503, 504})
        last_failure: PLAcquisitionItem | None = None
        for attempt in range(self.config.retries + 1):
            self._limiter.wait()
            try:
                response = self.transport.fetch(
                    request.locator,
                    timeout_seconds=self.config.timeout_seconds,
                    user_agent=self.config.user_agent,
                )
            except PLTransportError as exc:
                observation = PLResponseObservation.failed(
                    request,
                    observed_at=_now_iso(),
                    status=PLObservationStatus.TRANSPORT_ERROR,
                    reason=str(exc),
                )
                last_failure = PLAcquisitionItem(
                    observation=observation,
                    payload=None,
                    residual=_residual_for(
                        request,
                        observation,
                        code="POLAND.ACQUISITION.TRANSPORT",
                        reason=str(exc),
                    ),
                )
                if attempt >= self.config.retries:
                    return last_failure
                time.sleep(min(2.0**attempt, 30.0))
                continue

            if response.status == 200:
                content_length = response.headers.get("content-length")
                if content_length is not None:
                    try:
                        expected_length = int(content_length)
                    except ValueError:
                        expected_length = -1
                    if expected_length < 0 or expected_length != len(response.body):
                        observation = PLResponseObservation.failed(
                            request,
                            observed_at=_now_iso(),
                            status=PLObservationStatus.HTTP_ERROR,
                            http_status=response.status,
                            reason=(
                                "content-length mismatch: "
                                f"header={content_length!r}, bytes={len(response.body)}"
                            ),
                            headers=response.headers,
                        )
                        return PLAcquisitionItem(
                            observation=observation,
                            payload=None,
                            residual=_residual_for(
                                request,
                                observation,
                                code="POLAND.ACQUISITION.CONTENT_LENGTH",
                                reason=observation.failure_reason,
                            ),
                        )
                observation = PLResponseObservation.fetched(
                    request,
                    response.body,
                    observed_at=_now_iso(),
                    http_status=response.status,
                    headers=response.headers,
                    supersedes_observation_id=self._previous_observation_id(archive, request.locator),
                )
                archive.store(
                    request.locator,
                    response.body,
                    storage_class=poland_storage_class(response.body),
                    metadata={
                        "observation_id": observation.observation_id,
                        "resource_kind": request.kind.value,
                        "source_kind": request.source_kind.value,
                        "replay_authorized": "false",
                    },
                )
                return PLAcquisitionItem(observation=observation, payload=response.body, residual=None)

            status = (
                PLObservationStatus.NOT_FOUND
                if response.status == 404
                else PLObservationStatus.HTTP_ERROR
            )
            observation = PLResponseObservation.failed(
                request,
                observed_at=_now_iso(),
                status=status,
                http_status=response.status,
                reason=f"HTTP {response.status} from upstream",
                headers=response.headers,
            )
            last_failure = PLAcquisitionItem(
                observation=observation,
                payload=None,
                residual=_residual_for(
                    request,
                    observation,
                    code=(
                        "POLAND.ACQUISITION.NOT_FOUND"
                        if response.status == 404
                        else "POLAND.ACQUISITION.HTTP_ERROR"
                    ),
                    reason=f"HTTP {response.status} from upstream",
                ),
            )
            if response.status not in retryable_statuses or attempt >= self.config.retries:
                return last_failure
            retry_after = response.headers.get("retry-after", "")
            try:
                delay = max(0.0, min(float(retry_after), 120.0)) if retry_after else min(2.0**attempt, 30.0)
            except ValueError:
                delay = min(2.0**attempt, 30.0)
            time.sleep(delay)
        if last_failure is None:
            raise RuntimeError("acquisition ended without a response or failure row")
        return last_failure

    def fetch_requests(self, requests: Iterable[PLResourceRequest]) -> tuple[PLAcquisitionItem, ...]:
        request_rows = tuple(requests)
        if not request_rows:
            return ()
        items: list[PLAcquisitionItem] = []
        with ThreadPoolExecutor(max_workers=self.config.workers) as pool:
            futures: dict[Future[PLAcquisitionItem], PLResourceRequest] = {
                pool.submit(self._fetch_request_and_close, request): request
                for request in request_rows
            }
            for future in as_completed(futures):
                items.append(future.result())
        return tuple(sorted(items, key=lambda item: item.observation.observation_id))

    def _fetch_request_and_close(self, request: PLResourceRequest) -> PLAcquisitionItem:
        try:
            return self.fetch_request(request)
        finally:
            self.close_thread_archive()

    def acquire(
        self,
        *,
        publisher: str = "DU",
        years: Iterable[int] = range(2012, datetime.now().year + 1),
        max_publications: int | None = None,
        publication_ids: Iterable[str] | None = None,
        account_id: str | None = None,
    ) -> PLPolandAcquisitionReport:
        """Run the staged acquisition and persist its immutable account."""

        started_at = _now_iso()
        account_id = account_id or f"{publisher.lower()}-{started_at.replace(':', '').replace('-', '')}"
        observations: list[PLResponseObservation] = []
        residuals: list[PLSourceAccountResidual] = []
        requested_years = tuple(sorted(set(years)))

        openapi_item = self.fetch_requests((build_openapi_request(),))[0]
        observations.append(openapi_item.observation)
        if openapi_item.residual is not None:
            residuals.append(openapi_item.residual)
        openapi_hash = openapi_item.observation.payload_sha256 or "unavailable"

        publisher_item = self.fetch_requests((build_publishers_request(),))[0]
        observations.append(publisher_item.observation)
        residuals.extend(
            [publisher_item.residual] if publisher_item.residual is not None else []
        )
        publisher_inventory_hash = publisher_item.observation.payload_sha256 or "unavailable"
        available_years: tuple[int, ...] = requested_years
        if publisher_item.payload is not None and publisher_item.observation.status is PLObservationStatus.FETCHED:
            try:
                publisher_rows = parse_poland_publisher_index_bytes(publisher_item.payload)
            except (PLApiParseError, ValueError) as exc:
                residuals.append(
                    PLSourceAccountResidual(
                        residual_id=f"{account_id}:publisher-index-parse",
                        code="POLAND.DISCOVERY.PUBLISHER_INDEX_PARSE",
                        request_id="index:publishers",
                        locator=build_publishers_request().locator,
                        reason=str(exc),
                        blocking=True,
                    )
                )
            else:
                publisher_row = next(
                    (row for row in publisher_rows if row.code == publisher),
                    None,
                )
                if publisher_row is None:
                    residuals.append(
                        PLSourceAccountResidual(
                            residual_id=f"{account_id}:publisher-missing",
                            code="POLAND.DISCOVERY.PUBLISHER_MISSING",
                            request_id="index:publishers",
                            locator=build_publishers_request().locator,
                            reason=f"publisher {publisher!r} was not present in /acts",
                            blocking=True,
                        )
                    )
                else:
                    available = set(publisher_row.years)
                    unavailable = tuple(year for year in requested_years if year not in available)
                    if unavailable:
                        residuals.append(
                            PLSourceAccountResidual(
                                residual_id=f"{account_id}:years-unavailable",
                                code="POLAND.DISCOVERY.YEAR_NOT_PUBLISHED",
                                request_id="index:publishers",
                                locator=build_publishers_request().locator,
                                reason=f"requested years absent from publisher universe: {unavailable}",
                                blocking=True,
                            )
                        )
                    available_years = tuple(year for year in requested_years if year in available)

        index_requests = tuple(build_index_request(publisher, year) for year in available_years)
        index_items = self.fetch_requests(index_requests)
        observations.extend(item.observation for item in index_items)
        residuals.extend(item.residual for item in index_items if item.residual is not None)
        publications: dict[str, PLPublicationRef] = {}
        index_rows = 0
        for item in index_items:
            if item.payload is None or item.observation.status is not PLObservationStatus.FETCHED:
                continue
            try:
                rows = parse_poland_publication_index_bytes(item.payload)
            except (PLApiParseError, ValueError) as exc:
                residuals.append(
                    _residual_for(
                        build_index_request(publisher, 0),
                        item.observation,
                        code="POLAND.DISCOVERY.INDEX_PARSE",
                        reason=str(exc),
                    )
                )
                continue
            index_rows += len(rows)
            for row in rows:
                key = row.publication.identity_key
                if key in publications:
                    residuals.append(
                        _residual_for(
                            build_index_request(publisher, row.publication.year),
                            item.observation,
                            code="POLAND.DISCOVERY.DUPLICATE_PUBLICATION",
                            reason=f"duplicate publication identity {key}",
                            blocking=True,
                        )
                    )
                else:
                    publications[key] = row.publication
        publication_rows = tuple(sorted(publications.values(), key=lambda item: item.identity_key))
        if publication_ids is not None:
            requested_publications = tuple(
                sorted(
                    {
                        PLPublicationRef.parse(value).canonical
                        for value in publication_ids
                    }
                )
            )
            if not requested_publications:
                raise ValueError("publication_ids must contain at least one publication identity")
            available_by_canonical = {row.canonical: row for row in publication_rows}
            missing = tuple(
                value for value in requested_publications if value not in available_by_canonical
            )
            if missing:
                residuals.append(
                    PLSourceAccountResidual(
                        residual_id=f"{account_id}:publication-selection-missing",
                        code="POLAND.DISCOVERY.PUBLICATION_SELECTION_MISSING",
                        request_id="discovery:publication-selection",
                        locator=f"pl://discovery/{publisher}/publication-selection",
                        reason=(
                            "explicit publication selection was absent from the enumerated "
                            f"publisher/year universe: {missing}"
                        ),
                        blocking=True,
                    )
                )
            publication_rows = tuple(
                available_by_canonical[value]
                for value in requested_publications
                if value in available_by_canonical
            )
        if max_publications is not None:
            if max_publications < 1:
                raise ValueError("max_publications must be positive when supplied")
            if len(publication_rows) > max_publications:
                residuals.append(
                    PLSourceAccountResidual(
                        residual_id=f"{account_id}:limited",
                        code="POLAND.DISCOVERY.LIMITED_RUN",
                        request_id="discovery",
                        locator=f"pl://discovery/{publisher}",
                        reason=(
                            f"validation limit retained {max_publications} of "
                            f"{len(publication_rows)} enumerated publications"
                        ),
                        blocking=False,
                    )
                )
                publication_rows = publication_rows[:max_publications]

        detail_requests = tuple(
            request
            for publication in publication_rows
            for request in build_act_resource_requests(publication)
            if request.kind is PLApiResourceKind.ACT_DETAIL
        )
        detail_items = self.fetch_requests(detail_requests)
        observations.extend(item.observation for item in detail_items)
        residuals.extend(item.residual for item in detail_items if item.residual is not None)
        metadata_by_identity: dict[str, PolandActMetadata] = {}
        for item in detail_items:
            if item.payload is None or item.observation.publication is None:
                continue
            try:
                metadata = parse_poland_act_metadata_bytes(item.payload)
            except PolandMetadataParseError as exc:
                residuals.append(
                    _residual_for(
                        build_act_resource_requests(item.observation.publication)[0],
                        item.observation,
                        code=exc.rule_id,
                        reason=f"{exc.path}: {exc.reason}",
                    )
                )
                continue
            metadata_by_identity[item.observation.publication.identity_key] = metadata

        dependent_requests: list[PLResourceRequest] = []
        for publication in publication_rows:
            metadata = metadata_by_identity.get(publication.identity_key)
            dependent_requests.extend(
                request
                for request in build_act_resource_requests(publication, metadata=metadata)
                if request.kind is not PLApiResourceKind.ACT_DETAIL
            )
        dependent_items = self.fetch_requests(dependent_requests)
        observations.extend(item.observation for item in dependent_items)
        residuals.extend(item.residual for item in dependent_items if item.residual is not None)

        landing_requests = {
            item.observation.request_id: item
            for item in dependent_items
            if item.observation.resource_kind is PLApiResourceKind.OFFICIAL_JOURNAL_LANDING
            and item.payload is not None
        }
        pdf_requests: list[PLResourceRequest] = []
        for item in landing_requests.values():
            if item.observation.publication is None or item.payload is None:
                continue
            links = discover_official_pdf_links(item.payload, page_locator=item.observation.locator)
            if links:
                for link in links:
                    if is_official_publication_pdf_link(item.observation.publication, link):
                        pdf_requests.append(
                            build_official_pdf_request(item.observation.publication, link)
                        )
                    else:
                        residuals.append(
                            PLSourceAccountResidual(
                                residual_id=(
                                    f"{item.observation.observation_id}:pdf-out-of-scope:"
                                    f"{sha256(link.encode('utf-8')).hexdigest()[:16]}"
                                ),
                                code="POLAND.JOURNAL.PDF_LINK_OUT_OF_SCOPE",
                                request_id=(
                                    f"{item.observation.request_id}:pdf-link:"
                                    f"{sha256(link.encode('utf-8')).hexdigest()[:16]}"
                                ),
                                locator=link,
                                reason=(
                                    "landing page exposed a PDF outside the exact "
                                    "journal/year/position publication path"
                                ),
                                blocking=False,
                            )
                        )
            else:
                residuals.append(
                    _residual_for(
                        next(
                            request
                            for request in dependent_requests
                            if request.request_id == item.observation.request_id
                        ),
                        item.observation,
                        code="POLAND.JOURNAL.PDF_LINK_MISSING",
                        reason="official journal landing page exposed no PDF link",
                    )
                )
        pdf_items = self.fetch_requests(pdf_requests)
        observations.extend(item.observation for item in pdf_items)
        residuals.extend(item.residual for item in pdf_items if item.residual is not None)

        account = build_source_account(
            account_id=account_id,
            started_at=started_at,
            completed_at=_now_iso(),
            eli_openapi_hash=openapi_hash,
            publications=publication_rows,
            observations=observations,
            residuals=residuals,
            publisher_inventory_hash=publisher_inventory_hash,
            status=None,
        )
        archive = self.archive_factory(self.archive_path)
        try:
            head_locator, manifest_locator = persist_source_account(account, archive)
        finally:
            archive.close()
        self.close_thread_archive()
        return PLPolandAcquisitionReport(
            archive_path=str(self.archive_path),
            account=account,
            index_rows=index_rows,
            parsed_detail_rows=len(metadata_by_identity),
            head_locator=head_locator,
            manifest_locator=manifest_locator,
        )


def acquire_poland(
    *,
    archive_path: Path = POLAND_DEFAULT_ARCHIVE,
    publisher: str = "DU",
    years: Iterable[int] = range(2012, datetime.now().year + 1),
    max_publications: int | None = None,
    publication_ids: Iterable[str] | None = None,
    account_id: str | None = None,
    config: PLAcquisitionConfig | None = None,
) -> PLPolandAcquisitionReport:
    """Convenience entry point for scripts and tiny-volume validation."""

    return PLPolandAcquirer(archive_path, config=config).acquire(
        publisher=publisher,
        years=years,
        max_publications=max_publications,
        publication_ids=publication_ids,
        account_id=account_id,
    )


__all__ = [
    "PLAcquisitionConfig",
    "PLAcquisitionItem",
    "PLArchive",
    "PLArchiveHistoryRow",
    "PLHttpResponse",
    "PLPolandAcquirer",
    "PLPolandAcquisitionReport",
    "PLTransport",
    "PLTransportError",
    "POLAND_DEFAULT_ARCHIVE",
    "POLAND_DEFAULT_MIN_INTERVAL_SECONDS",
    "POLAND_DEFAULT_RETRIES",
    "POLAND_DEFAULT_TIMEOUT_SECONDS",
    "POLAND_DEFAULT_WORKERS",
    "POLAND_USER_AGENT",
    "acquire_poland",
]
