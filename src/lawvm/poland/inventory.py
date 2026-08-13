"""Inventory-only acquisition accounting for Polish ELI metadata.

The inventory is deliberately a closed accounting surface: every local
metadata artifact becomes an accepted row or a rejected row with a finding.
An accepted metadata row is not a replay claim and does not authorize a later
operation.  Network fetching, XML/HTML parsing, and amendment lowering remain
outside this first milestone.
"""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass
from enum import StrEnum
from hashlib import sha256
from typing import cast

from lawvm.core.source_witness import DigestWitness, SourceWitness
from lawvm.poland.sources import (
    PolandActMetadata,
    PolandMetadataParseError,
    PolandSourceRole,
    parse_poland_act_metadata_bytes,
)
from lawvm.substrate.canonical_json import JsonValue


class PolandInventoryStatus(StrEnum):
    """Inventory disposition; neither status is a semantic replay result."""

    ACCEPTED_METADATA = "accepted_metadata"
    REJECTED_METADATA = "rejected_metadata"


@dataclass(frozen=True, slots=True)
class PolandMetadataArtifact:
    """One local API response handed to the inventory phase."""

    artifact_id: str
    locator: str
    payload: bytes

    def __post_init__(self) -> None:
        if not self.artifact_id:
            raise ValueError("PolandMetadataArtifact.artifact_id is required")
        if not self.locator:
            raise ValueError("PolandMetadataArtifact.locator is required")
        if type(self.payload) is not bytes:
            raise TypeError("PolandMetadataArtifact.payload must be bytes")


@dataclass(frozen=True, slots=True)
class PolandInventoryFinding:
    """A typed source/inventory finding retained beside its row."""

    finding_id: str
    artifact_id: str
    locator: str
    rule_id: str
    reason: str
    snippet: str
    blocking: bool = True
    strict_disposition: str = "block"
    quirks_disposition: str = "record"

    def __post_init__(self) -> None:
        required_fields = (
            ("finding_id", self.finding_id),
            ("artifact_id", self.artifact_id),
            ("locator", self.locator),
            ("rule_id", self.rule_id),
            ("reason", self.reason),
        )
        for name, value in required_fields:
            if not value:
                raise ValueError(f"PolandInventoryFinding.{name} is required")
        if len(self.snippet) > 400:
            object.__setattr__(self, "snippet", self.snippet[:400])

    def to_jsonable(self) -> dict[str, JsonValue]:
        return {
            "finding_id": self.finding_id,
            "artifact_id": self.artifact_id,
            "locator": self.locator,
            "rule_id": self.rule_id,
            "reason": self.reason,
            "snippet": self.snippet,
            "blocking": self.blocking,
            "strict_disposition": self.strict_disposition,
            "quirks_disposition": self.quirks_disposition,
        }


def _artifact_witness(artifact: PolandMetadataArtifact, *, source_unit_id: str = "") -> SourceWitness:
    preview = artifact.payload[:400].decode("utf-8", errors="replace")
    return SourceWitness(
        source_role=PolandSourceRole.API_METADATA.value,
        artifact_id=artifact.artifact_id,
        source_unit_id=source_unit_id,
        locator=artifact.locator,
        digest=DigestWitness(
            digest_algorithm="sha256",
            digest=sha256(artifact.payload).hexdigest(),
        ),
        bounded_preview=preview,
        source_lane="poland_eli_sejm_api",
        metadata={"replay_authorized": False},
    )


@dataclass(frozen=True, slots=True)
class PolandInventoryRow:
    """One conserved input row from the Poland metadata inventory."""

    row_id: str
    artifact_id: str
    locator: str
    status: PolandInventoryStatus
    metadata: PolandActMetadata | None
    source_witness: SourceWitness
    finding_id: str = ""

    def __post_init__(self) -> None:
        if not self.row_id or not self.artifact_id or not self.locator:
            raise ValueError("PolandInventoryRow identity fields are required")
        if self.status is PolandInventoryStatus.ACCEPTED_METADATA and self.metadata is None:
            raise ValueError("accepted Poland inventory rows require metadata")
        if self.status is PolandInventoryStatus.REJECTED_METADATA and not self.finding_id:
            raise ValueError("rejected Poland inventory rows require a finding_id")

    def to_jsonable(self) -> dict[str, JsonValue]:
        return {
            "row_id": self.row_id,
            "artifact_id": self.artifact_id,
            "locator": self.locator,
            "status": self.status.value,
            "metadata": self.metadata.to_jsonable() if self.metadata is not None else None,
            "source_witness": cast(JsonValue, self.source_witness.to_dict()),
            "finding_id": self.finding_id,
            "replay_authorized": False,
        }


