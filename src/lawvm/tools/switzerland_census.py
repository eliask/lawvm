"""Bounded Swiss AKN/schema census over immutable farchive bytes."""

from __future__ import annotations

import hashlib
import json
from collections import Counter
from dataclasses import dataclass
from pathlib import Path
from typing import ClassVar

from lawvm.switzerland.acquisition import open_ch_farchive
from lawvm.switzerland.source_tree import parse_source_document
from lawvm.switzerland.sources import (
    CHArtifactRole,
    CHArtifactWitness,
    CHLanguage,
    CHManifestationRelation,
    CHSourceRole,
)


@dataclass(frozen=True, slots=True)
class CHCensusSummary:
    manifest_dir: str
    db_path: str
    limit: int
    artifacts_considered: int
    parsed_artifacts: int
    unreadable_artifacts: int
    archived_bytes: int
    source_units: int
    languages: tuple[str, ...]
    element_counts: tuple[tuple[str, int], ...]
    unknown_elements: tuple[tuple[str, int], ...]
    finding_counts: tuple[tuple[str, int], ...]

    authorizes_mutation: ClassVar[bool] = False
    replay_authorized: ClassVar[bool] = False

    def to_jsonable(self) -> dict[str, object]:
        return {
            "schema": "lawvm.ch.source_census.v1",
            "manifest_dir": self.manifest_dir,
            "db_path": self.db_path,
            "limit": self.limit,
            "artifacts_considered": self.artifacts_considered,
            "parsed_artifacts": self.parsed_artifacts,
            "unreadable_artifacts": self.unreadable_artifacts,
            "archived_bytes": self.archived_bytes,
            "source_units": self.source_units,
            "languages": list(self.languages),
            "element_counts": {key: value for key, value in self.element_counts},
            "unknown_elements": {key: value for key, value in self.unknown_elements},
            "finding_counts": {key: value for key, value in self.finding_counts},
            "replay_claim": False,
            "authorizes_mutation": False,
            "replay_authorized": False,
        }


def _artifact_from_row(row: dict[str, object]) -> CHArtifactWitness:
    byte_length = row["byte_length"]
    if not isinstance(byte_length, int):
        raise ValueError("artifact byte_length is not an integer")
    return CHArtifactWitness(
        work_uri=str(row["work_uri"]),
        expression_uri=str(row["expression_uri"]),
        manifestation_uri=str(row["manifestation_uri"]),
        exemplar_uri=str(row["exemplar_uri"]),
        exemplar_relation=CHManifestationRelation(str(row["exemplar_relation"])),
        language=CHLanguage(str(row["language"])),
        media_type=str(row["media_type"]),
        source_role=CHSourceRole(str(row["source_role"])),
        artifact_role=CHArtifactRole(str(row["artifact_role"])),
        retrieved_at=str(row["retrieved_at"]),
        archive_locator=str(row["archive_locator"]),
        sha256=str(row["sha256"]),
        byte_length=byte_length,
    )


def run_census(
    manifest_dir: Path,
    *,
    db_path: Path | None = None,
    limit: int = 60,
) -> CHCensusSummary:
    """Parse at most the requested number of XML artifacts."""

    if not isinstance(manifest_dir, Path) or not isinstance(limit, int) or limit < 1:
        raise ValueError("manifest_dir and positive limit are required")
    rows: list[CHArtifactWitness] = []
    seen: set[str] = set()
    manifest_path = manifest_dir / "artifact_manifest.jsonl"
    if manifest_path.exists():
        for line in manifest_path.read_text(encoding="utf-8").splitlines():
            if not line.strip():
                continue
            raw = json.loads(line)
            if not isinstance(raw, dict) or raw.get("schema") != "lawvm.ch.artifact_witness.v0":
                continue
            if raw.get("artifact_role") not in {CHArtifactRole.CLASSIFIED_XML.value, CHArtifactRole.OFFICIAL_XML.value}:
                continue
            artifact = _artifact_from_row(raw)
            if artifact.artifact_id in seen:
                continue
            seen.add(artifact.artifact_id)
            rows.append(artifact)
            if len(rows) >= limit:
                break
    elements: Counter[str] = Counter()
    unknown: Counter[str] = Counter()
    findings: Counter[str] = Counter()
    parsed = 0
    unreadable = 0
    archived_bytes = 0
    source_units = 0
    languages: set[str] = set()
    archive = open_ch_farchive(db_path, readonly=True)
    try:
        for artifact in rows:
            raw = archive.get(artifact.archive_locator)
            if raw is None or hashlib.sha256(raw).hexdigest() != artifact.sha256.removeprefix("sha256:"):
                unreadable += 1
                continue
            try:
                document = parse_source_document(artifact, raw)
            except (ValueError, OSError):
                unreadable += 1
                continue
            parsed += 1
            archived_bytes += len(raw)
            source_units += len(document.units)
            languages.add(document.language.value)
            elements.update(unit.local_name for unit in document.units)
            unknown.update(unit.local_name for unit in document.units if unit.kind.value == "unknown")
            findings.update(finding.rule_id for finding in document.findings)
    finally:
        archive.close()
    return CHCensusSummary(
        manifest_dir=str(manifest_dir),
        db_path=str(db_path or "data/switzerland.farchive"),
        limit=limit,
        artifacts_considered=len(rows),
        parsed_artifacts=parsed,
        unreadable_artifacts=unreadable,
        archived_bytes=archived_bytes,
        source_units=source_units,
        languages=tuple(sorted(languages)),
        element_counts=tuple(sorted(elements.items())),
        unknown_elements=tuple(sorted(unknown.items())),
        finding_counts=tuple(sorted(findings.items())),
    )


__all__ = ["CHCensusSummary", "run_census"]
