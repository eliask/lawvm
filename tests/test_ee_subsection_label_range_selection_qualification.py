"""Qualification census for EE payload-less subsection label-range selection.

The real witness carries a typed subsection-selection note across a
payload-less repeal fan-out. This packet drives the note through the existing
EE apply/receipt seams and records the superscript endpoint gap; it does not
change replay or grant subsection-repeal authority.
"""

from dataclasses import replace
import os
from pathlib import Path

import pytest

from lawvm.corpus_store import resolve_farchive_path
from lawvm.core.ir import IRNode, IRStatute, LegalAddress, LegalOperation, OperationSource
from lawvm.core.semantic_types import IRNodeKind, StructuralAction
from lawvm.core.write_receipt import WriteReceipt
from lawvm.estonia.ee_instruction_waist import (
    EE_SELECTION_META_NOTE_PREFIX,
    EESubsectionSelectionMeta,
    encode_ee_selection_meta_note,
    make_subsection_selection_meta,
    read_op_subsection_selection_meta,
)
from lawvm.estonia.fetch import fetch_rt_xml, open_rt_archive
from lawvm.estonia.grafter import apply_ee_ops
from lawvm.estonia.grafter_parse import parse_ee_statute
from lawvm.estonia.repeal_state_pilot import _make_occurrence
from lawvm.estonia.replay import replay_ee_to_pit
from lawvm.core.mutation_boundary import diff_ir_paths_identity_pruned
from lawvm.replay_adjudication import CompileAdjudication


_EE_ARCHIVE = resolve_farchive_path("ee_riigiteataja.farchive", explicit_env="LAWVM_EE_FARCHIVE_DB")[0]

def _archive_path() -> Path | None:
    candidates: list[Path] = []
    root = os.environ.get("LAWVM_CANONICAL_DATA_ROOT")
    if root:
        candidates.append(Path(root) / "data" / "ee_riigiteataja.farchive")
    candidates.append(_EE_ARCHIVE)
    return next((candidate for candidate in candidates if candidate.exists()), None)


def _subsection(label: str) -> IRNode:
    return IRNode(kind=IRNodeKind.SUBSECTION, label=label, text=f"subsection {label}")


def _synthetic_statute() -> IRStatute:
    section = IRNode(
        kind=IRNodeKind.SECTION,
        label="156",
        text="Synthetic section 156",
        children=tuple(_subsection(label) for label in ("2", "3", "4", "5", "5_1", "5_2")),
    )
    return IRStatute(
        statute_id="ee/subsection-label-range-selection-qualification",
        title="Synthetic subsection label-range witness",
        body=IRNode(
            kind=IRNodeKind.BODY,
            children=(
                IRNode(
                    kind=IRNodeKind.CHAPTER,
                    label="7",
                    text="Synthetic chapter",
                    children=(
                        IRNode(
                            kind=IRNodeKind.DIVISION,
                            label="1",
                            text="Synthetic division",
                            children=(
                                IRNode(
                                    kind=IRNodeKind.SUBDIVISION,
                                    label="3",
                                    text="Synthetic subdivision",
                                    children=(section,),
                                ),
                            ),
                        ),
                    ),
                ),
            ),
        ),
    )


def _selection_meta(*, label_end: str) -> EESubsectionSelectionMeta:
    return make_subsection_selection_meta(
        explicit_labels=("2", "3", "4", "5"),
        plain_numeric_ranges=(("2", "5"),),
        label_ranges=(("2", label_end),),
    )


def _subsection_repeal(meta: EESubsectionSelectionMeta) -> LegalOperation:
    return LegalOperation(
        op_id="ee-subsection-label-range-selection-qualification-5",
        sequence=5,
        action=StructuralAction.REPEAL,
        target=LegalAddress(
            path=(("section", "156"), ("subsection", "5")),
        ),
        source=OperationSource(
            statute_id="ee/subsection-label-range-selection-qualification",
            effective="2026-01-01",
        ),
        provenance_tags=(encode_ee_selection_meta_note(meta),),
    )


def _with_selection(op: LegalOperation, meta: EESubsectionSelectionMeta) -> LegalOperation:
    note = encode_ee_selection_meta_note(meta)
    return replace(
        op,
        provenance_tags=tuple(
            note
            if isinstance(tag, str) and tag.startswith(EE_SELECTION_META_NOTE_PREFIX)
            else tag
            for tag in op.provenance_tags
        ),
    )


def _section_subsections(statute: IRStatute) -> dict[str, IRNode]:
    section: IRNode | None = None

    def visit(node: IRNode) -> None:
        nonlocal section
        if node.kind is IRNodeKind.SECTION and node.label == "156":
            section = node
            return
        for child in node.children:
            visit(child)

    visit(statute.body)
    if section is None:
        raise AssertionError("section 156 missing from subsection witness")
    return {
        child.label: child
        for child in section.children
        if child.kind is IRNodeKind.SUBSECTION and child.label is not None
    }


