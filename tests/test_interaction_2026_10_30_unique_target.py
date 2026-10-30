"""Unique-or-reject legal targets for Estonia flat paths and UK direct siblings.

Synthetic trees only. No archive.
"""

from lawvm.core.ir import IRNode, IRStatute, LegalAddress, LegalOperation, OperationSource
from lawvm.core.semantic_types import FacetKind, IRNodeKind, StructuralAction
from lawvm.estonia.grafter import (
    _EE_REPLAY_FLAT_PATH_TARGET_AMBIGUOUS_RULE,
    apply_ee_ops,
    apply_ee_ops_conserved,
)
from lawvm.replay_adjudication import CompileAdjudication
from lawvm.uk_legislation.replay_executor import UKReplayExecutor, replay_uk_ops
from lawvm.uk_legislation.replay_target_lookup import (
    UK_REPLAY_TARGET_AMBIGUOUS_DIRECT_SIBLING_RULE_ID,
    UK_REPLAY_TARGET_AMBIGUOUS_RECURSIVE_DESCENT_RULE_ID,
)


def _ee_source() -> OperationSource:
    return OperationSource(statute_id="ee/amendment", title="Amendment")


def _ee_nested_section(chapter_label: str, text: str) -> IRNode:
    return IRNode(
        kind=IRNodeKind.CHAPTER,
        label=chapter_label,
        children=(
            IRNode(
                kind=IRNodeKind.SECTION,
                label="1",
                children=(IRNode(kind=IRNodeKind.SUBSECTION, label="1", text=text),),
            ),
        ),
    )


def _ee_statute(*chapters: IRNode) -> IRStatute:
    return IRStatute(
        statute_id="ee/base",
        title="Base",
        body=IRNode(kind=IRNodeKind.BODY, children=chapters),
    )


def _ee_section_text_op() -> LegalOperation:
    return LegalOperation(
        op_id="ee-flat-section-1",
        sequence=1,
        action=StructuralAction.TEXT_PATCH,
        target=LegalAddress(path=(("section", "1"),)),
        payload=IRNode(
            kind=IRNodeKind.CONTENT,
            text="REPLACED",
            attrs={"old_text": "alpha"},
        ),
        source=_ee_source(),
    )


def _ee_subsection_text(statute: IRStatute, chapter_index: int) -> str:
    section = statute.body.children[chapter_index].children[0]
    return section.children[0].text or ""


def test_ee_flat_path_ambiguous_label_rejects_and_leaves_first_node() -> None:
    """Two same-label sections: flat-path fallback rejects and does not edit the first."""
    statute = _ee_statute(
        _ee_nested_section("1", "alpha"),
        _ee_nested_section("2", "beta"),
    )
    adjudications: list[CompileAdjudication] = []
    op = _ee_section_text_op()

    updated = apply_ee_ops(statute, [op], adjudications_out=adjudications)

    assert _ee_subsection_text(updated, 0) == "alpha"
    assert _ee_subsection_text(updated, 1) == "beta"
    matches = [adj for adj in adjudications if adj.kind == _EE_REPLAY_FLAT_PATH_TARGET_AMBIGUOUS_RULE]
    assert len(matches) == 1
    assert matches[0].blocking is True
    assert matches[0].op_id == op.op_id

    conserved = apply_ee_ops_conserved(statute, [op])
    assert conserved.filter_result.accepted_items == ()
    rejected = conserved.filter_result.rejected_items
    assert len(rejected) == 1
    assert rejected[0].item is op
    assert rejected[0].reason_code == _EE_REPLAY_FLAT_PATH_TARGET_AMBIGUOUS_RULE
    assert _ee_subsection_text(conserved.statute, 0) == "alpha"


def _ee_headed_section(label: str, heading: str, body: str) -> IRNode:
    return IRNode(
        kind=IRNodeKind.SECTION,
        label=label,
        text=heading,
        children=(IRNode(kind=IRNodeKind.SUBSECTION, label="1", text=body),),
    )


def _ee_heading_op(path: tuple[tuple[str, str], ...], op_id: str = "ee-heading") -> LegalOperation:
    return LegalOperation(
        op_id=op_id,
        sequence=1,
        action=StructuralAction.REPLACE,
        target=LegalAddress(path=path, special=FacetKind.HEADING),
        payload=IRNode(kind=IRNodeKind.CONTENT, text="Renamed"),
        source=_ee_source(),
    )


