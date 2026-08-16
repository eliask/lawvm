"""Typed compile-input boundary for Finland replay metadata.

Replay execution still exposes a mutable metadata sink for compatibility with
the existing evidence projectors.  The compile facade must not consume that
untyped map directly: it owns a small, named set of metadata channels while
the remaining channels are evidence that must survive the boundary unchanged.

``FiReplayCompileMetadata`` is therefore a snapshot, not a replay sink.  The
``from_legacy`` adapter validates the channels consumed by compilation and
retains every other key/value pair as opaque evidence.  ``to_legacy`` exists
only for parity tests and compatibility adapters; it never grants replay
authority or changes legal state.
"""

from __future__ import annotations

from collections.abc import Iterator, Mapping, MutableMapping, Sequence
from dataclasses import dataclass, field
from typing import ClassVar, Protocol, cast, final


_LINEAGE = "lineage"
_CUTOFF_DATE = "cutoff_date"
_ORACLE_VERSION_AMENDMENT_ID = "oracle_version_amendment_id"
_ORACLE_SUSPECT = "oracle_suspect"
_HTML_NONCOMMENSURABLE_REASON = "html_noncommensurable_reason"
_SOURCE_PATHOLOGIES = "source_pathologies"
_ELABORATION_OBSERVATIONS = "elaboration_observations"
_SPARSE_LEFTOVERS = "sparse_leftovers"
_SPARSE_SLOT_BINDINGS = "sparse_slot_bindings"

_COMPILE_KEYS = frozenset(
    {
        _LINEAGE,
        _CUTOFF_DATE,
        _ORACLE_VERSION_AMENDMENT_ID,
        _ORACLE_SUSPECT,
        _HTML_NONCOMMENSURABLE_REASON,
        _SOURCE_PATHOLOGIES,
        _ELABORATION_OBSERVATIONS,
        _SPARSE_LEFTOVERS,
        _SPARSE_SLOT_BINDINGS,
    }
)


class FiReplayMetadataCompatibilityMap(Protocol):
    """Named legacy map seam for replay-stage metadata writers.

    The replay pipeline historically exchanged a caller-owned mutable mapping
    whose values are JSON/projection-shaped evidence.  This protocol names
    that compatibility boundary instead of exposing ``dict[str, object]`` in
    the public adapter signature.  It is deliberately not a compile or replay
    authority carrier; :class:`FiReplayMetadataSink` snapshots and validates
    the known channels before compilation consumes them.
    """

    def __getitem__(self, key: str, /) -> object: ...

    def __setitem__(self, key: str, value: object, /) -> None: ...

    def __delitem__(self, key: str, /) -> None: ...

    def __iter__(self) -> Iterator[str]: ...

    def __len__(self) -> int: ...


@final
class FiReplayMetadataShapeError(ValueError):
    """Named failure for malformed legacy metadata at the compile waist."""

    code: ClassVar[str] = "FI_REPLAY_COMPILE_METADATA_SHAPE_INVALID"

    def __init__(self, *, key: str, detail: str) -> None:
        self.key = key
        self.detail = detail
        super().__init__(f"{self.code}: key={key!r}: {detail}")


def _scalar(values: Mapping[str, object], *, key: str) -> tuple[str, bool]:
    if key not in values:
        return "", False
    value = values[key]
    if value is None:
        return "", True
    if not isinstance(value, str):
        raise FiReplayMetadataShapeError(
            key=key,
            detail=f"expected str or None, got {type(value).__name__}",
        )
    return value, True


def _rows(
    values: Mapping[str, object],
    *,
    key: str,
) -> tuple[tuple[dict[str, object], ...], bool]:
    if key not in values or values[key] is None:
        return (), key in values
    raw = values[key]
    if not isinstance(raw, Sequence) or isinstance(raw, (str, bytes, bytearray)):
        raise FiReplayMetadataShapeError(
            key=key,
            detail="expected a sequence of mapping rows or None",
        )
    rows: list[dict[str, object]] = []
    for index, row in enumerate(raw):
        if not isinstance(row, Mapping):
            raise FiReplayMetadataShapeError(
                key=key,
                detail=f"row {index} is {type(row).__name__}, expected mapping",
            )
        if any(not isinstance(row_key, str) for row_key in row):
            raise FiReplayMetadataShapeError(
                key=key,
                detail=f"row {index} contains a non-string key",
            )
        rows.append(dict(cast(Mapping[str, object], row)))
    return tuple(rows), True


