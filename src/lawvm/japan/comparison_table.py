"""Observation-only parser for Japanese ``新旧対照表`` manifestations.

Comparison tables are a source-language family of their own.  This module
records table rows and exact House source spans, but it deliberately does not
turn a changed cell into a legal operation: column semantics, target scope,
and amendment effect still require a source-policy admission and a typed
validator.
"""

from __future__ import annotations

from collections import Counter
from dataclasses import dataclass
from html.parser import HTMLParser
import hashlib

from lawvm.core.source_witness import DigestWitness, SourceWitness
from lawvm.core.stage_result import (
    AuthoritySurface,
    CoverageCertificate,
    EvidenceBundle,
    Residual,
    StageResult,
)
from lawvm.japan.amendment_ast import JPSourceSpan
from lawvm.japan.house_text import JPHouseManifestation


@dataclass(frozen=True, slots=True)
class JPComparisonTableCell:
    """One table cell with its owning House source unit and decoded span."""

    text: str
    span: JPSourceSpan

    def as_dict(self) -> dict[str, object]:
        return {
            "text": self.text,
            "source_span": {
                "unit_id": self.span.unit_id,
                "char_start": self.span.char_start,
                "char_end": self.span.char_end,
            },
        }


@dataclass(frozen=True, slots=True)
class JPComparisonTableRow:
    """A row retained as a non-authorizing comparison-table candidate."""

    row_id: str
    table_id: str
    cells: tuple[JPComparisonTableCell, ...]
    header: bool
    old_column: int | None = None
    new_column: int | None = None
    replay_authorized: bool = False

    def __post_init__(self) -> None:
        if not self.row_id.strip() or not self.table_id.strip():
            raise ValueError("comparison-table row identity is required")
        object.__setattr__(self, "cells", tuple(self.cells))
        if not all(isinstance(cell, JPComparisonTableCell) for cell in self.cells):
            raise TypeError("comparison-table row cells must be typed")
        if not isinstance(self.replay_authorized, bool):
            raise TypeError("comparison-table candidates cannot use a dynamic authority flag")
        if self.replay_authorized:
            raise ValueError("comparison-table observations cannot authorize replay")

    @property
    def source_unit_ids(self) -> tuple[str, ...]:
        return tuple(dict.fromkeys(cell.span.unit_id for cell in self.cells))

    @property
    def old_text(self) -> str:
        return self._column_text(self.old_column)

    @property
    def new_text(self) -> str:
        return self._column_text(self.new_column)

    def _column_text(self, column: int | None) -> str:
        return (
            self.cells[column].text
            if column is not None and 0 <= column < len(self.cells)
            else ""
        )

    def as_dict(self) -> dict[str, object]:
        return {
            "row_id": self.row_id,
            "table_id": self.table_id,
            "cells": [cell.as_dict() for cell in self.cells],
            "source_unit_ids": list(self.source_unit_ids),
            "header": self.header,
            "old_column": self.old_column,
            "new_column": self.new_column,
            "old_text": self.old_text,
            "new_text": self.new_text,
            "replay_authorized": self.replay_authorized,
        }


@dataclass(frozen=True, slots=True)
class JPComparisonTableParse:
    manifestation_id: str
    table_count: int
    comparison_table_count: int
    rows: tuple[JPComparisonTableRow, ...]
    family_counts: tuple[tuple[str, int], ...]

    def __post_init__(self) -> None:
        object.__setattr__(self, "rows", tuple(self.rows))
        object.__setattr__(self, "family_counts", tuple(self.family_counts))
        if self.table_count < self.comparison_table_count:
            raise ValueError("comparison table count cannot exceed scanned tables")

    @property
    def replay_authorized(self) -> bool:
        return False

    def as_dict(self) -> dict[str, object]:
        return {
            "manifestation_id": self.manifestation_id,
            "table_count": self.table_count,
            "comparison_table_count": self.comparison_table_count,
            "row_count": len(self.rows),
            "family_counts": {key: count for key, count in self.family_counts},
            "replay_authorized": self.replay_authorized,
            "rows": [row.as_dict() for row in self.rows],
        }


@dataclass(slots=True)
class _RawTable:
    rows: list[tuple[str, ...]]
    current_row: list[str] | None = None
    current_cell: list[str] | None = None
    nested: bool = False


