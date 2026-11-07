"""Resumable full-corpus acquisition into ``data/japan.farchive``.

The acquisition is intentionally useful before replay exists:

* catalog pages preserve the e-Gov work inventory;
* history JSON preserves every e-Gov revision coordinate;
* revision XML preserves the point-in-time checkpoint bytes;
* network/parser failures are stored as typed acquisition residuals.

HTTP runs in worker threads, while all Farchive writes happen in the calling
thread.  This keeps the archive connection single-writer and allows a long
fetch to be interrupted and resumed without rebuilding completed work.
"""

import argparse
import json
import sys
from concurrent.futures import (
    FIRST_COMPLETED,
    Future,
    ThreadPoolExecutor,
    as_completed,
    wait,
)
from dataclasses import dataclass, field
from datetime import datetime, UTC
from pathlib import Path
from typing import ClassVar, Protocol, cast

from lawvm.japan.egov_api import JapanApiClient, JapanHttpResponse
from lawvm.japan.models import (
    JAPAN_FARCHIVE_NAME,
    JPFetchFailure,
    JPFetchAttempt,
    JPLawHistory,
    JPLawIdentity,
    JPRevisionId,
    JPRevisionRecord,
    JapanApiPayloadError,
    JapanNetworkError,
    JapanRevisionIdError,
    catalog_page_locator,
    content_digest,
    law_history_locator,
    history_url,
    parse_law_history,
    parse_law_page,
    response_incident_id,
    revision_xml_locator,
    revision_xml_url,
)
from lawvm.japan.sources import (
    JapanArchiveWriterLease,
    open_japan_farchive,
    resolve_japan_farchive_path,
)

class _HistoryClient(Protocol):
    @property
    def base_url(self) -> str: ...

    def fetch_history_response(self, identifier: str) -> JapanHttpResponse: ...

class _CatalogClient(Protocol):
    @property
    def base_url(self) -> str: ...

    def fetch_laws_response(self, *, offset: int, limit: int) -> JapanHttpResponse: ...


class _AcquisitionArchive(Protocol):
    def get(self, locator: str) -> bytes | None: ...

    def store(
        self,
        locator: str,
        data: bytes,
        *,
        storage_class: str | None = None,
        metadata: dict[str, object] | None = None,
    ) -> str: ...

    def locators(self, pattern: str = "%") -> list[str]: ...


class _RevisionClient(Protocol):
    @property
    def base_url(self) -> str: ...

    def fetch_revision_xml_response(
        self, revision_id: JPRevisionId
    ) -> JapanHttpResponse: ...


@dataclass(frozen=True, slots=True)
class JapanAcquisitionOptions:
    """Operator-controlled acquisition scope and resume policy."""

    db_path: Path | None = None
    page_size: int = 100
    workers: int = 8
    current_only: bool = False
    max_laws: int | None = None
    max_revisions: int | None = None
    strict: bool = False
    min_interval_seconds: float = 0.05
    progress_every: int = 100
    history_circuit_breaker: int = 64
    retry_only: bool = False

    def __post_init__(self) -> None:
        if self.page_size <= 0:
            raise ValueError("page_size must be positive")
        if self.workers <= 0:
            raise ValueError("workers must be positive")
        if self.max_laws is not None and self.max_laws <= 0:
            raise ValueError("max_laws must be positive when supplied")
        if self.max_revisions is not None and self.max_revisions <= 0:
            raise ValueError("max_revisions must be positive when supplied")
        if self.min_interval_seconds < 0:
            raise ValueError("min_interval_seconds cannot be negative")
        if self.progress_every <= 0:
            raise ValueError("progress_every must be positive")
        if self.history_circuit_breaker <= 0:
            raise ValueError("history_circuit_breaker must be positive")


@dataclass(frozen=True, slots=True)
class JapanAcquisitionManifest:
    """Immutable configuration receipt for one resumable acquisition run.

    The run report is mutable progress accounting.  This manifest is the
    stable input identity that makes a later retry auditable: a report can be
    compared with its manifest without reconstructing command-line arguments
    from log text or guessing which scope was requested.  It is metadata only;
    it never grants source or replay authority.
    """

    run_id: str
    destination: str
    started_at: str
    api_base_url: str
    page_size: int
    workers: int
    current_only: bool
    max_laws: int | None
    max_revisions: int | None
    strict: bool
    min_interval_seconds: float
    progress_every: int
    history_circuit_breaker: int
    retry_only: bool
    schema_version: ClassVar[str] = "japan.acquisition.manifest.v1"

    def __post_init__(self) -> None:
        for field_name in ("run_id", "destination", "started_at", "api_base_url"):
            value = getattr(self, field_name)
            if type(value) is not str or not value.strip():
                raise ValueError(
                    f"JapanAcquisitionManifest.{field_name} must be non-empty text"
                )
        for field_name in ("page_size", "workers", "progress_every", "history_circuit_breaker"):
            value = getattr(self, field_name)
            if type(value) is not int or value <= 0:
                raise ValueError(
                    f"JapanAcquisitionManifest.{field_name} must be a positive integer"
                )
        for field_name in ("current_only", "strict", "retry_only"):
            if type(getattr(self, field_name)) is not bool:
                raise TypeError(
                    f"JapanAcquisitionManifest.{field_name} must be a boolean"
                )
        if type(self.min_interval_seconds) is not float or self.min_interval_seconds < 0:
            raise ValueError(
                "JapanAcquisitionManifest.min_interval_seconds must be non-negative float"
            )
        for field_name in ("max_laws", "max_revisions"):
            value = getattr(self, field_name)
            if value is not None and (type(value) is not int or value <= 0):
                raise ValueError(
                    f"JapanAcquisitionManifest.{field_name} must be positive or None"
                )

    @classmethod
    def from_options(
        cls,
        *,
        run_id: str,
        destination: str,
        started_at: str,
        api_base_url: str,
        options: JapanAcquisitionOptions,
    ) -> "JapanAcquisitionManifest":
        return cls(
            run_id=run_id,
            destination=destination,
            started_at=started_at,
            api_base_url=api_base_url,
            page_size=options.page_size,
            workers=options.workers,
            current_only=options.current_only,
            max_laws=options.max_laws,
            max_revisions=options.max_revisions,
            strict=options.strict,
            min_interval_seconds=float(options.min_interval_seconds),
            progress_every=options.progress_every,
            history_circuit_breaker=options.history_circuit_breaker,
            retry_only=options.retry_only,
        )

    def as_dict(self) -> dict[str, object]:
        return {
            "schema_version": self.schema_version,
            "run_id": self.run_id,
            "destination": self.destination,
            "started_at": self.started_at,
            "api_base_url": self.api_base_url,
            "page_size": self.page_size,
            "workers": self.workers,
            "current_only": self.current_only,
            "max_laws": self.max_laws,
            "max_revisions": self.max_revisions,
            "strict": self.strict,
            "min_interval_seconds": self.min_interval_seconds,
            "progress_every": self.progress_every,
            "history_circuit_breaker": self.history_circuit_breaker,
            "retry_only": self.retry_only,
        }


def acquisition_manifest_locator(run_id: str) -> str:
    """Return the immutable manifest locator for one run."""

    if not run_id.strip():
        raise ValueError("acquisition manifest run_id must be non-empty")
    return f"jp://acquisition/run/{run_id}/manifest.json"


