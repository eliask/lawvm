"""Source-coordinate identity and work-binding assessment.

Exercises the substrate source-history waist. Observation-only: a positive
binding assessment never becomes replay permission.
"""

from dataclasses import replace

import pytest

from lawvm.substrate.roots import leaf_hash
from lawvm.substrate.source import Availability, Locator, SourceManifestation, SourceRecord
from lawvm.substrate.source_history import (
    AvailabilityEvent,
    DesignationAction,
    ManifestationDesignationEvent,
    ManifestationObservationEvent,
    SourceAccount,
    SourceCoordinateCrosswalk,
    SourceCoordinateCrosswalkDisposition,
    SourceResidualCode,
    SourceUnitCoordinate,
    SourceUnitRevision,
    SourceWorkBindingAssessment,
    SourceWorkBindingVerdict,
    UnitRevisionDesignationEvent,
    check_source_work_binding_assessment,
)

def _hash(label: str) -> str:
    return leaf_hash("source-work-binding-test", {"label": label})


def source_account_fixture() -> tuple[SourceAccount, SourceUnitCoordinate, SourceUnitRevision]:
    """Minimal designated account with one coordinate and one revision."""
    record = SourceRecord("ee", "keeper", "official_xml", "synthetic-work-binding")
    manifestation = SourceManifestation(
        source_record_id=record.source_record_id(),
        raw_witness_hash=_hash("bytes"),
        media_type="application/xml",
        fetched_at="2026-08-16T00:00:00Z",
        locator=Locator("url", "https://example.test/source-work-binding", 1),
        availability=Availability.AVAILABLE_IN_BUNDLE,
    )
    coordinate = SourceUnitCoordinate(
        source_record_id=record.source_record_id(),
        work_id="ee:one",
        unit_kind="section",
        unit_key="4",
        source_role="enacted",
        topology_path=("chapter:1", "section:4"),
        source_anchor_hash=_hash("anchor"),
    )
    revision = SourceUnitRevision(
        coordinate_id=coordinate.coordinate_id(),
        manifestation_id=manifestation.manifestation_id(),
        extraction_profile_id="ee:xml:v1",
        semantic_text_hash=_hash("text"),
        structure_root=_hash("structure"),
        semantic_metadata_root=_hash("metadata"),
        source_anchor_hash=_hash("revision-anchor"),
    )
    events = (
        ManifestationObservationEvent(1, record.source_record_id(), manifestation.manifestation_id()),
        ManifestationDesignationEvent(
            2,
            "2026-08-16T00:00:00Z",
            "keeper",
            record.source_record_id(),
            DesignationAction.DESIGNATE,
            manifestation.manifestation_id(),
        ),
        UnitRevisionDesignationEvent(
            3,
            "2026-08-16T00:00:00Z",
            "extractor",
            coordinate.coordinate_id(),
            DesignationAction.DESIGNATE,
            revision.revision_id(),
        ),
        AvailabilityEvent(
            4,
            "2026-08-16T00:00:00Z",
            "observer",
            manifestation.manifestation_id(),
            Availability.AVAILABLE_IN_BUNDLE,
        ),
    )
    return (
        SourceAccount(
            records=(record,),
            manifestations=(manifestation,),
            coordinates=(coordinate,),
            revisions=(revision,),
            events=events,
        ),
        coordinate,
        revision,
    )


def test_work_and_role_reclassification_do_not_rekey_coordinate() -> None:
    _account, coordinate, _revision = source_account_fixture()
    reclassified = replace(
        coordinate,
        work_id="ee:two",
        source_role="comparison",
    )

    assert coordinate.coordinate_id() == reclassified.coordinate_id()
    assert "work_id" not in coordinate.identity_body()
    assert "source_role" not in coordinate.identity_body()
    assert coordinate.source_local_topology() == ("chapter:1", "section:4")


