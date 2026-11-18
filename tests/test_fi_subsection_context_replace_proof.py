"""Carried subsection-context account for sparse whole-subsection REPLACE.

Pins preparation conservation, Fresh transport hostiles, transition pairing,
compile-bundle sealing, and executor guard liveness. Native three-member
qualification is archive-backed and hard-fails until production accounts all
targets. Does not reopen emission BANK or move refusal pins.
"""

from dataclasses import replace
from pathlib import Path
from typing import Any, cast

import pytest

from lawvm.core import tree_ops
from lawvm.core.ir import IRNode, LegalAddress
from lawvm.core.provenance import OperationSource, SourceAnchor
from lawvm.core.mutation_events import MutationEvent
from lawvm.core.observed_write_audit import ObservedWriteAudit, build_observed_write_audit
from lawvm.core.payload_elaboration import PayloadCompletenessWitness
from lawvm.core.semantic_types import IRNodeKind
from lawvm.core.ir_helpers import structural_subtree_hash
from lawvm.core.write_receipt import DivergenceKind, WriteReceipt, receipt_address_string
from lawvm.finland._receipt_path_norm import (
    _qualify_canonical_receipt_storage_path,
    _resolve_canonical_receipt_path,
)
from lawvm.finland.payload_normalize import SubsectionSlotAssignmentResult, SubsectionSlotMap
from lawvm.finland.ops import AmendmentOp, OpType, ResolvedOp, TargetKind
from lawvm.finland.subsection_context_account import (
    FI_SUBSECTION_REPLACE_CONTEXT_ACCOUNTED,
    FI_SUBSECTION_REPLACE_CONTEXT_UNRESOLVED,
    SUBSECTION_REPLACE_CARRIED_CONTEXT_RULE_ID,
    PrefixMigrationEvidenceStatus,
    SubsectionReplaceCompileEvidenceBundle,
    SubsectionReplaceContextResidual,
    SubsectionReplaceContextResidualCode,
    SubsectionReplacePreparationFrame,
    SubsectionReplacePrefixMemberSlice,
    SubsectionReplaceValidationFrame,
    build_validation_frame,
    check_fresh_preparation_transport,
    check_subsection_replace_context_preparation,
    check_subsection_replace_context_transition,
    check_subsection_replace_member_occurrence,
)


def _content(text: str) -> IRNode:
    return IRNode(kind=IRNodeKind.CONTENT, text=text)


def _subsection(label: str, body: str, *, attrs: dict[str, Any] | None = None) -> IRNode:
    return IRNode(
        kind=IRNodeKind.SUBSECTION,
        label=label,
        children=(_content(body),),
        attrs=attrs or {},
    )


def _section(
    label: str,
    *children: IRNode,
    heading: str | None = None,
    attrs: dict[str, Any] | None = None,
) -> IRNode:
    kids: list[IRNode] = [IRNode(kind=IRNodeKind.NUM, text=label)]
    if heading is not None:
        kids.append(IRNode(kind=IRNodeKind.HEADING, text=heading))
    kids.extend(children)
    return IRNode(
        kind=IRNodeKind.SECTION,
        label=label,
        children=tuple(kids),
        attrs=attrs or {},
    )


def _omission() -> IRNode:
    return IRNode(kind=IRNodeKind.OMISSION, text="…")


def _intro_paragraphs(intro: str, paragraphs: list[tuple[str, str]]) -> IRNode:
    kids: list[IRNode] = [IRNode(kind=IRNodeKind.INTRO, text=intro)]
    for label, text in paragraphs:
        kids.append(
            IRNode(
                kind=IRNodeKind.PARAGRAPH,
                label=label,
                children=(
                    IRNode(kind=IRNodeKind.NUM, text=label),
                    _content(text),
                ),
            )
        )
    return IRNode(kind=IRNodeKind.SUBSECTION, label="1", children=tuple(kids))


def _slot_assignment(
    *,
    op_id: str,
    assigned: IRNode,
    leftovers: tuple[str, ...],
    used_subs: tuple[int, ...] = (0,),
) -> SubsectionSlotAssignmentResult:
    return SubsectionSlotAssignmentResult(
        subsec_map=SubsectionSlotMap(by_stable_op_id={op_id: assigned}),
        sparse_slot_bindings=(),
        used_subs=used_subs,
        unassigned_payload_slots=leftovers,
    )


def _receipt_subtree_hash(root: IRNode, storage: tuple[tuple[str, str], ...]) -> str:
    node = _resolve_canonical_receipt_path(root, storage)
    if node is None:
        raise ValueError("storage path does not resolve in the supplied tree")
    return structural_subtree_hash(node)


def _receipt(
    *,
    op_id: str,
    bound: tuple[tuple[str, str], ...],
    before: IRNode,
    after: IRNode,
) -> WriteReceipt:
    """Truthful receipt using qualified storage paths for the given trees."""
    storage_before = _qualify_canonical_receipt_storage_path(before, bound)
    storage_after = _qualify_canonical_receipt_storage_path(after, bound)
    if storage_before is None or storage_after is None:
        raise ValueError("bound path is not qualified for the supplied trees")
    hash_key = receipt_address_string(storage_before)
    return WriteReceipt(
        op_id=op_id,
        helper="test_fi_subsection_context_replace_proof",
        action="replace",
        bound_target_path=storage_before,
        landed_primary_path=storage_after,
        created_paths=(),
        replaced_paths=(storage_before,),
        removed_paths=(),
        divergence_kind=DivergenceKind.EXACT_MATCH,
        pre_hashes={hash_key: _receipt_subtree_hash(before, storage_before)},
        post_hashes={hash_key: _receipt_subtree_hash(after, storage_after)},
    )


def _accounted_subsection_replace_evidence(
    *,
    op_id: str,
    bound: tuple[tuple[str, str], ...],
    before: IRNode,
    after: IRNode,
) -> tuple[WriteReceipt, ObservedWriteAudit]:
    """Receipt/audit pair that satisfies the transition hash and path pairing."""
    receipt = _receipt(op_id=op_id, bound=bound, before=before, after=after)
    section_path = _section_path_for_bound(bound)
    wrapper = _audit_wrapper(before, section_path)
    audit = build_observed_write_audit(
        before, after, receipt, strip_root_prefix=wrapper
    )
    if audit.audit_status != "clean":
        raise AssertionError(f"expected clean subsection-level audit, got {audit!r}")
    return receipt, audit


def _capture_validation(
    *,
    before_tree: IRNode,
    validation_revision: int,
    rop: ResolvedOp,
    process_token: object | None = None,
) -> SubsectionReplaceValidationFrame:
    frame = build_validation_frame(
        before_tree=before_tree,
        validation_revision=validation_revision,
        source_rop=rop,
        process_call_token=process_token,
    )
    assert frame is not None
    return frame


def _section_path_for_bound(
    bound: tuple[tuple[str, str], ...],
) -> tuple[tuple[str, str], ...]:
    if bound and bound[-1][0] == "subsection":
        return bound[:-1]
    return bound


def _audit_wrapper(
    root: IRNode,
    section_path: tuple[tuple[str, str], ...],
) -> tuple[tuple[str, str], ...]:
    section_storage = _qualify_canonical_receipt_storage_path(root, section_path)
    if section_storage is None:
        return ()
    return section_storage[: max(0, len(section_storage) - len(section_path))]


def _truthful_receipt_and_audit(
    *,
    op_id: str,
    bound: tuple[tuple[str, str], ...],
    before: IRNode,
    after: IRNode,
) -> tuple[WriteReceipt, ObservedWriteAudit]:
    """Receipt whose declared footprint equals the observed identity-pruned diff."""
    provisional = _receipt(op_id=op_id, bound=bound, before=before, after=after)
    section_path = _section_path_for_bound(bound)
    wrapper = _audit_wrapper(before, section_path)
    provisional_audit = build_observed_write_audit(
        before, after, provisional, strip_root_prefix=wrapper
    )
    receipt = replace(
        provisional,
        replaced_paths=provisional_audit.observed_changed_paths,
    )
    audit = build_observed_write_audit(
        before, after, receipt, strip_root_prefix=wrapper
    )
    if audit.audit_status != "clean":
        raise AssertionError(
            f"expected clean audit for honest test receipt, got {audit!r}"
        )
    return receipt, audit


def _prefix_slice(
    *,
    op_id: str,
    before: IRNode,
    after: IRNode,
    before_rev: int,
    bound: tuple[tuple[str, str], ...],
) -> SubsectionReplacePrefixMemberSlice:
    receipt, audit = _truthful_receipt_and_audit(
        op_id=op_id, bound=bound, before=before, after=after
    )
    return SubsectionReplacePrefixMemberSlice(
        op_id=op_id,
        disposition="APPLIED",
        process_before_revision=before_rev,
        process_after_revision=before_rev + 1,
        full_tree_before=before,
        full_tree_after=after,
        write_receipt=receipt,
        write_audit=audit,
        member_source_work_id="2013/910",
    )


def _transition_audit(
    before: IRNode,
    after: IRNode,
    receipt: WriteReceipt,
) -> ObservedWriteAudit:
    bound = receipt.bound_target_path
    if bound is None:
        raise ValueError("receipt is missing bound_target_path")
    section_path = _section_path_for_bound(bound)
    wrapper = _audit_wrapper(before, section_path)
    # Align declared footprint to observed paths when the caller passed a
    # bound-only provisional receipt (common for subsection CONTENT leaves).
    provisional = build_observed_write_audit(
        before, after, receipt, strip_root_prefix=wrapper
    )
    if provisional.audit_status == "clean":
        return provisional
    aligned = replace(receipt, replaced_paths=provisional.observed_changed_paths)
    return build_observed_write_audit(
        before, after, aligned, strip_root_prefix=wrapper
    )


def _make_preparation(
    *,
    compile_tree: IRNode,
    live_section: IRNode,
    source_body: IRNode,
    expanded: IRNode,
    assigned: IRNode,
    leftovers: tuple[str, ...],
    op_id: str = "op_1",
    revision: int = 0,
    process_token: object | None = None,
    chapter: str = "17",
    section: str = "6",
    subsection: str = "1",
    operation_source: OperationSource | None = None,
) -> SubsectionReplacePreparationFrame | tuple:
    target = (("chapter", chapter), ("section", section), ("subsection", subsection))
    assignment = _slot_assignment(op_id=op_id, assigned=assigned, leftovers=leftovers)
    token = process_token if process_token is not None else object()
    return check_subsection_replace_context_preparation(
        source_body_before_expansion=source_body,
        live_section=live_section,
        expanded_payload=expanded,
        slot_assignment=assignment,
        op_id=op_id,
        target_canonical_path=target,
        compile_tree=compile_tree,
        preparation_revision=revision,
        lookup_snapshot_rev=revision,
        source_work_id="2013/910",
        target_chapter=chapter,
        target_section=section,
        target_subsection=subsection,
        payload_completeness=PayloadCompletenessWitness(
            kind="fragmentary",
            reasons=("unassigned_sparse_payload_slots",),
            tail_policy="preserve_unstated_tail",
        ),
        process_call_token=token,
        captured_operation_source=operation_source,
        group_op_count=1,
        action_is_replace=True,
    )


def _wrap_chapter_section(chapter: str, section: IRNode) -> IRNode:
    return IRNode(
        kind=IRNodeKind.HCONTAINER,
        children=(
            IRNode(
                kind=IRNodeKind.CHAPTER,
                label=chapter,
                children=(section,),
            ),
        ),
    )



def _subsection_replace_rop(
    *,
    assignment: SubsectionSlotAssignmentResult,
    op_id: str,
    chapter: str,
    section: str,
    subsection: str,
    payload: IRNode,
    source_statute: str = "2013/910",
    operation_source: OperationSource | None = None,
) -> ResolvedOp:
    """Minimal whole-subsection REPLACE ResolvedOp for transport hostiles."""
    op = AmendmentOp(
        op_id=op_id,
        op_type=OpType.REPLACE,
        target_section=section,
        target_kind=TargetKind.SECTION,
        target_paragraph=int(subsection),
        target_chapter=chapter,
        source_statute=source_statute,
    )
    return ResolvedOp(
        op=op,
        muutos_ir=payload,
        cross_ir=None,
        amend_sub_ir=payload,
        op_id=op_id,
        target_unit_kind="section",
        target_norm=section,
        _op_type_seed=OpType.REPLACE,
        slot_assignment=assignment,
        payload_completeness=PayloadCompletenessWitness(
            kind="fragmentary",
            reasons=("unassigned_sparse_payload_slots",),
            tail_policy="preserve_unstated_tail",
        ),
        _source_statute_override=source_statute,
        _target_address_override=LegalAddress(
            path=(
                ("chapter", chapter),
                ("section", section),
                ("subsection", subsection),
            )
        ),
        _op_source_override=operation_source,
    )



def test_native_source_body_and_carried_context_control() -> None:
    """Honest control: source body conserved, outer sibling carried."""
    live_s2 = _subsection("2", "Kostnaderna för förrättningen")
    live_s1 = _subsection("1", "old live text")
    live_section = _section("6", live_s1, live_s2, heading="Kostnader")
    source_sub = _subsection("1", "Om de uppgifter som avses i 5 §")
    source_body = _section("6", source_sub, _omission())
    expanded = _section("6", source_sub, live_s2, heading="Kostnader")
    compile_tree = _wrap_chapter_section("17", live_section)
    prep = _make_preparation(
        compile_tree=compile_tree,
        live_section=live_section,
        source_body=source_body,
        expanded=expanded,
        assigned=source_sub,
        leftovers=("2:2",),
    )
    assert isinstance(prep, SubsectionReplacePreparationFrame)
    assert prep.partition.omission_shape == "section_trailing"
    assert len(prep.partition.carried_slots) == 1
    assert prep.partition.carried_slots[0].slot_token == "2:2"


def test_truthful_receipt_cannot_hide_missing_source_paragraph() -> None:
    """§11-shaped attack: drop source paragraph 2 from assigned and landed."""
    live_body = _intro_paragraphs(
        "Om det område",
        [("1", "para1"), ("2", "para2")],
    )
    # Live target equals complete source roster (empty remainder).
    live_section = _section(
        "11",
        live_body,
        _subsection("2", "Om det område som avses"),
        _subsection("3", "Vid behandlingen"),
    )
    complete_source = _intro_paragraphs(
        "Om Lantmäteriverket",
        [("1", "para1"), ("2", "para2")],
    )
    # Attack: assigned/landed omit paragraph 2 while outer siblings stay.
    attacked = _intro_paragraphs("Om Lantmäteriverket", [("1", "para1")])
    source_body = _section("11", complete_source)  # terminal inner via strip
    # Build source with terminal inner omission annotation.
    source_with_omission = replace(
        complete_source,
        children=(*complete_source.children, _omission()),
    )
    source_body = _section("11", source_with_omission)
    expanded = _section(
        "11",
        attacked,
        _subsection("2", "Om det område som avses"),
        _subsection("3", "Vid behandlingen"),
    )
    compile_tree = _wrap_chapter_section("17", live_section)
    prep = _make_preparation(
        compile_tree=compile_tree,
        live_section=live_section,
        source_body=source_body,
        expanded=expanded,
        assigned=attacked,
        leftovers=("2:2", "3:3"),
        section="11",
    )
    assert isinstance(prep, tuple)
    codes = {residual.code for residual in prep}
    assert SubsectionReplaceContextResidualCode.SOURCE_BODY_NOT_CONSERVED in codes or (
        SubsectionReplaceContextResidualCode.DOMAIN_OUTSIDE_INITIAL in codes
    )


