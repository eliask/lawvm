"""Typed source-clause temporal evidence for the Polish frontend.

ELI metadata dates are useful candidates and cross-checks, but they are not a
license to invent an effective date.  This module records the result of the
Polish commencement parser together with the candidate metadata value so a
later timeline phase can make an explicit, source-backed admission.
"""

from __future__ import annotations

from dataclasses import dataclass
from enum import StrEnum
from typing import cast

from lawvm.poland.amendment_ast import PLSourceSpan
from lawvm.poland.commencement import (
    PLCommencementKind,
    PLCommencementRule,
    parse_poland_commencement_clause,
    resolve_publication_relative_date,
)
from lawvm.substrate.canonical_json import JsonValue


POLAND_TEMPORAL_EVIDENCE_SCHEMA = "lawvm.poland.temporal_evidence.v1"


class PLTemporalEvidenceDisposition(StrEnum):
    PROVED = "proved"
    PENDING = "pending"
    RESIDUAL = "residual"


@dataclass(frozen=True, slots=True)
class PLTemporalFinding:
    rule_id: str
    reason: str
    blocking: bool = False
    replay_authorized: bool = False

    def __post_init__(self) -> None:
        if not self.rule_id or not self.reason:
            raise ValueError("PLTemporalFinding requires rule_id and reason")
        if self.replay_authorized:
            raise ValueError("temporal findings cannot authorize replay")

    def to_jsonable(self) -> dict[str, JsonValue]:
        return {
            "schema": "lawvm.poland.temporal_finding.v1",
            "rule_id": self.rule_id,
            "reason": self.reason,
            "blocking": self.blocking,
            "replay_authorized": False,
        }


@dataclass(frozen=True, slots=True)
class PLTemporalEvidence:
    source_text: str
    source_span: PLSourceSpan | None
    disposition: PLTemporalEvidenceDisposition
    rule: PLCommencementRule | None
    effective_date: str
    metadata_candidate_date: str
    pending_condition: str
    residual_reason: str
    findings: tuple[PLTemporalFinding, ...] = ()
    replay_authorized: bool = False

    def __post_init__(self) -> None:
        if not self.source_text:
            raise ValueError("temporal evidence must retain source text")
        if self.disposition is PLTemporalEvidenceDisposition.PROVED and not self.effective_date:
            raise ValueError("proved temporal evidence requires effective_date")
        if self.disposition is PLTemporalEvidenceDisposition.PENDING and not self.pending_condition:
            raise ValueError("pending temporal evidence requires pending_condition")
        if self.disposition is PLTemporalEvidenceDisposition.RESIDUAL and not self.residual_reason:
            raise ValueError("temporal residual requires residual_reason")
        if self.replay_authorized:
            raise ValueError("temporal evidence cannot authorize replay")
        object.__setattr__(self, "findings", tuple(self.findings))

    def to_jsonable(self) -> dict[str, JsonValue]:
        return {
            "schema": POLAND_TEMPORAL_EVIDENCE_SCHEMA,
            "source_text": self.source_text,
            "source_span": cast(JsonValue, self.source_span.to_jsonable())
            if self.source_span is not None
            else None,
            "disposition": self.disposition.value,
            "rule": {
                "kind": self.rule.kind.value,
                "rule_id": self.rule.rule_id,
                "fixed_date": self.rule.fixed_date,
                "relative_days": self.rule.relative_days,
                "external_event": self.rule.external_event,
            }
            if self.rule is not None
            else None,
            "effective_date": self.effective_date,
            "metadata_candidate_date": self.metadata_candidate_date,
            "pending_condition": self.pending_condition,
            "residual_reason": self.residual_reason,
            "findings": [finding.to_jsonable() for finding in self.findings],
            "replay_authorized": False,
        }


def build_poland_temporal_evidence(
    source_text: str,
    *,
    source_span: PLSourceSpan | None = None,
    publication_date: str = "",
    metadata_candidate_date: str = "",
) -> PLTemporalEvidence:
    """Parse one source-owned commencement clause and retain metadata drift."""

    parsed = parse_poland_commencement_clause(source_text, source_span=source_span)
    if parsed.rule is None:
        residual = parsed.residual
        if residual is None:
            raise AssertionError("commencement parser returned neither rule nor residual")
        return PLTemporalEvidence(
            source_text=source_text,
            source_span=source_span,
            disposition=PLTemporalEvidenceDisposition.RESIDUAL,
            rule=None,
            effective_date="",
            metadata_candidate_date=metadata_candidate_date,
            pending_condition="",
            residual_reason=residual.reason,
        )

    rule = parsed.rule
    findings: list[PLTemporalFinding] = []
    if rule.kind is PLCommencementKind.EXTERNAL_EVENT:
        return PLTemporalEvidence(
            source_text=source_text,
            source_span=source_span,
            disposition=PLTemporalEvidenceDisposition.PENDING,
            rule=rule,
            effective_date="",
            metadata_candidate_date=metadata_candidate_date,
            pending_condition=rule.external_event,
            residual_reason="",
        )
    if rule.kind in {
        PLCommencementKind.PUBLICATION_DAY,
        PLCommencementKind.PUBLICATION_RELATIVE_DAYS,
    }:
        if not publication_date:
            return PLTemporalEvidence(
                source_text=source_text,
                source_span=source_span,
                disposition=PLTemporalEvidenceDisposition.PENDING,
                rule=rule,
                effective_date="",
                metadata_candidate_date=metadata_candidate_date,
                pending_condition="publication date is required to resolve the source rule",
                residual_reason="",
            )
        effective_date = resolve_publication_relative_date(rule, publication_date)
    else:
        effective_date = rule.fixed_date

    if metadata_candidate_date and metadata_candidate_date != effective_date:
        findings.append(
            PLTemporalFinding(
                rule_id="POLAND.TEMPORAL.METADATA_CANDIDATE_DISAGREES",
                reason=(
                    f"source clause proves {effective_date}, while ELI metadata candidate is "
                    f"{metadata_candidate_date}; metadata was not promoted"
                ),
            )
        )
    return PLTemporalEvidence(
        source_text=source_text,
        source_span=source_span,
        disposition=PLTemporalEvidenceDisposition.PROVED,
        rule=rule,
        effective_date=effective_date,
        metadata_candidate_date=metadata_candidate_date,
        pending_condition="",
        residual_reason="",
        findings=tuple(findings),
    )


__all__ = [
    "PLTemporalEvidence",
    "PLTemporalEvidenceDisposition",
    "PLTemporalFinding",
    "POLAND_TEMPORAL_EVIDENCE_SCHEMA",
    "build_poland_temporal_evidence",
]
