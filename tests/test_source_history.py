"""Focused source-history account tests.

These tests stay on the source/evidence plane: no replay operation is built and
no source-history object is treated as mutation authority.
"""

from dataclasses import replace
from typing import cast

import pytest

from lawvm.substrate.roots import leaf_hash
from lawvm.substrate.source import (
    Availability,
    ExtractionCorrectionAssertion,
    KeeperCorrectionEvent,
    LegalEffect,
    Locator,
    OfficialCorrigendumEvent,
    SourceManifestation,
    SourceRecord,
)
from lawvm.substrate.source_history import (
    AvailabilityEvent,
    ArtifactStage,
    DesignationAction,
    DependencyDimension,
    EventEnvelope,
    RebuildAction,
    ManifestationDesignationEvent,
    ManifestationObservationEvent,
    PinnedSelection,
    RevisionMembership,
    SourceAccount,
    SourceCorrectionEvent,
    SourceCorrectionRecord,
    SourceCorrectionClosure,
    SourceAvailabilityStatus,
    SourceBundleCheckStatus,
    SourceCurrentnessStatus,
    SourceHistoryAccount,
    SourceHistoryProductionAdapterError,
    SourceHistoricalStatus,
    SourceHistoryPolicy,
    SourceMembership,
    SourcePolicyMode,
    SourceResidualCode,
    SourceSelectionStatus,
    SourceDependency,
    SourceDerivedArtifact,
    SourceRecomputeClass,
    SourceDeltaStatus,
    SourceUnitCoordinate,
    SourceUnitDeltaAccount,
    SourceUnitRevision,
    UnitCorrespondence,
    UnitDeltaRelation,
    UnitRevisionDesignationEvent,
    assess_source_correction,
    assess_source_delta,
    build_source_history_production_adapter,
    check_bundle,
    check_source_correction_closure,
    compare_bundle_currentness,
    compute_source_invalidation_plan,
    check_unit_delta_account,
    compare_source_currentness,
    derive_source_history_root,
    derive_source_account_head,
    verify_source_account_head,
    freeze_bundle,
    select_sources,
    source_change_from_delta,
)

def _event(sequence: int, *, subject: str = "record-1", payload: str = "v1", predecessor: str | None = None) -> EventEnvelope:
    return EventEnvelope.create(
        sequence=sequence,
        kind="observation",
        subject_id=subject,
        payload=payload,
        predecessor=predecessor,
    )


def test_event_account_is_ordered_and_tamper_evident() -> None:
    first = _event(1)
    second = _event(2, payload="v2", predecessor=first.event_id)
    account = SourceHistoryAccount(
        events=(first, second),
        head_root=derive_source_history_root((first, second)),
    )
    assert account.valid()
    assert all(not event.authorizes_mutation and not event.replay_authorized for event in account.events)

    reordered = SourceHistoryAccount(
        events=(second, first),
        head_root=derive_source_history_root((first, second)),
    )
    assert SourceResidualCode.EVENT_ORDER in {item.code for item in reordered.residuals}

    tampered = SourceHistoryAccount(
        events=(replace(first, payload="tampered"), second),
        head_root=account.head_root,
    )
    assert SourceResidualCode.EVENT_ID_MISMATCH in {item.code for item in tampered.residuals}

    wrong_head = SourceHistoryAccount(events=(first, second), head_root=leaf_hash("wrong", {}))
    assert SourceResidualCode.HEAD_ROOT_MISMATCH in {item.code for item in wrong_head.residuals}


def test_event_account_rejects_duplicate_and_gap_sequences() -> None:
    first = _event(1)
    duplicate = _event(1, payload="other")
    duplicate_account = SourceHistoryAccount(events=(first, duplicate))
    duplicate_codes = {item.code for item in duplicate_account.residuals}
    assert SourceResidualCode.DUPLICATE_SEQUENCE in duplicate_codes

    gap_account = SourceHistoryAccount(events=(first, _event(3, payload="v3")))
    assert SourceResidualCode.NON_DENSE_SEQUENCE in {item.code for item in gap_account.residuals}

    unknown_predecessor = SourceHistoryAccount(events=(_event(1, predecessor="missing"),))
    assert SourceResidualCode.UNKNOWN_EVENT_REFERENCE in {item.code for item in unknown_predecessor.residuals}


def _id(label: str) -> str:
    return leaf_hash("source-history-test", {"label": label})


