"""Evidence-only carriers for Poland's non-ELI source-stack lanes.

Sejm prints are preparatory material, ISAP unified texts are keeper
comparison material, and EU relations are metadata evidence.  This module
gives those lanes stable identities and byte witnesses without making any of
them a Polish replay source.  Fetching and policy selection remain separate
acquisition/adjudication work.
"""

from __future__ import annotations

from dataclasses import dataclass
from enum import StrEnum
from hashlib import sha256
import json
from pathlib import Path
import re
from typing import NoReturn, Protocol, cast
from urllib.parse import quote, urlencode

from lawvm.poland.sources import PolandActMetadata
from lawvm.substrate.canonical_json import JsonValue


POLAND_SOURCE_STACK_SCHEMA = "lawvm.poland.source_stack.v1"
PL_EU_RELATION_CATEGORIES = frozenset(
    {
        "Dyrektywy UE",
        "Rozporządzenia UE",
        "Decyzje UE",
        "Akty UE",
    }
)
_SOURCE_NUMBER_SEPARATOR_RE = re.compile(r"[-,._ ]+")


def _valid_source_number(value: str) -> bool:
    components = _SOURCE_NUMBER_SEPARATOR_RE.split(value)
    return bool(components) and all(component.isalnum() for component in components)


class PLSourceStackLane(StrEnum):
    SEJM_PRINT = "sejm_print"
    SEJM_PROCESS = "sejm_process"
    SEJM_ATTACHMENT = "sejm_attachment"
    ISAP_UNIFIED_TEXT = "isap_unified_text"
    EU_RELATION = "eu_relation"
    PPI_OP_TK = "ppi_op_tk"
    RPL = "rpl"


class PLSourceStackRequestKind(StrEnum):
    """Explicit request lanes; a request is not an authority assertion."""

    SEJM_PRINT_INDEX = "sejm_print_index"
    SEJM_PRINT = "sejm_print"
    SEJM_PROCESS_INDEX = "sejm_process_index"
    SEJM_PROCESS = "sejm_process"
    SEJM_ATTACHMENT = "sejm_attachment"
    ISAP_UNIFIED_TEXT = "isap_unified_text"
    PPI_OP_TK = "ppi_op_tk"
    RPL_DOCUMENT = "rpl_document"
    EU_RELATION = "eu_relation"


_SOURCE_STACK_KINDS_BY_LANE: dict[PLSourceStackLane, frozenset[PLSourceStackRequestKind]] = {
    PLSourceStackLane.SEJM_PRINT: frozenset(
        {
            PLSourceStackRequestKind.SEJM_PRINT_INDEX,
            PLSourceStackRequestKind.SEJM_PRINT,
        }
    ),
    PLSourceStackLane.SEJM_PROCESS: frozenset(
        {
            PLSourceStackRequestKind.SEJM_PROCESS_INDEX,
            PLSourceStackRequestKind.SEJM_PROCESS,
        }
    ),
    PLSourceStackLane.SEJM_ATTACHMENT: frozenset(
        {PLSourceStackRequestKind.SEJM_ATTACHMENT}
    ),
    PLSourceStackLane.ISAP_UNIFIED_TEXT: frozenset(
        {PLSourceStackRequestKind.ISAP_UNIFIED_TEXT}
    ),
    PLSourceStackLane.PPI_OP_TK: frozenset({PLSourceStackRequestKind.PPI_OP_TK}),
    PLSourceStackLane.RPL: frozenset({PLSourceStackRequestKind.RPL_DOCUMENT}),
    PLSourceStackLane.EU_RELATION: frozenset({PLSourceStackRequestKind.EU_RELATION}),
}


class PLSejmResponseKind(StrEnum):
    """JSON response shapes admitted by the Sejm print/process parser."""

    PRINT_INDEX = "print_index"
    PRINT = "print"
    PROCESS_INDEX = "process_index"
    PROCESS = "process"


class PLSejmResponseParseError(ValueError):
    """A source-stack JSON response cannot be admitted as typed evidence."""

    def __init__(self, *, rule_id: str, path: str, reason: str, snippet: str = "") -> None:
        self.rule_id = rule_id
        self.path = path
        self.reason = reason
        self.snippet = snippet[:400]
        detail = f"{rule_id} at {path}: {reason}"
        if self.snippet:
            detail += f"; snippet={self.snippet!r}"
        super().__init__(detail)


@dataclass(frozen=True, slots=True)
class PLSejmPrintRef:
    """Stable Sejm identity; print numbers are only term-local."""

    term: int
    number: int | str

    def __post_init__(self) -> None:
        if isinstance(self.term, bool) or not isinstance(self.term, int) or self.term < 1:
            raise ValueError("Sejm term must be a positive integer")
        if isinstance(self.number, bool):
            raise ValueError("Sejm print number must be a positive integer or source number")
        if isinstance(self.number, int):
            if self.number < 1:
                raise ValueError("Sejm print number must be a positive integer")
            return
        if not isinstance(self.number, str) or not self.number or self.number != self.number.strip():
            raise ValueError("Sejm print number must be a trimmed source number")
        if not _valid_source_number(self.number):
            raise ValueError("Sejm print number contains an unsupported source component")

    @property
    def identity_key(self) -> str:
        return f"term{self.term}/print{self.number}"

    @property
    def metadata_locator(self) -> str:
        return f"https://api.sejm.gov.pl/sejm/term{self.term}/prints/{self.number}"

    @property
    def process_locator(self) -> str:
        return f"https://api.sejm.gov.pl/sejm/term{self.term}/processes/{self.number}"

    def attachment_locator(self, file_name: str) -> str:
        if not file_name or file_name.strip() != file_name:
            raise ValueError("Sejm attachment file name must be non-empty and trimmed")
        return f"{self.metadata_locator}/{quote(file_name, safe='')}"

    def to_jsonable(self) -> dict[str, JsonValue]:
        return {
            "schema": "lawvm.poland.sejm_print_ref.v1",
            "term": self.term,
            "number": self.number,
            "identity_key": self.identity_key,
            "metadata_locator": self.metadata_locator,
            "process_locator": self.process_locator,
            "replay_authorized": False,
        }


