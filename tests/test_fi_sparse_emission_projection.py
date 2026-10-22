"""Synthetic process custody tests using the real sparse preparation owners."""

from dataclasses import replace

import pytest

from lawvm.core import timeline_results as core
from lawvm.core.promotion_chain_carriers.state_snapshot import ImmutableIRStateSnapshot
from lawvm.finland import checked_transition_history_ingress_check as ingress
from lawvm.finland import sparse_emission_projection as projection
from lawvm.finland.replay_history_emission import FiUnjoinedEmissionPopulationResidual
from lawvm.finland.source_normalize import strip_fi_projection_markers
from tests.test_fi_unassigned_sparse_emission import (
    _witness,
    _sparse_receiving_result,
    _original_copy_findings,
)


@pytest.fixture(scope="module")
def compiler_host():
    from tests.test_fi_checked_transition_history_ingress_check import _build_parent_positive_two_wave_witness

    return _build_parent_positive_two_wave_witness()


def identity_sanitizer_projected_receiver(host, *, structured=True, sibling_stop=12):
    """Process with a real sanitize_with_custody call whose pair is identity."""
    witness = _witness(structured=structured, sibling_stop=sibling_stop, expression_markers=False)
    receiver = _sparse_receiving_result(host, witness.capture)
    terminal = receiver.candidate.source_terminals[0]
    process = terminal.process_evidence
    assert process is not None
    pairs: list[projection.FiEmissionSanitizerPair] = []
    emitted = projection.sanitize_with_custody(witness.capture.emitted_operation, pairs)
    pair_tuple = tuple(pairs)
    assert emitted is witness.capture.emitted_operation
    assert pair_tuple[0].candidate_operation is pair_tuple[0].emitted_operation
    assert pair_tuple[0].payload_delta is None
    captures = projection.projected_captures((witness.capture,), pair_tuple)
    unjoined = FiUnjoinedEmissionPopulationResidual(
        applied_members=process.applied_members,
        emitted_operations=(emitted,),
    )
    account = projection.FiProcessEmissionProjectionAccount(
        pairs=pair_tuple,
        regions=projection.projection_regions(captures),
        before_apply_state=process.before_apply_state,
        before_apply_revision=process.before_apply_revision,
        attempted_state=process.attempted_state,
        attempted_revision=process.attempted_revision,
        returned_state=process.attempted_state,
        returned_revision=process.attempted_revision,
    )
    process = replace(
        process,
        returned_state=process.attempted_state,
        returned_revision=process.attempted_revision,
        emitted_operations=(emitted,),
        member_emission_captures=captures,
        emission_projection_account=account,
        unjoined_emission_population=unjoined,
    )
    terminal = replace(terminal, process_evidence=process)
    receiver = replace(
        receiver,
        candidate=replace(receiver.candidate, source_terminals=(terminal, *receiver.candidate.source_terminals[1:])),
    )
    return receiver


def projected_receiver(host, *, structured=True, sibling_stop=12):
    witness = _witness(structured=structured, sibling_stop=sibling_stop, expression_markers=True)
    receiver = _sparse_receiving_result(host, witness.capture)
    terminal = receiver.candidate.source_terminals[0]
    process = terminal.process_evidence
    assert process is not None
    pairs = []
    emitted = projection.sanitize_with_custody(witness.capture.emitted_operation, pairs)
    captures = projection.projected_captures((witness.capture,), tuple(pairs))
    returned = ImmutableIRStateSnapshot(exclusively_owned_root=strip_fi_projection_markers(process.attempted_state.to_ir_node()).node)
    account = projection.FiProcessEmissionProjectionAccount(
        pairs=tuple(pairs), regions=projection.projection_regions(captures),
        before_apply_state=process.before_apply_state,
        before_apply_revision=process.before_apply_revision,
        attempted_state=process.attempted_state,
        attempted_revision=process.attempted_revision,
        returned_state=returned,
        returned_revision=process.returned_revision,
    )
    process = replace(
        process, returned_state=returned,
        emitted_operations=(emitted,), member_emission_captures=captures,
        emission_projection_account=account,
        unjoined_emission_population=FiUnjoinedEmissionPopulationResidual(
            applied_members=process.applied_members, emitted_operations=(emitted,),
        ),
    )
    terminal = replace(terminal, process_evidence=process)
    receiver = replace(receiver, candidate=replace(receiver.candidate, source_terminals=(terminal, *receiver.candidate.source_terminals[1:])))
    return receiver


