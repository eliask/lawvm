"""Source-correction events, kept separate from amendatory effects."""

from __future__ import annotations

from collections import Counter
from dataclasses import dataclass
from enum import StrEnum
from typing import Iterable, Optional

from lawvm.poland.amendment_ast import PLSourceSpan
from lawvm.poland.sources import PolandActMetadata
from lawvm.substrate.canonical_json import JsonValue


POLAND_CORRECTIONS_SCHEMA = "lawvm.poland.corrections.v1"
_CORRECTION_CATEGORIES = frozenset({"Sprostowania", "Sprostowanie"})
_CORRECTION_TYPES = frozenset({"Sprostowanie", "Obwieszczenie o sprostowaniu"})


class PLCorrectionManifestation(StrEnum):
    ORIGINAL_PUBLICATION = "original_publication"
    CONSOLIDATED_TEXT = "consolidated_text"
    HTML = "html"
    PDF = "pdf"


@dataclass(frozen=True, slots=True)
class PLSourceCorrection:
    correction_notice_id: str
    target_publication_id: str
    target_manifestation: PLCorrectionManifestation
    corrected_span: Optional[PLSourceSpan]
    original_content: str
    corrected_content: str
    source_text: str
    rule_id: str = "POLAND.CORRECTION.SOURCE_NOTICE"
    legal_effect_status: str = "source_correction"
    replay_authorized: bool = False

    def __post_init__(self) -> None:
        if not self.correction_notice_id.strip() or not self.target_publication_id.strip():
            raise ValueError("correction identities must be non-empty")
        if not isinstance(self.target_manifestation, PLCorrectionManifestation):
            raise TypeError("target_manifestation must be PLCorrectionManifestation")
        if not self.source_text:
            raise ValueError("source correction must retain source text")
        if self.replay_authorized:
            raise ValueError("source corrections are not amendatory replay authority")


class PLCorrectionCandidateDisposition(StrEnum):
    TARGET_DECLARED = "target_declared"


@dataclass(frozen=True, slots=True)
class PLCorrectionCandidate:
    """A typed metadata discovery row for a source-correction notice."""

    correction_notice_id: str
    target_publication_id: str
    source_title: str
    source_locator: str
    relation_category: str
    relation_date: str
    article: str
    disposition: PLCorrectionCandidateDisposition
    rule_id: str = "POLAND.CORRECTION.CANDIDATE_FROM_METADATA"
    replay_authorized: bool = False

    def __post_init__(self) -> None:
        for name, value in (
            ("correction_notice_id", self.correction_notice_id),
            ("target_publication_id", self.target_publication_id),
            ("source_title", self.source_title),
            ("source_locator", self.source_locator),
            ("relation_category", self.relation_category),
            ("rule_id", self.rule_id),
        ):
            if not value:
                raise ValueError(f"PLCorrectionCandidate.{name} is required")
        if self.replay_authorized:
            raise ValueError("correction candidates cannot authorize replay")

    def to_jsonable(self) -> dict[str, JsonValue]:
        return {
            "schema": "lawvm.poland.correction_candidate.v1",
            "correction_notice_id": self.correction_notice_id,
            "target_publication_id": self.target_publication_id,
            "source_title": self.source_title,
            "source_locator": self.source_locator,
            "relation_category": self.relation_category,
            "relation_date": self.relation_date,
            "article": self.article,
            "disposition": self.disposition.value,
            "rule_id": self.rule_id,
            "replay_authorized": False,
        }


@dataclass(frozen=True, slots=True)
class PLCorrectionDiscoveryResidual:
    source_publication_id: str
    source_title: str
    rule_id: str
    reason: str

    def __post_init__(self) -> None:
        if not self.source_publication_id or not self.source_title or not self.rule_id or not self.reason:
            raise ValueError("correction discovery residual fields are required")
        object.__setattr__(self, "source_title", self.source_title[:400])
        object.__setattr__(self, "reason", self.reason[:400])

    def to_jsonable(self) -> dict[str, JsonValue]:
        return {
            "schema": "lawvm.poland.correction_discovery_residual.v1",
            "source_publication_id": self.source_publication_id,
            "source_title": self.source_title,
            "rule_id": self.rule_id,
            "reason": self.reason,
            "replay_authorized": False,
        }