def test_subsection_label_range_endpoint_substitution_is_visible_at_apply_seam() -> None:
    """Changing only the label endpoint widens the payload-less repeal."""
    base = _synthetic_statute()
    original = _subsection_repeal(_selection_meta(label_end="5"))
    altered = _with_selection(original, _selection_meta(label_end="5_1"))

    assert altered.op_id == original.op_id
    assert altered.sequence == original.sequence
    assert altered.action is original.action
    assert altered.target == original.target
    assert altered.source == original.source
    assert altered.payload is original.payload is None

    original_nodes = _section_subsections(apply_ee_ops(base, [original]))
    altered_nodes = _section_subsections(apply_ee_ops(base, [altered]))

    assert original_nodes["2"].text == ""
    assert original_nodes["5"].text == ""
    assert original_nodes["5_1"].text == "subsection 5_1"
    assert altered_nodes["5_1"].text == ""
    assert altered_nodes["5_2"].text == "subsection 5_2"


def test_subsection_selection_note_is_absent_from_current_repeal_occurrence_root() -> None:
    original = _subsection_repeal(_selection_meta(label_end="5"))
    altered = _with_selection(original, _selection_meta(label_end="5_1"))

    assert read_op_subsection_selection_meta(original) != read_op_subsection_selection_meta(altered)
    assert _make_occurrence(original, None).occurrence_id == _make_occurrence(altered, None).occurrence_id


@pytest.mark.slow
@pytest.mark.skipif(_archive_path() is None, reason="EE archive unavailable")
def test_real_subsection_label_range_repeal_records_endpoint_and_receipt_gap() -> None:
    """Bank the archive witness and the final subsection endpoint falsifier."""
    archive_path = _archive_path()
    assert archive_path is not None
    archive = open_rt_archive(archive_path, readonly=True)
    try:
        result = replay_ee_to_pit(
            "102102025017",
            "2026-01-01",
            archive,
            oracle_id="102102025018",
        )
        assert result.error is None
        assert result.n_ops == 8
        assert result.divergences == []

        selection_repeals = tuple(
            op
            for op in result.compiled_ops
            if op.sequence in (2, 3, 4, 5)
        )
        assert len(selection_repeals) == 4
        assert [op.target.path for op in selection_repeals] == [
            (("section", "156"), ("subsection", label))
            for label in ("2", "3", "4", "5")
        ]
        assert [op.op_id for op in selection_repeals] == [
            "ee-repeal-section:156/subsection:2-24-ee/102102025001-2",
            "ee-repeal-section:156/subsection:3-25-ee/102102025001-3",
            "ee-repeal-section:156/subsection:4-26-ee/102102025001-4",
            "ee-repeal-section:156/subsection:5-27-ee/102102025001-5",
        ]
        assert all(op.payload is None for op in selection_repeals)
        assert {
            read_op_subsection_selection_meta(op)
            for op in selection_repeals
        } == {_selection_meta(label_end="5")}

        base = parse_ee_statute(
            fetch_rt_xml("102102025017", archive),
            "ee/102102025017",
        )
        base_nodes = _section_subsections(base)
        assert base_nodes["5_1"].text
        assert base_nodes["5_2"].text

        normal_adjudications: list[CompileAdjudication] = []
        normal_receipts: list[WriteReceipt] = []
        normal = apply_ee_ops(
            base,
            list(result.compiled_ops),
            adjudications_out=normal_adjudications,
            write_receipts_out=normal_receipts,
        )
        normal_nodes = _section_subsections(normal)
        assert normal_nodes["5_1"].text
        assert normal_nodes["5_2"].text == ""
        assert {row.kind for row in normal_adjudications} <= {"ee_replay_noop"}

        final_op = selection_repeals[-1]
        altered_final = _with_selection(final_op, _selection_meta(label_end="5_1"))
        altered_ops = tuple(
            altered_final if op.op_id == final_op.op_id else op
            for op in result.compiled_ops
        )
        altered_adjudications: list[CompileAdjudication] = []
        altered_receipts: list[WriteReceipt] = []
        altered = apply_ee_ops(
            base,
            list(altered_ops),
            adjudications_out=altered_adjudications,
            write_receipts_out=altered_receipts,
        )
        altered_nodes = _section_subsections(altered)
        assert altered_nodes["5_1"].text == ""
        assert {row.kind for row in altered_adjudications} <= {"ee_replay_noop"}
        assert diff_ir_paths_identity_pruned(normal.body, altered.body) == (
            (
                ("chapter", "7"),
                ("division", "1"),
                ("subdivision", "3"),
                ("section", "156"),
                ("subsection", "5_1"),
            ),
        )

        assert final_op.op_id == altered_final.op_id
        assert final_op.sequence == altered_final.sequence
        assert final_op.action is altered_final.action
        assert final_op.target == altered_final.target
        assert final_op.source == altered_final.source
        assert final_op.payload is altered_final.payload is None
        assert _make_occurrence(final_op, None).occurrence_id == _make_occurrence(
            altered_final, None
        ).occurrence_id

        assert not [row for row in normal_receipts if row.op_id == final_op.op_id]
        altered_receipt = next(
            row for row in altered_receipts if row.op_id == final_op.op_id
        )
        assert altered_receipt.removed_paths == (
            (("section", "156"), ("subsection", "5")),
        )
        assert altered_receipt.pre_hashes == altered_receipt.post_hashes
        assert altered_receipt.pre_hashes == {"section:156/subsection:5": ""}
    finally:
        archive.close()
