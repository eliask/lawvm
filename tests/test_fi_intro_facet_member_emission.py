"""Whole-intro facet REPLACE through the Core member-emission owner.

The FI original is a ``FacetTarget(host=subsection, facet=INTRO)`` REPLACE with
the host address carrying ``special=INTRO``. The emitted row addresses the
concrete intro descendant. These falsifiers exercise the Core facet relation,
including the duplicate same-labelled body wrappers of the real 1988/718 tree.
"""

from lawvm.core import timeline_results as core
from lawvm.core.ir import IRNode, LegalAddress, LegalOperation, OperationSource
from lawvm.core.observed_write_audit import build_observed_write_audit
from lawvm.core.payload_elaboration import PayloadCompletenessWitness
from lawvm.core.promotion_chain_carriers.state_snapshot import (
    ImmutableIRStateSnapshot,
)
from lawvm.core.semantic_types import FacetKind, IRNodeKind, StructuralAction
from lawvm.core.write_receipt import WriteReceipt


_HOST = (("section", "6"), ("subsection", "2"))
_FACET = (*_HOST, ("intro", ""))
_PREFIX = (("hcontainer", ""),)
_INTRO_WITNESS = "fi.timeline.exact_intro_node_projection.v1"


def _intro(text: str) -> IRNode:
    return IRNode(kind=IRNodeKind.INTRO, text=text)


def _host(intro: IRNode, paragraph: IRNode) -> IRNode:
    return IRNode(
        kind=IRNodeKind.SUBSECTION,
        label="2",
        children=(intro, paragraph),
    )


def _section(host: IRNode) -> IRNode:
    return IRNode(
        kind=IRNodeKind.SECTION,
        label="6",
        children=(host,),
    )


def _wrapper(section: IRNode) -> IRNode:
    return IRNode(
        kind=IRNodeKind.BODY,
        children=(IRNode(kind=IRNodeKind.HCONTAINER, children=(section,)),),
    )


def _operations(before_intro: IRNode, after_intro: IRNode) -> tuple[LegalOperation, LegalOperation]:
    source = OperationSource(
        statute_id="2099/3",
        effective="2099-01-01",
        raw_text="muutetaan 6 §:n 2 momentin johdantokappale näin kuuluvaksi",
    )
    normalized = LegalOperation(
        op_id="intro-facet",
        sequence=0,
        action=StructuralAction.REPLACE,
        target=LegalAddress(path=_HOST, special=FacetKind.INTRO),
        payload=None,
        source=source,
        snapshot_ownership="complete_subtree",
    )
    emitted = LegalOperation(
        op_id="intro-facet-emitted",
        sequence=0,
        action=StructuralAction.REPLACE,
        target=LegalAddress(path=_FACET),
        payload=after_intro,
        source=source,
        snapshot_ownership="complete_subtree",
        witness_rule_id=_INTRO_WITNESS,
    )
    return normalized, emitted


def _receipt(*, landed=_FACET, replaced=(_FACET,)) -> WriteReceipt:
    return WriteReceipt(
        op_id="intro-facet",
        helper="fi.apply.resolved_op_write",
        action="replace",
        bound_target_path=_HOST,
        landed_primary_path=landed,
        replaced_paths=replaced,
    )


def _execution(
    *,
    after_intro: IRNode | None = None,
    receipt: WriteReceipt | None = None,
    correspondence: core.ExactFacetPayloadCorrespondence | None = None,
    change_paragraph: bool = False,
):
    before_intro = _intro("Vanha johdanto")
    inserted_after = after_intro if after_intro is not None else _intro("Uusi johdanto")
    paragraph = IRNode(kind=IRNodeKind.PARAGRAPH, label="1", text="Pysyy")
    after_paragraph = (
        IRNode(kind=IRNodeKind.PARAGRAPH, label="1", text="Muutettu")
        if change_paragraph
        else paragraph
    )
    before_host = _host(before_intro, paragraph)
    after_host = _host(inserted_after, after_paragraph)
    before_tree = _wrapper(_section(before_host))
    after_tree = _wrapper(_section(after_host))
    normalized, emitted = _operations(before_intro, inserted_after)
    if receipt is None:
        receipt = _receipt()
    audit = build_observed_write_audit(
        before_tree,
        after_tree,
        receipt,
        strip_root_prefix=_PREFIX,
    )
    host_state = core.TimelineParentAppliedPathState(
        path=_HOST,
        before_node=before_host,
        after_node=after_host,
    )
    facet_state = core.TimelineParentAppliedPathState(
        path=_FACET,
        before_node=before_intro,
        after_node=inserted_after,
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
        path_states=(facet_state,),
        exact_target_state=host_state,
        migration_events=(),
        apply_sequence=0,
        process_before_revision=0,
        process_after_revision=1,
        full_tree_before=ImmutableIRStateSnapshot(exclusively_owned_root=before_tree),
        full_tree_after=ImmutableIRStateSnapshot(exclusively_owned_root=after_tree),
    )
    if correspondence is None:
        correspondence = core.ExactFacetPayloadCorrespondence(
            payload_completeness=PayloadCompletenessWitness(
                kind="sparse_certified",
                reasons=("omission_marked_sparse_payload",),
                tail_policy="preserve_unstated_tail",
            ),
            facet=FacetKind.INTRO,
            emitted_witness_rule_id=_INTRO_WITNESS,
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


def test_intro_facet_relation_is_accepted() -> None:
    assert _findings(_execution()) == []


def test_intro_facet_refuses_changed_sibling() -> None:
    findings = _findings(_execution(change_paragraph=True))
    assert findings


def test_intro_facet_refuses_wrong_emitted_witness_transport() -> None:
    correspondence = core.ExactFacetPayloadCorrespondence(
        payload_completeness=PayloadCompletenessWitness(
            kind="sparse_certified",
            reasons=("omission_marked_sparse_payload",),
            tail_policy="preserve_unstated_tail",
        ),
        facet=FacetKind.INTRO,
        emitted_witness_rule_id="fi.timeline.some_other_projection.v1",
    )
    findings = _findings(_execution(correspondence=correspondence))
    assert any("witness_rule_id" in detail for _code, _path, detail in findings)


def test_intro_facet_refuses_wrong_landed_target() -> None:
    findings = _findings(
        _execution(receipt=_receipt(landed=_HOST))
    )
    assert any(
        "landed" in detail for _code, _path, detail in findings
    )
