"""FI source/consolidation accounting for untouched units.

This is an evidence lane, not a spelling-repair lane.  It compares caller-
supplied ``SourceUnit`` witnesses and reuses the substrate correction and delta
carriers.  No row changes replay text and an unresolved difference remains a
blocking ``SourceDeltaClassification`` rather than being treated as Finlex
truth.
"""

from __future__ import annotations

from dataclasses import dataclass
from enum import StrEnum
import hashlib
from typing import Iterator, TypeAlias

from lawvm.substrate.source import (
    ExtractionCorrectionAssertion,
    KeeperCorrectionEvent,
    ManifestationDelta,
    OfficialCorrigendumEvent,
    RecomputeScope,
    SourceDeltaClassification,
    SourceUnitDelta,
)


FI_SOURCE_CORRECTION_RULE_ID = "fi.fi.source_correction_census.v1"


class FiSourceCorrectionKind(StrEnum):
    KEEPER_CORRECTION = "keeper_correction"
    EXTRACTION_CORRECTION = "extraction_correction"
    OFFICIAL_CORRIGENDUM = "official_corrigendum"
    UNRESOLVED = "unresolved"


_FI_VALIDATED_CORRECTION_RULE_ID = (
    "fi.source_correction.validated_official_instrument.v1"
)
_FI_OFFICIAL_CORRECTION_RELATION = "officially_identifies_source_correction"


class FiSourceUnitDisposition(StrEnum):
    UNCHANGED = "unchanged"
    TOUCHED_BY_AMENDMENT = "touched_by_amendment"
    UNTOUCHED_DIFFERENCE = "untouched_difference"


CorrectionEvent: TypeAlias = (
    KeeperCorrectionEvent | ExtractionCorrectionAssertion | OfficialCorrigendumEvent
)


@dataclass(frozen=True, slots=True)
class FiValidatedOfficialCorrectionInstrument:
    """Validated evidence for one official correction instrument.

    This carrier is deliberately narrower than ``FiUntouchedSourceComparison``.
    A caller's correction enum or reference is not validation.  The carrier
    binds the observed instrument bytes (by digest), affected source record
    and unit pair, and the named official relationship.  Even a validated
    carrier emits an evidence-only event here; legal relation-back remains a
    separate, unimplemented policy decision.
    """

    source_record_id: str
    old_source_unit_id: str
    new_source_unit_id: str
    affected_work_id: str
    instrument_ref: str
    instrument_witness_hash: str
    official_relation: str
    validation_rule_id: str = _FI_VALIDATED_CORRECTION_RULE_ID

    def __post_init__(self) -> None:
        for field_name in (
            "source_record_id",
            "old_source_unit_id",
            "new_source_unit_id",
            "affected_work_id",
            "instrument_ref",
            "instrument_witness_hash",
            "official_relation",
            "validation_rule_id",
        ):
            value = getattr(self, field_name)
            if type(value) is not str or not value.strip():
                raise ValueError(f"{field_name} must be non-empty text")
        if not self.instrument_witness_hash.startswith("sha256:"):
            raise ValueError("instrument_witness_hash must be a sha256 witness")
        if len(self.instrument_witness_hash) != len("sha256:") + 64:
            raise ValueError("instrument_witness_hash must be a full sha256 witness")
        if self.official_relation != _FI_OFFICIAL_CORRECTION_RELATION:
            raise ValueError("official correction relation is not registered")
        if self.validation_rule_id != _FI_VALIDATED_CORRECTION_RULE_ID:
            raise ValueError("official correction validation rule is not registered")

    @classmethod
    def from_observed_instrument(
        cls,
        *,
        source_record_id: str,
        old_source_unit_id: str,
        new_source_unit_id: str,
        affected_work_id: str,
        instrument_ref: str,
        instrument_bytes: bytes,
    ) -> "FiValidatedOfficialCorrectionInstrument":
        """Build the carrier only from observed instrument bytes.

        The caller cannot select the legal effect or correction relation.  A
        future acquisition owner may replace this constructor with a stricter
        official-response verifier without changing the census boundary.
        """

        if type(instrument_bytes) is not bytes or not instrument_bytes:
            raise ValueError("official correction instrument bytes are required")
        return cls(
            source_record_id=source_record_id,
            old_source_unit_id=old_source_unit_id,
            new_source_unit_id=new_source_unit_id,
            affected_work_id=affected_work_id,
            instrument_ref=instrument_ref,
            instrument_witness_hash=(
                "sha256:" + hashlib.sha256(instrument_bytes).hexdigest()
            ),
            official_relation=_FI_OFFICIAL_CORRECTION_RELATION,
        )