def _ee_section_heading(statute: IRStatute, chapter_index: int, section_index: int = 0) -> str:
    return statute.body.children[chapter_index].children[section_index].text or ""


def test_ee_chapter_qualified_heading_does_not_rename_the_earliest_section() -> None:
    statute = _ee_statute(
        IRNode(
            kind=IRNodeKind.CHAPTER,
            label="1",
            text="Chapter one",
            children=(
                _ee_headed_section("1", "First heading", "first body"),
                _ee_headed_section("1", "Second heading", "second body"),
            ),
        ),
        IRNode(
            kind=IRNodeKind.CHAPTER,
            label="2",
            text="Chapter two",
            children=(_ee_headed_section("1", "Other heading", "other body"),),
        ),
    )
    op = _ee_heading_op((("chapter", "1"), ("section", "1")))
    adjudications: list[CompileAdjudication] = []

    updated = apply_ee_ops(statute, [op], adjudications_out=adjudications)

    assert _ee_section_heading(updated, 0, 0) == "First heading"
    assert _ee_section_heading(updated, 0, 1) == "Second heading"
    assert _ee_section_heading(updated, 1, 0) == "Other heading"
    assert updated.body.children[0].text == "Chapter one"
    assert updated.body.children[0].children[0].children[0].text == "first body"
    matches = [adj for adj in adjudications if adj.kind == _EE_REPLAY_FLAT_PATH_TARGET_AMBIGUOUS_RULE]
    assert len(matches) == 1
    assert matches[0].blocking is True
    assert matches[0].op_id == op.op_id

    conserved = apply_ee_ops_conserved(statute, [op])
    assert conserved.filter_result.accepted_items == ()
    assert conserved.filter_result.rejected_items[0].reason_code == _EE_REPLAY_FLAT_PATH_TARGET_AMBIGUOUS_RULE
    assert _ee_section_heading(conserved.statute, 0, 0) == "First heading"


def test_ee_chapter_qualified_heading_renames_only_the_stated_chapter() -> None:
    statute = _ee_statute(
        IRNode(
            kind=IRNodeKind.CHAPTER,
            label="1",
            text="Chapter one",
            children=(_ee_headed_section("1", "First heading", "first body"),),
        ),
        IRNode(
            kind=IRNodeKind.CHAPTER,
            label="2",
            text="Chapter two",
            children=(_ee_headed_section("1", "Other heading", "other body"),),
        ),
    )
    op = _ee_heading_op((("chapter", "2"), ("section", "1")), op_id="ee-heading-ch2")
    adjudications: list[CompileAdjudication] = []

    updated = apply_ee_ops(statute, [op], adjudications_out=adjudications)

    assert _ee_section_heading(updated, 0, 0) == "First heading"
    assert _ee_section_heading(updated, 1, 0) == "Renamed"
    assert updated.body.children[1].text == "Chapter two"
    assert updated.body.children[1].children[0].children[0].text == "other body"
    assert _EE_REPLAY_FLAT_PATH_TARGET_AMBIGUOUS_RULE not in {adj.kind for adj in adjudications}


def test_ee_flat_heading_ambiguous_label_does_not_rename_the_first() -> None:
    statute = _ee_statute(
        IRNode(
            kind=IRNodeKind.CHAPTER,
            label="1",
            children=(_ee_headed_section("1", "First heading", "first body"),),
        ),
        IRNode(
            kind=IRNodeKind.CHAPTER,
            label="2",
            children=(_ee_headed_section("1", "Other heading", "other body"),),
        ),
    )
    op = _ee_heading_op((("section", "1"),), op_id="ee-heading-flat")
    adjudications: list[CompileAdjudication] = []

    updated = apply_ee_ops(statute, [op], adjudications_out=adjudications)

    assert _ee_section_heading(updated, 0, 0) == "First heading"
    assert _ee_section_heading(updated, 1, 0) == "Other heading"
    assert [adj.kind for adj in adjudications if adj.op_id == op.op_id] == [
        _EE_REPLAY_FLAT_PATH_TARGET_AMBIGUOUS_RULE
    ]