@dataclass(frozen=True, slots=True)
class PLSourceStackRequest:
    """A planned source-stack fetch with an explicit evidence role."""

    lane: PLSourceStackLane
    kind: PLSourceStackRequestKind
    request_id: str
    locator: str
    source_id: str
    media_type: str
    required: bool
    authority_status: str
    replay_authorized: bool = False

    def __post_init__(self) -> None:
        if not isinstance(self.lane, PLSourceStackLane):
            raise TypeError("source-stack request lane must be PLSourceStackLane")
        if not isinstance(self.kind, PLSourceStackRequestKind):
            raise TypeError("source-stack request kind must be PLSourceStackRequestKind")
        for name, value in (
            ("request_id", self.request_id),
            ("locator", self.locator),
            ("source_id", self.source_id),
            ("media_type", self.media_type),
            ("authority_status", self.authority_status),
        ):
            if not value:
                raise ValueError(f"PLSourceStackRequest.{name} is required")
        if self.replay_authorized:
            raise ValueError("source-stack requests cannot authorize replay")
        if self.kind not in _SOURCE_STACK_KINDS_BY_LANE[self.lane]:
            raise ValueError(
                "source-stack request kind does not belong to its lane: "
                f"lane={self.lane.value}, kind={self.kind.value}"
            )

    def to_jsonable(self) -> dict[str, JsonValue]:
        return {
            "schema": "lawvm.poland.source_stack_request.v1",
            "lane": self.lane.value,
            "kind": self.kind.value,
            "request_id": self.request_id,
            "locator": self.locator,
            "source_id": self.source_id,
            "media_type": self.media_type,
            "required": self.required,
            "authority_status": self.authority_status,
            "replay_authorized": False,
        }


def build_poland_sejm_term_requests(term: int) -> tuple[PLSourceStackRequest, ...]:
    """Plan documented Sejm term indexes without fetching them."""

    if isinstance(term, bool) or not isinstance(term, int) or term < 1:
        raise ValueError("Sejm term must be a positive integer")
    base = f"https://api.sejm.gov.pl/sejm/term{term}"
    return (
        PLSourceStackRequest(
            lane=PLSourceStackLane.SEJM_PRINT,
            kind=PLSourceStackRequestKind.SEJM_PRINT_INDEX,
            request_id=f"sejm:term{term}:prints",
            locator=f"{base}/prints",
            source_id=f"term{term}/prints",
            media_type="application/json",
            required=True,
            authority_status="preparatory_source_evidence",
        ),
        PLSourceStackRequest(
            lane=PLSourceStackLane.SEJM_PROCESS,
            kind=PLSourceStackRequestKind.SEJM_PROCESS_INDEX,
            request_id=f"sejm:term{term}:processes",
            locator=f"{base}/processes",
            source_id=f"term{term}/processes",
            media_type="application/json",
            required=False,
            authority_status="preparatory_source_evidence",
        ),
    )


def build_poland_sejm_term_page_requests(
    term: int,
    *,
    offset: int,
    limit: int,
) -> tuple[PLSourceStackRequest, ...]:
    """Plan one explicit, paginated Sejm term-index page.

    The API documents ``offset``/``limit`` pagination for list resources.
    Keeping the page in the request identity prevents a bounded page from
    masquerading as a complete term account; callers that need later pages
    must plan them explicitly (or retain the upstream ``Content-Range`` as a
    follow-up work item).
    """

    if isinstance(term, bool) or not isinstance(term, int) or term < 1:
        raise ValueError("Sejm term must be a positive integer")
    if isinstance(offset, bool) or not isinstance(offset, int) or offset < 0:
        raise ValueError("Sejm term page offset must be a non-negative integer")
    if isinstance(limit, bool) or not isinstance(limit, int) or limit < 1:
        raise ValueError("Sejm term page limit must be a positive integer")
    query = urlencode({"offset": offset, "limit": limit})
    base = f"https://api.sejm.gov.pl/sejm/term{term}"
    return (
        PLSourceStackRequest(
            lane=PLSourceStackLane.SEJM_PRINT,
            kind=PLSourceStackRequestKind.SEJM_PRINT_INDEX,
            request_id=f"sejm:term{term}:prints:{query}",
            locator=f"{base}/prints?{query}",
            source_id=f"term{term}/prints?{query}",
            media_type="application/json",
            required=True,
            authority_status="preparatory_source_evidence",
        ),
        PLSourceStackRequest(
            lane=PLSourceStackLane.SEJM_PROCESS,
            kind=PLSourceStackRequestKind.SEJM_PROCESS_INDEX,
            request_id=f"sejm:term{term}:processes:{query}",
            locator=f"{base}/processes?{query}",
            source_id=f"term{term}/processes?{query}",
            media_type="application/json",
            required=False,
            authority_status="preparatory_source_evidence",
        ),
    )


def build_poland_sejm_print_requests(
    reference: PLSejmPrintRef,
    *,
    attachment_file_names: tuple[str, ...] = (),
) -> tuple[PLSourceStackRequest, ...]:
    """Plan print metadata/process/attachment lanes from a term-local ID."""

    rows = [
        PLSourceStackRequest(
            lane=PLSourceStackLane.SEJM_PRINT,
            kind=PLSourceStackRequestKind.SEJM_PRINT,
            request_id=f"sejm:{reference.identity_key}:metadata",
            locator=reference.metadata_locator,
            source_id=reference.identity_key,
            media_type="application/json",
            required=True,
            authority_status="preparatory_source_evidence",
        ),
        PLSourceStackRequest(
            lane=PLSourceStackLane.SEJM_PROCESS,
            kind=PLSourceStackRequestKind.SEJM_PROCESS,
            request_id=f"sejm:{reference.identity_key}:process",
            locator=reference.process_locator,
            source_id=reference.identity_key,
            media_type="application/json",
            required=False,
            authority_status="preparatory_source_evidence",
        ),
    ]
    for file_name in attachment_file_names:
        rows.append(
            PLSourceStackRequest(
                lane=PLSourceStackLane.SEJM_ATTACHMENT,
                kind=PLSourceStackRequestKind.SEJM_ATTACHMENT,
                request_id=f"sejm:{reference.identity_key}:attachment:{file_name}",
                locator=reference.attachment_locator(file_name),
                source_id=reference.identity_key,
                media_type="application/octet-stream",
                required=False,
                authority_status="preparatory_source_evidence",
            )
        )
    return tuple(rows)


def build_poland_isap_request(*, publication_id: str, locator: str) -> PLSourceStackRequest:
    """Plan an ISAP comparison fetch only from an explicitly supplied locator."""

    if not publication_id or not locator:
        raise ValueError("ISAP request requires publication_id and an explicit locator")
    return PLSourceStackRequest(
        lane=PLSourceStackLane.ISAP_UNIFIED_TEXT,
        kind=PLSourceStackRequestKind.ISAP_UNIFIED_TEXT,
        request_id=f"isap:{publication_id}",
        locator=locator,
        source_id=publication_id,
        media_type="application/pdf",
        required=False,
        authority_status="keeper_comparison_evidence_not_source_of_law",
    )


