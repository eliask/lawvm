"""Official e-Gov XML bulk acquisition for the Japan frontend.

The bulk endpoint is the preferred observed-state lane for a full refresh.  A
ZIP is downloaded to disk and expanded one member at a time so a large corpus
does not become one giant Python ``bytes`` object.  Each member and every
unreadable/oversized member receives an archive record; the bulk ZIP itself is
represented by a content-addressed manifest rather than being treated as
replay authority.
"""

from __future__ import annotations

import hashlib
import json
import subprocess
import zipfile
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Protocol
from urllib.parse import quote

from lawvm.japan.models import (
    EGOV_BULK_XML_URL,
    JPFetchFailure,
    JPRevisionId,
    JapanNetworkError,
    JapanRevisionIdError,
    content_digest,
    revision_xml_locator,
)
from lawvm.japan.sources import (
    open_japan_farchive_writer,
    resolve_japan_farchive_path,
)

class BulkArchiveWriter(Protocol):
    def get(self, locator: str) -> bytes | None: ...

    def store(
        self,
        locator: str,
        data: bytes,
        *,
        storage_class: str | None = None,
        metadata: dict[str, object] | None = None,
    ) -> str: ...


@dataclass(frozen=True, slots=True)
class JapanBulkOptions:
    """Operator controls for the disk-backed e-Gov bulk lane."""

    db_path: Path | None = None
    zip_path: Path = Path(".tmp/japan_all_xml.zip")
    url: str = EGOV_BULK_XML_URL
    download: bool = True
    timeout_seconds: int = 7_200
    retries: int = 8
    max_member_bytes: int = 64 * 1024 * 1024
    max_members: int | None = None
    progress_every: int = 250

    def __post_init__(self) -> None:
        if self.timeout_seconds <= 0:
            raise ValueError("timeout_seconds must be positive")
        if self.retries < 0:
            raise ValueError("retries cannot be negative")
        if self.max_member_bytes <= 0:
            raise ValueError("max_member_bytes must be positive")
        if self.max_members is not None and self.max_members <= 0:
            raise ValueError("max_members must be positive when supplied")
        if self.progress_every <= 0:
            raise ValueError("progress_every must be positive")


@dataclass(slots=True)
class JapanBulkReport:
    """Total accounting for one bulk ZIP manifestation."""

    archive_path: str
    source_url: str
    zip_sha256: str
    zip_size_bytes: int
    member_count: int = 0
    xml_member_count: int = 0
    stored_member_count: int = 0
    ignored_member_count: int = 0
    canonical_linked_count: int = 0
    canonical_cached_count: int = 0
    canonical_conflict_count: int = 0
    failure_count: int = 0
    failures: list[JPFetchFailure] = field(default_factory=list)
    started_at: str = ""
    ended_at: str | None = None

    def as_dict(self) -> dict[str, object]:
        return {
            "archive_path": self.archive_path,
            "source_url": self.source_url,
            "zip_sha256": self.zip_sha256,
            "zip_size_bytes": self.zip_size_bytes,
            "member_count": self.member_count,
            "xml_member_count": self.xml_member_count,
            "stored_member_count": self.stored_member_count,
            "ignored_member_count": self.ignored_member_count,
            "canonical_linked_count": self.canonical_linked_count,
            "canonical_cached_count": self.canonical_cached_count,
            "canonical_conflict_count": self.canonical_conflict_count,
            "failure_count": self.failure_count,
            "failures": [failure.as_dict() for failure in self.failures[-100:]],
            "started_at": self.started_at,
            "ended_at": self.ended_at,
        }


def bulk_manifest_locator(zip_sha256: str) -> str:
    return f"jp://source/egov/bulk/{zip_sha256}/manifest.json"


def bulk_latest_manifest_locator() -> str:
    return "jp://source/egov/bulk/latest.json"


def bulk_member_locator(zip_sha256: str, member_name: str) -> str:
    encoded_name = quote(member_name, safe="")
    return f"jp://source/egov/bulk/{zip_sha256}/member/{encoded_name}"


def bulk_failure_locator(zip_sha256: str, sequence: int) -> str:
    return f"jp://source/egov/bulk/{zip_sha256}/failure/{sequence:08d}.json"


