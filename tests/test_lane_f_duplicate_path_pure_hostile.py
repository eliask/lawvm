"""Lane F — F4 pure synthetic falsifier: duplicate target_path, zero captures, C1×2.

EMISSION: BANK / SERVING: NO / CLAIM: OBSERVATION

Exercises ``check_finland_emission_projection`` with **two** sparse applied members
sharing the same ``exact_target_state.path``, **zero**
``FiAppliedMemberEmissionCapture`` rows, and no projection account. Expected:
cluster C1 (``absent_originals`` on ``projection.capture`` once per member) without
C2/C3 — duplicate-path join stress from parent mechanism bank F4.
"""

from copy import copy
from dataclasses import replace

import pytest

from lawvm.core import timeline_results as core
from lawvm.finland import checked_transition_history_ingress_check as ingress
from lawvm.finland import replay_history_emission as emission
from lawvm.finland import sparse_emission_projection as projection
from lawvm.finland.apply_loop_state import admit_final_timeline_candidates
from tests.test_fi_unassigned_sparse_emission import (
    _original_copy_findings,
    _sparse_receiving_result,
    _witness,
)
from tests.test_lane_f_absent_originals_pure_hostile import _f1_zero_capture_process
from tests.test_lane_f_endpoint_mismatch_pure_hostile import _f2_foreign_pair_process
from tests.test_lane_f_state_region_pure_hostile import _f3_outside_region_returned_skew


@pytest.fixture(scope="module")
def sparse_compiler_host():
    from tests.test_fi_checked_transition_history_ingress_check import (
        _build_parent_positive_two_wave_witness,
    )

    return _build_parent_positive_two_wave_witness()


def _f4_duplicate_path_zero_capture_process(sparse_compiler_host):
    """Two sparse members, same target_path, zero captures, no projection account."""
    witness = _witness(structured=False, expression_markers=False)
    receiver = _sparse_receiving_result(sparse_compiler_host, witness.capture)
    process = receiver.candidate.source_terminals[0].process_evidence
    assert process is not None
    member = process.applied_members[0]
    primary = process.emitted_operations[0]
    rop2 = copy(member.source_rop)
    rop2.op = copy(rop2.op)
    lo = rop2.op.lo
    assert lo is not None
    rop2.op.lo = replace(lo, op_id="lane_f_f4_duplicate_path_sibling")
    sibling_op = rop2.op.lo
    sibling_member = replace(member, rop=rop2, source_rop=rop2, apply_sequence=1)
    full_members = (member, sibling_member)
    full_emissions = (primary, sibling_op)
    assert member.exact_target_state is not None
    assert sibling_member.exact_target_state is not None
    assert member.exact_target_state.path == sibling_member.exact_target_state.path
    admission = admit_final_timeline_candidates(full_emissions, amendment_id="2013/910")
    hostile = replace(
        process,
        resolved_operations=(*process.resolved_operations, rop2),
        applied_members=full_members,
        coalescence=replace(
            process.coalescence,
            input_items=full_emissions,
            candidates=full_emissions,
        ),
        candidate_admission=admission,
        emitted_operations=full_emissions,
        member_emission_captures=(),
        emission_projection_account=None,
        unjoined_emission_population=emission.FiUnjoinedEmissionPopulationResidual(
            applied_members=full_members,
            emitted_operations=full_emissions,
        ),
    )
    assert hostile.emission_projection_account is None
    return receiver, hostile


def _f4_capture_residuals(process) -> tuple[projection.FiSparseProjectionResidual, ...]:
    return tuple(row for row in projection.check_finland_emission_projection(process) if row.path == "projection.capture")


def test_f4_duplicate_path_absent_originals_is_capture_only_twice(sparse_compiler_host):
    _receiver, hostile = _f4_duplicate_path_zero_capture_process(sparse_compiler_host)
    assert len(hostile.applied_members) == 2
    assert hostile.member_emission_captures == ()
    capture_rows = _f4_capture_residuals(hostile)
    assert len(capture_rows) == 2
    assert all(
        row.reason is core.TimelineParentUnresolvedMemberEmissionReason.ABSENT_ORIGINALS
        for row in capture_rows
    )
    assert all(
        "exactly one original producer capture" in row.detail for row in capture_rows
    )
    non_capture = tuple(
        row for row in projection.check_finland_emission_projection(hostile) if row.path != "projection.capture"
    )
    assert non_capture == ()


def test_f4_duplicate_path_neutral_original_copy_is_capture_prefix_only_twice(sparse_compiler_host):
    receiver, hostile = _f4_duplicate_path_zero_capture_process(sparse_compiler_host)
    terminal = replace(receiver.candidate.source_terminals[0], process_evidence=hostile)
    receiver_hostile = replace(
        receiver,
        candidate=replace(
            receiver.candidate,
            source_terminals=(terminal, *receiver.candidate.source_terminals[1:]),
        ),
    )
    findings = _original_copy_findings(
        receiver_hostile,
        ingress.adapt_finland_parent_receiving_to_core_input(receiver_hostile),
    )
    capture_findings = tuple(
        finding
        for finding in findings
        if finding.path == "neutral_original_copy.source_terminals.projection.capture"
    )
    assert len(capture_findings) == 2
    assert all(
        core.TimelineParentUnresolvedMemberEmissionReason.ABSENT_ORIGINALS.value
        in finding.detail
        for finding in capture_findings
    )
    assert not any(
        "projection_endpoint_mismatch" in finding.detail
        or "projection_state_region_mismatch" in finding.detail
        for finding in findings
    )


def test_f4_duplicate_path_negative_control_f1_f2_f3_do_not_match_f4_discriminator(
    sparse_compiler_host,
):
    """F4-only: two same-path members, zero captures, exactly two capture residuals."""
    _, f4_hostile = _f4_duplicate_path_zero_capture_process(sparse_compiler_host)
    f4_capture_count = len(_f4_capture_residuals(f4_hostile))
    assert f4_capture_count == 2

    _, f1_hostile = _f1_zero_capture_process(sparse_compiler_host)
    assert len(f1_hostile.applied_members) == 1
    assert len(_f4_capture_residuals(f1_hostile)) == 1

    _, f2_hostile = _f2_foreign_pair_process(sparse_compiler_host)
    assert f2_hostile.member_emission_captures
    assert _f4_capture_residuals(f2_hostile) == ()

    _, f3_hostile = _f3_outside_region_returned_skew(sparse_compiler_host)
    assert f3_hostile.member_emission_captures
    assert _f4_capture_residuals(f3_hostile) == ()

    def matches_f4_only(hostile) -> bool:
        if len(hostile.applied_members) != 2:
            return False
        paths = tuple(
            member.exact_target_state.path
            for member in hostile.applied_members
            if member.exact_target_state is not None
        )
        if len(paths) != 2 or paths[0] != paths[1]:
            return False
        if hostile.member_emission_captures:
            return False
        return len(_f4_capture_residuals(hostile)) == 2

    assert matches_f4_only(f4_hostile)
    assert not matches_f4_only(f1_hostile)
    assert not matches_f4_only(f2_hostile)
    assert not matches_f4_only(f3_hostile)
