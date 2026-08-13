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
UK_EFFECT_COORDINATE_DIMENSION_SOURCE_MISSING_RULE_ID = (
    "uk_state_coordinate.effect_dimension_source_missing"
)
UK_KEEPER_OUTSTANDING_EFFECTS_RULE_ID = (
    "uk_state_coordinate.keeper_outstanding_unapplied_effects"
)
UK_COORDINATE_DIMENSION_MISMATCH_RULE_ID = (
    "uk_state_coordinate.dimension_mismatch"
)
UK_COORDINATE_MANIFEST_RULE_ID = "uk_state_coordinate.manifest_v1"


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


class UKEffectTerminal(StrEnum):
    RESOLVED = "resolved"
    NOT_APPLICABLE = "not_applicable"
    UNKNOWN = "unknown"
    CONFLICT = "conflict"
    SOURCE_MISSING = "source_missing"
    MANUAL_FRONTIER = "manual_frontier"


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
        if type(self.evidence_refs) is not tuple:
            raise TypeError("coordinate evidence_refs must be a tuple")
        refs = self.evidence_refs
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
        for field_name, value in (
            ("locator", self.locator),
            ("digest", self.digest),
            ("legal_as_of", self.legal_as_of),
            ("source_status", self.source_status),
        ):
            if type(value) is not str:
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
        if type(self.account_root) is not str or type(self.source_cutoff) is not str:
            raise TypeError("checkpoint account_root/source_cutoff must be text")
        if not self.account_root.strip() or not self.source_cutoff.strip():
            raise ValueError("effect checkpoint requires account_root and source_cutoff")
        if len(self.account_root) != 64 or any(
            char not in "0123456789abcdef" for char in self.account_root
        ):
            raise ValueError("checkpoint account_root must be lowercase SHA-256")
        if type(self.included_effect_ids) is not tuple:
            raise TypeError("included_effect_ids must be a tuple")
        ids = self.included_effect_ids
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
        if type(self.statute_id) is not str:
            raise TypeError("UK legal-state coordinate statute_id must be text")
        if type(self.coordinate_schema) is not str:
            raise TypeError("coordinate_schema must be text")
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
    matched_dimensions: tuple[str, ...] = ()
    blocking_findings: tuple[str, ...] = ()

    def __post_init__(self) -> None:
        if type(self.status) is not UKCheckpointCommensurabilityStatus:
            raise TypeError(
                "commensurability status must be UKCheckpointCommensurabilityStatus"
            )
        for field_name, value in (
            ("left_digest", self.left_digest),
            ("right_digest", self.right_digest),
            ("reason", self.reason),
        ):
            if type(value) is not str:
                raise TypeError(f"{field_name} must be text")
        for field_name, digest in (
            ("left_digest", self.left_digest),
            ("right_digest", self.right_digest),
        ):
            if digest and (
                len(digest) != 64
                or any(char not in "0123456789abcdef" for char in digest)
            ):
                raise ValueError(
                    f"{field_name} must be empty or a lowercase SHA-256 digest"
                )
        if self.status is UKCheckpointCommensurabilityStatus.EXACT and (
            not self.left_digest or not self.right_digest
        ):
            raise ValueError("exact commensurability requires both coordinate digests")
        if (
            self.status is not UKCheckpointCommensurabilityStatus.EXACT
            and not self.reason.strip()
        ):
            raise ValueError("blocked commensurability requires a reason")
        for field_name, values in (
            ("mismatched_dimensions", self.mismatched_dimensions),
            ("matched_dimensions", self.matched_dimensions),
            ("blocking_findings", self.blocking_findings),
        ):
            if type(values) is not tuple:
                raise TypeError(f"{field_name} must be a tuple")
            if any(type(value) is not str or not value.strip() for value in values):
                raise ValueError(f"{field_name} must contain non-empty text")
            object.__setattr__(self, field_name, values)

    @property
    def blocking(self) -> bool:
        return self.status is not UKCheckpointCommensurabilityStatus.EXACT

    @property
    def comparable(self) -> bool:
        """Whether the two legal-state values may be compared."""

        return not self.blocking

    def to_dict(self) -> dict[str, object]:
        return {
            "rule_id": UK_STATE_COORDINATE_RULE_ID,
            "left_digest": self.left_digest,
            "right_digest": self.right_digest,
            "status": self.status.value,
            "mismatched_dimensions": list(self.mismatched_dimensions),
            "reason": self.reason,
            "matched_dimensions": list(self.matched_dimensions),
            "blocking_findings": list(self.blocking_findings),
            "blocking": self.blocking,
            "comparable": self.comparable,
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
            blocking_findings=(UK_COORDINATE_DIMENSION_MISMATCH_RULE_ID,),
        )
    mismatches: list[str] = []
    matched: list[str] = []
    unknown: list[str] = []
    for left_dimension, right_dimension in zip(
        left.dimensions, right.dimensions, strict=True
    ):
        name = left_dimension.name.value
        semantic_match = (
            left_dimension.name is right_dimension.name
            and left_dimension.status is right_dimension.status
            and left_dimension.value == right_dimension.value
        )
        if not semantic_match:
            mismatches.append(name)
        elif left_dimension.terminal:
            matched.append(name)
        else:
            unknown.append(name)
    if left.effect_checkpoint != right.effect_checkpoint:
        mismatches.append("effect_checkpoint")
    else:
        matched.append("effect_checkpoint")

    # Keeper source identity is evidence, not the legal-state value.  Locator,
    # digest, source status, and manifestation kind may legitimately differ
    # between replay and keeper sides.  An outstanding unapplied effect is
    # different: it proves the keeper is not at the requested checkpoint.
    if (
        left.keeper_manifestation.outstanding_unapplied_effects
        or right.keeper_manifestation.outstanding_unapplied_effects
    ):
        mismatches.append("keeper_manifestation.outstanding_unapplied_effects")
        blocking_findings = (UK_KEEPER_OUTSTANDING_EFFECTS_RULE_ID,)
    else:
        blocking_findings = ()
    if mismatches:
        blocking_findings = tuple(
            dict.fromkeys(
                (
                    UK_COORDINATE_DIMENSION_MISMATCH_RULE_ID,
                    *blocking_findings,
                )
            )
        )
        return UKCheckpointCommensurability(
            left_digest=left.coordinate_digest,
            right_digest=right.coordinate_digest,
            status=UKCheckpointCommensurabilityStatus.NON_COMMENSURATE,
            mismatched_dimensions=tuple(mismatches),
            reason="legal-state coordinate dimensions differ",
            matched_dimensions=tuple(matched),
            blocking_findings=blocking_findings,
        )
    if unknown or not left.fully_specified or not right.fully_specified:
        return UKCheckpointCommensurability(
            left_digest=left.coordinate_digest,
            right_digest=right.coordinate_digest,
            status=UKCheckpointCommensurabilityStatus.UNKNOWN,
            mismatched_dimensions=tuple(dict.fromkeys(unknown)),
            reason="at least one coordinate dimension is not terminal",
            matched_dimensions=tuple(matched),
        )
    return UKCheckpointCommensurability(
        left_digest=left.coordinate_digest,
        right_digest=right.coordinate_digest,
        status=UKCheckpointCommensurabilityStatus.EXACT,
        reason="all legal-state dimensions and source checkpoints agree",
        matched_dimensions=tuple(matched),
    )


