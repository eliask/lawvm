"""Adversarial tests for the Core v2 sparse projection commitments.

These tests keep the FI producer and its finalization domain fixed.  They
perturb only retained commitment inputs, then send the forged neutral account
through the maintained Core member/process checkers. A changed commitment is evidence of
the changed input; it is not treated as a permit to accept that input.
"""
from tests.test_parent_process_terminal_edits import (
    replace_parent_process_terminal,
)


from dataclasses import replace

import pytest

from lawvm.core import timeline_results as core, tree_ops
from lawvm.core.promotion_chain_carriers.state_snapshot import ImmutableIRStateSnapshot
from lawvm.finland import checked_transition_history_ingress_check as ingress
from lawvm.finland import sparse_emission_projection as projection
from tests.test_fi_sparse_emission_projection import (
    projected_receiver,
    replace_process,
)
from tests.test_fi_unassigned_sparse_emission import _original_copy_findings


@pytest.fixture(scope="module")
def compiler_host():
    from tests.test_fi_checked_transition_history_ingress_check import (
        _build_parent_positive_two_wave_witness,
    )

    return _build_parent_positive_two_wave_witness()


@pytest.fixture(scope="module")
def sparse_receiver(compiler_host):
    return projected_receiver(compiler_host)


def _neutral_sparse_parts(receiver):
    copied = ingress.adapt_finland_parent_receiving_to_core_input(receiver)
    terminal = copied.receiving_input.source_terminals[0]
    execution = terminal.execution_evidence
    assert execution is not None
    account = execution.projected_sparse_process_account
    assert account is not None
    relation = execution.member_emission_relations[0]
    assert type(relation) is core.TimelineParentProjectedSparseMemberEmissionRelation
    assert len(account.pairs) == 1
    assert len(account.target_regions) == 1
    return copied, terminal, execution, account, relation


def _refusals(account, execution, terminal, *, path="commitment"):
    refusals = []
    core._check_projected_sparse_process_account(
        account,
        execution,
        terminal,
        path=path,
        refuse=lambda code, detail_path, detail: refusals.append(
            (code, detail_path, detail)
        ),
    )
    return refusals


def _replace_pair_in_account_and_execution(
    account,
    execution,
    relation,
    forged_pair,
):
    original_pair = account.pairs[0]
    assert relation.operation_pair is original_pair
    forged_relation = replace(relation, operation_pair=forged_pair)
    forged_regions = tuple(
        replace(region, operation_pair=forged_pair)
        if region.operation_pair is original_pair
        else region
        for region in account.target_regions
    )
    assert len(forged_regions) == len(account.target_regions)
    forged_account = replace(
        account,
        pairs=(forged_pair,),
        target_regions=forged_regions,
    )
    forged_execution = replace(
        execution,
        member_emission_relations=(forged_relation,),
        projected_sparse_process_account=forged_account,
    )
    return forged_account, forged_execution


def _terminal_with_execution(terminal, execution):
    return replace_parent_process_terminal(terminal, execution_evidence=execution)


def _core_v2_execution_commitment_root(execution):
    """Hash the exact Core v2 execution commitment projection.

    The fixture is a checked-wave parent terminal.  Its ordinary receiving
    terminal root intentionally refuses checked-wave custody, so the
    commitment under test is the Core v2 execution-evidence projection that
    owns the sparse account, not an ordinary terminal root fabricated around
    the checked result.
    """

    return core.timeline_identity_hash(core._commit_execution_evidence(execution))


def test_core_v2_projected_sparse_commitment_and_checker_accept_baseline(
    sparse_receiver,
):
    _copied, terminal, execution, account, _relation = _neutral_sparse_parts(
        sparse_receiver
    )

    wire = core._commit_execution_evidence(execution)
    root = _core_v2_execution_commitment_root(execution)
    refusals = []
    core.check_timeline_parent_member_emission_relations(
        execution,
        path="commitment.baseline",
        terminal=terminal,
        refuse=lambda code, path, detail: refusals.append((code, path, detail)),
    )

    assert wire["projected_sparse_process_account"] is not None
    assert account.target_regions
    assert root.startswith("sha256:")
    assert refusals == []


