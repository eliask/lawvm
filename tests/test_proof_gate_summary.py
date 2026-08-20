from dataclasses import replace
from typing import Any, Callable, cast

import pytest

from lawvm.core.frozen_values import FrozenDict
from lawvm.core.proof_gate_summary import (
    PROOF_GATE_SUMMARY_COUNT_MAPPING_RULE_ID,
    ProofGateSummary,
    proof_gate_summary_from_surfaces,
)

def _summary() -> ProofGateSummary:
    return ProofGateSummary(
        schema="lawvm.test.proof_gate_summary.v1",
        scope="unit-test",
        closed=False,
        open_gate_signal_count=0,
        ownership_failed_gate_count=0,
    )


def test_proof_gate_summary_count_maps_survive_caller_dict_mutation() -> None:
    """Count-map fields must not alias caller-owned mutable dicts (deep-ownership falsifier)."""
    caller_owned = {"unproved_mutation_boundary_proofs": 2}
    summary = ProofGateSummary(
        schema="lawvm.test.proof_gate_summary.v1",
        scope="unit-test",
        closed=False,
        open_gate_signal_count=2,
        ownership_failed_gate_count=0,
        unowned_counts=caller_owned,
    )
    expected = dict(summary.unowned_counts)
    caller_owned["unproved_mutation_boundary_proofs"] = 99
    caller_owned["new_gate"] = 1
    assert dict(summary.unowned_counts) == expected
    assert isinstance(summary.unowned_counts, FrozenDict)
    with pytest.raises(TypeError, match="FrozenDict is immutable"):
        summary.unowned_counts["blocked"] = 1


def test_proof_gate_summary_uses_non_positional_semantic_waist() -> None:
    """The evidence account cannot regress into a positional tuple shape."""
    assert not hasattr(ProofGateSummary, "__match_args__")
    constructor = cast(Callable[..., object], ProofGateSummary)
    with pytest.raises(TypeError):
        constructor("lawvm.test.proof_gate_summary.v1", "unit-test", False, 0, 0)


def test_proof_gate_summary_rejects_untyped_direct_metadata() -> None:
    summary = _summary()

    with pytest.raises(TypeError, match="schema.*string"):
        replace(summary, schema=cast(Any, 1))
    with pytest.raises(TypeError, match="safe_default.*string"):
        replace(summary, safe_default=cast(Any, 1))
    with pytest.raises(TypeError, match="does_not_claim.*strings"):
        replace(summary, does_not_claim=cast(Any, ("replay_authorization", 1)))
    with pytest.raises(TypeError, match="count keys.*strings"):
        replace(summary, unowned_counts=cast(Any, {1: 1}))


def test_proof_gate_summary_rejects_blank_disclaimer_entries() -> None:
    with pytest.raises(ValueError, match=r"proof_gate_summary\.string_tuple"):
        replace(_summary(), does_not_claim=("  ", "replay_authorization"))


def test_proof_gate_summary_production_path_rejects_non_string_count_keys() -> None:
    with pytest.raises(TypeError, match=PROOF_GATE_SUMMARY_COUNT_MAPPING_RULE_ID):
        proof_gate_summary_from_surfaces(
            schema="lawvm.test.proof_gate_summary.v1",
            scope="unit-test",
            closed=False,
            failed_gates=(),
            unowned_counts=cast(Any, {1: 1}),
        )

    with pytest.raises(TypeError, match=PROOF_GATE_SUMMARY_COUNT_MAPPING_RULE_ID):
        proof_gate_summary_from_surfaces(
            schema="lawvm.test.proof_gate_summary.v1",
            scope="unit-test",
            closed=False,
            failed_gates=(),
            evidence_summary=cast(
                Any,
                {"source_unit_coverage_status_counts": {1: 1}},
            ),
        )