@pytest.mark.parametrize("origin_revision", [None, 1, 99])
def test_independent_prior_apply_transports_preparation_frame(origin_revision: int | None) -> None:
    """Two independent section replacements: second validates at r+1 using P at r."""
    # Section 6 target + unrelated section 38 sibling under chapter 5/17 trees.
    live_s2 = _subsection("2", "carried sibling")
    live_s1 = _subsection("1", "old")
    live_section = _section("6", live_s1, live_s2)
    source_sub = _subsection("1", "new replacement")
    source_body = _section("6", _omission(), source_sub)
    expanded = _section("6", source_sub, live_s2)
    # Compile tree with both sections under different chapters.
    unrelated = _section("38", _subsection("1", "other"))
    compile_tree = IRNode(
        kind=IRNodeKind.HCONTAINER,
        children=(
            IRNode(kind=IRNodeKind.CHAPTER, label="5", children=(unrelated,)),
            IRNode(kind=IRNodeKind.CHAPTER, label="17", children=(live_section,)),
        ),
    )
    token = object()
    prep = _make_preparation(
        compile_tree=compile_tree,
        live_section=live_section,
        source_body=source_body,
        expanded=expanded,
        assigned=source_sub,
        leftovers=("2:2",),
        process_token=token,
        revision=0,
    )
    assert isinstance(prep, SubsectionReplacePreparationFrame)

    # First apply touches only chapter 5 §38.
    after_first = tree_ops.replace_at(
        compile_tree,
        (("chapter", "5"), ("section", "38"), ("subsection", "1")),
        _subsection("1", "updated other"),
    )
    prefix = (
        _prefix_slice(
            op_id="prior",
            before=compile_tree,
            after=after_first,
            before_rev=0,
            bound=(("chapter", "5"), ("section", "38"), ("subsection", "1")),
        ),
    )
    # Prefix length/anchor properties for the r → r+1 transport positive:
    # one ordinary APPLIED unit step from the compile frame, section 6
    # untouched, unrelated chapter 5 touched.
    assert len(prefix) == 1
    assert prefix[0].process_before_revision == 0
    assert prefix[0].process_after_revision == 1
    assert prefix[0].full_tree_before == compile_tree
    assert after_first != compile_tree
    section_path = (("chapter", "17"), ("section", "6"))
    assert tree_ops.resolve(after_first, section_path) == live_section
    # Restamp attack: preparation revision must stay 0, not become 1.
    assert prep.preparation_revision == 0
    with pytest.raises((TypeError, ValueError)):
        replace(prep, preparation_revision=1)
    occurrence = prep.slot_assignment_occurrence
    assert isinstance(occurrence, SubsectionSlotAssignmentResult)
    rop = _subsection_replace_rop(
        assignment=occurrence,
        op_id=prep.op_id,
        chapter="17",
        section="6",
        subsection="1",
        payload=source_sub,
    )
    validation = _capture_validation(
        before_tree=after_first,
        validation_revision=1,
        rop=rop,
        process_token=token,
    )
    retained_origin = prep.partition.carried_slots[0]
    assert retained_origin.preparation_revision == 0
    if origin_revision is not None:
        prep = replace(prep, partition=replace(prep.partition, carried_slots=(
            replace(retained_origin, preparation_revision=origin_revision),
        )))
    residuals = check_fresh_preparation_transport(prep, validation, prefix, source_rop=rop)
    if origin_revision is None:
        assert not residuals
        assert prep.partition.carried_slots[0].preparation_revision == 0
    else:
        assert len(residuals) == 1
        assert residuals[0].code is SubsectionReplaceContextResidualCode.PREPARATION_FRAME_STALE
        assert "origin bindings" in residuals[0].message


def test_revision_restamping_does_not_transport_preparation_frame() -> None:
    live_s2 = _subsection("2", "carried")
    live_section = _section("6", _subsection("1", "old"), live_s2)
    source_sub = _subsection("1", "new")
    source_body = _section("6", source_sub, _omission())
    expanded = _section("6", source_sub, live_s2)
    compile_tree = _wrap_chapter_section("17", live_section)
    token = object()
    prep = _make_preparation(
        compile_tree=compile_tree,
        live_section=live_section,
        source_body=source_body,
        expanded=expanded,
        assigned=source_sub,
        leftovers=("2:2",),
        process_token=token,
        revision=0,
    )
    assert isinstance(prep, SubsectionReplacePreparationFrame)
    # Illegal restamp of preparation revision to current validation revision.
    restamped = replace(prep, preparation_revision=2, lookup_snapshot_rev=2)
    with pytest.raises(ValueError):
        # Frame invariant: lookup must equal preparation — constructing a
        # dishonest restamp that keeps lookup=0 but claims revision=2 fails.
        replace(prep, preparation_revision=2)


def test_change_then_restore_blocks_preparation_transport() -> None:
    """Endpoint-equal change-then-restore of the protected section must refuse Fresh."""
    live_s2 = _subsection("2", "carried")
    live_s1 = _subsection("1", "old")
    live_section = _section("6", live_s1, live_s2)
    source_sub = _subsection("1", "new")
    source_body = _section("6", source_sub, _omission())
    expanded = _section("6", source_sub, live_s2)
    compile_tree = _wrap_chapter_section("17", live_section)
    token = object()
    prep = _make_preparation(
        compile_tree=compile_tree,
        live_section=live_section,
        source_body=source_body,
        expanded=expanded,
        assigned=source_sub,
        leftovers=("2:2",),
        process_token=token,
    )
    assert isinstance(prep, SubsectionReplacePreparationFrame)
    section_path = (("chapter", "17"), ("section", "6"))
    changed_section = replace(live_section, text=(live_section.text or "") + " PROBE")
    altered = tree_ops.replace_at(compile_tree, section_path, changed_section)
    restored = tree_ops.replace_at(altered, section_path, live_section)
    assert restored == compile_tree
    assert tree_ops.resolve(altered, section_path) != live_section
    prefix = (
        _prefix_slice(
            op_id="touch",
            before=compile_tree,
            after=altered,
            before_rev=0,
            bound=section_path + (("subsection", "1"),),
        ),
        _prefix_slice(
            op_id="restore",
            before=altered,
            after=restored,
            before_rev=1,
            bound=section_path + (("subsection", "1"),),
        ),
    )
    rop = _subsection_replace_rop(
        assignment=prep.slot_assignment,
        op_id=prep.op_id,
        chapter="17",
        section="6",
        subsection="1",
        payload=source_sub,
    )
    validation = _capture_validation(
        before_tree=restored,
        validation_revision=2,
        rop=rop,
        process_token=token,
    )
    residuals = check_fresh_preparation_transport(
        prep, validation, prefix, source_rop=rop
    )
    codes = {residual.code for residual in residuals}
    assert (
        SubsectionReplaceContextResidualCode.PREPARATION_DEPENDENCY_TOUCHED in codes
    ), residuals


def test_missing_duplicated_swapped_leftover_tokens_rejected() -> None:
    live_s2 = _subsection("2", "carried")
    live_section = _section("6", _subsection("1", "old"), live_s2)
    source_sub = _subsection("1", "new")
    source_body = _section("6", source_sub, _omission())
    expanded = _section("6", source_sub, live_s2)
    compile_tree = _wrap_chapter_section("17", live_section)
    for leftovers in (("2:2", "2:2"), ("3:3",), ()):
        prep = _make_preparation(
            compile_tree=compile_tree,
            live_section=live_section,
            source_body=source_body,
            expanded=expanded,
            assigned=source_sub,
            leftovers=leftovers,
        )
        assert isinstance(prep, tuple)


def test_carried_slot_changed_in_expanded_payload_rejected() -> None:
    live_s2 = _subsection("2", "carried original")
    live_section = _section("6", _subsection("1", "old"), live_s2)
    source_sub = _subsection("1", "new")
    source_body = _section("6", source_sub, _omission())
    altered_carried = _subsection("2", "tampered carried")
    expanded = _section("6", source_sub, altered_carried)
    compile_tree = _wrap_chapter_section("17", live_section)
    prep = _make_preparation(
        compile_tree=compile_tree,
        live_section=live_section,
        source_body=source_body,
        expanded=expanded,
        assigned=source_sub,
        leftovers=("2:2",),
    )
    assert isinstance(prep, tuple)
    assert any(
        r.code == SubsectionReplaceContextResidualCode.CARRIED_SLOT_ORIGIN_UNRESOLVED
        for r in prep
    )


def test_exact_replace_at_equation_on_accounted_transition() -> None:
    live_s2 = _subsection("2", "carried")
    live_s1 = _subsection("1", "old")
    live_section = _section("6", live_s1, live_s2)
    source_sub = _subsection("1", "new")
    source_body = _section("6", source_sub, _omission())
    expanded = _section("6", source_sub, live_s2)
    compile_tree = _wrap_chapter_section("17", live_section)
    token = object()
    prep = _make_preparation(
        compile_tree=compile_tree,
        live_section=live_section,
        source_body=source_body,
        expanded=expanded,
        assigned=source_sub,
        leftovers=("2:2",),
        process_token=token,
    )
    assert isinstance(prep, SubsectionReplacePreparationFrame)
    storage = (("chapter", "17"), ("section", "6"), ("subsection", "1"))
    after = tree_ops.replace_at(compile_tree, storage, source_sub)
    assert after == tree_ops.replace_at(compile_tree, storage, prep.assigned_replacement)
    # Carried sibling preserved.
    assert tree_ops.resolve(after, (("chapter", "17"), ("section", "6"), ("subsection", "2"))) == live_s2


def test_rule_and_finding_names_registered() -> None:
    from lawvm.core.observation_registry import FINDING_REGISTRY
    from lawvm.finland.elaboration_rule_registry import rule_by_id

    rule = rule_by_id(SUBSECTION_REPLACE_CARRIED_CONTEXT_RULE_ID)
    assert rule is not None
    assert SUBSECTION_REPLACE_CARRIED_CONTEXT_RULE_ID in {rule.rule_id}
    assert FI_SUBSECTION_REPLACE_CONTEXT_ACCOUNTED in FINDING_REGISTRY
    assert FI_SUBSECTION_REPLACE_CONTEXT_UNRESOLVED in FINDING_REGISTRY


def test_preparation_frame_rejects_mutable_alias_as_identity() -> None:
    """Preparation retains detached IR snapshots, not live compile-tree aliases."""
    live_s2 = _subsection("2", "carried")
    live_section = _section("6", _subsection("1", "old"), live_s2)
    source_sub = _subsection("1", "new")
    source_body = _section("6", source_sub, _omission())
    expanded = _section("6", source_sub, live_s2)
    compile_tree = _wrap_chapter_section("17", live_section)
    section_path = (("chapter", "17"), ("section", "6"))
    prep = _make_preparation(
        compile_tree=compile_tree,
        live_section=live_section,
        source_body=source_body,
        expanded=expanded,
        assigned=source_sub,
        leftovers=("2:2",),
    )
    assert isinstance(prep, SubsectionReplacePreparationFrame)
    assert prep.live_section is not live_section
    assert prep.compile_tree is not compile_tree
    assert prep.assigned_replacement is not source_sub
    assert prep.live_section == live_section
    mutated_tree = tree_ops.replace_at(
        compile_tree,
        section_path,
        replace(live_section, text=(live_section.text or "") + " touched"),
    )
    assert tree_ops.resolve(mutated_tree, section_path) != prep.live_section
    assert tree_ops.resolve(prep.compile_tree, section_path) == prep.live_section


def test_prefix_retention_none_is_not_empty_valid_prefix() -> None:
    live_s2 = _subsection("2", "carried")
    live_section = _section("6", _subsection("1", "old"), live_s2)
    source_sub = _subsection("1", "new")
    source_body = _section("6", source_sub, _omission())
    expanded = _section("6", source_sub, live_s2)
    compile_tree = _wrap_chapter_section("17", live_section)
    token = object()
    prep = _make_preparation(
        compile_tree=compile_tree,
        live_section=live_section,
        source_body=source_body,
        expanded=expanded,
        assigned=source_sub,
        leftovers=("2:2",),
        process_token=token,
    )
    assert isinstance(prep, SubsectionReplacePreparationFrame)
    account = check_subsection_replace_context_transition(
        preparation=prep,
        validation=None,
        prefix_members=None,
        after_tree=None,
        after_revision=None,
        write_receipt=None,
        write_audit=None,
        boundary_clear=False,
    )
    assert account.outcome == "unresolved"
    assert account.residuals[0].code in {
        SubsectionReplaceContextResidualCode.VALIDATION_FRAME_MISMATCH,
        SubsectionReplaceContextResidualCode.PREFIX_RETENTION_UNAVAILABLE,
    }


def test_compile_evidence_bundle_rejects_observer_compile() -> None:
    live_s2 = _subsection("2", "carried")
    live_section = _section("6", _subsection("1", "old"), live_s2)
    source_sub = _subsection("1", "new")
    source_body = _section("6", source_sub, _omission())
    expanded = _section("6", source_sub, live_s2)
    compile_tree = _wrap_chapter_section("17", live_section)
    token = object()
    prep = _make_preparation(
        compile_tree=compile_tree,
        live_section=live_section,
        source_body=source_body,
        expanded=expanded,
        assigned=source_sub,
        leftovers=("2:2",),
        process_token=token,
    )
    assert isinstance(prep, SubsectionReplacePreparationFrame)
    with pytest.raises(ValueError):
        SubsectionReplaceCompileEvidenceBundle(
            compile_tree=compile_tree,
            compile_revision=0,
            process_call_token=token,
            preparations=(prep,),
            is_main_compile=False,
        )


# ---------------------------------------------------------------------------
# Native production-path positives (archive-backed)
# ---------------------------------------------------------------------------


def _finlex_available() -> bool:
    return Path("data/finlex.farchive").exists()


@pytest.mark.skipif(not _finlex_available(), reason="finlex archive missing")


def test_preparation_join_requires_slot_assignment_identity() -> None:
    """Only the exact compile-time assignment object joins; foreign source work fails Fresh."""
    live_s2 = _subsection("2", "carried")
    live_section = _section("6", _subsection("1", "old"), live_s2)
    source_sub = _subsection("1", "new")
    source_body = _section("6", source_sub, _omission())
    expanded = _section("6", source_sub, live_s2)
    compile_tree = _wrap_chapter_section("17", live_section)
    token = object()
    prep = _make_preparation(
        compile_tree=compile_tree,
        live_section=live_section,
        source_body=source_body,
        expanded=expanded,
        assigned=source_sub,
        leftovers=("2:2",),
        process_token=token,
    )
    assert isinstance(prep, SubsectionReplacePreparationFrame)
    # Mutating the original workspace map must not rewrite the retained frame.
    workspace = _slot_assignment(
        op_id=prep.op_id,
        assigned=source_sub,
        leftovers=("2:2",),
    )
    # Rebuild prep-equivalent via content join from a fresh equal assignment.
    bundle = SubsectionReplaceCompileEvidenceBundle(
        compile_tree=compile_tree,
        compile_revision=0,
        process_call_token=token,
        preparations=(prep,),
        is_main_compile=True,
    )
    twin_assignment = _slot_assignment(
        op_id=prep.op_id,
        assigned=source_sub,
        leftovers=("2:2",),
    )
    assert twin_assignment == prep.slot_assignment
    twin_rop = _subsection_replace_rop(
        assignment=twin_assignment,
        op_id=prep.op_id,
        chapter="17",
        section="6",
        subsection="1",
        payload=source_sub,
    )
    assert bundle.preparation_for_resolved_op(twin_rop) is None
    occurrence = prep.slot_assignment_occurrence
    assert isinstance(occurrence, SubsectionSlotAssignmentResult)
    owned_rop = _subsection_replace_rop(
        assignment=occurrence,
        op_id=prep.op_id,
        chapter="17",
        section="6",
        subsection="1",
        payload=source_sub,
    )
    assert bundle.preparation_for_resolved_op(owned_rop) is prep
    # Alias mutation on a distinct workspace map must not alter retained P.
    workspace.subsec_map.bind_stable_op_id(
        prep.op_id, _subsection("1", "mutated-after-capture")
    )
    retained = prep.slot_assignment.for_stable_op_id(prep.op_id)
    assert retained is not None
    assert retained.children[0].text == "new"
    # Foreign source statute at validation capture must refuse Fresh.
    foreign_assignment = _slot_assignment(
        op_id=prep.op_id, assigned=source_sub, leftovers=("2:2",)
    )
    foreign_rop = _subsection_replace_rop(
        assignment=foreign_assignment,
        op_id=prep.op_id,
        chapter="17",
        section="6",
        subsection="1",
        payload=source_sub,
        source_statute="2099/999",
    )
    validation = _capture_validation(
        before_tree=compile_tree,
        validation_revision=0,
        rop=foreign_rop,
        process_token=token,
    )
    residuals = check_fresh_preparation_transport(
        prep, validation, (), source_rop=foreign_rop
    )
    codes = {r.code for r in residuals}
    assert (
        SubsectionReplaceContextResidualCode.PREPARATION_OCCURRENCE_MISMATCH in codes
    ), residuals






def test_preparation_failure_residuals_reach_member_account() -> None:
    """Typed preparation residuals are not collapsed to evidence_unavailable."""
    from types import SimpleNamespace
    from typing import cast

    from lawvm.finland.apply_ops_boundary import ApplyOpsRequest
    from lawvm.finland.apply_ops_executor import (
        _maybe_check_subsection_replace_context_account,
    )
    from lawvm.finland.subsection_context_account import (
        SubsectionReplaceCompileEvidenceBundle,
        SubsectionReplacePreparationFailure,
    )

    live_s2 = _subsection("2", "carried")
    live_section = _section("6", _subsection("1", "old"), live_s2)
    # Hostile: duplicated leftover tokens → preparation residuals
    source_sub = _subsection("1", "new")
    source_body = _section("6", source_sub, _omission())
    expanded = _section("6", source_sub, live_s2)
    compile_tree = _wrap_chapter_section("17", live_section)
    token = object()
    prep = _make_preparation(
        compile_tree=compile_tree,
        live_section=live_section,
        source_body=source_body,
        expanded=expanded,
        assigned=source_sub,
        leftovers=("2:2", "2:2"),
        process_token=token,
    )
    assert isinstance(prep, tuple)
    failure = SubsectionReplacePreparationFailure(
        op_id="op_1",
        source_work_id="2013/910",
        target_canonical_path=(
            ("chapter", "17"),
            ("section", "6"),
            ("subsection", "1"),
        ),
        residuals=prep,
        preparation_revision=0,
        compile_tree=compile_tree,
        process_call_token=token,
        slot_assignment_occurrence=_slot_assignment(
            op_id="op_1", assigned=source_sub, leftovers=("2:2", "2:2")
        ),
    )
    bundle = SubsectionReplaceCompileEvidenceBundle(
        compile_tree=compile_tree,
        compile_revision=0,
        process_call_token=token,
        preparations=(),
        failures=(failure,),
        is_main_compile=True,
    )
    occurrence = failure.slot_assignment_occurrence
    assert isinstance(occurrence, SubsectionSlotAssignmentResult)
    rop = _subsection_replace_rop(
        assignment=occurrence,
        op_id="op_1",
        chapter="17",
        section="6",
        subsection="1",
        payload=source_sub,
    )
    account = _maybe_check_subsection_replace_context_account(
        request=cast(
            ApplyOpsRequest,
            SimpleNamespace(
                subsection_replace_compile_evidence=bundle,
                subsection_replace_sealed_process_call_token=token,
                subsection_replace_sealed_compile_tree=compile_tree,
                subsection_replace_sealed_compile_revision=0,
            ),
        ),
        source_rop=rop,
        state_before_ir=compile_tree,
        process_before_revision=0,
        process_after_revision=1,
        landed_evidence=None,
        bound_migration_events=(),
        group_member_evidence_out=[],
        findings_out=[],
    )
    assert account is not None
    assert account.outcome == "unresolved"
    codes = {r.code for r in account.residuals}
    assert SubsectionReplaceContextResidualCode.EVIDENCE_UNAVAILABLE not in codes
    assert codes & {
        SubsectionReplaceContextResidualCode.SLOT_POPULATION_MISMATCH,
        SubsectionReplaceContextResidualCode.DOMAIN_OUTSIDE_INITIAL,
        SubsectionReplaceContextResidualCode.SOURCE_BODY_NOT_CONSERVED,
    }


