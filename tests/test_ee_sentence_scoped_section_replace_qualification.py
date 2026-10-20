"""Qualification census for EE sentence-scoped empty section replacement.

The real witness carries a typed sentence selector on an empty section-level
``REPLACE`` payload.  This packet drives that selector through the existing
EE apply/receipt and observation seams and records the current sentence-span
binding gap; it does not change replay or grant sentence-replacement
authority.
"""

from dataclasses import replace
import os
from pathlib import Path

import pytest

from lawvm.corpus_store import resolve_farchive_path
from lawvm.core.ir import IRNode, IRStatute, LegalAddress, LegalOperation, OperationSource
from lawvm.core.operation_account_checker import (
    OperationAccountCheckCode,
    OperationAccountCheckStatus,
)
from lawvm.core.operation_observation import capture_operation_observation
from lawvm.core.semantic_types import IRNodeKind, StructuralAction
from lawvm.core.write_receipt import WriteReceipt
from lawvm.estonia.ee_instruction_waist import (
    EESentenceTargetMeta,
    make_sentence_target_meta,
    read_sentence_target_meta,
)
from lawvm.estonia.fetch import fetch_rt_xml, open_rt_archive
from lawvm.estonia.grafter import apply_ee_ops
from lawvm.estonia.grafter_parse import parse_ee_statute
from lawvm.estonia.replay import replay_ee_to_pit
from lawvm.estonia.text_morphology import split_ee_sentences


_EE_ARCHIVE = resolve_farchive_path("ee_riigiteataja.farchive", explicit_env="LAWVM_EE_FARCHIVE_DB")[0]

def _archive_path() -> Path | None:
    candidates: list[Path] = []
    root = os.environ.get("LAWVM_CANONICAL_DATA_ROOT")
    if root:
        candidates.append(Path(root) / "data" / "ee_riigiteataja.farchive")
    candidates.append(_EE_ARCHIVE)
    return next((candidate for candidate in candidates if candidate.exists()), None)


def _synthetic_statute() -> IRStatute:
    return IRStatute(
        statute_id="ee/sentence-scoped-section-replace-qualification",
        title="Synthetic sentence-scoped section replacement witness",
        body=IRNode(
            kind=IRNodeKind.BODY,
            children=(
                IRNode(
                    kind=IRNodeKind.CHAPTER,
                    label="4",
                    text="Synthetic chapter",
                    children=(
                        IRNode(
                            kind=IRNodeKind.SECTION,
                            label="12",
                            text="Synthetic section heading",
                            children=(
                                IRNode(
                                    kind=IRNodeKind.SUBSECTION,
                                    label="1",
                                    text="First sentence. Second sentence.",
                                ),
                            ),
                        ),
                    ),
                ),
            ),
        ),
    )


def _sentence_meta(index: int) -> EESentenceTargetMeta:
    return make_sentence_target_meta(sentence_indexes=(index,))


def _sentence_replace(meta: EESentenceTargetMeta) -> LegalOperation:
    return LegalOperation(
        op_id="ee-sentence-scoped-section-replace-qualification-1",
        sequence=1,
        action=StructuralAction.REPLACE,
        target=LegalAddress(path=(("section", "12"),)),
        payload=IRNode(
            kind=IRNodeKind.CONTENT,
            text="",
            attrs={"sentence_target_meta": meta},
        ),
        source=OperationSource(
            statute_id="ee/sentence-scoped-section-replace-qualification",
            effective="2021-01-01",
        ),
    )


def _with_sentence_index(op: LegalOperation, index: int) -> LegalOperation:
    if op.payload is None:
        raise AssertionError("sentence replacement witness requires a payload")
    meta = read_sentence_target_meta(op.payload)
    if meta is None:
        raise AssertionError("sentence replacement witness requires typed metadata")
    attrs = dict(op.payload.attrs)
    attrs["sentence_target_meta"] = _sentence_meta(index)
    return replace(op, payload=replace(op.payload, attrs=attrs))


def _target_subsection(statute: IRStatute) -> IRNode:
    chapter = next(
        node
        for node in statute.body.children
        if node.kind is IRNodeKind.CHAPTER and node.label == "4"
    )
    section = next(
        node
        for node in chapter.children
        if node.kind is IRNodeKind.SECTION and node.label == "12"
    )
    return next(
        node
        for node in section.children
        if node.kind is IRNodeKind.SUBSECTION and node.label == "1"
    )


def test_sentence_selector_swap_is_visible_at_apply_seam() -> None:
    """Swapping only the typed index deletes the other sentence."""
    base = _synthetic_statute()
    original = _sentence_replace(_sentence_meta(1))
    altered = _with_sentence_index(original, 0)

    assert altered.op_id == original.op_id
    assert altered.sequence == original.sequence
    assert altered.action is original.action
    assert altered.target == original.target
    assert altered.source == original.source
    assert altered.payload is not None
    assert original.payload is not None
    assert altered.payload.text == original.payload.text == ""
    assert read_sentence_target_meta(original.payload) == _sentence_meta(1)
    assert read_sentence_target_meta(altered.payload) == _sentence_meta(0)

    original_text = _target_subsection(apply_ee_ops(base, [original])).text
    altered_text = _target_subsection(apply_ee_ops(base, [altered])).text
    assert original_text == "First sentence."
    assert altered_text == "Second sentence."


