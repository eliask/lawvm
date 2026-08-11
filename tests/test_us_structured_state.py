from __future__ import annotations

from dataclasses import replace
import hashlib

import pytest

from lawvm.core.ir import IRNode, LegalAddress, LegalOperation, TextPatchSpec, TextSelector
from lawvm.core.semantic_types import StructuralAction, TextPatchKindEnum
from lawvm.us_federal.release_points import (
    IncorporationAccount,
    PublicLawRef,
    ReleasePointCoordinate,
    ReleasePointRole,
    resolve_straddle,
)
from lawvm.us_federal.source_tree import (
    UscSourceDocument,
    UscSourceShapeReport,
    synthetic_usc_section,
)
from lawvm.us_federal.structured_state import (
    STRUCTURED_TARGET_MISSING_RULE_ID,
    STRUCTURED_TARGET_TITLE_RULE_ID,
    StructuredApplyStatus,
    StructuredDependency,
    StructuredParityStatus,
    apply_us_structured_operations,
    apply_us_structured_operation,
    compare_structured_after_release,
    source_document_to_ir,
    uslm_bytes_to_structured_state,
)


def _source_document() -> UscSourceDocument:
    section = synthetic_usc_section(
        title=10,
        section="1",
        text="(a) Old text. (1) Child text. (b) Other text.",
    )
    return UscSourceDocument(
        title=10,
        year="2020",
        locator="us://usc/2020/title10.htm",
        sections=(section,),
        report=UscSourceShapeReport(title=10, year="2020", section_count=1, repealed_count=0),
    )


def _coordinate(
    data: bytes,
    *,
    role: ReleasePointRole = ReleasePointRole.ORACLE,
    incorporation: IncorporationAccount | None = None,
) -> ReleasePointCoordinate:
    return ReleasePointCoordinate(
        release_label="113-100",
        title_code="10",
        source_locator="us://usc-uslm/113-100/title10.xml",
        digest="sha256:" + hashlib.sha256(data).hexdigest(),
        role=role,
        incorporation=incorporation or IncorporationAccount(),
    )


def test_source_document_to_ir_preserves_section_and_nested_source_nodes() -> None:
    state = source_document_to_ir(_source_document(), source_digest="sha256:" + "0" * 64)
    assert state.root.kind.value == "body"
    assert state.root.label == "10"
    section = state.root.children[0]
    assert section.kind.value == "section"
    assert section.label == "1"
    assert section.attrs["heading"] == ""
    assert [child.label for child in section.children] == ["a", "b"]
    assert section.children[0].children[0].label == "1"
    assert state.statute.metadata["jurisdiction"] == "us_federal"


def test_structured_text_patch_uses_core_tree_ops_and_real_subtree_receipt() -> None:
    state = source_document_to_ir(_source_document()).root
    operation = LegalOperation(
        op_id="us-structured-1",
        sequence=1,
        action=StructuralAction.TEXT_PATCH,
        target=LegalAddress(
            path=(
                ("title", "10"),
                ("section", "1"),
                ("subsection", "a"),
            )
        ),
        text_patch=TextPatchSpec(
            kind=TextPatchKindEnum.REPLACE,
            selector=TextSelector(match_text="Old text", occurrence=0),
            replacement="New text",
        ),
    )
    result = apply_us_structured_operation(state, operation)
    assert result.status is StructuredApplyStatus.APPLIED
    assert result.receipt is not None
    assert result.receipt.pre_hashes
    assert result.receipt.post_hashes
    assert result.receipt.pre_hashes != result.receipt.post_hashes
    assert result.state.children[0].children[0].text.startswith("(a) New text")
    assert result.receipt.helper == "us_structured_state.apply::text_replace::subsection"
    assert result.audit_status == "proved"
    assert result.invariant_account is not None
    assert result.invariant_account.receipt_totality_status == "proved"
    assert result.invariant_account.coverage_status == "emitted"
    assert result.observations


