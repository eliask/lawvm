"""Production-path tests for the acquisition/source-history crosswalk."""

from __future__ import annotations

from dataclasses import replace
from datetime import datetime, timezone
import hashlib
from typing import cast

import pytest

from lawvm.core.source_document.extraction import (
    SourceManifestation as AcquisitionSourceManifestation,
)
from lawvm.substrate.roots import leaf_hash
from lawvm.substrate.source import (
    Availability,
    Locator,
    SourceManifestation,
    SourceRecord,
)
from lawvm.substrate.source_acquisition_crosswalk import (
    SourceAcquisitionCrosswalkCode,
    SourceAcquisitionCrosswalkError,
    SourceAcquisitionCrosswalkStatus,
    build_source_acquisition_crosswalk,
    check_source_acquisition_crosswalk,
)
from lawvm.substrate.source_history import (
    AvailabilityEvent,
    DesignationAction,
    ManifestationDesignationEvent,
    ManifestationObservationEvent,
    SourceAccount,
    SourceHistoryPolicy,
    SourceHistoryProductionAdapterError,
    SourcePolicyMode,
    SourceUnitCoordinate,
    SourceUnitRevision,
    UnitRevisionDesignationEvent,
    build_source_history_production_adapter_from_acquisition,
)


def _hash(label: str) -> str:
    return leaf_hash("source-acquisition-crosswalk-test", {"label": label})


def _fixture() -> tuple[
    SourceAccount,
    SourceHistoryPolicy,
    SourceRecord,
    AcquisitionSourceManifestation,
    SourceManifestation,
]:
    source_bytes = b"<section>acquisition crosswalk</section>"
    digest = hashlib.sha256(source_bytes).hexdigest()
    source_record = SourceRecord("fi", "keeper", "official_xml", "crosswalk")
    fetched_at = datetime(2026, 1, 1, tzinfo=timezone.utc)
    fetched_text = "2026-01-01T00:00:00Z"
    locator = "https://example.test/crosswalk.xml"
    substrate_manifestation = SourceManifestation(
        source_record_id=source_record.source_record_id,
        raw_witness_hash=f"sha256:{digest}",
        media_type="application/xml",
        fetched_at=fetched_text,
        locator=Locator("url", locator, len(source_bytes)),
        availability=Availability.AVAILABLE_IN_BUNDLE,
    )
    acquisition_manifestation = AcquisitionSourceManifestation(
        artifact_digest=digest,
        source_bytes=source_bytes,
        locator=locator,
        source_role="statute",
        fetched_at=fetched_at,
        media_type="application/xml",
    )
    coordinate = SourceUnitCoordinate(
        source_record_id=source_record.source_record_id,
        work_id="fi:crosswalk",
        unit_kind="section",
        unit_key="1",
    )
    revision = SourceUnitRevision(
        coordinate_id=coordinate.coordinate_id,
        manifestation_id=substrate_manifestation.manifestation_id,
        extraction_profile_id="profile:v1",
        semantic_text_hash=_hash("text"),
        structure_root=_hash("structure"),
        semantic_metadata_root=_hash("metadata"),
        source_anchor_hash=_hash("anchor"),
    )
    events = (
        ManifestationObservationEvent(
            1,
            source_record.source_record_id,
            substrate_manifestation.manifestation_id,
        ),
        ManifestationDesignationEvent(
            2,
            fetched_text,
            "keeper-authority",
            source_record.source_record_id,
            DesignationAction.DESIGNATE,
            substrate_manifestation.manifestation_id,
        ),
        UnitRevisionDesignationEvent(
            3,
            fetched_text,
            "unit-authority",
            coordinate.coordinate_id,
            DesignationAction.DESIGNATE,
            revision.revision_id,
        ),
        AvailabilityEvent(
            4,
            fetched_text,
            "availability-observer",
            substrate_manifestation.manifestation_id,
            Availability.AVAILABLE_IN_BUNDLE,
        ),
    )
    account = SourceAccount(
        records=(source_record,),
        manifestations=(substrate_manifestation,),
        coordinates=(coordinate,),
        revisions=(revision,),
        events=events,
    )
    policy = SourceHistoryPolicy(
        "crosswalk-policy",
        SourcePolicyMode.LATEST_DESIGNATED,
        trusted_manifestation_authorities=("keeper-authority",),
        trusted_unit_authorities=("unit-authority",),
        trusted_availability_observers=("availability-observer",),
    )
    return (
        account,
        policy,
        source_record,
        acquisition_manifestation,
        substrate_manifestation,
    )