def replace_process(receiver, process):
    terminal = replace(receiver.candidate.source_terminals[0], process_evidence=process)
    return replace(receiver, candidate=replace(receiver.candidate, source_terminals=(terminal, *receiver.candidate.source_terminals[1:])))


@pytest.mark.parametrize("structured", [False, True])
def test_sparse_projected_full_source_proof_and_independent_copy(compiler_host, structured):
    receiver = projected_receiver(compiler_host, structured=structured)
    process = receiver.candidate.source_terminals[0].process_evidence
    assert process is not None
    assert projection.check_finland_emission_projection(process) == ()
    copied = ingress.adapt_finland_parent_receiving_to_core_input(receiver)
    assert _original_copy_findings(receiver, copied) == ()
    execution = copied.receiving_input.source_terminals[0].execution_evidence
    assert execution is not None
    relation = execution.member_emission_relations[0]
    assert type(relation) is core.TimelineParentProjectedSparseMemberEmissionRelation
    assert relation.original_candidate is not relation.final_operation
    failures = []
    core.check_timeline_parent_member_emission_relations(execution, path="synthetic", refuse=lambda code, path, detail: failures.append((code, path, detail)))
    assert not failures
    assert type(relation.payload_correspondence) is core.UnassignedSparseSiblingPreserveCorrespondence
    assert len(relation.payload_correspondence.rows) == 10


@pytest.mark.parametrize("attack, expected", [
    ("omit", "projection_pair_missing"),
    ("duplicate", "unsupported_population_transformation"),
    ("foreign_pair", "projection_endpoint_mismatch"),
    ("false_delta", "projection_delta_mismatch"),
    ("foreign_state", "projection_endpoint_mismatch"),
    ("outside_marker", "projection_state_region_mismatch"),
])
def test_false_original_accounts_reach_fi_checker(compiler_host, attack, expected):
    receiver = projected_receiver(compiler_host)
    process = receiver.candidate.source_terminals[0].process_evidence
    assert process is not None
    account = process.emission_projection_account
    assert account is not None
    pair = account.pairs[0]
    if attack == "omit":
        account = replace(account, pairs=())
    elif attack == "duplicate":
        account = replace(account, pairs=(pair, pair))
    elif attack == "foreign_pair":
        account = replace(account, pairs=(replace(pair),))
    elif attack == "false_delta":
        assert pair.payload_delta is not None
        forged_pair = replace(pair, payload_delta=replace(pair.payload_delta, removed_attributes=()))
        wrapper = replace(account.regions[0].capture, sanitizer_pair=forged_pair)
        account = replace(account, pairs=(forged_pair,), regions=(replace(account.regions[0], capture=wrapper),))
        process = replace(process, member_emission_captures=(wrapper,))
    elif attack == "foreign_state":
        account = replace(account, attempted_state=ImmutableIRStateSnapshot(exclusively_owned_root=account.attempted_state.to_ir_node()))
    elif attack == "outside_marker":
        attempted = replace(account.attempted_state.to_ir_node(), attrs={"lawvm_expression_payload_projection": "fi.expression_payload.operation_structure_projection.v1"})
        snapshot = ImmutableIRStateSnapshot(exclusively_owned_root=attempted)
        account = replace(account, attempted_state=snapshot)
        process = replace(process, attempted_state=snapshot)
    process = replace(process, emission_projection_account=account)
    assert any(row.reason.value == expected for row in projection.check_finland_emission_projection(process))
    receiver = replace_process(receiver, process)
    copied = ingress.adapt_finland_parent_receiving_to_core_input(receiver)
    execution = copied.receiving_input.source_terminals[0].execution_evidence
    assert execution is not None
    neutral_account = execution.projected_sparse_process_account
    assert neutral_account is not None
    assert len(neutral_account.target_regions) == len(account.regions)
    findings = _original_copy_findings(receiver, copied)
    assert any(expected in finding.detail and "projection." in finding.path for finding in findings), findings


