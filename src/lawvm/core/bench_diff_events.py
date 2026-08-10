"""Typed, evidence-only semantic diff rows for benchmark run exports.

The semantic comparison producer owns the event.  This module only provides a
small projection carrier and a JSONL writer for persisted benchmark evidence;
rows never authorize replay or alter a benchmark score.
"""

from __future__ import annotations

from dataclasses import dataclass
import json
from pathlib import Path
from typing import Any, Iterable


_SCHEMA = "lawvm.semantic_bench_event.v1"
_RULE_ID = "bench.semantic_event_export.v1"


def _safe_path_token(token: str) -> str:
    """Hide internal synthetic labels from the projection surface."""

    kind, separator, label = str(token).partition(":")
    if separator and label.startswith("__"):
        return kind
    return str(token)


@dataclass(frozen=True, slots=True)
class BenchSemanticDiffEventRow:
    """One comparison event with explicit evidence/projection coordinates."""

    work_id: str
    language: str
    state_coordinate: str
    section_key: str
    event_id: str
    left_root_digest: str
    right_root_digest: str
    kind: str
    semantic_path: tuple[str, ...]
    match_basis: str
    unit_kind: str
    unit_label: str
    facet_kind: str
    left_text: str
    right_text: str
    left_badge: str
    right_badge: str
    oracle_diagnosis: str
    comparison_disposition: str
    attribution_causes: tuple[str, ...] = ()
    source_pathology_codes: tuple[str, ...] = ()
    terminal_evidence: tuple[tuple[str, str], ...] = ()
    raw_edit_mass: int | None = None
    cnf_edit_mass: int | None = None

    def __post_init__(self) -> None:
        for name in (
            "work_id",
            "language",
            "state_coordinate",
            "section_key",
            "event_id",
            "left_root_digest",
            "right_root_digest",
            "kind",
            "match_basis",
            "unit_kind",
            "comparison_disposition",
        ):
            value = getattr(self, name)
            if type(value) is not str or not value.strip():
                raise ValueError(f"{name} must be non-empty text")
        if self.raw_edit_mass is not None and self.raw_edit_mass < 0:
            raise ValueError("raw_edit_mass must be non-negative or None")
        if self.cnf_edit_mass is not None and self.cnf_edit_mass < 0:
            raise ValueError("cnf_edit_mass must be non-negative or None")

    def to_dict(self) -> dict[str, Any]:
        payload: dict[str, Any] = {
            "schema": _SCHEMA,
            "rule_id": _RULE_ID,
            "work_id": self.work_id,
            "language": self.language,
            "state_coordinate": self.state_coordinate,
            "section_key": self.section_key,
            "event_id": self.event_id,
            "left_root_digest": self.left_root_digest,
            "right_root_digest": self.right_root_digest,
            "kind": self.kind,
            "semantic_path": [_safe_path_token(token) for token in self.semantic_path],
            "match_basis": self.match_basis,
            "unit_kind": self.unit_kind,
            "comparison_disposition": self.comparison_disposition,
        }
        optional_text = {
            "unit_label": self.unit_label,
            "facet_kind": self.facet_kind,
            "left_text": self.left_text,
            "right_text": self.right_text,
            "left_badge": self.left_badge,
            "right_badge": self.right_badge,
            "oracle_diagnosis": self.oracle_diagnosis,
        }
        payload.update({key: value for key, value in optional_text.items() if value})
        if self.attribution_causes:
            payload["attribution_causes"] = list(self.attribution_causes)
        if self.source_pathology_codes:
            payload["source_pathology_codes"] = list(self.source_pathology_codes)
        if self.terminal_evidence:
            payload["terminal_evidence"] = dict(self.terminal_evidence)
        if self.raw_edit_mass is not None:
            payload["raw_edit_mass"] = self.raw_edit_mass
        if self.cnf_edit_mass is not None:
            payload["cnf_edit_mass"] = self.cnf_edit_mass
        return payload


def write_bench_semantic_event_rows(
    path: Path,
    rows: Iterable[BenchSemanticDiffEventRow],
) -> int:
    """Write rows in deterministic order and reject duplicate event IDs."""

    ordered = sorted(rows, key=lambda row: (row.work_id, row.section_key, row.event_id))
    seen: set[str] = set()
    for row in ordered:
        if row.event_id in seen:
            raise ValueError(f"duplicate semantic comparison event id: {row.event_id}")
        seen.add(row.event_id)
    if not ordered:
        if path.exists():
            path.unlink()
        return 0
    with path.open("w", encoding="utf-8") as handle:
        for row in ordered:
            handle.write(json.dumps(row.to_dict(), ensure_ascii=False, sort_keys=True))
            handle.write("\n")
    return len(ordered)


__all__ = ("BenchSemanticDiffEventRow", "write_bench_semantic_event_rows")