def _build_explicit_lane_request(
    *,
    lane: PLSourceStackLane,
    kind: PLSourceStackRequestKind,
    source_id: str,
    locator: str,
    media_type: str,
    authority_status: str,
    required: bool,
) -> PLSourceStackRequest:
    """Build a request only from a caller-supplied locator.

    PPIoP/TK, RPL and EU relation surfaces have different publication and
    mutability contracts.  The frontend therefore refuses to derive a URL
    from a Polish act ID; an adapter must supply the witnessed official
    locator explicitly.
    """

    if lane not in {
        PLSourceStackLane.PPI_OP_TK,
        PLSourceStackLane.RPL,
        PLSourceStackLane.EU_RELATION,
    }:
        raise ValueError("explicit source-stack request is only for external evidence lanes")
    if not source_id or not locator or not media_type or not authority_status:
        raise ValueError("explicit source-stack request fields are required")
    return PLSourceStackRequest(
        lane=lane,
        kind=kind,
        request_id=f"{lane.value}:{source_id}:{sha256(locator.encode('utf-8')).hexdigest()[:16]}",
        locator=locator,
        source_id=source_id,
        media_type=media_type,
        required=required,
        authority_status=authority_status,
    )


def build_poland_ppiop_tk_request(
    *,
    source_id: str,
    locator: str,
    media_type: str = "application/json",
    required: bool = False,
) -> PLSourceStackRequest:
    """Plan an explicit PPIoP/TK evidence fetch without guessing its URL."""

    return _build_explicit_lane_request(
        lane=PLSourceStackLane.PPI_OP_TK,
        kind=PLSourceStackRequestKind.PPI_OP_TK,
        source_id=source_id,
        locator=locator,
        media_type=media_type,
        required=required,
        authority_status="official_constitutional_effect_evidence",
    )


def build_poland_rpl_request(
    *,
    source_id: str,
    locator: str,
    media_type: str = "text/html",
    required: bool = False,
) -> PLSourceStackRequest:
    """Plan an explicit RPL preparatory-document fetch."""

    return _build_explicit_lane_request(
        lane=PLSourceStackLane.RPL,
        kind=PLSourceStackRequestKind.RPL_DOCUMENT,
        source_id=source_id,
        locator=locator,
        media_type=media_type,
        required=required,
        authority_status="official_preparatory_evidence_not_enacted_law",
    )


def build_poland_eu_relation_request(
    *,
    source_id: str,
    locator: str,
    media_type: str = "application/json",
    required: bool = False,
) -> PLSourceStackRequest:
    """Plan an explicit EU relation evidence fetch."""

    return _build_explicit_lane_request(
        lane=PLSourceStackLane.EU_RELATION,
        kind=PLSourceStackRequestKind.EU_RELATION,
        source_id=source_id,
        locator=locator,
        media_type=media_type,
        required=required,
        authority_status="metadata_relation_not_replay_authority",
    )


@dataclass(frozen=True, slots=True)
class PLSourceStackObservation:
    """One immutable byte witness from a non-ELI source lane."""

    lane: PLSourceStackLane
    locator: str
    observed_at: str
    payload_sha256: str
    byte_count: int
    source_id: str
    authority_status: str
    replay_authorized: bool = False

    def __post_init__(self) -> None:
        for name, value in (
            ("locator", self.locator),
            ("observed_at", self.observed_at),
            ("payload_sha256", self.payload_sha256),
            ("source_id", self.source_id),
            ("authority_status", self.authority_status),
        ):
            if not value:
                raise ValueError(f"PLSourceStackObservation.{name} is required")
        if self.byte_count < 0:
            raise ValueError("source-stack byte_count must be non-negative")
        if self.replay_authorized:
            raise ValueError("source-stack observations cannot authorize replay")

    def to_jsonable(self) -> dict[str, JsonValue]:
        return {
            "schema": "lawvm.poland.source_stack_observation.v1",
            "lane": self.lane.value,
            "locator": self.locator,
            "observed_at": self.observed_at,
            "payload_sha256": self.payload_sha256,
            "byte_count": self.byte_count,
            "source_id": self.source_id,
            "authority_status": self.authority_status,
            "replay_authorized": False,
        }


@dataclass(frozen=True, slots=True)
class PLEuRelationEvidence:
    """An ELI EU relation retained for lineage/search only."""

    source_work_id: str
    relation_category: str
    eu_identifier: str
    relation_date: str
    source_locator: str
    source_text: str
    replay_authorized: bool = False

    def __post_init__(self) -> None:
        for name, value in (
            ("source_work_id", self.source_work_id),
            ("relation_category", self.relation_category),
            ("eu_identifier", self.eu_identifier),
            ("source_locator", self.source_locator),
            ("source_text", self.source_text),
        ):
            if not value:
                raise ValueError(f"PLEuRelationEvidence.{name} is required")
        if self.replay_authorized:
            raise ValueError("EU relation evidence cannot authorize replay")

    def to_jsonable(self) -> dict[str, JsonValue]:
        return {
            "schema": "lawvm.poland.eu_relation_evidence.v1",
            "source_work_id": self.source_work_id,
            "relation_category": self.relation_category,
            "eu_identifier": self.eu_identifier,
            "relation_date": self.relation_date,
            "source_locator": self.source_locator,
            "source_text": self.source_text,
            "replay_authorized": False,
        }


def discover_poland_eu_relations(
    metadata: tuple[PolandActMetadata, ...] | list[PolandActMetadata],
    *,
    relation_categories: frozenset[str] = PL_EU_RELATION_CATEGORIES,
) -> tuple[PLEuRelationEvidence, ...]:
    """Project explicitly selected ELI EU relation rows into evidence.

    The category set is deliberately caller-visible and exact.  A relation
    row is retained as a source-stack witness only; this function does not
    infer a CELEX identity or emit a Polish operation.
    """

    if not relation_categories:
        raise ValueError("relation_categories must contain at least one exact category")
    rows: list[PLEuRelationEvidence] = []
    for source in sorted(metadata, key=lambda item: item.act_id.canonical):
        for reference in source.references:
            if reference.category not in relation_categories:
                continue
            rows.append(
                PLEuRelationEvidence(
                    source_work_id=source.act_id.canonical,
                    relation_category=reference.category,
                    eu_identifier=reference.target_id,
                    relation_date=reference.effective_date,
                    source_locator=source.locator.api_metadata,
                    source_text=source.title,
                )
            )
    return tuple(rows)


@dataclass(frozen=True, slots=True)
class PLSourceStackResidual:
    lane: PLSourceStackLane
    locator: str
    rule_id: str
    reason: str
    snippet: str = ""

    def __post_init__(self) -> None:
        if not self.locator or not self.rule_id or not self.reason:
            raise ValueError("source-stack residual identity is required")
        object.__setattr__(self, "reason", self.reason[:400])
        object.__setattr__(self, "snippet", self.snippet[:400])

    def to_jsonable(self) -> dict[str, JsonValue]:
        return {
            "schema": "lawvm.poland.source_stack_residual.v1",
            "lane": self.lane.value,
            "locator": self.locator,
            "rule_id": self.rule_id,
            "reason": self.reason,
            "snippet": self.snippet,
            "replay_authorized": False,
        }


_NORMALIZATION_WITNESS_LIMIT = 400


