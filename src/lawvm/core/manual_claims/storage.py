"""Storage layer for manual claims.

Storage layout (§10 of design memo v2.2):

  data/fi/v1/manual_claims/
    objects/sha256/<CLAIM_ID>.json        # immutable claim (authoritative)
    events.jsonl                          # append-only event log (authoritative)
    states/current/<CLAIM_ID>.json        # materialized current state (regenerable)
    by-kind/<CLAIM_KIND>/<CLAIM_ID>.json  # convenience symlinks (regenerable)
    claim_precedence.yaml                 # operator-authored config (not read here)

authoritative = objects/sha256/ + events.jsonl
regenerable   = states/current/, by-kind/

Design:
  - Load-time hash verification: recompute claim_id from payload, reject mismatch.
  - Event log is append-only; existing lines are never modified.
  - State files are regenerable projections of the event log.
  - No silent drops: storage errors are raised, not logged-and-swallowed.
  - AGENTS.md §1.10: no broad try/except in non-test code.
"""
from __future__ import annotations

import json
from collections.abc import Mapping
from dataclasses import fields, is_dataclass
from datetime import date, datetime
from enum import Enum
from pathlib import Path
from typing import Dict, Iterator, Optional, Sequence, Tuple, TypeVar, cast

from lawvm.core.manual_claims.hashing import verify_claim_id
from lawvm.core.manual_claims.primitive import (
    ClaimCompositionDecision,
    ClaimConfidence,
    ClaimLayer,
    ClaimScope,
    ClaimState,
    ClaimStateEvent,
    ClaimStatus,
    ManualCompilationClaim,
    Producer,
    _ProfileTagDeprecated as ProfileTag,
    ReviewStatus,
    SourceLocator,
    SourceWitnessType,
    ValidatorStatus,
)


MANUAL_CLAIM_STRING_SEQUENCE_RULE_ID = "manual_claims.string_sequence"
MANUAL_CLAIM_DATE_SHAPE_RULE_ID = "manual_claims.date_shape"
MANUAL_CLAIM_DATETIME_SHAPE_RULE_ID = "manual_claims.datetime_shape"
MANUAL_CLAIM_REQUIRED_FIELD_RULE_ID = "manual_claims.required_field"
MANUAL_CLAIM_MAPPING_SHAPE_RULE_ID = "manual_claims.mapping_shape"
MANUAL_CLAIM_ENUM_SHAPE_RULE_ID = "manual_claims.enum_shape"
MANUAL_CLAIM_PAIR_SHAPE_RULE_ID = "manual_claims.pair_shape"
MANUAL_CLAIM_IMMUTABLE_WRITE_RULE_ID = "manual_claims.immutable_write"
_EnumT = TypeVar("_EnumT", bound=Enum)


# ---------------------------------------------------------------------------
# Serialization helpers
# ---------------------------------------------------------------------------


def _to_json_value(v: object) -> object:
    """Convert a Python value to a JSON-serializable form."""
    if isinstance(v, (str, int, float, bool, type(None))):
        return v
    if isinstance(v, (date, datetime)):
        return v.isoformat()
    if hasattr(v, "value"):  # Enum
        return v.value
    if isinstance(v, (tuple, list)):
        return [_to_json_value(x) for x in v]
    if is_dataclass(v) and not isinstance(v, type):
        return {field.name: _to_json_value(getattr(v, field.name)) for field in fields(v)}
    raise TypeError(f"Cannot serialize {type(v).__name__!r}")


def _claim_to_dict(claim: ManualCompilationClaim) -> Dict[str, object]:
    return {field.name: _to_json_value(getattr(claim, field.name)) for field in fields(claim)}


def _state_to_dict(state: ClaimState) -> Dict[str, object]:
    return {field.name: _to_json_value(getattr(state, field.name)) for field in fields(state)}


def _event_to_dict(event: ClaimStateEvent) -> Dict[str, object]:
    return {field.name: _to_json_value(getattr(event, field.name)) for field in fields(event)}


