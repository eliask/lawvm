"""First-divergence worklist projections for the FI–FI evidence ledger.

The rows here are triage dossiers, not replay findings.  They identify a
deterministic candidate root for a section's event cascade so an investigator
can join the real operation/timeline evidence later.  The candidate is never
called a first divergent transition until that typed join is present.
"""

from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass
import hashlib
import json
from pathlib import Path
from typing import Any, Iterable

from lawvm.finland.fi_fi_attribution import FiFiCorpusLedger, FiFiEventRow


FI_FI_DOSSIER_RULE_ID = "fi.fi.first_divergence_candidate.v1"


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

    def to_dict(self) -> dict[str, Any]:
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


def build_first_divergence_dossiers(
    ledger: FiFiCorpusLedger,
    *,
    statute_ids: Iterable[str] | None = None,
    top_n: int | None = None,
) -> tuple[FiFiDossier, ...]:
    """Build conservative section work items from a validated event ledger."""
    ledger.validate()
    selected = set(statute_ids) if statute_ids is not None else None
    grouped: dict[tuple[str, str], list[FiFiEventRow]] = defaultdict(list)
    for event in ledger.event_rows:
        if selected is None or event.statute_id in selected:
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
    return tuple(dossiers if top_n is None else dossiers[: max(0, top_n)])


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
    "FiFiDossier",
    "build_first_divergence_dossiers",
    "write_first_divergence_dossiers",
]
