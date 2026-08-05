"""Post-waist UK table payload carriers remain exact integer types."""

from __future__ import annotations

import pytest

from lawvm.core.ir import IRNode
from lawvm.core.semantic_types import IRNodeKind
from lawvm.uk_legislation.effect_table_lowering import (
    _coordinated_first_second_columns_direct_text_payload,
    _table_row_insert_payload,
)
from lawvm.uk_legislation.replay_table_geometry import resolve_uk_table_entry_row_insert_index
from lawvm.uk_legislation.table_selectors import _uk_column_entry_list_row_payload


def test_coordinated_payload_rejects_legacy_string_after_normalization() -> None:
    selector = {
        "column_indices": ["1", "2"],
        "source_payload_shape": "coordinated_first_second_columns_direct_text",
        "inserted_text": "new entry",
    }

    with pytest.raises(ValueError, match="positive typed integer"):
        _coordinated_first_second_columns_direct_text_payload(selector)


def test_table_row_payload_rejects_boolean_column_after_normalization() -> None:
    selector = {
        "column_index": True,
        "inserted_text": "new entry",
        "relating_text": "existing entry",
    }

    with pytest.raises(ValueError, match="positive typed integer"):
        _table_row_insert_payload(
            selector=selector,
            source_row_payload=None,
            source_table_payload=None,
            source_column_entry_list_payload=None,
            source_selected_columns_entry_list_payload=None,
            source_logical_entry_group_payload=None,
            logical_entry_group_payload=False,
        )


def test_table_row_payload_consumes_normalized_integer_column() -> None:
    selector = {
        "column_index": 2,
        "inserted_text": "new entry",
        "relating_text": "existing entry",
    }

    payload = _table_row_insert_payload(
        selector=selector,
        source_row_payload=None,
        source_table_payload=None,
        source_column_entry_list_payload=None,
        source_selected_columns_entry_list_payload=None,
        source_logical_entry_group_payload=None,
        logical_entry_group_payload=False,
    )

    assert [cell.text for cell in payload.children] == ["", "new entry"]


def test_source_column_payload_rejects_string_index_after_normalization() -> None:
    with pytest.raises(ValueError, match="positive typed integers"):
        _uk_column_entry_list_row_payload(
            None,
            column_indices=("1",),  # type: ignore[arg-type]  # ty: ignore[invalid-argument-type]
        )


def test_table_row_resolution_carries_typed_expansion_width() -> None:
    table = IRNode(
        kind=IRNodeKind.TABLE,
        children=(
            IRNode(
                kind=IRNodeKind.ROW,
                children=(
                    IRNode(kind=IRNodeKind.CELL, text="left"),
                    IRNode(kind=IRNodeKind.CELL, text="right"),
                ),
            ),
        ),
    )

    resolution = resolve_uk_table_entry_row_insert_index(
        IRNode(kind=IRNodeKind.SUBSECTION, children=(table,)),
        {
            "selector_mode": "each_column_final_entry",
            "direction": "after",
        },
    )

    assert resolution.table is table
    assert resolution.insert_index == 1
    assert resolution.table_column_count == 2
    assert type(resolution.table_column_count) is int
