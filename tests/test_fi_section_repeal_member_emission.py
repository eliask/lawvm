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


def _two_frame_tree(*, remove_second: bool) -> IRNode:
    first = IRNode(
        kind=IRNodeKind.HCONTAINER,
        label="a",
        children=(
            IRNode(kind=IRNodeKind.SECTION, label="5", text="first frame"),
        ),
    )
    second = IRNode(
        kind=IRNodeKind.HCONTAINER,
        label="b",
        children=() if remove_second else (
            IRNode(kind=IRNodeKind.SECTION, label="5", text="second frame"),
        ),
    )
    return IRNode(kind=IRNodeKind.BODY, children=(first, second))


def test_section_removal_occupancy_binds_the_exact_storage_frame() -> None:
    target = (("section", "5"),)
    before_tree = _two_frame_tree(remove_second=False)
    after_tree = _two_frame_tree(remove_second=True)
    second_frame_target = before_tree.children[1].children[0]
    state = core.TimelineParentAppliedPathState(
        path=target,
        before_node=second_frame_target,
        after_node=None,
    )
    source = OperationSource(
        statute_id="1992/1015",
        effective="1992-01-01",
        raw_text="kumotaan 5 §",
    )
    normalized = LegalOperation(
        op_id="section-removal",
        sequence=0,
        action=StructuralAction.REPEAL,
        target=LegalAddress(path=target),
        payload=None,
        source=source,
        witness_rule_id="fi.timeline.exact_section_repeal.v1",
    )
    receipt = WriteReceipt(
        op_id="section-removal",
        helper="fi.apply.resolved_op_write",
        action="repeal",
        bound_target_path=target,
        landed_primary_path=target,
        consumed_paths=(target,),
    )
    audit = build_observed_write_audit(
        before_tree,
        after_tree,
        receipt,
        strip_root_prefix=(("hcontainer", "b"),),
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

    ok, detail = core._parent_member_emission_exact_section_removal_occupancy_hold(
        normalized=normalized,
        member=member,
        storage_root_prefix=(("hcontainer", "b"),),
    )
    assert ok, detail

    wrong_frame_ok, wrong_frame_detail = (
        core._parent_member_emission_exact_section_removal_occupancy_hold(
            normalized=normalized,
            member=member,
            storage_root_prefix=(("hcontainer", "a"),),
        )
    )
    assert not wrong_frame_ok
    assert wrong_frame_detail


def test_removal_projections_do_not_require_an_emitted_witness_rule_id() -> None:
    from lawvm.core.payload_elaboration import PayloadCompletenessWitness
    from lawvm.finland.replay_history_emission import (
        FiItemParagraphRemovalProjection,
        FiSectionRemovalProjection,
    )

    witness = PayloadCompletenessWitness(
        kind="complete",
        reasons=("payloadless_repeal_group",),
        tail_policy="replace_if_target_scope_requires",
    )
    section = IRNode(kind=IRNodeKind.SECTION, label="5", text="removed")
    paragraph = IRNode(kind=IRNodeKind.PARAGRAPH, label="4", text="removed")

    assert FiSectionRemovalProjection(
        payload_completeness=witness,
        target_path=(("section", "5"),),
        before_target=section,
    ).before_target is section
    assert FiItemParagraphRemovalProjection(
        payload_completeness=witness,
        target_path=(
            ("section", "6"),
            ("subsection", "2"),
            ("paragraph", "4"),
        ),
        before_target=paragraph,
    ).before_target is paragraph


def test_section_removal_accepts_single_payloadless_repeal_witness() -> None:
    target = (("section", "2"),)
    before = IRNode(kind=IRNodeKind.SECTION, label="2", text="removed")
    state = core.TimelineParentAppliedPathState(
        path=target,
        before_node=before,
        after_node=None,
    )
    source = OperationSource(
        statute_id="2020/681",
        effective="2020-01-01",
        raw_text="kumotaan 2 §",
    )
    operation = LegalOperation(
        op_id="single-section-repeal",
        sequence=0,
        action=StructuralAction.REPEAL,
        target=LegalAddress(path=target),
        payload=None,
        source=source,
        witness_rule_id="fi.timeline.exact_section_repeal.v1",
    )
    member = core.TimelineParentAppliedMemberEvidence(
        source_operation=operation,
        normalized_operation=operation,
        disposition="APPLIED",
        write_receipt=None,
        write_audit=None,
        boundary_disposition="clear",
        boundary_diagnostic_code="",
        out_of_scope_paths=(),
        path_states=(state,),
        exact_target_state=state,
        migration_events=(),
        apply_sequence=0,
        process_before_revision=0,
        process_after_revision=1,
        full_tree_before=None,
        full_tree_after=None,
    )

    def holds(reason: str) -> bool:
        correspondence = core.ExactSectionRemovalCorrespondence(
            payload_completeness=PayloadCompletenessWitness(
                kind="complete",
                reasons=(reason,),
                tail_policy="replace_if_target_scope_requires",
            )
        )
        ok, _detail = core._parent_member_emission_exact_section_removal_holds(
            normalized=operation,
            emitted=operation,
            member=member,
            correspondence=correspondence,
        )
        return ok

    assert holds("payloadless_repeal_group")
    assert holds("no_sparse_or_fragmentary_signals")
    assert not holds("sparse_fragmentary_signal")
