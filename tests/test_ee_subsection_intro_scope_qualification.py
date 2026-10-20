"""Qualification census for EE subsection introductory-text scope.

The real witness carries a typed ``intro_only`` scope on a text patch.  This
packet drives that scope through the existing EE apply/receipt and observation
seams and records the descendant-fallback gap; it does not change replay or
grant introductory-text authority.
"""

import os
from pathlib import Path

import pytest

from lawvm.corpus_store import resolve_farchive_path
from lawvm.core.ir import (
    IRNode,
    IRStatute,
    LegalAddress,
    LegalOperation,
    OperationSource,
    TextPatchSpec,
    TextSelector,
)
from lawvm.core.operation_account_checker import (
    OperationAccountCheckCode,
    OperationAccountCheckStatus,
)
from lawvm.core.operation_observation import (
    OperationObservationCapture,
    capture_operation_observation,
)
from lawvm.core.semantic_types import IRNodeKind, StructuralAction, TextPatchKindEnum
from lawvm.core.tree_ops import resolve
from lawvm.core.write_receipt import WriteReceipt
from lawvm.estonia.ee_instruction_waist import (
    EESubsectionTextScopeMeta,
    make_subsection_text_scope_meta,
    read_payload_rewrite_meta,
    read_subsection_text_scope_meta,
)
from lawvm.estonia.fetch import fetch_rt_xml, open_rt_archive
from lawvm.estonia.grafter import apply_ee_ops
from lawvm.estonia.grafter_parse import parse_ee_statute
from lawvm.estonia.replay import replay_ee_to_pit


_EE_ARCHIVE = resolve_farchive_path("ee_riigiteataja.farchive", explicit_env="LAWVM_EE_FARCHIVE_DB")[0]

def _archive_path() -> Path | None:
    candidates: list[Path] = []
    root = os.environ.get("LAWVM_CANONICAL_DATA_ROOT")
    if root:
        candidates.append(Path(root) / "data" / "ee_riigiteataja.farchive")
    candidates.append(_EE_ARCHIVE)
    return next((candidate for candidate in candidates if candidate.exists()), None)


def _scope() -> EESubsectionTextScopeMeta:
    return make_subsection_text_scope_meta(intro_only=True)


def _payload(old_text: str, new_text: str) -> IRNode:
    return IRNode(
        kind=IRNodeKind.CONTENT,
        text=new_text,
        attrs={
            "old_text": old_text,
            "rewrite_mode": "insert_after",
            "subsection_text_scope_meta": _scope(),
        },
    )


def _synthetic_statute(*, intro: str, first_item: str) -> IRStatute:
    return IRStatute(
        statute_id="ee/subsection-intro-scope-qualification",
        title="Synthetic subsection intro scope witness",
        body=IRNode(
            kind=IRNodeKind.BODY,
            children=(
                IRNode(
                    kind=IRNodeKind.CHAPTER,
                    label="3",
                    children=(
                        IRNode(
                            kind=IRNodeKind.SECTION,
                            label="26_7",
                            children=(
                                IRNode(
                                    kind=IRNodeKind.SUBSECTION,
                                    label="2",
                                    text=intro,
                                    children=(
                                        IRNode(kind=IRNodeKind.ITEM, label="1", text=first_item),
                                        IRNode(kind=IRNodeKind.ITEM, label="2", text="other item;"),
                                    ),
                                ),
                            ),
                        ),
                    ),
                ),
            ),
        ),
    )


def _operation(*, old_text: str, new_text: str, op_id: str) -> LegalOperation:
    return LegalOperation(
        op_id=op_id,
        sequence=26,
        action=StructuralAction.TEXT_PATCH,
        target=LegalAddress(path=(("section", "26_7"), ("subsection", "2"))),
        payload=_payload(old_text, new_text),
        source=OperationSource(statute_id="ee/subsection-intro-scope-qualification", effective="2024-07-01"),
        text_patch=TextPatchSpec(
            kind=TextPatchKindEnum.REPLACE,
            selector=TextSelector(match_text=old_text),
            replacement=new_text,
        ),
    )


def _subsection(statute: IRStatute) -> IRNode:
    node = resolve(
        statute.body,
        (("chapter", "3"), ("section", "26_7"), ("subsection", "2")),
    )
    assert node is not None
    return node


def _item_texts(subsection: IRNode) -> tuple[tuple[str | None, str | None], ...]:
    return tuple((child.label, child.text) for child in subsection.children)


def _assert_unsupported_capture(
    capture: OperationObservationCapture,
    expected_path: tuple[tuple[tuple[str, str], ...], ...],
) -> None:
    check = capture.check
    snapshot = capture.snapshot
    expected_codes = {
        OperationAccountCheckCode.ACTION_UNSUPPORTED,
        OperationAccountCheckCode.IDENTITY_UNRESOLVED,
        OperationAccountCheckCode.FOOTPRINT_RECONSTRUCTION_MISMATCH,
        OperationAccountCheckCode.AUDIT_VIOLATION,
    }
    assert check.status is OperationAccountCheckStatus.UNSUPPORTED
    assert {residual.code for residual in check.residuals} == expected_codes
    assert snapshot.observed_paths == expected_path