@pytest.mark.slow
@pytest.mark.skipif(_archive_path() is None, reason="EE archive unavailable")
def test_real_sentence_scoped_section_replace_records_selector_and_receipt_gap() -> None:
    """Bank the archive witness and the sentence-index swap falsifier."""
    archive_path = _archive_path()
    assert archive_path is not None
    archive = open_rt_archive(archive_path, readonly=True)
    try:
        result = replay_ee_to_pit(
            "108022017004",
            "2021-01-01",
            archive,
            oracle_id="129122020047",
        )
        assert result.error is None
        assert result.n_ops == 1
        assert all(
            ("section", "12") not in divergence.address.path
            for divergence in result.divergences
        )

        assert len(result.compiled_ops) == 1
        operation = result.compiled_ops[0]
        assert operation.sequence == 1
        assert operation.op_id == "ee-replace-section-sentence-12-1-ee/129122020040-1"
        assert operation.action is StructuralAction.REPLACE
        assert operation.target.path == (("section", "12"),)
        assert operation.payload is not None
        assert operation.payload.kind is IRNodeKind.CONTENT
        assert operation.payload.text == ""
        assert read_sentence_target_meta(operation.payload) == _sentence_meta(1)

        base = parse_ee_statute(
            fetch_rt_xml("108022017004", archive),
            "ee/108022017004",
        )
        base_text = _target_subsection(base).text
        sentences = split_ee_sentences(base_text)
        assert len(sentences) == 2
        assert sentences[0]
        assert sentences[1]

        altered = _with_sentence_index(operation, 0)
        assert altered.op_id == operation.op_id
        assert altered.sequence == operation.sequence
        assert altered.action is operation.action
        assert altered.target == operation.target
        assert altered.source == operation.source
        assert altered.payload is not None
        assert operation.payload is not None
        assert altered.payload.text == operation.payload.text == ""
        assert read_sentence_target_meta(altered.payload) == _sentence_meta(0)

        normal_receipts: list[WriteReceipt] = []
        normal = apply_ee_ops(base, [operation], write_receipts_out=normal_receipts)
        altered_receipts: list[WriteReceipt] = []
        altered_state = apply_ee_ops(base, [altered], write_receipts_out=altered_receipts)
        assert _target_subsection(normal).text == sentences[0]
        assert _target_subsection(altered_state).text == sentences[1]

        assert len(normal_receipts) == 1
        assert len(altered_receipts) == 1
        normal_receipt = normal_receipts[0]
        altered_receipt = altered_receipts[0]
        assert normal_receipt.op_id == altered_receipt.op_id == operation.op_id
        assert normal_receipt.helper == altered_receipt.helper == "apply_ee_ops::replace::section"
        assert normal_receipt.action == altered_receipt.action == "replace"
        assert normal_receipt.bound_target_path == altered_receipt.bound_target_path == (("section", "12"),)
        assert normal_receipt.landed_primary_path == altered_receipt.landed_primary_path == (("section", "12"),)
        assert normal_receipt.replaced_paths == altered_receipt.replaced_paths == (
            (("chapter", "4"), ("section", "12"), ("subsection", "1")),
        )
        assert normal_receipt.created_paths == altered_receipt.created_paths == ()
        assert normal_receipt.removed_paths == altered_receipt.removed_paths == ()
        assert normal_receipt.pre_hashes == altered_receipt.pre_hashes
        assert normal_receipt.pre_hashes == {
            "section:12": "6612f6cf8596bfdd4f6b1a9b510ec21c3825961226b34cc95847c724fb7eec73",
        }
        assert normal_receipt.post_hashes != altered_receipt.post_hashes
        assert normal_receipt.post_hashes == {
            "section:12": "ee920729320c2bbdd506d27d6815e88539e3abe3c6d46af572486f970c21473b",
        }
        assert altered_receipt.post_hashes == {
            "section:12": "580de10ccb9fb1f118bd94d578e70665abf0aeaa5f9107fe0cc5e9f67d3e03b8",
        }
        assert normal_receipt.source_anchor is None
        assert altered_receipt.source_anchor is None

        captures = (
            capture_operation_observation(
                operation,
                base,
                normal,
                receipt=normal_receipt,
            ),
            capture_operation_observation(
                altered,
                base,
                altered_state,
                receipt=altered_receipt,
            ),
            capture_operation_observation(
                operation,
                base,
                altered_state,
                receipt=altered_receipt,
            ),
        )
        expected_checker_codes = {
            OperationAccountCheckCode.IDENTITY_UNRESOLVED,
            OperationAccountCheckCode.AUDIT_VIOLATION,
        }
        expected_observed_path = (
            (
                ("lawvm_root", "body"),
                ("chapter", "4"),
                ("section", "12"),
                ("subsection", "1"),
            ),
        )
        for capture in captures:
            assert capture.check.status is OperationAccountCheckStatus.UNCHECKABLE
            assert {residual.code for residual in capture.check.residuals} == expected_checker_codes
            assert capture.snapshot.observed_paths == expected_observed_path
    finally:
        archive.close()
