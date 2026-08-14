"""Evidence-only census of EU relations exposed by the Polish ELI graph.

ELI relation rows can identify an EU directive, regulation, decision, or other
EU work associated with a Polish publication.  They are useful for discovery
and lineage, but they do not describe a Polish provision mutation or its
temporal effect.  This module therefore accounts for the relation surface
without resolving an EU identifier into replay authority.
"""

from __future__ import annotations

import re
from collections import Counter
from collections.abc import Iterable
from dataclasses import dataclass
from enum import StrEnum
from pathlib import Path
from typing import Protocol

from lawvm.poland.source_stack import PL_EU_RELATION_CATEGORIES
from lawvm.poland.sources import (
    PolandActMetadata,
    PolandMetadataParseError,
    parse_poland_act_metadata_bytes,
)
from lawvm.substrate.canonical_json import JsonValue


POLAND_EU_RELATION_CENSUS_SCHEMA = "lawvm.poland.eu_relation_census.v1"
_CELEX_LIKE_RE = re.compile(r"^(?:CELEX:)?[0-9]{4,}[A-Z][0-9]{4,}$")
_DETAIL_RE = re.compile(
    r"^https://api\.sejm\.gov\.pl/eli/acts/[A-Z][A-Z0-9_-]*/[0-9]{4}/[0-9]+$"
)


class PLEuIdentifierKind(StrEnum):
    """Shape classification, never a claim about the referenced work."""

    CELEX_LIKE = "celex_like"
    OPAQUE = "opaque"


class PLEuRelationCensusDisposition(StrEnum):
    """Terminal account status for one selected relation row."""

    CLASSIFIED = "classified"
    DUPLICATE_EDGE = "duplicate_edge"


@dataclass(frozen=True, slots=True)
class PLEuRelationCensusResidual:
    """A source-account issue retained beside, not instead of, relation rows."""

    locator: str
    rule_id: str
    reason: str
    snippet: str = ""

    def __post_init__(self) -> None:
        if not self.locator or not self.rule_id or not self.reason:
            raise ValueError("PLEuRelationCensusResidual identity fields are required")
        object.__setattr__(self, "reason", self.reason[:400])
        object.__setattr__(self, "snippet", self.snippet[:400])

    def to_jsonable(self) -> dict[str, JsonValue]:
        return {
            "schema": "lawvm.poland.eu_relation_census_residual.v1",
            "locator": self.locator,
            "rule_id": self.rule_id,
            "reason": self.reason,
            "snippet": self.snippet,
            "replay_authorized": False,
        }


@dataclass(frozen=True, slots=True)
class PLEuRelationCensusRow:
    """One ELI EU relation, including opaque identifier shape and date presence."""

    source_work_id: str
    relation_category: str
    target_identifier: str
    relation_date: str
    source_locator: str
    source_title: str
    identifier_kind: PLEuIdentifierKind
    disposition: PLEuRelationCensusDisposition
    rule_id: str

    def __post_init__(self) -> None:
        for name, value in (
            ("source_work_id", self.source_work_id),
            ("relation_category", self.relation_category),
            ("target_identifier", self.target_identifier),
            ("source_locator", self.source_locator),
            ("source_title", self.source_title),
            ("rule_id", self.rule_id),
        ):
            if not value:
                raise ValueError(f"PLEuRelationCensusRow.{name} is required")

    @property
    def has_relation_date(self) -> bool:
        return bool(self.relation_date)

    def to_jsonable(self) -> dict[str, JsonValue]:
        return {
            "schema": "lawvm.poland.eu_relation_census_row.v1",
            "source_work_id": self.source_work_id,
            "relation_category": self.relation_category,
            "target_identifier": self.target_identifier,
            "relation_date": self.relation_date,
            "source_locator": self.source_locator,
            "source_title": self.source_title,
            "identifier_kind": self.identifier_kind.value,
            "has_relation_date": self.has_relation_date,
            "disposition": self.disposition.value,
            "rule_id": self.rule_id,
            "replay_authorized": False,
        }


