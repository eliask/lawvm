"""Totality and ownership invariants for the shared candidate-set carrier."""

import json
from dataclasses import replace
from typing import Any, cast

import pytest

from lawvm.core.candidate_set_coverage import (
    CandidateSetCoverage,
    candidate_set_evidence_report,
)
from lawvm.core.frozen_values import FrozenDict

def test_candidate_set_coverage_is_keyword_only_and_non_positional() -> None:
    coverage = _coverage()

    assert not hasattr(coverage, "__dict__")
    assert not hasattr(CandidateSetCoverage, "__match_args__")
    with pytest.raises(TypeError):
        cast(Any, CandidateSetCoverage)(
            "scope-1",
            "interpretation",
            "elaborate",
            "candidate-set-test",
            "synthetic ownership witness",
            "partial",
            0,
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


def test_candidate_set_rejects_untyped_direct_metadata() -> None:
    coverage = _coverage()

    with pytest.raises(TypeError, match="scope_id.*string"):
        replace(coverage, scope_id=cast(Any, 1))
    with pytest.raises(TypeError, match="candidate_ids.*strings"):
        replace(coverage, candidate_ids=cast(Any, ("candidate-1", 1)))
    with pytest.raises(TypeError, match="blocker_families.*tuple"):
        replace(coverage, blocker_families=cast(Any, ["candidate_set_gap"]))
    with pytest.raises(TypeError, match="blocker_counts.*keys.*strings"):
        replace(coverage, blocker_counts=cast(Any, {1: 1}))


def test_candidate_set_map_defaults_are_frozen_dicts() -> None:
    """Empty coverage maps must start as FrozenDict, not shared mutable dicts."""
    coverage = _coverage()
    assert type(coverage.blocker_counts) is FrozenDict
    assert coverage.blocker_counts == FrozenDict()
    assert type(coverage.detail) is FrozenDict
    assert coverage.detail == FrozenDict()


def test_candidate_set_maps_survive_caller_dict_mutation_after_construct() -> None:
    """Coverage map fields must not alias caller-owned mutable dicts (deep-ownership falsifier)."""
    caller_blockers = {"candidate_set_gap": 2}
    caller_detail: dict[str, object] = {"witness": "source"}
    coverage = replace(
        _coverage(),
        blocker_counts=caller_blockers,
        detail=caller_detail,
    )
    expected_blockers = dict(coverage.blocker_counts)
    expected_detail = dict(coverage.detail)
    caller_blockers["candidate_set_gap"] = 99
    caller_blockers["injected"] = 1
    caller_detail["witness"] = "mutated"
    caller_detail["injected"] = True
    assert dict(coverage.blocker_counts) == expected_blockers
    assert dict(coverage.detail) == expected_detail
    assert isinstance(coverage.blocker_counts, FrozenDict)
    assert isinstance(coverage.detail, FrozenDict)
    with pytest.raises(TypeError, match="FrozenDict is immutable"):
        cast(Any, coverage.blocker_counts)["blocked"] = 1
    with pytest.raises(TypeError, match="FrozenDict is immutable"):
        cast(Any, coverage.detail)["blocked"] = "x"


def test_candidate_set_rejects_blank_native_candidate_ids() -> None:
    coverage = _coverage(candidate_count=1)
    with pytest.raises(ValueError, match=r"candidate_set_coverage\.string_tuple"):
        replace(coverage, candidate_ids=("  ",))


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


def test_candidate_set_mapping_rejects_malformed_blocker_and_row_shapes() -> None:
    base = {
        "scope_id": "scope-1",
        "candidate_set_kind": "interpretation",
        "phase": "elaborate",
        "rule_id": "candidate-set-test",
        "reason": "synthetic malformed-shape witness",
        "completeness_status": "partial",
        "candidate_count": 0,
        "missing_candidate_count": 0,
    }
    with pytest.raises(ValueError, match="blocker_counts.*mapping"):
        candidate_set_evidence_report(
            {**base, "blocker_counts": "not-a-mapping"},
            jurisdiction="fi",
        )

    valid = CandidateSetCoverage(
        scope_id="scope-1",
        candidate_set_kind="interpretation",
        phase="elaborate",
        rule_id="candidate-set-test",
        reason="synthetic malformed-shape witness",
        completeness_status="partial",
        candidate_count=0,
        missing_candidate_count=0,
    )
    with pytest.raises(
        TypeError,
        match=r"CandidateSetCoverage\.certificates\[1\].*certificate or mapping",
    ):
        candidate_set_evidence_report(
            cast(Any, (valid, object())),
            jurisdiction="fi",
        )

    with pytest.raises(TypeError, match="CandidateSetCoverage.certificates.*list/tuple"):
        candidate_set_evidence_report(cast(Any, "not-a-row-collection"), jurisdiction="fi")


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


def test_candidate_set_mapping_rejects_untyped_required_metadata() -> None:
    base = {
        "scope_id": "scope-1",
        "candidate_set_kind": "interpretation",
        "phase": "elaborate",
        "rule_id": "candidate-set-test",
        "reason": "synthetic typed-boundary witness",
        "completeness_status": "partial",
        "candidate_count": 0,
        "missing_candidate_count": 0,
    }

    with pytest.raises(
        TypeError,
        match=r"CandidateSetCoverage\.scope_id must be a string",
    ):
        candidate_set_evidence_report(
            {**base, "scope_id": 1},
            jurisdiction="fi",
        )


def test_candidate_set_mapping_rejects_untyped_sequence_members() -> None:
    base = {
        "scope_id": "scope-1",
        "candidate_set_kind": "interpretation",
        "phase": "elaborate",
        "rule_id": "candidate-set-test",
        "reason": "synthetic typed-sequence witness",
        "completeness_status": "partial",
        "candidate_count": 1,
        "missing_candidate_count": 0,
    }

    with pytest.raises(
        TypeError,
        match=r"CandidateSetCoverage\.candidate_ids\[0\] must be a string",
    ):
        candidate_set_evidence_report(
            {**base, "candidate_ids": [1]},
            jurisdiction="fi",
        )
    with pytest.raises(
        TypeError,
        match=r"CandidateSetCoverage\.blocker_families\[0\] must be a string",
    ):
        candidate_set_evidence_report(
            {**base, "blocker_families": [object()]},
            jurisdiction="fi",
        )


def test_candidate_set_rejects_non_string_detail_keys() -> None:
    coverage = _coverage()

    with pytest.raises(TypeError, match=r"candidate_set_coverage\.typed_detail_mapping"):
        replace(coverage, detail=cast(Any, {1: "malformed witness"}))

    with pytest.raises(TypeError, match=r"candidate_set_coverage\.typed_detail_mapping"):
        candidate_set_evidence_report(
            cast(Any, {
                "scope_id": "scope-1",
                "candidate_set_kind": "interpretation",
                "phase": "elaborate",
                "rule_id": "candidate-set-test",
                "reason": "synthetic malformed detail witness",
                "completeness_status": "partial",
                "candidate_count": 0,
                "missing_candidate_count": 0,
                1: "malformed witness",
            }),
            jurisdiction="fi",
        )


def test_candidate_set_to_dict_is_an_exact_wire_projection() -> None:
    coverage = replace(
        _coverage(candidate_count=1, candidate_ids=("candidate-1",)),
        detail={"nested": {"ids": ("candidate-1",)}, "weight": 1.5},
    )

    payload = coverage.to_dict()

    assert json.dumps(payload, sort_keys=True) == json.dumps(
        {
            "scope_id": "scope-1",
            "candidate_set_kind": "interpretation",
            "phase": "elaborate",
            "rule_id": "candidate-set-test",
            "reason": "synthetic ownership witness",
            "completeness_status": "partial",
            "candidate_count": 1,
            "candidate_ids": ["candidate-1"],
            "missing_candidate_count": 0,
            "selected_candidate_ids": [],
            "blocker_counts": {},
            "blocker_families": [],
            "next_promotion_allowed": False,
            "next_promotion_requires": [],
            "nested": {"ids": ["candidate-1"]},
            "weight": 1.5,
        },
        sort_keys=True,
    )


def test_candidate_set_to_dict_rejects_unsupported_detail_values() -> None:
    with pytest.raises(TypeError, match="frozen_values.diagnostic_value"):
        replace(_coverage(), detail={"unsupported": object()})