def download_japan_bulk_xml(
    destination: Path, *, url: str = EGOV_BULK_XML_URL, timeout_seconds: int = 7_200,
    retries: int = 8,
) -> Path:
    """Download the official ZIP with a resumable ``.part`` file."""
    if timeout_seconds <= 0:
        raise ValueError("timeout_seconds must be positive")
    if retries < 0:
        raise ValueError("retries cannot be negative")
    destination.parent.mkdir(parents=True, exist_ok=True)
    if destination.exists() and destination.stat().st_size > 0:
        return destination
    partial = destination.with_name(destination.name + ".part")
    command = [
        "curl",
        "--fail-with-body",
        "--silent",
        "--show-error",
        "--location",
        "--continue-at",
        "-",
        "--retry",
        str(retries),
        "--retry-delay",
        "10",
        "--max-time",
        str(timeout_seconds),
        "--user-agent",
        "LawVM-Japan/0.2 (+https://laws.e-gov.go.jp/)",
        "--output",
        str(partial),
        url,
    ]
    try:
        result = subprocess.run(
            command,
            check=False,
            capture_output=True,
            timeout=timeout_seconds + 30,
        )
    except subprocess.TimeoutExpired as exc:
        raise JapanNetworkError(
            url=url,
            reason="bulk curl process exceeded the acquisition timeout",
            detail=str(exc),
        ) from exc
    except OSError as exc:
        raise JapanNetworkError(
            url=url,
            reason="bulk curl could not be started",
            detail=str(exc),
        ) from exc
    if result.returncode != 0:
        detail = result.stderr.decode("utf-8", errors="replace")
        raise JapanNetworkError(
            url=url,
            reason=f"bulk curl exited with status {result.returncode}",
            detail=detail,
        )
    if not partial.exists() or partial.stat().st_size == 0:
        raise JapanNetworkError(
            url=url,
            reason="bulk curl completed without a non-empty ZIP",
        )
    partial.replace(destination)
    return destination


