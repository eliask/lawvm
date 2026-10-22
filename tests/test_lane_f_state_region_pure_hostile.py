"""Lane F — F3 pure synthetic falsifier: outside-region returned skew, C3-only.

EMISSION: BANK / SERVING: NO / CLAIM: OBSERVATION

Exercises ``check_finland_emission_projection`` with one non-identity sanitizer pair,
exactly one projected capture, intact pair join, and **returned** IR skew on a leaf
outside all declared projection region paths (process and account share the same
``returned_state`` snapshot). Expected: cluster C3
(``projection_state_region_mismatch`` on ``projection.state_regions.untargeted_delta``)
without C1 ``absent_originals`` or C2 ``projection.pairs.endpoints`` — minimized shape
from parent mechanism bank F3.
"""

from dataclasses import replace

import pytest

from lawvm.core import tree_ops
from lawvm.core.promotion_chain_carriers.state_snapshot import ImmutableIRStateSnapshot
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


def _region_storage_paths(account: projection.FiProcessEmissionProjectionAccount) -> frozenset[
    tuple[tuple[str, str], ...]
]:
    return frozenset(
        region.storage_root_prefix + region.capture.original_capture.projection.target_path
        for region in account.regions
    )


def _path_outside_regions(
    path: tuple[tuple[str, str], ...],
    region_paths: frozenset[tuple[tuple[str, str], ...]],
) -> bool:
    return not any(
        path[: len(region_path)] == region_path or region_path[: len(path)] == path
        for region_path in region_paths
    )


def _outside_region_leaf_path(
    root: object,
    region_paths: frozenset[tuple[tuple[str, str], ...]],
) -> tuple[tuple[str, str], ...]:
    corrupt_path: tuple[tuple[str, str], ...] | None = None
    stack: list[tuple[object, tuple[tuple[str, str], ...]]] = [(root, ())]
    while stack and corrupt_path is None:
        node, path = stack.pop()
        children = getattr(node, "children", ())
        if path and _path_outside_regions(path, region_paths) and not children:
            corrupt_path = path
            break
        for child in children:
            kind_value = getattr(child.kind, "value", child.kind)
            if type(kind_value) is not str:
                continue
            label = child.label if type(child.label) is str else ""
            stack.append((child, (*path, (kind_value, label))))
    assert corrupt_path is not None, "returned tree lacks an outside-region leaf"
    return corrupt_path


def _f3_outside_region_returned_skew(sparse_compiler_host):
    """Non-identity pair, one projected capture, returned tree skew outside region paths."""
    receiver = projected_receiver(sparse_compiler_host)
    process = receiver.candidate.source_terminals[0].process_evidence
    assert process is not None
    assert projection.check_finland_emission_projection(process) == ()
    account = process.emission_projection_account
    assert account is not None
    region_paths = _region_storage_paths(account)
    returned_ir = process.returned_state.to_ir_node()
    corrupt_path = _outside_region_leaf_path(returned_ir, region_paths)
    corrupt_node = tree_ops.resolve_required(returned_ir, corrupt_path)
    hostile_returned_ir = tree_ops.replace_at_required(
        returned_ir,
        corrupt_path,
        replace(corrupt_node, text=f"{corrupt_node.text or ''} lane_f_f3_hostile"),
    )
    hostile_returned = ImmutableIRStateSnapshot(exclusively_owned_root=hostile_returned_ir)
    hostile_account = replace(account, returned_state=hostile_returned)
    hostile = replace(
        process,
        returned_state=hostile_returned,
        emission_projection_account=hostile_account,
    )
    assert hostile.returned_state is hostile_account.returned_state
    return receiver, hostile


def test_f3_state_region_mismatch_is_untargeted_delta_only_residual(sparse_compiler_host):
    _receiver, hostile = _f3_outside_region_returned_skew(sparse_compiler_host)
    residuals = projection.check_finland_emission_projection(hostile)
    untargeted_rows = tuple(
        row for row in residuals if row.path == "projection.state_regions.untargeted_delta"
    )
    assert untargeted_rows
    assert all(
        row.reason is projection.FiSparseProjectionReason.STATE_REGION_MISMATCH
        for row in untargeted_rows
    )
    assert all(
        "target-region replacement does not reproduce the entire returned tree" in row.detail
        for row in untargeted_rows
    )
    assert not any(row.path == "projection.capture" for row in residuals)
    assert not any(row.path == "projection.pairs.endpoints" for row in residuals)
    assert not any(row.path == "projection.state_regions.endpoints" for row in residuals)


def test_f3_state_region_mismatch_neutral_original_copy_is_untargeted_delta_prefix_only(
    sparse_compiler_host,
):
    receiver, hostile = _f3_outside_region_returned_skew(sparse_compiler_host)
    receiver_hostile = replace_process(receiver, hostile)
    findings = _original_copy_findings(
        receiver_hostile,
        ingress.adapt_finland_parent_receiving_to_core_input(receiver_hostile),
    )
    untargeted_findings = tuple(
        finding
        for finding in findings
        if finding.path
        == "neutral_original_copy.source_terminals.projection.state_regions.untargeted_delta"
    )
    assert untargeted_findings
    assert all(
        "projection_state_region_mismatch" in finding.detail
        and "target-region replacement does not reproduce the entire returned tree"
        in finding.detail
        for finding in untargeted_findings
    )
    assert not any(
        "absent_originals" in finding.detail or "projection_endpoint_mismatch" in finding.detail
        for finding in findings
    )