def test_source_local_topology_separates_duplicate_labels() -> None:
    _account, coordinate, _revision = source_account_fixture()
    sibling = replace(coordinate, topology_path=("chapter:2", "section:4"))

    assert sibling.coordinate_id() != coordinate.coordinate_id()


def test_legacy_coordinate_id_is_explicitly_crosswalked() -> None:
    _account, coordinate, _revision = source_account_fixture()
    legacy = replace(coordinate, topology_path=(), source_anchor_hash=None)

    assert legacy.identity_mode() == "legacy"
    assert legacy.coordinate_id() == legacy.legacy_coordinate_id()
    assert legacy.coordinate_id() != legacy.canonical_coordinate_id()


def test_supporting_evidence_does_not_rekey_revision() -> None:
    _account, _coordinate, revision = source_account_fixture()
    with_evidence = replace(revision, source_evidence_refs=("review:one",))

    assert with_evidence.revision_id() == revision.revision_id()
    assert with_evidence.to_canonical_dict()["source_evidence_refs"] == ["review:one"]


def test_binding_assessment_closes_over_exact_source_head_and_is_non_authorizing() -> None:
    account, coordinate, revision = source_account_fixture()
    assessment = SourceWorkBindingAssessment(
        revision_id=revision.revision_id(),
        candidate_work_id="ee:one",
        proposition="ee.repeal.target-work",
        source_account_head=account.account_head().source_ledger_head,
        source_account_root=account.account_head().source_account_root,
        policy_id="ee:binding-policy:v1",
        protocol_id="ee:binding-protocol:v1",
        verdict=SourceWorkBindingVerdict.BOUND,
        recorded_at="2026-08-16T00:01:00Z",
        source_evidence_refs=("source-span:4",),
    )

    assert not check_source_work_binding_assessment(account, assessment)
    assert assessment.authorizes_mutation is False
    assert assessment.replay_authorized is False

    crosswalk = SourceCoordinateCrosswalk(
        legacy_coordinate_id=coordinate.legacy_coordinate_id(),
        source_local_coordinate_id=coordinate.coordinate_id(),
        revision_ids=(revision.revision_id(),),
        assessment_ids=(assessment.assessment_id(),),
        disposition=SourceCoordinateCrosswalkDisposition.MAPPED,
        source_evidence_refs=("ee:source:crosswalk",),
    )
    assert crosswalk.crosswalk_id().startswith("sha256:")
    assert crosswalk.legacy_coordinate_id != crosswalk.source_local_coordinate_id


def test_binding_assessment_preserves_stale_and_unknown_residuals() -> None:
    account, _coordinate, revision = source_account_fixture()
    stale = SourceWorkBindingAssessment(
        revision_id=revision.revision_id(),
        candidate_work_id="ee:one",
        proposition="ee.repeal.target-work",
        source_account_head=account.account_head().source_ledger_head - 1,
        source_account_root=_hash("stale-account"),
        policy_id="ee:binding-policy:v1",
        protocol_id="ee:binding-protocol:v1",
        verdict=SourceWorkBindingVerdict.UNRESOLVED,
        recorded_at="2026-08-16T00:01:00Z",
        source_evidence_refs=("source-span:4",),
    )
    unknown = replace(stale, revision_id=_hash("unknown-revision"))

    stale_codes = {item.code for item in check_source_work_binding_assessment(account, stale)}
    unknown_codes = {item.code for item in check_source_work_binding_assessment(account, unknown)}
    assert SourceResidualCode.WORK_BINDING_ACCOUNT_HEAD_MISMATCH in stale_codes
    assert SourceResidualCode.WORK_BINDING_ACCOUNT_ROOT_MISMATCH in stale_codes
    assert SourceResidualCode.WORK_BINDING_REVISION_UNKNOWN in unknown_codes


def test_binding_assessment_rejects_wrong_types() -> None:
    account, _coordinate, _revision = source_account_fixture()
    with pytest.raises(TypeError, match="assessment must be exactly"):
        check_source_work_binding_assessment(account, "not-an-assessment")  # ty: ignore[invalid-argument-type]
