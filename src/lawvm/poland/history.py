"""Source-history closure planning for the Polish ELI relation graph.

The relation graph is useful for finding the source publications needed to
replay a target, but a relation is not itself an amendment operation.  This
module turns relation rows whose target is outside the current source account
into explicit, phase-one acquisition requests.  Invalid or non-publication
targets stay as typed residuals; no target is fabricated and no replay state is
changed.
"""

from __future__ import annotations

import re
from collections import Counter
from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from enum import StrEnum
from hashlib import sha256
from pathlib import Path
from typing import Protocol

from lawvm.poland.acquisition import PLAcquisitionItem
from lawvm.poland.eli_api import (
    PLApiResourceKind,
    PLResourceRequest,
    build_act_resource_requests,
)
from lawvm.poland.identifiers import PLPublicationRef
from lawvm.poland.sources import (
    PolandActMetadata,
    PolandActReference,
    PolandMetadataParseError,
    parse_poland_act_metadata_bytes,
)
from lawvm.poland.storage import poland_storage_class
from lawvm.substrate.canonical_json import JsonValue, canonical_json_bytes


POLAND_HISTORY_SCHEMA = "lawvm.poland.history_closure.v1"
POLAND_HISTORY_ACCOUNT_PREFIX = "pl://history-closure/"
_DETAIL_RE = re.compile(
    r"^https://api\.sejm\.gov\.pl/eli/acts/[A-Z][A-Z0-9_-]*/[0-9]{4}/[0-9]+$"
)


class PLHistoryClosureDisposition(StrEnum):
    """Terminal classification for one selected relation edge."""

    PRESENT = "target_present"
    MISSING_REQUEST_PLANNED = "target_missing_request_planned"
    INVALID_TARGET = "invalid_target_publication_id"


class PLHistoryClosureExecutionDisposition(StrEnum):
    """Terminal disposition of a bounded source-history execution."""

    COMPLETE = "complete"
    PARTIAL = "partial"
    BLOCKED = "blocked"


@dataclass(frozen=True, slots=True)
class PLHistoryClosureResidual:
    """A relation edge that cannot yet produce a publication request."""

    source_publication_id: str
    category: str
    target_publication_id: str
    rule_id: str
    reason: str
    snippet: str = ""

    def __post_init__(self) -> None:
        for name, value in (
            ("source_publication_id", self.source_publication_id),
            ("category", self.category),
            ("target_publication_id", self.target_publication_id),
            ("rule_id", self.rule_id),
            ("reason", self.reason),
        ):
            if not value:
                raise ValueError(f"PLHistoryClosureResidual.{name} is required")
        object.__setattr__(self, "reason", self.reason[:400])
        object.__setattr__(self, "snippet", self.snippet[:400])

    def to_jsonable(self) -> dict[str, JsonValue]:
        return {
            "schema": "lawvm.poland.history_closure_residual.v1",
            "source_publication_id": self.source_publication_id,
            "category": self.category,
            "target_publication_id": self.target_publication_id,
            "rule_id": self.rule_id,
            "reason": self.reason,
            "snippet": self.snippet,
            "replay_authorized": False,
        }