def test_sparse_strict_obligation_is_registered_and_section_attributed():
    from lawvm.core.compile_result import StrictProfile, strict_fail_reasons_from_finding_ledger, _finding_matches_section
    operation = _witness().capture.emitted_operation
    residual = projection.FiSparseProjectionResidual(projection.FiSparseProjectionReason.PAIR_MISSING, "projection.pairs.missing", "actual pair absent", operation)
    finding = residual.finding("2013/910")
    assert _finding_matches_section(finding, "6", set())
    assert finding.blocking
    assert "FI_SPARSE_EMISSION_CUSTODY_UNRESOLVED" in strict_fail_reasons_from_finding_ledger(StrictProfile(name="test"), compiled_ops=(), canonical_ops=(), failures=(), findings=(finding,))


def test_missing_producer_capture_retains_owned_strict_residual(compiler_host):
    receiver = projected_receiver(compiler_host)
    process = receiver.candidate.source_terminals[0].process_evidence
    assert process is not None
    missing = replace(process, member_emission_captures=())
    residuals = projection.check_finland_emission_projection(missing)
    capture_residuals = tuple(row for row in residuals if row.path == "projection.capture")
    assert len(capture_residuals) == 1
    assert capture_residuals[0].reason is core.TimelineParentUnresolvedMemberEmissionReason.ABSENT_ORIGINALS
    assert capture_residuals[0].finding("2013/910").blocking
    assert missing.unjoined_emission_population is process.unjoined_emission_population


def test_zero_producer_captures_with_identity_sanitizer_still_refuses(compiler_host):
    receiver = identity_sanitizer_projected_receiver(compiler_host)
    process = receiver.candidate.source_terminals[0].process_evidence
    assert process is not None
    account = process.emission_projection_account
    assert account is not None and account.pairs
    pair = account.pairs[0]
    assert pair.candidate_operation is pair.emitted_operation
    assert pair.payload_delta is None
    assert projection.check_finland_emission_projection(process) == ()
    assert _original_copy_findings(
        receiver, ingress.adapt_finland_parent_receiving_to_core_input(receiver)
    ) == ()
    stripped = replace(process, member_emission_captures=())
    capture_residuals = tuple(
        row for row in projection.check_finland_emission_projection(stripped)
        if row.path == "projection.capture"
    )
    assert len(capture_residuals) == 1
    assert capture_residuals[0].reason is core.TimelineParentUnresolvedMemberEmissionReason.ABSENT_ORIGINALS
    assert stripped.unjoined_emission_population is process.unjoined_emission_population
    receiver = replace_process(receiver, stripped)
    copied = ingress.adapt_finland_parent_receiving_to_core_input(receiver)
    findings = _original_copy_findings(receiver, copied)
    assert any(
        finding.path == "neutral_original_copy.source_terminals.projection.capture"
        and capture_residuals[0].reason.value in finding.detail
        for finding in findings
    ), findings


def test_two_producer_captures_with_identity_sanitizer_still_refuses(compiler_host):
    receiver = identity_sanitizer_projected_receiver(compiler_host)
    process = receiver.candidate.source_terminals[0].process_evidence
    assert process is not None
    account = process.emission_projection_account
    assert account is not None and account.pairs
    pair = account.pairs[0]
    assert pair.candidate_operation is pair.emitted_operation
    assert pair.payload_delta is None
    assert projection.check_finland_emission_projection(process) == ()
    assert _original_copy_findings(
        receiver, ingress.adapt_finland_parent_receiving_to_core_input(receiver)
    ) == ()
    first, = process.member_emission_captures
    duplicate = replace(first)
    forged = replace(process, member_emission_captures=(first, duplicate))
    capture_residuals = tuple(
        row for row in projection.check_finland_emission_projection(forged)
        if row.path == "projection.capture"
    )
    assert len(capture_residuals) == 1
    assert capture_residuals[0].reason is core.TimelineParentUnresolvedMemberEmissionReason.AMBIGUOUS_OCCURRENCE_JOIN
    assert forged.unjoined_emission_population is process.unjoined_emission_population
    receiver = replace_process(receiver, forged)
    copied = ingress.adapt_finland_parent_receiving_to_core_input(receiver)
    findings = _original_copy_findings(receiver, copied)
    assert any(
        finding.path == "neutral_original_copy.source_terminals.projection.capture"
        and capture_residuals[0].reason.value in finding.detail
        for finding in findings
    ), findings


