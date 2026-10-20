"""Qualification census for EE chapter-scoped global text rewrites.

The real witness carries a typed statute-relative (currently rootless) chapter
scope, while the global apply seam still lets a legacy scope tuple replace
that typed set. Root/compartment binding remains unresolved and is a future
serving gate. This packet drives the disagreement through apply, receipts,
and the observation checker without changing replay or granting rewrite
authority.
"""

from dataclasses import replace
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
from lawvm.core.operation_observation import OperationObservationCapture, capture_operation_observation
from lawvm.core.semantic_types import IRNodeKind, StructuralAction, TextPatchKindEnum
from lawvm.core.tree_ops import resolve
from lawvm.core.write_receipt import WriteReceipt
from lawvm.estonia.ee_instruction_waist import (
    EETextRewriteWitness,
    make_text_rewrite_witness,
    read_payload_rewrite_meta,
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


def _synthetic_statute() -> IRStatute:
    old_text = "Täienduskoolitusasutuse pidaja tegutseb."
    return IRStatute(
        statute_id="ee/global-text-rewrite-scope-qualification",
        title="Synthetic chapter scope witness",
        body=IRNode(
            kind=IRNodeKind.BODY,
            children=(
                IRNode(
                    kind=IRNodeKind.CHAPTER,
                    label="1",
                    children=(
                        IRNode(
                            kind=IRNodeKind.SECTION,
                            label="1",
                            children=(IRNode(kind=IRNodeKind.SUBSECTION, label="1", text=old_text),),
                        ),
                    ),
                ),
                IRNode(
                    kind=IRNodeKind.CHAPTER,
                    label="7",
                    children=(
                        IRNode(
                            kind=IRNodeKind.SECTION,
                            label="20",
                            children=(IRNode(kind=IRNodeKind.SUBSECTION, label="2", text=old_text),),
                        ),
                    ),
                ),
            ),
        ),
    )


def _operation(
    *,
    legacy_scope_chapters: tuple[str, ...],
    op_id: str = "ee-global-text-rewrite-scope",
) -> LegalOperation:
    old_text = "täienduskoolitusasutuse pidaja"
    new_text = "täienduskoolitusasutus"
    typed_scope_chapters = ("1",)
    witness = make_text_rewrite_witness(
        "Seaduse 1. peatükis asendatakse sõnad „täienduskoolitusasutuse pidaja” "
        "sõnaga „täienduskoolitusasutus” vastavas käändes;",
        old_surface=old_text,
        new_surface=new_text,
        case_inflected=True,
        scope_chapters=typed_scope_chapters,
    )
    payload = IRNode(
        kind=IRNodeKind.CONTENT,
        text=new_text,
        attrs={
            "old_text": old_text,
            "rewrite_mode": "replace",
            "all_occurrences": True,
            "case_inflected": True,
            "scope_chapters": legacy_scope_chapters,
            "rewrite_witness": witness,
        },
    )
    return LegalOperation(
        op_id=op_id,
        sequence=1,
        action=StructuralAction.TEXT_PATCH,
        target=LegalAddress(path=()),
        payload=payload,
        source=OperationSource(
            statute_id="ee/global-text-rewrite-scope-qualification",
            effective="2025-04-01",
        ),
        text_patch=TextPatchSpec(
            kind=TextPatchKindEnum.REPLACE,
            selector=TextSelector(match_text=old_text),
            replacement=new_text,
        ),
    )


def _target(statute: IRStatute, path: tuple[tuple[str, str], ...]) -> IRNode:
    node = resolve(statute.body, path)
    assert node is not None
    return node


def _assert_receipt(receipt: WriteReceipt, operation: LegalOperation) -> None:
    assert receipt.op_id == operation.op_id
    assert receipt.helper == "apply_ee_ops::text_replace::unknown"
    assert receipt.action == "text_replace"
    assert receipt.bound_target_path == ()
    assert receipt.landed_primary_path is None
    assert receipt.created_paths == ()
    assert receipt.removed_paths == ()
    assert receipt.pre_hashes == receipt.post_hashes == {}
    assert receipt.source_anchor is None


def _assert_unsupported_capture(
    capture: OperationObservationCapture,
    expected_paths: tuple[tuple[tuple[str, str], ...], ...],
) -> None:
    expected_codes = {
        OperationAccountCheckCode.ACTION_UNSUPPORTED,
        OperationAccountCheckCode.IDENTITY_UNRESOLVED,
        OperationAccountCheckCode.AUDIT_VIOLATION,
    }
    assert capture.check.status is OperationAccountCheckStatus.UNSUPPORTED
    assert {residual.code for residual in capture.check.residuals} == expected_codes
    assert capture.snapshot.observed_paths == expected_paths


def _rooted_paths(
    receipt: WriteReceipt,
) -> tuple[tuple[tuple[str, str], ...], ...]:
    return tuple((
        ("lawvm_root", "body"),
        *path,
    ) for path in receipt.replaced_paths)


def test_global_scope_replacement_is_visible_at_apply_and_checker_seams() -> None:
    """A nonempty legacy scope can widen a typed chapter scope at apply time."""
    normal = _operation(legacy_scope_chapters=("1",))
    widened = _operation(legacy_scope_chapters=("1", "7"))
    assert normal.op_id == widened.op_id
    assert normal.sequence == widened.sequence
    assert normal.action is widened.action
    assert normal.target == widened.target
    assert normal.source == widened.source
    assert normal.payload is not None
    assert widened.payload is not None
    assert isinstance(normal.payload.attrs["rewrite_witness"], EETextRewriteWitness)
    assert isinstance(widened.payload.attrs["rewrite_witness"], EETextRewriteWitness)
    assert normal.payload.attrs["rewrite_witness"].rewrite.scope_chapters == ("1",)
    assert widened.payload.attrs["rewrite_witness"].rewrite.scope_chapters == ("1",)
    normal_meta = read_payload_rewrite_meta(normal.payload)
    widened_meta = read_payload_rewrite_meta(widened.payload)
    assert normal_meta.rewrite is not None
    assert widened_meta.rewrite is not None
    assert normal_meta.rewrite.scope_chapters == ("1",)
    assert widened_meta.rewrite.scope_chapters == ("1", "7")

    base = _synthetic_statute()
    normal_receipts: list[WriteReceipt] = []
    widened_receipts: list[WriteReceipt] = []
    normal_state = apply_ee_ops(base, [normal], write_receipts_out=normal_receipts)
    widened_state = apply_ee_ops(base, [widened], write_receipts_out=widened_receipts)
    chapter_one_path = (("chapter", "1"), ("section", "1"), ("subsection", "1"))
    chapter_seven_path = (("chapter", "7"), ("section", "20"), ("subsection", "2"))
    assert _target(normal_state, chapter_one_path).text == "Täienduskoolitusasutus tegutseb."
    assert _target(normal_state, chapter_seven_path).text == "Täienduskoolitusasutuse pidaja tegutseb."
    assert _target(widened_state, chapter_one_path).text == "Täienduskoolitusasutus tegutseb."
    assert _target(widened_state, chapter_seven_path).text == "Täienduskoolitusasutus tegutseb."
    assert len(normal_receipts) == len(widened_receipts) == 1
    normal_receipt = normal_receipts[0]
    widened_receipt = widened_receipts[0]
    _assert_receipt(normal_receipt, normal)
    _assert_receipt(widened_receipt, widened)
    assert normal_receipt.replaced_paths == (chapter_one_path,)
    assert widened_receipt.replaced_paths == (chapter_one_path, chapter_seven_path)

    normal_paths = _rooted_paths(normal_receipt)
    widened_paths = _rooted_paths(widened_receipt)
    _assert_unsupported_capture(
        capture_operation_observation(normal, base, normal_state, receipt=normal_receipt),
        normal_paths,
    )
    _assert_unsupported_capture(
        capture_operation_observation(widened, base, widened_state, receipt=widened_receipt),
        widened_paths,
    )
    _assert_unsupported_capture(
        capture_operation_observation(normal, base, widened_state, receipt=widened_receipt),
        widened_paths,
    )


@pytest.mark.slow
@pytest.mark.skipif(_archive_path() is None, reason="EE archive unavailable")
def test_real_chapter_scope_widening_records_typed_raw_split_and_gap() -> None:
    """Bank the exact chapter scope and chapter-7 widening falsifier."""
    archive_path = _archive_path()
    assert archive_path is not None
    archive = open_rt_archive(archive_path, readonly=True)
    try:
        result = replay_ee_to_pit(
            "119032019093",
            "2025-04-01",
            archive,
            oracle_id="130012025002",
        )
        assert result.error is None
        assert not result.divergences
        sequence_one = tuple(op for op in result.compiled_ops if op.sequence == 1)
        assert len(sequence_one) == 1
        operation = sequence_one[0]
        assert operation.op_id == "ee-global-text_replace-1-ee/130012025001-1"
        assert operation.action is StructuralAction.TEXT_PATCH
        assert operation.target.path == ()
        assert operation.source is not None
        assert operation.source.statute_id == "ee/130012025001"
        assert operation.source.effective == "2025-04-01"
        assert operation.payload is not None
        assert operation.payload.text == "täienduskoolitusasutus"
        assert operation.payload.attrs["old_text"] == "täienduskoolitusasutuse pidaja"
        assert operation.payload.attrs["rewrite_mode"] == "replace"
        assert operation.payload.attrs["all_occurrences"] is True
        assert operation.payload.attrs["case_inflected"] is True
        typed_scope = ("1", "2", "3", "4", "5", "6")
        assert operation.payload.attrs["scope_chapters"] == typed_scope
        raw_witness = operation.payload.attrs["rewrite_witness"]
        assert isinstance(raw_witness, EETextRewriteWitness)
        assert raw_witness.rewrite.scope_chapters == typed_scope
        assert "1.–6. peatükis" in raw_witness.source_text
        metadata = read_payload_rewrite_meta(operation.payload)
        assert metadata.rewrite is not None
        assert metadata.rewrite.scope_chapters == typed_scope

        base = parse_ee_statute(
            fetch_rt_xml("119032019093", archive),
            "ee/119032019093",
        )
        altered_attrs = {
            **operation.payload.attrs,
            "scope_chapters": (*typed_scope, "7"),
        }
        altered = replace(operation, payload=replace(operation.payload, attrs=altered_attrs))
        assert altered.op_id == operation.op_id
        assert altered.sequence == operation.sequence
        assert altered.action is operation.action
        assert altered.target == operation.target
        assert altered.source == operation.source
        assert altered.payload is not None
        altered_witness = altered.payload.attrs["rewrite_witness"]
        assert isinstance(altered_witness, EETextRewriteWitness)
        assert altered_witness.rewrite.scope_chapters == typed_scope
        altered_metadata = read_payload_rewrite_meta(altered.payload)
        assert altered_metadata.rewrite is not None
        assert altered_metadata.rewrite.scope_chapters == (*typed_scope, "7")

        normal_receipts: list[WriteReceipt] = []
        altered_receipts: list[WriteReceipt] = []
        normal = apply_ee_ops(base, [operation], write_receipts_out=normal_receipts)
        altered_state = apply_ee_ops(base, [altered], write_receipts_out=altered_receipts)
        chapter_seven_paths = tuple(
            (('chapter', '7'), ('section', '20'), ('subsection', label))
            for label in ("1", "2", "3")
        )
        target_path = (("chapter", "7"), ("section", "20"), ("subsection", "2"))
        before_target = resolve(base.body, target_path)
        normal_target = resolve(normal.body, target_path)
        altered_target = resolve(altered_state.body, target_path)
        assert before_target is not None
        assert normal_target is not None
        assert altered_target is not None
        assert "täienduskoolitusasutuse pidajaga" in (before_target.text or "")
        assert normal_target.text == before_target.text
        assert "täienduskoolitusasutuse pidajaga" in (normal_target.text or "")
        assert "täienduskoolitusasutusega" in (altered_target.text or "")
        assert altered_target.text != before_target.text
        assert len(normal_receipts) == len(altered_receipts) == 1
        normal_receipt = normal_receipts[0]
        altered_receipt = altered_receipts[0]
        _assert_receipt(normal_receipt, operation)
        _assert_receipt(altered_receipt, altered)
        assert not (set(normal_receipt.replaced_paths) & set(chapter_seven_paths))
        assert set(altered_receipt.replaced_paths) - set(normal_receipt.replaced_paths) == set(chapter_seven_paths)
        assert len(altered_receipt.replaced_paths) == len(normal_receipt.replaced_paths) + len(chapter_seven_paths)

        normal_paths = _rooted_paths(normal_receipt)
        altered_paths = _rooted_paths(altered_receipt)
        _assert_unsupported_capture(
            capture_operation_observation(operation, base, normal, receipt=normal_receipt),
            normal_paths,
        )
        _assert_unsupported_capture(
            capture_operation_observation(altered, base, altered_state, receipt=altered_receipt),
            altered_paths,
        )
        _assert_unsupported_capture(
            capture_operation_observation(operation, base, altered_state, receipt=altered_receipt),
            altered_paths,
        )
    finally:
        archive.close()
