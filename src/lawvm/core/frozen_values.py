"""Frozen mapping and JSON-safe value helpers used by core IR types."""

from copy import deepcopy
from dataclasses import dataclass
from enum import Enum, StrEnum
import json
from math import isfinite
from typing import (
    Protocol,
    Self,
    SupportsIndex,
    TypeVar,
    final,
    overload,
    override,
)
from collections.abc import Callable, Iterable, Iterator, Mapping
from types import MappingProxyType
from lawvm.substrate.canonical_json import JsonValue

# ``JsonValue`` is the authoritative substrate JSON/projection waist.  The
# recursive in-memory detail algebra is validated by the walkers below, not by
# a second recursive static alias: ``ty`` collapses such aliases into a broad
# divergent union at every consumer (astral-sh/ty#3699).  Keep the historical
# name as a compatibility spelling of the canonical substrate dynamic JSON
# exception; it must not become a second local value algebra.
FrozenDiagnosticValue = JsonValue
_FrozenValueT = TypeVar(
    "_FrozenValueT",
    bound=FrozenDiagnosticValue,
    default=FrozenDiagnosticValue,
)
_UpdateValueT = TypeVar("_UpdateValueT")


class _SupportsGetItem(Protocol[_UpdateValueT]):
    def __getitem__(self, key: str, /) -> _UpdateValueT: ...


class _SupportsKeysAndGetItem(_SupportsGetItem[_UpdateValueT], Protocol[_UpdateValueT]):
    def keys(self) -> Iterable[str]: ...


FROZEN_JSON_PROJECTION_RULE_ID = "frozen_values.json_projection_v1"