@dataclass(frozen=True, slots=True)
class PLHistoryClosureRow:
    """One relation edge and its source-account closure decision."""

    source_publication_id: str
    category: str
    target_publication_id: str
    relation_date: str
    article: str
    target_present: bool
    disposition: PLHistoryClosureDisposition
    request_ids: tuple[str, ...]
    rule_id: str

    def __post_init__(self) -> None:
        for name, value in (
            ("source_publication_id", self.source_publication_id),
            ("category", self.category),
            ("target_publication_id", self.target_publication_id),
            ("rule_id", self.rule_id),
        ):
            if not value:
                raise ValueError(f"PLHistoryClosureRow.{name} is required")
        if self.target_present and self.disposition is not PLHistoryClosureDisposition.PRESENT:
            raise ValueError("present history row must use PRESENT disposition")
        if self.disposition is PLHistoryClosureDisposition.PRESENT and self.request_ids:
            raise ValueError("present history row cannot carry acquisition requests")
        if self.disposition is PLHistoryClosureDisposition.MISSING_REQUEST_PLANNED and not self.request_ids:
            raise ValueError("missing history row must carry planned request ids")
        object.__setattr__(self, "request_ids", tuple(self.request_ids))

    def to_jsonable(self) -> dict[str, JsonValue]:
        return {
            "schema": "lawvm.poland.history_closure_row.v1",
            "source_publication_id": self.source_publication_id,
            "category": self.category,
            "target_publication_id": self.target_publication_id,
            "relation_date": self.relation_date,
            "article": self.article,
            "target_present": self.target_present,
            "disposition": self.disposition.value,
            "request_ids": list(self.request_ids),
            "rule_id": self.rule_id,
            "replay_authorized": False,
        }


@dataclass(frozen=True, slots=True)
class PLHistoryClosureReport:
    """Complete source-history request account for one metadata slice."""

    known_publication_ids: tuple[str, ...]
    selected_categories: tuple[str, ...]
    rows: tuple[PLHistoryClosureRow, ...]
    requests: tuple[PLResourceRequest, ...]
    residuals: tuple[PLHistoryClosureResidual, ...]
    disposition_counts: tuple[tuple[str, int], ...]
    replay_authorized: bool = False

    def __post_init__(self) -> None:
        object.__setattr__(self, "known_publication_ids", tuple(self.known_publication_ids))
        object.__setattr__(self, "selected_categories", tuple(self.selected_categories))
        object.__setattr__(self, "rows", tuple(self.rows))
        object.__setattr__(self, "requests", tuple(self.requests))
        object.__setattr__(self, "residuals", tuple(self.residuals))
        object.__setattr__(self, "disposition_counts", tuple(self.disposition_counts))
        if self.replay_authorized:
            raise ValueError("history closure reports cannot authorize replay")
        request_ids = [request.request_id for request in self.requests]
        if len(request_ids) != len(set(request_ids)):
            raise ValueError("history closure requests must have unique request ids")

    def to_jsonable(self) -> dict[str, JsonValue]:
        return {
            "schema": POLAND_HISTORY_SCHEMA,
            "known_publication_ids": list(self.known_publication_ids),
            "selected_categories": list(self.selected_categories),
            "rows": [row.to_jsonable() for row in self.rows],
            "requests": [request.to_jsonable() for request in self.requests],
            "residuals": [residual.to_jsonable() for residual in self.residuals],
            "disposition_counts": [
                {"disposition": disposition, "count": count}
                for disposition, count in self.disposition_counts
            ],
            "replay_authorized": False,
        }


class PLHistoryClosureFetcher(Protocol):
    """The phase-one ELI acquisition seam consumed by recursive closure."""

    def fetch_requests(
        self,
        requests: Iterable[PLResourceRequest],
    ) -> Sequence[PLAcquisitionItem]: ...


