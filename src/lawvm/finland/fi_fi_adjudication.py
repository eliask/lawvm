"""Evidence-only FI--FI oracle/source adjudication joins.

The structural ledger routes difficult rows to a typed
``SOURCE_FOOTING_GAP`` residual. This module provides the next promotion seam
without making a heuristic into replay authority: a metadata probe creates a
candidate, an explicit witness promotes it, and only a promoted row may change
the descriptive cause on an event. The operation, timeline, and source bytes
are never rewritten here.
"""

from __future__ import annotations

from dataclasses import dataclass, replace
from enum import StrEnum
import hashlib
import json
from typing import Any
from collections.abc import Iterable

from lawvm.core.agreement_residual import (
    AgreementResidual,
    AgreementResidualFamily,
    freeze_agreement_residual_detail,
)
from lawvm.contracts import WireValue, to_wire_jsonable
from lawvm.finland.consolidated_artifacts import ConsolidatedArtifactSelector
from lawvm.finland.fi_fi_attribution import (
    FiFiCause,
    FiFiCorpusLedger,
    FiFiEventRow,
    _CAUSE_TO_FAMILY,
)


FI_FI_ORACLE_ADJUDICATION_RULE_ID = "fi.fi.oracle_adjudication.v1"


def _wire_mapping(value: object, *, path: str) -> dict[str, WireValue]:
    encoded = to_wire_jsonable(value, path=path)
    if type(encoded) is not dict:
        raise TypeError(f"{path} must encode to a mapping")
    return encoded


class FiFiAdjudicationStatus(StrEnum):
    """Promotion status of an evidence row."""

    CANDIDATE = "candidate"
    CONFIRMED = "confirmed"
    BLOCKED = "blocked"


@dataclass(frozen=True, slots=True)
class FiFiAdjudication:
    """A typed, non-authorizing adjudication over exact event witnesses."""

    adjudication_id: str
    statute_id: str
    event_ids: tuple[str, ...]
    cause: FiFiCause
    status: FiFiAdjudicationStatus
    detail: str
    witness_kind: str
    witness_refs: tuple[str, ...] = ()
    rule_id: str = FI_FI_ORACLE_ADJUDICATION_RULE_ID
    safe_default: str = "preserve_residual_without_replay_mutation"
    forbidden_shortcuts: tuple[str, ...] = (
        "copy_oracle_text_into_replay",
        "infer_replay_operation_from_surface_text",
        "drop_unmatched_event",
    )

    def __post_init__(self) -> None:
        if not self.adjudication_id or not self.statute_id:
            raise ValueError("FI-FI adjudication identity must be non-empty")
        if not self.event_ids or len(set(self.event_ids)) != len(self.event_ids):
            raise ValueError("FI-FI adjudication requires unique event witnesses")
        if not isinstance(self.cause, FiFiCause):
            raise TypeError("cause must be FiFiCause")
        if not isinstance(self.status, FiFiAdjudicationStatus):
            raise TypeError("status must be FiFiAdjudicationStatus")
        if not self.detail.strip() or not self.witness_kind.strip():
            raise ValueError("adjudication detail and witness_kind are required")
        if not self.forbidden_shortcuts:
            raise ValueError("adjudication must retain forbidden shortcuts")
        if self.status is FiFiAdjudicationStatus.CONFIRMED and not self.witness_refs:
            raise ValueError("confirmed adjudication requires witness references")

    @property
    def family(self) -> AgreementResidualFamily:
        return _CAUSE_TO_FAMILY[self.cause]

    def to_residual(self) -> AgreementResidual:
        """Project to the existing shared residual carrier."""
        status = "residual" if self.status is FiFiAdjudicationStatus.CONFIRMED else "blocked"
        return AgreementResidual(
            residual_id=self.adjudication_id,
            jurisdiction="fi",
            agreement_surface="finlex_fi_fi",
            family=self.family,
            agreement_residual_status=status,
            owner_phase="fi.fi.adjudicate.oracle",
            rule_id=self.rule_id,
            source_artifact_id=self.statute_id,
            missing_proofs=()
            if self.status is FiFiAdjudicationStatus.CONFIRMED
            else ("explicit_adjudication_witness",),
            safe_default=self.safe_default,
            forbidden_shortcuts=self.forbidden_shortcuts,
            detail=freeze_agreement_residual_detail({
                "statute_id": self.statute_id,
                "event_ids": list(self.event_ids),
                "detail": self.detail,
                "witness_kind": self.witness_kind,
                "witness_refs": list(self.witness_refs),
                "status": self.status.value,
            }),
        )

    def to_dict(self) -> dict[str, WireValue]:
        return _wire_mapping(
            {
                "record_type": "fi_fi_adjudication",
                "rule_id": self.rule_id,
                "adjudication_id": self.adjudication_id,
                "statute_id": self.statute_id,
                "event_ids": list(self.event_ids),
                "cause": self.cause.value,
                "agreement_family": self.family,
                "status": self.status.value,
                "detail": self.detail,
                "witness_kind": self.witness_kind,
                "witness_refs": list(self.witness_refs),
                "safe_default": self.safe_default,
                "forbidden_shortcuts": list(self.forbidden_shortcuts),
                "replay_authorized": False,
            },
            path="FiFiAdjudication",
        )