@dataclass(slots=True)
class JapanAcquisitionReport:
    """Mutable run accounting; serialized after every progress checkpoint."""

    run_id: str
    destination: str
    started_at: str
    catalog_laws: int = 0
    catalog_pages_fetched: int = 0
    catalog_pages_cached: int = 0
    histories_fetched: int = 0
    histories_cached: int = 0
    history_identifier_fallbacks: int = 0
    history_circuit_breaker_triggers: int = 0
    history_circuit_breaker_pending: int = 0
    history_circuit_breaker_signatures: list[str] = field(default_factory=list)
    failure_disposition_counts: dict[str, int] = field(default_factory=dict)
    phase_terminal_counts: dict[str, dict[str, int]] = field(default_factory=dict)
    catalog_expected_laws: int | None = None
    catalog_terminal_status: str = "running"
    history_requested: int = 0
    revision_requested: int = 0
    retry_queue_count: int = 0
    revision_candidates: int = 0
    revisions_fetched: int = 0
    revisions_cached: int = 0
    failures: list[JPFetchFailure] = field(default_factory=list)
    ended_at: str | None = None
    manifest_locator: str = ""
    manifest_digest: str = ""
    retry_only: bool = False

    def as_dict(self) -> dict[str, object]:
        return {
            "run_id": self.run_id,
            "destination": self.destination,
            "started_at": self.started_at,
            "ended_at": self.ended_at,
            "catalog_laws": self.catalog_laws,
            "catalog_pages_fetched": self.catalog_pages_fetched,
            "catalog_pages_cached": self.catalog_pages_cached,
            "histories_fetched": self.histories_fetched,
            "histories_cached": self.histories_cached,
            "history_identifier_fallbacks": self.history_identifier_fallbacks,
            "history_circuit_breaker_triggers": self.history_circuit_breaker_triggers,
            "history_circuit_breaker_pending": self.history_circuit_breaker_pending,
            "history_circuit_breaker_signatures": self.history_circuit_breaker_signatures[-20:],
            "failure_disposition_counts": dict(self.failure_disposition_counts),
            "phase_terminal_counts": {
                phase: dict(counts)
                for phase, counts in self.phase_terminal_counts.items()
            },
            "catalog_expected_laws": self.catalog_expected_laws,
            "catalog_terminal_status": self.catalog_terminal_status,
            "history_requested": self.history_requested,
            "revision_requested": self.revision_requested,
            "retry_queue_count": self.retry_queue_count,
            "revision_candidates": self.revision_candidates,
            "revisions_fetched": self.revisions_fetched,
            "revisions_cached": self.revisions_cached,
            "manifest_locator": self.manifest_locator,
            "manifest_digest": self.manifest_digest,
            "retry_only": self.retry_only,
            "failure_count": len(self.failures),
            "failures": [failure.as_dict() for failure in self.failures[-100:]],
        }


@dataclass(frozen=True, slots=True)
class _HistoryResult:
    law: JPLawIdentity
    raw: bytes | None
    history: JPLawHistory | None
    failure: JPFetchFailure | None
    attempts: tuple[JPFetchAttempt, ...] = ()
    selected_attempt: int | None = None
    responses: tuple[tuple[int, JapanHttpResponse], ...] = ()


@dataclass(frozen=True, slots=True)
class _RevisionResult:
    revision: JPRevisionRecord
    raw: bytes | None
    failure: JPFetchFailure | None
    response: JapanHttpResponse | None = None


def acquire_japan_corpus(
    options: JapanAcquisitionOptions | None = None,
) -> JapanAcquisitionReport:
    """Acquire all catalogued law histories and revision XML checkpoints.

    Existing locators are retained and counted as cached.  The default scope
    is the complete e-Gov catalog and all historical revisions; ``current_only``
    is available for a quick smoke run, never as an implicit fallback.
    """
    if options is None:
        options = JapanAcquisitionOptions()
    if options.db_path is None:
        destination, rule = resolve_japan_farchive_path()
        print(
            f"Opening Japan farchive: {destination} ({rule})",
            file=sys.stderr,
            flush=True,
        )
    else:
        destination = options.db_path
        print(f"Opening Japan farchive: {destination}", file=sys.stderr, flush=True)

    run_id = datetime.now(UTC).strftime("%Y%m%dT%H%M%S%fZ")
    report = JapanAcquisitionReport(
        run_id=run_id,
        destination=str(destination),
        started_at=datetime.now(UTC).isoformat(),
        retry_only=options.retry_only,
    )
    with JapanArchiveWriterLease(destination):
        archive = open_japan_farchive(destination, readonly=False, allow_create=True)
        run_locator = f"jp://acquisition/run/{run_id}.json"
        try:
            client = JapanApiClient(
                min_interval_seconds=options.min_interval_seconds,
            )
            manifest = JapanAcquisitionManifest.from_options(
                run_id=run_id,
                destination=str(destination),
                started_at=report.started_at,
                api_base_url=client.base_url,
                options=options,
            )
            report.manifest_locator = acquisition_manifest_locator(run_id)
            report.manifest_digest = _store_manifest(archive, manifest)
            retry_queue_failure = (
                _validate_retry_queue_manifest(archive) if options.retry_only else None
            )
            _store_report(archive, run_locator, report)
            if retry_queue_failure is not None:
                _record_failure(archive, report, run_locator, retry_queue_failure)
            laws = _acquire_catalog(archive, client, options, report, run_locator)
            report.catalog_laws = len(laws)
            _store_report(archive, run_locator, report)

            histories = _acquire_histories(
                archive, client, laws, options, report, run_locator
            )
            revisions = _revision_worklist(histories, options)
            report.revision_candidates = len(revisions)
            _store_report(archive, run_locator, report)

            _acquire_revision_xml(
                archive, client, revisions, options, report, run_locator
            )
            report.ended_at = datetime.now(UTC).isoformat()
            _store_report(archive, run_locator, report)
            archive.store(
                "jp://acquisition/latest.json",
                _json_bytes(report.as_dict()),
                storage_class="json",
                metadata={"run_id": report.run_id, "kind": "japan_acquisition_summary"},
            )
        except BaseException as exc:
            # A main-thread failure must not leave a report that looks merely
            # in-progress forever.  Persist one named terminal residual and a
            # timestamp, then re-raise so callers still fail loudly.
            _record_unhandled_coordinator_failure(archive, report, run_locator, exc)
            raise
        finally:
            archive.close()

    print(
        "Japan acquisition complete: "
        f"laws={report.catalog_laws:,} "
        f"histories={report.histories_fetched + report.histories_cached:,} "
        f"revisions={report.revisions_fetched + report.revisions_cached:,} "
        f"failures={len(report.failures):,}",
        file=sys.stderr,
        flush=True,
    )
    if report.failures and options.strict:
        raise RuntimeError(
            f"JAPAN_ACQUISITION_STRICT_FAILURE: {len(report.failures)} residuals"
        )
    return report


