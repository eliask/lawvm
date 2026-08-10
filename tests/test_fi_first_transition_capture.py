"""D9 first-transition capture proof-boundary tests."""

from __future__ import annotations

import pytest

from lawvm.finland.fi_fi_attribution import (
    FI_FIRST_TRANSITION_CAPTURE_RULE_ID,
    FI_FIRST_DIVERGENT_TRANSITION_RULE_ID,
    FiFiFirstTransitionCapture,
)


def _capture(
    *,
    replay_before: str = "root-before",
    oracle_before: str = "root-before",
    replay_after: str = "replay-after",
    oracle_after: str = "oracle-after",
) -> FiFiFirstTransitionCapture:
    return FiFiFirstTransitionCapture(
        rule_id=FI_FIRST_TRANSITION_CAPTURE_RULE_ID,
        transition_id="transition-1",
        source_statute="2022/679",
        sequence=3,
        operation_occurrence_id="occurrence-1",
        event_ids=("event-1",),
        replay_before_state_root=replay_before,
        oracle_before_state_root=oracle_before,
        replay_after_state_root=replay_after,
        oracle_after_state_root=oracle_after,
    )


def test_first_transition_capture_requires_equal_pre_and_divergent_post_roots() -> None:
    witness = _capture().prove()

    assert witness.rule_id == FI_FIRST_DIVERGENT_TRANSITION_RULE_ID
    assert witness.replay_before_state_root == witness.oracle_before_state_root
    assert witness.replay_after_state_root != witness.oracle_after_state_root
    assert witness.to_dict()["replay_authorized"] is False


@pytest.mark.parametrize(
    "kwargs",
    [
        {"replay_before": "replay-before", "oracle_before": "oracle-before"},
        {"replay_after": "same", "oracle_after": "same"},
    ],
)
def test_first_transition_capture_rejects_non_first_boundary(kwargs: dict[str, str]) -> None:
    with pytest.raises(ValueError):
        _capture(**kwargs).prove()