@dataclass(frozen=True, slots=True)
class PLHistoryClosureExecutionRound:
    """One bounded request/fetch/metadata-discovery round."""

    round_index: int
    request_ids: tuple[str, ...]
    fetched_request_ids: tuple[str, ...]
    discovered_publication_ids: tuple[str, ...]
    residuals: tuple[PLHistoryClosureResidual, ...]
    deferred_request_ids: tuple[str, ...] = ()

    def __post_init__(self) -> None:
        if self.round_index < 1:
            raise ValueError("history closure round_index must be positive")
        object.__setattr__(self, "request_ids", tuple(self.request_ids))
        object.__setattr__(self, "fetched_request_ids", tuple(self.fetched_request_ids))
        object.__setattr__(self, "discovered_publication_ids", tuple(self.discovered_publication_ids))
        object.__setattr__(self, "residuals", tuple(self.residuals))
        object.__setattr__(self, "deferred_request_ids", tuple(self.deferred_request_ids))
        if len(self.fetched_request_ids) > len(self.request_ids):
            raise ValueError("history closure fetched rows exceed planned rows")
        request_ids = set(self.request_ids)
        if request_ids.intersection(self.deferred_request_ids):
            raise ValueError("history closure request cannot be both attempted and deferred")

    def to_jsonable(self) -> dict[str, JsonValue]:
        return {
            "schema": "lawvm.poland.history_closure_execution_round.v1",
            "round_index": self.round_index,
            "request_ids": list(self.request_ids),
            "fetched_request_ids": list(self.fetched_request_ids),
            "discovered_publication_ids": list(self.discovered_publication_ids),
            "residuals": [residual.to_jsonable() for residual in self.residuals],
            "deferred_request_ids": list(self.deferred_request_ids),
            "replay_authorized": False,
        }


@dataclass(frozen=True, slots=True)
class PLHistoryClosureExecutionReport:
    """Recursive source-history account, including every fetch/parse gap."""

    initial_publication_ids: tuple[str, ...]
    discovered_publication_ids: tuple[str, ...]
    rounds: tuple[PLHistoryClosureExecutionRound, ...]
    final_plan: PLHistoryClosureReport
    residuals: tuple[PLHistoryClosureResidual, ...]
    disposition: PLHistoryClosureExecutionDisposition
    remaining_requests: tuple[PLResourceRequest, ...] = ()
    max_requests_per_round: int | None = None
    replay_authorized: bool = False

    def __post_init__(self) -> None:
        object.__setattr__(self, "initial_publication_ids", tuple(self.initial_publication_ids))
        object.__setattr__(self, "discovered_publication_ids", tuple(self.discovered_publication_ids))
        object.__setattr__(self, "rounds", tuple(self.rounds))
        object.__setattr__(self, "residuals", tuple(self.residuals))
        object.__setattr__(self, "remaining_requests", tuple(self.remaining_requests))
        if self.max_requests_per_round is not None and self.max_requests_per_round < 1:
            raise ValueError("history closure max_requests_per_round must be positive")
        if self.replay_authorized:
            raise ValueError("history closure execution cannot authorize replay")

    @property
    def fetched_request_count(self) -> int:
        return sum(len(round_row.fetched_request_ids) for round_row in self.rounds)

    def to_jsonable(self) -> dict[str, JsonValue]:
        return {
            "schema": "lawvm.poland.history_closure_execution.v1",
            "initial_publication_ids": list(self.initial_publication_ids),
            "discovered_publication_ids": list(self.discovered_publication_ids),
            "rounds": [round_row.to_jsonable() for round_row in self.rounds],
            "final_plan": self.final_plan.to_jsonable(),
            "residuals": [residual.to_jsonable() for residual in self.residuals],
            "disposition": self.disposition.value,
            "remaining_requests": [
                request.to_jsonable() for request in self.remaining_requests
            ],
            "max_requests_per_round": self.max_requests_per_round,
            "fetched_request_count": self.fetched_request_count,
            "replay_authorized": False,
        }


def _publication_ref(value: str) -> PLPublicationRef:
    """Parse only a publication identity; never normalize arbitrary IDs."""

    return PLPublicationRef.parse(value)


