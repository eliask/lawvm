"""Strict JSON boundary for exact UK replay/keeper state coordinates.

The structural-review API already accepts typed :class:`UKLegalStateCoordinate`
values.  This module is the small, explicit projection boundary used by the
source-first baseline command: JSON is decoded once, validated completely,
and handed to replay as typed coordinates.  It never supplies a default date,
territory, purpose, or effect checkpoint.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
import json
from pathlib import Path
from typing import cast

from lawvm.uk_legislation.state_coordinate import (
    UKCoordinateDimension,
    UKCoordinateDimensionName,
    UKCoordinateDimensionStatus,
    UKEffectCheckpoint,
    UKEffectCheckpointKind,
    UKKeeperManifestation,
    UKKeeperManifestationKind,
    UKLegalStateCoordinate,
    UK_COORDINATE_MANIFEST_RULE_ID,
)


UK_COORDINATE_MANIFEST_SCHEMA = "lawvm.uk_coordinate_manifest.v1"
_COORDINATE_SCHEMA = "uk_legal_state_coordinate.v1"


class UKCoordinateManifestError(ValueError):
    """A coordinate manifest cannot be admitted at the JSON boundary."""


def _error(path: str, reason: str) -> UKCoordinateManifestError:
    return UKCoordinateManifestError(
        f"{UK_COORDINATE_MANIFEST_RULE_ID}: {path}: {reason}"
    )


def _mapping(value: object, *, path: str) -> Mapping[str, object]:
    if not isinstance(value, Mapping):
        raise _error(path, f"expected an object, got {type(value).__name__}")
    if any(not isinstance(key, str) for key in value):
        raise _error(path, "object keys must be strings")
    return cast(Mapping[str, object], value)


def _keys(
    value: Mapping[str, object],
    *,
    path: str,
    required: Sequence[str],
    optional: Sequence[str] = (),
) -> None:
    allowed = frozenset((*required, *optional))
    missing = tuple(key for key in required if key not in value)
    unknown = tuple(sorted(key for key in value if key not in allowed))
    if missing:
        raise _error(path, f"missing required field(s): {', '.join(missing)}")
    if unknown:
        raise _error(path, f"unknown field(s): {', '.join(unknown)}")


def _field(value: Mapping[str, object], key: str, *, path: str) -> object:
    # Callers have already passed _keys; keeping this check local makes a
    # malformed mapping fail with the same named diagnostic if reused later.
    if key not in value:
        raise _error(path, f"missing required field: {key}")
    return value[key]


def _text(value: Mapping[str, object], key: str, *, path: str) -> str:
    raw = _field(value, key, path=path)
    if not isinstance(raw, str):
        raise _error(f"{path}.{key}", f"expected text, got {type(raw).__name__}")
    return raw


def _bool(value: Mapping[str, object], key: str, *, path: str) -> bool:
    raw = _field(value, key, path=path)
    if type(raw) is not bool:
        raise _error(f"{path}.{key}", f"expected boolean, got {type(raw).__name__}")
    return raw


def _text_list(value: Mapping[str, object], key: str, *, path: str) -> tuple[str, ...]:
    raw = _field(value, key, path=path)
    if not isinstance(raw, list):
        raise _error(f"{path}.{key}", f"expected an array, got {type(raw).__name__}")
    result: list[str] = []
    for index, item in enumerate(raw):
        if not isinstance(item, str):
            raise _error(
                f"{path}.{key}[{index}]",
                f"expected text, got {type(item).__name__}",
            )
        result.append(item)
    return tuple(result)


def _enum(enum_type: type, raw: str, *, path: str) -> object:
    try:
        return enum_type(raw)
    except ValueError as exc:
        raise _error(path, f"unknown enum value {raw!r}") from exc


def _coordinate(value: object, *, path: str) -> UKLegalStateCoordinate:
    mapping = _mapping(value, path=path)
    _keys(
        mapping,
        path=path,
        required=(
            "schema",
            "statute_id",
            "dimensions",
            "effect_checkpoint",
            "keeper_manifestation",
        ),
        optional=("coordinate_digest",),
    )
    schema = _text(mapping, "schema", path=path)
    if schema != _COORDINATE_SCHEMA:
        raise _error(f"{path}.schema", f"expected {_COORDINATE_SCHEMA!r}, got {schema!r}")
    statute_id = _text(mapping, "statute_id", path=path)

    raw_dimensions = _field(mapping, "dimensions", path=path)
    if not isinstance(raw_dimensions, list):
        raise _error(
            f"{path}.dimensions",
            f"expected an array, got {type(raw_dimensions).__name__}",
        )
    dimensions: list[UKCoordinateDimension] = []
    for index, raw_dimension in enumerate(raw_dimensions):
        dimension_path = f"{path}.dimensions[{index}]"
        dimension = _mapping(raw_dimension, path=dimension_path)
        _keys(
            dimension,
            path=dimension_path,
            required=("name", "status", "value", "evidence_refs", "reason"),
        )
        name = _enum(
            UKCoordinateDimensionName,
            _text(dimension, "name", path=dimension_path),
            path=f"{dimension_path}.name",
        )
        status = _enum(
            UKCoordinateDimensionStatus,
            _text(dimension, "status", path=dimension_path),
            path=f"{dimension_path}.status",
        )
        if not isinstance(name, UKCoordinateDimensionName):
            raise _error(f"{dimension_path}.name", "enum decoding failed")
        if not isinstance(status, UKCoordinateDimensionStatus):
            raise _error(f"{dimension_path}.status", "enum decoding failed")
        try:
            dimensions.append(
                UKCoordinateDimension(
                    name=name,
                    status=status,
                    value=_text(dimension, "value", path=dimension_path),
                    evidence_refs=_text_list(
                        dimension, "evidence_refs", path=dimension_path
                    ),
                    reason=_text(dimension, "reason", path=dimension_path),
                )
            )
        except (TypeError, ValueError) as exc:
            raise _error(dimension_path, str(exc)) from exc
    if len(dimensions) != 8:
        raise _error(
            f"{path}.dimensions",
            f"expected exactly 8 dimensions, got {len(dimensions)}",
        )
    expected_names = (
        UKCoordinateDimensionName.LEGAL_AS_OF,
        UKCoordinateDimensionName.EXTENT,
        UKCoordinateDimensionName.APPLICATION,
        UKCoordinateDimensionName.PURPOSE,
        UKCoordinateDimensionName.SAVINGS,
        UKCoordinateDimensionName.EXPIRY,
        UKCoordinateDimensionName.PROSPECTIVE,
        UKCoordinateDimensionName.SOURCE_CUTOFF,
    )
    if tuple(dimension.name for dimension in dimensions) != expected_names:
        raise _error(
            f"{path}.dimensions",
            "dimensions must appear once each in canonical legal-state order",
        )
    by_name = {dimension.name: dimension for dimension in dimensions}

    checkpoint_path = f"{path}.effect_checkpoint"
    checkpoint_mapping = _mapping(
        _field(mapping, "effect_checkpoint", path=path), path=checkpoint_path
    )
    _keys(
        checkpoint_mapping,
        path=checkpoint_path,
        required=("kind", "account_root", "source_cutoff", "included_effect_ids"),
    )
    checkpoint_kind = _enum(
        UKEffectCheckpointKind,
        _text(checkpoint_mapping, "kind", path=checkpoint_path),
        path=f"{checkpoint_path}.kind",
    )
    if not isinstance(checkpoint_kind, UKEffectCheckpointKind):
        raise _error(f"{checkpoint_path}.kind", "enum decoding failed")
    try:
        checkpoint = UKEffectCheckpoint(
            kind=checkpoint_kind,
            account_root=_text(
                checkpoint_mapping, "account_root", path=checkpoint_path
            ),
            source_cutoff=_text(
                checkpoint_mapping, "source_cutoff", path=checkpoint_path
            ),
            included_effect_ids=_text_list(
                checkpoint_mapping, "included_effect_ids", path=checkpoint_path
            ),
        )
    except (TypeError, ValueError) as exc:
        raise _error(checkpoint_path, str(exc)) from exc

    manifestation_path = f"{path}.keeper_manifestation"
    manifestation_mapping = _mapping(
        _field(mapping, "keeper_manifestation", path=path), path=manifestation_path
    )
    _keys(
        manifestation_mapping,
        path=manifestation_path,
        required=(
            "kind",
            "locator",
            "digest",
            "legal_as_of",
            "effect_checkpoint",
            "outstanding_unapplied_effects",
            "source_status",
        ),
    )
    manifestation_kind = _enum(
        UKKeeperManifestationKind,
        _text(manifestation_mapping, "kind", path=manifestation_path),
        path=f"{manifestation_path}.kind",
    )
    manifestation_checkpoint = _enum(
        UKEffectCheckpointKind,
        _text(manifestation_mapping, "effect_checkpoint", path=manifestation_path),
        path=f"{manifestation_path}.effect_checkpoint",
    )
    if not isinstance(manifestation_kind, UKKeeperManifestationKind):
        raise _error(f"{manifestation_path}.kind", "enum decoding failed")
    if not isinstance(manifestation_checkpoint, UKEffectCheckpointKind):
        raise _error(
            f"{manifestation_path}.effect_checkpoint", "enum decoding failed"
        )
    try:
        manifestation = UKKeeperManifestation(
            kind=manifestation_kind,
            locator=_text(manifestation_mapping, "locator", path=manifestation_path),
            digest=_text(manifestation_mapping, "digest", path=manifestation_path),
            legal_as_of=_text(
                manifestation_mapping, "legal_as_of", path=manifestation_path
            ),
            effect_checkpoint=manifestation_checkpoint,
            outstanding_unapplied_effects=_bool(
                manifestation_mapping,
                "outstanding_unapplied_effects",
                path=manifestation_path,
            ),
            source_status=_text(
                manifestation_mapping, "source_status", path=manifestation_path
            ),
        )
        coordinate = UKLegalStateCoordinate(
            statute_id=statute_id,
            legal_as_of=by_name[UKCoordinateDimensionName.LEGAL_AS_OF],
            extent=by_name[UKCoordinateDimensionName.EXTENT],
            application=by_name[UKCoordinateDimensionName.APPLICATION],
            purpose=by_name[UKCoordinateDimensionName.PURPOSE],
            savings=by_name[UKCoordinateDimensionName.SAVINGS],
            expiry=by_name[UKCoordinateDimensionName.EXPIRY],
            prospective=by_name[UKCoordinateDimensionName.PROSPECTIVE],
            source_cutoff=by_name[UKCoordinateDimensionName.SOURCE_CUTOFF],
            effect_checkpoint=checkpoint,
            keeper_manifestation=manifestation,
        )
    except (KeyError, TypeError, ValueError) as exc:
        raise _error(path, str(exc)) from exc
    supplied_digest = mapping.get("coordinate_digest")
    if supplied_digest is not None:
        if not isinstance(supplied_digest, str):
            raise _error(
                f"{path}.coordinate_digest",
                f"expected text, got {type(supplied_digest).__name__}",
            )
        if supplied_digest != coordinate.coordinate_digest:
            raise _error(
                f"{path}.coordinate_digest",
                "does not match the canonical coordinate digest",
            )
    return coordinate


@dataclass(frozen=True, slots=True)
class UKCoordinateManifestEntry:
    """One statute's exact replay and keeper coordinates."""

    statute_id: str
    replay_coordinate: UKLegalStateCoordinate
    oracle_coordinate: UKLegalStateCoordinate

    def __post_init__(self) -> None:
        if type(self.statute_id) is not str:
            raise TypeError("coordinate manifest entry statute_id must be text")
        if type(self.replay_coordinate) is not UKLegalStateCoordinate:
            raise TypeError(
                "coordinate manifest entry replay_coordinate must be UKLegalStateCoordinate"
            )
        if type(self.oracle_coordinate) is not UKLegalStateCoordinate:
            raise TypeError(
                "coordinate manifest entry oracle_coordinate must be UKLegalStateCoordinate"
            )
        if not self.statute_id.strip():
            raise ValueError("coordinate manifest entry requires statute_id")
        if self.replay_coordinate.statute_id != self.statute_id:
            raise ValueError("replay coordinate/statute id mismatch")
        if self.oracle_coordinate.statute_id != self.statute_id:
            raise ValueError("oracle coordinate/statute id mismatch")


