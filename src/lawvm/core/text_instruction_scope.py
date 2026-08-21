"""Text-source instruction occurrence identity and conservative scope accounting.

This module owns only the shape proven shared by text-bearing source units: a
non-empty half-open Unicode-code-point span inside one canonical ``SourceUnit``.
It deliberately does not pretend that effects rows, XML nodes, metadata events,
or gazette cells use the same coordinate.  Jurisdiction frontends own source
enumeration and produce declared/observed populations; this module snapshots and
reconciles those populations against an exact source witness and bundle.

Evidence only.  A closed result proves account-local source-scope accounting. It
does not prove a candidate population complete, establish a reliance denominator,
grant a permit, authorize mutation, or publish state.
"""

import hashlib
from dataclasses import dataclass, field, replace
from enum import Enum
from typing import ClassVar

from lawvm.substrate.canonical_json import JsonValue
from lawvm.core.frozen_values import FrozenDict, require_frozen_diagnostic_mapping
from lawvm.core.promotion_chain_carriers.hashing import content_address, is_content_hash
from lawvm.core.promotion_chain_carriers.source_set import SourceWitnessRecord
from lawvm.core.promotion_chain_carriers.types import PromotionResidual
from lawvm.core.quirks_disposition import QuirksDisposition
from lawvm.core.source_lane import SourceLaneAttempt, SourceLaneSelectionEvidence
from lawvm.substrate.source import (
    Availability,
    KeeperVersionHints,
    Locator,
    LogicalKind,
    SourceBundleVersion,
    SourceLocatorRef,
    SourceManifestation,
    SourcePolicy,
    SourceRecord,
    SourceRole,
    SourceUnit,
)

_DOMAIN_TEXT_OCCURRENCE = "text_source_instruction_occurrence.v0"
_DOMAIN_DECLARED_POPULATION = "declared_text_instruction_population.v0"
_DOMAIN_OBSERVED_POPULATION = "observed_text_instruction_population.v0"
_DOMAIN_OCCURRENCE_BINDING = "text_instruction_occurrence_source_binding.v0"
_DOMAIN_SCOPE_RESULT = "text_instruction_scope_validation.v0"

_MAX_TEXT_CODEPOINTS = 4_000_000
_MAX_POPULATION = 100_000
_MAX_TEXT_FIELD = 1_024
_MAX_JSON_DEPTH = 64
_MAX_JSON_CONTAINER_ITEMS = 100_000
_MAX_JSON_TRAVERSAL_NODES = 200_000

class TextInstructionScopeError(ValueError):
    """A text-instruction scope carrier is malformed."""


def _text(value: JsonValue, name: str, *, max_len: int = _MAX_TEXT_FIELD) -> str:
    if type(value) is not str or not value or value != value.strip():
        raise TextInstructionScopeError(f"{name} must be exact non-empty stripped text")
    if len(value) > max_len:
        raise TextInstructionScopeError(f"{name} exceeds {max_len} code points")
    return value


def _hash(value: JsonValue, name: str) -> str:
    text = _text(value, name, max_len=80)
    if not is_content_hash(text):
        raise TextInstructionScopeError(f"{name} must be a sha256 content hash")
    return text


def canonical_text_hash(text: str) -> str:
    """Hash exact canonical Unicode text encoded as UTF-8."""

    if type(text) is not str:
        raise TextInstructionScopeError("canonical text must be an exact str")
    return f"sha256:{hashlib.sha256(text.encode('utf-8')).hexdigest()}"


@dataclass(frozen=True, slots=True, match_args=False)
class SourceUnitCharSpan:
    """Non-empty ``[start, end)`` offsets into ``SourceUnit.canonical_text``.

    Offsets count Unicode code points after the SourceUnit's NFC construction
    boundary. They are not byte offsets and never silently substitute for one.
    """

    start: int
    end: int

    def __post_init__(self) -> None:
        if type(self.start) is not int or type(self.end) is not int:
            raise TextInstructionScopeError("char span endpoints must be exact ints")
        if self.start < 0 or self.end <= self.start:
            raise TextInstructionScopeError("char span must satisfy 0 <= start < end")
        if self.end > _MAX_TEXT_CODEPOINTS:
            raise TextInstructionScopeError("char span exceeds the text-scope resource bound")

    def to_canonical_dict(self) -> dict[str, JsonValue]:
        return {"coordinate_kind": "unicode_codepoint_span", "start": self.start, "end": self.end}


@dataclass(frozen=True, slots=True, match_args=False)
class TextSourceInstructionOccurrence:
    """Source-owned identity for one text instruction container occurrence."""

    source_unit_id: str
    span: SourceUnitCharSpan
    occurrence_id: str = field(init=False)

    instruction_unit_kind: ClassVar[str] = "text_instruction_container"

    def __post_init__(self) -> None:
        object.__setattr__(self, "source_unit_id", _hash(self.source_unit_id, "source_unit_id"))
        if type(self.span) is not SourceUnitCharSpan:
            raise TextInstructionScopeError("span must be exactly SourceUnitCharSpan")
        fresh_span = SourceUnitCharSpan(self.span.start, self.span.end)
        object.__setattr__(self, "span", fresh_span)
        object.__setattr__(
            self,
            "occurrence_id",
            content_address(_DOMAIN_TEXT_OCCURRENCE, self._identity_body()),
        )

    def with_fields(self, **changes: object) -> "TextSourceInstructionOccurrence":
        """Named successor: patch init fields; recomputes occurrence_id."""
        allowed = {"source_unit_id", "span"}
        unknown = set(changes) - allowed
        if unknown:
            raise TypeError(
                "TextSourceInstructionOccurrence.with_fields() got unexpected field(s): "
                + ", ".join(sorted(unknown))
            )
        return replace(self, **changes)  # type: ignore[arg-type]

    def _identity_body(self) -> dict[str, JsonValue]:
        return {
            "source_unit_id": self.source_unit_id,
            "instruction_unit_kind": self.instruction_unit_kind,
            "coordinate": self.span.to_canonical_dict(),
        }

    def recompute_id(self) -> str:
        return content_address(_DOMAIN_TEXT_OCCURRENCE, self._identity_body())

    def to_canonical_dict(self) -> dict[str, JsonValue]:
        return {**self._identity_body(), "occurrence_id": self.occurrence_id}


