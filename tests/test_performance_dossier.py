from __future__ import annotations

from typing import cast

import pytest

from lawvm.core.performance_dossier import (
    DossierPartName,
    OrderSemantics,
    PerformanceDossier,
    canonical_json_bytes,
    canonical_multiset_json_bytes,
    compare_performance_dossiers,
)


def _dossier(*, findings: bytes = b"findings") -> PerformanceDossier:
    ordered: OrderSemantics = "ordered"
    payloads: dict[DossierPartName, tuple[bytes, OrderSemantics]] = {
        name: (findings if name is DossierPartName.FINDINGS else name.value.encode(), ordered)
        for name in DossierPartName
    }
    return PerformanceDossier.from_mapping(
        subject_id="fi:1992/1535",
        semantic_input_root="a" * 64,
        payloads=payloads,
    )


def test_dossier_comparator_reports_all_complete_part_differences() -> None:
    expected = _dossier()
    actual = _dossier(findings=b"changed")
    comparison = compare_performance_dossiers(expected, actual)
    assert not comparison.equivalent
    assert [row.field for row in comparison.mismatches] == ["findings"]


def test_dossier_round_trip_and_missing_part_rejection() -> None:
    dossier = _dossier()
    assert PerformanceDossier.from_bytes(dossier.canonical_bytes()) == dossier
    with pytest.raises(ValueError, match="cover every named part"):
        PerformanceDossier.from_mapping(
            subject_id="fi:1992/1535",
            semantic_input_root="a" * 64,
            payloads={
                DossierPartName.VALUE: (b"x", cast(OrderSemantics, "ordered"))
            },
        )


def test_canonical_multiset_is_order_independent_but_ordered_bytes_are_not() -> None:
    assert canonical_multiset_json_bytes([{"id": 2}, {"id": 1}]) == canonical_multiset_json_bytes(
        [{"id": 1}, {"id": 2}]
    )
    assert canonical_json_bytes([1, 2]) != canonical_json_bytes([2, 1])


def test_dossier_rejects_wrong_part_order_and_duplicate_json_keys() -> None:
    dossier = _dossier()
    raw_rows = dossier.to_wire()["parts"]
    assert isinstance(raw_rows, list)
    rows = list(raw_rows)
    assert isinstance(rows, list)
    rows[0], rows[1] = rows[1], rows[0]
    wire = dict(dossier.to_wire())
    wire["parts"] = rows
    import json

    with pytest.raises(ValueError, match="canonical DossierPartName order"):
        PerformanceDossier.from_bytes(
            json.dumps(wire, sort_keys=True, separators=(",", ":")).encode()
        )

    raw = dossier.canonical_bytes().decode()
    duplicate = raw[:-1] + ',"subject_id":"other"}'
    with pytest.raises(ValueError, match="duplicate JSON key"):
        PerformanceDossier.from_bytes(duplicate.encode())