def _composition_to_dict(dec: ClaimCompositionDecision) -> Dict[str, object]:
    return {field.name: _to_json_value(getattr(dec, field.name)) for field in fields(dec)}


# ---------------------------------------------------------------------------
# Deserialization helpers
# ---------------------------------------------------------------------------


def _required_field(
    payload: Mapping[str, object],
    field_name: str,
    *,
    owner: str,
) -> object:
    if field_name not in payload:
        raise ValueError(
            f"{owner} is missing required field {field_name!r}; "
            f"rule_id={MANUAL_CLAIM_REQUIRED_FIELD_RULE_ID}"
        )
    return payload[field_name]


def _required_mapping(value: object, *, owner: str) -> Dict[str, object]:
    if not isinstance(value, Mapping):
        raise TypeError(
            f"{owner} must be a JSON object; got {type(value).__name__}; "
            f"rule_id={MANUAL_CLAIM_MAPPING_SHAPE_RULE_ID}"
        )
    if any(not isinstance(key, str) for key in value):
        raise TypeError(
            f"{owner} must use string keys; "
            f"rule_id={MANUAL_CLAIM_MAPPING_SHAPE_RULE_ID}"
        )
    return dict(cast(Mapping[str, object], value))


def _required_string(
    payload: Mapping[str, object],
    field_name: str,
    *,
    owner: str,
    allow_empty: bool = False,
) -> str:
    value = _required_field(payload, field_name, owner=owner)
    if not isinstance(value, str):
        raise TypeError(
            f"{owner}.{field_name} must be a string; got {type(value).__name__}; "
            f"rule_id={MANUAL_CLAIM_REQUIRED_FIELD_RULE_ID}"
        )
    if not allow_empty and not value.strip():
        raise ValueError(
            f"{owner}.{field_name} must be non-empty; "
            f"rule_id={MANUAL_CLAIM_REQUIRED_FIELD_RULE_ID}"
        )
    return value


def _optional_string(
    payload: Mapping[str, object],
    field_name: str,
    *,
    owner: str,
    allow_empty: bool = True,
) -> Optional[str]:
    if field_name not in payload or payload[field_name] is None:
        return None
    value = payload[field_name]
    if not isinstance(value, str):
        raise TypeError(
            f"{owner}.{field_name} must be a string or null; "
            f"got {type(value).__name__}; "
            f"rule_id={MANUAL_CLAIM_REQUIRED_FIELD_RULE_ID}"
        )
    if not allow_empty and not value.strip():
        raise ValueError(
            f"{owner}.{field_name} must be non-empty when present; "
            f"rule_id={MANUAL_CLAIM_REQUIRED_FIELD_RULE_ID}"
        )
    return value


def _parse_enum(
    value: object,
    enum_type: type[_EnumT],
    *,
    field_name: str,
) -> _EnumT:
    if not isinstance(value, str):
        raise TypeError(
            f"{field_name} must be a string enum value; got {type(value).__name__}; "
            f"rule_id={MANUAL_CLAIM_ENUM_SHAPE_RULE_ID}"
        )
    try:
        return enum_type(value)
    except ValueError as exc:
        raise ValueError(
            f"{field_name} has unsupported enum value {value!r}; "
            f"rule_id={MANUAL_CLAIM_ENUM_SHAPE_RULE_ID}"
        ) from exc


def _parse_optional_date(v: object, *, field_name: str) -> Optional[date]:
    """Parse an optional date without truthiness-based absence coercion."""
    if v is None:
        return None
    if type(v) is not str or not v:
        raise TypeError(
            f"{field_name} must be null or a non-empty ISO date string; "
            f"got {type(v).__name__}; rule_id={MANUAL_CLAIM_DATE_SHAPE_RULE_ID}"
        )
    try:
        return date.fromisoformat(v)
    except ValueError as exc:
        raise ValueError(
            f"{field_name} must be a valid ISO date string; "
            f"rule_id={MANUAL_CLAIM_DATE_SHAPE_RULE_ID}"
        ) from exc