def _fresh_occurrence(value: TextSourceInstructionOccurrence) -> TextSourceInstructionOccurrence:
    if type(value) is not TextSourceInstructionOccurrence:
        raise TextInstructionScopeError("occurrence must be exactly TextSourceInstructionOccurrence")
    fresh = TextSourceInstructionOccurrence(source_unit_id=value.source_unit_id, span=value.span)
    if type(value.occurrence_id) is not str or value.occurrence_id != fresh.occurrence_id:
        raise TextInstructionScopeError("occurrence cached identity is stale")
    return fresh


@dataclass(frozen=True, slots=True, match_args=False)
class DeclaredTextInstructionPopulation:
    """Predeclared expected source coordinates under a named rule."""

    declaration_rule_id: str
    declaration_rule_version: str
    expected_occurrence_count: int
    occurrences: tuple[TextSourceInstructionOccurrence, ...]
    population_root: str = field(init=False)

    def __post_init__(self) -> None:
        object.__setattr__(self, "declaration_rule_id", _text(self.declaration_rule_id, "declaration_rule_id"))
        object.__setattr__(
            self,
            "declaration_rule_version",
            _text(self.declaration_rule_version, "declaration_rule_version"),
        )
        if (
            type(self.expected_occurrence_count) is not int
            or self.expected_occurrence_count < 0
            or self.expected_occurrence_count > _MAX_POPULATION
        ):
            raise TextInstructionScopeError(
                "expected_occurrence_count must be an exact bounded non-negative int"
            )
        fresh = _fresh_population(self.occurrences, "declared occurrences")
        object.__setattr__(self, "occurrences", fresh)
        object.__setattr__(self, "population_root", self.recompute_root())

    def with_fields(self, **changes: object) -> "DeclaredTextInstructionPopulation":
        """Named successor: patch init fields; recomputes population_root."""
        allowed = {
            "declaration_rule_id",
            "declaration_rule_version",
            "expected_occurrence_count",
            "occurrences",
        }
        unknown = set(changes) - allowed
        if unknown:
            raise TypeError(
                "DeclaredTextInstructionPopulation.with_fields() got unexpected field(s): "
                + ", ".join(sorted(unknown))
            )
        return replace(self, **changes)  # type: ignore[arg-type]

    def recompute_root(self) -> str:
        return content_address(
            _DOMAIN_DECLARED_POPULATION,
            {
                "declaration_rule_id": self.declaration_rule_id,
                "declaration_rule_version": self.declaration_rule_version,
                "expected_occurrence_count": self.expected_occurrence_count,
                "occurrence_ids": sorted(item.recompute_id() for item in self.occurrences),
            },
        )


@dataclass(frozen=True, slots=True, match_args=False)
class ObservedTextInstructionPopulation:
    """Coordinates independently reconstructed from the source unit."""

    enumeration_rule_id: str
    enumeration_rule_version: str
    occurrences: tuple[TextSourceInstructionOccurrence, ...]
    population_root: str = field(init=False)

    def __post_init__(self) -> None:
        object.__setattr__(self, "enumeration_rule_id", _text(self.enumeration_rule_id, "enumeration_rule_id"))
        object.__setattr__(
            self,
            "enumeration_rule_version",
            _text(self.enumeration_rule_version, "enumeration_rule_version"),
        )
        fresh = _fresh_population(self.occurrences, "observed occurrences")
        object.__setattr__(self, "occurrences", fresh)
        object.__setattr__(self, "population_root", self.recompute_root())

    def with_fields(self, **changes: object) -> "ObservedTextInstructionPopulation":
        """Named successor: patch init fields; recomputes population_root."""
        allowed = {
            "enumeration_rule_id",
            "enumeration_rule_version",
            "occurrences",
        }
        unknown = set(changes) - allowed
        if unknown:
            raise TypeError(
                "ObservedTextInstructionPopulation.with_fields() got unexpected field(s): "
                + ", ".join(sorted(unknown))
            )
        return replace(self, **changes)  # type: ignore[arg-type]

    def recompute_root(self) -> str:
        return content_address(
            _DOMAIN_OBSERVED_POPULATION,
            {
                "enumeration_rule_id": self.enumeration_rule_id,
                "enumeration_rule_version": self.enumeration_rule_version,
                "occurrence_ids": sorted(item.recompute_id() for item in self.occurrences),
            },
        )


def _fresh_population(value: JsonValue, name: str) -> tuple[TextSourceInstructionOccurrence, ...]:
    if type(value) is not tuple:
        raise TextInstructionScopeError(f"{name} must be exactly tuple")
    if len(value) > _MAX_POPULATION:
        raise TextInstructionScopeError(f"{name} exceeds {_MAX_POPULATION} occurrences")
    return tuple(_fresh_occurrence(item) for item in value)