@final
@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class FiReplayCompileMetadata:
    """Validated metadata snapshot consumed by the Finland compile facade.

    The row channels remain mapping-shaped because their owning evidence
    schemas are still being migrated.  They are nevertheless bounded to
    immutable tuple populations at this waist.  Unknown channels are retained
    in insertion order and are never interpreted by compile logic.
    """

    lineage: tuple[dict[str, object], ...] = ()
    cutoff_date: str = ""
    oracle_version_amendment_id: str = ""
    oracle_suspect: str = ""
    html_noncommensurable_reason: str = ""
    source_pathologies: tuple[dict[str, object], ...] = ()
    elaboration_observations: tuple[dict[str, object], ...] = ()
    sparse_leftovers: tuple[dict[str, object], ...] = ()
    sparse_slot_bindings: tuple[dict[str, object], ...] = ()
    _present_keys: frozenset[str] = field(default=frozenset(), repr=False)
    _unknown_items: tuple[tuple[str, object], ...] = field(default=(), repr=False)
    _source_order: tuple[str, ...] = field(default=(), repr=False)

    replay_authorized: ClassVar[bool] = False
    authorizes_mutation: ClassVar[bool] = False

    @classmethod
    def empty(cls) -> "FiReplayCompileMetadata":
        """Return an empty compile-input snapshot."""

        return cls()

    @classmethod
    def from_legacy(cls, values: Mapping[str, object]) -> "FiReplayCompileMetadata":
        """Validate and snapshot the historical replay metadata mapping."""

        if not isinstance(values, Mapping):
            raise TypeError(
                "FiReplayCompileMetadata.from_legacy expects a mapping, "
                f"got {type(values).__name__}"
            )
        if any(not isinstance(key, str) for key in values):
            raise FiReplayMetadataShapeError(
                key="<mapping>",
                detail="metadata keys must be strings",
            )

        lineage, lineage_present = _rows(values, key=_LINEAGE)
        source_pathologies, source_pathologies_present = _rows(
            values,
            key=_SOURCE_PATHOLOGIES,
        )
        elaboration_observations, elaboration_present = _rows(
            values,
            key=_ELABORATION_OBSERVATIONS,
        )
        sparse_leftovers, sparse_leftovers_present = _rows(
            values,
            key=_SPARSE_LEFTOVERS,
        )
        sparse_slot_bindings, sparse_bindings_present = _rows(
            values,
            key=_SPARSE_SLOT_BINDINGS,
        )

        cutoff_date, cutoff_present = _scalar(values, key=_CUTOFF_DATE)
        oracle_version_amendment_id, oracle_version_present = _scalar(
            values,
            key=_ORACLE_VERSION_AMENDMENT_ID,
        )
        oracle_suspect, oracle_suspect_present = _scalar(values, key=_ORACLE_SUSPECT)
        html_noncommensurable_reason, html_reason_present = _scalar(
            values,
            key=_HTML_NONCOMMENSURABLE_REASON,
        )

        present_keys = frozenset(
            key
            for key, present in (
                (_LINEAGE, lineage_present),
                (_CUTOFF_DATE, cutoff_present),
                (_ORACLE_VERSION_AMENDMENT_ID, oracle_version_present),
                (_ORACLE_SUSPECT, oracle_suspect_present),
                (_HTML_NONCOMMENSURABLE_REASON, html_reason_present),
                (_SOURCE_PATHOLOGIES, source_pathologies_present),
                (_ELABORATION_OBSERVATIONS, elaboration_present),
                (_SPARSE_LEFTOVERS, sparse_leftovers_present),
                (_SPARSE_SLOT_BINDINGS, sparse_bindings_present),
            )
            if present
        )
        unknown_items = tuple(
            (key, value) for key, value in values.items() if key not in _COMPILE_KEYS
        )
        return cls(
            lineage=lineage,
            cutoff_date=cutoff_date,
            oracle_version_amendment_id=oracle_version_amendment_id,
            oracle_suspect=oracle_suspect,
            html_noncommensurable_reason=html_noncommensurable_reason,
            source_pathologies=source_pathologies,
            elaboration_observations=elaboration_observations,
            sparse_leftovers=sparse_leftovers,
            sparse_slot_bindings=sparse_slot_bindings,
            _present_keys=present_keys,
            _unknown_items=unknown_items,
            _source_order=tuple(values),
        )

    def to_legacy(self) -> FiReplayMetadataCompatibilityMap:
        """Render a compatibility mapping without dropping unknown channels."""

        known: dict[str, object] = {
            _LINEAGE: [dict(row) for row in self.lineage],
            _CUTOFF_DATE: self.cutoff_date,
            _ORACLE_VERSION_AMENDMENT_ID: self.oracle_version_amendment_id,
            _ORACLE_SUSPECT: self.oracle_suspect,
            _HTML_NONCOMMENSURABLE_REASON: self.html_noncommensurable_reason,
            _SOURCE_PATHOLOGIES: [dict(row) for row in self.source_pathologies],
            _ELABORATION_OBSERVATIONS: [dict(row) for row in self.elaboration_observations],
            _SPARSE_LEFTOVERS: [dict(row) for row in self.sparse_leftovers],
            _SPARSE_SLOT_BINDINGS: [dict(row) for row in self.sparse_slot_bindings],
        }
        unknown = {key: value for key, value in self._unknown_items}
        if self._source_order:
            values: dict[str, object] = {}
            for key in self._source_order:
                if key in self._present_keys:
                    values[key] = known[key]
                elif key in unknown:
                    values[key] = unknown[key]
            return values
        values = dict(unknown)
        values.update(
            (key, known[key]) for key in known if key in self._present_keys
        )
        return values


