"""import_zip.py - Bulk import Finlex ZIP files into farchive.

Imports statute source XMLs and consolidated oracle XMLs (including media)
from the Finlex Open Data ZIP distribution into a content-addressed farchive DB.
Consolidated imports write canonical versioned ``finlex://sd-cons/...@YYYYNNNN``
locators only.

Handles large ZIPs without loading all content into memory at once. ZIP
sources may be local files or HTTPS URLs; remote archives are streamed into a
seekable temporary file before iteration.
"""

from contextlib import contextmanager
from dataclasses import dataclass, field
from datetime import datetime, UTC
import hashlib
import os
from pathlib import Path
import sys
import tempfile
import urllib.request
import zipfile
from typing import Any, Protocol

from lawvm.core.regex_safety import compile_classifier_regex
from collections.abc import Callable

from lawvm.corpus_store import (
    akn_path_to_url,
    resolve_farchive_path,
    validate_farchive_create_path,
)
from lawvm.core.archive_safety import ArchiveMemberTooLarge, safe_zip_read
from lawvm.finland.consolidated_artifacts import (
    build_canonical_consolidated_locator,
    extract_consolidated_xml_identity,
)
from lawvm.finland.pdf_blob_guard import classify_pdf_blob

_DEFAULT_FARCHIVE = resolve_farchive_path("finlex.farchive")[0]
_DEFAULT_BATCH_SIZE = 2000
_PROGRESS_INTERVAL = 1000
_MAX_ERRORS_IN_SUMMARY = 100
_HTTP_CHUNK_SIZE = 1024 * 1024
_SPOOLED_MAX_BYTES = 64 * 1024 * 1024
_AKN_CONSOL_PATH_RE = compile_classifier_regex(
    r"akn/fi/act/statute-consolidated/(\d{4}/[^/]+)/([^/@]+)@([^/]*)/(.+)",
    classifier_id="tools.import_zip.akn_consolidated_path",
    enable_prefilter=True,
)
# Corrigenda in the consolidated ZIP have no lang@version segment.
_AKN_CONSOL_CORRIGENDUM_PATH_RE = compile_classifier_regex(
    r"akn/fi/act/statute-consolidated/(\d{4}/[^/]+)/media/corrigenda/([^/]+\.pdf)",
    classifier_id="tools.import_zip.akn_consolidated_corrigendum_path",
    enable_prefilter=True,
)
_CORRIGENDUM_LANG: dict[str, str] = {"sk": "fin", "fs": "swe"}
_FINLEX_EXPRESSION_CODES = frozenset(("fin", "swe"))

def _is_finlex_expression_member(name: str) -> bool:
    """Return whether an AKN member is a Finnish/Svenska expression lane.

    The Open Data ZIP uses both ``fin@``/``swe@`` (versioned members) and
    ``fin/``/``swe/`` (unversioned source members).  Keeping this admission
    predicate in one place prevents the source and consolidated passes from
    drifting back to a Finnish-only filter.
    """

    return any(
        f"/{language}@" in name or f"/{language}/" in name
        for language in _FINLEX_EXPRESSION_CODES
    )


class _MissingDryRunArchive:
    """Resolve-only archive facade for dry-runs against a missing destination."""

    def resolve(self, _locator: str) -> None:
        return None

    def close(self) -> None:
        return None


class _ClosableArchive(Protocol):
    def close(self) -> None: ...


def _open_import_archive(
    dest: Path, *, dry_run: bool, explicit_env: str | None = None
) -> _ClosableArchive:
    from farchive import Farchive

    if dry_run:
        if dest.exists():
            return Farchive(dest, readonly=True)
        return _MissingDryRunArchive()
    # When dest came from the CLI (caller-supplied), explicit_env=None keeps
    # the existing suffix-only behaviour (caller is the operator-in-trust).
    # When dest was default-resolved via resolve_farchive_path, main() passes
    # explicit_env="LAWVM_FARCHIVE_DB" so the data-root check fires with the
    # explicit-env override channel honoured (Security M2 §4).
    validate_farchive_create_path(dest, explicit_env=explicit_env)
    return Farchive(dest, readonly=False)