def ingest_japan_bulk_xml(
    archive: BulkArchiveWriter,
    zip_path: Path,
    *,
    source_url: str = EGOV_BULK_XML_URL,
    max_member_bytes: int = 64 * 1024 * 1024,
    max_members: int | None = None,
    progress_every: int = 250,
) -> JapanBulkReport:
    """Store every XML member and a manifest, preserving non-law residuals."""
    if not zip_path.exists():
        raise FileNotFoundError(f"JAPAN_BULK_MISSING: {zip_path}")
    if max_member_bytes <= 0:
        raise ValueError("max_member_bytes must be positive")
    if max_members is not None and max_members <= 0:
        raise ValueError("max_members must be positive when supplied")
    started_at = datetime.now(timezone.utc).isoformat()
    zip_sha256, zip_size = _file_digest(zip_path)
    report = JapanBulkReport(
        archive_path=str(zip_path),
        source_url=source_url,
        zip_sha256=zip_sha256,
        zip_size_bytes=zip_size,
        started_at=started_at,
    )
    progress_locator = bulk_manifest_locator(zip_sha256)
    archive.store(
        progress_locator,
        _json_bytes(report.as_dict()),
        storage_class="json",
        metadata={
            "kind": "japan_egov_bulk_progress",
            "source_role": "egov_observed_checkpoint_bulk_manifest",
            "source_url": source_url,
            "bulk_sha256": zip_sha256,
        },
    )
    try:
        zf = zipfile.ZipFile(zip_path)
    except (OSError, zipfile.BadZipFile) as exc:
        _bulk_failure(
            archive,
            report,
            JPFetchFailure(
                phase="bulk_xml",
                url=source_url,
                locator=progress_locator,
                rule_id="japan_bulk_zip_unreadable",
                reason="bulk ZIP could not be opened",
                detail=str(exc)[:400],
            ),
        )
        report.ended_at = datetime.now(timezone.utc).isoformat()
        archive.store(
            progress_locator,
            _json_bytes(report.as_dict()),
            storage_class="json",
            metadata={
                "kind": "japan_egov_bulk_manifest",
                "source_url": source_url,
                "bulk_sha256": zip_sha256,
            },
        )
        raise ValueError(
            f"JAPAN_BULK_ZIP_UNRESOLVED: cannot open {zip_path}: {exc}"
        ) from exc
    try:
        for info in zf.infolist():
            report.member_count += 1
            if max_members is not None and report.xml_member_count >= max_members:
                report.ignored_member_count += 1
                continue
            if info.is_dir() or not info.filename.lower().endswith(".xml"):
                report.ignored_member_count += 1
                continue
            report.xml_member_count += 1
            member_locator = bulk_member_locator(zip_sha256, info.filename)
            if info.file_size > max_member_bytes:
                _bulk_failure(
                    archive,
                    report,
                    JPFetchFailure(
                        phase="bulk_xml",
                        url=source_url,
                        locator=member_locator,
                        rule_id="japan_bulk_member_oversized",
                        reason=(
                            f"member advertises {info.file_size} bytes, above the "
                            f"{max_member_bytes}-byte safety limit"
                        ),
                        detail=info.filename[:400],
                    ),
                )
                continue
            try:
                with zf.open(info, "r") as member:
                    raw = member.read(max_member_bytes + 1)
            except (OSError, RuntimeError, zipfile.BadZipFile) as exc:
                _bulk_failure(
                    archive,
                    report,
                    JPFetchFailure(
                        phase="bulk_xml",
                        url=source_url,
                        locator=member_locator,
                        rule_id="japan_bulk_member_read_failed",
                        reason="ZIP member could not be read",
                        detail=f"{info.filename}: {exc}",
                    ),
                )
                continue
            if len(raw) > max_member_bytes:
                _bulk_failure(
                    archive,
                    report,
                    JPFetchFailure(
                        phase="bulk_xml",
                        url=source_url,
                        locator=member_locator,
                        rule_id="japan_bulk_member_oversized",
                        reason="ZIP member exceeded the safety limit while reading",
                        detail=info.filename[:400],
                    ),
                )
                continue
            revision = _revision_from_member_name(info.filename)
            metadata: dict[str, object] = {
                "kind": "japan_egov_bulk_xml_member",
                "source_role": "egov_observed_checkpoint_bulk",
                "source_url": source_url,
                "bulk_sha256": zip_sha256,
                "member_name": info.filename,
                "member_sha256": content_digest(raw),
                "member_size_bytes": len(raw),
            }
            if revision is not None:
                metadata.update(
                    {
                        "law_id": revision.law_id,
                        "law_revision_id": revision.raw,
                        "effective_date": revision.effective_date.isoformat(),
                    }
                )
            archive.store(
                member_locator,
                raw,
                storage_class="xml",
                metadata=metadata,
            )
            if revision is not None:
                canonical_locator = revision_xml_locator(revision)
                existing = archive.get(canonical_locator)
                if existing is None:
                    archive.store(
                        canonical_locator,
                        raw,
                        storage_class="xml",
                        metadata={
                            **metadata,
                            "kind": "japan_egov_bulk_revision_checkpoint",
                            "source_role": "egov_observed_checkpoint_bulk",
                            "canonical_locator": canonical_locator,
                        },
                    )
                    report.canonical_linked_count += 1
                elif existing == raw:
                    report.canonical_cached_count += 1
                else:
                    _bulk_failure(
                        archive,
                        report,
                        JPFetchFailure(
                            phase="bulk_xml",
                            url=source_url,
                            locator=canonical_locator,
                            rule_id="japan_bulk_canonical_checkpoint_conflict",
                            reason=(
                                "bulk XML differs from an existing canonical "
                                "revision checkpoint; existing bytes were retained"
                            ),
                            detail=(
                                f"bulk_sha256={content_digest(raw)}; "
                                f"existing_sha256={content_digest(existing)}"
                            ),
                        ),
                    )
                    report.canonical_conflict_count += 1
            report.stored_member_count += 1
            if report.xml_member_count % progress_every == 0:
                archive.store(
                    progress_locator,
                    _json_bytes(report.as_dict()),
                    storage_class="json",
                    metadata={
                        "kind": "japan_egov_bulk_progress",
                        "source_url": source_url,
                        "bulk_sha256": zip_sha256,
                    },
                )
                print(
                    f"  bulk XML members={report.xml_member_count:,} "
                    f"stored={report.stored_member_count:,} "
                    f"failures={report.failure_count:,}",
                    flush=True,
                )
    except BaseException as exc:
        # The ZIP loop is a coordinator boundary too: interruption must leave
        # a terminal receipt at the same content-addressed manifest locator
        # that read-side report accounting can inspect, then re-raise the
        # original error.
        _record_unhandled_bulk_failure(archive, report, progress_locator, exc)
        raise
    finally:
        zf.close()
    report.ended_at = datetime.now(timezone.utc).isoformat()
    payload = _json_bytes(report.as_dict())
    archive.store(
        bulk_manifest_locator(zip_sha256),
        payload,
        storage_class="json",
        metadata={
            "kind": "japan_egov_bulk_manifest",
            "source_role": "egov_observed_checkpoint_bulk_manifest",
            "source_url": source_url,
            "bulk_sha256": zip_sha256,
        },
    )
    archive.store(
        bulk_latest_manifest_locator(),
        payload,
        storage_class="json",
        metadata={"kind": "japan_egov_bulk_latest_manifest", "bulk_sha256": zip_sha256},
    )
    return report


