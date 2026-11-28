from typing import Any, cast

import pytest

from lawvm.core.filter_result import (
    FILTER_RESULT_CARRIER_SHAPE_RULE_ID,
    FilterConservationError,
    FilterResult,
    PendingItem,
    RejectedItem,
    assert_filter_conservation_report_matches_result,
    assert_filter_result_conservation,
    check_filter_result_conservation,
    compose_filter_results,
    filter_result_from_parts,
)

def test_filter_result_preserves_accepted_and_rejected_lanes() -> None:
    rejected = RejectedItem(item="drop-a", reason="unsupported", reason_code="UNSUPPORTED")

    result = filter_result_from_parts(
        accepted_items=["keep-a", "keep-b"],
        rejected_items=[rejected],
    )

    assert result == FilterResult(
        accepted_items=("keep-a", "keep-b"),
        rejected_items=(rejected,),
    )
    assert result.rejected_payloads() == ("drop-a",)
    assert result.rejected_reason_counts() == {"unsupported": 1}


def test_filter_result_rejected_reason_counts_group_owned_rejections() -> None:
    result = FilterResult(
        rejected_items=(
            RejectedItem(item="a", reason="same"),
            RejectedItem(item="b", reason="same"),
            RejectedItem(item="c", reason="other"),
        )
    )

    assert result.rejected_reason_counts() == {"same": 2, "other": 1}


def test_rejected_item_requires_reason() -> None:
    with pytest.raises(ValueError, match="reason"):
        RejectedItem(item="drop-a", reason="")


@pytest.mark.parametrize("field_name", ("reason", "reason_code"))
def test_rejected_item_rejects_non_string_text_fields(field_name: str) -> None:
    values: dict[str, Any] = {"reason": "unsupported", "reason_code": "code"}
    values[field_name] = 7
    with pytest.raises(TypeError, match=FILTER_RESULT_CARRIER_SHAPE_RULE_ID):
        RejectedItem(item="drop-a", **cast(Any, values))


@pytest.mark.parametrize("field_name", ("accepted_items", "rejected_items", "pending_items"))
def test_filter_result_rejects_scalar_lanes(field_name: str) -> None:
    with pytest.raises(TypeError, match=FILTER_RESULT_CARRIER_SHAPE_RULE_ID):
        FilterResult(**cast(Any, {field_name: "not-a-lane"}))


def test_filter_result_from_parts_rejects_scalar_lane_before_string_splitting() -> None:
    with pytest.raises(TypeError, match=FILTER_RESULT_CARRIER_SHAPE_RULE_ID):
        filter_result_from_parts(accepted_items=cast(Any, "not-a-lane"))


def test_filter_result_normalizes_iterables_to_tuples() -> None:
    result = FilterResult(
        accepted_items=cast(Any, ["keep-a"]),
        rejected_items=cast(Any, [RejectedItem(item="drop-a", reason="rule")]),
    )

    assert result.accepted_items == ("keep-a",)
    assert result.rejected_payloads() == ("drop-a",)


def test_compose_filter_results_preserves_both_residual_ledgers() -> None:
    first, second, third = object(), object(), object()
    upstream = FilterResult(
        accepted_items=(first, second),
        pending_items=(
            PendingItem(
                item=third,
                reason="awaiting event",
                reason_code="pending_event",
                condition="external_event",
            ),
        ),
    )
    downstream = FilterResult(
        accepted_items=(first,),
        rejected_items=(
            RejectedItem(
                item=second,
                reason="phase-local admission rejected",
                reason_code="admission_rejected",
            ),
        ),
    )

    result = compose_filter_results((first, second, third), upstream, downstream)

    assert result.accepted_items == (first,)
    assert result.rejected_payloads() == (second,)
    assert result.pending_payloads() == (third,)


def test_conservation_attachment_rejects_same_cardinality_substitution() -> None:
    """Same-cardinality substitution is not the report's original population."""

    original, substituted = object(), object()
    assert original is not substituted
    good = FilterResult(accepted_items=(original,))
    proof = assert_filter_result_conservation((original,), good)
    assert proof.original_occurrences[0] is original
    assert proof.accepted_occurrences[0] is original
    assert_filter_conservation_report_matches_result(good, proof)
    bad = FilterResult(accepted_items=(substituted,))
    with pytest.raises(FilterConservationError, match="ordered-occurrence binding"):
        assert_filter_conservation_report_matches_result(bad, proof)
    rechecked = check_filter_result_conservation((original,), bad)
    assert rechecked.conservation_status == "violated"
    assert rechecked.missing_count == 1
    assert rechecked.duplicated_or_foreign_count == 1

    def _same(label: str) -> tuple[str, ...]:
        return (label,)

    left, right = _same("same"), _same("same")
    assert left == right and left is not right
    ordered = FilterResult(accepted_items=(left, right))
    ordered_proof = assert_filter_result_conservation((left, right), ordered)
    assert_filter_conservation_report_matches_result(ordered, ordered_proof)
    with pytest.raises(FilterConservationError, match="ordered-occurrence binding"):
        assert_filter_conservation_report_matches_result(
            FilterResult(accepted_items=(right, left)),
            ordered_proof,
        )
    with pytest.raises(FilterConservationError, match="ordered-occurrence binding"):
        assert_filter_conservation_report_matches_result(
            FilterResult(accepted_items=(right,)),
            assert_filter_result_conservation((left,), FilterResult(accepted_items=(left,))),
        )


def test_compose_filter_results_rejects_downstream_reach_back() -> None:
    accepted, rejected = object(), object()
    upstream = FilterResult(
        accepted_items=(accepted,),
        rejected_items=(RejectedItem(item=rejected, reason="upstream reject"),),
    )
    downstream = FilterResult(accepted_items=(accepted, rejected))

    with pytest.raises(FilterConservationError, match="duplicated_or_foreign=1"):
        compose_filter_results((accepted, rejected), upstream, downstream)