@dataclass
class ImportExclusions:
    """ZIP members excluded before candidate admission, grouped by reason."""

    directory_entries: int = 0
    empty_members: int = 0
    non_expression_members: int = 0
    main_pdf_renditions: int = 0
    pdf_wrappers: int = 0
    consolidated_members: int = 0
    unresolved_locators: int = 0
    non_consolidated_members: int = 0
    unparseable_consolidated_paths: int = 0
    corrigendum_unknown_language: int = 0

    def add(self, other: "ImportExclusions") -> None:
        self.directory_entries += other.directory_entries
        self.empty_members += other.empty_members
        self.non_expression_members += other.non_expression_members
        self.main_pdf_renditions += other.main_pdf_renditions
        self.pdf_wrappers += other.pdf_wrappers
        self.consolidated_members += other.consolidated_members
        self.unresolved_locators += other.unresolved_locators
        self.non_consolidated_members += other.non_consolidated_members
        self.unparseable_consolidated_paths += other.unparseable_consolidated_paths
        self.corrigendum_unknown_language += other.corrigendum_unknown_language

    def filtered_items(self) -> tuple[tuple[str, int], ...]:
        items = (
            ("empty members", self.empty_members),
            ("non-fin/swe members", self.non_expression_members),
            ("main.pdf renditions", self.main_pdf_renditions),
            ("pdf-wrapper members", self.pdf_wrappers),
            ("consolidated members in source ZIP", self.consolidated_members),
            ("unrecognized paths", self.unresolved_locators),
            ("non-consolidated members", self.non_consolidated_members),
            ("unparseable consolidated paths", self.unparseable_consolidated_paths),
            ("corrigenda with unknown language", self.corrigendum_unknown_language),
        )
        return tuple((label, count) for label, count in items if count)


@dataclass
class ImportReport:
    """Aggregated result from one or more import operations.

    ``total_scanned`` counts non-directory ZIP members. Directory records are
    tracked in ``excluded.directory_entries`` but are not scanned candidates.
    """

    total_scanned: int = 0
    total_imported: int = 0
    total_skipped: int = 0
    total_errors: int = 0
    bytes_raw: int = 0
    bytes_stored: int = 0
    sources: list[str] = field(default_factory=list)
    skipped_entries: list[dict[str, Any]] = field(default_factory=list)
    errors: list[dict[str, Any]] = field(default_factory=list)
    excluded: ImportExclusions = field(default_factory=ImportExclusions)

    def absorb(self, other: "ImportReport") -> None:
        self.total_scanned += other.total_scanned
        self.total_imported += other.total_imported
        self.total_skipped += other.total_skipped
        self.total_errors += other.total_errors
        self.bytes_raw += other.bytes_raw
        self.bytes_stored += other.bytes_stored
        self.skipped_entries.extend(other.skipped_entries)
        self.errors.extend(other.errors)
        self.excluded.add(other.excluded)


def _print_import_exclusions(report: ImportReport, *, indent: str = "  ") -> None:
    if report.excluded.directory_entries:
        print(
            f"{indent}directory entries ignored (not counted as scanned): "
            f"{report.excluded.directory_entries:,}",
            file=sys.stderr,
        )
    filtered = "  ".join(
        f"{label}={count:,}" for label, count in report.excluded.filtered_items()
    )
    if filtered:
        print(f"{indent}excluded before import: {filtered}", file=sys.stderr)


def _print_import_errors(report: ImportReport, *, indent: str = "  ") -> None:
    if not report.total_errors:
        return
    shown = report.errors[:_MAX_ERRORS_IN_SUMMARY]
    print(
        f"{indent}errors (showing {len(shown):,} of {report.total_errors:,}):",
        file=sys.stderr,
    )
    for index, record in enumerate(shown, 1):
        source = record.get("source", "<unknown zip>")
        entry_name = record.get("entry_name", "<unknown entry>")
        rule_id = record.get("rule_id", "unknown_rule")
        reason = record.get("reason", "")
        print(
            f"{indent}  {index:>3}. {source}:{entry_name} -> [{rule_id}] {reason}",
            file=sys.stderr,
        )
    unrecorded = report.total_errors - len(report.errors)
    if unrecorded > 0:
        print(
            f"{indent}  ... {unrecorded:,} error(s) have no recorded witness",
            file=sys.stderr,
        )
    hidden = len(report.errors) - _MAX_ERRORS_IN_SUMMARY
    if hidden > 0:
        print(
            f"{indent}  ... {hidden:,} more recorded error(s) not shown",
            file=sys.stderr,
        )