@dataclass(frozen=True, slots=True, match_args=False)
class TextInstructionOccurrenceSourceBinding:
    """Binds an occurrence to exact source text, witness, bundle, and rules."""

    occurrence: TextSourceInstructionOccurrence
    source_bundle_version_id: str
    source_witness_record_leaf_hash: str
    canonical_text_hash: str
    extraction_rule_id: str
    extraction_rule_version: str
    enumeration_rule_id: str
    enumeration_rule_version: str
    binding_id: str = field(init=False)

    def __post_init__(self) -> None:
        object.__setattr__(self, "occurrence", _fresh_occurrence(self.occurrence))
        object.__setattr__(
            self,
            "source_bundle_version_id",
            _hash(self.source_bundle_version_id, "source_bundle_version_id"),
        )
        object.__setattr__(
            self,
            "source_witness_record_leaf_hash",
            _hash(self.source_witness_record_leaf_hash, "source_witness_record_leaf_hash"),
        )
        object.__setattr__(
            self,
            "canonical_text_hash",
            _hash(self.canonical_text_hash, "canonical_text_hash"),
        )
        object.__setattr__(
            self,
            "extraction_rule_id",
            _text(self.extraction_rule_id, "extraction_rule_id"),
        )
        object.__setattr__(
            self,
            "extraction_rule_version",
            _text(self.extraction_rule_version, "extraction_rule_version"),
        )
        object.__setattr__(
            self,
            "enumeration_rule_id",
            _text(self.enumeration_rule_id, "enumeration_rule_id"),
        )
        object.__setattr__(
            self,
            "enumeration_rule_version",
            _text(self.enumeration_rule_version, "enumeration_rule_version"),
        )
        object.__setattr__(self, "binding_id", self.recompute_id())

    def with_fields(self, **changes: object) -> "TextInstructionOccurrenceSourceBinding":
        """Named successor: patch init fields; recomputes binding_id."""
        allowed = {
            "occurrence",
            "source_bundle_version_id",
            "source_witness_record_leaf_hash",
            "canonical_text_hash",
            "extraction_rule_id",
            "extraction_rule_version",
            "enumeration_rule_id",
            "enumeration_rule_version",
        }
        unknown = set(changes) - allowed
        if unknown:
            raise TypeError(
                "TextInstructionOccurrenceSourceBinding.with_fields() got unexpected field(s): "
                + ", ".join(sorted(unknown))
            )
        return replace(self, **changes)  # type: ignore[arg-type]

    def _identity_body(self) -> dict[str, JsonValue]:
        return {
            "occurrence_id": self.occurrence.recompute_id(),
            "source_bundle_version_id": self.source_bundle_version_id,
            "source_witness_record_leaf_hash": self.source_witness_record_leaf_hash,
            "canonical_text_hash": self.canonical_text_hash,
            "extraction_rule_id": self.extraction_rule_id,
            "extraction_rule_version": self.extraction_rule_version,
            "enumeration_rule_id": self.enumeration_rule_id,
            "enumeration_rule_version": self.enumeration_rule_version,
        }

    def recompute_id(self) -> str:
        return content_address(_DOMAIN_OCCURRENCE_BINDING, self._identity_body())


def _fresh_binding(value: TextInstructionOccurrenceSourceBinding) -> TextInstructionOccurrenceSourceBinding:
    if type(value) is not TextInstructionOccurrenceSourceBinding:
        raise TextInstructionScopeError(
            "binding must be exactly TextInstructionOccurrenceSourceBinding"
        )
    fresh = TextInstructionOccurrenceSourceBinding(
        occurrence=value.occurrence,
        source_bundle_version_id=value.source_bundle_version_id,
        source_witness_record_leaf_hash=value.source_witness_record_leaf_hash,
        canonical_text_hash=value.canonical_text_hash,
        extraction_rule_id=value.extraction_rule_id,
        extraction_rule_version=value.extraction_rule_version,
        enumeration_rule_id=value.enumeration_rule_id,
        enumeration_rule_version=value.enumeration_rule_version,
    )
    if type(value.binding_id) is not str or value.binding_id != fresh.binding_id:
        raise TextInstructionScopeError("binding cached identity is stale")
    return fresh


@dataclass(frozen=True, slots=True, match_args=False)
class TextInstructionScopeIssue:
    """One closed, bounded reason the scope is not account-closed."""

    code: str
    subject_id: str
    detail: str

    def __post_init__(self) -> None:
        object.__setattr__(self, "code", _text(self.code, "issue.code", max_len=128))
        object.__setattr__(self, "subject_id", _text(self.subject_id, "issue.subject_id"))
        object.__setattr__(self, "detail", _text(self.detail, "issue.detail", max_len=512))


