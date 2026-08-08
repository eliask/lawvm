"""LawVM Semantic API — public domain types (layer A).

Versioned DTOs shared by the Python service protocol (``service.py``), the HTTP
adapter (``app.py``), and the remote client (``sdk.py``). No framework imports,
no pydantic — frozen dataclasses + slots (repo convention, cf.
``core/compile_metadata.py``).

Design notes:
- The ``state`` result carries the ``lawvm.provision_state.v1`` seam payload as
  a documented, opaque value. Re-typing that large, versioned, hash-pinned
  contract would drift; the payload schema IS the witnessed contract
  (AGENTS.md §1.9: local JSON projection plumbing, named and witnessed).
- ``to_jsonable`` / ``canonical_json`` provide deterministic serialization used
  by the envelope and the ETag computation.
"""

from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass, is_dataclass
from datetime import datetime, timezone
from typing import Any, Mapping, Union, cast

JsonValue = Union[str, int, float, bool, None, "list[JsonValue]", "dict[str, JsonValue]"]

# Closed maturity vocabulary (pro note b §8). Not marketing text.
MATURITY_STABLE = "stable"
MATURITY_PREVIEW = "preview"
MATURITY_EXPERIMENTAL = "experimental"
MATURITY_UNSUPPORTED = "unsupported"
MATURITY_DEGRADED = "degraded"
MATURITY_VOCAB: frozenset[str] = frozenset(
    {MATURITY_STABLE, MATURITY_PREVIEW, MATURITY_EXPERIMENTAL, MATURITY_UNSUPPORTED, MATURITY_DEGRADED}
)

# Resolve outcome statuses.
RESOLVE_RESOLVED = "resolved"
RESOLVE_AMBIGUOUS = "ambiguous"
RESOLVE_UNRESOLVED = "unresolved"
RESOLVE_INVALID = "invalid"
RESOLVE_STATUS_VOCAB: frozenset[str] = frozenset(
    {RESOLVE_RESOLVED, RESOLVE_AMBIGUOUS, RESOLVE_UNRESOLVED, RESOLVE_INVALID}
)

# Detail levels (CONSULT_QUERIES.md Q4). Applied to the potentially large
# projections only; small control resources keep one fixed shape. A lower
# level omits data but never improves a claim/coverage/certificate disposition.
DETAIL_SUMMARY = "summary"
DETAIL_STANDARD = "standard"
DETAIL_AUDIT = "audit"
DETAIL_LEVELS: frozenset[str] = frozenset({DETAIL_SUMMARY, DETAIL_STANDARD, DETAIL_AUDIT})


def normalize_detail(requested: object) -> str:
    if not isinstance(requested, str) or requested not in DETAIL_LEVELS:
        raise QueryValidationError(f"detail: must be one of {sorted(DETAIL_LEVELS)}")
    return requested


class QueryValidationError(ValueError):
    """A request body did not form a valid domain query. Maps to HTTP 422."""


def _check_type(name: str, value: object, expected: type | tuple[type, ...]) -> Any:
    if not isinstance(value, expected):
        raise QueryValidationError(f"{name}: expected {getattr(expected, '__name__', expected)}, got {type(value).__name__}")
    return value


def to_jsonable(obj: Any) -> JsonValue:
    """Convert domain objects (dataclasses/tuples/lists/dicts/primitives) to JSON values."""
    if obj is None or isinstance(obj, (bool, int, str)):
        return obj
    if isinstance(obj, float):
        return obj
    if isinstance(obj, tuple):
        return [to_jsonable(v) for v in obj]
    if isinstance(obj, list):
        return [to_jsonable(v) for v in obj]
    if is_dataclass(obj):
        if isinstance(obj, type):
            raise TypeError(f"unexpected dataclass type {obj}")
        out: dict[str, JsonValue] = {}
        for f in getattr(obj, "__dataclass_fields__", {}):
            out[f] = to_jsonable(getattr(obj, f))
        return out
    if isinstance(obj, dict):
        return {str(k): to_jsonable(v) for k, v in obj.items()}
    if isinstance(obj, Mapping):
        return {str(k): to_jsonable(v) for k, v in obj.items()}
    raise TypeError(f"cannot serialize {type(obj).__name__}")