@pytest.mark.parametrize(
    ("relation", "old_ids", "new_ids"),
    [
        (UnitDeltaRelation.EQUIVALENT, ("old",), ("new",)),
        (UnitDeltaRelation.REPLACED, ("old",), ("new",)),
        (UnitDeltaRelation.INSERTED, (), ("new",)),
        (UnitDeltaRelation.DELETED, ("old",), ()),
        (UnitDeltaRelation.SPLIT, ("old",), ("new-a", "new-b")),
        (UnitDeltaRelation.MERGED, ("old-a", "old-b"), ("new",)),
        (UnitDeltaRelation.UNCLASSIFIED, ("old",), ("new",)),
    ],
)
def test_total_delta_accounts_cover_all_seven_relations(
    relation: UnitDeltaRelation,
    old_ids: tuple[str, ...],
    new_ids: tuple[str, ...],
) -> None:
    old = tuple(_id(value) for value in old_ids)
    new = tuple(_id(value) for value in new_ids)
    correspondence = UnitCorrespondence(
        relation=relation,
        old_revision_ids=old,
        new_revision_ids=new,
        rationale_code="synthetic-test",
    )
    account = SourceUnitDeltaAccount(
        source_record_id=_id("record"),
        from_manifestation_id=_id("from"),
        to_manifestation_id=_id("to"),
        old_revision_ids=old,
        new_revision_ids=new,
        correspondences=(correspondence,),
    )
    residual_codes = {item.code for item in check_unit_delta_account(account)}
    if relation is UnitDeltaRelation.UNCLASSIFIED:
        assert SourceResidualCode.UNCLASSIFIED_DELTA in residual_codes
    else:
        assert not residual_codes


def _source_fixture(*, availability: Availability = Availability.AVAILABLE_IN_BUNDLE) -> tuple[SourceAccount, SourceRecord, SourceManifestation, SourceUnitCoordinate, SourceUnitRevision]:
    record = SourceRecord("fi", "keeper", "official_pdf", "fixture")
    manifestation = SourceManifestation(
        source_record_id=record.source_record_id(),
        raw_witness_hash=_id("bytes"),
        media_type="application/xml",
        fetched_at="2026-01-01T00:00:00Z",
        locator=Locator("url", "https://example.test/fixture", 1),
        availability=availability,
    )
    coordinate = SourceUnitCoordinate(
        source_record_id=record.source_record_id(),
        work_id="work:fixture",
        unit_kind="section",
        unit_key="1",
    )
    revision = SourceUnitRevision(
        coordinate_id=coordinate.coordinate_id(),
        manifestation_id=manifestation.manifestation_id(),
        extraction_profile_id="profile:v1",
        semantic_text_hash=_id("text"),
        structure_root=_id("structure"),
        semantic_metadata_root=_id("metadata"),
        source_anchor_hash=_id("anchor"),
    )
    events = (
        ManifestationObservationEvent(1, record.source_record_id(), manifestation.manifestation_id()),
        ManifestationDesignationEvent(
            2,
            "2026-01-01T00:00:00Z",
            "manifestation-authority",
            record.source_record_id(),
            DesignationAction.DESIGNATE,
            manifestation.manifestation_id(),
        ),
        UnitRevisionDesignationEvent(
            3,
            "2026-01-01T00:00:00Z",
            "unit-authority",
            coordinate.coordinate_id(),
            DesignationAction.DESIGNATE,
            revision.revision_id(),
        ),
        AvailabilityEvent(
            4,
            "2026-01-01T00:00:00Z",
            "availability-observer",
            manifestation.manifestation_id(),
            availability,
        ),
    )
    account = SourceAccount(
        records=(record,),
        manifestations=(manifestation,),
        coordinates=(coordinate,),
        revisions=(revision,),
        events=events,
    )
    return account, record, manifestation, coordinate, revision


