#!/usr/bin/env python3
"""Fetch one bounded batch of exact official-journal PDFs into the Poland archive.

The source-complete replay benchmark selects amendment edges whose ELI
structure/HTML/API-PDF and official landing page are already archived.  This
command adds only the missing exact publication PDF links for a bounded number
of those sources.  It deliberately uses the ordinary rate-limited acquirer,
persists a separate immutable source-account head, and never promotes a PDF
or an account to replay authority.

The default is one worker.  A previous concurrent archive read/write race
produced a typed cache-read failure, so higher concurrency must be an explicit
operator choice after a dedicated archive integrity check.
"""

from __future__ import annotations

import argparse
from datetime import datetime, timezone
from hashlib import sha256
import json
from pathlib import Path
import sys
from collections.abc import Sequence
from typing import Final, Protocol, cast

from farchive import Farchive

_REPOSITORY_ROOT = Path(__file__).resolve().parents[1]
if str(_REPOSITORY_ROOT) not in sys.path:
    sys.path.insert(0, str(_REPOSITORY_ROOT))

from lawvm.poland.acquisition import (
    POLAND_DEFAULT_TIMEOUT_SECONDS,
    PLAcquisitionConfig,
    PLPolandAcquirer,
)
from lawvm.poland.eli_api import (
    PLApiResourceKind,
    PLApiParseError,
    build_act_resource_requests,
    build_official_pdf_request,
    discover_official_pdf_links,
    is_official_publication_pdf_link,
    official_journal_landing_locator,
)
from lawvm.poland.identifiers import PLPublicationRef
from lawvm.poland.source_accounts import (
    PLSourceAccountResidual,
    PLSourceAccountStatus,
    build_source_account,
    persist_source_account,
)
from lawvm.poland.source_manifestations import PLResponseObservation
from lawvm.poland.sources import (
    PolandActMetadata,
    PolandMetadataParseError,
    parse_poland_act_metadata_bytes,
)
from lawvm.substrate.canonical_json import JsonValue

from scripts.benchmark_poland_replay import select_replay_benchmark_candidates


POLAND_OFFICIAL_PDF_BATCH_SCHEMA: Final = "lawvm.poland.official_pdf_batch.v1"
_DETAIL_BASE: Final = "https://api.sejm.gov.pl/eli/acts/"


class _ArchiveProtocol(Protocol):
    def locators(self, pattern: str = "%") -> list[str]: ...

    def get(self, locator: str) -> bytes | None: ...

    def has(self, locator: str) -> bool: ...


class _ArchiveWriterProtocol(_ArchiveProtocol, Protocol):
    def store(
        self,
        locator: str,
        data: bytes,
        *,
        metadata: dict[str, str] | None = None,
    ) -> str: ...


class _SelectionError(ValueError):
    """A candidate cannot be selected without inventing a source lane."""


class _SelectedPublication:
    __slots__ = (
        "publication",
        "metadata",
        "landing_locator",
        "landing_bytes",
        "official_pdf_locator",
        "landing_links",
    )

    def __init__(
        self,
        *,
        publication: PLPublicationRef,
        metadata: PolandActMetadata,
        landing_locator: str,
        landing_bytes: bytes,
        official_pdf_locator: str,
        landing_links: tuple[str, ...],
    ) -> None:
        self.publication = publication
        self.metadata = metadata
        self.landing_locator = landing_locator
        self.landing_bytes = landing_bytes
        self.official_pdf_locator = official_pdf_locator
        self.landing_links = landing_links


def _now_iso() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat().replace(
        "+00:00", "Z"
    )