def _parse_valid_at(v: object) -> Tuple[date, Optional[date]]:
    """Parse the claim validity pair with an explicit two-slot shape."""
    if isinstance(v, (str, bytes, bytearray)) or not isinstance(v, Sequence):
        raise TypeError(
            "ManualCompilationClaim.valid_at must be a two-item sequence; "
            f"got {type(v).__name__}; rule_id={MANUAL_CLAIM_DATE_SHAPE_RULE_ID}"
        )
    if len(v) != 2:
        raise ValueError(
            "ManualCompilationClaim.valid_at must contain exactly two items; "
            f"got {len(v)}; rule_id={MANUAL_CLAIM_DATE_SHAPE_RULE_ID}"
        )
    start = _parse_optional_date(
        v[0], field_name="ManualCompilationClaim.valid_at.start"
    )
    if start is None:
        raise ValueError(
            "ManualCompilationClaim.valid_at.start must not be null; "
            f"rule_id={MANUAL_CLAIM_DATE_SHAPE_RULE_ID}"
        )
    end = _parse_optional_date(
        v[1], field_name="ManualCompilationClaim.valid_at.end"
    )
    return start, end


def _parse_datetime(v: object, *, field_name: str) -> datetime:
    if not isinstance(v, str) or not v.strip():
        raise TypeError(
            f"{field_name} must be a non-empty ISO datetime string; "
            f"got {type(v).__name__}; rule_id={MANUAL_CLAIM_DATETIME_SHAPE_RULE_ID}"
        )
    try:
        return datetime.fromisoformat(v)
    except ValueError as exc:
        raise ValueError(
            f"{field_name} must be a valid ISO datetime string; "
            f"rule_id={MANUAL_CLAIM_DATETIME_SHAPE_RULE_ID}"
        ) from exc


def _parse_producer(d: object) -> Producer:
    d = _required_mapping(d, owner="ManualCompilationClaim.producer")
    return Producer(
        producer_kind=_required_string(
            d,
            "producer_kind",
            owner="ManualCompilationClaim.producer",
        ),
        handle=_optional_string(
            d,
            "handle",
            owner="ManualCompilationClaim.producer",
        ),
        model_id=_optional_string(
            d,
            "model_id",
            owner="ManualCompilationClaim.producer",
        ),
        timestamp=_parse_datetime(
            _required_field(
                d,
                "timestamp",
                owner="ManualCompilationClaim.producer",
            ),
            field_name="ManualCompilationClaim.producer.timestamp",
        ),
        environment=_optional_string(
            d,
            "environment",
            owner="ManualCompilationClaim.producer",
        ),
    )


def _parse_source_locator(d: object) -> SourceLocator:
    d = _required_mapping(d, owner="ManualCompilationClaim.cited_source_locator")
    return SourceLocator(
        artifact_kind=_required_string(
            d,
            "artifact_kind",
            owner="ManualCompilationClaim.cited_source_locator",
        ),
        statute_id=_optional_string(
            d,
            "statute_id",
            owner="ManualCompilationClaim.cited_source_locator",
        ),
        he_id=_optional_string(
            d,
            "he_id",
            owner="ManualCompilationClaim.cited_source_locator",
        ),
        version_id=_optional_string(
            d,
            "version_id",
            owner="ManualCompilationClaim.cited_source_locator",
        ),
    )


def _parse_claim_scope(d: object) -> ClaimScope:
    d = _required_mapping(d, owner="ManualCompilationClaim.claim_scope")
    return ClaimScope(
        statute_id=_required_string(
            d,
            "statute_id",
            owner="ManualCompilationClaim.claim_scope",
        ),
        provision_ref=_optional_string(
            d,
            "provision_ref",
            owner="ManualCompilationClaim.claim_scope",
        ),
        valid_at_start=_parse_optional_date(
            d.get("valid_at_start"), field_name="ClaimScope.valid_at_start"
        ),
        valid_at_end=_parse_optional_date(
            d.get("valid_at_end"), field_name="ClaimScope.valid_at_end"
        ),
    )


