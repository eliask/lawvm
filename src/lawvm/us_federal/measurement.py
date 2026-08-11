"""Typed, reproducible measurement accounts for the U.S. federal bench.

The U.S. bench has historically emitted two useful but separate surfaces:
``BenchReport`` (window-level counts) and ``USEvidencePackReport`` (flattened
evidence rows).  This module joins them without re-running lowering or deriving
semantic authority from the oracle.  The resulting account is an evidence-plane
artifact with three deliberately separate parts:

* a typed window census (including skipped windows);
* a stable row stream carrying raw firing and terminal-disposition counts; and
* a compact projection whose identity/disposition pairs are verified against the
  full stream.

The account is not a coverage claim.  It is a reproducible census of what the
current dry-run emitted, with unresolved source-span identity retained as a
typed status instead of being silently assigned a row ordinal.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import unicodedata
from collections import Counter
from dataclasses import dataclass
from enum import StrEnum
from pathlib import Path
from typing import Iterable, Mapping, Sequence, cast

from lawvm.core.evidence_contracts import (
    CorpusFindingEvidenceRow,
    CorpusOperationEvidenceRow,
)
from lawvm.substrate.canonical_json import JsonValue, canonical_json_bytes
from lawvm.us_federal.bench import (
    BenchReport,
    WindowResult,
    WindowStatus,
    load_corpus,
    run_bench,
    run_bench_parallel,
)
from lawvm.us_federal.evidence_pack import USEvidencePackReport
from lawvm.us_federal.source_account import USOfficialManifestationLadder
from lawvm.us_federal.sources import UsArchiveReader, open_us_federal_farchive


MEASUREMENT_SCHEMA = "us_federal.measurement.v1"
MEASUREMENT_PARITY_RULE_ID = "us_measurement_compact_full_parity"
MEASUREMENT_DUPLICATE_ROW_RULE_ID = "us_measurement_duplicate_row_identity"
SOURCE_OCCURRENCE_INCOMPLETE_RULE_ID = "us_measurement_source_occurrence_span_unavailable"


class MeasurementRowKind(StrEnum):
    """Closed row-kind vocabulary for the measurement account."""

    OPERATION = "operation"
    FINDING = "finding"


class SourceOccurrenceStatus(StrEnum):
    """Whether the source occurrence has an explicit source span witness."""

    PROVED = "proved"
    INCOMPLETE = "incomplete"


@dataclass(frozen=True, slots=True)
class SourceOccurrenceIdentity:
    """Stable source occurrence identity for census purposes.

    ``source_span`` is intentionally a string witness rather than a positional
    row index.  When an upstream row does not yet carry a span, the identity is
    still useful for grouping but is marked ``INCOMPLETE`` and the account keeps
    that residual visible.
    """

    source_artifact_id: str
    source_span: str
    construction_family: str
    normalized_surface: str
    status: SourceOccurrenceStatus = SourceOccurrenceStatus.PROVED

    def __post_init__(self) -> None:
        for name, value in (
            ("source_artifact_id", self.source_artifact_id),
            ("construction_family", self.construction_family),
        ):
            if not isinstance(value, str) or not value.strip():
                raise ValueError(f"{name} must be a non-empty string")
        if not isinstance(self.source_span, str):
            raise TypeError("source_span must be a string")
        if not isinstance(self.normalized_surface, str):
            raise TypeError("normalized_surface must be a string")
        if not isinstance(self.status, SourceOccurrenceStatus):
            raise TypeError("status must be SourceOccurrenceStatus")
        object.__setattr__(self, "source_artifact_id", self.source_artifact_id.strip())
        object.__setattr__(self, "construction_family", self.construction_family.strip())
        object.__setattr__(self, "source_span", self.source_span.strip())
        object.__setattr__(self, "normalized_surface", _normalize_surface(self.normalized_surface))

    @property
    def key(self) -> str:
        """Content-addressed identity; never based on row/list order."""

        body: dict[str, JsonValue] = {
            "source_artifact_id": self.source_artifact_id,
            "source_span": self.source_span,
            "construction_family": self.construction_family,
            "normalized_surface": self.normalized_surface,
            "status": self.status.value,
        }
        return "sha256:" + hashlib.sha256(canonical_json_bytes(body)).hexdigest()

    def to_jsonable(self) -> dict[str, JsonValue]:
        return {
            "key": self.key,
            "source_artifact_id": self.source_artifact_id,
            "source_span": self.source_span,
            "construction_family": self.construction_family,
            "normalized_surface": self.normalized_surface,
            "status": self.status.value,
        }


@dataclass(frozen=True, slots=True)
class MeasurementWindow:
    """Terminal window census row, including typed skips."""

    key: str
    title: int
    before_year: int
    after_year: int
    include: bool
    status: str
    skip_rule_id: str = ""
    derived_window_law_count: int = 0
    oracle_changed: int = 0
    claimed: int = 0
    agreements: int = 0
    partial: bool = False
    source_status: str = ""
    source_requested: int = 0
    source_available: int = 0
    source_unavailable: int = 0

    def to_jsonable(self) -> dict[str, JsonValue]:
        return {
            "key": self.key,
            "title": self.title,
            "before_year": self.before_year,
            "after_year": self.after_year,
            "include": self.include,
            "status": self.status,
            "skip_rule_id": self.skip_rule_id,
            "derived_window_law_count": self.derived_window_law_count,
            "oracle_changed": self.oracle_changed,
            "claimed": self.claimed,
            "agreements": self.agreements,
            "partial": self.partial,
            "source_status": self.source_status,
            "source_requested": self.source_requested,
            "source_available": self.source_available,
            "source_unavailable": self.source_unavailable,
        }


@dataclass(frozen=True, slots=True)
class MeasurementRow:
    """One stable row in the full measurement artifact."""

    row_id: str
    window_key: str
    row_kind: MeasurementRowKind
    disposition: str
    source_occurrence: SourceOccurrenceIdentity
    source_occurrence_key: str
    source_occurrence_status: SourceOccurrenceStatus
    title: int
    section_key: str
    operation_family: str
    oracle_changed: bool
    evidence_status: str

    def __post_init__(self) -> None:
        if not self.row_id or not self.window_key:
            raise ValueError("measurement row identity must be non-empty")
        if self.source_occurrence_key != self.source_occurrence.key:
            raise ValueError("source_occurrence_key must match source_occurrence.key")
        if self.source_occurrence_status is not self.source_occurrence.status:
            raise ValueError("source occurrence status must be carried consistently")

    def to_jsonable(self) -> dict[str, JsonValue]:
        return {
            "row_id": self.row_id,
            "window_key": self.window_key,
            "row_kind": self.row_kind.value,
            "disposition": self.disposition,
            "source_occurrence": self.source_occurrence.to_jsonable(),
            "source_occurrence_key": self.source_occurrence_key,
            "source_occurrence_status": self.source_occurrence_status.value,
            "title": self.title,
            "section_key": self.section_key,
            "operation_family": self.operation_family,
            "oracle_changed": self.oracle_changed,
            "evidence_status": self.evidence_status,
        }


@dataclass(frozen=True, slots=True)
class CompactMeasurementRow:
    """The intentionally small compact projection of one full row."""

    row_id: str
    disposition: str
    source_occurrence_key: str
    row_kind: MeasurementRowKind

    def to_jsonable(self) -> dict[str, JsonValue]:
        return {
            "row_id": self.row_id,
            "disposition": self.disposition,
            "source_occurrence_key": self.source_occurrence_key,
            "row_kind": self.row_kind.value,
        }


@dataclass(frozen=True, slots=True)
class MeasurementParity:
    """Proof result for compact/full projection parity."""

    rule_id: str
    full_row_count: int
    compact_row_count: int
    missing_row_ids: tuple[str, ...] = ()
    extra_row_ids: tuple[str, ...] = ()
    disposition_mismatches: tuple[str, ...] = ()
    duplicate_row_ids: tuple[str, ...] = ()

    @property
    def ok(self) -> bool:
        return not (
            self.missing_row_ids
            or self.extra_row_ids
            or self.disposition_mismatches
            or self.duplicate_row_ids
        ) and self.full_row_count == self.compact_row_count

    def to_jsonable(self) -> dict[str, JsonValue]:
        return {
            "rule_id": self.rule_id,
            "status": "proved" if self.ok else "blocked",
            "full_row_count": self.full_row_count,
            "compact_row_count": self.compact_row_count,
            "missing_row_ids": list(self.missing_row_ids),
            "extra_row_ids": list(self.extra_row_ids),
            "disposition_mismatches": list(self.disposition_mismatches),
            "duplicate_row_ids": list(self.duplicate_row_ids),
        }


@dataclass(frozen=True, slots=True)
class MeasurementArtifactVerification:
    """Proof that a persisted compact artifact is an exact full projection."""

    parity: MeasurementParity
    schema_match: bool
    commit_match: bool
    corpus_digest_match: bool
    archive_digest_match: bool
    rule_id: str = MEASUREMENT_PARITY_RULE_ID

    @property
    def ok(self) -> bool:
        return (
            self.parity.ok
            and self.schema_match
            and self.commit_match
            and self.corpus_digest_match
            and self.archive_digest_match
        )

    def to_jsonable(self) -> dict[str, JsonValue]:
        return {
            "rule_id": self.rule_id,
            "status": "proved" if self.ok else "blocked",
            "parity": self.parity.to_jsonable(),
            "schema_match": self.schema_match,
            "commit_match": self.commit_match,
            "corpus_digest_match": self.corpus_digest_match,
            "archive_digest_match": self.archive_digest_match,
        }


@dataclass(frozen=True, slots=True)
class MeasurementSummary:
    """Typed aggregate counts; all counts are census counts, not accuracy claims."""

    windows_total: int
    windows_evaluated: int
    windows_skipped: int
    windows_partial: int
    windows_blocked: int
    oracle_changed_sections: int
    claimed_sections: int
    agreements: int
    raw_firings: int
    unique_source_occurrences: int
    incomplete_source_occurrences: int
    source_requested: int
    source_available: int
    source_unavailable: int
    source_status_counts: tuple[tuple[str, int], ...]
    disposition_counts: tuple[tuple[str, int], ...]
    operation_family_counts: tuple[tuple[str, int], ...]
    title_class_counts: tuple[tuple[str, int], ...]

    def to_jsonable(self) -> dict[str, JsonValue]:
        return {
            "windows_total": self.windows_total,
            "windows_evaluated": self.windows_evaluated,
            "windows_skipped": self.windows_skipped,
            "windows_partial": self.windows_partial,
            "windows_blocked": self.windows_blocked,
            "oracle_changed_sections": self.oracle_changed_sections,
            "claimed_sections": self.claimed_sections,
            "agreements": self.agreements,
            "raw_firings": self.raw_firings,
            "unique_source_occurrences": self.unique_source_occurrences,
            "incomplete_source_occurrences": self.incomplete_source_occurrences,
            "source_requested": self.source_requested,
            "source_available": self.source_available,
            "source_unavailable": self.source_unavailable,
            "source_status_counts": dict(self.source_status_counts),
            "disposition_counts": dict(self.disposition_counts),
            "operation_family_counts": dict(self.operation_family_counts),
            "title_class_counts": dict(self.title_class_counts),
        }


@dataclass(frozen=True, slots=True)
class USMeasurementAccount:
    """Full evidence-plane measurement artifact and its parity proof."""

    schema: str
    commit: str
    corpus_digest: str
    archive_digest: str
    command: str
    windows: tuple[MeasurementWindow, ...]
    rows: tuple[MeasurementRow, ...]
    summary: MeasurementSummary
    compact_rows: tuple[CompactMeasurementRow, ...]
    compact_full_parity: MeasurementParity

    def to_jsonable(self) -> dict[str, JsonValue]:
        return {
            "schema": self.schema,
            "truth_claim": "dry_run_measurement_census_not_coverage_or_replay_authority",
            "commit": self.commit,
            "corpus_digest": self.corpus_digest,
            "archive_digest": self.archive_digest,
            "command": self.command,
            "summary": self.summary.to_jsonable(),
            "windows": [row.to_jsonable() for row in self.windows],
            "rows": [row.to_jsonable() for row in self.rows],
            "compact_rows": [row.to_jsonable() for row in self.compact_rows],
            "compact_full_parity": self.compact_full_parity.to_jsonable(),
        }


def _normalize_surface(value: str) -> str:
    return " ".join(unicodedata.normalize("NFC", value).split())


def _nested_string(mapping: Mapping[str, object], *keys: str) -> str:
    for key in keys:
        value = mapping.get(key)
        if isinstance(value, str) and value.strip():
            return value.strip()
    return ""


def _source_occurrence_for_row(
    row: CorpusOperationEvidenceRow | CorpusFindingEvidenceRow,
) -> SourceOccurrenceIdentity:
    if isinstance(row, CorpusOperationEvidenceRow):
        detail = row.detail
        artifact = (
            _nested_string(detail, "source_artifact_id")
            or row.source_artifact_id
            or row.source_unit_id
        )
        family = row.effect_family or row.canonical_family or "operation"
        surface = _nested_string(detail, "normalized_surface")
        if not surface:
            surface = " ".join(
                value
                for value in (
                    _nested_string(detail, "match_text", "raw_text"),
                    _nested_string(detail, "replacement"),
                )
                if value
            )
        span = _nested_string(detail, "source_span", "canonical_source_span")
    else:
        detail = row.evidence
        artifact = row.source_artifact_id or row.source_unit_id or row.finding_id
        family = row.family or "finding"
        surface = _nested_string(detail, "raw_text", "note_text", "message")
        span = _nested_string(detail, "source_span", "canonical_source_span")
    if not artifact:
        # The shared row contract requires an artifact for operation rows, but a
        # finding may legitimately be source-less. Keep it typed and visible.
        artifact = row.source_unit_id or "unattributed"
    status = SourceOccurrenceStatus.PROVED if span else SourceOccurrenceStatus.INCOMPLETE
    return SourceOccurrenceIdentity(
        source_artifact_id=artifact,
        source_span=span,
        construction_family=family,
        normalized_surface=surface,
        status=status,
    )


def _row_window(row: CorpusOperationEvidenceRow | CorpusFindingEvidenceRow) -> tuple[str, int, str]:
    detail = row.detail if isinstance(row, CorpusOperationEvidenceRow) else row.evidence
    window = detail.get("window")
    if isinstance(window, Mapping):
        key = _nested_string(window, "key")
        title_value = window.get("title")
        title = title_value if isinstance(title_value, int) else int(str(title_value or "0"))
        section = _nested_string(detail, "section_key", "source_unit_id")
        return key, title, section
    return "unattributed-window", 0, row.source_unit_id


def _row_disposition(row: CorpusOperationEvidenceRow | CorpusFindingEvidenceRow) -> str:
    detail = row.detail if isinstance(row, CorpusOperationEvidenceRow) else row.evidence
    disposition = _nested_string(detail, "disposition")
    if disposition:
        return disposition
    if isinstance(row, CorpusFindingEvidenceRow):
        return row.family or "finding"
    return "agreement"


def _measurement_row(
    row: CorpusOperationEvidenceRow | CorpusFindingEvidenceRow,
) -> MeasurementRow:
    window_key, title, section = _row_window(row)
    occurrence = _source_occurrence_for_row(row)
    if isinstance(row, CorpusOperationEvidenceRow):
        row_id = row.row_id
        row_kind = MeasurementRowKind.OPERATION
        family = row.effect_family or row.canonical_family or "operation"
        oracle_changed = bool(row.detail.get("oracle_changed", False))
        evidence_status = row.evidence_status.value
    else:
        row_id = row.finding_id
        row_kind = MeasurementRowKind.FINDING
        family = row.family
        oracle_changed = bool(row.evidence.get("oracle_changed", False))
        evidence_status = "finding"
    return MeasurementRow(
        row_id=row_id,
        window_key=window_key,
        row_kind=row_kind,
        disposition=_row_disposition(row),
        source_occurrence=occurrence,
        source_occurrence_key=occurrence.key,
        source_occurrence_status=occurrence.status,
        title=title,
        section_key=section,
        operation_family=family,
        oracle_changed=oracle_changed,
        evidence_status=evidence_status,
    )


def measurement_row_from_evidence(
    row: CorpusOperationEvidenceRow | CorpusFindingEvidenceRow,
) -> MeasurementRow:
    """Build one measurement row from a shared evidence row.

    This public adapter is deliberately a projection-only seam: it never
    re-runs parsing, lowering, or replay.
    """

    return _measurement_row(row)


def _window_measurement(result: WindowResult) -> MeasurementWindow:
    report = result.report
    claimed = len(report.claimed_sections) if report is not None else 0
    source_account = result.source_account
    return MeasurementWindow(
        key=result.window.key,
        title=result.window.title,
        before_year=result.window.before_year,
        after_year=result.window.after_year,
        include=result.window.include,
        status=result.window_status.value,
        skip_rule_id=result.skip_rule_id,
        derived_window_law_count=len(result.derived_window_laws),
        oracle_changed=result.oracle_changed,
        claimed=claimed,
        agreements=result.agreements,
        partial=result.window_status is WindowStatus.PARTIAL,
        source_status=(source_account.status.value if source_account is not None else ""),
        source_requested=(source_account.requested_count if source_account is not None else 0),
        source_available=(source_account.available_count if source_account is not None else 0),
        source_unavailable=(source_account.unavailable_count if source_account is not None else 0),
    )


def corpus_digest(path: Path) -> str:
    """Digest the exact corpus bytes used by a measurement run."""

    return "sha256:" + hashlib.sha256(path.read_bytes()).hexdigest()


def archive_digest(archive: UsArchiveReader, locators: Iterable[str] | None = None) -> str:
    """Digest selected archive bytes in canonical locator order.

    A caller may pass the locators actually consumed by a run.  Without a
    selection, all U.S. archive locators are included.  Missing bytes are
    represented by a typed ``missing`` marker rather than silently omitted.
    """

    selected = sorted(locators if locators is not None else archive.locators("%"))
    digest = hashlib.sha256()
    for locator in selected:
        digest.update(locator.encode("utf-8"))
        digest.update(b"\0")
        value = archive.get(locator)
        if value is None:
            digest.update(b"missing\0")
        else:
            digest.update(hashlib.sha256(value).digest())
            digest.update(b"\0")
    return "sha256:" + digest.hexdigest()


def project_compact(rows: Sequence[MeasurementRow]) -> tuple[CompactMeasurementRow, ...]:
    """Project full rows without changing their identity or disposition."""

    return tuple(
        CompactMeasurementRow(
            row_id=row.row_id,
            disposition=row.disposition,
            source_occurrence_key=row.source_occurrence_key,
            row_kind=row.row_kind,
        )
        for row in rows
    )


def verify_compact_full_parity(
    rows: Sequence[MeasurementRow], compact_rows: Sequence[CompactMeasurementRow]
) -> MeasurementParity:
    """Prove compact/full row-id and terminal-disposition parity."""

    full_counts = Counter(row.row_id for row in rows)
    compact_counts = Counter(row.row_id for row in compact_rows)
    duplicate_row_ids = tuple(
        sorted(
            row_id
            for row_id in set(full_counts) | set(compact_counts)
            if full_counts[row_id] > 1 or compact_counts[row_id] > 1
        )
    )
    full_by_id = {row.row_id: row for row in rows}
    compact_by_id = {row.row_id: row for row in compact_rows}
    missing = tuple(sorted(set(full_by_id) - set(compact_by_id)))
    extra = tuple(sorted(set(compact_by_id) - set(full_by_id)))
    mismatches = tuple(
        sorted(
            row_id
            for row_id in set(full_by_id) & set(compact_by_id)
            if full_by_id[row_id].disposition != compact_by_id[row_id].disposition
            or full_by_id[row_id].row_kind is not compact_by_id[row_id].row_kind
            or full_by_id[row_id].source_occurrence_key
            != compact_by_id[row_id].source_occurrence_key
        )
    )
    return MeasurementParity(
        rule_id=(
            MEASUREMENT_DUPLICATE_ROW_RULE_ID
            if duplicate_row_ids
            else MEASUREMENT_PARITY_RULE_ID
        ),
        full_row_count=len(rows),
        compact_row_count=len(compact_rows),
        missing_row_ids=missing,
        extra_row_ids=extra,
        disposition_mismatches=mismatches,
        duplicate_row_ids=duplicate_row_ids,
    )


def _artifact_mapping(value: object, *, label: str) -> Mapping[str, object]:
    if not isinstance(value, Mapping):
        raise ValueError(f"{MEASUREMENT_PARITY_RULE_ID}: {label} must be an object")
    return cast(Mapping[str, object], value)


def _artifact_text(mapping: Mapping[str, object], key: str, *, label: str) -> str:
    value = mapping.get(key)
    if not isinstance(value, str):
        raise ValueError(f"{MEASUREMENT_PARITY_RULE_ID}: {label}.{key} must be text")
    return value


def _rows_from_full_artifact(payload: Mapping[str, object]) -> tuple[MeasurementRow, ...]:
    raw_rows = payload.get("rows")
    if not isinstance(raw_rows, list):
        raise ValueError(f"{MEASUREMENT_PARITY_RULE_ID}: full artifact rows must be a list")
    result: list[MeasurementRow] = []
    for index, raw in enumerate(raw_rows):
        row = _artifact_mapping(raw, label=f"full.rows[{index}]")
        occurrence_raw = _artifact_mapping(
            row.get("source_occurrence"), label=f"full.rows[{index}].source_occurrence"
        )
        try:
            title_value = row.get("title", 0)
            if type(title_value) is not int:
                raise ValueError("title must be an integer")
            occurrence = SourceOccurrenceIdentity(
                source_artifact_id=_artifact_text(
                    occurrence_raw, "source_artifact_id", label=f"full.rows[{index}].source_occurrence"
                ),
                source_span=_artifact_text(
                    occurrence_raw, "source_span", label=f"full.rows[{index}].source_occurrence"
                ),
                construction_family=_artifact_text(
                    occurrence_raw, "construction_family", label=f"full.rows[{index}].source_occurrence"
                ),
                normalized_surface=_artifact_text(
                    occurrence_raw, "normalized_surface", label=f"full.rows[{index}].source_occurrence"
                ),
                status=SourceOccurrenceStatus(
                    _artifact_text(occurrence_raw, "status", label=f"full.rows[{index}].source_occurrence")
                ),
            )
            row_value = MeasurementRow(
                row_id=_artifact_text(row, "row_id", label=f"full.rows[{index}]"),
                window_key=_artifact_text(row, "window_key", label=f"full.rows[{index}]"),
                row_kind=MeasurementRowKind(
                    _artifact_text(row, "row_kind", label=f"full.rows[{index}]")
                ),
                disposition=_artifact_text(row, "disposition", label=f"full.rows[{index}]"),
                source_occurrence=occurrence,
                source_occurrence_key=_artifact_text(
                    row, "source_occurrence_key", label=f"full.rows[{index}]"
                ),
                source_occurrence_status=SourceOccurrenceStatus(
                    _artifact_text(row, "source_occurrence_status", label=f"full.rows[{index}]")
                ),
                title=title_value,
                section_key=_artifact_text(row, "section_key", label=f"full.rows[{index}]"),
                operation_family=_artifact_text(
                    row, "operation_family", label=f"full.rows[{index}]"
                ),
                oracle_changed=bool(row.get("oracle_changed", False)),
                evidence_status=_artifact_text(
                    row, "evidence_status", label=f"full.rows[{index}]"
                ),
            )
        except (TypeError, ValueError, KeyError) as exc:
            raise ValueError(
                f"{MEASUREMENT_PARITY_RULE_ID}: invalid full row at index {index}"
            ) from exc
        result.append(row_value)
    return tuple(result)


def _rows_from_compact_artifact(
    payload: Mapping[str, object],
) -> tuple[CompactMeasurementRow, ...]:
    raw_rows = payload.get("rows")
    if not isinstance(raw_rows, list):
        raise ValueError(f"{MEASUREMENT_PARITY_RULE_ID}: compact artifact rows must be a list")
    result: list[CompactMeasurementRow] = []
    for index, raw in enumerate(raw_rows):
        row = _artifact_mapping(raw, label=f"compact.rows[{index}]")
        try:
            result.append(
                CompactMeasurementRow(
                    row_id=_artifact_text(row, "row_id", label=f"compact.rows[{index}]"),
                    disposition=_artifact_text(
                        row, "disposition", label=f"compact.rows[{index}]"
                    ),
                    source_occurrence_key=_artifact_text(
                        row, "source_occurrence_key", label=f"compact.rows[{index}]"
                    ),
                    row_kind=MeasurementRowKind(
                        _artifact_text(row, "row_kind", label=f"compact.rows[{index}]")
                    ),
                )
            )
        except (TypeError, ValueError, KeyError) as exc:
            raise ValueError(
                f"{MEASUREMENT_PARITY_RULE_ID}: invalid compact row at index {index}"
            ) from exc
    return tuple(result)


def verify_measurement_artifacts(
    full_path: Path,
    compact_path: Path,
) -> MeasurementArtifactVerification:
    """Verify persisted full/compact artifacts without re-running the bench."""

    try:
        full_payload = _artifact_mapping(
            json.loads(full_path.read_text(encoding="utf-8")), label="full artifact"
        )
        compact_payload = _artifact_mapping(
            json.loads(compact_path.read_text(encoding="utf-8")), label="compact artifact"
        )
    except (OSError, json.JSONDecodeError) as exc:
        raise ValueError(f"{MEASUREMENT_PARITY_RULE_ID}: artifact read failed") from exc
    full_rows = _rows_from_full_artifact(full_payload)
    compact_rows = _rows_from_compact_artifact(compact_payload)
    parity = verify_compact_full_parity(full_rows, compact_rows)
    return MeasurementArtifactVerification(
        parity=parity,
        schema_match=full_payload.get("schema") == compact_payload.get("schema"),
        commit_match=full_payload.get("commit") == compact_payload.get("commit"),
        corpus_digest_match=full_payload.get("corpus_digest")
        == compact_payload.get("corpus_digest"),
        archive_digest_match=full_payload.get("archive_digest")
        == compact_payload.get("archive_digest"),
    )


def _summary(
    windows: Sequence[MeasurementWindow], rows: Sequence[MeasurementRow]
) -> MeasurementSummary:
    disposition_counts = Counter(row.disposition for row in rows)
    family_counts = Counter(row.operation_family for row in rows)
    title_classes = Counter(
        "positive_law" if row.title in _positive_titles() else "non_positive"
        for row in rows
        if row.title
    )
    occurrences = {row.source_occurrence_key: row.source_occurrence for row in rows}
    source_status_counts = Counter(
        window.source_status for window in windows if window.source_status
    )
    return MeasurementSummary(
        windows_total=len(windows),
        windows_evaluated=sum(window.status == WindowStatus.EVALUATED.value for window in windows),
        windows_skipped=sum(window.status == WindowStatus.SKIPPED.value for window in windows),
        windows_partial=sum(window.partial for window in windows),
        windows_blocked=sum(window.status == WindowStatus.BLOCKED.value for window in windows),
        oracle_changed_sections=sum(window.oracle_changed for window in windows),
        claimed_sections=sum(window.claimed for window in windows),
        agreements=sum(window.agreements for window in windows),
        raw_firings=len(rows),
        unique_source_occurrences=len(occurrences),
        incomplete_source_occurrences=sum(
            occurrence.status is SourceOccurrenceStatus.INCOMPLETE
            for occurrence in occurrences.values()
        ),
        source_requested=sum(window.source_requested for window in windows),
        source_available=sum(window.source_available for window in windows),
        source_unavailable=sum(window.source_unavailable for window in windows),
        source_status_counts=tuple(sorted(source_status_counts.items())),
        disposition_counts=tuple(sorted(disposition_counts.items())),
        operation_family_counts=tuple(sorted(family_counts.items())),
        title_class_counts=tuple(sorted(title_classes.items())),
    )


def _positive_titles() -> frozenset[int]:
    # Kept local to avoid importing the bench module's mutable reporting surface.
    return frozenset(
        {
            1, 3, 4, 5, 9, 10, 11, 13, 14, 17, 18, 23, 28, 31, 32, 35, 36,
            37, 38, 39, 40, 41, 44, 46, 49, 51, 54,
        }
    )


def build_measurement_account(
    bench: BenchReport,
    evidence_pack: USEvidencePackReport,
    *,
    commit: str,
    corpus_digest_value: str,
    archive_digest_value: str,
    command: str,
) -> USMeasurementAccount:
    """Join a bench report and evidence pack into one typed account."""

    windows = tuple(_window_measurement(result) for result in bench.results)
    rows = tuple(_measurement_row(row) for row in evidence_pack.evidence_rows())
    compact = project_compact(rows)
    parity = verify_compact_full_parity(rows, compact)
    return USMeasurementAccount(
        schema=MEASUREMENT_SCHEMA,
        commit=commit,
        corpus_digest=corpus_digest_value,
        archive_digest=archive_digest_value,
        command=command,
        windows=windows,
        rows=rows,
        summary=_summary(windows, rows),
        compact_rows=compact,
        compact_full_parity=parity,
    )


def build_measurement_from_archive(
    archive: UsArchiveReader,
    *,
    corpus_path: Path,
    commit: str,
    command: str,
    workers: int = 1,
    manifestation_ladders_by_window: Mapping[
        str, Sequence[USOfficialManifestationLadder]
    ] | None = None,
) -> USMeasurementAccount:
    """Run the current bench once and build its full/compact account.

    Optional official-manifestation ladders are forwarded to the same partial
    source-account seam as the bench.  They remain hashed evidence and never
    substitute for a missing Public Law, but accepting them here keeps the
    persisted measurement path from silently dropping Stage 3 source roles.
    """

    windows = load_corpus(corpus_path)
    if workers > 1:
        bench = run_bench_parallel(
            windows,
            workers=workers,
            corpus_path=str(corpus_path),
            manifestation_ladders_by_window=manifestation_ladders_by_window,
        )
    else:
        bench = run_bench(
            archive,
            windows,
            corpus_path=str(corpus_path),
            manifestation_ladders_by_window=manifestation_ladders_by_window,
        )
    # Partial windows carry a real dry-run report over every available source.
    # Keep those reports in the evidence pack; excluding them would make a
    # missing source erase unrelated available operations from the measurement
    # account.  Blocked/skipped windows have no report to project.
    reports = tuple(
        result.report
        for result in (*bench.evaluated(), *bench.partial())
        if result.report is not None
    )
    evidence = USEvidencePackReport(window_reports=reports)
    return build_measurement_account(
        bench,
        evidence,
        commit=commit,
        corpus_digest_value=corpus_digest(corpus_path),
        archive_digest_value=archive_digest(archive),
        command=command,
    )


def write_measurement_artifacts(
    account: USMeasurementAccount,
    *,
    full_path: Path,
    compact_path: Path,
) -> None:
    """Write deterministic full and compact JSON artifacts."""

    full_path.parent.mkdir(parents=True, exist_ok=True)
    compact_path.parent.mkdir(parents=True, exist_ok=True)
    full_path.write_text(
        json.dumps(account.to_jsonable(), ensure_ascii=False, indent=2, sort_keys=True)
        + "\n",
        encoding="utf-8",
    )
    compact_payload: dict[str, JsonValue] = {
        "schema": MEASUREMENT_SCHEMA,
        "truth_claim": "projection_of_full_measurement_account",
        "commit": account.commit,
        "corpus_digest": account.corpus_digest,
        "archive_digest": account.archive_digest,
        "rows": [row.to_jsonable() for row in account.compact_rows],
        "parity": account.compact_full_parity.to_jsonable(),
    }
    compact_path.write_text(
        json.dumps(compact_payload, ensure_ascii=False, indent=2, sort_keys=True) + "\n",
        encoding="utf-8",
    )


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Build a typed U.S. bench measurement account")
    parser.add_argument("--corpus", type=Path, default=Path("us/bench/us_bench_corpus.csv"))
    parser.add_argument("--commit", required=True)
    parser.add_argument("--command", default="python -m lawvm.us_federal.measurement")
    parser.add_argument("--workers", type=int, default=1)
    parser.add_argument("--full", type=Path, required=True)
    parser.add_argument("--compact", type=Path, required=True)
    return parser


def main(argv: list[str] | None = None) -> int:
    args = _build_parser().parse_args(argv)
    archive = open_us_federal_farchive(readonly=True)
    try:
        account = build_measurement_from_archive(
            archive,
            corpus_path=args.corpus,
            commit=args.commit,
            command=args.command,
            workers=args.workers,
        )
    finally:
        archive.close()
    write_measurement_artifacts(account, full_path=args.full, compact_path=args.compact)
    print(json.dumps(account.summary.to_jsonable(), sort_keys=True))
    return 0 if account.compact_full_parity.ok else 2


if __name__ == "__main__":
    raise SystemExit(main())