@dataclass(frozen=True, slots=True)
class UKEffectDimensionEvidence:
    """Typed owner evidence for a non-temporal effect coordinate dimension.

    The effects feed does not currently expose first-class purpose, expiry, or
    application terminals for every row.  A caller that owns one of those
    dimensions must supply this carrier explicitly; absence is therefore a
    blocking source residual rather than an implicit ``not_applicable`` value.
    """

    effect_id: str
    dimension: UKCoordinateDimensionName
    status: UKEffectTerminal
    source_refs: tuple[str, ...] = ()
    reason: str = ""

    def __post_init__(self) -> None:
        if type(self.effect_id) is not str or not self.effect_id.strip():
            raise ValueError("effect dimension evidence requires effect_id")
        if self.dimension not in {
            UKCoordinateDimensionName.APPLICATION,
            UKCoordinateDimensionName.PURPOSE,
            UKCoordinateDimensionName.EXPIRY,
        }:
            raise ValueError(
                "effect dimension evidence is only valid for application, purpose, or expiry"
            )
        if type(self.status) is not UKEffectTerminal:
            raise TypeError("effect dimension evidence status must be UKEffectTerminal")
        if type(self.source_refs) is not tuple:
            raise TypeError("effect dimension evidence source_refs must be a tuple")
        refs = self.source_refs
        if any(type(ref) is not str or not ref.strip() for ref in refs):
            raise ValueError("effect dimension evidence source_refs must contain text")
        object.__setattr__(self, "source_refs", refs)
        if self.status in {
            UKEffectTerminal.RESOLVED,
            UKEffectTerminal.NOT_APPLICABLE,
        } and not refs:
            raise ValueError("terminal effect dimension evidence requires source_refs")
        if self.status in {
            UKEffectTerminal.UNKNOWN,
            UKEffectTerminal.CONFLICT,
            UKEffectTerminal.SOURCE_MISSING,
            UKEffectTerminal.MANUAL_FRONTIER,
        } and not self.reason.strip():
            raise ValueError("blocked effect dimension evidence requires a reason")

    def to_dict(self) -> dict[str, object]:
        return {
            "effect_id": self.effect_id,
            "dimension": self.dimension.value,
            "status": self.status.value,
            "source_refs": list(self.source_refs),
            "reason": self.reason,
        }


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
    dimension_evidence: tuple[UKEffectDimensionEvidence, ...] = ()
    finding_rule_ids: tuple[str, ...] = ()

    def __post_init__(self) -> None:
        if type(self.effect_id) is not str or not self.effect_id.strip():
            raise ValueError("effect coordinate disposition requires effect_id")
        dimensions = (
            self.temporal,
            self.extent,
            self.application,
            self.purpose,
            self.savings,
            self.expiry,
            self.prospective,
        )
        if any(type(value) is not UKEffectTerminal for value in dimensions):
            raise TypeError("effect coordinate dimensions must be UKEffectTerminal")
        for field_name, values in (
            ("source_refs", self.source_refs),
            ("reasons", self.reasons),
            ("finding_rule_ids", self.finding_rule_ids),
        ):
            if type(values) is not tuple:
                raise TypeError(f"{field_name} must be a tuple")
            if any(type(value) is not str or not value.strip() for value in values):
                raise ValueError(f"{field_name} must contain non-empty text")
            object.__setattr__(self, field_name, values)
        if type(self.dimension_evidence) is not tuple:
            raise TypeError("dimension_evidence must be a tuple")
        evidence = self.dimension_evidence
        if any(type(item) is not UKEffectDimensionEvidence for item in evidence):
            raise TypeError(
                "dimension_evidence must contain UKEffectDimensionEvidence values"
            )
        object.__setattr__(self, "dimension_evidence", evidence)
        blocked = any(
            value
            in {
                UKEffectTerminal.UNKNOWN,
                UKEffectTerminal.CONFLICT,
                UKEffectTerminal.SOURCE_MISSING,
                UKEffectTerminal.MANUAL_FRONTIER,
            }
            for value in dimensions
        )
        if blocked and not self.reasons:
            raise ValueError("blocked effect coordinate requires reasons")
        if UKEffectTerminal.SOURCE_MISSING in dimensions and not self.finding_rule_ids:
            raise ValueError(
                "source-missing effect coordinate requires finding_rule_ids"
            )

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
            "dimension_evidence": [item.to_dict() for item in self.dimension_evidence],
            "finding_rule_ids": list(self.finding_rule_ids),
            "terminal": self.terminal,
        }


