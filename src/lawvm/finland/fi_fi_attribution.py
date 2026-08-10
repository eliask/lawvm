"""Typed, evidence-only FI–FI structural comparison ledger.

This module is the first accounting waist for the FI–FI divergence plan.  It
consumes the live typed structural comparison produced by
``lawvm.tools.structural_review`` and emits one statute row plus one row for
every semantic diff event.  It deliberately does not infer a replay operation,
alter either side, or promote an attribution into execution authority.

The JSON projection is re-derivable from the typed rows.  Unknown evidence is
kept as ``UNCLASSIFIED`` rather than being made to fit an existing cause.
"""

from __future__ import annotations

import argparse
import csv
from collections import Counter
from concurrent.futures import ProcessPoolExecutor, ThreadPoolExecutor, as_completed
from dataclasses import dataclass
from enum import StrEnum
import hashlib
import json
import multiprocessing as mp
from pathlib import Path
import re
from typing import Any, Iterable, Mapping, Sequence, cast

from rapidfuzz.distance import Indel

from lawvm.core.ctsf import (
    CTSFElisionWitness,
    CTSFNode,
    CTSFResidual,
    collect_elisions,
    to_ctsf,
)
from lawvm.core.agreement_residual import AgreementResidualFamily
from lawvm.core.ctsf_residual_report import CTSFResidualReport, residual_set_report
from lawvm.core.ctsf_state_index import StateIndex, StateIndexResidual
from lawvm.core.regex_safety import compile_classifier_regex
from lawvm.finland.consolidated_artifacts import ConsolidatedArtifactSelector
from lawvm.semantic.model import SemanticDiffEvent, SemanticPath
from lawvm.tools.structural_review import StructuralSectionComparison


FI_FI_ATTRIBUTION_RULE_ID = "fi.fi.difference_attribution.v1"
FI_FI_EXPORT_VERSION = "fi-fi-ledger-v1"

_NEGATION_SALIENCE_RE = compile_classifier_regex(
    r"\b(?:ei|eikä|ainoastaan|vain|kielletty|kielletään|ilman)\b",
    classifier_id="fi.fi.salience.negation_prefilter",
)
_QUANTITY_SALIENCE_RE = compile_classifier_regex(
    r"\b\d{1,9}\b",
    classifier_id="fi.fi.salience.quantity_prefilter",
)
_DATE_SALIENCE_RE = compile_classifier_regex(
    r"\b\d{1,2}\.\d{1,2}\.\d{2,4}\b|\b\d{4}-\d{2}-\d{2}\b",
    classifier_id="fi.fi.salience.date_prefilter",
)
_MODALITY_SALIENCE_RE = compile_classifier_regex(
    r"\b(?:saa|on oikeus|tulee|on velvollinen|voidaan|on noudatettava)\b",
    flags=re.IGNORECASE,
    classifier_id="fi.fi.salience.modality_prefilter",
)


class FiFiCause(StrEnum):
    """Closed, comparison-only FI–FI attribution vocabulary."""

    AGREEMENT = "AGREEMENT"
    REPRESENTATION_ONLY = "REPRESENTATION_ONLY"
    ORACLE_EDITORIAL_PATHOLOGY = "ORACLE_EDITORIAL_PATHOLOGY"
    SOURCE_FOOTING_GAP = "SOURCE_FOOTING_GAP"
    TEMPORAL_MISMATCH = "TEMPORAL_MISMATCH"
    STATE_INDEX = "STATE_INDEX"
    CNF_UNSUPPORTED = "CNF_UNSUPPORTED"
    REPLAY_BUG = "REPLAY_BUG"
    UNCLASSIFIED = "UNCLASSIFIED"


_CAUSE_TO_FAMILY: dict[FiFiCause, AgreementResidualFamily] = {
    FiFiCause.AGREEMENT: "agreement",
    FiFiCause.REPRESENTATION_ONLY: "topology_granularity_mismatch",
    FiFiCause.ORACLE_EDITORIAL_PATHOLOGY: "oracle_editorial_pathology",
    FiFiCause.SOURCE_FOOTING_GAP: "source_footing_gap",
    FiFiCause.TEMPORAL_MISMATCH: "temporal_mismatch",
    FiFiCause.STATE_INDEX: "temporal_mismatch",
    FiFiCause.CNF_UNSUPPORTED: "accepted_non_executable_frontier",
    FiFiCause.REPLAY_BUG: "replay_bug",
    FiFiCause.UNCLASSIFIED: "unknown",
}


class FiFiStatuteStatus(StrEnum):
    AGREEMENT = "AGREEMENT"
    DIVERGENCE = "DIVERGENCE"
    ORACLE_CONTENT_ABSENT = "ORACLE_CONTENT_ABSENT"
    NO_COMPARABLE_SECTIONS = "NO_COMPARABLE_SECTIONS"
    ERROR = "ERROR"