def build_poland_history_closure(
    metadata: Iterable[PolandActMetadata],
    *,
    known_publications: Iterable[PLPublicationRef | str] = (),
    relation_categories: Iterable[str] | None = None,
) -> PLHistoryClosureReport:
    """Plan requests for relation targets absent from the source account.

    ``relation_categories=None`` means every typed ELI relation is accounted
    for.  Callers that are closing only amendatory source history can pass
    ``("Akty zmienione",)``.  Each missing publication receives the ordinary
    phase-one ELI requests (detail, references, structure, text lanes and
    journal landing); metadata-listed file requests are deliberately deferred
    until the newly acquired detail response is parsed.
    """

    rows = tuple(sorted(metadata, key=lambda value: value.act_id.canonical))
    known: set[str] = set()
    for value in known_publications:
        publication = value if isinstance(value, PLPublicationRef) else _publication_ref(value)
        known.add(publication.canonical)
    # The metadata supplied to this planner is itself part of the account.
    known.update(row.act_id.canonical for row in rows)

    category_filter = None if relation_categories is None else frozenset(
        category for category in relation_categories if category
    )
    selected_categories = tuple(sorted(category_filter)) if category_filter is not None else ("<all>",)
    edge_rows: list[tuple[PolandActMetadata, PolandActReference]] = []
    for source in rows:
        for reference in source.references:
            if category_filter is not None and reference.category not in category_filter:
                continue
            edge_rows.append((source, reference))

    planned_by_target: dict[str, tuple[PLResourceRequest, ...]] = {}
    residuals: list[PLHistoryClosureResidual] = []
    closure_rows: list[PLHistoryClosureRow] = []
    for source, reference in sorted(
        edge_rows,
        key=lambda item: (
            item[0].act_id.canonical,
            item[1].category,
            item[1].target_id,
            item[1].article,
        ),
    ):
        target_id = reference.target_id
        if target_id in known:
            closure_rows.append(
                PLHistoryClosureRow(
                    source_publication_id=source.act_id.canonical,
                    category=reference.category,
                    target_publication_id=target_id,
                    relation_date=reference.effective_date,
                    article=reference.article,
                    target_present=True,
                    disposition=PLHistoryClosureDisposition.PRESENT,
                    request_ids=(),
                    rule_id="POLAND.HISTORY.TARGET_PRESENT",
                )
            )
            continue
        try:
            target = _publication_ref(target_id)
        except (TypeError, ValueError) as exc:
            residuals.append(
                PLHistoryClosureResidual(
                    source_publication_id=source.act_id.canonical,
                    category=reference.category,
                    target_publication_id=target_id,
                    rule_id="POLAND.HISTORY.INVALID_TARGET_ID",
                    reason=str(exc),
                    snippet=target_id,
                )
            )
            closure_rows.append(
                PLHistoryClosureRow(
                    source_publication_id=source.act_id.canonical,
                    category=reference.category,
                    target_publication_id=target_id,
                    relation_date=reference.effective_date,
                    article=reference.article,
                    target_present=False,
                    disposition=PLHistoryClosureDisposition.INVALID_TARGET,
                    request_ids=(),
                    rule_id="POLAND.HISTORY.INVALID_TARGET_ID",
                )
            )
            continue
        requests = planned_by_target.setdefault(
            target.canonical,
            build_act_resource_requests(target),
        )
        closure_rows.append(
            PLHistoryClosureRow(
                source_publication_id=source.act_id.canonical,
                category=reference.category,
                target_publication_id=target.canonical,
                relation_date=reference.effective_date,
                article=reference.article,
                target_present=False,
                disposition=PLHistoryClosureDisposition.MISSING_REQUEST_PLANNED,
                request_ids=tuple(request.request_id for request in requests),
                rule_id="POLAND.HISTORY.MISSING_TARGET_REQUEST_PLANNED",
            )
        )

    requests = tuple(
        request
        for target_id in sorted(planned_by_target)
        for request in planned_by_target[target_id]
    )
    counts = Counter(row.disposition.value for row in closure_rows)
    return PLHistoryClosureReport(
        known_publication_ids=tuple(sorted(known)),
        selected_categories=selected_categories,
        rows=tuple(closure_rows),
        requests=requests,
        residuals=tuple(residuals),
        disposition_counts=tuple(sorted(counts.items())),
    )


def _history_request_target(request: PLResourceRequest) -> str:
    if request.publication is not None:
        return request.publication.canonical
    return request.locator


