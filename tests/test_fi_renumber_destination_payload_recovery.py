from __future__ import annotations

from lawvm.core.compile_result import StrictProfile
from lawvm.core.ir import IRNode, LegalAddress, LegalOperation, OperationSource
from lawvm.core.semantic_types import IRNodeKind, StructuralAction
from lawvm.finland.apply_resolved_op import (
    ApplyResolvedOpRequest,
    ApplyResolvedOpSinks,
    apply_resolved_op_with_audit,
)
from lawvm.finland.migration_ledger import MigrationLedger
from lawvm.finland.ops import AmendmentOp, FailedOp, OpType, ResolvedOp
from lawvm.finland.payload_normalize import (
    SparsePayloadSlotBinding,
    SubsectionSlotAssignmentResult,
    SubsectionSlotMap,
    _build_subsection_slot_assignment,
)
from lawvm.finland.source_pathology import (
    FI_RENUMBER_DESTINATION_PAYLOAD_ABSENT_SOURCE_RULE_ID,
    FI_RENUMBER_DESTINATION_PAYLOAD_SOURCE_ABSENT_CODE,
)
from lawvm.finland.statute import ReplayState, StatuteContext


def _content(text: str) -> IRNode:
    return IRNode(kind=IRNodeKind.CONTENT, text=text)


def _subsection(label: str, text: str) -> IRNode:
    return IRNode(
        kind=IRNodeKind.SUBSECTION,
        label=label,
        children=(_content(text),),
    )


def _initial_state(*, destination_occupied: bool = False) -> ReplayState:
    subsections = [
        _subsection("1", "live first"),
        _subsection("2", "live second"),
    ]
    if destination_occupied:
        subsections.append(_subsection("4", "existing destination"))
    return ReplayState(
        IRNode(
            kind=IRNodeKind.BODY,
            children=(
                IRNode(
                    kind=IRNodeKind.SECTION,
                    label="12",
                    children=tuple(subsections),
                ),
            ),
        )
    )


def _context(state: ReplayState) -> StatuteContext:
    return StatuteContext(
        id="2013/1201",
        title="Synthetic destination-payload renumber",
        base_ir=state.ir,
        base_xml_bytes=b"<akn/>",
    )


def _renumber_rop(*, governed_binding: bool) -> ResolvedOp:
    source = OperationSource(
        statute_id="2023/346",
        enacted="2023-03-23",
        effective="2023-05-01",
        raw_text=(
            "nykyinen 3 momentti siirtyy 4 momentiksi"
        ),
    )
    target = LegalAddress(
        path=(("section", "12"), ("subsection", "3"))
    )
    destination = LegalAddress(
        path=(("section", "12"), ("subsection", "4"))
    )
    lo = LegalOperation(
        op_id="renumber_section_12_moment_3_to_4",
        sequence=1,
        action=StructuralAction.RENUMBER,
        target=target,
        destination=destination,
        source=source,
    )
    op = AmendmentOp(
        op_id=lo.op_id,
        op_type=OpType.RENUMBER,
        target_section="12",
        target_unit_kind="section",
        target_paragraph=3,
        source_statute=source.statute_id,
        lo=lo,
    )
    payload_subsection = _subsection(
        "4",
        "source-provided destination moment",
    )
    payload = IRNode(
        kind=IRNodeKind.SECTION,
        label="12",
        children=(payload_subsection,),
    )
    if governed_binding:
        assignment = _build_subsection_slot_assignment(payload, [op])
    else:
        slot_map = SubsectionSlotMap()
        slot_map.assign(op, payload_subsection)
        assignment = SubsectionSlotAssignmentResult(
            subsec_map=slot_map,
            sparse_slot_bindings=(
                SparsePayloadSlotBinding(
                    op_description=op.description(),
                    op_type=str(op.op_type),
                    target_paragraph=3,
                    target_item=None,
                    target_special=None,
                    payload_slot_index=1,
                    payload_slot_label="4",
                    op_id=op.op_id,
                ),
            ),
            used_subs=(0,),
            unassigned_payload_slots=(),
            binding_admissibility_by_op_id=((op.op_id, "single"),),
        )
    return ResolvedOp.from_amendment_op(
        op,
        muutos_ir=payload,
        cross_ir=None,
        target_unit_kind="section",
        target_norm="12",
        target_chapter=None,
        slot_assignment=assignment,
    )


def _run(
    *,
    governed_binding: bool,
    strict: bool,
    destination_occupied: bool = False,
):
    state = _initial_state(destination_occupied=destination_occupied)
    rop = _renumber_rop(governed_binding=governed_binding)
    receipts = []
    audits = []
    findings = []
    pathologies = []
    mutation_events = []
    failed_ops = []
    migration_ledger = MigrationLedger()
    result = apply_resolved_op_with_audit(
        ApplyResolvedOpRequest(
            state=state,
            ctx=_context(state),
            rop=rop,
            amendment_id="2023/346",
            replay_mode="official_consolidation",
            migration_ledger=migration_ledger,
            strict_profile=StrictProfile(name="strict") if strict else None,
        ),
        ApplyResolvedOpSinks(
            write_receipts_out=receipts,
            write_audits_out=audits,
            failed_ops_out=failed_ops,
            source_pathologies_out=pathologies,
            mutation_events_out=mutation_events,
            findings_out=findings,
        ),
    )
    return (
        result,
        receipts,
        audits,
        findings,
        pathologies,
        mutation_events,
        failed_ops,
        migration_ledger,
    )


def _subsections(state: ReplayState) -> dict[str, IRNode]:
    section = state.find_section("12")
    assert section is not None
    return {
        child.label or "": child
        for child in section.children
        if child.kind is IRNodeKind.SUBSECTION
    }