class _ComparisonTableHTMLParser(HTMLParser):
    """Collect table rows while retaining no semantic authority."""

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.tables: list[_RawTable] = []
        self._table: _RawTable | None = None
        self._nested_depth = 0
        self._skip_depth = 0

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        del attrs
        normalized = tag.casefold()
        if normalized in {"head", "script", "style"}:
            self._skip_depth += 1
            return
        if self._skip_depth:
            return
        if normalized == "table":
            if self._table is not None:
                # Keep the outer table as an observation, but do not merge
                # inner rows/cells into it.  The caller receives a blocking
                # residual for the nested structure instead of losing it.
                self._table.nested = True
                self._nested_depth += 1
                return
            self._table = _RawTable(rows=[])
        elif self._nested_depth:
            return
        elif self._table is not None and normalized == "tr":
            self._table.current_row = []
        elif self._table is not None and normalized in {"th", "td"}:
            self._table.current_cell = []

    def handle_endtag(self, tag: str) -> None:
        normalized = tag.casefold()
        if normalized in {"head", "script", "style"} and self._skip_depth:
            self._skip_depth -= 1
            return
        if self._skip_depth:
            return
        if normalized == "table" and self._nested_depth:
            self._nested_depth -= 1
            return
        if self._table is None:
            return
        if self._nested_depth:
            return
        if normalized in {"th", "td"} and self._table.current_cell is not None:
            self._table.current_row = self._table.current_row or []
            self._table.current_row.append("".join(self._table.current_cell).strip())
            self._table.current_cell = None
        elif normalized == "tr" and self._table.current_row is not None:
            if self._table.current_row:
                self._table.rows.append(tuple(self._table.current_row))
            self._table.current_row = None
        elif normalized == "table":
            self.tables.append(self._table)
            self._table = None

    def handle_data(self, data: str) -> None:
        if self._skip_depth or self._table is None:
            return
        if self._table.current_cell is not None:
            self._table.current_cell.append(data)

    def close(self) -> None:
        super().close()
        if self._table is not None:
            self.tables.append(self._table)
            self._table = None


