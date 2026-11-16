"""Whole-section INSERT member-emission relation through the Core owner.

The FI partition/capture profile and the Core receiving relation are separate
owners. These falsifiers exercise the Core relation directly with a minimal
landed INSERT: the target is absent before, present after, the receipt creates
exactly the target, and no migration, replaced, removed, consumed, renumbered,
or placeholder path rides along.
"""

from lawvm.core import timeline_results as core
from lawvm.core.ir import IRNode, LegalAddress, LegalOperation, OperationSource
from lawvm.core.observed_write_audit import build_observed_write_audit
from lawvm.core.payload_elaboration import PayloadCompletenessWitness
from lawvm.core.promotion_chain_carriers.state_snapshot import (
    ImmutableIRStateSnapshot,
)
from lawvm.core.semantic_types import IRNodeKind, StructuralAction
from lawvm.core.write_receipt import WriteReceipt


_TARGET = (("section", "3a"),)


def _section(label: str, text: str) -> IRNode:
    return IRNode(kind=IRNodeKind.SECTION, label=label, text=text)


def _operation(payload: IRNode) -> LegalOperation:
    return LegalOperation(
        op_id="section-insert-3a",
        sequence=0,
        action=StructuralAction.INSERT,
        target=LegalAddress(path=_TARGET),
        payload=payload,
        source=OperationSource(
            statute_id="2099/2",
            effective="2099-01-01",
            raw_text="lisätään 3 a § seuraavasti",
        ),
        snapshot_ownership="complete_subtree",
    )


def _shared_children() -> tuple[IRNode, IRNode]:
    return (_section("1", "Ensimmäinen"), _section("2", "Toinen"))


def _before_tree(children=None) -> IRNode:
    if children is None:
        children = _shared_children()
    return IRNode(
        kind=IRNodeKind.BODY,
        children=children,
    )


def _after_tree(inserted: IRNode, children=None) -> IRNode:
    if children is None:
        children = _shared_children()
    return IRNode(
        kind=IRNodeKind.BODY,
        children=(*children, inserted),
    )


def _receipt(*, created_paths=(_TARGET,), replaced_paths=()) -> WriteReceipt:
    return WriteReceipt(
        op_id="section-insert-3a",
        helper="fi.apply.resolved_op_write",
        action="insert",
        bound_target_path=_TARGET,
        landed_primary_path=_TARGET,
        created_paths=created_paths,
        replaced_paths=replaced_paths,
    )


def _wrapper_tree(
    *, insert_here: IRNode | None = None
) -> IRNode:
    """Two same-labelled body wrappers; the target lives under the first."""

    first = _section("1", "Ensimmäinen")
    children: tuple[IRNode, ...] = (first, _section("2", "Toinen"))
    if insert_here is not None:
        children = (*children, insert_here)
    return IRNode(
        kind=IRNodeKind.BODY,
        children=(
            IRNode(kind=IRNodeKind.HCONTAINER, children=children),
            IRNode(
                kind=IRNodeKind.HCONTAINER,
                children=(_section("90", "Liite"),),
            ),
        ),
    )


def _execution(
    *,
    receipt=None,
    migration_events=(),
    before=None,
    after=None,
    storage_root_prefix=(),
):
    inserted = _section("3a", "Kolmas a")
    shared = _shared_children()
    before_tree = _before_tree(shared) if before is None else before
    after_tree = _after_tree(inserted, shared) if after is None else after
    operation = _operation(inserted)
    state = core.TimelineParentAppliedPathState(
        path=_TARGET,
        before_node=None,
        after_node=inserted,
    )
    if receipt is None:
        receipt = _receipt()
    audit = build_observed_write_audit(before_tree, after_tree, receipt)
    member = core.TimelineParentAppliedMemberEvidence(
        source_operation=operation,
        normalized_operation=operation,
        disposition="APPLIED",
        write_receipt=receipt,
        write_audit=audit,
        boundary_disposition="clear",
        boundary_diagnostic_code="",
        out_of_scope_paths=(),
        path_states=(state,),
        exact_target_state=state,
        migration_events=migration_events,
        apply_sequence=0,
        process_before_revision=0,
        process_after_revision=1,
        full_tree_before=ImmutableIRStateSnapshot(exclusively_owned_root=before_tree),
        full_tree_after=ImmutableIRStateSnapshot(exclusively_owned_root=after_tree),
    )
    relation = core.TimelineParentMemberEmissionRelation(
        member=member,
        emitted_operation=operation,
        payload_correspondence=core.ExactSectionPayloadCorrespondence(
            payload_completeness=PayloadCompletenessWitness(
                kind="complete",
                reasons=("synthetic_section_insert",),
                tail_policy="replace_if_target_scope_requires",
            )
        ),
        storage_root_prefix=storage_root_prefix,
    )
    return core.TimelineParentProcessExecutionEvidence(
        resolved_source_operations=(operation,),
        applied_members=(member,),
        coalescence_input_operations=(operation,),
        coalesced_candidate_operations=(operation,),
        admission_input_operations=(operation,),
        admission_accepted_operations=(operation,),
        admission_rejections=(),
        emitted_operations=(operation,),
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


def test_whole_section_insert_relation_is_accepted() -> None:
    assert _findings(_execution()) == []


def test_section_insert_requires_absent_before_target() -> None:
    inserted = _section("3a", "Kolmas a")
    findings = _findings(_execution(before=_after_tree(inserted, _shared_children())))
    assert any(
        "absent at the before snapshot" in detail
        for _code, _path, detail in findings
    )


def test_section_insert_requires_exact_created_receipt_path() -> None:
    findings = _findings(_execution(receipt=_receipt(created_paths=())))
    assert any("sole created" in detail for _code, _path, detail in findings)


def test_section_insert_refuses_replaced_receipt_path_riders() -> None:
    findings = _findings(_execution(receipt=_receipt(replaced_paths=(_TARGET,))))
    assert any("sole created" in detail for _code, _path, detail in findings)


def test_section_insert_refuses_migration_riders() -> None:
    from lawvm.core.provenance import MigrationEvent

    findings = _findings(
        _execution(
            migration_events=(
                MigrationEvent(
                    event_id="section-insert-3a-migration",
                    kind="renumber",
                    from_address=LegalAddress(path=_TARGET),
                    to_address=LegalAddress(path=(("section", "3b"),)),
                ),
            )
        )
    )
    assert any("migration" in detail for _code, _path, detail in findings)


def test_section_insert_under_duplicate_wrapper_is_accepted() -> None:
    inserted = _section("3a", "Kolmas a")
    before_tree = _wrapper_tree()
    after_tree = _wrapper_tree(insert_here=inserted)
    assert _findings(
        _execution(
            before=before_tree,
            after=after_tree,
            storage_root_prefix=(("hcontainer", ""),),
        )
    ) == []


def test_section_insert_refuses_other_wrapper_change() -> None:
    inserted = _section("3a", "Kolmas a")
    before_tree = _wrapper_tree()
    after_tree = _wrapper_tree(insert_here=inserted)
    changed_other = IRNode(
        kind=IRNodeKind.BODY,
        children=(
            after_tree.children[0],
            IRNode(
                kind=IRNodeKind.HCONTAINER,
                children=(_section("90", "Muutettu liite"),),
            ),
        ),
    )
    findings = _findings(
        _execution(
            before=before_tree,
            after=changed_other,
            storage_root_prefix=(("hcontainer", ""),),
        )
    )
    assert any(
        "does not recover the exact before tree" in detail
        for _code, _path, detail in findings
    )