def _acquire_catalog(
    archive: _AcquisitionArchive,
    client: _CatalogClient,
    options: JapanAcquisitionOptions,
    report: JapanAcquisitionReport,
    run_locator: str,
) -> list[JPLawIdentity]:
    laws_by_id: dict[str, JPLawIdentity] = {}
    offset = 0
    total_count: int | None = None
    catalog_exhausted = False
    scope_capped = False
    while total_count is None or offset < total_count:
        locator = catalog_page_locator(offset, options.page_size)
        endpoint = f"{client.base_url.rstrip('/')}/laws?offset={offset}&limit={options.page_size}"
        raw = archive.get(locator)
        if raw is None:
            if options.retry_only:
                _record_failure(
                    archive,
                    report,
                    run_locator,
                    JPFetchFailure(
                        phase="catalog",
                        url=endpoint,
                        locator=locator,
                        rule_id="japan_retry_only_catalog_page_missing",
                        reason=(
                            "retry-only acquisition will not fetch a catalog page "
                            "that is absent from the archive"
                        ),
                        detail="restore the original catalog run before retrying",
                        disposition="retry_blocked",
                    ),
                )
                break
            try:
                response = client.fetch_laws_response(
                    offset=offset, limit=options.page_size
                )
            except JapanNetworkError as exc:
                _record_failure(
                    archive,
                    report,
                    run_locator,
                    JPFetchFailure(
                        phase="catalog",
                        url=endpoint,
                        locator=locator,
                        rule_id="japan_catalog_transport_failed",
                        reason=exc.reason,
                        detail=exc.detail,
                        status_code=exc.status_code,
                        content_type=exc.content_type,
                        body_digest=exc.body_digest,
                        body_preview=exc.body_preview,
                        disposition="transport_retryable",
                        headers=exc.headers,
                        incident_id=exc.incident_id,
                    ),
                )
                break
            _store_http_response_envelope(
                archive,
                f"jp://acquisition/run/{report.run_id}/catalog/"
                f"{offset:012d}.response.json",
                response,
            )
            if not response.is_success:
                if response.body:
                    archive.store(
                        f"jp://acquisition/run/{report.run_id}/catalog/"
                        f"{offset:012d}.body",
                        response.body,
                        storage_class="json",
                        metadata={
                            "kind": "japan_catalog_error_body",
                            "run_id": report.run_id,
                            "offset": str(offset),
                        },
                    )
                _record_failure(
                    archive,
                    report,
                    run_locator,
                    JPFetchFailure(
                        phase="catalog",
                        url=endpoint,
                        locator=locator,
                        rule_id="japan_catalog_http_response",
                        reason=f"e-Gov returned HTTP {response.status_code}",
                        detail=response.body_preview,
                        status_code=response.status_code,
                        content_type=response.content_type,
                        body_digest=response.body_digest,
                        body_preview=response.body_preview,
                        disposition=_http_disposition(
                            response.status_code, response.body_preview
                        ),
                        headers=response.headers,
                        delay_seconds=response.delay_seconds,
                        incident_id=response.incident_id,
                    ),
                )
                break
            if not response.body:
                _record_failure(
                    archive,
                    report,
                    run_locator,
                    JPFetchFailure(
                        phase="catalog",
                        url=endpoint,
                        locator=locator,
                        rule_id="japan_catalog_empty_response",
                        reason="e-Gov returned an empty catalog response",
                        detail=response.body_preview,
                        status_code=response.status_code,
                        content_type=response.content_type,
                        body_digest=response.body_digest,
                        body_preview=response.body_preview,
                        disposition="malformed_response",
                        headers=response.headers,
                        delay_seconds=response.delay_seconds,
                        incident_id=response.incident_id,
                    ),
                )
                break
            try:
                page = parse_law_page(
                    response.body,
                    endpoint=response.url,
                    offset=offset,
                    limit=options.page_size,
                )
            except (JapanApiPayloadError, JapanRevisionIdError) as exc:
                _record_failure(
                    archive,
                    report,
                    run_locator,
                    JPFetchFailure(
                        phase="catalog",
                        url=endpoint,
                        locator=locator,
                        rule_id="japan_catalog_payload_unresolved",
                        reason=str(exc),
                        detail=(
                            exc.payload_excerpt
                            if isinstance(exc, JapanApiPayloadError)
                            else str(exc)
                        ),
                        status_code=response.status_code,
                        content_type=response.content_type,
                        body_digest=response.body_digest,
                        body_preview=response.body_preview,
                        disposition="malformed_response",
                        headers=response.headers,
                        delay_seconds=response.delay_seconds,
                        incident_id=response.incident_id,
                    ),
                )
                break
            raw = response.body
            archive.store(
                locator,
                raw,
                storage_class="json",
                metadata={
                    "kind": "japan_law_catalog_page",
                    "source_url": endpoint,
                    "offset": str(offset),
                    "limit": str(options.page_size),
                    "status_code": response.status_code,
                    "content_type": response.content_type,
                    "body_sha256": response.body_digest,
                    "incident_id": response.incident_id,
                },
            )
            report.catalog_pages_fetched += 1
            _record_phase_terminal(report, "catalog", "fetched")
        else:
            page = parse_law_page(
                raw,
                endpoint=endpoint,
                offset=offset,
                limit=options.page_size,
            )
            report.catalog_pages_cached += 1
            _record_phase_terminal(report, "catalog", "cached")
        if total_count is None:
            total_count = page.total_count
            print(
                f"  e-Gov catalog: {total_count:,} law works",
                file=sys.stderr,
                flush=True,
            )
        for law in page.laws:
            laws_by_id.setdefault(law.law_id, law)
        if options.max_laws is not None and len(laws_by_id) >= options.max_laws:
            scope_capped = True
            break
        next_offset = page.next_offset
        if next_offset is None:
            catalog_exhausted = True
            break
        if next_offset <= offset:
            raise RuntimeError(
                "JAPAN_CATALOG_PAGINATION_UNRESOLVED: e-Gov returned a non-advancing "
                f"next_offset={next_offset} at offset={offset}"
            )
        offset = next_offset
    laws = list(laws_by_id.values())
    if options.max_laws is not None:
        laws = laws[: options.max_laws]
    report.catalog_expected_laws = total_count
    report.catalog_terminal_status = (
        "scope_capped"
        if scope_capped
        else "complete"
        if catalog_exhausted
        else "partial_unresolved"
    )
    return laws


