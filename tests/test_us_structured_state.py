from __future__ import annotations

import hashlib

from lawvm.core.ir import LegalAddress, LegalOperation, TextPatchSpec, TextSelector
from lawvm.core.semantic_types import StructuralAction, TextPatchKindEnum
from lawvm.us_federal.release_points import (
    IncorporationAccount,
    ReleasePointCoordinate,
    ReleasePointRole,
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
    apply_us_structured_operation,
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


def _coordinate(data: bytes) -> ReleasePointCoordinate:
    return ReleasePointCoordinate(
        release_label="113-100",
        title_code="10",
        source_locator="us://usc-uslm/113-100/title10.xml",
        digest="sha256:" + hashlib.sha256(data).hexdigest(),
        role=ReleasePointRole.ORACLE,
        incorporation=IncorporationAccount(),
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
    assert result.receipt.helper == "us_structured_state.apply.text_patch"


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
