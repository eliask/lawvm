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
from typing import Any, Mapping, Union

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
        return cls(
            statute_id=str(statute_id).strip(),
            provision=str(provision).strip(),
            as_of=str(as_of).strip(),
            jurisdiction=str(jurisdiction),
            query_type=str(query_type),
            territory=str(territory) if territory else None,
            include_ir=bool(include_ir),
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
        return cls(statute_id=str(statute_id).strip(), provision=str(provision).strip(), jurisdiction=str(jurisdiction))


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
