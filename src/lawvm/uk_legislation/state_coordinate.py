"""Typed UK legal-state coordinates and comparison commensurability.

The UK replay pipeline has several typed owners for dates, territorial extent,
application, savings, and cessation.  This module is the small join waist: it
records the requested legal state and makes comparison refuse to proceed when a
dimension is unknown, conflicting, source-missing, or manual.  It is an
evidence/query carrier only; it never selects a date or authorizes an effect.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass, field
from enum import StrEnum
import hashlib
import json

from lawvm.uk_legislation.effects import UKEffectRecord
from lawvm.uk_legislation.temporal_extent_totality_probe import (
    ExtentStatus,
    TemporalStatus,
    UKTemporalExtentDisposition,
)


UK_STATE_COORDINATE_RULE_ID = "uk_state_coordinate.typed_commensurability_v1"


class UKCoordinateDimensionName(StrEnum):
    LEGAL_AS_OF = "legal_as_of"
    EXTENT = "extent"
    APPLICATION = "application"
    PURPOSE = "purpose"
    SAVINGS = "savings"
    EXPIRY = "expiry"
    PROSPECTIVE = "prospective"
    SOURCE_CUTOFF = "source_cutoff"


class UKCoordinateDimensionStatus(StrEnum):
    RESOLVED = "resolved"
    NOT_APPLICABLE = "not_applicable"
    UNKNOWN = "unknown"
    CONFLICT = "conflict"
    SOURCE_MISSING = "source_missing"
    MANUAL_FRONTIER = "manual_frontier"


class UKKeeperManifestationKind(StrEnum):
    ORIGINAL = "original"
    LATEST_REVISED = "latest_revised"
    POINT_IN_TIME = "point_in_time"


class UKEffectCheckpointKind(StrEnum):
    APPLIED_ONLY = "applied_only"
    APPLIED_AND_REQUIRED = "applied_and_required"
    EXPLICIT_SOURCE_CHECKPOINT = "explicit_source_checkpoint"


class UKCheckpointCommensurabilityStatus(StrEnum):
    EXACT = "exact"
    NON_COMMENSURATE = "non_commensurate"
    UNKNOWN = "unknown"


@dataclass(frozen=True, slots=True)
class UKCoordinateDimension:
    """One closed terminal for one coordinate dimension."""

    name: UKCoordinateDimensionName
    status: UKCoordinateDimensionStatus
    value: str = ""
    evidence_refs: tuple[str, ...] = ()
    reason: str = ""

    def __post_init__(self) -> None:
        if type(self.name) is not UKCoordinateDimensionName:
            raise TypeError("coordinate dimension name must be UKCoordinateDimensionName")
        if type(self.status) is not UKCoordinateDimensionStatus:
            raise TypeError("coordinate dimension status must be UKCoordinateDimensionStatus")
        if type(self.value) is not str or type(self.reason) is not str:
            raise TypeError("coordinate dimension value/reason must be text")
        refs = tuple(self.evidence_refs)
        if any(type(ref) is not str or not ref.strip() for ref in refs):
            raise ValueError("coordinate evidence_refs must contain non-empty text")
        object.__setattr__(self, "evidence_refs", refs)
        if self.status is UKCoordinateDimensionStatus.RESOLVED and not self.value.strip():
            raise ValueError("a resolved coordinate dimension requires a value")
        if self.status is not UKCoordinateDimensionStatus.RESOLVED and self.value:
            raise ValueError("non-resolved coordinate dimensions must not carry a value")
        if self.status in {
            UKCoordinateDimensionStatus.UNKNOWN,
            UKCoordinateDimensionStatus.CONFLICT,
            UKCoordinateDimensionStatus.SOURCE_MISSING,
            UKCoordinateDimensionStatus.MANUAL_FRONTIER,
        } and not self.reason.strip():
            raise ValueError("blocked coordinate dimensions require a reason")

    @property
    def terminal(self) -> bool:
        return self.status in {
            UKCoordinateDimensionStatus.RESOLVED,
            UKCoordinateDimensionStatus.NOT_APPLICABLE,
        }

    def to_dict(self) -> dict[str, object]:
        return {
            "name": self.name.value,
            "status": self.status.value,
            "value": self.value,
            "evidence_refs": list(self.evidence_refs),
            "reason": self.reason,
        }


@dataclass(frozen=True, slots=True)
class UKKeeperManifestation:
    """The keeper text manifestation being compared against replay."""

    kind: UKKeeperManifestationKind
    locator: str
    digest: str
    legal_as_of: str
    effect_checkpoint: UKEffectCheckpointKind
    outstanding_unapplied_effects: bool
    source_status: str = ""

    def __post_init__(self) -> None:
        if type(self.kind) is not UKKeeperManifestationKind:
            raise TypeError("manifestation kind must be UKKeeperManifestationKind")
        if type(self.effect_checkpoint) is not UKEffectCheckpointKind:
            raise TypeError("effect checkpoint must be UKEffectCheckpointKind")
        for field_name in ("locator", "digest", "legal_as_of", "source_status"):
            if type(getattr(self, field_name)) is not str:
                raise TypeError(f"{field_name} must be text")
        if not self.locator.strip() or not self.digest.strip():
            raise ValueError("keeper manifestation requires locator and digest")
        if len(self.digest) != 64 or any(char not in "0123456789abcdef" for char in self.digest):
            raise ValueError("keeper manifestation digest must be lowercase SHA-256")
        if type(self.outstanding_unapplied_effects) is not bool:
            raise TypeError("outstanding_unapplied_effects must be bool")
        if self.kind is UKKeeperManifestationKind.POINT_IN_TIME and not self.legal_as_of:
            raise ValueError("point-in-time manifestation requires legal_as_of")

    def to_dict(self) -> dict[str, object]:
        return {
            "kind": self.kind.value,
            "locator": self.locator,
            "digest": self.digest,
            "legal_as_of": self.legal_as_of,
            "effect_checkpoint": self.effect_checkpoint.value,
            "outstanding_unapplied_effects": self.outstanding_unapplied_effects,
            "source_status": self.source_status,
        }


@dataclass(frozen=True, slots=True)
class UKEffectCheckpoint:
    """Explicit source-effect checkpoint used by a legal-state query."""

    kind: UKEffectCheckpointKind
    account_root: str
    source_cutoff: str
    included_effect_ids: tuple[str, ...] = ()

    def __post_init__(self) -> None:
        if type(self.kind) is not UKEffectCheckpointKind:
            raise TypeError("checkpoint kind must be UKEffectCheckpointKind")
        if not self.account_root.strip() or not self.source_cutoff.strip():
            raise ValueError("effect checkpoint requires account_root and source_cutoff")
        ids = tuple(self.included_effect_ids)
        if any(type(effect_id) is not str or not effect_id.strip() for effect_id in ids):
            raise ValueError("included_effect_ids must contain non-empty text")
        if len(set(ids)) != len(ids):
            raise ValueError("included_effect_ids must be unique")
        object.__setattr__(self, "included_effect_ids", ids)

    def to_dict(self) -> dict[str, object]:
        return {
            "kind": self.kind.value,
            "account_root": self.account_root,
            "source_cutoff": self.source_cutoff,
            "included_effect_ids": list(self.included_effect_ids),
        }


@dataclass(frozen=True, slots=True)
class UKLegalStateCoordinate:
    """Exact query coordinate for one UK legal state."""

    statute_id: str
    legal_as_of: UKCoordinateDimension
    extent: UKCoordinateDimension
    application: UKCoordinateDimension
    purpose: UKCoordinateDimension
    savings: UKCoordinateDimension
    expiry: UKCoordinateDimension
    prospective: UKCoordinateDimension
    source_cutoff: UKCoordinateDimension
    effect_checkpoint: UKEffectCheckpoint
    keeper_manifestation: UKKeeperManifestation
    coordinate_schema: str = "uk_legal_state_coordinate.v1"
    coordinate_digest: str = field(init=False)

    def __post_init__(self) -> None:
        if not self.statute_id.strip():
            raise ValueError("UK legal-state coordinate requires statute_id")
        dimensions = (
            self.legal_as_of,
            self.extent,
            self.application,
            self.purpose,
            self.savings,
            self.expiry,
            self.prospective,
            self.source_cutoff,
        )
        if any(type(item) is not UKCoordinateDimension for item in dimensions):
            raise TypeError("all coordinate dimensions must be UKCoordinateDimension")
        expected = (
            UKCoordinateDimensionName.LEGAL_AS_OF,
            UKCoordinateDimensionName.EXTENT,
            UKCoordinateDimensionName.APPLICATION,
            UKCoordinateDimensionName.PURPOSE,
            UKCoordinateDimensionName.SAVINGS,
            UKCoordinateDimensionName.EXPIRY,
            UKCoordinateDimensionName.PROSPECTIVE,
            UKCoordinateDimensionName.SOURCE_CUTOFF,
        )
        if tuple(item.name for item in dimensions) != expected:
            raise ValueError("coordinate dimensions are out of order or misnamed")
        if type(self.effect_checkpoint) is not UKEffectCheckpoint:
            raise TypeError("effect_checkpoint must be UKEffectCheckpoint")
        if type(self.keeper_manifestation) is not UKKeeperManifestation:
            raise TypeError("keeper_manifestation must be UKKeeperManifestation")
        if not self.coordinate_schema.strip():
            raise ValueError("coordinate_schema is required")
        object.__setattr__(self, "coordinate_digest", self._compute_digest())

    @property
    def dimensions(self) -> tuple[UKCoordinateDimension, ...]:
        return (
            self.legal_as_of,
            self.extent,
            self.application,
            self.purpose,
            self.savings,
            self.expiry,
            self.prospective,
            self.source_cutoff,
        )

    @property
    def fully_specified(self) -> bool:
        return all(dimension.terminal for dimension in self.dimensions)

    def to_dict(self) -> dict[str, object]:
        return {
            "schema": self.coordinate_schema,
            "statute_id": self.statute_id,
            "coordinate_digest": self.coordinate_digest,
            "dimensions": [dimension.to_dict() for dimension in self.dimensions],
            "effect_checkpoint": self.effect_checkpoint.to_dict(),
            "keeper_manifestation": self.keeper_manifestation.to_dict(),
        }

    def _compute_digest(self) -> str:
        payload = {
            "schema": self.coordinate_schema,
            "statute_id": self.statute_id,
            "dimensions": [dimension.to_dict() for dimension in self.dimensions],
            "effect_checkpoint": self.effect_checkpoint.to_dict(),
            "keeper_manifestation": self.keeper_manifestation.to_dict(),
        }
        encoded = json.dumps(payload, sort_keys=True, separators=(",", ":"))
        return hashlib.sha256(encoded.encode("utf-8")).hexdigest()


@dataclass(frozen=True, slots=True)
class UKCheckpointCommensurability:
    left_digest: str
    right_digest: str
    status: UKCheckpointCommensurabilityStatus
    mismatched_dimensions: tuple[str, ...] = ()
    reason: str = ""

    @property
    def blocking(self) -> bool:
        return self.status is not UKCheckpointCommensurabilityStatus.EXACT

    def to_dict(self) -> dict[str, object]:
        return {
            "rule_id": UK_STATE_COORDINATE_RULE_ID,
            "left_digest": self.left_digest,
            "right_digest": self.right_digest,
            "status": self.status.value,
            "mismatched_dimensions": list(self.mismatched_dimensions),
            "reason": self.reason,
            "blocking": self.blocking,
        }


def compare_uk_state_coordinates(
    left: UKLegalStateCoordinate,
    right: UKLegalStateCoordinate,
) -> UKCheckpointCommensurability:
    """Compare coordinates without selecting a default for any dimension."""

    if left.statute_id != right.statute_id:
        return UKCheckpointCommensurability(
            left_digest=left.coordinate_digest,
            right_digest=right.coordinate_digest,
            status=UKCheckpointCommensurabilityStatus.NON_COMMENSURATE,
            mismatched_dimensions=("statute_id",),
            reason="coordinates name different statutes",
        )
    names = tuple(dimension.name.value for dimension in left.dimensions)
    mismatches = [
        name
        for name, left_dimension, right_dimension in zip(
            names, left.dimensions, right.dimensions, strict=True
        )
        if left_dimension != right_dimension
    ]
    if left.effect_checkpoint != right.effect_checkpoint:
        mismatches.append("effect_checkpoint")
    if left.keeper_manifestation != right.keeper_manifestation:
        mismatches.append("keeper_manifestation")
    if mismatches:
        return UKCheckpointCommensurability(
            left_digest=left.coordinate_digest,
            right_digest=right.coordinate_digest,
            status=UKCheckpointCommensurabilityStatus.NON_COMMENSURATE,
            mismatched_dimensions=tuple(mismatches),
            reason="legal-state coordinate dimensions differ",
        )
    if not left.fully_specified or not right.fully_specified:
        return UKCheckpointCommensurability(
            left_digest=left.coordinate_digest,
            right_digest=right.coordinate_digest,
            status=UKCheckpointCommensurabilityStatus.UNKNOWN,
            mismatched_dimensions=tuple(
                dimension.name.value
                for dimension in left.dimensions + right.dimensions
                if not dimension.terminal
            ),
            reason="at least one coordinate dimension is not terminal",
        )
    return UKCheckpointCommensurability(
        left_digest=left.coordinate_digest,
        right_digest=right.coordinate_digest,
        status=UKCheckpointCommensurabilityStatus.EXACT,
        reason="all legal-state dimensions and source checkpoints agree",
    )


class UKEffectTerminal(StrEnum):
    RESOLVED = "resolved"
    NOT_APPLICABLE = "not_applicable"
    UNKNOWN = "unknown"
    CONFLICT = "conflict"
    SOURCE_MISSING = "source_missing"
    MANUAL_FRONTIER = "manual_frontier"


@dataclass(frozen=True, slots=True)
class UKEffectCoordinateDisposition:
    """Closed coordinate disposition for one source effect occurrence."""

    effect_id: str
    temporal: UKEffectTerminal
    extent: UKEffectTerminal
    application: UKEffectTerminal
    purpose: UKEffectTerminal
    savings: UKEffectTerminal
    expiry: UKEffectTerminal
    prospective: UKEffectTerminal
    source_refs: tuple[str, ...] = ()
    reasons: tuple[str, ...] = ()

    @property
    def terminal(self) -> bool:
        return all(
            value in {UKEffectTerminal.RESOLVED, UKEffectTerminal.NOT_APPLICABLE}
            for value in (
                self.temporal,
                self.extent,
                self.application,
                self.purpose,
                self.savings,
                self.expiry,
                self.prospective,
            )
        )

    def to_dict(self) -> dict[str, object]:
        return {
            "effect_id": self.effect_id,
            "temporal": self.temporal.value,
            "extent": self.extent.value,
            "application": self.application.value,
            "purpose": self.purpose.value,
            "savings": self.savings.value,
            "expiry": self.expiry.value,
            "prospective": self.prospective.value,
            "source_refs": list(self.source_refs),
            "reasons": list(self.reasons),
            "terminal": self.terminal,
        }


def _temporal_terminal(status: TemporalStatus) -> UKEffectTerminal:
    if status in {"effective_date_owned", "prospective_date_owned"}:
        return UKEffectTerminal.RESOLVED
    if status == "never_in_force_source_witness":
        return UKEffectTerminal.NOT_APPLICABLE
    if status == "source_date_missing":
        return UKEffectTerminal.SOURCE_MISSING
    return UKEffectTerminal.UNKNOWN


def _extent_terminal(status: ExtentStatus) -> UKEffectTerminal:
    if status in {
        "effect_extent_owned",
        "extent_witness_same_as_affected",
        "territorial_application_owned",
    }:
        return UKEffectTerminal.RESOLVED
    if status in {"extent_variant_manual_frontier", "devolved_whole_act_extent_limited"}:
        return UKEffectTerminal.MANUAL_FRONTIER
    if status == "extent_witness_missing":
        return UKEffectTerminal.SOURCE_MISSING
    return UKEffectTerminal.UNKNOWN


def _date_conflict(effect: UKEffectRecord) -> bool:
    values = {
        str(row.get("date") or "").strip()
        for row in (effect.in_force_dates or ())
        if str(row.get("date") or "").strip()
        and str(row.get("prospective") or "").strip().lower() != "true"
    }
    return len(values) > 1


def derive_uk_effect_coordinate_dispositions(
    effects: Sequence[UKEffectRecord],
    dispositions: Sequence[UKTemporalExtentDisposition],
) -> tuple[UKEffectCoordinateDisposition, ...]:
    """Join existing typed temporal/extent dispositions into closed terminals."""

    by_id: dict[str, UKTemporalExtentDisposition] = {}
    for disposition in dispositions:
        if disposition.effect_id in by_id:
            raise ValueError(f"{UK_STATE_COORDINATE_RULE_ID}: duplicate effect disposition")
        by_id[disposition.effect_id] = disposition
    result: list[UKEffectCoordinateDisposition] = []
    for effect in effects:
        effect_id = str(effect.effect_id or "")
        disposition = by_id.get(effect_id)
        if disposition is None:
            result.append(
                UKEffectCoordinateDisposition(
                    effect_id=effect_id,
                    temporal=UKEffectTerminal.SOURCE_MISSING,
                    extent=UKEffectTerminal.SOURCE_MISSING,
                    application=UKEffectTerminal.SOURCE_MISSING,
                    purpose=UKEffectTerminal.SOURCE_MISSING,
                    savings=UKEffectTerminal.SOURCE_MISSING,
                    expiry=UKEffectTerminal.SOURCE_MISSING,
                    prospective=UKEffectTerminal.SOURCE_MISSING,
                    reasons=("temporal_extent_disposition_missing",),
                )
            )
            continue
        temporal = (
            UKEffectTerminal.CONFLICT
            if _date_conflict(effect)
            else _temporal_terminal(disposition.temporal_status)
        )
        extent = _extent_terminal(disposition.extent_status)
        application = (
            UKEffectTerminal.RESOLVED
            if str(effect.affecting_territorial_application or "").strip()
            else UKEffectTerminal.NOT_APPLICABLE
        )
        purpose = UKEffectTerminal.NOT_APPLICABLE
        savings = (
            UKEffectTerminal.MANUAL_FRONTIER
            if effect.savings_references
            else UKEffectTerminal.NOT_APPLICABLE
        )
        expiry = UKEffectTerminal.NOT_APPLICABLE
        prospective = (
            UKEffectTerminal.RESOLVED
            if disposition.temporal_status == "prospective_date_owned"
            else UKEffectTerminal.NOT_APPLICABLE
            if disposition.temporal_status != "prospective_without_date"
            else UKEffectTerminal.UNKNOWN
        )
        reasons: list[str] = []
        if _date_conflict(effect):
            reasons.append("multiple_in_force_dates_conflict")
        if disposition.requires_manual_resolution:
            reasons.append("existing_temporal_extent_manual_frontier")
        if effect.savings_references:
            reasons.append("savings_references_require_qualified_resolution")
        result.append(
            UKEffectCoordinateDisposition(
                effect_id=effect_id,
                temporal=temporal,
                extent=extent,
                application=application,
                purpose=purpose,
                savings=savings,
                expiry=expiry,
                prospective=prospective,
                source_refs=tuple(
                    ref
                    for ref in (
                        disposition.source_date_locator,
                        disposition.source_extent_locator,
                    )
                    if ref
                ),
                reasons=tuple(reasons),
            )
        )
    return tuple(result)


__all__ = [
    "UK_STATE_COORDINATE_RULE_ID",
    "UKCheckpointCommensurability",
    "UKCheckpointCommensurabilityStatus",
    "UKCoordinateDimension",
    "UKCoordinateDimensionName",
    "UKCoordinateDimensionStatus",
    "UKEffectCheckpoint",
    "UKEffectCheckpointKind",
    "UKEffectCoordinateDisposition",
    "UKEffectTerminal",
    "UKKeeperManifestation",
    "UKKeeperManifestationKind",
    "UKLegalStateCoordinate",
    "compare_uk_state_coordinates",
    "derive_uk_effect_coordinate_dispositions",
]