def _record_import_skip(
    report: ImportReport,
    *,
    rule_id: str,
    family: str,
    reason: str,
    source_label: str,
    zip_entry_name: str,
    locator: str | None = None,
    detail: dict[str, str] | None = None,
    announce: bool = True,
) -> None:
    record = {
        "rule_id": rule_id,
        "phase": "acquisition",
        "family": family,
        "reason": reason,
        "source": source_label,
        "entry_name": zip_entry_name,
    }
    if locator:
        record["locator"] = locator
    if detail:
        record.update(detail)
    report.skipped_entries.append(record)
    # Surface each skip inline as it happens (mirrors the "changed in" warning
    # style), so a run's end-of-summary ``skipped=N`` is never the first the
    # operator hears of it. ``announce=False`` at the sites that either print
    # their own richer warning (duplicate-locator, corrigendum no-PIT) or fire
    # in bulk on incremental re-imports (existing identical content), which
    # would otherwise flood stderr.
    if announce:
        print(
            f"WARNING: {locator or zip_entry_name} skipped in {source_label}: {reason}",
            file=sys.stderr,
        )


def _record_import_error(
    report: ImportReport,
    *,
    rule_id: str,
    reason: str,
    source_label: str,
    zip_entry_name: str,
    locator: str | None = None,
) -> None:
    """Record a non-skippable acquisition error with its exact entry witness."""
    record: dict[str, Any] = {
        "rule_id": rule_id,
        "phase": "acquisition",
        "family": "transport_cleanup",
        "reason": reason,
        "source": source_label,
        "entry_name": zip_entry_name,
    }
    if locator:
        record["locator"] = locator
    report.total_errors += 1
    report.errors.append(record)
    print(
        f"ERROR: {locator or zip_entry_name} failed in {source_label}: {reason}",
        file=sys.stderr,
    )


def _is_http_url(source: Path | str) -> bool:
    return str(source).startswith(("http://", "https://"))


def _zip_source_label(zip_source: Path | str) -> str:
    if _is_http_url(zip_source):
        return str(zip_source).rsplit("/", 1)[-1] or str(zip_source)
    return Path(zip_source).name


@contextmanager
def _open_zip_source(zip_source: Path | str):
    """Yield a seekable binary file object for a ZIP source."""
    if not _is_http_url(zip_source):
        with Path(zip_source).open("rb") as fp:
            yield fp
        return

    req = urllib.request.Request(
        str(zip_source),
        headers={
            "User-Agent": "LawVM/0.1 (+https://lawvm.org)",
            "Accept": "application/zip, application/octet-stream;q=0.9,*/*;q=0.1",
        },
    )
    with urllib.request.urlopen(req, timeout=120) as resp:
        with tempfile.SpooledTemporaryFile(max_size=_SPOOLED_MAX_BYTES, mode="w+b") as tmp:
            while True:
                chunk = resp.read(_HTTP_CHUNK_SIZE)
                if not chunk:
                    break
                tmp.write(chunk)
            tmp.seek(0)
            yield tmp


def _zip_entry_mtime(info: zipfile.ZipInfo) -> datetime | None:
    try:
        return datetime(*info.date_time, tzinfo=UTC)
    except ValueError:
        return None


def _metadata_for_zip_entry(
    *,
    source_url: str,
    source_surface: str,
    entry_name: str,
    entry_mtime: datetime | None,
    pit_version: str | None = None,
    path_pit_version: str | None = None,
) -> dict[str, str]:
    meta: dict[str, str] = {
        "source_url": source_url,
        "source_surface": source_surface,
        "entry_name": entry_name,
    }
    if entry_mtime is not None:
        meta["zip_entry_mtime"] = entry_mtime.isoformat()
    if pit_version:
        meta["pit_version"] = pit_version
    if path_pit_version:
        meta["path_pit_version"] = path_pit_version
    return meta