def _acquire_histories(
    archive: _AcquisitionArchive,
    client: _HistoryClient,
    laws: list[JPLawIdentity],
    options: JapanAcquisitionOptions,
    report: JapanAcquisitionReport,
    run_locator: str,
) -> list[JPLawHistory]:
    histories: list[JPLawHistory] = []
    jobs: list[JPLawIdentity] = []
    retry_history_locators = (
        _retry_locators(archive, "history") if options.retry_only else None
    )
    retry_revision_locators = (
        _retry_locators(archive, "revision_xml") if options.retry_only else None
    )
    # A revision-only retry still needs the cached history projection to
    # reconstruct its revision worklist.  The queue admits only the revision
    # locator for mutation; cached histories are read-only context.  Do not
    # mistake an empty history lane for permission to refetch missing history.
    cached_history_context = bool(retry_revision_locators)
    for law in laws:
        history_locator = law_history_locator(law.law_id)
        if (
            retry_history_locators is not None
            and not cached_history_context
            and history_locator not in retry_history_locators
        ):
            continue
        raw = archive.get(history_locator)
        if raw is None:
            if (
                retry_history_locators is None
                or history_locator in retry_history_locators
            ):
                jobs.append(law)
            continue
        try:
            history = parse_law_history(
                raw,
                endpoint=f"{client.base_url.rstrip('/')}/law_revisions/{law.law_id}",
            )
        except (JapanApiPayloadError, JapanRevisionIdError) as exc:
            _record_failure(
                archive,
                report,
                run_locator,
                JPFetchFailure(
                    phase="history",
                    url=f"{client.base_url.rstrip('/')}/law_revisions/{law.law_id}",
                    locator=law_history_locator(law.law_id),
                    rule_id=_history_failure_rule(exc),
                    reason=_history_failure_reason(exc),
                    detail=(
                        exc.payload_excerpt
                        if isinstance(exc, JapanApiPayloadError)
                        else str(exc)
                    ),
                ),
            )
            if (
                retry_history_locators is not None
                and history_locator in retry_history_locators
            ):
                jobs.append(law)
            continue
        histories.append(history)
        report.histories_cached += 1
        _record_phase_terminal(report, "history", "cached")

    if jobs:
        print(
            f"  revision histories: {len(jobs):,} to fetch, "
            f"{report.histories_cached:,} cached",
            file=sys.stderr,
            flush=True,
        )
    batch_size = max(options.workers * 4, options.workers)
    systemic_counts: dict[str, int] = {}
    next_job = 0
    breaker_tripped = False
    while next_job < len(jobs):
        batch = jobs[next_job : next_job + batch_size]
        next_job += len(batch)
        with ThreadPoolExecutor(max_workers=options.workers) as pool:
            futures: dict[Future[_HistoryResult], JPLawIdentity] = {
                pool.submit(_fetch_history, client, law): law for law in batch
            }
            for future in as_completed(futures):
                law = futures[future]
                try:
                    result = future.result()
                except Exception as exc:
                    # A worker exception is still one owned source unit.  Do
                    # not let ``Future.result`` abort the whole run and lose
                    # the law from the failure ledger; retain an explicit
                    # retryable receipt with the bounded exception witness.
                    worker_failure = JPFetchFailure(
                        phase="history",
                        url=history_url(law.law_id, base_url=client.base_url),
                        locator=law_history_locator(law.law_id),
                        rule_id="japan_history_worker_failed",
                        reason=(
                            "history worker raised outside the typed fetch/error "
                            "boundary; the source unit remains unaccounted until retry"
                        ),
                        detail=_worker_exception_detail(exc),
                        disposition="transport_retryable",
                    )
                    _store_history_attempts(
                        archive,
                        report.run_id,
                        law,
                        (
                            JPFetchAttempt(
                                phase="history",
                                identifier_form="law_id",
                                identifier=law.law_id,
                                url=worker_failure.url,
                                attempt=0,
                                status_code=None,
                                content_type="",
                                body_digest="",
                                body_preview=worker_failure.detail,
                                disposition="worker_failed",
                            ),
                        ),
                    )
                    _record_failure(archive, report, run_locator, worker_failure)
                    continue
                if result.failure is not None:
                    _store_history_attempts(
                        archive,
                        report.run_id,
                        result.law,
                        result.attempts,
                        responses=result.responses,
                    )
                    _record_failure(archive, report, run_locator, result.failure)
                    signature = _history_systemic_signature(result.failure)
                    systemic_counts[signature] = systemic_counts.get(signature, 0) + 1
                    if (
                        not breaker_tripped
                        and systemic_counts[signature] == options.history_circuit_breaker
                    ):
                        breaker_tripped = True
                        report.history_circuit_breaker_triggers += 1
                        report.history_circuit_breaker_signatures.append(signature)
                        remaining = jobs[next_job:]
                        _record_history_circuit_breaker_pending(
                            archive,
                            report,
                            run_locator,
                            remaining,
                            signature,
                            base_url=client.base_url,
                        )
                        report.history_circuit_breaker_pending += len(remaining)
                        next_job = len(jobs)
                    continue
                assert result.raw is not None
                assert result.history is not None
                _store_history_attempts(
                    archive,
                    report.run_id,
                    result.law,
                    result.attempts,
                    responses=result.responses,
                )
                archive.store(
                    law_history_locator(result.law.law_id),
                    result.raw,
                    storage_class="json",
                    metadata={
                        "kind": "japan_law_revision_history",
                        "law_id": result.law.law_id,
                        "source_url": f"{client.base_url.rstrip('/')}/law_revisions/{result.law.law_id}",
                    },
                )
                histories.append(result.history)
                report.histories_fetched += 1
                _record_phase_terminal(report, "history", "fetched")
                if result.selected_attempt is not None and result.selected_attempt > 1:
                    report.history_identifier_fallbacks += 1
                if report.histories_fetched % options.progress_every == 0:
                    _store_report(archive, run_locator, report)
                    print(
                        f"  histories fetched={report.histories_fetched:,} "
                        f"cached={report.histories_cached:,} "
                        f"failures={len(report.failures):,}",
                        file=sys.stderr,
                        flush=True,
                    )
        if report.history_circuit_breaker_pending:
            break
    histories.sort(key=lambda item: item.law.law_id)
    report.history_requested = sum(
        sum(counts.values())
        for phase, counts in report.phase_terminal_counts.items()
        if phase == "history"
    )
    return histories


def _fetch_history(client: _HistoryClient, law: JPLawIdentity) -> _HistoryResult:
    attempts: list[JPFetchAttempt] = []
    responses: list[tuple[int, JapanHttpResponse]] = []
    last_error: JapanNetworkError | JapanApiPayloadError | JapanRevisionIdError | None = None
    last_status: int | None = None
    last_content_type = ""
    last_digest = ""
    last_preview = ""
    # These are deliberate acquisition rungs, not a hidden broadening of
    # target identity.  The parsed response must still name the catalogued
    # law before it can be stored under that law's canonical locator.
    rungs = (("law_id", law.law_id), ("encoded_law_num", law.law_num))
    for attempt_index, (identifier_form, identifier) in enumerate(rungs, start=1):
        url = history_url(identifier, base_url=client.base_url)
        try:
            response = client.fetch_history_response(identifier)
        except JapanNetworkError as exc:
            last_error = exc
            last_status = exc.status_code
            last_content_type = exc.content_type
            last_digest = exc.body_digest
            last_preview = exc.body_preview or exc.detail
            attempts.append(
                JPFetchAttempt(
                    phase="history",
                    identifier_form=identifier_form,
                    identifier=identifier,
                    url=url,
                    attempt=attempt_index,
                    status_code=exc.status_code,
                    content_type=exc.content_type,
                body_digest=exc.body_digest,
                body_preview=exc.body_preview or exc.detail,
                disposition="transport_failed",
                headers=exc.headers,
                delay_seconds=None,
                incident_id=exc.incident_id
                or response_incident_id(
                    status_code=exc.status_code,
                    content_type=exc.content_type,
                    body_digest=exc.body_digest,
                    body_preview=exc.body_preview or exc.detail,
                ),
            )
            )
            continue

        last_status = response.status_code
        responses.append((attempt_index, response))
        last_content_type = response.content_type
        last_digest = response.body_digest
        last_preview = response.body_preview
        if not response.is_success:
            disposition = _http_disposition(response.status_code, response.body_preview)
            attempts.append(
                JPFetchAttempt(
                    phase="history",
                    identifier_form=identifier_form,
                    identifier=identifier,
                    url=url,
                    attempt=attempt_index,
                    status_code=response.status_code,
                    content_type=response.content_type,
                    body_digest=response.body_digest,
                    body_preview=response.body_preview,
                    disposition=disposition,
                    headers=response.headers,
                    delay_seconds=response.delay_seconds,
                    incident_id=response.incident_id,
                )
            )
            last_error = JapanNetworkError(
                url=url,
                reason=f"HTTP status {response.status_code}",
                detail=response.body_preview,
                status_code=response.status_code,
                content_type=response.content_type,
                body_digest=response.body_digest,
                body_preview=response.body_preview,
                attempt=attempt_index,
                headers=response.headers,
                elapsed_seconds=response.elapsed_seconds,
                incident_id=response.incident_id,
            )
            continue
        try:
            history = parse_law_history(response.body, endpoint=url)
        except (JapanApiPayloadError, JapanRevisionIdError) as exc:
            last_error = exc
            attempts.append(
                JPFetchAttempt(
                    phase="history",
                    identifier_form=identifier_form,
                    identifier=identifier,
                    url=url,
                    attempt=attempt_index,
                    status_code=response.status_code,
                    content_type=response.content_type,
                    body_digest=response.body_digest,
                    body_preview=response.body_preview,
                    disposition="malformed_response",
                    headers=response.headers,
                    delay_seconds=response.delay_seconds,
                    incident_id=response.incident_id,
                )
            )
            continue
        if history.law.law_id != law.law_id:
            mismatch = JapanApiPayloadError(
                endpoint=url,
                reason=(
                    "history response law_id disagrees with the catalogued work "
                    f"({history.law.law_id!r} != {law.law_id!r})"
                ),
                payload_excerpt=response.body_preview,
            )
            last_error = mismatch
            attempts.append(
                JPFetchAttempt(
                    phase="history",
                    identifier_form=identifier_form,
                    identifier=identifier,
                    url=url,
                    attempt=attempt_index,
                    status_code=response.status_code,
                    content_type=response.content_type,
                    body_digest=response.body_digest,
                    body_preview=response.body_preview,
                    disposition="identity_mismatch",
                    headers=response.headers,
                    delay_seconds=response.delay_seconds,
                    incident_id=response.incident_id,
                )
            )
            continue
        attempts.append(
            JPFetchAttempt(
                phase="history",
                identifier_form=identifier_form,
                identifier=identifier,
                url=url,
                attempt=attempt_index,
                status_code=response.status_code,
                content_type=response.content_type,
                body_digest=response.body_digest,
                body_preview=response.body_preview,
                disposition="admitted",
                headers=response.headers,
                delay_seconds=response.delay_seconds,
                incident_id=response.incident_id,
            )
        )
        return _HistoryResult(
            law=law,
            raw=response.body,
            history=history,
            failure=None,
            attempts=tuple(attempts),
            selected_attempt=attempt_index,
            responses=tuple(responses),
        )

    if last_error is None:
        last_error = JapanNetworkError(
            url=history_url(law.law_id, base_url=client.base_url),
            reason="all history identifier rungs were exhausted",
            detail=last_preview,
        )
    return _HistoryResult(
        law=law,
        raw=None,
        history=None,
        failure=JPFetchFailure(
            phase="history",
            url=history_url(law.law_id, base_url=client.base_url),
            locator=law_history_locator(law.law_id),
            rule_id="japan_history_identifier_rungs_exhausted",
            reason=(
                "law-id and encoded-law-number history acquisition rungs did not "
                "produce an identity-agreeing history"
            ),
            detail=_attempts_detail(attempts, last_error),
            status_code=last_status,
            content_type=last_content_type,
            body_digest=last_digest,
            body_preview=last_preview,
            attempt=len(attempts),
            disposition=_terminal_history_disposition(attempts),
            incident_id=(attempts[-1].incident_id if attempts else ""),
        ),
        attempts=tuple(attempts),
        responses=tuple(responses),
    )


