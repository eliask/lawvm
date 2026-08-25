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
import hashlib
import json
from collections.abc import Mapping
from dataclasses import is_dataclass
from datetime import date, datetime
from enum import Enum
from pathlib import Path
from typing import TypeVar
from collections.abc import Sequence

from lawvm.core.manual_claims.hashing import verify_claim_id
from lawvm.substrate.canonical_json import JsonValue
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
    ReviewStatus,
    SourceLocator,
    SourceWitnessType,
    ValidatorStatus,
)
from lawvm.core.manual_claims.primitive import (
    _ProfileTagDeprecated as ProfileTag,
)

MANUAL_CLAIM_STRING_SEQUENCE_RULE_ID = "manual_claims.string_sequence"
MANUAL_CLAIM_DATE_SHAPE_RULE_ID = "manual_claims.date_shape"
MANUAL_CLAIM_DATETIME_SHAPE_RULE_ID = "manual_claims.datetime_shape"
MANUAL_CLAIM_REQUIRED_FIELD_RULE_ID = "manual_claims.required_field"
MANUAL_CLAIM_MAPPING_SHAPE_RULE_ID = "manual_claims.mapping_shape"
MANUAL_CLAIM_ENUM_SHAPE_RULE_ID = "manual_claims.enum_shape"
MANUAL_CLAIM_PAIR_SHAPE_RULE_ID = "manual_claims.pair_shape"
MANUAL_CLAIM_IMMUTABLE_WRITE_RULE_ID = "manual_claims.immutable_write"
MANUAL_CLAIM_CODEC_SCHEMA = "lawvm.manual_claims.codec.v1"
MANUAL_CLAIM_CODEC_SHAPE_RULE_ID = "manual_claims.codec.shape"
MANUAL_CLAIM_CODEC_INTEGRITY_RULE_ID = "manual_claims.codec.integrity"
MANUAL_CLAIM_STATE_CONFIDENCE_FIELD = "claim_confidence"
_LEGACY_CLAIM_STATE_CONFIDENCE_FIELD = "confidence"
_EnumT = TypeVar("_EnumT", bound=Enum)


# ---------------------------------------------------------------------------
# Serialization helpers
# ---------------------------------------------------------------------------


def _to_json_value(v: JsonValue) -> JsonValue:
    """Convert a Python value to a JSON-serializable form."""
    if v is None or type(v) in (str, int, float, bool):
        return v
    if isinstance(v, (date, datetime)):
        return v.isoformat()
    if isinstance(v, Enum):
        return v.value
    if isinstance(v, (tuple, list)):
        return [_to_json_value(x) for x in v]
    if type(v) is ClaimScope:
        return {
            "statute_id": _to_json_value(v.statute_id),
            "provision_ref": _to_json_value(v.provision_ref),
            "valid_at_start": _to_json_value(v.valid_at_start),
            "valid_at_end": _to_json_value(v.valid_at_end),
        }
    if type(v) is Producer:
        return {
            "producer_kind": _to_json_value(v.producer_kind),
            "handle": _to_json_value(v.handle),
            "model_id": _to_json_value(v.model_id),
            "timestamp": _to_json_value(v.timestamp),
            "environment": _to_json_value(v.environment),
        }
    if type(v) is SourceLocator:
        return {
            "artifact_kind": _to_json_value(v.artifact_kind),
            "statute_id": _to_json_value(v.statute_id),
            "he_id": _to_json_value(v.he_id),
            "version_id": _to_json_value(v.version_id),
        }
    raise TypeError(f"Cannot serialize {type(v).__name__!r}")


def _claim_to_dict(claim: ManualCompilationClaim) -> dict[str, JsonValue]:
    return {
        "claim_id": _to_json_value(claim.claim_id),
        "schema_version": _to_json_value(claim.schema_version),
        "jurisdiction": _to_json_value(claim.jurisdiction),
        "claim_kind": _to_json_value(claim.claim_kind),
        "claim_layer": _to_json_value(claim.claim_layer),
        "claim_scope": _to_json_value(claim.claim_scope),
        "target": _to_json_value(claim.target),
        "value": _to_json_value(claim.value),
        "source_witness_type": _to_json_value(claim.source_witness_type),
        "producer": _to_json_value(claim.producer),
        "cited_source_locator": _to_json_value(claim.cited_source_locator),
        "cited_source_span": _to_json_value(claim.cited_source_span),
        "cited_source_hash": _to_json_value(claim.cited_source_hash),
        "dependency_fingerprint": _to_json_value(claim.dependency_fingerprint),
        "valid_at": _to_json_value(claim.valid_at),
        "supersedes": _to_json_value(claim.supersedes),
        "supersession_delta_reason": _to_json_value(claim.supersession_delta_reason),
        "disputes": _to_json_value(claim.disputes),
        "requested_profiles": _to_json_value(claim.requested_profiles),
        "rationale": _to_json_value(claim.rationale),
    }