def test_pinned_latest_missing_bytes_and_aba_history() -> None:
    account, record, manifestation, coordinate, revision = _source_fixture()
    latest_policy = SourceHistoryPolicy(
        "latest-policy",
        SourcePolicyMode.LATEST_DESIGNATED,
        trusted_manifestation_authorities=("manifestation-authority",),
        trusted_unit_authorities=("unit-authority",),
        trusted_availability_observers=("availability-observer",),
    )
    latest = select_sources(account, latest_policy)
    assert latest.status is SourceSelectionStatus.SELECTED
    assert latest.availability is SourceAvailabilityStatus.AVAILABLE
    assert latest.historical().value == "checkable"
    assert latest.currentness() is SourceCurrentnessStatus.EXACT_CURRENT

    pinned_policy = SourceHistoryPolicy("pinned-policy", SourcePolicyMode.PINNED)
    pinned = select_sources(
        account,
        pinned_policy,
        pinned=PinnedSelection(
            manifestations=(SourceMembership(record.source_record_id(), manifestation.manifestation_id()),),
            revisions=(RevisionMembership(coordinate.coordinate_id(), revision.revision_id()),),
        ),
    )
    assert pinned.status is SourceSelectionStatus.SELECTED

    advanced = SourceAccount(
        records=account.records,
        manifestations=account.manifestations,
        coordinates=account.coordinates,
        revisions=account.revisions,
        events=account.events
        + (
            AvailabilityEvent(
                5,
                "2026-01-02T00:00:00Z",
                "availability-observer",
                manifestation.manifestation_id(),
                Availability.AVAILABLE_IN_BUNDLE,
            ),
        ),
    )
    historical = select_sources(account, latest_policy)
    current = select_sources(advanced, latest_policy)
    currentness = compare_source_currentness(historical, current)
    assert currentness.status is SourceCurrentnessStatus.MEMBERSHIP_EQUIVALENT_HISTORY_ADVANCED

    missing_account, *_ = _source_fixture(availability=Availability.DIGEST_ONLY)
    missing = select_sources(missing_account, latest_policy)
    assert missing.status is SourceSelectionStatus.UNCHECKABLE
    assert missing.availability is SourceAvailabilityStatus.MISSING_BYTES
    assert SourceResidualCode.MISSING_BYTES in {item.code for item in missing.residuals}


def test_source_account_prefix_head_excludes_future_population_rows() -> None:
    account, _, _, _ = _correction_vertical_fixture()

    prefix = derive_source_account_head(account, up_to=3)
    full = account.account_head()

    assert prefix.source_ledger_head == 3
    assert prefix.manifestation_root != full.manifestation_root
    assert prefix.revision_root != full.revision_root
    assert prefix.delta_root != full.delta_root
    assert prefix.correction_root != full.correction_root
    assert verify_source_account_head(account, prefix, up_to=3)
    assert not verify_source_account_head(account, full, up_to=3)

    # The prefix root is independent of future immutable rows carried by the
    # producer account; only events at or before the requested head introduce
    # those rows into the historical commitment.
    truncated = replace(
        account,
        manifestations=account.manifestations[:1],
        revisions=account.revisions[:1],
        delta_accounts=(),
        corrections=(),
        events=account.events[:3],
    )
    assert prefix == truncated.account_head()


def test_source_account_head_commits_record_and_coordinate_populations() -> None:
    account, _policy, _delta, _correction = _correction_vertical_fixture()
    extra_record = SourceRecord("fi", "another-keeper", "official_xml", "vertical")
    extra_coordinate = SourceUnitCoordinate(
        source_record_id=extra_record.source_record_id(),
        work_id="fi:vertical",
        unit_kind="section",
        unit_key="2",
    )
    expanded = replace(
        account,
        records=(*account.records, extra_record),
        coordinates=(*account.coordinates, extra_coordinate),
    )

    assert expanded.account_head().source_record_root != account.account_head().source_record_root
    assert expanded.account_head().coordinate_root != account.account_head().coordinate_root
    # The existing event/manifestation/revision populations are unchanged;
    # the new roots specifically close the previously omitted source rows.
    assert expanded.account_head().manifestation_root == account.account_head().manifestation_root
    assert expanded.account_head().revision_root == account.account_head().revision_root


def test_historical_selection_excludes_future_source_population() -> None:
    account, policy, _delta, _correction = _correction_vertical_fixture()
    future_record = SourceRecord("fi", "future-keeper", "official_xml", "future")
    future_manifestation = SourceManifestation(
        source_record_id=future_record.source_record_id(),
        raw_witness_hash=_id("future-bytes"),
        media_type="application/xml",
        fetched_at="2026-01-03T00:08:00Z",
        locator=Locator("url", "https://example.test/vertical/future", 12),
        availability=Availability.AVAILABLE_IN_BUNDLE,
    )
    future_coordinate = SourceUnitCoordinate(
        source_record_id=future_record.source_record_id(),
        work_id="fi:vertical-future",
        unit_kind="section",
        unit_key="1",
    )
    future_revision = SourceUnitRevision(
        coordinate_id=future_coordinate.coordinate_id(),
        manifestation_id=future_manifestation.manifestation_id(),
        extraction_profile_id="profile:v1",
        semantic_text_hash=_id("future-text"),
        structure_root=_id("future-structure"),
        semantic_metadata_root=_id("future-meta"),
        source_anchor_hash=_id("future-anchor"),
    )
    future_events = (
        ManifestationDesignationEvent(
            8,
            "2026-01-03T00:08:00Z",
            "keeper-authority",
            future_record.source_record_id(),
            DesignationAction.DESIGNATE,
            future_manifestation.manifestation_id(),
        ),
        UnitRevisionDesignationEvent(
            9,
            "2026-01-03T00:09:00Z",
            "unit-authority",
            future_coordinate.coordinate_id(),
            DesignationAction.DESIGNATE,
            future_revision.revision_id(),
        ),
        AvailabilityEvent(
            10,
            "2026-01-03T00:10:00Z",
            "archive",
            future_manifestation.manifestation_id(),
            Availability.AVAILABLE_IN_BUNDLE,
        ),
    )
    expanded = replace(
        account,
        records=(*account.records, future_record),
        manifestations=(*account.manifestations, future_manifestation),
        coordinates=(*account.coordinates, future_coordinate),
        revisions=(*account.revisions, future_revision),
        events=(*account.events, *future_events),
    )

    historical = select_sources(expanded, policy, account_head=7)

    assert historical.status is SourceSelectionStatus.SELECTED
    assert historical.source_account_head.source_ledger_head == 7
    assert tuple(item.source_record_id for item in historical.manifestations) == (
        account.records[0].source_record_id(),
    )