@dataclass(frozen=True, slots=True)
class FiFiStateCoordinate:
    """The state-selection witness carried into a FI–FI row."""

    mode: str
    selector_mode: str
    as_of: str = ""
    oracle_cutoff: str = ""
    oracle_version_amendment_id: str = ""
    oracle_version_tag: str = ""
    source_bundle_version_id: str = ""
    prior_history_status: str = ""

    def to_dict(self) -> dict[str, str]:
        return {
            "mode": self.mode,
            "selector_mode": self.selector_mode,
            "as_of": self.as_of,
            "oracle_cutoff": self.oracle_cutoff,
            "oracle_version_amendment_id": self.oracle_version_amendment_id,
            "oracle_version_tag": self.oracle_version_tag,
            "source_bundle_version_id": self.source_bundle_version_id,
            "prior_history_status": self.prior_history_status,
        }


@dataclass(frozen=True, slots=True)
class FiFiEventRow:
    """One semantic event with raw and CTSF evidence.

    ``ctsf_edit_mass`` is a section-level canonical residual mass.  It is
    intentionally not presented as a per-event legal edit: CTSF v0 owns the
    whole structural section, while event attribution remains a diagnostic
    witness.  ``cause`` is descriptive only and cannot authorize replay.
    Identical semantic events produced by duplicate source labels are carried
    once with ``occurrence_count`` rather than being assigned positional IDs;
    the multiplicity keeps the input-event account total without pretending
    that indistinguishable duplicate nodes have intrinsic identity.
    """

    event_id: str
    statute_id: str
    section_key: str
    event_kind: str
    oracle_diagnosis: str
    semantic_path: tuple[str, ...]
    match_basis: str
    unit_kind: str
    unit_label: str
    facet_kind: str
    left_text: str
    right_text: str
    raw_edit_mass: int
    ctsf_edit_mass: int | None
    section_ctsf_equal: bool | None
    commensurable: bool
    ctsf_verdict: tuple[tuple[str, int], ...]
    replay_ctsf_residuals: tuple[CTSFResidual, ...]
    oracle_ctsf_residuals: tuple[CTSFResidual, ...]
    replay_ctsf_elisions: tuple[CTSFElisionWitness, ...]
    oracle_ctsf_elisions: tuple[CTSFElisionWitness, ...]
    state_index_residuals: tuple[StateIndexResidual, ...]
    cause: FiFiCause
    agreement_family: AgreementResidualFamily
    coordinate: FiFiStateCoordinate
    replay_manifestation_id: str = ""
    oracle_manifestation_id: str = ""
    source_bundle_version_id: str = ""
    account_head: str = ""
    operation_occurrence_id: str = ""
    operation_terminal_status: str = ""
    finding_ids: tuple[str, ...] = ()
    migration_ids: tuple[str, ...] = ()
    first_divergent_transition_id: str = ""
    oracle_adjudication_id: str = ""
    adjudication_status: str = ""
    adjudication_detail: str = ""
    missing_proofs: tuple[str, ...] = (
        "source_manifestation_join",
        "operation_receipt_join",
        "first_divergent_transition",
    )
    owner_phase: str = "fi.fi.compare.attribute"
    safe_default: str = "preserve_residual_without_replay_mutation"
    legal_salience_flags: tuple[str, ...] = ()
    exact_text_relayout: bool = False
    amb_alternate_match: bool = False
    seg_displacement_match: bool = False
    occurrence_count: int = 1
    witness_rule_id: str = FI_FI_ATTRIBUTION_RULE_ID

    def __post_init__(self) -> None:
        if not self.event_id or not self.statute_id or not self.section_key:
            raise ValueError("FI-FI event identity fields must be non-empty")
        if self.raw_edit_mass < 0 or (
            self.ctsf_edit_mass is not None and self.ctsf_edit_mass < 0
        ):
            raise ValueError("FI-FI edit masses must be non-negative")
        if self.occurrence_count < 1:
            raise ValueError("FI-FI event occurrence_count must be positive")
        if not isinstance(self.cause, FiFiCause):
            raise TypeError("cause must be FiFiCause")
        if not isinstance(self.coordinate, FiFiStateCoordinate):
            raise TypeError("coordinate must be FiFiStateCoordinate")
        if self.agreement_family != _CAUSE_TO_FAMILY[self.cause]:
            raise ValueError(
                "agreement_family must be the existing AgreementResidual projection "
                f"for {self.cause.value}: expected {_CAUSE_TO_FAMILY[self.cause]!r}"
            )

    def to_dict(self) -> dict[str, Any]:
        return {
            "record_type": "event",
            "rule_id": self.witness_rule_id,
            "event_id": self.event_id,
            "statute_id": self.statute_id,
            "section_key": self.section_key,
            "event_kind": self.event_kind,
            "oracle_diagnosis": self.oracle_diagnosis,
            "semantic_path": list(self.semantic_path),
            "match_basis": self.match_basis,
            "unit_kind": self.unit_kind,
            "unit_label": self.unit_label,
            "facet_kind": self.facet_kind,
            "left_text": self.left_text,
            "right_text": self.right_text,
            "raw_edit_mass": self.raw_edit_mass,
            "ctsf_edit_mass": self.ctsf_edit_mass,
            "section_ctsf_equal": self.section_ctsf_equal,
            "commensurable": self.commensurable,
            "ctsf_verdict": dict(self.ctsf_verdict),
            "replay_ctsf_residuals": [r.to_dict() for r in self.replay_ctsf_residuals],
            "oracle_ctsf_residuals": [r.to_dict() for r in self.oracle_ctsf_residuals],
            "replay_ctsf_elisions": [e.to_dict() for e in self.replay_ctsf_elisions],
            "oracle_ctsf_elisions": [e.to_dict() for e in self.oracle_ctsf_elisions],
            "state_index_residuals": [r.to_dict() for r in self.state_index_residuals],
            "cause": self.cause.value,
            "agreement_family": self.agreement_family,
            "coordinate": self.coordinate.to_dict(),
            "replay_manifestation_id": self.replay_manifestation_id,
            "oracle_manifestation_id": self.oracle_manifestation_id,
            "source_bundle_version_id": self.source_bundle_version_id,
            "account_head": self.account_head,
            "operation_occurrence_id": self.operation_occurrence_id,
            "operation_terminal_status": self.operation_terminal_status,
            "finding_ids": list(self.finding_ids),
            "migration_ids": list(self.migration_ids),
            "first_divergent_transition_id": self.first_divergent_transition_id,
            "oracle_adjudication_id": self.oracle_adjudication_id,
            "adjudication_status": self.adjudication_status,
            "adjudication_detail": self.adjudication_detail,
            "missing_proofs": list(self.missing_proofs),
            "owner_phase": self.owner_phase,
            "safe_default": self.safe_default,
            "legal_salience_flags": list(self.legal_salience_flags),
            "exact_text_relayout": self.exact_text_relayout,
            "amb_alternate_match": self.amb_alternate_match,
            "seg_displacement_match": self.seg_displacement_match,
            "occurrence_count": self.occurrence_count,
        }