def test_structured_repeal_is_copy_on_write_and_receipted() -> None:
    state = source_document_to_ir(_source_document()).root
    operation = LegalOperation(
        op_id="us-structured-repeal",
        sequence=1,
        action=StructuralAction.REPEAL,
        target=LegalAddress(path=(("title", "10"), ("section", "1"))),
    )
    result = apply_us_structured_operation(state, operation)
    assert result.applied
    assert result.receipt is not None
    assert result.state.children == ()
    assert state.children


def test_structured_content_identical_apply_is_typed_no_op() -> None:
    state = source_document_to_ir(_source_document()).root
    operation = LegalOperation(
        op_id="us-structured-noop",
        sequence=1,
        action=StructuralAction.TEXT_PATCH,
        target=LegalAddress(
            path=(("title", "10"), ("section", "1"), ("subsection", "a"))
        ),
        text_patch=TextPatchSpec(
            kind=TextPatchKindEnum.REPLACE,
            selector=TextSelector(match_text="Old text", occurrence=0),
            replacement="Old text",
        ),
    )

    result = apply_us_structured_operation(state, operation)

    assert result.status is StructuredApplyStatus.NO_OP
    assert not result.applied
    assert result.no_op
    assert result.receipt is None
    assert result.outcome.no_op_record is not None
    assert result.outcome.no_op_record.rule_id == "us_structured_state_apply_noop"
    assert result.invariant_account is not None
    assert not result.invariant_account.candidate_write
    assert result.invariant_account.coverage_status == "not_applicable"


def test_structured_target_title_and_missing_paths_are_blocked() -> None:
    state = source_document_to_ir(_source_document()).root
    wrong_title = LegalOperation(
        op_id="wrong-title",
        sequence=1,
        action=StructuralAction.REPEAL,
        target=LegalAddress(path=(("title", "11"), ("section", "1"))),
    )
    missing = LegalOperation(
        op_id="missing",
        sequence=1,
        action=StructuralAction.REPEAL,
        target=LegalAddress(path=(("title", "10"), ("section", "999"))),
    )
    wrong_result = apply_us_structured_operation(state, wrong_title)
    missing_result = apply_us_structured_operation(state, missing)
    assert wrong_result.status is StructuredApplyStatus.REFUSED
    assert wrong_result.finding is not None
    assert wrong_result.finding.rule_id == STRUCTURED_TARGET_TITLE_RULE_ID
    assert missing_result.finding is not None
    assert missing_result.finding.rule_id == STRUCTURED_TARGET_MISSING_RULE_ID


def test_uslm_bytes_to_structured_state_preserves_nested_labels() -> None:
    xml = b'''<?xml version="1.0"?>
<uscDoc xmlns="http://xml.house.gov/schemas/uslm/1.0" identifier="/us/usc/t10">
  <main><section identifier="/us/usc/t10/s1">
    <num value="1">&#167; 1.</num><heading>Heading</heading>
    <subsection identifier="/us/usc/t10/s1/a"><num value="a">(a)</num>
      <content>Parent.</content>
      <paragraph identifier="/us/usc/t10/s1/a/1"><num value="1">(1)</num>
        <content>Child.</content></paragraph>
    </subsection>
  </section></main>
</uscDoc>'''
    state = uslm_bytes_to_structured_state(xml, title=10, coordinate=_coordinate(xml))
    section = state.root.children[0]
    assert section.label == "1"
    assert section.children[0].label == "a"
    assert section.children[0].children[0].label == "1"
    assert section.attrs["source_digest"] == _coordinate(xml).digest


