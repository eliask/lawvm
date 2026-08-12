"""Opt-in process-local dossier cache for pinned Finland test replays.

The ordinary test helper deliberately replays from the reference executor on
every call.  This module adds the first developer-loop reuse seam described by
the performance programme without making a cache a legal-state authority:

* the key names every semantic/control input that the pinned helper admits;
* custom corpora, caller sinks, callbacks, and pilot/expression lanes bypass it;
* the stored value is a detached public projection plus a private process-local
  result copy (never a persistent lxml/source-root artifact);
* reads return a fresh deep copy, so callers cannot mutate a cached result or
  any caller-owned sink through object aliasing;
* ``verify`` recomputes the reference replay and compares the complete public
  result projection before the fresh result is returned.

This is intentionally process-scoped and opt-in.  It is not the persistent
StageArtifact/CAS seam and it never grants replay or mutation authority.
"""

from __future__ import annotations

import copy
import datetime as dt
import hashlib
import json
import math
import threading
from dataclasses import dataclass, fields, is_dataclass
from enum import Enum
from typing import TYPE_CHECKING, Iterable, Mapping, TypeAlias, cast

if TYPE_CHECKING:
    from lawvm.core.compile_result import StrictProfile
    from lawvm.finland.statute import ReplayResult


PINNED_REPLAY_DOSSIER_SCHEMA = "lawvm.fi.pinned_replay_dossier.v1"

JsonValue: TypeAlias = (
    None
    | bool
    | int
    | float
    | str
    | list["JsonValue"]
    | dict[str, "JsonValue"]
)


class PinnedReplayDossierProjectionError(TypeError):
    """Raised when a replay result cannot cross the detached cache boundary."""


class PinnedReplayDossierMismatch(AssertionError):
    """Raised by verify mode when a cached replay differs from the reference."""


def _canonical_json(value: JsonValue) -> bytes:
    try:
        return json.dumps(
            value,
            ensure_ascii=False,
            sort_keys=True,
            separators=(",", ":"),
            allow_nan=False,
        ).encode("utf-8")
    except (TypeError, ValueError) as exc:
        raise PinnedReplayDossierProjectionError(
            f"FI.PINNED_REPLAY_DOSSIER.NON_CANONICAL_PROJECTION: {exc}"
        ) from exc


def _type_name(value: object) -> str:
    cls = type(value)
    return f"{cls.__module__}.{cls.__qualname__}"


def _sequence_projection(values: Iterable[object], *, tag: str) -> dict[str, JsonValue]:
    return {tag: [_project_value(value) for value in values]}


def _mapping_projection(value: Mapping[object, object]) -> dict[str, JsonValue]:
    rows: list[list[JsonValue]] = []
    for key, item in value.items():
        rows.append([_project_value(key), _project_value(item)])
    rows.sort(key=lambda row: _canonical_json(cast(JsonValue, row)))
    return {"$mapping": rows}