def _store_zip_entry(
    *,
    farchive: Any,
    locator: str,
    data: bytes,
    observed_at: datetime | None,
    storage_class: str,
    metadata: dict[str, str],
    source_label: str,
    zip_entry_name: str,
    seen_locators: dict[str, str],
    skip_existing: bool,
    dry_run: bool,
    report: ImportReport,
) -> None:
    previous_entry = seen_locators.get(locator)
    if previous_entry is not None and previous_entry != zip_entry_name:
        print(
            f"WARNING: duplicate logical locator {locator} in {source_label}: "
            f"{previous_entry} -> {zip_entry_name}; skipping later entry",
            file=sys.stderr,
        )
        report.total_skipped += 1
        _record_import_skip(
            report,
            rule_id="finlex_import_duplicate_logical_locator",
            family="source_pathology",
            reason="duplicate logical locator in ZIP; later entry skipped",
            source_label=source_label,
            zip_entry_name=zip_entry_name,
            locator=locator,
            announce=False,  # richer WARNING printed above
            detail={"previous_entry_name": previous_entry},
        )
        return

    seen_locators.setdefault(locator, zip_entry_name)

    # Data-integrity guard: a blob stored as a PDF MUST begin with the %PDF
    # magic bytes. An HTTP-error response body (``HTTP 404 Not Found``), an HTML
    # error page, or empty bytes fetched from a ``.../main.pdf`` endpoint would
    # otherwise be archived as if it were the artifact and later crash
    # pypdfium2 with "Data format error". Never archive the junk; record a typed
    # acquisition skip instead (AGENTS.md §1.8: no silent drop, no fabrication).
    if storage_class == "pdf" or locator.endswith(".pdf"):
        verdict = classify_pdf_blob(data)
        if not verdict.is_pdf:
            report.total_skipped += 1
            _record_import_skip(
                report,
                rule_id="finlex_import_pdf_blob_not_pdf",
                family="source_pathology",
                reason=(
                    "blob stored as PDF lacks the %PDF magic "
                    f"({verdict.reject_reason}); refusing to archive an "
                    "HTTP-error/HTML body as a PDF artifact"
                ),
                source_label=source_label,
                zip_entry_name=zip_entry_name,
                locator=locator,
                detail={
                    "reject_reason": verdict.reject_reason,
                    "size": str(verdict.size),
                    "head_bytes": repr(verdict.head_bytes),
                },
            )
            return

    digest = hashlib.sha256(data).hexdigest()
    current = farchive.resolve(locator)
    if current is not None and current.digest == digest and skip_existing:
        report.total_skipped += 1
        _record_import_skip(
            report,
            rule_id="finlex_import_existing_content_skipped",
            family="transport_cleanup",
            reason="archive already contains identical content and skip_existing was enabled",
            source_label=source_label,
            zip_entry_name=zip_entry_name,
            locator=locator,
            detail={"digest": digest},
            announce=False,  # fires in bulk on incremental re-imports; would flood stderr
        )
        return

    if current is not None and current.digest != digest:
        print(
            f"WARNING: {locator} changed in {source_label}: "
            f"{current.digest[:12]}.. -> {digest[:12]}..",
            file=sys.stderr,
        )

    if dry_run:
        report.total_imported += 1
        report.bytes_raw += len(data)
        report.bytes_stored += len(data)
        return

    store_kwargs: dict[str, Any] = {
        "storage_class": storage_class,
        "metadata": metadata,
    }
    if observed_at is not None:
        store_kwargs["observed_at"] = observed_at
    farchive.store(locator, data, **store_kwargs)
    report.total_imported += 1
    report.bytes_raw += len(data)
    report.bytes_stored += len(data)


def _parse_akn_consolidated_path(akn_path: str) -> tuple[str, str, str, str] | None:
    """Return (sid, lang, path_version, rest) for an AKN consolidated path."""
    match = _AKN_CONSOL_PATH_RE.search(akn_path)
    if match is None:
        return None
    sid, lang, version, rest = match.groups()
    return sid, lang, version, rest


