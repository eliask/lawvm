"""Totality and ownership invariants for the shared candidate-set carrier."""

from __future__ import annotations

import pytest

from lawvm.core.candidate_set_coverage import (
    CandidateSetCoverage,
    candidate_set_evidence_report,
)


def _coverage(
    *,
    candidate_count: int = 0,
    candidate_ids: tuple[str, ...] = (),
    selected_candidate_ids: tuple[str, ...] = (),
) -> CandidateSetCoverage:
    return CandidateSetCoverage(
        scope_id="scope-1",
        candidate_set_kind="interpretation",
        phase="elaborate",
        rule_id="candidate-set-test",
        reason="synthetic ownership witness",
        completeness_status="partial",
        candidate_count=candidate_count,
        candidate_ids=candidate_ids,
        missing_candidate_count=0,
        selected_candidate_ids=selected_candidate_ids,
    )


def test_candidate_set_rejects_selected_id_without_enumerated_owner() -> None:
    with pytest.raises(ValueError, match="selected_candidate_ids.*subset"):
        _coverage(selected_candidate_ids=("ghost",))

    # A selected candidate is valid once the same identity is actually owned by
    # the enumerated candidate set.
    assert _coverage(
        candidate_count=1,
        candidate_ids=("ghost",),
        selected_candidate_ids=("ghost",),
    ).selected_candidate_ids == ("ghost",)


def test_candidate_set_mapping_projection_preserves_selection_ownership_check() -> None:
    with pytest.raises(ValueError, match="selected_candidate_ids.*subset"):
        candidate_set_evidence_report(
            {
                "scope_id": "scope-1",
                "candidate_set_kind": "interpretation",
                "phase": "elaborate",
                "rule_id": "candidate-set-test",
                "reason": "synthetic ownership witness",
                "completeness_status": "partial",
                "candidate_count": 0,
                "candidate_ids": [],
                "selected_candidate_ids": ["ghost"],
            },
            jurisdiction="fi",
        )


def test_candidate_set_mapping_rejects_string_promotion_flag() -> None:
    with pytest.raises(ValueError, match="next_promotion_allowed.*boolean"):
        candidate_set_evidence_report(
            {
                "scope_id": "scope-1",
                "candidate_set_kind": "interpretation",
                "phase": "elaborate",
                "rule_id": "candidate-set-test",
                "reason": "synthetic promotion-status witness",
                "completeness_status": "complete",
                "candidate_count": 1,
                "candidate_ids": ["candidate-1"],
                "selected_candidate_ids": ["candidate-1"],
                "next_promotion_allowed": "false",
            },
            jurisdiction="fi",
        )