def _execution_residual(
    request: PLResourceRequest,
    *,
    rule_id: str,
    reason: str,
    snippet: str = "",
) -> PLHistoryClosureResidual:
    return PLHistoryClosureResidual(
        source_publication_id="<history-closure-executor>",
        category="acquisition",
        target_publication_id=_history_request_target(request),
        rule_id=rule_id,
        reason=f"{reason}; request_id={request.request_id}",
        snippet=snippet,
    )


def execute_poland_history_closure(
    metadata: Iterable[PolandActMetadata],
    *,
    fetcher: PLHistoryClosureFetcher,
    known_publications: Iterable[PLPublicationRef | str] = (),
    relation_categories: Iterable[str] | None = None,
    max_rounds: int = 4,
    max_requests_per_round: int | None = None,
) -> PLHistoryClosureExecutionReport:
    """Execute bounded recursive source-history acquisition.

    The executor consumes only phase-one ELI requests produced by
    :func:`build_poland_history_closure`.  Detail bytes are parsed into new
    metadata rows; references in those rows become the next round's request
    plan.  A failed fetch, missing result, or malformed detail is retained as
    a typed residual.  The function never constructs an empty target tree and
    never turns a relation edge into a replay operation.
    """

    if max_rounds < 1:
        raise ValueError("history closure max_rounds must be positive")
    if max_requests_per_round is not None and max_requests_per_round < 1:
        raise ValueError("history closure max_requests_per_round must be positive")
    metadata_rows = list(metadata)
    initial_ids = {
        _publication_ref(value).canonical if isinstance(value, str) else value.canonical
        for value in known_publications
    }
    initial_ids.update(row.act_id.canonical for row in metadata_rows)
    known_ids = set(initial_ids)
    discovered_ids: list[str] = []
    attempted_request_ids: set[str] = set()
    attempted_request_locators: set[str] = set()
    supplemental_requests: dict[str, PLResourceRequest] = {}
    rounds: list[PLHistoryClosureExecutionRound] = []
    execution_residuals: list[PLHistoryClosureResidual] = []
    final_plan = build_poland_history_closure(
        metadata_rows,
        known_publications=known_ids,
        relation_categories=relation_categories,
    )

    for round_index in range(1, max_rounds + 1):
        planned_requests = {
            request.request_id: request for request in final_plan.requests
        }
        planned_requests.update(supplemental_requests)
        pending_all = tuple(
            planned_requests[request_id]
            for request_id in sorted(planned_requests)
            if request_id not in attempted_request_ids
            and planned_requests[request_id].locator not in attempted_request_locators
        )
        if not pending_all:
            break
        pending = pending_all
        deferred_request_ids: tuple[str, ...] = ()
        if max_requests_per_round is not None and len(pending) > max_requests_per_round:
            pending = pending[:max_requests_per_round]
            deferred_request_ids = tuple(
                request.request_id for request in pending_all[max_requests_per_round:]
            )
            execution_residuals.append(
                PLHistoryClosureResidual(
                    source_publication_id="<history-closure-executor>",
                    category="execution",
                    target_publication_id="<remaining>",
                    rule_id="POLAND.HISTORY.REQUEST_BUDGET",
                    reason=(
                        "per-round request budget deferred source-history requests; "
                        f"limit={max_requests_per_round}, deferred={len(deferred_request_ids)}"
                    ),
                    snippet=",".join(deferred_request_ids[:3]),
                )
            )
        attempted_request_ids.update(request.request_id for request in pending)
        attempted_request_locators.update(request.locator for request in pending)
        fetched_items = tuple(fetcher.fetch_requests(pending))
        item_by_request_id: dict[str, PLAcquisitionItem] = {}
        round_residuals: list[PLHistoryClosureResidual] = []
        pending_ids = {request.request_id for request in pending}
        for item in fetched_items:
            request_id = item.observation.request_id
            if request_id not in pending_ids:
                round_residuals.append(
                    PLHistoryClosureResidual(
                        source_publication_id="<history-closure-executor>",
                        category="acquisition",
                        target_publication_id=item.observation.locator,
                        rule_id="POLAND.HISTORY.FETCH_UNPLANNED_RESULT",
                        reason=(
                            "fetcher returned a terminal result for a request that "
                            "was not in the current plan"
                        ),
                        snippet=request_id,
                    )
                )
                continue
            if request_id in item_by_request_id:
                request = next(
                    (row for row in pending if row.request_id == request_id),
                    None,
                )
                if request is not None:
                    round_residuals.append(
                        _execution_residual(
                            request,
                            rule_id="POLAND.HISTORY.FETCH_DUPLICATE_RESULT",
                            reason="fetcher returned more than one terminal result for a request",
                        )
                    )
                continue
            item_by_request_id[request_id] = item

        fetched_request_ids: list[str] = []
        round_discovered_ids: list[str] = []
        for request in pending:
            item = item_by_request_id.get(request.request_id)
            if item is None:
                round_residuals.append(
                    _execution_residual(
                        request,
                        rule_id="POLAND.HISTORY.FETCH_RESULT_MISSING",
                        reason="fetcher returned no terminal result for a planned request",
                    )
                )
                continue
            if item.residual is not None:
                round_residuals.append(
                    _execution_residual(
                        request,
                        rule_id="POLAND.HISTORY.FETCH_RESIDUAL",
                        reason=(
                            f"{item.residual.code}: {item.residual.reason}"
                        ),
                        snippet=item.residual.snippet,
                    )
                )
                continue
            if item.payload is None:
                round_residuals.append(
                    _execution_residual(
                        request,
                        rule_id="POLAND.HISTORY.FETCH_PAYLOAD_MISSING",
                        reason="fetcher reported success without response bytes",
                    )
                )
                continue
            fetched_request_ids.append(request.request_id)
            if request.kind is not PLApiResourceKind.ACT_DETAIL:
                continue
            try:
                discovered = parse_poland_act_metadata_bytes(item.payload)
            except PolandMetadataParseError as exc:
                round_residuals.append(
                    _execution_residual(
                        request,
                        rule_id=exc.rule_id,
                        reason=exc.reason,
                        snippet=exc.snippet,
                    )
                )
                continue
            discovered_id = discovered.act_id.canonical
            if discovered_id in known_ids:
                continue
            known_ids.add(discovered_id)
            metadata_rows.append(discovered)
            discovered_ids.append(discovered_id)
            round_discovered_ids.append(discovered_id)
            for supplemental in build_act_resource_requests(
                discovered.publication_ref,
                metadata=discovered,
            ):
                if supplemental.request_id not in attempted_request_ids:
                    supplemental_requests.setdefault(
                        supplemental.request_id,
                        supplemental,
                    )

        round_row = PLHistoryClosureExecutionRound(
            round_index=round_index,
            request_ids=tuple(request.request_id for request in pending),
            fetched_request_ids=tuple(fetched_request_ids),
            discovered_publication_ids=tuple(round_discovered_ids),
            residuals=tuple(round_residuals),
            deferred_request_ids=deferred_request_ids,
        )
        rounds.append(round_row)
        execution_residuals.extend(round_residuals)
        final_plan = build_poland_history_closure(
            metadata_rows,
            known_publications=known_ids,
            relation_categories=relation_categories,
        )
    remaining_planned = {
        request.request_id: request for request in final_plan.requests
    }
    remaining_planned.update(supplemental_requests)
    remaining_requests = tuple(
        remaining_planned[request_id]
        for request_id in sorted(remaining_planned)
        if request_id not in attempted_request_ids
        and remaining_planned[request_id].locator not in attempted_request_locators
    )
    if len(rounds) >= max_rounds and (final_plan.requests or remaining_requests):
        remaining_request_ids = {
            request.request_id
            for request in (*final_plan.requests, *remaining_requests)
        }
        residual = PLHistoryClosureResidual(
            source_publication_id="<history-closure-executor>",
            category="execution",
            target_publication_id="<remaining>",
            rule_id="POLAND.HISTORY.MAX_ROUNDS",
            reason=(
                f"bounded source-history execution reached max_rounds={max_rounds}; "
                f"{len(remaining_request_ids)} unique request(s) remain "
                "planned or unresolved"
            ),
            snippet=",".join(
                request.request_id
                for request in (*final_plan.requests, *remaining_requests)[:3]
            ),
        )
        execution_residuals.append(residual)

    if (
        not final_plan.requests
        and not remaining_requests
        and not final_plan.residuals
        and not execution_residuals
    ):
        disposition = PLHistoryClosureExecutionDisposition.COMPLETE
    elif any(round_row.fetched_request_ids for round_row in rounds):
        disposition = PLHistoryClosureExecutionDisposition.PARTIAL
    else:
        disposition = PLHistoryClosureExecutionDisposition.BLOCKED
    return PLHistoryClosureExecutionReport(
        initial_publication_ids=tuple(sorted(initial_ids)),
        discovered_publication_ids=tuple(discovered_ids),
        rounds=tuple(rounds),
        final_plan=final_plan,
        residuals=tuple(execution_residuals),
        disposition=disposition,
        remaining_requests=remaining_requests,
        max_requests_per_round=max_requests_per_round,
    )