def import_statute_zip(
    zip_path: Path | str,
    farchive: Any,
    skip_existing: bool = False,
    dry_run: bool = False,
    batch_size: int = _DEFAULT_BATCH_SIZE,
    progress: Callable[[int], None] | None = None,
) -> ImportReport:
    """Import source XMLs from a statute ZIP into farchive."""
    del batch_size
    report = ImportReport(sources=[str(zip_path)])
    zip_label = _zip_source_label(zip_path)
    source_url = str(zip_path)
    observed_at = None
    seen_locators: dict[str, str] = {}

    with _open_zip_source(zip_path) as zip_fp, zipfile.ZipFile(zip_fp, "r") as zf:
        infos = zf.infolist()
        total_entries = len(infos)
        report.excluded.directory_entries = sum(1 for info in infos if info.is_dir())
        print(
            f"  statute ZIP: {total_entries:,} raw entries in {zip_label} "
            f"({report.excluded.directory_entries:,} directory entries ignored)",
            file=sys.stderr,
        )

        for i, info in enumerate(infos):
            if info.is_dir():
                continue
            name = info.filename
            report.total_scanned += 1

            if info.file_size == 0:
                report.excluded.empty_members += 1
                continue
            if not _is_finlex_expression_member(name):
                report.excluded.non_expression_members += 1
                continue
            if name.endswith("/main.pdf"):
                report.excluded.main_pdf_renditions += 1
                continue
            if "pdf-wrapper" in name:
                report.excluded.pdf_wrappers += 1
                continue
            if "statute-consolidated" in name:
                report.excluded.consolidated_members += 1
                continue

            locator = akn_path_to_url(name)
            if locator is None:
                report.excluded.unresolved_locators += 1
                continue

            try:
                data = safe_zip_read(zf, name, archive_path=zip_label, env=os.environ)
            except ArchiveMemberTooLarge as exc:
                # Acquisition lane: never silently drop. Emit a typed
                # rejection receipt (AGENTS.md §1.8/§1.10) carrying the
                # member name and the declared vs cap sizes. Family:
                # transport_cleanup (mechanical IO failure, no legal-
                # ontology implication). Non-blocking: the cap is
                # operator-tunable via LAWVM_MAX_ARCHIVE_MEMBER_BYTES.
                report.total_skipped += 1
                _record_import_skip(
                    report,
                    rule_id="finlex_import_archive_member_too_large",
                    family="transport_cleanup",
                    reason=exc.diagnostic.render_reason(),
                    source_label=zip_label,
                    zip_entry_name=name,
                    locator=locator,
                    detail={
                        "declared_size": str(exc.declared_size),
                        "cap_bytes": str(exc.cap_bytes),
                        "archive_path": exc.archive_path,
                        "blocking": "false",
                    },
                )
                continue
            except Exception as exc:
                _record_import_error(
                    report,
                    rule_id="finlex_import_entry_read_failed",
                    reason=f"{type(exc).__name__}: {str(exc)[:360]}",
                    source_label=zip_label,
                    zip_entry_name=name,
                    locator=locator,
                )
                continue

            meta = _metadata_for_zip_entry(
                source_url=source_url,
                source_surface="statute-zip",
                entry_name=name,
                entry_mtime=_zip_entry_mtime(info),
            )
            _store_zip_entry(
                farchive=farchive,
                locator=locator,
                data=data,
                observed_at=observed_at,
                storage_class="xml",
                metadata=meta,
                source_label=zip_label,
                zip_entry_name=name,
                seen_locators=seen_locators,
                skip_existing=skip_existing,
                dry_run=dry_run,
                report=report,
            )

            if progress and (i + 1) % _PROGRESS_INTERVAL == 0:
                progress(i + 1)

    return report