@dataclass(frozen=True, slots=True)
class UKCoordinateManifest:
    """Validated coordinate pairs indexed by statute id."""

    entries: tuple[UKCoordinateManifestEntry, ...]

    def __post_init__(self) -> None:
        entries = tuple(self.entries)
        if any(type(entry) is not UKCoordinateManifestEntry for entry in entries):
            raise TypeError(
                "coordinate manifest entries must be UKCoordinateManifestEntry values"
            )
        if not entries:
            raise ValueError("coordinate manifest requires at least one entry")
        statute_ids = tuple(entry.statute_id for entry in entries)
        if len(set(statute_ids)) != len(statute_ids):
            raise ValueError("coordinate manifest statute ids must be unique")
        object.__setattr__(self, "entries", tuple(sorted(entries, key=lambda item: item.statute_id)))

    def for_statute(self, statute_id: str) -> UKCoordinateManifestEntry:
        if type(statute_id) is not str or not statute_id.strip():
            raise UKCoordinateManifestError(
                f"{UK_COORDINATE_MANIFEST_RULE_ID}: statute lookup requires non-empty text"
            )
        for entry in self.entries:
            if entry.statute_id == statute_id:
                return entry
        raise UKCoordinateManifestError(
            f"{UK_COORDINATE_MANIFEST_RULE_ID}: missing coordinate entry for {statute_id!r}"
        )


