"""Whole-section payloadless REPEAL through the Core member-emission owner."""

from lawvm.core import timeline_results as core
from lawvm.core.ir import IRNode, LegalAddress, LegalOperation, OperationSource
from lawvm.core.observed_write_audit import build_observed_write_audit
from lawvm.core.payload_elaboration import PayloadCompletenessWitness
from lawvm.core.promotion_chain_carriers.state_snapshot import (
    ImmutableIRStateSnapshot,
)
from lawvm.core.semantic_types import IRNodeKind, StructuralAction
from lawvm.core.write_receipt import WriteReceipt


_TARGET = (("section", "5"),)
_PREFIX = (("hcontainer", ""),)


def _section(*, tombstone: bool = False) -> IRNode:
    attrs = {"lawvm_repeal_placeholder": "1"} if tombstone else {}
    return IRNode(
        kind=IRNodeKind.SECTION,
        label="5",
        text="" if tombstone else "Kumottava",
        attrs=attrs,
    )


def _body(section: IRNode) -> IRNode:
    return IRNode(
        kind=IRNodeKind.BODY,
        children=(IRNode(kind=IRNodeKind.HCONTAINER, children=(section,)),),
    )


def _execution(*, placeholder=True, replaced=()):
    before_target = _section()
    after_target = _section(tombstone=True)
    before_tree = _body(before_target)
    after_tree = _body(after_target)
    source = OperationSource(
        statute_id="1992/1015",
        effective="1992-01-01",
        raw_text="kumotaan 5 §",
    )
    normalized = LegalOperation(
        op_id="section-repeal",
        sequence=0,
        action=StructuralAction.REPEAL,
        target=LegalAddress(path=_TARGET),
        payload=None,
        source=source,
        snapshot_ownership="complete_subtree",
        witness_rule_id="fi.timeline.exact_section_repeal.v1",
    )
    emitted = LegalOperation(
        op_id="section-repeal-emitted",
        sequence=0,
        action=StructuralAction.REPEAL,
        target=LegalAddress(path=_TARGET),
        payload=None,
        source=source,
        snapshot_ownership="complete_subtree",
        witness_rule_id="fi.timeline.exact_section_repeal.v1",
    )
    receipt = WriteReceipt(
        op_id="section-repeal",
        helper="fi.apply.resolved_op_write",
        action="repeal",
        bound_target_path=_TARGET,
        landed_primary_path=_TARGET,
        placeholder_created_paths=(_TARGET,) if placeholder else (),
        replaced_paths=replaced,
    )
    audit = build_observed_write_audit(
        before_tree,
        after_tree,
        receipt,
        strip_root_prefix=_PREFIX,
    )
    state = core.TimelineParentAppliedPathState(
        path=_TARGET,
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
        payload_correspondence=core.ExactSectionRepealCorrespondence(
            payload_completeness=PayloadCompletenessWitness(
                kind="complete",
                reasons=("payloadless_repeal_group",),
                tail_policy="replace_if_target_scope_requires",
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


def test_section_repeal_relation_is_accepted() -> None:
    assert _findings(_execution()) == []


def test_section_repeal_requires_the_target_tombstone_receipt() -> None:
    findings = _findings(_execution(placeholder=False))
    assert any("tombstone" in detail for _code, _path, detail in findings)