@final
class FiReplayMetadataSink(MutableMapping[str, object]):
    """Named mutable compatibility sink for replay-stage metadata writers.

    The backing mapping remains caller-owned and is mutated in place, so the
    historical ``replay_meta_out`` contract keeps identity and ordering.  The
    resolved replay call carries this wrapper rather than an untyped ``dict``;
    compile consumes only the validated :meth:`snapshot`.
    """

    __slots__ = ("_mapping",)

    replay_authorized: ClassVar[bool] = False
    authorizes_mutation: ClassVar[bool] = False

    def __init__(self, mapping: FiReplayMetadataCompatibilityMap) -> None:
        if not isinstance(mapping, MutableMapping):
            raise TypeError(
                "FiReplayMetadataSink requires a mutable mapping, "
                f"got {type(mapping).__name__}"
            )
        self._mapping = mapping

    @classmethod
    def wrap(
        cls,
        mapping: FiReplayMetadataCompatibilityMap | "FiReplayMetadataSink",
    ) -> "FiReplayMetadataSink":
        """Wrap a legacy map once, preserving an existing named sink."""

        if isinstance(mapping, cls):
            return mapping
        return cls(mapping)

    @property
    def legacy_mapping(self) -> FiReplayMetadataCompatibilityMap:
        """Return the caller-backed map for the explicit legacy adapter only."""

        return self._mapping

    def snapshot(self) -> FiReplayCompileMetadata:
        """Validate the current writer output at the compile-input waist."""

        return FiReplayCompileMetadata.from_legacy(
            cast(Mapping[str, object], self._mapping)
        )

    def __getitem__(self, key: str) -> object:
        return self._mapping[key]

    def __setitem__(self, key: str, value: object) -> None:
        self._mapping[key] = value

    def __delitem__(self, key: str) -> None:
        del self._mapping[key]

    def __iter__(self):
        return iter(self._mapping)

    def __len__(self) -> int:
        return len(self._mapping)


__all__ = [
    "FiReplayCompileMetadata",
    "FiReplayMetadataCompatibilityMap",
    "FiReplayMetadataShapeError",
    "FiReplayMetadataSink",
]
