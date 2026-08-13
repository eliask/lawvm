"""Tests for the observation-only Japanese comparison-table parser."""

from __future__ import annotations

import pytest

from lawvm.japan.amendment_ast import JPSourceSpan
from lawvm.japan.comparison_table import (
    JPComparisonTableCell,
    JPComparisonTableRow,
    parse_japanese_comparison_tables,
)
from lawvm.japan.house_text import parse_house_manifestation


def test_comparison_table_preserves_header_columns_and_source_spans() -> None:
    raw = (
        "<html><body><table>"
        "<tr><th>条文</th><th>改正前</th><th>改正後</th></tr>"
        "<tr><td>第五条</td><td>旧文言</td><td>新文言</td></tr>"
        "</table></body></html>"
    ).encode()
    manifestation = parse_house_manifestation(
        raw, locator="jp://test/comparison.html", artifact_id="comparison"
    )
    parsed = parse_japanese_comparison_tables(manifestation)
    assert not parsed.residuals
    assert parsed.value.table_count == 1
    assert parsed.value.comparison_table_count == 1
    assert len(parsed.value.rows) == 2
    body = parsed.value.rows[1]
    assert body.old_text == "旧文言"
    assert body.new_text == "新文言"
    assert body.old_column == 1
    assert body.new_column == 2
    assert all(not row.replay_authorized for row in parsed.value.rows)
    assert all(cell.span.unit_id for cell in body.cells)


def test_ordinary_table_is_accounted_without_inventing_comparison_semantics() -> None:
    raw = (
        "<html><body><table>"
        "<tr><th>番号</th><th>名称</th></tr>"
        "<tr><td>1</td><td>試験</td></tr>"
        "</table></body></html>"
    ).encode()
    manifestation = parse_house_manifestation(
        raw, locator="jp://test/ordinary-table.html", artifact_id="ordinary-table"
    )
    parsed = parse_japanese_comparison_tables(manifestation)
    assert parsed.value.comparison_table_count == 0
    assert not parsed.value.rows
    assert any(
        item.kind == "japan_comparison_table_header_unresolved"
        for item in parsed.residuals
    )
    assert parsed.coverage is not None
    assert parsed.coverage.total == parsed.coverage.owned
    assert not parsed.value.replay_authorized


def test_nested_table_is_retained_as_a_blocking_observation_residual() -> None:
    raw = (
        "<html><body><table>"
        "<tr><th>改正前</th><th>改正後</th></tr>"
        "<tr><td><table><tr><td>旧文言</td></tr></table></td>"
        "<td>新文言</td></tr>"
        "</table></body></html>"
    ).encode()
    manifestation = parse_house_manifestation(
        raw, locator="jp://test/nested-table.html", artifact_id="nested-table"
    )
    parsed = parse_japanese_comparison_tables(manifestation)
    assert parsed.value.table_count == 1
    residual = next(
        item
        for item in parsed.residuals
        if item.kind == "japan_comparison_table_nested_unresolved"
    )
    assert residual.blocking


def test_comparison_row_cannot_be_constructed_as_replay_authority() -> None:
    with pytest.raises(ValueError, match="cannot authorize replay"):
        JPComparisonTableRow(
            row_id="row",
            table_id="table",
            cells=(JPComparisonTableCell("x", JPSourceSpan("unit", 0, 1)),),
            header=False,
            replay_authorized=True,
        )