def _state_to_dict(state: ClaimState) -> dict[str, JsonValue]:
    return {
        "claim_id": _to_json_value(state.claim_id),
        "claim_state_status": _to_json_value(state.claim_state_status),
        "review_status": _to_json_value(state.review_status),
        "validator_status": _to_json_value(state.validator_status),
        MANUAL_CLAIM_STATE_CONFIDENCE_FIELD: _to_json_value(state.claim_confidence),
        "last_updated": _to_json_value(state.last_updated),
    }


def _legacy_state_wire_dict(state: ClaimState) -> dict[str, JsonValue]:
    """Project a state row to the pre-codec wire shape.

    ``states/current/*.json`` and ``manual_claims.codec.v1`` are consumed by
    older tooling that still expects the unqualified confidence member. Keep
    that compatibility projection explicit and one-way: canonical state
    serialization uses ``claim_confidence`` and readers accept either shape.
    Disposition: maintained until a versioned manual-claims storage schema
    makes the raw-state and codec-v1 consumers migrate; then remove this
    adapter and the legacy read branch together.
    """

    payload = _state_to_dict(state)
    confidence = payload.pop(MANUAL_CLAIM_STATE_CONFIDENCE_FIELD)
    payload[_LEGACY_CLAIM_STATE_CONFIDENCE_FIELD] = confidence
    return payload


def _state_confidence_value(payload: Mapping[str, JsonValue]) -> JsonValue:
    """Read canonical state confidence, with an explicit legacy adapter."""

    if MANUAL_CLAIM_STATE_CONFIDENCE_FIELD in payload:
        if (
            _LEGACY_CLAIM_STATE_CONFIDENCE_FIELD in payload
            and payload[MANUAL_CLAIM_STATE_CONFIDENCE_FIELD]
            != payload[_LEGACY_CLAIM_STATE_CONFIDENCE_FIELD]
        ):
            raise ValueError(
                "ClaimState payload has conflicting canonical and legacy "
                "confidence fields; "
                f"rule_id={MANUAL_CLAIM_MAPPING_SHAPE_RULE_ID}"
            )
        return _required_field(
            payload,
            MANUAL_CLAIM_STATE_CONFIDENCE_FIELD,
            owner="ClaimState payload",
        )
    if _LEGACY_CLAIM_STATE_CONFIDENCE_FIELD in payload:
        return _required_field(
            payload,
            _LEGACY_CLAIM_STATE_CONFIDENCE_FIELD,
            owner="ClaimState legacy compatibility payload",
        )
    raise ValueError(
        "ClaimState payload is missing required field "
        f"{MANUAL_CLAIM_STATE_CONFIDENCE_FIELD!r}; "
        f"legacy alias {_LEGACY_CLAIM_STATE_CONFIDENCE_FIELD!r} is also absent; "
        f"rule_id={MANUAL_CLAIM_REQUIRED_FIELD_RULE_ID}"
    )


def _event_to_dict(event: ClaimStateEvent) -> dict[str, JsonValue]:
    return {
        "claim_id": _to_json_value(event.claim_id),
        "event_kind": _to_json_value(event.event_kind),
        "timestamp": _to_json_value(event.timestamp),
        "producer": _to_json_value(event.producer),
        "old_status": _to_json_value(event.old_status),
        "new_status": _to_json_value(event.new_status),
        "reason": _to_json_value(event.reason),
    }


def _composition_to_dict(dec: ClaimCompositionDecision) -> dict[str, JsonValue]:
    return {
        "claim_id": _to_json_value(dec.claim_id),
        "build_id": _to_json_value(dec.build_id),
        "profile": _to_json_value(dec.profile),
        "authorized": _to_json_value(dec.authorized),
        "reason_code": _to_json_value(dec.reason_code),
        "effect_execution_authorization": _to_json_value(dec.effect_execution_authorization),
    }


