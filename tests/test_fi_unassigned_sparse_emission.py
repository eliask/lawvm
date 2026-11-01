"""Sparse emission falsifiers through FI partition, Core receiving and commitments.

Fixtures exercise the production preparation/transition and receiving owners.
They make no parent replay qualification or serving claim.
"""
from tests.test_parent_process_terminal_edits import (
    make_parent_process_terminal,
    replace_parent_process_terminal,
)


import json
from copy import copy
from dataclasses import dataclass, replace
from pathlib import Path

import pytest

from lawvm.core import timeline_results as core, tree_ops
from lawvm.core.ir import IRNode, LegalAddress, LegalOperation, OperationSource
from lawvm.core.ir_helpers import structural_subtree_hash
from lawvm.core.observed_write_audit import build_observed_write_audit
from lawvm.core.write_receipt import receipt_address_string
from lawvm.core.semantic_types import IRNodeKind, StructuralAction
from lawvm.core.promotion_chain_carriers.state_snapshot import ImmutableIRStateSnapshot
from lawvm.finland import checked_transition_history_ingress_check as ingress
from lawvm.finland import replay_history_emission as emission
from lawvm.finland.apply_loop_state import (
    AppliedGroupMemberEvidence,
    AppliedPathState,
    admit_final_timeline_candidates,
)
from lawvm.finland.promotion_apply_occurrence import (
    FiMutationBoundaryAccount,
    FiMutationBoundaryDisposition,
)
from lawvm.finland.subsection_context_account import (
    SubsectionReplaceContextResidualCode,
    SubsectionReplacePreparationFrame,
    check_subsection_replace_member_occurrence,
    check_subsection_replace_context_preparation,
    check_subsection_replace_context_transition,
)
from lawvm.finland.source_model import (
    EXPRESSION_PAYLOAD_OPERATION_STRUCTURE_PROJECTION_ATTR,
    EXPRESSION_PAYLOAD_OPERATION_STRUCTURE_PROJECTION_RULE_ID,
)
from tests.test_fi_subsection_context_replace_proof import (
    _receipt,
    _capture_validation,
    _intro_paragraphs,
    _make_preparation,
    _omission,
    _section,
    _subsection,
    _subsection_replace_rop,
    _wrap_chapter_section,
)


@dataclass(frozen=True, slots=True)
class SparseWitness:
    capture: emission.FiAppliedMemberEmissionCapture
    execution: core.TimelineParentProcessExecutionEvidence


def _mark_expression_projection(node: IRNode) -> IRNode:
    """Attach the registered source marker before preparation owns the IR."""

    children = tuple(_mark_expression_projection(child) for child in node.children)
    attrs = dict(node.attrs)
    attrs[EXPRESSION_PAYLOAD_OPERATION_STRUCTURE_PROJECTION_ATTR] = (
        EXPRESSION_PAYLOAD_OPERATION_STRUCTURE_PROJECTION_RULE_ID
    )
    return replace(node, attrs=attrs, children=children)


def _witness(
    *,
    structured: bool = False,
    sibling_stop: int | None = None,
    expression_markers: bool = False,
) -> SparseWitness:
    # Different source topology: nested numbered paragraphs versus plain text;
    # different carried population and storage frame as well.
    assigned = (
        _intro_paragraphs("new intro", [("1", "first"), ("2", "second")]) if structured else _subsection("1", "new")
    )
    if expression_markers:
        # Mark the source-owned payload before preparation, assignment, and
        # authority capture.  The fixture must not retrofit markers onto a
        # prepared frame or landed state.
        assigned = _mark_expression_projection(assigned)
        assigned = replace(
            assigned,
            attrs={
                **dict(assigned.attrs),
                "lawvm_source_positional_label": "1",
                "lawvm_expression_payload_source_positional_witness": True,
                "source_note": "retain",
            },
        )
    siblings = tuple(_subsection(str(n), "equal-looking carried text") for n in range(2, sibling_stop or (5 if structured else 4)))
    live = _section("6", replace(_subsection("1", "old"), text="old target"), *siblings, heading="Heading")
    before = _wrap_chapter_section("17", live)
    # Real same-label occurrences outside the bound section are present; an
    # exact-binding hostile must not succeed by finding these alternatives.
    neighbor = _section(
        "7",
        _subsection("1", "neighbor"),
        IRNode(kind=IRNodeKind.SUBSECTION, label="2", children=(_subsection("1", "nested"),)),
    )
    chapter = before.children[0]
    before = replace(before, children=(replace(chapter, children=(*chapter.children, neighbor)),))
    prefix = ()
    if structured:
        before = IRNode(kind=IRNodeKind.BODY, children=(before,))
        prefix = (("hcontainer", ""),)
    target = (("chapter", "17"), ("section", "6"), ("subsection", "1"))
    tokens = tuple(f"{n}:{n}" for n in range(2, len(siblings) + 2))
    token = object()
    source = OperationSource(
        statute_id="2013/910",
        effective="2014-01-01",
        raw_text="korvataan 17 luvun 6 §:n 1 momentti seuraavasti",
    )
    prep = _make_preparation(
        compile_tree=before,
        live_section=live,
        source_body=_section("6", assigned, _omission()),
        expanded=_section("6", assigned, *siblings, heading="Heading"),
        assigned=assigned,
        leftovers=tokens,
        process_token=token,
        operation_source=source,
    )
    assert isinstance(prep, SubsectionReplacePreparationFrame), prep
    from lawvm.finland.payload_normalize import SubsectionSlotAssignmentResult
    assert isinstance(prep.slot_assignment_occurrence, SubsectionSlotAssignmentResult)
    rop = _subsection_replace_rop(
        assignment=prep.slot_assignment_occurrence,
        op_id=prep.op_id,
        chapter="17",
        section="6",
        subsection="1",
        payload=assigned,
        operation_source=source,
    )
    operation = LegalOperation(
        op_id=prep.op_id,
        sequence=0,
        action=StructuralAction.REPLACE,
        target=LegalAddress(path=target),
        payload=assigned,
        source=source,
    )
    from lawvm.core.canonical_intent import NodeTarget, Replace
    from lawvm.finland.ops import ScopeConfidence, ScopeResolutionSource, ScopeResolutionConfidence
    from lawvm.finland.scope import source_names_descendant_scope_below_section
    from tests.test_fi_checked_transition_history_ingress_check import _build_synthetic_member_emission_profile_rop

    profile = _build_synthetic_member_emission_profile_rop(unit="subsection")
    scope = ScopeConfidence(
        tag="chapter_scope_from_explicit_chunk",
        source=ScopeResolutionSource.EXPLICIT_CHUNK,
        confidence=ScopeResolutionConfidence.EXPLICIT,
        resolved_chapter="17",
    )
    operation = replace(operation, scope_confidence=scope)
    if expression_markers:
        from lawvm.core.parse_witness import ParseWitness

        operation = replace(
            operation,
            witness_rule_id=EXPRESSION_PAYLOAD_OPERATION_STRUCTURE_PROJECTION_RULE_ID,
            parse_witness=ParseWitness(
                rule_id=EXPRESSION_PAYLOAD_OPERATION_STRUCTURE_PROJECTION_RULE_ID
            ),
        )
    rop.op.lo = operation
    rop.scope_confidence = scope
    rop.scope_provenance_tags = ()
    rop._provenance = None
    assert isinstance(profile.intent, Replace)
    rop.intent = replace(profile.intent, target=NodeTarget(operation.target), payload=assigned)
    descendant = source_names_descendant_scope_below_section(source, operation.target)
    # Keep the parser-owned MATCHED host scope untouched; a subsection claim
    # joins this section-host witness to its exact target independently.
    rop._source_descendant_scope_result = descendant
    if expression_markers:
        # The projected lane must retain the real source-owned assignment
        # occurrence, not the helper's stable-id-only fixture map.  Rebuild
        # the canonical preparation around that map, then run the same
        # source-LO transport owner that lowering uses before capture.
        from lawvm.finland.elaborated_group import ElaboratedGroup
        from lawvm.finland.payload_normalize import (
            SparsePayloadSlotBinding,
            SubsectionSlotAssignmentResult,
            SubsectionSlotMap,
        )
        from lawvm.finland.sparse_source_lo_transport import (
            SparseSourceLOTransportStatus,
            transport_sparse_source_lo,
        )

        original_map = SubsectionSlotMap()
        original_map.assign(rop.op, assigned)
        original_assignment = SubsectionSlotAssignmentResult(
            subsec_map=original_map,
            sparse_slot_bindings=(
                SparsePayloadSlotBinding(
                    op_description=rop.op.description(),
                    op_type=str(rop.op.op_type),
                    target_paragraph=1,
                    target_item=None,
                    target_special=None,
                    payload_slot_index=1,
                    payload_slot_label="1",
                    binding_rule_id="fixture_exact_original_assignment",
                    op_id=rop.op.op_id,
                    target_subsection_label="1",
                ),
            ),
            used_subs=prep.slot_assignment.used_subs,
            unassigned_payload_slots=prep.slot_assignment.unassigned_payload_slots,
            binding_admissibility_by_op_id=((rop.op.op_id, "single"),),
        )
        checked_prep = check_subsection_replace_context_preparation(
            source_body_before_expansion=prep.source_body_before_expansion,
            live_section=prep.live_section,
            expanded_payload=prep.expanded_payload,
            slot_assignment=original_assignment,
            op_id=prep.op_id,
            target_canonical_path=prep.target_canonical_path,
            compile_tree=prep.compile_tree,
            preparation_revision=prep.preparation_revision,
            lookup_snapshot_rev=prep.lookup_snapshot_rev,
            source_work_id=prep.source_work_id,
            target_chapter=prep.target_chapter,
            target_section=prep.target_section,
            target_subsection=prep.target_subsection,
            payload_completeness=rop.payload_completeness,
            process_call_token=prep.process_call_token,
            captured_operation_source=source,
            group_op_count=1,
            action_is_replace=True,
        )
        assert isinstance(checked_prep, SubsectionReplacePreparationFrame), checked_prep
        prep = checked_prep
        rop.slot_assignment = original_assignment
        elaborated = ElaboratedGroup(
            muutos_ir=None,
            cross_ir=None,
            group_ops=(rop.op,),
            remapped_target_norm="6",
            slot_assignment=original_assignment,
            source_pathologies=(),
            payload_completeness=rop.payload_completeness,
            subsection_replace_preparation=prep,
        )
        transport = transport_sparse_source_lo(rop.op, elaborated)
        assert transport.transport_status is SparseSourceLOTransportStatus.ACCOUNTED
        assert transport.original_source_operation is rop.op.lo
        assert transport.assigned_payload is assigned
        rop.source_lo_transport = transport
    assert ingress.finland_parent_unassigned_sparse_subsection_member_emission_profile_supported(rop)
    validation = _capture_validation(
        before_tree=before,
        validation_revision=0,
        rop=rop,
        process_token=token,
    )
    after = tree_ops.replace_at(before, prefix + target, assigned)
    receipt = _receipt(op_id=prep.op_id, bound=target, before=before, after=after)
    receipt = replace(
        receipt,
        bound_target_path=target,
        landed_primary_path=target,
        replaced_paths=(target,),
        pre_hashes={
            receipt_address_string(target): structural_subtree_hash(tree_ops.resolve_required(before, prefix + target))
        },
        post_hashes={
            receipt_address_string(target): structural_subtree_hash(tree_ops.resolve_required(after, prefix + target))
        },
    )
    audit = build_observed_write_audit(before, after, receipt, strip_root_prefix=prefix)
    assert audit.audit_status == "clean"
    account = check_subsection_replace_context_transition(
        preparation=prep,
        validation=validation,
        source_rop=rop,
        prefix_members=(),
        after_tree=after,
        after_revision=1,
        write_receipt=receipt,
        write_audit=audit,
        boundary_clear=True,
    )
    assert account.accounted, account.residuals
    state = AppliedPathState(
        path=target,
        before_node=tree_ops.resolve_required(before, prefix + target),
        after_node=tree_ops.resolve_required(after, prefix + target),
    )
    # Core receives canonical receipt coordinates, as at the FI ingress waist.
    receipt = replace(receipt, bound_target_path=target, landed_primary_path=target)
    member = AppliedGroupMemberEvidence(
        rop=rop,
        source_rop=rop,
        disposition="APPLIED",
        write_receipt=receipt,
        write_audit=audit,
        boundary_account=FiMutationBoundaryAccount(disposition=FiMutationBoundaryDisposition.CLEAR),
        exact_target_state=state,
        path_states=(state,),
        full_tree_before=before,
        full_tree_after=after,
        process_before_revision=0,
        process_after_revision=1,
        subsection_replace_context_account=account,
        subsection_replace_process_call_token=token,
    )
    projection = emission._unassigned_sparse_preserve_projection_is_proved(
        rop,
        member,
        target_path=target,
        path_state=state,
    )
    from lawvm.finland.subsection_context_account import check_subsection_replace_member_occurrence
    assert projection is not None, check_subsection_replace_member_occurrence(member)
    capture = emission._member_emission_capture(
        member,
        operation,
        target_path=target,
        canonical_payload=assigned,
        path_state=state,
        carried_heading_projection=None,
        unassigned_sparse_projection=projection,
    )
    assert capture is not None
    correspondence = ingress._finland_parent_member_emission_correspondence_from_capture(capture)
    assert type(correspondence) is core.UnassignedSparseSiblingPreserveCorrespondence
    neutral_state = core.TimelineParentAppliedPathState(
        path=target,
        before_node=state.before_node,
        after_node=state.after_node,
    )
    neutral = core.TimelineParentAppliedMemberEvidence(
        source_operation=operation,
        normalized_operation=operation,
        disposition="APPLIED",
        write_receipt=receipt,
        write_audit=audit,
        boundary_disposition="clear",
        boundary_diagnostic_code="",
        out_of_scope_paths=(),
        path_states=(neutral_state,),
        exact_target_state=neutral_state,
        migration_events=(),
        apply_sequence=0,
        process_before_revision=0,
        process_after_revision=1,
        full_tree_before=ImmutableIRStateSnapshot(exclusively_owned_root=before),
        full_tree_after=ImmutableIRStateSnapshot(exclusively_owned_root=after),
    )
    relation = core.TimelineParentMemberEmissionRelation(
        member=neutral,
        emitted_operation=operation,
        payload_correspondence=correspondence,
        storage_root_prefix=prefix,
    )
    execution = core.TimelineParentProcessExecutionEvidence(
        resolved_source_operations=(operation,),
        applied_members=(neutral,),
        coalescence_input_operations=(operation,),
        coalesced_candidate_operations=(operation,),
        admission_input_operations=(operation,),
        admission_accepted_operations=(operation,),
        admission_rejections=(),
        emitted_operations=(operation,),
        member_emission_relations=(relation,),
    )
    return SparseWitness(capture, execution)