@dataclass(frozen=True, slots=True)
class PLCorrectionDiscoveryReport:
    candidates: tuple[PLCorrectionCandidate, ...]
    residuals: tuple[PLCorrectionDiscoveryResidual, ...]
    disposition_counts: tuple[tuple[str, int], ...]
    replay_authorized: bool = False

    def __post_init__(self) -> None:
        object.__setattr__(self, "candidates", tuple(self.candidates))
        object.__setattr__(self, "residuals", tuple(self.residuals))
        if self.replay_authorized:
            raise ValueError("correction discovery cannot authorize replay")

    def to_jsonable(self) -> dict[str, JsonValue]:
        return {
            "schema": "lawvm.poland.correction_discovery.v1",
            "candidates": [candidate.to_jsonable() for candidate in self.candidates],
            "residuals": [residual.to_jsonable() for residual in self.residuals],
            "disposition_counts": [
                {"disposition": disposition, "count": count}
                for disposition, count in self.disposition_counts
            ],
            "replay_authorized": False,
        }


def discover_poland_source_corrections(
    metadata: Iterable[PolandActMetadata],
) -> PLCorrectionDiscoveryReport:
    """Discover correction notices from typed metadata fields only.

    A title or act type identifies a candidate source lane; the relation row is
    still required to name the target.  No corrected content is invented here.
    """

    candidates: list[PLCorrectionCandidate] = []
    residuals: list[PLCorrectionDiscoveryResidual] = []
    for row in sorted(metadata, key=lambda value: value.act_id.canonical):
        correction_refs = tuple(
            reference for reference in row.references if reference.category in _CORRECTION_CATEGORIES
        )
        is_candidate = row.act_type in _CORRECTION_TYPES or bool(correction_refs)
        if not is_candidate:
            continue
        if not correction_refs:
            residuals.append(
                PLCorrectionDiscoveryResidual(
                    source_publication_id=row.act_id.canonical,
                    source_title=row.title,
                    rule_id="POLAND.CORRECTION.TARGET_UNRESOLVED",
                    reason="correction candidate has no typed Sprostowanie relation target",
                )
            )
            continue
        for reference in correction_refs:
            candidates.append(
                PLCorrectionCandidate(
                    correction_notice_id=row.act_id.canonical,
                    target_publication_id=reference.target_id,
                    source_title=row.title,
                    source_locator=row.locator.api_metadata,
                    relation_category=reference.category,
                    relation_date=reference.effective_date,
                    article=reference.article,
                    disposition=PLCorrectionCandidateDisposition.TARGET_DECLARED,
                )
            )
    counts = Counter(candidate.disposition.value for candidate in candidates)
    return PLCorrectionDiscoveryReport(
        candidates=tuple(candidates),
        residuals=tuple(residuals),
        disposition_counts=tuple(sorted(counts.items())),
    )


def build_poland_source_correction(
    *,
    correction_notice_id: str,
    target_publication_id: str,
    target_manifestation: PLCorrectionManifestation,
    original_content: str,
    corrected_content: str,
    source_text: str,
    corrected_span: Optional[PLSourceSpan] = None,
) -> PLSourceCorrection:
    if not original_content or not corrected_content:
        raise ValueError(
            "POLAND.CORRECTION.CONTENT_REQUIRED: source correction requires both old and new content"
        )
    return PLSourceCorrection(
        correction_notice_id=correction_notice_id,
        target_publication_id=target_publication_id,
        target_manifestation=target_manifestation,
        corrected_span=corrected_span,
        original_content=original_content,
        corrected_content=corrected_content,
        source_text=source_text,
    )


__all__ = [
    "PLCorrectionManifestation",
    "PLCorrectionCandidate",
    "PLCorrectionCandidateDisposition",
    "PLCorrectionDiscoveryReport",
    "PLCorrectionDiscoveryResidual",
    "PLSourceCorrection",
    "POLAND_CORRECTIONS_SCHEMA",
    "build_poland_source_correction",
    "discover_poland_source_corrections",
]