@dataclass(frozen=True, slots=True, match_args=False)
class TextInstructionScopeValidation:
    """Owned result of fresh source/bundle/population reconciliation."""

    declared_population_root: str
    observed_population_root: str
    source_bundle_version_id: str
    source_witness_record_leaf_hash: str
    occurrence_binding_ids: tuple[str, ...]
    accounted_occurrence_ids: tuple[str, ...]
    shortfall_occurrence_ids: tuple[str, ...]
    surplus_occurrence_ids: tuple[str, ...]
    issues: tuple[TextInstructionScopeIssue, ...]
    validation_id: str = field(init=False)

    authorizes_mutation: ClassVar[bool] = False
    grants_execution_permit: ClassVar[bool] = False
    effect_execution_authorization: ClassVar[bool] = False
    proves_candidate_population_complete: ClassVar[bool] = False
    reliance_denominator_eligible: ClassVar[bool] = False

    def __post_init__(self) -> None:
        object.__setattr__(
            self,
            "declared_population_root",
            _hash(self.declared_population_root, "declared_population_root"),
        )
        object.__setattr__(
            self,
            "observed_population_root",
            _hash(self.observed_population_root, "observed_population_root"),
        )
        object.__setattr__(
            self,
            "source_bundle_version_id",
            _hash(self.source_bundle_version_id, "source_bundle_version_id"),
        )
        object.__setattr__(
            self,
            "source_witness_record_leaf_hash",
            _hash(self.source_witness_record_leaf_hash, "source_witness_record_leaf_hash"),
        )
        values = self.occurrence_binding_ids
        if type(values) is not tuple or any(type(item) is not str for item in values):
            raise TextInstructionScopeError("occurrence_binding_ids must be an exact tuple of strings")
        object.__setattr__(self, 'occurrence_binding_ids', tuple(sorted(values)))
        values = self.accounted_occurrence_ids
        if type(values) is not tuple or any(type(item) is not str for item in values):
            raise TextInstructionScopeError("accounted_occurrence_ids must be an exact tuple of strings")
        object.__setattr__(self, 'accounted_occurrence_ids', tuple(sorted(values)))
        values = self.shortfall_occurrence_ids
        if type(values) is not tuple or any(type(item) is not str for item in values):
            raise TextInstructionScopeError("shortfall_occurrence_ids must be an exact tuple of strings")
        object.__setattr__(self, 'shortfall_occurrence_ids', tuple(sorted(values)))
        values = self.surplus_occurrence_ids
        if type(values) is not tuple or any(type(item) is not str for item in values):
            raise TextInstructionScopeError("surplus_occurrence_ids must be an exact tuple of strings")
        object.__setattr__(self, 'surplus_occurrence_ids', tuple(sorted(values)))
        if type(self.issues) is not tuple or any(type(item) is not TextInstructionScopeIssue for item in self.issues):
            raise TextInstructionScopeError("issues must be an exact tuple of TextInstructionScopeIssue")
        fresh_issues = tuple(
            TextInstructionScopeIssue(code=item.code, subject_id=item.subject_id, detail=item.detail)
            for item in self.issues
        )
        object.__setattr__(self, "issues", fresh_issues)
        object.__setattr__(self, "validation_id", self.recompute_id())

    def with_fields(self, **changes: object) -> "TextInstructionScopeValidation":
        """Named successor: patch init fields; recomputes validation_id."""
        allowed = {
            "declared_population_root",
            "observed_population_root",
            "source_bundle_version_id",
            "source_witness_record_leaf_hash",
            "occurrence_binding_ids",
            "accounted_occurrence_ids",
            "shortfall_occurrence_ids",
            "surplus_occurrence_ids",
            "issues",
        }
        unknown = set(changes) - allowed
        if unknown:
            raise TypeError(
                "TextInstructionScopeValidation.with_fields() got unexpected field(s): "
                + ", ".join(sorted(unknown))
            )
        return replace(self, **changes)  # type: ignore[arg-type]

    @property
    def supplied_populations_reconciled(self) -> bool:
        """Whether the two supplied populations reconcile without residuals.

        This deliberately says nothing about source-root population completeness;
        a D2 consumer must prove that the declaration and observation producers
        were exhaustive and independent.
        """

        return not self.issues and not self.shortfall_occurrence_ids and not self.surplus_occurrence_ids

    def _identity_body(self) -> dict[str, JsonValue]:
        return {
            "authority_plane": "evidence",
            "authorizes_mutation": False,
            "proves_candidate_population_complete": False,
            "reliance_denominator_eligible": False,
            "declared_population_root": self.declared_population_root,
            "observed_population_root": self.observed_population_root,
            "source_bundle_version_id": self.source_bundle_version_id,
            "source_witness_record_leaf_hash": self.source_witness_record_leaf_hash,
            "occurrence_binding_ids": list(self.occurrence_binding_ids),
            "accounted_occurrence_ids": list(self.accounted_occurrence_ids),
            "shortfall_occurrence_ids": list(self.shortfall_occurrence_ids),
            "surplus_occurrence_ids": list(self.surplus_occurrence_ids),
            "issues": [
                {"code": item.code, "subject_id": item.subject_id, "detail": item.detail}
                for item in self.issues
            ],
        }

    def recompute_id(self) -> str:
        return content_address(_DOMAIN_SCOPE_RESULT, self._identity_body())


def _exact_string(value: JsonValue, name: str, *, allow_empty: bool = False) -> str:
    if type(value) is not str or (not allow_empty and not value):
        raise TextInstructionScopeError(
            f"{name} must be an exact{'' if allow_empty else ' non-empty'} str"
        )
    return value


def _optional_string(value: JsonValue, name: str) -> str | None:
    if value is None:
        return None
    return _exact_string(value, name, allow_empty=True)


def _enum_or_string(value: JsonValue, enum_type: type[Enum], name: str) -> str:
    if type(value) is str:
        return value
    if type(value) is enum_type:
        member_value = value.value
        if type(member_value) is not str:
            raise TextInstructionScopeError(f"{name} enum value must be an exact str")
        return member_value
    raise TextInstructionScopeError(f"{name} must be an exact str or registered {enum_type.__name__}")


@dataclass(slots=True, match_args=False)
class _JsonTraversalBudget:
    remaining_nodes: int = _MAX_JSON_TRAVERSAL_NODES
    seen_container_ids: set[int] = field(default_factory=set)

    def consume_node(self, name: str) -> None:
        self.remaining_nodes -= 1
        if self.remaining_nodes < 0:
            raise TextInstructionScopeError(
                f"{name} exceeds the aggregate JSON traversal bound"
            )

    def _enter_container(self, value: JsonValue, name: str) -> None:
        container_id = id(value)
        if container_id in self.seen_container_ids:
            raise TextInstructionScopeError(
                f"{name} repeats a JSON container identity"
            )
        self.seen_container_ids.add(container_id)


