"""Independent expected-universe checks for the source-account waist."""

from __future__ import annotations

from dataclasses import replace

from lawvm.substrate.roots import leaf_hash
from lawvm.substrate.source import Availability, Locator, SourceManifestation, SourceRecord
from lawvm.substrate.source_account_checker import (
    SourceAccountCheckCode,
    SourceAccountCheckInput,
    SourceAccountCheckStatus,
    SourceAccountExpectedEvent,
    SourceAccountExpectedUniverse,
    check_source_account,
)
from lawvm.substrate.source_history import (
    AvailabilityEvent,
    DesignationAction,
    ManifestationDesignationEvent,
    ManifestationObservationEvent,
    SourceAccount,
    SourceUnitCoordinate,
    SourceUnitRevision,
    UnitRevisionDesignationEvent,
)


def _hash(label: str) -> str:
    return leaf_hash("source-account-checker-test", {"label": label})


def _fixture() -> tuple[SourceAccount, SourceAccountExpectedUniverse]:
    record = SourceRecord("fi", "checker", "official_pdf", "fixture")
    manifestation = SourceManifestation(
        source_record_id=record.source_record_id,
        raw_witness_hash=_hash("bytes"),
        media_type="application/xml",
        fetched_at="2026-01-01T00:00:00Z",
        locator=Locator("url", "https://example.test/fixture", 1),
        availability=Availability.AVAILABLE_IN_BUNDLE,
    )
    coordinate = SourceUnitCoordinate(
        source_record_id=record.source_record_id,
        work_id="work:fixture",
        unit_kind="section",
        unit_key="1",
    )
    revision = SourceUnitRevision(
        coordinate_id=coordinate.coordinate_id,
        manifestation_id=manifestation.manifestation_id,
        extraction_profile_id="profile:v1",
        semantic_text_hash=_hash("text"),
        structure_root=_hash("structure"),
        semantic_metadata_root=_hash("metadata"),
        source_anchor_hash=_hash("anchor"),
    )
    events = (
        ManifestationObservationEvent(1, record.source_record_id, manifestation.manifestation_id),
        ManifestationDesignationEvent(
            2,
            "2026-01-01T00:00:00Z",
            "manifestation-authority",
            record.source_record_id,
            DesignationAction.DESIGNATE,
            manifestation.manifestation_id,
        ),
        UnitRevisionDesignationEvent(
            3,
            "2026-01-01T00:00:00Z",
            "unit-authority",
            coordinate.coordinate_id,
            DesignationAction.DESIGNATE,
            revision.revision_id,
        ),
        AvailabilityEvent(
            4,
            "2026-01-01T00:00:00Z",
            "availability-observer",
            manifestation.manifestation_id,
            Availability.AVAILABLE_IN_BUNDLE,
        ),
    )
    account = SourceAccount(
        records=(record,),
        manifestations=(manifestation,),
        coordinates=(coordinate,),
        revisions=(revision,),
        events=events,
    )
    expected = SourceAccountExpectedUniverse(
        source_record_ids=(record.source_record_id,),
        manifestation_ids=(manifestation.manifestation_id,),
        coordinate_ids=(coordinate.coordinate_id,),
        revision_ids=(revision.revision_id,),
        delta_account_ids=(),
        correction_event_ids=(),
        events=tuple(
            SourceAccountExpectedEvent(event.account_seq, event.event_id) for event in events
        ),
    )
    return account, expected


def test_checker_reconstructs_account_against_external_universe() -> None:
    account, expected = _fixture()
    result = check_source_account(SourceAccountCheckInput(account, expected))

    assert result.status is SourceAccountCheckStatus.VERIFIED
    assert result.valid
    assert result.issues == ()
    assert result.authorizes_mutation is False
    assert result.replay_authorized is False
    assert result.actual_universe_root == result.expected_universe_root


def test_checker_result_commitment_rejects_post_construction_status_tamper() -> None:
    account, expected = _fixture()
    result = check_source_account(SourceAccountCheckInput(account, expected))

    object.__setattr__(result, "status", SourceAccountCheckStatus.MISMATCH)

    assert result.result_root_matches_body() is False
    assert result.valid is False


def test_checker_retains_missing_population_and_root_mismatch() -> None:
    account, expected = _fixture()
    missing = replace(expected, revision_ids=())
    result = check_source_account(SourceAccountCheckInput(account, missing))

    assert result.status is SourceAccountCheckStatus.MISMATCH
    assert result.has_code(SourceAccountCheckCode.ACTUAL_SURPLUS)
    assert result.has_code(SourceAccountCheckCode.ROOT_MISMATCH)


def test_checker_detects_tampered_event_without_using_account_validator() -> None:
    account, expected = _fixture()
    tampered = replace(account.events[0], source_record_id=_hash("other-record"))
    tampered_account = replace(account, events=(tampered, *account.events[1:]))
    result = check_source_account(SourceAccountCheckInput(tampered_account, expected))

    assert result.status is SourceAccountCheckStatus.MISMATCH
    assert result.has_code(SourceAccountCheckCode.EVENT_SEQUENCE)
    assert result.has_code(SourceAccountCheckCode.REFERENCE_CLOSURE)


def test_checker_rejects_sparse_event_ledger_even_when_expected_matches() -> None:
    """A sparse ledger cannot become verified by repeating the same gap."""

    account, expected = _fixture()
    sparse_events = (
        account.events[0],
        *(replace(event, account_seq=event.account_seq + 1) for event in account.events[1:]),
    )
    sparse_account = replace(account, events=sparse_events)
    sparse_expected = replace(
        expected,
        events=tuple(
            SourceAccountExpectedEvent(event.account_seq, event.event_id)
            for event in sparse_events
        ),
    )

    result = check_source_account(SourceAccountCheckInput(sparse_account, sparse_expected))

    assert result.status is SourceAccountCheckStatus.MISMATCH
    assert result.has_code(SourceAccountCheckCode.EVENT_SEQUENCE)
    assert any("not dense" in issue.detail for issue in result.issues)
    assert not result.valid
    assert result.replay_authorized is False
    assert result.authorizes_mutation is False


def test_checker_retains_duplicate_expected_event_identity() -> None:
    account, expected = _fixture()
    duplicate_expected = replace(
        expected,
        events=(
            *expected.events,
            SourceAccountExpectedEvent(5, expected.events[0].event_id),
        ),
    )

    result = check_source_account(
        SourceAccountCheckInput(account, duplicate_expected)
    )

    assert result.status is SourceAccountCheckStatus.UNCHECKABLE
    assert result.has_code(SourceAccountCheckCode.EXPECTED_DUPLICATE)
    assert any("identity is duplicated" in issue.detail for issue in result.issues)


def test_checker_rejects_malformed_primitive_population_as_typed_residual() -> None:
    """A malformed account row must not crash or disappear from checking."""

    account, expected = _fixture()
    malformed = replace(account, records=(object(),), events=(object(),))

    result = check_source_account(SourceAccountCheckInput(malformed, expected))

    assert result.status is SourceAccountCheckStatus.UNSUPPORTED
    assert result.has_code(SourceAccountCheckCode.UNSUPPORTED_ROW)
    assert result.actual_head is None
    assert result.actual_universe_root is None
    assert result.replay_authorized is False
    assert result.authorizes_mutation is False
