"""Bounded acquisition of official Polish consolidated-checkpoint lanes.

The checkpoint index identifies a notice/target relation; it does not make
the notice HTML, structure JSON, PDF, or T/U attachment bytes appear.  This
module plans those exact manifestations from the archived notice metadata and
executes only a bounded batch through the ordinary ELI acquirer.  Missing,
ambiguous, deferred, and failed lanes remain typed source/evidence rows.  No
carrier in this module can authorize replay.
"""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass
from enum import StrEnum
from hashlib import sha256
from pathlib import Path
from typing import Protocol
from urllib.parse import quote

from lawvm.poland.acquisition import PLAcquisitionItem
from lawvm.poland.checkpoints import (
    PLCheckpointDisposition,
    PLConsolidatedCheckpointCandidate,
    index_poland_checkpoints,
)
from lawvm.poland.eli_api import PLApiResourceKind, PLResourceRequest
from lawvm.poland.identifiers import PLPublicationRef, PLSourceManifestationKind
from lawvm.poland.source_manifestations import PLObservationStatus, PLResponseObservation
from lawvm.poland.sources import PolandMetadataParseError, parse_poland_act_metadata_bytes
from lawvm.poland.storage import poland_storage_class
from lawvm.substrate.canonical_json import JsonValue, canonical_json_bytes


POLAND_CHECKPOINT_ACQUISITION_SCHEMA = "lawvm.poland.checkpoint_acquisition.v1"
POLAND_CHECKPOINT_ACQUISITION_PREFIX = "pl://checkpoint-acquisition/"
_CHECKPOINT_ATTACHMENT_CODES = frozenset({"T", "U"})


class PLCheckpointAcquisitionArchive(Protocol):
    def has(self, locator: str) -> bool: ...

    def get(self, locator: str) -> bytes | None: ...


class PLCheckpointAcquisitionArchiveWriter(Protocol):
    def store(
        self,
        locator: str,
        data: bytes,
        *,
        storage_class: str | None = None,
        metadata: dict[str, str] | None = None,
    ) -> str: ...


class PLCheckpointAcquisitionFetcher(Protocol):
    def fetch_requests(
        self,
        requests: Iterable[PLResourceRequest],
    ) -> tuple[PLAcquisitionItem, ...]: ...


class PLCheckpointAcquisitionDisposition(StrEnum):
    COMPLETE = "complete"
    PARTIAL = "partial"
    BLOCKED = "blocked"


@dataclass(frozen=True, slots=True)
class PLCheckpointAcquisitionResidual:
    """One source-lane gap owned by a checkpoint candidate."""

    notice_publication_id: str
    target_publication_id: str
    locator: str
    rule_id: str
    reason: str
    snippet: str = ""
    blocking: bool = True

    def __post_init__(self) -> None:
        for name, value in (
            ("notice_publication_id", self.notice_publication_id),
            ("target_publication_id", self.target_publication_id),
            ("locator", self.locator),
            ("rule_id", self.rule_id),
            ("reason", self.reason),
        ):
            if not value:
                raise ValueError(f"PLCheckpointAcquisitionResidual.{name} is required")
        object.__setattr__(self, "reason", self.reason[:400])
        object.__setattr__(self, "snippet", self.snippet[:400])

    def to_jsonable(self) -> dict[str, JsonValue]:
        return {
            "schema": "lawvm.poland.checkpoint_acquisition_residual.v1",
            "notice_publication_id": self.notice_publication_id,
            "target_publication_id": self.target_publication_id,
            "locator": self.locator,
            "rule_id": self.rule_id,
            "reason": self.reason,
            "snippet": self.snippet,
            "blocking": self.blocking,
            "replay_authorized": False,
        }


