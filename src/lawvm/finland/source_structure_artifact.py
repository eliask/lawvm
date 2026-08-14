"""Detached FI source-structure artifact.

This module owns the smallest useful source layer for cited-scope queries:
ordered body-unit identity and wrapper ancestry.  It deliberately excludes
source prose.  The full ``ObservedBodyInventoryWithWrapperFacts`` projection
still owns section text for payload witnesses; this artifact is only the
structure waist used by callers that do not need text.

The artifact is evidence and reusable input, never replay authority.  It
contains no XML element, source model, callback, live state, or executable
operation.  Its canonical encoding is strict so a future persistent stage
store can reject corruption rather than silently widening a query.
"""

from __future__ import annotations

import hashlib
import json
from collections.abc import Mapping
from dataclasses import dataclass
from typing import cast

from lawvm.contracts import WireValue
from lawvm.finland.body_pairing import (
    ObservedBodyInventoryWithWrapperFacts,
    ObservedBodyUnit,
    ObservedBodyWrapperFacts,
)


FI_SOURCE_STRUCTURE_ARTIFACT_SCHEMA = "lawvm.fi.source_structure_artifact.v0"
FI_SOURCE_STRUCTURE_COVERAGE = "operative_body_structure_without_text"


def _canonical_json(value: object) -> bytes:
    return json.dumps(
        value,
        ensure_ascii=False,
        sort_keys=True,
        separators=(",", ":"),
        allow_nan=False,
    ).encode("utf-8")


def _reject_duplicate_keys(pairs: list[tuple[str, object]]) -> dict[str, object]:
    result: dict[str, object] = {}
    for key, value in pairs:
        if key in result:
            raise ValueError(f"duplicate JSON key: {key!r}")
        result[key] = value
    return result


def _reject_nonfinite_constant(value: str) -> None:
    raise ValueError(f"non-finite JSON constant is not allowed: {value!r}")


def _required_text(name: str, value: object, *, allow_empty: bool = False) -> str:
    if type(value) is not str:
        raise ValueError(f"{name} must be a string")
    if not allow_empty and not value:
        raise ValueError(f"{name} must be non-empty")
    if value != value.strip():
        raise ValueError(f"{name} must not have surrounding whitespace")
    return value


def _required_digest(value: object) -> str:
    digest = _required_text("source_sha256", value)
    if not digest.startswith("sha256:"):
        raise ValueError("source_sha256 must use sha256: prefix")
    hex_digest = digest.removeprefix("sha256:")
    if len(hex_digest) != 64 or any(
        char not in "0123456789abcdef" for char in hex_digest
    ):
        raise ValueError("source_sha256 must be lowercase SHA-256 hex")
    return digest


def _scope_sort_key(scope: tuple[str | None, str | None]) -> tuple[str, str]:
    return (scope[0] or "", scope[1] or "")


def _part_sort_key(value: str | None) -> str:
    return value or ""


def _wire_scope(scope: tuple[str | None, str | None]) -> list[str | None]:
    return [scope[0], scope[1]]


def _read_scope(value: object, *, name: str) -> tuple[str | None, str | None]:
    if type(value) is not list or len(value) != 2:
        raise ValueError(f"{name} must be a two-element scope array")
    if any(item is not None and type(item) is not str for item in value):
        raise ValueError(f"{name} scope labels must be strings or null")
    scope = cast(tuple[str | None, str | None], (value[0], value[1]))
    if any(item is not None and item != item.strip() for item in scope):
        raise ValueError(f"{name} scope labels must not have surrounding whitespace")
    return scope