def test_proof_gate_summary_rejects_empty_count_keys_in_all_ingress_paths() -> None:
    with pytest.raises(ValueError, match=PROOF_GATE_SUMMARY_COUNT_MAPPING_RULE_ID):
        proof_gate_summary_from_surfaces(
            schema="lawvm.test.proof_gate_summary.v1",
            scope="unit-test",
            closed=False,
            failed_gates=(),
            unowned_counts={"": 1},
        )

    with pytest.raises(ValueError, match=PROOF_GATE_SUMMARY_COUNT_MAPPING_RULE_ID):
        ProofGateSummary(
            schema="lawvm.test.proof_gate_summary.v1",
            scope="unit-test",
            closed=False,
            open_gate_signal_count=0,
            ownership_failed_gate_count=0,
            unowned_counts={"": 1},
        )

    with pytest.raises(ValueError, match=PROOF_GATE_SUMMARY_COUNT_MAPPING_RULE_ID):
        proof_gate_summary_from_surfaces(
            schema="lawvm.test.proof_gate_summary.v1",
            scope="unit-test",
            closed=False,
            failed_gates=(),
            evidence_summary=cast(
                Any,
                {"source_unit_coverage_status_counts": {"": 1}},
            ),
        )


def test_proof_gate_summary_buckets_frontiers_without_replay_authority() -> None:
    summary = cast(dict[str, Any], proof_gate_summary_from_surfaces(
        schema="lawvm.test.proof_gate_summary.v1",
        scope="unit-test",
        closed=False,
        failed_gates=("failed_ops_present",),
        unowned_counts={"unproved_mutation_boundary_proofs": 2, "zero": 0},
        manual_or_other_frontier_work_items=[
            {
                "owner_phase": "apply",
                "frontier_status": "failed_operation_frontier",
                "required_claim_kind": "fi.v1.FAILED_OPERATION_RESOLUTION",
            },
            {
                "owner_phase": "oracle",
                "frontier_status": "comparison_frontier",
                "required_claim_kind": "oracle_residual_review",
            },
        ],
        coverage_frontier_work_items=[
            {
                "owner_phase": "candidate_set",
                "frontier_status": "partial_candidate_set_frontier",
                "required_claim_kind": "fi.v1.OPERATION_CUE_EXHAUSTIVENESS_CERTIFICATE",
            },
        ],
        candidate_set_coverages=[
            {
                "candidate_set_kind": "fi_strict_report_operation_cue_coverage",
                "completeness_status": "partial",
            }
        ],
        evidence_summary={
            "source_completeness": {
                "chain_length": 5,
                "dates_available": 3,
                "missing_dates": 2,
                "missing_sources": 1,
                "source_available": 4,
            },
            "source_unit_coverage_status_counts": {
                "blocked": 1,
                "covered": 3,
                "unclassified": 2,
            },
            "potential_operation_classification_counts": {
                "compiled": 2,
                "blocked": 1,
                "unclassified": 4,
            },
            "regex_recognition_coverage_status_counts": {"unclassified_gap": 3},
            "regex_recognition_unclassified_gap_count": 3,
            "temporal_resolution_status_counts": {
                "fixed_date": 4,
                "future_effective_date": 1,
                "unknown_effective_date": 2,
                "unresolved_contingent": 1,
            },
            "source_pathology_execution_authorization_status_counts": {
                "source_pathology_not_replay_authority": 1,
            },
            "source_pathology_execution_authorization_strict_blocked_count": 1,
            "failed_operation_execution_authorization_status_counts": {
                "failed_operation_not_replay_authority": 1,
            },
            "failed_operation_execution_authorization_strict_blocked_count": 1,
            "strict_report_candidate_set_execution_authorization_status_counts": {
                "candidate_set_incomplete_not_replay_authority": 2,
            },
            "strict_report_candidate_set_execution_authorization_strict_blocked_count": 2,
            "recovery_execution_authorization_status_counts": {
                "recovery_projection_not_replay_authority": 3,
                "strict_recovery_blocked": 2,
            },
            "recovery_execution_authorization_strict_blocked_count": 2,
        },
        manual_claim_kind_prefixes=("fi.v1.",),
    ).to_dict())

    assert summary["open_gate_signal_count"] == 31
    assert summary["ownership_failed_gate_counts"] == {"failed_ops_present": 1}
    assert summary["unowned_counts"] == {"unproved_mutation_boundary_proofs": 2}
    assert summary["frontier_work_item_count"] == 3
    assert summary["manual_claim_frontier_count"] == 1
    assert summary["coverage_frontier_count"] == 1
    assert summary["other_frontier_count"] == 1
    assert summary["required_claim_kind_counts"] == {
        "fi.v1.FAILED_OPERATION_RESOLUTION": 1,
        "fi.v1.OPERATION_CUE_EXHAUSTIVENESS_CERTIFICATE": 1,
        "oracle_residual_review": 1,
    }
    assert summary["manual_frontier_required_claim_kind_counts"] == {
        "fi.v1.FAILED_OPERATION_RESOLUTION": 1,
    }
    assert summary["coverage_frontier_required_claim_kind_counts"] == {
        "fi.v1.OPERATION_CUE_EXHAUSTIVENESS_CERTIFICATE": 1,
    }
    assert summary["other_frontier_required_claim_kind_counts"] == {
        "oracle_residual_review": 1,
    }
    assert summary["candidate_set_completeness_counts"] == {"partial": 1}
    assert summary["source_completeness_counts"] == {
        "chain_length": 5,
        "dates_available": 3,
        "missing_dates": 2,
        "missing_sources": 1,
        "source_available": 4,
    }
    assert summary["source_completeness_missing_count"] == 3
    assert summary["source_unit_coverage_status_counts"] == {
        "blocked": 1,
        "covered": 3,
        "unclassified": 2,
    }
    assert summary["source_unit_unresolved_count"] == 3
    assert summary["potential_operation_classification_counts"] == {
        "blocked": 1,
        "compiled": 2,
        "unclassified": 4,
    }
    assert summary["potential_operation_unresolved_count"] == 5
    assert summary["regex_recognition_coverage_status_counts"] == {
        "unclassified_gap": 3,
    }
    assert summary["regex_recognition_unclassified_gap_count"] == 3
    assert summary["temporal_resolution_status_counts"] == {
        "fixed_date": 4,
        "future_effective_date": 1,
        "unknown_effective_date": 2,
        "unresolved_contingent": 1,
    }
    assert summary["temporal_resolution_unresolved_count"] == 4
    assert summary["source_pathology_authorization_status_counts"] == {
        "source_pathology_not_replay_authority": 1,
    }
    assert summary["source_pathology_authorization_blocked_count"] == 1
    assert summary["failed_operation_authorization_status_counts"] == {
        "failed_operation_not_replay_authority": 1,
    }
    assert summary["failed_operation_authorization_blocked_count"] == 1
    assert summary["candidate_set_authorization_status_counts"] == {
        "candidate_set_incomplete_not_replay_authority": 2,
    }
    assert summary["candidate_set_authorization_blocked_count"] == 2
    assert summary["recovery_authorization_status_counts"] == {
        "recovery_projection_not_replay_authority": 3,
        "strict_recovery_blocked": 2,
    }
    assert summary["recovery_authorization_blocked_count"] == 2
    assert "replay_authorization" in summary["does_not_claim"]
    assert "source_chain_completeness" in summary["does_not_claim"]
    assert "regex_recognition_gap_closure" in summary["does_not_claim"]
    assert "source_unit_unresolved_closure" in summary["does_not_claim"]
    assert "potential_operation_unresolved_closure" in summary["does_not_claim"]
    assert "temporal_resolution_closure" in summary["does_not_claim"]
    assert "source_pathology_authorization_closure" in summary["does_not_claim"]
    assert "failed_operation_authorization_closure" in summary["does_not_claim"]
    assert "candidate_set_authorization_closure" in summary["does_not_claim"]
    assert "recovery_authorization_closure" in summary["does_not_claim"]


