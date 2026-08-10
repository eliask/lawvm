from __future__ import annotations

from typing import Any, cast

import pytest

from lawvm.core.frozen_values import FrozenDict
from lawvm.core.resolver_binding import (
    RESOLVER_BINDING_DETAIL_RULE_ID,
    RUNG_SCOPED_FIND,
    ResolverBinding,
)


def _binding(**kwargs: Any) -> ResolverBinding:
    return ResolverBinding(
        binding_id="rb:test",
        op_label="[test] REPLACE 1 §",
        target_text="section:1",
        target_path=(("section", "1"),),
        binding_status="resolved",
        policy_id="test.policy.v1",
        rung_id=RUNG_SCOPED_FIND,
        **kwargs,
    )


@pytest.mark.parametrize(
    "detail",
    (
        cast(Any, None),
        cast(Any, {1: "malformed key"}),
        cast(Any, {"reason": 7}),
    ),
)
def test_resolver_binding_rejects_untyped_detail(detail: object) -> None:
    with pytest.raises(TypeError, match=rf"{RESOLVER_BINDING_DETAIL_RULE_ID}"):
        _binding(detail=detail)


def test_resolver_binding_detail_is_frozen_and_copied() -> None:
    source = {"reason": "scoped"}
    binding = _binding(detail=source)

    source["reason"] = "tampered"
    assert binding.detail == {"reason": "scoped"}
    assert isinstance(binding.detail, FrozenDict)
    with pytest.raises(TypeError, match="FrozenDict is immutable"):
        cast(FrozenDict, binding.detail)["reason"] = "tampered again"