def _attempts_detail(
    attempts: list[JPFetchAttempt],
    last_error: JapanNetworkError | JapanApiPayloadError | JapanRevisionIdError,
) -> str:
    payload = {
        "last_error": str(last_error),
        "attempts": [attempt.as_dict() for attempt in attempts],
    }
    return json.dumps(payload, ensure_ascii=False, sort_keys=True)[:400]


def _history_systemic_signature(failure: JPFetchFailure) -> str:
    """Group repeatable incidents without dropping each law's own receipt."""

    preview = failure.body_preview or failure.detail
    return json.dumps(
        {
            "incident_id": failure.incident_id,
            "rule_id": failure.rule_id,
            "status_code": failure.status_code,
            "body_preview": preview[:120],
        },
        ensure_ascii=False,
        sort_keys=True,
    )


def _http_disposition(status_code: int, body_preview: str) -> str:
    """Classify a publisher response without treating a status as semantics."""
    if status_code in {408, 425, 429} or status_code >= 500:
        return "transport_retryable"
    if status_code in {400, 404} and _looks_like_missing_page(body_preview):
        return "publisher_not_found"
    if 400 <= status_code < 500:
        return "terminal_publisher_response"
    return "publisher_response_unresolved"


def _store_http_response_envelope(
    archive: _AcquisitionArchive,
    locator: str,
    response: JapanHttpResponse,
) -> None:
    """Persist bounded response facts beside the immutable response body."""

    archive.store(
        locator,
        _json_bytes(
            {
                "url": response.url,
                "status_code": response.status_code,
                "content_type": response.content_type,
                "body_digest": response.body_digest,
                "body_preview": response.body_preview,
                "headers": [list(item) for item in response.headers],
                "elapsed_seconds": response.elapsed_seconds,
                "delay_seconds": response.delay_seconds,
                "incident_id": response.incident_id,
            }
        ),
        storage_class="json",
        metadata={
            "kind": "japan_http_response_envelope",
            "source_url": response.url,
            "status_code": response.status_code,
            "content_type": response.content_type,
            "body_sha256": response.body_digest,
            "incident_id": response.incident_id,
        },
    )


def _terminal_history_disposition(attempts: list[JPFetchAttempt]) -> str:
    if not attempts:
        return "terminal"
    # Prefer a typed malformed/identity result over a generic final HTTP
    # status, but keep retryable incidents visible when no stronger result was
    # observed.
    priority = {
        "malformed_response": 50,
        "identity_mismatch": 45,
        "publisher_not_found": 40,
        "terminal_publisher_response": 35,
        "transport_retryable": 30,
        "transport_failed": 30,
        "publisher_response_unresolved": 20,
    }
    return max(
        (attempt.disposition for attempt in attempts),
        key=lambda item: priority.get(item, 1),
    )


def _record_history_circuit_breaker_pending(
    archive: _AcquisitionArchive,
    report: JapanAcquisitionReport,
    run_locator: str,
    laws: list[JPLawIdentity],
    signature: str,
    *,
    base_url: str,
) -> None:
    """Receipt every unsubmitted law when a systemic incident trips the breaker."""

    for law in laws:
        locator = law_history_locator(law.law_id)
        attempt = JPFetchAttempt(
            phase="history",
            identifier_form="law_id",
            identifier=law.law_id,
            url=history_url(law.law_id, base_url=base_url),
            attempt=0,
            status_code=None,
            content_type="",
            body_digest="",
            body_preview=signature[:400],
            disposition="systemic_pending",
        )
        _store_history_attempts(archive, report.run_id, law, (attempt,))
        _record_failure(
            archive,
            report,
            run_locator,
            JPFetchFailure(
                phase="history",
                url=history_url(law.law_id, base_url=base_url),
                locator=locator,
                rule_id="japan_history_circuit_breaker_pending",
                reason=(
                    "history acquisition stopped before this law was queried "
                    "because a repeatable systemic incident reached the "
                    "configured circuit-breaker threshold"
                ),
                detail=signature,
                disposition="systemic_pending",
                incident_id=json.loads(signature).get("incident_id", "")
                if signature.startswith("{")
                else "",
            ),
        )


def _store_history_attempts(
    archive: _AcquisitionArchive,
    run_id: str,
    law: JPLawIdentity,
    attempts: tuple[JPFetchAttempt, ...],
    *,
    responses: tuple[tuple[int, JapanHttpResponse], ...] = (),
) -> None:
    archive.store(
        f"jp://acquisition/run/{run_id}/history/{law.law_id}/attempts.json",
        _json_bytes(
            {
                "law_id": law.law_id,
                "law_num": law.law_num,
                "attempts": [attempt.as_dict() for attempt in attempts],
            }
        ),
        storage_class="json",
        metadata={
            "kind": "japan_history_response_envelope",
            "run_id": run_id,
            "law_id": law.law_id,
        },
    )
    for attempt_index, response in responses:
        prefix = (
            f"jp://acquisition/run/{run_id}/history/{law.law_id}/attempt/"
            f"{attempt_index:02d}"
        )
        _store_http_response_envelope(
            archive,
            f"{prefix}.response.json",
            response,
        )
        if response.body:
            archive.store(
                f"{prefix}.body",
                response.body,
                storage_class="json",
                metadata={
                    "kind": "japan_history_response_body",
                    "run_id": run_id,
                    "law_id": law.law_id,
                    "attempt": str(attempt_index),
                    "status_code": response.status_code,
                },
            )


