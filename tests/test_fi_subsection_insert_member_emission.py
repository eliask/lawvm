"""Whole-subsection sparse-certified INSERT through the Core owner."""

from lawvm.core import timeline_results as core
from lawvm.core.ir import IRNode, LegalAddress, LegalOperation, OperationSource
from lawvm.core.observed_write_audit import build_observed_write_audit
from lawvm.core.payload_elaboration import PayloadCompletenessWitness
from lawvm.core.promotion_chain_carriers.state_snapshot import (
    ImmutableIRStateSnapshot,
)
from lawvm.core.semantic_types import IRNodeKind, StructuralAction
from lawvm.core.write_receipt import WriteReceipt


_TARGET = (("section", "1"), ("subsection", "2"))
_REPLACE_TARGET = (("section", "1"), ("subsection", "4"))
_PREFIX = (("hcontainer", ""),)
_WITNESS = "fi.insertion_sub_target"


def _subsection(label: str, text: str) -> IRNode:
    return IRNode(
        kind=IRNodeKind.SUBSECTION,
        label=label,
        children=(IRNode(kind=IRNodeKind.INTRO, text=text),),
    )


def _section(children: tuple[IRNode, ...]) -> IRNode:
    return IRNode(kind=IRNodeKind.SECTION, label="1", children=children)


def _body(children: tuple[IRNode, ...]) -> IRNode:
    return IRNode(
        kind=IRNodeKind.BODY,
        children=(IRNode(kind=IRNodeKind.HCONTAINER, children=children),),
    )


def _operations(inserted: IRNode) -> tuple[LegalOperation, LegalOperation]:
    source = OperationSource(
        statute_id="2099/4",
        effective="2099-01-01",
        raw_text="lisätään 1 §:ään uusi 2 momentti",
    )
    normalized = LegalOperation(
        op_id="subsection-insert",
        sequence=0,
        action=StructuralAction.INSERT,
        target=LegalAddress(path=_TARGET),
        payload=None,
        source=source,
        snapshot_ownership="complete_subtree",
        witness_rule_id=_WITNESS,
    )
    emitted = LegalOperation(
        op_id="subsection-insert-emitted",
        sequence=0,
        action=StructuralAction.INSERT,
        target=LegalAddress(path=_TARGET),
        payload=inserted,
        source=source,
        snapshot_ownership="complete_subtree",
        witness_rule_id=_WITNESS,
    )
    return normalized, emitted


def _receipt(*, created=(_TARGET,)) -> WriteReceipt:
    return WriteReceipt(
        op_id="subsection-insert",
        helper="fi.apply.resolved_op_write",
        action="insert",
        bound_target_path=_TARGET,
        landed_primary_path=_TARGET,
        created_paths=created,
    )


