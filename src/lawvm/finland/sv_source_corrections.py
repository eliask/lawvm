"""Swedish source-quality census and typed correction lineage.

The Swedish consolidated manifestation may contain corrected wording in a unit
that no amendment ever targeted.  Such a difference is not evidence for a
replay operation.  This module keeps the raw hash and emits an append-only
correction event (when the source witness identifies one) so the comparison
floor is measurable without mutating source bytes.
"""

from __future__ import annotations

from dataclasses import dataclass
from enum import StrEnum
import hashlib
from typing import TypeAlias

from lawvm.substrate.hashes import is_sha256_identifier
from lawvm.finland.helpers import canonical_structural_address_text
from lawvm.substrate.source import (
    ExtractionCorrectionAssertion,
    KeeperCorrectionEvent,
    ManifestationDelta,
    OfficialCorrigendumEvent,
    RecomputeScope,
    SourceDeltaClassification,
    SourceUnitDelta,
)


SV_SOURCE_CORRECTION_RULE_ID = "fi.sv.source_correction_census.v1"


class SvSourceCorrectionKind(StrEnum):
    KEEPER_CORRECTION = "keeper_correction"
    EXTRACTION_CORRECTION = "extraction_correction"
    OFFICIAL_CORRIGENDUM = "official_corrigendum"
    UNRESOLVED = "unresolved"


class SvSourceUnitDisposition(StrEnum):
    UNCHANGED = "unchanged"
    TOUCHED_BY_AMENDMENT = "touched_by_amendment"
    UNTOUCHED_DIFFERENCE = "untouched_difference"


@dataclass(frozen=True, slots=True)
class SvUntouchedSourceComparison:
    """One source/consolidation unit comparison supplied by an offline census."""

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
    raw_witness_hash: str = ""
    correction_kind: SvSourceCorrectionKind = SvSourceCorrectionKind.UNRESOLVED
    correction_reason: str = ""
    corrigendum_ref: str = ""

    def __post_init__(self) -> None:
        for field_name in (
            "work_id",
            "address",
            "source_record_id",
            "raw_manifestation_id",
            "raw_source_unit_id",
            "consolidated_manifestation_id",
            "consolidated_source_unit_id",
        ):
            value = getattr(self, field_name)
            if type(value) is not str:
                raise TypeError(f"{field_name} must be text")
            if not value.strip():
                raise ValueError(f"{field_name} must be non-empty")
        for field_name in ("raw_text", "consolidated_text", "correction_reason", "corrigendum_ref"):
            if type(getattr(self, field_name)) is not str:
                raise TypeError(f"{field_name} must be text")
        if type(self.amendment_touched) is not bool:
            raise TypeError("amendment_touched must be bool")
        if type(self.correction_kind) is not SvSourceCorrectionKind:
            raise TypeError("correction_kind must be SvSourceCorrectionKind")
        if self.raw_witness_hash:
            if not is_sha256_identifier(self.raw_witness_hash):
                raise ValueError(
                    "raw_witness_hash must be a bare or sha256:-prefixed "
                    "lower-case SHA-256 identifier"
                )
            if not self.raw_witness_hash.startswith("sha256:"):
                object.__setattr__(
                    self,
                    "raw_witness_hash",
                    f"sha256:{self.raw_witness_hash}",
                )

    @property
    def raw_hash(self) -> str:
        if self.raw_witness_hash:
            return self.raw_witness_hash
        return "sha256:" + hashlib.sha256(self.raw_text.encode("utf-8")).hexdigest()


CorrectionEvent: TypeAlias = (
    KeeperCorrectionEvent | ExtractionCorrectionAssertion | OfficialCorrigendumEvent
)


