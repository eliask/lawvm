"""Core-only falsifiers for the neutral sparse projection carriers."""
from tests.test_parent_process_terminal_edits import (
    make_parent_process_terminal,
    replace_parent_process_terminal,
)


from dataclasses import fields, replace
import inspect

from lawvm.core import timeline_results as core
from lawvm.core.frozen_values import FrozenDict
from lawvm.core.ir import IRNode, LegalAddress, LegalOperation
from lawvm.core.promotion_chain_carriers.state_snapshot import ImmutableIRStateSnapshot
from lawvm.core.semantic_types import IRNodeKind, StructuralAction


def _target() -> LegalAddress:
    return LegalAddress(path=(("section", "1"),))


def _operations() -> tuple[LegalOperation, LegalOperation, core.TimelineProjectedSparseNodeDelta]:
    before_payload = IRNode(
        kind=IRNodeKind.SUBSECTION,
        label="1",
        text="unchanged",
        attrs={"kept": "yes", "removed": {"nested": [1, 2]}},
    )
    after_payload = IRNode(
        kind=IRNodeKind.SUBSECTION,
        label="1",
        text="unchanged",
        attrs={"kept": "yes"},
    )
    delta = core.TimelineProjectedSparseNodeDelta(
        before_node=before_payload,
        after_node=after_payload,
        removed_attributes=(
            core.TimelineProjectedSparseAttributeRemoval(
                name="removed",
                original_value=before_payload.attrs["removed"],
            ),
        ),
    )
    candidate = LegalOperation(
        op_id="candidate",
        sequence=1,
        action=StructuralAction.REPLACE,
        target=_target(),
        payload=before_payload,
        provenance_tags=("candidate",),
    )
    final = replace(
        candidate,
        payload=after_payload,
        provenance_tags=("final",),
    )
    return candidate, final, delta


def test_recursive_delta_is_structural_and_accounts_nested_children() -> None:
    before_child = IRNode(
        kind=IRNodeKind.SUBSECTION,
        label="1",
        text="child",
        attrs={"drop": "child-value"},
    )
    after_child = IRNode(
        kind=IRNodeKind.SUBSECTION,
        label="1",
        text="child",
        attrs={},
    )
    before_root = IRNode(
        kind=IRNodeKind.SECTION,
        label="1",
        attrs={"drop": "root-value"},
        children=(before_child,),
    )
    after_root = IRNode(
        kind=IRNodeKind.SECTION,
        label="1",
        attrs={},
        children=(after_child,),
    )
    delta = core.TimelineProjectedSparseNodeDelta(
        before_node=before_root,
        after_node=after_root,
        removed_attributes=(
            core.TimelineProjectedSparseAttributeRemoval(
                name="drop",
                original_value="root-value",
            ),
        ),
        child_deltas=(
            core.TimelineProjectedSparseNodeDelta(
                before_node=before_child,
                after_node=after_child,
                removed_attributes=(
                    core.TimelineProjectedSparseAttributeRemoval(
                        name="drop",
                        original_value="child-value",
                    ),
                ),
            ),
        ),
    )

    assert core.check_timeline_projected_sparse_node_delta(delta) == (True, "")


def test_delta_checker_rejects_copied_child_endpoint_and_non_removal_change() -> None:
    before_child = IRNode(kind=IRNodeKind.SUBSECTION, label="1", text="same")
    after_child = IRNode(kind=IRNodeKind.SUBSECTION, label="1", text="same")
    before_root = IRNode(
        kind=IRNodeKind.SECTION,
        label="1",
        children=(before_child,),
    )
    after_root = IRNode(
        kind=IRNodeKind.SECTION,
        label="1",
        children=(after_child,),
    )
    copied_before_child = replace(before_child)
    copied_endpoint_delta = core.TimelineProjectedSparseNodeDelta(
        before_node=before_root,
        after_node=after_root,
        child_deltas=(
            core.TimelineProjectedSparseNodeDelta(
                before_node=copied_before_child,
                after_node=after_child,
            ),
        ),
    )
    assert core.check_timeline_projected_sparse_node_delta(copied_endpoint_delta)[0] is False

    changed_after_root = replace(after_root, attrs={"invented": "state"})
    changed_delta = core.TimelineProjectedSparseNodeDelta(
        before_node=before_root,
        after_node=changed_after_root,
        child_deltas=(
            core.TimelineProjectedSparseNodeDelta(
                before_node=before_child,
                after_node=after_child,
            ),
        ),
    )
    assert core.check_timeline_projected_sparse_node_delta(changed_delta)[0] is False


def test_removed_attribute_value_is_owned_immutably() -> None:
    mutable = {"nested": ["before"]}
    removal = core.TimelineProjectedSparseAttributeRemoval(
        name="removed",
        original_value=mutable,
    )
    mutable["nested"].append("after")

    assert type(removal.original_value) is FrozenDict
    assert removal.original_value["nested"] == ("before",)