def _findings(execution):
    findings = []
    core.check_timeline_parent_member_emission_relations(
        execution,
        path="execution",
        refuse=lambda *finding: findings.append(finding),
    )
    return findings


def _with_relation(execution, relation):
    return replace(
        execution,
        applied_members=(relation.member,),
        coalescence_input_operations=(relation.emitted_operation,),
        emitted_operations=(relation.emitted_operation,),
        member_emission_relations=(relation,),
    )


@pytest.mark.parametrize("structured", [False, True])
def test_sparse_real_partition_to_core_control(structured):
    witness = _witness(structured=structured)
    assert isinstance(witness.capture.projection, emission.FiUnassignedSparsePreserveProjection)
    assert _findings(witness.execution) == []
    assert len(witness.capture.projection.rows) == (3 if structured else 2)


@pytest.mark.parametrize(
    "attack,diagnostic",
    [
        ("omit", "close the tree sibling population"),
        ("duplicate", "slot token repeats"),
        ("duplicate_path", "carried path repeats"),
        ("storage", "exact sibling storage binding"),
        ("section", "exact sibling storage binding"),
    ],
)
def test_sparse_core_rejects_false_row_population(attack, diagnostic):
    execution = _witness().execution
    relation = execution.member_emission_relations[0]
    proof = relation.payload_correspondence
    assert isinstance(proof, core.UnassignedSparseSiblingPreserveCorrespondence)
    first, second = proof.rows
    rows = {
        "omit": (first,),
        "duplicate": (first, first),
        "duplicate_path": (first, replace(first, slot_token=second.slot_token)),
        "storage": (replace(first, carried_storage_path=second.carried_storage_path), second),
        "section": (replace(first, enclosing_section_path=(("section", "99"),)), second),
    }[attack]
    bad_proof = replace(proof, rows=rows, leftover_tokens=tuple(row.slot_token for row in rows))
    bad = _with_relation(execution, replace(relation, payload_correspondence=bad_proof))
    findings = _findings(bad)
    assert any(
        code is core.TimelineParentCompositionRefusalCode.PROCESS_JOIN
        and path.endswith("payload_correspondence")
        and diagnostic in detail
        for code, path, detail in findings
    ), findings


@pytest.mark.parametrize("attack", ["text", "reorder", "remove", "add", "outside"])
def test_sparse_core_rejects_false_tree_transition_even_with_rehashed_rows(attack):
    execution = _witness().execution
    relation = execution.member_emission_relations[0]
    member = relation.member
    assert member.exact_target_state is not None
    assert member.full_tree_before is not None
    assert member.full_tree_after is not None
    after = member.full_tree_after.to_ir_node()
    path = member.exact_target_state.path[:-1]
    section = tree_ops.resolve_required(after, path)
    children = section.children
    if attack == "text":
        section = replace(section, children=(*children[:-1], replace(children[-1], text="forged")))
    elif attack == "reorder":
        section = replace(section, children=(*children[:-2], children[-1], children[-2]))
    elif attack == "remove":
        section = replace(section, children=children[:-1])
    elif attack == "add":
        section = replace(section, children=(*children, _subsection("4", "unexpected")))
    if attack == "outside":
        outside_path = (("chapter", "17"), ("section", "7"))
        outside = tree_ops.resolve_required(after, outside_path)
        after = tree_ops.replace_at(after, outside_path, replace(outside, text="forged outside subtree"))
    else:
        after = tree_ops.replace_at(after, path, section)
    proof = relation.payload_correspondence
    assert isinstance(proof, core.UnassignedSparseSiblingPreserveCorrespondence)
    # Rehash every surviving row against the forged after tree. This must fail
    # substantively, rather than merely because an old row digest was retained.
    rows = tuple(
        replace(
            row,
            after_node_hash=structural_subtree_hash(tree_ops.resolve(after, row.carried_storage_path))
            or row.after_node_hash,
        )
        for row in proof.rows
    )
    bad = _with_relation(
        execution,
        replace(
            relation,
            member=replace(member, full_tree_after=ImmutableIRStateSnapshot(exclusively_owned_root=after)),
            payload_correspondence=replace(proof, rows=rows),
        ),
    )
    findings = _findings(bad)
    suffix = "occupancy" if attack == "outside" else "payload_correspondence"
    assert any(path.endswith(suffix) for _, path, _ in findings), findings


@pytest.mark.parametrize(
    "attack,diagnostic",
    [
        ("neighbor", "unqualified body subsection target"),
        ("nested", "unqualified body subsection target"),
        ("endpoint", "normalized, landed, and emitted payloads equal"),
        ("prefix", "missing, ambiguous, aliased"),
    ],
)
def test_sparse_core_exact_binding_and_endpoints(attack, diagnostic):
    execution = _witness().execution
    relation = execution.member_emission_relations[0]
    member = relation.member
    assert member.exact_target_state is not None
    assert member.full_tree_before is not None
    assert member.full_tree_after is not None
    state = member.exact_target_state
    assert state is not None
    assert state.after_node is not None
    if attack == "neighbor":
        state = replace(state, path=(("chapter", "17"), ("section", "7"), ("subsection", "1")))
    elif attack == "nested":
        state = replace(state, path=(("chapter", "17"), ("section", "7"), ("subsection", "2"), ("subsection", "1")))
    elif attack == "endpoint":
        state = replace(state, after_node=replace(state.after_node, text="forged endpoint"))
    relation = replace(relation, member=replace(member, exact_target_state=state))
    if attack == "prefix":
        relation = replace(relation, storage_root_prefix=(("hcontainer", "forged"),))
    findings = _findings(_with_relation(execution, relation))
    assert any(diagnostic in detail for _, _, detail in findings), findings


@pytest.mark.parametrize(
    "attack,diagnostic",
    [
        ("omit", "leftover population mismatch"),
        ("duplicate", "leftover population mismatch"),
        ("exchanged", "carried canonical path"),
        ("before_reference", "exact endpoint references"),
        ("after_reference", "exact endpoint references"),
        ("storage", "qualified storage path"),
        ("revision", "preparation revision"),
        ("hash", "before node hash"),
    ],
)
def test_sparse_fi_partition_rejects_corrupted_real_capture(attack, diagnostic):
    capture = _witness().capture
    assert isinstance(capture.projection, emission.FiUnassignedSparsePreserveProjection)
    projection = capture.projection
    assert isinstance(projection, emission.FiUnassignedSparsePreserveProjection)
    first, second = projection.rows
    if attack == "omit":
        projection = replace(projection, rows=(first,))
    elif attack == "duplicate":
        projection = replace(projection, rows=(first, first))
    elif attack == "exchanged":
        projection = replace(
            projection,
            rows=(
                replace(second, slot_token=first.slot_token),
                replace(first, slot_token=second.slot_token),
            ),
        )
    elif attack == "before_reference":
        projection = replace(projection, before_target=replace(projection.before_target))
    elif attack == "after_reference":
        projection = replace(projection, after_target=replace(projection.after_target))
    elif attack == "storage":
        projection = replace(
            projection,
            rows=(
                replace(first, carried_storage_path=(("hcontainer", "false"),) + first.carried_canonical_path),
                second,
            ),
        )
    elif attack == "revision":
        projection = replace(projection, rows=(replace(first, preparation_revision=99), second))
    else:
        projection = replace(projection, rows=(replace(first, before_node_hash="sha256:false"), second))
    ok, detail = ingress._finland_parent_unassigned_sparse_rows_project_carried_slots(
        capture,
        projection,
        storage_root_prefix=(),
    )
    assert not ok and diagnostic in detail, detail
    assert (
        ingress._finland_parent_member_emission_correspondence_from_capture(replace(capture, projection=projection))
        is None
    )