@final
@dataclass(
    frozen=True,
    slots=True,
    init=False,
    eq=False,
    repr=False,
    kw_only=True,
    match_args=False,
)
class FrozenDict(Mapping[str, _FrozenValueT]):
    """A closed, immutable mapping for kernel IR attrs/metadata.

    This is deliberately *not* a ``dict`` subclass.  Overriding the mutator
    methods on a dict subclass does not close the carrier: callers can invoke
    ``dict.__setitem__``/``dict.update``/``dict.clear``/``dict.__ior__``
    directly and mutate the supposedly frozen state.  The declared mapping
    proxy is the sole storage; construction copies and recursively freezes the
    input before installing that proxy.
    """

    # ``init=False`` on the *dataclass* keeps the ergonomic mapping constructor
    # under this class's control, while this field remains ``init=True`` in the
    # dataclass schema so ``dataclasses.replace`` can reconstruct the exact
    # closed backing store.  The private keyword is accepted only for the
    # constructor-shaped replace path below.
    _data: Mapping[str, FrozenDiagnosticValue]

    def __init_subclass__(cls, **kwargs: JsonValue) -> None:
        raise TypeError("FrozenDict is a closed carrier and cannot be subclassed")

    def __init__(
        self,
        mapping: Mapping[str, _FrozenValueT] | Iterable[tuple[str, _FrozenValueT]] = (),
        /,
        *,
        _data: Mapping[str, FrozenDiagnosticValue] | None = None,
        **kwargs: _FrozenValueT,
    ) -> None:
        if _data is not None:
            if mapping != () or kwargs:
                raise TypeError(
                    "FrozenDict private _data reconstruction cannot combine "
                    "with mapping or keyword entries"
                )
            if type(_data) is not MappingProxyType:
                raise TypeError(
                    "FrozenDict private _data must be an exact mapping proxy"
                )
            closed_private: dict[str, FrozenDiagnosticValue] = {}

            def require_closed(value: FrozenDiagnosticValue, *, path: str) -> None:
                if value is None or type(value) in {str, int, float, bool}:
                    return
                if type(value) is FrozenDict:
                    return
                if type(value) is tuple:
                    for index, item in enumerate(value):
                        require_closed(item, path=f"{path}[{index}]")
                    return
                if type(value) is frozenset:
                    for item in value:
                        require_closed(item, path=f"{path}[]")
                    return
                if isinstance(value, (dict, list, set)):
                    raise TypeError(
                        "FrozenDict private _data contains a mutable container "
                        f"at {path}"
                    )

            for key, value in _data.items():
                if type(key) is not str:
                    raise TypeError(
                        "FrozenDict private _data contains a non-string key"
                    )
                require_closed(value, path=f"FrozenDict.{key}")
                closed_private[key] = value
            object.__setattr__(
                self,
                "_data",
                MappingProxyType(closed_private),
            )
            return
        else:
            raw = dict(mapping, **kwargs)
        closed: dict[str, FrozenDiagnosticValue] = {}
        for key, value in raw.items():
            normalized_key = _require_exact_string_key(key, path="FrozenDict")
            closed[normalized_key] = _freeze_value(
                value,
                path=f"FrozenDict.{normalized_key}",
            )
        object.__setattr__(self, "_data", MappingProxyType(closed))

    @override
    def __getitem__(self, key: str, /) -> _FrozenValueT:
        return self._data[key]

    @override
    def __iter__(self) -> Iterator[str]:
        return iter(self._data)

    @override
    def __len__(self) -> int:
        return len(self._data)

    def __setitem__(self, key: str, value: _FrozenValueT) -> None:
        raise TypeError("FrozenDict is immutable")

    def __delitem__(self, key: str) -> None:
        raise TypeError("FrozenDict is immutable")

    def clear(self) -> None:
        raise TypeError("FrozenDict is immutable")

    @overload
    def pop(self, key: str, /) -> _FrozenValueT: ...

    @overload
    def pop(self, key: str, default: _FrozenValueT, /) -> _FrozenValueT: ...

    def pop(self, key: str, *args: _FrozenValueT) -> _FrozenValueT:
        raise TypeError("FrozenDict is immutable")

    def popitem(self) -> tuple[str, _FrozenValueT]:
        raise TypeError("FrozenDict is immutable")

    def setdefault(
        self,
        key: str,
        default: FrozenDiagnosticValue = None,
        /,
    ) -> _FrozenValueT:
        raise TypeError("FrozenDict is immutable")

    def update(
        self,
        other: _SupportsGetItem[_FrozenValueT]
        | Iterable[tuple[str, _FrozenValueT]] = (),
        /,
        **kwargs: _FrozenValueT,
    ) -> None:
        raise TypeError("FrozenDict is immutable")

    def copy(self) -> FrozenDict:
        """Return a fresh immutable snapshot, never a plain ``dict``."""

        return FrozenDict(self)

    def __or__(
        self,
        other: Mapping[str, _FrozenValueT],
    ) -> FrozenDict:
        """Merge into a fresh frozen carrier without retaining mutable values."""

        if not isinstance(other, Mapping):
            raise TypeError("FrozenDict union operand must be a mapping")
        merged = dict(self)
        merged.update(other)
        return FrozenDict(merged)

    def __ror__(
        self,
        other: Mapping[str, _FrozenValueT],
    ) -> FrozenDict:
        """Support ``mapping | FrozenDict`` with the same frozen result."""

        if not isinstance(other, Mapping):
            raise TypeError("FrozenDict union operand must be a mapping")
        merged = dict(other)
        merged.update(self)
        return FrozenDict(merged)

    def __ior__(
        self,
        other: _SupportsKeysAndGetItem[_FrozenValueT]
        | Iterable[tuple[str, _FrozenValueT]],
    ) -> Self:
        raise TypeError("FrozenDict is immutable")

    def __deepcopy__(self, memo: dict[int, JsonValue]) -> FrozenDict:
        """Deep-copy and re-close raw nested containers at this boundary."""

        frozen = FrozenDict({
            key: _freeze_value(deepcopy(value, memo), path=f"FrozenDict.{key}")
            for key, value in self.items()
        })
        memo[id(self)] = frozen
        return frozen

    @override
    def __reduce_ex__(self, protocol: SupportsIndex) -> tuple[type["FrozenDict"], tuple[dict[str, _FrozenValueT]]]:
        """Provide the sole copy/pickle reconstruction boundary.

        ``dict``'s default reducer rebuilds through the overridden mutators,
        which correctly fail for this immutable subclass.  Copy and pickle
        therefore share this constructor-shaped owner; nested values are
        deep-copied by the standard copy machinery before reconstruction.
        """
        return (FrozenDict, (dict(self),))

FROZEN_DIAGNOSTIC_VALUE_RULE_ID = "frozen_values.diagnostic_value"
FROZEN_VALUE_KEY_RULE_ID = "frozen_values.string_key"


def _require_exact_string_key(value: JsonValue, *, path: str) -> str:
    """Admit only exact string keys at every frozen-value boundary."""

    if type(value) is not str:
        raise TypeError(
            f"{path} has a non-string key of type {type(value).__name__}; "
            f"rule_id={FROZEN_VALUE_KEY_RULE_ID}"
        )
    return value