def test_used_subs_must_select_replacement_slot_index() -> None:
    """used_subs naming a carried index is not assignment conservation."""
    live_s2 = _subsection("2", "carried")
    live_section = _section("6", _subsection("1", "old"), live_s2)
    source_sub = _subsection("1", "new")
    source_body = _section("6", source_sub, _omission())
    expanded = _section("6", source_sub, live_s2)
    compile_tree = _wrap_chapter_section("17", live_section)
    target = (("chapter", "17"), ("section", "6"), ("subsection", "1"))
    assignment = _slot_assignment(
        op_id="op_1",
        assigned=source_sub,
        leftovers=("2:2",),
        used_subs=(1,),
    )
    residuals = check_subsection_replace_context_preparation(
        source_body_before_expansion=source_body,
        live_section=live_section,
        expanded_payload=expanded,
        slot_assignment=assignment,
        op_id="op_1",
        target_canonical_path=target,
        compile_tree=compile_tree,
        preparation_revision=0,
        lookup_snapshot_rev=0,
        source_work_id="2013/910",
        target_chapter="17",
        target_section="6",
        target_subsection="1",
        payload_completeness=PayloadCompletenessWitness(
            kind="fragmentary",
            reasons=("unassigned_sparse_payload_slots",),
            tail_policy="preserve_unstated_tail",
        ),
        process_call_token=object(),
        group_op_count=1,
        action_is_replace=True,
    )
    assert isinstance(residuals, tuple)
    assert any(
        r.code is SubsectionReplaceContextResidualCode.SLOT_POPULATION_MISMATCH
        for r in residuals
    )


def test_forged_output_shell_without_source_or_live_origin() -> None:
    """Output NUM/HEADING must join source or live shell, not a fresh forgery."""
    live_s2 = _subsection("2", "carried")
    live_section = _section("6", _subsection("1", "old"), live_s2)
    source_sub = _subsection("1", "new")
    source_body = _section("6", source_sub, _omission())
    forged_num = IRNode(kind=IRNodeKind.NUM, text="99")
    expanded = IRNode(
        kind=IRNodeKind.SECTION,
        label="6",
        children=(
            forged_num,
            source_sub,
            live_s2,
        ),
    )
    compile_tree = _wrap_chapter_section("17", live_section)
    residuals = _make_preparation(
        compile_tree=compile_tree,
        live_section=live_section,
        source_body=source_body,
        expanded=expanded,
        assigned=source_sub,
        leftovers=("2:2",),
    )
    assert isinstance(residuals, tuple)
    assert any(
        r.code is SubsectionReplaceContextResidualCode.SOURCE_BODY_NOT_CONSERVED
        for r in residuals
    )


def test_missing_mutation_slice_is_not_checked_empty_prefix() -> None:
    """Absent mutation_events must not collapse to checked-empty evidence."""
    from types import SimpleNamespace

    live_s2 = _subsection("2", "carried")
    live_section = _section("6", _subsection("1", "old"), live_s2)
    source_sub = _subsection("1", "new")
    source_body = _section("6", source_sub, _omission())
    expanded = _section("6", source_sub, live_s2)
    unrelated = _section("38", _subsection("1", "other"))
    compile_tree = IRNode(
        kind=IRNodeKind.HCONTAINER,
        children=(
            IRNode(kind=IRNodeKind.CHAPTER, label="5", children=(unrelated,)),
            IRNode(kind=IRNodeKind.CHAPTER, label="17", children=(live_section,)),
        ),
    )
    prep = _make_preparation(
        compile_tree=compile_tree,
        live_section=live_section,
        source_body=source_body,
        expanded=expanded,
        assigned=source_sub,
        leftovers=("2:2",),
    )
    assert isinstance(prep, SubsectionReplacePreparationFrame)
    occurrence = prep.slot_assignment_occurrence
    assert isinstance(occurrence, SubsectionSlotAssignmentResult)
    rop = _subsection_replace_rop(
        assignment=occurrence,
        op_id=prep.op_id,
        chapter="17",
        section="6",
        subsection="1",
        payload=source_sub,
    )
    before = compile_tree
    foreign_path = (("chapter", "5"), ("section", "38"), ("subsection", "1"))
    after = tree_ops.replace_at(
        before,
        foreign_path,
        _subsection("1", "updated other"),
    )
    validation = _capture_validation(
        before_tree=after,
        validation_revision=1,
        rop=rop,
        process_token=prep.process_call_token,
    )
    prefix = (
        _prefix_slice(
            op_id="prior_1",
            before=before,
            after=after,
            before_rev=0,
            bound=foreign_path,
        ),
    )
    # Deliberately strip migration evidence status by passing raw member evidence
    # without mutation_events through the transition owner.
    member = SimpleNamespace(
        disposition="APPLIED",
        write_receipt=prefix[0].write_receipt,
        write_audit=prefix[0].write_audit,
        process_before_revision=0,
        process_after_revision=1,
        full_tree_before=before,
        full_tree_after=after,
        migration_events=(),
        source_rop=rop,
        # deliberately omit mutation_events
    )
    from lawvm.finland.subsection_context_account import _prefix_from_member_evidence

    prefix_result = _prefix_from_member_evidence((member,))
    assert not isinstance(prefix_result, tuple), prefix_result
    assert (
        prefix_result.code
        is SubsectionReplaceContextResidualCode.PREFIX_RETENTION_UNAVAILABLE
    )
    assert prefix_result.missing_evidence == "mutation_events"


def test_intro_with_nested_children_is_outside_finite_domain() -> None:
    """INTRO may own text only; nested children are not silently ignored."""
    live_target = IRNode(
        kind=IRNodeKind.SUBSECTION,
        label="1",
        children=(
            IRNode(kind=IRNodeKind.INTRO, text="intro", children=(_content("smuggled"),)),
            IRNode(
                kind=IRNodeKind.PARAGRAPH,
                label="1",
                children=(IRNode(kind=IRNodeKind.NUM, text="1"), _content("p1")),
            ),
        ),
    )
    live_section = _section(
        "11",
        live_target,
        _subsection("2", "sib2"),
    )
    source_with_omission = replace(
        live_target,
        children=(*live_target.children, _omission()),
    )
    source_body = _section("11", source_with_omission)
    expanded = _section("11", live_target, _subsection("2", "sib2"))
    compile_tree = _wrap_chapter_section("17", live_section)
    residuals = _make_preparation(
        compile_tree=compile_tree,
        live_section=live_section,
        source_body=source_body,
        expanded=expanded,
        assigned=live_target,
        leftovers=("2:2",),
        section="11",
        subsection="1",
    )
    assert isinstance(residuals, tuple)
    assert any(
        r.code is SubsectionReplaceContextResidualCode.DOMAIN_OUTSIDE_INITIAL
        for r in residuals
    )


