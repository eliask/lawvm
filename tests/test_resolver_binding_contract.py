from typing import Any, cast

import pytest

from lawvm.core.frozen_values import FrozenDict
from lawvm.core.resolver_binding import (
    RESOLVER_BINDING_DETAIL_RULE_ID,
    RUNG_SCOPED_FIND,
    ResolverCandidateSet,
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


def test_resolver_binding_detail_defaults_are_frozen_dicts() -> None:
    binding = _binding()
    assert type(binding.detail) is FrozenDict
    assert binding.detail == FrozenDict()


def test_resolver_binding_detail_is_frozen_and_copied() -> None:
    source = {"reason": "scoped"}
    binding = _binding(detail=source)

    source["reason"] = "tampered"
    assert binding.detail == {"reason": "scoped"}
    assert isinstance(binding.detail, FrozenDict)
    with pytest.raises(TypeError, match="FrozenDict is immutable"):
        cast(FrozenDict, binding.detail)["reason"] = "tampered again"


def test_resolver_candidate_set_is_canonical_and_permutation_stable() -> None:
    candidate_set = ResolverCandidateSet(
        paths=(
            (("section", "2"),),
            (("section", "1"),),
            (("section", "2"),),
        ),
        complete=True,
    )
    assert candidate_set.paths == (
        (("section", "1"),),
        (("section", "2"),),
    )
    assert candidate_set.candidate_count == 2

    binding = _binding(
        candidate_count=2,
        candidate_set=candidate_set,
    )
    assert binding.candidate_set == candidate_set


def test_resolver_binding_rejects_complete_set_missing_resolved_target() -> None:
    with pytest.raises(ValueError, match="one of the complete candidates"):
        _binding(
            candidate_count=1,
            candidate_set=ResolverCandidateSet(
                paths=((("chapter", "1"), ("section", "8")),),
                complete=True,
            ),
        )