def _fresh_json_value(
    value: JsonValue,
    name: str,
    *,
    _active_container_ids: frozenset[int] = frozenset(),
    _depth: int = 0,
    _budget: _JsonTraversalBudget | None = None,
) -> JsonValue:
    budget = _budget or _JsonTraversalBudget()
    budget.consume_node(name)
    if _depth > _MAX_JSON_DEPTH:
        raise TextInstructionScopeError(f"{name} exceeds the JSON nesting bound")
    value_type = type(value)
    if value is None:
        return None
    if value_type is str:
        return value
    if value_type is bool:
        return value
    if value_type is int:
        return value
    if value_type is list or value_type is tuple:
        sequence = value
        if len(sequence) > _MAX_JSON_CONTAINER_ITEMS:
            raise TextInstructionScopeError(f"{name} exceeds the JSON container bound")
        container_id = id(value)
        if container_id in _active_container_ids:
            raise TextInstructionScopeError(f"{name} contains a recursive JSON container")
        budget._enter_container(value, name)
        active = _active_container_ids | {container_id}
        return [
            _fresh_json_value(
                item,
                f"{name}[]",
                _active_container_ids=active,
                _depth=_depth + 1,
                _budget=budget,
            )
            for item in sequence
        ]
    if value_type is dict or value_type is FrozenDict:
        mapping = value
        if len(mapping) > _MAX_JSON_CONTAINER_ITEMS:
            raise TextInstructionScopeError(f"{name} exceeds the JSON container bound")
        container_id = id(value)
        if container_id in _active_container_ids:
            raise TextInstructionScopeError(f"{name} contains a recursive JSON container")
        budget._enter_container(value, name)
        active = _active_container_ids | {container_id}
        out: dict[str, JsonValue] = {}
        for key, item in mapping.items():
            if type(key) is not str:
                raise TextInstructionScopeError(f"{name} keys must be exact strings")
            out[key] = _fresh_json_value(
                item,
                f"{name}.{key}",
                _active_container_ids=active,
                _depth=_depth + 1,
                _budget=budget,
            )
        return out
    raise TextInstructionScopeError(f"{name} must contain only exact JSON values")


def _fresh_source_record(value: SourceRecord) -> SourceRecord:
    if type(value) is not SourceRecord:
        raise TextInstructionScopeError("source_witness_record.source_record must be exactly SourceRecord")
    return SourceRecord(
        jurisdiction=_exact_string(value.jurisdiction, "source_record.jurisdiction"),
        keeper=_exact_string(value.keeper, "source_record.keeper"),
        logical_kind=_enum_or_string(value.logical_kind, LogicalKind, "source_record.logical_kind"),
        logical_key=_exact_string(value.logical_key, "source_record.logical_key"),
        work_id_hint=_optional_string(value.work_id_hint, "source_record.work_id_hint"),
        schema=_exact_string(value.schema, "source_record.schema"),
    )


def _fresh_locator(value: Locator) -> Locator:
    if type(value) is not Locator:
        raise TextInstructionScopeError("manifestation.locator must be exactly Locator")
    byte_count = value.byte_count
    if byte_count is not None and (type(byte_count) is not int or byte_count < 0):
        raise TextInstructionScopeError("manifestation.locator.byte_count must be a non-negative exact int or None")
    return Locator(
        scheme=_exact_string(value.scheme, "manifestation.locator.scheme"),
        value=_exact_string(value.value, "manifestation.locator.value"),
        byte_count=byte_count,
    )


def _fresh_keeper_hints(value: KeeperVersionHints | None) -> KeeperVersionHints | None:
    if value is None:
        return None
    if type(value) is not KeeperVersionHints:
        raise TextInstructionScopeError("manifestation.keeper_version_hints must be exactly KeeperVersionHints or None")
    return KeeperVersionHints(
        etag=_optional_string(value.etag, "keeper_version_hints.etag"),
        last_modified=_optional_string(value.last_modified, "keeper_version_hints.last_modified"),
        keeper_version_label=_optional_string(
            value.keeper_version_label, "keeper_version_hints.keeper_version_label"
        ),
        consolidation_date=_optional_string(
            value.consolidation_date, "keeper_version_hints.consolidation_date"
        ),
    )


def _fresh_manifestation(value: SourceManifestation) -> SourceManifestation:
    if type(value) is not SourceManifestation:
        raise TextInstructionScopeError(
            "source_witness_record.manifestation must be exactly SourceManifestation"
        )
    return SourceManifestation(
        source_record_id=_exact_string(value.source_record_id, "manifestation.source_record_id"),
        raw_witness_hash=_hash(value.raw_witness_hash, "manifestation.raw_witness_hash"),
        media_type=_exact_string(value.media_type, "manifestation.media_type"),
        fetched_at=_exact_string(value.fetched_at, "manifestation.fetched_at"),
        locator=_fresh_locator(value.locator),
        availability=_enum_or_string(value.availability, Availability, "manifestation.availability"),
        keeper_version_hints=_fresh_keeper_hints(value.keeper_version_hints),
        supersedes_manifestation_id=_optional_string(
            value.supersedes_manifestation_id, "manifestation.supersedes_manifestation_id"
        ),
        schema=_exact_string(value.schema, "manifestation.schema"),
    )


def _fresh_source_locator(value: SourceLocatorRef) -> SourceLocatorRef:
    if type(value) is not SourceLocatorRef:
        raise TextInstructionScopeError("source_unit.source_locator must be exactly SourceLocatorRef")
    span = value.byte_span
    if span is not None:
        if (
            type(span) is not tuple
            or len(span) != 2
            or any(type(item) is not int for item in span)
            or span[0] < 0
            or span[1] < span[0]
        ):
            raise TextInstructionScopeError("source_unit.source_locator.byte_span is malformed")
        span = (span[0], span[1])
    return SourceLocatorRef(
        jurisdiction=_exact_string(value.jurisdiction, "source_locator.jurisdiction"),
        artifact_kind=_exact_string(value.artifact_kind, "source_locator.artifact_kind"),
        source_id=_exact_string(value.source_id, "source_locator.source_id"),
        quote_hash=_hash(value.quote_hash, "source_locator.quote_hash"),
        normalization_policy=_exact_string(
            value.normalization_policy, "source_locator.normalization_policy"
        ),
        byte_span=span,
    )