def test_projected_capture_cannot_drop_original_source_transport(compiler_host):
    from copy import copy

    receiver = projected_receiver(compiler_host)
    process = receiver.candidate.source_terminals[0].process_evidence
    assert process is not None
    member = process.applied_members[0]
    assert member.source_rop is not None
    source = copy(member.source_rop)
    normalized = copy(member.rop)
    source.source_lo_transport = None
    normalized.source_lo_transport = None
    forged_member = replace(member, source_rop=source, rop=normalized)
    capture = process.member_emission_captures[0]
    assert type(capture) is projection.FiProjectedSparseMemberEmissionCapture
    forged_capture = replace(capture, original_capture=replace(capture.original_capture, applied_member=forged_member))
    account = process.emission_projection_account
    assert account is not None
    forged_account = replace(account, regions=(replace(account.regions[0], capture=forged_capture),))
    forged = replace(process, applied_members=(forged_member,), member_emission_captures=(forged_capture,), emission_projection_account=forged_account,
        unjoined_emission_population=replace(process.unjoined_emission_population, applied_members=(forged_member,)))
    assert any(
        row.path == "projection.policy.source_lo_transport"
        and row.reason is projection.FiSparseProjectionReason.POLICY_UNSUPPORTED
        for row in projection.check_finland_emission_projection(forged)
    )


@pytest.mark.parametrize("removed", ["source_note", "lawvm_source_positional_label", "lawvm_expression_payload_source_positional_witness"])
def test_coherent_unapproved_attribute_deletion_is_refused_by_fi(compiler_host, removed):
    from lawvm.core import tree_ops

    receiver = projected_receiver(compiler_host)
    process = receiver.candidate.source_terminals[0].process_evidence
    assert process is not None
    account = process.emission_projection_account
    assert account is not None
    pair = account.pairs[0]
    assert pair.emitted_operation.payload is not None
    attrs = dict(pair.emitted_operation.payload.attrs)
    assert removed in attrs
    del attrs[removed]
    payload = replace(pair.emitted_operation.payload, attrs=attrs)
    final = replace(pair.emitted_operation, payload=payload)
    assert pair.candidate_operation.payload is not None
    forged_pair = replace(pair, emitted_operation=final, payload_delta=projection.capture_node_delta(pair.candidate_operation.payload, payload))
    wrapper = replace(account.regions[0].capture, sanitizer_pair=forged_pair)
    region = replace(account.regions[0], capture=wrapper)
    returned = ImmutableIRStateSnapshot(exclusively_owned_root=tree_ops.replace_at_required(
        account.returned_state.to_ir_node(),
        region.storage_root_prefix + wrapper.original_capture.projection.target_path,
        payload,
    ))
    forged_account = replace(account, pairs=(forged_pair,), regions=(region,), returned_state=returned)
    process = replace(process, returned_state=returned, emission_projection_account=forged_account,
        emitted_operations=(final,), member_emission_captures=(wrapper,),
        unjoined_emission_population=replace(process.unjoined_emission_population, emitted_operations=(final,)))
    receiver = replace_process(receiver, process)
    copied = ingress.adapt_finland_parent_receiving_to_core_input(receiver)
    findings = _original_copy_findings(receiver, copied)
    assert any("projection_delta_mismatch" in finding.detail for finding in findings), findings
    assert all("neutral_original_copy." in finding.path for finding in findings)


def test_identity_sanitizer_call_retains_actual_occurrence_and_no_marker_leaks(compiler_host):
    direct = _witness().capture.emitted_operation
    pairs = []
    assert projection.sanitize_with_custody(direct, pairs) is direct
    assert pairs[0].candidate_operation is pairs[0].emitted_operation
    assert pairs[0].payload_delta is None
    receiver = projected_receiver(compiler_host)
    process = receiver.candidate.source_terminals[0].process_evidence
    assert process is not None
    pending = [process.returned_state.to_ir_node()]
    while pending:
        node = pending.pop()
        assert "lawvm_expression_payload_projection" not in node.attrs
        pending.extend(node.children)
    final = process.emitted_operations[0]
    assert final.payload is not None
    assert final.payload.attrs["source_note"] == "retain"
    assert final.payload.attrs["lawvm_source_positional_label"] == "1"
    assert final.payload.attrs["lawvm_expression_payload_source_positional_witness"] is True