def _bounded_normalization_witness(value: str) -> str:
    """Keep a bounded witness while preserving identity of long values.

    A presentation trim can differ only in trailing whitespace after the
    first 400 characters.  Prefix-only truncation would make the before/after
    witnesses equal and either hide the repair or reject an otherwise valid
    source row.  The bounded form retains a head, tail, and digest of the
    complete source value; ``raw_payload`` still carries the unbounded value.
    """

    if len(value) <= _NORMALIZATION_WITNESS_LIMIT:
        return value
    digest = sha256(value.encode("utf-8")).hexdigest()
    marker = f"…[sha256:{digest}]…"
    available = _NORMALIZATION_WITNESS_LIMIT - len(marker)
    head_length = available // 2
    tail_length = available - head_length
    return value[:head_length] + marker + value[-tail_length:]


@dataclass(frozen=True, slots=True)
class PLSourceStackNormalization:
    """One named presentation repair applied while retaining source evidence.

    Sejm JSON occasionally carries CRLF or surrounding spaces in otherwise
    valid identity/optional fields.  The parser may normalize that transport
    presentation only with a witness; the original value remains in the raw
    payload carried by the parsed evidence row.  This carrier never grants
    replay authority.
    """

    lane: PLSourceStackLane
    locator: str
    path: str
    rule_id: str
    before: str
    after: str
    replay_authorized: bool = False

    def __post_init__(self) -> None:
        if not self.locator or not self.path or not self.rule_id:
            raise ValueError("source-stack normalization identity is required")
        if not isinstance(self.lane, PLSourceStackLane):
            raise TypeError("source-stack normalization lane must be PLSourceStackLane")
        if not isinstance(self.before, str) or not isinstance(self.after, str):
            raise TypeError("source-stack normalization values must be strings")
        if self.before == self.after:
            raise ValueError("source-stack normalization must record a changed value")
        if self.replay_authorized:
            raise ValueError("source-stack normalization cannot authorize replay")
        before = _bounded_normalization_witness(self.before)
        after = _bounded_normalization_witness(self.after)
        if before == after:
            raise ValueError(
                "source-stack normalization witnesses must remain distinguishable"
            )
        object.__setattr__(self, "before", before)
        object.__setattr__(self, "after", after)

    def to_jsonable(self) -> dict[str, JsonValue]:
        return {
            "schema": "lawvm.poland.source_stack_normalization.v1",
            "lane": self.lane.value,
            "locator": self.locator,
            "path": self.path,
            "rule_id": self.rule_id,
            "before": self.before,
            "after": self.after,
            "replay_authorized": False,
        }


@dataclass(frozen=True, slots=True)
class PLSejmLinkEvidence:
    """One process link retained as a source witness."""

    href: str
    relation: str

    def __post_init__(self) -> None:
        if not self.href or not self.relation:
            raise ValueError("PLSejmLinkEvidence href and relation are required")

    def to_jsonable(self) -> dict[str, JsonValue]:
        return {
            "schema": "lawvm.poland.sejm_link_evidence.v1",
            "href": self.href,
            "relation": self.relation,
            "replay_authorized": False,
        }


@dataclass(frozen=True, slots=True)
class PLSejmRelatedDocumentEvidence:
    """One ``otherDocuments`` process reference."""

    number: str
    registered_date: str | None

    def __post_init__(self) -> None:
        if not self.number or self.number != self.number.strip():
            raise ValueError("PLSejmRelatedDocumentEvidence.number is required")

    def to_jsonable(self) -> dict[str, JsonValue]:
        return {
            "schema": "lawvm.poland.sejm_related_document_evidence.v1",
            "number": self.number,
            "registered_date": self.registered_date,
            "replay_authorized": False,
        }


@dataclass(frozen=True, slots=True)
class PLSejmPrintEvidence:
    """A parsed Sejm print record, retained as preparatory evidence only."""

    term: int
    number: str
    title: str
    document_date: str | None
    delivery_date: str | None
    change_date: str | None
    process_prints: tuple[str, ...]
    attachments: tuple[str, ...]
    additional_prints: tuple["PLSejmPrintEvidence", ...]
    source_locator: str
    raw_payload: dict[str, JsonValue]
    replay_authorized: bool = False

    def __post_init__(self) -> None:
        if isinstance(self.term, bool) or not isinstance(self.term, int) or self.term < 1:
            raise ValueError("PLSejmPrintEvidence.term must be a positive integer")
        if not self.number or not self.title or not self.source_locator:
            raise ValueError("PLSejmPrintEvidence identity, title, and source locator are required")
        if self.replay_authorized:
            raise ValueError("Sejm print evidence cannot authorize replay")
        object.__setattr__(self, "process_prints", tuple(self.process_prints))
        object.__setattr__(self, "attachments", tuple(self.attachments))
        object.__setattr__(self, "additional_prints", tuple(self.additional_prints))

    @property
    def identity_key(self) -> str:
        return f"term{self.term}/print{self.number}"

    def to_jsonable(self) -> dict[str, JsonValue]:
        return {
            "schema": "lawvm.poland.sejm_print_evidence.v1",
            "term": self.term,
            "number": self.number,
            "identity_key": self.identity_key,
            "title": self.title,
            "document_date": self.document_date,
            "delivery_date": self.delivery_date,
            "change_date": self.change_date,
            "process_prints": list(self.process_prints),
            "attachments": list(self.attachments),
            "additional_prints": [row.to_jsonable() for row in self.additional_prints],
            "source_locator": self.source_locator,
            "raw_payload": self.raw_payload,
            "replay_authorized": False,
        }


@dataclass(frozen=True, slots=True)
class PLSejmProcessEvidence:
    """A parsed Sejm legislative-process record, not enacted-law authority."""

    term: int
    number: str
    title: str
    title_final: str | None
    eli: str | None
    address: str | None
    display_address: str | None
    description: str | None
    eu_type: str | None
    document_date: str | None
    process_start_date: str | None
    change_date: str | None
    document_type: str | None
    document_type_enum: str | None
    comments: str | None
    web_generated_date: str | None
    closure_date: str | None
    passed: bool | None
    legislative_committee: bool | None
    links: tuple[PLSejmLinkEvidence, ...]
    other_documents: tuple[PLSejmRelatedDocumentEvidence, ...]
    source_locator: str
    raw_payload: dict[str, JsonValue]
    replay_authorized: bool = False

    def __post_init__(self) -> None:
        if isinstance(self.term, bool) or not isinstance(self.term, int) or self.term < 1:
            raise ValueError("PLSejmProcessEvidence.term must be a positive integer")
        if not self.number or not self.title or not self.source_locator:
            raise ValueError("PLSejmProcessEvidence identity, title, and source locator are required")
        if self.replay_authorized:
            raise ValueError("Sejm process evidence cannot authorize replay")
        object.__setattr__(self, "links", tuple(self.links))
        object.__setattr__(self, "other_documents", tuple(self.other_documents))

    @property
    def identity_key(self) -> str:
        return f"term{self.term}/process{self.number}"

    def to_jsonable(self) -> dict[str, JsonValue]:
        return {
            "schema": "lawvm.poland.sejm_process_evidence.v1",
            "term": self.term,
            "number": self.number,
            "identity_key": self.identity_key,
            "title": self.title,
            "title_final": self.title_final,
            "eli": self.eli,
            "address": self.address,
            "display_address": self.display_address,
            "description": self.description,
            "eu_type": self.eu_type,
            "document_date": self.document_date,
            "process_start_date": self.process_start_date,
            "change_date": self.change_date,
            "document_type": self.document_type,
            "document_type_enum": self.document_type_enum,
            "comments": self.comments,
            "web_generated_date": self.web_generated_date,
            "closure_date": self.closure_date,
            "passed": self.passed,
            "legislative_committee": self.legislative_committee,
            "links": [link.to_jsonable() for link in self.links],
            "other_documents": [row.to_jsonable() for row in self.other_documents],
            "source_locator": self.source_locator,
            "raw_payload": self.raw_payload,
            "replay_authorized": False,
        }