def _select_missing(
    archive: _ArchiveProtocol,
    *,
    max_publications: int,
) -> tuple[_SelectedPublication, ...]:
    if max_publications < 1:
        raise ValueError("max_publications must be positive")
    selected: list[_SelectedPublication] = []
    seen: set[str] = set()
    for candidate in select_replay_benchmark_candidates(archive):
        source_id = candidate.source_work_id
        if source_id in seen:
            continue
        detail_locator = _DETAIL_BASE + source_id
        detail_bytes = archive.get(detail_locator)
        if detail_bytes is None:
            continue
        try:
            metadata = parse_poland_act_metadata_bytes(detail_bytes)
        except PolandMetadataParseError:
            # The relation audit owns this source-pathology row.  It is not
            # safe to turn malformed metadata into a guessed publication.
            continue
        publication = PLPublicationRef.parse(metadata.act_id.canonical)
        try:
            landing_locator = official_journal_landing_locator(publication)
        except ValueError:
            continue
        landing_bytes = archive.get(landing_locator)
        if landing_bytes is None:
            continue
        try:
            landing_links = discover_official_pdf_links(
                landing_bytes,
                page_locator=landing_locator,
            )
        except PLApiParseError:
            continue
        exact_links = tuple(
            link
            for link in landing_links
            if is_official_publication_pdf_link(publication, link)
        )
        missing_links = tuple(link for link in exact_links if not archive.has(link))
        if not missing_links:
            continue
        selected.append(
            _SelectedPublication(
                publication=publication,
                metadata=metadata,
                landing_locator=landing_locator,
                landing_bytes=landing_bytes,
                official_pdf_locator=missing_links[0],
                landing_links=tuple(landing_links),
            )
        )
        seen.add(source_id)
        if len(selected) >= max_publications:
            break
    return tuple(selected)


def _out_of_scope_residual(
    *,
    account_id: str,
    landing_request_id: str,
    publication: PLPublicationRef,
    locator: str,
    ordinal: int,
) -> PLSourceAccountResidual:
    digest = sha256(locator.encode("utf-8")).hexdigest()[:20]
    return PLSourceAccountResidual(
        residual_id=f"{account_id}:pdf-out-of-scope:{publication.canonical}:{digest}:{ordinal}",
        code="POLAND.JOURNAL.PDF_LINK_OUT_OF_SCOPE",
        request_id=f"{landing_request_id}:pdf-link:{digest}",
        locator=locator,
        reason=(
            "landing page exposed a PDF outside the exact journal/year/position "
            "publication path"
        ),
        blocking=False,
    )