# ---------------------------------------------------------------------------
# Deserialization helpers
# ---------------------------------------------------------------------------


def _required_field(
    payload: Mapping[str, JsonValue],
    field_name: str,
    *,
    owner: str,
) -> JsonValue:
    if field_name not in payload:
        raise ValueError(
            f"{owner} is missing required field {field_name!r}; "
            f"rule_id={MANUAL_CLAIM_REQUIRED_FIELD_RULE_ID}"
        )
    return payload[field_name]


def _required_mapping(value: JsonValue, *, owner: str) -> dict[str, JsonValue]:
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
    return dict(value)


def _required_string(
    payload: Mapping[str, JsonValue],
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
    payload: Mapping[str, JsonValue],
    field_name: str,
    *,
    owner: str,
    allow_empty: bool = True,
) -> str | None:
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
    value: JsonValue,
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


def _parse_optional_date(v: JsonValue, *, field_name: str) -> date | None:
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


def _parse_valid_at(v: JsonValue) -> tuple[date, date | None]:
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


def _parse_datetime(v: JsonValue, *, field_name: str) -> datetime:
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


def _parse_producer(d: JsonValue) -> Producer:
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


def _parse_source_locator(d: JsonValue) -> SourceLocator:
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


def _parse_claim_scope(d: JsonValue) -> ClaimScope:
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


def _parse_tuple_pairs(v: JsonValue) -> tuple[tuple[str, JsonValue], ...]:
    """Parse [[k,v], ...] or [[k,v]] list into tuple of (k,v) pairs."""
    return tuple(_parse_pair_sequence(v))


def _parse_str_pairs(v: JsonValue) -> tuple[tuple[str, str], ...]:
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


def _parse_pair_sequence(v: JsonValue) -> list[tuple[str, JsonValue]]:
    if not isinstance(v, Sequence) or isinstance(v, (str, bytes, bytearray)):
        raise TypeError(
            "tuple-pair field must be a sequence; "
            f"rule_id={MANUAL_CLAIM_PAIR_SHAPE_RULE_ID}"
        )
    out: list[tuple[str, JsonValue]] = []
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


def _parse_int_pair(v: JsonValue, *, field_name: str) -> tuple[int, int]:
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


def _parse_optional_string_tuple(d: dict, field_name: str) -> tuple[str, ...]:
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


def _dict_to_claim(d: JsonValue) -> ManualCompilationClaim:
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


def _dict_to_state(d: JsonValue) -> ClaimState:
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
        claim_confidence=_parse_enum(
            _state_confidence_value(d),
            ClaimConfidence,
            field_name="ClaimState.claim_confidence",
        ),
        last_updated=_parse_datetime(
            _required_field(d, "last_updated", owner="ClaimState payload"),
            field_name="ClaimState.last_updated",
        ),
    )


def _dict_to_event(d: JsonValue) -> ClaimStateEvent:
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