@dataclass(frozen=True, slots=True)
class PLSejmResponseParseResult:
    """Total parse account for one archived Sejm print/process response."""

    kind: PLSejmResponseKind
    locator: str
    print_rows: tuple[PLSejmPrintEvidence, ...]
    process_rows: tuple[PLSejmProcessEvidence, ...]
    residuals: tuple[PLSourceStackResidual, ...]
    normalizations: tuple[PLSourceStackNormalization, ...] = ()
    replay_authorized: bool = False

    def __post_init__(self) -> None:
        if not self.locator:
            raise ValueError("PLSejmResponseParseResult.locator is required")
        if self.replay_authorized:
            raise ValueError("Sejm response parse results cannot authorize replay")
        object.__setattr__(self, "print_rows", tuple(self.print_rows))
        object.__setattr__(self, "process_rows", tuple(self.process_rows))
        object.__setattr__(self, "residuals", tuple(self.residuals))
        object.__setattr__(self, "normalizations", tuple(self.normalizations))

    @property
    def parsed_count(self) -> int:
        return len(self.print_rows) + len(self.process_rows)

    def to_jsonable(self) -> dict[str, JsonValue]:
        return {
            "schema": "lawvm.poland.sejm_response_parse_result.v1",
            "kind": self.kind.value,
            "locator": self.locator,
            "print_rows": [row.to_jsonable() for row in self.print_rows],
            "process_rows": [row.to_jsonable() for row in self.process_rows],
            "residuals": [residual.to_jsonable() for residual in self.residuals],
            "normalizations": [item.to_jsonable() for item in self.normalizations],
            "parsed_count": self.parsed_count,
            "replay_authorized": False,
        }


class PLSejmResponseArchive(Protocol):
    """Minimal immutable archive surface needed by the Sejm parser."""

    def get(self, locator: str) -> bytes | None: ...


def _json_value(value: object, *, path: str) -> JsonValue:
    if value is None or isinstance(value, (str, bool, int)):
        return value
    if isinstance(value, list):
        return [_json_value(item, path=f"{path}[{index}]") for index, item in enumerate(value)]
    if isinstance(value, dict):
        result: dict[str, JsonValue] = {}
        for key, item in value.items():
            if not isinstance(key, str):
                _parse_fail("POLAND.SOURCE_STACK.NON_STRING_KEY", path, "JSON object key is not a string", key)
            result[key] = _json_value(item, path=f"{path}.{key}")
        return result
    _parse_fail(
        "POLAND.SOURCE_STACK.UNSUPPORTED_JSON_VALUE",
        path,
        f"unsupported JSON value {type(value).__name__}",
        value,
    )


def _parse_fail(rule_id: str, path: str, reason: str, value: object = "") -> NoReturn:
    raise PLSejmResponseParseError(
        rule_id=rule_id,
        path=path,
        reason=reason,
        snippet=str(value)[:400] if value != "" else "",
    )


def _unique_json_pairs(pairs: list[tuple[str, object]]) -> dict[str, object]:
    result: dict[str, object] = {}
    for key, value in pairs:
        if key in result:
            _parse_fail("POLAND.SOURCE_STACK.DUPLICATE_KEY", key, "duplicate JSON object key", key)
        result[key] = value
    return result


def _decode_json(payload: bytes) -> object:
    if type(payload) is not bytes:
        raise TypeError("Sejm response payload must be bytes")
    try:
        text = payload.decode("utf-8")
    except UnicodeDecodeError as exc:
        raise PLSejmResponseParseError(
            rule_id="POLAND.SOURCE_STACK.UTF8_DECODE",
            path="<bytes>",
            reason="response is not valid UTF-8",
            snippet=payload[:400].hex(),
        ) from exc
    try:
        return json.loads(text, object_pairs_hook=_unique_json_pairs)
    except json.JSONDecodeError as exc:
        raise PLSejmResponseParseError(
            rule_id="POLAND.SOURCE_STACK.JSON_DECODE",
            path=f"line {exc.lineno} column {exc.colno}",
            reason=exc.msg,
            snippet=text[max(0, exc.pos - 120) : exc.pos + 280],
        ) from exc


def _object(value: object, *, path: str) -> dict[str, object]:
    if not isinstance(value, dict):
        _parse_fail("POLAND.SOURCE_STACK.OBJECT_REQUIRED", path, "expected a JSON object", value)
    return cast(dict[str, object], value)


def _array(value: object, *, path: str) -> list[object]:
    if not isinstance(value, list):
        _parse_fail("POLAND.SOURCE_STACK.ARRAY_REQUIRED", path, "expected a JSON array", value)
    return cast(list[object], value)


def _record_trim(
    value: str,
    *,
    lane: PLSourceStackLane,
    locator: str,
    path: str,
    normalizations: list[PLSourceStackNormalization],
) -> str:
    trimmed = value.strip()
    if trimmed != value:
        normalizations.append(
            PLSourceStackNormalization(
                lane=lane,
                locator=locator,
                path=path,
                rule_id="POLAND.SOURCE_STACK.PRESENTATION_TRIM",
                before=value,
                after=trimmed,
            )
        )
    return trimmed


def _required_text(
    row: dict[str, object],
    key: str,
    *,
    path: str,
    lane: PLSourceStackLane,
    locator: str,
    normalizations: list[PLSourceStackNormalization],
) -> str:
    value = row.get(key)
    if not isinstance(value, str) or not value:
        _parse_fail("POLAND.SOURCE_STACK.REQUIRED_TEXT", f"{path}.{key}", "required non-empty string", value)
    if not value.strip():
        _parse_fail("POLAND.SOURCE_STACK.REQUIRED_TEXT", f"{path}.{key}", "required non-empty string", value)
    value = _record_trim(
        value,
        lane=lane,
        locator=locator,
        path=f"{path}.{key}",
        normalizations=normalizations,
    )
    if not value:
        _parse_fail("POLAND.SOURCE_STACK.REQUIRED_TEXT", f"{path}.{key}", "required non-empty string", value)
    return value


