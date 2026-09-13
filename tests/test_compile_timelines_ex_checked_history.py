"""Private compile custody: compile_timelines_ex receives a Core-neutral account.

PRIMARY BOUNDARY. Default compile stays empty. A CORE-1-agreed checked
history input declares contribution producers and lands through accepted W1.
Not serving, not PIT cutover, not maintained-route activation.
"""

from __future__ import annotations

import pytest

from lawvm.core.ir import IRNode, IRNodeKind, IRStatute
from lawvm.core.timeline import compile_timelines_ex
from lawvm.core.timeline_output_verification import TimelineOutputVerificationAgreement
from lawvm.core.timeline_results import TimelineCompleteHistoryInputAccount
from tests.test_timeline_history_input_account import _positive_account


def _statute() -> IRStatute:
    return IRStatute(
        statute_id="test/compile-checked-history",
        title="Checked history compile",
        body=IRNode(kind=IRNodeKind.BODY),
    )


def test_default_compile_still_uses_empty_contribution_policy() -> None:
    result = compile_timelines_ex(_statute(), [])
    assert (
        result.complete_history_input_account.contribution_policy.policy_id
        == TimelineCompleteHistoryInputAccount.from_legacy(
            result.input_account,
            ordered_temporal_event_root=result.complete_history_input_account.ordered_temporal_event_root,
        ).contribution_policy.policy_id
    )
    assert result.complete_history_input_account.contribution_count == 0
    assert type(result.output_verification_agreement) is TimelineOutputVerificationAgreement


def test_core1_disagreement_refuses_before_contribution_producers() -> None:
    with pytest.raises(TypeError, match="exact TimelineCheckedTransitionHistoryInputAccount"):
        compile_timelines_ex(
            _statute(),
            [],
            checked_transition_history_input=object(),  # ty: ignore[invalid-argument-type]
        )


def test_core1_account_lands_through_accepted_w1() -> None:
    account = _positive_account()
    result = compile_timelines_ex(
        _statute(),
        [],
        checked_transition_history_input=account,
    )
    assert result.complete_history_input_account.contribution_count == 1
    assert result.complete_history_input_account.contribution_occurrence_roots == account.contribution_occurrence_roots
    assert type(result.output_verification_agreement) is TimelineOutputVerificationAgreement