class PLHistoryClosureArchive(Protocol):
    def locators(self, pattern: str = "%") -> list[str]: ...

    def get(self, locator: str) -> bytes | None: ...


class PLHistoryClosureArchiveWriter(Protocol):
    """Typed farchive write seam for one immutable closure report."""

    def store(
        self,
        locator: str,
        data: bytes,
        *,
        storage_class: str | None = None,
        metadata: dict[str, str] | None = None,
    ) -> str: ...


def persist_poland_history_closure_report(
    report: PLHistoryClosureExecutionReport,
    archive: PLHistoryClosureArchiveWriter,
    *,
    account_id: str,
) -> str:
    """Persist one content-addressed history execution account.

    This report is source/evidence-plane accounting only.  It is deliberately
    separate from the broader source-account rebuild, which may need to scan
    and hash every large PDF in a multi-gigabyte archive.
    """

    if not account_id.strip():
        raise ValueError("history closure account_id must be non-empty")
    payload = canonical_json_bytes(report.to_jsonable())
    digest = sha256(payload).hexdigest()
    locator = f"{POLAND_HISTORY_ACCOUNT_PREFIX}{account_id}/{digest}.json"
    archive.store(
        locator,
        payload,
        storage_class=poland_storage_class(payload),
        metadata={
            "schema": "lawvm.poland.history_closure_execution.v1",
            "kind": "history_closure_report",
            "account_id": account_id,
            "digest": digest,
            "replay_authorized": "false",
        },
    )
    return locator