@dataclass(frozen=True, slots=True)
class SvSourceCorrectionCensusRow:
    work_id: str
    address: str
    disposition: SvSourceUnitDisposition
    correction_kind: SvSourceCorrectionKind
    raw_witness_hash: str
    corrected_text_hash: str
    correction_event_id: str
    reason: str
    witness_rule_id: str = SV_SOURCE_CORRECTION_RULE_ID

    def __post_init__(self) -> None:
        for field_name in (
            "work_id",
            "address",
            "raw_witness_hash",
            "corrected_text_hash",
            "correction_event_id",
            "reason",
            "witness_rule_id",
        ):
            if type(getattr(self, field_name)) is not str:
                raise TypeError(f"{field_name} must be text")
        if not self.work_id.strip() or not self.address.strip():
            raise ValueError("source correction census row requires work/address")
        canonical_address = canonical_structural_address_text(self.address)
        if canonical_address != self.address:
            raise ValueError(
                "source correction census address must use canonical structural "
                f"labels; got {self.address!r}, expected {canonical_address!r}"
            )
        if type(self.disposition) is not SvSourceUnitDisposition:
            raise TypeError("disposition must be SvSourceUnitDisposition")
        if type(self.correction_kind) is not SvSourceCorrectionKind:
            raise TypeError("correction_kind must be SvSourceCorrectionKind")
        for field_name in ("raw_witness_hash", "corrected_text_hash"):
            value = getattr(self, field_name)
            if not is_sha256_identifier(value) or not value.startswith("sha256:"):
                raise ValueError(
                    f"{field_name} must be a sha256:-prefixed lower-case "
                    "SHA-256 witness"
                )
        if len(self.reason) > 400:
            raise ValueError("reason must be at most 400 characters")

    def to_dict(self) -> dict[str, str]:
        return {
            "rule_id": self.witness_rule_id,
            "work_id": self.work_id,
            "address": self.address,
            "disposition": self.disposition.value,
            "correction_kind": self.correction_kind.value,
            "raw_witness_hash": self.raw_witness_hash,
            "corrected_text_hash": self.corrected_text_hash,
            "correction_event_id": self.correction_event_id,
            "reason": self.reason,
        }


def _delta(comparison: SvUntouchedSourceComparison) -> SourceDeltaClassification | None:
    """Classify a changed source unit without granting replay authority."""

    if comparison.raw_text == comparison.consolidated_text:
        return None
    if comparison.correction_kind is SvSourceCorrectionKind.EXTRACTION_CORRECTION:
        unit_delta = SourceUnitDelta.EXTRACTION_CHANGED
    elif comparison.correction_kind is SvSourceCorrectionKind.UNRESOLVED:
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
        classifier_profile=SV_SOURCE_CORRECTION_RULE_ID,
    )


@dataclass(frozen=True, slots=True)
class SvSourceCorrectionCensus:
    """Named source-quality account for the Swedish manifestation lane.

    The three lanes are deliberately separate: correction events explain a
    reviewed source relationship, deltas explain what would require source
    recomputation, and rows account for every supplied comparison.  None of
    them mutates source bytes or authorises replay.
    """

    rows: tuple[SvSourceCorrectionCensusRow, ...]
    events: tuple[CorrectionEvent, ...]
    deltas: tuple[SourceDeltaClassification, ...]


def _text_hash(text: str) -> str:
    return "sha256:" + hashlib.sha256(text.encode("utf-8")).hexdigest()