def _parse_tuple_pairs(v: object) -> Tuple[Tuple[str, object], ...]:
    """Parse [[k,v], ...] or [[k,v]] list into tuple of (k,v) pairs."""
    return tuple(_parse_pair_sequence(v))


def _parse_str_pairs(v: object) -> Tuple[Tuple[str, str], ...]:
    """Parse [[k,v], ...] into string-valued tuple pairs."""
    pairs = _parse_pair_sequence(v)
    out: list[tuple[str, str]] = []
    for key, value in pairs:
        if not isinstance(value, str):
            raise TypeError(
                "string tuple-pair entry value must be a string; "
                f"rule_id={MANUAL_CLAIM_PAIR_SHAPE_RULE_ID}"
            )
        out.append((key, value))
    return tuple(out)


def _parse_pair_sequence(v: object) -> list[tuple[str, object]]:
    if not isinstance(v, Sequence) or isinstance(v, (str, bytes, bytearray)):
        raise TypeError(
            "tuple-pair field must be a sequence; "
            f"rule_id={MANUAL_CLAIM_PAIR_SHAPE_RULE_ID}"
        )
    out: list[tuple[str, object]] = []
    for item in v:
        if not isinstance(item, Sequence) or isinstance(item, (str, bytes, bytearray)):
            raise TypeError(
                "tuple-pair entries must be 2-item sequences; "
                f"rule_id={MANUAL_CLAIM_PAIR_SHAPE_RULE_ID}"
            )
        if len(item) != 2:
            raise ValueError(
                "tuple-pair entries must have exactly two items; "
                f"rule_id={MANUAL_CLAIM_PAIR_SHAPE_RULE_ID}"
            )
        key = item[0]
        if not isinstance(key, str):
            raise TypeError(
                "tuple-pair entry key must be a string; "
                f"rule_id={MANUAL_CLAIM_PAIR_SHAPE_RULE_ID}"
            )
        out.append((key, item[1]))
    return out


def _parse_int_pair(v: object, *, field_name: str) -> Tuple[int, int]:
    if not isinstance(v, Sequence) or isinstance(v, (str, bytes, bytearray)):
        raise TypeError(
            f"{field_name} must be a two-item integer sequence; "
            f"got {type(v).__name__}; rule_id={MANUAL_CLAIM_PAIR_SHAPE_RULE_ID}"
        )
    if len(v) != 2:
        raise ValueError(
            f"{field_name} must contain exactly two items; got {len(v)}; "
            f"rule_id={MANUAL_CLAIM_PAIR_SHAPE_RULE_ID}"
        )
    start, end = v
    if type(start) is not int or type(end) is not int:
        raise TypeError(
            f"{field_name} must contain only integers; "
            f"rule_id={MANUAL_CLAIM_PAIR_SHAPE_RULE_ID}"
        )
    if start < 0 or end < start:
        raise ValueError(
            f"{field_name} must satisfy 0 <= start <= end; "
            f"rule_id={MANUAL_CLAIM_PAIR_SHAPE_RULE_ID}"
        )
    return (start, end)


def _parse_optional_string_tuple(d: Dict, field_name: str) -> Tuple[str, ...]:
    """Parse an optional JSON list of string identifiers without scalar coercion.

    Claim lineage and profile fields are serialized as JSON arrays.  Calling
    ``tuple(value)`` on a malformed scalar string would silently turn one
    identifier into a tuple of characters, so the JSON shape is checked before
    any tuple or enum conversion.
    """
    if field_name not in d:
        return ()
    value = d[field_name]
    if not isinstance(value, list):
        raise TypeError(
            f"ManualCompilationClaim field {field_name!r} must be a JSON list; "
            f"got {type(value).__name__}; rule_id={MANUAL_CLAIM_STRING_SEQUENCE_RULE_ID}"
        )
    out: list[str] = []
    for index, item in enumerate(value):
        if not isinstance(item, str):
            raise TypeError(
                f"ManualCompilationClaim field {field_name!r} entries must be strings; "
                f"index={index}; got {type(item).__name__}; "
                f"rule_id={MANUAL_CLAIM_STRING_SEQUENCE_RULE_ID}"
            )
        out.append(item)
    return tuple(out)