def load_uk_coordinate_manifest(path: Path) -> UKCoordinateManifest:
    """Load and strictly validate a coordinate manifest from JSON."""

    try:
        raw_text = path.read_text(encoding="utf-8")
    except OSError as exc:
        raise _error(str(path), f"cannot read manifest: {exc}") from exc
    try:
        decoded = json.loads(raw_text)
    except json.JSONDecodeError as exc:
        raise _error(str(path), f"invalid JSON at line {exc.lineno}, column {exc.colno}") from exc
    root = _mapping(decoded, path=str(path))
    _keys(root, path=str(path), required=("schema", "entries"))
    schema = _text(root, "schema", path=str(path))
    if schema != UK_COORDINATE_MANIFEST_SCHEMA:
        raise _error(f"{path}.schema", f"expected {UK_COORDINATE_MANIFEST_SCHEMA!r}, got {schema!r}")
    raw_entries = _field(root, "entries", path=str(path))
    if not isinstance(raw_entries, list):
        raise _error(f"{path}.entries", f"expected an array, got {type(raw_entries).__name__}")
    entries: list[UKCoordinateManifestEntry] = []
    for index, raw_entry in enumerate(raw_entries):
        entry_path = f"{path}.entries[{index}]"
        entry = _mapping(raw_entry, path=entry_path)
        _keys(
            entry,
            path=entry_path,
            required=("statute_id", "replay_coordinate", "oracle_coordinate"),
        )
        statute_id = _text(entry, "statute_id", path=entry_path)
        replay_coordinate = _coordinate(
            _field(entry, "replay_coordinate", path=entry_path),
            path=f"{entry_path}.replay_coordinate",
        )
        oracle_coordinate = _coordinate(
            _field(entry, "oracle_coordinate", path=entry_path),
            path=f"{entry_path}.oracle_coordinate",
        )
        try:
            entries.append(
                UKCoordinateManifestEntry(
                    statute_id=statute_id,
                    replay_coordinate=replay_coordinate,
                    oracle_coordinate=oracle_coordinate,
                )
            )
        except ValueError as exc:
            raise _error(entry_path, str(exc)) from exc
    try:
        return UKCoordinateManifest(tuple(entries))
    except ValueError as exc:
        raise _error(str(path), str(exc)) from exc


__all__ = [
    "UK_COORDINATE_MANIFEST_RULE_ID",
    "UK_COORDINATE_MANIFEST_SCHEMA",
    "UKCoordinateManifest",
    "UKCoordinateManifestEntry",
    "UKCoordinateManifestError",
    "load_uk_coordinate_manifest",
]
