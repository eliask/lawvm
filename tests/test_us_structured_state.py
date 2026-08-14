from __future__ import annotations

from dataclasses import replace
import hashlib
import os
from pathlib import Path

import pytest

from lawvm.core.ir import IRNode, LegalAddress, LegalOperation, TextPatchSpec, TextSelector
from lawvm.core.semantic_types import IRNodeKind, StructuralAction, TextPatchKindEnum
from lawvm.core.provenance import OperationSource
from lawvm.us_federal.amendatory import (
    RULE_STRIKE_INSERT_THROUGH_TAIL,
    USAmendatoryReport,
    USAmendmentInstruction,
    USInstructionStatus,
)
from lawvm.us_federal.clause_ast import (
    ClauseASTDependency,
    ClauseASTNodeKind,
    build_clause_ast_from_report,
)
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
    UscSubsectionNode,
    synthetic_usc_section,
)
from lawvm.us_federal.structured_state import (
    STRUCTURED_CHILD_APPEND_RULE_ID,
    STRUCTURED_CHILD_APPEND_REJECTED_RULE_ID,
    STRUCTURED_PAYLOAD_PROJECTION_RULE_ID,
    STRUCTURED_TARGET_MISSING_RULE_ID,
    STRUCTURED_TARGET_TITLE_RULE_ID,
    StructuredApplyStatus,
    StructuredDependency,
    StructuredParityStatus,
    StructuredPilotStatus,
    apply_us_structured_operations,
    apply_us_structured_operation,
    compare_structured_after_release,
    run_us_structured_release_point_pilot,
    source_document_to_ir,
    project_clause_ast_dependencies,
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


def _canonical_archive_available() -> bool:
    root = os.environ.get("LAWVM_CANONICAL_DATA_ROOT")
    if not root:
        return False
    return (Path(root) / "data" / "us_federal.farchive").exists()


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


def test_source_document_to_ir_attaches_exact_nested_structural_paths() -> None:
    section = synthetic_usc_section(title=10, section="2", text="(a) Intro.")
    base = LegalAddress(path=(("title", "10"), ("section", "2")))
    nodes = (
        UscSubsectionNode(
            address=LegalAddress(path=(*base.path, ("subsection", "a"))),
            label="a",
            kind="subsection",
            indent_depth=0,
            text="(a) Intro.",
        ),
        UscSubsectionNode(
            address=LegalAddress(
                path=(*base.path, ("subsection", "a"), ("paragraph", "1"))
            ),
            label="1",
            kind="paragraph",
            indent_depth=1,
            text="(1) Parent.",
        ),
        UscSubsectionNode(
            address=LegalAddress(
                path=(
                    *base.path,
                    ("subsection", "a"),
                    ("paragraph", "1"),
                    ("subparagraph", "A"),
                )
            ),
            label="A",
            kind="subparagraph",
            indent_depth=2,
            text="(A) Child.",
        ),
        UscSubsectionNode(
            address=LegalAddress(
                path=(
                    *base.path,
                    ("subsection", "a"),
                    ("paragraph", "1"),
                    ("subparagraph", "B"),
                )
            ),
            label="B",
            kind="subparagraph",
            indent_depth=2,
            text="(B) Preserved.",
        ),
    )
    document = UscSourceDocument(
        title=10,
        year="2020",
        locator="us://usc/2020/title10.htm",
        sections=(section,),
        report=UscSourceShapeReport(title=10, year="2020", section_count=1, repealed_count=0),
    )
    state = source_document_to_ir(document, structural_nodes_by_section={"2": nodes}).root
    paragraph = state.children[0].children[0].children[0]
    assert paragraph.label == "1"
    assert [(child.kind.value, child.label) for child in paragraph.children] == [
        ("subparagraph", "A"),
        ("subparagraph", "B"),
    ]
    operation = LegalOperation(
        op_id="us-structured-subtree-through-tail",
        sequence=1,
        action=StructuralAction.TEXT_PATCH,
        target=LegalAddress(
            path=(
                ("title", "10"),
                ("section", "2"),
                ("subsection", "a"),
                ("paragraph", "1"),
            )
        ),
        text_patch=TextPatchSpec(
            kind=TextPatchKindEnum.REPLACE,
            selector=TextSelector(match_text="Parent.", end_match_text="Child."),
            replacement="New.",
        ),
        provenance_tags=(RULE_STRIKE_INSERT_THROUGH_TAIL,),
    )
    result = apply_us_structured_operation(state, operation)
    assert result.applied
    updated_paragraph = result.state.children[0].children[0].children[0]
    assert updated_paragraph.text == "(1) New."
    assert [(child.kind.value, child.label) for child in updated_paragraph.children] == [
        ("subparagraph", "B")
    ]
    assert updated_paragraph.children[0].text == "(B) Preserved."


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
    assert operation.text_patch is not None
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


def test_structured_text_patch_declares_parent_section_composition_path() -> None:
    state = source_document_to_ir(_source_document()).root
    operation = LegalOperation(
        op_id="us-structured-parent-composition",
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
            replacement="New text",
        ),
    )
    result = apply_us_structured_operation(state, operation)
    assert result.applied
    section = result.state.children[0]
    assert "(a) New text." in section.text
    assert "(a) Old text." not in section.text
    assert result.receipt is not None
    assert result.receipt.replaced_paths == ((("section", "1"),),)
    assert result.invariant_account is not None
    assert result.invariant_account.recovery_declaration_status == "validated"
    assert result.invariant_account.mutation_boundary_status == "proved"