def _dict_to_claim(d: object) -> ManualCompilationClaim:
    d = _required_mapping(d, owner="ManualCompilationClaim payload")
    valid_at = _parse_valid_at(
        _required_field(d, "valid_at", owner="ManualCompilationClaim payload")
    )
    return ManualCompilationClaim(
        claim_id=_required_string(d, "claim_id", owner="ManualCompilationClaim payload"),
        schema_version=_required_string(
            d,
            "schema_version",
            owner="ManualCompilationClaim payload",
        ),
        jurisdiction=_required_string(
            d,
            "jurisdiction",
            owner="ManualCompilationClaim payload",
        ),
        claim_kind=_required_string(
            d,
            "claim_kind",
            owner="ManualCompilationClaim payload",
        ),
        claim_layer=_parse_enum(
            _required_field(d, "claim_layer", owner="ManualCompilationClaim payload"),
            ClaimLayer,
            field_name="ManualCompilationClaim.claim_layer",
        ),
        claim_scope=_parse_claim_scope(
            _required_field(d, "claim_scope", owner="ManualCompilationClaim payload")
        ),
        target=_parse_tuple_pairs(
            _required_field(d, "target", owner="ManualCompilationClaim payload")
        ),
        value=_parse_tuple_pairs(
            _required_field(d, "value", owner="ManualCompilationClaim payload")
        ),
        source_witness_type=_parse_enum(
            _required_field(
                d,
                "source_witness_type",
                owner="ManualCompilationClaim payload",
            ),
            SourceWitnessType,
            field_name="ManualCompilationClaim.source_witness_type",
        ),
        producer=_parse_producer(
            _required_field(d, "producer", owner="ManualCompilationClaim payload")
        ),
        cited_source_locator=_parse_source_locator(
            _required_field(
                d,
                "cited_source_locator",
                owner="ManualCompilationClaim payload",
            )
        ),
        cited_source_span=_parse_int_pair(
            _required_field(
                d,
                "cited_source_span",
                owner="ManualCompilationClaim payload",
            ),
            field_name="ManualCompilationClaim.cited_source_span",
        ),
        cited_source_hash=_required_string(
            d,
            "cited_source_hash",
            owner="ManualCompilationClaim payload",
        ),
        dependency_fingerprint=_parse_str_pairs(
            _required_field(
                d,
                "dependency_fingerprint",
                owner="ManualCompilationClaim payload",
            )
        ),
        valid_at=valid_at,
        supersedes=_parse_optional_string_tuple(d, "supersedes"),
        supersession_delta_reason=_optional_string(
            d,
            "supersession_delta_reason",
            owner="ManualCompilationClaim payload",
        ),
        disputes=_parse_optional_string_tuple(d, "disputes"),
        requested_profiles=tuple(
            _parse_enum(
                profile,
                ProfileTag,
                field_name="ManualCompilationClaim.requested_profiles",
            )
            for profile in _parse_optional_string_tuple(d, "requested_profiles")
        ),
        rationale=_required_string(
            d,
            "rationale",
            owner="ManualCompilationClaim payload",
            allow_empty=True,
        ),
    )