def _load_poland_history_metadata_farchive(
    path: Path,
) -> tuple[tuple[PolandActMetadata, ...], tuple[PLHistoryClosureResidual, ...]]:
    """Load every parseable ELI detail and retain archive parse gaps."""

    from farchive import Farchive

    metadata: list[PolandActMetadata] = []
    residuals: list[PLHistoryClosureResidual] = []
    with Farchive(path, readonly=True) as archive:
        locators = tuple(
            sorted(
                locator
                for locator in archive.locators("https://api.sejm.gov.pl/eli/acts/%/%")
                if _DETAIL_RE.fullmatch(locator)
            )
        )
        for locator in locators:
            payload = archive.get(locator)
            if payload is None:
                residuals.append(
                    PLHistoryClosureResidual(
                        source_publication_id=locator,
                        category="<archive>",
                        target_publication_id="<missing>",
                        rule_id="POLAND.HISTORY.DETAIL_MISSING",
                        reason="archived detail locator has no payload",
                        snippet=locator,
                    )
                )
                continue
            try:
                metadata.append(parse_poland_act_metadata_bytes(payload))
            except PolandMetadataParseError as exc:
                residuals.append(
                    PLHistoryClosureResidual(
                        source_publication_id=locator,
                        category="<archive>",
                        target_publication_id="<unparsed>",
                        rule_id=exc.rule_id,
                        reason=exc.reason,
                        snippet=exc.snippet,
                    )
                )
    return tuple(metadata), tuple(residuals)


