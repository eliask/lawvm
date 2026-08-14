"""Rebuild a typed Poland source-account head from an existing Farchive.

The initial full crawl may predate durable account persistence.  This module
derives a new append-only account from the archive's current bytes and the
expected request graph.  Missing locators become terminal ``SKIPPED``
observations plus named residuals; they are never treated as empty responses.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timezone
from hashlib import sha256
from pathlib import Path
from collections.abc import Sequence
from typing import Protocol

from lawvm.poland.acquisition import POLAND_DEFAULT_ARCHIVE
from lawvm.poland.eli_api import (
    PLResourceRequest,
    build_act_resource_requests,
    build_index_request,
    build_official_pdf_request,
    build_openapi_request,
    build_publishers_request,
    discover_official_pdf_links,
    is_official_publication_pdf_link,
)
from lawvm.poland.identifiers import PLPublicationRef
from lawvm.poland.source_accounts import (
    PLArchiveWriter,
    PLSourceAccount,
    PLSourceAccountResidual,
    build_source_account,
    persist_source_account,
)
from lawvm.poland.source_manifestations import PLObservationStatus, PLResponseObservation
from lawvm.poland.sources import PolandActMetadata, PolandMetadataParseError, parse_poland_act_metadata_bytes
from lawvm.substrate.canonical_json import JsonValue


POLAND_SOURCE_ACCOUNT_REBUILD_SCHEMA = "lawvm.poland.source_account_rebuild.v1"


class PLRebuildHistoryRow(Protocol):
    observed_from: datetime


class PLRebuildArchive(PLArchiveWriter, Protocol):
    def locators(self, pattern: str = "%") -> list[str]: ...

    def get(self, locator: str) -> bytes | None: ...

    def history(self, locator: str) -> Sequence[PLRebuildHistoryRow]: ...

    def close(self) -> None: ...


@dataclass(frozen=True, slots=True)
class PLSourceAccountRebuildReport:
    archive_path: str
    account: PLSourceAccount
    expected_requests: int
    fetched_requests: int
    missing_requests: int
    unknown_locators: int
    head_locator: str
    manifest_locator: str

    def to_jsonable(self) -> dict[str, JsonValue]:
        return {
            "schema": POLAND_SOURCE_ACCOUNT_REBUILD_SCHEMA,
            "archive_path": self.archive_path,
            "account": self.account.to_jsonable(),
            "expected_requests": self.expected_requests,
            "fetched_requests": self.fetched_requests,
            "missing_requests": self.missing_requests,
            "unknown_locators": self.unknown_locators,
            "head_locator": self.head_locator,
            "manifest_locator": self.manifest_locator,
            "replay_authorized": False,
        }


def _now_iso() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z")


def _observed_at(archive: PLRebuildArchive, locator: str) -> str:
    rows = tuple(archive.history(locator))
    if not rows:
        return "rebuild"
    observed = rows[-1].observed_from
    if observed.tzinfo is None:
        observed = observed.replace(tzinfo=timezone.utc)
    return observed.astimezone(timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z")


def _publication_from_detail_locator(locator: str) -> PLPublicationRef | None:
    prefix = "https://api.sejm.gov.pl/eli/acts/"
    if not locator.startswith(prefix):
        return None
    parts = locator.removeprefix(prefix).strip("/").split("/")
    if len(parts) != 3 or not all(parts):
        return None
    try:
        return PLPublicationRef.parse("/".join(parts))
    except ValueError:
        return None


def _request_for_root(locator: str) -> PLResourceRequest | None:
    if locator == build_openapi_request().locator:
        return build_openapi_request()
    if locator == build_publishers_request().locator:
        return build_publishers_request()
    prefix = "https://api.sejm.gov.pl/eli/acts/"
    if not locator.startswith(prefix):
        return None
    parts = locator.removeprefix(prefix).strip("/").split("/")
    if len(parts) == 2 and parts[0] and parts[1].isdigit():
        return build_index_request(parts[0], int(parts[1]))
    return None


def _request_observation(
    archive: PLRebuildArchive,
    request: PLResourceRequest,
    *,
    account_id: str,
) -> tuple[PLResponseObservation, PLSourceAccountResidual | None, bool]:
    payload = archive.get(request.locator)
    if payload is not None:
        return (
            PLResponseObservation.fetched(
                request,
                payload,
                observed_at=_observed_at(archive, request.locator),
                http_status=200,
                cache_hit=True,
            ),
            None,
            True,
        )
    observation = PLResponseObservation.failed(
        request,
        observed_at=_now_iso(),
        status=PLObservationStatus.SKIPPED,
        reason="archive has no terminal response bytes for the expected request",
    )
    return (
        observation,
        PLSourceAccountResidual(
            residual_id=f"{account_id}:{sha256(request.locator.encode('utf-8')).hexdigest()[:24]}",
            code="POLAND.ACCOUNT.REBUILD.MISSING_REQUEST",
            request_id=request.request_id,
            locator=request.locator,
            reason="expected source request is absent from the existing archive",
            blocking=request.required,
        ),
        False,
    )


def rebuild_poland_source_account(
    archive: PLRebuildArchive,
    *,
    archive_path: str,
    account_id: str,
    eli_openapi_hash: str = "",
) -> PLSourceAccountRebuildReport:
    """Derive and persist one immutable account from archive observations."""

    if not account_id.strip():
        raise ValueError("account_id must be non-empty")
    all_locators = tuple(sorted(archive.locators("%")))
    detail_rows: list[tuple[PLPublicationRef, PolandActMetadata | None]] = []
    residuals: list[PLSourceAccountResidual] = []
    request_map: dict[str, PLResourceRequest] = {}

    for locator in all_locators:
        publication = _publication_from_detail_locator(locator)
        if publication is None:
            continue
        payload = archive.get(locator)
        metadata: PolandActMetadata | None = None
        if payload is None:
            residuals.append(
                PLSourceAccountResidual(
                    residual_id=f"{account_id}:detail-missing:{publication.canonical}",
                    code="POLAND.ACCOUNT.REBUILD.DETAIL_MISSING",
                    request_id=f"detail:{publication.canonical}",
                    locator=locator,
                    reason="publication detail locator has no archived bytes",
                    blocking=True,
                )
            )
        else:
            try:
                metadata = parse_poland_act_metadata_bytes(payload)
            except PolandMetadataParseError as exc:
                residuals.append(
                    PLSourceAccountResidual(
                        residual_id=f"{account_id}:detail-parse:{publication.canonical}",
                        code=exc.rule_id,
                        request_id=f"detail:{publication.canonical}",
                        locator=locator,
                        reason=f"{exc.path}: {exc.reason}",
                        blocking=True,
                        snippet=exc.snippet,
                    )
                )
        detail_rows.append((publication, metadata))

    publications = tuple(publication for publication, _ in detail_rows)
    request_map[build_openapi_request().locator] = build_openapi_request()
    request_map[build_publishers_request().locator] = build_publishers_request()
    for publication, metadata in detail_rows:
        for request in build_act_resource_requests(publication, metadata=metadata):
            request_map[request.locator] = request
        landing = f"https://dziennikustaw.gov.pl/{publication.publisher}/{publication.year}/{publication.position}"
        landing_bytes = archive.get(landing)
        if landing_bytes is None:
            continue
        try:
            links = discover_official_pdf_links(landing_bytes, page_locator=landing)
        except ValueError as exc:
            residuals.append(
                PLSourceAccountResidual(
                    residual_id=f"{account_id}:landing-parse:{publication.canonical}",
                    code="POLAND.ACCOUNT.REBUILD.LANDING_PARSE",
                    request_id=f"landing:{publication.canonical}",
                    locator=landing,
                    reason=str(exc),
                    blocking=False,
                )
            )
            links = ()
        for link in links:
            if is_official_publication_pdf_link(publication, link):
                request = build_official_pdf_request(publication, link)
                request_map[request.locator] = request
            else:
                residuals.append(
                    PLSourceAccountResidual(
                        residual_id=f"{account_id}:pdf-out-of-scope:{sha256(link.encode('utf-8')).hexdigest()[:20]}",
                        code="POLAND.JOURNAL.PDF_LINK_OUT_OF_SCOPE",
                        request_id=f"landing:{publication.canonical}:pdf",
                        locator=link,
                        reason="landing page PDF link is outside the exact publication path",
                        blocking=False,
                    )
                )

    for locator in all_locators:
        request = _request_for_root(locator)
        if request is not None:
            request_map[locator] = request

    observations: list[PLResponseObservation] = []
    fetched = 0
    missing = 0
    for locator, request in sorted(request_map.items()):
        observation, residual, present = _request_observation(archive, request, account_id=account_id)
        observations.append(observation)
        if present:
            fetched += 1
        else:
            missing += 1
            if residual is not None:
                residuals.append(residual)

    known_locators = set(request_map)
    unknown_locators = sum(
        1
        for locator in all_locators
        if locator not in known_locators and not locator.startswith("pl://source-account/")
    )
    if unknown_locators:
        residuals.append(
            PLSourceAccountResidual(
                residual_id=f"{account_id}:unknown-locators",
                code="POLAND.ACCOUNT.REBUILD.UNKNOWN_LOCATORS",
                request_id="rebuild:unknown-locators",
                locator="pl://source-account-rebuild/unknown-locators",
                reason=f"{unknown_locators} archive locators were outside the reconstructed request graph",
                blocking=False,
            )
        )

    openapi_payload = archive.get(build_openapi_request().locator)
    if not eli_openapi_hash:
        eli_openapi_hash = "sha256:" + sha256(openapi_payload or b"").hexdigest()
    publisher_payload = archive.get(build_publishers_request().locator)
    publisher_inventory_hash = "sha256:" + sha256(publisher_payload or b"").hexdigest()
    account = build_source_account(
        account_id=account_id,
        started_at=_now_iso(),
        completed_at=_now_iso(),
        eli_openapi_hash=eli_openapi_hash,
        publications=publications,
        observations=observations,
        residuals=residuals,
        publisher_inventory_hash=publisher_inventory_hash,
    )
    head_locator, manifest_locator = persist_source_account(account, archive)
    return PLSourceAccountRebuildReport(
        archive_path=archive_path,
        account=account,
        expected_requests=len(request_map),
        fetched_requests=fetched,
        missing_requests=missing,
        unknown_locators=unknown_locators,
        head_locator=head_locator,
        manifest_locator=manifest_locator,
    )


def rebuild_poland_source_account_farchive(
    path: Path = POLAND_DEFAULT_ARCHIVE,
    *,
    account_id: str = "rebuild",
) -> PLSourceAccountRebuildReport:
    from farchive import Farchive

    archive = Farchive(path)
    try:
        return rebuild_poland_source_account(archive, archive_path=str(path), account_id=account_id)
    finally:
        archive.close()


__all__ = [
    "PLSourceAccountRebuildReport",
    "POLAND_SOURCE_ACCOUNT_REBUILD_SCHEMA",
    "rebuild_poland_source_account",
    "rebuild_poland_source_account_farchive",
]
