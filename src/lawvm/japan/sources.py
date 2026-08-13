"""Japan farchive resolution and archive-backed source helpers."""

from __future__ import annotations

from collections.abc import Iterator
from contextlib import contextmanager
from datetime import datetime, timezone
import errno
import fcntl
import json
import os
from pathlib import Path
from typing import TYPE_CHECKING, Protocol, Self, TextIO

from lawvm.corpus_store import resolve_farchive_path, validate_farchive_create_path
from lawvm.japan.models import (
    JAPAN_FARCHIVE_NAME,
    JPRevisionId,
    law_history_locator,
    revision_xml_locator,
)

if TYPE_CHECKING:
    from farchive import Farchive


class JapanArchiveReader(Protocol):
    """The minimal read surface used by PIT/census consumers."""

    def get(self, locator: str) -> bytes | None: ...

    def locators(self, pattern: str = "%") -> list[str]: ...


class JapanArchiveWriterBusy(RuntimeError):
    """Raised when another process owns the Japan archive writer lease."""

    def __init__(self, lock_path: Path, owner_text: str) -> None:
        self.lock_path = lock_path
        self.owner_text = owner_text
        detail = owner_text.strip() or "owner metadata unavailable"
        super().__init__(
            f"Japan farchive writer lease is already held: {lock_path} ({detail})"
        )


class JapanArchiveActiveError(RuntimeError):
    """Legacy error retained for callers that explicitly enforce quiescence.

    The farchive itself supports concurrent readers.  The production opener no
    longer raises this error merely because an acquisition report is active;
    callers that need a terminal-run policy can still use the typed report
    status helpers below and choose to raise it.
    """

    def __init__(self, report_locator: str) -> None:
        self.report_locator = report_locator
        super().__init__(
            "Japan farchive has an active acquisition report; defer archive-wide "
            f"reads until it is terminal ({report_locator})"
        )


class JapanArchiveStateUnknown(RuntimeError):
    """Raised when the latest acquisition report cannot be classified safely."""

    def __init__(self, report_locator: str, reason: str) -> None:
        self.report_locator = report_locator
        self.reason = reason
        super().__init__(
            "Japan farchive acquisition state is not safely classifiable: "
            f"{report_locator} ({reason})"
        )