@pytest.mark.parametrize("attack", [
    "foreign_process", "missing_process", "foreign_assignment",
    "missing_assignment", "preparation_transplant", "equal_tree_transplant",
])
def test_source_transport_occurrence_refused_through_original_copy(compiler_host, attack):
    from lawvm.finland.sparse_source_lo_transport import recheck_sparse_source_lo_transport
    from lawvm.finland.subsection_context_account import SubsectionReplaceContextResidualCode

    receiver = projected_receiver(compiler_host)
    process = receiver.candidate.source_terminals[0].process_evidence
    member = process.applied_members[0]
    transport = member.source_rop.source_lo_transport
    original = transport.preparation
    sealed = member.subsection_replace_context_account.preparation
    assert original == sealed
    assert original.slot_assignment_occurrence is not sealed.slot_assignment_occurrence
    assert recheck_sparse_source_lo_transport(transport, member=member).accounted
    assert _original_copy_findings(receiver, ingress.adapt_finland_parent_receiving_to_core_input(receiver)) == ()
    if attack == "foreign_process":
        forged_preparation = replace(original, process_call_token=object())
    elif attack == "missing_process":
        forged_preparation = replace(original, process_call_token=None)
    elif attack == "foreign_assignment":
        forged_preparation = replace(original, slot_assignment_occurrence=object())
    elif attack == "missing_assignment":
        forged_preparation = replace(original, slot_assignment_occurrence=None)
    elif attack == "equal_tree_transplant":
        forged_preparation = replace(original, compile_tree=replace(original.compile_tree))
    else:
        foreign = projected_receiver(compiler_host)
        forged_preparation = foreign.candidate.source_terminals[0].process_evidence.applied_members[0].source_rop.source_lo_transport.preparation
    forged = replace(transport, preparation=forged_preparation)
    member.source_rop.source_lo_transport = forged
    member.rop.source_lo_transport = forged
    rechecked = recheck_sparse_source_lo_transport(forged, member=member)
    assert not rechecked.accounted
    assert any(r.code is SubsectionReplaceContextResidualCode.PREPARATION_OCCURRENCE_MISMATCH for r in rechecked.canonical_residuals)
    assert member.subsection_replace_context_account.preparation is sealed
    assert transport.preparation is original
    assert any(r.path == "projection.policy.source_lo_transport" for r in projection.check_finland_emission_projection(process))
    copied = ingress.adapt_finland_parent_receiving_to_core_input(receiver)
    findings = _original_copy_findings(receiver, copied)
    assert any("source_lo_transport" in f.path for f in findings), findings


def test_late_state_failure_survives_process_section_and_stored_verdict(compiler_host):
    from lawvm.core.compile_result import (
        StrictProfile, compute_section_strict_verdicts, compute_verdict_from_registry,
        strict_fail_reasons_from_finding_ledger, strict_fail_reasons_from_findings_and_verdict,
    )
    from lawvm.finland.migration_ledger import MigrationLedger
    from lawvm.finland.process_pipeline import _finish_process_amendment
    from lawvm.finland.process_result_builder import ProcessSignalBuffers, ProcessCompatSinks, ProcessResultBuilder
    from lawvm.finland.statute import ReplayState

    receiver = projected_receiver(compiler_host)
    process = receiver.candidate.source_terminals[0].process_evidence
    assert projection.emission_projection_findings(process, "2013/910") == ()
    account = process.emission_projection_account
    fresh = ImmutableIRStateSnapshot(exclusively_owned_root=process.before_apply_state.to_ir_node())
    bad = replace(process, emission_projection_account=replace(account, before_apply_state=fresh))
    residuals = projection.check_finland_emission_projection(bad)
    assert len(residuals) == 1
    residual = residuals[0]
    assert residual.path == "projection.state_regions.endpoints"
    assert residual.operation is None
    assert any(op is process.applied_members[0].source_rop.op.lo for op in residual.affected_operations)
    assert any(op is process.emitted_operations[0] for op in residual.affected_operations)
    assert bad.unjoined_emission_population is process.unjoined_emission_population
    findings = projection.emission_projection_findings(bad, "2013/910")
    assert findings
    assert all(f.source_statute == "2013/910" and f.detail["target_section"] == "6" and f.detail["source_snippet"] and not f.detail["source_evidence_absent"] for f in findings)
    buffers = ProcessSignalBuffers.empty()
    buffers.process_findings.extend(findings)
    builder = ProcessResultBuilder(
        amendment_id="2013/910", buffers=buffers, migration_ledger=MigrationLedger(),
        migration_ledger_initial_len=0, composition_process_evidence=bad,
        sinks=ProcessCompatSinks(None, None, None, None, None, None, None, None),
    )
    result = _finish_process_amendment(
        ReplayState(ir=bad.returned_state.to_ir_node()), result_builder=builder,
        process_findings=buffers.process_findings, parent_id="1998/1", amendment_id="2013/910",
    )
    ledger = list(result.findings())
    profile = StrictProfile(name="sparse-custody")
    code = "FI_SPARSE_EMISSION_CUSTODY_UNRESOLVED"
    reasons = strict_fail_reasons_from_finding_ledger(profile, compiled_ops=(), canonical_ops=(), failures=(), findings=ledger)
    assert code in reasons
    section_verdicts = compute_section_strict_verdicts(
        profile, compiled_ops=[], canonical_ops=[], failed_ops=[], findings=ledger,
        section_blame={"6": "2013/910", "7": "2013/910"},
    )
    assert code in section_verdicts["6"].barrier_codes
    assert section_verdicts["7"].is_strict_clean
    for label in ("6", "7"):
        stored = compute_verdict_from_registry(profile, list(section_verdicts[label].barrier_codes))
        assert (code in strict_fail_reasons_from_findings_and_verdict((), verdict=stored)) == (label == "6")
    global_stored = compute_verdict_from_registry(profile, reasons)
    assert code in strict_fail_reasons_from_findings_and_verdict((), verdict=global_stored)
    bad_receiver = replace_process(receiver, bad)
    copied = ingress.adapt_finland_parent_receiving_to_core_input(bad_receiver)
    assert any("projection_endpoint_mismatch" in f.detail for f in _original_copy_findings(bad_receiver, copied))