def test_structured_after_parity_requires_proved_straddle_and_preserves_residuals() -> None:
    def release_xml(text: str) -> bytes:
        return f'''<?xml version="1.0"?>
<uscDoc xmlns="http://xml.house.gov/schemas/uslm/1.0" identifier="/us/usc/t10">
  <main><section identifier="/us/usc/t10/s1">
    <num value="1">&#167; 1.</num><heading>Heading</heading>
    <subsection identifier="/us/usc/t10/s1/a"><num value="a">(a)</num>
      <content>{text}</content>
    </subsection>
  </section></main>
</uscDoc>'''.encode()

    base_xml = release_xml("Old text.")
    after_xml = release_xml("New text.")
    law = PublicLawRef(113, 100)
    base_coordinate = _coordinate(base_xml, role=ReleasePointRole.BASE)
    after_coordinate = _coordinate(
        after_xml,
        role=ReleasePointRole.ORACLE,
        incorporation=IncorporationAccount(incorporated=(law,)),
    )
    base_state = uslm_bytes_to_structured_state(
        base_xml,
        title=10,
        coordinate=base_coordinate,
    )
    after_state = uslm_bytes_to_structured_state(
        after_xml,
        title=10,
        coordinate=after_coordinate,
    )
    straddle = resolve_straddle(
        (base_coordinate,),
        after_coordinate,
        required_laws=(law,),
    )
    assert straddle.comparable

    operation = LegalOperation(
        op_id="structured-after-replace",
        sequence=1,
        action=StructuralAction.REPLACE,
        target=LegalAddress(path=(("title", "10"), ("section", "1"))),
        payload=after_state.root.children[0],
    )
    replayed = apply_us_structured_operation(base_state.root, operation)
    assert replayed.applied

    exact = compare_structured_after_release(
        replayed.state,
        base_state=base_state,
        oracle_state=after_state,
        straddle=straddle,
    )
    assert exact.status is StructuredParityStatus.EXACT
    assert exact.exact
    assert exact.changed_paths == ()
    assert exact.replayed_tree_digest == exact.oracle_tree_digest

    divergent = compare_structured_after_release(
        base_state.root,
        base_state=base_state,
        oracle_state=after_state,
        straddle=straddle,
    )
    assert divergent.status is StructuredParityStatus.DIVERGENT
    assert divergent.changed_paths

    blocked_after = replace(after_coordinate, role=ReleasePointRole.UNKNOWN)
    blocked_straddle = resolve_straddle(
        (base_coordinate,),
        blocked_after,
        required_laws=(law,),
    )
    blocked = compare_structured_after_release(
        replayed.state,
        base_state=base_state,
        oracle_state=after_state,
        straddle=blocked_straddle,
    )
    assert blocked.status is StructuredParityStatus.BLOCKED
    assert blocked.changed_paths == ()


def test_structured_insert_requires_empty_destination_and_uses_core_receipt() -> None:
    state = source_document_to_ir(_source_document()).root
    payload = IRNode(kind=state.children[0].children[0].kind, label="c", text="Inserted")
    operation = LegalOperation(
        op_id="us-structured-insert",
        sequence=1,
        action=StructuralAction.INSERT,
        target=LegalAddress(
            path=(("title", "10"), ("section", "1"), ("subsection", "c"))
        ),
        anchor=LegalAddress(
            path=(("title", "10"), ("section", "1"), ("subsection", "b"))
        ),
        payload=payload,
    )
    result = apply_us_structured_operation(state, operation)
    assert result.applied
    assert result.receipt is not None
    assert result.receipt.created_paths
    assert [child.label for child in result.state.children[0].children] == ["a", "b", "c"]

    occupied = replace(
        operation,
        op_id="us-structured-insert-occupied",
        target=LegalAddress(
            path=(("title", "10"), ("section", "1"), ("subsection", "a"))
        ),
    )
    refused = apply_us_structured_operation(state, occupied)
    assert refused.status is StructuredApplyStatus.REFUSED
    assert refused.finding is not None
    assert refused.finding.rule_id == "us_structured_state_occupied_destination"