def _require_frozen_diagnostic_value(value: JsonValue, *, path: str) -> FrozenDiagnosticValue:
    """Validate one recursively frozen, tuple-preserving diagnostic value.

    ``StrEnum`` values and ordinary string-valued enum members are normalized
    to their string representation at this diagnostic-carrier boundary.  The
    latter remains an in-memory compatibility case for existing finding
    details; the raw IR JSON projection is deliberately stricter and accepts
    only ``StrEnum`` values.  Other unsupported object values fail loudly.
    """

    if type(value) is str:
        return value
    if isinstance(value, StrEnum):
        enum_value = value.value
        if type(enum_value) is str:
            return enum_value
        raise TypeError(
            f"{path} contains a non-string StrEnum value; "
            f"rule_id={FROZEN_DIAGNOSTIC_VALUE_RULE_ID}"
        )
    if isinstance(value, Enum):
        enum_value = value.value
        if type(enum_value) is str:
            return enum_value
        raise TypeError(
            f"{path} contains an Enum with a non-string value; "
            f"rule_id={FROZEN_DIAGNOSTIC_VALUE_RULE_ID}"
        )
    if value is None:
        return value
    if type(value) is int:
        return value
    if type(value) is float:
        return value
    if type(value) is bool:
        return value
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
            _require_exact_string_key(key, path=path)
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
    frozen = freeze_mapping(values, path=path)
    result = _require_frozen_diagnostic_value(frozen, path=path)
    if type(result) is not FrozenDict:
        raise TypeError(
            f"{path} must encode as a mapping; "
            f"rule_id={FROZEN_DIAGNOSTIC_VALUE_RULE_ID}"
        )
    return result


def _freeze_value(
    value: JsonValue,
    *,
    path: str = "<root>",
    _frozen_type: type[FrozenDict] = FrozenDict,
    _require_key: Callable[..., str] = _require_exact_string_key,
    _mapping_proxy_type: type[MappingProxyType] = MappingProxyType,
) -> FrozenDiagnosticValue:
    """Recursively freeze known containers without erasing typed values.

    ``freeze_mapping`` is also the immutable carrier boundary for typed
    non-JSON payloads such as ``SurfaceNode``.  It therefore preserves values
    outside this walk's known scalar/container algebra; diagnostic owners call
    :func:`require_frozen_diagnostic_mapping` when they need the stricter
    JSON-like closure.
    """
    def freeze(
        inner_value: JsonValue,
        *,
        inner_path: str,
    ) -> FrozenDiagnosticValue:
        if inner_value is None:
            return None
        if type(inner_value) is str:
            return inner_value
        if type(inner_value) is int:
            return inner_value
        if type(inner_value) is float:
            return inner_value
        if type(inner_value) is bool:
            return inner_value
        if type(inner_value) is _frozen_type:
            return inner_value
        if isinstance(inner_value, dict):
            frozen: dict[str, FrozenDiagnosticValue] = {}
            for key, nested in dict.items(inner_value):
                normalized_key = _require_key(key, path=inner_path)
                frozen[normalized_key] = freeze(
                    nested,
                    inner_path=f"{inner_path}.{normalized_key}",
                )
            return _frozen_type(_data=_mapping_proxy_type(frozen))
        if isinstance(inner_value, list):
            return tuple(
                freeze(nested, inner_path=f"{inner_path}[{index}]")
                for index, nested in enumerate(list.__iter__(inner_value))
            )
        if isinstance(inner_value, tuple):
            return tuple(
                freeze(nested, inner_path=f"{inner_path}[{index}]")
                for index, nested in enumerate(tuple.__iter__(inner_value))
            )
        if isinstance(inner_value, set):
            return frozenset(
                freeze(nested, inner_path=f"{inner_path}[]")
                for nested in set.__iter__(inner_value)
            )
        if isinstance(inner_value, frozenset):
            return frozenset(
                freeze(nested, inner_path=f"{inner_path}[]")
                for nested in frozenset.__iter__(inner_value)
            )
        # This is deliberately not a diagnostic rejection.  Typed carrier maps
        # use the same immutable boundary for values that are not JSON values;
        # strict diagnostic owners reject them in
        # ``_require_frozen_diagnostic_value``.
        return inner_value

    return freeze(value, inner_path=path)


def freeze_mapping(
    values: Mapping[str, JsonValue],
    *,
    path: str = "freeze_mapping",
    _mapping_type: type[Mapping[str, JsonValue]] = Mapping,
    _require_key: Callable[..., str] = _require_exact_string_key,
    _freeze: Callable[..., FrozenDiagnosticValue] = _freeze_value,
    _frozen_type: type[FrozenDict] = FrozenDict,
    _mapping_proxy_type: type[MappingProxyType] = MappingProxyType,
) -> FrozenDict:
    """Freeze a string-keyed mapping and all nested container values."""

    if not isinstance(values, _mapping_type):
        raise ValueError("values must be a mapping")
    frozen: dict[str, FrozenDiagnosticValue] = {}
    for key, value in values.items():
        normalized_key = _require_key(key, path=path)
        frozen[normalized_key] = _freeze(
            value,
            path=f"{path}.{normalized_key}",
        )
    return _frozen_type(_data=_mapping_proxy_type(frozen))