def _required_term(row: dict[str, object], *, path: str) -> int:
    value = row.get("term")
    if isinstance(value, bool) or not isinstance(value, int) or value < 1:
        _parse_fail("POLAND.SOURCE_STACK.TERM_REQUIRED", f"{path}.term", "term must be a positive integer", value)
    return value


def _number_text(
    value: object,
    *,
    path: str,
    lane: PLSourceStackLane,
    locator: str,
    normalizations: list[PLSourceStackNormalization],
) -> str:
    if isinstance(value, bool):
        _parse_fail("POLAND.SOURCE_STACK.NUMBER_REQUIRED", path, "document number cannot be boolean", value)
    if isinstance(value, int):
        if value < 1:
            _parse_fail("POLAND.SOURCE_STACK.NUMBER_REQUIRED", path, "document number must be positive", value)
        return str(value)
    if not isinstance(value, str) or not value:
        _parse_fail("POLAND.SOURCE_STACK.NUMBER_REQUIRED", path, "document number must be a non-empty string or positive integer", value)
    if not value.strip():
        _parse_fail("POLAND.SOURCE_STACK.NUMBER_REQUIRED", path, "document number must be non-empty", value)
    value = _record_trim(
        value,
        lane=lane,
        locator=locator,
        path=path,
        normalizations=normalizations,
    )
    if not value:
        _parse_fail("POLAND.SOURCE_STACK.NUMBER_REQUIRED", path, "document number must be non-empty", value)
    if not _valid_source_number(value):
        _parse_fail(
            "POLAND.SOURCE_STACK.NUMBER_FORMAT",
            path,
            "document number has an unsupported source component",
            value,
        )
    return value


def _required_number(
    row: dict[str, object],
    *,
    path: str,
    lane: PLSourceStackLane,
    locator: str,
    normalizations: list[PLSourceStackNormalization],
) -> str:
    return _number_text(
        row.get("number"),
        path=f"{path}.number",
        lane=lane,
        locator=locator,
        normalizations=normalizations,
    )


def _optional_text(
    row: dict[str, object],
    key: str,
    *,
    path: str,
    lane: PLSourceStackLane,
    locator: str,
    normalizations: list[PLSourceStackNormalization],
) -> str | None:
    value = row.get(key)
    if value is None:
        return None
    if not isinstance(value, str):
        _parse_fail("POLAND.SOURCE_STACK.OPTIONAL_TEXT", f"{path}.{key}", "optional field must be a string", value)
    if value and not value.strip():
        _parse_fail("POLAND.SOURCE_STACK.OPTIONAL_TEXT", f"{path}.{key}", "optional field cannot contain only whitespace", value)
    trimmed = _record_trim(
        value,
        lane=lane,
        locator=locator,
        path=f"{path}.{key}",
        normalizations=normalizations,
    )
    return trimmed


def _string_array(
    row: dict[str, object],
    key: str,
    *,
    path: str,
    lane: PLSourceStackLane,
    locator: str,
    normalizations: list[PLSourceStackNormalization],
) -> tuple[str, ...]:
    value = row.get(key)
    if value is None:
        return ()
    values = _array(value, path=f"{path}.{key}")
    result: list[str] = []
    for index, item in enumerate(values):
        if not isinstance(item, str) or not item:
            _parse_fail(
                "POLAND.SOURCE_STACK.STRING_ARRAY_ITEM",
                f"{path}.{key}[{index}]",
                "array item must be a non-empty string",
                item,
            )
        if not item.strip():
            _parse_fail(
                "POLAND.SOURCE_STACK.STRING_ARRAY_ITEM",
                f"{path}.{key}[{index}]",
                "array item cannot contain only whitespace",
                item,
            )
        trimmed = _record_trim(
            item,
            lane=lane,
            locator=locator,
            path=f"{path}.{key}[{index}]",
            normalizations=normalizations,
        )
        result.append(trimmed)
    return tuple(result)


def _optional_bool(row: dict[str, object], key: str, *, path: str) -> bool | None:
    value = row.get(key)
    if value is None:
        return None
    if not isinstance(value, bool):
        _parse_fail("POLAND.SOURCE_STACK.OPTIONAL_BOOL", f"{path}.{key}", "optional field must be a boolean", value)
    return value


def _raw_payload(row: dict[str, object], *, path: str) -> dict[str, JsonValue]:
    value = _json_value(row, path=path)
    if not isinstance(value, dict):
        _parse_fail("POLAND.SOURCE_STACK.RAW_OBJECT_REQUIRED", path, "internal raw payload is not an object", value)
    return cast(dict[str, JsonValue], value)


def _lane_for_response(kind: PLSejmResponseKind) -> PLSourceStackLane:
    if kind in {PLSejmResponseKind.PRINT_INDEX, PLSejmResponseKind.PRINT}:
        return PLSourceStackLane.SEJM_PRINT
    return PLSourceStackLane.SEJM_PROCESS


def _residual(
    *,
    lane: PLSourceStackLane,
    locator: str,
    error: PLSejmResponseParseError,
) -> PLSourceStackResidual:
    return PLSourceStackResidual(
        lane=lane,
        locator=f"{locator}#{error.path}",
        rule_id=error.rule_id,
        reason=error.reason,
        snippet=error.snippet,
    )


