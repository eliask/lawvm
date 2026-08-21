"""Shared cross-cutting contracts that sit above the semantic kernel.

These are not kernel semantics themselves. They describe how products report
status, degradation, and artifact identity across core, analysis, and tooling.

API tier
--------
Stable cross-cutting product/reporting contract. These wrappers exist above the
semantic kernel and are intended for persisted/published artifact boundaries.
"""
from collections.abc import Callable
from dataclasses import dataclass
from enum import StrEnum
from math import isfinite
from typing import Any, Literal, cast, final

from lawvm.core.frozen_values import FrozenDict

StatusKind = Literal["complete", "partial", "blocked", "failed"]
STATUS_KINDS = frozenset({"complete", "partial", "blocked", "failed"})


type WireScalar = None | bool | int | float | str
# Static checker waist: ty collapses recursive wire aliases into Divergent
# (astral-sh/ty#3699). Annotate as Any; ``to_wire_jsonable`` remains the
# runtime recursive shape gate.
type WireValue = Any


class WireEncodingError(TypeError):
    """A value cannot cross the exact public/storage wire boundary."""


WireCodec = Callable[[object], WireValue]
_WIRE_CODECS: dict[type[object], WireCodec] = {}


def register_wire_codec(value_type: type[object], codec: WireCodec) -> None:
    """Register the exact codec for one public/storage value type.

    Lookup is intentionally exact: a subclass does not inherit a codec by
    accident, and no runtime reflection or ``repr`` fallback can authorize a
    value at this boundary.
    """
    if not isinstance(value_type, type):
        raise TypeError("wire codec value_type must be a type")
    if not callable(codec):
        raise TypeError("wire codec must be callable")
    if value_type in _WIRE_CODECS:
        raise ValueError(f"wire codec already registered for {value_type.__name__}")
    _WIRE_CODECS[value_type] = codec


@final
@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class ProcessingStatus:
    """Machine-readable product status for complete/partial/blocked/failed flows."""

    kind: StatusKind
    blockers: tuple[str, ...] = ()

    def __post_init__(self) -> None:
        if type(self.kind) is not str or self.kind not in STATUS_KINDS:
            raise ValueError(f"ProcessingStatus.kind must be one of {sorted(STATUS_KINDS)}")
        if type(self.blockers) not in (tuple, list):
            raise TypeError("ProcessingStatus.blockers must be a tuple or list of exact strings")
        raw_blockers = tuple(self.blockers)
        if any(type(blocker) is not str for blocker in raw_blockers):
            raise TypeError("ProcessingStatus.blockers must contain only exact strings")
        blockers = tuple(blocker for blocker in raw_blockers if blocker.strip())
        if self.kind == "complete" and blockers:
            raise ValueError("ProcessingStatus(kind='complete') must not carry blockers")
        if self.kind != "complete" and not blockers:
            raise ValueError(f"ProcessingStatus(kind={self.kind!r}) requires at least one blocker")
        object.__setattr__(self, "blockers", blockers)

    @property
    def is_degraded(self) -> bool:
        return self.kind != "complete"

    def to_jsonable_dict(self) -> dict[str, WireValue]:
        """Return the wire shape for a processing status."""
        return {
            "kind": self.kind,
            "blockers": list(self.blockers),
        }


# Frozen singleton for "no degradation" defaults — safe to share as a field
# ``default=`` because ``ProcessingStatus`` is frozen (no callback factory).
PROCESSING_STATUS_COMPLETE = ProcessingStatus(kind="complete")


@final
@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class ArtifactEnvelope[T]:
    """Versioned wrapper for persisted or published artifacts."""

    schema: str
    producer: str
    version: str
    payload: T
    processing_status: ProcessingStatus = PROCESSING_STATUS_COMPLETE

    def __post_init__(self) -> None:
        if type(self.schema) is not str or not self.schema.strip():
            raise ValueError("ArtifactEnvelope.schema must be non-empty")
        if type(self.producer) is not str or not self.producer.strip():
            raise ValueError("ArtifactEnvelope.producer must be non-empty")
        if type(self.version) is not str or not self.version.strip():
            raise ValueError("ArtifactEnvelope.version must be non-empty")
        if type(self.processing_status) is not ProcessingStatus:
            raise ValueError("ArtifactEnvelope.processing_status must be a ProcessingStatus")

    def to_jsonable_dict(self) -> dict[str, WireValue]:
        """Return the wire shape for a persisted artifact envelope."""
        return {
            "schema": self.schema,
            "producer": self.producer,
            "version": self.version,
            "payload": to_wire_jsonable(self.payload),
            "processing_status": self.processing_status.to_jsonable_dict(),
        }


def _wire_error(path: str, message: str) -> WireEncodingError:
    return WireEncodingError(f"wire value rejected at {path}: {message}")


def to_wire_jsonable(value: object, *, path: str = "<root>") -> WireValue:
    """Encode only exact JSON-shaped values and explicitly registered codecs.

    Tuples are the sole compatibility conversion: they are immutable phase
    carriers whose wire representation is an array. Sets, arbitrary mappings,
    non-string keys, and objects without a registered codec are rejected. The
    previous ``repr`` fallback made an unsupported semantic object look like a
    successful persisted value, so failure is now typed and path-bearing.
    """
    value_type = type(value)
    if value is None:
        return None
    if value_type is str:
        return cast(str, value)
    if value_type is bool:
        return cast(bool, value)
    if value_type is int:
        return cast(int, value)
    if value_type is float:
        float_value = cast(float, value)
        if not isfinite(float_value):
            raise _wire_error(path, "non-finite float is not a wire value")
        return float_value
    if isinstance(value, StrEnum):
        # A declared string enum is a typed semantic scalar, not an arbitrary
        # object.  Project its explicit wire value while keeping the exact
        # codec boundary for all other enum/object types.
        return to_wire_jsonable(value.value, path=path)

    codec = _WIRE_CODECS.get(value_type)
    if codec is not None:
        encoded = codec(value)
        return to_wire_jsonable(encoded, path=path)

    if value_type is dict:
        encoded: dict[str, WireValue] = {}
        mapping = cast(dict[object, object], value)
        for key, inner in mapping.items():
            if type(key) is not str:
                raise _wire_error(
                    f"{path}.<key>",
                    f"mapping key must be an exact str, got {type(key).__name__}",
                )
            encoded[key] = to_wire_jsonable(inner, path=f"{path}.{key}")
        return encoded
    if value_type is list or value_type is tuple:
        sequence = cast(list[object] | tuple[object, ...], value)
        return [
            to_wire_jsonable(inner, path=f"{path}[{index}]")
            for index, inner in enumerate(sequence)
        ]
    raise _wire_error(path, f"no exact codec for {value_type.__name__}")


def _processing_status_codec(value: object) -> WireValue:
    status = value
    if not isinstance(status, ProcessingStatus):
        raise TypeError("processing status codec received the wrong value type")
    return status.to_jsonable_dict()


def _artifact_envelope_codec(value: object) -> WireValue:
    envelope = value
    if not isinstance(envelope, ArtifactEnvelope):
        raise TypeError("artifact envelope codec received the wrong value type")
    return envelope.to_jsonable_dict()


def _frozen_dict_codec(value: object) -> WireValue:
    frozen = value
    if type(frozen) is not FrozenDict:
        raise TypeError("frozen dict codec received the wrong value type")
    return dict(frozen)


register_wire_codec(ProcessingStatus, _processing_status_codec)
register_wire_codec(ArtifactEnvelope, _artifact_envelope_codec)
register_wire_codec(FrozenDict, _frozen_dict_codec)