def _jsonable_value(
    value: JsonValue,
    *,
    path: str,
    _frozen_type: type[FrozenDict] = FrozenDict,
    _frozen_items: Callable[[FrozenDict], Iterable[tuple[str, JsonValue]]] = (
        FrozenDict.items
    ),
    _str_enum_type: type[StrEnum] = StrEnum,
    _enum_type: type[Enum] = Enum,
    _is_finite: Callable[[float], bool] = isfinite,
    _json_dumps: Callable[..., str] = json.dumps,
    _rule_id: str = FROZEN_JSON_PROJECTION_RULE_ID,
) -> JsonValue:
    """Validate and convert one IR value into a JSON-safe projection.

    The projection accepts built-in containers (including their benign
    subclasses) and exact scalars (plus declared string enums).  This is
    deliberately stricter than ``_freeze_value``: a frozen in-memory value is
    not automatically a wire value, and a container subclass must not get to
    execute custom iteration or ``repr`` behavior at this boundary.  Set
    membership is projected as an array, but its order is derived from the
    normalized JSON bytes rather than ambient iteration or ``repr``.
    """
    def project(inner_value: JsonValue, *, inner_path: str) -> JsonValue:
        value_type = type(inner_value)
        if inner_value is None:
            return None
        if type(inner_value) is str:
            return inner_value
        if type(inner_value) is int:
            return inner_value
        if type(inner_value) is float:
            if not _is_finite(inner_value):
                raise TypeError(
                    f"Value at {inner_path} is not JSON-serializable: "
                    f"non-finite float; rule_id={_rule_id}"
                )
            return inner_value
        if type(inner_value) is bool:
            return inner_value
        if isinstance(inner_value, _str_enum_type):
            enum_value = inner_value.value
            if type(enum_value) is not str:
                raise TypeError(
                    f"Value at {inner_path} is not JSON-serializable: "
                    f"non-string StrEnum; rule_id={_rule_id}"
                )
            return enum_value
        if isinstance(inner_value, _enum_type):
            raise TypeError(
                f"Value at {inner_path} is not JSON-serializable: unsupported "
                f"Enum type {type(inner_value).__name__}; rule_id={_rule_id}"
            )
        if type(inner_value) is _frozen_type:
            out: dict[str, JsonValue] = {}
            for key, nested in _frozen_items(inner_value):
                if type(key) is not str:
                    raise TypeError(
                        f"Non-string key at {inner_path}: type "
                        f"{type(key).__name__}; rule_id={_rule_id}"
                    )
                out[key] = project(
                    nested,
                    inner_path=f"{inner_path}.{key}",
                )
            return out
        if isinstance(inner_value, dict):
            out = {}
            # Call the built-in descriptor directly so a container subclass
            # cannot add behavior through an overridden ``items`` method.
            for key, nested in dict.items(inner_value):
                if type(key) is not str:
                    raise TypeError(
                        f"Non-string key at {inner_path}: type "
                        f"{type(key).__name__}; rule_id={_rule_id}"
                    )
                out[key] = project(
                    nested,
                    inner_path=f"{inner_path}.{key}",
                )
            return out
        if isinstance(inner_value, list):
            return [
                project(nested, inner_path=f"{inner_path}[{index}]")
                for index, nested in enumerate(list.__iter__(inner_value))
            ]
        if isinstance(inner_value, tuple):
            return [
                project(nested, inner_path=f"{inner_path}[{index}]")
                for index, nested in enumerate(tuple.__iter__(inner_value))
            ]
        if isinstance(inner_value, (set, frozenset)):
            member_iterator = (
                set.__iter__(inner_value)
                if isinstance(inner_value, set)
                else frozenset.__iter__(inner_value)
            )
            normalized = [
                project(nested, inner_path=f"{inner_path}[]")
                for nested in member_iterator
            ]
            try:
                return sorted(
                    normalized,
                    key=lambda item: _json_dumps(
                        item,
                        ensure_ascii=True,
                        sort_keys=True,
                        separators=(",", ":"),
                        allow_nan=False,
                    ),
                )
            except (TypeError, ValueError) as exc:
                raise TypeError(
                    f"Value at {inner_path} is not JSON-serializable: set "
                    f"member ordering failed; rule_id={_rule_id}"
                ) from exc
        raise TypeError(
            f"Value at {inner_path} is not JSON-serializable: "
            f"{value_type.__name__}; rule_id={_rule_id}"
        )

    return project(value, inner_path=path)