def _parse_print_record(
    value: object,
    *,
    locator: str,
    path: str,
    normalizations: list[PLSourceStackNormalization],
) -> tuple[PLSejmPrintEvidence | None, tuple[PLSourceStackResidual, ...]]:
    try:
        row = _object(value, path=path)
        term = _required_term(row, path=path)
        number = _required_number(
            row,
            path=path,
            lane=PLSourceStackLane.SEJM_PRINT,
            locator=locator,
            normalizations=normalizations,
        )
        title = _required_text(
            row,
            "title",
            path=path,
            lane=PLSourceStackLane.SEJM_PRINT,
            locator=locator,
            normalizations=normalizations,
        )
        nested_rows: list[PLSejmPrintEvidence] = []
        residuals: list[PLSourceStackResidual] = []
        nested = row.get("additionalPrints")
        if nested is not None:
            for index, item in enumerate(_array(nested, path=f"{path}.additionalPrints")):
                parsed, nested_residuals = _parse_print_record(
                    item,
                    locator=locator,
                    path=f"{path}.additionalPrints[{index}]",
                    normalizations=normalizations,
                )
                residuals.extend(nested_residuals)
                if parsed is not None:
                    nested_rows.append(parsed)
        result = PLSejmPrintEvidence(
            term=term,
            number=number,
            title=title,
            document_date=_optional_text(
                row,
                "documentDate",
                path=path,
                lane=PLSourceStackLane.SEJM_PRINT,
                locator=locator,
                normalizations=normalizations,
            ),
            delivery_date=_optional_text(
                row,
                "deliveryDate",
                path=path,
                lane=PLSourceStackLane.SEJM_PRINT,
                locator=locator,
                normalizations=normalizations,
            ),
            change_date=_optional_text(
                row,
                "changeDate",
                path=path,
                lane=PLSourceStackLane.SEJM_PRINT,
                locator=locator,
                normalizations=normalizations,
            ),
            process_prints=_string_array(
                row,
                "processPrint",
                path=path,
                lane=PLSourceStackLane.SEJM_PRINT,
                locator=locator,
                normalizations=normalizations,
            ),
            attachments=_string_array(
                row,
                "attachments",
                path=path,
                lane=PLSourceStackLane.SEJM_PRINT,
                locator=locator,
                normalizations=normalizations,
            ),
            additional_prints=tuple(nested_rows),
            source_locator=locator,
            raw_payload=_raw_payload(row, path=path),
        )
    except PLSejmResponseParseError as exc:
        return None, (_residual(lane=PLSourceStackLane.SEJM_PRINT, locator=locator, error=exc),)
    except ValueError as exc:
        error = PLSejmResponseParseError(
            rule_id="POLAND.SOURCE_STACK.PRINT_RECORD_INVALID",
            path=path,
            reason=str(exc),
        )
        return None, (_residual(lane=PLSourceStackLane.SEJM_PRINT, locator=locator, error=error),)
    return result, tuple(residuals)


def _link_evidence(
    value: object,
    *,
    path: str,
    locator: str,
    normalizations: list[PLSourceStackNormalization],
) -> PLSejmLinkEvidence:
    row = _object(value, path=path)
    return PLSejmLinkEvidence(
        href=_required_text(
            row,
            "href",
            path=path,
            lane=PLSourceStackLane.SEJM_PROCESS,
            locator=locator,
            normalizations=normalizations,
        ),
        relation=_required_text(
            row,
            "rel",
            path=path,
            lane=PLSourceStackLane.SEJM_PROCESS,
            locator=locator,
            normalizations=normalizations,
        ),
    )


def _related_document_evidence(
    value: object,
    *,
    path: str,
    locator: str,
    normalizations: list[PLSourceStackNormalization],
) -> PLSejmRelatedDocumentEvidence:
    row = _object(value, path=path)
    return PLSejmRelatedDocumentEvidence(
        number=_number_text(
            row.get("number"),
            path=f"{path}.number",
            lane=PLSourceStackLane.SEJM_PROCESS,
            locator=locator,
            normalizations=normalizations,
        ),
        registered_date=_optional_text(
            row,
            "registeredDate",
            path=path,
            lane=PLSourceStackLane.SEJM_PROCESS,
            locator=locator,
            normalizations=normalizations,
        ),
    )


def _links_array(
    row: dict[str, object],
    *,
    path: str,
    locator: str,
    normalizations: list[PLSourceStackNormalization],
) -> tuple[PLSejmLinkEvidence, ...]:
    key = "links"
    value = row.get(key)
    if value is None:
        return ()
    values = _array(value, path=f"{path}.{key}")
    parsed: list[PLSejmLinkEvidence] = []
    for index, item in enumerate(values):
        parsed.append(
            _link_evidence(
                item,
                path=f"{path}.{key}[{index}]",
                locator=locator,
                normalizations=normalizations,
            )
        )
    return tuple(parsed)


def _related_documents_array(
    row: dict[str, object],
    *,
    path: str,
    locator: str,
    normalizations: list[PLSourceStackNormalization],
) -> tuple[PLSejmRelatedDocumentEvidence, ...]:
    key = "otherDocuments"
    value = row.get(key)
    if value is None:
        return ()
    values = _array(value, path=f"{path}.{key}")
    parsed: list[PLSejmRelatedDocumentEvidence] = []
    for index, item in enumerate(values):
        parsed.append(
            _related_document_evidence(
                item,
                path=f"{path}.{key}[{index}]",
                locator=locator,
                normalizations=normalizations,
            )
        )
    return tuple(parsed)


def _parse_process_record(
    value: object,
    *,
    locator: str,
    path: str,
    normalizations: list[PLSourceStackNormalization],
) -> tuple[PLSejmProcessEvidence | None, tuple[PLSourceStackResidual, ...]]:
    try:
        row = _object(value, path=path)
        result = PLSejmProcessEvidence(
            term=_required_term(row, path=path),
            number=_required_number(
                row,
                path=path,
                lane=PLSourceStackLane.SEJM_PROCESS,
                locator=locator,
                normalizations=normalizations,
            ),
            title=_required_text(
                row,
                "title",
                path=path,
                lane=PLSourceStackLane.SEJM_PROCESS,
                locator=locator,
                normalizations=normalizations,
            ),
            title_final=_optional_text(row, "titleFinal", path=path, lane=PLSourceStackLane.SEJM_PROCESS, locator=locator, normalizations=normalizations),
            eli=_optional_text(row, "ELI", path=path, lane=PLSourceStackLane.SEJM_PROCESS, locator=locator, normalizations=normalizations),
            address=_optional_text(row, "address", path=path, lane=PLSourceStackLane.SEJM_PROCESS, locator=locator, normalizations=normalizations),
            display_address=_optional_text(row, "displayAddress", path=path, lane=PLSourceStackLane.SEJM_PROCESS, locator=locator, normalizations=normalizations),
            description=_optional_text(row, "description", path=path, lane=PLSourceStackLane.SEJM_PROCESS, locator=locator, normalizations=normalizations),
            eu_type=_optional_text(row, "UE", path=path, lane=PLSourceStackLane.SEJM_PROCESS, locator=locator, normalizations=normalizations),
            document_date=_optional_text(row, "documentDate", path=path, lane=PLSourceStackLane.SEJM_PROCESS, locator=locator, normalizations=normalizations),
            process_start_date=_optional_text(row, "processStartDate", path=path, lane=PLSourceStackLane.SEJM_PROCESS, locator=locator, normalizations=normalizations),
            change_date=_optional_text(row, "changeDate", path=path, lane=PLSourceStackLane.SEJM_PROCESS, locator=locator, normalizations=normalizations),
            document_type=_optional_text(row, "documentType", path=path, lane=PLSourceStackLane.SEJM_PROCESS, locator=locator, normalizations=normalizations),
            document_type_enum=_optional_text(row, "documentTypeEnum", path=path, lane=PLSourceStackLane.SEJM_PROCESS, locator=locator, normalizations=normalizations),
            comments=_optional_text(row, "comments", path=path, lane=PLSourceStackLane.SEJM_PROCESS, locator=locator, normalizations=normalizations),
            web_generated_date=_optional_text(row, "webGeneratedDate", path=path, lane=PLSourceStackLane.SEJM_PROCESS, locator=locator, normalizations=normalizations),
            closure_date=_optional_text(row, "closureDate", path=path, lane=PLSourceStackLane.SEJM_PROCESS, locator=locator, normalizations=normalizations),
            passed=_optional_bool(row, "passed", path=path),
            legislative_committee=_optional_bool(row, "legislativeCommittee", path=path),
            links=_links_array(row, path=path, locator=locator, normalizations=normalizations),
            other_documents=_related_documents_array(row, path=path, locator=locator, normalizations=normalizations),
            source_locator=locator,
            raw_payload=_raw_payload(row, path=path),
        )
    except PLSejmResponseParseError as exc:
        return None, (_residual(lane=PLSourceStackLane.SEJM_PROCESS, locator=locator, error=exc),)
    except ValueError as exc:
        error = PLSejmResponseParseError(
            rule_id="POLAND.SOURCE_STACK.PROCESS_RECORD_INVALID",
            path=path,
            reason=str(exc),
        )
        return None, (_residual(lane=PLSourceStackLane.SEJM_PROCESS, locator=locator, error=error),)
    return result, ()


