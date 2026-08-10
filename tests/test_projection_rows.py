"""Shared projection-row boundary validators."""

from __future__ import annotations

from typing import Any, cast

import pytest

from lawvm.core.projection_rows import require_string_key_mapping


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