@dataclass(frozen=True, slots=True)
class FiFiStatuteRow:
    """One total-accounting row for every requested FI statute."""

    statute_id: str
    status: FiFiStatuteStatus
    section_count: int
    event_count: int
    coordinate: FiFiStateCoordinate
    error_code: str = ""
    error_detail: str = ""

    def __post_init__(self) -> None:
        if not self.statute_id:
            raise ValueError("statute_id must be non-empty")
        if self.section_count < 0 or self.event_count < 0:
            raise ValueError("section and event counts must be non-negative")
        if not isinstance(self.status, FiFiStatuteStatus):
            raise TypeError("status must be FiFiStatuteStatus")
        if not isinstance(self.coordinate, FiFiStateCoordinate):
            raise TypeError("coordinate must be FiFiStateCoordinate")

    def to_dict(self) -> dict[str, Any]:
        return {
            "record_type": "statute",
            "rule_id": FI_FI_ATTRIBUTION_RULE_ID,
            "statute_id": self.statute_id,
            "status": self.status.value,
            "section_count": self.section_count,
            "event_count": self.event_count,
            "coordinate": self.coordinate.to_dict(),
            "error_code": self.error_code,
            "error_detail": self.error_detail,
        }


@dataclass(frozen=True, slots=True)
class _FiFiStatuteWorkRequest:
    """Pickle-safe request for one isolated FI-FI comparison worker."""

    statute_id: str
    mode: str
    oracle_selector_mode: str
    as_of: str | None


@dataclass(frozen=True, slots=True)
class _FiFiStatuteWorkResult:
    """Total result of one statute comparison, including its residual row."""

    statute_row: FiFiStatuteRow
    event_rows: tuple[FiFiEventRow, ...]