def test_structured_text_patch_refuses_ambiguous_parent_composition() -> None:
    subsection = IRNode(
        kind=IRNodeKind.SUBSECTION,
        label="a",
        text="(a) Old.",
        attrs={"source_kind": "subsection"},
    )
    other = IRNode(
        kind=IRNodeKind.SUBSECTION,
        label="b",
        text="(b) Other.",
        attrs={"source_kind": "subsection"},
    )
    section = IRNode(
        kind=IRNodeKind.SECTION,
        label="1",
        text="(a) Old. (b) Other. (a) Old. (b) Other.",
        attrs={"source_kind": "section"},
        children=(subsection, other),
    )
    state = IRNode(
        kind=IRNodeKind.BODY,
        label="10",
        attrs={"title": "10"},
        children=(section,),
    )
    operation = LegalOperation(
        op_id="us-structured-parent-composition-ambiguous",
        sequence=1,
        action=StructuralAction.TEXT_PATCH,
        target=LegalAddress(
            path=(("title", "10"), ("section", "1"), ("subsection", "a"))
        ),
        text_patch=TextPatchSpec(
            kind=TextPatchKindEnum.REPLACE,
            selector=TextSelector(match_text="Old."),
            replacement="New.",
        ),
    )
    result = apply_us_structured_operation(state, operation)
    assert result.status is StructuredApplyStatus.REFUSED
    assert result.finding is not None
    assert result.finding.rule_id == (
        "us_structured_state_parent_text_composition_unresolved"
    )
    assert result.state == state


