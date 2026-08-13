"""Rate-limited acquisition for Poland's non-ELI source-stack lanes.

``source_stack`` owns request planning and response parsing.  This module owns
only transport and immutable accounting for those requests.  A successful
response is a byte witness; it is never a Polish legal operation.  Missing,
malformed, and upstream-failure rows remain terminal residuals so a source
stack run cannot become a silent filter.

The runner deliberately mirrors the ELI acquisition discipline while keeping
the source-stack request type separate: Sejm, ISAP, PPIoP/TK, RPL and EU
relation locators have different source roles and must not be smuggled into
the ELI resource-kind enum or replay source lane.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from concurrent.futures import Future, ThreadPoolExecutor, as_completed
from dataclasses import dataclass, field
from datetime import datetime, timezone
from enum import StrEnum
from hashlib import sha256
import threading
import time
from pathlib import Path
from threading import local
from typing import Final, Protocol, cast
from urllib.parse import parse_qs, urlparse

from lawvm.poland.acquisition import (
    PLTransport,
    PLTransportError,
    PLUrllibTransport,
)
from lawvm.poland.source_stack import (
    PLSourceStackLane,
    PLSourceStackRequest,
    PLSourceStackRequestKind,
    PLSourceStackResidual,
)
from lawvm.substrate.canonical_json import JsonValue, canonical_json_bytes
from lawvm.substrate.roots import leaf_hash, set_root
from lawvm.poland.storage import poland_storage_class


POLAND_SOURCE_STACK_ACQUISITION_SCHEMA = "lawvm.poland.source_stack_acquisition.v1"
POLAND_SOURCE_STACK_ACCOUNT_LOCATOR_PREFIX = "pl://source-stack-account/"
POLAND_SOURCE_STACK_DEFAULT_WORKERS: Final[int] = 4
POLAND_SOURCE_STACK_DEFAULT_MIN_INTERVAL_SECONDS: Final[float] = 0.25
POLAND_SOURCE_STACK_DEFAULT_RETRIES: Final[int] = 4
POLAND_SOURCE_STACK_DEFAULT_TIMEOUT_SECONDS: Final[float] = 30.0
POLAND_SOURCE_STACK_USER_AGENT: Final[str] = (
    "LawVM/0.1 (Poland source-stack acquisition; contact repository maintainers)"
)


class PLSourceStackObservationStatus(StrEnum):
    """Terminal disposition of one source-stack response attempt."""

    FETCHED = "fetched"
    NOT_FOUND = "not_found"
    HTTP_ERROR = "http_error"
    TRANSPORT_ERROR = "transport_error"
    CACHE_ERROR = "cache_error"
    CONTENT_LENGTH_ERROR = "content_length_error"


class PLSourceStackAccountStatus(StrEnum):
    COMPLETE = "complete"
    PARTIAL = "partial"
    BLOCKED = "blocked"


class PLSourceStackArchive(Protocol):
    """Minimal writable archive surface used by the source-stack runner."""

    def has(self, locator: str) -> bool: ...

    def get(self, locator: str) -> bytes | None: ...

    def store(
        self,
        locator: str,
        data: bytes,
        *,
        storage_class: str | None = None,
        metadata: dict[str, str] | None = None,
    ) -> str: ...

    def close(self) -> None: ...


class PLSourceStackArchiveFactory(Protocol):
    def __call__(self, path: Path) -> PLSourceStackArchive: ...


@dataclass(frozen=True, slots=True)
class PLSourceStackAcquisitionConfig:
    """Bounded network policy for non-ELI source-stack requests."""

    workers: int = POLAND_SOURCE_STACK_DEFAULT_WORKERS
    min_interval_seconds: float = POLAND_SOURCE_STACK_DEFAULT_MIN_INTERVAL_SECONDS
    retries: int = POLAND_SOURCE_STACK_DEFAULT_RETRIES
    timeout_seconds: float = POLAND_SOURCE_STACK_DEFAULT_TIMEOUT_SECONDS
    user_agent: str = POLAND_SOURCE_STACK_USER_AGENT
    force_refresh: bool = False

    def __post_init__(self) -> None:
        if self.workers < 1 or self.workers > 8:
            raise ValueError("source-stack workers must be between 1 and 8")
        if self.min_interval_seconds < 0:
            raise ValueError("source-stack min_interval_seconds must be non-negative")
        if self.retries < 0:
            raise ValueError("source-stack retries must be non-negative")
        if self.timeout_seconds <= 0:
            raise ValueError("source-stack timeout_seconds must be positive")
        if not self.user_agent.strip():
            raise ValueError("source-stack user_agent is required")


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


def _now_iso() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat().replace(
        "+00:00", "Z"
    )


@dataclass(frozen=True, slots=True)
class PLSourceStackResponseObservation:
    """One immutable source-stack response/failure witness."""

    request_id: str
    lane: PLSourceStackLane
    locator: str
    source_id: str
    media_type: str
    authority_status: str
    observed_at: str
    status: PLSourceStackObservationStatus
    http_status: int | None = None
    payload_sha256: str = ""
    byte_count: int = 0
    failure_reason: str = ""
    bounded_preview: str = ""
    cache_hit: bool = False
    headers: Mapping[str, str] = field(default_factory=dict)
    schema: str = field(default=POLAND_SOURCE_STACK_ACQUISITION_SCHEMA)

    def __post_init__(self) -> None:
        for name, value in (
            ("request_id", self.request_id),
            ("locator", self.locator),
            ("source_id", self.source_id),
            ("media_type", self.media_type),
            ("authority_status", self.authority_status),
            ("observed_at", self.observed_at),
        ):
            if not value:
                raise ValueError(f"source-stack observation {name} is required")
        if not isinstance(self.lane, PLSourceStackLane):
            raise TypeError("source-stack observation lane must be PLSourceStackLane")
        if self.byte_count < 0:
            raise ValueError("source-stack observation byte_count must be non-negative")
        if self.status is PLSourceStackObservationStatus.FETCHED:
            if not self.payload_sha256:
                raise ValueError("fetched source-stack observation needs a payload digest")
        elif self.payload_sha256:
            raise ValueError("failed source-stack observations cannot carry a payload digest")
        object.__setattr__(self, "failure_reason", self.failure_reason[:400])
        object.__setattr__(self, "bounded_preview", self.bounded_preview[:400])
        object.__setattr__(self, "headers", dict(self.headers))

    @property
    def observation_id(self) -> str:
        return leaf_hash("pl_source_stack_observation", self._identity_body())

    def _identity_body(self) -> dict[str, JsonValue]:
        return {
            "schema": self.schema,
            "request_id": self.request_id,
            "lane": self.lane.value,
            "locator": self.locator,
            "source_id": self.source_id,
            "media_type": self.media_type,
            "authority_status": self.authority_status,
            "observed_at": self.observed_at,
            "status": self.status.value,
            "http_status": self.http_status,
            "payload_sha256": self.payload_sha256,
            "byte_count": self.byte_count,
            "failure_reason": self.failure_reason,
            "bounded_preview": self.bounded_preview,
            "cache_hit": self.cache_hit,
            "headers": dict(self.headers),
        }

    @classmethod
    def fetched(
        cls,
        request: PLSourceStackRequest,
        payload: bytes,
        *,
        observed_at: str,
        http_status: int = 200,
        headers: Mapping[str, str] | None = None,
        cache_hit: bool = False,
    ) -> "PLSourceStackResponseObservation":
        if type(payload) is not bytes:
            raise TypeError("source-stack fetched payload must be bytes")
        return cls(
            request_id=request.request_id,
            lane=request.lane,
            locator=request.locator,
            source_id=request.source_id,
            media_type=request.media_type,
            authority_status=request.authority_status,
            observed_at=observed_at,
            status=PLSourceStackObservationStatus.FETCHED,
            http_status=http_status,
            payload_sha256=sha256(payload).hexdigest(),
            byte_count=len(payload),
            bounded_preview=payload[:400].decode("utf-8", errors="replace"),
            cache_hit=cache_hit,
            headers=headers or {},
        )

    @classmethod
    def failed(
        cls,
        request: PLSourceStackRequest,
        *,
        observed_at: str,
        status: PLSourceStackObservationStatus,
        reason: str,
        http_status: int | None = None,
        headers: Mapping[str, str] | None = None,
    ) -> "PLSourceStackResponseObservation":
        if status is PLSourceStackObservationStatus.FETCHED:
            raise ValueError("failed source-stack observation cannot be fetched")
        return cls(
            request_id=request.request_id,
            lane=request.lane,
            locator=request.locator,
            source_id=request.source_id,
            media_type=request.media_type,
            authority_status=request.authority_status,
            observed_at=observed_at,
            status=status,
            http_status=http_status,
            failure_reason=reason,
            headers=headers or {},
        )

    def to_jsonable(self) -> dict[str, JsonValue]:
        body = self._identity_body()
        body["observation_id"] = self.observation_id
        body["replay_authorized"] = False
        return body


@dataclass(frozen=True, slots=True)
class PLSourceStackFetchResult:
    """Terminal account row for one planned request."""

    request: PLSourceStackRequest
    observation: PLSourceStackResponseObservation
    payload: bytes | None
    residual: PLSourceStackResidual | None = None

    def __post_init__(self) -> None:
        if self.observation.request_id != self.request.request_id:
            raise ValueError("source-stack result request and observation disagree")
        if (self.payload is None) == (self.residual is None):
            raise ValueError("source-stack result needs exactly payload or residual")
        if self.payload is not None and self.observation.status is not PLSourceStackObservationStatus.FETCHED:
            raise ValueError("source-stack payload requires a fetched observation")
        if self.residual is not None and self.observation.status is PLSourceStackObservationStatus.FETCHED:
            raise ValueError("fetched source-stack result cannot carry a residual")

    @property
    def fetched(self) -> bool:
        return self.payload is not None

    def to_jsonable(self) -> dict[str, JsonValue]:
        return {
            "schema": "lawvm.poland.source_stack_fetch_result.v1",
            "request": self.request.to_jsonable(),
            "observation": self.observation.to_jsonable(),
            "payload_sha256": self.observation.payload_sha256,
            "payload_bytes": len(self.payload) if self.payload is not None else 0,
            "residual": self.residual.to_jsonable() if self.residual is not None else None,
            "replay_authorized": False,
        }


@dataclass(frozen=True, slots=True)
class PLSourceStackAccountHead:
    """Immutable source-stack account summary."""

    account_id: str
    started_at: str
    completed_at: str
    request_root: str
    observation_root: str
    expected_requests: int
    fetched_requests: int
    residual_count: int
    status: PLSourceStackAccountStatus
    schema: str = field(default=POLAND_SOURCE_STACK_ACQUISITION_SCHEMA)

    def __post_init__(self) -> None:
        for name, value in (
            ("account_id", self.account_id),
            ("started_at", self.started_at),
            ("completed_at", self.completed_at),
            ("request_root", self.request_root),
            ("observation_root", self.observation_root),
        ):
            if not value:
                raise ValueError(f"source-stack account head {name} is required")
        if min(self.expected_requests, self.fetched_requests, self.residual_count) < 0:
            raise ValueError("source-stack account counts must be non-negative")
        if self.fetched_requests > self.expected_requests:
            raise ValueError("source-stack fetched_requests cannot exceed expected_requests")

    def _identity_body(self) -> dict[str, JsonValue]:
        return {
            "schema": self.schema,
            "account_id": self.account_id,
            "started_at": self.started_at,
            "completed_at": self.completed_at,
            "request_root": self.request_root,
            "observation_root": self.observation_root,
            "expected_requests": self.expected_requests,
            "fetched_requests": self.fetched_requests,
            "residual_count": self.residual_count,
            "status": self.status.value,
        }

    @property
    def head_id(self) -> str:
        return leaf_hash("pl_source_stack_account_head", self._identity_body())

    def to_jsonable(self) -> dict[str, JsonValue]:
        body = self._identity_body()
        body["head_id"] = self.head_id
        body["replay_authorized"] = False
        return body


@dataclass(frozen=True, slots=True)
class PLSourceStackAcquisitionReport:
    """Complete request/observation/residual account for one run."""

    head: PLSourceStackAccountHead
    requests: tuple[PLSourceStackRequest, ...]
    results: tuple[PLSourceStackFetchResult, ...]
    residuals: tuple[PLSourceStackResidual, ...]
    schema: str = field(default=POLAND_SOURCE_STACK_ACQUISITION_SCHEMA)

    def __post_init__(self) -> None:
        object.__setattr__(self, "requests", tuple(self.requests))
        object.__setattr__(self, "results", tuple(self.results))
        object.__setattr__(self, "residuals", tuple(self.residuals))
        if len(self.requests) != self.head.expected_requests:
            raise ValueError("source-stack account expected count disagrees with requests")
        if len(self.results) != len(self.requests):
            raise ValueError("source-stack account must have one terminal result per request")
        if len(self.residuals) != self.head.residual_count:
            raise ValueError("source-stack account residual count disagrees with residual rows")

    @property
    def observations(self) -> tuple[PLSourceStackResponseObservation, ...]:
        return tuple(result.observation for result in self.results)

    @property
    def replay_authorized(self) -> bool:
        return False

    def to_jsonable(self) -> dict[str, JsonValue]:
        return {
            "schema": self.schema,
            "head": self.head.to_jsonable(),
            "requests": [request.to_jsonable() for request in self.requests],
            "results": [result.to_jsonable() for result in self.results],
            "residuals": [residual.to_jsonable() for residual in self.residuals],
            "replay_authorized": False,
        }


def _residual(
    request: PLSourceStackRequest,
    *,
    rule_id: str,
    reason: str,
    snippet: str = "",
) -> PLSourceStackResidual:
    return PLSourceStackResidual(
        lane=request.lane,
        locator=request.locator,
        rule_id=rule_id,
        reason=f"{reason}; request_id={request.request_id}",
        snippet=snippet,
    )


def _page_coverage_residual(
    request: PLSourceStackRequest,
    observation: PLSourceStackResponseObservation,
) -> PLSourceStackResidual | None:
    """Retain an upstream proof that an explicit Sejm page is incomplete.

    The response remains a fetched byte witness.  This account-level residual
    prevents the batch head from claiming completeness while allowing the
    source parser to consume the page and a later run to request the next
    explicit offset.
    """

    if request.kind not in {
        PLSourceStackRequestKind.SEJM_PRINT_INDEX,
        PLSourceStackRequestKind.SEJM_PROCESS_INDEX,
    }:
        return None
    query = parse_qs(urlparse(request.locator).query, keep_blank_values=True)
    offset_values = query.get("offset")
    limit_values = query.get("limit")
    if not offset_values or not limit_values:
        return None
    try:
        offset = int(offset_values[0])
        limit = int(limit_values[0])
    except ValueError:
        return PLSourceStackResidual(
            lane=request.lane,
            locator=request.locator,
            rule_id="POLAND.SOURCE_STACK.PAGE_QUERY_INVALID",
            reason="explicit page request has a non-integer offset or limit",
            snippet=request.locator,
        )
    if offset < 0 or limit < 1:
        return PLSourceStackResidual(
            lane=request.lane,
            locator=request.locator,
            rule_id="POLAND.SOURCE_STACK.PAGE_QUERY_INVALID",
            reason="explicit page request has an invalid offset or limit",
            snippet=request.locator,
        )

    headers = {key.lower(): value for key, value in observation.headers.items()}
    total_text = headers.get("x-total-count", "").strip()
    range_text = headers.get("content-range", "").strip()
    range_end: int | None = None
    if range_text:
        parts = range_text.split("/", 1)
        if len(parts) != 2 or " " not in parts[0]:
            return PLSourceStackResidual(
                lane=request.lane,
                locator=request.locator,
                rule_id="POLAND.SOURCE_STACK.PAGE_RANGE_INVALID",
                reason="upstream Content-Range header is not parseable",
                snippet=range_text,
            )
        bounds, total_from_range = parts
        _, span = bounds.split(" ", 1)
        endpoints = span.split("-", 1)
        if len(endpoints) != 2:
            return PLSourceStackResidual(
                lane=request.lane,
                locator=request.locator,
                rule_id="POLAND.SOURCE_STACK.PAGE_RANGE_INVALID",
                reason="upstream Content-Range span is not parseable",
                snippet=range_text,
            )
        try:
            range_end = int(endpoints[1])
            total_text = total_from_range.strip()
            total = int(total_text)
        except ValueError:
            return PLSourceStackResidual(
                lane=request.lane,
                locator=request.locator,
                rule_id="POLAND.SOURCE_STACK.PAGE_RANGE_INVALID",
                reason="upstream Content-Range bounds are not integers",
                snippet=range_text,
            )
    else:
        try:
            total = int(total_text) if total_text else -1
        except ValueError:
            return PLSourceStackResidual(
                lane=request.lane,
                locator=request.locator,
                rule_id="POLAND.SOURCE_STACK.PAGE_TOTAL_INVALID",
                reason="upstream X-Total-Count is not an integer",
                snippet=total_text,
            )
    if total < 0:
        return None
    observed_end = range_end if range_end is not None else offset + limit - 1
    if total > observed_end + 1:
        return PLSourceStackResidual(
            lane=request.lane,
            locator=request.locator,
            rule_id="POLAND.SOURCE_STACK.PAGE_INCOMPLETE",
            reason=(
                f"explicit page covers through row {observed_end}, but upstream reports "
                f"{total} total rows; request the next explicit offset"
            ),
            snippet=range_text or f"x-total-count={total}",
        )
    return None


def _validate_requests(requests: Sequence[PLSourceStackRequest]) -> None:
    request_ids = [request.request_id for request in requests]
    if len(request_ids) != len(set(request_ids)):
        raise ValueError(
            "POLAND.SOURCE_STACK.REQUEST_ID_DUPLICATE: request plans must have unique request_id values"
        )
    locators = [request.locator for request in requests]
    if len(locators) != len(set(locators)):
        raise ValueError(
            "POLAND.SOURCE_STACK.LOCATOR_DUPLICATE: request plans must have unique locators"
        )


class PLPolandSourceStackAcquirer:
    """Fetch planned non-ELI source-stack requests into an append-only archive."""

    def __init__(
        self,
        archive_path: Path,
        *,
        config: PLSourceStackAcquisitionConfig | None = None,
        transport: PLTransport | None = None,
        archive_factory: PLSourceStackArchiveFactory | None = None,
    ) -> None:
        self.archive_path = archive_path
        self.config = config or PLSourceStackAcquisitionConfig()
        self.transport = transport or PLUrllibTransport()
        self.archive_factory = archive_factory or _default_archive_factory
        self._limiter = _RateLimiter(self.config.min_interval_seconds)
        self._thread_local = local()

    def _archive(self) -> PLSourceStackArchive:
        archive = getattr(self._thread_local, "archive", None)
        if archive is None:
            archive = self.archive_factory(self.archive_path)
            self._thread_local.archive = archive
        return cast(PLSourceStackArchive, archive)

    def close_thread_archive(self) -> None:
        archive = getattr(self._thread_local, "archive", None)
        if archive is not None:
            archive.close()
            self._thread_local.archive = None

    def fetch_request(self, request: PLSourceStackRequest) -> PLSourceStackFetchResult:
        archive = self._archive()
        if not self.config.force_refresh and archive.has(request.locator):
            cached = archive.get(request.locator)
            if cached is None:
                observation = PLSourceStackResponseObservation.failed(
                    request,
                    observed_at=_now_iso(),
                    status=PLSourceStackObservationStatus.CACHE_ERROR,
                    reason="archive reported a cached locator but returned no bytes",
                )
                return PLSourceStackFetchResult(
                    request=request,
                    observation=observation,
                    payload=None,
                    residual=_residual(
                        request,
                        rule_id="POLAND.SOURCE_STACK.ARCHIVE_CACHE_READ",
                        reason="cached source-stack response could not be read",
                    ),
                )
            observation = PLSourceStackResponseObservation.fetched(
                request,
                cached,
                observed_at=_now_iso(),
                cache_hit=True,
            )
            return PLSourceStackFetchResult(request, observation, cached)

        retryable_statuses = frozenset({429, 500, 502, 503, 504})
        last_result: PLSourceStackFetchResult | None = None
        for attempt in range(self.config.retries + 1):
            self._limiter.wait()
            try:
                response = self.transport.fetch(
                    request.locator,
                    timeout_seconds=self.config.timeout_seconds,
                    user_agent=self.config.user_agent,
                )
            except PLTransportError as exc:
                observation = PLSourceStackResponseObservation.failed(
                    request,
                    observed_at=_now_iso(),
                    status=PLSourceStackObservationStatus.TRANSPORT_ERROR,
                    reason=str(exc),
                )
                last_result = PLSourceStackFetchResult(
                    request=request,
                    observation=observation,
                    payload=None,
                    residual=_residual(
                        request,
                        rule_id="POLAND.SOURCE_STACK.TRANSPORT",
                        reason=str(exc),
                    ),
                )
                if attempt >= self.config.retries:
                    return last_result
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
                        observation = PLSourceStackResponseObservation.failed(
                            request,
                            observed_at=_now_iso(),
                            status=PLSourceStackObservationStatus.CONTENT_LENGTH_ERROR,
                            reason=(
                                "content-length mismatch: "
                                f"header={content_length!r}, bytes={len(response.body)}"
                            ),
                            http_status=response.status,
                            headers=response.headers,
                        )
                        return PLSourceStackFetchResult(
                            request=request,
                            observation=observation,
                            payload=None,
                            residual=_residual(
                                request,
                                rule_id="POLAND.SOURCE_STACK.CONTENT_LENGTH",
                                reason=observation.failure_reason,
                            ),
                        )
                observation = PLSourceStackResponseObservation.fetched(
                    request,
                    response.body,
                    observed_at=_now_iso(),
                    http_status=response.status,
                    headers=response.headers,
                )
                archive.store(
                    request.locator,
                    response.body,
                    storage_class=poland_storage_class(response.body),
                    metadata={
                        "schema": POLAND_SOURCE_STACK_ACQUISITION_SCHEMA,
                        "request_id": request.request_id,
                        "lane": request.lane.value,
                        "kind": request.kind.value,
                        "source_id": request.source_id,
                        "authority_status": request.authority_status,
                        "observation_id": observation.observation_id,
                        "replay_authorized": "false",
                    },
                )
                return PLSourceStackFetchResult(request, observation, response.body)

            status = (
                PLSourceStackObservationStatus.NOT_FOUND
                if response.status == 404
                else PLSourceStackObservationStatus.HTTP_ERROR
            )
            observation = PLSourceStackResponseObservation.failed(
                request,
                observed_at=_now_iso(),
                status=status,
                reason=f"HTTP {response.status} from upstream",
                http_status=response.status,
                headers=response.headers,
            )
            last_result = PLSourceStackFetchResult(
                request=request,
                observation=observation,
                payload=None,
                residual=_residual(
                    request,
                    rule_id=(
                        "POLAND.SOURCE_STACK.NOT_FOUND"
                        if response.status == 404
                        else "POLAND.SOURCE_STACK.HTTP_ERROR"
                    ),
                    reason=f"HTTP {response.status} from upstream",
                ),
            )
            if response.status not in retryable_statuses or attempt >= self.config.retries:
                return last_result
            retry_after = response.headers.get("retry-after", "")
            try:
                delay = (
                    max(0.0, min(float(retry_after), 120.0))
                    if retry_after
                    else min(2.0**attempt, 30.0)
                )
            except ValueError:
                delay = min(2.0**attempt, 30.0)
            time.sleep(delay)
        if last_result is None:
            raise RuntimeError("source-stack acquisition ended without a terminal result")
        return last_result

    def _fetch_request_and_close(self, request: PLSourceStackRequest) -> PLSourceStackFetchResult:
        try:
            return self.fetch_request(request)
        finally:
            self.close_thread_archive()

    def fetch_requests(
        self,
        requests: Sequence[PLSourceStackRequest],
    ) -> tuple[PLSourceStackFetchResult, ...]:
        _validate_requests(requests)
        if not requests:
            return ()
        results: list[PLSourceStackFetchResult] = []
        with ThreadPoolExecutor(max_workers=self.config.workers) as pool:
            futures: dict[Future[PLSourceStackFetchResult], PLSourceStackRequest] = {
                pool.submit(self._fetch_request_and_close, request): request
                for request in requests
            }
            for future in as_completed(futures):
                results.append(future.result())
        return tuple(sorted(results, key=lambda item: item.request.request_id))

    def acquire(
        self,
        requests: Sequence[PLSourceStackRequest],
        *,
        account_id: str,
        started_at: str | None = None,
        completed_at: str | None = None,
    ) -> PLSourceStackAcquisitionReport:
        """Fetch one explicit request batch and persist its immutable account."""

        _validate_requests(requests)
        if not account_id.strip():
            raise ValueError("source-stack account_id is required")
        started = started_at or _now_iso()
        results = self.fetch_requests(requests)
        completed = completed_at or _now_iso()
        residual_rows: list[PLSourceStackResidual] = []
        for result in results:
            if result.residual is not None:
                residual_rows.append(result.residual)
            page_residual = _page_coverage_residual(result.request, result.observation)
            if page_residual is not None:
                residual_rows.append(page_residual)
        residuals = tuple(residual_rows)
        observations = tuple(result.observation for result in results)
        fetched_count = sum(result.fetched for result in results)
        status = (
            PLSourceStackAccountStatus.COMPLETE
            if not residuals
            else PLSourceStackAccountStatus.PARTIAL
            if fetched_count
            else PLSourceStackAccountStatus.BLOCKED
        )
        head = PLSourceStackAccountHead(
            account_id=account_id,
            started_at=started,
            completed_at=completed,
            request_root=set_root(
                "pl_source_stack_request",
                tuple(request.request_id for request in requests),
            ),
            observation_root=set_root(
                "pl_source_stack_observation",
                tuple(observation.observation_id for observation in observations),
            ),
            expected_requests=len(requests),
            fetched_requests=fetched_count,
            residual_count=len(residuals),
            status=status,
        )
        report = PLSourceStackAcquisitionReport(
            head=head,
            requests=tuple(requests),
            results=results,
            residuals=residuals,
        )
        self._persist_report(report)
        return report

    def _persist_report(self, report: PLSourceStackAcquisitionReport) -> tuple[str, str]:
        archive = self._archive()
        try:
            return persist_poland_source_stack_report(report, archive)
        finally:
            self.close_thread_archive()


def _default_archive_factory(path: Path) -> PLSourceStackArchive:
    from farchive import Farchive

    return cast(PLSourceStackArchive, Farchive(path))


def persist_poland_source_stack_report(
    report: PLSourceStackAcquisitionReport,
    archive: PLSourceStackArchive,
) -> tuple[str, str]:
    """Persist content-addressed source-stack head and manifest rows."""

    head_locator = (
        f"{POLAND_SOURCE_STACK_ACCOUNT_LOCATOR_PREFIX}{report.head.account_id}/"
        f"head/{report.head.head_id}.json"
    )
    manifest_locator = (
        f"{POLAND_SOURCE_STACK_ACCOUNT_LOCATOR_PREFIX}{report.head.account_id}/"
        f"manifest/{report.head.head_id}.json"
    )
    head_payload = canonical_json_bytes(report.head.to_jsonable())
    archive.store(
        head_locator,
        head_payload,
        storage_class=poland_storage_class(head_payload),
        metadata={
            "schema": POLAND_SOURCE_STACK_ACQUISITION_SCHEMA,
            "kind": "source_stack_account_head",
            "head_id": report.head.head_id,
            "replay_authorized": "false",
        },
    )
    manifest_payload = canonical_json_bytes(report.to_jsonable())
    archive.store(
        manifest_locator,
        manifest_payload,
        storage_class=poland_storage_class(manifest_payload),
        metadata={
            "schema": POLAND_SOURCE_STACK_ACQUISITION_SCHEMA,
            "kind": "source_stack_account_manifest",
            "head_id": report.head.head_id,
            "replay_authorized": "false",
        },
    )
    return head_locator, manifest_locator


def acquire_poland_source_stack_farchive(
    archive_path: Path,
    requests: Sequence[PLSourceStackRequest],
    *,
    account_id: str,
    config: PLSourceStackAcquisitionConfig | None = None,
    transport: PLTransport | None = None,
) -> PLSourceStackAcquisitionReport:
    """Convenience adapter for a writable Farchive-backed source-stack run."""

    return PLPolandSourceStackAcquirer(
        archive_path,
        config=config,
        transport=transport,
    ).acquire(requests, account_id=account_id)


__all__ = [
    "POLAND_SOURCE_STACK_ACQUISITION_SCHEMA",
    "POLAND_SOURCE_STACK_ACCOUNT_LOCATOR_PREFIX",
    "PLPolandSourceStackAcquirer",
    "PLSourceStackAccountHead",
    "PLSourceStackAccountStatus",
    "PLSourceStackAcquisitionConfig",
    "PLSourceStackAcquisitionReport",
    "PLSourceStackArchive",
    "PLSourceStackArchiveFactory",
    "PLSourceStackFetchResult",
    "PLSourceStackObservationStatus",
    "PLSourceStackResponseObservation",
    "acquire_poland_source_stack_farchive",
    "persist_poland_source_stack_report",
]