def test_sparse_incomplete_source_ownership_remains_unresolved():
    # Source declares two paragraphs. A proposal assigning just one must not
    # become a preservation proof even if it is also what the after tree has.
    full = _intro_paragraphs("intro", [("1", "first"), ("2", "second")])
    missing = replace(full, children=full.children[:-1])
    sibling = _subsection("2", "carried")
    live = _section("6", _subsection("1", "old"), sibling)
    prep = _make_preparation(
        compile_tree=_wrap_chapter_section("17", live),
        live_section=live,
        source_body=_section("6", full, _omission()),
        expanded=_section("6", missing, sibling),
        assigned=missing,
        leftovers=("2:2",),
    )
    assert isinstance(prep, tuple) and prep
    assert any(residual.code is SubsectionReplaceContextResidualCode.SOURCE_BODY_NOT_CONSERVED for residual in prep), (
        prep
    )
    capture = _witness().capture
    assert isinstance(capture.projection, emission.FiUnassignedSparsePreserveProjection)
    member = replace(capture.applied_member, subsection_replace_context_account=None)
    assert member.exact_target_state is not None
    assert (
        emission._unassigned_sparse_preserve_projection_is_proved(
            member.rop,
            member,
            target_path=member.exact_target_state.path,
            path_state=member.exact_target_state,
        )
        is None
    )
    assert (
        ingress._finland_parent_member_emission_correspondence_from_capture(replace(capture, applied_member=member))
        is None
    )
    # Core cannot treat absent source ownership as a regular relation.
    execution = _witness().execution
    relation = execution.member_emission_relations[0]
    relation = replace(relation, member=replace(relation.member, source_operation=None))
    findings = _findings(_with_relation(execution, relation))
    assert any("lacks source" in detail for _, _, detail in findings), findings


def test_sparse_unsupported_rider_has_no_complete_profile_fallback():
    capture = _witness().capture
    assert isinstance(capture.projection, emission.FiUnassignedSparsePreserveProjection)
    rop = capture.applied_member.rop
    assert ingress.finland_parent_unassigned_sparse_subsection_member_emission_profile_supported(rop)
    bad = replace(rop, move_clause_target_chapter="99")
    assert not ingress._finland_parent_original_member_emission_profile_supported_either(bad)
    execution = _witness().execution
    relation = execution.member_emission_relations[0]
    assert type(relation) is core.TimelineParentMemberEmissionRelation
    operation = replace(relation.emitted_operation, move_destination=LegalAddress(path=(("section", "99"),)))
    relation = replace(
        relation,
        emitted_operation=operation,
        member=replace(relation.member, source_operation=operation, normalized_operation=operation),
    )
    findings = _findings(_with_relation(execution, relation))
    assert any("move_destination rider is unsupported" in detail for _, _, detail in findings)


def _terminal(execution):
    member = execution.applied_members[0]
    return make_parent_process_terminal(
        source_work_id="2013/910",
        order_index=0,
        terminal_kind=core.TimelineParentOrdinaryProcessTerminal,
        source_formula_request_present=False,
        input_state=member.full_tree_before,
        input_revision=0,
        returned_state=member.full_tree_after,
        returned_revision=1,
        process_evidence_present=True,
        process_initial_state=member.full_tree_before,
        process_before_apply_state=member.full_tree_before,
        process_before_apply_revision=0,
        process_attempted_state=member.full_tree_after,
        process_attempted_revision=1,
        process_returned_state=member.full_tree_after,
        process_returned_revision=1,
        expected_source_wave=None,
        checked_wave_evidence=None,
        operations=execution.emitted_operations,
        write_receipts=(member.write_receipt,),
        write_audits=(member.write_audit,),
        temporal_events=(),
        migration_events=(),
        rollback_present=False,
        execution_evidence=execution,
    )


@pytest.mark.parametrize(
    "field",
    [
        "slot_token",
        "carried_canonical_path",
        "carried_storage_path",
        "enclosing_section_path",
        "before_node_hash",
        "after_node_hash",
        "preparation_revision",
        "leftover_tokens",
        "payload_completeness",
    ],
)
def test_sparse_every_proof_field_commits_and_stale_root_is_rejected(field):
    from tests.test_timeline_ordinary_history_composition import (
        _sparse_candidate,
        _verify_ordinary_v12_projection,
        _verify_detail,
    )
    from lawvm.core.timeline_output_verification import TimelineOutputVerificationAgreement

    execution = _witness().execution
    relation = execution.member_emission_relations[0]
    proof = relation.payload_correspondence
    assert isinstance(proof, core.UnassignedSparseSiblingPreserveCorrespondence)
    first = proof.rows[0]
    replacements = {
        "slot_token": "2:changed",
        "carried_canonical_path": (("section", "99"), ("subsection", "2")),
        "carried_storage_path": (("hcontainer", "false"),) + first.carried_storage_path,
        "enclosing_section_path": (("section", "99"),),
        "before_node_hash": "sha256:false-before",
        "after_node_hash": "sha256:false-after",
        "preparation_revision": 99,
    }
    # Corrupt the retained carrier after construction to isolate commitment
    # coverage from constructor shape checks (including redundant token fields).
    bad_proof = replace(proof, rows=tuple(replace(row) for row in proof.rows))
    if field == "leftover_tokens":
        object.__setattr__(bad_proof, field, ("forged", *proof.leftover_tokens[1:]))
    elif field == "payload_completeness":
        object.__setattr__(bad_proof, field, replace(proof.payload_completeness, detail={"forged": True}))
    else:
        object.__setattr__(bad_proof.rows[0], field, replacements[field])
    bad = _with_relation(execution, replace(relation, payload_correspondence=bad_proof))
    original_root = core._ordinary_receiving_terminal_root(_terminal(execution))
    changed_root = core._ordinary_receiving_terminal_root(_terminal(bad))
    assert changed_root != original_root
    composition, expected, custody = _sparse_candidate()
    custody = replace(
        custody,
        source_slots=(
            replace(custody.source_slots[0], terminal_root=original_root),
            *custody.source_slots[1:],
        ),
    )
    projection = core.timeline_ordinary_history_composition_output_projection(
        composition,
        expected_population=expected,
        original_custody=custody,
    )
    assert type(_verify_ordinary_v12_projection(projection)) is TimelineOutputVerificationAgreement
    projection["original_custody"]["source_slots"][0]["terminal_root"] = changed_root
    verification = _verify_ordinary_v12_projection(projection)
    assert "receiving input root does not reconstruct" in _verify_detail(verification)


def test_sparse_coherently_recommitted_omission_still_fails_core_relation():
    execution = _witness().execution
    relation = execution.member_emission_relations[0]
    proof = relation.payload_correspondence
    assert isinstance(proof, core.UnassignedSparseSiblingPreserveCorrespondence)
    proof = replace(proof, rows=proof.rows[:1], leftover_tokens=proof.leftover_tokens[:1])
    bad = _with_relation(execution, replace(relation, payload_correspondence=proof))
    committed = core._ordinary_receiving_terminal_root(_terminal(bad))
    assert committed != core._ordinary_receiving_terminal_root(_terminal(execution))
    assert committed == core._ordinary_receiving_terminal_root(_terminal(bad))
    findings = _findings(bad)
    assert any("close the tree sibling population" in detail for _, _, detail in findings)


def test_sparse_duplicate_equal_sibling_occurrences_are_ambiguous():
    execution = _witness().execution
    relation = execution.member_emission_relations[0]
    member = relation.member
    assert member.exact_target_state is not None
    assert member.full_tree_before is not None
    assert member.full_tree_after is not None
    path = member.exact_target_state.path[:-1]
    snapshots = []
    for snapshot in (member.full_tree_before, member.full_tree_after):
        assert snapshot is not None
        tree = snapshot.to_ir_node()
        section = tree_ops.resolve_required(tree, path)
        section = replace(
            section,
            children=(
                *section.children,
                ImmutableIRStateSnapshot(exclusively_owned_root=section.children[-1]).to_ir_node(),
            ),
        )
        snapshots.append(ImmutableIRStateSnapshot(exclusively_owned_root=tree_ops.replace_at(tree, path, section)))
    member = replace(member, full_tree_before=snapshots[0], full_tree_after=snapshots[1])
    findings = _findings(_with_relation(execution, replace(relation, member=member)))
    assert any("sibling occurrence is ambiguous" in detail for _, _, detail in findings)


@pytest.fixture(scope="module")
def sparse_compiler_host():
    from tests.test_fi_checked_transition_history_ingress_check import (
        _build_parent_positive_two_wave_witness,
    )

    return _build_parent_positive_two_wave_witness()


@pytest.mark.parametrize("attack", ["omit", "reorder"])
def test_sparse_population_guard_is_live_at_both_compiler_entries(
    monkeypatch,
    sparse_compiler_host,
    attack,
):
    from tests.test_fi_checked_transition_history_ingress_check import (
        _core_parent_compile_refusals_before_workspace,
    )

    execution = _witness().execution
    relation = execution.member_emission_relations[0]
    if attack == "omit":
        proof = relation.payload_correspondence
        assert isinstance(proof, core.UnassignedSparseSiblingPreserveCorrespondence)
        relation = replace(
            relation,
            payload_correspondence=replace(proof, rows=proof.rows[:1], leftover_tokens=proof.leftover_tokens[:1]),
        )
        diagnostic = "close the tree sibling population"
    else:
        member = relation.member
        assert member.exact_target_state is not None
        assert member.full_tree_before is not None
        assert member.full_tree_after is not None
        after = member.full_tree_after.to_ir_node()
        path = member.exact_target_state.path[:-1]
        section = tree_ops.resolve_required(after, path)
        children = section.children
        section = replace(section, children=(*children[:-2], children[-1], children[-2]))
        relation = replace(
            relation,
            member=replace(
                member,
                full_tree_after=ImmutableIRStateSnapshot(
                    exclusively_owned_root=tree_ops.replace_at(after, path, section)
                ),
            ),
        )
        diagnostic = "non-target child changed value or order"
    execution = _with_relation(execution, relation)
    # This is a hostile compiler-input test, not a claim that the synthetic
    # sparse member belongs to the host's checked source history.
    call = sparse_compiler_host.core_receiver_originals[0]
    original = call.receiving_input
    hostile = replace(
        original,
        source_terminals=(
            replace_parent_process_terminal(original.source_terminals[0], execution_evidence=execution),
            *original.source_terminals[1:],
        ),
    )
    disagreements = _core_parent_compile_refusals_before_workspace(
        monkeypatch,
        call=call,
        parent_input=hostile,
    )
    assert len(disagreements) == 2
    for disagreement in disagreements:
        assert any(
            finding.path.endswith("payload_correspondence") and diagnostic in finding.detail
            for finding in disagreement.findings
        )


