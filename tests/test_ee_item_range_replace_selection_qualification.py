"""Qualification census for EE payload-bearing item-range replacement selection.

The real witness carries a typed item-selection meta object inside a payload
for a plural item replacement. This packet drives that payload through the
existing EE apply/receipt seams and records the child-selection gap; it does
not change replay or grant item-range replacement authority.
"""

from dataclasses import replace
import os
from pathlib import Path

import pytest

from lawvm.corpus_store import resolve_farchive_path
from lawvm.core.ir import IRNode, IRStatute, LegalAddress, LegalOperation, OperationSource
from lawvm.core.mutation_boundary import diff_ir_paths_identity_pruned
from lawvm.core.operation_account_checker import (
    OperationAccountCheckCode,
    OperationAccountCheckStatus,
)
from lawvm.core.operation_observation import capture_operation_observation
from lawvm.core.semantic_types import IRNodeKind, StructuralAction
from lawvm.core.write_receipt import WriteReceipt
from lawvm.estonia.ee_instruction_waist import (
    EEItemSelectionMeta,
    make_item_selection_meta,
    read_item_selection_meta,
)
from lawvm.estonia.fetch import fetch_rt_xml, open_rt_archive
from lawvm.estonia.grafter import apply_ee_ops
from lawvm.estonia.grafter_parse import parse_ee_statute
from lawvm.estonia.replay import replay_ee_to_pit
from lawvm.replay_adjudication import CompileAdjudication

_ITEM_SELECTION_RULE = "ee_plural_item_replace_range_omits_inserted_labels"


_EE_ARCHIVE = resolve_farchive_path("ee_riigiteataja.farchive", explicit_env="LAWVM_EE_FARCHIVE_DB")[0]


def _archive_path() -> Path | None:
    candidates: list[Path] = []
    root = os.environ.get("LAWVM_CANONICAL_DATA_ROOT")
    if root:
        candidates.append(Path(root) / "data" / "ee_riigiteataja.farchive")
    candidates.append(_EE_ARCHIVE)
    return next((candidate for candidate in candidates if candidate.exists()), None)


def _item(label: str) -> IRNode:
    return IRNode(kind=IRNodeKind.ITEM, label=label, text=f"old item {label};")


def _synthetic_statute() -> IRStatute:
    return IRStatute(
        statute_id="ee/item-range-replace-selection-qualification",
        title="Synthetic item-range replacement witness",
        body=IRNode(
            kind=IRNodeKind.BODY,
            children=(
                IRNode(
                    kind=IRNodeKind.CHAPTER,
                    label="2",
                    text="Synthetic chapter",
                    children=(
                        IRNode(
                            kind=IRNodeKind.SECTION,
                            label="6",
                            text="Synthetic section",
                            children=(
                                IRNode(
                                    kind=IRNodeKind.SUBSECTION,
                                    label="10",
                                    text="Synthetic subsection",
                                    children=tuple(
                                        _item(label)
                                        for label in ("7", "12", "12_1", "13", "13_1", "15", "16_1")
                                    ),
                                ),
                            ),
                        ),
                    ),
                ),
            ),
        ),
    )


def _selection_meta(*, plain_end: str) -> EEItemSelectionMeta:
    return make_item_selection_meta(
        explicit_labels=tuple(str(number) for number in range(7, 16)),
        plain_numeric_ranges=(("7", plain_end),),
        label_ranges=(("7", "15"),),
    )


def _replacement_payload(meta: EEItemSelectionMeta) -> IRNode:
    return IRNode(
        kind=IRNodeKind.CONTENT,
        text="7) new seven;",
        attrs={
            "item_selection_meta": meta,
            "item_selection_rule": _ITEM_SELECTION_RULE,
        },
    )


def _item_replace(meta: EEItemSelectionMeta) -> LegalOperation:
    return LegalOperation(
        op_id="ee-item-range-replace-selection-qualification-7",
        sequence=1,
        action=StructuralAction.REPLACE,
        target=LegalAddress(
            path=(
                ("section", "6"),
                ("subsection", "10"),
                ("item", "7"),
            ),
        ),
        payload=_replacement_payload(meta),
        source=OperationSource(
            statute_id="ee/item-range-replace-selection-qualification",
            effective="2023-09-08",
        ),
    )


