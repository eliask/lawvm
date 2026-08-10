"""Durable closure checks for the FI--FI attribution ledger.

The gate checks accounting and promotion status, not raw Finlex byte equality.
It is deliberately independent of replay: a source/oracle/manual-frontier row
can be closed as a residual while an unsupported or unclassified row remains a
blocking diagnostic.
"""

from __future__ import annotations

from dataclasses import dataclass
import json
from pathlib import Path
from typing import Iterable

from lawvm.finland.fi_fi_attribution import FiFiCause, FiFiCorpusLedger


FI_FI_CLOSURE_RULE_ID = "fi.fi.closure_gate.v1"


@dataclass(frozen=True, slots=True)
class FiFiClosureBlocker:
    code: str
    detail: str
    count: int
    event_ids: tuple[str, ...] = ()

    def __post_init__(self) -> None:
        if not self.code or not self.detail:
            raise ValueError("closure blocker code/detail are required")
        if self.count < 0:
            raise ValueError("closure blocker count must be non-negative")

    def to_dict(self) -> dict[str, object]:
        return {
            "code": self.code,
            "detail": self.detail,
            "count": self.count,
            "event_ids": list(self.event_ids),
        }


@dataclass(frozen=True, slots=True)
class FiFiClosureReport:
    rule_id: str
    passed: bool
    statute_count: int
    event_count: int
    summary: dict[str, object]
    blockers: tuple[FiFiClosureBlocker, ...]
    excluded_event_ids: tuple[str, ...] = ()

    def to_dict(self) -> dict[str, object]:
        return {
            "record_type": "fi_fi_closure_report",
            "rule_id": self.rule_id,
            "passed": self.passed,
            "statute_count": self.statute_count,
            "event_count": self.event_count,
            "summary": self.summary,
            "blockers": [blocker.to_dict() for blocker in self.blockers],
            "excluded_event_ids": list(self.excluded_event_ids),
            "replay_authorized": False,
        }


def evaluate_fi_fi_closure(
    ledger: FiFiCorpusLedger,
    *,
    supported_event_ids: Iterable[str] | None = None,
    allow_errors: bool = False,
) -> FiFiClosureReport:
    """Evaluate the full ledger and return typed blockers instead of dropping rows.

    ``supported_event_ids`` is an explicit, committed profile boundary.  It is
    not a convenience filter: event IDs outside it are reported as excluded so
    a caller cannot hide a residual by omitting it.
    """
    ledger.validate()
    supported = set(supported_event_ids) if supported_event_ids is not None else None
    all_ids = {event.event_id for event in ledger.event_rows}
    unknown_supported = sorted((supported or set()) - all_ids)
    blockers: list[FiFiClosureBlocker] = []
    if unknown_supported:
        blockers.append(
            FiFiClosureBlocker(
                code="SUPPORTED_EVENT_UNKNOWN",
                detail="closure profile names event ids absent from the ledger",
                count=len(unknown_supported),
                event_ids=tuple(unknown_supported[:20]),
            )
        )

    selected = (
        tuple(event for event in ledger.event_rows if event.event_id in supported)
        if supported is not None
        else ledger.event_rows
    )
    excluded = tuple(
        event.event_id
        for event in ledger.event_rows
        if supported is not None and event.event_id not in supported
    )
    if excluded:
        blockers.append(
            FiFiClosureBlocker(
                code="EVENT_PROFILE_EXCLUSION_RECEIPT",
                detail="events outside the supported profile remain explicit exclusions",
                count=len(excluded),
                event_ids=excluded[:20],
            )
        )

    unclassified = tuple(event for event in selected if event.cause is FiFiCause.UNCLASSIFIED)
    if unclassified:
        blockers.append(
            FiFiClosureBlocker(
                code="UNCLASSIFIED_EVENT",
                detail="supported FI-FI event lacks a typed cause",
                count=len(unclassified),
                event_ids=tuple(event.event_id for event in unclassified[:20]),
            )
        )
    replay_bugs = tuple(event for event in selected if event.cause is FiFiCause.REPLAY_BUG)
    if replay_bugs:
        blockers.append(
            FiFiClosureBlocker(
                code="REPLAY_BUG_REMAINS",
                detail="confirmed replay defects remain in the selected profile",
                count=len(replay_bugs),
                event_ids=tuple(event.event_id for event in replay_bugs[:20]),
            )
        )
    errors = tuple(row for row in ledger.statute_rows if row.error_code)
    if errors and not allow_errors:
        blockers.append(
            FiFiClosureBlocker(
                code="STATUTE_ERROR_RECEIPT",
                detail="one or more statute comparisons failed",
                count=len(errors),
                event_ids=tuple(row.statute_id for row in errors[:20]),
            )
        )
    summary = ledger.summary()
    summary = {
        **summary,
        "selected_event_count": len(selected),
        "excluded_event_count": len(excluded),
        "supported_profile_supplied": supported is not None,
    }
    return FiFiClosureReport(
        rule_id=FI_FI_CLOSURE_RULE_ID,
        passed=not blockers,
        statute_count=len(ledger.statute_rows),
        event_count=len(ledger.event_rows),
        summary=summary,
        blockers=tuple(blockers),
        excluded_event_ids=excluded,
    )


def assert_fi_fi_closure(
    ledger: FiFiCorpusLedger,
    *,
    supported_event_ids: Iterable[str] | None = None,
    allow_errors: bool = False,
) -> FiFiClosureReport:
    report = evaluate_fi_fi_closure(
        ledger,
        supported_event_ids=supported_event_ids,
        allow_errors=allow_errors,
    )
    if not report.passed:
        codes = ", ".join(blocker.code for blocker in report.blockers)
        raise ValueError(f"FI-FI closure gate blocked: {codes}")
    return report


def write_fi_fi_closure_report(report: FiFiClosureReport, path: Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        json.dumps(report.to_dict(), ensure_ascii=False, sort_keys=True, indent=2) + "\n",
        encoding="utf-8",
    )


__all__ = [
    "FI_FI_CLOSURE_RULE_ID",
    "FiFiClosureBlocker",
    "FiFiClosureReport",
    "assert_fi_fi_closure",
    "evaluate_fi_fi_closure",
    "write_fi_fi_closure_report",
]