@dataclass(frozen=True, slots=True)
class PLCheckpointAcquisitionPlan:
    """Exact missing/present lanes for a selected candidate set."""

    candidates: tuple[PLConsolidatedCheckpointCandidate, ...]
    requests: tuple[PLResourceRequest, ...]
    already_present: tuple[PLResourceRequest, ...]
    residuals: tuple[PLCheckpointAcquisitionResidual, ...]

    def __post_init__(self) -> None:
        object.__setattr__(self, "candidates", tuple(self.candidates))
        object.__setattr__(self, "requests", tuple(self.requests))
        object.__setattr__(self, "already_present", tuple(self.already_present))
        object.__setattr__(self, "residuals", tuple(self.residuals))
        request_ids = [request.request_id for request in (*self.requests, *self.already_present)]
        if len(request_ids) != len(set(request_ids)):
            raise ValueError("checkpoint acquisition request ids must be unique")
        if set(request.request_id for request in self.requests) & set(
            request.request_id for request in self.already_present
        ):
            raise ValueError("checkpoint acquisition request cannot be both missing and present")

    @property
    def candidate_count(self) -> int:
        return len(self.candidates)

    def to_jsonable(self) -> dict[str, JsonValue]:
        return {
            "schema": "lawvm.poland.checkpoint_acquisition_plan.v1",
            "candidates": [candidate.to_jsonable() for candidate in self.candidates],
            "requests": [request.to_jsonable() for request in self.requests],
            "already_present": [request.to_jsonable() for request in self.already_present],
            "residuals": [residual.to_jsonable() for residual in self.residuals],
            "replay_authorized": False,
        }


@dataclass(frozen=True, slots=True)
class PLCheckpointAcquisitionExecutionReport:
    """Complete account for one bounded checkpoint acquisition batch."""

    plan: PLCheckpointAcquisitionPlan
    attempted_request_ids: tuple[str, ...]
    deferred_request_ids: tuple[str, ...]
    fetched_request_ids: tuple[str, ...]
    failed_request_ids: tuple[str, ...]
    observations: tuple[PLResponseObservation, ...]
    residuals: tuple[PLCheckpointAcquisitionResidual, ...]
    disposition: PLCheckpointAcquisitionDisposition
    max_requests: int | None = None
    replay_authorized: bool = False

    def __post_init__(self) -> None:
        object.__setattr__(self, "attempted_request_ids", tuple(self.attempted_request_ids))
        object.__setattr__(self, "deferred_request_ids", tuple(self.deferred_request_ids))
        object.__setattr__(self, "fetched_request_ids", tuple(self.fetched_request_ids))
        object.__setattr__(self, "failed_request_ids", tuple(self.failed_request_ids))
        object.__setattr__(self, "observations", tuple(self.observations))
        object.__setattr__(self, "residuals", tuple(self.residuals))
        if self.max_requests is not None and self.max_requests < 1:
            raise ValueError("checkpoint acquisition max_requests must be positive")
        attempted = set(self.attempted_request_ids)
        deferred = set(self.deferred_request_ids)
        if attempted & deferred:
            raise ValueError("checkpoint acquisition attempted and deferred ids overlap")
        if not set(self.fetched_request_ids) <= attempted:
            raise ValueError("fetched checkpoint requests must have been attempted")
        if not set(self.failed_request_ids) <= attempted:
            raise ValueError("failed checkpoint requests must have been attempted")
        if set(self.fetched_request_ids) & set(self.failed_request_ids):
            raise ValueError("checkpoint request cannot be both fetched and failed")
        observation_ids = [observation.observation_id for observation in self.observations]
        if len(observation_ids) != len(set(observation_ids)):
            raise ValueError("checkpoint acquisition observations must be unique")
        if self.replay_authorized:
            raise ValueError("checkpoint acquisition cannot authorize replay")

    @property
    def remaining_request_ids(self) -> tuple[str, ...]:
        return tuple(dict.fromkeys((*self.deferred_request_ids, *self.failed_request_ids)))

    def to_jsonable(self) -> dict[str, JsonValue]:
        return {
            "schema": POLAND_CHECKPOINT_ACQUISITION_SCHEMA,
            "plan": self.plan.to_jsonable(),
            "attempted_request_ids": list(self.attempted_request_ids),
            "deferred_request_ids": list(self.deferred_request_ids),
            "fetched_request_ids": list(self.fetched_request_ids),
            "failed_request_ids": list(self.failed_request_ids),
            "remaining_request_ids": list(self.remaining_request_ids),
            "observations": [observation.to_jsonable() for observation in self.observations],
            "residuals": [residual.to_jsonable() for residual in self.residuals],
            "disposition": self.disposition.value,
            "max_requests": self.max_requests,
            "replay_authorized": False,
        }