@pytest.mark.parametrize(
    ("failed_gates", "diagnostic"),
    (
        ("failed_ops_present", "failed_gates.*list/tuple"),
        ([1], r"failed_gates\[0\].*string"),
        ([""], r"failed_gates\[0\].*non-empty"),
        ({"failed_ops_present"}, "failed_gates.*list/tuple"),
    ),
)
def test_proof_gate_summary_rejects_untyped_failed_gate_inputs(
    failed_gates: Any,
    diagnostic: str,
) -> None:
    with pytest.raises((TypeError, ValueError), match=diagnostic):
        proof_gate_summary_from_surfaces(
            schema="lawvm.test.proof_gate_summary.v1",
            scope="unit-test",
            closed=False,
            failed_gates=failed_gates,
        )


def test_proof_gate_summary_requires_replay_authorization_disclaimer() -> None:
    with pytest.raises(ValueError, match="replay_authorization"):
        ProofGateSummary(
            schema="lawvm.test.proof_gate_summary.v1",
            scope="unit-test",
            closed=True,
            open_gate_signal_count=0,
            ownership_failed_gate_count=0,
            does_not_claim=("proof_closure",),
        )


def test_proof_gate_summary_accepts_single_mapping_inputs() -> None:
    summary = cast(dict[str, Any], proof_gate_summary_from_surfaces(
        schema="lawvm.test.proof_gate_summary.v1",
        scope="unit-test",
        closed=False,
        failed_gates=(),
        manual_or_other_frontier_work_items={
            "owner_phase": "source",
            "frontier_status": "manual_claim_needed",
            "required_claim_kind": "fi.v1.SOURCE_UNIT_ENUMERATION_CERTIFICATE",
        },
        candidate_set_coverages={
            "candidate_set_kind": "fi_strict_report_source_unit_enumeration",
            "completeness_status": "partial",
        },
        manual_claim_kind_prefixes=("fi.v1.",),
    ).to_dict())

    assert summary["manual_claim_frontier_count"] == 1
    assert summary["incomplete_candidate_set_count"] == 1
    assert summary["open_gate_signal_count"] == 2