def canonical_json(obj: Any) -> str:
    """Deterministic JSON encoding (sorted keys) for ETag/hash use."""
    return json.dumps(to_jsonable(obj), sort_keys=True, ensure_ascii=True, separators=(",", ":"))


def sha256_hex(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def iso_utc_now() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z")


# ---------------------------------------------------------------------------
# Release identity
# ---------------------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class ReleaseIdentity:
    """Honest release identity for slice 1.

    ``immutable`` is False until a real immutable release registry exists; the
    id pins engine + data snapshot so responses are cacheable and traceable.
    """

    release_id: str
    engine: str
    engine_version: str
    data_snapshot: str
    immutable: bool
    note: str = ""


# ---------------------------------------------------------------------------
# Health / readiness / capabilities
# ---------------------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class Readiness:
    ok: bool
    checks: tuple[tuple[str, str], ...] = ()


@dataclass(frozen=True, slots=True)
class CapabilitiesResult:
    api_version: str
    jurisdiction: str
    languages: tuple[str, ...]
    selection_profiles: tuple[str, ...]
    operations: tuple[tuple[str, str], ...]  # (operation, maturity)


# ---------------------------------------------------------------------------
# Resolve
# ---------------------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class ResolveQuery:
    reference: str
    jurisdiction: str = "fi"
    work: str | None = None  # optional work context for provision refs

    @classmethod
    def from_dict(cls, d: Mapping[str, object]) -> "ResolveQuery":
        reference = d.get("reference")
        reference = _check_type("reference", reference, str)
        if not reference:
            raise QueryValidationError("reference: must be non-empty")
        jurisdiction = d.get("jurisdiction", "fi")
        jurisdiction = _check_type("jurisdiction", jurisdiction, str)
        work = d.get("work")
        if work is not None:
            work = _check_type("work", work, str)
        return cls(reference=reference.strip(), jurisdiction=str(jurisdiction), work=str(work) if work else None)


@dataclass(frozen=True, slots=True)
class ResolvedRef:
    kind: str  # work | provision | government_proposal | other
    status: str
    canonical_id: str | None = None
    engine_id: str | None = None
    address: str | None = None
    display: str = ""
    note: str = ""


@dataclass(frozen=True, slots=True)
class ResolveResult:
    reference: str
    jurisdiction: str
    outcome: ResolvedRef


# ---------------------------------------------------------------------------
# State
# ---------------------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class StateQuery:
    statute_id: str  # public canonical form (num/year)
    provision: str  # LegalAddress string, e.g. "chapter:3/section:1"
    as_of: str  # YYYY-MM-DD
    jurisdiction: str = "fi"
    query_type: str = "governing"
    territory: str | None = None
    include_ir: bool = False
    detail: str = DETAIL_STANDARD

    @classmethod
    def from_dict(cls, d: Mapping[str, object]) -> "StateQuery":
        statute_id = d.get("statute_id")
        statute_id = _check_type("statute_id", statute_id, str)
        if not statute_id:
            raise QueryValidationError("statute_id: must be non-empty")
        provision = d.get("provision")
        provision = _check_type("provision", provision, str)
        if not provision:
            raise QueryValidationError("provision: must be non-empty")
        as_of = d.get("as_of")
        as_of = _check_type("as_of", as_of, str)
        if not _is_iso_date(as_of):
            raise QueryValidationError("as_of: must be YYYY-MM-DD")
        jurisdiction = d.get("jurisdiction", "fi")
        jurisdiction = _check_type("jurisdiction", jurisdiction, str)
        query_type = d.get("query_type", "governing")
        query_type = _check_type("query_type", query_type, str)
        if query_type not in {"governing", "in_force"}:
            raise QueryValidationError(f"query_type: must be 'governing' or 'in_force', got {query_type!r}")
        territory = d.get("territory")
        if territory is not None:
            territory = _check_type("territory", territory, str)
        include_ir = d.get("include_ir", False)
        include_ir = _check_type("include_ir", include_ir, bool)
        detail = normalize_detail(d.get("detail", DETAIL_STANDARD))
        return cls(
            statute_id=str(statute_id).strip(),
            provision=str(provision).strip(),
            as_of=str(as_of).strip(),
            jurisdiction=str(jurisdiction),
            query_type=str(query_type),
            territory=str(territory) if territory else None,
            include_ir=bool(include_ir),
            detail=detail,
        )


def _is_iso_date(value: str) -> bool:
    if len(value) != 10 or value[4] != "-" or value[7] != "-":
        return False
    try:
        datetime.strptime(value, "%Y-%m-%d")
    except ValueError:
        return False
    return True


@dataclass(frozen=True, slots=True)
class StateResult:
    query: StateQuery
    release: ReleaseIdentity
    payload: Mapping[str, object]  # lawvm.provision_state.v1 seam payload

    @property
    def status(self) -> str:
        value = self.payload.get("provision_status") or self.payload.get("status")
        return str(value or "")

    @property
    def spec_version(self) -> str:
        return str(self.payload.get("spec_version") or "")


# ---------------------------------------------------------------------------
# Timeline / work
# ---------------------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class TimelineQuery:
    statute_id: str
    provision: str  # exact address within the transition-graph db
    jurisdiction: str = "fi"
    detail: str = DETAIL_STANDARD

    @classmethod
    def from_dict(cls, d: Mapping[str, object]) -> "TimelineQuery":
        statute_id = d.get("statute_id")
        statute_id = _check_type("statute_id", statute_id, str)
        if not statute_id:
            raise QueryValidationError("statute_id: must be non-empty")
        provision = d.get("provision")
        provision = _check_type("provision", provision, str)
        if not provision:
            raise QueryValidationError("provision: must be non-empty for timeline")
        jurisdiction = d.get("jurisdiction", "fi")
        jurisdiction = _check_type("jurisdiction", jurisdiction, str)
        detail = normalize_detail(d.get("detail", DETAIL_STANDARD))
        return cls(
            statute_id=str(statute_id).strip(),
            provision=str(provision).strip(),
            jurisdiction=str(jurisdiction),
            detail=detail,
        )


@dataclass(frozen=True, slots=True)
class TimelineVersion:
    effective: str
    expires: str | None
    content_hash: str | None
    content_state: str  # live | tombstone
    action: str | None = None
    source_id: str | None = None
    source_ref: str | None = None


@dataclass(frozen=True, slots=True)
class TimelineResult:
    statute_id: str
    provision: str
    change_dates: tuple[str, ...]
    versions: tuple[TimelineVersion, ...]
    derived: bool = True


@dataclass(frozen=True, slots=True)
class WorkSummary:
    statute_id: str  # canonical num/year
    engine_id: str
    title: str
    jurisdiction: str
    change_dates: tuple[str, ...]
    current_url: str = ""
    amendment_url: str = ""


# ---------------------------------------------------------------------------
# Batch
# ---------------------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class BatchItem:
    key: str
    op: str  # resolve | state | timeline
    query: ResolveQuery | StateQuery | TimelineQuery


@dataclass(frozen=True, slots=True)
class BatchResultItem:
    key: str
    op: str
    ok: bool
    data: JsonValue | None = None
    error: str | None = None


@dataclass(frozen=True, slots=True)
class BatchResult:
    release: ReleaseIdentity
    items: tuple[BatchResultItem, ...]


# ---------------------------------------------------------------------------
# Structure (slice 2) — per-date whole-work TOC / address projection
# ---------------------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class StructureQuery:
    statute_id: str
    as_of: str  # YYYY-MM-DD
    jurisdiction: str = "fi"

    @classmethod
    def from_dict(cls, d: Mapping[str, object]) -> "StructureQuery":
        statute_id = _check_type("statute_id", d.get("statute_id"), str)
        if not statute_id:
            raise QueryValidationError("statute_id: must be non-empty")
        as_of = _check_type("as_of", d.get("as_of"), str)
        if not _is_iso_date(as_of):
            raise QueryValidationError("as_of: must be YYYY-MM-DD")
        jurisdiction = _check_type("jurisdiction", d.get("jurisdiction", "fi"), str)
        return cls(statute_id=statute_id.strip(), as_of=as_of.strip(), jurisdiction=jurisdiction)


@dataclass(frozen=True, slots=True)
class StructureNode:
    address: str
    kind: str
    label: str
    num: str
    heading: str


@dataclass(frozen=True, slots=True)
class StructureResult:
    statute_id: str
    as_of: str
    nodes: tuple[StructureNode, ...]


# ---------------------------------------------------------------------------
# Compare (slice 2) — two-state selector + diff + change atoms
# ---------------------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class StateSelector:
    statute_id: str
    provision: str
    as_of: str
    jurisdiction: str = "fi"
    query_type: str = "governing"
    territory: str | None = None

    @classmethod
    def from_dict(cls, d: Mapping[str, object]) -> "StateSelector":
        query = StateQuery.from_dict(
            {
                "statute_id": d.get("statute_id"),
                "provision": d.get("provision"),
                "as_of": d.get("as_of"),
                "jurisdiction": d.get("jurisdiction", "fi"),
                "query_type": d.get("query_type", "governing"),
                "territory": d.get("territory"),
            }
        )
        return cls(
            statute_id=query.statute_id,
            provision=query.provision,
            as_of=query.as_of,
            jurisdiction=query.jurisdiction,
            query_type=query.query_type,
            territory=query.territory,
        )


@dataclass(frozen=True, slots=True)
class CompareQuery:
    left: StateSelector
    right: StateSelector
    detail: str = DETAIL_STANDARD

    @classmethod
    def from_dict(cls, d: Mapping[str, object]) -> "CompareQuery":
        left = _check_type("left", d.get("left"), dict)
        right = _check_type("right", d.get("right"), dict)
        detail = normalize_detail(d.get("detail", DETAIL_STANDARD))
        return cls(
            left=StateSelector.from_dict(cast(Mapping[str, object], left)),
            right=StateSelector.from_dict(cast(Mapping[str, object], right)),
            detail=detail,
        )


@dataclass(frozen=True, slots=True)
class ChangeAtom:
    effective_date: str
    action: str
    target_address: str
    transition_id: str
    source_id: str | None = None
    source_ref: str | None = None
    pre_hash: str | None = None
    post_hash: str | None = None


@dataclass(frozen=True, slots=True)
class CompareResult:
    statute_id: str
    provision: str
    left_status: str
    right_status: str
    diff: str  # unified diff between the two rendered texts ('' if not comparable)
    change_atoms: tuple[ChangeAtom, ...]
    derived: bool = True


# ---------------------------------------------------------------------------
# Documents / effects (slice 2/3) — derived over transition-graph source artifacts
# ---------------------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class Effect:
    work_id: str
    transition_id: str
    effective_date: str
    action: str
    target_address: str
    pre_hash: str | None = None
    post_hash: str | None = None
    source_id: str | None = None
    source_ref: str | None = None


@dataclass(frozen=True, slots=True)
class EffectsResult:
    document_id: str
    document_kind: str | None
    title: str | None
    works: tuple[str, ...]
    effects: tuple[Effect, ...]
    derived: bool = True


@dataclass(frozen=True, slots=True)
class Document:
    document_id: str
    kind: str  # statute | amendment
    title: str
    url: str
    published_on: str
    works: tuple[str, ...]  # served works that reference this document


@dataclass(frozen=True, slots=True)
class DocumentsResult:
    documents: tuple[Document, ...]


@dataclass(frozen=True, slots=True)
class ProvisionLinksResult:
    document_id: str
    links: tuple[tuple[str, str], ...]  # (work_id, address)
    derived: bool = True


@dataclass(frozen=True, slots=True)
class EffectSetQuery:
    documents: tuple[str, ...]
    jurisdiction: str = "fi"

    @classmethod
    def from_dict(cls, d: Mapping[str, object]) -> "EffectSetQuery":
        raw = d.get("documents")
        if not isinstance(raw, list) or not raw:
            raise QueryValidationError("effect-sets: 'documents' must be a non-empty list of references")
        docs: list[str] = []
        for item in raw:
            if isinstance(item, str) and item.strip():
                docs.append(item.strip())
            elif isinstance(item, dict):
                value = cast(Mapping[str, object], item).get("value")
                if isinstance(value, str) and value.strip():
                    docs.append(value.strip())
        if not docs:
            raise QueryValidationError("effect-sets: no usable document references")
        jurisdiction = _check_type("jurisdiction", d.get("jurisdiction", "fi"), str)
        return cls(documents=tuple(docs), jurisdiction=jurisdiction)


@dataclass(frozen=True, slots=True)
class EffectSetResultItem:
    document_id: str
    resolved: bool
    title: str | None = None
    note: str | None = None
    effects: tuple[Effect, ...] = ()


@dataclass(frozen=True, slots=True)
class EffectSetResult:
    items: tuple[EffectSetResultItem, ...]
    unresolved: tuple[str, ...]
    coverage: str  # complete | partial
    derived: bool = True


# ---------------------------------------------------------------------------
# Search / events / upcoming / exports (slice 3) — derived over served works
# ---------------------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class SearchQuery:
    q: str
    jurisdiction: str = "fi"
    max_hits: int = 50
    cursor: str | None = None  # opaque resume token bound to (release, jurisdiction, q)
    detail: str = DETAIL_STANDARD

    @classmethod
    def from_dict(cls, d: Mapping[str, object]) -> "SearchQuery":
        q = _check_type("q", d.get("q"), str)
        if not q.strip():
            raise QueryValidationError("search: 'q' must be non-empty")
        jurisdiction = _check_type("jurisdiction", d.get("jurisdiction", "fi"), str)
        max_hits = _coerce_int(d.get("max_hits", 50), "max_hits")
        cursor = d.get("cursor")
        if cursor in (None, ""):
            cursor = None
        else:
            cursor = _check_type("cursor", cursor, str)
        detail = normalize_detail(d.get("detail", DETAIL_STANDARD))
        return cls(
            q=q.strip(),
            jurisdiction=jurisdiction,
            max_hits=max(1, min(int(max_hits), 200)),
            cursor=str(cursor) if cursor else None,
            detail=detail,
        )


@dataclass(frozen=True, slots=True)
class SearchHit:
    work_id: str
    date: str
    address: str
    snippet: str


@dataclass(frozen=True, slots=True)
class SearchResult:
    q: str
    hits: tuple[SearchHit, ...]
    works: tuple[str, ...] = ()
    works_inspected: int = 0
    bytes_inspected: int = 0
    scan_complete: bool = True  # False when the hit limit cut the scan short
    has_more: bool = False
    next_cursor: str | None = None
    derived: bool = True


@dataclass(frozen=True, slots=True)
class EventsQuery:
    jurisdiction: str = "fi"
    since_date: str | None = None
    cursor: str | None = None  # opaque token bound to (release, jurisdiction, since_date)
    limit: int = 50

    @classmethod
    def from_dict(cls, d: Mapping[str, object]) -> "EventsQuery":
        jurisdiction = _check_type("jurisdiction", d.get("jurisdiction", "fi"), str)
        since_date = d.get("since_date")
        if since_date in (None, ""):
            since_date = None
        else:
            since_date = _check_type("since_date", since_date, str)
            if not _is_iso_date(since_date):
                raise QueryValidationError("since_date: must be YYYY-MM-DD")
        cursor = d.get("cursor")
        if cursor in (None, ""):
            cursor = None
        else:
            cursor = _check_type("cursor", cursor, str)
        limit = _coerce_int(d.get("limit", 50), "limit")
        return cls(
            jurisdiction=jurisdiction,
            since_date=str(since_date) if since_date else None,
            cursor=str(cursor) if cursor else None,
            limit=max(1, min(limit, 500)),
        )


def _coerce_int(value: object, name: str) -> int:
    if isinstance(value, int):
        return value
    if isinstance(value, str) and value.strip().lstrip("-").isdigit():
        return int(value)
    raise QueryValidationError(f"{name}: must be an integer")


@dataclass(frozen=True, slots=True)
class Event:
    event_id: str
    work_id: str
    date: str
    kind: str  # transition
    action: str
    target_address: str
    transition_id: str
    source_id: str | None = None


@dataclass(frozen=True, slots=True)
class EventsResult:
    events: tuple[Event, ...]
    next_cursor: str | None  # opaque, release+query bound; None when exhausted
    has_more: bool
    derived: bool = True


@dataclass(frozen=True, slots=True)
class UpcomingEffectsResult:
    as_of: str
    effects: tuple[Effect, ...]
    derived: bool = True


@dataclass(frozen=True, slots=True)
class ExportArtifact:
    export_id: str
    kind: str  # transition_graph
    work_id: str
    title: str
    schema: str
    media_type: str
    size_bytes: int
    sha256: str
    download_path: str  # relative URL path


@dataclass(frozen=True, slots=True)
class ExportsResult:
    artifacts: tuple[ExportArtifact, ...]