def test_sparse_erased_fi_carried_denominator_still_fails_independent_core():
    witness = _witness()
    assert isinstance(witness.capture.projection, emission.FiUnassignedSparsePreserveProjection)
    capture = witness.capture
    assert isinstance(capture.projection, emission.FiUnassignedSparsePreserveProjection)
    account = capture.applied_member.subsection_replace_context_account
    assert account is not None
    prep = account.preparation
    assert prep is not None
    erased_prep = replace(
        prep,
        partition=replace(
            prep.partition,
            carried_slots=prep.partition.carried_slots[:1],
        ),
    )
    erased_capture = replace(
        capture,
        applied_member=replace(
            capture.applied_member, subsection_replace_context_account=replace(account, preparation=erased_prep)
        ),
        projection=replace(capture.projection, rows=capture.projection.rows[:1]),
    )
    # Fresh now refuses the erased FI denominator. Independently submit the
    # coherent omission to Core to pin its separate tree-population obligation.
    assert isinstance(erased_capture.projection, emission.FiUnassignedSparsePreserveProjection)
    proof = ingress._finland_parent_member_emission_correspondence_from_capture(erased_capture)
    assert proof is None
    relation = witness.execution.member_emission_relations[0]
    proof = replace(
        relation.payload_correspondence,
        rows=erased_capture.projection.rows,
        leftover_tokens=tuple(row.slot_token for row in erased_capture.projection.rows),
    )
    bad = _with_relation(witness.execution, replace(relation, payload_correspondence=proof))
    findings = _findings(bad)
    assert any("close the tree sibling population" in detail for _, _, detail in findings)


def _sparse_receiving_result(host, capture):
    """Place a profile-qualified synthetic member at the real FI adapter seam.

    The host supplies enclosing process carriers only. This fixture proves the
    member/copy relation, not source-history or whole-parent qualification.
    """
    from lawvm.finland.apply_loop_state import admit_final_timeline_candidates

    receiver = host.finland_agreement
    candidate = receiver.candidate
    terminal = candidate.source_terminals[0]
    process = terminal.process_evidence
    member = capture.applied_member
    operations = (capture.emitted_operation,)
    before = ImmutableIRStateSnapshot(exclusively_owned_root=member.full_tree_before)
    after = ImmutableIRStateSnapshot(exclusively_owned_root=member.full_tree_after)
    process = replace(
        process,
        initial_state=before,
        before_apply_state=before,
        before_apply_revision=member.process_before_revision,
        attempted_state=after,
        attempted_revision=member.process_after_revision,
        returned_state=after,
        returned_revision=member.process_after_revision,
        resolved_operations=(member.source_rop,),
        applied_members=(member,),
        coalescence=replace(process.coalescence, input_items=operations, candidates=operations),
        candidate_admission=admit_final_timeline_candidates(operations, amendment_id="2013/910"),
        emitted_operations=operations,
        member_emission_captures=(capture,),
        unjoined_emission_population=emission.FiUnjoinedEmissionPopulationResidual(
            applied_members=(member,), emitted_operations=operations
        ),
        attempted_write_audits=(member.write_audit,),
        attempted_write_receipts=(member.write_receipt,),
    )
    terminal = replace(terminal, process_evidence=process)
    candidate = replace(candidate, source_terminals=(terminal, *candidate.source_terminals[1:]))
    return replace(receiver, candidate=candidate)


def _original_copy_findings(receiver, projection):
    return ingress.check_finland_parent_neutral_original_copy(
        expected_population=receiver.expected_population,
        candidate=receiver.candidate,
        receiver_result=receiver,
        prepared_input_relation=receiver.prepared_input_relation,
        proposed_input=projection.receiving_input,
        emission_bindings=projection.emission_bindings,
        source_bindings=projection.source_bindings,
    )


@pytest.mark.parametrize("sibling_stop", [4, 12])
def test_sparse_qualified_receiving_and_canonical_numeric_population(sparse_compiler_host, sibling_stop):
    witness = _witness(sibling_stop=sibling_stop)
    assert isinstance(witness.capture.projection, emission.FiUnassignedSparsePreserveProjection)
    receiver = _sparse_receiving_result(sparse_compiler_host, witness.capture)
    projection = ingress.adapt_finland_parent_receiving_to_core_input(receiver)
    execution = projection.receiving_input.source_terminals[0].execution_evidence
    assert execution is not None
    assert len(execution.member_emission_relations) == 1
    assert _findings(execution) == []
    assert _original_copy_findings(receiver, projection) == ()
    if sibling_stop == 12:
        assert tuple(row.slot_token for row in witness.capture.projection.rows) == (
            "10:10", "11:11", "2:2", "3:3", "4:4", "5:5", "6:6", "7:7", "8:8", "9:9"
        )


@pytest.mark.parametrize(
    "attack,diagnostic",
    [
        ("foreign_account", "endpoint references"),
        ("before_tree", "endpoint references"),
        ("after_tree", "endpoint references"),
        ("validation_revision", "revisions"),
        ("after_revision", "revisions"),
        ("source_occurrence", "source occurrence"),
        ("source_provenance", "operation source"),
        ("account_token", "process seal"),
        ("projection_token", "projection process seal"),
        pytest.param(
            "rejected_candidate_with_final_pair",
            "rejected candidate has a final-output pair",
            id="rejected_candidate_with_final_pair",
        ),
    ],
)
def test_sparse_occurrence_hostiles_reach_independent_receiving(sparse_compiler_host, attack, diagnostic):
    if attack == "rejected_candidate_with_final_pair":
        _assert_rejected_candidate_with_final_pair_refuses(sparse_compiler_host, diagnostic)
        return
    witness = _witness()
    assert isinstance(witness.capture.projection, emission.FiUnassignedSparsePreserveProjection)
    capture = witness.capture
    assert isinstance(capture.projection, emission.FiUnassignedSparsePreserveProjection)
    member = capture.applied_member
    account = member.subsection_replace_context_account
    assert account is not None
    assert account.preparation is not None
    assert account.validation is not None
    assert account.validation.captured_operation_source is not None
    assert member.source_rop is not None
    assert member.full_tree_before is not None
    assert member.full_tree_after is not None
    if attack == "foreign_account":
        account = _witness().capture.applied_member.subsection_replace_context_account
    elif attack == "before_tree":
        account = replace(account, validation=replace(account.validation, before_tree=replace(member.full_tree_before)))
    elif attack == "after_tree":
        account = replace(account, after_tree=replace(member.full_tree_after))
    elif attack == "validation_revision":
        account = replace(account, validation=replace(account.validation, validation_revision=37), after_revision=38)
    elif attack == "after_revision":
        account = replace(account, after_revision=38)
    elif attack == "source_occurrence":
        account = replace(account, source_rop_occurrence=replace(member.source_rop))
    elif attack == "source_provenance":
        account = replace(account, validation=replace(
            account.validation,
            captured_operation_source=replace(account.validation.captured_operation_source, raw_text="foreign source"),
        ))
    elif attack == "account_token":
        token = object()
        account = replace(account, preparation=replace(account.preparation, process_call_token=token),
                          validation=replace(account.validation, process_call_token=token))
    else:
        capture = replace(capture, projection=replace(capture.projection, process_call_token=object()))
    member = replace(member, subsection_replace_context_account=account)
    assert member.exact_target_state is not None
    capture = replace(capture, applied_member=member)
    if attack != "projection_token":
        assert emission._unassigned_sparse_preserve_projection_is_proved(
            member.rop, member, target_path=member.exact_target_state.path, path_state=member.exact_target_state
        ) is None
    receiver = _sparse_receiving_result(sparse_compiler_host, capture)
    projection = ingress.adapt_finland_parent_receiving_to_core_input(receiver)
    execution = projection.receiving_input.source_terminals[0].execution_evidence
    assert execution is not None
    assert execution.member_emission_relations == ()
    assert execution.unresolved_member_emission_population is not None
    unresolved = execution.unresolved_member_emission_population
    assert unresolved.applied_members == execution.applied_members
    assert unresolved.coalescence_input_operations == (capture.emitted_operation,)
    assert unresolved.emitted_operations == (capture.emitted_operation,)
    findings = _original_copy_findings(receiver, projection)
    assert any(
        finding.code is ingress.FinlandParentReceivingFindingCode.SOURCE_PROCESS_JOIN
        and finding.path.endswith("unassigned_sparse_partition")
        and diagnostic in finding.detail
        for finding in findings
    ), findings