def _dict_to_state(d: object) -> ClaimState:
    d = _required_mapping(d, owner="ClaimState payload")
    return ClaimState(
        claim_id=_required_string(d, "claim_id", owner="ClaimState payload"),
        claim_state_status=_parse_enum(
            _required_field(d, "claim_state_status", owner="ClaimState payload"),
            ClaimStatus,
            field_name="ClaimState.claim_state_status",
        ),
        review_status=_parse_enum(
            _required_field(d, "review_status", owner="ClaimState payload"),
            ReviewStatus,
            field_name="ClaimState.review_status",
        ),
        validator_status=_parse_enum(
            _required_field(d, "validator_status", owner="ClaimState payload"),
            ValidatorStatus,
            field_name="ClaimState.validator_status",
        ),
        confidence=_parse_enum(
            _required_field(d, "confidence", owner="ClaimState payload"),
            ClaimConfidence,
            field_name="ClaimState.confidence",
        ),
        last_updated=_parse_datetime(
            _required_field(d, "last_updated", owner="ClaimState payload"),
            field_name="ClaimState.last_updated",
        ),
    )


def _dict_to_event(d: object) -> ClaimStateEvent:
    d = _required_mapping(d, owner="ClaimStateEvent payload")
    return ClaimStateEvent(
        claim_id=_required_string(d, "claim_id", owner="ClaimStateEvent payload"),
        event_kind=_required_string(d, "event_kind", owner="ClaimStateEvent payload"),
        timestamp=_parse_datetime(
            _required_field(d, "timestamp", owner="ClaimStateEvent payload"),
            field_name="ClaimStateEvent.timestamp",
        ),
        producer=_parse_producer(
            _required_field(d, "producer", owner="ClaimStateEvent payload")
        ),
        old_status=_optional_string(
            d,
            "old_status",
            owner="ClaimStateEvent payload",
        ),
        new_status=_optional_string(
            d,
            "new_status",
            owner="ClaimStateEvent payload",
        ),
        reason=_required_string(
            d,
            "reason",
            owner="ClaimStateEvent payload",
            allow_empty=True,
        ),
    )


def _validate_claim_storage_identity(claim: ManualCompilationClaim) -> None:
    """Reject a claim whose path identity is not its canonical content hash."""
    try:
        verify_claim_id(claim)
    except ValueError as exc:
        raise ValueError(
            f"Manual claim cannot cross the immutable storage boundary; "
            f"rule_id={MANUAL_CLAIM_IMMUTABLE_WRITE_RULE_ID}: {exc}"
        ) from exc


def _read_verified_claim(path: Path) -> ManualCompilationClaim:
    """Read one claim file and verify its typed payload and content identity."""
    data = json.loads(path.read_text(encoding="utf-8"))
    claim = _dict_to_claim(data)
    _validate_claim_storage_identity(claim)
    return claim


def _write_immutable_claim(path: Path, claim: ManualCompilationClaim) -> None:
    """Create an immutable claim file, or verify an existing identical file."""
    _validate_claim_storage_identity(claim)
    if path.exists():
        existing = _read_verified_claim(path)
        if _claim_to_dict(existing) != _claim_to_dict(claim):
            raise ValueError(
                f"Existing immutable claim at {path} does not match the requested "
                f"payload; rule_id={MANUAL_CLAIM_IMMUTABLE_WRITE_RULE_ID}"
            )
        return
    path.write_text(
        json.dumps(_claim_to_dict(claim), indent=2, sort_keys=True), encoding="utf-8"
    )


# ---------------------------------------------------------------------------
# Storage class
# ---------------------------------------------------------------------------


