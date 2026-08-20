"""Small typed finding ledger for Poland phase outputs."""

from __future__ import annotations

from dataclasses import dataclass
from enum import StrEnum
from collections.abc import Iterable


POLAND_FINDINGS_SCHEMA = "lawvm.poland.findings.v1"


class PLFindingSeverity(StrEnum):
    OBSERVATION = "observation"
    RESIDUAL = "residual"
    VIOLATION = "violation"


@dataclass(frozen=True, slots=True)
class PLFinding:
    finding_id: str
    rule_id: str
    phase: str
    severity: PLFindingSeverity
    reason: str
    source_text: str = ""
    op_id: str = ""
    blocking: bool = False
    replay_authorized: bool = False

    def __post_init__(self) -> None:
        fields = (
            ("finding_id", self.finding_id),
            ("rule_id", self.rule_id),
            ("phase", self.phase),
            ("reason", self.reason),
        )
        for name, value in fields:
            if not isinstance(value, str) or not value.strip():
                raise ValueError(f"PLFinding.{name} must be non-empty")
        if not isinstance(self.severity, PLFindingSeverity):
            raise TypeError("PLFinding.severity must be PLFindingSeverity")
        if self.replay_authorized:
            raise ValueError("findings cannot authorize replay")

    def to_jsonable(self) -> dict[str, object]:
        return {
            "schema": POLAND_FINDINGS_SCHEMA,
            "finding_id": self.finding_id,
            "rule_id": self.rule_id,
            "phase": self.phase,
            "severity": self.severity.value,
            "reason": self.reason,
            "source_text": self.source_text[:400],
            "op_id": self.op_id,
            "blocking": self.blocking,
            "replay_authorized": False,
        }


@dataclass(frozen=True, slots=True)
class PLFindingLedger:
    findings: tuple[PLFinding, ...] = ()

    def __post_init__(self) -> None:
        object.__setattr__(self, "findings", tuple(self.findings))

    def extend(self, findings: Iterable[PLFinding]) -> "PLFindingLedger":
        return PLFindingLedger(findings=(*self.findings, *tuple(findings)))

    @property
    def blocking_count(self) -> int:
        return sum(1 for finding in self.findings if finding.blocking)


__all__ = [
    "PLFinding",
    "PLFindingLedger",
    "PLFindingSeverity",
    "POLAND_FINDINGS_SCHEMA",
]