def _with_plain_end(op: LegalOperation, plain_end: str) -> LegalOperation:
    if op.payload is None:
        raise AssertionError("item replacement witness requires a payload")
    meta = read_item_selection_meta(op.payload)
    if meta is None:
        raise AssertionError("item replacement witness requires typed selection metadata")
    altered_meta = make_item_selection_meta(
        explicit_labels=meta.explicit_labels,
        plain_numeric_ranges=(("7", plain_end),),
        label_ranges=meta.label_ranges,
    )
    altered_attrs = dict(op.payload.attrs)
    altered_attrs["item_selection_meta"] = altered_meta
    return replace(op, payload=replace(op.payload, attrs=altered_attrs))


def _section_items(statute: IRStatute) -> dict[str, IRNode]:
    chapter = next(
        node
        for node in statute.body.children
        if node.kind is IRNodeKind.CHAPTER and node.label == "2"
    )
    section = next(
        node
        for node in chapter.children
        if node.kind is IRNodeKind.SECTION and node.label == "6"
    )
    subsection = next(
        node
        for node in section.children
        if node.kind is IRNodeKind.SUBSECTION and node.label == "10"
    )
    return {
        child.label: child
        for child in subsection.children
        if child.kind is IRNodeKind.ITEM and child.label is not None
    }


def test_item_range_replace_selection_widening_is_visible_at_apply_seam() -> None:
    """A widened plain range removes an inserted item outside the source span."""
    base = _synthetic_statute()
    original = _item_replace(_selection_meta(plain_end="15"))
    widened = _with_plain_end(original, "17")

    assert widened.op_id == original.op_id
    assert widened.sequence == original.sequence
    assert widened.action is original.action
    assert widened.target == original.target
    assert widened.source == original.source
    assert widened.payload is not None
    assert original.payload is not None
    assert widened.payload.text == original.payload.text
    assert widened.payload.attrs["item_selection_rule"] == _ITEM_SELECTION_RULE
    assert read_item_selection_meta(widened.payload) != read_item_selection_meta(original.payload)

    original_nodes = _section_items(apply_ee_ops(base, [original]))
    widened_nodes = _section_items(apply_ee_ops(base, [widened]))

    assert "12_1" not in original_nodes
    assert "13_1" not in original_nodes
    assert original_nodes["16_1"].text.startswith("old item 16_1")
    assert "16_1" not in widened_nodes


