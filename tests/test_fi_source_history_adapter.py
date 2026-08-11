"""Focused SM-H1 tests for the bounded FI historical source witness."""

from __future__ import annotations

import copy
from dataclasses import replace
import hashlib
import os
from pathlib import Path

import pytest

from lawvm.core.ir import LegalOperation
from lawvm.core.operation_calculus import project_operation_identity
from lawvm.core.provenance import SourceAnchor
from lawvm.finland.corpus import get_corpus
from lawvm.finland.helpers import _fi_label_postprocessor
from lawvm.finland.process_pipeline import process_muutoslaki
from lawvm.finland.process_request import ProcessAmendmentRequest
from lawvm.finland.process_result_builder import ProcessAmendmentSinks
from lawvm.finland.source_history_qualification import (
    FI_HISTORICAL_AFFECTED_WORK_ID,
    FI_HISTORICAL_AFFECTING_WORK_ID,
    FiHistoricalCorrectionStatus,
    FiHistoricalCurrentnessStatus,
    FiHistoricalSourceBundle,
    FiHistoricalSourceBundleStatus,
    FiHistoricalSourceInput,
    FiHistoricalSourceOccurrence,
    FiHistoricalSourceResidualCode,
    build_fi_historical_source_bundle,
    build_fi_historical_source_bundle_from_operation,
)
from lawvm.finland.statute import ReplayState, StatuteContext
from lawvm.substrate.source import Availability, SourceRole
from lawvm.substrate.source_history import SourceAccountHead, SourceBundleCheckStatus


def _sha256(value: bytes) -> str:
    return "sha256:" + hashlib.sha256(value).hexdigest()


def _witness() -> tuple[
    tuple[FiHistoricalSourceInput, FiHistoricalSourceInput],
    FiHistoricalSourceOccurrence,
]:
    affecting = b"<act id='2022/526'>muutetaan 1 pykala seuraavasti</act>"
    affected = b"<act id='2021/978'>voimassa oleva 1 pykala</act>"
    quote = b"muutetaan 1 pykala seuraavasti"
    offset = affecting.index(quote)
    anchor = SourceAnchor(
        source_artifact_id=FI_HISTORICAL_AFFECTING_WORK_ID,
        byte_offset=offset,
        byte_len=len(quote),
        quote_hash=_sha256(quote),
    )
    inputs = (
        FiHistoricalSourceInput(
            work_id=FI_HISTORICAL_AFFECTING_WORK_ID,
            source_role=SourceRole.AMENDMENT,
            raw_bytes=affecting,
            locator="finlex://source/2022/526",
            fetched_at="2026-08-11T00:00:00Z",
        ),
        FiHistoricalSourceInput(
            work_id=FI_HISTORICAL_AFFECTED_WORK_ID,
            source_role=SourceRole.ENACTED,
            raw_bytes=affected,
            locator="finlex://source/2021/978",
            fetched_at="2026-08-11T00:00:00Z",
        ),
    )
    return inputs, FiHistoricalSourceOccurrence("occurrence-real", "effect-real", anchor)


def _build(
    inputs: tuple[FiHistoricalSourceInput, ...] | list[FiHistoricalSourceInput],
    occurrence: FiHistoricalSourceOccurrence | None,
    declared_source_account_head: SourceAccountHead | None = None,
) -> FiHistoricalSourceBundle:
    return build_fi_historical_source_bundle(
        inputs,
        occurrence=occurrence,
        declared_source_account_head=declared_source_account_head,
    )


def _codes(bundle: FiHistoricalSourceBundle) -> set[FiHistoricalSourceResidualCode]:
    return {item.code for item in bundle.residuals}


