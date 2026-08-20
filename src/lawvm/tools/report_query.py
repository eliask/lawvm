"""Read-only query helper for shared LawVM evidence-row JSONL reports."""
from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path
from typing import Any, cast
from collections.abc import Iterable, Mapping

from lawvm.core.evidence_contracts import (
    evidence_row_kind,
    evidence_rule_ids,
    validate_corpus_finding_evidence_row,
    validate_corpus_operation_evidence_row,
)


@dataclass(frozen=True)
class ReportQueryRecord:
    """One JSONL record plus its shared evidence row projection."""

    source_path: str
    line_no: int
    original: Mapping[str, Any]
    evidence_row: Mapping[str, Any]
    row_kind: str
    validation_issues: tuple[str, ...] = ()


@dataclass(frozen=True)
class ReportQueryFilters:
    """Shared evidence-row filters."""

    row_id: str = ""
    evidence_status: str = ""
    rule_id: str = ""
    phase: str = ""
    source_artifact: str = ""
    source_unit: str = ""
    locator: str = ""
    blocking: bool = False
    detail: tuple[tuple[str, str], ...] = ()


def load_report_query_records(paths: Iterable[str | Path], *, validate: bool = False) -> tuple[ReportQueryRecord, ...]:
    """Load JSONL records that contain shared evidence rows."""

    records: list[ReportQueryRecord] = []
    for path_like in paths:
        path = Path(path_like)
        for line_no, line in enumerate(path.read_text(encoding="utf-8").splitlines(), start=1):
            if not line.strip():
                continue
            original = json.loads(line)
            if not isinstance(original, Mapping):
                raise ValueError(f"{path}:{line_no}: expected JSON object")
            for evidence_row in _iter_embedded_evidence_rows(original, path=str(path), line_no=line_no):
                row_kind = _classify_evidence_row(evidence_row)
                validation_issues = _validate_evidence_row(evidence_row, row_kind) if validate else ()
                records.append(
                    ReportQueryRecord(
                        source_path=str(path),
                        line_no=line_no,
                        original=original,
                        evidence_row=evidence_row,
                        row_kind=row_kind,
                        validation_issues=validation_issues,
                    )
                )
    return tuple(records)


def filter_report_query_records(
    records: Iterable[ReportQueryRecord],
    filters: ReportQueryFilters,
) -> tuple[ReportQueryRecord, ...]:
    """Filter records using only shared evidence-row fields."""

    return tuple(record for record in records if _matches(record.evidence_row, filters))


def report_query_rows_to_jsonable(records: Iterable[ReportQueryRecord]) -> list[dict[str, Any]]:
    """Return a stable JSON-friendly projection for query output."""

    return [
        {
            "source_path": record.source_path,
            "line_no": record.line_no,
            "row_kind": record.row_kind,
            "validation_issues": list(record.validation_issues),
            "rule_ids": sorted(evidence_rule_ids(record.evidence_row)),
            "evidence_row": dict(record.evidence_row),
            "record": dict(record.original),
        }
        for record in records
    ]


def format_report_query_rows(records: Iterable[ReportQueryRecord]) -> str:
    """Render compact text lines for shared evidence rows."""

    lines: list[str] = []
    for record in records:
        row = record.evidence_row
        row_id = _scalar(row.get("row_id") or row.get("finding_id"))
        status = _scalar(row.get("evidence_status") or record.row_kind)
        source = _scalar(row.get("source_artifact_id"))
        locator = _scalar(row.get("source_locator") or _evidence_value(row, "codify_path"))
        rule_id = _scalar(row.get("rule_id"))
        phase = _scalar(row.get("phase"))
        finding_ids = row.get("finding_ids", ())
        finding_text = ""
        existing_rule_ids: set[str] = set()
        if isinstance(finding_ids, (list, tuple)) and finding_ids:
            existing_rule_ids.update(str(item) for item in finding_ids)
            finding_text = " findings=" + ",".join(str(item) for item in finding_ids)
        if rule_id:
            existing_rule_ids.add(rule_id)
            finding_text = f" rule={rule_id}"
        detail_rule_ids = sorted(evidence_rule_ids(row) - existing_rule_ids)
        detail_rule_text = ""
        if detail_rule_ids:
            detail_rule_text = " rules=" + ",".join(detail_rule_ids)
        phase_text = f" phase={phase}" if phase else ""
        invalid_text = f" invalid={len(record.validation_issues)}" if record.validation_issues else ""
        lines.append(
            f"{row_id} {status} {source} {locator}{phase_text}{finding_text}{detail_rule_text}{invalid_text}".rstrip()
        )
        for issue in record.validation_issues:
            lines.append(f"  issue: {issue}")
    return "\n".join(lines)


