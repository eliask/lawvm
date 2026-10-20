"""Qualification census for EE global text-rewrite exclusions.

The real witness carries a typed statute-relative (currently rootless)
exclusion population, while the global apply seam still lets a legacy
exclusion tuple replace that typed set. Root/compartment binding remains
unresolved and is a future serving gate. This packet drives the disagreement
through apply, receipts, and the observation checker without changing replay
or granting global-rewrite authority.
"""

from dataclasses import replace
import os
from pathlib import Path

import pytest
from typing import Any, cast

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
        statute_id="ee/global-text-rewrite-exclusion-qualification",
        title="Synthetic global rewrite exclusion witness",
        body=IRNode(
            kind=IRNodeKind.BODY,
            children=(
                IRNode(
                    kind=IRNodeKind.CHAPTER,
                    label="2",
                    children=(
                        IRNode(
                            kind=IRNodeKind.SECTION,
                            label="1",
                            text="Old Agency is named here.",
                        ),
                        IRNode(
                            kind=IRNodeKind.SECTION,
                            label="2",
                            text="Old Agency is excluded here.",
                        ),
                    ),
                ),
            ),
        ),
    )


def _operation(
    *,
    legacy_exclude_paths: tuple[tuple[tuple[str, str], ...], ...],
    op_id: str = "ee-global-text-rewrite-exclusion",
) -> LegalOperation:
    old_text = "Old Agency"
    new_text = "New Agency"
    typed_exclude_paths = ((("section", "2"),),)
    witness = make_text_rewrite_witness(
        "Sõna asendatakse, välja arvatud § 2.",
        old_surface=old_text,
        new_surface=new_text,
        case_inflected=False,
        exclude_paths=typed_exclude_paths,
    )
    payload = IRNode(
        kind=IRNodeKind.CONTENT,
        text=new_text,
        attrs={
            "old_text": old_text,
            "rewrite_mode": "replace",
            "all_occurrences": True,
            "exclude_paths": legacy_exclude_paths,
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
            statute_id="ee/global-text-rewrite-exclusion-qualification",
            effective="2021-01-01",
        ),
        text_patch=TextPatchSpec(
            kind=TextPatchKindEnum.REPLACE,
            selector=TextSelector(match_text=old_text),
            replacement=new_text,
        ),
    )


def _target(statute: IRStatute, label: str) -> IRNode:
    node = resolve(statute.body, (("chapter", "2"), ("section", label)))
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


