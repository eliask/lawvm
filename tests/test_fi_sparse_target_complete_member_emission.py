"""Target-complete sparse whole-subsection REPLACE member emission."""

import dataclasses

from lawvm.core import timeline_results as core
from lawvm.core.ir import IRNode, LegalAddress, LegalOperation, OperationSource
from lawvm.core.observed_write_audit import build_observed_write_audit
from lawvm.core.payload_elaboration import PayloadCompletenessWitness
from lawvm.core.promotion_chain_carriers.state_snapshot import (
    ImmutableIRStateSnapshot,
)
from lawvm.core.recovery_kind import RecoveryKind
from lawvm.core.semantic_types import IRNodeKind, StructuralAction
from lawvm.core.write_receipt import WriteReceipt
from lawvm.finland import checked_transition_history_ingress_check as ingress
from tests.test_fi_checked_transition_history_ingress_check import (
    _build_synthetic_member_emission_profile_rop,
    _synthetic_subsection_member_emission_capture,
)


_TARGET = (("section", "2"), ("subsection", "2"))
_PREFIX = (("hcontainer", ""),)
_NORMALIZED_WITNESS = "fi.timeline.section_ref"
_EMITTED_WITNESS = (
    RecoveryKind.SUBSECTION_REPLACE_STANDALONE_TAIL_APPEND.value
)


def _content(text: str) -> IRNode:
    return IRNode(kind=IRNodeKind.CONTENT, text=text)


def _subsection(content: IRNode, *, omission: bool = False) -> IRNode:
    children = (content, IRNode(kind=IRNodeKind.OMISSION, text="...")) if omission else (content,)
    return IRNode(
        kind=IRNodeKind.SUBSECTION,
        label="2",
        children=children,
    )


def _body(target: IRNode) -> IRNode:
    return IRNode(
        kind=IRNodeKind.BODY,
        children=(
            IRNode(
                kind=IRNodeKind.HCONTAINER,
                children=(
                    IRNode(
                        kind=IRNodeKind.SECTION,
                        label="2",
                        children=(
                            IRNode(kind=IRNodeKind.OMISSION, text="..."),
                            target,
                        ),
                    ),
                ),
            ),
        ),
    )


def _body_without_target() -> IRNode:
    return IRNode(
        kind=IRNodeKind.BODY,
        children=(
            IRNode(
                kind=IRNodeKind.HCONTAINER,
                children=(
                    IRNode(
                        kind=IRNodeKind.SECTION,
                        label="2",
                        children=(IRNode(kind=IRNodeKind.OMISSION, text="..."),),
                    ),
                ),
            ),
        ),
    )


def _operations(
    *,
    action: StructuralAction,
    after_target: IRNode | None,
) -> tuple[LegalOperation, LegalOperation]:
    source = OperationSource(
        statute_id="1992/1015",
        effective="1992-01-01",
        raw_text="muutetaan 2 §:n 2 momentti",
    )
    normalized = LegalOperation(
        op_id="sparse-target-complete",
        sequence=0,
        action=action,
        target=LegalAddress(path=_TARGET),
        payload=after_target if action is StructuralAction.REPLACE else None,
        source=source,
        snapshot_ownership="complete_subtree",
        witness_rule_id=_NORMALIZED_WITNESS,
    )
    emitted = LegalOperation(
        op_id="sparse-target-complete-emitted",
        sequence=0,
        action=action,
        target=LegalAddress(path=_TARGET),
        payload=after_target if action is StructuralAction.REPLACE else None,
        source=source,
        snapshot_ownership="complete_subtree",
        witness_rule_id=_EMITTED_WITNESS,
    )
    return normalized, emitted


def _receipt(
    *,
    action: StructuralAction = StructuralAction.REPLACE,
    replaced: tuple[tuple[tuple[str, str], ...], ...] = (_TARGET,),
    created: tuple[tuple[tuple[str, str], ...], ...] = (),
) -> WriteReceipt:
    return WriteReceipt(
        op_id="sparse-target-complete",
        helper="fi.apply.resolved_op_write",
        action=action.value,
        bound_target_path=_TARGET,
        landed_primary_path=_TARGET,
        replaced_paths=replaced,
        created_paths=created,
    )