def test_structured_text_patch_applies_typed_bounded_through_selector() -> None:
    state = source_document_to_ir(_source_document()).root
    operation = LegalOperation(
        op_id="us-structured-through-tail",
        sequence=1,
        action=StructuralAction.TEXT_PATCH,
        target=LegalAddress(
            path=(("title", "10"), ("section", "1"), ("subsection", "a"))
        ),
        text_patch=TextPatchSpec(
            kind=TextPatchKindEnum.REPLACE,
            selector=TextSelector(
                match_text="Old",
                end_match_text="text.",
            ),
            replacement="New text.",
        ),
    )
    assert operation.text_patch is not None
    result = apply_us_structured_operation(state, operation)
    assert result.applied
    assert result.state.children[0].children[0].text == "(a) New text."

    absent_end = replace(
        operation,
        op_id="us-structured-through-tail-absent-end",
        text_patch=replace(
            operation.text_patch,
            selector=replace(
                operation.text_patch.selector,
                end_match_text="not present",
            ),
        ),
    )
    refused = apply_us_structured_operation(state, absent_end)
    assert refused.status is StructuredApplyStatus.REFUSED
    assert refused.finding is not None
    assert refused.finding.rule_id == "us_structured_state_text_selector_unresolved"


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
    base_coordinate = replace(
        base_coordinate,
        release_label="113-99",
        source_locator="us://usc-uslm/113-99/title10.xml",
    )
    after_coordinate = replace(
        after_coordinate,
        release_label="113-100",
        source_locator="us://usc-uslm/113-100/title10.xml",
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


def test_structured_insert_projects_quoted_content_and_appends_typed_child() -> None:
    state = source_document_to_ir(_source_document()).root
    payload_child = IRNode(
        kind=state.children[0].children[0].kind,
        label="c",
        text="(c) Appended child.",
        attrs={"source_kind": "subsection"},
    )
    payload = IRNode(
        kind=IRNodeKind.CONTENT,
        text="(c) Appended child.",
        children=(payload_child,),
    )
    host = LegalAddress(path=(("title", "10"), ("section", "1")))
    operation = LegalOperation(
        op_id="us-structured-child-append",
        sequence=1,
        action=StructuralAction.INSERT,
        target=host,
        anchor=host,
        payload=payload,
        witness_rule_id="us_amend_insert_at_end_new_subunit",
    )
    result = apply_us_structured_operation(state, operation)
    assert result.status is StructuredApplyStatus.APPLIED
    assert result.receipt is not None
    assert result.receipt.helper == "us_structured_state.apply::insert::section"
    assert STRUCTURED_CHILD_APPEND_RULE_ID in result.receipt.named_rule_ids
    assert result.receipt.landed_primary_path == (
        ("section", "1"),
        ("subsection", "c"),
    )
    assert result.receipt.created_paths == ((("section", "1"),),)
    assert [child.label for child in result.state.children[0].children] == ["a", "b", "c"]

    occupied = replace(
        operation,
        op_id="us-structured-child-append-occupied",
        payload=replace(payload, children=(replace(payload_child, label="a"),)),
    )
    occupied_result = apply_us_structured_operation(state, occupied)
    assert occupied_result.status is StructuredApplyStatus.REFUSED
    assert occupied_result.finding is not None
    assert occupied_result.finding.rule_id == "us_structured_state_occupied_destination"


def test_structured_insert_rejects_malformed_child_payload_without_widening() -> None:
    state = source_document_to_ir(_source_document()).root
    host = LegalAddress(path=(("title", "10"), ("section", "1")))
    malformed = LegalOperation(
        op_id="us-structured-child-append-malformed",
        sequence=1,
        action=StructuralAction.INSERT,
        target=host,
        anchor=host,
        payload=IRNode(kind=IRNodeKind.CONTENT, text="not a structural child"),
        witness_rule_id="us_amend_insert_at_end_new_subunit",
    )
    result = apply_us_structured_operation(state, malformed)
    assert result.status is StructuredApplyStatus.REFUSED
    assert result.finding is not None
    assert result.finding.rule_id == STRUCTURED_CHILD_APPEND_REJECTED_RULE_ID

    sibling_payload = IRNode(
        kind=IRNodeKind.CONTENT,
        text="(c) Appended child.",
        children=(
            IRNode(
                kind=state.children[0].children[0].kind,
                label="c",
                text="(c) Appended child.",
                attrs={"source_kind": "paragraph"},
            ),
        ),
    )
    sibling = replace(
        malformed,
        op_id="us-structured-sibling-wrong-kind",
        target=LegalAddress(
            path=(("title", "10"), ("section", "1"), ("subsection", "c"))
        ),
        anchor=LegalAddress(
            path=(("title", "10"), ("section", "1"), ("subsection", "b"))
        ),
        payload=sibling_payload,
    )
    sibling_result = apply_us_structured_operation(state, sibling)
    assert sibling_result.status is StructuredApplyStatus.REFUSED
    assert sibling_result.finding is not None
    assert sibling_result.finding.rule_id == STRUCTURED_PAYLOAD_PROJECTION_RULE_ID


def test_structured_replace_projects_typed_child_without_escalating_granularity() -> None:
    state = source_document_to_ir(_source_document()).root
    target = LegalAddress(
        path=(("title", "10"), ("section", "1"), ("subsection", "a"))
    )
    replacement_child = IRNode(
        kind=IRNodeKind.SUBSECTION,
        label="a",
        text="(a) Replaced text.",
        attrs={"source_kind": "subsection"},
    )
    operation = LegalOperation(
        op_id="us-structured-replace-quoted-content",
        sequence=1,
        action=StructuralAction.REPLACE,
        target=target,
        payload=IRNode(
            kind=IRNodeKind.CONTENT,
            text="(a) Replaced text.",
            children=(replacement_child,),
        ),
    )
    result = apply_us_structured_operation(state, operation)
    assert result.status is StructuredApplyStatus.APPLIED
    assert result.receipt is not None
    assert result.receipt.replaced_paths == (
        (("section", "1"),),
    )
    assert result.state.children[0].children[0].text == "(a) Replaced text."
    assert "(a) Replaced text." in result.state.children[0].text
    assert [child.label for child in result.state.children[0].children] == ["a", "b"]
    assert result.invariant_account is not None
    assert result.invariant_account.recovery_declaration_status == "validated"

    malformed = replace(
        operation,
        op_id="us-structured-replace-wrong-level",
        payload=IRNode(
            kind=IRNodeKind.CONTENT,
            children=(
                IRNode(
                    kind=IRNodeKind.PARAGRAPH,
                    label="a",
                    text="(a) wrong level",
                    attrs={"source_kind": "paragraph"},
                ),
            ),
        ),
    )
    refused = apply_us_structured_operation(state, malformed)
    assert refused.status is StructuredApplyStatus.REFUSED
    assert refused.finding is not None
    assert refused.finding.rule_id == STRUCTURED_PAYLOAD_PROJECTION_RULE_ID


def test_structured_section_insert_projects_one_typed_section_from_content() -> None:
    """A whole-section CONTENT carrier lands one SECTION and never widens."""

    state = source_document_to_ir(_source_document()).root
    section = IRNode(
        kind=IRNodeKind.SECTION,
        label="2",
        text="§ 2. New section.",
        attrs={"source_kind": "section"},
    )
    operation = LegalOperation(
        op_id="us-structured-section-insert",
        sequence=1,
        action=StructuralAction.INSERT,
        target=LegalAddress(path=(("title", "10"), ("section", "2"))),
        payload=IRNode(kind=IRNodeKind.CONTENT, children=(section,)),
    )
    result = apply_us_structured_operation(state, operation)
    assert result.applied
    assert result.receipt is not None
    assert [child.label for child in result.state.children] == ["1", "2"]
    assert result.state.children[-1].text == "§ 2. New section."

    replacement = IRNode(
        kind=IRNodeKind.SECTION,
        label="1",
        text="§ 1. Replaced section.",
        attrs={"source_kind": "section"},
    )
    replaced = apply_us_structured_operation(
        state,
        replace(
            operation,
            op_id="us-structured-section-replace",
            action=StructuralAction.REPLACE,
            target=LegalAddress(path=(("title", "10"), ("section", "1"))),
            payload=IRNode(kind=IRNodeKind.CONTENT, children=(replacement,)),
        ),
    )
    assert replaced.applied
    assert replaced.state.children[0].text == "§ 1. Replaced section."

    smuggled = replace(
        operation,
        op_id="us-structured-section-insert-multi-child",
        payload=IRNode(
            kind=IRNodeKind.CONTENT,
            children=(section, replace(section, label="3")),
        ),
    )
    refused = apply_us_structured_operation(state, smuggled)
    assert refused.status is StructuredApplyStatus.REFUSED
    assert refused.finding is not None
    assert refused.finding.rule_id == STRUCTURED_PAYLOAD_PROJECTION_RULE_ID


@pytest.mark.skipif(
    not _canonical_archive_available(),
    reason="canonical us_federal.farchive not linked (LAWVM_CANONICAL_DATA_ROOT unset)",
)
def test_real_title11_1232_insert_lands_through_structured_state_seam() -> None:
    """PL 115-72 §1005(a)'s fresh positive-law section is structurally admitted."""

    from lawvm.us_federal.amendatory import lower_plaw_amendatory
    from lawvm.us_federal.source_tree import parse_usc_title_document
    from lawvm.us_federal.sources import open_us_federal_farchive, read_plaw, read_usc_annual

    archive = open_us_federal_farchive(readonly=True)
    try:
        before = read_usc_annual(archive, 2016, 11)
        plaw = read_plaw(archive, 115, 72)
    finally:
        archive.close()
    assert before is not None
    assert plaw is not None

    document = parse_usc_title_document(
        before,
        title=11,
        year="2016",
        locator="us://usc/2016/title11.htm",
    )
    state = source_document_to_ir(document).root
    lowered = lower_plaw_amendatory(
        plaw,
        statute_id="PL 115-72",
        enacted="2017-10-26",
        proof_title="11",
    )
    instruction = next(
        item
        for item in lowered.instructions
        if item.operation is not None
        and item.operation.target.path == (("title", "11"), ("section", "1232"))
    )
    assert instruction.operation is not None
    result = apply_us_structured_operation(state, instruction.operation)
    assert result.applied
    assert result.receipt is not None
    section = next(child for child in result.state.children if child.label == "1232")
    assert section.kind is IRNodeKind.SECTION
    assert "debtor" in section.text


@pytest.mark.skipif(
    not _canonical_archive_available(),
    reason="canonical us_federal.farchive not linked (LAWVM_CANONICAL_DATA_ROOT unset)",
)
def test_real_title11_1222_bounded_through_selector_applies() -> None:
    """PL 115-72 §1005(b)(1)(A)(i) replaces a bounded §1222 phrase."""

    from lawvm.us_federal.amendatory import lower_plaw_amendatory
    from lawvm.us_federal.source_tree import parse_usc_title_document
    from lawvm.us_federal.sources import open_us_federal_farchive, read_plaw, read_usc_annual

    archive = open_us_federal_farchive(readonly=True)
    try:
        before = read_usc_annual(archive, 2016, 11)
        plaw = read_plaw(archive, 115, 72)
    finally:
        archive.close()
    assert before is not None
    assert plaw is not None

    document = parse_usc_title_document(
        before,
        title=11,
        year="2016",
        locator="us://usc/2016/title11.htm",
    )
    state = source_document_to_ir(document).root
    lowered = lower_plaw_amendatory(
        plaw,
        statute_id="PL 115-72",
        enacted="2017-10-26",
        proof_title="11",
    )
    instruction = next(
        item
        for item in lowered.instructions
        if item.operation is not None
        and item.operation.target.path
        == (
            ("title", "11"),
            ("section", "1222"),
            ("subsection", "a"),
            ("paragraph", "2"),
        )
        and item.operation.text_patch is not None
        and item.operation.text_patch.selector.end_match_text == "the holder"
    )
    assert instruction.operation is not None
    assert instruction.operation.text_patch is not None
    result = apply_us_structured_operation(state, instruction.operation)
    assert result.applied
    assert result.receipt is not None
    section = next(child for child in result.state.children if child.label == "1222")
    subsection = next(child for child in section.children if child.label == "a")
    paragraph = next(child for child in subsection.children if child.label == "2")
    assert "unless the holder" in paragraph.text
    assert "unless—" not in paragraph.text
    assert not paragraph.children
    assert "of a particular claim agrees to a different treatment" in paragraph.text
    assert "unless the holder" in section.text
    assert "unless—" not in section.text
    assert result.invariant_account is not None
    assert result.invariant_account.recovery_declaration_status == "validated"


@pytest.mark.skipif(
    not _canonical_archive_available(),
    reason="canonical us_federal.farchive not linked (LAWVM_CANONICAL_DATA_ROOT unset)",
)
def test_real_title11_1228_1229_structured_operations_stay_typed() -> None:
    """PL 115-72 §1005(b)(1)(B)/(C) stays total through the structured seam."""

    from lawvm.core.tree_ops import resolve
    from lawvm.us_federal.amendatory import lower_plaw_amendatory
    from lawvm.us_federal.source_tree import parse_usc_title_document
    from lawvm.us_federal.sources import open_us_federal_farchive, read_plaw, read_usc_annual

    archive = open_us_federal_farchive(readonly=True)
    try:
        before = read_usc_annual(archive, 2016, 11)
        plaw = read_plaw(archive, 115, 72)
    finally:
        archive.close()
    assert before is not None
    assert plaw is not None

    state = source_document_to_ir(
        parse_usc_title_document(
            before,
            title=11,
            year="2016",
            locator="us://usc/2016/title11.htm",
        )
    ).root
    lowered = lower_plaw_amendatory(
        plaw,
        statute_id="PL 115-72",
        enacted="2017-10-26",
        proof_title="11",
    )
    instructions = tuple(
        item.operation
        for item in lowered.instructions
        if item.operation is not None
        and item.operation.target.path[:2]
        in {
            (("title", "11"), ("section", "1228")),
            (("title", "11"), ("section", "1229")),
        }
    )
    assert instructions
    current = state
    results = []
    for operation in instructions:
        result = apply_us_structured_operation(current, operation)
        assert result.applied, result.finding
        assert result.receipt is not None
        current = result.state
        results.append(result)
    assert resolve(
        current,
        (("section", "1228"), ("subsection", "c"), ("paragraph", "2")),
    ) is not None
    assert resolve(
        current,
        (("section", "1229"), ("subsection", "a"), ("paragraph", "4")),
    ) is not None
    assert any(
        result.finding is not None
        and result.finding.rule_id
        == "us_structured_state_parent_text_composition_partial_source"
        for result in results
    )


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


def test_clause_ast_dependencies_project_only_typed_operation_edges() -> None:
    target_one = LegalAddress(path=(("title", "10"), ("section", "1")))
    target_two = LegalAddress(path=(("title", "10"), ("section", "2")))
    first = LegalOperation(
        op_id="ast-first",
        sequence=1,
        action=StructuralAction.REPLACE,
        target=target_one,
        group_id="ast-wave",
        source=OperationSource(statute_id="PL 1-1", raw_text="first"),
    )
    second = LegalOperation(
        op_id="ast-second",
        sequence=2,
        action=StructuralAction.REPLACE,
        target=target_two,
        group_id="ast-wave",
        source=OperationSource(statute_id="PL 1-1", raw_text="second"),
    )
    report = USAmendatoryReport(
        statute_id="PL 1-1",
        enacted="2020-01-01",
        title_targets=("10",),
        instructions=(
            USAmendmentInstruction(
                instruction_id="ast-first",
                instruction_status=USInstructionStatus.ACCEPTED,
                witness_rule_id="synthetic.ast",
                action="replace",
                target_address=target_one,
                operation=first,
            ),
            USAmendmentInstruction(
                instruction_id="ast-second",
                instruction_status=USInstructionStatus.ACCEPTED,
                witness_rule_id="synthetic.ast",
                action="replace",
                target_address=target_two,
                operation=second,
            ),
        ),
    )
    ast = build_clause_ast_from_report(report, source_artifact_id="plaw://1-1")
    projection = project_clause_ast_dependencies(ast)
    assert projection.replay_authorized is False
    assert projection.findings == ()
    assert projection.dependencies == (
        StructuredDependency(
            predecessor_op_id="ast-first",
            successor_op_id="ast-second",
            rule_id="us_clause_ast_source_order_dependency",
        ),
    )

    operation_node = next(
        node for node in ast.nodes if node.kind is ClauseASTNodeKind.OPERATION
    )
    rejected = replace(
        ast,
        dependencies=(
            *ast.dependencies,
            ClauseASTDependency(
                predecessor_id=ast.root_id,
                successor_id=operation_node.node_id,
                rule_id="synthetic.container_edge",
            ),
        ),
    )
    rejected_projection = project_clause_ast_dependencies(rejected)
    assert any(
        finding.rule_id == "us_structured_state_clause_ast_dependency_rejected"
        for finding in rejected_projection.findings
    )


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


def test_structured_batch_allows_dependent_selector_after_witnessed_noop() -> None:
    state = source_document_to_ir(_source_document()).root
    noop = LegalOperation(
        op_id="noop-parent",
        sequence=1,
        action=StructuralAction.TEXT_PATCH,
        target=LegalAddress(
            path=(("title", "10"), ("section", "1"), ("subsection", "a"))
        ),
        text_patch=TextPatchSpec(
            kind=TextPatchKindEnum.REPLACE,
            selector=TextSelector(match_text="Old text"),
            replacement="Old text",
        ),
    )
    dependent = replace(
        noop,
        op_id="dependent-child",
        sequence=2,
        text_patch=TextPatchSpec(
            kind=TextPatchKindEnum.REPLACE,
            selector=TextSelector(match_text="Old text"),
            replacement="Child text",
        ),
    )
    result = apply_us_structured_operations(
        state,
        (noop, dependent),
        dependencies=(StructuredDependency("noop-parent", "dependent-child"),),
    )
    assert result.results[0].no_op
    assert result.results[1].applied
    assert "Child text" in result.state.children[0].children[0].children[0].text


def test_structured_batch_rejects_dependency_predecessor_outside_batch() -> None:
    state = source_document_to_ir(_source_document()).root
    operation = LegalOperation(
        op_id="only-op",
        sequence=1,
        action=StructuralAction.REPEAL,
        target=LegalAddress(path=(("title", "10"), ("section", "1"))),
    )
    with pytest.raises(ValueError, match="dependency predecessor"):
        apply_us_structured_operations(
            state,
            (operation,),
            dependencies=(StructuredDependency("missing-op", "only-op"),),
        )


def test_release_point_pilot_runs_parse_apply_and_after_parity() -> None:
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
    base_coordinate = _coordinate(
        base_xml,
        role=ReleasePointRole.BASE,
        incorporation=IncorporationAccount(),
    )
    base_coordinate = replace(
        base_coordinate,
        source_locator="us://usc-uslm/113-99/title10.xml",
    )
    after_coordinate = _coordinate(
        after_xml,
        role=ReleasePointRole.ORACLE,
        incorporation=IncorporationAccount(incorporated=(PublicLawRef(113, 100),)),
    )
    after_coordinate = replace(
        after_coordinate,
        source_locator="us://usc-uslm/113-100/title10.xml",
    )

    class Archive:
        def __init__(self, values: dict[str, bytes]) -> None:
            self.values = values

        def get(self, locator: str) -> bytes | None:
            return self.values.get(locator)

        def locators(self, pattern: str = "%") -> list[str]:
            return list(self.values)

    oracle_state = uslm_bytes_to_structured_state(
        after_xml,
        title=10,
        coordinate=after_coordinate,
    )
    operation = LegalOperation(
        op_id="pilot-replace-section",
        sequence=1,
        action=StructuralAction.REPLACE,
        target=LegalAddress(path=(("title", "10"), ("section", "1"))),
        payload=oracle_state.root.children[0],
    )
    pilot = run_us_structured_release_point_pilot(
        Archive(
            {
                base_coordinate.source_locator: base_xml,
                after_coordinate.source_locator: after_xml,
            }
        ),
        title=10,
        candidates=(base_coordinate,),
        after=after_coordinate,
        required_laws=(PublicLawRef(113, 100),),
        operations=(operation,),
    )
    assert pilot.status is StructuredPilotStatus.EXACT
    assert pilot.comparable
    assert pilot.parity is not None and pilot.parity.exact
    assert pilot.batch is not None and pilot.batch.applied_count == 1
    assert pilot.base_state is not None and pilot.oracle_state is not None
    assert pilot.to_jsonable()["replay_authorized"] is False


def test_release_point_pilot_blocks_missing_straddle_and_rejects_after_as_base() -> None:
    xml = b'''<?xml version="1.0"?>
<uscDoc xmlns="http://xml.house.gov/schemas/uslm/1.0" identifier="/us/usc/t10">
  <main><section identifier="/us/usc/t10/s1"><num value="1">1</num>
    <subsection identifier="/us/usc/t10/s1/a"><num value="a">(a)</num><content>Text</content></subsection>
  </section></main>
</uscDoc>'''
    after = _coordinate(
        xml,
        role=ReleasePointRole.ORACLE,
        incorporation=IncorporationAccount(incorporated=(PublicLawRef(113, 100),)),
    )

    class Archive:
        def get(self, locator: str) -> bytes | None:
            return xml if locator == after.source_locator else None

        def locators(self, pattern: str = "%") -> list[str]:
            return [after.source_locator]

    pilot = run_us_structured_release_point_pilot(
        Archive(),
        title=10,
        candidates=(after,),
        after=after,
        required_laws=(PublicLawRef(113, 100),),
    )
    assert pilot.status is StructuredPilotStatus.BLOCKED
    assert pilot.straddle.comparable is False
    assert pilot.base_state is None
    assert pilot.parity is None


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
