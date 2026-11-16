"""Item-targeted REPLACE/REPEAL lowered to the item's paragraph host."""

import dataclasses

from lawvm.core import timeline_results as core
from lawvm.core.ir import IRNode, LegalAddress, LegalOperation, OperationSource
from lawvm.core.observed_write_audit import build_observed_write_audit
from lawvm.core.payload_elaboration import PayloadCompletenessWitness
from lawvm.core.promotion_chain_carriers.state_snapshot import (
    ImmutableIRStateSnapshot,
)
from lawvm.core.semantic_types import IRNodeKind, StructuralAction
from lawvm.core.write_receipt import WriteReceipt


_HOST = (("section", "6"), ("subsection", "3"))
_ITEM = (*_HOST, ("item", "1"))
_PARAGRAPH = (*_HOST, ("paragraph", "1"))
_PREFIX = (("hcontainer", ""),)
_WITNESS = "fi.timeline.exact_item_node_projection.v1"


def _paragraph(text: str, *, tombstone: bool = False) -> IRNode:
    attrs = {"lawvm_repeal_placeholder": "1"} if tombstone else {}
    return IRNode(
        kind=IRNodeKind.PARAGRAPH,
        label="1",
        text=text,
        attrs=attrs,
    )


def _host(paragraph: IRNode, sibling: IRNode) -> IRNode:
    return IRNode(
        kind=IRNodeKind.SUBSECTION,
        label="3",
        children=(paragraph, sibling),
    )


def _body(host: IRNode) -> IRNode:
    return IRNode(
        kind=IRNodeKind.BODY,
        children=(
            IRNode(
                kind=IRNodeKind.HCONTAINER,
                children=(IRNode(kind=IRNodeKind.SECTION, label="6", children=(host,)),),
            ),
        ),
    )


def _operations(
    action: StructuralAction, after: IRNode | None
) -> tuple[LegalOperation, LegalOperation]:
    source = OperationSource(
        statute_id="1991/1442",
        effective="1991-01-01",
        raw_text="muutetaan 6 §:n 3 momentin 1 kohta",
    )
    normalized = LegalOperation(
        op_id="item-lowering",
        sequence=0,
        action=action,
        target=LegalAddress(path=_ITEM),
        payload=None,
        source=source,
        snapshot_ownership="complete_subtree",
        witness_rule_id=_WITNESS,
    )
    emitted = LegalOperation(
        op_id="item-lowering-emitted",
        sequence=0,
        action=action,
        target=LegalAddress(path=_PARAGRAPH),
        payload=after if action is StructuralAction.REPLACE else None,
        source=source,
        snapshot_ownership="complete_subtree",
        witness_rule_id=_WITNESS,
    )
    return normalized, emitted


def _execution(
    *,
    action: StructuralAction = StructuralAction.REPLACE,
    complete_witness: bool = False,
):
    sibling = IRNode(kind=IRNodeKind.PARAGRAPH, label="2", text="Pysyy")
    before_target = _paragraph("Vanha")
    after_target = (
        _paragraph("Uusi")
        if action is StructuralAction.REPLACE
        else _paragraph("Vanha", tombstone=True)
    )
    before_tree = _body(_host(before_target, sibling))
    after_tree = _body(_host(after_target, sibling))
    normalized, emitted = _operations(action, after_target)
    receipt = WriteReceipt(
        op_id="item-lowering",
        helper="fi.apply.resolved_op_write",
        action=action.value,
        bound_target_path=_PARAGRAPH,
        landed_primary_path=_PARAGRAPH,
        replaced_paths=(_PARAGRAPH,),
    )
    audit = build_observed_write_audit(
        before_tree,
        after_tree,
        receipt,
        strip_root_prefix=_PREFIX,
    )
    state = core.TimelineParentAppliedPathState(
        path=_PARAGRAPH,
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
        payload_correspondence=core.ExactItemParagraphCorrespondence(
            payload_completeness=PayloadCompletenessWitness(
                kind="complete" if complete_witness else "sparse_certified",
                reasons=(
                    ("payloadless_repeal_group",)
                    if complete_witness
                    else (
                        "omission_marked_sparse_payload",
                        "mapped_tail_omission",
                    )
                ),
                tail_policy=(
                    "replace_if_target_scope_requires"
                    if complete_witness
                    else "preserve_unstated_tail"
                ),
            ),
            emitted_witness_rule_id=_WITNESS,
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


def test_item_paragraph_replace_is_accepted() -> None:
    assert _findings(_execution()) == []


def test_item_paragraph_repeal_is_accepted() -> None:
    assert _findings(_execution(action=StructuralAction.REPEAL)) == []


def test_item_paragraph_complete_repeal_is_accepted() -> None:
    assert (
        _findings(
            _execution(
                action=StructuralAction.REPEAL,
                complete_witness=True,
            )
        )
        == []
    )


def test_item_paragraph_transport_requires_the_same_label() -> None:
    execution = _execution()
    relation = execution.member_emission_relations[0]
    emitted = relation.emitted_operation
    wrong = dataclasses.replace(
        emitted,
        target=LegalAddress(path=(*_HOST, ("paragraph", "2"))),
    )
    corrupted = core.TimelineParentProcessExecutionEvidence(
        resolved_source_operations=execution.resolved_source_operations,
        applied_members=execution.applied_members,
        coalescence_input_operations=(wrong,),
        coalesced_candidate_operations=(wrong,),
        admission_input_operations=(wrong,),
        admission_accepted_operations=(wrong,),
        admission_rejections=(),
        emitted_operations=(wrong,),
        member_emission_relations=(
            core.TimelineParentMemberEmissionRelation(
                member=relation.member,
                emitted_operation=wrong,
                payload_correspondence=relation.payload_correspondence,
                storage_root_prefix=relation.storage_root_prefix,
            ),
        ),
    )
    findings = _findings(corrupted)
    assert any(
        "emitted target differs from the normalized typed target" in detail
        for _code, _path, detail in findings
    )
