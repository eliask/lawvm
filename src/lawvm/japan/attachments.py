"""Revision-specific e-Gov attachment acquisition.

Attachments are legal source matter when they contain tables, forms, figures,
or classifications.  This lane keeps the response ZIP and every member in
their own source locators; it never folds an attachment into the XML source
tree or grants it replay authority by itself.
"""

from __future__ import annotations

import json
import io
import zipfile
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from pathlib import PurePosixPath
from typing import Protocol
from urllib.parse import quote, unquote, urlparse
from xml.etree import ElementTree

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
    revision_attachment_locator,
    revision_attachment_url,
    revision_xml_locator,
)
from lawvm.japan.sources import (
    JapanArchiveWriterLease,
    open_japan_farchive,
    resolve_japan_farchive_path,
)

class AttachmentArchiveWriter(Protocol):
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


class JapanAttachmentReferenceError(ValueError):
    """XML attachment references could not be parsed without guessing."""

    def __init__(self, *, reason: str, source_excerpt: str) -> None:
        self.reason = reason
        self.source_excerpt = source_excerpt[:400]
        super().__init__(
            "JAPAN_ATTACHMENT_REFERENCE_UNRESOLVED: "
            f"{reason}; source={self.source_excerpt!r}"
        )


@dataclass(frozen=True, slots=True)
class JapanAttachmentOptions:
    db_path: Path | None = None
    min_interval_seconds: float = 0.5
    max_revisions: int | None = None
    max_zip_bytes: int = 64 * 1024 * 1024
    max_members: int = 10_000
    max_total_uncompressed_bytes: int = 512 * 1024 * 1024
    max_member_bytes: int = 128 * 1024 * 1024
    progress_every: int = 25
    retry_only: bool = False

    def __post_init__(self) -> None:
        if self.min_interval_seconds < 0:
            raise ValueError("min_interval_seconds cannot be negative")
        if self.max_revisions is not None and self.max_revisions <= 0:
            raise ValueError("max_revisions must be positive when supplied")
        if self.max_zip_bytes <= 0:
            raise ValueError("max_zip_bytes must be positive")
        if self.max_members <= 0:
            raise ValueError("max_members must be positive")
        if self.max_total_uncompressed_bytes <= 0:
            raise ValueError("max_total_uncompressed_bytes must be positive")
        if self.max_member_bytes <= 0:
            raise ValueError("max_member_bytes must be positive")
        if self.progress_every <= 0:
            raise ValueError("progress_every must be positive")


@dataclass(slots=True)
class JapanAttachmentReport:
    destination: str
    candidates: int
    fetched: int = 0
    cached: int = 0
    stored_archives: int = 0
    stored_members: int = 0
    no_attachment: int = 0
    expected_members: int = 0
    reconciled_members: int = 0
    role_counts: dict[str, int] = field(default_factory=dict)
    expectation_unresolved: int = 0
    failure_count: int = 0
    phase_terminal_counts: dict[str, int] = field(default_factory=dict)
    failures: list[JPFetchFailure] = field(default_factory=list)
    started_at: str = ""
    ended_at: str | None = None
    run_id: str = ""

    def as_dict(self) -> dict[str, object]:
        return {
            "run_id": self.run_id,
            "destination": self.destination,
            "candidates": self.candidates,
            "fetched": self.fetched,
            "cached": self.cached,
            "stored_archives": self.stored_archives,
            "stored_members": self.stored_members,
            "no_attachment": self.no_attachment,
            "expected_members": self.expected_members,
            "reconciled_members": self.reconciled_members,
            "role_counts": self.role_counts,
            "expectation_unresolved": self.expectation_unresolved,
            "failure_count": self.failure_count,
            "phase_terminal_counts": dict(self.phase_terminal_counts),
            "failures": [failure.as_dict() for failure in self.failures[-100:]],
            "started_at": self.started_at,
            "ended_at": self.ended_at,
        }


def attachment_manifest_locator(revision_id: JPRevisionId) -> str:
    return f"{revision_attachment_locator(revision_id)}.manifest.json"


def attachment_member_locator(revision_id: JPRevisionId, member_name: str) -> str:
    return (
        f"jp://law/{revision_id.law_id}/revision/{revision_id.raw}/attachment/"
        f"{quote(member_name, safe='')}"
    )


