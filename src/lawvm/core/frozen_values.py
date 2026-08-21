"""Frozen mapping and JSON-safe value helpers used by core IR types."""

from copy import deepcopy
from enum import Enum, StrEnum
import json
from math import isfinite
from typing import Any, Self, SupportsIndex, TypeAlias, cast, override
from collections.abc import Mapping

# Structural mirror of lawvm.substrate.canonical_json.JsonValue — local copy so
# this module never imports substrate (avoids substrate→core.source_document cycle).
JsonScalar: TypeAlias = str | int | bool | None
# Mirror substrate.canonical_json: Any for ty; runtime freeze still recursive.
JsonValue: TypeAlias = Any


_SCALAR_VALUE_TYPES = (str, int, float, bool, type(None))
FROZEN_JSON_PROJECTION_RULE_ID = "frozen_values.json_projection_v1"

class FrozenDict(dict[str, JsonValue]):
    """A deepcopy-friendly immutable dict for kernel IR attrs/metadata."""

    @override
    def __setitem__(self, key: str, value: JsonValue) -> None:
        raise TypeError("FrozenDict is immutable")

    @override
    def __delitem__(self, key: str) -> None:
        raise TypeError("FrozenDict is immutable")

    @override
    def clear(self) -> None:
        raise TypeError("FrozenDict is immutable")

    @override
    def pop(self, key: str, default: JsonValue = None) -> JsonValue:
        raise TypeError("FrozenDict is immutable")

    @override
    def popitem(self) -> tuple[str, JsonValue]:
        raise TypeError("FrozenDict is immutable")

    @override
    def setdefault(self, key: str, default: JsonValue = None) -> JsonValue:
        raise TypeError("FrozenDict is immutable")

    @override
    def update(self, *args: JsonValue, **kwargs: JsonValue) -> None:
        raise TypeError("FrozenDict is immutable")

    @override
    def __ior__(self, other: JsonValue) -> Self:
        raise TypeError("FrozenDict is immutable")

    def __copy__(self) -> "FrozenDict":
        return FrozenDict(self)

    def __deepcopy__(self, memo: dict[int, JsonValue]) -> "FrozenDict":
        # FrozenDict is a boundary type: preserve the immutable wrapper and
        # deep-copy nested payloads so copied core objects remain safe.
        frozen = FrozenDict({deepcopy(k, memo): _freeze_value(deepcopy(v, memo)) for k, v in self.items()})
        memo[id(self)] = frozen
        return frozen

    @override
    def __reduce_ex__(self, protocol: SupportsIndex) -> tuple[type["FrozenDict"], tuple[dict[str, JsonValue]]]:
        return (FrozenDict, (dict(self),))


# Static checker waist: ty collapses recursive diagnostic aliases into Divergent
# (same class as JsonValue / astral-sh/ty#3699). Annotate as Any for the type
# checker; ``require_frozen_diagnostic_mapping`` / freeze walks remain the
# runtime recursive shape gate.
type FrozenDiagnosticValue = Any

FROZEN_DIAGNOSTIC_VALUE_RULE_ID = "frozen_values.diagnostic_value"


def _require_frozen_diagnostic_value(value: JsonValue, *, path: str) -> FrozenDiagnosticValue:
    """Validate one recursively frozen, tuple-preserving diagnostic value.

    String-enum values are normalized to their string representation because
    diagnostic projections historically accept string-valued enum members
    anywhere a string status is accepted.  Other unsupported object values
    fail loudly.
    """

    if type(value) is str:
        return value
    if isinstance(value, Enum):
        enum_value = value.value
        if type(enum_value) is str:
            return enum_value
        raise TypeError(
            f"{path} contains a non-string enum value; "
            f"rule_id={FROZEN_DIAGNOSTIC_VALUE_RULE_ID}"
        )
    if type(value) in _SCALAR_VALUE_TYPES:
        return cast(FrozenDiagnosticValue, value)
    if type(value) is tuple:
        return tuple(
            _require_frozen_diagnostic_value(item, path=f"{path}[{index}]")
            for index, item in enumerate(value)
        )
    if type(value) is frozenset:
        return frozenset(
            _require_frozen_diagnostic_value(item, path=f"{path}[]")
            for item in value
        )
    if type(value) is FrozenDict:
        result: dict[str, FrozenDiagnosticValue] = {}
        for key, item in value.items():
            if type(key) is not str:
                raise TypeError(
                    f"{path} has a non-string key; "
                    f"rule_id={FROZEN_DIAGNOSTIC_VALUE_RULE_ID}"
                )
            result[key] = _require_frozen_diagnostic_value(item, path=f"{path}.{key}")
        return FrozenDict(result)
    raise TypeError(
        f"{path} contains unsupported diagnostic value {type(value).__name__}; "
        f"rule_id={FROZEN_DIAGNOSTIC_VALUE_RULE_ID}"
    )