def _assert_rejected_candidate_with_final_pair_refuses(sparse_compiler_host, diagnostic: str) -> None:
    """Rejected admission row still attached to a final sanitizer pair must refuse."""

    from lawvm.finland import sparse_emission_projection as sparse_projection

    witness = _witness()
    receiver = _sparse_receiving_result(sparse_compiler_host, witness.capture)
    process = receiver.candidate.source_terminals[0].process_evidence
    primary = process.emitted_operations[0]
    # Identity admission totalizes: any blank/duplicate withholds the whole ledger.
    rejected_op = replace(primary, op_id="")
    full_candidates = (primary, rejected_op)
    admission = admit_final_timeline_candidates(full_candidates, amendment_id="2013/910")
    assert admission.accepted_items == ()
    assert admission.rejected_items
    assert tuple(row.item for row in admission.rejected_items) == full_candidates
    rejected_row = next(row for row in admission.rejected_items if row.item is rejected_op)
    assert rejected_row.item is rejected_op
    retained_rejected = tuple(row.item for row in admission.rejected_items)
    full_members = process.applied_members
    accepted_finals = admission.accepted_items
    matching_unjoined = emission.FiUnjoinedEmissionPopulationResidual(
        applied_members=full_members,
        emitted_operations=accepted_finals,
    )
    rejected_pair = sparse_projection.FiEmissionSanitizerPair(
        candidate_operation=rejected_op,
        emitted_operation=primary,
        payload_delta=None,
        provenance_before=rejected_op.provenance_tags,
        provenance_after=primary.provenance_tags,
    )
    assert rejected_pair.candidate_operation is rejected_row.item
    account = sparse_projection.FiProcessEmissionProjectionAccount(
        pairs=(rejected_pair,),
        regions=(),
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
        coalescence=replace(
            process.coalescence,
            input_items=full_candidates,
            candidates=full_candidates,
        ),
        candidate_admission=admission,
        emitted_operations=accepted_finals,
        emission_projection_account=account,
        unjoined_emission_population=matching_unjoined,
    )
    # Retain the full candidate ledger on the unjoined residual by reference,
    # including rejected-lane objects, past the constructor equality waist.
    full_unjoined = emission.FiUnjoinedEmissionPopulationResidual(
        applied_members=full_members,
        emitted_operations=full_candidates,
    )
    object.__setattr__(process, "unjoined_emission_population", full_unjoined)
    projection_residuals = sparse_projection.check_finland_emission_projection(process)
    assert any(
        residual.reason is sparse_projection.FiSparseProjectionReason.POPULATION
        and residual.path == "projection.population"
        and diagnostic in residual.detail
        for residual in projection_residuals
    ), projection_residuals
    assert tuple(row.item for row in process.candidate_admission.rejected_items) == retained_rejected
    assert all(
        left is right
        for left, right in zip(full_unjoined.emitted_operations, full_candidates, strict=True)
    )
    receiver = _replace_process_on_receiver(receiver, process)
    neutral = ingress.adapt_finland_parent_receiving_to_core_input(receiver)
    execution = neutral.receiving_input.source_terminals[0].execution_evidence
    assert execution is not None
    assert execution.unresolved_member_emission_population is not None
    _assert_unresolved_reference_custody(
        execution,
        expected_constructed_members=full_members,
        expected_coalescence=full_candidates,
        expected_emissions=accepted_finals,
    )
    core_findings = _findings(execution)
    assert any(
        code is core.TimelineParentCompositionRefusalCode.PROCESS_JOIN
        and "unresolved_member_emission_population" in path
        and (
            "unmatched member or emission population remains unqualified" in detail
            or "member-emission population remains unqualified" in detail
        )
        for code, path, detail in core_findings
    ), core_findings
    fi_findings = _original_copy_findings(receiver, neutral)
    assert any(
        finding.code is ingress.FinlandParentReceivingFindingCode.SOURCE_PROCESS_JOIN
        and "projection.population" in finding.path
        and diagnostic in finding.detail
        for finding in fi_findings
    ), fi_findings


@pytest.mark.parametrize("attack", ["exchanged", "omit", "duplicate", "permute"])
def test_sparse_original_rows_faithfully_copied_are_independently_checked(sparse_compiler_host, attack):
    witness = _witness()
    assert isinstance(witness.capture.projection, emission.FiUnassignedSparsePreserveProjection)
    capture = witness.capture
    assert isinstance(capture.projection, emission.FiUnassignedSparsePreserveProjection)
    receiver = _sparse_receiving_result(sparse_compiler_host, capture)
    projection = ingress.adapt_finland_parent_receiving_to_core_input(receiver)
    first, second = capture.projection.rows
    rows = {
        "exchanged": (replace(second, slot_token=first.slot_token), replace(first, slot_token=second.slot_token)),
        "omit": (first,),
        "duplicate": (first, first),
        "permute": (second, first),
    }[attack]
    # Bypass proposal construction intentionally: hostile ORIGINAL rows copied
    # faithfully into neutral custody must still face independent FI validation.
    bad_projection = replace(capture.projection)
    object.__setattr__(bad_projection, "rows", rows)
    capture = replace(capture, projection=bad_projection)
    receiver = _sparse_receiving_result(sparse_compiler_host, capture)
    neutral_input = projection.receiving_input
    terminal = neutral_input.source_terminals[0]
    execution = terminal.execution_evidence
    assert execution is not None
    relation = execution.member_emission_relations[0]
    proof = replace(relation.payload_correspondence)
    object.__setattr__(proof, "rows", rows)
    object.__setattr__(proof, "leftover_tokens", tuple(row.slot_token for row in rows))
    relation = replace(relation, payload_correspondence=proof)
    execution = replace(execution, member_emission_relations=(relation,))
    projection = replace(
        projection,
        receiving_input=replace(neutral_input, source_terminals=(
            replace_parent_process_terminal(terminal, execution_evidence=execution), *neutral_input.source_terminals[1:]
        )),
        emission_bindings=(ingress.FiNeutralMemberEmissionBinding(original_capture=capture, neutral_emission=relation),),
    )
    findings = _original_copy_findings(receiver, projection)
    assert any(finding.path.endswith("unassigned_sparse_partition") for finding in findings), findings
    if attack == "exchanged":
        assert _findings(execution) == []  # Core cannot infer FI token ownership.
        assert any("carried canonical path" in finding.detail for finding in findings), findings


@pytest.mark.parametrize("slot_kind", ["replacement", "carried"])
@pytest.mark.parametrize("field", ["node", "path", "index", "label", "role", "revision", "token"])
def test_sparse_retained_origin_fields_join_canonical_reconstruction(slot_kind, field):
    member = _witness().capture.applied_member
    account = member.subsection_replace_context_account
    assert account is not None and account.preparation is not None
    prep = account.preparation
    partition = prep.partition
    slot = partition.replacement_slot if slot_kind == "replacement" else partition.carried_slots[0]
    if field == "node":
        changed = replace(slot, node=replace(slot.node, text="foreign origin"))
    elif field == "path":
        changed = replace(slot, live_canonical_path=(("section", "99"), ("subsection", "2")))
    elif field == "index":
        changed = replace(slot, slot_index=99)
    elif field == "label":
        changed = replace(slot, slot_label="99")
    elif field == "role":
        changed = replace(
            slot,
            role="replacement" if slot_kind == "carried" else "carried_live_context",
            live_canonical_path=prep.target_canonical_path,
            preparation_revision=prep.preparation_revision,
        )
    elif field == "revision":
        changed = replace(slot, preparation_revision=99)
    else:
        changed = replace(slot, slot_token="foreign token")
    if slot_kind == "replacement":
        partition = replace(partition, replacement_slot=changed)
    else:
        partition = replace(partition, carried_slots=(changed, *partition.carried_slots[1:]))
    member = replace(member, subsection_replace_context_account=replace(
        account, preparation=replace(prep, partition=partition),
    ))
    residuals = check_subsection_replace_member_occurrence(member)
    assert len(residuals) == 1
    assert residuals[0].code is SubsectionReplaceContextResidualCode.PREPARATION_FRAME_STALE
    assert "origin bindings" in residuals[0].message
    assert member.exact_target_state is not None
    assert emission._unassigned_sparse_preserve_projection_is_proved(
        member.rop, member, target_path=member.exact_target_state.path, path_state=member.exact_target_state,
    ) is None


def test_sparse_coherent_origin_and_row_exchange_is_independently_refused(sparse_compiler_host):
    capture = _witness().capture
    assert isinstance(capture.projection, emission.FiUnassignedSparsePreserveProjection)
    honest_receiver = _sparse_receiving_result(sparse_compiler_host, capture)
    honest_neutral = ingress.adapt_finland_parent_receiving_to_core_input(honest_receiver)
    assert _original_copy_findings(honest_receiver, honest_neutral) == ()
    member = capture.applied_member
    account = member.subsection_replace_context_account
    assert account is not None and account.preparation is not None
    prep = account.preparation
    first, second = prep.partition.carried_slots
    # Keep tokens and occurrence metadata, but exchange both origin endpoints.
    # Matching rows defeat a check against only the attached partition.
    partition = replace(prep.partition, carried_slots=(
        replace(first, node=second.node, live_canonical_path=second.live_canonical_path),
        replace(second, node=first.node, live_canonical_path=first.live_canonical_path),
    ))
    member = replace(member, subsection_replace_context_account=replace(
        account, preparation=replace(prep, partition=partition),
    ))
    first_row, second_row = capture.projection.rows
    rows = (replace(second_row, slot_token=first_row.slot_token), replace(first_row, slot_token=second_row.slot_token))
    capture = replace(capture, applied_member=member, projection=replace(capture.projection, rows=rows))
    residuals = check_subsection_replace_member_occurrence(member)
    assert len(residuals) == 1
    assert residuals[0].code is SubsectionReplaceContextResidualCode.PREPARATION_FRAME_STALE
    assert member.exact_target_state is not None
    assert emission._unassigned_sparse_preserve_projection_is_proved(
        member.rop, member, target_path=member.exact_target_state.path, path_state=member.exact_target_state,
    ) is None
    receiver = _sparse_receiving_result(sparse_compiler_host, capture)
    neutral = ingress.adapt_finland_parent_receiving_to_core_input(receiver)
    execution = neutral.receiving_input.source_terminals[0].execution_evidence
    assert execution is not None
    assert execution.member_emission_relations == ()
    unresolved = execution.unresolved_member_emission_population
    assert unresolved is not None
    assert unresolved.applied_members == execution.applied_members
    assert len(unresolved.applied_members) == 1
    assert unresolved.coalescence_input_operations == (capture.emitted_operation,)
    assert unresolved.emitted_operations == (capture.emitted_operation,)
    findings = _original_copy_findings(receiver, neutral)
    assert any(
        finding.code is ingress.FinlandParentReceivingFindingCode.SOURCE_PROCESS_JOIN
        and finding.path.endswith("unassigned_sparse_partition")
        and "preparation_frame_stale" in finding.detail
        and "origin bindings" in finding.detail
        for finding in findings
    ), findings

    # Independently attack ingress with a faithfully copied neutral relation,
    # bypassing the adapter's refusal. Core cannot infer FI source ownership.
    honest_execution = honest_neutral.receiving_input.source_terminals[0].execution_evidence
    assert honest_execution is not None
    neutral_input = neutral.receiving_input
    terminal = neutral_input.source_terminals[0]
    execution = terminal.execution_evidence
    assert execution is not None
    relation = honest_execution.member_emission_relations[0]
    assert isinstance(relation.payload_correspondence, core.UnassignedSparseSiblingPreserveCorrespondence)
    proof = replace(relation.payload_correspondence, rows=rows)
    relation = replace(relation, member=execution.applied_members[0], payload_correspondence=proof)
    execution = replace(execution, member_emission_relations=(relation,), unresolved_member_emission_population=None)
    forged_terminal = replace_parent_process_terminal(terminal, execution_evidence=execution)
    forged_neutral = replace(
        neutral,
        receiving_input=replace(neutral_input, source_terminals=(
            forged_terminal, *neutral_input.source_terminals[1:]
        )),
        emission_bindings=(ingress.FiNeutralMemberEmissionBinding(original_capture=capture, neutral_emission=relation),),
        source_bindings=(
            replace(neutral.source_bindings[0], neutral_terminal=forged_terminal), *neutral.source_bindings[1:]
        ),
    )
    assert _findings(execution) == []
    findings = _original_copy_findings(receiver, forged_neutral)
    assert len(findings) == 1, [(finding.path, finding.detail) for finding in findings]
    assert findings[0].code is ingress.FinlandParentReceivingFindingCode.SOURCE_PROCESS_JOIN
    assert findings[0].path.endswith("unassigned_sparse_partition")
    assert "preparation_frame_stale" in findings[0].detail
    assert "origin bindings" in findings[0].detail


