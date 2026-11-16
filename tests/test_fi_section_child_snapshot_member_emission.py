"""Derivative child-snapshot emissions under a whole-section member relation."""

from __future__ import annotations

import dataclasses

import pytest

from lawvm.core import timeline_results as core
from lawvm.core.ir import IRNode, LegalAddress, LegalOperation, OperationSource
from lawvm.core.observed_write_audit import build_observed_write_audit
from lawvm.core.payload_elaboration import PayloadCompletenessWitness
from lawvm.core.promotion_chain_carriers.state_snapshot import ImmutableIRStateSnapshot
from lawvm.core.semantic_types import IRNodeKind, StructuralAction
from lawvm.core.write_receipt import WriteReceipt


_SECTION_TARGET = (("chapter", "1"), ("section", "3a"))
_CHILD_TARGET = _SECTION_TARGET + (("subsection", "1"),)
_COMPLETE = PayloadCompletenessWitness(
    kind="complete",
    reasons=("synthetic_uncovered_section_replace",),
    tail_policy="replace_if_target_scope_requires",
)


def _subsection(label: str, text: str) -> IRNode:
    return IRNode(kind=IRNodeKind.SUBSECTION, label=label, text=text)


def _section(subsection: IRNode) -> IRNode:
    return IRNode(kind=IRNodeKind.SECTION, label="3a", text="", children=(subsection,))


def _body(section: IRNode) -> IRNode:
    return IRNode(
        kind=IRNodeKind.BODY,
        children=(
            IRNode(kind=IRNodeKind.CHAPTER, label="1", children=(section,)),
        ),
    )


def _source() -> OperationSource:
    return OperationSource(
        statute_id="2099/3",
        effective="2099-01-01",
        raw_text="muutetaan 3 a §",
    )


def _operation(
    *,
    op_id: str,
    target: tuple[tuple[str, str], ...],
    payload: IRNode,
    action: StructuralAction,
    witness_rule_id: str | None,
) -> LegalOperation:
    return LegalOperation(
        op_id=op_id,
        sequence=0,
        action=action,
        target=LegalAddress(path=target),
        payload=payload,
        source=_source(),
        witness_rule_id=witness_rule_id,
        snapshot_ownership="complete_subtree",
    )


def _execution(
    *,
    child_payload: IRNode | None = None,
    child_witness: str | None = None,
    parent_witness: str = "fi.recovery.uncovered_body",
    correspondence_parent_witness: str | None = None,
    child_action: StructuralAction = StructuralAction.REPLACE,
):
    before_child = _subsection("1", "Vanha")
    after_child = _subsection("1", "Uusi")
    before_tree = _body(_section(before_child))
    after_tree = _body(_section(after_child))
    parent = _operation(
        op_id="uncovered_replace_3a",
        target=_SECTION_TARGET,
        payload=_section(after_child),
        action=StructuralAction.REPLACE,
        witness_rule_id=parent_witness,
    )
    child = _operation(
        op_id="snapshot_subsection_1_from_section_3a",
        target=_CHILD_TARGET,
        payload=after_child if child_payload is None else child_payload,
        action=child_action,
        witness_rule_id=child_witness,
    )
    receipt = WriteReceipt(
        op_id=parent.op_id,
        helper="fi.apply.resolved_op_write",
        action="replace",
        bound_target_path=_SECTION_TARGET,
        landed_primary_path=_SECTION_TARGET,
        replaced_paths=(_SECTION_TARGET,),
    )
    audit = build_observed_write_audit(before_tree, after_tree, receipt)
    state = core.TimelineParentAppliedPathState(
        path=_SECTION_TARGET,
        before_node=_section(before_child),
        after_node=_section(after_child),
    )
    member = core.TimelineParentAppliedMemberEvidence(
        source_operation=parent,
        normalized_operation=parent,
        disposition="APPLIED",
        write_receipt=receipt,
        write_audit=audit,
        boundary_disposition="clear",
        boundary_diagnostic_code="",
        out_of_scope_paths=(),
        path_states=(state,),
        exact_target_state=state,
        migration_events=(),
        apply_sequence=0,
        process_before_revision=0,
        process_after_revision=1,
        full_tree_before=ImmutableIRStateSnapshot(exclusively_owned_root=before_tree),
        full_tree_after=ImmutableIRStateSnapshot(exclusively_owned_root=after_tree),
    )
    derivative = core.TimelineParentDerivativeChildSnapshotEmission(
        emitted_operation=child,
        correspondence=core.ExactSectionChildSnapshotCorrespondence(
            parent_path=_SECTION_TARGET,
            child_path=_CHILD_TARGET,
            payload_completeness=_COMPLETE,
            parent_witness_rule_id=(
                parent_witness
                if correspondence_parent_witness is None
                else correspondence_parent_witness
            ),
        ),
    )
    relation = core.TimelineParentMemberEmissionRelation(
        member=member,
        emitted_operation=parent,
        payload_correspondence=core.ExactSectionPayloadCorrespondence(
            payload_completeness=_COMPLETE,
        ),
        storage_root_prefix=(),
        derivative_child_snapshots=(derivative,),
    )
    return core.TimelineParentProcessExecutionEvidence(
        resolved_source_operations=(parent,),
        applied_members=(member,),
        coalescence_input_operations=(parent, child),
        coalesced_candidate_operations=(parent, child),
        admission_input_operations=(parent, child),
        admission_accepted_operations=(parent, child),
        admission_rejections=(),
        emitted_operations=(parent, child),
        member_emission_relations=(relation,),
    )


