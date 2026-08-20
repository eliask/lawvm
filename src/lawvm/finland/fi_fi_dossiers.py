"""First-divergence worklist projections for the FI–FI evidence ledger.

The rows here are triage dossiers, not replay findings.  They identify a
deterministic candidate root for a section's event cascade so an investigator
can join the real operation/timeline evidence later.  The candidate is never
called a first divergent transition until that typed join is present.
"""

from __future__ import annotations

from collections import Counter, defaultdict
from dataclasses import dataclass
from enum import StrEnum
import hashlib
import json
from pathlib import Path
from collections.abc import Iterable

from lawvm.finland.fi_fi_attribution import FiFiCause, FiFiCorpusLedger, FiFiEventRow
from lawvm.substrate.canonical_json import JsonValue


FI_FI_DOSSIER_RULE_ID = "fi.fi.first_divergence_candidate.v1"
FI_FI_DOSSIER_TOTALITY_RULE_ID = "fi.fi.dossier_totality_gate.v1"


class FiFiDossierGateStatus(StrEnum):
    """Closed status for the read-only dossier qualification seam."""

    QUALIFIED = "QUALIFIED"
    BLOCKED = "BLOCKED"


class FiFiDossierBlockerCode(StrEnum):
    """Typed reasons a dossier projection cannot be treated as total."""

    LEDGER_INVALID = "LEDGER_INVALID"
    EMPTY_LEDGER_UNIVERSE = "EMPTY_LEDGER_UNIVERSE"
    SOURCE_FOOTING_BLOCKED = "SOURCE_FOOTING_BLOCKED"
    DOSSIER_DUPLICATE = "DOSSIER_DUPLICATE"
    DOSSIER_MISSING = "DOSSIER_MISSING"
    DOSSIER_UNEXPECTED = "DOSSIER_UNEXPECTED"
    DOSSIER_REDERIVATION_MISMATCH = "DOSSIER_REDERIVATION_MISMATCH"


@dataclass(frozen=True, slots=True)
class FiFiDossierBlocker:
    """One typed, evidence-plane blocker emitted by the dossier gate.

    ``subject_ids`` are dossier or statute ids, depending on ``code``.  They
    are retained in the receipt so a blocked corpus run can be triaged without
    rerunning source acquisition.  This carrier never grants replay authority.
    """

    code: FiFiDossierBlockerCode
    detail: str
    subject_ids: tuple[str, ...] = ()

    def __post_init__(self) -> None:
        if not isinstance(self.code, FiFiDossierBlockerCode):
            raise TypeError("FI-FI dossier blocker code must be typed")
        if type(self.detail) is not str or not self.detail.strip():
            raise ValueError("FI-FI dossier blocker detail is required")
        if type(self.subject_ids) is not tuple or any(
            type(subject_id) is not str or not subject_id.strip()
            for subject_id in self.subject_ids
        ):
            raise TypeError("FI-FI dossier blocker subject ids must be non-empty text")

    def to_dict(self) -> dict[str, JsonValue]:
        return {
            "code": self.code.value,
            "detail": self.detail,
            "subject_ids": list(self.subject_ids),
            "blocking": True,
            "replay_authorized": False,
        }


@dataclass(frozen=True, slots=True)
class FiFiDossierCoverageReceipt:
    """Exact expected/observed dossier population for one gate invocation.

    A partial ``top_n`` worklist is therefore not mistaken for a complete
    corpus result: its omitted ids appear in ``missing_dossier_ids`` and the
    qualification remains blocked.
    """

    expected_dossier_ids: tuple[str, ...]
    observed_dossier_ids: tuple[str, ...]
    missing_dossier_ids: tuple[str, ...] = ()
    unexpected_dossier_ids: tuple[str, ...] = ()
    duplicate_dossier_ids: tuple[str, ...] = ()

    def __post_init__(self) -> None:
        for field_name in (
            "expected_dossier_ids",
            "observed_dossier_ids",
            "missing_dossier_ids",
            "unexpected_dossier_ids",
            "duplicate_dossier_ids",
        ):
            values = getattr(self, field_name)
            if type(values) is not tuple or any(
                type(value) is not str or not value.strip() for value in values
            ):
                raise TypeError(
                    f"FI-FI dossier coverage {field_name} must be tuple[str, ...]"
                )

    @property
    def is_total(self) -> bool:
        return not (
            self.missing_dossier_ids
            or self.unexpected_dossier_ids
            or self.duplicate_dossier_ids
        )

    def to_dict(self) -> dict[str, JsonValue]:
        return {
            "expected_dossier_ids": list(self.expected_dossier_ids),
            "observed_dossier_ids": list(self.observed_dossier_ids),
            "missing_dossier_ids": list(self.missing_dossier_ids),
            "unexpected_dossier_ids": list(self.unexpected_dossier_ids),
            "duplicate_dossier_ids": list(self.duplicate_dossier_ids),
            "is_total": self.is_total,
        }