@dataclass(frozen=True, slots=True)
class FiFiCorpusLedger:
    """Complete FI–FI ledger with explicit conservation checks."""

    statute_rows: tuple[FiFiStatuteRow, ...]
    event_rows: tuple[FiFiEventRow, ...]
    expected_statute_ids: tuple[str, ...]
    source: str = "data/finland/bench_corpus.csv"
    export_version: str = FI_FI_EXPORT_VERSION

    def validate(self) -> None:
        expected = tuple(self.expected_statute_ids)
        if len(set(expected)) != len(expected):
            raise ValueError("FI-FI expected statute ids contain duplicates")
        actual = tuple(row.statute_id for row in self.statute_rows)
        if set(actual) != set(expected) or len(actual) != len(expected):
            missing = sorted(set(expected) - set(actual))
            extra = sorted(set(actual) - set(expected))
            raise ValueError(
                f"FI-FI statute conservation failure: missing={missing[:5]} extra={extra[:5]}"
            )
        known = set(expected)
        unknown_events = sorted({row.statute_id for row in self.event_rows} - known)
        if unknown_events:
            raise ValueError(f"FI-FI event rows reference unknown statutes: {unknown_events[:5]}")
        event_ids = [row.event_id for row in self.event_rows]
        duplicate_event_ids = sorted(
            event_id for event_id, count in Counter(event_ids).items() if count > 1
        )
        if duplicate_event_ids:
            raise ValueError(
                "FI-FI event identity conservation failure: duplicate event ids "
                f"{duplicate_event_ids[:5]}"
            )
        count_by_statute = Counter()
        for row in self.event_rows:
            count_by_statute[row.statute_id] += row.occurrence_count
        for row in self.statute_rows:
            if count_by_statute[row.statute_id] != row.event_count:
                raise ValueError(
                    f"FI-FI event conservation failure for {row.statute_id}: "
                    f"row={row.event_count} actual={count_by_statute[row.statute_id]}"
                )

    def summary(self) -> dict[str, Any]:
        self.validate()
        section_masses: dict[tuple[str, str], int] = {}
        for row in self.event_rows:
            if row.ctsf_edit_mass is not None:
                section_masses[(row.statute_id, row.section_key)] = row.ctsf_edit_mass
        return {
            "export_version": self.export_version,
            "source": self.source,
            "statute_count": len(self.statute_rows),
            "event_count": sum(row.occurrence_count for row in self.event_rows),
            "event_row_count": len(self.event_rows),
            "statute_status_counts": dict(
                Counter(row.status.value for row in self.statute_rows)
            ),
            "cause_counts": dict(Counter(row.cause.value for row in self.event_rows)),
            "agreement_family_counts": dict(
                Counter(row.agreement_family for row in self.event_rows)
            ),
            "event_kind_counts": dict(Counter(row.event_kind for row in self.event_rows)),
            "match_basis_counts": dict(Counter(row.match_basis for row in self.event_rows)),
            "commensurability_counts": dict(
                Counter(
                    "commensurable" if row.commensurable else "non_commensurable"
                    for row in self.event_rows
                )
            ),
            "ctsf_verdict_counts": dict(
                Counter(
                    verdict
                    for row in self.event_rows
                    for verdict, count in row.ctsf_verdict
                    for _ in range(count)
                )
            ),
            "legal_salience_counts": dict(
                Counter(
                    flag
                    for row in self.event_rows
                    for flag in row.legal_salience_flags
                )
            ),
            "adjudication_status_counts": dict(
                Counter(row.adjudication_status or "unjoined" for row in self.event_rows)
            ),
            "unresolved_event_count": sum(
                row.cause is FiFiCause.UNCLASSIFIED for row in self.event_rows
            ),
            "replay_attributable_event_count": sum(
                row.cause is FiFiCause.REPLAY_BUG for row in self.event_rows
            ),
            "replay_attributable_edit_mass": sum(
                row.raw_edit_mass
                for row in self.event_rows
                if row.cause is FiFiCause.REPLAY_BUG
            ),
            "exact_text_relayout_event_count": sum(
                row.exact_text_relayout for row in self.event_rows
            ),
            "ambiguous_alternate_event_count": sum(
                row.amb_alternate_match for row in self.event_rows
            ),
            "segmentation_displacement_event_count": sum(
                row.seg_displacement_match for row in self.event_rows
            ),
            "raw_edit_mass": sum(row.raw_edit_mass for row in self.event_rows),
            # Event rows repeat the section-level CTSF mass by design; sum one
            # witness per divergent section so the summary is not inflated by
            # event fan-out.
            "ctsf_edit_mass": sum(section_masses.values()),
        }

    def records(self) -> tuple[dict[str, Any], ...]:
        self.validate()
        return tuple(
            [row.to_dict() for row in self.statute_rows]
            + [row.to_dict() for row in self.event_rows]
        )


def _event_value(event: SemanticDiffEvent, field: str) -> str:
    value = getattr(event, field, "")
    return str(value) if value is not None else ""


def _event_path(event: SemanticDiffEvent) -> tuple[str, ...]:
    path = event.semantic_path
    if isinstance(path, SemanticPath):
        return tuple(path.to_tokens())
    return tuple(str(part) for part in path)


def _surface_salience_flags(left_text: str, right_text: str) -> tuple[str, ...]:
    """Return prioritization hints only; these predicates never classify cause."""
    text = f"{left_text}\n{right_text}"
    flags: list[str] = []
    if _NEGATION_SALIENCE_RE.search(text):
        flags.append("negation_candidate")
    if _QUANTITY_SALIENCE_RE.search(text):
        flags.append("quantity_candidate")
    if _DATE_SALIENCE_RE.search(text):
        flags.append("date_candidate")
    if _MODALITY_SALIENCE_RE.search(text):
        flags.append("modality_candidate")
    return tuple(flags)