def test_proof_gate_summary_rejects_unowned_projection_rows() -> None:
    with pytest.raises(
        TypeError,
        match=r"manual_or_other_frontier_work_items\[1\].*mapping",
    ):
        proof_gate_summary_from_surfaces(
            schema="lawvm.test.proof_gate_summary.v1",
            scope="unit-test",
            closed=False,
            failed_gates=(),
            manual_or_other_frontier_work_items=cast(
                Any,
                [{"required_claim_kind": "manual"}, object()],
            ),
        )

    with pytest.raises(
        TypeError,
        match="candidate_set_coverages.*list/tuple",
    ):
        proof_gate_summary_from_surfaces(
            schema="lawvm.test.proof_gate_summary.v1",
            scope="unit-test",
            closed=False,
            failed_gates=(),
            candidate_set_coverages=cast(Any, object()),
        )


def test_proof_gate_summary_counts_frontier_claim_closure_phase_gates() -> None:
    summary = cast(dict[str, Any], proof_gate_summary_from_surfaces(
        schema="lawvm.test.proof_gate_summary.v1",
        scope="unit-test",
        closed=False,
        failed_gates=(),
        frontier_claim_closure_rows=[
            {
                "closure_status": "evidence_policy_satisfied_phase_gate_required",
                "phase_gate_required": True,
                "phase_gate_authorized": False,
                "effect_execution_authorization": False,
            },
            {
                "closure_status": "phase_replay_gate_authorized",
                "phase_gate_required": False,
                "phase_gate_authorized": True,
                "effect_execution_authorization": True,
            },
        ],
    ).to_dict())

    assert summary["open_gate_signal_count"] == 1
    assert summary["frontier_claim_closure_status_counts"] == {
        "evidence_policy_satisfied_phase_gate_required": 1,
        "phase_replay_gate_authorized": 1,
    }
    assert summary["frontier_claim_closure_phase_gate_required_count"] == 1
    assert summary["frontier_claim_closure_phase_gate_authorized_count"] == 1
    assert summary["frontier_claim_closure_effect_execution_authorization_count"] == 1
    assert "frontier_claim_closure" in summary["does_not_claim"]
    assert "replay_authorization" in summary["does_not_claim"]