class JapanArchiveWriterLease:
    """Process-scoped advisory lease for all Japan farchive writers.

    The lock file is a stable inode beside the archive.  ``flock`` releases the
    lease automatically if a writer is interrupted, while the short JSON
    payload makes a busy failure diagnosable without opening the mutable
    farchive.  The lease is coordination evidence only; it carries no legal or
    replay authority.
    """

    def __init__(self, archive_path: Path) -> None:
        self.archive_path = Path(archive_path)
        # farchive itself uses ``<archive>.writer.lock`` for its re-entrant
        # per-store lock.  The Japan coordination lease must use a distinct
        # inode: flocking the same inode from two independent file
        # descriptions in one process self-deadlocks the first store.  Keep
        # the historical ``.writer.lock`` path as human-readable metadata,
        # while serializing competing Japan writers on ``.writer.lease``.
        self.metadata_path = self.archive_path.with_name(
            self.archive_path.name + ".writer.lock"
        )
        self.lock_path = self.archive_path.with_name(
            self.archive_path.name + ".writer.lease"
        )
        self._handle: TextIO | None = None

    def __enter__(self) -> Self:
        self.lock_path.parent.mkdir(parents=True, exist_ok=True)
        descriptor = os.open(
            self.lock_path,
            os.O_CREAT | os.O_RDWR,
            0o600,
        )
        handle = os.fdopen(descriptor, "r+", encoding="utf-8")
        try:
            try:
                fcntl.flock(handle.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
            except OSError as exc:
                if exc.errno not in (errno.EACCES, errno.EAGAIN):
                    raise
                try:
                    owner_text = self.metadata_path.read_text(encoding="utf-8")
                except OSError as read_exc:
                    owner_text = f"owner metadata read failed: {type(read_exc).__name__}"
                handle.close()
                raise JapanArchiveWriterBusy(self.lock_path, owner_text) from None
            with self.metadata_path.open("w", encoding="utf-8") as metadata:
                json.dump(
                    {
                        "schema_version": "japan.writer_lease.v1",
                        "pid": os.getpid(),
                        "archive": str(self.archive_path),
                        "started_at": datetime.now(timezone.utc).isoformat(),
                    },
                    metadata,
                    ensure_ascii=False,
                    sort_keys=True,
                )
                metadata.write("\n")
                metadata.flush()
            self._handle = handle
            return self
        except BaseException:
            handle.close()
            raise

    def __exit__(self, _exc_type: object, _exc_value: object, _traceback: object) -> None:
        handle = self._handle
        self._handle = None
        if handle is None:
            return
        try:
            fcntl.flock(handle.fileno(), fcntl.LOCK_UN)
        finally:
            handle.close()


def resolve_japan_farchive_path() -> tuple[Path, str]:
    """Resolve the canonical ``data/japan.farchive`` destination."""
    return resolve_farchive_path(
        JAPAN_FARCHIVE_NAME,
        explicit_env="LAWVM_JAPAN_FARCHIVE_DB",
    )


def open_japan_farchive(
    db_path: Path | None = None,
    *,
    readonly: bool = True,
    allow_create: bool = False,
    allow_active_report: bool = False,
) -> "Farchive":
    """Open the Japan archive for a reader or explicitly-scoped writer.

    Farchive permits concurrent read-only handles while the acquisition
    service appends to the archive.  Only mutation is serialized, through
    :class:`JapanArchiveWriterLease` in :func:`open_japan_farchive_writer`.
    ``allow_active_report`` remains a compatibility keyword for older callers;
    active/malformed reports are audit evidence, not a read-open lockout.
    """
    from farchive import Farchive

    if db_path is None:
        path, _rule = resolve_japan_farchive_path()
        explicit_env: str | None = "LAWVM_JAPAN_FARCHIVE_DB"
    else:
        path = Path(db_path)
        explicit_env = None
    if allow_create:
        validate_farchive_create_path(path, explicit_env=explicit_env)
        path.parent.mkdir(parents=True, exist_ok=True)
        return Farchive(path, readonly=False)
    # A read-only farchive handle is safe beside the sole leased writer.  Do
    # not inspect progress reports here: ordinary readers must not depend on
    # acquisition quiescence even though audits may inspect those reports.
    return Farchive(path, readonly=readonly)


@contextmanager
def open_japan_farchive_writer(db_path: Path | None = None) -> Iterator["Farchive"]:
    """Yield one leased writable Japan archive and close it on every exit."""

    if db_path is None:
        destination, _rule = resolve_japan_farchive_path()
    else:
        destination = Path(db_path)
    with JapanArchiveWriterLease(destination):
        archive = open_japan_farchive(destination, readonly=False, allow_create=True)
        try:
            yield archive
        finally:
            archive.close()


def _latest_acquisition_report_status(
    archive: JapanArchiveReader,
) -> tuple[str | None, str | None]:
    """Classify top-level acquisition reports for an explicit audit.

    This deliberately avoids inventory or XML scans.  A missing report means
    an empty/new archive; a malformed report is retained as an audit finding
    rather than being treated as proof of quiescence or used to block readers.
    """

    return _latest_report_status_for_prefix(
        archive,
        pattern="jp://acquisition/run/%.json",
        prefix="jp://acquisition/run/",
    )


def _latest_report_status_for_prefix(
    archive: JapanArchiveReader,
    *,
    pattern: str,
    prefix: str,
) -> tuple[str | None, str | None]:
    """Classify flat JSON reports under one acquisition prefix.

    A newer terminal run must not mask an older active run left by a crashed
    process.  The result is audit/accounting evidence only; ordinary readers
    do not use it as a read-open gate.
    """

    locators = sorted(
        locator
        for locator in archive.locators(pattern)
        if locator.startswith(prefix)
        and locator.endswith(".json")
        and "/" not in locator[len(prefix) : -5]
    )
    if not locators:
        return None, None
    statuses = tuple(
        (locator, _report_status_for_locator(archive, locator))
        for locator in locators
    )
    active = tuple(locator for locator, status in statuses if status == "active")
    if active:
        return active[-1], "active"
    return locators[-1], "terminal"


def _report_status_for_locator(
    archive: JapanArchiveReader, report_locator: str
) -> str:
    """Read one report's terminal marker, failing closed on malformed bytes."""

    raw = archive.get(report_locator)
    if raw is None:
        raise JapanArchiveStateUnknown(report_locator, "report bytes are missing")
    try:
        payload = json.loads(raw)
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise JapanArchiveStateUnknown(
            report_locator, f"report JSON is invalid ({type(exc).__name__})"
        ) from None
    if not isinstance(payload, dict):
        raise JapanArchiveStateUnknown(report_locator, "report JSON is not an object")
    ended_at = payload.get("ended_at")
    if ended_at is None or (isinstance(ended_at, str) and not ended_at.strip()):
        return "active"
    if not isinstance(ended_at, str):
        raise JapanArchiveStateUnknown(report_locator, "ended_at is not text")
    try:
        datetime.fromisoformat(ended_at.replace("Z", "+00:00"))
    except ValueError:
        raise JapanArchiveStateUnknown(
            report_locator, "ended_at is not an ISO-8601 timestamp"
        ) from None
    return "terminal"


def _latest_writer_report_status(
    archive: JapanArchiveReader,
) -> tuple[str | None, str | None]:
    """Classify known Japan mutation reports for audit/accounting callers."""

    reports: list[tuple[str, str]] = []
    for pattern, prefix in (
        (
            "jp://acquisition/attachment/run/%.json",
            "jp://acquisition/attachment/run/",
        ),
        ("jp://acquisition/law-data/run/%.json", "jp://acquisition/law-data/run/"),
    ):
        locator, status = _latest_report_status_for_prefix(
            archive, pattern=pattern, prefix=prefix
        )
        if locator is not None and status is not None:
            reports.append((locator, status))
    for locator in (
        "jp://acquisition/japan-attachments-latest.json",
        "jp://acquisition/law-data/latest.json",
        "jp://acquisition/japan-house-latest.json",
    ):
        if archive.get(locator) is not None:
            reports.append((locator, _report_status_for_locator(archive, locator)))
    bulk_prefix = "jp://source/egov/bulk/"
    for locator in sorted(
        item
        for item in archive.locators("jp://source/egov/bulk/%/manifest.json")
        if item.startswith(bulk_prefix) and item.endswith("/manifest.json")
    ):
        reports.append((locator, _report_status_for_locator(archive, locator)))
    main_locator, main_status = _latest_acquisition_report_status(archive)
    if main_locator is not None and main_status is not None:
        reports.append((main_locator, main_status))
    active = sorted(locator for locator, status in reports if status == "active")
    if active:
        return active[-1], "active"
    return None, None


def read_japan_history(
    archive: JapanArchiveReader, law_id: str
) -> bytes | None:
    return archive.get(law_history_locator(law_id))


def read_japan_revision(
    archive: JapanArchiveReader, revision_id: JPRevisionId
) -> bytes | None:
    return archive.get(revision_xml_locator(revision_id))


def list_japan_revision_locators(archive: JapanArchiveReader) -> list[str]:
    """Return archived revision XML locators in stable lexical order."""
    return sorted(archive.locators("jp://law/%/revision/%.xml"))