@dataclass(frozen=True, slots=True)
class PLEuRelationCensusReport:
    """Closed account for selected ELI EU-relation categories."""

    selected_categories: tuple[str, ...]
    source_metadata_count: int
    relation_count: int
    rows: tuple[PLEuRelationCensusRow, ...]
    category_counts: tuple[tuple[str, int], ...]
    identifier_kind_counts: tuple[tuple[str, int], ...]
    date_presence_counts: tuple[tuple[str, int], ...]
    disposition_counts: tuple[tuple[str, int], ...]
    residuals: tuple[PLEuRelationCensusResidual, ...]
    replay_authorized: bool = False

    def __post_init__(self) -> None:
        if self.source_metadata_count < 0 or self.relation_count < 0:
            raise ValueError("EU relation census counts must be non-negative")
        object.__setattr__(self, "selected_categories", tuple(self.selected_categories))
        object.__setattr__(self, "rows", tuple(self.rows))
        object.__setattr__(self, "category_counts", tuple(self.category_counts))
        object.__setattr__(self, "identifier_kind_counts", tuple(self.identifier_kind_counts))
        object.__setattr__(self, "date_presence_counts", tuple(self.date_presence_counts))
        object.__setattr__(self, "disposition_counts", tuple(self.disposition_counts))
        object.__setattr__(self, "residuals", tuple(self.residuals))
        if self.replay_authorized:
            raise ValueError("EU relation census cannot authorize replay")
        if self.relation_count != len(self.rows):
            raise ValueError("EU relation census relation_count must match rows")

    def to_jsonable(self) -> dict[str, JsonValue]:
        return {
            "schema": POLAND_EU_RELATION_CENSUS_SCHEMA,
            "selected_categories": list(self.selected_categories),
            "source_metadata_count": self.source_metadata_count,
            "relation_count": self.relation_count,
            "rows": [row.to_jsonable() for row in self.rows],
            "category_counts": [
                {"category": key, "count": count}
                for key, count in self.category_counts
            ],
            "identifier_kind_counts": [
                {"kind": key, "count": count}
                for key, count in self.identifier_kind_counts
            ],
            "date_presence_counts": [
                {"presence": key, "count": count}
                for key, count in self.date_presence_counts
            ],
            "disposition_counts": [
                {"disposition": key, "count": count}
                for key, count in self.disposition_counts
            ],
            "residuals": [residual.to_jsonable() for residual in self.residuals],
            "replay_authorized": False,
        }


class PLEuRelationCensusArchive(Protocol):
    def locators(self, pattern: str = "%") -> list[str]: ...

    def get(self, locator: str) -> bytes | None: ...


def _identifier_kind(identifier: str) -> PLEuIdentifierKind:
    return (
        PLEuIdentifierKind.CELEX_LIKE
        if _CELEX_LIKE_RE.fullmatch(identifier)
        else PLEuIdentifierKind.OPAQUE
    )