def _execution(*, before_target: IRNode | None = None, receipt=None):
    inserted = _subsection("2", "Uusi momentti")
    first = _subsection("1", "Ensimmäinen momentti")
    before_tree = _body(
        (_section((first, before_target) if before_target is not None else (first,)),)
    )
    after_tree = _body((_section((first, inserted)),))
    normalized, emitted = _operations(inserted)
    if receipt is None:
        receipt = _receipt()
    audit = build_observed_write_audit(
        before_tree,
        after_tree,
        receipt,
        observed_paths=(_TARGET,),
    )
    state = core.TimelineParentAppliedPathState(
        path=_TARGET,
        before_node=None,
        after_node=inserted,
    )
    member = core.TimelineParentAppliedMemberEvidence(
        source_operation=normalized,
        normalized_operation=normalized,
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
    relation = core.TimelineParentMemberEmissionRelation(
        member=member,
        emitted_operation=emitted,
        payload_correspondence=core.ExactSubsectionPayloadCorrespondence(
            payload_completeness=PayloadCompletenessWitness(
                kind="sparse_certified",
                reasons=("omission_marked_sparse_payload",),
                tail_policy="preserve_unstated_tail",
            )
        ),
        storage_root_prefix=_PREFIX,
    )
    return core.TimelineParentProcessExecutionEvidence(
        resolved_source_operations=(normalized,),
        applied_members=(member,),
        coalescence_input_operations=(emitted,),
        coalesced_candidate_operations=(emitted,),
        admission_input_operations=(emitted,),
        admission_accepted_operations=(emitted,),
        admission_rejections=(),
        emitted_operations=(emitted,),
        member_emission_relations=(relation,),
    )


def _findings(execution) -> list[tuple[str, str, str]]:
    findings: list[tuple[str, str, str]] = []
    core.check_timeline_parent_member_emission_relations(
        execution,
        path="execution",
        refuse=lambda code, path, detail: findings.append((code.value, path, detail)),
    )
    return findings


def test_whole_subsection_insert_relation_is_accepted() -> None:
    assert _findings(_execution()) == []


def test_subsection_insert_refuses_present_before_target() -> None:
    findings = _findings(_execution(before_target=_subsection("2", "Vanha")))
    assert any(
        "absent at the before snapshot" in detail
        for _code, _path, detail in findings
    )


def test_subsection_insert_requires_exact_created_receipt_path() -> None:
    findings = _findings(_execution(receipt=_receipt(created=())))
    assert any("sole created" in detail for _code, _path, detail in findings)


def _replace_execution(
    *,
    sparse_reasons=("omission_marked_sparse_payload", "mapped_tail_omission"),
    emitted_witness: str = "fi.section_ref",
    correspondence_witness: str | None = None,
):
    before_target = _subsection("4", "Vanha momentti")
    after_target = _subsection("4", "Uusi momentti")
    before_tree = _body((_section((before_target,)),))
    after_tree = _body((_section((after_target,)),))
    source = OperationSource(
        statute_id="1991/1442",
        effective="1991-01-01",
        raw_text="muutetaan 6 §:n 4 momentti",
    )
    normalized = LegalOperation(
        op_id="subsection-replace",
        sequence=0,
        action=StructuralAction.REPLACE,
        target=LegalAddress(path=_REPLACE_TARGET),
        payload=None,
        source=source,
        snapshot_ownership="complete_subtree",
        witness_rule_id="fi.section_ref",
    )
    emitted = LegalOperation(
        op_id="subsection-replace-emitted",
        sequence=0,
        action=StructuralAction.REPLACE,
        target=LegalAddress(path=_REPLACE_TARGET),
        payload=after_target,
        source=source,
        snapshot_ownership="complete_subtree",
        witness_rule_id=emitted_witness,
    )
    receipt = WriteReceipt(
        op_id="subsection-replace",
        helper="fi.apply.resolved_op_write",
        action="replace",
        bound_target_path=_REPLACE_TARGET,
        landed_primary_path=_REPLACE_TARGET,
        replaced_paths=(_REPLACE_TARGET,),
    )
    audit = build_observed_write_audit(
        before_tree,
        after_tree,
        receipt,
        strip_root_prefix=_PREFIX,
    )
    state = core.TimelineParentAppliedPathState(
        path=_REPLACE_TARGET,
        before_node=before_target,
        after_node=after_target,
    )
    member = core.TimelineParentAppliedMemberEvidence(
        source_operation=normalized,
        normalized_operation=normalized,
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
    relation = core.TimelineParentMemberEmissionRelation(
        member=member,
        emitted_operation=emitted,
        payload_correspondence=core.ExactSubsectionPayloadCorrespondence(
            payload_completeness=PayloadCompletenessWitness(
                kind="sparse_certified",
                reasons=sparse_reasons,
                tail_policy="preserve_unstated_tail",
            ),
            emitted_witness_rule_id=correspondence_witness,
        ),
        storage_root_prefix=_PREFIX,
    )
    return core.TimelineParentProcessExecutionEvidence(
        resolved_source_operations=(normalized,),
        applied_members=(member,),
        coalescence_input_operations=(emitted,),
        coalesced_candidate_operations=(emitted,),
        admission_input_operations=(emitted,),
        admission_accepted_operations=(emitted,),
        admission_rejections=(),
        emitted_operations=(emitted,),
        member_emission_relations=(relation,),
    )


def test_whole_subsection_sparse_replace_with_mapped_tail_is_accepted() -> None:
    assert _findings(_replace_execution()) == []


def test_whole_subsection_sparse_replace_requires_mapped_tail_reason() -> None:
    findings = _findings(
        _replace_execution(sparse_reasons=("omission_marked_sparse_payload",))
    )
    assert any(
        "mapped-tail" in detail for _code, _path, detail in findings
    )


def test_whole_subsection_recovery_witness_transport_is_accepted() -> None:
    assert (
        _findings(
            _replace_execution(
                emitted_witness="subsection_replace_standalone_tail_append",
                correspondence_witness="subsection_replace_standalone_tail_append",
            )
        )
        == []
    )


def test_whole_subsection_recovery_witness_transport_requires_declared_witness() -> None:
    findings = _findings(
        _replace_execution(
            emitted_witness="subsection_replace_standalone_tail_append",
            correspondence_witness="subsection_replace_omission_merge_fallback",
        )
    )
    assert any(
        "witness_rule_id changed without a proved transport rule" in detail
        for _code, _path, detail in findings
    )