def test_ee_flat_heading_unique_section_still_renames() -> None:
    statute = _ee_statute(
        IRNode(
            kind=IRNodeKind.CHAPTER,
            label="1",
            children=(_ee_headed_section("1", "First heading", "first body"),),
        )
    )
    adjudications: list[CompileAdjudication] = []

    updated = apply_ee_ops(
        statute,
        [_ee_heading_op((("section", "1"),), op_id="ee-heading-unique")],
        adjudications_out=adjudications,
    )

    assert _ee_section_heading(updated, 0, 0) == "Renamed"
    assert updated.body.children[0].children[0].children[0].text == "first body"
    assert _EE_REPLAY_FLAT_PATH_TARGET_AMBIGUOUS_RULE not in {adj.kind for adj in adjudications}


def test_ee_empty_heading_label_records_invalid_target_without_raising() -> None:
    statute = _ee_statute(
        IRNode(
            kind=IRNodeKind.CHAPTER,
            label="1",
            children=(_ee_headed_section("1", "First heading", "first body"),),
        )
    )
    op = _ee_heading_op((("section", ""),), op_id="ee-heading-empty")
    adjudications: list[CompileAdjudication] = []

    updated = apply_ee_ops(statute, [op], adjudications_out=adjudications)

    assert updated.body == statute.body
    assert [adj.kind for adj in adjudications if adj.op_id == op.op_id] == ["ee_replay_target_not_found"]
    conserved = apply_ee_ops_conserved(statute, [op])
    assert conserved.filter_result.accepted_items == ()
    assert conserved.filter_result.rejected_items[0].reason_code == "ee_replay_target_not_found"


def test_ee_flat_path_unique_section_still_resolves() -> None:
    statute = _ee_statute(_ee_nested_section("1", "alpha"))
    adjudications: list[CompileAdjudication] = []

    updated = apply_ee_ops(statute, [_ee_section_text_op()], adjudications_out=adjudications)

    assert _ee_subsection_text(updated, 0) == "REPLACED"
    assert _EE_REPLAY_FLAT_PATH_TARGET_AMBIGUOUS_RULE not in {adj.kind for adj in adjudications}


def _uk_source() -> OperationSource:
    return OperationSource(statute_id="ukpga/2026/99", title="Amending Act")


def _uk_replace_subsection(label: str, *, ordinal: int | None = None) -> LegalOperation:
    ordinals = ((1, ordinal),) if ordinal is not None else ()
    return LegalOperation(
        op_id=f"uk-subsection-{label}-{ordinal or 'unique'}",
        sequence=1,
        action=StructuralAction.REPLACE,
        target=LegalAddress(
            path=(("section", "1"), ("subsection", label)),
            ordinals=ordinals,
        ),
        payload=IRNode(
            kind=IRNodeKind.SUBSECTION,
            label=label,
            text="Replaced text.",
        ),
        source=_uk_source(),
    )


def _uk_direct_siblings() -> IRStatute:
    return IRStatute(
        statute_id="ukpga/2000/1",
        title="Test Act",
        body=IRNode(
            kind=IRNodeKind.BODY,
            children=(
                IRNode(
                    kind=IRNodeKind.SECTION,
                    label="1",
                    text="",
                    children=(
                        IRNode(
                            kind=IRNodeKind.SUBSECTION,
                            label="2",
                            text="first sibling",
                            attrs={"eId": "section-1-2"},
                        ),
                        IRNode(
                            kind=IRNodeKind.SUBSECTION,
                            label="2",
                            text="second sibling",
                        ),
                    ),
                ),
            ),
        ),
        supplements=(),
    )


def _uk_unique_sibling() -> IRStatute:
    return IRStatute(
        statute_id="ukpga/2000/1",
        title="Test Act",
        body=IRNode(
            kind=IRNodeKind.BODY,
            children=(
                IRNode(
                    kind=IRNodeKind.SECTION,
                    label="1",
                    text="",
                    children=(
                        IRNode(
                            kind=IRNodeKind.SUBSECTION,
                            label="2",
                            text="only sibling",
                            attrs={"eId": "section-1-2"},
                        ),
                    ),
                ),
            ),
        ),
        supplements=(),
    )