def _event_id(statute_id: str, section_key: str, event: SemanticDiffEvent) -> str:
    payload = {
        "rule_id": FI_FI_ATTRIBUTION_RULE_ID,
        "statute_id": statute_id,
        "section_key": section_key,
        "kind": _event_value(event, "kind"),
        "path": list(_event_path(event)),
        "match_basis": _event_value(event, "match_basis"),
        "unit_kind": _event_value(event, "unit_kind"),
        "unit_label": _event_value(event, "unit_label"),
        "facet_kind": _event_value(event, "facet_kind"),
        "left_text": _event_value(event, "left_text"),
        "right_text": _event_value(event, "right_text"),
    }
    digest = hashlib.sha256(
        json.dumps(payload, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode()
    ).hexdigest()
    return f"fi-fi-event:{digest[:32]}"


def _ctsf_serialized_mass(left: CTSFNode | None, right: CTSFNode | None) -> int | None:
    if left is None and right is None:
        return 0
    left_text = json.dumps(left.to_dict() if left is not None else {}, ensure_ascii=False, sort_keys=True)
    right_text = json.dumps(right.to_dict() if right is not None else {}, ensure_ascii=False, sort_keys=True)
    return int(Indel.distance(left_text, right_text))


def _coordinate(
    *,
    mode: str,
    selector_mode: str,
    as_of: str | None,
    oracle_cutoff: str = "",
    oracle_version_amendment_id: str = "",
    oracle_version_tag: str = "",
    source_bundle_version_id: str = "",
    prior_history_status: str = "",
) -> FiFiStateCoordinate:
    return FiFiStateCoordinate(
        mode=mode,
        selector_mode=selector_mode,
        as_of=as_of or "",
        oracle_cutoff=oracle_cutoff,
        oracle_version_amendment_id=oracle_version_amendment_id,
        oracle_version_tag=oracle_version_tag,
        source_bundle_version_id=source_bundle_version_id,
        prior_history_status=prior_history_status,
    )


def _state_indexes(
    *,
    coordinate: FiFiStateCoordinate,
    comparison: StructuralSectionComparison,
) -> tuple[StateIndex, StateIndex]:
    """Build only coordinates we can prove from the selected artifacts."""
    oracle_selection = (
        comparison.amb_witness if comparison.amb_alternate_match else None
    )
    return (
        StateIndex(as_of=coordinate.as_of or None),
        StateIndex(
            as_of=coordinate.oracle_cutoff or None,
            version_amendment_id=coordinate.oracle_version_amendment_id or None,
            version_selection=oracle_selection,
        ),
    )


def _classify_event(
    event: SemanticDiffEvent,
    *,
    comparison: StructuralSectionComparison,
    report: CTSFResidualReport,
) -> FiFiCause:
    """Conservative evidence classification; never infer a replay bug."""
    if report.state_index_residuals:
        return FiFiCause.STATE_INDEX
    if comparison.exact_text_relayout or comparison.seg_displacement_match:
        return FiFiCause.REPRESENTATION_ONLY
    if comparison.amb_alternate_match:
        return FiFiCause.TEMPORAL_MISMATCH
    if event.kind == "editorial_repeal_notice":
        return FiFiCause.REPRESENTATION_ONLY
    if report.verdict.get("cnf_unsupported", 0):
        return FiFiCause.CNF_UNSUPPORTED
    if report.ctsf_equal is True:
        return FiFiCause.REPRESENTATION_ONLY
    return FiFiCause.UNCLASSIFIED


def attribute_fi_fi_comparisons(
    statute_id: str,
    comparisons: Mapping[str, StructuralSectionComparison],
    *,
    coordinate: FiFiStateCoordinate,
) -> tuple[FiFiStatuteRow, tuple[FiFiEventRow, ...]]:
    """Attribute one typed row per comparison event for a statute."""
    events: list[FiFiEventRow] = []
    for section_key in sorted(comparisons):
        comparison = comparisons[section_key]
        replay_ctsf = to_ctsf(comparison.replay) if comparison.replay is not None else None
        oracle_ctsf = to_ctsf(comparison.oracle) if comparison.oracle is not None else None
        replay_index, oracle_index = _state_indexes(
            coordinate=coordinate,
            comparison=comparison,
        )
        report = residual_set_report(
            comparison.replay,
            comparison.oracle,
            sid=f"{statute_id}:{section_key}",
            replay_index=replay_index,
            oracle_index=oracle_index,
        )
        ctsf_mass = _ctsf_serialized_mass(replay_ctsf, oracle_ctsf)
        verdict = tuple(sorted(report.verdict.items()))
        # Duplicate labels can make the structural comparator emit the same
        # typed event twice.  Keep the event's semantic fingerprint stable and
        # carry the duplicate multiplicity explicitly instead of minting an
        # ordinal/positional identity for indistinguishable nodes.
        event_groups: dict[str, tuple[SemanticDiffEvent, int]] = {}
        for event in comparison.events:
            fingerprint = _event_id(statute_id, section_key, event)
            prior = event_groups.get(fingerprint)
            if prior is None:
                event_groups[fingerprint] = (event, 1)
            else:
                event_groups[fingerprint] = (prior[0], prior[1] + 1)
        for fingerprint, (event, occurrence_count) in event_groups.items():
            left_text = _event_value(event, "left_text")
            right_text = _event_value(event, "right_text")
            events.append(
                FiFiEventRow(
                    event_id=fingerprint,
                    statute_id=statute_id,
                    section_key=section_key,
                    event_kind=_event_value(event, "kind") or "unknown",
                    oracle_diagnosis=_event_value(event, "oracle_diagnosis"),
                    semantic_path=_event_path(event),
                    match_basis=_event_value(event, "match_basis"),
                    unit_kind=_event_value(event, "unit_kind"),
                    unit_label=_event_value(event, "unit_label"),
                    facet_kind=_event_value(event, "facet_kind"),
                    left_text=left_text,
                    right_text=right_text,
                    raw_edit_mass=int(Indel.distance(left_text, right_text)),
                    ctsf_edit_mass=ctsf_mass,
                    section_ctsf_equal=report.ctsf_equal,
                    commensurable=report.commensurable,
                    ctsf_verdict=verdict,
                    replay_ctsf_residuals=report.replay_cnf_residuals,
                    oracle_ctsf_residuals=report.oracle_cnf_residuals,
                    replay_ctsf_elisions=collect_elisions(replay_ctsf)
                    if replay_ctsf is not None
                    else (),
                    oracle_ctsf_elisions=collect_elisions(oracle_ctsf)
                    if oracle_ctsf is not None
                    else (),
                    state_index_residuals=report.state_index_residuals,
                    cause=(cause := _classify_event(event, comparison=comparison, report=report)),
                    agreement_family=_CAUSE_TO_FAMILY[cause],
                    coordinate=coordinate,
                    exact_text_relayout=comparison.exact_text_relayout,
                    amb_alternate_match=comparison.amb_alternate_match,
                    seg_displacement_match=comparison.seg_displacement_match,
                    legal_salience_flags=_surface_salience_flags(left_text, right_text),
                    occurrence_count=occurrence_count,
                )
            )
    status = FiFiStatuteStatus.DIVERGENCE if events else FiFiStatuteStatus.AGREEMENT
    return (
        FiFiStatuteRow(
            statute_id=statute_id,
            status=status,
            section_count=len(comparisons),
            event_count=sum(event.occurrence_count for event in events),
            coordinate=coordinate,
        ),
        tuple(events),
    )


def _parse_ids_file(path: Path) -> list[str]:
    """Read CSV/line-list ids or the compact structural-review projection."""
    ids: list[str] = []
    seen: set[str] = set()
    for line in path.read_text(encoding="utf-8").splitlines():
        stripped = line.strip()
        sid = ""
        if stripped.startswith("=== "):
            sid = stripped[4:].split(" — ", 1)[0].strip()
        elif "," in stripped and not stripped.startswith("#"):
            row = next(csv.reader([stripped]))
            sid = row[-1].strip() if row else ""
        elif stripped and not stripped.startswith("#"):
            sid = stripped
        if sid and sid not in seen:
            seen.add(sid)
            ids.append(sid)
    return ids


def default_fi_fi_statute_ids() -> tuple[str, ...]:
    """Return the 3,546-row FI-FI bench corpus, not the Swedish lane."""
    path = Path(__file__).resolve().parents[3] / "data" / "finland" / "bench_corpus.csv"
    if not path.exists():
        raise FileNotFoundError(f"FI-FI corpus source is missing: {path}")
    return tuple(_parse_ids_file(path))


def _selected_coordinate(
    statute_id: str,
    *,
    corpus: Any,
    selector: ConsolidatedArtifactSelector,
    mode: str,
    as_of: str | None,
) -> FiFiStateCoordinate:
    from lawvm.finland.corpus import get_consolidated_oracle_inspection

    inspection = get_consolidated_oracle_inspection(
        statute_id,
        corpus=corpus,
        selector=selector,
        lang="fin",
    )
    cutoff = inspection.cutoff_date.isoformat() if inspection.cutoff_date else ""
    return _coordinate(
        mode=mode,
        selector_mode=inspection.selector_mode or selector.mode.value,
        as_of=as_of,
        oracle_cutoff=cutoff,
        oracle_version_amendment_id=inspection.oracle_version_amendment_id,
        oracle_version_tag=inspection.version_tag,
    )


def _build_fi_fi_statute_result(
    statute_id: str,
    *,
    corpus: Any,
    mode: str,
    oracle_selector_mode: str,
    as_of: str | None,
) -> _FiFiStatuteWorkResult:
    """Build one statute's typed result without dropping any failure lane."""

    from lawvm.tools.structural_review import (
        _selector_from_mode,
        compute_statute_section_comparisons,
    )

    selector = _selector_from_mode(oracle_selector_mode)
    try:
        # The comparator resolves the selected oracle internally.  Its cached
        # inspection is cheap to reuse here and gives every row the actual
        # cutoff/version witness instead of an invented default.
        try:
            coordinate = _selected_coordinate(
                statute_id,
                corpus=corpus,
                selector=selector,
                mode=mode,
                as_of=as_of,
            )
        except (OSError, RuntimeError, ValueError, LookupError, TypeError):
            # Metadata absence is an explicit unknown coordinate; it must not
            # turn a comparison into an omitted statute.
            coordinate = _coordinate(
                mode=mode,
                selector_mode=selector.mode.value,
                as_of=as_of,
            )
        comparisons, oracle_content_absent = compute_statute_section_comparisons(
            statute_id,
            corpus=corpus,
            mode=mode,
            oracle_selector_mode=oracle_selector_mode,
            oracle_selector=selector,
            as_of=as_of,
            lang="fin",
        )
        if oracle_content_absent:
            return _FiFiStatuteWorkResult(
                statute_row=FiFiStatuteRow(
                    statute_id=statute_id,
                    status=FiFiStatuteStatus.ORACLE_CONTENT_ABSENT,
                    section_count=0,
                    event_count=0,
                    coordinate=coordinate,
                ),
                event_rows=(),
            )
        if not comparisons:
            return _FiFiStatuteWorkResult(
                statute_row=FiFiStatuteRow(
                    statute_id=statute_id,
                    status=FiFiStatuteStatus.NO_COMPARABLE_SECTIONS,
                    section_count=0,
                    event_count=0,
                    coordinate=coordinate,
                ),
                event_rows=(),
            )
        row, event_rows = attribute_fi_fi_comparisons(
            statute_id,
            comparisons,
            coordinate=coordinate,
        )
        return _FiFiStatuteWorkResult(statute_row=row, event_rows=event_rows)
    except (OSError, RuntimeError, ValueError, LookupError, TypeError) as exc:
        # This is a typed total-accounting residual, not a silent continue.
        # Strict mode turns it into a blocking failure after the ledger is
        # assembled; permissive mode preserves the offending statute and
        # clause-sized detail for external adjudication.
        coordinate = _coordinate(
            mode=mode,
            selector_mode=oracle_selector_mode,
            as_of=as_of,
        )
        return _FiFiStatuteWorkResult(
            statute_row=FiFiStatuteRow(
                statute_id=statute_id,
                status=FiFiStatuteStatus.ERROR,
                section_count=0,
                event_count=0,
                coordinate=coordinate,
                error_code="FI_FI_COMPARISON_FAILURE",
                error_detail=str(exc)[:400],
            ),
            event_rows=(),
        )


def _build_fi_fi_statute_worker(
    request: _FiFiStatuteWorkRequest,
) -> _FiFiStatuteWorkResult:
    """Process-pool entrypoint; workers reopen the shared FI corpus read-only."""

    from lawvm.finland.corpus import get_corpus

    return _build_fi_fi_statute_result(
        request.statute_id,
        corpus=get_corpus(),
        mode=request.mode,
        oracle_selector_mode=request.oracle_selector_mode,
        as_of=request.as_of,
    )


def _fi_fi_process_pool_kwargs() -> dict[str, Any]:
    """Use fork when available so warmed read-only corpus indexes stay shared."""

    if "fork" in mp.get_all_start_methods():
        return {"mp_context": mp.get_context("fork")}
    return {}


def build_fi_fi_ledger(
    statute_ids: Iterable[str],
    *,
    corpus: Any = None,
    mode: str = "official_consolidation",
    oracle_selector_mode: str = "bench_comparable",
    as_of: str | None = None,
    strict: bool = False,
    workers: int = 1,
) -> FiFiCorpusLedger:
    """Run the typed FI–FI exporter over an explicit, finite id set.

    ``workers`` parallelizes independent statute rows while preserving input
    order in the resulting dossier. The default corpus uses forked workers;
    a caller-supplied corpus uses threads so its source object remains the
    authority instead of being silently replaced by a worker-local corpus.
    """
    from lawvm.finland.corpus import get_corpus

    expected = tuple(statute_ids)
    if len(set(expected)) != len(expected):
        raise ValueError("FI-FI exporter input contains duplicate statute ids")
    if workers < 1:
        raise ValueError("FI-FI exporter workers must be positive")
    caller_corpus = corpus
    if corpus is None:
        corpus = get_corpus()
    if not expected:
        results: list[_FiFiStatuteWorkResult] = []
    elif workers == 1:
        results = [
            _build_fi_fi_statute_result(
                statute_id,
                corpus=corpus,
                mode=mode,
                oracle_selector_mode=oracle_selector_mode,
                as_of=as_of,
            )
            for statute_id in expected
        ]
    else:
        requests = tuple(
            _FiFiStatuteWorkRequest(
                statute_id=statute_id,
                mode=mode,
                oracle_selector_mode=oracle_selector_mode,
                as_of=as_of,
            )
            for statute_id in expected
        )
        # A supplied test/review corpus cannot safely be reconstructed in a
        # forked worker. Threads preserve that exact source authority; the
        # normal corpus uses isolated forked workers for CPU-bound replay.
        if caller_corpus is not None:
            with ThreadPoolExecutor(max_workers=workers) as pool:
                futures = {
                    pool.submit(
                        _build_fi_fi_statute_result,
                        request.statute_id,
                        corpus=corpus,
                        mode=request.mode,
                        oracle_selector_mode=request.oracle_selector_mode,
                        as_of=request.as_of,
                    ): index
                    for index, request in enumerate(requests)
                }
                results = cast(list[_FiFiStatuteWorkResult], [None] * len(requests))
                for future in as_completed(futures):
                    results[futures[future]] = future.result()
        else:
            with ProcessPoolExecutor(
                max_workers=workers,
                **_fi_fi_process_pool_kwargs(),
            ) as pool:
                futures = {
                    pool.submit(_build_fi_fi_statute_worker, request): index
                    for index, request in enumerate(requests)
                }
                results = cast(list[_FiFiStatuteWorkResult], [None] * len(requests))
                for future in as_completed(futures):
                    results[futures[future]] = future.result()

    statute_rows = [result.statute_row for result in results]
    event_rows = [event for result in results for event in result.event_rows]
    failures = [
        row for row in statute_rows if row.status is FiFiStatuteStatus.ERROR
    ]
    ledger = FiFiCorpusLedger(
        statute_rows=tuple(statute_rows),
        event_rows=tuple(event_rows),
        expected_statute_ids=expected,
    )
    ledger.validate()
    if strict:
        unclassified = [row for row in event_rows if row.cause is FiFiCause.UNCLASSIFIED]
        if failures or unclassified:
            raise ValueError(
                "FI-FI strict export blocked: "
                f"errors={len(failures)} unclassified_events={len(unclassified)}"
            )
    return ledger


def write_fi_fi_ledger(ledger: FiFiCorpusLedger, path: Path) -> None:
    """Write a re-derivable JSONL dossier plus one terminal summary row."""
    ledger.validate()
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8") as handle:
        for record in ledger.records():
            handle.write(json.dumps(record, ensure_ascii=False, sort_keys=True) + "\n")
        handle.write(
            json.dumps(
                {"record_type": "summary", **ledger.summary()},
                ensure_ascii=False,
                sort_keys=True,
            )
            + "\n"
        )


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Export typed Finnish FI-FI divergence evidence.")
    parser.add_argument("--ids-file", type=Path, help="CSV, line list, or compact-review file")
    parser.add_argument("--out", type=Path, required=True, help="JSONL dossier path")
    parser.add_argument("--mode", default="official_consolidation")
    parser.add_argument("--oracle-selector", default="bench_comparable")
    parser.add_argument("--as-of")
    parser.add_argument("--strict", action="store_true")
    parser.add_argument(
        "--workers",
        type=int,
        default=1,
        help="parallel FI statute workers (default: 1; output order remains deterministic)",
    )
    args = parser.parse_args(argv)
    ids = (
        tuple(_parse_ids_file(args.ids_file))
        if args.ids_file is not None
        else default_fi_fi_statute_ids()
    )
    ledger = build_fi_fi_ledger(
        ids,
        mode=args.mode,
        oracle_selector_mode=args.oracle_selector,
        as_of=args.as_of,
        strict=args.strict,
        workers=args.workers,
    )
    write_fi_fi_ledger(ledger, args.out)
    print(json.dumps(ledger.summary(), ensure_ascii=False, sort_keys=True))
    return 0


__all__ = [
    "FI_FI_ATTRIBUTION_RULE_ID",
    "FI_FI_EXPORT_VERSION",
    "FiFiCause",
    "FiFiCorpusLedger",
    "FiFiEventRow",
    "FiFiStateCoordinate",
    "FiFiStatuteRow",
    "FiFiStatuteStatus",
    "attribute_fi_fi_comparisons",
    "build_fi_fi_ledger",
    "default_fi_fi_statute_ids",
    "write_fi_fi_ledger",
]


if __name__ == "__main__":
    raise SystemExit(main())