def import_consolidated_zip(
    zip_path: Path | str,
    farchive: Any,
    skip_existing: bool = False,
    dry_run: bool = False,
    batch_size: int = _DEFAULT_BATCH_SIZE,
    progress: Callable[[int], None] | None = None,
) -> ImportReport:
    """Import oracle XMLs and media into canonical versioned sd-cons locators."""
    del batch_size
    report = ImportReport(sources=[str(zip_path)])
    zip_label = _zip_source_label(zip_path)
    source_url = str(zip_path)
    observed_at = None
    seen_locators: dict[str, str] = {}
    pit_versions_by_family: dict[tuple[str, str, str], str] = {}

    with _open_zip_source(zip_path) as zip_fp, zipfile.ZipFile(zip_fp, "r") as zf:
        infos = zf.infolist()
        total_entries = len(infos)
        report.excluded.directory_entries = sum(1 for info in infos if info.is_dir())
        print(
            f"  consolidated ZIP: {total_entries:,} raw entries in {zip_label} "
            f"({report.excluded.directory_entries:,} directory entries ignored)",
            file=sys.stderr,
        )

        for info in infos:
            if info.is_dir():
                continue
            name = info.filename
            if "statute-consolidated" not in name or not name.endswith("/main.xml"):
                continue
            parsed = _parse_akn_consolidated_path(name)
            if parsed is None:
                continue
            sid, lang, path_version, _rest = parsed
            family_key = (sid, lang, path_version)
            try:
                data = safe_zip_read(zf, name, archive_path=zip_label, env=os.environ)
            except ArchiveMemberTooLarge as exc:
                # Family-discovery pass: a too-large main.xml skips the whole
                # family's PIT lookup (the member cannot be materialised to
                # extract the embedded version tag). Conserved as a typed
                # receipt (AGENTS.md §1.8) — downstream main-pass entries for
                # this family will fall through to the existing "no PIT
                # version available" branch, which already emits its own
                # typed skip per `_record_import_skip`.
                report.total_skipped += 1
                _record_import_skip(
                    report,
                    rule_id="finlex_import_archive_member_too_large",
                    family="transport_cleanup",
                    reason=exc.diagnostic.render_reason(),
                    source_label=zip_label,
                    zip_entry_name=name,
                    detail={
                        "declared_size": str(exc.declared_size),
                        "cap_bytes": str(exc.cap_bytes),
                        "archive_path": exc.archive_path,
                        "pass": "family_discovery",
                        "blocking": "false",
                    },
                )
                continue
            except Exception as exc:
                _record_import_error(
                    report,
                    rule_id="finlex_import_family_probe_failed",
                    reason=f"{type(exc).__name__}: {str(exc)[:360]}",
                    source_label=zip_label,
                    zip_entry_name=name,
                )
                continue
            pit_version = extract_consolidated_xml_identity(data).embedded_version_tag
            if not pit_version:
                continue
            prev = pit_versions_by_family.get(family_key)
            if prev is None:
                pit_versions_by_family[family_key] = pit_version
            elif prev != pit_version:
                print(
                    f"WARNING: {name} XML PIT {pit_version} disagrees with prior "
                    f"family PIT {prev}; keeping existing family identity",
                    file=sys.stderr,
                )

        for i, info in enumerate(infos):
            if info.is_dir():
                continue
            name = info.filename
            report.total_scanned += 1

            if (
                not _is_finlex_expression_member(name)
                and _AKN_CONSOL_CORRIGENDUM_PATH_RE.search(name) is not None
            ):
                # The version-agnostic corrigendum pass below owns this entry.
                continue
            if info.file_size == 0:
                report.excluded.empty_members += 1
                continue
            if not _is_finlex_expression_member(name):
                report.excluded.non_expression_members += 1
                continue
            if "statute-consolidated" not in name:
                report.excluded.non_consolidated_members += 1
                continue
            if name.endswith("/main.pdf"):
                report.excluded.main_pdf_renditions += 1
                continue
            if "pdf-wrapper" in name:
                report.excluded.pdf_wrappers += 1
                continue

            parsed = _parse_akn_consolidated_path(name)
            if parsed is None:
                report.excluded.unparseable_consolidated_paths += 1
                continue
            sid, lang, path_version_raw, rest = parsed
            path_pit_version = path_version_raw or None
            family_key = (sid, lang, path_version_raw)
            pit_version = pit_versions_by_family.get(family_key) or path_pit_version
            if not pit_version:
                _record_import_error(
                    report,
                    rule_id="finlex_import_consolidated_pit_missing",
                    reason="no consolidated PIT version available from path or XML",
                    source_label=zip_label,
                    zip_entry_name=name,
                )
                continue
            if path_pit_version is not None and path_pit_version != pit_version:
                print(
                    f"WARNING: {name} path PIT {path_pit_version} disagrees with XML PIT {pit_version}; "
                    "using family XML-derived version",
                    file=sys.stderr,
                )
            locator = build_canonical_consolidated_locator(
                sid=sid,
                lang=lang,
                version_tag=pit_version,
                rest=rest,
            )

            suffix = Path(name).suffix.lower()
            storage_class = "gif" if suffix == ".gif" else "xml"

            try:
                data = safe_zip_read(zf, name, archive_path=zip_label, env=os.environ)
            except ArchiveMemberTooLarge as exc:
                # Acquisition lane: never silently drop. Emit a typed
                # rejection receipt (AGENTS.md §1.8/§1.10). The locator
                # for a consolidated entry IS known at this point (above),
                # so it's carried in the receipt.
                report.total_skipped += 1
                _record_import_skip(
                    report,
                    rule_id="finlex_import_archive_member_too_large",
                    family="transport_cleanup",
                    reason=exc.diagnostic.render_reason(),
                    source_label=zip_label,
                    zip_entry_name=name,
                    locator=locator,
                    detail={
                        "declared_size": str(exc.declared_size),
                        "cap_bytes": str(exc.cap_bytes),
                        "archive_path": exc.archive_path,
                        "pass": "consolidated_main",
                        "blocking": "false",
                    },
                )
                continue
            except Exception as exc:
                _record_import_error(
                    report,
                    rule_id="finlex_import_consolidated_entry_read_failed",
                    reason=f"{type(exc).__name__}: {str(exc)[:360]}",
                    source_label=zip_label,
                    zip_entry_name=name,
                    locator=locator,
                )
                continue

            meta = _metadata_for_zip_entry(
                source_url=source_url,
                source_surface="statute-consolidated-zip",
                entry_name=name,
                entry_mtime=_zip_entry_mtime(info),
                pit_version=pit_version,
                path_pit_version=path_pit_version,
            )
            _store_zip_entry(
                farchive=farchive,
                locator=locator,
                data=data,
                observed_at=observed_at,
                storage_class=storage_class,
                metadata=meta,
                source_label=zip_label,
                zip_entry_name=name,
                seen_locators=seen_locators,
                skip_existing=skip_existing,
                dry_run=dry_run,
                report=report,
            )

            if progress and (i + 1) % _PROGRESS_INTERVAL == 0:
                progress(i + 1)

        # Second pass B: version-agnostic corrigendum PDFs.
        # These live at akn/fi/act/statute-consolidated/{sid}/media/corrigenda/{file}
        # with no lang@version segment — skipped by the main loop's language guard.
        # We look up the PIT version from pit_versions_by_family (populated above).
        for info in infos:
            if info.is_dir():
                continue
            name = info.filename
            if "statute-consolidated" not in name:
                continue
            m = _AKN_CONSOL_CORRIGENDUM_PATH_RE.search(name)
            if m is None:
                continue
            sid, filename = m.groups()
            lang = _CORRIGENDUM_LANG.get(filename[:2].lower())
            if info.file_size == 0:
                report.excluded.empty_members += 1
                continue
            if lang is None:
                report.excluded.corrigendum_unknown_language += 1
                continue

            # Find the PIT version for this (sid, lang) family.
            pit_version = None
            for (fam_sid, fam_lang, _fam_ver), ver in pit_versions_by_family.items():
                if fam_sid == sid and fam_lang == lang:
                    pit_version = ver
                    break
            if not pit_version:
                print(
                    f"  WARNING {name}: no PIT version found for {sid}/{lang}; skipping corrigendum",
                    file=sys.stderr,
                )
                report.total_skipped += 1
                _record_import_skip(
                    report,
                    rule_id="finlex_import_corrigendum_pit_missing",
                    family="source_pathology",
                    reason="version-agnostic consolidated corrigendum had no family PIT version",
                    source_label=zip_label,
                    zip_entry_name=name,
                    detail={"sid": sid, "lang": lang, "filename": filename},
                    announce=False,  # richer WARNING printed above
                )
                continue

            locator = build_canonical_consolidated_locator(
                sid=sid,
                lang=lang,
                version_tag=pit_version,
                rest=f"media/corrigenda/{filename}",
            )

            try:
                data = safe_zip_read(zf, name, archive_path=zip_label, env=os.environ)
            except ArchiveMemberTooLarge as exc:
                # Corrigendum PDF pass: refusing the read does NOT destroy
                # existing legal state — it leaves a typed gap in the
                # acquisition receipt (AGENTS.md §1.8). The over-retention
                # principle (AGENTS.md §0) holds: when in doubt, omit
                # rather than fabricate.
                report.total_skipped += 1
                _record_import_skip(
                    report,
                    rule_id="finlex_import_archive_member_too_large",
                    family="transport_cleanup",
                    reason=exc.diagnostic.render_reason(),
                    source_label=zip_label,
                    zip_entry_name=name,
                    locator=locator,
                    detail={
                        "declared_size": str(exc.declared_size),
                        "cap_bytes": str(exc.cap_bytes),
                        "archive_path": exc.archive_path,
                        "pass": "corrigendum_pdf",
                        "blocking": "false",
                    },
                )
                continue
            except Exception as exc:
                _record_import_error(
                    report,
                    rule_id="finlex_import_corrigendum_read_failed",
                    reason=f"{type(exc).__name__}: {str(exc)[:360]}",
                    source_label=zip_label,
                    zip_entry_name=name,
                    locator=locator,
                )
                continue

            meta = _metadata_for_zip_entry(
                source_url=source_url,
                source_surface="statute-consolidated-zip",
                entry_name=name,
                entry_mtime=_zip_entry_mtime(info),
                pit_version=pit_version,
            )
            _store_zip_entry(
                farchive=farchive,
                locator=locator,
                data=data,
                observed_at=observed_at,
                storage_class="pdf",
                metadata=meta,
                source_label=zip_label,
                zip_entry_name=name,
                seen_locators=seen_locators,
                skip_existing=skip_existing,
                dry_run=dry_run,
                report=report,
            )

    return report