def _correction_event(
    comparison: SvUntouchedSourceComparison,
) -> CorrectionEvent | None:
    kind = comparison.correction_kind
    reason = comparison.correction_reason.strip() or kind.value
    if kind is SvSourceCorrectionKind.KEEPER_CORRECTION:
        return KeeperCorrectionEvent(
            source_record_id=comparison.source_record_id,
            old_manifestation_id=comparison.raw_manifestation_id,
            new_manifestation_id=comparison.consolidated_manifestation_id,
            old_source_unit_id=comparison.raw_source_unit_id,
            new_source_unit_id=comparison.consolidated_source_unit_id,
            reason=reason,
            legal_effect="evidence_only",
        )
    if kind is SvSourceCorrectionKind.EXTRACTION_CORRECTION:
        return ExtractionCorrectionAssertion(
            manifestation_id=comparison.raw_manifestation_id,
            old_source_unit_id=comparison.raw_source_unit_id,
            new_source_unit_id=comparison.consolidated_source_unit_id,
            reason=reason,
            legal_effect="evidence_only",
        )
    if kind is SvSourceCorrectionKind.OFFICIAL_CORRIGENDUM:
        if not comparison.corrigendum_ref.strip():
            return None
        return OfficialCorrigendumEvent(
            source_record_id=comparison.source_record_id,
            old_source_unit_id=comparison.raw_source_unit_id,
            new_source_unit_id=comparison.consolidated_source_unit_id,
            instrument_ref=comparison.corrigendum_ref,
            correction_kind="text_fix",
            legal_effect="relates_back",
            reason=reason,
        )
    return None


def census_untouched_sv_units(
    comparisons: tuple[SvUntouchedSourceComparison, ...] | list[SvUntouchedSourceComparison],
) -> SvSourceCorrectionCensus:
    """Classify every supplied unit and retain all non-replay correction evidence.

    A unit is a source-quality candidate only when ``amendment_touched`` is
    false and the raw/consolidated text differs.  An unlabelled candidate stays
    ``UNRESOLVED`` and has no event; the absence of an event is therefore an
    explicit unresolved source finding, never a silent spelling repair.
    """

    rows: list[SvSourceCorrectionCensusRow] = []
    events: list[CorrectionEvent] = []
    deltas: list[SourceDeltaClassification] = []
    seen: set[tuple[str, str]] = set()
    for comparison in comparisons:
        if type(comparison) is not SvUntouchedSourceComparison:
            raise TypeError("census comparisons must be SvUntouchedSourceComparison")
        identity = (comparison.work_id, comparison.address)
        if identity in seen:
            raise ValueError(f"duplicate SV source comparison {identity!r}")
        seen.add(identity)
        changed = comparison.raw_text != comparison.consolidated_text
        if not changed:
            disposition = SvSourceUnitDisposition.UNCHANGED
            kind = SvSourceCorrectionKind.UNRESOLVED
        elif comparison.amendment_touched:
            disposition = SvSourceUnitDisposition.TOUCHED_BY_AMENDMENT
            # A source-correction claim cannot explain a unit that the typed
            # amendment account already owns.  Keep the difference visible,
            # but do not project the unverified claim into the census kind.
            kind = SvSourceCorrectionKind.UNRESOLVED
        else:
            disposition = SvSourceUnitDisposition.UNTOUCHED_DIFFERENCE
            kind = comparison.correction_kind
        event = _correction_event(comparison) if disposition is SvSourceUnitDisposition.UNTOUCHED_DIFFERENCE else None
        delta = _delta(comparison) if changed else None
        if event is not None:
            events.append(event)
        if delta is not None:
            deltas.append(delta)
        rows.append(
            SvSourceCorrectionCensusRow(
                work_id=comparison.work_id,
                address=comparison.address,
                disposition=disposition,
                correction_kind=kind,
                raw_witness_hash=comparison.raw_hash,
                corrected_text_hash=_text_hash(comparison.consolidated_text),
                correction_event_id=(event.correction_event_id if event is not None else ""),
                reason=(
                    comparison.correction_reason.strip()
                    or ("untouched source differs from consolidation" if disposition is SvSourceUnitDisposition.UNTOUCHED_DIFFERENCE else disposition.value)
                ),
            )
        )
    return SvSourceCorrectionCensus(
        rows=tuple(rows),
        events=tuple(events),
        deltas=tuple(deltas),
    )


__all__ = [
    "SV_SOURCE_CORRECTION_RULE_ID",
    "SvSourceCorrectionKind",
    "SvSourceUnitDisposition",
    "SvUntouchedSourceComparison",
    "SvSourceCorrectionCensusRow",
    "SvSourceCorrectionCensus",
    "census_untouched_sv_units",
]