def build_poland_history_closure_farchive(
    path: Path,
    *,
    relation_categories: Iterable[str] | None = None,
) -> PLHistoryClosureReport:
    """Build a closure plan from every archived ELI detail response."""

    metadata, residuals = _load_poland_history_metadata_farchive(path)
    report = build_poland_history_closure(
        metadata,
        known_publications=(row.publication_ref for row in metadata),
        relation_categories=relation_categories,
    )
    if not residuals:
        return report
    return PLHistoryClosureReport(
        known_publication_ids=report.known_publication_ids,
        selected_categories=report.selected_categories,
        rows=report.rows,
        requests=report.requests,
        residuals=(*report.residuals, *residuals),
        disposition_counts=report.disposition_counts,
    )


def execute_poland_history_closure_farchive(
    path: Path,
    *,
    fetcher: PLHistoryClosureFetcher,
    relation_categories: Iterable[str] | None = None,
    max_rounds: int = 4,
    max_requests_per_round: int | None = None,
) -> PLHistoryClosureExecutionReport:
    """Execute bounded history closure from archived ELI detail metadata.

    The archive is read before the supplied fetcher runs, so a normal
    :class:`PLPolandAcquirer` can write newly fetched bytes to the same
    farchive without a read/write handle overlap.  Archive parse gaps and
    fetch/execution residuals remain separate typed rows in the returned
    report; no source observation grants replay authority.
    """

    metadata, archive_residuals = _load_poland_history_metadata_farchive(path)
    report = execute_poland_history_closure(
        metadata,
        fetcher=fetcher,
        relation_categories=relation_categories,
        max_rounds=max_rounds,
        max_requests_per_round=max_requests_per_round,
    )
    if not archive_residuals:
        return report
    final_plan = report.final_plan
    merged_plan = PLHistoryClosureReport(
        known_publication_ids=final_plan.known_publication_ids,
        selected_categories=final_plan.selected_categories,
        rows=final_plan.rows,
        requests=final_plan.requests,
        residuals=(*final_plan.residuals, *archive_residuals),
        disposition_counts=final_plan.disposition_counts,
    )
    return PLHistoryClosureExecutionReport(
        initial_publication_ids=report.initial_publication_ids,
        discovered_publication_ids=report.discovered_publication_ids,
        rounds=report.rounds,
        final_plan=merged_plan,
        residuals=(*archive_residuals, *report.residuals),
        disposition=report.disposition,
        remaining_requests=report.remaining_requests,
        max_requests_per_round=report.max_requests_per_round,
    )


__all__ = [
    "PLHistoryClosureExecutionDisposition",
    "PLHistoryClosureExecutionReport",
    "PLHistoryClosureExecutionRound",
    "PLHistoryClosureFetcher",
    "PLHistoryClosureArchiveWriter",
    "PLHistoryClosureArchive",
    "PLHistoryClosureDisposition",
    "PLHistoryClosureReport",
    "PLHistoryClosureResidual",
    "PLHistoryClosureRow",
    "POLAND_HISTORY_SCHEMA",
    "POLAND_HISTORY_ACCOUNT_PREFIX",
    "build_poland_history_closure",
    "build_poland_history_closure_farchive",
    "execute_poland_history_closure",
    "execute_poland_history_closure_farchive",
    "persist_poland_history_closure_report",
]