class ManualClaimStorageCodec:
    """Canonical envelope codec for the manual-claims persisted consumer.

    The legacy store writes raw typed JSON objects.  This codec adds a
    schema/kind envelope, canonical payload bytes, and explicit byte
    hash/length commitments while still decoding those legacy objects.  The
    envelope is storage framing only: it does not interpret claim lifecycle,
    review, or authority fields.
    """

    _ENVELOPE_KEYS = frozenset(
        {"schema", "kind", "payload", "payload_hash", "payload_length"}
    )

    @staticmethod
    def _canonical_payload_bytes(payload: Mapping[str, JsonValue]) -> bytes:
        return json.dumps(
            payload,
            ensure_ascii=False,
            sort_keys=True,
            separators=(",", ":"),
        ).encode("utf-8")

    @staticmethod
    def _codec_value(value: JsonValue) -> JsonValue:
        """Encode frozen tuple shape without changing legacy JSON readers."""

        if value is None or type(value) in (str, int, float, bool):
            return value
        if isinstance(value, (date, datetime)):
            return value.isoformat()
        if isinstance(value, Enum):
            return value.value
        if isinstance(value, tuple):
            return {
                "__lawvm_tuple__": [
                    ManualClaimStorageCodec._codec_value(item) for item in value
                ]
            }
        if isinstance(value, list):
            return [ManualClaimStorageCodec._codec_value(item) for item in value]
        if isinstance(value, Mapping):
            return {
                str(key): ManualClaimStorageCodec._codec_value(item)
                for key, item in value.items()
            }
        if type(value) is ClaimScope:
            return {
                "statute_id": ManualClaimStorageCodec._codec_value(value.statute_id),
                "provision_ref": ManualClaimStorageCodec._codec_value(value.provision_ref),
                "valid_at_start": ManualClaimStorageCodec._codec_value(value.valid_at_start),
                "valid_at_end": ManualClaimStorageCodec._codec_value(value.valid_at_end),
            }
        if type(value) is Producer:
            return {
                "producer_kind": ManualClaimStorageCodec._codec_value(value.producer_kind),
                "handle": ManualClaimStorageCodec._codec_value(value.handle),
                "model_id": ManualClaimStorageCodec._codec_value(value.model_id),
                "timestamp": ManualClaimStorageCodec._codec_value(value.timestamp),
                "environment": ManualClaimStorageCodec._codec_value(value.environment),
            }
        if type(value) is SourceLocator:
            return {
                "artifact_kind": ManualClaimStorageCodec._codec_value(value.artifact_kind),
                "statute_id": ManualClaimStorageCodec._codec_value(value.statute_id),
                "he_id": ManualClaimStorageCodec._codec_value(value.he_id),
                "version_id": ManualClaimStorageCodec._codec_value(value.version_id),
            }
        if type(value) is ManualCompilationClaim:
            return {
                "claim_id": ManualClaimStorageCodec._codec_value(value.claim_id),
                "schema_version": ManualClaimStorageCodec._codec_value(value.schema_version),
                "jurisdiction": ManualClaimStorageCodec._codec_value(value.jurisdiction),
                "claim_kind": ManualClaimStorageCodec._codec_value(value.claim_kind),
                "claim_layer": ManualClaimStorageCodec._codec_value(value.claim_layer),
                "claim_scope": ManualClaimStorageCodec._codec_value(value.claim_scope),
                "target": ManualClaimStorageCodec._codec_value(value.target),
                "value": ManualClaimStorageCodec._codec_value(value.value),
                "source_witness_type": ManualClaimStorageCodec._codec_value(value.source_witness_type),
                "producer": ManualClaimStorageCodec._codec_value(value.producer),
                "cited_source_locator": ManualClaimStorageCodec._codec_value(value.cited_source_locator),
                "cited_source_span": ManualClaimStorageCodec._codec_value(value.cited_source_span),
                "cited_source_hash": ManualClaimStorageCodec._codec_value(value.cited_source_hash),
                "dependency_fingerprint": ManualClaimStorageCodec._codec_value(value.dependency_fingerprint),
                "valid_at": ManualClaimStorageCodec._codec_value(value.valid_at),
                "supersedes": ManualClaimStorageCodec._codec_value(value.supersedes),
                "supersession_delta_reason": ManualClaimStorageCodec._codec_value(value.supersession_delta_reason),
                "disputes": ManualClaimStorageCodec._codec_value(value.disputes),
                "requested_profiles": ManualClaimStorageCodec._codec_value(value.requested_profiles),
                "rationale": ManualClaimStorageCodec._codec_value(value.rationale),
            }
        if type(value) is ClaimState:
            return _legacy_state_wire_dict(value)
        if type(value) is ClaimStateEvent:
            return {
                "claim_id": ManualClaimStorageCodec._codec_value(value.claim_id),
                "event_kind": ManualClaimStorageCodec._codec_value(value.event_kind),
                "timestamp": ManualClaimStorageCodec._codec_value(value.timestamp),
                "producer": ManualClaimStorageCodec._codec_value(value.producer),
                "old_status": ManualClaimStorageCodec._codec_value(value.old_status),
                "new_status": ManualClaimStorageCodec._codec_value(value.new_status),
                "reason": ManualClaimStorageCodec._codec_value(value.reason),
            }
        if type(value) is ClaimCompositionDecision:
            return {
                "claim_id": ManualClaimStorageCodec._codec_value(value.claim_id),
                "build_id": ManualClaimStorageCodec._codec_value(value.build_id),
                "profile": ManualClaimStorageCodec._codec_value(value.profile),
                "authorized": ManualClaimStorageCodec._codec_value(value.authorized),
                "reason_code": ManualClaimStorageCodec._codec_value(value.reason_code),
                "effect_execution_authorization": ManualClaimStorageCodec._codec_value(
                    value.effect_execution_authorization
                ),
            }
        raise TypeError(
            f"manual-claims codec cannot encode {type(value).__name__!r}; "
            f"rule_id={MANUAL_CLAIM_CODEC_SHAPE_RULE_ID}"
        )

    @staticmethod
    def _restore_codec_value(value: JsonValue) -> JsonValue:
        if isinstance(value, list):
            return [ManualClaimStorageCodec._restore_codec_value(item) for item in value]
        if isinstance(value, Mapping):
            if set(value) == {"__lawvm_tuple__"}:
                tuple_mapping = value
                items = tuple_mapping["__lawvm_tuple__"]
                if not isinstance(items, list):
                    raise TypeError(
                        "manual-claims codec tuple marker must contain a list; "
                        f"rule_id={MANUAL_CLAIM_CODEC_SHAPE_RULE_ID}"
                    )
                return tuple(
                    ManualClaimStorageCodec._restore_codec_value(item)
                    for item in items
                )
            return {
                str(key): ManualClaimStorageCodec._restore_codec_value(item)
                for key, item in value.items()
            }
        return value

    @classmethod
    def _record_payload(cls, record: JsonValue) -> dict[str, JsonValue]:
        if not is_dataclass(record) or isinstance(record, type):
            raise TypeError(
                "manual-claims codec records must be dataclasses; "
                f"rule_id={MANUAL_CLAIM_CODEC_SHAPE_RULE_ID}"
            )
        payload = cls._codec_value(record)
        if not isinstance(payload, dict):
            raise TypeError(
                "manual-claims codec record payload must be an object; "
                f"rule_id={MANUAL_CLAIM_CODEC_SHAPE_RULE_ID}"
            )
        return payload

    @classmethod
    def _envelope(cls, kind: str, payload: Mapping[str, JsonValue]) -> bytes:
        payload_bytes = cls._canonical_payload_bytes(payload)
        envelope = {
            "kind": kind,
            "payload": dict(payload),
            "payload_hash": "sha256:" + hashlib.sha256(payload_bytes).hexdigest(),
            "payload_length": len(payload_bytes),
            "schema": MANUAL_CLAIM_CODEC_SCHEMA,
        }
        return cls._canonical_payload_bytes(envelope)

    @classmethod
    def _decode_envelope(
        cls,
        data: bytes,
        *,
        expected_kind: str,
    ) -> Mapping[str, JsonValue]:
        if type(data) is not bytes:
            raise TypeError(
                "manual-claims codec input must be bytes; "
                f"rule_id={MANUAL_CLAIM_CODEC_SHAPE_RULE_ID}"
            )
        try:
            decoded = json.loads(data.decode("utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError) as exc:
            raise ValueError(
                "manual-claims codec payload is not valid UTF-8 JSON; "
                f"rule_id={MANUAL_CLAIM_CODEC_SHAPE_RULE_ID}"
            ) from exc
        if not isinstance(decoded, Mapping):
            raise TypeError(
                "manual-claims codec envelope must be a JSON object; "
                f"rule_id={MANUAL_CLAIM_CODEC_SHAPE_RULE_ID}"
            )
        # Raw legacy records have no envelope schema key.  They remain
        # readable by the new consumer and are parsed by the existing typed
        # legacy decoders below.
        if "schema" not in decoded:
            return decoded
        if set(decoded) != set(cls._ENVELOPE_KEYS):
            raise ValueError(
                "manual-claims codec envelope has missing or extra fields; "
                f"rule_id={MANUAL_CLAIM_CODEC_SHAPE_RULE_ID}"
            )
        if decoded["schema"] != MANUAL_CLAIM_CODEC_SCHEMA:
            raise ValueError(
                "manual-claims codec schema is unsupported; "
                f"rule_id={MANUAL_CLAIM_CODEC_SHAPE_RULE_ID}"
            )
        if decoded["kind"] != expected_kind:
            raise ValueError(
                "manual-claims codec record kind does not match the decoder; "
                f"rule_id={MANUAL_CLAIM_CODEC_SHAPE_RULE_ID}"
            )
        payload = decoded["payload"]
        if not isinstance(payload, Mapping):
            raise TypeError(
                "manual-claims codec payload must be a JSON object; "
                f"rule_id={MANUAL_CLAIM_CODEC_SHAPE_RULE_ID}"
            )
        payload_bytes = cls._canonical_payload_bytes(payload)
        expected_hash = "sha256:" + hashlib.sha256(payload_bytes).hexdigest()
        if decoded["payload_hash"] != expected_hash:
            raise ValueError(
                "manual-claims codec payload hash mismatch; "
                f"rule_id={MANUAL_CLAIM_CODEC_INTEGRITY_RULE_ID}"
            )
        if type(decoded["payload_length"]) is not int:
            raise TypeError(
                "manual-claims codec payload length must be an integer; "
                f"rule_id={MANUAL_CLAIM_CODEC_SHAPE_RULE_ID}"
            )
        if decoded["payload_length"] != len(payload_bytes):
            raise ValueError(
                "manual-claims codec payload length mismatch; "
                f"rule_id={MANUAL_CLAIM_CODEC_INTEGRITY_RULE_ID}"
            )
        return payload

    def encode_claim(self, claim: ManualCompilationClaim) -> bytes:
        _validate_claim_storage_identity(claim)
        return self._envelope("claim", self._record_payload(claim))

    def decode_claim(self, data: bytes) -> ManualCompilationClaim:
        payload = self._restore_codec_value(
            self._decode_envelope(data, expected_kind="claim")
        )
        if not isinstance(payload, Mapping):
            raise TypeError("manual-claims codec claim payload must be an object")
        payload = dict(payload)
        for field_name in ("supersedes", "disputes", "requested_profiles"):
            value = payload.get(field_name)
            if isinstance(value, tuple):
                payload[field_name] = list(value)
        claim = _dict_to_claim(payload)
        _validate_claim_storage_identity(claim)
        return claim

    def encode_state(self, state: ClaimState) -> bytes:
        return self._envelope("state", self._record_payload(state))

    def decode_state(self, data: bytes) -> ClaimState:
        payload = self._restore_codec_value(
            self._decode_envelope(data, expected_kind="state")
        )
        if not isinstance(payload, Mapping):
            raise TypeError("manual-claims codec state payload must be an object")
        return _dict_to_state(payload)

    def encode_event(self, event: ClaimStateEvent) -> bytes:
        return self._envelope("event", self._record_payload(event))

    def decode_event(self, data: bytes) -> ClaimStateEvent:
        payload = self._restore_codec_value(
            self._decode_envelope(data, expected_kind="event")
        )
        if not isinstance(payload, Mapping):
            raise TypeError("manual-claims codec event payload must be an object")
        return _dict_to_event(payload)


# ---------------------------------------------------------------------------
# Storage class
# ---------------------------------------------------------------------------


class ClaimStore:
    """Read/write interface to the manual_claims/ storage tree.

    authoritative:  objects/sha256/*.json  + events.jsonl
    regenerable:    states/current/*.json  + by-kind/*/*
    """

    def __init__(
        self,
        base_dir: Path,
        *,
        codec: ManualClaimStorageCodec | None = None,
    ) -> None:
        if codec is not None and type(codec) is not ManualClaimStorageCodec:
            raise TypeError("ClaimStore.codec must be ManualClaimStorageCodec or None")
        self._base = base_dir
        self._codec = codec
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
        if self._codec is None:
            _write_immutable_claim(path, claim)
        else:
            _validate_claim_storage_identity(claim)
            if path.exists():
                existing = self._codec.decode_claim(path.read_bytes())
                if _claim_to_dict(existing) != _claim_to_dict(claim):
                    raise ValueError(
                        f"Existing immutable claim at {path} does not match the requested "
                        f"payload; rule_id={MANUAL_CLAIM_IMMUTABLE_WRITE_RULE_ID}"
                    )
            else:
                path.write_bytes(self._codec.encode_claim(claim))
        return path

    def read_claim(self, claim_id: str) -> ManualCompilationClaim:
        """Read and verify a claim from objects/sha256/.

        Raises FileNotFoundError if absent.
        Raises ValueError on load-time hash mismatch (tamper detection).
        """
        path = self._objects_dir / f"{claim_id}.json"
        if not path.exists():
            raise FileNotFoundError(f"Claim not found: {claim_id}")
        if self._codec is None:
            return _read_verified_claim(path)
        return self._codec.decode_claim(path.read_bytes())

    def claim_exists(self, claim_id: str) -> bool:
        return (self._objects_dir / f"{claim_id}.json").exists()

    # --- event log ---

    def append_event(self, event: ClaimStateEvent) -> None:
        """Append one event to events.jsonl.

        Existing lines are NEVER modified (append-only invariant).
        """
        self.ensure_dirs()
        line = (
            self._codec.encode_event(event).decode("utf-8")
            if self._codec is not None
            else json.dumps(_event_to_dict(event), sort_keys=True)
        ) + "\n"
        with open(self._events_path, "a", encoding="utf-8") as f:
            f.write(line)

    def read_events(self, claim_id: str | None = None) -> tuple[ClaimStateEvent, ...]:
        """Return all events from events.jsonl, optionally filtered by claim_id."""
        if not self._events_path.exists():
            return ()
        events: list[ClaimStateEvent] = []
        with open(self._events_path, encoding="utf-8") as f:
            for line in f:
                line = line.strip()
                if not line:
                    continue
                event = (
                    self._codec.decode_event(line.encode("utf-8"))
                    if self._codec is not None
                    else _dict_to_event(json.loads(line))
                )
                if claim_id is None or event.claim_id == claim_id:
                    events.append(event)
        return tuple(events)

    def read_all_events(self) -> list[ClaimStateEvent]:
        return list(self.read_events())

    # --- state files ---

    def write_state(self, state: ClaimState) -> Path:
        """Write current state to states/current/<CLAIM_ID>.json."""
        self.ensure_dirs()
        path = self._states_dir / f"{state.claim_id}.json"
        if self._codec is None:
            path.write_text(
                json.dumps(_legacy_state_wire_dict(state), indent=2, sort_keys=True),
                encoding="utf-8",
            )
        else:
            path.write_bytes(self._codec.encode_state(state))
        return path

    def read_state(self, claim_id: str) -> ClaimState | None:
        """Read current state, or None if not materialized."""
        path = self._states_dir / f"{claim_id}.json"
        if not path.exists():
            return None
        if self._codec is None:
            return _dict_to_state(json.loads(path.read_text(encoding="utf-8")))
        return self._codec.decode_state(path.read_bytes())

    def list_state_ids(self) -> tuple[str, ...]:
        """Return claim_ids for all materialized state files."""
        if not self._states_dir.exists():
            return ()
        return tuple(
            sorted(p.stem for p in self._states_dir.iterdir() if p.suffix == ".json")
        )

    # --- by-kind convenience views ---

    def write_by_kind(self, claim: ManualCompilationClaim) -> Path:
        """Write claim JSON to by-kind/<CLAIM_KIND>/<CLAIM_ID>.json."""
        self.ensure_dirs()
        kind_dir = self._by_kind_dir / claim.claim_kind
        kind_dir.mkdir(parents=True, exist_ok=True)
        path = kind_dir / f"{claim.claim_id}.json"
        if self._codec is None:
            _write_immutable_claim(path, claim)
        else:
            _validate_claim_storage_identity(claim)
            if path.exists():
                existing = self._codec.decode_claim(path.read_bytes())
                if _claim_to_dict(existing) != _claim_to_dict(claim):
                    raise ValueError(
                        f"Existing immutable claim at {path} does not match the requested "
                        f"payload; rule_id={MANUAL_CLAIM_IMMUTABLE_WRITE_RULE_ID}"
                    )
            else:
                path.write_bytes(self._codec.encode_claim(claim))
        return path

    def list_claims_by_kind(self, claim_kind: str) -> tuple[str, ...]:
        """Return claim_ids for all claims of the given kind."""
        kind_dir = self._by_kind_dir / claim_kind
        if not kind_dir.exists():
            return ()
        return tuple(sorted(p.stem for p in kind_dir.iterdir() if p.suffix == ".json"))

    def list_all_claim_ids(self) -> tuple[str, ...]:
        """Return all claim_ids from objects/sha256/."""
        if not self._objects_dir.exists():
            return ()
        return tuple(sorted(p.stem for p in self._objects_dir.iterdir() if p.suffix == ".json"))
