from __future__ import annotations

from typing import Any, cast

import pytest

from lawvm.core.write_receipt import (
    WRITE_RECEIPT_POST_HASHES_RULE_ID,
    WRITE_RECEIPT_PRE_HASHES_RULE_ID,
    WriteReceipt,
)


def _receipt(**kwargs: Any) -> WriteReceipt:
    return WriteReceipt(
        op_id="op-test",
        helper="test-helper",
        action="replace",
        bound_target_path=None,
        landed_primary_path=None,
        **kwargs,
    )


@pytest.mark.parametrize(
    ("field_name", "rule_id"),
    (
        ("pre_hashes", WRITE_RECEIPT_PRE_HASHES_RULE_ID),
        ("post_hashes", WRITE_RECEIPT_POST_HASHES_RULE_ID),
    ),
)
def test_write_receipt_hash_maps_reject_non_string_keys(field_name: str, rule_id: str) -> None:
    with pytest.raises(TypeError, match=rf"{rule_id}"):
        _receipt(**{field_name: cast(Any, {1: "digest"})})


@pytest.mark.parametrize(
    ("field_name", "rule_id"),
    (
        ("pre_hashes", WRITE_RECEIPT_PRE_HASHES_RULE_ID),
        ("post_hashes", WRITE_RECEIPT_POST_HASHES_RULE_ID),
    ),
)
def test_write_receipt_hash_maps_reject_non_string_values(field_name: str, rule_id: str) -> None:
    with pytest.raises(TypeError, match=rf"{rule_id}"):
        _receipt(**{field_name: cast(Any, {"section:1": 17})})


def test_write_receipt_hash_maps_accept_absent_subtree_marker() -> None:
    receipt = _receipt(
        pre_hashes={"section:1": ""},
        post_hashes={"section:1": "sha256:abc"},
    )

    assert receipt.pre_hashes["section:1"] == ""
    assert receipt.post_hashes["section:1"] == "sha256:abc"