def test_fi_historical_bundle_binds_typed_account_and_crosswalk() -> None:
    inputs, occurrence = _witness()
    bundle = _build(inputs, occurrence)

    assert bundle.status is FiHistoricalSourceBundleStatus.CHECKED_HISTORICAL
    assert bundle.valid
    assert bundle.account_head == 2
    assert bundle.source_history_account is not None
    assert bundle.source_history_account.valid
    assert bundle.source_account is not None
    assert not bundle.source_account.validate()
    assert bundle.source_account_head == bundle.source_account.account_head
    assert bundle.account_check is not None and bundle.account_check.valid
    assert bundle.selection is not None
    assert bundle.historical_bundle is not None
    assert bundle.historical_check is not None
    assert bundle.historical_check.status is SourceBundleCheckStatus.CHECKABLE
    assert bundle.production_adapter is not None

    crosswalk = bundle.occurrence_crosswalk
    assert crosswalk is not None
    assert crosswalk.occurrence_id == occurrence.occurrence_id
    assert crosswalk.effect_id == occurrence.effect_id
    assert crosswalk.source_artifact_id == FI_HISTORICAL_AFFECTING_WORK_ID
    assert crosswalk.manifestation_id == bundle.observations[0].manifestation_id
    assert occurrence.source_anchor is not None
    assert crosswalk.quote_hash == occurrence.source_anchor.quote_hash
    assert crosswalk.source_anchor is occurrence.source_anchor
    assert {
        item.code for item in bundle.residuals if item.blocking
    } == set()
    assert _codes(bundle) == {
        FiHistoricalSourceResidualCode.CURRENTNESS_NOT_COMPUTED,
        FiHistoricalSourceResidualCode.CORRECTION_NOT_COMPUTED,
    }
    assert bundle.currentness is FiHistoricalCurrentnessStatus.NOT_COMPUTED
    assert bundle.correction_semantics is FiHistoricalCorrectionStatus.NOT_COMPUTED
    assert not bundle.authorizes_mutation
    assert not bundle.replay_authorized
    assert not bundle.grants_execution_permit
    assert "muutetaan 1 pykala" not in str(bundle.to_canonical_dict())


def test_fi_historical_bundle_byte_mutation_is_blocked() -> None:
    inputs, occurrence = _witness()
    assert inputs[0].raw_bytes is not None
    mutated = replace(
        inputs[0],
        raw_bytes=inputs[0].raw_bytes.replace(b"seuraavasti", b"seuraavaan"),
        raw_witness_hash=inputs[0].observed_raw_witness_hash,
    )
    bundle = _build((mutated, inputs[1]), occurrence)

    assert bundle.status is FiHistoricalSourceBundleStatus.BLOCKED
    assert {
        FiHistoricalSourceResidualCode.BYTE_DIGEST_MISMATCH,
        FiHistoricalSourceResidualCode.ANCHOR_QUOTE_MISMATCH,
    } <= _codes(bundle)
    assert not bundle.valid


def test_fi_historical_bundle_role_swap_is_blocked() -> None:
    inputs, occurrence = _witness()
    swapped = (
        replace(inputs[0], source_role=SourceRole.ENACTED),
        replace(inputs[1], source_role=SourceRole.AMENDMENT),
    )
    bundle = _build(swapped, occurrence)

    assert bundle.status is FiHistoricalSourceBundleStatus.BLOCKED
    assert _codes(bundle) >= {FiHistoricalSourceResidualCode.ROLE_MISMATCH}
    assert bundle.source_account is not None
    assert len(bundle.source_account.records) == 2


def test_fi_historical_bundle_missing_role_is_typed_and_blocked() -> None:
    inputs, occurrence = _witness()
    missing = replace(inputs[0], source_role=None)
    bundle = _build((missing, inputs[1]), occurrence)

    assert bundle.status is FiHistoricalSourceBundleStatus.BLOCKED
    assert FiHistoricalSourceResidualCode.ROLE_MISSING in _codes(bundle)
    assert bundle.source_account is None


def test_fi_historical_bundle_duplicate_observation_is_not_deduplicated() -> None:
    inputs, occurrence = _witness()
    bundle = _build((*inputs, inputs[0]), occurrence)

    assert bundle.status is FiHistoricalSourceBundleStatus.BLOCKED
    assert FiHistoricalSourceResidualCode.DUPLICATE_OBSERVATION in _codes(bundle)
    assert FiHistoricalSourceResidualCode.INPUT_COUNT in _codes(bundle)


def test_fi_historical_bundle_same_bytes_two_observations_remains_blocked() -> None:
    inputs, occurrence = _witness()
    same_bytes = replace(inputs[1], raw_bytes=inputs[0].raw_bytes)
    bundle = _build((inputs[0], same_bytes), occurrence)

    assert bundle.status is FiHistoricalSourceBundleStatus.BLOCKED
    assert FiHistoricalSourceResidualCode.SAME_BYTES_TWO_OBSERVATIONS in _codes(bundle)
    assert bundle.source_account is not None
    assert len(bundle.source_account.records) == 2
    assert bundle.observations[0].source_record_id != bundle.observations[1].source_record_id