def acquire_japan_bulk(options: JapanBulkOptions | None = None) -> JapanBulkReport:
    """Download (unless cached) and ingest the official bulk ZIP."""
    if options is None:
        options = JapanBulkOptions()
    zip_path = options.zip_path
    if options.download:
        zip_path = download_japan_bulk_xml(
            zip_path,
            url=options.url,
            timeout_seconds=options.timeout_seconds,
            retries=options.retries,
        )
    if options.db_path is None:
        destination, _rule = resolve_japan_farchive_path()
    else:
        destination = options.db_path
    with open_japan_farchive_writer(destination) as archive:
        return ingest_japan_bulk_xml(
            archive,
            zip_path,
            source_url=options.url,
            max_member_bytes=options.max_member_bytes,
            max_members=options.max_members,
            progress_every=options.progress_every,
        )


def _revision_from_member_name(member_name: str) -> JPRevisionId | None:
    stem = Path(member_name).name
    if stem.lower().endswith(".xml"):
        stem = stem[:-4]
    try:
        return JPRevisionId.parse(stem)
    except JapanRevisionIdError:
        return None


def _file_digest(path: Path) -> tuple[str, int]:
    digest = hashlib.sha256()
    size = 0
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            size += len(chunk)
            digest.update(chunk)
    return digest.hexdigest(), size


def _bulk_failure(
    archive: BulkArchiveWriter, report: JapanBulkReport, failure: JPFetchFailure
) -> None:
    report.failures.append(failure)
    report.failure_count += 1
    sequence = report.failure_count
    archive.store(
        bulk_failure_locator(report.zip_sha256, sequence),
        _json_bytes(failure.as_dict()),
        storage_class="json",
        metadata={
            "kind": "japan_egov_bulk_failure",
            "rule_id": failure.rule_id,
            "phase": failure.phase,
            "bulk_sha256": report.zip_sha256,
        },
    )


def _record_unhandled_bulk_failure(
    archive: BulkArchiveWriter,
    report: JapanBulkReport,
    progress_locator: str,
    exc: BaseException,
) -> None:
    """Persist a terminal receipt for an unexpected member-loop exception."""

    _bulk_failure(
        archive,
        report,
        JPFetchFailure(
            phase="bulk_xml",
            url="internal://lawvm/japan/bulk",
            locator=progress_locator,
            rule_id="japan_bulk_unhandled_exception",
            reason=(
                "the bulk XML coordinator raised outside a typed "
                "member/ZIP result"
            ),
            detail=_exception_detail(exc),
            disposition="terminal",
        ),
    )
    report.ended_at = datetime.now(timezone.utc).isoformat()
    payload = _json_bytes(report.as_dict())
    archive.store(
        progress_locator,
        payload,
        storage_class="json",
        metadata={
            "kind": "japan_egov_bulk_manifest",
            "source_url": report.source_url,
            "bulk_sha256": report.zip_sha256,
        },
    )
    archive.store(
        bulk_latest_manifest_locator(),
        payload,
        storage_class="json",
        metadata={
            "kind": "japan_egov_bulk_latest_manifest",
            "bulk_sha256": report.zip_sha256,
        },
    )


def _exception_detail(exc: BaseException) -> str:
    detail = str(exc).strip() or "(exception had no message)"
    return f"exception_type={type(exc).__name__}; message={detail[:360]}"[:400]


def _json_bytes(value: object) -> bytes:
    return json.dumps(value, ensure_ascii=False, sort_keys=True, indent=2).encode(
        "utf-8"
    )