def _fresh_source_unit(value: SourceUnit) -> SourceUnit:
    if type(value) is not SourceUnit:
        raise TextInstructionScopeError("source_unit must be exactly SourceUnit")
    metadata: dict[str, JsonValue] | None
    if value.semantic_metadata is None:
        metadata = None
    elif type(value.semantic_metadata) is dict or type(value.semantic_metadata) is FrozenDict:
        metadata_value = _fresh_json_value(value.semantic_metadata, "source_unit.semantic_metadata")
        if type(metadata_value) is not dict:
            raise TextInstructionScopeError("source_unit.semantic_metadata must be a JSON object")
        metadata = metadata_value
    else:
        raise TextInstructionScopeError("source_unit.semantic_metadata must be an exact mapping or None")
    if type(value.normalization_facts) is not tuple or any(
        type(item) is not str for item in value.normalization_facts
    ):
        raise TextInstructionScopeError("source_unit.normalization_facts must be an exact tuple of strings")
    return SourceUnit(
        manifestation_id=_exact_string(value.manifestation_id, "source_unit.manifestation_id"),
        source_record_id=_exact_string(value.source_record_id, "source_unit.source_record_id"),
        work_id=_exact_string(value.work_id, "source_unit.work_id"),
        source_role=_enum_or_string(value.source_role, SourceRole, "source_unit.source_role"),
        extraction_profile=_exact_string(value.extraction_profile, "source_unit.extraction_profile"),
        canonical_text=_exact_string(value.canonical_text, "source_unit.canonical_text", allow_empty=True),
        source_locator=_fresh_source_locator(value.source_locator),
        text_profile=_exact_string(value.text_profile, "source_unit.text_profile"),
        semantic_metadata=metadata,
        normalization_facts=tuple(value.normalization_facts),
        schema=_exact_string(value.schema, "source_unit.schema"),
    )


def _fresh_bundle(value: SourceBundleVersion) -> SourceBundleVersion:
    if type(value) is not SourceBundleVersion:
        raise TextInstructionScopeError("source_bundle_version must be exactly SourceBundleVersion")
    for field_name, values in (
        ("manifestation_ids", value.manifestation_ids),
        ("source_unit_ids", value.source_unit_ids),
        ("correction_event_ids", value.correction_event_ids),
    ):
        if type(values) is not tuple or any(type(item) is not str for item in values):
            raise TextInstructionScopeError(f"source_bundle_version.{field_name} must be an exact tuple of strings")
    return SourceBundleVersion(
        corpus_version=_exact_string(value.corpus_version, "source_bundle_version.corpus_version"),
        built_under_source_policy=_enum_or_string(
            value.built_under_source_policy, SourcePolicy, "source_bundle_version.built_under_source_policy"
        ),
        checkable_under_source_policy=_enum_or_string(
            value.checkable_under_source_policy,
            SourcePolicy,
            "source_bundle_version.checkable_under_source_policy",
        ),
        manifestation_ids=tuple(value.manifestation_ids),
        source_unit_ids=tuple(value.source_unit_ids),
        correction_event_ids=tuple(value.correction_event_ids),
        supersedes_source_bundle_version_id=_optional_string(
            value.supersedes_source_bundle_version_id,
            "source_bundle_version.supersedes_source_bundle_version_id",
        ),
        schema=_exact_string(value.schema, "source_bundle_version.schema"),
    )


def _fresh_lane_attempt(value: SourceLaneAttempt) -> SourceLaneAttempt:
    if type(value) is not SourceLaneAttempt:
        raise TextInstructionScopeError("lane_selection.attempts must contain exact SourceLaneAttempt records")
    if type(value.detail) is not FrozenDict:
        raise TextInstructionScopeError("lane attempt detail must be exactly FrozenDict")
    detail = _fresh_json_value(value.detail, "lane_attempt.detail")
    if type(detail) is not dict:
        raise TextInstructionScopeError("lane attempt detail must be a JSON object")
    frozen_detail = require_frozen_diagnostic_mapping(
        detail,
        path="lane_attempt.detail",
    )
    return SourceLaneAttempt(
        lane=_exact_string(value.lane, "lane_attempt.lane"),
        locator=_exact_string(value.locator, "lane_attempt.locator", allow_empty=True),
        lane_attempt_status=_exact_string(value.lane_attempt_status, "lane_attempt.lane_attempt_status"),
        detail=frozen_detail,
    )