def main(args: Any) -> None:
    command = str(getattr(args, "report_command", "") or "")
    if command != "query":
        raise SystemExit(f"unknown report command: {command}")
    paths = tuple(str(path) for path in getattr(args, "paths", ()) or ())
    if not paths:
        raise SystemExit("report query requires at least one JSONL path")
    records = load_report_query_records(paths, validate=bool(getattr(args, "validate", False)))
    filters = ReportQueryFilters(
        row_id=str(getattr(args, "row_id", "") or ""),
        evidence_status=str(getattr(args, "status", "") or ""),
        rule_id=str(getattr(args, "rule_id", "") or ""),
        phase=str(getattr(args, "phase", "") or ""),
        source_artifact=str(getattr(args, "source_artifact", "") or ""),
        source_unit=str(getattr(args, "source_unit", "") or ""),
        locator=str(getattr(args, "locator", "") or ""),
        blocking=bool(getattr(args, "blocking", False)),
        detail=_parse_detail_filters(tuple(getattr(args, "detail", ()) or ())),
    )
    selected = filter_report_query_records(records, filters)
    limit = int(getattr(args, "limit", 0) or 0)
    if limit > 0:
        selected = selected[:limit]
    if getattr(args, "json", False):
        print(json.dumps(report_query_rows_to_jsonable(selected), ensure_ascii=False, indent=2))
    else:
        print(format_report_query_rows(selected))
    if getattr(args, "validate", False) and any(record.validation_issues for record in selected):
        raise SystemExit(1)


def _matches(row: Mapping[str, Any], filters: ReportQueryFilters) -> bool:
    if filters.row_id and filters.row_id not in {_scalar(row.get("row_id")), _scalar(row.get("finding_id"))}:
        return False
    if filters.evidence_status and _scalar(row.get("evidence_status")) != filters.evidence_status:
        return False
    if filters.rule_id and filters.rule_id not in _rule_ids(row):
        return False
    if filters.phase and _scalar(row.get("phase")) != filters.phase:
        return False
    if filters.source_artifact and _scalar(row.get("source_artifact_id")) != filters.source_artifact:
        return False
    if filters.source_unit and _scalar(row.get("source_unit_id")) != filters.source_unit:
        return False
    if filters.locator and filters.locator not in {_scalar(row.get("source_locator")), _evidence_value(row, "codify_path")}:
        return False
    if filters.blocking and row.get("blocking") is not True:
        return False
    for key, expected in filters.detail:
        if _evidence_value(row, key) != expected:
            return False
    return True


def _classify_evidence_row(row: Mapping[str, Any]) -> str:
    return evidence_row_kind(row)


def _iter_embedded_evidence_rows(
    original: Mapping[str, Any],
    *,
    path: str,
    line_no: int,
) -> tuple[Mapping[str, Any], ...]:
    nested = original.get("evidence_row")
    if nested is not None:
        if not isinstance(nested, Mapping):
            raise ValueError(f"{path}:{line_no}: evidence_row must be an object")
        return (nested,)
    if "finding_id" in original or "row_id" in original or "rule_id" in original:
        return (original,)

    evidence = original.get("evidence")
    rows: list[Mapping[str, Any]] = []
    if isinstance(evidence, Mapping):
        for key in ("operation_rows", "finding_rows"):
            value = evidence.get(key)
            if value is None:
                continue
            if not isinstance(value, list):
                raise ValueError(f"{path}:{line_no}: evidence.{key} must be a list")
            for index, row in enumerate(value, start=1):
                if not isinstance(row, Mapping):
                    raise ValueError(f"{path}:{line_no}: evidence.{key}[{index}] must be an object")
                rows.append(cast(Mapping[str, Any], row))
    if rows:
        return tuple(rows)
    if isinstance(evidence, Mapping):
        return ()
    return (original,)


def _validate_evidence_row(row: Mapping[str, Any], row_kind: str) -> tuple[str, ...]:
    if row_kind == "finding":
        return validate_corpus_finding_evidence_row(row)
    return validate_corpus_operation_evidence_row(row)


def _rule_ids(row: Mapping[str, Any]) -> set[str]:
    return evidence_rule_ids(row)


def _evidence_value(row: Mapping[str, Any], key: str) -> str:
    for evidence in _evidence_maps(row):
        if key not in evidence:
            continue
        value = evidence.get(key)
        if isinstance(value, (list, tuple)):
            return "|".join(str(part) for part in value)
        return _scalar(value)
    return ""


def _parse_detail_filters(values: tuple[str, ...]) -> tuple[tuple[str, str], ...]:
    filters: list[tuple[str, str]] = []
    for value in values:
        if "=" not in value:
            raise SystemExit(f"--detail expects KEY=VALUE, got: {value}")
        key, expected = value.split("=", 1)
        key = key.strip()
        if not key:
            raise SystemExit(f"--detail expects non-empty KEY, got: {value}")
        filters.append((key, expected))
    return tuple(filters)


def _evidence_maps(row: Mapping[str, Any]) -> tuple[Mapping[str, Any], ...]:
    maps: list[Mapping[str, Any]] = []
    for key in ("detail", "evidence"):
        value = row.get(key)
        if isinstance(value, Mapping):
            maps.append(value)
    return tuple(maps)


def _scalar(value: Any) -> str:
    return str(value or "")