def test_projected_sparse_pair_fixed_fields_cover_legal_operation() -> None:
    """Future LegalOperation compare fields must not become silently unchecked."""

    expected = frozenset(
        field.name
        for field in fields(LegalOperation)
        if field.compare and field.name not in {"payload", "provenance_tags"}
    )
    assert expected == core._PROJECTED_SPARSE_PAIR_FIXED_OPERATION_FIELD_NAMES
    agree_source = inspect.getsource(core._projected_sparse_fixed_operation_fields_agree)
    holds_source = inspect.getsource(core._projected_sparse_operation_pair_holds)
    for name in sorted(core._PROJECTED_SPARSE_PAIR_FIXED_OPERATION_FIELD_NAMES):
        assert f".{name}" in agree_source or f".{name}" in holds_source


def test_pair_checker_rejects_missing_delta_foreign_endpoints_and_rider_change() -> None:
    candidate, final, delta = _operations()
    assert candidate.payload is not None
    assert final.payload is not None
    valid = core.TimelineProjectedSparseOperationPair(
        candidate_operation=candidate,
        final_operation=final,
        payload_delta=delta,
        provenance_before=("candidate",),
        provenance_after=("final",),
    )
    assert core._projected_sparse_operation_pair_holds(valid) == (True, "")

    missing_delta = replace(valid, payload_delta=None)
    assert core._projected_sparse_operation_pair_holds(missing_delta)[0] is False

    copied_candidate = replace(candidate, payload=replace(candidate.payload))
    foreign_endpoints = replace(
        valid,
        candidate_operation=copied_candidate,
    )
    assert core._projected_sparse_operation_pair_holds(foreign_endpoints)[0] is False

    changed_rider = replace(final, sequence=2)
    changed_pair = replace(valid, final_operation=changed_rider)
    assert core._projected_sparse_operation_pair_holds(changed_pair)[0] is False


def test_account_constructor_retains_malformed_pair_and_region_for_checker() -> None:
    candidate, final, delta = _operations()
    assert candidate.payload is not None
    assert final.payload is not None
    pair = core.TimelineProjectedSparseOperationPair(
        candidate_operation=candidate,
        final_operation=final,
        payload_delta=delta,
        provenance_before=("candidate",),
        provenance_after=("final",),
    )
    foreign_pair = replace(pair)
    state = IRNode(
        kind=IRNodeKind.BODY,
        children=(IRNode(kind=IRNodeKind.SECTION, label="1", children=(final.payload,)),),
    )
    region = core.TimelineParentProjectedSparseTargetRegion(
        operation_pair=foreign_pair,
        storage_path=(("section", "1"), ("subsection", "1")),
        before_node=candidate.payload,
        attempted_node=candidate.payload,
        returned_node=final.payload,
    )
    account = core.TimelineParentProjectedSparseProcessAccount(
        before_apply_state=ImmutableIRStateSnapshot(exclusively_owned_root=state),
        before_apply_revision=0,
        attempted_state=ImmutableIRStateSnapshot(exclusively_owned_root=state),
        attempted_revision=1,
        returned_state=ImmutableIRStateSnapshot(exclusively_owned_root=state),
        returned_revision=2,
        pairs=(pair,),
        target_regions=(region,),
    )

    # Shape carriers retain foreign references; the independent process
    # checker, not construction, owns the refusal decision.
    assert account.target_regions[0].operation_pair is foreign_pair


def test_identity_only_process_account_retains_direct_population_without_regions() -> None:
    """Identity sanitizer pairs remain direct evidence, not projected regions."""

    root = IRNode(kind=IRNodeKind.BODY)
    snapshot = ImmutableIRStateSnapshot(exclusively_owned_root=root)
    operation = LegalOperation(
        op_id="identity",
        sequence=1,
        action=StructuralAction.REPLACE,
        target=_target(),
    )
    pair = core.TimelineProjectedSparseOperationPair(
        candidate_operation=operation,
        final_operation=operation,
        payload_delta=None,
        provenance_before=operation.provenance_tags,
        provenance_after=operation.provenance_tags,
    )
    account = core.TimelineParentProjectedSparseProcessAccount(
        before_apply_state=snapshot,
        before_apply_revision=0,
        attempted_state=snapshot,
        attempted_revision=0,
        returned_state=snapshot,
        returned_revision=0,
        pairs=(pair,),
        target_regions=(),
    )
    execution = core.TimelineParentProcessExecutionEvidence(
        resolved_source_operations=(),
        applied_members=(),
        coalescence_input_operations=(operation,),
        coalesced_candidate_operations=(operation,),
        admission_input_operations=(operation,),
        admission_accepted_operations=(operation,),
        admission_rejections=(),
        emitted_operations=(operation,),
        member_emission_relations=(),
        projected_sparse_process_account=account,
    )
    terminal = make_parent_process_terminal(
        source_work_id="identity",
        order_index=0,
        terminal_kind=core.TimelineParentOrdinaryProcessTerminal,
        source_formula_request_present=False,
        input_state=snapshot,
        input_revision=0,
        returned_state=snapshot,
        returned_revision=0,
        process_evidence_present=True,
        process_initial_state=snapshot,
        process_before_apply_state=snapshot,
        process_before_apply_revision=0,
        process_attempted_state=snapshot,
        process_attempted_revision=0,
        process_returned_state=snapshot,
        process_returned_revision=0,
        expected_source_wave=None,
        checked_wave_evidence=None,
        operations=(operation,),
        write_receipts=(),
        temporal_events=(),
        migration_events=(),
        rollback_present=False,
        execution_evidence=execution,
    )
    refusals: list[tuple[object, str, str]] = []
    core._check_projected_sparse_process_account(
        account,
        execution,
        terminal,
        path="identity",
        refuse=lambda code, path, detail: refusals.append((code, path, detail)),
    )
    assert refusals == []


