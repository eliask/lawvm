"""Typed acquisition of e-Gov ``law_data`` attachment metadata.

The law-data endpoint is a source lane separate from the revision XML and ZIP
delivery lanes.  This module archives the complete response bytes and exposes
only the typed attachment declarations needed by the reconciliation stage;
neither the declarations nor a successful HTTP response authorize replay.
"""

from __future__ import annotations

import json
import sys
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Protocol

from lawvm.japan.egov_api import JapanApiClient, JapanHttpResponse
from lawvm.japan.models import (
    JPFetchFailure,
    JPRevisionId,
    JapanApiPayloadError,
    JapanNetworkError,
    JapanRevisionIdError,
    content_digest,
    law_data_locator,
    parse_law_data,
    parse_law_history,
)
from lawvm.japan.sources import (
    JapanArchiveWriterLease,
    open_japan_farchive,
    resolve_japan_farchive_path,
)


class _LawDataArchive(Protocol):
    def get(self, locator: str) -> bytes | None: ...

    def close(self) -> None: ...

    def store(
        self,
        locator: str,
        data: bytes,
        *,
        storage_class: str | None = None,
        metadata: dict[str, object] | None = None,
    ) -> str: ...

    def locators(self, pattern: str = "%") -> list[str]: ...


class _LawDataClient(Protocol):
    base_url: str

    def fetch_law_data_response(self, identifier: str) -> JapanHttpResponse: ...


@dataclass(frozen=True, slots=True)
class JapanLawDataOptions:
    db_path: Path | None = None
    min_interval_seconds: float = 0.5
    max_revisions: int | None = None
    progress_every: int = 100
    strict: bool = False
    retry_only: bool = False

    def __post_init__(self) -> None:
        if self.min_interval_seconds < 0:
            raise ValueError("min_interval_seconds cannot be negative")
        if self.max_revisions is not None and self.max_revisions <= 0:
            raise ValueError("max_revisions must be positive when supplied")
        if self.progress_every <= 0:
            raise ValueError("progress_every must be positive")


@dataclass(slots=True)
class JapanLawDataReport:
    run_id: str
    destination: str
    candidates: int
    started_at: str
    fetched: int = 0
    cached: int = 0
    attached_files: int = 0
    no_attachments: int = 0
    failures: list[JPFetchFailure] = field(default_factory=list)
    failure_disposition_counts: dict[str, int] = field(default_factory=dict)
    ended_at: str | None = None

    def as_dict(self) -> dict[str, object]:
        return {
            "run_id": self.run_id,
            "destination": self.destination,
            "candidates": self.candidates,
            "fetched": self.fetched,
            "cached": self.cached,
            "attached_files": self.attached_files,
            "no_attachments": self.no_attachments,
            "failure_count": len(self.failures),
            "failure_disposition_counts": dict(self.failure_disposition_counts),
            "failures": [item.as_dict() for item in self.failures[-100:]],
            "started_at": self.started_at,
            "ended_at": self.ended_at,
        }


def acquire_japan_law_data(
    options: JapanLawDataOptions | None = None,
) -> JapanLawDataReport:
    """Archive law-data envelopes while holding the single-writer lease."""

    if options is None:
        options = JapanLawDataOptions()
    destination = options.db_path
    if destination is None:
        destination, _rule = resolve_japan_farchive_path()
    with JapanArchiveWriterLease(destination):
        return _acquire_japan_law_data_locked(options, destination)


