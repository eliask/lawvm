"""Source-binding observations for Estonia amendment operations."""

from __future__ import annotations

import hashlib
import os
from dataclasses import replace
from pathlib import Path

import pytest

from lawvm.core.ir import LegalAddress, LegalOperation, OperationSource, StructuralAction
from lawvm.core.provenance import SourceAnchor
from lawvm.estonia import grafter
from lawvm.estonia.fetch import extract_tekstiliik, open_rt_archive
from lawvm.estonia.replay import observe_ee_source_bindings
from lawvm.estonia.source_binding_observation import (
    EESourceBindingDisposition,
    EESourceBindingObservationError,
    EESourceInstructionFanout,
    EESourceLocatorDisposition,
    EETargetBindingDisposition,
    EERepealSourceBindingInput,
    build_ee_source_binding_observation,
)


def _fixture_input(*, with_anchor: bool = True, target_bound: bool = True) -> EERepealSourceBindingInput:
    clause = b"paragrahv 7 tunnistatakse kehtetuks"
    source_bytes = b"<muutmismarge>" + clause + b";</muutmismarge>"
    anchor = None
    if with_anchor:
        offset = source_bytes.index(clause)
        anchor = SourceAnchor(
            source_artifact_id="ee/fixture",
            byte_offset=offset,
            byte_len=len(clause),
            quote_hash="sha256:" + hashlib.sha256(clause).hexdigest(),
        )
    operation = LegalOperation(
        op_id="ee-repeal-fixture",
        sequence=1,
        action=StructuralAction.REPEAL,
        target=LegalAddress(path=(("section", "7"),)),
        source=OperationSource(
            statute_id="ee/fixture",
            raw_text=clause.decode(),
            source_anchor=anchor,
        ),
        raw_text=clause.decode(),
    )
    return EERepealSourceBindingInput(
        operation=operation,
        source_artifact_id="ee/fixture",
        source_bytes=source_bytes,
        work_id="ee:work:fixture",
        source_instruction_id="ee:instruction:fixture",
        target_binding=(
            EETargetBindingDisposition.BOUND
            if target_bound
            else EETargetBindingDisposition.UNRESOLVED
        ),
        evidence_refs=("fixture:source",),
    )


def test_exact_locator_is_reverified_without_claiming_identity() -> None:
    report = observe_ee_source_bindings(
        (_fixture_input(),), source_witnesses=("fixture:repeal",)
    )
    assert report.disposition is EESourceBindingDisposition.OBSERVED
    assert report.finding_code == "ee_source_binding_observed"
    assert report.stable_locator_count == 1
    row = report.rows[0]
    assert row.locator_disposition is EESourceLocatorDisposition.BOUND
    assert row.source_locator is not None
    assert row.identity_residual.reason_code == "identity_not_computed"
    assert row.replay_authorized is False
    assert report.authorizes_mutation is False


def test_missing_anchor_is_typed_source_locator_residual() -> None:
    report = build_ee_source_binding_observation(
        (_fixture_input(with_anchor=False),), source_witnesses=("fixture:repeal",)
    )
    assert report.disposition is EESourceBindingDisposition.SOURCE_LOCATOR_UNRESOLVED
    assert report.rows[0].source_locator is None
    assert report.rows[0].locator_disposition is EESourceLocatorDisposition.UNRESOLVED


def test_shared_span_is_a_legitimate_instruction_fanout() -> None:
    first = _fixture_input()
    second = replace(
        first,
        operation=replace(first.operation, op_id="ee-repeal-fixture-2", sequence=2),
    )
    report = build_ee_source_binding_observation(
        (first, second), source_witnesses=("fixture:fanout",)
    )
    assert report.disposition is EESourceBindingDisposition.OBSERVED
    assert report.stable_locator_count == 2
    assert len(report.fanouts) == 1
    fanout = report.fanouts[0]
    assert isinstance(fanout, EESourceInstructionFanout)
    assert fanout.operation_ids == ("ee-repeal-fixture", "ee-repeal-fixture-2")
    assert len({row.source_instruction_id for row in report.rows}) == 1


def test_unresolved_target_stays_visible_without_broadening_scope() -> None:
    report = build_ee_source_binding_observation(
        (_fixture_input(target_bound=False),), source_witnesses=("fixture:target",)
    )
    assert report.disposition is EESourceBindingDisposition.TARGET_BINDING_UNRESOLVED
    assert report.target_binding_count == 0