def census_poland_eu_relations(
    metadata: Iterable[PolandActMetadata],
    *,
    relation_categories: Iterable[str] = PL_EU_RELATION_CATEGORIES,
) -> PLEuRelationCensusReport:
    """Account for EU relation rows without resolving their legal meaning."""

    selected = frozenset(category for category in relation_categories if category)
    if not selected:
        raise ValueError("relation_categories must contain at least one category")
    metadata_rows = tuple(sorted(metadata, key=lambda item: item.act_id.canonical))
    rows: list[PLEuRelationCensusRow] = []
    residuals: list[PLEuRelationCensusResidual] = []
    seen_edges: set[tuple[str, str, str, str, str]] = set()
    for source in metadata_rows:
        source_id = source.act_id.canonical
        for reference in source.references:
            if reference.category not in selected:
                continue
            edge_key = (
                source_id,
                reference.category,
                reference.target_id,
                reference.effective_date,
                reference.article,
            )
            duplicate = edge_key in seen_edges
            seen_edges.add(edge_key)
            disposition = (
                PLEuRelationCensusDisposition.DUPLICATE_EDGE
                if duplicate
                else PLEuRelationCensusDisposition.CLASSIFIED
            )
            rule_id = (
                "POLAND.EU_RELATION.DUPLICATE_EDGE"
                if duplicate
                else "POLAND.EU_RELATION.CLASSIFIED"
            )
            if duplicate:
                residuals.append(
                    PLEuRelationCensusResidual(
                        locator=source.locator.api_metadata,
                        rule_id=rule_id,
                        reason="duplicate EU relation edge retained as a census row",
                        snippet=reference.target_id,
                    )
                )
            rows.append(
                PLEuRelationCensusRow(
                    source_work_id=source_id,
                    relation_category=reference.category,
                    target_identifier=reference.target_id,
                    relation_date=reference.effective_date,
                    source_locator=source.locator.api_metadata,
                    source_title=source.title,
                    identifier_kind=_identifier_kind(reference.target_id),
                    disposition=disposition,
                    rule_id=rule_id,
                )
            )
    category_counts = Counter(row.relation_category for row in rows)
    identifier_counts = Counter(row.identifier_kind.value for row in rows)
    date_counts = Counter(
        "present" if row.has_relation_date else "missing" for row in rows
    )
    disposition_counts = Counter(row.disposition.value for row in rows)
    return PLEuRelationCensusReport(
        selected_categories=tuple(sorted(selected)),
        source_metadata_count=len(metadata_rows),
        relation_count=len(rows),
        rows=tuple(rows),
        category_counts=tuple(sorted(category_counts.items())),
        identifier_kind_counts=tuple(sorted(identifier_counts.items())),
        date_presence_counts=tuple(sorted(date_counts.items())),
        disposition_counts=tuple(sorted(disposition_counts.items())),
        residuals=tuple(residuals),
    )


def _detail_locators(archive: PLEuRelationCensusArchive) -> tuple[str, ...]:
    return tuple(
        sorted(
            locator
            for locator in archive.locators("https://api.sejm.gov.pl/eli/acts/%/%")
            if _DETAIL_RE.fullmatch(locator)
        )
    )


def census_poland_eu_relations_farchive(path: Path) -> PLEuRelationCensusReport:
    """Run the EU-relation census over archived ELI detail responses."""

    from farchive import Farchive

    metadata: list[PolandActMetadata] = []
    residuals: list[PLEuRelationCensusResidual] = []
    with Farchive(path, readonly=True) as archive:
        for locator in _detail_locators(archive):
            payload = archive.get(locator)
            if payload is None:
                residuals.append(
                    PLEuRelationCensusResidual(
                        locator=locator,
                        rule_id="POLAND.EU_RELATION.DETAIL_MISSING",
                        reason="archived ELI detail locator has no payload",
                        snippet=locator,
                    )
                )
                continue
            try:
                metadata.append(parse_poland_act_metadata_bytes(payload))
            except PolandMetadataParseError as exc:
                residuals.append(
                    PLEuRelationCensusResidual(
                        locator=locator,
                        rule_id=exc.rule_id,
                        reason=exc.reason,
                        snippet=exc.snippet,
                    )
                )
    report = census_poland_eu_relations(metadata)
    if not residuals:
        return report
    return PLEuRelationCensusReport(
        selected_categories=report.selected_categories,
        source_metadata_count=report.source_metadata_count,
        relation_count=report.relation_count,
        rows=report.rows,
        category_counts=report.category_counts,
        identifier_kind_counts=report.identifier_kind_counts,
        date_presence_counts=report.date_presence_counts,
        disposition_counts=report.disposition_counts,
        residuals=(*report.residuals, *residuals),
    )


__all__ = [
    "PLEuIdentifierKind",
    "PLEuRelationCensusArchive",
    "PLEuRelationCensusDisposition",
    "PLEuRelationCensusReport",
    "PLEuRelationCensusResidual",
    "PLEuRelationCensusRow",
    "POLAND_EU_RELATION_CENSUS_SCHEMA",
    "census_poland_eu_relations",
    "census_poland_eu_relations_farchive",
]