def _findings(execution) -> list[tuple[str, str, str]]:
    findings: list[tuple[str, str, str]] = []
    core.check_timeline_parent_member_emission_relations(
        execution,
        path="execution",
        refuse=lambda code, path, detail: findings.append(
            (code.value, path, detail)
        ),
    )
    return findings


def test_derivative_child_snapshot_relation_is_accepted() -> None:
    assert _findings(_execution()) == []


def test_derivative_child_snapshot_payload_mismatch_is_refused() -> None:
    findings = _findings(_execution(child_payload=_subsection("1", "Väärä")))
    assert any(
        "child snapshot emitted payload is not the landed child" in detail
        for _code, _path, detail in findings
    )


def test_derivative_child_snapshot_independent_witness_is_refused() -> None:
    findings = _findings(_execution(child_witness="fi.independent_snapshot"))
    assert any(
        "witness_rule_id changed without a proved transport rule" in detail
        for _code, _path, detail in findings
    )


def test_derivative_child_snapshot_parent_witness_mismatch_is_refused() -> None:
    findings = _findings(
        _execution(correspondence_parent_witness="fi.other_parent_witness")
    )
    assert any(
        "witness_rule_id changed without a proved transport rule" in detail
        or "parent witness differs" in detail
        for _code, _path, detail in findings
    )


def test_derivative_child_snapshot_repeal_projection_is_refused() -> None:
    findings = _findings(_execution(child_action=StructuralAction.REPEAL))
    assert any(
        "not an INSERT or REPLACE projection" in detail
        for _code, _path, detail in findings
    )


def test_derivative_child_snapshot_requires_unique_emissions() -> None:
    relation = _execution().member_emission_relations[0]
    derivative = relation.derivative_child_snapshots[0]
    with pytest.raises(ValueError, match="unique child paths"):
        dataclasses.replace(
            relation,
            derivative_child_snapshots=(derivative, derivative),
        )


def test_child_snapshot_correspondence_rejects_outside_parent() -> None:
    with pytest.raises(ValueError, match="outside its parent"):
        core.ExactSectionChildSnapshotCorrespondence(
            parent_path=_SECTION_TARGET,
            child_path=(("chapter", "1"), ("section", "3b"), ("subsection", "1")),
            payload_completeness=_COMPLETE,
            parent_witness_rule_id="fi.recovery.uncovered_body",
        )


def test_child_snapshot_correspondence_rejects_non_child_kind() -> None:
    with pytest.raises(ValueError, match="subsection/item/paragraph"):
        core.ExactSectionChildSnapshotCorrespondence(
            parent_path=_SECTION_TARGET,
            child_path=_SECTION_TARGET + (("heading", ""),),
            payload_completeness=_COMPLETE,
            parent_witness_rule_id="fi.recovery.uncovered_body",
        )