def parse_japanese_comparison_tables(
    manifestation: JPHouseManifestation,
) -> StageResult[JPComparisonTableParse]:
    """Parse comparison-table rows and preserve unresolved table structure."""

    parser = _ComparisonTableHTMLParser()
    # The table recognizer needs the markup-bearing representation.  The
    # manifestation's ``decoded_text`` is intentionally the visible stream, so
    # feeding it here would erase every table tag.  Decode the exact bytes with
    # the already-selected manifestation encoding; all semantic cell spans are
    # subsequently bound against the canonical visible stream.
    parser.feed(manifestation.raw_bytes.decode(manifestation.encoding, errors="replace"))
    parser.close()
    rows: list[JPComparisonTableRow] = []
    residuals: list[Residual] = []
    family_counts: Counter[str] = Counter()
    search_cursor = 0
    comparison_count = 0
    owned_rows = 0
    scanned_rows = 0
    for table_index, table in enumerate(parser.tables):
        scanned_rows += len(table.rows)
        if table.nested:
            residuals.append(
                Residual(
                    kind="japan_comparison_table_nested_unresolved",
                    reason=(
                        "nested table markup was observed; inner rows were not "
                        "merged into the outer comparison-table observation"
                    ),
                    scope=manifestation.artifact_id,
                    source_unit_id=manifestation.locator,
                    text="nested table structure requires a source-specific parser",
                    blocking=True,
                )
            )
        if not table.rows:
            residuals.append(
                Residual(
                    kind="japan_comparison_table_empty",
                    reason="comparison-table container has no rows",
                    scope=manifestation.artifact_id,
                    source_unit_id=manifestation.locator,
                    blocking=False,
                )
            )
            continue
        header = _header_columns(table.rows[0])
        if header is None:
            owned_rows += len(table.rows)
            # Advance the monotone source cursor over ordinary tables so a
            # later comparison table with repeated cell text cannot bind to
            # an earlier presentation table by accident.
            for raw_row in table.rows:
                for raw_cell in raw_row:
                    if raw_cell:
                        found = manifestation.decoded_text.find(raw_cell, search_cursor)
                        if found >= 0:
                            search_cursor = found + len(raw_cell)
            family_counts["ordinary_table"] += 1
            residuals.append(
                Residual(
                    kind="japan_comparison_table_header_unresolved",
                    reason=(
                        "table rows do not carry an explicit 旧/新 or 改正前/改正後 "
                        "column header; no comparison semantics are inferred"
                    ),
                    scope=manifestation.artifact_id,
                    source_unit_id=manifestation.locator,
                    text=" | ".join(table.rows[0])[:400],
                    blocking=False,
                )
            )
            continue
        comparison_count += 1
        family_counts["comparison_table"] += 1
        for row_index, raw_row in enumerate(table.rows):
            cells: list[JPComparisonTableCell] = []
            for raw_cell in raw_row:
                if not raw_cell:
                    residuals.append(
                        Residual(
                            kind="japan_comparison_table_cell_unresolved",
                            reason="empty comparison-table cell has no source text span",
                            scope=manifestation.artifact_id,
                            source_unit_id=manifestation.locator,
                            blocking=True,
                        )
                    )
                    continue
                start = manifestation.decoded_text.find(raw_cell, search_cursor)
                if start < 0:
                    residuals.append(
                        Residual(
                            kind="japan_comparison_table_source_span_unresolved",
                            reason="table cell text could not be bound to decoded House source",
                            scope=manifestation.artifact_id,
                            source_unit_id=manifestation.locator,
                            text=raw_cell[:400],
                            blocking=True,
                        )
                    )
                    continue
                end = start + len(raw_cell)
                owner = manifestation.unit_for_span(start, end)
                if owner is None:
                    residuals.append(
                        Residual(
                            kind="japan_comparison_table_source_unit_unresolved",
                            reason="table cell span is not owned by a House source unit",
                            scope=manifestation.artifact_id,
                            source_unit_id=manifestation.locator,
                            char_start=start,
                            char_end=end,
                            text=raw_cell[:400],
                            blocking=True,
                        )
                    )
                    search_cursor = end
                    continue
                cells.append(
                    JPComparisonTableCell(
                        text=raw_cell,
                        span=JPSourceSpan(owner.unit_id, start, end),
                    )
                )
                search_cursor = end
            if not cells:
                continue
            row_id = "jp-comparison-row:" + hashlib.sha256(
                (
                    f"{manifestation.digest}:{table_index}:{row_index}:"
                    + "|".join(cell.text for cell in cells)
                ).encode("utf-8")
            ).hexdigest()[:24]
            owned_rows += 1
            rows.append(
                JPComparisonTableRow(
                    row_id=row_id,
                    table_id=f"jp-comparison-table:{manifestation.artifact_id}:{table_index}",
                    cells=tuple(cells),
                    header=row_index == 0,
                    old_column=header[0],
                    new_column=header[1],
                )
            )
    result = JPComparisonTableParse(
        manifestation_id=manifestation.artifact_id,
        table_count=len(parser.tables),
        comparison_table_count=comparison_count,
        rows=tuple(rows),
        family_counts=tuple(sorted(family_counts.items())),
    )
    witness = SourceWitness(
        source_role="house_comparison_table_observation",
        artifact_id=manifestation.artifact_id,
        source_unit_id=manifestation.locator,
        locator=manifestation.locator,
        source_lane="house",
        digest=DigestWitness(
            digest_algorithm="sha256",
            digest=manifestation.digest,
        ),
        metadata={"phase": "comparison_table_observation"},
    )
    total = scanned_rows
    return StageResult(
        value=result,
        evidence=EvidenceBundle(witnesses=(witness,)),
        residuals=tuple(residuals),
        coverage=CoverageCertificate(
            unit="japan_comparison_table_rows",
            total=total,
            owned=owned_rows,
            residual=max(0, total - owned_rows),
            totality_claimed=True,
        ),
        authority=AuthoritySurface(),
    )


def _header_columns(row: tuple[str, ...]) -> tuple[int, int] | None:
    old_markers = ("旧", "改正前", "現行")
    new_markers = ("新", "改正後", "改正案")
    old = next(
        (index for index, value in enumerate(row) if any(marker in value for marker in old_markers)),
        None,
    )
    new = next(
        (index for index, value in enumerate(row) if any(marker in value for marker in new_markers)),
        None,
    )
    if old is None or new is None or old == new:
        return None
    return old, new


__all__ = [
    "JPComparisonTableCell",
    "JPComparisonTableParse",
    "JPComparisonTableRow",
    "parse_japanese_comparison_tables",
]