def _request(
    candidate: PLConsolidatedCheckpointCandidate,
    *,
    kind: PLApiResourceKind,
    locator: str,
    source_kind: PLSourceManifestationKind,
    media_type: str,
    lane: str,
    required: bool = False,
    text_type_code: str = "",
    file_name: str = "",
) -> PLResourceRequest:
    publication = PLPublicationRef.parse(candidate.notice_publication_id)
    request_id = (
        f"checkpoint:{candidate.notice_publication_id}->{candidate.target_publication_id}:"
        f"{lane}"
    )
    return PLResourceRequest(
        request_id=request_id,
        publication=publication,
        kind=kind,
        locator=locator,
        required=required,
        source_kind=source_kind,
        media_type=media_type,
        text_type_code=text_type_code,
        file_name=file_name,
    )


def _api_file_locator(base: str, text_type_code: str, file_name: str) -> str:
    return f"{base}/text/{quote(text_type_code, safe='')}/{quote(file_name, safe='')}"


def _residual(
    candidate: PLConsolidatedCheckpointCandidate,
    locator: str,
    rule_id: str,
    reason: str,
    *,
    snippet: str = "",
    blocking: bool = True,
) -> PLCheckpointAcquisitionResidual:
    return PLCheckpointAcquisitionResidual(
        notice_publication_id=candidate.notice_publication_id,
        target_publication_id=candidate.target_publication_id,
        locator=locator,
        rule_id=rule_id,
        reason=reason,
        snippet=snippet,
        blocking=blocking,
    )


def _candidate_requests(
    archive: PLCheckpointAcquisitionArchive,
    candidate: PLConsolidatedCheckpointCandidate,
) -> tuple[tuple[PLResourceRequest, ...], tuple[PLCheckpointAcquisitionResidual, ...]]:
    """Build source-lane requests from one archived notice metadata row."""

    if candidate.disposition is not PLCheckpointDisposition.CANDIDATE_PENDING_PREAMBLE:
        return (), (
            _residual(
                candidate,
                candidate.notice_metadata_locator,
                "POLAND.CHECKPOINT.CANDIDATE_NOT_ACQUISITION_ELIGIBLE",
                "only target-present candidates with a legal-status date enter manifestation acquisition",
                blocking=False,
            ),
        )
    if not candidate.target_present:
        return (), (
            _residual(
                candidate,
                candidate.notice_metadata_locator,
                "POLAND.CHECKPOINT.TARGET_NOT_PRESENT",
                "checkpoint target is absent from the indexed archive; acquisition cannot infer a target",
            ),
        )

    try:
        PLPublicationRef.parse(candidate.notice_publication_id)
    except (TypeError, ValueError) as exc:
        return (), (
            _residual(
                candidate,
                candidate.notice_metadata_locator,
                "POLAND.CHECKPOINT.NOTICE_ID_INVALID",
                str(exc),
                snippet=candidate.notice_publication_id,
            ),
        )

    payload = archive.get(candidate.notice_metadata_locator)
    if payload is None:
        return (), (
            _residual(
                candidate,
                candidate.notice_metadata_locator,
                "POLAND.CHECKPOINT.NOTICE_DETAIL_MISSING",
                "indexed checkpoint notice metadata is absent from the archive",
            ),
        )
    try:
        metadata = parse_poland_act_metadata_bytes(payload)
    except PolandMetadataParseError as exc:
        return (), (
            _residual(
                candidate,
                candidate.notice_metadata_locator,
                exc.rule_id,
                exc.reason,
                snippet=exc.snippet,
            ),
        )
    if metadata.act_id.canonical != candidate.notice_publication_id:
        return (), (
            _residual(
                candidate,
                candidate.notice_metadata_locator,
                "POLAND.CHECKPOINT.NOTICE_ID_MISMATCH",
                "notice metadata identity does not match the candidate publication id",
                snippet=f"candidate={candidate.notice_publication_id}; metadata={metadata.act_id.canonical}",
            ),
        )
    if not any(
        reference.category == "Tekst jednolity dla aktu"
        and reference.target_id == candidate.target_publication_id
        for reference in metadata.references
    ):
        return (), (
            _residual(
                candidate,
                candidate.notice_metadata_locator,
                "POLAND.CHECKPOINT.TARGET_RELATION_MISSING",
                "notice metadata does not confirm the indexed consolidated-text target",
                snippet=candidate.target_publication_id,
            ),
        )

    base = candidate.notice_metadata_locator
    requests = [
        _request(
            candidate,
            kind=PLApiResourceKind.TEXT_HTML,
            locator=candidate.notice_html_locator,
            source_kind=PLSourceManifestationKind.OFFICIAL_CONSOLIDATED_NOTICE,
            media_type="text/html",
            lane="notice-html:eli-web",
        ),
        _request(
            candidate,
            kind=PLApiResourceKind.TEXT_HTML,
            locator=f"{base}/text.html",
            source_kind=PLSourceManifestationKind.OFFICIAL_CONSOLIDATED_NOTICE,
            media_type="text/html",
            lane="notice-html:api-text",
        ),
        _request(
            candidate,
            kind=PLApiResourceKind.TEXT_HTML,
            locator=f"{base}/text/H/text.html",
            source_kind=PLSourceManifestationKind.OFFICIAL_CONSOLIDATED_NOTICE,
            media_type="text/html",
            lane="notice-html:api-text-H",
        ),
        _request(
            candidate,
            kind=PLApiResourceKind.TEXT_PDF,
            locator=candidate.notice_pdf_locator,
            source_kind=PLSourceManifestationKind.OFFICIAL_CONSOLIDATED_NOTICE,
            media_type="application/pdf",
            lane="notice-pdf:eli-web",
        ),
        _request(
            candidate,
            kind=PLApiResourceKind.TEXT_PDF,
            locator=f"{base}/text.pdf",
            source_kind=PLSourceManifestationKind.OFFICIAL_CONSOLIDATED_NOTICE,
            media_type="application/pdf",
            lane="notice-pdf:api-text",
        ),
        _request(
            candidate,
            kind=PLApiResourceKind.STRUCTURE_JSON,
            locator=f"{base}/struct",
            source_kind=PLSourceManifestationKind.ELI_STRUCTURE_JSON,
            media_type="application/json",
            lane="notice-structure:api",
        ),
    ]
    for text in metadata.texts:
        if text.kind.upper() not in _CHECKPOINT_ATTACHMENT_CODES:
            continue
        requests.append(
            _request(
                candidate,
                kind=PLApiResourceKind.TEXT_FILE,
                locator=_api_file_locator(base, text.kind, text.file_name),
                source_kind=PLSourceManifestationKind.OFFICIAL_CONSOLIDATED_ATTACHMENT,
                media_type="application/octet-stream",
                lane=f"attachment:{text.kind}:{text.file_name}",
                text_type_code=text.kind,
                file_name=text.file_name,
            )
        )
    return tuple(requests), ()