def _fresh_lane_selection(value: SourceLaneSelectionEvidence) -> SourceLaneSelectionEvidence:
    if type(value) is not SourceLaneSelectionEvidence:
        raise TextInstructionScopeError(
            "source_witness_record.lane_selection must be exactly SourceLaneSelectionEvidence"
        )
    if type(value.attempts) is not tuple:
        raise TextInstructionScopeError("lane_selection.attempts must be an exact tuple")
    if type(value.detail) is not FrozenDict:
        raise TextInstructionScopeError("lane selection detail must be exactly FrozenDict")
    detail = _fresh_json_value(value.detail, "lane_selection.detail")
    if type(detail) is not dict:
        raise TextInstructionScopeError("lane selection detail must be a JSON object")
    frozen_detail = require_frozen_diagnostic_mapping(
        detail,
        path="lane_selection.detail",
    )
    if type(value.blocking) is not bool:
        raise TextInstructionScopeError("lane_selection.blocking must be exactly bool")
    if type(value.quirks_disposition) is not QuirksDisposition:
        raise TextInstructionScopeError("lane_selection.quirks_disposition must be registered")
    return SourceLaneSelectionEvidence(
        rule_id=_exact_string(value.rule_id, "lane_selection.rule_id"),
        phase=_exact_string(value.phase, "lane_selection.phase"),
        reason=_exact_string(value.reason, "lane_selection.reason"),
        selected_lane=_exact_string(value.selected_lane, "lane_selection.selected_lane"),
        selected_locator=_exact_string(
            value.selected_locator, "lane_selection.selected_locator", allow_empty=True
        ),
        attempts=tuple(_fresh_lane_attempt(item) for item in value.attempts),
        blocking=value.blocking,
        strict_disposition=_exact_string(
            value.strict_disposition, "lane_selection.strict_disposition"
        ),
        quirks_disposition=value.quirks_disposition,
        detail=frozen_detail,
    )


@dataclass(frozen=True, slots=True, match_args=False)
class _PromotionResidualSignature:
    code: str
    blocking: bool
    open: bool
    subject_id: str
    detail_hash: str
    residual_id: str


def _residual_signature(value: PromotionResidual) -> _PromotionResidualSignature:
    if type(value) is not PromotionResidual:
        raise TextInstructionScopeError("source witness residual must be exactly PromotionResidual")
    for field_name, field_value in (
        ("code", value.code),
        ("subject_id", value.subject_id),
        ("detail_hash", value.detail_hash),
        ("residual_id", value.residual_id),
    ):
        if type(field_value) is not str:
            raise TextInstructionScopeError(f"source witness residual {field_name} must be exactly str")
    if type(value.blocking) is not bool or type(value.open) is not bool:
        raise TextInstructionScopeError("source witness residual flags must be exactly bool")
    return _PromotionResidualSignature(
        code=value.code,
        blocking=value.blocking,
        open=value.open,
        subject_id=value.subject_id,
        detail_hash=value.detail_hash,
        residual_id=value.residual_id,
    )


def _fresh_source_witness_record(value: SourceWitnessRecord) -> SourceWitnessRecord:
    if type(value) is not SourceWitnessRecord:
        raise TextInstructionScopeError("source_witness_record must be exactly SourceWitnessRecord")
    if type(value.residuals) is not tuple:
        raise TextInstructionScopeError("source witness residuals must be an exact tuple")
    supplied_residuals = tuple(_residual_signature(item) for item in value.residuals)
    fresh = SourceWitnessRecord(
        source_record=_fresh_source_record(value.source_record),
        source_unit=_fresh_source_unit(value.source_unit),
        manifestation=_fresh_manifestation(value.manifestation),
        lane_selection=_fresh_lane_selection(value.lane_selection),
    )
    fresh_residuals = tuple(_residual_signature(item) for item in fresh.residuals)
    if supplied_residuals != fresh_residuals:
        raise TextInstructionScopeError("source witness cached residuals are stale")
    if type(value.record_leaf_hash) is not str or value.record_leaf_hash != fresh.record_leaf_hash:
        raise TextInstructionScopeError("source witness cached leaf identity is stale")
    return fresh