def _assert_required_renumber_no_write_failure(
    failed_ops: list[FailedOp],
) -> None:
    assert len(failed_ops) == 1
    assert failed_ops[0].reason_code == "required_renumber_no_write"
    assert failed_ops[0].reason == "required RENUMBER produced no tree write"


def test_absent_renumber_source_uses_governed_destination_payload() -> None:
    (
        result,
        receipts,
        audits,
        _findings,
        pathologies,
        mutation_events,
        failed_ops,
        migration_ledger,
    ) = _run(governed_binding=True, strict=False)

    subsections = _subsections(result.state)
    assert tuple(subsections) == ("1", "2", "4")
    assert subsections["4"].children[0].text == (
        "source-provided destination moment"
    )
    assert result.disposition == "APPLIED"
    assert failed_ops == []
    assert len(receipts) == 1
    assert receipts[0].recovery_rule_ids == (
        FI_RENUMBER_DESTINATION_PAYLOAD_ABSENT_SOURCE_RULE_ID,
    )
    assert receipts[0].bound_target_path == (
        ("section", "12"),
        ("subsection", "3"),
    )
    assert receipts[0].landed_primary_path == (
        ("section", "12"),
        ("subsection", "4"),
    )
    assert receipts[0].created_paths == (
        (("section", "12"), ("subsection", "4")),
    )
    assert receipts[0].renumbered_paths == (
        (
            (("section", "12"), ("subsection", "3")),
            (("section", "12"), ("subsection", "4")),
        ),
    )
    assert receipts[0].migration_rule_ids == (
        "subsection_relabel_renumber",
    )
    assert receipts[0].pre_hashes == {
        "section:12/subsection:3": "",
        "section:12/subsection:4": "",
    }
    assert receipts[0].post_hashes["section:12/subsection:3"] == ""
    assert receipts[0].post_hashes["section:12/subsection:4"]
    assert len(audits) == 1
    assert audits[0].op_id == receipts[0].op_id
    assert [pathology.code for pathology in pathologies] == [
        FI_RENUMBER_DESTINATION_PAYLOAD_SOURCE_ABSENT_CODE
    ]
    assert pathologies[0].detail["rule_family"] == "historical_tolerance"
    assert len(mutation_events) == 1
    event = mutation_events[0]
    assert event.outcome == "applied"
    assert event.action == "renumber"
    assert event.created_paths == (
        (("section", "12"), ("subsection", "4")),
    )
    assert event.renumbered_paths == (
        (
            (("section", "12"), ("subsection", "3")),
            (("section", "12"), ("subsection", "4")),
        ),
    )
    assert any(
        allowance.rule_id
        == FI_RENUMBER_DESTINATION_PAYLOAD_ABSENT_SOURCE_RULE_ID
        for allowance in event.declared_allowances
    )
    assert len(migration_ledger.events) == 1
    assert migration_ledger.events[0].witness == (
        FI_RENUMBER_DESTINATION_PAYLOAD_ABSENT_SOURCE_RULE_ID
    )


def test_absent_renumber_source_recovery_is_strict_rejected() -> None:
    (
        result,
        receipts,
        audits,
        findings,
        pathologies,
        mutation_events,
        failed_ops,
        migration_ledger,
    ) = _run(governed_binding=True, strict=True)

    assert tuple(_subsections(result.state)) == ("1", "2")
    assert result.disposition == "APPLY_FAILED"
    assert receipts == []
    assert audits == []
    _assert_required_renumber_no_write_failure(failed_ops)
    assert len(pathologies) == 1
    assert pathologies[0].code == (
        FI_RENUMBER_DESTINATION_PAYLOAD_SOURCE_ABSENT_CODE
    )
    assert len(mutation_events) == 1
    assert mutation_events[0].outcome == "skipped"
    assert mutation_events[0].reason_code == (
        "renumber_destination_payload_absent_source_strict_rejected"
    )
    assert any(
        finding.kind == "APPLY.OP_SKIPPED_WITNESSED"
        and finding.detail["reason_code"]
        == "renumber_destination_payload_absent_source_strict_rejected"
        for finding in findings
    )
    assert migration_ledger.events == ()


def test_absent_renumber_source_does_not_use_unproved_payload() -> None:
    (
        result,
        receipts,
        audits,
        _findings,
        pathologies,
        mutation_events,
        failed_ops,
        migration_ledger,
    ) = _run(governed_binding=False, strict=False)

    assert tuple(_subsections(result.state)) == ("1", "2")
    assert result.disposition == "APPLY_FAILED"
    assert receipts == []
    assert audits == []
    assert pathologies == []
    _assert_required_renumber_no_write_failure(failed_ops)
    assert len(mutation_events) == 1
    assert mutation_events[0].outcome == "skipped"
    assert mutation_events[0].reason_code == "source_subsection_missing"
    assert migration_ledger.events == ()


def test_absent_renumber_source_never_overwrites_occupied_destination() -> None:
    (
        result,
        receipts,
        audits,
        _findings,
        pathologies,
        mutation_events,
        failed_ops,
        migration_ledger,
    ) = _run(
        governed_binding=True,
        strict=False,
        destination_occupied=True,
    )

    subsections = _subsections(result.state)
    assert tuple(subsections) == ("1", "2", "4")
    assert subsections["4"].children[0].text == "existing destination"
    assert result.disposition == "APPLY_FAILED"
    assert receipts == []
    assert audits == []
    assert pathologies == []
    _assert_required_renumber_no_write_failure(failed_ops)
    assert len(mutation_events) == 1
    assert mutation_events[0].outcome == "skipped"
    assert mutation_events[0].reason_code == "destination_exists"
    assert migration_ledger.events == ()