def _temporal_terminal(status: TemporalStatus) -> UKEffectTerminal:
    if status in {"effective_date_owned", "prospective_date_owned"}:
        return UKEffectTerminal.RESOLVED
    if status == "never_in_force_source_witness":
        return UKEffectTerminal.NOT_APPLICABLE
    if status == "source_date_ambiguous":
        return UKEffectTerminal.CONFLICT
    if status in {"source_date_missing", "source_date_unparseable"}:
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
    if status in {
        "extent_witness_missing",
        "extent_witness_unparsed",
        "extent_witness_only_on_affected_act",
    }:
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
    *,
    dimension_evidence: Sequence[UKEffectDimensionEvidence] = (),
) -> tuple[UKEffectCoordinateDisposition, ...]:
    """Join typed effect dimensions into closed terminals.

    Application, purpose, and expiry have no universally authoritative feed
    field yet.  They therefore require an explicit owner evidence row; without
    one this function emits ``SOURCE_MISSING`` for that dimension.  This keeps
    the coordinate conservative and makes an absent owner visible to callers
    instead of silently certifying ``NOT_APPLICABLE``.
    """

    by_id: dict[str, UKTemporalExtentDisposition] = {}
    for disposition in dispositions:
        if disposition.effect_id in by_id:
            raise ValueError(f"{UK_STATE_COORDINATE_RULE_ID}: duplicate effect disposition")
        by_id[disposition.effect_id] = disposition
    dimension_by_key: dict[
        tuple[str, UKCoordinateDimensionName], UKEffectDimensionEvidence
    ] = {}
    for item in dimension_evidence:
        key = (item.effect_id, item.dimension)
        if key in dimension_by_key:
            raise ValueError(
                f"{UK_STATE_COORDINATE_RULE_ID}: duplicate effect dimension evidence"
            )
        dimension_by_key[key] = item

    def _dimension_evidence_for(
        effect_id: str,
        dimension: UKCoordinateDimensionName,
    ) -> tuple[UKEffectTerminal, UKEffectDimensionEvidence, bool]:
        supplied = dimension_by_key.get((effect_id, dimension))
        if supplied is not None:
            return supplied.status, supplied, False
        missing = UKEffectDimensionEvidence(
            effect_id=effect_id,
            dimension=dimension,
            status=UKEffectTerminal.SOURCE_MISSING,
            reason=f"{dimension.value}_dimension_has_no_typed_owner",
        )
        return UKEffectTerminal.SOURCE_MISSING, missing, True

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
                    dimension_evidence=(),
                    finding_rule_ids=(UK_EFFECT_COORDINATE_DIMENSION_SOURCE_MISSING_RULE_ID,),
                )
            )
            continue
        temporal = (
            UKEffectTerminal.CONFLICT
            if _date_conflict(effect)
            else _temporal_terminal(disposition.temporal_status)
        )
        extent = _extent_terminal(disposition.extent_status)
        application, application_evidence, application_missing = _dimension_evidence_for(
            effect_id, UKCoordinateDimensionName.APPLICATION
        )
        raw_application = str(effect.affecting_territorial_application or "").strip()
        if raw_application and application_missing:
            application = UKEffectTerminal.RESOLVED
            application_evidence = UKEffectDimensionEvidence(
                effect_id=effect_id,
                dimension=UKCoordinateDimensionName.APPLICATION,
                status=UKEffectTerminal.RESOLVED,
                source_refs=(f"effect:{effect_id}:affecting_territorial_application",),
                reason="feed_affecting_territorial_application",
            )
            application_missing = False
        elif raw_application and application is not UKEffectTerminal.RESOLVED:
            application = UKEffectTerminal.CONFLICT
        purpose, purpose_evidence, purpose_missing = _dimension_evidence_for(
            effect_id, UKCoordinateDimensionName.PURPOSE
        )
        savings = (
            UKEffectTerminal.MANUAL_FRONTIER
            if effect.savings_references
            else UKEffectTerminal.NOT_APPLICABLE
        )
        expiry, expiry_evidence, expiry_missing = _dimension_evidence_for(
            effect_id, UKCoordinateDimensionName.EXPIRY
        )
        prospective = (
            UKEffectTerminal.RESOLVED
            if disposition.temporal_status == "prospective_date_owned"
            else UKEffectTerminal.NOT_APPLICABLE
            if disposition.temporal_status
            in {"effective_date_owned", "never_in_force_source_witness"}
            else UKEffectTerminal.UNKNOWN
            if disposition.temporal_status == "prospective_without_date"
            or disposition.temporal_status == "source_date_ambiguous"
            else UKEffectTerminal.SOURCE_MISSING
        )
        reasons: list[str] = []
        if _date_conflict(effect) or disposition.temporal_status == "source_date_ambiguous":
            reasons.append("multiple_in_force_dates_conflict")
        if disposition.requires_manual_resolution:
            reasons.append("existing_temporal_extent_manual_frontier")
        if effect.savings_references:
            reasons.append("savings_references_require_qualified_resolution")
        dimension_rows = (
            application_evidence,
            purpose_evidence,
            expiry_evidence,
        )
        # A supplied owner is authoritative evidence for its dimension, but a
        # blocked owner still leaves the coordinate blocked.  Preserve that
        # terminal (and the owner's own reason) in the join rather than
        # returning a carrier whose only explanation is an unrelated missing
        # dimension.  This is especially important when all three optional
        # dimensions are supplied: without this projection an UNKNOWN or
        # CONFLICT owner would fail the disposition constructor's blocked-
        # reason invariant or become an opaque residual.
        for evidence in dimension_rows:
            if evidence.status in {
                UKEffectTerminal.UNKNOWN,
                UKEffectTerminal.CONFLICT,
                UKEffectTerminal.SOURCE_MISSING,
                UKEffectTerminal.MANUAL_FRONTIER,
            }:
                status_reason = (
                    f"{evidence.dimension.value}_dimension_{evidence.status.value}"
                )
                if status_reason not in reasons:
                    reasons.append(status_reason)
                if evidence.reason and evidence.reason not in reasons:
                    reasons.append(evidence.reason)
        if raw_application and application is UKEffectTerminal.CONFLICT:
            conflict_reason = "application_dimension_conflict"
            if conflict_reason not in reasons:
                reasons.append(conflict_reason)
        missing_dimensions = tuple(
            row.dimension.value
            for row, missing in zip(
                dimension_rows,
                (application_missing, purpose_missing, expiry_missing),
                strict=True,
            )
            if missing
        )
        if missing_dimensions:
            reasons.extend(
                f"{dimension}_dimension_source_missing" for dimension in missing_dimensions
            )
        if disposition.temporal_status in {"source_date_missing", "source_date_unparseable"}:
            reasons.append("temporal_dimension_source_missing")
            reasons.append("prospective_dimension_source_missing")
        source_missing_dimensions = tuple(
            dimension.value
            for dimension, terminal in (
                (UKCoordinateDimensionName.LEGAL_AS_OF, temporal),
                (UKCoordinateDimensionName.EXTENT, extent),
                (UKCoordinateDimensionName.APPLICATION, application),
                (UKCoordinateDimensionName.PURPOSE, purpose),
                (UKCoordinateDimensionName.SAVINGS, savings),
                (UKCoordinateDimensionName.EXPIRY, expiry),
                (UKCoordinateDimensionName.PROSPECTIVE, prospective),
            )
            if terminal is UKEffectTerminal.SOURCE_MISSING
        )
        if source_missing_dimensions:
            reasons.extend(
                f"{dimension}_dimension_source_missing"
                for dimension in source_missing_dimensions
                if f"{dimension}_dimension_source_missing" not in reasons
            )
        source_refs = tuple(
            dict.fromkeys(
                (
                    *(ref for ref in (disposition.source_date_locator, disposition.source_extent_locator) if ref),
                    *(ref for row in dimension_rows for ref in row.source_refs),
                )
            )
        )
        finding_rule_ids = (
            (UK_EFFECT_COORDINATE_DIMENSION_SOURCE_MISSING_RULE_ID,)
            if missing_dimensions or source_missing_dimensions
            else ()
        )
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
                source_refs=source_refs,
                reasons=tuple(reasons),
                dimension_evidence=dimension_rows,
                finding_rule_ids=finding_rule_ids,
            )
        )
    known_effect_ids = {str(effect.effect_id or "") for effect in effects}
    orphaned_dimension_evidence = sorted(
        {
            effect_id
            for effect_id, _dimension in dimension_by_key
            if effect_id not in known_effect_ids
        }
    )
    if orphaned_dimension_evidence:
        raise ValueError(
            f"{UK_STATE_COORDINATE_RULE_ID}: dimension evidence names unknown effects "
            + ", ".join(orphaned_dimension_evidence)
        )
    return tuple(result)


__all__ = [
    "UK_STATE_COORDINATE_RULE_ID",
    "UK_EFFECT_COORDINATE_DIMENSION_SOURCE_MISSING_RULE_ID",
    "UK_KEEPER_OUTSTANDING_EFFECTS_RULE_ID",
    "UK_COORDINATE_DIMENSION_MISMATCH_RULE_ID",
    "UK_COORDINATE_MANIFEST_RULE_ID",
    "UKCheckpointCommensurability",
    "UKCheckpointCommensurabilityStatus",
    "UKCoordinateDimension",
    "UKCoordinateDimensionName",
    "UKCoordinateDimensionStatus",
    "UKEffectCheckpoint",
    "UKEffectCheckpointKind",
    "UKEffectCoordinateDisposition",
    "UKEffectDimensionEvidence",
    "UKEffectTerminal",
    "UKKeeperManifestation",
    "UKKeeperManifestationKind",
    "UKLegalStateCoordinate",
    "compare_uk_state_coordinates",
    "derive_uk_effect_coordinate_dispositions",
]