def test_process_account_rechecks_foreign_admission_and_rejected_pair_population() -> None:
    """Account checks retain the original coalescence→admission occurrence join."""

    root = IRNode(kind=IRNodeKind.BODY)
    snapshot = ImmutableIRStateSnapshot(exclusively_owned_root=root)
    operation = LegalOperation(
        op_id="identity",
        sequence=1,
        action=StructuralAction.REPLACE,
        target=_target(),
    )
    pair = core.TimelineProjectedSparseOperationPair(
        candidate_operation=operation,
        final_operation=operation,
        payload_delta=None,
        provenance_before=operation.provenance_tags,
        provenance_after=operation.provenance_tags,
    )
    account = core.TimelineParentProjectedSparseProcessAccount(
        before_apply_state=snapshot,
        before_apply_revision=0,
        attempted_state=snapshot,
        attempted_revision=0,
        returned_state=snapshot,
        returned_revision=0,
        pairs=(pair,),
        target_regions=(),
    )
    execution = core.TimelineParentProcessExecutionEvidence(
        resolved_source_operations=(),
        applied_members=(),
        coalescence_input_operations=(operation,),
        coalesced_candidate_operations=(operation,),
        admission_input_operations=(operation,),
        admission_accepted_operations=(operation,),
        admission_rejections=(),
        emitted_operations=(operation,),
        member_emission_relations=(),
        projected_sparse_process_account=account,
    )
    terminal = make_parent_process_terminal(
        source_work_id="identity",
        order_index=0,
        terminal_kind=core.TimelineParentOrdinaryProcessTerminal,
        source_formula_request_present=False,
        input_state=snapshot,
        input_revision=0,
        returned_state=snapshot,
        returned_revision=0,
        process_evidence_present=True,
        process_initial_state=snapshot,
        process_before_apply_state=snapshot,
        process_before_apply_revision=0,
        process_attempted_state=snapshot,
        process_attempted_revision=0,
        process_returned_state=snapshot,
        process_returned_revision=0,
        expected_source_wave=None,
        checked_wave_evidence=None,
        operations=(operation,),
        write_receipts=(),
        temporal_events=(),
        migration_events=(),
        rollback_present=False,
        execution_evidence=execution,
    )

    foreign_accepted = replace(operation)
    foreign_pair = replace(
        pair,
        candidate_operation=foreign_accepted,
        final_operation=foreign_accepted,
    )
    foreign_account = replace(account, pairs=(foreign_pair,))
    foreign_execution = replace(
        execution,
        admission_accepted_operations=(foreign_accepted,),
        emitted_operations=(foreign_accepted,),
        projected_sparse_process_account=foreign_account,
    )
    foreign_terminal = replace_parent_process_terminal(
        terminal,
        operations=(foreign_accepted,),
        execution_evidence=foreign_execution,
    )
    foreign_refusals: list[tuple[object, str, str]] = []
    core._check_projected_sparse_process_account(
        foreign_account,
        foreign_execution,
        foreign_terminal,
        path="identity",
        refuse=lambda code, path, detail: foreign_refusals.append((code, path, detail)),
    )
    assert any(
        path.endswith("projection.population.accepted[0]")
        for _code, path, _detail in foreign_refusals
    )

    rejected = replace(operation, op_id="rejected")
    rejected_pair = replace(
        pair,
        candidate_operation=rejected,
        final_operation=rejected,
        provenance_before=rejected.provenance_tags,
        provenance_after=rejected.provenance_tags,
    )
    rejected_account = replace(account, pairs=(rejected_pair,))
    rejection = core.TimelineParentCandidateRejection(
        candidate_position=0,
        reason_code="hostile",
        operation=rejected,
    )
    rejected_execution = replace(
        execution,
        coalescence_input_operations=(rejected, operation),
        coalesced_candidate_operations=(rejected, operation),
        admission_input_operations=(rejected, operation),
        admission_accepted_operations=(operation,),
        admission_rejections=(rejection,),
        emitted_operations=(rejected,),
        projected_sparse_process_account=rejected_account,
    )
    rejected_terminal = replace_parent_process_terminal(
        terminal,
        operations=(rejected,),
        execution_evidence=rejected_execution,
    )
    rejected_refusals: list[tuple[object, str, str]] = []
    core._check_projected_sparse_process_account(
        rejected_account,
        rejected_execution,
        rejected_terminal,
        path="identity",
        refuse=lambda code, path, detail: rejected_refusals.append((code, path, detail)),
    )
    assert any(
        path.endswith("projection.pairs.rejections[0]")
        for _code, path, _detail in rejected_refusals
    )
