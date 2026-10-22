"""Lane F — F2 pure synthetic falsifier: pair join broken, capture present, C2-only.

EMISSION: BANK / SERVING: NO / CLAIM: OBSERVATION

Exercises ``check_finland_emission_projection`` with one non-identity sanitizer pair,
exactly one ``FiProjectedSparseMemberEmissionCapture``, and a **foreign** pair object
in ``emission_projection_account.pairs`` (incumbent capture still references the
original pair identity). Expected: cluster C2
(``projection_endpoint_mismatch`` on ``projection.pairs.endpoints``) without C1
``absent_originals`` or C3 state-region residuals — minimized shape from parent
mechanism bank F2.
"""

from dataclasses import replace

import pytest

from lawvm.finland import checked_transition_history_ingress_check as ingress
from lawvm.finland import sparse_emission_projection as projection
from tests.test_fi_sparse_emission_projection import projected_receiver, replace_process
from tests.test_fi_unassigned_sparse_emission import _original_copy_findings


@pytest.fixture(scope="module")
def sparse_compiler_host():
    from tests.test_fi_checked_transition_history_ingress_check import (
        _build_parent_positive_two_wave_witness,
    )

    return _build_parent_positive_two_wave_witness()


def _f2_foreign_pair_process(sparse_compiler_host):
    """Non-identity pair, one projected capture, account pairs tuple uses foreign identity."""
    receiver = projected_receiver(sparse_compiler_host)
    process = receiver.candidate.source_terminals[0].process_evidence
    assert process is not None
    assert projection.check_finland_emission_projection(process) == ()
    account = process.emission_projection_account
    assert account is not None
    pair = account.pairs[0]
    assert pair.candidate_operation is not pair.emitted_operation
    assert len(process.member_emission_captures) == 1
    hostile = replace(
        process,
        emission_projection_account=replace(account, pairs=(replace(pair),)),
    )
    return receiver, hostile


def test_f2_endpoint_mismatch_is_pair_join_only_residual(sparse_compiler_host):
    _receiver, hostile = _f2_foreign_pair_process(sparse_compiler_host)
    residuals = projection.check_finland_emission_projection(hostile)
    endpoint_rows = tuple(row for row in residuals if row.path == "projection.pairs.endpoints")
    assert endpoint_rows
    assert all(
        row.reason is projection.FiSparseProjectionReason.ENDPOINT_MISMATCH
        for row in endpoint_rows
    )
    assert not any(row.path == "projection.capture" for row in residuals)
    assert not any("state_regions" in row.path for row in residuals)


def test_f2_endpoint_mismatch_neutral_original_copy_is_pairs_prefix_only(sparse_compiler_host):
    receiver, hostile = _f2_foreign_pair_process(sparse_compiler_host)
    receiver_hostile = replace_process(receiver, hostile)
    findings = _original_copy_findings(
        receiver_hostile,
        ingress.adapt_finland_parent_receiving_to_core_input(receiver_hostile),
    )
    endpoint_findings = tuple(
        finding
        for finding in findings
        if finding.path == "neutral_original_copy.source_terminals.projection.pairs.endpoints"
    )
    assert endpoint_findings
    assert all("projection_endpoint_mismatch" in finding.detail for finding in endpoint_findings)
    assert not any(
        "absent_originals" in finding.detail
        or "projection_state_region_mismatch" in finding.detail
        for finding in findings
    )