def _adjudication_id(statute_id: str, event_ids: Iterable[str], detail: str) -> str:
    payload = {
        "rule_id": FI_FI_ORACLE_ADJUDICATION_RULE_ID,
        "statute_id": statute_id,
        "event_ids": sorted(event_ids),
        "detail": detail,
    }
    digest = hashlib.sha256(
        json.dumps(payload, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode()
    ).hexdigest()
    return f"fi-fi-adjudication:{digest[:32]}"


def inspect_oracle_suspect(
    ledger: FiFiCorpusLedger,
    statute_id: str,
    *,
    corpus: Any = None,
    selector: ConsolidatedArtifactSelector | None = None,
) -> FiFiAdjudication | None:
    """Create a *candidate* from typed consolidated metadata, never a verdict.

    The helper used here checks the selected artifact's embedded version and
    effective/expiry dates.  The result remains blocked until a caller supplies
    an exact witness reference, which keeps a metadata heuristic out of replay.
    """
    ledger.validate()
    event_ids = tuple(
        event.event_id for event in ledger.event_rows if event.statute_id == statute_id
    )
    if not event_ids:
        return None
    from lawvm.finland.corpus import get_consolidated_oracle_suspect

    detail = get_consolidated_oracle_suspect(
        statute_id,
        corpus=corpus,
        selector=selector or ConsolidatedArtifactSelector.bench_comparable(),
        lang="fin",
    )
    if not detail:
        return None
    cause = (
        FiFiCause.TEMPORAL_MISMATCH
        if " eff " in detail or " expires " in detail or detail.startswith("pending:")
        else FiFiCause.ORACLE_EDITORIAL_PATHOLOGY
    )
    return FiFiAdjudication(
        adjudication_id=_adjudication_id(statute_id, event_ids, detail),
        statute_id=statute_id,
        event_ids=event_ids,
        cause=cause,
        status=FiFiAdjudicationStatus.CANDIDATE,
        detail=detail,
        witness_kind="consolidated_artifact_metadata_probe",
    )


def confirm_adjudication(
    candidate: FiFiAdjudication,
    *,
    witness_refs: Iterable[str],
    confirmation_rule_id: str = "fi.fi.oracle_adjudication.confirmed.v1",
) -> FiFiAdjudication:
    """Promote a candidate only with explicit, non-empty witness references."""
    if candidate.status is not FiFiAdjudicationStatus.CANDIDATE:
        raise ValueError("only candidate adjudications may be confirmed")
    refs = tuple(dict.fromkeys(ref.strip() for ref in witness_refs if ref.strip()))
    if not refs:
        raise ValueError("confirmation requires at least one exact witness reference")
    return replace(
        candidate,
        status=FiFiAdjudicationStatus.CONFIRMED,
        witness_refs=refs,
        rule_id=confirmation_rule_id,
    )


def apply_fi_fi_adjudications(
    ledger: FiFiCorpusLedger,
    adjudications: Iterable[FiFiAdjudication],
) -> FiFiCorpusLedger:
    """Join exact adjudications into event rows without changing legal state."""
    ledger.validate()
    by_id = {event.event_id: event for event in ledger.event_rows}
    updates: dict[str, FiFiAdjudication] = {}
    for adjudication in adjudications:
        if type(adjudication) is not FiFiAdjudication:
            raise TypeError("adjudications must be FiFiAdjudication values")
        for event_id in adjudication.event_ids:
            event = by_id.get(event_id)
            if event is None:
                raise ValueError(f"adjudication references unknown event {event_id}")
            if event.statute_id != adjudication.statute_id:
                raise ValueError("adjudication statute does not match its event witness")
            previous = updates.get(event_id)
            if previous is not None and previous != adjudication:
                raise ValueError(f"conflicting FI-FI adjudications for {event_id}")
            updates[event_id] = adjudication

    joined: list[FiFiEventRow] = []
    for event in ledger.event_rows:
        adjudication = updates.get(event.event_id)
        if adjudication is None:
            joined.append(event)
            continue
        if adjudication.status is FiFiAdjudicationStatus.CONFIRMED:
            joined.append(
                replace(
                    event,
                    cause=adjudication.cause,
                    agreement_family=adjudication.family,
                    oracle_adjudication_id=adjudication.adjudication_id,
                    adjudication_status=adjudication.status.value,
                    adjudication_detail=adjudication.detail[:400],
                )
            )
        else:
            joined.append(
                replace(
                    event,
                    oracle_adjudication_id=adjudication.adjudication_id,
                    adjudication_status=adjudication.status.value,
                    adjudication_detail=adjudication.detail[:400],
                )
            )
    result = replace(ledger, event_rows=tuple(joined))
    result.validate()
    return result


__all__ = [
    "FI_FI_ORACLE_ADJUDICATION_RULE_ID",
    "FiFiAdjudication",
    "FiFiAdjudicationStatus",
    "apply_fi_fi_adjudications",
    "confirm_adjudication",
    "inspect_oracle_suspect",
]
