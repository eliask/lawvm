"""Evidence-only relation graph and reciprocal consistency audit for Poland.

ELI relation rows discover possible lineage and amendment edges.  This module
records their presence and asymmetry; it never turns a relation into a legal
operation or replay authorization.
"""

from __future__ import annotations

import re
from collections import Counter
from dataclasses import dataclass
from enum import StrEnum
from pathlib import Path
from typing import Protocol

from lawvm.poland.sources import PolandActMetadata, PolandMetadataParseError, parse_poland_act_metadata_bytes
from lawvm.substrate.canonical_json import JsonValue


POLAND_RELATION_AUDIT_SCHEMA = "lawvm.poland.relation_audit.v1"
_DETAIL_RE = re.compile(r"^https://api\.sejm\.gov\.pl/eli/acts/[A-Z][A-Z0-9_-]*/[0-9]{4}/[0-9]+$")


class PLRelationDisposition(StrEnum):
    RECIPROCAL = "reciprocal"
    TARGET_ABSENT = "target_absent_from_archive"
    RECIPROCAL_MISSING = "reciprocal_missing"
    UNPAIRED_CATEGORY = "unpaired_category"


class PLRelationArchive(Protocol):
    def locators(self, pattern: str = "%") -> list[str]: ...

    def get(self, locator: str) -> bytes | None: ...


@dataclass(frozen=True, slots=True)
class PLRelationAuditResidual:
    locator: str
    rule_id: str
    reason: str
    snippet: str = ""

    def __post_init__(self) -> None:
        if not self.locator or not self.rule_id or not self.reason:
            raise ValueError("PLRelationAuditResidual identity fields are required")
        object.__setattr__(self, "snippet", self.snippet[:400])

    def to_jsonable(self) -> dict[str, JsonValue]:
        return {
            "schema": "lawvm.poland.relation_audit_residual.v1",
            "locator": self.locator,
            "rule_id": self.rule_id,
            "reason": self.reason,
            "snippet": self.snippet,
            "replay_authorized": False,
        }


@dataclass(frozen=True, slots=True)
class PLRelationAuditRow:
    source_id: str
    category: str
    target_id: str
    target_present: bool
    expected_reciprocal_category: str
    reciprocal_present: bool
    disposition: PLRelationDisposition
    rule_id: str

    def to_jsonable(self) -> dict[str, JsonValue]:
        return {
            "schema": "lawvm.poland.relation_audit_row.v1",
            "source_id": self.source_id,
            "category": self.category,
            "target_id": self.target_id,
            "target_present": self.target_present,
            "expected_reciprocal_category": self.expected_reciprocal_category,
            "reciprocal_present": self.reciprocal_present,
            "disposition": self.disposition.value,
            "rule_id": self.rule_id,
            "replay_authorized": False,
        }


@dataclass(frozen=True, slots=True)
class PLRelationAuditReport:
    archive_path: str
    total_detail_locators: int
    parsed_detail_locators: int
    rows: tuple[PLRelationAuditRow, ...]
    disposition_counts: tuple[tuple[str, int], ...]
    category_counts: tuple[tuple[str, int], ...]
    residuals: tuple[PLRelationAuditResidual, ...]

    def to_jsonable(self) -> dict[str, JsonValue]:
        return {
            "schema": POLAND_RELATION_AUDIT_SCHEMA,
            "archive_path": self.archive_path,
            "total_detail_locators": self.total_detail_locators,
            "parsed_detail_locators": self.parsed_detail_locators,
            "rows": [row.to_jsonable() for row in self.rows],
            "disposition_counts": [{"disposition": key, "count": count} for key, count in self.disposition_counts],
            "category_counts": [{"category": key, "count": count} for key, count in self.category_counts],
            "residuals": [residual.to_jsonable() for residual in self.residuals],
            "replay_authorized": False,
        }