def test_global_exclusion_omission_is_visible_at_apply_and_checker_seams() -> None:
    """Replacing the legacy set with an unrelated nonempty set rewrites the excluded subtree."""
    typed_excluded = ((("section", "2"),),)
    unrelated_legacy = ((("section", "99"),),)
    normal = _operation(legacy_exclude_paths=typed_excluded)
    altered = _operation(legacy_exclude_paths=unrelated_legacy)
    assert normal.op_id == altered.op_id
    assert normal.sequence == altered.sequence
    assert normal.action is altered.action
    assert normal.target == altered.target
    assert normal.source == altered.source
    assert normal.payload is not None
    assert altered.payload is not None
    assert isinstance(normal.payload.attrs["rewrite_witness"], EETextRewriteWitness)
    assert isinstance(altered.payload.attrs["rewrite_witness"], EETextRewriteWitness)
    assert normal.payload.attrs["rewrite_witness"].rewrite.exclude_paths == typed_excluded
    assert altered.payload.attrs["rewrite_witness"].rewrite.exclude_paths == typed_excluded
    assert read_payload_rewrite_meta(normal.payload).rewrite is not None
    assert read_payload_rewrite_meta(altered.payload).rewrite is not None
    assert cast(Any, read_payload_rewrite_meta(normal.payload).rewrite).exclude_paths == typed_excluded
    assert cast(Any, read_payload_rewrite_meta(altered.payload).rewrite).exclude_paths == unrelated_legacy

    base = _synthetic_statute()
    normal_receipts: list[WriteReceipt] = []
    altered_receipts: list[WriteReceipt] = []
    normal_state = apply_ee_ops(base, [normal], write_receipts_out=normal_receipts)
    altered_state = apply_ee_ops(base, [altered], write_receipts_out=altered_receipts)
    assert _target(normal_state, "1").text == "New Agency is named here."
    assert _target(normal_state, "2").text == "Old Agency is excluded here."
    assert _target(altered_state, "1").text == "New Agency is named here."
    assert _target(altered_state, "2").text == "New Agency is excluded here."
    assert len(normal_receipts) == len(altered_receipts) == 1
    normal_receipt = normal_receipts[0]
    altered_receipt = altered_receipts[0]
    _assert_receipt(normal_receipt, normal)
    _assert_receipt(altered_receipt, altered)
    assert normal_receipt.replaced_paths == (
        (("chapter", "2"), ("section", "1")),
    )
    assert altered_receipt.replaced_paths == (
        (("chapter", "2"), ("section", "1")),
        (("chapter", "2"), ("section", "2")),
    )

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
def test_real_global_exclusion_witness_records_typed_raw_split_and_gap() -> None:
    """Bank the exact exclusion population and legacy omission falsifier."""
    archive_path = _archive_path()
    assert archive_path is not None
    archive = open_rt_archive(archive_path, readonly=True)
    try:
        result = replay_ee_to_pit(
            "124112016002",
            "2023-07-01",
            archive,
            oracle_id="127092023006",
        )
        assert result.error is None
        assert not result.divergences
        sequence_13 = tuple(op for op in result.compiled_ops if op.sequence == 13)
        assert len(sequence_13) == 1
        operation = sequence_13[0]
        assert operation.op_id == "ee-global-text_replace-1-ee/108122020001-13"
        assert operation.action is StructuralAction.TEXT_PATCH
        assert operation.target.path == ()
        assert operation.source is not None
        assert operation.source.statute_id == "ee/108122020001"
        assert operation.source.effective == "2021-01-01"
        assert operation.payload is not None
        assert operation.payload.text == "Põllumajandus- ja Toiduamet"
        assert operation.payload.attrs["old_text"] == "Veterinaar- ja Toiduamet"
        assert operation.payload.attrs["rewrite_mode"] == "replace"
        assert operation.payload.attrs["all_occurrences"] is True
        raw_witness = operation.payload.attrs["rewrite_witness"]
        assert isinstance(raw_witness, EETextRewriteWitness)
        typed_exclusions = (
            (("section", "10"),),
            (("section", "14"),),
            (("section", "19_1"), ("subsection", "2")),
            (("section", "19_1"), ("subsection", "5")),
            (("section", "19_1"), ("subsection", "6")),
            (("section", "19_2"), ("subsection", "3")),
            (("section", "5"), ("subsection", "3")),
            (("section", "7"), ("subsection", "5")),
            (("section", "9"), ("subsection", "1")),
        )
        selector_composition = ((("section", "14"), ("subsection", "2")),)
        raw_exclusions = (*typed_exclusions, *selector_composition)
        assert raw_witness.rewrite.exclude_paths == typed_exclusions
        assert operation.payload.attrs["exclude_paths"] == raw_exclusions
        assert operation.payload.attrs["selector_composition_exclude_paths"] == selector_composition
        metadata = read_payload_rewrite_meta(operation.payload)
        assert metadata.rewrite is not None
        assert metadata.rewrite.exclude_paths == raw_exclusions
        assert metadata.rewrite_witness is not None
        assert "välja arvatud § 5 lõikes 3" in metadata.rewrite_witness.source_text

        base = parse_ee_statute(
            fetch_rt_xml("124112016002", archive),
            "ee/124112016002",
        )
        prefix_ops = tuple(op for op in result.compiled_ops if op.sequence < 13)
        assert tuple(op.sequence for op in prefix_ops) == tuple(range(1, 13))
        prefix = apply_ee_ops(base, list(prefix_ops))
        excluded_path = (("chapter", "2"), ("section", "5"), ("subsection", "3"))
        included_path = (("chapter", "2"), ("section", "4_1"), ("subsection", "1"))
        before_excluded = resolve(prefix.body, excluded_path)
        before_included = resolve(prefix.body, included_path)
        assert before_excluded is not None
        assert before_included is not None
        assert "Veterinaar- ja Toiduamet" in (before_excluded.text or "")
        assert "Veterinaar- ja Toiduamet" in (before_included.text or "")

        altered_attrs = {
            **operation.payload.attrs,
            "exclude_paths": tuple(path for path in raw_exclusions if path != (("section", "5"), ("subsection", "3"))),
        }
        altered = replace(operation, payload=replace(operation.payload, attrs=altered_attrs))
        assert altered.op_id == operation.op_id
        assert altered.sequence == operation.sequence
        assert altered.action is operation.action
        assert altered.target == operation.target
        assert altered.source == operation.source
        assert altered.payload is not None
        altered_raw_witness = altered.payload.attrs["rewrite_witness"]
        assert isinstance(altered_raw_witness, EETextRewriteWitness)
        assert altered_raw_witness.rewrite.exclude_paths == typed_exclusions
        altered_metadata = read_payload_rewrite_meta(altered.payload)
        assert altered_metadata.rewrite is not None
        assert (("section", "5"), ("subsection", "3")) not in altered_metadata.rewrite.exclude_paths

        normal_receipts: list[WriteReceipt] = []
        altered_receipts: list[WriteReceipt] = []
        normal = apply_ee_ops(prefix, [operation], write_receipts_out=normal_receipts)
        altered_state = apply_ee_ops(prefix, [altered], write_receipts_out=altered_receipts)
        normal_excluded = resolve(normal.body, excluded_path)
        altered_excluded = resolve(altered_state.body, excluded_path)
        assert normal_excluded is not None
        assert altered_excluded is not None
        assert "Veterinaar- ja Toiduamet" in (normal_excluded.text or "")
        assert "Põllumajandus- ja Toiduamet" not in (normal_excluded.text or "")
        assert "Põllumajandus- ja Toiduamet" in (altered_excluded.text or "")
        assert len(normal_receipts) == len(altered_receipts) == 1
        normal_receipt = normal_receipts[0]
        altered_receipt = altered_receipts[0]
        _assert_receipt(normal_receipt, operation)
        _assert_receipt(altered_receipt, altered)
        assert excluded_path not in normal_receipt.replaced_paths
        assert excluded_path in altered_receipt.replaced_paths
        assert set(altered_receipt.replaced_paths) == {
            *normal_receipt.replaced_paths,
            excluded_path,
        }
        assert len(altered_receipt.replaced_paths) == len(normal_receipt.replaced_paths) + 1

        normal_paths = _rooted_paths(normal_receipt)
        altered_paths = _rooted_paths(altered_receipt)
        _assert_unsupported_capture(
            capture_operation_observation(operation, prefix, normal, receipt=normal_receipt),
            normal_paths,
        )
        _assert_unsupported_capture(
            capture_operation_observation(altered, prefix, altered_state, receipt=altered_receipt),
            altered_paths,
        )
        _assert_unsupported_capture(
            capture_operation_observation(operation, prefix, altered_state, receipt=altered_receipt),
            altered_paths,
        )
    finally:
        archive.close()