@dataclass(frozen=True, slots=True)
class FiUntouchedSourceComparison:
    """Two exact source-unit witnesses supplied by an acquisition census."""

    work_id: str
    address: str
    source_record_id: str
    raw_manifestation_id: str
    raw_source_unit_id: str
    consolidated_manifestation_id: str
    consolidated_source_unit_id: str
    raw_text: str
    consolidated_text: str
    amendment_touched: bool
    correction_kind: FiSourceCorrectionKind = FiSourceCorrectionKind.UNRESOLVED
    correction_reason: str = ""
    corrigendum_ref: str = ""
    validated_official_instrument: FiValidatedOfficialCorrectionInstrument | None = None

    def __post_init__(self) -> None:
        for name in (
            "work_id",
            "address",
            "source_record_id",
            "raw_manifestation_id",
            "raw_source_unit_id",
            "consolidated_manifestation_id",
            "consolidated_source_unit_id",
        ):
            value = getattr(self, name)
            if type(value) is not str or not value.strip():
                raise ValueError(f"{name} must be non-empty text")
        if type(self.raw_text) is not str or type(self.consolidated_text) is not str:
            raise TypeError("source comparison texts must be text")
        if type(self.amendment_touched) is not bool:
            raise TypeError("amendment_touched must be bool")
        if type(self.correction_kind) is not FiSourceCorrectionKind:
            raise TypeError("correction_kind must be FiSourceCorrectionKind")
        if self.validated_official_instrument is not None and type(
            self.validated_official_instrument
        ) is not FiValidatedOfficialCorrectionInstrument:
            raise TypeError(
                "validated_official_instrument must be an exact validated carrier"
            )

    @property
    def raw_witness_hash(self) -> str:
        return "sha256:" + hashlib.sha256(self.raw_text.encode("utf-8")).hexdigest()

    @property
    def consolidated_witness_hash(self) -> str:
        return "sha256:" + hashlib.sha256(self.consolidated_text.encode("utf-8")).hexdigest()


@dataclass(frozen=True, slots=True)
class FiSourceCorrectionRow:
    work_id: str
    address: str
    disposition: FiSourceUnitDisposition
    correction_kind: FiSourceCorrectionKind
    raw_witness_hash: str
    consolidated_witness_hash: str
    correction_event_id: str
    delta_id: str
    reason: str
    witness_rule_id: str = FI_SOURCE_CORRECTION_RULE_ID

    def __post_init__(self) -> None:
        if not self.work_id.strip() or not self.address.strip():
            raise ValueError("source correction row requires work/address")
        if type(self.disposition) is not FiSourceUnitDisposition:
            raise TypeError("disposition must be FiSourceUnitDisposition")
        if type(self.correction_kind) is not FiSourceCorrectionKind:
            raise TypeError("correction_kind must be FiSourceCorrectionKind")
        if not self.raw_witness_hash.startswith("sha256:") or not self.consolidated_witness_hash.startswith("sha256:"):
            raise ValueError("source correction row hashes must be sha256 witnesses")
        if len(self.reason) > 400:
            raise ValueError("source correction reason must be at most 400 characters")

    def to_dict(self) -> dict[str, str]:
        return {
            "record_type": "source_correction",
            "rule_id": self.witness_rule_id,
            "work_id": self.work_id,
            "address": self.address,
            "disposition": self.disposition.value,
            "correction_kind": self.correction_kind.value,
            "raw_witness_hash": self.raw_witness_hash,
            "consolidated_witness_hash": self.consolidated_witness_hash,
            "correction_event_id": self.correction_event_id,
            "delta_id": self.delta_id,
            "reason": self.reason,
        }


def _correction_event(comparison: FiUntouchedSourceComparison) -> CorrectionEvent | None:
    reason = comparison.correction_reason.strip() or comparison.correction_kind.value
    if comparison.correction_kind is FiSourceCorrectionKind.KEEPER_CORRECTION:
        return KeeperCorrectionEvent(
            source_record_id=comparison.source_record_id,
            old_manifestation_id=comparison.raw_manifestation_id,
            new_manifestation_id=comparison.consolidated_manifestation_id,
            old_source_unit_id=comparison.raw_source_unit_id,
            new_source_unit_id=comparison.consolidated_source_unit_id,
            reason=reason,
            legal_effect="evidence_only",
        )
    if comparison.correction_kind is FiSourceCorrectionKind.EXTRACTION_CORRECTION:
        return ExtractionCorrectionAssertion(
            manifestation_id=comparison.raw_manifestation_id,
            old_source_unit_id=comparison.raw_source_unit_id,
            new_source_unit_id=comparison.consolidated_source_unit_id,
            reason=reason,
            legal_effect="evidence_only",
        )
    if comparison.correction_kind is FiSourceCorrectionKind.OFFICIAL_CORRIGENDUM:
        instrument = comparison.validated_official_instrument
        if instrument is None:
            return None
        if (
            instrument.source_record_id != comparison.source_record_id
            or instrument.old_source_unit_id != comparison.raw_source_unit_id
            or instrument.new_source_unit_id != comparison.consolidated_source_unit_id
            or instrument.affected_work_id != comparison.work_id
            or instrument.instrument_ref != comparison.corrigendum_ref.strip()
        ):
            return None
        return OfficialCorrigendumEvent(
            source_record_id=comparison.source_record_id,
            old_source_unit_id=comparison.raw_source_unit_id,
            new_source_unit_id=comparison.consolidated_source_unit_id,
            instrument_ref=instrument.instrument_ref,
            correction_kind="text_fix",
            legal_effect="evidence_only",
            reason=(
                "validated official correction instrument observed; legal effect "
                "not computed"
            ),
        )
    return None