def test_whole_statute_is_not_admitted_as_a_checked_amendment() -> None:
    report = build_ee_source_binding_observation(
        (replace(_fixture_input(), source_role="consolidated_statute"),),
        source_witnesses=("fixture:whole-statute",),
    )
    assert report.disposition is EESourceBindingDisposition.NO_CHECKED_AMENDMENT
    assert len(report.rows) == 1
    assert report.rows[0].source_role == "consolidated_statute"
    assert report.target_binding_count == 0
    assert len(report.fanouts) == 1


def test_source_binding_input_rejects_non_repeal_actions() -> None:
    with pytest.raises(EESourceBindingObservationError, match="REPEAL"):
        EERepealSourceBindingInput(
            operation=replace(_fixture_input().operation, action=StructuralAction.INSERT),
            source_artifact_id="ee/fixture",
            source_bytes=b"fixture",
            work_id="ee:work:fixture",
        )


def test_anchor_hash_mismatch_fails_loud() -> None:
    valid = _fixture_input()
    source = valid.operation.source
    assert source is not None and source.source_anchor is not None
    anchor = source.source_anchor
    invalid_operation = replace(
        valid.operation,
        source=OperationSource(
            statute_id="ee/fixture",
            source_anchor=SourceAnchor(
                source_artifact_id="ee/fixture",
                byte_offset=anchor.byte_offset + 1,
                byte_len=anchor.byte_len,
                quote_hash=anchor.quote_hash,
            ),
        ),
    )
    with pytest.raises(EESourceBindingObservationError, match="quote hash"):
        build_ee_source_binding_observation(
            (replace(valid, operation=invalid_operation),),
            source_witnesses=("fixture:repeal",),
        )


def _archive_path() -> Path | None:
    root = os.environ.get("LAWVM_CANONICAL_DATA_ROOT")
    if not root:
        return None
    candidate = Path(root) / "data" / "ee_riigiteataja.farchive"
    return candidate if candidate.exists() else None


@pytest.mark.skipif(_archive_path() is None, reason="EE archive unavailable")
def test_real_whole_statute_witness_is_not_a_positive_amendment_population() -> None:
    archive_path = _archive_path()
    assert archive_path is not None
    archive = open_rt_archive(archive_path, readonly=True)
    xml = archive.get("https://www.riigiteataja.ee/akt/1001100.xml")
    assert isinstance(xml, bytes)
    assert extract_tekstiliik(xml).endswith("terviktekst")
    operations = tuple(
        operation
        for operation in grafter.parse_ee_amendment_ops(xml, source_id="ee/1001100")
        if operation.action is StructuralAction.REPEAL
    )
    assert len(operations) == 1
    report = build_ee_source_binding_observation(
        tuple(
            EERepealSourceBindingInput(
                operation=operation,
                source_artifact_id="ee/1001100",
                source_bytes=xml,
                work_id="ee:caller-supplied-invalid-whole-statute",
                source_role="consolidated_statute",
                evidence_refs=("archive:ee/1001100",),
            )
            for operation in operations
        ),
        source_witnesses=("archive:ee/1001100",),
    )
    assert report.disposition is EESourceBindingDisposition.NO_CHECKED_AMENDMENT


@pytest.mark.skipif(_archive_path() is None, reason="EE archive unavailable")
def test_real_unresolved_amendment_retain_fanout_without_span_ambiguity() -> None:
    archive_path = _archive_path()
    assert archive_path is not None
    archive = open_rt_archive(archive_path, readonly=True)
    xml = archive.get("https://www.riigiteataja.ee/akt/101022019003.xml")
    assert isinstance(xml, bytes)
    operations = tuple(
        operation
        for operation in grafter.parse_ee_amendment_ops(xml, source_id="ee/101022019003")
        if operation.action is StructuralAction.REPEAL
    )
    assert len(operations) == 2
    assert all(not operation.target.path for operation in operations)
    report = build_ee_source_binding_observation(
        tuple(
            EERepealSourceBindingInput(
                operation=operation,
                source_artifact_id="ee/101022019003",
                source_bytes=xml,
                work_id="ee:caller-supplied-unresolved",
                target_binding=(
                    EETargetBindingDisposition.BOUND
                    if operation.target.path
                    else EETargetBindingDisposition.UNRESOLVED
                ),
                evidence_refs=("archive:ee/101022019003",),
            )
            for operation in operations
        ),
        source_witnesses=("archive:ee/101022019003",),
    )
    assert report.disposition is EESourceBindingDisposition.TARGET_BINDING_UNRESOLVED
    assert report.stable_locator_count == 2
    assert len(report.fanouts) == 1
    assert all(row.source_locator is not None for row in report.rows)
