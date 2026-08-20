from typing import Any, cast

import pytest

from lawvm.core.frozen_values import FrozenDict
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


def test_write_receipt_hash_map_defaults_are_frozen_dicts() -> None:
    receipt = _receipt()
    assert type(receipt.pre_hashes) is FrozenDict
    assert receipt.pre_hashes == FrozenDict()
    assert type(receipt.post_hashes) is FrozenDict
    assert receipt.post_hashes == FrozenDict()


def test_write_receipt_hash_maps_survive_caller_dict_mutation_after_construct() -> None:
    caller_pre = {"section:1": "sha256:pre"}
    caller_post = {"section:1": "sha256:post"}
    receipt = _receipt(pre_hashes=caller_pre, post_hashes=caller_post)
    expected_pre = dict(receipt.pre_hashes)
    expected_post = dict(receipt.post_hashes)
    caller_pre["section:1"] = "mutated"
    caller_pre["injected"] = "x"
    caller_post["section:1"] = "mutated"
    caller_post["injected"] = "x"
    assert dict(receipt.pre_hashes) == expected_pre
    assert dict(receipt.post_hashes) == expected_post
    assert isinstance(receipt.pre_hashes, FrozenDict)
    assert isinstance(receipt.post_hashes, FrozenDict)


def test_write_receipt_hash_map_nested_mutation_is_blocked() -> None:
    receipt = _receipt(
        pre_hashes={"section:1": "sha256:pre"},
        post_hashes={"section:1": "sha256:post"},
    )
    with pytest.raises(TypeError, match="FrozenDict is immutable"):
        cast(Any, receipt.pre_hashes)["section:1"] = "mutated"
    with pytest.raises(TypeError, match="FrozenDict is immutable"):
        cast(Any, receipt.post_hashes)["section:1"] = "mutated"