def validate_text_instruction_scope(
    *,
    source_unit: SourceUnit,
    source_bundle_version: SourceBundleVersion,
    source_witness_record: SourceWitnessRecord,
    declared: DeclaredTextInstructionPopulation,
    observed: ObservedTextInstructionPopulation,
    bindings: tuple[TextInstructionOccurrenceSourceBinding, ...],
) -> TextInstructionScopeValidation:
    """Freshly reconcile one text source unit's declared and observed scope.

    Malformed carrier graphs raise :class:`TextInstructionScopeError`; semantic
    disagreement is conserved as typed issues in the returned inert result.
    """

    unit = _fresh_source_unit(source_unit)
    bundle = _fresh_bundle(source_bundle_version)
    witness = _fresh_source_witness_record(source_witness_record)
    if type(declared) is not DeclaredTextInstructionPopulation:
        raise TextInstructionScopeError("declared must be exactly DeclaredTextInstructionPopulation")
    if type(observed) is not ObservedTextInstructionPopulation:
        raise TextInstructionScopeError("observed must be exactly ObservedTextInstructionPopulation")
    if type(declared.population_root) is not str or declared.population_root != declared.recompute_root():
        raise TextInstructionScopeError("declared population cached root is stale")
    if type(observed.population_root) is not str or observed.population_root != observed.recompute_root():
        raise TextInstructionScopeError("observed population cached root is stale")
    fresh_declared = DeclaredTextInstructionPopulation(
        declaration_rule_id=declared.declaration_rule_id,
        declaration_rule_version=declared.declaration_rule_version,
        expected_occurrence_count=declared.expected_occurrence_count,
        occurrences=declared.occurrences,
    )
    fresh_observed = ObservedTextInstructionPopulation(
        enumeration_rule_id=observed.enumeration_rule_id,
        enumeration_rule_version=observed.enumeration_rule_version,
        occurrences=observed.occurrences,
    )
    if type(bindings) is not tuple or len(bindings) > _MAX_POPULATION:
        raise TextInstructionScopeError("bindings must be a bounded exact tuple")
    fresh_bindings = tuple(_fresh_binding(item) for item in bindings)

    issues: list[TextInstructionScopeIssue] = []

    def issue(code: str, subject_id: str, detail: str) -> None:
        issues.append(TextInstructionScopeIssue(code=code, subject_id=subject_id, detail=detail))

    unit_id = unit.source_unit_id
    bundle_id = bundle.source_bundle_version_id
    witness_leaf = witness.recompute_leaf_hash()
    if witness.source_unit.source_unit_id != unit_id:
        issue("source_witness_unit_mismatch", unit_id, "witness record binds a different source unit")
    if witness.source_unit.to_canonical_dict() != unit.to_canonical_dict():
        issue(
            "source_witness_unit_projection_mismatch",
            unit_id,
            "witness source-unit projection differs from the independently supplied unit",
        )
    if witness.recompute_residuals():
        issue("source_witness_record_blocked", unit_id, "source witness carries one or more live residuals")
    if unit_id not in bundle.source_unit_ids:
        issue("source_unit_missing_from_bundle", unit_id, "source bundle does not contain the source unit")
    if unit.manifestation_id not in bundle.manifestation_ids:
        issue("source_manifestation_missing_from_bundle", unit_id, "source bundle does not contain the source manifestation")
    text_hash = canonical_text_hash(unit.canonical_text)
    if unit.source_locator.quote_hash != text_hash:
        issue(
            "source_unit_quote_hash_mismatch",
            unit_id,
            "source locator quote hash differs from exact canonical source text",
        )
    if len(unit.canonical_text) > _MAX_TEXT_CODEPOINTS:
        issue("source_unit_text_over_bound", unit_id, "canonical source text exceeds the scope resource bound")

    declared_ids = [item.recompute_id() for item in fresh_declared.occurrences]
    observed_ids = [item.recompute_id() for item in fresh_observed.occurrences]
    if len(declared_ids) != fresh_declared.expected_occurrence_count:
        issue(
            "declared_population_cardinality_mismatch",
            unit_id,
            "declared occurrence rows do not satisfy the independently committed expected cardinality",
        )
    if len(set(declared_ids)) != len(declared_ids):
        issue("declared_occurrence_duplicate", unit_id, "declared population repeats an occurrence identity")
    if len(set(observed_ids)) != len(observed_ids):
        issue("observed_occurrence_duplicate", unit_id, "observed population repeats an occurrence identity")

    for item in (*fresh_declared.occurrences, *fresh_observed.occurrences):
        if item.source_unit_id != unit_id:
            issue("occurrence_source_unit_mismatch", item.occurrence_id, "occurrence binds a different source unit")
        if item.span.end > len(unit.canonical_text):
            issue("occurrence_span_out_of_bounds", item.occurrence_id, "occurrence span exceeds canonical source text")

    declared_set = set(declared_ids)
    observed_set = set(observed_ids)
    shortfall = tuple(sorted(declared_set - observed_set))
    surplus = tuple(sorted(observed_set - declared_set))
    for occurrence_id in shortfall:
        issue("source_occurrence_shortfall", occurrence_id, "declared occurrence was not independently observed")
    for occurrence_id in surplus:
        issue("source_occurrence_surplus", occurrence_id, "observed occurrence was not predeclared")

    binding_by_occurrence: dict[str, list[TextInstructionOccurrenceSourceBinding]] = {}
    for binding in fresh_bindings:
        occurrence_id = binding.occurrence.recompute_id()
        binding_by_occurrence.setdefault(occurrence_id, []).append(binding)
        if binding.source_bundle_version_id != bundle_id:
            issue("occurrence_binding_bundle_mismatch", occurrence_id, "binding names a different source bundle")
        if binding.source_witness_record_leaf_hash != witness_leaf:
            issue("occurrence_binding_witness_mismatch", occurrence_id, "binding names a different source witness")
        if binding.canonical_text_hash != text_hash:
            issue("occurrence_binding_text_mismatch", occurrence_id, "binding quote hash differs from canonical source text")
        if unit.extraction_profile != f"{binding.extraction_rule_id}:{binding.extraction_rule_version}":
            issue(
                "occurrence_binding_extraction_rule_mismatch",
                occurrence_id,
                "binding extraction rule differs from the source-unit extraction profile",
            )
        if binding.enumeration_rule_id != fresh_observed.enumeration_rule_id or binding.enumeration_rule_version != fresh_observed.enumeration_rule_version:
            issue("occurrence_binding_enumerator_mismatch", occurrence_id, "binding names a different enumeration rule")
    for occurrence_id in observed_set:
        count = len(
            binding_by_occurrence[occurrence_id]
            if occurrence_id in binding_by_occurrence
            else ()
        )
        if count != 1:
            issue("occurrence_binding_cardinality", occurrence_id, f"observed occurrence has {count} source bindings; expected exactly one")
    for occurrence_id in set(binding_by_occurrence) - observed_set:
        issue("occurrence_binding_surplus", occurrence_id, "binding has no observed occurrence")

    accounted = tuple(sorted(declared_set & observed_set))
    return TextInstructionScopeValidation(
        declared_population_root=fresh_declared.recompute_root(),
        observed_population_root=fresh_observed.recompute_root(),
        source_bundle_version_id=bundle_id,
        source_witness_record_leaf_hash=witness_leaf,
        occurrence_binding_ids=tuple(item.recompute_id() for item in fresh_bindings),
        accounted_occurrence_ids=accounted,
        shortfall_occurrence_ids=shortfall,
        surplus_occurrence_ids=surplus,
        issues=tuple(sorted(issues, key=lambda item: (item.code, item.subject_id, item.detail))),
    )


__all__ = [
    "DeclaredTextInstructionPopulation",
    "ObservedTextInstructionPopulation",
    "SourceUnitCharSpan",
    "TextInstructionOccurrenceSourceBinding",
    "TextInstructionScopeError",
    "TextInstructionScopeIssue",
    "TextInstructionScopeValidation",
    "TextSourceInstructionOccurrence",
    "canonical_text_hash",
    "validate_text_instruction_scope",
]