def _project_value(value: object) -> JsonValue:
    """Project one result value without retaining executable/source objects."""

    if value is None or type(value) in {bool, int, float, str}:
        if type(value) is float and not math.isfinite(cast(float, value)):
            raise PinnedReplayDossierProjectionError(
                "FI.PINNED_REPLAY_DOSSIER.NON_FINITE_FLOAT"
            )
        return cast(JsonValue, value)
    if isinstance(value, Enum):
        return {"$enum": _type_name(value), "value": _project_value(value.value)}
    if type(value) is bytes:
        return {"$bytes_hex": cast(bytes, value).hex()}
    if type(value) is bytearray:
        raise PinnedReplayDossierProjectionError(
            "FI.PINNED_REPLAY_DOSSIER.MUTABLE_BYTES"
        )
    if isinstance(value, dt.datetime | dt.date | dt.time):
        return {"$datetime": _type_name(value), "value": value.isoformat()}

    # IRNode/IRStatute expose canonical, semantic projections that preserve
    # attrs and children.  Importing lazily keeps this observation module out of
    # the core.ir import cycle.
    from lawvm.core.ir import IRNode, IRStatute

    if type(value) is IRNode:
        return {"$ir_node": cast(JsonValue, _project_value(value.to_jsonable_dict()))}
    if type(value) is IRStatute:
        return {"$ir_statute": cast(JsonValue, _project_value(value.to_jsonable_dict()))}

    if isinstance(value, Mapping):
        return _mapping_projection(cast(Mapping[object, object], value))
    if type(value) is list:
        return _sequence_projection(cast(list[object], value), tag="$list")
    if type(value) is tuple:
        return _sequence_projection(cast(tuple[object, ...], value), tag="$tuple")
    if type(value) is set:
        projected = [_project_value(item) for item in cast(set[object], value)]
        projected.sort(key=_canonical_json)
        return {"$set": projected}
    if type(value) is frozenset:
        projected = [_project_value(item) for item in cast(frozenset[object], value)]
        projected.sort(key=_canonical_json)
        return {"$frozenset": projected}

    if is_dataclass(value) and not isinstance(value, type):
        field_rows: dict[str, JsonValue] = {}
        for field in fields(value):
            # ReplayState and other runtime carriers keep derived indexes and
            # memo tables private.  They are deliberately excluded from the
            # detached semantic/evidence projection and rebuilt on demand.
            if field.name.startswith("_"):
                continue
            field_rows[field.name] = _project_value(getattr(value, field.name))
        return {"$dataclass": _type_name(value), "fields": field_rows}

    # A small number of typed evidence carriers expose only a canonical JSON
    # method rather than dataclass fields.  Admit that explicit projection
    # protocol; arbitrary objects (including lxml roots) fail loudly.
    to_jsonable = getattr(value, "to_jsonable", None)
    if callable(to_jsonable):
        return {
            "$jsonable": _type_name(value),
            "value": _project_value(to_jsonable()),
        }
    to_jsonable_dict = getattr(value, "to_jsonable_dict", None)
    if callable(to_jsonable_dict):
        return {
            "$jsonable_dict": _type_name(value),
            "value": _project_value(to_jsonable_dict()),
        }

    raise PinnedReplayDossierProjectionError(
        "FI.PINNED_REPLAY_DOSSIER.UNSUPPORTED_VALUE: " + _type_name(value)
    )


def _assert_detached_result(result: "ReplayResult") -> None:
    from lawvm.finland.statute import ReplayResult

    if type(result) is not ReplayResult:
        raise PinnedReplayDossierProjectionError(
            "FI.PINNED_REPLAY_DOSSIER.RESULT_TYPE: expected exact ReplayResult"
        )
    if result.compile_facade is not None:
        raise PinnedReplayDossierProjectionError(
            "FI.PINNED_REPLAY_DOSSIER.COMPILE_FACADE_ATTACHED: "
            "compile facade results are caller-owned and bypass the cache"
        )
    if "_tree_cache" in vars(result):
        raise PinnedReplayDossierProjectionError(
            "FI.PINNED_REPLAY_DOSSIER.LIVE_TREE_ATTACHED: "
            "a lazy lxml tree was materialized on the result"
        )


def _project_result(result: "ReplayResult") -> bytes:
    _assert_detached_result(result)
    projection = _project_value(result)
    return _canonical_json(projection)


@dataclass(frozen=True, slots=True)
class PinnedReplayCacheKey:
    """Exact semantic/control identity for one pinned FI replay call."""

    parent_id: str
    oracle_version: str
    mode: str
    stop_before: str
    strict_profile_root: str
    quiet: bool
    build_full_products: bool
    as_of: str
    strict_johto_temporal: bool
    schema: str = PINNED_REPLAY_DOSSIER_SCHEMA

    def __post_init__(self) -> None:
        for name in (
            "parent_id",
            "oracle_version",
            "mode",
            "strict_profile_root",
        ):
            value = getattr(self, name)
            if type(value) is not str or not value:
                raise ValueError(f"PinnedReplayCacheKey.{name} must be non-empty text")
        if type(self.stop_before) is not str or type(self.as_of) is not str:
            raise TypeError("PinnedReplayCacheKey date/cutoff fields must be strings")
        if type(self.quiet) is not bool or type(self.build_full_products) is not bool:
            raise TypeError("PinnedReplayCacheKey boolean fields must be bool")
        if type(self.strict_johto_temporal) is not bool:
            raise TypeError("PinnedReplayCacheKey.strict_johto_temporal must be bool")
        if self.schema != PINNED_REPLAY_DOSSIER_SCHEMA:
            raise ValueError("unsupported PinnedReplayCacheKey schema")

    def to_wire(self) -> dict[str, JsonValue]:
        return {
            "schema": self.schema,
            "parent_id": self.parent_id,
            "oracle_version": self.oracle_version,
            "mode": self.mode,
            "stop_before": self.stop_before,
            "strict_profile_root": self.strict_profile_root,
            "quiet": self.quiet,
            "build_full_products": self.build_full_products,
            "as_of": self.as_of,
            "strict_johto_temporal": self.strict_johto_temporal,
        }

    @property
    def digest(self) -> str:
        return hashlib.sha256(_canonical_json(self.to_wire())).hexdigest()

    @classmethod
    def from_call(
        cls,
        *,
        parent_id: str,
        oracle_version: str,
        mode: str,
        stop_before: str,
        strict_profile: "StrictProfile | None",
        quiet: bool,
        build_full_products: bool,
        as_of: str,
        strict_johto_temporal: bool,
    ) -> "PinnedReplayCacheKey":
        if strict_profile is None:
            strict_profile_root = "none"
        else:
            profile_projection = _project_value(strict_profile)
            strict_profile_root = hashlib.sha256(
                _canonical_json(profile_projection)
            ).hexdigest()
        return cls(
            parent_id=parent_id,
            oracle_version=oracle_version,
            mode=mode,
            stop_before=stop_before,
            strict_profile_root=strict_profile_root,
            quiet=quiet,
            build_full_products=build_full_products,
            as_of=as_of,
            strict_johto_temporal=strict_johto_temporal,
        )


