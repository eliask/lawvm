from __future__ import annotations

from pathlib import Path

from lawvm.poland.inventory import (
    PolandInventoryStatus,
    PolandMetadataArtifact,
    inventory_poland_metadata,
)


_FIXTURE = Path("tests/fixtures/poland/eli_detail_2020_1280.json")


def test_poland_inventory_conserves_accepted_and_rejected_metadata_rows() -> None:
    valid = _FIXTURE.read_bytes()
    invalid = b'{"publisher":"DU","year":2020}'
    report = inventory_poland_metadata(
        (
            PolandMetadataArtifact(
                artifact_id="DU/2020/1280",
                locator="https://api.sejm.gov.pl/eli/acts/DU/2020/1280",
                payload=valid,
            ),
            PolandMetadataArtifact(
                artifact_id="broken-metadata",
                locator="fixture://poland/broken-metadata",
                payload=invalid,
            ),
        )
    )

    assert len(report.rows) == 2
    assert [row.status for row in report.rows] == [
        PolandInventoryStatus.ACCEPTED_METADATA,
        PolandInventoryStatus.REJECTED_METADATA,
    ]
    assert len(report.accepted_rows) == 1
    assert len(report.rejected_rows) == 1
    assert len(report.findings) == 1
    assert report.findings[0].rule_id == "POLAND.METADATA_REQUIRED_INTEGER"
    assert report.summary()["claim_flags"] == {
        "replay_claims": False,
        "canonical_effect_claims": False,
        "dry_run_claims": False,
        "agreement_claims": False,
    }
    assert report.rejected_rows[0].source_witness.metadata["replay_authorized"] is False


def test_poland_inventory_does_not_drop_duplicate_artifact_inputs() -> None:
    valid = _FIXTURE.read_bytes()
    artifact = PolandMetadataArtifact(
        artifact_id="DU/2020/1280",
        locator="fixture://poland/metadata",
        payload=valid,
    )

    report = inventory_poland_metadata((artifact, artifact))

    assert len(report.rows) == 2
    assert len(report.findings) == 1
    assert report.rejected_rows[0].status is PolandInventoryStatus.REJECTED_METADATA
    assert report.findings[0].rule_id == "POLAND.INVENTORY_DUPLICATE_ARTIFACT"


def test_poland_inventory_finding_keeps_bounded_bad_source_snippet() -> None:
    report = inventory_poland_metadata(
        (
            PolandMetadataArtifact(
                artifact_id="bad-json",
                locator="fixture://poland/bad-json",
                payload=b"{" + b"x" * 1000,
            ),
        )
    )

    assert len(report.findings) == 1
    assert len(report.findings[0].snippet) <= 400
    assert report.findings[0].snippet