def test_native_three_member_accounts_through_production_path(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Drive real replay; capture member accounts on the receiving ingress path."""
    from farchive import Farchive
    from lawvm.core.timeline import TimelineCheckedHistoryCompositionRefusal
    from lawvm.finland import checked_transition_history_ingress_check as ingress
    from lawvm.finland.checked_transition_history_ingress_check import (
        FiParentNeutralProjection,
        FinlandParentCompositionReceivingAgreement,
        FinlandParentCompositionReceivingDisagreement,
        FinlandParentOutsideOrdinaryCompositionAgreement,
    )
    from lawvm.finland.expression_lane import FinlandExpressionLane
    from lawvm.finland.replay_entrypoint import replay_xml
    from lawvm.finland.replay_request import ReplayXmlRequest
    from lawvm.finland.transparent_store import TransparentCorpusStore

    wanted = {
        ("2013/910", "17", "6"),
        ("2013/910", "17", "11"),
        ("2013/1193", "3", "6"),
    }
    rows: list[dict[str, Any]] = []
    original = ingress.adapt_finland_parent_receiving_to_core_input

    def capture(
        disagreement: (
            FinlandParentCompositionReceivingAgreement
            | FinlandParentCompositionReceivingDisagreement
            | FinlandParentOutsideOrdinaryCompositionAgreement
        ),
    ) -> FiParentNeutralProjection:
        for term in disagreement.candidate.source_terminals:
            pe = term.process_evidence
            if pe is None:
                continue
            for member in pe.applied_members:
                target = member.exact_target_state
                if target is None or len(getattr(target, "path", ())) != 3:
                    continue
                key = (
                    term.source_work_id,
                    target.path[0][1],
                    target.path[1][1],
                )
                if key not in wanted:
                    continue
                account = member.subsection_replace_context_account
                rows.append(
                    {
                        "key": key,
                        "accounted": account is not None and account.accounted,
                        "occurrence_residuals": check_subsection_replace_member_occurrence(member),
                        "outcome": None if account is None else account.outcome,
                        "prep_rev": (
                            None
                            if account is None or account.preparation is None
                            else account.preparation.preparation_revision
                        ),
                        "val_rev": member.process_before_revision,
                        "residuals": (
                            ()
                            if account is None
                            else tuple(r.code.value for r in account.residuals)
                        ),
                    }
                )
        return original(disagreement)

    store = TransparentCorpusStore(
        Farchive("data/finlex.farchive", readonly=True),
        cache_only=True,
    )
    monkeypatch.setattr(
        ingress,
        "adapt_finland_parent_receiving_to_core_input",
        capture,
    )
    try:
        replay_xml(
            request=ReplayXmlRequest(
                parent_id="2011/587",
                mode="official_consolidation",
                corpus=store,
                quiet=True,
                build_full_products=True,
                expression_lane=FinlandExpressionLane.fi_johtolause_sv_body(),
            )
        )
        pytest.fail("expected TimelineCheckedHistoryCompositionRefusal")
    except TimelineCheckedHistoryCompositionRefusal as exc:
        assert "unresolved_member_emission_population" in str(exc)

    assert len(rows) == 3, f"expected 3 native account rows, got {rows!r}"
    assert all(not row["occurrence_residuals"] for row in rows), rows
    assert all(row["outcome"] is not None for row in rows), rows
    accounted = [row for row in rows if row["accounted"]]
    assert len(accounted) == 3, (
        "native three-member accounts must qualify on the production path; "
        f"got {rows!r}"
    )


def test_missing_prefix_retention_is_evidence_unavailable() -> None:
    """None prefix (owner did not retain members) is never an empty-prefix success."""
    account = check_subsection_replace_context_transition(
        preparation=None,
        validation=None,
        prefix_members=None,
        after_tree=None,
        after_revision=None,
        write_receipt=None,
        write_audit=None,
        boundary_clear=False,
    )
    assert account.finding_kind == FI_SUBSECTION_REPLACE_CONTEXT_UNRESOLVED
    assert account.residuals[0].code == (
        SubsectionReplaceContextResidualCode.EVIDENCE_UNAVAILABLE
    )


def test_guard_liveness_missing_prefix_reaches_member_account() -> None:
    """Apply owner helper: withheld prefix retention is not an empty prefix."""
    from types import SimpleNamespace

    from lawvm.core.phase_result import Finding
    from lawvm.finland.apply_ops_boundary import ApplyOpsRequest
    from lawvm.finland.apply_ops_executor import (
        _maybe_check_subsection_replace_context_account,
    )

    live_s2 = _subsection("2", "carried")
    live_section = _section("6", _subsection("1", "old"), live_s2)
    source_sub = _subsection("1", "new")
    source_body = _section("6", source_sub, _omission())
    expanded = _section("6", source_sub, live_s2)
    compile_tree = _wrap_chapter_section("17", live_section)
    token = object()
    prep = _make_preparation(
        compile_tree=compile_tree,
        live_section=live_section,
        source_body=source_body,
        expanded=expanded,
        assigned=source_sub,
        leftovers=("2:2",),
        process_token=token,
    )
    assert isinstance(prep, SubsectionReplacePreparationFrame)
    bundle = SubsectionReplaceCompileEvidenceBundle(
        compile_tree=prep.compile_tree,
        compile_revision=prep.preparation_revision,
        process_call_token=token,
        preparations=(prep,),
        is_main_compile=True,
    )
    occurrence = prep.slot_assignment_occurrence
    assert isinstance(occurrence, SubsectionSlotAssignmentResult)
    rop = _subsection_replace_rop(
        assignment=occurrence,
        op_id=prep.op_id,
        chapter="17",
        section="6",
        subsection="1",
        payload=source_sub,
    )
    findings: list[Finding] = []
    account = _maybe_check_subsection_replace_context_account(
        request=cast(
            ApplyOpsRequest,
            SimpleNamespace(
                subsection_replace_compile_evidence=bundle,
                subsection_replace_sealed_process_call_token=token,
                subsection_replace_sealed_compile_tree=prep.compile_tree,
                subsection_replace_sealed_compile_revision=prep.preparation_revision,
            ),
        ),
        source_rop=rop,
        state_before_ir=prep.compile_tree,
        process_before_revision=0,
        process_after_revision=0,
        landed_evidence=None,
        bound_migration_events=(),
        group_member_evidence_out=None,
        findings_out=findings,
    )
    assert account is not None
    assert account.outcome == "unresolved"
    assert account.residuals[0].code == (
        SubsectionReplaceContextResidualCode.PREFIX_RETENTION_UNAVAILABLE
    )
    assert len(findings) == 1
    assert findings[0].kind == FI_SUBSECTION_REPLACE_CONTEXT_UNRESOLVED


def test_validation_live_rop_op_id_mutation_rejects_account() -> None:
    """Mutating source_rop after validation capture must not stay accounted."""
    live_s2 = _subsection("2", "carried")
    live_section = _section("6", _subsection("1", "old"), live_s2)
    source_sub = _subsection("1", "new")
    source_body = _section("6", source_sub, _omission())
    expanded = _section("6", source_sub, live_s2)
    compile_tree = _wrap_chapter_section("17", live_section)
    token = object()
    prep = _make_preparation(
        compile_tree=compile_tree,
        live_section=live_section,
        source_body=source_body,
        expanded=expanded,
        assigned=source_sub,
        leftovers=("2:2",),
        process_token=token,
    )
    assert isinstance(prep, SubsectionReplacePreparationFrame)
    occurrence = prep.slot_assignment_occurrence
    assert isinstance(occurrence, SubsectionSlotAssignmentResult)
    rop = _subsection_replace_rop(
        assignment=occurrence,
        op_id=prep.op_id,
        chapter="17",
        section="6",
        subsection="1",
        payload=source_sub,
    )
    validation = _capture_validation(
        before_tree=compile_tree,
        validation_revision=0,
        rop=rop,
        process_token=token,
    )
    storage = (("chapter", "17"), ("section", "6"), ("subsection", "1"))
    after = tree_ops.replace_at(compile_tree, storage, source_sub)
    receipt = _receipt(
        op_id=prep.op_id,
        bound=storage,
        before=compile_tree,
        after=after,
    )
    audit = _transition_audit(compile_tree, after, receipt)
    rop.op_id = "mutated"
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
    assert account.outcome == "unresolved"
    assert any(
        r.code is SubsectionReplaceContextResidualCode.VALIDATION_FRAME_MISMATCH
        for r in account.residuals
    )


def test_sealed_compile_bundle_mismatch_blocks_account() -> None:
    from types import SimpleNamespace
    from typing import cast

    from lawvm.finland.apply_ops_boundary import ApplyOpsRequest
    from lawvm.finland.apply_ops_executor import (
        _maybe_check_subsection_replace_context_account,
    )

    live_s2 = _subsection("2", "carried")
    live_section = _section("6", _subsection("1", "old"), live_s2)
    source_sub = _subsection("1", "new")
    source_body = _section("6", source_sub, _omission())
    expanded = _section("6", source_sub, live_s2)
    compile_tree = _wrap_chapter_section("17", live_section)
    token = object()
    forged_token = object()
    prep = _make_preparation(
        compile_tree=compile_tree,
        live_section=live_section,
        source_body=source_body,
        expanded=expanded,
        assigned=source_sub,
        leftovers=("2:2",),
        process_token=forged_token,
    )
    assert isinstance(prep, SubsectionReplacePreparationFrame)
    bundle = SubsectionReplaceCompileEvidenceBundle(
        compile_tree=compile_tree,
        compile_revision=0,
        process_call_token=forged_token,
        preparations=(prep,),
        is_main_compile=True,
    )
    occurrence = prep.slot_assignment_occurrence
    assert isinstance(occurrence, SubsectionSlotAssignmentResult)
    rop = _subsection_replace_rop(
        assignment=occurrence,
        op_id=prep.op_id,
        chapter="17",
        section="6",
        subsection="1",
        payload=source_sub,
    )
    account = _maybe_check_subsection_replace_context_account(
        request=cast(
            ApplyOpsRequest,
            SimpleNamespace(
                subsection_replace_compile_evidence=bundle,
                subsection_replace_sealed_process_call_token=token,
                subsection_replace_sealed_compile_tree=compile_tree,
                subsection_replace_sealed_compile_revision=0,
            ),
        ),
        source_rop=rop,
        state_before_ir=compile_tree,
        process_before_revision=0,
        process_after_revision=1,
        landed_evidence=None,
        bound_migration_events=(),
        group_member_evidence_out=[],
        findings_out=[],
    )
    assert account is not None
    assert account.outcome == "unresolved"
    assert any(
        r.code is SubsectionReplaceContextResidualCode.PREPARATION_OCCURRENCE_MISMATCH
        for r in account.residuals
    )


def test_prefix_audit_violation_blocks_fresh_transport() -> None:
    live_s2 = _subsection("2", "carried")
    live_section = _section("6", _subsection("1", "old"), live_s2)
    source_sub = _subsection("1", "new")
    source_body = _section("6", source_sub, _omission())
    expanded = _section("6", source_sub, live_s2)
    unrelated = _section("38", _subsection("1", "other"))
    compile_tree = IRNode(
        kind=IRNodeKind.HCONTAINER,
        children=(
            IRNode(kind=IRNodeKind.CHAPTER, label="5", children=(unrelated,)),
            IRNode(kind=IRNodeKind.CHAPTER, label="17", children=(live_section,)),
        ),
    )
    token = object()
    prep = _make_preparation(
        compile_tree=compile_tree,
        live_section=live_section,
        source_body=source_body,
        expanded=expanded,
        assigned=source_sub,
        leftovers=("2:2",),
        process_token=token,
    )
    assert isinstance(prep, SubsectionReplacePreparationFrame)
    foreign_path = (("chapter", "5"), ("section", "38"), ("subsection", "1"))
    after = tree_ops.replace_at(
        compile_tree,
        foreign_path,
        _subsection("1", "updated other"),
    )
    prefix = (
        _prefix_slice(
            op_id="prior",
            before=compile_tree,
            after=after,
            before_rev=0,
            bound=foreign_path,
        ),
    )
    truthful = prefix[0].write_receipt
    foreign_section = _section_path_for_bound(foreign_path)
    bad_receipt = replace(truthful, replaced_paths=())
    violation_audit = build_observed_write_audit(
        compile_tree,
        after,
        bad_receipt,
        strip_root_prefix=_audit_wrapper(compile_tree, foreign_section),
    )
    assert violation_audit.audit_status == "violation"
    prefix = (
        SubsectionReplacePrefixMemberSlice(
            op_id=prefix[0].op_id,
            disposition=prefix[0].disposition,
            process_before_revision=prefix[0].process_before_revision,
            process_after_revision=prefix[0].process_after_revision,
            full_tree_before=prefix[0].full_tree_before,
            full_tree_after=prefix[0].full_tree_after,
            write_receipt=bad_receipt,
            write_audit=violation_audit,
            member_source_work_id=prefix[0].member_source_work_id,
        ),
    )
    occurrence = prep.slot_assignment_occurrence
    assert isinstance(occurrence, SubsectionSlotAssignmentResult)
    rop = _subsection_replace_rop(
        assignment=occurrence,
        op_id=prep.op_id,
        chapter="17",
        section="6",
        subsection="1",
        payload=source_sub,
    )
    validation = _capture_validation(
        before_tree=after,
        validation_revision=1,
        rop=rop,
        process_token=token,
    )
    residuals = check_fresh_preparation_transport(
        prep, validation, prefix, source_rop=rop
    )
    assert any(
        r.code is SubsectionReplaceContextResidualCode.PREPARATION_TRANSPORT_INCOMPLETE
        for r in residuals
    )


def test_transition_rejects_forged_receipt_action_and_after_revision() -> None:
    live_s2 = _subsection("2", "carried")
    live_section = _section("6", _subsection("1", "old"), live_s2)
    source_sub = _subsection("1", "new")
    source_body = _section("6", source_sub, _omission())
    expanded = _section("6", source_sub, live_s2)
    compile_tree = _wrap_chapter_section("17", live_section)
    token = object()
    prep = _make_preparation(
        compile_tree=compile_tree,
        live_section=live_section,
        source_body=source_body,
        expanded=expanded,
        assigned=source_sub,
        leftovers=("2:2",),
        process_token=token,
    )
    assert isinstance(prep, SubsectionReplacePreparationFrame)
    storage = (("chapter", "17"), ("section", "6"), ("subsection", "1"))
    after = tree_ops.replace_at(compile_tree, storage, source_sub)
    occurrence = prep.slot_assignment_occurrence
    assert isinstance(occurrence, SubsectionSlotAssignmentResult)
    rop = _subsection_replace_rop(
        assignment=occurrence,
        op_id=prep.op_id,
        chapter="17",
        section="6",
        subsection="1",
        payload=source_sub,
    )
    validation = _capture_validation(
        before_tree=compile_tree,
        validation_revision=0,
        rop=rop,
        process_token=token,
    )
    receipt = _receipt(
        op_id=prep.op_id,
        bound=storage,
        before=compile_tree,
        after=after,
    )
    audit = _transition_audit(compile_tree, after, receipt)
    repeal_receipt = replace(receipt, action="repeal")
    account = check_subsection_replace_context_transition(
        preparation=prep,
        validation=validation,
        source_rop=rop,
        prefix_members=(),
        after_tree=after,
        after_revision=1,
        write_receipt=repeal_receipt,
        write_audit=audit,
        boundary_clear=True,
    )
    assert account.outcome == "unresolved"
    assert any(
        r.code is SubsectionReplaceContextResidualCode.LANDED_TRANSITION_MISMATCH
        for r in account.residuals
    )
    account_rev = check_subsection_replace_context_transition(
        preparation=prep,
        validation=validation,
        source_rop=rop,
        prefix_members=(),
        after_tree=after,
        after_revision=99,
        write_receipt=receipt,
        write_audit=audit,
        boundary_clear=True,
    )
    assert account_rev.outcome == "unresolved"
    assert any(
        "after_revision" in r.message for r in account_rev.residuals
    )


def test_validation_frame_retains_immutable_snapshots_without_source_rop() -> None:
    """Returned validation must not alias the caller's mutable ResolvedOp."""
    live_s2 = _subsection("2", "carried")
    live_section = _section("6", _subsection("1", "old"), live_s2)
    source_sub = _subsection("1", "new", attrs={"eId": "replacement"})
    source_body = _section("6", source_sub, _omission())
    expanded = _section("6", source_sub, live_s2)
    compile_tree = _wrap_chapter_section("17", live_section)
    token = object()
    prep = _make_preparation(
        compile_tree=compile_tree,
        live_section=live_section,
        source_body=source_body,
        expanded=expanded,
        assigned=source_sub,
        leftovers=("2:2",),
        process_token=token,
    )
    assert isinstance(prep, SubsectionReplacePreparationFrame)
    occurrence = prep.slot_assignment_occurrence
    assert isinstance(occurrence, SubsectionSlotAssignmentResult)
    rop = _subsection_replace_rop(
        assignment=occurrence,
        op_id=prep.op_id,
        chapter="17",
        section="6",
        subsection="1",
        payload=source_sub,
    )
    validation = _capture_validation(
        before_tree=compile_tree,
        validation_revision=0,
        rop=rop,
        process_token=token,
    )
    assert not hasattr(validation, "source_rop")
    captured_op_id = validation.captured_op_id
    storage = (("chapter", "17"), ("section", "6"), ("subsection", "1"))
    after = tree_ops.replace_at(compile_tree, storage, source_sub)
    receipt, audit = _accounted_subsection_replace_evidence(
        op_id=prep.op_id,
        bound=storage,
        before=compile_tree,
        after=after,
    )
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
    assert account.accounted
    rop.op_id = "mutated_after_account"
    assert validation.captured_op_id == captured_op_id
    assert account.accounted


def test_validation_live_target_mutation_rejects_transition() -> None:
    live_s2 = _subsection("2", "carried")
    live_section = _section("6", _subsection("1", "old"), live_s2)
    source_sub = _subsection("1", "new", attrs={"eId": "replacement"})
    source_body = _section("6", source_sub, _omission())
    expanded = _section("6", source_sub, live_s2)
    compile_tree = _wrap_chapter_section("17", live_section)
    token = object()
    prep = _make_preparation(
        compile_tree=compile_tree,
        live_section=live_section,
        source_body=source_body,
        expanded=expanded,
        assigned=source_sub,
        leftovers=("2:2",),
        process_token=token,
    )
    assert isinstance(prep, SubsectionReplacePreparationFrame)
    occurrence = prep.slot_assignment_occurrence
    assert isinstance(occurrence, SubsectionSlotAssignmentResult)
    rop = _subsection_replace_rop(
        assignment=occurrence,
        op_id=prep.op_id,
        chapter="17",
        section="6",
        subsection="1",
        payload=source_sub,
    )
    validation = _capture_validation(
        before_tree=compile_tree,
        validation_revision=0,
        rop=rop,
        process_token=token,
    )
    storage = (("chapter", "17"), ("section", "6"), ("subsection", "1"))
    after = tree_ops.replace_at(compile_tree, storage, source_sub)
    receipt, audit = _accounted_subsection_replace_evidence(
        op_id=prep.op_id,
        bound=storage,
        before=compile_tree,
        after=after,
    )
    saved_target = rop._target_address_override
    try:
        rop._target_address_override = LegalAddress(
            path=(
                ("chapter", "99"),
                ("section", "99"),
                ("subsection", "1"),
            )
        )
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
    finally:
        rop._target_address_override = saved_target
    assert account.outcome == "unresolved"
    assert any(
        r.code is SubsectionReplaceContextResidualCode.VALIDATION_FRAME_MISMATCH
        for r in account.residuals
    )


@pytest.mark.parametrize("physical_child", (False, True))
def test_transition_rejects_forged_receipt_hashes_at_target(physical_child: bool) -> None:
    from lawvm.core.recovery_kind import RecoveryKind

    live_s2 = _subsection("2", "carried")
    live_section = _section("6", _subsection("1", "old"), live_s2)
    source_sub = _subsection("1", "new", attrs={} if physical_child else {"eId": "replacement"})
    source_body = _section("6", source_sub, _omission())
    expanded = _section("6", source_sub, live_s2)
    compile_tree = _wrap_chapter_section("17", live_section)
    token = object()
    prep = _make_preparation(
        compile_tree=compile_tree,
        live_section=live_section,
        source_body=source_body,
        expanded=expanded,
        assigned=source_sub,
        leftovers=("2:2",),
        process_token=token,
    )
    assert isinstance(prep, SubsectionReplacePreparationFrame)
    occurrence = prep.slot_assignment_occurrence
    assert isinstance(occurrence, SubsectionSlotAssignmentResult)
    rop = _subsection_replace_rop(
        assignment=occurrence,
        op_id=prep.op_id,
        chapter="17",
        section="6",
        subsection="1",
        payload=source_sub,
    )
    validation = _capture_validation(
        before_tree=compile_tree,
        validation_revision=0,
        rop=rop,
        process_token=token,
    )
    storage = (("chapter", "17"), ("section", "6"), ("subsection", "1"))
    after = tree_ops.replace_at(compile_tree, storage, source_sub)
    effect_path = (*storage, ("content", "")) if physical_child else storage
    receipt = _receipt(op_id=prep.op_id, bound=storage, before=compile_tree, after=after)
    if physical_child:
        receipt = replace(
            receipt,
            landed_primary_path=effect_path,
            replaced_paths=(effect_path,),
            recovery_rule_ids=(RecoveryKind.SUBSECTION_REPLACE_STANDALONE_TAIL_APPEND.value,),
            divergence_kind=DivergenceKind.PREFIX_OF_LANDED,
        )
    audit = build_observed_write_audit(compile_tree, after, receipt)
    assert audit.audit_status == "clean"
    hash_key = receipt_address_string(effect_path)
    forged = replace(
        receipt,
        pre_hashes={hash_key: "0" * 64},
        post_hashes={hash_key: "f" * 64},
    )
    account = check_subsection_replace_context_transition(
        preparation=prep,
        validation=validation,
        source_rop=rop,
        prefix_members=(),
        after_tree=after,
        after_revision=1,
        write_receipt=forged,
        write_audit=audit,
        boundary_clear=True,
    )
    assert account.outcome == "unresolved"
    assert any(
        "pre_hash" in r.message or "post_hash" in r.message
        for r in account.residuals
    )


def test_section_attrs_conserved_source_to_expanded_accounts() -> None:
    """Nonempty section attrs are shell evidence when source==expanded."""
    live_s2 = _subsection("2", "carried")
    attrs = {"eId": "ch17_sec_6", "name": "section"}
    live_section = _section("6", _subsection("1", "old"), live_s2, attrs=attrs)
    source_sub = _subsection("1", "new")
    source_body = _section("6", source_sub, _omission(), attrs=attrs)
    expanded = _section("6", source_sub, live_s2, attrs=attrs)
    compile_tree = _wrap_chapter_section("17", live_section)
    token = object()
    prep = _make_preparation(
        compile_tree=compile_tree,
        live_section=live_section,
        source_body=source_body,
        expanded=expanded,
        assigned=source_sub,
        leftovers=("2:2",),
        process_token=token,
    )
    assert isinstance(prep, SubsectionReplacePreparationFrame)


def test_section_source_shell_may_differ_from_live_target_identity() -> None:
    """Source/expanded shell identity is distinct from the live target shell."""
    live_s2 = _subsection("2", "carried")
    live_section = _section(
        "6", _subsection("1", "old"), live_s2, attrs={"eId": "part_2__sec_6"}
    )
    source_sub = _subsection("1", "new")
    source_body = _section(
        "6", source_sub, _omission(), attrs={"eId": "sec_6"}
    )
    expanded = _section("6", source_sub, live_s2, attrs={"eId": "sec_6"})
    prep = _make_preparation(
        compile_tree=_wrap_chapter_section("17", live_section),
        live_section=live_section,
        source_body=source_body,
        expanded=expanded,
        assigned=source_sub,
        leftovers=("2:2",),
    )
    assert isinstance(prep, SubsectionReplacePreparationFrame)


def test_section_attrs_divergent_expanded_rejects() -> None:
    """Expanded public attrs invented beyond the source shell are residual."""
    live_s2 = _subsection("2", "carried")
    live_section = _section(
        "6", _subsection("1", "old"), live_s2, attrs={"eId": "live"}
    )
    source_sub = _subsection("1", "new")
    source_body = _section(
        "6",
        source_sub,
        _omission(),
        attrs={"lawvm_expression_payload_projection": "marker"},
    )
    expanded = _section(
        "6", source_sub, live_s2, attrs={"eId": "expanded_forged"}
    )
    compile_tree = _wrap_chapter_section("17", live_section)
    token = object()
    prep = _make_preparation(
        compile_tree=compile_tree,
        live_section=live_section,
        source_body=source_body,
        expanded=expanded,
        assigned=source_sub,
        leftovers=("2:2",),
        process_token=token,
    )
    assert isinstance(prep, tuple)
    assert any(
        "public attrs are not conserved from source shell" in r.message
        for r in prep
    )


def test_section_projection_marker_source_attrs_account_with_live_eid() -> None:
    """Source lawvm_* markers need not appear on expanded; live eId binds."""
    live_s2 = _subsection("2", "carried")
    attrs = {"eId": "ch17_sec_6"}
    live_section = _section("6", _subsection("1", "old"), live_s2, attrs=attrs)
    source_sub = _subsection("1", "new")
    source_body = _section(
        "6",
        source_sub,
        _omission(),
        attrs={"lawvm_expression_payload_projection": "fi.expression_payload.operation_structure_projection.v1"},
    )
    # Expanded payload may omit live eId; identity remains on the live section.
    expanded = _section("6", source_sub, live_s2)
    prep = _make_preparation(
        compile_tree=_wrap_chapter_section("17", live_section),
        live_section=live_section,
        source_body=source_body,
        expanded=expanded,
        assigned=source_sub,
        leftovers=("2:2",),
    )
    assert isinstance(prep, SubsectionReplacePreparationFrame)


def test_preparation_rejects_section_trailing_plus_inner_omission() -> None:
    """Section omission does not authorize a nested inner omission hole."""
    live_s2 = _subsection("2", "carried")
    live_section = _section("6", _subsection("1", "old"), live_s2)
    base = _subsection("1", "new")
    mixed = replace(base, children=(_omission(), *base.children))
    source_body = _section("6", mixed, _omission())
    expanded = _section("6", mixed, live_s2)
    prep = _make_preparation(
        compile_tree=_wrap_chapter_section("17", live_section),
        live_section=live_section,
        source_body=source_body,
        expanded=expanded,
        assigned=mixed,
        leftovers=("2:2",),
    )
    assert isinstance(prep, tuple)
    assert any(
        r.code is SubsectionReplaceContextResidualCode.DOMAIN_OUTSIDE_INITIAL
        and "nested or non-terminal inner omission" in r.message
        for r in prep
    )


def test_preparation_rejects_terminal_inner_missing_num_nested_content() -> None:
    """Live NUM nested body is outside the finite domain / not conserved."""
    nested_num = IRNode(
        kind=IRNodeKind.NUM,
        text="1",
        children=(_content("UNSUPPLIED LIVE FACET"),),
    )
    live_para = IRNode(
        kind=IRNodeKind.PARAGRAPH,
        label="1",
        children=(nested_num, _content("live")),
    )
    live_body = IRNode(
        kind=IRNodeKind.SUBSECTION,
        label="1",
        children=(
            IRNode(kind=IRNodeKind.INTRO, text="intro"),
            live_para,
        ),
    )
    source_para = IRNode(
        kind=IRNodeKind.PARAGRAPH,
        label="1",
        children=(
            IRNode(kind=IRNodeKind.NUM, text="1"),
            _content("live"),
        ),
    )
    source_sub = IRNode(
        kind=IRNodeKind.SUBSECTION,
        label="1",
        children=(
            IRNode(kind=IRNodeKind.INTRO, text="intro"),
            source_para,
            _omission(),
        ),
    )
    live_section = _section("11", live_body)
    source_body = _section("11", source_sub)
    stripped = replace(source_sub, children=source_sub.children[:-1])
    expanded = _section("11", stripped)
    prep = _make_preparation(
        compile_tree=_wrap_chapter_section("17", live_section),
        live_section=live_section,
        source_body=source_body,
        expanded=expanded,
        assigned=stripped,
        leftovers=(),
        section="11",
        subsection="1",
    )
    assert isinstance(prep, tuple)
    assert any(
        (
            r.code is SubsectionReplaceContextResidualCode.DOMAIN_OUTSIDE_INITIAL
            and "num_has_nested_body" in r.message
        )
        or (
            r.code is SubsectionReplaceContextResidualCode.SOURCE_BODY_NOT_CONSERVED
            and "identical typed body facets" in r.message
        )
        for r in prep
    )


def test_preparation_rejects_identity_lane_divergence() -> None:
    """Preparation must reject when identity and stable lanes disagree."""
    live_s2 = _subsection("2", "carried")
    live_section = _section("6", _subsection("1", "old"), live_s2)
    source_sub = _subsection("1", "new")
    source_body = _section("6", source_sub, _omission())
    expanded = _section("6", source_sub, live_s2)
    assignment = _slot_assignment(
        op_id="op_1", assigned=source_sub, leftovers=("2:2",)
    )
    op = AmendmentOp(
        op_id="op_1",
        op_type=OpType.REPLACE,
        target_section="6",
        target_kind=TargetKind.SECTION,
        target_paragraph=1,
        target_chapter="17",
        source_statute="2013/910",
    )
    divergent = _subsection("1", "divergent identity lane")
    smap = assignment.subsec_map
    smap.assign(op, source_sub)
    smap._by_op_id[id(op)] = divergent
    target = (("chapter", "17"), ("section", "6"), ("subsection", "1"))
    prep = check_subsection_replace_context_preparation(
        source_body_before_expansion=source_body,
        live_section=live_section,
        expanded_payload=expanded,
        slot_assignment=assignment,
        op_id="op_1",
        target_canonical_path=target,
        compile_tree=_wrap_chapter_section("17", live_section),
        preparation_revision=0,
        lookup_snapshot_rev=0,
        source_work_id="2013/910",
        target_chapter="17",
        target_section="6",
        target_subsection="1",
        payload_completeness=PayloadCompletenessWitness(
            kind="fragmentary",
            reasons=("unassigned_sparse_payload_slots",),
            tail_policy="preserve_unstated_tail",
        ),
        process_call_token=object(),
    )
    assert isinstance(prep, tuple)
    assert any(
        r.code is SubsectionReplaceContextResidualCode.SLOT_POPULATION_MISMATCH
        and "resolution lanes diverge" in r.message
        for r in prep
    )


def test_preparation_rejects_foreign_stable_binding_outside_inventory() -> None:
    """Stable id mapped to a body outside expanded inventory Q is unaccounted."""
    live_s2 = _subsection("2", "carried")
    live_section = _section("6", _subsection("1", "old"), live_s2)
    source_sub = _subsection("1", "new")
    source_body = _section("6", source_sub, _omission())
    expanded = _section("6", source_sub, live_s2)
    assignment = _slot_assignment(
        op_id="op_1", assigned=source_sub, leftovers=("2:2",)
    )
    foreign_body = _subsection("9", "outside inventory Q")
    assignment.subsec_map.bind_stable_op_id("foreign", foreign_body)
    target = (("chapter", "17"), ("section", "6"), ("subsection", "1"))
    prep = check_subsection_replace_context_preparation(
        source_body_before_expansion=source_body,
        live_section=live_section,
        expanded_payload=expanded,
        slot_assignment=assignment,
        op_id="op_1",
        target_canonical_path=target,
        compile_tree=_wrap_chapter_section("17", live_section),
        preparation_revision=0,
        lookup_snapshot_rev=0,
        source_work_id="2013/910",
        target_chapter="17",
        target_section="6",
        target_subsection="1",
        payload_completeness=PayloadCompletenessWitness(
            kind="fragmentary",
            reasons=("unassigned_sparse_payload_slots",),
            tail_policy="preserve_unstated_tail",
        ),
        process_call_token=object(),
        group_op_count=1,
        action_is_replace=True,
    )
    assert isinstance(prep, tuple)
    assert any(
        r.code is SubsectionReplaceContextResidualCode.SLOT_POPULATION_MISMATCH
        and "outside the one-op inventory" in r.message
        for r in prep
    )


def test_fresh_rejects_identity_lane_divergence_from_stable_binding() -> None:
    """Identity-keyed and stable lanes must agree for the incoming member."""
    from types import SimpleNamespace
    from typing import cast

    from lawvm.finland.apply_ops_boundary import ApplyOpsRequest
    from lawvm.finland.apply_ops_executor import (
        _maybe_check_subsection_replace_context_account,
    )

    live_s2 = _subsection("2", "carried")
    live_section = _section("6", _subsection("1", "old"), live_s2)
    source_sub = _subsection("1", "new")
    source_body = _section("6", source_sub, _omission())
    expanded = _section("6", source_sub, live_s2)
    compile_tree = _wrap_chapter_section("17", live_section)
    token = object()
    prep = _make_preparation(
        compile_tree=compile_tree,
        live_section=live_section,
        source_body=source_body,
        expanded=expanded,
        assigned=source_sub,
        leftovers=("2:2",),
        process_token=token,
    )
    assert isinstance(prep, SubsectionReplacePreparationFrame)
    occurrence = prep.slot_assignment_occurrence
    assert isinstance(occurrence, SubsectionSlotAssignmentResult)
    rop = _subsection_replace_rop(
        assignment=occurrence,
        op_id=prep.op_id,
        chapter="17",
        section="6",
        subsection="1",
        payload=source_sub,
    )
    divergent_body = _subsection("1", "identity-lane divergent body")
    assert rop.slot_assignment is not None
    smap = rop.slot_assignment.subsec_map
    identity_key = id(rop.op)
    try:
        smap._by_op_id[identity_key] = divergent_body
        bundle = SubsectionReplaceCompileEvidenceBundle(
            compile_tree=prep.compile_tree,
            compile_revision=prep.preparation_revision,
            process_call_token=token,
            preparations=(prep,),
            is_main_compile=True,
        )
        account = _maybe_check_subsection_replace_context_account(
            request=cast(
                ApplyOpsRequest,
                SimpleNamespace(
                    subsection_replace_compile_evidence=bundle,
                    subsection_replace_sealed_process_call_token=token,
                    subsection_replace_sealed_compile_tree=prep.compile_tree,
                    subsection_replace_sealed_compile_revision=prep.preparation_revision,
                ),
            ),
            source_rop=rop,
            state_before_ir=prep.compile_tree,
            process_before_revision=0,
            process_after_revision=1,
            landed_evidence=None,
            bound_migration_events=(),
            group_member_evidence_out=[],
            findings_out=[],
        )
        assert account is not None
        assert account.outcome == "unresolved"
        assert any(
            r.code is SubsectionReplaceContextResidualCode.SLOT_POPULATION_MISMATCH
            and "resolution lanes diverge" in r.message
            for r in account.residuals
        )
    finally:
        smap._by_op_id.pop(identity_key, None)


def test_preparation_rejects_foreign_stable_op_in_assignment_map() -> None:
    """Extra stable binding for a foreign op on a carried sibling is contradictory."""
    live_s2 = _subsection("2", "carried")
    live_section = _section("6", _subsection("1", "old"), live_s2)
    source_sub = _subsection("1", "new")
    source_body = _section("6", source_sub, _omission())
    expanded = _section("6", source_sub, live_s2)
    assignment = _slot_assignment(
        op_id="op_1", assigned=source_sub, leftovers=("2:2",)
    )
    assignment.subsec_map.bind_stable_op_id("foreign_op", live_s2)
    target = (("chapter", "17"), ("section", "6"), ("subsection", "1"))
    token = object()
    prep = check_subsection_replace_context_preparation(
        source_body_before_expansion=source_body,
        live_section=live_section,
        expanded_payload=expanded,
        slot_assignment=assignment,
        op_id="op_1",
        target_canonical_path=target,
        compile_tree=_wrap_chapter_section("17", live_section),
        preparation_revision=0,
        lookup_snapshot_rev=0,
        source_work_id="2013/910",
        target_chapter="17",
        target_section="6",
        target_subsection="1",
        payload_completeness=PayloadCompletenessWitness(
            kind="fragmentary",
            reasons=("unassigned_sparse_payload_slots",),
            tail_policy="preserve_unstated_tail",
        ),
        process_call_token=token,
    )
    assert isinstance(prep, tuple)
    assert any(
        r.code is SubsectionReplaceContextResidualCode.SLOT_POPULATION_MISMATCH
        and "contradictory op_id binding" in r.message
        for r in prep
    )


def test_preparation_rejects_source_subsection_label_unbound_to_target() -> None:
    """Source label 9 does not bind target subsection 1 without a witness."""
    live_s2 = _subsection("2", "carried")
    live_section = _section("6", _subsection("1", "old"), live_s2)
    source_sub = _subsection("9", "new")
    source_body = _section("6", source_sub, _omission())
    expanded = _section("6", source_sub, live_s2)
    prep = _make_preparation(
        compile_tree=_wrap_chapter_section("17", live_section),
        live_section=live_section,
        source_body=source_body,
        expanded=expanded,
        assigned=source_sub,
        leftovers=("2:2",),
        subsection="1",
    )
    assert isinstance(prep, tuple)
    assert any(
        r.code is SubsectionReplaceContextResidualCode.SOURCE_OCCURRENCE_UNBOUND
        and "does not bind to the resolved target subsection" in r.message
        for r in prep
    )


def test_fresh_rejects_foreign_muutos_only_lane() -> None:
    """Foreign muutos_ir cannot pass when amend_sub_ir still joins assigned."""
    live_s2 = _subsection("2", "carried")
    live_section = _section("6", _subsection("1", "old"), live_s2)
    source_sub = _subsection("1", "new")
    source_body = _section("6", source_sub, _omission())
    expanded = _section("6", source_sub, live_s2)
    compile_tree = _wrap_chapter_section("17", live_section)
    token = object()
    prep = _make_preparation(
        compile_tree=compile_tree,
        live_section=live_section,
        source_body=source_body,
        expanded=expanded,
        assigned=source_sub,
        leftovers=("2:2",),
        process_token=token,
    )
    assert isinstance(prep, SubsectionReplacePreparationFrame)
    occurrence = prep.slot_assignment_occurrence
    assert isinstance(occurrence, SubsectionSlotAssignmentResult)
    rop = _subsection_replace_rop(
        assignment=occurrence,
        op_id=prep.op_id,
        chapter="17",
        section="6",
        subsection="1",
        payload=source_sub,
    )
    foreign_muutos = _subsection("1", "FOREIGN MUOTOS ONLY")
    hostile = replace(
        rop,
        muutos_ir=foreign_muutos,
        amend_sub_ir=source_sub,
    )
    validation = _capture_validation(
        before_tree=compile_tree,
        validation_revision=0,
        rop=rop,
        process_token=token,
    )
    residuals = check_fresh_preparation_transport(
        prep, validation, (), source_rop=hostile
    )
    assert residuals
    assert any(
        r.code is SubsectionReplaceContextResidualCode.PREPARATION_OCCURRENCE_MISMATCH
        and "muutos_ir" in r.message
        for r in residuals
    )


def test_fresh_accepts_section_shaped_muutos_matching_expanded_payload() -> None:
    """Honest FI shape: amend joins assigned; muutos is the expanded section."""
    live_s2 = _subsection("2", "carried")
    live_section = _section("6", _subsection("1", "old"), live_s2)
    source_sub = _subsection("1", "new")
    source_body = _section("6", source_sub, _omission())
    expanded = _section("6", source_sub, live_s2)
    compile_tree = _wrap_chapter_section("17", live_section)
    token = object()
    prep = _make_preparation(
        compile_tree=compile_tree,
        live_section=live_section,
        source_body=source_body,
        expanded=expanded,
        assigned=source_sub,
        leftovers=("2:2",),
        process_token=token,
    )
    assert isinstance(prep, SubsectionReplacePreparationFrame)
    occurrence = prep.slot_assignment_occurrence
    assert isinstance(occurrence, SubsectionSlotAssignmentResult)
    rop = _subsection_replace_rop(
        assignment=occurrence,
        op_id=prep.op_id,
        chapter="17",
        section="6",
        subsection="1",
        payload=source_sub,
    )
    honest = replace(
        rop,
        amend_sub_ir=source_sub,
        muutos_ir=prep.expanded_payload,
    )
    validation = _capture_validation(
        before_tree=compile_tree,
        validation_revision=0,
        rop=honest,
        process_token=token,
    )
    residuals = check_fresh_preparation_transport(
        prep, validation, (), source_rop=honest
    )
    assert residuals == ()


def test_fresh_rejects_foreign_operation_source_anchor() -> None:
    """Same statute/payload cannot substitute a foreign OperationSource anchor."""
    live_s2 = _subsection("2", "carried")
    live_section = _section("6", _subsection("1", "old"), live_s2)
    source_sub = _subsection("1", "new")
    source_body = _section("6", source_sub, _omission())
    expanded = _section("6", source_sub, live_s2)
    compile_tree = _wrap_chapter_section("17", live_section)
    token = object()
    honest_source = OperationSource(
        statute_id="2013/910",
        raw_text="honest clause",
        source_anchor=SourceAnchor(
            source_artifact_id="2013/910",
            byte_offset=0,
            byte_len=13,
            quote_hash="sha256:"
            + "0" * 64,
        ),
    )
    prep = _make_preparation(
        compile_tree=compile_tree,
        live_section=live_section,
        source_body=source_body,
        expanded=expanded,
        assigned=source_sub,
        leftovers=("2:2",),
        process_token=token,
        operation_source=honest_source,
    )
    assert isinstance(prep, SubsectionReplacePreparationFrame)
    occurrence = prep.slot_assignment_occurrence
    assert isinstance(occurrence, SubsectionSlotAssignmentResult)
    rop = _subsection_replace_rop(
        assignment=occurrence,
        op_id=prep.op_id,
        chapter="17",
        section="6",
        subsection="1",
        payload=source_sub,
        operation_source=honest_source,
    )
    validation = _capture_validation(
        before_tree=compile_tree,
        validation_revision=0,
        rop=rop,
        process_token=token,
    )
    foreign_source = OperationSource(
        statute_id="2013/910",
        raw_text="honest clause",
        source_anchor=SourceAnchor(
            source_artifact_id="2013/910",
            byte_offset=99,
            byte_len=13,
            quote_hash="sha256:"
            + "f" * 64,
        ),
    )
    hostile = replace(rop, _op_source_override=foreign_source)
    residuals = check_fresh_preparation_transport(
        prep, validation, (), source_rop=hostile
    )
    assert residuals
    assert any(
        r.code
        in (
            SubsectionReplaceContextResidualCode.VALIDATION_FRAME_MISMATCH,
            SubsectionReplaceContextResidualCode.PREPARATION_OCCURRENCE_MISMATCH,
        )
        and "operation source" in r.message
        for r in residuals
    )


def test_fresh_rejects_foreign_operation_source_when_validation_echoes_hostile() -> None:
    """Foreign OperationSource at helper entry cannot match via validation self-echo."""
    live_s2 = _subsection("2", "carried")
    live_section = _section("6", _subsection("1", "old"), live_s2)
    source_sub = _subsection("1", "new")
    source_body = _section("6", source_sub, _omission())
    expanded = _section("6", source_sub, live_s2)
    compile_tree = _wrap_chapter_section("17", live_section)
    token = object()
    honest_source = OperationSource(
        statute_id="2013/910",
        raw_text="honest clause",
        source_anchor=SourceAnchor(
            source_artifact_id="2013/910",
            byte_offset=0,
            byte_len=13,
            quote_hash="sha256:" + "0" * 64,
        ),
    )
    foreign_source = OperationSource(
        statute_id="2013/910",
        raw_text="honest clause",
        source_anchor=SourceAnchor(
            source_artifact_id="2013/910",
            byte_offset=99,
            byte_len=13,
            quote_hash="sha256:" + "f" * 64,
        ),
    )
    prep = _make_preparation(
        compile_tree=compile_tree,
        live_section=live_section,
        source_body=source_body,
        expanded=expanded,
        assigned=source_sub,
        leftovers=("2:2",),
        process_token=token,
        operation_source=honest_source,
    )
    assert isinstance(prep, SubsectionReplacePreparationFrame)
    occurrence = prep.slot_assignment_occurrence
    assert isinstance(occurrence, SubsectionSlotAssignmentResult)
    rop = _subsection_replace_rop(
        assignment=occurrence,
        op_id=prep.op_id,
        chapter="17",
        section="6",
        subsection="1",
        payload=source_sub,
        operation_source=honest_source,
    )
    hostile = replace(rop, _op_source_override=foreign_source)
    validation = _capture_validation(
        before_tree=compile_tree,
        validation_revision=0,
        rop=hostile,
        process_token=token,
    )
    residuals = check_fresh_preparation_transport(
        prep, validation, (), source_rop=hostile
    )
    assert residuals
    assert any(
        r.code is SubsectionReplaceContextResidualCode.VALIDATION_FRAME_MISMATCH
        and "preparation-retained provenance" in r.message
        for r in residuals
    )


def test_accounted_validation_slot_assignment_sealed() -> None:
    """Successful accounts must not expose a mutable assignment map."""
    live_s2 = _subsection("2", "carried")
    live_section = _section("6", _subsection("1", "old"), live_s2)
    source_sub = _subsection("1", "new", attrs={"eId": "replacement"})
    source_body = _section("6", source_sub, _omission())
    expanded = _section("6", source_sub, live_s2)
    compile_tree = _wrap_chapter_section("17", live_section)
    token = object()
    prep = _make_preparation(
        compile_tree=compile_tree,
        live_section=live_section,
        source_body=source_body,
        expanded=expanded,
        assigned=source_sub,
        leftovers=("2:2",),
        process_token=token,
    )
    assert isinstance(prep, SubsectionReplacePreparationFrame)
    occurrence = prep.slot_assignment_occurrence
    assert isinstance(occurrence, SubsectionSlotAssignmentResult)
    rop = _subsection_replace_rop(
        assignment=occurrence,
        op_id=prep.op_id,
        chapter="17",
        section="6",
        subsection="1",
        payload=source_sub,
    )
    validation = _capture_validation(
        before_tree=compile_tree,
        validation_revision=0,
        rop=rop,
        process_token=token,
    )
    storage = (("chapter", "17"), ("section", "6"), ("subsection", "1"))
    after = tree_ops.replace_at(compile_tree, storage, source_sub)
    receipt, audit = _accounted_subsection_replace_evidence(
        op_id=prep.op_id,
        bound=storage,
        before=compile_tree,
        after=after,
    )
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
    assert account.accounted
    assert account.validation is not None
    retained = account.validation.slot_assignment.for_stable_op_id(prep.op_id)
    assert retained is not None
    assert retained.children[0].text == "new"
    with pytest.raises(TypeError, match="sealed"):
        account.validation.slot_assignment.subsec_map.bind_stable_op_id(
            prep.op_id, _subsection("1", "mutated-after-account")
        )
    retained_after = account.validation.slot_assignment.for_stable_op_id(prep.op_id)
    assert retained_after is not None
    assert retained_after.children[0].text == "new"


def test_fresh_rejects_foreign_payload_same_assignment() -> None:
    """Borrowing the assignment object cannot substitute a foreign payload."""
    live_s2 = _subsection("2", "carried")
    live_section = _section("6", _subsection("1", "old"), live_s2)
    source_sub = _subsection("1", "new")
    source_body = _section("6", source_sub, _omission())
    expanded = _section("6", source_sub, live_s2)
    compile_tree = _wrap_chapter_section("17", live_section)
    token = object()
    prep = _make_preparation(
        compile_tree=compile_tree,
        live_section=live_section,
        source_body=source_body,
        expanded=expanded,
        assigned=source_sub,
        leftovers=("2:2",),
        process_token=token,
    )
    assert isinstance(prep, SubsectionReplacePreparationFrame)
    occurrence = prep.slot_assignment_occurrence
    assert isinstance(occurrence, SubsectionSlotAssignmentResult)
    rop = _subsection_replace_rop(
        assignment=occurrence,
        op_id=prep.op_id,
        chapter="17",
        section="6",
        subsection="1",
        payload=source_sub,
    )
    foreign = _subsection("1", "FOREIGN PAYLOAD")
    hostile = replace(rop, muutos_ir=foreign, amend_sub_ir=foreign)
    validation = _capture_validation(
        before_tree=compile_tree,
        validation_revision=0,
        rop=rop,
        process_token=token,
    )
    residuals = check_fresh_preparation_transport(
        prep, validation, (), source_rop=hostile
    )
    assert residuals
    assert any(
        r.code is SubsectionReplaceContextResidualCode.PREPARATION_OCCURRENCE_MISMATCH
        and "does not join the retained assigned replacement" in r.message
        for r in residuals
    )


def test_fresh_rejects_unvalidated_normalization_witness_ids() -> None:
    live_s2 = _subsection("2", "carried")
    live_section = _section("6", _subsection("1", "old"), live_s2)
    source_sub = _subsection("1", "new")
    source_body = _section("6", source_sub, _omission())
    expanded = _section("6", source_sub, live_s2)
    compile_tree = _wrap_chapter_section("17", live_section)
    token = object()
    prep = _make_preparation(
        compile_tree=compile_tree,
        live_section=live_section,
        source_body=source_body,
        expanded=expanded,
        assigned=source_sub,
        leftovers=("2:2",),
        process_token=token,
    )
    assert isinstance(prep, SubsectionReplacePreparationFrame)
    unbound = replace(prep, normalization_witness_ids=("unverified_witness",))
    occurrence = prep.slot_assignment_occurrence
    assert isinstance(occurrence, SubsectionSlotAssignmentResult)
    rop = _subsection_replace_rop(
        assignment=occurrence,
        op_id=prep.op_id,
        chapter="17",
        section="6",
        subsection="1",
        payload=source_sub,
    )
    validation = _capture_validation(
        before_tree=compile_tree,
        validation_revision=0,
        rop=rop,
        process_token=token,
    )
    residuals = check_fresh_preparation_transport(
        unbound, validation, (), source_rop=rop
    )
    assert residuals
    assert any(
        r.code is SubsectionReplaceContextResidualCode.PREPARATION_DEPENDENCY_UNACCOUNTED
        and "normalization witness ids" in r.message
        for r in residuals
    )


def test_fresh_rejects_prefix_foreign_member_op_id() -> None:
    live_s2 = _subsection("2", "carried")
    live_section = _section("6", _subsection("1", "old"), live_s2)
    source_sub = _subsection("1", "new")
    source_body = _section("6", source_sub, _omission())
    expanded = _section("6", source_sub, live_s2)
    unrelated = _section("38", _subsection("1", "other"))
    compile_tree = IRNode(
        kind=IRNodeKind.HCONTAINER,
        children=(
            IRNode(kind=IRNodeKind.CHAPTER, label="5", children=(unrelated,)),
            IRNode(kind=IRNodeKind.CHAPTER, label="17", children=(live_section,)),
        ),
    )
    token = object()
    prep = _make_preparation(
        compile_tree=compile_tree,
        live_section=live_section,
        source_body=source_body,
        expanded=expanded,
        assigned=source_sub,
        leftovers=("2:2",),
        process_token=token,
    )
    assert isinstance(prep, SubsectionReplacePreparationFrame)
    other_path = (("chapter", "5"), ("section", "38"), ("subsection", "1"))
    after_first = tree_ops.replace_at(
        compile_tree, other_path, _subsection("1", "new other")
    )
    step = _prefix_slice(
        op_id="prior",
        before=compile_tree,
        after=after_first,
        before_rev=0,
        bound=other_path,
    )
    occurrence = prep.slot_assignment_occurrence
    assert isinstance(occurrence, SubsectionSlotAssignmentResult)
    rop = _subsection_replace_rop(
        assignment=occurrence,
        op_id=prep.op_id,
        chapter="17",
        section="6",
        subsection="1",
        payload=source_sub,
    )
    validation = _capture_validation(
        before_tree=after_first,
        validation_revision=1,
        rop=rop,
        process_token=token,
    )
    residuals = check_fresh_preparation_transport(
        prep,
        validation,
        (replace(step, op_id="foreign_member"),),
        source_rop=rop,
    )
    assert residuals
    assert any(
        r.code is SubsectionReplaceContextResidualCode.PREPARATION_TRANSPORT_INCOMPLETE
        and "prefix member op_id does not pair with retained write receipt" in r.message
        for r in residuals
    )


def test_fresh_rejects_prefix_unresolved_foreign_mutation() -> None:
    live_s2 = _subsection("2", "carried")
    live_section = _section("6", _subsection("1", "old"), live_s2)
    source_sub = _subsection("1", "new")
    source_body = _section("6", source_sub, _omission())
    expanded = _section("6", source_sub, live_s2)
    unrelated = _section("38", _subsection("1", "other"))
    compile_tree = IRNode(
        kind=IRNodeKind.HCONTAINER,
        children=(
            IRNode(kind=IRNodeKind.CHAPTER, label="5", children=(unrelated,)),
            IRNode(kind=IRNodeKind.CHAPTER, label="17", children=(live_section,)),
        ),
    )
    token = object()
    prep = _make_preparation(
        compile_tree=compile_tree,
        live_section=live_section,
        source_body=source_body,
        expanded=expanded,
        assigned=source_sub,
        leftovers=("2:2",),
        process_token=token,
    )
    assert isinstance(prep, SubsectionReplacePreparationFrame)
    other_path = (("chapter", "5"), ("section", "38"), ("subsection", "1"))
    after_first = tree_ops.replace_at(
        compile_tree, other_path, _subsection("1", "new other")
    )
    step = _prefix_slice(
        op_id="prior",
        before=compile_tree,
        after=after_first,
        before_rev=0,
        bound=other_path,
    )
    unknown = (("chapter", "999"), ("section", "999"), ("subsection", "1"))
    protected = (("chapter", "17"), ("section", "6"), ("subsection", "1"))
    event = MutationEvent(
        op_id="foreign_event",
        source_statute="2099/999",
        action="replace",
        helper="review",
        outcome="failed",
        resolved_target_path=protected,
        replaced_paths=(unknown,),
    )
    bad_step = replace(
        step,
        mutation_events=(event,),
        mutation_evidence_status=PrefixMigrationEvidenceStatus.RETAINED_NONEMPTY,
    )
    occurrence = prep.slot_assignment_occurrence
    assert isinstance(occurrence, SubsectionSlotAssignmentResult)
    rop = _subsection_replace_rop(
        assignment=occurrence,
        op_id=prep.op_id,
        chapter="17",
        section="6",
        subsection="1",
        payload=source_sub,
    )
    validation = _capture_validation(
        before_tree=after_first,
        validation_revision=1,
        rop=rop,
        process_token=token,
    )
    residuals = check_fresh_preparation_transport(
        prep, validation, (bad_step,), source_rop=rop
    )
    assert residuals
    assert any(
        r.code
        in {
            SubsectionReplaceContextResidualCode.PREPARATION_TRANSPORT_INCOMPLETE,
            SubsectionReplaceContextResidualCode.PREPARATION_DEPENDENCY_UNACCOUNTED,
            SubsectionReplaceContextResidualCode.PREPARATION_DEPENDENCY_TOUCHED,
        }
        for r in residuals
    )


def _foreign_prefix_fresh_scaffold(*, same_chapter: bool = False) -> tuple[
    SubsectionReplacePreparationFrame,
    SubsectionReplaceValidationFrame,
    SubsectionReplacePrefixMemberSlice,
    tuple[tuple[str, str], ...],
    ResolvedOp,
]:
    live_s2 = _subsection("2", "carried")
    live_section = _section("6", _subsection("1", "old"), live_s2)
    source_sub = _subsection("1", "new")
    source_body = _section("6", source_sub, _omission())
    expanded = _section("6", source_sub, live_s2)
    unrelated = _section("38", _subsection("1", "other"))
    chapters = (
        (IRNode(kind=IRNodeKind.CHAPTER, label="17", children=(live_section, unrelated)),)
        if same_chapter
        else (
            IRNode(kind=IRNodeKind.CHAPTER, label="5", children=(unrelated,)),
            IRNode(kind=IRNodeKind.CHAPTER, label="17", children=(live_section,)),
        )
    )
    compile_tree = IRNode(kind=IRNodeKind.HCONTAINER, children=chapters)
    token = object()
    prep = _make_preparation(
        compile_tree=compile_tree,
        live_section=live_section,
        source_body=source_body,
        expanded=expanded,
        assigned=source_sub,
        leftovers=("2:2",),
        process_token=token,
    )
    assert isinstance(prep, SubsectionReplacePreparationFrame)
    other_path = (
        (("chapter", "17"), ("section", "38"))
        if same_chapter
        else (("chapter", "5"), ("section", "38"), ("subsection", "1"))
    )
    replacement = _subsection("1", "new other")
    after_first = tree_ops.replace_at(
        compile_tree, other_path, _section("38", replacement) if same_chapter else replacement
    )
    step = _prefix_slice(
        op_id="prior",
        before=compile_tree,
        after=after_first,
        before_rev=0,
        bound=other_path,
    )
    occurrence = prep.slot_assignment_occurrence
    assert isinstance(occurrence, SubsectionSlotAssignmentResult)
    rop = _subsection_replace_rop(
        assignment=occurrence,
        op_id=prep.op_id,
        chapter="17",
        section="6",
        subsection="1",
        payload=source_sub,
    )
    validation = _capture_validation(
        before_tree=after_first,
        validation_revision=1,
        rop=rop,
        process_token=token,
    )
    return prep, validation, step, other_path, rop


def _honest_foreign_applied_event(
    step: SubsectionReplacePrefixMemberSlice,
    other_path: tuple[tuple[str, str], ...],
    **overrides: object,
) -> MutationEvent:
    base = MutationEvent(
        op_id=step.op_id,
        source_statute="2013/910",
        action="replace",
        helper="review",
        outcome="applied",
        resolved_target_path=other_path,
        replaced_paths=(other_path,),
    )
    return replace(base, **overrides)


def _fresh_prefix_residuals_for_event(
    event: MutationEvent,
) -> tuple[SubsectionReplaceContextResidual, ...]:
    prep, validation, step, _, rop = _foreign_prefix_fresh_scaffold()
    bad_step = replace(
        step,
        mutation_events=(event,),
        mutation_evidence_status=PrefixMigrationEvidenceStatus.RETAINED_NONEMPTY,
    )
    return check_fresh_preparation_transport(
        prep, validation, (bad_step,), source_rop=rop
    )


def _assert_preparation_dependency_unaccounted(
    residuals: tuple[SubsectionReplaceContextResidual, ...],
    *,
    missing_evidence: str | None = None,
) -> None:
    assert residuals
    matches = [
        r
        for r in residuals
        if r.code is SubsectionReplaceContextResidualCode.PREPARATION_DEPENDENCY_UNACCOUNTED
    ]
    assert matches
    if missing_evidence is not None:
        assert any(r.missing_evidence == missing_evidence for r in matches)


def test_fresh_rejects_prefix_unknown_created_path() -> None:
    _, _, step, other_path, _ = _foreign_prefix_fresh_scaffold()
    unknown = (("chapter", "999"), ("section", "999"), ("subsection", "1"))
    event = _honest_foreign_applied_event(
        step, other_path, created_paths=(unknown,)
    )
    residuals = _fresh_prefix_residuals_for_event(event)
    _assert_preparation_dependency_unaccounted(
        residuals, missing_evidence="mutation_event.created_paths"
    )


def test_fresh_rejects_prefix_unknown_removed_path() -> None:
    _, _, step, other_path, _ = _foreign_prefix_fresh_scaffold()
    unknown = (("chapter", "999"), ("section", "999"), ("subsection", "1"))
    event = _honest_foreign_applied_event(
        step, other_path, removed_paths=(unknown,)
    )
    residuals = _fresh_prefix_residuals_for_event(event)
    _assert_preparation_dependency_unaccounted(
        residuals, missing_evidence="mutation_event.removed_paths"
    )


def test_fresh_rejects_prefix_unknown_resolved_target() -> None:
    _, _, step, other_path, _ = _foreign_prefix_fresh_scaffold()
    unknown = (("chapter", "999"), ("section", "999"), ("subsection", "1"))
    event = _honest_foreign_applied_event(
        step, other_path, resolved_target_path=unknown
    )
    residuals = _fresh_prefix_residuals_for_event(event)
    _assert_preparation_dependency_unaccounted(
        residuals, missing_evidence="mutation_event.resolved_target_path"
    )


def test_fresh_rejects_prefix_ancestor_resolved_target() -> None:
    """Ancestor of the protected section is a relevant touch, not a free miss."""
    _, _, step, other_path, _ = _foreign_prefix_fresh_scaffold()
    ancestor = (("chapter", "17"),)
    event = _honest_foreign_applied_event(
        step, other_path, resolved_target_path=ancestor
    )
    residuals = _fresh_prefix_residuals_for_event(event)
    assert residuals
    assert any(
        r.code
        in {
            SubsectionReplaceContextResidualCode.PREPARATION_DEPENDENCY_TOUCHED,
            SubsectionReplaceContextResidualCode.PREPARATION_DEPENDENCY_UNACCOUNTED,
        }
        for r in residuals
    )


def test_fresh_rejects_prefix_foreign_event_source() -> None:
    _, _, step, other_path, _ = _foreign_prefix_fresh_scaffold()
    event = _honest_foreign_applied_event(step, other_path, source_statute="2099/999")
    residuals = _fresh_prefix_residuals_for_event(event)
    _assert_preparation_dependency_unaccounted(residuals)


def test_fresh_rejects_prefix_unknown_receipt_created_path() -> None:
    prep, validation, step, other_path, rop = _foreign_prefix_fresh_scaffold()
    event = _honest_foreign_applied_event(step, other_path)
    unknown = (("chapter", "999"), ("section", "999"), ("subsection", "1"))
    hostile_receipt = replace(step.write_receipt, created_paths=(unknown,))
    bad_step = replace(
        step,
        write_receipt=hostile_receipt,
        mutation_events=(event,),
        mutation_evidence_status=PrefixMigrationEvidenceStatus.RETAINED_NONEMPTY,
    )
    residuals = check_fresh_preparation_transport(
        prep, validation, (bad_step,), source_rop=rop
    )
    _assert_preparation_dependency_unaccounted(
        residuals, missing_evidence="write_receipt.created_paths"
    )


def test_preparation_rejects_terminal_inner_subsection_num_shell_descendant() -> None:
    """Nested body under a subsection-level NUM shell is outside the domain."""
    hidden_num = IRNode(
        kind=IRNodeKind.NUM,
        text="1",
        children=(_content("LIVE FACET NOT SUPPLIED"),),
    )
    live_body = IRNode(
        kind=IRNodeKind.SUBSECTION,
        label="1",
        children=(hidden_num, _content("old")),
    )
    source_sub = IRNode(
        kind=IRNodeKind.SUBSECTION,
        label="1",
        children=(_content("new"), _omission()),
    )
    live_s2 = _subsection("2", "carried")
    live_section = _section("6", live_body, live_s2)
    stripped = replace(source_sub, children=source_sub.children[:-1])
    source_body = _section("6", source_sub)
    expanded = _section("6", stripped, live_s2)
    prep = _make_preparation(
        compile_tree=_wrap_chapter_section("17", live_section),
        live_section=live_section,
        source_body=source_body,
        expanded=expanded,
        assigned=stripped,
        leftovers=("2:2",),
    )
    assert isinstance(prep, tuple)
    assert any(
        r.code is SubsectionReplaceContextResidualCode.DOMAIN_OUTSIDE_INITIAL
        and "num_has_nested_body" in r.message
        for r in prep
    )


def test_accounted_preparation_occurrence_sealed_on_success() -> None:
    """Returned preparation occurrence must not alias caller workspace."""
    live_s2 = _subsection("2", "carried")
    live_section = _section("6", _subsection("1", "old"), live_s2)
    source_sub = _subsection("1", "new", attrs={"eId": "replacement"})
    source_body = _section("6", source_sub, _omission())
    expanded = _section("6", source_sub, live_s2)
    compile_tree = _wrap_chapter_section("17", live_section)
    token = object()
    assignment = _slot_assignment(op_id="op_1", assigned=source_sub, leftovers=("2:2",))
    target = (("chapter", "17"), ("section", "6"), ("subsection", "1"))
    prep_result = check_subsection_replace_context_preparation(
        source_body_before_expansion=source_body,
        live_section=live_section,
        expanded_payload=expanded,
        slot_assignment=assignment,
        op_id="op_1",
        target_canonical_path=target,
        compile_tree=compile_tree,
        preparation_revision=0,
        lookup_snapshot_rev=0,
        source_work_id="2013/910",
        target_chapter="17",
        target_section="6",
        target_subsection="1",
        payload_completeness=PayloadCompletenessWitness(
            kind="fragmentary",
            reasons=("unassigned_sparse_payload_slots",),
            tail_policy="preserve_unstated_tail",
        ),
        process_call_token=token,
        group_op_count=1,
        action_is_replace=True,
    )
    assert isinstance(prep_result, SubsectionReplacePreparationFrame)
    prep = prep_result
    occurrence = prep.slot_assignment_occurrence
    assert isinstance(occurrence, SubsectionSlotAssignmentResult)
    assert occurrence is assignment
    rop = _subsection_replace_rop(
        assignment=occurrence,
        op_id=prep.op_id,
        chapter="17",
        section="6",
        subsection="1",
        payload=source_sub,
    )
    validation = _capture_validation(
        before_tree=compile_tree,
        validation_revision=0,
        rop=rop,
        process_token=token,
    )
    storage = (("chapter", "17"), ("section", "6"), ("subsection", "1"))
    after = tree_ops.replace_at(compile_tree, storage, source_sub)
    receipt, audit = _accounted_subsection_replace_evidence(
        op_id=prep.op_id,
        bound=storage,
        before=compile_tree,
        after=after,
    )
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
    assert account.accounted
    assert account.preparation is not None
    retained_occurrence = account.preparation.slot_assignment_occurrence
    assert isinstance(retained_occurrence, SubsectionSlotAssignmentResult)
    assert retained_occurrence is not assignment
    assert retained_occurrence is account.preparation.slot_assignment
    assignment.subsec_map.bind_stable_op_id(
        prep.op_id, _subsection("1", "caller-mutated-after-account")
    )
    retained = account.preparation.slot_assignment.for_stable_op_id(prep.op_id)
    assert retained is not None
    assert retained.children[0].text == "new"


def test_fresh_rejects_foreign_identity_only_assignment_entry() -> None:
    """Identity-only foreign bindings must not hide behind stable-map equality."""
    from types import SimpleNamespace
    from typing import cast

    from lawvm.finland.apply_ops_boundary import ApplyOpsRequest
    from lawvm.finland.apply_ops_executor import (
        _maybe_check_subsection_replace_context_account,
    )
    from lawvm.finland.ops import AmendmentOp, OpType, TargetKind

    live_s2 = _subsection("2", "carried")
    live_section = _section("6", _subsection("1", "old"), live_s2)
    source_sub = _subsection("1", "new")
    source_body = _section("6", source_sub, _omission())
    expanded = _section("6", source_sub, live_s2)
    compile_tree = _wrap_chapter_section("17", live_section)
    token = object()
    prep = _make_preparation(
        compile_tree=compile_tree,
        live_section=live_section,
        source_body=source_body,
        expanded=expanded,
        assigned=source_sub,
        leftovers=("2:2",),
        process_token=token,
    )
    assert isinstance(prep, SubsectionReplacePreparationFrame)
    occurrence = prep.slot_assignment_occurrence
    assert isinstance(occurrence, SubsectionSlotAssignmentResult)
    rop = _subsection_replace_rop(
        assignment=occurrence,
        op_id=prep.op_id,
        chapter="17",
        section="6",
        subsection="1",
        payload=source_sub,
    )
    foreign_op = AmendmentOp(
        op_id="foreign",
        op_type=OpType.REPLACE,
        target_section="6",
        target_kind=TargetKind.SECTION,
        target_paragraph=9,
        target_chapter="17",
        source_statute="2013/910",
    )
    foreign_body = _subsection("9", "absent from inventory")
    assert rop.slot_assignment is not None
    smap = rop.slot_assignment.subsec_map
    identity_key = id(foreign_op)
    try:
        # Identity-only bind: public __setitem__ without stable-id crosswalk.
        smap[foreign_op] = foreign_body
        assert identity_key in smap._by_op_id
        assert "foreign" not in smap._by_stable_op_id
        bundle = SubsectionReplaceCompileEvidenceBundle(
            compile_tree=prep.compile_tree,
            compile_revision=prep.preparation_revision,
            process_call_token=token,
            preparations=(prep,),
            is_main_compile=True,
        )
        account = _maybe_check_subsection_replace_context_account(
            request=cast(
                ApplyOpsRequest,
                SimpleNamespace(
                    subsection_replace_compile_evidence=bundle,
                    subsection_replace_sealed_process_call_token=token,
                    subsection_replace_sealed_compile_tree=prep.compile_tree,
                    subsection_replace_sealed_compile_revision=prep.preparation_revision,
                ),
            ),
            source_rop=rop,
            state_before_ir=prep.compile_tree,
            process_before_revision=0,
            process_after_revision=1,
            landed_evidence=None,
            bound_migration_events=(),
            group_member_evidence_out=[],
            findings_out=[],
        )
        assert account is not None
        assert account.outcome == "unresolved"
        assert any(
            r.code is SubsectionReplaceContextResidualCode.SLOT_POPULATION_MISMATCH
            and "identity map binds a body outside the one-op inventory" in r.message
            for r in account.residuals
        )
    finally:
        smap._by_op_id.pop(identity_key, None)


def test_fresh_rejects_prefix_unknown_consumed_path() -> None:
    _, _, step, other_path, _ = _foreign_prefix_fresh_scaffold()
    unknown = (("chapter", "999"), ("section", "999"), ("subsection", "1"))
    event = _honest_foreign_applied_event(
        step, other_path, consumed_paths=(unknown,)
    )
    residuals = _fresh_prefix_residuals_for_event(event)
    _assert_preparation_dependency_unaccounted(
        residuals, missing_evidence="mutation_event.consumed_paths"
    )


def test_fresh_rejects_prefix_unknown_placeholder_created_path() -> None:
    _, _, step, other_path, _ = _foreign_prefix_fresh_scaffold()
    unknown = (("chapter", "999"), ("section", "999"), ("subsection", "1"))
    event = _honest_foreign_applied_event(
        step, other_path, placeholder_created_paths=(unknown,)
    )
    residuals = _fresh_prefix_residuals_for_event(event)
    _assert_preparation_dependency_unaccounted(
        residuals, missing_evidence="mutation_event.placeholder_created_paths"
    )


def test_fresh_rejects_prefix_unknown_placeholder_consumed_path() -> None:
    _, _, step, other_path, _ = _foreign_prefix_fresh_scaffold()
    unknown = (("chapter", "999"), ("section", "999"), ("subsection", "1"))
    event = _honest_foreign_applied_event(
        step, other_path, placeholder_consumed_paths=(unknown,)
    )
    residuals = _fresh_prefix_residuals_for_event(event)
    _assert_preparation_dependency_unaccounted(
        residuals, missing_evidence="mutation_event.placeholder_consumed_paths"
    )


def test_fresh_rejects_prefix_non_replace_action() -> None:
    _, _, step, other_path, _ = _foreign_prefix_fresh_scaffold()
    event = _honest_foreign_applied_event(step, other_path, action="repeal")
    residuals = _fresh_prefix_residuals_for_event(event)
    _assert_preparation_dependency_unaccounted(residuals)


@pytest.mark.parametrize("extra_sibling_change", (False, True))
def test_fresh_checks_the_complete_prefix_insertion(extra_sibling_change: bool) -> None:
    prep, _, step, prior_path, rop = _foreign_prefix_fresh_scaffold()
    before = step.full_tree_before
    section_path = prior_path[:-1]
    section = tree_ops.resolve(before, section_path)
    assert section is not None
    inserted_path = (*section_path, ("subsection", "2"))
    after = tree_ops.replace_at(
        before,
        section_path,
        replace(section, children=(*section.children, _subsection("2", "inserted"))),
    )
    if extra_sibling_change:
        existing = tree_ops.resolve(after, prior_path)
        assert existing is not None
        after = tree_ops.replace_at(
            after, prior_path, replace(existing, text="unreported change")
        )
    receipt = WriteReceipt(
        op_id=step.op_id,
        helper="test",
        action="insert",
        bound_target_path=inserted_path,
        landed_primary_path=inserted_path,
        created_paths=(inserted_path,),
    )
    audit = build_observed_write_audit(before, after, receipt, observed_paths=(inserted_path,))
    step = replace(
        step,
        full_tree_after=after,
        member_action="insert",
        write_receipt=receipt,
        write_audit=audit,
    )
    validation = _capture_validation(
        before_tree=after,
        validation_revision=1,
        rop=rop,
        process_token=prep.process_call_token,
    )
    residuals = check_fresh_preparation_transport(prep, validation, (step,), source_rop=rop)
    if extra_sibling_change:
        assert tuple(row.code for row in residuals) == (
            SubsectionReplaceContextResidualCode.PREPARATION_TRANSPORT_INCOMPLETE,
        )
    else:
        assert residuals == ()


@pytest.mark.parametrize("event_names_removal", (True, False))
def test_fresh_binds_a_repealed_prefix_target_to_the_prestate(event_names_removal: bool) -> None:
    prep, _, step, prior_path, rop = _foreign_prefix_fresh_scaffold()
    before = step.full_tree_before
    after = tree_ops.remove_at(before, prior_path)
    receipt = WriteReceipt(
        op_id=step.op_id,
        helper="test",
        action="repeal",
        bound_target_path=prior_path,
        landed_primary_path=prior_path,
        consumed_paths=(prior_path,),
    )
    event = _honest_foreign_applied_event(
        step,
        prior_path,
        action="repeal",
        replaced_paths=(),
        removed_paths=(prior_path,) if event_names_removal else (),
    )
    step = replace(
        step,
        full_tree_after=after,
        member_action="repeal",
        write_receipt=receipt,
        write_audit=build_observed_write_audit(before, after, receipt),
        mutation_events=(event,),
        mutation_evidence_status=PrefixMigrationEvidenceStatus.RETAINED_NONEMPTY,
    )
    validation = _capture_validation(
        before_tree=after,
        validation_revision=1,
        rop=rop,
        process_token=prep.process_call_token,
    )
    residuals = check_fresh_preparation_transport(prep, validation, (step,), source_rop=rop)
    if event_names_removal:
        assert residuals == ()
    else:
        _assert_preparation_dependency_unaccounted(
            residuals, missing_evidence="mutation_event.resolved_target_path"
        )


def test_executor_rejects_foreign_source_when_preparation_omits_provenance() -> None:
    """Helper-entry foreign OperationSource cannot self-echo when P has no source."""
    from types import SimpleNamespace
    from typing import cast

    from lawvm.finland.apply_ops_boundary import ApplyOpsRequest
    from lawvm.finland.apply_ops_executor import (
        _maybe_check_subsection_replace_context_account,
    )

    live_s2 = _subsection("2", "carried")
    live_section = _section("6", _subsection("1", "old"), live_s2)
    source_sub = _subsection("1", "new", attrs={"eId": "replacement"})
    source_body = _section("6", source_sub, _omission())
    expanded = _section("6", source_sub, live_s2)
    compile_tree = _wrap_chapter_section("17", live_section)
    token = object()
    prep = _make_preparation(
        compile_tree=compile_tree,
        live_section=live_section,
        source_body=source_body,
        expanded=expanded,
        assigned=source_sub,
        leftovers=("2:2",),
        process_token=token,
        # Intentionally omit preparation-retained OperationSource.
    )
    assert isinstance(prep, SubsectionReplacePreparationFrame)
    assert prep.captured_operation_source is None
    occurrence = prep.slot_assignment_occurrence
    assert isinstance(occurrence, SubsectionSlotAssignmentResult)
    foreign_source = OperationSource(
        statute_id="2013/910",
        raw_text="foreign clause",
        source_anchor=SourceAnchor(
            source_artifact_id="2013/910",
            byte_offset=99,
            byte_len=14,
            quote_hash="sha256:" + "f" * 64,
        ),
    )
    rop = _subsection_replace_rop(
        assignment=occurrence,
        op_id=prep.op_id,
        chapter="17",
        section="6",
        subsection="1",
        payload=source_sub,
        operation_source=foreign_source,
    )
    bundle = SubsectionReplaceCompileEvidenceBundle(
        compile_tree=prep.compile_tree,
        compile_revision=prep.preparation_revision,
        process_call_token=token,
        preparations=(prep,),
        is_main_compile=True,
    )
    account = _maybe_check_subsection_replace_context_account(
        request=cast(
            ApplyOpsRequest,
            SimpleNamespace(
                subsection_replace_compile_evidence=bundle,
                subsection_replace_sealed_process_call_token=token,
                subsection_replace_sealed_compile_tree=prep.compile_tree,
                subsection_replace_sealed_compile_revision=prep.preparation_revision,
            ),
        ),
        source_rop=rop,
        state_before_ir=prep.compile_tree,
        process_before_revision=0,
        process_after_revision=1,
        landed_evidence=None,
        bound_migration_events=(),
        group_member_evidence_out=[],
        findings_out=[],
    )
    assert account is not None
    assert account.outcome == "unresolved"
    assert any(
        r.code is SubsectionReplaceContextResidualCode.PREPARATION_OCCURRENCE_MISMATCH
        and "no preparation-retained provenance" in r.message
        for r in account.residuals
    )


def test_prefix_builder_rejects_mutation_action_self_echo() -> None:
    """member_action must ground on rop, not on the hostile mutation events."""
    from types import SimpleNamespace

    from lawvm.finland.subsection_context_account import _prefix_from_member_evidence

    prep, validation, step, other_path, rop = _foreign_prefix_fresh_scaffold()
    assert isinstance(prep, SubsectionReplacePreparationFrame)
    # Scaffold rop is REPLACE; hostile events claim repeal.
    event = _honest_foreign_applied_event(
        step,
        other_path,
        action="repeal",
        replaced_paths=(),
        removed_paths=(other_path,),
    )
    member = SimpleNamespace(
        disposition="APPLIED",
        write_receipt=step.write_receipt,
        write_audit=step.write_audit,
        process_before_revision=step.process_before_revision,
        process_after_revision=step.process_after_revision,
        full_tree_before=step.full_tree_before,
        full_tree_after=step.full_tree_after,
        migration_events=(),
        mutation_events=(event,),
        source_rop=rop,
        rop=rop,
    )
    built = _prefix_from_member_evidence((member,))
    assert isinstance(built, SubsectionReplaceContextResidual)
    assert built.code is SubsectionReplaceContextResidualCode.PREPARATION_DEPENDENCY_UNACCOUNTED
    assert "action" in built.message
    assert built.expected == "replace"
    assert built.observed == "repeal"


def test_fresh_rejects_prefix_unknown_renumber_endpoints() -> None:
    """Renumber without migration evidence is unaccounted (initial arm)."""
    _, _, step, other_path, _ = _foreign_prefix_fresh_scaffold()
    unknown_old = (("chapter", "999"), ("section", "1"))
    unknown_new = (("chapter", "999"), ("section", "2"))
    event = _honest_foreign_applied_event(
        step,
        other_path,
        renumbered_paths=((unknown_old, unknown_new),),
    )
    residuals = _fresh_prefix_residuals_for_event(event)
    _assert_preparation_dependency_unaccounted(
        residuals, missing_evidence="mutation_event.renumbered_paths.migration"
    )


def test_fresh_rejects_prefix_member_action_lie_with_checked_empty_mutations() -> None:
    """CHECKED_EMPTY mutations must not let member_action disagree with receipt."""
    prep, validation, step, _, rop = _foreign_prefix_fresh_scaffold()
    bad = replace(
        step,
        member_action="repeal",
        mutation_events=(),
        mutation_evidence_status=PrefixMigrationEvidenceStatus.CHECKED_EMPTY,
    )
    residuals = check_fresh_preparation_transport(
        prep, validation, (bad,), source_rop=rop
    )
    _assert_preparation_dependency_unaccounted(
        residuals, missing_evidence="member_action"
    )


def test_fresh_rejects_prefix_foreign_source_with_checked_empty_mutations() -> None:
    """Source pairing must run even when the mutation event loop is skipped."""
    prep, validation, step, _, rop = _foreign_prefix_fresh_scaffold()
    bad = replace(
        step,
        member_source_work_id="2099/999",
        mutation_events=(),
        mutation_evidence_status=PrefixMigrationEvidenceStatus.CHECKED_EMPTY,
    )
    residuals = check_fresh_preparation_transport(
        prep, validation, (bad,), source_rop=rop
    )
    _assert_preparation_dependency_unaccounted(
        residuals, missing_evidence="member_source_work_id"
    )


def test_fresh_rejects_prefix_renumber_without_migration_evidence() -> None:
    """Resolving renumber endpoints still need retained migration evidence."""
    _, _, step, other_path, _ = _foreign_prefix_fresh_scaffold()
    event = _honest_foreign_applied_event(
        step,
        other_path,
        renumbered_paths=((other_path, other_path),),
    )
    residuals = _fresh_prefix_residuals_for_event(event)
    _assert_preparation_dependency_unaccounted(
        residuals, missing_evidence="mutation_event.renumbered_paths.migration"
    )


def test_fresh_rejects_prefix_unknown_replaced_coordinate() -> None:
    from lawvm.core.mutation_events import MutationEventCoordinate

    _, _, step, other_path, _ = _foreign_prefix_fresh_scaffold()
    unknown = (("chapter", "999"), ("section", "999"), ("subsection", "1"))
    event = _honest_foreign_applied_event(
        step,
        other_path,
        replaced_coordinates=(
            MutationEventCoordinate(root=None, path=unknown),
        ),
    )
    residuals = _fresh_prefix_residuals_for_event(event)
    _assert_preparation_dependency_unaccounted(
        residuals, missing_evidence="mutation_event.replaced_coordinates"
    )


def test_fresh_rejects_prefix_protected_replaced_coordinate() -> None:
    from lawvm.core.mutation_events import MutationEventCoordinate

    _, _, step, other_path, _ = _foreign_prefix_fresh_scaffold()
    protected = (("chapter", "17"), ("section", "6"), ("subsection", "1"))
    event = _honest_foreign_applied_event(
        step,
        other_path,
        replaced_coordinates=(
            MutationEventCoordinate(root=None, path=protected),
        ),
    )
    residuals = _fresh_prefix_residuals_for_event(event)
    assert residuals
    assert any(
        r.code
        in {
            SubsectionReplaceContextResidualCode.PREPARATION_DEPENDENCY_TOUCHED,
            SubsectionReplaceContextResidualCode.PREPARATION_DEPENDENCY_UNACCOUNTED,
        }
        for r in residuals
    )


def test_fresh_rejects_prefix_wrapped_protected_replaced_coordinate() -> None:
    """Body-wrapper spelling of the protected path must still count as a touch."""
    from lawvm.core.mutation_events import MutationEventCoordinate

    _, _, step, other_path, _ = _foreign_prefix_fresh_scaffold()
    wrapped = (
        ("hcontainer", ""),
        ("chapter", "17"),
        ("section", "6"),
        ("subsection", "1"),
    )
    event = _honest_foreign_applied_event(
        step,
        other_path,
        replaced_coordinates=(
            MutationEventCoordinate(root=None, path=wrapped),
        ),
    )
    residuals = _fresh_prefix_residuals_for_event(event)
    assert residuals
    assert any(
        r.code is SubsectionReplaceContextResidualCode.PREPARATION_DEPENDENCY_TOUCHED
        for r in residuals
    )


def test_receipt_path_norm_strips_resolver_equivalent_wrapper_labels() -> None:
    """Empty-normalized wrapper labels must strip like exact (\"hcontainer\", \"\")."""
    from lawvm.finland._receipt_path_norm import _normalize_receipt_path_for_comparison
    from lawvm.finland.subsection_context_account import _receipt_paths_related

    target = (("chapter", "17"), ("section", "6"), ("subsection", "1"))
    for wlabel in ("", " ", ".", "*", "\t"):
        path = (("hcontainer", wlabel),) + target
        assert _normalize_receipt_path_for_comparison(path) == target
        assert _receipt_paths_related(path, target)
    named = (("hcontainer", "provisions"),) + target
    assert _normalize_receipt_path_for_comparison(named) == named
    assert not _receipt_paths_related(named, target)
    # Duplicated empty body-root spelling must not evade overlap.
    double = (("hcontainer", ""), ("hcontainer", " "),) + target
    assert _normalize_receipt_path_for_comparison(double) == target
    assert _receipt_paths_related(double, target)
    triple = (("hcontainer", ""), ("hcontainer", " "), ("hcontainer", "."),) + target
    assert _normalize_receipt_path_for_comparison(triple) == target
    assert _receipt_paths_related(triple, target)


def test_fresh_rejects_prefix_wrapped_protected_created_path() -> None:
    _, _, step, other_path, _ = _foreign_prefix_fresh_scaffold()
    wrapped = (
        ("hcontainer", ""),
        ("chapter", "17"),
        ("section", "6"),
        ("subsection", "1"),
    )
    event = _honest_foreign_applied_event(
        step, other_path, created_paths=(wrapped,)
    )
    residuals = _fresh_prefix_residuals_for_event(event)
    assert residuals
    assert any(
        r.code is SubsectionReplaceContextResidualCode.PREPARATION_DEPENDENCY_TOUCHED
        for r in residuals
    )


def test_fresh_rejects_prefix_coordinate_unknown_root() -> None:
    from lawvm.core.mutation_events import MutationEventCoordinate

    _, _, step, other_path, _ = _foreign_prefix_fresh_scaffold()
    event = _honest_foreign_applied_event(
        step,
        other_path,
        replaced_coordinates=(
            MutationEventCoordinate(root="absent-compartment", path=other_path),
        ),
    )
    residuals = _fresh_prefix_residuals_for_event(event)
    _assert_preparation_dependency_unaccounted(
        residuals, missing_evidence="mutation_event.replaced_coordinates.root"
    )


def test_fresh_rejects_prefix_coordinate_unknown_ordinals() -> None:
    from lawvm.core.mutation_events import MutationEventCoordinate

    _, _, step, other_path, _ = _foreign_prefix_fresh_scaffold()
    event = _honest_foreign_applied_event(
        step,
        other_path,
        replaced_coordinates=(
            MutationEventCoordinate(
                root=None, path=other_path, ordinals=((2, 999),)
            ),
        ),
    )
    residuals = _fresh_prefix_residuals_for_event(event)
    _assert_preparation_dependency_unaccounted(
        residuals, missing_evidence="mutation_event.replaced_coordinates.ordinals"
    )


def test_fresh_rejects_prefix_unknown_parent_path() -> None:
    _, _, step, other_path, _ = _foreign_prefix_fresh_scaffold()
    unknown = (("chapter", "999"), ("section", "1"))
    event = _honest_foreign_applied_event(
        step, other_path, parent_path=unknown
    )
    residuals = _fresh_prefix_residuals_for_event(event)
    _assert_preparation_dependency_unaccounted(
        residuals, missing_evidence="mutation_event.parent_path"
    )


def test_fresh_distinguishes_sibling_replacement_parent_from_effect() -> None:
    prep, validation, step, other_path, rop = _foreign_prefix_fresh_scaffold(
        same_chapter=True,
    )
    event = _honest_foreign_applied_event(
        step, other_path, parent_path=other_path[:-1]
    )
    step = replace(
        step,
        mutation_events=(event,),
        mutation_evidence_status=PrefixMigrationEvidenceStatus.RETAINED_NONEMPTY,
    )
    assert not check_fresh_preparation_transport(
        prep, validation, (step,), source_rop=rop
    )

    protected = (("chapter", "17"), ("section", "6"))
    for contradictory in (
        replace(event, parent_path=protected),
        replace(event, replaced_paths=(other_path, protected)),
    ):
        residuals = check_fresh_preparation_transport(
            prep,
            validation,
            (replace(step, mutation_events=(contradictory,)),),
            source_rop=rop,
        )
        assert any(
            residual.code is SubsectionReplaceContextResidualCode.PREPARATION_DEPENDENCY_TOUCHED
            for residual in residuals
        )


def test_fresh_rejects_prefix_unknown_declared_allowance() -> None:
    from lawvm.core.mutation_events import DeclaredMutationAllowance

    _, _, step, other_path, _ = _foreign_prefix_fresh_scaffold()
    unknown = (("chapter", "999"), ("section", "1"))
    event = _honest_foreign_applied_event(
        step,
        other_path,
        declared_allowances=(
            DeclaredMutationAllowance(
                kind="migration", paths=(unknown,), rule_id="probe"
            ),
        ),
    )
    residuals = _fresh_prefix_residuals_for_event(event)
    _assert_preparation_dependency_unaccounted(
        residuals, missing_evidence="mutation_event.declared_allowances"
    )


def test_fresh_rejects_prefix_protected_declared_allowance() -> None:
    from lawvm.core.mutation_events import DeclaredMutationAllowance

    _, _, step, other_path, _ = _foreign_prefix_fresh_scaffold()
    protected = (("chapter", "17"), ("section", "6"), ("subsection", "1"))
    event = _honest_foreign_applied_event(
        step,
        other_path,
        declared_allowances=(
            DeclaredMutationAllowance(
                kind="migration", paths=(protected,), rule_id="probe"
            ),
        ),
    )
    residuals = _fresh_prefix_residuals_for_event(event)
    assert residuals
    assert any(
        r.code is SubsectionReplaceContextResidualCode.PREPARATION_DEPENDENCY_TOUCHED
        for r in residuals
    )


def test_fresh_rejects_prefix_root_declared_allowance() -> None:
    """Empty allowance path is the body root and must not vanish from accounting."""
    from lawvm.core.mutation_events import DeclaredMutationAllowance

    _, _, step, other_path, _ = _foreign_prefix_fresh_scaffold()
    event = _honest_foreign_applied_event(
        step,
        other_path,
        declared_allowances=(
            DeclaredMutationAllowance(kind="migration", paths=((),), rule_id="probe"),
        ),
    )
    residuals = _fresh_prefix_residuals_for_event(event)
    assert residuals
    assert any(
        r.code is SubsectionReplaceContextResidualCode.PREPARATION_DEPENDENCY_TOUCHED
        for r in residuals
    )


def test_fresh_rejects_prefix_protected_label_alias_coordinate() -> None:
    """Label keys that resolve to the protected node must count as a touch."""
    from lawvm.core.mutation_events import MutationEventCoordinate

    _, _, step, other_path, _ = _foreign_prefix_fresh_scaffold()
    target = (("chapter", "17"), ("section", "6"), ("subsection", "1"))
    alias = tuple(
        (kind, "6 " if kind == "section" else label) for kind, label in target
    )
    event = _honest_foreign_applied_event(
        step,
        other_path,
        replaced_coordinates=(MutationEventCoordinate(root=None, path=alias),),
    )
    residuals = _fresh_prefix_residuals_for_event(event)
    assert residuals
    assert any(
        r.code is SubsectionReplaceContextResidualCode.PREPARATION_DEPENDENCY_TOUCHED
        for r in residuals
    )


def test_fresh_rejects_prefix_resolved_target_ordinals() -> None:
    _, _, step, other_path, _ = _foreign_prefix_fresh_scaffold()
    event = _honest_foreign_applied_event(
        step, other_path, resolved_target_ordinals=((0, 999),)
    )
    residuals = _fresh_prefix_residuals_for_event(event)
    _assert_preparation_dependency_unaccounted(
        residuals, missing_evidence="mutation_event.resolved_target_ordinals"
    )


def test_fresh_rejects_prefix_resolved_destination_ordinals() -> None:
    _, _, step, other_path, _ = _foreign_prefix_fresh_scaffold()
    event = _honest_foreign_applied_event(
        step, other_path, resolved_destination_ordinals=((0, 999),)
    )
    residuals = _fresh_prefix_residuals_for_event(event)
    _assert_preparation_dependency_unaccounted(
        residuals,
        missing_evidence="mutation_event.resolved_destination_ordinals",
    )


def test_fresh_rejects_prefix_foreign_member_source_with_echoed_event() -> None:
    """Event matching preparation source cannot hide a foreign retained member source."""
    prep, validation, step, other_path, rop = _foreign_prefix_fresh_scaffold()
    event = _honest_foreign_applied_event(step, other_path)  # source 2013/910
    hostile = replace(
        step,
        member_source_work_id="2099/999",
        mutation_events=(event,),
        mutation_evidence_status=PrefixMigrationEvidenceStatus.RETAINED_NONEMPTY,
    )
    residuals = check_fresh_preparation_transport(
        prep, validation, (hostile,), source_rop=rop
    )
    assert residuals
    assert any(
        r.code is SubsectionReplaceContextResidualCode.PREPARATION_DEPENDENCY_UNACCOUNTED
        and "prefix member source work" in r.message
        for r in residuals
    )


def test_prefix_builder_rejects_foreign_member_source_echoed_on_event() -> None:
    from types import SimpleNamespace

    from lawvm.finland.subsection_context_account import _prefix_from_member_evidence

    prep, validation, step, other_path, rop = _foreign_prefix_fresh_scaffold()
    foreign_rop = replace(
        rop,
        op_id=step.op_id,
        _source_statute_override="2099/999",
    )
    event = _honest_foreign_applied_event(
        step, other_path, source_statute="2013/910"
    )
    member = SimpleNamespace(
        disposition="APPLIED",
        write_receipt=step.write_receipt,
        write_audit=step.write_audit,
        process_before_revision=step.process_before_revision,
        process_after_revision=step.process_after_revision,
        full_tree_before=step.full_tree_before,
        full_tree_after=step.full_tree_after,
        migration_events=(),
        mutation_events=(event,),
        source_rop=foreign_rop,
        rop=foreign_rop,
    )
    built = _prefix_from_member_evidence((member,))
    # Builder succeeds with foreign member source; Fresh must reject vs prep.
    assert isinstance(built, tuple)
    assert built[0].member_source_work_id == "2099/999"
    residuals = check_fresh_preparation_transport(
        prep, validation, built, source_rop=rop
    )
    assert residuals
    assert any(
        r.code is SubsectionReplaceContextResidualCode.PREPARATION_DEPENDENCY_UNACCOUNTED
        and "prefix member source work" in r.message
        for r in residuals
    )