def test_fi_historical_bundle_unavailable_bytes_stays_explicitly_uncheckable() -> None:
    inputs, occurrence = _witness()
    unavailable = replace(
        inputs[0],
        raw_bytes=None,
        raw_witness_hash=inputs[0].observed_raw_witness_hash,
        availability=Availability.DIGEST_ONLY,
    )
    bundle = _build((unavailable, inputs[1]), occurrence)

    assert bundle.status is FiHistoricalSourceBundleStatus.UNCHECKABLE
    assert FiHistoricalSourceResidualCode.BYTES_UNAVAILABLE in _codes(bundle)
    assert bundle.selection is not None
    assert bundle.selection.status.value == "uncheckable"
    assert bundle.historical_bundle is None
    assert bundle.occurrence_crosswalk is None


def test_fi_historical_bundle_permutation_is_deterministic() -> None:
    inputs, occurrence = _witness()
    left = _build(inputs, occurrence)
    right = _build(tuple(reversed(inputs)), occurrence)

    assert left.bundle_id == right.bundle_id
    assert left.to_canonical_dict() == right.to_canonical_dict()


def test_fi_historical_bundle_forged_head_is_blocked() -> None:
    inputs, occurrence = _witness()
    valid = _build(inputs, occurrence)
    assert valid.source_account_head is not None
    forged = replace(
        valid.source_account_head,
        source_account_root="sha256:" + "0" * 64,
    )
    bundle = _build(inputs, occurrence, declared_source_account_head=forged)

    assert bundle.status is FiHistoricalSourceBundleStatus.BLOCKED
    assert FiHistoricalSourceResidualCode.FORGED_HEAD in _codes(bundle)
    assert not bundle.valid


def _farchive_available() -> bool:
    configured = os.environ.get("LAWVM_FARCHIVE_DB")
    return Path(configured).exists() if configured else Path("data/finlex.farchive").exists()


@pytest.mark.skipif(
    not _farchive_available(),
    reason="data/finlex.farchive not present; skipping real FI source-anchor witness",
)
def test_real_fi_source_anchor_path_binds_historical_bundle() -> None:
    """The exact production parse anchor is the historical crosswalk witness."""

    parent_id = FI_HISTORICAL_AFFECTED_WORK_ID
    amendment_id = FI_HISTORICAL_AFFECTING_WORK_ID
    corpus = get_corpus()
    parent_xml = corpus.read_source(parent_id)
    amendment_xml = corpus.read_source(amendment_id)
    assert parent_xml is not None
    assert amendment_xml is not None

    context = StatuteContext.from_xml(parent_xml, _fi_label_postprocessor)
    operations: list[LegalOperation] = []
    process_muutoslaki(
        ProcessAmendmentRequest(
            amendment_id=amendment_id,
            state=ReplayState(ir=copy.deepcopy(context.base_ir)),
            ctx=context,
            replay_mode="legal_pit",
            parent_id=parent_id,
            corpus=corpus,
        ),
        ProcessAmendmentSinks(lo_ops_out=operations),
    )
    operation = next(
        item
        for item in operations
        if item.source is not None and item.source.source_anchor is not None
    )
    projection = project_operation_identity(operation)
    bundle = build_fi_historical_source_bundle_from_operation(
        affecting_bytes=amendment_xml,
        affected_bytes=parent_xml,
        operation=operation,
        affecting_locator="finlex://sd/2022/526/fin/main.xml",
        affected_locator="finlex://sd/2021/978/fin/main.xml",
        affecting_fetched_at="2026-08-11T00:00:00Z",
        affected_fetched_at="2026-08-11T00:00:00Z",
    )

    assert projection.occurrence_id
    assert projection.effect_id
    assert bundle.valid
    assert [item.work_id for item in bundle.observations] == [
        amendment_id,
        parent_id,
    ]
    assert [item.source_role for item in bundle.observations] == [
        SourceRole.AMENDMENT.value,
        SourceRole.ENACTED.value,
    ]
    assert len({item.manifestation_id for item in bundle.observations}) == 2
    assert bundle.occurrence_crosswalk is not None
    crosswalk = bundle.occurrence_crosswalk
    assert crosswalk.occurrence_id == projection.occurrence_id
    assert crosswalk.effect_id == projection.effect_id
    assert crosswalk.source_artifact_id == amendment_id
    assert crosswalk.manifestation_id == bundle.observations[0].manifestation_id
    quoted = amendment_xml[
        crosswalk.byte_offset : crosswalk.byte_offset + crosswalk.byte_len
    ]
    assert quoted
    assert crosswalk.quote_hash == _sha256(quoted)
    assert crosswalk.quote_hash == crosswalk.source_anchor.quote_hash