_CENSUS_EVIDENCE_PATHS = (
    Path("tests/data/fi_population_disposition_census_excerpt.json"),
    Path("tests/data/fi_population_disposition_census_2025_827_excerpt.json"),
)

_CENSUS_ARTIFACT_SHA256 = (
    "00e4f74e13979cdcef70dbf2510e5a2c3056c8dc14545f9372c2f9dfe75bc887"
)
_PROPOSAL_RELATION_SPECIES = "UnassignedSparseSiblingPreserveCorrespondence"
_TERMINAL_ACCOUNT_KEYS = frozenset(
    {
        "actual",
        "captures",
        "execution",
        "index",
        "kind",
        "members",
        "process",
        "relation_species",
        "relations",
        "source",
        "sparse_captures",
        "unmatched",
        "unresolved",
    }
)
_EVIDENCE_UNAVAILABLE_GAPS = (
    {
        "gap": "coalescence_admission_final_occurrence_enumerations",
        "status": "evidence_unavailable",
        "notes": "remeasure JSON carries principally aggregate counts",
    },
    {
        "gap": "parent_2010_76_complete_ordered_six_terminal_set",
        "status": "evidence_unavailable",
        "parent_work_id": "2010/76",
        "known_selected": ("2010/76", "2020/85"),
        "historical_pre_land_controls": (
            "2014/1057",
            "2017/411",
            "2018/1197",
            "2021/674",
        ),
        "remaining_sibling_ids": "evidence_unavailable",
    },
    {
        "gap": "corpus_archive_snapshot_digest",
        "status": "evidence_unavailable",
        "notes": "remeasure JSON does not substitute a frozen source digest",
    },
)


def _load_population_disposition_census_payload() -> tuple[Path, dict]:
    for path in _CENSUS_EVIDENCE_PATHS:
        if path.is_file():
            payload = json.loads(path.read_text(encoding="utf-8"))
            return path, payload
    pytest.skip("population disposition census evidence JSON unavailable")


def _load_population_disposition_census_terminals() -> list[dict]:
    _path, payload = _load_population_disposition_census_payload()
    return payload["terminals"]


def _classify_population_disposition_terminal(terminal: dict) -> str:
    if terminal.get("kind") == "unresolved" and terminal.get("process") is False and terminal.get("execution") is False:
        return "excluded_no_process"
    if terminal.get("process") is False and terminal.get("execution") is False:
        return "excluded_no_process"
    return "ordinary_or_unresolved_process"


def _is_population_disposition_proposal_member(member: dict) -> bool:
    return (
        int(member.get("sparse_captures") or 0) >= 1
        and _PROPOSAL_RELATION_SPECIES in (member.get("relation_species") or [])
    )


def _select_population_disposition_proposal_members(
    terminals: list[dict],
) -> list[dict]:
    """Select Approach A retain proposal rows from loaded terminal accounts.

    Locator identity is (terminal_index, member_index, source, target_path).
    Prefer the artifact ``index`` field when present so packed excerpts that
    retain complete terminal objects stay aligned with the full remeasure.
    """

    selected: list[dict] = []
    for list_position, terminal in enumerate(terminals):
        members = terminal.get("members")
        if not isinstance(members, list):
            continue
        terminal_index = terminal.get("index", list_position)
        source = terminal.get("source")
        for member_index, raw_member in enumerate(members):
            if not isinstance(raw_member, dict):
                continue
            member: dict = raw_member
            if not _is_population_disposition_proposal_member(member):
                continue
            selected.append(
                {
                    "terminal_index": terminal_index,
                    "member_index": member_index,
                    "source": source,
                    "target_path": member.get("target"),
                    "relation_species": tuple(member.get("relation_species") or ()),
                    "sparse_captures": member.get("sparse_captures"),
                    "captures": member.get("captures"),
                    "relations": member.get("relations"),
                    "accounted": member.get("accounted"),
                    "disposition": "retain",
                    "motivating_control": False,
                    "member": member,
                    "terminal": terminal,
                }
            )
    return selected


def _proposal_member_key(row: dict) -> tuple:
    return (
        row["terminal_index"],
        row["member_index"],
        row["source"],
        tuple(tuple(level) for level in (row["target_path"] or ())),
    )


def _motivating_member_key(entry: dict) -> tuple:
    return (
        entry.get("source"),
        tuple(tuple(level) for level in (entry.get("target") or ())),
    )


def _replace_process_on_receiver(receiver, process):
    terminal = replace(receiver.candidate.source_terminals[0], process_evidence=process)
    return replace(
        receiver,
        candidate=replace(
            receiver.candidate,
            source_terminals=(terminal, *receiver.candidate.source_terminals[1:]),
        ),
    )


def _assert_unresolved_reference_custody(
    execution: core.TimelineParentProcessExecutionEvidence,
    *,
    expected_constructed_members: tuple,
    expected_coalescence: tuple,
    expected_emissions: tuple,
) -> None:
    """Pin Core unresolved/execution to the constructed terminal account.

    Members: FI and Core member objects may differ. Require unresolved ↔
    execution reference equality, exact length against the constructed FI
    member population, and matching apply_sequence order vs that tuple.
    Operations: unresolved and execution id sequences must both equal the
    constructed coalescence/emission tuples (same objects).
    """
    unresolved = execution.unresolved_member_emission_population
    assert unresolved is not None
    expected_member_sequences = tuple(
        member.apply_sequence for member in expected_constructed_members
    )
    constructed_member_count = len(expected_constructed_members)
    assert constructed_member_count == len(execution.applied_members) == len(
        unresolved.applied_members
    )
    assert [id(member) for member in unresolved.applied_members] == [
        id(member) for member in execution.applied_members
    ]
    for label, members in (
        ("unresolved", unresolved.applied_members),
        ("execution", execution.applied_members),
    ):
        actual_sequences = tuple(member.apply_sequence for member in members)
        assert actual_sequences == expected_member_sequences, (
            f"{label} member apply_sequence order {actual_sequences!r} "
            f"!= constructed FI {expected_member_sequences!r}"
        )
    assert len(expected_coalescence) == len(execution.coalescence_input_operations) == len(
        unresolved.coalescence_input_operations
    )
    assert len(expected_emissions) == len(execution.emitted_operations) == len(
        unresolved.emitted_operations
    )
    coalescence_ids = [id(operation) for operation in expected_coalescence]
    emission_ids = [id(operation) for operation in expected_emissions]
    assert [id(operation) for operation in unresolved.coalescence_input_operations] == coalescence_ids
    assert [id(operation) for operation in execution.coalescence_input_operations] == coalescence_ids
    assert [id(operation) for operation in unresolved.emitted_operations] == emission_ids
    assert [id(operation) for operation in execution.emitted_operations] == emission_ids


def test_local_capture_success_does_not_shrink_unjoined_terminal_account(sparse_compiler_host):
    witness = _witness()
    receiver = _sparse_receiving_result(sparse_compiler_host, witness.capture)
    process = receiver.candidate.source_terminals[0].process_evidence
    member = process.applied_members[0]
    primary = process.emitted_operations[0]
    rop2 = copy(member.source_rop)
    rop2.op = copy(rop2.op)
    lo = rop2.op.lo
    assert lo is not None
    rop2.op.lo = replace(lo, op_id="unmatched-sibling-emission")
    sibling_op = rop2.op.lo
    sibling_member = replace(member, rop=rop2, source_rop=rop2, apply_sequence=1)
    full_members = (member, sibling_member)
    full_emissions = (primary, sibling_op)
    admission = admit_final_timeline_candidates(full_emissions, amendment_id="2013/910")
    process = replace(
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
        unjoined_emission_population=emission.FiUnjoinedEmissionPopulationResidual(
            applied_members=full_members,
            emitted_operations=full_emissions,
        ),
    )
    fi_unjoined = process.unjoined_emission_population
    receiver = _replace_process_on_receiver(receiver, process)
    neutral = ingress.adapt_finland_parent_receiving_to_core_input(receiver)
    execution = neutral.receiving_input.source_terminals[0].execution_evidence
    assert execution is not None
    assert len(execution.member_emission_relations) == 1
    _assert_unresolved_reference_custody(
        execution,
        expected_constructed_members=full_members,
        expected_coalescence=full_emissions,
        expected_emissions=full_emissions,
    )
    assert fi_unjoined.applied_members is full_members
    assert all(
        left is right
        for left, right in zip(fi_unjoined.applied_members, full_members, strict=True)
    )
    assert fi_unjoined.emitted_operations is full_emissions
    assert all(
        left is right
        for left, right in zip(fi_unjoined.emitted_operations, full_emissions, strict=True)
    )
    core_findings = _findings(execution)
    assert any(
        code is core.TimelineParentCompositionRefusalCode.PROCESS_JOIN
        and "unmatched member or emission population remains unqualified" in detail
        for code, _path, detail in core_findings
    ), core_findings
    assert _original_copy_findings(receiver, neutral)
    shrunk = emission.FiUnjoinedEmissionPopulationResidual(
        applied_members=(sibling_member,),
        emitted_operations=(sibling_op,),
    )
    object.__setattr__(process, "unjoined_emission_population", shrunk)
    bad_receiver = _replace_process_on_receiver(receiver, process)
    bad_neutral = ingress.adapt_finland_parent_receiving_to_core_input(bad_receiver)
    shrink_findings = _original_copy_findings(bad_receiver, bad_neutral)
    assert any(
        "unjoined_emission_population" in finding.path for finding in shrink_findings
    ), shrink_findings


def test_emitted_only_unmatched_operation_refuses_fi_and_core_with_full_account_retained(
    sparse_compiler_host,
):
    from lawvm.finland import sparse_emission_projection as projection
    from tests.test_fi_sparse_emission_projection import projected_receiver, replace_process

    receiver = projected_receiver(sparse_compiler_host)
    process = receiver.candidate.source_terminals[0].process_evidence
    assert process is not None
    primary = process.emitted_operations[0]
    orphan = replace(primary, op_id="emitted-only-unmatched")
    full_emissions = (primary, orphan)
    full_unjoined = emission.FiUnjoinedEmissionPopulationResidual(
        applied_members=process.applied_members,
        emitted_operations=full_emissions,
    )
    admission = admit_final_timeline_candidates(full_emissions, amendment_id="2013/910")
    process = replace(
        process,
        coalescence=replace(
            process.coalescence,
            input_items=full_emissions,
            candidates=full_emissions,
        ),
        candidate_admission=admission,
        emitted_operations=full_emissions,
        unjoined_emission_population=full_unjoined,
    )
    assert projection.check_finland_emission_projection(process)
    fi_unjoined = process.unjoined_emission_population
    fi_members = process.applied_members
    receiver = replace_process(receiver, process)
    neutral = ingress.adapt_finland_parent_receiving_to_core_input(receiver)
    execution = neutral.receiving_input.source_terminals[0].execution_evidence
    assert execution is not None
    _assert_unresolved_reference_custody(
        execution,
        expected_constructed_members=fi_members,
        expected_coalescence=full_emissions,
        expected_emissions=full_emissions,
    )
    assert fi_unjoined.emitted_operations is full_emissions
    assert all(
        left is right
        for left, right in zip(fi_unjoined.emitted_operations, full_emissions, strict=True)
    )
    assert fi_unjoined.applied_members is fi_members
    assert all(
        left is right for left, right in zip(fi_unjoined.applied_members, fi_members, strict=True)
    )
    core_findings = _findings(execution)
    assert any(
        code is core.TimelineParentCompositionRefusalCode.PROCESS_JOIN
        for code, _path, _detail in core_findings
    ), core_findings
    fi_findings = _original_copy_findings(receiver, neutral)
    assert fi_findings