def test_intro_only_scope_preserves_items_and_descendant_fallback_is_visible() -> None:
    """A missed intro anchor falls through and rewrites a descendant item."""
    scoped = _operation(
        old_text="gaasivaru",
        new_text="gaasivaru plus",
        op_id="ee-subsection-intro-scope-qualified",
    )
    valid_base = _synthetic_statute(
        intro="Intro gaasivaru:",
        first_item="first item;",
    )
    valid_before = _subsection(valid_base)
    valid_after = _subsection(apply_ee_ops(valid_base, [scoped]))
    assert valid_after.text == "Intro gaasivaru plus:"
    assert _item_texts(valid_after) == _item_texts(valid_before)

    falsifier = _operation(
        old_text="anchor",
        new_text="anchor plus",
        op_id="ee-subsection-intro-scope-descendant-falsifier",
    )
    assert falsifier.payload is not None
    assert read_subsection_text_scope_meta(falsifier.payload) == _scope()
    falsifier_base = _synthetic_statute(
        intro="Intro has no source token:",
        first_item="descendant anchor;",
    )
    receipts: list[WriteReceipt] = []
    falsifier_after = apply_ee_ops(
        falsifier_base,
        [falsifier],
        write_receipts_out=receipts,
    )
    assert _subsection(falsifier_after).text == "Intro has no source token:"
    assert _subsection(falsifier_after).children[0].text == "descendant anchor plus;"
    assert len(receipts) == 1
    receipt = receipts[0]
    assert receipt.bound_target_path == receipt.landed_primary_path == (
        ("section", "26_7"),
        ("subsection", "2"),
    )
    assert receipt.replaced_paths == (
        (("chapter", "3"), ("section", "26_7"), ("subsection", "2"), ("item", "1")),
    )
    assert receipt.pre_hashes == receipt.post_hashes == {
        "section:26_7/subsection:2": "",
    }
    _assert_unsupported_capture(
        capture_operation_observation(
            falsifier,
            falsifier_base,
            falsifier_after,
            receipt=receipt,
        ),
        (
            (
                ("lawvm_root", "body"),
                ("chapter", "3"),
                ("section", "26_7"),
                ("subsection", "2"),
                ("item", "1"),
            ),
        ),
    )


@pytest.mark.slow
@pytest.mark.skipif(_archive_path() is None, reason="EE archive unavailable")
def test_real_subsection_intro_scope_records_prefix_and_fallback_gap() -> None:
    """Bank the exact sequence-26 prefix fold and typed intro scope."""
    archive_path = _archive_path()
    assert archive_path is not None
    archive = open_rt_archive(archive_path, readonly=True)
    try:
        result = replay_ee_to_pit(
            "109082022022",
            "2024-10-18",
            archive,
            oracle_id="108102024012",
        )
        assert result.error is None
        sequence_26 = tuple(op for op in result.compiled_ops if op.sequence == 26)
        assert len(sequence_26) == 1
        operation = sequence_26[0]
        assert operation.op_id == "ee-text_replace-section:26_7/subsection:2-8-ee/102052024002-26"
        assert operation.action is StructuralAction.TEXT_PATCH
        assert operation.target.path == (("section", "26_7"), ("subsection", "2"))
        assert operation.source is not None
        assert operation.source.statute_id == "ee/102052024002"
        assert operation.source.effective == "2024-07-01"
        assert operation.payload is not None
        assert operation.payload.text == "gaasivaru ning veeldatud maagaasi terminali haalamiskai ja taristu"
        assert operation.payload.attrs["old_text"] == "gaasivaru"
        assert operation.payload.attrs["rewrite_mode"] == "insert_after"
        assert read_subsection_text_scope_meta(operation.payload) == _scope()
        rewrite = read_payload_rewrite_meta(operation.payload).rewrite
        assert rewrite is not None
        assert rewrite.old_surface == "gaasivaru"
        assert rewrite.new_surface == operation.payload.text

        base = parse_ee_statute(
            fetch_rt_xml("109082022022", archive),
            "ee/109082022022",
        )
        prefix_ops = tuple(op for op in result.compiled_ops if op.sequence < 26)
        assert tuple(op.sequence for op in prefix_ops) == tuple(range(1, 26))
        prefix = apply_ee_ops(base, list(prefix_ops))
        before = _subsection(prefix)
        before_items = _item_texts(before)
        assert len(before_items) == 6
        assert before.text == "Strateegilise gaasivaru haldamise kulud on:"

        receipts: list[WriteReceipt] = []
        after = apply_ee_ops(prefix, [operation], write_receipts_out=receipts)
        after_subsection = _subsection(after)
        assert after_subsection.text == (
            "Strateegilise gaasivaru ning veeldatud maagaasi terminali "
            "haalamiskai ja taristu haldamise kulud on:"
        )
        assert _item_texts(after_subsection) == before_items

        assert len(receipts) == 1
        receipt = receipts[0]
        assert receipt.op_id == operation.op_id
        assert receipt.helper == "apply_ee_ops::text_replace::subsection"
        assert receipt.bound_target_path == receipt.landed_primary_path == (
            ("section", "26_7"),
            ("subsection", "2"),
        )
        assert receipt.replaced_paths == (
            (("chapter", "3"), ("section", "26_7"), ("subsection", "2")),
        )
        assert receipt.pre_hashes == receipt.post_hashes == {
            "section:26_7/subsection:2": "",
        }
        assert receipt.source_anchor is None
        _assert_unsupported_capture(
            capture_operation_observation(
                operation,
                prefix,
                after,
                receipt=receipt,
            ),
            (
                (
                    ("lawvm_root", "body"),
                    ("chapter", "3"),
                    ("section", "26_7"),
                    ("subsection", "2"),
                ),
            ),
        )
    finally:
        archive.close()