def _history_failure_rule(
    exc: JapanNetworkError | JapanApiPayloadError | JapanRevisionIdError,
) -> str:
    if isinstance(exc, JapanNetworkError):
        return "japan_history_fetch_failed"
    if isinstance(exc, JapanApiPayloadError) and _looks_like_missing_page(
        exc.payload_excerpt
    ):
        return "japan_history_source_missing"
    return "japan_history_payload_unresolved"


def _history_failure_reason(
    exc: JapanNetworkError | JapanApiPayloadError | JapanRevisionIdError,
) -> str:
    if isinstance(exc, JapanApiPayloadError) and _looks_like_missing_page(
        exc.payload_excerpt
    ):
        return "e-Gov returned its not-found page for this historical law work"
    return str(exc)


def _looks_like_missing_page(payload_excerpt: str) -> bool:
    return "ご利用のページが見つかりません" in payload_excerpt or (
        "<html" in payload_excerpt.lower() and "not found" in payload_excerpt.lower()
    )


def _revision_worklist(
    histories: list[JPLawHistory], options: JapanAcquisitionOptions
) -> list[JPRevisionRecord]:
    revisions: list[JPRevisionRecord] = []
    for history in histories:
        selected = history.revisions[:1] if options.current_only else history.revisions
        revisions.extend(selected)
    revisions.sort(key=lambda item: item.revision_id.raw)
    if options.max_revisions is not None:
        revisions = revisions[: options.max_revisions]
    return revisions


def _acquire_revision_xml(
    archive: _AcquisitionArchive,
    client: _RevisionClient,
    revisions: list[JPRevisionRecord],
    options: JapanAcquisitionOptions,
    report: JapanAcquisitionReport,
    run_locator: str,
) -> None:
    existing = set(archive.locators("jp://law/%/revision/%.xml"))
    retry_locators = (
        _retry_locators(archive, "revision_xml") if options.retry_only else None
    )
    jobs = [
        revision
        for revision in revisions
        if revision_xml_locator(revision.revision_id) not in existing
        and (
            retry_locators is None
            or revision_xml_locator(revision.revision_id) in retry_locators
        )
    ]
    report.revisions_cached += sum(
        revision_xml_locator(revision.revision_id) in existing for revision in revisions
    )
    report.revision_requested = len(revisions)
    for _ in range(report.revisions_cached):
        _record_phase_terminal(report, "revision_xml", "cached")
    print(
        f"  revision XML: {len(jobs):,} to fetch, "
        f"{report.revisions_cached:,} cached",
        file=sys.stderr,
        flush=True,
    )
    def consume(result: _RevisionResult) -> None:
        if result.response is not None:
            _store_http_response_envelope(
                archive,
                f"jp://acquisition/run/{report.run_id}/revision/"
                f"{result.revision.revision_id.raw}.response.json",
                result.response,
            )
        if result.failure is not None:
            _record_failure(archive, report, run_locator, result.failure)
            return
        assert result.raw is not None
        locator = revision_xml_locator(result.revision.revision_id)
        archive.store(
            locator,
            result.raw,
            storage_class="xml",
            metadata={
                "kind": "japan_egov_revision_checkpoint",
                "source_role": "egov_revision_checkpoint",
                "source_url": revision_xml_url(
                    result.revision.revision_id,
                    base_url=client.base_url,
                ),
                "content_sha256": content_digest(result.raw),
                **result.revision.archive_metadata(),
            },
        )
        report.revisions_fetched += 1
        _record_phase_terminal(report, "revision_xml", "fetched")
        if report.revisions_fetched % options.progress_every == 0:
            _store_report(archive, run_locator, report)
            print(
                f"  revision XML fetched={report.revisions_fetched:,} "
                f"cached={report.revisions_cached:,} "
                f"failures={len(report.failures):,}",
                file=sys.stderr,
                flush=True,
            )

    # Do not submit the entire corpus at once.  A completed Future retains its
    # result (including the full XML byte body) until the Future is released;
    # the old all-at-once submission therefore accumulated gigabytes of
    # already-stored checkpoints before the writer could reach the tail.  Keep
    # only a small worker-scaled window in flight and release each Future after
    # its result has been persisted.  This is source acquisition bookkeeping,
    # not legal ordering: completion order is sorted only for stable receipts.
    window = max(options.workers * 4, options.workers)
    job_iter = iter(jobs)
    pending: dict[Future[_RevisionResult], JPRevisionRecord] = {}
    with ThreadPoolExecutor(max_workers=options.workers) as pool:
        for _ in range(min(window, len(jobs))):
            try:
                revision = next(job_iter)
            except StopIteration:
                break
            pending[pool.submit(_fetch_revision_xml, client, revision)] = revision
        while pending:
            done, _ = wait(tuple(pending), return_when=FIRST_COMPLETED)
            for future in sorted(
                done, key=lambda item: pending[item].revision_id.raw
            ):
                revision = pending.pop(future)
                try:
                    result = future.result()
                except Exception as exc:
                    # Preserve one retryable receipt for an unexpected worker
                    # failure instead of dropping the revision or aborting the
                    # single-writer acquisition loop.
                    consume(
                        _RevisionResult(
                            revision=revision,
                            raw=None,
                            failure=JPFetchFailure(
                                phase="revision_xml",
                                url=revision_xml_url(
                                    revision.revision_id,
                                    base_url=client.base_url,
                                ),
                                locator=revision_xml_locator(revision.revision_id),
                                rule_id="japan_revision_xml_worker_failed",
                                reason=(
                                    "revision XML worker raised outside the typed "
                                    "fetch/error boundary; the checkpoint remains "
                                    "unaccounted until retry"
                                ),
                                detail=_worker_exception_detail(exc),
                                disposition="transport_retryable",
                            ),
                        )
                    )
                else:
                    consume(result)
                try:
                    revision = next(job_iter)
                except StopIteration:
                    continue
                pending[pool.submit(_fetch_revision_xml, client, revision)] = revision


def _fetch_revision_xml(
    client: _RevisionClient, revision: JPRevisionRecord
) -> _RevisionResult:
    url = revision_xml_url(revision.revision_id, base_url=client.base_url)
    try:
        response = client.fetch_revision_xml_response(revision.revision_id)
    except JapanNetworkError as exc:
        return _RevisionResult(
            revision=revision,
            raw=None,
            failure=JPFetchFailure(
                phase="revision_xml",
                url=url,
                locator=revision_xml_locator(revision.revision_id),
                rule_id="japan_revision_xml_fetch_failed",
                reason=str(exc),
                detail=exc.detail,
                status_code=exc.status_code,
                content_type=exc.content_type,
                body_digest=exc.body_digest,
                body_preview=exc.body_preview,
                disposition="transport_retryable",
                headers=exc.headers,
                incident_id=exc.incident_id,
            ),
        )
    if not response.is_success:
        disposition = _http_disposition(response.status_code, response.body_preview)
        return _RevisionResult(
            revision=revision,
            raw=None,
            failure=JPFetchFailure(
                phase="revision_xml",
                url=url,
                locator=revision_xml_locator(revision.revision_id),
                rule_id="japan_revision_xml_http_response",
                reason=f"e-Gov returned HTTP {response.status_code}",
                detail=response.body_preview,
                status_code=response.status_code,
                content_type=response.content_type,
                body_digest=response.body_digest,
                body_preview=response.body_preview,
                disposition=disposition,
                headers=response.headers,
                delay_seconds=response.delay_seconds,
                incident_id=response.incident_id,
            ),
            response=response,
        )
    raw = response.body
    if b"<Law" not in raw[:2048]:
        return _RevisionResult(
            revision=revision,
            raw=None,
            failure=JPFetchFailure(
                phase="revision_xml",
                url=url,
                locator=revision_xml_locator(revision.revision_id),
                rule_id="japan_revision_xml_checkpoint_uncheckable",
                reason=(
                    "e-Gov response did not contain a Law root; the checkpoint is "
                    "unavailable or was returned in an unexpected error format"
                ),
                detail=raw[:400].decode("utf-8", errors="replace"),
                status_code=response.status_code,
                content_type=response.content_type,
                body_digest=response.body_digest,
                body_preview=response.body_preview,
                disposition="malformed_response",
                headers=response.headers,
                delay_seconds=response.delay_seconds,
                incident_id=response.incident_id,
            ),
            response=response,
        )
    return _RevisionResult(
        revision=revision, raw=raw, failure=None, response=response
    )