@dataclass(frozen=True, slots=True)
class FiSourceStructureUnit:
    """One ordered body unit without source prose."""

    unit_id: str
    kind: str
    label: str
    chapter_label: str = ""
    part_label: str = ""
    source_tag: str = ""

    def __post_init__(self) -> None:
        for name in ("unit_id", "kind", "label"):
            _required_text(f"FiSourceStructureUnit.{name}", getattr(self, name))
        for name in ("chapter_label", "part_label", "source_tag"):
            _required_text(
                f"FiSourceStructureUnit.{name}",
                getattr(self, name),
                allow_empty=True,
            )

    @classmethod
    def from_observed(cls, unit: ObservedBodyUnit) -> "FiSourceStructureUnit":
        if not isinstance(unit, ObservedBodyUnit):
            raise TypeError("source structure units require ObservedBodyUnit values")
        if unit.source_text:
            raise ValueError(
                "source structure artifact cannot discard observed source text"
            )
        return cls(
            unit_id=unit.unit_id,
            kind=unit.kind,
            label=unit.label,
            chapter_label=unit.chapter_label,
            part_label=unit.part_label,
            source_tag=unit.source_tag,
        )

    def to_observed(self) -> ObservedBodyUnit:
        return ObservedBodyUnit(
            unit_id=self.unit_id,
            kind=self.kind,
            label=self.label,
            chapter_label=self.chapter_label,
            part_label=self.part_label,
            source_tag=self.source_tag,
            source_text="",
        )

    def to_wire(self) -> Mapping[str, object]:
        return {
            "unit_id": self.unit_id,
            "kind": self.kind,
            "label": self.label,
            "chapter_label": self.chapter_label,
            "part_label": self.part_label,
            "source_tag": self.source_tag,
        }

    @classmethod
    def from_wire(cls, value: WireValue) -> "FiSourceStructureUnit":
        if type(value) is not dict:
            raise ValueError("source structure unit must be an object")
        row = cast(dict[str, object], value)
        if set(row) != {
            "unit_id",
            "kind",
            "label",
            "chapter_label",
            "part_label",
            "source_tag",
        }:
            raise ValueError("source structure unit fields do not match schema")
        try:
            return cls(
                unit_id=_required_text("source structure unit_id", row["unit_id"]),
                kind=_required_text("source structure kind", row["kind"]),
                label=_required_text("source structure label", row["label"]),
                chapter_label=_required_text(
                    "source structure chapter_label", row["chapter_label"], allow_empty=True
                ),
                part_label=_required_text(
                    "source structure part_label", row["part_label"], allow_empty=True
                ),
                source_tag=_required_text(
                    "source structure source_tag", row["source_tag"], allow_empty=True
                ),
            )
        except (TypeError, ValueError) as exc:
            raise ValueError("source structure unit contains invalid fields") from exc


def _scopes_from_facts(
    values: Mapping[str, frozenset[tuple[str | None, str | None]]],
) -> tuple[tuple[str, tuple[tuple[str | None, str | None], ...]], ...]:
    rows: list[tuple[str, tuple[tuple[str | None, str | None], ...]]] = []
    for section, scopes in values.items():
        _required_text("source structure section label", section)
        if type(scopes) is not frozenset:
            raise TypeError("source structure scope values must be frozensets")
        parsed: list[tuple[str | None, str | None]] = []
        for scope in scopes:
            if type(scope) is not tuple or len(scope) != 2:
                raise TypeError("source structure scope values must be part/chapter tuples")
            if any(value is not None and type(value) is not str for value in scope):
                raise TypeError("source structure scope labels must be strings or null")
            parsed.append(scope)
        ordered = tuple(sorted(parsed, key=_scope_sort_key))
        rows.append((section, ordered))
    return tuple(sorted(rows, key=lambda row: row[0]))


def _parts_from_facts(
    values: Mapping[str, frozenset[str | None]],
) -> tuple[tuple[str, tuple[str | None, ...]], ...]:
    rows: list[tuple[str, tuple[str | None, ...]]] = []
    for section, parts in values.items():
        _required_text("source structure section label", section)
        if type(parts) is not frozenset:
            raise TypeError("source structure part values must be frozensets")
        if any(value is not None and type(value) is not str for value in parts):
            raise TypeError("source structure part labels must be strings or null")
        rows.append((section, tuple(sorted(parts, key=_part_sort_key))))
    return tuple(sorted(rows, key=lambda row: row[0]))