def plan_poland_checkpoint_acquisition(
    archive: PLCheckpointAcquisitionArchive,
    candidates: Iterable[PLConsolidatedCheckpointCandidate],
) -> PLCheckpointAcquisitionPlan:
    """Plan every absent manifestation for the supplied checkpoint rows."""

    selected = tuple(
        sorted(
            candidates,
            key=lambda candidate: (
                candidate.notice_publication_id,
                candidate.target_publication_id,
            ),
        )
    )
    requests_by_id: dict[str, PLResourceRequest] = {}
    residuals: list[PLCheckpointAcquisitionResidual] = []
    for candidate in selected:
        candidate_requests, candidate_residuals = _candidate_requests(archive, candidate)
        residuals.extend(candidate_residuals)
        for request in candidate_requests:
            previous = requests_by_id.get(request.request_id)
            if previous is not None and previous != request:
                residuals.append(
                    _residual(
                        candidate,
                        request.locator,
                        "POLAND.CHECKPOINT.REQUEST_ID_CONFLICT",
                        "two checkpoint rows produced different definitions for one request id",
                        snippet=request.request_id,
                    )
                )
                continue
            requests_by_id[request.request_id] = request

    missing: list[PLResourceRequest] = []
    present: list[PLResourceRequest] = []
    for request in sorted(requests_by_id.values(), key=lambda row: row.request_id):
        if archive.has(request.locator):
            present.append(request)
        else:
            missing.append(request)
    return PLCheckpointAcquisitionPlan(
        candidates=selected,
        requests=tuple(missing),
        already_present=tuple(present),
        residuals=tuple(residuals),
    )