def _acquire_japan_law_data_locked(
    options: JapanLawDataOptions, destination: Path
) -> JapanLawDataReport:
    """Archive law-data envelopes for the revisions known to the farchive."""

    run_id = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S%fZ")
    report = JapanLawDataReport(
        run_id=run_id,
        destination=str(destination),
        candidates=0,
        started_at=datetime.now(timezone.utc).isoformat(),
    )
    run_locator = f"jp://acquisition/law-data/run/{run_id}.json"
    archive = open_japan_farchive(destination, readonly=False, allow_create=True)
    try:
        revisions = _revision_candidates(
            destination, options.max_revisions, archive=archive
        )
        report.candidates = len(revisions)
        client = JapanApiClient(min_interval_seconds=options.min_interval_seconds)
        retry_locators = (
            _retry_locators(archive) if options.retry_only else None
        )
        if retry_locators is not None:
            revisions = [
                revision
                for revision in revisions
                if law_data_locator(revision) in retry_locators
            ]
            report.candidates = len(revisions)
        _store_report(archive, run_locator, report)
        for index, revision in enumerate(revisions, start=1):
            locator = law_data_locator(revision)
            raw_cached = archive.get(locator)
            if raw_cached is not None:
                try:
                    parsed = parse_law_data(raw_cached, endpoint=locator)
                except (JapanApiPayloadError, JapanRevisionIdError) as exc:
                    _record_failure(
                        archive,
                        report,
                        run_locator,
                        _payload_failure(revision, client, exc),
                    )
                else:
                    report.cached += 1
                    report.attached_files += len(parsed.attached_files)
                    report.no_attachments += int(
                        parsed.attached_files_info_present
                        and not parsed.attached_files
                    )
                continue
            try:
                response = client.fetch_law_data_response(revision.raw)
            except JapanNetworkError as exc:
                _record_failure(
                    archive,
                    report,
                    run_locator,
                    JPFetchFailure(
                        phase="law_data",
                        url=exc.url,
                        locator=locator,
                        rule_id="japan_law_data_transport_failed",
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
                continue
            _store_response_envelope(
                archive,
                run_id=run_id,
                revision=revision,
                response=response,
            )
            if not response.is_success:
                if response.body:
                    archive.store(
                        f"{locator}.error-body",
                        response.body,
                        storage_class="json",
                        metadata={
                            "kind": "japan_egov_law_data_error_body",
                            "run_id": run_id,
                            "status_code": response.status_code,
                        },
                    )
                _record_failure(
                    archive,
                    report,
                    run_locator,
                    JPFetchFailure(
                        phase="law_data",
                        url=response.url,
                        locator=locator,
                        rule_id="japan_law_data_http_response",
                        reason=f"e-Gov returned HTTP {response.status_code}",
                        detail=response.body_preview,
                        status_code=response.status_code,
                        content_type=response.content_type,
                        body_digest=response.body_digest,
                        body_preview=response.body_preview,
                        disposition=_http_disposition(response.status_code),
                        headers=response.headers,
                        delay_seconds=response.delay_seconds,
                        incident_id=response.incident_id,
                    ),
                )
                continue
            try:
                parsed = parse_law_data(response.body, endpoint=response.url)
            except (JapanApiPayloadError, JapanRevisionIdError) as exc:
                _record_failure(
                    archive,
                    report,
                    run_locator,
                    _payload_failure(revision, client, exc, response=response),
                )
                continue
            if parsed.revision.revision_id != revision:
                _record_failure(
                    archive,
                    report,
                    run_locator,
                    JPFetchFailure(
                        phase="law_data",
                        url=response.url,
                        locator=locator,
                        rule_id="japan_law_data_identity_mismatch",
                        reason="law_data response revision does not match request",
                        detail=parsed.revision.revision_id.raw,
                        status_code=response.status_code,
                        content_type=response.content_type,
                        body_digest=response.body_digest,
                        body_preview=response.body_preview,
                        disposition="identity_mismatch",
                        headers=response.headers,
                        delay_seconds=response.delay_seconds,
                        incident_id=response.incident_id,
                    ),
                )
                continue
            archive.store(
                locator,
                response.body,
                storage_class="json",
                metadata={
                    "kind": "japan_egov_law_data",
                    "source_role": "egov_law_data",
                    "source_url": response.url,
                    "law_id": revision.law_id,
                    "law_revision_id": revision.raw,
                    "content_sha256": content_digest(response.body),
                    "attached_file_count": len(parsed.attached_files),
                    "attached_files_info_present": parsed.attached_files_info_present,
                },
            )
            archive.store(
                f"{locator}.attachments.json",
                _json_bytes(
                    {
                        "law_id": revision.law_id,
                        "law_revision_id": revision.raw,
                        "source_locator": locator,
                        "source_sha256": content_digest(response.body),
                        "attached_files_info_present": parsed.attached_files_info_present,
                        "attached_files": [item.as_dict() for item in parsed.attached_files],
                    }
                ),
                storage_class="json",
                metadata={
                    "kind": "japan_egov_attachment_expectation_index",
                    "law_id": revision.law_id,
                    "law_revision_id": revision.raw,
                },
            )
            report.fetched += 1
            report.attached_files += len(parsed.attached_files)
            report.no_attachments += int(
                parsed.attached_files_info_present and not parsed.attached_files
            )
            if index % options.progress_every == 0:
                _store_report(archive, run_locator, report)
                print(
                    f"  law_data processed={index:,} fetched={report.fetched:,} "
                    f"cached={report.cached:,} files={report.attached_files:,} "
                    f"failures={len(report.failures):,}",
                    file=sys.stderr,
                    flush=True,
                )
        report.ended_at = datetime.now(timezone.utc).isoformat()
        _store_report(archive, run_locator, report)
        archive.store(
            "jp://acquisition/law-data/latest.json",
            _json_bytes(report.as_dict()),
            storage_class="json",
            metadata={"kind": "japan_law_data_acquisition_summary", "run_id": run_id},
        )
    except BaseException as exc:
        # Keep coordinator/setup interruptions visible as a terminal source
        # residual; callers still receive the original exception unchanged.
        _record_unhandled_law_data_failure(archive, report, run_locator, exc)
        raise
    finally:
        archive.close()
    if report.failures and options.strict:
        raise RuntimeError(
            f"JAPAN_LAW_DATA_STRICT_FAILURE: {len(report.failures)} residuals"
        )
    return report


def _revision_candidates(
    destination: Path,
    max_revisions: int | None,
    *,
    archive: _LawDataArchive | None = None,
) -> list[JPRevisionId]:
    owned_archive = archive is None
    if archive is None:
        archive = open_japan_farchive(destination, readonly=True)
    try:
        revisions: dict[str, JPRevisionId] = {}
        for locator in sorted(archive.locators("jp://law/%/history.json")):
            raw = archive.get(locator)
            if raw is None:
                continue
            try:
                history = parse_law_history(raw, endpoint=locator)
            except (JapanApiPayloadError, JapanRevisionIdError):
                continue
            for record in history.revisions:
                revisions[record.revision_id.raw] = record.revision_id
        values = [revisions[key] for key in sorted(revisions)]
        return values[:max_revisions] if max_revisions is not None else values
    finally:
        if owned_archive:
            archive.close()


def _payload_failure(
    revision: JPRevisionId,
    client: _LawDataClient,
    exc: Exception,
    *,
    response: JapanHttpResponse | None = None,
) -> JPFetchFailure:
    return JPFetchFailure(
        phase="law_data",
        url=f"{client.base_url.rstrip('/')}/law_data/{revision.raw}",
        locator=law_data_locator(revision),
        rule_id="japan_law_data_payload_unresolved",
        reason=str(exc),
        detail=(
            exc.payload_excerpt if isinstance(exc, JapanApiPayloadError) else str(exc)
        ),
        status_code=response.status_code if response is not None else None,
        content_type=response.content_type if response is not None else "",
        body_digest=response.body_digest if response is not None else "",
        body_preview=response.body_preview if response is not None else "",
        disposition="malformed_response",
        headers=response.headers if response is not None else (),
        delay_seconds=response.delay_seconds if response is not None else None,
        incident_id=response.incident_id if response is not None else "",
    )


def _store_response_envelope(
    archive: _LawDataArchive,
    *,
    run_id: str,
    revision: JPRevisionId,
    response: JapanHttpResponse,
) -> None:
    """Persist bounded HTTP facts separately from the law-data body."""

    archive.store(
        "jp://acquisition/law-data/run/"
        f"{run_id}/response/{revision.raw}.response.json",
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
            "phase": "law_data",
            "run_id": run_id,
            "law_id": revision.law_id,
            "law_revision_id": revision.raw,
            "status_code": response.status_code,
            "content_type": response.content_type,
            "body_sha256": response.body_digest,
            "incident_id": response.incident_id,
        },
    )


def _http_disposition(status_code: int) -> str:
    if status_code in {408, 425, 429} or status_code >= 500:
        return "transport_retryable"
    if status_code in {400, 404}:
        return "publisher_not_found"
    return "terminal_publisher_response"


def _record_failure(
    archive: _LawDataArchive,
    report: JapanLawDataReport,
    run_locator: str,
    failure: JPFetchFailure,
) -> None:
    report.failures.append(failure)
    report.failure_disposition_counts[failure.disposition] = (
        report.failure_disposition_counts.get(failure.disposition, 0) + 1
    )
    sequence = len(report.failures)
    archive.store(
        f"jp://acquisition/law-data/run/{report.run_id}/failure/{sequence:08d}.json",
        _json_bytes(failure.as_dict()),
        storage_class="json",
        metadata={"kind": "japan_law_data_failure", "run_id": report.run_id},
    )
    _store_report(archive, run_locator, report)


def _record_unhandled_law_data_failure(
    archive: _LawDataArchive,
    report: JapanLawDataReport,
    run_locator: str,
    exc: BaseException,
) -> None:
    """Persist a terminal receipt for a coordinator-level exception."""

    _record_failure(
        archive,
        report,
        run_locator,
        JPFetchFailure(
            phase="law_data",
            url="internal://lawvm/japan/law-data",
            locator=run_locator,
            rule_id="japan_law_data_unhandled_exception",
            reason=(
                "the law-data coordinator raised outside a typed "
                "fetch/payload result"
            ),
            detail=_exception_detail(exc),
            disposition="terminal",
        ),
    )
    report.ended_at = datetime.now(timezone.utc).isoformat()
    _store_report(archive, run_locator, report)


def _exception_detail(exc: BaseException) -> str:
    detail = str(exc).strip() or "(exception had no message)"
    return f"exception_type={type(exc).__name__}; message={detail[:360]}"[:400]


def _store_report(
    archive: _LawDataArchive, locator: str, report: JapanLawDataReport
) -> None:
    archive.store(
        locator,
        _json_bytes(report.as_dict()),
        storage_class="json",
        metadata={"kind": "japan_law_data_acquisition_run", "run_id": report.run_id},
    )
    retry_items = [
        item.as_dict()
        for item in report.failures
        if item.disposition == "transport_retryable"
    ]
    archive.store(
        f"jp://acquisition/law-data/run/{report.run_id}/retry_queue.json",
        _json_bytes(
            {
                "run_id": report.run_id,
                "generated_at": datetime.now(timezone.utc).isoformat(),
                "count": len(retry_items),
                "items": retry_items,
            }
        ),
        storage_class="json",
        metadata={"kind": "japan_law_data_retry_queue", "run_id": report.run_id},
    )
    archive.store(
        "jp://acquisition/law-data/retry_queue.json",
        _json_bytes(
            {
                "run_id": report.run_id,
                "generated_at": datetime.now(timezone.utc).isoformat(),
                "count": len(retry_items),
                "items": retry_items,
            }
        ),
        storage_class="json",
        metadata={"kind": "japan_law_data_latest_retry_queue", "run_id": report.run_id},
    )


def _retry_locators(archive: _LawDataArchive) -> set[str]:
    """Read only explicitly retryable law-data source locators."""

    raw = archive.get("jp://acquisition/law-data/retry_queue.json")
    if raw is None:
        return set()
    try:
        payload = json.loads(raw)
    except json.JSONDecodeError:
        return set()
    if not isinstance(payload, dict):
        return set()
    items = payload.get("items")
    if not isinstance(items, list):
        return set()
    result: set[str] = set()
    for item in items:
        if not isinstance(item, dict):
            continue
        locator = item.get("locator")
        if isinstance(locator, str) and locator:
            result.add(locator)
    return result


def _json_bytes(value: object) -> bytes:
    return json.dumps(value, ensure_ascii=False, sort_keys=True, indent=2).encode(
        "utf-8"
    )


__all__ = [
    "JapanLawDataOptions",
    "JapanLawDataReport",
    "acquire_japan_law_data",
]