def test_duplicate_emitted_operation_population_rows_refuse_with_full_account_retained(
    sparse_compiler_host,
):
    witness = _witness()
    receiver = _sparse_receiving_result(sparse_compiler_host, witness.capture)
    process = receiver.candidate.source_terminals[0].process_evidence
    primary = process.emitted_operations[0]
    duplicate_emissions = (primary, primary)
    full_unjoined = emission.FiUnjoinedEmissionPopulationResidual(
        applied_members=process.applied_members,
        emitted_operations=duplicate_emissions,
    )
    object.__setattr__(process.coalescence, "input_items", duplicate_emissions)
    object.__setattr__(process.coalescence, "candidates", duplicate_emissions)
    object.__setattr__(process, "emitted_operations", duplicate_emissions)
    object.__setattr__(process, "unjoined_emission_population", full_unjoined)
    receiver = _replace_process_on_receiver(receiver, process)
    neutral = ingress.adapt_finland_parent_receiving_to_core_input(receiver)
    execution = neutral.receiving_input.source_terminals[0].execution_evidence
    assert execution is not None
    unresolved = execution.unresolved_member_emission_population
    assert unresolved is not None
    assert unresolved.emitted_operations == duplicate_emissions
    assert len(unresolved.emitted_operations) == 2
    assert unresolved.emitted_operations[0] is unresolved.emitted_operations[1]
    assert process.unjoined_emission_population.emitted_operations == duplicate_emissions
    core_findings = _findings(execution)
    assert any(
        code is core.TimelineParentCompositionRefusalCode.PROCESS_JOIN
        and "unresolved_member_emission_population" in path
        for code, path, _detail in core_findings
    ), core_findings
    fi_findings = _original_copy_findings(receiver, neutral)
    assert fi_findings


def test_reordered_unjoined_population_rows_still_refuse(sparse_compiler_host):
    """Same-object unjoined/unresolved reorder must refuse; cardinality stays full."""

    witness = _witness()
    receiver = _sparse_receiving_result(sparse_compiler_host, witness.capture)
    process = receiver.candidate.source_terminals[0].process_evidence
    member = process.applied_members[0]
    primary = process.emitted_operations[0]
    rop2 = copy(member.source_rop)
    rop2.op = copy(rop2.op)
    lo = rop2.op.lo
    assert lo is not None
    rop2.op.lo = replace(lo, op_id="reordered-unjoined-sibling")
    sibling_op = rop2.op.lo
    sibling_member = replace(member, rop=rop2, source_rop=rop2, apply_sequence=1)
    full_members = (member, sibling_member)
    full_emissions = (primary, sibling_op)
    admission = admit_final_timeline_candidates(full_emissions, amendment_id="2013/910")
    honest_unjoined = emission.FiUnjoinedEmissionPopulationResidual(
        applied_members=full_members,
        emitted_operations=full_emissions,
    )
    process = replace(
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
        unjoined_emission_population=honest_unjoined,
    )
    assert honest_unjoined.applied_members is full_members
    assert tuple(m.apply_sequence for m in full_members) == (0, 1)
    honest_receiver = _replace_process_on_receiver(receiver, process)
    honest_neutral = ingress.adapt_finland_parent_receiving_to_core_input(honest_receiver)
    honest_execution = honest_neutral.receiving_input.source_terminals[0].execution_evidence
    assert honest_execution is not None
    _assert_unresolved_reference_custody(
        honest_execution,
        expected_constructed_members=full_members,
        expected_coalescence=full_emissions,
        expected_emissions=full_emissions,
    )

    reordered_members = (sibling_member, member)
    assert reordered_members[0] is sibling_member and reordered_members[1] is member
    assert reordered_members[0] is not member
    reordered_unjoined = emission.FiUnjoinedEmissionPopulationResidual(
        applied_members=reordered_members,
        emitted_operations=full_emissions,
    )
    assert all(
        left is right
        for left, right in zip(reordered_unjoined.applied_members, reordered_members, strict=True)
    )
    # Constructor equality waist forbids order-only unjoined divergence; mutate
    # after the honest process is built so the original-copy order check sees it.
    fi_hostile = replace(process)
    object.__setattr__(fi_hostile, "unjoined_emission_population", reordered_unjoined)
    fi_receiver = _replace_process_on_receiver(receiver, fi_hostile)
    fi_neutral = ingress.adapt_finland_parent_receiving_to_core_input(fi_receiver)
    fi_findings = _original_copy_findings(fi_receiver, fi_neutral)
    assert any(
        finding.code is ingress.FinlandParentReceivingFindingCode.SOURCE_PROCESS_JOIN
        and "unjoined_emission_population.applied_members" in finding.path
        and "proposed reference population changed original order" in finding.detail
        for finding in fi_findings
    ), fi_findings

    unresolved = honest_execution.unresolved_member_emission_population
    assert unresolved is not None
    reversed_unresolved = replace(
        unresolved,
        applied_members=tuple(reversed(unresolved.applied_members)),
    )
    assert all(
        left is right
        for left, right in zip(
            reversed_unresolved.applied_members,
            tuple(reversed(honest_execution.applied_members)),
            strict=True,
        )
    )
    assert reversed_unresolved.applied_members[0] is honest_execution.applied_members[1]
    core_hostile = replace(
        honest_execution,
        unresolved_member_emission_population=reversed_unresolved,
    )
    core_findings = _findings(core_hostile)
    assert any(
        code is core.TimelineParentCompositionRefusalCode.PROCESS_JOIN
        and path.endswith("unresolved_member_emission_population.applied_members")
        and "unresolved account must retain the full original applied-member population" in detail
        for code, path, detail in core_findings
    ), core_findings


@pytest.mark.parametrize(
    "variant",
    ["legacy_direct_final", "direct_candidate_as_emitted"],
)
def test_crossed_fi_core_direct_projected_variants_refuse_at_original_copy_and_core(
    sparse_compiler_host,
    variant,
):
    """Direct vs projected relation mismatch must refuse at FI copy and Core."""

    from tests.test_fi_sparse_emission_projection import projected_receiver

    receiver = projected_receiver(sparse_compiler_host)
    honest_neutral = ingress.adapt_finland_parent_receiving_to_core_input(receiver)
    assert _original_copy_findings(receiver, honest_neutral) == ()
    honest_execution = honest_neutral.receiving_input.source_terminals[0].execution_evidence
    assert honest_execution is not None
    assert _findings(honest_execution) == []
    relation = honest_execution.member_emission_relations[0]
    assert type(relation) is core.TimelineParentProjectedSparseMemberEmissionRelation
    assert relation.original_candidate is not relation.final_operation

    if variant == "legacy_direct_final":
        crossed = core.TimelineParentMemberEmissionRelation(
            member=relation.member,
            emitted_operation=relation.final_operation,
            payload_correspondence=relation.payload_correspondence,
            storage_root_prefix=relation.storage_root_prefix,
        )
    else:
        crossed = core.TimelineParentMemberEmissionRelation(
            member=relation.member,
            emitted_operation=relation.original_candidate,
            payload_correspondence=relation.payload_correspondence,
            storage_root_prefix=relation.storage_root_prefix,
        )

    forged_execution = replace(
        honest_execution,
        member_emission_relations=(crossed,),
    )
    core_findings = _findings(forged_execution)
    assert any(
        code is core.TimelineParentCompositionRefusalCode.PROCESS_JOIN
        and (
            "emitted_operation" in path
            or "coalescence" in path
            or "coalescence" in detail
            or "transport" in path
            or "payload_correspondence" in path
        )
        for code, path, detail in core_findings
    ), core_findings

    neutral_input = honest_neutral.receiving_input
    terminal = neutral_input.source_terminals[0]
    forged_terminal = replace_parent_process_terminal(terminal, execution_evidence=forged_execution)
    forged_neutral = replace(
        honest_neutral,
        receiving_input=replace(
            neutral_input,
            source_terminals=(forged_terminal, *neutral_input.source_terminals[1:]),
        ),
        source_bindings=(
            replace(honest_neutral.source_bindings[0], neutral_terminal=forged_terminal),
            *honest_neutral.source_bindings[1:],
        ),
    )
    fi_findings = _original_copy_findings(receiver, forged_neutral)
    assert any(
        finding.code is ingress.FinlandParentReceivingFindingCode.SOURCE_PROCESS_JOIN
        and (
            "member_emission" in finding.path
            or "emission_bindings" in finding.path
            or "projection.pairs" in finding.path
        )
        for finding in fi_findings
    ), fi_findings


def test_census_classifies_2025_827_as_excluded_no_process_without_invented_execution():
    terminals = _load_population_disposition_census_terminals()
    row = next(terminal for terminal in terminals if terminal.get("source") == "2025/827")
    assert _classify_population_disposition_terminal(row) == "excluded_no_process"
    assert row["kind"] == "unresolved"
    assert row["process"] is False
    assert row["execution"] is False
    assert "members" not in row
    assert "execution_evidence" not in row


def test_population_disposition_census_binds_twenty_retain_proposal_members():
    path, payload = _load_population_disposition_census_payload()
    terminals = payload["terminals"]
    selected = _select_population_disposition_proposal_members(terminals)
    assert len(selected) == 20, (path, len(selected), [_proposal_member_key(row) for row in selected])
    keys = [_proposal_member_key(row) for row in selected]
    assert len(set(keys)) == 20
    for row in selected:
        assert row["disposition"] == "retain"
        assert _PROPOSAL_RELATION_SPECIES in row["relation_species"]
        assert int(row["sparse_captures"] or 0) >= 1
        assert row["source"]
        assert row["target_path"]
        assert row["member"] is row["terminal"]["members"][row["member_index"]]