def acquire_japan_attachments(
    options: JapanAttachmentOptions | None = None,
) -> JapanAttachmentReport:
    """Fetch attachment ZIPs for every archived e-Gov history revision."""
    if options is None:
        options = JapanAttachmentOptions()
    if options.db_path is None:
        destination, _rule = resolve_japan_farchive_path()
    else:
        destination = options.db_path
    with JapanArchiveWriterLease(destination):
        archive = open_japan_farchive(destination, readonly=False, allow_create=True)
        report = JapanAttachmentReport(
            run_id=datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S%fZ"),
            destination=str(destination),
            candidates=0,
            started_at=datetime.now(timezone.utc).isoformat(),
        )
        run_locator = f"jp://acquisition/attachment/run/{report.run_id}.json"
        try:
            revisions = _revision_candidates(archive, options.max_revisions)
            report.candidates = len(revisions)
            client = JapanApiClient(min_interval_seconds=options.min_interval_seconds)
            retry_locators = _retry_locators(archive) if options.retry_only else None
            if retry_locators is not None:
                revisions = [
                    revision
                    for revision in revisions
                    if revision_attachment_locator(revision) in retry_locators
                ]
                report.candidates = len(revisions)
            _store_report(archive, run_locator, report)
            for index, revision in enumerate(revisions, start=1):
                archive_locator = revision_attachment_locator(revision)
                url = revision_attachment_url(revision, base_url=client.base_url)
                try:
                    expectations = expected_attachment_members(
                        archive.get(revision_xml_locator(revision)),
                        raw_law_data=archive.get(law_data_locator(revision)),
                    )
                except JapanAttachmentReferenceError as exc:
                    report.expectation_unresolved += 1
                    _record_failure(
                        archive,
                        report,
                        JPFetchFailure(
                            phase="attachment",
                            url=url,
                            locator=archive_locator,
                            rule_id="japan_attachment_expectation_unresolved",
                            reason=exc.reason,
                            detail=exc.source_excerpt,
                        ),
                    )
                    expectations = ()
                report.expected_members += len(expectations)
                for expectation in expectations:
                    report.role_counts[expectation.role] = (
                        report.role_counts.get(expectation.role, 0) + 1
                    )
                if archive.get(archive_locator) is not None:
                    report.cached += 1
                    _record_phase_terminal(report, "cached")
                    report.reconciled_members += _reconciled_cached_members(
                        archive, revision, expectations
                    )
                    continue
                try:
                    response = client.fetch_revision_attachments_response(revision)
                except JapanNetworkError as exc:
                    _record_failure(
                        archive,
                        report,
                        JPFetchFailure(
                            phase="attachment",
                            url=url,
                            locator=archive_locator,
                            rule_id="japan_attachment_fetch_failed",
                            reason=str(exc),
                            detail=exc.body_preview or exc.detail,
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
                _store_response_envelope(archive, report.run_id, revision, response)
                if not response.is_success:
                    if _is_no_attachment_response(response):
                        report.no_attachment += 1
                        rule_id = "japan_attachment_not_available"
                        reason = (
                            "e-Gov explicitly reported that no attachment file exists "
                            "for this revision (code 404003)"
                        )
                        disposition = "publisher_not_found"
                    else:
                        rule_id = "japan_attachment_http_response"
                        reason = f"e-Gov returned HTTP {response.status_code}"
                        disposition = _attachment_http_disposition(response)
                    _record_failure(
                        archive,
                        report,
                        JPFetchFailure(
                            phase="attachment",
                            url=url,
                            locator=archive_locator,
                            rule_id=rule_id,
                            reason=reason,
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
                    )
                    if response.body:
                        archive.store(
                            f"{archive_locator}.error-body",
                            response.body,
                            storage_class="json",
                            metadata={
                                "kind": "japan_egov_attachment_error_body",
                                "run_id": report.run_id,
                                "status_code": response.status_code,
                            },
                        )
                    continue
                raw = response.body
                if not raw:
                    _record_failure(
                        archive,
                        report,
                        JPFetchFailure(
                            phase="attachment",
                            url=url,
                            locator=archive_locator,
                            rule_id="japan_attachment_empty_response",
                            reason="e-Gov returned an empty attachment response",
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
                    continue
                if len(raw) > options.max_zip_bytes:
                    _record_failure(
                        archive,
                        report,
                        JPFetchFailure(
                            phase="attachment",
                            url=url,
                            locator=archive_locator,
                            rule_id="japan_attachment_zip_oversized",
                            reason=(
                                f"response is {len(raw)} bytes, above the "
                                f"{options.max_zip_bytes}-byte safety limit"
                            ),
                            detail=raw[:400].decode("utf-8", errors="replace"),
                        ),
                    )
                    continue
                if not zipfile.is_zipfile(io.BytesIO(raw)):
                    report.no_attachment += 1
                    _record_failure(
                        archive,
                        report,
                        JPFetchFailure(
                            phase="attachment",
                            url=url,
                            locator=archive_locator,
                            rule_id="japan_attachment_not_available",
                            reason="e-Gov returned a non-ZIP response for this revision",
                            detail=raw[:400].decode("utf-8", errors="replace"),
                        ),
                    )
                    continue
                member_records: list[JapanAttachmentMember] = []
                archive.store(
                    archive_locator,
                    raw,
                    storage_class="zip",
                    metadata={
                        "kind": "japan_egov_revision_attachments",
                        "source_role": "egov_attachment_source",
                        "source_url": url,
                        "law_id": revision.law_id,
                        "law_revision_id": revision.raw,
                        "content_sha256": content_digest(raw),
                    },
                )
                try:
                    member_names = _store_members(
                        archive,
                        revision,
                        raw,
                        url,
                        max_members=options.max_members,
                        max_total_uncompressed_bytes=options.max_total_uncompressed_bytes,
                        max_member_bytes=options.max_member_bytes,
                        member_records=member_records,
                    )
                except (OSError, RuntimeError, zipfile.BadZipFile) as exc:
                    _record_failure(
                        archive,
                        report,
                        JPFetchFailure(
                            phase="attachment",
                            url=url,
                            locator=archive_locator,
                            rule_id="japan_attachment_zip_unresolved",
                            reason="attachment ZIP could not be expanded",
                            detail=str(exc),
                        ),
                    )
                    continue
                archive.store(
                    attachment_manifest_locator(revision),
                    _json_bytes(
                        {
                            "law_id": revision.law_id,
                            "law_revision_id": revision.raw,
                            "source_url": url,
                            "archive_locator": archive_locator,
                            "archive_sha256": content_digest(raw),
                            "member_names": member_names,
                            "members": [record.as_dict() for record in member_records],
                            "expected_members": [item.as_dict() for item in expectations],
                            "missing_expected_members": sorted(
                                item.name for item in expectations if item.name not in member_names
                            ),
                        }
                    ),
                    storage_class="json",
                    metadata={
                        "kind": "japan_egov_attachment_manifest",
                        "law_id": revision.law_id,
                        "law_revision_id": revision.raw,
                    },
                )
                report.fetched += 1
                report.stored_archives += 1
                report.stored_members += len(member_names)
                _record_phase_terminal(report, "fetched")
                report.reconciled_members += sum(
                    item.name in member_names for item in expectations
                )
                if index % options.progress_every == 0:
                    _store_report(archive, run_locator, report)
                    print(
                        f"  attachments candidates={report.candidates:,} "
                        f"processed={index:,} fetched={report.fetched:,} "
                        f"members={report.stored_members:,} failures={report.failure_count:,}",
                        flush=True,
                    )
            report.ended_at = datetime.now(timezone.utc).isoformat()
            _store_report(archive, run_locator, report)
            return report
        except BaseException as exc:
            # Coordinator/setup failures are not fetch results, but they still
            # must close the mutable run with one named, retry-auditable receipt.
            _record_unhandled_attachment_failure(archive, report, run_locator, exc)
            raise
        finally:
            archive.close()


def _revision_candidates(
    archive: AttachmentArchiveWriter, max_revisions: int | None
) -> list[JPRevisionId]:
    revisions: dict[str, JPRevisionId] = {}
    for locator in sorted(archive.locators("jp://law/%/history.json")):
        raw = archive.get(locator)
        if raw is None:
            continue
        try:
            history = parse_law_history(raw, endpoint=locator)
        except (JapanApiPayloadError, JapanRevisionIdError):
            continue
        for revision in history.revisions:
            revisions[revision.revision_id.raw] = revision.revision_id
    values = [revisions[key] for key in sorted(revisions)]
    return values[:max_revisions] if max_revisions is not None else values


def expected_attachment_members(
    raw_xml: bytes | None,
    *,
    raw_law_data: bytes | None = None,
) -> tuple[JPAttachmentExpectation, ...]:
    """Collect publisher-declared and XML-observed attachment members.

    The official ``law_data`` envelope is preferred when present because its
    ``attached_files`` list is the publisher's explicit membership declaration.
    XML attributes remain a compatibility observation for archives acquired
    before that lane was run.  Neither source lane infers that a PDF or image
    changes legal text.
    """

    if raw_law_data is not None:
        try:
            law_data = parse_law_data(raw_law_data, endpoint="jp://law_data")
        except (JapanApiPayloadError, JapanRevisionIdError) as exc:
            raise JapanAttachmentReferenceError(
                reason=f"law_data attachment declaration is unresolved: {exc}",
                source_excerpt=raw_law_data[:400].decode("utf-8", errors="replace"),
            ) from exc
        if law_data.attached_files_info_present:
            found: dict[str, JPAttachmentExpectation] = {}
            for item in law_data.attached_files:
                name = _canonical_member_name(item.src)
                if name is None:
                    raise JapanAttachmentReferenceError(
                        reason="law_data attached file has an unsafe or empty src",
                        source_excerpt=item.src,
                    )
                found.setdefault(
                    name,
                    JPAttachmentExpectation(
                        name=name,
                        role=_attachment_role_from_name(name),
                        source_tag="law_data.attached_files",
                    ),
                )
            return tuple(found[name] for name in sorted(found))

    if raw_xml is None:
        return ()
    try:
        root = ElementTree.fromstring(raw_xml)
    except ElementTree.ParseError as exc:
        raise JapanAttachmentReferenceError(
            reason=f"revision XML is not well-formed: {exc}",
            source_excerpt=raw_xml[:400].decode("utf-8", errors="replace"),
        ) from exc
    found: dict[str, JPAttachmentExpectation] = {}
    for node in root.iter():
        tag = node.tag.rsplit("}", 1)[-1].lower() if isinstance(node.tag, str) else ""
        role = _attachment_role(tag)
        for key, value in node.attrib.items():
            key_name = key.rsplit("}", 1)[-1].lower()
            if key_name not in {"src", "href", "file", "filename", "path"}:
                continue
            name = _attachment_name(value)
            if name is None:
                continue
            found.setdefault(name, JPAttachmentExpectation(name, role, tag))
    return tuple(found[name] for name in sorted(found))


def _attachment_name(value: str) -> str | None:
    candidate = _canonical_member_name(value)
    if candidate is None:
        return None
    name = candidate.rsplit("/", 1)[-1]
    suffix = Path(name).suffix.lower()
    if suffix not in {".pdf", ".jpg", ".jpeg", ".png", ".gif", ".tif", ".tiff"}:
        return None
    return candidate


def _canonical_member_name(value: str) -> str | None:
    parsed = urlparse(value.strip())
    candidate = unquote(parsed.path or parsed.netloc).replace("\\", "/")
    candidate = candidate.lstrip("/")
    while candidate.startswith("./"):
        candidate = candidate[2:]
    if not candidate or ".." in PurePosixPath(candidate).parts:
        return None
    return candidate


def _attachment_role_from_name(name: str) -> str:
    lowered = name.lower()
    if "table" in lowered:
        return "table"
    if "form" in lowered:
        return "form"
    if any(token in lowered for token in ("figure", "fig", "image", "img", "pict")):
        return "figure"
    if "annex" in lowered or "appendix" in lowered or "bessi" in lowered:
        return "annex"
    return "unresolved"


def _attachment_role(tag: str) -> str:
    if "table" in tag:
        return "table"
    if "form" in tag:
        return "form"
    if "figure" in tag or tag in {"fig", "image", "img"}:
        return "figure"
    if "annex" in tag or "appendix" in tag:
        return "annex"
    return "unresolved"


def _reconciled_cached_members(
    archive: AttachmentArchiveWriter,
    revision: JPRevisionId,
    expectations: tuple[JPAttachmentExpectation, ...],
) -> int:
    prefix = revision_attachment_locator(revision).removesuffix("/attachments.zip") + "/attachment/"
    names = {
        _canonical_member_name(unquote(locator.removeprefix(prefix)))
        for locator in archive.locators(prefix + "%")
        if locator.startswith(prefix)
    }
    return sum(item.name in names for item in expectations)


def _store_members(
    archive: AttachmentArchiveWriter,
    revision: JPRevisionId,
    raw: bytes,
    url: str,
    *,
    max_members: int = 10_000,
    max_total_uncompressed_bytes: int = 512 * 1024 * 1024,
    max_member_bytes: int = 128 * 1024 * 1024,
    member_records: list["JapanAttachmentMember"] | None = None,
) -> list[str]:
    names: list[str] = []
    with zipfile.ZipFile(io.BytesIO(raw)) as zf:
        entries = _validate_zip_members(
            zf,
            max_members=max_members,
            max_total_uncompressed_bytes=max_total_uncompressed_bytes,
            max_member_bytes=max_member_bytes,
        )
        for order, info in enumerate(entries):
            member = zf.read(info)
            locator = attachment_member_locator(revision, info.filename)
            digest = content_digest(member)
            record = JapanAttachmentMember(
                order=order,
                name=info.filename,
                size=len(member),
                media_type=_media_type(info.filename),
                sha256=digest,
            )
            if member_records is not None:
                member_records.append(record)
            archive.store(
                locator,
                member,
                storage_class=_storage_class(info.filename),
                metadata={
                    "kind": "japan_egov_attachment_member",
                    "source_role": "egov_attachment_source",
                    "source_url": url,
                    "law_id": revision.law_id,
                    "law_revision_id": revision.raw,
                    "member_name": info.filename,
                    "content_sha256": digest,
                    "member_order": order,
                    "member_size": len(member),
                    "media_type": record.media_type,
                },
            )
            names.append(info.filename)
    return names


@dataclass(frozen=True, slots=True)
class JapanAttachmentMember:
    """Safe, ordered manifest record for one decomposed ZIP member."""

    order: int
    name: str
    size: int
    media_type: str
    sha256: str

    def as_dict(self) -> dict[str, object]:
        return {
            "order": self.order,
            "name": self.name,
            "size": self.size,
            "media_type": self.media_type,
            "sha256": self.sha256,
        }


@dataclass(frozen=True, slots=True)
class JPAttachmentExpectation:
    """Observed XML references to attachment members, never replay authority."""

    name: str
    role: str
    source_tag: str

    def as_dict(self) -> dict[str, str]:
        return {"name": self.name, "role": self.role, "source_tag": self.source_tag}


def _validate_zip_members(
    archive: zipfile.ZipFile,
    *,
    max_members: int,
    max_total_uncompressed_bytes: int,
    max_member_bytes: int,
) -> tuple[zipfile.ZipInfo, ...]:
    entries = tuple(info for info in archive.infolist() if not info.is_dir())
    if len(entries) > max_members:
        raise RuntimeError(
            "japan_attachment_zip_member_count_limit: "
            f"{len(entries)} members exceeds {max_members}"
        )
    total = 0
    seen: set[str] = set()
    for info in entries:
        name = info.filename
        normalized = name.replace("\\", "/")
        parts = PurePosixPath(normalized).parts
        if normalized.startswith("/") or ".." in parts:
            raise RuntimeError(
                "japan_attachment_zip_path_traversal: "
                f"unsafe member path {name!r}"
            )
        if name in seen:
            raise RuntimeError(
                "japan_attachment_zip_duplicate_member: " f"duplicate {name!r}"
            )
        seen.add(name)
        if info.file_size > max_member_bytes:
            raise RuntimeError(
                "japan_attachment_zip_member_size_limit: "
                f"{name!r} is {info.file_size} bytes, above {max_member_bytes}"
            )
        total += info.file_size
        if total > max_total_uncompressed_bytes:
            raise RuntimeError(
                "japan_attachment_zip_total_size_limit: "
                f"{total} bytes exceeds {max_total_uncompressed_bytes}"
            )
    return entries


def _storage_class(member_name: str) -> str:
    suffix = Path(member_name).suffix.lower()
    if suffix in {".jpg", ".jpeg"}:
        return "image"
    if suffix == ".pdf":
        return "pdf"
    return "binary"


def _media_type(member_name: str) -> str:
    suffix = Path(member_name).suffix.lower()
    if suffix == ".pdf":
        return "application/pdf"
    if suffix in {".jpg", ".jpeg"}:
        return "image/jpeg"
    if suffix == ".png":
        return "image/png"
    return "application/octet-stream"


def _is_no_attachment_error(exc: JapanNetworkError) -> bool:
    if exc.status_code != 400:
        return False
    preview = exc.body_preview or exc.detail
    return _is_no_attachment_payload(preview)


def _is_no_attachment_response(response: JapanHttpResponse) -> bool:
    if response.status_code != 400:
        return False
    return _is_no_attachment_payload(response.body_preview)


def _is_no_attachment_payload(preview: str) -> bool:
    try:
        payload = json.loads(preview)
    except json.JSONDecodeError:
        return '"404003"' in preview
    return isinstance(payload, dict) and payload.get("code") == "404003"


def _attachment_http_disposition(response: JapanHttpResponse) -> str:
    if response.status_code in {408, 425, 429} or response.status_code >= 500:
        return "transport_retryable"
    if response.status_code in {400, 404}:
        return "terminal_publisher_response"
    return "publisher_response_unresolved"


def _store_response_envelope(
    archive: AttachmentArchiveWriter,
    run_id: str,
    revision: JPRevisionId,
    response: JapanHttpResponse,
) -> None:
    """Persist bounded attachment HTTP facts next to the immutable ZIP/member lane."""

    archive.store(
        "jp://acquisition/attachment/run/"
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
            "phase": "attachment",
            "run_id": run_id,
            "law_id": revision.law_id,
            "law_revision_id": revision.raw,
            "status_code": response.status_code,
            "content_type": response.content_type,
            "body_sha256": response.body_digest,
            "incident_id": response.incident_id,
        },
    )


def _record_phase_terminal(report: JapanAttachmentReport, disposition: str) -> None:
    report.phase_terminal_counts[disposition] = (
        report.phase_terminal_counts.get(disposition, 0) + 1
    )


def _record_failure(
    archive: AttachmentArchiveWriter,
    report: JapanAttachmentReport,
    failure: JPFetchFailure,
) -> None:
    report.failure_count += 1
    report.failures.append(failure)
    _record_phase_terminal(report, failure.disposition)
    archive.store(
        f"jp://acquisition/japan-attachments/failure/{report.failure_count:08d}.json",
        _json_bytes(failure.as_dict()),
        storage_class="json",
        metadata={
            "kind": "japan_attachment_failure",
            "rule_id": failure.rule_id,
            "phase": failure.phase,
        },
    )
    if report.run_id:
        archive.store(
            f"jp://acquisition/attachment/run/{report.run_id}/failure/"
            f"{report.failure_count:08d}.json",
            _json_bytes(failure.as_dict()),
            storage_class="json",
            metadata={
                "kind": "japan_attachment_failure",
                "run_id": report.run_id,
                "rule_id": failure.rule_id,
                "phase": failure.phase,
            },
        )


def _record_unhandled_attachment_failure(
    archive: AttachmentArchiveWriter,
    report: JapanAttachmentReport,
    run_locator: str,
    exc: BaseException,
) -> None:
    """Persist a terminal receipt for an exception outside fetch boundaries."""

    _record_failure(
        archive,
        report,
        JPFetchFailure(
            phase="attachment",
            url="internal://lawvm/japan/attachments",
            locator=run_locator,
            rule_id="japan_attachment_unhandled_exception",
            reason=(
                "the attachment coordinator raised outside a typed "
                "fetch/ZIP result"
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
    archive: AttachmentArchiveWriter,
    run_locator: str,
    report: JapanAttachmentReport,
) -> None:
    """Persist attachment run accounting and a retry-only projection."""

    archive.store(
        run_locator,
        _json_bytes(report.as_dict()),
        storage_class="json",
        metadata={
            "kind": "japan_attachment_acquisition_run",
            "run_id": report.run_id,
        },
    )
    retry_items = [
        item.as_dict()
        for item in report.failures
        if item.disposition in {"transport_retryable", "systemic_pending"}
    ]
    payload = {
        "run_id": report.run_id,
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "count": len(retry_items),
        "items": retry_items,
    }
    archive.store(
        f"jp://acquisition/attachment/run/{report.run_id}/retry_queue.json",
        _json_bytes(payload),
        storage_class="json",
        metadata={
            "kind": "japan_attachment_retry_queue",
            "run_id": report.run_id,
        },
    )
    archive.store(
        "jp://acquisition/attachment/retry_queue.json",
        _json_bytes(payload),
        storage_class="json",
        metadata={
            "kind": "japan_attachment_latest_retry_queue",
            "run_id": report.run_id,
        },
    )
    archive.store(
        "jp://acquisition/japan-attachments-latest.json",
        _json_bytes(report.as_dict()),
        storage_class="json",
        metadata={
            "kind": "japan_attachment_acquisition_summary",
            "run_id": report.run_id,
        },
    )


def _retry_locators(archive: AttachmentArchiveWriter) -> set[str]:
    raw = archive.get("jp://acquisition/attachment/retry_queue.json")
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