def _delta(comparison: FiUntouchedSourceComparison) -> SourceDeltaClassification | None:
    if comparison.raw_text == comparison.consolidated_text:
        return None
    if comparison.correction_kind is FiSourceCorrectionKind.EXTRACTION_CORRECTION:
        unit_delta = SourceUnitDelta.EXTRACTION_CHANGED
    elif comparison.correction_kind is FiSourceCorrectionKind.UNRESOLVED:
        unit_delta = SourceUnitDelta.UNCLASSIFIED
    else:
        unit_delta = SourceUnitDelta.TEXT_CHANGED
    return SourceDeltaClassification(
        source_record_id=comparison.source_record_id,
        from_manifestation_id=comparison.raw_manifestation_id,
        to_manifestation_id=comparison.consolidated_manifestation_id,
        manifestation_delta=ManifestationDelta.BYTE_CHANGED.value,
        from_source_unit_id=comparison.raw_source_unit_id,
        to_source_unit_id=comparison.consolidated_source_unit_id,
        source_unit_delta=unit_delta.value,
        recompute_scope=RecomputeScope.LEGAL_STATE.value,
        classifier_profile=FI_SOURCE_CORRECTION_RULE_ID,
    )


@dataclass(frozen=True, slots=True)
class FiSourceCorrectionCensus:
    """Named account emitted by the untouched-source census.

    ``rows``, ``events``, and ``deltas`` are distinct evidence lanes.  The
    iterator is an explicit compatibility adapter for existing inspection
    callers that unpacked the former three-field tuple.
    """

    rows: tuple[FiSourceCorrectionRow, ...]
    events: tuple[CorrectionEvent, ...]
    deltas: tuple[SourceDeltaClassification, ...]

    def __iter__(self) -> Iterator[object]:
        yield self.rows
        yield self.events
        yield self.deltas


def census_untouched_fi_units(
    comparisons: tuple[FiUntouchedSourceComparison, ...] | list[FiUntouchedSourceComparison],
) -> FiSourceCorrectionCensus:
    """Classify every supplied unit and preserve unresolved source evidence."""
    rows: list[FiSourceCorrectionRow] = []
    events: list[CorrectionEvent] = []
    deltas: list[SourceDeltaClassification] = []
    seen: set[tuple[str, str]] = set()
    for comparison in comparisons:
        if type(comparison) is not FiUntouchedSourceComparison:
            raise TypeError("FI source census comparisons must be FiUntouchedSourceComparison")
        identity = (comparison.work_id, comparison.address)
        if identity in seen:
            raise ValueError(f"duplicate FI source comparison {identity!r}")
        seen.add(identity)
        changed = comparison.raw_text != comparison.consolidated_text
        if not changed:
            disposition = FiSourceUnitDisposition.UNCHANGED
        elif comparison.amendment_touched:
            disposition = FiSourceUnitDisposition.TOUCHED_BY_AMENDMENT
        else:
            disposition = FiSourceUnitDisposition.UNTOUCHED_DIFFERENCE
        event = (
            _correction_event(comparison)
            if disposition is FiSourceUnitDisposition.UNTOUCHED_DIFFERENCE
            else None
        )
        delta = _delta(comparison) if changed else None
        if event is not None:
            events.append(event)
        if delta is not None:
            deltas.append(delta)
        reason = comparison.correction_reason.strip() or (
            "untouched source differs from consolidation"
            if disposition is FiSourceUnitDisposition.UNTOUCHED_DIFFERENCE
            else disposition.value
        )
        if (
            disposition is FiSourceUnitDisposition.UNTOUCHED_DIFFERENCE
            and comparison.correction_kind is FiSourceCorrectionKind.OFFICIAL_CORRIGENDUM
            and event is None
        ):
            reason = (
                "official correction proposal retained without a validated "
                "instrument; legal effect not computed"
            )
        rows.append(
            FiSourceCorrectionRow(
                work_id=comparison.work_id,
                address=comparison.address,
                disposition=disposition,
                correction_kind=comparison.correction_kind,
                raw_witness_hash=comparison.raw_witness_hash,
                consolidated_witness_hash=comparison.consolidated_witness_hash,
                correction_event_id=(event.correction_event_id if event is not None else ""),
                delta_id=(delta.delta_id if delta is not None else ""),
                reason=reason[:400],
            )
        )
    return FiSourceCorrectionCensus(
        rows=tuple(rows),
        events=tuple(events),
        deltas=tuple(deltas),
    )


__all__ = [
    "FI_SOURCE_CORRECTION_RULE_ID",
    "FiSourceCorrectionKind",
    "FiSourceUnitDisposition",
    "FiUntouchedSourceComparison",
    "FiSourceCorrectionRow",
    "FiValidatedOfficialCorrectionInstrument",
    "FiSourceCorrectionCensus",
    "census_untouched_fi_units",
]