def acquire_poland_official_pdf_batch(
    archive_path: Path,
    *,
    out_path: Path,
    account_id: str,
    max_publications: int,
    workers: int = 1,
    min_interval_seconds: float = 0.75,
    retries: int = 2,
    timeout_seconds: float = POLAND_DEFAULT_TIMEOUT_SECONDS,
) -> dict[str, JsonValue]:
    """Fetch and persist one bounded exact-PDF batch."""

    started_at = _now_iso()
    with Farchive(archive_path, readonly=True) as archive:
        selected = _select_missing(
            cast(_ArchiveProtocol, archive),
            max_publications=max_publications,
        )
    if not selected:
        # An exhausted selector is a successful, auditable lane result rather
        # than an exception: zero candidate publications is the terminal
        # accounting state for this bounded source lane.  Persist an empty
        # complete account so the operator has a content-addressed receipt.
        account = build_source_account(
            account_id=account_id,
            started_at=started_at,
            completed_at=_now_iso(),
            eli_openapi_hash="sha256:official-pdf-batch-selection-v1",
            publisher_inventory_hash=(
                "sha256:closed-eli-replay-candidate-selection-v1"
            ),
            publications=(),
            observations=(),
            residuals=(),
            status=PLSourceAccountStatus.COMPLETE,
        )
        with Farchive(archive_path) as archive:
            head_locator, manifest_locator = persist_source_account(account, archive)
        report: dict[str, JsonValue] = {
            "schema": POLAND_OFFICIAL_PDF_BATCH_SCHEMA,
            "archive_path": str(archive_path),
            "account": account.to_jsonable(),
            "head_locator": head_locator,
            "manifest_locator": manifest_locator,
            "selected_publications": [],
            "fetched_pdf_count": 0,
            "residual_count": 0,
            "selection_exhausted": True,
            "replay_authorized": False,
        }
        out_path.parent.mkdir(parents=True, exist_ok=True)
        out_path.write_text(
            json.dumps(report, ensure_ascii=False, indent=2, sort_keys=True) + "\n",
            encoding="utf-8",
        )
        return report

    requests = tuple(
        build_official_pdf_request(
            row.publication,
            row.official_pdf_locator,
        )
        for row in selected
    )
    acquirer = PLPolandAcquirer(
        archive_path,
        config=PLAcquisitionConfig(
            workers=workers,
            min_interval_seconds=min_interval_seconds,
            retries=retries,
            timeout_seconds=timeout_seconds,
        ),
    )
    items = acquirer.fetch_requests(requests)
    acquirer.close_thread_archive()
    item_by_locator = {item.observation.locator: item for item in items}

    observations: list[PLResponseObservation] = []
    residuals: list[PLSourceAccountResidual] = []
    observed_at = _now_iso()
    with Farchive(archive_path, readonly=True) as archive:
        for row in selected:
            source_requests = build_act_resource_requests(
                row.publication,
                metadata=row.metadata,
            )
            detail_request = next(
                request
                for request in source_requests
                if request.kind is PLApiResourceKind.ACT_DETAIL
            )
            detail_bytes = archive.get(detail_request.locator)
            if detail_bytes is None:
                residuals.append(
                    PLSourceAccountResidual(
                        residual_id=(
                            f"{account_id}:detail-cache-missing:"
                            f"{row.publication.canonical}"
                        ),
                        code="POLAND.OFFICIAL_PDF.DETAIL_CACHE_MISSING",
                        request_id=detail_request.request_id,
                        locator=detail_request.locator,
                        reason=(
                            "selected publication detail disappeared before the "
                            "bounded account was persisted"
                        ),
                        blocking=True,
                    )
                )
            else:
                observations.append(
                    PLResponseObservation.fetched(
                        detail_request,
                        detail_bytes,
                        observed_at=observed_at,
                        http_status=200,
                        cache_hit=True,
                    )
                )
            landing_request = next(
                request
                for request in source_requests
                if request.kind is PLApiResourceKind.OFFICIAL_JOURNAL_LANDING
            )
            observations.append(
                PLResponseObservation.fetched(
                    landing_request,
                    row.landing_bytes,
                    observed_at=observed_at,
                    http_status=200,
                    cache_hit=True,
                )
            )
            for ordinal, link in enumerate(row.landing_links):
                if not is_official_publication_pdf_link(row.publication, link):
                    residuals.append(
                        _out_of_scope_residual(
                            account_id=account_id,
                            landing_request_id=landing_request.request_id,
                            publication=row.publication,
                            locator=link,
                            ordinal=ordinal,
                        )
                    )
            item = item_by_locator[row.official_pdf_locator]
            observations.append(item.observation)
            if item.residual is not None:
                residuals.append(item.residual)

    account = build_source_account(
        account_id=account_id,
        started_at=started_at,
        completed_at=_now_iso(),
        eli_openapi_hash="sha256:official-pdf-batch-selection-v1",
        publisher_inventory_hash="sha256:closed-eli-replay-candidate-selection-v1",
        publications=(row.publication for row in selected),
        observations=observations,
        residuals=residuals,
    )
    with Farchive(archive_path) as archive:
        head_locator, manifest_locator = persist_source_account(account, archive)
    report: dict[str, JsonValue] = {
        "schema": POLAND_OFFICIAL_PDF_BATCH_SCHEMA,
        "archive_path": str(archive_path),
        "account": account.to_jsonable(),
        "head_locator": head_locator,
        "manifest_locator": manifest_locator,
        "selected_publications": [row.publication.canonical for row in selected],
        "fetched_pdf_count": sum(
            item.payload is not None for item in items
        ),
        "residual_count": len(residuals),
        "replay_authorized": False,
    }
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(
        json.dumps(report, ensure_ascii=False, indent=2, sort_keys=True) + "\n",
        encoding="utf-8",
    )
    return report


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--archive", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--account-id", required=True)
    parser.add_argument("--max-publications", type=int, default=50)
    parser.add_argument("--workers", type=int, default=1)
    parser.add_argument("--min-interval", type=float, default=0.75)
    parser.add_argument("--retries", type=int, default=2)
    parser.add_argument(
        "--timeout",
        type=float,
        default=POLAND_DEFAULT_TIMEOUT_SECONDS,
    )
    args = parser.parse_args()
    report = acquire_poland_official_pdf_batch(
        args.archive,
        out_path=args.out,
        account_id=args.account_id,
        max_publications=args.max_publications,
        workers=args.workers,
        min_interval_seconds=args.min_interval,
        retries=args.retries,
        timeout_seconds=args.timeout,
    )
    print(
        json.dumps(
            {
                "account_id": args.account_id,
                "selected": len(
                    cast(Sequence[JsonValue], report["selected_publications"])
                ),
                "fetched_pdf_count": report["fetched_pdf_count"],
                "residual_count": report["residual_count"],
                "head_locator": report["head_locator"],
                "manifest_locator": report["manifest_locator"],
                "out": str(args.out),
            },
            ensure_ascii=False,
            sort_keys=True,
        )
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