def _execution(
    *,
    action: StructuralAction = StructuralAction.REPLACE,
    after_target: IRNode | None = None,
    receipt: WriteReceipt | None = None,
    correspondence: core.ExactSparseTargetCompleteSubsectionCorrespondence | None = None,
):
    before_target = _subsection(_content("Vanha"))
    after = (
        after_target
        if after_target is not None
        else _subsection(_content("Uusi"))
    )
    before_tree = (
        _body(before_target)
        if action is StructuralAction.REPLACE
        else _body_without_target()
    )
    after_tree = _body(after)
    normalized, emitted = _operations(action=action, after_target=after if action is StructuralAction.REPLACE else None)
    if action is StructuralAction.INSERT:
        before_state = None
        if receipt is None:
            receipt = _receipt(action=action, replaced=(), created=(_TARGET,))
    else:
        before_state = before_target
        if receipt is None:
            receipt = _receipt()
    assert receipt is not None
    audit = build_observed_write_audit(
        before_tree,
        after_tree,
        receipt,
        strip_root_prefix=_PREFIX,
    )
    state = core.TimelineParentAppliedPathState(
        path=_TARGET,
        before_node=before_state,
        after_node=after,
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
    if correspondence is None:
        correspondence = core.ExactSparseTargetCompleteSubsectionCorrespondence(
            payload_completeness=PayloadCompletenessWitness(
                kind="sparse_certified",
                reasons=("omission_marked_sparse_payload",),
                tail_policy="preserve_unstated_tail",
            ),
            emitted_witness_rule_id=_EMITTED_WITNESS,
        )
    relation = core.TimelineParentMemberEmissionRelation(
        member=member,
        emitted_operation=emitted,
        payload_correspondence=correspondence,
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


def test_sparse_target_complete_subsection_replace_is_accepted() -> None:
    assert _findings(_execution()) == []


def test_sparse_target_complete_refuses_target_payload_with_omission() -> None:
    findings = _findings(
        _execution(
            after_target=_subsection(_content("Uusi"), omission=True),
        )
    )
    assert any(
        "target payload contains an omission" in detail
        for _code, _path, detail in findings
    )


def test_sparse_target_complete_refuses_witness_transport_mismatch() -> None:
    findings = _findings(
        _execution(
            correspondence=core.ExactSparseTargetCompleteSubsectionCorrespondence(
                payload_completeness=PayloadCompletenessWitness(
                    kind="sparse_certified",
                    reasons=("omission_marked_sparse_payload",),
                    tail_policy="preserve_unstated_tail",
                ),
                emitted_witness_rule_id="fi.timeline.some_other_projection.v1",
            )
        )
    )
    assert any(
        "witness_rule_id changed" in detail
        for _code, _path, detail in findings
    )


def test_sparse_target_complete_refuses_non_replace_action() -> None:
    findings = _findings(_execution(action=StructuralAction.INSERT))
    assert any(
        "admits only REPLACE" in detail
        for _code, _path, detail in findings
    )


def test_sparse_target_complete_refuses_created_receipt_path() -> None:
    findings = _findings(
        _execution(
            receipt=_receipt(created=(_TARGET,)),
        )
    )
    assert any(
        "exact target replacement receipt" in detail
        for _code, _path, detail in findings
    )


def test_target_owned_payload_proof_ignores_group_omission() -> None:
    rop = _build_synthetic_member_emission_profile_rop(unit="subsection")
    target_payload = IRNode(
        kind=IRNodeKind.SUBSECTION,
        label="1",
        children=(_content("Uusi"),),
    )
    group_payload = IRNode(
        kind=IRNodeKind.SECTION,
        label="1",
        children=(
            IRNode(kind=IRNodeKind.OMISSION, text="..."),
            target_payload,
        ),
    )
    rop = dataclasses.replace(
        rop,
        muutos_ir=group_payload,
        amend_sub_ir=target_payload,
    )
    assert ingress._fi_target_owned_payload_has_no_omission(rop) is True


def test_target_owned_payload_proof_refuses_target_omission() -> None:
    rop = _build_synthetic_member_emission_profile_rop(unit="subsection")
    target_payload = IRNode(
        kind=IRNodeKind.SUBSECTION,
        label="1",
        children=(
            _content("Uusi"),
            IRNode(kind=IRNodeKind.OMISSION, text="..."),
        ),
    )
    group_payload = IRNode(
        kind=IRNodeKind.SECTION,
        label="1",
        children=(target_payload,),
    )
    rop = dataclasses.replace(
        rop,
        muutos_ir=group_payload,
        amend_sub_ir=target_payload,
    )
    assert ingress._fi_target_owned_payload_has_no_omission(rop) is False


def test_correspondence_from_capture_names_standalone_tail_append() -> None:
    capture = _synthetic_subsection_member_emission_capture()
    target_payload = IRNode(
        kind=IRNodeKind.SUBSECTION,
        label="1",
        children=(_content("Uusi"),),
    )
    group_payload = IRNode(
        kind=IRNodeKind.SECTION,
        label="1",
        children=(
            IRNode(kind=IRNodeKind.OMISSION, text="..."),
            target_payload,
        ),
    )
    rop = dataclasses.replace(
        capture.applied_member.rop,
        muutos_ir=group_payload,
        amend_sub_ir=target_payload,
        payload_completeness=PayloadCompletenessWitness(
            kind="sparse_certified",
            reasons=("omission_marked_sparse_payload",),
            tail_policy="preserve_unstated_tail",
        ),
    )
    capture = dataclasses.replace(
        capture,
        applied_member=dataclasses.replace(capture.applied_member, rop=rop),
        emitted_operation=dataclasses.replace(
            capture.emitted_operation,
            witness_rule_id=_EMITTED_WITNESS,
        ),
        projection=dataclasses.replace(
            capture.projection,
            payload_completeness=rop.payload_completeness,
        ),
    )
    correspondence = (
        ingress._finland_parent_member_emission_correspondence_from_capture(capture)
    )
    assert (
        type(correspondence)
        is core.ExactSparseTargetCompleteSubsectionCorrespondence
    )
    assert correspondence.emitted_witness_rule_id == _EMITTED_WITNESS