def plan_poland_checkpoint_acquisition_farchive(
    path: Path,
    candidates: Iterable[PLConsolidatedCheckpointCandidate] | None = None,
) -> PLCheckpointAcquisitionPlan:
    """Plan checkpoint lanes from a read-only Farchive account."""

    from farchive import Farchive

    with Farchive(path, readonly=True) as archive:
        if candidates is None:
            index = index_poland_checkpoints(archive, archive_path=str(path))
            selected = index.candidates
        else:
            selected = tuple(candidates)
        return plan_poland_checkpoint_acquisition(archive, selected)


def _fetch_residual(
    request: PLResourceRequest,
    observation: PLResponseObservation,
    *,
    reason: str,
    rule_id: str,
) -> PLCheckpointAcquisitionResidual:
    publication_id = (
        observation.publication.canonical
        if observation.publication is not None
        else "<unknown-notice>"
    )
    target_id = request.request_id.split("->", 1)[1].split(":", 1)[0] if "->" in request.request_id else "<unknown-target>"
    return PLCheckpointAcquisitionResidual(
        notice_publication_id=publication_id,
        target_publication_id=target_id,
        locator=request.locator,
        rule_id=rule_id,
        reason=reason,
        snippet=observation.bounded_preview or observation.failure_reason,
        blocking=request.required,
    )


def execute_poland_checkpoint_acquisition(
    plan: PLCheckpointAcquisitionPlan,
    *,
    fetcher: PLCheckpointAcquisitionFetcher,
    max_requests: int | None = None,
) -> PLCheckpointAcquisitionExecutionReport:
    """Fetch one bounded batch while conserving all planned request lanes."""

    if max_requests is not None and max_requests < 1:
        raise ValueError("checkpoint acquisition max_requests must be positive")
    attempted_requests = (
        plan.requests if max_requests is None else plan.requests[:max_requests]
    )
    deferred_requests = (
        () if max_requests is None else plan.requests[max_requests:]
    )
    attempted_ids = tuple(request.request_id for request in attempted_requests)
    deferred_ids = tuple(request.request_id for request in deferred_requests)
    execution_residuals = list(plan.residuals)
    if deferred_requests:
        execution_residuals.append(
            PLCheckpointAcquisitionResidual(
                notice_publication_id="<checkpoint-acquisition>",
                target_publication_id="<deferred>",
                locator="pl://checkpoint-acquisition/deferred",
                rule_id="POLAND.CHECKPOINT.REQUEST_BUDGET",
                reason=(
                    f"bounded checkpoint acquisition deferred {len(deferred_requests)} request(s); "
                    "rerun with an explicit larger budget"
                ),
                snippet=",".join(deferred_ids[:3]),
                blocking=False,
            )
        )

    items = tuple(fetcher.fetch_requests(attempted_requests))
    request_by_id = {request.request_id: request for request in attempted_requests}
    seen_ids: set[str] = set()
    observations: list[PLResponseObservation] = []
    fetched_ids: list[str] = []
    failed_ids: list[str] = []
    for item in items:
        request_id = item.observation.request_id
        request = request_by_id.get(request_id)
        if request is None:
            execution_residuals.append(
                PLCheckpointAcquisitionResidual(
                    notice_publication_id="<checkpoint-acquisition>",
                    target_publication_id="<unexpected>",
                    locator=item.observation.locator,
                    rule_id="POLAND.CHECKPOINT.UNEXPECTED_FETCH_RESULT",
                    reason="fetcher returned a terminal observation for an unplanned request",
                    snippet=request_id,
                )
            )
            continue
        if request_id in seen_ids:
            execution_residuals.append(
                _fetch_residual(
                    request,
                    item.observation,
                    reason="fetcher returned more than one terminal result for a request",
                    rule_id="POLAND.CHECKPOINT.DUPLICATE_FETCH_RESULT",
                )
            )
            continue
        seen_ids.add(request_id)
        observations.append(item.observation)
        if item.observation.status is PLObservationStatus.FETCHED and item.payload is not None:
            fetched_ids.append(request_id)
            continue
        failed_ids.append(request_id)
        if item.residual is not None:
            execution_residuals.append(
                _fetch_residual(
                    request,
                    item.observation,
                    reason=item.residual.reason,
                    rule_id=item.residual.code,
                )
            )
        else:
            execution_residuals.append(
                _fetch_residual(
                    request,
                    item.observation,
                    reason="fetcher returned a failed observation without a typed residual",
                    rule_id="POLAND.CHECKPOINT.FETCH_RESIDUAL_MISSING",
                )
            )

    for request in attempted_requests:
        if request.request_id not in seen_ids:
            failed_ids.append(request.request_id)
            execution_residuals.append(
                PLCheckpointAcquisitionResidual(
                    notice_publication_id=request.publication.canonical if request.publication else "<unknown-notice>",
                    target_publication_id=(
                        request.request_id.split("->", 1)[1].split(":", 1)[0]
                        if "->" in request.request_id
                        else "<unknown-target>"
                    ),
                    locator=request.locator,
                    rule_id="POLAND.CHECKPOINT.FETCH_RESULT_MISSING",
                    reason="fetcher returned no terminal result for an attempted request",
                )
            )

    blocking = any(residual.blocking for residual in execution_residuals)
    success = bool(fetched_ids or plan.already_present)
    if deferred_requests or failed_ids or (blocking and success):
        disposition = PLCheckpointAcquisitionDisposition.PARTIAL
    elif blocking:
        disposition = PLCheckpointAcquisitionDisposition.BLOCKED
    else:
        disposition = PLCheckpointAcquisitionDisposition.COMPLETE
    return PLCheckpointAcquisitionExecutionReport(
        plan=plan,
        attempted_request_ids=attempted_ids,
        deferred_request_ids=deferred_ids,
        fetched_request_ids=tuple(fetched_ids),
        failed_request_ids=tuple(failed_ids),
        observations=tuple(observations),
        residuals=tuple(execution_residuals),
        disposition=disposition,
        max_requests=max_requests,
    )