@dataclass(frozen=True, slots=True)
class FiFiDossierQualification:
    """Stage-0/Stage-1 read-only qualification of a dossier projection.

    Stage 0 validates the typed ledger and source-footing boundary.  Stage 1
    independently re-derives the expected section worklist from typed event
    rows and compares the supplied dossiers field-by-field.  A blocked report
    is an explicit receipt, not a best-effort pass and never an execution
    permit.
    """

    rule_id: str
    status: FiFiDossierGateStatus
    coverage: FiFiDossierCoverageReceipt
    expected_dossier_count: int
    observed_dossier_count: int
    expected_event_occurrence_count: int
    observed_event_occurrence_count: int
    expected_dossier_root: str
    observed_dossier_root: str
    source_footing_complete: bool
    blockers: tuple[FiFiDossierBlocker, ...] = ()

    def __post_init__(self) -> None:
        if self.rule_id != FI_FI_DOSSIER_TOTALITY_RULE_ID:
            raise ValueError("unexpected FI-FI dossier qualification rule")
        if not isinstance(self.status, FiFiDossierGateStatus):
            raise TypeError("FI-FI dossier qualification status must be typed")
        if not isinstance(self.coverage, FiFiDossierCoverageReceipt):
            raise TypeError("FI-FI dossier qualification coverage must be typed")
        for field_name in (
            "expected_dossier_count",
            "observed_dossier_count",
            "expected_event_occurrence_count",
            "observed_event_occurrence_count",
        ):
            value = getattr(self, field_name)
            if type(value) is not int or value < 0:
                raise ValueError(f"FI-FI dossier qualification {field_name} is invalid")
        for field_name in ("expected_dossier_root", "observed_dossier_root"):
            value = getattr(self, field_name)
            if type(value) is not str or not value.strip():
                raise ValueError(f"FI-FI dossier qualification {field_name} is required")
        if type(self.source_footing_complete) is not bool:
            raise TypeError("FI-FI dossier source_footing_complete must be bool")
        if type(self.blockers) is not tuple or not all(
            isinstance(blocker, FiFiDossierBlocker) for blocker in self.blockers
        ):
            raise TypeError("FI-FI dossier qualification blockers must be typed")
        expected_status = (
            FiFiDossierGateStatus.QUALIFIED
            if not self.blockers
            else FiFiDossierGateStatus.BLOCKED
        )
        if self.status is not expected_status:
            raise ValueError("FI-FI dossier qualification status does not match blockers")

    @property
    def passed(self) -> bool:
        """Whether the full typed dossier account is qualified."""

        return self.status is FiFiDossierGateStatus.QUALIFIED

    def to_dict(self) -> dict[str, JsonValue]:
        return {
            "record_type": "fi_fi_dossier_qualification",
            "rule_id": self.rule_id,
            "status": self.status.value,
            "passed": self.passed,
            "coverage": self.coverage.to_dict(),
            "expected_dossier_count": self.expected_dossier_count,
            "observed_dossier_count": self.observed_dossier_count,
            "expected_event_occurrence_count": self.expected_event_occurrence_count,
            "observed_event_occurrence_count": self.observed_event_occurrence_count,
            "expected_dossier_root": self.expected_dossier_root,
            "observed_dossier_root": self.observed_dossier_root,
            "source_footing_complete": self.source_footing_complete,
            "blockers": [blocker.to_dict() for blocker in self.blockers],
            "replay_authorized": False,
        }