def _worker_exception_detail(exc: BaseException) -> str:
    """Return a bounded diagnostic for an unexpected acquisition worker error."""

    detail = str(exc).strip()
    if not detail:
        detail = "(worker exception had no message)"
    return f"exception_type={type(exc).__name__}; message={detail[:360]}"[:400]


def _record_unhandled_coordinator_failure(
    archive: _AcquisitionArchive,
    report: JapanAcquisitionReport,
    run_locator: str,
    exc: BaseException,
) -> None:
    """Persist one terminal receipt for a coordinator-level exception."""

    _record_failure(
        archive,
        report,
        run_locator,
        JPFetchFailure(
            phase="acquisition",
            url="internal://lawvm/japan/acquisition",
            locator=run_locator,
            rule_id="japan_acquisition_unhandled_exception",
            reason=(
                "the acquisition coordinator raised outside a typed "
                "fetch/worker result"
            ),
            detail=_worker_exception_detail(exc),
            disposition="terminal",
        ),
    )
    report.ended_at = datetime.now(UTC).isoformat()
    _store_report(archive, run_locator, report)


def _record_failure(
    archive: _AcquisitionArchive,
    report: JapanAcquisitionReport,
    run_locator: str,
    failure: JPFetchFailure,
) -> None:
    report.failures.append(failure)
    report.failure_disposition_counts[failure.disposition] = (
        report.failure_disposition_counts.get(failure.disposition, 0) + 1
    )
    _record_phase_terminal(report, failure.phase, failure.disposition)
    report.retry_queue_count = sum(
        1
        for item in report.failures
        if item.disposition in {"transport_retryable", "systemic_pending"}
    )
    sequence = len(report.failures)
    archive.store(
        f"jp://acquisition/run/{report.run_id}/failure/{sequence:08d}.json",
        _json_bytes(failure.as_dict()),
        storage_class="json",
        metadata={
            "kind": "japan_acquisition_failure",
            "run_id": report.run_id,
            "rule_id": failure.rule_id,
            "phase": failure.phase,
        },
    )
    if sequence <= 20 or sequence % 100 == 0:
        print(
            f"  residual {failure.rule_id}: {failure.url}",
            file=sys.stderr,
            flush=True,
        )
    _store_report(archive, run_locator, report)


def _record_phase_terminal(
    report: JapanAcquisitionReport, phase: str, disposition: str
) -> None:
    counts = report.phase_terminal_counts.setdefault(phase, {})
    counts[disposition] = counts.get(disposition, 0) + 1


def _store_report(
    archive: _AcquisitionArchive, locator: str, report: JapanAcquisitionReport
) -> None:
    archive.store(
        locator,
        _json_bytes(report.as_dict()),
        storage_class="json",
        metadata={"kind": "japan_acquisition_run", "run_id": report.run_id},
    )
    retry_items = [
        failure.as_dict()
        for failure in report.failures
        if failure.disposition in {"transport_retryable", "systemic_pending"}
    ]
    queue_payload = {
        "run_id": report.run_id,
        "generated_at": datetime.now(UTC).isoformat(),
        "items": retry_items,
        "count": len(retry_items),
    }
    # A retry queue is a projection of one run's source scope, not a free
    # floating list of URLs.  New runs carry the immutable input manifest
    # linkage so a later retry can prove which endpoint/options produced the
    # candidates.  Keep legacy hand-built reports readable by omitting the
    # linkage when no manifest was supplied.
    if report.manifest_locator:
        queue_payload.update(
            {
                "manifest_locator": report.manifest_locator,
                "manifest_digest": report.manifest_digest,
                "manifest_schema_version": JapanAcquisitionManifest.schema_version,
            }
        )
    archive.store(
        f"jp://acquisition/run/{report.run_id}/retry_queue.json",
        _json_bytes(queue_payload),
        storage_class="json",
        metadata={
            "kind": "japan_acquisition_retry_queue",
            "run_id": report.run_id,
        },
    )
    # A retry-only run must keep reading the previous run's queue while it is
    # active; replacing the global projection at startup would turn its input
    # into an empty self-queue.  Publish the new queue only at normal run end.
    if not report.retry_only or report.ended_at is not None:
        archive.store(
            "jp://acquisition/retry_queue.json",
            _json_bytes(queue_payload),
            storage_class="json",
            metadata={
                "kind": "japan_acquisition_latest_retry_queue",
                "run_id": report.run_id,
            },
        )


def _store_manifest(
    archive: _AcquisitionArchive, manifest: JapanAcquisitionManifest
) -> str:
    """Persist one immutable run-input receipt before any fetch begins."""

    return archive.store(
        acquisition_manifest_locator(manifest.run_id),
        _json_bytes(manifest.as_dict()),
        storage_class="json",
        metadata={
            "kind": "japan_acquisition_manifest",
            "schema_version": manifest.schema_version,
            "run_id": manifest.run_id,
        },
    )


def _retry_locators(
    archive: _AcquisitionArchive, phase: str
) -> set[str]:
    """Return only source locators explicitly admitted to the retry queue."""

    raw = archive.get("jp://acquisition/retry_queue.json")
    if raw is None:
        return set()
    try:
        payload = json.loads(raw)
    except (json.JSONDecodeError, UnicodeDecodeError):
        return set()
    if not isinstance(payload, dict):
        return set()
    items = payload.get("items")
    if not isinstance(items, list):
        return set()
    locators: set[str] = set()
    for item in items:
        if not isinstance(item, dict):
            continue
        item_phase = item.get("phase")
        locator = item.get("locator")
        if item_phase == phase and isinstance(locator, str) and locator:
            locators.add(locator)
    return locators