@dataclass(frozen=True, slots=True)
class PolandInventoryReport:
    """Complete metadata inventory with accepted and rejected rows."""

    rows: tuple[PolandInventoryRow, ...]
    findings: tuple[PolandInventoryFinding, ...]

    def __post_init__(self) -> None:
        row_ids = [row.row_id for row in self.rows]
        if len(row_ids) != len(set(row_ids)):
            raise ValueError("PolandInventoryReport row ids must be unique")
        finding_ids = {finding.finding_id for finding in self.findings}
        for row in self.rows:
            if row.finding_id and row.finding_id not in finding_ids:
                raise ValueError(f"inventory row references unknown finding {row.finding_id!r}")

    @property
    def accepted_rows(self) -> tuple[PolandInventoryRow, ...]:
        return tuple(row for row in self.rows if row.status is PolandInventoryStatus.ACCEPTED_METADATA)

    @property
    def rejected_rows(self) -> tuple[PolandInventoryRow, ...]:
        return tuple(row for row in self.rows if row.status is PolandInventoryStatus.REJECTED_METADATA)

    def summary(self) -> dict[str, JsonValue]:
        return {
            "schema": "lawvm.poland.inventory.v0",
            "input_rows": len(self.rows),
            "accepted_metadata_rows": len(self.accepted_rows),
            "rejected_metadata_rows": len(self.rejected_rows),
            "finding_rows": len(self.findings),
            "claim_flags": {
                "replay_claims": False,
                "canonical_effect_claims": False,
                "dry_run_claims": False,
                "agreement_claims": False,
            },
        }

    def to_jsonable(self) -> dict[str, JsonValue]:
        return {
            "summary": self.summary(),
            "rows": [row.to_jsonable() for row in self.rows],
            "findings": [finding.to_jsonable() for finding in self.findings],
        }


def _finding_id(artifact: PolandMetadataArtifact, rule_id: str) -> str:
    locator_digest = sha256(artifact.locator.encode("utf-8")).hexdigest()[:16]
    return f"poland:{artifact.artifact_id}:{rule_id}:{locator_digest}"


def _row_id(artifact: PolandMetadataArtifact) -> str:
    payload_digest = sha256(artifact.payload).hexdigest()[:16]
    return f"poland:metadata:{artifact.artifact_id}:{payload_digest}"


def inventory_poland_metadata(
    artifacts: Iterable[PolandMetadataArtifact],
) -> PolandInventoryReport:
    """Parse every local metadata artifact and retain failures as rows/findings."""

    rows: list[PolandInventoryRow] = []
    findings: list[PolandInventoryFinding] = []
    seen_artifacts: set[str] = set()
    for artifact in artifacts:
        row_id = _row_id(artifact)
        if artifact.artifact_id in seen_artifacts:
            rule_id = "POLAND.INVENTORY_DUPLICATE_ARTIFACT"
            finding = PolandInventoryFinding(
                finding_id=_finding_id(artifact, rule_id),
                artifact_id=artifact.artifact_id,
                locator=artifact.locator,
                rule_id=rule_id,
                reason="artifact_id appeared more than once in one inventory input",
                snippet=artifact.locator,
            )
            findings.append(finding)
            rows.append(
                PolandInventoryRow(
                    row_id=f"{row_id}:duplicate:{len(rows)}",
                    artifact_id=artifact.artifact_id,
                    locator=artifact.locator,
                    status=PolandInventoryStatus.REJECTED_METADATA,
                    metadata=None,
                    source_witness=_artifact_witness(artifact),
                    finding_id=finding.finding_id,
                )
            )
            continue
        seen_artifacts.add(artifact.artifact_id)
        try:
            metadata = parse_poland_act_metadata_bytes(artifact.payload)
        except PolandMetadataParseError as exc:
            finding = PolandInventoryFinding(
                finding_id=_finding_id(artifact, exc.rule_id),
                artifact_id=artifact.artifact_id,
                locator=artifact.locator,
                rule_id=exc.rule_id,
                reason=f"{exc.path}: {exc.reason}",
                snippet=exc.snippet,
            )
            findings.append(finding)
            rows.append(
                PolandInventoryRow(
                    row_id=row_id,
                    artifact_id=artifact.artifact_id,
                    locator=artifact.locator,
                    status=PolandInventoryStatus.REJECTED_METADATA,
                    metadata=None,
                    source_witness=_artifact_witness(artifact),
                    finding_id=finding.finding_id,
                )
            )
            continue
        rows.append(
            PolandInventoryRow(
                row_id=row_id,
                artifact_id=artifact.artifact_id,
                locator=artifact.locator,
                status=PolandInventoryStatus.ACCEPTED_METADATA,
                metadata=metadata,
                source_witness=metadata.source_witness(source_bytes=artifact.payload),
            )
        )
    return PolandInventoryReport(rows=tuple(rows), findings=tuple(findings))


__all__ = [
    "PolandInventoryFinding",
    "PolandInventoryReport",
    "PolandInventoryRow",
    "PolandInventoryStatus",
    "PolandMetadataArtifact",
    "inventory_poland_metadata",
]