@dataclass(frozen=True, slots=True)
class FiFiDossier:
    """One section-level candidate root and its explicitly linked events."""

    dossier_id: str
    statute_id: str
    section_key: str
    candidate_root_event_id: str
    event_ids: tuple[str, ...]
    raw_edit_mass: int
    ctsf_edit_mass: int
    event_occurrence_count: int
    cause_values: tuple[str, ...]
    agreement_families: tuple[str, ...]
    legal_salience_flags: tuple[str, ...]
    status: str = "candidate_unresolved"
    first_divergent_transition_id: str = ""
    missing_proofs: tuple[str, ...] = (
        "operation_occurrence_join",
        "first_divergent_transition",
        "mutation_receipt",
    )
    rule_id: str = FI_FI_DOSSIER_RULE_ID

    def __post_init__(self) -> None:
        if not self.dossier_id or not self.statute_id or not self.section_key:
            raise ValueError("FI-FI dossier identity fields must be non-empty")
        if not self.candidate_root_event_id or not self.event_ids:
            raise ValueError("FI-FI dossier requires at least one event witness")
        if self.candidate_root_event_id not in self.event_ids:
            raise ValueError("candidate root must be linked in event_ids")
        if self.event_occurrence_count < len(self.event_ids):
            raise ValueError("dossier occurrence count must cover linked events")
        if self.raw_edit_mass < 0 or self.ctsf_edit_mass < 0:
            raise ValueError("dossier edit masses must be non-negative")
        if self.event_occurrence_count < 1:
            raise ValueError("dossier event_occurrence_count must be positive")

    def to_dict(self) -> dict[str, JsonValue]:
        return {
            "record_type": "first_divergence_dossier",
            "rule_id": self.rule_id,
            "dossier_id": self.dossier_id,
            "statute_id": self.statute_id,
            "section_key": self.section_key,
            "candidate_root_event_id": self.candidate_root_event_id,
            "event_ids": list(self.event_ids),
            "raw_edit_mass": self.raw_edit_mass,
            "ctsf_edit_mass": self.ctsf_edit_mass,
            "event_occurrence_count": self.event_occurrence_count,
            "cause_values": list(self.cause_values),
            "agreement_families": list(self.agreement_families),
            "legal_salience_flags": list(self.legal_salience_flags),
            "status": self.status,
            "first_divergent_transition_id": self.first_divergent_transition_id,
            "missing_proofs": list(self.missing_proofs),
        }


def _dossier_id(statute_id: str, section_key: str, event_ids: Iterable[str]) -> str:
    payload = {
        "rule_id": FI_FI_DOSSIER_RULE_ID,
        "statute_id": statute_id,
        "section_key": section_key,
        "event_ids": sorted(event_ids),
    }
    digest = hashlib.sha256(
        json.dumps(payload, sort_keys=True, separators=(",", ":")).encode()
    ).hexdigest()
    return f"fi-fi-dossier:{digest[:32]}"


def _candidate_root(events: tuple[FiFiEventRow, ...]) -> FiFiEventRow:
    """Pick a stable triage root without pretending traversal order is identity."""
    return min(
        events,
        key=lambda event: (
            len(event.semantic_path),
            -event.raw_edit_mass,
            event.event_id,
        ),
    )


def _derive_all_dossiers(ledger: FiFiCorpusLedger) -> tuple[FiFiDossier, ...]:
    """Re-derive the complete section worklist from typed event rows.

    This helper intentionally has no ``top_n`` or statute filter.  Those are
    projection concerns; the qualification gate must always have a complete
    expected universe against which a bounded worklist can produce an explicit
    shortfall receipt.
    """

    grouped: dict[tuple[str, str], list[FiFiEventRow]] = defaultdict(list)
    for event in ledger.event_rows:
        grouped[(event.statute_id, event.section_key)].append(event)

    dossiers: list[FiFiDossier] = []
    for (statute_id, section_key), grouped_events in sorted(grouped.items()):
        events = tuple(grouped_events)
        root = _candidate_root(events)
        event_ids = tuple(sorted(event.event_id for event in events))
        flags = tuple(sorted({flag for event in events for flag in event.legal_salience_flags}))
        causes = tuple(sorted({event.cause.value for event in events}))
        families = tuple(sorted({event.agreement_family for event in events}))
        dossiers.append(
            FiFiDossier(
                dossier_id=_dossier_id(statute_id, section_key, event_ids),
                statute_id=statute_id,
                section_key=section_key,
                candidate_root_event_id=root.event_id,
                event_ids=event_ids,
                raw_edit_mass=sum(
                    event.raw_edit_mass * event.occurrence_count for event in events
                ),
                ctsf_edit_mass=max((event.ctsf_edit_mass or 0 for event in events), default=0),
                event_occurrence_count=sum(event.occurrence_count for event in events),
                cause_values=causes,
                agreement_families=families,
                legal_salience_flags=flags,
            )
        )
    dossiers.sort(key=lambda dossier: (-dossier.raw_edit_mass, dossier.dossier_id))
    return tuple(dossiers)


