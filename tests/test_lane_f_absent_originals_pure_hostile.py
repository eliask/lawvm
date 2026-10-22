"""Lane F — F1 pure synthetic falsifier: zero producer capture, C1-only.

EMISSION: BANK / SERVING: NO / CLAIM: OBSERVATION

Exercises ``check_finland_emission_projection`` with one sparse subsection-replace
applied member (sanitizer-admissible identity lane, no projection account) and
**zero** ``FiAppliedMemberEmissionCapture`` rows. Expected: cluster C1
(``absent_originals`` on ``projection.capture``) without C2/C3 pair or state-region
residuals — the minimized shape from parent mechanism bank F1.
"""

from dataclasses import replace

import pytest

from lawvm.core import timeline_results as core
from lawvm.finland import checked_transition_history_ingress_check as ingress
from lawvm.finland import sparse_emission_projection as projection
from tests.test_fi_unassigned_sparse_emission import (
    _original_copy_findings,
    _sparse_receiving_result,
    _witness,
)


@pytest.fixture(scope="module")
def sparse_compiler_host():
    from tests.test_fi_checked_transition_history_ingress_check import (
        _build_parent_positive_two_wave_witness,
    )

    return _build_parent_positive_two_wave_witness()


def _f1_zero_capture_process(sparse_compiler_host):
    """Single sparse member, identity-admissible populations, zero captures."""
    witness = _witness(structured=False, expression_markers=False)
    receiver = _sparse_receiving_result(sparse_compiler_host, witness.capture)
    terminal = receiver.candidate.source_terminals[0]
    process = terminal.process_evidence
    assert process is not None
    member = witness.capture.applied_member
    completeness = member.rop.payload_completeness
    assert completeness is not None
    assert "unassigned_sparse_payload_slots" in completeness.reasons
    hostile = replace(
        process,
        member_emission_captures=(),
        emission_projection_account=None,
    )
    assert hostile.emission_projection_account is None
    return receiver, hostile


def test_f1_absent_originals_is_capture_only_residual(sparse_compiler_host):
    _receiver, hostile = _f1_zero_capture_process(sparse_compiler_host)
    residuals = projection.check_finland_emission_projection(hostile)
    capture_rows = tuple(row for row in residuals if row.path == "projection.capture")
    assert len(capture_rows) == 1
    row = capture_rows[0]
    assert row.reason is core.TimelineParentUnresolvedMemberEmissionReason.ABSENT_ORIGINALS
    assert "exactly one original producer capture" in row.detail
    non_capture = tuple(row for row in residuals if row.path != "projection.capture")
    assert non_capture == ()


def test_f1_absent_originals_neutral_original_copy_is_capture_prefix_only(sparse_compiler_host):
    receiver, hostile = _f1_zero_capture_process(sparse_compiler_host)
    terminal = replace(receiver.candidate.source_terminals[0], process_evidence=hostile)
    receiver_hostile = replace(
        receiver,
        candidate=replace(
            receiver.candidate,
            source_terminals=(terminal, *receiver.candidate.source_terminals[1:]),
        ),
    )
    copied = ingress.adapt_finland_parent_receiving_to_core_input(receiver_hostile)
    findings = _original_copy_findings(receiver_hostile, copied)
    capture_findings = tuple(
        finding
        for finding in findings
        if finding.path == "neutral_original_copy.source_terminals.projection.capture"
    )
    assert len(capture_findings) == 1
    assert (
        core.TimelineParentUnresolvedMemberEmissionReason.ABSENT_ORIGINALS.value
        in capture_findings[0].detail
    )
    assert not any(
        "projection_endpoint_mismatch" in finding.detail
        or "projection_state_region_mismatch" in finding.detail
        for finding in findings
    )