def test_proof_gate_summary_rejects_boolean_count_values() -> None:
    with pytest.raises(ValueError, match="count values"):
        proof_gate_summary_from_surfaces(
            schema="lawvm.test.proof_gate_summary.v1",
            scope="unit-test",
            closed=False,
            failed_gates=(),
            unowned_counts={"invalid_bool_count": True},
        )

    with pytest.raises(ValueError, match="count values"):
        ProofGateSummary(
            schema="lawvm.test.proof_gate_summary.v1",
            scope="unit-test",
            closed=False,
            open_gate_signal_count=0,
            ownership_failed_gate_count=0,
            unowned_counts={"invalid_bool_count": False},
        )

    with pytest.raises(ValueError, match="regex_recognition_unclassified_gap_count"):
        proof_gate_summary_from_surfaces(
            schema="lawvm.test.proof_gate_summary.v1",
            scope="unit-test",
            closed=False,
            failed_gates=(),
            evidence_summary={"regex_recognition_unclassified_gap_count": True},
        )

    with pytest.raises(ValueError, match="source_unit_coverage_status_counts"):
        proof_gate_summary_from_surfaces(
            schema="lawvm.test.proof_gate_summary.v1",
            scope="unit-test",
            closed=False,
            failed_gates=(),
            evidence_summary={"source_unit_coverage_status_counts": "bad"},
        )

    with pytest.raises(ValueError, match="source_completeness"):
        proof_gate_summary_from_surfaces(
            schema="lawvm.test.proof_gate_summary.v1",
            scope="unit-test",
            closed=False,
            failed_gates=(),
            evidence_summary={"source_completeness": {"missing_sources": -1}},
        )

    with pytest.raises(ValueError, match="temporal_resolution_status_counts"):
        proof_gate_summary_from_surfaces(
            schema="lawvm.test.proof_gate_summary.v1",
            scope="unit-test",
            closed=False,
            failed_gates=(),
            evidence_summary={"temporal_resolution_status_counts": "bad"},
        )

    with pytest.raises(ValueError, match="recovery_execution_authorization_status_counts"):
        proof_gate_summary_from_surfaces(
            schema="lawvm.test.proof_gate_summary.v1",
            scope="unit-test",
            closed=False,
            failed_gates=(),
            evidence_summary={"recovery_execution_authorization_status_counts": "bad"},
        )

    with pytest.raises(ValueError, match="recovery_execution_authorization_strict_blocked_count"):
        proof_gate_summary_from_surfaces(
            schema="lawvm.test.proof_gate_summary.v1",
            scope="unit-test",
            closed=False,
            failed_gates=(),
            evidence_summary={
                "recovery_execution_authorization_strict_blocked_count": True
            },
        )

    with pytest.raises(ValueError, match="source_pathology_execution_authorization_status_counts"):
        proof_gate_summary_from_surfaces(
            schema="lawvm.test.proof_gate_summary.v1",
            scope="unit-test",
            closed=False,
            failed_gates=(),
            evidence_summary={
                "source_pathology_execution_authorization_status_counts": "bad"
            },
        )

    with pytest.raises(ValueError, match="source_pathology_execution_authorization_strict_blocked_count"):
        proof_gate_summary_from_surfaces(
            schema="lawvm.test.proof_gate_summary.v1",
            scope="unit-test",
            closed=False,
            failed_gates=(),
            evidence_summary={
                "source_pathology_execution_authorization_strict_blocked_count": True
            },
        )

    with pytest.raises(ValueError, match="failed_operation_execution_authorization_status_counts"):
        proof_gate_summary_from_surfaces(
            schema="lawvm.test.proof_gate_summary.v1",
            scope="unit-test",
            closed=False,
            failed_gates=(),
            evidence_summary={
                "failed_operation_execution_authorization_status_counts": "bad"
            },
        )

    with pytest.raises(ValueError, match="failed_operation_execution_authorization_strict_blocked_count"):
        proof_gate_summary_from_surfaces(
            schema="lawvm.test.proof_gate_summary.v1",
            scope="unit-test",
            closed=False,
            failed_gates=(),
            evidence_summary={
                "failed_operation_execution_authorization_strict_blocked_count": True
            },
        )

    with pytest.raises(ValueError, match="strict_report_candidate_set_execution_authorization_status_counts"):
        proof_gate_summary_from_surfaces(
            schema="lawvm.test.proof_gate_summary.v1",
            scope="unit-test",
            closed=False,
            failed_gates=(),
            evidence_summary={
                "strict_report_candidate_set_execution_authorization_status_counts": "bad"
            },
        )

    with pytest.raises(ValueError, match="strict_report_candidate_set_execution_authorization_strict_blocked_count"):
        proof_gate_summary_from_surfaces(
            schema="lawvm.test.proof_gate_summary.v1",
            scope="unit-test",
            closed=False,
            failed_gates=(),
            evidence_summary={
                "strict_report_candidate_set_execution_authorization_strict_blocked_count": True
            },
        )