@dataclass(frozen=True, slots=True)
class PinnedReplayDossier:
    """Detached parity dossier plus a process-local result copy."""

    key: PinnedReplayCacheKey
    result: "ReplayResult"
    projection: bytes

    def __post_init__(self) -> None:
        _assert_detached_result(self.result)
        if type(self.projection) is not bytes:
            raise TypeError("PinnedReplayDossier.projection must be bytes")
        if self.projection != _project_result(self.result):
            raise ValueError("PinnedReplayDossier projection does not match result")

    @property
    def digest(self) -> str:
        return hashlib.sha256(self.projection).hexdigest()

    def clone_result(self) -> "ReplayResult":
        clone = copy.deepcopy(self.result)
        _assert_detached_result(clone)
        return clone


class PinnedReplayDossierStore:
    """Thread-safe process cache of exact pinned replay dossiers."""

    def __init__(self) -> None:
        self._entries: dict[str, PinnedReplayDossier] = {}
        self._lock = threading.RLock()

    def get(self, key: PinnedReplayCacheKey) -> PinnedReplayDossier | None:
        with self._lock:
            entry = self._entries.get(key.digest)
            if entry is None:
                return None
            if entry.key != key:
                raise RuntimeError(
                    "FI.PINNED_REPLAY_DOSSIER.KEY_COLLISION: digest mapped to a different key"
                )
            return entry

    def put(
        self,
        key: PinnedReplayCacheKey,
        result: "ReplayResult",
    ) -> PinnedReplayDossier:
        projection = _project_result(result)
        detached = copy.deepcopy(result)
        entry = PinnedReplayDossier(key=key, result=detached, projection=projection)
        with self._lock:
            existing = self._entries.get(key.digest)
            if existing is not None:
                if existing.key != key:
                    raise RuntimeError(
                        "FI.PINNED_REPLAY_DOSSIER.KEY_COLLISION: digest mapped to a different key"
                    )
                if existing.projection != projection:
                    raise RuntimeError(
                        "FI.PINNED_REPLAY_DOSSIER.NON_DETERMINISTIC_RESULT: "
                        "same exact request produced different public dossier"
                    )
                return existing
            self._entries[key.digest] = entry
        return entry

    def verify(
        self,
        entry: PinnedReplayDossier,
        reference: "ReplayResult",
    ) -> None:
        reference_projection = _project_result(reference)
        if reference_projection != entry.projection:
            expected = hashlib.sha256(entry.projection).hexdigest()
            actual = hashlib.sha256(reference_projection).hexdigest()
            raise PinnedReplayDossierMismatch(
                "FI.PINNED_REPLAY_DOSSIER.PARITY_MISMATCH: "
                f"key={entry.key.digest} expected={expected} actual={actual}"
            )

    def clear(self) -> None:
        with self._lock:
            self._entries.clear()

    def __len__(self) -> int:
        with self._lock:
            return len(self._entries)


__all__ = [
    "PINNED_REPLAY_DOSSIER_SCHEMA",
    "PinnedReplayCacheKey",
    "PinnedReplayDossier",
    "PinnedReplayDossierMismatch",
    "PinnedReplayDossierProjectionError",
    "PinnedReplayDossierStore",
]