def _dossier_root(dossiers: Iterable[FiFiDossier]) -> str:
    """Derive a permutation-invariant commitment over typed dossier rows."""

    rows = sorted(
        (dossier.to_dict() for dossier in dossiers),
        key=lambda row: str(row["dossier_id"]),
    )
    payload = {
        "rule_id": FI_FI_DOSSIER_TOTALITY_RULE_ID,
        "dossiers": rows,
    }
    digest = hashlib.sha256(
        json.dumps(payload, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode(
            "utf-8"
        )
    ).hexdigest()
    return f"sha256:{digest}"


def build_first_divergence_dossiers(
    ledger: FiFiCorpusLedger,
    *,
    statute_ids: Iterable[str] | None = None,
    top_n: int | None = None,
) -> tuple[FiFiDossier, ...]:
    """Build conservative section work items from a validated event ledger."""
    ledger.validate()
    selected = set(statute_ids) if statute_ids is not None else None
    dossiers = tuple(
        dossier
        for dossier in _derive_all_dossiers(ledger)
        if selected is None or dossier.statute_id in selected
    )
    return tuple(dossiers if top_n is None else dossiers[: max(0, top_n)])


def qualify_fi_fi_dossiers(
    ledger: FiFiCorpusLedger,
    dossiers: Iterable[FiFiDossier],
) -> FiFiDossierQualification:
    """Run the FI-FI Stage-0/Stage-1 dossier totality gate.

    Stage 0 checks that the typed ledger has a declared, valid universe and no
    blocking source/selection residual.  Stage 1 derives the complete
    section-level dossier population from ``ledger.event_rows`` and checks the
    supplied projection's ids and every typed field.  Missing ids, unexpected
    ids, duplicate ids, and stale/mutated rows are all blocking receipts.

    This is intentionally a comparison/evidence-plane gate.  It does not read
    compact dumps, source text, or oracle bytes, and it cannot authorize replay.
    A caller that used ``build_first_divergence_dossiers(..., top_n=...)`` must
    pass that partial output here and will receive a typed shortfall rather than
    a false corpus qualification.
    """

    if not isinstance(ledger, FiFiCorpusLedger):
        raise TypeError("FI-FI dossier qualification requires FiFiCorpusLedger")
    observed = tuple(dossiers)
    for index, dossier in enumerate(observed):
        if not isinstance(dossier, FiFiDossier):
            raise TypeError(
                "FI-FI dossier qualification requires FiFiDossier rows "
                f"(index {index} was {type(dossier).__name__})"
            )

    blockers: list[FiFiDossierBlocker] = []
    ledger_valid = True
    try:
        ledger.validate()
    except ValueError as error:
        ledger_valid = False
        blockers.append(
            FiFiDossierBlocker(
                code=FiFiDossierBlockerCode.LEDGER_INVALID,
                detail=f"typed FI-FI ledger failed Stage-0 validation: {error}",
            )
        )

    if not ledger.expected_statute_ids:
        blockers.append(
            FiFiDossierBlocker(
                code=FiFiDossierBlockerCode.EMPTY_LEDGER_UNIVERSE,
                detail="FI-FI dossier qualification has no declared statute universe",
            )
        )

    source_blocked_statutes = tuple(
        sorted(
            {
                row.statute_id
                for row in ledger.statute_rows
                if row.error_code or any(residual.blocking for residual in row.residuals)
            }
        )
    )
    source_blocked_events = tuple(
        sorted(
            event.event_id
            for event in ledger.event_rows
            if event.cause is FiFiCause.SOURCE_FOOTING_GAP
            or "source_manifestation_join" in event.missing_proofs
        )
    )
    if source_blocked_statutes or source_blocked_events:
        blockers.append(
            FiFiDossierBlocker(
                code=FiFiDossierBlockerCode.SOURCE_FOOTING_BLOCKED,
                detail=(
                    "FI-FI dossier qualification cannot claim complete source footing "
                    "while typed statute residuals or event source joins remain "
                    "unproved"
                ),
                subject_ids=tuple(sorted((*source_blocked_statutes, *source_blocked_events))),
            )
        )

    expected = _derive_all_dossiers(ledger)
    expected_by_id = {dossier.dossier_id: dossier for dossier in expected}
    observed_ids = tuple(dossier.dossier_id for dossier in observed)
    observed_counts = Counter(observed_ids)
    duplicate_ids = tuple(
        sorted(dossier_id for dossier_id, count in observed_counts.items() if count > 1)
    )
    observed_by_id: dict[str, FiFiDossier] = {}
    for dossier in observed:
        observed_by_id.setdefault(dossier.dossier_id, dossier)

    expected_ids = tuple(sorted(expected_by_id))
    unique_observed_ids = set(observed_by_id)
    expected_id_set = set(expected_by_id)
    missing_ids = tuple(sorted(expected_id_set - unique_observed_ids))
    unexpected_ids = tuple(sorted(unique_observed_ids - expected_id_set))
    mismatch_ids = tuple(
        sorted(
            dossier_id
            for dossier_id in expected_id_set & unique_observed_ids
            if observed_by_id[dossier_id] != expected_by_id[dossier_id]
        )
    )

    if duplicate_ids:
        blockers.append(
            FiFiDossierBlocker(
                code=FiFiDossierBlockerCode.DOSSIER_DUPLICATE,
                detail="dossier projection repeats an intrinsic dossier id",
                subject_ids=duplicate_ids,
            )
        )
    if missing_ids:
        blockers.append(
            FiFiDossierBlocker(
                code=FiFiDossierBlockerCode.DOSSIER_MISSING,
                detail=(
                    "dossier projection omits typed section work items from the "
                    "ledger-derived expected universe"
                ),
                subject_ids=missing_ids,
            )
        )
    if unexpected_ids:
        blockers.append(
            FiFiDossierBlocker(
                code=FiFiDossierBlockerCode.DOSSIER_UNEXPECTED,
                detail="dossier projection contains rows absent from the typed ledger",
                subject_ids=unexpected_ids,
            )
        )
    if mismatch_ids:
        blockers.append(
            FiFiDossierBlocker(
                code=FiFiDossierBlockerCode.DOSSIER_REDERIVATION_MISMATCH,
                detail=(
                    "dossier row does not re-derive field-for-field from its typed "
                    "ledger event group"
                ),
                subject_ids=mismatch_ids,
            )
        )

    coverage = FiFiDossierCoverageReceipt(
        expected_dossier_ids=expected_ids,
        observed_dossier_ids=tuple(sorted(observed_ids)),
        missing_dossier_ids=missing_ids,
        unexpected_dossier_ids=unexpected_ids,
        duplicate_dossier_ids=duplicate_ids,
    )
    source_footing_complete = ledger_valid and not (
        source_blocked_statutes or source_blocked_events
    )
    return FiFiDossierQualification(
        rule_id=FI_FI_DOSSIER_TOTALITY_RULE_ID,
        status=(
            FiFiDossierGateStatus.QUALIFIED
            if not blockers
            else FiFiDossierGateStatus.BLOCKED
        ),
        coverage=coverage,
        expected_dossier_count=len(expected),
        observed_dossier_count=len(observed),
        expected_event_occurrence_count=sum(
            dossier.event_occurrence_count for dossier in expected
        ),
        observed_event_occurrence_count=sum(
            dossier.event_occurrence_count for dossier in observed
        ),
        expected_dossier_root=_dossier_root(expected),
        observed_dossier_root=_dossier_root(observed),
        source_footing_complete=source_footing_complete,
        blockers=tuple(blockers),
    )


def write_first_divergence_dossiers(
    dossiers: Iterable[FiFiDossier],
    path: Path,
) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8") as handle:
        for dossier in dossiers:
            handle.write(json.dumps(dossier.to_dict(), ensure_ascii=False, sort_keys=True) + "\n")


__all__ = [
    "FI_FI_DOSSIER_RULE_ID",
    "FI_FI_DOSSIER_TOTALITY_RULE_ID",
    "FiFiDossierBlocker",
    "FiFiDossierBlockerCode",
    "FiFiDossierCoverageReceipt",
    "FiFiDossier",
    "FiFiDossierGateStatus",
    "FiFiDossierQualification",
    "build_first_divergence_dossiers",
    "qualify_fi_fi_dossiers",
    "write_first_divergence_dossiers",
]