def test_bundle_checker_rejects_forged_source_account_head() -> None:
    account, policy, _delta, _correction = _correction_vertical_fixture()
    selected = select_sources(account, policy)
    bundle = freeze_bundle(
        selected,
        corpus_version="fi:vertical:forged-head",
        checkable_under_policy=policy,
    )
    forged_head = replace(bundle.source_account_head, event_root=_id("forged-head"))
    forged_bundle = replace(bundle, source_account_head=forged_head)

    checked = check_bundle(account, forged_bundle, policy)

    assert checked.status is SourceBundleCheckStatus.INVALID
    assert SourceResidualCode.BUNDLE_HEAD_MISMATCH in checked.reason_codes


def test_source_account_validation_closes_manifestation_supersession() -> None:
    account, _policy, _delta, _correction = _correction_vertical_fixture()
    supersession = replace(
        account.manifestations[1],
        supersedes_manifestation_id=_id("missing-superseded"),
    )
    tampered = replace(account, manifestations=(account.manifestations[0], supersession))

    residual_codes = {item.code for item in tampered.validate()}

    assert SourceResidualCode.SUPERSESSION_REFERENCE_MISSING in residual_codes


def _correction_vertical_fixture(
    *,
    extraction_revision: bool = False,
    include_correction: bool = True,
) -> tuple[SourceAccount, SourceHistoryPolicy, SourceUnitDeltaAccount, SourceCorrectionRecord | None]:
    """Build a source-only vertical from concrete substrate correction objects."""
    record = SourceRecord("fi", "keeper", "official_xml", "vertical")
    m0 = SourceManifestation(
        source_record_id=record.source_record_id(),
        raw_witness_hash=_id("vertical-bytes-0"),
        media_type="application/xml",
        fetched_at="2026-01-01T00:00:00Z",
        locator=Locator("url", "https://example.test/vertical/v0", 10),
        availability=Availability.AVAILABLE_IN_BUNDLE,
    )
    m1 = m0 if extraction_revision else SourceManifestation(
        source_record_id=record.source_record_id(),
        raw_witness_hash=_id("vertical-bytes-1"),
        media_type="application/xml",
        fetched_at="2026-01-02T00:00:00Z",
        locator=Locator("url", "https://example.test/vertical/v1", 11),
        availability=Availability.AVAILABLE_IN_BUNDLE,
    )
    coordinate = SourceUnitCoordinate(
        source_record_id=record.source_record_id(),
        work_id="fi:vertical",
        unit_kind="section",
        unit_key="1",
    )
    old = SourceUnitRevision(
        coordinate_id=coordinate.coordinate_id(),
        manifestation_id=m0.manifestation_id(),
        extraction_profile_id="profile:v1",
        semantic_text_hash=_id("vertical-old-text"),
        structure_root=_id("vertical-old-structure"),
        semantic_metadata_root=_id("vertical-old-meta"),
        source_anchor_hash=_id("vertical-anchor"),
    )
    new = SourceUnitRevision(
        coordinate_id=coordinate.coordinate_id(),
        manifestation_id=m1.manifestation_id(),
        extraction_profile_id="profile:reviewed" if extraction_revision else "profile:v1",
        semantic_text_hash=_id("vertical-new-text"),
        structure_root=_id("vertical-new-structure"),
        semantic_metadata_root=_id("vertical-new-meta"),
        source_anchor_hash=_id("vertical-anchor"),
        extraction_basis="reviewed_reconstruction" if extraction_revision else "deterministic_extraction",
    )
    delta = SourceUnitDeltaAccount(
        source_record_id=record.source_record_id(),
        from_manifestation_id=m0.manifestation_id(),
        to_manifestation_id=m1.manifestation_id(),
        old_revision_ids=(old.revision_id(),),
        new_revision_ids=(new.revision_id(),),
        correspondences=(
            UnitCorrespondence(
                UnitDeltaRelation.REPLACED,
                (old.revision_id(),),
                (new.revision_id(),),
                "reviewed_source_correction",
            ),
        ),
    )
    substrate_correction = (
        ExtractionCorrectionAssertion(
            manifestation_id=m0.manifestation_id(),
            old_source_unit_id=old.revision_id(),
            new_source_unit_id=new.revision_id(),
            reason="reviewed extraction correction",
            legal_effect=LegalEffect.EVIDENCE_ONLY,
            asserted_under_review=True,
        )
        if extraction_revision
        else KeeperCorrectionEvent(
            source_record_id=record.source_record_id(),
            old_manifestation_id=m0.manifestation_id(),
            new_manifestation_id=m1.manifestation_id(),
            old_source_unit_id=old.revision_id(),
            new_source_unit_id=new.revision_id(),
            reason="keeper republication",
            legal_effect=LegalEffect.EVIDENCE_ONLY,
        )
    )
    correction = (
        SourceCorrectionRecord.from_existing(
            substrate_correction,
            account_seq=4,
            source_record_id=record.source_record_id(),
            from_manifestation_id=m0.manifestation_id(),
            to_manifestation_id=m1.manifestation_id(),
            delta_account_id=delta.delta_account_id(),
        )
        if include_correction
        else None
    )
    events: list[
        ManifestationDesignationEvent
        | UnitRevisionDesignationEvent
        | AvailabilityEvent
        | SourceCorrectionEvent
    ] = [
        ManifestationDesignationEvent(1, "2026-01-01T00:01:00Z", "keeper-authority", record.source_record_id(), DesignationAction.DESIGNATE, m0.manifestation_id()),
        UnitRevisionDesignationEvent(2, "2026-01-01T00:02:00Z", "unit-authority", coordinate.coordinate_id(), DesignationAction.DESIGNATE, old.revision_id()),
        AvailabilityEvent(3, "2026-01-01T00:03:00Z", "archive", m0.manifestation_id(), Availability.AVAILABLE_IN_BUNDLE),
    ]
    if correction is not None:
        events.append(SourceCorrectionEvent.from_existing(substrate_correction, account_seq=4, recorded_at="2026-01-02T00:04:00Z", source_record_id=record.source_record_id(), from_manifestation_id=m0.manifestation_id(), to_manifestation_id=m1.manifestation_id(), delta_account_id=delta.delta_account_id()))
    events.extend(
        (
            ManifestationDesignationEvent(5, "2026-01-02T00:05:00Z", "keeper-authority", record.source_record_id(), DesignationAction.DESIGNATE, m1.manifestation_id()),
            UnitRevisionDesignationEvent(6, "2026-01-02T00:06:00Z", "unit-authority", coordinate.coordinate_id(), DesignationAction.DESIGNATE, new.revision_id()),
            AvailabilityEvent(7, "2026-01-02T00:07:00Z", "archive", m1.manifestation_id(), Availability.AVAILABLE_IN_BUNDLE),
        )
    )
    if correction is None:
        # Keep the ledger dense when the correction evidence is intentionally
        # absent; the closure should report the missing edge, not sequence noise.
        events = [
            replace(event, account_seq=event.account_seq - 1) if event.account_seq > 4 else event
            for event in events
        ]
    account = SourceAccount(
        records=(record,),
        manifestations=(m0,) if m1 is m0 else (m0, m1),
        coordinates=(coordinate,),
        revisions=(old, new),
        delta_accounts=(delta,),
        corrections=(correction,) if correction is not None else (),
        events=tuple(events),
    )
    policy = SourceHistoryPolicy(
        "vertical-policy",
        SourcePolicyMode.LATEST_DESIGNATED,
        trusted_manifestation_authorities=("keeper-authority",),
        trusted_unit_authorities=("unit-authority",),
        trusted_availability_observers=("archive",),
        allowed_extraction_bases=("deterministic_extraction", "reviewed_reconstruction"),
    )
    return account, policy, delta, correction


