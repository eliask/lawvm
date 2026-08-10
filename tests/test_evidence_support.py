from __future__ import annotations

from typing import Any, cast

import pytest

from lawvm.core.evidence_support import has_negligible_blame_drop_on_preexisting_residue


def _witness() -> dict[str, Any]:
    return {
        "baseline_score": 0.5,
        "first_bad_source": "2019/50",
        "blame_source": "2020/100",
        "blame_before_score": 0.45,
        "blame_after_score": 0.445,
    }


def test_negligible_blame_drop_accepts_valid_numeric_witness() -> None:
    assert has_negligible_blame_drop_on_preexisting_residue(_witness()) is True


def test_missing_optional_witness_fields_remain_unknown() -> None:
    assert has_negligible_blame_drop_on_preexisting_residue({}) is False


@pytest.mark.parametrize(
    ("field_name", "value"),
    (
        ("baseline_score", "0.5"),
        ("first_bad_source", 2019),
        ("blame_before_score", "0.45"),
        ("blame_after_score", object()),
    ),
)
def test_rejects_untyped_present_witness_fields(field_name: str, value: Any) -> None:
    witness = _witness()
    witness[field_name] = value
    with pytest.raises(TypeError, match=field_name):
        has_negligible_blame_drop_on_preexisting_residue(witness)


@pytest.mark.parametrize("value", (float("nan"), float("inf"), -0.1, 1.1))
def test_rejects_non_finite_or_out_of_range_scores(value: float) -> None:
    witness = _witness()
    witness["blame_before_score"] = value
    with pytest.raises(ValueError, match=r"blame_before_score.*\[0, 1\]"):
        has_negligible_blame_drop_on_preexisting_residue(witness)


def test_rejects_non_mapping_support() -> None:
    with pytest.raises(TypeError, match="support.*mapping"):
        has_negligible_blame_drop_on_preexisting_residue(cast(Any, []))