class ClaimStore:
    """Read/write interface to the manual_claims/ storage tree.

    authoritative:  objects/sha256/*.json  + events.jsonl
    regenerable:    states/current/*.json  + by-kind/*/*
    """

    def __init__(self, base_dir: Path) -> None:
        self._base = base_dir
        self._objects_dir = base_dir / "objects" / "sha256"
        self._events_path = base_dir / "events.jsonl"
        self._states_dir = base_dir / "states" / "current"
        self._by_kind_dir = base_dir / "by-kind"

    # --- directory management ---

    def ensure_dirs(self) -> None:
        """Create all required directories if they don't exist."""
        self._objects_dir.mkdir(parents=True, exist_ok=True)
        self._states_dir.mkdir(parents=True, exist_ok=True)
        self._by_kind_dir.mkdir(parents=True, exist_ok=True)

    # --- claim storage ---

    def write_claim(self, claim: ManualCompilationClaim) -> Path:
        """Write immutable claim JSON to objects/sha256/<CLAIM_ID>.json.

        Does not overwrite an existing object with the same ID (idempotent).
        Returns the path to the written file.
        """
        self.ensure_dirs()
        path = self._objects_dir / f"{claim.claim_id}.json"
        _write_immutable_claim(path, claim)
        return path

    def read_claim(self, claim_id: str) -> ManualCompilationClaim:
        """Read and verify a claim from objects/sha256/.

        Raises FileNotFoundError if absent.
        Raises ValueError on load-time hash mismatch (tamper detection).
        """
        path = self._objects_dir / f"{claim_id}.json"
        if not path.exists():
            raise FileNotFoundError(f"Claim not found: {claim_id}")
        return _read_verified_claim(path)

    def claim_exists(self, claim_id: str) -> bool:
        return (self._objects_dir / f"{claim_id}.json").exists()

    # --- event log ---

    def append_event(self, event: ClaimStateEvent) -> None:
        """Append one event to events.jsonl.

        Existing lines are NEVER modified (append-only invariant).
        """
        self.ensure_dirs()
        line = json.dumps(_event_to_dict(event), sort_keys=True) + "\n"
        with open(self._events_path, "a", encoding="utf-8") as f:
            f.write(line)

    def read_events(self, claim_id: Optional[str] = None) -> Iterator[ClaimStateEvent]:
        """Yield all events from events.jsonl, optionally filtered by claim_id."""
        if not self._events_path.exists():
            return
        with open(self._events_path, encoding="utf-8") as f:
            for line in f:
                line = line.strip()
                if not line:
                    continue
                event = _dict_to_event(json.loads(line))
                if claim_id is None or event.claim_id == claim_id:
                    yield event

    def read_all_events(self) -> list[ClaimStateEvent]:
        return list(self.read_events())

    # --- state files ---

    def write_state(self, state: ClaimState) -> Path:
        """Write current state to states/current/<CLAIM_ID>.json."""
        self.ensure_dirs()
        path = self._states_dir / f"{state.claim_id}.json"
        path.write_text(
            json.dumps(_state_to_dict(state), indent=2, sort_keys=True), encoding="utf-8"
        )
        return path

    def read_state(self, claim_id: str) -> Optional[ClaimState]:
        """Read current state, or None if not materialized."""
        path = self._states_dir / f"{claim_id}.json"
        if not path.exists():
            return None
        return _dict_to_state(json.loads(path.read_text(encoding="utf-8")))

    def list_state_ids(self) -> Tuple[str, ...]:
        """Return claim_ids for all materialized state files."""
        if not self._states_dir.exists():
            return ()
        return tuple(
            p.stem for p in self._states_dir.iterdir() if p.suffix == ".json"
        )

    # --- by-kind convenience views ---

    def write_by_kind(self, claim: ManualCompilationClaim) -> Path:
        """Write claim JSON to by-kind/<CLAIM_KIND>/<CLAIM_ID>.json."""
        self.ensure_dirs()
        kind_dir = self._by_kind_dir / claim.claim_kind
        kind_dir.mkdir(parents=True, exist_ok=True)
        path = kind_dir / f"{claim.claim_id}.json"
        _write_immutable_claim(path, claim)
        return path

    def list_claims_by_kind(self, claim_kind: str) -> Tuple[str, ...]:
        """Return claim_ids for all claims of the given kind."""
        kind_dir = self._by_kind_dir / claim_kind
        if not kind_dir.exists():
            return ()
        return tuple(p.stem for p in kind_dir.iterdir() if p.suffix == ".json")

    def list_all_claim_ids(self) -> Tuple[str, ...]:
        """Return all claim_ids from objects/sha256/."""
        if not self._objects_dir.exists():
            return ()
        return tuple(p.stem for p in self._objects_dir.iterdir() if p.suffix == ".json")