_RECIPROCAL_CATEGORY: dict[str, str] = {
    "Akty zmieniające": "Akty zmienione",
    "Akty zmienione": "Akty zmieniające",
    "Akty uchylające": "Uchylenia wynikające z",
    "Uchylenia wynikające z": "Akty uchylające",
    "Tekst jednolity dla aktu": "Inf. o tekście jednolitym",
    "Inf. o tekście jednolitym": "Tekst jednolity dla aktu",
}


def _detail_locators(archive: PLRelationArchive) -> tuple[str, ...]:
    return tuple(sorted(locator for locator in archive.locators("https://api.sejm.gov.pl/eli/acts/%/%") if _DETAIL_RE.fullmatch(locator)))


def audit_poland_relations(
    archive: PLRelationArchive,
    *,
    archive_path: str = "",
) -> PLRelationAuditReport:
    locators = _detail_locators(archive)
    metadata_by_id: dict[str, PolandActMetadata] = {}
    residuals: list[PLRelationAuditResidual] = []
    for locator in locators:
        payload = archive.get(locator)
        if payload is None:
            residuals.append(PLRelationAuditResidual(locator, "POLAND.RELATION_DETAIL_MISSING", "detail response is absent from the archive"))
            continue
        try:
            metadata = parse_poland_act_metadata_bytes(payload)
        except PolandMetadataParseError as exc:
            residuals.append(PLRelationAuditResidual(locator, exc.rule_id, exc.reason, exc.snippet))
            continue
        metadata_by_id[metadata.act_id.canonical] = metadata

    rows: list[PLRelationAuditRow] = []
    disposition_counts: Counter[str] = Counter()
    category_counts: Counter[str] = Counter()
    for source_id in sorted(metadata_by_id):
        metadata = metadata_by_id[source_id]
        references = metadata.references
        for reference in references:
            category_counts[reference.category] += 1
        for reference in references:
            reciprocal_category = _RECIPROCAL_CATEGORY.get(reference.category, "")
            target_present = reference.target_id in metadata_by_id
            reciprocal_present = False
            if target_present and reciprocal_category:
                target_metadata = metadata_by_id[reference.target_id]
                reciprocal_present = any(
                    candidate.category == reciprocal_category and candidate.target_id == source_id
                    for candidate in target_metadata.references
                )
            if not target_present:
                disposition = PLRelationDisposition.TARGET_ABSENT
                rule_id = "POLAND.RELATION.TARGET_ABSENT"
            elif not reciprocal_category:
                disposition = PLRelationDisposition.UNPAIRED_CATEGORY
                rule_id = "POLAND.RELATION.UNPAIRED_CATEGORY"
            elif reciprocal_present:
                disposition = PLRelationDisposition.RECIPROCAL
                rule_id = "POLAND.RELATION.RECIPROCAL_PRESENT"
            else:
                disposition = PLRelationDisposition.RECIPROCAL_MISSING
                rule_id = "POLAND.RELATION.RECIPROCAL_MISSING"
            disposition_counts[disposition.value] += 1
            rows.append(
                PLRelationAuditRow(
                    source_id=source_id,
                    category=reference.category,
                    target_id=reference.target_id,
                    target_present=target_present,
                    expected_reciprocal_category=reciprocal_category,
                    reciprocal_present=reciprocal_present,
                    disposition=disposition,
                    rule_id=rule_id,
                )
            )
    return PLRelationAuditReport(
        archive_path=archive_path,
        total_detail_locators=len(locators),
        parsed_detail_locators=len(metadata_by_id),
        rows=tuple(rows),
        disposition_counts=tuple(sorted(disposition_counts.items())),
        category_counts=tuple(sorted(category_counts.items())),
        residuals=tuple(residuals),
    )


def audit_poland_farchive(path: Path) -> PLRelationAuditReport:
    from farchive import Farchive

    with Farchive(path, readonly=True) as archive:
        return audit_poland_relations(archive, archive_path=str(path))


__all__ = [
    "PLRelationAuditReport",
    "PLRelationAuditResidual",
    "PLRelationAuditRow",
    "PLRelationDisposition",
    "POLAND_RELATION_AUDIT_SCHEMA",
    "audit_poland_farchive",
    "audit_poland_relations",
]