def test_real_keeper_correction_vertical_closes_without_replay_authority() -> None:
    account, policy, delta, correction = _correction_vertical_fixture()
    assert correction is not None
    closure = check_source_correction_closure(account, policy)
    assert isinstance(closure, SourceCorrectionClosure)
    assert closure.closed()
    assert closure.correction_event_ids == (correction.correction_event_id,)
    selected = select_sources(account, policy)
    assert selected.status is SourceSelectionStatus.SELECTED
    assert selected.findings == ()
    assessment = assess_source_correction(account, correction)
    assert assessment.status is SourceDeltaStatus.EXACT
    assert assessment.recompute_class is SourceRecomputeClass.LEGAL_STATE
    assert not account.replay_authorized
    assert not selected.replay_authorized
    assert not assessment.replay_authorized
    assert delta.delta_account_id() in closure.delta_account_ids


def test_same_manifestation_extraction_correction_requires_reviewed_event() -> None:
    account, policy, _, correction = _correction_vertical_fixture(extraction_revision=True)
    assert correction is not None
    closure = check_source_correction_closure(account, policy)
    assert closure.closed()
    assert correction.correction_event_id in closure.correction_event_ids
    assert assess_source_correction(account, correction).status is SourceDeltaStatus.EXACT


def test_official_corrigendum_vertical_retains_instrument_and_effect_interval() -> None:
    """An official instrument is a source-history correction, never a replay op."""

    account, policy, delta, _ = _correction_vertical_fixture()
    old_revision, new_revision = account.revisions
    official = OfficialCorrigendumEvent(
        source_record_id=account.records[0].source_record_id(),
        old_source_unit_id=old_revision.revision_id(),
        new_source_unit_id=new_revision.revision_id(),
        instrument_ref="FI-CORRIGENDUM-2026-01",
        correction_kind="text_fix",
        legal_effect=LegalEffect.RELATES_BACK,
    )
    record = SourceCorrectionRecord.from_existing(
        official,
        account_seq=4,
        source_record_id=account.records[0].source_record_id(),
        from_manifestation_id=account.manifestations[0].manifestation_id(),
        to_manifestation_id=account.manifestations[1].manifestation_id(),
        delta_account_id=delta.delta_account_id(),
        effect_from="2025-01-01",
    )
    event = SourceCorrectionEvent.from_existing(
        official,
        account_seq=4,
        recorded_at="2026-01-02T00:04:00Z",
        source_record_id=account.records[0].source_record_id(),
        from_manifestation_id=account.manifestations[0].manifestation_id(),
        to_manifestation_id=account.manifestations[1].manifestation_id(),
        delta_account_id=delta.delta_account_id(),
        effect_from="2025-01-01",
    )
    official_account = replace(account, corrections=(record,), events=tuple(
        event if isinstance(item, SourceCorrectionEvent) else item
        for item in account.events
    ))

    closure = check_source_correction_closure(official_account, policy)
    assert closure.closed()
    selected = select_sources(official_account, policy)
    assert selected.status is SourceSelectionStatus.SELECTED
    assert selected.correction_event_ids == (official.correction_event_id(),)
    assert assess_source_correction(official_account, record).recompute_class is SourceRecomputeClass.LEGAL_STATE
    assert record.instrument_ref == "FI-CORRIGENDUM-2026-01"
    assert record.legal_effect == LegalEffect.RELATES_BACK.value
    assert record.effect_from == "2025-01-01"
    assert not official_account.replay_authorized
    assert not event.replay_authorized


