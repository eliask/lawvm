"""Qualification census for EE payload-less section-range repeal selection.

The real witness carries one typed section-selection note across a fan-out of
payload-less ``REPEAL`` operations.  This packet drives that note through the
existing parser/apply/receipt seams and records the current selection-binding
gap; it does not change replay or grant range-repeal authority.
"""

from dataclasses import replace
import os
from pathlib import Path

import pytest

from lawvm.corpus_store import resolve_farchive_path
from lawvm.core.ir import IRNode, IRStatute, LegalAddress, LegalOperation, OperationSource
from lawvm.core.semantic_types import IRNodeKind, StructuralAction
from lawvm.estonia.ee_instruction_waist import (
    EE_SELECTION_META_NOTE_PREFIX,
    EESectionSelectionMeta,
    encode_ee_selection_meta_note,
    make_section_selection_meta,
    read_op_section_selection_meta,
)
from lawvm.estonia.fetch import fetch_rt_xml, open_rt_archive
from lawvm.estonia.grafter import apply_ee_ops
from lawvm.estonia.grafter_parse import parse_ee_statute
from lawvm.estonia.repeal_state_pilot import _make_occurrence
from lawvm.estonia.replay import replay_ee_to_pit
from lawvm.core.write_receipt import WriteReceipt


_EE_ARCHIVE = resolve_farchive_path("ee_riigiteataja.farchive", explicit_env="LAWVM_EE_FARCHIVE_DB")[0]

def _archive_path() -> Path | None:
    candidates: list[Path] = []
    root = os.environ.get("LAWVM_CANONICAL_DATA_ROOT")
    if root:
        candidates.append(Path(root) / "data" / "ee_riigiteataja.farchive")
    candidates.append(_EE_ARCHIVE)
    return next((candidate for candidate in candidates if candidate.exists()), None)


def _section(label: str) -> IRNode:
    return IRNode(kind=IRNodeKind.SECTION, label=label, text=f"section {label}")


def _synthetic_statute() -> IRStatute:
    labels = tuple(str(number) for number in range(1, 26)) + ("8_1", "26", "26_1")
    return IRStatute(
        statute_id="ee/section-range-selection-qualification",
        title="Synthetic section-range selection witness",
        body=IRNode(
            kind=IRNodeKind.BODY,
            children=(
                IRNode(
                    kind=IRNodeKind.CHAPTER,
                    label="1",
                    text="Synthetic chapter",
                    children=tuple(_section(label) for label in labels),
                ),
            ),
        ),
    )


def _selection_meta(*, end: str | None) -> EESectionSelectionMeta:
    return make_section_selection_meta(
        explicit_labels=tuple(str(number) for number in range(1, 26)) + ("26_1",),
        plain_numeric_ranges=() if end is None else (("1", end),),
    )


def _section_repeal(meta: EESectionSelectionMeta) -> LegalOperation:
    return LegalOperation(
        op_id="ee-section-range-selection-qualification-1",
        sequence=1,
        action=StructuralAction.REPEAL,
        target=LegalAddress(path=(("section", "1"),)),
        source=OperationSource(
            statute_id="ee/section-range-selection-qualification",
            effective="2012-01-01",
        ),
        provenance_tags=(encode_ee_selection_meta_note(meta),),
    )


def _with_selection(op: LegalOperation, meta: EESectionSelectionMeta) -> LegalOperation:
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


def _section_nodes(statute: IRStatute) -> dict[str, IRNode]:
    nodes: dict[str, IRNode] = {}

    def visit(node: IRNode) -> None:
        if node.kind is IRNodeKind.SECTION and node.label is not None:
            nodes[node.label] = node
        for child in node.children:
            visit(child)

    visit(statute.body)
    return nodes


def test_section_range_selection_widening_and_removal_are_visible_at_apply_seam() -> None:
    """The incumbent live scan widens or narrows a payload-less repeal silently."""
    base = _synthetic_statute()
    original = _section_repeal(_selection_meta(end="25"))
    widened = _with_selection(original, _selection_meta(end="26"))
    removed = _with_selection(original, _selection_meta(end=None))

    for altered in (widened, removed):
        assert altered.op_id == original.op_id
        assert altered.sequence == original.sequence
        assert altered.action is original.action
        assert altered.target == original.target
        assert altered.source == original.source
        assert altered.payload is None

    original_nodes = _section_nodes(apply_ee_ops(base, [original]))
    widened_nodes = _section_nodes(apply_ee_ops(base, [widened]))
    removed_nodes = _section_nodes(apply_ee_ops(base, [removed]))

    assert original_nodes["8_1"].attrs["kehtetu"] is True
    assert original_nodes["26"].attrs == {}
    assert original_nodes["26_1"].attrs["kehtetu"] is True
    assert widened_nodes["26"].attrs["kehtetu"] is True
    assert removed_nodes["8_1"].attrs == {}
    assert removed_nodes["26"].attrs == {}