@pytest.mark.slow
@pytest.mark.skipif(_archive_path() is None, reason="EE archive unavailable")
def test_real_item_range_replace_records_narrowing_and_receipt_gap() -> None:
    """Bank the archive witness and the seq2 item-range narrowing falsifier."""
    archive_path = _archive_path()
    assert archive_path is not None
    archive = open_rt_archive(archive_path, readonly=True)
    try:
        result = replay_ee_to_pit(
            "117122022009",
            "2023-09-08",
            archive,
            oracle_id="105092023019",
        )
        assert result.error is None
        assert result.n_ops == 17
        assert result.divergences == []

        item_replacements = tuple(
            op
            for op in result.compiled_ops
            if 2 <= op.sequence <= 10
            and op.action is StructuralAction.REPLACE
            and op.target.path
            and op.target.path[:2]
            == (("section", "6"), ("subsection", "10"))
        )
        assert len(item_replacements) == 9
        assert [op.sequence for op in item_replacements] == list(range(2, 11))
        assert [op.target.path for op in item_replacements] == [
            (
                ("section", "6"),
                ("subsection", "10"),
                ("item", str(label)),
            )
            for label in range(7, 16)
        ]
        assert item_replacements[0].op_id == "ee-replace-item-6-7-2-ee/105092023014-2"
        assert item_replacements[-1].op_id == "ee-replace-item-6-15-10-ee/105092023014-10"
        assert all(op.payload is not None for op in item_replacements)
        assert {
            read_item_selection_meta(op.payload)
            for op in item_replacements
        } == {
            _selection_meta(plain_end="15"),
        }
        assert all(
            op.payload.attrs["item_selection_rule"] == _ITEM_SELECTION_RULE
            for op in item_replacements
            if op.payload is not None
        )

        base = parse_ee_statute(
            fetch_rt_xml("117122022009", archive),
            "ee/117122022009",
        )
        base_nodes = _section_items(base)
        assert base_nodes["12_1"].text
        assert base_nodes["13_1"].text

        seq2 = item_replacements[0]
        narrowed_seq2 = _with_plain_end(seq2, "13")
        assert narrowed_seq2.op_id == seq2.op_id
        assert narrowed_seq2.sequence == seq2.sequence
        assert narrowed_seq2.action is seq2.action
        assert narrowed_seq2.target == seq2.target
        assert narrowed_seq2.source == seq2.source
        assert narrowed_seq2.payload is not None
        assert seq2.payload is not None
        assert narrowed_seq2.payload.text == seq2.payload.text
        assert narrowed_seq2.payload.attrs["item_selection_rule"] == _ITEM_SELECTION_RULE
        assert read_item_selection_meta(narrowed_seq2.payload) == _selection_meta(
            plain_end="13"
        )

        normal_adjudications: list[CompileAdjudication] = []
        normal_receipts: list[WriteReceipt] = []
        normal = apply_ee_ops(
            base,
            [seq2],
            adjudications_out=normal_adjudications,
            write_receipts_out=normal_receipts,
        )
        normal_nodes = _section_items(normal)
        assert "12_1" not in normal_nodes
        assert "13_1" not in normal_nodes

        narrowed_adjudications: list[CompileAdjudication] = []
        narrowed_receipts: list[WriteReceipt] = []
        narrowed = apply_ee_ops(
            base,
            [narrowed_seq2],
            adjudications_out=narrowed_adjudications,
            write_receipts_out=narrowed_receipts,
        )
        narrowed_nodes = _section_items(narrowed)
        assert "12_1" not in narrowed_nodes
        assert narrowed_nodes["13_1"].text
        assert diff_ir_paths_identity_pruned(normal.body, narrowed.body) == (
            (
                ("chapter", "2"),
                ("section", "6"),
                ("subsection", "10"),
            ),
        )

        assert [row.kind for row in normal_adjudications] == [
            _ITEM_SELECTION_RULE,
        ]
        assert [row.kind for row in narrowed_adjudications] == [
            _ITEM_SELECTION_RULE,
        ]
        assert normal_adjudications[0].detail["omitted_inserted_item_labels"] == "12_1,13_1"
        assert narrowed_adjudications[0].detail["omitted_inserted_item_labels"] == "12_1"

        assert len(normal_receipts) == 1
        assert len(narrowed_receipts) == 1
        normal_receipt = normal_receipts[0]
        narrowed_receipt = narrowed_receipts[0]
        assert normal_receipt == narrowed_receipt
        assert normal_receipt.replaced_paths == (
            (
                ("chapter", "2"),
                ("section", "6"),
                ("subsection", "10"),
            ),
        )
        assert normal_receipt.removed_paths == ()
        assert normal_receipt.pre_hashes == normal_receipt.post_hashes
        assert normal_receipt.pre_hashes == {"section:6/subsection:10/item:7": ""}
        assert normal_receipt.divergence_explained()

        captures = (
            capture_operation_observation(
                seq2,
                base,
                normal,
                receipt=normal_receipt,
            ),
            capture_operation_observation(
                narrowed_seq2,
                base,
                narrowed,
                receipt=narrowed_receipt,
            ),
            capture_operation_observation(
                seq2,
                base,
                narrowed,
                receipt=narrowed_receipt,
            ),
        )
        expected_checker_codes = {
            OperationAccountCheckCode.IDENTITY_UNRESOLVED,
            OperationAccountCheckCode.FOOTPRINT_RECONSTRUCTION_MISMATCH,
            OperationAccountCheckCode.AUDIT_VIOLATION,
        }
        for capture in captures:
            assert capture.check.status is OperationAccountCheckStatus.UNCHECKABLE
            assert {residual.code for residual in capture.check.residuals} == expected_checker_codes
        assert {capture.snapshot.observed_paths for capture in captures} == {
            (
                (
                    ("lawvm_root", "body"),
                    ("chapter", "2"),
                    ("section", "6"),
                    ("subsection", "10"),
                ),
            ),
        }
    finally:
        archive.close()