def test_fi_correction_census_projects_into_source_history_without_replay() -> None:
    # This is the smallest cross-owner seam: the FI source census supplies the
    # concrete keeper event; substrate source history only records/checks it.
    from lawvm.finland.fi_source_corrections import (
        FiSourceCorrectionKind,
        FiUntouchedSourceComparison,
        census_untouched_fi_units,
    )

    account, policy, delta, _ = _correction_vertical_fixture()
    manifestation_by_id = account.manifestation_map()
    old_manifestation, new_manifestation = account.manifestations
    old_revision, new_revision = account.revisions
    census = census_untouched_fi_units(
        (
            FiUntouchedSourceComparison(
                work_id="fi:vertical",
                address="section:1",
                source_record_id=old_manifestation.source_record_id,
                raw_manifestation_id=old_manifestation.manifestation_id(),
                raw_source_unit_id=old_revision.revision_id(),
                consolidated_manifestation_id=new_manifestation.manifestation_id(),
                consolidated_source_unit_id=new_revision.revision_id(),
                raw_text="old source wording",
                consolidated_text="new source wording",
                amendment_touched=False,
                correction_kind=FiSourceCorrectionKind.KEEPER_CORRECTION,
            ),
        )
    )
    assert census.rows[0].correction_event_id == census.events[0].correction_event_id()
    projected = SourceCorrectionRecord.from_existing(
        census.events[0],
        account_seq=4,
        source_record_id=old_manifestation.source_record_id,
        from_manifestation_id=old_manifestation.manifestation_id(),
        to_manifestation_id=new_manifestation.manifestation_id(),
        delta_account_id=delta.delta_account_id(),
    )
    projected_event = SourceCorrectionEvent.from_existing(
        census.events[0],
        account_seq=4,
        recorded_at="2026-01-02T00:04:00Z",
        source_record_id=old_manifestation.source_record_id,
        from_manifestation_id=old_manifestation.manifestation_id(),
        to_manifestation_id=new_manifestation.manifestation_id(),
        delta_account_id=delta.delta_account_id(),
    )
    fi_events = tuple(projected_event if event.account_seq == 4 else event for event in account.events)
    fi_account = replace(account, corrections=(projected,), events=fi_events)
    assert fi_account.manifestation_map() == manifestation_by_id
    assert check_source_correction_closure(fi_account, policy).closed()
    assert select_sources(fi_account, policy).status is SourceSelectionStatus.SELECTED
    assert not projected_event.replay_authorized