def _validate_retry_queue_manifest(
    archive: _AcquisitionArchive,
) -> JPFetchFailure | None:
    """Require retry candidates to remain linked to an immutable run scope.

    A retry-only run with a missing or malformed queue used to fall through to
    an empty worklist and report apparent success.  Preserve that unsupported
    lane as one durable acquisition residual instead.  This validator is
    deliberately source-plane only: it proves queue/manifest bookkeeping, not
    the legal meaning of any fetched artifact.
    """

    queue_locator = "jp://acquisition/retry_queue.json"
    raw = archive.get(queue_locator)
    if raw is None:
        return _retry_queue_failure(
            rule_id="japan_retry_queue_manifest_missing",
            reason="retry-only acquisition has no persisted retry queue",
            detail="run a non-retry acquisition first so its manifest and queue are archived",
        )
    try:
        payload = json.loads(raw)
    except (json.JSONDecodeError, UnicodeDecodeError) as exc:
        return _retry_queue_failure(
            rule_id="japan_retry_queue_json_invalid",
            reason="persisted retry queue is not valid UTF-8 JSON",
            detail=str(exc),
        )
    if not isinstance(payload, dict):
        return _retry_queue_failure(
            rule_id="japan_retry_queue_shape_invalid",
            reason="persisted retry queue must be a JSON object",
            detail=type(payload).__name__,
        )
    items = payload.get("items")
    count = payload.get("count")
    if not isinstance(items, list) or type(count) is not int or count < 0:
        return _retry_queue_failure(
            rule_id="japan_retry_queue_items_shape_invalid",
            reason="retry queue items must be a list with a non-negative integer count",
            detail=(
                f"items={type(items).__name__}; count={count!r}"
            ),
        )
    if count != len(items):
        return _retry_queue_failure(
            rule_id="japan_retry_queue_count_mismatch",
            reason="retry queue count does not equal the retained item list",
            detail=f"count={count}; actual_items={len(items)}",
        )
    for index, item in enumerate(items):
        if not isinstance(item, dict):
            return _retry_queue_failure(
                rule_id="japan_retry_queue_item_invalid",
                reason="retry queue item is not a failure receipt object",
                detail=f"index={index}; type={type(item).__name__}",
            )
        typed_item = cast(dict[str, object], item)
        missing_fields: list[str] = []
        for field_name in ("phase", "locator", "rule_id", "disposition"):
            value = typed_item.get(field_name)
            if not isinstance(value, str) or not value.strip():
                missing_fields.append(field_name)
        missing = tuple(missing_fields)
        if missing:
            return _retry_queue_failure(
                rule_id="japan_retry_queue_item_fields_missing",
                reason="retry queue failure receipts lack required identity fields",
                detail=f"index={index}; missing={','.join(missing)}",
            )
        disposition = typed_item.get("disposition")
        if disposition not in {"transport_retryable", "systemic_pending"}:
            return _retry_queue_failure(
                rule_id="japan_retry_queue_disposition_not_retryable",
                reason="retry queue contains a receipt that is not retry-admissible",
                detail=f"index={index}; disposition={disposition!r}",
            )
    run_id = payload.get("run_id")
    manifest_locator = payload.get("manifest_locator")
    manifest_digest = payload.get("manifest_digest")
    schema_version = payload.get("manifest_schema_version")
    if not all(
        isinstance(value, str) and value.strip()
        for value in (run_id, manifest_locator, manifest_digest, schema_version)
    ):
        return _retry_queue_failure(
            rule_id="japan_retry_queue_manifest_link_missing",
            reason="retry queue lacks the run manifest locator, digest, or schema version",
            detail="legacy queues must be regenerated by a manifest-bearing acquisition run",
        )
    expected_locator = acquisition_manifest_locator(run_id)
    if manifest_locator != expected_locator:
        return _retry_queue_failure(
            rule_id="japan_retry_queue_manifest_scope_mismatch",
            reason="retry queue manifest locator is not bound to its run identity",
            detail=f"run_id={run_id!r}; locator={manifest_locator!r}; expected={expected_locator!r}",
        )
    if schema_version != JapanAcquisitionManifest.schema_version:
        return _retry_queue_failure(
            rule_id="japan_retry_queue_manifest_schema_unknown",
            reason="retry queue references an unsupported acquisition manifest schema",
            detail=f"schema={schema_version!r}; expected={JapanAcquisitionManifest.schema_version!r}",
        )
    manifest_raw = archive.get(manifest_locator)
    if manifest_raw is None:
        return _retry_queue_failure(
            rule_id="japan_retry_manifest_missing",
            reason="retry queue references a manifest that is not archived",
            detail=f"manifest_locator={manifest_locator}",
        )
    actual_manifest_digest = content_digest(manifest_raw)
    if manifest_digest != actual_manifest_digest:
        return _retry_queue_failure(
            rule_id="japan_retry_manifest_digest_mismatch",
            reason="retry queue manifest digest does not match archived manifest bytes",
            detail=(
                f"manifest_locator={manifest_locator}; "
                f"declared={manifest_digest}; actual={actual_manifest_digest}"
            ),
        )
    try:
        manifest_payload = json.loads(manifest_raw)
    except (json.JSONDecodeError, UnicodeDecodeError) as exc:
        return _retry_queue_failure(
            rule_id="japan_retry_manifest_json_invalid",
            reason="retry queue manifest is not valid UTF-8 JSON",
            detail=str(exc),
        )
    if not isinstance(manifest_payload, dict):
        return _retry_queue_failure(
            rule_id="japan_retry_manifest_shape_invalid",
            reason="retry queue manifest must be a JSON object",
            detail=type(manifest_payload).__name__,
        )
    if (
        manifest_payload.get("run_id") != run_id
        or manifest_payload.get("schema_version") != schema_version
    ):
        return _retry_queue_failure(
            rule_id="japan_retry_manifest_identity_mismatch",
            reason="archived manifest identity does not match the retry queue link",
            detail=f"manifest_locator={manifest_locator}",
        )
    return None


def _retry_queue_failure(*, rule_id: str, reason: str, detail: str) -> JPFetchFailure:
    return JPFetchFailure(
        phase="retry_queue",
        url="jp://acquisition/retry_queue.json",
        locator="jp://acquisition/retry_queue.json",
        rule_id=rule_id,
        reason=reason,
        detail=detail[:400],
        disposition="retry_blocked",
    )


def _json_bytes(value: object) -> bytes:
    return json.dumps(value, ensure_ascii=False, sort_keys=True, indent=2).encode(
        "utf-8"
    )


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Acquire the e-Gov Japan law catalog, histories, and XML checkpoints."
    )
    parser.add_argument(
        "--dest",
        type=Path,
        default=None,
        help=f"farchive destination (default: data/{JAPAN_FARCHIVE_NAME})",
    )
    parser.add_argument("--workers", type=int, default=8)
    parser.add_argument("--page-size", type=int, default=100)
    parser.add_argument(
        "--current-only",
        action="store_true",
        help="smoke mode: fetch only the newest revision per law",
    )
    parser.add_argument("--max-laws", type=int, default=None)
    parser.add_argument("--max-revisions", type=int, default=None)
    parser.add_argument("--strict", action="store_true")
    parser.add_argument(
        "--min-interval",
        type=float,
        default=0.05,
        help="minimum seconds between process-wide HTTP requests (default: 0.05)",
    )
    parser.add_argument("--progress-every", type=int, default=100)
    parser.add_argument(
        "--history-circuit-breaker",
        type=int,
        default=64,
        help="stop submitting new history requests after this many identical systemic failures",
    )
    parser.add_argument(
        "--retry-only",
        action="store_true",
        help="retry only source locators in the latest persisted retry queue",
    )
    return parser


def main(argv: list[str] | None = None) -> int:
    args = _build_parser().parse_args(argv)
    report = acquire_japan_corpus(
        JapanAcquisitionOptions(
            db_path=args.dest,
            page_size=args.page_size,
            workers=args.workers,
            current_only=args.current_only,
            max_laws=args.max_laws,
            max_revisions=args.max_revisions,
            strict=args.strict,
            min_interval_seconds=args.min_interval,
            progress_every=args.progress_every,
            history_circuit_breaker=args.history_circuit_breaker,
            retry_only=args.retry_only,
        )
    )
    print(json.dumps(report.as_dict(), ensure_ascii=False, indent=2))
    return 1 if report.failures else 0


if __name__ == "__main__":
    raise SystemExit(main())