def _chapters_from_facts(
    values: Mapping[str, frozenset[str]],
) -> tuple[tuple[str, tuple[str, ...]], ...]:
    rows: list[tuple[str, tuple[str, ...]]] = []
    for section, chapters in values.items():
        _required_text("source structure section label", section)
        if type(chapters) is not frozenset:
            raise TypeError("source structure chapter values must be frozensets")
        if any(type(value) is not str or not value for value in chapters):
            raise TypeError("source structure chapter labels must be non-empty strings")
        rows.append((section, tuple(sorted(chapters))))
    return tuple(sorted(rows, key=lambda row: row[0]))


def _chapters_by_part_from_facts(
    values: Mapping[tuple[str, str | None], frozenset[str]],
) -> tuple[tuple[tuple[str, str | None], tuple[str, ...]], ...]:
    rows: list[tuple[tuple[str, str | None], tuple[str, ...]]] = []
    for key, chapters in values.items():
        if type(key) is not tuple or len(key) != 2:
            raise TypeError("source structure chapter-by-part keys must be pairs")
        section, part = key
        _required_text("source structure section label", section)
        if part is not None and (type(part) is not str or not part):
            raise TypeError("source structure part labels must be strings or null")
        if type(chapters) is not frozenset or any(
            type(value) is not str or not value for value in chapters
        ):
            raise TypeError("source structure chapter-by-part values are malformed")
        rows.append(((section, part), tuple(sorted(chapters))))
    return tuple(sorted(rows, key=lambda row: (row[0][0], _part_sort_key(row[0][1]))))