def test_missing_adjacent_correction_is_a_blocking_closure_residual() -> None:
    account, policy, _, _ = _correction_vertical_fixture(include_correction=False)
    closure = check_source_correction_closure(account, policy)
    assert not closure.closed()
    assert SourceResidualCode.MISSING_CORRECTION in {item.code for item in closure.residuals}
    selected = select_sources(account, policy)
    assert selected.status is SourceSelectionStatus.BLOCKED
    assert selected.findings


def test_bundle_history_and_currentness_are_head_bound() -> None:
    account, policy, _, _ = _correction_vertical_fixture()
    selected = select_sources(account, policy)
    assert selected.status is SourceSelectionStatus.SELECTED
    bundle = freeze_bundle(selected, corpus_version="fi:vertical:1", checkable_under_policy=policy)
    assert check_bundle(account, bundle, policy).status.value == "checkable"
    exact = compare_bundle_currentness(account, bundle, policy)
    assert exact.status is SourceCurrentnessStatus.EXACT_CURRENT
    advanced_events = account.events + (
        AvailabilityEvent(8, "2026-01-03T00:08:00Z", "archive", bundle.manifestations[0].manifestation_id, Availability.AVAILABLE_IN_BUNDLE),
    )
    advanced = SourceAccount(
        records=account.records,
        manifestations=account.manifestations,
        coordinates=account.coordinates,
        revisions=account.revisions,
        delta_accounts=account.delta_accounts,
        corrections=account.corrections,
        events=advanced_events,
    )
    history_advanced = compare_bundle_currentness(advanced, bundle, policy)
    assert history_advanced.status is SourceCurrentnessStatus.MEMBERSHIP_EQUIVALENT_HISTORY_ADVANCED
    assert SourceResidualCode.HISTORY_ADVANCED in history_advanced.reason_codes


def test_bundle_policy_can_record_unknown_bytes_without_blocking_checkability() -> None:
    account, policy, _, _ = _correction_vertical_fixture()
    selected = select_sources(account, policy)
    archive_only = replace(policy, require_available_bytes=False)
    bundle = freeze_bundle(selected, corpus_version="fi:vertical:unknown-bytes", checkable_under_policy=archive_only)
    unknown_events = tuple(
        replace(event, availability=Availability.UNKNOWN) if isinstance(event, AvailabilityEvent) else event
        for event in account.events
    )
    unknown_account = replace(account, events=unknown_events)
    checked = check_bundle(unknown_account, bundle, archive_only)
    assert checked.status.value == "checkable"
    assert SourceResidualCode.UNKNOWN_AVAILABILITY in {item.code for item in checked.residuals}


def test_dependency_closure_is_minimal_and_typed() -> None:
    account, policy, delta, _ = _correction_vertical_fixture()
    assessment = assess_source_delta(account, delta)
    change = source_change_from_delta(assessment)
    source_artifact = SourceDerivedArtifact(
        _id("artifact-source"),
        ArtifactStage.SOURCE_ACCOUNT,
        (SourceDependency(account.coordinates[0].coordinate_id(), (DependencyDimension.RAW_BYTES,)),),
    )
    surface = SourceDerivedArtifact(
        _id("artifact-surface"),
        ArtifactStage.SURFACE,
        (SourceDependency(account.coordinates[0].coordinate_id(), (DependencyDimension.SEMANTIC_TEXT,)),),
        (source_artifact.artifact_id,),
    )
    certificate = SourceDerivedArtifact(
        _id("artifact-certificate"),
        ArtifactStage.ATTESTATION_COVERAGE,
        (),
        (surface.artifact_id,),
    )
    unrelated = SourceDerivedArtifact(_id("artifact-unrelated"), ArtifactStage.PROJECTION)
    plan = compute_source_invalidation_plan(account, (source_artifact, surface, certificate, unrelated), change)
    actions = {item.artifact_id: item.action for item in plan.entries}
    assert actions[source_artifact.artifact_id] is RebuildAction.REROOT_PROOF
    assert actions[surface.artifact_id] is RebuildAction.REPARSE
    assert actions[certificate.artifact_id] is RebuildAction.RECHECK
    assert unrelated.artifact_id in plan.retained_artifact_ids


