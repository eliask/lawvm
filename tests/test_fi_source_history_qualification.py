"""Production-path qualification for FI source-history/currentness ownership."""

from typing import cast

import pytest

from lawvm.corpus_store import resolve_farchive_path
from lawvm.finland.source_history_qualification import (
    FI_REPLAY_SOURCE_HISTORY_RULE_ID,
    FiReplaySourceHistoryCommitment,
    FiReplaySourceHistoryQualificationCode,
    FiReplaySourceHistoryQualificationError,
    FiReplaySourceHistoryQualificationStatus,
    FiReplaySourceLabelKind,
    qualify_fi_replay_source_history,
)
from lawvm.finland.statute import ReplayResult

def test_source_history_adapter_rejects_lookalike_without_deriving_authority() -> None:
    with pytest.raises(FiReplaySourceHistoryQualificationError):
        qualify_fi_replay_source_history(cast(ReplayResult, object()))


@pytest.mark.skipif(
    not resolve_farchive_path("finlex.farchive")[0].exists(),
    reason="data/finlex.farchive not present; skipping FI source-history qualification",
)
def test_real_fi_replay_path_reports_missing_source_history_owner() -> None:
    """The real ReplayResult/ReplayProducts path remains honestly blocked."""

    from tests.corpus_pin_helpers import pinned_replay

    replay = pinned_replay("2009/953", mode="legal_pit", quiet=True)
    result = replay.source_history_qualification

    assert result.status is FiReplaySourceHistoryQualificationStatus.NOT_COMPUTED
    assert result.rule_id == FI_REPLAY_SOURCE_HISTORY_RULE_ID
    assert not result.valid
    assert not result.replay_authorized
    assert not result.authorizes_mutation
    assert not result.grants_execution_permit
    assert result.observation.has_durable_source_account is False
    assert result.observation.has_source_universe is False
    assert result.observation.source_head_label is not None
    assert result.observation.source_head_label.kind is FiReplaySourceLabelKind.SOURCE_ACCOUNT_HEAD_LABEL
    assert result.observation.source_head_label.kind is FiReplaySourceLabelKind.CURRENT_SOURCE_HEAD_LABEL
    assert result.observation.source_head_label.value == "2019/274"
    label_dict = result.observation.source_head_label.to_canonical_dict()
    assert label_dict["durable_source_account_fact"] is False
    assert label_dict["replay_authorized"] is False
    assert result.observation.to_canonical_dict()["has_source_universe"] is False
    assert {
        item.commitment for item in result.missing_owner_commitments
    } == set(FiReplaySourceHistoryCommitment)
    assert {
        item.commitment
        for item in result.issues
        if item.code is FiReplaySourceHistoryQualificationCode.OWNER_COMMITMENT_MISSING
    } == set(FiReplaySourceHistoryCommitment)
    assert "not a SourceAccountHead" in next(
        item.detail
        for item in result.issues
        if item.code is FiReplaySourceHistoryQualificationCode.SOURCE_ACCOUNT_UNAVAILABLE
    )
    assert "no independently supplied source universe" in next(
        item.detail
        for item in result.issues
        if item.code is FiReplaySourceHistoryQualificationCode.SOURCE_UNIVERSE_UNAVAILABLE
    )