@pytest.mark.parametrize("mutation", ("endpoints", "removals", "children"))
def test_rehashed_false_delta_changes_v2_root_but_core_still_refuses(
    sparse_receiver,
    mutation,
):
    _copied, terminal, execution, account, relation = _neutral_sparse_parts(
        sparse_receiver
    )
    pair = account.pairs[0]
    delta = pair.payload_delta
    assert delta is not None
    if mutation == "endpoints":
        forged_delta = replace(
            delta,
            after_node=replace(delta.after_node, text=delta.after_node.text + " forged"),
        )
    elif mutation == "removals":
        assert delta.removed_attributes
        forged_delta = replace(delta, removed_attributes=())
    else:
        assert delta.child_deltas
        forged_delta = replace(delta, child_deltas=())
    forged_pair = replace(pair, payload_delta=forged_delta)
    forged_account, forged_execution = _replace_pair_in_account_and_execution(
        account,
        execution,
        relation,
        forged_pair,
    )
    forged_terminal = _terminal_with_execution(terminal, forged_execution)

    baseline_wire = core._commit_execution_evidence(execution)
    forged_wire = core._commit_execution_evidence(forged_execution)
    baseline_root = _core_v2_execution_commitment_root(execution)
    forged_root = _core_v2_execution_commitment_root(forged_execution)
    refusals = _refusals(
        forged_account,
        forged_execution,
        forged_terminal,
        path=f"commitment.false_delta.{mutation}",
    )

    assert forged_wire != baseline_wire
    assert forged_root != baseline_root
    assert refusals
    assert any("projection" in path for _code, path, _detail in refusals)


@pytest.mark.parametrize("mutation", ("operation", "provenance"))
def test_operation_pair_and_provenance_are_committed_and_independently_checked(
    sparse_receiver,
    mutation,
):
    _copied, terminal, execution, account, relation = _neutral_sparse_parts(
        sparse_receiver
    )
    pair = account.pairs[0]
    if mutation == "operation":
        assert pair.final_operation.payload is not None
        forged_final = replace(
            pair.final_operation,
            sequence=pair.final_operation.sequence + 100,
        )
        forged_pair = replace(pair, final_operation=forged_final)
    else:
        forged_pair = replace(pair, provenance_before=("forged.provenance",))
    forged_account, forged_execution = _replace_pair_in_account_and_execution(
        account,
        execution,
        relation,
        forged_pair,
    )
    forged_terminal = _terminal_with_execution(terminal, forged_execution)

    assert core._commit_execution_evidence(forged_execution) != core._commit_execution_evidence(
        execution
    )
    assert _core_v2_execution_commitment_root(forged_execution) != _core_v2_execution_commitment_root(
        execution
    )
    assert _refusals(
        forged_account,
        forged_execution,
        forged_terminal,
        path=f"commitment.pair.{mutation}",
    )


@pytest.mark.parametrize("mutation", ("path", "returned_node"))
def test_target_region_fields_are_committed_and_rechecked(
    sparse_receiver,
    mutation,
):
    _copied, terminal, execution, account, _relation = _neutral_sparse_parts(
        sparse_receiver
    )
    region = account.target_regions[0]
    if mutation == "path":
        last_kind, _last_label = region.storage_path[-1]
        forged_region = replace(
            region,
            storage_path=(*region.storage_path[:-1], (last_kind, "999")),
        )
    else:
        assert region.returned_node is not None
        forged_region = replace(
            region,
            returned_node=replace(region.returned_node, text=region.returned_node.text + " forged"),
        )
    forged_account = replace(account, target_regions=(forged_region,))
    forged_execution = replace(
        execution,
        projected_sparse_process_account=forged_account,
    )
    forged_terminal = _terminal_with_execution(terminal, forged_execution)

    assert core._commit_execution_evidence(forged_execution) != core._commit_execution_evidence(
        execution
    )
    assert _core_v2_execution_commitment_root(forged_execution) != _core_v2_execution_commitment_root(
        execution
    )
    assert _refusals(
        forged_account,
        forged_execution,
        forged_terminal,
        path=f"commitment.region.{mutation}",
    )


