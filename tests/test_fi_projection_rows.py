"""Typed outer-shape witnesses for Finland finding projection rows."""

from __future__ import annotations

from lawvm.core.phase_result import Finding
from lawvm.finland.projection_rows import (
    FindingProjectionRow,
    projection_row_from_finding,
    projection_rows,
)


def test_projection_row_has_named_outer_carrier_and_preserves_detail() -> None:
    finding = Finding(
        kind="ELAB.SOURCE_PATHOLOGY",
        role="observation",
        stage="elaborate",
        detail={"message": "witness", "nested": {"count": 1}},
        source_statute="2020/1",
        blocking=False,
    )

    row = projection_row_from_finding(finding)

    assert isinstance(row, dict)
    assert row["role"] == "observation"
    assert row["kind"] == "ELAB.SOURCE_PATHOLOGY"
    assert row["message"] == "witness"
    assert row["source"] == "2020/1"
    assert row["detail"]["nested"] == {"count": 1}
    assert row["blocking"] is False


def test_projection_rows_retains_tuple_and_typed_row_population() -> None:
    finding = Finding(
        kind="ELAB.SOURCE_PATHOLOGY",
        role="observation",
        stage="elaborate",
        detail={},
        blocking=False,
    )

    rows = projection_rows((finding,))

    assert isinstance(rows, tuple)
    assert len(rows) == 1
    row: FindingProjectionRow = rows[0]
    assert row["role"] == "observation"
    assert row["blocking"] is False
