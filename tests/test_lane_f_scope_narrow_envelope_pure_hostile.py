"""Lane F — F5 pure synthetic falsifier: SCOPE_NARROW multi-terminal envelope (C5).

EMISSION: BANK / SERVING: NO / CLAIM: OBSERVATION

Exercises per-terminal ``check_finland_emission_projection`` and
``check_finland_parent_neutral_original_copy`` when **N−1** landed whole-section
terminals lack producer captures (cluster C1) and one sibling terminal carries a
projected sparse control with empty FI projection residuals. Expected: C1 stays
local to dirty terminals; the control terminal stays green; parent neutral copy
still refuses (sibling C1 retained) — minimized C5 envelope from parent bank F5.
"""

from dataclasses import replace

import pytest

from lawvm.core import timeline_results as core
from lawvm.finland import checked_transition_history_ingress_check as ingress
from lawvm.finland import sparse_emission_projection as projection
from tests.test_fi_sparse_emission_projection import projected_receiver
from tests.test_fi_unassigned_sparse_emission import _original_copy_findings
from tests.test_lane_f_absent_originals_pure_hostile import _f1_zero_capture_process


@pytest.fixture(scope="module")
def sparse_compiler_host():
    from tests.test_fi_checked_transition_history_ingress_check import (
        _build_parent_positive_two_wave_witness,
    )

    return _build_parent_positive_two_wave_witness()


def _f5_scope_narrow_envelope_receiver(sparse_compiler_host):
    """Two terminals: landed zero-capture (C1) + projected sparse control (green)."""
    dirty_receiver, dirty_process = _f1_zero_capture_process(sparse_compiler_host)
    clean_receiver = projected_receiver(sparse_compiler_host)
    clean_process = clean_receiver.candidate.source_terminals[0].process_evidence
    assert clean_process is not None
    dirty_terminal = replace(
        dirty_receiver.candidate.source_terminals[0],
        process_evidence=dirty_process,
    )
    control_terminal = replace(
        dirty_receiver.candidate.source_terminals[1],
        process_evidence=clean_process,
    )
    envelope_receiver = replace(
        dirty_receiver,
        candidate=replace(
            dirty_receiver.candidate,
            source_terminals=(dirty_terminal, control_terminal),
        ),
    )
    return envelope_receiver, dirty_process, clean_process


def test_f5_dirty_sibling_c1_control_terminal_projection_empty(sparse_compiler_host):
    _receiver, dirty_process, clean_process = _f5_scope_narrow_envelope_receiver(
        sparse_compiler_host
    )
    dirty_residuals = projection.check_finland_emission_projection(dirty_process)
    capture_rows = tuple(row for row in dirty_residuals if row.path == "projection.capture")
    assert len(capture_rows) == 1
    assert (
        capture_rows[0].reason
        is core.TimelineParentUnresolvedMemberEmissionReason.ABSENT_ORIGINALS
    )
    non_capture_dirty = tuple(row for row in dirty_residuals if row.path != "projection.capture")
    assert non_capture_dirty == ()

    assert projection.check_finland_emission_projection(clean_process) == ()


def test_f5_parent_neutral_copy_retains_sibling_c1_control_does_not_clear_parent(
    sparse_compiler_host,
):
    envelope_receiver, _dirty_process, clean_process = _f5_scope_narrow_envelope_receiver(
        sparse_compiler_host
    )
    assert projection.check_finland_emission_projection(clean_process) == ()

    adapted = ingress.adapt_finland_parent_receiving_to_core_input(envelope_receiver)
    findings = _original_copy_findings(envelope_receiver, adapted)
    assert findings, "parent rollup must retain sibling C1 refusal"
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

    clean_only_receiver = projected_receiver(sparse_compiler_host)
    clean_projection = ingress.adapt_finland_parent_receiving_to_core_input(
        clean_only_receiver
    )
    assert _original_copy_findings(clean_only_receiver, clean_projection) == ()