def test_process_residual_retains_unjoined_subjects_and_actual_source(compiler_host):
    from copy import copy
    from lawvm.core.compile_result import StrictProfile, compute_section_strict_verdicts

    process = projected_receiver(compiler_host).candidate.source_terminals[0].process_evidence
    # A retained source operation without a joined capture is still a subject
    # of process-wide custody. Its different source must survive projection.
    rop = copy(process.applied_members[0].source_rop)
    rop.op = copy(rop.op)
    lo = rop.op.lo
    rop.op.lo = replace(
        lo, op_id="unjoined-source", target=replace(lo.target, path=(("section", "8"),)),
        source=replace(lo.source, statute_id="2013/1193", raw_text="retained source witness"),
    )
    account = process.emission_projection_account
    bad = replace(
        process, resolved_operations=(*process.resolved_operations, rop),
        emission_projection_account=replace(account, before_apply_state=ImmutableIRStateSnapshot(exclusively_owned_root=process.before_apply_state.to_ir_node())),
    )
    residuals = projection.check_finland_emission_projection(bad)
    endpoint = next(r for r in residuals if r.path == "projection.state_regions.endpoints")
    assert any(op is rop.op.lo for op in endpoint.affected_operations)
    assert bad.unjoined_emission_population is process.unjoined_emission_population
    findings = projection.emission_projection_findings(bad, "2013/910")
    row = next(f for f in findings if f.detail["op_id"] == "unjoined-source")
    assert row.source_statute == "2013/1193"
    assert row.detail["target_section"] == "8"
    assert row.detail["source_snippet"] == "retained source witness"
    verdicts = compute_section_strict_verdicts(
        StrictProfile(name="sparse-subjects"), compiled_ops=[], canonical_ops=[], failed_ops=[],
        findings=list(findings), section_blame={"6": "2013/910", "8": "2013/1193", "9": "2013/910"},
    )
    assert not verdicts["6"].is_strict_clean
    assert not verdicts["8"].is_strict_clean
    assert verdicts["9"].is_strict_clean
    wrong_source = compute_section_strict_verdicts(
        StrictProfile(name="sparse-subjects"), compiled_ops=[], canonical_ops=[], failed_ops=[],
        findings=list(findings), section_blame={"8": "2013/910"},
    )
    assert wrong_source["8"].is_strict_clean


def test_unscoped_custody_residual_does_not_guess_section():
    from lawvm.core.compile_result import _finding_matches_section

    residual = projection.FiSparseProjectionResidual(
        projection.FiSparseProjectionReason.PAIR_MISSING, "projection.pairs.missing", "no retained subjects",
    )
    finding, = residual.findings("2013/910")
    assert finding.blocking
    assert finding.detail["source_evidence_absent"]
    assert finding.detail["target_section"] == ""
    assert not _finding_matches_section(finding, "6", set())