def require_frozen_diagnostic_mapping(
    values: Mapping[str, JsonValue],
    *,
    path: str,
) -> FrozenDict:
    """Validate and recursively freeze a diagnostic detail mapping."""

    if not isinstance(values, Mapping):
        raise TypeError(
            f"{path} must be a mapping; rule_id={FROZEN_DIAGNOSTIC_VALUE_RULE_ID}"
        )
    frozen = freeze_mapping(values)
    result = _require_frozen_diagnostic_value(frozen, path=path)
    if type(result) is not FrozenDict:
        raise TypeError(
            f"{path} must encode as a mapping; "
            f"rule_id={FROZEN_DIAGNOSTIC_VALUE_RULE_ID}"
        )
    return result


def _freeze_value(value: JsonValue) -> JsonValue:
    """Recursively freeze mutable container values used inside kernel payloads."""
    value_type = type(value)
    if value_type in _SCALAR_VALUE_TYPES:
        return value
    if value_type is FrozenDict:
        return value
    if value_type is dict:
        return FrozenDict({key: _freeze_value(inner) for key, inner in value.items()})
    if value_type is list or value_type is tuple:
        return tuple(_freeze_value(inner) for inner in value)
    if value_type is set or value_type is frozenset:
        return frozenset(_freeze_value(inner) for inner in value)
    if isinstance(value, FrozenDict):
        return value
    if isinstance(value, dict):
        return FrozenDict({key: _freeze_value(inner) for key, inner in value.items()})
    if isinstance(value, list | tuple):
        return tuple(_freeze_value(inner) for inner in value)
    if isinstance(value, set | frozenset):
        return frozenset(_freeze_value(inner) for inner in value)
    return value


def freeze_mapping(values: Mapping[str, JsonValue]) -> FrozenDict:
    """Freeze a string-keyed mapping and all nested container values."""

    if not isinstance(values, Mapping):
        raise ValueError("values must be a mapping")
    return FrozenDict({key: _freeze_value(value) for key, value in values.items()})


def _jsonable_value(value: JsonValue, *, path: str) -> JsonValue:
    """Validate and convert one IR value into a JSON-safe projection.

    The projection accepts built-in containers (including their benign
    subclasses) and exact scalars (plus declared string enums).  This is
    deliberately stricter than ``_freeze_value``: a frozen in-memory value is
    not automatically a wire value, and a container subclass must not get to
    execute custom iteration or ``repr`` behavior at this boundary.  Set
    membership is projected as an array, but its order is derived from the
    normalized JSON bytes rather than ambient iteration or ``repr``.
    """
    value_type = type(value)
    if value is None or value_type in (str, int, float, bool):
        if value_type is float and not isfinite(cast(float, value)):
            raise TypeError(
                f"Value at {path} is not JSON-serializable: non-finite float; "
                f"rule_id={FROZEN_JSON_PROJECTION_RULE_ID}"
            )
        return value
    if isinstance(value, StrEnum):
        enum_value = value.value
        if type(enum_value) is not str:
            raise TypeError(
                f"Value at {path} is not JSON-serializable: non-string StrEnum; "
                f"rule_id={FROZEN_JSON_PROJECTION_RULE_ID}"
            )
        return enum_value
    if isinstance(value, dict):
        out: dict[str, JsonValue] = {}
        # Call the built-in descriptor directly so a container subclass cannot
        # smuggle semantic behavior through an overridden ``items`` method.
        for key, inner in dict.items(value):
            if type(key) is not str:
                raise TypeError(
                    f"Non-string key at {path}: type {type(key).__name__}; "
                    f"rule_id={FROZEN_JSON_PROJECTION_RULE_ID}"
                )
            out[key] = _jsonable_value(inner, path=f"{path}.{key}")
        return out
    if isinstance(value, list):
        return [
            _jsonable_value(inner, path=f"{path}[{idx}]")
            for idx, inner in enumerate(list.__iter__(value))
        ]
    if isinstance(value, tuple):
        return [
            _jsonable_value(inner, path=f"{path}[{idx}]")
            for idx, inner in enumerate(tuple.__iter__(value))
        ]
    if isinstance(value, (set, frozenset)):
        member_iterator = (
            set.__iter__(value)
            if isinstance(value, set)
            else frozenset.__iter__(value)
        )
        normalized = [
            _jsonable_value(inner, path=f"{path}[]")
            for inner in member_iterator
        ]
        try:
            return sorted(
                normalized,
                key=lambda item: json.dumps(
                    item,
                    ensure_ascii=True,
                    sort_keys=True,
                    separators=(",", ":"),
                    allow_nan=False,
                ),
            )
        except (TypeError, ValueError) as exc:
            raise TypeError(
                f"Value at {path} is not JSON-serializable: set member ordering failed; "
                f"rule_id={FROZEN_JSON_PROJECTION_RULE_ID}"
            ) from exc
    raise TypeError(
        f"Value at {path} is not JSON-serializable: {value_type.__name__}; "
        f"rule_id={FROZEN_JSON_PROJECTION_RULE_ID}"
    )