def test_population_disposition_census_retains_full_terminal_accounts_for_proposal_sources():
    _path, payload = _load_population_disposition_census_payload()
    terminals = payload["terminals"]
    selected = _select_population_disposition_proposal_members(terminals)
    contributing_sources = {row["source"] for row in selected}
    assert contributing_sources
    for terminal in terminals:
        source = terminal.get("source")
        if source not in contributing_sources:
            continue
        missing = _TERMINAL_ACCOUNT_KEYS - set(terminal)
        assert not missing, (source, sorted(missing))
        members = terminal["members"]
        assert isinstance(members, list) and members
        proposal_indexes = {
            row["member_index"]
            for row in selected
            if row["source"] == source and row["terminal_index"] == terminal.get("index")
        }
        assert proposal_indexes
        assert proposal_indexes <= set(range(len(members)))
        # Local sparse proposal rows must not shrink the packed terminal account.
        assert len(members) >= len(proposal_indexes)
        for member_index, raw_member in enumerate(members):
            assert isinstance(raw_member, dict)
            member: dict = raw_member
            assert "target" in member
            if member_index not in proposal_indexes:
                assert not _is_population_disposition_proposal_member(member)


def test_population_disposition_census_labels_motivating_controls():
    _path, payload = _load_population_disposition_census_payload()
    motivating = payload.get("motivating_members")
    assert isinstance(motivating, list) and len(motivating) == 3
    assert all(isinstance(entry, dict) for entry in motivating)
    motivating_rows: list[dict] = [entry for entry in motivating if isinstance(entry, dict)]
    by_source = [entry.get("source") for entry in motivating_rows]
    assert by_source.count("2013/910") == 2
    assert by_source.count("2013/1193") == 1
    selected = _select_population_disposition_proposal_members(payload["terminals"])
    motivating_keys = {_motivating_member_key(entry) for entry in motivating_rows}
    labeled = 0
    for row in selected:
        key = (row["source"], tuple(tuple(level) for level in (row["target_path"] or ())))
        if key in motivating_keys:
            row["motivating_control"] = True
            labeled += 1
            assert row["disposition"] == "retain"
    assert labeled == 3
    assert motivating_keys <= {
        (row["source"], tuple(tuple(level) for level in (row["target_path"] or ())))
        for row in selected
    }


def test_population_disposition_census_excluded_no_process_row_in_disposition_table():
    _path, payload = _load_population_disposition_census_payload()
    terminals = payload["terminals"]
    row = next(terminal for terminal in terminals if terminal.get("source") == "2025/827")
    disposition = _classify_population_disposition_terminal(row)
    assert disposition == "excluded_no_process"
    assert row["kind"] == "unresolved"
    assert row["process"] is False
    assert row["execution"] is False
    assert "members" not in row
    assert "execution_evidence" not in row
    # Parent-level refuse pin for 2011/587 is referenced only; not a proposal row.
    selected = _select_population_disposition_proposal_members(terminals)
    assert all(item["source"] != "2025/827" for item in selected)


def test_population_disposition_census_marks_evidence_unavailable_gaps():
    path, payload = _load_population_disposition_census_payload()
    terminals = payload["terminals"]
    sources = {terminal.get("source") for terminal in terminals}
    assert "2020/85" not in sources
    assert "2010/76" not in sources
    for historical in ("2014/1057", "2017/411", "2018/1197", "2021/674"):
        assert historical not in sources

    table = list(_EVIDENCE_UNAVAILABLE_GAPS)
    parent_gap = next(
        gap for gap in table if gap["gap"] == "parent_2010_76_complete_ordered_six_terminal_set"
    )
    assert parent_gap["status"] == "evidence_unavailable"
    assert parent_gap["known_selected"] == ("2010/76", "2020/85")
    assert parent_gap["historical_pre_land_controls"] == (
        "2014/1057",
        "2017/411",
        "2018/1197",
        "2021/674",
    )
    assert parent_gap["remaining_sibling_ids"] == "evidence_unavailable"
    for gap in table:
        assert gap["status"] == "evidence_unavailable"

    # Packed or full payload may carry artifact digest metadata; neither
    # supplies a frozen corpus/archive snapshot digest.
    assert payload.get("corpus_archive_snapshot_digest") in (None, "evidence_unavailable")
    if path.name == "native_tip_impl_final_remeasure.json":
        assert path.is_file()
    elif "artifact_sha256" in payload:
        assert payload["artifact_sha256"] == _CENSUS_ARTIFACT_SHA256


def _sparse_recovery_landed_export_member(
    *,
    preserve_sparse_profile: bool = False,
) -> tuple[AppliedGroupMemberEvidence, str]:
    """Expression-marker sparse member with a proved landed recovery receipt."""

    from lawvm.core.parse_witness import ParseWitness
    from lawvm.core.recovery_kind import RecoveryKind

    member = _witness(expression_markers=True).capture.applied_member
    recovery = RecoveryKind.SUBSECTION_REPLACE_OMISSION_MERGE_FALLBACK.value
    rop = member.rop
    lo = rop.op.lo
    assert lo is not None
    if not preserve_sparse_profile:
        witness_rule = EXPRESSION_PAYLOAD_OPERATION_STRUCTURE_PROJECTION_RULE_ID
        rop.op.lo = replace(lo, parse_witness=ParseWitness(rule_id=witness_rule))
    else:
        assert lo.witness_rule_id == EXPRESSION_PAYLOAD_OPERATION_STRUCTURE_PROJECTION_RULE_ID
        assert ingress.finland_parent_unassigned_sparse_subsection_member_emission_profile_supported(
            rop
        )
        assert ingress.finland_parent_unassigned_sparse_subsection_member_emission_profile_supported(
            member.source_rop
        )
    write_receipt = member.write_receipt
    assert write_receipt is not None
    member = replace(
        member,
        rop=rop,
        source_rop=rop,
        write_receipt=replace(write_receipt, recovery_rule_ids=(recovery,)),
    )
    return member, recovery


def test_sparse_preserve_predicate_holds_on_expression_marker_witness() -> None:
    """The bounded preserve branch precondition holds on the sparse unit witness."""

    member = _witness(expression_markers=True).capture.applied_member
    assert ingress.finland_parent_unassigned_sparse_subsection_member_emission_profile_supported(
        member.rop
    )
    assert ingress.finland_parent_unassigned_sparse_subsection_member_emission_profile_supported(
        member.source_rop
    )


def test_landed_recovery_export_carries_recovery_in_provenance() -> None:
    """Recovery exports retain the recovery id in provenance with no execution grant."""

    from lawvm.finland.replay_history_emission import emit_landed_recovery_timeline_ops
    import datetime as dt

    member, recovery = _sparse_recovery_landed_export_member()
    rop = member.rop
    rows: list[LegalOperation] = []
    emit_landed_recovery_timeline_ops(
        [rop],
        (member,),
        rows,
        "2013/910",
        "Sparse recovery provenance",
        None,
        dt.date(2014, 1, 1),
        path_hint=(("chapter", "17"), ("section", "6")),
    )
    assert len(rows) == 1
    assert recovery in rows[0].provenance_tags
    assert rows[0].execution_authorization is None


def test_landed_recovery_preserves_normalized_witness_when_sparse_profile_supported() -> None:
    """When preserve is true, exported witness stays the normalized LO; recovery is provenance-only."""

    from lawvm.finland.replay_history_emission import emit_landed_recovery_timeline_ops
    import datetime as dt

    member, recovery = _sparse_recovery_landed_export_member(preserve_sparse_profile=True)
    rop = member.rop
    normalized_lo = rop.op.lo
    assert normalized_lo is not None
    assert normalized_lo.witness_rule_id is not None
    rows: list[LegalOperation] = []
    emit_landed_recovery_timeline_ops(
        [rop],
        (member,),
        rows,
        "2013/910",
        "Sparse preserve export",
        None,
        dt.date(2014, 1, 1),
        path_hint=(("chapter", "17"), ("section", "6")),
    )
    assert len(rows) == 1
    assert rows[0].witness_rule_id == normalized_lo.witness_rule_id
    assert rows[0].witness_rule_id != recovery
    assert recovery in rows[0].provenance_tags
    assert rows[0].execution_authorization is None


def test_landed_recovery_uses_recovery_witness_when_sparse_profile_unsupported() -> None:
    """When preserve is false, witness_rule_id follows recovery; provenance still carries it."""

    from lawvm.finland.replay_history_emission import emit_landed_recovery_timeline_ops
    import datetime as dt

    member, recovery = _sparse_recovery_landed_export_member(preserve_sparse_profile=False)
    rop = replace(member.rop, move_clause_target_chapter="99")
    member = replace(member, rop=rop, source_rop=rop)
    rows: list[LegalOperation] = []
    emit_landed_recovery_timeline_ops(
        [rop],
        (member,),
        rows,
        "2013/910",
        "Sparse preserve control",
        None,
        dt.date(2014, 1, 1),
        path_hint=(("chapter", "17"), ("section", "6")),
    )
    assert len(rows) == 1
    assert rows[0].witness_rule_id == recovery
    assert recovery in rows[0].provenance_tags


def test_granular_exact_descendant_preserves_normalized_witness_when_sparse_profile_supported() -> None:
    """Granular exact-descendant export keeps the normalized witness when preserve holds."""

    from lawvm.finland.replay_history_emission import emit_granular_subsection_timeline_ops
    from lawvm.finland.statute import ReplayState
    import datetime as dt

    from lawvm.core.compile_result import SourcePathology

    member, recovery = _sparse_recovery_landed_export_member(preserve_sparse_profile=True)
    rop = member.rop
    normalized_lo = rop.op.lo
    assert normalized_lo is not None
    assert normalized_lo.witness_rule_id is not None
    tree_after = member.full_tree_after
    assert tree_after is not None
    state = ReplayState(ir=tree_after)
    rows: list[LegalOperation] = []
    pathologies: list[SourcePathology] = []
    emit_granular_subsection_timeline_ops(
        state,
        [rop],
        rows,
        "2013/910",
        "Sparse granular preserve",
        None,
        dt.date(2014, 1, 1),
        (member,),
        source_pathologies_out=pathologies,
    )
    assert rows
    assert rows[0].witness_rule_id == normalized_lo.witness_rule_id
    assert rows[0].witness_rule_id != recovery
    assert recovery in rows[0].provenance_tags
    assert rows[0].execution_authorization is None


def test_granular_exact_descendant_recovery_carries_recovery_in_provenance() -> None:
    """Granular exact-descendant export applies the same recovery provenance branch."""

    from lawvm.finland.replay_history_emission import emit_granular_subsection_timeline_ops
    from lawvm.finland.statute import ReplayState
    from lawvm.core.compile_result import SourcePathology
    import datetime as dt

    member, recovery = _sparse_recovery_landed_export_member(preserve_sparse_profile=False)
    rop = member.rop
    tree_after = member.full_tree_after
    assert tree_after is not None
    state = ReplayState(ir=tree_after)
    rows: list[LegalOperation] = []
    pathologies: list[SourcePathology] = []
    emit_granular_subsection_timeline_ops(
        state,
        [rop],
        rows,
        "2013/910",
        "Sparse granular recovery",
        None,
        dt.date(2014, 1, 1),
        (member,),
        source_pathologies_out=pathologies,
    )
    assert rows
    assert recovery in rows[0].provenance_tags
    assert rows[0].execution_authorization is None