def parse_poland_sejm_response_bytes(
    payload: bytes,
    *,
    kind: PLSejmResponseKind,
    locator: str,
) -> PLSejmResponseParseResult:
    """Parse one Sejm print/process response into evidence and residuals.

    The parser is deliberately source-local and total: a valid sibling row is
    retained when another row is malformed, while every rejected row gets a
    stable residual.  The returned records are preparatory evidence only and
    never become Polish legal-state operations.
    """

    if not locator:
        raise ValueError("Sejm response locator is required")
    lane = _lane_for_response(kind)
    try:
        root = _decode_json(payload)
    except PLSejmResponseParseError as exc:
        return PLSejmResponseParseResult(
            kind=kind,
            locator=locator,
            print_rows=(),
            process_rows=(),
            residuals=(_residual(lane=lane, locator=locator, error=exc),),
        )

    values: list[object]
    if kind in {PLSejmResponseKind.PRINT_INDEX, PLSejmResponseKind.PROCESS_INDEX}:
        try:
            values = _array(root, path="<root>")
        except PLSejmResponseParseError as exc:
            return PLSejmResponseParseResult(
                kind=kind,
                locator=locator,
                print_rows=(),
                process_rows=(),
                residuals=(_residual(lane=lane, locator=locator, error=exc),),
            )
    else:
        values = [root]

    print_rows: list[PLSejmPrintEvidence] = []
    process_rows: list[PLSejmProcessEvidence] = []
    residuals: list[PLSourceStackResidual] = []
    normalizations: list[PLSourceStackNormalization] = []
    for index, value in enumerate(values):
        path = f"[{index}]" if kind in {PLSejmResponseKind.PRINT_INDEX, PLSejmResponseKind.PROCESS_INDEX} else "<root>"
        if kind in {PLSejmResponseKind.PRINT_INDEX, PLSejmResponseKind.PRINT}:
            parsed, row_residuals = _parse_print_record(
                value,
                locator=locator,
                path=path,
                normalizations=normalizations,
            )
            if parsed is not None:
                print_rows.append(parsed)
        else:
            parsed, row_residuals = _parse_process_record(
                value,
                locator=locator,
                path=path,
                normalizations=normalizations,
            )
            if parsed is not None:
                process_rows.append(parsed)
        residuals.extend(row_residuals)

    return PLSejmResponseParseResult(
        kind=kind,
        locator=locator,
        print_rows=tuple(print_rows),
        process_rows=tuple(process_rows),
        residuals=tuple(residuals),
        normalizations=tuple(normalizations),
    )


def parse_poland_sejm_response_archive(
    archive: PLSejmResponseArchive,
    *,
    kind: PLSejmResponseKind,
    locator: str,
) -> PLSejmResponseParseResult:
    """Parse one exact archived Sejm response, preserving a missing-byte row."""

    payload = archive.get(locator)
    if payload is None:
        return PLSejmResponseParseResult(
            kind=kind,
            locator=locator,
            print_rows=(),
            process_rows=(),
            residuals=(
                PLSourceStackResidual(
                    lane=_lane_for_response(kind),
                    locator=locator,
                    rule_id="POLAND.SOURCE_STACK.RESPONSE_BYTES_MISSING",
                    reason="the exact Sejm response locator is absent from the archive",
                ),
            ),
        )
    return parse_poland_sejm_response_bytes(payload, kind=kind, locator=locator)


def parse_poland_sejm_response_farchive(
    archive_path: Path,
    *,
    kind: PLSejmResponseKind,
    locator: str,
) -> PLSejmResponseParseResult:
    """Read one Sejm response from a read-only ``farchive``."""

    from farchive import Farchive

    with Farchive(archive_path, readonly=True) as archive:
        return parse_poland_sejm_response_archive(
            cast(PLSejmResponseArchive, archive),
            kind=kind,
            locator=locator,
        )


def observe_poland_source_stack_bytes(
    *,
    lane: PLSourceStackLane,
    locator: str,
    source_id: str,
    observed_at: str,
    payload: bytes,
    authority_status: str,
) -> PLSourceStackObservation:
    """Create a byte witness; no source lane is silently upgraded."""

    if type(payload) is not bytes:
        raise TypeError("source-stack payload must be bytes")
    return PLSourceStackObservation(
        lane=lane,
        locator=locator,
        observed_at=observed_at,
        payload_sha256=sha256(payload).hexdigest(),
        byte_count=len(payload),
        source_id=source_id,
        authority_status=authority_status,
    )


__all__ = [
    "PLEuRelationEvidence",
    "PL_EU_RELATION_CATEGORIES",
    "PLSejmPrintRef",
    "PLSejmLinkEvidence",
    "PLSejmRelatedDocumentEvidence",
    "PLSejmPrintEvidence",
    "PLSejmProcessEvidence",
    "PLSejmResponseKind",
    "PLSejmResponseArchive",
    "PLSejmResponseParseError",
    "PLSejmResponseParseResult",
    "PLSourceStackRequest",
    "PLSourceStackRequestKind",
    "PLSourceStackLane",
    "PLSourceStackObservation",
    "PLSourceStackNormalization",
    "PLSourceStackResidual",
    "POLAND_SOURCE_STACK_SCHEMA",
    "build_poland_isap_request",
    "build_poland_ppiop_tk_request",
    "build_poland_rpl_request",
    "build_poland_eu_relation_request",
    "discover_poland_eu_relations",
    "build_poland_sejm_print_requests",
    "build_poland_sejm_term_page_requests",
    "build_poland_sejm_term_requests",
    "observe_poland_source_stack_bytes",
    "parse_poland_sejm_response_bytes",
    "parse_poland_sejm_response_archive",
    "parse_poland_sejm_response_farchive",
]
