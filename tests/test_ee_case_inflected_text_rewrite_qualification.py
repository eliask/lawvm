"""Qualification census for EE case-inflected text replacement.

The real witness carries a typed case-inflection rewrite witness, while the
apply seam still merges that value with the legacy ``payload.attrs`` flag.
This packet records the disagreement/footprint gap without changing replay or
granting morphology authority.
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


def _synthetic_statute(text: str) -> IRStatute:
    return IRStatute(
        statute_id="ee/case-inflected-rewrite-qualification",
        title="Synthetic case-inflected rewrite witness",
        body=IRNode(
            kind=IRNodeKind.BODY,
            children=(
                IRNode(
                    kind=IRNodeKind.CHAPTER,
                    label="3",
                    children=(
                        IRNode(
                            kind=IRNodeKind.SECTION,
                            label="10",
                            children=(
                                IRNode(
                                    kind=IRNodeKind.SUBSECTION,
                                    label="1",
                                    text=text,
                                ),
                            ),
                        ),
                    ),
                ),
            ),
        ),
    )


def _operation(
    *,
    typed_case_inflected: bool,
    legacy_case_inflected: bool,
    source_mentions_case_inflected: bool,
    op_id: str,
) -> LegalOperation:
    old_text = "vereülekandeprotokoll"
    new_text = "transfusiooniprotokoll"
    witness = make_text_rewrite_witness(
        (
            "Sõna asendatakse vastavas käändes."
            if source_mentions_case_inflected
            else "Sõna asendatakse."
        ),
        old_surface=old_text,
        new_surface=new_text,
        case_inflected=typed_case_inflected,
    )
    payload = IRNode(
        kind=IRNodeKind.CONTENT,
        text=new_text,
        attrs={
            "old_text": old_text,
            "rewrite_mode": "replace",
            "all_occurrences": True,
            "case_inflected": legacy_case_inflected,
            "rewrite_witness": witness,
        },
    )
    return LegalOperation(
        op_id=op_id,
        sequence=1,
        action=StructuralAction.TEXT_PATCH,
        target=LegalAddress(path=(
            ("section", "10"),
            ("subsection", "1"),
        )),
        payload=payload,
        source=OperationSource(
            statute_id="ee/case-inflected-rewrite-qualification",
            effective="2023-07-18",
        ),
        text_patch=TextPatchSpec(
            kind=TextPatchKindEnum.REPLACE,
            selector=TextSelector(match_text=old_text),
            replacement=new_text,
        ),
    )


def _target(statute: IRStatute) -> IRNode:
    node = resolve(
        statute.body,
        (("chapter", "3"), ("section", "10"), ("subsection", "1")),
    )
    assert node is not None
    return node


def _assert_unsupported_capture(
    capture: OperationObservationCapture,
    expected_path: tuple[tuple[tuple[str, str], ...], ...],
) -> None:
    expected_codes = {
        OperationAccountCheckCode.ACTION_UNSUPPORTED,
        OperationAccountCheckCode.IDENTITY_UNRESOLVED,
        OperationAccountCheckCode.FOOTPRINT_RECONSTRUCTION_MISMATCH,
        OperationAccountCheckCode.AUDIT_VIOLATION,
    }
    assert capture.check.status is OperationAccountCheckStatus.UNSUPPORTED
    assert {residual.code for residual in capture.check.residuals} == expected_codes
    assert capture.snapshot.observed_paths == expected_path


def _assert_receipt_footprint(receipt: WriteReceipt, operation: LegalOperation) -> None:
    assert receipt.op_id == operation.op_id
    assert receipt.helper == "apply_ee_ops::text_replace::subsection"
    assert receipt.bound_target_path == receipt.landed_primary_path == (
        ("section", "10"),
        ("subsection", "1"),
    )
    assert receipt.replaced_paths == (
        (("chapter", "3"), ("section", "10"), ("subsection", "1")),
    )
    assert receipt.created_paths == ()
    assert receipt.removed_paths == ()
    assert receipt.pre_hashes == receipt.post_hashes == {
        "section:10/subsection:1": "",
    }
    assert receipt.source_anchor is None


def test_typed_case_inflection_disagreement_and_variant_policy_are_observation_only() -> None:
    """The legacy flag can widen a typed false witness on the real apply seam."""
    mixed_text = "vereülekandeprotokoll ja vereülekandeprotokollis."
    base = _synthetic_statute(mixed_text)
    exact = _operation(
        typed_case_inflected=False,
        legacy_case_inflected=False,
        source_mentions_case_inflected=False,
        op_id="ee-case-inflected-rewrite",
    )
    inflected = _operation(
        typed_case_inflected=True,
        legacy_case_inflected=True,
        source_mentions_case_inflected=True,
        op_id="ee-case-inflected-rewrite",
    )
    disagreeing = _operation(
        typed_case_inflected=False,
        legacy_case_inflected=True,
        source_mentions_case_inflected=False,
        op_id="ee-case-inflected-rewrite",
    )
    assert exact.op_id == inflected.op_id == disagreeing.op_id
    assert exact.sequence == inflected.sequence == disagreeing.sequence
    assert exact.action is inflected.action is disagreeing.action
    assert exact.target == inflected.target == disagreeing.target
    assert exact.source == inflected.source == disagreeing.source

    assert exact.payload is not None
    assert inflected.payload is not None
    assert disagreeing.payload is not None
    assert isinstance(disagreeing.payload.attrs["rewrite_witness"], EETextRewriteWitness)
    assert disagreeing.payload.attrs["rewrite_witness"].rewrite.case_inflected is False
    assert exact.payload.attrs["rewrite_witness"].source_text == "Sõna asendatakse."
    assert inflected.payload.attrs["rewrite_witness"].source_text == (
        "Sõna asendatakse vastavas käändes."
    )
    assert disagreeing.payload.attrs["rewrite_witness"].source_text == "Sõna asendatakse."
    exact_meta = read_payload_rewrite_meta(exact.payload)
    inflected_meta = read_payload_rewrite_meta(inflected.payload)
    disagreeing_meta = read_payload_rewrite_meta(disagreeing.payload)
    assert exact_meta.rewrite_witness is not None
    assert inflected_meta.rewrite_witness is not None
    assert disagreeing_meta.rewrite_witness is not None
    assert isinstance(disagreeing_meta.rewrite_witness, EETextRewriteWitness)
    assert exact_meta.rewrite_witness.rewrite.case_inflected is False
    assert inflected_meta.rewrite_witness.rewrite.case_inflected is True
    assert disagreeing_meta.rewrite_witness.rewrite.case_inflected is True
    assert exact_meta.rewrite is not None
    assert inflected_meta.rewrite is not None
    assert disagreeing_meta.rewrite is not None
    assert exact_meta.rewrite.case_inflected is False
    assert inflected_meta.rewrite.case_inflected is True
    assert disagreeing_meta.rewrite.case_inflected is True

    states: list[IRStatute] = []
    receipts: list[WriteReceipt] = []
    for operation in (exact, inflected, disagreeing):
        operation_receipts: list[WriteReceipt] = []
        states.append(apply_ee_ops(base, [operation], write_receipts_out=operation_receipts))
        assert len(operation_receipts) == 1
        _assert_receipt_footprint(operation_receipts[0], operation)
        receipts.append(operation_receipts[0])

    assert _target(states[0]).text == "transfusiooniprotokoll ja vereülekandeprotokollis."
    assert _target(states[1]).text == "transfusiooniprotokoll ja transfusiooniprotokollis."
    assert _target(states[2]).text == _target(states[1]).text

    inflected_only_base = _synthetic_statute("vereülekandeprotokollis.")
    exact_only = _target(apply_ee_ops(inflected_only_base, [exact]))
    disagreeing_only = _target(apply_ee_ops(inflected_only_base, [disagreeing]))
    assert exact_only.text == "vereülekandeprotokollis."
    assert disagreeing_only.text == "transfusiooniprotokollis."

    expected_path = (
        (
            ("lawvm_root", "body"),
            ("chapter", "3"),
            ("section", "10"),
            ("subsection", "1"),
        ),
    )
    captures = (
        capture_operation_observation(exact, base, states[0], receipt=receipts[0]),
        capture_operation_observation(inflected, base, states[1], receipt=receipts[1]),
        capture_operation_observation(disagreeing, base, states[2], receipt=receipts[2]),
        capture_operation_observation(exact, base, states[2], receipt=receipts[2]),
    )
    for capture in captures:
        _assert_unsupported_capture(
            capture,
            expected_path,
        )


@pytest.mark.slow
@pytest.mark.skipif(_archive_path() is None, reason="EE archive unavailable")
def test_real_case_inflected_rewrite_records_typed_witness_and_footprint_gap() -> None:
    """Bank the exact archive operation and its unresolved morphology binding."""
    archive_path = _archive_path()
    assert archive_path is not None
    archive = open_rt_archive(archive_path, readonly=True)
    try:
        result = replay_ee_to_pit(
            "112032019073",
            "2023-07-18",
            archive,
            oracle_id="115072023052",
        )
        assert result.error is None
        sequence_10 = tuple(op for op in result.compiled_ops if op.sequence == 10)
        assert len(sequence_10) == 1
        operation = sequence_10[0]
        assert operation.op_id == "ee-text_replace-section:10/subsection:1-10-ee/115072023051-10"
        assert operation.action is StructuralAction.TEXT_PATCH
        assert operation.target.path == (("section", "10"), ("subsection", "1"))
        assert operation.source is not None
        assert operation.source.statute_id == "ee/115072023051"
        assert operation.source.effective == "2023-07-18"
        assert operation.payload is not None
        assert operation.payload.text == "transfusiooniprotokoll"
        assert operation.payload.attrs["old_text"] == "vereülekandeprotokoll"
        assert operation.payload.attrs["rewrite_mode"] == "replace"
        assert operation.payload.attrs["all_occurrences"] is True
        metadata = read_payload_rewrite_meta(operation.payload)
        assert metadata.rewrite is not None
        assert metadata.rewrite.case_inflected is True
        assert metadata.rewrite.old_surface == "vereülekandeprotokoll"
        assert metadata.rewrite.new_surface == "transfusiooniprotokoll"
        assert metadata.rewrite_witness is not None
        assert metadata.rewrite_witness.rewrite.case_inflected is True
        assert "vastavas käändes" in metadata.rewrite_witness.source_text

        base = parse_ee_statute(
            fetch_rt_xml("112032019073", archive),
            "ee/112032019073",
        )
        prefix_ops = tuple(op for op in result.compiled_ops if op.sequence < 10)
        assert tuple(op.sequence for op in prefix_ops) == tuple(range(1, 10))
        prefix = apply_ee_ops(base, list(prefix_ops))
        before = _target(prefix)
        assert before.text == (
            "Enne vereülekande algust hindab õde patsiendi enesetunnet ja "
            "üldseisundit, fikseerides vereülekandeprotokollis patsiendi "
            "vereülekande-eelse kehatemperatuuri ja arteriaalse vererõhu."
        )

        receipts: list[WriteReceipt] = []
        after = apply_ee_ops(prefix, [operation], write_receipts_out=receipts)
        assert _target(after).text == (
            "Enne vereülekande algust hindab õde patsiendi enesetunnet ja "
            "üldseisundit, fikseerides transfusiooniprotokollis patsiendi "
            "vereülekande-eelse kehatemperatuuri ja arteriaalse vererõhu."
        )
        assert len(receipts) == 1
        receipt = receipts[0]
        _assert_receipt_footprint(receipt, operation)
        _assert_unsupported_capture(
            capture_operation_observation(operation, prefix, after, receipt=receipt),
            (
                (
                    ("lawvm_root", "body"),
                    ("chapter", "3"),
                    ("section", "10"),
                    ("subsection", "1"),
                ),
            ),
        )
    finally:
        archive.close()