def test_selection_note_is_absent_from_current_repeal_occurrence_root() -> None:
    original = _section_repeal(_selection_meta(end="25"))
    widened = _with_selection(original, _selection_meta(end="26"))

    assert read_op_section_selection_meta(original) != read_op_section_selection_meta(widened)
    assert _make_occurrence(original, None).occurrence_id == _make_occurrence(widened, None).occurrence_id


@pytest.mark.slow
@pytest.mark.skipif(_archive_path() is None, reason="EE archive unavailable")
def test_real_section_range_repeal_records_boundary_and_selection_gap() -> None:
    """Bank the archive witness and the final-boundary widening falsifier."""
    archive_path = _archive_path()
    assert archive_path is not None
    archive = open_rt_archive(archive_path, readonly=True)
    try:
        result = replay_ee_to_pit(
            "103022011005",
            "2012-01-01",
            archive,
            oracle_id="103022011007",
        )
        assert result.error is None
        assert result.n_ops == 31
        assert result.divergences == []

        section_repeals = tuple(
            op
            for op in result.compiled_ops
            if op.action is StructuralAction.REPEAL
            and op.target.path
            and len(op.target.path) == 1
            and op.target.path[0][0] == "section"
        )
        assert len(section_repeals) == 26
        assert [op.sequence for op in section_repeals] == list(range(6, 32))
        assert section_repeals[0].op_id == "ee-repeal-sect-1-6-ee/13361493-6"
        assert section_repeals[-1].op_id == "ee-repeal-sect-26_1-31-ee/13361493-31"
        assert all(op.payload is None for op in section_repeals)
        metas = {read_op_section_selection_meta(op) for op in section_repeals}
        assert metas == {_selection_meta(end="25")}

        base_xml = fetch_rt_xml("103022011005", archive)
        base = parse_ee_statute(base_xml, "ee/103022011005")
        base_nodes = _section_nodes(base)
        assert base_nodes["8_1"].text
        assert base_nodes["26"].text

        normal_receipts: list[WriteReceipt] = []
        normal = apply_ee_ops(base, list(result.compiled_ops), write_receipts_out=normal_receipts)
        normal_nodes = _section_nodes(normal)
        assert normal_nodes["8_1"].attrs["kehtetu"] is True
        assert normal_nodes["26"].attrs == {}
        assert normal_nodes["26_1"].attrs["kehtetu"] is True

        boundary = section_repeals[-1]
        widened_boundary = _with_selection(boundary, _selection_meta(end="26"))
        widened_ops = tuple(
            widened_boundary if op.op_id == boundary.op_id else op
            for op in result.compiled_ops
        )
        widened_receipts: list[WriteReceipt] = []
        widened = apply_ee_ops(base, list(widened_ops), write_receipts_out=widened_receipts)
        widened_nodes = _section_nodes(widened)
        assert widened_nodes["26"].attrs["kehtetu"] is True
        assert widened_nodes["8_1"].attrs["kehtetu"] is True

        assert boundary.op_id == widened_boundary.op_id
        assert boundary.sequence == widened_boundary.sequence
        assert boundary.action is widened_boundary.action
        assert boundary.target == widened_boundary.target
        assert boundary.source == widened_boundary.source
        assert boundary.payload is widened_boundary.payload is None
        assert _make_occurrence(boundary, None).occurrence_id == _make_occurrence(
            widened_boundary, None
        ).occurrence_id
        assert normal_receipts
        assert widened_receipts
        normal_boundary_receipt = next(row for row in normal_receipts if row.op_id == boundary.op_id)
        boundary_receipt = next(row for row in widened_receipts if row.op_id == boundary.op_id)
        assert boundary_receipt.removed_paths == ((('section', '26_1'),),)
        assert boundary_receipt.pre_hashes == normal_boundary_receipt.pre_hashes
        assert boundary_receipt.post_hashes == normal_boundary_receipt.post_hashes
    finally:
        archive.close()