@pytest.mark.parametrize("mutation", ("revision", "state"))
def test_process_snapshot_fields_are_committed_and_rechecked(
    sparse_receiver,
    mutation,
):
    _copied, terminal, execution, account, _relation = _neutral_sparse_parts(
        sparse_receiver
    )
    if mutation == "revision":
        forged_account = replace(
            account,
            attempted_revision=account.attempted_revision + 1,
        )
    else:
        attempted = account.attempted_state.to_ir_node()
        forged_root = replace(attempted, text=attempted.text + " forged")
        forged_account = replace(
            account,
            attempted_state=ImmutableIRStateSnapshot(
                exclusively_owned_root=forged_root
            ),
        )
    forged_execution = replace(
        execution,
        projected_sparse_process_account=forged_account,
    )
    forged_terminal = _terminal_with_execution(terminal, forged_execution)

    assert core._commit_execution_evidence(forged_execution) != core._commit_execution_evidence(
        execution
    )
    assert _core_v2_execution_commitment_root(forged_execution) != _core_v2_execution_commitment_root(
        execution
    )
    assert _refusals(
        forged_account,
        forged_execution,
        forged_terminal,
        path=f"commitment.snapshot.{mutation}",
    )


def test_coherent_unapproved_fi_deletion_rehashed_commitment_still_fails_fi_and_core(
    compiler_host,
):
    receiver = projected_receiver(compiler_host)
    baseline = ingress.adapt_finland_parent_receiving_to_core_input(receiver)
    baseline_terminal = baseline.receiving_input.source_terminals[0]
    baseline_execution = baseline_terminal.execution_evidence
    assert baseline_execution is not None
    baseline_root = _core_v2_execution_commitment_root(baseline_execution)

    process = receiver.candidate.source_terminals[0].process_evidence
    assert process is not None
    account = process.emission_projection_account
    assert account is not None
    pair = account.pairs[0]
    assert pair.emitted_operation.payload is not None
    attrs = dict(pair.emitted_operation.payload.attrs)
    assert "source_note" in attrs
    del attrs["source_note"]
    payload = replace(pair.emitted_operation.payload, attrs=attrs)
    final = replace(pair.emitted_operation, payload=payload)
    assert pair.candidate_operation.payload is not None
    forged_pair = replace(
        pair,
        emitted_operation=final,
        payload_delta=projection.capture_node_delta(pair.candidate_operation.payload, payload),
    )
    wrapper = replace(account.regions[0].capture, sanitizer_pair=forged_pair)
    region = replace(account.regions[0], capture=wrapper)
    returned = ImmutableIRStateSnapshot(
        exclusively_owned_root=tree_ops.replace_at_required(
            account.returned_state.to_ir_node(),
            region.storage_root_prefix + wrapper.original_capture.projection.target_path,
            payload,
        )
    )
    forged_account = replace(
        account,
        pairs=(forged_pair,),
        regions=(region,),
        returned_state=returned,
    )
    forged_process = replace(
        process,
        returned_state=returned,
        emission_projection_account=forged_account,
        emitted_operations=(final,),
        member_emission_captures=(wrapper,),
        unjoined_emission_population=replace(
            process.unjoined_emission_population,
            emitted_operations=(final,),
        ),
    )
    forged_receiver = replace_process(receiver, forged_process)
    fi_residuals = projection.check_finland_emission_projection(forged_process)
    assert any(row.reason.value == "projection_delta_mismatch" for row in fi_residuals)

    copied = ingress.adapt_finland_parent_receiving_to_core_input(forged_receiver)
    terminal = copied.receiving_input.source_terminals[0]
    execution = terminal.execution_evidence
    assert execution is not None
    findings = _original_copy_findings(forged_receiver, copied)
    assert any("projection_delta_mismatch" in finding.detail for finding in findings)
    assert _core_v2_execution_commitment_root(execution) != baseline_root
    core_refusals = []
    core.check_timeline_parent_member_emission_relations(
        execution,
        path="commitment.unapproved_fi_deletion",
        terminal=terminal,
        refuse=lambda code, path, detail: core_refusals.append((code, path, detail)),
    )
    assert core_refusals