def main(args: object) -> None:
    """CLI entry point for lawvm import-zip."""
    _statute_zip_raw = getattr(args, "statute_zip", None)
    _consolidated_zip_raw = getattr(args, "consolidated_zip", None)
    statute_zip = _statute_zip_raw if _statute_zip_raw else None
    consolidated_zip = _consolidated_zip_raw if _consolidated_zip_raw else None
    _dest_arg = getattr(args, "dest", None)
    if _dest_arg:
        dest = Path(_dest_arg)
        # CLI-supplied: caller is the operator-in-trust. Suffix-only check
        # (backwards-compatible — Security M2 §4 keeps the data-root check
        # opt-in via explicit_env so the existing --dest behaviour survives).
        dest_explicit_env: str | None = None
    else:
        # Ingest target: resolve through the single chokepoint (worktree /
        # canonical-data-root aware) instead of a cwd-relative default.
        dest = _DEFAULT_FARCHIVE
        # Default-resolved path: apply the data-root check with the
        # explicit-env override channel so LAWVM_FARCHIVE_DB pointing at an
        # out-of-tree target is honoured (operator trust).
        dest_explicit_env = "LAWVM_FARCHIVE_DB"
    skip_existing: bool = getattr(args, "skip_existing", False)
    dry_run: bool = getattr(args, "dry_run", False)
    batch_size: int = getattr(args, "batch_size", _DEFAULT_BATCH_SIZE)

    if statute_zip is None and consolidated_zip is None:
        print(
            "error: at least one of --statute-zip or --consolidated-zip is required",
            file=sys.stderr,
        )
        sys.exit(1)

    if statute_zip is not None and not _is_http_url(statute_zip):
        statute_zip_path = Path(statute_zip)
        if not statute_zip_path.exists():
            print(f"error: statute ZIP not found: {statute_zip_path}", file=sys.stderr)
            sys.exit(1)

    if consolidated_zip is not None and not _is_http_url(consolidated_zip):
        consolidated_zip_path = Path(consolidated_zip)
        if not consolidated_zip_path.exists():
            print(f"error: consolidated ZIP not found: {consolidated_zip_path}", file=sys.stderr)
            sys.exit(1)

    print(f"Opening farchive: {dest}", file=sys.stderr)
    if dry_run:
        print("  (--dry-run: no writes will be performed)", file=sys.stderr)
    archive = _open_import_archive(
        dest, dry_run=dry_run, explicit_env=dest_explicit_env
    )

    overall = ImportReport()

    try:
        if statute_zip is not None:
            print(f"\nImporting statute ZIP: {statute_zip}", file=sys.stderr)
            if skip_existing:
                print("  (--skip-existing: checking farchive before reading each entry)", file=sys.stderr)

            def _statute_progress(done: int) -> None:
                print(f"  scanned {done:,} entries...", file=sys.stderr)

            report = import_statute_zip(
                statute_zip,
                archive,
                skip_existing=skip_existing,
                dry_run=dry_run,
                batch_size=batch_size,
                progress=_statute_progress,
            )
            overall.absorb(report)
            print(
                f"  statute: scanned={report.total_scanned:,}  "
                f"imported={report.total_imported:,}  "
                f"skipped={report.total_skipped:,}  "
                f"errors={report.total_errors:,}",
                file=sys.stderr,
            )
            _print_import_exclusions(report, indent="    ")

        if consolidated_zip is not None:
            print(f"\nImporting consolidated ZIP: {consolidated_zip}", file=sys.stderr)
            if skip_existing:
                print("  (--skip-existing: checking farchive before reading each entry)", file=sys.stderr)

            def _cons_progress(done: int) -> None:
                print(f"  scanned {done:,} entries...", file=sys.stderr)

            report = import_consolidated_zip(
                consolidated_zip,
                archive,
                skip_existing=skip_existing,
                dry_run=dry_run,
                batch_size=batch_size,
                progress=_cons_progress,
            )
            overall.absorb(report)
            print(
                f"  consolidated: scanned={report.total_scanned:,}  "
                f"imported={report.total_imported:,}  "
                f"skipped={report.total_skipped:,}  "
                f"errors={report.total_errors:,}",
                file=sys.stderr,
            )
            _print_import_exclusions(report, indent="    ")
    finally:
        archive.close()

    print("\nImport complete:", file=sys.stderr)
    print(f"  Total scanned:  {overall.total_scanned:,}")
    print(f"  Total imported: {overall.total_imported:,}")
    print(f"  Total skipped:  {overall.total_skipped:,}")
    print(f"  Total errors:   {overall.total_errors:,}")
    _print_import_exclusions(overall, indent="  ")
    _print_import_errors(overall, indent="  ")
    if overall.bytes_raw:
        ratio = overall.bytes_stored / overall.bytes_raw
        print(f"  Raw bytes:      {overall.bytes_raw:,}")
        print(f"  Stored bytes:   {overall.bytes_stored:,}")
        print(f"  Ratio:          {ratio:.1%}")

    if overall.total_errors:
        sys.exit(1)
