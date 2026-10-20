"""Qualification census for EE global text-rewrite selector ownership.

The real witness carries the old surface in typed rewrite and selector
objects, while the global apply seam still lets a legacy payload field replace
that selector. This packet drives the disagreement through apply, receipts,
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
    return IRStatute(
        statute_id="ee/global-text-rewrite-selector-qualification",
        title="Synthetic selector witness",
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
                IRNode(
                    kind=IRNodeKind.CHAPTER,
                    label="2",
                    children=(
                        IRNode(
                            kind=IRNodeKind.SECTION,
                            label="6",
                            text="Other Agency is separately named here.",
                        ),
                    ),
                ),
            ),
        ),
    )


def _operation(
    *,
    legacy_old_text: str,
    op_id: str = "ee-global-text-rewrite-selector",
) -> LegalOperation:
    typed_old_text = "Old Agency"
    new_text = "New Agency"
    witness = make_text_rewrite_witness(
        "Sõna „Old Agency” asendatakse sõnaga „New Agency”;",
        old_surface=typed_old_text,
        new_surface=new_text,
    )
    payload = IRNode(
        kind=IRNodeKind.CONTENT,
        text=new_text,
        attrs={
            "old_text": legacy_old_text,
            "rewrite_mode": "replace",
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
            statute_id="ee/global-text-rewrite-selector-qualification",
            effective="2025-04-01",
        ),
        text_patch=TextPatchSpec(
            kind=TextPatchKindEnum.REPLACE,
            selector=TextSelector(match_text=typed_old_text),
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


def test_global_selector_replacement_is_visible_at_apply_and_checker_seams() -> None:
    """A nonempty legacy old-text field can select an unrelated population."""
    normal = _operation(legacy_old_text="Old Agency")
    altered = _operation(legacy_old_text="Other Agency")
    assert normal.op_id == altered.op_id
    assert normal.sequence == altered.sequence
    assert normal.action is altered.action
    assert normal.target == altered.target
    assert normal.source == altered.source
    assert normal.text_patch is not None
    assert altered.text_patch is not None
    assert normal.text_patch.selector.match_text == "Old Agency"
    assert altered.text_patch.selector.match_text == "Old Agency"
    assert normal.payload is not None
    assert altered.payload is not None
    assert isinstance(normal.payload.attrs["rewrite_witness"], EETextRewriteWitness)
    assert isinstance(altered.payload.attrs["rewrite_witness"], EETextRewriteWitness)
    assert normal.payload.attrs["rewrite_witness"].rewrite.old_surface == "Old Agency"
    assert altered.payload.attrs["rewrite_witness"].rewrite.old_surface == "Old Agency"
    normal_meta = read_payload_rewrite_meta(normal.payload)
    altered_meta = read_payload_rewrite_meta(altered.payload)
    assert normal_meta.rewrite is not None
    assert altered_meta.rewrite is not None
    assert normal_meta.rewrite.old_surface == "Old Agency"
    assert altered_meta.rewrite.old_surface == "Other Agency"

    base = _synthetic_statute()
    normal_receipts: list[WriteReceipt] = []
    altered_receipts: list[WriteReceipt] = []
    normal_state = apply_ee_ops(base, [normal], write_receipts_out=normal_receipts)
    altered_state = apply_ee_ops(base, [altered], write_receipts_out=altered_receipts)
    old_path = (("chapter", "1"), ("section", "1"))
    unrelated_path = (("chapter", "2"), ("section", "6"))
    assert _target(normal_state, old_path).text == "New Agency is named here."
    assert _target(normal_state, unrelated_path).text == "Other Agency is separately named here."
    assert _target(altered_state, old_path).text == "Old Agency is named here."
    assert _target(altered_state, unrelated_path).text == "New Agency is separately named here."
    assert len(normal_receipts) == len(altered_receipts) == 1
    normal_receipt = normal_receipts[0]
    altered_receipt = altered_receipts[0]
    _assert_receipt(normal_receipt, normal)
    _assert_receipt(altered_receipt, altered)
    assert normal_receipt.replaced_paths == (old_path,)
    assert altered_receipt.replaced_paths == (unrelated_path,)

    normal_paths = _rooted_paths(normal_receipt)
    altered_paths = _rooted_paths(altered_receipt)
    _assert_unsupported_capture(
        capture_operation_observation(normal, base, normal_state, receipt=normal_receipt),
        normal_paths,
    )
    _assert_unsupported_capture(
        capture_operation_observation(altered, base, altered_state, receipt=altered_receipt),
        altered_paths,
    )
    _assert_unsupported_capture(
        capture_operation_observation(normal, base, altered_state, receipt=altered_receipt),
        altered_paths,
    )


@pytest.mark.slow
@pytest.mark.skipif(_archive_path() is None, reason="EE archive unavailable")
def test_real_selector_substitution_records_typed_raw_split_and_gap() -> None:
    """Bank the exact selector owners and raw old-text substitution falsifier."""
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
        assert operation.text_patch.selector.match_text == "täienduskoolitusasutuse pidaja"
        assert operation.payload is not None
        assert operation.payload.text == "täienduskoolitusasutus"
        assert operation.payload.attrs["old_text"] == "täienduskoolitusasutuse pidaja"
        assert operation.payload.attrs["rewrite_mode"] == "replace"
        assert operation.payload.attrs["all_occurrences"] is True
        assert operation.payload.attrs["case_inflected"] is True
        raw_witness = operation.payload.attrs["rewrite_witness"]
        assert isinstance(raw_witness, EETextRewriteWitness)
        assert raw_witness.rewrite.old_surface == "täienduskoolitusasutuse pidaja"
        assert raw_witness.rewrite.new_surface == "täienduskoolitusasutus"
        assert "1.–6. peatükis" in raw_witness.source_text
        metadata = read_payload_rewrite_meta(operation.payload)
        assert metadata.rewrite is not None
        assert metadata.rewrite.old_surface == "täienduskoolitusasutuse pidaja"

        base = parse_ee_statute(
            fetch_rt_xml("119032019093", archive),
            "ee/119032019093",
        )
        altered_attrs = {
            **operation.payload.attrs,
            "old_text": "Haridus- ja Teadusministeerium",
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
        assert altered_witness.rewrite.old_surface == "täienduskoolitusasutuse pidaja"
        altered_metadata = read_payload_rewrite_meta(altered.payload)
        assert altered_metadata.rewrite is not None
        assert altered_metadata.rewrite.old_surface == "Haridus- ja Teadusministeerium"

        normal_receipts: list[WriteReceipt] = []
        altered_receipts: list[WriteReceipt] = []
        normal = apply_ee_ops(base, [operation], write_receipts_out=normal_receipts)
        altered_state = apply_ee_ops(base, [altered], write_receipts_out=altered_receipts)
        target_path = (("chapter", "2"), ("section", "6"), ("subsection", "1"))
        before_target = resolve(base.body, target_path)
        normal_target = resolve(normal.body, target_path)
        altered_target = resolve(altered_state.body, target_path)
        assert before_target is not None
        assert normal_target is not None
        assert altered_target is not None
        before_target_text = (before_target.text or "").lower()
        normal_target_text = (normal_target.text or "").lower()
        altered_target_text = altered_target.text or ""
        assert "täienduskoolitusasutuse pidajale" in before_target_text
        assert "täienduskoolitusasutusele" in normal_target_text
        assert "Haridus- ja Teadusministeerium" in (normal_target.text or "")
        assert "täienduskoolitusasutuse pidajale" in altered_target_text.lower()
        assert "Haridus- ja Teadusministeerium" not in altered_target_text
        assert "Täienduskoolitusasutus" in altered_target_text
        assert len(normal_receipts) == len(altered_receipts) == 1
        normal_receipt = normal_receipts[0]
        altered_receipt = altered_receipts[0]
        _assert_receipt(normal_receipt, operation)
        _assert_receipt(altered_receipt, altered)
        assert target_path not in normal_receipt.replaced_paths
        assert target_path in altered_receipt.replaced_paths
        assert altered_receipt.replaced_paths == (
            (("chapter", "1"), ("section", "2"), ("subsection", "1")),
            (("chapter", "1"), ("section", "2"), ("subsection", "3"), ("item", "1")),
            target_path,
            (("chapter", "6"), ("section", "17"), ("subsection", "1")),
            (("chapter", "6"), ("section", "17"), ("subsection", "2")),
        )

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
