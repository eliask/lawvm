"""Qualification census for EE global text-rewrite mode ownership.

The real witness carries replacement mode in typed rewrite and operation
objects, while the global apply seam still lets a legacy mode field replace
that action family. This packet drives the disagreement through apply,
receipts, and the observation checker without changing replay or granting
rewrite authority.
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
    EETextReplaceMode,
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
    return IRStatute(
        statute_id="ee/global-text-rewrite-mode-qualification",
        title="Synthetic mode witness",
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
                            text="Old Agency is named here.",
                        ),
                    ),
                ),
            ),
        ),
    )


def _operation(
    *,
    legacy_mode: str,
    op_id: str = "ee-global-text-rewrite-mode",
) -> LegalOperation:
    old_text = "Old Agency"
    new_text = "New Agency"
    witness = make_text_rewrite_witness(
        "Sõna „Old Agency” asendatakse sõnaga „New Agency”;",
        old_surface=old_text,
        new_surface=new_text,
        mode=EETextReplaceMode.replace,
    )
    payload = IRNode(
        kind=IRNodeKind.CONTENT,
        text=new_text,
        attrs={
            "old_text": old_text,
            "rewrite_mode": legacy_mode,
            "all_occurrences": True,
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
            statute_id="ee/global-text-rewrite-mode-qualification",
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


def test_global_mode_replacement_is_visible_at_apply_and_checker_seams() -> None:
    """A legacy delete mode can override typed replacement mode at apply time."""
    normal = _operation(legacy_mode="replace")
    deleted = _operation(legacy_mode="delete")
    assert normal.op_id == deleted.op_id
    assert normal.sequence == deleted.sequence
    assert normal.action is deleted.action
    assert normal.target == deleted.target
    assert normal.source == deleted.source
    assert normal.text_patch is not None
    assert deleted.text_patch is not None
    assert normal.text_patch.kind is TextPatchKindEnum.REPLACE
    assert deleted.text_patch.kind is TextPatchKindEnum.REPLACE
    assert normal.payload is not None
    assert deleted.payload is not None
    assert isinstance(normal.payload.attrs["rewrite_witness"], EETextRewriteWitness)
    assert isinstance(deleted.payload.attrs["rewrite_witness"], EETextRewriteWitness)
    assert normal.payload.attrs["rewrite_witness"].rewrite.mode is EETextReplaceMode.replace
    assert deleted.payload.attrs["rewrite_witness"].rewrite.mode is EETextReplaceMode.replace
    normal_meta = read_payload_rewrite_meta(normal.payload)
    deleted_meta = read_payload_rewrite_meta(deleted.payload)
    assert normal_meta.rewrite is not None
    assert deleted_meta.rewrite is not None
    assert normal_meta.rewrite.mode is EETextReplaceMode.replace
    assert deleted_meta.rewrite.mode is EETextReplaceMode.delete

    base = _synthetic_statute()
    normal_receipts: list[WriteReceipt] = []
    deleted_receipts: list[WriteReceipt] = []
    normal_state = apply_ee_ops(base, [normal], write_receipts_out=normal_receipts)
    deleted_state = apply_ee_ops(base, [deleted], write_receipts_out=deleted_receipts)
    path = (("chapter", "1"), ("section", "1"))
    assert _target(normal_state, path).text == "New Agency is named here."
    assert _target(deleted_state, path).text == "Is named here."
    assert len(normal_receipts) == len(deleted_receipts) == 1
    normal_receipt = normal_receipts[0]
    deleted_receipt = deleted_receipts[0]
    _assert_receipt(normal_receipt, normal)
    _assert_receipt(deleted_receipt, deleted)
    assert deleted_receipt == normal_receipt
    assert normal_receipt.replaced_paths == deleted_receipt.replaced_paths == (path,)

    observed_paths = _rooted_paths(normal_receipt)
    _assert_unsupported_capture(
        capture_operation_observation(normal, base, normal_state, receipt=normal_receipt),
        observed_paths,
    )
    _assert_unsupported_capture(
        capture_operation_observation(deleted, base, deleted_state, receipt=deleted_receipt),
        observed_paths,
    )
    _assert_unsupported_capture(
        capture_operation_observation(normal, base, deleted_state, receipt=deleted_receipt),
        observed_paths,
    )


@pytest.mark.slow
@pytest.mark.skipif(_archive_path() is None, reason="EE archive unavailable")
def test_real_mode_substitution_records_typed_raw_split_and_gap() -> None:
    """Bank the exact mode owners and raw delete-mode falsifier."""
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
        assert operation.text_patch is not None
        assert operation.text_patch.kind is TextPatchKindEnum.REPLACE
        assert operation.text_patch.selector.match_text == "täienduskoolitusasutuse pidaja"
        assert operation.payload is not None
        assert operation.payload.text == "täienduskoolitusasutus"
        assert operation.payload.attrs["old_text"] == "täienduskoolitusasutuse pidaja"
        assert operation.payload.attrs["rewrite_mode"] == "replace"
        assert operation.payload.attrs["all_occurrences"] is True
        raw_witness = operation.payload.attrs["rewrite_witness"]
        assert isinstance(raw_witness, EETextRewriteWitness)
        assert raw_witness.rewrite.mode is EETextReplaceMode.replace
        assert raw_witness.rewrite.old_surface == "täienduskoolitusasutuse pidaja"
        assert "1.–6. peatükis" in raw_witness.source_text
        metadata = read_payload_rewrite_meta(operation.payload)
        assert metadata.rewrite is not None
        assert metadata.rewrite.mode is EETextReplaceMode.replace

        base = parse_ee_statute(
            fetch_rt_xml("119032019093", archive),
            "ee/119032019093",
        )
        altered_attrs = {
            **operation.payload.attrs,
            "rewrite_mode": "delete",
        }
        altered = replace(operation, payload=replace(operation.payload, attrs=altered_attrs))
        assert altered.op_id == operation.op_id
        assert altered.sequence == operation.sequence
        assert altered.action is operation.action
        assert altered.target == operation.target
        assert altered.source == operation.source
        assert altered.text_patch == operation.text_patch
        assert altered.payload is not None
        altered_witness = altered.payload.attrs["rewrite_witness"]
        assert isinstance(altered_witness, EETextRewriteWitness)
        assert altered_witness.rewrite.mode is EETextReplaceMode.replace
        altered_metadata = read_payload_rewrite_meta(altered.payload)
        assert altered_metadata.rewrite is not None
        assert altered_metadata.rewrite.mode is EETextReplaceMode.delete

        normal_receipts: list[WriteReceipt] = []
        deleted_receipts: list[WriteReceipt] = []
        normal = apply_ee_ops(base, [operation], write_receipts_out=normal_receipts)
        deleted = apply_ee_ops(base, [altered], write_receipts_out=deleted_receipts)
        target_path = (("chapter", "2"), ("section", "6"), ("subsection", "1"))
        before_target = resolve(base.body, target_path)
        normal_target = resolve(normal.body, target_path)
        deleted_target = resolve(deleted.body, target_path)
        assert before_target is not None
        assert normal_target is not None
        assert deleted_target is not None
        before_text = before_target.text or ""
        normal_text = normal_target.text or ""
        deleted_text = deleted_target.text or ""
        assert "täienduskoolitusasutuse pidajale" in before_text.lower()
        assert "täienduskoolitusasutuse pidajana" in before_text.lower()
        assert "täienduskoolitusasutusele" in normal_text.lower()
        assert "täienduskoolitusasutusena" in normal_text.lower()
        assert "täienduskoolitusasutuse pidajale" not in normal_text.lower()
        assert "täienduskoolitusasutuse pidajana" not in normal_text.lower()
        assert "täienduskoolitusasutuse pidajale" not in deleted_text.lower()
        assert "täienduskoolitusasutuse pidajana" not in deleted_text.lower()
        assert "Täienduskoolitusasutus" not in deleted_text
        assert "kehtestatud majandustegevuse nõuete" in deleted_text.lower()
        assert len(normal_receipts) == len(deleted_receipts) == 1
        normal_receipt = normal_receipts[0]
        deleted_receipt = deleted_receipts[0]
        _assert_receipt(normal_receipt, operation)
        _assert_receipt(deleted_receipt, altered)
        assert deleted_receipt == normal_receipt
        assert deleted_receipt.replaced_paths == normal_receipt.replaced_paths

        observed_paths = _rooted_paths(normal_receipt)
        _assert_unsupported_capture(
            capture_operation_observation(operation, base, normal, receipt=normal_receipt),
            observed_paths,
        )
        _assert_unsupported_capture(
            capture_operation_observation(altered, base, deleted, receipt=deleted_receipt),
            observed_paths,
        )
        _assert_unsupported_capture(
            capture_operation_observation(operation, base, deleted, receipt=deleted_receipt),
            observed_paths,
        )
    finally:
        archive.close()