@dataclass(frozen=True, slots=True)
class FiSourceStructureArtifactV0:
    """Canonical detached structure facts for one exact source digest."""

    source_sha256: str
    units: tuple[FiSourceStructureUnit, ...]
    section_scopes: tuple[
        tuple[str, tuple[tuple[str | None, str | None], ...]], ...
    ] = ()
    section_parts: tuple[tuple[str, tuple[str | None, ...]], ...] = ()
    section_chapters: tuple[tuple[str, tuple[str, ...]], ...] = ()
    section_chapters_by_part: tuple[
        tuple[tuple[str, str | None], tuple[str, ...]], ...
    ] = ()
    coverage: str = FI_SOURCE_STRUCTURE_COVERAGE
    schema: str = FI_SOURCE_STRUCTURE_ARTIFACT_SCHEMA

    def __post_init__(self) -> None:
        _required_digest(self.source_sha256)
        if self.schema != FI_SOURCE_STRUCTURE_ARTIFACT_SCHEMA:
            raise ValueError(f"unsupported source structure schema: {self.schema!r}")
        if self.coverage != FI_SOURCE_STRUCTURE_COVERAGE:
            raise ValueError(f"unsupported source structure coverage: {self.coverage!r}")
        if type(self.units) is not tuple or not all(
            isinstance(unit, FiSourceStructureUnit) for unit in self.units
        ):
            raise TypeError("source structure units must be typed tuples")
        unit_ids = tuple(unit.unit_id for unit in self.units)
        if len(set(unit_ids)) != len(unit_ids):
            raise ValueError("source structure unit ids must be unique")
        self._validate_section_scopes()
        self._validate_section_parts()
        self._validate_section_chapters()
        self._validate_section_chapters_by_part()

    def _validate_section_scopes(self) -> None:
        labels = tuple(row[0] for row in self.section_scopes)
        if labels != tuple(sorted(set(labels))):
            raise ValueError("source structure section scopes must be sorted and unique")
        for section, scopes in self.section_scopes:
            _required_text("source structure section label", section)
            if type(scopes) is not tuple:
                raise TypeError("source structure section scopes must be tuples")
            if tuple(sorted(scopes, key=_scope_sort_key)) != scopes:
                raise ValueError("source structure scopes must be sorted")
            if len(set(scopes)) != len(scopes):
                raise ValueError("source structure scopes must be unique")
            for scope in scopes:
                if type(scope) is not tuple or len(scope) != 2:
                    raise TypeError("source structure scope must be a pair")
                if any(value is not None and type(value) is not str for value in scope):
                    raise TypeError("source structure scope labels are malformed")

    def _validate_section_parts(self) -> None:
        labels = tuple(row[0] for row in self.section_parts)
        if labels != tuple(sorted(set(labels))):
            raise ValueError("source structure section parts must be sorted and unique")
        for section, parts in self.section_parts:
            _required_text("source structure section label", section)
            if type(parts) is not tuple or tuple(sorted(parts, key=_part_sort_key)) != parts:
                raise ValueError("source structure parts must be sorted tuples")
            if len(set(parts)) != len(parts):
                raise ValueError("source structure parts must be unique")
            if any(value is not None and type(value) is not str for value in parts):
                raise TypeError("source structure part labels are malformed")

    def _validate_section_chapters(self) -> None:
        labels = tuple(row[0] for row in self.section_chapters)
        if labels != tuple(sorted(set(labels))):
            raise ValueError("source structure section chapters must be sorted and unique")
        for section, chapters in self.section_chapters:
            _required_text("source structure section label", section)
            if type(chapters) is not tuple or tuple(sorted(chapters)) != chapters:
                raise ValueError("source structure chapters must be sorted tuples")
            if len(set(chapters)) != len(chapters):
                raise ValueError("source structure chapters must be unique")
            if any(type(value) is not str or not value for value in chapters):
                raise TypeError("source structure chapter labels are malformed")

    def _validate_section_chapters_by_part(self) -> None:
        keys = tuple(row[0] for row in self.section_chapters_by_part)
        if keys != tuple(
            sorted(set(keys), key=lambda key: (key[0], _part_sort_key(key[1])))
        ):
            raise ValueError(
                "source structure section-chapter keys must be sorted and unique"
            )
        for (section, part), chapters in self.section_chapters_by_part:
            _required_text("source structure section label", section)
            if part is not None and (type(part) is not str or not part):
                raise TypeError("source structure part labels are malformed")
            if type(chapters) is not tuple or tuple(sorted(chapters)) != chapters:
                raise ValueError("source structure chapter-by-part values must be sorted")
            if len(set(chapters)) != len(chapters):
                raise ValueError("source structure chapter-by-part values must be unique")
            if any(type(value) is not str or not value for value in chapters):
                raise TypeError("source structure chapter labels are malformed")

    @classmethod
    def from_inventory(
        cls,
        *,
        source_sha256: str,
        inventory: ObservedBodyInventoryWithWrapperFacts,
    ) -> "FiSourceStructureArtifactV0":
        if not isinstance(inventory, ObservedBodyInventoryWithWrapperFacts):
            raise TypeError("source structure artifact requires typed inventory facts")
        units = tuple(FiSourceStructureUnit.from_observed(unit) for unit in inventory.inventory)
        facts = inventory.wrapper_facts
        if not isinstance(facts, ObservedBodyWrapperFacts):
            raise TypeError("source structure artifact requires typed wrapper facts")
        return cls(
            source_sha256=source_sha256,
            units=units,
            section_scopes=_scopes_from_facts(facts.section_scopes_by_label),
            section_parts=_parts_from_facts(facts.section_parts_by_label),
            section_chapters=_chapters_from_facts(facts.section_chapters_by_label),
            section_chapters_by_part=_chapters_by_part_from_facts(
                facts.section_chapters_by_label_part
            ),
        )

    @classmethod
    def from_inventory_with_text_projection(
        cls,
        *,
        source_sha256: str,
        inventory: ObservedBodyInventoryWithWrapperFacts,
    ) -> "FiSourceStructureArtifactV0":
        """Project a full inventory while naming the deliberate text omission.

        The normal constructor refuses to discard prose.  This adapter is the
        explicit source-layer boundary used when one already-complete body
        walk is shared by text and structure consumers; it copies only the
        typed structural fields and records the narrower coverage in the
        artifact schema.
        """

        if not isinstance(inventory, ObservedBodyInventoryWithWrapperFacts):
            raise TypeError("source structure artifact requires typed inventory facts")
        projected_units = tuple(
            ObservedBodyUnit(
                unit_id=unit.unit_id,
                kind=unit.kind,
                label=unit.label,
                chapter_label=unit.chapter_label,
                part_label=unit.part_label,
                source_tag=unit.source_tag,
                source_text="",
            )
            for unit in inventory.inventory
        )
        return cls.from_inventory(
            source_sha256=source_sha256,
            inventory=ObservedBodyInventoryWithWrapperFacts(
                inventory=projected_units,
                wrapper_facts=inventory.wrapper_facts,
            ),
        )

    def to_inventory_with_wrapper_facts(self) -> ObservedBodyInventoryWithWrapperFacts:
        def scopes() -> dict[str, frozenset[tuple[str | None, str | None]]]:
            return {section: frozenset(values) for section, values in self.section_scopes}

        def parts() -> dict[str, frozenset[str | None]]:
            return {section: frozenset(values) for section, values in self.section_parts}

        def chapters() -> dict[str, frozenset[str]]:
            return {section: frozenset(values) for section, values in self.section_chapters}

        def chapters_by_part() -> dict[tuple[str, str | None], frozenset[str]]:
            return {key: frozenset(values) for key, values in self.section_chapters_by_part}

        return ObservedBodyInventoryWithWrapperFacts(
            inventory=tuple(unit.to_observed() for unit in self.units),
            wrapper_facts=ObservedBodyWrapperFacts(
                section_scopes_by_label=scopes(),
                section_parts_by_label=parts(),
                section_chapters_by_label=chapters(),
                section_chapters_by_label_part=chapters_by_part(),
            ),
        )

    def to_wire(self) -> Mapping[str, object]:
        return {
            "schema": self.schema,
            "coverage": self.coverage,
            "source_sha256": self.source_sha256,
            "units": [unit.to_wire() for unit in self.units],
            "section_scopes": [
                {"section": section, "scopes": [_wire_scope(scope) for scope in scopes]}
                for section, scopes in self.section_scopes
            ],
            "section_parts": [
                {"section": section, "parts": list(parts)}
                for section, parts in self.section_parts
            ],
            "section_chapters": [
                {"section": section, "chapters": list(chapters)}
                for section, chapters in self.section_chapters
            ],
            "section_chapters_by_part": [
                {
                    "section": section,
                    "part": part,
                    "chapters": list(chapters),
                }
                for (section, part), chapters in self.section_chapters_by_part
            ],
        }

    def canonical_bytes(self) -> bytes:
        return _canonical_json(self.to_wire())

    @property
    def digest(self) -> str:
        return hashlib.sha256(self.canonical_bytes()).hexdigest()

    @classmethod
    def from_bytes(cls, raw: bytes) -> "FiSourceStructureArtifactV0":
        if type(raw) is not bytes:
            raise TypeError("FiSourceStructureArtifactV0.from_bytes expects bytes")
        try:
            decoded = json.loads(
                raw.decode("utf-8"),
                object_pairs_hook=_reject_duplicate_keys,
                parse_constant=_reject_nonfinite_constant,
            )
        except (UnicodeDecodeError, json.JSONDecodeError, ValueError) as exc:
            raise ValueError("source structure artifact is not valid canonical JSON") from exc
        if type(decoded) is not dict or set(decoded) != {
            "schema",
            "coverage",
            "source_sha256",
            "units",
            "section_scopes",
            "section_parts",
            "section_chapters",
            "section_chapters_by_part",
        }:
            raise ValueError("source structure artifact fields do not match schema")

        raw_units = decoded["units"]
        if type(raw_units) is not list:
            raise ValueError("source structure artifact units must be a list")
        units = tuple(
            FiSourceStructureUnit.from_wire(cast(WireValue, value))
            for value in raw_units
        )

        def _rows(name: str) -> list[object]:
            value = decoded[name]
            if type(value) is not list:
                raise ValueError(f"source structure artifact {name} must be a list")
            return value

        scope_rows: list[tuple[str, tuple[tuple[str | None, str | None], ...]]] = []
        for value in _rows("section_scopes"):
            if type(value) is not dict or set(value) != {"section", "scopes"}:
                raise ValueError("source structure section scope row is malformed")
            row = cast(dict[str, object], value)
            section = _required_text("source structure section label", row["section"])
            raw_scopes = row["scopes"]
            if type(raw_scopes) is not list:
                raise ValueError("source structure section scopes must be a list")
            scopes = tuple(
                _read_scope(scope, name="source structure") for scope in raw_scopes
            )
            scope_rows.append((section, scopes))

        part_rows: list[tuple[str, tuple[str | None, ...]]] = []
        for value in _rows("section_parts"):
            if type(value) is not dict or set(value) != {"section", "parts"}:
                raise ValueError("source structure section part row is malformed")
            row = cast(dict[str, object], value)
            section = _required_text("source structure section label", row["section"])
            raw_parts = row["parts"]
            if type(raw_parts) is not list or any(
                part is not None and type(part) is not str for part in raw_parts
            ):
                raise ValueError("source structure section parts are malformed")
            part_rows.append((section, tuple(cast(str | None, part) for part in raw_parts)))

        chapter_rows: list[tuple[str, tuple[str, ...]]] = []
        for value in _rows("section_chapters"):
            if type(value) is not dict or set(value) != {"section", "chapters"}:
                raise ValueError("source structure section chapter row is malformed")
            row = cast(dict[str, object], value)
            section = _required_text("source structure section label", row["section"])
            raw_chapters = row["chapters"]
            if type(raw_chapters) is not list or any(
                type(chapter) is not str for chapter in raw_chapters
            ):
                raise ValueError("source structure section chapters are malformed")
            chapter_rows.append((section, tuple(cast(str, chapter) for chapter in raw_chapters)))

        chapter_part_rows: list[tuple[tuple[str, str | None], tuple[str, ...]]] = []
        for value in _rows("section_chapters_by_part"):
            if type(value) is not dict or set(value) != {"section", "part", "chapters"}:
                raise ValueError("source structure section chapter-by-part row is malformed")
            row = cast(dict[str, object], value)
            section = _required_text("source structure section label", row["section"])
            part = row["part"]
            if part is not None and type(part) is not str:
                raise ValueError("source structure section chapter-by-part part is malformed")
            raw_chapters = row["chapters"]
            if type(raw_chapters) is not list or any(
                type(chapter) is not str for chapter in raw_chapters
            ):
                raise ValueError("source structure section chapter-by-part chapters are malformed")
            chapter_part_rows.append(
                ((section, part), tuple(cast(str, chapter) for chapter in raw_chapters))
            )

        try:
            artifact = cls(
                source_sha256=decoded["source_sha256"],
                units=units,
                section_scopes=tuple(scope_rows),
                section_parts=tuple(part_rows),
                section_chapters=tuple(chapter_rows),
                section_chapters_by_part=tuple(chapter_part_rows),
                coverage=decoded["coverage"],
                schema=decoded["schema"],
            )
        except (TypeError, ValueError) as exc:
            raise ValueError("source structure artifact contains invalid fields") from exc
        if artifact.canonical_bytes() != raw:
            raise ValueError("source structure artifact is not canonically encoded")
        return artifact


class FiSourceStructureArtifactCodec:
    """Detached codec adapter for a future StageArtifact runtime."""

    payload_schema = FI_SOURCE_STRUCTURE_ARTIFACT_SCHEMA

    def encode(self, value: FiSourceStructureArtifactV0) -> bytes:
        if not isinstance(value, FiSourceStructureArtifactV0):
            raise TypeError("source structure codec expects FiSourceStructureArtifactV0")
        return value.canonical_bytes()

    def decode(self, raw: bytes) -> FiSourceStructureArtifactV0:
        return FiSourceStructureArtifactV0.from_bytes(raw)

    def validate(self, value: FiSourceStructureArtifactV0) -> None:
        if not isinstance(value, FiSourceStructureArtifactV0):
            raise TypeError("source structure codec decoded a non-artifact value")
        if value.coverage != FI_SOURCE_STRUCTURE_COVERAGE:
            raise ValueError("source structure codec coverage mismatch")


__all__ = [
    "FI_SOURCE_STRUCTURE_ARTIFACT_SCHEMA",
    "FI_SOURCE_STRUCTURE_COVERAGE",
    "FiSourceStructureArtifactCodec",
    "FiSourceStructureArtifactV0",
    "FiSourceStructureUnit",
]