def test_structured_renumber_and_move_emit_migration_receipts() -> None:
    first = synthetic_usc_section(
        title=10, section="1", text="(a) A. (b) B."
    )
    second = synthetic_usc_section(title=10, section="2", text="(a) Other.")
    document = UscSourceDocument(
        title=10,
        year="2020",
        locator="us://usc/2020/title10.htm",
        sections=(first, second),
        report=UscSourceShapeReport(title=10, year="2020", section_count=2, repealed_count=0),
    )
    state = source_document_to_ir(document).root
    renumber = LegalOperation(
        op_id="renumber-b-c",
        sequence=1,
        action=StructuralAction.RENUMBER,
        target=LegalAddress(path=(("title", "10"), ("section", "1"), ("subsection", "b"))),
        destination=LegalAddress(path=(("title", "10"), ("section", "1"), ("subsection", "c"))),
    )
    renamed = apply_us_structured_operation(state, renumber)
    assert renamed.applied
    renamed_receipt = renamed.receipt
    assert renamed_receipt is not None
    assert "us_structured_state_relabel_migration" in renamed_receipt.migration_rule_ids
    assert renamed.invariant_account is not None
    assert renamed.invariant_account.mutation_boundary_status == "proved"
    renamed_path = renamed_receipt.landed_primary_path
    assert renamed_path is not None
    assert renamed_path[-1] == ("subsection", "c")

    move = LegalOperation(
        op_id="move-c-to-section2",
        sequence=2,
        action=StructuralAction.MOVE,
        target=LegalAddress(path=(("title", "10"), ("section", "1"), ("subsection", "c"))),
        destination=LegalAddress(path=(("title", "10"), ("section", "2"), ("subsection", "d"))),
    )
    moved = apply_us_structured_operation(renamed.state, move)
    assert moved.applied
    assert moved.receipt is not None
    assert "us_structured_state_move_destination" in moved.receipt.migration_rule_ids
    assert moved.invariant_account is not None
    assert moved.invariant_account.mutation_boundary_status == "proved"
    assert [child.label for child in moved.state.children[0].children] == ["a"]
    assert moved.state.children[1].children[-1].label == "d"


def test_structured_batch_refuses_reversed_dependency_without_reordering() -> None:
    state = source_document_to_ir(_source_document()).root
    first = LegalOperation(
        op_id="first",
        sequence=1,
        action=StructuralAction.TEXT_PATCH,
        target=LegalAddress(path=(("title", "10"), ("section", "1"), ("subsection", "a"))),
        text_patch=TextPatchSpec(
            kind=TextPatchKindEnum.REPLACE,
            selector=TextSelector(match_text="Old text"),
            replacement="First text",
        ),
    )
    second = replace(first, op_id="second", sequence=2, text_patch=TextPatchSpec(
        kind=TextPatchKindEnum.REPLACE,
        selector=TextSelector(match_text="First text"),
        replacement="Second text",
    ))
    result = apply_us_structured_operations(
        state,
        (second, first),
        dependencies=(StructuredDependency("first", "second"),),
    )
    assert result.results[0].status is StructuredApplyStatus.REFUSED
    assert result.results[0].finding is not None
    assert result.results[0].finding.rule_id == "us_structured_state_dependency_unresolved"
    assert result.results[1].applied


def test_structured_batch_counts_noop_separately_from_refusal() -> None:
    state = source_document_to_ir(_source_document()).root
    noop = LegalOperation(
        op_id="noop",
        sequence=1,
        action=StructuralAction.TEXT_PATCH,
        target=LegalAddress(
            path=(
                ("title", "10"),
                ("section", "1"),
                ("subsection", "a"),
            )
        ),
        text_patch=TextPatchSpec(
            kind=TextPatchKindEnum.REPLACE,
            selector=TextSelector(match_text="Old text"),
            replacement="Old text",
        ),
    )
    result = apply_us_structured_operations(state, (noop,))
    assert result.applied_count == 0
    assert result.refused_count == 0
    assert result.no_op_count == 1
    assert result.to_jsonable()["no_op_count"] == 1


def test_structured_batch_rejects_duplicate_operation_identity() -> None:
    state = source_document_to_ir(_source_document()).root
    operation = LegalOperation(
        op_id="duplicate",
        sequence=1,
        action=StructuralAction.REPEAL,
        target=LegalAddress(path=(("title", "10"), ("section", "1"))),
    )
    with pytest.raises(ValueError, match="duplicate operation IDs"):
        apply_us_structured_operations(state, (operation, operation))