def execute_poland_checkpoint_acquisition_farchive(
    path: Path,
    *,
    fetcher: PLCheckpointAcquisitionFetcher,
    candidates: Iterable[PLConsolidatedCheckpointCandidate] | None = None,
    max_requests: int | None = None,
) -> PLCheckpointAcquisitionExecutionReport:
    plan = plan_poland_checkpoint_acquisition_farchive(path, candidates)
    return execute_poland_checkpoint_acquisition(
        plan,
        fetcher=fetcher,
        max_requests=max_requests,
    )


def persist_poland_checkpoint_acquisition_report(
    report: PLCheckpointAcquisitionExecutionReport,
    archive: PLCheckpointAcquisitionArchiveWriter,
    *,
    account_id: str,
) -> str:
    """Persist one content-addressed checkpoint acquisition account."""

    if not account_id.strip():
        raise ValueError("checkpoint acquisition account_id must be non-empty")
    payload = canonical_json_bytes(report.to_jsonable())
    digest = sha256(payload).hexdigest()
    locator = f"{POLAND_CHECKPOINT_ACQUISITION_PREFIX}{account_id}/{digest}.json"
    archive.store(
        locator,
        payload,
        storage_class=poland_storage_class(payload),
        metadata={
            "schema": POLAND_CHECKPOINT_ACQUISITION_SCHEMA,
            "kind": "checkpoint_acquisition_report",
            "account_id": account_id,
            "digest": digest,
            "replay_authorized": "false",
        },
    )
    return locator


__all__ = [
    "PLCheckpointAcquisitionArchive",
    "PLCheckpointAcquisitionArchiveWriter",
    "PLCheckpointAcquisitionDisposition",
    "PLCheckpointAcquisitionExecutionReport",
    "PLCheckpointAcquisitionFetcher",
    "PLCheckpointAcquisitionPlan",
    "PLCheckpointAcquisitionResidual",
    "POLAND_CHECKPOINT_ACQUISITION_PREFIX",
    "POLAND_CHECKPOINT_ACQUISITION_SCHEMA",
    "execute_poland_checkpoint_acquisition",
    "execute_poland_checkpoint_acquisition_farchive",
    "persist_poland_checkpoint_acquisition_report",
    "plan_poland_checkpoint_acquisition",
    "plan_poland_checkpoint_acquisition_farchive",
]