def test_exact_crosswalk_binds_existing_typed_manifestations() -> None:
    account, policy, source_record, acquisition, substrate = _fixture()

    checked = check_source_acquisition_crosswalk(source_record, acquisition, substrate)
    assert checked.status is SourceAcquisitionCrosswalkStatus.EXACT
    assert checked.valid
    assert not checked.issues
    crosswalk = build_source_acquisition_crosswalk(source_record, acquisition, substrate)
    assert crosswalk.source_record_id == source_record.source_record_id
    assert crosswalk.manifestation_id == substrate.manifestation_id
    assert crosswalk.observed_byte_digest == substrate.raw_witness_hash
    assert not crosswalk.authorizes_mutation
    assert not crosswalk.replay_authorized

    adapter = build_source_history_production_adapter_from_acquisition(
        account,
        policy,
        source_record=source_record,
        acquisition_manifestation=acquisition,
        substrate_manifestation=substrate,
    )
    assert adapter.acquisition_crosswalk == crosswalk
    assert adapter.to_canonical_dict()["authorizes_mutation"] is False
    assert adapter.to_canonical_dict()["replay_authorized"] is False


def test_production_crosswalk_guard_rejects_tampered_acquisition_bytes() -> None:
    account, policy, source_record, acquisition, substrate = _fixture()
    tampered = replace(acquisition, source_bytes=b"<section>tampered</section>")

    checked = check_source_acquisition_crosswalk(source_record, tampered, substrate)
    assert checked.status is SourceAcquisitionCrosswalkStatus.BLOCKED
    assert SourceAcquisitionCrosswalkCode.BYTE_DIGEST_MISMATCH in {
        issue.code for issue in checked.issues
    }
    forged_positive = replace(
        checked,
        status=SourceAcquisitionCrosswalkStatus.EXACT,
        issues=(),
    )
    assert not forged_positive.valid
    with pytest.raises(SourceAcquisitionCrosswalkError, match="byte_digest_mismatch"):
        build_source_history_production_adapter_from_acquisition(
            account,
            policy,
            source_record=source_record,
            acquisition_manifestation=tampered,
            substrate_manifestation=substrate,
        )


def test_crosswalk_guard_rejects_locator_and_fetch_time_drift() -> None:
    _, _, source_record, acquisition, substrate = _fixture()
    drifted = replace(
        substrate,
        fetched_at="2026-01-02T00:00:00Z",
        locator=Locator("url", "https://example.test/other.xml", len(acquisition.source_bytes)),
    )

    checked = check_source_acquisition_crosswalk(source_record, acquisition, drifted)
    assert checked.status is SourceAcquisitionCrosswalkStatus.BLOCKED
    codes = {issue.code for issue in checked.issues}
    assert SourceAcquisitionCrosswalkCode.LOCATOR_MISMATCH in codes
    assert SourceAcquisitionCrosswalkCode.FETCH_TIME_MISMATCH in codes


def test_crosswalk_checker_retains_typed_input_residual_for_lookalike() -> None:
    _, _, source_record, acquisition, substrate = _fixture()

    lookalike = cast(SourceManifestation, "lookalike")
    checked = check_source_acquisition_crosswalk(source_record, acquisition, lookalike)
    assert checked.status is SourceAcquisitionCrosswalkStatus.BLOCKED
    assert checked.issues[0].code is SourceAcquisitionCrosswalkCode.INPUT_TYPE
    with pytest.raises(SourceAcquisitionCrosswalkError, match="input_type"):
        build_source_acquisition_crosswalk(source_record, acquisition, lookalike)


def test_production_crosswalk_must_close_over_account_population() -> None:
    account, policy, source_record, acquisition, substrate = _fixture()
    foreign_record = SourceRecord("fi", "other-keeper", "official_xml", "crosswalk")
    foreign_manifestation = replace(
        substrate,
        source_record_id=foreign_record.source_record_id,
    )

    with pytest.raises(SourceHistoryProductionAdapterError, match="source record is not retained"):
        build_source_history_production_adapter_from_acquisition(
            account,
            policy,
            source_record=foreign_record,
            acquisition_manifestation=acquisition,
            substrate_manifestation=foreign_manifestation,
        )