def test_production_adapter_carries_owned_policy_heads_and_invalidation_only() -> None:
    account, policy, _, _ = _correction_vertical_fixture()
    selected = select_sources(account, policy)
    bundle = freeze_bundle(
        selected,
        corpus_version="fi:vertical:production-v1",
        checkable_under_policy=policy,
    )
    advanced = replace(
        account,
        events=account.events
        + (
            AvailabilityEvent(
                8,
                "2026-01-03T00:08:00Z",
                "archive",
                bundle.manifestations[0].manifestation_id,
                Availability.AVAILABLE_IN_BUNDLE,
            ),
        ),
    )
    adapter = build_source_history_production_adapter(
        account,
        policy,
        historical_bundle=bundle,
        current_account=advanced,
    )

    assert adapter.policy_root() == policy.policy_root()
    assert adapter.account_head() == bundle.account_head()
    assert adapter.availability() is SourceAvailabilityStatus.AVAILABLE
    assert adapter.historical() is SourceHistoricalStatus.CHECKABLE
    assert adapter.historical_check is not None
    assert adapter.historical_check.status is SourceBundleCheckStatus.CHECKABLE
    assert adapter.current_account_head() == advanced.account_head().source_ledger_head
    assert adapter.currentness is not None
    assert adapter.currentness.status is SourceCurrentnessStatus.MEMBERSHIP_EQUIVALENT_HISTORY_ADVANCED
    assert adapter.current_availability() is SourceAvailabilityStatus.AVAILABLE
    assert not adapter.authorizes_mutation
    assert not adapter.replay_authorized
    assert adapter.to_canonical_dict()["replay_authorized"] is False


def test_production_adapter_rejects_source_head_label_instead_of_fabricating_account() -> None:
    _, policy, _, _ = _correction_vertical_fixture()
    with pytest.raises(SourceHistoryProductionAdapterError, match="SourceAccount"):
        build_source_history_production_adapter(
            cast(SourceAccount, "source-head-label"),
            policy,
        )


def test_production_adapter_rejects_cross_account_selection_heads() -> None:
    account, policy, _, _ = _correction_vertical_fixture()
    selected = select_sources(account, policy)
    foreign_manifestation = replace(
        account.manifestations[0],
        raw_witness_hash=_id("foreign-source-bytes"),
    )
    foreign_account = replace(
        account,
        manifestations=account.manifestations + (foreign_manifestation,),
    )

    with pytest.raises(SourceHistoryProductionAdapterError, match="selection source-account head"):
        build_source_history_production_adapter(
            foreign_account,
            policy,
            selection=selected,
        )
    with pytest.raises(SourceHistoryProductionAdapterError, match="current selection source-account head"):
        build_source_history_production_adapter(
            account,
            policy,
            current_account=foreign_account,
            current_selection=selected,
        )


def test_production_adapter_rejects_stale_selection_context_for_bundle() -> None:
    """A matching head cannot authorize a foreign historical membership view."""

    account, policy, _, _ = _correction_vertical_fixture()
    selected = select_sources(account, policy)
    bundle = freeze_bundle(
        selected,
        corpus_version="fi:vertical:stale-selection",
        checkable_under_policy=policy,
    )
    stale_selection = replace(
        selected,
        manifestations=(),
        revisions=(),
        correction_event_ids=(),
    )

    with pytest.raises(
        SourceHistoryProductionAdapterError,
        match="exact historical bundle source context",
    ):
        build_source_history_production_adapter(
            account,
            policy,
            selection=stale_selection,
            historical_bundle=bundle,
        )


def test_production_adapter_rejects_unbound_current_selection() -> None:
    account, policy, _, _ = _correction_vertical_fixture()
    selected = select_sources(account, policy)

    with pytest.raises(
        SourceHistoryProductionAdapterError,
        match="current selection requires current SourceAccount",
    ):
        build_source_history_production_adapter(
            account,
            policy,
            current_selection=selected,
        )
