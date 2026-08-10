"""Shared projection-row boundary validators."""

from __future__ import annotations

from typing import Any, cast

import pytest

from lawvm.core.projection_rows import (
    PROJECTION_ROW_SHAPE_RULE_ID,
    PROJECTION_ROW_STRING_SEQUENCE_RULE_ID,
    PROJECTION_ROW_STRING_TUPLE_RULE_ID,
    require_mapping_rows,
    require_string_key_mapping,
    require_string_sequence,
    require_string_tuple,
    require_typed_rows,
)


def test_require_string_key_mapping_preserves_valid_mapping() -> None:
    value = {"witness": {"source": "fixture"}}
    assert require_string_key_mapping(
        value,
        owner="ProjectionTest",
        field_name="detail",
        rule_id="projection_test.typed_detail_mapping",
    ) == value


def test_require_string_key_mapping_rejects_malformed_shape_and_keys() -> None:
    kwargs = {
        "owner": "ProjectionTest",
        "field_name": "detail",
        "rule_id": "projection_test.typed_detail_mapping",
    }
    with pytest.raises(TypeError, match="ProjectionTest.detail.*mapping"):
        require_string_key_mapping(cast(Any, None), **kwargs)
    with pytest.raises(TypeError, match="ProjectionTest.detail keys.*strings"):
        require_string_key_mapping(cast(Any, {1: "malformed"}), **kwargs)


@pytest.mark.parametrize(
    "value",
    (
        ("",),
        ("  ",),
    ),
)
def test_require_string_sequence_rejects_present_blank_entries(value: tuple[str, ...]) -> None:
    with pytest.raises(
        ValueError,
        match=PROJECTION_ROW_STRING_SEQUENCE_RULE_ID,
    ):
        require_string_sequence(
            value,
            owner="ProjectionTest",
            field_name="refs",
            allow_none=False,
        )


def test_require_string_sequence_rejects_untyped_entries() -> None:
    with pytest.raises(
        TypeError,
        match=PROJECTION_ROW_STRING_SEQUENCE_RULE_ID,
    ):
        require_string_sequence(
            cast(Any, ("valid", 17)),
            owner="ProjectionTest",
            field_name="refs",
            allow_none=False,
        )


def test_require_string_tuple_owns_native_tuple_shape() -> None:
    assert require_string_tuple(("source", "proof"), subject="ProjectionTest.refs") == (
        "source",
        "proof",
    )
    with pytest.raises(TypeError, match=PROJECTION_ROW_STRING_TUPLE_RULE_ID):
        require_string_tuple(cast(Any, ["source"]), subject="ProjectionTest.refs")
    with pytest.raises(TypeError, match=PROJECTION_ROW_STRING_TUPLE_RULE_ID):
        require_string_tuple(cast(Any, ("source", 1)), subject="ProjectionTest.refs")
    with pytest.raises(ValueError, match=PROJECTION_ROW_STRING_TUPLE_RULE_ID):
        require_string_tuple(("  ",), subject="ProjectionTest.refs")


def test_row_collection_validates_mapping_keys_at_the_shared_boundary() -> None:
    valid = {"row_id": "r1", "value": "witness"}
    assert require_mapping_rows(
        [valid],
        owner="ProjectionTest",
        field_name="rows",
        allow_single_mapping=False,
    ) == (valid,)
    assert require_typed_rows(
        valid,
        owner="ProjectionTest",
        field_name="rows",
        row_types=(str,),
        row_description="row",
    ) == (valid,)

    for value in (
        cast(Any, {1: "malformed"}),
        cast(Any, [{"row_id": "ok"}, {2: "malformed"}]),
    ):
        with pytest.raises(TypeError, match=PROJECTION_ROW_SHAPE_RULE_ID):
            require_mapping_rows(
                value,
                owner="ProjectionTest",
                field_name="rows",
                allow_single_mapping=True,
            )
        with pytest.raises(TypeError, match=PROJECTION_ROW_SHAPE_RULE_ID):
            require_typed_rows(
                value,
                owner="ProjectionTest",
                field_name="rows",
                row_types=(str,),
                row_description="row",
            )