def _uk_ambiguous_recursive() -> IRStatute:
    return IRStatute(
        statute_id="ukpga/2000/1",
        title="Test Act",
        body=IRNode(
            kind=IRNodeKind.BODY,
            children=(
                IRNode(
                    kind=IRNodeKind.SECTION,
                    label="1",
                    text="",
                    children=(
                        IRNode(
                            kind=IRNodeKind.PART,
                            label="A",
                            text="",
                            children=(
                                IRNode(
                                    kind=IRNodeKind.SUBSECTION,
                                    label="2A",
                                    text="First part subsection.",
                                ),
                            ),
                        ),
                        IRNode(
                            kind=IRNodeKind.PART,
                            label="B",
                            text="",
                            children=(
                                IRNode(
                                    kind=IRNodeKind.SUBSECTION,
                                    label="2A",
                                    text="Second part subsection.",
                                ),
                            ),
                        ),
                    ),
                ),
            ),
        ),
        supplements=(),
    )


def test_uk_direct_siblings_without_ordinal_reject() -> None:
    statute = _uk_direct_siblings()
    adjudications: list[CompileAdjudication] = []
    op = _uk_replace_subsection("2")
    executor = UKReplayExecutor(statute, adjudications_out=adjudications)
    looked_up = executor._find_node_by_target(
        op.target,
        allow_recursive_match=True,
        target_resolution_op=op,
    )
    assert looked_up.node is None
    fast_executor = UKReplayExecutor(statute)
    fast_lookup = fast_executor._find_node_by_target(op.target)
    assert fast_lookup.node is None

    replayed = replay_uk_ops(statute, [op], adjudications_out=adjudications)
    section = replayed.body.children[0]
    assert len(section.children) == 2
    assert section.children[0].text == "first sibling"
    assert section.children[1].text == "second sibling"
    rule_ids = [adj.kind for adj in adjudications]
    assert UK_REPLAY_TARGET_AMBIGUOUS_DIRECT_SIBLING_RULE_ID in rule_ids
    assert UK_REPLAY_TARGET_AMBIGUOUS_RECURSIVE_DESCENT_RULE_ID not in rule_ids
    sibling_finding = next(
        adj for adj in adjudications if adj.kind == UK_REPLAY_TARGET_AMBIGUOUS_DIRECT_SIBLING_RULE_ID
    )
    assert sibling_finding.detail["blocking"] is True
    assert sibling_finding.detail["candidate_count"] == 2


def test_uk_unique_direct_sibling_still_resolves() -> None:
    statute = _uk_unique_sibling()
    adjudications: list[CompileAdjudication] = []
    op = _uk_replace_subsection("2")

    replayed = replay_uk_ops(statute, [op], adjudications_out=adjudications)

    subsection = replayed.body.children[0].children[0]
    assert subsection.text == "Replaced text."
    rule_ids = {adj.kind for adj in adjudications}
    assert UK_REPLAY_TARGET_AMBIGUOUS_DIRECT_SIBLING_RULE_ID not in rule_ids
    assert UK_REPLAY_TARGET_AMBIGUOUS_RECURSIVE_DESCENT_RULE_ID not in rule_ids


def test_uk_direct_sibling_ordinal_selects_requested_occurrence() -> None:
    statute = _uk_direct_siblings()
    adjudications: list[CompileAdjudication] = []
    op = _uk_replace_subsection("2", ordinal=2)

    replayed = replay_uk_ops(statute, [op], adjudications_out=adjudications)
    section = replayed.body.children[0]

    assert section.children[0].text == "first sibling"
    assert section.children[1].text == "Replaced text."
    assert UK_REPLAY_TARGET_AMBIGUOUS_DIRECT_SIBLING_RULE_ID not in {adj.kind for adj in adjudications}


def test_uk_recursive_ambiguous_descent_still_refuses() -> None:
    statute = _uk_ambiguous_recursive()
    adjudications: list[CompileAdjudication] = []
    op = LegalOperation(
        op_id="uk-recursive-ambiguous",
        sequence=1,
        action=StructuralAction.REPLACE,
        target=LegalAddress(path=(("section", "1"), ("subsection", "2A"))),
        payload=IRNode(
            kind=IRNodeKind.SUBSECTION,
            label="2A",
            text="Replaced text.",
        ),
        source=_uk_source(),
    )

    replayed = replay_uk_ops(statute, [op], adjudications_out=adjudications)
    section = replayed.body.children[0]
    for part in section.children:
        for child in part.children:
            assert child.text != "Replaced text."

    rule_ids = [adj.kind for adj in adjudications]
    assert UK_REPLAY_TARGET_AMBIGUOUS_RECURSIVE_DESCENT_RULE_ID in rule_ids
    assert UK_REPLAY_TARGET_AMBIGUOUS_DIRECT_SIBLING_RULE_ID not in rule_ids
